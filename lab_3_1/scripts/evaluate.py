"""Reproduce the three ROC AUC comparisons from the lab report."""
from pathlib import Path
import sys

import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import train_test_split

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import pit  # noqa: E402

SNAPSHOT = pd.Timestamp("2026-10-01")
FEATURES = pit.FEATURES
MODEL_PARAMS = {
    "max_iter": 100,
    "max_leaf_nodes": 15,
    "learning_rate": 0.1,
    "l2_regularization": 1.0,
    "random_state": 42,
}


def score(train, test):
    model = HistGradientBoostingClassifier(**MODEL_PARAMS)
    model.fit(train[FEATURES], train["label"].astype(int))
    probabilities = model.predict_proba(test[FEATURES])[:, 1]
    return roc_auc_score(test["label"].astype(int), probabilities)


def main():
    events, points = pit.load(ROOT / "data")
    correct = pit.build_dataset(points, events, SNAPSHOT)
    suspicious = pd.read_csv(ROOT / "data/suspicious_dataset.csv", parse_dates=["prediction_time"])

    train_time, valid_time = pit.time_split(
        correct, "2026-08-24", "2026-09-01", "2026-09-24"
    )
    temporal_auc = score(train_time, valid_time)

    train_random, valid_random = train_test_split(
        correct, test_size=0.2, random_state=42, stratify=correct["label"]
    )
    random_auc = score(train_random, valid_random)

    # Fair comparison: colleague rows are restricted to the exact prediction
    # points whose labels are mature in the correct dataset.
    common_keys = set(map(tuple, correct[pit.KEY].itertuples(index=False, name=None)))
    suspicious["_key"] = list(zip(suspicious["user_id"], suspicious["prediction_time"]))
    common_suspicious = suspicious[suspicious["_key"].isin(common_keys)].drop(columns="_key")
    train_bad, valid_bad = train_test_split(
        common_suspicious, test_size=0.2, random_state=42, stratify=common_suspicious["label"]
    )
    suspicious_auc = score(train_bad, valid_bad)

    print(f"Correct PIT dataset: {len(correct)} rows; positives={int(correct.label.sum())}")
    print(f"Time split: train={len(train_time)}, validation={len(valid_time)}, ROC AUC={temporal_auc:.6f}")
    print(f"Correct dataset, random 80/20 split: ROC AUC={random_auc:.6f}")
    print(f"Colleague dataset, random split on {len(common_suspicious)} common mature points: ROC AUC={suspicious_auc:.6f}")
    print(f"Model: HistGradientBoostingClassifier({MODEL_PARAMS})")


if __name__ == "__main__":
    main()
