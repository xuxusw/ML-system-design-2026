from datetime import datetime, timezone

import pytest

from src.batch import batch_count
from src.models import EventValidationError
from src.streaming import WindowCounter


def test_out_of_order_and_duplicate_match_batch(three_events, base_time):
    counter = WindowCounter(600, 600)
    for event in [three_events[2], three_events[0], three_events[1], three_events[1]]:
        counter.process(event)
    as_of = datetime(2026, 1, 1, 10, 9, 20, tzinfo=timezone.utc)
    assert counter.snapshot(as_of) == batch_count(counter.accepted_events(), as_of)
    assert counter.snapshot(as_of) == {"p1": 3}
    assert counter.metrics["duplicates"] == 1


def test_event_older_than_watermark_is_dropped():
    counter = WindowCounter(600, 60)
    counter.process(
        {"event_id": "new", "product_id": "p", "event_time": "2026-01-01T10:10:00+00:00"}
    )
    result = counter.process(
        {"event_id": "late", "product_id": "p", "event_time": "2026-01-01T10:08:00+00:00"}
    )
    assert result == []
    assert counter.metrics["late_dropped"] == 1


def test_event_equal_to_watermark_is_accepted():
    counter = WindowCounter(600, 60)
    counter.process(
        {"event_id": "new", "product_id": "p", "event_time": "2026-01-01T10:10:00+00:00"}
    )
    counter.process(
        {"event_id": "edge", "product_id": "p", "event_time": "2026-01-01T10:09:00+00:00"}
    )
    assert counter.metrics["accepted"] == 2


def test_state_is_evicted_after_window_and_lateness():
    counter = WindowCounter(600, 60)
    counter.process(
        {"event_id": "old", "product_id": "p", "event_time": "2026-01-01T10:00:00+00:00"}
    )
    counter.process(
        {"event_id": "advance", "product_id": "p", "event_time": "2026-01-01T10:12:00+00:00"}
    )
    assert "old" not in {event["event_id"] for event in counter.accepted_events()}
    assert counter.metrics["evicted"] >= 1


def test_invalid_event_is_visible_and_metric_increments():
    counter = WindowCounter()
    with pytest.raises(EventValidationError):
        counter.process({"event_id": "", "product_id": "p", "event_time": "bad"})
    assert counter.metrics["invalid_events"] == 1


def test_checkpoint_restore_preserves_counts(tmp_path, three_events, base_time):
    counter = WindowCounter()
    for event in three_events:
        counter.process(event)
    checkpoint = tmp_path / "state.json"
    counter.checkpoint(checkpoint)
    restored = WindowCounter.restore(checkpoint)
    assert restored.snapshot(base_time) == counter.snapshot(base_time)
    assert restored.accepted_events() == counter.accepted_events()


def test_configuration_validation():
    with pytest.raises(ValueError):
        WindowCounter(window_seconds=0)
    with pytest.raises(ValueError):
        WindowCounter(allowed_lateness=-1)


def test_snapshot_omits_product_when_window_count_is_zero():
    counter = WindowCounter(600, 60)
    counter.process(
        {"event_id": "at-left-edge", "product_id": "p", "event_time": "2026-01-01T00:00:00+00:00"}
    )

    as_of = datetime(2026, 1, 1, 0, 10, tzinfo=timezone.utc)
    assert counter.snapshot(as_of) == {}
