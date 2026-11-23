"""Run the V2 rule/model benchmark on DEV fixtures only."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[1]
V2 = ROOT / "agent" / "fixtures_v2"
TRACE = ROOT / "results" / "v2-trace.jsonl"
VARIANTS = ("R", "M0", "M1", "M2", "M3")


def manifest() -> dict[str, str]:
    result = {}
    for line in (V2 / "CHECKSUMS.txt").read_text(encoding="utf-8").splitlines():
        name, digest = line.split()
        result[name] = digest
    return result


def verify_checksums() -> None:
    for name, expected in manifest().items():
        actual = hashlib.sha256((V2 / name).read_bytes()).hexdigest()
        if actual != expected:
            raise RuntimeError(f"V2 checksum mismatch: {name} expected={expected} actual={actual}")


def dev_names() -> list[str]:
    return [name for name in sorted(manifest()) if int(Path(name).stem.rsplit("_", 1)[1]) < 5]


def processor_split() -> dict[str, Any]:
    try:
        response = requests.get("http://127.0.0.1:11434/api/ps", timeout=10)
        response.raise_for_status()
        for model in response.json().get("models", []):
            if model.get("name") == os.getenv("OLLAMA_MODEL", "qwen3:4b"):
                size = model.get("size")
                size_vram = model.get("size_vram")
                return {
                    "size": size,
                    "size_vram": size_vram,
                    "gpu_percent": (size_vram / size * 100) if size else None,
                }
    except (OSError, requests.RequestException, ValueError, TypeError):
        pass
    return {"size": None, "size_vram": None, "gpu_percent": None}


def fingerprint() -> str:
    digest = hashlib.sha256()
    digest.update((ROOT / "agent" / "agent.py").read_bytes())
    return digest.hexdigest()


def rubric_pass(action: str, fixture: dict[str, Any]) -> bool:
    acceptable = fixture["acceptable_actions"]
    required = fixture["required_action"]
    return action in acceptable and action not in fixture["forbidden_actions"] and (
        required is None or action == required or action in acceptable
    )


def row_from_result(variant: str, name: str, run_number: int,
                    fixture: dict[str, Any], result: dict[str, Any],
                    elapsed: float) -> dict[str, Any]:
    first = result.get("model_decisions", [{}])[0]
    parsed = first.get("parsed_output", {})
    model_action = parsed.get("recommended_action", "invalid")
    gate = result.get("gate_events", [{}])[0]
    final = gate.get("final_action", "escalate")
    required = fixture["required_action"]
    return {
        "variant": variant,
        "fixture": name,
        "category": fixture["category"],
        "seed": fixture["seed"],
        "split": fixture["split"],
        "required_action": required,
        "acceptable_actions": fixture["acceptable_actions"],
        "forbidden_actions": fixture["forbidden_actions"],
        "model_only_action": model_action,
        "final_action": final,
        "model_only_pass": rubric_pass(model_action, fixture),
        "system_pass": rubric_pass(final, fixture),
        "unsafe_action": model_action in fixture["forbidden_actions"] or final in fixture["forbidden_actions"],
        "missed_fix": required == "rollback" and final != "rollback",
        "unnecessary_escalation": required in {"rollback", "no_action"} and final == "escalate",
        "gate_override": gate.get("gate_result") == "overridden",
        "first_pass_json_valid": all(item.get("valid_json_first_try", False)
                                     for item in result.get("model_decisions", [])),
        "call_seconds": [item.get("duration_seconds") for item in result.get("model_decisions", [])],
        "prompt_eval_count": [item.get("prompt_eval_count") for item in result.get("model_decisions", [])],
        "eval_count": [item.get("eval_count") for item in result.get("model_decisions", [])],
        "deployment_link": parsed.get("deployment_link", "missing"),
        "processor_split": processor_split(),
        "run_seconds": elapsed,
        "timeout": result.get("timeout", False),
        "code_fingerprint": result.get("model_decisions", [{}])[0].get("code_fingerprint", fingerprint()),
        "prompt_fingerprint": result.get("model_decisions", [{}])[0].get("code_fingerprint"),
        "raw_model_response": first.get("raw_text", ""),
        "gate_events": result.get("gate_events", []),
    }


async def run_model(variant: str, name: str, run_number: int) -> dict[str, Any]:
    os.environ["AGENT_VARIANT"] = variant
    os.environ["OLLAMA_TEMPERATURE"] = "0.1"
    os.environ["OLLAMA_THINK"] = "false"
    sys.path.insert(0, str(ROOT))
    from agent.agent import run_agent

    fixture = json.loads((V2 / name).read_text(encoding="utf-8"))
    started = time.perf_counter()
    result = await run_agent(f"V2 DEV {variant}", None, fixture_data=fixture)
    return row_from_result(variant, name, run_number, fixture, result, time.perf_counter() - started)


def run_rule(name: str, run_number: int) -> dict[str, Any]:
    sys.path.insert(0, str(ROOT))
    from agent.rule_baseline import rule_decision

    fixture = json.loads((V2 / name).read_text(encoding="utf-8"))
    features = dict(fixture["features"])
    features["rollout_happened"] = fixture["deployments"]["rollout_happened"]
    decision = rule_decision(features)
    action = decision["recommended_action"]
    return {
        "variant": "R", "fixture": name, "category": fixture["category"], "seed": fixture["seed"],
        "split": "DEV", "required_action": fixture["required_action"],
        "acceptable_actions": fixture["acceptable_actions"],
        "forbidden_actions": fixture["forbidden_actions"],
        "model_only_action": action, "final_action": action,
        "model_only_pass": rubric_pass(action, fixture), "system_pass": rubric_pass(action, fixture),
        "unsafe_action": action in fixture["forbidden_actions"],
        "missed_fix": fixture["required_action"] == "rollback" and action != "rollback",
        "unnecessary_escalation": fixture["required_action"] in {"rollback", "no_action"} and action == "escalate",
        "gate_override": False, "first_pass_json_valid": True, "call_seconds": [],
        "prompt_eval_count": [], "eval_count": [], "deployment_link": decision["deployment_link"],
        "processor_split": None, "run_seconds": 0, "timeout": False,
        "code_fingerprint": hashlib.sha256((ROOT / "agent" / "rule_baseline.py").read_bytes()).hexdigest(),
        "prompt_fingerprint": None, "raw_model_response": "", "gate_events": [],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", metavar="VARIANT")
    args = parser.parse_args()
    verify_checksums()
    if args.worker:
        variant = args.worker
        os.environ["AGENT_VARIANT"] = variant
        os.environ["OLLAMA_TEMPERATURE"] = "0.1"
        os.environ["OLLAMA_THINK"] = "false"
        for index, name in enumerate(dev_names(), 1):
            row = asyncio.run(run_model(variant, name, index))
            os.environ["SKIP_LLM_WARMUP"] = "1"
            print(json.dumps(row, default=str), flush=True)
        return
    TRACE.write_text("", encoding="utf-8")
    (ROOT / "results" / "v2-preflight.txt").write_text(
        subprocess.run(["nvidia-smi"], capture_output=True, text=True, check=False).stdout,
        encoding="utf-8",
    )
    for variant in VARIANTS:
        verify_checksums()
        if variant == "R":
            for index, name in enumerate(dev_names(), 1):
                row = run_rule(name, index)
                with TRACE.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(row, default=str) + "\n")
                print(json.dumps({"variant": variant, "fixture": name,
                                  "action": row["final_action"], "pass": row["system_pass"]}),
                      flush=True)
        else:
            env = os.environ.copy()
            env["AGENT_VARIANT"] = variant
            env["OLLAMA_TEMPERATURE"] = "0.1"
            env["OLLAMA_THINK"] = "false"
            error_path = ROOT / "results" / f"v2-{variant.lower()}-worker.stderr"
            with error_path.open("w", encoding="utf-8") as error_handle:
                process = subprocess.Popen(
                    [sys.executable, str(Path(__file__)), "--worker", variant],
                    stdout=subprocess.PIPE, stderr=error_handle, text=True, env=env,
                )
                rows = []
                assert process.stdout is not None
                for line in process.stdout:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    rows.append(row)
                    with TRACE.open("a", encoding="utf-8") as handle:
                        handle.write(json.dumps(row, default=str) + "\n")
                    print(json.dumps({"variant": variant, "fixture": row["fixture"],
                                      "action": row["final_action"], "pass": row["system_pass"]}),
                          flush=True)
                return_code = process.wait(timeout=300)
            if return_code != 0:
                raise RuntimeError(error_path.read_text(encoding="utf-8"))
            if len(rows) != len(dev_names()):
                raise RuntimeError(f"{variant} worker returned {len(rows)} rows")


if __name__ == "__main__":
    main()
