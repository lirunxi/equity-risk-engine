from dataclasses import FrozenInstanceError
from typing import Any, Literal, cast

import pytest
from pydantic import ValidationError

from equity_risk_engine.api.contracts import (
    API_RESOURCES,
    ApiErrorDescriptor,
    ApiFinancialRole,
    ApiMethod,
    ApiResourceDescriptor,
    ExactAttemptReader,
)
from equity_risk_engine.api.schemas import (
    MAX_DASHBOARD_RESPONSE_CHARACTERS,
    MAX_DASHBOARD_RESPONSE_UTF8_BYTES,
    AttemptResponse,
    DashboardCorrelationMatrixResponse,
    DashboardCorrelationSourceResponse,
    DashboardMetricResponse,
    DashboardResponse,
    DashboardSectionResponse,
    DashboardValueResponse,
    ReportRenderResponse,
    SourceCellLocatorResponse,
)
from equity_risk_engine.domain.canonical import canonical_json
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.persistence.contracts import PersistenceContractError
from equity_risk_engine.presentation.retail_dashboard import project_retail_dashboard
from tests.unit.persistence.test_m5_001_retail_results import _extended_package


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


def _source() -> SourceCellLocatorResponse:
    return SourceCellLocatorResponse(
        source_relative_path="results/retail-analytics.v1.json",
        source_schema_name="retail-analytics",
        source_schema_version="1.0",
        source_primary_key={"metric_id": "portfolio-volatility"},
        source_field="raw_value",
    )


def _available_value() -> DashboardValueResponse:
    return DashboardValueResponse(
        availability="AVAILABLE",
        raw_value=0.1234,
        display_value="12.34%",
        format_policy_id="PORTFOLIO_PERCENT_2DP_V1",
        source=_source(),
        reason_code=None,
    )


SectionId = Literal[
    "PORTFOLIO_BUILDER",
    "ANALYSIS_OVERVIEW",
    "RISK_AND_MODEL_COMPARISON",
    "RISK_DRIVERS",
    "BACKTESTING",
    "DATA_METHODOLOGY_AND_LINEAGE",
]


def _section(section_id: SectionId) -> DashboardSectionResponse:
    is_backtest = section_id == "BACKTESTING"
    return DashboardSectionResponse(
        section_id=section_id,
        title=section_id.replace("_", " ").title(),
        availability="NOT_AVAILABLE" if is_backtest else "AVAILABLE",
        reason_code="BACKTEST_EVIDENCE_NOT_YET_AVAILABLE" if is_backtest else None,
        disclosure_layers=["PLAIN_LANGUAGE", "REVIEWER_DETAIL"],
        metrics=[]
        if is_backtest
        else [
            DashboardMetricResponse(
                metric_id=f"{section_id.lower()}_test_metric",
                label="Test metric",
                unit="USD",
                value=_available_value(),
                explanation="Stored contract evidence.",
                limitation="Test-only public contract fixture.",
                warning_codes=[],
            )
        ],
        tables=[],
        charts=[],
        explanations=["Stored evidence only."],
        limitations=["Not investment advice."],
    )


def test_dashboard_public_contract_closes_availability_and_m5_backtesting() -> None:
    assert _available_value().source == _source()
    unavailable = DashboardValueResponse(
        availability="NOT_AVAILABLE",
        raw_value=None,
        display_value=None,
        format_policy_id=None,
        source=None,
        reason_code="GOVERNED_TAXONOMY_UNAVAILABLE",
    )
    assert unavailable.raw_value is None
    with pytest.raises(ValidationError):
        DashboardValueResponse(
            availability="NOT_AVAILABLE",
            raw_value=0.0,
            display_value=None,
            format_policy_id=None,
            source=None,
            reason_code="GOVERNED_TAXONOMY_UNAVAILABLE",
        )
    for raw_value, policy in (
        (True, "USD_AMOUNT_2DP_V1"),
        ("12.34", "DECIMAL_4DP_V1"),
        (1.5, "INTEGER_V1"),
        (1.0, "SESSION_DATE_V1"),
        ("2026-02-30", "SESSION_DATE_V1"),
    ):
        with pytest.raises(ValidationError):
            DashboardValueResponse(
                availability="AVAILABLE",
                raw_value=raw_value,
                display_value="Invalid",
                format_policy_id=cast(Any, policy),
                source=_source(),
                reason_code=None,
            )
    with pytest.raises(ValidationError):
        _section("BACKTESTING").model_copy(
            update={"availability": "AVAILABLE", "reason_code": None}
        ).model_validate(
            _section("BACKTESTING").model_dump()
            | {"availability": "AVAILABLE", "reason_code": None}
        )
    with pytest.raises(ValidationError):
        DashboardSectionResponse.model_validate(
            _section("BACKTESTING").model_dump()
            | {
                "metrics": [
                    {
                        "metric_id": "invented-backtest",
                        "label": "Invented backtest",
                        "unit": "COUNT",
                        "value": _available_value(),
                        "explanation": "Must not exist in M5.",
                        "limitation": "No sealed M6 evidence.",
                        "warning_codes": [],
                    }
                ]
            }
        )

    cell = {"column_id": "risk", "value": _available_value()}
    with pytest.raises(ValidationError):
        DashboardSectionResponse.model_validate(
            _section("RISK_DRIVERS").model_dump()
            | {
                "tables": [
                    {
                        "table_id": "correlation",
                        "caption": "Holding correlations",
                        "column_ids": ["risk", "other"],
                        "rows": [{"row_id": "AAPL", "label": "Apple", "cells": [cell]}],
                    }
                ]
            }
        )


def test_dashboard_response_requires_exact_section_and_partial_headline_policy() -> None:
    payload = project_retail_dashboard(_extended_package()).model_dump(mode="json")
    assert DashboardResponse.model_validate(payload).sections[4].section_id == "BACKTESTING"
    with pytest.raises(ValidationError):
        DashboardResponse.model_validate(
            payload
            | {
                "sections": list(
                    reversed(cast(list[DashboardSectionResponse], payload["sections"]))
                )
            }
        )
    with pytest.raises(ValidationError):
        DashboardResponse.model_validate(payload | {"success_headline_allowed": True})


def test_d129_correlation_matrix_is_compact_exact_and_response_bounded() -> None:
    security_ids = [f"SECURITY-{index:03d}" for index in range(100)]
    values = [[1.0 if row == column else 0.125 for column in range(100)] for row in range(100)]
    matrix = DashboardCorrelationMatrixResponse(
        matrix_id="HOLDING_CORRELATION_252D",
        title="Holding correlation",
        accessible_label="One hundred holding correlation matrix",
        text_alternative="The same sealed values are available as a keyboard-readable table.",
        table_id="HOLDING_CORRELATION_ACCESSIBLE_TABLE",
        ordered_security_ids=security_ids,
        values=values,
        source=DashboardCorrelationSourceResponse(
            source_relative_path="results/retail-correlation.v1.json",
            source_schema_name="retail-correlation",
            source_schema_version="1.0",
            source_field="correlation",
            row_primary_key_field="row_security_id",
            column_primary_key_field="column_security_id",
        ),
    )
    dashboard_payload = project_retail_dashboard(_extended_package()).model_dump(mode="json")
    dashboard_payload["sections"][3]["correlation_matrices"] = [matrix.model_dump(mode="json")]
    dashboard = DashboardResponse.model_validate(dashboard_payload)
    assert len(canonical_json(dashboard.model_dump(mode="json"))) < (
        MAX_DASHBOARD_RESPONSE_CHARACTERS
    )

    asymmetric = matrix.model_dump()
    asymmetric["values"][0][1] = 0.25
    with pytest.raises(ValidationError):
        DashboardCorrelationMatrixResponse.model_validate(asymmetric)

    oversized_sections = [section.model_dump() for section in dashboard.sections]
    oversized_sections[0]["explanations"] = ["x" * 4_000 for _ in range(100)]
    oversized_sections[1]["explanations"] = ["y" * 4_000 for _ in range(100)]
    with pytest.raises(ValidationError, match="browser limit"):
        DashboardResponse.model_validate(dashboard.model_dump() | {"sections": oversized_sections})

    multibyte_sections = [section.model_dump() for section in dashboard.sections]
    multibyte_sections[0]["explanations"] = ["😀" * 1_300 for _ in range(100)]
    multibyte_payload = dashboard.model_dump() | {"sections": multibyte_sections}
    multibyte_json = canonical_json(multibyte_payload)
    assert len(multibyte_json) < MAX_DASHBOARD_RESPONSE_CHARACTERS
    assert len(multibyte_json.encode("utf-8")) > MAX_DASHBOARD_RESPONSE_UTF8_BYTES
    with pytest.raises(ValidationError, match="UTF-8 transport limit"):
        DashboardResponse.model_validate(multibyte_payload)


def test_attempt_and_report_terminal_shapes_allow_only_exact_resources() -> None:
    failed = AttemptResponse(
        schema_version="SEALED_ATTEMPT_RESPONSE_V1",
        attempt_id="123e4567-e89b-42d3-a456-426614174099",
        calculation_id="sha256-" + "b" * 64,
        status="FAILED",
        has_public_financial_result=False,
        failure_code="MODEL_FIT_FAILED",
        schema_catalog={},
    )
    assert failed.schema_catalog == {}
    with pytest.raises(ValidationError):
        AttemptResponse.model_validate(failed.model_dump() | {"status": "COMPLETED"})

    report_attempt_id = "123e4567-e89b-42d3-a456-426614174098"
    response = ReportRenderResponse(
        schema_version="REPORT_RENDER_RESPONSE_V1",
        source_attempt_id="123e4567-e89b-42d3-a456-426614174099",
        report_calculation_id="sha256-" + "c" * 64,
        report_attempt_id=report_attempt_id,
        status="COMPLETED",
        failure_code=None,
        download_path=f"/api/v1/report-renders/{report_attempt_id}/content",
    )
    assert response.download_path is not None
    with pytest.raises(ValidationError):
        ReportRenderResponse.model_validate(
            response.model_dump()
            | {
                "download_path": (
                    "/api/v1/report-renders/123e4567-e89b-42d3-a456-426614174097/content"
                )
            }
        )
    with pytest.raises(ValidationError):
        ReportRenderResponse.model_validate(
            response.model_dump()
            | {"status": "PARTIAL", "download_path": None, "failure_code": "REPORT_FAILED"}
        )
