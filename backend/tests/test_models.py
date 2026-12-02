"""Unit tests verifying ORM metadata completeness, constraints, and indexes."""

from app.models import Base


def test_all_nine_core_tables_registered() -> None:
    expected_tables = {
        "users",
        "workspaces",
        "workspace_members",
        "refresh_tokens",
        "db_connections",
        "query_runs",
        "query_plans",
        "recommendations",
        "saved_queries",
        "benchmark_runs",
    }
    assert set(Base.metadata.tables.keys()) == expected_tables


def test_query_runs_composite_indexes_present() -> None:
    query_runs = Base.metadata.tables["query_runs"]
    index_names = {idx.name for idx in query_runs.indexes}
    assert {
        "ix_query_runs_workspace_created",
        "ix_query_runs_workspace_fp_created",
        "ix_query_runs_workspace_exec_time",
        "ix_query_runs_connection_status",
    }.issubset(index_names)


def test_query_plans_uses_gin_index_on_raw_plan() -> None:
    query_plans = Base.metadata.tables["query_plans"]
    gin_indexes = [idx for idx in query_plans.indexes if idx.name == "ix_query_plans_raw_plan_gin"]
    assert len(gin_indexes) == 1
    assert gin_indexes[0].dialect_options["postgresql"]["using"] == "gin"
