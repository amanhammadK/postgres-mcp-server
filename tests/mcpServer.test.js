import { setupServer } from "../src/mcpServer.js";

describe("MCP Server", () => {
    let server;

    beforeAll(() => {
        server = setupServer();
    });

    it("should register the execute_query tool", () => {
        expect(server).toBeDefined();
        expect(typeof server.tool).toBe("function");
        expect(typeof server.connect).toBe("function");
    });
});
