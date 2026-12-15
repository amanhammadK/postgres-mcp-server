"""Database backends for SQLite (stdlib) and PostgreSQL (optional psycopg)."""

from __future__ import annotations

import datetime
import decimal
import importlib
import json
import sqlite3
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class DatabaseError(RuntimeError):
    """Raised on database connection, introspection, or query execution failures."""


class BackendUnavailableError(DatabaseError):
    """Raised when an optional database driver (such as psycopg) is not installed."""


class TableNotFoundError(DatabaseError):
    """Raised when a requested table does not exist."""


@dataclass(frozen=True)
class TableSummary:
    """High-level table metadata returned by list_tables."""

    schema: str
    name: str
    table_type: str
    column_count: int
    row_count: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "name": self.name,
            "table_type": self.table_type,
            "column_count": self.column_count,
            "row_count": self.row_count,
        }


@dataclass(frozen=True)
class ColumnInfo:
    """Column metadata returned by describe_table."""

    name: str
    data_type: str
    nullable: bool
    default: str | None
    primary_key: bool
    pii_category: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "data_type": self.data_type,
            "nullable": self.nullable,
            "default": self.default,
            "primary_key": self.primary_key,
            "pii_category": self.pii_category,
        }


@dataclass(frozen=True)
class ForeignKeyInfo:
    """Foreign key relationship metadata."""

    column: str
    references_table: str
    references_column: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "column": self.column,
            "references_table": self.references_table,
            "references_column": self.references_column,
        }


@dataclass(frozen=True)
class IndexInfo:
    """Table index metadata."""

    name: str
    unique: bool
    columns: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "unique": self.unique,
            "columns": list(self.columns),
        }


@dataclass(frozen=True)
class TableSchema:
    """Complete table schema returned by describe_table."""

    schema: str
    name: str
    columns: tuple[ColumnInfo, ...]
    foreign_keys: tuple[ForeignKeyInfo, ...] = field(default_factory=tuple)
    indexes: tuple[IndexInfo, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "name": self.name,
            "columns": [c.to_dict() for c in self.columns],
            "foreign_keys": [fk.to_dict() for fk in self.foreign_keys],
            "indexes": [idx.to_dict() for idx in self.indexes],
        }


@dataclass(frozen=True)
class RawQueryResult:
    """Raw query output returned by a backend before masking."""

    columns: list[str]
    rows: list[list[Any]]


@dataclass(frozen=True)
class ExplainPlan:
    """Structured query plan output returned by explain_query."""

    dialect: str
    sql: str
    plan_nodes: list[dict[str, Any]]
    plan_text: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "dialect": self.dialect,
            "sql": self.sql,
            "plan_nodes": self.plan_nodes,
            "plan_text": self.plan_text,
        }


def _to_json_safe(value: Any) -> Any:
    """Normalize DB driver values into JSON-serializable Python primitives."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        raw = bytes(value)
        return f"<bytes:{len(raw)}>"
    if isinstance(value, (list, tuple)):
        return [_to_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _to_json_safe(v) for k, v in value.items()}
    return str(value)


def _quote_ident(name: str) -> str:
    """Safely double-quote a SQL identifier."""
    return '"' + name.replace('"', '""') + '"'


class DatabaseBackend(ABC):
    """Abstract read-only database adapter interface."""

    dialect: str

    @abstractmethod
    def list_tables(self, schema: str | None = None) -> list[TableSummary]:
        """Return user-accessible tables and views."""

    @abstractmethod
    def describe_table(self, table: str, schema: str | None = None) -> TableSchema:
        """Return detailed column, key, and index metadata for a table."""

    @abstractmethod
    def execute_read_query(self, sql: str) -> RawQueryResult:
        """Execute a firewall-validated read-only SQL query."""

    @abstractmethod
    def explain_query(self, sql: str) -> ExplainPlan:
        """Return a non-executing EXPLAIN plan for a validated read-only SQL query."""

    @abstractmethod
    def close(self) -> None:
        """Release underlying database resources."""


class SQLiteBackend(DatabaseBackend):
    """Read-only SQLite backend backed by Python's stdlib sqlite3 module."""

    dialect = "sqlite"

    def __init__(
        self,
        dsn: str | None = None,
        *,
        connection: sqlite3.Connection | None = None,
        read_only_file: bool = True,
    ) -> None:
        self._owns_connection = connection is None
        if connection is not None:
            self._conn = connection
        else:
            self._conn = self._open_connection(dsn or ":memory:", read_only_file=read_only_file)

    @staticmethod
    def _open_connection(dsn: str, *, read_only_file: bool) -> sqlite3.Connection:
        cleaned = dsn.strip()
        if cleaned in ("", ":memory:", "sqlite:///:memory:"):
            conn = sqlite3.connect(":memory:")
            conn.execute("PRAGMA query_only = ON")
            return conn

        if cleaned.startswith("sqlite:///"):
            path_str = cleaned[len("sqlite:///") :]
        elif cleaned.startswith("sqlite://"):
            path_str = cleaned[len("sqlite://") :]
        else:
            path_str = cleaned

        db_path = Path(path_str)
        if not db_path.exists():
            raise DatabaseError(f"SQLite database file not found: {db_path}")

        if read_only_file:
            uri = db_path.resolve().as_uri() + "?mode=ro"
            conn = sqlite3.connect(uri, uri=True)
        else:
            conn = sqlite3.connect(str(db_path))
        conn.execute("PRAGMA query_only = ON")
        return conn

    def _make_read_only_authorizer(self) -> Any:
        allowed_actions = {
            sqlite3.SQLITE_SELECT,
            sqlite3.SQLITE_FUNCTION,
        }
        recursive_code = getattr(sqlite3, "SQLITE_RECURSIVE", None)
        if recursive_code is not None:
            allowed_actions.add(recursive_code)

        def authorizer(
            action: int,
            arg1: str | None,
            arg2: str | None,
            db_name: str | None,
            trigger_name: str | None,
        ) -> int:
            if action == sqlite3.SQLITE_READ:
                if arg1 and arg1.lower().startswith("sqlite_"):
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            if action in allowed_actions:
                if (
                    action == sqlite3.SQLITE_FUNCTION
                    and arg2
                    and arg2.lower() in {"load_extension", "writefile", "fts3_tokenizer"}
                ):
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        return authorizer

    def list_tables(self, schema: str | None = None) -> list[TableSummary]:
        target_schema = schema or "main"
        if target_schema.lower() != "main":
            return []
        cur = self._conn.cursor()
        cur.execute(
            """
            SELECT name, type
            FROM sqlite_master
            WHERE type IN ('table', 'view')
              AND name NOT LIKE 'sqlite_%'
            ORDER BY name
            """
        )
        entries = cur.fetchall()
        summaries: list[TableSummary] = []
        for table_name, table_type in entries:
            quoted = _quote_ident(table_name)
            col_cur = self._conn.execute(f"PRAGMA table_info({quoted})")
            col_count = len(col_cur.fetchall())
            row_count: int | None = None
            if table_type == "table":
                count_cur = self._conn.execute(f"SELECT COUNT(*) FROM {quoted}")
                row_count = int(count_cur.fetchone()[0])
            summaries.append(
                TableSummary(
                    schema="main",
                    name=table_name,
                    table_type=table_type,
                    column_count=col_count,
                    row_count=row_count,
                )
            )
        return summaries

    def describe_table(self, table: str, schema: str | None = None) -> TableSchema:
        if "." in table:
            schema_part, table_name = table.split(".", 1)
            schema = schema or schema_part
        else:
            table_name = table
        target_schema = schema or "main"
        if target_schema.lower() != "main":
            raise TableNotFoundError(f"Schema '{target_schema}' not found in SQLite database")

        cur = self._conn.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE type IN ('table', 'view')
              AND name = ?
              AND name NOT LIKE 'sqlite_%'
            """,
            (table_name,),
        )
        if cur.fetchone() is None:
            raise TableNotFoundError(f"Table '{table_name}' does not exist")

        quoted = _quote_ident(table_name)

        # Columns
        col_rows = self._conn.execute(f"PRAGMA table_info({quoted})").fetchall()
        columns = tuple(
            ColumnInfo(
                name=str(row[1]),
                data_type=str(row[2] or "ANY"),
                nullable=not bool(row[3]),
                default=None if row[4] is None else str(row[4]),
                primary_key=bool(row[5]),
            )
            for row in col_rows
        )

        # Foreign keys
        fk_rows = self._conn.execute(f"PRAGMA foreign_key_list({quoted})").fetchall()
        foreign_keys = tuple(
            ForeignKeyInfo(
                column=str(row[3]),
                references_table=str(row[2]),
                references_column=str(row[4]),
            )
            for row in fk_rows
        )

        # Indexes
        idx_rows = self._conn.execute(f"PRAGMA index_list({quoted})").fetchall()
        indexes: list[IndexInfo] = []
        for idx_row in idx_rows:
            idx_name = str(idx_row[1])
            is_unique = bool(idx_row[2])
            idx_cols = self._conn.execute(f"PRAGMA index_info({_quote_ident(idx_name)})").fetchall()
            col_names = tuple(str(c[2]) for c in idx_cols if c[2] is not None)
            indexes.append(IndexInfo(name=idx_name, unique=is_unique, columns=col_names))

        return TableSchema(
            schema="main",
            name=table_name,
            columns=columns,
            foreign_keys=foreign_keys,
            indexes=tuple(indexes),
        )

    def execute_read_query(self, sql: str) -> RawQueryResult:
        self._conn.set_authorizer(self._make_read_only_authorizer())
        try:
            cur = self._conn.execute(sql)
            columns = [desc[0] for desc in (cur.description or [])]
            rows = [[_to_json_safe(cell) for cell in row] for row in cur.fetchall()]
            return RawQueryResult(columns=columns, rows=rows)
        except sqlite3.Error as exc:
            raise DatabaseError(f"SQLite query error: {exc}") from exc
        finally:
            self._conn.set_authorizer(None)

    def explain_query(self, sql: str) -> ExplainPlan:
        self._conn.set_authorizer(self._make_read_only_authorizer())
        try:
            cur = self._conn.execute(f"EXPLAIN QUERY PLAN {sql}")
            raw_rows = cur.fetchall()
        except sqlite3.Error as exc:
            raise DatabaseError(f"SQLite EXPLAIN error: {exc}") from exc
        finally:
            self._conn.set_authorizer(None)

        nodes: list[dict[str, Any]] = []
        lines: list[str] = []
        for row in raw_rows:
            node_id, parent_id, _notused, detail = row
            nodes.append({"id": int(node_id), "parent": int(parent_id), "detail": str(detail)})
            indent = "  " if int(parent_id) > 0 else ""
            lines.append(f"{indent}- {detail}")

        plan_text = "\n".join(lines) if lines else "(empty query plan)"
        return ExplainPlan(dialect=self.dialect, sql=sql, plan_nodes=nodes, plan_text=plan_text)

    def close(self) -> None:
        if self._owns_connection:
            self._conn.close()


class PostgresBackend(DatabaseBackend):
    """Optional PostgreSQL read-only backend using psycopg (v3) or psycopg2."""

    dialect = "postgresql"

    def __init__(self, dsn: str, *, statement_timeout_ms: int = 5000) -> None:
        self.dsn = dsn
        self.statement_timeout_ms = statement_timeout_ms
        self._driver_name, self._conn = self._connect(dsn)

    @staticmethod
    def _connect(dsn: str) -> tuple[str, Any]:
        for mod_name in ("psycopg", "psycopg2"):
            try:
                driver = importlib.import_module(mod_name)
            except ImportError:
                continue
            try:
                conn = driver.connect(dsn)
                return mod_name, conn
            except Exception as exc:  # pragma: no cover - requires live Postgres
                raise DatabaseError(f"PostgreSQL connection failed ({mod_name}): {exc}") from exc
        raise BackendUnavailableError(
            "PostgreSQL DSN requires 'psycopg'. Install optional dependency with: "
            'pip install "psycopg[binary]"'
        )

    def _begin_read_only(self, cur: Any) -> None:
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute("SET LOCAL statement_timeout = %s", (int(self.statement_timeout_ms),))

    def list_tables(self, schema: str | None = None) -> list[TableSummary]:
        target_schema = schema or "public"
        try:
            with self._conn.cursor() as cur:
                self._begin_read_only(cur)
                cur.execute(
                    """
                    SELECT
                        t.table_schema,
                        t.table_name,
                        t.table_type,
                        (
                            SELECT COUNT(*)
                            FROM information_schema.columns c
                            WHERE c.table_schema = t.table_schema
                              AND c.table_name = t.table_name
                        ) AS col_count,
                        COALESCE(s.n_live_tup, 0) AS est_rows
                    FROM information_schema.tables t
                    LEFT JOIN pg_stat_user_tables s
                      ON s.schemaname = t.table_schema
                     AND s.relname = t.table_name
                    WHERE t.table_schema = %s
                      AND t.table_schema NOT IN ('pg_catalog', 'information_schema')
                    ORDER BY t.table_name
                    """,
                    (target_schema,),
                )
                rows = cur.fetchall()
            return [
                TableSummary(
                    schema=str(r[0]),
                    name=str(r[1]),
                    table_type="view" if "VIEW" in str(r[2]).upper() else "table",
                    column_count=int(r[3]),
                    row_count=int(r[4]) if r[4] is not None else None,
                )
                for r in rows
            ]
        except Exception as exc:
            raise DatabaseError(f"PostgreSQL list_tables error: {exc}") from exc
        finally:
            self._conn.rollback()

    def describe_table(self, table: str, schema: str | None = None) -> TableSchema:
        if "." in table:
            schema_part, table_name = table.split(".", 1)
            target_schema = schema or schema_part
        else:
            target_schema = schema or "public"
            table_name = table

        try:
            with self._conn.cursor() as cur:
                self._begin_read_only(cur)
                cur.execute(
                    """
                    SELECT column_name, data_type, is_nullable, column_default
                    FROM information_schema.columns
                    WHERE table_schema = %s AND table_name = %s
                    ORDER BY ordinal_position
                    """,
                    (target_schema, table_name),
                )
                col_rows = cur.fetchall()
                if not col_rows:
                    raise TableNotFoundError(f"Table '{target_schema}.{table_name}' does not exist")

                cur.execute(
                    """
                    SELECT kcu.column_name
                    FROM information_schema.table_constraints tc
                    JOIN information_schema.key_column_usage kcu
                      ON tc.constraint_name = kcu.constraint_name
                     AND tc.table_schema = kcu.table_schema
                    WHERE tc.constraint_type = 'PRIMARY KEY'
                      AND tc.table_schema = %s
                      AND tc.table_name = %s
                    """,
                    (target_schema, table_name),
                )
                pk_cols = {str(r[0]) for r in cur.fetchall()}

                cur.execute(
                    """
                    SELECT
                        kcu.column_name,
                        ccu.table_name AS foreign_table_name,
                        ccu.column_name AS foreign_column_name
                    FROM information_schema.table_constraints tc
                    JOIN information_schema.key_column_usage kcu
                      ON tc.constraint_name = kcu.constraint_name
                     AND tc.table_schema = kcu.table_schema
                    JOIN information_schema.constraint_column_usage ccu
                      ON ccu.constraint_name = tc.constraint_name
                     AND ccu.table_schema = tc.table_schema
                    WHERE tc.constraint_type = 'FOREIGN KEY'
                      AND tc.table_schema = %s
                      AND tc.table_name = %s
                    """,
                    (target_schema, table_name),
                )
                foreign_keys = tuple(
                    ForeignKeyInfo(
                        column=str(r[0]),
                        references_table=str(r[1]),
                        references_column=str(r[2]),
                    )
                    for r in cur.fetchall()
                )

                cur.execute(
                    """
                    SELECT indexname, indexdef
                    FROM pg_indexes
                    WHERE schemaname = %s AND tablename = %s
                    ORDER BY indexname
                    """,
                    (target_schema, table_name),
                )
                indexes = tuple(
                    IndexInfo(
                        name=str(r[0]),
                        unique="UNIQUE INDEX" in str(r[1]).upper(),
                        columns=(),
                    )
                    for r in cur.fetchall()
                )

            columns = tuple(
                ColumnInfo(
                    name=str(r[0]),
                    data_type=str(r[1]),
                    nullable=str(r[2]).upper() == "YES",
                    default=None if r[3] is None else str(r[3]),
                    primary_key=str(r[0]) in pk_cols,
                )
                for r in col_rows
            )
            return TableSchema(
                schema=target_schema,
                name=table_name,
                columns=columns,
                foreign_keys=foreign_keys,
                indexes=indexes,
            )
        except TableNotFoundError:
            raise
        except Exception as exc:
            raise DatabaseError(f"PostgreSQL describe_table error: {exc}") from exc
        finally:
            self._conn.rollback()

    def execute_read_query(self, sql: str) -> RawQueryResult:
        try:
            with self._conn.cursor() as cur:
                self._begin_read_only(cur)
                cur.execute(sql)
                columns = [desc[0] for desc in (cur.description or [])]
                rows = [[_to_json_safe(cell) for cell in row] for row in cur.fetchall()]
                return RawQueryResult(columns=columns, rows=rows)
        except Exception as exc:
            raise DatabaseError(f"PostgreSQL query error: {exc}") from exc
        finally:
            self._conn.rollback()

    def explain_query(self, sql: str) -> ExplainPlan:
        try:
            with self._conn.cursor() as cur:
                self._begin_read_only(cur)
                cur.execute(f"EXPLAIN (FORMAT JSON) {sql}")
                raw = cur.fetchone()[0]
                plan_data = json.loads(raw) if isinstance(raw, str) else raw
                nodes = plan_data if isinstance(plan_data, list) else [plan_data]
                plan_text = json.dumps(nodes, indent=2)
                return ExplainPlan(
                    dialect=self.dialect,
                    sql=sql,
                    plan_nodes=nodes,
                    plan_text=plan_text,
                )
        except Exception as exc:
            raise DatabaseError(f"PostgreSQL EXPLAIN error: {exc}") from exc
        finally:
            self._conn.rollback()

    def close(self) -> None:
        self._conn.close()


def create_backend(dsn: str, *, statement_timeout_ms: int = 5000) -> DatabaseBackend:
    """Instantiate the appropriate read-only backend from a DSN string."""
    lowered = dsn.strip().lower()
    if lowered.startswith(("postgres://", "postgresql://")):
        return PostgresBackend(dsn, statement_timeout_ms=statement_timeout_ms)
    return SQLiteBackend(dsn)
