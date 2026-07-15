import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { CallToolRequestSchema, ListToolsRequestSchema } from "@modelcontextprotocol/sdk/types.js";
import { analyzeSchemaSchema, generateQuerySchema, explainQuerySchema } from "./schemas.js";
import { analyzeSchema, generateQuery, explainQuery } from "./postgresAgent.js";

export const SERVER_NAME = "postgres-mcp-server";
export const SERVER_VERSION = "2.0.0";

export function createServer() {
    return new Server(
        { name: SERVER_NAME, version: SERVER_VERSION },
        { capabilities: { tools: {} } }
    );
}

export const TOOL_DEFINITIONS = [
    {
        name: "analyze_schema",
        description: "Use AI to analyze database schema — detects normalization issues, missing indexes, design problems, and generates a schema health score (1-10).",
        inputSchema: {
            type: "object",
            properties: {
                schemaSql: { type: "string", description: "SQL schema definitions to analyze (CREATE TABLE statements)" },
                databaseSize: { type: "string", enum: ["small", "medium", "large"], description: "Relative database size" }
            },
            required: ["schemaSql"]
        }
    },
    {
        name: "generate_query",
        description: "Use AI to generate SQL queries from natural language descriptions. Includes explanation, assumptions, and optimization tips.",
        inputSchema: {
            type: "object",
            properties: {
                naturalLanguage: { type: "string", description: "Natural language description of the desired query" },
                schemaContext: { type: "string", description: "Table schemas for accurate query generation" },
                dialect: { type: "string", enum: ["postgresql", "standard"], description: "SQL dialect" }
            },
            required: ["naturalLanguage"]
        }
    },
    {
        name: "explain_query",
        description: "Use AI to explain SQL query execution, identify bottlenecks, and suggest indexes. Can optionally analyze EXPLAIN ANALYZE output.",
        inputSchema: {
            type: "object",
            properties: {
                query: { type: "string", description: "SQL query to analyze" },
                queryPlan: { type: "string", description: "EXPLAIN ANALYZE output for deeper analysis" },
                schemaContext: { type: "string", description: "Relevant schema for index suggestions" }
            },
            required: ["query"]
        }
    }
];

export async function handleToolCall(name, args) {
    if (name === "analyze_schema") {
        const parsed = analyzeSchemaSchema.parse(args);
        return await analyzeSchema({
            schemaSql: parsed.schemaSql,
            databaseSize: parsed.databaseSize
        });
    }

    if (name === "generate_query") {
        const parsed = generateQuerySchema.parse(args);
        return await generateQuery({
            naturalLanguage: parsed.naturalLanguage,
            schemaContext: parsed.schemaContext,
            dialect: parsed.dialect
        });
    }

    if (name === "explain_query") {
        const parsed = explainQuerySchema.parse(args);
        return await explainQuery({
            query: parsed.query,
            queryPlan: parsed.queryPlan,
            schemaContext: parsed.schemaContext
        });
    }

    throw new Error(`Unknown tool: ${name}`);
}

export function setupServer() {
    const server = createServer();

    server.setRequestHandler(ListToolsRequestSchema, async () => ({
        tools: TOOL_DEFINITIONS
    }));

    server.setRequestHandler(CallToolRequestSchema, async (request) => {
        try {
            const { name, arguments: args } = request.params;
            const result = await handleToolCall(name, args);
            return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
        } catch (error) {
            if (error.name === "ZodError") {
                throw new Error(`Validation Error: ${error.message}`, { cause: error });
            }
            throw error;
        }
    });

    return server;
}

export async function testToolCall(name, args) {
    const result = await handleToolCall(name, args);
    return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
}
