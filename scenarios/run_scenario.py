import argparse
import json
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from common import (
    ERROR_RATE_QUERY,
    LOKI_LIMIT,
    LOKI_QUERY,
    LOKI_URL,
    P95_QUERY,
    PROMETHEUS_URL,
    REQUEST_RATE_QUERY,
    ROOT,
    RUNS_DIR,
    SCENARIOS_SHA256,
    CommandError,
    http_json,
    parse_scenarios,
    print_progress,
    query_range,
    run_command,
    save_json,
    utc_now,
    utc_text,
)


BASELINE_MINUTES = 5
NO_DEPLOY_BASELINE_MINUTES = 12
OBSERVATION_MINUTES = 5
DEPLOY_IMAGE = {
    "D1": "v3",
    "D2": "v4",
    "D3": "v5",
    "D4": "v6",
    "D5": "v2",
    "I2": "v1b",
    "I4": "v1b",
    "I5": "v1b",
    "H1": "v1b",
}
FAULT_DELAY_SECONDS = {"I2": 240, "I4": 240, "I5": 90}
FAULT_TARGET_LOADGEN_REPLICAS = 4
POD_SNAPSHOT_SECONDS = 30


def append_jsonl(path: Path, value: Any) -> None:
    with path.open("a", encoding="utf-8") as output:
        output.write(json.dumps(value, ensure_ascii=False) + "\n")


class SnapshotSampler:
    def __init__(self, run_dir: Path, command_log: Path):
        self.run_dir = run_dir
        self.command_log = command_log
        self.stop_event = threading.Event()
        self.errors: list[Exception] = []
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.thread.join(timeout=25)
        if self.thread.is_alive():
            raise TimeoutError("Pod snapshot sampler did not stop within 25 seconds")
        if self.errors:
            raise RuntimeError(f"Pod snapshot failed: {self.errors[0]}") from self.errors[0]

    def _run(self) -> None:
        snapshot_path = self.run_dir / "pods.jsonl"
        restart_path = self.run_dir / "restart_counts.jsonl"
        while not self.stop_event.is_set():
            captured_at = utc_text()
            try:
                result = subprocess.run(
                    ["kubectl", "get", "pods", "-o", "json"],
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=20,
                    check=False,
                )
                if result.returncode:
                    raise CommandError(
                        f"kubectl get pods failed with exit code {result.returncode}\n"
                        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
                    )
                pod_data = json.loads(result.stdout)
                append_jsonl(
                    snapshot_path,
                    {"captured_at": captured_at, "pods": pod_data},
                )
                restarts = []
                for pod in pod_data.get("items", []):
                    statuses = pod.get("status", {}).get("containerStatuses", [])
                    for container in statuses:
                        restarts.append(
                            {
                                "captured_at": captured_at,
                                "namespace": pod.get("metadata", {}).get("namespace"),
                                "pod": pod.get("metadata", {}).get("name"),
                                "container": container.get("name"),
                                "restart_count": container.get("restartCount", 0),
                                "state": container.get("state"),
                                "last_state": container.get("lastState"),
                            }
                        )
                for entry in restarts:
                    append_jsonl(restart_path, entry)
                print(
                    f"snapshot captured_at={captured_at} pods={len(pod_data.get('items', []))}",
                    flush=True,
                )
            except Exception as error:
                self.errors.append(error)
                self.stop_event.set()
                return
            self.stop_event.wait(POD_SNAPSHOT_SECONDS)


def get_deployment(log_path: Path) -> dict[str, Any]:
    result = run_command(
        ["kubectl", "get", "deployment", "payment-service", "-o", "json"],
        timeout=30,
        log_path=log_path,
    )
    return json.loads(result.stdout)


def deployment_revision(deployment: dict[str, Any]) -> str | None:
    return deployment.get("metadata", {}).get("annotations", {}).get(
        "deployment.kubernetes.io/revision"
    )


def print_step(name: str, started: float, planned_seconds: float) -> None:
    print_progress(name, started, planned_seconds)


def wait_phase(
    seconds: float,
    name: str,
    *,
    started: float,
    planned_seconds: float,
) -> None:
    phase_started = time.monotonic()
    print_step(f"{name}-start", started, planned_seconds)
    next_progress = phase_started + 15
    deadline = phase_started + seconds
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(5, remaining))
        if time.monotonic() >= next_progress:
            print_step(f"{name}-running", started, planned_seconds)
            next_progress = time.monotonic() + 15
    print_step(f"{name}-complete", started, planned_seconds)


def run_restore(run_dir: Path, label: str, started: float, planned_seconds: float) -> None:
    restore_log = run_dir / f"{label}-restore.json"
    print_step(f"{label}-restore-start", started, planned_seconds)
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
    save_json(
        restore_log,
        {
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
        },
    )
    if result.stdout:
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n", flush=True)
    if result.stderr:
        print(
            result.stderr,
            end="" if result.stderr.endswith("\n") else "\n",
            file=sys.stderr,
            flush=True,
        )
    if result.returncode:
        raise CommandError(
            f"{label} restore failed with exit code {result.returncode}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    print_step(f"{label}-restore-complete", started, planned_seconds)


def set_fault(
    scenario_id: str,
    fault_start: str,
    log_path: Path,
    metadata: dict[str, Any],
) -> None:
    if scenario_id in ("I1", "I2", "I5"):
        run_command(
            ["kubectl", "scale", "deployment/payment-db", "--replicas=0"],
            timeout=30,
            log_path=log_path,
        )
        metadata["fault"] = {"type": "payment-db-outage", "replicas": 0}
    elif scenario_id in ("I3", "I4"):
        run_command(
            [
                "kubectl",
                "scale",
                "deployment/load-gen",
                f"--replicas={FAULT_TARGET_LOADGEN_REPLICAS}",
            ],
            timeout=30,
            log_path=log_path,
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
            log_path=log_path,
        )
        metadata["fault"] = {
            "type": "traffic-spike",
            "load_gen_replicas": FAULT_TARGET_LOADGEN_REPLICAS,
        }
    else:
        raise ValueError(f"{scenario_id} does not have a dependency or traffic fault")
    metadata["fault_start"] = fault_start


def capture_prometheus(run_dir: Path, start: float, end: float) -> None:
    queries = {
        "error_rate": ERROR_RATE_QUERY,
        "request_rate_per_second": REQUEST_RATE_QUERY,
        "p95_latency_seconds": P95_QUERY,
    }
    results = {
        name: {
            "query": query,
            "response": query_range(query, start, end, step=15),
        }
        for name, query in queries.items()
    }
    save_json(
        run_dir / "prometheus.json",
        {
            "step_seconds": 15,
            "window_seconds": 60,
            "start_epoch": start,
            "end_epoch": end,
            "queries": results,
        },
    )


def capture_loki(run_dir: Path, start: float, end: float) -> None:
    cursor = start
    slice_index = 0
    while cursor < end:
        slice_end = min(cursor + 60, end)
        params = {
            "query": LOKI_QUERY,
            "start": str(int(cursor * 1_000_000_000)),
            "end": str(int(slice_end * 1_000_000_000)),
            "limit": LOKI_LIMIT,
            "direction": "forward",
        }
        response = http_json(LOKI_URL, "/loki/api/v1/query_range", params)
        if response.get("status") != "success":
            raise RuntimeError(f"Loki query failed for slice {slice_index}: {response}")
        streams = response.get("data", {}).get("result", [])
        returned = 0
        for stream in streams:
            for timestamp, line in stream.get("values", []):
                returned += 1
                append_jsonl(
                    run_dir / "loki.jsonl",
                    {
                        "timestamp_ns": timestamp,
                        "labels": stream.get("stream", {}),
                        "line": line,
                    },
                )
        truncated = returned >= LOKI_LIMIT
        slice_record = {
            "slice": slice_index,
            "start_epoch": cursor,
            "end_epoch": slice_end,
            "limit": LOKI_LIMIT,
            "returned_line_count": returned,
            "truncated": truncated,
            "raw_response": response,
        }
        append_jsonl(run_dir / "loki_slices.jsonl", slice_record)
        print(
            f"Loki slice={slice_index} lines={returned} limit={LOKI_LIMIT} "
            f"truncated={truncated}",
            flush=True,
        )
        cursor = slice_end
        slice_index += 1


def save_rollout_evidence(run_dir: Path, log_path: Path) -> None:
    for name, args in (
        (
            "rollout-history.txt",
            ["kubectl", "rollout", "history", "deployment/payment-service"],
        ),
        (
            "events.txt",
            ["kubectl", "get", "events", "--sort-by=.lastTimestamp"],
        ),
    ):
        result = run_command(
            args,
            timeout=30,
            log_path=log_path,
            check=False,
        )
        text = result.stdout + (("\n" + result.stderr) if result.stderr else "")
        (run_dir / name).write_text(text, encoding="utf-8")
        if result.returncode:
            raise CommandError(
                f"{name} command failed with exit code {result.returncode}\n"
                f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
            )


def run_scenario(scenario_id: str) -> Path:
    ground_truth = parse_scenarios()[scenario_id]
    started = time.monotonic()
    baseline_minutes = (
        NO_DEPLOY_BASELINE_MINUTES
        if scenario_id in ("I1", "I3")
        else BASELINE_MINUTES
    )
    delay_seconds = FAULT_DELAY_SECONDS.get(scenario_id, 0)
    planned_seconds = (
        baseline_minutes * 60
        + delay_seconds
        + OBSERVATION_MINUTES * 60
        + 840
    )
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    run_dir = RUNS_DIR / f"{scenario_id}-{utc_now().strftime('%Y%m%dT%H%M%SZ')}"
    run_dir.mkdir()
    command_log = run_dir / "commands.jsonl"
    metadata: dict[str, Any] = {
        "scenario_id": scenario_id,
        "ground_truth": ground_truth,
        "scenario_sha256": SCENARIOS_SHA256,
        "image_tags": {},
        "revision_before": None,
        "revision_after": None,
        "baseline_start": None,
        "rollout": None,
        "fault_start": None,
        "window_end": None,
        "started_at": utc_text(),
        "completed_at": None,
    }
    save_json(run_dir / "metadata.json", metadata)
    sampler: SnapshotSampler | None = None
    successful = False

    try:
        run_restore(run_dir, "startup", started, planned_seconds)
        before = get_deployment(command_log)
        metadata["revision_before"] = deployment_revision(before)
        image_before = before["spec"]["template"]["spec"]["containers"][0]["image"]
        metadata["image_tags"]["before"] = image_before
        metadata["image_tags"]["scenario"] = image_before

        baseline_start = utc_now()
        metadata["baseline_start"] = utc_text(baseline_start)
        save_json(run_dir / "metadata.json", metadata)
        sampler = SnapshotSampler(run_dir, command_log)
        sampler.start()
        wait_phase(
            baseline_minutes * 60,
            "baseline",
            started=started,
            planned_seconds=planned_seconds,
        )

        scenario_image = DEPLOY_IMAGE.get(scenario_id)
        if scenario_image:
            rollout_time = utc_now()
            metadata["rollout"] = utc_text(rollout_time)
            if scenario_id.startswith("D"):
                metadata["fault_start"] = utc_text(rollout_time)
                metadata["window_end"] = utc_text(
                    rollout_time + timedelta(minutes=OBSERVATION_MINUTES)
                )
            metadata["image_tags"]["scenario"] = f"payment-service:{scenario_image}"
            save_json(run_dir / "metadata.json", metadata)
            result = run_command(
                [
                    "kubectl",
                    "set",
                    "image",
                    "deployment/payment-service",
                    f"payment-service=payment-service:{scenario_image}",
                ],
                timeout=30,
                log_path=command_log,
            )
            if result.returncode:
                raise CommandError(f"Image update failed: {result.stderr}")
            rollout = run_command(
                [
                    "kubectl",
                    "rollout",
                    "status",
                    "deployment/payment-service",
                    "--timeout=120s",
                ],
                timeout=130,
                log_path=command_log,
                check=scenario_id not in ("D4",),
            )
            if rollout.returncode:
                metadata["rollout_error"] = {
                    "returncode": rollout.returncode,
                    "stdout": rollout.stdout,
                    "stderr": rollout.stderr,
                }
            metadata["revision_after"] = deployment_revision(get_deployment(command_log))
            save_json(run_dir / "metadata.json", metadata)

        if scenario_id in FAULT_DELAY_SECONDS:
            wait_phase(
                delay_seconds,
                "post-rollout-healthy-delay",
                started=started,
                planned_seconds=planned_seconds,
            )

        if metadata["fault_start"]:
            fault_start_text = metadata["fault_start"]
            fault_start = datetime.fromisoformat(fault_start_text.replace("Z", "+00:00"))
        else:
            fault_start = utc_now()
            fault_start_text = utc_text(fault_start)
            metadata["fault_start"] = fault_start_text
            metadata["window_end"] = utc_text(
                fault_start + timedelta(minutes=OBSERVATION_MINUTES)
            )
        observation_end = fault_start + timedelta(minutes=OBSERVATION_MINUTES)
        save_json(run_dir / "metadata.json", metadata)

        if scenario_id in ("I1", "I2", "I3", "I4", "I5"):
            set_fault(scenario_id, fault_start_text, command_log, metadata)
        elif scenario_id in ("D1", "D2", "D3", "D4", "D5"):
            metadata["fault"] = {"type": "deployment-regression", "image": scenario_image}
        else:
            metadata["fault"] = {"type": "none"}
        save_json(run_dir / "metadata.json", metadata)

        remaining = max(0, observation_end.timestamp() - time.time())
        wait_phase(
            remaining,
            "observation",
            started=started,
            planned_seconds=planned_seconds,
        )

        sampler.stop()
        sampler = None
        metadata["revision_after"] = deployment_revision(get_deployment(command_log))
        metadata["completed_at"] = utc_text()
        save_json(run_dir / "metadata.json", metadata)
        capture_prometheus(
            run_dir,
            baseline_start.timestamp(),
            observation_end.timestamp(),
        )
        capture_loki(
            run_dir,
            baseline_start.timestamp(),
            observation_end.timestamp(),
        )
        save_rollout_evidence(run_dir, command_log)
        successful = True
    finally:
        try:
            if sampler is not None:
                sampler.stop()
        finally:
            run_restore(run_dir, "finally", started, planned_seconds)
            metadata["image_tags"]["restored"] = "payment-service:v1"
            save_json(run_dir / "metadata.json", metadata)

    if successful:
        (run_dir / "COMPLETE").write_text(
            f"completed_at={utc_text()}\n", encoding="utf-8"
        )
    print(f"run directory: {run_dir}", flush=True)
    return run_dir


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("scenario_id", choices=sorted(parse_scenarios()))
    args = parser.parse_args()
    run_scenario(args.scenario_id)


if __name__ == "__main__":
    main()
