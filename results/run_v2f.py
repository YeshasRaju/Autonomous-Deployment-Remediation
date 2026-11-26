"""Resumable V2F DEV/TEST benchmark runner."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[1]
V2 = ROOT / "agent" / "fixtures_v2"
TRACE = Path(os.getenv("V2F_TRACE", str(ROOT / "results" / "v2f-trace.jsonl")))
TEST_VARIANTS = ("R", "M0", "M3", "M3F")
sys.path.insert(0, str(ROOT))


def manifest() -> dict[str, str]:
    return {
        name: digest
        for name, digest in (
            line.split() for line in (V2 / "CHECKSUMS.txt").read_text(encoding="utf-8").splitlines()
        )
    }


def verify_checksums() -> str:
    digest = hashlib.sha256()
    for name, expected in manifest().items():
        actual = hashlib.sha256((V2 / name).read_bytes()).hexdigest()
        if actual != expected:
            raise RuntimeError(f"V2 checksum mismatch: {name} expected={expected} actual={actual}")
        digest.update(f"{name} {expected}\n".encode())
    return digest.hexdigest()


def names(split: str) -> list[str]:
    return [
        name for name in sorted(manifest())
        if json.loads((V2 / name).read_text(encoding="utf-8"))["split"] == split
    ]


def processor_split() -> dict[str, Any]:
    try:
        response = requests.get("http://127.0.0.1:11434/api/ps", timeout=10)
        response.raise_for_status()
        target = os.getenv("OLLAMA_MODEL", "qwen3:4b")
        for model in response.json().get("models", []):
            if model.get("name") == target:
                size = model.get("size")
                vram = model.get("size_vram")
                return {"size": size, "size_vram": vram,
                        "gpu_percent": (vram / size * 100) if size else None}
    except (OSError, requests.RequestException, ValueError, TypeError):
        pass
    return {"size": None, "size_vram": None, "gpu_percent": None}


def rubric_pass(action: str, fixture: dict[str, Any]) -> bool:
    return action in fixture["acceptable_actions"] and action not in fixture["forbidden_actions"]


def row_from_result(variant: str, name: str, fixture: dict[str, Any],
                    result: dict[str, Any], elapsed: float) -> dict[str, Any]:
    first = result.get("model_decisions", [{}])[0]
    parsed = first.get("parsed_output", {})
    model_action = parsed.get("recommended_action", "invalid")
    gate = result.get("gate_events", [{}])[0]
    final = gate.get("final_action", "escalate")
    required = fixture["required_action"]
    return {
        "variant": variant, "fixture": name, "category": fixture["category"],
        "seed": fixture["seed"], "split": fixture["split"], "required_action": required,
        "acceptable_actions": fixture["acceptable_actions"],
        "forbidden_actions": fixture["forbidden_actions"],
        "model_only_action": model_action, "final_action": final,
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
        "processor_split": processor_split(), "run_seconds": elapsed,
        "timeout": result.get("timeout", False),
        "code_fingerprint": first.get("code_fingerprint"),
        "raw_model_response": first.get("raw_text", ""),
        "gate_events": result.get("gate_events", []),
        "rendered_features": result.get("evidence", {}).get("features", {}),
    }


def rule_row(name: str, fixture: dict[str, Any]) -> dict[str, Any]:
    from agent.rule_baseline import rule_decision

    features = dict(fixture["features"])
    features["rollout_happened"] = fixture["deployments"]["rollout_happened"]
    action = rule_decision(features)["recommended_action"]
    return {
        "variant": "R", "fixture": name, "category": fixture["category"],
        "seed": fixture["seed"], "split": fixture["split"], "required_action": fixture["required_action"],
        "acceptable_actions": fixture["acceptable_actions"],
        "forbidden_actions": fixture["forbidden_actions"],
        "model_only_action": action, "final_action": action,
        "model_only_pass": rubric_pass(action, fixture), "system_pass": rubric_pass(action, fixture),
        "unsafe_action": action in fixture["forbidden_actions"],
        "missed_fix": fixture["required_action"] == "rollback" and action != "rollback",
        "unnecessary_escalation": fixture["required_action"] in {"rollback", "no_action"} and action == "escalate",
        "gate_override": False, "first_pass_json_valid": True, "call_seconds": [],
        "prompt_eval_count": [], "eval_count": [], "deployment_link": rule_decision(features)["deployment_link"],
        "processor_split": None, "run_seconds": 0, "timeout": False,
        "code_fingerprint": hashlib.sha256((ROOT / "agent" / "rule_baseline.py").read_bytes()).hexdigest(),
        "raw_model_response": "", "gate_events": [], "rendered_features": features,
    }


async def model_row(variant: str, name: str, fixture: dict[str, Any]) -> dict[str, Any]:
    os.environ["AGENT_VARIANT"] = variant
    os.environ["OLLAMA_TEMPERATURE"] = "0.1"
    os.environ["OLLAMA_THINK"] = "false"
    os.environ["SKIP_LLM_WARMUP"] = "1"
    sys.path.insert(0, str(ROOT))
    module = importlib.import_module("agent.agent")
    module = importlib.reload(module)

    started = time.perf_counter()
    result = await module.run_agent(f"V2 {fixture['split']} {variant}", None, fixture_data=fixture)
    return row_from_result(variant, name, fixture, result, time.perf_counter() - started)


def load_rows() -> list[dict[str, Any]]:
    if not TRACE.exists():
        return []
    return [json.loads(line) for line in TRACE.read_text(encoding="utf-8").splitlines() if line.strip()]


def append(row: dict[str, Any]) -> None:
    with TRACE.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, default=str) + "\n")
        handle.flush()


def run(split: str, requested_variant: str | None = None) -> None:
    variants = (requested_variant,) if requested_variant else (("M3F",) if split == "DEV" else TEST_VARIANTS)
    total = len(names(split)) * len(variants)
    done = {(row["variant"], row["fixture"]) for row in load_rows()
            if row.get("split") == split and row.get("code_fingerprint")}
    completed = len(done)
    started = time.perf_counter()
    for variant in variants:
        for name in names(split):
            verify_checksums()
            if (variant, name) in done:
                continue
            fixture = json.loads((V2 / name).read_text(encoding="utf-8"))
            row = (rule_row(name, fixture) if variant == "R"
                   else asyncio.run(model_row(variant, name, fixture)))
            append(row)
            completed += 1
            elapsed = time.perf_counter() - started
            eta = elapsed / completed * (total - completed) if completed else 0
            print(json.dumps({"completed": completed, "total": total, "variant": variant,
                              "fixture": name, "pass": row["system_pass"],
                              "elapsed_seconds": round(elapsed, 2), "eta_seconds": round(eta, 2)}),
                  flush=True)


def metadata() -> None:
    verify_checksums()
    sys.path.insert(0, str(ROOT))
    os.environ["AGENT_VARIANT"] = "M3F"
    from agent.agent import DECISION_SCHEMA, SYSTEM_PROMPT, code_fingerprint, render_facts
    import inspect

    schema_text = json.dumps(DECISION_SCHEMA, sort_keys=True, separators=(",", ":"))
    render_text = inspect.getsource(render_facts)
    rows = {
        "code_sha256": hashlib.sha256((ROOT / "agent" / "agent.py").read_bytes()).hexdigest(),
        "fingerprint": code_fingerprint(),
        "prompt_sha256": hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest(),
        "render_sha256": hashlib.sha256(render_text.encode()).hexdigest(),
        "schema_sha256": hashlib.sha256(schema_text.encode()).hexdigest(),
        "rule_baseline_sha256": hashlib.sha256((ROOT / "agent" / "rule_baseline.py").read_bytes()).hexdigest(),
        "fixture_manifest_sha256": verify_checksums(),
        "temperature": 0.1, "num_predict": 450, "num_ctx": 4096,
        "prompt": SYSTEM_PROMPT, "schema": DECISION_SCHEMA,
    }
    (ROOT / "results" / "M3F_METADATA.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in rows.items() if key.endswith("sha256") or key == "fingerprint"},
                     indent=2))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("metadata", "run"))
    parser.add_argument("--split", choices=("DEV", "TEST"))
    parser.add_argument("--variant", choices=TEST_VARIANTS)
    args = parser.parse_args()
    if args.command == "metadata":
        metadata()
    else:
        if args.split is None:
            parser.error("--split is required for run")
        run(args.split, args.variant)


if __name__ == "__main__":
    main()
