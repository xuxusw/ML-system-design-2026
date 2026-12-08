"""Stateful streaming-счетчик с event-time watermark."""

import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.models import Event, EventValidationError


class WindowCounter:
    """Счетчик уникальных событий в скользящем окне.

    Watermark = max_event_time_seen - allowed_lateness.
    Событие с event_time < watermark отклоняется; равное watermark принимается.
    Окно для count(as_of) имеет границы (as_of-window_seconds, as_of].
    Дедупликация действует в пределах сохраненного горизонта состояния.
    """

    def __init__(self, window_seconds: int = 600, allowed_lateness: int = 60):
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive")
        if allowed_lateness < 0:
            raise ValueError("allowed_lateness cannot be negative")
        self.window_seconds = window_seconds
        self.allowed_lateness = allowed_lateness
        self.max_event_time: datetime | None = None
        self.watermark: datetime | None = None
        self._events: dict[str, Event] = {}
        self._seen_ids: set[str] = set()
        self.metrics: dict[str, int] = defaultdict(int)

    def process(self, raw: dict[str, Any]) -> list[tuple[str, int]]:
        """Принимает событие и возвращает обновлённые счетчики затронутого товара."""
        try:
            event = Event.from_dict(raw)
        except EventValidationError:
            self.metrics["invalid_events"] += 1
            raise

        if event.event_id in self._seen_ids:
            self.metrics["duplicates"] += 1
            return []

        if self.watermark is not None and event.event_time < self.watermark:
            self.metrics["late_dropped"] += 1
            return []

        self._seen_ids.add(event.event_id)
        self._events[event.event_id] = event
        self.metrics["accepted"] += 1

        if self.max_event_time is None or event.event_time > self.max_event_time:
            self.max_event_time = event.event_time
            self.watermark = self.max_event_time - timedelta(seconds=self.allowed_lateness)
        self._evict()
        current_end = self.watermark or event.event_time
        return [(event.product_id, self.count(event.product_id, current_end))]

    def count(self, product_id: str, as_of: datetime) -> int:
        if as_of.tzinfo is None:
            raise ValueError("as_of must be timezone-aware")
        as_of = as_of.astimezone(timezone.utc)
        start = as_of - timedelta(seconds=self.window_seconds)
        return sum(
            1
            for event in self._events.values()
            if event.product_id == product_id and start < event.event_time <= as_of
        )

    def snapshot(self, as_of: datetime) -> dict[str, int]:
        products = {event.product_id for event in self._events.values()}
        return {
            product: count
            for product in sorted(products)
            if (count := self.count(product, as_of)) > 0
        }

    def accepted_events(self) -> list[dict[str, str]]:
        return [event.to_dict() for event in self._events.values()]

    def _evict(self) -> None:
        if self.watermark is None:
            return
        retention_cutoff = self.watermark - timedelta(seconds=self.window_seconds)
        expired = [
            event_id
            for event_id, event in self._events.items()
            if event.event_time <= retention_cutoff
        ]
        for event_id in expired:
            del self._events[event_id]
            self._seen_ids.discard(event_id)
        self.metrics["evicted"] += len(expired)

    def checkpoint(self, path: str | Path) -> None:
        payload = {
            "window_seconds": self.window_seconds,
            "allowed_lateness": self.allowed_lateness,
            "max_event_time": self.max_event_time.isoformat() if self.max_event_time else None,
            "watermark": self.watermark.isoformat() if self.watermark else None,
            "events": self.accepted_events(),
            "metrics": dict(self.metrics),
        }
        Path(path).write_text(json.dumps(payload, indent=2), encoding="utf-8")

    @classmethod
    def restore(cls, path: str | Path) -> "WindowCounter":
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        counter = cls(payload["window_seconds"], payload["allowed_lateness"])
        counter.max_event_time = (
            datetime.fromisoformat(payload["max_event_time"]) if payload["max_event_time"] else None
        )
        counter.watermark = (
            datetime.fromisoformat(payload["watermark"]) if payload["watermark"] else None
        )
        for raw in payload["events"]:
            event = Event.from_dict(raw)
            counter._events[event.event_id] = event
            counter._seen_ids.add(event.event_id)
        counter.metrics.update(payload.get("metrics", {}))
        return counter
