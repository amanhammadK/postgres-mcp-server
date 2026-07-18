import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { z } from "zod";
import { query, listTables, describeTable, getSchema, testConnection } from "./tools/db.js";

export const server = new Server(
  { name: "postgres-mcp-server", version: "1.0.0" },
  { capabilities: { tools: {} } }
);

server.setRequestHandler("list_tools", async () => ({
  tools: [
    {
      name: "query",
      description: "Execute a SQL query against the database",
      inputSchema: {
        type: "object",
        properties: {
          sql: { type: "string" },
          params: { type: "array", items: { type: "string" } },
        },
        required: ["sql"],
      },
    },
    {
      name: "list_tables",
      description: "List all tables in a schema",
      inputSchema: {
        type: "object",
        properties: { schema: { type: "string", default: "public" } },
      },
    },
    {
      name: "describe_table",
      description: "Describe columns of a table",
      inputSchema: {
        type: "object",
        properties: {
          table: { type: "string" },
          schema: { type: "string", default: "public" },
        },
        required: ["table"],
      },
    },
    {
      name: "get_schema",
      description: "Get full database schema overview",
      inputSchema: { type: "object", properties: {} },
    },
    {
      name: "test_connection",
      description: "Test database connectivity and return server version",
      inputSchema: { type: "object", properties: {} },
    },
  ],
}));

server.setRequestHandler("call_tool", async (request) => {
  const { name, arguments: args } = request.params;
  switch (name) {
    case "query":
      return { content: [{ type: "text", text: JSON.stringify(await query(args.sql, args.params || []), null, 2) }] };
    case "list_tables":
      return { content: [{ type: "text", text: JSON.stringify(await listTables(args.schema), null, 2) }] };
    case "describe_table":
      return { content: [{ type: "text", text: JSON.stringify(await describeTable(args.table, args.schema), null, 2) }] };
    case "get_schema":
      return { content: [{ type: "text", text: JSON.stringify(await getSchema(), null, 2) }] };
    case "test_connection":
      return { content: [{ type: "text", text: JSON.stringify(await testConnection(), null, 2) }] };
    default:
      throw new Error("Unknown tool");
  }
});
