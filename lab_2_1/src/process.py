"""Полный путь: входной файл -> accepted / quarantine / report."""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .quality_gate import DedupTracker, validate_event


def process_file(
    input_path: Path,
    accepted_path: Path,
    quarantine_path: Path,
    report_path: Path,
    now: datetime,
    max_age_hours: int = 24,
) -> dict:
    tracker = DedupTracker()
    processed = accepted = quarantined = 0
    error_counts = {"schema": 0, "range": 0, "uniqueness": 0, "freshness": 0}

    try:
        with open(input_path, "r", encoding="utf-8") as fin, open(
            accepted_path, "w", encoding="utf-8"
        ) as facc, open(quarantine_path, "w", encoding="utf-8") as fquar:

            for line in fin:
                line = line.rstrip("\n")
                if not line.strip():
                    continue
                processed += 1

                # разбор JSON
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    quarantined += 1
                    error_counts["schema"] += 1
                    fquar.write(
                        json.dumps(
                            {"event": line, "reasons": ["schema:invalid_json"]},
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
                    continue

                reasons = validate_event(event, now, max_age_hours)

                # uniqueness: проверяем только если базовая валидация прошла
                if not reasons and isinstance(event, dict):
                    eid = event.get("event_id")
                    if isinstance(eid, str) and tracker.check_and_mark(eid):
                        reasons.append("uniqueness:duplicate")

                if reasons:
                    quarantined += 1
                    groups = {r.split(":", 1)[0] for r in reasons}
                    for g in groups:
                        if g in error_counts:
                            error_counts[g] += 1
                    fquar.write(
                        json.dumps(
                            {"event": event, "reasons": reasons}, ensure_ascii=False
                        )
                        + "\n"
                    )
                else:
                    accepted += 1
                    facc.write(json.dumps(event, ensure_ascii=False) + "\n")

    except OSError as exc:
        # ошибка записи результата - это сбой, не скрываем
        raise RuntimeError(f"write_failed: {exc}") from exc

    rejected_share = quarantined / processed if processed else 0.0
    error_shares = {
        k: (v / processed if processed else 0.0) for k, v in error_counts.items()
    }
    report = {
        "processed": processed,
        "accepted": accepted,
        "quarantined": quarantined,
        "rejected_share": rejected_share,
        "error_counts": error_counts,
        "error_shares": error_shares,
    }

    try:
        with open(report_path, "w", encoding="utf-8") as frep:
            json.dump(report, frep, ensure_ascii=False, indent=2)
    except OSError as exc:
        raise RuntimeError(f"report_write_failed: {exc}") from exc

    return report


# def main():
#     root = Path(__file__).resolve().parent.parent
#     config = json.loads((root / "configs" / "config.json").read_text(encoding="utf-8"))
#     reports = root / "reports"
#     reports.mkdir(exist_ok=True)

#     now = datetime.now(timezone.utc)  # для реального запуска; в тестах now фиксирован
#     report = process_file(
#         input_path=root / "data" / "events.jsonl",
#         accepted_path=reports / "accepted.jsonl",
#         quarantine_path=reports / "quarantine.jsonl",
#         report_path=reports / "metrics.json",
#         now=now,
#         max_age_hours=config["max_age_hours"],
#     )
#     print(json.dumps(report, ensure_ascii=False, indent=2))
    
def main():
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="data/generated.jsonl")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    config = json.loads((root / "configs" / "config.json").read_text(encoding="utf-8"))
    reports = root / "reports"
    reports.mkdir(exist_ok=True)

    now = datetime.now(timezone.utc)
    report = process_file(
        input_path=(root / args.input).resolve(),
        accepted_path=reports / "accepted.jsonl",
        quarantine_path=reports / "quarantine.jsonl",
        report_path=reports / "metrics.json",
        now=now,
        max_age_hours=config["max_age_hours"],
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.exit(main())
