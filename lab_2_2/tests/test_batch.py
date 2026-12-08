from datetime import datetime

import pytest

from src.batch import batch_count


def test_batch_counts_unique_events_in_window(three_events, base_time):
    assert batch_count(three_events, base_time) == {"p1": 3}


def test_batch_excludes_left_boundary_and_includes_right(base_time):
    events = [
        {"event_id": "left", "product_id": "p", "event_time": "2026-01-01T10:00:00+00:00"},
        {"event_id": "right", "product_id": "p", "event_time": "2026-01-01T10:10:00+00:00"},
    ]
    assert batch_count(events, base_time) == {"p": 1}


def test_batch_duplicate_id_counted_once(base_time):
    event = {"event_id": "same", "product_id": "p", "event_time": "2026-01-01T10:05:00+00:00"}
    assert batch_count([event, event], base_time) == {"p": 1}


def test_batch_rejects_naive_as_of():
    with pytest.raises(ValueError, match="timezone-aware"):
        batch_count([], datetime(2026, 1, 1))
