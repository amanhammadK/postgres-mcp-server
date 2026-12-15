"""Deterministic plain-text and ASCII table formatters for CLI output."""

from __future__ import annotations

from typing import Any

from pg_mcp_guard.backends import ExplainPlan, TableSchema, TableSummary
from pg_mcp_guard.engine import GuardedQueryResult
from pg_mcp_guard.firewall import FirewallResult


def render_table(headers: list[str], rows: list[list[Any]]) -> str:
    """Render rows into a clean ASCII grid table."""
    if not headers:
        return "(no columns)"

    str_rows = [[_fmt_cell(cell) for cell in row] for row in rows]
    widths = [len(h) for h in headers]
    for row in str_rows:
        for idx, cell in enumerate(row):
            if idx < len(widths):
                widths[idx] = max(widths[idx], len(cell))

    sep = "+-" + "-+-".join("-" * w for w in widths) + "-+"
    header_line = "| " + " | ".join(h.ljust(widths[i]) for i, h in enumerate(headers)) + " |"
    lines = [sep, header_line, sep]
    for row in str_rows:
        padded = [(row[i] if i < len(row) else "").ljust(widths[i]) for i in range(len(headers))]
        lines.append("| " + " | ".join(padded) + " |")
    lines.append(sep)
    return "\n".join(lines)


def _fmt_cell(value: Any) -> str:
    if value is None:
        return "NULL"
    return str(value).replace("\n", "\\n")


def format_tables_text(tables: list[TableSummary]) -> str:
    """Format list_tables output as a readable ASCII table."""
    if not tables:
        return "No user tables found."
    rows = [
        [
            t.schema,
            t.name,
            t.table_type,
            t.column_count,
            t.row_count if t.row_count is not None else "-",
        ]
        for t in tables
    ]
    return render_table(["schema", "name", "type", "columns", "rows"], rows)


def format_schema_text(schema: TableSchema) -> str:
    """Format describe_table output as columns, foreign keys, and indexes."""
    lines = [f"Table: {schema.schema}.{schema.name}"]
    col_rows = [
        [
            c.name,
            c.data_type,
            "YES" if c.nullable else "NO",
            "PK" if c.primary_key else "",
            c.default if c.default is not None else "",
            c.pii_category or "",
        ]
        for c in schema.columns
    ]
    lines.append(render_table(["column", "type", "nullable", "key", "default", "pii"], col_rows))

    if schema.foreign_keys:
        lines.append("")
        lines.append("Foreign Keys:")
        for fk in schema.foreign_keys:
            lines.append(f"  - {fk.column} -> {fk.references_table}.{fk.references_column}")

    if schema.indexes:
        lines.append("")
        lines.append("Indexes:")
        for idx in schema.indexes:
            kind = "UNIQUE" if idx.unique else "INDEX"
            cols = f" ({', '.join(idx.columns)})" if idx.columns else ""
            lines.append(f"  - [{kind}] {idx.name}{cols}")

    return "\n".join(lines)


def format_query_result_text(result: GuardedQueryResult) -> str:
    """Format safe_query result with execution summary and masking metadata."""
    lines = [render_table(result.columns, result.rows)]
    meta = [
        f"rows={result.row_count}",
        f"limit={result.effective_limit}",
        f"limit_enforced={'yes' if result.limit_enforced else 'no'}",
    ]
    if result.masked_columns:
        meta.append(f"masked_pii=[{', '.join(result.masked_columns)}]")
    lines.append("Summary: " + " | ".join(meta))
    for warn in result.warnings:
        lines.append(f"Warning: {warn}")
    return "\n".join(lines)


def format_explain_text(plan: ExplainPlan) -> str:
    """Format EXPLAIN query plan for terminal display."""
    return f"Dialect: {plan.dialect}\nSQL: {plan.sql}\nPlan:\n{plan.plan_text}"


def format_firewall_result_text(result: FirewallResult) -> str:
    """Format static check_sql firewall analysis for terminal display."""
    status = "ALLOWED" if result.allowed else "BLOCKED"
    lines = [f"Status: {status}"]
    if result.statement_type:
        lines.append(f"Statement: {result.statement_type}")
    if result.referenced_tables:
        lines.append(f"Tables: {', '.join(result.referenced_tables)}")
    if result.allowed and result.rewritten_sql:
        lines.append(
            f"Effective Limit: {result.effective_limit} "
            f"(enforced={'yes' if result.limit_enforced else 'no'})"
        )
        lines.append(f"Rewritten SQL: {result.rewritten_sql}")
    if result.violations:
        lines.append("Violations:")
        for v in result.violations:
            pos = f" at offset {v.position}" if v.position is not None else ""
            lines.append(f"  - [{v.code}]{pos}: {v.message}")
    if result.warnings:
        lines.append("Warnings:")
        for w in result.warnings:
            lines.append(f"  - {w}")
    return "\n".join(lines)
