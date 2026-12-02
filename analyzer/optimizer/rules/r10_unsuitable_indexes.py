"""Rule R10: Unsuitable index design (redundant indexes, column order mismatch, missing composites)."""

from typing import Any

from analyzer.execution_plan.plan_tree import ExecutionPlanNode, iter_preorder
from analyzer.optimizer.models import (
    IndexDefinition,
    OptimizationContext,
    OptimizationRecommendation,
    RuleEvaluationResult,
    SeverityLevel,
)
from analyzer.optimizer.rules.base import (
    extract_index_method_and_predicate,
    extract_sort_columns,
    split_equality_and_range_columns,
)
from analyzer.optimizer.scoring import clamp_confidence, compute_relevance_score

_MIN_TABLE_ROWS_FOR_COMPOSITE = 1000
_MIN_DISCARDED_ROWS_FOR_INDEX_GAP = 200


def _collect_table_query_signals(
    context: OptimizationContext,
) -> dict[str, dict[str, Any]]:
    """Aggregate equality filters, range filters, ORDER BY columns, and scan nodes per table."""
    signals: dict[str, dict[str, Any]] = {}

    def entry(tbl: str) -> dict[str, Any]:
        return signals.setdefault(
            tbl,
            {
                "eq_cols": [],
                "range_cols": [],
                "sort_cols": [],
                "scan_nodes": [],
                "used_indexes": set(),
            },
        )

    def add_unique(target: list[str], col: str) -> None:
        if col and col not in target:
            target.append(col)

    all_nodes = list(iter_preorder(context.plan.root))
    sort_nodes = [n for n in all_nodes if n.node_type == "Sort"]

    for node in all_nodes:
        if not node.relation_name:
            continue
        tbl = node.relation_name.split(".")[-1].lower()
        info = entry(tbl)
        info["scan_nodes"].append(node)
        if node.index_name:
            info["used_indexes"].add(node.index_name)

        for cond in (node.index_cond, node.filter_condition):
            eq_c, rng_c = split_equality_and_range_columns(
                cond,
                relation_name=node.relation_name,
                alias=node.alias,
            )
            for col in eq_c:
                add_unique(info["eq_cols"], col)
            for col in rng_c:
                add_unique(info["range_cols"], col)

    meta = context.sql_metadata
    if meta is not None:
        for pred in meta.filter_predicates:
            tbl = pred.get("table", "").lower()
            col = pred.get("column", "").lower()
            op_type = pred.get("op_type", "")
            if not tbl or not col:
                continue
            info = entry(tbl)
            if op_type == "equality":
                add_unique(info["eq_cols"], col)
            elif op_type == "range":
                add_unique(info["range_cols"], col)

        for ob in meta.order_by_columns:
            tbl = ob.get("table", "").lower()
            col = ob.get("column", "").lower()
            if tbl and col:
                add_unique(entry(tbl)["sort_cols"], col)

    if sort_nodes and len(signals) == 1:
        sole_table = next(iter(signals))
        for s_node in sort_nodes:
            for col in extract_sort_columns(s_node.sort_key):
                add_unique(signals[sole_table]["sort_cols"], col)

    return signals


def _detect_redundant_indexes(
    rule_id: str,
    table_name: str,
    indexes: list[IndexDefinition],
) -> list[OptimizationRecommendation]:
    """Identify duplicate or strict-prefix non-unique B-tree indexes on the same table."""
    recs: list[OptimizationRecommendation] = []
    parsed_meta: list[tuple[IndexDefinition, str, str | None]] = [
        (idx, *extract_index_method_and_predicate(idx.index_def)) for idx in indexes
    ]

    for idx_a, method_a, pred_a in parsed_meta:
        if method_a != "btree" or not idx_a.columns:
            continue
        for idx_b, method_b, pred_b in parsed_meta:
            if (
                idx_a.index_name == idx_b.index_name
                or method_b != "btree"
                or not idx_b.columns
            ):
                continue
            if pred_a != pred_b:
                continue
            if len(idx_a.columns) > len(idx_b.columns):
                continue

            is_prefix = idx_b.columns[: len(idx_a.columns)] == idx_a.columns
            if not is_prefix:
                continue

            # Never flag a narrower UNIQUE index as redundant with a wider index, because it enforces uniqueness.
            if idx_a.is_unique and len(idx_a.columns) < len(idx_b.columns):
                continue
            # Avoid symmetric duplicate emission when column lists are identical.
            if idx_a.columns == idx_b.columns and idx_a.index_name > idx_b.index_name:
                continue

            severity: SeverityLevel = (
                "medium" if idx_a.columns == idx_b.columns else "low"
            )
            confidence = clamp_confidence(
                0.9 if idx_a.columns == idx_b.columns else 0.78
            )
            cols_a = ", ".join(idx_a.columns)
            cols_b = ", ".join(idx_b.columns)

            recs.append(
                OptimizationRecommendation(
                    rule_id=rule_id,
                    category="index_design",
                    severity=severity,
                    title=f"Potentially redundant index {idx_a.index_name} on {table_name}({cols_a})",
                    explanation=(
                        f"Index '{idx_a.index_name}' on {table_name}({cols_a}) shares the same "
                        f"leading B-tree prefix and predicate as '{idx_b.index_name}' on "
                        f"{table_name}({cols_b}). Maintaining overlapping B-tree indexes forces "
                        "duplicate write updates and extra buffer/disk consumption."
                    ),
                    evidence={
                        "defect_type": "redundant_index",
                        "table": table_name,
                        "redundant_index": idx_a.index_name,
                        "redundant_columns": idx_a.columns,
                        "covering_index": idx_b.index_name,
                        "covering_columns": idx_b.columns,
                        "partial_predicate": pred_a,
                    },
                    suggested_action=(
                        f"Verify pg_stat_user_indexes usage counters and workload queries for "
                        f"'{idx_a.index_name}'; if unused independently and not backing a constraint, "
                        "test removing it with DROP INDEX CONCURRENTLY in staging first."
                    ),
                    trade_offs=(
                        "Dropping a redundant index saves INSERT/UPDATE/DELETE write overhead, vacuum "
                        "maintenance, and storage, though a narrower index has smaller per-page fanout "
                        "when queried strictly on its single column."
                    ),
                    confidence_score=confidence,
                    dedupe_key=f"redundant:{table_name}:{idx_a.index_name}:{idx_b.index_name}",
                    relevance_score=compute_relevance_score(severity, confidence, 0.35),
                )
            )
            break

    return recs


def _recommended_composite_order(
    eq_cols: list[str],
    sort_cols: list[str],
    range_cols: list[str],
) -> list[str]:
    """Order B-tree composite columns using Equality -> Sort -> Range selectivity heuristic."""
    ordered: list[str] = []
    for group in (eq_cols, sort_cols, range_cols):
        for col in group:
            if col not in ordered:
                ordered.append(col)
    return ordered[:4]


class RuleR10UnsuitableIndexDesign:
    """Evaluates existing index metadata against predicates/sorts without auto-executing DDL."""

    rule_id = "R10"

    def evaluate(self, context: OptimizationContext) -> RuleEvaluationResult:
        if not context.index_metadata:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="insufficient_evidence",
                reason=(
                    "Index catalog metadata not provided; cannot inspect existing index design, "
                    "redundancy, or composite column ordering."
                ),
            )

        recommendations: list[OptimizationRecommendation] = []
        signals = _collect_table_query_signals(context)

        candidate_tables = sorted(
            {tbl for tbl in signals if tbl in context.index_metadata}
            or set(context.index_metadata.keys())
        )

        for table_name in candidate_tables:
            indexes = context.index_metadata.get(table_name, [])
            if not indexes:
                continue

            recommendations.extend(
                _detect_redundant_indexes(self.rule_id, table_name, indexes)
            )

            sig = signals.get(table_name)
            if not sig:
                continue

            eq_cols: list[str] = sig["eq_cols"]
            range_cols: list[str] = sig["range_cols"]
            sort_cols: list[str] = sig["sort_cols"]
            scan_nodes: list[ExecutionPlanNode] = sig["scan_nodes"]

            table_stat = context.table_stats.get(table_name)
            table_rows = table_stat.estimated_rows if table_stat else None
            total_discarded = sum(n.rows_removed_by_filter or 0 for n in scan_nodes)
            peak_cost_share = max((n.cost_share_pct for n in scan_nodes), default=0.0)
            has_sort = context.plan.metrics.has_sort
            node_ids = [n.node_id for n in scan_nodes] or [context.plan.root.node_id]

            # Check 2: Existing composite B-tree index orders range predicate ahead of equality predicate.
            mismatched_found = False
            if eq_cols and range_cols:
                for idx in indexes:
                    method, _pred = extract_index_method_and_predicate(idx.index_def)
                    if method != "btree" or len(idx.columns) < 2:
                        continue
                    leading = idx.columns[0].lower()
                    secondary = {c.lower() for c in idx.columns[1:]}
                    matching_eq = [c for c in eq_cols if c in secondary]
                    if leading in range_cols and leading not in eq_cols and matching_eq:
                        ideal_order = _recommended_composite_order(
                            eq_cols, sort_cols, range_cols
                        )
                        ideal_csv = ", ".join(ideal_order)
                        actual_csv = ", ".join(idx.columns)
                        severity: SeverityLevel = (
                            "high"
                            if (table_rows or 0) >= 50000
                            or total_discarded >= 1000
                            or peak_cost_share >= 35.0
                            else "medium"
                        )
                        confidence = clamp_confidence(0.84 if table_rows else 0.76)
                        recommendations.append(
                            OptimizationRecommendation(
                                rule_id=self.rule_id,
                                category="index_design",
                                severity=severity,
                                title=(
                                    f"Index {idx.index_name} places range column '{leading}' ahead "
                                    f"of equality column(s)"
                                ),
                                explanation=(
                                    f"Existing index '{idx.index_name}' on {table_name}({actual_csv}) "
                                    f"leads with range-filtered column '{leading}' before equality "
                                    f"filter '{matching_eq[0]}'. Because B-tree range scans prevent "
                                    "tight seeks on trailing columns, PostgreSQL must scan a wider range "
                                    "and re-filter rows."
                                ),
                                evidence={
                                    "defect_type": "mismatched_column_order",
                                    "table": table_name,
                                    "existing_index": idx.index_name,
                                    "existing_columns": idx.columns,
                                    "equality_columns": eq_cols,
                                    "range_columns": range_cols,
                                    "recommended_order": ideal_order,
                                    "table_estimated_rows": table_rows,
                                    "rows_removed_by_filter": total_discarded,
                                    "node_ids": node_ids,
                                },
                                suggested_action=(
                                    f"Evaluate a composite B-tree index on {table_name}({ideal_csv}) "
                                    "(Equality -> Sort -> Range) using CREATE INDEX CONCURRENTLY and "
                                    "confirm via EXPLAIN before retiring redundant indexes."
                                ),
                                trade_offs=(
                                    "Adding a reordered composite index increases write amplification on "
                                    "INSERT/UPDATE/DELETE, consumes disk and buffer cache, and may be skipped "
                                    "unless the old index is retired after validation."
                                ),
                                confidence_score=confidence,
                                dedupe_key=f"order:{table_name}:{idx.index_name}",
                                relevance_score=compute_relevance_score(
                                    severity, confidence, peak_cost_share / 100.0
                                ),
                            )
                        )
                        mismatched_found = True
                        break

            if mismatched_found:
                continue

            # Check 3: Partial single-column/narrow index coverage with leftover filter or sort work.
            # Never emit merely because a Seq Scan exists; require existing partial index match + extra predicate/sort
            # AND sufficient size/discard/sort cost evidence.
            combined_needed = _recommended_composite_order(
                eq_cols, sort_cols, range_cols
            )
            if len(combined_needed) < 2:
                continue

            if any(
                idx.columns[: len(combined_needed)] == combined_needed
                or (
                    idx.columns[: len(eq_cols)] == eq_cols
                    and all(c in idx.columns for c in combined_needed)
                )
                for idx in indexes
            ):
                continue

            partial_covering_idx = next(
                (
                    idx
                    for idx in indexes
                    if idx.columns
                    and idx.columns[0].lower() in set(eq_cols + range_cols)
                    and len(idx.columns) < len(combined_needed)
                ),
                None,
            )
            if partial_covering_idx is None:
                continue

            has_post_index_filter_or_sort = any(
                n.node_type in {"Index Scan", "Bitmap Index Scan", "Index Only Scan"}
                and bool(n.filter_condition)
                for n in scan_nodes
            ) or (has_sort and len(sort_cols) > 0 and len(eq_cols) > 0)

            sufficient_impact = (
                total_discarded >= _MIN_DISCARDED_ROWS_FOR_INDEX_GAP
                or has_post_index_filter_or_sort
                or (
                    table_rows is not None
                    and table_rows >= _MIN_TABLE_ROWS_FOR_COMPOSITE
                    and (
                        peak_cost_share >= 25.0
                        or context.plan.metrics.total_cost >= 200.0
                    )
                )
            )
            if not sufficient_impact:
                continue

            ideal_csv = ", ".join(combined_needed)
            severity = (
                "high"
                if total_discarded >= 2000
                or ((table_rows or 0) >= 50000 and peak_cost_share >= 35.0)
                else "medium"
            )
            confidence = clamp_confidence(
                0.75
                + (0.08 if table_rows else 0.0)
                + (0.06 if total_discarded > 0 else 0.0)
            )

            recommendations.append(
                OptimizationRecommendation(
                    rule_id=self.rule_id,
                    category="index_design",
                    severity=severity,
                    title=f"Evaluate composite index {table_name}({ideal_csv}) beyond {partial_covering_idx.index_name}",
                    explanation=(
                        f"Existing index '{partial_covering_idx.index_name}' covers only "
                        f"({', '.join(partial_covering_idx.columns)}), leaving additional predicates or "
                        f"ORDER BY columns ({', '.join(c for c in combined_needed if c not in partial_covering_idx.columns)}) "
                        "to be filtered on heap rows or sorted separately."
                    ),
                    evidence={
                        "defect_type": "missing_composite_extension",
                        "table": table_name,
                        "existing_partial_index": partial_covering_idx.index_name,
                        "existing_columns": partial_covering_idx.columns,
                        "equality_columns": eq_cols,
                        "sort_columns": sort_cols,
                        "range_columns": range_cols,
                        "recommended_composite_columns": combined_needed,
                        "table_estimated_rows": table_rows,
                        "rows_removed_by_filter": total_discarded,
                        "node_ids": node_ids,
                    },
                    suggested_action=(
                        f"Benchmark a composite index on {table_name}({ideal_csv}) ordered "
                        "Equality -> Sort -> Range using CREATE INDEX CONCURRENTLY; inspect EXPLAIN "
                        "to confirm heap re-filters or Sort nodes are eliminated."
                    ),
                    trade_offs=(
                        "Composite indexes increase write overhead on INSERT/UPDATE/DELETE, consume "
                        "storage and shared buffers, and are beneficial only if predicate selectivity "
                        "and query frequency justify maintenance cost."
                    ),
                    confidence_score=confidence,
                    dedupe_key=f"composite:{table_name}:{','.join(combined_needed)}",
                    relevance_score=compute_relevance_score(
                        severity, confidence, peak_cost_share / 100.0
                    ),
                )
            )

        if not recommendations:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="passed",
                reason="Existing index definitions align cleanly with inspected predicates and sorts.",
            )

        return RuleEvaluationResult(
            rule_id=self.rule_id,
            status="triggered",
            recommendations=recommendations,
        )
