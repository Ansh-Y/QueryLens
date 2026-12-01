"""Rule R4: Potentially inefficient nested-loop join structures."""

from typing import Any

from analyzer.execution_plan.plan_tree import iter_preorder
from analyzer.optimizer.models import (
    OptimizationContext,
    OptimizationRecommendation,
    RuleEvaluationResult,
    SeverityLevel,
)
from analyzer.optimizer.scoring import clamp_confidence, compute_relevance_score

_HIGH_OUTER_ROWS = 500
_SEQ_SCAN_INNER_OUTER_ROWS = 50
_HIGH_LOOP_COUNT = 1000


class RuleR4NestedLoopJoin:
    """Identifies nested-loop joins with high outer cardinality or unindexed inner scans."""

    rule_id = "R4"

    def evaluate(self, context: OptimizationContext) -> RuleEvaluationResult:
        recommendations: list[OptimizationRecommendation] = []
        nl_nodes = [
            n for n in iter_preorder(context.plan.root) if n.node_type == "Nested Loop"
        ]

        if not nl_nodes:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="passed",
                reason="No Nested Loop join operators in execution plan.",
            )

        for node in nl_nodes:
            outer = node.children[0] if len(node.children) >= 1 else None
            inner = node.children[1] if len(node.children) >= 2 else None
            if outer is None or inner is None:
                continue

            outer_rows = max(outer.plan_rows, outer.actual_rows or 0)
            inner_loops = inner.actual_loops
            inner_is_seq = inner.node_type == "Seq Scan"

            repeated_inner_seq = inner_is_seq and (
                outer_rows >= _SEQ_SCAN_INNER_OUTER_ROWS
                or (
                    inner_loops is not None
                    and inner_loops >= _SEQ_SCAN_INNER_OUTER_ROWS
                )
            )
            large_outer_input = outer_rows >= _HIGH_OUTER_ROWS
            high_loop_amplification = (
                inner_loops is not None
                and inner_loops >= _HIGH_LOOP_COUNT
                and ((inner.actual_total_time_ms or 0.0) * inner_loops >= 50.0)
            )
            cost_heavy_join = node.cost_share_pct >= 30.0 and outer_rows >= 250

            if not (
                repeated_inner_seq
                or large_outer_input
                or high_loop_amplification
                or cost_heavy_join
            ):
                continue

            severity: SeverityLevel = (
                "high" if repeated_inner_seq or outer_rows >= 5000 else "medium"
            )
            confidence = 0.65
            if repeated_inner_seq:
                confidence += 0.18
            if inner_loops is not None and inner_loops >= _HIGH_LOOP_COUNT:
                confidence += 0.1
            confidence = clamp_confidence(confidence)

            inner_target = inner.relation_name or inner.node_type
            evidence: dict[str, Any] = {
                "node_ids": [node.node_id, outer.node_id, inner.node_id],
                "join_type": node.join_type,
                "join_filter": node.join_filter,
                "outer_node_type": outer.node_type,
                "outer_plan_rows": outer.plan_rows,
                "outer_actual_rows": outer.actual_rows,
                "inner_node_type": inner.node_type,
                "inner_relation": inner.relation_name,
                "inner_index_name": inner.index_name,
                "inner_actual_loops": inner_loops,
                "cost_share_pct": node.cost_share_pct,
            }

            if repeated_inner_seq and inner.relation_name:
                suggested = (
                    f"Inner child performs a Seq Scan on '{inner.relation_name}' per outer row. "
                    "Verify whether an index exists on the join key or rewrite non-equi "
                    "predicates so the planner can use an indexed lookup or Hash/Merge Join."
                )
            else:
                suggested = (
                    "Check join selectivity and table statistics; if the outer branch emits "
                    "many rows without a small LIMIT, evaluate whether an index on the inner join "
                    "key or refreshed statistics allows a better plan."
                )

            recommendations.append(
                OptimizationRecommendation(
                    rule_id=self.rule_id,
                    category="joins",
                    severity=severity,
                    title=f"Potentially costly Nested Loop over {outer_rows:,} outer rows",
                    explanation=(
                        f"Nested Loop executes '{inner.node_type}' on '{inner_target}' across "
                        f"~{outer_rows:,} outer rows"
                        + (f" ({inner_loops:,} actual loops)" if inner_loops else "")
                        + f", representing {node.cost_share_pct:.1f}% of plan cost."
                    ),
                    evidence=evidence,
                    suggested_action=suggested,
                    trade_offs=(
                        "Nested Loop joins are optimal when the outer side is small, indexed "
                        "inner lookups are cheap, or LIMIT stops early. Replacing them with a "
                        "Hash Join increases work_mem usage and builds a full hash table before "
                        "returning the first row."
                    ),
                    confidence_score=confidence,
                    dedupe_key=f"{outer.node_type}:{inner_target}:{node.join_type or 'Inner'}",
                    relevance_score=compute_relevance_score(
                        severity, confidence, node.hotspot_score
                    ),
                )
            )

        if not recommendations:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="passed",
                reason="Nested Loop joins operate over selective outer row counts.",
            )
        return RuleEvaluationResult(
            rule_id=self.rule_id,
            status="triggered",
            recommendations=recommendations,
        )
