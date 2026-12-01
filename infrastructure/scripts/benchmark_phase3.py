"""Reproducible micro-benchmark for QueryLens Phase 3 parsing, plan analysis, and R1-R5."""

import os
import platform
import statistics
import sys
import time
from typing import Any

import psycopg

from analyzer.execution_plan.plan_parser import parse_explain_json
from analyzer.optimizer.models import (
    IndexDefinition,
    OptimizationContext,
    TableStatistics,
)
from analyzer.optimizer.recommendation_engine import RecommendationEngine
from analyzer.optimizer.rules import (
    RuleR1IndexingOpportunity,
    RuleR2ExpensiveSort,
    RuleR3CardinalityMismatch,
    RuleR4NestedLoopJoin,
    RuleR5HighBufferReads,
)
from analyzer.optimizer.scoring import deduplicate_and_rank
from analyzer.parser.fingerprint import fingerprint_sql
from analyzer.parser.sql_parser import validate_sql

SAMPLE_QUERIES = [
    (
        "SELECT id, customer_id, total_cents, ordered_at FROM orders "
        "WHERE status = 'paid' ORDER BY total_cents DESC LIMIT 25;"
    ),
    "SELECT id, email, full_name, tier FROM customers WHERE email = 'customer_42@example.com';",
    (
        "SELECT o.id, o.total_cents, oi.product_id, oi.quantity "
        "FROM orders o JOIN order_items oi ON oi.order_id = o.id WHERE o.customer_id = 42;"
    ),
    (
        "SELECT c.country_code, COUNT(o.id) AS order_count, SUM(o.total_cents) AS revenue_cents "
        "FROM customers c JOIN orders o ON o.customer_id = c.id "
        "WHERE c.tier = 'enterprise' GROUP BY c.country_code ORDER BY revenue_cents DESC;"
    ),
    (
        "WITH top_customers AS ("
        "SELECT customer_id, SUM(total_cents) AS spend FROM orders GROUP BY customer_id "
        "HAVING SUM(total_cents) > 500000"
        ") SELECT c.email, t.spend FROM customers c "
        "JOIN top_customers t ON t.customer_id = c.id ORDER BY t.spend DESC LIMIT 20;"
    ),
]


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, round((pct / 100.0) * (len(sorted_vals) - 1)))
    return sorted_vals[idx]


def _bench(fn: Any, iterations: int = 500) -> dict[str, float]:
    for _ in range(20):
        fn()
    samples_ms: list[float] = []
    for _ in range(iterations):
        t0 = time.perf_counter()
        fn()
        samples_ms.append((time.perf_counter() - t0) * 1000.0)
    samples_ms.sort()
    return {
        "iterations": float(iterations),
        "mean_ms": round(statistics.mean(samples_ms), 4),
        "p50_ms": round(_percentile(samples_ms, 50), 4),
        "p95_ms": round(_percentile(samples_ms, 95), 4),
        "p99_ms": round(_percentile(samples_ms, 99), 4),
    }


def main() -> None:
    host = os.getenv("DEMO_DB_HOST", "localhost")
    port = int(os.getenv("DEMO_DB_PORT", "5433"))
    dbname = os.getenv("DEMO_DB_NAME", "querylens_demo")
    user = os.getenv("DEMO_DB_READONLY_USER", "querylens_readonly")
    password = os.getenv("DEMO_DB_READONLY_PASSWORD", "")

    raw_plans: list[Any] = []
    with (
        psycopg.connect(
            host=host, port=port, dbname=dbname, user=user, password=password
        ) as conn,
        conn.cursor() as cur,
    ):
        cur.execute("SELECT version()")
        pg_version = str(cur.fetchone()[0])
        for sql in SAMPLE_QUERIES:
            cur.execute(f"EXPLAIN (SUMMARY, FORMAT JSON) {sql.rstrip(';')}")
            raw_plans.append(cur.fetchone()[0])

    parsed_items = [
        (sql, validate_sql(sql), parse_explain_json(raw_plan), raw_plan)
        for sql, raw_plan in zip(SAMPLE_QUERIES, raw_plans, strict=True)
    ]

    table_stats = {
        "customers": TableStatistics("customers", 50000),
        "products": TableStatistics("products", 20000),
        "orders": TableStatistics("orders", 100000),
        "order_items": TableStatistics("order_items", 500000),
    }
    index_metadata = {
        "customers": [
            IndexDefinition("customers", "customers_pkey", ["id"], True),
            IndexDefinition("customers", "customers_email_key", ["email"], True),
        ],
        "orders": [
            IndexDefinition("orders", "orders_pkey", ["id"], True),
            IndexDefinition("orders", "ix_orders_customer_id", ["customer_id"], False),
        ],
    }

    engine = RecommendationEngine()
    rules = [
        RuleR1IndexingOpportunity(),
        RuleR2ExpensiveSort(),
        RuleR3CardinalityMismatch(),
        RuleR4NestedLoopJoin(),
        RuleR5HighBufferReads(),
    ]

    fp_bench = _bench(
        lambda: [fingerprint_sql(q) for q in SAMPLE_QUERIES], iterations=200
    )
    plan_bench = _bench(
        lambda: [parse_explain_json(rp) for rp in raw_plans], iterations=200
    )
    engine_bench = _bench(
        lambda: [
            engine.analyze(
                parsed,
                val.metadata,
                table_stats=table_stats,
                index_metadata=index_metadata,
            )
            for _sql, val, parsed, _rp in parsed_items
        ],
        iterations=200,
    )

    rule_benches = {}
    for rule in rules:
        rule_benches[rule.rule_id] = _bench(
            lambda r=rule: [
                r.evaluate(
                    OptimizationContext(
                        plan=parsed,
                        sql_metadata=val.metadata,
                        table_stats=table_stats,
                        index_metadata=index_metadata,
                    )
                )
                for _sql, val, parsed, _rp in parsed_items
            ],
            iterations=200,
        )

    # Synthetic 100-item batch with 50% duplicates for deduplicate_and_rank benchmark
    sample_batch = engine.analyze(
        parsed_items[0][2],
        parsed_items[0][1].metadata,
        table_stats=table_stats,
        index_metadata=index_metadata,
    ).recommendations
    dup_input = (sample_batch * 50)[:100]
    dedupe_bench = _bench(lambda: deduplicate_and_rank(dup_input), iterations=500)

    print(
        "ENV:",
        platform.platform(),
        platform.machine(),
        f"Python {sys.version.split()[0]}",
    )
    print("PG :", pg_version)
    print("BATCH_SIZE: 5 real queries/plans per iteration")
    print("FINGERPRINT_5Q:", fp_bench)
    print("PLAN_PARSE_5P :", plan_bench)
    print("REC_ENGINE_5Q :", engine_bench)
    for rid, stats in rule_benches.items():
        print(f"RULE_{rid}_5P   :", stats)
    print("DEDUPE_100    :", dedupe_bench)


if __name__ == "__main__":
    main()
