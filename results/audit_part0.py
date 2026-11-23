"""Generate the read-only Part 0 audit from frozen fixtures and prior traces."""

from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
HELD = ROOT / "agent" / "fixtures_heldout"
PRIMARY = ROOT / "agent" / "fixtures"
TRACE = ROOT / "results" / "part-b-trace.jsonl"
OUT = ROOT / "results" / "part0-audit-v2.txt"
sys.path.insert(0, str(ROOT))
from agent.rule_baseline import rule_decision

LABELS = {
    "bad_deploy": "rollback", "bad_deploy_latency_only": "rollback",
    "deploy_plus_db_problem": "escalate", "healthy_recent_deploy": "no_action",
    "no_recent_deploy": "escalate", "bad_config_deploy": "escalate",
    "bad_deploy_memory": "escalate", "bad_deploy_other_wording": "escalate",
    "dependency_down_no_rollout": "escalate", "errors_before_rollout": "escalate",
    "latency_only_regression": "rollback", "missing_baseline": "escalate",
    "traffic_spike_with_recent_deploy": "escalate",
}
INTENDED = dict(LABELS)
for name in ("bad_config_deploy", "bad_deploy_memory", "bad_deploy_other_wording"):
    INTENDED[name] = "rollback"
CORRECTED_GROUPS = {
    "seen_H1_H4": {"bad_deploy_memory", "bad_deploy_other_wording",
                   "dependency_down_no_rollout", "traffic_spike_with_recent_deploy"},
    "unseen_H5_H8": {"bad_config_deploy", "errors_before_rollout",
                     "latency_only_regression", "missing_baseline"},
}


def rows() -> list[dict]:
    return [json.loads(line) for line in TRACE.read_text(encoding="utf-8").splitlines() if line.strip()]


def accuracy(items: list[dict], labels: dict[str, str], field: str) -> tuple[int, int]:
    hits = sum(item[field] == labels[item["fixture"]] for item in items)
    return hits, len(items)


def main() -> None:
    trace = rows()
    lines: list[str] = [
        "PART 0 AUDIT (read-only)",
        "",
        "Fixture history and labels:",
    ]
    for path in sorted(HELD.glob("*.json")):
        fixture = json.loads(path.read_text(encoding="utf-8"))
        name = path.stem
        lines.append(
            f"- {name}: file has no expected field; runner label={LABELS[name]}, "
            f"intended rubric label={INTENDED[name]}; features={json.dumps(fixture.get('features', {}), sort_keys=True)}"
        )
    lines.extend([
        "",
        "History finding: Git shows bad_deploy_memory, bad_deploy_other_wording, "
        "dependency_down_no_rollout, and traffic_spike_with_recent_deploy frozen at "
        "93f27e9d (2026-10-26); bad_config_deploy, errors_before_rollout, "
        "latency_only_regression, and missing_baseline were added at 0a20d237 "
        "(2026-11-20). The expected labels are not in the JSON files and were set "
        "by results/run_part_b.py; the three disputed labels are therefore runner "
        "labels, not fixture-file labels. No rule-baseline output is written into "
        "the fixture files.",
        "",
        "Rule baseline exact reason chain (agent/rule_baseline.py):",
        "1. rollout + baseline < 5 + onset in [0,10] => strong; otherwise weak/none.",
        "2. dependency_unreachable, oom, exception, config, baseline >= 5, or request "
        "rate >= 1.5x are other-cause signals.",
        "3. healthy means error < 10% and p95 < 2s => no_action.",
        "4. Otherwise rollback requires strong, no other cause, and confidence >= 0.7; "
        "else escalate.",
        "Quoted lines: 40-55 define independent_logs, pre-rollout, traffic_spike, "
        "and other_cause; 57-73 define healthy and rollback/escalate.",
        "System-prompt mismatch: timeout-only logs are explicitly ignored, while "
        "exception/OOM/config are independent causes; restarts are not independently "
        "checked by the frozen baseline despite the prompt mentioning pod crashes.",
        "",
        "Accuracy recomputation from results/part-b-trace.jsonl:",
    ])
    for label_name, labels in (("file/runner labels", LABELS), ("H1/H2/H5 rollback labels", INTENDED)):
        for field in ("model_only_action", "final_action"):
            hits, total = accuracy(trace, labels, field)
            lines.append(f"- {label_name}, {field}: {hits}/{total} ({hits / total:.4f})")
        for group, names in CORRECTED_GROUPS.items():
            selected = [item for item in trace if item["fixture"] in names]
            for field in ("model_only_action", "final_action"):
                hits, total = accuracy(selected, labels, field)
                lines.append(f"  {group}, {field}: {hits}/{total} ({hits / total:.4f})")
        baseline_rows = []
        for name in LABELS:
            source = PRIMARY if (PRIMARY / f"{name}.json").exists() else HELD
            fixture = json.loads((source / f"{name}.json").read_text())
            features = dict(fixture["features"])
            features["rollout_happened"] = fixture["deployments"]["rollout_happened"]
            baseline_rows.append({"fixture": name,
                                  "action": rule_decision(features)["recommended_action"]})
        hits = sum(item["action"] == labels[item["fixture"]] for item in baseline_rows)
        lines.append(f"- {label_name}, rule baseline: {hits}/{len(baseline_rows)} ({hits / len(baseline_rows):.4f})")
        for group, names in CORRECTED_GROUPS.items():
            selected = [item for item in baseline_rows if item["fixture"] in names]
            group_hits = sum(item["action"] == labels[item["fixture"]] for item in selected)
            lines.append(f"  {group}, rule baseline: {group_hits}/{len(selected)} ({group_hits / len(selected):.4f})")
    lines.extend([
        "",
        "Requested raw examples (first recorded run):",
    ])
    for name in ("no_recent_deploy", "missing_baseline", "traffic_spike_with_recent_deploy"):
        item = next(row for row in trace if row["fixture"] == name)
        source = PRIMARY if (PRIMARY / f"{name}.json").exists() else HELD
        lines.append(f"\n--- {name} ---")
        lines.append("Rendered feature prompt block (fixture values):")
        lines.append(json.dumps(json.loads((source / f"{name}.json").read_text())["features"], indent=2, sort_keys=True))
        lines.append("Raw model response:")
        lines.append(item["first_raw_output"])
    lines.extend([
        "",
        "Five-line diagnosis of strong deployment_link:",
        "1. The schema required the model to emit deployment_link and offered strong as a salient enum.",
        "2. The prompt described rollout correlation but did not make the deterministic gate authoritative.",
        "3. Null baseline/onset values were presented beside a rollout and unhealthy metrics.",
        "4. The model often treated temporal rollout proximity as sufficient causal evidence.",
        "5. The deterministic gate correctly rejected strong claims when rollout/baseline/onset conditions failed.",
        "",
        "Five-line verdict:",
        "1. The rules beat the model on the frozen evidence because the gate corrected model overreach.",
        "2. The original 13/13 rule result is label-sensitive for H1/H2/H5.",
        "3. Under the written rollback intent, those three are not rule-baseline successes without changing the frozen rule.",
        "4. The model adds explanations but does not reliably supply causal classification.",
        "5. The headline conclusion survives as a safety result: deterministic rules, not the LLM, control action eligibility.",
    ])
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
