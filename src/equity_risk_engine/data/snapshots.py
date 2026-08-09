"""Canonical internal portfolio and market snapshot contracts."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Final, Self, cast

from equity_risk_engine.acquisition.contracts import (
    AcquisitionContractError,
    ProviderResolutionRecord,
    require_supported_resolution_record,
)
from equity_risk_engine.domain.canonical import canonical_order, canonical_sha256_id
from equity_risk_engine.domain.decimal_values import canonical_decimal, parse_exact_decimal
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_VERSION,
    USEquitiesCalendar,
    to_utc_instant,
)
from equity_risk_engine.domain.portfolio_intent import RetailPortfolioIntent
from equity_risk_engine.domain.provenance import HistoryOrigin, HistoryProvenance
from equity_risk_engine.domain.quantity_portfolio import QuantityPortfolioSource
from equity_risk_engine.domain.vocabulary import FailureCode, HistoricalMode, PortfolioMode

QUANTITY_SNAPSHOT_SCHEMA_VERSION: Final = "QUANTITY_PORTFOLIO_SNAPSHOT_V1"
RETAIL_SNAPSHOT_SCHEMA_VERSION: Final = "RETAIL_PORTFOLIO_SNAPSHOT_V1"
MARKET_SNAPSHOT_SCHEMA_VERSION: Final = "MARKET_SNAPSHOT_WITH_HISTORY_ORIGIN_V1"
RETAIL_VALUATION_POLICY_ID: Final = "RETAIL_NOTIONAL_TOTAL_RETURN_V1"

_DIGEST_PATTERN: Final[re.Pattern[str]] = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)


class SnapshotContractError(ValueError):
    """Stable internal snapshot construction or compatibility failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> SnapshotContractError:
    return SnapshotContractError(FailureCode(code), field=field)


def _identifier(value: object, *, code: str, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error(code, field) from None


def _digest(value: object, *, code: str, field: str) -> str:
    if type(value) is not str or _DIGEST_PATTERN.fullmatch(value) is None:
        raise _error(code, field)
    return value


def _instant(value: object, *, code: str, field: str) -> datetime:
    try:
        return to_utc_instant(value)
    except ValueError:
        raise _error(code, field) from None


def _date(value: object, *, code: str, field: str) -> date:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise _error(code, field)
    return value


def _decimal(value: object, *, code: str, field: str, positive: bool) -> Decimal:
    try:
        parsed = parse_exact_decimal(value)
    except ValueError:
        raise _error(code, field) from None
    if positive and parsed <= 0:
        raise _error(code, field)
    return Decimal(canonical_decimal(parsed))


def _typed_rows(
    value: object,
    row_type: type[object],
    *,
    code: str,
    field: str,
) -> tuple[object, ...]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Iterable):
        raise _error(code, field)
    rows = tuple(value)
    if any(type(row) is not row_type for row in rows):
        raise _error(code, field)
    return rows


@dataclass(frozen=True, slots=True, init=False)
class QuantityPortfolioSnapshot:
    """Content-addressed canonical snapshot of one validated quantity source."""

    source: QuantityPortfolioSource
    portfolio_snapshot_id: str

    def __init__(self, source: object) -> None:
        if type(source) is not QuantityPortfolioSource:
            raise _error("QUANTITY_SNAPSHOT_SOURCE_INVALID", "source")
        object.__setattr__(self, "source", source)
        object.__setattr__(
            self,
            "portfolio_snapshot_id",
            canonical_sha256_id(self.canonical_payload()),
        )

    def canonical_payload(self) -> dict[str, object]:
        positions = canonical_order(self.source.positions, key=lambda row: row.security_id)
        return {
            "as_of_timestamp": self.source.as_of_timestamp,
            "base_currency": self.source.base_currency,
            "cash_balance": self.source.cash_balance,
            "portfolio_id": self.source.portfolio_id,
            "positions": [
                {
                    "as_of_timestamp": row.as_of_timestamp,
                    "country": row.country,
                    "currency": row.currency,
                    "instrument_type": row.instrument_type.value,
                    "portfolio_id": row.portfolio_id,
                    "price": row.price,
                    "quantity": row.quantity,
                    "sector": row.sector,
                    "security_id": row.security_id,
                    "ticker": row.ticker,
                }
                for row in positions
            ],
            "schema_version": QUANTITY_SNAPSHOT_SCHEMA_VERSION,
            "snapshot_source": self.source.snapshot_source,
        }


def _resolution_payload(record: ProviderResolutionRecord) -> dict[str, object]:
    return {
        "active": record.active,
        "currency": record.currency,
        "effective_from": record.effective_from,
        "effective_to": record.effective_to,
        "exchange": record.exchange,
        "finding_codes": [str(code) for code in record.finding_codes],
        "instrument_type": record.instrument_type.value,
        "lookup_ticker": record.lookup_ticker,
        "provider": record.provider,
        "provider_policy_id": record.provider_policy_id,
        "provider_resolution_id": record.provider_resolution_id,
        "provider_symbol": record.provider_symbol,
        "resolution_policy_version": record.resolution_policy_version,
        "response_digest": record.response_digest,
        "retrieval_instant": record.retrieval_instant,
        "security_id": record.security_id,
        "security_name": record.security_name,
        "source_intent_id": record.source_intent_id,
        "stable_provider_identifier": record.stable_provider_identifier,
        "user_ticker": record.user_ticker,
    }


@dataclass(frozen=True, slots=True)
class RetailPortfolioHolding:
    """One deeply immutable resolved target-weight holding."""

    allocation_amount: Decimal
    approved_current_mark: Decimal
    provider_resolution: ProviderResolutionRecord
    security_id: str
    user_ticker: str
    weight: Decimal

    @property
    def provider_resolution_id(self) -> str:
        return self.provider_resolution.provider_resolution_id

    def canonical_payload(self) -> dict[str, object]:
        return {
            "allocation_amount": self.allocation_amount,
            "approved_current_mark": self.approved_current_mark,
            "provider_resolution": _resolution_payload(self.provider_resolution),
            "provider_resolution_id": self.provider_resolution_id,
            "security_id": self.security_id,
            "user_ticker": self.user_ticker,
            "weight": self.weight,
        }


@dataclass(frozen=True, slots=True, init=False)
class RetailPortfolioSnapshot:
    """Resolved notional retail snapshot with exact marks and no claimed shares."""

    source_intent_id: str
    portfolio_snapshot_id: str
    holdings: tuple[RetailPortfolioHolding, ...]

    def __init__(
        self,
        intent: object,
        resolution_records: object,
        approved_marks: object,
    ) -> None:
        if type(intent) is not RetailPortfolioIntent:
            raise _error("RETAIL_SNAPSHOT_INTENT_INVALID", "intent")
        raw_records = cast(
            tuple[ProviderResolutionRecord, ...],
            _typed_rows(
                resolution_records,
                ProviderResolutionRecord,
                code="RETAIL_SNAPSHOT_RESOLUTION_INVALID",
                field="resolution_records",
            ),
        )
        try:
            records = tuple(require_supported_resolution_record(record) for record in raw_records)
        except AcquisitionContractError:
            raise _error("RETAIL_SNAPSHOT_RESOLUTION_INVALID", "resolution_records") from None
        if len(records) != len(intent.holding_rows):
            raise _error("RETAIL_SNAPSHOT_RESOLUTION_MISMATCH", "resolution_records")
        if not isinstance(approved_marks, Mapping):
            raise _error("RETAIL_SNAPSHOT_MARK_MISMATCH", "approved_marks")
        raw_marks = cast(Mapping[object, object], approved_marks)
        marks: dict[str, Decimal] = {}
        for key, value in raw_marks.items():
            security_id = _identifier(
                key,
                code="RETAIL_SNAPSHOT_MARK_MISMATCH",
                field="approved_marks.security_id",
            )
            if security_id in marks:
                raise _error("RETAIL_SNAPSHOT_MARK_MISMATCH", "approved_marks")
            marks[security_id] = _decimal(
                value,
                code="RETAIL_SNAPSHOT_MARK_MISMATCH",
                field="approved_marks.value",
                positive=True,
            )

        by_source: dict[tuple[str, str], ProviderResolutionRecord] = {}
        for record in records:
            key = (record.user_ticker, record.lookup_ticker)
            if key in by_source or record.source_intent_id != intent.source_intent_id:
                raise _error("RETAIL_SNAPSHOT_RESOLUTION_MISMATCH", "resolution_records")
            by_source[key] = record
        holdings: list[RetailPortfolioHolding] = []
        seen_security_ids: set[str] = set()
        policy_pairs: set[tuple[str, str, str]] = set()
        for row, allocation in zip(intent.holding_rows, intent.allocation_amounts, strict=True):
            matched_record = by_source.get((row.entered_ticker, row.lookup_ticker))
            if matched_record is None:
                raise _error("RETAIL_SNAPSHOT_RESOLUTION_MISMATCH", "resolution_records")
            if matched_record.security_id in seen_security_ids:
                raise _error("RETAIL_SNAPSHOT_DUPLICATE_SECURITY", "resolution_records")
            seen_security_ids.add(matched_record.security_id)
            policy_pairs.add(
                (
                    matched_record.provider,
                    matched_record.provider_policy_id,
                    matched_record.resolution_policy_version,
                )
            )
            if matched_record.security_id not in marks:
                raise _error("RETAIL_SNAPSHOT_MARK_MISMATCH", "approved_marks")
            holdings.append(
                RetailPortfolioHolding(
                    allocation_amount=allocation,
                    approved_current_mark=marks[matched_record.security_id],
                    provider_resolution=matched_record,
                    security_id=matched_record.security_id,
                    user_ticker=row.entered_ticker,
                    weight=row.weight,
                )
            )
        if set(marks) != seen_security_ids:
            raise _error("RETAIL_SNAPSHOT_MARK_MISMATCH", "approved_marks")
        if len(policy_pairs) != 1:
            raise _error("RETAIL_SNAPSHOT_PROVIDER_MIXED", "resolution_records")
        ordered = canonical_order(holdings, key=lambda row: row.security_id)
        object.__setattr__(self, "source_intent_id", intent.source_intent_id)
        object.__setattr__(self, "holdings", ordered)
        object.__setattr__(
            self, "portfolio_snapshot_id", canonical_sha256_id(self.canonical_payload())
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "base_currency": "USD",
            "holdings": [holding.canonical_payload() for holding in self.holdings],
            "portfolio_amount": sum(
                (holding.allocation_amount for holding in self.holdings),
                Decimal(0),
            ),
            "portfolio_mode": PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH.value,
            "schema_version": RETAIL_SNAPSHOT_SCHEMA_VERSION,
            "source_intent_id": self.source_intent_id,
            "valuation_policy_id": RETAIL_VALUATION_POLICY_ID,
        }


class CorporateActionType(StrEnum):
    """Release 1 corporate action types."""

    SPLIT = "SPLIT"
    CASH_DIVIDEND = "CASH_DIVIDEND"


@dataclass(frozen=True, slots=True, init=False)
class MarketPriceObservation:
    """One exact selected market-price revision."""

    security_id: str
    trading_date: date
    close: Decimal
    adjusted_close: Decimal
    currency: str
    source: str
    ingestion_timestamp: datetime
    available_at: datetime
    data_vintage_id: str
    source_revision_id: str

    def __init__(
        self,
        *,
        security_id: object,
        trading_date: object,
        close: object,
        adjusted_close: object,
        currency: object,
        source: object,
        ingestion_timestamp: object,
        available_at: object,
        data_vintage_id: object,
        source_revision_id: object,
    ) -> None:
        checked_date = _date(trading_date, code="MARKET_PRICE_DATE_INVALID", field="trading_date")
        try:
            if not USEquitiesCalendar().is_session(checked_date):
                raise _error("MARKET_PRICE_DATE_INVALID", "trading_date")
        except ValueError:
            raise _error("MARKET_PRICE_DATE_INVALID", "trading_date") from None
        if type(currency) is not str or currency != "USD":
            raise _error("MARKET_PRICE_CURRENCY_UNSUPPORTED", "currency")
        object.__setattr__(
            self,
            "security_id",
            _identifier(security_id, code="MARKET_PRICE_INVALID", field="security_id"),
        )
        object.__setattr__(self, "trading_date", checked_date)
        object.__setattr__(
            self,
            "close",
            _decimal(close, code="MARKET_PRICE_INVALID", field="close", positive=True),
        )
        object.__setattr__(
            self,
            "adjusted_close",
            _decimal(
                adjusted_close,
                code="MARKET_PRICE_INVALID",
                field="adjusted_close",
                positive=True,
            ),
        )
        object.__setattr__(self, "currency", currency)
        object.__setattr__(
            self,
            "source",
            _identifier(source, code="MARKET_PRICE_INVALID", field="source"),
        )
        object.__setattr__(
            self,
            "ingestion_timestamp",
            _instant(
                ingestion_timestamp,
                code="MARKET_PRICE_INVALID",
                field="ingestion_timestamp",
            ),
        )
        object.__setattr__(
            self,
            "available_at",
            _instant(available_at, code="MARKET_PRICE_INVALID", field="available_at"),
        )
        object.__setattr__(
            self,
            "data_vintage_id",
            _identifier(data_vintage_id, code="MARKET_PRICE_INVALID", field="data_vintage_id"),
        )
        object.__setattr__(
            self,
            "source_revision_id",
            _identifier(
                source_revision_id,
                code="MARKET_PRICE_INVALID",
                field="source_revision_id",
            ),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "adjusted_close": self.adjusted_close,
            "available_at": self.available_at,
            "close": self.close,
            "currency": self.currency,
            "data_vintage_id": self.data_vintage_id,
            "security_id": self.security_id,
            "source": self.source,
            "source_revision_id": self.source_revision_id,
            "trading_date": self.trading_date,
        }


@dataclass(frozen=True, slots=True, init=False)
class CorporateActionObservation:
    """One exact selected corporate-action revision."""

    corporate_action_id: str
    security_id: str
    effective_timestamp: datetime
    sequence_number: int
    action_type: CorporateActionType
    split_ratio: Decimal | None
    cash_dividend_per_post_action_share: Decimal | None
    available_at: datetime
    data_vintage_id: str
    source_revision_id: str

    def __init__(
        self,
        *,
        corporate_action_id: object,
        security_id: object,
        effective_timestamp: object,
        sequence_number: object,
        action_type: object,
        split_ratio: object,
        cash_dividend_per_post_action_share: object,
        available_at: object,
        data_vintage_id: object,
        source_revision_id: object,
    ) -> None:
        if type(sequence_number) is not int or sequence_number < 0:
            raise _error("CORPORATE_ACTION_SEQUENCE_INVALID", "sequence_number")
        if type(action_type) is not CorporateActionType:
            raise _error("CORPORATE_ACTION_TYPE_INVALID", "action_type")
        if action_type is CorporateActionType.SPLIT:
            if split_ratio is None or cash_dividend_per_post_action_share is not None:
                raise _error("CORPORATE_ACTION_TERMS_INVALID", "terms")
            checked_split = _decimal(
                split_ratio,
                code="CORPORATE_ACTION_TERMS_INVALID",
                field="split_ratio",
                positive=True,
            )
            checked_dividend = None
        else:
            if split_ratio is not None or cash_dividend_per_post_action_share is None:
                raise _error("CORPORATE_ACTION_TERMS_INVALID", "terms")
            checked_split = None
            checked_dividend = _decimal(
                cash_dividend_per_post_action_share,
                code="CORPORATE_ACTION_TERMS_INVALID",
                field="cash_dividend_per_post_action_share",
                positive=True,
            )
        object.__setattr__(
            self,
            "corporate_action_id",
            _identifier(
                corporate_action_id,
                code="CORPORATE_ACTION_INVALID",
                field="corporate_action_id",
            ),
        )
        object.__setattr__(
            self,
            "security_id",
            _identifier(security_id, code="CORPORATE_ACTION_INVALID", field="security_id"),
        )
        object.__setattr__(
            self,
            "effective_timestamp",
            _instant(
                effective_timestamp,
                code="CORPORATE_ACTION_INVALID",
                field="effective_timestamp",
            ),
        )
        object.__setattr__(self, "sequence_number", sequence_number)
        object.__setattr__(self, "action_type", action_type)
        object.__setattr__(self, "split_ratio", checked_split)
        object.__setattr__(self, "cash_dividend_per_post_action_share", checked_dividend)
        object.__setattr__(
            self,
            "available_at",
            _instant(available_at, code="CORPORATE_ACTION_INVALID", field="available_at"),
        )
        object.__setattr__(
            self,
            "data_vintage_id",
            _identifier(
                data_vintage_id,
                code="CORPORATE_ACTION_INVALID",
                field="data_vintage_id",
            ),
        )
        object.__setattr__(
            self,
            "source_revision_id",
            _identifier(
                source_revision_id,
                code="CORPORATE_ACTION_INVALID",
                field="source_revision_id",
            ),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "action_type": self.action_type.value,
            "available_at": self.available_at,
            "cash_dividend_per_post_action_share": self.cash_dividend_per_post_action_share,
            "corporate_action_id": self.corporate_action_id,
            "data_vintage_id": self.data_vintage_id,
            "effective_timestamp": self.effective_timestamp,
            "security_id": self.security_id,
            "sequence_number": self.sequence_number,
            "source_revision_id": self.source_revision_id,
            "split_ratio": self.split_ratio,
        }


@dataclass(frozen=True, slots=True, init=False)
class SourceVintage:
    """Complete source-vintage lineage participating in market snapshot identity."""

    data_vintage_id: str
    source: str
    history_origin: HistoryOrigin
    available_at: datetime
    canonical_table_digest: str

    def __init__(
        self,
        *,
        data_vintage_id: object,
        source: object,
        history_origin: object,
        available_at: object,
        canonical_table_digest: object,
    ) -> None:
        if type(history_origin) is not HistoryOrigin:
            raise _error("SOURCE_VINTAGE_INVALID", "history_origin")
        object.__setattr__(
            self,
            "data_vintage_id",
            _identifier(
                data_vintage_id,
                code="SOURCE_VINTAGE_INVALID",
                field="data_vintage_id",
            ),
        )
        object.__setattr__(
            self,
            "source",
            _identifier(source, code="SOURCE_VINTAGE_INVALID", field="source"),
        )
        object.__setattr__(self, "history_origin", history_origin)
        object.__setattr__(
            self,
            "available_at",
            _instant(available_at, code="SOURCE_VINTAGE_INVALID", field="available_at"),
        )
        object.__setattr__(
            self,
            "canonical_table_digest",
            _digest(
                canonical_table_digest,
                code="SOURCE_VINTAGE_INVALID",
                field="canonical_table_digest",
            ),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "available_at": self.available_at,
            "canonical_table_digest": self.canonical_table_digest,
            "data_vintage_id": self.data_vintage_id,
            "history_origin": self.history_origin.value,
            "source": self.source,
        }


@dataclass(frozen=True, slots=True, init=False)
class MarketSnapshot:
    """Content-addressed selected market data with mandatory history origin."""

    market_data_cutoff: datetime
    provenance: HistoryProvenance
    calendar_id: str
    calendar_version: str
    selection_policy_version: str
    price_observations: tuple[MarketPriceObservation, ...]
    corporate_actions: tuple[CorporateActionObservation, ...]
    source_vintages: tuple[SourceVintage, ...]
    market_snapshot_id: str

    def __init__(
        self,
        *,
        market_data_cutoff: object,
        provenance: object,
        calendar_id: object,
        calendar_version: object,
        selection_policy_version: object,
        price_observations: object,
        corporate_actions: object,
        source_vintages: object,
    ) -> None:
        cutoff = _instant(
            market_data_cutoff,
            code="MARKET_SNAPSHOT_CUTOFF_INVALID",
            field="market_data_cutoff",
        )
        if type(provenance) is not HistoryProvenance:
            raise _error("MARKET_SNAPSHOT_PROVENANCE_INVALID", "provenance")
        if (
            type(calendar_id) is not str
            or calendar_id != US_EQUITIES_CALENDAR_ID
            or type(calendar_version) is not str
            or calendar_version != US_EQUITIES_CALENDAR_VERSION
        ):
            raise _error("MARKET_SNAPSHOT_CALENDAR_INVALID", "calendar")
        try:
            USEquitiesCalendar().require_session_close(cutoff.date(), cutoff)
        except ValueError:
            raise _error("MARKET_SNAPSHOT_CUTOFF_INVALID", "market_data_cutoff") from None
        policy = _identifier(
            selection_policy_version,
            code="MARKET_SNAPSHOT_SELECTION_POLICY_INVALID",
            field="selection_policy_version",
        )
        prices = cast(
            tuple[MarketPriceObservation, ...],
            _typed_rows(
                price_observations,
                MarketPriceObservation,
                code="MARKET_SNAPSHOT_PRICE_INVALID",
                field="price_observations",
            ),
        )
        if not prices:
            raise _error("MARKET_SNAPSHOT_PRICE_INVALID", "price_observations")
        actions = cast(
            tuple[CorporateActionObservation, ...],
            _typed_rows(
                corporate_actions,
                CorporateActionObservation,
                code="MARKET_SNAPSHOT_ACTION_INVALID",
                field="corporate_actions",
            ),
        )
        vintages = cast(
            tuple[SourceVintage, ...],
            _typed_rows(
                source_vintages,
                SourceVintage,
                code="MARKET_SNAPSHOT_VINTAGE_INVALID",
                field="source_vintages",
            ),
        )
        if not vintages:
            raise _error("MARKET_SNAPSHOT_VINTAGE_INVALID", "source_vintages")
        try:
            ordered_prices = canonical_order(
                prices,
                key=lambda row: (
                    row.security_id,
                    row.trading_date,
                    row.available_at,
                    row.source_revision_id,
                ),
            )
            ordered_actions = canonical_order(
                actions,
                key=lambda row: (
                    row.security_id,
                    row.effective_timestamp,
                    row.sequence_number,
                    row.corporate_action_id,
                    row.source_revision_id,
                ),
            )
            ordered_vintages = canonical_order(vintages, key=lambda row: row.data_vintage_id)
        except ValueError:
            raise _error("MARKET_SNAPSHOT_DUPLICATE_RECORD", "records") from None
        vintage_map = {row.data_vintage_id: row for row in ordered_vintages}
        if any(row.trading_date > cutoff.date() for row in ordered_prices) or any(
            row.effective_timestamp > cutoff for row in ordered_actions
        ):
            raise _error("MARKET_SNAPSHOT_FUTURE_DATA", "records")
        for row in ordered_prices:
            if row.data_vintage_id not in vintage_map:
                raise _error("MARKET_SNAPSHOT_VINTAGE_MISMATCH", "records")
        for action in ordered_actions:
            if action.data_vintage_id not in vintage_map:
                raise _error("MARKET_SNAPSHOT_VINTAGE_MISMATCH", "records")
        if any(row.history_origin is not provenance.history_origin for row in ordered_vintages):
            raise _error("MARKET_SNAPSHOT_ORIGIN_MISMATCH", "source_vintages")

        object.__setattr__(self, "market_data_cutoff", cutoff)
        object.__setattr__(self, "provenance", provenance)
        object.__setattr__(self, "calendar_id", calendar_id)
        object.__setattr__(self, "calendar_version", calendar_version)
        object.__setattr__(self, "selection_policy_version", policy)
        object.__setattr__(self, "price_observations", ordered_prices)
        object.__setattr__(self, "corporate_actions", ordered_actions)
        object.__setattr__(self, "source_vintages", ordered_vintages)
        object.__setattr__(
            self,
            "market_snapshot_id",
            canonical_sha256_id(self.canonical_payload()),
        )

    @property
    def as_of_timestamp(self) -> datetime:
        """Accepted legacy name for the same market-data cutoff instant."""

        return self.market_data_cutoff

    def canonical_payload(self) -> dict[str, object]:
        return {
            "as_of_timestamp": self.market_data_cutoff,
            "calendar_id": self.calendar_id,
            "calendar_version": self.calendar_version,
            "corporate_actions": [row.canonical_payload() for row in self.corporate_actions],
            "historical_mode": self.provenance.historical_mode.value,
            "history_origin": self.provenance.history_origin.value,
            "price_observations": [row.canonical_payload() for row in self.price_observations],
            "schema_version": MARKET_SNAPSHOT_SCHEMA_VERSION,
            "selection_policy_version": self.selection_policy_version,
            "source_vintages": [row.canonical_payload() for row in self.source_vintages],
        }

    def require_available_by(self, forecast_issued_at: object) -> Self:
        """Fail strict consumption if selected content was not actually available."""

        issued = _instant(
            forecast_issued_at,
            code="MARKET_SNAPSHOT_FUTURE_AVAILABILITY",
            field="forecast_issued_at",
        )
        if issued != self.provenance.forecast_issued_at:
            raise _error("MARKET_SNAPSHOT_FORECAST_ISSUE_MISMATCH", "forecast_issued_at")
        if self.provenance.historical_mode is HistoricalMode.STRICT_POINT_IN_TIME:
            available_times = [row.available_at for row in self.price_observations]
            available_times.extend(row.available_at for row in self.corporate_actions)
            available_times.extend(row.available_at for row in self.source_vintages)
            if any(available_at > issued for available_at in available_times):
                raise _error("MARKET_SNAPSHOT_FUTURE_AVAILABILITY", "available_at")
        return self
