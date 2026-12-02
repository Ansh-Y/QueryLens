"""Unit tests for pre/post-order plan traversal, subtree metrics, and expensive branches."""

from analyzer.execution_plan.plan_parser import parse_explain_json
from analyzer.execution_plan.plan_tree import (
    compute_subtree_metrics,
    iter_postorder,
    iter_preorder,
)


def test_preorder_postorder_and_subtree_branch_detection() -> None:
    parsed = parse_explain_json(
        [
            {
                "Plan": {
                    "Node Type": "Hash Join",
                    "Join Type": "Inner",
                    "Startup Cost": 50.0,
                    "Total Cost": 2500.0,
                    "Plan Rows": 1000,
                    "Plans": [
                        {
                            "Node Type": "Sort",
                            "Parent Relationship": "Outer",
                            "Startup Cost": 1950.0,
                            "Total Cost": 2200.0,
                            "Plan Rows": 20000,
                            "Sort Key": ["total_cents DESC"],
                            "Plans": [
                                {
                                    "Node Type": "Seq Scan",
                                    "Parent Relationship": "Outer",
                                    "Relation Name": "orders",
                                    "Startup Cost": 0.0,
                                    "Total Cost": 1900.0,
                                    "Plan Rows": 20000,
                                    "Filter": "(status = 'paid')",
                                }
                            ],
                        },
                        {
                            "Node Type": "Hash",
                            "Parent Relationship": "Inner",
                            "Startup Cost": 20.0,
                            "Total Cost": 25.0,
                            "Plan Rows": 50,
                            "Plans": [
                                {
                                    "Node Type": "Index Scan",
                                    "Parent Relationship": "Outer",
                                    "Relation Name": "customers",
                                    "Index Name": "customers_pkey",
                                    "Startup Cost": 0.0,
                                    "Total Cost": 20.0,
                                    "Plan Rows": 50,
                                }
                            ],
                        },
                    ],
                }
            }
        ]
    )

    pre = [n.node_type for n in iter_preorder(parsed.root)]
    post = [n.node_type for n in iter_postorder(parsed.root)]
    assert pre == ["Hash Join", "Sort", "Seq Scan", "Hash", "Index Scan"]
    assert post == ["Seq Scan", "Sort", "Index Scan", "Hash", "Hash Join"]

    subtree_map, branches = compute_subtree_metrics(parsed.root)
    assert subtree_map["n0"].subtree_node_count == 5
    assert subtree_map["n0"].subtree_height == 2
    assert subtree_map["n1"].subtree_node_count == 2  # Sort + Seq Scan
    assert subtree_map["n1"].subtree_cost_share_pct > 80.0
    assert subtree_map["n3"].subtree_cost_share_pct < 5.0

    # Expensive branch should highlight the Sort -> Seq Scan outer side, NOT Hash -> Index Scan.
    assert len(branches) == 1
    assert branches[0].node_type_path == ["Sort", "Seq Scan"]
    assert branches[0].branch_root_id == "n1"
    assert subtree_map["n1"].is_expensive_branch is True
    assert subtree_map["n2"].is_expensive_branch is True
    assert subtree_map["n3"].is_expensive_branch is False

    # Verify React Flow serialization propagates subtree fields & parent-child edges.
    nodes_by_id = {n["id"]: n["data"] for n in parsed.normalized_tree_json["nodes"]}
    assert nodes_by_id["n1"]["is_expensive_branch"] is True
    assert nodes_by_id["n1"]["subtree_node_count"] == 2
    edges_by_target = {e["target"]: e for e in parsed.normalized_tree_json["edges"]}
    assert edges_by_target["n1"]["is_expensive_branch"] is True
    assert edges_by_target["n3"]["is_expensive_branch"] is False


def test_single_node_plan_traversal_and_edge_cases() -> None:
    parsed = parse_explain_json(
        [
            {
                "Plan": {
                    "Node Type": "Index Scan",
                    "Relation Name": "customers",
                    "Startup Cost": 0.29,
                    "Total Cost": 4.3,
                    "Plan Rows": 1,
                }
            }
        ]
    )
    subtree_map, _branches = compute_subtree_metrics(parsed.root)
    assert subtree_map["n0"].subtree_node_count == 1
    assert subtree_map["n0"].subtree_height == 0
    assert subtree_map["n0"].subtree_cost_share_pct == 100.0
