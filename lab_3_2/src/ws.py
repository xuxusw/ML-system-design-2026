"""Weak-supervision pipeline for shoe-size complaints.

Run the test suite from this directory with ``pytest -q tests``.
"""
import re

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, recall_score
from sklearn.pipeline import make_pipeline

MALO, BOLSHE, NET, ABSTAIN = "маломерит", "большемерит", "нет", None
LABELS = [MALO, BOLSHE, NET]


def rule(label, pattern):
    """Helper: a labeling function that votes `label` when the regex matches and abstains otherwise."""
    regex = re.compile(pattern, re.IGNORECASE)

    def lf(text):
        return label if regex.search(text) else ABSTAIN

    lf.__name__ = f"lf_{label}_{len(pattern)}"
    return lf


def labeling_functions():
    """Return high-precision rules for too-small, too-large, and no-size-issue reviews.

    Rules deliberately use contextual phrases: advice to take a larger/smaller size is
    interpreted as a size complaint, while ``ребёнок вырос, теперь малы`` is not.
    The broad negative rule abstains whenever an explicit size-complaint cue occurs.
    """
    lfs = [
        rule(MALO, r"маломер\w*|жмут в (?:пальцах|подъ[её]ме)|тесн(?:ые|оваты) в носке|пальцы упираются в носок|еле налезли|давят по бокам|малы, хотя брала свой размер|сидят впритык|нат[её]рли мизинцы|по стельке короче, чем заявлено"),
        rule(MALO, r"надо было брать на размер больше|берите на размер больше"),
        rule(BOLSHE, r"большемер\w*|велики|великоваты|нога болтается|пятка вылетает|слетают с ноги|огромные, как лыжи|впереди оста[её]тся место на палец|пришлось подкладывать стельку|по стельке длиннее, чем в таблице|в сво[её]м размере как ласты"),
        rule(BOLSHE, r"берите на размер меньше|взяла на размер меньше и не пожалела"),
        rule(NET, r"(?is)^(?!.*(?:маломер|жмут в|тесн(?:ые|оваты)|пальцы упираются|еле налезли|давят по бокам|малы, хотя брала свой размер|сидят впритык|нат[её]рли мизинцы|по стельке короче|надо было брать на размер больше|берите на размер больше|большемер|велики|великоваты|болтается на ноге|пятка вылетает|слетают с ноги|огромные, как лыжи|место на палец|подкладывать стельку|по стельке длиннее|как ласты|берите на размер меньше|взяла на размер меньше)).*$"),
    ]
    names = ["malo_complaint", "malo_size_advice", "bolshe_complaint", "bolshe_size_advice", "no_size_complaint"]
    for lf, name in zip(lfs, names):
        lf.__name__ = name
    return lfs


def apply_lfs(texts, lfs):
    """Label matrix: rows are texts, columns are labeling function names, None means abstain."""
    return pd.DataFrame({lf.__name__: [lf(t) for t in texts] for lf in lfs})


def lf_summary(matrix, gold):
    """Summarize LF coverage, overlap, conflict, and accuracy.

    All rates except accuracy use the full input row count as denominator. Accuracy
    uses only rows where the LF voted and is NaN for an LF that never votes.
    """
    if len(matrix) != len(gold):
        raise ValueError("matrix and gold must have equal length")
    if not matrix.index.equals(gold.index):
        raise ValueError("matrix and gold must have identical indexes")

    n_rows = len(matrix)
    votes = matrix.notna()
    row_overlap = votes.sum(axis=1) > 1
    row_conflict = matrix.nunique(axis=1, dropna=True) > 1
    rows = []
    for col in matrix.columns:
        voted = votes[col]
        coverage = float(voted.mean()) if n_rows else 0.0
        overlap = float((voted & row_overlap).mean()) if n_rows else 0.0
        conflict = float((voted & row_conflict).mean()) if n_rows else 0.0
        accuracy = (float((matrix.loc[voted, col] == gold.loc[voted]).mean())
                    if voted.any() else float("nan"))
        rows.append((coverage, overlap, conflict, accuracy))
    return pd.DataFrame(
        rows, index=matrix.columns,
        columns=["coverage", "overlap", "conflict", "accuracy"],
    )


def majority_vote(matrix):
    """Return the unique most frequent non-abstain label in each row.

    Abstentions are ignored. Rows with no votes or a tie return ``None``.
    """
    results = []
    for _, row in matrix.iterrows():
        counts = row.dropna().value_counts()
        if counts.empty or (counts == counts.max()).sum() != 1:
            results.append(None)
        else:
            results.append(counts.idxmax())
    return pd.Series(results, index=matrix.index, dtype="object")


def train_end_model(texts, labels):
    model = make_pipeline(
        TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), min_df=2, sublinear_tf=True),
        LogisticRegression(max_iter=2000, C=10),
    )
    return model.fit(list(texts), list(labels))


def evaluate(y_true, y_pred):
    """Macro F1 and recall per class. A missing prediction counts as an error."""
    y_pred = [p if p is not None and not pd.isna(p) and p in LABELS else "нет ответа" for p in y_pred]
    recall = recall_score(y_true, y_pred, labels=LABELS, average=None, zero_division=0)
    return {"macro_f1": f1_score(y_true, y_pred, labels=LABELS, average="macro", zero_division=0),
            **{f"recall_{label}": r for label, r in zip(LABELS, recall)}}


def route_to_humans(weak_labels, llm_labels):
    """Return True where either source abstains or the sources disagree."""
    weak = list(weak_labels)
    llm = list(llm_labels)
    if len(weak) != len(llm):
        raise ValueError("weak_labels and llm_labels must have equal length")

    def missing(value):
        return value is None or (not isinstance(value, (list, tuple, dict)) and pd.isna(value))

    return np.fromiter(
        (missing(a) or missing(b) or a != b for a, b in zip(weak, llm)),
        dtype=bool, count=len(weak),
    )
