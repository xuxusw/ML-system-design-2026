"""Общие типы и проверка входных событий."""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


class EventValidationError(ValueError):
    """Входное событие не соответствует контракту."""


@dataclass(frozen=True)
class Event:
    event_id: str
    product_id: str
    event_time: datetime

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Event":
        if not isinstance(raw, dict):
            raise EventValidationError("event must be a dictionary")
        event_id = raw.get("event_id")
        product_id = raw.get("product_id")
        event_time = raw.get("event_time")
        if not isinstance(event_id, str) or not event_id.strip():
            raise EventValidationError("event_id must be a non-empty string")
        if not isinstance(product_id, str) or not product_id.strip():
            raise EventValidationError("product_id must be a non-empty string")
        if isinstance(event_time, str):
            try:
                event_time = datetime.fromisoformat(event_time.replace("Z", "+00:00"))
            except ValueError as exc:
                raise EventValidationError("event_time must be ISO-8601") from exc
        if not isinstance(event_time, datetime):
            raise EventValidationError("event_time must be datetime or ISO-8601 string")
        if event_time.tzinfo is None:
            raise EventValidationError("event_time must include a timezone")
        return cls(event_id.strip(), product_id.strip(), event_time.astimezone(timezone.utc))

    def to_dict(self) -> dict[str, str]:
        return {
            "event_id": self.event_id,
            "product_id": self.product_id,
            "event_time": self.event_time.isoformat(),
        }
