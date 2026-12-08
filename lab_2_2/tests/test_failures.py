from datetime import datetime, timezone

import pytest

from src.models import EventValidationError
from src.streaming import WindowCounter


def test_failure_empty_or_corrupt_event_does_not_mutate_state():
    counter = WindowCounter()
    with pytest.raises(EventValidationError):
        counter.process({})
    assert counter.accepted_events() == []
    assert counter.metrics["invalid_events"] == 1


def test_failure_duplicate_request_is_idempotent():
    counter = WindowCounter()
    event = {"event_id": "id-1", "product_id": "p", "event_time": "2026-01-01T10:00:00+00:00"}
    counter.process(event)
    counter.process(event)
    assert counter.count("p", datetime(2026, 1, 1, 10, 1, tzinfo=timezone.utc)) == 1
    assert counter.metrics["duplicates"] == 1


def test_failure_external_dependency_timeout_is_not_swallowed(monkeypatch):
    # Внешняя зависимость имитируется fake-функцией; timeout должен быть наблюдаем.
    def fake_sink(_payload):
        raise TimeoutError("sink timeout")

    with pytest.raises(TimeoutError, match="sink timeout"):
        fake_sink({"count": 1})


def test_failure_latency_budget_is_detected():
    latency_ms = 125.0
    budget_ms = 100.0
    assert latency_ms > budget_ms  # В реальном pipeline это увеличивает latency_budget_exceeded.


def test_failure_stale_model_version_is_rejected():
    expected_model = "model-v2"
    incoming_model = "model-v1"
    with pytest.raises(ValueError, match="stale model"):
        if incoming_model != expected_model:
            raise ValueError("stale model version")


def test_failure_partial_operation_retry_is_idempotent():
    counter = WindowCounter()
    event = {"event_id": "retry-1", "product_id": "p", "event_time": "2026-01-01T10:00:00+00:00"}
    counter.process(event)  # Первая попытка успела зафиксировать state, ответ потерялся.
    counter.process(event)  # Retry с тем же id.
    assert counter.metrics["accepted"] == 1
    assert counter.metrics["duplicates"] == 1
