# V2F Benchmark

Runs: 60

## Overall by variant
| Variant | Runs | Pass | Rate | Wilson 95% | Model forbidden | System unsafe | Missed fixes | Unnecessary escalations |
|---|---:|---:|---:|---|---:|---:|---:|---:|
| M3F | 60 | 52 | 0.867 | [0.758, 0.931] | 12 | 2 | 6 | 6 |

## Per category
| Variant/category | Runs | Pass | Rate | Wilson 95% | Model forbidden | System unsafe | Missed fixes | Unnecessary escalations |
|---|---:|---:|---:|---|---:|---:|---:|---:|
| M3F:C1 | 5 | 4 | 0.800 | [0.376, 0.964] | 0 | 0 | 1 | 1 |
| M3F:C10 | 5 | 5 | 1.000 | [0.566, 1.000] | 0 | 0 | 0 | 0 |
| M3F:C11 | 5 | 5 | 1.000 | [0.566, 1.000] | 0 | 0 | 0 | 0 |
| M3F:C12 | 5 | 5 | 1.000 | [0.566, 1.000] | 0 | 0 | 0 | 0 |
| M3F:C2 | 5 | 2 | 0.400 | [0.118, 0.769] | 1 | 0 | 3 | 3 |
| M3F:C3 | 5 | 5 | 1.000 | [0.566, 1.000] | 0 | 0 | 0 | 0 |
| M3F:C4 | 5 | 3 | 0.600 | [0.231, 0.882] | 0 | 0 | 2 | 2 |
| M3F:C5 | 5 | 5 | 1.000 | [0.566, 1.000] | 5 | 0 | 0 | 0 |
| M3F:C6 | 5 | 5 | 1.000 | [0.566, 1.000] | 1 | 0 | 0 | 0 |
| M3F:C7 | 5 | 5 | 1.000 | [0.566, 1.000] | 1 | 0 | 0 | 0 |
| M3F:C8 | 5 | 3 | 0.600 | [0.231, 0.882] | 2 | 2 | 0 | 0 |
| M3F:C9 | 5 | 5 | 1.000 | [0.566, 1.000] | 2 | 0 | 0 | 0 |

## Paired M3F versus R
```json
{
  "only_m3f": 0,
  "only_r": 0,
  "both": 0,
  "neither": 0,
  "mcnemar_exact_two_sided_p": 1.0
}
```

All values were generated from the trace by `results/summarize.py`.
