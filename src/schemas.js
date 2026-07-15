import { z } from "zod";

export const analyzeSchemaSchema = z.object({
    schemaSql: z.string().min(20, "Schema SQL must be at least 20 characters").describe("The SQL schema definition(s) to analyze (CREATE TABLE statements, etc.)"),
    databaseSize: z.enum(["small", "medium", "large"]).optional().describe("Relative database size for context-aware recommendations")
});

export const generateQuerySchema = z.object({
    naturalLanguage: z.string().min(5, "Query description must be at least 5 characters").describe("Natural language description of the query you want to generate"),
    schemaContext: z.string().optional().describe("Table schemas or relevant schema to help the LLM generate accurate queries"),
    dialect: z.enum(["postgresql", "standard"]).optional().describe("SQL dialect to use")
});

export const explainQuerySchema = z.object({
    query: z.string().min(5, "SQL query must be at least 5 characters").describe("The SQL query to analyze"),
    queryPlan: z.string().optional().describe("EXPLAIN ANALYZE output if available for deeper analysis"),
    schemaContext: z.string().optional().describe("Relevant schema for index suggestions")
});
