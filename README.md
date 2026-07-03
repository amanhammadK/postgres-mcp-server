# Postgres MCP Server

A professional-grade Model Context Protocol (MCP) server for querying Postgres databases securely.

## Features

- **Database Queries**: Execute read-only SQL queries on a Postgres database.
- **Safety Checks**: Basic regex verification to prevent destructive statements (INSERT, UPDATE, DELETE).
- **Robust Validation**: Uses `zod` for strict parameter validation.
- **Test Coverage**: Fully tested using `jest`.
- **Code Quality**: Enforced via `eslint` and `prettier`.

## Configuration

This server relies on standard Postgres environment variables:
- `PGUSER`: Database user
- `PGPASSWORD`: Database password
- `PGHOST`: Database host (e.g., localhost)
- `PGPORT`: Database port (e.g., 5432)
- `PGDATABASE`: Database name

## Tools

### `execute_query`
Execute a read-only SQL query on the Postgres database.

**Arguments:**
- `query` (string): The SQL query (e.g., `SELECT * FROM users LIMIT 10`).
- `params` (array, optional): Parameterized query values.

## Usage with Claude Desktop

Add this to your `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "postgres": {
      "command": "node",
      "args": [
        "E:/Projects/nxm-project75-state/postgres-mcp-server/index.js"
      ],
      "env": {
        "PGUSER": "postgres",
        "PGPASSWORD": "password",
        "PGHOST": "localhost",
        "PGPORT": "5432",
        "PGDATABASE": "mydb"
      }
    }
  }
}
```

## Development

```bash
# Install dependencies
npm install

# Run tests
npm test

# Run linter
npm run lint

# Format code
npm run format
```
