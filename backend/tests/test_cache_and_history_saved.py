"""Unit tests for Redis L2 + LRU L1 caching, invalidation, query history, and saved queries."""

import uuid
from contextlib import ExitStack, asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from cryptography.fernet import Fernet
from httpx import AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.api.dependencies.auth import get_current_user
from app.core.config import Settings, get_settings
from app.core.database import get_app_db
from app.main import app
from app.repositories.connection_repo import DEFAULT_DEMO_WORKSPACE_ID
from app.services.cache_service import CacheService, make_cache_key


def _settings() -> Settings:
    return Settings(
        credential_encryption_key=Fernet.generate_key().decode("utf-8"),
        demo_db_readonly_password="demo-ro-password",
        allowed_target_hosts="demo-postgres,localhost,127.0.0.1",
        redis_url="redis://localhost:6379/0",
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


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.deleted: list[str] = []

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def setex(self, key: str, _ttl: int, value: str) -> bool:
        self.store[key] = value
        return True

    async def delete(self, *keys: str) -> int:
        count = 0
        for key in keys:
            self.deleted.append(key)
            if key in self.store:
                del self.store[key]
                count += 1
        return count

    async def incr(self, key: str) -> int:
        next_val = int(self.store.get(key, "0")) + 1
        self.store[key] = str(next_val)
        return next_val


async def test_cache_service_two_tier_invalidation_and_workspace_isolation() -> None:
    cache = CacheService(l1_capacity=16)
    fake_redis = _FakeRedis()
    settings = _settings()
    ws_a = uuid.uuid4()
    ws_b = uuid.uuid4()

    @asynccontextmanager
    async def fake_client(_settings: Settings):  # type: ignore[no-untyped-def]
        yield fake_redis

    with patch.object(cache, "_redis_client", side_effect=fake_client):
        await cache.set_json(
            settings,
            workspace_id=ws_a,
            namespace="recs",
            item_key="run-1",
            payload={"workspace_id": str(ws_a), "items": [1, 2]},
            ttl_seconds=300,
        )

        # L1 hit for Workspace A
        hit_a = await cache.get_json(
            settings, workspace_id=ws_a, namespace="recs", item_key="run-1"
        )
        assert hit_a == {"workspace_id": str(ws_a), "items": [1, 2]}
        assert cache.get_metrics()["l1_hits"] == 1

        # Cross-workspace lookup MUST miss even for same item_key.
        miss_b = await cache.get_json(
            settings, workspace_id=ws_b, namespace="recs", item_key="run-1"
        )
        assert miss_b is None

        # Force L1 miss to verify L2 Redis hit + tamper/mismatch workspace protection.
        cache._l1.clear()
        redis_hit = await cache.get_json(
            settings, workspace_id=ws_a, namespace="recs", item_key="run-1"
        )
        assert redis_hit == {"workspace_id": str(ws_a), "items": [1, 2]}
        assert cache.get_metrics()["redis_hits"] == 1

        # Tampered payload with mismatched workspace_id in Redis must be blocked.
        cache._l1.clear()
        fake_redis.store[make_cache_key(ws_b, "recs", "run-1")] = (
            f'{{"workspace_id": "{ws_a}", "items": ["secret"]}}'
        )
        assert (
            await cache.get_json(settings, workspace_id=ws_b, namespace="recs", item_key="run-1")
            is None
        )

        # Explicit key invalidation & namespace generation bump
        await cache.invalidate_keys(
            settings,
            workspace_id=ws_a,
            targets=[("recs", "run-1")],
            bump_namespaces=["history"],
        )
        assert (
            await cache.get_json(settings, workspace_id=ws_a, namespace="recs", item_key="run-1")
            is None
        )
        assert await cache.get_namespace_generation(settings, ws_a, "history") == "1"


async def test_cache_service_degrades_gracefully_when_redis_unavailable() -> None:
    cache = CacheService(l1_capacity=8)
    settings = _settings()
    ws = uuid.uuid4()

    @asynccontextmanager
    async def broken_client(_settings: Settings):  # type: ignore[no-untyped-def]
        raise RedisConnectionError("Redis offline")
        yield  # pragma: no cover

    with patch.object(cache, "_redis_client", side_effect=broken_client):
        await cache.set_json(
            settings,
            workspace_id=ws,
            namespace="validate",
            item_key="q1",
            payload={"ok": True},
            ttl_seconds=60,
        )
        # Degrades cleanly using L1 without throwing, and records redis_errors.
        val = await cache.get_json(settings, workspace_id=ws, namespace="validate", item_key="q1")
        assert val == {"ok": True}
        assert cache.get_metrics()["redis_errors"] >= 1
        assert await cache.get_namespace_generation(settings, ws, "history") == "offline"


async def test_cache_metrics_endpoint_returns_telemetry(api_client: AsyncClient) -> None:
    resp = await api_client.get("/api/v1/health/cache")
    assert resp.status_code == 200
    body = resp.json()
    assert "l1_hits" in body
    assert "redis_hits" in body
    assert "overall_hit_rate" in body


async def test_query_history_endpoint_filters_sorts_and_computes_topk_spikes(
    api_client: AsyncClient,
) -> None:
    ws_id = DEFAULT_DEMO_WORKSPACE_ID
    conn_id = uuid.uuid4()
    now = datetime.now(UTC)

    sample_runs = [
        SimpleNamespace(
            id=uuid.uuid4(),
            workspace_id=ws_id,
            connection_id=conn_id,
            raw_sql="SELECT * FROM orders WHERE status = 'paid'",
            normalized_sql="SELECT * FROM orders WHERE status = 'paid'",
            sql_fingerprint="f" * 64,
            status="completed",
            explain_mode="explain",
            planning_time_ms=0.5,
            execution_time_ms=10.0,
            total_cost=1900.0,
            shared_read_blocks=50,
            error_message=None,
            created_at=now - timedelta(minutes=10 - idx),
            completed_at=now - timedelta(minutes=10 - idx),
        )
        for idx in range(5)
    ]
    # Add 6th run with a clear latency spike for the same fingerprint.
    spike_run = SimpleNamespace(
        id=uuid.uuid4(),
        workspace_id=ws_id,
        connection_id=conn_id,
        raw_sql="SELECT * FROM orders WHERE status = 'paid'",
        normalized_sql="SELECT * FROM orders WHERE status = 'paid'",
        sql_fingerprint="f" * 64,
        status="completed",
        explain_mode="explain_analyze",
        planning_time_ms=0.9,
        execution_time_ms=250.0,
        total_cost=2400.0,
        shared_read_blocks=900,
        error_message=None,
        created_at=now,
        completed_at=now,
    )
    all_runs = [*sample_runs, spike_run]
    rows_page = [(spike_run, "Demo DB", 3, True)]

    fake_cache = CacheService(l1_capacity=8)
    app.dependency_overrides[get_app_db] = lambda: AsyncMock()
    app.dependency_overrides[get_settings] = _settings
    try:
        with ExitStack() as stack:
            _bind_auth_workspace(stack, ws_id)
            stack.enter_context(
                patch("app.services.query_service.get_cache_service", return_value=fake_cache)
            )
            stack.enter_context(
                patch(
                    "app.services.query_service.list_query_history_rows",
                    new=AsyncMock(return_value=(rows_page, 6)),
                )
            )
            stack.enter_context(
                patch(
                    "app.services.query_service.list_workspace_completed_runs_for_telemetry",
                    new=AsyncMock(return_value=all_runs),
                )
            )
            resp = await api_client.get(
                "/api/v1/queries/history?page=1&page_size=15&sort_by=execution_time_ms&sort_order=desc",
                headers={"X-Workspace-Id": str(ws_id)},
            )
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    body = resp.json()
    assert body["total_count"] == 6
    assert body["items"][0]["connection_name"] == "Demo DB"
    assert body["items"][0]["recommendation_count"] == 3
    assert len(body["top_slow_queries"]) == 1
    assert body["top_slow_queries"][0]["occurrence_count"] == 6
    assert len(body["latency_spikes"]) == 1
    assert body["latency_spikes"][0]["observed_latency_ms"] == 250.0


async def test_saved_queries_crud_validation_and_workspace_isolation(
    api_client: AsyncClient,
) -> None:
    ws_id = DEFAULT_DEMO_WORKSPACE_ID
    other_ws = uuid.uuid4()
    sq_id = uuid.uuid4()
    now = datetime.now(UTC)

    created_obj = SimpleNamespace(
        id=sq_id,
        workspace_id=ws_id,
        connection_id=None,
        title="Paid Orders",
        description="Checks paid orders scan",
        sql_text="SELECT id FROM orders WHERE status = 'paid'",
        sql_fingerprint="a" * 64,
        tags=["orders"],
        created_at=now,
        updated_at=now,
    )

    fake_session = AsyncMock()
    fake_session.commit = AsyncMock()
    fake_session.refresh = AsyncMock()
    app.dependency_overrides[get_app_db] = lambda: fake_session
    app.dependency_overrides[get_settings] = _settings
    try:
        with ExitStack() as stack:
            _bind_auth_workspace(stack, ws_id)
            bad_resp = await api_client.post(
                "/api/v1/saved-queries",
                json={"title": "Danger", "sql_text": "DROP TABLE orders"},
            )
            assert bad_resp.status_code == 422

            with patch(
                "app.services.saved_query_service.create_saved_query",
                new=AsyncMock(return_value=created_obj),
            ):
                ok_create = await api_client.post(
                    "/api/v1/saved-queries",
                    json={
                        "title": "Paid Orders",
                        "description": "Checks paid orders scan",
                        "sql_text": "SELECT id FROM orders WHERE status = 'paid'",
                        "tags": ["Orders"],
                    },
                )
            assert ok_create.status_code == 201
            assert ok_create.json()["title"] == "Paid Orders"

            with patch(
                "app.services.saved_query_service.list_saved_queries",
                new=AsyncMock(return_value=([created_obj], 1)),
            ):
                list_resp = await api_client.get("/api/v1/saved-queries?search=Paid")
            assert list_resp.status_code == 200
            assert list_resp.json()["total_count"] == 1

            with patch(
                "app.services.saved_query_service.get_saved_query_by_id",
                new=AsyncMock(return_value=created_obj),
            ):
                get_ok = await api_client.get(f"/api/v1/saved-queries/{sq_id}")
                get_forbidden = await api_client.get(
                    f"/api/v1/saved-queries/{sq_id}",
                    headers={"X-Workspace-Id": str(other_ws)},
                )
                patch_ok = await api_client.patch(
                    f"/api/v1/saved-queries/{sq_id}",
                    json={"title": "Paid Orders v2"},
                )
                delete_forbidden = await api_client.delete(
                    f"/api/v1/saved-queries/{sq_id}",
                    headers={"X-Workspace-Id": str(other_ws)},
                )
                with patch(
                    "app.services.saved_query_service.delete_saved_query",
                    new=AsyncMock(),
                ):
                    delete_ok = await api_client.delete(f"/api/v1/saved-queries/{sq_id}")
    finally:
        app.dependency_overrides.clear()

    assert get_ok.status_code == 200
    assert get_forbidden.status_code == 403
    assert patch_ok.status_code == 200
    assert patch_ok.json()["title"] == "Paid Orders v2"
    assert delete_forbidden.status_code == 403
    assert delete_ok.status_code == 204
