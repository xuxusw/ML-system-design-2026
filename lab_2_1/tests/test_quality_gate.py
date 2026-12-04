import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.quality_gate import (
    ProcessingError,
    build_report,
    parse_timestamp,
    process_events,
    run_pipeline,
    validate_event,
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
BASE = {
    "event_id": "evt-1",
    "timestamp": "2026-01-01T11:55:00Z",
    "user_id": 1,
    "item_id": 2,
    "event_type": "click",
}
AGE = timedelta(hours=24)


def line(event):
    return json.dumps(event)


def test_valid_event_is_accepted():
    accepted, quarantine, report = process_events([line(BASE)], NOW, AGE)
    assert accepted == [BASE]
    assert quarantine == []
    assert report["accepted"] == 1


def test_missing_required_field_has_specific_reason():
    event = {key: value for key, value in BASE.items() if key != "timestamp"}
    errors = validate_event(event, NOW, AGE)
    assert "schema:timestamp_missing" in errors


def test_unparseable_timestamp_is_quarantined_and_next_row_processed():
    invalid = {**BASE, "event_id": "bad", "timestamp": "not-a-date"}
    valid = {**BASE, "event_id": "good"}
    accepted, quarantine, report = process_events([line(invalid), line(valid)], NOW, AGE)
    assert [item["event_id"] for item in accepted] == ["good"]
    assert quarantine[0]["reasons"] == ["schema:timestamp_invalid"]
    assert report["processed"] == 2


def test_duplicate_event_id_only_accepts_first_valid_record():
    duplicate = {**BASE, "item_id": 99}
    accepted, quarantine, _ = process_events([line(BASE), line(duplicate)], NOW, AGE)
    assert len(accepted) == 1
    assert quarantine[0]["reasons"] == ["uniqueness:duplicate_event_id"]


def test_invalid_record_does_not_reserve_event_id():
    invalid_first = {**BASE, "user_id": 0}
    fixed_second = {**BASE, "user_id": 7}
    accepted, quarantine, _ = process_events([line(invalid_first), line(fixed_second)], NOW, AGE)
    assert accepted == [fixed_second]
    assert "range:user_id" in quarantine[0]["reasons"]


def test_future_timestamp_is_rejected():
    event = {**BASE, "timestamp": "2026-01-01T12:00:00.000001Z"}
    assert "freshness:future" in validate_event(event, NOW, AGE)


def test_exact_freshness_boundary_passes_and_one_microsecond_older_fails():
    boundary = {**BASE, "timestamp": "2025-12-31T12:00:00Z"}
    too_old = {**BASE, "timestamp": "2025-12-31T11:59:59.999999Z"}
    assert validate_event(boundary, NOW, AGE) == []
    assert "freshness:too_old" in validate_event(too_old, NOW, AGE)


def test_empty_input_has_zero_counts_and_shares():
    accepted, quarantine, report = process_events([], NOW, AGE)
    assert accepted == [] and quarantine == []
    assert report["processed"] == report["accepted"] == report["quarantined"] == 0
    assert report["rejected_share"] == 0.0
    assert set(report["error_shares"].values()) == {0.0}


def test_invalid_json_is_preserved_as_text_and_processing_continues():
    accepted, quarantine, report = process_events(["{broken", line(BASE)], NOW, AGE)
    assert accepted == [BASE]
    assert quarantine == [{"event": "{broken", "reasons": ["schema:invalid_json"]}]
    assert report["processed"] == 2


def test_non_object_json_is_quarantined():
    _, quarantine, _ = process_events(["[]"], NOW, AGE)
    assert quarantine[0]["reasons"] == ["schema:event_not_object"]


def test_bool_is_not_accepted_as_integer_id():
    event = {**BASE, "user_id": True}
    assert "schema:user_id_type" in validate_event(event, NOW, AGE)


def test_timestamp_without_timezone_is_invalid():
    with pytest.raises(ValueError):
        parse_timestamp("2026-01-01T11:55:00")


def test_report_counts_each_group_once_per_quarantined_record():
    quarantine = [{"event": {}, "reasons": ["schema:a", "schema:b", "range:user_id"]}]
    report = build_report(2, 1, quarantine)
    assert report["error_counts"] == {"schema": 1, "range": 1, "uniqueness": 0, "freshness": 0}
    assert report["error_shares"]["schema"] == 0.5


def test_full_file_pipeline_writes_three_outputs(tmp_path: Path):
    source = tmp_path / "input.jsonl"
    source.write_text(line(BASE) + "\n{bad\n", encoding="utf-8")
    accepted = tmp_path / "out" / "accepted.jsonl"
    quarantine = tmp_path / "out" / "quarantine.jsonl"
    report_path = tmp_path / "out" / "metrics.json"
    report = run_pipeline(source, accepted, quarantine, report_path, NOW, AGE)
    assert report["processed"] == 2
    assert len(accepted.read_text(encoding="utf-8").splitlines()) == 1
    saved_quarantine = [json.loads(row) for row in quarantine.read_text(encoding="utf-8").splitlines()]
    assert saved_quarantine[0]["reasons"] == ["schema:invalid_json"]
    assert json.loads(report_path.read_text(encoding="utf-8"))["quarantined"] == 1


def test_output_write_error_raises_and_no_success_report(tmp_path: Path):
    source = tmp_path / "input.jsonl"
    source.write_text(line(BASE) + "\n", encoding="utf-8")
    # A directory at the destination path forces os.replace to fail.
    accepted = tmp_path / "accepted.jsonl"
    accepted.mkdir()
    report_path = tmp_path / "metrics.json"
    report_path.write_text("stale report", encoding="utf-8")
    with pytest.raises(ProcessingError, match="Не удалось записать файл"):
        run_pipeline(source, accepted, tmp_path / "q.jsonl", report_path, NOW, AGE)
    assert not report_path.exists()
