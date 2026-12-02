"""Normalized PostgreSQL execution plan tree representation and React Flow serialization."""

from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from typing import Any

_NODE_X_SPACING = 320
_NODE_Y_SPACING = 190


@dataclass
class ExecutionPlanNode:
    """Normalized representation of a single PostgreSQL EXPLAIN plan operator node."""

    node_id: str
    parent_id: str | None
    depth: int
    node_type: str
    startup_cost: float = 0.0
    total_cost: float = 0.0
    exclusive_cost: float = 0.0
    cost_share_pct: float = 0.0
    hotspot_score: float = 0.0
    plan_rows: int = 0
    plan_width: int | None = None
    actual_rows: int | None = None
    actual_startup_time_ms: float | None = None
    actual_total_time_ms: float | None = None
    actual_loops: int | None = None
    rows_removed_by_filter: int | None = None
    rows_removed_by_join_filter: int | None = None
    shared_hit_blocks: int | None = None
    shared_read_blocks: int | None = None
    temp_read_blocks: int | None = None
    temp_written_blocks: int | None = None
    relation_name: str | None = None
    alias: str | None = None
    schema_name: str | None = None
    index_name: str | None = None
    join_type: str | None = None
    inner_unique: bool | None = None
    sort_key: list[str] = field(default_factory=list)
    sort_method: str | None = None
    sort_space_used_kb: int | None = None
    sort_space_type: str | None = None
    filter_condition: str | None = None
    join_filter: str | None = None
    index_cond: str | None = None
    hash_cond: str | None = None
    merge_cond: str | None = None
    group_key: list[str] = field(default_factory=list)
    strategy: str | None = None
    parent_relationship: str | None = None
    subplan_name: str | None = None
    parallel_aware: bool = False
    children: list["ExecutionPlanNode"] = field(default_factory=list)

    def to_node_data(self) -> dict[str, Any]:
        """Return flat serializable dictionary of node metrics without nested children."""
        payload = asdict(self)
        payload.pop("children", None)
        return payload

    def to_dict(self) -> dict[str, Any]:
        """Serialize this subtree recursively as a nested JSON dictionary."""
        data = self.to_node_data()
        data["children"] = [child.to_dict() for child in self.children]
        return data


def iter_preorder(root: ExecutionPlanNode) -> Iterator[ExecutionPlanNode]:
    """Yield execution plan nodes in pre-order (root before children) in O(V) time."""
    yield root
    for child in root.children:
        yield from iter_preorder(child)


def iter_postorder(root: ExecutionPlanNode) -> Iterator[ExecutionPlanNode]:
    """Yield execution plan nodes in post-order (children before parent) in O(V) time."""
    for child in root.children:
        yield from iter_postorder(child)
    yield root


@dataclass(frozen=True)
class SubtreeMetrics:
    """Bottom-up post-order metrics aggregated over a subtree rooted at `node_id`."""

    node_id: str
    parent_id: str | None
    depth: int
    node_type: str
    subtree_node_count: int
    subtree_height: int
    subtree_exclusive_cost: float
    subtree_cost_share_pct: float
    subtree_exclusive_time_ms: float | None
    subtree_buffer_reads: int
    subtree_buffer_hits: int
    subtree_max_hotspot_score: float
    is_expensive_branch: bool = False


@dataclass(frozen=True)
class ExpensiveBranch:
    """Parent-child execution branch accounting for a dominant share of plan cost."""

    branch_root_id: str
    hotspot_leaf_id: str
    node_id_path: list[str]
    node_type_path: list[str]
    subtree_exclusive_cost: float
    subtree_cost_share_pct: float
    subtree_node_count: int
    max_hotspot_score: float


def compute_subtree_metrics(
    root: ExecutionPlanNode,
    *,
    expensive_branch_threshold_pct: float = 30.0,
) -> tuple[dict[str, SubtreeMetrics], list[ExpensiveBranch]]:
    """Compute subtree aggregates via post-order traversal and locate expensive branches in O(V)."""
    agg_count: dict[str, int] = {}
    agg_height: dict[str, int] = {}
    agg_cost: dict[str, float] = {}
    agg_time: dict[str, float | None] = {}
    agg_reads: dict[str, int] = {}
    agg_hits: dict[str, int] = {}
    agg_max_hotspot: dict[str, float] = {}

    # Single O(V) post-order pass: children are finalized before parent.
    for node in iter_postorder(root):
        count = 1
        height = 0
        excl_cost = max(0.0, node.exclusive_cost)
        reads = node.shared_read_blocks or 0
        hits = node.shared_hit_blocks or 0
        max_hotspot = node.hotspot_score

        node_own_time: float | None = None
        if node.actual_total_time_ms is not None:
            own_total = node.actual_total_time_ms * (node.actual_loops or 1)
            children_raw_total = sum(
                (c.actual_total_time_ms or 0.0) * (c.actual_loops or 1)
                for c in node.children
            )
            node_own_time = (
                max(0.0, own_total - children_raw_total)
                if node.children
                and all(c.actual_total_time_ms is not None for c in node.children)
                else max(0.0, own_total)
            )

        subtree_time: float | None = node_own_time
        for child in node.children:
            cid = child.node_id
            count += agg_count[cid]
            height = max(height, 1 + agg_height[cid])
            excl_cost += agg_cost[cid]
            reads += agg_reads[cid]
            hits += agg_hits[cid]
            max_hotspot = max(max_hotspot, agg_max_hotspot[cid])
            child_t = agg_time[cid]
            if child_t is not None:
                subtree_time = (subtree_time or 0.0) + child_t

        agg_count[node.node_id] = count
        agg_height[node.node_id] = height
        agg_cost[node.node_id] = round(excl_cost, 4)
        agg_time[node.node_id] = (
            round(subtree_time, 4) if subtree_time is not None else None
        )
        agg_reads[node.node_id] = reads
        agg_hits[node.node_id] = hits
        agg_max_hotspot[node.node_id] = round(max_hotspot, 4)

    total_plan_excl = agg_cost[root.node_id]

    def share_pct(val: float) -> float:
        if total_plan_excl <= 0:
            return 0.0
        return round(min(100.0, max(0.0, (val / total_plan_excl) * 100.0)), 2)

    expensive_branches: list[ExpensiveBranch] = []
    expensive_branch_nodes: set[str] = set()

    # Identify heaviest child branches below branching/wrapper nodes without losing lineage.
    def collect_branch_roots(node: ExecutionPlanNode) -> list[ExecutionPlanNode]:
        if len(node.children) > 1:
            selected = [
                c
                for c in node.children
                if share_pct(agg_cost[c.node_id]) >= expensive_branch_threshold_pct
                or agg_max_hotspot[c.node_id] >= 0.45
            ]
            return selected or [max(node.children, key=lambda c: agg_cost[c.node_id])]
        if len(node.children) == 1:
            return collect_branch_roots(node.children[0])
        return [node] if agg_max_hotspot[node.node_id] >= 0.45 else []

    candidate_roots = collect_branch_roots(root)
    if not candidate_roots and (
        agg_max_hotspot[root.node_id] >= 0.45 or total_plan_excl > 0
    ):
        candidate_roots = [root]

    for branch_root in candidate_roots:
        if (
            share_pct(agg_cost[branch_root.node_id]) < expensive_branch_threshold_pct
            and agg_max_hotspot[branch_root.node_id] < 0.45
        ):
            continue
        id_path: list[str] = []
        type_path: list[str] = []
        cursor: ExecutionPlanNode | None = branch_root
        while cursor is not None:
            id_path.append(cursor.node_id)
            type_path.append(cursor.node_type)
            expensive_branch_nodes.add(cursor.node_id)
            if not cursor.children:
                break
            cursor = max(
                cursor.children,
                key=lambda c: (
                    share_pct(agg_cost[c.node_id]),
                    agg_max_hotspot[c.node_id],
                ),
            )
        expensive_branches.append(
            ExpensiveBranch(
                branch_root_id=branch_root.node_id,
                hotspot_leaf_id=id_path[-1],
                node_id_path=id_path,
                node_type_path=type_path,
                subtree_exclusive_cost=agg_cost[branch_root.node_id],
                subtree_cost_share_pct=share_pct(agg_cost[branch_root.node_id]),
                subtree_node_count=agg_count[branch_root.node_id],
                max_hotspot_score=agg_max_hotspot[branch_root.node_id],
            )
        )

    expensive_branches.sort(
        key=lambda b: (b.subtree_cost_share_pct, b.max_hotspot_score),
        reverse=True,
    )

    metrics_by_id: dict[str, SubtreeMetrics] = {}
    for node in iter_preorder(root):
        nid = node.node_id
        metrics_by_id[nid] = SubtreeMetrics(
            node_id=nid,
            parent_id=node.parent_id,
            depth=node.depth,
            node_type=node.node_type,
            subtree_node_count=agg_count[nid],
            subtree_height=agg_height[nid],
            subtree_exclusive_cost=agg_cost[nid],
            subtree_cost_share_pct=share_pct(agg_cost[nid]),
            subtree_exclusive_time_ms=agg_time[nid],
            subtree_buffer_reads=agg_reads[nid],
            subtree_buffer_hits=agg_hits[nid],
            subtree_max_hotspot_score=agg_max_hotspot[nid],
            is_expensive_branch=nid in expensive_branch_nodes,
        )

    return metrics_by_id, expensive_branches


def compute_tree_positions(root: ExecutionPlanNode) -> dict[str, tuple[float, float]]:
    """Compute non-overlapping 2D tree coordinates for React Flow visualization in O(V) time."""
    positions: dict[str, tuple[float, float]] = {}
    leaf_counter = 0

    def assign(node: ExecutionPlanNode) -> float:
        nonlocal leaf_counter
        if not node.children:
            x = float(leaf_counter * _NODE_X_SPACING)
            leaf_counter += 1
        else:
            child_xs = [assign(child) for child in node.children]
            x = sum(child_xs) / len(child_xs)
        y = float(node.depth * _NODE_Y_SPACING)
        positions[node.node_id] = (x, y)
        return x

    assign(root)
    return positions


def to_react_flow_graph(
    root: ExecutionPlanNode,
    expensive_node_ids: set[str] | None = None,
    subtree_metrics: dict[str, SubtreeMetrics] | None = None,
) -> dict[str, Any]:
    """Convert normalized ExecutionPlanNode tree into React Flow nodes and edges."""
    positions = compute_tree_positions(root)
    expensive = expensive_node_ids or set()
    subtree_map = subtree_metrics or {}
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    for node in iter_preorder(root):
        x, y = positions[node.node_id]
        data = node.to_node_data()
        data["is_expensive"] = node.node_id in expensive
        sub = subtree_map.get(node.node_id)
        if sub is not None:
            data["subtree_node_count"] = sub.subtree_node_count
            data["subtree_cost_share_pct"] = sub.subtree_cost_share_pct
            data["subtree_exclusive_cost"] = sub.subtree_exclusive_cost
            data["is_expensive_branch"] = sub.is_expensive_branch
        nodes.append(
            {
                "id": node.node_id,
                "type": "planNode",
                "position": {"x": x, "y": y},
                "data": data,
            }
        )
        for child in node.children:
            child_sub = subtree_map.get(child.node_id)
            edge: dict[str, Any] = {
                "id": f"e-{node.node_id}-{child.node_id}",
                "source": node.node_id,
                "target": child.node_id,
                "is_expensive_branch": bool(
                    child_sub is not None and child_sub.is_expensive_branch
                ),
            }
            if child.parent_relationship:
                edge["label"] = child.parent_relationship
            edges.append(edge)

    return {"nodes": nodes, "edges": edges}
