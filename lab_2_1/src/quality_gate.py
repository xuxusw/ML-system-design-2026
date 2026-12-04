"""Validate JSONL events and route invalid records to a quarantine."""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

GROUPS = ("schema", "range", "uniqueness", "freshness")
REQUIRED_FIELDS = ("event_id", "timestamp", "user_id", "item_id", "event_type")
ALLOWED_EVENT_TYPES = {"view", "click", "purchase"}


class ProcessingError(RuntimeError):
    """Raised when input/output processing cannot complete successfully."""


def parse_timestamp(value: Any) -> datetime:
    """Parse an ISO-8601 timestamp and require an explicit UTC offset."""
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")
    normalized = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def validate_event(event: dict[str, Any], now: datetime, max_age: timedelta) -> list[str]:
    """Return all schema, range and freshness errors for one JSON object."""
    errors: list[str] = []
    for field in REQUIRED_FIELDS:
        if field not in event:
            errors.append(f"schema:{field}_missing")

    if "event_id" in event:
        if not isinstance(event["event_id"], str):
            errors.append("schema:event_id_type")
        elif not event["event_id"].strip():
            errors.append("range:event_id_empty")

    parsed_time: datetime | None = None
    if "timestamp" in event:
        try:
            parsed_time = parse_timestamp(event["timestamp"])
        except (TypeError, ValueError, OverflowError):
            errors.append("schema:timestamp_invalid")

    for field in ("user_id", "item_id"):
        if field in event:
            value = event[field]
            if isinstance(value, bool) or not isinstance(value, int):
                errors.append(f"schema:{field}_type")
            elif value <= 0:
                errors.append(f"range:{field}")

    if "event_type" in event:
        if not isinstance(event["event_type"], str):
            errors.append("schema:event_type_type")
        elif event["event_type"] not in ALLOWED_EVENT_TYPES:
            errors.append("range:event_type")

    if parsed_time is not None:
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        current = now.astimezone(timezone.utc)
        if parsed_time > current:
            errors.append("freshness:future")
        elif parsed_time < current - max_age:
            errors.append("freshness:too_old")
    return errors


def _atomic_write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_name = handle.name
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    except OSError as exc:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)
        raise ProcessingError(f"Не удалось записать файл {path}: {exc}") from exc


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_name = handle.name
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    except OSError as exc:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)
        raise ProcessingError(f"Не удалось записать файл {path}: {exc}") from exc


def build_report(processed: int, accepted: int, quarantine: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {group: 0 for group in GROUPS}
    for item in quarantine:
        seen_groups = {reason.split(":", 1)[0] for reason in item["reasons"]}
        for group in seen_groups:
            if group in counts:
                counts[group] += 1
    rejected = len(quarantine)
    denominator = processed or 1
    return {
        "processed": processed,
        "accepted": accepted,
        "quarantined": rejected,
        "rejected_share": rejected / denominator if processed else 0.0,
        "error_counts": counts,
        "error_shares": {
            group: count / denominator if processed else 0.0 for group, count in counts.items()
        },
    }


def process_events(
    lines: list[str], now: datetime, max_age: timedelta
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    accepted: list[dict[str, Any]] = []
    quarantine: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for raw_line in lines:
        try:
            event = json.loads(raw_line)
        except json.JSONDecodeError:
            quarantine.append({"event": raw_line.rstrip("\r\n"), "reasons": ["schema:invalid_json"]})
            continue
        if not isinstance(event, dict):
            quarantine.append({"event": event, "reasons": ["schema:event_not_object"]})
            continue

        reasons = validate_event(event, now, max_age)
        # Only a fully valid first occurrence reserves its ID. Invalid rows never
        # block a corrected row with the same event_id.
        event_id = event.get("event_id")
        if not reasons and isinstance(event_id, str):
            if event_id in seen_ids:
                reasons.append("uniqueness:duplicate_event_id")
            else:
                seen_ids.add(event_id)

        if reasons:
            quarantine.append({"event": event, "reasons": reasons})
        else:
            accepted.append(event)

    return accepted, quarantine, build_report(len(lines), len(accepted), quarantine)


def load_config(path: Path) -> timedelta:
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
        hours = config["max_age_hours"]
        if isinstance(hours, bool) or not isinstance(hours, (int, float)) or hours <= 0:
            raise ValueError("max_age_hours должен быть положительным числом")
        return timedelta(hours=hours)
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ProcessingError(f"Не удалось прочитать конфигурацию {path}: {exc}") from exc


def run_pipeline(
    input_path: Path,
    accepted_path: Path,
    quarantine_path: Path,
    report_path: Path,
    now: datetime,
    max_age: timedelta,
) -> dict[str, Any]:
    try:
        lines = input_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ProcessingError(f"Не удалось прочитать входной файл {input_path}: {exc}") from exc
    accepted, quarantine, report = process_events(lines, now, max_age)
    # Remove a stale report first: its presence after this run must not imply
    # success if writing one of the new output files fails.
    try:
        report_path.unlink(missing_ok=True)
    except OSError as exc:
        raise ProcessingError(f"Не удалось подготовить файл отчёта {report_path}: {exc}") from exc
    # The new report is written last: its presence denotes a completed run.
    _atomic_write_jsonl(accepted_path, accepted)
    _atomic_write_jsonl(quarantine_path, quarantine)
    _atomic_write_json(report_path, report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="JSONL event quality gate")
    parser.add_argument("--input", type=Path, default=Path("data/events.jsonl"))
    parser.add_argument("--accepted", type=Path, default=Path("reports/accepted.jsonl"))
    parser.add_argument("--quarantine", type=Path, default=Path("reports/quarantine.jsonl"))
    parser.add_argument("--report", type=Path, default=Path("reports/quality.json"))
    parser.add_argument("--config", type=Path, default=Path("configs/quality.json"))
    parser.add_argument("--now", help="Фиксированное время ISO-8601; по умолчанию текущее UTC")
    args = parser.parse_args()
    try:
        now = parse_timestamp(args.now) if args.now else datetime.now(timezone.utc)
        report = run_pipeline(
            args.input,
            args.accepted,
            args.quarantine,
            args.report,
            now,
            load_config(args.config),
        )
    except (ProcessingError, ValueError) as exc:
        parser.exit(1, f"Ошибка quality gate: {exc}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
