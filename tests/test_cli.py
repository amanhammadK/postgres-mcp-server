"""CLI tests covering subcommands, JSON/text output, and exit codes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pg_mcp_guard.cli import EXIT_BLOCKED, EXIT_ERROR, EXIT_OK, main


def test_cli_check_exit_codes_and_json(capsys: pytest.CaptureFixture[str]) -> None:
    rc_ok = main(["check", "SELECT id FROM customers", "--max-rows", "10", "--format", "json"])
    assert rc_ok == EXIT_OK
    out_ok = json.loads(capsys.readouterr().out)
    assert out_ok["allowed"] is True
    assert out_ok["rewritten_sql"] == "SELECT id FROM customers LIMIT 10"

    rc_bad = main(["check", "DELETE FROM customers", "--format", "json"])
    assert rc_bad == EXIT_BLOCKED
    out_bad = json.loads(capsys.readouterr().out)
    assert out_bad["allowed"] is False
    assert out_bad["violations"][0]["code"] == "FORBIDDEN_STATEMENT"


def test_cli_tables_describe_query_explain_demo(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["tables", "--demo"]) == EXIT_OK
    tables_out = capsys.readouterr().out
    assert "customers" in tables_out
    assert "orders" in tables_out

    assert main(["describe", "customers", "--demo", "--format", "json"]) == EXIT_OK
    desc_data = json.loads(capsys.readouterr().out)
    assert desc_data["name"] == "customers"
    assert any(c["name"] == "email" and c["pii_category"] == "email" for c in desc_data["columns"])

    assert (
        main(
            [
                "query",
                "SELECT id, email, ssn FROM customers ORDER BY id",
                "--demo",
                "--max-rows",
                "1",
                "--format",
                "json",
            ]
        )
        == EXIT_OK
    )
    q_data = json.loads(capsys.readouterr().out)
    assert q_data["row_count"] == 1
    assert q_data["rows"][0][1] == "a***@example.com"
    assert q_data["rows"][0][2] == "***-**-6789"

    assert main(["explain", "SELECT * FROM orders WHERE status = 'paid'", "--demo"]) == EXIT_OK
    explain_out = capsys.readouterr().out
    assert "Dialect: sqlite" in explain_out
    assert "orders" in explain_out.lower()


def test_cli_query_blocks_dml_and_errors_without_dsn(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    rc_blocked = main(["query", "DROP TABLE customers", "--demo"])
    assert rc_blocked == EXIT_BLOCKED
    err = capsys.readouterr().err
    assert "BLOCKED" in err

    monkeypatch.delenv("PG_MCP_DSN", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    rc_err = main(["tables"])
    assert rc_err == EXIT_ERROR
    err_no_dsn = capsys.readouterr().err
    assert "No database configured" in err_no_dsn


def test_cli_dsn_file_and_custom_pii_column(
    sample_sqlite_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = main(
        [
            "query",
            "SELECT username, email, balance_cents FROM accounts ORDER BY id",
            "--dsn",
            str(sample_sqlite_file),
            "--pii-column",
            "username",
            "--format",
            "json",
        ]
    )
    assert rc == EXIT_OK
    data = json.loads(capsys.readouterr().out)
    assert data["masked_columns"] == ["username", "email"]
    assert data["rows"][0][0] == "j***e"
    assert data["rows"][0][1] == "j***@example.org"
    assert data["rows"][0][2] == 4200
