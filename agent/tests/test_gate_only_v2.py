from agent.agent import ONSET_STRONG_MAX_MIN, TRAFFIC_SPIKE_RATIO
from agent.variants.gate_only_v2 import evaluate_gate_only, gate_only_decision


def valid_features(**overrides):
    features = {
        "rollout_happened": True,
        "minutes_since_rollout": 1.0,
        "error_rate_before_rollout_percent": 0.5,
        "error_onset_minutes_after_rollout": 1.0,
        "request_rate_before_rollout": 2.0,
        "request_rate_now": 2.2,
        "error_rate_now_percent": 25.0,
        "p95_latency_now_s": 3.0,
        "log_categories": {"dependency_unreachable": 0, "timeout": 1},
    }
    features.update(overrides)
    return features


def test_g2_allows_only_strong_unhealthy_rollout():
    assert gate_only_decision(valid_features()) == "rollback"
    assert gate_only_decision(valid_features(rollout_happened=False)) == "escalate"
    assert gate_only_decision(valid_features(error_rate_before_rollout_percent=None)) == "escalate"


def test_g2_veto_reason_names_all_applicable_protections():
    action, reason = evaluate_gate_only(valid_features(
        error_onset_minutes_after_rollout=ONSET_STRONG_MAX_MIN + 1,
        request_rate_now=2 * TRAFFIC_SPIKE_RATIO,
    ))
    assert action == "escalate"
    assert "error onset more than" in reason
    assert "request rate rose sharply" in reason


def test_g2_healthy_service_needs_no_error_logs():
    assert gate_only_decision(valid_features(
        error_rate_now_percent=2.0,
        p95_latency_now_s=0.5,
        log_categories={"dependency_unreachable": 0, "timeout": 0},
    )) == "no_action"
