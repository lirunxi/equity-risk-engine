import math
from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime, timedelta

import pytest

from equity_risk_engine.domain.vocabulary import FailureCode, HistoricalMode, ResultAvailability
from equity_risk_engine.models.contracts import (
    AnalyticalRiskOutput,
    EvaluationMethod,
    EvaluationOutcomeStatus,
    FitOutcomeStatus,
    FittedModel,
    Horizon,
    MarketModel,
    ModelEvaluationRequest,
    ModelFitRequest,
    OutputDiscriminant,
    ScenarioProfile,
    StorageProfile,
)
from equity_risk_engine.models.delta_normal import (
    ESTIMATION_WINDOW_POLICY_ID,
    SHORT_HISTORY_WARNING,
    DeltaNormalModel,
)
from equity_risk_engine.risk.covariance import CholeskyStatus
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput

SHA_1 = "sha256-" + "1" * 64
SHA_2 = "sha256-" + "2" * 64
SHA_3 = "sha256-" + "3" * 64
SHA_4 = "sha256-" + "4" * 64


def _model() -> DeltaNormalModel:
    return DeltaNormalModel(code_source_id="code-source-v1")


def _fit_request(
    model: DeltaNormalModel,
    count: int,
    *,
    zero_returns: bool = False,
    forecast_session: date = date(2026, 8, 7),
) -> ModelFitRequest:
    start = date(2020, 1, 1)
    dates = tuple(start + timedelta(days=index) for index in range(count))
    matrix = (
        ((0.0, 0.0),) * count
        if zero_returns
        else tuple(
            (
                float(0.012 * math.sin(0.17 * index) + index * 1e-8),
                float(0.009 * math.cos(0.11 * index) - index * 2e-8),
            )
            for index in range(count)
        )
    )
    descriptor = model.descriptor()
    return ModelFitRequest(
        child_calculation_id=SHA_1,
        code_source_id=descriptor.code_source_id,
        numerical_execution_profile_id="numerical-v1",
        forecast_as_of=datetime(2026, 8, 7, 20, tzinfo=UTC),
        forecast_session=forecast_session,
        return_snapshot_id=SHA_2,
        source_market_snapshot_id=SHA_3,
        selected_return_dates=dates,
        ordered_risk_factor_ids=("risk-a", "risk-b"),
        return_matrix=matrix,
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        source_hashes=(SHA_4,),
        estimation_window_policy_id=ESTIMATION_WINDOW_POLICY_ID,
        data_quality_policy_id="EQUITY_RETURN_QUALITY_V1",
        model_configuration_id=descriptor.model_configuration_id,
    )


def _fitted(model: DeltaNormalModel, count: int = 750) -> FittedModel:
    outcome = model.fit(_fit_request(model, count))
    assert outcome.fitted_model is not None
    return outcome.fitted_model


def _exposure(
    fitted: FittedModel,
    *,
    factors: tuple[str, ...] | None = None,
) -> AnalyticalExposureInput:
    return AnalyticalExposureInput(
        portfolio_snapshot_id=SHA_4,
        valuation_policy_id="SYNTHETIC_ANALYTICAL_VALUATION_V1",
        currency="USD",
        current_value=1000.0,
        ordered_risk_factor_ids=(
            fitted.fit_request.ordered_risk_factor_ids if factors is None else factors
        ),
        signed_dollar_exposures=(600.0, 400.0),
        ordered_group_ids=("GROWTH", "UNKNOWN"),
    )


def _evaluation_request(
    fitted: FittedModel,
    *,
    method: EvaluationMethod = EvaluationMethod.ANALYTICAL,
    exposure: AnalyticalExposureInput | None = None,
    scenario_count: int | None = None,
    profile: ScenarioProfile | None = None,
    stream: object = None,
) -> ModelEvaluationRequest:
    return ModelEvaluationRequest(
        child_calculation_id=SHA_1,
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=method,
        horizon=Horizon.ONE_US_SESSION,
        requested_var_confidences=(0.95, 0.975, 0.99),
        requested_es_confidences=(0.975, 0.99),
        ordered_risk_factor_ids=fitted.fit_request.ordered_risk_factor_ids,
        requested_output=(
            OutputDiscriminant.ANALYTICAL_RISK
            if method is EvaluationMethod.ANALYTICAL
            else OutputDiscriminant.SCENARIO
        ),
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        requested_scenario_count=scenario_count,
        scenario_profile=profile,
        semantic_stream_identity=stream,
        analytical_exposure=exposure,
    )


@pytest.mark.parametrize(
    ("count", "expected_status", "expected_code"),
    (
        (749, FitOutcomeStatus.FIT_FAILED, "DELTA_NORMAL_HISTORY_INSUFFICIENT"),
        (750, FitOutcomeStatus.FIT_COMPLETED_WITH_WARNINGS, str(SHORT_HISTORY_WARNING)),
        (1249, FitOutcomeStatus.FIT_COMPLETED_WITH_WARNINGS, str(SHORT_HISTORY_WARNING)),
        (1250, FitOutcomeStatus.FIT_COMPLETED, None),
        (1251, FitOutcomeStatus.FIT_FAILED, "DELTA_NORMAL_HISTORY_EXCEEDS_WINDOW"),
    ),
)
def test_fit_window_boundaries_and_warning_status_mapping(
    count: int,
    expected_status: FitOutcomeStatus,
    expected_code: str | None,
) -> None:
    model = _model()
    outcome = model.fit(_fit_request(model, count))

    assert outcome.status is expected_status
    if expected_status is FitOutcomeStatus.FIT_FAILED:
        assert outcome.fitted_model is None
        assert str(outcome.findings[0].finding_code) == expected_code
    else:
        assert outcome.fitted_model is not None
        assert outcome.fitted_model.fitted_state.observation_count == count  # type: ignore[union-attr]
        assert outcome.fitted_model.fitted_state.cholesky_status is CholeskyStatus.SUCCEEDED  # type: ignore[union-attr]
        actual_code = str(outcome.findings[0].finding_code) if outcome.findings else None
        assert actual_code == expected_code


def test_fit_covariance_and_lineage_failures_are_typed_outcomes() -> None:
    model = _model()
    degenerate = model.fit(_fit_request(model, 750, zero_returns=True))
    assert degenerate.status is FitOutcomeStatus.FIT_FAILED
    assert degenerate.fitted_model is None
    assert str(degenerate.findings[0].finding_code) == "RISK_COVARIANCE_DIAGONAL_NONPOSITIVE"

    changed_model = DeltaNormalModel(code_source_id="code-source-v2")
    mismatch = changed_model.fit(_fit_request(model, 750))
    assert mismatch.status is FitOutcomeStatus.FIT_FAILED
    assert str(mismatch.findings[0].finding_code) == "MODEL_FIT_LINEAGE_MISMATCH"


def test_fit_rejects_every_return_after_the_forecast_session() -> None:
    model = _model()
    outcome = model.fit(
        _fit_request(
            model,
            750,
            forecast_session=date(2021, 1, 1),
        )
    )

    assert outcome.status is FitOutcomeStatus.FIT_FAILED
    assert outcome.fitted_model is None
    assert str(outcome.findings[0].finding_code) == "DELTA_NORMAL_RETURN_LOOKAHEAD_DETECTED"
    assert outcome.findings[0].context.canonical_payload()["field"] == ("selected_return_dates")


def test_analytical_evaluation_success_retains_risk_lineage_and_unavailability() -> None:
    model = _model()
    fitted = _fitted(model)
    exposure = _exposure(fitted)
    outcome = model.evaluate(
        fitted,
        _evaluation_request(fitted, exposure=exposure),
        None,
    )

    assert outcome.status is EvaluationOutcomeStatus.EVALUATION_COMPLETED
    assert type(outcome.output) is AnalyticalRiskOutput
    output = outcome.output
    assert output.exposure_input_hash == exposure.exposure_vector_hash
    assert output.fitted_model_id == fitted.fitted_model_id
    assert output.scenario_availability.state is ResultAvailability.NOT_APPLICABLE
    assert str(output.scenario_availability.reason_code) == "ANALYTICAL_METHOD_HAS_NO_SCENARIOS"
    payload = output.analytical_payload.canonical_payload()
    assert payload["model_id"] == model.descriptor().model_id
    assert payload["fitted_model_id"] == fitted.fitted_model_id
    assert payload["exposure_vector_hash"] == exposure.exposure_vector_hash
    assert payload["scenario_availability"] == {
        "reason_code": "ANALYTICAL_METHOD_HAS_NO_SCENARIOS",
        "state": "NOT_APPLICABLE",
    }
    assert payload["random_stream_availability"] == {
        "reason_code": "ANALYTICAL_METHOD_HAS_NO_RANDOM_STREAM",
        "state": "NOT_APPLICABLE",
    }
    assert payload["empirical_tail_availability"] == {
        "reason_code": "ANALYTICAL_METHOD_HAS_NO_EMPIRICAL_TAIL",
        "state": "NOT_APPLICABLE",
    }


def test_analytical_rejects_random_stream_and_exact_exposure_factor_mismatch() -> None:
    model = _model()
    fitted = _fitted(model)
    request = _evaluation_request(fitted, exposure=_exposure(fitted))
    random_failure = model.evaluate(fitted, request, object())
    assert random_failure.status is EvaluationOutcomeStatus.EVALUATION_FAILED
    assert str(random_failure.findings[0].finding_code) == "MODEL_EVALUATION_FIELD_INAPPLICABLE"

    wrong_exposure = _exposure(fitted, factors=("risk-b", "risk-a"))
    mismatch = model.evaluate(
        fitted,
        _evaluation_request(fitted, exposure=wrong_exposure),
        None,
    )
    assert mismatch.status is EvaluationOutcomeStatus.EVALUATION_FAILED
    assert str(mismatch.findings[0].finding_code) == "MODEL_EVALUATION_LINEAGE_MISMATCH"


def test_five_operation_protocol_diagnostics_and_forbidden_domain_boundaries() -> None:
    model = _model()
    fitted = _fitted(model)
    assert isinstance(model, MarketModel)
    assert model.capabilities() == model.descriptor().supported_evaluation_capabilities
    diagnostics = model.diagnostics(fitted)
    assert diagnostics.payload.canonical_payload()["fitted_model_id"] == fitted.fitted_model_id

    with pytest.raises(FrozenInstanceError):
        fitted.fitted_model_id = "changed"  # type: ignore[misc]
    for record in (model, fitted, fitted.fitted_state):
        for forbidden in (
            "marks",
            "positions",
            "quantities",
            "scenario_pnl",
            "portfolio_pnl",
            "persistence",
            "report",
            "provider",
        ):
            assert not hasattr(record, forbidden)


def test_invalid_analytical_request_type_is_rejected_before_risk() -> None:
    model = _model()
    fitted = _fitted(model)
    request = _evaluation_request(fitted, exposure=None)
    outcome = model.evaluate(fitted, request, None)
    assert outcome.status is EvaluationOutcomeStatus.EVALUATION_FAILED
    assert outcome.output is None
    assert str(outcome.findings[0].finding_code) == "MODEL_EVALUATION_EXPOSURE_REQUIRED"
    assert outcome.findings[0].context.canonical_payload()["field"] == "analytical_exposure"
    assert FailureCode("MODEL_EVALUATION_EXPOSURE_REQUIRED").value == (
        str(outcome.findings[0].finding_code)
    )
