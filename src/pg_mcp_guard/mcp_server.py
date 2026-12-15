"""Stdio JSON-RPC 2.0 Model Context Protocol (MCP) server for pg_mcp_guard."""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from pg_mcp_guard.backends import DatabaseError, TableNotFoundError
from pg_mcp_guard.engine import DatabaseGuard
from pg_mcp_guard.firewall import SQLPolicyViolationError

SERVER_NAME = "postgres-mcp-server"
SERVER_VERSION = "0.1.0"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2024-11-05"

# Standard JSON-RPC 2.0 error codes
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

_READ_ONLY_ANNOTATIONS: dict[str, bool] = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "list_tables",
        "description": (
            "List user-accessible tables and views in the configured database, "
            "excluding internal system catalogs."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "schema": {
                    "type": "string",
                    "description": (
                        "Optional schema name (defaults to 'main' on SQLite or 'public' "
                        "on PostgreSQL)."
                    ),
                }
            },
            "additionalProperties": False,
        },
        "annotations": dict(_READ_ONLY_ANNOTATIONS),
    },
    {
        "name": "describe_table",
        "description": (
            "Return column types, nullability, defaults, primary keys, foreign keys, "
            "indexes, and PII masking classifications for a single table."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "table": {
                    "type": "string",
                    "description": (
                        "Table name to inspect (optionally schema-qualified as schema.table)."
                    ),
                },
                "schema": {
                    "type": "string",
                    "description": "Optional schema name.",
                },
            },
            "required": ["table"],
            "additionalProperties": False,
        },
        "annotations": dict(_READ_ONLY_ANNOTATIONS),
    },
    {
        "name": "safe_query",
        "description": (
            "Execute a read-only SELECT/WITH/VALUES query through the static SQL firewall "
            "with automatic LIMIT enforcement, system catalog blocking, and PII column masking."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "sql": {
                    "type": "string",
                    "description": "Read-only SQL query to validate and execute.",
                },
                "max_rows": {
                    "type": "integer",
                    "minimum": 1,
                    "description": (
                        "Optional row limit cap for this query (clamped to server hard limit)."
                    ),
                },
            },
            "required": ["sql"],
            "additionalProperties": False,
        },
        "annotations": dict(_READ_ONLY_ANNOTATIONS),
    },
    {
        "name": "explain_query",
        "description": (
            "Validate a read-only SQL query with the static firewall and return its "
            "non-executing EXPLAIN query plan."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "sql": {
                    "type": "string",
                    "description": "Read-only SQL query to explain.",
                },
                "max_rows": {
                    "type": "integer",
                    "minimum": 1,
                    "description": (
                        "Optional row limit cap applied before generating the query plan."
                    ),
                },
            },
            "required": ["sql"],
            "additionalProperties": False,
        },
        "annotations": dict(_READ_ONLY_ANNOTATIONS),
    },
    {
        "name": "check_sql",
        "description": (
            "Run static SQL firewall analysis without executing against the database. "
            "Reports policy violations, referenced tables, and the LIMIT-rewritten query."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "sql": {
                    "type": "string",
                    "description": "SQL text to statically inspect.",
                },
                "max_rows": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Optional row cap to apply during LIMIT rewriting.",
                },
            },
            "required": ["sql"],
            "additionalProperties": False,
        },
        "annotations": dict(_READ_ONLY_ANNOTATIONS),
    },
]

_TOOL_NAMES = frozenset(tool["name"] for tool in TOOL_DEFINITIONS)


def _jsonrpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(
    req_id: Any, code: int, message: str, data: dict[str, Any] | None = None
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": error}


def _tool_ok(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(payload, indent=2)}],
        "structuredContent": payload,
        "isError": False,
    }


def _tool_error(
    error_code: str, message: str, extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    payload: dict[str, Any] = {"error": error_code, "message": message}
    if extra:
        payload.update(extra)
    return {
        "content": [{"type": "text", "text": json.dumps(payload, indent=2)}],
        "isError": True,
    }


class MCPServer:
    """JSON-RPC 2.0 MCP server exposing read-safe database tools over stdio."""

    def __init__(self, guard: DatabaseGuard) -> None:
        self.guard = guard
        self.initialized = False

    def handle_message(self, message: Any) -> dict[str, Any] | None:
        """Process a single parsed JSON-RPC 2.0 message and return a response or None."""
        if not isinstance(message, dict):
            return _jsonrpc_error(None, INVALID_REQUEST, "Request must be a JSON object")

        if message.get("jsonrpc") != "2.0":
            return _jsonrpc_error(
                message.get("id"),
                INVALID_REQUEST,
                "Missing or invalid 'jsonrpc' field (expected '2.0')",
            )

        method = message.get("method")
        if not isinstance(method, str) or not method:
            return _jsonrpc_error(
                message.get("id"),
                INVALID_REQUEST,
                "Missing or invalid 'method' field",
            )

        is_notification = "id" not in message
        req_id = message.get("id")
        params = message.get("params")
        if params is not None and not isinstance(params, dict):
            if is_notification:
                return None
            return _jsonrpc_error(req_id, INVALID_PARAMS, "'params' must be a JSON object")
        params = params or {}

        # Notifications produce no response per JSON-RPC 2.0 specification.
        if method == "notifications/initialized":
            self.initialized = True
            return None
        if method.startswith("notifications/"):
            return None
        if is_notification:
            return None

        try:
            if method == "initialize":
                return _jsonrpc_result(req_id, self._handle_initialize(params))
            if method == "ping":
                return _jsonrpc_result(req_id, {})
            if method == "tools/list":
                return _jsonrpc_result(req_id, {"tools": TOOL_DEFINITIONS})
            if method == "tools/call":
                return self._handle_tools_call(req_id, params)
            return _jsonrpc_error(req_id, METHOD_NOT_FOUND, f"Method not found: {method}")
        except Exception as exc:  # pragma: no cover - defensive fallback
            return _jsonrpc_error(req_id, INTERNAL_ERROR, f"Internal server error: {exc}")

    def _handle_initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        requested = params.get("protocolVersion")
        version = (
            requested
            if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS
            else DEFAULT_PROTOCOL_VERSION
        )
        return {
            "protocolVersion": version,
            "capabilities": {
                "tools": {"listChanged": False},
            },
            "serverInfo": {
                "name": SERVER_NAME,
                "version": SERVER_VERSION,
            },
            "instructions": (
                "Read-only SQL introspection and query-plan MCP server. "
                "All SQL queries are statically validated by the DDL/DML firewall, "
                "capped with LIMIT, blocked from system catalogs, and scrubbed for PII."
            ),
        }

    def _handle_tools_call(self, req_id: Any, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        if not isinstance(name, str) or name not in _TOOL_NAMES:
            return _jsonrpc_error(req_id, INVALID_PARAMS, f"Unknown tool: {name!r}")

        raw_args = params.get("arguments", {})
        if not isinstance(raw_args, dict):
            return _jsonrpc_error(req_id, INVALID_PARAMS, "Tool 'arguments' must be a JSON object")

        if name == "list_tables":
            schema = raw_args.get("schema")
            if schema is not None and not isinstance(schema, str):
                return _jsonrpc_error(req_id, INVALID_PARAMS, "'schema' must be a string")
            try:
                tables = self.guard.list_tables(schema=schema)
                payload = {
                    "dialect": self.guard.backend.dialect if self.guard.backend else None,
                    "count": len(tables),
                    "tables": [t.to_dict() for t in tables],
                }
                return _jsonrpc_result(req_id, _tool_ok(payload))
            except (PermissionError, ValueError, DatabaseError, RuntimeError) as exc:
                return _jsonrpc_result(req_id, _tool_error(type(exc).__name__, str(exc)))

        if name == "describe_table":
            table = raw_args.get("table")
            schema = raw_args.get("schema")
            if not isinstance(table, str) or not table.strip():
                return _jsonrpc_error(
                    req_id, INVALID_PARAMS, "'table' is required and must be a non-empty string"
                )
            if schema is not None and not isinstance(schema, str):
                return _jsonrpc_error(req_id, INVALID_PARAMS, "'schema' must be a string")
            try:
                table_schema = self.guard.describe_table(table=table, schema=schema)
                return _jsonrpc_result(req_id, _tool_ok(table_schema.to_dict()))
            except (
                TableNotFoundError,
                PermissionError,
                ValueError,
                DatabaseError,
                RuntimeError,
            ) as exc:
                return _jsonrpc_result(req_id, _tool_error(type(exc).__name__, str(exc)))

        if name in ("safe_query", "explain_query", "check_sql"):
            sql = raw_args.get("sql")
            if not isinstance(sql, str):
                return _jsonrpc_error(
                    req_id, INVALID_PARAMS, "'sql' is required and must be a string"
                )
            max_rows = raw_args.get("max_rows")
            if max_rows is not None and (
                not isinstance(max_rows, int) or isinstance(max_rows, bool)
            ):
                return _jsonrpc_error(req_id, INVALID_PARAMS, "'max_rows' must be an integer")

            if name == "check_sql":
                analysis = self.guard.check_sql(sql, max_rows=max_rows)
                return _jsonrpc_result(req_id, _tool_ok(analysis.to_dict()))

            if name == "safe_query":
                try:
                    result = self.guard.safe_query(sql, max_rows=max_rows)
                    return _jsonrpc_result(req_id, _tool_ok(result.to_dict()))
                except SQLPolicyViolationError as exc:
                    return _jsonrpc_result(
                        req_id,
                        _tool_error(
                            "SQL_POLICY_VIOLATION",
                            str(exc),
                            {"analysis": exc.result.to_dict()},
                        ),
                    )
                except (DatabaseError, RuntimeError) as exc:
                    return _jsonrpc_result(req_id, _tool_error(type(exc).__name__, str(exc)))

            # explain_query
            try:
                plan = self.guard.explain_query(sql, max_rows=max_rows)
                return _jsonrpc_result(req_id, _tool_ok(plan.to_dict()))
            except SQLPolicyViolationError as exc:
                return _jsonrpc_result(
                    req_id,
                    _tool_error(
                        "SQL_POLICY_VIOLATION",
                        str(exc),
                        {"analysis": exc.result.to_dict()},
                    ),
                )
            except (DatabaseError, RuntimeError) as exc:
                return _jsonrpc_result(req_id, _tool_error(type(exc).__name__, str(exc)))

        return _jsonrpc_error(req_id, INVALID_PARAMS, f"Unknown tool: {name!r}")

    def handle_raw_line(self, raw_payload: str) -> dict[str, Any] | list[dict[str, Any]] | None:
        """Parse and dispatch a single JSON-RPC payload string (object or batch array)."""
        try:
            parsed = json.loads(raw_payload)
        except json.JSONDecodeError as exc:
            return _jsonrpc_error(None, PARSE_ERROR, f"Parse error: {exc.msg}")

        if isinstance(parsed, list):
            if not parsed:
                return _jsonrpc_error(None, INVALID_REQUEST, "Empty JSON-RPC batch is invalid")
            responses = [resp for item in parsed if (resp := self.handle_message(item)) is not None]
            return responses or None

        return self.handle_message(parsed)

    def serve(self, stdin: TextIO | None = None, stdout: TextIO | None = None) -> None:
        """Run the blocking stdio JSON-RPC 2.0 server loop until EOF."""
        in_stream = stdin or sys.stdin
        out_stream = stdout or sys.stdout

        while True:
            line = in_stream.readline()
            if not line:
                break
            stripped = line.strip()
            if not stripped:
                continue

            # Support optional Content-Length framed transport as well as standard NDJSON
            framed = False
            if stripped.lower().startswith("content-length:"):
                framed = True
                try:
                    length = int(stripped.split(":", 1)[1].strip())
                except ValueError:
                    resp = _jsonrpc_error(None, PARSE_ERROR, "Invalid Content-Length header")
                    out_stream.write(json.dumps(resp) + "\n")
                    out_stream.flush()
                    continue
                # Consume remaining headers up to blank separator line
                while True:
                    hdr = in_stream.readline()
                    if not hdr or hdr.strip() == "":
                        break
                payload = in_stream.read(length)
            else:
                payload = stripped

            response = self.handle_raw_line(payload)
            if response is not None:
                encoded = json.dumps(response, separators=(",", ":"))
                if framed:
                    body = encoded.encode("utf-8")
                    out_stream.write(f"Content-Length: {len(body)}\r\n\r\n{encoded}")
                else:
                    out_stream.write(encoded + "\n")
                out_stream.flush()
