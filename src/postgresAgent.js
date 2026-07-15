import { getLLMClient, getModel } from "./llm.js";

export async function analyzeSchema({ schemaSql, databaseSize }) {
    const client = getLLMClient();
    const model = getModel();

    const response = await client.chat.completions.create({
        model,
        messages: [
            {
                role: "system",
                content: "You are a senior database architect. Analyze the provided database schema and return a JSON object with: 1. \"overview\": brief description of the schema structure, 2. \"issues\": array of objects with \"severity\" (high|medium|low), \"category\" (normalization|indexing|design|naming|performance|dataType), \"description\", and \"suggestion\", 3. \"missingIndexes\": array of suggested indexes with table, columns, and reasoning, 4. \"normalizationSuggestions\": array of normalization improvements, 5. \"relationships\": description of detected relationships, 6. \"score\": numeric schema health score 1-10."
            },
            { role: "user", content: `Analyze this PostgreSQL schema${databaseSize ? ` (database size: ${databaseSize})` : ""}:\n\n\`\`\`sql\n${schemaSql}\n\`\`\`` }
        ],
        response_format: { type: "json_object" },
        temperature: 0.1,
        max_tokens: 3000
    });

    const content = response.choices[0]?.message?.content;
    if (!content) throw new Error("LLM returned empty response");

    const result = JSON.parse(content);
    return {
        schemaLength: schemaSql.length,
        databaseSize: databaseSize || "unknown",
        ...result,
        model: response.model,
        analyzedAt: new Date().toISOString()
    };
}

export async function generateQuery({ naturalLanguage, schemaContext, dialect }) {
    const client = getLLMClient();
    const model = getModel();

    const response = await client.chat.completions.create({
        model,
        messages: [
            {
                role: "system",
                content: "You are a SQL expert. Convert natural language descriptions into SQL queries. Return a JSON object with: 1. \"query\": the generated SQL query, 2. \"explanation\": step-by-step explanation of what the query does, 3. \"assumptions\": array of assumptions made in generating the query, 4. \"alternatives\": array of alternative query approaches if applicable, 5. \"optimizationTips\": tips for optimizing this query."
            },
            { role: "user", content: `Generate a ${dialect || "PostgreSQL"} query for:\n\n${naturalLanguage}\n\n${schemaContext ? `Schema context:\n${schemaContext}` : "No specific schema provided — use generic patterns."}` }
        ],
        response_format: { type: "json_object" },
        temperature: 0.1,
        max_tokens: 2000
    });

    const content = response.choices[0]?.message?.content;
    if (!content) throw new Error("LLM returned empty response");

    const result = JSON.parse(content);
    return {
        naturalLanguage,
        dialect: dialect || "postgresql",
        schemaProvided: !!schemaContext,
        ...result,
        model: response.model,
        generatedAt: new Date().toISOString()
    };
}

export async function explainQuery({ query, queryPlan, schemaContext }) {
    const client = getLLMClient();
    const model = getModel();

    const response = await client.chat.completions.create({
        model,
        messages: [
            {
                role: "system",
                content: "You are a database performance expert specializing in PostgreSQL query optimization. Analyze the SQL query and explain it. Return a JSON object with: 1. \"purpose\": what the query is intended to do, 2. \"executionPlan\": step-by-step breakdown of how PostgreSQL executes this query, 3. \"bottlenecks\": array of potential performance bottlenecks, 4. \"indexSuggestions\": array of objects with \"table\", \"columns\", \"type\" (btree|gin|gist|hash), and \"reasoning\" for recommended indexes, 5. \"rewriteSuggestions\": suggested query rewrites for better performance, 6. \"overallRating\": performance rating (good|fair|poor) with explanation."
            },
            { role: "user", content: `Explain this query:\n\n\`\`\`sql\n${query}\n\`\`\`\n\n${queryPlan ? `EXPLAIN ANALYZE output:\n${queryPlan}\n\n` : ""}${schemaContext ? `Schema context:\n${schemaContext}` : ""}` }
        ],
        response_format: { type: "json_object" },
        temperature: 0.1,
        max_tokens: 3000
    });

    const content = response.choices[0]?.message?.content;
    if (!content) throw new Error("LLM returned empty response");

    const result = JSON.parse(content);
    return {
        queryLength: query.length,
        hasQueryPlan: !!queryPlan,
        ...result,
        model: response.model,
        analyzedAt: new Date().toISOString()
    };
}
