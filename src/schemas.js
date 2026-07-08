import { z } from "zod";

export const executeQuerySchema = z.object({
    query: z.string().describe("The SQL query to execute (e.g. 'SELECT * FROM users')")
});

export const describeTableSchema = z.object({
    table_name: z.string().describe("The name of the table to describe")
});
