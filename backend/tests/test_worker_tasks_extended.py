"""Extended unit tests for Celery worker catalog reading, R6 history, and error handling."""

import uuid
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from cryptography.fernet import Fernet

from app.core.config import Settings
from app.workers.tasks import (
    _collect_catalog_metadata,
    _execute_demo_explain_json,
    _load_workspace_fingerprint_stats,
    analyze_query_task,
)


def _settings(key: str | None = None) -> Settings:
    return Settings(
        credential_encryption_key=key or Fernet.generate_key().decode("utf-8"),
        demo_db_readonly_password="demo-ro-password",
        allowed_target_hosts="demo-postgres,localhost,127.0.0.1",
    )


def test_collect_catalog_metadata_parses_tables_and_indexes() -> None:
    assert _collect_catalog_metadata(MagicMock(), []) == ({}, {})

    cursor = MagicMock()
    cursor.fetchall.side_effect = [
        [("orders", 100000), ("customers", 50000)],
        [
            (
                "orders",
                "ix_orders_customer_id",
                "CREATE INDEX ix_orders_customer_id ON public.orders USING btree (customer_id)",
            ),
            (
                "customers",
                "customers_pkey",
                "CREATE UNIQUE INDEX customers_pkey ON public.customers USING btree (id)",
            ),
        ],
    ]
    stats, indexes = _collect_catalog_metadata(cursor, ["public.orders", "customers"])
    assert stats["orders"].estimated_rows == 100000
    assert stats["customers"].estimated_rows == 50000
    assert indexes["orders"][0].columns == ["customer_id"]
    assert indexes["customers"][0].is_unique is True


def test_execute_demo_explain_guards_and_fingerprint_history_stats() -> None:
    settings = _settings()

    with pytest.raises(ValueError, match="inactive or not an approved demo"):
        _execute_demo_explain_json(
            SimpleNamespace(is_active=False, is_demo=True, host="demo-postgres"),  # type: ignore[arg-type]
            "SELECT 1",
            settings,
        )

    with pytest.raises(PermissionError, match="ALLOWED_TARGET_HOSTS"):
        _execute_demo_explain_json(
            SimpleNamespace(
                is_active=True,
                is_demo=True,
                host="external.evil.local",
                username="querylens_readonly",
            ),  # type: ignore[arg-type]
            "SELECT 1",
            settings,
        )

    assert (
        _load_workspace_fingerprint_stats(
            uuid.uuid4(),
            None,
            current_run_id=uuid.uuid4(),
            current_total_cost=100.0,
            current_execution_time_ms=None,
            current_planning_time_ms=0.5,
        )
        is None
    )

    # Prior completed runs aggregate cleanly so R6 can trigger on frequent expensive patterns.
    row_res = MagicMock()
    row_res.first.return_value = (9, 2500.0, 3200.0, 65.0, 90.0, 0.8)
    fake_session = MagicMock()
    fake_session.execute.return_value = row_res

    @contextmanager
    def fake_ctx():  # type: ignore[no-untyped-def]
        yield fake_session

    with patch("app.workers.tasks.get_sync_app_session", fake_ctx):
        stats = _load_workspace_fingerprint_stats(
            uuid.uuid4(),
            "f" * 64,
            current_run_id=uuid.uuid4(),
            current_total_cost=3000.0,
            current_execution_time_ms=75.0,
            current_planning_time_ms=1.0,
        )
    assert stats is not None
    assert stats.execution_count == 10
    assert stats.avg_total_cost == pytest.approx(2550.0)
    assert stats.max_total_cost == pytest.approx(3200.0)
    assert stats.avg_execution_time_ms == pytest.approx(66.0)


def test_analyze_task_error_branches_and_missing_records() -> None:
    assert analyze_query_task("not-a-uuid")["status"] == "invalid_id"

    empty_session = MagicMock()
    empty_session.scalar.return_value = None

    @contextmanager
    def empty_ctx():  # type: ignore[no-untyped-def]
        yield empty_session

    with (
        patch("app.workers.tasks.get_settings", return_value=_settings()),
        patch("app.workers.tasks.get_sync_app_session", empty_ctx),
    ):
        assert analyze_query_task(str(uuid.uuid4()))["status"] == "missing"

    run_obj = SimpleNamespace(
        id=uuid.uuid4(),
        workspace_id=uuid.uuid4(),
        connection_id=uuid.uuid4(),
        raw_sql="SELECT * FROM orders",
        status="queued",
        started_at=None,
        completed_at=None,
        error_message=None,
    )
    conn_obj = SimpleNamespace(
        id=run_obj.connection_id,
        workspace_id=run_obj.workspace_id,
        is_demo=True,
        is_active=True,
    )
    state_session = MagicMock()
    state_session.scalar.side_effect = [run_obj, None, conn_obj, run_obj]

    @contextmanager
    def state_ctx():  # type: ignore[no-untyped-def]
        yield state_session

    with (
        patch("app.workers.tasks.get_settings", return_value=_settings()),
        patch("app.workers.tasks.get_sync_app_session", state_ctx),
        patch(
            "app.workers.tasks._execute_demo_explain_json",
            side_effect=SoftTimeLimitExceeded(),
        ),
    ):
        soft_res = analyze_query_task(str(run_obj.id))
    assert soft_res["status"] == "timed_out"

    # Unexpected generic error branch marks run failed cleanly without exposing stack trace
    run_obj2 = SimpleNamespace(
        id=uuid.uuid4(),
        workspace_id=uuid.uuid4(),
        connection_id=uuid.uuid4(),
        raw_sql="SELECT id FROM orders",
        status="queued",
        started_at=None,
        completed_at=None,
        error_message=None,
    )
    state_session2 = MagicMock()
    state_session2.scalar.side_effect = [run_obj2, None, conn_obj, run_obj2]

    @contextmanager
    def state_ctx2():  # type: ignore[no-untyped-def]
        yield state_session2

    with (
        patch("app.workers.tasks.get_settings", return_value=_settings()),
        patch("app.workers.tasks.get_sync_app_session", state_ctx2),
        patch(
            "app.workers.tasks._execute_demo_explain_json",
            side_effect=RuntimeError("unexpected internal boom"),
        ),
    ):
        err_res = analyze_query_task(str(run_obj2.id))
    assert err_res["status"] == "failed"
    assert "RuntimeError" in err_res["error"]
