"""Deterministic feature-only baseline for the deployment decision table.

The rules mirror the system prompt without using a model:
* a recent rollout with low pre-rollout errors and onset in the first
  ten minutes is a strong deployment link;
* an existing rollout that fails those timing/baseline conditions is weak;
* no rollout is none;
* dependency, OOM, exception, and configuration logs, a sharp traffic
  increase, and errors already present before rollout are independent
  other-cause signals;
* healthy error and latency metrics produce no_action;
* rollback is allowed only for a strong link, no independent cause, an
  unhealthy metric, and the gate's confidence threshold.
The feature dictionary may carry ``rollout_happened`` and ``confidence``;
when absent, rollout presence is inferred from rollout age and confidence
defaults to 1.0 because this baseline has no model confidence estimate.
"""

from __future__ import annotations

from typing import Any


def rule_decision(features: dict[str, Any]) -> dict[str, str]:
    rollout = features.get("rollout_happened")
    if rollout is None:
        rollout = features.get("minutes_since_rollout") is not None

    onset = features.get("error_onset_minutes_after_rollout")
    baseline = features.get("error_rate_before_rollout_percent")
    strong = bool(
        rollout
        and baseline is not None
        and float(baseline) < 5
        and onset is not None
        and 0 <= float(onset) <= 10
    )
    link = "strong" if strong else ("weak" if rollout else "none")

    logs = features.get("log_categories") or {}
    independent_logs = any(
        int(logs.get(category, 0) or 0) > 0
        for category in ("dependency_unreachable", "oom", "exception", "config")
    )
    before_rollout = bool(
        baseline is not None and float(baseline) >= 5
    )
    before_rate = features.get("request_rate_before_rollout")
    now_rate = features.get("request_rate_now")
    traffic_spike = bool(
        before_rate not in (None, 0)
        and now_rate is not None
        and float(now_rate) >= float(before_rate) * 1.5
    )
    other_cause = independent_logs or before_rollout or traffic_spike

    error_now = features.get("error_rate_now_percent")
    latency_now = features.get("p95_latency_now_s")
    healthy = (
        error_now is not None
        and float(error_now) < 10
        and latency_now is not None
        and float(latency_now) < 2
    )
    if healthy:
        action = "no_action"
    else:
        confidence = float(features.get("confidence", 1.0))
        action = (
            "rollback"
            if strong and not other_cause and confidence >= 0.7
            else "escalate"
        )
    return {"deployment_link": link, "recommended_action": action}
