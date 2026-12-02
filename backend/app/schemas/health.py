"""Health and readiness probe schemas."""

from typing import Literal

from pydantic import BaseModel, Field


class LivenessResponse(BaseModel):
    """Lightweight liveness check payload."""

    status: Literal["ok"]
    service: str
    version: str
    environment: str


class DependencyCheck(BaseModel):
    """Status and round-trip latency of a single downstream dependency."""

    status: Literal["up", "down", "disabled"]
    latency_ms: float = Field(ge=0.0)
    detail: str | None = None


class ReadinessChecks(BaseModel):
    """Readiness status across control-plane DB, demo target DB, and Redis."""

    app_db: DependencyCheck
    demo_db: DependencyCheck
    redis: DependencyCheck


class ReadinessResponse(BaseModel):
    """Aggregate readiness response returned by /api/v1/health/ready."""

    status: Literal["ready", "degraded"]
    service: str
    version: str
    checks: ReadinessChecks
