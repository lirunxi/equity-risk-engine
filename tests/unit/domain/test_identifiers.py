from typing import Any

import pytest

from equity_risk_engine.domain.identifiers import canonical_ticker, normalize_identifier


def test_identifier_normalizes_nfc_and_preserves_case(
    m1_001_fixture: dict[str, Any],
) -> None:
    for source, expected in m1_001_fixture["identifiers"]["valid"]:
        assert normalize_identifier(source) == expected


def test_ticker_is_descriptive_uppercase_metadata(m1_001_fixture: dict[str, Any]) -> None:
    source, expected = m1_001_fixture["identifiers"]["ticker"]

    assert canonical_ticker(source) == expected


def test_invalid_identifiers_fail_without_repair(m1_001_fixture: dict[str, Any]) -> None:
    for source in m1_001_fixture["identifiers"]["invalid"]:
        with pytest.raises(ValueError, match="identifier"):
            normalize_identifier(source)


def test_non_string_identifier_fails() -> None:
    with pytest.raises(ValueError, match="string"):
        normalize_identifier(123)


def test_invalid_unicode_identifier_fails() -> None:
    with pytest.raises(ValueError, match="valid Unicode"):
        normalize_identifier("SEC-\ud800")
