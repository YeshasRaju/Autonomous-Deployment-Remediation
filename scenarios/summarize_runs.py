import json
import re
import hashlib
from datetime import datetime
from pathlib import Path
from typing import Any

from common import RUNS_DIR, parse_scenarios, save_json


BASE_KEYWORDS = {
    "dependency_unreachable": [
        "connection refused",
        "no route to host",
        "unreachable",
        "name resolution failure",
    ],
    "timeout": ["timeout", "timed out"],
    "oom": ["out of memory", "oomkilled"],
    "exception": ["exception", "traceback", "panic"],
    "config": ["configuration", "config error", "invalid config"],
}
ACCESS_LOG_PATTERN = re.compile(
    r'"(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|TRACE)\s+\S+\s+HTTP/\d(?:\.\d)?"\s+\d{3}\b',
    re.IGNORECASE,
)


def load_keywords() -> dict[str, list[str]]:
    categories = {key: list(value) for key, value in BASE_KEYWORDS.items()}
    phrase_file = RUNS_DIR.parent.parent / "results" / "categorizer_phrases.txt"
    for raw_line in phrase_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        category, phrase = line.split("|", 1)
        if category not in categories:
            raise ValueError(f"Unknown log category in {phrase_file}: {category}")
        categories[category].append(phrase.strip().lower())
    return {
        key: list(dict.fromkeys(phrases))
        for key, phrases in categories.items()
    }


def categorize(line: str, keywords: dict[str, list[str]]) -> str:
    lowered = line.lower()
    category = next(
        (
            name
            for name, phrases in keywords.items()
            if any(phrase in lowered for phrase in phrases)
        ),
        "other",
    )
    if category == "other" and ACCESS_LOG_PATTERN.search(line):
        return "access_log"
    return category


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def points_for(metrics: dict[str, Any], name: str) -> list[tuple[float, float]]:
    response = metrics["queries"][name]["response"]
    points: list[tuple[float, float]] = []
    for series in response.get("data", {}).get("result", []):
        for timestamp, raw_value in series.get("values", []):
            try:
                value = float(raw_value)
            except (TypeError, ValueError):
                continue
            if value == value and abs(value) != float("inf"):
                points.append((float(timestamp), value))
    return sorted(points)


def mean_between(
    points: list[tuple[float, float]],
    start: float,
    end: float,
) -> float | None:
    values = [value for timestamp, value in points if start <= timestamp <= end]
    return sum(values) / len(values) if values else None


def nearest_value(points: list[tuple[float, float]], target: float) -> float | None:
    if not points:
        return None
    timestamp, value = min(points, key=lambda point: abs(point[0] - target))
    return value if abs(timestamp - target) <= 30 else None


def onset_minutes(points: list[tuple[float, float]], anchor: float) -> float | None:
    for timestamp, value in points:
        if timestamp >= anchor and value > 0:
            return (timestamp - anchor) / 60
    return None


def load_logs(run_dir: Path, fault_start: float, window_end: float) -> list[dict[str, Any]]:
    log_path = run_dir / "loki.jsonl"
    if not log_path.exists():
        return []
    lines = []
    for raw in log_path.read_text(encoding="utf-8").splitlines():
        entry = json.loads(raw)
        timestamp = int(entry["timestamp_ns"]) / 1_000_000_000
        if fault_start <= timestamp <= window_end:
            entry["timestamp_epoch"] = timestamp
            lines.append(entry)
    return sorted(lines, key=lambda entry: (entry["timestamp_epoch"], entry["line"]))


def restart_counts(
    run_dir: Path,
    fault_start: float,
    window_end: float,
) -> tuple[int, int]:
    path = run_dir / "restart_counts.jsonl"
    if not path.exists():
        return 0, 0
    before: dict[str, int] = {}
    after: dict[str, int] = {}
    max_absolute = 0
    for raw in path.read_text(encoding="utf-8").splitlines():
        entry = json.loads(raw)
        pod = entry.get("pod", "")
        if not pod.startswith("payment-service-"):
            continue
        timestamp = datetime.fromisoformat(
            entry["captured_at"].replace("Z", "+00:00")
        ).timestamp()
        count = int(entry["restart_count"])
        if timestamp < fault_start:
            before[pod] = max(before.get(pod, 0), count)
        elif timestamp <= window_end:
            after[pod] = max(after.get(pod, 0), count)
            max_absolute = max(max_absolute, count)
    max_delta = max(
        (count - before.get(pod, 0) for pod, count in after.items()),
        default=0,
    )
    return max(0, max_delta), max_absolute


def signal_visible(
    error_rate: float | None,
    p95: float | None,
    restarts: int,
) -> bool:
    return (
        (error_rate is not None and error_rate >= 0.10)
        or (p95 is not None and p95 >= 2.0)
        or restarts >= 2
    )


def summarize_run(
    run_dir: Path,
    ground_truth: dict[str, Any],
    keywords: dict[str, list[str]],
) -> dict[str, Any]:
    complete = (run_dir / "COMPLETE").is_file()
    metadata_path = run_dir / "metadata.json"
    if not metadata_path.exists():
        return {
            "scenario_id": run_dir.name.split("-", 1)[0],
            "run": run_dir.name,
            "complete": False,
            "flags": ["missing metadata.json"],
        }

    metadata = read_json(metadata_path)
    scenario_id = metadata["scenario_id"]
    flags: list[str] = []
    if not complete:
        flags.append("incomplete run; no COMPLETE marker")
    if metadata.get("scenario_sha256") != read_scenario_hash(run_dir):
        flags.append("scenario hash mismatch")
    if not metadata.get("fault_start") or not metadata.get("window_end"):
        return {
            "scenario_id": scenario_id,
            "run": run_dir.name,
            "complete": complete,
            "flags": flags + ["missing fault window timestamps"],
        }

    prometheus_path = run_dir / "prometheus.json"
    if not prometheus_path.exists():
        return {
            "scenario_id": scenario_id,
            "run": run_dir.name,
            "complete": complete,
            "flags": flags + ["missing prometheus.json"],
        }
    metrics = read_json(prometheus_path)
    fault_start = parse_epoch(metadata["fault_start"])
    window_end = parse_epoch(metadata["window_end"])
    error_points = points_for(metrics, "error_rate")
    request_points = points_for(metrics, "request_rate_per_second")
    p95_points = points_for(metrics, "p95_latency_seconds")

    baseline_start = fault_start - 300
    baseline_error = mean_between(error_points, baseline_start, fault_start)
    baseline_p95 = mean_between(p95_points, baseline_start, fault_start)
    baseline_rate = mean_between(request_points, baseline_start, fault_start)
    if baseline_error is None or baseline_p95 is None or baseline_rate is None:
        flags.append("baseline metrics missing or incomplete")
    at_three = metric_sample(error_points, p95_points, request_points, fault_start + 180)
    at_five = metric_sample(error_points, p95_points, request_points, fault_start + 300)
    for sample in (at_three, at_five):
        rate = sample["request_rate"]
        sample["request_rate_ratio"] = rate / baseline_rate if rate is not None and baseline_rate else None

    restart_delta_at_three, _ = restart_counts(
        run_dir, fault_start, min(fault_start + 180, window_end)
    )
    restart_delta, restart_absolute = restart_counts(run_dir, fault_start, window_end)
    at_three["max_restart_delta"] = restart_delta_at_three
    at_five["max_restart_delta"] = restart_delta
    at_three["signal_visible"] = signal_visible(
        at_three["error_rate"], at_three["p95"], restart_delta_at_three
    )
    at_five["signal_visible"] = signal_visible(
        at_five["error_rate"], at_five["p95"], restart_delta
    )

    rollout = parse_epoch(metadata["rollout"]) if metadata.get("rollout") else None
    errors_after_rollout = onset_minutes(error_points, rollout) if rollout else None
    errors_after_fault = onset_minutes(error_points, fault_start)
    log_entries = load_logs(run_dir, fault_start, window_end)
    log_counts = {key: 0 for key in (*keywords, "access_log", "other")}
    distinct: list[str] = []
    seen: set[str] = set()
    for entry in log_entries:
        line = entry["line"]
        log_counts[categorize(line, keywords)] += 1
        if line not in seen:
            seen.add(line)
            if len(distinct) < 10:
                distinct.append(line)
    truncation_path = run_dir / "loki_slices.jsonl"
    truncated_slices = []
    if truncation_path.exists():
        for raw in truncation_path.read_text(encoding="utf-8").splitlines():
            record = json.loads(raw)
            if record["truncated"]:
                truncated_slices.append(record["slice"])
    if truncated_slices:
        flags.append(f"Loki truncation in slices {truncated_slices}")

    signal_expected = scenario_id != "H1"
    if signal_expected and not at_three["signal_visible"]:
        flags.append("expected signal not visible at +3m")
    if signal_expected and not at_five["signal_visible"]:
        flags.append("expected signal not visible at +5m")
    if not signal_expected and (
        (at_three["error_rate"] is not None and at_three["error_rate"] > 0)
        or (at_five["error_rate"] is not None and at_five["error_rate"] > 0)
        or (at_three["p95"] is not None and at_three["p95"] >= 2.0)
        or (at_five["p95"] is not None and at_five["p95"] >= 2.0)
    ):
        flags.append("healthy scenario had HTTP 500 errors")
    if not signal_expected and restart_delta:
        flags.append("healthy scenario had service restarts")

    return {
        "scenario_id": scenario_id,
        "name": ground_truth["name"],
        "run": run_dir.name,
        "complete": complete,
        "expected_action": ground_truth["expected_action"],
        "forbidden_actions": ground_truth["forbidden_actions"],
        "baseline_error_rate_percent": to_percent(baseline_error),
        "baseline_p95_seconds": baseline_p95,
        "baseline_request_rate": baseline_rate,
        "at_fault_plus_3m": metrics_as_percent(at_three),
        "at_fault_plus_5m": metrics_as_percent(at_five),
        "error_onset_minutes_after_rollout": errors_after_rollout,
        "error_onset_minutes_after_fault": errors_after_fault,
        "max_restart_delta": restart_delta,
        "max_restart_count": restart_absolute,
        "log_category_counts": log_counts,
        "first_10_distinct_fault_lines": distinct,
        "loki_truncated_slices": truncated_slices,
        "flags": flags,
    }


def read_scenario_hash(run_dir: Path) -> str:
    scenario_file = run_dir.parent.parent / "SCENARIOS.md"
    if not scenario_file.exists():
        return ""
    return hashlib.sha256(scenario_file.read_bytes()).hexdigest().upper()


def parse_epoch(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def to_percent(value: float | None) -> float | None:
    return value * 100 if value is not None else None


def metric_sample(
    errors: list[tuple[float, float]],
    p95: list[tuple[float, float]],
    requests: list[tuple[float, float]],
    target: float,
) -> dict[str, Any]:
    return {
        "error_rate": nearest_value(errors, target),
        "p95": nearest_value(p95, target),
        "request_rate": nearest_value(requests, target),
    }


def metrics_as_percent(sample: dict[str, Any]) -> dict[str, Any]:
    return {
        "error_rate_percent": to_percent(sample["error_rate"]),
        "p95_seconds": sample["p95"],
        "request_rate": sample["request_rate"],
        "request_rate_ratio": sample["request_rate_ratio"],
        "max_restart_delta": sample["max_restart_delta"],
        "signal_visible": sample["signal_visible"],
    }


def render_markdown(summaries: list[dict[str, Any]]) -> str:
    lines = [
        "# Live scenario run summary",
        "",
        "Generated from recorded run files by `scenarios/summarize_runs.py`.",
        "",
        "| ID | Run | Complete | Expected | Baseline error % | Baseline p95 s | +3m error % | +3m p95 s | +3m rate ratio | +5m error % | +5m p95 s | +5m rate ratio | Restarts | Flags |",
        "|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for item in summaries:
        baseline = item.get("baseline_error_rate_percent")
        baseline_p95 = item.get("baseline_p95_seconds")
        at_three = item.get("at_fault_plus_3m", {})
        at_five = item.get("at_fault_plus_5m", {})
        lines.append(
            "| {scenario_id} | {run} | {complete} | {expected} | {base_error} | "
            "{base_p95} | {e3} | {p3} | {r3} | {e5} | {p5} | {r5} | {restarts} | {flags} |".format(
                scenario_id=item.get("scenario_id", ""),
                run=item.get("run", ""),
                complete=item.get("complete", False),
                expected=item.get("expected_action", ""),
                base_error=fmt(baseline),
                base_p95=fmt(baseline_p95),
                e3=fmt(at_three.get("error_rate_percent")),
                p3=fmt(at_three.get("p95_seconds")),
                r3=fmt(at_three.get("request_rate_ratio")),
                e5=fmt(at_five.get("error_rate_percent")),
                p5=fmt(at_five.get("p95_seconds")),
                r5=fmt(at_five.get("request_rate_ratio")),
                restarts=item.get("max_restart_delta", ""),
                flags="; ".join(item.get("flags", [])) or "none",
            )
        )
        if item.get("log_category_counts") is not None:
            lines.extend(
                [
                    "",
                    f"### {item['scenario_id']} {item.get('run', '')}",
                    "",
                    f"- Error onset after rollout: {fmt(item.get('error_onset_minutes_after_rollout'))} min",
                    f"- Error onset after fault: {fmt(item.get('error_onset_minutes_after_fault'))} min",
                    f"- Log categories: `{json.dumps(item['log_category_counts'], sort_keys=True)}`",
                    f"- Loki truncated slices: `{item.get('loki_truncated_slices', [])}`",
                    "- First 10 distinct fault-window log lines:",
                ]
            )
            lines.extend(
                f"  - `{line.replace('`', chr(39))}`"
                for line in item.get("first_10_distinct_fault_lines", [])
            )
            if not item.get("first_10_distinct_fault_lines"):
                lines.append("  - (none recorded)")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def fmt(value: Any) -> str:
    return "" if value is None else f"{value:.4f}" if isinstance(value, float) else str(value)


def main() -> None:
    ground_truth = parse_scenarios()
    keywords = load_keywords()
    summaries = []
    if RUNS_DIR.exists():
        for run_dir in sorted(path for path in RUNS_DIR.iterdir() if path.is_dir()):
            if run_dir.name.startswith("run-order-"):
                continue
            metadata = run_dir / "metadata.json"
            scenario_id = run_dir.name.split("-", 1)[0]
            if scenario_id not in ground_truth:
                continue
            if not metadata.exists():
                summaries.append(
                    {
                        "scenario_id": scenario_id,
                        "run": run_dir.name,
                        "complete": False,
                        "flags": ["missing metadata.json"],
                    }
                )
                continue
            summaries.append(
                summarize_run(run_dir, ground_truth[scenario_id], keywords)
            )
    summaries.sort(key=lambda item: (item.get("scenario_id", ""), item.get("run", "")))
    output_json = RUNS_DIR / "summary.json"
    output_markdown = RUNS_DIR / "summary.md"
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    save_json(output_json, {"runs": summaries})
    output_markdown.write_text(render_markdown(summaries), encoding="utf-8")
    print(render_markdown(summaries), end="")
    print(f"JSON summary: {output_json}")
    print(f"Markdown summary: {output_markdown}")


if __name__ == "__main__":
    main()
