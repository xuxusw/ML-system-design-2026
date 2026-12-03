import json
from pathlib import Path

import pytest

from src.process import process_file


def _write(path: Path, lines: list[dict | str]):
    with open(path, "w", encoding="utf-8") as f:
        for line in lines:
            if isinstance(line, str):
                f.write(line + "\n")
            else:
                f.write(json.dumps(line) + "\n")


def _read_jsonl(path: Path) -> list[dict]:
    return [
        json.loads(l)
        for l in path.read_text(encoding="utf-8").splitlines()
        if l.strip()
    ]


def test_full_pipeline_sample(tmp_path, now):
    inp = tmp_path / "in.jsonl"
    acc = tmp_path / "acc.jsonl"
    quar = tmp_path / "quar.jsonl"
    rep = tmp_path / "metrics.json"

    _write(
        inp,
        [
            {
                "event_id": "e1",
                "timestamp": "2026-01-01T11:55:00Z",
                "user_id": 1,
                "item_id": 1,
                "event_type": "click",
            },
            {
                "event_id": "e2",
                "timestamp": "2026-01-01T10:00:00Z",
                "user_id": 2,
                "item_id": 2,
                "event_type": "view",
            },
            {
                "event_id": "e1",
                "timestamp": "2026-01-01T11:55:00Z",
                "user_id": 1,
                "item_id": 1,
                "event_type": "click",
            },
            {
                "event_id": "e3",
                "timestamp": "2026-01-01T11:00:00Z",
                "user_id": 0,
                "item_id": 3,
                "event_type": "purchase",
            },
            {
                "event_id": "e4",
                "timestamp": "2025-12-30T11:00:00Z",
                "user_id": 4,
                "item_id": 4,
                "event_type": "view",
            },
        ],
    )

    report = process_file(inp, acc, quar, rep, now=now)

    assert report["processed"] == 5
    assert report["accepted"] == 2
    assert report["quarantined"] == 3
    assert len(_read_jsonl(acc)) == 2
    reasons = [r["reasons"] for r in _read_jsonl(quar)]
    assert any("uniqueness:duplicate" in r for r in reasons)
    assert any("range:user_id" in r for r in reasons)
    assert any("freshness:too_old" in r for r in reasons)


def test_invalid_json_line_continues(tmp_path, now):
    inp = tmp_path / "in.jsonl"
    acc = tmp_path / "acc.jsonl"
    quar = tmp_path / "quar.jsonl"
    rep = tmp_path / "metrics.json"

    _write(
        inp,
        [
            "это не json",
            {
                "event_id": "ok",
                "timestamp": "2026-01-01T11:00:00Z",
                "user_id": 1,
                "item_id": 1,
                "event_type": "view",
            },
        ],
    )
    report = process_file(inp, acc, quar, rep, now=now)

    assert report["accepted"] == 1
    assert report["quarantined"] == 1
    reasons = [r["reasons"] for r in _read_jsonl(quar)]
    assert reasons == [["schema:invalid_json"]]


def test_duplicate_wrong_then_fixed_passes(tmp_path, now):
    inp = tmp_path / "in.jsonl"
    acc = tmp_path / "acc.jsonl"
    quar = tmp_path / "quar.jsonl"
    rep = tmp_path / "metrics.json"

    bad = {
        "event_id": "x",
        "timestamp": "2026-01-01T11:00:00Z",
        "user_id": 0,
        "item_id": 1,
        "event_type": "view",
    }
    good = dict(bad, user_id=5)
    _write(inp, [bad, good])
    report = process_file(inp, acc, quar, rep, now=now)

    assert report["accepted"] == 1
    assert report["quarantined"] == 1


def test_empty_input(tmp_path, now):
    inp = tmp_path / "in.jsonl"
    acc = tmp_path / "acc.jsonl"
    quar = tmp_path / "quar.jsonl"
    rep = tmp_path / "metrics.json"
    inp.write_text("")
    report = process_file(inp, acc, quar, rep, now=now)
    assert report["processed"] == 0
    assert report["accepted"] == 0
    assert report["quarantined"] == 0
    assert report["rejected_share"] == 0.0
    assert all(v == 0.0 for v in report["error_shares"].values())


def test_write_error_raises(tmp_path, now):
    inp = tmp_path / "in.jsonl"
    _write(
        inp,
        [
            {
                "event_id": "a",
                "timestamp": "2026-01-01T11:00:00Z",
                "user_id": 1,
                "item_id": 1,
                "event_type": "view",
            }
        ],
    )
    acc = tmp_path / "missing_dir" / "acc.jsonl"  # родитель не существует - OSError
    quar = tmp_path / "quar.jsonl"
    rep = tmp_path / "metrics.json"
    with pytest.raises(RuntimeError, match="write_failed"):
        process_file(inp, acc, quar, rep, now=now)
