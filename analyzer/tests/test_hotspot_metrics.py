"""Unit tests for execution plan cost distribution, hotspot scoring, and operation summaries."""

from analyzer.execution_plan.plan_parser import parse_explain_json


def test_planner_only_cost_distribution_and_sort_join_details() -> None:
    raw = [
        {
            "Plan": {
                "Node Type": "Sort",
                "Startup Cost": 3680.99,
                "Total Cost": 3681.01,
                "Plan Rows": 1000,
                "Sort Key": ["total_cents DESC"],
                "Plans": [
                    {
                        "Node Type": "Hash Join",
                        "Join Type": "Inner",
                        "Hash Cond": "(o.customer_id = c.id)",
                        "Startup Cost": 1200.0,
                        "Total Cost": 3500.0,
                        "Plan Rows": 25000,
                        "Plans": [
                            {
                                "Node Type": "Seq Scan",
                                "Relation Name": "orders",
                                "Startup Cost": 0.0,
                                "Total Cost": 1834.0,
                                "Plan Rows": 100000,
                            },
                            {
                                "Node Type": "Hash",
                                "Startup Cost": 1000.0,
                                "Total Cost": 1000.0,
                                "Plan Rows": 5000,
                                "Plans": [
                                    {
                                        "Node Type": "Seq Scan",
                                        "Relation Name": "customers",
                                        "Startup Cost": 0.0,
                                        "Total Cost": 1000.0,
                                        "Plan Rows": 5000,
                                    }
                                ],
                            },
                        ],
                    }
                ],
            },
            "Planning Time": 1.15,
        }
    ]

    parsed = parse_explain_json(raw)
    summary = parsed.metrics

    assert summary.scoring_basis == "planner_cost_estimate"
    assert summary.execution_time_ms is None
    assert summary.shared_hit_blocks is None
    assert summary.shared_read_blocks is None
    assert len(summary.cost_distribution) == 5
    assert summary.cost_distribution[0].node_id in summary.expensive_node_ids
    assert abs(sum(c.cost_share_pct for c in summary.cost_distribution) - 100.0) <= 1.0
    assert len(summary.sort_operations) == 1
    assert summary.sort_operations[0].sort_key == ["total_cents DESC"]
    assert len(summary.join_operations) == 1
    assert summary.join_operations[0].outer_plan_rows == 100000


def test_runtime_and_buffer_metrics_enable_hybrid_hotspot_scoring() -> None:
    raw = [
        {
            "Plan": {
                "Node Type": "Sort",
                "Startup Cost": 200.0,
                "Total Cost": 300.0,
                "Plan Rows": 5000,
                "Actual Startup Time": 10.0,
                "Actual Total Time": 45.0,
                "Actual Rows": 5000,
                "Actual Loops": 1,
                "Sort Key": ["ordered_at DESC"],
                "Sort Method": "external merge",
                "Sort Space Used": 2048,
                "Sort Space Type": "Disk",
                "Shared Hit Blocks": 50,
                "Shared Read Blocks": 20,
                "Plans": [
                    {
                        "Node Type": "Seq Scan",
                        "Relation Name": "orders",
                        "Startup Cost": 0.0,
                        "Total Cost": 100.0,
                        "Plan Rows": 5000,
                        "Actual Startup Time": 0.1,
                        "Actual Total Time": 5.0,
                        "Actual Rows": 5000,
                        "Actual Loops": 1,
                        "Shared Hit Blocks": 100,
                        "Shared Read Blocks": 600,
                    }
                ],
            },
            "Planning Time": 0.5,
            "Execution Time": 45.5,
        }
    ]

    parsed = parse_explain_json(raw)
    assert parsed.metrics.scoring_basis == "runtime_and_cost_hybrid"
    assert parsed.metrics.execution_time_ms == 45.5
    assert parsed.metrics.shared_hit_blocks == 150
    assert parsed.metrics.shared_read_blocks == 620
    assert parsed.metrics.sort_operations[0].sort_space_type == "Disk"
    assert parsed.metrics.sort_operations[0].sort_space_used_kb == 2048
    assert parsed.metrics.expensive_node_ids[0] == "n0"
