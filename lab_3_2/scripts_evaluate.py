"""Reproduce the lab's final metrics from the supplied CSV files.

Run from the lab root: python scripts_evaluate.py
The test set is read only here, after the labeling functions and model settings
have been fixed in src/ws.py.
"""
from pathlib import Path

import pandas as pd
from sklearn.metrics import cohen_kappa_score, f1_score

from src.ws import (
    BOLSHE, LABELS, apply_lfs, evaluate, labeling_functions, lf_summary,
    majority_vote, route_to_humans, train_end_model,
)

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"


def main():
    dev = pd.read_csv(DATA / "dev.csv")
    unlabeled = pd.read_csv(DATA / "unlabeled.csv")
    test = pd.read_csv(DATA / "test.csv")
    llm_all = pd.read_csv(DATA / "llm_labels.csv")

    lfs = labeling_functions()
    dev_matrix = apply_lfs(dev["text"], lfs)
    summary = lf_summary(dev_matrix, dev["label"])
    dev_votes = majority_vote(dev_matrix)
    dev_covered = dev_votes.notna()

    unlabeled_votes = majority_vote(apply_lfs(unlabeled["text"], lfs))
    train_mask = unlabeled_votes.notna()
    weak_model = train_end_model(unlabeled.loc[train_mask, "text"], unlabeled_votes[train_mask])
    gold_model = train_end_model(dev["text"], dev["label"])

    rule_test = majority_vote(apply_lfs(test["text"], lfs))
    gold_pred = gold_model.predict(test["text"])
    weak_pred = weak_model.predict(test["text"])

    llm = test[["review_id", "text", "label"]].merge(
        llm_all[["review_id", "llm_label"]], on="review_id", how="left", validate="one_to_one"
    )
    llm_pred = llm["llm_label"].fillna("нет ответа")
    llm_metrics = evaluate(llm["label"], llm_pred)
    kappa = cohen_kappa_score(llm["label"], llm_pred)

    routed = route_to_humans(rule_test, llm_pred)
    agreed = ~routed
    agreed_accuracy = float((rule_test[agreed] == test.loc[agreed, "label"]).mean()) if agreed.any() else float("nan")

    advice = llm["text"].str.contains(
        r"берите на размер меньше|брать на размер меньше|взяла на размер меньше",
        case=False, regex=True, na=False,
    )
    large_advice = (llm["label"] == BOLSHE) & advice
    large_advice_n = int(large_advice.sum())
    large_advice_errors = int((llm.loc[large_advice, "llm_label"] != BOLSHE).sum())

    print("=== LF SUMMARY ON DEV ===")
    print(summary.to_string(float_format=lambda x: f"{x:.3f}"))
    print(f"Majority coverage: {dev_covered.mean():.3%}")
    if dev_covered.any():
        print(f"Majority accuracy on covered dev: {(dev_votes[dev_covered] == dev.loc[dev_covered, 'label']).mean():.3%}")

    print("\n=== FINAL TEST (600 reviews) ===")
    rows = []
    for name, pred in [
        ("Rules", rule_test),
        ("Gold-only model", gold_pred),
        ("Weak-supervision model", weak_pred),
    ]:
        metrics = evaluate(test["label"], pred)
        pred_series = pd.Series(pred, index=test.index, dtype="object")
        rows.append({
            "variant": name,
            "macro_f1": metrics["macro_f1"],
            "recall_malo": metrics["recall_маломерит"],
            "recall_bolshe": metrics["recall_большемерит"],
            "recall_net": metrics["recall_нет"],
            "coverage": pred_series.notna().mean(),
            "no_answer": int(pred_series.isna().sum()),
        })
    print(pd.DataFrame(rows).to_string(index=False, float_format=lambda x: f"{x:.3f}"))
    covered_rules = pd.Series(rule_test).notna()
    if covered_rules.any():
        print(f"Rules F1 on covered reviews: {f1_score(test.loc[covered_rules, 'label'], pd.Series(rule_test)[covered_rules], labels=LABELS, average='macro', zero_division=0):.3f}")

    print("\n=== SIMULATED LLM ===")
    print(f"Metrics: {llm_metrics}")
    print(f"Cohen's kappa: {kappa:.3f}")
    print(f"Malformed/None outputs: {int(llm['llm_label'].isna().sum())}/{len(llm)}")
    print(f"Large-size advice reviews: {large_advice_n}; LLM errors: {large_advice_errors}")
    print(f"Human routing: {int(routed.sum())}/{len(routed)} ({routed.mean():.3%})")
    print(f"Source agreement: {int(agreed.sum())}/{len(agreed)} ({agreed.mean():.3%})")
    print(f"Accuracy on agreed labels: {agreed_accuracy:.3%}")

    disputed_share = float(routed.mean())
    reviews_per_month = 20_000
    annotators = 3
    seconds_per_review_per_annotator = 15
    hourly_rate = 600
    disputed_reviews = reviews_per_month * disputed_share
    person_hours = disputed_reviews * annotators * seconds_per_review_per_annotator / 3600
    cost = person_hours * hourly_rate
    print(f"Manual review: {disputed_reviews:.0f} reviews; {person_hours:.2f} person-hours; {cost:,.0f} RUB")


if __name__ == "__main__":
    main()
