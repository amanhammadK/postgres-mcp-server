import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { CallToolRequestSchema, ListToolsRequestSchema } from "@modelcontextprotocol/sdk/types.js";
import { z } from "zod";
import { query, listTables, describeTable, getSchema, testConnection } from "./tools/db.js";
import { analyzeSchema, generateQuery, explainQuery, optimizeQuery, analyzeQueryPatterns, analyzeDataQuality } from "./postgresAgent.js";

export const server = new Server(
  { name: "postgres-mcp-server", version: "1.0.0" },
  { capabilities: { tools: {} } }
);

server.setRequestHandler(ListToolsRequestSchema, async () => ({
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
    {
      name: "analyze_schema",
      description: "Analyze database schema for design issues, missing indexes, normalization opportunities, and health score",
      inputSchema: {
        type: "object",
        properties: {
          schemaSql: { type: "string", description: "The full schema SQL to analyze" },
          databaseSize: { type: "string", description: "Estimated database size" },
        },
        required: ["schemaSql"],
      },
    },
    {
      name: "generate_query",
      description: "Convert natural language description into SQL query with optimization tips",
      inputSchema: {
        type: "object",
        properties: {
          naturalLanguage: { type: "string", description: "Description of what the query should do" },
          schemaContext: { type: "string", description: "Relevant schema context" },
          dialect: { type: "string", description: "Database dialect (postgresql, mysql, etc.)" },
        },
        required: ["naturalLanguage"],
      },
    },
    {
      name: "explain_query",
      description: "Get detailed query analysis with execution plan, bottlenecks, and index suggestions",
      inputSchema: {
        type: "object",
        properties: {
          query: { type: "string", description: "The SQL query to explain" },
          dialect: { type: "string", description: "Database dialect" },
          schemaContext: { type: "string", description: "Relevant schema context" },
        },
        required: ["query"],
      },
    },
    {
      name: "optimize_query",
      description: "Analyze and rewrite queries for better performance with index recommendations",
      inputSchema: {
        type: "object",
        properties: {
          query: { type: "string", description: "The SQL query to optimize" },
          databaseType: { type: "string", description: "Target database type" },
          tableSchemas: {
            type: "array",
            description: "Array of table schemas with columns, indexes, and row counts",
            items: {
              type: "object",
              properties: {
                tableName: { type: "string" },
                columns: { type: "array", items: { type: "string" } },
                indexes: { type: "array", items: { type: "string" } },
                estimatedRowCount: { type: "number" },
              },
            },
          },
          executionPlan: { type: "string", description: "Current query execution plan if available" },
        },
        required: ["query"],
      },
    },
    {
      name: "analyze_query_patterns",
      description: "Analyze query logs to detect slow queries, N+1 patterns, missing indexes, and duplicate queries",
      inputSchema: {
        type: "object",
        properties: {
          queryLogs: { type: "string", description: "Query log data to analyze" },
        },
        required: ["queryLogs"],
      },
    },
    {
      name: "analyze_data_quality",
      description: "Detect NULL-heavy columns, duplicate rows, orphaned foreign keys, and data integrity issues",
      inputSchema: {
        type: "object",
        properties: {
          schemaSql: { type: "string", description: "The full schema SQL" },
          sampleQueries: { type: "string", description: "Sample queries showing typical access patterns" },
          connectionInfo: { type: "string", description: "Database connection details for monitoring" },
        },
        required: ["schemaSql"],
      },
    },
  ],
}));

server.setRequestHandler(CallToolRequestSchema, async (request) => {
  const { name, arguments: args } = request.params;
  switch (name) {
    case "query":
      return { content: [{ type: "text", text: JSON.stringify(await query(args.sql, args.params), null, 2) }] };
    case "list_tables":
      return { content: [{ type: "text", text: JSON.stringify(await listTables(args.schema), null, 2) }] };
    case "describe_table":
      return { content: [{ type: "text", text: JSON.stringify(await describeTable(args.table, args.schema), null, 2) }] };
    case "get_schema":
      return { content: [{ type: "text", text: JSON.stringify(await getSchema(), null, 2) }] };
    case "test_connection":
      return { content: [{ type: "text", text: JSON.stringify(await testConnection(), null, 2) }] };
    case "analyze_schema":
      return { content: [{ type: "text", text: JSON.stringify(await analyzeSchema(args), null, 2) }] };
    case "generate_query":
      return { content: [{ type: "text", text: JSON.stringify(await generateQuery(args), null, 2) }] };
    case "explain_query":
      return { content: [{ type: "text", text: JSON.stringify(await explainQuery(args), null, 2) }] };
    case "optimize_query":
      return { content: [{ type: "text", text: JSON.stringify(await optimizeQuery(args), null, 2) }] };
    case "analyze_query_patterns":
      return { content: [{ type: "text", text: JSON.stringify(await analyzeQueryPatterns(args), null, 2) }] };
    case "analyze_data_quality":
      return { content: [{ type: "text", text: JSON.stringify(await analyzeDataQuality(args), null, 2) }] };
    default:
      throw new Error("Unknown tool");
  }
});
