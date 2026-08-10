"""Retail notional valuation and horizon-separated exact realizations."""

import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction
from typing import Final, Self, cast

from equity_risk_engine.acquisition.contracts import ProviderResolutionRecord
from equity_risk_engine.data.snapshots import (
    CorporateActionObservation,
    CorporateActionType,
    MarketPriceObservation,
    MarketSnapshot,
    RetailPortfolioSnapshot,
    SnapshotContractError,
)
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.market_time import USEquitiesCalendar
from equity_risk_engine.domain.portfolio_intent import RetailPortfolioIntent
from equity_risk_engine.domain.provenance import HistoryOrigin
from equity_risk_engine.domain.vocabulary import FailureCode, HistoricalMode, PortfolioMode

RETAIL_VALUATION_ORIGIN_POLICY_ID: Final = "RETAIL_VALUATION_ORIGIN_V1"
RETAIL_SCENARIO_VALUATION_POLICY_ID: Final = "RETAIL_FROZEN_ALLOCATION_SCENARIO_VALUATION_V1"
HPL_1D_POLICY_ID: Final = "STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D"
HPL_1D_LEDGER_ID: Final = "STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D_LEDGER_V1"
TOTAL_RETURN_10D_POLICY_ID: Final = "STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION"
TOTAL_RETURN_10D_LEDGER_ID: Final = (
    "STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION_LEDGER_V1"
)


class RetailValuationError(ValueError):
    """Stable fail-closed retail valuation or realization error."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> RetailValuationError:
    return RetailValuationError(FailureCode(code), field=field)


def _identifier(value: object, *, code: str, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error(code, field) from None


def _fraction(value: Decimal) -> Fraction:
    return Fraction(value)


def _fraction_float(value: Fraction, *, field: str) -> float:
    try:
        converted = float(value)
    except (OverflowError, ValueError):
        raise _error("VALUATION_NUMERICAL_INVALID", field) from None
    if not math.isfinite(converted):
        raise _error("VALUATION_NUMERICAL_INVALID", field)
    return converted


@dataclass(frozen=True, slots=True, init=False)
class ExactRational:
    """Canonical reduced rational used for exact synthetic-unit monetary lineage."""

    numerator: int
    denominator: int

    def __init__(self, numerator: object, denominator: object) -> None:
        if type(numerator) is not int or type(denominator) is not int or denominator == 0:
            raise _error("EXACT_RATIONAL_INVALID", "value")
        normalized = Fraction(numerator, denominator)
        object.__setattr__(self, "numerator", normalized.numerator)
        object.__setattr__(self, "denominator", normalized.denominator)

    @classmethod
    def from_fraction(cls, value: Fraction) -> Self:
        return cls(value.numerator, value.denominator)

    def as_fraction(self) -> Fraction:
        return Fraction(self.numerator, self.denominator)

    def to_float(self) -> float:
        return _fraction_float(self.as_fraction(), field="exact_rational")

    def canonical_payload(self) -> dict[str, int]:
        return {"denominator": self.denominator, "numerator": self.numerator}


def _validate_market_snapshot(value: object) -> MarketSnapshot:
    if type(value) is not MarketSnapshot:
        raise _error("VALUATION_MARKET_SNAPSHOT_INVALID", "market_snapshot")
    try:
        expected_id = canonical_sha256_id(value.canonical_payload())
        calendar = USEquitiesCalendar()
        calendar.require_session_close(
            value.market_data_cutoff.date(),
            value.market_data_cutoff,
        )
    except ValueError:
        raise _error("VALUATION_MARKET_SNAPSHOT_INVALID", "market_snapshot") from None
    if expected_id != value.market_snapshot_id:
        raise _error("VALUATION_MARKET_SNAPSHOT_ID_MISMATCH", "market_snapshot_id")
    vintage_map = {row.data_vintage_id: row for row in value.source_vintages}
    if len(vintage_map) != len(value.source_vintages) or any(
        row.history_origin is not value.provenance.history_origin for row in value.source_vintages
    ):
        raise _error("VALUATION_VINTAGE_INVALID", "source_vintages")
    cutoff = value.market_data_cutoff
    strict = value.provenance.historical_mode is HistoricalMode.STRICT_POINT_IN_TIME
    issued = value.provenance.forecast_issued_at
    price_keys: set[tuple[str, date]] = set()
    for row in value.price_observations:
        key = (row.security_id, row.trading_date)
        if key in price_keys:
            raise _error("VALUATION_PRICE_REVISION_CONFLICT", "price_observations")
        price_keys.add(key)
        if row.trading_date > cutoff.date():
            raise _error("VALUATION_FUTURE_DATA", "trading_date")
        vintage = vintage_map.get(row.data_vintage_id)
        if vintage is None or vintage.source != row.source:
            raise _error("VALUATION_VINTAGE_INVALID", "price_observations")
        if strict and row.available_at > issued:
            raise _error("VALUATION_FUTURE_DATA", "available_at")
    if strict and any(row.available_at > issued for row in value.source_vintages):
        raise _error("VALUATION_FUTURE_DATA", "source_vintages")

    action_ids: set[str] = set()
    action_source_revisions: set[str] = set()
    action_slots: set[tuple[str, datetime, int]] = set()
    for action in value.corporate_actions:
        if (
            action.corporate_action_id in action_ids
            or action.source_revision_id in action_source_revisions
        ):
            raise _error("CORPORATE_ACTION_REVISION_CONFLICT", "corporate_actions")
        action_ids.add(action.corporate_action_id)
        action_source_revisions.add(action.source_revision_id)
        slot = (
            action.security_id,
            action.effective_timestamp,
            action.sequence_number,
        )
        if slot in action_slots:
            raise _error("CORPORATE_ACTION_ORDER_AMBIGUOUS", "corporate_actions")
        action_slots.add(slot)
        if (
            action.effective_timestamp > cutoff
            or action.data_vintage_id not in vintage_map
            or (strict and action.available_at > issued)
        ):
            raise _error("VALUATION_FUTURE_DATA", "corporate_actions")
        try:
            action_session = calendar.session(action.effective_timestamp.date())
        except ValueError:
            raise _error("CORPORATE_ACTION_TIME_INVALID", "effective_timestamp") from None
        if action.effective_timestamp != action_session.open_at:
            raise _error("CORPORATE_ACTION_TIME_INVALID", "effective_timestamp")
    return value


def _price_map(
    snapshot: MarketSnapshot,
) -> dict[tuple[str, date], MarketPriceObservation]:
    return {(row.security_id, row.trading_date): row for row in snapshot.price_observations}


@dataclass(frozen=True, slots=True)
class RetailValuationOriginHolding:
    """One exact current notional allocation and its sealed raw/adjusted marks."""

    security_id: str
    user_ticker: str
    provider_resolution_id: str
    allocation_amount: Decimal
    weight: Decimal
    approved_current_mark: Decimal
    origin_adjusted_close: Decimal
    raw_source_revision_id: str
    data_vintage_id: str

    def canonical_payload(self) -> dict[str, object]:
        return {
            "allocation_amount": self.allocation_amount,
            "approved_current_mark": self.approved_current_mark,
            "data_vintage_id": self.data_vintage_id,
            "origin_adjusted_close": self.origin_adjusted_close,
            "provider_resolution_id": self.provider_resolution_id,
            "raw_source_revision_id": self.raw_source_revision_id,
            "security_id": self.security_id,
            "user_ticker": self.user_ticker,
            "weight": self.weight,
        }


@dataclass(frozen=True, slots=True, init=False)
class RetailValuationOrigin:
    """A retail portfolio snapshot bound to one exact sealed market-data origin."""

    portfolio_snapshot: RetailPortfolioSnapshot
    market_snapshot_id: str
    origin_date: date
    market_data_cutoff: datetime
    historical_mode: HistoricalMode
    history_origin: HistoryOrigin
    selection_policy_version: str
    price_source: str
    source_vintage_ids: tuple[str, ...]
    holdings: tuple[RetailValuationOriginHolding, ...]
    current_value: Decimal
    portfolio_mode: PortfolioMode
    valuation_origin_id: str

    def __init__(
        self,
        *,
        portfolio_snapshot: RetailPortfolioSnapshot,
        market_snapshot: MarketSnapshot,
        holdings: tuple[RetailValuationOriginHolding, ...],
    ) -> None:
        if (
            not holdings
            or tuple(row.security_id for row in holdings)
            != tuple(sorted(row.security_id for row in holdings))
            or tuple(row.security_id for row in holdings)
            != tuple(row.security_id for row in portfolio_snapshot.holdings)
        ):
            raise _error("VALUATION_ORIGIN_INVALID", "holdings")
        current_value = sum(
            (row.allocation_amount for row in holdings),
            Decimal(0),
        )
        expected_value = sum(
            (row.allocation_amount for row in portfolio_snapshot.holdings),
            Decimal(0),
        )
        if current_value != expected_value:
            raise _error("VALUATION_RECONCILIATION_FAILED", "current_value")
        object.__setattr__(self, "portfolio_snapshot", portfolio_snapshot)
        object.__setattr__(self, "market_snapshot_id", market_snapshot.market_snapshot_id)
        object.__setattr__(self, "origin_date", market_snapshot.market_data_cutoff.date())
        object.__setattr__(self, "market_data_cutoff", market_snapshot.market_data_cutoff)
        object.__setattr__(
            self,
            "historical_mode",
            market_snapshot.provenance.historical_mode,
        )
        object.__setattr__(
            self,
            "history_origin",
            market_snapshot.provenance.history_origin,
        )
        object.__setattr__(
            self,
            "selection_policy_version",
            market_snapshot.selection_policy_version,
        )
        price_sources = {row.provider_resolution.provider for row in portfolio_snapshot.holdings}
        if len(price_sources) != 1:
            raise _error("VALUATION_PROVIDER_MISMATCH", "resolution_records")
        price_source = next(iter(price_sources))
        if any(row.source != price_source for row in market_snapshot.source_vintages):
            raise _error("VALUATION_PROVIDER_MISMATCH", "source_vintages")
        object.__setattr__(self, "price_source", price_source)
        object.__setattr__(
            self,
            "source_vintage_ids",
            tuple(sorted(row.data_vintage_id for row in market_snapshot.source_vintages)),
        )
        object.__setattr__(self, "holdings", holdings)
        object.__setattr__(self, "current_value", current_value)
        object.__setattr__(
            self,
            "portfolio_mode",
            PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH,
        )
        object.__setattr__(
            self,
            "valuation_origin_id",
            canonical_sha256_id(self.canonical_payload()),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "current_value": self.current_value,
            "historical_mode": self.historical_mode.value,
            "history_origin": self.history_origin.value,
            "holdings": [row.canonical_payload() for row in self.holdings],
            "market_data_cutoff": self.market_data_cutoff,
            "market_snapshot_id": self.market_snapshot_id,
            "origin_date": self.origin_date,
            "policy_id": RETAIL_VALUATION_ORIGIN_POLICY_ID,
            "portfolio_mode": self.portfolio_mode.value,
            "portfolio_snapshot_id": self.portfolio_snapshot.portfolio_snapshot_id,
            "price_source": self.price_source,
            "selection_policy_version": self.selection_policy_version,
            "source_vintage_ids": list(self.source_vintage_ids),
        }


def build_retail_valuation_origin(
    intent: object,
    resolution_records: object,
    market_snapshot: object,
) -> RetailValuationOrigin:
    """Bind an accepted retail intent to the sole sealed raw marks at the cutoff."""

    if type(intent) is not RetailPortfolioIntent:
        raise _error("VALUATION_INTENT_INVALID", "intent")
    checked_market = _validate_market_snapshot(market_snapshot)
    if isinstance(resolution_records, (str, bytes, bytearray)) or not isinstance(
        resolution_records,
        Iterable,
    ):
        raise _error("VALUATION_RESOLUTION_INVALID", "resolution_records")
    resolutions = tuple(resolution_records)
    if not resolutions or any(type(row) is not ProviderResolutionRecord for row in resolutions):
        raise _error("VALUATION_RESOLUTION_INVALID", "resolution_records")
    price_map = _price_map(checked_market)
    cutoff_date = checked_market.market_data_cutoff.date()
    marks: dict[str, Decimal] = {}
    for untyped in resolutions:
        resolution = cast(ProviderResolutionRecord, untyped)
        price = price_map.get((resolution.security_id, cutoff_date))
        if price is None:
            raise _error("VALUATION_CURRENT_MARK_MISSING", "price_observations")
        if price.source != resolution.provider:
            raise _error("VALUATION_PROVIDER_MISMATCH", "price_observations")
        marks[resolution.security_id] = price.close
    try:
        portfolio_snapshot = RetailPortfolioSnapshot(intent, resolutions, marks)
    except SnapshotContractError as exc:
        raise RetailValuationError(exc.code, field=exc.field) from None
    origin_holdings: list[RetailValuationOriginHolding] = []
    for holding in portfolio_snapshot.holdings:
        price = price_map[(holding.security_id, cutoff_date)]
        if holding.approved_current_mark != price.close:
            raise _error("VALUATION_CURRENT_MARK_MISMATCH", "approved_current_mark")
        origin_holdings.append(
            RetailValuationOriginHolding(
                security_id=holding.security_id,
                user_ticker=holding.user_ticker,
                provider_resolution_id=holding.provider_resolution_id,
                allocation_amount=holding.allocation_amount,
                weight=holding.weight,
                approved_current_mark=holding.approved_current_mark,
                origin_adjusted_close=price.adjusted_close,
                raw_source_revision_id=price.source_revision_id,
                data_vintage_id=price.data_vintage_id,
            )
        )
    return RetailValuationOrigin(
        portfolio_snapshot=portfolio_snapshot,
        market_snapshot=checked_market,
        holdings=tuple(origin_holdings),
    )


@dataclass(frozen=True, slots=True, init=False)
class RetailScenarioVector:
    """One finite cumulative-return vector in explicit holding order."""

    scenario_id: str
    horizon_sessions: int
    ordered_security_ids: tuple[str, ...]
    cumulative_log_returns: tuple[float, ...]
    scenario_vector_id: str

    def __init__(
        self,
        *,
        scenario_id: object,
        horizon_sessions: object,
        ordered_security_ids: object,
        cumulative_log_returns: object,
    ) -> None:
        if type(horizon_sessions) is not int or horizon_sessions not in {1, 10}:
            raise _error("SCENARIO_HORIZON_INVALID", "horizon_sessions")
        if isinstance(ordered_security_ids, (str, bytes, bytearray)) or not isinstance(
            ordered_security_ids,
            Iterable,
        ):
            raise _error("SCENARIO_VECTOR_INVALID", "ordered_security_ids")
        securities = tuple(ordered_security_ids)
        if (
            not securities
            or any(type(row) is not str for row in securities)
            or len(set(securities)) != len(securities)
        ):
            raise _error("SCENARIO_VECTOR_INVALID", "ordered_security_ids")
        if isinstance(cumulative_log_returns, (str, bytes, bytearray)) or not isinstance(
            cumulative_log_returns,
            Iterable,
        ):
            raise _error("SCENARIO_VECTOR_INVALID", "cumulative_log_returns")
        returns = tuple(cumulative_log_returns)
        if len(returns) != len(securities) or any(
            type(row) is not float or not math.isfinite(row) for row in returns
        ):
            raise _error("SCENARIO_RETURN_INVALID", "cumulative_log_returns")
        object.__setattr__(
            self,
            "scenario_id",
            _identifier(scenario_id, code="SCENARIO_VECTOR_INVALID", field="scenario_id"),
        )
        object.__setattr__(self, "horizon_sessions", horizon_sessions)
        object.__setattr__(self, "ordered_security_ids", securities)
        object.__setattr__(self, "cumulative_log_returns", cast(tuple[float, ...], returns))
        object.__setattr__(
            self,
            "scenario_vector_id",
            canonical_sha256_id(self.canonical_payload()),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "cumulative_log_returns": list(self.cumulative_log_returns),
            "horizon_sessions": self.horizon_sessions,
            "ordered_security_ids": list(self.ordered_security_ids),
            "scenario_id": self.scenario_id,
            "vector_policy_id": "RETAIL_SCENARIO_VECTOR_V1",
        }


@dataclass(frozen=True, slots=True)
class RetailScenarioHoldingValue:
    security_id: str
    allocation_amount: Decimal
    cumulative_log_return: float
    price_relative: float
    scenario_value: float
    scenario_pnl: float

    def canonical_payload(self) -> dict[str, object]:
        return {
            "allocation_amount": self.allocation_amount,
            "cumulative_log_return": self.cumulative_log_return,
            "price_relative": self.price_relative,
            "scenario_pnl": self.scenario_pnl,
            "scenario_value": self.scenario_value,
            "security_id": self.security_id,
        }


@dataclass(frozen=True, slots=True, init=False)
class RetailScenarioValuation:
    valuation_origin_id: str
    scenario_vector_id: str
    scenario_id: str
    horizon_sessions: int
    initial_value: float
    scenario_value: float
    scenario_pnl: float
    scenario_loss: float
    holdings: tuple[RetailScenarioHoldingValue, ...]
    scenario_valuation_id: str

    def __init__(
        self,
        *,
        origin: RetailValuationOrigin,
        vector: RetailScenarioVector,
        holdings: tuple[RetailScenarioHoldingValue, ...],
        initial_value: float,
        scenario_value: float,
    ) -> None:
        pnl = scenario_value - initial_value
        loss = -pnl
        if (
            not all(math.isfinite(row) for row in (initial_value, scenario_value, pnl, loss))
            or initial_value <= 0
            or scenario_value < 0
            or loss > initial_value
        ):
            raise _error("SCENARIO_VALUATION_RECONCILIATION_FAILED", "values")
        object.__setattr__(self, "valuation_origin_id", origin.valuation_origin_id)
        object.__setattr__(self, "scenario_vector_id", vector.scenario_vector_id)
        object.__setattr__(self, "scenario_id", vector.scenario_id)
        object.__setattr__(self, "horizon_sessions", vector.horizon_sessions)
        object.__setattr__(self, "initial_value", initial_value)
        object.__setattr__(self, "scenario_value", scenario_value)
        object.__setattr__(self, "scenario_pnl", pnl)
        object.__setattr__(self, "scenario_loss", loss)
        object.__setattr__(self, "holdings", holdings)
        object.__setattr__(
            self,
            "scenario_valuation_id",
            canonical_sha256_id(self.canonical_payload()),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "holdings": [row.canonical_payload() for row in self.holdings],
            "horizon_sessions": self.horizon_sessions,
            "initial_value": self.initial_value,
            "policy_id": RETAIL_SCENARIO_VALUATION_POLICY_ID,
            "scenario_id": self.scenario_id,
            "scenario_loss": self.scenario_loss,
            "scenario_pnl": self.scenario_pnl,
            "scenario_value": self.scenario_value,
            "scenario_vector_id": self.scenario_vector_id,
            "valuation_origin_id": self.valuation_origin_id,
        }


def value_retail_scenario(
    origin: object,
    vector: object,
) -> RetailScenarioValuation:
    """Apply one cumulative-return vector to frozen notional allocation dollars."""

    if type(origin) is not RetailValuationOrigin or type(vector) is not RetailScenarioVector:
        raise _error("SCENARIO_VALUATION_INPUT_INVALID", "origin_vector")
    securities = tuple(row.security_id for row in origin.holdings)
    if vector.ordered_security_ids != securities:
        raise _error("SCENARIO_FACTOR_ORDER_MISMATCH", "ordered_security_ids")
    holdings: list[RetailScenarioHoldingValue] = []
    scenario_values: list[float] = []
    for origin_holding, log_return in zip(
        origin.holdings,
        vector.cumulative_log_returns,
        strict=True,
    ):
        allocation = float(origin_holding.allocation_amount)
        if not math.isfinite(allocation) or allocation <= 0:
            raise _error("SCENARIO_ALLOCATION_INVALID", "allocation_amount")
        try:
            relative = math.exp(log_return)
        except OverflowError:
            raise _error("SCENARIO_PRICE_RELATIVE_INVALID", "cumulative_log_return") from None
        if not math.isfinite(relative) or relative <= 0:
            raise _error("SCENARIO_PRICE_RELATIVE_INVALID", "cumulative_log_return")
        value = allocation * relative
        pnl = value - allocation
        if not math.isfinite(value) or not math.isfinite(pnl) or value < 0:
            raise _error("SCENARIO_PRICE_RELATIVE_INVALID", "holding_value")
        holdings.append(
            RetailScenarioHoldingValue(
                security_id=origin_holding.security_id,
                allocation_amount=origin_holding.allocation_amount,
                cumulative_log_return=log_return,
                price_relative=relative,
                scenario_value=value,
                scenario_pnl=pnl,
            )
        )
        scenario_values.append(value)
    initial_value = float(origin.current_value)
    scenario_value = math.fsum(scenario_values)
    return RetailScenarioValuation(
        origin=origin,
        vector=vector,
        holdings=tuple(holdings),
        initial_value=initial_value,
        scenario_value=scenario_value,
    )


def _required_price_grid(
    origin: RetailValuationOrigin,
    snapshot: MarketSnapshot,
    *,
    horizon_sessions: int,
) -> tuple[tuple[date, ...], dict[tuple[str, date], MarketPriceObservation]]:
    if snapshot.selection_policy_version != origin.selection_policy_version:
        raise _error("REALIZATION_SELECTION_POLICY_MISMATCH", "selection_policy_version")
    if (
        snapshot.provenance.historical_mode is not origin.historical_mode
        or snapshot.provenance.history_origin is not origin.history_origin
    ):
        raise _error("REALIZATION_HISTORY_MISMATCH", "provenance")
    if any(row.source != origin.price_source for row in snapshot.source_vintages):
        raise _error("REALIZATION_PROVIDER_MISMATCH", "source_vintages")
    calendar = USEquitiesCalendar()
    target = calendar.session(origin.origin_date)
    for _ in range(horizon_sessions):
        target = calendar.next_session(target.session_date)
    if (
        snapshot.market_data_cutoff.date() != target.session_date
        or snapshot.market_data_cutoff != target.close_at
    ):
        raise _error("REALIZATION_HORIZON_INVALID", "market_data_cutoff")
    sessions = tuple(
        row.session_date
        for row in calendar.sessions_in_range(origin.origin_date, target.session_date)
    )
    if len(sessions) != horizon_sessions + 1:
        raise _error("REALIZATION_HORIZON_INVALID", "session_grid")
    price_map = _price_map(snapshot)
    for holding in origin.holdings:
        for trading_date in sessions:
            observation = price_map.get((holding.security_id, trading_date))
            if observation is None:
                raise _error("REALIZATION_PRICE_GRID_INCOMPLETE", "price_observations")
            if observation.source != origin.price_source:
                raise _error("REALIZATION_PROVIDER_MISMATCH", "price_observations")
        source = price_map[(holding.security_id, origin.origin_date)]
        if (
            source.close != holding.approved_current_mark
            or source.adjusted_close != holding.origin_adjusted_close
            or source.source_revision_id != holding.raw_source_revision_id
        ):
            raise _error("ORIGIN_MARK_RECONCILIATION_FAILED", "origin_price")
    return sessions, price_map


def _eligible_actions(
    origin: RetailValuationOrigin,
    snapshot: MarketSnapshot,
) -> dict[str, tuple[CorporateActionObservation, ...]]:
    security_ids = {row.security_id for row in origin.holdings}
    output: dict[str, list[CorporateActionObservation]] = {
        security_id: [] for security_id in security_ids
    }
    for action in snapshot.corporate_actions:
        if (
            action.security_id in security_ids
            and origin.market_data_cutoff
            < action.effective_timestamp
            <= snapshot.market_data_cutoff
        ):
            output[action.security_id].append(action)
    return {
        security_id: tuple(
            sorted(
                rows,
                key=lambda row: (
                    row.effective_timestamp,
                    row.sequence_number,
                    row.corporate_action_id,
                ),
            )
        )
        for security_id, rows in output.items()
    }


@dataclass(frozen=True, slots=True)
class StaticTargetWeightHplHolding:
    security_id: str
    allocation_amount: Decimal
    origin_raw_close: Decimal
    terminal_raw_close: Decimal
    synthetic_units: ExactRational
    terminal_units: ExactRational
    dividend_cash: ExactRational
    ending_value: ExactRational
    pnl: ExactRational
    action_ids: tuple[str, ...]
    action_source_revision_ids: tuple[str, ...]

    def canonical_payload(self) -> dict[str, object]:
        return {
            "action_ids": list(self.action_ids),
            "action_source_revision_ids": list(self.action_source_revision_ids),
            "allocation_amount": self.allocation_amount,
            "dividend_cash": self.dividend_cash.canonical_payload(),
            "ending_value": self.ending_value.canonical_payload(),
            "origin_raw_close": self.origin_raw_close,
            "pnl": self.pnl.canonical_payload(),
            "security_id": self.security_id,
            "synthetic_units": self.synthetic_units.canonical_payload(),
            "terminal_raw_close": self.terminal_raw_close,
            "terminal_units": self.terminal_units.canonical_payload(),
        }


@dataclass(frozen=True, slots=True, init=False)
class StaticTargetWeightHpl1D:
    realization_policy_id: str
    ledger_id: str
    horizon_sessions: int
    valuation_origin_id: str
    realization_market_snapshot_id: str
    origin_date: date
    terminal_date: date
    holdings: tuple[StaticTargetWeightHplHolding, ...]
    total_pnl: ExactRational
    scoring_pnl: float
    realization_id: str

    def __init__(
        self,
        *,
        origin: RetailValuationOrigin,
        realization_snapshot: MarketSnapshot,
        terminal_date: date,
        holdings: tuple[StaticTargetWeightHplHolding, ...],
        total_pnl: Fraction,
    ) -> None:
        initial = _fraction(origin.current_value)
        if total_pnl < -initial:
            raise _error("REALIZATION_LOSS_BOUND_FAILED", "total_pnl")
        object.__setattr__(self, "realization_policy_id", HPL_1D_POLICY_ID)
        object.__setattr__(self, "ledger_id", HPL_1D_LEDGER_ID)
        object.__setattr__(self, "horizon_sessions", 1)
        object.__setattr__(self, "valuation_origin_id", origin.valuation_origin_id)
        object.__setattr__(
            self,
            "realization_market_snapshot_id",
            realization_snapshot.market_snapshot_id,
        )
        object.__setattr__(self, "origin_date", origin.origin_date)
        object.__setattr__(self, "terminal_date", terminal_date)
        object.__setattr__(self, "holdings", holdings)
        object.__setattr__(self, "total_pnl", ExactRational.from_fraction(total_pnl))
        object.__setattr__(
            self,
            "scoring_pnl",
            _fraction_float(total_pnl, field="scoring_pnl"),
        )
        object.__setattr__(
            self,
            "realization_id",
            canonical_sha256_id(self.canonical_payload()),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "holdings": [row.canonical_payload() for row in self.holdings],
            "horizon_sessions": self.horizon_sessions,
            "ledger_id": self.ledger_id,
            "origin_date": self.origin_date,
            "realization_market_snapshot_id": self.realization_market_snapshot_id,
            "realization_policy_id": self.realization_policy_id,
            "scoring_pnl": self.scoring_pnl,
            "terminal_date": self.terminal_date,
            "total_pnl": self.total_pnl.canonical_payload(),
            "valuation_origin_id": self.valuation_origin_id,
        }


def realize_static_target_weight_hpl_1d(
    origin: object,
    realization_snapshot: object,
) -> StaticTargetWeightHpl1D:
    """Reconstruct exact one-session raw-close/action HPL under D025."""

    if type(origin) is not RetailValuationOrigin:
        raise _error("REALIZATION_ORIGIN_INVALID", "origin")
    snapshot = _validate_market_snapshot(realization_snapshot)
    sessions, prices = _required_price_grid(origin, snapshot, horizon_sessions=1)
    actions = _eligible_actions(origin, snapshot)
    holdings: list[StaticTargetWeightHplHolding] = []
    total = Fraction(0)
    terminal_date = sessions[-1]
    for origin_holding in origin.holdings:
        terminal_price = prices[(origin_holding.security_id, terminal_date)]
        allocation = _fraction(origin_holding.allocation_amount)
        starting_units = allocation / _fraction(origin_holding.approved_current_mark)
        units = starting_units
        dividend_cash = Fraction(0)
        holding_actions = actions[origin_holding.security_id]
        for action in holding_actions:
            if action.action_type is CorporateActionType.SPLIT:
                if action.split_ratio is None:
                    raise _error("CORPORATE_ACTION_TERMS_INVALID", "split_ratio")
                units *= _fraction(action.split_ratio)
            else:
                if action.cash_dividend_per_post_action_share is None:
                    raise _error("CORPORATE_ACTION_TERMS_INVALID", "cash_dividend")
                dividend_cash += units * _fraction(action.cash_dividend_per_post_action_share)
        ending_value = units * _fraction(terminal_price.close) + dividend_cash
        pnl = ending_value - allocation
        total += pnl
        holdings.append(
            StaticTargetWeightHplHolding(
                security_id=origin_holding.security_id,
                allocation_amount=origin_holding.allocation_amount,
                origin_raw_close=origin_holding.approved_current_mark,
                terminal_raw_close=terminal_price.close,
                synthetic_units=ExactRational.from_fraction(starting_units),
                terminal_units=ExactRational.from_fraction(units),
                dividend_cash=ExactRational.from_fraction(dividend_cash),
                ending_value=ExactRational.from_fraction(ending_value),
                pnl=ExactRational.from_fraction(pnl),
                action_ids=tuple(row.corporate_action_id for row in holding_actions),
                action_source_revision_ids=tuple(row.source_revision_id for row in holding_actions),
            )
        )
    return StaticTargetWeightHpl1D(
        origin=origin,
        realization_snapshot=snapshot,
        terminal_date=terminal_date,
        holdings=tuple(holdings),
        total_pnl=total,
    )


@dataclass(frozen=True, slots=True)
class StaticTargetWeightTotalReturnHolding:
    security_id: str
    allocation_amount: Decimal
    origin_adjusted_close: Decimal
    terminal_adjusted_close: Decimal
    gross_relative: ExactRational
    pnl: ExactRational

    def canonical_payload(self) -> dict[str, object]:
        return {
            "allocation_amount": self.allocation_amount,
            "gross_relative": self.gross_relative.canonical_payload(),
            "origin_adjusted_close": self.origin_adjusted_close,
            "pnl": self.pnl.canonical_payload(),
            "security_id": self.security_id,
            "terminal_adjusted_close": self.terminal_adjusted_close,
        }


@dataclass(frozen=True, slots=True, init=False)
class StaticTargetWeightTotalReturn10D:
    realization_policy_id: str
    ledger_id: str
    horizon_sessions: int
    valuation_origin_id: str
    realization_market_snapshot_id: str
    origin_date: date
    terminal_date: date
    holdings: tuple[StaticTargetWeightTotalReturnHolding, ...]
    total_pnl: ExactRational
    scoring_pnl: float
    realization_id: str

    def __init__(
        self,
        *,
        origin: RetailValuationOrigin,
        realization_snapshot: MarketSnapshot,
        terminal_date: date,
        holdings: tuple[StaticTargetWeightTotalReturnHolding, ...],
        total_pnl: Fraction,
    ) -> None:
        initial = _fraction(origin.current_value)
        if total_pnl < -initial:
            raise _error("REALIZATION_LOSS_BOUND_FAILED", "total_pnl")
        object.__setattr__(self, "realization_policy_id", TOTAL_RETURN_10D_POLICY_ID)
        object.__setattr__(self, "ledger_id", TOTAL_RETURN_10D_LEDGER_ID)
        object.__setattr__(self, "horizon_sessions", 10)
        object.__setattr__(self, "valuation_origin_id", origin.valuation_origin_id)
        object.__setattr__(
            self,
            "realization_market_snapshot_id",
            realization_snapshot.market_snapshot_id,
        )
        object.__setattr__(self, "origin_date", origin.origin_date)
        object.__setattr__(self, "terminal_date", terminal_date)
        object.__setattr__(self, "holdings", holdings)
        object.__setattr__(self, "total_pnl", ExactRational.from_fraction(total_pnl))
        object.__setattr__(
            self,
            "scoring_pnl",
            _fraction_float(total_pnl, field="scoring_pnl"),
        )
        object.__setattr__(
            self,
            "realization_id",
            canonical_sha256_id(self.canonical_payload()),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "distribution_policy": "PROVIDER_DEFINED_WITHIN_SECURITY_REINVESTMENT",
            "holdings": [row.canonical_payload() for row in self.holdings],
            "horizon_sessions": self.horizon_sessions,
            "ledger_id": self.ledger_id,
            "origin_date": self.origin_date,
            "realization_market_snapshot_id": self.realization_market_snapshot_id,
            "realization_policy_id": self.realization_policy_id,
            "scoring_pnl": self.scoring_pnl,
            "terminal_date": self.terminal_date,
            "total_pnl": self.total_pnl.canonical_payload(),
            "valuation_origin_id": self.valuation_origin_id,
        }


def realize_static_target_weight_total_return_10d(
    origin: object,
    realization_snapshot: object,
) -> StaticTargetWeightTotalReturn10D:
    """Apply exact provider adjusted-close gross relatives to frozen allocations."""

    if type(origin) is not RetailValuationOrigin:
        raise _error("REALIZATION_ORIGIN_INVALID", "origin")
    snapshot = _validate_market_snapshot(realization_snapshot)
    sessions, prices = _required_price_grid(origin, snapshot, horizon_sessions=10)
    terminal_date = sessions[-1]
    holdings: list[StaticTargetWeightTotalReturnHolding] = []
    total = Fraction(0)
    for origin_holding in origin.holdings:
        terminal = prices[(origin_holding.security_id, terminal_date)]
        gross_relative = _fraction(terminal.adjusted_close) / _fraction(
            origin_holding.origin_adjusted_close
        )
        pnl = _fraction(origin_holding.allocation_amount) * (gross_relative - 1)
        total += pnl
        holdings.append(
            StaticTargetWeightTotalReturnHolding(
                security_id=origin_holding.security_id,
                allocation_amount=origin_holding.allocation_amount,
                origin_adjusted_close=origin_holding.origin_adjusted_close,
                terminal_adjusted_close=terminal.adjusted_close,
                gross_relative=ExactRational.from_fraction(gross_relative),
                pnl=ExactRational.from_fraction(pnl),
            )
        )
    return StaticTargetWeightTotalReturn10D(
        origin=origin,
        realization_snapshot=snapshot,
        terminal_date=terminal_date,
        holdings=tuple(holdings),
        total_pnl=total,
    )


__all__ = [
    "HPL_1D_LEDGER_ID",
    "HPL_1D_POLICY_ID",
    "RETAIL_SCENARIO_VALUATION_POLICY_ID",
    "RETAIL_VALUATION_ORIGIN_POLICY_ID",
    "TOTAL_RETURN_10D_LEDGER_ID",
    "TOTAL_RETURN_10D_POLICY_ID",
    "ExactRational",
    "RetailScenarioHoldingValue",
    "RetailScenarioValuation",
    "RetailScenarioVector",
    "RetailValuationError",
    "RetailValuationOrigin",
    "RetailValuationOriginHolding",
    "StaticTargetWeightHpl1D",
    "StaticTargetWeightHplHolding",
    "StaticTargetWeightTotalReturn10D",
    "StaticTargetWeightTotalReturnHolding",
    "build_retail_valuation_origin",
    "realize_static_target_weight_hpl_1d",
    "realize_static_target_weight_total_return_10d",
    "value_retail_scenario",
]
