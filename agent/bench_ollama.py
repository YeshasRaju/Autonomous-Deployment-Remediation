"""Measure Ollama latency, thinking, context, and placement for this agent."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import requests
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from agent import CORE_EVIDENCE, MODEL, SERVER, SYSTEM_PROMPT


OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
REQUEST_TIMEOUT = 180
PROMPT = "Investigate payment-service using the supplied evidence. Do not take action in this benchmark."


def run_command(*args: str) -> str:
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    return result.stdout.strip() or result.stderr.strip()


def call_ollama(
    model: str,
    messages: list[dict[str, Any]],
    *,
    think: bool,
    num_ctx: int = 4096,
    tools: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], float]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "think": think,
        "stream": False,
        "keep_alive": "30m",
        "options": {"temperature": 0.15, "num_ctx": num_ctx},
    }
    if tools is not None:
        payload["tools"] = tools
    started = time.perf_counter()
    response = requests.post(OLLAMA_URL, json=payload, timeout=REQUEST_TIMEOUT)
    elapsed = time.perf_counter() - started
    response.raise_for_status()
    return response.json(), elapsed


def stats(response: dict[str, Any], elapsed: float) -> dict[str, Any]:
    message = response.get("message", {})
    eval_count = response.get("eval_count", 0) or 0
    eval_duration = response.get("eval_duration", 0) or 0
    return {
        "seconds": round(elapsed, 3),
        "eval_count": eval_count,
        "eval_tokens_per_second": round(eval_count / (eval_duration / 1e9), 3)
        if eval_duration else None,
        "prompt_eval_count": response.get("prompt_eval_count"),
        "content_preview": (message.get("content") or "")[:120].replace("\n", " "),
    }


def print_row(label: str, result: dict[str, Any]) -> None:
    print(json.dumps({"test": label, **result}, sort_keys=True))


async def build_real_prompt() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    parameters = StdioServerParameters(
        command=sys.executable,
        args=[str(SERVER)],
    )
    async with stdio_client(parameters) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = await session.list_tools()
            tool_map = {tool.name: tool for tool in listed.tools}

            async def call(name: str, arguments: dict[str, Any]) -> Any:
                result = await session.call_tool(name, arguments)
                if getattr(result, "isError", False):
                    text = "\n".join(
                        item.text for item in result.content if hasattr(item, "text")
                    )
                    raise RuntimeError(text)
                values = []
                for item in result.content:
                    if hasattr(item, "text"):
                        try:
                            values.append(json.loads(item.text))
                        except json.JSONDecodeError:
                            values.append(item.text)
                return values[0] if len(values) == 1 else values

            evidence = {
                "metrics": await call("get_service_metrics", CORE_EVIDENCE["metrics"]),
                "deployments": await call("get_recent_deployments", CORE_EVIDENCE["deployments"]),
                "logs": (await call("get_recent_logs", CORE_EVIDENCE["logs"]))[-50:],
            }
            tools = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description or "",
                        "parameters": tool.inputSchema,
                    },
                }
                for tool in listed.tools
            ]
            messages = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps(
                        {"trigger": "investigate payment-service", "prefetched_evidence": evidence}
                    ),
                },
            ]
            return messages, tools


def main() -> None:
    print(f"ollama_version={run_command('ollama', '--version')}")
    print(f"model={MODEL}")
    messages, tools = asyncio.run(build_real_prompt())
    simple_messages = [{"role": "user", "content": PROMPT}]

    print("=== COLD_WARM ===")
    run_command("ollama", "stop", MODEL)
    response, elapsed = call_ollama(MODEL, simple_messages, think=False)
    print_row("cold_think_false", stats(response, elapsed))
    response, elapsed = call_ollama(MODEL, simple_messages, think=False)
    print_row("warm_think_false", stats(response, elapsed))

    print("=== THINKING ===")
    for think in (True, False):
        response, elapsed = call_ollama(MODEL, simple_messages, think=think)
        print_row(f"qwen3_8b_think_{str(think).lower()}", stats(response, elapsed))

    print("=== GPU_CPU ===")
    print(run_command("ollama", "ps"))

    print("=== CONTEXT ===")
    for num_ctx in (4096, 8192):
        response, elapsed = call_ollama(
            MODEL, messages, think=False, num_ctx=num_ctx, tools=tools
        )
        print_row(f"qwen3_8b_num_ctx_{num_ctx}", stats(response, elapsed))

    print("=== QWEN3_4B ===")
    print("qwen3:4b must be installed before this section is run")
    for think in (True, False):
        response, elapsed = call_ollama("qwen3:4b", simple_messages, think=think)
        print_row(f"qwen3_4b_think_{str(think).lower()}", stats(response, elapsed))


if __name__ == "__main__":
    main()