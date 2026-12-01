"""PostgreSQL SQL parser built on pglast (Phase 2 implementation)."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ParsedSQLMetadata:
    """Structured metadata extracted from a validated PostgreSQL SELECT statement."""

    statement_type: str
    tables: list[str] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    has_joins: bool = False
    has_subquery: bool = False
    has_order_by: bool = False
    has_group_by: bool = False
    has_aggregation: bool = False
