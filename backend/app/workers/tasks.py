"""Celery worker background tasks for QueryLens health and PostgreSQL EXPLAIN analysis."""

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

import psycopg
from analyzer.execution_plan.plan_parser import PlanParseError, parse_explain_json
from analyzer.parser.sql_parser import validate_sql
from celery import Task
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.database import get_sync_app_session
from app.core.security import CredentialCipher, CredentialEncryptionError, redact_sql_literals
from app.models.connection import DBConnection
from app.models.query_plan import QueryPlan
from app.models.query_run import QueryRun
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="querylens.health.ping")
def ping_worker() -> dict[str, str]:
    """Verify worker liveness and UTC clock synchronization."""
    return {
        "status": "ok",
        "worker": "querylens_worker",
        "timestamp": datetime.now(UTC).isoformat(),
    }


def _execute_demo_explain_json(
    connection: DBConnection,
    normalized_sql: str,
    settings: Settings,
) -> Any:
    """Connect to the allowlisted demo DB as querylens_readonly and run EXPLAIN."""
    if not connection.is_active or not connection.is_demo:
        raise ValueError("Connection is inactive or not an approved demo database.")
    if connection.host.lower() not in settings.allowed_target_hosts_set:
        raise PermissionError(f"Host '{connection.host}' is not in ALLOWED_TARGET_HOSTS.")
    if connection.username != settings.demo_db_readonly_user:
        raise PermissionError(
            f"Target role '{connection.username}' must match configured read-only role."
        )

    cipher = CredentialCipher(settings.credential_encryption_key)
    password = cipher.decrypt(connection.encrypted_password)

    with (
        psycopg.connect(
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
        return row[0]


def _mark_run_failed(query_run_uuid: uuid.UUID, status_value: str, message: str) -> None:
    with get_sync_app_session() as session:
        run = session.scalar(select(QueryRun).where(QueryRun.id == query_run_uuid))
        if run is None:
            return
        run.status = status_value
        run.error_message = message
        run.completed_at = datetime.now(UTC)


@celery_app.task(
    bind=True,
    name="querylens.queries.analyze",
    max_retries=3,
)
def analyze_query_task(self: Task, query_run_id: str) -> dict[str, Any]:
    """Execute PostgreSQL EXPLAIN (SUMMARY, FORMAT JSON) and persist plan & metrics."""
    settings = get_settings()
    try:
        run_uuid = uuid.UUID(query_run_id)
    except ValueError:
        logger.error("Invalid query_run_id passed to Celery worker: %s", query_run_id)
        return {"status": "invalid_id", "query_run_id": query_run_id}

    with get_sync_app_session() as session:
        query_run = session.scalar(select(QueryRun).where(QueryRun.id == run_uuid))
        if query_run is None:
            logger.warning("QueryRun %s not found in Application DB.", query_run_id)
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
        query_run.status = "running"
        query_run.started_at = query_run.started_at or datetime.now(UTC)
        query_run.error_message = None

    validation = validate_sql(raw_sql, max_length=settings.max_sql_length)
    if not validation.is_valid or not validation.normalized_sql:
        error_msg = "; ".join(err.message for err in validation.errors) or "SQL validation failed."
        _mark_run_failed(run_uuid, "failed", error_msg)
        return {"status": "failed", "query_run_id": query_run_id, "error": error_msg}

    try:
        raw_plan = _execute_demo_explain_json(connection, validation.normalized_sql, settings)
        parsed = parse_explain_json(raw_plan)
    except psycopg.errors.QueryCanceled:
        msg = "Query planning exceeded configured statement or lock timeout."
        logger.warning(
            "QueryRun %s timed out: %s",
            query_run_id,
            redact_sql_literals(raw_sql[:120]),
        )
        _mark_run_failed(run_uuid, "timed_out", msg)
        return {"status": "timed_out", "query_run_id": query_run_id}
    except psycopg.OperationalError as exc:
        logger.warning(
            "Transient connection error for QueryRun %s (attempt %s/%s): %s",
            query_run_id,
            self.request.retries + 1,
            self.max_retries + 1,
            type(exc).__name__,
        )
        if self.request.retries < self.max_retries:
            countdown = 2 ** (self.request.retries + 1)
            raise self.retry(exc=exc, countdown=countdown) from exc
        msg = f"Target database connection error: {exc}"
        _mark_run_failed(run_uuid, "failed", msg)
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
        _mark_run_failed(run_uuid, "failed", msg)
        return {"status": "failed", "query_run_id": query_run_id, "error": msg}
    except SoftTimeLimitExceeded:
        msg = "Celery worker task exceeded soft time limit."
        _mark_run_failed(run_uuid, "timed_out", msg)
        return {"status": "timed_out", "query_run_id": query_run_id}
    except Exception as exc:
        msg = f"Unexpected worker error: {type(exc).__name__}"
        logger.exception("Unexpected error analyzing QueryRun %s", query_run_id)
        _mark_run_failed(run_uuid, "failed", msg)
        return {"status": "failed", "query_run_id": query_run_id, "error": msg}

    with get_sync_app_session() as session:
        query_run = session.scalar(select(QueryRun).where(QueryRun.id == run_uuid))
        if query_run is None:
            return {"status": "missing", "query_run_id": query_run_id}

        plan = session.scalar(select(QueryPlan).where(QueryPlan.query_run_id == run_uuid))
        if plan is None:
            plan = QueryPlan(
                workspace_id=query_run.workspace_id,
                query_run_id=query_run.id,
                raw_plan_json=raw_plan,
                normalized_tree_json=parsed.normalized_tree_json,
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
            plan.normalized_tree_json = parsed.normalized_tree_json
            plan.node_count = parsed.metrics.node_count
            plan.max_depth = parsed.metrics.max_depth
            plan.has_seq_scan = parsed.metrics.has_seq_scan
            plan.has_index_scan = parsed.metrics.has_index_scan
            plan.has_nested_loop = parsed.metrics.has_nested_loop
            plan.has_sort = parsed.metrics.has_sort

        query_run.normalized_sql = validation.normalized_sql
        query_run.status = "completed"
        query_run.planning_time_ms = parsed.metrics.planning_time_ms
        query_run.total_cost = parsed.metrics.total_cost
        query_run.completed_at = datetime.now(UTC)
        query_run.error_message = None

    return {
        "status": "completed",
        "query_run_id": query_run_id,
        "node_count": parsed.metrics.node_count,
        "total_cost": parsed.metrics.total_cost,
        "planning_time_ms": parsed.metrics.planning_time_ms,
    }
