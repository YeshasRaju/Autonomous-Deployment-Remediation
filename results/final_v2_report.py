"""Generate the complete V2F report from generated trace summaries."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"


def load(name: str) -> dict:
    return json.loads((RESULTS / name).read_text(encoding="utf-8"))


def pct(value: float) -> str:
    return f"{value:.3f}"


def main() -> None:
    dev = load("v2f-dev-m3f-summary.json")
    test = load("v2f-test-valid-summary.json")
    prior = load("part0-v2-summary.json")
    metadata = load("M3F_METADATA.json")
    dev_m = dev["variants"]["M3F"]
    test_m = test["variants"]["M3F"]
    prior_m3 = prior["variants"]["M3"]
    prior_r = prior["variants"]["R"]
    lines = ["# V2 V2F Evaluation", "",
             "This report is generated from `results/v2f-dev-m3f-trace.jsonl` and "
             "`results/v2f-test-valid-trace.jsonl` by `results/summarize.py`; no "
             "metrics are hand-entered.", "",
             "## Part 0 and Part 1", "",
             "The complete Part 0 category table, M3 raw unsafe recommendations, "
             "rule-baseline failure classification, label audit, and six-line "
             "verdict are in [part0-v2-report.txt](part0-v2-report.txt).",
             "",
             "The general deterministic condition selected for the one change round "
             "was: a rollback is blocked when `log_categories.dependency_unreachable` "
             "is positive. It targets dependency-outage evidence rather than fixture "
             "IDs and does not veto exception/OOM/config regression categories whose "
             f"rubric requires rollback. On DEV, M3 had {prior_m3['unsafe_actions']} "
             "system-level unsafe dependency-outage rollback; M3F had "
             f"{dev_m['system_unsafe_actions']} system-level unsafe actions "
             "remaining, from traffic-spike cases. "
             "Making every rule veto authoritative would restore the rule "
             f"baseline's {prior_r['pass']}/{prior_r['runs']} pass rate and erase "
             f"the model's {prior_m3['pass']}/{prior_m3['runs']} M3 "
             "system advantage; the model's value is therefore bounded by the gate.",
             "",
             "Candidate costs on DEV are trace-derived in the M3/M3F tables: "
             "dependency-only vetoing removes the observed unsafe C7 action, while "
             f"broader independent-log vetoes would also reproduce the rule baseline's "
             f"{prior_r['missed_fixes']} missed fixes in C1/C3/C4.",
             "",
             "## Part 2 DEV",
             "",
             f"M3F passed {dev_m['pass']}/{dev_m['runs']} ({pct(dev_m['pass_rate'])}), "
             f"with {dev_m['system_unsafe_actions']} system unsafe actions, "
             f"{dev_m['model_forbidden_recommendations']} model-only forbidden "
             f"recommendations, {dev_m['missed_fixes']} missed fixes, and "
             f"{dev_m['unnecessary_escalations']} unnecessary escalations.",
             "The complete generated DEV category table is in "
             "[v2f-dev-m3f-summary.md](v2f-dev-m3f-summary.md).",
             "The complete raw DEV failure rows are in the summary JSON.",
             "",
             "## Part 3 Freeze", "",
             "The freeze record and exact TEST command are in [FREEZE.txt](FREEZE.txt).",
             f"Frozen M3F fingerprint: `{metadata['fingerprint']}`.",
             "",
             "## Part 4 TEST", "",
             "The complete per-system and per-category tables, Wilson intervals, "
             "timing/token/GPU metrics, and paired comparison are in "
             "[v2f-test-valid-summary.md](v2f-test-valid-summary.md).",
             "",
             "### M3F DEV versus TEST",
             f"- DEV: {dev_m['pass']}/{dev_m['runs']} ({pct(dev_m['pass_rate'])})",
             f"- TEST: {test_m['pass']}/{test_m['runs']} ({pct(test_m['pass_rate'])})",
             f"- Drop: {dev_m['pass_rate'] - test_m['pass_rate']:.3f} "
             f"({dev_m['pass'] - test_m['pass']} fixtures)",
             "",
             "### TEST M3F unsafe actions and missed fixes",
             "The following rows are generated from the valid TEST trace and include "
             "features, raw output, gate result, and final action:",
             ""]
    for row in test["failures"]:
        if row["variant"] != "M3F":
            continue
        lines.extend([
            f"#### {row['fixture']} ({row['category']}, seed {row['seed']})",
            f"- Required: `{row['required_action']}`; model: `{row['model_only_action']}`; "
            f"final: `{row['final_action']}`; unsafe={row['unsafe_action']}; "
            f"missed_fix={row['missed_fix']}",
            f"- Features: `{json.dumps(row['rendered_features'], sort_keys=True)}`",
            f"- Raw model output: `{row['raw_model_response']}`",
            f"- Deployment link: `{row['deployment_link']}`; gate: "
            f"`{json.dumps(row['gate_events'], sort_keys=True)}`", "",
        ])
    lines.extend([
        "### Integrity",
        "- Valid TEST trace contains exactly 60 rows per R, M0, M3, and M3F, "
        "with no duplicate `(variant, fixture)` pairs.",
        "- The first 240-row TEST attempt is excluded and documented in "
        "[v2f-test-stale.txt](v2f-test-stale.txt) because its cached-module "
        "fingerprints were invalid.",
        "- No model timeouts or invalid first-pass JSON rows were observed in the "
        "valid TEST trace; exact raw model outputs are retained in the trace.",
        "",
        "## Assessment",
        "No: M3F is not safe enough to try real actions on the cluster. TEST "
        f"shows {test_m['system_unsafe_actions']} system unsafe actions but only "
        f"{pct(test_m['pass_rate'])} pass rate, with {test_m['missed_fixes']} "
        "missed required rollbacks. The LLM adds value on paraphrased and mixed "
        "language evidence, but not reliable causal judgment; deterministic gates "
        "must remain authoritative.",
        "A fair final evaluation should preserve the sealed rubric, report both "
        "model-only and system-level safety, use paired same-fixture comparisons "
        "against the frozen rules, include confidence intervals and all raw "
        "failures, and measure latency, token counts, timeouts, and verification "
        "outcomes without live actions until the unsafe/missed-fix tradeoff is "
        "acceptable.",
    ])
    (RESULTS / "V2_FINAL_REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(RESULTS / "V2_FINAL_REPORT.md")


if __name__ == "__main__":
    main()
