"""Smoke tests verifying the analyzer package layout and pglast availability."""

import analyzer
from analyzer.parser.sql_parser import ParsedSQLMetadata


def test_analyzer_package_version() -> None:
    assert analyzer.__version__ == "0.1.0"


def test_pglast_available_and_parses_select() -> None:
    import pglast

    tree = pglast.parse_sql("SELECT id, email FROM users WHERE id = 1")
    assert len(tree) == 1
    meta = ParsedSQLMetadata(
        statement_type="SELECT", tables=["users"], columns=["id", "email"]
    )
    assert meta.statement_type == "SELECT"
