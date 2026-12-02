"""PostgreSQL EXPLAIN (FORMAT JSON) parser producing normalized trees and React Flow graphs."""

from dataclasses import dataclass
from typing import Any

from analyzer.execution_plan.metrics import PlanSummaryMetrics, compute_plan_metrics
from analyzer.execution_plan.plan_tree import ExecutionPlanNode, to_react_flow_graph


class PlanParseError(ValueError):
    """Raised when raw PostgreSQL EXPLAIN JSON payload cannot be parsed."""


@dataclass(frozen=True)
class ParsedExecutionPlan:
    """Complete parsed PostgreSQL execution plan tree, metrics, and frontend graph payload."""

    root: ExecutionPlanNode
    metrics: PlanSummaryMetrics
    react_flow: dict[str, Any]
    normalized_tree_json: dict[str, Any]


def _optional_float(raw: dict[str, Any], key: str) -> float | None:
    value = raw.get(key)
    return float(value) if isinstance(value, (int, float)) else None


def _optional_int(raw: dict[str, Any], key: str) -> int | None:
    value = raw.get(key)
    return (
        int(value)
        if isinstance(value, (int, float)) and not isinstance(value, bool)
        else None
    )


def _optional_bool(raw: dict[str, Any], key: str) -> bool | None:
    value = raw.get(key)
    return bool(value) if isinstance(value, bool) else None


def _optional_str(raw: dict[str, Any], key: str) -> str | None:
    value = raw.get(key)
    return str(value) if value is not None else None


def _string_list(raw: dict[str, Any], key: str) -> list[str]:
    value = raw.get(key)
    if isinstance(value, list):
        return [str(item) for item in value]
    if isinstance(value, str):
        return [value]
    return []


def _unwrap_explain_document(raw_payload: Any) -> dict[str, Any]:
    if isinstance(raw_payload, list):
        if not raw_payload or not isinstance(raw_payload[0], dict):
            raise PlanParseError(
                "EXPLAIN JSON list payload must contain a plan object."
            )
        doc = raw_payload[0]
    elif isinstance(raw_payload, dict):
        doc = raw_payload
    else:
        raise PlanParseError("EXPLAIN JSON payload must be a list or dictionary.")

    if "Plan" not in doc or not isinstance(doc["Plan"], dict):
        raise PlanParseError("EXPLAIN JSON object is missing required 'Plan' node.")
    return doc


def parse_explain_json(raw_payload: Any) -> ParsedExecutionPlan:
    """Parse PostgreSQL EXPLAIN (FORMAT JSON) output into a normalized execution plan tree."""
    doc = _unwrap_explain_document(raw_payload)
    counter = 0

    def build_node(
        raw_node: dict[str, Any],
        parent_id: str | None,
        depth: int,
    ) -> ExecutionPlanNode:
        nonlocal counter
        node_type = raw_node.get("Node Type")
        if not isinstance(node_type, str) or not node_type.strip():
            raise PlanParseError("Execution plan node is missing 'Node Type'.")

        node_id = f"n{counter}"
        counter += 1

        raw_children = raw_node.get("Plans") or []
        if not isinstance(raw_children, list):
            raise PlanParseError("Execution plan 'Plans' field must be a list.")

        children = [
            build_node(child, parent_id=node_id, depth=depth + 1)
            for child in raw_children
            if isinstance(child, dict)
        ]

        startup_cost = _optional_float(raw_node, "Startup Cost") or 0.0
        total_cost = _optional_float(raw_node, "Total Cost") or 0.0
        children_cost = sum(child.total_cost for child in children)
        exclusive_cost = round(max(0.0, total_cost - children_cost), 4)

        return ExecutionPlanNode(
            node_id=node_id,
            parent_id=parent_id,
            depth=depth,
            node_type=node_type,
            startup_cost=startup_cost,
            total_cost=total_cost,
            exclusive_cost=exclusive_cost,
            plan_rows=_optional_int(raw_node, "Plan Rows") or 0,
            plan_width=_optional_int(raw_node, "Plan Width"),
            actual_rows=_optional_int(raw_node, "Actual Rows"),
            actual_startup_time_ms=_optional_float(raw_node, "Actual Startup Time"),
            actual_total_time_ms=_optional_float(raw_node, "Actual Total Time"),
            actual_loops=_optional_int(raw_node, "Actual Loops"),
            rows_removed_by_filter=_optional_int(raw_node, "Rows Removed by Filter"),
            rows_removed_by_join_filter=_optional_int(
                raw_node, "Rows Removed by Join Filter"
            ),
            shared_hit_blocks=_optional_int(raw_node, "Shared Hit Blocks"),
            shared_read_blocks=_optional_int(raw_node, "Shared Read Blocks"),
            temp_read_blocks=_optional_int(raw_node, "Temp Read Blocks"),
            temp_written_blocks=_optional_int(raw_node, "Temp Written Blocks"),
            relation_name=_optional_str(raw_node, "Relation Name"),
            alias=_optional_str(raw_node, "Alias"),
            schema_name=_optional_str(raw_node, "Schema"),
            index_name=_optional_str(raw_node, "Index Name"),
            join_type=_optional_str(raw_node, "Join Type"),
            inner_unique=_optional_bool(raw_node, "Inner Unique"),
            sort_key=_string_list(raw_node, "Sort Key"),
            sort_method=_optional_str(raw_node, "Sort Method"),
            sort_space_used_kb=_optional_int(raw_node, "Sort Space Used"),
            sort_space_type=_optional_str(raw_node, "Sort Space Type"),
            filter_condition=_optional_str(raw_node, "Filter"),
            join_filter=_optional_str(raw_node, "Join Filter"),
            index_cond=_optional_str(raw_node, "Index Cond"),
            hash_cond=_optional_str(raw_node, "Hash Cond"),
            merge_cond=_optional_str(raw_node, "Merge Cond"),
            group_key=_string_list(raw_node, "Group Key"),
            strategy=_optional_str(raw_node, "Strategy"),
            parent_relationship=_optional_str(raw_node, "Parent Relationship"),
            subplan_name=_optional_str(raw_node, "Subplan Name"),
            parallel_aware=bool(raw_node.get("Parallel Aware", False)),
            children=children,
        )

    root = build_node(doc["Plan"], parent_id=None, depth=0)
    planning_time_ms = _optional_float(doc, "Planning Time")
    execution_time_ms = _optional_float(doc, "Execution Time")

    metrics = compute_plan_metrics(
        root=root,
        planning_time_ms=planning_time_ms,
        execution_time_ms=execution_time_ms,
    )
    react_flow = to_react_flow_graph(
        root,
        expensive_node_ids=set(metrics.expensive_node_ids),
        subtree_metrics=metrics.subtree_metrics,
    )

    normalized_tree_json: dict[str, Any] = {
        "root": root.to_dict(),
        "nodes": react_flow["nodes"],
        "edges": react_flow["edges"],
        "summary": metrics.to_dict(),
    }

    return ParsedExecutionPlan(
        root=root,
        metrics=metrics,
        react_flow=react_flow,
        normalized_tree_json=normalized_tree_json,
    )
