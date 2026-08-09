from dataclasses import FrozenInstanceError
from typing import Any

import pytest

from equity_risk_engine.api.contracts import (
    API_RESOURCES,
    ApiErrorDescriptor,
    ApiFinancialRole,
    ApiMethod,
    ApiResourceDescriptor,
    ExactAttemptReader,
)
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.persistence.contracts import PersistenceContractError


def test_static_api_inventory_matches_accepted_resources(m1_008_fixture: dict[str, Any]) -> None:
    observed = [(row.method.value, row.path, row.financial_role.value) for row in API_RESOURCES]
    assert observed == [tuple(row) for row in m1_008_fixture["resources"]]
    assert len({(row.method, row.path) for row in API_RESOURCES}) == len(API_RESOURCES)
    assert all(row.executable_schema is False for row in API_RESOURCES)
    assert all(
        row.financial_role is not ApiFinancialRole.FINANCIAL_COMPUTATION for row in API_RESOURCES
    )


def test_resource_descriptor_is_versioned_and_strict() -> None:
    with pytest.raises(ValueError, match="API_RESOURCE_INVALID"):
        ApiResourceDescriptor(
            method="GET",
            path="/api/v2/wrong",
            financial_role=ApiFinancialRole.NONE,
            purpose="wrong",
        )
    assert ApiMethod.GET.value == "GET"


def test_api_error_descriptor_contains_only_safe_typed_remediation() -> None:
    error = ApiErrorDescriptor(
        error_code=FailureCode("MARKET_SNAPSHOT_FAILED"),
        remediation_code=FailureCode("RETRY_ACQUISITION"),
        field="portfolio_intent",
        retryable=True,
    )

    rendered = repr(error)
    for prohibited in ("token", "/users/", "authorization", "raw_payload"):
        assert prohibited not in rendered.lower()
    assert not hasattr(error, "message")
    assert not hasattr(error, "context")


def test_exact_attempt_reader_never_accepts_calculation_only_lookup() -> None:
    reader = ExactAttemptReader({})
    with pytest.raises(PersistenceContractError) as captured:
        reader.read("123e4567-e89b-42d3-a456-426614174099")
    assert captured.value.code == FailureCode("SEALED_PACKAGE_ATTEMPT_MISMATCH")
    assert not hasattr(reader, "read_calculation")


def test_resource_rows_are_immutable() -> None:
    row: Any = API_RESOURCES[0]
    with pytest.raises(FrozenInstanceError):
        row.path = "/changed"
