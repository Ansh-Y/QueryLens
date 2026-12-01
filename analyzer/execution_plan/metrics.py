"""Execution plan node metric extraction and summary aggregation."""

from dataclasses import asdict, dataclass, field
from typing import Any

from analyzer.execution_plan.plan_tree import ExecutionPlanNode, iter_preorder

_INDEX_SCAN_TYPES = frozenset({"Index Scan", "Index Only Scan", "Bitmap Index Scan"})
_AGGREGATE_NODE_TYPES = frozenset({"Aggregate", "HashAggregate", "GroupAggregate"})


@dataclass(frozen=True)
class PlanSummaryMetrics:
    """Aggregate summary metrics extracted across an entire execution plan tree."""

    node_count: int
    max_depth: int
    total_cost: float
    root_plan_rows: int
    planning_time_ms: float | None = None
    execution_time_ms: float | None = None
    actual_rows: int | None = None
    shared_hit_blocks: int | None = None
    shared_read_blocks: int | None = None
    has_seq_scan: bool = False
    has_index_scan: bool = False
    has_nested_loop: bool = False
    has_hash_join: bool = False
    has_merge_join: bool = False
    has_sort: bool = False
    has_aggregate: bool = False
    expensive_node_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize summary metrics into a JSON-compatible dictionary."""
        return asdict(self)


def compute_plan_metrics(
    root: ExecutionPlanNode,
    planning_time_ms: float | None = None,
    execution_time_ms: float | None = None,
) -> PlanSummaryMetrics:
    """Aggregate execution plan structural and cost metrics in O(V) time."""
    nodes = list(iter_preorder(root))
    node_count = len(nodes)
    max_depth = max((node.depth for node in nodes), default=0)

    has_seq_scan = any(node.node_type == "Seq Scan" for node in nodes)
    has_index_scan = any(node.node_type in _INDEX_SCAN_TYPES for node in nodes)
    has_nested_loop = any(node.node_type == "Nested Loop" for node in nodes)
    has_hash_join = any(node.node_type == "Hash Join" for node in nodes)
    has_merge_join = any(node.node_type == "Merge Join" for node in nodes)
    has_sort = any(node.node_type == "Sort" for node in nodes)
    has_aggregate = any(node.node_type in _AGGREGATE_NODE_TYPES for node in nodes)

    hit_values = [n.shared_hit_blocks for n in nodes if n.shared_hit_blocks is not None]
    read_values = [
        n.shared_read_blocks for n in nodes if n.shared_read_blocks is not None
    ]
    shared_hit_blocks = sum(hit_values) if hit_values else None
    shared_read_blocks = sum(read_values) if read_values else None

    total_cost = root.total_cost
    cost_threshold = total_cost * 0.25 if total_cost > 0 else 0.0
    ranked_expensive = sorted(
        (
            n
            for n in nodes
            if n.exclusive_cost > 0 and n.exclusive_cost >= cost_threshold
        ),
        key=lambda n: n.exclusive_cost,
        reverse=True,
    )
    if not ranked_expensive and nodes:
        top_node = max(nodes, key=lambda n: n.exclusive_cost)
        if top_node.exclusive_cost > 0:
            ranked_expensive = [top_node]

    return PlanSummaryMetrics(
        node_count=node_count,
        max_depth=max_depth,
        total_cost=total_cost,
        root_plan_rows=root.plan_rows,
        planning_time_ms=planning_time_ms,
        execution_time_ms=execution_time_ms,
        actual_rows=root.actual_rows,
        shared_hit_blocks=shared_hit_blocks,
        shared_read_blocks=shared_read_blocks,
        has_seq_scan=has_seq_scan,
        has_index_scan=has_index_scan,
        has_nested_loop=has_nested_loop,
        has_hash_join=has_hash_join,
        has_merge_join=has_merge_join,
        has_sort=has_sort,
        has_aggregate=has_aggregate,
        expensive_node_ids=[n.node_id for n in ranked_expensive[:3]],
    )
