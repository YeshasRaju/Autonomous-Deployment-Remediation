from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from agent.agent import SYMPTOM_RESTART_REASONS


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class ReplayBackend:
    def __init__(self, run_folder: str | Path, decision_time_utc: str) -> None:
        self.folder = Path(run_folder)
        self.decision_time = parse_time(decision_time_utc)
        self.metadata = json.loads((self.folder / "metadata.json").read_text(encoding="utf-8"))
        self.prometheus = json.loads((self.folder / "prometheus.json").read_text(encoding="utf-8"))
        self.approximations: list[str] = []

    def _check_time(self, requested_end: datetime) -> None:
        if requested_end > self.decision_time:
            raise RuntimeError(
                f"replay: query beyond decision time "
                f"(requested={requested_end.isoformat()}, decision={self.decision_time.isoformat()})"
            )

    @staticmethod
    def _pod_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
        pods = payload.get("pods", payload)
        if isinstance(pods, dict):
            pods = pods.get("items", [])
        return pods if isinstance(pods, list) else [pods]

    def _latest_pods(self) -> dict[str, Any]:
        latest = None
        for raw in (self.folder / "pods.jsonl").read_text(encoding="utf-8").splitlines():
            if not raw.strip():
                continue
            row = json.loads(raw)
            captured = parse_time(row["captured_at"])
            if captured <= self.decision_time and (latest is None or captured > latest[0]):
                latest = (captured, row)
        if latest is None:
            raise RuntimeError("replay: no pod snapshot at or before decision time")
        return latest[1]

    def _series(self, name: str) -> list[tuple[float, float]]:
        query = self.prometheus["queries"][name]["response"]["data"]["result"][0]
        return [(float(t), float(v)) for t, v in query.get("values", [])]

    def _history_value(self, name: str, timestamp: float, before: bool = False) -> float | None:
        eligible = [(t, v) for t, v in self._series(name) if t <= timestamp]
        if not eligible:
            return None
        return eligible[-1][1] if before else max(eligible, key=lambda pair: pair[0])[1]

    def _metric_window(self, window_minutes: int, offset_minutes: int = 0) -> dict[str, Any]:
        end = self.decision_time - timedelta(minutes=offset_minutes)
        self._check_time(end)
        start_epoch = (end - timedelta(minutes=window_minutes)).timestamp()
        end_epoch = end.timestamp()
        rates = [(t, v) for t, v in self._series("error_rate") if start_epoch <= t <= end_epoch]
        requests = [(t, v) for t, v in self._series("request_rate_per_second") if start_epoch <= t <= end_epoch]
        p95 = [(t, v) for t, v in self._series("p95_latency_seconds") if start_epoch <= t <= end_epoch]
        error = (sum(v for _, v in rates) / len(rates) * 100) if rates else None
        p95_value = (sum(v for _, v in p95) / len(p95)) if p95 else None
        result = {
            "service": "payment-service",
            "window_minutes": window_minutes,
            "offset_minutes": offset_minutes,
            "error_rate": error / 100 if error is not None else None,
            "error_rate_percent": error,
            "p95_latency_seconds": p95_value,
            "avg_latency_seconds": None,
            "no_data": error is None,
        }
        available = min([len(rates), len(requests), len(p95)])
        if available == 0:
            self.approximations.append(
                f"{end.isoformat()} {window_minutes}m window: no recorded metric points in interval"
            )
        elif end - timedelta(minutes=window_minutes) < datetime.fromtimestamp(
                min(t for t, _ in self._series("error_rate")), tz=timezone.utc):
            self.approximations.append(
                f"{end.isoformat()} {window_minutes}m window: start precedes the recorded series"
            )
        return result

    async def call(self, name: str, arguments: dict[str, Any]) -> Any:
        if name in {
            "rollback_deployment", "restart_workload", "scale_workload",
            "pause_rollout", "generate_verification_traffic",
        }:
            raise RuntimeError(f"replay: no actions ({name})")
        if name == "get_service_metrics":
            window = int(arguments.get("window_minutes", 5))
            offset = int(arguments.get("offset_minutes", 0))
            return self._metric_window(window, offset)
        if name == "get_metric_history":
            minutes = int(arguments.get("minutes", 5))
            step = int(arguments.get("step_seconds", 30))
            end = self.decision_time
            self._check_time(end)
            start_epoch = (end - timedelta(minutes=minutes)).timestamp()
            history = {}
            for output_name, series_name in (
                ("error_rate_percent", "error_rate"),
                ("request_rate_per_second", "request_rate_per_second"),
                ("p95_latency_seconds", "p95_latency_seconds"),
            ):
                points = []
                for timestamp, value in self._series(series_name):
                    if start_epoch <= timestamp <= end.timestamp():
                        points.append({
                            "timestamp": timestamp,
                            "value": value * 100 if output_name == "error_rate_percent" else value,
                        })
                history[output_name] = points
            if not history["error_rate_percent"]:
                self.approximations.append(
                    f"{end.isoformat()} {minutes}m history: no recorded error-rate points"
                )
            return {
                "service": "payment-service",
                "minutes": minutes,
                "step_seconds": step,
                **history,
                "no_data": all(not points for points in history.values()),
            }
        if name == "get_recent_logs":
            minutes = int(arguments.get("minutes", 5))
            limit = int(arguments.get("limit", 300))
            end = self.decision_time
            start_ns = int((end - timedelta(minutes=minutes)).timestamp() * 1e9)
            end_ns = int(end.timestamp() * 1e9)
            entries: list[tuple[int, str]] = []
            for raw in (self.folder / "loki.jsonl").read_text(encoding="utf-8").splitlines():
                if not raw.strip():
                    continue
                row = json.loads(raw)
                timestamp_ns = int(row["timestamp_ns"])
                if start_ns <= timestamp_ns <= end_ns:
                    entries.append((timestamp_ns, str(row["line"])))
            base = sorted(entries, key=lambda item: (item[0], item[1]))
            base = base[-limit:]
            excluded = (
                lambda line: "GET /health" in line
                or "GET /metrics" in line
                or '" 200 -' in line
            )
            filtered = [entry for entry in entries if not excluded(entry[1])]
            filtered = sorted(filtered, key=lambda item: (item[0], item[1]))[-limit:]
            merged = {(timestamp, line): (timestamp, line)
                      for timestamp, line in base + filtered}
            chronological = sorted(merged.values(), key=lambda item: (item[0], item[1]))
            return [line for _, line in chronological[-limit:]]
        if name == "get_pod_status":
            snapshot = self._latest_pods()
            items = self._pod_items(snapshot)
            output = []
            for pod in items:
                labels = pod.get("metadata", {}).get("labels", {})
                if labels.get("app") != "payment-service":
                    continue
                status = pod.get("status", {})
                containers = status.get("containerStatuses", [])
                restart_count = max((int(c.get("restartCount", 0)) for c in containers), default=0)
                recent_count = 0
                reasons = []
                earliest_terminated: dict[str, tuple[datetime, str]] = {}
                for raw in (self.folder / "pods.jsonl").read_text(encoding="utf-8").splitlines():
                    if not raw.strip():
                        continue
                    snapshot = json.loads(raw)
                    captured = parse_time(snapshot["captured_at"])
                    if captured > self.decision_time:
                        continue
                    for snapshot_pod in self._pod_items(snapshot):
                        labels = snapshot_pod.get("metadata", {}).get("labels", {})
                        if labels.get("app") != "payment-service":
                            continue
                        for snapshot_container in snapshot_pod.get("status", {}).get("containerStatuses", []):
                            terminated = snapshot_container.get("lastState", {}).get("terminated")
                            if not isinstance(terminated, dict) or not terminated.get("finishedAt"):
                                continue
                            try:
                                finished = parse_time(terminated["finishedAt"])
                            except (TypeError, ValueError):
                                continue
                            reason = terminated.get("reason")
                            if reason in {"OOMKilled", "Error"}:
                                previous = earliest_terminated.get(reason)
                                if previous is None or finished < previous[0]:
                                    earliest_terminated[reason] = (finished, reason)
                for container in containers:
                    last = container.get("lastState", {}).get("terminated")
                    if isinstance(last, dict):
                        finished = last.get("finishedAt")
                        if finished:
                            try:
                                finished_time = parse_time(finished)
                                if timedelta(0) <= self.decision_time - finished_time <= timedelta(minutes=15):
                                    recent_count += 1
                                    reason = last.get("reason")
                                    if reason:
                                        reasons.append(reason)
                            except (TypeError, ValueError):
                                pass
                ready = any(c.get("ready", False) for c in containers)
                output.append({
                    "name": pod.get("metadata", {}).get("name"),
                    "ready": ready,
                    "restart_count": restart_count,
                    "recent_restart_count": recent_count,
                    "last_state_reasons": reasons,
                    "containers": [
                        {
                            "name": container.get("name"),
                            "restart_count": int(container.get("restartCount", 0)),
                            "last_terminated_at": (
                                min(
                                    (
                                        earliest_terminated[reason][0].isoformat()
                                        for reason in SYMPTOM_RESTART_REASONS
                                        if reason in earliest_terminated
                                    ),
                                    default=container.get("lastState", {}).get("terminated", {}).get("finishedAt"),
                                )
                            ),
                            "reason": next(
                                (
                                    reason
                                    for reason in SYMPTOM_RESTART_REASONS
                                    if reason in earliest_terminated
                                ),
                                container.get("lastState", {}).get("terminated", {}).get("reason"),
                            ),
                        }
                        for container in containers
                    ],
                    "last_state_reason": reasons[-1] if reasons else None,
                    "image": next((c.get("image") for c in containers if c.get("image")), None),
                    "image_id": next((c.get("imageID") for c in containers if c.get("imageID")), None),
                })
            return output
        if name == "get_recent_deployments":
            rollout_value = self.metadata.get("rollout")
            if rollout_value is None:
                return {
                    "rollout_happened": False,
                    "rollout_time": None,
                    "revision": None,
                    "previous_revision": None,
                }
            rollout = parse_time(rollout_value)
            if rollout > self.decision_time:
                return {
                    "rollout_happened": False,
                    "rollout_time": None,
                    "revision": None,
                    "previous_revision": None,
                }
            return {
                "rollout_happened": True,
                "rollout_time": rollout.isoformat(),
                "revision": int(self.metadata["revision_after"]),
                "previous_revision": int(self.metadata["revision_before"]),
            }
        if name == "get_similar_incidents":
            return []
        raise RuntimeError(f"replay: unsupported tool {name}")
