import io
import json
import zipfile
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Any

import pytest

from equity_risk_engine.acquisition.contracts import (
    AcquisitionContractError,
    ProviderCallAttempt,
    ProviderPolicyRef,
    ResolutionRequest,
    ResolutionSourceEvidence,
    SafeResponseMetadata,
)
from equity_risk_engine.acquisition.providers import (
    OpenFigiTiingoResolver,
    ProviderEndpoint,
    ProviderTransportError,
    ResolutionSourceFailure,
    WireCallResult,
    openfigi_symbol,
    parse_openfigi_mapping,
    parse_tiingo_catalog,
    tiingo_symbol,
    validate_tiingo_eod,
    validate_tiingo_metadata,
)
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.vocabulary import FailureCode

NOW = datetime(2026, 8, 9, 12, 0, tzinfo=UTC)


def _zip_csv(value: str, member: str = "supported_tickers.csv") -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(member, value)
    return stream.getvalue()


def _request(fixture: dict[str, Any], ticker: str = "SYN") -> ResolutionRequest:
    return ResolutionRequest(
        source_intent_id=fixture["source_intent_id"],
        entered_ticker=ticker.lower(),
        lookup_ticker=ticker,
        provider_policy=ProviderPolicyRef(**fixture["policy"]),
    )


def _result(endpoint: ProviderEndpoint, body: bytes, ordinal: int) -> WireCallResult:
    return WireCallResult(
        body=body,
        attempts=(
            ProviderCallAttempt(
                provider_call_id=f"CALL-{ordinal:03d}",
                endpoint_id=endpoint.value,
                retry_ordinal=0,
                retrieval_instant=NOW + timedelta(seconds=ordinal),
                success=True,
                safe_response_metadata=SafeResponseMetadata(
                    status_family=2,
                    byte_count=len(body),
                    endpoint_id=endpoint.value,
                    provider_request_id=f"REQ-{ordinal:03d}",
                    rate_limit_remaining=99,
                ),
                raw_response_digest="sha256-" + sha256(body).hexdigest(),
            ),
        ),
    )


class FixtureClient:
    def __init__(self, results: dict[ProviderEndpoint, WireCallResult]) -> None:
        self.results = results
        self.calls: list[tuple[ProviderEndpoint, dict[str, object]]] = []

    def call(self, endpoint: ProviderEndpoint, **kwargs: object) -> WireCallResult:
        self.calls.append((endpoint, kwargs))
        return self.results[endpoint]


def _resolver(fixture: dict[str, Any]) -> tuple[OpenFigiTiingoResolver, FixtureClient]:
    openfigi = json.dumps(fixture["openfigi_common"], separators=(",", ":")).encode()
    catalog = _zip_csv(fixture["tiingo_catalog_csv"])
    metadata = json.dumps(fixture["tiingo_metadata"], separators=(",", ":")).encode()
    client = FixtureClient(
        {
            ProviderEndpoint.OPENFIGI_MAPPING: _result(
                ProviderEndpoint.OPENFIGI_MAPPING, openfigi, 1
            ),
            ProviderEndpoint.TIINGO_CATALOG: _result(ProviderEndpoint.TIINGO_CATALOG, catalog, 2),
            ProviderEndpoint.TIINGO_METADATA: _result(
                ProviderEndpoint.TIINGO_METADATA, metadata, 3
            ),
        }
    )
    return OpenFigiTiingoResolver(
        ProviderPolicyRef(**fixture["policy"]),
        client,
        lambda: "synthetic-token",
    ), client


def test_exact_common_stock_resolution_retains_two_source_lineage(
    m2_001_fixture: dict[str, Any],
) -> None:
    resolver, client = _resolver(m2_001_fixture)

    record = resolver.resolve(_request(m2_001_fixture))

    assert record.security_id == "OPENFIGI:BBG000SYN002"
    assert record.stable_provider_identifier == "BBG000SYN002"
    assert record.figi == "BBG000SYN001"
    assert record.composite_figi == "BBG000SYN002"
    assert record.share_class_figi == "BBG001SYN003"
    assert record.provider_symbol == "SYN"
    assert record.exchange == "NASDAQ"
    assert record.currency == "USD"
    assert record.provider_resolution_id.startswith("sha256-")
    assert [row.source_id for row in record.source_evidence] == [
        "OPENFIGI_V3_MAPPING",
        "TIINGO_EOD_V1_METADATA_CATALOG",
    ]
    openfigi_source, tiingo_source = record.source_evidence
    assert [row.endpoint_id for row in openfigi_source.endpoint_evidence] == ["OPENFIGI_V3_MAPPING"]
    assert [row.endpoint_id for row in tiingo_source.endpoint_evidence] == [
        "TIINGO_EOD_V1_CATALOG",
        "TIINGO_EOD_V1_METADATA",
    ]
    openfigi_endpoint = openfigi_source.endpoint_evidence[0]
    catalog_endpoint, metadata_endpoint = tiingo_source.endpoint_evidence
    assert openfigi_endpoint.endpoint_schema_version == "OPENFIGI_V3_MAPPING_RESPONSE_V1"
    assert catalog_endpoint.endpoint_schema_version == "TIINGO_EOD_V1_CATALOG_RESPONSE_V1"
    assert metadata_endpoint.endpoint_schema_version == "TIINGO_EOD_V1_METADATA_RESPONSE_V1"
    assert dict(openfigi_endpoint.accepted_values) == {
        "composite_figi": "BBG000SYN002",
        "exchange_code": "US",
        "figi": "BBG000SYN001",
        "market_sector": "Equity",
        "name": "Synthetic Alpha Incorporated",
        "security_type": "Common Stock",
        "security_type2": "Common Stock",
        "share_class_figi": "BBG001SYN003",
        "ticker": "SYN",
    }
    assert dict(catalog_endpoint.accepted_values) == {
        "asset_type": "Stock",
        "currency": "USD",
        "effective_from": "2001-01-02",
        "effective_to": "2026-08-07",
        "exchange": "NASDAQ",
        "ticker": "SYN",
    }
    assert dict(metadata_endpoint.accepted_values) == {
        "effective_from": "2001-01-02",
        "effective_to": "2026-08-07",
        "exchange": "NASDAQ",
        "name": "Synthetic Alpha Incorporated",
        "ticker": "SYN",
    }
    assert (
        openfigi_endpoint.response_digest
        == client.results[ProviderEndpoint.OPENFIGI_MAPPING].attempts[-1].raw_response_digest
    )
    assert (
        catalog_endpoint.response_digest
        == client.results[ProviderEndpoint.TIINGO_CATALOG].attempts[-1].raw_response_digest
    )
    assert (
        metadata_endpoint.response_digest
        == client.results[ProviderEndpoint.TIINGO_METADATA].attempts[-1].raw_response_digest
    )
    assert tiingo_source.response_digest == canonical_sha256_id(
        [row.canonical_payload() for row in tiingo_source.endpoint_evidence]
    )
    assert tiingo_source.retrieval_instant == metadata_endpoint.retrieval_instant
    assert record.response_digest == canonical_sha256_id(
        [row.canonical_payload() for row in record.source_evidence]
    )
    assert record.retrieval_instant == metadata_endpoint.retrieval_instant
    assert (
        ResolutionSourceEvidence(
            source_id=tiingo_source.source_id,
            source_version=tiingo_source.source_version,
            endpoint_schema_version=tiingo_source.endpoint_schema_version,
            retrieval_instant=tiingo_source.retrieval_instant,
            response_digest=tiingo_source.response_digest,
            endpoint_evidence=tuple(reversed(tiingo_source.endpoint_evidence)),
        )
        == tiingo_source
    )
    sent_payload = client.calls[0][1]["json_body"]
    assert sent_payload == [
        {
            "idType": "TICKER",
            "idValue": "SYN",
            "exchCode": "US",
            "marketSecDes": "Equity",
        }
    ]
    for prohibited in ("amount", "weight", "analytics", "result", "token", "path"):
        assert prohibited not in repr(sent_payload).lower()


def test_retained_endpoint_values_cannot_contradict_accepted_resolution(
    m2_001_fixture: dict[str, Any],
) -> None:
    resolver, _ = _resolver(m2_001_fixture)
    record = resolver.resolve(_request(m2_001_fixture))
    openfigi_source, tiingo_source = record.source_evidence
    catalog_endpoint, metadata_endpoint = tiingo_source.endpoint_evidence
    tampered_catalog = replace(
        catalog_endpoint,
        accepted_values=tuple(
            (name, "NYSE" if name == "exchange" else value)
            for name, value in catalog_endpoint.accepted_values
        ),
    )
    tampered_endpoints = (tampered_catalog, metadata_endpoint)
    tampered_tiingo_source = replace(
        tiingo_source,
        response_digest=canonical_sha256_id(
            [row.canonical_payload() for row in tampered_endpoints]
        ),
        endpoint_evidence=tampered_endpoints,
    )
    tampered_sources = (openfigi_source, tampered_tiingo_source)

    with pytest.raises(AcquisitionContractError) as captured:
        replace(
            record,
            response_digest=canonical_sha256_id(
                [row.canonical_payload() for row in tampered_sources]
            ),
            source_evidence=tampered_sources,
        )

    assert captured.value.code == FailureCode("RESOLUTION_RECORD_INVALID")
    assert captured.value.field == "endpoint_evidence"


def test_exact_policy_record_reconstruction_cannot_omit_figis_or_endpoint_evidence(
    m2_001_fixture: dict[str, Any],
) -> None:
    resolver, _ = _resolver(m2_001_fixture)
    record = resolver.resolve(_request(m2_001_fixture))

    with pytest.raises(AcquisitionContractError) as missing_evidence:
        replace(record, source_evidence=())
    assert missing_evidence.value.code == FailureCode("RESOLUTION_RECORD_INVALID")
    assert missing_evidence.value.field == "endpoint_evidence"

    with pytest.raises(AcquisitionContractError) as missing_figi:
        replace(record, figi=None)
    assert missing_figi.value.code == FailureCode("RESOLUTION_RECORD_INVALID")
    assert missing_figi.value.field == "openfigi_identity"


def test_missing_operational_token_fails_before_any_provider_call(
    m2_001_fixture: dict[str, Any],
) -> None:
    _, client = _resolver(m2_001_fixture)

    def unavailable_token() -> str:
        raise RuntimeError("credential unavailable")

    resolver = OpenFigiTiingoResolver(
        ProviderPolicyRef(**m2_001_fixture["policy"]),
        client,
        unavailable_token,
    )

    with pytest.raises(RuntimeError, match="credential unavailable"):
        resolver.resolve(_request(m2_001_fixture))

    assert client.calls == []


def test_share_class_translations_remain_explicit() -> None:
    assert tiingo_symbol("BRK.B") == "BRK-B"
    assert openfigi_symbol("BRK.B") == "BRK/B"


@pytest.mark.parametrize(
    ("security_type", "security_type2"),
    [
        ("ADR", "Depositary Receipt"),
        ("Preferred Stock", "Preferred Stock"),
        ("Closed-End Fund", "Closed-End Fund"),
        ("ETP", "ETF"),
        ("ETN", "ETN"),
        ("Warrant", "Warrant"),
        ("Common Stock", "Unknown"),
    ],
)
def test_openfigi_taxonomy_fails_closed(
    m2_001_fixture: dict[str, Any],
    security_type: str,
    security_type2: str,
) -> None:
    payload = json.loads(json.dumps(m2_001_fixture["openfigi_common"]))
    payload[0]["data"][0]["securityType"] = security_type
    payload[0]["data"][0]["securityType2"] = security_type2

    with pytest.raises(AcquisitionContractError) as captured:
        parse_openfigi_mapping(json.dumps(payload).encode(), "SYN")
    assert captured.value.code == FailureCode("RESOLUTION_INSTRUMENT_UNSUPPORTED")


def test_openfigi_missing_or_ambiguous_identity_fails(m2_001_fixture: dict[str, Any]) -> None:
    payload = json.loads(json.dumps(m2_001_fixture["openfigi_common"]))
    payload[0]["data"][0]["compositeFIGI"] = None
    with pytest.raises(AcquisitionContractError) as missing:
        parse_openfigi_mapping(json.dumps(payload).encode(), "SYN")
    assert missing.value.code == FailureCode("RESOLUTION_IDENTITY_INVALID")

    payload = json.loads(json.dumps(m2_001_fixture["openfigi_common"]))
    payload[0]["data"].append(dict(payload[0]["data"][0]))
    with pytest.raises(AcquisitionContractError) as ambiguous:
        parse_openfigi_mapping(json.dumps(payload).encode(), "SYN")
    assert ambiguous.value.code == FailureCode("RESOLUTION_AMBIGUOUS")


def test_catalog_duplicate_symbol_and_metadata_disagreement_fail(
    m2_001_fixture: dict[str, Any],
) -> None:
    duplicate = (
        m2_001_fixture["tiingo_catalog_csv"] + "SYN,NASDAQ,Stock,USD,2020-01-01,2026-08-07\n"
    )
    with pytest.raises(AcquisitionContractError) as discontinuous:
        parse_tiingo_catalog(_zip_csv(duplicate), "SYN")
    assert discontinuous.value.code == FailureCode("RESOLUTION_HISTORY_DISCONTINUOUS")

    catalog = parse_tiingo_catalog(_zip_csv(m2_001_fixture["tiingo_catalog_csv"]), "SYN")
    metadata = dict(m2_001_fixture["tiingo_metadata"])
    metadata["exchangeCode"] = "NYSE"
    with pytest.raises(AcquisitionContractError) as inconsistent:
        validate_tiingo_metadata(json.dumps(metadata).encode(), catalog)
    assert inconsistent.value.code == FailureCode("RESOLUTION_SOURCE_INCONSISTENT")


def test_catalog_strictly_validates_requested_rows_after_ignoring_incomplete_others(
    m2_001_fixture: dict[str, Any],
) -> None:
    header, requested, benchmark, trailing = m2_001_fixture["tiingo_catalog_csv"].split("\n")
    del trailing
    catalog = "\n".join(
        (
            header,
            "UNRELATED,,ETF,USD,2026-06-24,2026-08-14",
            requested,
            benchmark,
            "ANOTHER,,Stock,USD,2026-06-01,2026-08-14",
            "",
        )
    )

    selected = parse_tiingo_catalog(_zip_csv(catalog), "SYN")

    assert selected.ticker == "SYN"
    assert selected.exchange == "NASDAQ"

    requested_with_blank_exchange = requested.replace("SYN,NASDAQ", "SYN,")
    malformed_requested = "\n".join(
        (header, "UNRELATED,,ETF,USD,2026-06-24,2026-08-14", requested_with_blank_exchange, "")
    )
    with pytest.raises(AcquisitionContractError) as malformed:
        parse_tiingo_catalog(_zip_csv(malformed_requested), "SYN")
    assert malformed.value.code == FailureCode("PROVIDER_RESPONSE_MALFORMED")


def test_resolver_reaches_metadata_with_incomplete_unrequested_catalog_rows(
    m2_001_fixture: dict[str, Any],
) -> None:
    resolver, client = _resolver(m2_001_fixture)
    header, requested, benchmark, trailing = m2_001_fixture["tiingo_catalog_csv"].split("\n")
    del trailing
    catalog = "\n".join(
        (
            header,
            "UNRELATED,,ETF,USD,2026-06-24,2026-08-14",
            requested,
            benchmark,
            "",
        )
    )
    client.results[ProviderEndpoint.TIINGO_CATALOG] = _result(
        ProviderEndpoint.TIINGO_CATALOG,
        _zip_csv(catalog),
        10,
    )

    record = resolver.resolve(_request(m2_001_fixture))

    assert record.provider_symbol == "SYN"
    assert [endpoint for endpoint, _kwargs in client.calls] == [
        ProviderEndpoint.OPENFIGI_MAPPING,
        ProviderEndpoint.TIINGO_CATALOG,
        ProviderEndpoint.TIINGO_METADATA,
    ]


@pytest.mark.parametrize(
    "unrequested_row",
    (
        ",,ETF,USD,2026-06-24,2026-08-14",
        "UNRELATED,,ETF,USD,2026-06-24",
    ),
)
def test_catalog_still_rejects_unidentifiable_or_structurally_short_rows(
    m2_001_fixture: dict[str, Any],
    unrequested_row: str,
) -> None:
    header, requested, _benchmark, trailing = m2_001_fixture["tiingo_catalog_csv"].split("\n")
    del trailing
    catalog = "\n".join((header, unrequested_row, requested, ""))

    with pytest.raises(AcquisitionContractError) as malformed:
        parse_tiingo_catalog(_zip_csv(catalog), "SYN")

    assert malformed.value.code == FailureCode("PROVIDER_RESPONSE_MALFORMED")


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("assetType", "ETF", "RESOLUTION_INSTRUMENT_UNSUPPORTED"),
        ("priceCurrency", "CAD", "RESOLUTION_CURRENCY_UNSUPPORTED"),
        ("exchange", "OTC", "RESOLUTION_LISTING_UNSUPPORTED"),
    ],
)
def test_tiingo_catalog_support_policy_fails_closed(
    m2_001_fixture: dict[str, Any],
    field: str,
    value: str,
    expected: str,
) -> None:
    resolver, client = _resolver(m2_001_fixture)
    header, first, second, trailing = m2_001_fixture["tiingo_catalog_csv"].split("\n")
    del trailing
    cells = first.split(",")
    column = header.split(",").index(field)
    cells[column] = value
    catalog = "\n".join((header, ",".join(cells), second, ""))
    client.results[ProviderEndpoint.TIINGO_CATALOG] = _result(
        ProviderEndpoint.TIINGO_CATALOG,
        _zip_csv(catalog),
        8,
    )

    with pytest.raises(AcquisitionContractError) as captured:
        resolver.resolve(_request(m2_001_fixture))
    assert captured.value.code == FailureCode(expected)


def test_malformed_and_row_limited_provider_payloads_fail(m2_001_fixture: dict[str, Any]) -> None:
    with pytest.raises(AcquisitionContractError) as malformed:
        parse_openfigi_mapping(b"not-json", "SYN")
    assert malformed.value.code == FailureCode("PROVIDER_RESPONSE_MALFORMED")

    too_many = [m2_001_fixture["tiingo_eod"][0]] * 20_001
    with pytest.raises(AcquisitionContractError) as row_limit:
        validate_tiingo_eod(json.dumps(too_many).encode())
    assert row_limit.value.code == FailureCode("PROVIDER_RESPONSE_ROWS_EXCEEDED")


def test_user_spy_is_rejected_but_pinned_system_benchmark_is_isolated(
    m2_001_fixture: dict[str, Any],
) -> None:
    openfigi = json.dumps(m2_001_fixture["openfigi_spy"], separators=(",", ":")).encode()
    catalog = _zip_csv(m2_001_fixture["tiingo_catalog_csv"])
    metadata = json.dumps(m2_001_fixture["tiingo_spy_metadata"], separators=(",", ":")).encode()
    client = FixtureClient(
        {
            ProviderEndpoint.OPENFIGI_MAPPING: _result(
                ProviderEndpoint.OPENFIGI_MAPPING, openfigi, 1
            ),
            ProviderEndpoint.TIINGO_CATALOG: _result(ProviderEndpoint.TIINGO_CATALOG, catalog, 2),
            ProviderEndpoint.TIINGO_METADATA: _result(
                ProviderEndpoint.TIINGO_METADATA, metadata, 3
            ),
        }
    )
    resolver = OpenFigiTiingoResolver(
        ProviderPolicyRef(**m2_001_fixture["policy"]),
        client,
        lambda: "synthetic-token",
    )

    with pytest.raises(AcquisitionContractError) as user_spy:
        resolver.resolve(_request(m2_001_fixture, "SPY"))
    assert user_spy.value.code == FailureCode("RESOLUTION_INSTRUMENT_UNSUPPORTED")

    benchmark = resolver.resolve_system_benchmark(_request(m2_001_fixture, "SPY"))
    assert benchmark.security_id == "OPENFIGI:BBG000BDTBL9"
    assert benchmark.provider_symbol == "SPY"


def test_schema_failure_reclassifies_successful_http_attempt_with_digest(
    m2_001_fixture: dict[str, Any],
) -> None:
    resolver, client = _resolver(m2_001_fixture)
    client.results[ProviderEndpoint.OPENFIGI_MAPPING] = _result(
        ProviderEndpoint.OPENFIGI_MAPPING,
        b"not-json",
        9,
    )

    with pytest.raises(ResolutionSourceFailure) as captured:
        resolver.resolve(_request(m2_001_fixture))

    assert captured.value.code == FailureCode("RESOLUTION_SOURCE_UNAVAILABLE")
    assert len(captured.value.attempts) == 1
    terminal = captured.value.attempts[-1]
    assert not terminal.success
    assert terminal.failure_code == FailureCode("PROVIDER_RESPONSE_MALFORMED")
    assert terminal.raw_response_digest == "sha256-" + sha256(b"not-json").hexdigest()


class BatchClient:
    def __init__(self, catalog_csv: str) -> None:
        self.catalog = _zip_csv(catalog_csv)
        self.calls: list[tuple[ProviderEndpoint, dict[str, object]]] = []

    def call(self, endpoint: ProviderEndpoint, **kwargs: object) -> WireCallResult:
        self.calls.append((endpoint, kwargs))
        ordinal = len(self.calls)
        if endpoint is ProviderEndpoint.OPENFIGI_MAPPING:
            jobs = kwargs["json_body"]
            assert isinstance(jobs, list)
            payload = []
            for job in jobs:
                assert isinstance(job, dict)
                ticker = job["idValue"]
                assert isinstance(ticker, str)
                number = int(ticker[1:])
                payload.append(
                    {
                        "data": [
                            {
                                "figi": f"FIG{number:09d}",
                                "name": f"Synthetic {ticker}",
                                "ticker": ticker,
                                "exchCode": "US",
                                "compositeFIGI": f"CMP{number:09d}",
                                "securityType": "Common Stock",
                                "marketSector": "Equity",
                                "shareClassFIGI": f"SHR{number:09d}",
                                "securityType2": "Common Stock",
                                "securityDescription": ticker,
                            }
                        ]
                    }
                )
            return _result(endpoint, json.dumps(payload, separators=(",", ":")).encode(), ordinal)
        if endpoint is ProviderEndpoint.TIINGO_CATALOG:
            return _result(endpoint, self.catalog, ordinal)
        if endpoint is ProviderEndpoint.TIINGO_METADATA:
            path_values = kwargs["path_values"]
            assert isinstance(path_values, dict)
            ticker = path_values["ticker"]
            metadata_payload = {
                "ticker": ticker,
                "name": f"Synthetic {ticker}",
                "exchangeCode": "NASDAQ",
                "startDate": "2001-01-02",
                "endDate": "2026-08-07",
            }
            return _result(
                endpoint,
                json.dumps(metadata_payload, separators=(",", ":")).encode(),
                ordinal,
            )
        raise AssertionError("unexpected endpoint")


def test_hundred_symbol_batch_preflights_and_uses_twenty_openfigi_calls(
    m2_001_fixture: dict[str, Any],
) -> None:
    tickers = tuple(f"S{index:03d}" for index in range(100))
    catalog = "ticker,exchange,assetType,priceCurrency,startDate,endDate\n" + "".join(
        f"{ticker},NASDAQ,Stock,USD,2001-01-02,2026-08-07\n" for ticker in tickers
    )
    client = BatchClient(catalog)
    policy = ProviderPolicyRef(**m2_001_fixture["policy"])
    token_reads = 0

    def token_supplier() -> str:
        nonlocal token_reads
        token_reads += 1
        return "synthetic-token"

    resolver = OpenFigiTiingoResolver(policy, client, token_supplier)
    requests = tuple(
        ResolutionRequest(
            source_intent_id=m2_001_fixture["source_intent_id"],
            entered_ticker=ticker.lower(),
            lookup_ticker=ticker,
            provider_policy=policy,
        )
        for ticker in tickers
    )

    with pytest.raises(ProviderTransportError) as insufficient:
        resolver.resolve_batch(requests, openfigi_remaining=19, tiingo_remaining=201)
    assert insufficient.value.code == FailureCode("PROVIDER_QUOTA_INSUFFICIENT")
    assert client.calls == []
    assert token_reads == 0

    records = resolver.resolve_batch(requests, openfigi_remaining=20, tiingo_remaining=201)

    assert len(records) == 100
    assert token_reads == 1
    assert len({record.security_id for record in records}) == 100
    mapping_calls = [call for call in client.calls if call[0] is ProviderEndpoint.OPENFIGI_MAPPING]
    assert len(mapping_calls) == 20
    assert all(len(call[1]["json_body"]) == 5 for call in mapping_calls)  # type: ignore[arg-type]
    assert sum(call[0] is ProviderEndpoint.TIINGO_CATALOG for call in client.calls) == 1
    assert sum(call[0] is ProviderEndpoint.TIINGO_METADATA for call in client.calls) == 100


def test_eod_wire_handoff_validates_schema_and_sends_only_symbol_dates_and_token(
    m2_001_fixture: dict[str, Any],
) -> None:
    resolver, client = _resolver(m2_001_fixture)
    resolution = resolver.resolve(_request(m2_001_fixture))
    eod = json.dumps(m2_001_fixture["tiingo_eod"], separators=(",", ":")).encode()
    client.results[ProviderEndpoint.TIINGO_PRICES] = _result(
        ProviderEndpoint.TIINGO_PRICES,
        eod,
        7,
    )

    result = resolver.fetch_eod(
        resolution,
        datetime(2026, 8, 1, tzinfo=UTC).date(),
        datetime(2026, 8, 7, tzinfo=UTC).date(),
    )

    assert result.body == eod
    endpoint, kwargs = client.calls[-1]
    assert endpoint is ProviderEndpoint.TIINGO_PRICES
    assert kwargs["path_values"] == {"ticker": "SYN"}
    assert kwargs["params"] == {"startDate": "2026-08-01", "endDate": "2026-08-07"}
    assert kwargs["authorization_token"] == "synthetic-token"
    for prohibited in ("amount", "weight", "analytics", "result"):
        assert prohibited not in repr(kwargs).lower()

    client.results[ProviderEndpoint.TIINGO_PRICES] = _result(
        ProviderEndpoint.TIINGO_PRICES,
        b"{}",
        8,
    )
    with pytest.raises(ProviderTransportError) as malformed:
        resolver.fetch_eod(
            resolution,
            datetime(2026, 8, 1, tzinfo=UTC).date(),
            datetime(2026, 8, 7, tzinfo=UTC).date(),
        )
    assert malformed.value.code == FailureCode("PROVIDER_RESPONSE_MALFORMED")
    assert malformed.value.attempts[-1].raw_response_digest == "sha256-" + sha256(b"{}").hexdigest()
