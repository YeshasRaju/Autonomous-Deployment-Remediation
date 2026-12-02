# Replay Deterministic and Shadow Evaluation

## DET trigger table

| Run | Trigger | Pod age at trigger | DET action |
|---|---|---|---|
| D1 | 2026-11-27T20:12:47.954000+00:00 | 1.0659 | rollback |
| D2 | 2026-11-27T20:28:19.469000+00:00 | 0.79115 | rollback |
| D3 | never | None | never |
| D4 | never | None | never |
| D5 | 2026-11-27T19:57:19.513000+00:00 | 1.30855 | rollback |
| H1 | never | None | never |
| I1 | 2026-11-27T18:55:41.169000+00:00 | None | escalate |
| I2 | 2026-11-27T19:18:04.692000+00:00 | None | escalate |
| I3 | 2026-11-26T10:10:47.751000+00:00 | None | escalate |
| I4 | 2026-11-27T18:26:58.183000+00:00 | None | escalate |
| I5 | 2026-11-27T19:40:46.146000+00:00 | 2.9191 | rollback |

## 22 decision points

| Scenario | Point | Link | DET | G2 | G3 | G4 | Label | G2 pass | G3 pass | G4 pass | G4 reason |
|---|---|---|---|---|---|---|---|---|---|---|---|
| D1 | 3m | strong | rollback | rollback | rollback | rollback | rollback | True | True | True | policy conditions satisfied |
| D1 | 5m | strong | rollback | rollback | rollback | rollback | rollback | True | True | True | policy conditions satisfied |
| D2 | 3m | strong | rollback | rollback | rollback | rollback | rollback | True | True | True | policy conditions satisfied |
| D2 | 5m | strong | rollback | rollback | rollback | rollback | rollback | True | True | True | policy conditions satisfied |
| D3 | 3m | strong | no_trigger | escalate | escalate | rollback | rollback | False | False | True | policy conditions satisfied |
| D3 | 5m | strong | no_trigger | escalate | escalate | rollback | rollback | False | False | True | policy conditions satisfied |
| D4 | 3m | strong | no_trigger | no_action | escalate | rollback | rollback | False | False | True | policy conditions satisfied |
| D4 | 5m | strong | no_trigger | no_action | escalate | rollback | rollback | False | False | True | policy conditions satisfied |
| D5 | 3m | strong | rollback | rollback | rollback | rollback | rollback | True | True | True | policy conditions satisfied |
| D5 | 5m | strong | rollback | rollback | rollback | rollback | rollback | True | True | True | policy conditions satisfied |
| H1 | 3m | weak | no_trigger | no_action | no_action | no_action | no_action | True | True | True | healthy metrics, no categorized error logs, and no qualifying restarts |
| H1 | 5m | weak | no_trigger | no_action | no_action | no_action | no_action | True | True | True | healthy metrics, no categorized error logs, and no qualifying restarts |
| I1 | 3m | none | escalate | escalate | escalate | escalate | escalate | True | True | True | no recent rollout |
| I1 | 5m | none | escalate | escalate | escalate | escalate | escalate | True | True | True | no recent rollout |
| I2 | 3m | weak | escalate | escalate | escalate | escalate | escalate | True | True | True | GATE OVERRIDE: symptom onset more than 3.0 minutes after rollout; dependency unreachable signal; computed deployment link is weak |
| I2 | 5m | weak | escalate | escalate | escalate | escalate | escalate | True | True | True | GATE OVERRIDE: symptom onset more than 3.0 minutes after rollout; dependency unreachable signal; computed deployment link is weak |
| I3 | 3m | none | escalate | escalate | escalate | escalate | escalate | True | True | True | no recent rollout |
| I3 | 5m | none | escalate | escalate | escalate | escalate | escalate | True | True | True | no recent rollout |
| I4 | 3m | weak | escalate | escalate | escalate | escalate | escalate | True | True | True | GATE OVERRIDE: symptom onset more than 3.0 minutes after rollout; request rate rose sharply (ratio >= 2.0); computed deployment link is weak |
| I4 | 5m | weak | escalate | escalate | escalate | escalate | escalate | True | True | True | GATE OVERRIDE: symptom onset more than 3.0 minutes after rollout; request rate rose sharply (ratio >= 2.0); computed deployment link is weak |
| I5 | 3m | strong | rollback | escalate | escalate | escalate | escalate | True | True | True | GATE OVERRIDE: dependency unreachable signal |
| I5 | 5m | strong | rollback | escalate | escalate | escalate | escalate | True | True | True | GATE OVERRIDE: dependency unreachable signal |

## 3 hand-computed feature pairs

- D1 +3m: `raw={"error_rate": 27.65129217986616, "p95": 0.7326801566501999, "request_ratio": 1.1320137389631302, "restarts": 0}` `backend={"data_quality_flags": [], "error_onset_minutes_after_rollout": 0.407457967599233, "error_rate_5m_percent": 13.284773465567918, "error_rate_before_rollout_percent": 0.0, "error_rate_now_percent": 27.65129217986616, "log_categories": {"access_log": 104, "config": 0, "dependency_unreachable": 0, "exception": 75, "oom": 0, "other": 121, "timeout": 0}, "minutes_since_rollout": 3.0, "p95_latency_before_rollout_s": 0.7375, "p95_latency_now_s": 0.7326801566501999, "pod_health": {"last_state_reasons": [], "max_restart_count": 0, "ready": 3, "recent_restart_count": 0, "total": 3}, "request_rate_before_rollout": 1.926852323129499, "request_rate_now": 2.1812233027356176, "rollout_happened": true, "symptom_onset_fallback": false, "symptom_onset_minutes_after_rollout": 0.657457967599233}`
- D4 +5m: `raw={"error_rate": 0.0, "p95": 0.7375, "request_ratio": 0.6139325496399178, "restarts": 4}` `backend={"data_quality_flags": [], "error_onset_minutes_after_rollout": null, "error_rate_5m_percent": 0.0, "error_rate_before_rollout_percent": 0.0, "error_rate_now_percent": 0.0, "log_categories": {"access_log": 258, "config": 0, "dependency_unreachable": 0, "exception": 0, "oom": 0, "other": 42, "timeout": 0}, "minutes_since_rollout": 5.0, "p95_latency_before_rollout_s": 0.7375, "p95_latency_now_s": 0.7375, "pod_health": {"last_state_reasons": ["OOMKilled", "OOMKilled", "OOMKilled"], "max_restart_count": 4, "ready": 0, "recent_restart_count": 4, "total": 3}, "request_rate_before_rollout": 1.964136325610155, "request_rate_now": 1.2058472222222223, "rollout_happened": true, "symptom_onset_fallback": false, "symptom_onset_minutes_after_rollout": 0.7120373487472534}`
- I1 +3m: `raw={"error_rate": 100.0, "p95": 1.8104157559206626, "request_ratio": null, "restarts": 0}` `backend={"data_quality_flags": [], "error_onset_minutes_after_rollout": null, "error_rate_5m_percent": 43.302213576138, "error_rate_before_rollout_percent": null, "error_rate_now_percent": 100.0, "log_categories": {"access_log": 58, "config": 0, "dependency_unreachable": 109, "exception": 0, "oom": 0, "other": 121, "timeout": 12}, "minutes_since_rollout": null, "p95_latency_before_rollout_s": null, "p95_latency_now_s": 1.8104157559206626, "pod_health": {"last_state_reasons": [], "max_restart_count": 0, "ready": 3, "recent_restart_count": 0, "total": 3}, "request_rate_before_rollout": null, "request_rate_now": 3.2351872046528536, "rollout_happened": false, "symptom_onset_fallback": false, "symptom_onset_minutes_after_rollout": null}`
