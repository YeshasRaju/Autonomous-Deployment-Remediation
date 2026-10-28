import asyncio
import json
import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from agent.agent import McpBackend, ScriptedLLM, build_live_features, run_agent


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
    assert features.pod_health["max_restart_count"] == 2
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
