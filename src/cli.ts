import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { server } from "./index.js";

async function main() {
    const transport = new StdioServerTransport();
    await server.connect(transport);
    console.error("DataViz MCP Server running on stdio transport");
}

main().catch((err) => {
    console.error("Fatal error starting CLI MCP server:", err);
    process.exit(1);
});
