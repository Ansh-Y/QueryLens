"""Safe, idempotent demo workspace seeding with real PostgreSQL EXPLAIN artifacts."""

import asyncio
import uuid
from dataclasses import asdict
from datetime import UTC, datetime

import psycopg
from analyzer.execution_plan.plan_parser import PlanParseError, parse_explain_json
from analyzer.optimizer.recommendation_engine import RecommendationEngine
from analyzer.parser.fingerprint import FingerprintError, fingerprint_sql
from analyzer.parser.sql_parser import validate_sql
from fastapi import HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import set_async_workspace_context
from app.core.security import CredentialCipher, CredentialEncryptionError
from app.models.benchmark import BenchmarkRun
from app.models.connection import DBConnection
from app.models.query_plan import QueryPlan
from app.models.query_run import QueryRun
from app.models.recommendation import Recommendation
from app.models.saved_query import SavedQuery
from app.services.benchmark_service import _to_side_metrics, compute_benchmark_deltas
from app.services.cache_service import get_cache_service
from app.workers.tasks import _execute_demo_explain_json

DEMO_SCENARIOS: tuple[dict[str, str], ...] = (
    {
        "title": "Demo 1: Unindexed Filter + Top-N Sort (R1, R2)",
        "description": "Triggers sequential scan and expensive sort diagnostics on orders.",
        "sql": (
            "SELECT id, customer_id, total_cents, ordered_at "
            "FROM orders WHERE status = 'paid' ORDER BY total_cents DESC LIMIT 25;"
        ),
        "tag": "seq-scan",
    },
    {
        "title": "Demo 2: SELECT * With Large OFFSET Pagination (R7, R9)",
        "description": "Demonstrates wildcard projection overhead and deep offset pagination.",
        "sql": "SELECT * FROM orders ORDER BY id DESC OFFSET 5000 LIMIT 25;",
        "tag": "anti-pattern",
    },
    {
        "title": "Demo 3: Selective Index Lookup on Customer Email",
        "description": "Shows an optimized unique-index lookup avoiding full table scans.",
        "sql": (
            "SELECT id, email, full_name, tier "
            "FROM customers WHERE email = 'customer_42@example.com';"
        ),
        "tag": "indexed",
    },
)


async def _ensure_demo_connection(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    settings: Settings,
) -> DBConnection:
    existing = await session.scalar(
        select(DBConnection)
        .where(
            DBConnection.workspace_id == workspace_id,
            DBConnection.is_demo.is_(True),
            DBConnection.is_active.is_(True),
        )
        .limit(1)
    )
    if existing is not None:
        return existing

    demo_spec = settings.resolved_demo_connection
    if not demo_spec.password or not settings.credential_encryption_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Controlled demo database credentials are not configured.",
        )

    try:
        encrypted_pw = CredentialCipher(settings.credential_encryption_key).encrypt(
            demo_spec.password
        )
    except CredentialEncryptionError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    demo_conn = DBConnection(
        workspace_id=workspace_id,
        name="Controlled Demo DB (querylens_demo)",
        engine="postgresql",
        host=demo_spec.host,
        port=demo_spec.port,
        database_name=demo_spec.database_name,
        username=demo_spec.username,
        encrypted_password=encrypted_pw,
        ssl_mode=demo_spec.ssl_mode,
        is_demo=True,
        allow_explain_analyze=False,
        is_active=True,
    )
    session.add(demo_conn)
    await session.flush()
    return demo_conn


async def seed_workspace_demo_data(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    settings: Settings,
) -> dict[str, int | str]:
    """Populate real EXPLAIN plans, recommendations, saved queries, and a benchmark sample."""
    await set_async_workspace_context(session, workspace_id)
    connection = await _ensure_demo_connection(
        session, workspace_id=workspace_id, settings=settings
    )

    # Reset previously seeded demo SavedQuery templates cleanly while keeping user-authored items.
    existing_saved = (
        await session.scalars(select(SavedQuery).where(SavedQuery.workspace_id == workspace_id))
    ).all()
    for row in existing_saved:
        if "demo-scenario" in (row.tags or []):
            await session.delete(row)
    await session.execute(
        delete(BenchmarkRun).where(
            BenchmarkRun.workspace_id == workspace_id,
            BenchmarkRun.name == "Demo Benchmark: Sequential Scan vs Selective Indexed Query",
        )
    )

    seeded_runs: list[QueryRun] = []
    rec_count = 0

    for scenario in DEMO_SCENARIOS:
        raw_sql = scenario["sql"]
        validation = validate_sql(raw_sql, max_length=settings.max_sql_length)
        if not validation.is_valid or not validation.normalized_sql:
            continue
        try:
            fp_res = fingerprint_sql(raw_sql)
            sql_fp: str | None = fp_res.fingerprint
        except FingerprintError:
            sql_fp = None

        tables = validation.metadata.tables if validation.metadata else []
        try:
            raw_plan, table_stats, index_metadata = await asyncio.to_thread(
                _execute_demo_explain_json,
                connection,
                validation.normalized_sql,
                settings,
                tables=tables,
            )
            parsed = parse_explain_json(raw_plan)
        except (
            psycopg.Error,
            PlanParseError,
            ValueError,
            PermissionError,
            CredentialEncryptionError,
        ) as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Demo database is unavailable for scenario seeding: {type(exc).__name__}",
            ) from exc

        rec_batch = RecommendationEngine().analyze(
            parsed,
            validation.metadata,
            table_stats=table_stats,
            index_metadata=index_metadata,
            fingerprint_stats=None,
        )

        now = datetime.now(UTC)
        qrun = QueryRun(
            workspace_id=workspace_id,
            connection_id=connection.id,
            user_id=user_id,
            raw_sql=raw_sql,
            normalized_sql=validation.normalized_sql,
            sql_fingerprint=sql_fp,
            explain_mode="explain",
            status="completed",
            planning_time_ms=parsed.metrics.planning_time_ms,
            total_cost=parsed.metrics.total_cost,
            started_at=now,
            completed_at=now,
        )
        session.add(qrun)
        await session.flush()

        tree_payload = dict(parsed.normalized_tree_json)
        tree_payload["rule_diagnostics"] = {
            rule_id: asdict(diag) for rule_id, diag in rec_batch.diagnostics.items()
        }
        qplan = QueryPlan(
            workspace_id=workspace_id,
            query_run_id=qrun.id,
            raw_plan_json=raw_plan,
            normalized_tree_json=tree_payload,
            node_count=parsed.metrics.node_count,
            max_depth=parsed.metrics.max_depth,
            has_seq_scan=parsed.metrics.has_seq_scan,
            has_index_scan=parsed.metrics.has_index_scan,
            has_nested_loop=parsed.metrics.has_nested_loop,
            has_sort=parsed.metrics.has_sort,
        )
        session.add(qplan)
        await session.flush()

        for rec in rec_batch.recommendations:
            session.add(
                Recommendation(
                    workspace_id=workspace_id,
                    query_run_id=qrun.id,
                    rule_id=rec.rule_id,
                    category=rec.category,
                    severity=rec.severity,
                    title=rec.title,
                    explanation=rec.explanation,
                    evidence_json=rec.evidence,
                    suggested_optimization=rec.suggested_action,
                    trade_offs=rec.trade_offs,
                    confidence=rec.confidence_score,
                )
            )
            rec_count += 1

        session.add(
            SavedQuery(
                workspace_id=workspace_id,
                connection_id=connection.id,
                created_by=user_id,
                title=scenario["title"],
                description=scenario["description"],
                sql_text=raw_sql,
                sql_fingerprint=sql_fp,
                tags=["demo-scenario", scenario["tag"]],
            )
        )
        # Attach plan relationship for _to_side_metrics convenience
        qrun.plan = qplan
        seeded_runs.append(qrun)

    benchmarks_created = 0
    if len(seeded_runs) >= 3:
        baseline_run = seeded_runs[0]
        optimized_run = seeded_runs[2]
        base_metrics = _to_side_metrics(baseline_run)
        opt_metrics = _to_side_metrics(optimized_run)
        deltas = compute_benchmark_deltas(
            base_metrics,
            opt_metrics,
            optimization_label="Selective unique index lookup vs unindexed Seq Scan + Sort",
        )
        session.add(
            BenchmarkRun(
                workspace_id=workspace_id,
                connection_id=connection.id,
                baseline_query_run_id=baseline_run.id,
                optimized_query_run_id=optimized_run.id,
                created_by=user_id,
                name="Demo Benchmark: Sequential Scan vs Selective Indexed Query",
                notes="Pre-seeded planner comparison using live querylens_demo EXPLAIN output.",
                status="completed",
                baseline_metrics_json=base_metrics.model_dump(mode="json"),
                optimized_metrics_json=opt_metrics.model_dump(mode="json"),
                delta_summary_json=deltas.model_dump(mode="json"),
            )
        )
        benchmarks_created = 1

    await session.flush()
    await get_cache_service().invalidate_keys(
        settings,
        workspace_id=workspace_id,
        targets=[],
        bump_namespaces=["history", "saved_queries", "benchmarks"],
    )

    return {
        "workspace_id": str(workspace_id),
        "seeded_runs": len(seeded_runs),
        "seeded_recommendations": rec_count,
        "seeded_saved_queries": len(seeded_runs),
        "seeded_benchmarks": benchmarks_created,
    }
