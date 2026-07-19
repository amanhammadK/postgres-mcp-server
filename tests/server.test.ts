import { describe, it, expect, vi } from "vitest";
import { Pool } from "pg";
import { listTables, describeTable, query, testConnection } from "../src/tools/db.js";

function mockPool(rows) {
  vi.doMock("pg", () => ({
    Pool: class {
      async connect() { return { query: async () => ({ rows, fields: [], rowCount: rows.length }), release() {} }; }
      async end() {}
    },
  }));
}

describe("postgres tools", () => {
  it("listTables queries pg_class", async () => {
    mockPool([{ name: "users", schema: "public", type: "r", estimated_rows: 5, description: null }]);
    const res = await listTables();
    expect(res[0]).toMatchObject({ name: "users", type: "table" });
  });

  it("query returns rows and duration", async () => {
    mockPool([{ id: 1 }]);
    const res = await query("SELECT 1");
    expect(res.rowCount).toBe(1);
    expect(res.duration).toMatch(/ms/);
  });

  it("describeTable returns columns", async () => {
    mockPool([{ name: "id", type: "integer", nullable: false, is_primary: true, default_value: null }]);
    const res = await describeTable("users");
    expect(res[0]).toMatchObject({ name: "id", isPrimary: true });
  });

  it("testConnection returns version", async () => {
    mockPool([{ version: "PostgreSQL 16" }]);
    const res = await testConnection();
    expect(res.connected).toBe(true);
    expect(res.version).toContain("PostgreSQL");
  });
});
