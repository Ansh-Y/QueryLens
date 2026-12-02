"""Live PostgreSQL integration tests proving runtime RLS enforcement & pool isolation."""

import os
import uuid
from collections.abc import Generator
from contextlib import contextmanager

import psycopg
import pytest
from cryptography.fernet import Fernet
from dotenv import load_dotenv
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.database import set_sync_workspace_context
from app.core.security import CredentialCipher, hash_password
from app.models.connection import DBConnection
from app.models.query_run import QueryRun
from app.models.saved_query import SavedQuery
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember

load_dotenv()


def _live_runtime_settings() -> Settings:
    return Settings(
        app_db_host=os.getenv("INTEGRATION_APP_DB_HOST", "localhost"),
        app_db_port=int(os.getenv("APP_DB_PORT", "5432")),
        app_db_name=os.getenv("APP_DB_NAME", "querylens_app"),
        app_db_user=os.getenv("APP_DB_USER", "querylens"),
        app_db_password=os.getenv("APP_DB_PASSWORD", ""),
        app_runtime_db_user=os.getenv("APP_RUNTIME_DB_USER", "querylens_runtime"),
        app_runtime_db_password=os.getenv("APP_RUNTIME_DB_PASSWORD", ""),
        app_database_url_override=None,
        app_runtime_database_url_override=None,
        credential_encryption_key=os.getenv(
            "CREDENTIAL_ENCRYPTION_KEY", Fernet.generate_key().decode("utf-8")
        ),
    )


@contextmanager
def _single_conn_runtime_sessionmaker() -> Generator[sessionmaker[Session], None, None]:
    settings = _live_runtime_settings()
    assert settings.app_runtime_db_password, "APP_RUNTIME_DB_PASSWORD must be configured."
    engine = create_engine(
        settings.app_runtime_database_url,
        pool_size=1,
        max_overflow=0,
        pool_pre_ping=True,
    )
    factory = sessionmaker(bind=engine, class_=Session, expire_on_commit=False)
    try:
        yield factory
    finally:
        engine.dispose()


def test_runtime_role_is_non_superuser_and_enforces_rls_without_pool_leakage() -> None:
    settings = _live_runtime_settings()
    tag = uuid.uuid4().hex[:8]
    user_id = uuid.uuid4()
    ws_a_id = uuid.uuid4()
    ws_b_id = uuid.uuid4()
    conn_a_id = uuid.uuid4()
    conn_b_id = uuid.uuid4()
    sq_a_id = uuid.uuid4()
    sq_b_id = uuid.uuid4()

    with _single_conn_runtime_sessionmaker() as SessionFactory:
        # 1. Confirm live role privileges cannot bypass PostgreSQL RLS.
        with SessionFactory() as s:
            role_row = s.execute(
                text(
                    "SELECT current_user, usesuper, usebypassrls "
                    "FROM pg_user WHERE usename = current_user"
                )
            ).one()
            assert role_row[0] == settings.app_runtime_db_user
            assert role_row[1] is False
            assert role_row[2] is False

        # 2. Seed two isolated workspaces and RLS-protected child records cleanly.
        try:
            with SessionFactory() as s:
                user = User(
                    id=user_id,
                    email=f"rls-test-{tag}@example.com",
                    full_name="RLS Tester",
                    hashed_password=hash_password("Strong!Pass2026#"),
                    is_active=True,
                )
                ws_a = Workspace(id=ws_a_id, name="RLS A", slug=f"rls-a-{tag}", owner_id=user_id)
                ws_b = Workspace(id=ws_b_id, name="RLS B", slug=f"rls-b-{tag}", owner_id=user_id)
                s.add_all(
                    [
                        user,
                        ws_a,
                        ws_b,
                        WorkspaceMember(workspace_id=ws_a_id, user_id=user_id, role="owner"),
                        WorkspaceMember(workspace_id=ws_b_id, user_id=user_id, role="owner"),
                    ]
                )
                s.commit()

            enc_pw = CredentialCipher(settings.credential_encryption_key).encrypt("demo")
            with SessionFactory() as s:
                set_sync_workspace_context(s, ws_a_id)
                s.add(
                    DBConnection(
                        id=conn_a_id,
                        workspace_id=ws_a_id,
                        name="Conn A",
                        engine="postgresql",
                        host="localhost",
                        port=5433,
                        database_name="querylens_demo",
                        username="querylens_readonly",
                        encrypted_password=enc_pw,
                        ssl_mode="prefer",
                        is_demo=True,
                    )
                )
                s.add(
                    SavedQuery(
                        id=sq_a_id,
                        workspace_id=ws_a_id,
                        created_by=user_id,
                        title="Saved A",
                        sql_text="SELECT 1",
                        tags=[],
                    )
                )
                s.commit()

            with SessionFactory() as s:
                set_sync_workspace_context(s, ws_b_id)
                s.add(
                    DBConnection(
                        id=conn_b_id,
                        workspace_id=ws_b_id,
                        name="Conn B",
                        engine="postgresql",
                        host="localhost",
                        port=5433,
                        database_name="querylens_demo",
                        username="querylens_readonly",
                        encrypted_password=enc_pw,
                        ssl_mode="prefer",
                        is_demo=True,
                    )
                )
                s.add(
                    SavedQuery(
                        id=sq_b_id,
                        workspace_id=ws_b_id,
                        created_by=user_id,
                        title="Saved B",
                        sql_text="SELECT 2",
                        tags=[],
                    )
                )
                s.commit()

            # 3. Missing context on reused single pooled connection sees 0 rows and blocks INSERT.
            with SessionFactory() as s:
                leaked_guc = s.execute(
                    text("SELECT NULLIF(current_setting('app.current_workspace_id', true), '')")
                ).scalar()
                assert leaked_guc is None
                assert list(s.scalars(select(SavedQuery)).all()) == []
                assert list(s.scalars(select(DBConnection)).all()) == []

                with pytest.raises(DBAPIError) as insert_err:
                    s.add(
                        SavedQuery(
                            workspace_id=ws_a_id,
                            title="Unauthorized Insert",
                            sql_text="SELECT 3",
                            tags=[],
                        )
                    )
                    s.commit()
                assert isinstance(insert_err.value.orig, psycopg.errors.InsufficientPrivilege)
                s.rollback()

            # 4. Workspace A session sees ONLY Workspace A, cannot read/update/delete Workspace B.
            with SessionFactory() as s:
                set_sync_workspace_context(s, ws_a_id)
                visible_a = list(s.scalars(select(SavedQuery)).all())
                assert [item.id for item in visible_a] == [sq_a_id]

                assert s.scalar(select(SavedQuery).where(SavedQuery.id == sq_b_id)) is None

                del_res = s.execute(delete(SavedQuery).where(SavedQuery.id == sq_b_id))
                assert del_res.rowcount == 0
                s.commit()

                # Cross-workspace insert under Workspace A context must be denied by WITH CHECK.
                with pytest.raises(DBAPIError) as cross_err:
                    s.add(
                        QueryRun(
                            workspace_id=ws_b_id,
                            connection_id=conn_b_id,
                            raw_sql="SELECT 1",
                            status="queued",
                        )
                    )
                    s.commit()
                assert isinstance(cross_err.value.orig, psycopg.errors.InsufficientPrivilege)
                s.rollback()

            # 5. Reused pool connection switched to Workspace B sees ONLY Workspace B.
            with SessionFactory() as s:
                set_sync_workspace_context(s, ws_b_id)
                visible_b = list(s.scalars(select(SavedQuery)).all())
                assert [item.id for item in visible_b] == [sq_b_id]

            # 6. Subsequent fresh session without workspace context has ZERO GUC leakage.
            with SessionFactory() as s:
                leaked_after = s.execute(
                    text("SELECT NULLIF(current_setting('app.current_workspace_id', true), '')")
                ).scalar()
                assert leaked_after is None
                assert list(s.scalars(select(SavedQuery)).all()) == []
        finally:
            # Clean up test user & workspaces cleanly via owner connection.
            owner_engine = create_engine(settings.app_database_url)
            try:
                with Session(owner_engine) as cleanup:
                    cleanup.execute(delete(Workspace).where(Workspace.id.in_([ws_a_id, ws_b_id])))
                    cleanup.execute(delete(User).where(User.id == user_id))
                    cleanup.commit()
            finally:
                owner_engine.dispose()
