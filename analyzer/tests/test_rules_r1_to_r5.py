"""Independent unit tests for optimization rules R1-R5, deduplication, and scoring."""

from analyzer.execution_plan.plan_parser import parse_explain_json
from analyzer.optimizer.models import (
    IndexDefinition,
    OptimizationContext,
    OptimizationRecommendation,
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


def test_r1_detects_selective_seq_scan_on_large_table() -> None:
    plan = parse_explain_json(
        [
            {
                "Plan": {
                    "Node Type": "Seq Scan",
                    "Relation Name": "orders",
                    "Alias": "orders",
                    "Startup Cost": 0.0,
                    "Total Cost": 2084.0,
                    "Plan Rows": 20000,
                    "Filter": "((status)::text = 'paid'::text)",
                }
            }
        ]
    )
    ctx = OptimizationContext(
        plan=plan,
        table_stats={"orders": TableStatistics("orders", 100000)},
        index_metadata={
            "orders": [
                IndexDefinition("orders", "ix_orders_customer_id", ["customer_id"])
            ]
        },
    )
    result = RuleR1IndexingOpportunity().evaluate(ctx)
    assert result.status == "triggered"
    assert len(result.recommendations) == 1
    rec = result.recommendations[0]
    assert rec.rule_id == "R1"
    assert rec.evidence["relation"] == "orders"
    assert "status" in rec.evidence["candidate_columns"]
    assert rec.evidence["table_estimated_rows"] == 100000


def test_r1_skips_small_table_unfiltered_scan_low_selectivity_and_indexed_col() -> None:
    # 1. Small table (200 rows)
    small_plan = parse_explain_json(
        [
            {
                "Plan": {
                    "Node Type": "Seq Scan",
                    "Relation Name": "tiny_cfg",
                    "Startup Cost": 0.0,
                    "Total Cost": 3.5,
                    "Plan Rows": 10,
                    "Filter": "(code = 'A')",
                }
            }
        ]
    )
    res_small = RuleR1IndexingOpportunity().evaluate(
        OptimizationContext(
            plan=small_plan,
            table_stats={"tiny_cfg": TableStatistics("tiny_cfg", 200)},
        )
    )
    assert res_small.status == "passed"
    assert res_small.recommendations == []

    # 2. Unfiltered seq scan
    unfiltered_plan = parse_explain_json(
        [
            {
                "Plan": {
                    "Node Type": "Seq Scan",
                    "Relation Name": "orders",
                    "Startup Cost": 0.0,
                    "Total Cost": 1834.0,
                    "Plan Rows": 100000,
                }
            }
        ]
    )
    res_unfiltered = RuleR1IndexingOpportunity().evaluate(
        OptimizationContext(
            plan=unfiltered_plan,
            table_stats={"orders": TableStatistics("orders", 100000)},
        )
    )
    assert res_unfiltered.recommendations == []

    # 3. Low selectivity (>45% of table)
    broad_plan = parse_explain_json(
        [
            {
                "Plan": {
                    "Node Type": "Seq Scan",
                    "Relation Name": "orders",
                    "Startup Cost": 0.0,
                    "Total Cost": 2084.0,
                    "Plan Rows": 80000,
                    "Filter": "((status)::text <> 'cancelled'::text)",
                }
            }
        ]
    )
    res_broad = RuleR1IndexingOpportunity().evaluate(
        OptimizationContext(
            plan=broad_plan,
            table_stats={"orders": TableStatistics("orders", 100000)},
        )
    )
    assert res_broad.recommendations == []

    # 4. Already indexed leading column
    indexed_col_plan = parse_explain_json(
        [
            {
                "Plan": {
                    "Node Type": "Seq Scan",
                    "Relation Name": "orders",
                    "Startup Cost": 0.0,
                    "Total Cost": 2084.0,
                    "Plan Rows": 5000,
                    "Filter": "(customer_id = 42)",
                }
            }
        ]
    )
    res_indexed = RuleR1IndexingOpportunity().evaluate(
        OptimizationContext(
            plan=indexed_col_plan,
            table_stats={"orders": TableStatistics("orders", 100000)},
            index_metadata={
                "orders": [
                    IndexDefinition("orders", "ix_orders_customer_id", ["customer_id"])
                ]
            },
        )
    )
    assert res_indexed.recommendations == []


def test_r2_detects_expensive_sort_and_ignores_tiny_sort() -> None:
    expensive_sort_plan = parse_explain_json(
        [
            {
                "Plan": {
                    "Node Type": "Sort",
                    "Startup Cost": 2648.75,
                    "Total Cost": 2698.75,
                    "Plan Rows": 20000,
                    "Sort Key": ["total_cents DESC"],
                    "Plans": [
                        {
                            "Node Type": "Seq Scan",
                            "Relation Name": "orders",
                            "Startup Cost": 0.0,
                            "Total Cost": 2084.0,
                            "Plan Rows": 20000,
                        }
                    ],
                }
            }
        ]
    )
    res_exp = RuleR2ExpensiveSort().evaluate(
        OptimizationContext(plan=expensive_sort_plan)
    )
    assert res_exp.status == "triggered"
    assert res_exp.recommendations[0].rule_id == "R2"
    assert res_exp.recommendations[0].evidence["sort_key"] == ["total_cents DESC"]

    tiny_sort_plan = parse_explain_json(
        [
            {
                "Plan": {
                    "Node Type": "Sort",
                    "Startup Cost": 3680.99,
                    "Total Cost": 3681.01,
                    "Plan Rows": 8,
                    "Sort Key": ["(sum(total_cents)) DESC"],
                    "Plans": [
                        {
                            "Node Type": "Aggregate",
                            "Startup Cost": 3680.79,
                            "Total Cost": 3680.87,
                            "Plan Rows": 8,
                        }
                    ],
                }
            }
        ]
    )
    res_tiny = RuleR2ExpensiveSort().evaluate(OptimizationContext(plan=tiny_sort_plan))
    assert res_tiny.status == "passed"
    assert res_tiny.recommendations == []


def test_r3_detects_cardinality_mismatch_and_handles_missing_actuals() -> None:
    # Missing actual rows -> insufficient_evidence, no fabricated mismatch
    planner_only = parse_explain_json(
        [
            {
                "Plan": {
                    "Node Type": "Seq Scan",
                    "Relation Name": "orders",
                    "Plan Rows": 100,
                }
            }
        ]
    )
    res_missing = RuleR3CardinalityMismatch().evaluate(
        OptimizationContext(plan=planner_only)
    )
    assert res_missing.status == "insufficient_evidence"
    assert res_missing.recommendations == []

    # Large underestimation (est 100 vs actual 20000)
    mismatch_plan = parse_explain_json(
        [
            {
                "Plan": {
                    "Node Type": "Seq Scan",
                    "Relation Name": "orders",
                    "Startup Cost": 0.0,
                    "Total Cost": 2084.0,
                    "Plan Rows": 100,
                    "Actual Rows": 20000,
                    "Actual Loops": 1,
                }
            }
        ]
    )
    res_mismatch = RuleR3CardinalityMismatch().evaluate(
        OptimizationContext(plan=mismatch_plan)
    )
    assert res_mismatch.status == "triggered"
    assert res_mismatch.recommendations[0].rule_id == "R3"
    assert res_mismatch.recommendations[0].evidence["mismatch_ratio"] == 200.0
    assert res_mismatch.recommendations[0].severity == "high"

    # Accurate estimate -> passed
    accurate_plan = parse_explain_json(
        [
            {
                "Plan": {
                    "Node Type": "Seq Scan",
                    "Relation Name": "orders",
                    "Plan Rows": 1000,
                    "Actual Rows": 1100,
                }
            }
        ]
    )
    res_ok = RuleR3CardinalityMismatch().evaluate(
        OptimizationContext(plan=accurate_plan)
    )
    assert res_ok.status == "passed"


def test_r4_nested_loop_distinguishes_selective_from_costly() -> None:
    # Selective outer=2 with indexed inner -> optimal, should pass
    selective_nl = parse_explain_json(
        [
            {
                "Plan": {
                    "Node Type": "Nested Loop",
                    "Join Type": "Inner",
                    "Startup Cost": 0.72,
                    "Total Cost": 59.89,
                    "Plan Rows": 10,
                    "Plans": [
                        {
                            "Node Type": "Index Scan",
                            "Relation Name": "orders",
                            "Index Name": "ix_orders_customer_id",
                            "Total Cost": 12.0,
                            "Plan Rows": 2,
                        },
                        {
                            "Node Type": "Index Scan",
                            "Relation Name": "order_items",
                            "Index Name": "ix_order_items_order_id",
                            "Total Cost": 20.0,
                            "Plan Rows": 5,
                        },
                    ],
                }
            }
        ]
    )
    assert (
        RuleR4NestedLoopJoin().evaluate(OptimizationContext(plan=selective_nl)).status
        == "passed"
    )

    # Costly nested loop: large outer (5000) + inner Seq Scan
    expensive_nl = parse_explain_json(
        [
            {
                "Plan": {
                    "Node Type": "Nested Loop",
                    "Join Type": "Inner",
                    "Startup Cost": 0.0,
                    "Total Cost": 150000.0,
                    "Plan Rows": 5000,
                    "Plans": [
                        {
                            "Node Type": "Seq Scan",
                            "Relation Name": "customers",
                            "Total Cost": 1200.0,
                            "Plan Rows": 5000,
                        },
                        {
                            "Node Type": "Seq Scan",
                            "Relation Name": "orders",
                            "Total Cost": 1800.0,
                            "Plan Rows": 100,
                        },
                    ],
                }
            }
        ]
    )
    res_exp = RuleR4NestedLoopJoin().evaluate(OptimizationContext(plan=expensive_nl))
    assert res_exp.status == "triggered"
    assert res_exp.recommendations[0].rule_id == "R4"
    assert res_exp.recommendations[0].severity == "high"
    assert "Hash Join" in res_exp.recommendations[0].trade_offs


def test_r5_buffer_reads_handles_missing_and_high_reads() -> None:
    # Missing buffer metrics -> insufficient_evidence
    no_buffers = parse_explain_json(
        [{"Plan": {"Node Type": "Seq Scan", "Relation Name": "orders"}}]
    )
    res_missing = RuleR5HighBufferReads().evaluate(OptimizationContext(plan=no_buffers))
    assert res_missing.status == "insufficient_evidence"
    assert res_missing.recommendations == []

    # High shared reads
    high_reads = parse_explain_json(
        [
            {
                "Plan": {
                    "Node Type": "Seq Scan",
                    "Relation Name": "order_items",
                    "Shared Hit Blocks": 100,
                    "Shared Read Blocks": 3000,
                }
            }
        ]
    )
    res_high = RuleR5HighBufferReads().evaluate(OptimizationContext(plan=high_reads))
    assert res_high.status == "triggered"
    assert res_high.recommendations[0].rule_id == "R5"
    assert res_high.recommendations[0].severity == "high"
    assert res_high.recommendations[0].evidence["total_shared_read_blocks"] == 3000

    # Mostly cached hits -> passed
    cached = parse_explain_json(
        [
            {
                "Plan": {
                    "Node Type": "Index Scan",
                    "Relation Name": "customers",
                    "Shared Hit Blocks": 500,
                    "Shared Read Blocks": 5,
                }
            }
        ]
    )
    assert (
        RuleR5HighBufferReads().evaluate(OptimizationContext(plan=cached)).status
        == "passed"
    )


def test_deduplication_and_severity_ranking_and_engine_orchestration() -> None:
    dup_a = OptimizationRecommendation(
        rule_id="R1",
        category="indexing",
        severity="medium",
        title="Index orders(status)",
        explanation="Low",
        evidence={"node_ids": ["n1"]},
        suggested_action="Add index",
        trade_offs="Write cost",
        confidence_score=0.7,
        dedupe_key="orders:status",
        relevance_score=0.6,
    )
    dup_b = OptimizationRecommendation(
        rule_id="R1",
        category="indexing",
        severity="high",
        title="Index orders(status)",
        explanation="High",
        evidence={"node_ids": ["n3"]},
        suggested_action="Add index",
        trade_offs="Write cost",
        confidence_score=0.9,
        dedupe_key="orders:status",
        relevance_score=0.85,
    )
    other = OptimizationRecommendation(
        rule_id="R3",
        category="cardinality",
        severity="critical",
        title="Cardinality mismatch",
        explanation="Huge error",
        evidence={"node_ids": ["n0"]},
        suggested_action="Run ANALYZE",
        trade_offs="ANALYZE cost",
        confidence_score=0.95,
        dedupe_key="Seq Scan:orders:underestimated",
        relevance_score=0.95,
    )

    ranked, removed = deduplicate_and_rank([dup_a, other, dup_b])
    assert removed == 1
    assert len(ranked) == 2
    assert ranked[0].severity == "critical"
    assert ranked[1].severity == "high"
    assert set(ranked[1].evidence["node_ids"]) == {"n3", "n1"}

    # Full RecommendationEngine smoke on Seq Scan + Sort
    plan = parse_explain_json(
        [
            {
                "Plan": {
                    "Node Type": "Sort",
                    "Startup Cost": 2600.0,
                    "Total Cost": 2650.0,
                    "Plan Rows": 20000,
                    "Sort Key": ["total_cents DESC"],
                    "Plans": [
                        {
                            "Node Type": "Seq Scan",
                            "Relation Name": "orders",
                            "Startup Cost": 0.0,
                            "Total Cost": 2084.0,
                            "Plan Rows": 20000,
                            "Filter": "((status)::text = 'paid'::text)",
                        }
                    ],
                }
            }
        ]
    )
    batch = RecommendationEngine().analyze(
        plan,
        table_stats={"orders": TableStatistics("orders", 100000)},
    )
    assert {f"R{i}" for i in range(1, 11)} == set(batch.diagnostics.keys())
    assert batch.diagnostics["R1"].status == "triggered"
    assert batch.diagnostics["R2"].status == "triggered"
    assert batch.diagnostics["R3"].status == "insufficient_evidence"
    assert batch.diagnostics["R5"].status == "insufficient_evidence"
    assert [r.rule_id for r in batch.recommendations] == ["R1", "R2"]
