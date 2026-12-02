"""Optimization rule implementations R1-R10."""

from analyzer.optimizer.rules.r1_indexing import RuleR1IndexingOpportunity
from analyzer.optimizer.rules.r2_sorting import RuleR2ExpensiveSort
from analyzer.optimizer.rules.r3_cardinality import RuleR3CardinalityMismatch
from analyzer.optimizer.rules.r4_nested_loop import RuleR4NestedLoopJoin
from analyzer.optimizer.rules.r5_buffer_reads import RuleR5HighBufferReads
from analyzer.optimizer.rules.r6_repeated_fingerprints import (
    RuleR6RepeatedExpensiveFingerprints,
)
from analyzer.optimizer.rules.r7_select_star import RuleR7SelectStar
from analyzer.optimizer.rules.r8_correlated_subquery import RuleR8CorrelatedSubquery
from analyzer.optimizer.rules.r9_large_offset import RuleR9LargeOffset
from analyzer.optimizer.rules.r10_unsuitable_indexes import RuleR10UnsuitableIndexDesign

__all__ = [
    "RuleR1IndexingOpportunity",
    "RuleR2ExpensiveSort",
    "RuleR3CardinalityMismatch",
    "RuleR4NestedLoopJoin",
    "RuleR5HighBufferReads",
    "RuleR6RepeatedExpensiveFingerprints",
    "RuleR7SelectStar",
    "RuleR8CorrelatedSubquery",
    "RuleR9LargeOffset",
    "RuleR10UnsuitableIndexDesign",
]
