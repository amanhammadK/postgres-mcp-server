import { PostgresServer } from "../src/mcpServer.js";

describe("PostgresServer", () => {
    let serverInstance;

    beforeEach(() => {
        serverInstance = new PostgresServer();
    });

    it("should initialize server", () => {
        expect(serverInstance.getServer()).toBeDefined();
    });
});
