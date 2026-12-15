"""Static SQL read-only AST/token firewall with row-cap enforcement."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pg_mcp_guard.lexer import SQLLexError, Token, TokenKind, strip_comments, tokenize

ALLOWED_ROOT_KEYWORDS = frozenset({"SELECT", "WITH", "VALUES"})

# Keywords forbidden anywhere in a read-only query (including CTEs and subqueries).
FORBIDDEN_ANYWHERE_KEYWORDS = frozenset(
    {
        "INSERT",
        "UPDATE",
        "DELETE",
        "DROP",
        "ALTER",
        "TRUNCATE",
        "GRANT",
        "REVOKE",
        "COPY",
        "CREATE",
        "MERGE",
        "VACUUM",
        "ATTACH",
        "DETACH",
        "PRAGMA",
        "INTO",
        "RETURNING",
        "EXECUTE",
        "EXEC",
        "PREPARE",
        "DEALLOCATE",
        "SAVEPOINT",
        "ROLLBACK",
        "COMMIT",
        "DISCARD",
        "REINDEX",
        "CLUSTER",
    }
)

# Keywords forbidden as statement roots (index 0 or immediately after '(').
FORBIDDEN_STATEMENT_ROOTS = FORBIDDEN_ANYWHERE_KEYWORDS | frozenset(
    {
        "REPLACE",
        "CALL",
        "DO",
        "SET",
        "RESET",
        "LOCK",
        "LISTEN",
        "NOTIFY",
        "LOAD",
        "COMMENT",
        "BEGIN",
        "START",
        "RELEASE",
        "IMPORT",
        "EXPORT",
        "CHECKPOINT",
        "ANALYZE",
        "REFRESH",
        "SECURITY",
    }
)

DEFAULT_BLOCKED_SCHEMAS = frozenset(
    {
        "pg_catalog",
        "information_schema",
        "pg_toast",
        "pg_temp",
    }
)

DEFAULT_BLOCKED_TABLE_PREFIXES = ("pg_", "sqlite_")

DEFAULT_BLOCKED_TABLES = frozenset(
    {
        "pg_shadow",
        "pg_authid",
        "pg_roles",
        "pg_user",
        "pg_stat_activity",
        "pg_settings",
        "pg_hba_file_rules",
        "pg_file_settings",
        "pg_tables",
        "pg_class",
        "pg_namespace",
        "pg_proc",
        "sqlite_master",
        "sqlite_schema",
        "sqlite_temp_master",
        "sqlite_temp_schema",
        "sqlite_sequence",
    }
)

DEFAULT_BLOCKED_FUNCTIONS = frozenset(
    {
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "pg_stat_file",
        "pg_sleep",
        "pg_terminate_backend",
        "pg_cancel_backend",
        "pg_reload_conf",
        "pg_rotate_logfile",
        "pg_switch_wal",
        "pg_create_restore_point",
        "pg_advisory_lock",
        "pg_advisory_xact_lock",
        "lo_import",
        "lo_export",
        "lo_unlink",
        "lo_create",
        "lo_open",
        "lo_write",
        "lo_put",
        "dblink",
        "dblink_exec",
        "dblink_connect",
        "dblink_connect_u",
        "dblink_send_query",
        "query_to_xml",
        "query_to_xml_and_xmlschema",
        "set_config",
        "load_extension",
        "writefile",
        "fts3_tokenizer",
    }
)

_CLAUSE_STOP_KEYWORDS = frozenset(
    {
        "WHERE",
        "GROUP",
        "HAVING",
        "ORDER",
        "LIMIT",
        "OFFSET",
        "FETCH",
        "UNION",
        "INTERSECT",
        "EXCEPT",
        "WINDOW",
        "ON",
        "USING",
        "FOR",
        "INNER",
        "LEFT",
        "RIGHT",
        "FULL",
        "CROSS",
        "NATURAL",
        "OUTER",
        "JOIN",
        "LATERAL",
    }
)

_JOIN_MODIFIERS = frozenset({"INNER", "LEFT", "RIGHT", "FULL", "CROSS", "NATURAL", "OUTER"})


@dataclass(frozen=True)
class FirewallViolation:
    """Single policy violation detected by the SQL firewall."""

    code: str
    message: str
    token: str | None = None
    position: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "token": self.token,
            "position": self.position,
        }


@dataclass(frozen=True)
class FirewallPolicy:
    """Configurable read-only SQL firewall policy."""

    default_limit: int = 100
    hard_max_limit: int = 1000
    allow_comments: bool = True
    blocked_schemas: frozenset[str] = field(default_factory=lambda: DEFAULT_BLOCKED_SCHEMAS)
    blocked_table_prefixes: tuple[str, ...] = DEFAULT_BLOCKED_TABLE_PREFIXES
    blocked_tables: frozenset[str] = field(default_factory=lambda: DEFAULT_BLOCKED_TABLES)
    blocked_functions: frozenset[str] = field(default_factory=lambda: DEFAULT_BLOCKED_FUNCTIONS)
    allowed_tables: frozenset[str] | None = None


@dataclass(frozen=True)
class FirewallResult:
    """Result of static SQL firewall analysis and LIMIT enforcement."""

    allowed: bool
    original_sql: str
    sanitized_sql: str
    rewritten_sql: str | None
    statement_type: str | None
    referenced_tables: tuple[str, ...]
    effective_limit: int | None
    limit_enforced: bool
    violations: tuple[FirewallViolation, ...]
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "statement_type": self.statement_type,
            "referenced_tables": list(self.referenced_tables),
            "effective_limit": self.effective_limit,
            "limit_enforced": self.limit_enforced,
            "rewritten_sql": self.rewritten_sql,
            "violations": [v.to_dict() for v in self.violations],
            "warnings": list(self.warnings),
        }


class SQLPolicyViolationError(PermissionError):
    """Raised when a query is rejected by the SQL firewall."""

    def __init__(self, result: FirewallResult) -> None:
        summary = "; ".join(f"[{v.code}] {v.message}" for v in result.violations)
        super().__init__(summary or "SQL query rejected by read-only firewall")
        self.result = result


def _is_ident(tok: Token) -> bool:
    return tok.kind in (TokenKind.WORD, TokenKind.QUOTED_IDENT)


def _is_keyword(tok: Token, kw: str) -> bool:
    return tok.kind is TokenKind.WORD and tok.upper == kw


class SQLFirewall:
    """Static SQL analyzer that enforces read-only queries, catalog blocks, and row caps."""

    def __init__(self, policy: FirewallPolicy | None = None) -> None:
        self.policy = policy or FirewallPolicy()

    def analyze(self, sql: str, max_rows: int | None = None) -> FirewallResult:
        """Analyze SQL and produce a rewritten read-safe query if permitted."""
        violations: list[FirewallViolation] = []
        warnings: list[str] = []

        if not isinstance(sql, str) or not sql.strip():
            violations.append(
                FirewallViolation("EMPTY_QUERY", "SQL query must be a non-empty string")
            )
            return self._blocked(sql or "", "", None, (), violations, warnings)

        # Validate requested row cap
        cap = self.policy.default_limit
        if max_rows is not None:
            if not isinstance(max_rows, int) or isinstance(max_rows, bool) or max_rows <= 0:
                violations.append(
                    FirewallViolation("INVALID_LIMIT", "max_rows must be a positive integer")
                )
            elif max_rows > self.policy.hard_max_limit:
                cap = self.policy.hard_max_limit
                warnings.append(
                    f"Requested max_rows ({max_rows}) exceeds hard cap; clamped to {cap}"
                )
            else:
                cap = max_rows

        try:
            raw_tokens = tokenize(sql)
        except SQLLexError as exc:
            violations.append(FirewallViolation("LEX_ERROR", exc.message, position=exc.position))
            return self._blocked(sql, sql.strip(), None, (), violations, warnings)

        has_comments = any(tok.kind is TokenKind.COMMENT for tok in raw_tokens)
        if has_comments:
            if not self.policy.allow_comments:
                first_comment = next(tok for tok in raw_tokens if tok.kind is TokenKind.COMMENT)
                violations.append(
                    FirewallViolation(
                        "COMMENT_BLOCKED",
                        "SQL comments are disabled by firewall policy",
                        position=first_comment.start,
                    )
                )
            else:
                warnings.append("Stripped SQL comments before validation and execution")

        # Re-tokenize the comment-stripped SQL so span offsets align cleanly for LIMIT rewriting.
        sanitized_full = strip_comments(sql, raw_tokens).strip()
        if not sanitized_full:
            violations.append(
                FirewallViolation("EMPTY_QUERY", "SQL query contains only comments or whitespace")
            )
            return self._blocked(sql, "", None, (), violations, warnings)

        try:
            tokens = [tok for tok in tokenize(sanitized_full) if tok.kind is not TokenKind.COMMENT]
        except SQLLexError as exc:
            violations.append(FirewallViolation("LEX_ERROR", exc.message, position=exc.position))
            return self._blocked(sql, sanitized_full, None, (), violations, warnings)

        if not tokens:
            violations.append(FirewallViolation("EMPTY_QUERY", "SQL query contains no tokens"))
            return self._blocked(sql, sanitized_full, None, (), violations, warnings)

        # 1. Multi-statement detection and trailing semicolon stripping
        semicolons = [idx for idx, tok in enumerate(tokens) if tok.kind is TokenKind.SEMICOLON]
        sanitized_sql = sanitized_full
        if semicolons:
            if len(semicolons) > 1 or semicolons[0] != len(tokens) - 1:
                bad_tok = tokens[semicolons[0]]
                violations.append(
                    FirewallViolation(
                        "MULTI_STATEMENT",
                        "Multiple SQL statements separated by ';' are forbidden",
                        token=";",
                        position=bad_tok.start,
                    )
                )
            else:
                # Strip single trailing semicolon cleanly
                semi_tok = tokens.pop()
                sanitized_sql = sanitized_full[: semi_tok.start].rstrip()

        if not tokens:
            violations.append(FirewallViolation("EMPTY_QUERY", "SQL query contains no statement"))
            return self._blocked(sql, sanitized_sql, None, (), violations, warnings)

        # 2. Parenthesis balance check
        self._check_parentheses(tokens, violations)

        # 3. Root statement check
        first = tokens[0]
        statement_type = first.upper if first.kind is TokenKind.WORD else None
        if first.kind is not TokenKind.WORD:
            violations.append(
                FirewallViolation(
                    "UNSUPPORTED_STATEMENT",
                    f"Statement must begin with SELECT, WITH, or VALUES (got {first.text!r})",
                    token=first.text,
                    position=first.start,
                )
            )
        elif first.upper == "EXPLAIN":
            violations.append(
                FirewallViolation(
                    "EXPLAIN_NOT_ALLOWED",
                    "Use the explain_query tool/command instead of raw EXPLAIN statements",
                    token=first.text,
                    position=first.start,
                )
            )
        elif first.upper in FORBIDDEN_STATEMENT_ROOTS:
            violations.append(
                FirewallViolation(
                    "FORBIDDEN_STATEMENT",
                    f"Statement keyword '{first.upper}' is blocked by the read-only firewall",
                    token=first.text,
                    position=first.start,
                )
            )
        elif first.upper not in ALLOWED_ROOT_KEYWORDS:
            violations.append(
                FirewallViolation(
                    "UNSUPPORTED_STATEMENT",
                    f"Only SELECT, WITH, and VALUES queries are allowed (got '{first.upper}')",
                    token=first.text,
                    position=first.start,
                )
            )

        # 4. Full token scan for forbidden write/DDL/DCL keywords, locking clauses, and functions
        self._scan_keywords_and_functions(tokens, violations)

        # 5. System catalog / schema exfiltration & table allowlist checks
        cte_names = self._extract_cte_names(tokens)
        referenced_tables = self._check_catalogs_and_tables(tokens, cte_names, violations)

        if violations:
            return self._blocked(
                sql, sanitized_sql, statement_type, referenced_tables, violations, warnings
            )

        # 6. Automatic LIMIT enforcement
        rewritten_sql, effective_limit, limit_enforced = self._enforce_limit(
            sanitized_sql, tokens, cap, warnings
        )

        return FirewallResult(
            allowed=True,
            original_sql=sql,
            sanitized_sql=sanitized_sql,
            rewritten_sql=rewritten_sql,
            statement_type=statement_type,
            referenced_tables=referenced_tables,
            effective_limit=effective_limit,
            limit_enforced=limit_enforced,
            violations=(),
            warnings=tuple(warnings),
        )

    def validate_identifier(self, name: str, kind: str = "table") -> str:
        """Validate a table or schema identifier for introspection calls."""
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"{kind} name must be a non-empty string")
        cleaned = name.strip()
        if "\x00" in cleaned or ";" in cleaned or "\n" in cleaned or "\r" in cleaned:
            raise ValueError(f"Invalid {kind} name: {name!r}")

        lowered = cleaned.lower()
        if kind == "schema":
            if lowered in self.policy.blocked_schemas or any(
                lowered.startswith(prefix) for prefix in self.policy.blocked_table_prefixes
            ):
                raise PermissionError(f"Access to system schema '{cleaned}' is blocked by policy")
        else:
            if "." in cleaned:
                schema_part, table_part = cleaned.split(".", 1)
                self.validate_identifier(schema_part, kind="schema")
                self.validate_identifier(table_part, kind="table")
                return cleaned
            if lowered in self.policy.blocked_tables or any(
                lowered.startswith(prefix) for prefix in self.policy.blocked_table_prefixes
            ):
                raise PermissionError(f"Access to system catalog '{cleaned}' is blocked by policy")
            if self.policy.allowed_tables is not None and lowered not in {
                t.lower() for t in self.policy.allowed_tables
            }:
                raise PermissionError(f"Table '{cleaned}' is not in the configured allowlist")
        return cleaned

    def _blocked(
        self,
        original_sql: str,
        sanitized_sql: str,
        statement_type: str | None,
        referenced_tables: tuple[str, ...],
        violations: list[FirewallViolation],
        warnings: list[str],
    ) -> FirewallResult:
        return FirewallResult(
            allowed=False,
            original_sql=original_sql,
            sanitized_sql=sanitized_sql,
            rewritten_sql=None,
            statement_type=statement_type,
            referenced_tables=referenced_tables,
            effective_limit=None,
            limit_enforced=False,
            violations=tuple(violations),
            warnings=tuple(warnings),
        )

    def _check_parentheses(self, tokens: list[Token], violations: list[FirewallViolation]) -> None:
        depth = 0
        for tok in tokens:
            if tok.kind is TokenKind.LPAREN:
                depth += 1
            elif tok.kind is TokenKind.RPAREN:
                depth -= 1
                if depth < 0:
                    violations.append(
                        FirewallViolation(
                            "UNBALANCED_PARENS",
                            "Unmatched closing parenthesis ')'",
                            token=")",
                            position=tok.start,
                        )
                    )
                    return
        if depth != 0:
            violations.append(
                FirewallViolation("UNBALANCED_PARENS", "Unclosed opening parenthesis '('")
            )

    def _scan_keywords_and_functions(
        self, tokens: list[Token], violations: list[FirewallViolation]
    ) -> None:
        n = len(tokens)
        for i, tok in enumerate(tokens):
            if tok.kind is TokenKind.WORD:
                kw = tok.upper
                next_tok = tokens[i + 1] if i + 1 < n else None
                prev_tok = tokens[i - 1] if i > 0 else None

                # Block forbidden keywords anywhere (skip index 0 already reported)
                if i > 0 and kw in FORBIDDEN_ANYWHERE_KEYWORDS:
                    violations.append(
                        FirewallViolation(
                            "FORBIDDEN_KEYWORD",
                            f"Write/DDL/DCL keyword '{kw}' is forbidden in read-only queries",
                            token=tok.text,
                            position=tok.start,
                        )
                    )
                    continue

                # Block REPLACE write statement while permitting REPLACE(...) string function
                if kw == "REPLACE" and (next_tok is None or next_tok.kind is not TokenKind.LPAREN):
                    if i > 0:
                        violations.append(
                            FirewallViolation(
                                "FORBIDDEN_KEYWORD",
                                "REPLACE write statement is forbidden in read-only queries",
                                token=tok.text,
                                position=tok.start,
                            )
                        )
                    continue

                # Block nested forbidden statement roots immediately after '(' (e.g. CTE/subquery)
                if (
                    prev_tok is not None
                    and prev_tok.kind is TokenKind.LPAREN
                    and kw in FORBIDDEN_STATEMENT_ROOTS
                ):
                    violations.append(
                        FirewallViolation(
                            "FORBIDDEN_SUBSTATEMENT",
                            f"Nested statement starting with '{kw}' is forbidden",
                            token=tok.text,
                            position=tok.start,
                        )
                    )
                    continue

                # Block row-level locking clauses (FOR UPDATE / FOR SHARE / KEY variants)
                if kw == "FOR" and next_tok is not None and next_tok.kind is TokenKind.WORD:
                    nxt = next_tok.upper
                    if nxt in ("UPDATE", "SHARE"):
                        violations.append(
                            FirewallViolation(
                                "LOCKING_CLAUSE",
                                f"Row-locking clause 'FOR {nxt}' is forbidden in read-only queries",
                                token=f"FOR {next_tok.text}",
                                position=tok.start,
                            )
                        )
                    elif nxt in ("NO", "KEY") and i + 2 < n:
                        lookahead = " ".join(
                            t.upper for t in tokens[i : min(n, i + 4)] if t.kind is TokenKind.WORD
                        )
                        if lookahead.startswith(("FOR NO KEY UPDATE", "FOR KEY SHARE")):
                            violations.append(
                                FirewallViolation(
                                    "LOCKING_CLAUSE",
                                    f"Row-locking clause '{lookahead}' is forbidden",
                                    token=lookahead,
                                    position=tok.start,
                                )
                            )

            # Check blocked function calls: func(...) or schema.func(...)
            if _is_ident(tok) and i + 1 < n and tokens[i + 1].kind is TokenKind.LPAREN:
                fn_name = tok.lower
                if fn_name in self.policy.blocked_functions:
                    violations.append(
                        FirewallViolation(
                            "FORBIDDEN_FUNCTION",
                            f"Function '{tok.value}' is blocked for security reasons",
                            token=tok.text,
                            position=tok.start,
                        )
                    )

    def _extract_cte_names(self, tokens: list[Token]) -> set[str]:
        """Extract CTE names declared in a leading WITH [RECURSIVE] clause."""
        names: set[str] = set()
        if not tokens or not _is_keyword(tokens[0], "WITH"):
            return names

        i = 1
        n = len(tokens)
        if i < n and _is_keyword(tokens[i], "RECURSIVE"):
            i += 1

        while i < n:
            if not _is_ident(tokens[i]):
                break
            cte_name = tokens[i].lower
            i += 1

            # Optional column list: cte(a, b)
            if i < n and tokens[i].kind is TokenKind.LPAREN:
                depth = 1
                i += 1
                while i < n and depth > 0:
                    if tokens[i].kind is TokenKind.LPAREN:
                        depth += 1
                    elif tokens[i].kind is TokenKind.RPAREN:
                        depth -= 1
                    i += 1

            if i < n and _is_keyword(tokens[i], "AS"):
                i += 1
                # Optional PostgreSQL [NOT] MATERIALIZED
                if i < n and _is_keyword(tokens[i], "NOT"):
                    i += 1
                if i < n and _is_keyword(tokens[i], "MATERIALIZED"):
                    i += 1
                if i < n and tokens[i].kind is TokenKind.LPAREN:
                    names.add(cte_name)
                    depth = 1
                    i += 1
                    while i < n and depth > 0:
                        if tokens[i].kind is TokenKind.LPAREN:
                            depth += 1
                        elif tokens[i].kind is TokenKind.RPAREN:
                            depth -= 1
                        i += 1
                    if i < n and tokens[i].kind is TokenKind.COMMA:
                        i += 1
                        continue
            break
        return names

    def _check_catalogs_and_tables(
        self,
        tokens: list[Token],
        cte_names: set[str],
        violations: list[FirewallViolation],
    ) -> tuple[str, ...]:
        """Inspect referenced schemas and tables to block system catalog exfiltration."""
        referenced: list[str] = []
        seen: set[str] = set()
        n = len(tokens)

        # First pass: block any explicit schema-qualified reference to blocked schemas
        # (catches pg_catalog.pg_shadow, information_schema.columns, pg_catalog.version(), etc.)
        for i in range(n - 2):
            if (
                _is_ident(tokens[i])
                and tokens[i + 1].kind is TokenKind.DOT
                and _is_ident(tokens[i + 2])
            ):
                left = tokens[i]
                right = tokens[i + 2]
                if self._is_blocked_schema(left.lower):
                    violations.append(
                        FirewallViolation(
                            "SYSTEM_CATALOG_BLOCKED",
                            f"Access to system schema '{left.value}' is blocked",
                            token=f"{left.value}.{right.value}",
                            position=left.start,
                        )
                    )
                elif self._is_blocked_table(right.lower) and (
                    i + 3 >= n or tokens[i + 3].kind is not TokenKind.LPAREN
                ):
                    violations.append(
                        FirewallViolation(
                            "SYSTEM_CATALOG_BLOCKED",
                            f"Access to system catalog '{right.value}' is blocked",
                            token=f"{left.value}.{right.value}",
                            position=right.start,
                        )
                    )

        # Second pass: inspect table targets after FROM and JOIN (skipping FROM inside
        # SQL function syntax like EXTRACT(YEAR FROM col) or TRIM(' ' FROM col)).
        paren_stack: list[str] = []
        i = 0
        while i < n:
            tok = tokens[i]
            if tok.kind is TokenKind.LPAREN:
                prev = tokens[i - 1] if i > 0 else None
                is_fn_call = (
                    prev is not None
                    and _is_ident(prev)
                    and not (
                        prev.kind is TokenKind.WORD
                        and prev.upper
                        in (
                            "FROM",
                            "JOIN",
                            "IN",
                            "AS",
                            "EXISTS",
                            "ANY",
                            "ALL",
                            "SOME",
                            "SELECT",
                            "WHERE",
                            "AND",
                            "OR",
                            "NOT",
                            "VALUES",
                        )
                    )
                )
                paren_stack.append("func" if is_fn_call else "group")
                i += 1
                continue
            if tok.kind is TokenKind.RPAREN:
                if paren_stack:
                    paren_stack.pop()
                i += 1
                continue

            in_func_args = bool(paren_stack) and paren_stack[-1] == "func"
            if not in_func_args and (_is_keyword(tok, "FROM") or _is_keyword(tok, "JOIN")):
                is_from = _is_keyword(tok, "FROM")
                i += 1
                while i < n:
                    cur = tokens[i]
                    if cur.kind is TokenKind.WORD and cur.upper in ("ONLY", "LATERAL"):
                        i += 1
                        continue
                    if cur.kind is TokenKind.LPAREN:
                        # Subquery in FROM/JOIN; skip just the '(' so inner tokens still get parsed
                        break
                    if _is_ident(cur):
                        schema_name: str | None = None
                        table_tok = cur
                        # Check for schema.table (or db.schema.table)
                        if (
                            i + 2 < n
                            and tokens[i + 1].kind is TokenKind.DOT
                            and _is_ident(tokens[i + 2])
                        ):
                            schema_name = cur.value
                            table_tok = tokens[i + 2]
                            i += 3
                            if (
                                i + 1 < n
                                and tokens[i].kind is TokenKind.DOT
                                and _is_ident(tokens[i + 1])
                            ):
                                schema_name = table_tok.value
                                table_tok = tokens[i + 1]
                                i += 2
                        else:
                            i += 1

                        # Skip table-valued function call arguments if followed by '('
                        if i < n and tokens[i].kind is TokenKind.LPAREN:
                            break

                        full_name = (
                            f"{schema_name}.{table_tok.value}" if schema_name else table_tok.value
                        )
                        tbl_lower = table_tok.lower

                        if schema_name is not None and self._is_blocked_schema(schema_name.lower()):
                            # Already flagged in first pass, avoid duplicate if exact same position
                            if not any(
                                v.code == "SYSTEM_CATALOG_BLOCKED" and v.position == cur.start
                                for v in violations
                            ):
                                violations.append(
                                    FirewallViolation(
                                        "SYSTEM_CATALOG_BLOCKED",
                                        f"Access to system schema '{schema_name}' is blocked",
                                        token=full_name,
                                        position=cur.start,
                                    )
                                )
                        elif self._is_blocked_table(tbl_lower):
                            if not any(
                                v.code == "SYSTEM_CATALOG_BLOCKED" and v.position == table_tok.start
                                for v in violations
                            ):
                                violations.append(
                                    FirewallViolation(
                                        "SYSTEM_CATALOG_BLOCKED",
                                        f"Access to system catalog '{table_tok.value}' is blocked",
                                        token=full_name,
                                        position=table_tok.start,
                                    )
                                )
                        elif (
                            self.policy.allowed_tables is not None
                            and tbl_lower not in cte_names
                            and tbl_lower not in {t.lower() for t in self.policy.allowed_tables}
                        ):
                            violations.append(
                                FirewallViolation(
                                    "TABLE_NOT_ALLOWED",
                                    f"Table '{full_name}' is not in the configured allowlist",
                                    token=full_name,
                                    position=table_tok.start,
                                )
                            )

                        if tbl_lower not in cte_names and full_name.lower() not in seen:
                            seen.add(full_name.lower())
                            referenced.append(full_name)

                        if not is_from:
                            break

                        # Skip optional table alias before checking comma join
                        if i < n and _is_keyword(tokens[i], "AS"):
                            i += 2
                        elif (
                            i < n
                            and _is_ident(tokens[i])
                            and not (
                                tokens[i].kind is TokenKind.WORD
                                and tokens[i].upper in (_CLAUSE_STOP_KEYWORDS | _JOIN_MODIFIERS)
                            )
                        ):
                            i += 1

                        if i < n and tokens[i].kind is TokenKind.COMMA:
                            i += 1
                            continue
                        break
                    else:
                        break
            else:
                i += 1

        return tuple(referenced)

    def _is_blocked_schema(self, schema_lower: str) -> bool:
        return schema_lower in self.policy.blocked_schemas or any(
            schema_lower.startswith(prefix) for prefix in self.policy.blocked_table_prefixes
        )

    def _is_blocked_table(self, table_lower: str) -> bool:
        return table_lower in self.policy.blocked_tables or any(
            table_lower.startswith(prefix) for prefix in self.policy.blocked_table_prefixes
        )

    def _enforce_limit(
        self,
        sanitized_sql: str,
        tokens: list[Token],
        cap: int,
        warnings: list[str],
    ) -> tuple[str, int, bool]:
        """Ensure a top-level LIMIT <= cap is present on the query."""
        depth = 0
        limit_idx: int | None = None
        offset_idx: int | None = None
        fetch_idx: int | None = None

        for idx, tok in enumerate(tokens):
            if tok.kind is TokenKind.LPAREN:
                depth += 1
            elif tok.kind is TokenKind.RPAREN:
                depth -= 1
            elif depth == 0 and tok.kind is TokenKind.WORD:
                if tok.upper == "LIMIT":
                    limit_idx = idx
                elif tok.upper == "OFFSET":
                    offset_idx = idx
                elif tok.upper == "FETCH":
                    fetch_idx = idx

        # Case 1: Top-level LIMIT exists
        if limit_idx is not None:
            val_idx = limit_idx + 1
            if val_idx < len(tokens):
                val_tok = tokens[val_idx]
                if val_tok.kind is TokenKind.NUMBER and val_tok.value.isdigit():
                    requested = int(val_tok.value)
                    if requested <= cap:
                        return sanitized_sql, requested, False
                    rewritten = (
                        f"{sanitized_sql[: val_tok.start]}{cap}{sanitized_sql[val_tok.end :]}"
                    )
                    warnings.append(f"Clamped LIMIT {requested} to policy cap {cap}")
                    return rewritten, cap, True
                if _is_keyword(val_tok, "ALL"):
                    rewritten = (
                        f"{sanitized_sql[: val_tok.start]}{cap}{sanitized_sql[val_tok.end :]}"
                    )
                    warnings.append(f"Replaced LIMIT ALL with policy cap {cap}")
                    return rewritten, cap, True
            # Complex LIMIT expression: wrap safely
            warnings.append(f"Wrapped dynamic LIMIT expression with policy cap {cap}")
            return f"SELECT * FROM ({sanitized_sql}) AS _pg_mcp_guard_q LIMIT {cap}", cap, True

        # Case 2: Top-level FETCH FIRST ... ROWS ONLY
        if fetch_idx is not None:
            warnings.append(f"Wrapped FETCH clause with policy cap LIMIT {cap}")
            return f"SELECT * FROM ({sanitized_sql}) AS _pg_mcp_guard_q LIMIT {cap}", cap, True

        # Case 3: Top-level OFFSET without LIMIT -> insert LIMIT before OFFSET
        if offset_idx is not None:
            off_tok = tokens[offset_idx]
            rewritten = (
                f"{sanitized_sql[: off_tok.start]}LIMIT {cap} {sanitized_sql[off_tok.start :]}"
            )
            return rewritten, cap, True

        # Case 4: Append LIMIT directly
        return f"{sanitized_sql} LIMIT {cap}", cap, True
