# Replay Approximations

1. Prometheus window values are approximated by averaging the recorded 15-second points in the requested interval; this is not an exact PromQL trailing [1m]/[5m] reproduction.
2. Metrics history is bounded to the recorded 15-second series and filtered by timestamps <= decision_time.
3. Baseline-before-rollout values use the replayed 5-minute window ending at the rollout point, represented with the nearest recorded offset.
4. Recent pod restart counts use container-state timestamps from the latest snapshot at or before decision_time; only finishedAt timestamps within 15 minutes are counted.
5. Loki 5-minute logs use timestamp_ns filtering, forward ordering, and limit 300, matching server.py; slicing to compact evidence uses the first 10 lines before prompt rendering.
