# postgres-mcp-server

Read-safe SQLite and PostgreSQL introspection and query-plan MCP server (`pg_mcp_guard`) with a static DDL/DML firewall, automatic row caps, system catalog blocking, and PII column masking.

Zero third-party runtime dependencies are required for the CLI, MCP server, and SQLite backend. PostgreSQL connections use the optional `psycopg` adapter when a `postgresql://` DSN is provided.

## Architecture

```
MCP Client / CLI
      |
      v
+--------------------+     +-----------------------------+
|  MCPServer (stdio) | --> |  DatabaseGuard              |
|  JSON-RPC 2.0      |     |   1. SQL Lexer & Firewall   |
+--------------------+     |      - Block DDL/DML/DCL    |
                           |      - Block multi-stmt     |
                           |      - Block pg_*/sqlite_*  |
                           |      - Enforce LIMIT cap    |
                           |   2. Read-Only Backend      |
                           |      - SQLite (authorizer   |
                           |        + PRAGMA query_only) |
                           |      - Postgres (READ ONLY  |
                           |        tx + timeout)        |
                           |   3. PII Column/Value Mask  |
                           +-----------------------------+
```

## Features

- **Static SQL read-only firewall**: Tokenizes PostgreSQL and SQLite SQL (including dollar-quoted strings, nested block comments, and quoted identifiers) to reject `INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `TRUNCATE`, `GRANT`, `REVOKE`, `COPY`, `CREATE`, `MERGE`, `PRAGMA`, writable CTEs, `SELECT ... INTO`, `FOR UPDATE`/`FOR SHARE`, dangerous functions (`pg_read_file`, `pg_sleep`, `lo_export`, `dblink`), and multi-statement injection.
- **Automatic `LIMIT` enforcement**: Appends `LIMIT <max_rows>` when omitted, inserts `LIMIT` before `OFFSET`, rewrites `LIMIT ALL`, wraps `FETCH FIRST`, and clamps oversized limits to the configured cap.
- **System catalog protection**: Blocks queries and introspection against `pg_catalog`, `information_schema`, `pg_*` tables, and `sqlite_*` internal tables (including quoted forms).
- **Format-preserving PII masking**: Automatically masks sensitive columns (`email`, `ssn`, `phone`, `credit_card`, `password`, `api_key`, `dob`, `passport`) plus user-specified `--pii-column` names and aliased email/SSN values.
- **Defense-in-depth read-only execution**: SQLite runs with `mode=ro`, `PRAGMA query_only = ON`, and a per-query `set_authorizer` callback. PostgreSQL runs inside `SET TRANSACTION READ ONLY` with `statement_timeout` and automatic rollback.
- **Stdio JSON-RPC 2.0 MCP server**: Implements `initialize`, `notifications/initialized`, `ping`, `tools/list`, and `tools/call` with JSON Schema validation and MCP tool annotations (`readOnlyHint`, `destructiveHint`).

## Installation

Install directly from GitHub (pure Python 3.10+ stdlib runtime):

```bash
pip install git+https://github.com/amanhammadK/postgres-mcp-server.git
```

To enable PostgreSQL connections (`--dsn postgresql://...`), install the optional `psycopg` driver:

```bash
pip install "psycopg[binary]>=3.1"
```

## Quick Start (CLI)

Try the built-in seeded SQLite database with `--demo`:

```bash
postgres-mcp-server tables --demo
```

Sample output:

```text
+--------+-----------+-------+---------+------+
| schema | name      | type  | columns | rows |
+--------+-----------+-------+---------+------+
| main   | customers | table | 7       | 3    |
| main   | orders    | table | 7       | 4    |
| main   | products  | table | 5       | 3    |
+--------+-----------+-------+---------+------+
```

Run a guarded query with automatic `LIMIT` enforcement and PII masking:

```bash
postgres-mcp-server query "SELECT id, full_name, email, phone, ssn FROM customers ORDER BY id" --demo --max-rows 2
```

Sample output:

```text
+----+--------------+------------------+--------------+-------------+
| id | full_name    | email            | phone        | ssn         |
+----+--------------+------------------+--------------+-------------+
| 1  | Alice Mercer | a***@example.com | ***-***-0192 | ***-**-6789 |
| 2  | Brian Chen   | b***@acme.io     | ***-***-0148 | ***-**-4321 |
+----+--------------+------------------+--------------+-------------+
Summary: rows=2 | limit=2 | limit_enforced=yes | masked_pii=[email, phone, ssn]
```

Inspect a query plan without executing writes:

```bash
postgres-mcp-server explain "SELECT * FROM orders WHERE customer_id = 1" --demo
```

Sample output:

```text
Dialect: sqlite
SQL: SELECT * FROM orders WHERE customer_id = 1 LIMIT 100
Plan:
- SEARCH orders USING INDEX idx_orders_customer_id (customer_id=?)
```

Statically check SQL without connecting to any database (exits `0` if allowed, `2` if blocked):

```bash
postgres-mcp-server check "WITH d AS (DELETE FROM customers RETURNING *) SELECT * FROM d"
```

Sample output:

```text
Status: BLOCKED
Statement: WITH
Tables: customers
Violations:
  - [FORBIDDEN_KEYWORD] at offset 11: Write/DDL/DCL keyword 'DELETE' is forbidden in read-only queries
  - [FORBIDDEN_KEYWORD] at offset 33: Write/DDL/DCL keyword 'RETURNING' is forbidden in read-only queries
```

## Running the MCP Server

Start the stdio JSON-RPC 2.0 server against a SQLite file, PostgreSQL DSN, or the demo database:

```bash
postgres-mcp-server serve --dsn ./app.sqlite --max-rows 100
postgres-mcp-server serve --dsn "postgresql://readonly:secret@localhost:5432/analytics" --max-rows 50
postgres-mcp-server serve --demo
```

Example MCP client configuration (`mcp.json`):

```json
{
  "mcpServers": {
    "postgres-guard": {
      "command": "postgres-mcp-server",
      "args": [
        "serve",
        "--dsn",
        "postgresql://readonly:secret@localhost:5432/analytics",
        "--max-rows",
        "100"
      ]
    }
  }
}
```

### Exposed MCP Tools

| Tool | Read-Only | Description |
| --- | --- | --- |
| `list_tables` | Yes | Lists user-accessible tables and views (excluding system catalogs). |
| `describe_table` | Yes | Returns columns, types, nullability, primary keys, foreign keys, indexes, and PII classifications. |
| `safe_query` | Yes | Validates SQL via the firewall, enforces `LIMIT`, executes read-only, and masks PII columns. |
| `explain_query` | Yes | Validates SQL and returns a non-executing `EXPLAIN` query plan. |
| `check_sql` | Yes | Runs static firewall analysis without touching the database. |

## CLI Reference

### Subcommands

| Subcommand | Description | Exit Codes |
| --- | --- | --- |
| `serve` | Run the stdio JSON-RPC 2.0 MCP server. | `0` clean EOF, `1` error |
| `check <sql>` | Statically analyze SQL with the read-only firewall. | `0` allowed, `2` blocked |
| `tables` | List user tables and views. | `0` ok, `1` error |
| `describe <table>` | Inspect columns, keys, indexes, and PII classifications. | `0` ok, `1` error |
| `query <sql>` | Run a firewall-validated, row-capped, PII-masked query. | `0` ok, `1` error, `2` blocked |
| `explain <sql>` | Generate a non-executing `EXPLAIN` plan. | `0` ok, `1` error, `2` blocked |

### Common Flags

| Flag | Default | Description |
| --- | --- | --- |
| `--dsn <dsn>` | `PG_MCP_DSN` / `DATABASE_URL` | SQLite file path, `sqlite:///...`, or `postgresql://...` DSN. |
| `--demo` | `false` | Use the seeded in-memory SQLite sample database. |
| `--max-rows <n>` | `100` | Default `LIMIT` enforced on queries. |
| `--hard-max-rows <n>` | `1000` | Upper ceiling for per-query `max_rows` overrides. |
| `--pii-column <name>` | none | Extra column name to mask as PII (repeatable or comma-separated). |
| `--no-mask` | `false` | Disable PII column and value masking. |
| `--block-comments` | `false` | Reject SQL comments instead of stripping them before execution. |
| `--allow-table <name>` | all user tables | Restrict queries and inspection to an explicit table allowlist. |
| `--timeout-ms <ms>` | `5000` | PostgreSQL `statement_timeout` in milliseconds. |
| `--format <text\|json>` | `text` | Output format for CLI subcommands. |

## Development and Testing

```bash
pip install -e ".[dev]"
ruff check src tests
ruff format --check src tests
pytest -q
```

## License

MIT License. See [LICENSE](LICENSE).
