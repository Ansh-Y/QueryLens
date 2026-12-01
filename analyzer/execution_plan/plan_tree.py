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
) -> dict[str, Any]:
    """Convert normalized ExecutionPlanNode tree into React Flow nodes and edges."""
    positions = compute_tree_positions(root)
    expensive = expensive_node_ids or set()
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    for node in iter_preorder(root):
        x, y = positions[node.node_id]
        data = node.to_node_data()
        data["is_expensive"] = node.node_id in expensive
        nodes.append(
            {
                "id": node.node_id,
                "type": "planNode",
                "position": {"x": x, "y": y},
                "data": data,
            }
        )
        for child in node.children:
            edge: dict[str, Any] = {
                "id": f"e-{node.node_id}-{child.node_id}",
                "source": node.node_id,
                "target": child.node_id,
            }
            if child.parent_relationship:
                edge["label"] = child.parent_relationship
            edges.append(edge)

    return {"nodes": nodes, "edges": edges}
