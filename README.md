# Postgres MCP Server

A Model Context Protocol server that gives agents safe, read-oriented access to a PostgreSQL database via the `pg` driver — list tables, describe columns, inspect the schema, and run queries.

## Why this exists

Agents that answer "how many active users signed up this week?" need database access without a human writing SQL by hand. This server exposes introspection and querying as tools, with connection pooling and clear error reporting.

## Install

```bash
npm install
```

## Configure

```env
DATABASE_URL=postgres://user:pass@localhost:5432/mydb
PORT=8080
```

## Run

```bash
npm run build
npm start
```

SSE endpoint: `http://localhost:8080/sse`.

## Tools

| Tool | Purpose |
|------|---------|
| `query` | Run a parameterized SQL query |
| `list_tables` | Tables/views with row estimates |
| `describe_table` | Columns, types, nullability, PKs |
| `get_schema` | Full schema overview |
| `test_connection` | Connectivity + server version |

## Example

```json
{
  "tool": "describe_table",
  "arguments": { "table": "users", "schema": "public" }
}
```

## Notes

- Uses a short-lived `Pool` per query; connections are released in a `finally` block.
- `list_tables` reports `pg_class.reltuples` (estimate), not an exact count.
