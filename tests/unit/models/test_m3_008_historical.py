"""M3-008 plain Historical Simulation model and enumeration boundary."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta

import pytest

from equity_risk_engine.domain.vocabulary import HistoricalMode, ResultAvailability
from equity_risk_engine.models.contracts import (
    EvaluationMethod,
    EvaluationOutcomeStatus,
    FitOutcomeStatus,
    Horizon,
    MarketModel,
    ModelEvaluationRequest,
    ModelFitRequest,
    OutputDiscriminant,
    ScenarioModelOutput,
    ScenarioProfile,
    StorageProfile,
)
from equity_risk_engine.models.historical import (
    ESTIMATION_WINDOW_POLICY_ID,
    SHORT_HISTORY_WARNING,
    HistoricalSimulationModel,
)
from equity_risk_engine.simulation.historical import (
    enumerate_historical_return_scenarios,
    historical_scenario_id,
)

SHA_1 = "sha256-" + "1" * 64
SHA_2 = "sha256-" + "2" * 64
SHA_3 = "sha256-" + "3" * 64
SHA_4 = "sha256-" + "4" * 64


def _model() -> HistoricalSimulationModel:
    return HistoricalSimulationModel(code_source_id="code-source-v1")


def _fit_request(
    model: HistoricalSimulationModel,
    count: int,
    *,
    forecast_session: date = date(2026, 8, 7),
    policy_id: str = ESTIMATION_WINDOW_POLICY_ID,
) -> ModelFitRequest:
    start = date(2020, 1, 1)
    dates = tuple(start + timedelta(days=index) for index in range(count))
    return ModelFitRequest(
        child_calculation_id=SHA_1,
        code_source_id=model.descriptor().code_source_id,
        numerical_execution_profile_id="numerical-v1",
        forecast_as_of=datetime(2026, 8, 7, 20, tzinfo=UTC),
        forecast_session=forecast_session,
        return_snapshot_id=SHA_2,
        source_market_snapshot_id=SHA_3,
        selected_return_dates=dates,
        ordered_risk_factor_ids=("risk-a", "risk-b"),
        return_matrix=tuple(
            (
                float(0.01 * math.sin(index / 13.0)),
                float(0.02 * math.cos(index / 17.0)),
            )
            for index in range(count)
        ),
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        source_hashes=(SHA_4,),
        estimation_window_policy_id=policy_id,
        data_quality_policy_id="EQUITY_RETURN_QUALITY_V1",
        model_configuration_id=model.descriptor().model_configuration_id,
    )


def _evaluation_request(
    fitted_id: str,
    *,
    factors: tuple[str, ...] = ("risk-a", "risk-b"),
    count: int | None = None,
    profile: ScenarioProfile | None = None,
    stream: object = None,
) -> ModelEvaluationRequest:
    return ModelEvaluationRequest(
        child_calculation_id=SHA_1,
        fitted_model_id=fitted_id,
        evaluation_method=EvaluationMethod.EMPIRICAL_HISTORICAL,
        horizon=Horizon.ONE_US_SESSION,
        requested_var_confidences=(0.95, 0.975, 0.99),
        requested_es_confidences=(0.975, 0.99),
        ordered_risk_factor_ids=factors,
        requested_output=OutputDiscriminant.SCENARIO,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        requested_scenario_count=count,
        scenario_profile=profile,
        semantic_stream_identity=stream,
    )


@pytest.mark.parametrize(
    ("count", "status", "code"),
    (
        (749, FitOutcomeStatus.FIT_FAILED, "HISTORICAL_HISTORY_INSUFFICIENT"),
        (750, FitOutcomeStatus.FIT_COMPLETED_WITH_WARNINGS, str(SHORT_HISTORY_WARNING)),
        (1249, FitOutcomeStatus.FIT_COMPLETED_WITH_WARNINGS, str(SHORT_HISTORY_WARNING)),
        (1250, FitOutcomeStatus.FIT_COMPLETED, None),
        (1251, FitOutcomeStatus.FIT_FAILED, "HISTORICAL_HISTORY_EXCEEDS_WINDOW"),
    ),
)
def test_historical_fit_window_boundaries(
    count: int, status: FitOutcomeStatus, code: str | None
) -> None:
    outcome = _model().fit(_fit_request(_model(), count))
    assert outcome.status is status
    assert (None if not outcome.findings else str(outcome.findings[0].finding_code)) == code
    if outcome.fitted_model is not None:
        state = outcome.fitted_model.fitted_state
        assert state.observed_scenario_count == count  # type: ignore[union-attr]
        assert not hasattr(state, "return_matrix")


def test_fit_rejects_policy_lineage_and_lookahead() -> None:
    model = _model()
    bad_policy = model.fit(_fit_request(model, 750, policy_id="OTHER_POLICY"))
    assert str(bad_policy.findings[0].finding_code) == (
        "HISTORICAL_ESTIMATION_WINDOW_POLICY_INVALID"
    )

    request = _fit_request(model, 750, forecast_session=date(2021, 1, 1))
    lookahead = model.fit(request)
    assert str(lookahead.findings[0].finding_code) == "HISTORICAL_RETURN_LOOKAHEAD_DETECTED"

    other = HistoricalSimulationModel(code_source_id="other-code")
    mismatch = other.fit(_fit_request(model, 750))
    assert str(mismatch.findings[0].finding_code) == "MODEL_FIT_LINEAGE_MISMATCH"


def test_evaluation_preserves_unchanged_rows_dates_weights_and_no_financial_fields() -> None:
    model = _model()
    fit = model.fit(_fit_request(model, 750)).fitted_model
    assert fit is not None and isinstance(model, MarketModel)
    request = _evaluation_request(fit.fitted_model_id)
    scenarios = enumerate_historical_return_scenarios(fitted_model=fit, request=request)
    outcome = model.evaluate(fit, request, None)

    assert outcome.status is EvaluationOutcomeStatus.EVALUATION_COMPLETED
    assert type(outcome.output) is ScenarioModelOutput
    assert outcome.output.stream_lineage.state is ResultAvailability.NOT_APPLICABLE
    assert scenarios.observed_scenario_count == 750
    assert tuple(row.source_date for row in scenarios.scenarios) == (
        fit.fit_request.selected_return_dates
    )
    assert tuple(row.ordered_log_returns for row in scenarios.scenarios) == (
        fit.fit_request.return_matrix
    )
    assert all(
        row.scenario_id == historical_scenario_id(row.source_date)
        and row.scenario_weight == 1.0 / 750
        for row in scenarios.scenarios
    )
    payload = outcome.output.scenario_payload.canonical_payload()
    rendered = repr(payload).lower()
    for forbidden in (
        "portfolio_pnl",
        "scenario_pnl",
        "scenario_value",
        "position",
        "holding",
        "loss",
        "mark",
        "tail",
        "var",
    ):
        assert forbidden not in rendered


def test_historical_rejects_count_profile_stream_factor_mismatch_and_runtime_rng() -> None:
    model = _model()
    fit = model.fit(_fit_request(model, 750)).fitted_model
    assert fit is not None
    invalid_fields = model.evaluate(
        fit,
        _evaluation_request(
            fit.fitted_model_id,
            count=10_000,
            profile=ScenarioProfile.DEVELOPMENT,
            stream={"unexpected": True},
        ),
        None,
    )
    assert invalid_fields.status is EvaluationOutcomeStatus.EVALUATION_FAILED
    assert str(invalid_fields.findings[0].finding_code) == "MODEL_EVALUATION_FIELD_INAPPLICABLE"

    factor_mismatch = model.evaluate(
        fit,
        _evaluation_request(fit.fitted_model_id, factors=("risk-b", "risk-a")),
        None,
    )
    assert str(factor_mismatch.findings[0].finding_code) == "MODEL_EVALUATION_LINEAGE_MISMATCH"

    random_stream = model.evaluate(
        fit,
        _evaluation_request(fit.fitted_model_id),
        object(),
    )
    assert str(random_stream.findings[0].finding_code) == "MODEL_EVALUATION_FIELD_INAPPLICABLE"
