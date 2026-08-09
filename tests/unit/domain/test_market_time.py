from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest

from equity_risk_engine.domain.market_time import (
    canonical_instant,
    parse_aware_instant,
    to_utc_instant,
)


def test_aware_instant_normalizes_to_utc_with_six_digits(
    m1_001_fixture: dict[str, Any],
) -> None:
    instant_fixture = m1_001_fixture["instants"]
    parsed = parse_aware_instant(instant_fixture["equivalent_offset"])

    assert parsed.tzinfo is UTC
    assert canonical_instant(parsed) == instant_fixture["canonical"]
    assert (
        canonical_instant(datetime(2026, 11, 27, 13, tzinfo=timezone(timedelta(hours=-5))))
        == instant_fixture["canonical"]
    )


@pytest.mark.parametrize("microsecond", [0, 1, 120_000, 999_999])
def test_canonical_instant_always_emits_six_fractional_digits(microsecond: int) -> None:
    rendered = canonical_instant(datetime(2026, 1, 2, 3, 4, 5, microsecond, tzinfo=UTC))

    assert rendered == f"2026-01-02T03:04:05.{microsecond:06d}Z"


def test_naive_and_malformed_instants_fail(m1_001_fixture: dict[str, Any]) -> None:
    for value in m1_001_fixture["instants"]["invalid"]:
        with pytest.raises(ValueError, match="aware instant"):
            parse_aware_instant(value)

    with pytest.raises(ValueError, match="aware instant"):
        to_utc_instant(datetime(2026, 11, 27, 18))


def test_non_datetime_instant_fails() -> None:
    with pytest.raises(ValueError, match="datetime"):
        to_utc_instant("2026-11-27T18:00:00Z")
