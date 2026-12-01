# QueryLens Database Design

## Overview

QueryLens maintains two completely isolated PostgreSQL databases:

1. **Application Database (`querylens_app`)**: Managed via SQLAlchemy 2.x + Alembic (`backend/alembic/`). Stores platform state, tenancy boundaries, encrypted connection metadata, query history, execution plans, recommendations, and benchmarks.
2. **Controlled Demo Target Database (`querylens_demo`)**: Managed via SQL DDL & seed scripts (`database/schema/`, `database/seeds/`). Contains realistic relational datasets against which user queries are parsed and analyzed using `EXPLAIN`.

---

## Entity Relationship Diagram (Application DB)

```mermaid
erDiagram
    users ||--o{ workspace_members : belongs_to
    workspaces ||--o{ workspace_members : has
    users ||--o{ workspaces : owns
    workspaces ||--o{ db_connections : owns
    workspaces ||--o{ query_runs : scopes
    db_connections ||--o{ query_runs : targets
    users ||--o{ query_runs : submits
    query_runs ||--o| query_plans : produces
    query_runs ||--o{ recommendations : generates
    workspaces ||--o{ saved_queries : stores
    db_connections ||--o{ saved_queries : defaults_to
    workspaces ||--o{ benchmark_runs : scopes
    query_runs ||--o{ benchmark_runs : baseline_or_optimized
```

---

## Tables

1. **`users`**: Platform accounts (`id` UUID PK, `email` unique, `full_name`, `hashed_password`, `is_active`, timestamps).
2. **`workspaces`**: Tenant isolation boundary (`id` UUID PK, `name`, `slug` unique, `owner_id` FK -> `users.id`, timestamps).
3. **`workspace_members`**: Many-to-many membership (`id` UUID PK, `workspace_id`, `user_id`, `role`, unique `(workspace_id, user_id)`).
4. **`db_connections`**: Target database descriptors (`id` UUID PK, `workspace_id`, `name`, `engine`, `host`, `port`, `database_name`, `username`, `encrypted_password`, `ssl_mode`, `is_demo`, `allow_explain_analyze`, `is_active`, `last_tested_at`, `last_test_status`, unique `(workspace_id, name)`). Passwords are encrypted at the application layer with a configurable symmetric key (Fernet / AES-128-CBC + HMAC-SHA256) before persistence.
5. **`query_runs`**: Execution & lifecycle state for each submitted SQL analysis (`id` UUID PK, `workspace_id`, `connection_id`, `user_id`, `raw_sql`, `normalized_sql`, `sql_fingerprint`, `statement_type`, `explain_mode`, `status`, `celery_task_id`, `idempotency_key`, `planning_time_ms`, `execution_time_ms`, `total_cost`, `actual_rows`, `shared_hit_blocks`, `shared_read_blocks`, `error_message`, `started_at`, `completed_at`, timestamps).
6. **`query_plans`**: 1-to-1 execution plan payloads (`id` UUID PK, `workspace_id`, `query_run_id` unique FK, `raw_plan_json` JSONB, `normalized_tree_json` JSONB, summary flags `node_count`, `max_depth`, `has_seq_scan`, `has_index_scan`, `has_nested_loop`, `has_sort`).
7. **`recommendations`**: Evidence-backed rule findings (`id` UUID PK, `workspace_id`, `query_run_id`, `rule_id`, `category`, `severity`, `title`, `explanation`, `evidence_json` JSONB, `suggested_optimization`, `trade_offs`, `confidence`).
8. **`saved_queries`**: Reusable named SQL snippets (`id` UUID PK, `workspace_id`, `connection_id`, `created_by`, `title`, `description`, `sql_text`, `sql_fingerprint`, `tags` JSONB).
9. **`benchmark_runs`**: Before/after query performance comparisons (`id` UUID PK, `workspace_id`, `connection_id`, `baseline_query_run_id`, `optimized_query_run_id`, `name`, `notes`, `status`, `baseline_metrics_json` JSONB, `optimized_metrics_json` JSONB, `delta_summary_json` JSONB, `created_by`).

---

## Indexing Strategy & Rationale

| Table | Index | Columns | Rationale |
|---|---|---|---|
| `users` | `ix_users_email` | `(email)` UNIQUE | O(log N) login lookup and uniqueness enforcement. |
| `workspaces` | `ix_workspaces_slug` | `(slug)` UNIQUE | Direct URL slug resolution and uniqueness. |
| `workspace_members` | `ix_workspace_members_user_workspace` | `(user_id, workspace_id)` | Fast lookup of all workspaces a user can access on auth/list endpoints. |
| `db_connections` | `ix_db_connections_workspace_active` | `(workspace_id, is_active)` | Lists active connections inside a workspace without scanning inactive entries. |
| `query_runs` | `ix_query_runs_workspace_created` | `(workspace_id, created_at DESC)` | Primary query history pagination ordered newest-first per workspace. |
| `query_runs` | `ix_query_runs_workspace_fp_created` | `(workspace_id, sql_fingerprint, created_at DESC)` | Groups repeated executions of structurally identical queries and feeds sliding-window spike detection. |
| `query_runs` | `ix_query_runs_workspace_exec_time` | `(workspace_id, execution_time_ms DESC)` | Supports Top-K slowest query queries and dashboard summaries without full-table sorts. |
| `query_runs` | `ix_query_runs_connection_status` | `(connection_id, status)` | Enables fast tracking of queued/running/failed jobs per connection. |
| `query_plans` | `ix_query_plans_raw_plan_gin` | `GIN (raw_plan_json)` | Enables containment queries (`@>`) over JSONB execution-plan nodes if filtering by operator properties. |
| `recommendations` | `ix_recommendations_run_severity` | `(query_run_id, severity)` | Fetches recommendations for a query run sorted/filtered by severity. |
| `recommendations` | `ix_recommendations_workspace_rule` | `(workspace_id, rule_id, created_at DESC)` | Powers workspace-level optimization opportunity summaries by rule category. |
| `saved_queries` | `ix_saved_queries_workspace_created` | `(workspace_id, created_at DESC)` | Fast listing of saved queries per workspace. |
| `benchmark_runs` | `ix_benchmark_runs_workspace_created` | `(workspace_id, created_at DESC)` | Paginated benchmark history per workspace. |

---

## Row-Level Security (RLS) Design

Every workspace-scoped table (`db_connections`, `query_runs`, `query_plans`, `recommendations`, `saved_queries`, `benchmark_runs`) carries a `workspace_id` column and has PostgreSQL Row-Level Security enabled in the Alembic schema migration:

- Policies check `workspace_id = NULLIF(current_setting('app.current_workspace_id', true), '')::uuid`.
- Application service layers enforce authorization via RBAC (`workspace_members`) AND set `SET LOCAL app.current_workspace_id = :workspace_id` within scoped transactions when operating under a non-superuser application role.
- Keeping `workspace_id` directly on `query_plans` and `recommendations` eliminates cross-table join lookups inside RLS predicates, preserving single-table index scans.
