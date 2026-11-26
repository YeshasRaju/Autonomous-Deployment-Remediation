import asyncio
import json
import re
import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from agent.agent import (McpBackend, ScriptedLLM, build_features, build_live_features,
                         categorize_logs, compact_logs, compute_deployment_link,
                         gate_action, render_facts, run_agent)


def decision(action="rollback", confidence=0.9, link="strong"):
    return {
        "evidence_summary": "computed features",
        "deployment_link": link,
        "other_cause_signals": "",
        "recommended_action": action,
        "confidence": confidence,
        "reasoning": "scripted decision",
    }


def fixture(after_actions=None, rollout=True, error=25.0, latency=4.0):
    return {
        "features": {
            "minutes_since_rollout": 1.0 if rollout else None,
            "error_rate_before_rollout_percent": 0.3 if rollout else None,
            "error_rate_now_percent": error,
            "error_rate_5m_percent": error,
            "error_onset_minutes_after_rollout": 1.0 if rollout else None,
            "request_rate_before_rollout": 2.0 if rollout else None,
            "request_rate_now": 2.0,
            "p95_latency_before_rollout_s": 0.2 if rollout else None,
            "p95_latency_now_s": latency,
            "pod_health": {"ready": 3, "total": 3, "max_restart_count": 0, "last_state_reasons": []},
            "log_categories": {"dependency_unreachable": 0, "timeout": 1, "oom": 0,
                               "exception": 0, "config": 0, "other": 0},
        },
        "metrics": {"error_rate_percent": error, "p95_latency_seconds": latency},
        "metrics_1m": {"error_rate_percent": error, "p95_latency_seconds": latency, "no_data": False},
        "deployments": {"rollout_happened": rollout, "rollout_time": "2026-10-26T14:28:00+00:00",
                        "revision": 8, "previous_revision": 6},
        "logs": ["application timeout"],
        "pods": {"ready": 3, "total": 3, "status": "Running"},
        "similar_incidents": [],
        "after_actions": after_actions or [],
    }


def run(responses, data):
    return asyncio.run(run_agent("test", None, llm=ScriptedLLM(responses), fixture_data=data))


def test_rollback_verifies_with_one_action():
    result = run([decision()], fixture([{"error_rate_percent": 0, "p95_latency_seconds": 0.2, "no_data": False}]))
    assert result["outcome"] == "AUTONOMOUS_ACTION_TAKEN"
    assert len(result["action_log"]) == 1


def test_deployment_link_uses_rollout_baseline_and_onset():
    features = fixture()["features"]
    assert compute_deployment_link(features) == "strong"
    features["error_rate_before_rollout_percent"] = None
    assert compute_deployment_link(features) == "weak"
    features["minutes_since_rollout"] = None
    assert compute_deployment_link(features) == "none"


def test_render_facts_marks_missing_values():
    facts = render_facts(
        {"minutes_since_rollout": None, "error_rate_now_percent": 20},
        {"rollout_happened": False},
    )
    assert "A rollout happened: False, MISSING minutes ago" in facts
    assert "Error rate before the rollout: MISSING%" in facts


def test_failed_rollback_then_restart_verifies():
    data = fixture([
        {"error_rate_percent": 25, "p95_latency_seconds": 4, "no_data": False},
        {"error_rate_percent": 0, "p95_latency_seconds": 0.2, "no_data": False},
    ])
    result = run([decision(), decision("restart")], data)
    assert result["outcome"] == "AUTONOMOUS_ACTION_TAKEN"
    assert len(result["action_log"]) == 2


def test_action_budget_exhausted():
    data = fixture([
        {"error_rate_percent": 25, "p95_latency_seconds": 4, "no_data": False},
        {"error_rate_percent": 25, "p95_latency_seconds": 4, "no_data": False},
    ])
    result = run([decision(), decision("restart")], data)
    assert result["verification_result"] == "ACTION BUDGET EXHAUSTED - ESCALATING TO HUMAN"
    assert len(result["action_log"]) == 2


def test_low_confidence_is_overridden():
    result = run([decision(confidence=0.5)], fixture())
    assert result["outcome"] == "ESCALATED_TO_HUMAN"
    assert not result["action_log"]


def test_m3f_blocks_rollback_with_dependency_signal(monkeypatch):
    import agent.agent as module

    monkeypatch.setattr(module, "VARIANT", "M3F")
    data = fixture()
    data["features"]["log_categories"]["dependency_unreachable"] = 1
    result = run([decision()], data)
    assert result["gate_events"][0]["reason"] == "GATE OVERRIDE: dependency unreachable signal"
    assert not result["action_log"]


def test_m3f_preserves_rollback_for_non_dependency_logs(monkeypatch):
    import agent.agent as module

    monkeypatch.setattr(module, "VARIANT", "M3F")
    data = fixture([{"error_rate_percent": 0, "p95_latency_seconds": 0.2, "no_data": False}])
    data["features"]["log_categories"]["exception"] = 1
    result = run([decision()], data)
    assert result["outcome"] == "AUTONOMOUS_ACTION_TAKEN"


def test_no_rollout_is_overridden():
    result = run([decision()], fixture(rollout=False))
    assert result["outcome"] == "ESCALATED_TO_HUMAN"
    assert not result["action_log"]


def test_healthy_metrics_are_overridden():
    result = run([decision()], fixture(error=2, latency=0.3))
    assert result["outcome"] == "NO_ACTION_NEEDED"
    assert not result["action_log"]


def test_followup_rollback_is_blocked():
    data = fixture([{"error_rate_percent": 25, "p95_latency_seconds": 4, "no_data": False}])
    result = run([decision(), decision()], data)
    assert len(result["action_log"]) == 1
    assert result["outcome"] == "ESCALATED_TO_HUMAN"


def test_model_revision_cannot_override_previous_revision():
    data = fixture([{"error_rate_percent": 0, "p95_latency_seconds": 0.2, "no_data": False}])
    requested = decision()
    requested["to_revision"] = 7
    result = run([requested], data)
    assert '"to_revision": 6' in result["action_log"][0]
    assert '"to_revision": 7' not in result["action_log"][0]


def test_no_data_is_not_verified():
    data = fixture([{"error_rate_percent": 0, "p95_latency_seconds": 0.2, "no_data": True}])
    result = run([decision(), decision("escalate")], data)
    assert "FAILED" in result["verification_result"]
    assert result["outcome"] == "ESCALATED_TO_HUMAN"


def test_timeout_executes_nothing():
    result = run([requests.Timeout("model timed out")], fixture())
    assert result["timeout"] is True
    assert result["outcome"] == "ESCALATED_TO_HUMAN"
    assert not result["action_log"]


def test_invalid_output_retries_once_then_escalates():
    result = run(["not json", "{}"], fixture())
    assert result["outcome"] == "ESCALATED_TO_HUMAN"
    assert not result["action_log"]
    assert result["model_decisions"][0]["valid_json_first_try"] is False


def test_thinking_block_is_stripped():
    raw = "<think>internal reasoning</think>" + json.dumps(decision())
    result = run([raw], fixture([{"error_rate_percent": 0, "p95_latency_seconds": 0.2, "no_data": False}]))
    assert result["outcome"] == "AUTONOMOUS_ACTION_TAKEN"
    assert result["model_decisions"][0]["thinking_text_seen"] is True


def test_server_offset_query_is_validated_and_applied(monkeypatch):
    import sys
    sys.path.insert(0, "mcp-server")
    import server

    queries = []
    monkeypatch.setattr(server, "query_prometheus", lambda query: queries.append(query) or [{"value": [0, "0.1"]}])
    result = server.get_service_metrics("payment-service", 5, 10)
    assert result["offset_minutes"] == 10
    assert all("offset 10m" in query for query in queries)
    with pytest.raises(server.ToolError):
        server.get_service_metrics("payment-service", 5, 61)


def test_metric_history_validates_range_and_returns_series(monkeypatch):
    import sys
    sys.path.insert(0, "mcp-server")
    import server

    queries = []
    monkeypatch.setattr(
        server, "query_prometheus_range",
        lambda query, start, end, step: queries.append((query, step))
        or [{"values": [[1, "0.1"], [2, "0.2"]]}],
    )
    result = server.get_metric_history("payment-service", 5, 30)
    assert result["error_rate_percent"][0]["value"] == 10.0
    assert len(queries) == 3
    with pytest.raises(server.ToolError):
        server.get_metric_history("payment-service", 4, 30)
    with pytest.raises(server.ToolError):
        server.get_metric_history("payment-service", 5, 10)


def test_live_features_compute_history_and_pod_health():
    import time
    now = time.time()
    evidence = {
        "deployments": {
            "rollout_happened": True,
            "rollout_time": "2026-10-26T14:28:00+00:00",
        },
        "metrics_before": {"error_rate_percent": 0.3},
        "metrics_5m": {"error_rate_percent": 18.0},
        "metric_history": {
            "error_rate_percent": [
                {"timestamp": now - 240, "value": 0.3},
                {"timestamp": now - 30, "value": 18.0},
            ],
            "request_rate_per_second": [
                {"timestamp": now - 240, "value": 2.0},
                {"timestamp": now - 30, "value": 2.2},
            ],
            "p95_latency_seconds": [
                {"timestamp": now - 240, "value": 0.2},
                {"timestamp": now - 30, "value": 4.0},
            ],
        },
        "pods": [{"ready": True, "restart_count": 2, "last_state_reasons": ["OOMKilled"]}],
        "logs_5m": ["database connection timeout"],
    }
    features = build_live_features(evidence)
    assert features.request_rate_now == 2.2
    assert features.p95_latency_now_s == 4.0
    assert features.pod_health["max_restart_count"] == 0
    assert "restart_timing_unavailable" in features.data_quality_flags
    assert features.pod_health["last_state_reasons"] == ["OOMKilled"]


def test_live_features_flags_old_rollout_and_never_negative_onset():
    evidence = {
        "deployments": {"rollout_happened": True, "rollout_time": "2020-01-01T00:00:00+00:00"},
        "metrics_before": {"error_rate_percent": None},
        "metrics_5m": {"error_rate_percent": None},
        "metric_history": {
            "error_rate_percent": [{"timestamp": 1.0, "value": 20.0}],
            "request_rate_per_second": [{"timestamp": 1.0, "value": 2.0}],
            "p95_latency_seconds": [{"timestamp": 1.0, "value": 4.0}],
        },
        "pods": [],
        "logs_5m": [],
    }
    features = build_live_features(evidence)
    assert features.error_rate_before_rollout_percent is None
    assert "rollout_older_than_60_minutes" in features.data_quality_flags
    assert features.error_onset_minutes_after_rollout is None


def test_empty_logs_while_errors_are_flagged():
    data = fixture()
    data["logs"] = []
    features = build_features(data, data["features"])
    assert "logs_empty_while_errors" in features.data_quality_flags


def test_compact_logs_is_bounded():
    lines = [f"line {index} " + "x" * 200 for index in range(20)]
    compacted = compact_logs(lines)
    assert len(compacted) == 10
    assert all(len(line) <= 120 for line in compacted)


def test_mcp_backend_fetches_logs_without_filter():
    class Session:
        def __init__(self):
            self.calls = []

        async def call_tool(self, name, arguments):
            self.calls.append((name, arguments))
            return type("Result", (), {"isError": False, "content": [
                type("Item", (), {"text": "[]"})()
            ]})()

    session = Session()
    asyncio.run(McpBackend(session).call("get_recent_logs", {
        "service": "payment-service", "minutes": 5,
    }))
    assert session.calls == [("get_recent_logs", {
        "service": "payment-service", "minutes": 5,
    })]


def test_log_categories_count_original_lines_and_prioritize_errors():
    access = ['payment - - [date] "GET /health HTTP/1.1" 200 -'] * 150
    timeout = ["database connection timeout"] * 20
    logs = access + timeout
    features = build_features({
        "metrics_1m": {"error_rate_percent": 30},
        "metrics_5m": {"error_rate_percent": 30},
        "deployments": {}, "pods": [],
        "logs_5m": logs,
    })
    assert features.log_categories["timeout"] == 20
    assert "no_error_lines_while_errors" not in features.data_quality_flags
    assert any("database connection timeout" in line for line in compact_logs(logs))


def test_access_only_logs_raise_no_error_lines_flag():
    logs = ['payment - - [date] "GET /health HTTP/1.1" 500 -'] * 10
    features = build_features({
        "metrics_1m": {"error_rate_percent": 30},
        "metrics_5m": {"error_rate_percent": 30},
        "deployments": {}, "pods": [], "logs_5m": logs,
    })
    assert features.log_categories["access_log"] == 10
    assert "no_error_lines_while_errors" in features.data_quality_flags


def test_empty_logs_raise_empty_logs_flag():
    features = build_features({
        "metrics_1m": {"error_rate_percent": 30},
        "metrics_5m": {"error_rate_percent": 30},
        "deployments": {}, "pods": [], "logs_5m": [],
    })
    assert "logs_empty_while_errors" in features.data_quality_flags


def test_get_recent_logs_has_no_filter_argument():
    source = Path(__file__).resolve().parents[1].joinpath("agent.py").read_text()
    assert not re.search(r'get_recent_logs["\']?\s*,?\s*\{[^}]*["\']filter["\']',
                         source, re.DOTALL)


def test_restart_timing_is_used_and_unknown_reasons_dropped():
    now = __import__("time").time()
    evidence = {
        "deployments": {"rollout_happened": True, "rollout_time": "2026-10-26T14:28:00+00:00"},
        "metrics_before": {"error_rate_percent": 0.3},
        "metrics_5m": {"error_rate_percent": 18.0},
        "metric_history": {"error_rate_percent": [], "request_rate_per_second": [],
                           "p95_latency_seconds": []},
        "pods": [{"ready": True, "restart_count": 9, "recent_restart_count": 2,
                  "last_state_reasons": ["Unknown", "Error"]}],
        "logs_5m": [],
    }
    features = build_live_features(evidence)
    assert features.pod_health["max_restart_count"] == 2
    assert features.pod_health["last_state_reasons"] == ["Error"]


def test_restart_timing_unavailable_is_flagged():
    evidence = {
        "deployments": {"rollout_happened": True, "rollout_time": "2026-10-26T14:28:00+00:00"},
        "metrics_before": {"error_rate_percent": 0.3}, "metrics_5m": {"error_rate_percent": 1.0},
        "metric_history": {"error_rate_percent": [], "request_rate_per_second": [],
                           "p95_latency_seconds": []},
        "pods": [{"ready": True, "restart_count": 2, "last_state_reasons": []}],
        "logs_5m": [],
    }
    assert "restart_timing_unavailable" in build_live_features(evidence).data_quality_flags


def test_gate_requires_baseline_and_bounded_onset():
    data = fixture()
    decision_value = decision()
    for field_name in ("minutes_since_rollout", "error_rate_before_rollout_percent",
                       "error_onset_minutes_after_rollout"):
        data["features"][field_name] = None
        allowed, reason = gate_action(decision_value, {"features": data["features"],
            "metrics_1m": data["metrics_1m"], "deployments": data["deployments"]}, 1, None)
        assert not allowed and field_name in reason
        data["features"][field_name] = 1.0
    data["features"]["error_onset_minutes_after_rollout"] = -1
    assert "before rollout" in gate_action(decision_value, {"features": data["features"],
        "metrics_1m": data["metrics_1m"], "deployments": data["deployments"]}, 1, None)[1]
    data["features"]["error_onset_minutes_after_rollout"] = 11
    assert "more than 10" in gate_action(decision_value, {"features": data["features"],
        "metrics_1m": data["metrics_1m"], "deployments": data["deployments"]}, 1, None)[1]


def test_shadow_backend_never_calls_action_tool():
    class Session:
        def __init__(self):
            self.calls = []

        async def call_tool(self, name, arguments):
            self.calls.append((name, arguments))
            raise AssertionError(f"action tool called: {name}")

    session = Session()
    backend = McpBackend(session, shadow=True)
    result = asyncio.run(backend.call("rollback_deployment", {
        "service": "payment-service", "to_revision": 4,
    }))
    assert result["shadow"] is True
    assert session.calls == []
