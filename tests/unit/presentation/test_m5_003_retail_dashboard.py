"""Focused M5-003 immutable six-section dashboard projection evidence."""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from equity_risk_engine.api.schemas import DashboardResponse
from equity_risk_engine.domain.canonical import canonical_json_bytes
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.persistence.contracts import SourceCellLocator, read_source_cell
from equity_risk_engine.persistence.retail_results import (
    RETAIL_ARTIFACT_PATHS,
    extract_retail_m4_display_evidence,
    validate_retail_result_package,
)
from equity_risk_engine.presentation.retail_dashboard import (
    RetailDashboardProjectionError,
    project_retail_dashboard,
)
from tests.unit.persistence.test_m5_001_retail_results import (
    _extended_package,
    _resign,
    _retail_payloads,
)


def _all_values(node: object) -> list[dict[str, Any]]:
    values: list[dict[str, Any]] = []
    if type(node) is dict:
        mapping = cast(dict[str, object], node)
        if "availability" in mapping and "raw_value" in mapping and "source" in mapping:
            values.append(cast(dict[str, Any], mapping))
        for value in mapping.values():
            values.extend(_all_values(value))
    elif type(node) is list:
        for value in cast(list[object], node):
            values.extend(_all_values(value))
    return values


def _locator(payload: dict[str, Any]) -> SourceCellLocator:
    return SourceCellLocator(
        source_relative_path=payload["source_relative_path"],
        source_schema_name=payload["source_schema_name"],
        source_schema_version=payload["source_schema_version"],
        source_primary_key=payload["source_primary_key"],
        source_field=payload["source_field"],
    )


def test_partial_projection_is_deterministic_complete_and_every_value_reconciles() -> None:
    package = _extended_package()
    first = project_retail_dashboard(package)
    second = project_retail_dashboard(package)

    assert first == second
    assert first.schema_version == "DASHBOARD_RESPONSE_V1"
    assert first.source_attempt_id == package.attempt_id
    assert first.status == "PARTIAL"
    assert first.success_headline_allowed is False
    assert first.persistent_warning_codes == ["TEN_SESSION_REQUIRED_PAIR_INCOMPLETE"]
    assert [section.section_id for section in first.sections] == [
        "PORTFOLIO_BUILDER",
        "ANALYSIS_OVERVIEW",
        "RISK_AND_MODEL_COMPARISON",
        "RISK_DRIVERS",
        "BACKTESTING",
        "DATA_METHODOLOGY_AND_LINEAGE",
    ]
    assert first.sections[4].availability == "NOT_AVAILABLE"
    assert first.sections[4].reason_code == "BACKTEST_EVIDENCE_NOT_YET_AVAILABLE"
    assert first.sections[4].metrics == []
    assert first.header.portfolio_amount.display_value == "$100,000.00"
    assert first.header.method_model_version.availability == "NOT_AVAILABLE"
    assert first.sections[3].correlation_matrices[0].values == [[1.0, 0.25], [0.25, 1.0]]

    payload = first.model_dump(mode="json")
    assert hashlib.sha256(canonical_json_bytes(payload)).hexdigest() == (
        "f01c254f1c8caa991fa7ddaf81d87aaee3441846db76642e2a023a3b78d67f70"
    )
    for value in _all_values(payload):
        if value["availability"] == "AVAILABLE":
            locator = _locator(cast(dict[str, Any], value["source"]))
            observed = read_source_cell(
                package,
                locator,
                expected_attempt_id=package.attempt_id,
                consumed_fields_understood=True,
            )
            assert type(observed) is type(value["raw_value"])
            assert observed == value["raw_value"]
        else:
            assert value["raw_value"] is None
            assert value["display_value"] is None
            assert value["source"] is None
            assert value["reason_code"] is not None


def test_projection_warning_union_and_complete_headline_policy_are_closed() -> None:
    package = _extended_package()
    payloads = _retail_payloads(package)
    context = cast(dict[str, Any], payloads["retail-result-context"])
    context["warning_codes"] = ["DATA_WINDOW_SHORT"]
    context["fallback_codes"] = ["STALE_CACHE_WITH_CONSENT"]
    amended = _resign(
        package,
        {
            RETAIL_ARTIFACT_PATHS["retail-result-context"]: canonical_json_bytes(context),
        },
    )
    response = project_retail_dashboard(amended)
    assert response.persistent_warning_codes == [
        "DATA_WINDOW_SHORT",
        "STALE_CACHE_WITH_CONSENT",
        "TEN_SESSION_REQUIRED_PAIR_INCOMPLETE",
    ]
    assert response.success_headline_allowed is False


def test_direct_m4_display_extractor_returns_exact_risk_cells_and_no_fake_tail() -> None:
    extension = validate_retail_result_package(_extended_package())
    cells, episodes = extract_retail_m4_display_evidence(extension)

    assert episodes == ()
    assert {(cell.field, cell.confidence) for cell in cells} == {
        ("public_var", 0.95),
        ("public_var", 0.975),
        ("public_var", 0.99),
        ("public_es", 0.975),
        ("public_es", 0.99),
    }
    for cell in cells:
        assert (
            read_source_cell(
                extension.package,
                cell.source_locator,
                expected_attempt_id=extension.package.attempt_id,
                consumed_fields_understood=True,
            )
            == cell.value
        )


def test_projection_rejects_incompatible_legacy_and_tampered_sources() -> None:
    extension = _extended_package()
    files = {artifact.relative_path: artifact.content for artifact in extension.files}
    analytics = json.loads(files[RETAIL_ARTIFACT_PATHS["retail-analytics"]])
    target = next(row for row in analytics if row["metric_id"] == "annualized_portfolio_volatility")
    target["raw_value"] = 99.0
    forged = _resign(
        extension,
        {RETAIL_ARTIFACT_PATHS["retail-analytics"]: canonical_json_bytes(analytics)},
    )
    with pytest.raises(RetailDashboardProjectionError) as tampered:
        project_retail_dashboard(forged)
    assert tampered.value.code == FailureCode("PRESENTATION_ATTEMPT_UNAVAILABLE")

    from tests.unit.persistence.test_m5_001_retail_results import _m4_package

    with pytest.raises(RetailDashboardProjectionError) as legacy:
        project_retail_dashboard(_m4_package())
    assert legacy.value.code == FailureCode("PRESENTATION_ATTEMPT_UNAVAILABLE")

    context = cast(dict[str, Any], _retail_payloads(extension)["retail-result-context"])
    context["headline_target_session"] = "2026-08-14"
    mismatched = _resign(
        extension,
        {
            RETAIL_ARTIFACT_PATHS["retail-result-context"]: canonical_json_bytes(context),
        },
    )
    with pytest.raises(RetailDashboardProjectionError):
        project_retail_dashboard(mismatched)


def test_projection_has_no_financial_math_network_or_prohibited_copy() -> None:
    source_path = (
        Path(__file__).resolve().parents[3]
        / "src/equity_risk_engine/presentation/retail_dashboard.py"
    )
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imports = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert not any(
        name.startswith(("socket", "requests", "httpx", "urllib", "equity_risk_engine.risk"))
        for name in imports
    )
    for forbidden in (
        "numpy",
        "scipy",
        "math.",
        "quantile",
        "covariance",
        "variance(",
        "math.fsum",
        "math.sqrt",
        "consensus var",
        "best model",
        "you should",
    ):
        assert forbidden not in source.lower()
    response = project_retail_dashboard(_extended_package())
    serialized = json.dumps(response.model_dump(mode="json"), sort_keys=True).lower()
    for prohibited in ("safe", "proven", "recommendation", "you should"):
        assert prohibited not in serialized


def test_public_dashboard_revalidation_rejects_duplicate_or_missing_blocks() -> None:
    response = project_retail_dashboard(_extended_package())
    payload = response.model_dump(mode="json")
    comparison = payload["sections"][2]
    comparison["tables"].append(comparison["tables"][0])
    with pytest.raises(ValidationError):
        DashboardResponse.model_validate(payload)

    payload = response.model_dump(mode="json")
    payload["sections"][0]["tables"] = []
    with pytest.raises(ValidationError):
        DashboardResponse.model_validate(payload)
