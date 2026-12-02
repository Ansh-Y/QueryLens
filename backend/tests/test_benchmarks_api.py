"""Unit tests for Benchmark comparison APIs and EXPLAIN security guardrails."""

import uuid
from contextlib import ExitStack
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from cryptography.fernet import Fernet
from httpx import AsyncClient

from app.api.dependencies.auth import get_current_user
from app.core.config import Settings, get_settings
from app.core.database import get_app_db
from app.main import app
from app.repositories.connection_repo import DEFAULT_DEMO_WORKSPACE_ID
from app.services.cache_service import CacheService


def _settings() -> Settings:
    return Settings(
        credential_encryption_key=Fernet.generate_key().decode("utf-8"),
        demo_db_readonly_password="demo-ro-password",
        allowed_target_hosts="demo-postgres,localhost,127.0.0.1",
        rate_limit_enabled=False,
    )


def _bind_auth_workspace(stack: ExitStack, ws_id: uuid.UUID, role: str = "member") -> None:
    user = SimpleNamespace(id=uuid.uuid4(), email="dev@example.com", is_active=True)
    ws = SimpleNamespace(id=ws_id, name="Test Workspace", slug="test-ws", owner_id=user.id)
    member = SimpleNamespace(id=uuid.uuid4(), workspace_id=ws_id, user_id=user.id, role=role)
    app.dependency_overrides[get_current_user] = lambda: user

    async def _get_ws(_s: object, target_id: uuid.UUID) -> SimpleNamespace | None:
        return (
            ws if target_id == ws_id else SimpleNamespace(id=target_id, name="Other", slug="other")
        )

    async def _get_mem(
        _s: object, *, workspace_id: uuid.UUID, user_id: uuid.UUID
    ) -> SimpleNamespace | None:
        _ = user_id
        return member if workspace_id == ws_id else None

    async def _get_def(_s: object, _uid: uuid.UUID) -> tuple[SimpleNamespace, SimpleNamespace]:
        return ws, member

    stack.enter_context(patch("app.api.dependencies.workspace.get_workspace_by_id", new=_get_ws))
    stack.enter_context(
        patch("app.api.dependencies.workspace.get_workspace_membership", new=_get_mem)
    )
    stack.enter_context(
        patch("app.api.dependencies.workspace.get_default_membership_for_user", new=_get_def)
    )


async def test_benchmark_pair_existing_runs_and_enforces_workspace(
    api_client: AsyncClient,
) -> None:
    ws_id = DEFAULT_DEMO_WORKSPACE_ID
    other_ws = uuid.uuid4()
    conn_id = uuid.uuid4()
    base_id = uuid.uuid4()
    opt_id = uuid.uuid4()
    bench_id = uuid.uuid4()
    now = datetime.now(UTC)

    base_run = SimpleNamespace(
        id=base_id,
        workspace_id=ws_id,
        connection_id=conn_id,
        raw_sql="SELECT * FROM orders WHERE status = 'paid'",
        normalized_sql="SELECT * FROM orders WHERE status = 'paid'",
        sql_fingerprint="1" * 64,
        explain_mode="explain",
        status="completed",
        planning_time_ms=0.8,
        execution_time_ms=None,
        total_cost=2400.0,
        shared_hit_blocks=None,
        shared_read_blocks=None,
        plan=SimpleNamespace(
            node_count=2,
            max_depth=1,
            has_seq_scan=True,
            has_index_scan=False,
            has_sort=True,
        ),
    )
    opt_run = SimpleNamespace(
        id=opt_id,
        workspace_id=ws_id,
        connection_id=conn_id,
        raw_sql="SELECT id FROM orders WHERE customer_id = 42",
        normalized_sql="SELECT id FROM orders WHERE customer_id = 42",
        sql_fingerprint="2" * 64,
        explain_mode="explain",
        status="completed",
        planning_time_ms=0.35,
        execution_time_ms=None,
        total_cost=12.5,
        shared_hit_blocks=None,
        shared_read_blocks=None,
        plan=SimpleNamespace(
            node_count=1,
            max_depth=0,
            has_seq_scan=False,
            has_index_scan=True,
            has_sort=False,
        ),
    )

    fake_session = AsyncMock()
    app.dependency_overrides[get_app_db] = lambda: fake_session
    app.dependency_overrides[get_settings] = _settings
    fake_cache = CacheService(l1_capacity=8)

    created_holder: list[object] = []

    async def fake_create_bench(_session: object, **kwargs: object) -> SimpleNamespace:
        record = SimpleNamespace(
            id=bench_id,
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
        created_holder.append(record)
        return record

    try:
        with ExitStack() as stack:
            _bind_auth_workspace(stack, ws_id)
            stack.enter_context(
                patch("app.services.benchmark_service.get_cache_service", return_value=fake_cache)
            )
            stack.enter_context(
                patch(
                    "app.services.benchmark_service.get_query_run_with_plan",
                    new=AsyncMock(side_effect=[base_run, opt_run]),
                )
            )
            stack.enter_context(
                patch(
                    "app.services.benchmark_service.create_benchmark_run",
                    side_effect=fake_create_bench,
                )
            )
            create_resp = await api_client.post(
                "/api/v1/benchmarks",
                json={
                    "name": "Orders Seq Scan vs Indexed Filter",
                    "optimization_label": "Indexed customer lookup",
                    "baseline_query_run_id": str(base_id),
                    "optimized_query_run_id": str(opt_id),
                },
            )

        assert create_resp.status_code == 201
        body = create_resp.json()
        assert body["delta_summary"]["metric_basis"] == "planner_estimate"
        assert body["delta_summary"]["execution_time_delta_ms"] is None
        assert body["delta_summary"]["estimated_cost_delta"] == -2387.5
        assert "not measured" in body["delta_summary"]["comparison_summary"].lower()

        stored = created_holder[0]
        with ExitStack() as stack:
            _bind_auth_workspace(stack, ws_id)
            stack.enter_context(
                patch("app.services.benchmark_service.get_cache_service", return_value=fake_cache)
            )
            stack.enter_context(
                patch(
                    "app.services.benchmark_service.list_benchmark_runs",
                    new=AsyncMock(return_value=([stored], 1)),
                )
            )
            stack.enter_context(
                patch(
                    "app.services.benchmark_service.get_benchmark_run_by_id",
                    new=AsyncMock(return_value=stored),
                )
            )
            list_resp = await api_client.get("/api/v1/benchmarks")
            get_ok = await api_client.get(f"/api/v1/benchmarks/{bench_id}")
            get_forbidden = await api_client.get(
                f"/api/v1/benchmarks/{bench_id}",
                headers={"X-Workspace-Id": str(other_ws)},
            )
    finally:
        app.dependency_overrides.clear()

    assert list_resp.status_code == 200
    assert list_resp.json()["total_count"] == 1
    assert get_ok.status_code == 200
    assert get_forbidden.status_code == 403


async def test_benchmark_rejects_dml_and_blocks_explain_analyze_unless_permitted(
    api_client: AsyncClient,
) -> None:
    ws_id = DEFAULT_DEMO_WORKSPACE_ID
    conn_no_analyze = SimpleNamespace(
        id=uuid.uuid4(),
        workspace_id=ws_id,
        host="demo-postgres",
        port=5432,
        database_name="querylens_demo",
        username="querylens_readonly",
        encrypted_password="enc",
        ssl_mode="prefer",
        is_demo=True,
        allow_explain_analyze=False,
        is_active=True,
    )

    app.dependency_overrides[get_app_db] = lambda: AsyncMock()
    app.dependency_overrides[get_settings] = _settings
    try:
        with ExitStack() as stack:
            _bind_auth_workspace(stack, ws_id)
            dml_resp = await api_client.post(
                "/api/v1/benchmarks",
                json={
                    "name": "Invalid DML",
                    "baseline_sql": "DELETE FROM orders",
                    "optimized_sql": "SELECT 1",
                },
            )
            assert dml_resp.status_code == 422

            stack.enter_context(
                patch(
                    "app.services.benchmark_service.resolve_approved_connection",
                    new=AsyncMock(return_value=conn_no_analyze),
                )
            )
            forbidden_rt = await api_client.post(
                "/api/v1/benchmarks",
                json={
                    "name": "Runtime Attempt",
                    "execution_mode": "explain_analyze",
                    "baseline_sql": "SELECT id FROM orders LIMIT 5",
                    "optimized_sql": "SELECT id FROM orders LIMIT 5",
                },
            )
        assert forbidden_rt.status_code == 403
        assert "allow_explain_analyze" in forbidden_rt.json()["detail"]
    finally:
        app.dependency_overrides.clear()
