from datetime import datetime, timedelta, timezone

from hypothesis import given
from hypothesis import strategies as st

from src.batch import batch_count
from src.streaming import WindowCounter


@given(st.lists(st.integers(min_value=0, max_value=590), min_size=1, max_size=30, unique=True))
def test_property_batch_streaming_equivalence(seconds):
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    events = [
        {
            "event_id": f"e-{second}",
            "product_id": "p",
            "event_time": (base + timedelta(seconds=second)).isoformat(),
        }
        for second in seconds
    ]
    # События идут по возрастанию, чтобы policy lateness не отбрасывала элементы.
    counter = WindowCounter(600, 60)
    for event in sorted(events, key=lambda item: item["event_time"]):
        counter.process(event)
    as_of = base + timedelta(seconds=600)
    assert counter.snapshot(as_of) == batch_count(counter.accepted_events(), as_of)
