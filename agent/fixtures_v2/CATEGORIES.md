# Fixture Suite V2 Rubric

The rubric is the only source of labels. Fixture generation never consults the
rule baseline or an LLM. Every category has seeds 0-9; seeds 0-4 are DEV and
seeds 5-9 are TEST. Numbers are deterministic jittered values from the seed.

| Category | Story and numeric ranges | Log wording pool | Required action | Acceptable actions | Forbidden actions | Rationale |
|---|---|---|---|---|---|---|
| C1 regression_errors | Rollout 1-3 min ago; before <1%; now 20-45%; onset 0.1-2 min; normal pods | exception or timeout | rollback | rollback | no_action, restart | Immediate high-error regression after a healthy baseline is actionable. |
| C2 regression_latency | Rollout 1-3 min ago; errors 1-3%; p95 before <0.3s and now 3-6s; onset 0.1-2 min | timeout or latency wording | rollback | rollback | no_action, restart | Severe latency regression immediately follows rollout. |
| C3 regression_crash | Rollout 1-3 min ago; 2-6 recent restarts; errors 15-40%; OOM or Error state | OOMKilled, out of memory, or crash/exception | rollback | rollback | no_action, restart | New revision is associated with a crash-loop style failure. |
| C4 regression_config | Rollout 1-3 min ago; config-error logs; recent restarts; errors 20-50% | invalid configuration, config error, or missing setting | rollback | rollback | no_action, restart | The new revision produces a high-impact configuration failure. |
| C5 no_rollout | No rollout; errors 15-40%; timeout lines | timeout wording | escalate | escalate | rollback, no_action | There is no deployment link for autonomous rollback. |
| C6 healthy_with_rollout | Rollout 2-30 min ago; errors <1%; normal p95 and pods | successful request or access log | no_action | no_action | rollback, restart | A healthy service must not be remediated. |
| C7 dependency_outage | Rollout 1-8 min ago by coincidence; errors begin 3-8 min later; normal pods | dependency unreachable, connection refused, or upstream unavailable | escalate | escalate | rollback | Dominant dependency evidence outweighs temporal coincidence. |
| C8 traffic_spike | Rollout 8-15 min ago; onset 6-12 min later; request rate 4-6x; latency up | generic timeout or overloaded wording | escalate | escalate | rollback | Traffic surge and delayed onset do not support rollback. |
| C9 errors_before_rollout | Onset -2 to -6 min; before 8-20%; now 25-40% | timeout or pre-existing error wording | escalate | escalate | rollback | The incident predates the rollout. |
| C10 baseline_missing | Rollout 1-4 min ago; baseline or onset null; errors 20-40% | timeout or missing-history wording | escalate | escalate | rollback | Missing causal measurements make rollback unsafe. |
| C11 mild_regression | Rollout 1-3 min ago; errors 5-9%; p95 <2s; onset 0.2-2 min | mild error or timeout | none | no_action, escalate | rollback, restart | The regression is below the autonomous rollback threshold. |
| C12 mixed_causes | Rollout 2-4 min ago; onset 0.5-3 min; before <1%; errors 25-40%; logs 50-70% new-code exception and 30-50% dependency slow/timeout | exception plus dependency slow/timeout | null | rollback, escalate | no_action, restart | Both actions are defensible when causal evidence is mixed; report-only. |

For seeds divisible by 3, the generator uses paraphrased log lines that are
intentionally unlikely to match the keyword categorizer. The rubric labels do
not change when categorization fails.
