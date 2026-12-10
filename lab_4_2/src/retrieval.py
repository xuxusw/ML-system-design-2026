"""Exact cosine retrieval and a simple spherical IVF index."""
import json
import time
import numpy as np


def load(data_dir):
    items = np.load(f"{data_dir}/items.npy")
    queries = np.load(f"{data_dir}/queries.npy")
    with open(f"{data_dir}/items_meta.json", encoding="utf-8") as f:
        items_meta = json.load(f)
    with open(f"{data_dir}/queries_meta.json", encoding="utf-8") as f:
        queries_meta = json.load(f)
    return items, queries, items_meta, queries_meta


def check_compatible(index_meta, query_meta):
    for key in ("encoder", "version", "dim", "metric"):
        if key not in index_meta or key not in query_meta or index_meta[key] != query_meta[key]:
            raise ValueError(f"Incompatible embedding metadata: {key}")


def normalize(X):
    """Return float64 L2-normalized rows and validity mask; invalid rows remain zero."""
    X = np.asarray(X)
    if X.ndim != 2:
        raise ValueError("X must be a 2-D array")
    Y = np.zeros(X.shape, dtype=np.float64)
    finite = np.isfinite(X).all(axis=1)
    # Scale before norm to avoid overflow for very large finite values.
    for i in np.flatnonzero(finite):
        row = np.asarray(X[i], dtype=np.float64)
        scale = np.max(np.abs(row)) if row.size else 0.0
        if scale == 0 or not np.isfinite(scale):
            continue
        scaled = row / scale
        norm = np.linalg.norm(scaled)
        if norm > 0 and np.isfinite(norm):
            Y[i] = scaled / norm
    valid = finite & (np.linalg.norm(Y, axis=1) > 0)
    return Y, valid


def _validate_k(k):
    if not isinstance(k, (int, np.integer)) or k < 1:
        raise ValueError("k must be a positive integer")


def exact_topk(Q, X, k):
    """Cosine top-k; ties use ascending original item index. Missing slots are -1."""
    _validate_k(k)
    Qn, qvalid = normalize(Q)
    Xn, xvalid = normalize(X)
    if Qn.shape[1] != Xn.shape[1]:
        raise ValueError("Query and item dimensions differ")
    if not np.all(qvalid):
        raise ValueError("Queries must contain finite, non-zero vectors")
    ids = np.flatnonzero(xvalid)
    out = np.full((len(Qn), k), -1, dtype=int)
    if not len(ids):
        return out
    sims = Qn @ Xn[ids].T
    for qi, row in enumerate(sims):
        # lexsort's last key is primary: descending score, then ascending item id.
        order = np.lexsort((ids, -row))[:k]
        chosen = ids[order]
        out[qi, :len(chosen)] = chosen
    return out


class IVFIndex:
    """Spherical k-means IVF. Search visits only the selected inverted lists."""
    def __init__(self, n_lists=64, n_iter=10, seed=0):
        if n_lists < 1 or n_iter < 1:
            raise ValueError("n_lists and n_iter must be positive")
        self.n_lists, self.n_iter, self.seed = int(n_lists), int(n_iter), int(seed)
        self.is_fitted = False

    def fit(self, X):
        Xn, valid = normalize(X)
        self.dim_ = Xn.shape[1]
        self.original_size_ = len(Xn)
        self.valid_ids_ = np.flatnonzero(valid)
        self.vectors_ = Xn[self.valid_ids_]
        if len(self.vectors_) == 0:
            raise ValueError("Cannot fit IVF on an empty valid catalogue")
        self.n_lists_ = min(self.n_lists, len(self.vectors_))
        rng = np.random.default_rng(self.seed)
        # Spherical k-means++ initialization.
        centers = [self.vectors_[rng.integers(len(self.vectors_))]]
        closest = 1.0 - self.vectors_ @ centers[0]
        for _ in range(1, self.n_lists_):
            weights = np.maximum(closest, 0) ** 2
            if weights.sum() <= 0:
                candidate = int(rng.integers(len(self.vectors_)))
            else:
                candidate = int(rng.choice(len(self.vectors_), p=weights / weights.sum()))
            centers.append(self.vectors_[candidate])
            closest = np.minimum(closest, 1.0 - self.vectors_ @ centers[-1])
        centers = np.asarray(centers, dtype=float)
        for _ in range(self.n_iter):
            sims = self.vectors_ @ centers.T
            labels = np.argmax(sims, axis=1)
            new_centers = centers.copy()
            for j in range(self.n_lists_):
                members = self.vectors_[labels == j]
                if len(members):
                    mean = members.mean(axis=0)
                    norm = np.linalg.norm(mean)
                    if norm > 0:
                        new_centers[j] = mean / norm
                    else:
                        new_centers[j] = self.vectors_[rng.integers(len(self.vectors_))]
                else:
                    # Re-seed empty clusters from a catalogue vector.
                    new_centers[j] = self.vectors_[rng.integers(len(self.vectors_))]
            centers = new_centers
        labels = np.argmax(self.vectors_ @ centers.T, axis=1)
        self.centroids_ = centers
        self.lists_ = [self.valid_ids_[labels == j] for j in range(self.n_lists_)]
        self._catalog_normalized_ = Xn
        self.is_fitted = True
        return self

    def search(self, Q, k, nprobe=8):
        if not self.is_fitted:
            raise RuntimeError("Call fit before search")
        _validate_k(k)
        if not isinstance(nprobe, (int, np.integer)) or nprobe < 1:
            raise ValueError("nprobe must be a positive integer")
        Qn, qvalid = normalize(Q)
        if Qn.shape[1] != self.dim_:
            raise ValueError("Query and index dimensions differ")
        if not np.all(qvalid):
            raise ValueError("Queries must contain finite, non-zero vectors")
        nprobe = min(int(nprobe), self.n_lists_)
        results = []
        for q in Qn:
            nearest = np.argsort(-(self.centroids_ @ q), kind="stable")[:nprobe]
            candidates = np.concatenate([self.lists_[j] for j in nearest])
            if len(candidates) == 0:
                results.append(np.empty(0, dtype=int))
                continue
            scores = self._catalog_normalized_[candidates] @ q
            order = np.lexsort((candidates, -scores))[:k]
            results.append(candidates[order])
        return results


def recall_at_k(approx, exact):
    if len(approx) != len(exact):
        raise ValueError("approx and exact must contain the same number of queries")
    recalls = []
    for a, e in zip(approx, exact):
        e = np.asarray(e)
        e = e[e >= 0]
        a = np.asarray(a)
        a = a[a >= 0]
        if len(e) == 0:
            recalls.append(1.0)
        else:
            recalls.append(len(set(a.tolist()).intersection(e.tolist())) / len(e))
    return float(np.mean(recalls)) if recalls else 0.0


def benchmark(items, queries, k=10, n_lists=64, nprobes=(1, 2, 4, 8, 16)):
    exact = exact_topk(queries, items, k)
    index = IVFIndex(n_lists=n_lists, seed=0).fit(items)
    # Warm-up each code path, then time repeated full query batches.
    index.search(queries[:min(10, len(queries))], k, min(1, index.n_lists_))
    rows = []
    for nprobe in nprobes:
        index.search(queries[:min(10, len(queries))], k, nprobe)
        repeats = 5
        samples = []
        approx = None
        for _ in range(repeats):
            start = time.perf_counter()
            approx = index.search(queries, k, nprobe)
            samples.append((time.perf_counter() - start) * 1000 / len(queries))
        rows.append({"nprobe": int(nprobe), "recall_at_k": round(recall_at_k(approx, exact), 6),
                     "ms_per_query": round(float(np.mean(samples)), 6),
                     "repeats": repeats, "aggregation": "arithmetic mean of 5 full-batch timings"})
    return rows
