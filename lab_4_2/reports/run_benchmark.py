"""Reproduce reports/benchmark.json from the bundled deterministic dataset."""
import json
import os
import platform
import time
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from src.retrieval import IVFIndex, benchmark, exact_topk, load, recall_at_k


def cpu_model():
    try:
        with open('/proc/cpuinfo', encoding='utf-8') as f:
            for line in f:
                if line.lower().startswith('model name'):
                    return line.split(':', 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or 'not reported'


def main():
    items, queries, _, _ = load('data')
    start = time.perf_counter()
    IVFIndex(n_lists=64, n_iter=10, seed=0).fit(items)
    fit_seconds = time.perf_counter() - start

    exact_topk(queries[:5], items, 10)  # warm-up
    exact_samples = []
    for _ in range(5):
        start = time.perf_counter()
        exact = exact_topk(queries, items, 10)
        exact_samples.append((time.perf_counter() - start) * 1000 / len(queries))

    rows = benchmark(items, queries, k=10, n_lists=64,
                     nprobes=(1, 2, 4, 8, 16))
    norms = np.linalg.norm(items, axis=1)
    valid = np.isfinite(items).all(axis=1) & (norms > 0)
    ids = np.flatnonzero(valid)
    raw_scores = queries @ items[ids].T
    raw_top = [ids[np.lexsort((ids, -row))[:10]] for row in raw_scores]

    report = {
        'dataset': {'items': len(items), 'queries': len(queries),
                    'dimension': int(items.shape[1]), 'invalid_item_rows': int((~valid).sum()),
                    'n_lists': 64, 'k': 10, 'seed': 0},
        'ivf': {'fit_seconds': round(fit_seconds, 6), 'n_iter': 10, 'rows': rows},
        'exact': {'ms_per_query_mean_5_repeats': round(float(np.mean(exact_samples)), 6),
                  'repeats': 5, 'aggregation': 'arithmetic mean of 5 full-batch timings'},
        'dot_product': {'top10_overlap_recall_vs_cosine': round(recall_at_k(raw_top, exact), 6),
                        'interpretation': 'raw dot product ranks by direction and vector magnitude; cosine removes magnitude by L2 normalization'},
        'vector_norms': {'min': float(norms.min()), 'median': float(np.median(norms)),
                         'mean': float(norms.mean()), 'max': float(norms.max())},
        'environment': {'python': platform.python_version(), 'numpy': np.__version__,
                        'platform': platform.platform(), 'processor': cpu_model(),
                        'cpu_count_visible': os.cpu_count(),
                        'timing': 'perf_counter; 5 repetitions; full query batch; warm-up before timed batches; arithmetic mean; fit measured separately'}
    }
    os.makedirs('reports', exist_ok=True)
    with open('reports/benchmark.json', 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
