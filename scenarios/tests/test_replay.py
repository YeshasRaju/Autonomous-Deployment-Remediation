from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from scenarios.replay.backend import ReplayBackend, parse_time
from scenarios.replay.gate_g3 import evaluate_gate_g3, pod_crash_unhealthy


ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "scenarios" / "runs"


def test_replay_rejects_lookahead() -> None:
    backend = ReplayBackend(
        RUNS / "D1-20261127T200431Z",
        "2026-11-27T20:14:38.506522Z",
    )

    with pytest.raises(RuntimeError, match="replay: query beyond decision time"):
        asyncio.run(backend.call(
            "get_service_metrics",
            {"service": "payment-service", "window_minutes": 5, "offset_minutes": -1},
        ))


def test_replay_decision_is_deterministic() -> None:
    folder = RUNS / "D4-20261126T101906Z"
    backend = ReplayBackend(folder, "2026-11-26T10:31:14.277759Z")
    first = asyncio.run(backend.call(
        "get_service_metrics",
        {"service": "payment-service", "window_minutes": 5},
    ))
    backend2 = ReplayBackend(folder, "2026-11-26T10:31:14.277759Z")
    second = asyncio.run(backend2.call(
        "get_service_metrics",
        {"service": "payment-service", "window_minutes": 5},
    ))
    assert first == second


@pytest.mark.parametrize(
    ("restart_count", "reasons", "expected"),
    [
        (1, ["OOMKilled"], False),
        (2, ["OOMKilled"], True),
        (1, ["Error"], False),
        (2, ["Error"], True),
        (2, ["Completed"], False),
    ],
)
def test_g3_crash_boundaries(restart_count: int, reasons: list[str], expected: bool) -> None:
    features = {
        "pod_health": {
            "max_restart_count": restart_count,
            "last_state_reasons": reasons,
        }
    }
    assert pod_crash_unhealthy(features) is expected


def test_g3_two_restarts_older_than_fifteen_minutes() -> None:
    features = {
        "pod_health": {
            "max_restart_count": 2,
            "recent_restart_count": 0,
            "last_state_reasons": ["OOMKilled"],
        },
        "data_quality_flags": ["restart_timing_unavailable"],
    }
    assert not pod_crash_unhealthy(features)


def test_replay_newest_logs_backward_merge_and_cap(tmp_path: Path) -> None:
    run = tmp_path
    run.mkdir(exist_ok=True)
    (run / "metadata.json").write_text(json.dumps({}), encoding="utf-8")
    (run / "prometheus.json").write_text(json.dumps({"queries": {}}), encoding="utf-8")
    (run / "loki.jsonl").write_text(
        "".join(
            json.dumps({
                "timestamp_ns": 1_700_000_000_000_000_000 + i,
                "line": "error line" if i >= 1960 else f"access {i}",
            }) + "\n"
            for i in range(2000)
        ),
        encoding="utf-8",
    )
    backend = ReplayBackend(run, "2023-11-14T22:13:21+00:00")
    # A five-minute window is guaranteed to include synthetic entries here.
    backend.decision_time = parse_time("2023-11-14T22:13:21+00:00")
    lines = asyncio.run(backend.call(
        "get_recent_logs",
        {"service": "payment-service", "minutes": 5, "limit": 300},
    ))
    assert len(lines) == 300
    assert sum(line.startswith("error") for line in lines) == 40


def test_source_log_retrieval_has_no_positive_keyword_filter() -> None:
    server = (ROOT / "mcp-server" / "server.py").read_text(encoding="utf-8")
    assert '"direction": "backward"' in server
    assert "|=" not in server
