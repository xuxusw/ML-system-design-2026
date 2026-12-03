from datetime import datetime, timezone
import pytest


@pytest.fixture
def now():
    return datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def valid_event():
    return {
        "event_id": "evt-001",
        "timestamp": "2026-01-01T11:55:00Z",
        "user_id": 17,
        "item_id": 42,
        "event_type": "click",
    }
