"""Execution plan node metric extraction, cost distribution, and hotspot scoring.

Hotspot Scoring Assumptions:
1. PostgreSQL planner costs (`Startup Cost`, `Total Cost`, `exclusive_cost`) are unitless
   relative estimates in arbitrary planner cost units — NEVER wall-clock milliseconds.
2. When runtime telemetry (`Actual Total Time`) is unavailable (e.g. planner-only EXPLAIN),
   hotspot_score = clamp(0.75 * exclusive_cost_share + 0.25 * structural_risk_weight, 0.0, 1.0).
   Structural risk reflects scan/sort/nested-loop amplification factors, not guaranteed latency.
3. When runtime telemetry (`Actual Total Time`) is available across nodes, exclusive node
   execution time share receives primary weight (0.65), combined with planner cost share (0.20)
   and structural risk weight (0.15).
"""

from dataclasses import asdict, dataclass, field
from typing import Any

from analyzer.execution_plan.plan_tree import (
    ExecutionPlanNode,
    ExpensiveBranch,
    SubtreeMetrics,
    compute_subtree_metrics,
    iter_preorder,
)

_INDEX_SCAN_TYPES = frozenset({"Index Scan", "Index Only Scan", "Bitmap Index Scan"})
_AGGREGATE_NODE_TYPES = frozenset({"Aggregate", "HashAggregate", "GroupAggregate"})
_JOIN_NODE_TYPES = frozenset({"Nested Loop", "Hash Join", "Merge Join"})


@dataclass(frozen=True)
class NodeCostDistributionEntry:
    """Cost, optional timing share, and hotspot score for a single plan node."""

    node_id: str
    node_type: str
    relation_name: str | None
    exclusive_cost: float
    total_cost: float
    cost_share_pct: float
    plan_rows: int
    actual_rows: int | None
    exclusive_time_ms: float | None
    hotspot_score: float
    is_hotspot: bool


@dataclass(frozen=True)
class SortOperationDetail:
    """Structured summary of a Sort operator in the execution plan."""

    node_id: str
    sort_key: list[str]
    sort_method: str | None
    sort_space_used_kb: int | None
    sort_space_type: str | None
    plan_rows: int
    actual_rows: int | None
    exclusive_cost: float
    cost_share_pct: float


@dataclass(frozen=True)
class JoinOperationDetail:
    """Structured summary of a Join operator in the execution plan."""

    node_id: str
    node_type: str
    join_type: str | None
    hash_cond: str | None
    merge_cond: str | None
    join_filter: str | None
    plan_rows: int
    actual_rows: int | None
    outer_plan_rows: int | None
    inner_plan_rows: int | None
    outer_actual_loops: int | None
    inner_actual_loops: int | None
    exclusive_cost: float
    cost_share_pct: float


@dataclass(frozen=True)
class PlanSummaryMetrics:
    """Aggregate summary metrics, cost distribution, and hotspots across an execution plan."""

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
    cost_distribution: list[NodeCostDistributionEntry] = field(default_factory=list)
    sort_operations: list[SortOperationDetail] = field(default_factory=list)
    join_operations: list[JoinOperationDetail] = field(default_factory=list)
    subtree_metrics: dict[str, SubtreeMetrics] = field(default_factory=dict)
    expensive_branches: list[ExpensiveBranch] = field(default_factory=list)
    scoring_basis: str = "planner_cost_estimate"

    def to_dict(self) -> dict[str, Any]:
        """Serialize summary metrics into a JSON-compatible dictionary."""
        return asdict(self)


def _node_exclusive_time_ms(node: ExecutionPlanNode) -> float | None:
    if node.actual_total_time_ms is None:
        return None
    node_total = node.actual_total_time_ms * (node.actual_loops or 1)
    if node.children and all(c.actual_total_time_ms is not None for c in node.children):
        children_total = sum(
            (c.actual_total_time_ms or 0.0) * (c.actual_loops or 1)
            for c in node.children
        )
        return round(max(0.0, node_total - children_total), 4)
    return round(max(0.0, node_total), 4)


def _structural_risk_weight(node: ExecutionPlanNode) -> float:
    """Deterministic structural penalty in [0.0, 1.0] capturing costly operator patterns."""
    if node.node_type == "Seq Scan":
        if node.filter_condition and node.plan_rows >= 1000:
            return 0.9
        if node.plan_rows >= 5000:
            return 0.75
        return 0.25
    if node.node_type == "Sort":
        if node.sort_space_type == "Disk":
            return 1.0
        if node.plan_rows >= 5000:
            return 0.8
        return 0.35
    if node.node_type == "Nested Loop":
        if len(node.children) >= 2:
            outer_rows = node.children[0].plan_rows
            if outer_rows >= 500:
                return 0.85
        return 0.3
    if node.node_type in {"Hash Join", "Merge Join"} and node.plan_rows >= 10000:
        return 0.5
    return 0.1


def compute_plan_metrics(
    root: ExecutionPlanNode,
    planning_time_ms: float | None = None,
    execution_time_ms: float | None = None,
) -> PlanSummaryMetrics:
    """Aggregate execution plan structural metrics, cost shares, and hotspot scores in O(V)."""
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
    sum_exclusive_cost = sum(max(0.0, n.exclusive_cost) for n in nodes)
    cost_denom = total_cost if total_cost > 0 else sum_exclusive_cost

    exclusive_times: dict[str, float | None] = {
        n.node_id: _node_exclusive_time_ms(n) for n in nodes
    }
    has_runtime_timing = (
        execution_time_ms is not None
        or root.actual_total_time_ms is not None
        and any(t is not None for t in exclusive_times.values())
    )
    total_actual_time = (
        execution_time_ms
        if execution_time_ms and execution_time_ms > 0
        else sum(t for t in exclusive_times.values() if t is not None)
    )
    scoring_basis = (
        "runtime_and_cost_hybrid"
        if has_runtime_timing and total_actual_time > 0
        else "planner_cost_estimate"
    )

    prelim_scores: dict[str, tuple[float, float]] = {}
    for node in nodes:
        cost_share = (node.exclusive_cost / cost_denom) if cost_denom > 0 else 0.0
        cost_share = max(0.0, min(1.0, cost_share))
        cost_share_pct = round(cost_share * 100.0, 2)
        risk = _structural_risk_weight(node)

        node_excl_time = exclusive_times[node.node_id]
        if scoring_basis == "runtime_and_cost_hybrid" and node_excl_time is not None:
            time_share = max(0.0, min(1.0, node_excl_time / total_actual_time))
            raw_score = 0.65 * time_share + 0.20 * cost_share + 0.15 * risk
        else:
            raw_score = 0.75 * cost_share + 0.25 * risk

        hotspot_score = round(max(0.0, min(1.0, raw_score)), 4)
        node.cost_share_pct = cost_share_pct
        node.hotspot_score = hotspot_score
        prelim_scores[node.node_id] = (cost_share_pct, hotspot_score)

    # Identify top hotspots (nodes contributing meaningful cost/hotspot score)
    cost_threshold = total_cost * 0.25 if total_cost > 0 else 0.0
    ranked_hotspots = sorted(
        (
            n
            for n in nodes
            if (n.exclusive_cost > 0 and n.exclusive_cost >= cost_threshold)
            or n.hotspot_score >= 0.45
        ),
        key=lambda n: (n.hotspot_score, n.exclusive_cost),
        reverse=True,
    )
    if not ranked_hotspots and nodes:
        top_node = max(nodes, key=lambda n: (n.hotspot_score, n.exclusive_cost))
        if top_node.exclusive_cost > 0 or top_node.hotspot_score > 0:
            ranked_hotspots = [top_node]

    expensive_node_ids = [n.node_id for n in ranked_hotspots[:3]]
    expensive_set = set(expensive_node_ids)

    cost_distribution = sorted(
        [
            NodeCostDistributionEntry(
                node_id=n.node_id,
                node_type=n.node_type,
                relation_name=n.relation_name,
                exclusive_cost=n.exclusive_cost,
                total_cost=n.total_cost,
                cost_share_pct=prelim_scores[n.node_id][0],
                plan_rows=n.plan_rows,
                actual_rows=n.actual_rows,
                exclusive_time_ms=exclusive_times[n.node_id],
                hotspot_score=prelim_scores[n.node_id][1],
                is_hotspot=n.node_id in expensive_set,
            )
            for n in nodes
        ],
        key=lambda entry: (entry.hotspot_score, entry.exclusive_cost),
        reverse=True,
    )

    sort_operations = [
        SortOperationDetail(
            node_id=n.node_id,
            sort_key=n.sort_key,
            sort_method=n.sort_method,
            sort_space_used_kb=n.sort_space_used_kb,
            sort_space_type=n.sort_space_type,
            plan_rows=n.plan_rows,
            actual_rows=n.actual_rows,
            exclusive_cost=n.exclusive_cost,
            cost_share_pct=n.cost_share_pct,
        )
        for n in nodes
        if n.node_type == "Sort"
    ]

    join_operations: list[JoinOperationDetail] = []
    for n in nodes:
        if n.node_type in _JOIN_NODE_TYPES:
            outer = n.children[0] if len(n.children) >= 1 else None
            inner = n.children[1] if len(n.children) >= 2 else None
            join_operations.append(
                JoinOperationDetail(
                    node_id=n.node_id,
                    node_type=n.node_type,
                    join_type=n.join_type,
                    hash_cond=n.hash_cond,
                    merge_cond=n.merge_cond,
                    join_filter=n.join_filter,
                    plan_rows=n.plan_rows,
                    actual_rows=n.actual_rows,
                    outer_plan_rows=outer.plan_rows if outer else None,
                    inner_plan_rows=inner.plan_rows if inner else None,
                    outer_actual_loops=outer.actual_loops if outer else None,
                    inner_actual_loops=inner.actual_loops if inner else None,
                    exclusive_cost=n.exclusive_cost,
                    cost_share_pct=n.cost_share_pct,
                )
            )

    subtree_metrics, expensive_branches = compute_subtree_metrics(root)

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
        expensive_node_ids=expensive_node_ids,
        cost_distribution=cost_distribution,
        sort_operations=sort_operations,
        join_operations=join_operations,
        subtree_metrics=subtree_metrics,
        expensive_branches=expensive_branches,
        scoring_basis=scoring_basis,
    )
