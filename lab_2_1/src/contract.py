from dataclasses import dataclass
from datetime import datetime, timezone

EVENT_TYPES = {"view", "click", "purchase"}
REQUIRED_FIELDS = ("event_id", "timestamp", "user_id", "item_id", "event_type")


@dataclass(frozen=True)
class Event:
    event_id: str
    timestamp: datetime
    user_id: int
    item_id: int
    event_type: str

    def to_dict(self) -> dict:
        return {
            "event_id": self.event_id,
            "timestamp": self.timestamp.isoformat().replace("+00:00", "Z"),
            "user_id": self.user_id,
            "item_id": self.item_id,
            "event_type": self.event_type,
        }


def parse_timestamp(value: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValueError("timestamp_empty")
    # поддержка Z в конце
    normalized = value.replace("Z", "+00:00") if value.endswith("Z") else value
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        raise ValueError("timestamp_without_tz")
    return dt.astimezone(timezone.utc)
