import json
import random
from pathlib import Path

from common import RUNS_DIR, parse_scenarios


SEED = 42


def scenario_order() -> list[str]:
    ids = list(parse_scenarios())
    random.Random(SEED).shuffle(ids)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    order_file = RUNS_DIR / f"run-order-seed-{SEED}.json"
    expected = {"seed": SEED, "scenario_order": ids}
    if order_file.exists():
        recorded = json.loads(order_file.read_text(encoding="utf-8"))
        if recorded != expected:
            raise RuntimeError(
                f"Recorded scenario order does not match seed {SEED}: {order_file}"
            )
        return recorded["scenario_order"]
    order_file.write_text(json.dumps(expected, indent=2) + "\n", encoding="utf-8")
    return ids


def scenario_runs(scenario_id: str) -> list[Path]:
    runs = []
    for path in sorted(RUNS_DIR.glob(f"{scenario_id}-*")):
        if not path.is_dir():
            continue
        metadata_path = path / "metadata.json"
        if metadata_path.exists():
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            if metadata.get("stage") in ("aborted", "aborting"):
                continue
        runs.append(path)
    return runs


def next_command() -> str:
    for scenario_id in scenario_order():
        runs = scenario_runs(scenario_id)
        incomplete = [path for path in runs if not (path / "COMPLETE").is_file()]
        completed = any((path / "COMPLETE").is_file() for path in runs)
        if len(incomplete) > 1:
            raise RuntimeError(
                f"Multiple incomplete runs for {scenario_id}; resolve them manually."
            )
        if completed and not incomplete:
            continue
        if not incomplete:
            return f"python -B scenarios\\run_staged.py {scenario_id} start"

        run_dir = incomplete[0]
        metadata_path = run_dir / "metadata.json"
        if not metadata_path.exists():
            raise RuntimeError(f"Incomplete run has no metadata: {run_dir}")
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        stage = metadata.get("stage")
        commands = {
            "starting": f"python -B scenarios\\run_staged.py {scenario_id} start",
            "baseline": f"python -B scenarios\\run_staged.py {scenario_id} baseline",
            "trigger": f"python -B scenarios\\run_staged.py {scenario_id} trigger",
            "observe": f"python -B scenarios\\run_staged.py {scenario_id} observe",
            "capture": f"python -B scenarios\\run_staged.py {scenario_id} capture",
            "restore": f"python -B scenarios\\run_staged.py {scenario_id} restore",
            "complete": f"python -B scenarios\\run_staged.py {scenario_id} restore",
        }
        if stage == "triggering":
            return f"python -B scenarios\\run_staged.py {scenario_id} abort"
        if stage == "aborted":
            raise RuntimeError(
                f"{scenario_id} was aborted and restored; investigate its evidence "
                "before deciding whether to rerun it."
            )
        if stage not in commands:
            raise RuntimeError(f"Unknown run stage {stage!r} in {metadata_path}")
        return commands[stage]
    return "All seeded scenarios have COMPLETE markers."


def main() -> None:
    print("Planner only; each suggested command runs one bounded stage.")
    print(next_command())


if __name__ == "__main__":
    main()
