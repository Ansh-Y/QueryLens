"""Typed domain models for QueryLens deterministic SQL optimization rules."""

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from analyzer.execution_plan.plan_parser import ParsedExecutionPlan
from analyzer.parser.sql_parser import ParsedSQLMetadata

SeverityLevel = Literal["critical", "high", "medium", "low", "info"]
RuleStatus = Literal["triggered", "passed", "insufficient_evidence"]


@dataclass(frozen=True)
class TableStatistics:
    """Catalog-level estimated row count for a target relation."""

    table_name: str
    estimated_rows: int


@dataclass(frozen=True)
class IndexDefinition:
    """Metadata describing an existing PostgreSQL index on a target table."""

    table_name: str
    index_name: str
    columns: list[str] = field(default_factory=list)
    is_unique: bool = False
    index_def: str = ""


@dataclass(frozen=True)
class FingerprintStatistics:
    """Historical execution statistics for a normalized SQL fingerprint within a workspace."""

    sql_fingerprint: str
    execution_count: int
    avg_total_cost: float | None = None
    max_total_cost: float | None = None
    avg_execution_time_ms: float | None = None
    max_execution_time_ms: float | None = None
    avg_planning_time_ms: float | None = None
    window_hours: int | None = None


@dataclass(frozen=True)
class OptimizationContext:
    """Input bundle evaluated independently by every optimization rule."""

    plan: ParsedExecutionPlan
    sql_metadata: ParsedSQLMetadata | None = None
    table_stats: dict[str, TableStatistics] = field(default_factory=dict)
    index_metadata: dict[str, list[IndexDefinition]] = field(default_factory=dict)
    fingerprint_stats: FingerprintStatistics | None = None


@dataclass(frozen=True)
class OptimizationRecommendation:
    """Evidence-backed optimization recommendation emitted by a deterministic rule."""

    rule_id: str
    category: str
    severity: SeverityLevel
    title: str
    explanation: str
    evidence: dict[str, Any]
    suggested_action: str
    trade_offs: str
    confidence_score: float
    dedupe_key: str = ""
    relevance_score: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize recommendation to JSON-compatible dictionary."""
        return asdict(self)


@dataclass(frozen=True)
class RuleDiagnostic:
    """Evaluation status of a single rule across a query run."""

    rule_id: str
    status: RuleStatus
    reason: str | None = None
    findings_count: int = 0


@dataclass(frozen=True)
class RuleEvaluationResult:
    """Output produced by evaluating one independent optimization rule."""

    rule_id: str
    status: RuleStatus
    recommendations: list[OptimizationRecommendation] = field(default_factory=list)
    reason: str | None = None


@dataclass(frozen=True)
class RecommendationBatchResult:
    """Deduplicated, relevance-sorted output from RecommendationEngine."""

    recommendations: list[OptimizationRecommendation]
    diagnostics: dict[str, RuleDiagnostic]
    total_raw_findings: int
    duplicates_removed: int
