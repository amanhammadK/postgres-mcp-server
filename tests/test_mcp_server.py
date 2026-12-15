"""End-to-end stdio JSON-RPC 2.0 protocol tests for the MCP server."""

from __future__ import annotations

import io
import json
from typing import Any

from pg_mcp_guard.engine import DatabaseGuard
from pg_mcp_guard.mcp_server import (
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    MCPServer,
)


def _run_mcp_session(guard: DatabaseGuard, messages: list[dict[str, Any] | str]) -> list[Any]:
    lines: list[str] = []
    for msg in messages:
        lines.append(msg if isinstance(msg, str) else json.dumps(msg))
    stdin = io.StringIO("\n".join(lines) + "\n")
    stdout = io.StringIO()

    server = MCPServer(guard)
    server.serve(stdin=stdin, stdout=stdout)

    out_lines = [line for line in stdout.getvalue().splitlines() if line.strip()]
    return [json.loads(line) for line in out_lines]


def test_mcp_lifecycle_ping_and_tools_list(demo_guard: DatabaseGuard) -> None:
    responses = _run_mcp_session(
        demo_guard,
        [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest-client", "version": "1.0"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
        ],
    )

    # Notification produces no response -> exactly 3 responses
    assert len(responses) == 3

    init_resp, ping_resp, tools_resp = responses
    assert init_resp["id"] == 1
    assert init_resp["result"]["protocolVersion"] == "2024-11-05"
    assert init_resp["result"]["serverInfo"]["name"] == "postgres-mcp-server"
    assert "tools" in init_resp["result"]["capabilities"]

    assert ping_resp == {"jsonrpc": "2.0", "id": 2, "result": {}}

    tools = tools_resp["result"]["tools"]
    tool_names = [t["name"] for t in tools]
    assert tool_names == [
        "list_tables",
        "describe_table",
        "safe_query",
        "explain_query",
        "check_sql",
    ]
    for tool in tools:
        assert tool["inputSchema"]["type"] == "object"
        assert tool["annotations"]["readOnlyHint"] is True
        assert tool["annotations"]["destructiveHint"] is False


def test_mcp_all_five_tools_end_to_end(demo_guard: DatabaseGuard) -> None:
    responses = _run_mcp_session(
        demo_guard,
        [
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": "list_tables", "arguments": {}},
            },
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {"name": "describe_table", "arguments": {"table": "customers"}},
            },
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {
                    "name": "safe_query",
                    "arguments": {
                        "sql": "SELECT id, email, ssn FROM customers ORDER BY id",
                        "max_rows": 2,
                    },
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 13,
                "method": "tools/call",
                "params": {
                    "name": "explain_query",
                    "arguments": {"sql": "SELECT * FROM orders WHERE customer_id = 1"},
                },
            },
            {
                "jsonrpc": "2.0",
                "id": 14,
                "method": "tools/call",
                "params": {
                    "name": "check_sql",
                    "arguments": {"sql": "SELECT id FROM products", "max_rows": 15},
                },
            },
        ],
    )

    assert len(responses) == 5

    # 1. list_tables
    r_tables = responses[0]["result"]
    assert r_tables["isError"] is False
    assert r_tables["structuredContent"]["count"] == 3

    # 2. describe_table
    r_desc = responses[1]["result"]
    assert r_desc["isError"] is False
    cols = {c["name"]: c for c in r_desc["structuredContent"]["columns"]}
    assert cols["ssn"]["pii_category"] == "ssn"

    # 3. safe_query
    r_query = responses[2]["result"]
    assert r_query["isError"] is False
    q_data = r_query["structuredContent"]
    assert q_data["row_count"] == 2
    assert q_data["rows"][0][1] == "a***@example.com"
    assert q_data["rows"][0][2] == "***-**-6789"
    assert json.loads(r_query["content"][0]["text"])["row_count"] == 2

    # 4. explain_query
    r_explain = responses[3]["result"]
    assert r_explain["isError"] is False
    assert r_explain["structuredContent"]["dialect"] == "sqlite"
    assert len(r_explain["structuredContent"]["plan_nodes"]) >= 1

    # 5. check_sql
    r_check = responses[4]["result"]
    assert r_check["isError"] is False
    assert r_check["structuredContent"]["allowed"] is True
    assert r_check["structuredContent"]["rewritten_sql"] == "SELECT id FROM products LIMIT 15"


def test_mcp_error_handling_and_policy_violations(demo_guard: DatabaseGuard) -> None:
    responses = _run_mcp_session(
        demo_guard,
        [
            "{not valid json",
            {"jsonrpc": "1.0", "id": 1, "method": "ping"},
            {"jsonrpc": "2.0", "id": 2, "method": "unknown/method"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "no_such_tool", "arguments": {}},
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "describe_table", "arguments": {}},
            },
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "safe_query",
                    "arguments": {"sql": "DROP TABLE customers"},
                },
            },
        ],
    )

    assert responses[0]["error"]["code"] == PARSE_ERROR
    assert responses[1]["error"]["code"] == INVALID_REQUEST
    assert responses[2]["error"]["code"] == METHOD_NOT_FOUND
    assert responses[3]["error"]["code"] == INVALID_PARAMS
    assert responses[4]["error"]["code"] == INVALID_PARAMS

    # Policy violations return an MCP tool error (isError: True), not a transport crash
    blocked = responses[5]["result"]
    assert blocked["isError"] is True
    payload = json.loads(blocked["content"][0]["text"])
    assert payload["error"] == "SQL_POLICY_VIOLATION"
    assert payload["analysis"]["allowed"] is False


def test_mcp_content_length_framing(demo_guard: DatabaseGuard) -> None:
    body = json.dumps({"jsonrpc": "2.0", "id": 7, "method": "ping"})
    framed = f"Content-Length: {len(body.encode('utf-8'))}\r\n\r\n{body}"
    stdin = io.StringIO(framed)
    stdout = io.StringIO()

    MCPServer(demo_guard).serve(stdin=stdin, stdout=stdout)
    raw_out = stdout.getvalue()
    assert raw_out.startswith("Content-Length:")
    _, json_part = raw_out.split("\r\n\r\n", 1)
    assert json.loads(json_part) == {"jsonrpc": "2.0", "id": 7, "result": {}}
