import { z } from "zod";

export const executeQuerySchema = z.object({
    query: z.string().describe("The SQL query to execute"),
    params: z.array(z.any()).optional().describe("Optional parameters for parameterized queries")
});
