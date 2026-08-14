import { describe, it, expect, vi } from "vitest";

process.env.DATABASE_URL = "postgres://user:pass@localhost:5432/db";

let mockRows: any[] = [];

vi.mock("pg", () => ({
  Pool: class {
    async connect() {
      return {
        query: async () => ({ rows: mockRows, fields: [{ name: "x" }], rowCount: mockRows.length }),
        release() {},
      };
    }
    async end() {}
  },
}));

const { listTables, describeTable, query, testConnection } = await import("../src/tools/db.js");

describe("PostgreSQL Tools", () => {
  it("listTables returns table names", async () => {
    mockRows = [{ name: "users", schema: "public", type: "r", estimated_rows: 100, description: null }];
    const tables = await listTables();
    expect(tables.map((t: any) => t.name)).toContain("users");
  });

  it("describeTable returns column info", async () => {
    mockRows = [{ name: "id", type: "integer", nullable: false, is_primary: true, default_value: null }];
    const cols = await describeTable("users");
    expect(cols[0].name).toBe("id");
    expect(cols[0].isPrimary).toBe(true);
  });

  it("query executes SQL", async () => {
    mockRows = [{ id: 1 }];
    const res = await query("SELECT 1");
    expect(res.rowCount).toBe(1);
  });

  it("testConnection returns ok", async () => {
    mockRows = [{ v: "PostgreSQL 15" }];
    const res = await testConnection();
    expect(res.ok).toBe(true);
    expect(res.connected).toBe(true);
  });
});