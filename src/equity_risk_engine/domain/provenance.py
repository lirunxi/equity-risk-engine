"""Closed historical provenance and distinct forecast timing contracts."""

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from equity_risk_engine.domain.market_time import USEquitiesCalendar, to_utc_instant
from equity_risk_engine.domain.vocabulary import FailureCode, HistoricalMode


class HistoryOrigin(StrEnum):
    """Accepted source-of-history provenance."""

    PROVIDER_CURRENT_RECONSTRUCTION = "PROVIDER_CURRENT_RECONSTRUCTION"
    ENGINE_ARCHIVED_VINTAGE = "ENGINE_ARCHIVED_VINTAGE"
    EXTERNAL_ARCHIVED_VINTAGE = "EXTERNAL_ARCHIVED_VINTAGE"


class HistoryDisplayLabel(StrEnum):
    """Mandatory visible history labels."""

    RECONSTRUCTED_PROVIDER_HISTORY = "RECONSTRUCTED_PROVIDER_HISTORY"
    ARCHIVED_POINT_IN_TIME = "ARCHIVED_POINT_IN_TIME"


class ForecastEvidenceState(StrEnum):
    """Whether one forecast sealed before its accepted forward deadline."""

    STRICT_FORWARD = "STRICT_FORWARD"
    RESEARCH_ONLY_LATE = "RESEARCH_ONLY_LATE"


class ProvenanceContractError(ValueError):
    """Stable internal failure for history or forecast-timing contracts."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> ProvenanceContractError:
    return ProvenanceContractError(FailureCode(code), field=field)


def _instant(value: object, *, code: str, field: str) -> datetime:
    try:
        return to_utc_instant(value)
    except ValueError:
        raise _error(code, field) from None


@dataclass(frozen=True, slots=True, init=False)
class HistoryProvenance:
    """One closed mode/origin/display qualification."""

    historical_mode: HistoricalMode
    history_origin: HistoryOrigin
    display_label: HistoryDisplayLabel
    vintage_available_at: datetime
    forecast_issued_at: datetime

    def __init__(
        self,
        *,
        historical_mode: object,
        history_origin: object,
        vintage_available_at: object,
        forecast_issued_at: object,
    ) -> None:
        if type(historical_mode) is not HistoricalMode:
            raise _error("HISTORICAL_MODE_INVALID", "historical_mode")
        if type(history_origin) is not HistoryOrigin:
            raise _error("HISTORY_ORIGIN_INVALID", "history_origin")
        available = _instant(
            vintage_available_at,
            code="HISTORY_VINTAGE_NOT_AVAILABLE",
            field="vintage_available_at",
        )
        issued = _instant(
            forecast_issued_at,
            code="FORECAST_TIMING_INVALID",
            field="forecast_issued_at",
        )
        if available >= issued:
            raise _error("HISTORY_VINTAGE_NOT_AVAILABLE", "vintage_available_at")

        if history_origin is HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION:
            if historical_mode is not HistoricalMode.RECONSTRUCTED_RESEARCH:
                raise _error("HISTORY_MODE_ORIGIN_MISMATCH", "history_origin")
            label = HistoryDisplayLabel.RECONSTRUCTED_PROVIDER_HISTORY
        else:
            if historical_mode is not HistoricalMode.STRICT_POINT_IN_TIME:
                raise _error("HISTORY_MODE_ORIGIN_MISMATCH", "history_origin")
            label = HistoryDisplayLabel.ARCHIVED_POINT_IN_TIME

        object.__setattr__(self, "historical_mode", historical_mode)
        object.__setattr__(self, "history_origin", history_origin)
        object.__setattr__(self, "display_label", label)
        object.__setattr__(self, "vintage_available_at", available)
        object.__setattr__(self, "forecast_issued_at", issued)


@dataclass(frozen=True, slots=True, init=False)
class ForecastTiming:
    """Market cutoff, actual issue, target session, and first-open deadline."""

    market_data_cutoff: datetime
    forecast_issued_at: datetime
    horizon_sessions: int
    target_session: date
    forward_deadline: datetime
    evidence_state: ForecastEvidenceState

    def __init__(
        self,
        *,
        market_data_cutoff: object,
        forecast_issued_at: object,
        horizon_sessions: object,
    ) -> None:
        cutoff = _instant(
            market_data_cutoff,
            code="FORECAST_TIMING_INVALID",
            field="market_data_cutoff",
        )
        issued = _instant(
            forecast_issued_at,
            code="FORECAST_TIMING_INVALID",
            field="forecast_issued_at",
        )
        if issued <= cutoff or type(horizon_sessions) is not int or horizon_sessions not in {1, 10}:
            raise _error("FORECAST_TIMING_INVALID", "forecast_timing")
        calendar = USEquitiesCalendar()
        try:
            origin = calendar.require_session_close(cutoff.date(), cutoff)
            first_target = calendar.next_session(origin.session_date)
            target = first_target
            for _ in range(1, horizon_sessions):
                target = calendar.next_session(target.session_date)
        except ValueError:
            raise _error("FORECAST_TIMING_INVALID", "market_data_cutoff") from None

        state = (
            ForecastEvidenceState.STRICT_FORWARD
            if issued < first_target.open_at
            else ForecastEvidenceState.RESEARCH_ONLY_LATE
        )
        object.__setattr__(self, "market_data_cutoff", cutoff)
        object.__setattr__(self, "forecast_issued_at", issued)
        object.__setattr__(self, "horizon_sessions", horizon_sessions)
        object.__setattr__(self, "target_session", target.session_date)
        object.__setattr__(self, "forward_deadline", first_target.open_at)
        object.__setattr__(self, "evidence_state", state)
