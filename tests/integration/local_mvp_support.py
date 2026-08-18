"""Synthetic provider transport for the bounded local-MVP integration journey."""

from __future__ import annotations

import io
import json
import math
import zipfile
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256

from equity_risk_engine.acquisition.contracts import (
    ProviderCallAttempt,
    ProviderRequestFailure,
    SafeResponseMetadata,
    provider_finalization_instant,
    sha256_bytes_id,
)
from equity_risk_engine.acquisition.credentials import TiingoCredentialCustody
from equity_risk_engine.acquisition.providers import (
    OpenFigiTiingoResolver,
    ProviderEndpoint,
    WireCallResult,
)
from equity_risk_engine.application.local_mvp_analysis import provider_policy
from equity_risk_engine.domain.market_time import USEquitiesCalendar
from equity_risk_engine.domain.vocabulary import FailureCode

_SECURITIES = {
    "AAPL": ("Apple Inc.", "FIG000000001", "CMP000000001", "SHR000000001"),
    "MSFT": ("Microsoft Corporation", "FIG000000002", "CMP000000002", "SHR000000002"),
}
_START = date(2000, 1, 3)
_END = date(2100, 12, 31)


def _zip_catalog() -> bytes:
    csv = (
        "ticker,exchange,assetType,priceCurrency,startDate,endDate\n"
        f"AAPL,NASDAQ,Stock,USD,{_START.isoformat()},{_END.isoformat()}\n"
        f"MSFT,NASDAQ,Stock,USD,{_START.isoformat()},{_END.isoformat()}\n"
        f"SPY,NYSE ARCA,ETF,USD,{_START.isoformat()},{_END.isoformat()}\n"
    )
    stream = io.BytesIO()
    member = zipfile.ZipInfo("supported_tickers.csv", date_time=(2020, 1, 1, 0, 0, 0))
    member.compress_type = zipfile.ZIP_DEFLATED
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr(member, csv)
    return stream.getvalue()


def _mapping(ticker: str) -> dict[str, object]:
    if ticker == "SPY":
        return {
            "data": [
                {
                    "figi": "BBG000BDTBL9",
                    "name": "Synthetic Broad Market Benchmark",
                    "ticker": "SPY",
                    "exchCode": "US",
                    "compositeFIGI": "BBG000BDTBL9",
                    "securityType": "ETP",
                    "marketSector": "Equity",
                    "shareClassFIGI": "BBG001S5N8V8",
                    "securityType2": "Mutual Fund",
                    "securityDescription": "SPY",
                }
            ]
        }
    name, figi, composite, share_class = _SECURITIES[ticker]
    return {
        "data": [
            {
                "figi": figi,
                "name": name,
                "ticker": ticker,
                "exchCode": "US",
                "compositeFIGI": composite,
                "securityType": "Common Stock",
                "marketSector": "Equity",
                "shareClassFIGI": share_class,
                "securityType2": "Common Stock",
                "securityDescription": ticker,
            }
        ]
    }


def _normal(key: str) -> float:
    digest = sha256(key.encode("ascii")).digest()
    denominator = float(2**64 + 1)
    first = (int.from_bytes(digest[:8], "big") + 1) / denominator
    second = (int.from_bytes(digest[8:16], "big") + 1) / denominator
    return math.sqrt(-2.0 * math.log(first)) * math.cos(2.0 * math.pi * second)


def _daily_return(ticker: str, session: date) -> float:
    ordinal = session.toordinal()
    common = _normal(f"COMMON|{session.isoformat()}")
    specific = _normal(f"{ticker}|{session.isoformat()}")
    volatility = 0.006 + 0.004 * (1.0 + math.sin(ordinal * 0.031))
    beta = 0.72 if ticker == "SPY" else 0.58
    return 0.0002 + volatility * (beta * common + math.sqrt(1.0 - beta**2) * specific)


def _price_rows(
    ticker: str,
    start: date,
    end: date,
    *,
    price_session_count: int | None = None,
) -> bytes:
    sessions = USEquitiesCalendar().sessions_in_range(start, end)
    if price_session_count is not None:
        sessions = sessions[-price_session_count:]
    prior = 80.0 + float(sum(ord(character) for character in ticker) % 40)
    rows: list[dict[str, object]] = []
    for index, session in enumerate(sessions):
        if index > 0:
            prior *= math.exp(_daily_return(ticker, session.session_date))
        close = round(prior, 8)
        open_value = round(close * (1.0 - 0.0007), 8)
        high = round(max(open_value, close) * 1.0015, 8)
        low = round(min(open_value, close) * 0.9985, 8)
        volume = 1_000_000 + (index % 97) * 1_000
        rows.append(
            {
                "date": f"{session.session_date.isoformat()}T00:00:00.000Z",
                "close": close,
                "high": high,
                "low": low,
                "open": open_value,
                "volume": volume,
                "adjClose": close,
                "adjHigh": high,
                "adjLow": low,
                "adjOpen": open_value,
                "adjVolume": volume,
                "divCash": 0.0,
                "splitFactor": 1.0,
            }
        )
    return json.dumps(rows, separators=(",", ":")).encode("utf-8")


class SyntheticLocalMvpWireClient:
    """Serve realistic deterministic provider bytes without retaining a supplied token."""

    def __init__(self, *, price_session_count: int | None = None) -> None:
        if price_session_count is not None and price_session_count <= 0:
            raise ValueError("synthetic price session count must be positive")
        self._ordinal = 0
        self._price_session_count = price_session_count
        self.fail_prices = False
        self.call_counts: dict[ProviderEndpoint, int] = {}

    def _result(
        self,
        endpoint: ProviderEndpoint,
        body: bytes,
        *,
        retrieval_instant: datetime | None = None,
    ) -> WireCallResult:
        self._ordinal += 1
        self.call_counts[endpoint] = self.call_counts.get(endpoint, 0) + 1
        retrieved = retrieval_instant or datetime.now(UTC) + timedelta(microseconds=self._ordinal)
        return WireCallResult(
            body=body,
            attempts=(
                ProviderCallAttempt(
                    provider_call_id=f"SYNTHETIC-LOCAL-MVP-{self._ordinal:03d}",
                    endpoint_id=endpoint.value,
                    retry_ordinal=0,
                    retrieval_instant=retrieved,
                    success=True,
                    safe_response_metadata=SafeResponseMetadata(
                        status_family=2,
                        byte_count=len(body),
                        endpoint_id=endpoint.value,
                        provider_request_id=f"SYNTHETIC-{self._ordinal:03d}",
                        rate_limit_remaining=10_000,
                    ),
                    raw_response_digest=sha256_bytes_id(body),
                ),
            ),
        )

    def call(
        self,
        endpoint: ProviderEndpoint,
        *,
        path_values: Mapping[str, str] | None = None,
        params: Mapping[str, str] | None = None,
        json_body: object = None,
        authorization_token: str | None = None,
    ) -> WireCallResult:
        if endpoint is ProviderEndpoint.OPENFIGI_MAPPING:
            if not isinstance(json_body, list):
                raise AssertionError("synthetic OpenFIGI request is invalid")
            tickers = [str(item["idValue"]) for item in json_body]
            mapping_body = json.dumps(
                [_mapping(ticker) for ticker in tickers],
                separators=(",", ":"),
            ).encode("utf-8")
            return self._result(endpoint, mapping_body)
        if endpoint is ProviderEndpoint.TIINGO_CATALOG:
            return self._result(endpoint, _zip_catalog())
        if path_values is None or authorization_token is None or not authorization_token:
            raise AssertionError("synthetic authenticated provider request is invalid")
        ticker = path_values["ticker"]
        if endpoint is ProviderEndpoint.TIINGO_METADATA:
            name = "Synthetic Broad Market Benchmark" if ticker == "SPY" else _SECURITIES[ticker][0]
            exchange = "NYSE ARCA" if ticker == "SPY" else "NASDAQ"
            metadata_body = json.dumps(
                {
                    "ticker": ticker,
                    "name": name,
                    "exchangeCode": exchange,
                    "startDate": _START.isoformat(),
                    "endDate": _END.isoformat(),
                },
                separators=(",", ":"),
            ).encode("utf-8")
            return self._result(endpoint, metadata_body)
        if endpoint is ProviderEndpoint.TIINGO_PRICES:
            if self.fail_prices:
                failed_at = datetime.now(UTC) + timedelta(microseconds=self._ordinal + 1)
                raise ProviderRequestFailure(
                    code=FailureCode("PROVIDER_CONNECTION_FAILED"),
                    remediation_code=FailureCode("RETRY_UNDER_POLICY"),
                    attempts=(
                        ProviderCallAttempt(
                            provider_call_id=f"SYNTHETIC-LOCAL-MVP-FAIL-{self._ordinal + 1:03d}",
                            endpoint_id=endpoint.value,
                            retry_ordinal=0,
                            retrieval_instant=failed_at,
                            success=False,
                            failure_code=FailureCode("PROVIDER_CONNECTION_FAILED"),
                            remediation_code=FailureCode("RETRY_UNDER_POLICY"),
                        ),
                    ),
                )
            if params is None:
                raise AssertionError("synthetic EOD request is invalid")
            start = date.fromisoformat(params["startDate"])
            end = date.fromisoformat(params["endDate"])
            retrieval = max(
                datetime.now(UTC),
                provider_finalization_instant(end, "TIINGO_EOD_FINALIZED_SESSION_V1")
                + timedelta(minutes=1),
            )
            return self._result(
                endpoint,
                _price_rows(
                    ticker,
                    start,
                    end,
                    price_session_count=self._price_session_count,
                ),
                retrieval_instant=retrieval,
            )
        raise AssertionError("unexpected synthetic provider endpoint")


class _UnavailableBackend:
    def get_password(self, service: str, username: str) -> str | None:
        del service, username
        return None

    def set_password(self, service: str, username: str, password: str) -> None:
        del service, username, password
        raise RuntimeError("synthetic persistence is unavailable")

    def delete_password(self, service: str, username: str) -> None:
        del service, username
        raise RuntimeError("synthetic persistence is unavailable")


def synthetic_custody() -> TiingoCredentialCustody:
    """Return session-only custody with no qualified persistence backend."""

    return TiingoCredentialCustody(
        backend_supplier=_UnavailableBackend,
        backend_classifier=lambda _value: False,
        environment_reader=lambda _name: None,
    )


def synthetic_resolver(
    custody: TiingoCredentialCustody,
    *,
    price_session_count: int | None = None,
) -> tuple[OpenFigiTiingoResolver, SyntheticLocalMvpWireClient]:
    wire = SyntheticLocalMvpWireClient(price_session_count=price_session_count)
    return OpenFigiTiingoResolver(provider_policy(), wire, custody.require_token), wire


__all__ = [
    "SyntheticLocalMvpWireClient",
    "synthetic_custody",
    "synthetic_resolver",
]
