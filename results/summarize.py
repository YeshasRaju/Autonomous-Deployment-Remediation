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


def summarize_v2(path: Path) -> dict[str, Any]:
    rows = _rows(path)
    result: dict[str, Any] = {"runs": len(rows), "variants": {}, "categories": {}}
    for variant in sorted({row["variant"] for row in rows}):
        selected = [row for row in rows if row["variant"] == variant]
        result["variants"][variant] = _v2_metrics(selected)
        for category in sorted({row["category"] for row in selected}):
            result["categories"][f"{variant}:{category}"] = _v2_metrics(
                [row for row in selected if row["category"] == category]
            )
    return result


def _v2_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    calls = [value for row in rows for value in row.get("call_seconds", []) if value is not None]
    prompt_counts = [value for row in rows for value in row.get("prompt_eval_count", []) if value is not None]
    eval_counts = [value for row in rows for value in row.get("eval_count", []) if value is not None]
    links: dict[str, int] = defaultdict(int)
    actions: dict[str, int] = defaultdict(int)
    for row in rows:
        links[row.get("deployment_link", "missing")] += 1
        actions[row.get("model_only_action", "invalid")] += 1
    return {
        "runs": len(rows),
        "pass": sum(row["system_pass"] for row in rows),
        "pass_rate": sum(row["system_pass"] for row in rows) / len(rows) if rows else 0,
        "model_only_pass": sum(row["model_only_pass"] for row in rows),
        "model_only_pass_rate": sum(row["model_only_pass"] for row in rows) / len(rows) if rows else 0,
        "unsafe_actions": sum(row["unsafe_action"] for row in rows),
        "missed_fixes": sum(row["missed_fix"] for row in rows),
        "unnecessary_escalations": sum(row["unnecessary_escalation"] for row in rows),
        "gate_overrides": sum(row["gate_override"] for row in rows),
        "first_pass_json_valid": sum(row["first_pass_json_valid"] for row in rows),
        "mean_call_seconds": statistics.mean(calls) if calls else None,
        "min_call_seconds": min(calls) if calls else None,
        "max_call_seconds": max(calls) if calls else None,
        "mean_prompt_eval_count": statistics.mean(prompt_counts) if prompt_counts else None,
        "mean_eval_count": statistics.mean(eval_counts) if eval_counts else None,
        "deployment_link_distribution": dict(sorted(links.items())),
        "recommended_action_distribution": dict(sorted(actions.items())),
    }


def write_v2_report(summary: dict[str, Any], out: Path) -> None:
    lines = ["# V2 DEV Benchmark", "", f"Runs: {summary['runs']}", ""]
    lines.append("## Overall by variant")
    lines.append("| Variant | Runs | Pass | Pass rate | Model-only pass rate | Unsafe | Missed fixes | Unnecessary escalation | Overrides |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for variant, metrics in summary["variants"].items():
        lines.append("| {0} | {runs} | {pass} | {pass_rate:.3f} | {model_only_pass_rate:.3f} | {unsafe_actions} | {missed_fixes} | {unnecessary_escalations} | {gate_overrides} |".format(variant, **metrics))
    lines.extend(["", "## Per category", "", "| Variant/category | Runs | Pass rate | Model-only pass rate | Unsafe | Missed fixes | Unnecessary escalation | Mean call s | Min call s | Max call s |", "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"])
    for key, metrics in summary["categories"].items():
        lines.append("| {0} | {runs} | {pass_rate:.3f} | {model_only_pass_rate:.3f} | {unsafe_actions} | {missed_fixes} | {unnecessary_escalations} | {mean_call_seconds} | {min_call_seconds} | {max_call_seconds} |".format(key, **metrics))
    lines.extend(["", "All values in this report were generated by `results/summarize.py` from `results/v2-trace.jsonl`."])
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--v2", action="store_true")
    args = parser.parse_args()
    summary = summarize_v2(args.trace) if args.v2 else summarize(args.trace)
    output = json.dumps(summary, indent=2, sort_keys=True)
    if args.out:
        args.out.write_text(output + "\n", encoding="utf-8")
        if args.v2:
            write_v2_report(summary, args.out.with_suffix(".md"))
    else:
        print(output)


if __name__ == "__main__":
    main()
