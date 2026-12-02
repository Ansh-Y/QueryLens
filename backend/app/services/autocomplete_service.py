"""Workspace-isolated SQL autocomplete service powered by SQLAutocompleteTrie and LRUCache."""

import logging
import time
import uuid

import psycopg
from analyzer.algorithms import LRUCache, SQLAutocompleteTrie
from analyzer.algorithms.trie import SuggestionKind
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import CredentialCipher, CredentialEncryptionError
from app.models.connection import DBConnection
from app.models.saved_query import SavedQuery
from app.repositories.connection_repo import DEFAULT_DEMO_WORKSPACE_ID
from app.schemas.query import AutocompleteSuggestionSchema, SQLAutocompleteResponse

logger = logging.getLogger(__name__)

_SCHEMA_CACHE_TTL_SECONDS = 120.0
# Bounded O(1) L1 cache storing (fetched_epoch, list[(token, kind, detail, weight)]) per workspace.
_WORKSPACE_OBJECT_CACHE: LRUCache[
    str, dict[str, tuple[float, list[tuple[str, SuggestionKind, str | None, int]]]]
] = LRUCache(capacity=64)


def invalidate_autocomplete_cache(workspace_id: uuid.UUID) -> None:
    """Evict cached schema and saved-query entries for a workspace."""
    _WORKSPACE_OBJECT_CACHE.delete(str(workspace_id))


async def _introspect_workspace_schema_objects(
    connection: DBConnection,
    settings: Settings,
) -> list[tuple[str, SuggestionKind, str | None, int]]:
    """Read safe public schema tables and columns from an allowlisted active demo DB."""
    if connection.host.lower() not in settings.allowed_target_hosts_set:
        return []
    if connection.username != settings.demo_db_readonly_user:
        return []

    cipher = CredentialCipher(settings.credential_encryption_key)
    password = cipher.decrypt(connection.encrypted_password)

    entries: list[tuple[str, SuggestionKind, str | None, int]] = []
    seen_tables: set[str] = set()
    seen_columns: set[str] = set()

    async with (
        await psycopg.AsyncConnection.connect(
            host=connection.host,
            port=connection.port,
            dbname=connection.database_name,
            user=connection.username,
            password=password,
            sslmode=connection.ssl_mode,
            connect_timeout=2,
            autocommit=False,
        ) as target_conn,
        target_conn.transaction(),
        target_conn.cursor() as cursor,
    ):
        await cursor.execute("SET LOCAL TRANSACTION READ ONLY")
        await cursor.execute("SELECT set_config('statement_timeout', '1500ms', true)")
        await cursor.execute(
            """
                SELECT table_name, column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = 'public'
                ORDER BY table_name, ordinal_position
                LIMIT 500
                """
        )
        rows = await cursor.fetchall()
        for table_name, column_name, data_type in rows:
            tbl = str(table_name)
            col = str(column_name)
            dtype = str(data_type)
            if tbl not in seen_tables:
                seen_tables.add(tbl)
                entries.append((tbl, "table", f"Table ({connection.database_name})", 90))
            if col not in seen_columns:
                seen_columns.add(col)
                entries.append((col, "column", f"{tbl}.{col} ({dtype})", 70))
            qualified = f"{tbl}.{col}"
            entries.append((qualified, "column", dtype, 65))

    return entries


async def _load_workspace_objects(
    session: AsyncSession,
    settings: Settings,
    workspace_id: uuid.UUID,
    connection_id: uuid.UUID | None,
) -> list[tuple[str, SuggestionKind, str | None, int]]:
    """Load and cache schema + saved-query tokens scoped strictly to `workspace_id`."""
    ws_key = str(workspace_id)
    conn_key = str(connection_id or "default")
    now = time.monotonic()
    ws_bucket = _WORKSPACE_OBJECT_CACHE.get(ws_key) or {}
    cached = ws_bucket.get(conn_key)
    if cached is not None:
        fetched_at, payload = cached
        if now - fetched_at < _SCHEMA_CACHE_TTL_SECONDS:
            return payload

    stmt = select(DBConnection).where(
        DBConnection.workspace_id == workspace_id,
        DBConnection.is_active.is_(True),
        DBConnection.is_demo.is_(True),
    )
    if connection_id is not None:
        stmt = stmt.where(DBConnection.id == connection_id)
    else:
        stmt = stmt.order_by(DBConnection.name.asc())

    conn = (await session.scalars(stmt)).first()
    if connection_id is not None and conn is None:
        # Check whether the connection belongs to another workspace to return 403.
        other = (
            await session.scalars(select(DBConnection).where(DBConnection.id == connection_id))
        ).first()
        if other is not None and other.workspace_id != workspace_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: connection does not belong to the active workspace.",
            )

    items: list[tuple[str, SuggestionKind, str | None, int]] = []
    if conn is not None:
        try:
            items.extend(await _introspect_workspace_schema_objects(conn, settings))
        except (psycopg.Error, CredentialEncryptionError, OSError) as exc:
            logger.debug(
                "Autocomplete target schema inspection degraded cleanly (%s)",
                type(exc).__name__,
            )

    saved_res = await session.scalars(
        select(SavedQuery)
        .where(SavedQuery.workspace_id == workspace_id)
        .order_by(SavedQuery.updated_at.desc())
        .limit(50)
    )
    for sq in saved_res.all():
        items.append((sq.title, "saved_query", "Saved Query", 60))

    ws_bucket = dict(ws_bucket)
    ws_bucket[conn_key] = (now, items)
    _WORKSPACE_OBJECT_CACHE.put(ws_key, ws_bucket)
    return items


async def get_autocomplete_suggestions(
    session: AsyncSession,
    settings: Settings,
    *,
    prefix: str,
    workspace_id: uuid.UUID | None = None,
    connection_id: uuid.UUID | None = None,
    limit: int = 15,
) -> SQLAutocompleteResponse:
    """Suggest SQL keywords, workspace tables, and columns matching `prefix` via Trie."""
    authorized_workspace = workspace_id or DEFAULT_DEMO_WORKSPACE_ID
    ws_str = str(authorized_workspace)

    trie = SQLAutocompleteTrie(include_default_keywords=True)
    objects = await _load_workspace_objects(session, settings, authorized_workspace, connection_id)
    for token, kind, detail, weight in objects:
        trie.insert(token, kind=kind, workspace_id=ws_str, detail=detail, weight=weight)

    matches = trie.suggest(prefix, workspace_id=ws_str, limit=limit)
    return SQLAutocompleteResponse(
        prefix=prefix,
        workspace_id=authorized_workspace,
        suggestions=[
            AutocompleteSuggestionSchema(token=m.token, kind=m.kind, detail=m.detail)
            for m in matches
        ],
    )
