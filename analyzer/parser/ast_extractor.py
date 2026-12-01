"""AST extraction helpers for PostgreSQL parse trees using pglast."""

from dataclasses import dataclass, field
from typing import Any

from pglast import ast, visitors

AGGREGATE_FUNCTION_NAMES: frozenset[str] = frozenset(
    {
        "avg",
        "bit_and",
        "bit_or",
        "bit_xor",
        "bool_and",
        "bool_or",
        "count",
        "every",
        "json_agg",
        "json_object_agg",
        "jsonb_agg",
        "jsonb_object_agg",
        "max",
        "min",
        "stddev",
        "stddev_pop",
        "stddev_samp",
        "string_agg",
        "sum",
        "var_pop",
        "var_samp",
        "variance",
        "array_agg",
    }
)

_JOIN_TYPE_LABELS: dict[int, str] = {
    0: "INNER",
    1: "LEFT",
    2: "FULL",
    3: "RIGHT",
}


@dataclass(frozen=True)
class ExtractedASTDetails:
    """Detailed structural elements extracted from a validated PostgreSQL SELECT AST."""

    tables: list[str] = field(default_factory=list)
    cte_names: list[str] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    joins: list[str] = field(default_factory=list)
    where_conditions_count: int = 0
    has_joins: bool = False
    has_subquery: bool = False
    has_order_by: bool = False
    has_group_by: bool = False
    has_aggregation: bool = False
    has_distinct: bool = False
    has_limit: bool = False


class _SelectMetadataVisitor(visitors.Visitor):
    """Traverses a pglast AST to collect tables, columns, joins, and clause flags."""

    def __init__(self, root_stmt: ast.SelectStmt) -> None:
        self._root_stmt = root_stmt
        self.raw_tables: list[str] = []
        self.cte_names: list[str] = []
        self.columns: list[str] = []
        self.joins: list[str] = []
        self.where_conditions_count = 0
        self.has_subquery = False
        self.has_order_by = False
        self.has_group_by = False
        self.has_aggregation = False
        self.has_distinct = False
        self.has_limit = False

    @staticmethod
    def _append_unique(items: list[str], value: str) -> None:
        if value not in items:
            items.append(value)

    def visit_CommonTableExpr(self, _ancestors: Any, node: ast.CommonTableExpr) -> None:
        if node.ctename:
            self._append_unique(self.cte_names, node.ctename)
            self.has_subquery = True

    def visit_RangeVar(self, _ancestors: Any, node: ast.RangeVar) -> None:
        if node.relname:
            qualified = (
                f"{node.schemaname}.{node.relname}" if node.schemaname else node.relname
            )
            self._append_unique(self.raw_tables, qualified)

    def visit_ColumnRef(self, _ancestors: Any, node: ast.ColumnRef) -> None:
        parts: list[str] = []
        for field_node in node.fields or ():
            if isinstance(field_node, ast.A_Star):
                parts.append("*")
            elif hasattr(field_node, "sval") and field_node.sval:
                parts.append(str(field_node.sval))
        if parts:
            self._append_unique(self.columns, ".".join(parts))

    def visit_JoinExpr(self, _ancestors: Any, node: ast.JoinExpr) -> None:
        jointype_val = int(node.jointype) if node.jointype is not None else 0
        label = _JOIN_TYPE_LABELS.get(jointype_val, "JOIN")
        self.joins.append(label)

    def visit_SubLink(self, _ancestors: Any, _node: ast.SubLink) -> None:
        self.has_subquery = True

    def visit_RangeSubselect(self, _ancestors: Any, _node: ast.RangeSubselect) -> None:
        self.has_subquery = True

    def visit_FuncCall(self, _ancestors: Any, node: ast.FuncCall) -> None:
        names = [
            str(part.sval).lower()
            for part in (node.funcname or ())
            if hasattr(part, "sval")
        ]
        func_name = names[-1] if names else ""
        if node.agg_star or func_name in AGGREGATE_FUNCTION_NAMES:
            self.has_aggregation = True

    def visit_SelectStmt(self, _ancestors: Any, node: ast.SelectStmt) -> None:
        if node is not self._root_stmt and node.op == 0:
            self.has_subquery = True
        if node.whereClause is not None:
            self.where_conditions_count += 1
        if node.sortClause:
            self.has_order_by = True
        if node.groupClause or node.havingClause is not None:
            self.has_group_by = True
            self.has_aggregation = True
        if node.distinctClause:
            self.has_distinct = True
        if node.limitCount is not None or node.limitOffset is not None:
            self.has_limit = True


def extract_select_details(stmt: ast.SelectStmt) -> ExtractedASTDetails:
    """Extract structural metadata from a validated single PostgreSQL SelectStmt AST."""
    visitor = _SelectMetadataVisitor(stmt)
    visitor(stmt)

    cte_set = {name.lower() for name in visitor.cte_names}
    physical_tables = [t for t in visitor.raw_tables if t.lower() not in cte_set]

    return ExtractedASTDetails(
        tables=physical_tables,
        cte_names=visitor.cte_names,
        columns=visitor.columns,
        joins=visitor.joins,
        where_conditions_count=visitor.where_conditions_count,
        has_joins=len(visitor.joins) > 0,
        has_subquery=visitor.has_subquery,
        has_order_by=visitor.has_order_by,
        has_group_by=visitor.has_group_by,
        has_aggregation=visitor.has_aggregation,
        has_distinct=visitor.has_distinct,
        has_limit=visitor.has_limit,
    )
