"""ORM model registry ensuring Alembic discovers all Application DB tables."""

from app.models.auth import RefreshToken
from app.models.base import Base
from app.models.benchmark import BenchmarkRun
from app.models.connection import DBConnection
from app.models.query_plan import QueryPlan
from app.models.query_run import QueryRun
from app.models.recommendation import Recommendation
from app.models.saved_query import SavedQuery
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember

__all__ = [
    "Base",
    "BenchmarkRun",
    "DBConnection",
    "QueryPlan",
    "QueryRun",
    "Recommendation",
    "RefreshToken",
    "SavedQuery",
    "User",
    "Workspace",
    "WorkspaceMember",
]
