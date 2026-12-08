"""Пакетная агрегация на pandas."""

from datetime import datetime, timedelta, timezone
from typing import Iterable

import pandas as pd

from src.models import Event


def batch_count(
    raw_events: Iterable[dict],
    as_of: datetime,
    window_seconds: int = 600,
) -> dict[str, int]:
    """Считает уникальные просмотры в полуоткрытом окне (as_of-window, as_of].

    При повторе event_id учитывается первая запись во входном наборе.
    События без корректной схемы считаются ошибкой.
    """
    if window_seconds <= 0:
        raise ValueError("window_seconds must be positive")
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware")
    as_of = as_of.astimezone(timezone.utc)
    events = [Event.from_dict(item) for item in raw_events]
    if not events:
        return {}

    frame = pd.DataFrame(
        [
            {
                "event_id": event.event_id,
                "product_id": event.product_id,
                "event_time": event.event_time,
            }
            for event in events
        ]
    )
    frame = frame.drop_duplicates(subset=["event_id"], keep="first")
    start = as_of - timedelta(seconds=window_seconds)
    selected = frame[(frame["event_time"] > start) & (frame["event_time"] <= as_of)]
    counts = selected.groupby("product_id")["event_id"].nunique()
    return {str(key): int(value) for key, value in counts.items()}
