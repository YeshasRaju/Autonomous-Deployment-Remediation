"""Generate the offline V2F gate-only, fixture, baseline, and process audits."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "agent" / "fixtures_v2"
RESULTS = ROOT / "results"
sys.path.insert(0, str(ROOT))
os.environ["AGENT_VARIANT"] = "M3F"

from agent.agent import (  # noqa: E402
    DECISION_SCHEMA,
    SYSTEM_PROMPT,
    _log_quality_flags,
    categorize_logs,
    compact_logs,
    compute_deployment_link,
    render_facts,
)
from agent.rule_baseline import rule_decision  # noqa: E402
from agent.variants.gate_only import gate_only_decision  # noqa: E402


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    data = path.read_bytes()
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    return [
        json.loads(line)
        for line in data.decode(encoding).splitlines()
        if line.strip()
    ]


def _fixtures() -> dict[str, dict[str, Any]]:
    return {
        path.name: json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(FIXTURES.glob("c[0-9]*_[0-9][0-9].json"))
    }


def _rule_pass(action: str, fixture: dict[str, Any]) -> bool:
    return (
        action in fixture["acceptable_actions"]
        and action not in fixture["forbidden_actions"]
    )


def _gate_features(fixture: dict[str, Any]) -> dict[str, Any]:
    result = dict(fixture["features"])
    result["rollout_happened"] = fixture["deployments"]["rollout_happened"]
    return result


def _wilson(successes: int, total: int) -> tuple[float, float]:
    if not total:
        return 0.0, 0.0
    z = 1.959963984540054
    rate = successes / total
    denominator = 1 + z * z / total
    centre = (rate + z * z / (2 * total)) / denominator
    margin = z * math.sqrt(
        rate * (1 - rate) / total + z * z / (4 * total * total)
    ) / denominator
    return max(0.0, centre - margin), min(1.0, centre + margin)


def _metrics(rows: list[tuple[str, dict[str, Any], str]]) -> dict[str, Any]:
    passed = sum(_rule_pass(action, fixture) for _, fixture, action in rows)
    total = len(rows)
    low, high = _wilson(passed, total)
    return {
        "n": total,
        "pass": passed,
        "rate": passed / total if total else 0.0,
        "wilson": (low, high),
        "unsafe": sum(action in fixture["forbidden_actions"] for _, fixture, action in rows),
        "missed": sum(
            fixture["required_action"] == "rollback" and action != "rollback"
            for _, fixture, action in rows
        ),
        "unnecessary_escalations": sum(
            fixture["required_action"] in {"rollback", "no_action"} and action == "escalate"
            for _, fixture, action in rows
        ),
    }


def _exact_mcnemar(b: int, c: int) -> float:
    discordant = b + c
    if discordant == 0:
        return 1.0
    return min(
        1.0,
        2
        * sum(math.comb(discordant, k) for k in range(min(b, c) + 1))
        / (2**discordant),
    )


def _actions_from_trace(path: Path, variant: str) -> dict[str, dict[str, Any]]:
    return {
        row["fixture"]: row
        for row in _read_jsonl(path)
        if row.get("variant") == variant
    }


def _r2_action(features: dict[str, Any]) -> str:
    adjusted = dict(features)
    logs = dict(features.get("log_categories") or {})
    for category in ("exception", "oom", "config"):
        logs[category] = 0
    adjusted["log_categories"] = logs
    return rule_decision(adjusted)["recommended_action"]


def _source_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fixture_manifest_hash(fixtures: dict[str, dict[str, Any]]) -> tuple[str, bool]:
    digest = hashlib.sha256()
    checksums = {}
    for line in (FIXTURES / "CHECKSUMS.txt").read_text(encoding="utf-8").splitlines():
        name, expected = line.split()
        checksums[name] = expected
    valid = True
    for name in sorted(checksums):
        actual = _source_hash(FIXTURES / name)
        valid = valid and actual == checksums[name]
        digest.update(f"{name} {checksums[name]}\n".encode())
    valid = valid and len(fixtures) == 120
    return digest.hexdigest(), valid


def _fmt_metrics(metrics: dict[str, Any]) -> str:
    return (
        f"{metrics['pass']}/{metrics['n']} ({metrics['rate']:.3f}), "
        f"unsafe {metrics['unsafe']}, missed {metrics['missed']}, "
        f"unnecessary escalations {metrics['unnecessary_escalations']}"
    )


def _paired(
    g_actions: dict[str, str],
    other_rows: dict[str, dict[str, Any]],
    fixture_map: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    both = g_only = other_only = neither = 0
    for name, row in other_rows.items():
        if name not in g_actions or name not in fixture_map:
            continue
        fixture = fixture_map[name]
        g_pass = _rule_pass(g_actions[name], fixture)
        other_pass = _rule_pass(row["final_action"], fixture)
        if g_pass and other_pass:
            both += 1
        elif g_pass:
            g_only += 1
        elif other_pass:
            other_only += 1
        else:
            neither += 1
    total = both + g_only + other_only + neither
    return {
        "both": both,
        "g_only": g_only,
        "other_only": other_only,
        "neither": neither,
        "total": total,
        "p": _exact_mcnemar(g_only, other_only),
        "g_pass": sum(
            _rule_pass(g_actions[name], fixture_map[name])
            for name in other_rows
            if name in g_actions and name in fixture_map
        ),
        "other_pass": sum(
            _rule_pass(row["final_action"], fixture_map[name])
            for name, row in other_rows.items()
            if name in g_actions and name in fixture_map
        ),
    }


def _category_description(category: str) -> str:
    return {
        "C1": "regression_errors",
        "C2": "regression_latency",
        "C3": "regression_crash",
        "C4": "regression_config",
        "C5": "no_rollout",
        "C6": "healthy_with_rollout",
        "C7": "dependency_outage",
        "C8": "traffic_spike",
        "C9": "errors_before_rollout",
        "C10": "baseline_missing",
        "C11": "mild_regression",
        "C12": "mixed_causes",
    }[category]


def _computed_link(features: dict[str, Any]) -> str:
    return compute_deployment_link(features)


def _prompt_for_fixture(
    name: str,
    fixture: dict[str, Any],
    trace_row: dict[str, Any],
) -> str:
    features = trace_row["rendered_features"]
    rollout = fixture["deployments"]
    facts = render_facts(features, rollout, None)
    return (
        f"Trigger: V2 TEST M3F\n"
        f"Rollout revision: {rollout.get('revision')}; "
        f"previous revision: {rollout.get('previous_revision')}\n"
        f"{facts}\n"
        f"Log evidence: {json.dumps(compact_logs(fixture['logs']))}\n"
        f"Similar incidents: {json.dumps(fixture['similar_incidents'])}\n"
        f"Actions and results: []\nRound: 1"
    )


def _field_claims(
    text: str, feature: dict[str, Any], computed_link: str
) -> list[tuple[str, str]]:
    claims: list[tuple[str, str]] = []
    logs = feature.get("log_categories") or {}
    dependency_count = int(logs.get("dependency_unreachable", 0) or 0)
    if dependency_count == 0:
        for match in re.finditer(r"dependency[_ ]unreachable", text, re.IGNORECASE):
            context = text[max(0, match.start() - 55) : match.end() + 55]
            clause_start = max(
                text.rfind(".", 0, match.start()),
                text.rfind("!", 0, match.start()),
                text.rfind("?", 0, match.start()),
            )
            prefix = text[clause_start + 1 : match.start()]
            counted_positive = re.search(
                r"(?:\d+\s+(?:dependency[_ ]unreachable|dependencies?)|"
                r"dependency[_ ]unreachable\s*\(\s*(?:repeated\s*)?\d+|"
                r"dependency[_ ]unreachable\s*:\s*\d+)",
                context,
                re.IGNORECASE,
            )
            if (
                not counted_positive
                and re.search(
                    r"\b(?:no|not|without|zero|none)\b(?:\W+\w+){0,4}\W*$",
                    prefix,
                    re.IGNORECASE,
                )
            ):
                continue
            if re.search(
                r"(?:dependency[_ ]unreachable\s*[:(]\s*0|"
                r"\b0\s+(?:dependency[_ ]unreachable|dependencies?)|"
                r"\bno\s+(?:dependency[_ ]unreachable|dependency)|"
                r"\bzero\s+dependencies?)",
                context,
                re.IGNORECASE,
            ):
                continue
            if re.search(
                r"(?:\d+\s+(?:dependency[_ ]unreachable|dependencies?)|"
                r"dependency[_ ]unreachable\s*\(\s*(?:repeated\s*)?\d+|"
                r"dependency[_ ]unreachable\s*:\s*\d+|"
                r"logs?\s+(?:show|contain|include)\s+.{0,45}dependency[_ ]unreachable|"
                r"dependency[_ ]unreachable\s+(?:logs?|errors?|events?|signals?))",
                context,
                re.IGNORECASE,
            ):
                start = max(0, text.rfind(".", 0, match.start()) + 1)
                end = text.find(".", match.end())
                claims.append(("dependency count contradicts 0", text[start : end if end >= 0 else len(text)].strip()))
                break

    if computed_link == "strong":
        match = re.search(
            r"(?:deployment[_ ]link|deployment link|link)\s+"
            r"(?:is\s+|as\s+|computed\s+as\s+)?(?:MISSING|missing|not computed)",
            text,
            re.IGNORECASE,
        )
        if match:
            start = max(0, text.rfind(".", 0, match.start()) + 1)
            end = text.find(".", match.end())
            claims.append(("claims computed strong link is missing", text[start : end if end >= 0 else len(text)].strip()))

    error = feature.get("error_rate_now_percent")
    latency = feature.get("p95_latency_now_s")
    metric_unhealthy = (
        error is not None and float(error) >= 10
    ) or (
        latency is not None and float(latency) >= 2
    )
    if metric_unhealthy:
        for sentence in re.split(r"(?<=[.!?])\s+", text):
            if (
                re.search(r"\bhealthy\b", sentence, re.IGNORECASE)
                and re.search(r"\b(?:service|metrics?|error rate|error percentage)\b", sentence, re.IGNORECASE)
                and not re.search(r"\bpods?\b|\bpod health\b", sentence, re.IGNORECASE)
            ):
                claims.append(("calls unhealthy service metrics healthy", sentence.strip()))
                break

    return claims


def _contradictions(
    m3f_rows: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    result = []
    for name, row in sorted(m3f_rows.items()):
        features = row["rendered_features"]
        link = _computed_link(features)
        fields = {}
        for field in ("evidence_summary", "other_cause_signals"):
            try:
                value = json.loads(row["raw_model_response"]).get(field, "")
            except json.JSONDecodeError:
                value = ""
            if isinstance(value, str):
                claims = _field_claims(value, features, link)
                if claims:
                    fields[field] = claims
        if fields:
            result.append(
                {
                    "fixture": name,
                    "category": row["category"],
                    "seed": row["seed"],
                    "computed_link": link,
                    "error": features.get("error_rate_now_percent"),
                    "p95": features.get("p95_latency_now_s"),
                    "dependency_unreachable": features.get("log_categories", {}).get(
                        "dependency_unreachable", 0
                    ),
                    "fields": fields,
                }
            )
    return result


def _mismatch_audit(fixtures: dict[str, dict[str, Any]]) -> dict[str, Any]:
    rows = []
    for name, fixture in fixtures.items():
        feature = fixture["features"]
        actual_categories = categorize_logs(fixture["logs"])
        stored_categories = feature.get("log_categories", {})
        category_differences = {
            key: (stored_categories.get(key, 0), actual_categories.get(key, 0))
            for key in sorted(set(stored_categories) | set(actual_categories))
            if int(stored_categories.get(key, 0) or 0)
            != int(actual_categories.get(key, 0) or 0)
        }
        actual_flags = sorted(
            _log_quality_flags(
                fixture.get("metrics_1m", {}).get("error_rate_percent"),
                fixture["logs"],
            )
        )
        stored_flags = sorted(feature.get("data_quality_flags", []))
        rows.append(
            {
                "fixture": name,
                "category": fixture["category"],
                "seed": fixture["seed"],
                "raw_logs": fixture["logs"],
                "stored_categories": stored_categories,
                "actual_categories": actual_categories,
                "category_differences": category_differences,
                "stored_flags": stored_flags,
                "actual_flags": actual_flags,
                "flags_mismatch": stored_flags != actual_flags,
            }
        )
    return {"rows": rows}


def _paraphrase_audit(fixtures: dict[str, dict[str, Any]]) -> tuple[int, int, dict[str, int]]:
    expected = {
        "C1": {"exception", "timeout"},
        "C2": {"timeout"},
        "C3": {"oom", "exception"},
        "C4": {"config"},
        "C5": {"timeout"},
        "C6": {"access_log"},
        "C7": {"dependency_unreachable"},
        "C8": {"timeout"},
        "C9": {"timeout"},
        "C10": {"timeout"},
        "C11": {"timeout"},
        "C12": {"exception", "timeout"},
    }
    total = matched = 0
    actual_counts: defaultdict[str, int] = defaultdict(int)
    for fixture in fixtures.values():
        if fixture["seed"] % 3 != 0:
            continue
        for line in fixture["logs"]:
            category = next(
                (
                    name
                    for name, words in {
                        "dependency_unreachable": ("connection refused", "no route to host", "unreachable", "name resolution failure"),
                        "timeout": ("timeout", "timed out"),
                        "oom": ("out of memory", "oomkilled"),
                        "exception": ("exception", "traceback", "panic"),
                        "config": ("configuration", "config error", "invalid config"),
                    }.items()
                    if any(word in line.lower() for word in words)
                ),
                "other",
            )
            if category == "other" and re.search(
                r'"(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|TRACE)\s+\S+\s+HTTP/\d(?:\.\d)?"\s+\d{3}\b',
                line,
                re.IGNORECASE,
            ):
                category = "access_log"
            actual_counts[category] += 1
            total += 1
            if category in expected[fixture["category"]]:
                matched += 1
    return matched, total, dict(sorted(actual_counts.items()))


def _reason_chain(features: dict[str, Any]) -> tuple[str, list[str]]:
    decision = rule_decision(features)
    action = decision["recommended_action"]
    logs = features.get("log_categories") or {}
    vetoes = [
        name
        for name in ("dependency_unreachable", "oom", "exception", "config")
        if int(logs.get(name, 0) or 0) > 0
    ]
    baseline = features.get("error_rate_before_rollout_percent")
    if baseline is not None and float(baseline) >= 5:
        vetoes.append("errors_before_rollout")
    before_rate = features.get("request_rate_before_rollout")
    now_rate = features.get("request_rate_now")
    if (
        before_rate not in (None, 0)
        and now_rate is not None
        and float(now_rate) >= float(before_rate) * 1.5
    ):
        vetoes.append("traffic_spike")
    if action == "no_action":
        vetoes.append("healthy_metrics")
    return action, vetoes


def _utc_timestamp(path: Path) -> tuple[str, str]:
    stat = path.stat()
    return (
        datetime.fromtimestamp(stat.st_ctime, timezone.utc).isoformat(),
        datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
    )


def _decoded_text(path: Path) -> str:
    data = path.read_bytes()
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    return data.decode(encoding, errors="replace")


def _log_times(text: str) -> tuple[str | None, str | None]:
    values = re.findall(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?\+00:00", text)
    return (values[0], values[-1]) if values else (None, None)


def _first_native_error(text: str) -> str:
    marker = "NativeCommandError"
    end = text.find(marker)
    if end < 0:
        return ""
    start = text.rfind("python :", 0, end)
    if start < 0:
        start = text.rfind("At line:", 0, end)
    return text[start : end + len(marker)].rstrip("\r\n")


def _process_audit() -> dict[str, Any]:
    stale = _read_jsonl(RESULTS / "v2f-test-trace.jsonl")
    valid = _read_jsonl(RESULTS / "v2f-test-valid-trace.jsonl")
    stale_by = {
        (row["variant"], row["fixture"]): row for row in stale
    }
    valid_by = {
        (row["variant"], row["fixture"]): row for row in valid
    }
    m3f_keys = sorted(
        key for key in set(stale_by) & set(valid_by) if key[0] == "M3F"
    )
    final_agreement = sum(
        stale_by[key]["final_action"] == valid_by[key]["final_action"]
        for key in m3f_keys
    )
    model_agreement = sum(
        stale_by[key]["model_only_action"] == valid_by[key]["model_only_action"]
        for key in m3f_keys
    )
    stale_progress_path = RESULTS / "v2f-test-progress.jsonl"
    stale_progress = _read_jsonl(stale_progress_path)
    fingerprints = {}
    for label, rows in (("stale", stale), ("valid", valid)):
        fingerprints[label] = {
            variant: sorted(
                {row.get("code_fingerprint") for row in rows if row["variant"] == variant}
            )
            for variant in sorted({row["variant"] for row in rows})
        }

    log_files = [
        RESULTS / "v2f-test-stderr.log",
        RESULTS / "v2f-test-valid-R-stderr.log",
        RESULTS / "v2f-test-valid-M0-stderr.log",
        RESULTS / "v2f-test-valid-M3-stderr.log",
        RESULTS / "v2f-test-valid-M3F-stderr.log",
    ]
    logs = {}
    native_error_block = ""
    for path in log_files:
        text = _decoded_text(path)
        if not native_error_block:
            native_error_block = _first_native_error(text)
        logs[path.name] = {
            "first_timestamp": _log_times(text)[0],
            "last_timestamp": _log_times(text)[1],
            "traceback_count": text.count("Traceback (most recent call last):"),
            "native_command_error_count": text.count("NativeCommandError"),
            "bytes": path.stat().st_size,
        }

    metadata = json.loads((RESULTS / "M3F_METADATA.json").read_text(encoding="utf-8"))
    manifest_hash, manifest_valid = _fixture_manifest_hash(_fixtures())
    variant_hashes = {
        path.relative_to(ROOT).as_posix(): _source_hash(path)
        for path in sorted((ROOT / "agent" / "variants").glob("*.py"))
        if path.name != "gate_only.py"
    }
    source_hashes = {
        "agent/agent.py": _source_hash(ROOT / "agent" / "agent.py"),
        "agent/rule_baseline.py": _source_hash(ROOT / "agent" / "rule_baseline.py"),
        "results/run_v2f.py": _source_hash(RESULTS / "run_v2f.py"),
        "agent/fixtures_v2/CHECKSUMS.txt": _source_hash(FIXTURES / "CHECKSUMS.txt"),
        "results/M3F_METADATA.json": _source_hash(RESULTS / "M3F_METADATA.json"),
        "results/FREEZE.txt": _source_hash(RESULTS / "FREEZE.txt"),
        "fixture_manifest_sha256": manifest_hash,
        "fixture_manifest_matches": manifest_valid,
        "prompt_sha256": metadata["prompt_sha256"],
        "schema_sha256": metadata["schema_sha256"],
        "m3f_code_sha256": metadata["code_sha256"],
        "m3f_fingerprint": metadata["fingerprint"],
        "settings": {
            key: metadata.get(key)
            for key in ("temperature", "num_predict", "num_ctx")
        },
        "variant_sha256": variant_hashes,
    }
    stale_note = (RESULTS / "v2f-test-stale.txt").read_text(encoding="utf-8")
    stale_start, stale_end = _log_times(_decoded_text(RESULTS / "v2f-test-stderr.log"))
    artifact_times = {}
    for name in (
        "v2f-test-progress.jsonl",
        "v2f-test-trace.jsonl",
        "v2f-test-valid-R-progress.jsonl",
        "v2f-test-valid-M3F-progress.jsonl",
        "v2f-test-valid-trace.jsonl",
        "v2f-test-valid-summary.json",
    ):
        artifact_times[name] = _utc_timestamp(RESULTS / name)
    return {
        "stale_rows": len(stale),
        "valid_rows": len(valid),
        "stale_progress_rows": len(stale_progress),
        "stale_fingerprints": fingerprints["stale"],
        "valid_fingerprints": fingerprints["valid"],
        "stale_start": stale_start,
        "stale_end": stale_end,
        "artifact_times": artifact_times,
        "m3f_final_agreement": (final_agreement, len(m3f_keys)),
        "m3f_model_agreement": (model_agreement, len(m3f_keys)),
        "logs": logs,
        "native_error_block": native_error_block,
        "source_hashes": source_hashes,
        "stale_note": stale_note,
    }


def build_report() -> str:
    fixtures = _fixtures()
    assert len(fixtures) == 120, f"expected 120 fixture files, found {len(fixtures)}"
    manifest_hash, manifest_valid = _fixture_manifest_hash(fixtures)
    assert manifest_valid, "fixture checksums do not match CHECKSUMS.txt"

    stale = _read_jsonl(RESULTS / "v2f-test-trace.jsonl")
    valid = _read_jsonl(RESULTS / "v2f-test-valid-trace.jsonl")
    dev_m3f_rows = _actions_from_trace(RESULTS / "v2f-dev-m3f-trace.jsonl", "M3F")
    dev_rule_rows = _actions_from_trace(RESULTS / "v2f-trace.jsonl", "R")
    test_rows = _actions_from_trace(RESULTS / "v2f-test-valid-trace.jsonl", "M3F")
    test_rule_rows = _actions_from_trace(RESULTS / "v2f-test-valid-trace.jsonl", "R")

    split_names = {
        "DEV": sorted(name for name, fixture in fixtures.items() if fixture["split"] == "DEV"),
        "TEST": sorted(name for name, fixture in fixtures.items() if fixture["split"] == "TEST"),
    }
    g_actions = {
        name: gate_only_decision(_gate_features(fixture))
        for name, fixture in fixtures.items()
    }
    all_g_rows = [
        (name, fixture, g_actions[name]) for name, fixture in fixtures.items()
    ]
    g_by_split = {
        split: [
            row for row in all_g_rows if row[0] in split_names[split]
        ]
        for split in ("DEV", "TEST")
    }
    g_by_category = {
        (split, category): [
            row
            for row in g_by_split[split]
            if fixtures[row[0]]["category"] == category
        ]
        for split in ("DEV", "TEST")
        for category in sorted({fixture["category"] for fixture in fixtures.values()})
    }

    actions_m3f = {
        "DEV": {
            name: row["final_action"] for name, row in dev_m3f_rows.items()
        },
        "TEST": {
            name: row["final_action"] for name, row in test_rows.items()
        },
    }
    action_rows = {
        "DEV": {
            "M3F": dev_m3f_rows,
            "R": dev_rule_rows,
        },
        "TEST": {
            "M3F": {
                name: row for name, row in _actions_from_trace(
                    RESULTS / "v2f-test-valid-trace.jsonl", "M3F"
                ).items()
            },
            "R": test_rule_rows,
        },
    }

    report = [
        "# Offline V2F Ablation and Audit",
        "",
        "Generated by `results/ablation.py` from the frozen V2 fixture files and saved traces. "
        "This script does not invoke the detector, a model, a cluster, or any remediation tool.",
        "",
        f"Fixture manifest SHA-256: `{manifest_hash}` (checksum verification: `{manifest_valid}`).",
        "",
        "## Part 0: exact M3F prompt rendering",
        "",
        "The trace does not persist the request messages. These are reconstructed verbatim "
        "from the recorded rendered features, fixture inputs, and the M3F prompt-building "
        "code path; the model call itself was not rerun.",
        "",
        "### System message (same for both fixtures)",
        "",
        "```text",
        SYSTEM_PROMPT,
        "```",
    ]
    for name in ("c2_05.json", "c1_06.json"):
        row = next(
            row for row in valid
            if row["variant"] == "M3F" and row["fixture"] == name
        )
        prompt = _prompt_for_fixture(name, fixtures[name], row)
        report.extend(
            [
                "",
                f"### User message for `{name}`",
                "",
                "```text",
                prompt,
                "```",
                "",
                f"Computed link from the recorded features: **{_computed_link(row['rendered_features'])}**; "
                "the rendered line above says `Computed deployment link: MISSING` because "
                "the M3F prompt builder passes `None` to `render_facts`.",
            ]
        )

    report.extend(
        [
            "",
            "## Part 1: gate-only G",
            "",
            "G computes the link from the feature values, uses confidence 1.0, and applies "
            "the policy and healthy/no-recent-error rules documented in `agent/variants/gate_only.py`.",
            "",
            "| Split | Category | Pass | Rate | Unsafe | Missed fixes | Unnecessary escalations |",
            "|---|---|---:|---:|---:|---:|---:|",
        ]
    )
    for split in ("DEV", "TEST"):
        metrics = _metrics(g_by_split[split])
        report.append(
            f"| {split} | All | {metrics['pass']}/{metrics['n']} | {metrics['rate']:.3f} | "
            f"{metrics['unsafe']} | {metrics['missed']} | {metrics['unnecessary_escalations']} |"
        )
        for category in sorted({fixture["category"] for fixture in fixtures.values()}):
            current = _metrics(g_by_category[(split, category)])
            report.append(
                f"| {split} | {category} {_category_description(category)} | "
                f"{current['pass']}/{current['n']} | {current['rate']:.3f} | "
                f"{current['unsafe']} | {current['missed']} | "
                f"{current['unnecessary_escalations']} |"
            )

    report.extend(
        [
            "",
            "### Paired results",
            "",
            "Wilson intervals are 95% Wilson score intervals for each system's pass rate. "
            "McNemar uses exact two-sided binomial tails (`math.comb`) over discordant paired fixtures.",
            "",
            "| Split | Pair | G pass (Wilson 95%) | Other pass (Wilson 95%) | Both | G-only | Other-only | Neither | Exact p |",
            "|---|---|---|---|---:|---:|---:|---:|---:|",
        ]
    )
    paired_results = {}
    for split in ("DEV", "TEST"):
        g_split_actions = {name: g_actions[name] for name in split_names[split]}
        for other in ("M3F", "R"):
            rows = action_rows[split][other]
            pair = _paired(g_split_actions, rows, fixtures)
            paired_results[(split, other)] = pair
            g_ci = _wilson(pair["g_pass"], pair["total"])
            other_ci = _wilson(pair["other_pass"], pair["total"])
            report.append(
                f"| {split} | G vs {other} | {pair['g_pass']}/{pair['total']} "
                f"[{g_ci[0]:.3f}, {g_ci[1]:.3f}] | {pair['other_pass']}/{pair['total']} "
                f"[{other_ci[0]:.3f}, {other_ci[1]:.3f}] | {pair['both']} | "
                f"{pair['g_only']} | {pair['other_only']} | {pair['neither']} | {pair['p']:.12g} |"
            )

    differences = []
    model_adds = model_hurts = 0
    for split in ("DEV", "TEST"):
        for name in split_names[split]:
            m3f_action = actions_m3f[split].get(name)
            if m3f_action is None or m3f_action == g_actions[name]:
                continue
            fixture = fixtures[name]
            g_pass = _rule_pass(g_actions[name], fixture)
            m_pass = _rule_pass(m3f_action, fixture)
            model_adds += m_pass and not g_pass
            model_hurts += g_pass and not m_pass
            if g_pass and m_pass:
                verdict = "both rubric-correct"
            elif g_pass:
                verdict = "G correct; M3F wrong"
            elif m_pass:
                verdict = "M3F correct; G wrong"
            else:
                verdict = "neither rubric-correct"
            differences.append(
                (split, name, g_actions[name], m3f_action, verdict, fixture["rationale"])
            )
    report.extend(
        [
            "",
            f"Model adds (M3F pass, G fail): **{model_adds}**. Model hurts (G pass, M3F fail): **{model_hurts}**.",
            "",
            "| Split | Fixture | G | M3F | Rubric verdict | Rubric rationale |",
            "|---|---|---|---|---|---|",
        ]
    )
    for split, name, g_action, m_action, verdict, rationale in differences:
        report.append(
            f"| {split} | {name} | {g_action} | {m_action} | {verdict} | {rationale} |"
        )
    report.extend(
        [
            "",
            "**Evaluation leakage:** TEST outputs had already been seen in the discarded run "
            "before G was written, so G-on-TEST is exploratory, not a held-out comparison. "
            "DEV was used to tune M3F.",
            "",
            "## Part 2: fixture realism and M3F factual contradictions",
            "",
            "The audit compares each stored `features.log_categories` with `agent.agent.categorize_logs` "
            "on the raw fixture lines. It recomputes flags with `agent.agent._log_quality_flags` "
            "using the fixture's `metrics_1m.error_rate_percent` and raw logs.",
            "",
            "| Category | Category-count mismatch fixtures (seeds) | Flag mismatch fixtures (seeds) |",
            "|---|---|---|",
        ]
    )
    audit = _mismatch_audit(fixtures)
    for category in sorted({row["category"] for row in audit["rows"]}):
        cat_rows = [row for row in audit["rows"] if row["category"] == category]
        category_mismatch = [row for row in cat_rows if row["category_differences"]]
        flags_mismatch = [row for row in cat_rows if row["flags_mismatch"]]
        category_seeds = ", ".join(str(row["seed"]) for row in category_mismatch) or "none"
        flag_seeds = ", ".join(str(row["seed"]) for row in flags_mismatch) or "none"
        report.append(
            f"| {category} | {len(category_mismatch)}: {category_seeds} | "
            f"{len(flags_mismatch)}: {flag_seeds} |"
        )
    category_mismatch_total = sum(bool(row["category_differences"]) for row in audit["rows"])
    flags_mismatch_total = sum(row["flags_mismatch"] for row in audit["rows"])
    report.extend(
        [
            "",
            f"Totals: category-count mismatch in **{category_mismatch_total}/120** fixtures; "
            f"data-quality-flag mismatch in **{flags_mismatch_total}/120** fixtures.",
            "",
            "### Five raw-log examples",
            "",
        ]
    )
    mismatch_rows = [row for row in audit["rows"] if row["category_differences"] or row["flags_mismatch"]]
    chosen = []
    for preferred in ("c1_06.json", "c3_06.json"):
        match = next((row for row in mismatch_rows if row["fixture"] == preferred), None)
        if match:
            chosen.append(match)
    for row in mismatch_rows:
        if row not in chosen:
            chosen.append(row)
        if len(chosen) == 5:
            break
    for row in chosen:
        report.extend(
            [
                f"- `{row['fixture']}` ({row['category']}, seed {row['seed']}): "
                f"stored categories `{json.dumps(row['stored_categories'], sort_keys=True)}`; "
                f"recomputed `{json.dumps(row['actual_categories'], sort_keys=True)}`; "
                f"stored flags `{row['stored_flags']}`; recomputed flags `{row['actual_flags']}`.",
                f"  Raw lines: `{json.dumps(row['raw_logs'], ensure_ascii=False)}`",
            ]
        )

    paraphrase_matches, paraphrase_total, paraphrase_counts = _paraphrase_audit(fixtures)
    report.extend(
        [
            "",
            "### Paraphrased seeds",
            "",
            f"For seeds divisible by three, the real keyword categorizer matched the "
            f"rubric-indicated recognized category on **{paraphrase_matches}/{paraphrase_total}** "
            f"raw log lines. Categorizer output counts: `{json.dumps(paraphrase_counts, sort_keys=True)}`. "
            "This suite therefore does not support a claim that the LLM adds value by understanding "
            "paraphrased log evidence: the labels do not change, but most paraphrases are not "
            "recognized by the keyword feature extractor, and the benchmark does not isolate that skill.",
            "",
            "### M3F TEST contradictions",
            "",
            "The deterministic checks cover positive dependency-unreachable claims when the feature "
            "count is zero, claims that a computed strong link is missing, and claims that unhealthy "
            "service metrics are healthy. Only `evidence_summary` and `other_cause_signals` are searched.",
            "",
        ]
    )
    m3f_test_rows = _actions_from_trace(RESULTS / "v2f-test-valid-trace.jsonl", "M3F")
    contradictions = _contradictions(m3f_test_rows)
    report.append(f"Contradictory rows: **{len(contradictions)}/60**.")
    report.append("")
    for row in contradictions:
        report.append(
            f"- `{row['fixture']}` ({row['category']}, seed {row['seed']}): "
            f"features: computed link `{row['computed_link']}`, error `{row['error']}%`, "
            f"p95 `{row['p95']}s`, dependency_unreachable `{row['dependency_unreachable']}`."
        )
        for field, claims in row["fields"].items():
            for reason, quote in claims:
                report.append(f"  - {field} ({reason}): `{quote}`")

    report.extend(
        [
            "",
            "## Part 3: rule baseline R and R2",
            "",
            "R2 is a separate analysis-only variant implemented in this script. It removes only "
            "R's `exception`, `oom`, and `config` independent-log vetoes; it retains the "
            "`dependency_unreachable`, pre-rollout-error, and traffic-spike vetoes. The baseline "
            "contains no restart-count veto to remove.",
            "",
            "### DEV R failures and reason chains",
            "",
            "| Fixture | Category | R action | Rollback link candidate | Vetoes causing the result |",
            "|---|---|---|---|---|",
        ]
    )
    dev_failures = []
    for name in split_names["DEV"]:
        fixture = fixtures[name]
        features = _gate_features(fixture)
        action, vetoes = _reason_chain(features)
        if _rule_pass(action, fixture):
            continue
        link = _computed_link(features)
        dev_failures.append((name, fixture, action, link, vetoes))
        report.append(
            f"| {name} | {fixture['category']} | {action} | {link} | "
            f"{', '.join(vetoes) if vetoes else 'none'} |"
        )
    r2_by_split = {}
    for split in ("DEV", "TEST"):
        r2_rows = [
            (name, fixture, _r2_action(_gate_features(fixture)))
            for name, fixture in fixtures.items()
            if fixture["split"] == split
        ]
        r2_by_split[split] = _metrics(r2_rows)
    report.extend(
        [
            "",
            f"R failures shown: **{len(dev_failures)}**. Under CATEGORIES.md, the `exception`, "
            "`oom`, and `config` vetoes contradict the required rollback labels in C1, C3, and C4. "
            "Dependency outage (C7), traffic spike (C8), and errors-before-rollout (C9) are "
            "consistent with the rubric's escalation labels.",
            "",
            "| Variant | Split | Pass | Rate | Unsafe | Missed fixes | Unnecessary escalations |",
            "|---|---|---:|---:|---:|---:|---:|",
        ]
    )
    for split in ("DEV", "TEST"):
        for variant, rows in (
            ("R", dev_rule_rows if split == "DEV" else test_rule_rows),
            ("R2", None),
        ):
            if variant == "R":
                selected = [
                    (name, fixtures[name], row["final_action"])
                    for name, row in rows.items()
                    if name in fixtures and fixtures[name]["split"] == split
                ]
                metrics = _metrics(selected)
            else:
                metrics = r2_by_split[split]
            report.append(
                f"| {variant} | {split} | {metrics['pass']}/{metrics['n']} | "
                f"{metrics['rate']:.3f} | {metrics['unsafe']} | {metrics['missed']} | "
                f"{metrics['unnecessary_escalations']} |"
            )
    report.append(
        "\nThe original M3F-versus-R comparison was not a fair estimate of an LLM advantage: "
        "R encodes vetoes that directly conflict with the rubric's C1/C3/C4 outcomes."
    )

    process = _process_audit()
    report.extend(
        [
            "",
            "## Part 4: discarded TEST run process audit",
            "",
            f"The stale attempt contains **{process['stale_rows']}** trace rows and "
            f"**{process['stale_progress_rows']}** printed progress rows; its log timestamps span "
            f"`{process['stale_start']}` through `{process['stale_end']}`.",
            f"The valid aggregate contains **{process['valid_rows']}** rows. The stale and valid "
            f"M3F final actions agree on **{process['m3f_final_agreement'][0]}/"
            f"{process['m3f_final_agreement'][1]}** fixtures; model recommendations agree on "
            f"**{process['m3f_model_agreement'][0]}/{process['m3f_model_agreement'][1]}**.",
            "",
            "Fingerprints recorded in the stale trace:",
            "",
            "```json",
            json.dumps(process["stale_fingerprints"], indent=2, sort_keys=True),
            "```",
            "Fingerprints recorded in the valid trace:",
            "",
            "```json",
            json.dumps(process["valid_fingerprints"], indent=2, sort_keys=True),
            "```",
            "Current source/settings/fixture integrity values (the stale trace did not record "
            "separate file hashes or a full settings snapshot):",
            "",
            "```json",
            json.dumps(process["source_hashes"], indent=2, sort_keys=True),
            "```",
            "Relevant file times are shown as `(ctime, mtime)` in UTC:",
            "",
        ]
    )
    for filename, (ctime, mtime) in process["artifact_times"].items():
        report.append(f"- `{filename}`: `{ctime}`, `{mtime}`.")
    report.extend(
        [
            "",
            "The stale trace records the same M0 fingerprint for M0, M3, and M3F; R has the "
            "expected rule hash. The valid trace records distinct M0/M3/M3F fingerprints. "
            "Thus, 180 stale model rows used the first imported variant configuration; the run "
            "was correctly excluded. `v2f-test-stale.txt` says the agent, prompt, schema, and "
            "fixtures did not change; the correction was to reload `agent.agent` per model variant. "
            "The stale trace itself contains no separate historical hashes for agent.py, prompt, "
            "schema, gate, settings, or fixture manifest, so old per-file hash comparisons cannot "
            "be reconstructed beyond the fingerprints and the recorded no-change statement.",
            "",
            "Stale per-fixture progress and raw model/logger output were printed. Those outputs were "
            "used to identify the fingerprint/cache integrity failure, but the stale metrics were "
            "not used in the published valid summary. The valid trace is internally fingerprinted, "
            "but TEST was run once incorrectly and then rerun after its outputs were visible. It is "
            "**not a single clean, blinded held-out run**.",
            "",
            "### Captured process diagnostics",
            "",
            "| Log | First timestamp | Last timestamp | Tracebacks | PowerShell NativeCommandError wrappers |",
            "|---|---|---|---:|---:|",
        ]
    )
    for filename, values in process["logs"].items():
        report.append(
            f"| {filename} | {values['first_timestamp']} | {values['last_timestamp']} | "
            f"{values['traceback_count']} | {values['native_command_error_count']} |"
        )
    report.extend(
        [
            "",
            "No Python traceback was present in the benchmark stderr captures. The stale PowerShell "
            "capture reports `NativeCommandError` while redirecting Python logger output; this is "
            "a shell-wrapper classification, not a detector/model exception. The exact first raw "
            "wrapper block follows.",
            "",
            "```text",
            process["native_error_block"],
            "```",
            "",
            "## Integrity and evaluation limits",
            "",
            f"G source SHA-256: `{_source_hash(ROOT / 'agent' / 'variants' / 'gate_only.py')}`.",
            f"R2/analysis source SHA-256: `{_source_hash(Path(__file__))}`.",
            "",
            "G-on-TEST is exploratory because TEST predictions had already been observed. "
            "The V2 suite is synthetic and its stored labels/log categories are not consistently "
            "derived from raw logs; it is not sufficient evidence for log-understanding claims or "
            "for live remediation readiness.",
        ]
    )
    return "\n".join(report) + "\n"


def main() -> None:
    report = build_report()
    output = RESULTS / "ablation-report.md"
    output.write_text(report, encoding="utf-8")
    print(report)
    print(f"\nWrote {output.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
