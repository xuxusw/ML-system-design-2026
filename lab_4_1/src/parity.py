"""Offline/online feature parity implementation."""
import json
import math
from datetime import datetime, timedelta, timezone

import pandas as pd

MOSCOW = timezone(timedelta(hours=3))
FLOAT_FIELDS = {"minutes_since_last_view", "price_rub", "hour_sin", "hour_cos"}
FIELDS = ["views_24h", "views_cat_24h", "minutes_since_last_view", "price_rub", "category", "hour_sin", "hour_cos"]


def parse_ts(value):
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware")
        return value.astimezone(timezone.utc)
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)


def make_features(user_events, item, as_of, vocab):
    """Pure feature calculation shared by batch and request paths."""
    cutoff = parse_ts(as_of)
    start = cutoff - timedelta(hours=24)
    unique = {}
    for event in user_events:
        event_time = parse_ts(event["event_time"])
        ingested_at = parse_ts(event["ingested_at"])
        if event_time < cutoff and ingested_at <= cutoff:
            # One logical event even if delivered more than once. Keep older
            # history for recency, but count only events inside the 24h window.
            unique.setdefault(event["event_id"], (event_time, event.get("category")))
    eligible = list(unique.values())
    selected = [(t, c) for t, c in eligible if start <= t < cutoff]
    category = item.get("category")
    count = len(selected)
    cat_count = sum(1 for _, event_category in selected if event_category == category)
    last = max((t for t, _ in eligible), default=None)
    # last = max((t for t, _ in selected), default=None)
    minutes = None if last is None else (cutoff - last).total_seconds() / 60.0
    moscow_hour = cutoff.astimezone(MOSCOW).hour
    angle = 2.0 * math.pi * moscow_hour / 24.0
    return {
        "views_24h": count,
        "views_cat_24h": cat_count,
        "minutes_since_last_view": minutes,
        "price_rub": float(item["price_rub"]),
        "category": category if category in vocab else "OTHER",
        "hour_sin": math.sin(angle),
        "hour_cos": math.cos(angle),
    }


def load(data_dir):
    events = pd.read_csv(f"{data_dir}/events.csv", encoding="utf-8")
    items = pd.read_csv(f"{data_dir}/items.csv", encoding="utf-8")
    requests = pd.read_csv(f"{data_dir}/requests.csv", dtype={"app_version": str}, encoding="utf-8")
    with open(f"{data_dir}/vocab.json", encoding="utf-8") as fh:
        vocab = set(json.load(fh)["category"])
    online = {}
    with open(f"{data_dir}/online_log.jsonl", encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            online[row["request_id"]] = row["features"]
    return events, items, requests, vocab, online


def batch_features(events, items, requests, vocab):
    """Offline path: features for every request, keyed by request_id."""
    by_user = {u: g.to_dict("records") for u, g in events.groupby("user_id")}
    item_by_id = items.set_index("item_id").to_dict("index")
    return {r.request_id: make_features(by_user.get(r.user_id, []), item_by_id[r.item_id], r.as_of, vocab)
            for r in requests.itertuples()}


def compare(offline, online, atol=1e-6, rtol=1e-5):
    """Return (field, offline, online) for each differing field."""
    mismatches = []
    for field in sorted(set(offline) | set(online)):
        if field not in offline:
            mismatches.append((field, "", online[field]))
            continue
        if field not in online:
            mismatches.append((field, offline[field], ""))
            continue
        a, b = offline[field], online[field]
        if a is None or b is None:
            equal = a is None and b is None
        elif field in FLOAT_FIELDS:
            try:
                equal = math.isclose(float(a), float(b), rel_tol=rtol, abs_tol=atol)
            except (TypeError, ValueError):
                equal = False
        else:
            equal = a == b
        if not equal:
            mismatches.append((field, a, b))
    return mismatches


def parity_report(offline, online, atol=1e-6, rtol=1e-5):
    """Summarize request and per-feature parity, retaining up to ten examples."""
    request_ids = sorted(set(offline) | set(online))
    by_field = {}
    max_error = {field: 0.0 for field in FLOAT_FIELDS}
    examples = []
    mismatched_requests = 0
    for request_id in request_ids:
        left, right = offline.get(request_id, {}), online.get(request_id, {})
        # Track numerical drift for every float feature, including values within tolerance.
        for field in FLOAT_FIELDS:
            if field in left and field in right and left[field] is not None and right[field] is not None:
                try:
                    error = abs(float(left[field]) - float(right[field]))
                    if math.isfinite(error):
                        max_error[field] = max(max_error[field], error)
                except (TypeError, ValueError):
                    pass
        diffs = compare(left, right, atol=atol, rtol=rtol)
        if diffs:
            mismatched_requests += 1
        for field, a, b in diffs:
            by_field[field] = by_field.get(field, 0) + 1
            if len(examples) < 10:
                examples.append({"request_id": request_id, "field": field, "offline": a, "online": b})
    return {
        "requests": len(request_ids),
        "mismatched_requests": mismatched_requests,
        "mismatches_by_field": dict(sorted(by_field.items())),
        "max_abs_error": {k: max_error[k] for k in sorted(max_error)},
        "examples": examples,
    }
