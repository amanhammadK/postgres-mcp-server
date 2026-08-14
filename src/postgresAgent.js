import { getLLMClient, getModel } from "./llm.js";

export async function analyzeSchema({ schemaSql, databaseSize }) {
  const client = await getLLMClient();
  const model = getModel();

  const response = await client.chat.completions.create({
    model,
    messages: [
      {
        role: "system",
        content: `You are a senior database architect. Analyze the provided PostgreSQL schema and return a JSON object with:
1. "overview": brief description of the schema structure
2. "issues": array of objects with "severity" (high|medium|low), "category" (normalization|indexing|design|naming|performance|dataType), "description", and "suggestion"
3. "missingIndexes": array of suggested indexes with table, columns, and reasoning
4. "normalizationSuggestions": array of normalization improvements
5. "relationshipInsights": description of detected relationships
6. "score": numeric schema health score 1-10`
      },
      {
        role: "user",
        content: `Analyze this PostgreSQL schema${databaseSize ? ` (database size: ${databaseSize})` : ""}:\n\n\`\`\`sql\n${schemaSql}\n\`\`\``
      }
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
  const client = await getLLMClient();
  const model = getModel();

  const systemPrompt = `You are a senior SQL query engineer. Convert natural language descriptions into SQL queries. Return a JSON object with:
1. "query": the generated SQL query
2. "explanation": step-by-step explanation of what the query does
3. "assumptions": array of assumptions made in generating the query
4. "alternatives": array of alternative query approaches if applicable
5. "optimizationTips": tips for optimizing this query`;

  const instructions = [
    `Description: ${naturalLanguage}`,
    dialect ? `Database: ${dialect}` : "Database: PostgreSQL",
    schemaContext ? `Schema context:\n${schemaContext}` : "No specific schema provided â€” use generic patterns."
  ].filter(Boolean).join("\n\n");

  const response = await client.chat.completions.create({
    model,
    messages: [
      { role: "system", content: systemPrompt },
      { role: "user", content: instructions }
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

export async function explainQuery({ query, dialect, schemaContext }) {
  const client = await getLLMClient();
  const model = getModel();

  const systemPrompt = `You are a database performance expert specializing in PostgreSQL query optimization. Analyze the SQL query and return a JSON object with:
1. "purpose": what the query is intended to do
2. "executionPlan": step-by-step breakdown of how PostgreSQL executes this query
3. "bottlenecks": array of potential performance bottlenecks
4. "indexSuggestions": array of objects with "table", "columns", "type" (btree|gin|gist|hash), and "reasoning" for recommended indexes
5. "rewriteSuggestions": suggested query rewrites for better performance
6. "overallRating": performance rating (good|fair|poor) with explanation`;

  const response = await client.chat.completions.create({
    model,
    messages: [
      { role: "system", content: systemPrompt },
      {
        role: "user",
        content: `Explain this query:\n\n\`\`\`sql\n${query}\n\`\`\`\n\n${dialect ? `Database: ${dialect}` : ""}\n${schemaContext ? `Schema context:\n${schemaContext}` : ""}`
      }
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
    hasQueryPlan: !!schemaContext,
    ...result,
    model: response.model,
    analyzedAt: new Date().toISOString()
  };
}

export async function optimizeQuery({ query, databaseType, tableSchemas, executionPlan }) {
  const client = await getLLMClient();
  const model = getModel();

  const systemPrompt = `You are a senior database performance engineer. Analyze the SQL query for optimization opportunities and return a JSON object with:
1. "query": the original query
2. "optimizedQuery": the optimized version of the query
3. "databaseType": the database dialect analyzed
4. "estimatedImprovement": estimated performance improvement (percentage or qualitative)
5. "issuesFound": array of performance issues detected
6. "optimizationsApplied": array of specific optimizations applied
7. "indexRecommendations": array of suggested indexes to create
8. "queryRestructuring": suggestions for restructuring the query if applicable
9. "alternativeApproaches": array of alternative approaches (e.g. materialized views, caching)`;

  const instructions = [
    `Query:\n\`\`\`sql\n${query}\n\`\`\``,
    databaseType ? `Database Type: ${databaseType}` : "Database Type: PostgreSQL",
    tableSchemas && tableSchemas.length > 0
      ? `Table Schemas:\n${tableSchemas.map(t => `Table: ${t.tableName}\nColumns: ${t.columns.join(", ")}${t.indexes ? `\nExisting Indexes: ${t.indexes.join(", ")}` : ""}${t.estimatedRowCount ? `\nEstimated Rows: ${t.estimatedRowCount}` : ""}`).join("\n\n")}`
      : null,
    executionPlan ? `Current Execution Plan:\n${executionPlan}` : null
  ].filter(Boolean).join("\n\n");

  const response = await client.chat.completions.create({
    model,
    messages: [
      { role: "system", content: systemPrompt },
      { role: "user", content: instructions }
    ],
    response_format: { type: "json_object" },
    temperature: 0.1,
    max_tokens: 3000
  });

  const content = response.choices[0]?.message?.content;
  if (!content) throw new Error("LLM returned empty response");
  const result = JSON.parse(content);

  return {
    ...result,
    model: response.model,
    optimizedAt: new Date().toISOString()
  };
}

export async function analyzeQueryPatterns({ queryLogs }) {
  const client = await getLLMClient();
  const model = getModel();

  const systemPrompt = `You are a database performance analyst. Analyze the provided query logs and return a JSON object with:
1. "summary": brief overview of the query patterns found
2. "slowQueries": array of queries identified as potentially slow with reasoning
3. "nPlusOneQueries": array of potential N+1 query patterns detected
4. "missingIndexPatterns": array of patterns suggesting missing indexes
5. "duplicateQueries": array of similar/redundant queries that could be consolidated
6. "recommendations": array of actionable performance recommendations
7. "priorityScore": overall performance priority (1-10, where 10 is most urgent)`;

  const response = await client.chat.completions.create({
    model,
    messages: [
      { role: "system", content: systemPrompt },
      { role: "user", content: `Analyze these query logs:\n\n${queryLogs}` }
    ],
    response_format: { type: "json_object" },
    temperature: 0.1,
    max_tokens: 3000
  });

  const content = response.choices[0]?.message?.content;
  if (!content) throw new Error("LLM returned empty response");
  const result = JSON.parse(content);

  return {
    ...result,
    model: response.model,
    analyzedAt: new Date().toISOString()
  };
}

export async function analyzeDataQuality({ schemaSql, sampleQueries, connectionInfo }) {
  const client = await getLLMClient();
  const model = getModel();

  const systemPrompt = `You are a data quality expert. Analyze the database schema and sample queries to identify data quality issues. Return a JSON object with:
1. "summary": overview of data quality assessment
2. "nullHeavyColumns": array of columns likely to have high NULL rates with impact assessment
3. "duplicateRisks": array of tables/columns at risk for duplicate rows with deduplication suggestions
4. "orphanedForeignKeys": array of foreign key relationships that may have orphaned records
5. "dataIntegrityIssues": array of potential data integrity problems (check constraints missing, etc.)
6. "schemaImprovements": array of schema changes to improve data quality
7. "monitoringQueries": array of SQL queries to monitor data quality metrics
8. "overallScore": data quality score 1-10`;

  const response = await client.chat.completions.create({
    model,
    messages: [
      { role: "system", content: systemPrompt },
      {
        role: "user",
        content: `Analyze data quality for this database:\n\nSchema:\n\`\`\`sql\n${schemaSql}\n\`\`\`\n\n${sampleQueries ? `Sample Queries:\n${sampleQueries}` : ""}\n${connectionInfo ? `Connection Info: ${connectionInfo}` : ""}`
      }
    ],
    response_format: { type: "json_object" },
    temperature: 0.1,
    max_tokens: 3000
  });

  const content = response.choices[0]?.message?.content;
  if (!content) throw new Error("LLM returned empty response");
  const result = JSON.parse(content);

  return {
    ...result,
    model: response.model,
    analyzedAt: new Date().toISOString()
  };
}
