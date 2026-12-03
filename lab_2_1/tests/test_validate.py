from datetime import timedelta

from src.quality_gate import validate_event


def test_valid_event_passes(valid_event, now):
    assert validate_event(valid_event, now) == []


def test_missing_field(valid_event, now):
    del valid_event["timestamp"]
    errors = validate_event(valid_event, now)
    assert "schema:timestamp_missing" in errors


def test_unparseable_timestamp(valid_event, now):
    valid_event["timestamp"] = "вчера"
    assert "schema:timestamp_invalid" in validate_event(valid_event, now)


def test_future_event_rejected(valid_event, now):
    valid_event["timestamp"] = (
        (now + timedelta(seconds=1)).isoformat().replace("+00:00", "Z")
    )
    assert "freshness:future" in validate_event(valid_event, now)


def test_boundary_exactly_24h_passes(valid_event, now):
    valid_event["timestamp"] = (
        (now - timedelta(hours=24)).isoformat().replace("+00:00", "Z")
    )
    assert validate_event(valid_event, now) == []


def test_just_older_than_24h_rejected(valid_event, now):
    valid_event["timestamp"] = (
        (now - timedelta(hours=24, seconds=1)).isoformat().replace("+00:00", "Z")
    )
    assert "freshness:too_old" in validate_event(valid_event, now)


def test_range_user_id(valid_event, now):
    valid_event["user_id"] = 0
    assert "range:user_id" in validate_event(valid_event, now)


def test_range_event_type(valid_event, now):
    valid_event["event_type"] = "unknown"
    assert "range:event_type" in validate_event(valid_event, now)
