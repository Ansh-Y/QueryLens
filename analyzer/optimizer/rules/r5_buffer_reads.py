"""Rule R5: High shared buffer reads and low cache hit efficiency."""

from typing import Any

from analyzer.execution_plan.plan_tree import iter_preorder
from analyzer.optimizer.models import (
    OptimizationContext,
    OptimizationRecommendation,
    RuleEvaluationResult,
    SeverityLevel,
)
from analyzer.optimizer.scoring import clamp_confidence, compute_relevance_score

_HIGH_READ_BLOCKS_THRESHOLD = 500
_LOW_HIT_RATIO_READ_MIN = 100
_MIN_ACCEPTABLE_HIT_RATIO = 0.85


class RuleR5HighBufferReads:
    """Evaluates shared buffer reads and hit ratios when EXPLAIN BUFFERS metrics exist."""

    rule_id = "R5"

    def evaluate(self, context: OptimizationContext) -> RuleEvaluationResult:
        nodes = list(iter_preorder(context.plan.root))
        nodes_with_buffers = [
            n
            for n in nodes
            if n.shared_read_blocks is not None or n.shared_hit_blocks is not None
        ]

        if not nodes_with_buffers:
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="insufficient_evidence",
                reason="Shared buffer statistics unavailable (requires EXPLAIN (ANALYZE, BUFFERS)).",
            )

        total_reads = sum(n.shared_read_blocks or 0 for n in nodes_with_buffers)
        total_hits = sum(n.shared_hit_blocks or 0 for n in nodes_with_buffers)
        total_blocks = total_reads + total_hits
        hit_ratio = (total_hits / total_blocks) if total_blocks > 0 else 1.0

        is_high_reads = total_reads >= _HIGH_READ_BLOCKS_THRESHOLD
        is_low_hit_ratio = (
            total_reads >= _LOW_HIT_RATIO_READ_MIN
            and hit_ratio < _MIN_ACCEPTABLE_HIT_RATIO
        )

        if not (is_high_reads or is_low_hit_ratio):
            return RuleEvaluationResult(
                rule_id=self.rule_id,
                status="passed",
                reason="Shared buffer reads and cache hit ratio are within normal bounds.",
            )

        top_reader = max(nodes_with_buffers, key=lambda n: n.shared_read_blocks or 0)
        read_mib = round((total_reads * 8192) / (1024 * 1024), 2)
        severity: SeverityLevel = "high" if total_reads >= 2500 else "medium"
        confidence = clamp_confidence(0.76 + (0.14 if total_reads >= 2500 else 0.0))

        evidence: dict[str, Any] = {
            "node_ids": [top_reader.node_id],
            "total_shared_read_blocks": total_reads,
            "total_shared_hit_blocks": total_hits,
            "estimated_read_mib": read_mib,
            "cache_hit_ratio": round(hit_ratio, 4),
            "top_reader_node": top_reader.node_type,
            "top_reader_relation": top_reader.relation_name,
            "top_reader_blocks": top_reader.shared_read_blocks or 0,
        }

        target = top_reader.relation_name or top_reader.node_type
        rec = OptimizationRecommendation(
            rule_id=self.rule_id,
            category="io",
            severity=severity,
            title=f"High shared buffer reads ({total_reads:,} blocks / {read_mib:.2f} MiB)",
            explanation=(
                f"Execution read {total_reads:,} 8 KiB blocks from disk/OS page cache "
                f"(cache hit ratio {hit_ratio * 100:.1f}%), led by {top_reader.node_type} on "
                f"'{target}'."
            ),
            evidence=evidence,
            suggested_action=(
                f"Reduce pages scanned on '{target}' via selective predicate indexes, narrower "
                "column projections, or covering indexes (INCLUDE) for Index Only Scans; verify "
                "whether cold buffers explain the first run."
            ),
            trade_offs=(
                "Warming shared_buffers or adding covering indexes reduces physical reads on hot "
                "queries, but covering indexes increase tuple width, memory footprint, and write "
                "maintenance cost."
            ),
            confidence_score=confidence,
            dedupe_key=f"buffers:{target}",
            relevance_score=compute_relevance_score(
                severity, confidence, top_reader.hotspot_score
            ),
        )

        return RuleEvaluationResult(
            rule_id=self.rule_id,
            status="triggered",
            recommendations=[rec],
        )
