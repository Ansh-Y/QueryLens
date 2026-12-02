"""Unit tests covering services, repositories, security guards, and error handling."""

import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException

from app.core.config import Settings
from app.core.security import CredentialCipher
from app.repositories.benchmark_repo import (
    create_benchmark_run,
    get_benchmark_run_by_id,
    list_benchmark_runs,
)
from app.repositories.connection_repo import DEFAULT_DEMO_WORKSPACE_ID
from app.repositories.query_repo import (
    create_query_run,
    get_query_run_by_idempotency_key,
    list_query_history_rows,
    list_workspace_completed_runs_for_telemetry,
)
from app.repositories.saved_query_repo import (
    create_saved_query,
    delete_saved_query,
    get_saved_query_by_id,
    list_saved_queries,
)
from app.schemas.benchmark import BenchmarkCreateRequest, BenchmarkSideMetricsSchema
from app.schemas.saved_query import SavedQueryUpdateRequest
from app.services.autocomplete_service import (
    _introspect_workspace_schema_objects,
    _load_workspace_objects,
    get_autocomplete_suggestions,
    invalidate_autocomplete_cache,
)
from app.services.benchmark_service import (
    _assert_safe_benchmark_target,
    compute_benchmark_deltas,
    create_benchmark_comparison,
    get_workspace_benchmark,
    list_workspace_benchmarks,
)
from app.services.cache_service import CacheService
from app.services.connection_service import (
    ConnectionValidationError,
    ensure_demo_connection,
    resolve_approved_connection,
)
from app.services.health_service import check_readiness
from app.services.saved_query_service import (
    delete_workspace_saved_query,
    get_workspace_saved_query,
    update_workspace_saved_query,
)


def _settings(key: str | None = None) -> Settings:
    return Settings(
        credential_encryption_key=key or Fernet.generate_key().decode("utf-8"),
        demo_db_readonly_password="demo-ro-password",
        allowed_target_hosts="demo-postgres,localhost,127.0.0.1",
        redis_url="redis://localhost:6379/0",
    )


async def test_health_service_reports_ready_and_degraded_branches() -> None:
    settings = _settings()

    class _FakeExecConn:
        async def __aenter__(self) -> "_FakeExecConn":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def execute(self, _stmt: object) -> None:
            return None

    fake_engine = MagicMock()
    fake_engine.connect.return_value = _FakeExecConn()

    fake_redis_ok = MagicMock()
    fake_redis_ok.ping = AsyncMock(return_value=True)
    fake_redis_ok.aclose = AsyncMock()

    with (
        patch("app.services.health_service.async_app_engine", fake_engine),
        patch("app.services.health_service.async_demo_engine", fake_engine),
        patch("app.services.health_service.get_pooled_async_redis", return_value=fake_redis_ok),
    ):
        ok = await check_readiness(settings)
    assert ok.status == "ready"
    assert ok.checks.app_db.status == "up"
    assert ok.checks.redis.status == "up"

    broken_engine = MagicMock()
    broken_engine.connect.side_effect = RuntimeError("db down")
    broken_redis = MagicMock()
    broken_redis.ping = AsyncMock(side_effect=OSError("redis down"))
    broken_redis.aclose = AsyncMock()

    with (
        patch("app.services.health_service.async_app_engine", broken_engine),
        patch("app.services.health_service.async_demo_engine", fake_engine),
        patch("app.services.health_service.get_pooled_async_redis", return_value=broken_redis),
    ):
        degraded = await check_readiness(settings)
    assert degraded.status == "degraded"
    assert degraded.checks.app_db.status == "down"
    assert degraded.checks.redis.status == "down"


async def test_connection_service_security_validations() -> None:
    settings = _settings()
    session = AsyncMock()
    ws_id = uuid.uuid4()

    # 1. Missing connection returns 404 ConnectionValidationError
    with patch(
        "app.services.connection_service.get_connection_by_id", new=AsyncMock(return_value=None)
    ):
        with pytest.raises(ConnectionValidationError) as missing_exc:
            await resolve_approved_connection(session, settings, uuid.uuid4(), workspace_id=ws_id)
        assert missing_exc.value.status_code == 404

    # 2. Disallowed host rejected with 403
    bad_host_conn = SimpleNamespace(
        id=uuid.uuid4(),
        workspace_id=ws_id,
        is_demo=True,
        host="evil-external-db.example.com",
    )
    with patch(
        "app.services.connection_service.get_connection_by_id",
        new=AsyncMock(return_value=bad_host_conn),
    ):
        with pytest.raises(ConnectionValidationError) as host_exc:
            await resolve_approved_connection(
                session, settings, bad_host_conn.id, workspace_id=ws_id
            )
        assert host_exc.value.status_code == 403

    # 3. Cross-workspace connection rejected with 403
    other_ws_conn = SimpleNamespace(
        id=uuid.uuid4(),
        workspace_id=uuid.uuid4(),
        is_demo=True,
        host="demo-postgres",
    )
    with patch(
        "app.services.connection_service.get_connection_by_id",
        new=AsyncMock(return_value=other_ws_conn),
    ):
        with pytest.raises(ConnectionValidationError) as ws_exc:
            await resolve_approved_connection(
                session, settings, other_ws_conn.id, workspace_id=ws_id
            )
        assert ws_exc.value.status_code == 403

    # 4. Default connection resolution provisions workspace-scoped demo connection cleanly
    demo_conn = SimpleNamespace(
        id=uuid.uuid4(),
        workspace_id=ws_id,
        is_demo=True,
        host="demo-postgres",
    )
    with patch(
        "app.services.connection_service.ensure_workspace_demo_connection",
        new=AsyncMock(return_value=demo_conn),
    ):
        resolved = await resolve_approved_connection(session, settings, None, workspace_id=ws_id)
        assert resolved is demo_conn
        ensured = await ensure_demo_connection(session, settings, workspace_id=ws_id)
        assert ensured is demo_conn


async def test_autocomplete_introspection_caching_and_workspace_error() -> None:
    key = Fernet.generate_key().decode("utf-8")
    settings = _settings(key)
    enc_pw = CredentialCipher(key).encrypt(settings.demo_db_readonly_password)
    ws_id = uuid.uuid4()
    conn = SimpleNamespace(
        id=uuid.uuid4(),
        workspace_id=ws_id,
        host="demo-postgres",
        port=5432,
        database_name="querylens_demo",
        username="querylens_readonly",
        encrypted_password=enc_pw,
        ssl_mode="prefer",
        is_demo=True,
        is_active=True,
    )

    # Disallowed host skips introspection safely
    assert (
        await _introspect_workspace_schema_objects(
            SimpleNamespace(host="unauthorized-host", username="querylens_readonly"),  # type: ignore[arg-type]
            settings,
        )
        == []
    )

    class _FakeCursor:
        async def __aenter__(self) -> "_FakeCursor":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def execute(self, _sql: str) -> None:
            return None

        async def fetchall(self) -> list[tuple[str, str, str]]:
            return [("orders", "id", "bigint"), ("orders", "status", "varchar")]

    class _FakeAsyncTargetConn:
        async def __aenter__(self) -> "_FakeAsyncTargetConn":
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        @asynccontextmanager
        async def transaction(self):  # type: ignore[no-untyped-def]
            yield

        def cursor(self) -> _FakeCursor:
            return _FakeCursor()

    invalidate_autocomplete_cache(ws_id)

    mock_session = AsyncMock()
    conn_result = MagicMock()
    conn_result.first.return_value = conn
    saved_result = MagicMock()
    saved_result.all.return_value = [SimpleNamespace(title="Recent Orders")]
    mock_session.scalars = AsyncMock(side_effect=[conn_result, saved_result])

    with patch(
        "app.services.autocomplete_service.psycopg.AsyncConnection.connect",
        new=AsyncMock(return_value=_FakeAsyncTargetConn()),
    ):
        resp1 = await get_autocomplete_suggestions(
            mock_session,
            settings,
            prefix="ord",
            workspace_id=ws_id,
        )
        # Second call hits L1 LRU cache (zero extra DB calls)
        resp2 = await get_autocomplete_suggestions(
            mock_session,
            settings,
            prefix="ord",
            workspace_id=ws_id,
        )
    assert any(item.token == "orders" and item.kind == "table" for item in resp1.suggestions)
    assert resp1.suggestions == resp2.suggestions
    invalidate_autocomplete_cache(ws_id)

    # Cross-workspace connection_id must raise 403 Forbidden
    other_ws_conn = SimpleNamespace(workspace_id=uuid.uuid4())
    miss_res = MagicMock()
    miss_res.first.return_value = None
    other_res = MagicMock()
    other_res.first.return_value = other_ws_conn
    err_session = AsyncMock()
    err_session.scalars = AsyncMock(side_effect=[miss_res, other_res])
    with pytest.raises(HTTPException) as exc:
        await _load_workspace_objects(err_session, settings, ws_id, uuid.uuid4())
    assert exc.value.status_code == 403


async def test_benchmark_measured_runtime_deltas_and_sql_pair_persistence() -> None:
    key = Fernet.generate_key().decode("utf-8")
    settings = _settings(key)
    ws_id = DEFAULT_DEMO_WORKSPACE_ID
    conn_id = uuid.uuid4()

    # Check delta computation in measured_runtime mode
    base_rt = BenchmarkSideMetricsSchema(
        query_run_id=uuid.uuid4(),
        sql_fingerprint="a" * 64,
        explain_mode="explain_analyze",
        metric_basis="measured_runtime",
        total_cost=2400.0,
        planning_time_ms=1.2,
        execution_time_ms=80.0,
        shared_read_blocks=500,
    )
    opt_rt = BenchmarkSideMetricsSchema(
        query_run_id=uuid.uuid4(),
        sql_fingerprint="a" * 64,
        explain_mode="explain_analyze",
        metric_basis="measured_runtime",
        total_cost=120.0,
        planning_time_ms=0.6,
        execution_time_ms=8.0,
        shared_read_blocks=20,
    )
    delta = compute_benchmark_deltas(base_rt, opt_rt, optimization_label="Added B-tree index")
    assert delta.metric_basis == "measured_runtime"
    assert delta.execution_time_delta_ms == -72.0
    assert delta.execution_time_change_pct == -90.0
    assert delta.shared_read_blocks_delta == -480
    assert delta.same_fingerprint is True
    assert "improved (lower runtime)" in delta.comparison_summary

    # Target security guardrails
    with pytest.raises(HTTPException):
        _assert_safe_benchmark_target(
            SimpleNamespace(
                is_active=False,
                is_demo=True,
                host="demo-postgres",
                username="querylens_readonly",
                allow_explain_analyze=False,
            ),  # type: ignore[arg-type]
            settings,
            "explain",
        )
    with pytest.raises(HTTPException):
        _assert_safe_benchmark_target(
            SimpleNamespace(
                is_active=True,
                is_demo=True,
                host="evil-host",
                username="querylens_readonly",
                allow_explain_analyze=False,
            ),  # type: ignore[arg-type]
            settings,
            "explain",
        )
    with pytest.raises(HTTPException):
        _assert_safe_benchmark_target(
            SimpleNamespace(
                is_active=True,
                is_demo=True,
                host="demo-postgres",
                username="postgres",
                allow_explain_analyze=False,
            ),  # type: ignore[arg-type]
            settings,
            "explain",
        )

    # Full SQL-pair execution flow under mocked EXPLAIN ANALYZE on approved target
    conn_ok = SimpleNamespace(
        id=conn_id,
        workspace_id=ws_id,
        host="demo-postgres",
        port=5432,
        database_name="querylens_demo",
        username="querylens_readonly",
        encrypted_password=CredentialCipher(key).encrypt(settings.demo_db_readonly_password),
        ssl_mode="prefer",
        is_demo=True,
        allow_explain_analyze=True,
        is_active=True,
    )
    fake_session = AsyncMock()
    fake_session.add = MagicMock()
    fake_session.flush = AsyncMock()
    fake_session.commit = AsyncMock()
    fake_session.refresh = AsyncMock()

    plan_slow = [
        {
            "Plan": {
                "Node Type": "Seq Scan",
                "Relation Name": "orders",
                "Startup Cost": 0.0,
                "Total Cost": 2200.0,
                "Plan Rows": 50000,
                "Actual Rows": 200,
                "Actual Total Time": 45.0,
                "Shared Read Blocks": 400,
            },
            "Planning Time": 0.9,
            "Execution Time": 46.2,
        }
    ]
    plan_fast = [
        {
            "Plan": {
                "Node Type": "Index Scan",
                "Relation Name": "orders",
                "Index Name": "ix_orders_customer_id",
                "Startup Cost": 0.29,
                "Total Cost": 12.0,
                "Plan Rows": 20,
                "Actual Rows": 20,
                "Actual Total Time": 0.35,
                "Shared Hit Blocks": 6,
                "Shared Read Blocks": 0,
            },
            "Planning Time": 0.4,
            "Execution Time": 0.6,
        }
    ]
    fake_cache = CacheService(l1_capacity=8)
    now = datetime.now(UTC)

    async def fake_create_record(_session: object, **kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(
            id=uuid.uuid4(),
            workspace_id=kwargs["workspace_id"],
            connection_id=kwargs["connection_id"],
            baseline_query_run_id=kwargs["baseline_query_run_id"],
            optimized_query_run_id=kwargs["optimized_query_run_id"],
            name=kwargs["name"],
            notes=kwargs["notes"],
            status=kwargs["status_value"],
            baseline_metrics_json=kwargs["baseline_metrics_json"],
            optimized_metrics_json=kwargs["optimized_metrics_json"],
            delta_summary_json=kwargs["delta_summary_json"],
            created_at=now,
            updated_at=now,
        )

    with (
        patch("app.services.benchmark_service.get_cache_service", return_value=fake_cache),
        patch(
            "app.services.benchmark_service.resolve_approved_connection",
            new=AsyncMock(return_value=conn_ok),
        ),
        patch(
            "app.services.benchmark_service._execute_controlled_explain",
            new=AsyncMock(side_effect=[(plan_slow, {}, {}), (plan_fast, {}, {})]),
        ),
        patch(
            "app.services.benchmark_service.create_benchmark_run", side_effect=fake_create_record
        ),
    ):
        bench = await create_benchmark_comparison(
            fake_session,
            settings,
            BenchmarkCreateRequest(
                name="Measured Comparison",
                optimization_label="Use customer_id filter",
                execution_mode="explain_analyze",
                baseline_sql="SELECT id FROM orders WHERE status = 'paid' LIMIT 20;",
                optimized_sql="SELECT id FROM orders WHERE customer_id = 42 LIMIT 20;",
            ),
            workspace_id=ws_id,
        )
    assert bench.delta_summary is not None
    assert bench.delta_summary.metric_basis == "measured_runtime"
    assert bench.delta_summary.execution_time_delta_ms == pytest.approx(-45.6, rel=1e-2)

    # Check 404 & cache paths for get/list benchmark
    with (
        patch("app.services.benchmark_service.get_cache_service", return_value=fake_cache),
        patch(
            "app.services.benchmark_service.get_benchmark_run_by_id",
            new=AsyncMock(return_value=None),
        ),
    ):
        with pytest.raises(HTTPException) as not_found_bench:
            await get_workspace_benchmark(
                fake_session, uuid.uuid4(), settings=settings, workspace_id=ws_id
            )
        assert not_found_bench.value.status_code == 404

    with (
        patch("app.services.benchmark_service.get_cache_service", return_value=fake_cache),
        patch(
            "app.services.benchmark_service.list_benchmark_runs",
            new=AsyncMock(return_value=([], 0)),
        ),
    ):
        empty_list = await list_workspace_benchmarks(
            fake_session, settings=settings, workspace_id=ws_id
        )
    assert empty_list.total_count == 0


async def test_saved_query_service_missing_errors_and_repositories() -> None:
    settings = _settings()
    ws_id = DEFAULT_DEMO_WORKSPACE_ID

    with patch(
        "app.services.saved_query_service.get_saved_query_by_id", new=AsyncMock(return_value=None)
    ):
        with pytest.raises(HTTPException):
            await get_workspace_saved_query(AsyncMock(), uuid.uuid4(), workspace_id=ws_id)
        with pytest.raises(HTTPException):
            await update_workspace_saved_query(
                AsyncMock(),
                settings,
                uuid.uuid4(),
                SavedQueryUpdateRequest(title="X"),
                workspace_id=ws_id,
            )
        with pytest.raises(HTTPException):
            await delete_workspace_saved_query(AsyncMock(), uuid.uuid4(), workspace_id=ws_id)

    # Exercise SQLAlchemy repository helpers directly with async fake session
    fake_session = AsyncMock()
    fake_session.add = MagicMock()
    scalar_res = MagicMock()
    scalar_res.first.return_value = "row"
    scalar_res.all.return_value = ["row"]
    exec_count_res = MagicMock()
    exec_count_res.scalar.return_value = 1
    exec_rows_res = MagicMock()
    exec_rows_res.all.return_value = [(SimpleNamespace(id=uuid.uuid4()), "Demo", 2, True)]

    fake_session.scalars = AsyncMock(return_value=scalar_res)
    fake_session.execute = AsyncMock(
        side_effect=[exec_count_res, exec_rows_res, exec_count_res, exec_count_res]
    )

    hist_rows, hist_total = await list_query_history_rows(
        fake_session,
        workspace_id=ws_id,
        status_filter="completed",
        fingerprint="abcd",
        search="orders",
        sort_by="total_cost",
        sort_order="asc",
    )
    assert hist_total == 1
    assert len(hist_rows) == 1

    await list_workspace_completed_runs_for_telemetry(fake_session, workspace_id=ws_id)
    await get_query_run_by_idempotency_key(fake_session, ws_id, "key-1")
    await create_query_run(
        fake_session,
        workspace_id=ws_id,
        connection_id=uuid.uuid4(),
        raw_sql="SELECT 1",
        normalized_sql="SELECT 1",
        sql_fingerprint="f" * 64,
        idempotency_key="key-2",
    )

    sq_items, sq_total = await list_saved_queries(fake_session, workspace_id=ws_id, search="ord")
    assert sq_total == 1 and len(sq_items) == 1
    await create_saved_query(
        fake_session,
        workspace_id=ws_id,
        connection_id=None,
        created_by=None,
        title="T",
        description="D",
        sql_text="SELECT 1",
        sql_fingerprint="f" * 64,
        tags=["tag"],
    )
    await get_saved_query_by_id(fake_session, uuid.uuid4())
    await delete_saved_query(fake_session, SimpleNamespace())  # type: ignore[arg-type]

    b_items, b_total = await list_benchmark_runs(fake_session, workspace_id=ws_id)
    assert b_total == 1 and len(b_items) == 1
    await get_benchmark_run_by_id(fake_session, uuid.uuid4())
    await create_benchmark_run(
        fake_session,
        workspace_id=ws_id,
        connection_id=uuid.uuid4(),
        baseline_query_run_id=uuid.uuid4(),
        optimized_query_run_id=uuid.uuid4(),
        created_by=None,
        name="B",
        notes=None,
        status_value="completed",
        baseline_metrics_json={},
        optimized_metrics_json={},
        delta_summary_json={},
    )
