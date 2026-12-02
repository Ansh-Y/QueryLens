"""Top-K slowest query tracking using an indexed binary min-heap in O(log K) per event.

Ranking Metric Definition:
    - By default (`ranking_metric="auto"`), QueryLens measures slowness primarily by
      measured execution time (`execution_time_ms`) when available; when only planner-only
      EXPLAIN runs are recorded, `total_cost` serves as the fallback ranking metric, cleanly
      labeled via `metric_name` so estimated costs are never presented as wall-clock latency.
    - Ties in primary score break deterministically by `(score, occurrence_count, sql_fingerprint)`.

Time Complexity:
    - add_observation / update: O(log K) using IndexedMinHeap (no linear scan or stale tombstones).
    - top_k(): O(K log K) to extract sorted descending snapshot.

Space Complexity:
    - O(K) bounded memory regardless of total stream length N.
"""

from dataclasses import dataclass, replace
from typing import Literal

from analyzer.algorithms.priority_queue import IndexedMinHeap

DuplicatePolicy = Literal["max", "latest", "avg"]
RankingMetricMode = Literal["auto", "execution_time_ms", "total_cost"]


@dataclass(frozen=True)
class SlowQueryEntry:
    """Single query fingerprint summary maintained in Top-K slow query heap."""

    sql_fingerprint: str
    score: float
    metric_name: str
    execution_time_ms: float | None = None
    total_cost: float | None = None
    shared_read_blocks: int | None = None
    occurrence_count: int = 1
    sample_sql_preview: str | None = None
    latest_run_id: str | None = None


def compute_slow_query_score(
    *,
    execution_time_ms: float | None,
    total_cost: float | None,
    mode: RankingMetricMode = "auto",
) -> tuple[float, str] | None:
    """Compute canonical numeric score and explicit metric basis label."""
    if mode == "execution_time_ms":
        if execution_time_ms is None:
            return None
        return float(execution_time_ms), "execution_time_ms"
    if mode == "total_cost":
        if total_cost is None:
            return None
        return float(total_cost), "total_cost"
    # Auto mode keeps planner cost and measured latency cleanly labeled and comparable
    # via explicit priority ordering without claiming planner units are milliseconds.
    if execution_time_ms is not None:
        return float(execution_time_ms), "execution_time_ms"
    if total_cost is not None:
        return float(total_cost), "total_cost"
    return None


class TopKSlowQueries:
    """Maintains the K most expensive unique SQL fingerprints in O(log K) per insertion."""

    def __init__(
        self,
        k: int = 10,
        *,
        mode: RankingMetricMode = "auto",
        duplicate_policy: DuplicatePolicy = "max",
    ) -> None:
        if k <= 0:
            raise ValueError("Top-K capacity k must be a positive integer.")
        self._k = k
        self._mode = mode
        self._duplicate_policy = duplicate_policy
        self._heap: IndexedMinHeap[SlowQueryEntry] = IndexedMinHeap()
        self._occurrence_counts: dict[str, int] = {}
        self._score_sums: dict[str, float] = {}
        self._sequence = 0

    @property
    def k(self) -> int:
        return self._k

    def __len__(self) -> int:
        return len(self._heap)

    def _priority_tuple(
        self, entry: SlowQueryEntry, seq: int
    ) -> tuple[int, float, int, int, str]:
        # Higher rank for measured execution_time_ms only when mixing metrics in auto mode.
        basis_rank = 1 if entry.metric_name == "execution_time_ms" else 0
        return (
            basis_rank,
            entry.score,
            entry.occurrence_count,
            seq,
            entry.sql_fingerprint,
        )

    def add_observation(
        self,
        sql_fingerprint: str,
        *,
        execution_time_ms: float | None = None,
        total_cost: float | None = None,
        shared_read_blocks: int | None = None,
        sample_sql_preview: str | None = None,
        latest_run_id: str | None = None,
    ) -> bool:
        """Record a query observation in O(log K); returns True if currently retained in Top-K."""
        fp = sql_fingerprint.strip()
        if not fp:
            return False

        scored = compute_slow_query_score(
            execution_time_ms=execution_time_ms,
            total_cost=total_cost,
            mode=self._mode,
        )
        if scored is None:
            return False

        raw_score, metric_name = scored
        self._sequence += 1
        seq = self._sequence

        count = self._occurrence_counts.get(fp, 0) + 1
        self._occurrence_counts[fp] = count
        self._score_sums[fp] = self._score_sums.get(fp, 0.0) + raw_score

        existing = self._heap.get(fp)
        if existing is not None:
            if self._duplicate_policy == "max":
                if raw_score >= existing.score or (
                    metric_name == "execution_time_ms"
                    and existing.metric_name != "execution_time_ms"
                ):
                    updated = SlowQueryEntry(
                        sql_fingerprint=fp,
                        score=round(raw_score, 4),
                        metric_name=metric_name,
                        execution_time_ms=execution_time_ms,
                        total_cost=total_cost,
                        shared_read_blocks=shared_read_blocks,
                        occurrence_count=count,
                        sample_sql_preview=sample_sql_preview
                        or existing.sample_sql_preview,
                        latest_run_id=latest_run_id or existing.latest_run_id,
                    )
                else:
                    updated = replace(existing, occurrence_count=count)
            elif self._duplicate_policy == "latest":
                updated = SlowQueryEntry(
                    sql_fingerprint=fp,
                    score=round(raw_score, 4),
                    metric_name=metric_name,
                    execution_time_ms=execution_time_ms,
                    total_cost=total_cost,
                    shared_read_blocks=shared_read_blocks,
                    occurrence_count=count,
                    sample_sql_preview=sample_sql_preview
                    or existing.sample_sql_preview,
                    latest_run_id=latest_run_id or existing.latest_run_id,
                )
            else:  # "avg"
                avg_score = self._score_sums[fp] / count
                updated = SlowQueryEntry(
                    sql_fingerprint=fp,
                    score=round(avg_score, 4),
                    metric_name=metric_name,
                    execution_time_ms=execution_time_ms
                    if execution_time_ms is not None
                    else existing.execution_time_ms,
                    total_cost=total_cost
                    if total_cost is not None
                    else existing.total_cost,
                    shared_read_blocks=shared_read_blocks,
                    occurrence_count=count,
                    sample_sql_preview=sample_sql_preview
                    or existing.sample_sql_preview,
                    latest_run_id=latest_run_id or existing.latest_run_id,
                )

            self._heap.push_or_update(fp, self._priority_tuple(updated, seq), updated)
            return True

        effective_score = (
            self._score_sums[fp] / count
            if self._duplicate_policy == "avg"
            else raw_score
        )
        candidate = SlowQueryEntry(
            sql_fingerprint=fp,
            score=round(effective_score, 4),
            metric_name=metric_name,
            execution_time_ms=execution_time_ms,
            total_cost=total_cost,
            shared_read_blocks=shared_read_blocks,
            occurrence_count=count,
            sample_sql_preview=sample_sql_preview,
            latest_run_id=latest_run_id,
        )
        candidate_priority = self._priority_tuple(candidate, seq)

        if len(self._heap) < self._k:
            self._heap.push_or_update(fp, candidate_priority, candidate)
            return True

        min_entry = self._heap.peek()
        if min_entry is not None and candidate_priority > min_entry[0]:
            self._heap.replace_min(fp, candidate_priority, candidate)
            return True

        return False

    def top_k(self) -> list[SlowQueryEntry]:
        """Return the current Top-K entries sorted from highest to lowest score in O(K log K)."""
        items = self._heap.items()
        return sorted(
            items,
            key=lambda e: (
                1 if e.metric_name == "execution_time_ms" else 0,
                e.score,
                e.occurrence_count,
                e.sql_fingerprint,
            ),
            reverse=True,
        )

    def extract_all(self) -> list[SlowQueryEntry]:
        """Drain and return all entries sorted descending in O(K log K) time."""
        drained: list[SlowQueryEntry] = []
        while len(self._heap) > 0:
            _prio, _key, value = self._heap.pop()
            drained.append(value)
        drained.reverse()
        return drained
