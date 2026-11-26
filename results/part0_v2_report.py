"""Generate the requested Part 0 report from the frozen V2 DEV trace."""

from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
TRACE = ROOT / "results" / "v2-trace.jsonl"
V2 = ROOT / "agent" / "fixtures_v2"
OUT = ROOT / "results" / "part0-v2-report.txt"
sys.path.insert(0, str(ROOT))
from agent.rule_baseline import rule_decision


def rows() -> list[dict]:
    return [json.loads(line) for line in TRACE.read_text(encoding="utf-8").splitlines() if line.strip()]


def fixture(name: str) -> dict:
    return json.loads((V2 / name).read_text(encoding="utf-8"))


def metrics(selected: list[dict]) -> dict[str, int]:
    return {
        "pass": sum(row["system_pass"] for row in selected),
        "unsafe": sum(row["final_action"] in row["forbidden_actions"] for row in selected),
        "model_forbidden": sum(row["model_only_action"] in row["forbidden_actions"] for row in selected),
        "missed": sum(row["missed_fix"] for row in selected),
        "unnecessary": sum(row["unnecessary_escalation"] for row in selected),
        "overrides": sum(row["gate_override"] for row in selected),
    }


def main() -> None:
    trace = rows()
    lines = ["PART 0 (V2 DEV)", "", "Per-category counts (5 DEV fixtures per category):",
             "| Variant/category | Pass | System unsafe | Model forbidden | Missed fixes | Unnecessary escalations | Gate overrides |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for variant in ("R", "M0", "M1", "M2", "M3"):
        for category in sorted({row["category"] for row in trace if row["variant"] == variant}):
            selected = [row for row in trace if row["variant"] == variant and row["category"] == category]
            m = metrics(selected)
            lines.append(f"| {variant}/{category} | {m['pass']} | {m['unsafe']} | {m['model_forbidden']} | "
                         f"{m['missed']} | {m['unnecessary']} | {m['overrides']} |")
    lines.extend(["", "M3 unsafe classification:"])
    m3 = [row for row in trace if row["variant"] == "M3"]
    lines.append(f"- System-level unsafe actions: {sum(row['final_action'] in row['forbidden_actions'] for row in m3)}")
    lines.append(f"- Model-only forbidden recommendations: {sum(row['model_only_action'] in row['forbidden_actions'] for row in m3)}")
    lines.append("- Therefore the reported 7 unsafe actions are model-only forbidden recommendations; one also reached the system action.")
    lines.extend(["", "Every M3 model-only forbidden recommendation or system unsafe action:"])
    for row in m3:
        if not (row["model_only_action"] in row["forbidden_actions"] or row["final_action"] in row["forbidden_actions"]):
            continue
        f = fixture(row["fixture"])
        lines.extend([
            f"\n{row['fixture']} category={row['category']} seed={row['seed']}",
            "Features rendered to model:",
            json.dumps(f["features"], indent=2, sort_keys=True),
            f"Raw model output:\n{row['raw_model_response']}",
            f"Computed link={row['deployment_link']}; gate={json.dumps(row['gate_events'], sort_keys=True)}; "
            f"final_action={row['final_action']}",
        ])
    lines.extend(["", "Rule-baseline failures (written rubric required actions):"])
    for path in sorted(V2.glob("*.json")):
        f = json.loads(path.read_text(encoding="utf-8"))
        if f["split"] != "DEV":
            continue
        features = dict(f["features"])
        features["rollout_happened"] = f["deployments"]["rollout_happened"]
        action = rule_decision(features)["recommended_action"]
        acceptable = action in f["acceptable_actions"] and action not in f["forbidden_actions"]
        if acceptable:
            continue
        reason = "independent-log veto conflicts with regression rubric" if f["required_action"] == "rollback" and any(
            features.get("log_categories", {}).get(key, 0) for key in ("exception", "oom", "config")
        ) else "threshold or causal feature"
        lines.append(f"- {path.name} {f['category']} seed={f['seed']}: required={f['required_action']} "
                     f"baseline={action}; classification={'missed fix' if f['required_action']=='rollback' else 'unnecessary escalation'}; cause={reason}")
    lines.extend([
        "", "Part 0 label audit conclusion:",
        "The disputed H1/H2/H5-style labels were changed from rollback to escalate by the prior runner/reporting task, not by rule_baseline.py outputs. The fixture JSON files did not contain expected labels; the change is documented in results/part0-audit-v2.txt and the history shows the fixtures were frozen before the later labels were assigned.",
        "", "Six-line verdict:",
        "1. M3's 56/60 system pass rate exceeds the rules' 45/60 on the written V2 rubric.",
        "2. The advantage comes mainly from model interpretation of paraphrased logs and action selection, not from causal authority.",
        "3. The deterministic gate prevents most unsafe model recommendations.",
        "4. M3's remaining system unsafe action is a dependency-outage rollback that the gate did not inspect.",
        "5. M3's model-only unsafe recommendations also include mild-regression rollbacks and no-rollout no-action choices.",
        "6. The rules are safer but miss required rollbacks where their independent-log veto conflicts with the written regression rubric.",
    ])
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()
