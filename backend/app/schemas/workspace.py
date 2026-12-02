"""Pydantic schemas for workspace CRUD and RBAC member management endpoints."""

import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

WorkspaceRoleLiteral = Literal["owner", "admin", "member", "viewer"]


def _normalize_role_input(value: object) -> object:
    if isinstance(value, str):
        return value.strip().lower()
    return value


class WorkspaceCreateRequest(BaseModel):
    """Create workspace payload."""

    name: str = Field(min_length=2, max_length=120)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = re.sub(r"\s+", " ", value).strip()
        if len(cleaned) < 2:
            raise ValueError("Workspace name must be at least 2 characters.")
        return cleaned


class WorkspaceUpdateRequest(BaseModel):
    """Partial update payload for workspace metadata."""

    name: str = Field(min_length=2, max_length=120)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = re.sub(r"\s+", " ", value).strip()
        if len(cleaned) < 2:
            raise ValueError("Workspace name must be at least 2 characters.")
        return cleaned


class WorkspaceItemResponse(BaseModel):
    """Workspace detail and caller role summary."""

    id: uuid.UUID
    name: str
    slug: str
    owner_id: uuid.UUID
    role: WorkspaceRoleLiteral
    member_count: int
    created_at: datetime
    updated_at: datetime


class WorkspaceListResponse(BaseModel):
    """List of workspaces accessible to the authenticated user."""

    items: list[WorkspaceItemResponse]
    total_count: int


class WorkspaceMemberInviteRequest(BaseModel):
    """Add an existing registered user to a workspace with an RBAC role."""

    email: EmailStr
    role: WorkspaceRoleLiteral = "member"

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, value: str) -> str:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("role", mode="before")
    @classmethod
    def clean_role(cls, value: object) -> object:
        return _normalize_role_input(value)


class WorkspaceMemberRoleUpdateRequest(BaseModel):
    """Update an existing workspace member's RBAC role."""

    role: WorkspaceRoleLiteral

    @field_validator("role", mode="before")
    @classmethod
    def clean_role(cls, value: object) -> object:
        return _normalize_role_input(value)


class WorkspaceMemberResponse(BaseModel):
    """Workspace membership view without exposing user credential hashes."""

    id: uuid.UUID
    workspace_id: uuid.UUID
    user_id: uuid.UUID
    email: str
    full_name: str
    role: WorkspaceRoleLiteral
    joined_at: datetime


class WorkspaceMemberListResponse(BaseModel):
    """Member directory for a single workspace."""

    workspace_id: uuid.UUID
    items: list[WorkspaceMemberResponse]
    total_count: int


class DemoSeedResponse(BaseModel):
    """Summary of curated PostgreSQL demo scenarios seeded into a workspace."""

    workspace_id: uuid.UUID
    seeded_runs: int
    seeded_recommendations: int
    seeded_saved_queries: int
    seeded_benchmarks: int
