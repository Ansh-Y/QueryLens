"""Pydantic schemas for authentication, session refresh, and user profile endpoints."""

import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.core.security import validate_password_strength


class WorkspaceMembershipSummary(BaseModel):
    """Lightweight workspace membership summary returned with authenticated user profiles."""

    workspace_id: uuid.UUID
    name: str
    slug: str
    role: Literal["owner", "admin", "member", "viewer"]


class UserRegisterRequest(BaseModel):
    """Registration payload enforcing normalized email, display name, and password strength."""

    email: EmailStr
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=10, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str) -> str:
        cleaned = re.sub(r"\s+", " ", value).strip()
        if len(cleaned) < 2:
            raise ValueError("Full name must be at least 2 characters long.")
        return cleaned

    @field_validator("password")
    @classmethod
    def check_password_complexity(cls, value: str, info: object) -> str:
        email = None
        data = getattr(info, "data", None)
        if isinstance(data, dict):
            raw_email = data.get("email")
            if isinstance(raw_email, str):
                email = raw_email
        failures = validate_password_strength(value, min_length=10, email=email)
        if failures:
            raise ValueError(" ".join(failures))
        return value


class UserLoginRequest(BaseModel):
    """Login credentials payload."""

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        if isinstance(value, str):
            return value.strip().lower()
        return value


class RefreshTokenRequest(BaseModel):
    """Optional JSON body fallback when HttpOnly refresh cookie is not used by API clients."""

    refresh_token: str | None = Field(default=None, min_length=16, max_length=512)


class UserProfileResponse(BaseModel):
    """Authenticated user profile excluding credential hashes or internal tokens."""

    id: uuid.UUID
    email: str
    full_name: str
    is_active: bool
    created_at: datetime
    default_workspace_id: uuid.UUID | None = None
    workspaces: list[WorkspaceMembershipSummary] = Field(default_factory=list)


class AuthTokenResponse(BaseModel):
    """Short-lived access token response; refresh token is transmitted via HttpOnly cookie."""

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    active_workspace_id: uuid.UUID | None = None
    user: UserProfileResponse


class LogoutResponse(BaseModel):
    """Logout acknowledgement response."""

    status: Literal["logged_out"] = "logged_out"
