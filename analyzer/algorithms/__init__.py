"""Custom-implemented data structures and algorithms for QueryLens (Phase 4)."""

from analyzer.algorithms.lru_cache import LRUCache
from analyzer.algorithms.priority_queue import IndexedMinHeap
from analyzer.algorithms.sliding_window import (
    LatencyAnomalyResult,
    LatencySample,
    SlidingWindowLatencyDetector,
)
from analyzer.algorithms.top_k import (
    SlowQueryEntry,
    TopKSlowQueries,
    compute_slow_query_score,
)
from analyzer.algorithms.trie import (
    DEFAULT_SQL_KEYWORDS,
    AutocompleteSuggestion,
    SQLAutocompleteTrie,
)

__all__ = [
    "DEFAULT_SQL_KEYWORDS",
    "AutocompleteSuggestion",
    "IndexedMinHeap",
    "LRUCache",
    "LatencyAnomalyResult",
    "LatencySample",
    "SQLAutocompleteTrie",
    "SlidingWindowLatencyDetector",
    "SlowQueryEntry",
    "TopKSlowQueries",
    "compute_slow_query_score",
]
