import express from "express";
import { SSEServerTransport } from "@modelcontextprotocol/sdk/server/sse.js";
import { server } from "./index.js"; // The instantiated Server from index.ts

const app = express();
const PORT = process.env.PORT || 8080;

let transport: SSEServerTransport;

// Endpoint for the client to establish the SSE connection
app.get("/sse", async (req, res) => {
    transport = new SSEServerTransport("/message", res);
    await server.connect(transport);
});

// Endpoint for the client to post JSON-RPC messages
app.post("/message", express.json(), async (req, res) => {
    if (!transport) {
        res.status(500).json({ error: "SSE transport not connected. Connect to /sse first." });
        return;
    }
    await transport.handlePostMessage(req, res);
});

app.listen(PORT, () => {
    console.log(`DataViz MCP Server listening on SSE at http://localhost:${PORT}/sse`);
});
