"""Service layer for Saved Queries validation, authorization, CRUD, and cache invalidation."""

import math
import uuid
from dataclasses import asdict

from analyzer.parser.fingerprint import FingerprintError, fingerprint_sql
from analyzer.parser.sql_parser import validate_sql
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.connection import DBConnection
from app.models.saved_query import SavedQuery
from app.repositories.connection_repo import DEFAULT_DEMO_USER_ID, DEFAULT_DEMO_WORKSPACE_ID
from app.repositories.saved_query_repo import (
    create_saved_query,
    delete_saved_query,
    get_saved_query_by_id,
    list_saved_queries,
)
from app.schemas.saved_query import (
    SavedQueryCreateRequest,
    SavedQueryItemResponse,
    SavedQueryListResponse,
    SavedQueryUpdateRequest,
)
from app.services.autocomplete_service import invalidate_autocomplete_cache


def _to_item_response(item: SavedQuery) -> SavedQueryItemResponse:
    return SavedQueryItemResponse(
        id=item.id,
        workspace_id=item.workspace_id,
        connection_id=item.connection_id,
        title=item.title,
        description=item.description,
        sql_text=item.sql_text,
        sql_fingerprint=item.sql_fingerprint,
        tags=list(item.tags or []),
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _enforce_workspace_owner(item: SavedQuery, workspace_id: uuid.UUID | None) -> None:
    authorized = workspace_id or DEFAULT_DEMO_WORKSPACE_ID
    if item.workspace_id != authorized:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: saved query does not belong to the active workspace.",
        )


def _validate_and_fingerprint_sql(sql_text: str, settings: Settings) -> tuple[str, str | None]:
    validation = validate_sql(sql_text, max_length=settings.max_sql_length)
    if not validation.is_valid:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "message": "Saved query SQL must be a valid single read-only SELECT statement.",
                "errors": [asdict(err) for err in validation.errors],
            },
        )
    fp_digest: str | None = None
    try:
        fp_digest = fingerprint_sql(sql_text).fingerprint
    except FingerprintError:
        fp_digest = None
    return validation.normalized_sql or sql_text, fp_digest


async def _verify_workspace_connection(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    connection_id: uuid.UUID | None,
) -> None:
    if connection_id is None:
        return
    conn = (
        await session.scalars(select(DBConnection).where(DBConnection.id == connection_id))
    ).first()
    if conn is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Referenced database connection not found.",
        )
    if conn.workspace_id != workspace_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: connection belongs to another workspace.",
        )


def _clean_tags(raw_tags: list[str] | None) -> list[str]:
    if not raw_tags:
        return []
    cleaned: list[str] = []
    for tag in raw_tags:
        norm = tag.strip().lower()[:40]
        if norm and norm not in cleaned:
            cleaned.append(norm)
    return cleaned


async def list_workspace_saved_queries(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID | None = None,
    search: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> SavedQueryListResponse:
    """List workspace saved queries with search and pagination."""
    authorized = workspace_id or DEFAULT_DEMO_WORKSPACE_ID
    items, total = await list_saved_queries(
        session,
        workspace_id=authorized,
        search=search,
        page=page,
        page_size=page_size,
    )
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    return SavedQueryListResponse(
        workspace_id=authorized,
        items=[_to_item_response(item) for item in items],
        total_count=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


async def create_workspace_saved_query(
    session: AsyncSession,
    settings: Settings,
    payload: SavedQueryCreateRequest,
    *,
    workspace_id: uuid.UUID | None = None,
) -> SavedQueryItemResponse:
    """Validate SQL, verify workspace ownership, and create a SavedQuery."""
    authorized = workspace_id or DEFAULT_DEMO_WORKSPACE_ID
    await _verify_workspace_connection(session, authorized, payload.connection_id)
    _, fp_digest = _validate_and_fingerprint_sql(payload.sql_text, settings)

    created = await create_saved_query(
        session,
        workspace_id=authorized,
        connection_id=payload.connection_id,
        created_by=DEFAULT_DEMO_USER_ID if authorized == DEFAULT_DEMO_WORKSPACE_ID else None,
        title=payload.title,
        description=payload.description,
        sql_text=payload.sql_text,
        sql_fingerprint=fp_digest,
        tags=_clean_tags(payload.tags),
    )
    invalidate_autocomplete_cache(authorized)
    return _to_item_response(created)


async def get_workspace_saved_query(
    session: AsyncSession,
    saved_query_id: uuid.UUID,
    *,
    workspace_id: uuid.UUID | None = None,
) -> SavedQueryItemResponse:
    """Fetch a single saved query verifying workspace ownership."""
    item = await get_saved_query_by_id(session, saved_query_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Saved query not found.")
    _enforce_workspace_owner(item, workspace_id)
    return _to_item_response(item)


async def update_workspace_saved_query(
    session: AsyncSession,
    settings: Settings,
    saved_query_id: uuid.UUID,
    payload: SavedQueryUpdateRequest,
    *,
    workspace_id: uuid.UUID | None = None,
) -> SavedQueryItemResponse:
    """Partially update an existing saved query and recompute SQL fingerprint when edited."""
    item = await get_saved_query_by_id(session, saved_query_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Saved query not found.")
    _enforce_workspace_owner(item, workspace_id)

    authorized = workspace_id or DEFAULT_DEMO_WORKSPACE_ID
    if payload.connection_id is not None:
        await _verify_workspace_connection(session, authorized, payload.connection_id)
        item.connection_id = payload.connection_id
    if payload.title is not None:
        item.title = payload.title.strip()
    if payload.description is not None:
        item.description = payload.description.strip() or None
    if payload.sql_text is not None:
        _, fp_digest = _validate_and_fingerprint_sql(payload.sql_text, settings)
        item.sql_text = payload.sql_text
        item.sql_fingerprint = fp_digest
    if payload.tags is not None:
        item.tags = _clean_tags(payload.tags)

    await session.commit()
    await session.refresh(item)
    invalidate_autocomplete_cache(authorized)
    return _to_item_response(item)


async def delete_workspace_saved_query(
    session: AsyncSession,
    saved_query_id: uuid.UUID,
    *,
    workspace_id: uuid.UUID | None = None,
) -> None:
    """Delete a saved query belonging to the active workspace."""
    item = await get_saved_query_by_id(session, saved_query_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Saved query not found.")
    _enforce_workspace_owner(item, workspace_id)
    await delete_saved_query(session, item)
    invalidate_autocomplete_cache(item.workspace_id)
