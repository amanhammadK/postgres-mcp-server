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

const { analyzeSchema, generateQuery, explainQuery } = await import("../src/postgresAgent.js");

describe("Analyze Schema", () => {
    afterEach(() => {
        jest.clearAllMocks();
    });

    it("analyzes schema and returns health score", async () => {
        mockCreate.mockResolvedValue({
            choices: [{
                message: {
                    content: JSON.stringify({
                        overview: "Simple two-table schema",
                        issues: [{ severity: "medium", category: "indexing", description: "Missing foreign key index", suggestion: "Add index on orders.user_id" }],
                        missingIndexes: [{ table: "orders", columns: ["user_id"], reasoning: "FK to users.id" }],
                        normalizationSuggestions: [],
                        relationships: "users 1:N orders",
                        score: 7
                    })
                }
            }],
            model: "gpt-4o-mini"
        });

        const result = await analyzeSchema({ schemaSql: "CREATE TABLE users (id SERIAL PRIMARY KEY); CREATE TABLE orders (id SERIAL PRIMARY KEY, user_id INT);", databaseSize: "small" });

        expect(result.score).toBe(7);
        expect(result.issues).toHaveLength(1);
        expect(result.schemaLength).toBeGreaterThan(0);
    });

    it("throws on empty LLM response", async () => {
        mockCreate.mockResolvedValue({
            choices: [{ message: { content: null } }],
            model: "gpt-4o-mini"
        });

        await expect(analyzeSchema({ schemaSql: "CREATE TABLE test (id INT);" })).rejects.toThrow("LLM returned empty response");
    });
});

describe("Generate Query", () => {
    afterEach(() => {
        jest.clearAllMocks();
    });

    it("generates SQL from natural language", async () => {
        mockCreate.mockResolvedValue({
            choices: [{
                message: {
                    content: JSON.stringify({
                        query: "SELECT * FROM users WHERE email = $1",
                        explanation: "Selects user by email",
                        assumptions: ["Email column exists"],
                        alternatives: ["Could use ILIKE for case-insensitive"],
                        optimizationTips: ["Add index on email column"]
                    })
                }
            }],
            model: "gpt-4o-mini"
        });

        const result = await generateQuery({ naturalLanguage: "Find user by email", schemaContext: "users(id, email, name)" });

        expect(result.query).toBe("SELECT * FROM users WHERE email = $1");
        expect(result.schemaProvided).toBe(true);
    });

    it("works without schema context", async () => {
        mockCreate.mockResolvedValue({
            choices: [{
                message: {
                    content: JSON.stringify({ query: "SELECT 1", explanation: "", assumptions: [], alternatives: [], optimizationTips: [] })
                }
            }],
            model: "gpt-4o-mini"
        });

        const result = await generateQuery({ naturalLanguage: "simple test" });

        expect(result.schemaProvided).toBe(false);
    });
});

describe("Explain Query", () => {
    afterEach(() => {
        jest.clearAllMocks();
    });

    it("explains query and suggests indexes", async () => {
        mockCreate.mockResolvedValue({
            choices: [{
                message: {
                    content: JSON.stringify({
                        purpose: "Find active users",
                        executionPlan: ["Seq scan on users", "Filter by status"],
                        bottlenecks: ["Full table scan on users without index"],
                        indexSuggestions: [{ table: "users", columns: ["status"], type: "btree", reasoning: "Filter on status column" }],
                        rewriteSuggestions: ["Add status index then use covered query"],
                        overallRating: "poor"
                    })
                }
            }],
            model: "gpt-4o-mini"
        });

        const result = await explainQuery({ query: "SELECT * FROM users WHERE status = 'active';" });

        expect(result.purpose).toBe("Find active users");
        expect(result.indexSuggestions).toHaveLength(1);
        expect(result.queryLength).toBeGreaterThan(0);
    });

    it("incorporates query plan when provided", async () => {
        mockCreate.mockResolvedValue({
            choices: [{
                message: {
                    content: JSON.stringify({ purpose: "Simple query", executionPlan: [], bottlenecks: [], indexSuggestions: [], rewriteSuggestions: [], overallRating: "good" })
                }
            }],
            model: "gpt-4o-mini"
        });

        const result = await explainQuery({ query: "SELECT 1", queryPlan: "Seq Scan on..." });

        expect(result.hasQueryPlan).toBe(true);
    });
});
