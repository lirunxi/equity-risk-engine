from dataclasses import FrozenInstanceError
from datetime import datetime
from decimal import Decimal
from typing import Any

import pytest

from equity_risk_engine.domain.decimal_values import canonical_decimal
from equity_risk_engine.domain.market_time import parse_aware_instant
from equity_risk_engine.domain.portfolio_intent import RetailPortfolioIntent, RetailWeightRow
from equity_risk_engine.domain.quantity_portfolio import (
    PortfolioSourceError,
    QuantityInstrumentType,
    QuantityPortfolioSource,
    QuantityPosition,
    require_portfolio_source_mode,
)
from equity_risk_engine.domain.vocabulary import FailureCode, PortfolioMode


def _instant(value: str) -> datetime:
    return parse_aware_instant(value)


def _position(
    fixture: dict[str, Any],
    row: dict[str, str],
    **overrides: object,
) -> QuantityPosition:
    values: dict[str, object] = {
        "portfolio_id": fixture["portfolio_id"],
        "as_of_timestamp": _instant("2026-11-27T18:00:00Z"),
        "security_id": row["security_id"],
        "ticker": row["ticker"],
        "instrument_type": QuantityInstrumentType(row["instrument_type"]),
        "quantity": row["quantity"],
        "currency": row["currency"],
        "price": row["price"],
        "sector": row["sector"],
        "country": row["country"],
    }
    values.update(overrides)
    return QuantityPosition(**values)


def _source(
    fixture: dict[str, Any],
    positions: tuple[QuantityPosition, ...],
    **overrides: object,
) -> QuantityPortfolioSource:
    values: dict[str, object] = {
        "portfolio_id": fixture["portfolio_id"],
        "as_of_timestamp": _instant("2026-11-27T18:00:00Z"),
        "base_currency": fixture["base_currency"],
        "cash_balance": fixture["cash_balance"],
        "snapshot_source": fixture["snapshot_source"],
        "positions": positions,
    }
    values.update(overrides)
    return QuantityPortfolioSource(**values)


def _assert_code(expected: str, call: Any) -> PortfolioSourceError:
    with pytest.raises(PortfolioSourceError) as captured:
        call()
    assert captured.value.code == FailureCode(expected)
    return captured.value


def test_long_short_cash_source_is_exact_and_immutable(m1_004_fixture: dict[str, Any]) -> None:
    fixture = m1_004_fixture["valid_quantity_source"]
    positions = tuple(_position(fixture, row) for row in fixture["positions"])
    source = _source(fixture, positions)

    assert [position.ticker for position in source.positions] == ["LONG", "SHORT-ETF"]
    assert [canonical_decimal(position.quantity) for position in source.positions] == [
        "10.5",
        "-2.25",
    ]
    assert canonical_decimal(source.cash_balance) == "-100"
    assert source.positions[1].sector == "UNKNOWN"
    assert source.has_market_risk_factors
    assert source.require_market_risk_factors() is source
    assert not hasattr(source, "portfolio_snapshot_id")

    with pytest.raises(FrozenInstanceError):
        source.cash_balance = Decimal("0")  # type: ignore[misc]


def test_cash_only_and_empty_zero_cash_boundaries(m1_004_fixture: dict[str, Any]) -> None:
    fixture = m1_004_fixture["cash_only"]
    source = _source(fixture, ())

    assert not source.has_market_risk_factors
    _assert_code("PORTFOLIO_NO_MARKET_RISK_FACTORS", source.require_market_risk_factors)
    _assert_code(
        "QUANTITY_PORTFOLIO_EMPTY",
        lambda: _source(fixture, (), cash_balance="0"),
    )


def test_duplicate_and_header_mismatch_fail_without_aggregation(
    m1_004_fixture: dict[str, Any],
) -> None:
    fixture = m1_004_fixture["valid_quantity_source"]
    first = _position(fixture, fixture["positions"][0])
    duplicate = _position(fixture, fixture["positions"][1], security_id=first.security_id)

    error = _assert_code(
        "QUANTITY_PORTFOLIO_DUPLICATE_SECURITY",
        lambda: _source(fixture, (first, duplicate)),
    )
    assert error.row_index == 1

    wrong_id = _position(fixture, fixture["positions"][0], portfolio_id="OTHER")
    _assert_code(
        "QUANTITY_POSITION_HEADER_MISMATCH",
        lambda: _source(fixture, (wrong_id,)),
    )
    wrong_time = _position(
        fixture,
        fixture["positions"][0],
        as_of_timestamp=_instant("2026-11-30T21:00:00Z"),
    )
    _assert_code(
        "QUANTITY_POSITION_HEADER_MISMATCH",
        lambda: _source(fixture, (wrong_time,)),
    )


def test_position_field_failures_are_stable(m1_004_fixture: dict[str, Any]) -> None:
    fixture = m1_004_fixture["valid_quantity_source"]
    base_row = fixture["positions"][0]

    for field, value, code in m1_004_fixture["invalid_position_fields"]:
        converted: object = value
        if field == "instrument_type":
            converted = value
        _assert_code(
            code,
            lambda field=field, converted=converted: _position(
                fixture, base_row, **{field: converted}
            ),
        )

    for invalid in (1, 1.0, True, None, "NaN", "Infinity"):
        _assert_code(
            "QUANTITY_POSITION_QUANTITY_INVALID",
            lambda invalid=invalid: _position(fixture, base_row, quantity=invalid),
        )


def test_official_close_and_source_header_are_strict(m1_004_fixture: dict[str, Any]) -> None:
    fixture = m1_004_fixture["valid_quantity_source"]
    position = _position(fixture, fixture["positions"][0])

    _assert_code(
        "QUANTITY_PORTFOLIO_AS_OF_INVALID",
        lambda: _source(fixture, (position,), as_of_timestamp=datetime(2026, 11, 27, 18)),
    )
    _assert_code(
        "QUANTITY_PORTFOLIO_AS_OF_NOT_CLOSE",
        lambda: _source(
            fixture,
            (position,),
            as_of_timestamp=_instant("2026-11-27T17:59:59Z"),
        ),
    )
    _assert_code(
        "QUANTITY_PORTFOLIO_CURRENCY_UNSUPPORTED",
        lambda: _source(fixture, (position,), base_currency="CAD"),
    )


def test_quantity_and_retail_sources_have_disjoint_modes(
    m1_004_fixture: dict[str, Any],
) -> None:
    fixture = m1_004_fixture["valid_quantity_source"]
    quantity = _source(fixture, (_position(fixture, fixture["positions"][0]),))
    retail = RetailPortfolioIntent("100", (RetailWeightRow("AAPL", "1"),))

    sources: dict[str, object] = {
        "QUANTITY_SNAPSHOT": quantity,
        "RETAIL_WEIGHT_PORTFOLIO": retail,
    }
    for source_name, mode_name, accepted in m1_004_fixture["mode_matrix"]:
        source = sources[source_name]
        mode = PortfolioMode(mode_name)
        if accepted:
            assert require_portfolio_source_mode(source, mode) is mode
        else:
            _assert_code(
                "PORTFOLIO_MODE_SOURCE_MISMATCH",
                lambda source=source, mode=mode: require_portfolio_source_mode(source, mode),
            )


def test_source_rejects_non_positions_and_is_defensive(m1_004_fixture: dict[str, Any]) -> None:
    fixture = m1_004_fixture["valid_quantity_source"]
    position = _position(fixture, fixture["positions"][0])
    supplied = [position]
    source = _source(fixture, supplied)  # type: ignore[arg-type]
    supplied.clear()

    assert source.positions == (position,)
    _assert_code(
        "QUANTITY_PORTFOLIO_POSITION_INVALID",
        lambda: _source(fixture, (object(),)),  # type: ignore[arg-type]
    )
    _assert_code(
        "PORTFOLIO_SOURCE_INVALID",
        lambda: require_portfolio_source_mode(object(), PortfolioMode.STATIC_QUANTITY_RESEARCH),
    )
