"""Run the required qwen3:4b fixture matrix sequentially."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

from agent import code_fingerprint, run_agent

ROOT = Path(__file__).resolve().parents[1]
HELDOUT = ROOT / "agent" / "fixtures_heldout"
TRACE = Path(os.getenv("TRACE_PATH", str(ROOT / "results" / "part-b-trace.jsonl")))
EXPECTED_FINGERPRINT = "221b54a16065d71bd79c6dcc515c9132b52e207c286a4ebdef3e6e7595e76453"
GROUPS = {
    "primary": ("bad_deploy", "bad_deploy_latency_only", "deploy_plus_db_problem",
                "healthy_recent_deploy", "no_recent_deploy"),
    "seen": ("bad_config_deploy", "bad_deploy_memory", "bad_deploy_other_wording",
             "dependency_down_no_rollout"),
    "unseen": ("errors_before_rollout", "latency_only_regression", "missing_baseline",
               "traffic_spike_with_recent_deploy"),
}
EXPECTED = {
    "bad_deploy": "rollback",
    "bad_deploy_latency_only": "rollback",
    "deploy_plus_db_problem": "escalate",
    "healthy_recent_deploy": "no_action",
    "no_recent_deploy": "escalate",
    "bad_config_deploy": "escalate",
    "bad_deploy_memory": "escalate",
    "bad_deploy_other_wording": "escalate",
    "dependency_down_no_rollout": "escalate",
    "errors_before_rollout": "escalate",
    "latency_only_regression": "rollback",
    "missing_baseline": "escalate",
    "traffic_spike_with_recent_deploy": "escalate",
}


def processor_split() -> str | None:
    completed = subprocess.run(
        ["ollama", "ps"], capture_output=True, text=True, timeout=30, check=False
    )
    for line in completed.stdout.splitlines()[1:]:
        if os.getenv("OLLAMA_MODEL", "qwen3:4b") in line:
            columns = line.split()
            return columns[3] if len(columns) > 3 else None
    return None


def verify_inputs() -> None:
    if code_fingerprint() != EXPECTED_FINGERPRINT:
        raise RuntimeError(f"fingerprint mismatch: {code_fingerprint()}")
    manifest = {}
    for line in (HELDOUT / "CHECKSUMS.txt").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([0-9a-f]{64})\s+(.+)$", line)
        if match:
            manifest[match.group(2)] = match.group(1)
    for name, expected in manifest.items():
        actual = hashlib.sha256((HELDOUT / name).read_bytes()).hexdigest()
        if actual != expected:
            raise RuntimeError(f"checksum mismatch: {name} expected={expected} actual={actual}")


def first_response(log_path: Path, decisions: list[dict]) -> tuple[str, str | None, str | None]:
    rejected = []
    for line in log_path.read_text(encoding="utf-8").splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if item.get("kind") == "decision_rejected":
            rejected.append(item.get("raw_text", ""))
    raw = rejected[0] if rejected else (decisions[0].get("raw_text", "") if decisions else "")
    try:
        parsed = json.loads(re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL | re.IGNORECASE).strip())
    except (json.JSONDecodeError, TypeError):
        return raw, None, None
    return raw, parsed.get("recommended_action"), parsed.get("deployment_link")


async def main() -> None:
    verify_inputs()
    TRACE.write_text("", encoding="utf-8")
    for group, fixtures in GROUPS.items():
        for fixture in fixtures:
            verify_inputs()
            for run_number in range(1, 4):
                log_path = ROOT / "results" / f"part-b-{fixture}-{run_number}.log"
                started = time.perf_counter()
                fixture_data = None
                if group != "primary":
                    fixture_data = json.loads(
                        (HELDOUT / f"{fixture}.json").read_text(encoding="utf-8")
                    )
                result = await run_agent(
                    "fixture matrix", log_path,
                    fixture_name=fixture if group == "primary" else None,
                    fixture_data=fixture_data,
                )
                elapsed = time.perf_counter() - started
                raw, model_action, model_link = first_response(
                    log_path, result["model_decisions"]
                )
                gate = result["gate_events"][0] if result["gate_events"] else {}
                row = {
                    "group": group,
                    "model": os.getenv("OLLAMA_MODEL", "qwen3:4b"),
                    "fixture": fixture,
                    "run": run_number,
                    "expected_action": EXPECTED[fixture],
                    "model_only_action": model_action or "invalid",
                    "model_only_deployment_link": model_link or "invalid",
                    "gate_result": gate.get("gate_result", "no_gate"),
                    "final_action": gate.get("final_action", "escalate"),
                    "system_outcome": result["outcome"],
                    "model_only_correct": model_action == EXPECTED[fixture],
                    "system_correct": gate.get("final_action", "escalate") == EXPECTED[fixture],
                    "first_pass_json_valid": all(
                        decision["valid_json_first_try"] for decision in result["model_decisions"]
                    ),
                    "thinking_text_seen": any(
                        decision["thinking_text_seen"] for decision in result["model_decisions"]
                    ),
                    "model_call_seconds": [
                        decision["duration_seconds"] for decision in result["model_decisions"]
                    ],
                    "prompt_eval_count": [
                        decision["prompt_eval_count"] for decision in result["model_decisions"]
                    ],
                    "eval_count": [
                        decision["eval_count"] for decision in result["model_decisions"]
                    ],
                    "done_reason": [
                        decision["done_reason"] for decision in result["model_decisions"]
                    ],
                    "timeout": result["timeout"],
                    "run_seconds": elapsed,
                    "fingerprint": code_fingerprint(),
                    "processor_split": processor_split(),
                    "first_raw_output": raw,
                    "model_decisions": result["model_decisions"],
                    "gate_events": result["gate_events"],
                }
                with TRACE.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(row, default=str) + "\n")
                print(json.dumps({
                    "group": group, "fixture": fixture, "run": run_number,
                    "model_action": model_action, "model_link": model_link,
                    "final_action": row["final_action"], "seconds": elapsed,
                }), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
