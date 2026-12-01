"""Rule R2: Expensive sorting operations and index-supported ordering opportunities."""

from typing import Any

from analyzer.execution_plan.plan_tree import iter_preorder
from analyzer.optimizer.models import (
    OptimizationContext,
    OptimizationRecommendation,
    RuleEvaluationResult,
    SeverityLevel,
)
from analyzer.optimizer.rules.base import (
    extract_sort_columns,
    find_covering_leading_index,
    find_nearest_relation_node,
)
from analyzer.optimizer.scoring import clamp_confidence, compute_relevance_score

_MIN_SORT_ROWS = 1000
_MIN_SORT_COST_SHARE_PCT = 20.0
_MIN_SORT_EXCLUSIVE_COST = 15.0


class RuleR2ExpensiveSort:
    """Detects high-volume or disk-spilling Sort operators and evaluates ordered index options."""

    rule_id = "R2"

    def evaluate(self, context: OptimizationContext) -> RuleEvaluationResult:
        recommendations: list[OptimizationRecommendation] = []
        sort_nodes = [
            n for n in iter_preorder(context.plan.root) if n.node_type == "Sort"
        ]

        if not sort_nodes:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="passed",
                reason="No Sort operators present in execution plan.",
            )

        for node in sort_nodes:
            row_volume = max(node.plan_rows, node.actual_rows or 0)
            is_disk_spill = node.sort_space_type == "Disk"
            is_expensive = (
                is_disk_spill
                or row_volume >= _MIN_SORT_ROWS
                or (
                    node.cost_share_pct >= _MIN_SORT_COST_SHARE_PCT
                    and node.exclusive_cost >= _MIN_SORT_EXCLUSIVE_COST
                )
            )
            if not is_expensive:
                continue

            sort_cols = extract_sort_columns(node.sort_key)
            source_scan = find_nearest_relation_node(node)
            relation = source_scan.relation_name if source_scan else None
            table_indexes = context.index_metadata.get(relation, []) if relation else []
            covering_index = (
                find_covering_leading_index(table_indexes, sort_cols)
                if sort_cols
                else None
            )

            severity: SeverityLevel = (
                "high" if is_disk_spill or row_volume >= 25000 else "medium"
            )
            confidence = 0.72 if is_disk_spill else 0.65
            if sort_cols:
                confidence += 0.1
            if node.sort_method:
                confidence += 0.05
            confidence = clamp_confidence(confidence)

            sort_desc = (
                ", ".join(node.sort_key) if node.sort_key else "unspecified keys"
            )
            target_label = relation or "result stream"

            evidence: dict[str, Any] = {
                "node_ids": [node.node_id],
                "sort_key": node.sort_key,
                "sort_method": node.sort_method,
                "sort_space_type": node.sort_space_type,
                "sort_space_used_kb": node.sort_space_used_kb,
                "plan_rows": node.plan_rows,
                "actual_rows": node.actual_rows,
                "exclusive_cost": node.exclusive_cost,
                "cost_share_pct": node.cost_share_pct,
                "source_relation": relation,
                "matching_index_found": covering_index.index_name
                if covering_index
                else None,
            }

            if is_disk_spill:
                suggested = (
                    f"Investigate increasing session work_mem to avoid external disk sort "
                    f"({node.sort_space_used_kb or 'unknown'} kB) and evaluate an index aligned "
                    f"with ({', '.join(sort_cols or ['sort keys'])}) on {target_label}."
                )
            elif covering_index is None and relation and sort_cols:
                suggested = (
                    f"Consider a composite B-tree index on {relation} covering equality filters "
                    f"followed by ({', '.join(sort_cols)}) to enable ordered index scans or Top-N "
                    "elimination."
                )
            else:
                suggested = (
                    "Evaluate adding a selective WHERE filter or pushing LIMIT closer to an "
                    f"indexed scan on {target_label} to shrink the input fed into Sort "
                    f"({sort_desc})."
                )

            recommendations.append(
                OptimizationRecommendation(
                    rule_id=self.rule_id,
                    category="sorting",
                    severity=severity,
                    title=f"Expensive Sort on {target_label} ({sort_desc})",
                    explanation=(
                        f"Sort operator ({node.sort_method or 'planner estimated'}) processes "
                        f"~{row_volume:,} rows across [{sort_desc}] and contributes "
                        f"{node.cost_share_pct:.1f}% of total estimated plan cost."
                    ),
                    evidence=evidence,
                    suggested_action=suggested,
                    trade_offs=(
                        "Index-ordered plans eliminate sort buffers for narrow/LIMIT queries but "
                        "may add random heap fetches when many rows match, and higher work_mem "
                        "multiplies memory per active sort operation under concurrency."
                    ),
                    confidence_score=confidence,
                    dedupe_key=f"{target_label}:{','.join(sort_cols or node.sort_key)}",
                    relevance_score=compute_relevance_score(
                        severity, confidence, node.hotspot_score
                    ),
                )
            )

        if not recommendations:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="passed",
                reason="Sort operators present have low row counts and low cost impact.",
            )
        return RuleEvaluationResult(
            rule_id=self.rule_id,
            status="triggered",
            recommendations=recommendations,
        )
