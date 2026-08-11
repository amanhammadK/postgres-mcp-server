# postgres-mcp-server

MCP server for PostgreSQL database queries with schema introspection

## Quick Start

```bash
npm install
cp .env.example .env
# Edit .env with your credentials
npm run dev
```

## Environment Variables

| Variable | Required |
|----------|----------|
| `DATABASE_URL` | Required |

Copy `.env.example` to `.env` and fill in values.


## Tools

- **query** — Execute a read-only SQL query
- **list_tables** — List all tables with columns and types
- **describe_table** — Get detailed schema for a table

## Docker

```bash
docker build -t postgres-mcp-server .
docker run -p 8080:8080 --env-file .env postgres-mcp-server
```

## Health Check

```bash
curl http://localhost:8080/health
```

## API

Connect via MCP protocol:
- **SSE endpoint:** `http://localhost:8080/sse`
- **Message endpoint:** `http://localhost:8080/message`

## License

MIT
