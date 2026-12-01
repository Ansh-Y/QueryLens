"""AST-aware PostgreSQL SQL normalization and SHA-256 structural fingerprinting."""

import copy
import hashlib
from dataclasses import dataclass
from typing import Any

import pglast
from pglast import ast, enums, visitors
from pglast.parser import ParseError
from pglast.stream import RawStream


class FingerprintError(ValueError):
    """Raised when SQL cannot be parsed for structural fingerprinting."""


@dataclass(frozen=True)
class SQLFingerprint:
    """Normalized structural SQL template and its SHA-256 hex digest."""

    fingerprint: str
    normalized_template: str


def _is_positional_sort_or_group_const(ancestors: Any, node: ast.A_Const) -> bool:
    """Preserve integer positions in ORDER BY 1 / GROUP BY 1 so distinct positions stay distinct."""
    if node.isnull or not isinstance(node.val, ast.Integer):
        return False

    parent = ancestors.node
    member = ancestors.member
    if isinstance(parent, ast.SortBy) and member == "node":
        return True

    if isinstance(parent, tuple) and ancestors.parent is not None:
        grandparent = ancestors.parent.node
        grand_member = ancestors.parent.member
        if isinstance(grandparent, ast.SelectStmt) and grand_member == "groupClause":
            return True

    return False


class _LiteralNormalizer(visitors.Visitor):
    """Mutates a cloned pglast AST in place to replace literals with sequential $N params."""

    def __init__(self) -> None:
        self._counter = 0

    def _next_param(self) -> ast.ParamRef:
        self._counter += 1
        return ast.ParamRef(number=self._counter)

    def visit_A_Expr(self, _ancestors: Any, node: ast.A_Expr) -> None:
        # Collapse variable-length constant IN-lists (e.g. IN (1, 2) vs IN (10, 20, 30))
        # so structurally equivalent IN predicates share the same fingerprint.
        if (
            node.kind == enums.A_Expr_Kind.AEXPR_IN
            and isinstance(node.rexpr, tuple)
            and len(node.rexpr) > 0
            and all(isinstance(item, ast.A_Const) for item in node.rexpr)
        ):
            # Insert a placeholder ParamRef so subsequent visit_ParamRef assigns its index once.
            node.rexpr = (ast.ParamRef(number=0),)

    def visit_A_Const(self, ancestors: Any, node: ast.A_Const) -> ast.ParamRef | None:
        if _is_positional_sort_or_group_const(ancestors, node):
            return None
        return self._next_param()

    def visit_ParamRef(self, _ancestors: Any, _node: ast.ParamRef) -> ast.ParamRef:
        # Renumber user-supplied $1/$2 parameters consistently with normalized literals.
        return self._next_param()


def fingerprint_sql(sql: str) -> SQLFingerprint:
    """Compute a deterministic AST-normalized template and SHA-256 digest for SQL."""
    if not sql or not sql.strip():
        raise FingerprintError("Cannot fingerprint empty SQL.")

    try:
        parsed = pglast.parse_sql(sql)
    except ParseError as exc:
        raise FingerprintError(f"Invalid SQL syntax: {exc}") from exc

    if not parsed:
        raise FingerprintError(
            "Cannot fingerprint SQL containing only comments or whitespace."
        )

    # Clone parsed AST before rewriting literal nodes into ParamRef placeholders.
    cloned_stmts = copy.deepcopy(parsed)
    normalizer = _LiteralNormalizer()
    normalized_parts: list[str] = []

    for raw_stmt in cloned_stmts:
        if raw_stmt.stmt is None:
            continue
        stmt_tree = normalizer(raw_stmt.stmt)
        normalized_parts.append(str(RawStream()(stmt_tree)))

    normalized_template = "; ".join(normalized_parts)
    digest = hashlib.sha256(normalized_template.encode("utf-8")).hexdigest()

    return SQLFingerprint(
        fingerprint=digest,
        normalized_template=normalized_template,
    )
