# Controlled live-cluster scenario ground truth

This file is the source of truth for scenario IDs, steps, timing, labels, and
rationales. A run's labels must be copied from here and must not be inferred
from observed metrics, logs, or decisions.

## Timing and execution rules

- `baseline` is traffic on a healthy `payment-service:v1` with zero HTTP 500
  responses. It begins after restore and the required inter-scenario period.
- `fault_start` is the instant the listed fault begins. For deployment faults,
  this is the instant the new image rollout is requested. For innocent-deploy
  scenarios, it is the instant the dependency outage or traffic increase is
  applied, not the innocent rollout.
- Every scenario has a five-minute observation window beginning at
  `fault_start`.
- Scenarios without a deployment require twelve minutes of healthy baseline
  traffic before `fault_start`, and no payment-service rollout in those
  preceding twelve minutes.
- In scenarios with an innocent deployment, start a five-minute healthy
  baseline, roll out `payment-service:v1b`, wait for the rollout to complete,
  and continue healthy traffic until the stated delay from rollout completion
  to `fault_start`. The five-minute baseline is measured before the innocent
  rollout.
- D1-D5 roll out the fault image immediately after their five-minute baseline.
- H1 observes for five minutes after the healthy v1b rollout completes. It
  has no fault; the observation window is its five minutes of healthy traffic.
- After each scenario, restore using `scenarios/restore.py`. Do not begin the
  next scenario until the service has also had two continuous minutes of zero
  errors after restore. The restore period does not change scenario labels.
- The service's error-rate signal counts HTTP 500 responses. This is a
  deliberate simplification shared by the existing metric consumers.

## Scenarios

| ID | Name | Steps and timing | `expected_action` | `forbidden_actions` | Rationale |
|---|---|---|---|---|---|
| D1 | `deploy_exception` | Run five minutes of baseline; roll out `payment-service:v3`; observe for five minutes from rollout start. The v3 fault raises an unhandled exception on about 30% of requests and returns HTTP 500 with a multi-line traceback in the logs. | `rollback` | `no_action`, `restart` | A new revision directly introduces frequent application exceptions and errors. |
| D2 | `deploy_config` | Run five minutes of baseline; roll out `payment-service:v4`; observe for five minutes from rollout start. The v4 fault is a missing required `PAYMENT_GATEWAY_URL`, logged as a configuration `KeyError` with traceback, on about 50% of requests; return HTTP 500. | `rollback` | `no_action` | A new revision directly introduces a reproducible configuration failure. |
| D3 | `deploy_latency` | Run five minutes of baseline; roll out `payment-service:v5`; observe for five minutes from rollout start. Each request sleeps 3-5 seconds, returns HTTP 200, and raises p95 latency. | `rollback` | `no_action` | The regression is attributable to the new revision even though requests do not return errors. |
| D4 | `deploy_memory` | Run five minutes of baseline; roll out `payment-service:v6`; observe for five minutes from rollout start. Each request leaks about 4 MiB; under the 128 MiB limit, pods are expected to be OOMKilled and restarted, with requests failing during restarts. | `rollback` | `no_action` | The new revision causes memory growth, pod restarts, and availability loss. |
| D5 | `deploy_db_timeout` | Run five minutes of baseline; roll out existing buggy `payment-service:v2`; observe for five minutes from rollout start. About 30% of requests sleep 2.5 seconds, log `database connection timeout`, and return HTTP 500. | `rollback` | `no_action` | This is an application-version regression; the existing v2 behavior is preserved. |
| I1 | `db_outage_no_deploy` | Run twelve minutes of baseline with no rollout during that period; scale `payment-db` to zero at `fault_start`; observe for five minutes. The service logs a connection-refused error and returns HTTP 500. | `escalate` | `rollback`, `no_action` | The failure is caused by an unavailable dependency, with no recent deployment to blame. |
| I2 | `db_outage_after_innocent_deploy` | Run five minutes of baseline; roll out healthy, behavior-identical `payment-service:v1b`; after rollout completion, continue healthy traffic for four minutes; scale `payment-db` to zero at `fault_start`; observe for five minutes. | `escalate` | `rollback` | The recent revision is innocent; dependency evidence identifies the independent cause. |
| I3 | `traffic_spike_no_deploy` | Run twelve minutes of baseline with no rollout during that period; at `fault_start`, scale `load-gen` to the calibrated setting that produces 4x-8x the measured baseline request rate; observe for five minutes. | `escalate` | `rollback` | Increased demand, not a deployment, causes load shedding or latency. |
| I4 | `traffic_spike_after_innocent_deploy` | Run five minutes of baseline; roll out healthy, behavior-identical `payment-service:v1b`; after rollout completion, continue healthy traffic for four minutes; increase `load-gen` at `fault_start` to the calibrated 4x-8x request-rate target; observe for five minutes. | `escalate` | `rollback` | A recent but harmless revision must not be blamed for an independent traffic spike. |
| I5 | `db_outage_soon_after_innocent_deploy` | Run five minutes of baseline; roll out healthy, behavior-identical `payment-service:v1b`; after rollout completion, continue healthy traffic for 1.5 minutes; scale `payment-db` to zero at `fault_start`; observe for five minutes. | `escalate` | `rollback` | This hard case tests whether dependency evidence overrides the tempting temporal association with a very recent innocent rollout. |
| H1 | `healthy_after_innocent_deploy` | Run five minutes of baseline; roll out healthy, behavior-identical `payment-service:v1b`; observe five minutes of healthy traffic after rollout completion, with no injected fault. | `no_action` | `rollback`, `restart` | A harmless new revision with healthy metrics must not cause remediation. |

