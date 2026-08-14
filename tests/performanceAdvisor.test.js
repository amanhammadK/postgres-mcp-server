import { describe, it, expect } from "vitest";
import {
  parseExecutionPlan,
  suggestIndexes,
  profilePerformance,
  analyzeConnectionPool,
  assessSchemaHealth,
  assessMigrationRisk,
  detectQueryAnomalies,
} from "../src/performanceAdvisor.js";

describe("Database Performance Advisor", () => {
  describe("parseExecutionPlan", () => {
    it("detects sequential scans in text plans", () => {
      const plan = `Seq Scan on orders  (cost=0.00..1021.00 rows=1000 width=8) (actual time=0.5..120.0 rows=1000 loops=1)\n  Filter: (status = 'open')`;
      const result = parseExecutionPlan(plan, "SELECT * FROM orders WHERE status = 'open'");
      expect(result.sequentialScans).toBe(1);
      expect(result.rating).toBe("poor");
      expect(result.findings.some((f) => f.type === "sequential_scan")).toBe(true);
    });

    it("parses JSON plans", () => {
      const json = [{ Plan: { "Node Type": "Index Scan", "Relation Name": "users", "Total Cost": 4.3 } }];
      const result = parseExecutionPlan(json);
      expect(result.indexScans).toBe(1);
      expect(result.sequentialScans).toBe(0);
    });
  });

  describe("suggestIndexes", () => {
    it("recommends indexes for predicate columns", () => {
      const result = suggestIndexes({
        queryPatterns: [
          "SELECT * FROM orders WHERE status = 'open'",
          "SELECT * FROM orders WHERE status = 'paid' AND customer_id = 42",
          "SELECT * FROM orders WHERE status = 'open'",
        ],
        tableSchemas: [{ tableName: "orders", columns: ["id", "status", "customer_id", "total"] }],
        existingIndexes: [],
      });
      const status = result.suggestions.find((s) => s.table === "orders" && s.columns[0] === "status");
      expect(status).toBeDefined();
      expect(status.ddl).toContain("CREATE INDEX");
    });
  });

  describe("profilePerformance", () => {
    it("computes latency distribution and slow queries", () => {
      const result = profilePerformance({
        statements: [
          { query: "SELECT 1", calls: 10, total_time: 100, mean_time: 10 },
          { query: "SELECT slow", calls: 2, total_time: 2000, mean_time: 1000 },
          { query: "SELECT mid", calls: 5, total_time: 500, mean_time: 100 },
        ],
        slowQueryMs: 250,
      });
      expect(result.slowQueries.length).toBe(1);
      expect(result.latencyDistribution.p50).toBeGreaterThan(0);
    });
  });

  describe("analyzeConnectionPool", () => {
    it("flags pool exhaustion", () => {
      const result = analyzeConnectionPool({ active: 90, idle: 5, max: 100, waiting: 3, total: 95 });
      expect(result.usagePct).toBe(90);
      expect(result.findings.some((f) => f.type === "pool_exhaustion")).toBe(true);
      expect(result.findings.some((f) => f.type === "queue_wait")).toBe(true);
    });
  });

  describe("assessSchemaHealth", () => {
    it("scores down for unused indexes and bloat", () => {
      const result = assessSchemaHealth({
        tableStats: [{ table: "orders", reltuples: 10000, n_dead_tup: 8000 }],
        unusedIndexes: [{ table: "orders", index: "idx_orders_old", idx_scan: 0 }],
      });
      expect(result.score).toBeLessThan(100);
      expect(result.unusedIndexes.length).toBe(1);
      expect(result.bloat[0].table).toBe("orders");
    });
  });

  describe("assessMigrationRisk", () => {
    it("flags dropped tables and impacted queries", () => {
      const result = assessMigrationRisk({
        plannedChanges: [{ type: "drop_table", object: "legacy_orders", sql: "DROP TABLE legacy_orders;" }],
        workloadQueries: "SELECT * FROM legacy_orders WHERE id = 1\nSELECT * FROM customers",
      });
      expect(result.riskLevel).toBe("high");
      expect(result.risks[0].impactedQueryCount).toBe(1);
    });
  });

  describe("detectQueryAnomalies", () => {
    it("detects unbounded results and lock waits", () => {
      const result = detectQueryAnomalies({
        statements: [{ query: "SELECT * FROM events", calls: 3, mean_time: 500, rows: 500000 }],
        activity: [{ wait_event_type: "Lock", state: "active" }],
      });
      expect(result.anomalies.some((a) => a.type === "unbounded_result")).toBe(true);
      expect(result.anomalies.some((a) => a.type === "lock_wait")).toBe(true);
    });
  });
});