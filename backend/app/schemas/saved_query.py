"""Pydantic v2 schemas for Saved Queries CRUD endpoints."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class SavedQueryCreateRequest(BaseModel):
    """Payload to create a workspace-scoped saved SQL query."""

    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    sql_text: str = Field(min_length=1, max_length=50000)
    connection_id: uuid.UUID | None = None
    tags: list[str] = Field(default_factory=list, max_length=20)


class SavedQueryUpdateRequest(BaseModel):
    """Partial update payload for an existing saved query."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    sql_text: str | None = Field(default=None, min_length=1, max_length=50000)
    connection_id: uuid.UUID | None = None
    tags: list[str] | None = Field(default=None, max_length=20)


class SavedQueryItemResponse(BaseModel):
    """Serialized saved query entry returned by CRUD APIs."""

    id: uuid.UUID
    workspace_id: uuid.UUID
    connection_id: uuid.UUID | None = None
    title: str
    description: str | None = None
    sql_text: str
    sql_fingerprint: str | None = None
    tags: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class SavedQueryListResponse(BaseModel):
    """Paginated saved queries list isolated to a workspace."""

    workspace_id: uuid.UUID
    items: list[SavedQueryItemResponse]
    total_count: int
    page: int
    page_size: int
    total_pages: int
