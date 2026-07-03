import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { setupServer } from "./src/mcpServer.js";
import { initPool } from "./src/db.js";

async function main() {
    // If PG environment variables aren't set, it uses localhost defaults.
    // Ensure PGUSER, PGPASSWORD, PGHOST, PGPORT, PGDATABASE are configured in environment.
    initPool();

    const server = setupServer();
    const transport = new StdioServerTransport();

    try {
        await server.connect(transport);
        console.error("Postgres MCP Server running on stdio");
    } catch (err) {
        console.error("Fatal error starting server:", err);
        process.exit(1);
    }
}

main().catch((err) => {
    console.error("Unhandled error:", err);
    process.exit(1);
});
