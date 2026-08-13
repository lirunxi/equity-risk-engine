"""Focused M4-007 covariance-matched Student-t fit and protocol tests."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import date
from typing import Any, cast

import numpy as np
import pytest
from scipy.optimize import OptimizeResult  # type: ignore[import-untyped]

from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_SUPPORT_START,
    USEquitiesCalendar,
)
from equity_risk_engine.domain.vocabulary import (
    FailureCode,
    HistoricalMode,
    ResultAvailability,
)
from equity_risk_engine.models.contracts import (
    AnalyticalRiskOutput,
    EvaluationMethod,
    EvaluationOutcomeStatus,
    FitOutcomeStatus,
    FittedModel,
    Horizon,
    MarketModel,
    ModelContractError,
    ModelEvaluationRequest,
    ModelFitRequest,
    OutputDiscriminant,
    StorageProfile,
    StudentTCandidateSource,
    StudentTFittedState,
    StudentTObjectivePhase,
    StudentTProfilePointKind,
    StudentTProfileRootStatus,
)
from equity_risk_engine.models.student_t import (
    ANALYTICAL_METHOD_HAS_NO_EMPIRICAL_TAIL,
    ANALYTICAL_METHOD_HAS_NO_MONTE_CARLO_PRECISION,
    ANALYTICAL_METHOD_HAS_NO_RANDOM_STREAM,
    ANALYTICAL_METHOD_HAS_NO_SCENARIO_CONTRIBUTIONS,
    ANALYTICAL_METHOD_HAS_NO_SCENARIOS,
    ESTIMATION_WINDOW_POLICY_ID,
    STUDENT_T_FLAT_PROFILE_WARNING,
    STUDENT_T_LIKELIHOOD_INVALID,
    STUDENT_T_NORMAL_LIMIT_WARNING,
    STUDENT_T_NU_LOWER_BOUND_FAILED,
    STUDENT_T_OPTIMIZER_FAILED,
    STUDENT_T_PROFILE_ROOT_FAILED,
    STUDENT_T_SCALE_MATRIX_INVALID,
    STUDENT_T_SEVERE_TAIL_WARNING,
    STUDENT_T_UPPER_BOUND_WARNING,
    StudentTFitError,
    StudentTLikelihoodInput,
    StudentTModel,
    calculate_student_t_profile_likelihood,
    calibrate_student_t_state,
    optimize_student_t_degrees_of_freedom,
    prepare_student_t_likelihood,
    select_student_t_candidate,
    student_t_average_negative_log_likelihood,
    student_t_finding_codes,
)
from equity_risk_engine.risk.covariance import (
    CovarianceError,
    assess_covariance_health,
    estimate_ledoit_wolf_covariance,
)
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput

SHA_1 = "sha256-" + "1" * 64
SHA_2 = "sha256-" + "2" * 64
SHA_3 = "sha256-" + "3" * 64
SHA_4 = "sha256-" + "4" * 64


def _recovery_rows() -> tuple[tuple[float, ...], ...]:
    generator = np.random.Generator(np.random.PCG64DXSM(np.random.SeedSequence(120)))
    covariance = 1e-4 * np.array(
        ((1.00, 0.35, -0.10), (0.35, 0.80, 0.20), (-0.10, 0.20, 1.20)),
        dtype=np.float64,
    )
    lower = np.linalg.cholesky(covariance)
    z = generator.standard_normal((10_000, 3), dtype=np.float64)
    u = generator.chisquare(8.0, size=10_000)
    rows = (z @ lower.T) * np.sqrt(6.0 / u)[:, None]
    return tuple(tuple(float(value) for value in row) for row in rows)


@pytest.fixture(scope="module")
def recovery_fit() -> tuple[StudentTLikelihoodInput, Any, Any]:
    rows = _recovery_rows()
    covariance = estimate_ledoit_wolf_covariance(rows, require_cholesky=True)
    likelihood = prepare_student_t_likelihood(rows, covariance)
    optimizer = optimize_student_t_degrees_of_freedom(likelihood)
    descriptor = StudentTModel(code_source_id="code-source-v1").descriptor()
    evidence, profile = calculate_student_t_profile_likelihood(
        likelihood,
        optimizer,
        model_id=descriptor.model_id,
        return_snapshot_id=SHA_2,
        ordered_risk_factor_ids=("risk-a", "risk-b", "risk-c"),
        covariance_estimate=covariance,
    )
    return likelihood, optimizer, (evidence, profile)


def _model_request(model: StudentTModel, *, count: int = 750) -> ModelFitRequest:
    calendar = USEquitiesCalendar()
    sessions = calendar.sessions_in_range(
        US_EQUITIES_CALENDAR_SUPPORT_START,
        date(2026, 8, 7),
    )
    selected = sessions[-count:]
    dates = tuple(row.session_date for row in selected)
    first_index = len(sessions) - count
    factors = ("risk-a", "risk-b")
    returns = tuple(
        (
            float(0.011 * math.sin(0.137 * index) + 0.002 * math.cos(0.031 * index)),
            float(0.008 * math.cos(0.101 * index) - 0.003 * math.sin(0.043 * index)),
        )
        for index in range(count)
    )
    source_ids = tuple(
        tuple(
            f"sha256-{1000 + index * len(factors) + factor_index:064x}"
            for factor_index in range(len(factors))
        )
        for index in range(count)
    )
    descriptor = model.descriptor()
    return ModelFitRequest(
        child_calculation_id=SHA_1,
        code_source_id=descriptor.code_source_id,
        numerical_execution_profile_id="numerical-v1",
        forecast_as_of=selected[-1].close_at,
        forecast_session=dates[-1],
        return_snapshot_id=SHA_2,
        source_market_snapshot_id=SHA_3,
        selected_return_dates=dates,
        ordered_source_schedule_indices=tuple(first_index + index for index in range(count)),
        ordered_risk_factor_ids=factors,
        return_matrix=returns,
        source_return_id_matrix=source_ids,
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        source_hashes=(SHA_4,),
        estimation_window_policy_id=ESTIMATION_WINDOW_POLICY_ID,
        data_quality_policy_id="EQUITY_RETURN_QUALITY_V1",
        model_configuration_id=descriptor.model_configuration_id,
    )


@pytest.fixture(scope="module")
def model_fit() -> tuple[StudentTModel, FittedModel]:
    model = StudentTModel(code_source_id="code-source-v1")
    outcome = model.fit(_model_request(model))
    assert outcome.status is FitOutcomeStatus.FIT_COMPLETED_WITH_WARNINGS
    assert outcome.fitted_model is not None
    return model, outcome.fitted_model


def _evaluation_request(
    fitted: FittedModel,
    *,
    requested_scenario_count: int | None = None,
) -> ModelEvaluationRequest:
    exposure = AnalyticalExposureInput(
        portfolio_snapshot_id=SHA_4,
        valuation_policy_id="SYNTHETIC_ANALYTICAL_VALUATION_V1",
        currency="USD",
        current_value=1000.0,
        ordered_risk_factor_ids=fitted.fit_request.ordered_risk_factor_ids,
        signed_dollar_exposures=(600.0, 400.0),
        ordered_group_ids=("GROWTH", "UNKNOWN"),
    )
    return ModelEvaluationRequest(
        child_calculation_id=SHA_1,
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=EvaluationMethod.ANALYTICAL_DELTA_T,
        horizon=Horizon.ONE_US_SESSION,
        requested_var_confidences=(0.95, 0.975, 0.99),
        requested_es_confidences=(0.975, 0.99),
        ordered_risk_factor_ids=fitted.fit_request.ordered_risk_factor_ids,
        requested_output=OutputDiscriminant.ANALYTICAL_RISK,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        requested_scenario_count=requested_scenario_count,
        analytical_exposure=exposure,
    )


def test_average_likelihood_matches_independent_full_constant_calculation() -> None:
    likelihood = StudentTLikelihoodInput(
        squared_mahalanobis_distances=(0.5, 2.0, 4.25),
        factor_count=2,
        observation_count=3,
        covariance_log_determinant=-8.5,
    )
    nu = 8.0
    terms = tuple(
        math.lgamma((nu + 2) / 2.0)
        - math.lgamma(nu / 2.0)
        - 0.5 * (2 * math.log((nu - 2.0) * math.pi) - 8.5)
        - 0.5 * (nu + 2) * math.log1p(distance / (nu - 2.0))
        for distance in likelihood.squared_mahalanobis_distances
    )
    expected = -math.fsum(terms) / 3
    assert student_t_average_negative_log_likelihood(nu, likelihood) == expected

    with pytest.raises(StudentTFitError) as captured:
        student_t_average_negative_log_likelihood(float("nan"), likelihood)
    assert captured.value.code == STUDENT_T_LIKELIHOOD_INVALID


def test_candidate_selection_uses_exact_interior_then_lower_then_upper_tie_priority() -> None:
    interior = select_student_t_candidate(
        interior_candidate_nu=8.0,
        interior_candidate_objective=1.0,
        lower_endpoint_objective=1.0,
        upper_endpoint_objective=1.0,
    )
    assert interior.selected_candidate_source is StudentTCandidateSource.INTERIOR
    lower = select_student_t_candidate(
        interior_candidate_nu=8.0,
        interior_candidate_objective=2.0,
        lower_endpoint_objective=1.0,
        upper_endpoint_objective=1.0,
    )
    assert lower.selected_candidate_source is StudentTCandidateSource.LOWER_ENDPOINT


def test_optimizer_call_settings_and_objective_evaluation_order_are_exact() -> None:
    likelihood = StudentTLikelihoodInput((1.0, 2.0, 3.0), 1, 3, -4.0)
    observed: dict[str, object] = {}

    def fake_minimize(
        fun: Any,
        *,
        method: str,
        bounds: tuple[float, float],
        options: dict[str, object],
    ) -> OptimizeResult:
        observed.update(method=method, bounds=bounds, options=options)
        objective = fun(8.0)
        return OptimizeResult(success=True, x=8.0, fun=objective, nit=4, nfev=1)

    evidence = optimize_student_t_degrees_of_freedom(
        likelihood,
        _minimize_scalar_impl=fake_minimize,
    )
    assert observed == {
        "method": "bounded",
        "bounds": (2.05, 200.0),
        "options": {"xatol": 1e-10, "maxiter": 2000},
    }
    assert tuple(row.phase for row in evidence.ordered_objective_evaluations) == (
        StudentTObjectivePhase.BOUNDED_OPTIMIZER,
        StudentTObjectivePhase.LOWER_ENDPOINT,
        StudentTObjectivePhase.UPPER_ENDPOINT,
        StudentTObjectivePhase.SELECTED_RECOMPUTATION,
    )
    assert evidence.function_evaluation_count == 1
    assert evidence.objective_reconciliation_residual == 0.0


def test_optimizer_failure_is_typed_without_fabricated_evidence() -> None:
    likelihood = StudentTLikelihoodInput((1.0, 2.0), 1, 2, -2.0)

    def failed_minimize(
        fun: Any,
        *,
        method: str,
        bounds: tuple[float, float],
        options: dict[str, object],
    ) -> OptimizeResult:
        objective = fun(8.0)
        return OptimizeResult(success=False, x=8.0, fun=objective, nit=1, nfev=1)

    with pytest.raises(StudentTFitError) as captured:
        optimize_student_t_degrees_of_freedom(
            likelihood,
            _minimize_scalar_impl=failed_minimize,
        )
    assert captured.value.code == STUDENT_T_OPTIMIZER_FAILED


@pytest.mark.statistical
def test_fixed_10000_by_3_recovery_and_profile_interval(recovery_fit: tuple[Any, Any, Any]) -> None:
    _, optimizer, profile_pair = recovery_fit
    evidence, profile = profile_pair
    assert abs(optimizer.selected_degrees_of_freedom - 8.0) <= 1.6
    assert evidence.lower_95 <= 8.0 <= evidence.upper_95
    assert profile.selected_degrees_of_freedom == optimizer.selected_degrees_of_freedom
    assert profile.objective_profile_id.startswith("sha256-")


def test_root_callbacks_and_fixed_profile_nodes_are_retained_exactly(
    recovery_fit: tuple[Any, Any, Any],
) -> None:
    _, optimizer, profile_pair = recovery_fit
    evidence, profile = profile_pair
    for root, outer in ((evidence.lower_root, 2.05), (evidence.upper_root, 200.0)):
        assert root.status is StudentTProfileRootStatus.ROOT_FOUND
        assert root.ordered_evaluations[0].nu == outer
        assert len(root.ordered_evaluations) == root.function_evaluation_count
        assert tuple(row.evaluation_index for row in root.ordered_evaluations) == tuple(
            range(root.function_evaluation_count)
        )
        assert root.ordered_evaluations[1].nu == root.bracket_lower
        assert sum(row.nu == root.endpoint for row in root.ordered_evaluations) >= 1
    fixed = tuple(
        row
        for row in profile.ordered_profile_points
        if StudentTProfilePointKind.FIXED_PROFILE_NODE in row.point_kinds
    )
    assert len(fixed) == 65
    assert fixed[0].nu == 2.05
    assert fixed[-1].nu == 200.0
    assert all(
        row.likelihood_ratio_cutoff == evidence.likelihood_ratio_objective_cutoff
        for row in profile.ordered_profile_points
    )
    selected = next(
        row
        for row in profile.ordered_profile_points
        if StudentTProfilePointKind.SELECTED_OPTIMUM in row.point_kinds
    )
    assert selected.objective_per_observation == optimizer.selected_objective_per_observation


def test_profile_root_exception_uses_exact_typed_failure(
    recovery_fit: tuple[Any, Any, Any],
) -> None:
    likelihood, optimizer, profile_pair = recovery_fit
    _, profile = profile_pair

    def failed_brentq(*args: object, **kwargs: object) -> Any:
        raise RuntimeError("synthetic root failure")

    with pytest.raises(StudentTFitError) as captured:
        calculate_student_t_profile_likelihood(
            likelihood,
            optimizer,
            model_id=profile.model_id,
            return_snapshot_id=profile.return_snapshot_id,
            ordered_risk_factor_ids=profile.ordered_risk_factor_ids,
            covariance_estimate=profile.covariance_estimate,
            _brentq_impl=failed_brentq,
        )
    assert captured.value.code == STUDENT_T_PROFILE_ROOT_FAILED


def test_warning_boundaries_cover_all_four_stable_tokens() -> None:
    severe = student_t_finding_codes(
        degrees_of_freedom=2.061,
        flat_profile_warning=False,
    )
    high = student_t_finding_codes(
        degrees_of_freedom=199.5,
        flat_profile_warning=True,
    )
    assert severe == (str(STUDENT_T_SEVERE_TAIL_WARNING),)
    assert set(high) == {
        str(STUDENT_T_FLAT_PROFILE_WARNING),
        str(STUDENT_T_NORMAL_LIMIT_WARNING),
        str(STUDENT_T_UPPER_BOUND_WARNING),
    }


def test_invalid_covariance_and_scale_health_fail_at_their_exact_boundaries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = tuple((float(index + 1), float((index + 1) ** 2)) for index in range(4))
    covariance = estimate_ledoit_wolf_covariance(rows, require_cholesky=True)
    invalid = replace(covariance, covariance=((1.0, 2.0), (2.0, 1.0)))
    with pytest.raises(CovarianceError):
        prepare_student_t_likelihood(rows, invalid)

    model = StudentTModel(code_source_id="code-source-v1")
    request = _model_request(model)
    accepted_covariance = estimate_ledoit_wolf_covariance(
        request.return_matrix,
        require_cholesky=True,
    )
    calls = 0
    real_assess = assess_covariance_health

    def fail_second_health(candidate: object, *, require_cholesky: bool = False) -> Any:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise CovarianceError(FailureCode("RISK_COVARIANCE_CHOLESKY_FAILED"), field="x")
        return real_assess(candidate, require_cholesky=require_cholesky)

    monkeypatch.setattr(
        "equity_risk_engine.models.student_t.assess_covariance_health",
        fail_second_health,
    )
    with pytest.raises(StudentTFitError) as captured:
        calibrate_student_t_state(
            descriptor=model.descriptor(),
            request=request,
            covariance_estimate=accepted_covariance,
        )
    assert captured.value.code == STUDENT_T_SCALE_MATRIX_INVALID


def test_lower_bound_gate_precedes_severe_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = StudentTModel(code_source_id="code-source-v1")
    request = _model_request(model)
    covariance = estimate_ledoit_wolf_covariance(request.return_matrix, require_cholesky=True)

    class NearLowerEvidence:
        lower_bound_distance = 0.005

    monkeypatch.setattr(
        "equity_risk_engine.models.student_t.optimize_student_t_degrees_of_freedom",
        lambda *args, **kwargs: NearLowerEvidence(),
    )

    with pytest.raises(StudentTFitError) as captured:
        calibrate_student_t_state(
            descriptor=model.descriptor(),
            request=request,
            covariance_estimate=covariance,
        )
    assert captured.value.code == STUDENT_T_NU_LOWER_BOUND_FAILED


def test_contract_mutation_guards_reject_profile_scale_health_and_missing_profile(
    model_fit: tuple[StudentTModel, FittedModel],
) -> None:
    _, fitted = model_fit
    assert type(fitted.fitted_state) is StudentTFittedState
    state = fitted.fitted_state
    assert state.objective_profile is state._objective_profile
    assert "objective_profile" not in state.canonical_payload()
    with pytest.raises(ModelContractError):
        replace(state, covariance_to_scale_factor=1.0)
    with pytest.raises(ModelContractError):
        replace(
            state,
            scale_matrix_health=replace(
                state.scale_matrix_health,
                condition_number=state.scale_matrix_health.condition_number + 1.0,
            ),
        )
    with pytest.raises(ModelContractError):
        replace(state, _objective_profile=None)  # type: ignore[arg-type]
    profile = state._objective_profile
    changed_point = replace(
        profile.ordered_profile_points[0],
        likelihood_ratio_cutoff=(profile.ordered_profile_points[0].likelihood_ratio_cutoff + 1e-6),
    )
    with pytest.raises(ModelContractError):
        replace(
            profile,
            ordered_profile_points=(changed_point,) + profile.ordered_profile_points[1:],
        )


def test_full_protocol_fit_evaluate_diagnostics_and_determinism(
    model_fit: tuple[StudentTModel, FittedModel],
) -> None:
    model, fitted = model_fit
    assert isinstance(model, MarketModel)
    assert model.capabilities() == model.descriptor().supported_evaluation_capabilities
    first = model.evaluate(fitted, _evaluation_request(fitted), None)
    replay = model.evaluate(fitted, _evaluation_request(fitted), None)
    assert first == replay
    assert first.status is EvaluationOutcomeStatus.EVALUATION_COMPLETED
    assert type(first.output) is AnalyticalRiskOutput
    output = first.output
    assert output.evaluation_method is EvaluationMethod.ANALYTICAL_DELTA_T
    assert output.scenario_availability.state is ResultAvailability.NOT_APPLICABLE
    assert output.scenario_availability.reason_code == ANALYTICAL_METHOD_HAS_NO_SCENARIOS
    payload = output.analytical_payload.canonical_payload()
    measures = cast(list[dict[str, object]], payload["measures"])
    assert tuple((row["measure_type"], row["confidence"]) for row in measures) == (
        ("VAR", 0.95),
        ("VAR", 0.975),
        ("ES", 0.975),
        ("VAR", 0.99),
        ("ES", 0.99),
    )
    diagnostics = model.diagnostics(fitted).payload.canonical_payload()
    objective_profile = cast(dict[str, object], diagnostics["objective_profile"])
    assert objective_profile["selected_degrees_of_freedom"] == (
        fitted.fitted_state.degrees_of_freedom  # type: ignore[union-attr]
    )


def test_random_stream_and_scenario_request_fields_are_rejected(
    model_fit: tuple[StudentTModel, FittedModel],
) -> None:
    model, fitted = model_fit
    request = _evaluation_request(fitted)
    random_failure = model.evaluate(fitted, request, object())
    assert random_failure.status is EvaluationOutcomeStatus.EVALUATION_FAILED
    assert str(random_failure.findings[0].finding_code) == "MODEL_EVALUATION_FIELD_INAPPLICABLE"

    scenario_failure = model.evaluate(
        fitted,
        _evaluation_request(fitted, requested_scenario_count=10_000),
        None,
    )
    assert scenario_failure.status is EvaluationOutcomeStatus.EVALUATION_FAILED
    assert str(scenario_failure.findings[0].finding_code) == ("MODEL_EVALUATION_FIELD_INAPPLICABLE")


def test_exact_analytical_not_applicable_reason_vocabulary_is_stable() -> None:
    assert tuple(
        str(code)
        for code in (
            ANALYTICAL_METHOD_HAS_NO_SCENARIOS,
            ANALYTICAL_METHOD_HAS_NO_EMPIRICAL_TAIL,
            ANALYTICAL_METHOD_HAS_NO_RANDOM_STREAM,
            ANALYTICAL_METHOD_HAS_NO_MONTE_CARLO_PRECISION,
            ANALYTICAL_METHOD_HAS_NO_SCENARIO_CONTRIBUTIONS,
        )
    ) == (
        "ANALYTICAL_METHOD_HAS_NO_SCENARIOS",
        "ANALYTICAL_METHOD_HAS_NO_EMPIRICAL_TAIL",
        "ANALYTICAL_METHOD_HAS_NO_RANDOM_STREAM",
        "ANALYTICAL_METHOD_HAS_NO_MONTE_CARLO_PRECISION",
        "ANALYTICAL_METHOD_HAS_NO_SCENARIO_CONTRIBUTIONS",
    )
