"""Pydantic v2 schemas for before/after SQL benchmark comparisons."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

ExplainExecutionMode = Literal["explain", "explain_analyze"]


class BenchmarkCreateRequest(BaseModel):
    """Create a before/after benchmark from existing QueryRuns or raw SELECT SQL pairs."""

    name: str = Field(min_length=1, max_length=200)
    optimization_label: str = Field(
        default="Query rewrite / index evaluation",
        min_length=1,
        max_length=200,
    )
    notes: str | None = Field(default=None, max_length=2000)
    connection_id: uuid.UUID | None = None
    execution_mode: ExplainExecutionMode = "explain"

    # Option A: Compare already-completed workspace QueryRuns
    baseline_query_run_id: uuid.UUID | None = None
    optimized_query_run_id: uuid.UUID | None = None

    # Option B: Analyze & compare a baseline/optimized SELECT pair cleanly via EXPLAIN
    baseline_sql: str | None = Field(default=None, min_length=1, max_length=50000)
    optimized_sql: str | None = Field(default=None, min_length=1, max_length=50000)

    @model_validator(mode="after")
    def validate_pair_inputs(self) -> "BenchmarkCreateRequest":
        has_run_pair = (
            self.baseline_query_run_id is not None and self.optimized_query_run_id is not None
        )
        has_sql_pair = bool(self.baseline_sql and self.optimized_sql)
        if not has_run_pair and not has_sql_pair:
            raise ValueError(
                "Provide either (baseline_query_run_id and optimized_query_run_id) "
                "or (baseline_sql and optimized_sql)."
            )
        if has_run_pair and has_sql_pair:
            raise ValueError("Provide either existing query run IDs OR raw SQL strings, not both.")
        return self


class BenchmarkSideMetricsSchema(BaseModel):
    """Structured planner or measured runtime telemetry captured for one benchmark side."""

    query_run_id: uuid.UUID
    sql_fingerprint: str | None = None
    normalized_sql: str | None = None
    explain_mode: str = "explain"
    metric_basis: Literal["planner_estimate", "measured_runtime"] = "planner_estimate"
    total_cost: float | None = None
    planning_time_ms: float | None = None
    execution_time_ms: float | None = None
    node_count: int | None = None
    max_depth: int | None = None
    shared_hit_blocks: int | None = None
    shared_read_blocks: int | None = None
    has_seq_scan: bool | None = None
    has_index_scan: bool | None = None
    has_sort: bool | None = None


class BenchmarkDeltaSummarySchema(BaseModel):
    """Before/after deltas keeping estimated planner costs distinct from actual execution time."""

    optimization_label: str
    metric_basis: Literal["planner_estimate", "measured_runtime"]
    same_fingerprint: bool
    estimated_cost_delta: float | None = None
    estimated_cost_change_pct: float | None = None
    planning_time_delta_ms: float | None = None
    planning_time_change_pct: float | None = None
    execution_time_delta_ms: float | None = None
    execution_time_change_pct: float | None = None
    shared_read_blocks_delta: int | None = None
    comparison_summary: str


class BenchmarkRunResponse(BaseModel):
    """Serialized benchmark comparison entry."""

    id: uuid.UUID
    workspace_id: uuid.UUID
    connection_id: uuid.UUID
    baseline_query_run_id: uuid.UUID
    optimized_query_run_id: uuid.UUID | None = None
    name: str
    notes: str | None = None
    status: str
    baseline_metrics: BenchmarkSideMetricsSchema | None = None
    optimized_metrics: BenchmarkSideMetricsSchema | None = None
    delta_summary: BenchmarkDeltaSummarySchema | None = None
    created_at: datetime
    updated_at: datetime


class BenchmarkListResponse(BaseModel):
    """Paginated workspace-isolated list of benchmark comparisons."""

    workspace_id: uuid.UUID
    items: list[BenchmarkRunResponse]
    total_count: int
    page: int
    page_size: int
    total_pages: int
