"""Unit tests for connections, SQL validation, job submission, status polling, and plan APIs."""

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


def _test_settings() -> Settings:
    return Settings(
        credential_encryption_key=Fernet.generate_key().decode("utf-8"),
        demo_db_readonly_password="demo-ro-password",
        allowed_target_hosts="demo-postgres,localhost,127.0.0.1",
        rate_limit_enabled=False,
    )


def _bind_auth_workspaces(
    stack: ExitStack,
    *workspace_ids: uuid.UUID,
    role: str = "member",
) -> uuid.UUID:
    ws_list = list(workspace_ids) or [uuid.uuid4()]
    user = SimpleNamespace(id=uuid.uuid4(), email="dev@example.com", is_active=True)
    ws_map = {
        ws_id: SimpleNamespace(id=ws_id, name="Test Workspace", slug="test-ws", owner_id=user.id)
        for ws_id in ws_list
    }
    mem_map = {
        ws_id: SimpleNamespace(id=uuid.uuid4(), workspace_id=ws_id, user_id=user.id, role=role)
        for ws_id in ws_list
    }
    app.dependency_overrides[get_current_user] = lambda: user

    async def _get_ws(_s: object, target_id: uuid.UUID) -> SimpleNamespace | None:
        return ws_map.get(target_id) or SimpleNamespace(
            id=target_id, name="Other", slug="other", owner_id=uuid.uuid4()
        )

    async def _get_mem(
        _s: object, *, workspace_id: uuid.UUID, user_id: uuid.UUID
    ) -> SimpleNamespace | None:
        _ = user_id
        return mem_map.get(workspace_id)

    async def _get_def(_s: object, _uid: uuid.UUID) -> tuple[SimpleNamespace, SimpleNamespace]:
        first = ws_list[0]
        return ws_map[first], mem_map[first]

    stack.enter_context(patch("app.api.dependencies.workspace.get_workspace_by_id", new=_get_ws))
    stack.enter_context(
        patch("app.api.dependencies.workspace.get_workspace_membership", new=_get_mem)
    )
    stack.enter_context(
        patch("app.api.dependencies.workspace.get_default_membership_for_user", new=_get_def)
    )
    return ws_list[0]


async def test_list_connections_excludes_secrets(api_client: AsyncClient) -> None:
    ws_id = uuid.uuid4()
    fake_conn = SimpleNamespace(
        id=uuid.uuid4(),
        workspace_id=ws_id,
        name="Controlled Demo DB (querylens_demo)",
        engine="postgresql",
        host="demo-postgres",
        port=5432,
        database_name="querylens_demo",
        username="querylens_readonly",
        encrypted_password="fernet-encrypted-secret",
        is_demo=True,
        allow_explain_analyze=False,
        is_active=True,
    )

    app.dependency_overrides[get_app_db] = lambda: AsyncMock()
    app.dependency_overrides[get_settings] = _test_settings
    try:
        with ExitStack() as stack:
            _bind_auth_workspaces(stack, ws_id)
            stack.enter_context(
                patch(
                    "app.services.connection_service.ensure_demo_connection",
                    new=AsyncMock(return_value=fake_conn),
                )
            )
            stack.enter_context(
                patch(
                    "app.services.connection_service.list_active_connections",
                    new=AsyncMock(return_value=[fake_conn]),
                )
            )
            response = await api_client.get("/api/v1/connections")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    items = response.json()
    assert len(items) == 1
    assert items[0]["name"] == "Controlled Demo DB (querylens_demo)"
    assert "encrypted_password" not in items[0]
    assert "username" not in items[0]


async def test_validate_endpoint_accepts_select_and_rejects_dml(api_client: AsyncClient) -> None:
    app.dependency_overrides[get_app_db] = lambda: AsyncMock()
    app.dependency_overrides[get_settings] = _test_settings
    try:
        with ExitStack() as stack:
            _bind_auth_workspaces(stack)
            ok_resp = await api_client.post(
                "/api/v1/queries/validate",
                json={"sql": "SELECT id, email FROM customers WHERE tier = 'pro';"},
            )
            assert ok_resp.status_code == 200
            ok_body = ok_resp.json()
            assert ok_body["is_valid"] is True
            assert ok_body["metadata"]["tables"] == ["customers"]
            assert len(ok_body["sql_fingerprint"]) == 64

            equiv_resp = await api_client.post(
                "/api/v1/queries/validate",
                json={"sql": "select id, email from customers where tier = 'enterprise'"},
            )
            assert equiv_resp.status_code == 200
            assert equiv_resp.json()["sql_fingerprint"] == ok_body["sql_fingerprint"]

            bad_resp = await api_client.post(
                "/api/v1/queries/validate",
                json={"sql": "DELETE FROM orders; SELECT 1;"},
            )
            assert bad_resp.status_code == 200
            bad_body = bad_resp.json()
            assert bad_body["is_valid"] is False
            assert bad_body["errors"][0]["code"] == "MULTIPLE_STATEMENTS"
    finally:
        app.dependency_overrides.clear()


async def test_analyze_rejects_invalid_sql_with_422(api_client: AsyncClient) -> None:
    app.dependency_overrides[get_app_db] = lambda: AsyncMock()
    app.dependency_overrides[get_settings] = _test_settings
    try:
        with ExitStack() as stack:
            _bind_auth_workspaces(stack)
            response = await api_client.post(
                "/api/v1/queries/analyze",
                json={"sql": "DROP TABLE customers"},
            )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["errors"][0]["code"] == "UNSUPPORTED_DDL"


async def test_analyze_rejects_non_demo_connection_with_403(api_client: AsyncClient) -> None:
    ws_id = uuid.uuid4()
    non_demo_conn = SimpleNamespace(
        id=uuid.uuid4(),
        workspace_id=ws_id,
        host="localhost",
        is_demo=False,
        is_active=True,
    )
    app.dependency_overrides[get_app_db] = lambda: AsyncMock()
    app.dependency_overrides[get_settings] = _test_settings
    try:
        with ExitStack() as stack:
            _bind_auth_workspaces(stack, ws_id)
            stack.enter_context(
                patch(
                    "app.services.connection_service.get_connection_by_id",
                    new=AsyncMock(return_value=non_demo_conn),
                )
            )
            response = await api_client.post(
                "/api/v1/queries/analyze",
                json={"sql": "SELECT 1", "connection_id": str(non_demo_conn.id)},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 403


async def test_analyze_queues_job_and_honors_idempotency(api_client: AsyncClient) -> None:
    conn_id = uuid.uuid4()
    ws_id = uuid.uuid4()
    run_id = uuid.uuid4()
    fake_conn = SimpleNamespace(
        id=conn_id,
        workspace_id=ws_id,
        host="demo-postgres",
        is_demo=True,
        is_active=True,
    )
    fake_run = SimpleNamespace(
        id=run_id,
        workspace_id=ws_id,
        connection_id=conn_id,
        status="queued",
        sql_fingerprint="c" * 64,
        celery_task_id=None,
    )

    mock_session = AsyncMock()
    app.dependency_overrides[get_app_db] = lambda: mock_session
    app.dependency_overrides[get_settings] = _test_settings
    try:
        with ExitStack() as stack:
            _bind_auth_workspaces(stack, ws_id)
            stack.enter_context(
                patch(
                    "app.services.query_service.resolve_approved_connection",
                    new=AsyncMock(return_value=fake_conn),
                )
            )
            stack.enter_context(
                patch(
                    "app.services.query_service.get_query_run_by_idempotency_key",
                    new=AsyncMock(return_value=None),
                )
            )
            stack.enter_context(
                patch(
                    "app.services.query_service.create_query_run",
                    new=AsyncMock(return_value=fake_run),
                )
            )
            mock_dispatch = stack.enter_context(
                patch(
                    "app.services.query_service.dispatch_analysis_job",
                    return_value="celery-task-123",
                )
            )
            resp = await api_client.post(
                "/api/v1/queries/analyze",
                headers={"Idempotency-Key": "req-abc"},
                json={"sql": "SELECT id FROM orders LIMIT 5"},
            )
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 202
    body = resp.json()
    assert body["job_id"] == str(run_id)
    assert body["status"] == "queued"
    assert body["celery_task_id"] == "celery-task-123"
    mock_dispatch.assert_called_once_with(run_id, ws_id)

    existing_run = SimpleNamespace(
        id=run_id,
        workspace_id=ws_id,
        connection_id=conn_id,
        status="completed",
        sql_fingerprint="c" * 64,
        celery_task_id="celery-task-123",
    )
    app.dependency_overrides[get_app_db] = lambda: mock_session
    app.dependency_overrides[get_settings] = _test_settings
    try:
        with ExitStack() as stack:
            _bind_auth_workspaces(stack, ws_id)
            stack.enter_context(
                patch(
                    "app.services.query_service.resolve_approved_connection",
                    new=AsyncMock(return_value=fake_conn),
                )
            )
            stack.enter_context(
                patch(
                    "app.services.query_service.get_query_run_by_idempotency_key",
                    new=AsyncMock(return_value=existing_run),
                )
            )
            mock_dispatch_dup = stack.enter_context(
                patch("app.services.query_service.dispatch_analysis_job")
            )
            dup_resp = await api_client.post(
                "/api/v1/queries/analyze",
                headers={"Idempotency-Key": "req-abc"},
                json={"sql": "SELECT id FROM orders LIMIT 5"},
            )
    finally:
        app.dependency_overrides.clear()

    assert dup_resp.status_code == 202
    assert dup_resp.json()["job_id"] == str(run_id)
    assert dup_resp.json()["status"] == "completed"
    mock_dispatch_dup.assert_not_called()


async def test_job_status_and_plan_endpoints_handle_states(api_client: AsyncClient) -> None:
    ws_id = uuid.uuid4()
    run_id = uuid.uuid4()
    conn_id = uuid.uuid4()
    now = datetime.now(UTC)

    app.dependency_overrides[get_app_db] = lambda: AsyncMock()
    app.dependency_overrides[get_settings] = _test_settings
    try:
        with ExitStack() as stack:
            _bind_auth_workspaces(stack, ws_id)
            stack.enter_context(
                patch(
                    "app.services.query_service.get_query_run_with_plan",
                    new=AsyncMock(return_value=None),
                )
            )
            missing_job = await api_client.get(f"/api/v1/queries/jobs/{run_id}")
            missing_plan = await api_client.get(f"/api/v1/queries/{run_id}/plan")
    finally:
        app.dependency_overrides.clear()
    assert missing_job.status_code == 404
    assert missing_plan.status_code == 404

    running_run = SimpleNamespace(
        id=run_id,
        workspace_id=ws_id,
        connection_id=conn_id,
        status="running",
        sql_fingerprint="a" * 64,
        celery_task_id="task-1",
        explain_mode="explain",
        planning_time_ms=None,
        total_cost=None,
        error_message=None,
        started_at=now,
        completed_at=None,
        created_at=now,
        plan=None,
    )
    app.dependency_overrides[get_app_db] = lambda: AsyncMock()
    app.dependency_overrides[get_settings] = _test_settings
    try:
        with ExitStack() as stack:
            _bind_auth_workspaces(stack, ws_id)
            stack.enter_context(
                patch(
                    "app.services.query_service.get_query_run_with_plan",
                    new=AsyncMock(return_value=running_run),
                )
            )
            status_resp = await api_client.get(f"/api/v1/queries/jobs/{run_id}")
            pending_plan_resp = await api_client.get(f"/api/v1/queries/{run_id}/plan")
    finally:
        app.dependency_overrides.clear()
    assert status_resp.status_code == 200
    assert status_resp.json()["status"] == "running"
    assert status_resp.json()["has_plan"] is False
    assert pending_plan_resp.status_code == 409

    completed_run = SimpleNamespace(
        id=run_id,
        workspace_id=ws_id,
        connection_id=conn_id,
        status="completed",
        raw_sql="SELECT * FROM orders LIMIT 5",
        normalized_sql="SELECT * FROM orders LIMIT 5",
        sql_fingerprint="a" * 64,
        planning_time_ms=0.45,
        total_cost=10.5,
        plan=SimpleNamespace(
            node_count=2,
            max_depth=1,
            has_seq_scan=True,
            has_index_scan=False,
            has_nested_loop=False,
            has_sort=False,
            raw_plan_json=[{"Plan": {"Node Type": "Limit"}}],
            normalized_tree_json={"nodes": [], "edges": [], "root": {}, "summary": {}},
        ),
    )
    app.dependency_overrides[get_app_db] = lambda: AsyncMock()
    app.dependency_overrides[get_settings] = _test_settings
    try:
        with ExitStack() as stack:
            _bind_auth_workspaces(stack, ws_id)
            stack.enter_context(
                patch(
                    "app.services.query_service.get_query_run_with_plan",
                    new=AsyncMock(return_value=completed_run),
                )
            )
            plan_resp = await api_client.get(f"/api/v1/queries/{run_id}/plan")
    finally:
        app.dependency_overrides.clear()
    assert plan_resp.status_code == 200
    assert plan_resp.json()["node_count"] == 2
    assert plan_resp.json()["has_seq_scan"] is True


async def test_recommendations_endpoint_enforces_workspace_and_sorts_results(
    api_client: AsyncClient,
) -> None:
    ws_id = uuid.uuid4()
    run_id = uuid.uuid4()
    now = datetime.now(UTC)
    rec_low = SimpleNamespace(
        id=uuid.uuid4(),
        query_run_id=run_id,
        rule_id="R2",
        category="sorting",
        severity="medium",
        title="Sort on orders",
        explanation="Sort details",
        evidence_json={"node_ids": ["n0"]},
        suggested_optimization="Add composite index",
        trade_offs="Write overhead",
        confidence=0.75,
        created_at=now,
    )
    rec_high = SimpleNamespace(
        id=uuid.uuid4(),
        query_run_id=run_id,
        rule_id="R1",
        category="indexing",
        severity="high",
        title="Index orders(status)",
        explanation="Seq scan details",
        evidence_json={"node_ids": ["n1"]},
        suggested_optimization="Create B-tree index",
        trade_offs="Write overhead",
        confidence=0.88,
        created_at=now,
    )
    run_with_recs = SimpleNamespace(
        id=run_id,
        workspace_id=ws_id,
        status="completed",
        sql_fingerprint="b" * 64,
        plan=SimpleNamespace(
            normalized_tree_json={
                "rule_diagnostics": {
                    "R1": {
                        "rule_id": "R1",
                        "status": "triggered",
                        "reason": None,
                        "findings_count": 1,
                    },
                    "R3": {
                        "rule_id": "R3",
                        "status": "insufficient_evidence",
                        "reason": "No actual rows",
                        "findings_count": 0,
                    },
                }
            }
        ),
        recommendations=[rec_low, rec_high],
    )

    app.dependency_overrides[get_app_db] = lambda: AsyncMock()
    app.dependency_overrides[get_settings] = _test_settings
    try:
        with ExitStack() as stack:
            _bind_auth_workspaces(stack, ws_id)
            stack.enter_context(
                patch(
                    "app.services.query_service.get_query_run_with_details",
                    new=AsyncMock(return_value=run_with_recs),
                )
            )
            ok_resp = await api_client.get(f"/api/v1/queries/{run_id}/recommendations")
            forbidden_resp = await api_client.get(
                f"/api/v1/queries/{run_id}/recommendations",
                headers={"X-Workspace-Id": str(uuid.uuid4())},
            )
    finally:
        app.dependency_overrides.clear()

    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["total_count"] == 2
    assert [item["rule_id"] for item in body["recommendations"]] == ["R1", "R2"]
    assert body["diagnostics"]["R3"]["status"] == "insufficient_evidence"
    assert forbidden_resp.status_code == 403


async def test_autocomplete_endpoint_returns_trie_suggestions_and_isolates_workspaces(
    api_client: AsyncClient,
) -> None:
    ws_a = uuid.uuid4()
    ws_b = uuid.uuid4()

    async def fake_loader(
        _session: object,
        _settings: object,
        workspace_id: uuid.UUID,
        _connection_id: uuid.UUID | None,
    ) -> list[tuple[str, str, str | None, int]]:
        if workspace_id == ws_a:
            return [("orders_alpha", "table", "demo", 90)]
        return [("orders_beta", "table", "other", 90)]

    app.dependency_overrides[get_app_db] = lambda: AsyncMock()
    app.dependency_overrides[get_settings] = _test_settings
    try:
        with ExitStack() as stack:
            _bind_auth_workspaces(stack, ws_a, ws_b)
            stack.enter_context(
                patch("app.services.autocomplete_service._load_workspace_objects", new=fake_loader)
            )
            resp_a = await api_client.get(
                "/api/v1/queries/autocomplete?prefix=ord",
                headers={"X-Workspace-Id": str(ws_a)},
            )
            resp_b = await api_client.get(
                "/api/v1/queries/autocomplete?prefix=ord",
                headers={"X-Workspace-Id": str(ws_b)},
            )
    finally:
        app.dependency_overrides.clear()

    assert resp_a.status_code == 200
    tokens_a = {item["token"] for item in resp_a.json()["suggestions"]}
    assert "orders_alpha" in tokens_a
    assert "orders_beta" not in tokens_a
    assert "ORDER BY" in tokens_a

    assert resp_b.status_code == 200
    tokens_b = {item["token"] for item in resp_b.json()["suggestions"]}
    assert "orders_beta" in tokens_b
    assert "orders_alpha" not in tokens_b
