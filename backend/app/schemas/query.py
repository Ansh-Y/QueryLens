"""Pydantic v2 schemas for SQL validation, query analysis jobs, and execution plans."""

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


class QueryValidateRequest(BaseModel):
    """Request body for synchronous PostgreSQL AST SQL validation."""

    sql: str = Field(min_length=1, max_length=50000)


class QueryValidateResponse(BaseModel):
    """Response payload for POST /api/v1/queries/validate."""

    is_valid: bool
    normalized_sql: str | None = None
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
    celery_task_id: str | None = None
    metadata: SQLMetadataSchema | None = None


class QueryJobStatusResponse(BaseModel):
    """Lifecycle status and summary metrics for an asynchronous query analysis job."""

    job_id: uuid.UUID
    query_run_id: uuid.UUID
    connection_id: uuid.UUID
    status: str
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
