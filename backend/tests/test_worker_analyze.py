"""Unit tests for Celery query analysis worker execution, retries, timeouts, and idempotency."""

import uuid
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import psycopg
import pytest
from analyzer.optimizer.models import TableStatistics
from celery.exceptions import Retry
from cryptography.fernet import Fernet

from app.core.config import Settings
from app.models.query_plan import QueryPlan
from app.models.recommendation import Recommendation
from app.workers.tasks import analyze_query_task


class _FakeSession:
    def __init__(self, run: object | None, conn: object | None, plan: object | None = None) -> None:
        self._run = run
        self._conn = conn
        self._plan = plan
        self.added: list[object] = []

    def scalar(self, stmt: object) -> object | None:
        sql_text = str(stmt)
        if "FROM query_plans" in sql_text:
            return self._plan
        if "FROM db_connections" in sql_text:
            return self._conn
        if "FROM query_runs" in sql_text:
            return self._run
        return None

    def execute(self, _stmt: object) -> None:
        return None

    def add(self, obj: object) -> None:
        self.added.append(obj)
        if isinstance(obj, QueryPlan):
            self._plan = obj


def _make_run_and_conn(status: str = "queued") -> tuple[SimpleNamespace, SimpleNamespace]:
    ws_id = uuid.uuid4()
    conn_id = uuid.uuid4()
    run_id = uuid.uuid4()
    run = SimpleNamespace(
        id=run_id,
        workspace_id=ws_id,
        connection_id=conn_id,
        raw_sql="SELECT id FROM orders WHERE status = 'paid' LIMIT 5;",
        normalized_sql=None,
        sql_fingerprint=None,
        status=status,
        started_at=None,
        completed_at=None,
        planning_time_ms=None,
        total_cost=None,
        error_message=None,
    )
    conn = SimpleNamespace(
        id=conn_id,
        workspace_id=ws_id,
        host="demo-postgres",
        port=5432,
        database_name="querylens_demo",
        username="querylens_readonly",
        encrypted_password="encrypted",
        ssl_mode="prefer",
        is_demo=True,
        is_active=True,
    )
    return run, conn


def test_analyze_task_completes_and_persists_plan() -> None:
    run, conn = _make_run_and_conn()
    fake_session = _FakeSession(run, conn)
    sample_raw_plan = [
        {
            "Plan": {
                "Node Type": "Limit",
                "Startup Cost": 0.0,
                "Total Cost": 2.5,
                "Plan Rows": 5,
                "Plans": [
                    {
                        "Node Type": "Seq Scan",
                        "Relation Name": "orders",
                        "Filter": "((status)::text = 'paid'::text)",
                        "Startup Cost": 0.0,
                        "Total Cost": 1936.0,
                        "Plan Rows": 20000,
                    }
                ],
            },
            "Planning Time": 0.42,
        }
    ]

    @contextmanager
    def _session_ctx():
        yield fake_session

    settings = Settings(
        credential_encryption_key=Fernet.generate_key().decode("utf-8"),
        demo_db_readonly_user="querylens_readonly",
    )

    with (
        patch("app.workers.tasks.get_settings", return_value=settings),
        patch("app.workers.tasks.get_sync_app_session", _session_ctx),
        patch(
            "app.workers.tasks._execute_demo_explain_json",
            return_value=(sample_raw_plan, {"orders": TableStatistics("orders", 100000)}, {}),
        ),
    ):
        result = analyze_query_task.run(str(run.id))

    assert result["status"] == "completed"
    assert result["node_count"] == 2
    assert result["recommendations_count"] == 1
    assert run.status == "completed"
    assert run.sql_fingerprint is not None and len(run.sql_fingerprint) == 64
    assert run.planning_time_ms == 0.42
    assert run.total_cost == 2.5
    assert isinstance(fake_session._plan, QueryPlan)
    assert fake_session._plan.has_seq_scan is True
    persisted_recs = [obj for obj in fake_session.added if isinstance(obj, Recommendation)]
    assert len(persisted_recs) == 1
    assert persisted_recs[0].rule_id == "R1"


def test_analyze_task_skips_when_already_completed() -> None:
    run, conn = _make_run_and_conn(status="completed")
    existing_plan = SimpleNamespace(id=uuid.uuid4())
    fake_session = _FakeSession(run, conn, plan=existing_plan)

    @contextmanager
    def _session_ctx():
        yield fake_session

    with (
        patch("app.workers.tasks.get_sync_app_session", _session_ctx),
        patch("app.workers.tasks._execute_demo_explain_json") as mock_exec,
    ):
        result = analyze_query_task.run(str(run.id))

    assert result["status"] == "already_completed"
    mock_exec.assert_not_called()


def test_analyze_task_marks_timed_out_on_query_canceled() -> None:
    run, conn = _make_run_and_conn()
    fake_session = _FakeSession(run, conn)

    @contextmanager
    def _session_ctx():
        yield fake_session

    with (
        patch("app.workers.tasks.get_sync_app_session", _session_ctx),
        patch(
            "app.workers.tasks._execute_demo_explain_json",
            side_effect=psycopg.errors.QueryCanceled("canceling statement due to timeout"),
        ),
    ):
        result = analyze_query_task.run(str(run.id))

    assert result["status"] == "timed_out"
    assert run.status == "timed_out"
    assert "timeout" in (run.error_message or "").lower()


def test_analyze_task_retries_with_backoff_on_operational_error() -> None:
    run, conn = _make_run_and_conn()
    fake_session = _FakeSession(run, conn)

    @contextmanager
    def _session_ctx():
        yield fake_session

    with (
        patch("app.workers.tasks.get_sync_app_session", _session_ctx),
        patch(
            "app.workers.tasks._execute_demo_explain_json",
            side_effect=psycopg.OperationalError("connection refused"),
        ),
        patch.object(
            analyze_query_task,
            "retry",
            side_effect=Retry("retrying"),
        ) as mock_retry,
        pytest.raises(Retry),
    ):
        analyze_query_task.apply(args=[str(run.id)], throw=True)

    mock_retry.assert_called_once()
    assert mock_retry.call_args.kwargs["countdown"] == 2


def test_analyze_task_rejects_disallowed_sql_in_worker() -> None:
    run, conn = _make_run_and_conn()
    run.raw_sql = "DROP TABLE orders"
    fake_session = _FakeSession(run, conn)

    @contextmanager
    def _session_ctx():
        yield fake_session

    with (
        patch("app.workers.tasks.get_sync_app_session", _session_ctx),
        patch("app.workers.tasks._execute_demo_explain_json") as mock_exec,
    ):
        result = analyze_query_task.run(str(run.id))

    assert result["status"] == "failed"
    assert run.status == "failed"
    mock_exec.assert_not_called()


def test_execute_demo_explain_enforces_readonly_role() -> None:
    _run, conn = _make_run_and_conn()
    conn.username = "demo_admin"
    settings = Settings(
        credential_encryption_key=Fernet.generate_key().decode("utf-8"),
        demo_db_readonly_user="querylens_readonly",
        allowed_target_hosts="demo-postgres",
    )
    from app.workers.tasks import _execute_demo_explain_json

    with pytest.raises(PermissionError, match="read-only role"):
        _execute_demo_explain_json(conn, "SELECT 1", settings)

    # Also verify non-allowlisted host is rejected
    conn.username = "querylens_readonly"
    conn.host = "169.254.169.254"
    with pytest.raises(PermissionError, match="ALLOWED_TARGET_HOSTS"):
        _execute_demo_explain_json(conn, "SELECT 1", settings)

    # Confirm psycopg.connect is never invoked when rejected
    with patch("app.workers.tasks.psycopg.connect", new=MagicMock()) as mock_connect:
        with pytest.raises(PermissionError):
            _execute_demo_explain_json(conn, "SELECT 1", settings)
        mock_connect.assert_not_called()
