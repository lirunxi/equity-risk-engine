"""Focused D120/D124 aligned residual and FHS fitted-state construction tests."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import replace
from datetime import date

import pytest

from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_SUPPORT_START,
    USEquitiesCalendar,
)
from equity_risk_engine.domain.vocabulary import FailureCode, FindingCode, HistoricalMode
from equity_risk_engine.models.contracts import (
    FilteredHistoricalState,
    FittedModel,
    ModelContractError,
    ModelDescriptor,
    ModelFamily,
    ModelFitRequest,
    TenSessionAvailability,
    VolatilityObjectiveRecord,
    VolatilityObjectiveRecordKind,
    VolatilityOptimizerAttempt,
    VolatilitySpecification,
    VolatilityTerminationCode,
    _FilteredHistoricalConstructionEvidence,
)
from equity_risk_engine.models.filtered_historical import construct_filtered_historical_model
from equity_risk_engine.models.volatility import (
    ConditionalVolatilityFitResult,
    VolatilityFactorInput,
    VolatilityParameters,
    calculate_volatility_diagnostics,
    compute_presample_variance,
    conditional_variance_path,
    fit_conditional_volatility_factor,
    gaussian_qmle_average_nll,
    raw_standardized_residuals,
)

SHA_1 = "sha256-" + "1" * 64
SHA_2 = "sha256-" + "2" * 64
SHA_3 = "sha256-" + "3" * 64
SHA_4 = "sha256-" + "4" * 64


def _descriptor() -> ModelDescriptor:
    return ModelDescriptor(
        model_family=ModelFamily.FILTERED_HISTORICAL_SIMULATION,
        code_source_id="code-source-v1",
    )


def _request(
    count: int,
    *,
    factor_count: int = 2,
    gap: bool = False,
) -> ModelFitRequest:
    descriptor = _descriptor()
    calendar = USEquitiesCalendar()
    all_sessions = calendar.sessions_in_range(
        US_EQUITIES_CALENDAR_SUPPORT_START,
        date(2026, 7, 10),
    )
    source = all_sessions[-(count + (1 if gap else 0)) :]
    if gap:
        source = (*source[: count // 2], *source[count // 2 + 1 :])
    sessions = tuple(row.session_date for row in source)
    ordinal_start = len(all_sessions) - (count + (1 if gap else 0))
    indices = tuple(
        ordinal_start + offset
        for offset in range(count + (1 if gap else 0))
        if not gap or offset != count // 2
    )
    factors = tuple(f"risk-{index}" for index in range(factor_count))
    matrix = tuple(
        tuple(
            float(
                0.012 * math.sin((row_index + 1) * (factor_index + 1) * 0.173)
                + 0.004 * math.cos((row_index + 3) * (factor_index + 2) * 0.037)
            )
            for factor_index in range(factor_count)
        )
        for row_index in range(count)
    )
    return_ids = tuple(
        tuple(
            f"sha256-{row_index * factor_count + factor_index + 100:064x}"
            for factor_index in range(factor_count)
        )
        for row_index in range(count)
    )
    return ModelFitRequest(
        child_calculation_id=SHA_1,
        code_source_id=descriptor.code_source_id,
        numerical_execution_profile_id="numerical-v1",
        forecast_as_of=calendar.session(sessions[-1]).close_at,
        forecast_session=sessions[-1],
        return_snapshot_id=SHA_2,
        source_market_snapshot_id=SHA_3,
        selected_return_dates=sessions,
        ordered_source_schedule_indices=indices,
        ordered_risk_factor_ids=factors,
        return_matrix=matrix,
        source_return_id_matrix=return_ids,
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        source_hashes=(SHA_4,),
        estimation_window_policy_id="LATEST_1250_MINIMUM_750_V1",
        data_quality_policy_id="EQUITY_RETURN_QUALITY_V1",
        model_configuration_id=descriptor.model_configuration_id,
    )


def _accepted_attempt(
    index: int,
    *,
    selected: bool,
    parameters: VolatilityParameters,
    presample_variance: float,
    objective: float,
    minimum_variance: float,
    forecast_variance: float,
) -> VolatilityOptimizerAttempt:
    return VolatilityOptimizerAttempt(
        attempt_index=index,
        specification=parameters.specification,
        start_number=index + 1,
        initial_kappa=parameters.omega / presample_variance,
        initial_omega=parameters.omega,
        initial_alpha=parameters.alpha,
        initial_gamma=parameters.gamma,
        initial_beta=parameters.beta,
        initial_objective=objective,
        solver_success=True,
        solver_status_code=0,
        iteration_count=1,
        function_evaluation_count=1,
        jacobian_evaluation_count=1,
        ordered_objective_records=(
            VolatilityObjectiveRecord(
                record_index=0,
                record_kind=VolatilityObjectiveRecordKind.INITIAL,
                objective_per_observation=objective,
            ),
            VolatilityObjectiveRecord(
                record_index=1,
                record_kind=VolatilityObjectiveRecordKind.CALLBACK,
                objective_per_observation=objective,
            ),
            VolatilityObjectiveRecord(
                record_index=2,
                record_kind=VolatilityObjectiveRecordKind.RETURNED,
                objective_per_observation=objective,
            ),
        ),
        invalid_trial_evaluation_index=None,
        returned_kappa=parameters.omega / presample_variance,
        returned_omega=parameters.omega,
        returned_alpha=parameters.alpha,
        returned_gamma=parameters.gamma,
        returned_beta=parameters.beta,
        returned_objective=objective,
        returned_nonfinite_fields=(),
        relative_objective_change=0.0,
        constraint_margin=1.0 - 1e-6 - parameters.persistence,
        minimum_conditional_variance=minimum_variance,
        one_step_forecast_variance=forecast_variance,
        objective_reconciliation_residual=0.0,
        termination_code=VolatilityTerminationCode.ACCEPTED,
        selected=selected,
    )


def _deterministic_fit(
    factor_input: object,
    *,
    symmetric_fallback_enabled: object,
) -> ConditionalVolatilityFitResult:
    if type(factor_input) is not VolatilityFactorInput:
        raise AssertionError("test fit requires VolatilityFactorInput")
    checked_input = factor_input
    assert symmetric_fallback_enabled is True
    returns = checked_input.ordered_returns
    presample = compute_presample_variance(returns)
    parameters = VolatilityParameters(
        specification=VolatilitySpecification.GJR_GARCH_1_1,
        omega=0.05 * presample,
        alpha=0.05,
        gamma=0.05,
        beta=0.85,
    )
    variances, forecast = conditional_variance_path(
        returns,
        presample_variance=presample,
        parameters=parameters,
    )
    residuals = raw_standardized_residuals(returns, variances)
    objective = gaussian_qmle_average_nll(
        returns,
        presample_variance=presample,
        parameters=parameters,
    )
    diagnostics = calculate_volatility_diagnostics(
        residuals,
        parameters=parameters,
        presample_variance=presample,
    )
    attempts = tuple(
        _accepted_attempt(
            index,
            selected=index == 0,
            parameters=parameters,
            presample_variance=presample,
            objective=objective,
            minimum_variance=min(variances),
            forecast_variance=forecast,
        )
        for index in range(4)
    )
    return ConditionalVolatilityFitResult(
        risk_factor_id=checked_input.risk_factor_id,
        return_snapshot_id=checked_input.return_snapshot_id,
        selected_specification=parameters.specification,
        parameters=parameters,
        presample_variance=presample,
        initialization_floor=max(1e-12, 1e-8 * presample),
        conditional_variances=variances,
        one_step_forecast_variance=forecast,
        raw_standardized_residuals=residuals,
        residual_diagnostics=diagnostics,
        ordered_optimizer_attempts=attempts,
        selected_attempt_index=0,
        selected_start_number=1,
        primary_failure_codes=(),
        fallback_used=False,
        finding_codes=tuple(FindingCode(code) for code in diagnostics.finding_codes),
    )


def _assert_code(expected: str, call: Callable[[], object]) -> ModelContractError:
    with pytest.raises(ModelContractError) as captured:
        call()
    assert captured.value.code == FailureCode(expected)
    return captured.value


def test_exact_residual_normalization_order_and_transitive_reconciliation() -> None:
    descriptor = _descriptor()
    request = _request(750)
    artifacts = construct_filtered_historical_model(
        descriptor,
        request,
        fit_factor=_deterministic_fit,
    )
    state = artifacts.fitted_model.fitted_state
    assert isinstance(state, FilteredHistoricalState)
    assert request.source_return_id_matrix is not None
    assert tuple(row.risk_factor_id for row in state.ordered_factor_fit_states) == (
        request.ordered_risk_factor_ids
    )
    for factor_index, conditional in enumerate(artifacts.conditional_variance_series):
        raw = artifacts.raw_residual_series[factor_index]
        normalized = artifacts.normalized_residual_series[factor_index]
        assert tuple(
            point.return_value / math.sqrt(point.conditional_variance)
            for point in conditional.ordered_points
        ) == tuple(point.raw_standardized_residual for point in raw.ordered_points)
        normalized_values = tuple(point.normalized_residual for point in normalized.ordered_points)
        mean = math.fsum(normalized_values) / len(normalized_values)
        variance = math.fsum((value - mean) ** 2 for value in normalized_values) / (
            len(normalized_values) - 1
        )
        assert abs(mean) <= 1e-12
        assert abs(variance - 1.0) <= 1e-12
        assert tuple(point.source_return_id for point in conditional.ordered_points) == tuple(
            row[factor_index] for row in request.source_return_id_matrix
        )
    assert artifacts.raw_residual_matrix.ordered_risk_factor_ids == (
        request.ordered_risk_factor_ids
    )
    assert artifacts.normalized_residual_matrix.ordered_risk_factor_ids == (
        request.ordered_risk_factor_ids
    )
    assert state.ten_session_availability is TenSessionAvailability.FAILED
    assert state.ten_session_reason_code == "TEN_SESSION_HISTORY_REQUIRES_1250_ROWS"


def test_750_1250_consecutive_gap_and_maximum_gates_are_exact() -> None:
    descriptor = _descriptor()
    minimum = construct_filtered_historical_model(
        descriptor,
        _request(750, factor_count=1),
        fit_factor=_deterministic_fit,
    )
    minimum_state = minimum.fitted_model.fitted_state
    assert isinstance(minimum_state, FilteredHistoricalState)
    assert minimum_state.ten_session_reason_code == "TEN_SESSION_HISTORY_REQUIRES_1250_ROWS"

    available = construct_filtered_historical_model(
        descriptor,
        _request(1250, factor_count=1),
        fit_factor=_deterministic_fit,
    )
    available_state = available.fitted_model.fitted_state
    assert isinstance(available_state, FilteredHistoricalState)
    assert available_state.ten_session_availability is TenSessionAvailability.AVAILABLE
    assert available_state.ten_session_reason_code is None
    assert len(available_state.ten_session_source_session_ids) == 1250
    assert (
        available_state.ten_session_source_start_session
        == (available_state.ten_session_source_session_ids[0])
    )
    assert (
        available_state.ten_session_source_end_session
        == (available_state.ten_session_source_session_ids[-1])
    )
    assert available_state.ten_session_observed_block_count == 1241

    gap = construct_filtered_historical_model(
        descriptor,
        _request(1250, factor_count=1, gap=True),
        fit_factor=_deterministic_fit,
    )
    gap_state = gap.fitted_model.fitted_state
    assert isinstance(gap_state, FilteredHistoricalState)
    assert gap_state.ten_session_availability is TenSessionAvailability.FAILED
    assert gap_state.ten_session_reason_code == "TEN_SESSION_HISTORY_NOT_CONSECUTIVE"
    assert gap_state.ten_session_source_session_ids == ()
    assert gap_state.ten_session_observed_block_count == 0

    _assert_code(
        "MODEL_FIT_REQUEST_INVALID",
        lambda: construct_filtered_historical_model(
            descriptor,
            _request(749, factor_count=1),
            fit_factor=_deterministic_fit,
        ),
    )
    _assert_code(
        "MODEL_FITTED_STATE_MISMATCH",
        lambda: FittedModel(
            descriptor=descriptor,
            fit_request=_request(1251, factor_count=1),
            fitted_state=available_state,
        ),
    )
    _assert_code(
        "MODEL_FIT_REQUEST_INVALID",
        lambda: construct_filtered_historical_model(
            descriptor,
            _request(1251, factor_count=1),
            fit_factor=_deterministic_fit,
        ),
    )


def test_missing_evidence_request_cell_and_every_component_tamper_fail_before_identity() -> None:
    descriptor = _descriptor()
    request = _request(750, factor_count=1)
    artifacts = construct_filtered_historical_model(
        descriptor,
        request,
        fit_factor=_deterministic_fit,
    )
    state = artifacts.fitted_model.fitted_state
    assert isinstance(state, FilteredHistoricalState)
    _assert_code(
        "MODEL_FITTED_STATE_INVALID",
        lambda: FittedModel(
            descriptor=descriptor,
            fit_request=request,
            fitted_state=replace(state, _construction_evidence=None),
        ),
    )

    mutated_matrix = ((request.return_matrix[0][0] + 1e-8,), *request.return_matrix[1:])
    mutated_request = ModelFitRequest(
        child_calculation_id=request.child_calculation_id,
        code_source_id=request.code_source_id,
        numerical_execution_profile_id=request.numerical_execution_profile_id,
        forecast_as_of=request.forecast_as_of,
        forecast_session=request.forecast_session,
        return_snapshot_id=request.return_snapshot_id,
        source_market_snapshot_id=request.source_market_snapshot_id,
        selected_return_dates=request.selected_return_dates,
        ordered_source_schedule_indices=request.ordered_source_schedule_indices,
        ordered_risk_factor_ids=request.ordered_risk_factor_ids,
        return_matrix=mutated_matrix,
        source_return_id_matrix=request.source_return_id_matrix,
        historical_mode=request.historical_mode,
        source_hashes=request.source_hashes,
        estimation_window_policy_id=request.estimation_window_policy_id,
        data_quality_policy_id=request.data_quality_policy_id,
        model_configuration_id=request.model_configuration_id,
    )
    _assert_code(
        "MODEL_FIT_SOURCE_LINEAGE_MISMATCH",
        lambda: FittedModel(
            descriptor=descriptor,
            fit_request=mutated_request,
            fitted_state=state,
        ),
    )

    assert request.source_return_id_matrix is not None
    changed_return_ids = (
        ("sha256-" + "f" * 64,),
        *request.source_return_id_matrix[1:],
    )
    mutated_id_request = replace(
        request,
        source_return_id_matrix=changed_return_ids,
    )
    _assert_code(
        "MODEL_FIT_SOURCE_LINEAGE_MISMATCH",
        lambda: FittedModel(
            descriptor=descriptor,
            fit_request=mutated_id_request,
            fitted_state=state,
        ),
    )

    evidence = state._construction_evidence
    assert isinstance(evidence, _FilteredHistoricalConstructionEvidence)
    tampered_conditional = replace(
        evidence.conditional_variance_series[0],
        one_step_forecast_variance=(
            evidence.conditional_variance_series[0].one_step_forecast_variance + 1e-8
        ),
    )
    tampered_evidence = replace(
        evidence,
        conditional_variance_series=(tampered_conditional,),
    )
    _assert_code(
        "MODEL_FITTED_STATE_MISMATCH",
        lambda: FittedModel(
            descriptor=descriptor,
            fit_request=request,
            fitted_state=replace(state, _construction_evidence=tampered_evidence),
        ),
    )

    tampered_raw_point = replace(
        evidence.raw_residual_series[0].ordered_points[0],
        raw_standardized_residual=(
            evidence.raw_residual_series[0].ordered_points[0].raw_standardized_residual + 1e-8
        ),
    )
    tampered_raw = replace(
        evidence.raw_residual_series[0],
        ordered_points=(tampered_raw_point, *evidence.raw_residual_series[0].ordered_points[1:]),
    )
    _assert_code(
        "MODEL_FITTED_STATE_MISMATCH",
        lambda: FittedModel(
            descriptor=descriptor,
            fit_request=request,
            fitted_state=replace(
                state,
                _construction_evidence=replace(evidence, raw_residual_series=(tampered_raw,)),
            ),
        ),
    )

    tampered_normalized = replace(
        evidence.normalized_residual_series[0],
        normalization_mean=evidence.normalized_residual_series[0].normalization_mean + 1e-8,
    )
    _assert_code(
        "MODEL_FITTED_STATE_MISMATCH",
        lambda: FittedModel(
            descriptor=descriptor,
            fit_request=request,
            fitted_state=replace(
                state,
                _construction_evidence=replace(
                    evidence,
                    normalized_residual_series=(tampered_normalized,),
                ),
            ),
        ),
    )

    tampered_matrix = replace(
        evidence.raw_residual_matrix,
        ordered_rows=(
            replace(
                evidence.raw_residual_matrix.ordered_rows[0],
                ordered_raw_standardized_residuals=(
                    evidence.raw_residual_matrix.ordered_rows[0].ordered_raw_standardized_residuals[
                        0
                    ]
                    + 1e-8,
                ),
            ),
            *evidence.raw_residual_matrix.ordered_rows[1:],
        ),
    )
    _assert_code(
        "MODEL_FITTED_STATE_MISMATCH",
        lambda: FittedModel(
            descriptor=descriptor,
            fit_request=request,
            fitted_state=replace(
                state,
                _construction_evidence=replace(evidence, raw_residual_matrix=tampered_matrix),
            ),
        ),
    )


def test_real_scipy_fit_integrates_with_complete_m4_003_construction() -> None:
    descriptor = _descriptor()
    request = _request(750, factor_count=1)
    artifacts = construct_filtered_historical_model(
        descriptor,
        request,
        fit_factor=fit_conditional_volatility_factor,
    )
    state = artifacts.fitted_model.fitted_state
    assert isinstance(state, FilteredHistoricalState)
    assert len(state.ordered_factor_fit_states) == 1
    assert len(artifacts.conditional_variance_series[0].ordered_points) == 750
    assert state.ordered_factor_fit_states[0].selected_attempt_index in range(4)
