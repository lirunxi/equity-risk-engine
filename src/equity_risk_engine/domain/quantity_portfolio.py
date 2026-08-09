"""Immutable retained quantity-portfolio source and mode separation."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Final, Self

from equity_risk_engine.domain.decimal_values import parse_exact_decimal
from equity_risk_engine.domain.identifiers import canonical_ticker, normalize_identifier
from equity_risk_engine.domain.market_time import USEquitiesCalendar, to_utc_instant
from equity_risk_engine.domain.portfolio_intent import RetailPortfolioIntent
from equity_risk_engine.domain.vocabulary import FailureCode, PortfolioMode

QUANTITY_PORTFOLIO_BASE_CURRENCY: Final = "USD"
QUANTITY_POSITION_CURRENCY: Final = "USD"
QUANTITY_POSITION_COUNTRY: Final = "US"


class QuantityInstrumentType(StrEnum):
    """Release 1 instrument types accepted by the quantity source boundary."""

    EQUITY = "EQUITY"
    ETF = "ETF"


class PortfolioSourceError(ValueError):
    """Stable internal failure at a portfolio source or mode boundary."""

    __slots__ = ("code", "field", "row_index")

    def __init__(
        self,
        code: FailureCode,
        *,
        field: str,
        row_index: int | None = None,
    ) -> None:
        self.code = code
        self.field = field
        self.row_index = row_index
        location = field if row_index is None else f"positions[{row_index}].{field}"
        super().__init__(f"{code}: invalid {location}")


def _failure(value: str) -> FailureCode:
    return FailureCode(value)


def _identifier(value: object, *, code: str, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise PortfolioSourceError(_failure(code), field=field) from None


def _instant(value: object, *, code: str, field: str) -> datetime:
    try:
        return to_utc_instant(value)
    except ValueError:
        raise PortfolioSourceError(_failure(code), field=field) from None


def _decimal(value: object, *, code: str, field: str) -> Decimal:
    try:
        parsed = parse_exact_decimal(value)
    except ValueError:
        raise PortfolioSourceError(_failure(code), field=field) from None
    return Decimal(0) if parsed.is_zero() else parsed


@dataclass(frozen=True, slots=True, init=False)
class QuantityPosition:
    """One exact quantity position before market-snapshot reconciliation."""

    portfolio_id: str
    as_of_timestamp: datetime
    security_id: str
    ticker: str
    instrument_type: QuantityInstrumentType
    quantity: Decimal
    currency: str
    price: Decimal
    sector: str
    country: str

    def __init__(
        self,
        *,
        portfolio_id: object,
        as_of_timestamp: object,
        security_id: object,
        ticker: object,
        instrument_type: object,
        quantity: object,
        currency: object,
        price: object,
        sector: object,
        country: object,
    ) -> None:
        checked_portfolio_id = _identifier(
            portfolio_id,
            code="QUANTITY_POSITION_PORTFOLIO_ID_INVALID",
            field="portfolio_id",
        )
        checked_as_of = _instant(
            as_of_timestamp,
            code="QUANTITY_POSITION_AS_OF_INVALID",
            field="as_of_timestamp",
        )
        checked_security_id = _identifier(
            security_id,
            code="QUANTITY_POSITION_SECURITY_ID_INVALID",
            field="security_id",
        )
        try:
            checked_ticker = canonical_ticker(ticker)
        except ValueError:
            raise PortfolioSourceError(
                _failure("QUANTITY_POSITION_TICKER_INVALID"), field="ticker"
            ) from None
        if type(instrument_type) is not QuantityInstrumentType:
            raise PortfolioSourceError(
                _failure("QUANTITY_POSITION_INSTRUMENT_UNSUPPORTED"),
                field="instrument_type",
            )
        checked_quantity = _decimal(
            quantity,
            code="QUANTITY_POSITION_QUANTITY_INVALID",
            field="quantity",
        )
        if checked_quantity == 0:
            raise PortfolioSourceError(
                _failure("QUANTITY_POSITION_QUANTITY_ZERO"), field="quantity"
            )
        if type(currency) is not str or currency != QUANTITY_POSITION_CURRENCY:
            raise PortfolioSourceError(
                _failure("QUANTITY_POSITION_CURRENCY_UNSUPPORTED"), field="currency"
            )
        checked_price = _decimal(
            price,
            code="QUANTITY_POSITION_PRICE_INVALID",
            field="price",
        )
        if checked_price <= 0:
            raise PortfolioSourceError(_failure("QUANTITY_POSITION_PRICE_INVALID"), field="price")
        checked_sector = _identifier(
            sector,
            code="QUANTITY_POSITION_SECTOR_INVALID",
            field="sector",
        )
        if type(country) is not str or country != QUANTITY_POSITION_COUNTRY:
            raise PortfolioSourceError(
                _failure("QUANTITY_POSITION_COUNTRY_UNSUPPORTED"), field="country"
            )

        object.__setattr__(self, "portfolio_id", checked_portfolio_id)
        object.__setattr__(self, "as_of_timestamp", checked_as_of)
        object.__setattr__(self, "security_id", checked_security_id)
        object.__setattr__(self, "ticker", checked_ticker)
        object.__setattr__(self, "instrument_type", instrument_type)
        object.__setattr__(self, "quantity", checked_quantity)
        object.__setattr__(self, "currency", currency)
        object.__setattr__(self, "price", checked_price)
        object.__setattr__(self, "sector", checked_sector)
        object.__setattr__(self, "country", country)


def _positions(value: object) -> tuple[object, ...]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Iterable):
        raise PortfolioSourceError(
            _failure("QUANTITY_PORTFOLIO_POSITIONS_INVALID"), field="positions"
        )
    try:
        return tuple(value)
    except TypeError:
        raise PortfolioSourceError(
            _failure("QUANTITY_PORTFOLIO_POSITIONS_INVALID"), field="positions"
        ) from None


@dataclass(frozen=True, slots=True, init=False)
class QuantityPortfolioSource:
    """Validated quantity source; final snapshot identity belongs to M1-006."""

    portfolio_id: str
    as_of_timestamp: datetime
    base_currency: str
    cash_balance: Decimal
    snapshot_source: str
    positions: tuple[QuantityPosition, ...]

    def __init__(
        self,
        *,
        portfolio_id: object,
        as_of_timestamp: object,
        base_currency: object,
        cash_balance: object,
        snapshot_source: object,
        positions: object,
    ) -> None:
        checked_portfolio_id = _identifier(
            portfolio_id,
            code="QUANTITY_PORTFOLIO_ID_INVALID",
            field="portfolio_id",
        )
        checked_as_of = _instant(
            as_of_timestamp,
            code="QUANTITY_PORTFOLIO_AS_OF_INVALID",
            field="as_of_timestamp",
        )
        try:
            USEquitiesCalendar().require_session_close(checked_as_of.date(), checked_as_of)
        except ValueError:
            raise PortfolioSourceError(
                _failure("QUANTITY_PORTFOLIO_AS_OF_NOT_CLOSE"), field="as_of_timestamp"
            ) from None
        if type(base_currency) is not str or base_currency != QUANTITY_PORTFOLIO_BASE_CURRENCY:
            raise PortfolioSourceError(
                _failure("QUANTITY_PORTFOLIO_CURRENCY_UNSUPPORTED"), field="base_currency"
            )
        checked_cash = _decimal(
            cash_balance,
            code="QUANTITY_PORTFOLIO_CASH_INVALID",
            field="cash_balance",
        )
        checked_source = _identifier(
            snapshot_source,
            code="QUANTITY_PORTFOLIO_SOURCE_INVALID",
            field="snapshot_source",
        )

        seen_security_ids: set[str] = set()
        checked_positions: list[QuantityPosition] = []
        for row_index, row in enumerate(_positions(positions)):
            if type(row) is not QuantityPosition:
                raise PortfolioSourceError(
                    _failure("QUANTITY_PORTFOLIO_POSITION_INVALID"),
                    field="row",
                    row_index=row_index,
                )
            if row.portfolio_id != checked_portfolio_id or row.as_of_timestamp != checked_as_of:
                raise PortfolioSourceError(
                    _failure("QUANTITY_POSITION_HEADER_MISMATCH"),
                    field="header",
                    row_index=row_index,
                )
            if row.security_id in seen_security_ids:
                raise PortfolioSourceError(
                    _failure("QUANTITY_PORTFOLIO_DUPLICATE_SECURITY"),
                    field="security_id",
                    row_index=row_index,
                )
            seen_security_ids.add(row.security_id)
            checked_positions.append(row)
        immutable_positions = tuple(checked_positions)
        if not immutable_positions and checked_cash == 0:
            raise PortfolioSourceError(_failure("QUANTITY_PORTFOLIO_EMPTY"), field="positions")

        object.__setattr__(self, "portfolio_id", checked_portfolio_id)
        object.__setattr__(self, "as_of_timestamp", checked_as_of)
        object.__setattr__(self, "base_currency", base_currency)
        object.__setattr__(self, "cash_balance", checked_cash)
        object.__setattr__(self, "snapshot_source", checked_source)
        object.__setattr__(self, "positions", immutable_positions)

    @property
    def has_market_risk_factors(self) -> bool:
        """Whether the source contains at least one supported security position."""

        return bool(self.positions)

    def require_market_risk_factors(self) -> Self:
        """Fail when a calculation requiring market factors receives cash only."""

        if not self.has_market_risk_factors:
            raise PortfolioSourceError(
                _failure("PORTFOLIO_NO_MARKET_RISK_FACTORS"), field="positions"
            )
        return self


def require_portfolio_source_mode(source: object, mode: object) -> PortfolioMode:
    """Validate source-kind/portfolio-mode compatibility without entering identity."""

    if type(mode) is not PortfolioMode:
        raise PortfolioSourceError(_failure("PORTFOLIO_MODE_INVALID"), field="portfolio_mode")
    if type(source) is QuantityPortfolioSource:
        accepted = {
            PortfolioMode.HISTORICAL_SNAPSHOT_SCHEDULE,
            PortfolioMode.STATIC_QUANTITY_RESEARCH,
        }
    elif type(source) is RetailPortfolioIntent:
        accepted = {PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH}
    else:
        raise PortfolioSourceError(_failure("PORTFOLIO_SOURCE_INVALID"), field="portfolio_source")
    if mode not in accepted:
        raise PortfolioSourceError(
            _failure("PORTFOLIO_MODE_SOURCE_MISMATCH"), field="portfolio_mode"
        )
    return mode
