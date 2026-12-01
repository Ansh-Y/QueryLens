"""Aggregated v1 API router."""

from fastapi import APIRouter

from app.api.v1.connections import router as connections_router
from app.api.v1.health import router as health_router
from app.api.v1.queries import router as queries_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(connections_router)
api_v1_router.include_router(queries_router)
