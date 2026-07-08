import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { ListToolsRequestSchema, CallToolRequestSchema } from "@modelcontextprotocol/sdk/types.js";
import { z } from "zod";
import { CodeParser } from "./parser.js";
import { ChartRenderer } from "./renderer.js";
import { generateChartConfig } from "./llm.js";

// Export the server so it can be mounted on stdio (cli.ts) or sse (server.ts) transport
export const server = new Server(
    { name: "postgres-mcp-server", version: "1.0.0" },
    { capabilities: { tools: {} } }
);

const parser = new CodeParser();
const renderer = new ChartRenderer();

// Schemas
const ParseCodeSchema = z.object({
    filePath: z.string(),
    fileContent: z.string()
});

const RenderChartSchema = z.object({
    chartConfig: z.string()
});

const GenerateChartSchema = z.object({
    prompt: z.string(),
    data: z.string().describe("JSON stringified array or object containing the raw data")
});

server.setRequestHandler(ListToolsRequestSchema, async () => ({
    tools: [
        {
            name: "parse_typescript_file",
            description: "Parses a TypeScript file using ts-morph to extract AST metadata.",
            inputSchema: {
                type: "object",
                properties: { filePath: { type: "string" }, fileContent: { type: "string" } },
                required: ["filePath", "fileContent"]
            }
        },
        {
            name: "render_chart",
            description: "Renders a Chart.js configuration into a base64 PNG image.",
            inputSchema: {
                type: "object",
                properties: { chartConfig: { type: "string" } },
                required: ["chartConfig"]
            }
        },
        {
            name: "generate_chart_from_nl",
            description:
                "Generates a Chart.js image from a natural language prompt and raw JSON data using an LLM.",
            inputSchema: {
                type: "object",
                properties: { prompt: { type: "string" }, data: { type: "string" } },
                required: ["prompt", "data"]
            }
        }
    ]
}));

// Fully Implemented Tool Execution
server.setRequestHandler(CallToolRequestSchema, async (request) => {
    const toolName = request.params.name;
    const args = request.params.arguments || {};

    try {
        if (toolName === "parse_typescript_file") {
            const parsedArgs = ParseCodeSchema.parse(args);
            const metadata = parser.parseFile(parsedArgs.filePath, parsedArgs.fileContent);
            return {
                content: [{ type: "text", text: JSON.stringify(metadata, null, 2) }]
            };
        }

        if (toolName === "render_chart") {
            const parsedArgs = RenderChartSchema.parse(args);
            const config = JSON.parse(parsedArgs.chartConfig);
            const imageBuffer = await renderer.renderChart(config);
            return {
                content: [
                    { type: "image", data: imageBuffer.toString("base64"), mimeType: "image/png" }
                ]
            };
        }

        if (toolName === "generate_chart_from_nl") {
            const parsedArgs = GenerateChartSchema.parse(args);
            const data = JSON.parse(parsedArgs.data);
            const config = await generateChartConfig(parsedArgs.prompt, data);
            const imageBuffer = await renderer.renderChart(config);
            return {
                content: [
                    { type: "image", data: imageBuffer.toString("base64"), mimeType: "image/png" }
                ]
            };
        }

        throw new Error(`Unknown tool: ${toolName}`);
    } catch (error) {
        return {
            content: [
                {
                    type: "text",
                    text: `Execution Error: ${error instanceof Error ? error.message : String(error)}`
                }
            ],
            isError: true
        };
    }
});
