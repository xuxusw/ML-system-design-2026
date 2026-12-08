from datetime import datetime, timezone

import pytest


@pytest.fixture
def base_time():
    return datetime(2026, 1, 1, 10, 10, tzinfo=timezone.utc)


@pytest.fixture
def three_events():
    return [
        {"event_id": "e1", "product_id": "p1", "event_time": "2026-01-01T10:00:10+00:00"},
        {"event_id": "e2", "product_id": "p1", "event_time": "2026-01-01T10:04:00+00:00"},
        {"event_id": "e3", "product_id": "p1", "event_time": "2026-01-01T10:08:50+00:00"},
    ]
