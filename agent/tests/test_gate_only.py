from __future__ import annotations

from agent.variants.gate_only import gate_only_decision


def features(**overrides):
    value = {
        "rollout_happened": True,
        "minutes_since_rollout": 1.0,
        "error_rate_before_rollout_percent": 0.5,
        "error_onset_minutes_after_rollout": 1.0,
        "error_rate_now_percent": 25.0,
        "p95_latency_now_s": 3.0,
        "log_categories": {"dependency_unreachable": 0, "timeout": 1},
    }
    value.update(overrides)
    return value


def test_rollback_requires_full_code_gate():
    assert gate_only_decision(features()) == "rollback"
    assert gate_only_decision(features(rollout_happened=False)) == "escalate"
    assert gate_only_decision(features(error_onset_minutes_after_rollout=10.1)) == "escalate"
    assert gate_only_decision(
        features(log_categories={"dependency_unreachable": 1})
    ) == "escalate"


def test_healthy_service_needs_no_recent_categorized_errors():
    healthy = features(
        error_rate_now_percent=2.0,
        p95_latency_now_s=0.5,
        log_categories={"dependency_unreachable": 0, "timeout": 0},
    )
    assert gate_only_decision(healthy) == "no_action"
    assert gate_only_decision(
        {**healthy, "log_categories": {"dependency_unreachable": 0, "timeout": 1}}
    ) == "escalate"


def test_unhealthy_without_full_link_escalates():
    assert gate_only_decision(features(error_rate_before_rollout_percent=None)) == "escalate"
