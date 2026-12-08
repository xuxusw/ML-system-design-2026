"""Демонстрация равенства batch и streaming для одного среза."""

import json
from datetime import datetime, timezone

from src.batch import batch_count
from src.streaming import WindowCounter


def main():
    events = [
        {"event_id": "e1", "product_id": "phone", "event_time": "2026-01-01T10:00:10+00:00"},
        {"event_id": "e2", "product_id": "phone", "event_time": "2026-01-01T10:04:00+00:00"},
        {"event_id": "e3", "product_id": "phone", "event_time": "2026-01-01T10:08:50+00:00"},
    ]
    arrival_order = [events[2], events[0], events[1], events[1]]
    counter = WindowCounter(window_seconds=600, allowed_lateness=600)
    for event in arrival_order:
        counter.process(event)

    as_of = datetime(2026, 1, 1, 10, 9, 20, tzinfo=timezone.utc)
    batch = batch_count(counter.accepted_events(), as_of)
    stream = counter.snapshot(as_of)
    print(
        json.dumps(
            {
                "batch": batch,
                "streaming": stream,
                "equal": batch == stream,
                "stream_metrics": dict(counter.metrics),
            },
            indent=2,
        )
    )
    if batch != stream:
        raise SystemExit("Batch/streaming mismatch")


if __name__ == "__main__":
    main()
