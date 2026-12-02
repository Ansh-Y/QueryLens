"""Rule R8: AST-aware and plan-verified correlated subquery detection."""

from typing import Any

from analyzer.execution_plan.plan_tree import ExecutionPlanNode, iter_preorder
from analyzer.optimizer.models import (
    OptimizationContext,
    OptimizationRecommendation,
    RuleEvaluationResult,
    SeverityLevel,
)
from analyzer.optimizer.scoring import clamp_confidence, compute_relevance_score

_MIN_OUTER_ROWS_FOR_CORRELATION = 10
_MIN_PLAN_COST_WITHOUT_SUBPLAN = 200.0
_MAX_DECORRELATED_PASS_COST = 10000.0


def _build_parent_map(root: ExecutionPlanNode) -> dict[str, ExecutionPlanNode]:
    parents: dict[str, ExecutionPlanNode] = {}
    for node in iter_preorder(root):
        for child in node.children:
            parents[child.node_id] = node
    return parents


class RuleR8CorrelatedSubquery:
    """Detects correlated subqueries backed by SubPlan or repeated execution evidence."""

    rule_id = "R8"

    def evaluate(self, context: OptimizationContext) -> RuleEvaluationResult:
        meta = context.sql_metadata
        all_nodes = list(iter_preorder(context.plan.root))
        parent_map = _build_parent_map(context.plan.root)

        subplan_nodes = [
            node
            for node in all_nodes
            if node.parent_relationship == "SubPlan"
            or (
                node.subplan_name is not None
                and node.subplan_name.startswith("SubPlan")
            )
        ]
        semi_or_anti_joins = [
            node for node in all_nodes if node.join_type in {"Semi", "Anti"}
        ]
        nested_loops = [node for node in all_nodes if node.node_type == "Nested Loop"]

        has_ast_correlation = bool(meta and meta.has_correlated_subquery)
        ast_correlations = list(meta.correlated_subqueries) if meta else []

        if meta is None and not subplan_nodes:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="insufficient_evidence",
                reason="SQL AST metadata not provided and no SubPlan operators appear in the plan.",
            )

        if not has_ast_correlation and not subplan_nodes:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="passed",
                reason="No correlated subqueries or SubPlan operators detected.",
            )

        # If AST contains a correlated subquery (e.g. EXISTS) that PostgreSQL cleanly
        # decorrelated into a Hash/Merge Semi or Anti Join with no SubPlan loops, do not
        # suggest blindly rewriting it to a JOIN.
        if (
            has_ast_correlation
            and not subplan_nodes
            and semi_or_anti_joins
            and context.plan.metrics.total_cost < _MAX_DECORRELATED_PASS_COST
        ):
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="passed",
                reason=(
                    "AST contains a correlated subquery, which PostgreSQL already decorrelated "
                    "into a Semi/Anti Join without per-row SubPlan re-execution."
                ),
            )

        high_loop_nested_loop = any(
            (nl.plan_rows >= 50 or (nl.actual_loops or 0) >= 50)
            and any(
                child.parent_relationship == "Inner"
                and ((child.actual_loops or 0) >= 50 or nl.total_cost >= 200.0)
                for child in nl.children
            )
            for nl in nested_loops
        )

        # Require concrete execution-plan evidence of repeated evaluation or meaningful cost.
        meaningful_subplan = False
        subplan_evidence: list[dict[str, Any]] = []
        max_parent_cost = 0.0
        for sp in subplan_nodes:
            parent = parent_map.get(sp.node_id)
            parent_rows = parent.plan_rows if parent else 1
            parent_cost = parent.total_cost if parent else sp.total_cost
            max_parent_cost = max(max_parent_cost, parent_cost)
            actual_loops = sp.actual_loops
            if (
                parent_rows >= _MIN_OUTER_ROWS_FOR_CORRELATION
                or parent_cost >= 50.0
                or (
                    actual_loops is not None
                    and actual_loops >= _MIN_OUTER_ROWS_FOR_CORRELATION
                )
            ):
                meaningful_subplan = True
            subplan_evidence.append(
                {
                    "subplan_node_id": sp.node_id,
                    "subplan_name": sp.subplan_name,
                    "node_type": sp.node_type,
                    "subplan_cost": sp.total_cost,
                    "parent_node_id": parent.node_id if parent else None,
                    "parent_plan_rows": parent_rows,
                    "parent_total_cost": parent_cost,
                    "actual_loops": actual_loops,
                }
            )

        ast_only_expensive = (
            has_ast_correlation
            and not semi_or_anti_joins
            and (
                high_loop_nested_loop
                or context.plan.metrics.total_cost >= _MIN_PLAN_COST_WITHOUT_SUBPLAN
            )
        )

        if not meaningful_subplan and not ast_only_expensive:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="insufficient_evidence",
                reason=(
                    "Correlated pattern operates over very small outer row estimates or lacks "
                    "repeated SubPlan cost amplification in the execution plan."
                ),
            )

        severity: SeverityLevel = "medium"
        if (
            max_parent_cost >= 10000.0
            or context.plan.metrics.total_cost >= 10000.0
            or any(
                (entry.get("actual_loops") or 0) >= 1000 for entry in subplan_evidence
            )
        ):
            severity = "high"

        confidence = 0.72
        if has_ast_correlation:
            confidence += 0.1
        if subplan_nodes:
            confidence += 0.12
        confidence = clamp_confidence(confidence)

        in_target_list = any(item.get("in_target_list") for item in ast_correlations)
        outer_refs = sorted(
            {
                str(ref)
                for item in ast_correlations
                for ref in item.get("outer_refs", [])
            }
        )
        node_ids = [sp.node_id for sp in subplan_nodes] or [context.plan.root.node_id]

        if in_target_list:
            suggested_action = (
                "Pre-aggregate the correlated scalar subquery into a grouped CTE or derived "
                "table joined with LEFT JOIN ON the correlation key (preserving outer rows "
                "with zero matches), and verify the SubPlan disappears in EXPLAIN."
            )
        else:
            suggested_action = (
                "Verify whether PostgreSQL can decorrelate this pattern by isolating disjunctive "
                "EXISTS/IN predicates or pre-computing the inner key set in a CTE; only convert "
                "to a JOIN if join cardinality is 1:1 or pre-deduplicated to avoid row multiplication."
            )

        refs_note = (
            f" referencing outer column(s) {', '.join(outer_refs)}"
            if outer_refs
            else ""
        )
        plan_note = (
            f"{len(subplan_nodes)} SubPlan operator(s) executed per outer row (peak parent cost {max_parent_cost:,.1f})"
            if subplan_nodes
            else f"repeated Nested Loop / lateral evaluation (plan cost {context.plan.metrics.total_cost:,.1f})"
        )

        rec = OptimizationRecommendation(
            rule_id=self.rule_id,
            category="subqueries",
            severity=severity,
            title="Correlated subquery triggers repeated per-row SubPlan evaluation",
            explanation=(
                f"AST and execution plan indicate a correlated subquery{refs_note} producing "
                f"{plan_note}. PostgreSQL cannot hoist a correlated SubPlan into a single-pass "
                "hash or merge join when evaluated per row."
            ),
            evidence={
                "ast_correlations": ast_correlations,
                "outer_references": outer_refs,
                "subplans": subplan_evidence,
                "total_plan_cost": context.plan.metrics.total_cost,
                "node_ids": node_ids,
            },
            suggested_action=suggested_action,
            trade_offs=(
                "Replacing correlated EXISTS/scalar subqueries with an ungrouped INNER JOIN can "
                "duplicate outer rows on 1:N relationships or drop outer rows without matches; "
                "always validate result semantics and cardinalities before refactoring."
            ),
            confidence_score=confidence,
            dedupe_key=f"correlated:{','.join(outer_refs) or 'subplan'}",
            relevance_score=compute_relevance_score(
                severity,
                confidence,
                min(1.0, context.plan.metrics.total_cost / 10000.0),
            ),
        )
        return RuleEvaluationResult(
            rule_id=self.rule_id,
            status="triggered",
            recommendations=[rec],
        )
