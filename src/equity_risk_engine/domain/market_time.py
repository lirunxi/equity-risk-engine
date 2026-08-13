"""Versioned US-equity sessions and canonical aware-instant primitives."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version
from typing import Any, ClassVar, Final

import exchange_calendars  # type: ignore[import-untyped]

US_EQUITIES_CALENDAR_ID: Final = "US_EQUITIES"
_EXCHANGE_CALENDAR_NAME: Final = "XNYS"
_QUALIFIED_EXCHANGE_CALENDARS_VERSION: Final = "4.13.2"
US_EQUITIES_CALENDAR_SUPPORT_START: Final = date(1970, 1, 1)
US_EQUITIES_CALENDAR_SUPPORT_END: Final = date(2100, 12, 31)


def _installed_calendar_provider_version() -> str:
    try:
        installed = version("exchange-calendars")
    except PackageNotFoundError as exc:  # pragma: no cover - packaging invariant
        raise RuntimeError("qualified calendar provider is not installed") from exc
    if installed != _QUALIFIED_EXCHANGE_CALENDARS_VERSION:
        raise RuntimeError("installed calendar provider does not match the qualified version")
    return installed


US_EQUITIES_CALENDAR_VERSION: Final = (
    f"{US_EQUITIES_CALENDAR_ID}:{_EXCHANGE_CALENDAR_NAME}:"
    f"{US_EQUITIES_CALENDAR_SUPPORT_START.isoformat()}:"
    f"{US_EQUITIES_CALENDAR_SUPPORT_END.isoformat()}:"
    f"exchange-calendars:{_installed_calendar_provider_version()}"
)


def to_utc_instant(value: object) -> datetime:
    """Validate an aware datetime and normalize the represented instant to UTC."""

    if not isinstance(value, datetime):
        raise ValueError("instant must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("aware instant must include a timezone offset")
    return value.astimezone(UTC)


def parse_aware_instant(value: object) -> datetime:
    """Parse an ISO/RFC-3339 timestamp that contains an explicit timezone offset."""

    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValueError("aware instant must be valid ISO/RFC-3339 text")
    try:
        parsed = datetime.fromisoformat(value)
        return to_utc_instant(parsed)
    except (ValueError, OverflowError) as exc:
        raise ValueError("aware instant must be valid ISO/RFC-3339 text") from exc


@lru_cache(maxsize=4096)
def _cached_canonical_utc_instant(utc_value: datetime) -> str:
    """Serialize one already-normalized immutable UTC instant."""

    return utc_value.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def canonical_instant(value: object) -> str:
    """Serialize an aware instant in canonical UTC form with microsecond precision."""

    return _cached_canonical_utc_instant(to_utc_instant(value))


def _require_session_date(value: object) -> date:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise ValueError("session date must be a date without a time")
    return value


def _standard_datetime(value: object) -> datetime:
    converter = getattr(value, "to_pydatetime", None)
    converted = converter() if callable(converter) else value
    if not isinstance(converted, datetime):  # pragma: no cover - wrapped-library invariant
        raise RuntimeError("calendar provider returned a non-datetime boundary")
    return to_utc_instant(converted)


def _standard_date(value: object) -> date:
    converter = getattr(value, "date", None)
    converted = converter() if callable(converter) else value
    if isinstance(converted, datetime) or not isinstance(converted, date):
        raise RuntimeError("calendar provider returned a non-date session label")
    return converted


@dataclass(frozen=True, slots=True)
class MarketSession:
    """One immutable regular US-equity session from the qualified calendar."""

    calendar_id: str
    calendar_version: str
    session_date: date
    open_at: datetime
    close_at: datetime


class USEquitiesCalendar:
    """Project-owned wrapper around the qualified XNYS session calendar."""

    calendar_id: ClassVar[str] = US_EQUITIES_CALENDAR_ID
    calendar_version: ClassVar[str] = US_EQUITIES_CALENDAR_VERSION

    def __init__(self) -> None:
        self._calendar: Any = exchange_calendars.get_calendar(
            _EXCHANGE_CALENDAR_NAME,
            start=US_EQUITIES_CALENDAR_SUPPORT_START.isoformat(),
            end=US_EQUITIES_CALENDAR_SUPPORT_END.isoformat(),
        )
        self._first_session_date = _standard_date(self._calendar.first_session)
        self._last_session_date = _standard_date(self._calendar.last_session)

    def _require_supported_date(self, value: object) -> date:
        checked_date = _require_session_date(value)
        if not (
            US_EQUITIES_CALENDAR_SUPPORT_START <= checked_date <= US_EQUITIES_CALENDAR_SUPPORT_END
        ):
            raise ValueError("session date is outside the qualified calendar range")
        return checked_date

    def is_session(self, session_date: date) -> bool:
        checked_date = self._require_supported_date(session_date)
        if not self._first_session_date <= checked_date <= self._last_session_date:
            return False
        return bool(self._calendar.is_session(checked_date.isoformat()))

    def session(self, session_date: date) -> MarketSession:
        checked_date = _require_session_date(session_date)
        if not self.is_session(checked_date):
            raise ValueError("date is not a US_EQUITIES session")
        label = checked_date.isoformat()
        return MarketSession(
            calendar_id=self.calendar_id,
            calendar_version=self.calendar_version,
            session_date=checked_date,
            open_at=_standard_datetime(self._calendar.session_open(label)),
            close_at=_standard_datetime(self._calendar.session_close(label)),
        )

    def previous_session(self, session_date: date) -> MarketSession:
        checked_date = self.session(session_date).session_date
        if checked_date == self._first_session_date:
            raise ValueError("previous session is outside the qualified calendar range")
        previous_label = self._calendar.previous_session(checked_date.isoformat())
        return self.session(_standard_date(previous_label))

    def latest_session_on_or_before(self, calendar_date: date) -> MarketSession:
        """Return the latest supported session on or before one calendar date."""

        checked_date = self._require_supported_date(calendar_date)
        if checked_date < self._first_session_date:
            raise ValueError("no US_EQUITIES session exists on or before date")
        if self.is_session(checked_date):
            return self.session(checked_date)
        try:
            session_label = self._calendar.date_to_session(
                checked_date.isoformat(),
                direction="previous",
            )
        except ValueError as exc:
            raise ValueError("no US_EQUITIES session exists on or before date") from exc
        return self.session(_standard_date(session_label))

    def next_session(self, session_date: date) -> MarketSession:
        checked_date = self.session(session_date).session_date
        if checked_date == self._last_session_date:
            raise ValueError("next session is outside the qualified calendar range")
        next_label = self._calendar.next_session(checked_date.isoformat())
        return self.session(_standard_date(next_label))

    def sessions_in_range(self, start_date: date, end_date: date) -> tuple[MarketSession, ...]:
        checked_start = _require_session_date(start_date)
        checked_end = _require_session_date(end_date)
        if checked_start > checked_end:
            raise ValueError("session range start must not be after its end")
        checked_start = self._require_supported_date(checked_start)
        checked_end = self._require_supported_date(checked_end)
        effective_start = max(checked_start, self._first_session_date)
        effective_end = min(checked_end, self._last_session_date)
        if effective_start > effective_end:
            return ()
        labels = self._calendar.sessions_in_range(
            effective_start.isoformat(), effective_end.isoformat()
        )
        return tuple(self.session(_standard_date(label)) for label in labels)

    def require_session_close(self, session_date: date, as_of_timestamp: datetime) -> MarketSession:
        session = self.session(session_date)
        if to_utc_instant(as_of_timestamp) != session.close_at:
            raise ValueError("as-of timestamp must equal the session's official close")
        return session
