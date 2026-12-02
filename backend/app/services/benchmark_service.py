"""Benchmark comparison service enforcing EXPLAIN defaults and safe demo execution."""

import math
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any, Literal

import psycopg
from analyzer.execution_plan.plan_parser import PlanParseError, parse_explain_json
from analyzer.optimizer.models import IndexDefinition, TableStatistics
from analyzer.optimizer.recommendation_engine import RecommendationEngine
from analyzer.optimizer.rules.base import parse_index_columns_from_def
from analyzer.parser.fingerprint import FingerprintError, fingerprint_sql
from analyzer.parser.sql_parser import ParsedSQLMetadata, validate_sql
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import CredentialCipher, CredentialEncryptionError
from app.models.benchmark import BenchmarkRun
from app.models.connection import DBConnection
from app.models.query_plan import QueryPlan
from app.models.query_run import QueryRun
from app.models.recommendation import Recommendation
from app.repositories.benchmark_repo import (
    create_benchmark_run,
    get_benchmark_run_by_id,
    list_benchmark_runs,
)
from app.repositories.connection_repo import DEFAULT_DEMO_USER_ID, DEFAULT_DEMO_WORKSPACE_ID
from app.repositories.query_repo import get_query_run_with_plan
from app.schemas.benchmark import (
    BenchmarkCreateRequest,
    BenchmarkDeltaSummarySchema,
    BenchmarkListResponse,
    BenchmarkRunResponse,
    BenchmarkSideMetricsSchema,
    ExplainExecutionMode,
)
from app.services.cache_service import (
    TTL_BENCHMARK_LIST_S,
    get_cache_service,
    hash_cache_params,
)
from app.services.connection_service import ConnectionValidationError, resolve_approved_connection


def _enforce_benchmark_workspace(item: BenchmarkRun, workspace_id: uuid.UUID | None) -> None:
    authorized = workspace_id or DEFAULT_DEMO_WORKSPACE_ID
    if item.workspace_id != authorized:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: benchmark run does not belong to the active workspace.",
        )


def _to_side_metrics(query_run: QueryRun) -> BenchmarkSideMetricsSchema:
    plan = query_run.plan
    metric_basis: Literal["planner_estimate", "measured_runtime"] = (
        "measured_runtime" if query_run.execution_time_ms is not None else "planner_estimate"
    )
    return BenchmarkSideMetricsSchema(
        query_run_id=query_run.id,
        sql_fingerprint=query_run.sql_fingerprint,
        normalized_sql=query_run.normalized_sql or query_run.raw_sql,
        explain_mode=query_run.explain_mode,
        metric_basis=metric_basis,
        total_cost=query_run.total_cost,
        planning_time_ms=query_run.planning_time_ms,
        execution_time_ms=query_run.execution_time_ms,
        node_count=plan.node_count if plan else None,
        max_depth=plan.max_depth if plan else None,
        shared_hit_blocks=query_run.shared_hit_blocks,
        shared_read_blocks=query_run.shared_read_blocks,
        has_seq_scan=plan.has_seq_scan if plan else None,
        has_index_scan=plan.has_index_scan if plan else None,
        has_sort=plan.has_sort if plan else None,
    )


def _pct_change(before: float | None, after: float | None) -> tuple[float | None, float | None]:
    if before is None or after is None:
        return None, None
    delta = round(after - before, 4)
    pct = round((delta / before) * 100.0, 2) if abs(before) > 1e-9 else None
    return delta, pct


def compute_benchmark_deltas(
    baseline: BenchmarkSideMetricsSchema,
    optimized: BenchmarkSideMetricsSchema,
    *,
    optimization_label: str,
) -> BenchmarkDeltaSummarySchema:
    """Compute honest before/after comparison without conflating planner cost with latency."""
    cost_delta, cost_pct = _pct_change(baseline.total_cost, optimized.total_cost)
    plan_delta, plan_pct = _pct_change(baseline.planning_time_ms, optimized.planning_time_ms)
    exec_delta, exec_pct = _pct_change(baseline.execution_time_ms, optimized.execution_time_ms)

    both_measured = (
        baseline.execution_time_ms is not None and optimized.execution_time_ms is not None
    )
    metric_basis: Literal["planner_estimate", "measured_runtime"] = (
        "measured_runtime" if both_measured else "planner_estimate"
    )

    read_delta: int | None = None
    if baseline.shared_read_blocks is not None and optimized.shared_read_blocks is not None:
        read_delta = optimized.shared_read_blocks - baseline.shared_read_blocks

    same_fp = bool(
        baseline.sql_fingerprint
        and optimized.sql_fingerprint
        and baseline.sql_fingerprint == optimized.sql_fingerprint
    )

    if both_measured and exec_delta is not None:
        direction = (
            "improved (lower runtime)"
            if exec_delta < 0
            else "regressed (higher runtime)"
            if exec_delta > 0
            else "unchanged runtime"
        )
        pct_note = f" ({exec_pct:+.2f}%)" if exec_pct is not None else ""
        cost_note = (
            f" Planner estimated cost delta: {cost_delta:+.2f}." if cost_delta is not None else ""
        )
        summary = (
            f"Measured execution time {direction}: {exec_delta:+.3f} ms{pct_note} "
            f"under '{optimization_label}'.{cost_note}"
        )
    elif cost_delta is not None:
        direction = (
            "lower planner cost"
            if cost_delta < 0
            else "higher planner cost"
            if cost_delta > 0
            else "identical planner cost"
        )
        pct_note = f" ({cost_pct:+.2f}%)" if cost_pct is not None else ""
        summary = (
            f"Planner-only EXPLAIN comparison shows {direction}: {cost_delta:+.2f}{pct_note} "
            f"under '{optimization_label}'. Actual runtime was not measured in planner-only mode."
        )
    else:
        summary = f"Recorded comparison under '{optimization_label}' with partial plan metrics."

    return BenchmarkDeltaSummarySchema(
        optimization_label=optimization_label,
        metric_basis=metric_basis,
        same_fingerprint=same_fp,
        estimated_cost_delta=cost_delta,
        estimated_cost_change_pct=cost_pct,
        planning_time_delta_ms=plan_delta,
        planning_time_change_pct=plan_pct,
        execution_time_delta_ms=exec_delta if both_measured else None,
        execution_time_change_pct=exec_pct if both_measured else None,
        shared_read_blocks_delta=read_delta,
        comparison_summary=summary,
    )


def _to_response(item: BenchmarkRun) -> BenchmarkRunResponse:
    return BenchmarkRunResponse(
        id=item.id,
        workspace_id=item.workspace_id,
        connection_id=item.connection_id,
        baseline_query_run_id=item.baseline_query_run_id,
        optimized_query_run_id=item.optimized_query_run_id,
        name=item.name,
        notes=item.notes,
        status=item.status,
        baseline_metrics=(
            BenchmarkSideMetricsSchema.model_validate(item.baseline_metrics_json)
            if item.baseline_metrics_json
            else None
        ),
        optimized_metrics=(
            BenchmarkSideMetricsSchema.model_validate(item.optimized_metrics_json)
            if item.optimized_metrics_json
            else None
        ),
        delta_summary=(
            BenchmarkDeltaSummarySchema.model_validate(item.delta_summary_json)
            if item.delta_summary_json
            else None
        ),
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _assert_safe_benchmark_target(
    connection: DBConnection,
    settings: Settings,
    execution_mode: ExplainExecutionMode,
) -> None:
    if not connection.is_active or not connection.is_demo:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Benchmarking is restricted to active approved demo databases.",
        )
    if connection.host.lower() not in settings.allowed_target_hosts_set:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Target host '{connection.host}' is not in ALLOWED_TARGET_HOSTS.",
        )
    if connection.username != settings.demo_db_readonly_user:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Benchmarking requires configured read-only database credentials.",
        )
    if execution_mode == "explain_analyze" and not connection.allow_explain_analyze:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Runtime EXPLAIN ANALYZE benchmarking is disabled on this connection. "
                "Use planner-only 'explain' mode or explicitly enable allow_explain_analyze on a "
                "controlled demo target."
            ),
        )


async def _execute_controlled_explain(
    connection: DBConnection,
    settings: Settings,
    normalized_sql: str,
    *,
    tables: list[str],
    execution_mode: ExplainExecutionMode,
) -> tuple[Any, dict[str, TableStatistics], dict[str, list[IndexDefinition]]]:
    """Run read-only EXPLAIN (or controlled EXPLAIN ANALYZE when permitted) against demo DB."""
    _assert_safe_benchmark_target(connection, settings, execution_mode)

    try:
        cipher = CredentialCipher(settings.credential_encryption_key)
        password = cipher.decrypt(connection.encrypted_password)
    except CredentialEncryptionError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to decrypt target connection credentials cleanly.",
        ) from exc

    explain_clause = (
        "EXPLAIN (ANALYZE, BUFFERS, SUMMARY, FORMAT JSON)"
        if execution_mode == "explain_analyze"
        else "EXPLAIN (SUMMARY, FORMAT JSON)"
    )

    try:
        async with (
            await psycopg.AsyncConnection.connect(
                host=connection.host,
                port=connection.port,
                dbname=connection.database_name,
                user=connection.username,
                password=password,
                sslmode=connection.ssl_mode,
                connect_timeout=5,
                autocommit=False,
            ) as target_conn,
            target_conn.transaction(),
            target_conn.cursor() as cursor,
        ):
            await cursor.execute("SET LOCAL TRANSACTION READ ONLY")
            await cursor.execute(
                "SELECT set_config('statement_timeout', %s, true)",
                (f"{settings.query_statement_timeout_ms}ms",),
            )
            await cursor.execute(
                "SELECT set_config('lock_timeout', %s, true)",
                (f"{settings.query_lock_timeout_ms}ms",),
            )
            await cursor.execute(f"{explain_clause} {normalized_sql}")
            row = await cursor.fetchone()
            if row is None or not row[0]:
                raise PlanParseError("PostgreSQL EXPLAIN returned no payload.")
            raw_plan = row[0]

            clean_names = [t.split(".")[-1] for t in tables if t]
            table_stats: dict[str, TableStatistics] = {}
            index_metadata: dict[str, list[IndexDefinition]] = {}
            if clean_names:
                await cursor.execute(
                    """
                    SELECT relname, GREATEST(reltuples, 0)::bigint
                    FROM pg_class
                    WHERE relkind = 'r' AND relname = ANY(%s)
                    """,
                    (clean_names,),
                )
                for relname, est_rows in await cursor.fetchall():
                    table_stats[str(relname)] = TableStatistics(
                        table_name=str(relname),
                        estimated_rows=int(est_rows),
                    )
                await cursor.execute(
                    """
                    SELECT tablename, indexname, indexdef
                    FROM pg_indexes
                    WHERE schemaname = 'public' AND tablename = ANY(%s)
                    """,
                    (clean_names,),
                )
                for tablename, indexname, indexdef in await cursor.fetchall():
                    tbl = str(tablename)
                    idx_def = str(indexdef)
                    index_metadata.setdefault(tbl, []).append(
                        IndexDefinition(
                            table_name=tbl,
                            index_name=str(indexname),
                            columns=parse_index_columns_from_def(idx_def),
                            is_unique="UNIQUE INDEX" in idx_def.upper(),
                            index_def=idx_def,
                        )
                    )
            return raw_plan, table_stats, index_metadata
    except psycopg.errors.QueryCanceled as exc:
        raise HTTPException(
            status_code=status.HTTP_408_REQUEST_TIMEOUT,
            detail="Benchmark query exceeded configured statement timeout.",
        ) from exc
    except (psycopg.Error, PlanParseError, OSError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Benchmark EXPLAIN execution failed: {exc}",
        ) from exc


async def _run_and_persist_sql_side(
    session: AsyncSession,
    *,
    connection: DBConnection,
    settings: Settings,
    raw_sql: str,
    normalized_sql: str,
    sql_fingerprint: str | None,
    sql_metadata: ParsedSQLMetadata | None,
    execution_mode: ExplainExecutionMode,
) -> QueryRun:
    raw_plan, table_stats, index_metadata = await _execute_controlled_explain(
        connection,
        settings,
        normalized_sql,
        tables=sql_metadata.tables if sql_metadata else [],
        execution_mode=execution_mode,
    )
    parsed = parse_explain_json(raw_plan)
    rec_batch = RecommendationEngine().analyze(
        parsed,
        sql_metadata,
        table_stats=table_stats,
        index_metadata=index_metadata,
    )
    now = datetime.now(UTC)
    run = QueryRun(
        id=uuid.uuid4(),
        workspace_id=connection.workspace_id,
        connection_id=connection.id,
        raw_sql=raw_sql,
        normalized_sql=normalized_sql,
        sql_fingerprint=sql_fingerprint,
        statement_type="SELECT",
        explain_mode=execution_mode,
        status="completed",
        planning_time_ms=parsed.metrics.planning_time_ms,
        execution_time_ms=(
            parsed.metrics.execution_time_ms if execution_mode == "explain_analyze" else None
        ),
        total_cost=parsed.metrics.total_cost,
        actual_rows=parsed.metrics.actual_rows if execution_mode == "explain_analyze" else None,
        shared_hit_blocks=(
            parsed.metrics.shared_hit_blocks if execution_mode == "explain_analyze" else None
        ),
        shared_read_blocks=(
            parsed.metrics.shared_read_blocks if execution_mode == "explain_analyze" else None
        ),
        started_at=now,
        completed_at=now,
    )
    session.add(run)
    await session.flush()

    tree_payload = dict(parsed.normalized_tree_json)
    tree_payload["rule_diagnostics"] = {
        rule_id: asdict(diag) for rule_id, diag in rec_batch.diagnostics.items()
    }
    plan = QueryPlan(
        workspace_id=connection.workspace_id,
        query_run_id=run.id,
        raw_plan_json=raw_plan,
        normalized_tree_json=tree_payload,
        node_count=parsed.metrics.node_count,
        max_depth=parsed.metrics.max_depth,
        has_seq_scan=parsed.metrics.has_seq_scan,
        has_index_scan=parsed.metrics.has_index_scan,
        has_nested_loop=parsed.metrics.has_nested_loop,
        has_sort=parsed.metrics.has_sort,
    )
    session.add(plan)
    for rec in rec_batch.recommendations:
        session.add(
            Recommendation(
                workspace_id=connection.workspace_id,
                query_run_id=run.id,
                rule_id=rec.rule_id,
                category=rec.category,
                severity=rec.severity,
                title=rec.title,
                explanation=rec.explanation,
                evidence_json=rec.evidence,
                suggested_optimization=rec.suggested_action,
                trade_offs=rec.trade_offs,
                confidence=rec.confidence_score,
            )
        )
    run.plan = plan
    return run


async def create_benchmark_comparison(
    session: AsyncSession,
    settings: Settings,
    payload: BenchmarkCreateRequest,
    *,
    workspace_id: uuid.UUID | None = None,
) -> BenchmarkRunResponse:
    """Execute or pair baseline and optimized queries and persist comparative benchmark results."""
    authorized = workspace_id or DEFAULT_DEMO_WORKSPACE_ID

    if payload.baseline_query_run_id and payload.optimized_query_run_id:
        baseline_run = await get_query_run_with_plan(session, payload.baseline_query_run_id)
        optimized_run = await get_query_run_with_plan(session, payload.optimized_query_run_id)
        if baseline_run is None or optimized_run is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Baseline or optimized query run not found.",
            )
        if baseline_run.workspace_id != authorized or optimized_run.workspace_id != authorized:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: benchmark runs must belong to the active workspace.",
            )
        if baseline_run.status != "completed" or optimized_run.status != "completed":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Both baseline and optimized query runs must be completed before benchmarking."
                ),
            )
        connection_id = baseline_run.connection_id
        target_workspace_id = baseline_run.workspace_id
    else:
        assert payload.baseline_sql is not None and payload.optimized_sql is not None
        base_val = validate_sql(payload.baseline_sql, max_length=settings.max_sql_length)
        opt_val = validate_sql(payload.optimized_sql, max_length=settings.max_sql_length)
        if not base_val.is_valid or not base_val.normalized_sql:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "message": "Baseline SQL validation failed.",
                    "errors": [asdict(err) for err in base_val.errors],
                },
            )
        if not opt_val.is_valid or not opt_val.normalized_sql:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={
                    "message": "Optimized SQL validation failed.",
                    "errors": [asdict(err) for err in opt_val.errors],
                },
            )

        try:
            connection = await resolve_approved_connection(session, settings, payload.connection_id)
        except ConnectionValidationError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        if connection.workspace_id != authorized:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: connection belongs to another workspace.",
            )

        try:
            base_fp: str | None = fingerprint_sql(payload.baseline_sql).fingerprint
        except FingerprintError:
            base_fp = None
        try:
            opt_fp: str | None = fingerprint_sql(payload.optimized_sql).fingerprint
        except FingerprintError:
            opt_fp = None

        baseline_run = await _run_and_persist_sql_side(
            session,
            connection=connection,
            settings=settings,
            raw_sql=payload.baseline_sql,
            normalized_sql=base_val.normalized_sql,
            sql_fingerprint=base_fp,
            sql_metadata=base_val.metadata,
            execution_mode=payload.execution_mode,
        )
        optimized_run = await _run_and_persist_sql_side(
            session,
            connection=connection,
            settings=settings,
            raw_sql=payload.optimized_sql,
            normalized_sql=opt_val.normalized_sql,
            sql_fingerprint=opt_fp,
            sql_metadata=opt_val.metadata,
            execution_mode=payload.execution_mode,
        )
        connection_id = connection.id
        target_workspace_id = connection.workspace_id

    baseline_metrics = _to_side_metrics(baseline_run)
    optimized_metrics = _to_side_metrics(optimized_run)
    delta_summary = compute_benchmark_deltas(
        baseline_metrics,
        optimized_metrics,
        optimization_label=payload.optimization_label,
    )

    record = await create_benchmark_run(
        session,
        workspace_id=target_workspace_id,
        connection_id=connection_id,
        baseline_query_run_id=baseline_run.id,
        optimized_query_run_id=optimized_run.id,
        created_by=DEFAULT_DEMO_USER_ID
        if target_workspace_id == DEFAULT_DEMO_WORKSPACE_ID
        else None,
        name=payload.name,
        notes=payload.notes,
        status_value="completed",
        baseline_metrics_json=baseline_metrics.model_dump(mode="json"),
        optimized_metrics_json=optimized_metrics.model_dump(mode="json"),
        delta_summary_json=delta_summary.model_dump(mode="json"),
    )

    await get_cache_service().invalidate_keys(
        settings,
        workspace_id=target_workspace_id,
        targets=[],
        bump_namespaces=["benchmarks", "history"],
    )
    return _to_response(record)


async def list_workspace_benchmarks(
    session: AsyncSession,
    *,
    settings: Settings,
    workspace_id: uuid.UUID | None = None,
    page: int = 1,
    page_size: int = 20,
) -> BenchmarkListResponse:
    """List paginated benchmark runs scoped strictly to `workspace_id`."""
    authorized = workspace_id or DEFAULT_DEMO_WORKSPACE_ID
    cache = get_cache_service()
    gen = await cache.get_namespace_generation(settings, authorized, "benchmarks")
    params_key = hash_cache_params({"gen": gen, "page": page, "page_size": page_size})
    cached = await cache.get_json(
        settings,
        workspace_id=authorized,
        namespace="benchmarks",
        item_key=params_key,
    )
    if cached is not None:
        return BenchmarkListResponse.model_validate(cached)

    rows, total_count = await list_benchmark_runs(
        session,
        workspace_id=authorized,
        page=page,
        page_size=page_size,
    )
    total_pages = max(1, math.ceil(total_count / page_size)) if total_count > 0 else 1
    response = BenchmarkListResponse(
        workspace_id=authorized,
        items=[_to_response(item) for item in rows],
        total_count=total_count,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )
    if gen != "offline":
        await cache.set_json(
            settings,
            workspace_id=authorized,
            namespace="benchmarks",
            item_key=params_key,
            payload=response.model_dump(mode="json"),
            ttl_seconds=TTL_BENCHMARK_LIST_S,
        )
    return response


async def get_workspace_benchmark(
    session: AsyncSession,
    benchmark_id: uuid.UUID,
    *,
    settings: Settings,
    workspace_id: uuid.UUID | None = None,
) -> BenchmarkRunResponse:
    """Retrieve one benchmark comparison enforcing workspace ownership."""
    authorized = workspace_id or DEFAULT_DEMO_WORKSPACE_ID
    cache = get_cache_service()
    cached = await cache.get_json(
        settings,
        workspace_id=authorized,
        namespace="benchmark",
        item_key=str(benchmark_id),
    )
    if cached is not None:
        return BenchmarkRunResponse.model_validate(cached)

    record = await get_benchmark_run_by_id(session, benchmark_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Benchmark run not found.",
        )
    _enforce_benchmark_workspace(record, workspace_id)
    response = _to_response(record)
    await cache.set_json(
        settings,
        workspace_id=record.workspace_id,
        namespace="benchmark",
        item_key=str(record.id),
        payload=response.model_dump(mode="json"),
        ttl_seconds=TTL_BENCHMARK_LIST_S,
    )
    return response
