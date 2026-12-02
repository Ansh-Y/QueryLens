"""Comprehensive unit tests for optimization rules R6-R10 and AST rule inputs."""

from analyzer.execution_plan.plan_parser import parse_explain_json
from analyzer.optimizer.models import (
    FingerprintStatistics,
    IndexDefinition,
    OptimizationContext,
    TableStatistics,
)
from analyzer.optimizer.recommendation_engine import RecommendationEngine
from analyzer.optimizer.rules import (
    RuleR6RepeatedExpensiveFingerprints,
    RuleR7SelectStar,
    RuleR8CorrelatedSubquery,
    RuleR9LargeOffset,
    RuleR10UnsuitableIndexDesign,
)
from analyzer.parser.sql_parser import validate_sql


def _simple_seq_plan(
    *,
    relation: str = "orders",
    total_cost: float = 1950.0,
    plan_rows: int = 20000,
    plan_width: int = 128,
    filter_cond: str | None = None,
    execution_time_ms: float | None = None,
) -> dict[str, object]:
    node: dict[str, object] = {
        "Node Type": "Seq Scan",
        "Relation Name": relation,
        "Alias": relation,
        "Startup Cost": 0.0,
        "Total Cost": total_cost,
        "Plan Rows": plan_rows,
        "Plan Width": plan_width,
    }
    if filter_cond:
        node["Filter"] = filter_cond
    doc: dict[str, object] = {"Plan": node}
    if execution_time_ms is not None:
        doc["Execution Time"] = execution_time_ms
    return doc


# --- R6: Repeated Expensive Query Fingerprints ---


def test_r6_flags_frequent_and_expensive_fingerprint() -> None:
    plan = parse_explain_json(_simple_seq_plan(total_cost=2400.0))
    ctx = OptimizationContext(
        plan=plan,
        fingerprint_stats=FingerprintStatistics(
            sql_fingerprint="a" * 64,
            execution_count=25,
            avg_total_cost=2400.0,
            max_total_cost=2600.0,
            avg_execution_time_ms=115.4,
            max_execution_time_ms=148.0,
        ),
    )
    result = RuleR6RepeatedExpensiveFingerprints().evaluate(ctx)
    assert result.status == "triggered"
    assert len(result.recommendations) == 1
    rec = result.recommendations[0]
    assert rec.rule_id == "R6"
    assert rec.severity == "medium"
    assert rec.evidence["execution_count"] == 25
    assert rec.evidence["metric_basis"] == "measured_runtime_and_planner_cost"


def test_r6_does_not_flag_high_frequency_cheap_query() -> None:
    plan = parse_explain_json(_simple_seq_plan(total_cost=8.4, plan_rows=1))
    ctx = OptimizationContext(
        plan=plan,
        fingerprint_stats=FingerprintStatistics(
            sql_fingerprint="b" * 64,
            execution_count=500,
            avg_total_cost=8.4,
            avg_execution_time_ms=1.2,
        ),
    )
    result = RuleR6RepeatedExpensiveFingerprints().evaluate(ctx)
    assert result.status == "passed"
    assert result.recommendations == []


def test_r6_insufficient_evidence_and_low_frequency_edges() -> None:
    plan = parse_explain_json(_simple_seq_plan(total_cost=0.0))
    missing = RuleR6RepeatedExpensiveFingerprints().evaluate(
        OptimizationContext(plan=plan)
    )
    assert missing.status == "insufficient_evidence"

    no_metrics = RuleR6RepeatedExpensiveFingerprints().evaluate(
        OptimizationContext(
            plan=plan,
            fingerprint_stats=FingerprintStatistics(
                sql_fingerprint="c" * 64,
                execution_count=12,
                avg_total_cost=None,
                avg_execution_time_ms=None,
            ),
        )
    )
    assert no_metrics.status == "insufficient_evidence"

    low_freq = RuleR6RepeatedExpensiveFingerprints().evaluate(
        OptimizationContext(
            plan=parse_explain_json(_simple_seq_plan(total_cost=6000.0)),
            fingerprint_stats=FingerprintStatistics(
                sql_fingerprint="d" * 64,
                execution_count=2,
                avg_total_cost=6000.0,
            ),
        )
    )
    assert low_freq.status == "passed"


# --- R7: SELECT * ---


def test_r7_detects_select_star_and_alias_star() -> None:
    validation = validate_sql("SELECT o.* FROM orders o WHERE o.status = 'paid'")
    assert validation.is_valid and validation.metadata is not None
    assert validation.metadata.select_star_count == 1
    assert validation.metadata.select_star_targets == ["o.*"]

    plan = parse_explain_json(_simple_seq_plan(plan_rows=30000, plan_width=96))
    result = RuleR7SelectStar().evaluate(
        OptimizationContext(plan=plan, sql_metadata=validation.metadata)
    )
    assert result.status == "triggered"
    assert len(result.recommendations) == 1
    assert result.recommendations[0].severity == "medium"
    assert result.recommendations[0].evidence["wildcard_projections"] == ["o.*"]


def test_r7_ignores_count_star_exists_star_and_quoted_identifiers() -> None:
    for sql in (
        "SELECT COUNT(*) FROM orders",
        "SELECT o.id, o.status FROM orders o WHERE EXISTS (SELECT * FROM customers c WHERE c.id = o.customer_id)",
        'SELECT "col*name" FROM orders',
    ):
        validation = validate_sql(sql)
        assert validation.is_valid and validation.metadata is not None
        assert validation.metadata.select_star_count == 0
        res = RuleR7SelectStar().evaluate(
            OptimizationContext(
                plan=parse_explain_json(_simple_seq_plan()),
                sql_metadata=validation.metadata,
            )
        )
        assert res.status == "passed", f"Unexpectedly flagged SQL: {sql}"


def test_r7_insufficient_evidence_without_metadata() -> None:
    res = RuleR7SelectStar().evaluate(
        OptimizationContext(plan=parse_explain_json(_simple_seq_plan()))
    )
    assert res.status == "insufficient_evidence"


# --- R8: Correlated Subqueries ---


def test_r8_detects_correlated_scalar_subplan_and_avoids_blind_join_advice() -> None:
    sql = """
    SELECT c.id,
           (SELECT COUNT(*) FROM orders o WHERE o.customer_id = c.id) AS order_cnt
    FROM customers c
    """
    validation = validate_sql(sql)
    assert validation.is_valid and validation.metadata is not None
    assert validation.metadata.has_correlated_subquery is True
    assert validation.metadata.correlated_subqueries[0]["outer_refs"] == ["c.id"]
    assert validation.metadata.correlated_subqueries[0]["in_target_list"] is True

    plan = parse_explain_json(
        {
            "Plan": {
                "Node Type": "Seq Scan",
                "Relation Name": "customers",
                "Alias": "c",
                "Startup Cost": 0.0,
                "Total Cost": 218237.0,
                "Plan Rows": 50000,
                "Plans": [
                    {
                        "Node Type": "Aggregate",
                        "Parent Relationship": "SubPlan",
                        "Subplan Name": "SubPlan 1",
                        "Startup Cost": 4.33,
                        "Total Cost": 4.34,
                        "Plan Rows": 1,
                    }
                ],
            }
        }
    )
    res = RuleR8CorrelatedSubquery().evaluate(
        OptimizationContext(plan=plan, sql_metadata=validation.metadata)
    )
    assert res.status == "triggered"
    rec = res.recommendations[0]
    assert rec.severity == "high"
    assert "LEFT JOIN" in rec.suggested_action
    assert "duplicate outer rows" in rec.trade_offs


def test_r8_passes_when_postgres_decorrelated_into_semi_join_or_uncorrelated() -> None:
    correlated_exists = validate_sql(
        "SELECT c.id FROM customers c WHERE EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.id)"
    )
    assert correlated_exists.metadata is not None
    assert correlated_exists.metadata.has_correlated_subquery is True

    semi_join_plan = parse_explain_json(
        {
            "Plan": {
                "Node Type": "Hash Join",
                "Join Type": "Semi",
                "Startup Cost": 150.0,
                "Total Cost": 1200.0,
                "Plan Rows": 49000,
                "Hash Cond": "(c.id = o.customer_id)",
                "Plans": [
                    {
                        "Node Type": "Seq Scan",
                        "Relation Name": "customers",
                        "Startup Cost": 0.0,
                        "Total Cost": 400.0,
                        "Plan Rows": 50000,
                    },
                    {
                        "Node Type": "Hash",
                        "Startup Cost": 100.0,
                        "Total Cost": 100.0,
                        "Plan Rows": 50000,
                    },
                ],
            }
        }
    )
    res = RuleR8CorrelatedSubquery().evaluate(
        OptimizationContext(
            plan=semi_join_plan, sql_metadata=correlated_exists.metadata
        )
    )
    assert res.status == "passed"

    uncorrelated = validate_sql(
        "SELECT c.id FROM customers c WHERE c.id IN (SELECT o.customer_id FROM orders o)"
    )
    assert uncorrelated.metadata is not None
    assert uncorrelated.metadata.has_correlated_subquery is False
    assert (
        RuleR8CorrelatedSubquery()
        .evaluate(
            OptimizationContext(plan=semi_join_plan, sql_metadata=uncorrelated.metadata)
        )
        .status
        == "passed"
    )


def test_r8_insufficient_evidence_on_tiny_outer_and_missing_inputs() -> None:
    tiny_corr = validate_sql(
        "SELECT c.id FROM customers c WHERE EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.id)"
    )
    tiny_plan = parse_explain_json(
        _simple_seq_plan(relation="customers", total_cost=12.0, plan_rows=5)
    )
    res = RuleR8CorrelatedSubquery().evaluate(
        OptimizationContext(plan=tiny_plan, sql_metadata=tiny_corr.metadata)
    )
    assert res.status == "insufficient_evidence"

    missing = RuleR8CorrelatedSubquery().evaluate(OptimizationContext(plan=tiny_plan))
    assert missing.status == "insufficient_evidence"


# --- R9: Large OFFSET Pagination ---


def test_r9_flags_large_offset_and_skips_small_offset() -> None:
    large = validate_sql(
        "SELECT id, ordered_at FROM orders ORDER BY ordered_at DESC, id DESC LIMIT 20 OFFSET 15000"
    )
    assert large.metadata is not None
    assert large.metadata.has_offset is True
    assert large.metadata.offset_value == 15000

    res_large = RuleR9LargeOffset().evaluate(
        OptimizationContext(
            plan=parse_explain_json(_simple_seq_plan(total_cost=2800.0)),
            sql_metadata=large.metadata,
        )
    )
    assert res_large.status == "triggered"
    assert res_large.recommendations[0].severity == "high"
    assert "keyset" in res_large.recommendations[0].suggested_action.lower()

    small = validate_sql("SELECT id FROM orders ORDER BY id LIMIT 25 OFFSET 50")
    assert small.metadata is not None
    res_small = RuleR9LargeOffset().evaluate(
        OptimizationContext(
            plan=parse_explain_json(_simple_seq_plan()), sql_metadata=small.metadata
        )
    )
    assert res_small.status == "passed"


def test_r9_handles_dynamic_offset_as_insufficient_evidence() -> None:
    param_offset = validate_sql("SELECT id FROM orders ORDER BY id LIMIT 20 OFFSET $1")
    assert param_offset.is_valid and param_offset.metadata is not None
    assert param_offset.metadata.has_offset is True
    assert param_offset.metadata.offset_value is None

    res = RuleR9LargeOffset().evaluate(
        OptimizationContext(
            plan=parse_explain_json(_simple_seq_plan()),
            sql_metadata=param_offset.metadata,
        )
    )
    assert res.status == "insufficient_evidence"


# --- R10: Unsuitable Index Design ---


def test_r10_detects_redundant_mismatched_order_and_partial_composite() -> None:
    sql_range_eq = validate_sql(
        "SELECT o.id FROM orders o WHERE o.customer_id = 42 AND o.ordered_at >= '2025-01-01'"
    )
    assert sql_range_eq.metadata is not None

    index_scan_plan = parse_explain_json(
        {
            "Plan": {
                "Node Type": "Index Scan",
                "Index Name": "ix_orders_ordered_customer",
                "Relation Name": "orders",
                "Alias": "o",
                "Startup Cost": 0.4,
                "Total Cost": 1400.0,
                "Plan Rows": 1200,
                "Index Cond": "(ordered_at >= '2025-01-01'::timestamptz)",
                "Filter": "(customer_id = 42)",
                "Actual Rows": 5,
                "Rows Removed by Filter": 25000,
            }
        }
    )

    res = RuleR10UnsuitableIndexDesign().evaluate(
        OptimizationContext(
            plan=index_scan_plan,
            sql_metadata=sql_range_eq.metadata,
            table_stats={"orders": TableStatistics("orders", 100000)},
            index_metadata={
                "orders": [
                    IndexDefinition(
                        "orders",
                        "ix_orders_customer_only",
                        ["customer_id"],
                        is_unique=False,
                        index_def="CREATE INDEX ix_orders_customer_only ON public.orders USING btree (customer_id)",
                    ),
                    IndexDefinition(
                        "orders",
                        "ix_orders_customer_status",
                        ["customer_id", "status"],
                        is_unique=False,
                        index_def="CREATE INDEX ix_orders_customer_status ON public.orders USING btree (customer_id, status)",
                    ),
                    IndexDefinition(
                        "orders",
                        "ix_orders_ordered_customer",
                        ["ordered_at", "customer_id"],
                        is_unique=False,
                        index_def="CREATE INDEX ix_orders_ordered_customer ON public.orders USING btree (ordered_at, customer_id)",
                    ),
                ]
            },
        )
    )
    assert res.status == "triggered"
    defect_types = {rec.evidence["defect_type"] for rec in res.recommendations}
    assert "redundant_index" in defect_types
    assert "mismatched_column_order" in defect_types
    for rec in res.recommendations:
        assert (
            "CREATE INDEX" not in rec.suggested_action
            or "CONCURRENTLY" in rec.suggested_action
        )
        assert "write" in rec.trade_offs.lower()


def test_r10_does_not_flag_plain_seq_scan_without_index_design_defect() -> None:
    sql = validate_sql("SELECT id FROM orders WHERE status = 'paid'")
    assert sql.metadata is not None
    res = RuleR10UnsuitableIndexDesign().evaluate(
        OptimizationContext(
            plan=parse_explain_json(_simple_seq_plan(filter_cond="(status = 'paid')")),
            sql_metadata=sql.metadata,
            table_stats={"orders": TableStatistics("orders", 100000)},
            index_metadata={
                "orders": [
                    IndexDefinition(
                        "orders",
                        "orders_pkey",
                        ["id"],
                        is_unique=True,
                        index_def="CREATE UNIQUE INDEX orders_pkey ON public.orders USING btree (id)",
                    )
                ]
            },
        )
    )
    assert res.status == "passed"


def test_r10_requires_index_metadata_and_ignores_unique_prefix() -> None:
    missing = RuleR10UnsuitableIndexDesign().evaluate(
        OptimizationContext(plan=parse_explain_json(_simple_seq_plan()))
    )
    assert missing.status == "insufficient_evidence"

    # Unique index (id) MUST NOT be flagged as redundant with (id, created_at).
    unique_res = RuleR10UnsuitableIndexDesign().evaluate(
        OptimizationContext(
            plan=parse_explain_json(_simple_seq_plan(plan_rows=10, total_cost=10.0)),
            index_metadata={
                "orders": [
                    IndexDefinition(
                        "orders",
                        "orders_pkey",
                        ["id"],
                        is_unique=True,
                        index_def="CREATE UNIQUE INDEX orders_pkey ON public.orders USING btree (id)",
                    ),
                    IndexDefinition(
                        "orders",
                        "ix_orders_id_ordered",
                        ["id", "ordered_at"],
                        is_unique=False,
                        index_def="CREATE INDEX ix_orders_id_ordered ON public.orders USING btree (id, ordered_at)",
                    ),
                ]
            },
        )
    )
    assert unique_res.status == "passed"


def test_recommendation_engine_runs_all_ten_rules_r1_through_r10() -> None:
    sql = validate_sql("SELECT * FROM orders ORDER BY id LIMIT 10 OFFSET 2500")
    assert sql.metadata is not None
    plan = parse_explain_json(
        _simple_seq_plan(
            total_cost=3500.0,
            plan_rows=30000,
            filter_cond="((status)::text = 'paid'::text)",
        )
    )
    batch = RecommendationEngine().analyze(
        plan,
        sql.metadata,
        table_stats={"orders": TableStatistics("orders", 100000)},
        index_metadata={
            "orders": [
                IndexDefinition(
                    "orders",
                    "orders_pkey",
                    ["id"],
                    is_unique=True,
                    index_def="CREATE UNIQUE INDEX orders_pkey ON public.orders USING btree (id)",
                )
            ]
        },
        fingerprint_stats=FingerprintStatistics(
            sql_fingerprint="e" * 64,
            execution_count=12,
            avg_total_cost=3500.0,
        ),
    )
    assert set(batch.diagnostics.keys()) == {f"R{i}" for i in range(1, 11)}
    triggered_ids = {rec.rule_id for rec in batch.recommendations}
    assert {"R1", "R6", "R7", "R9"}.issubset(triggered_ids)
