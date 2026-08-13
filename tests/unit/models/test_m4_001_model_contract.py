"""D120-D122 M4-001 registry, fitted-state, and identity contract tests."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Protocol

import pytest

from equity_risk_engine.domain.canonical import canonical_json
from equity_risk_engine.domain.findings import CanonicalObject
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_SUPPORT_START,
    USEquitiesCalendar,
)
from equity_risk_engine.domain.vocabulary import (
    FailureCode,
    FindingCode,
    HistoricalMode,
    ResultAvailability,
)
from equity_risk_engine.models.contracts import (
    ANALYTICAL_DELTA_T_ID,
    CONDITIONAL_VOLATILITY_POLICY_ID,
    COVARIANCE_MATCHED_STUDENT_T_FIT_ID,
    DETERMINISTIC_FILTERED_HISTORICAL_1D_ID,
    DETERMINISTIC_FILTERED_HISTORICAL_10D_ID,
    DIRECT_HISTORICAL_10D_ENUMERATION_ID,
    EQUAL_WEIGHT_POLICY_ID,
    FILTERED_HISTORICAL_GJR_GARCH_FIT_ID,
    HISTORICAL_MULTI_HORIZON_WINDOW_FIT_ID,
    PRESAMPLE_VARIANCE_POLICY_ID,
    RESIDUAL_NORMALIZATION_POLICY_ID,
    STUDENT_T_LIKELIHOOD_POLICY_ID,
    STUDENT_T_OPTIMIZER_POLICY_ID,
    STUDENT_T_UNCERTAINTY_POLICY_ID,
    TAIL_SOURCE_POLICY_ID,
    TEN_SESSION_BLOCK_POLICY_ID,
    TEN_SESSION_ES_CONFIDENCES,
    TEN_SESSION_RECURSION_POLICY_ID,
    TEN_SESSION_VAR_CONFIDENCES,
    TEN_SESSION_WEIGHT_POLICY_ID,
    UNCHANGED_ROW_POLICY_ID,
    VOLATILITY_CONSTRAINT_POLICY_ID,
    VOLATILITY_DIAGNOSTICS_POLICY_ID,
    VOLATILITY_FALLBACK_POLICY_ID,
    VOLATILITY_INITIALIZATION_POLICY_ID,
    VOLATILITY_LIKELIHOOD_ID,
    VOLATILITY_OPTIMIZER_POLICY_ID,
    AlignedResidualColumnState,
    AlignedResidualState,
    AnalyticalRiskOutput,
    AvailabilityEnvelope,
    ConditionalVariancePoint,
    ConditionalVarianceSeries,
    DeltaNormalCovarianceState,
    EvaluationMethod,
    FhsVarianceStep,
    FilteredHistoricalState,
    FittedModel,
    HistoricalMultiHorizonState,
    Horizon,
    ModelContractError,
    ModelDescriptor,
    ModelDiagnostics,
    ModelEvaluationRequest,
    ModelFamily,
    ModelFitRequest,
    NormalizedResidualMatrix,
    NormalizedResidualMatrixRow,
    NormalizedResidualPoint,
    NormalizedResidualRow,
    NormalizedResidualSeries,
    ObservedReturnRow,
    OutputDiscriminant,
    RawResidualMatrix,
    RawResidualMatrixRow,
    RawResidualPoint,
    RawResidualSeries,
    ScaleMatrixHealth,
    ScenarioModelOutput,
    ScenarioProfile,
    ScenarioSetEntry,
    ScenarioSetIdentity,
    ScenarioVectorIdentity,
    StorageProfile,
    StudentTCandidateSource,
    StudentTFittedState,
    StudentTObjectiveEvaluation,
    StudentTObjectivePhase,
    StudentTObjectiveProfile,
    StudentTOptimizerEvidence,
    StudentTProfileLikelihoodEvidence,
    StudentTProfilePoint,
    StudentTProfilePointKind,
    StudentTProfileRootEvaluation,
    StudentTProfileRootEvidence,
    StudentTProfileRootStatus,
    StudentTProfileSide,
    TenSessionAvailability,
    VolatilityFactorFitState,
    VolatilityObjectiveRecord,
    VolatilityObjectiveRecordKind,
    VolatilityOptimizerAttempt,
    VolatilityResidualDiagnostics,
    VolatilitySpecification,
    VolatilityTerminationCode,
    _FilteredHistoricalConstructionEvidence,
    validate_evaluation_request,
)
from equity_risk_engine.risk.covariance import (
    COVARIANCE_HEALTH_POLICY_ID,
    assess_covariance_health,
    estimate_ledoit_wolf_covariance,
)
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput

SHA_1 = "sha256-" + "1" * 64
SHA_2 = "sha256-" + "2" * 64
SHA_3 = "sha256-" + "3" * 64
SHA_4 = "sha256-" + "4" * 64
DATES = tuple(date(2026, 8, 4) + timedelta(days=index) for index in range(4))
FACTORS = ("risk-a", "risk-b")
RETURNS = ((0.01, -0.01), (0.02, 0.0), (-0.01, 0.01), (0.0, 0.02))
_SESSION_ORDINALS = {
    row.session_date: index
    for index, row in enumerate(
        USEquitiesCalendar().sessions_in_range(US_EQUITIES_CALENDAR_SUPPORT_START, DATES[-1])
    )
}
SOURCE_INDICES = tuple(_SESSION_ORDINALS[item] for item in DATES)
SOURCE_RETURN_IDS = tuple(
    tuple(f"sha256-{row_index * len(FACTORS) + factor_index + 5:064x}" for factor_index in range(2))
    for row_index in range(4)
)


class _CanonicalRecord(Protocol):
    def canonical_payload(self) -> dict[str, object]: ...


def _descriptor(
    family: ModelFamily,
    *,
    symmetric_fallback_enabled: bool | None = None,
) -> ModelDescriptor:
    semantic_version = "1.0.0" if family is ModelFamily.DELTA_NORMAL else "2.0.0"
    return ModelDescriptor(
        model_family=family,
        code_source_id="code-source-v1",
        model_semantic_version=semantic_version,
        symmetric_fallback_enabled=symmetric_fallback_enabled,
    )


def _fit_request(descriptor: ModelDescriptor) -> ModelFitRequest:
    v2 = descriptor.model_identity_schema_version == "2.0"
    return ModelFitRequest(
        child_calculation_id=SHA_1,
        code_source_id=descriptor.code_source_id,
        numerical_execution_profile_id="numerical-v1",
        forecast_as_of=datetime(2026, 8, 7, 20, tzinfo=UTC),
        forecast_session=date(2026, 8, 7),
        return_snapshot_id=SHA_2,
        source_market_snapshot_id=SHA_3,
        selected_return_dates=DATES,
        ordered_source_schedule_indices=SOURCE_INDICES if v2 else None,
        ordered_risk_factor_ids=FACTORS,
        return_matrix=RETURNS,
        source_return_id_matrix=SOURCE_RETURN_IDS if v2 else None,
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        source_hashes=(SHA_4,),
        estimation_window_policy_id="LATEST_1250_MINIMUM_750_V1",
        data_quality_policy_id="EQUITY_RETURN_QUALITY_V1",
        model_configuration_id=descriptor.model_configuration_id,
    )


def _historical_fitted() -> FittedModel:
    descriptor = _descriptor(ModelFamily.HISTORICAL_SIMULATION)
    request = _fit_request(descriptor)
    state = HistoricalMultiHorizonState(
        historical_return_policy_id=UNCHANGED_ROW_POLICY_ID,
        one_session_weight_policy_id=EQUAL_WEIGHT_POLICY_ID,
        ten_session_block_policy_id=TEN_SESSION_BLOCK_POLICY_ID,
        ten_session_weight_policy_id=TEN_SESSION_WEIGHT_POLICY_ID,
        tail_source_policy_id=TAIL_SOURCE_POLICY_ID,
        return_snapshot_id=request.return_snapshot_id,
        ordered_selected_end_session_dates=request.selected_return_dates,
        observed_one_session_scenario_count=len(request.selected_return_dates),
        ten_session_availability=TenSessionAvailability.FAILED,
        ten_session_reason_code="TEN_SESSION_HISTORY_REQUIRES_1250_ROWS",
        ten_session_source_start_session=None,
        ten_session_source_end_session=None,
        ten_session_source_session_ids=(),
        ten_session_observed_block_count=0,
    )
    return FittedModel(descriptor=descriptor, fit_request=request, fitted_state=state)


def _delta_fitted() -> FittedModel:
    descriptor = _descriptor(ModelFamily.DELTA_NORMAL)
    request = _fit_request(descriptor)
    state = DeltaNormalCovarianceState(estimate_ledoit_wolf_covariance(RETURNS))
    return FittedModel(descriptor=descriptor, fit_request=request, fitted_state=state)


def _component_records(
    descriptor: ModelDescriptor,
    request: ModelFitRequest | None = None,
) -> dict[str, object]:
    dates = DATES if request is None else request.selected_return_dates
    returns = RETURNS if request is None else request.return_matrix
    schedule_indices = (
        SOURCE_INDICES if request is None else request.ordered_source_schedule_indices
    )
    source_return_ids = SOURCE_RETURN_IDS if request is None else request.source_return_id_matrix
    return_snapshot_id = SHA_2 if request is None else request.return_snapshot_id
    assert schedule_indices is not None
    assert source_return_ids is not None
    conditional_series: list[ConditionalVarianceSeries] = []
    raw_series: list[RawResidualSeries] = []
    normalized_series: list[NormalizedResidualSeries] = []
    normalized_rows: list[NormalizedResidualRow] = []

    for factor_index, factor in enumerate(FACTORS):
        conditional = ConditionalVarianceSeries(
            model_id=descriptor.model_id,
            conditional_volatility_policy_id=CONDITIONAL_VOLATILITY_POLICY_ID,
            presample_variance_policy_id=PRESAMPLE_VARIANCE_POLICY_ID,
            return_snapshot_id=return_snapshot_id,
            risk_factor_id=factor,
            selected_specification=VolatilitySpecification.GJR_GARCH_1_1,
            omega=0.1 + factor_index * 0.01,
            alpha=0.1,
            gamma=0.1,
            beta=0.7,
            presample_variance=0.2,
            ordered_points=tuple(
                ConditionalVariancePoint(
                    source_session=session,
                    source_schedule_index=schedule_indices[index],
                    source_return_id=source_return_ids[index][factor_index],
                    return_value=returns[index][factor_index],
                    conditional_variance=0.2 + index * 0.01,
                )
                for index, session in enumerate(dates)
            ),
            one_step_forecast_variance=0.25,
        )
        raw_values = tuple(
            point.return_value / math.sqrt(point.conditional_variance)
            for point in conditional.ordered_points
        )
        raw = RawResidualSeries(
            model_id=descriptor.model_id,
            conditional_variance_series_id=conditional.conditional_variance_series_id,
            return_snapshot_id=return_snapshot_id,
            risk_factor_id=factor,
            ordered_points=tuple(
                RawResidualPoint(
                    source_session=session,
                    source_schedule_index=schedule_indices[index],
                    source_return_id=conditional.ordered_points[index].source_return_id,
                    raw_standardized_residual=raw_values[index],
                )
                for index, session in enumerate(dates)
            ),
        )
        normalization_mean = math.fsum(raw_values) / len(raw_values)
        normalization_sample_sd = math.sqrt(
            math.fsum((value - normalization_mean) ** 2 for value in raw_values)
            / (len(raw_values) - 1)
        )
        normalized_values = tuple(
            (value - normalization_mean) / normalization_sample_sd for value in raw_values
        )
        normalized = NormalizedResidualSeries(
            model_id=descriptor.model_id,
            residual_normalization_policy_id=RESIDUAL_NORMALIZATION_POLICY_ID,
            raw_residual_series_id=raw.raw_residual_series_id,
            return_snapshot_id=return_snapshot_id,
            risk_factor_id=factor,
            normalization_mean=normalization_mean,
            normalization_sample_sd=normalization_sample_sd,
            ordered_points=tuple(
                NormalizedResidualPoint(
                    source_session=session,
                    source_schedule_index=schedule_indices[index],
                    normalized_residual=normalized_values[index],
                )
                for index, session in enumerate(dates)
            ),
        )
        conditional_series.append(conditional)
        raw_series.append(raw)
        normalized_series.append(normalized)

    raw_matrix = RawResidualMatrix(
        model_id=descriptor.model_id,
        return_snapshot_id=return_snapshot_id,
        ordered_risk_factor_ids=FACTORS,
        ordered_raw_residual_series_ids=tuple(row.raw_residual_series_id for row in raw_series),
        ordered_rows=tuple(
            RawResidualMatrixRow(
                source_session=session,
                source_schedule_index=schedule_indices[index],
                ordered_raw_standardized_residuals=tuple(
                    row.ordered_points[index].raw_standardized_residual for row in raw_series
                ),
            )
            for index, session in enumerate(dates)
        ),
    )
    for index, session in enumerate(dates):
        normalized_rows.append(
            NormalizedResidualRow(
                model_id=descriptor.model_id,
                return_snapshot_id=return_snapshot_id,
                residual_normalization_policy_id=RESIDUAL_NORMALIZATION_POLICY_ID,
                source_session=session,
                source_schedule_index=schedule_indices[index],
                ordered_risk_factor_ids=FACTORS,
                ordered_normalized_residuals=tuple(
                    row.ordered_points[index].normalized_residual for row in normalized_series
                ),
            )
        )
    normalized_matrix = NormalizedResidualMatrix(
        model_id=descriptor.model_id,
        return_snapshot_id=return_snapshot_id,
        residual_normalization_policy_id=RESIDUAL_NORMALIZATION_POLICY_ID,
        raw_residual_matrix_id=raw_matrix.raw_residual_matrix_id,
        ordered_risk_factor_ids=FACTORS,
        ordered_normalized_residual_series_ids=tuple(
            row.normalized_residual_series_id for row in normalized_series
        ),
        ordered_rows=tuple(
            NormalizedResidualMatrixRow(
                source_session=session,
                source_schedule_index=schedule_indices[index],
                source_row_id=normalized_rows[index].normalized_residual_row_id,
                ordered_normalized_residuals=normalized_rows[index].ordered_normalized_residuals,
            )
            for index, session in enumerate(dates)
        ),
    )
    observed_row = ObservedReturnRow(
        return_snapshot_id=return_snapshot_id,
        source_session=dates[0],
        source_schedule_index=schedule_indices[0],
        ordered_risk_factor_ids=FACTORS,
        ordered_source_return_ids=tuple(
            row.ordered_points[0].source_return_id for row in conditional_series
        ),
        ordered_log_returns=returns[0],
    )
    return {
        "conditional": tuple(conditional_series),
        "raw": tuple(raw_series),
        "normalized": tuple(normalized_series),
        "raw_matrix": raw_matrix,
        "normalized_rows": tuple(normalized_rows),
        "normalized_matrix": normalized_matrix,
        "observed_row": observed_row,
    }


def _optimizer_attempt(index: int, *, selected: bool) -> VolatilityOptimizerAttempt:
    accepted = (
        VolatilityTerminationCode.ACCEPTED
        if selected
        else (VolatilityTerminationCode.SOLVER_DID_NOT_CONVERGE)
    )
    records: tuple[VolatilityObjectiveRecord, ...] = (
        VolatilityObjectiveRecord(
            record_index=0,
            record_kind=VolatilityObjectiveRecordKind.INITIAL,
            objective_per_observation=1.0 + index,
        ),
    )
    records += (
        VolatilityObjectiveRecord(
            record_index=1,
            record_kind=VolatilityObjectiveRecordKind.RETURNED,
            objective_per_observation=0.5,
        ),
    )
    return VolatilityOptimizerAttempt(
        attempt_index=index,
        specification=VolatilitySpecification.GJR_GARCH_1_1,
        start_number=index + 1,
        initial_kappa=0.1,
        initial_omega=0.02,
        initial_alpha=0.1,
        initial_gamma=0.1,
        initial_beta=0.7,
        initial_objective=1.0 + index,
        solver_success=selected,
        solver_status_code=0 if selected else 9,
        iteration_count=2 if selected else 2000,
        function_evaluation_count=3,
        jacobian_evaluation_count=2,
        ordered_objective_records=records,
        invalid_trial_evaluation_index=None,
        returned_kappa=0.1,
        returned_omega=0.02,
        returned_alpha=0.1,
        returned_gamma=0.1,
        returned_beta=0.7,
        returned_objective=0.5,
        returned_nonfinite_fields=(),
        relative_objective_change=0.0 if selected else None,
        constraint_margin=0.05 if selected else None,
        minimum_conditional_variance=0.2 if selected else None,
        one_step_forecast_variance=0.25 if selected else None,
        objective_reconciliation_residual=0.0 if selected else None,
        termination_code=accepted,
        selected=selected,
    )


def _optimizer_attempt_without_result(
    *,
    termination_code: VolatilityTerminationCode,
    invalid_trial_evaluation_index: int | None = None,
) -> VolatilityOptimizerAttempt:
    attempt = _optimizer_attempt(0, selected=False)
    invalid_initial = invalid_trial_evaluation_index == 0
    return replace(
        attempt,
        initial_objective=None if invalid_initial else attempt.initial_objective,
        solver_success=False,
        solver_status_code=None,
        ordered_objective_records=(
            () if invalid_initial else attempt.ordered_objective_records[:1]
        ),
        invalid_trial_evaluation_index=invalid_trial_evaluation_index,
        returned_kappa=None,
        returned_omega=None,
        returned_alpha=None,
        returned_gamma=None,
        returned_beta=None,
        returned_objective=None,
        returned_nonfinite_fields=(),
        termination_code=termination_code,
    )


def _residual_diagnostics(observation_count: int = 4) -> VolatilityResidualDiagnostics:
    return VolatilityResidualDiagnostics(
        diagnostics_policy_id=VOLATILITY_DIAGNOSTICS_POLICY_ID,
        residual_observation_count=observation_count,
        residual_mean=0.0,
        residual_sample_variance=1.0,
        residual_skewness=0.0,
        residual_excess_kurtosis=0.0,
        residual_minimum=-1.5,
        residual_maximum=1.5,
        residual_autocorrelation_lag_10=0.0,
        residual_autocorrelation_lag_20=0.0,
        squared_residual_autocorrelation_lag_10=0.0,
        squared_residual_autocorrelation_lag_20=0.0,
        residual_ljung_box_q_10=0.0,
        residual_ljung_box_p_10=1.0,
        residual_ljung_box_q_20=0.0,
        residual_ljung_box_p_20=1.0,
        squared_residual_ljung_box_q_10=0.0,
        squared_residual_ljung_box_p_10=1.0,
        squared_residual_ljung_box_q_20=0.0,
        squared_residual_ljung_box_p_20=1.0,
        arch_lm_statistic_10=0.0,
        arch_lm_p_10=1.0,
        arch_lm_statistic_20=0.0,
        arch_lm_p_20=1.0,
        nonnegativity_boundary_distance=0.1,
        persistence=0.85,
        finding_codes=(),
    )


def _fhs_fit_request(descriptor: ModelDescriptor) -> ModelFitRequest:
    calendar = USEquitiesCalendar()
    sessions = calendar.sessions_in_range(US_EQUITIES_CALENDAR_SUPPORT_START, date(2026, 8, 7))
    selected = sessions[-750:]
    dates = tuple(row.session_date for row in selected)
    ordinal_start = len(sessions) - len(selected)
    returns = tuple(
        tuple(
            float(
                0.012 * math.sin((row_index + 1) * (factor_index + 1) * 0.173)
                + 0.004 * math.cos((row_index + 3) * (factor_index + 2) * 0.037)
            )
            for factor_index in range(len(FACTORS))
        )
        for row_index in range(len(dates))
    )
    source_return_ids = tuple(
        tuple(
            f"sha256-{row_index * len(FACTORS) + factor_index + 100:064x}"
            for factor_index in range(len(FACTORS))
        )
        for row_index in range(len(dates))
    )
    return ModelFitRequest(
        child_calculation_id=SHA_1,
        code_source_id=descriptor.code_source_id,
        numerical_execution_profile_id="numerical-v1",
        forecast_as_of=calendar.session(dates[-1]).close_at,
        forecast_session=dates[-1],
        return_snapshot_id=SHA_2,
        source_market_snapshot_id=SHA_3,
        selected_return_dates=dates,
        ordered_source_schedule_indices=tuple(ordinal_start + index for index in range(len(dates))),
        ordered_risk_factor_ids=FACTORS,
        return_matrix=returns,
        source_return_id_matrix=source_return_ids,
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        source_hashes=(SHA_4,),
        estimation_window_policy_id="LATEST_1250_MINIMUM_750_V1",
        data_quality_policy_id="EQUITY_RETURN_QUALITY_V1",
        model_configuration_id=descriptor.model_configuration_id,
    )


def _fhs_fitted() -> tuple[FittedModel, dict[str, object]]:
    descriptor = _descriptor(ModelFamily.FILTERED_HISTORICAL_SIMULATION)
    request = _fhs_fit_request(descriptor)
    components = _component_records(descriptor, request)
    conditional = components["conditional"]
    raw = components["raw"]
    normalized = components["normalized"]
    assert isinstance(conditional, tuple)
    assert isinstance(raw, tuple)
    assert isinstance(normalized, tuple)
    factor_states = tuple(
        VolatilityFactorFitState(
            risk_factor_id=factor,
            selected_specification=VolatilitySpecification.GJR_GARCH_1_1,
            conditional_volatility_policy_id=CONDITIONAL_VOLATILITY_POLICY_ID,
            fit_algorithm_id=FILTERED_HISTORICAL_GJR_GARCH_FIT_ID,
            likelihood_algorithm_id=VOLATILITY_LIKELIHOOD_ID,
            optimizer_policy_id=VOLATILITY_OPTIMIZER_POLICY_ID,
            diagnostics_policy_id=VOLATILITY_DIAGNOSTICS_POLICY_ID,
            fallback_policy_id=VOLATILITY_FALLBACK_POLICY_ID,
            symmetric_fallback_enabled=True,
            fallback_used=False,
            primary_failure_codes=(),
            initialization_policy_id=VOLATILITY_INITIALIZATION_POLICY_ID,
            parameter_constraint_policy_id=VOLATILITY_CONSTRAINT_POLICY_ID,
            presample_variance_policy_id=PRESAMPLE_VARIANCE_POLICY_ID,
            presample_variance=conditional[index].presample_variance,
            initialization_floor=1e-12,
            omega=conditional[index].omega,
            alpha=conditional[index].alpha,
            gamma=conditional[index].gamma,
            beta=conditional[index].beta,
            persistence=0.85,
            ordered_optimizer_attempts=tuple(
                _optimizer_attempt(index, selected=index == 0) for index in range(4)
            ),
            selected_attempt_index=0,
            selected_start_number=1,
            objective_per_observation=0.5,
            conditional_variance_series_id=conditional[index].conditional_variance_series_id,
            raw_residual_series_id=raw[index].raw_residual_series_id,
            normalized_residual_series_id=normalized[index].normalized_residual_series_id,
            one_step_forecast_variance=conditional[index].one_step_forecast_variance,
            residual_diagnostics=_residual_diagnostics(len(request.selected_return_dates)),
            finding_codes=(),
        )
        for index, factor in enumerate(FACTORS)
    )
    raw_matrix = components["raw_matrix"]
    normalized_rows = components["normalized_rows"]
    normalized_matrix = components["normalized_matrix"]
    assert isinstance(raw_matrix, RawResidualMatrix)
    assert isinstance(normalized_rows, tuple)
    assert isinstance(normalized_matrix, NormalizedResidualMatrix)
    source_schedule_indices = request.ordered_source_schedule_indices
    assert source_schedule_indices is not None
    aligned = AlignedResidualState(
        residual_normalization_policy_id=RESIDUAL_NORMALIZATION_POLICY_ID,
        return_snapshot_id=request.return_snapshot_id,
        ordered_risk_factor_ids=FACTORS,
        pre_filter_observation_count=len(request.selected_return_dates),
        post_filter_observation_count=len(request.selected_return_dates),
        ordered_source_sessions=request.selected_return_dates,
        ordered_source_schedule_indices=source_schedule_indices,
        ordered_exclusions=(),
        ordered_column_states=tuple(
            AlignedResidualColumnState(
                risk_factor_id=factor,
                raw_residual_series_id=raw[index].raw_residual_series_id,
                normalized_residual_series_id=normalized[index].normalized_residual_series_id,
                normalization_mean=normalized[index].normalization_mean,
                normalization_sample_sd=normalized[index].normalization_sample_sd,
                post_normalization_mean=(
                    post_mean := math.fsum(
                        point.normalized_residual for point in normalized[index].ordered_points
                    )
                    / len(normalized[index].ordered_points)
                ),
                post_normalization_sample_variance=(
                    post_variance := math.fsum(
                        (point.normalized_residual - post_mean) ** 2
                        for point in normalized[index].ordered_points
                    )
                    / (len(normalized[index].ordered_points) - 1)
                ),
                mean_reconciliation_residual=abs(post_mean),
                variance_reconciliation_residual=abs(post_variance - 1.0),
            )
            for index, factor in enumerate(FACTORS)
        ),
        raw_residual_matrix_id=raw_matrix.raw_residual_matrix_id,
        normalized_residual_matrix_id=normalized_matrix.normalized_residual_matrix_id,
    )
    state = FilteredHistoricalState(
        conditional_volatility_policy_id=CONDITIONAL_VOLATILITY_POLICY_ID,
        diagnostics_policy_id=VOLATILITY_DIAGNOSTICS_POLICY_ID,
        fallback_policy_id=VOLATILITY_FALLBACK_POLICY_ID,
        symmetric_fallback_enabled=True,
        initialization_policy_id=VOLATILITY_INITIALIZATION_POLICY_ID,
        likelihood_algorithm_id=VOLATILITY_LIKELIHOOD_ID,
        optimizer_policy_id=VOLATILITY_OPTIMIZER_POLICY_ID,
        parameter_constraint_policy_id=VOLATILITY_CONSTRAINT_POLICY_ID,
        presample_variance_policy_id=PRESAMPLE_VARIANCE_POLICY_ID,
        residual_normalization_policy_id=RESIDUAL_NORMALIZATION_POLICY_ID,
        tail_source_policy_id=TAIL_SOURCE_POLICY_ID,
        ten_session_block_policy_id=TEN_SESSION_BLOCK_POLICY_ID,
        ten_session_recursion_policy_id=TEN_SESSION_RECURSION_POLICY_ID,
        weight_policy_id=TEN_SESSION_WEIGHT_POLICY_ID,
        return_snapshot_id=request.return_snapshot_id,
        ordered_factor_fit_states=factor_states,
        aligned_residual_state=aligned,
        ten_session_availability=TenSessionAvailability.FAILED,
        ten_session_reason_code="TEN_SESSION_HISTORY_REQUIRES_1250_ROWS",
        ten_session_source_start_session=None,
        ten_session_source_end_session=None,
        ten_session_source_session_ids=(),
        ten_session_observed_block_count=0,
        _construction_evidence=_FilteredHistoricalConstructionEvidence(
            conditional_variance_series=conditional,
            raw_residual_series=raw,
            normalized_residual_series=normalized,
            raw_residual_matrix=raw_matrix,
            normalized_residual_rows=normalized_rows,
            normalized_residual_matrix=normalized_matrix,
        ),
    )
    return FittedModel(descriptor=descriptor, fit_request=request, fitted_state=state), components


def _student_profile(descriptor: ModelDescriptor) -> StudentTObjectiveProfile:
    covariance = estimate_ledoit_wolf_covariance(RETURNS, require_cholesky=True)
    cutoff = 1.0 + 3.841458820694124 / (2.0 * len(RETURNS))
    fixed_nodes = (
        2.05,
        *(
            2.0 + math.exp(math.log(0.05) + (index / 64.0) * (math.log(198.0) - math.log(0.05)))
            for index in range(1, 64)
        ),
        200.0,
        8.0,
    )
    points: list[StudentTProfilePoint] = []
    for index, nu in enumerate(sorted(set(fixed_nodes))):
        kinds: list[StudentTProfilePointKind] = []
        if nu != 8.0:
            kinds.append(StudentTProfilePointKind.FIXED_PROFILE_NODE)
        if nu == 2.05:
            kinds.append(StudentTProfilePointKind.LR_LOWER)
        if nu == 8.0:
            kinds.extend(
                (
                    StudentTProfilePointKind.OPTIMIZER_RESULT,
                    StudentTProfilePointKind.SELECTED_OPTIMUM,
                )
            )
        if nu == 200.0:
            kinds.append(StudentTProfilePointKind.LR_UPPER)
        points.append(
            StudentTProfilePoint(
                profile_point_index=index,
                nu=nu,
                objective_per_observation=1.0,
                point_kinds=tuple(kinds),
                likelihood_ratio_cutoff=cutoff,
                inside_likelihood_ratio_interval=True,
            )
        )
    return StudentTObjectiveProfile(
        model_id=descriptor.model_id,
        likelihood_policy_id=STUDENT_T_LIKELIHOOD_POLICY_ID,
        optimizer_policy_id=STUDENT_T_OPTIMIZER_POLICY_ID,
        uncertainty_policy_id=STUDENT_T_UNCERTAINTY_POLICY_ID,
        return_snapshot_id=SHA_2,
        ordered_risk_factor_ids=FACTORS,
        covariance_estimate=covariance,
        degrees_of_freedom_lower_bound=2.05,
        degrees_of_freedom_upper_bound=200.0,
        selected_degrees_of_freedom=8.0,
        ordered_profile_points=tuple(points),
    )


def _student_fitted() -> tuple[FittedModel, StudentTObjectiveProfile]:
    descriptor = _descriptor(ModelFamily.STUDENT_T)
    request = _fit_request(descriptor)
    covariance = estimate_ledoit_wolf_covariance(RETURNS, require_cholesky=True)
    profile = _student_profile(descriptor)
    cutoff = 1.0 + 3.841458820694124 / (2.0 * len(RETURNS))
    root_g_value = -3.841458820694124 / 2.0
    optimizer = StudentTOptimizerEvidence(
        optimizer_policy_id=STUDENT_T_OPTIMIZER_POLICY_ID,
        lower_bound=2.05,
        upper_bound=200.0,
        xatol=1e-10,
        maxiter=2000,
        optimizer_success=True,
        iteration_count=1,
        function_evaluation_count=1,
        ordered_objective_evaluations=(
            StudentTObjectiveEvaluation(0, StudentTObjectivePhase.BOUNDED_OPTIMIZER, 8.0, 1.0),
            StudentTObjectiveEvaluation(1, StudentTObjectivePhase.LOWER_ENDPOINT, 2.05, 2.0),
            StudentTObjectiveEvaluation(2, StudentTObjectivePhase.UPPER_ENDPOINT, 200.0, 3.0),
            StudentTObjectiveEvaluation(
                3,
                StudentTObjectivePhase.SELECTED_RECOMPUTATION,
                8.0,
                1.0,
            ),
        ),
        interior_candidate_nu=8.0,
        interior_candidate_objective=1.0,
        lower_endpoint_objective=2.0,
        upper_endpoint_objective=3.0,
        selected_candidate_source=StudentTCandidateSource.INTERIOR,
        selected_degrees_of_freedom=8.0,
        selected_objective_per_observation=1.0,
        lower_bound_distance=5.95,
        upper_bound_distance=192.0,
        objective_reconciliation_residual=0.0,
        termination_code="ACCEPTED",
    )
    lower_root = StudentTProfileRootEvidence(
        side=StudentTProfileSide.LOWER,
        status=StudentTProfileRootStatus.BOUND_TRUNCATED,
        bracket_lower=2.05,
        bracket_upper=8.0,
        endpoint=2.05,
        iteration_count=0,
        function_evaluation_count=1,
        ordered_evaluations=(StudentTProfileRootEvaluation(0, 2.05, 1.0, root_g_value),),
    )
    upper_root = StudentTProfileRootEvidence(
        side=StudentTProfileSide.UPPER,
        status=StudentTProfileRootStatus.BOUND_TRUNCATED,
        bracket_lower=8.0,
        bracket_upper=200.0,
        endpoint=200.0,
        iteration_count=0,
        function_evaluation_count=1,
        ordered_evaluations=(StudentTProfileRootEvaluation(0, 200.0, 1.0, root_g_value),),
    )
    likelihood = StudentTProfileLikelihoodEvidence(
        uncertainty_policy_id=STUDENT_T_UNCERTAINTY_POLICY_ID,
        likelihood_ratio_constant=3.841458820694124,
        likelihood_ratio_objective_cutoff=cutoff,
        lower_root=lower_root,
        upper_root=upper_root,
        lower_95=2.05,
        upper_95=200.0,
        lower_truncated=True,
        upper_truncated=True,
        relative_profile_width=(200.0 - 2.05) / 8.0,
        flat_profile_warning=True,
        objective_profile_id=profile.objective_profile_id,
    )
    factor = (8.0 - 2.0) / 8.0
    scale = tuple(tuple(value * factor for value in row) for row in covariance.covariance)
    assessed_scale_health = assess_covariance_health(scale, require_cholesky=True).evidence
    health = ScaleMatrixHealth(
        policy_id=COVARIANCE_HEALTH_POLICY_ID,
        original_relative_symmetry_residual=(
            assessed_scale_health.original_relative_symmetry_residual
        ),
        symmetrized=assessed_scale_health.symmetrized,
        minimum_eigenvalue=assessed_scale_health.minimum_eigenvalue,
        maximum_eigenvalue=assessed_scale_health.maximum_eigenvalue,
        condition_number=assessed_scale_health.condition_number,
        cholesky_status=assessed_scale_health.cholesky_status,
        finding_codes=tuple(str(code) for code in assessed_scale_health.finding_codes),
    )
    state = StudentTFittedState(
        covariance_estimate=covariance,
        matrix_health_policy_id=COVARIANCE_HEALTH_POLICY_ID,
        likelihood_policy_id=STUDENT_T_LIKELIHOOD_POLICY_ID,
        optimizer_policy_id=STUDENT_T_OPTIMIZER_POLICY_ID,
        uncertainty_policy_id=STUDENT_T_UNCERTAINTY_POLICY_ID,
        return_snapshot_id=SHA_2,
        ordered_risk_factor_ids=FACTORS,
        degrees_of_freedom_bounds=(2.05, 200.0),
        degrees_of_freedom=8.0,
        objective_per_observation=1.0,
        optimizer_evidence=optimizer,
        profile_likelihood_evidence=likelihood,
        objective_profile_id=profile.objective_profile_id,
        covariance_to_scale_factor=factor,
        scale_matrix=scale,
        scale_matrix_health=health,
        finding_codes=("STUDENT_T_FLAT_PROFILE_WARNING",),
        _objective_profile=profile,
    )
    return FittedModel(descriptor=descriptor, fit_request=request, fitted_state=state), profile


def _fhs_scenario_identities(
    fitted: FittedModel,
    records: dict[str, object],
) -> tuple[ScenarioVectorIdentity, ScenarioSetIdentity]:
    normalized_rows = records["normalized_rows"]
    assert isinstance(normalized_rows, tuple)
    vector = ScenarioVectorIdentity(
        child_calculation_id=SHA_1,
        model_id=fitted.descriptor.model_id,
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
        evaluation_algorithm_id=DETERMINISTIC_FILTERED_HISTORICAL_1D_ID,
        horizon=Horizon.ONE_US_SESSION,
        scenario_id="fhs-1d-2026-08-04",
        enumeration_index=0,
        return_snapshot_id=SHA_2,
        ordered_risk_factor_ids=FACTORS,
        ordered_source_session_ids=(DATES[0],),
        ordered_source_row_ids=(normalized_rows[0].normalized_residual_row_id,),
        ordered_joint_log_returns=(0.25, -0.25),
        ordered_fhs_variance_path=tuple(
            FhsVarianceStep(
                step_index=1,
                risk_factor_id=factor,
                source_session=DATES[0],
                source_schedule_index=0,
                source_row_id=normalized_rows[0].normalized_residual_row_id,
                normalized_residual=(0.5, -0.5)[index],
                conditional_variance_before=0.25,
                generated_step_log_return=(0.25, -0.25)[index],
                conditional_variance_after=None,
                recursion_policy_id=None,
            )
            for index, factor in enumerate(FACTORS)
        ),
    )
    scenario_set = ScenarioSetIdentity(
        child_calculation_id=SHA_1,
        model_id=fitted.descriptor.model_id,
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
        evaluation_algorithm_id=DETERMINISTIC_FILTERED_HISTORICAL_1D_ID,
        horizon=Horizon.ONE_US_SESSION,
        enumeration_policy_id=DETERMINISTIC_FILTERED_HISTORICAL_1D_ID,
        weight_policy_id=TEN_SESSION_WEIGHT_POLICY_ID,
        return_snapshot_id=SHA_2,
        ordered_risk_factor_ids=FACTORS,
        ordered_scenarios=(
            ScenarioSetEntry(
                scenario_id=vector.scenario_id,
                scenario_vector_id=vector.scenario_vector_id,
                enumeration_index=0,
                weight=1.0,
                ordered_source_session_ids=vector.ordered_source_session_ids,
                ordered_source_row_ids=vector.ordered_source_row_ids,
            ),
        ),
    )
    return vector, scenario_set


def _evaluation_request(
    fitted: FittedModel,
    method: EvaluationMethod,
    horizon: Horizon,
    *,
    output: OutputDiscriminant,
) -> ModelEvaluationRequest:
    analytical = method in {EvaluationMethod.ANALYTICAL, EvaluationMethod.ANALYTICAL_DELTA_T}
    stochastic = method is EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION
    return ModelEvaluationRequest(
        child_calculation_id=SHA_1,
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=method,
        horizon=horizon,
        requested_var_confidences=(
            (0.95, 0.975, 0.99)
            if horizon is Horizon.ONE_US_SESSION
            else TEN_SESSION_VAR_CONFIDENCES
        ),
        requested_es_confidences=(
            (0.975, 0.99) if horizon is Horizon.ONE_US_SESSION else TEN_SESSION_ES_CONFIDENCES
        ),
        ordered_risk_factor_ids=FACTORS,
        requested_output=output,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        requested_scenario_count=10_000 if stochastic else None,
        scenario_profile=ScenarioProfile.DEVELOPMENT if stochastic else None,
        semantic_stream_identity=(
            CanonicalObject({"stream_id": "normal-mc-test"}) if stochastic else None
        ),
        analytical_exposure=(
            AnalyticalExposureInput(
                portfolio_snapshot_id=SHA_4,
                valuation_policy_id="SYNTHETIC_ANALYTICAL_VALUATION_V1",
                currency="USD",
                current_value=100.0,
                ordered_risk_factor_ids=FACTORS,
                signed_dollar_exposures=(60.0, 40.0),
            )
            if analytical
            else None
        ),
    )


def test_m4_registry_configuration_preimages_and_model_ids_are_golden() -> None:
    historical = _descriptor(ModelFamily.HISTORICAL_SIMULATION)
    fhs = _descriptor(ModelFamily.FILTERED_HISTORICAL_SIMULATION)
    fhs_no_fallback = _descriptor(
        ModelFamily.FILTERED_HISTORICAL_SIMULATION,
        symmetric_fallback_enabled=False,
    )
    student = _descriptor(ModelFamily.STUDENT_T)

    expected = {
        historical: (
            "config-sha256-fde36ed25ca720baf912043c9af9d8fd66606072fc4d813cdb6f1173be8438ad",
            "model-sha256-2437b671378418cdb235cf021628071f40270287ed32b29ae7a6431ebc054212",
            HISTORICAL_MULTI_HORIZON_WINDOW_FIT_ID,
        ),
        fhs: (
            "config-sha256-6f86c43cd96aace3589445fe8a29f491a4dc63c6501722d1b8bdf54dde489a6c",
            "model-sha256-d202ccb654f0355278bbd7fd3cd3516f8ddfda75484e767a39cdfa6fbab9dc5a",
            FILTERED_HISTORICAL_GJR_GARCH_FIT_ID,
        ),
        fhs_no_fallback: (
            "config-sha256-0c33efcf1b4cb1bc93669041a7600ad07804c2400dfe340c97859482d01a3d3d",
            "model-sha256-1c2a25cdf1c449c5bf927f3263375dd2d907f917bebd98a34b6f0ac605e8fd00",
            FILTERED_HISTORICAL_GJR_GARCH_FIT_ID,
        ),
        student: (
            "config-sha256-d49842c4ea4d5ac55ebc6e53f95ef6527cad1df03aa837922125086a77e0b5dc",
            "model-sha256-35c3cd3fd6a3dadc64558ad6dda27976b7b85bb3f38ace358f1d775d93b7c931",
            COVARIANCE_MATCHED_STUDENT_T_FIT_ID,
        ),
    }
    for descriptor, (configuration_id, model_id, fit_id) in expected.items():
        assert descriptor.model_configuration_id == configuration_id
        assert descriptor.model_id == model_id
        assert descriptor.fit_algorithm_id == fit_id
        assert descriptor.model_semantic_version == "2.0.0"
        assert descriptor.model_identity_schema_version == "2.0"
        assert descriptor.configuration_schema_version == "2.0"
        assert descriptor.diagnostics_schema_version == "2.0"
        assert all(
            set(row.identity_payload())
            == {
                "evaluation_algorithm_id",
                "evaluation_method",
                "horizon",
                "output_discriminant",
            }
            for row in descriptor.supported_evaluation_capabilities
        )

    assert historical.configuration_payload() == {
        "configuration_schema_version": "2.0",
        "historical_return_policy_id": UNCHANGED_ROW_POLICY_ID,
        "one_session_weight_policy_id": EQUAL_WEIGHT_POLICY_ID,
        "tail_source_policy_id": TAIL_SOURCE_POLICY_ID,
        "ten_session_block_policy_id": TEN_SESSION_BLOCK_POLICY_ID,
        "ten_session_weight_policy_id": TEN_SESSION_WEIGHT_POLICY_ID,
    }
    assert fhs.configuration_payload() == {
        "conditional_volatility_policy_id": CONDITIONAL_VOLATILITY_POLICY_ID,
        "configuration_schema_version": "2.0",
        "diagnostics_policy_id": VOLATILITY_DIAGNOSTICS_POLICY_ID,
        "fallback_policy_id": VOLATILITY_FALLBACK_POLICY_ID,
        "initialization_policy_id": VOLATILITY_INITIALIZATION_POLICY_ID,
        "likelihood_algorithm_id": VOLATILITY_LIKELIHOOD_ID,
        "optimizer_policy_id": VOLATILITY_OPTIMIZER_POLICY_ID,
        "parameter_constraint_policy_id": VOLATILITY_CONSTRAINT_POLICY_ID,
        "presample_variance_policy_id": PRESAMPLE_VARIANCE_POLICY_ID,
        "residual_normalization_policy_id": RESIDUAL_NORMALIZATION_POLICY_ID,
        "symmetric_fallback_enabled": True,
        "tail_source_policy_id": TAIL_SOURCE_POLICY_ID,
        "ten_session_block_policy_id": TEN_SESSION_BLOCK_POLICY_ID,
        "ten_session_recursion_policy_id": TEN_SESSION_RECURSION_POLICY_ID,
        "weight_policy_id": TEN_SESSION_WEIGHT_POLICY_ID,
    }
    assert student.configuration_payload() == {
        "configuration_schema_version": "2.0",
        "covariance_policy_id": "LEDOIT_WOLF_SCALED_IDENTITY_V1",
        "degrees_of_freedom_lower_bound": 2.05,
        "degrees_of_freedom_upper_bound": 200.0,
        "likelihood_policy_id": STUDENT_T_LIKELIHOOD_POLICY_ID,
        "matrix_health_policy_id": COVARIANCE_HEALTH_POLICY_ID,
        "optimizer_policy_id": STUDENT_T_OPTIMIZER_POLICY_ID,
        "uncertainty_policy_id": STUDENT_T_UNCERTAINTY_POLICY_ID,
    }

    assert fhs.model_configuration_id != fhs_no_fallback.model_configuration_id
    assert fhs.model_id != fhs_no_fallback.model_id
    assert fhs.configuration_payload()["symmetric_fallback_enabled"] is True
    assert fhs_no_fallback.configuration_payload()["symmetric_fallback_enabled"] is False


def test_component_preimages_and_ids_are_golden_and_mutation_sensitive() -> None:
    descriptor = _descriptor(ModelFamily.FILTERED_HISTORICAL_SIMULATION)
    records = _component_records(descriptor)
    conditional = records["conditional"]
    raw = records["raw"]
    normalized = records["normalized"]
    normalized_rows = records["normalized_rows"]
    raw_matrix = records["raw_matrix"]
    normalized_matrix = records["normalized_matrix"]
    observed = records["observed_row"]
    assert isinstance(conditional, tuple)
    assert isinstance(raw, tuple)
    assert isinstance(normalized, tuple)
    assert isinstance(normalized_rows, tuple)
    assert isinstance(raw_matrix, RawResidualMatrix)
    assert isinstance(normalized_matrix, NormalizedResidualMatrix)
    assert isinstance(observed, ObservedReturnRow)

    assert conditional[0].conditional_variance_series_id == (
        "sha256-d357b63a5d4f423f4c519b210533f54a18fdac4829719590a6a100f396906383"
    )
    assert raw[0].raw_residual_series_id == (
        "sha256-b11dcedb2f3b51631b80b5861ec199f04e404e4f3214e3a49b453aa74fb1cb41"
    )
    assert normalized[0].normalized_residual_series_id == (
        "sha256-984fa6d3415afecaf027a71b571a68f700cfa90d4dd0771373503e8d1c38df46"
    )
    assert raw_matrix.raw_residual_matrix_id == (
        "sha256-6fc5013e0ad4a52a226946f353f482a84a299e48a24b7b4379f8221006a0e664"
    )
    assert normalized_rows[0].normalized_residual_row_id == (
        "sha256-7d1fe117483494ebfef27cb80e1e5a154191632b6a2e576d9f21783202ab17e6"
    )
    assert normalized_matrix.normalized_residual_matrix_id == (
        "sha256-0daf8b3cfe0d840c01bc3d759fb7afde9389dd471d464b38e69fc4e2ff553bcf"
    )
    assert observed.observed_return_row_id == (
        "sha256-c0aaf2ac983bf478a1ff4dde349445ff02837061c5c8ef122ce567e8a2fd09df"
    )

    changed = replace(conditional[0], one_step_forecast_variance=0.26)
    assert changed.conditional_variance_series_id != conditional[0].conditional_variance_series_id
    assert canonical_json(conditional[0].identity_payload()).startswith("{")


def test_every_d120_section_five_record_has_the_exact_closed_preimage_keys() -> None:
    historical = _historical_fitted()
    fhs, components = _fhs_fitted()
    student, profile = _student_fitted()
    vector, scenario_set = _fhs_scenario_identities(fhs, components)
    conditional = components["conditional"]
    raw = components["raw"]
    normalized = components["normalized"]
    normalized_rows = components["normalized_rows"]
    raw_matrix = components["raw_matrix"]
    normalized_matrix = components["normalized_matrix"]
    observed = components["observed_row"]
    assert isinstance(conditional, tuple)
    assert isinstance(raw, tuple)
    assert isinstance(normalized, tuple)
    assert isinstance(normalized_rows, tuple)
    assert isinstance(raw_matrix, RawResidualMatrix)
    assert isinstance(normalized_matrix, NormalizedResidualMatrix)
    assert isinstance(observed, ObservedReturnRow)
    assert isinstance(historical.fitted_state, HistoricalMultiHorizonState)
    assert isinstance(fhs.fitted_state, FilteredHistoricalState)
    assert isinstance(student.fitted_state, StudentTFittedState)
    fhs_state = fhs.fitted_state
    student_state = student.fitted_state
    factor_state = fhs_state.ordered_factor_fit_states[0]
    attempt = factor_state.ordered_optimizer_attempts[0]
    root = student_state.profile_likelihood_evidence.lower_root
    variance_path = vector.ordered_fhs_variance_path
    assert variance_path is not None

    records: dict[str, _CanonicalRecord] = {
        "conditional_variance_point": conditional[0].ordered_points[0],
        "conditional_variance_series": conditional[0],
        "raw_residual_point": raw[0].ordered_points[0],
        "raw_residual_series": raw[0],
        "normalized_residual_point": normalized[0].ordered_points[0],
        "normalized_residual_series": normalized[0],
        "raw_residual_matrix_row": raw_matrix.ordered_rows[0],
        "raw_residual_matrix": raw_matrix,
        "normalized_residual_row": normalized_rows[0],
        "normalized_residual_matrix_row": normalized_matrix.ordered_rows[0],
        "normalized_residual_matrix": normalized_matrix,
        "observed_return_row": observed,
        "student_t_profile_point": profile.ordered_profile_points[0],
        "student_t_objective_profile": profile,
        "historical_multi_horizon_state": historical.fitted_state,
        "volatility_objective_record": attempt.ordered_objective_records[0],
        "volatility_optimizer_attempt": attempt,
        "volatility_residual_diagnostics": factor_state.residual_diagnostics,
        "volatility_factor_fit_state": factor_state,
        "aligned_residual_column_state": fhs_state.aligned_residual_state.ordered_column_states[0],
        "aligned_residual_state": fhs_state.aligned_residual_state,
        "filtered_historical_state": fhs_state,
        "student_t_objective_evaluation": (
            student_state.optimizer_evidence.ordered_objective_evaluations[0]
        ),
        "student_t_optimizer_evidence": student_state.optimizer_evidence,
        "student_t_profile_root_evaluation": root.ordered_evaluations[0],
        "student_t_profile_root_evidence": root,
        "student_t_profile_likelihood_evidence": student_state.profile_likelihood_evidence,
        "scale_matrix_health": student_state.scale_matrix_health,
        "student_t_fitted_state": student_state,
        "fhs_variance_step": variance_path[0],
        "scenario_vector_identity": vector,
        "scenario_set_entry": scenario_set.ordered_scenarios[0],
        "scenario_set_identity": scenario_set,
    }
    expected: dict[str, set[str]] = {
        "conditional_variance_point": {
            "source_session",
            "source_schedule_index",
            "source_return_id",
            "return_value",
            "conditional_variance",
        },
        "conditional_variance_series": {
            "conditional_variance_series_identity_schema_version",
            "model_id",
            "conditional_volatility_policy_id",
            "presample_variance_policy_id",
            "return_snapshot_id",
            "risk_factor_id",
            "selected_specification",
            "omega",
            "alpha",
            "gamma",
            "beta",
            "presample_variance",
            "ordered_points",
            "one_step_forecast_variance",
        },
        "raw_residual_point": {
            "source_session",
            "source_schedule_index",
            "source_return_id",
            "raw_standardized_residual",
        },
        "raw_residual_series": {
            "raw_residual_series_identity_schema_version",
            "model_id",
            "conditional_variance_series_id",
            "return_snapshot_id",
            "risk_factor_id",
            "ordered_points",
        },
        "normalized_residual_point": {
            "source_session",
            "source_schedule_index",
            "normalized_residual",
        },
        "normalized_residual_series": {
            "normalized_residual_series_identity_schema_version",
            "model_id",
            "residual_normalization_policy_id",
            "raw_residual_series_id",
            "return_snapshot_id",
            "risk_factor_id",
            "normalization_mean",
            "normalization_sample_sd",
            "ordered_points",
        },
        "raw_residual_matrix_row": {
            "source_session",
            "source_schedule_index",
            "ordered_raw_standardized_residuals",
        },
        "raw_residual_matrix": {
            "raw_residual_matrix_identity_schema_version",
            "model_id",
            "return_snapshot_id",
            "ordered_risk_factor_ids",
            "ordered_raw_residual_series_ids",
            "ordered_rows",
        },
        "normalized_residual_row": {
            "normalized_residual_row_identity_schema_version",
            "model_id",
            "return_snapshot_id",
            "residual_normalization_policy_id",
            "source_session",
            "source_schedule_index",
            "ordered_risk_factor_ids",
            "ordered_normalized_residuals",
        },
        "normalized_residual_matrix_row": {
            "source_session",
            "source_schedule_index",
            "source_row_id",
            "ordered_normalized_residuals",
        },
        "normalized_residual_matrix": {
            "normalized_residual_matrix_identity_schema_version",
            "model_id",
            "return_snapshot_id",
            "residual_normalization_policy_id",
            "raw_residual_matrix_id",
            "ordered_risk_factor_ids",
            "ordered_normalized_residual_series_ids",
            "ordered_rows",
        },
        "observed_return_row": {
            "observed_return_row_identity_schema_version",
            "return_snapshot_id",
            "source_session",
            "source_schedule_index",
            "ordered_risk_factor_ids",
            "ordered_source_return_ids",
            "ordered_log_returns",
        },
        "student_t_profile_point": {
            "profile_point_index",
            "nu",
            "objective_per_observation",
            "point_kinds",
            "likelihood_ratio_cutoff",
            "inside_likelihood_ratio_interval",
        },
        "student_t_objective_profile": {
            "student_t_objective_profile_identity_schema_version",
            "model_id",
            "likelihood_policy_id",
            "optimizer_policy_id",
            "uncertainty_policy_id",
            "return_snapshot_id",
            "ordered_risk_factor_ids",
            "covariance_estimate",
            "degrees_of_freedom_lower_bound",
            "degrees_of_freedom_upper_bound",
            "selected_degrees_of_freedom",
            "ordered_profile_points",
        },
        "historical_multi_horizon_state": {
            "historical_return_policy_id",
            "one_session_weight_policy_id",
            "ten_session_block_policy_id",
            "ten_session_weight_policy_id",
            "tail_source_policy_id",
            "return_snapshot_id",
            "ordered_selected_end_session_dates",
            "observed_one_session_scenario_count",
            "ten_session_availability",
            "ten_session_reason_code",
            "ten_session_source_start_session",
            "ten_session_source_end_session",
            "ten_session_source_session_ids",
            "ten_session_observed_block_count",
        },
        "volatility_objective_record": {
            "record_index",
            "record_kind",
            "objective_per_observation",
        },
        "volatility_optimizer_attempt": {
            "attempt_index",
            "specification",
            "start_number",
            "initial_kappa",
            "initial_omega",
            "initial_alpha",
            "initial_gamma",
            "initial_beta",
            "initial_objective",
            "solver_success",
            "solver_status_code",
            "iteration_count",
            "function_evaluation_count",
            "jacobian_evaluation_count",
            "ordered_objective_records",
            "invalid_trial_evaluation_index",
            "returned_kappa",
            "returned_omega",
            "returned_alpha",
            "returned_gamma",
            "returned_beta",
            "returned_objective",
            "returned_nonfinite_fields",
            "relative_objective_change",
            "constraint_margin",
            "minimum_conditional_variance",
            "one_step_forecast_variance",
            "objective_reconciliation_residual",
            "termination_code",
            "selected",
        },
        "volatility_residual_diagnostics": {
            "diagnostics_policy_id",
            "residual_observation_count",
            "residual_mean",
            "residual_sample_variance",
            "residual_skewness",
            "residual_excess_kurtosis",
            "residual_minimum",
            "residual_maximum",
            "residual_autocorrelation_lag_10",
            "residual_autocorrelation_lag_20",
            "squared_residual_autocorrelation_lag_10",
            "squared_residual_autocorrelation_lag_20",
            "residual_ljung_box_q_10",
            "residual_ljung_box_p_10",
            "residual_ljung_box_q_20",
            "residual_ljung_box_p_20",
            "squared_residual_ljung_box_q_10",
            "squared_residual_ljung_box_p_10",
            "squared_residual_ljung_box_q_20",
            "squared_residual_ljung_box_p_20",
            "arch_lm_statistic_10",
            "arch_lm_p_10",
            "arch_lm_statistic_20",
            "arch_lm_p_20",
            "nonnegativity_boundary_distance",
            "persistence",
            "finding_codes",
        },
        "volatility_factor_fit_state": {
            "risk_factor_id",
            "selected_specification",
            "conditional_volatility_policy_id",
            "fit_algorithm_id",
            "likelihood_algorithm_id",
            "optimizer_policy_id",
            "diagnostics_policy_id",
            "fallback_policy_id",
            "symmetric_fallback_enabled",
            "fallback_used",
            "primary_failure_codes",
            "initialization_policy_id",
            "parameter_constraint_policy_id",
            "presample_variance_policy_id",
            "presample_variance",
            "initialization_floor",
            "omega",
            "alpha",
            "gamma",
            "beta",
            "persistence",
            "ordered_optimizer_attempts",
            "selected_attempt_index",
            "selected_start_number",
            "objective_per_observation",
            "conditional_variance_series_id",
            "raw_residual_series_id",
            "normalized_residual_series_id",
            "one_step_forecast_variance",
            "residual_diagnostics",
            "finding_codes",
        },
        "aligned_residual_column_state": {
            "risk_factor_id",
            "raw_residual_series_id",
            "normalized_residual_series_id",
            "normalization_mean",
            "normalization_sample_sd",
            "post_normalization_mean",
            "post_normalization_sample_variance",
            "mean_reconciliation_residual",
            "variance_reconciliation_residual",
        },
        "aligned_residual_state": {
            "residual_normalization_policy_id",
            "return_snapshot_id",
            "ordered_risk_factor_ids",
            "pre_filter_observation_count",
            "post_filter_observation_count",
            "ordered_source_sessions",
            "ordered_source_schedule_indices",
            "ordered_exclusions",
            "ordered_column_states",
            "raw_residual_matrix_id",
            "normalized_residual_matrix_id",
        },
        "filtered_historical_state": {
            "conditional_volatility_policy_id",
            "diagnostics_policy_id",
            "fallback_policy_id",
            "symmetric_fallback_enabled",
            "initialization_policy_id",
            "likelihood_algorithm_id",
            "optimizer_policy_id",
            "parameter_constraint_policy_id",
            "presample_variance_policy_id",
            "residual_normalization_policy_id",
            "tail_source_policy_id",
            "ten_session_block_policy_id",
            "ten_session_recursion_policy_id",
            "weight_policy_id",
            "return_snapshot_id",
            "ordered_factor_fit_states",
            "aligned_residual_state",
            "ten_session_availability",
            "ten_session_reason_code",
            "ten_session_source_start_session",
            "ten_session_source_end_session",
            "ten_session_source_session_ids",
            "ten_session_observed_block_count",
        },
        "student_t_objective_evaluation": {
            "evaluation_index",
            "phase",
            "nu",
            "objective_per_observation",
        },
        "student_t_optimizer_evidence": {
            "optimizer_policy_id",
            "lower_bound",
            "upper_bound",
            "xatol",
            "maxiter",
            "optimizer_success",
            "iteration_count",
            "function_evaluation_count",
            "ordered_objective_evaluations",
            "interior_candidate_nu",
            "interior_candidate_objective",
            "lower_endpoint_objective",
            "upper_endpoint_objective",
            "selected_candidate_source",
            "selected_degrees_of_freedom",
            "selected_objective_per_observation",
            "lower_bound_distance",
            "upper_bound_distance",
            "objective_reconciliation_residual",
            "termination_code",
        },
        "student_t_profile_root_evaluation": {
            "evaluation_index",
            "nu",
            "objective_per_observation",
            "g_value",
        },
        "student_t_profile_root_evidence": {
            "side",
            "status",
            "bracket_lower",
            "bracket_upper",
            "endpoint",
            "iteration_count",
            "function_evaluation_count",
            "ordered_evaluations",
        },
        "student_t_profile_likelihood_evidence": {
            "uncertainty_policy_id",
            "likelihood_ratio_constant",
            "likelihood_ratio_objective_cutoff",
            "lower_root",
            "upper_root",
            "lower_95",
            "upper_95",
            "lower_truncated",
            "upper_truncated",
            "relative_profile_width",
            "flat_profile_warning",
            "objective_profile_id",
        },
        "scale_matrix_health": {
            "policy_id",
            "original_relative_symmetry_residual",
            "symmetrized",
            "minimum_eigenvalue",
            "maximum_eigenvalue",
            "condition_number",
            "cholesky_status",
            "finding_codes",
        },
        "student_t_fitted_state": {
            "covariance_estimate",
            "matrix_health_policy_id",
            "likelihood_policy_id",
            "optimizer_policy_id",
            "uncertainty_policy_id",
            "return_snapshot_id",
            "ordered_risk_factor_ids",
            "degrees_of_freedom_bounds",
            "degrees_of_freedom",
            "objective_per_observation",
            "optimizer_evidence",
            "profile_likelihood_evidence",
            "objective_profile_id",
            "covariance_to_scale_factor",
            "scale_matrix",
            "scale_matrix_health",
            "finding_codes",
        },
        "fhs_variance_step": {
            "step_index",
            "risk_factor_id",
            "source_session",
            "source_schedule_index",
            "source_row_id",
            "normalized_residual",
            "conditional_variance_before",
            "generated_step_log_return",
            "conditional_variance_after",
            "recursion_policy_id",
        },
        "scenario_vector_identity": {
            "scenario_vector_identity_schema_version",
            "child_calculation_id",
            "model_id",
            "fitted_model_id",
            "evaluation_method",
            "evaluation_algorithm_id",
            "horizon",
            "scenario_id",
            "enumeration_index",
            "return_snapshot_id",
            "ordered_risk_factor_ids",
            "ordered_source_session_ids",
            "ordered_source_row_ids",
            "ordered_joint_log_returns",
            "ordered_fhs_variance_path",
        },
        "scenario_set_entry": {
            "scenario_id",
            "scenario_vector_id",
            "enumeration_index",
            "weight",
            "ordered_source_session_ids",
            "ordered_source_row_ids",
        },
        "scenario_set_identity": {
            "scenario_set_identity_schema_version",
            "child_calculation_id",
            "model_id",
            "fitted_model_id",
            "evaluation_method",
            "evaluation_algorithm_id",
            "horizon",
            "enumeration_policy_id",
            "weight_policy_id",
            "return_snapshot_id",
            "ordered_risk_factor_ids",
            "ordered_scenarios",
        },
    }

    assert records.keys() == expected.keys()
    for name, record in records.items():
        assert set(record.canonical_payload()) == expected[name], name

    expected_model_identity_keys = {
        "code_source_id",
        "evaluation_capabilities",
        "fit_algorithm_id",
        "model_configuration_id",
        "model_family",
        "model_identity_schema_version",
        "model_semantic_version",
        "registered_model_slug",
    }
    expected_fitted_identity_keys = {
        "code_source_id",
        "fit_algorithm_id",
        "fit_as_of",
        "fitted_model_identity_schema_version",
        "fitted_state",
        "forecast_session",
        "model_configuration_id",
        "model_id",
        "numerical_execution_profile_id",
        "ordered_risk_factor_ids",
        "return_snapshot_id",
        "selected_observation_count",
        "selected_return_end_session",
        "selected_return_start_session",
        "source_market_snapshot_id",
    }
    for fitted in (historical, fhs, student):
        assert set(fitted.descriptor.identity_payload()) == expected_model_identity_keys
        assert set(fitted.identity_payload()) == expected_fitted_identity_keys


def test_d122_initial_evaluation_and_evaluator_index_domains_are_exact() -> None:
    invalid_initial = _optimizer_attempt_without_result(
        termination_code=VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL,
        invalid_trial_evaluation_index=0,
    )
    assert invalid_initial.canonical_payload()["initial_objective"] is None
    assert invalid_initial.canonical_payload()["ordered_objective_records"] == []

    finite_initial = VolatilityObjectiveRecord(
        record_index=0,
        record_kind=VolatilityObjectiveRecordKind.INITIAL,
        objective_per_observation=1.0,
    )
    callback = VolatilityObjectiveRecord(
        record_index=1,
        record_kind=VolatilityObjectiveRecordKind.CALLBACK,
        objective_per_observation=0.9,
    )
    mid_optimization_invalid = replace(
        _optimizer_attempt_without_result(
            termination_code=VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL,
            invalid_trial_evaluation_index=7,
        ),
        ordered_objective_records=(finite_initial, callback),
    )
    assert mid_optimization_invalid.invalid_trial_evaluation_index == 7
    assert tuple(
        row.record_index for row in mid_optimization_invalid.ordered_objective_records
    ) == (0, 1)

    invalid_mutations = (
        {"initial_objective": 1.0},
        {"ordered_objective_records": (finite_initial,)},
        {"invalid_trial_evaluation_index": 1},
        {
            "invalid_trial_evaluation_index": None,
            "termination_code": VolatilityTerminationCode.OPTIMIZER_EXCEPTION,
        },
    )
    for mutation in invalid_mutations:
        with pytest.raises(ModelContractError):
            replace(invalid_initial, **mutation)

    with pytest.raises(ModelContractError):
        replace(
            mid_optimization_invalid,
            invalid_trial_evaluation_index=None,
            termination_code=VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL,
        )
    with pytest.raises(ModelContractError):
        replace(
            mid_optimization_invalid,
            invalid_trial_evaluation_index=0,
        )

    accepted = _optimizer_attempt(0, selected=True)
    initial_record, returned_record = accepted.ordered_objective_records
    invalid_record_sequences = (
        (replace(initial_record, objective_per_observation=1.1), returned_record),
        (replace(initial_record, record_kind=VolatilityObjectiveRecordKind.CALLBACK),),
        (initial_record, replace(returned_record, record_index=2)),
        (
            initial_record,
            returned_record,
            VolatilityObjectiveRecord(
                record_index=2,
                record_kind=VolatilityObjectiveRecordKind.CALLBACK,
                objective_per_observation=0.4,
            ),
        ),
    )
    for records in invalid_record_sequences:
        with pytest.raises(ModelContractError):
            replace(accepted, ordered_objective_records=records)
    with pytest.raises(ModelContractError):
        replace(accepted, returned_objective=0.6)


def test_d122_returned_nonfinite_evidence_is_closed_and_json_safe() -> None:
    accepted = _optimizer_attempt(0, selected=True)
    nonfinite_coordinate = replace(
        accepted,
        returned_alpha=None,
        returned_objective=None,
        returned_nonfinite_fields=("returned_alpha",),
        ordered_objective_records=accepted.ordered_objective_records[:1],
        relative_objective_change=None,
        constraint_margin=None,
        minimum_conditional_variance=None,
        one_step_forecast_variance=None,
        objective_reconciliation_residual=None,
        termination_code=VolatilityTerminationCode.RETURNED_POINT_NONFINITE,
        selected=False,
    )
    payload = nonfinite_coordinate.canonical_payload()
    assert payload["returned_alpha"] is None
    assert payload["returned_nonfinite_fields"] == ["returned_alpha"]
    keys = tuple(payload)
    assert keys.index("returned_nonfinite_fields") == keys.index("returned_objective") + 1
    assert "NaN" not in canonical_json(payload)
    assert "Infinity" not in canonical_json(payload)

    nonfinite_objective = replace(
        accepted,
        returned_objective=None,
        returned_nonfinite_fields=("returned_objective",),
        ordered_objective_records=accepted.ordered_objective_records[:1],
        relative_objective_change=None,
        constraint_margin=None,
        minimum_conditional_variance=None,
        one_step_forecast_variance=None,
        objective_reconciliation_residual=None,
        termination_code=VolatilityTerminationCode.RETURNED_POINT_NONFINITE,
        selected=False,
    )
    assert nonfinite_objective.returned_objective is None

    invalid_returned_variance = replace(
        accepted,
        returned_objective=None,
        returned_nonfinite_fields=(),
        ordered_objective_records=accepted.ordered_objective_records[:1],
        invalid_trial_evaluation_index=9,
        relative_objective_change=None,
        constraint_margin=None,
        minimum_conditional_variance=None,
        one_step_forecast_variance=None,
        objective_reconciliation_residual=None,
        termination_code=VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL,
        selected=False,
    )
    assert invalid_returned_variance.invalid_trial_evaluation_index == 9

    for fields in (
        ("returned_omega", "returned_alpha"),
        ("returned_alpha", "returned_alpha"),
        ("returned_unknown",),
    ):
        with pytest.raises(ModelContractError):
            replace(nonfinite_coordinate, returned_nonfinite_fields=fields)

    with pytest.raises(ModelContractError) as captured:
        replace(accepted, returned_alpha=float("nan"))
    assert captured.value.code == FailureCode("MODEL_CONTRACT_FLOAT64_INVALID")
    with pytest.raises(ModelContractError):
        replace(nonfinite_coordinate, returned_alpha=0.1)
    with pytest.raises(ModelContractError):
        replace(accepted, returned_alpha=None)

    no_result = _optimizer_attempt_without_result(
        termination_code=VolatilityTerminationCode.OPTIMIZER_EXCEPTION
    )
    with pytest.raises(ModelContractError):
        replace(no_result, returned_alpha=0.1)
    with pytest.raises(ModelContractError):
        replace(no_result, returned_nonfinite_fields=("returned_alpha",))
    with pytest.raises(ModelContractError):
        replace(accepted, ordered_objective_records=accepted.ordered_objective_records[:1])
    with pytest.raises(ModelContractError):
        replace(
            nonfinite_coordinate,
            ordered_objective_records=accepted.ordered_objective_records,
        )


def test_d122_termination_precedence_is_representable_and_fail_closed() -> None:
    accepted = _optimizer_attempt(0, selected=True)
    returned_nonfinite = replace(
        accepted,
        returned_alpha=None,
        returned_objective=None,
        returned_nonfinite_fields=("returned_alpha",),
        ordered_objective_records=accepted.ordered_objective_records[:1],
        relative_objective_change=None,
        constraint_margin=None,
        minimum_conditional_variance=None,
        one_step_forecast_variance=None,
        objective_reconciliation_residual=None,
        termination_code=VolatilityTerminationCode.RETURNED_POINT_NONFINITE,
        selected=False,
    )
    solver_failed = replace(
        returned_nonfinite,
        solver_success=False,
        solver_status_code=9,
        termination_code=VolatilityTerminationCode.SOLVER_DID_NOT_CONVERGE,
    )
    invalid_trial = replace(
        solver_failed,
        invalid_trial_evaluation_index=4,
        termination_code=VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL,
    )
    optimizer_exception = _optimizer_attempt_without_result(
        termination_code=VolatilityTerminationCode.OPTIMIZER_EXCEPTION
    )
    parameter_failed = replace(
        accepted,
        minimum_conditional_variance=None,
        one_step_forecast_variance=None,
        relative_objective_change=None,
        objective_reconciliation_residual=None,
        termination_code=VolatilityTerminationCode.PARAMETER_CONSTRAINT_FAILED,
        selected=False,
    )
    variance_failed = replace(
        accepted,
        relative_objective_change=None,
        objective_reconciliation_residual=None,
        termination_code=VolatilityTerminationCode.CONDITIONAL_VARIANCE_POSTCHECK_FAILED,
        selected=False,
    )
    relative_failed = replace(
        accepted,
        objective_reconciliation_residual=None,
        termination_code=VolatilityTerminationCode.RELATIVE_OBJECTIVE_CHANGE_FAILED,
        selected=False,
    )
    reconciliation_failed = replace(
        accepted,
        termination_code=VolatilityTerminationCode.OBJECTIVE_RECONCILIATION_FAILED,
        selected=False,
    )
    later_outcomes = (
        parameter_failed,
        variance_failed,
        relative_failed,
        reconciliation_failed,
    )
    representable = (
        invalid_trial,
        optimizer_exception,
        solver_failed,
        returned_nonfinite,
        *later_outcomes,
        accepted,
    )
    assert {attempt.termination_code for attempt in representable} == set(VolatilityTerminationCode)

    lower_precedence_mutations = (
        (invalid_trial, VolatilityTerminationCode.OPTIMIZER_EXCEPTION),
        (optimizer_exception, VolatilityTerminationCode.SOLVER_DID_NOT_CONVERGE),
        (solver_failed, VolatilityTerminationCode.RETURNED_POINT_NONFINITE),
        (returned_nonfinite, VolatilityTerminationCode.PARAMETER_CONSTRAINT_FAILED),
    )
    for evidence, wrong_termination in lower_precedence_mutations:
        with pytest.raises(ModelContractError):
            replace(evidence, termination_code=wrong_termination)

    exact_postcheck_evidence = {
        parameter_failed: (True, False, False, False, False),
        variance_failed: (True, True, True, False, False),
        relative_failed: (True, True, True, True, False),
        reconciliation_failed: (True, True, True, True, True),
        accepted: (True, True, True, True, True),
    }
    for evidence, expected_presence in exact_postcheck_evidence.items():
        actual_presence = tuple(
            value is not None
            for value in (
                evidence.constraint_margin,
                evidence.minimum_conditional_variance,
                evidence.one_step_forecast_variance,
                evidence.relative_objective_change,
                evidence.objective_reconciliation_residual,
            )
        )
        assert actual_presence == expected_presence

    with pytest.raises(ModelContractError):
        replace(parameter_failed, minimum_conditional_variance=0.2)
    with pytest.raises(ModelContractError):
        replace(variance_failed, relative_objective_change=0.0)
    with pytest.raises(ModelContractError):
        replace(relative_failed, objective_reconciliation_residual=0.0)
    with pytest.raises(ModelContractError):
        replace(accepted, constraint_margin=None)


def test_v2_fitted_model_ids_and_student_profile_id_are_golden() -> None:
    historical = _historical_fitted()
    fhs, _ = _fhs_fitted()
    student, profile = _student_fitted()

    assert historical.fitted_model_id == (
        "fitted-model-sha256-639f0a6e91c331e814d516c8a2b0b1cd39ec20dec2bc6c8c515151230c64884c"
    )
    assert fhs.fitted_model_id == (
        "fitted-model-sha256-034cb1b94bb7263522da7840b33a4e2bb5d4ee091999585e85347aee1a4be897"
    )
    assert profile.objective_profile_id == (
        "sha256-357056843fa00a9e635b1da7c74e6ce2082fb70e7835ee60146441f31d70c220"
    )
    assert student.fitted_model_id == (
        "fitted-model-sha256-00fbca022ade3432bfb2a34e04348e1b4a4562cb9d531a39546cdb75d69ff5ee"
    )


def test_int64_fields_reject_boolean_aliases() -> None:
    historical = _historical_fitted()
    fhs, _ = _fhs_fitted()
    assert isinstance(historical.fitted_state, HistoricalMultiHorizonState)
    assert isinstance(fhs.fitted_state, FilteredHistoricalState)
    factor = fhs.fitted_state.ordered_factor_fit_states[0]

    with pytest.raises(ModelContractError) as captured:
        replace(historical.fitted_state, observed_one_session_scenario_count=True)
    assert captured.value.code == FailureCode("MODEL_CONTRACT_INT64_INVALID")

    with pytest.raises(ModelContractError) as captured:
        replace(factor, selected_attempt_index=False)
    assert captured.value.code == FailureCode("MODEL_CONTRACT_INT64_INVALID")

    with pytest.raises(ModelContractError) as captured:
        replace(factor, selected_start_number=True)
    assert captured.value.code == FailureCode("MODEL_CONTRACT_INT64_INVALID")


def test_ten_session_availability_and_fit_evaluation_lineage_fail_closed() -> None:
    historical = _historical_fitted()
    assert isinstance(historical.fitted_state, HistoricalMultiHorizonState)
    state = historical.fitted_state
    sessions = tuple(date(2020, 1, 1) + timedelta(days=index) for index in range(1250))
    available = replace(
        state,
        ten_session_availability=TenSessionAvailability.AVAILABLE,
        ten_session_reason_code=None,
        ten_session_source_start_session=sessions[0],
        ten_session_source_end_session=sessions[-1],
        ten_session_source_session_ids=sessions,
        ten_session_observed_block_count=1241,
    )
    assert available.ten_session_availability is TenSessionAvailability.AVAILABLE
    with pytest.raises(ModelContractError) as captured:
        replace(
            available,
            ten_session_reason_code="TEN_SESSION_HISTORY_REQUIRES_1250_ROWS",
        )
    assert captured.value.code == FailureCode("MODEL_TEN_SESSION_STATE_INVALID")
    with pytest.raises(ModelContractError) as captured:
        replace(available, ten_session_source_end_session=sessions[-2])
    assert captured.value.code == FailureCode("MODEL_TEN_SESSION_STATE_INVALID")
    with pytest.raises(ModelContractError) as captured:
        replace(available, ten_session_observed_block_count=1240)
    assert captured.value.code == FailureCode("MODEL_TEN_SESSION_STATE_INVALID")

    not_consecutive = replace(
        state,
        ten_session_reason_code="TEN_SESSION_HISTORY_NOT_CONSECUTIVE",
    )
    assert not_consecutive.ten_session_reason_code == "TEN_SESSION_HISTORY_NOT_CONSECUTIVE"
    with pytest.raises(ModelContractError) as captured:
        replace(state, ten_session_reason_code="TEN_SESSION_PARENT_FIT_UNAVAILABLE")
    assert captured.value.code == FailureCode("MODEL_TEN_SESSION_STATE_INVALID")

    with pytest.raises(ModelContractError) as captured:
        FittedModel(
            descriptor=historical.descriptor,
            fit_request=historical.fit_request,
            fitted_state=replace(state, return_snapshot_id=SHA_3),
        )
    assert captured.value.code == FailureCode("MODEL_FITTED_STATE_MISMATCH")

    request = _evaluation_request(
        historical,
        EvaluationMethod.EMPIRICAL_HISTORICAL,
        Horizon.ONE_US_SESSION,
        output=OutputDiscriminant.SCENARIO,
    )
    with pytest.raises(ModelContractError) as captured:
        validate_evaluation_request(
            historical.descriptor,
            historical,
            replace(request, fitted_model_id="fitted-model-sha256-" + "f" * 64),
        )
    assert captured.value.code == FailureCode("MODEL_EVALUATION_LINEAGE_MISMATCH")


def test_deterministic_scenario_vector_and_set_ids_are_golden_and_closed() -> None:
    fitted, records = _fhs_fitted()
    vector, scenario_set = _fhs_scenario_identities(fitted, records)

    assert vector.scenario_vector_id == (
        "sha256-328ab2c3646ab8f15f503aceae837e94e7595b7d7d301edbd4cc0e37da68be90"
    )
    assert scenario_set.scenario_set_id == (
        "sha256-6ffa01e83f1a2a83cfaf27609c07b93802ff2afc4175ce43f554cebb17af30dd"
    )
    with pytest.raises(ModelContractError) as captured:
        replace(vector, scenario_id="fhs-1d-2026-08-05")
    assert captured.value.code == FailureCode("MODEL_SCENARIO_IDENTITY_INVALID")
    duplicated = replace(scenario_set.ordered_scenarios[0], enumeration_index=1)
    with pytest.raises(ModelContractError) as captured:
        replace(
            scenario_set,
            ordered_scenarios=(scenario_set.ordered_scenarios[0], duplicated),
        )
    assert captured.value.code == FailureCode("MODEL_SCENARIO_IDENTITY_INVALID")
    variance_path = vector.ordered_fhs_variance_path
    assert variance_path is not None
    invalid_step = replace(
        variance_path[0],
        conditional_variance_after=0.26,
        recursion_policy_id=TEN_SESSION_RECURSION_POLICY_ID,
    )
    with pytest.raises(ModelContractError) as captured:
        replace(vector, ordered_fhs_variance_path=(invalid_step, *variance_path[1:]))
    assert captured.value.code == FailureCode("MODEL_SCENARIO_IDENTITY_INVALID")


def test_ten_session_fhs_and_direct_historical_scenario_identities_are_exact() -> None:
    fhs, _ = _fhs_fitted()
    historical = _historical_fitted()
    sessions = tuple(DATES[0] + timedelta(days=index) for index in range(10))
    row_ids = tuple(f"sha256-{index + 100:064x}" for index in range(10))
    variance_path = tuple(
        FhsVarianceStep(
            step_index=step_index,
            risk_factor_id=factor,
            source_session=sessions[step_index - 1],
            source_schedule_index=step_index - 1,
            source_row_id=row_ids[step_index - 1],
            normalized_residual=(0.5, -0.5)[factor_index],
            conditional_variance_before=0.25,
            generated_step_log_return=(0.25, -0.25)[factor_index],
            conditional_variance_after=0.25,
            recursion_policy_id=TEN_SESSION_RECURSION_POLICY_ID,
        )
        for step_index in range(1, 11)
        for factor_index, factor in enumerate(FACTORS)
    )
    fhs_vector = ScenarioVectorIdentity(
        child_calculation_id=SHA_1,
        model_id=fhs.descriptor.model_id,
        fitted_model_id=fhs.fitted_model_id,
        evaluation_method=EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
        evaluation_algorithm_id=DETERMINISTIC_FILTERED_HISTORICAL_10D_ID,
        horizon=Horizon.TEN_US_SESSIONS,
        scenario_id="fhs-10d-2026-08-04--2026-08-13",
        enumeration_index=0,
        return_snapshot_id=SHA_2,
        ordered_risk_factor_ids=FACTORS,
        ordered_source_session_ids=sessions,
        ordered_source_row_ids=row_ids,
        ordered_joint_log_returns=(2.5, -2.5),
        ordered_fhs_variance_path=variance_path,
    )
    direct_vector = ScenarioVectorIdentity(
        child_calculation_id=SHA_1,
        model_id=historical.descriptor.model_id,
        fitted_model_id=historical.fitted_model_id,
        evaluation_method=EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
        evaluation_algorithm_id=DIRECT_HISTORICAL_10D_ENUMERATION_ID,
        horizon=Horizon.TEN_US_SESSIONS,
        scenario_id="direct-hs-10d-2026-08-04--2026-08-13",
        enumeration_index=0,
        return_snapshot_id=SHA_2,
        ordered_risk_factor_ids=FACTORS,
        ordered_source_session_ids=sessions,
        ordered_source_row_ids=row_ids,
        ordered_joint_log_returns=(0.1, -0.1),
        ordered_fhs_variance_path=None,
    )

    assert fhs_vector.scenario_vector_id == (
        "sha256-b72b333f0d8d251c850b0cf4a246ca9938ceaab05c2b1384e858291aee4ed538"
    )
    assert direct_vector.scenario_vector_id == (
        "sha256-ece1c6dcbee12258e83b44818e030975f2df01e8650923d0313ad00eedc1b541"
    )
    invalid_path = (replace(variance_path[0], recursion_policy_id=None), *variance_path[1:])
    with pytest.raises(ModelContractError) as captured:
        replace(fhs_vector, ordered_fhs_variance_path=invalid_path)
    assert captured.value.code == FailureCode("MODEL_SCENARIO_IDENTITY_INVALID")
    with pytest.raises(ModelContractError) as captured:
        replace(direct_vector, ordered_fhs_variance_path=variance_path)
    assert captured.value.code == FailureCode("MODEL_SCENARIO_IDENTITY_INVALID")


def test_registry_request_matrix_accepts_exact_cells_and_rejects_other_cells() -> None:
    delta = _delta_fitted()
    historical = _historical_fitted()
    fhs, _ = _fhs_fitted()
    student, _ = _student_fitted()
    valid = (
        (
            delta,
            EvaluationMethod.ANALYTICAL,
            Horizon.ONE_US_SESSION,
            OutputDiscriminant.ANALYTICAL_RISK,
        ),
        (
            delta,
            EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
            Horizon.ONE_US_SESSION,
            OutputDiscriminant.SCENARIO,
        ),
        (
            historical,
            EvaluationMethod.EMPIRICAL_HISTORICAL,
            Horizon.ONE_US_SESSION,
            OutputDiscriminant.SCENARIO,
        ),
        (
            historical,
            EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
            Horizon.TEN_US_SESSIONS,
            OutputDiscriminant.SCENARIO,
        ),
        (
            fhs,
            EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
            Horizon.ONE_US_SESSION,
            OutputDiscriminant.SCENARIO,
        ),
        (
            fhs,
            EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
            Horizon.TEN_US_SESSIONS,
            OutputDiscriminant.SCENARIO,
        ),
        (
            student,
            EvaluationMethod.ANALYTICAL_DELTA_T,
            Horizon.ONE_US_SESSION,
            OutputDiscriminant.ANALYTICAL_RISK,
        ),
    )
    for fitted, method, horizon, output in valid:
        request = _evaluation_request(fitted, method, horizon, output=output)
        capability = validate_evaluation_request(fitted.descriptor, fitted, request)
        assert capability.evaluation_method is method
        assert capability.horizon is (
            None if fitted.descriptor.model_identity_schema_version == "1.0" else horizon
        )

        wrong_output = (
            OutputDiscriminant.SCENARIO
            if output is OutputDiscriminant.ANALYTICAL_RISK
            else OutputDiscriminant.ANALYTICAL_RISK
        )
        with pytest.raises(ModelContractError) as captured:
            validate_evaluation_request(
                fitted.descriptor,
                fitted,
                replace(request, requested_output=wrong_output),
            )
        assert captured.value.code == FailureCode("MODEL_EVALUATION_OUTPUT_INVALID")

        for wrong_grid in (
            replace(request, requested_var_confidences=(0.99,)),
            replace(request, requested_es_confidences=(0.99,)),
        ):
            with pytest.raises(ModelContractError) as captured:
                validate_evaluation_request(fitted.descriptor, fitted, wrong_grid)
            expected_code = (
                "MODEL_EVALUATION_CONFIDENCE_INVALID"
                if fitted.descriptor.model_identity_schema_version == "1.0"
                else "MODEL_EVALUATION_CONFIDENCE_UNSUPPORTED"
            )
            assert captured.value.code == FailureCode(expected_code)

    accepted_cells = {(row[0].descriptor.model_id, row[1], row[2]) for row in valid}
    for fitted in (delta, historical, fhs, student):
        for method in EvaluationMethod:
            for horizon in Horizon:
                if (fitted.descriptor.model_id, method, horizon) in accepted_cells:
                    continue
                output = (
                    OutputDiscriminant.ANALYTICAL_RISK
                    if method in {EvaluationMethod.ANALYTICAL, EvaluationMethod.ANALYTICAL_DELTA_T}
                    else OutputDiscriminant.SCENARIO
                )
                request = _evaluation_request(fitted, method, horizon, output=output)
                with pytest.raises(ModelContractError) as captured:
                    validate_evaluation_request(fitted.descriptor, fitted, request)
                expected_code = (
                    "MODEL_CAPABILITY_NOT_EXECUTABLE_IN_M3"
                    if fitted.descriptor.model_identity_schema_version == "1.0"
                    else "MODEL_EVALUATION_HORIZON_UNSUPPORTED"
                )
                assert captured.value.code == FailureCode(expected_code)

    wrong_horizon = _evaluation_request(
        fhs,
        EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
        Horizon.TEN_US_SESSIONS,
        output=OutputDiscriminant.SCENARIO,
    )
    with pytest.raises(ModelContractError) as captured:
        validate_evaluation_request(fhs.descriptor, fhs, wrong_horizon)
    assert captured.value.code == FailureCode("MODEL_EVALUATION_HORIZON_UNSUPPORTED")


def test_deterministic_requests_reject_count_stream_profile_and_exposure() -> None:
    fitted, _ = _fhs_fitted()
    base = _evaluation_request(
        fitted,
        EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
        Horizon.ONE_US_SESSION,
        output=OutputDiscriminant.SCENARIO,
    )
    variants = (
        replace(base, requested_scenario_count=10_000),
        replace(base, scenario_profile=ScenarioProfile.DEVELOPMENT),
        replace(base, semantic_stream_identity=CanonicalObject({"stream": "test"})),
        replace(
            base,
            analytical_exposure=AnalyticalExposureInput(
                portfolio_snapshot_id=SHA_4,
                valuation_policy_id="SYNTHETIC_ANALYTICAL_VALUATION_V1",
                currency="USD",
                current_value=100.0,
                ordered_risk_factor_ids=FACTORS,
                signed_dollar_exposures=(60.0, 40.0),
            ),
        ),
    )
    for request in variants:
        with pytest.raises(ModelContractError) as captured:
            validate_evaluation_request(fitted.descriptor, fitted, request)
        assert captured.value.code == FailureCode("MODEL_EVALUATION_FIELD_INAPPLICABLE")


def test_analytical_and_normal_mc_stochastic_field_applicability_is_exhaustive() -> None:
    delta = _delta_fitted()
    student, _ = _student_fitted()
    analytical_rows = (
        (delta, EvaluationMethod.ANALYTICAL),
        (student, EvaluationMethod.ANALYTICAL_DELTA_T),
    )
    for fitted, method in analytical_rows:
        base = _evaluation_request(
            fitted,
            method,
            Horizon.ONE_US_SESSION,
            output=OutputDiscriminant.ANALYTICAL_RISK,
        )
        validate_evaluation_request(fitted.descriptor, fitted, base)
        variants = (
            replace(base, requested_scenario_count=10_000),
            replace(base, scenario_profile=ScenarioProfile.DEVELOPMENT),
            replace(base, semantic_stream_identity=CanonicalObject({"stream": "test"})),
        )
        for request in variants:
            with pytest.raises(ModelContractError) as captured:
                validate_evaluation_request(fitted.descriptor, fitted, request)
            assert captured.value.code == FailureCode("MODEL_EVALUATION_FIELD_INAPPLICABLE")
        with pytest.raises(ModelContractError) as captured:
            validate_evaluation_request(
                fitted.descriptor,
                fitted,
                replace(base, analytical_exposure=None),
            )
        assert captured.value.code == FailureCode("MODEL_EVALUATION_EXPOSURE_REQUIRED")

    normal_mc = _evaluation_request(
        delta,
        EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
        Horizon.ONE_US_SESSION,
        output=OutputDiscriminant.SCENARIO,
    )
    validate_evaluation_request(delta.descriptor, delta, normal_mc)
    for request in (
        replace(normal_mc, requested_scenario_count=None),
        replace(normal_mc, scenario_profile=None),
        replace(normal_mc, semantic_stream_identity=None),
    ):
        with pytest.raises(ModelContractError) as captured:
            validate_evaluation_request(delta.descriptor, delta, request)
        assert captured.value.code == FailureCode("MODEL_EVALUATION_SCENARIO_INPUT_REQUIRED")
    with pytest.raises(ModelContractError) as captured:
        validate_evaluation_request(
            delta.descriptor,
            delta,
            replace(
                normal_mc,
                analytical_exposure=AnalyticalExposureInput(
                    portfolio_snapshot_id=SHA_4,
                    valuation_policy_id="SYNTHETIC_ANALYTICAL_VALUATION_V1",
                    currency="USD",
                    current_value=100.0,
                    ordered_risk_factor_ids=FACTORS,
                    signed_dollar_exposures=(60.0, 40.0),
                ),
            ),
        )
    assert captured.value.code == FailureCode("MODEL_EVALUATION_FIELD_INAPPLICABLE")
    with pytest.raises(ModelContractError) as captured:
        validate_evaluation_request(
            delta.descriptor,
            delta,
            replace(normal_mc, requested_scenario_count=100_000),
        )
    assert captured.value.code == FailureCode("MODEL_EVALUATION_SCENARIO_PROFILE_INVALID")


def test_m4_output_union_closes_method_horizon_and_stream_combinations() -> None:
    fhs, _ = _fhs_fitted()
    historical = _historical_fitted()
    student, _ = _student_fitted()
    diagnostics = ModelDiagnostics(payload={"diagnostics": "test"})
    deterministic_stream = AvailabilityEnvelope[CanonicalObject](
        state=ResultAvailability.NOT_APPLICABLE,
        reason_code=FindingCode("DETERMINISTIC_ENUMERATION_HAS_NO_RANDOM_STREAM"),
    )
    scenario_rows = (
        (
            historical,
            EvaluationMethod.EMPIRICAL_HISTORICAL,
            Horizon.ONE_US_SESSION,
        ),
        (
            historical,
            EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
            Horizon.TEN_US_SESSIONS,
        ),
        (
            fhs,
            EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
            Horizon.ONE_US_SESSION,
        ),
        (
            fhs,
            EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
            Horizon.TEN_US_SESSIONS,
        ),
    )
    for fitted, method, horizon in scenario_rows:
        output = ScenarioModelOutput(
            fitted_model_id=fitted.fitted_model_id,
            evaluation_method=method,
            horizon=horizon,
            ordered_risk_factor_ids=FACTORS,
            scenario_payload=CanonicalObject({"scenario_set_id": SHA_1}),
            stream_lineage=deterministic_stream,
            diagnostics=diagnostics,
        )
        wrong_horizon = (
            Horizon.TEN_US_SESSIONS if horizon is Horizon.ONE_US_SESSION else Horizon.ONE_US_SESSION
        )
        with pytest.raises(ModelContractError) as captured:
            replace(output, horizon=wrong_horizon)
        assert captured.value.code == FailureCode("MODEL_EVALUATION_HORIZON_UNSUPPORTED")

    analytical = AnalyticalRiskOutput(
        fitted_model_id=student.fitted_model_id,
        evaluation_method=EvaluationMethod.ANALYTICAL_DELTA_T,
        horizon=Horizon.ONE_US_SESSION,
        exposure_input_hash=SHA_1,
        analytical_payload=CanonicalObject({"risk": "test"}),
        scenario_availability=AvailabilityEnvelope[CanonicalObject](
            state=ResultAvailability.NOT_APPLICABLE,
            reason_code=FindingCode("ANALYTICAL_METHOD_HAS_NO_SCENARIOS"),
        ),
        diagnostics=diagnostics,
    )
    with pytest.raises(ModelContractError) as captured:
        replace(analytical, horizon=Horizon.TEN_US_SESSIONS)
    assert captured.value.code == FailureCode("MODEL_EVALUATION_HORIZON_UNSUPPORTED")


def test_exact_new_failure_codes_are_stable_model_contract_codes() -> None:
    expected = {
        "MODEL_METHOD_HORIZON_NOT_SUPPORTED",
        "MODEL_METHOD_CONFIDENCE_GRID_NOT_SUPPORTED",
        "MODEL_EVALUATION_HORIZON_UNSUPPORTED",
        "MODEL_EVALUATION_CONFIDENCE_UNSUPPORTED",
        "TEN_SESSION_HISTORY_REQUIRES_1250_ROWS",
        "TEN_SESSION_HISTORY_NOT_CONSECUTIVE",
        "TEN_SESSION_PARENT_FIT_UNAVAILABLE",
        "TEN_SESSION_REQUIRED_PAIR_INCOMPLETE",
    }
    assert {FailureCode(value).value for value in expected} == expected


def test_exact_m4_algorithm_vocabulary_is_bound_to_registry_rows() -> None:
    historical = _descriptor(ModelFamily.HISTORICAL_SIMULATION)
    fhs = _descriptor(ModelFamily.FILTERED_HISTORICAL_SIMULATION)
    student = _descriptor(ModelFamily.STUDENT_T)
    assert [
        row.evaluation_algorithm_id for row in historical.supported_evaluation_capabilities
    ] == [
        "EMPIRICAL_HISTORICAL_ENUMERATION_V1",
        DIRECT_HISTORICAL_10D_ENUMERATION_ID,
    ]
    assert [row.evaluation_algorithm_id for row in fhs.supported_evaluation_capabilities] == [
        DETERMINISTIC_FILTERED_HISTORICAL_1D_ID,
        DETERMINISTIC_FILTERED_HISTORICAL_10D_ID,
    ]
    assert [row.evaluation_algorithm_id for row in student.supported_evaluation_capabilities] == [
        ANALYTICAL_DELTA_T_ID
    ]
