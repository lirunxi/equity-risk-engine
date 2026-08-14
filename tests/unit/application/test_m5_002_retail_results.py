"""Focused M5-002 application mapping and layer-boundary evidence."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast

import pytest

from equity_risk_engine.application.retail_results import (
    RetailResultBuildError,
    RetailResultContextInput,
    _analytics_payload,
    _context_payload,
    _correlation_payload,
    _holding_payload,
    _target_sessions,
    calculate_and_seal_retail_results,
)
from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.models.contracts import (
    ONE_SESSION_ES_CONFIDENCES,
    ONE_SESSION_VAR_CONFIDENCES,
    EvaluationMethod,
    EvaluationOutcomeStatus,
    FitOutcomeStatus,
    Horizon,
    ModelEvaluationRequest,
    OutputDiscriminant,
    StorageProfile,
)
from equity_risk_engine.models.delta_normal import DeltaNormalModel
from equity_risk_engine.models.fit_lineage import assemble_model_fit_request
from equity_risk_engine.persistence.advanced_risk_artifacts import (
    build_advanced_risk_sealed_package,
)
from equity_risk_engine.persistence.retail_results import (
    RETAIL_METRIC_IDS,
    RetailM4ContributionEvidence,
    RetailM4RiskCellEvidence,
    RetailM4SourceEvidence,
    extract_retail_m4_source_evidence,
)
from equity_risk_engine.risk.retail_analytics import (
    RetailContributionInput,
    RetailRiskCellInput,
    calculate_retail_analytics,
)
from equity_risk_engine.testing.m4_reference_artifacts import (
    _analytical_evaluation_artifact,
    _fit_artifact,
)
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput
from tests.unit.persistence.test_m5_001_retail_results import _m4_package
from tests.unit.risk.test_m5_002_retail_analytics import _history, _panel, _portfolio


def _source_evidence() -> RetailM4SourceEvidence:
    source = _m4_package()
    base = extract_retail_m4_source_evidence(source)
    cell = RetailM4RiskCellEvidence(
        method="DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
        horizon="TEN_US_SESSIONS",
        measure="ES",
        confidence=0.975,
        public_value=100.0,
        source_id="sha256-" + "6" * 64,
    )
    return replace(
        base,
        algorithm_versions=(("EVALUATE_V1", "1.0.0"), ("FIT_V1", "1.0.0")),
        ordered_risk_factor_ids=("FACTOR-A", "FACTOR-B"),
        risk_cells=(cell,),
        headline_contributions=(
            RetailM4ContributionEvidence("FACTOR-A", 60.0, "sha256-" + "8" * 64),
            RetailM4ContributionEvidence("FACTOR-B", 40.0, "sha256-" + "9" * 64),
        ),
        block_count=1_241,
        scenario_count=1_241,
    )


def _context_input() -> RetailResultContextInput:
    return RetailResultContextInput(
        benchmark_provider_vintage_id="tiingo-vintage-2026-07-10",
        benchmark_resolution_id="openfigi-tiingo-spy-v1",
        capability_states=(("RETAIL_ANALYTICS", "AVAILABLE", None),),
        exclusion_codes=("NO_FEES", "NO_INTRADAY_MOVES"),
        fallback_codes=(),
        freshness_state="FRESH_PROVIDER",
        limitation_codes=("STATIC_TARGET_WEIGHT_RESEARCH",),
        provider_vintage_id="tiingo-vintage-2026-07-10",
        warning_codes=(),
    )


def test_payload_mapping_is_deterministic_complete_and_copies_risk_owned_values() -> None:
    rows = tuple(
        (
            0.002 if index % 2 == 0 else -0.001,
            0.0015 if index % 3 == 0 else (-0.001 if index % 3 == 1 else 0.0005),
        )
        for index in range(750)
    )
    benchmark = tuple((0.003 if index % 2 == 0 else -0.002,) for index in range(750))
    portfolio = _portfolio()
    panel = _panel(rows, benchmark)
    evidence = _source_evidence()
    result = calculate_retail_analytics(
        portfolio=portfolio,
        returns=panel,
        ordered_risk_factor_ids=evidence.ordered_risk_factor_ids,
        risk_cells=tuple(
            RetailRiskCellInput(
                method=row.method,
                horizon=row.horizon,
                measure=row.measure,
                confidence=row.confidence,
                public_value=row.public_value,
                source_id=row.source_id,
            )
            for row in evidence.risk_cells
        ),
        headline_contributions=tuple(
            RetailContributionInput(
                row.risk_factor_id,
                row.signed_loss_contribution,
                row.source_id,
            )
            for row in evidence.headline_contributions
        ),
    )
    context = _context_payload(
        evidence=evidence,
        portfolio=portfolio,
        returns=panel,
        context_input=_context_input(),
    )
    analytics = _analytics_payload(result, context=context)
    holdings = _holding_payload(result, context=context, portfolio=portfolio)
    correlations = _correlation_payload(result, context=context)

    assert context == _context_payload(
        evidence=evidence,
        portfolio=portfolio,
        returns=panel,
        context_input=_context_input(),
    )
    assert context["ordered_security_ids"] == ["SECURITY-A", "SECURITY-B"]
    assert context["ordered_risk_factor_ids"] == ["FACTOR-A", "FACTOR-B"]
    assert context["portfolio_snapshot_id"] == portfolio.portfolio_snapshot_id
    assert context["return_snapshot_id"] == panel.holding_return_snapshot_id
    assert context["benchmark"] == {
        "composite_figi": "BBG000BDTBL9",
        "market_snapshot_id": panel.benchmark_source_market_snapshot_id,
        "policy_id": "BROAD_US_EQUITY_BENCHMARK_V1",
        "provider_symbol": "SPY",
        "provider_vintage_id": "tiingo-vintage-2026-07-10",
        "resolution_id": "openfigi-tiingo-spy-v1",
        "return_snapshot_id": panel.benchmark_return_snapshot_id,
        "security_id": "OPENFIGI:BBG000BDTBL9",
    }
    assert tuple(row["metric_id"] for row in analytics) == RETAIL_METRIC_IDS
    by_metric = {cast(str, row["metric_id"]): row for row in analytics}
    risk_row = by_metric[
        "risk_fraction.deterministic_recursive_filtered_historical_10d.ten_sessions.es_975"
    ]
    assert risk_row["raw_value"] == 0.1
    sources = cast(list[dict[str, str]], risk_row["source_inputs"])
    assert sources[0]["source_role"] == "M4_RISK_CELL"
    amount_source = sources[1]
    assert amount_source["source_role"] == "PORTFOLIO_AMOUNT"
    assert amount_source["source_id"].startswith("sha256-")
    assert [row["headline_es_contribution_usd"] for row in holdings] == [60.0, 40.0]
    assert [row["headline_es_contribution_fraction"] for row in holdings] == [0.6, 0.4]
    assert [row["headline_driver_rank"] for row in holdings] == [1, 2]
    assert len(correlations) == 4
    assert correlations[0]["correlation"] == 1.0
    assert correlations[1]["correlation"] == correlations[2]["correlation"]
    assert correlations[-1]["correlation"] == 1.0
    assert {row["observation_count"] for row in correlations} == {252}


def test_context_contract_rejects_unsorted_codes_and_inconsistent_capability_state() -> None:
    with pytest.raises(RetailResultBuildError) as codes:
        RetailResultContextInput(
            benchmark_provider_vintage_id="vintage",
            benchmark_resolution_id="resolution",
            capability_states=(("RETAIL_ANALYTICS", "AVAILABLE", None),),
            exclusion_codes=("Z_CODE", "A_CODE"),
            freshness_state="FRESH_PROVIDER",
            provider_vintage_id="vintage",
        )
    assert codes.value.code == FailureCode("RETAIL_RESULT_CONTEXT_INPUT_INVALID")

    with pytest.raises(RetailResultBuildError) as capability:
        RetailResultContextInput(
            benchmark_provider_vintage_id="vintage",
            benchmark_resolution_id="resolution",
            capability_states=(("RETAIL_ANALYTICS", "AVAILABLE", "FORGED_REASON"),),
            freshness_state="FRESH_PROVIDER",
            provider_vintage_id="vintage",
        )
    assert capability.value.code == FailureCode("RETAIL_RESULT_CONTEXT_INPUT_INVALID")


def _coherent_analytical_source() -> tuple[object, object, object]:
    rows = tuple(
        (
            0.002 if index % 2 == 0 else -0.001,
            0.0015 if index % 3 == 0 else (-0.001 if index % 3 == 1 else 0.0005),
        )
        for index in range(750)
    )
    benchmark = tuple((0.003 if index % 2 == 0 else -0.002,) for index in range(750))
    portfolio = _portfolio()
    holding_history = _history(("SECURITY-A", "SECURITY-B"), rows)
    benchmark_history = _history(("OPENFIGI:BBG000BDTBL9",), benchmark)
    panel = __import__(
        "equity_risk_engine.risk.retail_analytics", fromlist=["RetailReturnPanel"]
    ).RetailReturnPanel(holding_history, benchmark_history)
    model = DeltaNormalModel(code_source_id="m5-coherent-source-v1")
    descriptor = model.descriptor()
    provisional = CalculationIdentity(
        run_type=RunType.DAILY_RISK,
        as_of_timestamp=holding_history.market_data_cutoff,
        calculation_parameters={"storage_profile": "FULL_DAILY_RISK"},
        code_source_id=descriptor.code_source_id,
        configuration_id="sha256-" + "a" * 64,
        market_snapshot_id=holding_history.source_market_snapshot_id,
        portfolio_snapshot_id=portfolio.portfolio_snapshot_id,
    )
    request = assemble_model_fit_request(
        holding_history,
        descriptor,
        child_calculation_id=provisional.calculation_id,
        numerical_execution_profile_id="numpy-scipy-binary64-qualified-v1",
        source_hashes=("sha256-" + "b" * 64,),
        forecast_as_of=holding_history.market_data_cutoff,
        forecast_session=holding_history.market_data_cutoff.date(),
        estimation_window_policy_id="LATEST_1250_MINIMUM_750_V1",
        data_quality_policy_id="EQUITY_RETURN_QUALITY_V1",
    )
    fit_outcome = model.fit(request)
    assert fit_outcome.status is FitOutcomeStatus.FIT_COMPLETED_WITH_WARNINGS
    assert fit_outcome.fitted_model is not None
    fitted = fit_outcome.fitted_model
    evaluation_request = ModelEvaluationRequest(
        child_calculation_id=provisional.calculation_id,
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=EvaluationMethod.ANALYTICAL,
        horizon=Horizon.ONE_US_SESSION,
        requested_var_confidences=ONE_SESSION_VAR_CONFIDENCES,
        requested_es_confidences=ONE_SESSION_ES_CONFIDENCES,
        ordered_risk_factor_ids=fitted.fit_request.ordered_risk_factor_ids,
        requested_output=OutputDiscriminant.ANALYTICAL_RISK,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        analytical_exposure=AnalyticalExposureInput(
            portfolio_snapshot_id=portfolio.portfolio_snapshot_id,
            valuation_policy_id="RETAIL_VALUATION_ORIGIN_V1",
            currency="USD",
            current_value=1000.0,
            ordered_risk_factor_ids=fitted.fit_request.ordered_risk_factor_ids,
            signed_dollar_exposures=(600.0, 400.0),
        ),
    )
    outcome = model.evaluate(fitted, evaluation_request, None)
    assert outcome.status is EvaluationOutcomeStatus.EVALUATION_COMPLETED
    target_sessions = _target_sessions(holding_history.market_data_cutoff.date())
    model_inventory = [
        {
            "fit_algorithm_id": descriptor.fit_algorithm_id,
            "model_configuration_id": descriptor.model_configuration_id,
            "model_id": descriptor.model_id,
            "model_semantic_version": descriptor.model_semantic_version,
            "registered_model_slug": descriptor.registered_model_slug,
        }
    ]
    evaluation_inventory = [
        {
            "evaluation_algorithm_id": "ANALYTICAL_DELTA_NORMAL_V1",
            "evaluation_method": "ANALYTICAL",
            "horizon": "ONE_US_SESSION",
            "model_id": descriptor.model_id,
        }
    ]
    parameters = {
        "as_of_session": holding_history.market_data_cutoff.date().isoformat(),
        "benchmark_market_snapshot_id": benchmark_history.source_market_snapshot_id,
        "benchmark_policy_id": "BROAD_US_EQUITY_BENCHMARK_V1",
        "benchmark_provider_vintage_id": "tiingo-vintage-2026-07-10",
        "benchmark_resolution_id": "openfigi-tiingo-spy-v1",
        "benchmark_return_snapshot_id": benchmark_history.return_snapshot_id,
        "benchmark_security_id": "OPENFIGI:BBG000BDTBL9",
        "calendar_id": "US_EQUITIES",
        "calendar_version": __import__(
            "equity_risk_engine.domain.market_time", fromlist=["US_EQUITIES_CALENDAR_VERSION"]
        ).US_EQUITIES_CALENDAR_VERSION,
        "evaluation_inventory": evaluation_inventory,
        "forecast_issue_time": holding_history.forecast_issued_at,
        "freshness_state": "FRESH_PROVIDER",
        "historical_mode": holding_history.historical_mode.value,
        "history_origin": holding_history.history_origin.value,
        "market_data_cutoff": holding_history.market_data_cutoff,
        "model_inventory": model_inventory,
        "ordered_risk_factor_ids": list(holding_history.ordered_security_ids),
        "portfolio_amount": 1000.0,
        "portfolio_mode": "STATIC_TARGET_WEIGHT_RESEARCH",
        "provider_id": "TIINGO_EOD_V1",
        "provider_policy_id": "TIINGO_EOD_V1",
        "provider_vintage_id": "tiingo-vintage-2026-07-10",
        "retail_analytics_policy_id": "RETAIL_ANALYTICS_V1",
        "retail_display_policy_id": "RETAIL_DISPLAY_POLICY_V1",
        "return_snapshot_id": holding_history.return_snapshot_id,
        "storage_profile": "FULL_DAILY_RISK",
        "target_sessions": target_sessions,
        "target_session_policy_id": "XNYS_NEXT_SESSION_HORIZONS_V1",
    }
    calculation = CalculationIdentity(
        run_type=RunType.DAILY_RISK,
        as_of_timestamp=holding_history.market_data_cutoff,
        calculation_parameters=parameters,
        code_source_id=descriptor.code_source_id,
        configuration_id="sha256-" + "a" * 64,
        market_snapshot_id=holding_history.source_market_snapshot_id,
        portfolio_snapshot_id=portfolio.portfolio_snapshot_id,
    )
    # Rebind only the calculation-dependent fit/evaluation identities through the
    # public model contracts so the sealed source is internally coherent.
    request = assemble_model_fit_request(
        holding_history,
        descriptor,
        child_calculation_id=calculation.calculation_id,
        numerical_execution_profile_id="numpy-scipy-binary64-qualified-v1",
        source_hashes=("sha256-" + "b" * 64,),
        forecast_as_of=holding_history.market_data_cutoff,
        forecast_session=holding_history.market_data_cutoff.date(),
        estimation_window_policy_id="LATEST_1250_MINIMUM_750_V1",
        data_quality_policy_id="EQUITY_RETURN_QUALITY_V1",
    )
    fit_outcome = model.fit(request)
    assert fit_outcome.fitted_model is not None
    fitted = fit_outcome.fitted_model
    outcome = model.evaluate(
        fitted,
        ModelEvaluationRequest(
            child_calculation_id=calculation.calculation_id,
            fitted_model_id=fitted.fitted_model_id,
            evaluation_method=EvaluationMethod.ANALYTICAL,
            horizon=Horizon.ONE_US_SESSION,
            requested_var_confidences=ONE_SESSION_VAR_CONFIDENCES,
            requested_es_confidences=ONE_SESSION_ES_CONFIDENCES,
            ordered_risk_factor_ids=fitted.fit_request.ordered_risk_factor_ids,
            requested_output=OutputDiscriminant.ANALYTICAL_RISK,
            storage_profile=StorageProfile.FULL_DAILY_RISK,
            analytical_exposure=AnalyticalExposureInput(
                portfolio_snapshot_id=portfolio.portfolio_snapshot_id,
                valuation_policy_id="RETAIL_VALUATION_ORIGIN_V1",
                currency="USD",
                current_value=1000.0,
                ordered_risk_factor_ids=fitted.fit_request.ordered_risk_factor_ids,
                signed_dollar_exposures=(600.0, 400.0),
            ),
        ),
        None,
    )
    assert outcome.output is not None
    attempt = AttemptRecord.create(
        calculation.calculation_id,
        "123e4567-e89b-42d3-a456-426614174111",
        datetime(2026, 7, 11, 1, 0, tzinfo=UTC),
    ).transition(AttemptStatus.RUNNING, datetime(2026, 7, 11, 1, 0, 1, tzinfo=UTC))
    attempt = attempt.transition(
        AttemptStatus.PARTIAL,
        datetime(2026, 7, 11, 1, 0, 2, tzinfo=UTC),
    )
    fixture = SimpleNamespace(
        calculation_id=calculation.calculation_id,
        analytical_exposure=cast(Any, outcome.output).analytical_payload,
    )
    fixture.analytical_exposure = cast(Any, evaluation_request).analytical_exposure
    fit_artifact = _fit_artifact(
        fitted=fitted,
        calculation_id=calculation.calculation_id,
        attempt_id=attempt.attempt_id,
    )
    evaluation = _analytical_evaluation_artifact(
        fixture=cast(Any, fixture),
        fitted=fitted,
        outcome=outcome,
        attempt_id=attempt.attempt_id,
        fit_tables=fit_artifact.tables,
    )
    source = build_advanced_risk_sealed_package(
        calculation=calculation,
        attempt=attempt,
        result_envelope=FinancialResultEnvelope(
            attempt,
            {"result": "partial"},
            failure_code=FailureCode("TEN_SESSION_REQUIRED_PAIR_INCOMPLETE"),
        ),
        fits=(fit_artifact,),
        evaluations=(evaluation,),
    )
    return source, portfolio, panel


def test_top_level_orchestration_seals_one_coherent_partial_source_end_to_end() -> None:
    source, portfolio, panel = _coherent_analytical_source()
    first = calculate_and_seal_retail_results(
        source_m4_package=source,
        portfolio=portfolio,
        returns=panel,
        context_input=_context_input(),
    )
    second = calculate_and_seal_retail_results(
        source_m4_package=source,
        portfolio=portfolio,
        returns=panel,
        context_input=_context_input(),
    )
    assert first.package == second.package
    assert first.context["status"] == "PARTIAL"
    assert len(first.analytics) == 89
    assert len(first.holdings) == 2
    assert len(first.correlations) == 4


def test_application_mapper_contains_no_financial_formula_or_direct_artifact_math() -> None:
    source = (
        __import__("pathlib").Path(__file__).resolve().parents[3]
        / "src/equity_risk_engine/application/retail_results.py"
    ).read_text(encoding="utf-8")
    for forbidden in (
        "math.sqrt",
        "math.fsum",
        "np.",
        "numpy",
        "scipy",
        "quantile",
        "covariance",
        "variance(",
        "max(values)",
        "min(values)",
    ):
        assert forbidden not in source
    assert "calculate_retail_analytics(" in source
    assert "build_retail_result_sealed_package(" in source
