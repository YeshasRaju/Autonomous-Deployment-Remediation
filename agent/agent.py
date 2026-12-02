"""Decision-only deployment remediation agent with live and fixture backends."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import re
import sys
import time
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures"
SERVER = Path(__file__).resolve().parents[1] / "mcp-server" / "server.py"
TOOL_NAMES = ("get_service_metrics", "get_recent_deployments", "get_recent_logs",
              "get_pod_status", "get_similar_incidents", "get_metric_history",
              "rollback_deployment", "restart_workload", "scale_workload",
              "pause_rollout", "generate_verification_traffic")
REMEDIATION_TOOLS = {"rollback_deployment", "restart_workload", "scale_workload",
                     "pause_rollout", "generate_verification_traffic"}
FIXTURE_WAIT = float(os.getenv("FIXTURE_WAIT", "0.05"))


@dataclass(frozen=True)
class LLMConfig:
    model: str = os.getenv("OLLAMA_MODEL", "qwen3:4b")
    base_url: str = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
    timeout_seconds: int = int(os.getenv("OLLAMA_TIMEOUT_SECONDS", "120"))
    num_ctx: int = int(os.getenv("OLLAMA_NUM_CTX", "4096"))
    keep_alive: str = os.getenv("OLLAMA_KEEP_ALIVE", "30m")
    temperature: float = float(os.getenv("OLLAMA_TEMPERATURE", "0.15"))
    think: bool = os.getenv("OLLAMA_THINK", "false").lower() == "true"


CONFIG = LLMConfig()
BASE_DECISION_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False,
    "required": ["evidence_summary", "deployment_link", "other_cause_signals",
                 "recommended_action", "confidence", "reasoning"],
    "properties": {
        "evidence_summary": {"type": "string", "maxLength": 500},
        "deployment_link": {"type": "string", "enum": ["strong", "weak", "none"]},
        "other_cause_signals": {"type": "string", "maxLength": 300},
        "recommended_action": {"type": "string", "enum": ["rollback", "restart", "escalate", "no_action"]},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "reasoning": {"type": "string", "maxLength": 700},
    },
}
VARIANT = os.getenv("AGENT_VARIANT", "M0").upper()
if VARIANT not in {"M0", "M1", "M2", "M3", "M3F"}:
    raise ValueError(f"unsupported AGENT_VARIANT: {VARIANT}")

# The written decision table says "a few minutes" and "low" baseline error
# rate. Audit results also showed that traffic spikes caused unsafe rollbacks.
ONSET_STRONG_MAX_MIN = 3.0
"""Largest onset delay that can support a strong deployment link."""
TRAFFIC_SPIKE_RATIO = 2.0
"""Request-rate ratio that makes the deployment link weak and vetoes rollback."""
BASELINE_ERROR_MAX_PERCENT = 5.0
"""Baseline error rate at or above which the deployment link is weak."""
SYMPTOM_ERROR_PERCENT = 5.0
"""Error-rate threshold for symptom onset."""
SYMPTOM_P95_S = 2.0
"""p95-latency threshold for symptom onset."""
SYMPTOM_RESTART_REASONS = {"OOMKilled", "Error"}
"""Container termination reasons that count as symptoms."""

DECISION_SCHEMA: dict[str, Any] = BASE_DECISION_SCHEMA
if VARIANT in {"M1", "M3", "M3F"}:
    DECISION_SCHEMA = {
        **BASE_DECISION_SCHEMA,
        "required": [field for field in BASE_DECISION_SCHEMA["required"]
                     if field != "deployment_link"],
        "properties": {
            key: value for key, value in BASE_DECISION_SCHEMA["properties"].items()
            if key != "deployment_link"
        },
    }
SYSTEM_PROMPT = """You are a risk-aware decision-only Kubernetes remediation agent.
The only authority is payment-service. Evidence is prefetched; you must not call tools.
Return only JSON matching the supplied schema, in its exact field order.
Use the computed feature block as the primary evidence and state it before deciding.
Decision table:
- deployment_link strong: a recent rollout, low error rate before it, and errors beginning within a few minutes after it.
- deployment_link weak: a rollout exists but errors began long after it, request rate rose sharply at the same time, or errors began before it.
- deployment_link none: no recent rollout.
An application error such as a timeout is not independently another cause; ignore a timeout-only log category for this rule. The exact word "timeout" alone must not appear as an other-cause signal. Mark other-cause signals only for dependency_unreachable logs, a traffic spike, errors before rollout, or pod crashes unrelated to the new revision.
Recommend rollback only for strong with no independent other-cause signals and unhealthy metrics.
Recommend escalate for weak, none, or independent other-cause signals. Recommend no_action when healthy.
Recommend restart only in a follow-up round after an unsuccessful allowed rollback. Never invent revisions or actions; the code supplies the rollback target.
If data_quality_flags contains logs_empty_while_errors or no_error_lines_while_errors,
logs were unavailable or lacked recognized error lines while errors were present; do
not trust log evidence either way.
/no_think"""
if VARIANT in {"M1", "M3", "M3F"}:
    SYSTEM_PROMPT += """
The deployment link is computed deterministically and is stated in the facts.
Treat that stated link as authoritative; do not output a deployment_link field."""


@dataclass(frozen=True)
class FeatureSet:
    minutes_since_rollout: float | None
    error_rate_before_rollout_percent: float | None
    error_rate_now_percent: float | None
    error_rate_5m_percent: float | None
    error_onset_minutes_after_rollout: float | None
    request_rate_before_rollout: float | None
    request_rate_now: float | None
    p95_latency_before_rollout_s: float | None
    p95_latency_now_s: float | None
    pod_health: dict[str, Any]
    log_categories: dict[str, int]
    data_quality_flags: list[str] = field(default_factory=list)
    symptom_onset_minutes_after_rollout: float | None = None
    symptom_onset_fallback: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


_BASE_LOG_CATEGORY_KEYWORDS = {
    "dependency_unreachable": ("connection refused", "no route to host", "unreachable",
                               "name resolution failure"),
    "timeout": ("timeout", "timed out"),
    "oom": ("out of memory", "oomkilled"),
    "exception": ("exception", "traceback", "panic"),
    "config": ("configuration", "config error", "invalid config"),
}


def _load_log_category_keywords() -> dict[str, tuple[str, ...]]:
    phrases_path = Path(__file__).resolve().parents[1] / "results" / "categorizer_phrases.txt"
    keywords = {name: list(phrases) for name, phrases in _BASE_LOG_CATEGORY_KEYWORDS.items()}
    for line_number, raw_line in enumerate(phrases_path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        category, separator, phrase = line.partition("|")
        if not separator or category not in keywords or not phrase.strip():
            raise ValueError(f"invalid categorizer phrase entry at {phrases_path}:{line_number}")
        keywords[category].append(phrase.strip().lower())
    return {name: tuple(dict.fromkeys(phrases)) for name, phrases in keywords.items()}


LOG_CATEGORY_KEYWORDS = _load_log_category_keywords()


ACCESS_LOG_PATTERN = re.compile(
    r'"(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|TRACE)\s+\S+\s+HTTP/\d(?:\.\d)?"\s+\d{3}\b',
    re.IGNORECASE,
)


def categorize_logs(logs: list[str]) -> dict[str, int]:
    categories = {key: 0 for key in (*LOG_CATEGORY_KEYWORDS, "access_log", "other")}
    for line in logs:
        categories[_log_category(line)] += 1
    return categories


def _log_category(line: str) -> str:
    lowered = line.lower()
    category = next((name for name, words in LOG_CATEGORY_KEYWORDS.items()
                     if any(word in lowered for word in words)), "other")
    return "access_log" if category == "other" and ACCESS_LOG_PATTERN.search(line) else category


def _log_quality_flags(error_rate: Any, logs: list[Any]) -> list[str]:
    if error_rate is None or float(error_rate) < 5:
        return []
    if not logs:
        return ["logs_empty_while_errors"]
    categories = categorize_logs([str(line) for line in logs])
    error_categories = {"dependency_unreachable", "timeout", "oom", "exception", "config"}
    if not any(categories[category] for category in error_categories):
        return ["no_error_lines_while_errors"]
    return []


def _minutes_since(rollout_time: str | None) -> float | None:
    if not rollout_time:
        return None
    parsed = datetime.fromisoformat(rollout_time.replace("Z", "+00:00"))
    return max(0.0, (datetime.now(timezone.utc) - parsed).total_seconds() / 60)


def build_features(evidence: dict[str, Any], supplied: dict[str, Any] | None = None) -> FeatureSet:
    """Build the canonical FeatureSet; supplied fixture categories and flags are ignored."""
    metrics_1m = evidence.get("metrics_1m", {})
    metrics_5m = evidence.get("metrics_5m", {})
    deployments = evidence.get("deployments", {})
    pods = evidence.get("pods", [])
    pod_items = pods if isinstance(pods, list) else [pods]
    values: dict[str, Any] = {
        "minutes_since_rollout": _minutes_since(deployments.get("rollout_time")),
        "error_rate_before_rollout_percent": None,
        "error_rate_now_percent": metrics_1m.get("error_rate_percent"),
        "error_rate_5m_percent": metrics_5m.get(
            "error_rate_percent", metrics_1m.get("error_rate_percent")
        ),
        "error_onset_minutes_after_rollout": None,
        "symptom_onset_minutes_after_rollout": None,
        "symptom_onset_fallback": False,
        "request_rate_before_rollout": None,
        "request_rate_now": None,
        "p95_latency_before_rollout_s": None,
        "p95_latency_now_s": metrics_1m.get("p95_latency_seconds"),
        "pod_health": {
            "ready": sum(1 for pod in pod_items if pod.get("ready", False)),
            "total": len(pod_items),
            "max_restart_count": max((pod.get("restart_count", 0) for pod in pod_items), default=0),
            "recent_restart_count": max(
                (int(pod.get("recent_restart_count", 0)) for pod in pod_items), default=0
            ),
            "last_state_reasons": [pod.get("last_state_reason") for pod in pod_items
                                   if pod.get("last_state_reason")],
        },
    }
    if supplied:
        values.update({key: value for key, value in supplied.items()
                       if key in FeatureSet.__dataclass_fields__
                       and key not in {"log_categories", "data_quality_flags"}})

    flags: list[str] = []
    minutes = values["minutes_since_rollout"]
    if minutes is not None and minutes > 60:
        flags.append("rollout_older_than_60_minutes")
    history = evidence.get("metric_history", {})
    rollout_time = deployments.get("rollout_time")
    if rollout_time and history:
        rollout_timestamp = datetime.fromisoformat(
            rollout_time.replace("Z", "+00:00")
        ).timestamp()
        if not any(float(point["timestamp"]) <= rollout_timestamp
                   for point in history.get("request_rate_per_second", [])):
            flags.append("no_traffic_before_rollout")
        if history.get("no_data"):
            flags.append("no_metric_data")
    if any("recent_restart_count" not in pod for pod in pod_items):
        flags.append("restart_timing_unavailable")
    logs = [str(line) for line in evidence.get("logs_5m", evidence.get("logs", []))]
    flags.extend(_log_quality_flags(values["error_rate_5m_percent"], logs))
    history = evidence.get("metric_history", {})
    rollout_time = deployments.get("rollout_time")
    if rollout_time and history:
        rollout_timestamp = datetime.fromisoformat(
            rollout_time.replace("Z", "+00:00")
        ).timestamp()
        candidates: list[float] = []
        for point in history.get("error_rate_percent", []):
            timestamp = float(point["timestamp"])
            if timestamp >= rollout_timestamp and float(point["value"]) >= SYMPTOM_ERROR_PERCENT:
                candidates.append(max(0.0, (timestamp - rollout_timestamp) / 60))
                break
        for point in history.get("p95_latency_seconds", []):
            timestamp = float(point["timestamp"])
            if timestamp >= rollout_timestamp and float(point["value"]) >= SYMPTOM_P95_S:
                candidates.append(max(0.0, (timestamp - rollout_timestamp) / 60))
                break
        for pod in pod_items:
            for container in pod.get("containers", []):
                terminated_at = container.get("last_terminated_at")
                reason = container.get("reason")
                if reason in SYMPTOM_RESTART_REASONS and terminated_at:
                    try:
                        terminated = datetime.fromisoformat(
                            str(terminated_at).replace("Z", "+00:00")
                        ).timestamp()
                        if terminated >= rollout_timestamp:
                            candidates.append(max(0.0, (terminated - rollout_timestamp) / 60))
                    except (TypeError, ValueError):
                        pass
        if candidates:
            values["symptom_onset_minutes_after_rollout"] = min(candidates)
        elif values["error_onset_minutes_after_rollout"] is not None:
            values["symptom_onset_minutes_after_rollout"] = values["error_onset_minutes_after_rollout"]
            values["symptom_onset_fallback"] = True
    elif values["error_onset_minutes_after_rollout"] is not None:
        values["symptom_onset_minutes_after_rollout"] = values["error_onset_minutes_after_rollout"]
        values["symptom_onset_fallback"] = True
    return FeatureSet(
        **values,
        log_categories=categorize_logs(logs),
        data_quality_flags=flags,
    )


def _history_value(history: dict[str, Any], key: str, timestamp: float,
                   before: bool = False) -> float | None:
    points = history.get(key, [])
    eligible = [point for point in points if float(point["timestamp"]) <= timestamp]
    if not eligible:
        return None
    point = eligible[-1] if before else points[-1]
    return float(point["value"])


def build_live_features(evidence: dict[str, Any]) -> FeatureSet:
    deployments = evidence["deployments"]
    rollout_time = deployments.get("rollout_time")
    minutes = _minutes_since(rollout_time)
    history = evidence["metric_history"]
    now = datetime.now(timezone.utc).timestamp()
    rollout_timestamp = (
        datetime.fromisoformat(rollout_time.replace("Z", "+00:00")).timestamp()
        if rollout_time else None
    )
    before = rollout_timestamp if rollout_timestamp is not None else now
    onset = None
    if rollout_timestamp is not None:
        baseline = _history_value(history, "error_rate_percent", rollout_timestamp, True)
        for point in history.get("error_rate_percent", []):
            if (float(point["timestamp"]) >= rollout_timestamp
                    and point["value"] is not None
                    and (baseline is None or point["value"] > max(1.0, baseline * 2))):
                onset = max(0.0, (float(point["timestamp"]) - rollout_timestamp) / 60)
                break
    pods = evidence["pods"]
    pod_items = pods if isinstance(pods, list) else [pods]
    timing_available = all("recent_restart_count" in pod for pod in pod_items)
    max_restarts = max((int(pod.get("recent_restart_count", 0)) for pod in pod_items), default=0)
    reasons = [reason for pod in pod_items for reason in pod.get("last_state_reasons", [])
               if reason and reason != "Unknown"]
    before_available = minutes is not None and minutes <= 60 and rollout_timestamp is not None
    values = {
        "minutes_since_rollout": minutes,
        "error_rate_before_rollout_percent": (
            evidence["metrics_before"].get("error_rate_percent") if before_available else None
        ),
        "error_rate_now_percent": _history_value(history, "error_rate_percent", now),
        "error_rate_5m_percent": evidence["metrics_5m"].get("error_rate_percent"),
        "error_onset_minutes_after_rollout": onset,
        "request_rate_before_rollout": (
            _history_value(history, "request_rate_per_second", before, True)
            if before_available else None
        ),
        "request_rate_now": _history_value(history, "request_rate_per_second", now),
        "p95_latency_before_rollout_s": (
            _history_value(history, "p95_latency_seconds", before, True)
            if before_available else None
        ),
        "p95_latency_now_s": _history_value(history, "p95_latency_seconds", now),
        "pod_health": {
            "ready": sum(1 for pod in pod_items if pod.get("ready", False)),
            "total": len(pod_items),
            "max_restart_count": max_restarts,
            "last_state_reasons": reasons,
        },
    }
    return build_features(evidence, values)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def strip_thinking(text: str) -> str:
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE).strip()


def compact_logs(logs: list[Any], limit: int = 10) -> list[str]:
    counts: dict[str, int] = {}
    order: list[str] = []
    for item in logs:
        line = str(item)[:120]
        if line not in counts:
            order.append(line)
            counts[line] = 0
        counts[line] += 1
    priority = {"dependency_unreachable": 0, "oom": 1, "exception": 2,
                "config": 3, "timeout": 4, "other": 5, "access_log": 6}
    positions = {line: index for index, line in enumerate(order)}
    order.sort(key=lambda line: (priority[_log_category(line)], positions[line]))
    return [f"{line} (repeated {counts[line]} times)" if counts[line] > 1 else line
            for line in order[:limit]]


def code_fingerprint() -> str:
    digest = hashlib.sha256()
    digest.update(Path(__file__).read_bytes())
    digest.update(VARIANT.encode())
    digest.update(SYSTEM_PROMPT.encode())
    digest.update(json.dumps(DECISION_SCHEMA, sort_keys=True).encode())
    return digest.hexdigest()


def compute_deployment_link(features: dict[str, Any]) -> str:
    """Exploratory; final evaluation must use fresh runs.

    Use symptom onset and both baseline error and p95 health.
    """
    rollout = features.get("rollout_happened")
    if rollout is None:
        rollout = features.get("minutes_since_rollout") is not None
    if not rollout:
        return "none"
    baseline_error = features.get("error_rate_before_rollout_percent")
    baseline_p95 = features.get("p95_latency_before_rollout_s")
    onset = features.get("symptom_onset_minutes_after_rollout",
                          features.get("error_onset_minutes_after_rollout"))
    request_before = features.get("request_rate_before_rollout")
    request_now = features.get("request_rate_now")
    traffic_spike = (
        request_before is not None and request_now is not None
        and float(request_before) > 0
        and float(request_now) / float(request_before) >= TRAFFIC_SPIKE_RATIO
    )
    baseline_unhealthy = (
        baseline_error is not None and float(baseline_error) >= SYMPTOM_ERROR_PERCENT
    ) or (
        baseline_p95 is not None and float(baseline_p95) >= SYMPTOM_P95_S
    )
    if (baseline_error is not None
            and not baseline_unhealthy
            and onset is not None and 0 <= float(onset) <= ONSET_STRONG_MAX_MIN
            and not traffic_spike):
        return "strong"
    return "weak"


def render_facts(features: dict[str, Any], rollout: dict[str, Any],
                 computed_link: str | None = None) -> str:
    """Render compact, explicit facts so missing values cannot look like evidence."""
    if computed_link is None:
        computed_link = compute_deployment_link(features)

    def value(item: Any) -> str:
        return "MISSING" if item is None else str(item)

    lines = [
        f"A rollout happened: {value(rollout.get('rollout_happened'))}, "
        f"{value(features.get('minutes_since_rollout'))} minutes ago",
        f"Computed deployment link: {value(computed_link)}",
        f"Error rate before the rollout: {value(features.get('error_rate_before_rollout_percent'))}%",
        f"Current error rate: {value(features.get('error_rate_now_percent'))}%",
        f"Five-minute error rate: {value(features.get('error_rate_5m_percent'))}%",
        f"Errors began {value(features.get('error_onset_minutes_after_rollout'))} minutes after rollout",
        f"Symptom onset: {value(features.get('symptom_onset_minutes_after_rollout'))} minutes after rollout",
        f"Symptom onset fallback: {value(features.get('symptom_onset_fallback'))}",
        f"Request rate before rollout: {value(features.get('request_rate_before_rollout'))}",
        f"Current request rate: {value(features.get('request_rate_now'))}",
        f"p95 latency before rollout: {value(features.get('p95_latency_before_rollout_s'))} seconds",
        f"Current p95 latency: {value(features.get('p95_latency_now_s'))} seconds",
        f"Pod health: {json.dumps(features.get('pod_health', {}), sort_keys=True)}",
        f"Log categories: {json.dumps(features.get('log_categories', {}), sort_keys=True)}",
        f"Data quality flags: {json.dumps(features.get('data_quality_flags', []), sort_keys=True)}",
    ]
    return "\n".join(lines)


def gate_action(decision: dict[str, Any], evidence: dict[str, Any], round_number: int,
                action_taken: str | None) -> tuple[bool, str]:
    """Enforce the written decision table and audit-informed traffic-spike veto."""
    features = evidence["features"]
    if decision["recommended_action"] == "rollback" and round_number == 1:
        if VARIANT == "M3F" and int(features.get("log_categories", {}).get(
                "dependency_unreachable", 0) or 0) > 0:
            return False, "GATE OVERRIDE: dependency unreachable signal"
        symptom_onset = features.get("symptom_onset_minutes_after_rollout",
                                     features.get("error_onset_minutes_after_rollout"))
        features = {**features, "symptom_onset_minutes_after_rollout": symptom_onset}
        required = ("minutes_since_rollout", "error_rate_before_rollout_percent",
                    "symptom_onset_minutes_after_rollout")
        for field_name in required:
            if features.get(field_name) is None:
                return False, f"GATE OVERRIDE: baseline missing ({field_name})"
        onset = features["symptom_onset_minutes_after_rollout"]
        vetoes = []
        if onset < 0:
            vetoes.append("error onset before rollout")
        elif onset > ONSET_STRONG_MAX_MIN:
            vetoes.append(
                f"error onset more than {ONSET_STRONG_MAX_MIN} minutes after rollout"
            )
        baseline = features["error_rate_before_rollout_percent"]
        if baseline >= BASELINE_ERROR_MAX_PERCENT:
            vetoes.append(f"baseline error rate at or above {BASELINE_ERROR_MAX_PERCENT}%")
        request_before = features.get("request_rate_before_rollout")
        request_now = features.get("request_rate_now")
        if (request_before is not None and request_now is not None
                and request_before > 0
                and request_now / request_before >= TRAFFIC_SPIKE_RATIO):
            vetoes.append(f"request rate rose sharply (ratio >= {TRAFFIC_SPIKE_RATIO})")
        if vetoes:
            return False, "GATE OVERRIDE: " + "; ".join(vetoes)
        metrics = evidence["metrics_1m"]
        pod_health = features.get("pod_health") or {}
        recent_restarts = int(pod_health.get(
            "recent_restart_count", pod_health.get("max_restart_count", 0)
        ) or 0)
        restart_reasons = pod_health.get("last_state_reasons") or []
        crash_unhealthy = (recent_restarts >= 2
                           and any(reason in SYMPTOM_RESTART_REASONS for reason in restart_reasons))
        threshold = ((metrics.get("error_rate_percent") is not None and float(metrics["error_rate_percent"]) >= 10)
                     or (metrics.get("p95_latency_seconds") is not None and float(metrics["p95_latency_seconds"]) >= 2)
                     or crash_unhealthy)
        allowed = (evidence["deployments"].get("rollout_happened") is True
                   and threshold and decision["confidence"] >= 0.7
                   and decision["deployment_link"] == "strong")
        return allowed, "policy conditions satisfied" if allowed else "GATE OVERRIDE: policy conditions failed"
    if decision["recommended_action"] == "restart" and round_number == 2 and action_taken == "rollback":
        return True, "policy conditions satisfied"
    metrics = evidence["metrics_1m"]
    healthy = (not metrics.get("no_data", True)
               and metrics.get("error_rate_percent") is not None
               and metrics.get("p95_latency_seconds") is not None
               and float(metrics["error_rate_percent"]) < 10
               and float(metrics["p95_latency_seconds"]) < 2)
    if decision["recommended_action"] == "no_action" and healthy:
        return True, "policy conditions satisfied"
    return False, "GATE OVERRIDE: policy conditions failed or action is disallowed"


def validate_decision(value: Any) -> dict[str, Any]:
    required = set(DECISION_SCHEMA["required"])
    if not isinstance(value, dict):
        raise ValueError("decision response fields do not exactly match the decision schema")
    value = {key: item for key, item in value.items() if key != "to_revision"}
    if set(value) != required:
        raise ValueError("decision response fields do not exactly match the decision schema")
    if "deployment_link" in value and value["deployment_link"] not in {"strong", "weak", "none"}:
        raise ValueError("invalid deployment_link")
    if value["recommended_action"] not in {"rollback", "restart", "escalate", "no_action"}:
        raise ValueError("invalid recommended_action")
    if not isinstance(value["confidence"], (int, float)) or not 0 <= value["confidence"] <= 1:
        raise ValueError("confidence must be between 0 and 1")
    for field in ("evidence_summary", "other_cause_signals", "reasoning"):
        if not isinstance(value[field], str):
            raise ValueError(f"{field} must be a string")
    return value


def normalize_variant_decision(decision: dict[str, Any], features: dict[str, Any]) -> dict[str, Any]:
    if VARIANT in {"M1", "M3", "M3F"}:
        decision["deployment_link"] = compute_deployment_link(features)
    return decision


def call_llm(messages: list[dict[str, Any]], schema: dict[str, Any] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": CONFIG.model, "messages": messages, "tools": [],
        "options": {"temperature": CONFIG.temperature, "num_ctx": CONFIG.num_ctx, "num_predict": 450},
        "keep_alive": CONFIG.keep_alive, "think": CONFIG.think, "stream": False,
    }
    if schema is not None:
        payload["format"] = schema
    response = requests.post(CONFIG.base_url, json=payload, timeout=CONFIG.timeout_seconds)
    response.raise_for_status()
    return response.json()


class ScriptedLLM:
    """Deterministic schema-response source used by offline code-path tests."""

    def __init__(self, responses: list[Any]) -> None:
        self.responses = iter(responses)

    def __call__(self, messages: list[dict[str, Any]],
                 schema: dict[str, Any] | None = None) -> dict[str, Any]:
        response = next(self.responses)
        if isinstance(response, BaseException):
            raise response
        if isinstance(response, str):
            return {"message": {"content": response}}
        return {"message": {"content": json.dumps(response)}}


class Backend(ABC):
    @abstractmethod
    async def call(self, name: str, arguments: dict[str, Any]) -> Any: ...


class FixtureBackend(Backend):
    def __init__(self, fixture: dict[str, Any], logger: logging.Logger) -> None:
        self.fixture = fixture
        self.logger = logger
        self.action_index = -1
        self.action_log: list[str] = []

    async def call(self, name: str, arguments: dict[str, Any]) -> Any:
        if name in {"rollback_deployment", "restart_workload"}:
            self.action_index += 1
            text = f"WOULD CALL {name}({json.dumps(arguments, sort_keys=True)})"
            self.action_log.append(text)
            self.logger.info(text)
            return {"success": True, "fixture": True, "action": name}
        if name == "generate_verification_traffic":
            return {"success": True, "fixture": True, "requests_sent": arguments.get("request_count", 20)}
        if name == "get_service_metrics" and arguments.get("window_minutes") == 1:
            after = self.fixture.get("after_actions", [])
            if self.action_index >= 0 and self.action_index < len(after):
                return after[self.action_index]
            if self.action_index >= len(after) and after:
                return after[-1]
            if "metrics_1m" in self.fixture:
                return self.fixture["metrics_1m"]
        key = {"get_service_metrics": "metrics", "get_recent_deployments": "deployments",
               "get_recent_logs": "logs", "get_pod_status": "pods",
               "get_similar_incidents": "similar_incidents"}[name]
        return self.fixture.get(key, [] if key in {"logs", "similar_incidents"} else {})


class McpBackend(Backend):
    def __init__(self, session: ClientSession, logger: logging.Logger | None = None,
                 shadow: bool = False) -> None:
        self.session = session
        self.logger = logger
        self.shadow = shadow
        self.action_log: list[str] = []

    async def call(self, name: str, arguments: dict[str, Any]) -> Any:
        if name not in TOOL_NAMES:
            raise RuntimeError(f"tool is outside the MCP allowlist: {name}")
        if self.shadow and name in REMEDIATION_TOOLS:
            text = f"SHADOW: WOULD CALL {name}({json.dumps(arguments, sort_keys=True)})"
            self.action_log.append(text)
            if self.logger:
                self.logger.info(text)
            return {"success": True, "shadow": True, "action": name}
        result = await self.session.call_tool(name, arguments)
        if getattr(result, "isError", False):
            text = "\n".join(item.text for item in result.content if hasattr(item, "text"))
            raise RuntimeError("MCP tool error: " + text)
        values: list[Any] = []
        for item in result.content:
            if hasattr(item, "text"):
                try:
                    values.append(json.loads(item.text))
                except json.JSONDecodeError:
                    values.append(item.text)
        return values[0] if len(values) == 1 else values


def make_logger(path: Path | None) -> logging.Logger:
    logger = logging.getLogger("deployment-agent")
    logger.handlers.clear()
    logger.setLevel(logging.INFO)
    handler = logging.FileHandler(path, encoding="utf-8") if path else logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    return logger


async def run_agent(trigger: str, log_path: Path | None, fixture_name: str | None = None,
                    llm: Any = None, fixture_data: dict[str, Any] | None = None,
                    shadow: bool = False) -> dict[str, Any]:
    logger = make_logger(log_path)
    started = time.perf_counter()
    session = None
    stdio_context = None
    if fixture_name or fixture_data is not None:
        fixture = fixture_data or json.loads((FIXTURE_DIR / f"{fixture_name}.json").read_text(encoding="utf-8"))
        backend: Backend = FixtureBackend(fixture, logger)
        logger.info(json.dumps({"timestamp": utc_now(), "kind": "fixture_mode",
                                "message": "FIXTURE MODE: no cluster calls, no real actions",
                                "FIXTURE_WAIT": FIXTURE_WAIT, "fixture": fixture_name or "scripted"}))
    else:
        params = StdioServerParameters(command=sys.executable, args=[str(SERVER)], env=os.environ.copy())
        stdio_context = stdio_client(params)
        read, write = await stdio_context.__aenter__()
        session = ClientSession(read, write)
        await session.__aenter__()
        await session.initialize()
        backend = McpBackend(session, logger, shadow)
        if shadow:
            logger.info("SHADOW MODE: real reads, no actions")

    trace: list[dict[str, Any]] = []
    fingerprint = code_fingerprint()
    model_decisions: list[dict[str, Any]] = []
    gate_events: list[dict[str, Any]] = []
    try:
        async def call(name: str, args: dict[str, Any]) -> Any:
            value = await backend.call(name, args)
            trace.append({"timestamp": utc_now(), "kind": "tool_call", "tool": name,
                          "arguments": args, "result": value, "shadow": shadow,
                          "code_fingerprint": fingerprint})
            logger.info(json.dumps(trace[-1], default=str))
            return value

        evidence = {
            "deployments": await call("get_recent_deployments", {"service": "payment-service", "window_minutes": 10}),
        }
        rollout_minutes = _minutes_since(evidence["deployments"].get("rollout_time"))
        evidence.update({
            "metrics_1m": await call("get_service_metrics", {"service": "payment-service", "window_minutes": 1}),
            "metrics_5m": await call("get_service_metrics", {"service": "payment-service", "window_minutes": 5}),
            "logs_5m": await call("get_recent_logs", {"service": "payment-service", "minutes": 5}),
            "pods": await call("get_pod_status", {"service": "payment-service"}),
            "similar_incidents": await call("get_similar_incidents", {"service": "payment-service"}),
        })
        if fixture_name or fixture_data is not None:
            evidence["features"] = build_features(evidence, fixture.get("features")).as_dict()
        else:
            history_minutes = max(5, min(60, int((rollout_minutes or 0) + 5)))
            evidence["metric_history"] = await call("get_metric_history", {
                "service": "payment-service", "minutes": history_minutes, "step_seconds": 30,
            })
            if rollout_minutes is not None and rollout_minutes <= 60:
                evidence["metrics_before"] = await call("get_service_metrics", {
                    "service": "payment-service", "window_minutes": 5,
                    "offset_minutes": round(rollout_minutes),
                })
            else:
                evidence["metrics_before"] = {"error_rate_percent": None, "no_data": True}
            evidence["features"] = build_live_features(evidence).as_dict()
        model_call = llm or call_llm
        if llm is None and os.getenv("SKIP_LLM_WARMUP") != "1":
            warm_start = time.perf_counter()
            warm = await asyncio.to_thread(model_call, [{"role": "system", "content": "Reply OK.\n/no_think"}])
            warm_duration = time.perf_counter() - warm_start
            logger.info(json.dumps({"kind": "warmup", "duration_seconds": warm_duration, "response": warm}))
        rounds: list[dict[str, Any]] = []
        action_taken: str | None = None
        verification_result = "not attempted"
        timeout = False

        for round_number in (1, 2):
            history = json.dumps(rounds, separators=(",", ":"))
            features = evidence["features"]
            compact_evidence = {
                "trigger": trigger,
                "rollout": {key: evidence["deployments"].get(key)
                            for key in ("rollout_happened", "revision", "previous_revision")},
                "features": features,
                "logs": compact_logs(evidence["logs_5m"]),
                "similar_incidents": evidence["similar_incidents"],
                "actions_and_results": history,
                "round": round_number,
            }
            computed_link = compute_deployment_link(features)
            if VARIANT in {"M2", "M3", "M3F"}:
                if computed_link is None:
                    raise RuntimeError(
                        f"{VARIANT} requires a computed deployment link for rendered facts"
                    )
                prompt = (
                    f"Trigger: {trigger}\n"
                    f"Rollout revision: {evidence['deployments'].get('revision')}; "
                    f"previous revision: {evidence['deployments'].get('previous_revision')}\n"
                    f"{render_facts(features, evidence['deployments'], computed_link)}\n"
                    f"Log evidence: {json.dumps(compact_logs(evidence['logs_5m']))}\n"
                    f"Similar incidents: {json.dumps(evidence['similar_incidents'])}\n"
                    f"Actions and results: {history}\nRound: {round_number}"
                )
            else:
                if VARIANT == "M1":
                    compact_evidence["computed_deployment_link"] = computed_link
                prompt = json.dumps(compact_evidence, separators=(",", ":"))
            call_start = time.perf_counter()
            try:
                raw = await asyncio.to_thread(model_call, [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ], DECISION_SCHEMA)
            except requests.Timeout as error:
                timeout = True
                logger.info(json.dumps({"kind": "llm_timeout", "error": str(error)}))
                break
            duration = time.perf_counter() - call_start
            raw_text = ""
            thinking = False
            valid_first = True
            decision: dict[str, Any] | None = None
            for attempt in range(2):
                message = raw.get("message", {})
                raw_text = str(message.get("content", ""))
                cleaned = strip_thinking(raw_text)
                thinking = thinking or bool(message.get("thinking")) or bool(re.search(r"<think>", raw_text, re.I))
                try:
                    decision = normalize_variant_decision(
                        validate_decision(json.loads(cleaned)), features
                    )
                    break
                except (ValueError, json.JSONDecodeError, TypeError) as error:
                    valid_first = False
                    logger.info(json.dumps({"kind": "decision_rejected", "error": str(error), "raw_text": raw_text}))
                    if attempt == 1:
                        decision = {"evidence_summary": "", "deployment_link": "none",
                                    "other_cause_signals": str(error), "recommended_action": "escalate",
                                    "confidence": 0.0, "reasoning": str(error)}
                        break
                    try:
                        raw = await asyncio.to_thread(model_call, [
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": prompt},
                        ], DECISION_SCHEMA)
                    except requests.Timeout as error:
                        timeout = True
                        logger.info(json.dumps({"kind": "llm_timeout", "error": str(error)}))
                        break
            if decision is None:
                break
            model_record = {"round": round_number, "parsed_output": decision, "raw_text": raw_text,
                            "duration_seconds": duration, "prompt_eval_count": raw.get("prompt_eval_count"),
                            "eval_count": raw.get("eval_count"), "valid_json_first_try": valid_first,
                            "thinking_text_seen": thinking, "done_reason": raw.get("done_reason"),
                            "num_predict": 450, "code_fingerprint": fingerprint,
                            "prompt_chars": len(prompt)}
            model_decisions.append(model_record)
            logger.info(json.dumps({"kind": "raw_model_response", **model_record}, default=str))
            if round_number == 2 and decision["recommended_action"] == "rollback":
                decision["recommended_action"] = "escalate"

            metrics = evidence["metrics_1m"]
            error_rate = metrics.get("error_rate_percent")
            p95_latency = metrics.get("p95_latency_seconds")
            threshold = ((error_rate is not None and float(error_rate) >= 10)
                         or (p95_latency is not None and float(p95_latency) >= 2))
            allowed, reason = gate_action(decision, evidence, round_number, action_taken)
            prompt_count = raw.get("prompt_eval_count")
            if prompt_count is not None and prompt_count >= CONFIG.num_ctx * 0.85:
                allowed = False
                reason = f"GATE OVERRIDE: prompt_eval_count {prompt_count} >= 85% of num_ctx {CONFIG.num_ctx}"
                logger.info(json.dumps({"kind": "prompt_size_guard", "error": reason,
                                        "code_fingerprint": fingerprint}))
            healthy = (not metrics.get("no_data", True)
                       and error_rate is not None and p95_latency is not None
                       and float(error_rate) < 10 and float(p95_latency) < 2)
            final_action = "no_action" if healthy else (
                decision["recommended_action"] if allowed else "escalate")
            event = {"model_recommended": decision["recommended_action"], "gate_result": "allowed" if allowed else "overridden",
                     "final_action": final_action, "reason": reason}
            gate_events.append(event)
            logger.info("GATE OVERRIDE: " + json.dumps(event) if not allowed else json.dumps({"kind": "gate", **event}))
            if final_action == "no_action":
                verification_result = "not needed; metrics healthy"
                break
            if final_action != "rollback" and final_action != "restart":
                break
            if shadow:
                if final_action == "rollback":
                    target = evidence["deployments"].get("previous_revision")
                    await call("rollback_deployment", {"service": "payment-service", "to_revision": target})
                else:
                    await call("restart_workload", {"service": "payment-service"})
                action_taken = final_action if action_taken is None else action_taken + ", " + final_action
                verification_result = "shadow: not executed"
                rounds.append({"action": final_action, "verification": verification_result})
                break
            if final_action == "rollback":
                target = evidence["deployments"].get("previous_revision")
                await call("rollback_deployment", {"service": "payment-service", "to_revision": target})
            else:
                await call("restart_workload", {"service": "payment-service"})
            action_taken = final_action if action_taken is None else action_taken + ", " + final_action
            await call("generate_verification_traffic", {"service": "payment-service", "request_count": 20})
            if fixture_name is None and fixture_data is None:
                await asyncio.sleep(70)
            else:
                await asyncio.sleep(FIXTURE_WAIT)
            verified = await call("get_service_metrics", {"service": "payment-service", "window_minutes": 1})
            recovered = not verified.get("no_data", True) and float(verified.get("error_rate_percent", 100)) < 10 and float(verified.get("p95_latency_seconds", 100)) < 2
            verification_result = "verified" if recovered else f"FAILED: {json.dumps(verified, sort_keys=True)}"
            rounds.append({"action": final_action, "verification": verification_result})
            if recovered:
                break
            if round_number == 2:
                verification_result = "ACTION BUDGET EXHAUSTED - ESCALATING TO HUMAN"

        last = model_decisions[-1]["parsed_output"] if model_decisions else {}
        if shadow and action_taken:
            outcome = "SHADOW_MODE_NO_ACTION_EXECUTED"
        elif timeout or verification_result.startswith("ACTION BUDGET"):
            outcome = "ESCALATED_TO_HUMAN"
        elif action_taken and verification_result == "verified":
            outcome = "AUTONOMOUS_ACTION_TAKEN"
        elif gate_events and gate_events[-1]["final_action"] == "no_action":
            outcome = "NO_ACTION_NEEDED"
        else:
            outcome = "ESCALATED_TO_HUMAN"
        result = {"outcome": outcome, "confidence": last.get("confidence", 1.0 if timeout else 0.0),
                  "cause_hypothesis": last.get("other_cause_signals", "unknown"),
                  "evidence": evidence, "action_taken": action_taken,
                  "verification_result": verification_result,
                  "reasoning": last.get("reasoning", "No model decision was available."),
                  "model_decisions": model_decisions, "gate_events": gate_events,
                  "trace": trace, "duration_seconds": time.perf_counter() - started,
                  "timeout": timeout, "action_log": getattr(backend, "action_log", [])}
        return result
    finally:
        if session is not None:
            await session.__aexit__(None, None, None)
        if stdio_context is not None:
            await stdio_context.__aexit__(None, None, None)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("trigger", nargs="?", default="investigate payment-service")
    parser.add_argument("--log", type=Path, default=Path("agent") / "agent-trace.jsonl")
    parser.add_argument("--fixture", choices=sorted(path.stem for path in FIXTURE_DIR.glob("*.json")))
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--shadow", action="store_true")
    args = parser.parse_args()
    if args.shadow and not args.live:
        parser.error("--shadow requires --live")
    print(json.dumps(asyncio.run(run_agent(args.trigger, args.log, args.fixture,
                                           shadow=args.live and args.shadow)), indent=2, default=str))


if __name__ == "__main__":
    main()
