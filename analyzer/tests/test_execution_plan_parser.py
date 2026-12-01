"""Unit tests for PostgreSQL EXPLAIN JSON parser, tree construction, and metrics."""

import pytest

from analyzer.execution_plan.plan_parser import PlanParseError, parse_explain_json
from analyzer.execution_plan.plan_tree import iter_postorder, iter_preorder


def test_parse_nested_hash_join_and_aggregate_plan() -> None:
    raw_plan = [
        {
            "Plan": {
                "Node Type": "Sort",
                "Startup Cost": 3680.95,
                "Total Cost": 3681.01,
                "Plan Rows": 8,
                "Plan Width": 44,
                "Sort Key": ["(sum(o.total_cents)) DESC"],
                "Plans": [
                    {
                        "Node Type": "Aggregate",
                        "Strategy": "Hashed",
                        "Parent Relationship": "Outer",
                        "Startup Cost": 3680.42,
                        "Total Cost": 3680.52,
                        "Plan Rows": 8,
                        "Group Key": ["c.country_code"],
                        "Plans": [
                            {
                                "Node Type": "Hash Join",
                                "Join Type": "Inner",
                                "Parent Relationship": "Outer",
                                "Startup Cost": 1244.0,
                                "Total Cost": 3555.42,
                                "Plan Rows": 25000,
                                "Hash Cond": "(o.customer_id = c.id)",
                                "Plans": [
                                    {
                                        "Node Type": "Seq Scan",
                                        "Relation Name": "orders",
                                        "Alias": "o",
                                        "Parent Relationship": "Outer",
                                        "Startup Cost": 0.0,
                                        "Total Cost": 1936.0,
                                        "Plan Rows": 100000,
                                    },
                                    {
                                        "Node Type": "Hash",
                                        "Parent Relationship": "Inner",
                                        "Startup Cost": 1087.0,
                                        "Total Cost": 1087.0,
                                        "Plan Rows": 12500,
                                        "Plans": [
                                            {
                                                "Node Type": "Seq Scan",
                                                "Relation Name": "customers",
                                                "Alias": "c",
                                                "Parent Relationship": "Outer",
                                                "Startup Cost": 0.0,
                                                "Total Cost": 1087.0,
                                                "Plan Rows": 12500,
                                                "Filter": "(tier = 'enterprise')",
                                            }
                                        ],
                                    },
                                ],
                            }
                        ],
                    }
                ],
            },
            "Planning Time": 0.687,
        }
    ]

    parsed = parse_explain_json(raw_plan)
    assert parsed.metrics.node_count == 6
    assert parsed.metrics.max_depth == 4
    assert parsed.metrics.total_cost == 3681.01
    assert parsed.metrics.planning_time_ms == 0.687
    assert parsed.metrics.has_seq_scan is True
    assert parsed.metrics.has_hash_join is True
    assert parsed.metrics.has_sort is True
    assert parsed.metrics.has_aggregate is True
    assert parsed.metrics.has_index_scan is False

    preorder_types = [n.node_type for n in iter_preorder(parsed.root)]
    postorder_types = [n.node_type for n in iter_postorder(parsed.root)]
    assert preorder_types == [
        "Sort",
        "Aggregate",
        "Hash Join",
        "Seq Scan",
        "Hash",
        "Seq Scan",
    ]
    assert postorder_types[-1] == "Sort"

    # React Flow graph serialization
    assert len(parsed.react_flow["nodes"]) == 6
    assert len(parsed.react_flow["edges"]) == 5
    seq_nodes = [
        n for n in parsed.react_flow["nodes"] if n["data"]["node_type"] == "Seq Scan"
    ]
    assert seq_nodes[0]["position"]["x"] != seq_nodes[1]["position"]["x"]


def test_parse_index_scan_handles_missing_optional_fields() -> None:
    raw_plan = [
        {
            "Plan": {
                "Node Type": "Index Scan",
                "Relation Name": "customers",
                "Index Name": "customers_email_key",
                "Startup Cost": 0.29,
                "Total Cost": 8.31,
                "Plan Rows": 1,
                "Index Cond": "((email)::text = 'customer_42@example.com'::text)",
            }
        }
    ]
    parsed = parse_explain_json(raw_plan)
    assert parsed.root.node_type == "Index Scan"
    assert parsed.root.index_name == "customers_email_key"
    assert parsed.root.sort_key == []
    assert parsed.root.actual_rows is None
    assert parsed.metrics.planning_time_ms is None
    assert parsed.metrics.has_index_scan is True
    assert parsed.metrics.has_seq_scan is False


@pytest.mark.parametrize(
    "bad_payload",
    [
        [],
        "not-json",
        {},
        [{"NotPlan": {}}],
        [{"Plan": {"Startup Cost": 1.0}}],
        [{"Plan": {"Node Type": "Seq Scan", "Plans": "bad"}}],
    ],
)
def test_parse_explain_json_rejects_malformed_payloads(bad_payload: object) -> None:
    with pytest.raises(PlanParseError):
        parse_explain_json(bad_payload)
