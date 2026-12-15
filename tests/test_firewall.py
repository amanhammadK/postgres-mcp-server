"""Unit tests for the SQL lexer and static read-only SQL firewall."""

from __future__ import annotations

import pytest

from pg_mcp_guard.firewall import FirewallPolicy, SQLFirewall


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO customers (id, full_name) VALUES (99, 'Mallory')",
        "UPDATE customers SET plan_tier = 'enterprise' WHERE id = 1",
        "DELETE FROM customers WHERE id = 1",
        "DROP TABLE customers",
        "ALTER TABLE customers ADD COLUMN x TEXT",
        "TRUNCATE TABLE customers",
        "GRANT ALL ON customers TO public",
        "REVOKE SELECT ON customers FROM analyst",
        "COPY customers TO '/tmp/dump.csv'",
        "CREATE TABLE evil (id INT)",
        "REPLACE INTO customers (id, full_name) VALUES (1, 'x')",
        "VACUUM",
        "ATTACH DATABASE '/tmp/x.db' AS x",
        "PRAGMA table_info(customers)",
        "DO $$ BEGIN PERFORM 1; END $$",
        "SET search_path TO pg_catalog",
        "SELECT * INTO stolen_copy FROM customers",
        "WITH d AS (DELETE FROM customers RETURNING *) SELECT * FROM d",
        "WITH u AS (UPDATE customers SET plan_tier = 'free' RETURNING id) SELECT * FROM u",
        "SELECT * FROM customers FOR UPDATE",
        "SELECT * FROM customers FOR SHARE",
        "SELECT * FROM customers FOR NO KEY UPDATE",
        "EXPLAIN ANALYZE DELETE FROM customers",
    ],
)
def test_firewall_blocks_write_ddl_dcl_and_locking(sql: str) -> None:
    fw = SQLFirewall()
    res = fw.analyze(sql)
    assert not res.allowed
    assert res.rewritten_sql is None
    assert len(res.violations) >= 1


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1; DROP TABLE customers",
        "SELECT * FROM customers; SELECT * FROM orders",
        "SELECT * FROM customers;;",
        "SELECT 1; -- trailing\nDELETE FROM customers",
    ],
)
def test_firewall_blocks_multi_statement_injection(sql: str) -> None:
    fw = SQLFirewall()
    res = fw.analyze(sql)
    assert not res.allowed
    codes = {v.code for v in res.violations}
    assert "MULTI_STATEMENT" in codes


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM pg_shadow",
        "SELECT * FROM pg_catalog.pg_authid",
        'SELECT * FROM "pg_catalog"."pg_roles"',
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM customers, pg_stat_activity",
        "SELECT * FROM sqlite_master",
        "SELECT * FROM [sqlite_schema]",
        "SELECT * FROM `sqlite_temp_master`",
        "SELECT * FROM (SELECT name FROM sqlite_master)",
        "SELECT COALESCE((SELECT usename FROM pg_user LIMIT 1), 'none')",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT pg_sleep(30)",
        "SELECT lo_export(1234, '/tmp/out')",
        "SELECT dblink('host=evil', 'SELECT 1')",
    ],
)
def test_firewall_blocks_catalog_exfiltration_and_dangerous_functions(sql: str) -> None:
    fw = SQLFirewall()
    res = fw.analyze(sql)
    assert not res.allowed
    codes = {v.code for v in res.violations}
    assert codes & {"SYSTEM_CATALOG_BLOCKED", "FORBIDDEN_FUNCTION"}


def test_firewall_allows_read_queries_and_handles_literals_and_functions() -> None:
    fw = SQLFirewall(FirewallPolicy(default_limit=50))

    # Semicolon and DROP inside string literal or dollar-quoted string must be allowed
    res_literal = fw.analyze("SELECT '; DROP TABLE customers' AS msg, $$DELETE FROM x$$ AS dq;")
    assert res_literal.allowed
    assert res_literal.rewritten_sql is not None
    assert res_literal.rewritten_sql.endswith("LIMIT 50")
    assert res_literal.limit_enforced is True
    assert res_literal.effective_limit == 50

    # REPLACE() string function and EXTRACT(... FROM ...) must not trigger false positives
    res_fn = fw.analyze(
        "SELECT id, REPLACE(full_name, 'Alice', 'A.'), EXTRACT(YEAR FROM created_at) "
        "FROM customers ORDER BY id"
    )
    assert res_fn.allowed
    assert res_fn.referenced_tables == ("customers",)


def test_firewall_limit_enforcement_and_clamping() -> None:
    fw = SQLFirewall(FirewallPolicy(default_limit=25, hard_max_limit=200))

    # Preserves smaller existing LIMIT
    r1 = fw.analyze("SELECT id FROM customers LIMIT 5")
    assert r1.allowed
    assert r1.effective_limit == 5
    assert r1.limit_enforced is False
    assert r1.rewritten_sql == "SELECT id FROM customers LIMIT 5"

    # Clamps oversized LIMIT
    r2 = fw.analyze("SELECT id FROM customers LIMIT 5000")
    assert r2.allowed
    assert r2.effective_limit == 25
    assert r2.limit_enforced is True
    assert r2.rewritten_sql == "SELECT id FROM customers LIMIT 25"

    # Handles LIMIT ALL
    r3 = fw.analyze("SELECT id FROM customers LIMIT ALL")
    assert r3.allowed
    assert r3.effective_limit == 25
    assert r3.rewritten_sql == "SELECT id FROM customers LIMIT 25"

    # Inserts LIMIT before OFFSET when LIMIT is omitted
    r4 = fw.analyze("SELECT id FROM customers OFFSET 10")
    assert r4.allowed
    assert r4.rewritten_sql == "SELECT id FROM customers LIMIT 25 OFFSET 10"

    # Wraps FETCH FIRST ... ROWS ONLY
    r5 = fw.analyze("SELECT id FROM customers FETCH FIRST 500 ROWS ONLY")
    assert r5.allowed
    assert r5.rewritten_sql is not None
    assert r5.rewritten_sql.endswith("LIMIT 25")

    # Clamps per-query override to hard_max_limit
    r6 = fw.analyze("SELECT id FROM customers", max_rows=9999)
    assert r6.allowed
    assert r6.effective_limit == 200
    assert any("hard cap" in w for w in r6.warnings)


def test_firewall_comments_and_malformed_sql() -> None:
    # Default policy strips comments with a warning
    fw_strip = SQLFirewall(FirewallPolicy(allow_comments=True))
    res = fw_strip.analyze("SELECT /* nested /* comment */ */ id FROM customers -- line")
    assert res.allowed
    assert "/*" not in (res.rewritten_sql or "")
    assert any("comments" in w.lower() for w in res.warnings)

    # Strict comment-blocking policy
    fw_block = SQLFirewall(FirewallPolicy(allow_comments=False))
    res_blocked = fw_block.analyze("SELECT id FROM customers -- hidden")
    assert not res_blocked.allowed
    assert res_blocked.violations[0].code == "COMMENT_BLOCKED"

    # Malformed SQL: null byte, unterminated string, unbalanced parens
    for bad in [
        "SELECT 1\x00",
        "SELECT 'unterminated",
        "SELECT /* unterminated",
        "SELECT (1 + 2",
        "   ",
    ]:
        bad_res = fw_strip.analyze(bad)
        assert not bad_res.allowed


def test_firewall_table_allowlist_and_cte_handling() -> None:
    fw = SQLFirewall(FirewallPolicy(allowed_tables=frozenset({"orders"})))

    ok = fw.analyze(
        "WITH paid AS (SELECT id, total_cents FROM orders WHERE status = 'paid') SELECT * FROM paid"
    )
    assert ok.allowed
    assert ok.referenced_tables == ("orders",)

    denied = fw.analyze("SELECT * FROM customers")
    assert not denied.allowed
    assert denied.violations[0].code == "TABLE_NOT_ALLOWED"
