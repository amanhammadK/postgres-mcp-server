"""Unit tests for PII column classification and value masking."""

from __future__ import annotations

from pg_mcp_guard.masking import MaskingConfig, PIIMasker


def test_masker_redacts_standard_pii_columns() -> None:
    masker = PIIMasker()
    columns = ["id", "full_name", "email", "ssn", "phone_number", "credit_card", "api_key"]
    rows = [
        [
            1,
            "Alice Mercer",
            "alice.mercer@example.com",
            "123-45-6789",
            "+1-415-555-0192",
            "4111-2222-3333-4444",
            "sk_live_abc123",
        ]
    ]

    masked_rows, masked_cols = masker.mask_rows(columns, rows)
    assert masked_cols == ["email", "ssn", "phone_number", "credit_card", "api_key"]
    row = masked_rows[0]
    assert row[0] == 1
    assert row[1] == "Alice Mercer"
    assert row[2] == "a***@example.com"
    assert row[3] == "***-**-6789"
    assert row[4] == "***-***-0192"
    assert row[5] == "****-****-****-4444"
    assert row[6] == "[REDACTED]"


def test_masker_handles_aliased_pii_values_and_custom_columns() -> None:
    masker = PIIMasker(MaskingConfig(extra_columns=("home_address",)))
    columns = ["contact_alias", "tax_alias", "home_address", "notes"]
    rows = [
        ["bob@company.io", "987-65-4321", "742 Evergreen Terrace", "ordinary text"],
        [None, None, None, "safe"],
    ]

    masked_rows, masked_cols = masker.mask_rows(columns, rows)
    assert masked_cols == ["contact_alias", "tax_alias", "home_address"]
    assert masked_rows[0][0] == "b***@company.io"
    assert masked_rows[0][1] == "***-**-4321"
    assert masked_rows[0][2] == "7***e"
    assert masked_rows[0][3] == "ordinary text"
    assert masked_rows[1] == [None, None, None, "safe"]


def test_masker_can_be_disabled() -> None:
    masker = PIIMasker(MaskingConfig(enabled=False))
    rows, masked_cols = masker.mask_rows(["email", "ssn"], [["a@b.com", "123-45-6789"]])
    assert masked_cols == []
    assert rows == [["a@b.com", "123-45-6789"]]
