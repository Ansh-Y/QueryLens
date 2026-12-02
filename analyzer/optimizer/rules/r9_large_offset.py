"""Rule R9: Large OFFSET pagination detection and keyset cursor recommendation."""

from typing import Any

from analyzer.execution_plan.plan_tree import iter_preorder
from analyzer.optimizer.models import (
    OptimizationContext,
    OptimizationRecommendation,
    RuleEvaluationResult,
    SeverityLevel,
)
from analyzer.optimizer.scoring import clamp_confidence, compute_relevance_score

_LARGE_OFFSET_THRESHOLD = 500
_HIGH_OFFSET_THRESHOLD = 10000


class RuleR9LargeOffset:
    """Flags deep OFFSET pagination that forces PostgreSQL to scan and discard leading rows."""

    rule_id = "R9"

    def evaluate(self, context: OptimizationContext) -> RuleEvaluationResult:
        meta = context.sql_metadata
        if meta is None:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="insufficient_evidence",
                reason="SQL AST metadata not provided; cannot inspect OFFSET pagination clause.",
            )

        if not meta.has_offset:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="passed",
                reason="Query does not use OFFSET pagination.",
            )

        if meta.offset_value is None:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="insufficient_evidence",
                reason=(
                    "OFFSET uses a non-literal expression or bind parameter; numeric offset "
                    "depth cannot be verified statically."
                ),
            )

        offset_val = meta.offset_value
        if offset_val < _LARGE_OFFSET_THRESHOLD:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="passed",
                reason=(
                    f"OFFSET {offset_val} is below the large-offset pagination threshold "
                    f"({_LARGE_OFFSET_THRESHOLD} rows)."
                ),
            )

        all_nodes = list(iter_preorder(context.plan.root))
        limit_nodes = [n for n in all_nodes if n.node_type == "Limit"]
        sort_nodes = [n for n in all_nodes if n.node_type == "Sort"]

        severity: SeverityLevel = "medium"
        if offset_val >= _HIGH_OFFSET_THRESHOLD or (
            offset_val >= 2000 and context.plan.metrics.total_cost >= 2000.0
        ):
            severity = "high"

        confidence = 0.87
        if meta.has_order_by:
            confidence += 0.05
        if limit_nodes:
            confidence += 0.04
        confidence = clamp_confidence(confidence)

        order_cols = [
            item.get("column", "")
            for item in meta.order_by_columns
            if item.get("column")
        ]
        if meta.has_order_by and order_cols:
            cols_hint = ", ".join(order_cols[:2])
            suggested_action = (
                f"Replace OFFSET {offset_val} with keyset (seek) pagination filtering against the "
                f"last seen ({cols_hint}, id) tuple supported by an index matching the sort direction."
            )
        else:
            suggested_action = (
                f"Add a deterministic unique ORDER BY (for example, ORDER BY created_at DESC, id DESC) "
                f"and switch from OFFSET {offset_val} to keyset (cursor) pagination."
            )

        evidence: dict[str, Any] = {
            "offset_value": offset_val,
            "threshold": _LARGE_OFFSET_THRESHOLD,
            "has_order_by": meta.has_order_by,
            "order_by_columns": order_cols,
            "total_plan_cost": context.plan.metrics.total_cost,
            "sort_cost_total": round(sum(n.exclusive_cost for n in sort_nodes), 2),
            "node_ids": [n.node_id for n in (limit_nodes or [context.plan.root])],
        }

        rec = OptimizationRecommendation(
            rule_id=self.rule_id,
            category="pagination",
            severity=severity,
            title=f"Large OFFSET {offset_val:,} scans and discards leading rows",
            explanation=(
                f"Pagination with OFFSET {offset_val:,} requires PostgreSQL to produce, sort/filter, "
                "and discard the first "
                f"{offset_val:,} matching rows on every request. Latency degrades linearly O(offset + limit) "
                "as users paginate deeper."
            ),
            evidence=evidence,
            suggested_action=suggested_action,
            trade_offs=(
                "Keyset/cursor pagination prevents arbitrary random jumps to explicit page numbers "
                "(e.g., jumping directly to page 50) and requires stable unique tie-breaker ordering."
            ),
            confidence_score=confidence,
            dedupe_key=f"offset:{offset_val}",
            relevance_score=compute_relevance_score(
                severity,
                confidence,
                min(1.0, offset_val / 20000.0),
            ),
        )
        return RuleEvaluationResult(
            rule_id=self.rule_id,
            status="triggered",
            recommendations=[rec],
        )
