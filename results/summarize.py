"""Summarize fixture traces without hand-entered accuracy or timing values."""

from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any


def _rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def summarize(path: Path) -> dict[str, Any]:
    rows = _rows(path)
    groups = {
        "primary": {"bad_deploy", "bad_deploy_latency_only", "deploy_plus_db_problem",
                    "healthy_recent_deploy", "no_recent_deploy"},
        "seen": {"bad_config_deploy", "bad_deploy_memory", "bad_deploy_other_wording",
                 "dependency_down_no_rollout"},
        "unseen": {"errors_before_rollout", "latency_only_regression", "missing_baseline",
                   "traffic_spike_with_recent_deploy"},
    }
    all_times: list[float] = []
    for row in rows:
        all_times.extend(float(d["duration_seconds"]) for d in row.get("model_decisions", []))
    result: dict[str, Any] = {"runs": len(rows), "fixtures": {}, "groups": {}, "time_seconds": {}}
    for fixture in sorted({row["fixture"] for row in rows}):
        selected = [row for row in rows if row["fixture"] == fixture]
        result["fixtures"][fixture] = _accuracy(selected)
    for name, fixture_names in groups.items():
        selected = [row for row in rows if row["fixture"] in fixture_names] if fixture_names else []
        if selected:
            result["groups"][name] = _accuracy(selected)
    if all_times:
        result["time_seconds"] = {
            "mean": statistics.mean(all_times),
            "min": min(all_times),
            "max": max(all_times),
            "calls": len(all_times),
        }
    return result


def _accuracy(rows: list[dict[str, Any]]) -> dict[str, Any]:
    model_hits = sum(row["model_only_correct"] for row in rows)
    system_hits = sum(row["system_correct"] for row in rows)
    return {
        "runs": len(rows),
        "model_only_correct": model_hits,
        "model_only_accuracy": model_hits / len(rows),
        "system_correct": system_hits,
        "system_accuracy": system_hits / len(rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    output = json.dumps(summarize(args.trace), indent=2, sort_keys=True)
    if args.out:
        args.out.write_text(output + "\n", encoding="utf-8")
    else:
        print(output)


if __name__ == "__main__":
    main()
