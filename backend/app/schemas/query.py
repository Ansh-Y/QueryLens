"""Pydantic v2 schemas for SQL validation, query analysis jobs, plans, and recommendations."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class SQLValidationErrorSchema(BaseModel):
    """Structured SQL validation error returned by the pglast parser."""

    code: str
    message: str
    location: int | None = None


class SQLMetadataSchema(BaseModel):
    """AST structural metadata extracted from a valid PostgreSQL SELECT statement."""

    statement_type: str
    tables: list[str]
    cte_names: list[str]
    columns: list[str]
    joins: list[str]
    where_conditions_count: int
    has_joins: bool
    has_subquery: bool
    has_order_by: bool
    has_group_by: bool
    has_aggregation: bool
    has_distinct: bool
    has_limit: bool
    select_star_count: int = 0
    select_star_targets: list[str] = Field(default_factory=list)
    has_offset: bool = False
    offset_value: int | None = None
    has_correlated_subquery: bool = False
    correlated_subqueries: list[dict[str, Any]] = Field(default_factory=list)
    filter_predicates: list[dict[str, str]] = Field(default_factory=list)
    order_by_columns: list[dict[str, str]] = Field(default_factory=list)


class QueryValidateRequest(BaseModel):
    """Request body for synchronous PostgreSQL AST SQL validation."""

    sql: str = Field(min_length=1, max_length=50000)


class QueryValidateResponse(BaseModel):
    """Response payload for POST /api/v1/queries/validate."""

    is_valid: bool
    normalized_sql: str | None = None
    sql_fingerprint: str | None = None
    normalized_template: str | None = None
    metadata: SQLMetadataSchema | None = None
    errors: list[SQLValidationErrorSchema] = Field(default_factory=list)


class QueryAnalyzeRequest(BaseModel):
    """Request body for asynchronous PostgreSQL EXPLAIN job submission."""

    sql: str = Field(min_length=1, max_length=50000)
    connection_id: uuid.UUID | None = None
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class QueryAnalyzeResponse(BaseModel):
    """Accepted job response returned by POST /api/v1/queries/analyze."""

    job_id: uuid.UUID
    query_run_id: uuid.UUID
    connection_id: uuid.UUID
    status: str
    sql_fingerprint: str | None = None
    celery_task_id: str | None = None
    metadata: SQLMetadataSchema | None = None


class QueryJobStatusResponse(BaseModel):
    """Lifecycle status and summary metrics for an asynchronous query analysis job."""

    job_id: uuid.UUID
    query_run_id: uuid.UUID
    connection_id: uuid.UUID
    status: str
    sql_fingerprint: str | None = None
    celery_task_id: str | None = None
    explain_mode: str
    planning_time_ms: float | None = None
    total_cost: float | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    has_plan: bool


class QueryPlanResponse(BaseModel):
    """Persisted PostgreSQL execution plan JSON and normalized React Flow tree."""

    query_run_id: uuid.UUID
    connection_id: uuid.UUID
    status: str
    raw_sql: str
    normalized_sql: str | None = None
    sql_fingerprint: str | None = None
    planning_time_ms: float | None = None
    total_cost: float | None = None
    node_count: int
    max_depth: int
    has_seq_scan: bool
    has_index_scan: bool
    has_nested_loop: bool
    has_sort: bool
    raw_plan_json: Any
    normalized_tree_json: dict[str, Any]


class RecommendationItemResponse(BaseModel):
    """Single persisted evidence-backed optimization recommendation."""

    id: uuid.UUID
    query_run_id: uuid.UUID
    rule_id: str
    category: str
    severity: str
    title: str
    explanation: str
    evidence: dict[str, Any]
    suggested_action: str
    trade_offs: str
    confidence_score: float
    created_at: datetime


class RuleDiagnosticResponse(BaseModel):
    """Evaluation status of a single rule across a query run."""

    rule_id: str
    status: str
    reason: str | None = None
    findings_count: int = 0


class QueryRecommendationsResponse(BaseModel):
    """Persisted optimization recommendations and rule diagnostics for a query run."""

    query_run_id: uuid.UUID
    workspace_id: uuid.UUID
    status: str
    sql_fingerprint: str | None = None
    recommendations: list[RecommendationItemResponse]
    diagnostics: dict[str, RuleDiagnosticResponse] = Field(default_factory=dict)
    total_count: int


class AutocompleteSuggestionSchema(BaseModel):
    """Single SQL keyword, table, or column autocomplete suggestion."""

    token: str
    kind: str
    detail: str | None = None


class SQLAutocompleteResponse(BaseModel):
    """Prefix autocomplete suggestions isolated to the active workspace."""

    prefix: str
    workspace_id: uuid.UUID
    suggestions: list[AutocompleteSuggestionSchema]


class QueryHistoryItemSchema(BaseModel):
    """Summary metadata row for an analyzed query in workspace history."""

    query_run_id: uuid.UUID
    connection_id: uuid.UUID
    connection_name: str
    sql_preview: str
    normalized_sql: str | None = None
    sql_fingerprint: str | None = None
    status: str
    explain_mode: str
    planning_time_ms: float | None = None
    execution_time_ms: float | None = None
    total_cost: float | None = None
    recommendation_count: int = 0
    has_plan: bool = False
    error_message: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


class TopSlowQueryItemSchema(BaseModel):
    """Top-K slow query fingerprint entry produced by IndexedMinHeap."""

    sql_fingerprint: str
    score: float
    metric_name: str
    execution_time_ms: float | None = None
    total_cost: float | None = None
    occurrence_count: int
    sample_sql_preview: str | None = None
    latest_run_id: str | None = None


class LatencySpikeAlertSchema(BaseModel):
    """Latency spike detected over trailing workspace window via SlidingWindowLatencyDetector."""

    sql_fingerprint: str
    observed_latency_ms: float
    baseline_median_ms: float | None = None
    baseline_mean_ms: float | None = None
    z_score: float | None = None
    relative_ratio: float | None = None
    reason: str


class QueryHistoryResponse(BaseModel):
    """Paginated workspace-isolated query history plus Top-K & sliding-window telemetry."""

    workspace_id: uuid.UUID
    items: list[QueryHistoryItemSchema]
    total_count: int
    page: int
    page_size: int
    total_pages: int
    top_slow_queries: list[TopSlowQueryItemSchema] = Field(default_factory=list)
    latency_spikes: list[LatencySpikeAlertSchema] = Field(default_factory=list)
