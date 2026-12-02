"""Deterministic evidence-based SQL optimization recommendation engine."""

from collections.abc import Sequence

from analyzer.execution_plan.plan_parser import ParsedExecutionPlan
from analyzer.optimizer.models import (
    FingerprintStatistics,
    IndexDefinition,
    OptimizationContext,
    RecommendationBatchResult,
    RuleDiagnostic,
    TableStatistics,
)
from analyzer.optimizer.rules import (
    RuleR1IndexingOpportunity,
    RuleR2ExpensiveSort,
    RuleR3CardinalityMismatch,
    RuleR4NestedLoopJoin,
    RuleR5HighBufferReads,
    RuleR6RepeatedExpensiveFingerprints,
    RuleR7SelectStar,
    RuleR8CorrelatedSubquery,
    RuleR9LargeOffset,
    RuleR10UnsuitableIndexDesign,
)
from analyzer.optimizer.rules.base import OptimizationRule
from analyzer.optimizer.scoring import deduplicate_and_rank
from analyzer.parser.sql_parser import ParsedSQLMetadata


class RecommendationEngine:
    """Orchestrates deterministic rules, deduplication, and relevance sorting."""

    def __init__(self, rules: Sequence[OptimizationRule] | None = None) -> None:
        self._rules: tuple[OptimizationRule, ...] = (
            tuple(rules)
            if rules is not None
            else (
                RuleR1IndexingOpportunity(),
                RuleR2ExpensiveSort(),
                RuleR3CardinalityMismatch(),
                RuleR4NestedLoopJoin(),
                RuleR5HighBufferReads(),
                RuleR6RepeatedExpensiveFingerprints(),
                RuleR7SelectStar(),
                RuleR8CorrelatedSubquery(),
                RuleR9LargeOffset(),
                RuleR10UnsuitableIndexDesign(),
            )
        )

    def analyze(
        self,
        plan: ParsedExecutionPlan,
        sql_metadata: ParsedSQLMetadata | None = None,
        *,
        table_stats: dict[str, TableStatistics] | None = None,
        index_metadata: dict[str, list[IndexDefinition]] | None = None,
        fingerprint_stats: FingerprintStatistics | None = None,
    ) -> RecommendationBatchResult:
        """Evaluate all configured rules against parsed plan and AST metadata."""
        context = OptimizationContext(
            plan=plan,
            sql_metadata=sql_metadata,
            table_stats=table_stats or {},
            index_metadata=index_metadata or {},
            fingerprint_stats=fingerprint_stats,
        )

        raw_recommendations = []
        diagnostics: dict[str, RuleDiagnostic] = {}

        for rule in self._rules:
            result = rule.evaluate(context)
            raw_recommendations.extend(result.recommendations)
            diagnostics[result.rule_id] = RuleDiagnostic(
                rule_id=result.rule_id,
                status=result.status,
                reason=result.reason,
                findings_count=len(result.recommendations),
            )

        deduped, duplicates_removed = deduplicate_and_rank(raw_recommendations)

        return RecommendationBatchResult(
            recommendations=deduped,
            diagnostics=diagnostics,
            total_raw_findings=len(raw_recommendations),
            duplicates_removed=duplicates_removed,
        )
