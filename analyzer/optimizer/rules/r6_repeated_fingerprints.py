"""Rule R6: Repeated expensive SQL query fingerprints."""

from typing import Any

from analyzer.optimizer.models import (
    OptimizationContext,
    OptimizationRecommendation,
    RuleEvaluationResult,
    SeverityLevel,
)
from analyzer.optimizer.scoring import clamp_confidence, compute_relevance_score

_MIN_REPEAT_COUNT = 5
_EXPENSIVE_ESTIMATED_COST = 1000.0
_EXPENSIVE_RUNTIME_MS = 50.0


class RuleR6RepeatedExpensiveFingerprints:
    """Identifies recurring query fingerprints that also incur high plan cost or latency."""

    rule_id = "R6"

    def evaluate(self, context: OptimizationContext) -> RuleEvaluationResult:
        fp = context.fingerprint_stats
        if fp is None:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="insufficient_evidence",
                reason="No historical fingerprint telemetry provided for recurring pattern evaluation.",
            )

        if fp.execution_count < _MIN_REPEAT_COUNT:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="passed",
                reason=(
                    f"Fingerprint executed {fp.execution_count} time(s), below recurring "
                    f"threshold ({_MIN_REPEAT_COUNT})."
                ),
            )

        effective_cost = (
            fp.avg_total_cost
            if fp.avg_total_cost is not None
            else (
                context.plan.metrics.total_cost
                if context.plan.metrics.total_cost > 0
                else None
            )
        )
        effective_runtime_ms = (
            fp.avg_execution_time_ms
            if fp.avg_execution_time_ms is not None
            else context.plan.metrics.execution_time_ms
        )

        if effective_cost is None and effective_runtime_ms is None:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="insufficient_evidence",
                reason=(
                    "Fingerprint frequency is known, but neither planner cost nor runtime "
                    "metrics are available."
                ),
            )

        cost_is_high = (
            effective_cost is not None and effective_cost >= _EXPENSIVE_ESTIMATED_COST
        )
        runtime_is_high = (
            effective_runtime_ms is not None
            and effective_runtime_ms >= _EXPENSIVE_RUNTIME_MS
        )

        # High execution frequency alone does not mean a query is inefficient.
        if not cost_is_high and not runtime_is_high:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="passed",
                reason=(
                    f"Fingerprint recurred {fp.execution_count} time(s), but per-execution "
                    "cost and runtime remain low; frequency alone does not indicate a bottleneck."
                ),
            )

        severity: SeverityLevel = "medium"
        if (
            (fp.execution_count >= 20 and (effective_cost or 0.0) >= 5000.0)
            or (
                effective_runtime_ms is not None
                and effective_runtime_ms >= 250.0
                and fp.execution_count >= 10
            )
            or (fp.execution_count >= 100 and (effective_cost or 0.0) >= 2000.0)
        ):
            severity = "high"

        confidence = 0.72
        if effective_runtime_ms is not None:
            confidence += 0.14
        if fp.execution_count >= 15:
            confidence += 0.08
        confidence = clamp_confidence(confidence)

        metric_basis = (
            "measured_runtime_and_planner_cost"
            if effective_runtime_ms is not None
            else "planner_estimated_cost_only"
        )
        evidence: dict[str, Any] = {
            "sql_fingerprint": fp.sql_fingerprint,
            "execution_count": fp.execution_count,
            "metric_basis": metric_basis,
            "avg_total_cost": round(effective_cost, 2)
            if effective_cost is not None
            else None,
            "max_total_cost": round(fp.max_total_cost, 2)
            if fp.max_total_cost is not None
            else None,
            "cumulative_estimated_cost": round(fp.execution_count * effective_cost, 2)
            if effective_cost is not None
            else None,
            "avg_execution_time_ms": round(effective_runtime_ms, 3)
            if effective_runtime_ms is not None
            else None,
            "max_execution_time_ms": round(fp.max_execution_time_ms, 3)
            if fp.max_execution_time_ms is not None
            else None,
            "cumulative_execution_time_ms": round(
                fp.execution_count * effective_runtime_ms, 3
            )
            if effective_runtime_ms is not None
            else None,
            "window_hours": fp.window_hours,
            "node_ids": [context.plan.root.node_id],
        }

        cost_summary = (
            f"avg planner cost {effective_cost:,.1f} "
            f"(cumulative est. {fp.execution_count * effective_cost:,.0f})"
            if effective_cost is not None
            else ""
        )
        runtime_summary = (
            f"avg measured execution time {effective_runtime_ms:.1f} ms"
            if effective_runtime_ms is not None
            else "planner-only estimate (no measured execution time)"
        )
        impact_text = "; ".join(
            part for part in (cost_summary, runtime_summary) if part
        )

        rec = OptimizationRecommendation(
            rule_id=self.rule_id,
            category="workload",
            severity=severity,
            title=f"Expensive recurring query pattern ({fp.execution_count} runs)",
            explanation=(
                f"Query fingerprint {fp.sql_fingerprint[:12]}... executed {fp.execution_count} "
                f"times in this workspace with {impact_text}. Repeated execution amplifies "
                "cumulative CPU, buffer I/O, and connection contention."
            ),
            evidence=evidence,
            suggested_action=(
                "Prioritize indexing or SQL rewrites for this template first, evaluate "
                "application-level or Redis caching with short TTLs for read-tolerant results, "
                "and check callers for N+1 or unbatched loop invocations."
            ),
            trade_offs=(
                "Result caching introduces invalidation and staleness considerations; "
                "materialized views or supporting indexes increase write amplification and storage."
            ),
            confidence_score=confidence,
            dedupe_key=f"fingerprint:{fp.sql_fingerprint}",
            relevance_score=compute_relevance_score(
                severity,
                confidence,
                min(1.0, fp.execution_count / 50.0),
            ),
        )
        return RuleEvaluationResult(
            rule_id=self.rule_id,
            status="triggered",
            recommendations=[rec],
        )
