import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { CallToolRequestSchema, ListToolsRequestSchema } from "@modelcontextprotocol/sdk/types.js";
import { newDb } from "pg-mem";
import { executeQuerySchema, describeTableSchema } from "./schemas.js";

export class PostgresServer {
    constructor() {
        this.server = new Server(
            {
                name: "postgres-mcp-server",
                version: "1.0.0"
            },
            {
                capabilities: {
                    tools: {}
                }
            }
        );

        this.db = newDb();
        this.seedDatabase();
        this.setupHandlers();
    }

    seedDatabase() {
        this.db.public.none(`
      CREATE TABLE users (
        id SERIAL PRIMARY KEY,
        name TEXT NOT NULL,
        email TEXT UNIQUE NOT NULL,
        created_at TIMESTAMP DEFAULT NOW()
      );

      CREATE TABLE orders (
        id SERIAL PRIMARY KEY,
        user_id INTEGER REFERENCES users(id),
        total DECIMAL(10, 2) NOT NULL,
        status TEXT NOT NULL
      );

      INSERT INTO users (name, email) VALUES 
        ('Alice Smith', 'alice@example.com'),
        ('Bob Johnson', 'bob@example.com'),
        ('Charlie Brown', 'charlie@example.com');

      INSERT INTO orders (user_id, total, status) VALUES 
        (1, 150.50, 'shipped'),
        (1, 25.00, 'pending'),
        (2, 450.00, 'delivered'),
        (3, 12.99, 'canceled');
    `);
    }

    setupHandlers() {
        this.server.setRequestHandler(ListToolsRequestSchema, async () => {
            return {
                tools: [
                    {
                        name: "list_tables",
                        description: "List all tables in the public schema of the database.",
                        inputSchema: {
                            type: "object",
                            properties: {}
                        }
                    },
                    {
                        name: "describe_table",
                        description: "Get the schema (columns, types) of a specific table.",
                        inputSchema: {
                            type: "object",
                            properties: {
                                table_name: { type: "string" }
                            },
                            required: ["table_name"]
                        }
                    },
                    {
                        name: "execute_query",
                        description:
                            "Execute a generic SQL query (e.g. SELECT) against the database.",
                        inputSchema: {
                            type: "object",
                            properties: {
                                query: { type: "string" }
                            },
                            required: ["query"]
                        }
                    }
                ]
            };
        });

        this.server.setRequestHandler(CallToolRequestSchema, async (request) => {
            try {
                if (request.params.name === "list_tables") {
                    const result = this.db.public.many(`
            SELECT table_name 
            FROM information_schema.tables 
            WHERE table_schema = 'public'
          `);
                    return {
                        content: [{ type: "text", text: JSON.stringify(result, null, 2) }]
                    };
                }

                if (request.params.name === "describe_table") {
                    const args = describeTableSchema.parse(request.params.arguments);
                    const result = this.db.public.many(
                        `
            SELECT column_name, data_type 
            FROM information_schema.columns 
            WHERE table_name = $1
          `,
                        [args.table_name]
                    );

                    if (result.length === 0) {
                        return {
                            content: [
                                {
                                    type: "text",
                                    text: `Table '${args.table_name}' not found or has no columns.`
                                }
                            ]
                        };
                    }

                    return {
                        content: [{ type: "text", text: JSON.stringify(result, null, 2) }]
                    };
                }

                if (request.params.name === "execute_query") {
                    const args = executeQuerySchema.parse(request.params.arguments);

                    try {
                        // pg-mem supports a robust subset of postgres SQL
                        const result = this.db.public.manyOrNone(args.query);
                        return {
                            content: [{ type: "text", text: JSON.stringify(result, null, 2) }]
                        };
                    } catch (e) {
                        return {
                            content: [{ type: "text", text: `SQL Error: ${e.message}` }]
                        };
                    }
                }

                throw new Error(`Unknown tool: ${request.params.name}`);
            } catch (error) {
                if (error.name === "ZodError") {
                    throw new Error(`Validation Error: ${error.message}`);
                }
                throw error;
            }
        });
    }

    getServer() {
        return this.server;
    }
}
