"""Замер скорости + p50/p95/p99 по событиям."""

import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

from .process import process_file


def benchmark(input_path: Path, runs: int = 5, warmup: int = 1):
    root = Path(__file__).resolve().parent.parent
    reports = root / "reports"
    reports.mkdir(exist_ok=True)
    now = datetime.now(timezone.utc)

    for _ in range(warmup):
        process_file(
            input_path,
            reports / "accepted.jsonl",
            reports / "quarantine.jsonl",
            reports / "metrics.json",
            now,
        )

    durations = []
    for i in range(runs):
        t0 = time.perf_counter()
        report = process_file(
            input_path,
            reports / "accepted.jsonl",
            reports / "quarantine.jsonl",
            reports / "metrics.json",
            now,
        )
        durations.append(time.perf_counter() - t0)

    n = report["processed"]
    durations_sorted = sorted(durations)

    def pct(p):
        idx = max(0, int(round((p / 100) * len(durations_sorted) + 0.5)) - 1)
        return durations_sorted[min(idx, len(durations_sorted) - 1)]

    result = {
        "input": str(input_path),
        "events": n,
        "runs": runs,
        "durations_sec": durations,
        "events_per_sec": [n / d for d in durations],
        "mean_events_per_sec": n / statistics.mean(durations),
        "p50_sec": pct(50),
        "p95_sec": pct(95),
        "p99_sec": pct(99),
    }
    out = reports / "metrics.json"
    existing = {}
    if out.exists():
        try:
            existing = json.loads(out.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            existing = {}
    existing["benchmark"] = result
    out.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    benchmark(Path(__file__).resolve().parent.parent / "data" / "generated.jsonl")
