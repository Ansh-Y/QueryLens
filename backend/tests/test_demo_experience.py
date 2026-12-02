"""Stage 7 unit tests for sandboxed demo sessions, RBAC restrictions, and scenario seeding."""

import uuid
from contextlib import ExitStack
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from cryptography.fernet import Fernet
from httpx import AsyncClient

from app.core.config import Settings, get_settings
from app.core.database import get_app_db
from app.core.security import CredentialCipher, create_access_token
from app.main import app


def _demo_settings() -> Settings:
    return Settings(
        credential_encryption_key=Fernet.generate_key().decode("utf-8"),
        demo_db_readonly_password="Demo!ReadOnlyPassword99",
        demo_db_host="demo-postgres",
        jwt_secret_key="Stage7DemoExperienceSecretKeyMinimum32Bytes!",
        jwt_issuer="querylens-api",
        jwt_audience="querylens-app",
        rate_limit_enabled=False,
        redis_url="redis://127.0.0.1:6399/0",
    )


def _sample_explain_tree(
    sql: str,
) -> tuple[list[dict[str, object]], dict[str, object], dict[str, object]]:
    is_indexed = "customer_42@example.com" in sql
    plan = (
        {
            "Node Type": "Index Scan",
            "Relation Name": "customers",
            "Index Name": "customers_email_key",
            "Startup Cost": 0.42,
            "Total Cost": 8.44,
            "Plan Rows": 1,
            "Plan Width": 48,
        }
        if is_indexed
        else {
            "Node Type": "Sort",
            "Startup Cost": 2400.0,
            "Total Cost": 2460.0,
            "Plan Rows": 25,
            "Plan Width": 32,
            "Sort Key": ["total_cents DESC"],
            "Plans": [
                {
                    "Node Type": "Seq Scan",
                    "Relation Name": "orders",
                    "Filter": "(status = 'paid'::text)",
                    "Startup Cost": 0.0,
                    "Total Cost": 2200.0,
                    "Plan Rows": 18000,
                    "Plan Width": 32,
                }
            ],
        }
    )
    return ([{"Plan": plan, "Planning Time": 0.45}], {}, {})


async def test_auth_demo_creates_sandboxed_member_session_with_seeded_artifacts(
    api_client: AsyncClient,
) -> None:
    settings = _demo_settings()
    now = datetime.now(UTC)
    cipher = CredentialCipher(settings.credential_encryption_key)
    demo_conn = SimpleNamespace(
        id=uuid.uuid4(),
        workspace_id=uuid.uuid4(),
        name="Controlled Demo DB (querylens_demo)",
        engine="postgresql",
        host="demo-postgres",
        port=5432,
        database_name="querylens_demo",
        username="querylens_readonly",
        encrypted_password=cipher.encrypt(settings.demo_db_readonly_password),
        ssl_mode="prefer",
        is_demo=True,
        allow_explain_analyze=False,
        is_active=True,
    )

    created: dict[str, object] = {}
    session = AsyncMock()
    session.info = {}
    session.in_transaction = lambda: False

    def _add(obj: object) -> None:
        if getattr(obj, "id", None) is None:
            obj.id = uuid.uuid4()  # type: ignore[attr-defined]
        if hasattr(obj, "role") and hasattr(obj, "workspace_id"):
            created["member"] = obj
        elif hasattr(obj, "slug"):
            created["workspace"] = obj

    session.add = MagicMock(side_effect=_add)
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.execute = AsyncMock()
    session.scalar = AsyncMock(return_value=demo_conn)
    session.scalars = AsyncMock(return_value=SimpleNamespace(all=lambda: []))

    async def _fake_create_user(
        _s: object, *, email: str, full_name: str, hashed_password: str
    ) -> SimpleNamespace:
        user = SimpleNamespace(
            id=uuid.uuid4(),
            email=email,
            full_name=full_name,
            hashed_password=hashed_password,
            is_active=True,
            created_at=now,
        )
        created["user"] = user
        return user

    async def _fake_refresh_row(_s: object, **_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(id=uuid.uuid4())

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_app_db] = lambda: session
    try:
        with ExitStack() as stack:
            stack.enter_context(
                patch("app.services.auth_service.create_user", new=_fake_create_user)
            )
            stack.enter_context(
                patch("app.services.auth_service.create_refresh_token", new=_fake_refresh_row)
            )
            stack.enter_context(
                patch(
                    "app.services.demo_seed_service._execute_demo_explain_json",
                    side_effect=lambda _conn, sql, _cfg, tables=None: _sample_explain_tree(sql),
                )
            )
            stack.enter_context(
                patch(
                    "app.services.auth_service.list_user_workspace_rows",
                    side_effect=lambda _s, _uid: [(created["workspace"], created["member"])],
                )
            )

            resp = await api_client.post("/api/v1/auth/demo")
            assert resp.status_code == 201, resp.text
            body = resp.json()
            assert body["user"]["workspaces"][0]["role"] == "member"
            assert "ql_refresh_token" in resp.cookies

            # Verify sandboxed member role blocks destructive workspace/connection actions
            demo_tok = body["access_token"]
            ws_id = body["active_workspace_id"]
            with (
                patch(
                    "app.api.dependencies.auth.get_user_by_id",
                    new=AsyncMock(return_value=created["user"]),
                ),
                patch(
                    "app.api.dependencies.auth.is_token_family_active",
                    new=AsyncMock(return_value=True),
                ),
                patch(
                    "app.api.dependencies.workspace.get_workspace_by_id",
                    new=AsyncMock(return_value=created["workspace"]),
                ),
                patch(
                    "app.api.dependencies.workspace.get_workspace_membership",
                    new=AsyncMock(return_value=created["member"]),
                ),
            ):
                del_ws = await api_client.delete(
                    f"/api/v1/workspaces/{ws_id}",
                    headers={"Authorization": f"Bearer {demo_tok}"},
                )
                assert del_ws.status_code == 403
                update_ws = await api_client.patch(
                    f"/api/v1/workspaces/{ws_id}",
                    headers={"Authorization": f"Bearer {demo_tok}"},
                    json={"name": "Hijacked Name"},
                )
                assert update_ws.status_code == 403
                invite_member = await api_client.post(
                    f"/api/v1/workspaces/{ws_id}/members",
                    headers={"Authorization": f"Bearer {demo_tok}"},
                    json={"email": "attacker@example.com", "role": "owner"},
                )
                assert invite_member.status_code == 403
    finally:
        app.dependency_overrides.clear()


async def test_seed_demo_endpoint_requires_write_permission_and_blocks_viewer(
    api_client: AsyncClient,
) -> None:
    settings = _demo_settings()
    now = datetime.now(UTC)
    ws_id = uuid.uuid4()
    viewer_id = uuid.uuid4()
    viewer_user = SimpleNamespace(
        id=viewer_id, email="v@example.com", full_name="Viewer", is_active=True, created_at=now
    )
    ws_obj = SimpleNamespace(id=ws_id, name="Demo", slug="demo", owner_id=uuid.uuid4())
    viewer_member = SimpleNamespace(
        id=uuid.uuid4(), workspace_id=ws_id, user_id=viewer_id, role="viewer"
    )
    tok, _ = create_access_token(
        user_id=viewer_id, email="v@example.com", settings=settings, session_family_id=uuid.uuid4()
    )

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_app_db] = lambda: AsyncMock()
    try:
        with (
            patch(
                "app.api.dependencies.auth.get_user_by_id", new=AsyncMock(return_value=viewer_user)
            ),
            patch(
                "app.api.dependencies.auth.is_token_family_active", new=AsyncMock(return_value=True)
            ),
            patch(
                "app.api.dependencies.workspace.get_workspace_by_id",
                new=AsyncMock(return_value=ws_obj),
            ),
            patch(
                "app.api.dependencies.workspace.get_workspace_membership",
                new=AsyncMock(return_value=viewer_member),
            ),
        ):
            resp = await api_client.post(
                f"/api/v1/workspaces/{ws_id}/seed-demo",
                headers={"Authorization": f"Bearer {tok}"},
            )
            assert resp.status_code == 403
    finally:
        app.dependency_overrides.clear()
