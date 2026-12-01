"""Optimization rule implementations R1-R5 (Phase 3)."""

from analyzer.optimizer.rules.r1_indexing import RuleR1IndexingOpportunity
from analyzer.optimizer.rules.r2_sorting import RuleR2ExpensiveSort
from analyzer.optimizer.rules.r3_cardinality import RuleR3CardinalityMismatch
from analyzer.optimizer.rules.r4_nested_loop import RuleR4NestedLoopJoin
from analyzer.optimizer.rules.r5_buffer_reads import RuleR5HighBufferReads

__all__ = [
    "RuleR1IndexingOpportunity",
    "RuleR2ExpensiveSort",
    "RuleR3CardinalityMismatch",
    "RuleR4NestedLoopJoin",
    "RuleR5HighBufferReads",
]
