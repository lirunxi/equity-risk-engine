from dataclasses import FrozenInstanceError
from datetime import datetime
from typing import Any

import pytest

from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.market_time import parse_aware_instant
from equity_risk_engine.domain.vocabulary import (
    AttemptStatus,
    FailureCode,
    FindingCode,
    HistoricalMode,
    PortfolioMode,
)
from equity_risk_engine.persistence.contracts import SourceCellLocator, build_sealed_package
from equity_risk_engine.presentation.contracts import (
    AccessibilityState,
    CalibrationInterpretation,
    DashboardReadModel,
    DisplayAvailability,
    PresentationContractError,
    PresentationMetric,
    PresentationSection,
    PresentationSectionBlock,
    SourceCellReconciliation,
    require_permitted_claim,
)


def _time(minute: int) -> datetime:
    return parse_aware_instant(f"2026-11-27T18:{minute:02d}:00Z")


def _sealed_package(
    status: AttemptStatus = AttemptStatus.COMPLETED,
    *,
    writer_version: str = "1.0",
) -> Any:
    calculation = CalculationIdentity(
        run_type=RunType.DAILY_RISK,
        as_of_timestamp=_time(0),
        calculation_parameters={"profile": "RETAIL_ANALYTICS_V1"},
        code_source_id="SOURCE-001",
        configuration_id="CONFIG-001",
        market_snapshot_id="sha256-" + "a" * 64,
        portfolio_snapshot_id="sha256-" + "b" * 64,
    )
    attempt = AttemptRecord.create(
        calculation.calculation_id,
        "123e4567-e89b-42d3-a456-426614174020",
        _time(1),
    ).transition(AttemptStatus.RUNNING, _time(2))
    attempt = attempt.transition(status, _time(3))
    failure_code = FailureCode("MODEL_RESULT_PARTIAL") if status is AttemptStatus.PARTIAL else None
    result = FinancialResultEnvelope(
        attempt,
        {"risk": {"var_99": "123.45"}},
        failure_code=failure_code,
    )
    return build_sealed_package(
        calculation,
        attempt,
        result,
        {"results/risk-metrics.v1.json": (b'[{"metric_id":"var_99","value":"123.45"}]')},
        {"risk_metrics": writer_version},
    )


def _reconciliation(
    raw_value: str = "123.45",
    *,
    consumed_fields_understood: bool = True,
) -> SourceCellReconciliation:
    return SourceCellReconciliation(
        element_id="overview-var-99",
        source_locator=SourceCellLocator(
            source_relative_path="results/risk-metrics.v1.json",
            source_schema_name="risk_metrics",
            source_schema_version="1.0",
            source_primary_key={"metric_id": "var_99"},
            source_field="value",
        ),
        raw_value=raw_value,
        display_value="$123.45",
        format_policy_id="USD_AMOUNT_V1",
        consumed_fields_understood=consumed_fields_understood,
    )


def _metric(
    *,
    source: SourceCellReconciliation | None = None,
    availability: DisplayAvailability = DisplayAvailability.AVAILABLE,
    metric_id: str = "var_99",
    evidence_mode: object = HistoricalMode.RECONSTRUCTED_RESEARCH,
    portfolio_mode: object = PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH,
    warnings: object = (),
) -> PresentationMetric:
    return PresentationMetric(
        metric_id=metric_id,
        label="99% one-session VaR",
        availability=availability,
        raw_value=None if source is None else source.raw_value,
        display_value=None if source is None else source.display_value,
        unit="USD",
        provider_id="TIINGO_EOD_V1",
        provider_vintage_id="VINTAGE-001",
        evidence_mode=evidence_mode,
        portfolio_mode=portfolio_mode,
        model_method_version="DETERMINISTIC_FHS_2",
        horizon_sessions=1,
        source=source,
        warnings=warnings,
        fallback_code=None,
        limitation="Loss threshold, not a maximum loss.",
    )


def _blocks(metric: PresentationMetric) -> tuple[PresentationSectionBlock, ...]:
    return tuple(
        PresentationSectionBlock(section, (metric,) if index == 1 else ())
        for index, section in enumerate(PresentationSection)
    )


def test_closed_presentation_tokens_match_accepted_fixture(
    m1_009_fixture: dict[str, Any],
) -> None:
    assert [section.value for section in PresentationSection] == m1_009_fixture["sections"]
    assert [value.value for value in CalibrationInterpretation] == m1_009_fixture[
        "calibration_interpretations"
    ]
    assert [value.value for value in DisplayAvailability] == m1_009_fixture["availability"]


def test_source_cell_reconciliation_reads_exact_sealed_attempt() -> None:
    package = _sealed_package()
    reconciliation = _reconciliation()
    assert reconciliation.reconcile(package, package.attempt_id) == "123.45"

    wrong = _reconciliation("123.46")
    with pytest.raises(PresentationContractError) as captured:
        wrong.reconcile(package, package.attempt_id)
    assert captured.value.code == FailureCode("PRESENTATION_RECONCILIATION_FAILED")

    higher_minor = _sealed_package(writer_version="1.1")
    unaware = _reconciliation(consumed_fields_understood=False)
    with pytest.raises(PresentationContractError) as captured:
        unaware.reconcile(higher_minor, higher_minor.attempt_id)
    assert captured.value.code == FailureCode("PRESENTATION_RECONCILIATION_FAILED")


def test_metric_availability_and_tiingo_sector_boundary_fail_closed() -> None:
    with pytest.raises(PresentationContractError) as captured:
        _metric(source=None)
    assert captured.value.code == FailureCode("PRESENTATION_SOURCE_REQUIRED")

    sector = PresentationMetric.unavailable_sector_concentration("TIINGO_EOD_V1")
    assert sector.availability is DisplayAvailability.NOT_AVAILABLE
    assert sector.source is None
    assert sector.display_value is None
    assert sector.warnings == (FindingCode("GOVERNED_TAXONOMY_UNAVAILABLE"),)

    with pytest.raises(PresentationContractError) as captured:
        _metric(
            source=_reconciliation(),
            evidence_mode="RECONSTRUCTED_RESEARCH",
        )
    assert captured.value.code == FailureCode("PRESENTATION_FIELD_INVALID")

    with pytest.raises(PresentationContractError) as captured:
        _metric(
            source=_reconciliation(),
            warnings=(FailureCode("WRONG_WARNING_TYPE"),),
        )
    assert captured.value.code == FailureCode("PRESENTATION_WARNING_INVALID")

    with pytest.raises(PresentationContractError) as captured:
        PresentationMetric(
            metric_id="sector_concentration",
            label="Sector concentration",
            availability=DisplayAvailability.AVAILABLE,
            raw_value="0.4",
            display_value="40%",
            unit="PERCENT",
            provider_id="TIINGO_EOD_V1",
            provider_vintage_id="VINTAGE-001",
            evidence_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
            portfolio_mode=PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH,
            model_method_version=None,
            horizon_sessions=None,
            source=_reconciliation(),
            warnings=(),
            fallback_code=None,
            limitation="",
        )
    assert captured.value.code == FailureCode("SECTOR_TAXONOMY_UNAVAILABLE")


def test_read_model_requires_section_order_reconciliation_and_partial_banner() -> None:
    package = _sealed_package(AttemptStatus.PARTIAL)
    metric = _metric(source=_reconciliation())
    model = DashboardReadModel.from_sealed_attempt(package, _blocks(metric))

    assert model.source_attempt_id == package.attempt_id
    assert model.status is AttemptStatus.PARTIAL
    assert model.persistent_warnings == (FailureCode("MODEL_RESULT_PARTIAL"),)
    assert model.success_headline_allowed is False

    with pytest.raises(PresentationContractError) as captured:
        DashboardReadModel.from_sealed_attempt(package, tuple(reversed(_blocks(metric))))
    assert captured.value.code == FailureCode("PRESENTATION_SECTION_ORDER_INVALID")

    duplicate_element_sections = tuple(
        PresentationSectionBlock(
            section,
            (
                (_metric(source=_reconciliation(), metric_id="var_99"),)
                if index == 1
                else (
                    (_metric(source=_reconciliation(), metric_id="var_975"),) if index == 2 else ()
                )
            ),
        )
        for index, section in enumerate(PresentationSection)
    )
    with pytest.raises(PresentationContractError) as captured:
        DashboardReadModel.from_sealed_attempt(package, duplicate_element_sections)
    assert captured.value.code == FailureCode("PRESENTATION_SOURCE_DUPLICATE")


def test_accessibility_requires_non_color_chart_alternatives_and_error_focus() -> None:
    state = AccessibilityState(
        accessible_label="Forecast and realized-loss timeline",
        chart_table_id="backtest-timeline-table",
        chart_text_alternative="Three breaches occurred in 250 observations.",
        error_summary="Portfolio weights must total 100%.",
        focus_target_id="portfolio-error-summary",
        keyboard_reachable=True,
        color_independent=True,
        reduced_motion_supported=True,
    )
    assert state.focus_target_id == "portfolio-error-summary"

    with pytest.raises(PresentationContractError) as captured:
        AccessibilityState(
            accessible_label="Risk chart",
            chart_table_id=None,
            chart_text_alternative=None,
            error_summary=None,
            focus_target_id=None,
            keyboard_reachable=True,
            color_independent=False,
            reduced_motion_supported=True,
        )
    assert captured.value.code == FailureCode("PRESENTATION_ACCESSIBILITY_INVALID")


def test_claim_policy_rejects_claims_and_allows_explicit_limitations(
    m1_009_fixture: dict[str, Any],
) -> None:
    for claim in m1_009_fixture["prohibited_claims"]:
        with pytest.raises(PresentationContractError):
            require_permitted_claim(claim)
    for limitation in m1_009_fixture["permitted_limitations"]:
        assert require_permitted_claim(limitation) == limitation


def test_scenario_var_contribution_cannot_be_presented_and_rows_are_immutable() -> None:
    metric = PresentationMetric.unavailable_scenario_var_contribution()
    assert metric.availability is DisplayAvailability.NOT_APPLICABLE
    row: Any = metric
    with pytest.raises(FrozenInstanceError):
        row.label = "Changed"
