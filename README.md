# Postgres MCP Server

![Version](https://img.shields.io/badge/version-2.0.0-blue) ![License](https://img.shields.io/badge/license-MIT-green) ![MCP](https://img.shields.io/badge/MCP-server-orange)

An AI-powered PostgreSQL database agent that integrates with LLMs to analyze database schemas, generate SQL queries from natural language, and explain query execution plans with index optimization suggestions.

## Features

- **Schema Analysis** -- Uses AI to detect normalization issues, missing indexes, naming inconsistencies, and design problems, returning a schema health score from 1-10.
- **Natural Language to SQL** -- Converts plain English descriptions into optimized SQL queries with explanations, assumptions, and alternative approaches.
- **Query Plan Explanation** -- Analyzes SQL query execution, identifies performance bottlenecks, and recommends indexes (btree, gin, gist, hash) with specific column suggestions.

## Architecture

The server implements the Model Context Protocol (MCP) over stdio transport. Each tool call is validated through Zod schemas before being dispatched to an OpenAI-compatible LLM. The LLM responses are constrained to structured JSON via `response_format: { type: "json_object" }` and low-temperature sampling (0.1) for deterministic output. The server supports both direct OpenAI endpoints and LiteLLM proxy for enterprise environments.

```
MCP Client  <-->  StdioTransport  <-->  MCP Server  <-->  OpenAI/LiteLLM
                                        Zod Validation     pg (optional)
```

## Prerequisites

- Node.js 18+ (runtime uses `--experimental-vm-modules` for Jest)
- OpenAI API key or LiteLLM proxy endpoint
- PostgreSQL driver is installed but optional -- the agent operates on schema text, not a live database

## Quick Start

```bash
git clone <repository-url>
cd postgres-mcp-server
npm install
cp .env.example .env
```

Edit `.env` and add your OpenAI API key:

```
OPENAI_API_KEY=sk-your-key-here
```

Start the server:

```bash
npm start
```

The server listens on stdio and can be configured as an MCP tool in any MCP-compatible client.

## Configuration

The server reads environment variables from `.env` or the process environment:

| Variable | Required | Default | Description |
|---|---|---|---|
| `OPENAI_API_KEY` | Yes (if no `LLM_API_KEY`) | -- | OpenAI API key |
| `LLM_API_KEY` | Yes (if no `OPENAI_API_KEY`) | -- | API key for LiteLLM proxy |
| `LLM_BASE_URL` | No | `https://api.openai.com/v1` | Base URL for OpenAI-compatible API (set to LiteLLM proxy endpoint) |
| `LLM_MODEL` | No | `gpt-4o-mini` | Model identifier to use for completions |

For LiteLLM proxy usage:

```
LLM_BASE_URL=http://localhost:4000/v1
LLM_API_KEY=sk-your-litellm-key
LLM_MODEL=gpt-4o-mini
```

## Usage

### `analyze_schema`

Analyzes SQL schema definitions for design issues, missing indexes, and normalization problems. Returns a health score and actionable recommendations.

**Input Parameters:**

| Parameter | Type | Required | Description |
|---|---|---|---|
| `schemaSql` | string | Yes | SQL schema definitions (CREATE TABLE statements, etc.) |
| `databaseSize` | string | No | Relative database size: `small`, `medium`, or `large` |

**Example (MCP client call):**

```json
{
  "name": "analyze_schema",
  "arguments": {
    "schemaSql": "CREATE TABLE users (id SERIAL PRIMARY KEY, email VARCHAR(255)); CREATE TABLE orders (id SERIAL PRIMARY KEY, user_id INT, total DECIMAL);",
    "databaseSize": "small"
  }
}
```

**Sample JSON output:**

```json
{
  "schemaLength": 128,
  "databaseSize": "small",
  "overview": "Two-table schema with users and orders. Basic structure but lacks foreign key constraints and indexes.",
  "issues": [
    {
      "severity": "high",
      "category": "design",
      "description": "Missing foreign key constraint on orders.user_id referencing users.id",
      "suggestion": "Add FOREIGN KEY (user_id) REFERENCES users(id)"
    },
    {
      "severity": "medium",
      "category": "indexing",
      "description": "No index on orders.user_id for join performance",
      "suggestion": "CREATE INDEX idx_orders_user_id ON orders(user_id)"
    }
  ],
  "missingIndexes": [
    { "table": "orders", "columns": ["user_id"], "reasoning": "Foreign key to users.id -- improves JOIN performance" }
  ],
  "normalizationSuggestions": [],
  "relationships": "users has a one-to-many relationship with orders via orders.user_id",
  "score": 6,
  "model": "gpt-4o-mini",
  "analyzedAt": "2026-07-16T12:00:00.000Z"
}
```

### `generate_query`

Converts natural language descriptions into SQL queries with explanations, assumptions, and optimization tips.

**Input Parameters:**

| Parameter | Type | Required | Description |
|---|---|---|---|
| `naturalLanguage` | string | Yes | Natural language description of the desired query |
| `schemaContext` | string | No | Table schemas or schema context for accurate query generation |
| `dialect` | string | No | SQL dialect: `postgresql` (default) or `standard` |

**Example (MCP client call):**

```json
{
  "name": "generate_query",
  "arguments": {
    "naturalLanguage": "Find all users who placed orders totaling more than $100 in the last month",
    "schemaContext": "users(id, email, name, created_at); orders(id, user_id, total, ordered_at)",
    "dialect": "postgresql"
  }
}
```

**Sample JSON output:**

```json
{
  "naturalLanguage": "Find all users who placed orders totaling more than $100 in the last month",
  "dialect": "postgresql",
  "schemaProvided": true,
  "query": "SELECT u.id, u.name, u.email, SUM(o.total) AS total_spent\nFROM users u\nJOIN orders o ON o.user_id = u.id\nWHERE o.ordered_at >= NOW() - INTERVAL '1 month'\nGROUP BY u.id, u.name, u.email\nHAVING SUM(o.total) > 100\nORDER BY total_spent DESC;",
  "explanation": "Joins users and orders tables, filters to last month's orders, groups by user, and filters groups with totals over $100.",
  "assumptions": ["ordered_at is a timestamp column", "total is a numeric/decimal column"],
  "alternatives": ["Use a subquery with EXISTS for partial matches", "Add pagination with LIMIT/OFFSET for large result sets"],
  "optimizationTips": ["Add a composite index on orders(user_id, ordered_at, total)", "Consider partial index on orders where ordered_at > last month"],
  "model": "gpt-4o-mini",
  "generatedAt": "2026-07-16T12:00:00.000Z"
}
```

### `explain_query`

Analyzes a SQL query, breaks down its execution plan, identifies bottlenecks, and recommends indexes.

**Input Parameters:**

| Parameter | Type | Required | Description |
|---|---|---|---|
| `query` | string | Yes | SQL query to analyze |
| `queryPlan` | string | No | EXPLAIN ANALYZE output for deeper analysis |
| `schemaContext` | string | No | Relevant schema context for index suggestions |

**Example (MCP client call):**

```json
{
  "name": "explain_query",
  "arguments": {
    "query": "SELECT u.name, COUNT(o.id) FROM users u LEFT JOIN orders o ON o.user_id = u.id WHERE u.created_at > '2026-01-01' GROUP BY u.id, u.name;",
    "schemaContext": "users(id, name, created_at); orders(id, user_id, total)"
  }
}
```

**Sample JSON output:**

```json
{
  "queryLength": 115,
  "hasQueryPlan": false,
  "purpose": "Retrieves user names and their order counts for users created after January 1, 2026.",
  "executionPlan": [
    "Seq Scan on users filtering by created_at > '2026-01-01'",
    "Hash Left Join with orders on user_id",
    "Hash Aggregate grouping by u.id, u.name"
  ],
  "bottlenecks": [
    "Full table scan on users without index on created_at",
    "Potential large hash table if many users match"
  ],
  "indexSuggestions": [
    { "table": "users", "columns": ["created_at", "id", "name"], "type": "btree", "reasoning": "Covering index for the filter and GROUP BY" },
    { "table": "orders", "columns": ["user_id"], "type": "btree", "reasoning": "Improves join performance" }
  ],
  "rewriteSuggestions": [
    "Consider adding created_at index before running at scale",
    "Use a materialized view if this is a frequent reporting query"
  ],
  "overallRating": "fair",
  "model": "gpt-4o-mini",
  "analyzedAt": "2026-07-16T12:00:00.000Z"
}
```

## Docker

Build the image:

```bash
docker build -t postgres-mcp-server .
```

Run the container with environment variables:

```bash
docker run -e OPENAI_API_KEY=sk-your-key-here postgres-mcp-server
```

## Development

Run tests:

```bash
npm test
```

The test suite mocks the LLM client and validates tool dispatch, Zod schema validation, agent functions, and error handling across all three tools.

Lint and format:

```bash
npm run lint
npm run format
```

## Project Structure

```
postgres-mcp-server/
  index.js                # Entry point -- connects server to stdio transport
  src/
    mcpServer.js          # MCP server setup, tool definitions, request handlers
    postgresAgent.js      # LLM-powered agent implementations for all 3 tools
    schemas.js            # Zod validation schemas for all tool inputs
    llm.js                # OpenAI client singleton with LiteLLM proxy support
  tests/
    mcp.test.js           # Server-level tests for tool listing, dispatch, and validation
    postgresAgent.test.js # Agent-level tests for schema analysis, query generation, and explanation
  Dockerfile              # Multi-stage build for production deployment
  nxm.yaml                # NxM marketplace and runtime configuration
```

## License

MIT
