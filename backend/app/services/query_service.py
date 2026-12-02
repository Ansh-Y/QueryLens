"""Service layer orchestrating SQL validation, fingerprinting, jobs, plans, and recommendations."""

import asyncio
import hashlib
import inspect
import logging
import math
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any, Literal, cast
from weakref import WeakKeyDictionary

from analyzer.algorithms import SlidingWindowLatencyDetector, TopKSlowQueries
from analyzer.optimizer.scoring import get_severity_rank
from analyzer.parser.fingerprint import FingerprintError, fingerprint_sql
from analyzer.parser.sql_parser import SQLValidationResult, validate_sql
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.security import redact_sql_literals
from app.models.query_run import QueryRun
from app.repositories.query_repo import (
    create_query_run,
    get_query_run_by_idempotency_key,
    get_query_run_with_details,
    get_query_run_with_plan,
    list_query_history_rows,
    list_workspace_completed_runs_for_telemetry,
)
from app.schemas.query import (
    LatencySpikeAlertSchema,
    QueryAnalyzeRequest,
    QueryAnalyzeResponse,
    QueryHistoryItemSchema,
    QueryHistoryResponse,
    QueryJobStatusResponse,
    QueryPlanResponse,
    QueryRecommendationsResponse,
    QueryValidateResponse,
    RecommendationItemResponse,
    RuleDiagnosticResponse,
    SQLMetadataSchema,
    SQLValidationErrorSchema,
    TopSlowQueryItemSchema,
)
from app.services.cache_service import (
    TTL_EXECUTION_PLAN_S,
    TTL_FINGERPRINT_VALIDATE_S,
    TTL_QUERY_HISTORY_S,
    TTL_RECOMMENDATIONS_S,
    get_cache_service,
    hash_cache_params,
)
from app.services.connection_service import ConnectionValidationError, resolve_approved_connection
from app.workers.celery_app import celery_app
from app.workers.tasks import (
    FreeDemoCancellationToken,
    _mark_run_failed,
    execute_query_analysis_sync,
)

logger = logging.getLogger(__name__)


@dataclass
class _FreeDemoRuntime:
    max_concurrent: int
    semaphore: asyncio.Semaphore
    executor: ThreadPoolExecutor


_FREE_DEMO_RUNTIMES: WeakKeyDictionary[asyncio.AbstractEventLoop, _FreeDemoRuntime] = (
    WeakKeyDictionary()
)


def _get_free_demo_runtime(max_concurrent: int) -> _FreeDemoRuntime:
    """Return a loop-scoped Semaphore and bounded ThreadPoolExecutor for free_demo runs."""
    loop = asyncio.get_running_loop()
    limit = max(1, max_concurrent)
    runtime = _FREE_DEMO_RUNTIMES.get(loop)
    if runtime is None or runtime.max_concurrent != limit:
        if runtime is not None:
            runtime.executor.shutdown(wait=False)
        runtime = _FreeDemoRuntime(
            max_concurrent=limit,
            semaphore=asyncio.Semaphore(limit),
            executor=ThreadPoolExecutor(
                max_workers=limit,
                thread_name_prefix="ql-free-demo",
            ),
        )
        _FREE_DEMO_RUNTIMES[loop] = runtime
    return runtime


def shutdown_free_demo_executors() -> None:
    """Shut down all bounded free_demo thread pools during application shutdown."""
    runtimes = list(_FREE_DEMO_RUNTIMES.values())
    _FREE_DEMO_RUNTIMES.clear()
    for runtime in runtimes:
        runtime.executor.shutdown(wait=False, cancel_futures=True)


def _invoke_sync_analysis(
    query_run_id: str,
    workspace_id: str,
    cancel_token: FreeDemoCancellationToken,
) -> dict[str, Any]:
    """Invoke execute_query_analysis_sync while remaining compatible with 2-arg test stubs."""
    target: Any = execute_query_analysis_sync
    side_effect = getattr(target, "side_effect", None)
    check_fn = side_effect if callable(side_effect) else target
    params = inspect.signature(check_fn).parameters
    if "cancel_token" in params or any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
    ):
        return cast(
            dict[str, Any],
            target(
                query_run_id,
                workspace_id,
                cancel_token=cancel_token,
            ),
        )
    return cast(dict[str, Any], target(query_run_id, workspace_id))


def _to_metadata_schema(validation: SQLValidationResult) -> SQLMetadataSchema | None:
    if validation.metadata is None:
        return None
    return SQLMetadataSchema(**asdict(validation.metadata))


def _to_error_schemas(validation: SQLValidationResult) -> list[SQLValidationErrorSchema]:
    return [SQLValidationErrorSchema(**asdict(err)) for err in validation.errors]


def _enforce_workspace_access(query_run: QueryRun, workspace_id: uuid.UUID) -> None:
    """Ensure the requested query run belongs to the caller's authorized workspace."""
    if query_run.workspace_id != workspace_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: query run does not belong to the active workspace.",
        )


def validate_sql_query(sql: str, settings: Settings) -> QueryValidateResponse:
    """Validate SQL syntax and read-only SELECT AST policy using pglast."""
    result = validate_sql(sql, max_length=settings.max_sql_length)
    fp_digest: str | None = None
    fp_template: str | None = None
    if result.is_valid:
        try:
            fp = fingerprint_sql(sql)
            fp_digest = fp.fingerprint
            fp_template = fp.normalized_template
        except FingerprintError:
            fp_digest = None
            fp_template = None

    return QueryValidateResponse(
        is_valid=result.is_valid,
        normalized_sql=result.normalized_sql,
        sql_fingerprint=fp_digest,
        normalized_template=fp_template,
        metadata=_to_metadata_schema(result),
        errors=_to_error_schemas(result),
    )


async def validate_sql_query_cached(
    sql: str,
    settings: Settings,
    *,
    workspace_id: uuid.UUID,
) -> QueryValidateResponse:
    """Validate SQL and cache valid AST/fingerprint metadata in L1 LRU + Redis L2."""
    cache = get_cache_service()
    sql_digest = hashlib.sha256(sql.strip().encode("utf-8")).hexdigest()[:32]
    cached = await cache.get_json(
        settings,
        workspace_id=workspace_id,
        namespace="validate",
        item_key=sql_digest,
    )
    if cached is not None:
        return QueryValidateResponse.model_validate(cached)

    response = validate_sql_query(sql, settings)
    if response.is_valid:
        await cache.set_json(
            settings,
            workspace_id=workspace_id,
            namespace="validate",
            item_key=sql_digest,
            payload=response.model_dump(mode="json"),
            ttl_seconds=TTL_FINGERPRINT_VALIDATE_S,
        )
    return response


def dispatch_analysis_job(
    query_run_id: uuid.UUID,
    workspace_id: uuid.UUID | None = None,
) -> str:
    """Enqueue an asynchronous Celery task to execute PostgreSQL EXPLAIN."""
    args = [str(query_run_id)]
    if workspace_id is not None:
        args.append(str(workspace_id))
    async_result = celery_app.send_task(
        "querylens.queries.analyze",
        args=args,
    )
    return str(async_result.id)


async def submit_query_analysis(
    session: AsyncSession,
    settings: Settings,
    payload: QueryAnalyzeRequest,
    *,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
) -> QueryAnalyzeResponse:
    """Validate SQL, persist a QueryRun row, and enqueue a Celery analysis job."""
    validation = validate_sql(payload.sql, max_length=settings.max_sql_length)
    if not validation.is_valid:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "message": "SQL validation failed.",
                "errors": [err.model_dump() for err in _to_error_schemas(validation)],
            },
        )

    try:
        connection = await resolve_approved_connection(
            session,
            settings,
            payload.connection_id,
            workspace_id=workspace_id,
        )
    except ConnectionValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    fp_digest: str | None = None
    try:
        fp_digest = fingerprint_sql(payload.sql).fingerprint
    except FingerprintError:
        fp_digest = None

    effective_key = idempotency_key or payload.idempotency_key
    if effective_key:
        existing = await get_query_run_by_idempotency_key(
            session,
            workspace_id=connection.workspace_id,
            idempotency_key=effective_key,
        )
        if existing is not None:
            return QueryAnalyzeResponse(
                job_id=existing.id,
                query_run_id=existing.id,
                connection_id=existing.connection_id,
                status=existing.status,
                sql_fingerprint=existing.sql_fingerprint or fp_digest,
                celery_task_id=existing.celery_task_id,
                metadata=_to_metadata_schema(validation),
            )

    query_run = await create_query_run(
        session,
        workspace_id=connection.workspace_id,
        connection_id=connection.id,
        user_id=user_id,
        raw_sql=payload.sql,
        normalized_sql=validation.normalized_sql,
        sql_fingerprint=fp_digest,
        idempotency_key=effective_key,
    )

    if settings.uses_celery:
        try:
            task_id = dispatch_analysis_job(query_run.id, connection.workspace_id)
        except Exception as exc:
            logger.exception(
                "Failed to enqueue query analysis task for run %s (sql=%s)",
                query_run.id,
                redact_sql_literals(payload.sql[:120]),
            )
            query_run.status = "failed"
            query_run.error_message = (
                f"Failed to enqueue background analysis task: {type(exc).__name__}"
            )
            await session.commit()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Analysis worker queue is temporarily unavailable.",
            ) from exc

        query_run.celery_task_id = task_id
        await session.commit()
        await session.refresh(query_run)
    else:
        await session.commit()
        runtime = _get_free_demo_runtime(settings.free_demo_max_concurrent_jobs)
        try:
            await asyncio.wait_for(runtime.semaphore.acquire(), timeout=3.0)
        except TimeoutError as exc:
            await asyncio.to_thread(
                _mark_run_failed,
                query_run.id,
                "failed",
                "Free-demo inline execution queue is busy.",
                workspace_id=connection.workspace_id,
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Demo query analyzer is currently busy; please retry in a moment.",
            ) from exc
        except asyncio.CancelledError:
            await asyncio.to_thread(
                _mark_run_failed,
                query_run.id,
                "failed",
                "Free-demo analysis request cancelled before execution.",
                workspace_id=connection.workspace_id,
            )
            raise

        cancel_token = FreeDemoCancellationToken()
        loop = asyncio.get_running_loop()
        released = False

        def _release_slot() -> None:
            nonlocal released
            if not released:
                released = True
                runtime.semaphore.release()

        try:
            work_future = loop.run_in_executor(
                runtime.executor,
                _invoke_sync_analysis,
                str(query_run.id),
                str(connection.workspace_id),
                cancel_token,
            )
        except Exception:
            _release_slot()
            raise

        work_future.add_done_callback(lambda _fut: _release_slot())

        try:
            await asyncio.wait_for(
                asyncio.shield(work_future),
                timeout=float(settings.free_demo_job_timeout_seconds),
            )
            _release_slot()
        except TimeoutError:
            cancel_token.cancel()
            await asyncio.to_thread(
                _mark_run_failed,
                query_run.id,
                "timed_out",
                "Free-demo analysis exceeded configured time limit.",
                workspace_id=connection.workspace_id,
            )
        except asyncio.CancelledError:
            cancel_token.cancel()
            await asyncio.to_thread(
                _mark_run_failed,
                query_run.id,
                "failed",
                "Free-demo analysis client disconnected before completion.",
                workspace_id=connection.workspace_id,
            )
            raise

        await session.refresh(query_run)

    await get_cache_service().invalidate_keys(
        settings,
        workspace_id=connection.workspace_id,
        targets=[],
        bump_namespaces=["history"],
    )

    return QueryAnalyzeResponse(
        job_id=query_run.id,
        query_run_id=query_run.id,
        connection_id=query_run.connection_id,
        status=query_run.status,
        sql_fingerprint=query_run.sql_fingerprint,
        celery_task_id=query_run.celery_task_id,
        metadata=_to_metadata_schema(validation),
    )


async def get_query_job_status(
    session: AsyncSession,
    job_id: uuid.UUID,
    *,
    workspace_id: uuid.UUID,
) -> QueryJobStatusResponse:
    """Retrieve lifecycle status and summary metrics for a submitted query analysis job."""
    query_run = await get_query_run_with_plan(session, job_id)
    if query_run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Query analysis job not found.",
        )
    _enforce_workspace_access(query_run, workspace_id)
    return QueryJobStatusResponse(
        job_id=query_run.id,
        query_run_id=query_run.id,
        connection_id=query_run.connection_id,
        status=query_run.status,
        sql_fingerprint=query_run.sql_fingerprint,
        celery_task_id=query_run.celery_task_id,
        explain_mode=query_run.explain_mode,
        planning_time_ms=query_run.planning_time_ms,
        total_cost=query_run.total_cost,
        error_message=query_run.error_message,
        started_at=query_run.started_at,
        completed_at=query_run.completed_at,
        created_at=query_run.created_at,
        has_plan=query_run.plan is not None,
    )


async def get_query_execution_plan(
    session: AsyncSession,
    query_run_id: uuid.UUID,
    *,
    workspace_id: uuid.UUID,
    settings: Settings | None = None,
) -> QueryPlanResponse:
    """Retrieve the persisted PostgreSQL JSON plan and normalized tree for a QueryRun."""
    effective_settings = settings or get_settings()
    cache = get_cache_service()
    cached = await cache.get_json(
        effective_settings,
        workspace_id=workspace_id,
        namespace="plan",
        item_key=str(query_run_id),
    )
    if cached is not None:
        return QueryPlanResponse.model_validate(cached)

    query_run = await get_query_run_with_plan(session, query_run_id)
    if query_run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Query run not found.",
        )
    _enforce_workspace_access(query_run, workspace_id)

    if query_run.plan is None:
        if query_run.status in {"pending", "queued", "running"}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Execution plan is not ready yet (current status: {query_run.status}).",
            )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=query_run.error_message or "Query analysis failed before generating a plan.",
        )

    plan = query_run.plan
    response = QueryPlanResponse(
        query_run_id=query_run.id,
        connection_id=query_run.connection_id,
        status=query_run.status,
        raw_sql=query_run.raw_sql,
        normalized_sql=query_run.normalized_sql,
        sql_fingerprint=query_run.sql_fingerprint,
        planning_time_ms=query_run.planning_time_ms,
        total_cost=query_run.total_cost,
        node_count=plan.node_count,
        max_depth=plan.max_depth,
        has_seq_scan=plan.has_seq_scan,
        has_index_scan=plan.has_index_scan,
        has_nested_loop=plan.has_nested_loop,
        has_sort=plan.has_sort,
        raw_plan_json=plan.raw_plan_json,
        normalized_tree_json=plan.normalized_tree_json,
    )
    await cache.set_json(
        effective_settings,
        workspace_id=query_run.workspace_id,
        namespace="plan",
        item_key=str(query_run.id),
        payload=response.model_dump(mode="json"),
        ttl_seconds=TTL_EXECUTION_PLAN_S,
    )
    return response


async def get_query_recommendations(
    session: AsyncSession,
    query_run_id: uuid.UUID,
    *,
    workspace_id: uuid.UUID,
    settings: Settings | None = None,
) -> QueryRecommendationsResponse:
    """Retrieve persisted optimization recommendations for a completed QueryRun."""
    effective_settings = settings or get_settings()
    cache = get_cache_service()
    cached = await cache.get_json(
        effective_settings,
        workspace_id=workspace_id,
        namespace="recs",
        item_key=str(query_run_id),
    )
    if cached is not None:
        return QueryRecommendationsResponse.model_validate(cached)

    query_run = await get_query_run_with_details(session, query_run_id)
    if query_run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Query run not found.",
        )
    _enforce_workspace_access(query_run, workspace_id)

    if query_run.status in {"pending", "queued", "running"} and query_run.plan is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Recommendations are not ready yet (current status: {query_run.status}).",
        )

    sorted_recs = sorted(
        query_run.recommendations,
        key=lambda rec: (
            get_severity_rank(rec.severity),
            rec.confidence,
            rec.rule_id,
        ),
        reverse=True,
    )

    items = [
        RecommendationItemResponse(
            id=rec.id,
            query_run_id=rec.query_run_id,
            rule_id=rec.rule_id,
            category=rec.category,
            severity=rec.severity,
            title=rec.title,
            explanation=rec.explanation,
            evidence=rec.evidence_json,
            suggested_action=rec.suggested_optimization,
            trade_offs=rec.trade_offs,
            confidence_score=rec.confidence,
            created_at=rec.created_at,
        )
        for rec in sorted_recs
    ]

    diagnostics: dict[str, RuleDiagnosticResponse] = {}
    if query_run.plan is not None:
        raw_diag = query_run.plan.normalized_tree_json.get("rule_diagnostics", {})
        if isinstance(raw_diag, dict):
            for rule_id, diag_payload in raw_diag.items():
                if isinstance(diag_payload, dict):
                    diagnostics[str(rule_id)] = RuleDiagnosticResponse(
                        rule_id=str(diag_payload.get("rule_id", rule_id)),
                        status=str(diag_payload.get("status", "unknown")),
                        reason=diag_payload.get("reason"),
                        findings_count=int(diag_payload.get("findings_count", 0)),
                    )

    response = QueryRecommendationsResponse(
        query_run_id=query_run.id,
        workspace_id=query_run.workspace_id,
        status=query_run.status,
        sql_fingerprint=query_run.sql_fingerprint,
        recommendations=items,
        diagnostics=diagnostics,
        total_count=len(items),
    )
    if query_run.status == "completed":
        await cache.set_json(
            effective_settings,
            workspace_id=query_run.workspace_id,
            namespace="recs",
            item_key=str(query_run.id),
            payload=response.model_dump(mode="json"),
            ttl_seconds=TTL_RECOMMENDATIONS_S,
        )
    return response


async def get_query_history(
    session: AsyncSession,
    *,
    settings: Settings,
    workspace_id: uuid.UUID,
    status_filter: str | None = None,
    fingerprint: str | None = None,
    search: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    sort_by: Literal[
        "created_at", "execution_time_ms", "total_cost", "planning_time_ms"
    ] = "created_at",
    sort_order: Literal["asc", "desc"] = "desc",
    page: int = 1,
    page_size: int = 20,
) -> QueryHistoryResponse:
    """List paginated workspace query history with Top-K slow query & latency spike analytics."""
    authorized = workspace_id
    cache = get_cache_service()
    gen = await cache.get_namespace_generation(settings, authorized, "history")
    filter_hash = hash_cache_params(
        {
            "gen": gen,
            "status": status_filter,
            "fingerprint": fingerprint,
            "search": search,
            "date_from": date_from.isoformat() if date_from else None,
            "date_to": date_to.isoformat() if date_to else None,
            "sort_by": sort_by,
            "sort_order": sort_order,
            "page": page,
            "page_size": page_size,
        }
    )
    cached = await cache.get_json(
        settings,
        workspace_id=authorized,
        namespace="history",
        item_key=filter_hash,
    )
    if cached is not None:
        return QueryHistoryResponse.model_validate(cached)

    rows, total_count = await list_query_history_rows(
        session,
        workspace_id=authorized,
        status_filter=status_filter,
        fingerprint=fingerprint,
        search=search,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )

    history_items: list[QueryHistoryItemSchema] = []
    for run, connection_name, rec_count, has_plan in rows:
        sql_source = run.normalized_sql or run.raw_sql
        preview = " ".join(sql_source.split())[:220]
        history_items.append(
            QueryHistoryItemSchema(
                query_run_id=run.id,
                connection_id=run.connection_id,
                connection_name=connection_name,
                sql_preview=preview,
                normalized_sql=run.normalized_sql,
                sql_fingerprint=run.sql_fingerprint,
                status=run.status,
                explain_mode=run.explain_mode,
                planning_time_ms=run.planning_time_ms,
                execution_time_ms=run.execution_time_ms,
                total_cost=run.total_cost,
                recommendation_count=rec_count,
                has_plan=has_plan,
                error_message=run.error_message,
                created_at=run.created_at,
                completed_at=run.completed_at,
            )
        )

    # Integrate TopKSlowQueries + SlidingWindowLatencyDetector cleanly over workspace runs.
    completed_runs = await list_workspace_completed_runs_for_telemetry(
        session,
        workspace_id=authorized,
        limit=500,
    )
    topk = TopKSlowQueries(k=5, duplicate_policy="max")
    detector = SlidingWindowLatencyDetector(window_seconds=86400.0, min_samples=5)
    latest_spikes: dict[str, LatencySpikeAlertSchema] = {}

    for run in completed_runs:
        fp = run.sql_fingerprint
        if not fp:
            continue
        sql_text = run.normalized_sql or run.raw_sql
        topk.add_observation(
            fp,
            execution_time_ms=run.execution_time_ms,
            total_cost=run.total_cost,
            shared_read_blocks=run.shared_read_blocks,
            sample_sql_preview=" ".join(sql_text.split())[:140],
            latest_run_id=str(run.id),
        )
        observed_ms = (
            run.execution_time_ms if run.execution_time_ms is not None else run.planning_time_ms
        )
        if observed_ms is not None:
            anomaly = detector.observe(
                str(authorized),
                fp,
                observed_ms,
                timestamp_epoch_s=run.created_at.timestamp(),
                run_id=str(run.id),
            )
            if anomaly.is_spike:
                latest_spikes[fp] = LatencySpikeAlertSchema(
                    sql_fingerprint=fp,
                    observed_latency_ms=anomaly.observed_latency_ms,
                    baseline_median_ms=anomaly.baseline_median_ms,
                    baseline_mean_ms=anomaly.baseline_mean_ms,
                    z_score=anomaly.z_score,
                    relative_ratio=anomaly.relative_ratio,
                    reason=anomaly.reason,
                )

    total_pages = max(1, math.ceil(total_count / page_size)) if total_count > 0 else 1
    response = QueryHistoryResponse(
        workspace_id=authorized,
        items=history_items,
        total_count=total_count,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        top_slow_queries=[
            TopSlowQueryItemSchema(
                sql_fingerprint=e.sql_fingerprint,
                score=e.score,
                metric_name=e.metric_name,
                execution_time_ms=e.execution_time_ms,
                total_cost=e.total_cost,
                occurrence_count=e.occurrence_count,
                sample_sql_preview=e.sample_sql_preview,
                latest_run_id=e.latest_run_id,
            )
            for e in topk.top_k()
        ],
        latency_spikes=list(latest_spikes.values())[:5],
    )

    if gen != "offline":
        await cache.set_json(
            settings,
            workspace_id=authorized,
            namespace="history",
            item_key=filter_hash,
            payload=response.model_dump(mode="json"),
            ttl_seconds=TTL_QUERY_HISTORY_S,
        )
    return response
