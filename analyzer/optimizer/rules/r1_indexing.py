"""Rule R1: Potential indexing opportunity for selective sequential scan filters."""

from typing import Any

from analyzer.execution_plan.plan_tree import iter_preorder
from analyzer.optimizer.models import (
    OptimizationContext,
    OptimizationRecommendation,
    RuleEvaluationResult,
    SeverityLevel,
)
from analyzer.optimizer.rules.base import (
    extract_condition_columns,
    find_covering_leading_index,
)
from analyzer.optimizer.scoring import clamp_confidence, compute_relevance_score

_MIN_TABLE_ROWS_FOR_INDEX = 1000
_MIN_SCANNED_ROWS_NO_STATS = 500
_MAX_SELECTIVITY_FOR_INDEX = 0.45


class RuleR1IndexingOpportunity:
    """Detects selective filter predicates on sequential scans lacking matching indexes."""

    rule_id = "R1"

    def evaluate(self, context: OptimizationContext) -> RuleEvaluationResult:
        recommendations: list[OptimizationRecommendation] = []
        seq_nodes = [
            n for n in iter_preorder(context.plan.root) if n.node_type == "Seq Scan"
        ]

        if not seq_nodes:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="passed",
                reason="No sequential scan operators detected in execution plan.",
            )

        for node in seq_nodes:
            if not node.filter_condition or not node.relation_name:
                continue

            relation = node.relation_name
            table_stat = context.table_stats.get(relation)
            table_rows = table_stat.estimated_rows if table_stat else None

            # Skip small tables where sequential I/O outperforms B-tree lookups.
            if table_rows is not None and table_rows < _MIN_TABLE_ROWS_FOR_INDEX:
                continue

            removed = node.rows_removed_by_filter
            selectivity: float | None = None
            scanned_rows: int | None = table_rows

            if node.actual_rows is not None and removed is not None:
                total_seen = node.actual_rows + removed
                if total_seen > 0:
                    scanned_rows = total_seen
                    selectivity = node.actual_rows / total_seen
            elif table_rows is not None and table_rows > 0:
                selectivity = min(1.0, node.plan_rows / table_rows)

            if scanned_rows is not None and scanned_rows < _MIN_TABLE_ROWS_FOR_INDEX:
                continue

            if (
                scanned_rows is None
                and node.plan_rows < _MIN_SCANNED_ROWS_NO_STATS
                and node.exclusive_cost < 100.0
            ):
                continue

            # Do not suggest a standard B-tree index when filter matches a large fraction of rows.
            if selectivity is not None and selectivity > _MAX_SELECTIVITY_FOR_INDEX:
                continue

            filter_cols = extract_condition_columns(
                node.filter_condition,
                relation_name=relation,
                alias=node.alias,
            )
            if not filter_cols:
                continue

            table_indexes = context.index_metadata.get(relation, [])
            existing_index = find_covering_leading_index(table_indexes, filter_cols)
            if existing_index is not None:
                continue

            severity: SeverityLevel = "medium"
            if (table_rows or node.plan_rows) >= 50000 or node.cost_share_pct >= 40.0:
                severity = "high"

            confidence = 0.66
            if table_rows is not None:
                confidence += 0.12
            if selectivity is not None and selectivity <= 0.25:
                confidence += 0.1
            if context.index_metadata:
                confidence += 0.06
            confidence = clamp_confidence(confidence)

            cols_csv = ", ".join(filter_cols[:3])
            evidence: dict[str, Any] = {
                "node_ids": [node.node_id],
                "relation": relation,
                "filter_condition": node.filter_condition,
                "candidate_columns": filter_cols[:3],
                "plan_rows": node.plan_rows,
                "exclusive_cost": node.exclusive_cost,
                "cost_share_pct": node.cost_share_pct,
                "existing_indexes_checked": [idx.index_name for idx in table_indexes],
            }
            if table_rows is not None:
                evidence["table_estimated_rows"] = table_rows
            if selectivity is not None:
                evidence["estimated_selectivity"] = round(selectivity, 4)
            if removed is not None:
                evidence["rows_removed_by_filter"] = removed

            selectivity_note = (
                f" (~{selectivity * 100:.1f}% estimated selectivity)"
                if selectivity is not None
                else ""
            )
            size_note = (
                f" (~{table_rows:,} estimated rows)"
                if table_rows is not None
                else f" (estimated {node.plan_rows:,} output rows)"
            )

            recommendations.append(
                OptimizationRecommendation(
                    rule_id=self.rule_id,
                    category="indexing",
                    severity=severity,
                    title=f"Evaluate index on {relation}({cols_csv}) for selective Seq Scan",
                    explanation=(
                        f"Sequential Scan on '{relation}'{size_note} evaluates filter "
                        f"'{node.filter_condition}'{selectivity_note} and accounts for "
                        f"{node.cost_share_pct:.1f}% of estimated plan cost."
                    ),
                    evidence=evidence,
                    suggested_action=(
                        f"Benchmark adding a B-tree index on {relation}({cols_csv}) "
                        "(using CREATE INDEX CONCURRENTLY in production) and verify the planner "
                        "switches to an Index Scan or Bitmap Index Scan."
                    ),
                    trade_offs=(
                        "Indexes accelerate selective reads but add write amplification on "
                        "INSERT/UPDATE/DELETE, consume disk/shared-buffer cache, and may be ignored "
                        "by PostgreSQL if filter selectivity is low or expressions prevent index "
                        "usage."
                    ),
                    confidence_score=confidence,
                    dedupe_key=f"{relation}:{','.join(sorted(filter_cols[:3]))}",
                    relevance_score=compute_relevance_score(
                        severity, confidence, node.hotspot_score
                    ),
                )
            )

        if not recommendations:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="passed",
                reason="Sequential scans inspected do not meet selective indexing criteria.",
            )
        return RuleEvaluationResult(
            rule_id=self.rule_id,
            status="triggered",
            recommendations=recommendations,
        )
