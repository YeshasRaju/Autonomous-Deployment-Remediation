import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from common import (
    ERROR_RATE_QUERY,
    P95_QUERY,
    REQUEST_RATE_QUERY,
    ROOT,
    print_progress,
    query_value,
    run_command,
    save_json,
    utc_text,
)


SAMPLE_SECONDS = 60
SPIKE_REPLICAS = 4


def measure() -> dict[str, float | None]:
    return {
        "error_rate": query_value(ERROR_RATE_QUERY),
        "request_rate_per_second": query_value(REQUEST_RATE_QUERY),
        "p95_latency_seconds": query_value(P95_QUERY),
    }


def restore() -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "scenarios" / "restore.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=420,
        check=False,
    )
    if result.stdout:
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n", flush=True)
    if result.stderr:
        print(result.stderr, end="" if result.stderr.endswith("\n") else "\n", file=sys.stderr, flush=True)
    if result.returncode:
        raise RuntimeError(
            f"Calibration restore failed with exit code {result.returncode}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )


def wait_and_report(step: str, seconds: int, started: float, planned: int) -> None:
    until = time.monotonic() + seconds
    print_progress(f"{step}-start", started, planned)
    next_report = time.monotonic() + 15
    while time.monotonic() < until:
        time.sleep(min(5, until - time.monotonic()))
        if time.monotonic() >= next_report:
            print_progress(f"{step}-running", started, planned)
            next_report = time.monotonic() + 15
    print_progress(f"{step}-complete", started, planned)


def raw_measurement(stage: str, values: dict[str, float | None]) -> None:
    print(
        f"measurement stage={stage} error_rate={values['error_rate']} "
        f"request_rate_per_second={values['request_rate_per_second']} "
        f"p95_latency_seconds={values['p95_latency_seconds']}",
        flush=True,
    )


def run_attempt(max_inflight: int, work_ms: int) -> dict[str, Any]:
    started = time.monotonic()
    planned_seconds = 9 * 60
    output_dir = ROOT / "scenarios"
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    attempt_path = output_dir / f"calibration-{stamp}.json"
    command_log = output_dir / f"calibration-{stamp}-commands.jsonl"
    record: dict[str, Any] = {
        "started_at": utc_text(),
        "max_inflight": max_inflight,
        "work_ms": work_ms,
        "spike_load_gen_replicas": SPIKE_REPLICAS,
        "sample_seconds": SAMPLE_SECONDS,
        "baseline": None,
        "spike": None,
        "spike_to_baseline_request_ratio": None,
        "baseline_pass": False,
        "spike_pass": False,
        "passed": False,
        "calibration_changes": [
            {"parameter": "MAX_INFLIGHT", "value": max_inflight},
            {"parameter": "WORK_MS", "value": work_ms},
        ],
    }
    save_json(attempt_path, record)
    try:
        run_command(
            [
                "kubectl",
                "set",
                "env",
                "deployment/payment-service",
                f"MAX_INFLIGHT={max_inflight}",
                f"WORK_MS={work_ms}",
            ],
            log_path=command_log,
        )
        run_command(
            [
                "kubectl",
                "rollout",
                "status",
                "deployment/payment-service",
                "--timeout=90s",
            ],
            timeout=100,
            log_path=command_log,
        )
        run_command(
            ["kubectl", "scale", "deployment/load-gen", "--replicas=1"],
            log_path=command_log,
        )
        run_command(
            ["kubectl", "rollout", "status", "deployment/load-gen", "--timeout=60s"],
            timeout=70,
            log_path=command_log,
        )
        wait_and_report("baseline-sample", SAMPLE_SECONDS, started, planned_seconds)
        record["baseline"] = measure()
        raw_measurement("baseline", record["baseline"])
        baseline_rate = record["baseline"]["request_rate_per_second"]
        record["baseline_pass"] = (
            baseline_rate is not None
            and 1.0 <= baseline_rate <= 3.0
            and record["baseline"]["error_rate"] == 0
            and record["baseline"]["p95_latency_seconds"] is not None
            and record["baseline"]["p95_latency_seconds"] < 1.0
        )

        run_command(
            [
                "kubectl",
                "scale",
                "deployment/load-gen",
                f"--replicas={SPIKE_REPLICAS}",
            ],
            log_path=command_log,
        )
        run_command(
            [
                "kubectl",
                "rollout",
                "status",
                "deployment/load-gen",
                "--timeout=90s",
            ],
            timeout=100,
            log_path=command_log,
        )
        wait_and_report("spike-sample", SAMPLE_SECONDS, started, planned_seconds)
        record["spike"] = measure()
        raw_measurement("spike", record["spike"])
        spike_rate = record["spike"]["request_rate_per_second"]
        if baseline_rate and spike_rate is not None:
            record["spike_to_baseline_request_ratio"] = spike_rate / baseline_rate
        ratio = record["spike_to_baseline_request_ratio"]
        record["spike_pass"] = (
            ratio is not None
            and 4.0 <= ratio <= 8.0
            and (
                (record["spike"]["error_rate"] or 0) >= 0.10
                or (
                    record["spike"]["p95_latency_seconds"] is not None
                    and record["spike"]["p95_latency_seconds"] >= 2.0
                )
            )
        )
        record["passed"] = record["baseline_pass"] and record["spike_pass"]
        record["completed_at"] = utc_text()
        save_json(attempt_path, record)
        print(
            f"calibration result baseline_pass={record['baseline_pass']} "
            f"spike_pass={record['spike_pass']} passed={record['passed']}",
            flush=True,
        )
        return record
    finally:
        restore()
        record["restored_at"] = utc_text()
        save_json(attempt_path, record)
        print(f"calibration record: {attempt_path}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-inflight", type=int, required=True)
    parser.add_argument("--work-ms", type=int, required=True)
    args = parser.parse_args()
    if args.max_inflight < 1 or args.work_ms < 0:
        parser.error("--max-inflight must be positive and --work-ms non-negative")
    run_attempt(args.max_inflight, args.work_ms)


if __name__ == "__main__":
    main()
