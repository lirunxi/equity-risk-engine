from datetime import date, datetime
from typing import Any, cast

import pytest

from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_SUPPORT_END,
    US_EQUITIES_CALENDAR_SUPPORT_START,
    US_EQUITIES_CALENDAR_VERSION,
    USEquitiesCalendar,
    canonical_instant,
    parse_aware_instant,
)


def test_calendar_matches_dst_holiday_and_early_close_fixture(
    m1_001_fixture: dict[str, Any],
) -> None:
    fixture = m1_001_fixture["calendar"]
    calendar = USEquitiesCalendar()

    assert calendar.calendar_id == fixture["calendar_id"] == US_EQUITIES_CALENDAR_ID
    assert calendar.calendar_version == fixture["calendar_version"] == US_EQUITIES_CALENDAR_VERSION
    assert date.fromisoformat(fixture["support_start_date"]) == US_EQUITIES_CALENDAR_SUPPORT_START
    assert date.fromisoformat(fixture["support_end_date"]) == US_EQUITIES_CALENDAR_SUPPORT_END

    for expected in fixture["dst_sessions"]:
        session = calendar.session(date.fromisoformat(expected["session_date"]))
        assert type(session.open_at) is datetime
        assert type(session.close_at) is datetime
        assert canonical_instant(session.open_at) == expected["open_at"]
        assert canonical_instant(session.close_at) == expected["close_at"]

    holiday = date.fromisoformat(fixture["holiday"])
    assert not calendar.is_session(holiday)
    with pytest.raises(ValueError, match="US_EQUITIES session"):
        calendar.session(holiday)

    early_close_fixture = fixture["early_close"]
    early_close = calendar.session(date.fromisoformat(early_close_fixture["session_date"]))
    assert canonical_instant(early_close.open_at) == early_close_fixture["open_at"]
    assert canonical_instant(early_close.close_at) == early_close_fixture["close_at"]


def test_calendar_navigation_and_close_validation(m1_001_fixture: dict[str, Any]) -> None:
    calendar = USEquitiesCalendar()
    friday = date(2026, 3, 6)
    monday = date(2026, 3, 9)

    assert calendar.next_session(friday).session_date == monday
    assert calendar.previous_session(monday).session_date == friday
    session_dates = tuple(
        session.session_date for session in calendar.sessions_in_range(friday, monday)
    )
    assert session_dates == (
        friday,
        monday,
    )

    early_close_fixture = m1_001_fixture["calendar"]["early_close"]
    early_close_date = date.fromisoformat(early_close_fixture["session_date"])
    equivalent_offset = parse_aware_instant(m1_001_fixture["instants"]["equivalent_offset"])
    assert calendar.require_session_close(early_close_date, equivalent_offset).session_date == (
        early_close_date
    )

    with pytest.raises(ValueError, match="official close"):
        calendar.require_session_close(
            early_close_date,
            parse_aware_instant("2026-11-27T17:59:59.999999Z"),
        )

    with pytest.raises(ValueError, match="start"):
        calendar.sessions_in_range(monday, friday)

    with pytest.raises(ValueError, match="date without a time"):
        calendar.is_session(cast(date, parse_aware_instant("2026-03-09T20:00:00Z")))


def test_calendar_support_domain_and_navigation_fail_stably(
    m1_001_fixture: dict[str, Any],
) -> None:
    fixture = m1_001_fixture["calendar"]
    calendar = USEquitiesCalendar()
    first_session = date.fromisoformat(fixture["first_session_date"])
    last_session = date.fromisoformat(fixture["last_session_date"])

    assert not calendar.is_session(US_EQUITIES_CALENDAR_SUPPORT_START)
    assert (
        calendar.sessions_in_range(
            US_EQUITIES_CALENDAR_SUPPORT_START,
            US_EQUITIES_CALENDAR_SUPPORT_START,
        )
        == ()
    )
    assert calendar.session(first_session).session_date == first_session
    assert calendar.session(last_session).session_date == last_session
    assert tuple(
        session.session_date
        for session in calendar.sessions_in_range(
            US_EQUITIES_CALENDAR_SUPPORT_START,
            first_session,
        )
    ) == (first_session,)

    for unsupported in (
        date.min,
        US_EQUITIES_CALENDAR_SUPPORT_START.replace(year=1969),
        US_EQUITIES_CALENDAR_SUPPORT_END.replace(year=2101),
        date.max,
    ):
        with pytest.raises(ValueError, match="outside the qualified calendar range"):
            calendar.is_session(unsupported)

    with pytest.raises(ValueError, match="previous session is outside"):
        calendar.previous_session(first_session)
    with pytest.raises(ValueError, match="next session is outside"):
        calendar.next_session(last_session)

    with pytest.raises(ValueError, match="outside the qualified calendar range"):
        calendar.sessions_in_range(
            US_EQUITIES_CALENDAR_SUPPORT_START.replace(year=1969),
            US_EQUITIES_CALENDAR_SUPPORT_START,
        )
