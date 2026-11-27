import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
SCENARIO_FILE = ROOT / "scenarios" / "SCENARIOS.md"
RUNS_DIR = ROOT / "scenarios" / "runs"
PROMETHEUS_URL = "http://127.0.0.1:9090"
LOKI_URL = "http://127.0.0.1:3100"
SCENARIOS_SHA256 = "CA6B8604AB902C707D41E8C0E713EF9EB1297F241212E4DE084ED9BA412DE0B2"

ERROR_RATE_QUERY = (
    '(sum(rate(payment_service_requests_total{status="500"}[1m])) or vector(0)) '
    "/ sum(rate(payment_service_requests_total[1m]))"
)
REQUEST_RATE_QUERY = "sum(rate(payment_service_requests_total[1m]))"
P95_QUERY = (
    "histogram_quantile(0.95, "
    "sum by (le) (rate(payment_service_request_duration_seconds_bucket[1m])))"
)
LOKI_QUERY = '{app="payment-service"}'
LOKI_LIMIT = 5000


class CommandError(RuntimeError):
    pass


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_text(value: datetime | None = None) -> str:
    return (value or utc_now()).isoformat().replace("+00:00", "Z")


def parse_scenarios() -> dict[str, dict[str, Any]]:
    scenarios: dict[str, dict[str, Any]] = {}
    for raw_line in SCENARIO_FILE.read_text(encoding="utf-8").splitlines():
        if not raw_line.startswith("| ") or raw_line.startswith("|---"):
            continue
        columns = [column.strip() for column in raw_line.strip().strip("|").split("|")]
        if (
            len(columns) != 6
            or not columns[0].startswith(("D", "I", "H"))
            or not columns[0][1:].isdigit()
        ):
            continue
        scenario_id, name, steps, expected, forbidden, rationale = columns
        scenarios[scenario_id] = {
            "id": scenario_id,
            "name": name.strip("`"),
            "steps": steps,
            "expected_action": expected.strip("`"),
            "forbidden_actions": [
                action.strip().strip("`")
                for action in forbidden.split(",")
            ],
            "rationale": rationale,
        }
    if len(scenarios) != 11:
        raise ValueError(f"Expected 11 scenario rows in {SCENARIO_FILE}, found {len(scenarios)}")
    return scenarios


def print_progress(step: str, started: float, planned_seconds: float) -> None:
    elapsed = time.monotonic() - started
    eta = max(0, planned_seconds - elapsed)
    print(
        f"progress step={step} elapsed={elapsed:.1f}s ETA={eta:.1f}s",
        flush=True,
    )


def run_command(
    args: list[str],
    *,
    timeout: int = 30,
    log_path: Path | None = None,
    check: bool = True,
    echo_output: bool = True,
) -> subprocess.CompletedProcess[str]:
    started_at = utc_text()
    try:
        result = subprocess.run(
            args,
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        stdout = error.stdout or ""
        stderr = error.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        record_command(
            log_path,
            {
                "started_at": started_at,
                "ended_at": utc_text(),
                "args": args,
                "timeout_seconds": timeout,
                "timed_out": True,
                "stdout": stdout,
                "stderr": stderr,
            },
        )
        print(f"$ {subprocess.list2cmdline(args)}", flush=True)
        if stdout:
            print(stdout, end="" if stdout.endswith("\n") else "\n", flush=True)
        if stderr:
            print(stderr, end="" if stderr.endswith("\n") else "\n", file=sys.stderr, flush=True)
        raise CommandError(
            f"Command timed out after {timeout}s: {subprocess.list2cmdline(args)}\n"
            f"stdout:\n{stdout}\nstderr:\n{stderr}"
        ) from error

    record_command(
        log_path,
        {
            "started_at": started_at,
            "ended_at": utc_text(),
            "args": args,
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
        },
    )
    print(f"$ {subprocess.list2cmdline(args)}", flush=True)
    if echo_output and result.stdout:
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n", flush=True)
    if echo_output and result.stderr:
        print(
            result.stderr,
            end="" if result.stderr.endswith("\n") else "\n",
            file=sys.stderr,
            flush=True,
        )
    if check and result.returncode:
        raise CommandError(
            f"Command failed with exit code {result.returncode}: "
            f"{subprocess.list2cmdline(args)}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def record_command(log_path: Path | None, entry: dict[str, Any]) -> None:
    if log_path is None:
        return
    with log_path.open("a", encoding="utf-8") as output:
        output.write(json.dumps(entry, ensure_ascii=False) + "\n")


def http_json(
    base_url: str,
    path: str,
    params: dict[str, Any],
    *,
    timeout: int = 20,
) -> dict[str, Any]:
    url = f"{base_url}{path}?{urlencode(params)}"
    try:
        with urlopen(url, timeout=timeout) as response:
            body = response.read().decode("utf-8")
    except HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {error.code} from {url}: {body}") from error
    except URLError as error:
        raise RuntimeError(f"Request failed for {url}: {error}") from error
    try:
        return json.loads(body)
    except json.JSONDecodeError as error:
        raise RuntimeError(f"Invalid JSON from {url}: {body}") from error


def query_value(query: str, *, timestamp: float | None = None) -> float | None:
    params: dict[str, Any] = {"query": query}
    if timestamp is not None:
        params["time"] = timestamp
    response = http_json(PROMETHEUS_URL, "/api/v1/query", params)
    if response.get("status") != "success":
        raise RuntimeError(f"Prometheus query failed: {response}")
    results = response.get("data", {}).get("result", [])
    if not results:
        return None
    value = results[0].get("value")
    return float(value[1]) if value and value[1] not in ("NaN", "+Inf", "-Inf") else None


def query_range(query: str, start: float, end: float, step: int = 15) -> dict[str, Any]:
    response = http_json(
        PROMETHEUS_URL,
        "/api/v1/query_range",
        {"query": query, "start": start, "end": end, "step": step},
    )
    if response.get("status") != "success":
        raise RuntimeError(f"Prometheus range query failed: {response}")
    return response


def save_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
