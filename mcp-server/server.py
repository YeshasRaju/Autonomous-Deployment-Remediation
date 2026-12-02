"""Scoped MCP tools for the payment-service Kubernetes workload."""

from __future__ import annotations

import json
import math
import os
import subprocess
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import requests
from mcp.server.fastmcp import FastMCP


ALLOWED_SERVICES = {"payment-service"}
DEFAULT_PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://127.0.0.1:9090")
DEFAULT_LOKI_URL = os.getenv("LOKI_URL", "http://127.0.0.1:3100")
DEFAULT_ROLLOUT_TIMEOUT = int(os.getenv("ROLLOUT_TIMEOUT_SECONDS", "180"))
MAX_SCALE_REPLICAS = 10
MAX_VERIFICATION_REQUESTS = 100
VERIFICATION_TIMEOUT_SECONDS = 30

mcp = FastMCP("deployment-remediation")


class ToolError(RuntimeError):
    """An external dependency or safety check prevented a tool action."""


def validate_service(service: str) -> None:
    if service not in ALLOWED_SERVICES:
        allowed = ", ".join(sorted(ALLOWED_SERVICES))
        raise ToolError(f"service {service!r} is not allowed; allowed services: {allowed}")


def kubectl(*args: str, timeout: int | None = None) -> str:
    try:
        result = subprocess.run(
            ["kubectl", *args], check=False, capture_output=True, text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as error:
        raise ToolError(
            f"kubectl {' '.join(args)} timed out after {timeout}s"
        ) from error
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise ToolError(f"kubectl {' '.join(args)} failed: {detail}")
    return result.stdout


def query_prometheus(query: str) -> list[dict[str, Any]]:
    try:
        response = requests.get(
            f"{DEFAULT_PROMETHEUS_URL.rstrip('/')}/api/v1/query",
            params={"query": query}, timeout=10
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as error:
        raise ToolError(f"Prometheus query failed: {error}") from error
    if payload.get("status") != "success":
        raise ToolError(f"Prometheus query was not successful: {payload}")
    return payload.get("data", {}).get("result", [])


def query_prometheus_range(query: str, start: datetime, end: datetime,
                           step_seconds: int) -> list[dict[str, Any]]:
    try:
        response = requests.get(
            f"{DEFAULT_PROMETHEUS_URL.rstrip('/')}/api/v1/query_range",
            params={
                "query": query,
                "start": start.timestamp(),
                "end": end.timestamp(),
                "step": step_seconds,
            },
            timeout=10,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as error:
        raise ToolError(f"Prometheus range query failed: {error}") from error
    if payload.get("status") != "success":
        raise ToolError(f"Prometheus range query was not successful: {payload}")
    return payload.get("data", {}).get("result", [])


def scalar_result(results: list[dict[str, Any]]) -> float | None:
    if not results:
        return None
    try:
        value = float(results[0]["value"][1])
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise ToolError(f"unexpected Prometheus result: {results[0]}") from error
    return value if math.isfinite(value) else None


def parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def pod_payload(service: str) -> dict[str, Any]:
    return json.loads(kubectl("get", "pods", "-l", f"app={service}", "-o", "json"))


def wait_for_rollout(service: str) -> None:
    kubectl(
        "rollout", "status", f"deployment/{service}",
        f"--timeout={DEFAULT_ROLLOUT_TIMEOUT}s"
    )


def current_revision(service: str) -> int:
    revision = kubectl(
        "get", "deployment", service, "-o",
        "jsonpath={.metadata.annotations.deployment\\.kubernetes\\.io/revision}",
    ).strip()
    try:
        return int(revision)
    except ValueError as error:
        raise ToolError(f"could not read {service} deployment revision: {revision!r}") from error


def action_result(action: str, operation: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return {"success": True, "action": action, **operation()}
    except ToolError as error:
        return {"success": False, "action": action, "error": str(error)}


@mcp.tool()
def get_service_metrics(service: str, window_minutes: int = 5,
                        offset_minutes: int = 0) -> dict[str, Any]:
    """Return error rate and latency metrics for an approved service."""
    validate_service(service)
    if window_minutes < 1:
        raise ToolError("window_minutes must be at least 1")
    if not isinstance(offset_minutes, int) or not 0 <= offset_minutes <= 60:
        raise ToolError("offset_minutes must be an integer between 0 and 60")
    metric = "payment_service_requests_total"
    window = f"{window_minutes}m"
    offset = f" offset {offset_minutes}m" if offset_minutes else ""
    error_query = (
        f'(sum(rate({metric}{{status="500"}}[{window}]{offset})) or vector(0)) '
        f"/ sum(rate({metric}[{window}]{offset}))"
    )
    p95_query = (
        "histogram_quantile(0.95, "
        f"sum by (le) (rate(payment_service_request_duration_seconds_bucket[{window}]{offset}))"
        ")"
    )
    avg_query = (
        f"sum(rate(payment_service_request_duration_seconds_sum[{window}]{offset})) "
        f"/ sum(rate(payment_service_request_duration_seconds_count[{window}]{offset}))"
    )
    error_rate = scalar_result(query_prometheus(error_query))
    p95_seconds = scalar_result(query_prometheus(p95_query))
    avg_seconds = scalar_result(query_prometheus(avg_query))
    return {
        "service": service,
        "window_minutes": window_minutes,
        "offset_minutes": offset_minutes,
        "error_rate": error_rate,
        "error_rate_percent": error_rate * 100 if error_rate is not None else None,
        "p95_latency_seconds": p95_seconds,
        "avg_latency_seconds": avg_seconds,
        "no_data": error_rate is None,
    }


@mcp.tool()
def get_metric_history(service: str, minutes: int = 5,
                       step_seconds: int = 30) -> dict[str, Any]:
    """Return bounded Prometheus history for the approved service."""
    validate_service(service)
    if not isinstance(minutes, int) or not 5 <= minutes <= 60:
        raise ToolError("minutes must be an integer between 5 and 60")
    if not isinstance(step_seconds, int) or not 15 <= step_seconds <= 120:
        raise ToolError("step_seconds must be an integer between 15 and 120")
    metric = "payment_service_requests_total"
    queries = {
        "error_rate_percent": (
            f'(sum(rate({metric}{{status="500"}}[1m])) or vector(0)) '
            f"/ sum(rate({metric}[1m]))"
        ),
        "request_rate_per_second": f"sum(rate({metric}[1m]))",
        "p95_latency_seconds": (
            "histogram_quantile(0.95, "
            "sum by (le) (rate(payment_service_request_duration_seconds_bucket[1m])))"
        ),
    }
    end = datetime.now(timezone.utc)
    start = end - timedelta(minutes=minutes)

    def series(query: str, percent: bool = False) -> list[dict[str, float]]:
        results = query_prometheus_range(query, start, end, step_seconds)
        if not results:
            return []
        values = results[0].get("values", [])
        output = []
        for point in values:
            if len(point) < 2:
                continue
            try:
                timestamp = float(point[0])
                value = float(point[1])
            except (TypeError, ValueError) as error:
                raise ToolError(f"unexpected Prometheus range result: {point}") from error
            if math.isfinite(value):
                output.append({"timestamp": timestamp, "value": value * 100 if percent else value})
        return output

    history = {
        "error_rate_percent": series(queries["error_rate_percent"], percent=True),
        "request_rate_per_second": series(queries["request_rate_per_second"]),
        "p95_latency_seconds": series(queries["p95_latency_seconds"]),
    }
    return {
        "service": service,
        "minutes": minutes,
        "step_seconds": step_seconds,
        **history,
        "no_data": all(not series_values for series_values in history.values()),
    }


@mcp.tool()
def get_recent_logs(service: str, minutes: int = 5, limit: int = 300,
                    filter: str | None = None) -> list[str]:
    """Return a bounded set of recent Loki log lines."""
    validate_service(service)
    if minutes < 1:
        raise ToolError("minutes must be at least 1")
    if not isinstance(limit, int) or not 1 <= limit <= 500:
        raise ToolError("limit must be an integer between 1 and 500")
    end = datetime.now(timezone.utc)
    start_ns = int((end - timedelta(minutes=minutes)).timestamp() * 1_000_000_000)
    end_ns = int(end.timestamp() * 1_000_000_000)

    base_query = f'{{app="{service}"}}'
    filtered_query = (
        f'{{app="{service}"}} '
        '!= "GET /health" '
        '!= "GET /metrics" '
        '!~ \'\" 200 -\''
    )

    def fetch(query: str) -> list[tuple[int, str]]:
        params = {
            "query": query,
            "start": str(start_ns),
            "end": str(end_ns),
            "limit": str(limit),
            "direction": "backward",
        }
        try:
            response = requests.get(
                f"{DEFAULT_LOKI_URL.rstrip('/')}/loki/api/v1/query_range",
                params=params, timeout=10
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as error:
            raise ToolError(f"Loki query failed: {error}") from error
        if payload.get("status") != "success":
            raise ToolError(f"Loki query was not successful: {payload}")
        entries: list[tuple[int, str]] = []
        for stream in payload.get("data", {}).get("result", []):
            for value in stream.get("values", []):
                if len(value) > 1:
                    entries.append((int(value[0]), str(value[1])))
        return entries

    merged: dict[tuple[int, str], tuple[int, str]] = {}
    for entry in fetch(base_query) + fetch(filtered_query):
        merged[(entry[0], entry[1])] = entry
    entries = sorted(merged.values(), key=lambda item: (item[0], item[1]))
    return [line for _, line in entries[-limit:]]


@mcp.tool()
def generate_verification_traffic(service: str, request_count: int) -> dict[str, Any]:
    """Send bounded verification traffic through the approved service."""
    validate_service(service)
    if request_count < 1 or request_count > MAX_VERIFICATION_REQUESTS:
        raise ToolError(
            f"request_count must be between 1 and {MAX_VERIFICATION_REQUESTS}; got {request_count}"
        )
    pod_name = f"verification-load-{uuid.uuid4().hex[:8]}"
    script = (
        "i=0; "
        f"while [ $i -lt {request_count} ]; do "
        f"curl -sS --max-time 10 http://{service}/ >/dev/null; "
        "i=$((i + 1)); done"
    )
    try:
        kubectl(
            "run", pod_name, "--image=curlimages/curl:8.10.1", "--restart=Never",
            "--command", "--", "sh", "-c", script,
            timeout=VERIFICATION_TIMEOUT_SECONDS,
        )
        kubectl(
            "wait", f"--for=jsonpath={{.status.phase}}=Succeeded",
            f"pod/{pod_name}", f"--timeout={VERIFICATION_TIMEOUT_SECONDS}s",
            timeout=VERIFICATION_TIMEOUT_SECONDS + 5,
        )
    except ToolError as error:
        return {"success": False, "service": service, "requests_sent": 0, "error": str(error)}
    finally:
        subprocess.run(
            ["kubectl", "delete", "pod", pod_name, "--ignore-not-found=true"],
            check=False, capture_output=True, text=True,
        )
    return {"service": service, "requests_sent": request_count}


@mcp.tool()
def get_recent_deployments(service: str, window_minutes: int = 10) -> dict[str, Any]:
    """Detect a recent rollout from pod and ReplicaSet creation timestamps."""
    validate_service(service)
    if window_minutes < 1:
        raise ToolError("window_minutes must be at least 1")
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)
    pods = pod_payload(service).get("items", [])
    recent_pods = [
        pod for pod in pods
        if pod.get("metadata", {}).get("creationTimestamp")
        and parse_timestamp(pod["metadata"]["creationTimestamp"]) >= cutoff
    ]
    if not recent_pods:
        return {"service": service, "rollout_happened": False, "window_minutes": window_minutes}
    newest = max(recent_pods, key=lambda pod: pod["metadata"]["creationTimestamp"])
    rollout_time = parse_timestamp(newest["metadata"]["creationTimestamp"])
    revision = None
    for owner in newest.get("metadata", {}).get("ownerReferences", []):
        if owner.get("kind") == "ReplicaSet":
            rs = json.loads(kubectl("get", "rs", owner["name"], "-o", "json"))
            revision = rs.get("metadata", {}).get("annotations", {}).get(
                "deployment.kubernetes.io/revision"
            )
            break
    previous_revision = None
    replica_sets = json.loads(
        kubectl("get", "rs", "-l", f"app={service}", "-o", "json")
    ).get("items", [])
    revisions = sorted(
        {
            int(rs["metadata"]["annotations"]["deployment.kubernetes.io/revision"])
            for rs in replica_sets
            if rs.get("metadata", {}).get("annotations", {}).get(
                "deployment.kubernetes.io/revision"
            )
        },
        reverse=True,
    )
    if revision is not None:
        previous = [item for item in revisions if item < int(revision)]
        previous_revision = previous[0] if previous else None
    return {
        "service": service,
        "rollout_happened": True,
        "rollout_time": rollout_time.isoformat(),
        "revision": int(revision) if revision is not None else None,
        "previous_revision": previous_revision,
        "window_minutes": window_minutes,
    }


@mcp.tool()
def get_pod_status(service: str) -> list[dict[str, Any]]:
    """Return bounded status information for each approved service pod."""
    validate_service(service)
    statuses = []
    now = datetime.now(timezone.utc)
    for pod in pod_payload(service).get("items", []):
        metadata = pod.get("metadata", {})
        status = pod.get("status", {})
        containers = status.get("containerStatuses", [])
        recent_restart_count = 0
        restart_timing_available = True
        for container in containers:
            terminated = container.get("lastState", {}).get("terminated")
            if not terminated or not terminated.get("finishedAt"):
                restart_timing_available = False
                continue
            finished_at = parse_timestamp(terminated["finishedAt"])
            if now - finished_at <= timedelta(minutes=15):
                recent_restart_count += int(container.get("restartCount", 0))
        statuses.append({
            "name": metadata.get("name"),
            "status": status.get("phase"),
            "restart_count": sum(container.get("restartCount", 0) for container in containers),
            "recent_restart_count": recent_restart_count,
            "restart_timing_available": restart_timing_available,
            "ready": bool(containers) and all(container.get("ready", False) for container in containers),
            "last_state_reasons": [
                state.get("reason")
                for container in containers
                for state in (container.get("lastState", {}).values() or [])
                if state.get("reason") and state.get("reason") != "Unknown"
            ],
            "containers": [
                {
                    "name": container.get("name"),
                    "restart_count": int(container.get("restartCount", 0)),
                    "last_terminated_at": (
                        container.get("lastState", {}).get("terminated", {}).get("finishedAt")
                    ),
                    "reason": container.get("lastState", {}).get("terminated", {}).get("reason"),
                }
                for container in containers
            ],
        })
    return statuses


@mcp.tool()
def get_similar_incidents(service: str) -> list[Any]:
    """Stub until PostgreSQL-backed incident history exists."""
    validate_service(service)
    # This will query PostgreSQL once incident history exists.
    return []


@mcp.tool()
def rollback_deployment(service: str, to_revision: int | None = None) -> dict[str, Any]:
    """Rollback an approved deployment to an explicit or immediately prior revision."""
    validate_service(service)

    def rollback() -> dict[str, Any]:
        target = to_revision if to_revision is not None else current_revision(service) - 1
        if target < 1:
            raise ToolError(f"invalid rollback target revision: {target}")
        kubectl("rollout", "undo", f"deployment/{service}", f"--to-revision={target}")
        wait_for_rollout(service)
        return {"service": service, "revision": target}

    return action_result("rollback_deployment", rollback)


@mcp.tool()
def restart_workload(service: str) -> dict[str, Any]:
    """Perform and mechanically verify a rolling restart."""
    validate_service(service)
    def restart() -> dict[str, Any]:
        kubectl("rollout", "restart", f"deployment/{service}")
        wait_for_rollout(service)
        return {"service": service}
    return action_result("restart_workload", restart)


@mcp.tool()
def scale_workload(service: str, replicas: int) -> dict[str, Any]:
    """Scale an approved deployment, allowing only 1 through 10 replicas."""
    validate_service(service)
    if replicas < 1 or replicas > MAX_SCALE_REPLICAS:
        return {
            "success": False, "action": "scale_workload", "service": service,
            "error": f"replicas must be between 1 and {MAX_SCALE_REPLICAS}; got {replicas}",
        }

    def scale() -> dict[str, Any]:
        kubectl("scale", f"deployment/{service}", f"--replicas={replicas}")
        kubectl(
            "wait", f"--for=jsonpath={{.status.readyReplicas}}={replicas}",
            f"deployment/{service}", f"--timeout={DEFAULT_ROLLOUT_TIMEOUT}s"
        )
        return {"service": service, "replicas": replicas}
    return action_result("scale_workload", scale)


@mcp.tool()
def pause_rollout(service: str) -> dict[str, Any]:
    """Pause an approved deployment rollout."""
    validate_service(service)
    def pause() -> dict[str, Any]:
        kubectl("rollout", "pause", f"deployment/{service}")
        return {"service": service}
    return action_result("pause_rollout", pause)


if __name__ == "__main__":
    mcp.run(transport="stdio")
