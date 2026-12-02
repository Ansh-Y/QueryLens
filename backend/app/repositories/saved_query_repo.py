"""Data-access repository for workspace-scoped SavedQuery records."""

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.saved_query import SavedQuery


async def list_saved_queries(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    search: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[SavedQuery], int]:
    """Return paginated saved queries scoped strictly to `workspace_id`."""
    filters = [SavedQuery.workspace_id == workspace_id]
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        filters.append(
            or_(
                SavedQuery.title.ilike(pattern),
                SavedQuery.description.ilike(pattern),
                SavedQuery.sql_text.ilike(pattern),
            )
        )

    count_stmt = select(func.count(SavedQuery.id)).where(*filters)
    total_res = await session.execute(count_stmt)
    total_count = int(total_res.scalar() or 0)

    offset = (page - 1) * page_size
    stmt = (
        select(SavedQuery)
        .where(*filters)
        .order_by(SavedQuery.updated_at.desc(), SavedQuery.created_at.desc())
        .offset(offset)
        .limit(page_size)
    )
    items_res = await session.scalars(stmt)
    return list(items_res.all()), total_count


async def create_saved_query(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    connection_id: uuid.UUID | None,
    created_by: uuid.UUID | None,
    title: str,
    description: str | None,
    sql_text: str,
    sql_fingerprint: str | None,
    tags: list[str],
) -> SavedQuery:
    """Create and persist a SavedQuery row."""
    item = SavedQuery(
        workspace_id=workspace_id,
        connection_id=connection_id,
        created_by=created_by,
        title=title.strip(),
        description=description.strip() if description else None,
        sql_text=sql_text,
        sql_fingerprint=sql_fingerprint,
        tags=tags,
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)
    return item


async def get_saved_query_by_id(
    session: AsyncSession,
    saved_query_id: uuid.UUID,
) -> SavedQuery | None:
    """Fetch a SavedQuery by primary key UUID."""
    res = await session.scalars(select(SavedQuery).where(SavedQuery.id == saved_query_id))
    return res.first()


async def delete_saved_query(session: AsyncSession, saved_query: SavedQuery) -> None:
    """Delete a SavedQuery row cleanly."""
    await session.delete(saved_query)
    await session.commit()
