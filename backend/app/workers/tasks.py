"""Celery worker background tasks for QueryLens health, EXPLAIN, and recommendation generation."""

import logging
import threading
import uuid
from collections.abc import Callable
from contextlib import suppress
from dataclasses import asdict
from datetime import UTC, datetime
from time import perf_counter
from typing import Any, NoReturn

import psycopg
from analyzer.execution_plan.plan_parser import PlanParseError, parse_explain_json
from analyzer.optimizer.models import FingerprintStatistics, IndexDefinition, TableStatistics
from analyzer.optimizer.recommendation_engine import RecommendationEngine
from analyzer.optimizer.rules.base import parse_index_columns_from_def
from analyzer.parser.fingerprint import FingerprintError, fingerprint_sql
from analyzer.parser.sql_parser import validate_sql
from celery import Task
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import delete, func, select

from app.core.config import Settings, get_settings
from app.core.database import get_sync_app_session, set_sync_workspace_context
from app.core.security import CredentialCipher, CredentialEncryptionError, redact_sql_literals
from app.models.connection import DBConnection
from app.models.query_plan import QueryPlan
from app.models.query_run import QueryRun
from app.models.recommendation import Recommendation
from app.services.cache_service import get_cache_service
from app.services.metrics_service import get_metrics_registry
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


class QueryAnalysisCancelledError(Exception):
    """Raised when inline free-demo analysis is cancelled before or during execution."""


class FreeDemoCancellationToken:
    """Thread-safe cancellation signal + active psycopg handle for inline free_demo runs."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._active_conn: psycopg.Connection[Any] | None = None

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def set_active_connection(self, conn: psycopg.Connection[Any] | None) -> None:
        should_cancel = False
        with self._lock:
            self._active_conn = conn
            should_cancel = conn is not None and self._event.is_set()
        if should_cancel and conn is not None:
            with suppress(Exception):
                conn.cancel()

    def cancel(self) -> None:
        self._event.set()
        with self._lock:
            conn = self._active_conn
        if conn is not None:
            with suppress(Exception):
                conn.cancel()


@celery_app.task(name="querylens.health.ping")
def ping_worker() -> dict[str, str]:
    """Verify worker liveness and UTC clock synchronization."""
    return {
        "status": "ok",
        "worker": "querylens_worker",
        "timestamp": datetime.now(UTC).isoformat(),
    }


def _collect_catalog_metadata(
    cursor: psycopg.Cursor[Any],
    table_names: list[str],
) -> tuple[dict[str, TableStatistics], dict[str, list[IndexDefinition]]]:
    """Safely inspect pg_class row estimates and pg_indexes for referenced target tables."""
    clean_names = [t.split(".")[-1] for t in table_names if t]
    if not clean_names:
        return {}, {}

    cursor.execute(
        """
        SELECT relname, GREATEST(reltuples, 0)::bigint
        FROM pg_class
        WHERE relkind = 'r' AND relname = ANY(%s)
        """,
        (clean_names,),
    )
    table_stats = {
        str(relname): TableStatistics(table_name=str(relname), estimated_rows=int(est_rows))
        for relname, est_rows in cursor.fetchall()
    }

    cursor.execute(
        """
        SELECT tablename, indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = 'public' AND tablename = ANY(%s)
        """,
        (clean_names,),
    )
    index_metadata: dict[str, list[IndexDefinition]] = {}
    for tablename, indexname, indexdef in cursor.fetchall():
        tbl = str(tablename)
        idx_def_str = str(indexdef)
        index_metadata.setdefault(tbl, []).append(
            IndexDefinition(
                table_name=tbl,
                index_name=str(indexname),
                columns=parse_index_columns_from_def(idx_def_str),
                is_unique="UNIQUE INDEX" in idx_def_str.upper(),
                index_def=idx_def_str,
            )
        )

    return table_stats, index_metadata


def _execute_demo_explain_json(
    connection: DBConnection,
    normalized_sql: str,
    settings: Settings,
    tables: list[str] | None = None,
    *,
    cancel_token: FreeDemoCancellationToken | None = None,
) -> tuple[Any, dict[str, TableStatistics], dict[str, list[IndexDefinition]]]:
    """Connect to the allowlisted demo DB as querylens_readonly and run EXPLAIN + catalog read."""
    if cancel_token is not None and cancel_token.is_cancelled:
        raise QueryAnalysisCancelledError("Analysis cancelled before connecting to demo database.")
    if not connection.is_active or not connection.is_demo:
        raise ValueError("Connection is inactive or not an approved demo database.")
    if connection.host.lower() not in settings.allowed_target_hosts_set:
        raise PermissionError(f"Host '{connection.host}' is not in ALLOWED_TARGET_HOSTS.")
    if connection.username != settings.resolved_demo_connection.username:
        raise PermissionError(
            f"Target role '{connection.username}' must match configured read-only role."
        )

    cipher = CredentialCipher(settings.credential_encryption_key)
    password = cipher.decrypt(connection.encrypted_password)

    with psycopg.connect(
        host=connection.host,
        port=connection.port,
        dbname=connection.database_name,
        user=connection.username,
        password=password,
        sslmode=connection.ssl_mode,
        connect_timeout=5,
        autocommit=False,
    ) as target_conn:
        if cancel_token is not None:
            cancel_token.set_active_connection(target_conn)
        try:
            with target_conn.transaction(), target_conn.cursor() as cursor:
                if cancel_token is not None and cancel_token.is_cancelled:
                    raise QueryAnalysisCancelledError("Analysis cancelled prior to EXPLAIN.")
                cursor.execute("SET LOCAL TRANSACTION READ ONLY")
                cursor.execute(
                    "SELECT set_config('statement_timeout', %s, true)",
                    (f"{settings.query_statement_timeout_ms}ms",),
                )
                cursor.execute(
                    "SELECT set_config('lock_timeout', %s, true)",
                    (f"{settings.query_lock_timeout_ms}ms",),
                )
                cursor.execute(
                    "SELECT set_config('idle_in_transaction_session_timeout', %s, true)",
                    ("10000ms",),
                )
                cursor.execute(f"EXPLAIN (SUMMARY, FORMAT JSON) {normalized_sql}")
                row = cursor.fetchone()
                if row is None or not row[0]:
                    raise PlanParseError("PostgreSQL EXPLAIN returned no output.")
                raw_plan = row[0]
                table_stats, index_metadata = _collect_catalog_metadata(cursor, tables or [])
                return raw_plan, table_stats, index_metadata
        finally:
            if cancel_token is not None:
                cancel_token.set_active_connection(None)


def _mark_run_failed(
    query_run_uuid: uuid.UUID,
    status_value: str,
    message: str,
    *,
    workspace_id: uuid.UUID | None = None,
) -> None:
    ws_id: uuid.UUID | None = workspace_id
    with get_sync_app_session() as session:
        if ws_id is not None:
            set_sync_workspace_context(session, ws_id)
        run = session.scalar(select(QueryRun).where(QueryRun.id == query_run_uuid))
        if run is None:
            return
        if run.status in {"completed", "timed_out", "failed"}:
            return
        ws_id = run.workspace_id
        run.status = status_value
        run.error_message = message
        run.completed_at = datetime.now(UTC)
    if ws_id is not None:
        settings = get_settings()
        get_cache_service().invalidate_query_run_sync(
            settings.redis_url,
            workspace_id=ws_id,
            query_run_id=query_run_uuid,
            uses_redis=settings.uses_redis,
        )


def _load_workspace_fingerprint_stats(
    workspace_id: uuid.UUID,
    sql_fingerprint: str | None,
    *,
    current_run_id: uuid.UUID,
    current_total_cost: float,
    current_execution_time_ms: float | None,
    current_planning_time_ms: float | None,
) -> FingerprintStatistics | None:
    """Aggregate workspace-scoped historical cost and runtime metrics for a SQL fingerprint."""
    if not sql_fingerprint:
        return None

    prior_count = 0
    prior_avg_cost: float | None = None
    prior_max_cost: float | None = None
    prior_avg_exec: float | None = None
    prior_max_exec: float | None = None
    prior_avg_plan: float | None = None

    with get_sync_app_session() as session:
        set_sync_workspace_context(session, workspace_id)
        res = session.execute(
            select(
                func.count(QueryRun.id),
                func.avg(QueryRun.total_cost),
                func.max(QueryRun.total_cost),
                func.avg(QueryRun.execution_time_ms),
                func.max(QueryRun.execution_time_ms),
                func.avg(QueryRun.planning_time_ms),
            ).where(
                QueryRun.workspace_id == workspace_id,
                QueryRun.sql_fingerprint == sql_fingerprint,
                QueryRun.status == "completed",
                QueryRun.id != current_run_id,
            )
        )
        if res is not None:
            row = res.first()
            if row is not None:
                prior_count = int(row[0] or 0)
                prior_avg_cost = float(row[1]) if row[1] is not None else None
                prior_max_cost = float(row[2]) if row[2] is not None else None
                prior_avg_exec = float(row[3]) if row[3] is not None else None
                prior_max_exec = float(row[4]) if row[4] is not None else None
                prior_avg_plan = float(row[5]) if row[5] is not None else None

    total_count = prior_count + 1
    avg_cost = (
        ((prior_avg_cost * prior_count) + current_total_cost) / total_count
        if prior_avg_cost is not None
        else current_total_cost
    )
    max_cost = (
        max(prior_max_cost, current_total_cost)
        if prior_max_cost is not None
        else current_total_cost
    )

    if prior_avg_exec is not None and current_execution_time_ms is not None:
        avg_exec: float | None = (
            (prior_avg_exec * prior_count) + current_execution_time_ms
        ) / total_count
    else:
        avg_exec = (
            current_execution_time_ms if current_execution_time_ms is not None else prior_avg_exec
        )

    exec_candidates = [v for v in (prior_max_exec, current_execution_time_ms) if v is not None]
    max_exec = max(exec_candidates) if exec_candidates else None

    plan_candidates = [v for v in (prior_avg_plan, current_planning_time_ms) if v is not None]
    avg_plan = sum(plan_candidates) / len(plan_candidates) if plan_candidates else None

    return FingerprintStatistics(
        sql_fingerprint=sql_fingerprint,
        execution_count=total_count,
        avg_total_cost=avg_cost,
        max_total_cost=max_cost,
        avg_execution_time_ms=avg_exec,
        max_execution_time_ms=max_exec,
        avg_planning_time_ms=avg_plan,
    )


@celery_app.task(
    bind=True,
    name="querylens.queries.analyze",
    max_retries=3,
)
def analyze_query_task(
    self: Task,
    query_run_id: str,
    workspace_id: str | None = None,
) -> dict[str, Any]:
    """Execute EXPLAIN analysis task via Celery and record non-sensitive outcome metrics."""
    return execute_query_analysis_sync(
        query_run_id,
        workspace_id,
        retry_callback=lambda exc, countdown: self.retry(exc=exc, countdown=countdown),
        attempt_num=self.request.retries + 1,
        max_attempts=self.max_retries + 1,
    )


def execute_query_analysis_sync(
    query_run_id: str,
    workspace_id: str | None = None,
    *,
    retry_callback: Callable[[Exception, int], NoReturn] | None = None,
    attempt_num: int = 1,
    max_attempts: int = 1,
    cancel_token: FreeDemoCancellationToken | None = None,
) -> dict[str, Any]:
    """Execute EXPLAIN + R1-R10 pipeline synchronously (shared by Celery worker & free_demo)."""
    start = perf_counter()
    result = _run_analyze_query_task(
        query_run_id,
        workspace_id,
        retry_callback=retry_callback,
        attempt_num=attempt_num,
        max_attempts=max_attempts,
        cancel_token=cancel_token,
    )
    outcome = result.get("status")
    if outcome in {"completed", "failed", "timed_out"}:
        settings = get_settings()
        get_metrics_registry().record_worker_task_sync(
            settings.redis_url,
            status=str(outcome),
            duration_ms=(perf_counter() - start) * 1000.0,
            uses_redis=settings.uses_redis,
        )
    return result


def _run_analyze_query_task(
    query_run_id: str,
    workspace_id: str | None = None,
    *,
    retry_callback: Callable[[Exception, int], NoReturn] | None = None,
    attempt_num: int = 1,
    max_attempts: int = 1,
    cancel_token: FreeDemoCancellationToken | None = None,
) -> dict[str, Any]:
    """Execute PostgreSQL EXPLAIN, parse plan tree, generate recommendations, and persist all."""
    settings = get_settings()
    if cancel_token is not None and cancel_token.is_cancelled:
        return {"status": "timed_out", "query_run_id": query_run_id}
    try:
        run_uuid = uuid.UUID(query_run_id)
    except ValueError:
        logger.error("Invalid query_run_id passed to Celery worker: %s", query_run_id)
        return {"status": "invalid_id", "query_run_id": query_run_id}

    task_ws_uuid: uuid.UUID | None = None
    if workspace_id is not None:
        try:
            task_ws_uuid = uuid.UUID(workspace_id)
        except ValueError:
            logger.error("Invalid workspace_id passed to Celery worker: %s", workspace_id)
            return {"status": "invalid_workspace_id", "query_run_id": query_run_id}

    with get_sync_app_session() as session:
        if task_ws_uuid is not None:
            set_sync_workspace_context(session, task_ws_uuid)
        query_run = session.scalar(select(QueryRun).where(QueryRun.id == run_uuid))
        if query_run is None:
            logger.warning("QueryRun %s not found under authorized workspace RLS.", query_run_id)
            return {"status": "missing", "query_run_id": query_run_id}

        existing_plan = session.scalar(select(QueryPlan).where(QueryPlan.query_run_id == run_uuid))
        if query_run.status == "completed" and existing_plan is not None:
            return {"status": "already_completed", "query_run_id": query_run_id}

        connection = session.scalar(
            select(DBConnection).where(DBConnection.id == query_run.connection_id)
        )
        if connection is None:
            query_run.status = "failed"
            query_run.error_message = "Target database connection record not found."
            query_run.completed_at = datetime.now(UTC)
            return {"status": "failed", "query_run_id": query_run_id}

        raw_sql = query_run.raw_sql
        resolved_workspace_id = query_run.workspace_id
        query_run.status = "running"
        query_run.started_at = query_run.started_at or datetime.now(UTC)
        query_run.error_message = None

    validation = validate_sql(raw_sql, max_length=settings.max_sql_length)
    if not validation.is_valid or not validation.normalized_sql:
        error_msg = "; ".join(err.message for err in validation.errors) or "SQL validation failed."
        _mark_run_failed(run_uuid, "failed", error_msg, workspace_id=resolved_workspace_id)
        return {"status": "failed", "query_run_id": query_run_id, "error": error_msg}

    sql_fp: str | None = None
    try:
        sql_fp = fingerprint_sql(raw_sql).fingerprint
    except FingerprintError:
        sql_fp = None

    tables = validation.metadata.tables if validation.metadata else []

    try:
        raw_plan, table_stats, index_metadata = _execute_demo_explain_json(
            connection,
            validation.normalized_sql,
            settings,
            tables=tables,
            cancel_token=cancel_token,
        )
        if cancel_token is not None and cancel_token.is_cancelled:
            raise QueryAnalysisCancelledError("Analysis cancelled after EXPLAIN.")
        parsed = parse_explain_json(raw_plan)
        fp_stats = _load_workspace_fingerprint_stats(
            resolved_workspace_id,
            sql_fp,
            current_run_id=run_uuid,
            current_total_cost=parsed.metrics.total_cost,
            current_execution_time_ms=parsed.metrics.execution_time_ms,
            current_planning_time_ms=parsed.metrics.planning_time_ms,
        )
        if cancel_token is not None and cancel_token.is_cancelled:
            raise QueryAnalysisCancelledError("Analysis cancelled prior to recommendation engine.")
        rec_batch = RecommendationEngine().analyze(
            parsed,
            validation.metadata,
            table_stats=table_stats,
            index_metadata=index_metadata,
            fingerprint_stats=fp_stats,
        )
    except QueryAnalysisCancelledError:
        msg = "Free-demo analysis cancelled after exceeding configured time limit."
        _mark_run_failed(run_uuid, "timed_out", msg, workspace_id=resolved_workspace_id)
        return {"status": "timed_out", "query_run_id": query_run_id}
    except psycopg.errors.QueryCanceled:
        msg = "Query planning exceeded configured statement or lock timeout."
        logger.warning(
            "QueryRun %s timed out: %s",
            query_run_id,
            redact_sql_literals(raw_sql[:120]),
        )
        _mark_run_failed(run_uuid, "timed_out", msg, workspace_id=resolved_workspace_id)
        return {"status": "timed_out", "query_run_id": query_run_id}
    except psycopg.OperationalError as exc:
        logger.warning(
            "Transient connection error for QueryRun %s (attempt %s/%s): %s",
            query_run_id,
            attempt_num,
            max_attempts,
            type(exc).__name__,
        )
        if retry_callback is not None and attempt_num < max_attempts:
            countdown = 2**attempt_num
            retry_callback(exc, countdown)
        msg = f"Target database connection error: {exc}"
        _mark_run_failed(run_uuid, "failed", msg, workspace_id=resolved_workspace_id)
        return {"status": "failed", "query_run_id": query_run_id, "error": msg}
    except (
        psycopg.Error,
        CredentialEncryptionError,
        PermissionError,
        PlanParseError,
        ValueError,
    ) as exc:
        msg = str(exc).strip() or type(exc).__name__
        logger.warning(
            "QueryRun %s failed (%s): %s",
            query_run_id,
            type(exc).__name__,
            redact_sql_literals(raw_sql[:120]),
        )
        _mark_run_failed(run_uuid, "failed", msg, workspace_id=resolved_workspace_id)
        return {"status": "failed", "query_run_id": query_run_id, "error": msg}
    except SoftTimeLimitExceeded:
        msg = "Celery worker task exceeded soft time limit."
        _mark_run_failed(run_uuid, "timed_out", msg, workspace_id=resolved_workspace_id)
        return {"status": "timed_out", "query_run_id": query_run_id}
    except Exception as exc:
        msg = f"Unexpected worker error: {type(exc).__name__}"
        logger.exception("Unexpected error analyzing QueryRun %s", query_run_id)
        _mark_run_failed(run_uuid, "failed", msg, workspace_id=resolved_workspace_id)
        return {"status": "failed", "query_run_id": query_run_id, "error": msg}

    normalized_tree_payload = dict(parsed.normalized_tree_json)
    normalized_tree_payload["rule_diagnostics"] = {
        rule_id: asdict(diag) for rule_id, diag in rec_batch.diagnostics.items()
    }

    if cancel_token is not None and cancel_token.is_cancelled:
        _mark_run_failed(
            run_uuid,
            "timed_out",
            "Free-demo analysis cancelled prior to result persistence.",
            workspace_id=resolved_workspace_id,
        )
        return {"status": "timed_out", "query_run_id": query_run_id}

    with get_sync_app_session() as session:
        set_sync_workspace_context(session, resolved_workspace_id)
        query_run = session.scalar(select(QueryRun).where(QueryRun.id == run_uuid))
        if query_run is None:
            return {"status": "missing", "query_run_id": query_run_id}
        if (cancel_token is not None and cancel_token.is_cancelled) or query_run.status in {
            "timed_out",
            "failed",
        }:
            return {"status": query_run.status, "query_run_id": query_run_id}

        plan = session.scalar(select(QueryPlan).where(QueryPlan.query_run_id == run_uuid))
        if plan is None:
            plan = QueryPlan(
                workspace_id=query_run.workspace_id,
                query_run_id=query_run.id,
                raw_plan_json=raw_plan,
                normalized_tree_json=normalized_tree_payload,
                node_count=parsed.metrics.node_count,
                max_depth=parsed.metrics.max_depth,
                has_seq_scan=parsed.metrics.has_seq_scan,
                has_index_scan=parsed.metrics.has_index_scan,
                has_nested_loop=parsed.metrics.has_nested_loop,
                has_sort=parsed.metrics.has_sort,
            )
            session.add(plan)
        else:
            plan.raw_plan_json = raw_plan
            plan.normalized_tree_json = normalized_tree_payload
            plan.node_count = parsed.metrics.node_count
            plan.max_depth = parsed.metrics.max_depth
            plan.has_seq_scan = parsed.metrics.has_seq_scan
            plan.has_index_scan = parsed.metrics.has_index_scan
            plan.has_nested_loop = parsed.metrics.has_nested_loop
            plan.has_sort = parsed.metrics.has_sort

        # Replace existing recommendations idempotently on retry/re-run.
        session.execute(delete(Recommendation).where(Recommendation.query_run_id == query_run.id))
        for rec in rec_batch.recommendations:
            session.add(
                Recommendation(
                    workspace_id=query_run.workspace_id,
                    query_run_id=query_run.id,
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

        query_run.normalized_sql = validation.normalized_sql
        query_run.sql_fingerprint = sql_fp or query_run.sql_fingerprint
        query_run.status = "completed"
        query_run.planning_time_ms = parsed.metrics.planning_time_ms
        query_run.total_cost = parsed.metrics.total_cost
        query_run.completed_at = datetime.now(UTC)
        query_run.error_message = None

    get_cache_service().invalidate_query_run_sync(
        settings.redis_url,
        workspace_id=resolved_workspace_id,
        query_run_id=run_uuid,
        uses_redis=settings.uses_redis,
    )

    return {
        "status": "completed",
        "query_run_id": query_run_id,
        "node_count": parsed.metrics.node_count,
        "total_cost": parsed.metrics.total_cost,
        "planning_time_ms": parsed.metrics.planning_time_ms,
        "recommendations_count": len(rec_batch.recommendations),
    }
