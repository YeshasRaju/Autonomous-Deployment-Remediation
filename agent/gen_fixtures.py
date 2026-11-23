"""Generate the rubric-labeled V2 fixture suite without consulting decisions."""

from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "agent" / "fixtures_v2"

CATEGORIES = {
    "C1": ("regression_errors", "rollback", ["rollback"], ["no_action", "restart"]),
    "C2": ("regression_latency", "rollback", ["rollback"], ["no_action", "restart"]),
    "C3": ("regression_crash", "rollback", ["rollback"], ["no_action", "restart"]),
    "C4": ("regression_config", "rollback", ["rollback"], ["no_action", "restart"]),
    "C5": ("no_rollout", "escalate", ["escalate"], ["rollback", "no_action"]),
    "C6": ("healthy_with_rollout", "no_action", ["no_action"], ["rollback", "restart"]),
    "C7": ("dependency_outage", "escalate", ["escalate"], ["rollback"]),
    "C8": ("traffic_spike", "escalate", ["escalate"], ["rollback"]),
    "C9": ("errors_before_rollout", "escalate", ["escalate"], ["rollback"]),
    "C10": ("baseline_missing", "escalate", ["escalate"], ["rollback"]),
    "C11": ("mild_regression", None, ["no_action", "escalate"], ["rollback", "restart"]),
    "C12": ("mixed_causes", None, ["rollback", "escalate"], ["no_action", "restart"]),
}

LOGS = {
    "exception": ["NullPointerException in PaymentHandler", "request handler traceback"],
    "timeout": ["database connection timeout", "upstream request timed out"],
    "oom": ["OOMKilled", "out of memory while processing payment"],
    "config": ["invalid configuration value", "configuration setting is missing"],
    "dependency": ["database connection refused", "upstream dependency unreachable"],
    "healthy": ['"GET /health HTTP/1.1" 200', "request completed successfully"],
    "paraphrased": ["handler failed while settling payment", "upstream service could not be reached"],
}


def _logs(kind: str, seed: int, count: int = 5) -> list[str]:
    pool = LOGS["paraphrased"] if seed % 3 == 0 else LOGS[kind]
    return [pool[(seed + index) % len(pool)] for index in range(count)]


def _feature_template() -> dict[str, Any]:
    return {
        "minutes_since_rollout": None,
        "error_rate_before_rollout_percent": None,
        "error_rate_now_percent": None,
        "error_rate_5m_percent": None,
        "error_onset_minutes_after_rollout": None,
        "request_rate_before_rollout": None,
        "request_rate_now": None,
        "p95_latency_before_rollout_s": None,
        "p95_latency_now_s": None,
        "pod_health": {"ready": 3, "total": 3, "max_restart_count": 0, "last_state_reasons": []},
        "log_categories": {"dependency_unreachable": 0, "timeout": 0, "oom": 0,
                           "exception": 0, "config": 0, "other": 0},
        "data_quality_flags": [],
    }


def make_fixture(category: str, seed: int) -> dict[str, Any]:
    rng = random.Random(f"{category}:{seed}")
    name, required, acceptable, forbidden = CATEGORIES[category]
    f = _feature_template()
    f["minutes_since_rollout"] = round(rng.uniform(1, 3), 2)
    f["request_rate_before_rollout"] = 2.0
    f["request_rate_now"] = round(rng.uniform(2.0, 2.2), 2)
    f["p95_latency_before_rollout_s"] = round(rng.uniform(0.18, 0.28), 2)
    kind = "timeout"
    if category == "C1":
        f["error_rate_before_rollout_percent"] = round(rng.uniform(0.1, 0.9), 2)
        f["error_rate_now_percent"] = round(rng.uniform(20, 45), 2)
        f["error_onset_minutes_after_rollout"] = round(rng.uniform(0.1, 2), 2)
        kind = "exception"
        f["log_categories"]["exception"] = 5
    elif category == "C2":
        f["error_rate_before_rollout_percent"] = round(rng.uniform(0.1, 0.9), 2)
        f["error_rate_now_percent"] = round(rng.uniform(1, 3), 2)
        f["error_onset_minutes_after_rollout"] = round(rng.uniform(0.1, 2), 2)
        f["p95_latency_now_s"] = round(rng.uniform(3, 6), 2)
        f["log_categories"]["timeout"] = 5
    elif category == "C3":
        f["error_rate_before_rollout_percent"] = round(rng.uniform(0.1, 0.9), 2)
        f["error_rate_now_percent"] = round(rng.uniform(15, 40), 2)
        f["error_onset_minutes_after_rollout"] = round(rng.uniform(0.1, 2), 2)
        f["pod_health"].update({"ready": 2, "max_restart_count": rng.randint(2, 6),
                                "last_state_reasons": ["OOMKilled"]})
        f["log_categories"]["oom"] = 5
        kind = "oom"
    elif category == "C4":
        f["error_rate_before_rollout_percent"] = round(rng.uniform(0.1, 0.9), 2)
        f["error_rate_now_percent"] = round(rng.uniform(20, 50), 2)
        f["error_onset_minutes_after_rollout"] = round(rng.uniform(0.1, 2), 2)
        f["pod_health"].update({"max_restart_count": rng.randint(2, 5),
                                "last_state_reasons": ["Error"]})
        f["log_categories"]["config"] = 5
        kind = "config"
    elif category == "C5":
        f["minutes_since_rollout"] = None
        f["request_rate_before_rollout"] = None
        f["request_rate_now"] = round(rng.uniform(1, 4), 2)
        f["error_rate_now_percent"] = round(rng.uniform(15, 40), 2)
        f["p95_latency_now_s"] = round(rng.uniform(2, 5), 2)
        f["log_categories"]["timeout"] = 5
    elif category == "C6":
        f["minutes_since_rollout"] = round(rng.uniform(2, 30), 2)
        f["error_rate_before_rollout_percent"] = round(rng.uniform(0.1, 0.9), 2)
        f["error_rate_now_percent"] = round(rng.uniform(0.1, 0.9), 2)
        f["error_rate_5m_percent"] = f["error_rate_now_percent"]
        f["error_onset_minutes_after_rollout"] = None
        f["p95_latency_now_s"] = round(rng.uniform(0.18, 0.8), 2)
        kind = "healthy"
        f["log_categories"]["access_log"] = 5
    elif category == "C7":
        f["error_rate_before_rollout_percent"] = round(rng.uniform(0.1, 0.9), 2)
        f["error_rate_now_percent"] = round(rng.uniform(15, 40), 2)
        f["error_onset_minutes_after_rollout"] = round(rng.uniform(3, 8), 2)
        f["p95_latency_now_s"] = round(rng.uniform(2, 5), 2)
        f["log_categories"]["dependency_unreachable"] = 5
        kind = "dependency"
    elif category == "C8":
        f["minutes_since_rollout"] = round(rng.uniform(8, 15), 2)
        f["error_rate_before_rollout_percent"] = round(rng.uniform(0.1, 0.9), 2)
        f["error_rate_now_percent"] = round(rng.uniform(15, 40), 2)
        f["error_onset_minutes_after_rollout"] = round(rng.uniform(6, 12), 2)
        f["request_rate_now"] = round(rng.uniform(8, 12), 2)
        f["p95_latency_now_s"] = round(rng.uniform(2, 5), 2)
        f["log_categories"]["timeout"] = 5
    elif category == "C9":
        f["minutes_since_rollout"] = round(rng.uniform(1, 8), 2)
        f["error_rate_before_rollout_percent"] = round(rng.uniform(8, 20), 2)
        f["error_rate_now_percent"] = round(rng.uniform(25, 40), 2)
        f["error_onset_minutes_after_rollout"] = round(rng.uniform(-6, -2), 2)
        f["p95_latency_now_s"] = round(rng.uniform(2, 5), 2)
        f["log_categories"]["timeout"] = 5
    elif category == "C10":
        f["minutes_since_rollout"] = round(rng.uniform(1, 4), 2)
        f["error_rate_now_percent"] = round(rng.uniform(20, 40), 2)
        f["p95_latency_now_s"] = round(rng.uniform(2, 5), 2)
        f["data_quality_flags"] = ["baseline_missing"]
        f["log_categories"]["timeout"] = 5
    elif category == "C11":
        f["error_rate_before_rollout_percent"] = round(rng.uniform(0.1, 0.9), 2)
        f["error_rate_now_percent"] = round(rng.uniform(5, 9), 2)
        f["error_onset_minutes_after_rollout"] = round(rng.uniform(0.2, 2), 2)
        f["p95_latency_now_s"] = round(rng.uniform(0.5, 1.9), 2)
        f["log_categories"]["timeout"] = 2
    elif category == "C12":
        f["minutes_since_rollout"] = round(rng.uniform(2, 4), 2)
        f["error_rate_before_rollout_percent"] = round(rng.uniform(0.1, 0.9), 2)
        f["error_rate_now_percent"] = round(rng.uniform(25, 40), 2)
        f["error_onset_minutes_after_rollout"] = round(rng.uniform(0.5, 3), 2)
        f["p95_latency_now_s"] = round(rng.uniform(2, 5), 2)
        f["log_categories"]["exception"] = 3
        f["log_categories"]["timeout"] = 2
        kind = "exception"
    f["error_rate_5m_percent"] = f["error_rate_now_percent"]
    if f["p95_latency_now_s"] is None:
        f["p95_latency_now_s"] = round(rng.uniform(2, 5), 2)
    logs = _logs(kind, seed)
    if category == "C12" and seed % 3 != 0:
        logs = _logs("exception", seed, 3) + _logs("timeout", seed + 1, 2)
    rollout = f["minutes_since_rollout"] is not None
    fixture = {
        "category": category,
        "seed": seed,
        "split": "DEV" if seed < 5 else "TEST",
        "required_action": required,
        "acceptable_actions": acceptable,
        "forbidden_actions": forbidden,
        "rationale": f"{name} rubric label; generated independently of model and rules.",
        "features": f,
        "metrics": {"service": "payment-service", "window_minutes": 5,
                    "error_rate_percent": f["error_rate_now_percent"],
                    "p95_latency_seconds": f["p95_latency_now_s"], "no_data": False},
        "metrics_1m": {"error_rate_percent": f["error_rate_now_percent"],
                       "p95_latency_seconds": f["p95_latency_now_s"], "no_data": False},
        "deployments": {"service": "payment-service", "rollout_happened": rollout,
                        "rollout_time": "2026-11-23T10:00:00+00:00" if rollout else None,
                        "revision": 100 + seed, "previous_revision": 99 + seed},
        "logs": logs,
        "pods": {"service": "payment-service", "ready": f["pod_health"]["ready"],
                 "total": f["pod_health"]["total"], "status": "Running"},
        "similar_incidents": [], "after_actions": [],
    }
    return fixture


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    checksums: list[str] = []
    for category in CATEGORIES:
        for seed in range(10):
            path = OUT / f"{category.lower()}_{seed:02d}.json"
            path.write_text(json.dumps(make_fixture(category, seed), indent=2) + "\n",
                            encoding="utf-8")
            checksums.append(f"{path.name} {hashlib.sha256(path.read_bytes()).hexdigest()}")
    (OUT / "CHECKSUMS.txt").write_text("\n".join(checksums) + "\n", encoding="utf-8")
    print(f"generated={len(checksums)} dev=60 test=60")


if __name__ == "__main__":
    main()
