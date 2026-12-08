"""Acceptance tests from the laboratory specification.

The tests deliberately use a generous allowed-lateness horizon for the
permutation check: all permutations contain the same accepted events, so the
final batch and streaming snapshots must be identical.
"""

from datetime import datetime, timezone
from itertools import permutations

import pytest

from src.batch import batch_count
from src.models import EventValidationError
from src.streaming import WindowCounter

AS_OF = datetime(2026, 1, 1, 10, 9, 20, tzinfo=timezone.utc)


@pytest.fixture
def acceptance_events():
    return [
        {
            "event_id": "evt-1",
            "product_id": "product-1",
            "event_time": "2026-01-01T10:00:10+00:00",
        },
        {
            "event_id": "evt-2",
            "product_id": "product-1",
            "event_time": "2026-01-01T10:04:00+00:00",
        },
        {
            "event_id": "evt-3",
            "product_id": "product-1",
            "event_time": "2026-01-01T10:08:50+00:00",
        },
    ]


def test_happy_path_event_order_does_not_change_final_result(acceptance_events):
    expected = {"product-1": 3}

    for ordered_events in permutations(acceptance_events):
        counter = WindowCounter(window_seconds=600, allowed_lateness=600)
        for event in ordered_events:
            counter.process(event)

        batch_result = batch_count(counter.accepted_events(), AS_OF)
        assert counter.snapshot(AS_OF) == expected
        assert batch_result == expected


def test_duplicate_event_does_not_increment_counter(acceptance_events):
    counter = WindowCounter(window_seconds=600, allowed_lateness=600)

    for event in acceptance_events:
        counter.process(event)
    counter.process(acceptance_events[1])

    assert counter.snapshot(AS_OF) == {"product-1": 3}
    assert counter.metrics["accepted"] == 3
    assert counter.metrics["duplicates"] == 1


def test_late_event_uses_drop_policy_and_is_observable():
    counter = WindowCounter(window_seconds=600, allowed_lateness=60)
    counter.process(
        {
            "event_id": "new",
            "product_id": "product-1",
            "event_time": "2026-01-01T10:10:00+00:00",
        }
    )

    result = counter.process(
        {
            "event_id": "too-late",
            "product_id": "product-1",
            "event_time": "2026-01-01T10:08:59+00:00",
        }
    )

    assert result == []
    assert counter.metrics["late_dropped"] == 1
    assert {event["event_id"] for event in counter.accepted_events()} == {"new"}


def test_watermark_boundary_event_is_accepted():
    counter = WindowCounter(window_seconds=600, allowed_lateness=60)
    counter.process(
        {
            "event_id": "watermark-source",
            "product_id": "product-1",
            "event_time": "2026-01-01T10:10:00+00:00",
        }
    )

    counter.process(
        {
            "event_id": "at-watermark",
            "product_id": "product-1",
            "event_time": "2026-01-01T10:09:00+00:00",
        }
    )

    assert counter.metrics["accepted"] == 2
    assert counter.metrics["late_dropped"] == 0


def test_window_boundary_excludes_left_and_includes_right():
    counter = WindowCounter(window_seconds=600, allowed_lateness=600)
    counter.process(
        {
            "event_id": "left-boundary",
            "product_id": "product-1",
            "event_time": "2026-01-01T10:00:00+00:00",
        }
    )
    counter.process(
        {
            "event_id": "right-boundary",
            "product_id": "product-1",
            "event_time": "2026-01-01T10:10:00+00:00",
        }
    )

    boundary_as_of = datetime(2026, 1, 1, 10, 10, 0, tzinfo=timezone.utc)
    assert counter.count("product-1", boundary_as_of) == 1


def test_state_is_cleaned_after_window_and_lateness_horizon():
    counter = WindowCounter(window_seconds=600, allowed_lateness=60)
    counter.process(
        {
            "event_id": "expired-event",
            "product_id": "product-1",
            "event_time": "2026-01-01T10:00:00+00:00",
        }
    )
    counter.process(
        {
            "event_id": "advance-watermark",
            "product_id": "product-1",
            "event_time": "2026-01-01T10:12:00+00:00",
        }
    )

    retained_ids = {event["event_id"] for event in counter.accepted_events()}
    assert "expired-event" not in retained_ids
    assert counter.metrics["evicted"] == 1


def test_failure_invalid_event_is_reported_without_state_corruption():
    counter = WindowCounter(window_seconds=600, allowed_lateness=60)
    valid_event = {
        "event_id": "valid",
        "product_id": "product-1",
        "event_time": "2026-01-01T10:10:00+00:00",
    }
    counter.process(valid_event)
    state_before = counter.accepted_events()
    watermark_before = counter.watermark

    with pytest.raises(EventValidationError):
        counter.process(
            {
                "event_id": "broken",
                "product_id": "product-1",
                "event_time": "not-a-timestamp",
            }
        )

    assert counter.accepted_events() == state_before
    assert counter.watermark == watermark_before
    assert counter.metrics["invalid_events"] == 1
