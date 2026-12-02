"""PostgreSQL AST-based SQL validator and metadata extractor built on pglast."""

from dataclasses import dataclass, field
from typing import Any

import pglast
from pglast import ast, visitors
from pglast.parser import ParseError
from pglast.stream import RawStream

from analyzer.parser.ast_extractor import extract_select_details

# Conservative allowlist of read-only analytical/scalar PostgreSQL functions.
SAFE_SQL_FUNCTIONS: frozenset[str] = frozenset(
    {
        # Aggregates & window functions
        "avg",
        "bit_and",
        "bit_or",
        "bit_xor",
        "bool_and",
        "bool_or",
        "count",
        "dense_rank",
        "every",
        "first_value",
        "json_agg",
        "json_object_agg",
        "jsonb_agg",
        "jsonb_object_agg",
        "lag",
        "last_value",
        "lead",
        "max",
        "min",
        "nth_value",
        "ntile",
        "percent_rank",
        "rank",
        "row_number",
        "stddev",
        "stddev_pop",
        "stddev_samp",
        "string_agg",
        "sum",
        "var_pop",
        "var_samp",
        "variance",
        "array_agg",
        # Conditionals & comparisons
        "coalesce",
        "greatest",
        "least",
        "nullif",
        # Math
        "abs",
        "ceil",
        "ceiling",
        "div",
        "exp",
        "floor",
        "ln",
        "log",
        "log10",
        "mod",
        "power",
        "round",
        "sign",
        "sqrt",
        "trunc",
        # String
        "btrim",
        "char_length",
        "character_length",
        "concat",
        "concat_ws",
        "initcap",
        "left",
        "length",
        "lower",
        "lpad",
        "ltrim",
        "octet_length",
        "position",
        "replace",
        "reverse",
        "right",
        "rpad",
        "rtrim",
        "split_part",
        "strpos",
        "substr",
        "substring",
        "trim",
        "upper",
        # Date / time
        "age",
        "clock_timestamp",
        "current_date",
        "current_time",
        "current_timestamp",
        "date_part",
        "date_trunc",
        "extract",
        "isfinite",
        "localtime",
        "localtimestamp",
        "make_date",
        "make_interval",
        "make_timestamp",
        "now",
        "statement_timestamp",
        "to_char",
        "to_date",
        "to_timestamp",
        "transaction_timestamp",
        # JSON / array read-only helpers
        "array_length",
        "cardinality",
        "json_array_length",
        "json_build_object",
        "json_typeof",
        "jsonb_array_length",
        "jsonb_build_object",
        "jsonb_typeof",
        "to_json",
        "to_jsonb",
    }
)

DISALLOWED_FUNCTIONS: frozenset[str] = frozenset(
    {
        "currval",
        "dblink",
        "dblink_connect",
        "dblink_exec",
        "lastval",
        "lo_export",
        "lo_import",
        "lo_unlink",
        "nextval",
        "pg_advisory_lock",
        "pg_advisory_lock_shared",
        "pg_advisory_xact_lock",
        "pg_cancel_backend",
        "pg_current_wal_lsn",
        "pg_ls_dir",
        "pg_read_binary_file",
        "pg_read_file",
        "pg_reload_conf",
        "pg_rotate_logfile",
        "pg_sleep",
        "pg_sleep_for",
        "pg_sleep_until",
        "pg_stat_file",
        "pg_terminate_backend",
        "pg_try_advisory_lock",
        "query_to_xml",
        "set_config",
        "setval",
    }
)

BLOCKED_CATALOG_TABLES: frozenset[str] = frozenset(
    {
        "pg_authid",
        "pg_hba_file_rules",
        "pg_proc",
        "pg_roles",
        "pg_settings",
        "pg_shadow",
        "pg_stat_activity",
        "pg_stat_replication",
        "pg_user",
    }
)

_DML_NODES = (ast.InsertStmt, ast.UpdateStmt, ast.DeleteStmt, ast.MergeStmt)
_DDL_NODES = (
    ast.AlterTableStmt,
    ast.CreateStmt,
    ast.CreateTableAsStmt,
    ast.DropStmt,
    ast.IndexStmt,
    ast.TruncateStmt,
    ast.ViewStmt,
)
_DISALLOWED_EMBEDDED_NODES = (
    *_DML_NODES,
    *_DDL_NODES,
    ast.CallStmt,
    ast.CopyStmt,
    ast.DeallocateStmt,
    ast.DoStmt,
    ast.ExecuteStmt,
    ast.ExplainStmt,
    ast.GrantStmt,
    ast.IntoClause,
    ast.LockStmt,
    ast.LockingClause,
    ast.PrepareStmt,
    ast.TransactionStmt,
    ast.VariableSetStmt,
)


@dataclass(frozen=True)
class ValidationErrorDetail:
    """Structured SQL validation error returned to API callers and UI."""

    code: str
    message: str
    location: int | None = None


@dataclass(frozen=True)
class ParsedSQLMetadata:
    """Structured metadata extracted from a validated PostgreSQL SELECT statement."""

    statement_type: str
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


@dataclass(frozen=True)
class SQLValidationResult:
    """Outcome of AST validation and metadata extraction for a SQL query."""

    is_valid: bool
    normalized_sql: str | None = None
    metadata: ParsedSQLMetadata | None = None
    errors: list[ValidationErrorDetail] = field(default_factory=list)


class _SecurityPolicyVisitor(visitors.Visitor):
    """Walks the full AST to reject mutating constructs, locks, and unsafe functions."""

    def __init__(self) -> None:
        self.errors: list[ValidationErrorDetail] = []

    def visit(self, _ancestors: Any, node: Any) -> None:
        if isinstance(node, _DISALLOWED_EMBEDDED_NODES):
            if isinstance(node, ast.LockingClause):
                self.errors.append(
                    ValidationErrorDetail(
                        code="LOCKING_CLAUSE_NOT_ALLOWED",
                        message="Row-locking clauses (FOR UPDATE / FOR SHARE) are not allowed.",
                    )
                )
            elif isinstance(node, ast.IntoClause):
                self.errors.append(
                    ValidationErrorDetail(
                        code="SELECT_INTO_NOT_ALLOWED",
                        message="SELECT ... INTO table creation is not allowed.",
                    )
                )
            else:
                self.errors.append(
                    ValidationErrorDetail(
                        code="DISALLOWED_EMBEDDED_STATEMENT",
                        message=(
                            f"Unsupported or mutating AST construct ({type(node).__name__}) "
                            "is not allowed inside a read-only SELECT query."
                        ),
                    )
                )

    def visit_RangeVar(self, _ancestors: Any, node: ast.RangeVar) -> None:
        schema = (node.schemaname or "").lower()
        rel = (node.relname or "").lower()
        if schema in {"pg_catalog", "pg_toast"} or rel in BLOCKED_CATALOG_TABLES:
            self.errors.append(
                ValidationErrorDetail(
                    code="SYSTEM_CATALOG_ACCESS_DENIED",
                    message=(
                        f"Access to system catalog relation '{node.relname}' is not permitted."
                    ),
                )
            )

    def visit_FuncCall(self, _ancestors: Any, node: ast.FuncCall) -> None:
        parts = [
            str(part.sval).lower()
            for part in (node.funcname or ())
            if hasattr(part, "sval")
        ]
        if not parts:
            return

        if len(parts) > 2 or (len(parts) == 2 and parts[0] != "pg_catalog"):
            qualified = ".".join(parts)
            self.errors.append(
                ValidationErrorDetail(
                    code="DISALLOWED_FUNCTION",
                    message=(
                        f"Schema-qualified function '{qualified}' is not permitted under the "
                        "read-only function policy."
                    ),
                )
            )
            return

        func_name = parts[-1]
        if func_name in DISALLOWED_FUNCTIONS or func_name not in SAFE_SQL_FUNCTIONS:
            self.errors.append(
                ValidationErrorDetail(
                    code="DISALLOWED_FUNCTION",
                    message=(
                        f"Function '{func_name}' is not in the conservative read-only function "
                        "allowlist."
                    ),
                )
            )


def _classify_root_statement_error(stmt: Any) -> ValidationErrorDetail:
    if isinstance(stmt, _DML_NODES):
        return ValidationErrorDetail(
            code="UNSUPPORTED_DML",
            message=f"Data-modifying statement ({type(stmt).__name__}) is not allowed.",
        )
    if isinstance(stmt, _DDL_NODES):
        return ValidationErrorDetail(
            code="UNSUPPORTED_DDL",
            message=f"Schema-modifying statement ({type(stmt).__name__}) is not allowed.",
        )
    if isinstance(stmt, ast.TransactionStmt):
        return ValidationErrorDetail(
            code="UNSUPPORTED_TRANSACTION",
            message="Transaction-control statements (BEGIN/COMMIT/ROLLBACK) are not allowed.",
        )
    if isinstance(stmt, ast.ExplainStmt):
        return ValidationErrorDetail(
            code="NESTED_EXPLAIN_NOT_ALLOWED",
            message="Provide the SQL query directly without an explicit EXPLAIN prefix.",
        )
    return ValidationErrorDetail(
        code="UNSUPPORTED_STATEMENT",
        message=f"Only single read-only SELECT statements are supported (got {type(stmt).__name__}).",
    )


def validate_sql(sql: str, max_length: int = 20000) -> SQLValidationResult:
    """Validate that SQL is a single safe read-only SELECT statement via pglast AST."""
    if not sql or not sql.strip():
        return SQLValidationResult(
            is_valid=False,
            errors=[
                ValidationErrorDetail(
                    code="EMPTY_SQL", message="SQL query must not be empty."
                )
            ],
        )

    if len(sql) > max_length:
        return SQLValidationResult(
            is_valid=False,
            errors=[
                ValidationErrorDetail(
                    code="SQL_TOO_LONG",
                    message=f"SQL query exceeds maximum length of {max_length} characters.",
                )
            ],
        )

    try:
        raw_stmts = pglast.parse_sql(sql)
    except ParseError as exc:
        location = getattr(exc, "cursorpos", None)
        return SQLValidationResult(
            is_valid=False,
            errors=[
                ValidationErrorDetail(
                    code="SYNTAX_ERROR",
                    message=str(exc),
                    location=location if isinstance(location, int) else None,
                )
            ],
        )

    if len(raw_stmts) == 0:
        return SQLValidationResult(
            is_valid=False,
            errors=[
                ValidationErrorDetail(
                    code="EMPTY_SQL",
                    message="SQL contains comments or whitespace only.",
                )
            ],
        )

    if len(raw_stmts) > 1:
        return SQLValidationResult(
            is_valid=False,
            errors=[
                ValidationErrorDetail(
                    code="MULTIPLE_STATEMENTS",
                    message="Only a single SQL statement per analysis request is allowed.",
                )
            ],
        )

    root_stmt = raw_stmts[0].stmt
    if not isinstance(root_stmt, ast.SelectStmt):
        return SQLValidationResult(
            is_valid=False,
            errors=[_classify_root_statement_error(root_stmt)],
        )

    if root_stmt.valuesLists is not None:
        return SQLValidationResult(
            is_valid=False,
            errors=[
                ValidationErrorDetail(
                    code="UNSUPPORTED_STATEMENT",
                    message="Standalone VALUES statements are not supported; use SELECT.",
                )
            ],
        )

    policy_visitor = _SecurityPolicyVisitor()
    policy_visitor(root_stmt)
    if policy_visitor.errors:
        return SQLValidationResult(is_valid=False, errors=policy_visitor.errors)

    details = extract_select_details(root_stmt)
    normalized_sql = str(RawStream()(root_stmt))

    metadata = ParsedSQLMetadata(
        statement_type="SELECT",
        tables=details.tables,
        cte_names=details.cte_names,
        columns=details.columns,
        joins=details.joins,
        where_conditions_count=details.where_conditions_count,
        has_joins=details.has_joins,
        has_subquery=details.has_subquery,
        has_order_by=details.has_order_by,
        has_group_by=details.has_group_by,
        has_aggregation=details.has_aggregation,
        has_distinct=details.has_distinct,
        has_limit=details.has_limit,
        select_star_count=details.select_star_count,
        select_star_targets=details.select_star_targets,
        has_offset=details.has_offset,
        offset_value=details.offset_value,
        has_correlated_subquery=details.has_correlated_subquery,
        correlated_subqueries=details.correlated_subqueries,
        filter_predicates=details.filter_predicates,
        order_by_columns=details.order_by_columns,
    )

    return SQLValidationResult(
        is_valid=True,
        normalized_sql=normalized_sql,
        metadata=metadata,
        errors=[],
    )
