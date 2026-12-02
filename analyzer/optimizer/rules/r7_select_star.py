"""Rule R7: SELECT * column over-fetching detection via AST projection analysis."""

from typing import Any

from analyzer.execution_plan.plan_tree import iter_preorder
from analyzer.optimizer.models import (
    OptimizationContext,
    OptimizationRecommendation,
    RuleEvaluationResult,
    SeverityLevel,
)
from analyzer.optimizer.scoring import clamp_confidence, compute_relevance_score


class RuleR7SelectStar:
    """Detects SELECT * / alias.* projections while ignoring COUNT(*) and EXISTS idioms."""

    rule_id = "R7"

    def evaluate(self, context: OptimizationContext) -> RuleEvaluationResult:
        meta = context.sql_metadata
        if meta is None:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="insufficient_evidence",
                reason="SQL AST metadata not provided; cannot inspect SELECT projection list.",
            )

        if meta.select_star_count <= 0 or not meta.select_star_targets:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="passed",
                reason="Query projects explicit columns rather than SELECT *.",
            )

        root = context.plan.root
        plan_width = root.plan_width or 0
        plan_rows = root.plan_rows
        uses_index_only = any(
            n.node_type == "Index Only Scan" for n in iter_preorder(root)
        )
        sort_or_hash_present = context.plan.metrics.has_sort or any(
            "Hash" in n.node_type for n in iter_preorder(root)
        )

        severity: SeverityLevel = "low"
        if (
            (plan_rows >= 5000 and plan_width >= 64)
            or plan_rows >= 25000
            or meta.has_joins
            and plan_rows >= 1000
        ):
            severity = "medium"

        confidence = 0.88
        if meta.tables:
            confidence += 0.05
        if sort_or_hash_present and not uses_index_only:
            confidence += 0.03
        confidence = clamp_confidence(confidence)

        unique_targets: list[str] = []
        for target in meta.select_star_targets:
            if target not in unique_targets:
                unique_targets.append(target)

        evidence: dict[str, Any] = {
            "wildcard_projections": unique_targets,
            "wildcard_count": meta.select_star_count,
            "tables_referenced": list(meta.tables),
            "root_plan_width_bytes": root.plan_width,
            "root_plan_rows": plan_rows,
            "has_sort_or_hash": sort_or_hash_present,
            "node_ids": [root.node_id],
        }

        width_note = (
            f" (estimated {plan_width} bytes/row across {plan_rows:,} rows)"
            if root.plan_width is not None
            else ""
        )
        targets_label = ", ".join(unique_targets)

        rec = OptimizationRecommendation(
            rule_id=self.rule_id,
            category="projection",
            severity=severity,
            title=f"Replace wildcard projection ({targets_label}) with explicit columns",
            explanation=(
                f"Query projects all columns via '{targets_label}'{width_note}. "
                "Fetching unneeded attributes prevents PostgreSQL from using covering "
                "Index-Only Scans, increases TOAST/heap fetches, inflates sort and hash "
                "memory usage, and transfers unnecessary payload bytes."
            ),
            evidence=evidence,
            suggested_action=(
                "Enumerate only the specific columns consumed by your caller in the SELECT "
                "list so PostgreSQL can narrow tuple width and potentially serve queries "
                "via covering indexes."
            ),
            trade_offs=(
                "Listing explicit columns requires updating the query when newly added "
                "columns are legitimately needed downstream."
            ),
            confidence_score=confidence,
            dedupe_key="select_star",
            relevance_score=compute_relevance_score(
                severity,
                confidence,
                min(1.0, (plan_width / 256.0) * (1.0 if plan_rows >= 1000 else 0.4)),
            ),
        )
        return RuleEvaluationResult(
            rule_id=self.rule_id,
            status="triggered",
            recommendations=[rec],
        )
