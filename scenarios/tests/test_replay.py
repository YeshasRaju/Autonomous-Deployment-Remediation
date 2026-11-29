from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from scenarios.replay.backend import ReplayBackend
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
