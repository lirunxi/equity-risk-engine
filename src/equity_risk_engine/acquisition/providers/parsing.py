"""Strict parsers for synthetic-tested OpenFIGI and Tiingo wire schemas."""

import csv
import io
import json
import zipfile
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import cast

from equity_risk_engine.acquisition.contracts import AcquisitionContractError
from equity_risk_engine.domain.decimal_values import canonical_decimal
from equity_risk_engine.domain.market_time import USEquitiesCalendar
from equity_risk_engine.domain.vocabulary import FailureCode

from .metadata import (
    MAX_OPENFIGI_BODY_BYTES,
    MAX_OPENFIGI_ROWS,
    MAX_TIINGO_CATALOG_COMPRESSED_BYTES,
    MAX_TIINGO_CATALOG_ROWS,
    MAX_TIINGO_CATALOG_UNCOMPRESSED_BYTES,
    MAX_TIINGO_EOD_BYTES,
    MAX_TIINGO_EOD_ROWS,
    MAX_TIINGO_METADATA_BYTES,
)

_CATALOG_FIELDS = (
    "ticker",
    "exchange",
    "assetType",
    "priceCurrency",
    "startDate",
    "endDate",
)
_US_EXCHANGES = frozenset(
    {
        "AMEX",
        "BATS",
        "IEX",
        "NASDAQ",
        "NYSE",
        "NYSE ARCA",
        "NYSE MKT",
    }
)
_FIGI_LENGTH = 12


def _contract_error(code: str, field: str) -> AcquisitionContractError:
    return AcquisitionContractError(FailureCode(code), field=field)


def _provider_error(code: str, remediation: str) -> AcquisitionContractError:
    del remediation
    # Pure parsers have no physical-call context. The adapter reclassifies the
    # successful 2xx call as a failed provider attempt while preserving its digest.
    return AcquisitionContractError(FailureCode(code), field="provider_response")


def _json(value: bytes, maximum_bytes: int) -> object:
    if type(value) is not bytes or len(value) > maximum_bytes:
        raise _provider_error("PROVIDER_RESPONSE_OVERSIZED", "CONTACT_PROVIDER_SUPPORT")
    try:
        return json.loads(
            value.decode("utf-8"),
            parse_constant=lambda _value: (_ for _ in ()).throw(ValueError),
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
        raise _provider_error(
            "PROVIDER_RESPONSE_MALFORMED",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
        ) from None


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    output: dict[str, object] = {}
    for key, item in pairs:
        if key in output:
            raise ValueError("duplicate JSON object key")
        output[key] = item
    return output


def _exact_json(value: bytes, maximum_bytes: int) -> object:
    if type(value) is not bytes or len(value) > maximum_bytes:
        raise _provider_error("PROVIDER_RESPONSE_OVERSIZED", "CONTACT_PROVIDER_SUPPORT")
    try:
        return json.loads(
            value.decode("utf-8"),
            parse_float=Decimal,
            parse_int=Decimal,
            parse_constant=lambda _value: (_ for _ in ()).throw(ValueError),
            object_pairs_hook=_unique_json_object,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
        raise _provider_error(
            "PROVIDER_RESPONSE_MALFORMED",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
        ) from None


def _required_text(row: dict[str, object], name: str) -> str:
    value = row.get(name)
    if type(value) is not str or not value or len(value) > 512:
        raise _provider_error(
            "PROVIDER_RESPONSE_MALFORMED",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
        )
    return value


def _figi(row: dict[str, object], name: str) -> str:
    value = row.get(name)
    if (
        type(value) is not str
        or len(value) != _FIGI_LENGTH
        or not value.isascii()
        or not value.isalnum()
    ):
        raise _contract_error("RESOLUTION_IDENTITY_INVALID", name)
    return value


@dataclass(frozen=True, slots=True)
class OpenFigiMappingRow:
    figi: str
    composite_figi: str
    share_class_figi: str
    ticker: str
    exchange_code: str
    security_type: str
    security_type2: str
    market_sector: str
    name: str


def _parse_openfigi_job(value: object, expected_ticker: str) -> OpenFigiMappingRow:
    if not isinstance(value, dict):
        raise _provider_error(
            "PROVIDER_RESPONSE_MALFORMED",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
        )
    job = cast(dict[str, object], value)
    data = job.get("data")
    if data is None and type(job.get("error")) is str:
        raise _contract_error("RESOLUTION_NOT_FOUND", "openfigi_mapping")
    if not isinstance(data, list):
        raise _provider_error(
            "PROVIDER_RESPONSE_MALFORMED",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
        )
    if len(data) > MAX_OPENFIGI_ROWS:
        raise _provider_error("PROVIDER_RESPONSE_ROWS_EXCEEDED", "CONTACT_PROVIDER_SUPPORT")
    if not data:
        raise _contract_error("RESOLUTION_NOT_FOUND", "openfigi_mapping")
    if len(data) != 1:
        raise _contract_error("RESOLUTION_AMBIGUOUS", "openfigi_mapping")
    if not isinstance(data[0], dict):
        raise _provider_error(
            "PROVIDER_RESPONSE_MALFORMED",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
        )
    row = cast(dict[str, object], data[0])
    ticker = _required_text(row, "ticker")
    exchange = _required_text(row, "exchCode")
    security_type = _required_text(row, "securityType")
    security_type2 = _required_text(row, "securityType2")
    market_sector = _required_text(row, "marketSector")
    if ticker != expected_ticker or exchange != "US" or market_sector != "Equity":
        raise _contract_error("RESOLUTION_LISTING_UNSUPPORTED", "openfigi_mapping")
    if security_type != "Common Stock" or security_type2 != "Common Stock":
        raise _contract_error("RESOLUTION_INSTRUMENT_UNSUPPORTED", "openfigi_mapping")
    return OpenFigiMappingRow(
        figi=_figi(row, "figi"),
        composite_figi=_figi(row, "compositeFIGI"),
        share_class_figi=_figi(row, "shareClassFIGI"),
        ticker=ticker,
        exchange_code=exchange,
        security_type=security_type,
        security_type2=security_type2,
        market_sector=market_sector,
        name=_required_text(row, "name"),
    )


def parse_openfigi_mappings(
    value: bytes,
    expected_tickers: tuple[str, ...],
) -> tuple[OpenFigiMappingRow, ...]:
    """Require one result job per submitted ticker and retain request ordering."""

    if not 1 <= len(expected_tickers) <= 5 or len(set(expected_tickers)) != len(expected_tickers):
        raise _contract_error("RESOLUTION_REQUEST_INVALID", "expected_tickers")
    loaded = _json(value, MAX_OPENFIGI_BODY_BYTES)
    if not isinstance(loaded, list) or len(loaded) != len(expected_tickers):
        raise _provider_error(
            "PROVIDER_RESPONSE_MALFORMED",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
        )
    return tuple(
        _parse_openfigi_job(job, expected)
        for job, expected in zip(loaded, expected_tickers, strict=True)
    )


def parse_openfigi_mapping(value: bytes, expected_ticker: str) -> OpenFigiMappingRow:
    """Require one exact US common-stock mapping with all stable FIGIs."""

    return parse_openfigi_mappings(value, (expected_ticker,))[0]


def parse_system_spy_mapping(value: bytes) -> OpenFigiMappingRow:
    """Require the exact accepted SPY benchmark identity, isolated from user resolution."""

    loaded = _json(value, MAX_OPENFIGI_BODY_BYTES)
    if not isinstance(loaded, list) or len(loaded) != 1 or not isinstance(loaded[0], dict):
        raise _provider_error(
            "PROVIDER_RESPONSE_MALFORMED",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
        )
    data = cast(dict[str, object], loaded[0]).get("data")
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
        raise _contract_error("RESOLUTION_AMBIGUOUS", "openfigi_mapping")
    row = cast(dict[str, object], data[0])
    parsed = OpenFigiMappingRow(
        figi=_figi(row, "figi"),
        composite_figi=_figi(row, "compositeFIGI"),
        share_class_figi=_figi(row, "shareClassFIGI"),
        ticker=_required_text(row, "ticker"),
        exchange_code=_required_text(row, "exchCode"),
        security_type=_required_text(row, "securityType"),
        security_type2=_required_text(row, "securityType2"),
        market_sector=_required_text(row, "marketSector"),
        name=_required_text(row, "name"),
    )
    if (
        parsed.ticker != "SPY"
        or parsed.exchange_code != "US"
        or parsed.market_sector != "Equity"
        or parsed.composite_figi != "BBG000BDTBL9"
        or parsed.security_type not in {"ETF", "ETP"}
        or parsed.security_type2 not in {"ETF", "Exchange Traded Product", "Mutual Fund"}
    ):
        raise _contract_error("RESOLUTION_IDENTITY_INVALID", "system_benchmark")
    return parsed


@dataclass(frozen=True, slots=True)
class TiingoCatalogRow:
    ticker: str
    exchange: str
    asset_type: str
    currency: str
    start_date: date
    end_date: date


def _catalog_member(value: bytes) -> bytes:
    if type(value) is not bytes or len(value) > MAX_TIINGO_CATALOG_COMPRESSED_BYTES:
        raise _provider_error("PROVIDER_RESPONSE_OVERSIZED", "CONTACT_PROVIDER_SUPPORT")
    try:
        with zipfile.ZipFile(io.BytesIO(value)) as archive:
            files = [item for item in archive.infolist() if not item.is_dir()]
            if (
                len(files) != 1
                or files[0].filename != "supported_tickers.csv"
                or files[0].flag_bits & 0x1
                or files[0].file_size > MAX_TIINGO_CATALOG_UNCOMPRESSED_BYTES
            ):
                raise _provider_error(
                    "PROVIDER_RESPONSE_MALFORMED",
                    "RETRY_LATER_OR_CONTACT_PROVIDER",
                )
            with archive.open(files[0]) as source:
                body = source.read(MAX_TIINGO_CATALOG_UNCOMPRESSED_BYTES + 1)
    except zipfile.BadZipFile:
        raise _provider_error(
            "PROVIDER_RESPONSE_MALFORMED",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
        ) from None
    if len(body) > MAX_TIINGO_CATALOG_UNCOMPRESSED_BYTES:
        raise _provider_error("PROVIDER_RESPONSE_OVERSIZED", "CONTACT_PROVIDER_SUPPORT")
    return body


def parse_tiingo_catalog_rows(
    value: bytes,
    expected_tickers: tuple[str, ...],
) -> tuple[TiingoCatalogRow, ...]:
    """Select exact continuous intervals for a bounded symbol set with one ZIP parse."""

    if (
        not 1 <= len(expected_tickers) <= 100
        or len(set(expected_tickers)) != len(expected_tickers)
        or any(type(ticker) is not str or not ticker for ticker in expected_tickers)
    ):
        raise _contract_error("RESOLUTION_REQUEST_INVALID", "expected_tickers")
    try:
        text = _catalog_member(value).decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _provider_error(
            "PROVIDER_RESPONSE_MALFORMED",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
        ) from None
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    if tuple(reader.fieldnames or ()) != _CATALOG_FIELDS:
        raise _provider_error(
            "PROVIDER_RESPONSE_MALFORMED",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
        )
    expected = set(expected_tickers)
    matches: dict[str, list[dict[str, str | None]]] = {ticker: [] for ticker in expected_tickers}
    try:
        for ordinal, row in enumerate(reader, start=1):
            if ordinal > MAX_TIINGO_CATALOG_ROWS:
                raise _provider_error(
                    "PROVIDER_RESPONSE_ROWS_EXCEEDED",
                    "CONTACT_PROVIDER_SUPPORT",
                )
            ticker = row.get("ticker")
            if (
                set(row) != set(_CATALOG_FIELDS)
                or any(value is None for value in row.values())
                or type(ticker) is not str
                or not ticker
            ):
                raise _provider_error(
                    "PROVIDER_RESPONSE_MALFORMED",
                    "RETRY_LATER_OR_CONTACT_PROVIDER",
                )
            if ticker not in expected:
                continue
            if any(
                type(row.get(field)) is not str or not row[field] for field in _CATALOG_FIELDS
            ):
                raise _provider_error(
                    "PROVIDER_RESPONSE_MALFORMED",
                    "RETRY_LATER_OR_CONTACT_PROVIDER",
                )
            matches[ticker].append(row)
    except csv.Error:
        raise _provider_error(
            "PROVIDER_RESPONSE_MALFORMED",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
        ) from None
    output: list[TiingoCatalogRow] = []
    for ticker in expected_tickers:
        ticker_matches = matches[ticker]
        if not ticker_matches:
            raise _contract_error("RESOLUTION_NOT_FOUND", "tiingo_catalog")
        if len(ticker_matches) != 1:
            raise _contract_error("RESOLUTION_HISTORY_DISCONTINUOUS", "tiingo_catalog")
        row = ticker_matches[0]
        try:
            start = date.fromisoformat(cast(str, row["startDate"]))
            end = date.fromisoformat(cast(str, row["endDate"]))
        except ValueError:
            raise _provider_error(
                "PROVIDER_RESPONSE_MALFORMED",
                "RETRY_LATER_OR_CONTACT_PROVIDER",
            ) from None
        if start > end:
            raise _contract_error("RESOLUTION_HISTORY_DISCONTINUOUS", "tiingo_catalog")
        output.append(
            TiingoCatalogRow(
                ticker=cast(str, row["ticker"]),
                exchange=cast(str, row["exchange"]),
                asset_type=cast(str, row["assetType"]),
                currency=cast(str, row["priceCurrency"]),
                start_date=start,
                end_date=end,
            )
        )
    return tuple(output)


def parse_tiingo_catalog(value: bytes, expected_ticker: str) -> TiingoCatalogRow:
    """Select one exact continuous symbol interval from Tiingo's stable catalog."""

    return parse_tiingo_catalog_rows(value, (expected_ticker,))[0]


@dataclass(frozen=True, slots=True)
class TiingoMetadataRow:
    ticker: str
    name: str
    exchange: str
    start_date: date
    end_date: date


def validate_tiingo_metadata(value: bytes, catalog: TiingoCatalogRow) -> TiingoMetadataRow:
    """Require exact stable metadata/catalog agreement for current coverage."""

    loaded = _json(value, MAX_TIINGO_METADATA_BYTES)
    if not isinstance(loaded, dict):
        raise _provider_error(
            "PROVIDER_RESPONSE_MALFORMED",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
        )
    row = cast(dict[str, object], loaded)
    ticker = _required_text(row, "ticker")
    name = _required_text(row, "name")
    exchange = _required_text(row, "exchangeCode")
    try:
        start = date.fromisoformat(_required_text(row, "startDate"))
        end = date.fromisoformat(_required_text(row, "endDate"))
    except ValueError:
        raise _provider_error(
            "PROVIDER_RESPONSE_MALFORMED",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
        ) from None
    if (
        ticker != catalog.ticker
        or exchange != catalog.exchange
        or start != catalog.start_date
        or end != catalog.end_date
    ):
        raise _contract_error("RESOLUTION_SOURCE_INCONSISTENT", "tiingo_metadata")
    return TiingoMetadataRow(ticker, name, exchange, start, end)


def validate_tiingo_resolution_row(row: TiingoCatalogRow, *, system_spy: bool = False) -> None:
    """Apply the accepted US/USD/common-stock policy to one catalog row."""

    expected_type = "ETF" if system_spy else "Stock"
    if row.asset_type != expected_type:
        raise _contract_error("RESOLUTION_INSTRUMENT_UNSUPPORTED", "asset_type")
    if row.currency != "USD":
        raise _contract_error("RESOLUTION_CURRENCY_UNSUPPORTED", "currency")
    if row.exchange not in _US_EXCHANGES:
        raise _contract_error("RESOLUTION_LISTING_UNSUPPORTED", "exchange")


@dataclass(frozen=True, slots=True)
class TiingoEodRow:
    """One exact validated Tiingo EOD row before request-scope selection."""

    trading_date: date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    adjusted_open: Decimal
    adjusted_high: Decimal
    adjusted_low: Decimal
    adjusted_close: Decimal
    adjusted_volume: int
    cash_dividend: Decimal
    split_factor: Decimal

    def canonical_payload(self) -> dict[str, object]:
        """Commit every supported source value, including adjustment evidence."""

        return {
            "adjusted_close": self.adjusted_close,
            "adjusted_high": self.adjusted_high,
            "adjusted_low": self.adjusted_low,
            "adjusted_open": self.adjusted_open,
            "adjusted_volume": self.adjusted_volume,
            "cash_dividend": self.cash_dividend,
            "close": self.close,
            "high": self.high,
            "low": self.low,
            "open": self.open,
            "split_factor": self.split_factor,
            "trading_date": self.trading_date,
            "volume": self.volume,
        }


def _decimal_field(
    row: dict[str, object],
    name: str,
    *,
    positive: bool,
    code: str,
) -> Decimal:
    value = row.get(name)
    if type(value) is not Decimal or not value.is_finite():
        raise _provider_error(
            "PROVIDER_RESPONSE_MALFORMED",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
        )
    if (positive and value <= 0) or (not positive and value < 0):
        raise _provider_error(code, "CONTACT_PROVIDER_SUPPORT")
    return Decimal(canonical_decimal(value))


def _volume_field(row: dict[str, object], name: str) -> int:
    value = row.get(name)
    if (
        type(value) is not Decimal
        or not value.is_finite()
        or value < 0
        or value != value.to_integral_value()
        or value > 2**63 - 1
    ):
        raise _provider_error(
            "PROVIDER_RESPONSE_MALFORMED",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
        )
    return int(value)


def _require_ohlc_range(
    *,
    open_value: Decimal,
    high_value: Decimal,
    low_value: Decimal,
    close_value: Decimal,
    code: str,
) -> None:
    if low_value > min(open_value, close_value) or high_value < max(
        open_value,
        close_value,
    ):
        raise _provider_error(code, "CONTACT_PROVIDER_SUPPORT")


def parse_tiingo_eod_rows(value: bytes) -> tuple[TiingoEodRow, ...]:
    """Parse bounded Tiingo EOD JSON directly into exact decimal business rows."""

    loaded = _exact_json(value, MAX_TIINGO_EOD_BYTES)
    if not isinstance(loaded, list):
        raise _provider_error(
            "PROVIDER_RESPONSE_MALFORMED",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
        )
    if len(loaded) > MAX_TIINGO_EOD_ROWS:
        raise _provider_error("PROVIDER_RESPONSE_ROWS_EXCEEDED", "CONTACT_PROVIDER_SUPPORT")

    calendar = USEquitiesCalendar()
    checked: list[TiingoEodRow] = []
    for item in loaded:
        if not isinstance(item, dict):
            raise _provider_error(
                "PROVIDER_RESPONSE_MALFORMED",
                "RETRY_LATER_OR_CONTACT_PROVIDER",
            )
        row = cast(dict[str, object], item)
        timestamp = row.get("date")
        if type(timestamp) is not str or not timestamp or len(timestamp) > 64:
            raise _provider_error(
                "PROVIDER_RESPONSE_MALFORMED",
                "RETRY_LATER_OR_CONTACT_PROVIDER",
            )
        try:
            parsed_timestamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            if (
                parsed_timestamp.tzinfo is None
                or parsed_timestamp.utcoffset() != UTC.utcoffset(parsed_timestamp)
                or parsed_timestamp.astimezone(UTC).time() != datetime.min.time()
                or not calendar.is_session(parsed_timestamp.date())
            ):
                raise ValueError("Tiingo EOD date must be a qualified UTC session label")
        except ValueError:
            raise _provider_error(
                "PROVIDER_RESPONSE_MALFORMED",
                "RETRY_LATER_OR_CONTACT_PROVIDER",
            ) from None

        open_value = _decimal_field(
            row,
            "open",
            positive=True,
            code="PROVIDER_PRICE_INVALID",
        )
        high_value = _decimal_field(
            row,
            "high",
            positive=True,
            code="PROVIDER_PRICE_INVALID",
        )
        low_value = _decimal_field(
            row,
            "low",
            positive=True,
            code="PROVIDER_PRICE_INVALID",
        )
        close_value = _decimal_field(
            row,
            "close",
            positive=True,
            code="PROVIDER_PRICE_INVALID",
        )
        _require_ohlc_range(
            open_value=open_value,
            high_value=high_value,
            low_value=low_value,
            close_value=close_value,
            code="PROVIDER_PRICE_INVALID",
        )
        adjusted_open = _decimal_field(
            row,
            "adjOpen",
            positive=True,
            code="PROVIDER_ADJUSTMENT_INCONSISTENT",
        )
        adjusted_high = _decimal_field(
            row,
            "adjHigh",
            positive=True,
            code="PROVIDER_ADJUSTMENT_INCONSISTENT",
        )
        adjusted_low = _decimal_field(
            row,
            "adjLow",
            positive=True,
            code="PROVIDER_ADJUSTMENT_INCONSISTENT",
        )
        adjusted_close = _decimal_field(
            row,
            "adjClose",
            positive=True,
            code="PROVIDER_ADJUSTMENT_INCONSISTENT",
        )
        _require_ohlc_range(
            open_value=adjusted_open,
            high_value=adjusted_high,
            low_value=adjusted_low,
            close_value=adjusted_close,
            code="PROVIDER_ADJUSTMENT_INCONSISTENT",
        )
        checked.append(
            TiingoEodRow(
                trading_date=parsed_timestamp.date(),
                open=open_value,
                high=high_value,
                low=low_value,
                close=close_value,
                volume=_volume_field(row, "volume"),
                adjusted_open=adjusted_open,
                adjusted_high=adjusted_high,
                adjusted_low=adjusted_low,
                adjusted_close=adjusted_close,
                adjusted_volume=_volume_field(row, "adjVolume"),
                cash_dividend=_decimal_field(
                    row,
                    "divCash",
                    positive=False,
                    code="PROVIDER_ADJUSTMENT_INCONSISTENT",
                ),
                split_factor=_decimal_field(
                    row,
                    "splitFactor",
                    positive=True,
                    code="PROVIDER_ADJUSTMENT_INCONSISTENT",
                ),
            )
        )
    return tuple(checked)


def validate_tiingo_eod(value: bytes) -> tuple[dict[str, object], ...]:
    """Validate the wire shape while retaining the legacy dictionary return type."""

    return tuple(row.canonical_payload() for row in parse_tiingo_eod_rows(value))
