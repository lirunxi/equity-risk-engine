"""Immutable unresolved retail portfolio source-intent contract."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import (
    Decimal,
    DecimalException,
    Inexact,
    InvalidOperation,
    Overflow,
    Rounded,
    Underflow,
    localcontext,
)
from itertools import islice
from typing import ClassVar, Final

from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.decimal_values import canonical_decimal, parse_exact_decimal
from equity_risk_engine.domain.vocabulary import FailureCode

RETAIL_PORTFOLIO_SCHEMA_VERSION: Final = "RETAIL_WEIGHT_PORTFOLIO_V1"
RETAIL_PORTFOLIO_BASE_CURRENCY: Final = "USD"
RETAIL_PORTFOLIO_MIN_HOLDINGS: Final = 1
RETAIL_PORTFOLIO_MAX_HOLDINGS: Final = 100
RETAIL_TICKER_MAX_LENGTH: Final = 20
RETAIL_AMOUNT_MAX_DIGITS: Final = 18
RETAIL_AMOUNT_MAX_FRACTIONAL_DIGITS: Final = 2
RETAIL_WEIGHT_MAX_DIGITS: Final = 18
RETAIL_WEIGHT_MAX_FRACTIONAL_DIGITS: Final = 12

_EXACT_ARITHMETIC_PRECISION: Final = 64
_TICKER_PATTERN: Final[re.Pattern[str]] = re.compile(
    rf"^[A-Za-z0-9.-]{{1,{RETAIL_TICKER_MAX_LENGTH}}}$",
    flags=re.ASCII,
)

_AMOUNT_INVALID: Final = FailureCode("RETAIL_INTENT_AMOUNT_INVALID")
_AMOUNT_PRECISION: Final = FailureCode("RETAIL_INTENT_AMOUNT_PRECISION")
_HOLDING_COUNT: Final = FailureCode("RETAIL_INTENT_HOLDING_COUNT")
_ROW_INVALID: Final = FailureCode("RETAIL_INTENT_ROW_INVALID")
_TICKER_INVALID: Final = FailureCode("RETAIL_INTENT_TICKER_INVALID")
_DUPLICATE_TICKER: Final = FailureCode("RETAIL_INTENT_DUPLICATE_TICKER")
_WEIGHT_INVALID: Final = FailureCode("RETAIL_INTENT_WEIGHT_INVALID")
_WEIGHT_PRECISION: Final = FailureCode("RETAIL_INTENT_WEIGHT_PRECISION")
_WEIGHT_TOTAL: Final = FailureCode("RETAIL_INTENT_WEIGHT_TOTAL")
_ALLOCATION_INVALID: Final = FailureCode("RETAIL_INTENT_ALLOCATION_INVALID")


class RetailPortfolioIntentError(ValueError):
    """Stable internal failure for one retail source-intent boundary."""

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
        location = field if row_index is None else f"holding_rows[{row_index}].{field}"
        super().__init__(f"{code}: invalid {location}")


def _canonical_precision(value: Decimal) -> tuple[int, int]:
    """Return expanded canonical precision/scale for one validated non-zero value."""

    _, raw_digits, raw_exponent = value.as_tuple()
    if not isinstance(raw_exponent, int):  # pragma: no cover - finite Decimal invariant
        raise RuntimeError("finite decimal exponent must be an integer")

    digits = list(raw_digits)
    exponent = raw_exponent
    while exponent < 0 and digits[-1] == 0:
        digits.pop()
        exponent += 1

    fractional_digits = max(-exponent, 0)
    integer_digits = max(len(digits) + exponent, 0)
    canonical_digits = integer_digits + fractional_digits if integer_digits else len(digits)
    return (canonical_digits, fractional_digits)


def _parse_amount(value: object) -> Decimal:
    try:
        amount = parse_exact_decimal(value)
    except ValueError:
        raise RetailPortfolioIntentError(
            _AMOUNT_INVALID,
            field="portfolio_amount",
        ) from None
    if amount <= 0:
        raise RetailPortfolioIntentError(_AMOUNT_INVALID, field="portfolio_amount")
    digits, fractional_digits = _canonical_precision(amount)
    if digits > RETAIL_AMOUNT_MAX_DIGITS or fractional_digits > RETAIL_AMOUNT_MAX_FRACTIONAL_DIGITS:
        raise RetailPortfolioIntentError(_AMOUNT_PRECISION, field="portfolio_amount")
    return Decimal(canonical_decimal(amount))


def _parse_weight(value: object) -> Decimal:
    try:
        weight = parse_exact_decimal(value)
    except ValueError:
        raise RetailPortfolioIntentError(_WEIGHT_INVALID, field="weight") from None
    if weight <= 0 or weight > 1:
        raise RetailPortfolioIntentError(_WEIGHT_INVALID, field="weight")
    digits, fractional_digits = _canonical_precision(weight)
    if digits > RETAIL_WEIGHT_MAX_DIGITS or fractional_digits > RETAIL_WEIGHT_MAX_FRACTIONAL_DIGITS:
        raise RetailPortfolioIntentError(_WEIGHT_PRECISION, field="weight")
    return Decimal(canonical_decimal(weight))


def _exact_context_traps() -> tuple[type[DecimalException], ...]:
    return (Inexact, Rounded, Overflow, Underflow, InvalidOperation)


@dataclass(frozen=True, slots=True, init=False)
class RetailWeightRow:
    """One immutable ticker/weight row before provider resolution."""

    entered_ticker: str
    lookup_ticker: str
    weight: Decimal

    def __init__(self, ticker: object, weight: object) -> None:
        if type(ticker) is not str or _TICKER_PATTERN.fullmatch(ticker) is None:
            raise RetailPortfolioIntentError(_TICKER_INVALID, field="ticker")
        parsed_weight = _parse_weight(weight)
        object.__setattr__(self, "entered_ticker", ticker)
        object.__setattr__(self, "lookup_ticker", ticker.upper())
        object.__setattr__(self, "weight", parsed_weight)


def _bounded_rows(value: object) -> tuple[object, ...]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Iterable):
        raise RetailPortfolioIntentError(_HOLDING_COUNT, field="holding_rows")
    rows = tuple(islice(iter(value), RETAIL_PORTFOLIO_MAX_HOLDINGS + 1))
    if not RETAIL_PORTFOLIO_MIN_HOLDINGS <= len(rows) <= RETAIL_PORTFOLIO_MAX_HOLDINGS:
        raise RetailPortfolioIntentError(_HOLDING_COUNT, field="holding_rows")
    return rows


def _source_payload(
    amount: Decimal,
    rows: tuple[RetailWeightRow, ...],
    allocations: tuple[Decimal, ...],
) -> dict[str, object]:
    return {
        "intent_schema_version": RETAIL_PORTFOLIO_SCHEMA_VERSION,
        "base_currency": RETAIL_PORTFOLIO_BASE_CURRENCY,
        "portfolio_amount": amount,
        "holding_rows": [
            {
                "entered_ticker": row.entered_ticker,
                "lookup_ticker": row.lookup_ticker,
                "weight": row.weight,
                "allocation_amount": allocation,
            }
            for row, allocation in zip(rows, allocations, strict=True)
        ],
    }


@dataclass(frozen=True, slots=True, init=False)
class RetailPortfolioIntent:
    """Validated immutable source intent; provider resolution is still required."""

    intent_schema_version: ClassVar[str] = RETAIL_PORTFOLIO_SCHEMA_VERSION
    base_currency: ClassVar[str] = RETAIL_PORTFOLIO_BASE_CURRENCY

    portfolio_amount: Decimal
    holding_rows: tuple[RetailWeightRow, ...]
    allocation_amounts: tuple[Decimal, ...]
    source_intent_id: str

    def __init__(
        self,
        portfolio_amount: object,
        holding_rows: object,
    ) -> None:
        amount = _parse_amount(portfolio_amount)
        candidate_rows = _bounded_rows(holding_rows)

        seen_lookup_tickers: set[str] = set()
        validated_rows: list[RetailWeightRow] = []
        for row_index, row in enumerate(candidate_rows):
            if not isinstance(row, RetailWeightRow) or type(row) is not RetailWeightRow:
                raise RetailPortfolioIntentError(
                    _ROW_INVALID,
                    field="row",
                    row_index=row_index,
                )
            if row.lookup_ticker in seen_lookup_tickers:
                raise RetailPortfolioIntentError(
                    _DUPLICATE_TICKER,
                    field="ticker",
                    row_index=row_index,
                )
            seen_lookup_tickers.add(row.lookup_ticker)
            validated_rows.append(row)
        rows = tuple(validated_rows)

        try:
            with localcontext() as context:
                context.prec = _EXACT_ARITHMETIC_PRECISION
                for signal in _exact_context_traps():
                    context.traps[signal] = True

                weight_total = Decimal(0)
                for row in rows:
                    weight_total = context.add(weight_total, row.weight)
                if weight_total != Decimal(1):
                    raise RetailPortfolioIntentError(_WEIGHT_TOTAL, field="holding_rows.weight")

                allocations = tuple(
                    Decimal(canonical_decimal(context.multiply(amount, row.weight))) for row in rows
                )
                allocation_total = Decimal(0)
                for allocation in allocations:
                    allocation_total = context.add(allocation_total, allocation)
        except RetailPortfolioIntentError:
            raise
        except DecimalException:  # pragma: no cover - bounded exact-arithmetic invariant
            raise RetailPortfolioIntentError(
                _ALLOCATION_INVALID,
                field="allocation_amount",
            ) from None

        if allocation_total != amount:  # pragma: no cover - exact distributive invariant
            raise RetailPortfolioIntentError(_ALLOCATION_INVALID, field="allocation_amount")

        payload = _source_payload(amount, rows, allocations)
        try:
            source_intent_id = canonical_sha256_id(payload)
        except ValueError:  # pragma: no cover - validated canonical-value invariant
            raise RetailPortfolioIntentError(
                _ALLOCATION_INVALID,
                field="source_intent_id",
            ) from None

        object.__setattr__(self, "portfolio_amount", amount)
        object.__setattr__(self, "holding_rows", rows)
        object.__setattr__(self, "allocation_amounts", allocations)
        object.__setattr__(self, "source_intent_id", source_intent_id)

    def canonical_payload(self) -> dict[str, object]:
        """Return a new canonical business preimage for this unresolved source intent."""

        return _source_payload(
            self.portfolio_amount,
            self.holding_rows,
            self.allocation_amounts,
        )
