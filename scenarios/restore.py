import time

from common import (
    ERROR_RATE_QUERY,
    REQUEST_RATE_QUERY,
    print_progress,
    query_value,
    run_command,
)


ZERO_ERROR_SECONDS = 120
RESTORE_TIMEOUT_SECONDS = 300


def main() -> None:
    started = time.monotonic()
    planned_seconds = 450
    steps = [
        (
            "payment-service-image",
            [
                "kubectl",
                "set",
                "image",
                "deployment/payment-service",
                "payment-service=payment-service:v1",
            ],
            30,
        ),
        (
            "payment-service-rollout",
            [
                "kubectl",
                "rollout",
                "status",
                "deployment/payment-service",
                "--timeout=90s",
            ],
            100,
        ),
        (
            "payment-db-replicas",
            ["kubectl", "scale", "deployment/payment-db", "--replicas=1"],
            30,
        ),
        (
            "payment-db-rollout",
            ["kubectl", "rollout", "status", "deployment/payment-db", "--timeout=60s"],
            70,
        ),
        (
            "load-gen-replicas",
            ["kubectl", "scale", "deployment/load-gen", "--replicas=1"],
            30,
        ),
        (
            "load-gen-rollout",
            ["kubectl", "rollout", "status", "deployment/load-gen", "--timeout=60s"],
            70,
        ),
    ]
    for step, args, timeout in steps:
        print_progress(f"{step}-start", started, planned_seconds)
        run_command(args, timeout=timeout)
        print_progress(f"{step}-complete", started, planned_seconds)

    zero_since: float | None = None
    zero_wait_started = time.monotonic()
    while time.monotonic() - zero_wait_started < RESTORE_TIMEOUT_SECONDS:
        elapsed = time.monotonic() - started
        error_rate = query_value(ERROR_RATE_QUERY)
        request_rate = query_value(REQUEST_RATE_QUERY)
        if error_rate == 0 and request_rate is not None and request_rate > 0:
            if zero_since is None:
                zero_since = time.monotonic()
            stable_for = time.monotonic() - zero_since
            print(
                f"restore check elapsed={elapsed:.1f}s error_rate={error_rate} "
                f"request_rate={request_rate} zero_for={stable_for:.1f}s "
                f"required={ZERO_ERROR_SECONDS}s",
                flush=True,
            )
            print_progress("zero-error-verification", started, planned_seconds)
            if stable_for >= ZERO_ERROR_SECONDS:
                break
        else:
            zero_since = None
            print(
                f"restore check elapsed={elapsed:.1f}s error_rate={error_rate} "
                f"request_rate={request_rate} zero_for=reset",
                flush=True,
            )
        time.sleep(10)
    else:
        raise TimeoutError(
            f"Service did not have {ZERO_ERROR_SECONDS}s of measured zero errors "
            f"within {RESTORE_TIMEOUT_SECONDS}s after workload restoration"
        )

    run_command(
        ["kubectl", "get", "deployment", "payment-service", "payment-db", "load-gen", "-o", "wide"],
        timeout=30,
    )
    print_progress("restore-complete", started, RESTORE_TIMEOUT_SECONDS)


if __name__ == "__main__":
    main()
