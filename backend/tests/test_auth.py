"""Unit tests for Stage 1 authentication, JWT validation, refresh rotation, and reuse detection."""

import uuid
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import jwt
from cryptography.fernet import Fernet
from httpx import AsyncClient

from app.core.config import Settings, get_settings
from app.core.database import get_app_db
from app.core.security import create_access_token, hash_password, hash_refresh_token
from app.main import app


def _auth_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "credential_encryption_key": Fernet.generate_key().decode("utf-8"),
        "demo_db_readonly_password": "demo-ro-password",
        "jwt_secret_key": "Stage1UnitTestSecretKeyWithMoreThanThirtyTwoBytes!!",
        "jwt_algorithm": "HS256",
        "jwt_issuer": "querylens-api",
        "jwt_audience": "querylens-app",
        "access_token_expire_minutes": 30,
        "refresh_token_expire_days": 7,
        "cookie_secure": False,
        "cookie_samesite": "lax",
        "rate_limit_enabled": False,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


class _InMemoryAuthStore:
    """Deterministic in-memory persistence store exercising real auth_service logic."""

    def __init__(self) -> None:
        self.users_by_id: dict[uuid.UUID, SimpleNamespace] = {}
        self.users_by_email: dict[str, SimpleNamespace] = {}
        self.tokens_by_hash: dict[str, SimpleNamespace] = {}
        self.tokens_by_id: dict[uuid.UUID, SimpleNamespace] = {}
        self.workspaces: dict[uuid.UUID, SimpleNamespace] = {}
        self.members: list[SimpleNamespace] = []

    def add_user(
        self,
        *,
        email: str,
        full_name: str,
        password: str,
        is_active: bool = True,
    ) -> SimpleNamespace:
        uid = uuid.uuid4()
        user = SimpleNamespace(
            id=uid,
            email=email.strip().lower(),
            full_name=full_name,
            hashed_password=hash_password(password),
            is_active=is_active,
            created_at=datetime.now(UTC),
        )
        self.users_by_id[uid] = user
        self.users_by_email[user.email] = user
        return user

    def bind_session(self) -> AsyncMock:
        session = AsyncMock()
        session.info = {}
        session.in_transaction = lambda: False

        def _add(obj: object) -> None:
            if getattr(obj, "id", None) is None:
                obj.id = uuid.uuid4()  # type: ignore[attr-defined]
            if hasattr(obj, "slug") and hasattr(obj, "owner_id"):
                self.workspaces[obj.id] = obj  # type: ignore[attr-defined]
            elif hasattr(obj, "workspace_id") and hasattr(obj, "role"):
                self.members.append(obj)  # type: ignore[arg-type]

        async def _flush() -> None:
            return None

        async def _scalar(stmt: object) -> object | None:
            if "FROM workspace_members" in str(stmt):
                for m in self.members:
                    return m.id
            return None

        session.add = MagicMock(side_effect=_add)
        session.flush = AsyncMock(side_effect=_flush)
        session.commit = AsyncMock()
        session.rollback = AsyncMock()
        session.scalar = AsyncMock(side_effect=_scalar)
        return session

    def enter_patches(self, stack: ExitStack) -> None:
        store = self

        async def _get_user_by_email(_s: object, email: str) -> SimpleNamespace | None:
            return store.users_by_email.get(email.strip().lower())

        async def _get_user_by_id(_s: object, uid: uuid.UUID) -> SimpleNamespace | None:
            return store.users_by_id.get(uid)

        async def _create_user(
            _s: object, *, email: str, full_name: str, hashed_password: str
        ) -> SimpleNamespace:
            user = SimpleNamespace(
                id=uuid.uuid4(),
                email=email.strip().lower(),
                full_name=full_name,
                hashed_password=hashed_password,
                is_active=True,
                created_at=datetime.now(UTC),
            )
            store.users_by_id[user.id] = user
            store.users_by_email[user.email] = user
            return user

        async def _create_refresh_token(
            _s: object,
            *,
            user_id: uuid.UUID,
            family_id: uuid.UUID,
            token_hash: str,
            expires_at: datetime,
        ) -> SimpleNamespace:
            row = SimpleNamespace(
                id=uuid.uuid4(),
                user_id=user_id,
                family_id=family_id,
                token_hash=token_hash,
                expires_at=expires_at,
                created_at=datetime.now(UTC),
                revoked_at=None,
                replaced_by_token_id=None,
                revoked_reason=None,
                is_expired=expires_at <= datetime.now(UTC),
            )
            store.tokens_by_hash[token_hash] = row
            store.tokens_by_id[row.id] = row
            return row

        async def _get_refresh_by_hash(
            _s: object, token_hash: str, *, for_update: bool = False
        ) -> SimpleNamespace | None:
            _ = for_update
            return store.tokens_by_hash.get(token_hash)

        async def _revoke_family(
            _s: object,
            family_id: uuid.UUID,
            *,
            reason: str,
            revoked_at: datetime | None = None,
        ) -> None:
            ts = revoked_at or datetime.now(UTC)
            for row in store.tokens_by_id.values():
                if row.family_id == family_id and row.revoked_at is None:
                    row.revoked_at = ts
                    row.revoked_reason = reason

        async def _is_family_active(_s: object, family_id: uuid.UUID) -> bool:
            now = datetime.now(UTC)
            return any(
                row.family_id == family_id and row.revoked_at is None and row.expires_at > now
                for row in store.tokens_by_id.values()
            )

        async def _list_ws(
            _s: object, user_id: uuid.UUID
        ) -> list[tuple[SimpleNamespace, SimpleNamespace]]:
            return [
                (store.workspaces[m.workspace_id], m)
                for m in store.members
                if m.user_id == user_id and m.workspace_id in store.workspaces
            ]

        for target, fn in (
            ("app.services.auth_service.get_user_by_email", _get_user_by_email),
            ("app.services.auth_service.get_user_by_id", _get_user_by_id),
            ("app.services.auth_service.create_user", _create_user),
            ("app.services.auth_service.create_refresh_token", _create_refresh_token),
            ("app.services.auth_service.get_refresh_token_by_hash", _get_refresh_by_hash),
            ("app.services.auth_service.revoke_refresh_token_family", _revoke_family),
            ("app.services.auth_service.list_user_workspace_rows", _list_ws),
            ("app.api.dependencies.auth.get_user_by_id", _get_user_by_id),
            ("app.api.dependencies.auth.is_token_family_active", _is_family_active),
        ):
            stack.enter_context(patch(target, new=fn))


async def test_register_validation_hashing_and_duplicate_conflict(
    api_client: AsyncClient,
) -> None:
    store = _InMemoryAuthStore()
    settings = _auth_settings()
    app.dependency_overrides[get_app_db] = store.bind_session
    app.dependency_overrides[get_settings] = lambda: settings

    try:
        with ExitStack() as stack:
            store.enter_patches(stack)
            weak_resp = await api_client.post(
                "/api/v1/auth/register",
                json={"email": "dev@example.com", "full_name": "Dev User", "password": "weak"},
            )
            assert weak_resp.status_code == 422

            email_pw_resp = await api_client.post(
                "/api/v1/auth/register",
                json={
                    "email": "alice.dev@example.com",
                    "full_name": "Alice Dev",
                    "password": "alice.dev!Password99",
                },
            )
            assert email_pw_resp.status_code == 422

            ok_resp = await api_client.post(
                "/api/v1/auth/register",
                json={
                    "email": "Alice.Dev@example.com ",
                    "full_name": "Alice Developer",
                    "password": "Strong!Password2026#",
                },
            )
            assert ok_resp.status_code == 201, ok_resp.text
            body = ok_resp.json()
            assert body["token_type"] == "bearer"
            assert body["expires_in"] == 1800
            assert body["user"]["email"] == "alice.dev@example.com"
            assert "hashed_password" not in body["user"]
            assert "password" not in body["user"]
            assert "refresh_token" not in body
            assert body["active_workspace_id"] is not None
            assert len(body["user"]["workspaces"]) == 1
            assert body["user"]["workspaces"][0]["role"] == "owner"

            set_cookie = ok_resp.headers.get("set-cookie", "")
            assert "ql_refresh_token=" in set_cookie
            assert "httponly" in set_cookie.lower()
            assert "samesite=lax" in set_cookie.lower()

            stored_user = store.users_by_email["alice.dev@example.com"]
            assert stored_user.hashed_password.startswith("$argon2id$")

            raw_cookie = ok_resp.cookies.get("ql_refresh_token")
            assert raw_cookie
            assert raw_cookie not in store.tokens_by_hash
            assert hash_refresh_token(raw_cookie) in store.tokens_by_hash

            dup_resp = await api_client.post(
                "/api/v1/auth/register",
                json={
                    "email": "alice.dev@example.com",
                    "full_name": "Duplicate",
                    "password": "Another!Password2026#",
                },
            )
            assert dup_resp.status_code == 409
    finally:
        app.dependency_overrides.clear()


async def test_login_prevents_email_enumeration_and_enforces_jwt_claims(
    api_client: AsyncClient,
) -> None:
    store = _InMemoryAuthStore()
    active_user = store.add_user(
        email="bob@example.com",
        full_name="Bob Engineer",
        password="Bob!SecurePass2026#",
        is_active=True,
    )
    store.add_user(
        email="inactive@example.com",
        full_name="Inactive User",
        password="Inactive!Pass2026#",
        is_active=False,
    )
    settings = _auth_settings()
    app.dependency_overrides[get_app_db] = store.bind_session
    app.dependency_overrides[get_settings] = lambda: settings

    try:
        with ExitStack() as stack:
            store.enter_patches(stack)
            missing_resp = await api_client.post(
                "/api/v1/auth/login",
                json={"email": "nobody@example.com", "password": "Some!Password123"},
            )
            wrong_pw_resp = await api_client.post(
                "/api/v1/auth/login",
                json={"email": "bob@example.com", "password": "Wrong!Password123"},
            )
            inactive_resp = await api_client.post(
                "/api/v1/auth/login",
                json={"email": "inactive@example.com", "password": "Inactive!Pass2026#"},
            )
            assert missing_resp.status_code == 401
            assert wrong_pw_resp.status_code == 401
            assert inactive_resp.status_code == 401
            assert missing_resp.json()["detail"] == wrong_pw_resp.json()["detail"]
            assert wrong_pw_resp.json()["detail"] == inactive_resp.json()["detail"]

            login_resp = await api_client.post(
                "/api/v1/auth/login",
                json={"email": "bob@example.com", "password": "Bob!SecurePass2026#"},
            )
            assert login_resp.status_code == 200
            token = login_resp.json()["access_token"]

            me_resp = await api_client.get(
                "/api/v1/users/me",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert me_resp.status_code == 200
            assert me_resp.json()["id"] == str(active_user.id)

            no_auth = await api_client.get("/api/v1/users/me")
            assert no_auth.status_code == 401

            bad_sig = jwt.encode(
                {
                    "sub": str(active_user.id),
                    "type": "access",
                    "iss": settings.jwt_issuer,
                    "aud": settings.jwt_audience,
                    "iat": int(datetime.now(UTC).timestamp()),
                    "exp": int((datetime.now(UTC) + timedelta(minutes=10)).timestamp()),
                    "jti": str(uuid.uuid4()),
                },
                "WrongSigningSecretKeyThatIsLongEnough32Bytes!",
                algorithm="HS256",
            )
            bad_sig_resp = await api_client.get(
                "/api/v1/users/me", headers={"Authorization": f"Bearer {bad_sig}"}
            )
            assert bad_sig_resp.status_code == 401

            wrong_aud = jwt.encode(
                {
                    "sub": str(active_user.id),
                    "type": "access",
                    "iss": settings.jwt_issuer,
                    "aud": "wrong-audience",
                    "iat": int(datetime.now(UTC).timestamp()),
                    "exp": int((datetime.now(UTC) + timedelta(minutes=10)).timestamp()),
                    "jti": str(uuid.uuid4()),
                },
                settings.jwt_secret_key,
                algorithm="HS256",
            )
            wrong_aud_resp = await api_client.get(
                "/api/v1/users/me", headers={"Authorization": f"Bearer {wrong_aud}"}
            )
            assert wrong_aud_resp.status_code == 401

            expired_tok = jwt.encode(
                {
                    "sub": str(active_user.id),
                    "type": "access",
                    "iss": settings.jwt_issuer,
                    "aud": settings.jwt_audience,
                    "iat": int((datetime.now(UTC) - timedelta(minutes=20)).timestamp()),
                    "exp": int((datetime.now(UTC) - timedelta(minutes=5)).timestamp()),
                    "jti": str(uuid.uuid4()),
                },
                settings.jwt_secret_key,
                algorithm="HS256",
            )
            expired_resp = await api_client.get(
                "/api/v1/users/me", headers={"Authorization": f"Bearer {expired_tok}"}
            )
            assert expired_resp.status_code == 401
    finally:
        app.dependency_overrides.clear()


async def test_refresh_rotation_reuse_detection_and_logout_revocation(
    api_client: AsyncClient,
) -> None:
    store = _InMemoryAuthStore()
    store.add_user(
        email="carol@example.com",
        full_name="Carol Staff",
        password="Carol!StaffPass2026#",
    )
    settings = _auth_settings()
    app.dependency_overrides[get_app_db] = store.bind_session
    app.dependency_overrides[get_settings] = lambda: settings

    try:
        with ExitStack() as stack:
            store.enter_patches(stack)
            login_resp = await api_client.post(
                "/api/v1/auth/login",
                json={"email": "carol@example.com", "password": "Carol!StaffPass2026#"},
            )
            assert login_resp.status_code == 200
            token_1 = login_resp.cookies.get("ql_refresh_token")
            access_1 = login_resp.json()["access_token"]
            assert token_1

            # 1. Valid rotation issues token_2.
            rot_resp = await api_client.post(
                "/api/v1/auth/refresh",
                headers={"Cookie": f"ql_refresh_token={token_1}"},
            )
            assert rot_resp.status_code == 200
            token_2 = rot_resp.cookies.get("ql_refresh_token")
            access_2 = rot_resp.json()["access_token"]
            assert token_2 and token_2 != token_1

            # 2. Reuse of ALREADY rotated token_1 must revoke the entire family.
            reuse_resp = await api_client.post(
                "/api/v1/auth/refresh",
                headers={"Cookie": f"ql_refresh_token={token_1}"},
            )
            assert reuse_resp.status_code == 401
            assert "reuse detected" in reuse_resp.json()["detail"].lower()

            # 3. Legitimate holder of token_2 and access_2 is locked out because family revoked.
            post_reuse_refresh = await api_client.post(
                "/api/v1/auth/refresh",
                headers={"Cookie": f"ql_refresh_token={token_2}"},
            )
            assert post_reuse_refresh.status_code == 401
            post_reuse_access = await api_client.get(
                "/api/v1/users/me",
                headers={"Authorization": f"Bearer {access_2}"},
            )
            assert post_reuse_access.status_code == 401

            # 4. Logout revokes new family immediately for both refresh and access JWT.
            login2 = await api_client.post(
                "/api/v1/auth/login",
                json={"email": "carol@example.com", "password": "Carol!StaffPass2026#"},
            )
            assert login2.status_code == 200
            refresh_3 = login2.cookies.get("ql_refresh_token")
            access_3 = login2.json()["access_token"]
            assert refresh_3
            assert access_1 != access_3

            logout_resp = await api_client.post(
                "/api/v1/auth/logout",
                headers={"Cookie": f"ql_refresh_token={refresh_3}"},
            )
            assert logout_resp.status_code == 200
            post_logout_refresh = await api_client.post(
                "/api/v1/auth/refresh",
                headers={"Cookie": f"ql_refresh_token={refresh_3}"},
            )
            assert post_logout_refresh.status_code == 401
            post_logout_access = await api_client.get(
                "/api/v1/users/me", headers={"Authorization": f"Bearer {access_3}"}
            )
            assert post_logout_access.status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_create_and_decode_access_token_rejects_missing_secret() -> None:
    try:
        create_access_token(
            user_id=uuid.uuid4(),
            email="test@example.com",
            settings=_auth_settings(jwt_secret_key="replace-with-random-256-bit-secret-key"),
        )
        raise AssertionError("Placeholder JWT secret must be rejected.")
    except Exception as exc:
        assert "JWT_SECRET_KEY" in str(exc)
