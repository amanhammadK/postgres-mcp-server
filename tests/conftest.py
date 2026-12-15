"""Shared pytest fixtures for pg_mcp_guard tests."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from pg_mcp_guard.backends import SQLiteBackend
from pg_mcp_guard.demo import create_demo_backend
from pg_mcp_guard.engine import DatabaseGuard, GuardConfig


@pytest.fixture
def demo_guard() -> DatabaseGuard:
    """Return a DatabaseGuard attached to the seeded in-memory demo SQLite DB."""
    backend = create_demo_backend()
    guard = DatabaseGuard(backend=backend, config=GuardConfig(max_rows=50))
    yield guard
    guard.close()


@pytest.fixture
def sample_sqlite_file(tmp_path: Path) -> Path:
    """Create a real on-disk SQLite database for file-backed read-only tests."""
    db_path = tmp_path / "sample.sqlite"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE accounts (
            id INTEGER PRIMARY KEY,
            username TEXT NOT NULL,
            email TEXT NOT NULL,
            phone_number TEXT,
            ssn TEXT,
            api_key TEXT,
            balance_cents INTEGER NOT NULL
        );
        INSERT INTO accounts VALUES
            (
                1, 'jdoe', 'jane.doe@example.org', '555-867-5309',
                '111-22-3333', 'sk_live_secret_123', 4200
            ),
            (
                2, 'rroe', 'richard.roe@corp.net', '+1 (415) 555-0199',
                '444-55-6666', 'sk_live_secret_456', 9800
            );
        """
    )
    conn.commit()
    conn.close()
    return db_path


@pytest.fixture
def file_guard(sample_sqlite_file: Path) -> DatabaseGuard:
    """Return a DatabaseGuard backed by the on-disk read-only SQLite file."""
    backend = SQLiteBackend(str(sample_sqlite_file))
    guard = DatabaseGuard(backend=backend, config=GuardConfig(max_rows=20))
    yield guard
    guard.close()
