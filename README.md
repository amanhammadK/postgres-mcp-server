# Postgres MCP Server

An MCP Server that allows AI agents to interact with a simulated PostgreSQL database directly in memory via `pg-mem`.

## Features

- Fully functional in-memory PostgreSQL database simulation.
- Seeded with sample `users` and `orders` tables.
- Supports generic ANSI SQL execution and schema introspection.

## Tools

- `list_tables`: List all tables in the public schema.
- `describe_table`: Describe the columns and types of a specific table.
- `execute_query`: Run generic SQL queries (e.g. `SELECT * FROM users`).

## Installation

```bash
npm install
npm start
```
