"""SQL lexer supporting PostgreSQL and SQLite syntax for static security analysis."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class TokenKind(str, Enum):
    """Token categories produced by the SQL lexer."""

    WORD = "WORD"
    QUOTED_IDENT = "QUOTED_IDENT"
    STRING = "STRING"
    NUMBER = "NUMBER"
    OPERATOR = "OPERATOR"
    LPAREN = "LPAREN"
    RPAREN = "RPAREN"
    COMMA = "COMMA"
    DOT = "DOT"
    SEMICOLON = "SEMICOLON"
    STAR = "STAR"
    COMMENT = "COMMENT"


@dataclass(frozen=True)
class Token:
    """Single SQL token with source span metadata."""

    kind: TokenKind
    text: str
    value: str
    start: int
    end: int

    @property
    def upper(self) -> str:
        """Uppercase value for case-insensitive keyword comparisons."""
        return self.value.upper()

    @property
    def lower(self) -> str:
        """Lowercase value for case-insensitive identifier comparisons."""
        return self.value.lower()


class SQLLexError(ValueError):
    """Raised when input SQL contains malformed or unsafe lexical constructs."""

    def __init__(self, message: str, position: int) -> None:
        super().__init__(message)
        self.message = message
        self.position = position


_TWO_CHAR_OPS = frozenset(
    {
        "::",
        "||",
        "!=",
        "<>",
        "<=",
        ">=",
        "->",
        "#>",
        "@>",
        "<@",
        "?&",
        "?|",
        "!~",
        "~*",
        "&&",
        "<<",
        ">>",
        ":=",
    }
)
_THREE_CHAR_OPS = frozenset({"->>", "#>>", "!~*"})
_SINGLE_CHAR_OPS = frozenset("=<>+-/%^&|~@#?:!")


def _is_ident_start(ch: str) -> bool:
    return ch.isalpha() or ch == "_"


def _is_ident_part(ch: str) -> bool:
    return ch.isalnum() or ch in ("_", "$")


def _try_dollar_tag(sql: str, pos: int) -> str | None:
    """Return a PostgreSQL dollar-quote delimiter like '$$' or '$tag$' if present at pos."""
    n = len(sql)
    if pos >= n or sql[pos] != "$":
        return None
    i = pos + 1
    if i < n and sql[i] == "$":
        return "$$"
    if i < n and _is_ident_start(sql[i]):
        i += 1
        while i < n and (sql[i].isalnum() or sql[i] == "_"):
            i += 1
        if i < n and sql[i] == "$":
            return sql[pos : i + 1]
    return None


def tokenize(sql: str) -> list[Token]:
    """Tokenize a PostgreSQL/SQLite SQL string into structured tokens.

    Handles single-quoted strings (including E'...' escapes), PostgreSQL dollar-quoted
    strings, double-quoted / backtick / bracketed identifiers, line comments, and
    nested block comments.
    """
    if "\x00" in sql:
        raise SQLLexError("Null byte is not allowed in SQL input", sql.index("\x00"))

    tokens: list[Token] = []
    n = len(sql)
    i = 0

    while i < n:
        ch = sql[i]

        # Skip whitespace
        if ch.isspace():
            i += 1
            continue

        # Line comment: -- ...
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            start = i
            newline_pos = sql.find("\n", i + 2)
            i = n if newline_pos == -1 else newline_pos + 1
            text = sql[start:i]
            tokens.append(Token(TokenKind.COMMENT, text, text, start, i))
            continue

        # Block comment: /* ... */ (supports PostgreSQL nested block comments)
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            start = i
            i += 2
            depth = 1
            while i < n and depth > 0:
                if sql[i] == "/" and i + 1 < n and sql[i + 1] == "*":
                    depth += 1
                    i += 2
                elif sql[i] == "*" and i + 1 < n and sql[i + 1] == "/":
                    depth -= 1
                    i += 2
                else:
                    i += 1
            if depth != 0:
                raise SQLLexError("Unterminated block comment", start)
            text = sql[start:i]
            tokens.append(Token(TokenKind.COMMENT, text, text, start, i))
            continue

        # PostgreSQL escape/typed string literals: E'...', B'...', X'...', N'...'
        if ch in ("E", "e", "B", "b", "X", "x", "N", "n") and i + 1 < n and sql[i + 1] == "'":
            start = i
            is_escape = ch in ("E", "e")
            i += 2
            buf: list[str] = []
            closed = False
            while i < n:
                c = sql[i]
                if is_escape and c == "\\" and i + 1 < n:
                    buf.append(sql[i + 1])
                    i += 2
                    continue
                if c == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        buf.append("'")
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                buf.append(c)
                i += 1
            if not closed:
                raise SQLLexError("Unterminated string literal", start)
            tokens.append(Token(TokenKind.STRING, sql[start:i], "".join(buf), start, i))
            continue

        # Standard single-quoted string literal
        if ch == "'":
            start = i
            i += 1
            buf = []
            closed = False
            while i < n:
                c = sql[i]
                if c == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        buf.append("'")
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                buf.append(c)
                i += 1
            if not closed:
                raise SQLLexError("Unterminated string literal", start)
            tokens.append(Token(TokenKind.STRING, sql[start:i], "".join(buf), start, i))
            continue

        # PostgreSQL dollar-quoted string literal: $$...$$ or $tag$...$tag$
        if ch == "$":
            tag = _try_dollar_tag(sql, i)
            if tag is not None:
                start = i
                content_start = i + len(tag)
                end_pos = sql.find(tag, content_start)
                if end_pos == -1:
                    raise SQLLexError(f"Unterminated dollar-quoted string ({tag})", start)
                i = end_pos + len(tag)
                tokens.append(
                    Token(TokenKind.STRING, sql[start:i], sql[content_start:end_pos], start, i)
                )
                continue
            # Positional parameter like $1
            if i + 1 < n and sql[i + 1].isdigit():
                start = i
                i += 2
                while i < n and sql[i].isdigit():
                    i += 1
                text = sql[start:i]
                tokens.append(Token(TokenKind.WORD, text, text, start, i))
                continue

        # Double-quoted identifier: "col"
        if ch == '"':
            start = i
            i += 1
            buf = []
            closed = False
            while i < n:
                c = sql[i]
                if c == '"':
                    if i + 1 < n and sql[i + 1] == '"':
                        buf.append('"')
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                buf.append(c)
                i += 1
            if not closed:
                raise SQLLexError("Unterminated double-quoted identifier", start)
            tokens.append(Token(TokenKind.QUOTED_IDENT, sql[start:i], "".join(buf), start, i))
            continue

        # Backtick-quoted identifier (SQLite compatibility): `col`
        if ch == "`":
            start = i
            i += 1
            buf = []
            closed = False
            while i < n:
                c = sql[i]
                if c == "`":
                    if i + 1 < n and sql[i + 1] == "`":
                        buf.append("`")
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                buf.append(c)
                i += 1
            if not closed:
                raise SQLLexError("Unterminated backtick-quoted identifier", start)
            tokens.append(Token(TokenKind.QUOTED_IDENT, sql[start:i], "".join(buf), start, i))
            continue

        # Bracketed identifier (SQLite compatibility): [col]
        if ch == "[":
            start = i
            close_pos = sql.find("]", i + 1)
            if close_pos == -1:
                raise SQLLexError("Unterminated bracketed identifier", start)
            i = close_pos + 1
            tokens.append(
                Token(TokenKind.QUOTED_IDENT, sql[start:i], sql[start + 1 : close_pos], start, i)
            )
            continue

        # Numeric literal
        if ch.isdigit() or (ch == "." and i + 1 < n and sql[i + 1].isdigit()):
            start = i
            if ch == "0" and i + 1 < n and sql[i + 1] in ("x", "X"):
                i += 2
                while i < n and sql[i] in "0123456789abcdefABCDEF":
                    i += 1
            else:
                has_dot = ch == "."
                i += 1
                while i < n:
                    c = sql[i]
                    if c.isdigit():
                        i += 1
                    elif c == "." and not has_dot:
                        has_dot = True
                        i += 1
                    elif c in ("e", "E"):
                        i += 1
                        if i < n and sql[i] in ("+", "-"):
                            i += 1
                        if i >= n or not sql[i].isdigit():
                            raise SQLLexError("Malformed exponent in numeric literal", start)
                        while i < n and sql[i].isdigit():
                            i += 1
                        break
                    else:
                        break
            text = sql[start:i]
            tokens.append(Token(TokenKind.NUMBER, text, text, start, i))
            continue

        # Unquoted word / keyword / identifier
        if _is_ident_start(ch):
            start = i
            i += 1
            while i < n and _is_ident_part(sql[i]):
                i += 1
            text = sql[start:i]
            tokens.append(Token(TokenKind.WORD, text, text, start, i))
            continue

        # Punctuation
        if ch == "(":
            tokens.append(Token(TokenKind.LPAREN, "(", "(", i, i + 1))
            i += 1
            continue
        if ch == ")":
            tokens.append(Token(TokenKind.RPAREN, ")", ")", i, i + 1))
            i += 1
            continue
        if ch == ",":
            tokens.append(Token(TokenKind.COMMA, ",", ",", i, i + 1))
            i += 1
            continue
        if ch == ".":
            tokens.append(Token(TokenKind.DOT, ".", ".", i, i + 1))
            i += 1
            continue
        if ch == ";":
            tokens.append(Token(TokenKind.SEMICOLON, ";", ";", i, i + 1))
            i += 1
            continue
        if ch == "*":
            tokens.append(Token(TokenKind.STAR, "*", "*", i, i + 1))
            i += 1
            continue

        # Multi-character operators
        if i + 3 <= n and sql[i : i + 3] in _THREE_CHAR_OPS:
            op = sql[i : i + 3]
            tokens.append(Token(TokenKind.OPERATOR, op, op, i, i + 3))
            i += 3
            continue
        if i + 2 <= n and sql[i : i + 2] in _TWO_CHAR_OPS:
            op = sql[i : i + 2]
            tokens.append(Token(TokenKind.OPERATOR, op, op, i, i + 2))
            i += 2
            continue
        if ch in _SINGLE_CHAR_OPS:
            tokens.append(Token(TokenKind.OPERATOR, ch, ch, i, i + 1))
            i += 1
            continue

        raise SQLLexError(f"Unexpected character {ch!r} in SQL", i)

    return tokens


def strip_comments(sql: str, tokens: list[Token]) -> str:
    """Return SQL with all comment token spans replaced by a single space."""
    comments = [tok for tok in tokens if tok.kind is TokenKind.COMMENT]
    if not comments:
        return sql
    parts: list[str] = []
    cursor = 0
    for tok in comments:
        parts.append(sql[cursor : tok.start])
        parts.append(" ")
        cursor = tok.end
    parts.append(sql[cursor:])
    return "".join(parts)
