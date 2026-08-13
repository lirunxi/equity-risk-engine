"""D120/D124 aligned-residual and immutable FHS fitted-state construction."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.models.contracts import (
    CONDITIONAL_VOLATILITY_POLICY_ID,
    FILTERED_HISTORICAL_GJR_GARCH_FIT_ID,
    PRESAMPLE_VARIANCE_POLICY_ID,
    RESIDUAL_NORMALIZATION_POLICY_ID,
    TAIL_SOURCE_POLICY_ID,
    TEN_SESSION_BLOCK_POLICY_ID,
    TEN_SESSION_RECURSION_POLICY_ID,
    TEN_SESSION_WEIGHT_POLICY_ID,
    VOLATILITY_CONSTRAINT_POLICY_ID,
    VOLATILITY_DIAGNOSTICS_POLICY_ID,
    VOLATILITY_FALLBACK_POLICY_ID,
    VOLATILITY_INITIALIZATION_POLICY_ID,
    VOLATILITY_LIKELIHOOD_ID,
    VOLATILITY_OPTIMIZER_POLICY_ID,
    AlignedResidualColumnState,
    AlignedResidualState,
    ConditionalVariancePoint,
    ConditionalVarianceSeries,
    FilteredHistoricalState,
    FittedModel,
    ModelContractError,
    ModelDescriptor,
    ModelFamily,
    ModelFitRequest,
    NormalizedResidualMatrix,
    NormalizedResidualMatrixRow,
    NormalizedResidualPoint,
    NormalizedResidualRow,
    NormalizedResidualSeries,
    RawResidualMatrix,
    RawResidualMatrixRow,
    RawResidualPoint,
    RawResidualSeries,
    TenSessionAvailability,
    VolatilityFactorFitState,
    _FilteredHistoricalConstructionEvidence,
    validate_fit_request,
)
from equity_risk_engine.models.volatility import (
    ConditionalVolatilityFitResult,
    VolatilityFactorInput,
    VolatilityReturnPoint,
    fit_conditional_volatility_factor,
)

MINIMUM_FHS_OBSERVATIONS = 750
MAXIMUM_FHS_OBSERVATIONS = 1250
NORMALIZATION_RECONCILIATION_TOLERANCE = 1e-12


class _FitFactor(Protocol):
    def __call__(
        self,
        factor_input: object,
        *,
        symmetric_fallback_enabled: object,
    ) -> ConditionalVolatilityFitResult: ...


@dataclass(frozen=True, slots=True)
class FilteredHistoricalFitArtifacts:
    """Internal complete component graph plus its canonical fitted model."""

    fitted_model: FittedModel
    conditional_variance_series: tuple[ConditionalVarianceSeries, ...]
    raw_residual_series: tuple[RawResidualSeries, ...]
    normalized_residual_series: tuple[NormalizedResidualSeries, ...]
    raw_residual_matrix: RawResidualMatrix
    normalized_residual_rows: tuple[NormalizedResidualRow, ...]
    normalized_residual_matrix: NormalizedResidualMatrix


def _error(code: str, field: str) -> ModelContractError:
    return ModelContractError(FailureCode(code), field=field)


def _normalization(
    values: tuple[float, ...],
) -> tuple[float, float, tuple[float, ...], float, float, float, float]:
    mean = math.fsum(values) / len(values)
    sample_variance = math.fsum((value - mean) ** 2 for value in values) / (len(values) - 1)
    if not math.isfinite(sample_variance) or sample_variance <= 0.0:
        raise _error("MODEL_FITTED_STATE_INVALID", "normalization_sample_sd")
    sample_sd = math.sqrt(sample_variance)
    normalized = tuple((value - mean) / sample_sd for value in values)
    if any(not math.isfinite(value) for value in normalized):
        raise _error("MODEL_FITTED_STATE_INVALID", "normalized_residuals")
    post_mean = math.fsum(normalized) / len(normalized)
    post_variance = math.fsum((value - post_mean) ** 2 for value in normalized) / (
        len(normalized) - 1
    )
    mean_residual = abs(post_mean)
    variance_residual = abs(post_variance - 1.0)
    if (
        mean_residual > NORMALIZATION_RECONCILIATION_TOLERANCE
        or variance_residual > NORMALIZATION_RECONCILIATION_TOLERANCE
    ):
        raise _error("MODEL_FITTED_STATE_INVALID", "normalization_reconciliation")
    return (
        mean,
        sample_sd,
        normalized,
        post_mean,
        post_variance,
        mean_residual,
        variance_residual,
    )


def construct_filtered_historical_model(
    descriptor: object,
    request: object,
    *,
    fit_factor: _FitFactor = fit_conditional_volatility_factor,
) -> FilteredHistoricalFitArtifacts:
    """Fit factors in request order and seal one complete cell-reconciled FHS state."""

    if type(descriptor) is not ModelDescriptor or type(request) is not ModelFitRequest:
        raise _error("MODEL_FIT_REQUEST_INVALID", "request")
    checked_descriptor = descriptor
    checked_request = request
    if checked_descriptor.model_family is not ModelFamily.FILTERED_HISTORICAL_SIMULATION:
        raise _error("MODEL_FIT_REQUEST_INVALID", "model_family")
    validate_fit_request(checked_descriptor, checked_request)
    schedule_indices = checked_request.ordered_source_schedule_indices
    source_return_ids = checked_request.source_return_id_matrix
    if schedule_indices is None or source_return_ids is None:
        raise _error("MODEL_FIT_SOURCE_LINEAGE_INVALID", "source_lineage")
    observation_count = len(checked_request.selected_return_dates)
    if not MINIMUM_FHS_OBSERVATIONS <= observation_count <= MAXIMUM_FHS_OBSERVATIONS:
        raise _error("MODEL_FIT_REQUEST_INVALID", "selected_observation_count")
    fallback_enabled = checked_descriptor.configuration_payload()["symmetric_fallback_enabled"]
    if type(fallback_enabled) is not bool:  # pragma: no cover - descriptor invariant
        raise _error("MODEL_FIT_REQUEST_INVALID", "symmetric_fallback_enabled")

    factor_results: list[ConditionalVolatilityFitResult] = []
    conditional_series: list[ConditionalVarianceSeries] = []
    raw_series: list[RawResidualSeries] = []
    normalized_series: list[NormalizedResidualSeries] = []
    column_states: list[AlignedResidualColumnState] = []
    normalized_columns: list[tuple[float, ...]] = []

    for factor_index, factor_id in enumerate(checked_request.ordered_risk_factor_ids):
        factor_input = VolatilityFactorInput(
            risk_factor_id=factor_id,
            return_snapshot_id=checked_request.return_snapshot_id,
            forecast_session=checked_request.forecast_session,
            ordered_points=tuple(
                VolatilityReturnPoint(
                    source_session=session,
                    source_schedule_index=schedule_indices[row_index],
                    source_return_id=source_return_ids[row_index][factor_index],
                    return_value=checked_request.return_matrix[row_index][factor_index],
                )
                for row_index, session in enumerate(checked_request.selected_return_dates)
            ),
        )
        fit = fit_factor(
            factor_input,
            symmetric_fallback_enabled=fallback_enabled,
        )
        if (
            type(fit) is not ConditionalVolatilityFitResult
            or fit.risk_factor_id != factor_id
            or fit.return_snapshot_id != checked_request.return_snapshot_id
            or len(fit.conditional_variances) != observation_count
            or len(fit.raw_standardized_residuals) != observation_count
        ):
            raise _error("MODEL_FIT_SOURCE_LINEAGE_MISMATCH", "volatility_fit")
        factor_results.append(fit)
        conditional = ConditionalVarianceSeries(
            model_id=checked_descriptor.model_id,
            conditional_volatility_policy_id=CONDITIONAL_VOLATILITY_POLICY_ID,
            presample_variance_policy_id=PRESAMPLE_VARIANCE_POLICY_ID,
            return_snapshot_id=checked_request.return_snapshot_id,
            risk_factor_id=factor_id,
            selected_specification=fit.selected_specification,
            omega=fit.parameters.omega,
            alpha=fit.parameters.alpha,
            gamma=fit.parameters.gamma,
            beta=fit.parameters.beta,
            presample_variance=fit.presample_variance,
            ordered_points=tuple(
                ConditionalVariancePoint(
                    source_session=session,
                    source_schedule_index=schedule_indices[row_index],
                    source_return_id=source_return_ids[row_index][factor_index],
                    return_value=checked_request.return_matrix[row_index][factor_index],
                    conditional_variance=fit.conditional_variances[row_index],
                )
                for row_index, session in enumerate(checked_request.selected_return_dates)
            ),
            one_step_forecast_variance=fit.one_step_forecast_variance,
        )
        raw_values = tuple(
            point.return_value / math.sqrt(point.conditional_variance)
            for point in conditional.ordered_points
        )
        if raw_values != fit.raw_standardized_residuals:
            raise _error("MODEL_FIT_SOURCE_LINEAGE_MISMATCH", "raw_standardized_residuals")
        raw = RawResidualSeries(
            model_id=checked_descriptor.model_id,
            conditional_variance_series_id=conditional.conditional_variance_series_id,
            return_snapshot_id=checked_request.return_snapshot_id,
            risk_factor_id=factor_id,
            ordered_points=tuple(
                RawResidualPoint(
                    source_session=point.source_session,
                    source_schedule_index=point.source_schedule_index,
                    source_return_id=point.source_return_id,
                    raw_standardized_residual=raw_values[row_index],
                )
                for row_index, point in enumerate(conditional.ordered_points)
            ),
        )
        (
            normalization_mean,
            normalization_sample_sd,
            normalized_values,
            post_mean,
            post_variance,
            mean_residual,
            variance_residual,
        ) = _normalization(raw_values)
        normalized = NormalizedResidualSeries(
            model_id=checked_descriptor.model_id,
            residual_normalization_policy_id=RESIDUAL_NORMALIZATION_POLICY_ID,
            raw_residual_series_id=raw.raw_residual_series_id,
            return_snapshot_id=checked_request.return_snapshot_id,
            risk_factor_id=factor_id,
            normalization_mean=normalization_mean,
            normalization_sample_sd=normalization_sample_sd,
            ordered_points=tuple(
                NormalizedResidualPoint(
                    source_session=session,
                    source_schedule_index=schedule_indices[row_index],
                    normalized_residual=normalized_values[row_index],
                )
                for row_index, session in enumerate(checked_request.selected_return_dates)
            ),
        )
        conditional_series.append(conditional)
        raw_series.append(raw)
        normalized_series.append(normalized)
        normalized_columns.append(normalized_values)
        column_states.append(
            AlignedResidualColumnState(
                risk_factor_id=factor_id,
                raw_residual_series_id=raw.raw_residual_series_id,
                normalized_residual_series_id=normalized.normalized_residual_series_id,
                normalization_mean=normalization_mean,
                normalization_sample_sd=normalization_sample_sd,
                post_normalization_mean=post_mean,
                post_normalization_sample_variance=post_variance,
                mean_reconciliation_residual=mean_residual,
                variance_reconciliation_residual=variance_residual,
            )
        )

    raw_matrix = RawResidualMatrix(
        model_id=checked_descriptor.model_id,
        return_snapshot_id=checked_request.return_snapshot_id,
        ordered_risk_factor_ids=checked_request.ordered_risk_factor_ids,
        ordered_raw_residual_series_ids=tuple(item.raw_residual_series_id for item in raw_series),
        ordered_rows=tuple(
            RawResidualMatrixRow(
                source_session=session,
                source_schedule_index=schedule_indices[row_index],
                ordered_raw_standardized_residuals=tuple(
                    item.ordered_points[row_index].raw_standardized_residual for item in raw_series
                ),
            )
            for row_index, session in enumerate(checked_request.selected_return_dates)
        ),
    )
    normalized_rows = tuple(
        NormalizedResidualRow(
            model_id=checked_descriptor.model_id,
            return_snapshot_id=checked_request.return_snapshot_id,
            residual_normalization_policy_id=RESIDUAL_NORMALIZATION_POLICY_ID,
            source_session=session,
            source_schedule_index=schedule_indices[row_index],
            ordered_risk_factor_ids=checked_request.ordered_risk_factor_ids,
            ordered_normalized_residuals=tuple(column[row_index] for column in normalized_columns),
        )
        for row_index, session in enumerate(checked_request.selected_return_dates)
    )
    normalized_matrix = NormalizedResidualMatrix(
        model_id=checked_descriptor.model_id,
        return_snapshot_id=checked_request.return_snapshot_id,
        residual_normalization_policy_id=RESIDUAL_NORMALIZATION_POLICY_ID,
        raw_residual_matrix_id=raw_matrix.raw_residual_matrix_id,
        ordered_risk_factor_ids=checked_request.ordered_risk_factor_ids,
        ordered_normalized_residual_series_ids=tuple(
            item.normalized_residual_series_id for item in normalized_series
        ),
        ordered_rows=tuple(
            NormalizedResidualMatrixRow(
                source_session=row.source_session,
                source_schedule_index=row.source_schedule_index,
                source_row_id=row.normalized_residual_row_id,
                ordered_normalized_residuals=row.ordered_normalized_residuals,
            )
            for row in normalized_rows
        ),
    )
    aligned = AlignedResidualState(
        residual_normalization_policy_id=RESIDUAL_NORMALIZATION_POLICY_ID,
        return_snapshot_id=checked_request.return_snapshot_id,
        ordered_risk_factor_ids=checked_request.ordered_risk_factor_ids,
        pre_filter_observation_count=observation_count,
        post_filter_observation_count=observation_count,
        ordered_source_sessions=checked_request.selected_return_dates,
        ordered_source_schedule_indices=schedule_indices,
        ordered_exclusions=(),
        ordered_column_states=tuple(column_states),
        raw_residual_matrix_id=raw_matrix.raw_residual_matrix_id,
        normalized_residual_matrix_id=normalized_matrix.normalized_residual_matrix_id,
    )
    factor_states: list[VolatilityFactorFitState] = []
    for factor_index, fit in enumerate(factor_results):
        selected_attempt = fit.ordered_optimizer_attempts[fit.selected_attempt_index]
        if selected_attempt.returned_objective is None:
            raise _error("MODEL_FITTED_STATE_INVALID", "selected_objective")
        factor_states.append(
            VolatilityFactorFitState(
                risk_factor_id=fit.risk_factor_id,
                selected_specification=fit.selected_specification,
                conditional_volatility_policy_id=CONDITIONAL_VOLATILITY_POLICY_ID,
                fit_algorithm_id=FILTERED_HISTORICAL_GJR_GARCH_FIT_ID,
                likelihood_algorithm_id=VOLATILITY_LIKELIHOOD_ID,
                optimizer_policy_id=VOLATILITY_OPTIMIZER_POLICY_ID,
                diagnostics_policy_id=VOLATILITY_DIAGNOSTICS_POLICY_ID,
                fallback_policy_id=VOLATILITY_FALLBACK_POLICY_ID,
                symmetric_fallback_enabled=fallback_enabled,
                fallback_used=fit.fallback_used,
                primary_failure_codes=fit.primary_failure_codes,
                initialization_policy_id=VOLATILITY_INITIALIZATION_POLICY_ID,
                parameter_constraint_policy_id=VOLATILITY_CONSTRAINT_POLICY_ID,
                presample_variance_policy_id=PRESAMPLE_VARIANCE_POLICY_ID,
                presample_variance=fit.presample_variance,
                initialization_floor=fit.initialization_floor,
                omega=fit.parameters.omega,
                alpha=fit.parameters.alpha,
                gamma=fit.parameters.gamma,
                beta=fit.parameters.beta,
                persistence=fit.parameters.persistence,
                ordered_optimizer_attempts=fit.ordered_optimizer_attempts,
                selected_attempt_index=fit.selected_attempt_index,
                selected_start_number=fit.selected_start_number,
                objective_per_observation=selected_attempt.returned_objective,
                conditional_variance_series_id=conditional_series[
                    factor_index
                ].conditional_variance_series_id,
                raw_residual_series_id=raw_series[factor_index].raw_residual_series_id,
                normalized_residual_series_id=normalized_series[
                    factor_index
                ].normalized_residual_series_id,
                one_step_forecast_variance=fit.one_step_forecast_variance,
                residual_diagnostics=fit.residual_diagnostics,
                finding_codes=tuple(str(item) for item in fit.finding_codes),
            )
        )

    consecutive = observation_count == 1250 and all(
        right == left + 1
        for left, right in zip(schedule_indices, schedule_indices[1:], strict=False)
    )
    reason_code: str | None
    source_sessions: tuple[date, ...]
    start_session: date | None
    end_session: date | None
    if observation_count < 1250:
        availability = TenSessionAvailability.FAILED
        reason_code = "TEN_SESSION_HISTORY_REQUIRES_1250_ROWS"
        source_sessions = ()
        start_session = None
        end_session = None
        block_count = 0
    elif consecutive:
        availability = TenSessionAvailability.AVAILABLE
        reason_code = None
        source_sessions = checked_request.selected_return_dates
        start_session = source_sessions[0]
        end_session = source_sessions[-1]
        block_count = 1241
    else:
        availability = TenSessionAvailability.FAILED
        reason_code = "TEN_SESSION_HISTORY_NOT_CONSECUTIVE"
        source_sessions = ()
        start_session = None
        end_session = None
        block_count = 0

    evidence = _FilteredHistoricalConstructionEvidence(
        conditional_variance_series=tuple(conditional_series),
        raw_residual_series=tuple(raw_series),
        normalized_residual_series=tuple(normalized_series),
        raw_residual_matrix=raw_matrix,
        normalized_residual_rows=normalized_rows,
        normalized_residual_matrix=normalized_matrix,
    )
    state = FilteredHistoricalState(
        conditional_volatility_policy_id=CONDITIONAL_VOLATILITY_POLICY_ID,
        diagnostics_policy_id=VOLATILITY_DIAGNOSTICS_POLICY_ID,
        fallback_policy_id=VOLATILITY_FALLBACK_POLICY_ID,
        symmetric_fallback_enabled=fallback_enabled,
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
        return_snapshot_id=checked_request.return_snapshot_id,
        ordered_factor_fit_states=tuple(factor_states),
        aligned_residual_state=aligned,
        ten_session_availability=availability,
        ten_session_reason_code=reason_code,
        ten_session_source_start_session=start_session,
        ten_session_source_end_session=end_session,
        ten_session_source_session_ids=source_sessions,
        ten_session_observed_block_count=block_count,
        _construction_evidence=evidence,
    )
    fitted = FittedModel(
        descriptor=checked_descriptor,
        fit_request=checked_request,
        fitted_state=state,
    )
    return FilteredHistoricalFitArtifacts(
        fitted_model=fitted,
        conditional_variance_series=tuple(conditional_series),
        raw_residual_series=tuple(raw_series),
        normalized_residual_series=tuple(normalized_series),
        raw_residual_matrix=raw_matrix,
        normalized_residual_rows=normalized_rows,
        normalized_residual_matrix=normalized_matrix,
    )


__all__ = [
    "FilteredHistoricalFitArtifacts",
    "MAXIMUM_FHS_OBSERVATIONS",
    "MINIMUM_FHS_OBSERVATIONS",
    "NORMALIZATION_RECONCILIATION_TOLERANCE",
    "construct_filtered_historical_model",
]
