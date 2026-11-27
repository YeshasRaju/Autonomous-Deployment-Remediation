import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from common import (
    ERROR_RATE_QUERY,
    LOKI_URL,
    P95_QUERY,
    REQUEST_RATE_QUERY,
    ROOT,
    http_json,
    print_progress,
    query_value,
    run_command,
    save_json,
    utc_text,
)


FAULTS = {
    "v3": ("deployment", "v3"),
    "v4": ("deployment", "v4"),
    "v5": ("deployment", "v5"),
    "v6": ("deployment", "v6"),
    "v2": ("deployment", "v2"),
    "db-outage": ("database", "payment-db"),
    "traffic-spike": ("traffic", 4),
}
VALIDATION_SECONDS = 120


def restore() -> dict[str, Any]:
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
            f"Restore failed with exit code {result.returncode}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return {"returncode": result.returncode, "stdout": result.stdout, "stderr": result.stderr}


def wait(seconds: int, started: float, planned_seconds: int) -> None:
    deadline = time.monotonic() + seconds
    print_progress("fault-validation-start", started, planned_seconds)
    next_report = time.monotonic() + 15
    while time.monotonic() < deadline:
        time.sleep(min(5, deadline - time.monotonic()))
        if time.monotonic() >= next_report:
            print_progress("fault-validation-running", started, planned_seconds)
            next_report = time.monotonic() + 15
    print_progress("fault-validation-complete", started, planned_seconds)


def apply_fault(fault_id: str, log_path: Path) -> dict[str, Any]:
    fault_type, value = FAULTS[fault_id]
    if fault_type == "deployment":
        run_command(
            [
                "kubectl",
                "set",
                "image",
                "deployment/payment-service",
                f"payment-service=payment-service:{value}",
            ],
            log_path=log_path,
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
            log_path=log_path,
            check=fault_id != "v6",
        )
        return {"type": fault_type, "image": f"payment-service:{value}"}
    if fault_type == "database":
        run_command(
            ["kubectl", "scale", "deployment/payment-db", "--replicas=0"],
            log_path=log_path,
        )
        return {"type": fault_type, "replicas": 0}
    run_command(
        ["kubectl", "scale", "deployment/load-gen", f"--replicas={value}"],
        log_path=log_path,
    )
    run_command(
        [
            "kubectl",
            "rollout",
            "status",
            "deployment/load-gen",
            "--timeout=60s",
        ],
        timeout=70,
        log_path=log_path,
    )
    return {"type": fault_type, "replicas": value}


def capture_kubectl_logs(log_path: Path) -> dict[str, Any]:
    pods_result = run_command(
        ["kubectl", "get", "pods", "-l", "app=payment-service", "-o", "json"],
        log_path=log_path,
        echo_output=False,
    )
    pod_data = json.loads(pods_result.stdout)
    candidates = pod_data.get("items", [])
    if not candidates:
        raise RuntimeError("No payment-service pods were returned for log sampling")
    selected = next(
        (
            pod
            for pod in candidates
            if pod.get("status", {}).get("phase") == "Running"
        ),
        candidates[0],
    )
    pod_name = selected["metadata"]["name"]
    terminated = any(
        container.get("lastState", {}).get("terminated")
        for container in selected.get("status", {}).get("containerStatuses", [])
    )
    args = ["kubectl", "logs", pod_name, "--tail=20"]
    if terminated:
        args.append("--previous")
    result = run_command(args, log_path=log_path, check=False)
    return {
        "pod": pod_name,
        "previous": terminated,
        "returncode": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "lines": result.stdout.splitlines(),
    }


def capture_loki_logs(start: float, end: float) -> dict[str, Any]:
    response = http_json(
        LOKI_URL,
        "/loki/api/v1/query_range",
        {
            "query": '{app="payment-service"}',
            "start": str(int(start * 1_000_000_000)),
            "end": str(int(end * 1_000_000_000)),
            "limit": 20,
            "direction": "backward",
        },
    )
    lines = []
    for stream in response.get("data", {}).get("result", []):
        for timestamp, line in stream.get("values", []):
            lines.append(
                {"timestamp_ns": timestamp, "labels": stream.get("stream", {}), "line": line}
            )
    return {
        "line_count": len(lines),
        "limit": 20,
        "truncated": len(lines) >= 20,
        "raw_response": response,
        "lines": lines,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("fault_id", choices=sorted(FAULTS))
    args = parser.parse_args()
    started = time.monotonic()
    planned_seconds = 9 * 60
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    report_path = ROOT / "scenarios" / f"validation-{args.fault_id}-{stamp}.json"
    command_log = ROOT / "scenarios" / f"validation-{args.fault_id}-{stamp}-commands.jsonl"
    record: dict[str, Any] = {
        "fault_id": args.fault_id,
        "started_at": utc_text(),
        "fault_start": None,
        "validation_seconds": VALIDATION_SECONDS,
        "fault": None,
        "raw_kubectl_logs": None,
        "raw_loki_logs": None,
        "metrics": None,
        "max_service_restart_count": None,
        "signal_visible": None,
        "command_log": command_log.name,
    }
    save_json(report_path, record)
    try:
        record["startup_restore"] = restore()
        record["fault"] = apply_fault(args.fault_id, command_log)
        fault_start = time.time()
        record["fault_start"] = utc_text()
        wait(VALIDATION_SECONDS, started, planned_seconds)
        window_end = time.time()

        record["raw_kubectl_logs"] = capture_kubectl_logs(command_log)
        record["raw_loki_logs"] = capture_loki_logs(fault_start, window_end)
        record["metrics"] = {
            "error_rate": query_value(ERROR_RATE_QUERY),
            "request_rate_per_second": query_value(REQUEST_RATE_QUERY),
            "p95_latency_seconds": query_value(P95_QUERY),
        }
        pod_data = json.loads(
            run_command(
                [
                    "kubectl",
                    "get",
                    "pods",
                    "-l",
                    "app=payment-service",
                    "-o",
                    "json",
                ],
                log_path=command_log,
                echo_output=False,
            ).stdout
        )
        record["max_service_restart_count"] = max(
            (
                container.get("restartCount", 0)
                for pod in pod_data.get("items", [])
                for container in pod.get("status", {}).get("containerStatuses", [])
            ),
            default=0,
        )
        metrics = record["metrics"]
        record["signal_visible"] = (
            (metrics["error_rate"] is not None and metrics["error_rate"] >= 0.10)
            or (
                metrics["p95_latency_seconds"] is not None
                and metrics["p95_latency_seconds"] >= 2.0
            )
            or record["max_service_restart_count"] >= 2
        )
        record["completed_at"] = utc_text()
        save_json(report_path, record)
        print(
            "validation metrics "
            + json.dumps(
                {
                    "error_rate_percent": (
                        metrics["error_rate"] * 100
                        if metrics["error_rate"] is not None
                        else None
                    ),
                    "p95_latency_seconds": metrics["p95_latency_seconds"],
                    "request_rate_per_second": metrics["request_rate_per_second"],
                    "max_service_restart_count": record["max_service_restart_count"],
                    "signal_visible": record["signal_visible"],
                },
                sort_keys=True,
            ),
            flush=True,
        )
        print(
            "raw Loki lines:\n"
            + "\n".join(line["line"] for line in record["raw_loki_logs"]["lines"]),
            flush=True,
        )
        return
    finally:
        record["finally_restore"] = restore()
        record["restored_at"] = utc_text()
        save_json(report_path, record)
        print(f"validation report: {report_path}", flush=True)


if __name__ == "__main__":
    main()
