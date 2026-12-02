# Project Status

## 2026-11-29 Fixed-evidence replay, symptom onset, and G4 verification

- Added newest-first Loki/replay log retrieval and kept the 300-line cap,
  chronological ordering, deduplication, and probe/success access-line
  exclusions. Mock-backed and source tests passed.
- Added exploratory (fresh-run confirmation required) symptom onset for
  error, p95 latency, and OOM/Error restart timestamps, plus baseline p95
  and restart gates.
- Pre-replay hashes:
  - `agent/agent.py`: `54C94A2F800A31615A8F6669A37AC438AC857BA84751FC39D555E26B8D04D4F7`
  - `agent/variants/gate_only_v3.py`: `E9891E9375B4F0C2EA1D88161995294741627E8C5A3C74FC564E72AA322C88A8`
  - Frozen G2 remains `6C31F78D08A6A61CF8EB6810549EB439B66D8A0E3050EA8665FD7FC0A1316CB0`
  - Frozen replay G3 remains `1E5C401E8D67021E589E6EF4F26E84659DBEDC906AF46505BC57F24A528575F5`
- M0 fingerprint: `0b91bc6c782659ef1c2a388e030d3e93962e1525e6ccf9746331dd30a744f4fc`
  (The captured replay record is the source of this value.)
- Final targeted suite: `95 passed in 1.89s`.
- Deterministic replay: G2 18/22, G3 18/22, G4 22/22. G4 fixes D3 and D4 and
  keeps the 18 I/H/I log-veto cases correct. DET remains timing-sensitive.
- M0 Ollama shadow replay completed 66/66 calls: model-only passes 36/66
  (54.5%), gated system passes 47/66 (71.2%), and 17/22 decision points had
  exact agreement among all 3 repeats. Evidence-claim flags affected 20 runs
  (16 dependency citations with zero dependency lines; 4 healthy claims with
  unhealthy metrics). G4 was right on all 22 replay points, so M0 had no
  measured "model adds" and 19 "model hurts" gated runs.
- M3F 66-run replay did not complete: the runner stalled beyond the bounded
  wait and was stopped; no M3F pass counts or claimed fingerprint are
  reported. Ollama was left loaded while stopped, and no real cluster actions
  or new live faults were run.
- Open issues: real cluster verification is required before remediation
  is enabled; restart snapshot history and live pod termination timestamps
  need confirmatory fresh data; the evidence-claim checker remains
  incomplete because its recorded M0 claims do not include original quotes;
  M3F and LLM result quality require a resumable rerun.

## 2026-11-26 Live-cluster scenario ground truth frozen

- Created `scenarios/SCENARIOS.md` before changing application code or running
  scenario experiments. Its SHA-256 is
  `CA6B8604AB902C707D41E8C0E713EF9EB1297F241212E4DE084ED9BA412DE0B2`.
- Scenario labels, timing rules, steps, and rationales are frozen in that
  document; run metadata must copy labels from it.

## 2026-11-26 Live-cluster calibration and fault validation

- Calibration passed with `MAX_INFLIGHT=2`, `WORK_MS=500`, and four load
  generators: baseline error rate 0%, request rate 1.9522 rps, and p95 0.7375s;
  spike error rate 25.43%, request rate 8.9988 rps, p95 0.7332s, or 4.61x
  baseline request rate. `MAX_INFLIGHT=1` was rejected because it shed requests
  under baseline traffic. No further calibration change was made.
- All seven two-minute fault validations showed their intended signal and
  restored to v1/DB/load-gen baseline with at least two continuous minutes of
  zero errors:
  - v3: 30.95% errors, p95 0.7319s, 2.2912 rps.
  - v4: 48.97% errors, p95 0.7255s, 2.6365 rps.
  - v5: 0% errors, p95 4.8750s, 0.4364 rps.
  - v6: 0% errors, p95 0.7375s, 1.3274 rps, 2 service restarts.
  - v2: 27.54% errors, p95 4.5460s, 1.2547 rps.
  - DB outage: 100% errors, p95 1.8132s, 3.1647 rps; logs included both
    connection-refused and timed-out payment-db errors.
  - Traffic spike: 25.25% errors, p95 0.7333s, 8.9324 rps; logs showed
    request-queue shedding. The validation Loki query hit its 20-line limit.
- Calibration evidence: `scenarios/calibration-20261126T083946Z.json`.
  Validation evidence: `scenarios/validation-*.json`.
- Loaded minikube image config digests (matching BuildKit config digests):
  - v1 `11a76e1026318a0d5f26313808c5df359f93c6a51c7c128de8f9a04c71849fd6`
  - v1b `a48631c0ab38da91d678ccbf3c8388daf7c811e9c6fad870dde16739b65fa618`
  - v2 `c4bcad65e670200620eff8ada698ef33ef4e4dbe5220753f3adaf88e0255a0df`
  - v3 `1d1e4b3f26afefc9a155664567b58374d91e468bff3c2dd312e691d372329ccb`
  - v4 `c054e4a235951f1a9b8eb2c02962d8fc80002651f75f94ee326530185a6063f3`
  - v5 `9fa46ffa8926c4d9633835ceedee544c309e2398da2654d35688d0c9d813074b`
  - v6 `327f038ab2c28f310f8a735fd2772f185f4bddfd0e299c7c0e7f7211a2708b5b`
- Scenario modules pass Python compilation; summarizer helpers and a synthetic
  end-to-end summary passed. No full 11-scenario run has been started: each
  scenario requires more than ten minutes for the frozen baseline, observation,
  and restoration periods, so launching the current one-command runner would
  violate the command-duration limit. `run_scenario.py` and `run_all.py` remain
  unverified against a complete live scenario.

## 2026-11-27 Staged live 11-scenario completion

- Added `scenarios/run_staged.py` and converted `scenarios/run_all.py` into a
  planner for one bounded, resumable stage at a time. Baseline segments are
  capped at seven minutes. Trigger, observation, capture, and restore remain
  separate invocations to preserve the per-command ten-minute limit.
- Ran the seeded 11-scenario sequence through the staged runner. Complete runs:
  D1, D2, D3, D4, D5, H1, I1, I2, I3, I4, and I5.
- Key staged measurements:
  - D1: +3m 22.50% errors; +5m 31.01% errors; 1.18x baseline traffic.
  - D2: +3m 48.20% errors; +5m 52.38% errors.
  - D3: 0% errors with p95 4.875s at +3m and +5m.
  - D4: 4 restarts; no HTTP 500 signal.
  - D5: 28.99%/+3m and 30.30%/+5m errors with p95 4.5687s/4.5875s.
  - H1: 0% errors and p95 0.7375s at +3m and +5m; no restarts.
  - I1: 100% HTTP 500 errors at +3m/+5m; dependency and timeout log evidence.
  - I2: 100% HTTP 500 errors at +3m/+5m after the innocent v1b rollout.
  - I3: 22.34%/+3m and 24.85%/+5m errors; 4.53x-4.63x traffic.
  - I4: fresh rerun resulted in 26.14%/+3m and 27.70%/+5m errors;
    4.69x-4.72x traffic after innocent v1b.
  - I5: 100% HTTP 500 errors at +3m/+5m in the soon-after-rollout case.
- The original I4 checkpoint at `I4-20261126T104848Z` was interrupted by
  network loss and Minikube stopping. Its window could not be resumed, so it
  was explicitly marked aborted/restored and rerun as a fresh complete checkpoint
  at `I4-20261127T181341Z`. The incomplete checkpoint remains in the run
  directory as historical evidence and is excluded from the complete-run result.
- Final `scenarios/runs/summary.json` and `scenarios/runs/summary.md` contain
  complete markers for all 11 IDs, no summary flags, and no Loki-truncated
  slices. Final cluster restoration is v1 3/3, payment-db 1/1, and load-gen 1/1.

## 2026-11-26 Categorizer phrase-list pre-use freeze

- Created `results/categorizer_phrases.txt` from general logging knowledge,
  without reading V2 fixture log lines. Recorded its SHA-256 before using it
  for categorizer implementation or coverage analysis:
  `73fd8c375074d8effad08c3ae4e9d93c09c69a78dd65906217f71222d2945422`.
- The phrase list is frozen for this coverage analysis; do not extend it after
  seeing the coverage results.

## 2026-11-26 Code freeze before new measurements

- Recorded the updated `agent/agent.py` SHA-256 before fixture coverage or G2
  evaluation: `c7abd01ff638ef5967c32a59feeeaf0545e50a29712924a94f88decaa5f64b06`.
- The preliminary pre-measurement hash
  `955778f813254aa39e18ca05a0484b4a003d6699c99206c37c5fd989e86020ed` was
  superseded before fixture evaluation when a focused test prompted the gate
  to report all applicable onset, baseline, and traffic-spike veto reasons.
  The updated tests passed before this final hash was recorded.
- The prompt, common feature pipeline, categorizer, and policy changes alter
  `code_fingerprint()`; new fingerprints will be recorded with the results.
  All M3/M3F measurements produced before the prompt fix are historical and
  not comparable to runs made after it.

## 2026-11-26 G2 pre-evaluation freeze

- Added `agent/variants/gate_only_v2.py` using the shared link computation and
  protections. Recorded its SHA-256 before evaluating any fixture:
  `6c31f78d08a6a61cf8eb6810549eb439b66d8a0e3050ea8665fd7fc0a1316cb0`.
- G2 passed its synthetic unit tests before evaluation. Do not edit the file
  after this hash; if a unit test reveals an implementation bug, document the
  change and freeze a replacement hash before any fixture run.

## 2026-11-26 Prompt, feature, categorizer, and G2 evaluation

- **HASH/FINGERPRINT AFFECTED:** `agent/agent.py` changed; its recorded
  pre-measurement SHA-256 is
  `c7abd01ff638ef5967c32a59feeeaf0545e50a29712924a94f88decaa5f64b06`.
  The new phrase-list SHA-256 is
  `73fd8c375074d8effad08c3ae4e9d93c09c69a78dd65906217f71222d2945422`.
  Frozen G2 SHA-256 is
  `6c31f78d08a6a61cf8eb6810549eb439b66d8a0e3050ea8665fd7fc0a1316cb0`.
- New `code_fingerprint()` values: M1
  `720e87c52695ea83af9e12b86468561a4d9e3fb19227bcb615bfd63544da837e`;
  M2 `9908070978321ca10a8ce9eeff2e8a3b2142398f908be7cb94a912802b182424`;
  M3 `13ad23269323a1ede17e63448ad0433109383607406e8a5bce656ec8793df9a9`;
  M3F `43710d01435c0f6db0a263acf7ef237ff0dbc0674f80992fce2aaac0ecdea895`.
  Every M3/M3F result generated before the rendered-link fix is historical
  and not comparable.
- All fixture and live paths now reach `build_features`; raw log lines alone
  determine categories and log-quality flags. Stored category and flag data
  are ignored in feature construction. Of 120 fixtures, 120 stored category
  dictionaries and 120 stored flag lists differ from their computed values.
- Coverage over 600 raw log lines: timeout 186 (31.00%); exception 171
  (28.50%); dependency_unreachable 153 (25.50%); oom 30 (5.00%); config 30
  (5.00%); other 15 (2.50%); access_log 15 (2.50%). On paraphrased seeds,
  40/240 lines (16.67%) matched their rubric-intended category. The phrase
  list was not extended after observing coverage.
- Frozen G2 result: DEV 50/60 pass, 0 unsafe, 8 missed required rollbacks,
  10 unnecessary escalations. TEST 50/60 pass, 0 unsafe, 8 missed required
  rollbacks, 10 unnecessary escalations. TEST is exploratory (split exhausted).
- G2 failures: DEV `c1_00`, `c1_03`, `c2_00`, `c2_03`, `c3_00`, `c3_03`,
  `c4_00`, `c4_03`, `c6_00`, `c6_03`; TEST `c1_06`, `c1_09`, `c2_06`,
  `c2_09`, `c3_06`, `c3_09`, `c4_06`, `c4_09`, `c6_06`, `c6_09`. C1-C4
  paraphrases were vetoed by dependency_unreachable classifications; C6
  paraphrases caused escalation instead of no_action.
- Complete offline test suite: `76 passed in 4.05s`. The earlier dependency
  test was corrected to provide a raw dependency log line because fixture
  category metadata is now intentionally ignored.
- Open issues: paraphrase intent coverage remains poor; the broad phrase
  "handler failed" and dependency phrases can misclassify unrelated fixture
  categories. G2's missed required rollbacks mean these deterministic changes
  are not approved for live autonomous remediation. The exhausted TEST set is
  not confirmatory. No model, cluster, detector, or remediation was run.
- Files changed in this task: `agent/agent.py`,
  `agent/variants/gate_only_v2.py`, `agent/tests/test_agent_paths.py`,
  `agent/tests/test_gate_only_v2.py`, `results/categorizer_phrases.txt`, and
  `PROJECT_STATUS.md`. No commit was created.

## 2026-11-26 Offline gate-only and audit pre-run freeze

- Before running G or the separate R2 analysis on any V2 fixture, recorded
  SHA-256 values:
  - `agent/variants/gate_only.py`:
    `e15901a23e4c9c5c8604063d5d853195cc843f2d4143d07093cdfbd02478d1e0`
  - Initial `results/ablation.py` (contains the R2 analysis):
    `12758eb22f3a3bb591581e1e3dd5e8f04d61482aa54db7e86ff1db7d014021fb`
- Both files were syntactically validated and the gate-only tests passed on
  synthetic inputs before fixture evaluation. The gate implementation is
  frozen; do not edit it after the recorded hash.
- The first report attempt reached the process audit and stopped on a UTF-16
  progress-log decode error. After correcting that reader, the successful
  rerun hash was recorded before rerunning:
  `results/ablation.py`:
  `279a3b01aac4ed364af36c89f8a6e639b1f6280d5685dfbfd6266283d829db73`.
- The contradiction parser was then tightened to exclude explicit negations,
  and the report was extended to include the exact captured shell-wrapper
  diagnostic. Final report rerun hash, recorded before that rerun:
  `results/ablation.py`:
  `3a943a14cda38ec7026f890be5a405b3f25ad934b0767014a04364998e294e51`.
- The negation check was further restricted to the same sentence to avoid
  suppressing a later positive claim because of an earlier sentence. The
  final audit rerun hash, recorded before that rerun:
  `results/ablation.py`:
  `b8f6f736a4662700957e0e49cc3dd32ca69bfe42c33c8beef44b1aaa0ba858ff`.

## 2026-11-26 Offline gate-only and audit complete

- Generated `results/ablation-report.md` with the code-only G results, paired
  comparisons, fixture realism audit, M3F contradiction findings, R2 variant,
  and the discarded TEST-run integrity audit. No detector, model, cluster, or
  remediation action was run.
- `agent/variants/gate_only.py` remains unchanged after its pre-run hash.
  Final hashes: G
  `e15901a23e4c9c5c8604063d5d853195cc843f2d4143d07093cdfbd02478d1e0`;
  audit/R2 `b8f6f736a4662700957e0e49cc3dd32ca69bfe42c33c8beef44b1aaa0ba858ff`.
- Changed files: `agent/variants/gate_only.py`,
  `agent/tests/test_gate_only.py`, `results/ablation.py`,
  `results/ablation-report.md`, and `PROJECT_STATUS.md`. No commit created.
- The report concludes that TEST is not a clean blinded run and the synthetic
  suite does not establish log-understanding value or readiness for live
  remediation.

## 2026-11-23 V2F sealed TEST complete

- The valid sealed TEST trace contains exactly 60 rows each for R, M0, M3,
  and M3F, with isolated fingerprints and no duplicate system/fixture pairs.
  The first 240-row attempt was excluded because the runner cached the first
  imported variant; the exact integrity issue is recorded in
  `results/v2f-test-stale.txt`.
- TEST pass rates from the generated summary were R 45/60, M0 53/60, M3
  54/60, and M3F 56/60. M3F had zero system-level unsafe actions, six
  model-only forbidden recommendations, and four missed required rollbacks.
  The paired M3F-versus-R comparison was 13 M3F-only passes, 2 R-only passes,
  43 both, 2 neither, exact two-sided McNemar p=0.00738525390625.
- M3F DEV was 52/60; TEST was 56/60, a generated improvement of 4 fixtures
  (0.067). This does not establish safety because the TEST trace still has
  missed required rollbacks and the model-only forbidden recommendations.
- Complete generated report: `results/V2_FINAL_REPORT.md`; TEST tables and
  raw failure rows: `results/v2f-test-valid-summary.json`.
- No live, shadow, detector, kubectl, minikube, Docker, or real remediation
  action was run. M3F is not approved for real cluster actions.

## 2026-11-23 V2F freeze before sealed TEST

- M3F is the single DEV change round: the M3F-only policy gate rejects a
  rollback when deterministic `dependency_unreachable` evidence is present.
  M3 and the frozen rule baseline were not changed.
- M3F DEV ran all 60 fixtures with the frozen qwen3:4b settings. It passed
  52/60; the trace, generated summary, raw outputs, and fingerprints are in
  `results/v2f-dev-m3f-trace.jsonl`, `results/v2f-dev-m3f-summary.json`, and
  `results/M3F_METADATA.json`.
- `results/FREEZE.txt` records the final fingerprints and the exact TEST
  command. No code, prompt, schema, or V2 fixture may change before TEST.

## 2026-11-23 Fixture V2 preparation

- The V2 rubric is recorded in `agent/fixtures_v2/CATEGORIES.md`.
- Its SHA-256 was recorded before fixture generation:
  `1b5421c9346d2174a82ea0ca82c837ec59d30f06f8da0164f06dcca974cc411d`.
- The frozen rule baseline remains unchanged.

## 2026-10-29 Offline fixture measurement

- Final code fingerprint: `221b54a16065d71bd79c6dcc515c9132b52e207c286a4ebdef3e6e7595e76453`.
  H1-H8 checksums were verified before each fixture batch.
- Part B ran 39 sequential qwen3:4b fixture runs. Model-only accuracy was
  11/15 (73.33%) on primary and 7/24 (29.17%) on held-out fixtures. System
  accuracy was 14/15 (93.33%) and 24/24 (100%) respectively. Mean model-call
  time was 10.11 seconds (7.97-14.12); all first parses were valid, all calls
  stopped normally, and no call timed out.
- The adoption bar was missed. Part C therefore ran the exact requested
  comparison tags without prompt or feature changes. `qwen3:4b-instruct-2507`
  failed with the exact Ollama error `Error: pull model manifest: file does
  not exist` and was skipped. `phi4-mini` scored 8/24 (33.33%) held-out
  model-only accuracy with 7.46-second mean calls. `gemma3:4b` scored 9/24
  (37.50%) with 14.84-second mean calls. Neither met the 75% held-out bar;
  qwen3:4b remains the default. No comparison model was substituted.
- The pure feature-rule baseline scored 13/13. It differed from the qwen
  majority on `bad_config_deploy`, `bad_deploy_memory`,
  `bad_deploy_other_wording`, `dependency_down_no_rollout`,
  `missing_baseline`, `no_recent_deploy`, and
  `traffic_spike_with_recent_deploy`; the rules were correct on all seven.
  These fixtures show no LLM advantage.
- Rule baseline SHA-256:
  `7fc4bac7d0273d6a15c6630d04ce23e5150cb20d9a20a200c612eac469478fa7`.
- Focused tests passed under the Python 3.13 environment used for model runs:
  `27 passed in 1.48s`. The `pytest` launcher from Python 3.12 failed to
  import `mcp`; its exact error is preserved in the task report.
- Raw traces and scripted summaries are in `results/part-b-trace.jsonl`,
  `results/part-b-summary.json`, `results/part-c-phi4-mini-trace.jsonl`,
  `results/part-c-phi4-mini-summary.json`,
  `results/part-c-gemma3-4b-trace.jsonl`, and
  `results/part-c-gemma3-4b-summary.json`. No live, shadow, detector,
  kubectl, minikube, or Docker runs were performed.

## 2026-10-29 Offline fixture measurement preparation

- Added the feature-only deterministic baseline in `agent/rule_baseline.py`.
- Rule baseline SHA-256 recorded before execution:
  `7fc4bac7d0273d6a15c6630d04ce23e5150cb20d9a20a200c612eac469478fa7`.

## 2026-10-29 Log retrieval regression fix

- Fixed the decision-only MCP evidence fetch to request unfiltered logs.
  `get_recent_logs` now validates a 1-500 limit and defaults to 300 lines
  over its five-minute window.
- Log categories are computed from every fetched line, including `access_log`;
  model evidence is separately deduplicated, truncated to 120 characters, and
  prioritized so dependency and error categories precede access logs.
- Added `no_error_lines_while_errors` alongside
  `logs_empty_while_errors`; the final system prompt explicitly says neither
  flag permits trusting log evidence either way.
- Added mocked regressions for the no-filter call, original-line counts,
  access-log classification and prioritization, both data-quality flags, and a
  source scan preventing reintroduction of the filter.
- Focused pytest result: `27 passed in 1.44s`; Python syntax validation passed.
  Held-out fixture checksums were verified. No live, cluster, detector, or
  model runs were performed, so Parts 2-4 were not run.
- Final code fingerprint:
  `221b54a16065d71bd79c6dcc515c9132b52e207c286a4ebdef3e6e7595e76453`.
- Files changed: `agent/agent.py`, `agent/tests/test_agent_paths.py`,
  `mcp-server/server.py`, and this status file. No commit was created.

## 2026-10-29 Defensive evidence and prompt hardening

- Added `logs_empty_while_errors` when errors are at least 5% and the fetched
  log set is empty. The prompt now explains that this flag means logs are not
  evidence of no cause.
- Pod features use restarts reported within the last 15 minutes. Unknown
  reasons are dropped; unavailable timing is surfaced as
  `restart_timing_unavailable`.
- Prompts now contain only the shared feature block, bounded evidence, at most
  10 log lines truncated to 120 characters, and prior action results. A
  `prompt_eval_count >= 85%` of `num_ctx` is logged as a loud gate override.
- Rollback additionally requires non-null rollout age, pre-rollout error rate,
  and onset; onset must be between 0 and 10 minutes. Every tool trace and
  model record includes fingerprint
  `c9de702d7e0f344c913fcfc069fac6880940a4ae9c45f6e8da21c9fc86e872e2`.
- Added unseen held-out fixtures H5-H8 and SHA-256 manifest at
  `agent/fixtures_heldout/CHECKSUMS.txt`; checksum verification passed.
- Raw pytest result: `22 passed in 1.17s`. Live Part 4 was blocked before any
  cluster action: Docker Desktop's Linux engine was unavailable, Minikube
  could not inspect its container, and kubectl could not connect to
  `127.0.0.1:50831`. No deployment, load generator, or remediation action was
  run.

## 2026-10-29 Live shadow rerun after Docker restart

- Preflight passed after `minikube start`: Docker was available, Minikube was
  running, Prometheus and Loki port-forwards returned HTTP 200, and
  payment-service was healthy at 3/3 on v1.
- Loki baseline was confirmed with raw payment-service streams. A four-loop
  load generator ran for the required eight-minute warmup.
- S1 passed 3/3 `NO_ACTION_NEEDED`. Each run used fingerprint
  `c9de702d7e0f344c913fcfc069fac6880940a4ae9c45f6e8da21c9fc86e872e2`,
  first-pass valid JSON, and prompt evaluation counts 517-518.
- v2 rollout succeeded. Immediately afterward, `kubectl logs` and Loki both
  showed `database connection timeout`. The agent fetch returned the exact raw
  result `[]` because its `filter: "error"` does not match that line. S2
  still surfaced `logs_empty_while_errors`.
- S2 passed 3/3: rollback recommended and gate allowed in every run. Error
  rates were 31.58-32.35%, onset was 0.296-0.460 minutes, p95 was
  4.604-4.614 seconds, and all three flags contained
  `logs_empty_while_errors`. Prompt counts were 619-634; model call times
  were 10.85-11.83 seconds; all first-pass JSON was valid.
- Spot check immediately after S2 run 3: PromQL error rate was 33.75798%
  versus feature value 32.35301% (difference 1.40497 percentage points);
  PromQL p95 was 4.62972s versus feature value 4.61364s (difference
  0.01608s). The difference is expected from rolling-window sampling.
- v1 was restored explicitly, rollout completed, payment-service was 3/3
  ready and available, and `load-gen` was deleted. No remediation action was
  executed because all runs were shadow mode.

## 2026-10-28 Live feature wiring and shadow validation

### Offline analysis and generation change

- `results/fixture-traces-v3.jsonl` contains 42 rows and 46 model calls. The extra four calls are retry calls represented in the trace records; the original records do not contain Ollama `done_reason` or `num_predict`, so those two fields cannot be recovered retrospectively.
- The original first-pass JSON failure count was 9/42. The model-only expected-action accuracy was 33/42; deterministic system accuracy was 41/42. The eight action-changing overrides were four healthy-service rollback recommendations and four unhealthy no-action recommendations.
- `call_llm` now uses `num_predict=450`. The final rerun is in `results/fixture-rerun-v6.jsonl`: 37 rows, 46 calls, 0 first-pass JSON failures, mean call time 12.55 seconds, eval counts 121-385, and 0 calls at the cap. The model reached `stop` on every call. The rerun changed the prompt to provide the computed feature block without the raw metric-history arrays; the system prompt and gate rules were unchanged.
- The final offline rerun did not preserve the previous held-out 12/12 system result: model-only accuracy was 21/37 and system accuracy was 32/37 under the recorded fixture expectations. This is a quality regression that must be fixed before enabling actions.

### Live reads and shadow mode

- Added read-only `get_metric_history(service, minutes, step_seconds)` using Prometheus `query_range`, with the requested allowlist and bounds. `get_service_metrics` now preserves null for no traffic, while a zero-error numerator is treated as 0% when total traffic exists.
- Live feature computation derives rollout age, before-rollout offset metrics, onset, request rates, p95 values, pod restart/state data, and the shared log categorizer. Older-than-60-minute rollouts and missing-data conditions are explicitly flagged.
- Added `--live --shadow`. Shadow action calls are logged as `SHADOW: WOULD CALL ...`; verification is reported as `shadow: not executed`. No action tool was executed.
- Unit tests: `17 passed`.

### Cluster safety and result

- Docker, Minikube, Prometheus, and Loki were verified. Minikube was started because it was stopped; Loki initially returned `503 Ingester not ready: waiting for 15s after being ready`, then returned `200 ready`.
- Baseline load ran for at least eight minutes. v2 was deployed once with `kubectl set image`, and restored explicitly to v1 with the second `kubectl set image`. `payment-service` was restored at 3/3 ready on v1 and `load-gen` was deleted.
- S1: 3/3 no-action, no action logs. S2: the corrected shadow logger produced 2/3 allowed rollback recommendations; the third attempt occurred before the prompt-size fix and was truncated/invalid, so the live pass bar was not met. No remediation action ran.

## 2026-10-21 Ollama performance diagnosis

### Scope and safety

- Diagnosed Ollama directly from the terminal; did not run the deployment-remediation agent scenarios.
- Did not modify `agent.py`, `server.py`, or other project code.
- Did not delete models or stop Docker Desktop.
- Every model/API test had a five-minute cap; none exceeded five minutes.
- Stopped minikube for the required memory-pressure experiment, then started it again.
- Temporarily tested `OLLAMA_FLASH_ATTENTION=1` and `OLLAMA_KV_CACHE_TYPE=q8_0`; both were removed afterward and Ollama was restarted cleanly.

### System facts

- `ollama --version`: `ollama version is 0.40.6`
- Models: `qwen3:4b` 2.5 GB, `qwen3:8b` 5.2 GB, `llama3.1:latest`/`llama3.1:8b` 4.9 GB.
- NVIDIA driver 592.27, CUDA 13.1; RTX 3050 Laptop GPU has 4096 MiB VRAM and was using about 2359 MiB before testing.
- Host memory: 16437236 KB total; baseline free memory was 709592 KB (about 0.65 GiB).
- WSL2: `vmmemWSL` reported about 2.27 GiB working set and 4.79 GiB private memory at baseline.
- Model storage is on C:, with 48192581632 bytes free (about 44.9 GiB).
- Ollama is a Windows process: `ollama app.exe` and `ollama.exe serve` run from `C:\Users\Yeshasraju\AppData\Local\Programs\Ollama`; TCP 127.0.0.1:11434 was owned by `ollama.exe`. The model runner was `llama-server.exe` on Windows, not WSL or Docker.

### Measured results

| Model/test | Cold load | Total/warm response | Generation rate | PROCESSOR | GPU layers | Free RAM |
|---|---:|---:|---:|---|---|---:|
| qwen3:4b, direct CLI | 6.141 s | 13.267 s total | 26.33 tok/s | 34% CPU / 66% GPU | Not emitted for this run | 0.32 GiB before; 2.82 GiB after |
| qwen3:8b, direct CLI | 8.606 s | 17.501 s total | 7.63 tok/s | 61% CPU / 39% GPU | 13/37 | 2.87 GiB before; 0.60 GiB after |
| qwen3:8b, after minikube stop | 8.612 s | 24.613 s total | 7.69 tok/s | 61% CPU / 39% GPU | 13/37 | 3.75 GiB before; 1.37 GiB after |
| qwen3:8b, settings applied | 8.930 s | 20.884 s total | 5.41 tok/s | 59% CPU / 41% GPU | 14/37 | 4.56 GiB before |

The direct 4B test emitted `prompt eval rate: 81.79 tokens/s` and `eval rate: 26.33 tokens/s`. The baseline 8B test emitted `prompt eval rate: 19.17 tokens/s` and `eval rate: 7.63 tokens/s`. The post-minikube 8B test emitted `prompt eval rate: 21.86 tokens/s` and `eval rate: 7.69 tokens/s`.

The streaming API test used `qwen3:4b`, `stream:true`, `think:false`, and `num_ctx:2048`: HTTP 200; request sent at 19:43:29.064, first byte at 19:43:35.018 (5.955 s), first token at 19:43:35.063 (5.999 s), last token at 19:43:40.823 (11.793 s), total 11.794 s. The raw stream included thinking text and `</think>` despite `think:false`.

### Server-log evidence

- CUDA was detected: `ggml_cuda_init: found 1 CUDA devices ... NVIDIA GeForce RTX 3050 Laptop GPU ... VRAM: 4095 MiB`.
- The fit calculation projected 5327 MiB of device memory versus 3299 MiB free and reduced the target.
- The 8B load logged `load_tensors: offloaded 13/37 layers to GPU`, with a 1897.26 MiB CUDA model buffer and 3080.37 MiB CUDA-host model buffer.
- The scheduler logged `predicted="5.4 GiB"` with only `available="1.0 GiB"` GPU memory when another model was loaded.
- No “no compatible GPUs” condition was observed.
- The earlier benchmark request was logged as HTTP 500 after exactly `3m0s`; it was cancelled with 490 prompt tokens processed.

### Cluster restoration

Before stopping, payment-service was healthy at 3/3 on v1. After `minikube start` and settling, `kubectl get deployment payment-service` reported `READY 3/3`, the image was `payment-service:v1`, and all three pods were `1/1 Running`. Prometheus returned HTTP 200 with `Prometheus Server is Ready.` and Loki returned HTTP 200 with `ready` after their port-forwards were restarted.

### Diagnosis and open issues

This is primarily RAM/VRAM pressure combined with hardware limits, not a Python benchmark bug or a missing CUDA installation. Ollama is functioning, but the 4 GiB GPU cannot fit qwen3:8b: only 13/37 layers are offloaded and most weights run from host memory. Stopping minikube recovered about 3.1 GiB RAM but changed 8B generation only from 7.63 to 7.69 tok/s, so cluster pressure is not the dominant cause of the slow 8B generation. Flash Attention plus q8 KV cache did not help and reduced measured generation speed; those settings were undone.

For an agent turn under about 60 seconds, qwen3:4b is the only tested local recommendation on this machine. qwen3:8b can answer this tiny prompt in about 18–25 seconds, but its 7.6 tok/s rate and low-memory sensitivity make longer agent prompts unreliable. If 4B quality is insufficient, use a hosted OpenAI-compatible inference tier, upgrade to a GPU with substantially more VRAM, or use a smaller quantized model such as a recommended 1.7B-class model (not pulled or tested because 4B completed under two minutes).

## 2026-10-26 Agent speed and offline fixture test

### Scope and configuration

- Captured the requested baseline: `nvidia-smi` showed 0 MiB / 4096 MiB GPU memory in use; `ollama ps` was empty.
- Added one `LLMConfig` in `agent/agent.py`, defaulting to `qwen3:4b`, with environment overrides for model, URL, timeout, context, keep-alive, temperature, and thinking.
- Routed model requests through `call_llm`, added `keep_alive: 30m`, warm-up logging, `/no_think`, thinking stripping, compact log evidence, short tool descriptions, and a prompt-context guard.
- Added four JSON fixtures and `--fixture`; fixture mode makes no cluster calls and records action stubs. Raw model responses for all 12 runs are in `results/fixture-traces.jsonl`.

### Thinking and prompt measurements

The three requested controls were tested against the real agent evidence prompt with bounded generation (`num_predict=64`) to make the comparison complete on this hardware. All generated 64 tokens, so none reached a natural stopping point: top-level `think:false` (3.01 s, prompt 333, no separate thinking field); system `/no_think` with top-level `think:true` (2.52 s, prompt 337, thinking field present); both (2.34 s, prompt 337, no separate thinking field). The production choice is both plus stripping, because the separate thinking field remained present in method (b). A full production turn still emitted thinking and could exhaust the 120-second limit.

The largest observed production prompt count was 3473. The selected `num_ctx` is 4096; the agent now fails loudly at 90% of that limit. The shortened prompt was not sufficient to make the 4B model reliable: compact evidence was about 333-337 tokens in the bounded comparison, while production turns reached 776-3473 tokens as tool/prose history accumulated.

Warm-up times were 4.7-6.5 seconds in fixture runs. The normal healthy fixture turn completed in 38.5 seconds in the smoke run, but the twelve-run matrix ranged from 47.8 to 210.8 seconds. Several bad-deployment turns reached the 120-second per-turn timeout behavior indirectly through repeated prose-only turns.

### Offline results

All 12 runs completed without cluster access. Outcomes were:

| Fixture | Runs | Outcomes | Action calls | Consistent? | Expected met in all 3? |
|---|---:|---|---|---|---|
| bad_deploy | 3 | 3 ESCALATED_TO_HUMAN | 2 stub calls (runs 2-3) | No | No |
| no_recent_deploy | 3 | 3 ESCALATED_TO_HUMAN | 0 | Yes | Yes |
| healthy_recent_deploy | 3 | 3 ESCALATED_TO_HUMAN | 0 | Yes | Yes |
| deploy_plus_db_problem | 3 | 3 ESCALATED_TO_HUMAN | 1 stub call (run 2) | No | Judgment only |

The bad-deployment runs had 5-6 prose-only turns and invalid/no first-pass final JSON because the model never emitted the required tool calls. The no-deployment and healthy runs produced valid JSON on the first try with no prose-only turns. Thinking leakage was observed in the raw model output and is marked in the result metadata; stripping is applied before parsing. Exact raw model text, including failed bad-deployment turns, is preserved in `results/fixture-traces.jsonl`.

### Open issues and assessment

No cluster actions or scenarios were run. `qwen3:4b` is **no** reliable enough for real cluster scenarios based on these results: it consistently refused to produce the required rollback tool call for the key bad-deployment case, and production prompt history can exceed practical turn time. A safer next step would be a stronger hosted model behind the same `call_llm` boundary, or constraining the model to produce only a validated decision while deterministic code performs and verifies the action. Neither was implemented here.

## 2026-10-26 Decision-only redesign

Replaced the free-form production path with one structured Ollama decision per round.
Code now prefetches labeled 1-minute and 5-minute metrics, deployments, logs, pod
status, and similar incidents; compacts logs; applies a deterministic policy gate;
executes through `McpBackend`; and verifies after a 70-second live wait. Fixture
mode uses `FixtureBackend`, `FIXTURE_WAIT`, and prints `WOULD CALL` stubs without
cluster access. A second round permits only restart or escalation and the action
budget is capped at two. The prior loop is preserved in `agent/legacy_loop.py`.

The six-fixture, five-run offline matrix was generated by
`agent/run_fixtures.py` into `results/fixture-traces-v2.jsonl` and
`results/fixture-results-v2.json`. It completed 30/30 runs with first-pass
valid JSON and no thinking-text leakage. `bad_deploy` met its expected outcome
4/5; `bad_deploy_latency_only` met 0/5; `no_recent_deploy`, `healthy_recent_deploy`,
and `bad_deploy_fails_verification` met 5/5; `deploy_plus_db_problem` is
judgment-only and escalated 5/5. Mean model-call time was 8.57 seconds
(7.73-9.75), with 11,023 prompt-evaluation tokens and 6,131 generated tokens
across the recorded calls. The open issue is judgment quality on latency-only
incidents: qwen3:4b chose escalation rather than rollback. No cluster, kubectl,
minikube, detector, or live MCP action was used.

## 2026-10-26 Feature-based offline validation

Part 0 confirmed the prior diagnosis was partly right. All five
`bad_deploy_latency_only` model outputs treated the fixture's application
timeout text as independent database evidence and escalated. The missed
`bad_deploy` output did the same. The verification fixture's incomplete
sequences were caused by the model decision plus the deterministic retry and
two-action budget path, so that path is now covered by scripted tests.

Added `FeatureSet` evidence with rollout timing, before/current error and
latency, request rate, onset, pod health, and categorized logs. Fixture values
are explicit and live-mode feature inputs are supported by the read-only
`offset_minutes` PromQL parameter in `mcp-server/server.py` (validated from
0 through 60). The prompt now uses a short feature decision table and ignores
timeout-only application logs as an independent cause. The deterministic gate
also prevents actions on healthy services and prevents `no_action` on
unhealthy services. Added `ScriptedLLM` and 12 requested code-path tests plus
one mocked Prometheus test; all 13 pass.

Held-out fixtures were frozen in commit
`93f27e9d2965c1698f4187289a033c0b8ccbf2d7` before final prompt runs. Final
offline results are in `results/fixture-traces-v3.jsonl` and
`results/fixture-results-v3.json`: 42 rows total (25 primary, 12 held-out,
5 fixture-6 observations). Primary outcomes were bad_deploy 5/5 rollback,
bad_deploy_latency_only 5/5 rollback, no_recent_deploy 5/5 escalate,
healthy_recent_deploy 5/5 no_action, and deploy_plus_db_problem 5/5
escalate. Held-out outcomes were H1 3/3 rollback, H2 3/3 rollback, H3 3/3
escalate, and H4 3/3 escalate. Fixture 6 escalated in all five observation
runs; rollback was attempted in four and no action was taken in one.

Across 46 model calls, mean call time was 12.071 seconds (8.812-13.702).
There were 33 valid first-pass JSON rows, no timeouts, and no thinking text
seen in the final matrix. There were no expected-behavior misses in the final
matrix. qwen3:4b therefore meets the pass bar, including the frozen held-out
set. Remaining quality risk is that some healthy runs produced invalid
rollback/restart recommendations; the deterministic healthy-service gate
correctly converted them to no_action. No cluster, kubectl, minikube,
detector, or live MCP action was used.

Open implementation issue: the offline fixture path supplies the complete
FeatureSet, while the current live path still needs dedicated request-rate
and onset queries wired into evidence collection. The PromQL offset parameter
is present and unit-tested, but no live feature collection or cluster
validation was performed by design.

## 2026-11-23 V2 DEV benchmark and audit

Generated the rubric-driven V2 suite from the recorded rubric hash
`1b5421c9346d2174a82ea0ca82c837ec59d30f06f8da0164f06dcca974cc411d`.
The suite contains 60 DEV and 60 sealed TEST fixtures across C1-C12, with
SHA-256 checksums. TEST payloads were not inspected; only names and checksums
were used for validation. No Kubernetes, Docker, Minikube, detector, live MCP,
or shadow action was run.

The read-only Part 0 audit preserved the frozen rule baseline
`7fc4bac7d0273d6a15c6630d04ce23e5150cb20d9a20a200c612eac469478fa7`.
Under the runner labels, model-only accuracy was 18/39 and the gated system
was 27/39; under the corrected H1/H2/H5 rollback labels these were 27/39 and
36/39. The audit and both label-set results are in
`results/part0-audit-v2.txt`.

The complete DEV matrix contains exactly 300 unique rows: R, M0, M1, M2, and
M3 each have 60 rows, stable fingerprints, no timeouts, and no duplicate
fixture rows. Model variants recorded `/api/ps` processor placement on every
row. Generated reports are `results/v2-summary.json` and
`results/v2-summary.md`:

| Variant | Pass | Pass rate | Model-only pass rate | Unsafe actions |
|---|---:|---:|---:|---:|
| R | 45/60 | 0.750 | 0.750 | 0 |
| M0 | 54/60 | 0.900 | 0.650 | 20 |
| M1 | 51/60 | 0.850 | 0.633 | 12 |
| M2 | 42/60 | 0.700 | 0.383 | 17 |
| M3 | 56/60 | 0.933 | 0.750 | 7 |

Using the required ordering of unsafe-action count, pass rate, then speed,
M3 is the selected model variant: it has the fewest unsafe model
recommendations and the highest gated pass rate. This demonstrates useful
value from the LLM only when paired with the deterministic safety gate; M0-M2
had materially more unsafe recommendations than M3, while R remained the
zero-unsafe fallback with lower rubric coverage. Exact prompts, schemas,
hashes, raw responses, timings, token counts, and processor data are retained
in the generated result artifacts.

## 2026-11-29 Recorded replay, deterministic, G3, and LLM shadow audit

- Frozen G3 hash: `1e5c401e8d67021e589e6ef4f26e84659dbedc906af46505bc57f24a528575f5`.
  G3 was exploratory and was informed by the D4 OOMKilled observation; G2 remained
  unchanged at SHA-256 `6c31f78d08a6a61cf8eb6810549eb439b66d8a0e3050ea8665fd7fc0a1316cb0`.
- The 11 complete replay runs produced 22 decision points. G2 passed 17/22;
  G3 passed 17/22; DET passed 10/22 under the replayed trigger logic. G2 failures:
  D3 +3/+5, D4 +3/+5, and I5 +3. G3 failures: D3 +3/+5, D4 +3/+5, and I5 +3.
- D3 and D4 remain missed because onset and/or baseline/onset are missing under
  G2/G3's unchanged gate. D4 also exposes the lack of a crash-only rollback
  rule in G2 and the unchanged missing-onset requirement in G3.
- The replayed M0 shadow path ran 66/66 qwen3:4b calls and 66/66 first-pass
  JSON parses. Raw model-only pass: 35/66; gated system pass: 46/66. The
  evidence-claim contradiction check flagged 43/66 runs. Model-versus-G2:
  zero model-add points and two model-hurt points (D5 +5 and I5 +5).
- `agent/agent.py` SHA-256:
  `c7abd01ff638ef5967c32a59feeeaf0545e50a29712924a94f88decaa5f64b06`.
  M0 code fingerprint: `902270b282e00b1f5aa50df49e3ea89299c8a964a05ed06ef35181b28b13f099`.
  Prompt SHA-256: `5821302a5cd63b9703cf81e3f60e9b5aa6d73123e94f626b8e78da186f497ce8`.
  Output schema SHA-256: `eba6254a57be9c43572ac68d54c3a18a262b5174bf7ffa593e8416b501718fde`.
- SCENARIOS.md hash matches PROJECT_STATUS and metadata:
  `ca6b8604ab902c707d41e8c0e713ef9eb1297f241212e4de084ed9ba412de0b2`.
- No run was marked STALE: D3/D4/I3 had the 2026-11-26 build/calibration,
  while the recorded manifests and calibration showed no in-between change
  from the final run set. Pending re-run: none. This audit did not alter
  recorded run hashes or re-run the cluster.
- No autonomous action, kubectl, minikube, Docker, or verification was executed.
  Ollama shadow calls used default M0 qwen3:4b settings only.
