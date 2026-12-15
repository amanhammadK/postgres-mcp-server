"""Command-line interface for postgres-mcp-server (pg_mcp_guard)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence

from pg_mcp_guard import __version__
from pg_mcp_guard.backends import DatabaseBackend, DatabaseError, TableNotFoundError, create_backend
from pg_mcp_guard.demo import create_demo_backend
from pg_mcp_guard.engine import DatabaseGuard, GuardConfig
from pg_mcp_guard.firewall import SQLPolicyViolationError
from pg_mcp_guard.formatting import (
    format_explain_text,
    format_firewall_result_text,
    format_query_result_text,
    format_schema_text,
    format_tables_text,
)
from pg_mcp_guard.mcp_server import MCPServer

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_BLOCKED = 2


def _parse_csv_items(values: Sequence[str] | None) -> tuple[str, ...]:
    if not values:
        return ()
    items: list[str] = []
    for raw in values:
        for part in raw.split(","):
            cleaned = part.strip()
            if cleaned:
                items.append(cleaned)
    return tuple(items)


def _add_shared_db_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--dsn",
        default=None,
        help=(
            "Database DSN or SQLite file path (e.g. ./app.db, sqlite:///app.db, "
            "or postgresql://user:pass@host/db). Falls back to PG_MCP_DSN or DATABASE_URL."
        ),
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Use the built-in seeded in-memory SQLite database for local testing.",
    )
    parser.add_argument(
        "--max-rows",
        type=int,
        default=100,
        help="Default row limit cap enforced by the SQL firewall (default: 100).",
    )
    parser.add_argument(
        "--hard-max-rows",
        type=int,
        default=1000,
        help="Maximum allowed row cap even when overridden per query (default: 1000).",
    )
    parser.add_argument(
        "--pii-column",
        action="append",
        default=[],
        help="Additional column name to mask as PII (repeatable or comma-separated).",
    )
    parser.add_argument(
        "--no-mask",
        action="store_true",
        help="Disable PII column and value masking.",
    )
    parser.add_argument(
        "--block-comments",
        action="store_true",
        help="Reject SQL comments instead of stripping them prior to execution.",
    )
    parser.add_argument(
        "--allow-table",
        action="append",
        default=[],
        help="Restrict access to specific table names (repeatable or comma-separated).",
    )
    parser.add_argument(
        "--timeout-ms",
        type=int,
        default=5000,
        help="PostgreSQL statement timeout in milliseconds (default: 5000).",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level argparse parser with all subcommands."""
    parser = argparse.ArgumentParser(
        prog="postgres-mcp-server",
        description=(
            "Read-safe SQLite/PostgreSQL introspection and query-plan MCP server "
            "with static DDL/DML firewall, row caps, and PII column masking."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    subparsers = parser.add_subparsers(dest="command", required=True)

    # serve
    serve_p = subparsers.add_parser(
        "serve",
        help="Start the stdio JSON-RPC 2.0 MCP server.",
    )
    _add_shared_db_args(serve_p)

    # check
    check_p = subparsers.add_parser(
        "check",
        help="Statically analyze SQL with the firewall (exits 0 if allowed, 2 if blocked).",
    )
    check_p.add_argument("sql", help="SQL query string to validate.")
    check_p.add_argument(
        "--max-rows",
        type=int,
        default=100,
        help="Row limit cap to enforce when rewriting SQL (default: 100).",
    )
    check_p.add_argument(
        "--hard-max-rows",
        type=int,
        default=1000,
        help="Hard ceiling for row limits (default: 1000).",
    )
    check_p.add_argument(
        "--block-comments",
        action="store_true",
        help="Reject SQL comments outright instead of stripping them.",
    )
    check_p.add_argument(
        "--allow-table",
        action="append",
        default=[],
        help="Restrict allowed table names (repeatable or comma-separated).",
    )
    check_p.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )

    # tables
    tables_p = subparsers.add_parser(
        "tables",
        help="List user tables and views in the database.",
    )
    _add_shared_db_args(tables_p)
    tables_p.add_argument("--schema", default=None, help="Optional schema name.")
    tables_p.add_argument(
        "--format", choices=("text", "json"), default="text", help="Output format."
    )

    # describe
    desc_p = subparsers.add_parser(
        "describe",
        help="Describe a table's columns, keys, indexes, and PII classifications.",
    )
    desc_p.add_argument("table", help="Table name (or schema.table).")
    _add_shared_db_args(desc_p)
    desc_p.add_argument("--schema", default=None, help="Optional schema name.")
    desc_p.add_argument("--format", choices=("text", "json"), default="text", help="Output format.")

    # query
    query_p = subparsers.add_parser(
        "query",
        help="Execute a read-only SQL query through the firewall and PII masker.",
    )
    query_p.add_argument("sql", help="Read-only SQL query to execute.")
    _add_shared_db_args(query_p)
    query_p.add_argument(
        "--format", choices=("text", "json"), default="text", help="Output format."
    )

    # explain
    explain_p = subparsers.add_parser(
        "explain",
        help="Generate a non-executing EXPLAIN query plan for a read-only SQL query.",
    )
    explain_p.add_argument("sql", help="Read-only SQL query to explain.")
    _add_shared_db_args(explain_p)
    explain_p.add_argument(
        "--format", choices=("text", "json"), default="text", help="Output format."
    )

    return parser


def _build_guard_config(args: argparse.Namespace) -> GuardConfig:
    allowed = _parse_csv_items(getattr(args, "allow_table", []))
    extra_pii = _parse_csv_items(getattr(args, "pii_column", []))
    return GuardConfig(
        max_rows=args.max_rows,
        hard_max_rows=args.hard_max_rows,
        allow_comments=not getattr(args, "block_comments", False),
        mask_pii=not getattr(args, "no_mask", False),
        extra_pii_columns=extra_pii,
        allowed_tables=frozenset(allowed) if allowed else None,
        statement_timeout_ms=getattr(args, "timeout_ms", 5000),
    )


def _open_backend(args: argparse.Namespace) -> DatabaseBackend:
    if getattr(args, "demo", False):
        return create_demo_backend()
    dsn = (
        getattr(args, "dsn", None) or os.environ.get("PG_MCP_DSN") or os.environ.get("DATABASE_URL")
    )
    if not dsn:
        raise DatabaseError(
            "No database configured. Pass --dsn <path-or-url>, set PG_MCP_DSN/DATABASE_URL, "
            "or pass --demo to use the built-in SQLite sample database."
        )
    return create_backend(dsn, statement_timeout_ms=getattr(args, "timeout_ms", 5000))


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    config = _build_guard_config(args)

    if args.command == "check":
        guard = DatabaseGuard(backend=None, config=config)
        result = guard.check_sql(args.sql, max_rows=args.max_rows)
        if args.format == "json":
            print(json.dumps(result.to_dict(), indent=2))
        else:
            print(format_firewall_result_text(result))
        return EXIT_OK if result.allowed else EXIT_BLOCKED

    backend: DatabaseBackend | None = None
    try:
        backend = _open_backend(args)
        guard = DatabaseGuard(backend=backend, config=config)

        if args.command == "serve":
            server = MCPServer(guard)
            server.serve()
            return EXIT_OK

        if args.command == "tables":
            tables = guard.list_tables(schema=args.schema)
            if args.format == "json":
                print(
                    json.dumps(
                        {
                            "dialect": backend.dialect,
                            "count": len(tables),
                            "tables": [t.to_dict() for t in tables],
                        },
                        indent=2,
                    )
                )
            else:
                print(format_tables_text(tables))
            return EXIT_OK

        if args.command == "describe":
            table_schema = guard.describe_table(args.table, schema=args.schema)
            if args.format == "json":
                print(json.dumps(table_schema.to_dict(), indent=2))
            else:
                print(format_schema_text(table_schema))
            return EXIT_OK

        if args.command == "query":
            result = guard.safe_query(args.sql, max_rows=args.max_rows)
            if args.format == "json":
                print(json.dumps(result.to_dict(), indent=2))
            else:
                print(format_query_result_text(result))
            return EXIT_OK

        if args.command == "explain":
            plan = guard.explain_query(args.sql, max_rows=args.max_rows)
            if args.format == "json":
                print(json.dumps(plan.to_dict(), indent=2))
            else:
                print(format_explain_text(plan))
            return EXIT_OK

        parser.print_help()
        return EXIT_ERROR

    except SQLPolicyViolationError as exc:
        if getattr(args, "format", "text") == "json":
            print(
                json.dumps(
                    {
                        "error": "SQL_POLICY_VIOLATION",
                        "message": str(exc),
                        "analysis": exc.result.to_dict(),
                    },
                    indent=2,
                )
            )
        else:
            print(format_firewall_result_text(exc.result), file=sys.stderr)
        return EXIT_BLOCKED
    except (TableNotFoundError, PermissionError, ValueError, DatabaseError) as exc:
        if getattr(args, "format", "text") == "json":
            print(json.dumps({"error": type(exc).__name__, "message": str(exc)}, indent=2))
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    finally:
        if backend is not None:
            backend.close()
