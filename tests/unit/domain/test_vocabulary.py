from enum import StrEnum
from typing import Any

import pytest

from equity_risk_engine.domain.vocabulary import (
    AttemptStatus,
    FailureCode,
    FindingCode,
    FindingDisposition,
    FindingScope,
    FindingSeverity,
    FindingStage,
    HistoricalMode,
    ModelFailurePolicy,
    ModelResultStatus,
    PortfolioMode,
    ResultAvailability,
    ValidationStatus,
    parse_closed_token,
)

ENUM_TYPES: dict[str, type[StrEnum]] = {
    enum_type.__name__: enum_type
    for enum_type in (
        FindingSeverity,
        FindingStage,
        FindingScope,
        FindingDisposition,
        ValidationStatus,
        AttemptStatus,
        ModelResultStatus,
        ResultAvailability,
        ModelFailurePolicy,
        HistoricalMode,
        PortfolioMode,
    )
}


def test_closed_tokens_match_shareable_fixture(m1_002_fixture: dict[str, Any]) -> None:
    fixture_tokens = m1_002_fixture["closed_tokens"]

    assert set(ENUM_TYPES) == set(fixture_tokens)
    for enum_name, enum_type in ENUM_TYPES.items():
        expected = fixture_tokens[enum_name]
        assert [member.value for member in enum_type] == expected
        assert [parse_closed_token(enum_type, token) for token in expected] == list(enum_type)


@pytest.mark.parametrize("value", [None, 42, "", " PASSED", "PASSED ", "passed", "UNKNOWN"])
def test_closed_token_parser_rejects_nonexact_or_unknown_input(value: object) -> None:
    with pytest.raises(ValueError, match="closed token|unknown ValidationStatus"):
        parse_closed_token(ValidationStatus, value)


def test_closed_token_parser_preserves_exact_enum_type() -> None:
    parsed = parse_closed_token(ValidationStatus, ValidationStatus.PASSED)

    assert parsed is ValidationStatus.PASSED
    assert type(parsed) is ValidationStatus


def test_closed_token_parser_rejects_cross_enum_string_alias() -> None:
    with pytest.raises(ValueError, match="unknown ValidationStatus"):
        parse_closed_token(ValidationStatus, ModelResultStatus.FAILED)


def test_stable_finding_and_failure_codes_accept_fixture_values(
    m1_002_fixture: dict[str, Any],
) -> None:
    for value in m1_002_fixture["valid_codes"]:
        finding_code = FindingCode(value)
        failure_code = FailureCode(value)

        assert finding_code.value == value
        assert failure_code.value == value
        assert str(finding_code) == value
        assert str(failure_code) == value
        assert type(finding_code) is FindingCode
        assert type(failure_code) is FailureCode


def test_stable_codes_are_hashable_and_orderable() -> None:
    values = {FindingCode("CODE_B"), FindingCode("CODE_A"), FindingCode("CODE_A")}

    assert sorted(values) == [FindingCode("CODE_A"), FindingCode("CODE_B")]


def test_stable_codes_require_plain_strings() -> None:
    class StringSubclass(str):
        pass

    for value in (ValidationStatus.PASSED, StringSubclass("VALID_CODE")):
        with pytest.raises(ValueError, match="uppercase ASCII code segments"):
            FindingCode(value)
        with pytest.raises(ValueError, match="uppercase ASCII code segments"):
            FailureCode(value)


def test_stable_codes_reject_unsafe_or_ambiguous_fixture_values(
    m1_002_fixture: dict[str, Any],
) -> None:
    for value in m1_002_fixture["invalid_codes"]:
        with pytest.raises(ValueError, match="uppercase ASCII code segments"):
            FindingCode(value)
        with pytest.raises(ValueError, match="uppercase ASCII code segments"):
            FailureCode(value)
