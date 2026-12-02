"""Comprehensive unit tests for custom QueryLens DSA implementations."""

import pytest

from analyzer.algorithms import (
    IndexedMinHeap,
    LRUCache,
    SlidingWindowLatencyDetector,
    SQLAutocompleteTrie,
    TopKSlowQueries,
)


def test_lru_cache_operations_eviction_and_edge_cases() -> None:
    with pytest.raises(ValueError):
        LRUCache(0)
    with pytest.raises(ValueError):
        LRUCache(-3)

    cache: LRUCache[str, int] = LRUCache(capacity=2)
    assert len(cache) == 0
    assert cache.get("missing") is None
    assert cache.misses == 1

    assert cache.put("a", 1) is None
    assert cache.put("b", 2) is None
    assert cache.keys_mru_to_lru() == ["b", "a"]

    # Accessing "a" promotes it to MRU so "b" becomes LRU.
    assert cache.get("a") == 1
    assert cache.keys_mru_to_lru() == ["a", "b"]

    # Updating existing key preserves capacity and updates value without eviction.
    assert cache.put("a", 10) is None
    assert cache.get("a") == 10
    assert len(cache) == 2

    # Inserting "c" evicts "b" (the least-recently-used entry).
    evicted = cache.put("c", 3)
    assert evicted == "b"
    assert "b" not in cache
    assert cache.get("b") is None
    assert cache.get("a") == 10
    assert cache.get("c") == 3
    assert cache.evictions == 1

    assert cache.delete("a") is True
    assert cache.delete("a") is False
    cache.clear()
    assert len(cache) == 0


def test_indexed_min_heap_and_top_k_duplicates_and_ties() -> None:
    with pytest.raises(ValueError):
        TopKSlowQueries(0)

    heap: IndexedMinHeap[str] = IndexedMinHeap()
    assert heap.peek() is None
    with pytest.raises(IndexError):
        heap.pop()

    heap.push_or_update("fp1", 10.0, "q1")
    heap.push_or_update("fp2", 5.0, "q2")
    heap.push_or_update("fp3", 20.0, "q3")
    assert heap.peek() == (5.0, "fp2", "q2")

    # Updating fp2 to a higher value sifts it down properly.
    heap.push_or_update("fp2", 50.0, "q2-updated")
    assert heap.peek() == (10.0, "fp1", "q1")
    assert heap.remove("fp3") is True
    assert heap.remove("missing") is False

    # Top-K slow query behavior with duplicates & equal scores
    topk = TopKSlowQueries(k=3, duplicate_policy="max")
    assert topk.top_k() == []
    assert topk.add_observation("fp_empty") is False  # Neither cost nor runtime

    topk.add_observation("fp1", execution_time_ms=10.0, sample_sql_preview="SELECT 1")
    topk.add_observation("fp2", execution_time_ms=50.0, sample_sql_preview="SELECT 2")
    topk.add_observation("fp3", execution_time_ms=50.0, sample_sql_preview="SELECT 3")
    topk.add_observation("fp4", execution_time_ms=25.0, sample_sql_preview="SELECT 4")
    # fp1 (10.0) should have been evicted by fp4 (25.0).
    top = topk.top_k()
    assert [e.sql_fingerprint for e in top] == ["fp3", "fp2", "fp4"]

    # Duplicate fingerprint updating score higher should promote in-place without extra slot.
    topk.add_observation("fp4", execution_time_ms=120.0)
    top_after_dup = topk.top_k()
    assert len(top_after_dup) == 3
    assert top_after_dup[0].sql_fingerprint == "fp4"
    assert top_after_dup[0].score == 120.0
    assert top_after_dup[0].occurrence_count == 2

    # Duplicate fingerprint with lower score keeps max under max policy.
    topk.add_observation("fp4", execution_time_ms=5.0)
    assert topk.top_k()[0].score == 120.0
    assert topk.top_k()[0].occurrence_count == 3


def test_trie_sql_autocomplete_normalization_and_workspace_isolation() -> None:
    trie = SQLAutocompleteTrie(include_default_keywords=True)

    # DB objects without workspace_id must be rejected.
    with pytest.raises(ValueError):
        trie.insert("orders", kind="table", workspace_id=None)
    with pytest.raises(ValueError):
        trie.insert("   ", kind="keyword")

    trie.insert("orders", kind="table", workspace_id="ws-alpha", weight=90)
    trie.insert("order_items", kind="table", workspace_id="ws-alpha", weight=85)
    trie.insert(
        "secret_alpha_payments", kind="table", workspace_id="ws-alpha", weight=80
    )
    trie.insert("secret_beta_invoices", kind="table", workspace_id="ws-beta", weight=80)

    # Case normalization checks
    kw_hits = trie.suggest("sel", workspace_id="ws-alpha")
    assert any(item.token == "SELECT" for item in kw_hits)

    alpha_ord = trie.suggest("ORD", workspace_id="ws-alpha")
    alpha_tokens = {item.token for item in alpha_ord}
    assert "orders" in alpha_tokens
    assert "order_items" in alpha_tokens
    assert "ORDER BY" in alpha_tokens

    # Workspace isolation checks
    alpha_secrets = trie.suggest("secret_", workspace_id="ws-alpha")
    assert [item.token for item in alpha_secrets] == ["secret_alpha_payments"]

    beta_secrets = trie.suggest("secret_", workspace_id="ws-beta")
    assert [item.token for item in beta_secrets] == ["secret_beta_invoices"]

    # Exact search & unauthorized workspace guard
    assert trie.search("SECRET_ALPHA_PAYMENTS", workspace_id="ws-alpha") != []
    assert trie.search("SECRET_ALPHA_PAYMENTS", workspace_id="ws-beta") == []
    assert trie.search("SECRET_ALPHA_PAYMENTS", workspace_id=None) == []

    # Clearing workspace A removes only A's workspace entries, keeping keywords and B
    removed = trie.clear_workspace("ws-alpha")
    assert removed == 3
    assert trie.search("orders", workspace_id="ws-alpha") == []
    assert trie.search("secret_beta_invoices", workspace_id="ws-beta") != []
    assert trie.search("SELECT", workspace_id=None) != []


def test_sliding_window_latency_detector_stats_cold_start_and_isolation() -> None:
    detector = SlidingWindowLatencyDetector(
        window_seconds=60.0,
        min_samples=5,
        z_score_threshold=2.5,
        min_relative_ratio=2.0,
        min_absolute_delta_ms=5.0,
    )

    # First 5 samples should NOT trigger false positives (insufficient baseline).
    base_ts = 1000.0
    for idx, val in enumerate([10.0, 11.0, 9.5, 10.5, 10.0]):
        res = detector.observe("ws-1", "fp-fast", val, timestamp_epoch_s=base_ts + idx)
        assert res.status == "insufficient_samples"
        assert res.is_spike is False

    # Normal sample stays normal.
    normal = detector.observe("ws-1", "fp-fast", 11.2, timestamp_epoch_s=base_ts + 6)
    assert normal.status == "normal"
    assert normal.is_spike is False

    # Genuine large latency jump triggers spike.
    spike = detector.observe("ws-1", "fp-fast", 48.0, timestamp_epoch_s=base_ts + 7)
    assert spike.status == "spike"
    assert spike.is_spike is True
    assert spike.z_score is not None and spike.z_score > 2.5

    # Workspace-2 has its own independent cold start window.
    ws2_res = detector.observe("ws-2", "fp-fast", 48.0, timestamp_epoch_s=base_ts + 8)
    assert ws2_res.status == "insufficient_samples"

    # Advancing time past window expires old baseline samples cleanly.
    expired = detector.observe(
        "ws-1", "fp-fast", 12.0, timestamp_epoch_s=base_ts + 500.0
    )
    assert expired.status == "insufficient_samples"
    assert detector.window_size("ws-1", "fp-fast") == 1
