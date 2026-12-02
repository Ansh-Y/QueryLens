"""Reproducible DSA micro-benchmarks comparing QueryLens custom algorithms vs naive baselines."""

import random
import time

from analyzer.algorithms import (
    LRUCache,
    SlidingWindowLatencyDetector,
    SQLAutocompleteTrie,
    TopKSlowQueries,
)
from analyzer.execution_plan.plan_parser import parse_explain_json
from analyzer.execution_plan.plan_tree import compute_subtree_metrics


def bench_lru_cache(n_ops: int = 20000, capacity: int = 2048) -> None:
    rng = random.Random(42)
    keys = [f"k_{rng.randint(0, capacity * 3)}" for _ in range(n_ops)]

    # Custom O(1) Hash Map + Doubly Linked List LRU
    lru: LRUCache[str, int] = LRUCache(capacity=capacity)
    t0 = time.perf_counter()
    for i, k in enumerate(keys):
        if lru.get(k) is None:
            lru.put(k, i)
    t1 = time.perf_counter()
    lru_ms = (t1 - t0) * 1000

    # Naive list-based LRU (O(capacity) index/pop)
    naive_keys: list[str] = []
    naive_map: dict[str, int] = {}
    t2 = time.perf_counter()
    for i, k in enumerate(keys):
        if k in naive_map:
            naive_keys.remove(k)
            naive_keys.append(k)
        else:
            if len(naive_keys) >= capacity:
                oldest = naive_keys.pop(0)
                del naive_map[oldest]
            naive_map[k] = i
            naive_keys.append(k)
    t3 = time.perf_counter()
    naive_ms = (t3 - t2) * 1000

    print(
        f"[LRU Cache] N={n_ops}, cap={capacity}: custom_O1={lru_ms:.2f} ms, "
        f"naive_list={naive_ms:.2f} ms, speedup={naive_ms / max(lru_ms, 0.001):.2f}x"
    )


def bench_top_k(n_events: int = 50000, k: int = 10, snapshot_every: int = 250) -> None:
    rng = random.Random(42)
    samples = [
        (f"fp_{rng.randint(0, 10000)}", round(rng.uniform(1.0, 5000.0), 2))
        for _ in range(n_events)
    ]

    topk = TopKSlowQueries(k=k)
    t0 = time.perf_counter()
    for idx, (fp, lat) in enumerate(samples, start=1):
        topk.add_observation(fp, execution_time_ms=lat)
        if idx % snapshot_every == 0:
            _ = topk.top_k()
    t1 = time.perf_counter()
    heap_ms = (t1 - t0) * 1000

    # Naive full re-sort baseline under periodic dashboard snapshots
    t2 = time.perf_counter()
    best: dict[str, float] = {}
    for idx, (fp, lat) in enumerate(samples, start=1):
        if lat > best.get(fp, -1.0):
            best[fp] = lat
        if idx % snapshot_every == 0:
            _ = sorted(best.items(), key=lambda x: x[1], reverse=True)[:k]
    t3 = time.perf_counter()
    sort_ms = (t3 - t2) * 1000

    print(
        f"[Top-K Streaming] N={n_events}, K={k}, snapshots={n_events // snapshot_every}: "
        f"indexed_min_heap={heap_ms:.2f} ms, naive_resort={sort_ms:.2f} ms, "
        f"speedup={sort_ms / max(heap_ms, 0.001):.2f}x"
    )


def bench_trie_autocomplete(n_terms: int = 5000, n_queries: int = 1000) -> None:
    vocab = [f"tbl_orders_{i:04d}" for i in range(n_terms)]
    prefixes = [f"tbl_orders_{i % 50:02d}" for i in range(n_queries)]

    trie = SQLAutocompleteTrie(include_default_keywords=True)
    for idx, term in enumerate(vocab):
        trie.insert(term, kind="table", workspace_id="ws-bench", weight=idx % 100)

    t0 = time.perf_counter()
    for p in prefixes:
        trie.suggest(p, workspace_id="ws-bench", limit=10)
    t1 = time.perf_counter()
    trie_ms = (t1 - t0) * 1000

    # Naive linear scan filter + sort across all entries
    t2 = time.perf_counter()
    for p in prefixes:
        matches = [t for t in vocab if t.startswith(p)]
        _top = sorted(matches)[:10]
    t3 = time.perf_counter()
    scan_ms = (t3 - t2) * 1000

    print(
        f"[Trie Autocomplete] vocab={n_terms}, lookups={n_queries}: trie={trie_ms:.2f} ms, "
        f"linear_scan={scan_ms:.2f} ms, speedup={scan_ms / max(trie_ms, 0.001):.2f}x"
    )


def bench_plan_traversal_and_sliding_window(n_events: int = 10000) -> None:
    # Build a synthetic multi-join plan tree and measure post-order subtree calculation.
    parsed = parse_explain_json(
        [
            {
                "Plan": {
                    "Node Type": "Hash Join",
                    "Startup Cost": 100.0,
                    "Total Cost": 5000.0,
                    "Plan Rows": 10000,
                    "Plans": [
                        {
                            "Node Type": "Sort",
                            "Startup Cost": 3000.0,
                            "Total Cost": 3400.0,
                            "Plan Rows": 50000,
                            "Plans": [
                                {
                                    "Node Type": "Seq Scan",
                                    "Relation Name": "orders",
                                    "Startup Cost": 0.0,
                                    "Total Cost": 2200.0,
                                    "Plan Rows": 50000,
                                }
                            ],
                        },
                        {
                            "Node Type": "Hash",
                            "Startup Cost": 800.0,
                            "Total Cost": 900.0,
                            "Plan Rows": 50000,
                            "Plans": [
                                {
                                    "Node Type": "Seq Scan",
                                    "Relation Name": "customers",
                                    "Startup Cost": 0.0,
                                    "Total Cost": 800.0,
                                    "Plan Rows": 50000,
                                }
                            ],
                        },
                    ],
                }
            }
        ]
    )

    t0 = time.perf_counter()
    for _ in range(2000):
        compute_subtree_metrics(parsed.root)
    t1 = time.perf_counter()
    print(f"[Plan Traversal] 2000 subtree passes: {((t1 - t0) * 1000):.2f} ms")

    detector = SlidingWindowLatencyDetector(
        window_seconds=3600.0, max_samples_per_key=200
    )
    rng = random.Random(42)
    t2 = time.perf_counter()
    spikes = 0
    for i in range(n_events):
        val = 120.0 if i % 500 == 499 else rng.gauss(15.0, 2.0)
        res = detector.observe(
            "ws-bench", "fp-1", max(0.5, val), timestamp_epoch_s=float(i * 10)
        )
        if res.is_spike:
            spikes += 1
    t3 = time.perf_counter()
    print(
        f"[Sliding Window] N={n_events} events: {((t3 - t2) * 1000):.2f} ms, spikes_detected={spikes}"
    )


if __name__ == "__main__":
    bench_lru_cache()
    bench_top_k()
    bench_trie_autocomplete()
    bench_plan_traversal_and_sliding_window()
