"""Shared helper utilities and rule protocol for deterministic optimization rules."""

import re
from typing import Protocol

from analyzer.execution_plan.plan_tree import ExecutionPlanNode
from analyzer.optimizer.models import (
    IndexDefinition,
    OptimizationContext,
    RuleEvaluationResult,
)

_QUALIFIED_COL_RE = re.compile(
    r"\b([a-zA-Z_][a-zA-Z0-9_]*)\.([a-zA-Z_][a-zA-Z0-9_]*)\b"
)
_PLAIN_IDENT_RE = re.compile(r"\(([a-zA-Z_][a-zA-Z0-9_]*)(?:::[a-zA-Z0-9_ ]+)?\)")
_PG_NOISE_TOKENS = frozenset(
    {"text", "integer", "bigint", "numeric", "boolean", "date", "true", "false"}
)


class OptimizationRule(Protocol):
    """Protocol implemented by every independent optimization rule module."""

    rule_id: str

    def evaluate(self, context: OptimizationContext) -> RuleEvaluationResult:
        """Evaluate execution plan and AST metadata to produce evidence-backed findings."""
        ...


def extract_condition_columns(
    expression: str | None,
    *,
    relation_name: str | None = None,
    alias: str | None = None,
) -> list[str]:
    """Extract candidate column identifiers referenced in PostgreSQL EXPLAIN expressions."""
    if not expression:
        return []

    cols: list[str] = []
    target_prefixes = {
        p.lower() for p in (relation_name, alias) if isinstance(p, str) and p.strip()
    }

    for prefix, col in _QUALIFIED_COL_RE.findall(expression):
        col_lower = col.lower()
        if (
            prefix.lower() in target_prefixes or not target_prefixes
        ) and col_lower not in cols:
            cols.append(col_lower)

    for ident in _PLAIN_IDENT_RE.findall(expression):
        ident_lower = ident.lower()
        if ident_lower not in _PG_NOISE_TOKENS and ident_lower not in cols:
            cols.append(ident_lower)

    return cols


def extract_sort_columns(sort_keys: list[str]) -> list[str]:
    """Extract column names from PostgreSQL Sort Key strings (stripping ASC/DESC/NULLS)."""
    cols: list[str] = []
    for raw_key in sort_keys:
        cleaned = re.sub(
            r"\b(ASC|DESC|NULLS\s+FIRST|NULLS\s+LAST|USING\s+\S+)\b",
            "",
            raw_key,
            flags=re.IGNORECASE,
        )
        cleaned = cleaned.strip().strip("()")
        if "." in cleaned:
            cleaned = cleaned.split(".")[-1]
        if re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", cleaned):
            col_lower = cleaned.lower()
            if col_lower not in cols:
                cols.append(col_lower)
    return cols


def find_covering_leading_index(
    indexes: list[IndexDefinition],
    candidate_columns: list[str],
) -> IndexDefinition | None:
    """Return an existing index whose leading column matches any candidate column."""
    candidate_set = {c.lower() for c in candidate_columns}
    for idx in indexes:
        if idx.columns and idx.columns[0].lower() in candidate_set:
            return idx
    return None


def find_nearest_relation_node(node: ExecutionPlanNode) -> ExecutionPlanNode | None:
    """Walk descendants breadth-first to locate the nearest scan node with relation metadata."""
    queue = list(node.children)
    while queue:
        current = queue.pop(0)
        if current.relation_name:
            return current
        queue.extend(current.children)
    return None


def parse_index_columns_from_def(index_def: str) -> list[str]:
    """Extract ordered column names from a PostgreSQL pg_get_indexdef CREATE INDEX statement."""
    match = re.search(
        r"\(([^)]+)\)\s*(?:INCLUDE|WITH|TABLESPACE|WHERE|$)",
        index_def,
        flags=re.IGNORECASE,
    )
    if not match:
        return []
    raw_cols = match.group(1).split(",")
    parsed: list[str] = []
    for col in raw_cols:
        token = col.strip().split()[0].strip('"').lower()
        if token:
            parsed.append(token)
    return parsed


def extract_index_method_and_predicate(index_def: str) -> tuple[str, str | None]:
    """Extract PostgreSQL index access method (btree, gin, etc.) and partial WHERE clause."""
    method_match = re.search(
        r"\bUSING\s+([a-zA-Z0-9_]+)\b", index_def, flags=re.IGNORECASE
    )
    method = method_match.group(1).lower() if method_match else "btree"
    where_match = re.search(r"\)\s*WHERE\s+(.+)$", index_def, flags=re.IGNORECASE)
    predicate = (
        re.sub(r"\s+", " ", where_match.group(1)).strip().lower()
        if where_match
        else None
    )
    return method, predicate


def split_equality_and_range_columns(
    expression: str | None,
    *,
    relation_name: str | None = None,
    alias: str | None = None,
) -> tuple[list[str], list[str]]:
    """Heuristically classify equality vs range predicate columns from EXPLAIN condition strings."""
    if not expression:
        return [], []
    eq_cols: list[str] = []
    range_cols: list[str] = []
    # Split on top-level AND clauses for lightweight classification of PG EXPLAIN filters.
    clauses = re.split(r"\s+AND\s+", expression, flags=re.IGNORECASE)
    for clause in clauses:
        cols = extract_condition_columns(
            clause,
            relation_name=relation_name,
            alias=alias,
        )
        if not cols:
            continue
        if re.search(r"(?:>=|<=|(?<![!<>])>(?!=)|(?<![!<>])<(?!=))", clause):
            for c in cols:
                if c not in range_cols:
                    range_cols.append(c)
        elif re.search(r"(?:(?<![!<>])=(?!=)|\bANY\s*\()", clause, flags=re.IGNORECASE):
            for c in cols:
                if c not in eq_cols:
                    eq_cols.append(c)
    return eq_cols, range_cols
