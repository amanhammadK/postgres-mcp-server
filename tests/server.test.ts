import { describe, it, expect, vi } from "vitest";

const mockRows = [{ table_name: "users" }];

vi.mock("pg", () => ({
  Pool: class {
    async connect() {
      return {
        query: async () => ({ rows: mockRows, fields: [], rowCount: mockRows.length }),
        release() {},
      };
    }
    async end() {}
  },
}));

const { listTables, describeTable, query, testConnection } = await import("../src/tools/db.js");

describe("PostgreSQL Tools", () => {
  it("listTables returns table names", async () => {
    const tables = await listTables();
    expect(tables).toContain("users");
  });

  it("describeTable returns column info", async () => {
    mockRows.length = 0;
    mockRows.push({ column_name: "id", data_type: "integer" });
    const cols = await describeTable("users");
    expect(cols[0].column_name).toBe("id");
  });

  it("query executes SQL", async () => {
    mockRows.length = 0;
    mockRows.push({ id: 1 });
    const res = await query("SELECT 1");
    expect(res.rowCount).toBe(1);
  });

  it("testConnection returns ok", async () => {
    const res = await testConnection();
    expect(res.ok).toBe(true);
  });
});
