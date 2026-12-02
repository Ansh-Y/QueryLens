"""Aggregated v1 API router."""

from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.benchmarks import router as benchmarks_router
from app.api.v1.connections import router as connections_router
from app.api.v1.health import router as health_router
from app.api.v1.queries import router as queries_router
from app.api.v1.saved_queries import router as saved_queries_router
from app.api.v1.workspaces import router as workspaces_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(auth_router)
api_v1_router.include_router(workspaces_router)
api_v1_router.include_router(connections_router)
api_v1_router.include_router(queries_router)
api_v1_router.include_router(saved_queries_router)
api_v1_router.include_router(benchmarks_router)
