"""Rule R3: Estimated versus actual row-count mismatch (cardinality estimation error)."""

from typing import Any

from analyzer.execution_plan.plan_tree import iter_preorder
from analyzer.optimizer.models import (
    OptimizationContext,
    OptimizationRecommendation,
    RuleEvaluationResult,
    SeverityLevel,
)
from analyzer.optimizer.scoring import clamp_confidence, compute_relevance_score

_MIN_MISMATCH_RATIO = 5.0
_MIN_ABS_ROW_SCALE = 50


class RuleR3CardinalityMismatch:
    """Compares planner Plan Rows vs runtime Actual Rows when runtime telemetry is present."""

    rule_id = "R3"

    def evaluate(self, context: OptimizationContext) -> RuleEvaluationResult:
        nodes = list(iter_preorder(context.plan.root))
        nodes_with_actuals = [n for n in nodes if n.actual_rows is not None]

        if not nodes_with_actuals:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="insufficient_evidence",
                reason="Actual row counts unavailable (requires EXPLAIN ANALYZE telemetry).",
            )

        recommendations: list[OptimizationRecommendation] = []
        for node in nodes_with_actuals:
            actual = node.actual_rows
            assert actual is not None
            estimated = node.plan_rows

            if max(actual, estimated) < _MIN_ABS_ROW_SCALE:
                continue

            est_denom = max(1, estimated)
            act_denom = max(1, actual)
            ratio = max(act_denom / est_denom, est_denom / act_denom)
            if ratio < _MIN_MISMATCH_RATIO:
                continue

            direction = "underestimated" if actual > estimated else "overestimated"
            severity: SeverityLevel = "high" if ratio >= 20.0 else "medium"
            confidence = clamp_confidence(0.75 + min(0.2, ratio / 100.0))

            target = node.relation_name or node.node_type
            evidence: dict[str, Any] = {
                "node_ids": [node.node_id],
                "node_type": node.node_type,
                "relation": node.relation_name,
                "plan_rows": estimated,
                "actual_rows": actual,
                "mismatch_ratio": round(ratio, 2),
                "direction": direction,
                "filter_condition": node.filter_condition,
            }

            recommendations.append(
                OptimizationRecommendation(
                    rule_id=self.rule_id,
                    category="cardinality",
                    severity=severity,
                    title=(
                        f"Cardinality {direction} on {target} "
                        f"({estimated:,} est vs {actual:,} actual)"
                    ),
                    explanation=(
                        f"{node.node_type} on '{target}' {direction} row cardinality by "
                        f"{ratio:.1f}x (estimated {estimated:,}, actual {actual:,}), which can "
                        "mislead join strategy and scan selection."
                    ),
                    evidence=evidence,
                    suggested_action=(
                        f"Run ANALYZE {node.relation_name} to refresh planner statistics; if "
                        "multiple correlated columns appear in WHERE predicates, evaluate "
                        "CREATE STATISTICS (dependencies/ndistinct) or increasing "
                        "default_statistics_target."
                        if node.relation_name
                        else "Inspect stale table statistics via ANALYZE on underlying relations "
                        "and check non-sargable filter expressions."
                    ),
                    trade_offs=(
                        "Higher statistics targets and extended statistics improve planner "
                        "estimates at the cost of slightly longer ANALYZE duration and modest "
                        "pg_statistic catalog overhead."
                    ),
                    confidence_score=confidence,
                    dedupe_key=f"{node.node_type}:{target}:{direction}",
                    relevance_score=compute_relevance_score(
                        severity, confidence, node.hotspot_score
                    ),
                )
            )

        if not recommendations:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="passed",
                reason="Estimated and actual row counts align within acceptable thresholds.",
            )
        return RuleEvaluationResult(
            rule_id=self.rule_id,
            status="triggered",
            recommendations=recommendations,
        )
