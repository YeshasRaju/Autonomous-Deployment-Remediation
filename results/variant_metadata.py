"""Record the exact V2 variant prompts and schemas used by the benchmark."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results"


def main() -> None:
    rows = {}
    code = "import inspect, json; from agent.agent import SYSTEM_PROMPT, DECISION_SCHEMA, render_facts; print(json.dumps({'prompt': SYSTEM_PROMPT, 'schema': DECISION_SCHEMA, 'renderer': inspect.getsource(render_facts)}, sort_keys=True))"
    for variant in ("M0", "M1", "M2", "M3"):
        env = os.environ.copy()
        env["AGENT_VARIANT"] = variant
        data = json.loads(subprocess.check_output([sys.executable, "-c", code], cwd=ROOT, env=env, text=True))
        prompt = data["prompt"]
        schema = json.dumps(data["schema"], sort_keys=True, separators=(",", ":"))
        renderer = data["renderer"]
        rows[variant] = {
            "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
            "schema_sha256": hashlib.sha256(schema.encode()).hexdigest(),
            "renderer_sha256": hashlib.sha256(renderer.encode()).hexdigest()
            if variant in {"M2", "M3"} else None,
            "prompt": prompt,
            "schema": data["schema"],
        }
    (OUT / "v2-variant-metadata.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    lines = ["# V2 Variant Prompts", ""]
    for variant, row in rows.items():
        lines.extend([f"## {variant}", "", f"Prompt SHA-256: `{row['prompt_sha256']}`",
                      f"Schema SHA-256: `{row['schema_sha256']}`", "", "```text",
                      row["prompt"], "```", "", "Schema:", "```json",
                      json.dumps(row["schema"], indent=2), "```", ""])
    (OUT / "v2-variant-prompts.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
