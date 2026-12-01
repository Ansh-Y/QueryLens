"""Initial QueryLens Application DB schema with indexes and PostgreSQL RLS policies.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0001_initial_schema"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_RLS_TABLES = (
    "db_connections",
    "query_runs",
    "query_plans",
    "recommendations",
    "saved_queries",
    "benchmark_runs",
)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto;")

    op.create_table(
        "users",
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("full_name", sa.String(length=255), nullable=False),
        sa.Column("hashed_password", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
    )
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)

    op.create_table(
        "workspaces",
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            ["users.id"],
            name=op.f("fk_workspaces_owner_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspaces")),
    )
    op.create_index(op.f("ix_workspaces_slug"), "workspaces", ["slug"], unique=True)

    op.create_table(
        "workspace_members",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_workspace_members_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_workspace_members_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspace_members")),
        sa.UniqueConstraint(
            "workspace_id",
            "user_id",
            name="uq_workspace_members_workspace_user",
        ),
    )
    op.create_index(
        "ix_workspace_members_user_workspace",
        "workspace_members",
        ["user_id", "workspace_id"],
        unique=False,
    )

    op.create_table(
        "db_connections",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("engine", sa.String(length=32), nullable=False),
        sa.Column("host", sa.String(length=255), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("database_name", sa.String(length=120), nullable=False),
        sa.Column("username", sa.String(length=120), nullable=False),
        sa.Column("encrypted_password", sa.Text(), nullable=False),
        sa.Column("ssl_mode", sa.String(length=32), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("allow_explain_analyze", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("last_tested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_test_status", sa.String(length=32), nullable=True),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_db_connections_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_db_connections")),
        sa.UniqueConstraint("workspace_id", "name", name="uq_db_connections_workspace_name"),
    )
    op.create_index(
        "ix_db_connections_workspace_active",
        "db_connections",
        ["workspace_id", "is_active"],
        unique=False,
    )

    op.create_table(
        "query_runs",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("connection_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("raw_sql", sa.Text(), nullable=False),
        sa.Column("normalized_sql", sa.Text(), nullable=True),
        sa.Column("sql_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("statement_type", sa.String(length=32), nullable=False),
        sa.Column("explain_mode", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("celery_task_id", sa.String(length=255), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("planning_time_ms", sa.Float(), nullable=True),
        sa.Column("execution_time_ms", sa.Float(), nullable=True),
        sa.Column("total_cost", sa.Float(), nullable=True),
        sa.Column("actual_rows", sa.BigInteger(), nullable=True),
        sa.Column("shared_hit_blocks", sa.BigInteger(), nullable=True),
        sa.Column("shared_read_blocks", sa.BigInteger(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["db_connections.id"],
            name=op.f("fk_query_runs_connection_id_db_connections"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_query_runs_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_query_runs_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_query_runs")),
        sa.UniqueConstraint(
            "workspace_id",
            "idempotency_key",
            name="uq_query_runs_workspace_idempotency",
        ),
    )
    op.create_index(
        op.f("ix_query_runs_celery_task_id"),
        "query_runs",
        ["celery_task_id"],
        unique=False,
    )
    op.create_index(
        "ix_query_runs_connection_status",
        "query_runs",
        ["connection_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_query_runs_workspace_created",
        "query_runs",
        ["workspace_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_query_runs_workspace_exec_time",
        "query_runs",
        ["workspace_id", "execution_time_ms"],
        unique=False,
    )
    op.create_index(
        "ix_query_runs_workspace_fp_created",
        "query_runs",
        ["workspace_id", "sql_fingerprint", "created_at"],
        unique=False,
    )

    op.create_table(
        "query_plans",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("query_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("raw_plan_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("normalized_tree_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("node_count", sa.Integer(), nullable=False),
        sa.Column("max_depth", sa.Integer(), nullable=False),
        sa.Column("has_seq_scan", sa.Boolean(), nullable=False),
        sa.Column("has_index_scan", sa.Boolean(), nullable=False),
        sa.Column("has_nested_loop", sa.Boolean(), nullable=False),
        sa.Column("has_sort", sa.Boolean(), nullable=False),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["query_run_id"],
            ["query_runs.id"],
            name=op.f("fk_query_plans_query_run_id_query_runs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_query_plans_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_query_plans")),
        sa.UniqueConstraint("query_run_id", name=op.f("uq_query_plans_query_run_id")),
    )
    op.create_index(
        "ix_query_plans_raw_plan_gin",
        "query_plans",
        ["raw_plan_json"],
        unique=False,
        postgresql_using="gin",
    )
    op.create_index(
        "ix_query_plans_workspace_run",
        "query_plans",
        ["workspace_id", "query_run_id"],
        unique=False,
    )

    op.create_table(
        "recommendations",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("query_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("rule_id", sa.String(length=32), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("evidence_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("suggested_optimization", sa.Text(), nullable=False),
        sa.Column("trade_offs", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["query_run_id"],
            ["query_runs.id"],
            name=op.f("fk_recommendations_query_run_id_query_runs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_recommendations_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recommendations")),
    )
    op.create_index(
        "ix_recommendations_run_severity",
        "recommendations",
        ["query_run_id", "severity"],
        unique=False,
    )
    op.create_index(
        "ix_recommendations_workspace_rule",
        "recommendations",
        ["workspace_id", "rule_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "saved_queries",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("connection_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("sql_text", sa.Text(), nullable=False),
        sa.Column("sql_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("tags", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["db_connections.id"],
            name=op.f("fk_saved_queries_connection_id_db_connections"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_saved_queries_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_saved_queries_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_saved_queries")),
    )
    op.create_index(
        "ix_saved_queries_workspace_created",
        "saved_queries",
        ["workspace_id", "created_at"],
        unique=False,
    )

    op.create_table(
        "benchmark_runs",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("connection_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("baseline_query_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("optimized_query_run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("baseline_metrics_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("optimized_metrics_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("delta_summary_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["baseline_query_run_id"],
            ["query_runs.id"],
            name=op.f("fk_benchmark_runs_baseline_query_run_id_query_runs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["db_connections.id"],
            name=op.f("fk_benchmark_runs_connection_id_db_connections"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_benchmark_runs_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["optimized_query_run_id"],
            ["query_runs.id"],
            name=op.f("fk_benchmark_runs_optimized_query_run_id_query_runs"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_benchmark_runs_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_benchmark_runs")),
    )
    op.create_index(
        "ix_benchmark_runs_baseline_run",
        "benchmark_runs",
        ["baseline_query_run_id"],
        unique=False,
    )
    op.create_index(
        "ix_benchmark_runs_optimized_run",
        "benchmark_runs",
        ["optimized_query_run_id"],
        unique=False,
    )
    op.create_index(
        "ix_benchmark_runs_workspace_created",
        "benchmark_runs",
        ["workspace_id", "created_at"],
        unique=False,
    )

    for table in _RLS_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        op.execute(
            f"""
            CREATE POLICY workspace_isolation_{table} ON {table}
                USING (
                    workspace_id = NULLIF(
                        current_setting('app.current_workspace_id', true), ''
                    )::uuid
                )
                WITH CHECK (
                    workspace_id = NULLIF(
                        current_setting('app.current_workspace_id', true), ''
                    )::uuid
                );
            """
        )


def downgrade() -> None:
    for table in _RLS_TABLES:
        op.execute(f"DROP POLICY IF EXISTS workspace_isolation_{table} ON {table};")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")

    op.drop_index("ix_benchmark_runs_workspace_created", table_name="benchmark_runs")
    op.drop_index("ix_benchmark_runs_optimized_run", table_name="benchmark_runs")
    op.drop_index("ix_benchmark_runs_baseline_run", table_name="benchmark_runs")
    op.drop_table("benchmark_runs")

    op.drop_index("ix_saved_queries_workspace_created", table_name="saved_queries")
    op.drop_table("saved_queries")

    op.drop_index("ix_recommendations_workspace_rule", table_name="recommendations")
    op.drop_index("ix_recommendations_run_severity", table_name="recommendations")
    op.drop_table("recommendations")

    op.drop_index("ix_query_plans_workspace_run", table_name="query_plans")
    op.drop_index(
        "ix_query_plans_raw_plan_gin",
        table_name="query_plans",
        postgresql_using="gin",
    )
    op.drop_table("query_plans")

    op.drop_index("ix_query_runs_workspace_fp_created", table_name="query_runs")
    op.drop_index("ix_query_runs_workspace_exec_time", table_name="query_runs")
    op.drop_index("ix_query_runs_workspace_created", table_name="query_runs")
    op.drop_index("ix_query_runs_connection_status", table_name="query_runs")
    op.drop_index(op.f("ix_query_runs_celery_task_id"), table_name="query_runs")
    op.drop_table("query_runs")

    op.drop_index("ix_db_connections_workspace_active", table_name="db_connections")
    op.drop_table("db_connections")

    op.drop_index("ix_workspace_members_user_workspace", table_name="workspace_members")
    op.drop_table("workspace_members")

    op.drop_index(op.f("ix_workspaces_slug"), table_name="workspaces")
    op.drop_table("workspaces")

    op.drop_index(op.f("ix_users_email"), table_name="users")
    op.drop_table("users")
