import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { CallToolRequestSchema, ListToolsRequestSchema } from "@modelcontextprotocol/sdk/types.js";
import { query, listTables, describeTable, getSchema, testConnection } from "./tools/db.js";
import { analyzeSchema, generateQuery, explainQuery, optimizeQuery, analyzeQueryPatterns, analyzeDataQuality } from "./postgresAgent.js";
import {
  parseExecutionPlan,
  suggestIndexes,
  profilePerformance,
  analyzeConnectionPool,
  assessSchemaHealth,
  assessMigrationRisk,
  detectQueryAnomalies,
  collectLiveTableStats,
  collectLiveIndexUsage,
  collectLiveStatements,
  collectLivePoolStats,
  advisorNarrative,
} from "./performanceAdvisor.js";

export const SERVER_NAME = "postgres-mcp-server";
export const SERVER_VERSION = "3.0.0";

export function createServer(): Server {
  return new Server(
    { name: SERVER_NAME, version: SERVER_VERSION },
    { capabilities: { tools: {} } }
  );
}

export const TOOL_DEFINITIONS = [
  {
    name: "query",
    description: "Execute a read-only SQL query against the database",
    inputSchema: {
      type: "object",
      properties: { sql: { type: "string" }, params: { type: "array", items: { type: "string" } } },
      required: ["sql"],
    },
  },
  {
    name: "list_tables",
    description: "List all tables in a schema",
    inputSchema: { type: "object", properties: { schema: { type: "string", default: "public" } } },
  },
  {
    name: "describe_table",
    description: "Describe columns of a table",
    inputSchema: {
      type: "object",
      properties: { table: { type: "string" }, schema: { type: "string", default: "public" } },
      required: ["table"],
    },
  },
  {
    name: "get_schema",
    description: "Get full database schema overview",
    inputSchema: { type: "object", properties: {} },
  },
  {
    name: "test_connection",
    description: "Test database connectivity and return server version",
    inputSchema: { type: "object", properties: {} },
  },
  {
    name: "analyze_schema",
    description: "Analyze database schema for design issues, missing indexes, normalization opportunities, and health score",
    inputSchema: {
      type: "object",
      properties: {
        schemaSql: { type: "string", description: "The full schema SQL to analyze" },
        databaseSize: { type: "string", description: "Estimated database size" },
      },
      required: ["schemaSql"],
    },
  },
  {
    name: "generate_query",
    description: "Convert natural language description into SQL query with optimization tips",
    inputSchema: {
      type: "object",
      properties: {
        naturalLanguage: { type: "string", description: "Description of what the query should do" },
        schemaContext: { type: "string", description: "Relevant schema context" },
        dialect: { type: "string", description: "Database dialect (postgresql, mysql, etc.)" },
      },
      required: ["naturalLanguage"],
    },
  },
  {
    name: "explain_query",
    description: "Get detailed query analysis with execution plan, bottlenecks, and index suggestions",
    inputSchema: {
      type: "object",
      properties: {
        query: { type: "string", description: "The SQL query to explain" },
        dialect: { type: "string", description: "Database dialect" },
        schemaContext: { type: "string", description: "Relevant schema context" },
      },
      required: ["query"],
    },
  },
  {
    name: "optimize_query",
    description: "Analyze and rewrite queries for better performance with index recommendations",
    inputSchema: {
      type: "object",
      properties: {
        query: { type: "string", description: "The SQL query to optimize" },
        databaseType: { type: "string", description: "Target database type" },
        tableSchemas: {
          type: "array",
          description: "Array of table schemas with columns, indexes, and row counts",
          items: {
            type: "object",
            properties: {
              tableName: { type: "string" },
              columns: { type: "array", items: { type: "string" } },
              indexes: { type: "array", items: { type: "string" } },
              estimatedRowCount: { type: "number" },
            },
          },
        },
        executionPlan: { type: "string", description: "Current query execution plan if available" },
      },
      required: ["query"],
    },
  },
  {
    name: "analyze_query_patterns",
    description: "Analyze query logs to detect slow queries, N+1 patterns, missing indexes, and duplicate queries",
    inputSchema: {
      type: "object",
      properties: { queryLogs: { type: "string", description: "Query log data to analyze" } },
      required: ["queryLogs"],
    },
  },
  {
    name: "analyze_data_quality",
    description: "Detect NULL-heavy columns, duplicate rows, orphaned foreign keys, and data integrity issues",
    inputSchema: {
      type: "object",
      properties: {
        schemaSql: { type: "string", description: "The full schema SQL" },
        sampleQueries: { type: "string", description: "Sample queries showing typical access patterns" },
        connectionInfo: { type: "string", description: "Database connection details for monitoring" },
      },
      required: ["schemaSql"],
    },
  },
  /* -------------------- Database Performance Advisor tier -------------------- */
  {
    name: "analyze_execution_plan",
    description: "Parse EXPLAIN ANALYZE output, detect sequential scans, index effectiveness, sorts, and hot spots; returns actionable findings",
    inputSchema: {
      type: "object",
      properties: {
        planText: { type: "string", description: "EXPLAIN (FORMAT JSON) or EXPLAIN ANALYZE text output" },
        query: { type: "string", description: "The SQL query that produced the plan" },
        addNarrative: { type: "boolean", description: "Append an LLM narrative when an LLM key is configured" },
      },
      required: ["planText"],
    },
  },
  {
    name: "suggest_indexes",
    description: "Index advisor: recommends btree/gin indexes from query predicates and existing index catalog (pg_stat-like analysis)",
    inputSchema: {
      type: "object",
      properties: {
        queryPatterns: { type: "array", items: { type: "string" }, description: "Query patterns or statements to mine for predicates" },
        tableSchemas: {
          type: "array",
          items: { type: "object", properties: { tableName: { type: "string" }, columns: { type: "array", items: { type: "string" } } } },
          description: "Table/column catalog for candidate validation",
        },
        existingIndexes: {
          type: "array",
          items: { type: "object", properties: { table: { type: "string" }, columns: { type: "array", items: { type: "string" } } } },
          description: "Existing indexes to avoid duplicates",
        },
        workload: { type: "string", description: "Raw workload text alternative to queryPatterns" },
      },
      required: ["tableSchemas"],
    },
  },
  {
    name: "profile_performance",
    description: "Query latency distribution (p50/p90/p95/p99), slow query detection, and connection pool analysis",
    inputSchema: {
      type: "object",
      properties: {
        queryLogs: { type: "string", description: "Postgres slow-query log lines (duration: X ms ...)" },
        statements: {
          type: "array",
          items: { type: "object", description: "pg_stat_statements row {query, calls, total_time, mean_time, max_time, rows}" },
          description: "pg_stat_statements rows",
        },
        slowQueryMs: { type: "number", description: "Slow query threshold in ms (default 250)" },
        connectionPool: {
          type: "object",
          description: "Pool stats {active, idle, max, waiting, total}",
          properties: { active: { type: "number" }, idle: { type: "number" }, max: { type: "number" }, waiting: { type: "number" }, total: { type: "number" } },
        },
        connectionString: { type: "string", description: "Optional live connection string to auto-collect pg_stat data" },
      },
    },
  },
  {
    name: "assess_schema_health",
    description: "Schema health audit: unused indexes, table bloat estimation, and redundant constraints with a health score",
    inputSchema: {
      type: "object",
      properties: {
        tableStats: {
          type: "array",
          items: { type: "object", description: "pg_stat_user_tables row {table, seq_scan, idx_scan, n_dead_tup, reltuples}" },
        },
        unusedIndexes: { type: "array", items: { type: "object" }, description: "Indexes with zero scans" },
        redundantConstraints: { type: "array", items: { type: "object" }, description: "Duplicate/overlapping constraints or indexes" },
        indexes: { type: "array", items: { type: "object" }, description: "All index usage rows {table, index, idx_scan}" },
        connectionString: { type: "string", description: "Optional live connection string to auto-collect catalog data" },
      },
    },
  },
  {
    name: "assess_migration_risk",
    description: "Estimate impact of schema changes on query performance: flags removed objects, counts impacted workload queries, risk score",
    inputSchema: {
      type: "object",
      properties: {
        currentSchema: { type: "string", description: "Current schema DDL" },
        newSchema: { type: "string", description: "Proposed schema DDL" },
        plannedChanges: {
          type: "array",
          items: { type: "object", description: "{type, object, sql}" },
          description: "Explicit planned changes (alternative to schema diffing)",
        },
        workloadQueries: { type: "string", description: "Known workload queries that must keep working" },
        addNarrative: { type: "boolean", description: "Append LLM rollout plan when an LLM key is configured" },
      },
    },
  },
  {
    name: "detect_query_anomalies",
    description: "Detect lock waits, long-running queries, unbounded result sets, and temp-disk spill from pg_stat activity",
    inputSchema: {
      type: "object",
      properties: {
        statements: { type: "array", items: { type: "object" }, description: "pg_stat_statements rows" },
        activity: { type: "array", items: { type: "object" }, description: "pg_stat_activity rows" },
        connectionString: { type: "string", description: "Optional live connection string" },
      },
    },
  },
];

export async function setupServer(serverInstance?: Server): Promise<Server> {
  const srv = serverInstance ?? createServer();

  srv.setRequestHandler(ListToolsRequestSchema, async () => ({ tools: TOOL_DEFINITIONS }));

  srv.setRequestHandler(CallToolRequestSchema, async (request) => {
    const { name, arguments: args } = request.params;

    const call = async (fn: () => Promise<unknown>) => ({
      content: [{ type: "text", text: JSON.stringify(await fn(), null, 2) }],
    });

    switch (name) {
      case "query":
        return call(() => query(args.sql, args.params));
      case "list_tables":
        return call(() => listTables(args.schema));
      case "describe_table":
        return call(() => describeTable(args.table, args.schema));
      case "get_schema":
        return call(() => getSchema());
      case "test_connection":
        return call(() => testConnection());
      case "analyze_schema":
        return call(() => analyzeSchema(args));
      case "generate_query":
        return call(() => generateQuery(args));
      case "explain_query":
        return call(() => explainQuery(args));
      case "optimize_query":
        return call(() => optimizeQuery(args));
      case "analyze_query_patterns":
        return call(() => analyzeQueryPatterns(args));
      case "analyze_data_quality":
        return call(() => analyzeDataQuality(args));
      case "analyze_execution_plan":
        return call(async () => {
          const result = parseExecutionPlan(args.planText, args.query);
          if (args.addNarrative) result.narrative = await advisorNarrative("execution_plan", result);
          return result;
        });
      case "suggest_indexes":
        return call(() => suggestIndexes(args));
      case "profile_performance":
        return call(async () => {
          const result = profilePerformance(args);
          if (args.connectionString) {
            try {
              result.liveStatements = await collectLiveStatements(args.connectionString);
              const pool = await collectLivePoolStats(args.connectionString);
              result.connectionPool = { ...pool, analysis: analyzeConnectionPool(pool) };
            } catch (e: any) {
              result.liveError = e.message;
            }
          } else if (args.connectionPool) {
            result.connectionPool = { ...args.connectionPool, analysis: analyzeConnectionPool(args.connectionPool) };
          }
          return result;
        });
      case "assess_schema_health":
        return call(async () => {
          let result;
          if (args.connectionString) {
            const [tableStats, unusedIndexes] = await Promise.all([
              collectLiveTableStats(args.connectionString),
              collectLiveIndexUsage(args.connectionString),
            ]);
            result = assessSchemaHealth({ tableStats, unusedIndexes, redundantConstraints: args.redundantConstraints });
            result.live = true;
          } else {
            result = assessSchemaHealth(args);
          }
          return result;
        });
      case "assess_migration_risk":
        return call(async () => {
          const result = assessMigrationRisk(args);
          if (args.addNarrative) result.narrative = await advisorNarrative("migration", result);
          return result;
        });
      case "detect_query_anomalies":
        return call(async () => {
          if (args.connectionString) {
            args.statements = await collectLiveStatements(args.connectionString);
          }
          return detectQueryAnomalies(args);
        });
      default:
        throw new Error(`Unknown tool: ${name}`);
    }
  });

  return srv;
}

export const server = await setupServer();