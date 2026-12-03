"""Проверки события и ведение памяти повторов."""

from datetime import datetime, timedelta, timezone

from .contract import EVENT_TYPES, REQUIRED_FIELDS, parse_timestamp


def validate_event(event: dict, now: datetime, max_age_hours: int = 24) -> list[str]:
    """Возвращает список причин. Пустой список - событие валидно (по schema/range/freshness)."""
    errors: list[str] = []

    if not isinstance(event, dict):
        return ["schema:not_object"]

    # schema: обязательные поля
    for field in REQUIRED_FIELDS:
        if field not in event:
            errors.append(f"schema:{field}_missing")

    if errors:
        # дальше проверять нечего (полей нет)
        return errors

    # schema: типы
    if not isinstance(event["event_id"], str) or not event["event_id"].strip():
        errors.append("schema:event_id_invalid")

    timestamp_ok = False
    timestamp = None
    try:
        if not isinstance(event["timestamp"], str):
            raise ValueError("timestamp_not_string")
        timestamp = parse_timestamp(event["timestamp"])
        timestamp_ok = True
    except ValueError:
        errors.append("schema:timestamp_invalid")

    for int_field in ("user_id", "item_id"):
        val = event[int_field]
        # bool - подкласс int, отсекаем
        if isinstance(val, bool) or not isinstance(val, int):
            errors.append(f"schema:{int_field}_not_int")

    if not isinstance(event["event_type"], str):
        errors.append("schema:event_type_not_string")

    # range
    if isinstance(event["user_id"], int) and not isinstance(event["user_id"], bool):
        if event["user_id"] <= 0:
            errors.append("range:user_id")
    if isinstance(event["item_id"], int) and not isinstance(event["item_id"], bool):
        if event["item_id"] <= 0:
            errors.append("range:item_id")
    if isinstance(event["event_type"], str) and event["event_type"] not in EVENT_TYPES:
        errors.append("range:event_type")

    # freshness
    if timestamp_ok:
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        lower = now - timedelta(hours=max_age_hours)
        if timestamp > now:
            errors.append("freshness:future")
        elif timestamp < lower:
            errors.append("freshness:too_old")

    return errors


class DedupTracker:
    """Память о принятых event_id в пределах одного запуска."""

    def __init__(self):
        self._seen: set[str] = set()

    def check_and_mark(self, event_id: str) -> bool:
        """True - дубликат (уже принят корректный с таким id). Иначе помечает."""
        if event_id in self._seen:
            return True
        self._seen.add(event_id)
        return False
