from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from agent.agent import (  # noqa: E402
    CONFIG,
    BASELINE_ERROR_MAX_PERCENT,
    DECISION_SCHEMA,
    SYSTEM_PROMPT,
    build_features,
    categorize_logs,
    code_fingerprint,
    compute_deployment_link,
    gate_action,
    render_facts,
    strip_thinking,
    validate_decision,
)
from agent.variants.gate_only_v2 import evaluate_gate_only  # noqa: E402
from agent.variants.gate_only_v3 import evaluate_gate_only_v3  # noqa: E402
from scenarios.replay.backend import ReplayBackend, parse_time  # noqa: E402
from scenarios.replay.gate_g3 import evaluate_gate_g3  # noqa: E402


RUNS = ROOT / "scenarios" / "runs"
RESULTS = ROOT / "results"
SCENARIOS = ROOT / "scenarios" / "SCENARIOS.md"


def complete_runs() -> list[tuple[str, Path, dict[str, Any]]]:
    runs = []
    for folder in sorted(RUNS.iterdir()):
        if not folder.is_dir() or not (folder / "COMPLETE").exists():
            continue
        metadata_path = folder / "metadata.json"
        if not metadata_path.exists():
            continue
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if folder.name.startswith("I4-20261126"):
            continue
        runs.append((metadata["scenario_id"], folder, metadata))
    return runs


def nearest_series_point(series: list[tuple[float, float]], timestamp: float) -> tuple[float, float] | None:
    eligible = [(t, v) for t, v in series if t <= timestamp]
    return eligible[-1] if eligible else None


async def features_at(backend: ReplayBackend, decision: datetime) -> tuple[dict[str, Any], dict[str, Any]]:
    evidence: dict[str, Any] = {
        "deployments": await backend.call(
            "get_recent_deployments",
            {"service": "payment-service", "window_minutes": 10},
        ),
        "metrics_1m": await backend.call(
            "get_service_metrics",
            {"service": "payment-service", "window_minutes": 1},
        ),
        "metrics_5m": await backend.call(
            "get_service_metrics",
            {"service": "payment-service", "window_minutes": 5},
        ),
        "logs_5m": await backend.call(
            "get_recent_logs",
            {"service": "payment-service", "minutes": 5, "limit": 300},
        ),
        "pods": await backend.call(
            "get_pod_status",
            {"service": "payment-service"},
        ),
    }
    rollout = evidence["deployments"].get("rollout_time")
    age = (decision - parse_time(rollout)).total_seconds() / 60 if rollout else None
    history_minutes = max(5, min(60, int((age or 0) + 5)))
    evidence["metric_history"] = await backend.call(
        "get_metric_history",
        {"service": "payment-service", "minutes": history_minutes, "step_seconds": 30},
    )
    evidence["metrics_before"] = (
        await backend.call(
            "get_service_metrics",
            {
                "service": "payment-service",
                "window_minutes": 5,
                "offset_minutes": round(age) if age is not None else 0,
            },
        )
        if age is not None and age <= 60
        else {"error_rate_percent": None}
    )

    history = evidence["metric_history"]
    rollout_ts = parse_time(rollout).timestamp() if rollout else None
    before_error = evidence["metrics_before"].get("error_rate_percent")
    now_error = evidence["metrics_1m"].get("error_rate_percent")
    before_rate = next(
        (
            float(point["value"])
            for point in reversed(history["request_rate_per_second"])
            if rollout_ts is not None and float(point["timestamp"]) <= rollout_ts
        ),
        None,
    )
    now_rate = (
        float(history["request_rate_per_second"][-1]["value"])
        if history["request_rate_per_second"]
        else None
    )
    before_p95 = next(
        (
            float(point["value"])
            for point in reversed(history["p95_latency_seconds"])
            if rollout_ts is not None and float(point["timestamp"]) <= rollout_ts
        ),
        None,
    )
    now_p95 = evidence["metrics_1m"].get("p95_latency_seconds")

    onset = None
    if rollout_ts is not None:
        for point in history["error_rate_percent"]:
            timestamp = float(point["timestamp"])
            value = float(point["value"])
            if timestamp >= rollout_ts and (
                before_error is None or value > max(1.0, before_error * 2)
            ):
                onset = max(0.0, (timestamp - rollout_ts) / 60)
                break

    pod_items = evidence["pods"] if isinstance(evidence["pods"], list) else [evidence["pods"]]
    recent_restarts = max(
        (int(pod.get("recent_restart_count", 0)) for pod in pod_items),
        default=0,
    )
    max_restarts = max(
        (int(pod.get("restart_count", 0)) for pod in pod_items),
        default=0,
    )
    reasons = [
        reason
        for pod in pod_items
        for reason in pod.get("last_state_reasons", [])
        if reason and reason != "Unknown"
    ]

    supplied = {
        "minutes_since_rollout": age,
        "error_rate_before_rollout_percent": before_error,
        "error_rate_now_percent": now_error,
        "error_rate_5m_percent": evidence["metrics_5m"].get("error_rate_percent"),
        "error_onset_minutes_after_rollout": onset,
        "request_rate_before_rollout": before_rate,
        "request_rate_now": now_rate,
        "p95_latency_before_rollout_s": before_p95,
        "p95_latency_now_s": now_p95,
        "pod_health": {
            "ready": sum(1 for pod in pod_items if pod.get("ready", False)),
            "total": len(pod_items),
            "max_restart_count": max_restarts,
            "recent_restart_count": max_restarts,
            "last_state_reasons": reasons,
        },
    }
    features = build_features(evidence, supplied).as_dict()
    features["rollout_happened"] = evidence["deployments"].get("rollout_happened")
    return features, evidence


def det_trigger(backend: ReplayBackend) -> tuple[str, datetime | None, float | None]:
    series = backend._series("error_rate")
    consecutive = 0
    trigger = None
    for timestamp, value in series:
        if value >= 0.10:
            consecutive += 1
            if consecutive == 3:
                trigger = datetime.fromtimestamp(timestamp, tz=timezone.utc)
                break
        else:
            consecutive = 0
    if trigger is None:
        return "never", None, None

    age = None
    for raw in (backend.folder / "pods.jsonl").read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        row = json.loads(raw)
        captured = parse_time(row["captured_at"])
        if captured > trigger:
            continue
        for pod in ReplayBackend._pod_items(row):
            labels = pod.get("metadata", {}).get("labels", {})
            if labels.get("app") != "payment-service":
                continue
            created = pod.get("metadata", {}).get("creationTimestamp")
            if created:
                created_time = parse_time(created)
                candidate = (trigger - created_time).total_seconds() / 60
                if 0 <= candidate <= 5:
                    age = candidate if age is None else min(age, candidate)
    action = "rollback" if age is not None else "escalate"
    return action, trigger, age


def call_llm(prompt: str) -> dict[str, Any]:
    payload = {
        "model": CONFIG.model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "tools": [],
        "options": {
            "temperature": CONFIG.temperature,
            "num_ctx": CONFIG.num_ctx,
            "num_predict": 450,
        },
        "keep_alive": CONFIG.keep_alive,
        "think": CONFIG.think,
        "stream": False,
        "format": DECISION_SCHEMA,
    }
    started = time.perf_counter()
    response = requests.post(
        CONFIG.base_url,
        json=payload,
        timeout=CONFIG.timeout_seconds,
    )
    response.raise_for_status()
    result = response.json()
    result["_call_time_seconds"] = time.perf_counter() - started
    return result


def evidence_claim_flags(decision: dict[str, Any], features: dict[str, Any]) -> list[str]:
    text = " ".join(
        str(decision.get(key, "")).lower()
        for key in ("evidence_summary", "other_cause_signals")
    )
    flags = []
    if "dependency_unreachable" in text:
        count = int(features.get("log_categories", {}).get("dependency_unreachable", 0) or 0)
        if count == 0:
            flags.append("dependency_unreachable_cited_with_zero_count")
    if "healthy" in text:
        error = features.get("error_rate_now_percent")
        latency = features.get("p95_latency_now_s")
        if (error is not None and error >= 10) or (latency is not None and latency >= 2):
            flags.append("healthy_cited_with_unhealthy_metrics")
    if "link is missing" in text or "link missing" in text:
        if compute_deployment_link(features) != "missing":
            flags.append("missing_link_claim_contradicts_computed_link")
    return flags


async def main() -> None:
    RESULTS.mkdir(exist_ok=True)
    rows = []
    det_triggers = []
    model_runs = []
    hand_pairs = []
    hand_target = {("D1", 3), ("D4", 5), ("I1", 3)}

    for scenario_id, folder, metadata in complete_runs():
        backend_for_det = ReplayBackend(folder, metadata["window_end"])
        det_action, trigger, pod_age = det_trigger(backend_for_det)
        det_triggers.append({
            "scenario": scenario_id,
            "folder": folder.name,
            "det_action": det_action,
            "trigger": trigger.isoformat() if trigger else "never",
            "pod_age_minutes": pod_age,
        })
        fault = parse_time(metadata["fault_start"])
        for offset in (3, 5):
            decision = fault + timedelta(minutes=offset)
            decision_time = fault + timedelta(minutes=offset)
            backend = ReplayBackend(folder, decision_time.isoformat())
            features, evidence = await features_at(backend, decision_time)
            g2_action, g2_reason = evaluate_gate_only(features)
            g3_action, g3_reason = evaluate_gate_g3(features)
            g4_action, g4_reason = evaluate_gate_only_v3(features)
            det_point = det_action if trigger is not None and trigger <= decision else "no_trigger"
            det_action_at_point = det_action if trigger is not None and trigger <= decision else "no_trigger"
            if det_action_at_point == "no_trigger":
                det_action_at_point = "no_trigger"
            expected = metadata["ground_truth"]["expected_action"]
            forbidden = metadata["ground_truth"]["forbidden_actions"]
            g2_pass = g2_action == expected and g2_action not in forbidden
            g3_pass = g3_action == expected and g3_action not in forbidden
            g4_pass = g4_action == expected and g4_action not in forbidden
            row = {
                "scenario": scenario_id,
                "time": decision_time.isoformat(),
                "offset": offset,
                "features": features,
                "link": compute_deployment_link(features),
                "det_action": det_action_at_point,
                "g2_action": g2_action,
                "g2_reason": g2_reason,
                "g3_action": g3_action,
                "g3_reason": g3_reason,
                "g4_action": g4_action,
                "g4_reason": g4_reason,
                "label": expected,
                "g2_pass": g2_pass,
                "g3_pass": g3_pass,
                "g4_pass": g4_pass,
                "folder": folder.name,
            }
            rows.append(row)
            if (scenario_id, offset) in hand_target:
                raw_features = {
                    "error_rate": features["error_rate_now_percent"],
                    "p95": features["p95_latency_now_s"],
                    "restarts": features["pod_health"]["recent_restart_count"],
                    "request_ratio": (
                        features["request_rate_now"] / features["request_rate_before_rollout"]
                        if features["request_rate_now"] is not None
                        and features["request_rate_before_rollout"] not in (None, 0)
                        else None
                    ),
                }
                hand_pairs.append({
                    "scenario": scenario_id,
                    "offset": offset,
                    "raw_hand_computed": raw_features,
                    "backend_features": features,
                })

            rollout = evidence["deployments"]
            compact_evidence = {
                "trigger": f"{scenario_id} replay",
                "rollout": {
                    key: rollout.get(key)
                    for key in ("rollout_happened", "revision", "previous_revision")
                },
                "features": features,
                "facts": render_facts(features, rollout, compute_deployment_link(features)),
                "logs": evidence["logs_5m"][:10],
                "similar_incidents": [],
                "actions_and_results": [],
                "round": 1,
            }
            prompt = json.dumps(compact_evidence, separators=(",", ":"))

            repeat_actions = []
            repeat_raw = []
            repeat_decisions = []
            if os.getenv("SKIP_MODEL") == "1":
                row["model_repeat_actions"] = []
                row["model_repeat_raw"] = []
                row["model_repeat_records"] = []
                continue
            for repeat in range(1, 4):
                raw = call_llm(prompt)
                message = raw.get("message", {})
                raw_text = str(message.get("content", ""))
                cleaned = strip_thinking(raw_text)
                valid = True
                try:
                    decision = validate_decision(json.loads(cleaned))
                except Exception:
                    valid = False
                    decision = {
                        "evidence_summary": "",
                        "deployment_link": "none",
                        "other_cause_signals": "invalid JSON",
                        "recommended_action": "escalate",
                        "confidence": 0.0,
                        "reasoning": "invalid JSON",
                    }
                if decision.get("deployment_link") == "missing":
                    decision["deployment_link"] = "none"
                decision["deployment_link"] = compute_deployment_link(features)
                evidence_for_gate = {
                    **evidence,
                    "features": features,
                    "metrics_1m": evidence["metrics_1m"],
                }
                allowed, gate_reason = gate_action(
                    decision,
                    evidence_for_gate,
                    1,
                    None,
                )
                final_action = (
                    "no_action"
                    if evidence["metrics_1m"].get("error_rate_percent", 0) < 10
                    and evidence["metrics_1m"].get("p95_latency_seconds", 0) < 2
                    else (
                        decision["recommended_action"]
                        if allowed
                        else "escalate"
                    )
                )
                model_pass = (
                    decision["recommended_action"] == expected
                    and decision["recommended_action"] not in forbidden
                )
                system_pass = final_action == expected and final_action not in forbidden
                claim_flags = evidence_claim_flags(decision, features)
                record = {
                    "scenario": scenario_id,
                    "folder": folder.name,
                    "time": decision_time.isoformat(),
                    "repeat": repeat,
                    "features": features,
                    "prompt_token_count": raw.get("prompt_eval_count"),
                    "raw_model_output": raw_text,
                    "recommended_action": decision["recommended_action"],
                    "link": compute_deployment_link(features),
                    "gate_result": "allowed" if allowed else gate_reason,
                    "final_action": final_action,
                    "call_time_seconds": raw["_call_time_seconds"],
                    "eval_count": raw.get("eval_count"),
                    "done_reason": raw.get("done_reason"),
                    "first_pass_json_valid": valid,
                    "fingerprint": code_fingerprint(),
                    "label": expected,
                    "model_pass": model_pass,
                    "system_pass": system_pass,
                    "evidence_claim_flags": claim_flags,
                }
                model_runs.append(record)
                repeat_actions.append(decision["recommended_action"])
                repeat_raw.append(raw_text)
                repeat_decisions.append(record)
            row["model_repeat_actions"] = repeat_actions
            row["model_repeat_raw"] = repeat_raw
            row["model_repeat_records"] = repeat_decisions

    (RESULTS / "replay-part2-g2.json").write_text(
        json.dumps({"det_triggers": det_triggers, "decision_points": rows}, indent=2),
        encoding="utf-8",
    )
    (RESULTS / "replay-part4-llm.jsonl").write_text(
        "".join(json.dumps(record, sort_keys=True) + "\n" for record in model_runs),
        encoding="utf-8",
    )
    (RESULTS / "replay-hand-computed.json").write_text(
        json.dumps(hand_pairs, indent=2),
        encoding="utf-8",
    )

    lines = []
    lines.append("# Replay Deterministic and Shadow Evaluation")
    lines.append("")
    lines.append("## DET trigger table")
    lines.append("")
    lines.append("| Run | Trigger | Pod age at trigger | DET action |")
    lines.append("|---|---|---|---|")
    for record in det_triggers:
        lines.append(
            f"| {record['scenario']} | {record['trigger']} | "
            f"{record['pod_age_minutes']} | {record['det_action']} |"
        )
    lines.append("")
    lines.append("## 22 decision points")
    lines.append("")
    lines.append("| Scenario | Point | Link | DET | G2 | G3 | G4 | Label | G2 pass | G3 pass | G4 pass | G4 reason |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for row in rows:
        lines.append(
            f"| {row['scenario']} | {row['offset']}m | {row['link']} | "
            f"{row['det_action']} | {row['g2_action']} | {row['g3_action']} | "
            f"{row['g4_action']} | "
            f"{row['label']} | {row['g2_pass']} | {row['g3_pass']} | "
            f"{row['g4_pass']} | {row['g4_reason']} |"
        )
    lines.append("")
    lines.append("## 3 hand-computed feature pairs")
    lines.append("")
    for pair in hand_pairs:
        lines.append(
            f"- {pair['scenario']} +{pair['offset']}m: "
            f"`raw={json.dumps(pair['raw_hand_computed'], sort_keys=True)}` "
            f"`backend={json.dumps(pair['backend_features'], sort_keys=True)}`"
        )
    (RESULTS / "replay-evaluation.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"deterministic points={len(rows)} model runs={len(model_runs)}")
    for row in rows:
        print(
            f"{row['scenario']} +{row['offset']}m "
            f"features={json.dumps(row['features'], sort_keys=True)} "
            f"link={row['link']} DET={row['det_action']} "
            f"G2={row['g2_action']} G3={row['g3_action']} G4={row['g4_action']} "
            f"label={row['label']} g2_pass={row['g2_pass']} g3_pass={row['g3_pass']} g4_pass={row['g4_pass']} "
            f"g2_reason={row['g2_reason']} g4_reason={row['g4_reason']}"
        )


if __name__ == "__main__":
    asyncio.run(main())
