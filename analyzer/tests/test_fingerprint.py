"""Unit tests for AST-aware SQL normalization and SHA-256 fingerprinting."""

import pytest

from analyzer.parser.fingerprint import FingerprintError, fingerprint_sql


def test_equivalent_queries_produce_identical_sha256_fingerprints() -> None:
    q1 = (
        "SELECT id, total_cents FROM orders "
        "WHERE customer_id = 100 AND status = 'paid' AND total_cents > 99.50 AND notes = NULL;"
    )
    q2 = (
        "select id, total_cents  from orders\n"
        "where customer_id = 200 and status = 'shipped' and total_cents > 12.75 "
        "and notes = 'abc' -- comment stripped"
    )
    fp1 = fingerprint_sql(q1)
    fp2 = fingerprint_sql(q2)

    assert len(fp1.fingerprint) == 64
    assert fp1.fingerprint == fp2.fingerprint
    assert fp1.normalized_template == fp2.normalized_template
    assert "$1" in fp1.normalized_template


def test_in_lists_and_typecasts_normalize_consistently() -> None:
    q1 = "SELECT * FROM orders WHERE id IN (1, 2, 3) AND ordered_at >= '2025-01-01'::date;"
    q2 = "SELECT * FROM orders WHERE id IN (10, 20, 30, 40) AND ordered_at >= CAST('2026-06-15' AS date);"
    fp1 = fingerprint_sql(q1)
    fp2 = fingerprint_sql(q2)

    assert fp1.fingerprint == fp2.fingerprint
    assert fp1.normalized_template == fp2.normalized_template


@pytest.mark.parametrize(
    ("sql_a", "sql_b"),
    [
        (
            "SELECT * FROM orders WHERE customer_id = 100",
            "SELECT id FROM orders WHERE customer_id = 100",
        ),
        (
            "SELECT id FROM orders WHERE customer_id = 100",
            "SELECT id FROM orders WHERE status = 'paid'",
        ),
        (
            "SELECT id FROM orders WHERE notes IS NULL",
            "SELECT id FROM orders WHERE notes IS NOT NULL",
        ),
        (
            "SELECT id, total_cents FROM orders GROUP BY 1 ORDER BY 2 DESC",
            "SELECT id, total_cents FROM orders GROUP BY 1 ORDER BY 1 DESC",
        ),
        (
            "SELECT c.id FROM customers c INNER JOIN orders o ON o.customer_id = c.id",
            "SELECT c.id FROM customers c LEFT JOIN orders o ON o.customer_id = c.id",
        ),
    ],
)
def test_structurally_different_queries_produce_distinct_fingerprints(
    sql_a: str, sql_b: str
) -> None:
    assert fingerprint_sql(sql_a).fingerprint != fingerprint_sql(sql_b).fingerprint


@pytest.mark.parametrize("bad_sql", ["", "   -- only comment", "SELECT * FROM ;"])
def test_fingerprint_rejects_empty_or_invalid_sql(bad_sql: str) -> None:
    with pytest.raises(FingerprintError):
        fingerprint_sql(bad_sql)
