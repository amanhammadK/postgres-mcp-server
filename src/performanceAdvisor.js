import { getLLMClient, getModel } from "./llm.js";

/* ------------------------------------------------------------------ *
 * Database Performance Advisor - deterministic analysis engine
 *
 * Every capability ships with a pure, dependency-free analysis path so
 * it works without an LLM key, plus an optional LLM narrative layer.
 * Live catalog collection uses pg_stat_* / pg_catalog views.
 * ------------------------------------------------------------------ */

/* --------------------------- EXPLAIN parsing --------------------------- */

function parsePlanCost(costText) {
  // "(cost=0.42..100.50 rows=100 width=8)" or "(cost=0.00..12.30)"
  const m = /cost=([\d.]+)\.\.([\d.]+)/.exec(costText || "");
  return m ? { startup: parseFloat(m[1]), total: parseFloat(m[2]) } : null;
}

function parsePlanTextNode(line) {
  const m = /^(?:->\s*)?([A-Za-z ]+?)(?:\s+on\s+([\w.]+))?\s+\((.+)\)\s*$/.exec(line.trim());
  if (!m) return null;
  return { nodeType: m[1].trim(), relation: m[2] || undefined, details: m[3] };
}

function parseTextPlan(planText) {
  const lines = String(planText).split("\n");
  const nodes = [];
  for (const raw of lines) {
    const line = raw.trim();
    if (!line) continue;
    const node = parsePlanTextNode(line);
    if (!node) continue;
    const cost = parsePlanCost(node.details);
    const actualTime = /actual\s+time=([\d.]+)\.\.([\d.]+)/.exec(node.details);
    const loops = /loops=(\d+)/.exec(node.details);
    const rows = /rows=(\d+)/.exec(node.details);
    const buffers = /buffers:\s*shared\s*(?:hit=(\d+))?\s*(?:read=(\d+))?/.exec(node.details);
    nodes.push({
      nodeType: node.nodeType,
      relation: node.relation,
      startupCost: cost?.startup,
      totalCost: cost?.total,
      rows: rows ? parseInt(rows[1], 10) : undefined,
      actualTimeMs: actualTime ? parseFloat(actualTime[2]) : undefined,
      loops: loops ? parseInt(loops[1], 10) : undefined,
      buffersRead: buffers ? parseInt(buffers[2] || "0", 10) : undefined,
    });
  }
  return nodes;
}

function walkJsonPlan(node, out = []) {
  if (!node) return out;
  out.push({
    nodeType: node["Node Type"] || "Unknown",
    relation: node["Relation Name"],
    totalCost: parseFloat(node["Total Cost"] ?? node["Startup Cost"] ?? 0),
    startupCost: parseFloat(node["Startup Cost"] ?? 0),
    rows: node["Plan Rows"] ? parseInt(node["Plan Rows"], 10) : undefined,
    actualRows: node["Actual Rows"] ? parseInt(node["Actual Rows"], 10) : undefined,
    actualTimeMs: node["Actual Total Time"],
    loops: node["Actual Loops"],
    filter: node["Filter"] || node["Index Cond"] || node["Join Filter"],
  });
  for (const child of node["Plans"] || []) walkJsonPlan(child, out);
  return out;
}

export function parseExecutionPlan(planText, query = "") {
  const isJson = typeof planText === "object" || String(planText).trim().startsWith("[");
  const nodes = isJson
    ? walkJsonPlan(typeof planText === "object" ? planText.Plan || planText[0]?.Plan : JSON.parse(planText)[0]?.Plan)
    : parseTextPlan(planText);

  const sequentialScans = nodes.filter((n) => n.nodeType === "Seq Scan");
  const indexScans = nodes.filter((n) => n.nodeType && n.nodeType.includes("Index"));
  const sorts = nodes.filter((n) => n.nodeType === "Sort");
  const nestedLoops = nodes.filter((n) => n.nodeType === "Nested Loop");
  const hashJoins = nodes.filter((n) => n.nodeType === "Hash Join");
  const filters = nodes.filter((n) => n.filter && !n.nodeType.includes("Index"));
  const totalCost = nodes.reduce((sum, n) => sum + (n.totalCost || 0), 0);
  const maxActualTime = Math.max(...nodes.map((n) => n.actualTimeMs || 0));

  const findings = [];
  const recommendations = [];

  for (const s of sequentialScans) {
    findings.push({
      severity: "high",
      type: "sequential_scan",
      message: `Sequential scan on "${s.relation}" (cost ${s.totalCost}) - full table scan detected`,
      detail: `Consider an index on the filtered/joined columns of "${s.relation}"`,
    });
    recommendations.push(`Add an index on the WHERE/ON columns used against "${s.relation}"`);
  }
  if (sorts.length > 0) {
    findings.push({
      severity: s.sorts > 0 && totalCost > 500 ? "medium" : "low",
      type: "sort",
      message: `${sorts.length} sort operation(s) detected - may indicate a missing index on the ORDER BY column`,
    });
    recommendations.push("Index the ORDER BY columns to eliminate explicit Sort nodes");
  }
  if (nestedLoops.length > 0 && hashJoins.length === 0) {
    findings.push({
      severity: "medium",
      type: "nested_loop",
      message: `Nested Loop join used (${nestedLoops.length}x) without a Hash Join alternative - check join selectivity`,
    });
  }
  for (const f of filters) {
    findings.push({
      severity: "medium",
      type: "filter_scan",
      message: `Row filter evaluated outside an index on "${f.relation || "relation"}": ${f.filter}`,
    });
    recommendations.push("Rewrite the predicate as an indexable condition (indexed WHERE clause)");
  }
  if (maxActualTime > 100) {
    findings.push({
      severity: "high",
      type: "slow_execution",
      message: `Slowest node took ${maxActualTime.toFixed(1)}ms (actual)`,
    });
  }

  let rating = "good";
  if (sequentialScans.length > 0 && indexScans.length === 0) rating = "poor";
  else if (sequentialScans.length > 0 || maxActualTime > 100) rating = "fair";

  return {
    query,
    nodeCount: nodes.length,
    totalCost,
    sequentialScans: sequentialScans.length,
    indexScans: indexScans.length,
    sorts: sorts.length,
    joins: { nestedLoop: nestedLoops.length, hashJoin: hashJoins.length },
    slowestNodeMs: maxActualTime || null,
    nodes,
    findings,
    recommendations,
    rating,
  };
}

/* ----------------------------- Index advisor ---------------------------- */

const WORD_RE = /([a-z_][a-z0-9_]*)/gi;

const SKIP_WORDS = new Set([
  "and", "or", "not", "in", "between", "like", "is", "null", "select", "from", "where", "join", "on",
  "group", "order", "by", "limit", "offset", "desc", "asc", "count", "sum", "avg", "min", "max",
  "cast", "as", "case", "when", "then", "else", "end", "left", "right", "inner", "outer", "full", "cross",
]);

function extractTables(sql) {
  const tables = [];
  const re = /(?:from|join)\s+([a-z_][\w.]*)/gi;
  let m;
  while ((m = re.exec(sql))) tables.push(m[1].replace(/["'`]/g, "").toLowerCase());
  return [...new Set(tables)];
}

function extractCandidateColumns(queries) {
  const usage = new Map(); // "table.col" -> count
  const list = Array.isArray(queries) ? queries : String(queries || "").split(/\n+/);
  for (const raw of list) {
    const sql = String(raw).replace(/\s+/g, " ").toLowerCase();
    if (!sql.trim()) continue;
    const tables = extractTables(sql);
    const predicates = [...sql.matchAll(/(?:where|on|join|group by|order by)\s+(.+?)(?=group by|order by|limit|offset|\)|;|$)/gis)];
    for (const [, predGroup] of predicates) {
      for (const colMatch of predGroup.matchAll(WORD_RE)) {
        const col = colMatch[1];
        if (SKIP_WORDS.has(col)) continue;
        let key;
        if (col.includes(".")) {
          key = col;
        } else if (tables.length === 1) {
          key = `${tables[0]}.${col}`;
        } else {
          continue; // unqualified column with ambiguous table scope
        }
        usage.set(key, (usage.get(key) || 0) + 1);
      }
    }
  }
  return usage;
}

function normalizeColumns(cols) {
  return (cols || []).map((c) => String(c).replace(/["'`]/g, "").trim().toLowerCase()).filter(Boolean);
}

export function suggestIndexes({ queryPatterns, tableSchemas, existingIndexes, workload }) {
  const usage = extractCandidateColumns(queryPatterns || (workload ? String(workload) : []));
  const existingKeys = new Set((existingIndexes || []).map((ix) => `${ix.table}.${normalizeColumns(ix.columns).join("+")}`));
  const tableColumns = new Map((tableSchemas || []).map((t) => [String(t.tableName).toLowerCase(), normalizeColumns(t.columns)]));

  const suggestions = [];
  for (const [col, count] of usage) {
    if (count < 2) continue;
    const [table, ...rest] = col.split(".");
    const column = rest.join(".") || col;
    if (column === col && !col.includes(".")) continue; // unqualified column, skip
    if (!tableColumns.has(table)) continue;
    const cols = [column];
    const key = `${table}.${cols.join("+")}`;
    if (existingKeys.has(key)) continue;
    const isText = tableColumns.get(table)?.includes(column) === false;
    suggestions.push({
      table,
      columns: cols,
      type: isText ? "gin" : "btree",
      usageFrequency: count,
      ddl: `CREATE INDEX idx_${table}_${column} ON ${table} (${column});`,
      reasoning: `Column "${column}" on "${table}" appears in ${count} query predicate(s)`,
      estimatedImpact: count >= 5 ? "high" : count >= 2 ? "medium" : "low",
    });
  }

  suggestions.sort((a, b) => b.usageFrequency - a.usageFrequency);
  return {
    suggestions: suggestions.slice(0, 10),
    totalCandidateColumns: usage.size,
    analyzedPredicates: suggestions.reduce((s, x) => s + x.usageFrequency, 0),
    generatedAt: new Date().toISOString(),
  };
}

/* -------------------------- Performance profiling ------------------------ */

function percentile(sorted, p) {
  if (sorted.length === 0) return 0;
  const idx = Math.ceil((p / 100) * sorted.length) - 1;
  return sorted[Math.max(0, Math.min(sorted.length - 1, idx))];
}

export function profilePerformance({ queryLogs, statements, slowQueryMs = 250 }) {
  let entries = [];
  if (statements && Array.isArray(statements)) {
    entries = statements.map((s) => ({
      sql: (s.query || s.sql || "").slice(0, 300),
      calls: s.calls || 1,
      totalMs: s.total_time ?? (s.total_time_ms ?? 0),
      meanMs: s.mean_time ?? (s.mean_exec_time ?? 0),
      rows: s.rows || 0,
      maxMs: s.max_time ?? (s.max_exec_time ?? 0),
    }));
  } else if (queryLogs) {
    entries = String(queryLogs)
      .split(/\n+/)
      .map((line) => {
        const dur = /duration:?\s*([\d.]+)\s*ms/i.exec(line) || /([\d.]+)\s*ms/.exec(line);
        const m = /(?:statement|query):?\s*(.+)$/i.exec(line);
        return { sql: (m?.[1] || line).trim().slice(0, 300), meanMs: dur ? parseFloat(dur[1]) : null };
      })
      .filter((e) => e.meanMs != null);
  }

  const times = entries.map((e) => e.meanMs).sort((a, b) => a - b);
  const slowQueries = entries.filter((e) => e.meanMs > slowQueryMs).sort((a, b) => b.meanMs - a.meanMs).slice(0, 10);

  return {
    totalQueries: entries.length,
    latencyDistribution: {
      p50: Math.round(percentile(times, 50)),
      p90: Math.round(percentile(times, 90)),
      p95: Math.round(percentile(times, 95)),
      p99: Math.round(percentile(times, 99)),
      max: Math.round(times[times.length - 1] || 0),
    },
    slowQueryCount: slowQueries.length,
    slowQueries,
    recommendations: [
      times.length > 0 && percentile(times, 95) > slowQueryMs ? `p95 latency (${Math.round(percentile(times, 95))}ms) exceeds ${slowQueryMs}ms threshold - investigate top slow queries` : null,
      entries.length === 0 ? "No query statistics collected - enable pg_stat_statements or provide query logs" : null,
    ].filter(Boolean),
  };
}

export function analyzeConnectionPool({ active, idle, max, waiting, total }) {
  const maxConns = max || total || 100;
  const usagePct = Math.round(((active || 0) / maxConns) * 100);
  const findings = [];
  if (usagePct > 85) findings.push({ severity: "high", type: "pool_exhaustion", message: `Connection pool at ${usagePct}% capacity` });
  if (waiting > 0) findings.push({ severity: "high", type: "queue_wait", message: `${waiting} connection(s) waiting for a free slot - queries are queueing` });
  if ((idle || 0) > maxConns * 0.5) findings.push({ severity: "low", type: "idle_connections", message: "Large number of idle connections - consider reducing pool size or enabling idle timeouts" });
  return {
    active, idle, max: maxConns, waiting, usagePct,
    findings,
    recommendations: findings.map((f) => f.message),
  };
}

/* ------------------------------ Schema health ---------------------------- */

export function assessSchemaHealth({ tableStats, unusedIndexes, redundantConstraints, indexes }) {
  const health = { score: 100, issues: [], recommendations: [] };
  const stats = tableStats || [];

  const unused = (unusedIndexes || (indexes || []).filter((ix) => ix.idx_scan === 0)).map((ix) => ({
    table: ix.table, index: ix.index, indexName: ix.index_name || ix.index,
    scanCount: ix.idx_scan || 0, sizeBytes: ix.size_bytes,
  }));

  if (unused.length > 0) {
    health.score -= Math.min(25, unused.length * 4);
    health.issues.push({ severity: unused.length > 5 ? "high" : "medium", type: "unused_indexes", count: unused.length, detail: unused });
    health.recommendations.push(`Drop ${unused.length} unused index(es) to save write amplification and storage`);
  }

  const bloat = stats
    .filter((t) => t.n_dead_tup > 500 && t.reltuples > 0)
    .map((t) => {
      const ratio = Math.min(1, t.n_dead_tup / Math.max(1, t.reltuples));
      return { table: t.table, deadTuples: t.n_dead_tup, bloatPct: Math.round(ratio * 100), liveTuples: t.reltuples };
    })
    .sort((a, b) => b.bloatPct - a.bloatPct);

  if (bloat.length > 0) {
    health.score -= Math.min(25, bloat.length * 5);
    health.issues.push({ severity: "medium", type: "table_bloat", count: bloat.length, detail: bloat });
    health.recommendations.push("VACUUM (ANALYZE) high-bloat tables and consider enabling autovacuum aggressiveness");
  }

  const redundant = redundantConstraints || [];
  if (redundant.length > 0) {
    health.score -= Math.min(15, redundant.length * 3);
    health.issues.push({ severity: "low", type: "redundant_constraints", count: redundant.length, detail: redundant });
    health.recommendations.push("Remove duplicate/overlapping constraints and indexes to reduce maintenance cost");
  }

  return { score: Math.max(0, health.score), issues: health.issues, recommendations: health.recommendations, unusedIndexes: unused, bloat, redundantConstraints: redundant };
}

/* --------------------------- Migration risk ----------------------------- */

function extractObjectsFromDdl(ddl) {
  const tables = [];
  const cols = new Set();
  const re = /(?:create|alter|drop)\s+table\s+(?:if\s+not\s+exists\s+)?([\w.]+)/gi;
  let m;
  while ((m = re.exec(ddl))) tables.push(m[1].toLowerCase());
  const colRe = /\b(?:add|drop|alter)\s+(?:column\s+)?([\w]+)/gi;
  while ((m = colRe.exec(ddl))) cols.add(m[1].toLowerCase());
  return { tables: [...new Set(tables)], columns: [...cols] };
}

function findQueriesTouching(queries, objects) {
  const hits = [];
  const list = Array.isArray(queries) ? queries : String(queries || "").split(/\n+/);
  for (const q of list) {
    if (!String(q).trim()) continue;
    const sql = String(q).toLowerCase();
    const touched = objects.filter((o) => sql.includes(o));
    if (touched.length > 0) hits.push({ query: sql.slice(0, 300), touched });
  }
  return hits;
}

export function assessMigrationRisk({ currentSchema, newSchema, plannedChanges, workloadQueries }) {
  const changes = Array.isArray(plannedChanges) ? plannedChanges : [];
  if (currentSchema && newSchema && changes.length === 0) {
    const before = extractObjectsFromDdl(currentSchema);
    const after = extractObjectsFromDdl(newSchema);
    const removedTables = before.tables.filter((t) => !after.tables.includes(t));
    for (const t of removedTables) changes.push({ type: "drop_table", object: t, sql: `DROP TABLE ${t};` });
    const removedCols = [...before.columns].filter((c) => !after.columns.has(c));
    for (const c of removedCols) changes.push({ type: "drop_column", object: c });
  }

  const risk = [];
  let score = 0;
  for (const c of changes) {
    const object = (c.object || (c.sql || "")).toLowerCase();
    const impacted = findQueriesTouching(workloadQueries ? String(workloadQueries) : [], [object.split(".").pop()]);
    let severity = "low";
    if (c.type === "drop_table" || c.type === "drop_column" || c.type === "drop_index") severity = "high";
    else if (c.type === "alter_column" || c.type === "add_constraint") severity = "medium";
    const impactScore = severity === "high" ? 3 : severity === "medium" ? 2 : 1;
    score += impactScore * (impacted.length > 0 ? 2 : 1);
    risk.push({ change: c, severity, impactedQueryCount: impacted.length, impactedQueries: impacted.slice(0, 5) });
  }

  return {
    totalChanges: changes.length,
    riskScore: Math.min(10, Math.round(score / Math.max(1, changes.length))),
    riskLevel: score === 0 ? "none" : score / Math.max(1, changes.length) >= 5 ? "high" : score / Math.max(1, changes.length) >= 3 ? "medium" : "low",
    risks: risk,
    recommendations: [
      changes.some((c) => c.type?.startsWith("drop")) ? "Run destructive DDL in a maintenance window with a verified backup" : null,
      risk.some((r) => r.impactedQueryCount > 0) ? "Shadow-deploy the new schema and re-run workload queries against it before applying" : null,
    ].filter(Boolean),
  };
}

/* --------------------------- Query anomalies ---------------------------- */

export function detectQueryAnomalies({ statements, activity, queries }) {
  const anomalies = [];
  const entries = statements || [];

  for (const s of entries) {
    const rows = s.rows || 0;
    const meanMs = s.mean_time ?? (s.mean_exec_time ?? 0);
    if (rows > 10000 && !/limit\s+\d+/i.test(s.query || "")) {
      anomalies.push({ severity: "high", type: "unbounded_result", message: `Query returned ${rows} rows without LIMIT: ${(s.query || "").slice(0, 150)}` });
    }
    if (meanMs > 1000) {
      anomalies.push({ severity: "medium", type: "long_running", message: `Avg ${Math.round(meanMs)}ms per call (${s.calls || 1} calls): ${(s.query || "").slice(0, 150)}` });
    }
    if (s.temp_bytes > 0 || (s.rows > 50000 && /order by/i.test(s.query || ""))) {
      anomalies.push({ severity: "medium", type: "temp_disk_usage", message: `Query spills to temp storage - consider indexed sort or larger work_mem: ${(s.query || "").slice(0, 150)}` });
    }
  }

  const waiting = (activity || []).filter((a) => a.wait_event_type === "Lock" || a.state === "idle in transaction");
  if (waiting.length > 0) {
    anomalies.push({ severity: "high", type: "lock_wait", count: waiting.length, message: `${waiting.length} session(s) blocked on locks or idle-in-transaction` });
  }

  return {
    totalAnalyzed: entries.length,
    anomalies,
    recommendations: anomalies.map((a) => a.message),
    checkedAt: new Date().toISOString(),
  };
}

/* ----------------------------- Live catalog ------------------------------ */

async function withLivePool(connectionString, fn) {
  const { default: pg } = await import("pg");
  const url = connectionString || process.env.DATABASE_URL;
  if (!url) throw new Error("DATABASE_URL or connectionString is required for live analysis");
  const pool = new pg.Pool({ connectionString: url });
  try {
    return await fn(pool);
  } finally {
    await pool.end();
  }
}

export async function collectLiveTableStats(connectionString) {
  return withLivePool(connectionString, async (pool) => {
    const r = await pool.query(
      `SELECT s.relname AS table, s.seq_scan, s.idx_scan, s.n_tup_ins + s.n_tup_upd + s.n_tup_del AS writes,
              s.n_dead_tup, s.n_live_tup, pg_relation_size(c.oid) AS size_bytes
       FROM pg_stat_user_tables s JOIN pg_catalog.pg_class c ON c.relname = s.relname
       ORDER BY s.n_dead_tup DESC LIMIT 100`
    );
    return r.rows;
  });
}

export async function collectLiveIndexUsage(connectionString) {
  return withLivePool(connectionString, async (pool) => {
    const r = await pool.query(
      `SELECT t.relname AS table, i.relname AS index_name, s.idx_scan,
              pg_relation_size(i.oid) AS size_bytes
       FROM pg_stat_user_indexes s
       JOIN pg_class i ON i.oid = s.indexrelid
       JOIN pg_class t ON t.oid = s.relid
       WHERE s.idx_scan = 0 AND t.relkind = 'r'
       ORDER BY pg_relation_size(i.oid) DESC`
    );
    return r.rows;
  });
}

export async function collectLiveStatements(connectionString) {
  return withLivePool(connectionString, async (pool) => {
    try {
      const r = await pool.query(
        `SELECT query, calls, total_time, mean_time, max_time, rows
         FROM pg_stat_statements
         WHERE query NOT LIKE '%pg_stat_statements%'
         ORDER BY total_time DESC LIMIT 50`
      );
      return r.rows;
    } catch {
      return { unavailable: true, message: "pg_stat_statements is not installed - run CREATE EXTENSION IF NOT EXISTS pg_stat_statements" };
    }
  });
}

export async function collectLivePoolStats(connectionString) {
  return withLivePool(connectionString, async (pool) => {
    const active = await pool.query(`SELECT count(*)::int AS c FROM pg_stat_activity WHERE state = 'active'`);
    const idle = await pool.query(`SELECT count(*)::int AS c FROM pg_stat_activity WHERE state IN ('idle','idle in transaction')`);
    const waiting = await pool.query(`SELECT count(*)::int AS c FROM pg_stat_activity WHERE wait_event_type = 'Lock'`);
    const max = await pool.query(`SELECT setting::int AS c FROM pg_settings WHERE name = 'max_connections'`);
    return {
      active: active.rows[0].c,
      idle: idle.rows[0].c,
      waiting: waiting.rows[0].c,
      max: max.rows[0].c,
      total: active.rows[0].c + idle.rows[0].c,
    };
  });
}

/* ------------------------------ LLM narrative ---------------------------- */

export async function advisorNarrative(kind, payload) {
  const client = await getLLMClient();
  const model = getModel();
  const prompts = {
    execution_plan: {
      system: "You are a PostgreSQL performance advisor. Return JSON: { summary, topActions[], estimatedSavingsPct }",
      user: `Explain this execution plan analysis and the top 3 fixes:\n${JSON.stringify(payload, null, 2)}`,
    },
    migration: {
      system: "You are a database migration risk reviewer. Return JSON: { summary, risks[], rolloutPlan[], rollbackSteps[] }",
      user: `Assess this migration risk report:\n${JSON.stringify(payload, null, 2)}`,
    },
  };
  const prompt = prompts[kind];
  if (!prompt) return null;
  try {
    const response = await client.chat.completions.create({
      model,
      messages: [
        { role: "system", content: prompt.system },
        { role: "user", content: prompt.user },
      ],
      response_format: { type: "json_object" },
      temperature: 0.1,
      max_tokens: 1200,
    });
    return JSON.parse(response.choices[0]?.message?.content || "{}");
  } catch {
    return null;
  }
}
