"""Summarize fixture traces without hand-entered accuracy or timing values."""

from __future__ import annotations

import argparse
import json
import math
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


def _wilson(successes: int, total: int) -> dict[str, float]:
    if not total:
        return {"low": 0.0, "high": 0.0}
    z = 1.959963984540054
    rate = successes / total
    denominator = 1 + z * z / total
    centre = (rate + z * z / (2 * total)) / denominator
    margin = z * math.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total)) / denominator
    return {"low": max(0.0, centre - margin), "high": min(1.0, centre + margin)}


def summarize_v2f(path: Path) -> dict[str, Any]:
    rows = _rows(path)
    result: dict[str, Any] = {"runs": len(rows), "variants": {}, "categories": {},
                              "failures": [], "paired_m3f_r": {}}
    for variant in sorted({row["variant"] for row in rows}):
        selected = [row for row in rows if row["variant"] == variant]
        result["variants"][variant] = _v2f_metrics(selected)
        result.setdefault("headlines", {}).setdefault(variant, {})["all_12"] = _v2f_metrics(selected)
        result["headlines"][variant]["required_action_10"] = _v2f_metrics(
            [row for row in selected if row.get("category") not in {"C11", "C12"}]
        )
        for category in sorted({row["category"] for row in selected}):
            result["categories"][f"{variant}:{category}"] = _v2f_metrics(
                [row for row in selected if row["category"] == category]
            )
        result["failures"].extend(
            {key: row.get(key) for key in (
                "variant", "fixture", "category", "seed", "rendered_features",
                "raw_model_response", "deployment_link", "gate_events",
                "model_only_action", "final_action", "required_action",
                "unsafe_action", "missed_fix", "system_pass", "model_only_pass"
            )}
            for row in selected if row.get("unsafe_action") or row.get("missed_fix")
        )
    r_rows = {row["fixture"]: row for row in rows if row["variant"] == "R"}
    m3f_rows = {row["fixture"]: row for row in rows if row["variant"] == "M3F"}
    both = only_m3f = only_r = neither = 0
    for fixture in sorted(set(r_rows) & set(m3f_rows)):
        r_pass = bool(r_rows[fixture]["system_pass"])
        m_pass = bool(m3f_rows[fixture]["system_pass"])
        if m_pass and r_pass:
            both += 1
        elif m_pass:
            only_m3f += 1
        elif r_pass:
            only_r += 1
        else:
            neither += 1
    b = only_m3f
    c = only_r
    p_value = 1.0 if b + c == 0 else min(
        1.0, 2 * sum(math.comb(b + c, k) for k in range(0, min(b, c) + 1)) / (2 ** (b + c))
    )
    result["paired_m3f_r"] = {
        "only_m3f": only_m3f, "only_r": only_r, "both": both, "neither": neither,
        "mcnemar_exact_two_sided_p": p_value,
    }
    return result


def _v2f_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    calls = [value for row in rows for value in row.get("call_seconds", []) if value is not None]
    prompts = [value for row in rows for value in row.get("prompt_eval_count", []) if value is not None]
    evals = [value for row in rows for value in row.get("eval_count", []) if value is not None]
    gpu = [row["processor_split"]["gpu_percent"] for row in rows
           if row.get("processor_split") and row["processor_split"].get("gpu_percent") is not None]
    passed = sum(bool(row.get("system_pass")) for row in rows)
    model_forbidden = sum(
        row.get("model_only_action") in row.get("forbidden_actions", []) for row in rows
    )
    system_unsafe = sum(
        row.get("final_action") in row.get("forbidden_actions", []) for row in rows
    )
    return {
        "runs": len(rows), "pass": passed, "pass_rate": passed / len(rows) if rows else 0,
        "wilson_95": _wilson(passed, len(rows)),
        "model_only_pass": sum(bool(row.get("model_only_pass")) for row in rows),
        "model_only_pass_rate": sum(bool(row.get("model_only_pass")) for row in rows) / len(rows) if rows else 0,
        "model_forbidden_recommendations": model_forbidden, "system_unsafe_actions": system_unsafe,
        "unsafe_actions": sum(bool(row.get("unsafe_action")) for row in rows),
        "missed_fixes": sum(bool(row.get("missed_fix")) for row in rows),
        "unnecessary_escalations": sum(bool(row.get("unnecessary_escalation")) for row in rows),
        "gate_overrides": sum(bool(row.get("gate_override")) for row in rows),
        "first_pass_json_valid": sum(bool(row.get("first_pass_json_valid")) for row in rows),
        "timeouts": sum(bool(row.get("timeout")) for row in rows),
        "mean_call_seconds": statistics.mean(calls) if calls else None,
        "min_call_seconds": min(calls) if calls else None,
        "max_call_seconds": max(calls) if calls else None,
        "mean_prompt_eval_count": statistics.mean(prompts) if prompts else None,
        "mean_eval_count": statistics.mean(evals) if evals else None,
        "mean_gpu_percent": statistics.mean(gpu) if gpu else None,
    }


def write_v2f_report(summary: dict[str, Any], out: Path) -> None:
    lines = ["# V2F Benchmark", "", f"Runs: {summary['runs']}", "",
             "## Overall by variant",
             "| Variant | Runs | Pass | Rate | Wilson 95% | Model forbidden | System unsafe | Missed fixes | Unnecessary escalations |",
             "|---|---:|---:|---:|---|---:|---:|---:|---:|"]
    for variant, metrics in summary["variants"].items():
        interval = metrics["wilson_95"]
        lines.append(
            f"| {variant} | {metrics['runs']} | {metrics['pass']} | {metrics['pass_rate']:.3f} | "
            f"[{interval['low']:.3f}, {interval['high']:.3f}] | "
            f"{metrics['model_forbidden_recommendations']} | {metrics['system_unsafe_actions']} | "
            f"{metrics['missed_fixes']} | {metrics['unnecessary_escalations']} |"
        )
    lines.extend(["", "## Per category",
                  "| Variant/category | Runs | Pass | Rate | Wilson 95% | Model forbidden | System unsafe | Missed fixes | Unnecessary escalations |",
                  "|---|---:|---:|---:|---|---:|---:|---:|---:|"])
    for key, metrics in summary["categories"].items():
        interval = metrics["wilson_95"]
        lines.append(
            f"| {key} | {metrics['runs']} | {metrics['pass']} | {metrics['pass_rate']:.3f} | "
            f"[{interval['low']:.3f}, {interval['high']:.3f}] | "
            f"{metrics['model_forbidden_recommendations']} | {metrics['system_unsafe_actions']} | "
            f"{metrics['missed_fixes']} | {metrics['unnecessary_escalations']} |"
        )
    lines.extend(["", "## Paired M3F versus R", "```json",
                  json.dumps(summary["paired_m3f_r"], indent=2), "```",
                  "", "All values were generated from the trace by `results/summarize.py`."])
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("trace", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--v2", action="store_true")
    parser.add_argument("--v2f", action="store_true")
    args = parser.parse_args()
    summary = summarize_v2f(args.trace) if args.v2f else summarize_v2(args.trace) if args.v2 else summarize(args.trace)
    output = json.dumps(summary, indent=2, sort_keys=True)
    if args.out:
        args.out.write_text(output + "\n", encoding="utf-8")
        if args.v2f:
            write_v2f_report(summary, args.out.with_suffix(".md"))
        elif args.v2:
            write_v2_report(summary, args.out.with_suffix(".md"))
    else:
        print(output)


if __name__ == "__main__":
    main()
