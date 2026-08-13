"""Adjusted log-return construction and explicit no-fill alignment."""

import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Final, Self, cast

from equity_risk_engine.data.snapshots import MarketPriceObservation, MarketSnapshot
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.decimal_values import parse_exact_decimal
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.market_time import USEquitiesCalendar, to_utc_instant
from equity_risk_engine.domain.provenance import HistoryOrigin
from equity_risk_engine.domain.vocabulary import FailureCode, FindingCode, HistoricalMode

ADJUSTED_LOG_RETURN_POLICY_ID: Final = "ADJUSTED_LOG_RETURN_V1"
ALIGNMENT_POLICY_ID: Final = "ALIGNED_INTERSECTION_NO_FILL_V1"
RETURN_QUALITY_POLICY_ID: Final = "EQUITY_RETURN_QUALITY_V1"
ESTIMATION_WINDOW_POLICY_ID: Final = "LATEST_1250_MINIMUM_750_V1"
MINIMUM_ALIGNED_RETURNS: Final = 750
ESTIMATION_TARGET_RETURNS: Final = 1250
EXTREME_ABSOLUTE_LOG_RETURN: Final = 0.25
STALE_WARNING_SESSIONS: Final = 3
STALE_CURRENT_MARK_ERROR_SESSIONS: Final = 5

_DIGEST_PATTERN: Final[re.Pattern[str]] = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_EXTREME_FLAG: Final = FindingCode("EXTREME_RETURN_REVIEW")
_STALE_FLAG: Final = FindingCode("STALE_PRICE_WARNING")
_SHORT_HISTORY_FLAG: Final = FindingCode("SHORT_ALIGNED_HISTORY_WARNING")


class ReturnQualityDisposition(StrEnum):
    """Accepted D036 review outcomes for an extreme selected return."""

    CONFIRMED_MARKET_MOVE = "CONFIRMED_MARKET_MOVE"
    EXPLAINED_CORPORATE_ACTION = "EXPLAINED_CORPORATE_ACTION"
    DATA_ERROR_REPLACED_BY_NEW_VINTAGE = "DATA_ERROR_REPLACED_BY_NEW_VINTAGE"


class ReturnExclusionReason(StrEnum):
    """Stable reason for every security/session omitted from the selected matrix."""

    PRICE_MISSING_AT_END = "PRICE_MISSING_AT_END"
    PRICE_MISSING_AT_START = "PRICE_MISSING_AT_START"
    NOT_IN_ALIGNED_INTERSECTION = "NOT_IN_ALIGNED_INTERSECTION"
    OUTSIDE_ESTIMATION_WINDOW = "OUTSIDE_ESTIMATION_WINDOW"


class ReturnHistoryError(ValueError):
    """Stable fail-closed return-construction or alignment error."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> ReturnHistoryError:
    return ReturnHistoryError(FailureCode(code), field=field)


def _identifier(value: object, *, code: str, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error(code, field) from None


def _digest(value: object, *, code: str, field: str) -> str:
    if type(value) is not str or _DIGEST_PATTERN.fullmatch(value) is None:
        raise _error(code, field)
    return value


def _date(value: object, *, code: str, field: str) -> date:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise _error(code, field)
    return value


def _instant(value: object, *, code: str, field: str) -> datetime:
    try:
        return to_utc_instant(value)
    except ValueError:
        raise _error(code, field) from None


def _finite_float(value: object, *, code: str, field: str) -> float:
    if type(value) is not float or not math.isfinite(value):
        raise _error(code, field)
    return value


def adjusted_log_return(previous_adjusted_close: object, current_adjusted_close: object) -> float:
    """Return binary64 ``log(current / previous)`` from exact positive source values."""

    try:
        previous_decimal = parse_exact_decimal(previous_adjusted_close)
        current_decimal = parse_exact_decimal(current_adjusted_close)
    except ValueError:
        raise _error("RETURN_PRICE_INVALID", "adjusted_close") from None
    if previous_decimal <= 0 or current_decimal <= 0:
        raise _error("RETURN_PRICE_INVALID", "adjusted_close")
    previous = float(previous_decimal)
    current = float(current_decimal)
    if not math.isfinite(previous) or not math.isfinite(current) or previous <= 0 or current <= 0:
        raise _error("RETURN_PRICE_INVALID", "adjusted_close")
    ratio = current / previous
    if not math.isfinite(ratio) or ratio <= 0:
        raise _error("RETURN_NUMERICAL_INVALID", "price_ratio")
    output = math.log(ratio)
    if not math.isfinite(output):
        raise _error("RETURN_NUMERICAL_INVALID", "log_return")
    return output


def classify_return_quality(
    log_return: object,
    *,
    stale_run_length: object,
) -> tuple[FindingCode, ...]:
    """Apply exact D036 stale and extreme thresholds without changing the value."""

    checked_return = _finite_float(
        log_return,
        code="RETURN_NUMERICAL_INVALID",
        field="log_return",
    )
    if type(stale_run_length) is not int or stale_run_length < 1:
        raise _error("RETURN_QUALITY_INVALID", "stale_run_length")
    flags: list[FindingCode] = []
    if abs(checked_return) > EXTREME_ABSOLUTE_LOG_RETURN:
        flags.append(_EXTREME_FLAG)
    if stale_run_length >= STALE_WARNING_SESSIONS:
        flags.append(_STALE_FLAG)
    return tuple(sorted(flags))


def _quality_flags(value: object) -> tuple[FindingCode, ...]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Iterable):
        raise _error("RETURN_QUALITY_INVALID", "quality_flags")
    rows = tuple(value)
    if (
        any(type(row) is not FindingCode for row in rows)
        or len(set(rows)) != len(rows)
        or tuple(sorted(rows)) != rows
    ):
        raise _error("RETURN_QUALITY_INVALID", "quality_flags")
    return rows


@dataclass(frozen=True, slots=True, init=False)
class DerivedReturnObservation:
    """One immutable adjacent-session adjusted log return with source-pair lineage."""

    return_id: str
    security_id: str
    start_date: date
    end_date: date
    log_return: float
    data_snapshot_id: str
    start_data_vintage_id: str
    end_data_vintage_id: str
    start_source_revision_id: str
    end_source_revision_id: str
    start_available_at: datetime
    end_available_at: datetime
    quality_flags: tuple[FindingCode, ...]
    extreme_return_disposition: ReturnQualityDisposition | None

    def __init__(
        self,
        *,
        security_id: object,
        start_date: object,
        end_date: object,
        log_return: object,
        data_snapshot_id: object,
        start_data_vintage_id: object,
        end_data_vintage_id: object,
        start_source_revision_id: object,
        end_source_revision_id: object,
        start_available_at: object,
        end_available_at: object,
        quality_flags: object,
        extreme_return_disposition: object = None,
    ) -> None:
        start = _date(start_date, code="RETURN_DATE_INVALID", field="start_date")
        end = _date(end_date, code="RETURN_DATE_INVALID", field="end_date")
        if start >= end:
            raise _error("RETURN_DATE_INVALID", "date_interval")
        checked_flags = _quality_flags(quality_flags)
        if (
            extreme_return_disposition is not None
            and type(extreme_return_disposition) is not ReturnQualityDisposition
        ):
            raise _error("RETURN_DISPOSITION_INVALID", "extreme_return_disposition")
        if extreme_return_disposition is not None and _EXTREME_FLAG not in checked_flags:
            raise _error("RETURN_DISPOSITION_INVALID", "extreme_return_disposition")
        object.__setattr__(
            self,
            "security_id",
            _identifier(security_id, code="RETURN_OBSERVATION_INVALID", field="security_id"),
        )
        object.__setattr__(self, "start_date", start)
        object.__setattr__(self, "end_date", end)
        object.__setattr__(
            self,
            "log_return",
            _finite_float(
                log_return,
                code="RETURN_NUMERICAL_INVALID",
                field="log_return",
            ),
        )
        object.__setattr__(
            self,
            "data_snapshot_id",
            _digest(
                data_snapshot_id,
                code="RETURN_OBSERVATION_INVALID",
                field="data_snapshot_id",
            ),
        )
        for field, value in (
            ("start_data_vintage_id", start_data_vintage_id),
            ("end_data_vintage_id", end_data_vintage_id),
            ("start_source_revision_id", start_source_revision_id),
            ("end_source_revision_id", end_source_revision_id),
        ):
            object.__setattr__(
                self,
                field,
                _identifier(value, code="RETURN_OBSERVATION_INVALID", field=field),
            )
        object.__setattr__(
            self,
            "start_available_at",
            _instant(
                start_available_at,
                code="RETURN_OBSERVATION_INVALID",
                field="start_available_at",
            ),
        )
        object.__setattr__(
            self,
            "end_available_at",
            _instant(
                end_available_at,
                code="RETURN_OBSERVATION_INVALID",
                field="end_available_at",
            ),
        )
        object.__setattr__(self, "quality_flags", checked_flags)
        object.__setattr__(
            self,
            "extreme_return_disposition",
            extreme_return_disposition,
        )
        object.__setattr__(
            self,
            "return_id",
            canonical_sha256_id(self.identity_payload()),
        )

    def identity_payload(self) -> dict[str, object]:
        """Return stable business identity, independent of later review disposition."""

        return {
            "data_snapshot_id": self.data_snapshot_id,
            "end_available_at": self.end_available_at,
            "end_data_vintage_id": self.end_data_vintage_id,
            "end_date": self.end_date,
            "end_source_revision_id": self.end_source_revision_id,
            "log_return": self.log_return,
            "quality_flags": [str(flag) for flag in self.quality_flags],
            "return_policy_id": ADJUSTED_LOG_RETURN_POLICY_ID,
            "security_id": self.security_id,
            "start_available_at": self.start_available_at,
            "start_data_vintage_id": self.start_data_vintage_id,
            "start_date": self.start_date,
            "start_source_revision_id": self.start_source_revision_id,
        }

    def canonical_payload(self) -> dict[str, object]:
        return {
            **self.identity_payload(),
            "extreme_return_disposition": (
                None
                if self.extreme_return_disposition is None
                else self.extreme_return_disposition.value
            ),
            "return_id": self.return_id,
        }

    def with_disposition(self, disposition: ReturnQualityDisposition) -> Self:
        return type(self)(
            security_id=self.security_id,
            start_date=self.start_date,
            end_date=self.end_date,
            log_return=self.log_return,
            data_snapshot_id=self.data_snapshot_id,
            start_data_vintage_id=self.start_data_vintage_id,
            end_data_vintage_id=self.end_data_vintage_id,
            start_source_revision_id=self.start_source_revision_id,
            end_source_revision_id=self.end_source_revision_id,
            start_available_at=self.start_available_at,
            end_available_at=self.end_available_at,
            quality_flags=self.quality_flags,
            extreme_return_disposition=disposition,
        )


@dataclass(frozen=True, slots=True, init=False)
class ReturnExclusion:
    """One explicit security/session omission from the selected aligned window."""

    security_id: str
    end_date: date
    reason: ReturnExclusionReason
    return_id: str | None

    def __init__(
        self,
        *,
        security_id: object,
        end_date: object,
        reason: object,
        return_id: object = None,
    ) -> None:
        if type(reason) is not ReturnExclusionReason:
            raise _error("RETURN_EXCLUSION_INVALID", "reason")
        checked_return_id = (
            None
            if return_id is None
            else _digest(
                return_id,
                code="RETURN_EXCLUSION_INVALID",
                field="return_id",
            )
        )
        if (reason is ReturnExclusionReason.OUTSIDE_ESTIMATION_WINDOW) != (
            checked_return_id is not None
        ):
            raise _error("RETURN_EXCLUSION_INVALID", "return_id")
        object.__setattr__(
            self,
            "security_id",
            _identifier(
                security_id,
                code="RETURN_EXCLUSION_INVALID",
                field="security_id",
            ),
        )
        object.__setattr__(
            self,
            "end_date",
            _date(end_date, code="RETURN_EXCLUSION_INVALID", field="end_date"),
        )
        object.__setattr__(self, "reason", reason)
        object.__setattr__(self, "return_id", checked_return_id)

    def canonical_payload(self) -> dict[str, object]:
        return {
            "end_date": self.end_date,
            "reason": self.reason.value,
            "return_id": self.return_id,
            "security_id": self.security_id,
        }


@dataclass(frozen=True, slots=True, init=False)
class AlignedReturnRow:
    """One complete same-session vector in exact security order."""

    start_date: date
    end_date: date
    ordered_security_ids: tuple[str, ...]
    log_returns: tuple[float, ...]
    return_ids: tuple[str, ...]
    quality_flags: tuple[FindingCode, ...]
    extreme_return_dispositions: tuple[ReturnQualityDisposition | None, ...]

    def __init__(self, observations: object, ordered_security_ids: object) -> None:
        if isinstance(observations, (str, bytes, bytearray)) or not isinstance(
            observations,
            Iterable,
        ):
            raise _error("ALIGNED_RETURN_ROW_INVALID", "observations")
        rows = tuple(observations)
        if not rows or any(type(row) is not DerivedReturnObservation for row in rows):
            raise _error("ALIGNED_RETURN_ROW_INVALID", "observations")
        if isinstance(ordered_security_ids, (str, bytes, bytearray)) or not isinstance(
            ordered_security_ids,
            Iterable,
        ):
            raise _error("ALIGNED_RETURN_ROW_INVALID", "ordered_security_ids")
        securities = tuple(ordered_security_ids)
        if (
            not securities
            or any(type(item) is not str for item in securities)
            or len(set(securities)) != len(securities)
            or tuple(row.security_id for row in rows) != securities
            or len({row.start_date for row in rows}) != 1
            or len({row.end_date for row in rows}) != 1
        ):
            raise _error("ALIGNED_RETURN_ROW_INVALID", "observations")
        object.__setattr__(self, "start_date", rows[0].start_date)
        object.__setattr__(self, "end_date", rows[0].end_date)
        object.__setattr__(self, "ordered_security_ids", securities)
        object.__setattr__(self, "log_returns", tuple(row.log_return for row in rows))
        object.__setattr__(self, "return_ids", tuple(row.return_id for row in rows))
        object.__setattr__(
            self,
            "quality_flags",
            tuple(flag for row in rows for flag in row.quality_flags),
        )
        object.__setattr__(
            self,
            "extreme_return_dispositions",
            tuple(row.extreme_return_disposition for row in rows),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "end_date": self.end_date,
            "extreme_return_dispositions": [
                None if row is None else row.value for row in self.extreme_return_dispositions
            ],
            "log_returns": list(self.log_returns),
            "ordered_security_ids": list(self.ordered_security_ids),
            "quality_flags": [str(flag) for flag in self.quality_flags],
            "return_ids": list(self.return_ids),
            "start_date": self.start_date,
        }


@dataclass(frozen=True, slots=True, init=False)
class AlignedReturnHistory:
    """Content-addressed fit-ready latest-window return matrix and diagnostics."""

    source_market_snapshot_id: str
    historical_mode: HistoricalMode
    history_origin: HistoryOrigin
    forecast_issued_at: datetime
    market_data_cutoff: datetime
    source_vintage_ids: tuple[str, ...]
    ordered_security_ids: tuple[str, ...]
    aligned_rows: tuple[AlignedReturnRow, ...]
    exclusions: tuple[ReturnExclusion, ...]
    candidate_session_count: int
    eligible_aligned_count: int
    selected_observation_count: int
    minimum_aligned_returns: int
    estimation_target_returns: int
    short_history_warning: FindingCode | None
    gap_count: int
    longest_contiguous_segment: int
    selected_dates_are_consecutive: bool
    return_snapshot_id: str

    def __init__(
        self,
        *,
        snapshot: MarketSnapshot,
        source_vintage_ids: tuple[str, ...],
        ordered_security_ids: tuple[str, ...],
        aligned_rows: tuple[AlignedReturnRow, ...],
        exclusions: tuple[ReturnExclusion, ...],
        candidate_session_count: int,
        eligible_aligned_count: int,
        gap_count: int,
        longest_contiguous_segment: int,
    ) -> None:
        if (
            type(snapshot) is not MarketSnapshot
            or not aligned_rows
            or tuple(sorted(ordered_security_ids)) != ordered_security_ids
            or any(row.ordered_security_ids != ordered_security_ids for row in aligned_rows)
            or tuple(row.end_date for row in aligned_rows)
            != tuple(sorted(row.end_date for row in aligned_rows))
            or type(candidate_session_count) is not int
            or candidate_session_count < len(aligned_rows)
            or type(eligible_aligned_count) is not int
            or eligible_aligned_count < len(aligned_rows)
            or type(gap_count) is not int
            or gap_count < 0
            or type(longest_contiguous_segment) is not int
            or longest_contiguous_segment < 1
        ):
            raise _error("ALIGNED_RETURN_HISTORY_INVALID", "history")
        warning = (
            _SHORT_HISTORY_FLAG if eligible_aligned_count < ESTIMATION_TARGET_RETURNS else None
        )
        object.__setattr__(
            self,
            "source_market_snapshot_id",
            snapshot.market_snapshot_id,
        )
        object.__setattr__(self, "historical_mode", snapshot.provenance.historical_mode)
        object.__setattr__(self, "history_origin", snapshot.provenance.history_origin)
        object.__setattr__(
            self,
            "forecast_issued_at",
            snapshot.provenance.forecast_issued_at,
        )
        object.__setattr__(self, "market_data_cutoff", snapshot.market_data_cutoff)
        object.__setattr__(self, "source_vintage_ids", source_vintage_ids)
        object.__setattr__(self, "ordered_security_ids", ordered_security_ids)
        object.__setattr__(self, "aligned_rows", aligned_rows)
        object.__setattr__(self, "exclusions", exclusions)
        object.__setattr__(self, "candidate_session_count", candidate_session_count)
        object.__setattr__(self, "eligible_aligned_count", eligible_aligned_count)
        object.__setattr__(self, "selected_observation_count", len(aligned_rows))
        object.__setattr__(self, "minimum_aligned_returns", MINIMUM_ALIGNED_RETURNS)
        object.__setattr__(self, "estimation_target_returns", ESTIMATION_TARGET_RETURNS)
        object.__setattr__(self, "short_history_warning", warning)
        object.__setattr__(self, "gap_count", gap_count)
        object.__setattr__(
            self,
            "longest_contiguous_segment",
            longest_contiguous_segment,
        )
        object.__setattr__(self, "selected_dates_are_consecutive", gap_count == 0)
        object.__setattr__(
            self,
            "return_snapshot_id",
            canonical_sha256_id(self.canonical_payload()),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "aligned_rows": [row.canonical_payload() for row in self.aligned_rows],
            "alignment_policy_id": ALIGNMENT_POLICY_ID,
            "candidate_session_count": self.candidate_session_count,
            "eligible_aligned_count": self.eligible_aligned_count,
            "estimation_target_returns": self.estimation_target_returns,
            "estimation_window_policy_id": ESTIMATION_WINDOW_POLICY_ID,
            "exclusions": [row.canonical_payload() for row in self.exclusions],
            "forecast_issued_at": self.forecast_issued_at,
            "gap_count": self.gap_count,
            "historical_mode": self.historical_mode.value,
            "history_origin": self.history_origin.value,
            "longest_contiguous_segment": self.longest_contiguous_segment,
            "market_data_cutoff": self.market_data_cutoff,
            "minimum_aligned_returns": self.minimum_aligned_returns,
            "ordered_security_ids": list(self.ordered_security_ids),
            "quality_policy_id": RETURN_QUALITY_POLICY_ID,
            "return_policy_id": ADJUSTED_LOG_RETURN_POLICY_ID,
            "selected_dates_are_consecutive": self.selected_dates_are_consecutive,
            "selected_observation_count": self.selected_observation_count,
            "short_history_warning": (
                None if self.short_history_warning is None else str(self.short_history_warning)
            ),
            "source_market_snapshot_id": self.source_market_snapshot_id,
            "source_vintage_ids": list(self.source_vintage_ids),
        }


def _validate_snapshot(snapshot: object) -> MarketSnapshot:
    if type(snapshot) is not MarketSnapshot:
        raise _error("RETURN_SNAPSHOT_INVALID", "snapshot")
    try:
        expected_id = canonical_sha256_id(snapshot.canonical_payload())
    except ValueError:
        raise _error("RETURN_SNAPSHOT_INVALID", "snapshot") from None
    if expected_id != snapshot.market_snapshot_id:
        raise _error("RETURN_SNAPSHOT_ID_MISMATCH", "market_snapshot_id")
    cutoff_date = snapshot.market_data_cutoff.date()
    try:
        USEquitiesCalendar().require_session_close(
            cutoff_date,
            snapshot.market_data_cutoff,
        )
    except ValueError:
        raise _error("RETURN_CUTOFF_INVALID", "market_data_cutoff") from None
    vintage_map = {row.data_vintage_id: row for row in snapshot.source_vintages}
    if len(vintage_map) != len(snapshot.source_vintages) or any(
        row.history_origin is not snapshot.provenance.history_origin
        for row in snapshot.source_vintages
    ):
        raise _error("RETURN_VINTAGE_INVALID", "source_vintages")
    seen: set[tuple[str, date]] = set()
    cutoff_securities: set[str] = set()
    issued_at = snapshot.provenance.forecast_issued_at
    strict = snapshot.provenance.historical_mode is HistoricalMode.STRICT_POINT_IN_TIME
    for price in snapshot.price_observations:
        key = (price.security_id, price.trading_date)
        if key in seen:
            raise _error("RETURN_DUPLICATE_PRICE_REVISION", "price_observations")
        seen.add(key)
        if price.trading_date > cutoff_date:
            raise _error("RETURN_FUTURE_SESSION", "trading_date")
        vintage = vintage_map.get(price.data_vintage_id)
        if vintage is None or price.source != vintage.source:
            raise _error("RETURN_VINTAGE_INVALID", "price_observations")
        if strict and price.available_at > issued_at:
            raise _error("RETURN_FUTURE_AVAILABILITY", "available_at")
        if price.trading_date == cutoff_date:
            cutoff_securities.add(price.security_id)
    if strict and any(row.available_at > issued_at for row in snapshot.source_vintages):
        raise _error("RETURN_FUTURE_AVAILABILITY", "source_vintages")
    securities = {row.security_id for row in snapshot.price_observations}
    if not securities or cutoff_securities != securities:
        raise _error("RETURN_CURRENT_MARK_MISSING", "price_observations")
    return snapshot


def _group_prices(
    snapshot: MarketSnapshot,
) -> tuple[tuple[str, ...], dict[str, dict[date, MarketPriceObservation]]]:
    security_ids = tuple(sorted({row.security_id for row in snapshot.price_observations}))
    output: dict[str, dict[date, MarketPriceObservation]] = {
        security_id: {} for security_id in security_ids
    }
    for row in snapshot.price_observations:
        output[row.security_id][row.trading_date] = row
    return security_ids, output


def _stale_run_lengths(
    prices: dict[date, MarketPriceObservation],
    previous_session_dates: Mapping[date, date | None],
) -> dict[date, int]:
    output: dict[date, int] = {}
    previous: MarketPriceObservation | None = None
    run_length = 1
    for row in sorted(prices.values(), key=lambda item: item.trading_date):
        if previous is None:
            run_length = 1
        else:
            adjacent = previous_session_dates[row.trading_date] == previous.trading_date
            run_length = run_length + 1 if adjacent and row.close == previous.close else 1
        output[row.trading_date] = run_length
        previous = row
    return output


def _construct_security_returns_from_grouped_snapshot(
    snapshot: MarketSnapshot,
    security_ids: tuple[str, ...],
    grouped: dict[str, dict[date, MarketPriceObservation]],
) -> tuple[DerivedReturnObservation, ...]:
    """Construct returns from one already-validated and grouped snapshot."""

    calendar = USEquitiesCalendar()
    previous_session_dates: dict[date, date | None] = {}
    for trading_date in sorted(
        {trading_date for price_map in grouped.values() for trading_date in price_map}
    ):
        try:
            previous_session_dates[trading_date] = calendar.previous_session(
                trading_date
            ).session_date
        except ValueError:
            previous_session_dates[trading_date] = None
    output: list[DerivedReturnObservation] = []
    for security_id in security_ids:
        price_map = grouped[security_id]
        stale_runs = _stale_run_lengths(price_map, previous_session_dates)
        if stale_runs[snapshot.market_data_cutoff.date()] >= STALE_CURRENT_MARK_ERROR_SESSIONS:
            raise _error("STALE_PRICE_ERROR", "current_mark")
        for end_date, current in sorted(price_map.items()):
            start_date = previous_session_dates[end_date]
            if start_date is None:
                continue
            previous = price_map.get(start_date)
            if previous is None:
                continue
            log_return = adjusted_log_return(
                previous.adjusted_close,
                current.adjusted_close,
            )
            output.append(
                DerivedReturnObservation(
                    security_id=security_id,
                    start_date=start_date,
                    end_date=end_date,
                    log_return=log_return,
                    data_snapshot_id=snapshot.market_snapshot_id,
                    start_data_vintage_id=previous.data_vintage_id,
                    end_data_vintage_id=current.data_vintage_id,
                    start_source_revision_id=previous.source_revision_id,
                    end_source_revision_id=current.source_revision_id,
                    start_available_at=previous.available_at,
                    end_available_at=current.available_at,
                    quality_flags=classify_return_quality(
                        log_return,
                        stale_run_length=stale_runs[end_date],
                    ),
                )
            )
    return tuple(sorted(output, key=lambda row: (row.security_id, row.end_date)))


def _construct_security_returns_from_checked_snapshot(
    snapshot: MarketSnapshot,
) -> tuple[DerivedReturnObservation, ...]:
    """Construct returns from a snapshot already accepted by ``_validate_snapshot``."""

    security_ids, grouped = _group_prices(snapshot)
    return _construct_security_returns_from_grouped_snapshot(snapshot, security_ids, grouped)


def construct_security_returns(snapshot: object) -> tuple[DerivedReturnObservation, ...]:
    """Construct every available adjacent-session return before alignment/minimum gates."""

    return _construct_security_returns_from_checked_snapshot(_validate_snapshot(snapshot))


def _checked_dispositions(
    value: object,
) -> dict[tuple[str, date], ReturnQualityDisposition]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise _error("RETURN_DISPOSITION_INVALID", "extreme_return_dispositions")
    output: dict[tuple[str, date], ReturnQualityDisposition] = {}
    for raw_key, raw_disposition in cast(Mapping[object, object], value).items():
        if (
            type(raw_key) is not tuple
            or len(raw_key) != 2
            or type(raw_key[0]) is not str
            or isinstance(raw_key[1], datetime)
            or not isinstance(raw_key[1], date)
            or type(raw_disposition) is not ReturnQualityDisposition
        ):
            raise _error("RETURN_DISPOSITION_INVALID", "extreme_return_dispositions")
        key = (
            _identifier(
                raw_key[0],
                code="RETURN_DISPOSITION_INVALID",
                field="security_id",
            ),
            raw_key[1],
        )
        if key in output:
            raise _error("RETURN_DISPOSITION_INVALID", "extreme_return_dispositions")
        output[key] = raw_disposition
    return output


def _apply_extreme_dispositions(
    observations: tuple[DerivedReturnObservation, ...],
    supplied: dict[tuple[str, date], ReturnQualityDisposition],
) -> tuple[DerivedReturnObservation, ...]:
    extreme_keys = {
        (row.security_id, row.end_date)
        for row in observations
        if _EXTREME_FLAG in row.quality_flags
    }
    if set(supplied) - extreme_keys:
        raise _error("RETURN_DISPOSITION_INVALID", "extreme_return_dispositions")
    if extreme_keys - set(supplied):
        raise _error(
            "EXTREME_RETURN_DISPOSITION_REQUIRED",
            "extreme_return_dispositions",
        )
    output: list[DerivedReturnObservation] = []
    for row in observations:
        key = (row.security_id, row.end_date)
        disposition = supplied.get(key)
        if disposition is ReturnQualityDisposition.DATA_ERROR_REPLACED_BY_NEW_VINTAGE:
            raise _error("RETURN_DISPOSITION_INVALID", "active_data_error")
        output.append(row if disposition is None else row.with_disposition(disposition))
    return tuple(output)


def _candidate_dates(
    grouped: dict[str, dict[date, MarketPriceObservation]],
    cutoff_date: date,
) -> tuple[date, ...]:
    calendar = USEquitiesCalendar()
    try:
        first_possible_dates = [
            calendar.next_session(min(price_map)).session_date for price_map in grouped.values()
        ]
        first_common = max(first_possible_dates)
        return tuple(
            row.session_date for row in calendar.sessions_in_range(first_common, cutoff_date)
        )
    except (ValueError, TypeError):
        raise _error("INSUFFICIENT_ALIGNED_HISTORY", "candidate_sessions") from None


def _gap_diagnostics(rows: tuple[AlignedReturnRow, ...]) -> tuple[int, int]:
    calendar = USEquitiesCalendar()
    gaps = 0
    longest = 1
    current = 1
    for previous, following in zip(rows, rows[1:], strict=False):
        try:
            adjacent = calendar.next_session(previous.end_date).session_date == following.end_date
        except ValueError:
            adjacent = False
        if adjacent:
            current += 1
            longest = max(longest, current)
        else:
            gaps += 1
            current = 1
    return gaps, longest


def build_aligned_return_history(
    snapshot: object,
    *,
    extreme_return_dispositions: object = None,
) -> AlignedReturnHistory:
    """Build the accepted latest fit-ready complete-row return matrix."""

    checked = _validate_snapshot(snapshot)
    security_ids, grouped = _group_prices(checked)
    observations = _construct_security_returns_from_grouped_snapshot(
        checked,
        security_ids,
        grouped,
    )
    by_key = {(row.security_id, row.end_date): row for row in observations}
    candidate_dates = _candidate_dates(grouped, checked.market_data_cutoff.date())
    exclusions: list[ReturnExclusion] = []
    aligned: list[AlignedReturnRow] = []
    calendar = USEquitiesCalendar()
    for end_date in candidate_dates:
        rows = [by_key.get((security_id, end_date)) for security_id in security_ids]
        if all(row is not None for row in rows):
            aligned.append(
                AlignedReturnRow(
                    cast(tuple[DerivedReturnObservation, ...], tuple(rows)),
                    security_ids,
                )
            )
            continue
        for security_id, candidate_row in zip(security_ids, rows, strict=True):
            if candidate_row is not None:
                reason = ReturnExclusionReason.NOT_IN_ALIGNED_INTERSECTION
            elif end_date not in grouped[security_id]:
                reason = ReturnExclusionReason.PRICE_MISSING_AT_END
            else:
                try:
                    previous_date = calendar.previous_session(end_date).session_date
                except ValueError:
                    previous_date = end_date
                reason = (
                    ReturnExclusionReason.PRICE_MISSING_AT_START
                    if previous_date not in grouped[security_id]
                    else ReturnExclusionReason.NOT_IN_ALIGNED_INTERSECTION
                )
            exclusions.append(
                ReturnExclusion(
                    security_id=security_id,
                    end_date=end_date,
                    reason=reason,
                )
            )

    eligible_count = len(aligned)
    if eligible_count < MINIMUM_ALIGNED_RETURNS:
        raise _error("INSUFFICIENT_ALIGNED_HISTORY", "aligned_returns")
    older = (
        tuple(aligned[:-ESTIMATION_TARGET_RETURNS])
        if eligible_count > ESTIMATION_TARGET_RETURNS
        else ()
    )
    selected_without_dispositions = tuple(aligned[-ESTIMATION_TARGET_RETURNS:])
    for aligned_row in older:
        exclusions.extend(
            ReturnExclusion(
                security_id=security_id,
                end_date=aligned_row.end_date,
                reason=ReturnExclusionReason.OUTSIDE_ESTIMATION_WINDOW,
                return_id=return_id,
            )
            for security_id, return_id in zip(
                aligned_row.ordered_security_ids,
                aligned_row.return_ids,
                strict=True,
            )
        )
    ordered_exclusions = tuple(
        sorted(
            exclusions,
            key=lambda row: (row.end_date, row.security_id, row.reason.value),
        )
    )
    supplied_dispositions = _checked_dispositions(extreme_return_dispositions)
    selected_has_extreme = any(
        _EXTREME_FLAG in row.quality_flags for row in selected_without_dispositions
    )
    if not supplied_dispositions and not selected_has_extreme:
        selected = selected_without_dispositions
    else:
        selected_observations = tuple(
            by_key[(security_id, row.end_date)]
            for row in selected_without_dispositions
            for security_id in security_ids
        )
        disposition_rows = _apply_extreme_dispositions(
            selected_observations,
            supplied_dispositions,
        )
        dispositions_by_key = {(row.security_id, row.end_date): row for row in disposition_rows}
        selected = tuple(
            AlignedReturnRow(
                tuple(
                    dispositions_by_key[(security_id, row.end_date)] for security_id in security_ids
                ),
                security_ids,
            )
            for row in selected_without_dispositions
        )
    del observations
    del by_key
    gaps, longest = _gap_diagnostics(selected)
    return AlignedReturnHistory(
        snapshot=checked,
        source_vintage_ids=tuple(sorted(row.data_vintage_id for row in checked.source_vintages)),
        ordered_security_ids=security_ids,
        aligned_rows=selected,
        exclusions=ordered_exclusions,
        candidate_session_count=len(candidate_dates),
        eligible_aligned_count=eligible_count,
        gap_count=gaps,
        longest_contiguous_segment=longest,
    )


__all__ = [
    "ADJUSTED_LOG_RETURN_POLICY_ID",
    "ALIGNMENT_POLICY_ID",
    "ESTIMATION_TARGET_RETURNS",
    "ESTIMATION_WINDOW_POLICY_ID",
    "EXTREME_ABSOLUTE_LOG_RETURN",
    "MINIMUM_ALIGNED_RETURNS",
    "RETURN_QUALITY_POLICY_ID",
    "AlignedReturnHistory",
    "AlignedReturnRow",
    "DerivedReturnObservation",
    "ReturnExclusion",
    "ReturnExclusionReason",
    "ReturnHistoryError",
    "ReturnQualityDisposition",
    "adjusted_log_return",
    "build_aligned_return_history",
    "classify_return_quality",
    "construct_security_returns",
]
