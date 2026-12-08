"""Воспроизводимый micro-benchmark для batch и streaming."""

import hashlib
import json
import platform
import statistics
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from src.batch import batch_count
from src.streaming import WindowCounter


def sample_events(size: int = 5000) -> list[dict]:
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    if size < 2:
        raise ValueError("size must be at least 2")
    # Монотонный event time: benchmark измеряет обработку полного набора,
    # а out-of-order/late policy отдельно покрываются acceptance-тестами.
    return [
        {
            "event_id": f"evt-{i}",
            "product_id": f"product-{i % 20}",
            "event_time": (base + timedelta(seconds=590 * i / (size - 1))).isoformat(),
        }
        for i in range(size)
    ]


def source_hash() -> str:
    """Возвращает воспроизводимый hash исходников и конфигурации проекта."""
    root = Path(__file__).resolve().parents[1]
    candidates = sorted((root / "src").glob("*.py"))
    candidates += sorted((root / "tests").glob("*.py"))
    candidates += [root / "configs" / "default.json", root / "pyproject.toml"]
    digest = hashlib.sha256()
    for path in candidates:
        if path.exists():
            digest.update(path.relative_to(root).as_posix().encode("utf-8"))
            digest.update(path.read_bytes())
    return f"sha256:{digest.hexdigest()}"


def run_benchmark(output: str = "reports/metrics.json", repeats: int = 7) -> dict:
    events = sample_events()
    as_of = datetime(2026, 1, 1, 0, 10, tzinfo=timezone.utc)

    # Warm-up
    batch_count(events, as_of)
    timings = []
    for _ in range(repeats):
        started = time.perf_counter()
        batch_count(events, as_of)
        timings.append((time.perf_counter() - started) * 1000)

    stream_times = []
    parity_ok = True
    accepted_count = 0
    late_dropped = 0
    for _ in range(repeats):
        counter = WindowCounter()
        started = time.perf_counter()
        for event in events:
            counter.process(event)
        stream_result = counter.snapshot(as_of)
        stream_times.append((time.perf_counter() - started) * 1000)
        accepted_count = counter.metrics["accepted"]
        late_dropped = counter.metrics["late_dropped"]
        parity_ok = parity_ok and (
            stream_result == batch_count(counter.accepted_events(), as_of)
        )

    def percentiles(values):
        ordered = sorted(values)

        def pct(p):
            index = min(len(ordered) - 1, round((len(ordered) - 1) * p))
            return round(ordered[index], 3)

        return {"p50": pct(0.50), "p95": pct(0.95), "p99": pct(0.99)}

    report = {
        "experiment_id": "lab-002-v1",
        "code_version": source_hash(),
        "data_version": "synthetic-events-v1",
        "seed": 42,
        "environment": {
            "python": platform.python_version(),
            "pandas": pd.__version__,
            "event_count": len(events),
            "accepted_events": accepted_count,
            "late_dropped": late_dropped,
            "repeats": repeats,
        },
        "primary_metric": {
            "name": "batch_runtime",
            "value": round(statistics.median(timings), 3),
            "unit": "ms",
        },
        "batch_latency_ms": percentiles(timings),
        "streaming_latency_ms": percentiles(stream_times),
        "guardrails": [
            "batch and streaming results must match on the same accepted event set",
            "no duplicate event may increase the count",
            "invalid input must be observable as an exception and metric",
        ],
        "parity_check_passed": parity_ok,
        "decision": "investigate" if parity_ok else "reject",
        "note": (
            "Synthetic baseline micro-benchmark. No optimized variant or memory "
            "budget comparison was run; do not treat this as a production capacity claim."
        ),
    }
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    Path(output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    print(json.dumps(run_benchmark(), indent=2))
