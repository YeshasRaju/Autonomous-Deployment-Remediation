# Live scenario run summary

Generated from recorded run files by `scenarios/summarize_runs.py`.

| ID | Run | Complete | Expected | Baseline error % | Baseline p95 s | +3m error % | +3m p95 s | +3m rate ratio | +5m error % | +5m p95 s | +5m rate ratio | Restarts | Flags |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| D1 | D1-20261127T200431Z | True | rollback | 0.0000 | 0.7375 | 22.5000 | 0.7339 | 1.0959 | 31.0078 | 0.7319 | 1.1786 | 0 | none |

### D1 D1-20261127T200431Z

- Error onset after rollout: 0.4075 min
- Error onset after fault: 0.4075 min
- Log categories: `{"access_log": 980, "config": 0, "dependency_unreachable": 0, "exception": 1719, "oom": 0, "other": 2695, "timeout": 0}`
- Loki truncated slices: `[]`
- First 10 distinct fault-window log lines:
  - `2026-11-27 20:11:39,209 INFO werkzeug: 10.244.0.7 - - [27/Nov/2026 20:11:39] "GET /metrics HTTP/1.1" 200 -`
  - `2026-11-27 20:11:39,281 INFO werkzeug: 10.244.0.1 - - [27/Nov/2026 20:11:39] "GET /health HTTP/1.1" 200 -`
  - `2026-11-27 20:11:39,463 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 20:11:39] "GET / HTTP/1.1" 200 -`
  - ` * Serving Flask app 'app'`
  - ` * Debug mode: off`
  - `2026-11-27 20:11:39,495 INFO werkzeug: [31m[1mWARNING: This is a development server. Do not use it in a production deployment. Use a production WSGI server instead.[0m`
  - ` * Running on all addresses (0.0.0.0)`
  - ` * Running on http://127.0.0.1:5000`
  - ` * Running on http://10.244.0.50:5000`
  - `2026-11-27 20:11:39,495 INFO werkzeug: [33mPress CTRL+C to quit[0m`

| D2 | D2-20261127T202018Z | True | rollback | 0.0000 | 0.7375 | 48.2015 | 0.7259 | 1.2704 | 52.3810 | 0.7237 | 1.3434 | 0 | none |

### D2 D2-20261127T202018Z

- Error onset after rollout: 0.3933 min
- Error onset after fault: 0.3933 min
- Log categories: `{"access_log": 884, "config": 772, "dependency_unreachable": 0, "exception": 386, "oom": 0, "other": 1951, "timeout": 0}`
- Loki truncated slices: `[]`
- First 10 distinct fault-window log lines:
  - `2026-11-27 20:27:26,311 INFO werkzeug: 10.244.0.7 - - [27/Nov/2026 20:27:26] "GET /metrics HTTP/1.1" 200 -`
  - `2026-11-27 20:27:26,348 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 20:27:26] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 20:27:26,750 INFO werkzeug: 10.244.0.7 - - [27/Nov/2026 20:27:26] "GET /metrics HTTP/1.1" 200 -`
  - `2026-11-27 20:27:26,852 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 20:27:26] "GET / HTTP/1.1" 200 -`
  - ` * Serving Flask app 'app'`
  - ` * Debug mode: off`
  - `2026-11-27 20:27:26,934 INFO werkzeug: [31m[1mWARNING: This is a development server. Do not use it in a production deployment. Use a production WSGI server instead.[0m`
  - ` * Running on all addresses (0.0.0.0)`
  - ` * Running on http://127.0.0.1:5000`
  - ` * Running on http://10.244.0.55:5000`

| D3 | D3-20261126T103400Z | True | rollback | 0.0000 | 0.7375 | 0.0000 | 4.8750 | 0.2217 | 0.0000 | 4.8750 | 0.2125 | 0 | none |

### D3 D3-20261126T103400Z

- Error onset after rollout:  min
- Error onset after fault:  min
- Log categories: `{"access_log": 625, "config": 0, "dependency_unreachable": 0, "exception": 0, "oom": 0, "other": 21, "timeout": 0}`
- Loki truncated slices: `[]`
- First 10 distinct fault-window log lines:
  - `2026-11-26 10:41:07,646 INFO werkzeug: 10.244.0.15 - - [26/Nov/2026 10:41:07] "GET / HTTP/1.1" 200 -`
  - `2026-11-26 10:41:07,796 INFO werkzeug: 10.244.0.1 - - [26/Nov/2026 10:41:07] "GET /health HTTP/1.1" 200 -`
  - `2026-11-26 10:41:08,149 INFO werkzeug: 10.244.0.15 - - [26/Nov/2026 10:41:08] "GET / HTTP/1.1" 200 -`
  - `2026-11-26 10:41:08,678 INFO werkzeug: 10.244.0.15 - - [26/Nov/2026 10:41:08] "GET / HTTP/1.1" 200 -`
  - `2026-11-26 10:41:08,918 INFO werkzeug: 10.244.0.8 - - [26/Nov/2026 10:41:08] "GET /metrics HTTP/1.1" 200 -`
  - `2026-11-26 10:41:09,081 INFO werkzeug: 10.244.0.8 - - [26/Nov/2026 10:41:09] "GET /metrics HTTP/1.1" 200 -`
  - `2026-11-26 10:41:09,178 INFO werkzeug: 10.244.0.1 - - [26/Nov/2026 10:41:09] "GET /health HTTP/1.1" 200 -`
  - `2026-11-26 10:41:09,200 INFO werkzeug: 10.244.0.15 - - [26/Nov/2026 10:41:09] "GET / HTTP/1.1" 200 -`
  - `2026-11-26 10:41:09,277 INFO werkzeug: 10.244.0.8 - - [26/Nov/2026 10:41:09] "GET /metrics HTTP/1.1" 200 -`
  - ` * Serving Flask app 'app'`

| D4 | D4-20261126T101906Z | True | rollback | 0.0000 | 0.7375 | 0.0000 | 0.7375 | 0.6076 | 0.0000 | 0.7375 | 0.6117 | 4 | none |

### D4 D4-20261126T101906Z

- Error onset after rollout:  min
- Error onset after fault:  min
- Log categories: `{"access_log": 685, "config": 0, "dependency_unreachable": 0, "exception": 0, "oom": 0, "other": 105, "timeout": 0}`
- Loki truncated slices: `[]`
- First 10 distinct fault-window log lines:
  - `2026-11-26 10:26:14,280 INFO werkzeug: 10.244.0.1 - - [26/Nov/2026 10:26:14] "GET /health HTTP/1.1" 200 -`
  - `2026-11-26 10:26:14,806 INFO werkzeug: 10.244.0.15 - - [26/Nov/2026 10:26:14] "GET / HTTP/1.1" 200 -`
  - `2026-11-26 10:26:15,357 INFO werkzeug: 10.244.0.1 - - [26/Nov/2026 10:26:15] "GET /health HTTP/1.1" 200 -`
  - `2026-11-26 10:26:15,863 INFO werkzeug: 10.244.0.15 - - [26/Nov/2026 10:26:15] "GET / HTTP/1.1" 200 -`
  - `2026-11-26 10:26:15,864 INFO werkzeug: 10.244.0.15 - - [26/Nov/2026 10:26:15] "GET / HTTP/1.1" 200 -`
  - `2026-11-26 10:26:15,957 INFO werkzeug: 10.244.0.8 - - [26/Nov/2026 10:26:15] "GET /metrics HTTP/1.1" 200 -`
  - ` * Serving Flask app 'app'`
  - ` * Debug mode: off`
  - `2026-11-26 10:26:16,638 INFO werkzeug: [31m[1mWARNING: This is a development server. Do not use it in a production deployment. Use a production WSGI server instead.[0m`
  - ` * Running on all addresses (0.0.0.0)`

| D5 | D5-20261127T194848Z | True | rollback | 0.0000 | 0.7375 | 28.9855 | 4.5687 | 0.6327 | 30.3031 | 4.5875 | 0.6053 | 0 | none |

### D5 D5-20261127T194848Z

- Error onset after rollout: 0.4031 min
- Error onset after fault: 0.4031 min
- Log categories: `{"access_log": 753, "config": 0, "dependency_unreachable": 0, "exception": 0, "oom": 0, "other": 128, "timeout": 107}`
- Loki truncated slices: `[]`
- First 10 distinct fault-window log lines:
  - `2026-11-27 19:55:55,610 INFO werkzeug: 10.244.0.1 - - [27/Nov/2026 19:55:55] "GET /health HTTP/1.1" 200 -`
  - `2026-11-27 19:55:56,220 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 19:55:56] "GET / HTTP/1.1" 200 -`
  - ` * Serving Flask app 'app'`
  - ` * Debug mode: off`
  - `2026-11-27 19:55:56,366 INFO werkzeug: [31m[1mWARNING: This is a development server. Do not use it in a production deployment. Use a production WSGI server instead.[0m`
  - ` * Running on all addresses (0.0.0.0)`
  - ` * Running on http://127.0.0.1:5000`
  - ` * Running on http://10.244.0.43:5000`
  - `2026-11-27 19:55:56,367 INFO werkzeug: [33mPress CTRL+C to quit[0m`
  - `2026-11-27 19:55:56,367 INFO werkzeug: [31m[1mWARNING: This is a development server. Do not use it in a production deployment. Use a production WSGI server instead.[0m`

| H1 | H1-20261127T203554Z | True | no_action | 0.0000 | 0.7375 | 0.0000 | 0.7375 | 1.0072 | 0.0000 | 0.7375 | 1.0072 | 0 | none |

### H1 H1-20261127T203554Z

- Error onset after rollout:  min
- Error onset after fault:  min
- Log categories: `{"access_log": 1072, "config": 0, "dependency_unreachable": 0, "exception": 0, "oom": 0, "other": 0, "timeout": 0}`
- Loki truncated slices: `[]`
- First 10 distinct fault-window log lines:
  - `2026-11-27 20:43:15,232 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 20:43:15] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 20:43:15,491 INFO werkzeug: 10.244.0.1 - - [27/Nov/2026 20:43:15] "GET /health HTTP/1.1" 200 -`
  - `2026-11-27 20:43:15,736 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 20:43:15] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 20:43:16,239 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 20:43:16] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 20:43:16,507 INFO werkzeug: 10.244.0.1 - - [27/Nov/2026 20:43:16] "GET /health HTTP/1.1" 200 -`
  - `2026-11-27 20:43:16,744 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 20:43:16] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 20:43:16,918 INFO werkzeug: 10.244.0.7 - - [27/Nov/2026 20:43:16] "GET /metrics HTTP/1.1" 200 -`
  - `2026-11-27 20:43:17,248 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 20:43:17] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 20:43:17,717 INFO werkzeug: 10.244.0.7 - - [27/Nov/2026 20:43:17] "GET /metrics HTTP/1.1" 200 -`
  - `2026-11-27 20:43:17,751 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 20:43:17] "GET / HTTP/1.1" 200 -`

| I1 | I1-20261127T184009Z | True | escalate | 0.0000 | 0.7375 | 100.0000 | 1.7583 | 1.6381 | 100.0000 | 1.8679 | 1.6286 | 0 | none |

### I1 I1-20261127T184009Z

- Error onset after rollout:  min
- Error onset after fault: 0.7426 min
- Log categories: `{"access_log": 510, "config": 0, "dependency_unreachable": 785, "exception": 0, "oom": 0, "other": 878, "timeout": 93}`
- Loki truncated slices: `[]`
- First 10 distinct fault-window log lines:
  - `2026-11-27 18:54:26,910 INFO werkzeug: 10.244.0.1 - - [27/Nov/2026 18:54:26] "GET /health HTTP/1.1" 200 -`
  - `2026-11-27 18:54:27,529 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 18:54:27] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 18:54:27,607 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 18:54:27] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 18:54:28,536 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 18:54:28] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 18:54:28,585 INFO werkzeug: 10.244.0.7 - - [27/Nov/2026 18:54:28] "GET /metrics HTTP/1.1" 200 -`
  - `2026-11-27 18:54:28,614 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 18:54:28] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 18:54:29,543 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 18:54:29] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 18:54:29,620 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 18:54:29] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 18:54:30,550 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 18:54:30] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 18:54:30,628 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 18:54:30] "GET / HTTP/1.1" 200 -`

| I2 | I2-20261127T190433Z | True | escalate | 0.0000 | 0.7375 | 100.0000 | 1.7855 | 1.6711 | 100.0000 | 1.8362 | 1.6342 | 0 | none |

### I2 I2-20261127T190433Z

- Error onset after rollout: 4.8694 min
- Error onset after fault: 0.6572 min
- Log categories: `{"access_log": 511, "config": 0, "dependency_unreachable": 783, "exception": 0, "oom": 0, "other": 876, "timeout": 93}`
- Loki truncated slices: `[]`
- First 10 distinct fault-window log lines:
  - `2026-11-27 19:16:55,378 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 19:16:55] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 19:16:55,454 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 19:16:55] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 19:16:56,318 INFO werkzeug: 10.244.0.7 - - [27/Nov/2026 19:16:56] "GET /metrics HTTP/1.1" 200 -`
  - `2026-11-27 19:16:56,385 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 19:16:56] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 19:16:56,461 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 19:16:56] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 19:16:56,871 INFO werkzeug: 10.244.0.7 - - [27/Nov/2026 19:16:56] "GET /metrics HTTP/1.1" 200 -`
  - `2026-11-27 19:16:57,391 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 19:16:57] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 19:16:57,468 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 19:16:57] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 19:16:58,397 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 19:16:58] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 19:16:58,476 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 19:16:58] "GET / HTTP/1.1" 200 -`

| I3 | I3-20261126T095300Z | True | escalate | 0.0000 | 0.7375 | 22.3361 | 0.7339 | 4.5304 | 24.8497 | 0.7334 | 4.6334 | 0 | none |

### I3 I3-20261126T095300Z

- Error onset after rollout:  min
- Error onset after fault: 0.0883 min
- Log categories: `{"access_log": 2471, "config": 0, "dependency_unreachable": 0, "exception": 0, "oom": 0, "other": 1288, "timeout": 0}`
- Loki truncated slices: `[]`
- First 10 distinct fault-window log lines:
  - `2026-11-26 10:09:57,631 INFO werkzeug: 10.244.0.8 - - [26/Nov/2026 10:09:57] "GET /metrics HTTP/1.1" 200 -`
  - `2026-11-26 10:09:57,696 INFO werkzeug: 10.244.0.15 - - [26/Nov/2026 10:09:57] "GET / HTTP/1.1" 200 -`
  - `2026-11-26 10:09:58,220 INFO werkzeug: 10.244.0.15 - - [26/Nov/2026 10:09:58] "GET / HTTP/1.1" 200 -`
  - `2026-11-26 10:09:58,731 INFO werkzeug: 10.244.0.15 - - [26/Nov/2026 10:09:58] "GET / HTTP/1.1" 200 -`
  - `2026-11-26 10:09:58,825 INFO werkzeug: 10.244.0.8 - - [26/Nov/2026 10:09:58] "GET /metrics HTTP/1.1" 200 -`
  - `2026-11-26 10:09:59,313 INFO werkzeug: 10.244.0.15 - - [26/Nov/2026 10:09:59] "GET / HTTP/1.1" 200 -`
  - `2026-11-26 10:09:59,609 INFO werkzeug: 10.244.0.1 - - [26/Nov/2026 10:09:59] "GET /health HTTP/1.1" 200 -`
  - `2026-11-26 10:09:59,618 INFO werkzeug: 10.244.0.56 - - [26/Nov/2026 10:09:59] "GET / HTTP/1.1" 200 -`
  - `2026-11-26 10:09:59,830 WARNING __main__: request queue full: shedding load`
  - `2026-11-26 10:09:59,831 INFO werkzeug: 10.244.0.15 - - [26/Nov/2026 10:09:59] "[35m[1mGET / HTTP/1.1[0m" 500 -`

| I4 | I4-20261126T104848Z | False |  |  |  |  |  |  |  |  |  |  | incomplete run; no COMPLETE marker; missing prometheus.json |
| I4 | I4-20261127T181341Z | True | escalate | 0.0000 | 0.7375 | 26.1385 | 0.7331 | 4.6851 | 27.7014 | 0.7327 | 4.7218 | 0 | none |

### I4 I4-20261127T181341Z

- Error onset after rollout: 4.3447 min
- Error onset after fault: 0.1298 min
- Log categories: `{"access_log": 2469, "config": 0, "dependency_unreachable": 0, "exception": 0, "oom": 0, "other": 1412, "timeout": 0}`
- Loki truncated slices: `[]`
- First 10 distinct fault-window log lines:
  - `2026-11-27 18:26:05,879 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 18:26:05] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 18:26:06,224 INFO werkzeug: 10.244.0.7 - - [27/Nov/2026 18:26:06] "GET /metrics HTTP/1.1" 200 -`
  - `2026-11-27 18:26:06,407 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 18:26:06] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 18:26:06,415 WARNING __main__: request queue full: shedding load`
  - `2026-11-27 18:26:06,416 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 18:26:06] "[35m[1mGET / HTTP/1.1[0m" 500 -`
  - `2026-11-27 18:26:06,811 INFO werkzeug: 10.244.0.22 - - [27/Nov/2026 18:26:06] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 18:26:06,811 INFO werkzeug: 10.244.0.23 - - [27/Nov/2026 18:26:06] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 18:26:06,909 INFO werkzeug: 10.244.0.24 - - [27/Nov/2026 18:26:06] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 18:26:06,910 INFO werkzeug: 10.244.0.24 - - [27/Nov/2026 18:26:06] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 18:26:07,319 WARNING __main__: request queue full: shedding load`

| I5 | I5-20261127T192714Z | True | escalate | 0.0000 | 0.7375 | 100.0000 | 1.9163 | 1.6424 | 100.0000 | 1.7542 | 1.6421 | 0 | none |

### I5 I5-20261127T192714Z

- Error onset after rollout: 2.5186 min
- Error onset after fault: 0.8132 min
- Log categories: `{"access_log": 511, "config": 0, "dependency_unreachable": 770, "exception": 0, "oom": 0, "other": 869, "timeout": 99}`
- Loki truncated slices: `[]`
- First 10 distinct fault-window log lines:
  - `2026-11-27 19:39:27,541 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 19:39:27] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 19:39:28,047 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 19:39:28] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 19:39:28,521 INFO werkzeug: 10.244.0.7 - - [27/Nov/2026 19:39:28] "GET /metrics HTTP/1.1" 200 -`
  - `2026-11-27 19:39:28,550 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 19:39:28] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 19:39:29,055 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 19:39:29] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 19:39:29,056 INFO werkzeug: 10.244.0.7 - - [27/Nov/2026 19:39:29] "GET /metrics HTTP/1.1" 200 -`
  - `2026-11-27 19:39:29,557 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 19:39:29] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 19:39:30,061 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 19:39:30] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 19:39:30,563 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 19:39:30] "GET / HTTP/1.1" 200 -`
  - `2026-11-27 19:39:31,068 INFO werkzeug: 10.244.0.13 - - [27/Nov/2026 19:39:31] "GET / HTTP/1.1" 200 -`
