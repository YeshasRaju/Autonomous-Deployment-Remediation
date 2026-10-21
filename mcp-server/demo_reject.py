"""Demonstrate MCP service allowlist rejection and acceptance."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


SERVER = Path(__file__).with_name("server.py")


def result_value(result: Any) -> Any:
    if getattr(result, "isError", False):
        text = "\n".join(
            item.text for item in result.content if hasattr(item, "text")
        )
        raise RuntimeError(text)

    values: list[Any] = []
    for item in result.content:
        if hasattr(item, "text"):
            try:
                values.append(json.loads(item.text))
            except json.JSONDecodeError:
                values.append(item.text)
    return values[0] if len(values) == 1 else values


async def main() -> None:
    parameters = StdioServerParameters(
        command=sys.executable,
        args=[str(SERVER)],
    )

    async with stdio_client(parameters) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            print('Calling get_service_metrics for "some-other-service" ...')
            try:
                result_value(
                    await session.call_tool(
                        "get_service_metrics",
                        {"service": "some-other-service"},
                    )
                )
            except Exception as error:
                print(f"RESULT: REJECTED - {error}")
            else:
                print("RESULT: ERROR - the server unexpectedly allowed the service")

            print('Calling get_service_metrics for "payment-service" ...')
            try:
                metrics = result_value(
                    await session.call_tool(
                        "get_service_metrics",
                        {"service": "payment-service"},
                    )
                )
            except Exception as error:
                print(f"RESULT: ERROR - payment-service metrics unavailable: {error}")
            else:
                print(
                    "RESULT: ALLOWED - "
                    f"error_rate={metrics.get('error_rate_percent')}%, "
                    f"p95_latency_seconds={metrics.get('p95_latency_seconds')}"
                )


if __name__ == "__main__":
    asyncio.run(main())