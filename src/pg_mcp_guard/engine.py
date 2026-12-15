"""Guarded database facade combining SQL firewall, PII masking, and DB backends."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from pg_mcp_guard.backends import DatabaseBackend, ExplainPlan, TableSchema, TableSummary
from pg_mcp_guard.firewall import (
    FirewallPolicy,
    FirewallResult,
    SQLFirewall,
    SQLPolicyViolationError,
)
from pg_mcp_guard.masking import MaskingConfig, PIIMasker


@dataclass(frozen=True)
class GuardConfig:
    """Top-level configuration for DatabaseGuard."""

    max_rows: int = 100
    hard_max_rows: int = 1000
    allow_comments: bool = True
    mask_pii: bool = True
    mask_values: bool = True
    extra_pii_columns: tuple[str, ...] = field(default_factory=tuple)
    allowed_tables: frozenset[str] | None = None
    statement_timeout_ms: int = 5000


@dataclass(frozen=True)
class GuardedQueryResult:
    """Execution result of a validated, capped, and masked read-only query."""

    dialect: str
    executed_sql: str
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    effective_limit: int
    limit_enforced: bool
    masked_columns: list[str]
    warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "dialect": self.dialect,
            "executed_sql": self.executed_sql,
            "columns": self.columns,
            "rows": self.rows,
            "row_count": self.row_count,
            "effective_limit": self.effective_limit,
            "limit_enforced": self.limit_enforced,
            "masked_columns": self.masked_columns,
            "warnings": self.warnings,
        }


class DatabaseGuard:
    """Orchestrates read-only SQL inspection, execution, query plans, and PII redaction."""

    def __init__(
        self,
        backend: DatabaseBackend | None = None,
        config: GuardConfig | None = None,
    ) -> None:
        self.backend = backend
        self.config = config or GuardConfig()
        self.firewall = SQLFirewall(
            FirewallPolicy(
                default_limit=self.config.max_rows,
                hard_max_limit=self.config.hard_max_rows,
                allow_comments=self.config.allow_comments,
                allowed_tables=self.config.allowed_tables,
            )
        )
        self.masker = PIIMasker(
            MaskingConfig(
                enabled=self.config.mask_pii,
                mask_values=self.config.mask_values,
                extra_columns=self.config.extra_pii_columns,
            )
        )

    def _require_backend(self) -> DatabaseBackend:
        if self.backend is None:
            raise RuntimeError("No database backend is configured for this operation")
        return self.backend

    def check_sql(self, sql: str, max_rows: int | None = None) -> FirewallResult:
        """Run static firewall analysis without touching the database."""
        return self.firewall.analyze(sql, max_rows=max_rows)

    def list_tables(self, schema: str | None = None) -> list[TableSummary]:
        """List non-system tables and views in the configured database."""
        if schema is not None:
            self.firewall.validate_identifier(schema, kind="schema")
        backend = self._require_backend()
        tables = backend.list_tables(schema=schema)
        if self.config.allowed_tables is not None:
            allowed_lower = {t.lower() for t in self.config.allowed_tables}
            tables = [t for t in tables if t.name.lower() in allowed_lower]
        return tables

    def describe_table(self, table: str, schema: str | None = None) -> TableSchema:
        """Describe a table's columns, keys, indexes, and detected PII categories."""
        validated_table = self.firewall.validate_identifier(table, kind="table")
        if schema is not None:
            self.firewall.validate_identifier(schema, kind="schema")
        backend = self._require_backend()
        raw_schema = backend.describe_table(validated_table, schema=schema)
        annotated_columns = tuple(
            replace(col, pii_category=self.masker.classify_column(col.name))
            for col in raw_schema.columns
        )
        return replace(raw_schema, columns=annotated_columns)

    def safe_query(self, sql: str, max_rows: int | None = None) -> GuardedQueryResult:
        """Validate SQL, enforce LIMIT, execute read-only, and mask PII columns."""
        analysis = self.firewall.analyze(sql, max_rows=max_rows)
        if not analysis.allowed or analysis.rewritten_sql is None:
            raise SQLPolicyViolationError(analysis)

        backend = self._require_backend()
        raw = backend.execute_read_query(analysis.rewritten_sql)
        masked_rows, masked_columns = self.masker.mask_rows(raw.columns, raw.rows)

        return GuardedQueryResult(
            dialect=backend.dialect,
            executed_sql=analysis.rewritten_sql,
            columns=raw.columns,
            rows=masked_rows,
            row_count=len(masked_rows),
            effective_limit=analysis.effective_limit or self.config.max_rows,
            limit_enforced=analysis.limit_enforced,
            masked_columns=masked_columns,
            warnings=list(analysis.warnings),
        )

    def explain_query(self, sql: str, max_rows: int | None = None) -> ExplainPlan:
        """Validate SQL and return a non-executing EXPLAIN query plan."""
        analysis = self.firewall.analyze(sql, max_rows=max_rows)
        if not analysis.allowed or analysis.rewritten_sql is None:
            raise SQLPolicyViolationError(analysis)
        backend = self._require_backend()
        return backend.explain_query(analysis.rewritten_sql)

    def close(self) -> None:
        """Close the underlying backend connection if one is attached."""
        if self.backend is not None:
            self.backend.close()
