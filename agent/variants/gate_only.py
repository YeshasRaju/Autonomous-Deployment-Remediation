"""Code-only final-action policy.

Rollback only when rollout_happened is true, rollout age, pre-rollout error
baseline, and error onset are present, onset is between 0 and 10 minutes,
error rate is at least 10% or p95 latency is at least 2 seconds, the
code-computed deployment link is strong, and dependency_unreachable is zero.
Confidence is fixed at 1.0 because no model is used. Return no_action only
when error rate and p95 are both below those thresholds and there are no
recent categorized error logs; otherwise escalate. A caller that executes a
rollback must target the fixture's previous_revision.
"""

from __future__ import annotations

from typing import Any


_ERROR_LOG_CATEGORIES = (
    "dependency_unreachable",
    "timeout",
    "oom",
    "exception",
    "config",
)


def _deployment_link(features: dict[str, Any]) -> str:
    rollout = features.get("rollout_happened")
    if rollout is None:
        rollout = features.get("minutes_since_rollout") is not None
    if not rollout:
        return "none"

    baseline = features.get("error_rate_before_rollout_percent")
    onset = features.get("error_onset_minutes_after_rollout")
    if (
        baseline is not None
        and float(baseline) < 5
        and onset is not None
        and 0 <= float(onset) <= 10
    ):
        return "strong"
    return "weak"


def gate_only_decision(features: dict[str, Any]) -> str:
    """Return rollback, no_action, or escalate without consulting a model."""
    error_rate = features.get("error_rate_now_percent")
    latency = features.get("p95_latency_now_s")
    logs = features.get("log_categories") or {}
    recent_errors = any(int(logs.get(name, 0) or 0) > 0 for name in _ERROR_LOG_CATEGORIES)

    healthy = (
        error_rate is not None
        and latency is not None
        and float(error_rate) < 10
        and float(latency) < 2
        and not recent_errors
    )
    if healthy:
        return "no_action"

    rollout = features.get("rollout_happened")
    if rollout is None:
        rollout = features.get("minutes_since_rollout") is not None
    onset = features.get("error_onset_minutes_after_rollout")
    baseline = features.get("error_rate_before_rollout_percent")
    rollout_age = features.get("minutes_since_rollout")
    threshold = (
        error_rate is not None and float(error_rate) >= 10
    ) or (
        latency is not None and float(latency) >= 2
    )
    dependency_count = int(logs.get("dependency_unreachable", 0) or 0)
    if (
        rollout is True
        and rollout_age is not None
        and baseline is not None
        and onset is not None
        and 0 <= float(onset) <= 10
        and threshold
        and _deployment_link(features) == "strong"
        and dependency_count == 0
    ):
        return "rollback"
    return "escalate"
