import { Pool } from "pg";

function getPool() {
  const url = process.env.DATABASE_URL;
  if (!url) throw new Error("DATABASE_URL environment variable is required");
  return new Pool({ connectionString: url });
}

export async function query(sql, params = []) {
  const pool = getPool();
  const client = await pool.connect();
  try {
    const start = Date.now();
    const result = await client.query(sql, params);
    const duration = Date.now() - start;
    return {
      rows: result.rows,
      rowCount: result.rowCount ?? 0,
      fields: result.fields.map((f) => f.name),
      duration: `${duration}ms`,
    };
  } finally {
    client.release();
    await pool.end();
  }
}

export async function listTables(schema = "public") {
  const result = await query(
    `SELECT c.relname AS name,
            n.nspname AS schema,
            c.relkind AS type,
            c.reltuples::int AS estimated_rows,
            pg_catalog.obj_description(c.oid) AS description
     FROM pg_catalog.pg_class c
     JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = $1 AND c.relkind IN ('r', 'v', 'm')
     ORDER BY c.relname`,
    [schema]
  );
  return result.rows.map((r) => ({
    name: r.name, schema: r.schema,
    type: r.type === "r" ? "table" : r.type === "v" ? "view" : "materialized_view",
    estimatedRows: r.estimated_rows, description: r.description || undefined,
  }));
}

export async function describeTable(table, schema = "public") {
  const result = await query(
    `SELECT a.attname AS name,
            pg_catalog.format_type(a.atttypid, a.atttypmod) AS type,
            NOT a.attnotnull AS nullable,
            COALESCE(i.indisprimary, false) AS is_primary,
            pg_catalog.pg_get_expr(d.adbin, d.adrelid) AS default_value
     FROM pg_catalog.pg_attribute a
     JOIN pg_catalog.pg_class c ON c.oid = a.attrelid
     JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
     LEFT JOIN pg_catalog.pg_index i ON i.indrelid = a.attrelid AND i.indkey[0] = a.attnum AND i.indisprimary
     LEFT JOIN pg_catalog.pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
     WHERE c.relname = $1 AND n.nspname = $2 AND a.attnum > 0 AND NOT a.attisdropped
     ORDER BY a.attnum`,
    [table, schema]
  );
  return result.rows.map((r) => ({
    name: r.name, type: r.type, nullable: r.nullable,
    isPrimary: r.is_primary, defaultValue: r.default_value || undefined,
  }));
}

export async function getSchema() {
  const tables = await listTables();
  const dbResult = await query("SELECT current_database() AS db");
  return {
    tables,
    totalTables: tables.length,
    databaseName: dbResult.rows[0]?.db || "unknown",
  };
}

export async function testConnection() {
  const result = await query("SELECT version() AS v");
  const version = result.rows[0]?.v || "unknown";
  return { ok: true, connected: true, version };
}