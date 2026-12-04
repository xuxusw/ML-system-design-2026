"""Reproducible microbenchmark: list-based vs set-based duplicate tracking."""
from __future__ import annotations

import json
import random
import statistics
import time
from pathlib import Path

SEED = 20260101
DATA_VERSION = "synthetic-event-ids-v1"
N = 5000
REPEATS = 5


def make_ids() -> list[str]:
    rng = random.Random(SEED)
    # 80% unique IDs followed by deterministic repeats.
    unique = [f"evt-{i:06d}" for i in range(int(N * 0.8))]
    repeated = [rng.choice(unique) for _ in range(N - len(unique))]
    values = unique + repeated
    rng.shuffle(values)
    return values


def list_tracker(values: list[str]) -> int:
    seen: list[str] = []
    accepted = 0
    for value in values:
        if value not in seen:
            seen.append(value)
            accepted += 1
    return accepted


def set_tracker(values: list[str]) -> int:
    seen: set[str] = set()
    accepted = 0
    for value in values:
        if value not in seen:
            seen.add(value)
            accepted += 1
    return accepted


def measure(function, values: list[str]) -> dict:
    # Warm-up is deliberately excluded from recorded runs.
    assert function(values) == len(set(values))
    durations = []
    for _ in range(REPEATS):
        start = time.perf_counter()
        result = function(values)
        elapsed = time.perf_counter() - start
        assert result == len(set(values))
        durations.append(elapsed)
    return {
        "runs_seconds": durations,
        "median_seconds": statistics.median(durations),
        "median_events_per_second": len(values) / statistics.median(durations),
    }


def main() -> None:
    values = make_ids()
    before = measure(list_tracker, values)
    after = measure(set_tracker, values)
    quality_path = Path("reports/quality.json")
    quality = json.loads(quality_path.read_text(encoding="utf-8")) if quality_path.exists() else None
    output = {
        "quality_gate_sample_run": quality,
        "experiment": "duplicate_tracking_list_vs_set",
        "hypothesis": "set membership reduces duplicate-check time while preserving accepted count",
        "changed_factor": "membership data structure only (list -> set)",
        "code_version": "1.0.0",
        "data_version": DATA_VERSION,
        "seed": SEED,
        "input_events": len(values),
        "unique_event_ids": len(set(values)),
        "duplicate_share": (len(values) - len(set(values))) / len(values),
        "warmup_runs_per_variant": 1,
        "measured_runs_per_variant": REPEATS,
        "environment": {
            "python": __import__("platform").python_version(),
            "platform": __import__("platform").platform(),
            "timer": "time.perf_counter",
        },
        "before_list": before,
        "after_set": after,
        "speedup_median": before["median_seconds"] / after["median_seconds"],
        "correctness_preserved": True,
        "decision": (
            "Оставить set: проверка уникальности сохраняет результат и требует в среднем "
            "существенно меньше времени на данном наборе. Память на множество идентификаторов "
            "остается ограничением."
        ),
    }
    metrics_path = Path("reports/metrics.json")
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    metrics_path.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
