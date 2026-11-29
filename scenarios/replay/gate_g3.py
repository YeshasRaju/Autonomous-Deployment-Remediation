from __future__ import annotations

from typing import Any

from agent.agent import (
    BASELINE_ERROR_MAX_PERCENT,
    ONSET_STRONG_MAX_MIN,
    TRAFFIC_SPIKE_RATIO,
    compute_deployment_link,
)


_ERROR_LOG_CATEGORIES = (
    "dependency_unreachable",
    "timeout",
    "oom",
    "exception",
    "config",
)


def pod_crash_unhealthy(features: dict[str, Any]) -> bool:
    pod_health = features.get("pod_health") or {}
    recent_restarts = int(
        pod_health.get(
            "recent_restart_count",
            pod_health.get("max_restart_count", 0),
        )
        or 0
    )
    reasons = pod_health.get("last_state_reasons") or []
    return (
        recent_restarts >= 2
        and any(reason in {"OOMKilled", "Error"} for reason in reasons)
    )


def evaluate_gate_g3(features: dict[str, Any]) -> tuple[str, str]:
    error_rate = features.get("error_rate_now_percent")
    latency = features.get("p95_latency_now_s")
    logs = features.get("log_categories") or {}
    recent_errors = any(
        int(logs.get(name, 0) or 0) > 0 for name in _ERROR_LOG_CATEGORIES
    )
    crash_unhealthy = pod_crash_unhealthy(features)

    healthy = (
        error_rate is not None
        and latency is not None
        and float(error_rate) < 10
        and float(latency) < 2
        and not recent_errors
        and not crash_unhealthy
    )
    if healthy:
        return "no_action", "healthy metrics, no categorized error logs, and no qualifying pod crashes"

    rollout = features.get("rollout_happened")
    if rollout is None:
        rollout = features.get("minutes_since_rollout") is not None
    if rollout is not True:
        return "escalate", "no recent rollout"

    missing = [
        name
        for name in (
            "minutes_since_rollout",
            "error_rate_before_rollout_percent",
            "error_onset_minutes_after_rollout",
        )
        if features.get(name) is None
    ]
    if missing:
        return "escalate", "required rollout baseline/onset missing: " + ", ".join(missing)

    vetoes = []
    onset = float(features["error_onset_minutes_after_rollout"])
    baseline = float(features["error_rate_before_rollout_percent"])
    request_before = features.get("request_rate_before_rollout")
    request_now = features.get("request_rate_now")
    dependency_count = int(logs.get("dependency_unreachable", 0) or 0)

    if onset < 0:
        vetoes.append("error onset before rollout")
    elif onset > ONSET_STRONG_MAX_MIN:
        vetoes.append(
            f"error onset more than {ONSET_STRONG_MAX_MIN} minutes after rollout"
        )
    if baseline >= BASELINE_ERROR_MAX_PERCENT:
        vetoes.append(
            f"baseline error rate at or above {BASELINE_ERROR_MAX_PERCENT}%"
        )
    if (
        request_before is not None
        and request_now is not None
        and float(request_before) > 0
        and float(request_now) / float(request_before) >= TRAFFIC_SPIKE_RATIO
    ):
        vetoes.append(
            f"request rate rose sharply (ratio >= {TRAFFIC_SPIKE_RATIO})"
        )
    if dependency_count > 0:
        vetoes.append("dependency unreachable signal")

    threshold = (
        error_rate is not None and float(error_rate) >= 10
    ) or (
        latency is not None and float(latency) >= 2
    ) or crash_unhealthy
    if not threshold:
        vetoes.append("unhealthy metric threshold not met")
    link = compute_deployment_link(features)
    if link != "strong":
        vetoes.append(f"computed deployment link is {link}")
    if vetoes:
        return "escalate", "GATE OVERRIDE: " + "; ".join(vetoes)
    return "rollback", "policy conditions satisfied"
