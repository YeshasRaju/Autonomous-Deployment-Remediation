"""Local Ollama MCP incident investigation agent."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


MODEL = os.getenv("OLLAMA_MODEL", "qwen3:8b")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
OLLAMA_TIMEOUT_SECONDS = int(os.getenv("OLLAMA_TIMEOUT_SECONDS", "120"))
SERVER = Path(__file__).resolve().parents[1] / "mcp-server" / "server.py"
MAX_TURNS = 6
REMEDIATION_TOOLS = {
    "rollback_deployment",
    "restart_workload",
    "scale_workload",
    "pause_rollout",
}
CORE_EVIDENCE = {
    "metrics": {"service": "payment-service", "window_minutes": 5},
    "deployments": {"service": "payment-service", "window_minutes": 10},
    "logs": {"service": "payment-service", "minutes": 5},
}

DECISION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "outcome", "confidence", "cause_hypothesis", "evidence",
        "action_taken", "verification_result", "reasoning",
    ],
    "properties": {
        "outcome": {
            "type": "string",
            "enum": ["AUTONOMOUS_ACTION_TAKEN", "ESCALATED_TO_HUMAN"],
        },
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "cause_hypothesis": {"type": "string"},
        "evidence": {"type": "array", "items": {"type": "string"}},
        "action_taken": {"type": ["string", "null"]},
        "verification_result": {"type": ["string", "null"]},
        "reasoning": {"type": "string"},
    },
}

SYSTEM_PROMPT = """You are a risk-aware Kubernetes deployment remediation agent.

The service under investigation is payment-service. You have authority over payment-service only; this is also enforced by the MCP server. You may use only the ten MCP tools supplied to you. Never request raw kubectl, raw Prometheus, raw Loki, or any other tool.

Metrics, recent-deployment, and unfiltered recent log evidence have already been gathered in code and are provided in the initial user message. You do not need to fetch those three sources again, though you may call additional tools such as get_pod_status, get_similar_incidents, or re-check metrics with a different window if needed.

Only take autonomous action when the evidence reasonably points to a recent deployment as the cause and the action is reversible. All actions in this project are deliberately reversible, but you must still explain why the selected action is appropriate. If evidence is weak, ambiguous, or does not clearly point to a recent deployment, escalate rather than act.

After taking an action, always call generate_verification_traffic for payment-service with a bounded request_count first, then call get_service_metrics with a fresh, narrow 1-minute window to verify recovery before declaring success. If verification is unsuccessful or ambiguous, you may make at most one further remediation attempt; before its verification, generate verification traffic again and query fresh 1-minute metrics again. Cap total remediation attempts at 2; after that, escalate. Never claim verification based only on ambient traffic.

Return the final decision as JSON matching the supplied schema exactly. Do not claim recovery without a post-action 1-minute metrics check. If you cannot establish recovery, use ESCALATED_TO_HUMAN. If you cannot safely decide within the exchange limit, escalate.
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def make_logger(path: Path | None) -> logging.Logger:
    logger = logging.getLogger("deployment-agent")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    handler: logging.Handler = logging.FileHandler(path, encoding="utf-8") if path else logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    return logger


def result_value(result: Any) -> Any:
    if getattr(result, "isError", False):
        text = "\n".join(item.text for item in result.content if hasattr(item, "text"))
        raise RuntimeError("MCP tool error: " + text)
    values: list[Any] = []
    for item in result.content:
        if hasattr(item, "text"):
            try:
                values.append(json.loads(item.text))
            except json.JSONDecodeError:
                values.append(item.text)
    return values[0] if len(values) == 1 else values


def validate_decision(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("final response is not an object")
    required = set(DECISION_SCHEMA["required"])
    if set(value) != required:
        raise ValueError("final response fields do not exactly match the decision schema")
    if value["outcome"] not in {"AUTONOMOUS_ACTION_TAKEN", "ESCALATED_TO_HUMAN"}:
        raise ValueError("invalid outcome")
    if not isinstance(value["confidence"], (int, float)) or not 0 <= value["confidence"] <= 1:
        raise ValueError("confidence must be between 0 and 1")
    if not isinstance(value["cause_hypothesis"], str) or not isinstance(value["reasoning"], str):
        raise ValueError("cause_hypothesis and reasoning must be strings")
    if not isinstance(value["evidence"], list) or not all(isinstance(item, str) for item in value["evidence"]):
        raise ValueError("evidence must be an array of strings")
    for field in ("action_taken", "verification_result"):
        if value[field] is not None and not isinstance(value[field], str):
            raise ValueError(f"{field} must be a string or null")
    return value


def ollama_chat(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    structured_output: bool,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": MODEL,
        "messages": messages,
        "tools": tools,
        # Low temperature reduces unsafe or inconsistent tool decisions on a small local model.
        "options": {"temperature": 0.15},
        "stream": False,
    }
    if structured_output:
        payload["format"] = DECISION_SCHEMA
    response = requests.post(
        OLLAMA_URL,
        json=payload,
        timeout=OLLAMA_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.json()


async def run_agent(trigger: str, log_path: Path | None) -> dict[str, Any]:
    logger = make_logger(log_path)
    started = time.perf_counter()
    params = StdioServerParameters(command=sys.executable, args=[str(SERVER)], env=os.environ.copy())
    trace: list[dict[str, Any]] = []
    simulate_verification_failure = os.getenv("AGENT_SIMULATE_VERIFICATION_FAILURE_ONCE") == "1"
    verification_failure_used = False
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = await session.list_tools()
            tool_map = {tool.name: tool for tool in listed.tools}
            allowed_names = set(tool_map)
            expected_names = {
                "get_service_metrics", "get_recent_logs", "get_recent_deployments",
                "get_pod_status", "get_similar_incidents", "rollback_deployment",
                "restart_workload", "scale_workload", "pause_rollout",
                "generate_verification_traffic",
            }
            if allowed_names != expected_names:
                raise RuntimeError(f"unexpected MCP tool set: {sorted(allowed_names)}")
            ollama_tools = [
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

            async def call_tool(name: str, arguments: dict[str, Any], source: str) -> Any:
                nonlocal verification_failure_used
                if name not in allowed_names:
                    raise RuntimeError(f"tool is outside the MCP allowlist: {name}")
                if (
                    source == "model"
                    and name == "get_service_metrics"
                    and arguments.get("window_minutes") == 1
                    and any(item.get("tool") in REMEDIATION_TOOLS for item in trace)
                    and not any(
                        item.get("tool") == "generate_verification_traffic"
                        and item.get("timestamp", "") > max(
                            action.get("timestamp", "")
                            for action in trace
                            if action.get("tool") in REMEDIATION_TOOLS
                        )
                        for item in trace
                    )
                ):
                    await call_tool(
                        "generate_verification_traffic",
                        {"service": arguments.get("service", "payment-service"), "request_count": 20},
                        "client_guard",
                    )
                record = {"timestamp": utc_now(), "kind": "tool_call", "source": source,
                          "tool": name, "arguments": arguments}
                try:
                    value = result_value(await session.call_tool(name, arguments))
                    if (
                        simulate_verification_failure
                        and not verification_failure_used
                        and source == "model"
                        and name == "get_service_metrics"
                        and arguments.get("window_minutes") == 1
                    ):
                        verification_failure_used = True
                        if isinstance(value, dict):
                            value = {**value, "error_rate": 1.0, "error_rate_percent": 100.0}
                        logger.info(json.dumps({
                            "timestamp": utc_now(),
                            "kind": "test_harness_override",
                            "description": "Only the first post-action one-minute error-rate reading was overridden; all MCP calls remain live.",
                            "overridden_field": "error_rate_percent",
                            "simulated_value": 100.0,
                        }))
                    record["result"] = value
                    trace.append(record)
                    logger.info(json.dumps(record, default=str))
                    return value
                except Exception as error:
                    record["error"] = str(error)
                    trace.append(record)
                    logger.info(json.dumps(record))
                    raise

            evidence = {
                "metrics": await call_tool("get_service_metrics", CORE_EVIDENCE["metrics"], "prefetch"),
                "deployments": await call_tool("get_recent_deployments", CORE_EVIDENCE["deployments"], "prefetch"),
                "logs": (await call_tool("get_recent_logs", CORE_EVIDENCE["logs"], "prefetch"))[-50:],
            }
            recent_rollout = bool(evidence["deployments"].get("rollout_happened"))
            messages: list[dict[str, Any]] = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps({"trigger": trigger, "prefetched_evidence": evidence})},
            ]
            remediation_attempts = 0
            for turn in range(1, MAX_TURNS + 1):
                try:
                    raw = await asyncio.to_thread(ollama_chat, messages, ollama_tools, False)
                except requests.Timeout as error:
                    logger.info(json.dumps({
                        "timestamp": utc_now(), "kind": "llm_timeout", "turn": turn,
                        "timeout_seconds": OLLAMA_TIMEOUT_SECONDS, "error": str(error),
                    }))
                    return {
                        "decision": {
                            "outcome": "ESCALATED_TO_HUMAN", "confidence": 1.0,
                            "cause_hypothesis": "LLM response timed out",
                            "evidence": [], "action_taken": None,
                            "verification_result": None,
                            "reasoning": f"Ollama /api/chat exceeded the {OLLAMA_TIMEOUT_SECONDS}-second timeout.",
                        },
                        "trace": trace,
                        "duration_seconds": time.perf_counter() - started,
                    }
                logger.info(json.dumps({"timestamp": utc_now(), "kind": "raw_model_response", "turn": turn, "response": raw}, default=str))
                message = raw.get("message", {})
                messages.append(message)
                tool_calls = message.get("tool_calls") or []
                if not tool_calls:
                    has_action = any(item.get("tool") in REMEDIATION_TOOLS for item in trace)
                    has_verification = any(
                        item.get("tool") == "get_service_metrics"
                        and item.get("arguments", {}).get("window_minutes") == 1
                        for item in trace
                    )
                    if not has_action or not has_verification:
                        logger.info(json.dumps({
                            "timestamp": utc_now(), "kind": "model_response_without_tool_call",
                            "turn": turn, "content": message.get("content", ""),
                            "action_taken": has_action, "verification_done": has_verification,
                        }, default=str))
                        messages.append({
                            "role": "user",
                            "content": (
                                "You have not completed the required live tool workflow. "
                                "Use the supplied MCP tools now: choose a remediation only if justified, "
                                "then execute it, generate verification traffic, and query one-minute metrics. "
                                "Do not provide a final answer until those tool calls are actually complete."
                            ),
                        })
                        continue
                    messages.append({
                        "role": "user",
                        "content": "Now return only the final decision JSON matching the supplied schema. Do not call tools.",
                    })
                    final_raw = await asyncio.to_thread(ollama_chat, messages, [], True)
                    logger.info(json.dumps({
                        "timestamp": utc_now(), "kind": "raw_model_response",
                        "turn": turn, "phase": "structured_final", "response": final_raw,
                    }, default=str))
                    message = final_raw.get("message", {})
                    try:
                        decision = validate_decision(json.loads(message.get("content", "")))
                    except (ValueError, json.JSONDecodeError, TypeError) as error:
                        logger.info(json.dumps({"timestamp": utc_now(), "kind": "decision_rejected", "error": str(error)}))
                        return {
                            "outcome": "ESCALATED_TO_HUMAN", "confidence": 0.0,
                            "cause_hypothesis": "Unable to validate the model decision",
                            "evidence": [], "action_taken": None, "verification_result": None,
                            "reasoning": f"Schema validation rejected the final model response: {error}",
                        }
                    action_calls = [
                        item for item in trace
                        if item.get("kind") == "tool_call" and item.get("tool") in REMEDIATION_TOOLS
                    ]
                    verified = any(
                        item.get("kind") == "tool_call"
                        and item.get("tool") == "get_service_metrics"
                        and item.get("arguments", {}).get("window_minutes") == 1
                        and item.get("timestamp", "") > action_calls[-1].get("timestamp", "")
                        for item in trace
                    ) if action_calls else False
                    if decision["outcome"] == "AUTONOMOUS_ACTION_TAKEN" and (not action_calls or not verified):
                        logger.info(json.dumps({
                            "timestamp": utc_now(),
                            "kind": "decision_rejected",
                            "error": "autonomous outcome lacked a post-action one-minute metrics verification",
                        }))
                        decision = {
                            **decision,
                            "outcome": "ESCALATED_TO_HUMAN",
                            "action_taken": decision["action_taken"],
                            "verification_result": None,
                            "reasoning": (
                                decision["reasoning"]
                                + " Client safety check escalated because post-action one-minute metrics verification was missing."
                            ),
                        }
                    return {"decision": decision, "trace": trace, "duration_seconds": time.perf_counter() - started}
                for call in tool_calls:
                    function = call.get("function", {})
                    name = function.get("name")
                    arguments = function.get("arguments", {})
                    if isinstance(arguments, str):
                        arguments = json.loads(arguments)
                    if name in REMEDIATION_TOOLS:
                        if not recent_rollout:
                            result = {
                                "success": False,
                                "error": "client safety guard: remediation requires a recent deployment in prefetched evidence",
                            }
                            messages.append({"role": "tool", "tool_name": name, "content": json.dumps(result)})
                            logger.info(json.dumps({
                                "timestamp": utc_now(), "kind": "tool_call_blocked",
                                "tool": name, "result": result,
                            }))
                            continue
                        if remediation_attempts >= 2:
                            result = {"success": False, "error": "client safety cap: maximum two remediation attempts reached"}
                            messages.append({"role": "tool", "tool_name": name, "content": json.dumps(result)})
                            logger.info(json.dumps({"timestamp": utc_now(), "kind": "tool_call_blocked", "tool": name, "result": result}))
                            continue
                        remediation_attempts += 1
                    result = await call_tool(name, arguments, "model")
                    messages.append({"role": "tool", "tool_name": name, "content": json.dumps(result, default=str)})
            return {
                "decision": {
                    "outcome": "ESCALATED_TO_HUMAN", "confidence": 1.0,
                    "cause_hypothesis": "Investigation exceeded the exchange limit",
                    "evidence": [], "action_taken": None, "verification_result": None,
                    "reasoning": f"No final decision was produced within {MAX_TURNS} model exchanges.",
                },
                "trace": trace, "duration_seconds": time.perf_counter() - started,
            }


def main() -> None:
    parser = argparse.ArgumentParser(description="Investigate payment-service with Ollama and MCP")
    parser.add_argument("trigger", nargs="?", default="investigate payment-service")
    parser.add_argument("--log", type=Path, default=Path("agent") / "agent-trace.jsonl")
    args = parser.parse_args()
    result = asyncio.run(run_agent(args.trigger, args.log))
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()