"""Pydantic v2 schemas for allowlisted database connections."""

import uuid

from pydantic import BaseModel


class ConnectionSummaryResponse(BaseModel):
    """Public target connection metadata exposed to clients (credentials excluded)."""

    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    engine: str
    host: str
    port: int
    database_name: str
    is_demo: bool
    allow_explain_analyze: bool
    is_active: bool
