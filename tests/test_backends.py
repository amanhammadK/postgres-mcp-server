"""Integration tests for SQLite/PostgreSQL backends and DatabaseGuard."""

from __future__ import annotations

from pathlib import Path

import pytest

from pg_mcp_guard.backends import (
    BackendUnavailableError,
    DatabaseError,
    SQLiteBackend,
    TableNotFoundError,
    create_backend,
)
from pg_mcp_guard.engine import DatabaseGuard
from pg_mcp_guard.firewall import SQLPolicyViolationError


def test_list_tables_and_describe_table_on_demo_db(demo_guard: DatabaseGuard) -> None:
    tables = demo_guard.list_tables()
    names = [t.name for t in tables]
    assert names == ["customers", "orders", "products"]
    assert all(t.row_count is not None and t.row_count > 0 for t in tables)

    schema = demo_guard.describe_table("customers")
    assert schema.name == "customers"
    pii_map = {col.name: col.pii_category for col in schema.columns}
    assert pii_map["email"] == "email"
    assert pii_map["phone"] == "phone"
    assert pii_map["ssn"] == "ssn"
    assert pii_map["full_name"] is None

    orders_schema = demo_guard.describe_table("orders")
    assert len(orders_schema.foreign_keys) == 2
    assert len(orders_schema.indexes) >= 2


def test_safe_query_masks_pii_and_enforces_limit(demo_guard: DatabaseGuard) -> None:
    result = demo_guard.safe_query(
        "SELECT id, full_name, email, phone, ssn FROM customers ORDER BY id",
        max_rows=2,
    )
    assert result.dialect == "sqlite"
    assert result.row_count == 2
    assert result.effective_limit == 2
    assert result.limit_enforced is True
    assert result.masked_columns == ["email", "phone", "ssn"]
    assert result.rows[0] == [
        1,
        "Alice Mercer",
        "a***@example.com",
        "***-***-0192",
        "***-**-6789",
    ]


def test_explain_query_returns_plan_and_blocks_writes(demo_guard: DatabaseGuard) -> None:
    plan = demo_guard.explain_query("SELECT * FROM orders WHERE customer_id = 1")
    assert plan.dialect == "sqlite"
    assert len(plan.plan_nodes) >= 1
    assert "orders" in plan.plan_text.lower()

    with pytest.raises(SQLPolicyViolationError):
        demo_guard.explain_query("DELETE FROM orders")


def test_describe_table_blocks_system_catalogs_and_missing_tables(
    demo_guard: DatabaseGuard,
) -> None:
    with pytest.raises(PermissionError):
        demo_guard.describe_table("sqlite_master")

    with pytest.raises(PermissionError):
        demo_guard.list_tables(schema="pg_catalog")

    with pytest.raises(TableNotFoundError):
        demo_guard.describe_table("nonexistent_table")


def test_file_backed_sqlite_opens_read_only(
    file_guard: DatabaseGuard, sample_sqlite_file: Path
) -> None:
    result = file_guard.safe_query("SELECT id, username, email, api_key FROM accounts ORDER BY id")
    assert result.row_count == 2
    assert result.rows[0][2] == "j***@example.org"
    assert result.rows[0][3] == "[REDACTED]"

    # Defense-in-depth: even bypassing the firewall directly, SQLiteBackend authorizer blocks writes
    backend = SQLiteBackend(str(sample_sqlite_file))
    try:
        with pytest.raises(DatabaseError):
            backend.execute_read_query("DELETE FROM accounts")
        with pytest.raises(DatabaseError):
            backend.execute_read_query("SELECT * FROM sqlite_master")
    finally:
        backend.close()


def test_missing_sqlite_file_and_postgres_driver_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(DatabaseError, match="not found"):
        SQLiteBackend(str(tmp_path / "does_not_exist.db"))

    # Simulate neither psycopg nor psycopg2 installed
    import importlib

    real_import = importlib.import_module

    def fake_import(name: str, package: str | None = None):
        if name in ("psycopg", "psycopg2"):
            raise ImportError(f"No module named {name}")
        return real_import(name, package)

    monkeypatch.setattr(importlib, "import_module", fake_import)
    with pytest.raises(BackendUnavailableError, match="psycopg"):
        create_backend("postgresql://user:pass@localhost:5432/appdb")
