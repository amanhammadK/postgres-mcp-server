import { jest } from "@jest/globals";

const mockCreate = jest.fn();

jest.unstable_mockModule("../src/llm.js", () => {
    const mockClient = {
        chat: { completions: { create: mockCreate } }
    };
    return {
        getLLMClient: jest.fn(() => mockClient),
        getModel: jest.fn(() => "gpt-4o-mini")
    };
});

const { testToolCall, TOOL_DEFINITIONS } = await import("../src/mcpServer.js");

describe("Postgres MCP Server", () => {
    afterEach(() => {
        jest.clearAllMocks();
    });

    it("lists available tools", () => {
        expect(TOOL_DEFINITIONS).toHaveLength(3);
        expect(TOOL_DEFINITIONS[0].name).toBe("analyze_schema");
        expect(TOOL_DEFINITIONS[1].name).toBe("generate_query");
        expect(TOOL_DEFINITIONS[2].name).toBe("explain_query");
    });

    it("calls analyze_schema tool", async () => {
        mockCreate.mockResolvedValue({
            choices: [{
                message: {
                    content: JSON.stringify({ overview: "Test schema", issues: [], missingIndexes: [], normalizationSuggestions: [], relationships: "", score: 8 })
                }
            }],
            model: "gpt-4o-mini"
        });

        const response = await testToolCall("analyze_schema", { schemaSql: "CREATE TABLE test (id SERIAL PRIMARY KEY);" });

        expect(response.content[0].type).toBe("text");
        const data = JSON.parse(response.content[0].text);
        expect(data.score).toBe(8);
    });

    it("calls generate_query tool", async () => {
        mockCreate.mockResolvedValue({
            choices: [{
                message: {
                    content: JSON.stringify({ query: "SELECT 1", explanation: "", assumptions: [], alternatives: [], optimizationTips: [] })
                }
            }],
            model: "gpt-4o-mini"
        });

        const response = await testToolCall("generate_query", { naturalLanguage: "select all" });

        expect(response.content[0].type).toBe("text");
    });

    it("calls explain_query tool", async () => {
        mockCreate.mockResolvedValue({
            choices: [{
                message: {
                    content: JSON.stringify({ purpose: "Test", executionPlan: [], bottlenecks: [], indexSuggestions: [], rewriteSuggestions: [], overallRating: "good" })
                }
            }],
            model: "gpt-4o-mini"
        });

        const response = await testToolCall("explain_query", { query: "SELECT * FROM test;" });

        expect(response.content[0].type).toBe("text");
    });

    it("rejects analyze_schema with short schemaSql", async () => {
        await expect(testToolCall("analyze_schema", { schemaSql: "short" })).rejects.toThrow(/too_small/);
    });

    it("rejects generate_query with short naturalLanguage", async () => {
        await expect(testToolCall("generate_query", { naturalLanguage: "abc" })).rejects.toThrow(/too_small/);
    });

    it("rejects unknown tool", async () => {
        await expect(testToolCall("unknown_tool", {})).rejects.toThrow("Unknown tool");
    });
});
