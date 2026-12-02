"""Unit tests for Stage 3 runtime DB role config and SQLAlchemy transaction RLS hooks."""

import uuid
from unittest.mock import MagicMock

from app.core.config import Settings
from app.core.database import (
    _set_workspace_rls_on_begin,
    set_sync_workspace_context,
)


def test_runtime_database_url_prefers_restricted_role() -> None:
    settings = Settings(
        app_db_host="app-postgres",
        app_db_port=5432,
        app_db_name="querylens_app",
        app_db_user="querylens",
        app_db_password="owner-password",
        app_runtime_db_user="querylens_runtime",
        app_runtime_db_password="runtime-password",
    )
    assert settings.uses_restricted_runtime_role is True
    assert "querylens_runtime:runtime-password@" in settings.app_runtime_database_url
    assert "querylens:owner-password@" in settings.app_database_url


def test_after_begin_listener_applies_local_workspace_guc() -> None:
    ws_id = uuid.uuid4()
    session = MagicMock()
    session.info = {}
    set_sync_workspace_context(session, ws_id)
    assert session.info["workspace_id"] == str(ws_id)

    conn = MagicMock()
    _set_workspace_rls_on_begin(session, object(), conn)
    conn.execute.assert_called_once()
    stmt, params = conn.execute.call_args.args
    assert "set_config('app.current_workspace_id'" in str(stmt)
    assert ", true)" in str(stmt)
    assert params == {"ws_id": str(ws_id)}

    # When session.info has no workspace_id, after_begin must NOT set any workspace GUC.
    clean_session = MagicMock()
    clean_session.info = {}
    clean_conn = MagicMock()
    _set_workspace_rls_on_begin(clean_session, object(), clean_conn)
    clean_conn.execute.assert_not_called()
