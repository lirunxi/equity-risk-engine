"""Pure D124 assembly of one fit request from one immutable return history."""

from __future__ import annotations

from datetime import date, datetime

from equity_risk_engine.data.returns import (
    ESTIMATION_WINDOW_POLICY_ID,
    RETURN_QUALITY_POLICY_ID,
    AlignedReturnHistory,
)
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_SUPPORT_START,
    USEquitiesCalendar,
    to_utc_instant,
)
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.models.contracts import (
    ModelContractError,
    ModelDescriptor,
    ModelFitRequest,
    validate_fit_request,
)


def _error(code: str, field: str) -> ModelContractError:
    return ModelContractError(FailureCode(code), field=field)


def _absolute_schedule_indices(dates: tuple[date, ...]) -> tuple[int, ...]:
    try:
        sessions = USEquitiesCalendar().sessions_in_range(
            US_EQUITIES_CALENDAR_SUPPORT_START,
            dates[-1],
        )
    except ValueError:
        raise _error(
            "MODEL_FIT_SOURCE_SCHEDULE_MISMATCH",
            "selected_return_dates",
        ) from None
    ordinals = {row.session_date: index for index, row in enumerate(sessions)}
    output = tuple(ordinals.get(item) for item in dates)
    if any(item is None for item in output):
        raise _error("MODEL_FIT_SOURCE_SCHEDULE_MISMATCH", "selected_return_dates")
    return tuple(item for item in output if item is not None)


def assemble_model_fit_request(
    aligned_history: object,
    descriptor: object,
    *,
    child_calculation_id: object,
    numerical_execution_profile_id: object,
    source_hashes: object,
    forecast_as_of: object,
    forecast_session: object,
    estimation_window_policy_id: object,
    data_quality_policy_id: object,
) -> ModelFitRequest:
    """Copy one validated history atomically; never reconstruct per-cell lineage."""

    if type(aligned_history) is not AlignedReturnHistory:
        raise _error("MODEL_FIT_SOURCE_LINEAGE_INVALID", "aligned_history")
    if type(descriptor) is not ModelDescriptor:
        raise _error("MODEL_FIT_REQUEST_INVALID", "descriptor")
    history = aligned_history
    if canonical_sha256_id(history.canonical_payload()) != history.return_snapshot_id:
        raise _error("MODEL_FIT_SOURCE_LINEAGE_MISMATCH", "return_snapshot_id")
    try:
        checked_forecast_as_of = to_utc_instant(forecast_as_of)
    except ValueError:
        raise _error("MODEL_FIT_SOURCE_LINEAGE_INVALID", "forecast_as_of") from None
    if isinstance(forecast_session, datetime) or not isinstance(forecast_session, date):
        raise _error("MODEL_FIT_SOURCE_LINEAGE_INVALID", "forecast_session")
    if (
        checked_forecast_as_of != history.market_data_cutoff
        or forecast_session != history.market_data_cutoff.date()
        or estimation_window_policy_id != ESTIMATION_WINDOW_POLICY_ID
        or data_quality_policy_id != RETURN_QUALITY_POLICY_ID
    ):
        raise _error("MODEL_FIT_SOURCE_LINEAGE_MISMATCH", "fit_metadata")
    dates = tuple(row.end_date for row in history.aligned_rows)
    if (
        not dates
        or dates[-1] > forecast_session
        or history.market_data_cutoff > checked_forecast_as_of
        or history.forecast_issued_at <= history.market_data_cutoff
    ):
        raise _error("MODEL_FIT_SOURCE_LOOKAHEAD_DETECTED", "aligned_history")
    schedule_indices = _absolute_schedule_indices(dates)
    request = ModelFitRequest(
        child_calculation_id=child_calculation_id,
        code_source_id=descriptor.code_source_id,
        numerical_execution_profile_id=numerical_execution_profile_id,
        forecast_as_of=checked_forecast_as_of,
        forecast_session=forecast_session,
        return_snapshot_id=history.return_snapshot_id,
        source_market_snapshot_id=history.source_market_snapshot_id,
        selected_return_dates=dates,
        ordered_source_schedule_indices=schedule_indices,
        ordered_risk_factor_ids=history.ordered_security_ids,
        return_matrix=tuple(row.log_returns for row in history.aligned_rows),
        source_return_id_matrix=tuple(row.return_ids for row in history.aligned_rows),
        historical_mode=history.historical_mode,
        source_hashes=source_hashes,
        estimation_window_policy_id=estimation_window_policy_id,
        data_quality_policy_id=data_quality_policy_id,
        model_configuration_id=descriptor.model_configuration_id,
    )
    validate_fit_request(descriptor, request)
    if (
        request.selected_return_dates != dates
        or request.ordered_risk_factor_ids != history.ordered_security_ids
        or request.return_matrix != tuple(row.log_returns for row in history.aligned_rows)
        or request.source_return_id_matrix != tuple(row.return_ids for row in history.aligned_rows)
        or request.return_snapshot_id != history.return_snapshot_id
        or request.source_market_snapshot_id != history.source_market_snapshot_id
        or request.historical_mode is not history.historical_mode
    ):
        raise _error("MODEL_FIT_SOURCE_LINEAGE_MISMATCH", "aligned_history")
    return request


__all__ = ["assemble_model_fit_request"]
