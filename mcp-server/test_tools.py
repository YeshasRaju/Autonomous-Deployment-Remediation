"""Direct MCP client smoke test; no LLM is involved."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import requests
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


SERVER = Path(__file__).with_name("server.py")
STABILIZATION_SECONDS = int(os.getenv("MCP_TEST_STABILIZATION_SECONDS", "70"))


def run_kubectl(*args: str, timeout: int = 240) -> str:
    result = subprocess.run(["kubectl", *args], capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())
    return result.stdout.strip()


def start_port_forward(service: str, local_port: int, remote_port: int) -> subprocess.Popen[str]:
    process = subprocess.Popen(
        ["kubectl", "port-forward", f"service/{service}", f"{local_port}:{remote_port}"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True,
    )
    deadline = time.time() + 20
    ready_path = "/-/ready" if service == "prometheus" else "/ready"
    while time.time() < deadline:
        try:
            if requests.get(f"http://127.0.0.1:{local_port}{ready_path}", timeout=1).ok:
                return process
        except requests.RequestException:
            time.sleep(0.5)
    process.terminate()
    raise RuntimeError(f"port-forward for {service} did not become ready")


def call_result(result: Any) -> Any:
    if getattr(result, "isError", False):
        text = "\n".join(item.text for item in result.content if hasattr(item, "text"))
        raise RuntimeError("MCP tool error: " + text)
    values = []
    for item in result.content:
        if hasattr(item, "text"):
            try:
                values.append(json.loads(item.text))
            except json.JSONDecodeError:
                values.append(item.text)
    if len(values) == 1:
        return values[0]
    return values


async def main() -> None:
    prometheus_forward = start_port_forward("prometheus", 9090, 9090)
    loki_forward = start_port_forward("loki", 3100, 3100)
    params = StdioServerParameters(command=sys.executable, args=[str(SERVER)], env=os.environ.copy())
    try:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()

                async def call(name: str, arguments: dict[str, Any]) -> Any:
                    value = call_result(await session.call_tool(name, arguments))
                    print(f"\n>>> {name}({json.dumps(arguments)})")
                    print(json.dumps(value, indent=2))
                    return value

                run_kubectl("set", "image", "deployment/payment-service", "payment-service=payment-service:v1")
                run_kubectl("rollout", "status", "deployment/payment-service", "--timeout=180s")
                run_kubectl("run", "load-test", "--image=curlimages/curl:8.10.1", "--restart=Never", "--rm", "-i", "--", "sh", "-c", "for i in $(seq 1 20); do curl -s http://payment-service/; done", timeout=120)
                await asyncio.sleep(20)
                await call("get_pod_status", {"service": "payment-service"})
                await call("get_service_metrics", {"service": "payment-service", "window_minutes": 5})
                await call("get_similar_incidents", {"service": "payment-service"})

                run_kubectl("set", "image", "deployment/payment-service", "payment-service=payment-service:v2")
                run_kubectl("rollout", "status", "deployment/payment-service", "--timeout=180s")
                run_kubectl("run", "load-test", "--image=curlimages/curl:8.10.1", "--restart=Never", "--rm", "-i", "--", "sh", "-c", "for i in $(seq 1 50); do curl -s http://payment-service/; done", timeout=180)
                await asyncio.sleep(20)
                await call("get_service_metrics", {"service": "payment-service", "window_minutes": 5})
                await call("get_recent_logs", {"service": "payment-service", "minutes": 5, "filter": "database connection timeout"})
                deployment = await call("get_recent_deployments", {"service": "payment-service", "window_minutes": 10})
                await call("rollback_deployment", {"service": "payment-service", "to_revision": deployment.get("previous_revision")})
                run_kubectl("run", "load-test", "--image=curlimages/curl:8.10.1", "--restart=Never", "--rm", "-i", "--", "sh", "-c", "for i in $(seq 1 20); do curl -s http://payment-service/; done", timeout=120)
                print(f"\nWaiting {STABILIZATION_SECONDS}s for the PromQL window to clear...")
                await asyncio.sleep(STABILIZATION_SECONDS)
                run_kubectl("run", "load-test", "--image=curlimages/curl:8.10.1", "--restart=Never", "--rm", "-i", "--", "sh", "-c", "for i in $(seq 1 20); do curl -s http://payment-service/; done", timeout=120)
                await asyncio.sleep(20)
                await call("get_service_metrics", {"service": "payment-service", "window_minutes": 1})

                await call("get_pod_status", {"service": "payment-service"})
                await call("restart_workload", {"service": "payment-service"})
                await call("scale_workload", {"service": "payment-service", "replicas": 2})
                await call("scale_workload", {"service": "payment-service", "replicas": 11})
                await call("pause_rollout", {"service": "payment-service"})
                try:
                    await call("get_pod_status", {"service": "some-other-service"})
                except RuntimeError as error:
                    print("\n>>> allowlist rejection")
                    print(str(error))
    finally:
        run_kubectl("rollout", "resume", "deployment/payment-service")
        run_kubectl("scale", "deployment/payment-service", "--replicas=3")
        run_kubectl("rollout", "status", "deployment/payment-service", "--timeout=180s")
        for process in (prometheus_forward, loki_forward):
            process.terminate()
            process.wait(timeout=10)


if __name__ == "__main__":
    asyncio.run(main())
