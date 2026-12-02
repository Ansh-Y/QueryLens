"""AST extraction helpers for PostgreSQL parse trees using pglast."""

from dataclasses import dataclass, field
from typing import Any

from pglast import ast, enums, visitors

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

_SUBLINK_LABELS: dict[int, str] = {
    int(enums.SubLinkType.EXISTS_SUBLINK): "EXISTS",
    int(enums.SubLinkType.ALL_SUBLINK): "ALL",
    int(enums.SubLinkType.ANY_SUBLINK): "ANY",
    int(enums.SubLinkType.ROWCOMPARE_SUBLINK): "ROWCOMPARE",
    int(enums.SubLinkType.EXPR_SUBLINK): "SCALAR",
    int(enums.SubLinkType.MULTIEXPR_SUBLINK): "MULTIEXPR",
    int(enums.SubLinkType.ARRAY_SUBLINK): "ARRAY",
}

_RANGE_OPERATORS: frozenset[str] = frozenset({">", "<", ">=", "<="})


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
    select_star_count: int = 0
    select_star_targets: list[str] = field(default_factory=list)
    has_offset: bool = False
    offset_value: int | None = None
    has_correlated_subquery: bool = False
    correlated_subqueries: list[dict[str, Any]] = field(default_factory=list)
    filter_predicates: list[dict[str, str]] = field(default_factory=list)
    order_by_columns: list[dict[str, str]] = field(default_factory=list)


class _SelectMetadataVisitor(visitors.Visitor):
    """Traverses a pglast AST to collect tables, columns, joins, and clause flags."""

    def __init__(self, root_stmt: ast.SelectStmt) -> None:
        self._root_stmt = root_stmt
        self.raw_tables: list[str] = []
        self.cte_names: list[str] = []
        self.alias_to_table: dict[str, str] = {}
        self.columns: list[str] = []
        self.joins: list[str] = []
        self.where_conditions_count = 0
        self.has_subquery = False
        self.has_order_by = False
        self.has_group_by = False
        self.has_aggregation = False
        self.has_distinct = False
        self.has_limit = False
        self.select_star_targets: list[str] = []
        self.has_offset = False
        self.offset_value: int | None = None
        self.raw_predicates: list[dict[str, str | None]] = []
        self.raw_order_by: list[dict[str, str | None]] = []

    @staticmethod
    def _append_unique(items: list[str], value: str) -> None:
        if value not in items:
            items.append(value)

    @staticmethod
    def _column_ref_parts(col_ref: ast.ColumnRef) -> list[str]:
        parts: list[str] = []
        for field_node in col_ref.fields or ():
            if isinstance(field_node, ast.A_Star):
                parts.append("*")
            elif hasattr(field_node, "sval") and field_node.sval:
                parts.append(str(field_node.sval))
        return parts

    def _record_predicate(
        self,
        expr_col: ast.ColumnRef,
        op_type: str,
        operator: str,
    ) -> None:
        parts = self._column_ref_parts(expr_col)
        if not parts or parts[-1] == "*":
            return
        qualifier = parts[-2].lower() if len(parts) >= 2 else None
        col_name = parts[-1].lower()
        self.raw_predicates.append(
            {
                "qualifier": qualifier,
                "column": col_name,
                "op_type": op_type,
                "operator": operator,
            }
        )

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
            rel_lower = node.relname.lower()
            self.alias_to_table.setdefault(rel_lower, rel_lower)
            if node.alias and node.alias.aliasname:
                self.alias_to_table[str(node.alias.aliasname).lower()] = rel_lower

    def visit_ColumnRef(self, _ancestors: Any, node: ast.ColumnRef) -> None:
        parts = self._column_ref_parts(node)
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

    def visit_A_Expr(self, ancestors: Any, node: ast.A_Expr) -> None:
        # Only inspect predicates appearing inside WHERE / JOIN ON clauses.
        ancestor_cursor = ancestors
        in_filter_context = False
        while ancestor_cursor is not None:
            parent_node = getattr(ancestor_cursor, "node", None)
            member = getattr(ancestor_cursor, "member", None)
            if isinstance(parent_node, ast.SelectStmt) and member == "whereClause":
                in_filter_context = True
                break
            if isinstance(parent_node, ast.JoinExpr) and member == "quals":
                in_filter_context = True
                break
            ancestor_cursor = getattr(ancestor_cursor, "parent", None)
        if not in_filter_context:
            return

        kind = int(node.kind) if node.kind is not None else 0
        col_node = (
            node.lexpr
            if isinstance(node.lexpr, ast.ColumnRef)
            else node.rexpr
            if isinstance(node.rexpr, ast.ColumnRef)
            else None
        )
        if col_node is None:
            return

        if kind == int(enums.A_Expr_Kind.AEXPR_IN):
            self._record_predicate(col_node, "equality", "IN")
            return
        if kind in (
            int(enums.A_Expr_Kind.AEXPR_BETWEEN),
            int(enums.A_Expr_Kind.AEXPR_BETWEEN_SYM),
        ):
            self._record_predicate(col_node, "range", "BETWEEN")
            return
        if kind == int(enums.A_Expr_Kind.AEXPR_OP):
            op_parts = [
                str(part.sval)
                for part in (node.name or ())
                if hasattr(part, "sval") and part.sval
            ]
            op = op_parts[-1] if op_parts else ""
            if op == "=":
                self._record_predicate(col_node, "equality", "=")
            elif op in _RANGE_OPERATORS:
                self._record_predicate(col_node, "range", op)

    def visit_SelectStmt(self, ancestors: Any, node: ast.SelectStmt) -> None:
        if node is not self._root_stmt and node.op == 0:
            self.has_subquery = True
        if node.whereClause is not None:
            self.where_conditions_count += 1
        if node.sortClause:
            self.has_order_by = True
            for sort_item in node.sortClause:
                if isinstance(sort_item, ast.SortBy) and isinstance(
                    sort_item.node, ast.ColumnRef
                ):
                    parts = self._column_ref_parts(sort_item.node)
                    if parts and parts[-1] != "*":
                        qualifier = parts[-2].lower() if len(parts) >= 2 else None
                        direction = (
                            "DESC"
                            if sort_item.sortby_dir is not None
                            and int(sort_item.sortby_dir)
                            == int(enums.SortByDir.SORTBY_DESC)
                            else "ASC"
                        )
                        self.raw_order_by.append(
                            {
                                "qualifier": qualifier,
                                "column": parts[-1].lower(),
                                "direction": direction,
                            }
                        )
        if node.groupClause or node.havingClause is not None:
            self.has_group_by = True
            self.has_aggregation = True
        if node.distinctClause:
            self.has_distinct = True
        if node.limitCount is not None or node.limitOffset is not None:
            self.has_limit = True
        if node.limitOffset is not None:
            self.has_offset = True
            if (
                isinstance(node.limitOffset, ast.A_Const)
                and not node.limitOffset.isnull
                and isinstance(node.limitOffset.val, ast.Integer)
                and node.limitOffset.val.ival is not None
            ):
                ival = int(node.limitOffset.val.ival)
                if self.offset_value is None or ival > self.offset_value:
                    self.offset_value = ival

        # Detect SELECT * / alias.* projections while ignoring EXISTS (SELECT * ...) idioms.
        parent = getattr(ancestors, "node", None)
        is_exists_subselect = isinstance(parent, ast.SubLink) and (
            int(parent.subLinkType) == int(enums.SubLinkType.EXISTS_SUBLINK)
            if parent.subLinkType is not None
            else False
        )
        if not is_exists_subselect:
            for target in node.targetList or ():
                if isinstance(target, ast.ResTarget) and isinstance(
                    target.val, ast.ColumnRef
                ):
                    parts = self._column_ref_parts(target.val)
                    if parts and "*" in parts:
                        self.select_star_targets.append(".".join(parts))


def _collect_direct_from_sources(
    from_items: tuple[Any, ...] | list[Any] | None,
) -> tuple[set[str], list[str], list[tuple[ast.RangeSubselect, set[str]]], list[Any]]:
    """Collect FROM aliases, physical tables, subselects, and JOIN quals of one SelectStmt."""
    sources: set[str] = set()
    tables: list[str] = []
    subselects: list[tuple[ast.RangeSubselect, set[str]]] = []
    join_quals: list[Any] = []

    def walk_from(item: Any) -> None:
        if isinstance(item, ast.RangeVar):
            if item.relname:
                rel_lower = str(item.relname).lower()
                tables.append(rel_lower)
                if item.alias and item.alias.aliasname:
                    sources.add(str(item.alias.aliasname).lower())
                else:
                    sources.add(rel_lower)
        elif isinstance(item, ast.RangeSubselect):
            subselects.append((item, set(sources)))
            if item.alias and item.alias.aliasname:
                sources.add(str(item.alias.aliasname).lower())
        elif isinstance(item, ast.RangeFunction):
            if item.alias and item.alias.aliasname:
                sources.add(str(item.alias.aliasname).lower())
        elif isinstance(item, ast.JoinExpr):
            walk_from(item.larg)
            walk_from(item.rarg)
            if item.quals is not None:
                join_quals.append(item.quals)

    for entry in from_items or ():
        walk_from(entry)

    return sources, tables, subselects, join_quals


def _collect_direct_qualified_refs_and_sublinks(
    node: Any,
    *,
    in_target_list: bool,
) -> tuple[list[tuple[str, str]], list[tuple[ast.SubLink, bool]]]:
    """Walk an expression without descending into nested SelectStmt scopes."""
    outer_candidates: list[tuple[str, str]] = []
    sublinks: list[tuple[ast.SubLink, bool]] = []

    def walk(cur: Any) -> None:
        if cur is None or isinstance(cur, (str, int, float, bool, bytes)):
            return
        if isinstance(cur, (list, tuple)):
            for item in cur:
                walk(item)
            return
        if isinstance(cur, ast.SelectStmt):
            return
        if isinstance(cur, ast.SubLink):
            sublinks.append((cur, in_target_list))
            if cur.testexpr is not None:
                walk(cur.testexpr)
            return
        if isinstance(cur, ast.ColumnRef):
            fields = cur.fields or ()
            if len(fields) >= 2:
                parts = [str(f.sval) for f in fields if hasattr(f, "sval") and f.sval]
                if len(parts) >= 2:
                    outer_candidates.append(
                        (parts[-2].lower(), f"{parts[-2]}.{parts[-1]}")
                    )
            return
        if isinstance(cur, ast.Node):
            for attr in getattr(cur, "__slots__", ()):
                walk(getattr(cur, attr))

    walk(node)
    return outer_candidates, sublinks


def _detect_correlated_subqueries(stmt: ast.SelectStmt) -> list[dict[str, Any]]:
    """Detect AST-correlated subqueries by comparing qualified refs to enclosing FROM scopes."""
    findings: list[dict[str, Any]] = []

    def visit_scope(
        cur_stmt: ast.SelectStmt,
        ancestor_sources: frozenset[str],
        in_target_list: bool,
        sublink_label: str | None,
    ) -> None:
        if cur_stmt.withClause:
            for cte in cur_stmt.withClause.ctes or ():
                if isinstance(cte, ast.CommonTableExpr) and isinstance(
                    cte.ctequery, ast.SelectStmt
                ):
                    visit_scope(cte.ctequery, frozenset(), False, None)

        if cur_stmt.op is not None and int(cur_stmt.op) != 0:
            if isinstance(cur_stmt.larg, ast.SelectStmt):
                visit_scope(
                    cur_stmt.larg, ancestor_sources, in_target_list, sublink_label
                )
            if isinstance(cur_stmt.rarg, ast.SelectStmt):
                visit_scope(
                    cur_stmt.rarg, ancestor_sources, in_target_list, sublink_label
                )
            return

        local_sources, local_tables, subselects, join_quals = (
            _collect_direct_from_sources(cur_stmt.fromClause)
        )
        visible_in_scope = ancestor_sources | frozenset(local_sources)

        for range_sub, preceding_sources in subselects:
            if isinstance(range_sub.subquery, ast.SelectStmt):
                sub_ancestors = (
                    ancestor_sources | frozenset(preceding_sources)
                    if range_sub.lateral
                    else frozenset()
                )
                visit_scope(
                    range_sub.subquery,
                    sub_ancestors,
                    False,
                    "LATERAL" if range_sub.lateral else None,
                )

        direct_refs: list[tuple[str, str]] = []
        child_sublinks: list[tuple[ast.SubLink, bool]] = []

        for expr_list, is_target in (
            (cur_stmt.targetList, True),
            (cur_stmt.whereClause, False),
            (cur_stmt.groupClause, False),
            (cur_stmt.havingClause, False),
            (cur_stmt.sortClause, False),
            (join_quals, False),
        ):
            refs, links = _collect_direct_qualified_refs_and_sublinks(
                expr_list,
                in_target_list=is_target,
            )
            direct_refs.extend(refs)
            child_sublinks.extend(links)

        if ancestor_sources:
            outer_refs = sorted(
                {
                    full_ref
                    for qualifier, full_ref in direct_refs
                    if qualifier in ancestor_sources and qualifier not in local_sources
                }
            )
            if outer_refs:
                findings.append(
                    {
                        "sublink_type": sublink_label or "SUBQUERY",
                        "outer_refs": outer_refs,
                        "inner_tables": sorted(set(local_tables)),
                        "in_target_list": in_target_list,
                    }
                )

        for sublink, link_in_target in child_sublinks:
            if isinstance(sublink.subselect, ast.SelectStmt):
                label = _SUBLINK_LABELS.get(
                    int(sublink.subLinkType) if sublink.subLinkType is not None else -1,
                    "SUBQUERY",
                )
                visit_scope(
                    sublink.subselect,
                    visible_in_scope,
                    link_in_target or in_target_list,
                    label,
                )

    visit_scope(stmt, frozenset(), False, None)
    return findings


def _resolve_table_name(
    qualifier: str | None,
    alias_to_table: dict[str, str],
    physical_tables: list[str],
) -> str:
    """Resolve an AST column qualifier or single-table column ref to a physical table."""
    if qualifier:
        return alias_to_table.get(qualifier.lower(), qualifier.lower())
    if len(physical_tables) == 1:
        return physical_tables[0].split(".")[-1].lower()
    return ""


def extract_select_details(stmt: ast.SelectStmt) -> ExtractedASTDetails:
    """Extract structural metadata from a validated single PostgreSQL SelectStmt AST."""
    visitor = _SelectMetadataVisitor(stmt)
    visitor(stmt)

    cte_set = {name.lower() for name in visitor.cte_names}
    physical_tables = [t for t in visitor.raw_tables if t.lower() not in cte_set]
    correlated = _detect_correlated_subqueries(stmt)

    filter_predicates = [
        {
            "table": _resolve_table_name(
                pred["qualifier"], visitor.alias_to_table, physical_tables
            ),
            "column": pred["column"] or "",
            "op_type": pred["op_type"] or "",
            "operator": pred["operator"] or "",
        }
        for pred in visitor.raw_predicates
    ]
    order_by_columns = [
        {
            "table": _resolve_table_name(
                item["qualifier"], visitor.alias_to_table, physical_tables
            ),
            "column": item["column"] or "",
            "direction": item["direction"] or "ASC",
        }
        for item in visitor.raw_order_by
    ]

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
        select_star_count=len(visitor.select_star_targets),
        select_star_targets=visitor.select_star_targets,
        has_offset=visitor.has_offset,
        offset_value=visitor.offset_value,
        has_correlated_subquery=len(correlated) > 0,
        correlated_subqueries=correlated,
        filter_predicates=filter_predicates,
        order_by_columns=order_by_columns,
    )
