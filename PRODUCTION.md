# Database Performance Advisor (formerly postgres-mcp-server)

A paid-tier MCP server that turns raw PostgreSQL into observable, optimizable infrastructure. Beyond executing queries, it acts as a **Database Performance Advisor**: it parses execution plans, recommends indexes, profiles latency, audits schema health, and de-risks schema migrations — the same intelligence that powers $79/hour DBA consultancies, delivered as a one-time $79 tool.

## Quick Start

```bash
npm install
cp .env.example .env
# Edit .env with your credentials
npm run dev
```

## Environment Variables

| Variable | Required | Purpose |
|----------|----------|---------|
| `DATABASE_URL` | Required | PostgreSQL connection string |
| `LLM_API_KEY` / `OPENAI_API_KEY` | Optional | Enables LLM narrative layers for plans & migrations |

## Tools

### Core access (CRUD)

- **query** — Execute a read-only SQL query
- **list_tables** — List all tables with columns and types
- **describe_table** — Get detailed schema for a table
- **get_schema** — Full database schema overview
- **test_connection** — Connectivity check + server version

### Legacy intelligence

- **analyze_schema** — Schema design, normalization, and health-score review
- **generate_query** — Natural language → optimized SQL
- **explain_query** — Execution plan + bottleneck + index analysis
- **optimize_query** — Query rewrite with index recommendations
- **analyze_query_patterns** — Slow/N+1/duplicate query detection
- **analyze_data_quality** — NULL, duplicate, and integrity checks

### Advisor tier (smart infrastructure)

- **analyze_execution_plan** — Parse EXPLAIN (JSON or text): sequential scan detection, index effectiveness, sorts, hot nodes, cost breakdown → actionable findings
- **suggest_indexes** — Index advisor: mines query predicates, validates against the existing catalog, emits `CREATE INDEX` DDL (btree/gin) ranked by usage
- **profile_performance** — Latency distribution (p50/p90/p95/p99), slow-query detection, connection pool saturation & wait analysis
- **assess_schema_health** — Unused-index detection, table-bloat estimation, redundant constraints → health score 0–100
- **assess_migration_risk** — Diffs current vs proposed schema, counts impacted workload queries, scores per-change risk (low/medium/high)
- **detect_query_anomalies** — Lock waits, idle-in-transaction, unbounded result sets, and temp-disk spills

Most Advisor tools accept either raw input data (logs, `pg_stat_statements` rows, pool stats) or a `connectionString` to **auto-collect live catalog data** from `pg_stat_user_tables`, `pg_stat_user_indexes`, `pg_stat_statements`, and `pg_stat_activity`.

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