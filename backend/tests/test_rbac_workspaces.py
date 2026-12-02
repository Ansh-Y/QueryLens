"""Stage 2 unit tests for Workspace CRUD, RBAC permissions, escalation prevention, and isolation."""

import uuid
from contextlib import ExitStack
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from cryptography.fernet import Fernet
from httpx import AsyncClient

from app.core.config import Settings, get_settings
from app.core.database import get_app_db
from app.core.security import create_access_token
from app.main import app


def _settings() -> Settings:
    return Settings(
        credential_encryption_key=Fernet.generate_key().decode("utf-8"),
        demo_db_readonly_password="demo-ro-password",
        allowed_target_hosts="demo-postgres,localhost,127.0.0.1",
        jwt_secret_key="Stage2RbacSecretKeyWithSufficientEntropyForHS256!",
        jwt_issuer="querylens-api",
        jwt_audience="querylens-app",
        rate_limit_enabled=False,
    )


class _WorkspaceMemoryStore:
    def __init__(self) -> None:
        now = datetime.now(UTC)
        self.owner = SimpleNamespace(
            id=uuid.uuid4(),
            email="owner@example.com",
            full_name="Owner User",
            is_active=True,
            created_at=now,
        )
        self.admin = SimpleNamespace(
            id=uuid.uuid4(),
            email="admin@example.com",
            full_name="Admin User",
            is_active=True,
            created_at=now,
        )
        self.member = SimpleNamespace(
            id=uuid.uuid4(),
            email="member@example.com",
            full_name="Member User",
            is_active=True,
            created_at=now,
        )
        self.viewer = SimpleNamespace(
            id=uuid.uuid4(),
            email="viewer@example.com",
            full_name="Viewer User",
            is_active=True,
            created_at=now,
        )
        self.outsider = SimpleNamespace(
            id=uuid.uuid4(),
            email="outsider@example.com",
            full_name="Outsider User",
            is_active=True,
            created_at=now,
        )
        self.users_by_id = {
            u.id: u for u in (self.owner, self.admin, self.member, self.viewer, self.outsider)
        }
        self.users_by_email = {u.email: u for u in self.users_by_id.values()}

        self.ws_main = SimpleNamespace(
            id=uuid.uuid4(),
            name="Engineering Primary",
            slug="engineering-primary",
            owner_id=self.owner.id,
            created_at=now,
            updated_at=now,
        )
        self.workspaces: dict[uuid.UUID, SimpleNamespace] = {self.ws_main.id: self.ws_main}
        self.members: dict[tuple[uuid.UUID, uuid.UUID], SimpleNamespace] = {
            (self.ws_main.id, self.owner.id): SimpleNamespace(
                id=uuid.uuid4(),
                workspace_id=self.ws_main.id,
                user_id=self.owner.id,
                role="owner",
                created_at=now,
            ),
            (self.ws_main.id, self.admin.id): SimpleNamespace(
                id=uuid.uuid4(),
                workspace_id=self.ws_main.id,
                user_id=self.admin.id,
                role="admin",
                created_at=now,
            ),
            (self.ws_main.id, self.member.id): SimpleNamespace(
                id=uuid.uuid4(),
                workspace_id=self.ws_main.id,
                user_id=self.member.id,
                role="member",
                created_at=now,
            ),
            (self.ws_main.id, self.viewer.id): SimpleNamespace(
                id=uuid.uuid4(),
                workspace_id=self.ws_main.id,
                user_id=self.viewer.id,
                role="viewer",
                created_at=now,
            ),
        }

    def bind_session(self) -> AsyncMock:
        session = AsyncMock()
        session.info = {}
        session.in_transaction = lambda: False

        def _add(obj: object) -> None:
            now = datetime.now(UTC)
            if getattr(obj, "id", None) is None:
                obj.id = uuid.uuid4()  # type: ignore[attr-defined]
            if getattr(obj, "created_at", None) is None:
                obj.created_at = now  # type: ignore[attr-defined]
            if getattr(obj, "updated_at", None) is None:
                obj.updated_at = now  # type: ignore[attr-defined]
            if hasattr(obj, "slug") and hasattr(obj, "owner_id"):
                self.workspaces[obj.id] = obj  # type: ignore[attr-defined]
            elif hasattr(obj, "workspace_id") and hasattr(obj, "role") and hasattr(obj, "user_id"):
                self.members[(obj.workspace_id, obj.user_id)] = obj  # type: ignore[attr-defined]

        async def _delete(obj: object) -> None:
            if hasattr(obj, "workspace_id") and hasattr(obj, "user_id"):
                self.members.pop((obj.workspace_id, obj.user_id), None)  # type: ignore[attr-defined]
            elif hasattr(obj, "id") and obj.id in self.workspaces:  # type: ignore[attr-defined]
                ws_id = obj.id  # type: ignore[attr-defined]
                self.workspaces.pop(ws_id, None)
                for key in list(self.members):
                    if key[0] == ws_id:
                        self.members.pop(key, None)

        session.add = MagicMock(side_effect=_add)
        session.delete = AsyncMock(side_effect=_delete)
        session.flush = AsyncMock()
        session.commit = AsyncMock()
        session.refresh = AsyncMock()
        session.rollback = AsyncMock()
        return session

    def enter_patches(self, stack: ExitStack) -> None:
        store = self

        async def _get_user_by_id(_s: object, uid: uuid.UUID) -> SimpleNamespace | None:
            return store.users_by_id.get(uid)

        async def _get_user_by_email(_s: object, email: str) -> SimpleNamespace | None:
            return store.users_by_email.get(email.strip().lower())

        async def _get_ws(_s: object, ws_id: uuid.UUID) -> SimpleNamespace | None:
            return store.workspaces.get(ws_id)

        async def _get_mem(
            _s: object, *, workspace_id: uuid.UUID, user_id: uuid.UUID
        ) -> SimpleNamespace | None:
            return store.members.get((workspace_id, user_id))

        async def _get_def(
            _s: object, user_id: uuid.UUID
        ) -> tuple[SimpleNamespace, SimpleNamespace] | None:
            for (ws_id, uid), mem in store.members.items():
                if uid == user_id and ws_id in store.workspaces:
                    return store.workspaces[ws_id], mem
            return None

        async def _list_ws(
            _s: object, user_id: uuid.UUID
        ) -> list[tuple[SimpleNamespace, str, int]]:
            rows = []
            for (ws_id, uid), mem in store.members.items():
                if uid == user_id and ws_id in store.workspaces:
                    cnt = sum(1 for (w, _) in store.members if w == ws_id)
                    rows.append((store.workspaces[ws_id], mem.role, cnt))
            return rows

        async def _count_members(_s: object, ws_id: uuid.UUID) -> int:
            return sum(1 for (w, _) in store.members if w == ws_id)

        async def _count_owners(_s: object, ws_id: uuid.UUID) -> int:
            return sum(1 for (w, _), m in store.members.items() if w == ws_id and m.role == "owner")

        async def _list_members_users(
            _s: object, ws_id: uuid.UUID
        ) -> list[tuple[SimpleNamespace, SimpleNamespace]]:
            return [
                (m, store.users_by_id[m.user_id])
                for (w, _), m in store.members.items()
                if w == ws_id
            ]

        for target, fn in (
            ("app.api.dependencies.auth.get_user_by_id", _get_user_by_id),
            ("app.api.dependencies.auth.is_token_family_active", AsyncMock(return_value=True)),
            ("app.api.dependencies.workspace.get_workspace_by_id", _get_ws),
            ("app.api.dependencies.workspace.get_workspace_membership", _get_mem),
            ("app.api.dependencies.workspace.get_default_membership_for_user", _get_def),
            ("app.services.workspace_service.get_user_by_email", _get_user_by_email),
            ("app.services.workspace_service.get_user_by_id", _get_user_by_id),
            ("app.services.workspace_service.get_workspace_membership", _get_mem),
            ("app.services.workspace_service.list_workspaces_for_user", _list_ws),
            ("app.services.workspace_service.count_workspace_members", _count_members),
            ("app.services.workspace_service.count_workspace_owners", _count_owners),
            (
                "app.services.workspace_service.list_workspace_members_with_users",
                _list_members_users,
            ),
        ):
            stack.enter_context(patch(target, new=fn))


def _token_for(user: SimpleNamespace, settings: Settings) -> dict[str, str]:
    tok, _ = create_access_token(
        user_id=user.id,
        email=user.email,
        settings=settings,
        session_family_id=uuid.uuid4(),
    )
    return {"Authorization": f"Bearer {tok}"}


async def test_unauthenticated_requests_return_401_across_protected_endpoints(
    api_client: AsyncClient,
) -> None:
    app.dependency_overrides[get_settings] = _settings
    app.dependency_overrides[get_app_db] = lambda: AsyncMock()
    try:
        for method, path in (
            ("GET", "/api/v1/users/me"),
            ("GET", "/api/v1/workspaces"),
            ("POST", "/api/v1/workspaces"),
            ("GET", "/api/v1/connections"),
            ("GET", "/api/v1/queries/history"),
            ("GET", "/api/v1/queries/autocomplete"),
            ("POST", "/api/v1/queries/validate"),
            ("POST", "/api/v1/queries/analyze"),
            ("GET", "/api/v1/saved-queries"),
            ("GET", "/api/v1/benchmarks"),
        ):
            resp = await api_client.request(method, path)
            assert resp.status_code == 401, f"{method} {path} returned {resp.status_code}"
    finally:
        app.dependency_overrides.clear()


async def test_workspace_crud_rbac_and_escalation_guards(api_client: AsyncClient) -> None:
    store = _WorkspaceMemoryStore()
    settings = _settings()
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_app_db] = store.bind_session

    try:
        with ExitStack() as stack:
            store.enter_patches(stack)
            ws_id = store.ws_main.id

            # Outsider cannot spoof X-Workspace-Id or inspect workspace
            outsider_hdr = _token_for(store.outsider, settings)
            assert (
                await api_client.get(f"/api/v1/workspaces/{ws_id}", headers=outsider_hdr)
            ).status_code == 403
            assert (
                await api_client.get(
                    "/api/v1/queries/history",
                    headers={**outsider_hdr, "X-Workspace-Id": str(ws_id)},
                )
            ).status_code == 403

            # Viewer can read workspace, members, validate SQL, but cannot mutate state
            viewer_hdr = _token_for(store.viewer, settings)
            assert (
                await api_client.get(f"/api/v1/workspaces/{ws_id}/members", headers=viewer_hdr)
            ).status_code == 200
            assert (
                await api_client.post(
                    "/api/v1/queries/validate",
                    headers={**viewer_hdr, "X-Workspace-Id": str(ws_id)},
                    json={"sql": "SELECT 1"},
                )
            ).status_code == 200
            assert (
                await api_client.post(
                    "/api/v1/queries/analyze",
                    headers={**viewer_hdr, "X-Workspace-Id": str(ws_id)},
                    json={"sql": "SELECT 1"},
                )
            ).status_code == 403
            assert (
                await api_client.post(
                    "/api/v1/saved-queries",
                    headers={**viewer_hdr, "X-Workspace-Id": str(ws_id)},
                    json={"title": "Test", "sql_text": "SELECT 1"},
                )
            ).status_code == 403
            assert (
                await api_client.post(
                    "/api/v1/benchmarks",
                    headers={**viewer_hdr, "X-Workspace-Id": str(ws_id)},
                    json={
                        "name": "Test Bench",
                        "baseline_sql": "SELECT 1",
                        "optimized_sql": "SELECT 1",
                    },
                )
            ).status_code == 403
            assert (
                await api_client.patch(
                    f"/api/v1/workspaces/{ws_id}",
                    headers=viewer_hdr,
                    json={"name": "Viewer Hack"},
                )
            ).status_code == 403

            # Member cannot update workspace or manage members
            member_hdr = _token_for(store.member, settings)
            assert (
                await api_client.patch(
                    f"/api/v1/workspaces/{ws_id}",
                    headers=member_hdr,
                    json={"name": "Member Edit"},
                )
            ).status_code == 403
            assert (
                await api_client.post(
                    f"/api/v1/workspaces/{ws_id}/members",
                    headers=member_hdr,
                    json={"email": store.outsider.email, "role": "viewer"},
                )
            ).status_code == 403

            # Admin can rename workspace and invite/update non-owners,
            # but CANNOT promote to OWNER, touch OWNER, or delete workspace.
            admin_hdr = _token_for(store.admin, settings)
            rename_resp = await api_client.patch(
                f"/api/v1/workspaces/{ws_id}",
                headers=admin_hdr,
                json={"name": "Renamed Engineering"},
            )
            assert rename_resp.status_code == 200
            assert rename_resp.json()["name"] == "Renamed Engineering"

            esc_invite = await api_client.post(
                f"/api/v1/workspaces/{ws_id}/members",
                headers=admin_hdr,
                json={"email": store.outsider.email, "role": "owner"},
            )
            assert esc_invite.status_code == 403

            esc_promote = await api_client.patch(
                f"/api/v1/workspaces/{ws_id}/members/{store.member.id}",
                headers=admin_hdr,
                json={"role": "owner"},
            )
            assert esc_promote.status_code == 403

            touch_owner = await api_client.delete(
                f"/api/v1/workspaces/{ws_id}/members/{store.owner.id}",
                headers=admin_hdr,
            )
            assert touch_owner.status_code == 403

            del_ws_admin = await api_client.delete(
                f"/api/v1/workspaces/{ws_id}",
                headers=admin_hdr,
            )
            assert del_ws_admin.status_code == 403

            # Admin can invite outsider cleanly as viewer, then update to member
            ok_invite = await api_client.post(
                f"/api/v1/workspaces/{ws_id}/members",
                headers=admin_hdr,
                json={"email": store.outsider.email, "role": "viewer"},
            )
            assert ok_invite.status_code == 201
            assert ok_invite.json()["role"] == "viewer"

            missing_user_invite = await api_client.post(
                f"/api/v1/workspaces/{ws_id}/members",
                headers=admin_hdr,
                json={"email": "doesnotexist@example.com", "role": "viewer"},
            )
            assert missing_user_invite.status_code == 404

            dup_invite = await api_client.post(
                f"/api/v1/workspaces/{ws_id}/members",
                headers=admin_hdr,
                json={"email": store.outsider.email, "role": "member"},
            )
            assert dup_invite.status_code == 409

            # Owner cannot demote or remove the last remaining OWNER
            owner_hdr = _token_for(store.owner, settings)
            last_owner_demote = await api_client.patch(
                f"/api/v1/workspaces/{ws_id}/members/{store.owner.id}",
                headers=owner_hdr,
                json={"role": "admin"},
            )
            assert last_owner_demote.status_code == 400
            last_owner_del = await api_client.delete(
                f"/api/v1/workspaces/{ws_id}/members/{store.owner.id}",
                headers=owner_hdr,
            )
            assert last_owner_del.status_code == 400

            # Owner can create new workspace and delete it cleanly
            created_ws = await api_client.post(
                "/api/v1/workspaces",
                headers=owner_hdr,
                json={"name": "Analytics Team"},
            )
            assert created_ws.status_code == 201
            new_ws_id = created_ws.json()["id"]
            assert created_ws.json()["role"] == "owner"

            listed_ws = await api_client.get("/api/v1/workspaces", headers=owner_hdr)
            assert listed_ws.status_code == 200
            assert listed_ws.json()["total_count"] == 2

            del_ws_owner = await api_client.delete(
                f"/api/v1/workspaces/{new_ws_id}",
                headers=owner_hdr,
            )
            assert del_ws_owner.status_code == 204
    finally:
        app.dependency_overrides.clear()
