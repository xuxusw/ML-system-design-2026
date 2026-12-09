"""Point-in-time dataset construction with delayed event ingestion and labels."""
import pandas as pd

KEY = ["user_id", "prediction_time"]
FEATURES = ["views_7d", "carts_7d", "orders_30d", "days_since_last_order"]
AUDIT_COLUMNS = FEATURES + ["label"]


def load(data_dir):
    events = pd.read_csv(f"{data_dir}/events.csv", parse_dates=["event_time", "ingested_at"])
    points = pd.read_csv(f"{data_dir}/prediction_points.csv", parse_dates=["prediction_time"])
    return events, points


def _normalise(points, events):
    points = points.copy()
    events = events.copy()
    points["prediction_time"] = pd.to_datetime(points["prediction_time"])
    events["event_time"] = pd.to_datetime(events["event_time"])
    events["ingested_at"] = pd.to_datetime(events["ingested_at"])
    return points, events


def build_features(points, events):
    """Build one row per point using only events already observable at that point."""
    points, events = _normalise(points, events)
    rows = []
    events_by_user = {user: group for user, group in events.groupby("user_id", sort=False)}
    empty = events.iloc[0:0]
    for point in points[KEY].itertuples(index=False, name=None):
        user_id, prediction_time = point
        user_history = events_by_user.get(user_id, empty)
        user_events = user_history[
            (user_history["event_time"] < prediction_time)
            & (user_history["ingested_at"] <= prediction_time)
        ]
        last_7d = user_events[user_events["event_time"] >= prediction_time - pd.Timedelta(days=7)]
        last_30d = user_events[user_events["event_time"] >= prediction_time - pd.Timedelta(days=30)]
        orders = last_30d[last_30d["event_type"] == "order"]
        all_orders = user_events[user_events["event_type"] == "order"]
        last_order = all_orders["event_time"].max() if not all_orders.empty else pd.NaT
        days_since = (
            (prediction_time - last_order).total_seconds() / 86400.0
            if pd.notna(last_order) else float("nan")
        )
        rows.append({
            "user_id": user_id,
            "prediction_time": prediction_time,
            "views_7d": int((last_7d["event_type"] == "view").sum()),
            "carts_7d": int((last_7d["event_type"] == "cart").sum()),
            "orders_30d": int((orders["event_type"] == "order").sum()),
            "days_since_last_order": days_since,
        })
    return pd.DataFrame(rows, columns=KEY + FEATURES)


def build_labels(points, events, snapshot_time, horizon=pd.Timedelta(days=7), label_delay=pd.Timedelta(days=1)):
    """Create nullable labels only after the outcome window and delivery grace period close."""
    points, events = _normalise(points, events)
    snapshot_time = pd.Timestamp(snapshot_time)
    horizon = pd.Timedelta(horizon)
    label_delay = pd.Timedelta(label_delay)
    rows = []
    orders_by_user = {
        user: group for user, group in events[events["event_type"] == "order"].groupby("user_id", sort=False)
    }
    empty_orders = events.iloc[0:0]
    for user_id, prediction_time in points[KEY].itertuples(index=False, name=None):
        mature = prediction_time + horizon + label_delay <= snapshot_time
        if not mature:
            label = pd.NA
        else:
            user_orders = orders_by_user.get(user_id, empty_orders)
            matched = user_orders[
                (user_orders["event_time"] > prediction_time)
                & (user_orders["event_time"] <= prediction_time + horizon)
                & (user_orders["ingested_at"] <= snapshot_time)
            ]
            label = int(not matched.empty)
        rows.append({"user_id": user_id, "prediction_time": prediction_time, "label": label})
    result = pd.DataFrame(rows, columns=KEY + ["label"])
    result["label"] = result["label"].astype("Int64")
    return result


def build_dataset(points, events, snapshot_time):
    features = build_features(points, events)
    labels = build_labels(points, events, snapshot_time)
    dataset = features.merge(labels, on=KEY, how="inner", validate="one_to_one")
    return dataset.loc[dataset["label"].notna()].reset_index(drop=True)


def time_split(dataset, train_end, valid_start, valid_end):
    train_end, valid_start, valid_end = map(pd.Timestamp, (train_end, valid_start, valid_end))
    if valid_start - train_end < pd.Timedelta(days=8):
        raise ValueError("Validation must start at least 8 days after train_end.")
    if valid_end <= valid_start:
        raise ValueError("valid_end must be later than valid_start.")
    times = pd.to_datetime(dataset["prediction_time"])
    train = dataset.loc[times < train_end].copy()
    valid = dataset.loc[(times >= valid_start) & (times < valid_end)].copy()
    return train.reset_index(drop=True), valid.reset_index(drop=True)


def leakage_audit(dataset, events, snapshot_time):
    """Return cell-level differences between supplied values and a PIT rebuild."""
    if dataset.empty:
        return pd.DataFrame(columns=KEY + ["column", "expected", "actual"])
    points = dataset[KEY].drop_duplicates().copy()
    expected_features = build_features(points, events)
    expected_labels = build_labels(points, events, snapshot_time)
    expected = expected_features.merge(expected_labels, on=KEY, validate="one_to_one")
    actual = dataset.copy()
    actual["prediction_time"] = pd.to_datetime(actual["prediction_time"])
    expected = expected.set_index(KEY)
    actual = actual.set_index(KEY)
    findings = []
    for key in expected.index:
        for column in AUDIT_COLUMNS:
            exp = expected.at[key, column]
            if column not in actual.columns:
                act = pd.NA
                mismatch = True
            else:
                act = actual.at[key, column]
                exp_missing = pd.isna(exp)
                act_missing = pd.isna(act)
                mismatch = not (exp_missing and act_missing) and (
                    exp_missing != act_missing or (not exp_missing and exp != act)
                )
            if mismatch:
                findings.append({
                    "user_id": key[0], "prediction_time": key[1],
                    "column": column, "expected": exp, "actual": act,
                })
    return pd.DataFrame(findings, columns=KEY + ["column", "expected", "actual"])
