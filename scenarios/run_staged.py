import argparse
import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from common import (
    ERROR_RATE_QUERY,
    RUNS_DIR,
    SCENARIOS_SHA256,
    parse_scenarios,
    query_range,
    run_command,
    save_json,
    utc_now,
    utc_text,
)
from run_scenario import (
    DEPLOY_IMAGE,
    FAULT_DELAY_SECONDS,
    NO_DEPLOY_BASELINE_MINUTES,
    OBSERVATION_MINUTES as RUN_OBSERVATION_MINUTES,
    SnapshotSampler,
    capture_loki,
    capture_prometheus,
    deployment_revision,
    get_deployment,
    run_restore,
    save_rollout_evidence,
    set_fault,
    wait_phase,
)


MAX_BASELINE_SEGMENT_MINUTES = 7


def load_metadata(run_dir: Path) -> dict[str, Any]:
    return json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))


def write_metadata(run_dir: Path, metadata: dict[str, Any]) -> None:
    save_json(run_dir / "metadata.json", metadata)


def find_run(scenario_id: str) -> Path:
    incomplete = []
    for path in sorted(RUNS_DIR.glob(f"{scenario_id}-*")):
        if not path.is_dir() or (path / "COMPLETE").is_file():
            continue
        metadata_path = path / "metadata.json"
        if not metadata_path.exists():
            incomplete.append(path)
            continue
        metadata = load_metadata(path)
        if metadata.get("stage") not in ("aborted", "aborting"):
            incomplete.append(path)
    if len(incomplete) > 1:
        raise RuntimeError(
            f"Multiple incomplete runs for {scenario_id}; resolve them manually: "
            + ", ".join(str(path) for path in incomplete)
        )
    if incomplete:
        return incomplete[0]
    raise FileNotFoundError(
        f"No incomplete {scenario_id} run. Start one with the 'start' stage."
    )


def parse_epoch(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def require_phase(metadata: dict[str, Any], expected: str) -> None:
    if metadata.get("stage") != expected:
        raise RuntimeError(
            f"Run is at stage {metadata.get('stage')!r}; expected {expected!r}."
        )


def start_run(scenario_id: str) -> Path:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    if any(
        path.is_dir()
        for path in RUNS_DIR.glob(f"{scenario_id}-*")
        if (path / "COMPLETE").is_file()
    ):
        raise RuntimeError(
            f"{scenario_id} already has a COMPLETE run; refusing to create a duplicate."
        )
    try:
        existing_run = find_run(scenario_id)
    except FileNotFoundError:
        existing_run = None
    if existing_run is not None:
        existing_metadata = load_metadata(existing_run)
        if existing_metadata.get("stage") != "starting":
            raise RuntimeError(
                f"{scenario_id} already has an incomplete run at "
                f"{existing_metadata.get('stage')!r}; resume that stage."
            )
        run_dir = existing_run
        metadata = existing_metadata
    else:
        run_dir = RUNS_DIR / f"{scenario_id}-{utc_now().strftime('%Y%m%dT%H%M%SZ')}"
        run_dir.mkdir()
        metadata = {
            "scenario_id": scenario_id,
            "ground_truth": None,
            "scenario_sha256": SCENARIOS_SHA256,
            "image_tags": {},
            "revision_before": None,
            "revision_after": None,
            "baseline_start": None,
            "baseline_minutes": (
                NO_DEPLOY_BASELINE_MINUTES
                if scenario_id in ("I1", "I3")
                else 5
            ),
            "rollout": None,
            "fault_start": None,
            "window_end": None,
            "started_at": utc_text(),
            "completed_at": None,
            "stage": "starting",
        }
        write_metadata(run_dir, metadata)

    started = time.monotonic()
    run_restore(run_dir, "startup", started, 600)
    deployment = get_deployment(run_dir / "commands.jsonl")
    image = deployment["spec"]["template"]["spec"]["containers"][0]["image"]
    revision = deployment_revision(deployment)
    if image != "payment-service:v1":
        raise RuntimeError(
            f"Expected restored image payment-service:v1, found {image}."
        )
    metadata["ground_truth"] = parse_scenarios()[scenario_id]
    metadata["revision_before"] = revision
    metadata["image_tags"]["before"] = image
    metadata["image_tags"]["scenario"] = image
    metadata["baseline_start"] = utc_text()
    metadata["stage"] = "baseline"
    write_metadata(run_dir, metadata)
    print(f"run={run_dir} stage=baseline", flush=True)
    return run_dir


def baseline_is_healthy(run_dir: Path, metadata: dict[str, Any]) -> None:
    deployment = get_deployment(run_dir / "commands.jsonl")
    image = deployment["spec"]["template"]["spec"]["containers"][0]["image"]
    if image != metadata["image_tags"]["before"]:
        raise RuntimeError(
            f"Deployment changed during baseline: expected "
            f"{metadata['image_tags']['before']}, found {image}."
        )
    revision = deployment_revision(deployment)
    if revision != metadata["revision_before"]:
        raise RuntimeError(
            f"Deployment revision changed during baseline: expected "
            f"{metadata['revision_before']}, found {revision}."
        )

    start = parse_epoch(metadata["baseline_start"])
    end = utc_now().timestamp()
    response = query_range(ERROR_RATE_QUERY, start, end, step=15)
    values = [
        float(raw)
        for result in response.get("data", {}).get("result", [])
        for _, raw in result.get("values", [])
        if raw not in ("NaN", "+Inf", "-Inf")
    ]
    if not values:
        raise RuntimeError("Prometheus returned no baseline error-rate samples.")
    if any(value > 0 for value in values):
        raise RuntimeError(
            "Baseline included HTTP 500 responses; do not trigger this scenario."
        )


def run_baseline(run_dir: Path, requested_minutes: int | None) -> None:
    metadata = load_metadata(run_dir)
    require_phase(metadata, "baseline")
    required_seconds = int(metadata["baseline_minutes"]) * 60
    baseline_start = parse_epoch(metadata["baseline_start"])
    remaining = max(0, required_seconds - (utc_now().timestamp() - baseline_start))
    if remaining <= 0:
        baseline_is_healthy(run_dir, metadata)
        metadata["stage"] = "trigger"
        write_metadata(run_dir, metadata)
        print("baseline complete and healthy", flush=True)
        return

    minutes = min(
        requested_minutes if requested_minutes is not None else MAX_BASELINE_SEGMENT_MINUTES,
        MAX_BASELINE_SEGMENT_MINUTES,
    )
    if minutes < 1:
        raise ValueError("--minutes must be at least 1")
    seconds = min(remaining, minutes * 60)
    started = time.monotonic()
    sampler = SnapshotSampler(run_dir, run_dir / "commands.jsonl")
    sampler.start()
    try:
        wait_phase(seconds, "baseline-segment", started=started, planned_seconds=seconds)
    finally:
        sampler.stop()

    metadata = load_metadata(run_dir)
    if utc_now().timestamp() >= baseline_start + required_seconds:
        baseline_is_healthy(run_dir, metadata)
        metadata["stage"] = "trigger"
        write_metadata(run_dir, metadata)
        print("baseline complete; next stage=trigger", flush=True)
    else:
        remaining_minutes = (baseline_start + required_seconds - utc_now().timestamp()) / 60
        print(
            f"baseline segment complete; {remaining_minutes:.2f} healthy minutes remain",
            flush=True,
        )


def set_image(
    image: str, log_path: Path
) -> dict[str, Any] | None:
    result = run_command(
        [
            "kubectl",
            "set",
            "image",
            "deployment/payment-service",
            f"payment-service=payment-service:{image}",
        ],
        timeout=30,
        log_path=log_path,
    )
    if result.returncode:
        raise RuntimeError(f"Image update failed: {result.stderr}")
    rollout = run_command(
        [
            "kubectl",
            "rollout",
            "status",
            "deployment/payment-service",
            "--timeout=120s",
        ],
        timeout=130,
        log_path=log_path,
        check=image != "v6",
    )
    if rollout.returncode:
        return {
            "returncode": rollout.returncode,
            "stdout": rollout.stdout,
            "stderr": rollout.stderr,
        }
    return None


def trigger(run_dir: Path) -> None:
    metadata = load_metadata(run_dir)
    require_phase(metadata, "trigger")
    scenario_id = metadata["scenario_id"]
    log_path = run_dir / "commands.jsonl"
    metadata["stage"] = "triggering"
    write_metadata(run_dir, metadata)

    if scenario_id in DEPLOY_IMAGE:
        image = DEPLOY_IMAGE[scenario_id]
        rollout_start = utc_now()
        metadata["rollout"] = utc_text(rollout_start)
        metadata["image_tags"]["scenario"] = f"payment-service:{image}"
        if scenario_id.startswith("D"):
            metadata["fault_start"] = utc_text(rollout_start)
            metadata["window_end"] = utc_text(
                rollout_start + timedelta(minutes=RUN_OBSERVATION_MINUTES)
            )
        write_metadata(run_dir, metadata)
        rollout_error = set_image(image, log_path)
        if rollout_error:
            metadata["rollout_error"] = rollout_error

        deployment = get_deployment(log_path)
        metadata["revision_after"] = deployment_revision(deployment)

        if scenario_id in FAULT_DELAY_SECONDS:
            delay = FAULT_DELAY_SECONDS[scenario_id]
            started = time.monotonic()
            wait_phase(delay, "healthy-post-rollout-delay", started=started, planned_seconds=delay)
            fault_start = utc_now()
            set_fault(scenario_id, utc_text(fault_start), log_path, metadata)
        elif scenario_id == "H1":
            metadata["fault"] = {"type": "none"}
            fault_start = utc_now()
            metadata["fault_start"] = utc_text(fault_start)
            metadata["window_end"] = utc_text(
                fault_start + timedelta(minutes=RUN_OBSERVATION_MINUTES)
            )
        else:
            metadata["fault"] = {"type": "deployment-regression", "image": image}
            fault_start = rollout_start
    elif scenario_id in ("I1", "I3"):
        fault_start = utc_now()
        set_fault(scenario_id, utc_text(fault_start), log_path, metadata)
    else:
        raise RuntimeError(f"Unsupported scenario at trigger stage: {scenario_id}")

    metadata["fault_start"] = utc_text(fault_start)
    metadata["window_end"] = utc_text(
        fault_start + timedelta(minutes=RUN_OBSERVATION_MINUTES)
    )
    metadata["stage"] = "observe"
    write_metadata(run_dir, metadata)
    print(
        f"trigger complete fault_start={metadata['fault_start']} "
        f"window_end={metadata['window_end']} next=observe",
        flush=True,
    )


def observe(run_dir: Path) -> None:
    metadata = load_metadata(run_dir)
    require_phase(metadata, "observe")
    end = parse_epoch(metadata["window_end"])
    remaining = max(0, end - utc_now().timestamp())
    if remaining:
        started = time.monotonic()
        sampler = SnapshotSampler(run_dir, run_dir / "commands.jsonl")
        sampler.start()
        try:
            wait_phase(remaining, "observation", started=started, planned_seconds=remaining)
        finally:
            sampler.stop()
    metadata = load_metadata(run_dir)
    metadata["stage"] = "capture"
    write_metadata(run_dir, metadata)
    print("observation complete; next stage=capture", flush=True)


def capture(run_dir: Path) -> None:
    metadata = load_metadata(run_dir)
    require_phase(metadata, "capture")
    start = parse_epoch(metadata["baseline_start"])
    end = parse_epoch(metadata["window_end"])
    for name in (
        "prometheus.json",
        "loki.jsonl",
        "loki_slices.jsonl",
        "rollout-history.txt",
        "events.txt",
    ):
        path = run_dir / name
        if path.exists():
            path.unlink()
    capture_prometheus(run_dir, start, end)
    capture_loki(run_dir, start, end)
    save_rollout_evidence(run_dir, run_dir / "commands.jsonl")
    metadata["completed_at"] = utc_text()
    metadata["stage"] = "restore"
    write_metadata(run_dir, metadata)
    print("evidence captured; next stage=restore", flush=True)


def restore(run_dir: Path) -> None:
    metadata = load_metadata(run_dir)
    if metadata.get("stage") == "complete":
        (run_dir / "COMPLETE").write_text(
            f"completed_at={utc_text()}\n", encoding="utf-8"
        )
        print(f"scenario={metadata['scenario_id']} COMPLETE marker recovered", flush=True)
        return
    require_phase(metadata, "restore")
    started = time.monotonic()
    run_restore(run_dir, "finally", started, 600)
    metadata = load_metadata(run_dir)
    metadata["image_tags"]["restored"] = "payment-service:v1"
    metadata["stage"] = "complete"
    write_metadata(run_dir, metadata)
    (run_dir / "COMPLETE").write_text(
        f"completed_at={utc_text()}\n", encoding="utf-8"
    )
    print(f"scenario={metadata['scenario_id']} complete run={run_dir}", flush=True)


def abort(run_dir: Path) -> None:
    metadata = load_metadata(run_dir)
    if metadata.get("stage") == "complete":
        raise RuntimeError("A completed run cannot be aborted.")
    started = time.monotonic()
    run_restore(run_dir, "abort", started, 600)
    metadata = load_metadata(run_dir)
    metadata["image_tags"]["restored"] = "payment-service:v1"
    metadata["stage"] = "aborted"
    metadata["aborted_at"] = utc_text()
    write_metadata(run_dir, metadata)
    print(f"scenario={metadata['scenario_id']} aborted and restored", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run one bounded, resumable stage of a frozen live scenario."
    )
    parser.add_argument("scenario_id", choices=sorted(parse_scenarios()))
    parser.add_argument(
        "stage",
        choices=("start", "baseline", "trigger", "observe", "capture", "restore", "abort"),
    )
    parser.add_argument(
        "--minutes",
        type=int,
        help=f"Baseline segment length, capped at {MAX_BASELINE_SEGMENT_MINUTES} minutes.",
    )
    args = parser.parse_args()
    if args.stage == "start":
        if args.minutes is not None:
            parser.error("--minutes is valid only for the baseline stage")
        start_run(args.scenario_id)
        return

    run_dir = find_run(args.scenario_id)
    if args.stage == "baseline":
        run_baseline(run_dir, args.minutes)
    elif args.minutes is not None:
        parser.error("--minutes is valid only for the baseline stage")
    elif args.stage == "trigger":
        trigger(run_dir)
    elif args.stage == "observe":
        observe(run_dir)
    elif args.stage == "capture":
        capture(run_dir)
    elif args.stage == "restore":
        restore(run_dir)
    else:
        abort(run_dir)


if __name__ == "__main__":
    main()
