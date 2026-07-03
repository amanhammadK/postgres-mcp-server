import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { executeQuerySchema } from "./schemas.js";
import { executeQuery } from "./db.js";

/**
 * Sets up and returns the MCP Server instance
 * @returns {McpServer}
 */
export function setupServer() {
    const server = new McpServer({
        name: "postgres-mcp-server",
        version: "1.0.0"
    });

    server.tool(
        "execute_query",
        "Execute a read-only SQL query on the Postgres database",
        executeQuerySchema.shape,
        async (args) => {
            try {
                // To make it safe by default, basic check (can be bypassed, but provides minimal safety)
                if (
                    args.query
                        .trim()
                        .toLowerCase()
                        .match(/^(insert|update|delete|drop|alter|truncate|create|grant)/)
                ) {
                    throw new Error("Only read-only queries (SELECT) are permitted by default.");
                }

                const rows = await executeQuery(args.query, args.params || []);
                return {
                    content: [
                        {
                            type: "text",
                            text: JSON.stringify(rows, null, 2)
                        }
                    ]
                };
            } catch (err) {
                return {
                    content: [
                        {
                            type: "text",
                            text: `Query failed: ${err.message}`
                        }
                    ],
                    isError: true
                };
            }
        }
    );

    return server;
}
