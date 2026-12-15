"""pg_mcp_guard: Read-safe SQLite/PostgreSQL introspection and query-plan MCP server."""

from __future__ import annotations

from pg_mcp_guard.backends import (
    BackendUnavailableError,
    DatabaseBackend,
    DatabaseError,
    ExplainPlan,
    PostgresBackend,
    SQLiteBackend,
    TableNotFoundError,
    TableSchema,
    TableSummary,
    create_backend,
)
from pg_mcp_guard.demo import create_demo_backend, create_demo_connection
from pg_mcp_guard.engine import DatabaseGuard, GuardConfig, GuardedQueryResult
from pg_mcp_guard.firewall import (
    FirewallPolicy,
    FirewallResult,
    FirewallViolation,
    SQLFirewall,
    SQLPolicyViolationError,
)
from pg_mcp_guard.masking import MaskingConfig, PIIMasker
from pg_mcp_guard.mcp_server import MCPServer

__version__ = "0.1.0"

__all__ = [
    "BackendUnavailableError",
    "DatabaseBackend",
    "DatabaseError",
    "DatabaseGuard",
    "ExplainPlan",
    "FirewallPolicy",
    "FirewallResult",
    "FirewallViolation",
    "GuardConfig",
    "GuardedQueryResult",
    "MCPServer",
    "MaskingConfig",
    "PIIMasker",
    "PostgresBackend",
    "SQLFirewall",
    "SQLPolicyViolationError",
    "SQLiteBackend",
    "TableNotFoundError",
    "TableSchema",
    "TableSummary",
    "__version__",
    "create_backend",
    "create_demo_backend",
    "create_demo_connection",
]
