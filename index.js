import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { z } from "zod";
import pg from 'pg';
const { Client } = pg;

const server = new McpServer({
  name: "postgres-mcp-server",
  version: "0.1.0"
});

server.tool("query_db", 
  "Execute a read-only query on the Postgres database",
  {
    query: z.string().describe("SQL query string")
  },
  async ({ query }) => {
    return {
      content: [
        {
          type: "text",
          text: `Executed query: ${query}. (Mock response)`
        }
      ]
    };
  }
);

async function main() {
  const transport = new StdioServerTransport();
  await server.connect(transport);
  console.log("Postgres MCP Server running on stdio");
}

main().catch(console.error);
