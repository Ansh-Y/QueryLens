"""Comprehensive unit tests for pglast AST SQL validation and metadata extraction."""

import pytest

from analyzer.parser.sql_parser import validate_sql


def test_valid_simple_select_with_trailing_semicolon() -> None:
    result = validate_sql("SELECT id, email FROM customers WHERE tier = 'enterprise';")
    assert result.is_valid is True
    assert result.errors == []
    assert (
        result.normalized_sql
        == "SELECT id, email FROM customers WHERE tier = 'enterprise'"
    )
    assert result.metadata is not None
    assert result.metadata.statement_type == "SELECT"
    assert result.metadata.tables == ["customers"]
    assert result.metadata.columns == ["id", "email", "tier"]
    assert result.metadata.where_conditions_count == 1


def test_valid_cte_and_joins_and_aggregations() -> None:
    sql = """
    WITH paid_orders AS (
        SELECT customer_id, SUM(total_cents) AS spend
        FROM orders
        WHERE status = 'paid'
        GROUP BY customer_id
    )
    SELECT c.country_code, COUNT(*) AS customer_count, MAX(p.spend) AS max_spend
    FROM customers c
    LEFT JOIN paid_orders p ON p.customer_id = c.id
    GROUP BY c.country_code
    ORDER BY max_spend DESC
    LIMIT 10;
    """
    result = validate_sql(sql)
    assert result.is_valid is True
    assert result.metadata is not None
    assert result.metadata.cte_names == ["paid_orders"]
    assert set(result.metadata.tables) == {"orders", "customers"}
    assert result.metadata.has_joins is True
    assert result.metadata.joins == ["LEFT"]
    assert result.metadata.has_subquery is True
    assert result.metadata.has_group_by is True
    assert result.metadata.has_aggregation is True
    assert result.metadata.has_order_by is True
    assert result.metadata.has_limit is True


def test_valid_nested_subquery_in_from_and_where() -> None:
    sql = """
    SELECT sub.customer_id, sub.order_total
    FROM (
        SELECT customer_id, total_cents AS order_total
        FROM orders
        WHERE customer_id IN (SELECT id FROM customers WHERE country_code = 'US')
    ) sub
    WHERE EXISTS (SELECT 1 FROM order_items oi WHERE oi.order_id > 0);
    """
    result = validate_sql(sql)
    assert result.is_valid is True
    assert result.metadata is not None
    assert result.metadata.has_subquery is True
    assert set(result.metadata.tables) == {"orders", "customers", "order_items"}


@pytest.mark.parametrize(
    ("sql", "expected_code"),
    [
        ("", "EMPTY_SQL"),
        ("   -- comment only", "EMPTY_SQL"),
        ("SELECT * FROM ;", "SYNTAX_ERROR"),
        ("SELECT 1; SELECT 2;", "MULTIPLE_STATEMENTS"),
        ("SELECT * FROM orders; DROP TABLE orders;", "MULTIPLE_STATEMENTS"),
        ("INSERT INTO customers (email) VALUES ('a@b.com')", "UNSUPPORTED_DML"),
        ("UPDATE orders SET status = 'cancelled'", "UNSUPPORTED_DML"),
        ("DELETE FROM orders WHERE id = 1", "UNSUPPORTED_DML"),
        ("DROP TABLE orders", "UNSUPPORTED_DDL"),
        ("ALTER TABLE orders ADD COLUMN foo TEXT", "UNSUPPORTED_DDL"),
        ("CREATE TABLE rogue (id INT)", "UNSUPPORTED_DDL"),
        ("TRUNCATE TABLE orders", "UNSUPPORTED_DDL"),
        ("BEGIN", "UNSUPPORTED_TRANSACTION"),
        ("COMMIT", "UNSUPPORTED_TRANSACTION"),
        ("ROLLBACK", "UNSUPPORTED_TRANSACTION"),
        ("EXPLAIN SELECT * FROM orders", "NESTED_EXPLAIN_NOT_ALLOWED"),
        ("SET statement_timeout = 0", "UNSUPPORTED_STATEMENT"),
        ("VALUES (1, 2)", "UNSUPPORTED_STATEMENT"),
    ],
)
def test_rejects_invalid_and_unsupported_statements(
    sql: str, expected_code: str
) -> None:
    result = validate_sql(sql)
    assert result.is_valid is False
    assert any(err.code == expected_code for err in result.errors)


@pytest.mark.parametrize(
    ("sql", "expected_code"),
    [
        (
            "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d",
            "DISALLOWED_EMBEDDED_STATEMENT",
        ),
        (
            "WITH u AS (UPDATE orders SET status = 'paid' RETURNING *) SELECT * FROM u",
            "DISALLOWED_EMBEDDED_STATEMENT",
        ),
        ("SELECT * FROM orders FOR UPDATE", "LOCKING_CLAUSE_NOT_ALLOWED"),
        ("SELECT * INTO temp_orders FROM orders", "SELECT_INTO_NOT_ALLOWED"),
        ("SELECT pg_sleep(5)", "DISALLOWED_FUNCTION"),
        ("SELECT dblink('host=evil', 'SELECT 1')", "DISALLOWED_FUNCTION"),
        ("SELECT nextval('orders_id_seq')", "DISALLOWED_FUNCTION"),
        ("SELECT * FROM pg_roles", "SYSTEM_CATALOG_ACCESS_DENIED"),
        ("SELECT * FROM pg_catalog.pg_class", "SYSTEM_CATALOG_ACCESS_DENIED"),
    ],
)
def test_rejects_writeable_ctes_locks_and_side_effect_functions(
    sql: str, expected_code: str
) -> None:
    result = validate_sql(sql)
    assert result.is_valid is False
    assert any(err.code == expected_code for err in result.errors)


def test_rejects_oversized_sql() -> None:
    long_sql = "SELECT " + ", ".join(["1"] * 500)
    result = validate_sql(long_sql, max_length=100)
    assert result.is_valid is False
    assert result.errors[0].code == "SQL_TOO_LONG"
