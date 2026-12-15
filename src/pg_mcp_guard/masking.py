"""PII column detection and format-preserving value redaction."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_EMAIL_VALUE_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
_SSN_VALUE_RE = re.compile(r"^\d{3}-\d{2}-\d{4}$")

# Ordered rules: (category, compiled regex matching normalized column name)
_DEFAULT_COLUMN_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email", re.compile(r"(^|_)(e?mail|email_addr(ess)?|user_email|contact_email)($|_)")),
    ("ssn", re.compile(r"(^|_)(ssn|social_security(_number)?|sin|tin|tax_id|national_id)($|_)")),
    ("phone", re.compile(r"(^|_)(phone|phone_num(ber)?|mobile|cell|tel(ephone)?|fax)($|_)")),
    (
        "credit_card",
        re.compile(r"(^|_)(credit_card|card_num(ber)?|cc_num(ber)?|pan|iban|bank_account)($|_)"),
    ),
    (
        "secret",
        re.compile(
            r"(^|_)(pass(word|wd|phrase)?|secret|api_key|access_token|refresh_token|private_key)($|_)"
        ),
    ),
    ("dob", re.compile(r"(^|_)(dob|date_of_birth|birth_?date)($|_)")),
    ("passport", re.compile(r"(^|_)(passport(_num(ber)?)?|driver_?licen[cs]e)($|_)")),
)


def _normalize_col(name: str) -> str:
    """Convert camelCase / hyphenated / dotted column names to lowercase snake_case."""
    base = name.rsplit(".", 1)[-1]
    s1 = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", base)
    return re.sub(r"[^a-zA-Z0-9]+", "_", s1).strip("_").lower()


def mask_email(value: str) -> str:
    """Format-preserving email masking: alice@example.com -> a***@example.com."""
    if "@" not in value:
        return "***@***"
    local, domain = value.split("@", 1)
    prefix = local[0] if local else "*"
    return f"{prefix}***@{domain}" if domain else f"{prefix}***@***"


def mask_ssn(value: str) -> str:
    """Format-preserving SSN masking: 123-45-6789 -> ***-**-6789."""
    digits = "".join(ch for ch in value if ch.isdigit())
    if len(digits) >= 4:
        return f"***-**-{digits[-4:]}"
    return "***-**-****"


def mask_phone(value: str) -> str:
    """Format-preserving phone masking: +1-555-234-5678 -> ***-***-5678."""
    digits = "".join(ch for ch in value if ch.isdigit())
    if len(digits) >= 4:
        return f"***-***-{digits[-4:]}"
    return "***-***-****"


def mask_credit_card(value: str) -> str:
    """Format-preserving card masking: 4111-1111-1111-1234 -> ****-****-****-1234."""
    digits = "".join(ch for ch in value if ch.isdigit())
    if len(digits) >= 4:
        return f"****-****-****-{digits[-4:]}"
    return "****-****-****-****"


def mask_generic(value: str) -> str:
    """Generic partial masking for custom PII columns."""
    if len(value) <= 2:
        return "***"
    return f"{value[0]}***{value[-1]}"


@dataclass(frozen=True)
class MaskingConfig:
    """Configuration for column and value PII masking."""

    enabled: bool = True
    mask_values: bool = True
    extra_columns: tuple[str, ...] = field(default_factory=tuple)


class PIIMasker:
    """Detects sensitive columns and redacts PII values in query results."""

    def __init__(self, config: MaskingConfig | None = None) -> None:
        self.config = config or MaskingConfig()
        self._extra_normalized = frozenset(_normalize_col(c) for c in self.config.extra_columns)

    def classify_column(self, column_name: str) -> str | None:
        """Return the PII category for a column name, or None if not classified as PII."""
        if not self.config.enabled:
            return None
        norm = _normalize_col(column_name)
        if not norm:
            return None
        if norm in self._extra_normalized:
            # Check if it also matches a specialized format rule first
            for category, pattern in _DEFAULT_COLUMN_RULES:
                if pattern.search(norm):
                    return category
            return "custom"
        for category, pattern in _DEFAULT_COLUMN_RULES:
            if pattern.search(norm):
                return category
        return None

    def mask_value(self, value: Any, category: str) -> Any:
        """Mask a single value according to its PII category."""
        if value is None:
            return None
        text = str(value)
        if not text:
            return text
        if category == "email":
            return mask_email(text)
        if category == "ssn":
            return mask_ssn(text)
        if category == "phone":
            return mask_phone(text)
        if category == "credit_card":
            return mask_credit_card(text)
        if category in ("secret", "dob", "passport"):
            return "[REDACTED]"
        return mask_generic(text)

    def _detect_value_category(self, value: Any) -> str | None:
        if not isinstance(value, str):
            return None
        stripped = value.strip()
        if not stripped:
            return None
        if _SSN_VALUE_RE.match(stripped):
            return "ssn"
        if _EMAIL_VALUE_RE.match(stripped):
            return "email"
        return None

    def mask_rows(
        self, columns: list[str], rows: list[list[Any]]
    ) -> tuple[list[list[Any]], list[str]]:
        """Mask sensitive columns/values and return (masked_rows, masked_column_names)."""
        if not self.config.enabled or not columns:
            return [list(row) for row in rows], []

        col_categories: list[str | None] = [self.classify_column(col) for col in columns]
        masked_col_indices: set[int] = {
            idx for idx, cat in enumerate(col_categories) if cat is not None
        }

        masked_rows: list[list[Any]] = []
        for row in rows:
            new_row = list(row)
            for idx, val in enumerate(new_row):
                cat = col_categories[idx] if idx < len(col_categories) else None
                if cat is not None:
                    new_row[idx] = self.mask_value(val, cat)
                elif self.config.mask_values:
                    val_cat = self._detect_value_category(val)
                    if val_cat is not None:
                        new_row[idx] = self.mask_value(val, val_cat)
                        masked_col_indices.add(idx)
            masked_rows.append(new_row)

        masked_columns = [columns[idx] for idx in sorted(masked_col_indices) if idx < len(columns)]
        return masked_rows, masked_columns
