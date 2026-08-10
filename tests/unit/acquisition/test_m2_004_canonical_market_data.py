import json
from datetime import date
from decimal import Decimal
from hashlib import sha256
from typing import Any

import pytest

from equity_risk_engine.acquisition.contracts import (
    AcquisitionRequest,
    ProviderCallAttempt,
    ProviderPolicyRef,
    ProviderResolutionRecord,
    ResolutionEndpointEvidence,
    ResolutionSourceEvidence,
    SafeResponseMetadata,
)
from equity_risk_engine.acquisition.freshness import AcquisitionCorrectionState
from equity_risk_engine.acquisition.market_data import (
    MarketDataSealError,
    SealedTiingoEodResponse,
    build_tiingo_market_data_seal,
)
from equity_risk_engine.acquisition.providers import (
    ProviderEndpoint,
    WireCallResult,
    parse_tiingo_eod_rows,
)
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_VERSION,
    USEquitiesCalendar,
    parse_aware_instant,
)
from equity_risk_engine.domain.quantity_portfolio import QuantityInstrumentType
from equity_risk_engine.domain.vocabulary import FailureCode


def _policy(fixture: dict[str, Any]) -> ProviderPolicyRef:
    return ProviderPolicyRef(**fixture["policy"])


def _resolution(
    m2_001_fixture: dict[str, Any],
    m2_004_fixture: dict[str, Any],
) -> ProviderResolutionRecord:
    values = m2_004_fixture["resolution"]
    retrieval = parse_aware_instant(values["resolution_retrieval"])
    figi = "BBG000SYN001"
    composite_figi = values["stable_provider_identifier"]
    share_class_figi = "BBG001SYN003"
    openfigi_endpoint = ResolutionEndpointEvidence(
        endpoint_id="OPENFIGI_V3_MAPPING",
        endpoint_schema_version="OPENFIGI_V3_MAPPING_RESPONSE_V1",
        retrieval_instant=retrieval,
        response_digest=values["openfigi_response_digest"],
        accepted_values=(
            ("composite_figi", composite_figi),
            ("exchange_code", "US"),
            ("figi", figi),
            ("market_sector", "Equity"),
            ("name", values["security_name"]),
            ("security_type", "Common Stock"),
            ("security_type2", "Common Stock"),
            ("share_class_figi", share_class_figi),
            ("ticker", values["lookup_ticker"]),
        ),
    )
    tiingo_endpoints = (
        ResolutionEndpointEvidence(
            endpoint_id="TIINGO_EOD_V1_CATALOG",
            endpoint_schema_version="TIINGO_EOD_V1_CATALOG_RESPONSE_V1",
            retrieval_instant=retrieval,
            response_digest=values["tiingo_resolution_response_digest"],
            accepted_values=(
                ("asset_type", "Stock"),
                ("currency", "USD"),
                ("effective_from", values["effective_from"]),
                ("effective_to", values["effective_to"]),
                ("exchange", values["exchange"]),
                ("ticker", values["provider_symbol"]),
            ),
        ),
        ResolutionEndpointEvidence(
            endpoint_id="TIINGO_EOD_V1_METADATA",
            endpoint_schema_version="TIINGO_EOD_V1_METADATA_RESPONSE_V1",
            retrieval_instant=retrieval,
            response_digest="sha256-" + "3" * 64,
            accepted_values=(
                ("effective_from", values["effective_from"]),
                ("effective_to", values["effective_to"]),
                ("exchange", values["exchange"]),
                ("name", values["security_name"]),
                ("ticker", values["provider_symbol"]),
            ),
        ),
    )
    evidence = (
        ResolutionSourceEvidence(
            source_id="OPENFIGI_V3_MAPPING",
            source_version="OPENFIGI_V3",
            endpoint_schema_version="OPENFIGI_V3_MAPPING_RESPONSE_V1",
            retrieval_instant=retrieval,
            response_digest=values["openfigi_response_digest"],
            endpoint_evidence=(openfigi_endpoint,),
        ),
        ResolutionSourceEvidence(
            source_id="TIINGO_EOD_V1_METADATA_CATALOG",
            source_version="TIINGO_EOD_V1",
            endpoint_schema_version="TIINGO_EOD_V1_METADATA_CATALOG_V1",
            retrieval_instant=retrieval,
            response_digest=canonical_sha256_id(
                [row.canonical_payload() for row in tiingo_endpoints]
            ),
            endpoint_evidence=tiingo_endpoints,
        ),
    )
    response_digest = canonical_sha256_id([row.canonical_payload() for row in evidence])
    return ProviderResolutionRecord(
        provider="TIINGO_EOD_V1",
        provider_policy_id="TIINGO_EOD_V1",
        resolution_policy_version="OPENFIGI_TIINGO_COMMON_STOCK_RESOLUTION_V1",
        user_ticker=values["user_ticker"],
        lookup_ticker=values["lookup_ticker"],
        provider_symbol=values["provider_symbol"],
        stable_provider_identifier=values["stable_provider_identifier"],
        exchange=values["exchange"],
        currency="USD",
        instrument_type=QuantityInstrumentType.EQUITY,
        active=True,
        security_name=values["security_name"],
        effective_from=date.fromisoformat(values["effective_from"]),
        effective_to=date.fromisoformat(values["effective_to"]),
        retrieval_instant=retrieval,
        response_digest=response_digest,
        security_id=values["security_id"],
        provider_resolution_id=canonical_sha256_id(
            {
                "policy": "OPENFIGI_TIINGO_COMMON_STOCK_RESOLUTION_V1",
                "response_digest": response_digest,
                "security_id": values["security_id"],
            }
        ),
        source_intent_id=m2_001_fixture["source_intent_id"],
        finding_codes=(),
        source_evidence=evidence,
        figi=figi,
        composite_figi=composite_figi,
        share_class_figi=share_class_figi,
    )


def _request(
    m2_001_fixture: dict[str, Any],
    m2_004_fixture: dict[str, Any],
) -> AcquisitionRequest:
    return AcquisitionRequest(
        provider_policy=_policy(m2_001_fixture),
        resolution_records=(_resolution(m2_001_fixture, m2_004_fixture),),
        start_date=date.fromisoformat(m2_004_fixture["start_date"]),
        end_date=date.fromisoformat(m2_004_fixture["end_date"]),
        finalized_session_date=date.fromisoformat(m2_004_fixture["finalized_session_date"]),
        calendar_id=US_EQUITIES_CALENDAR_ID,
        calendar_version=US_EQUITIES_CALENDAR_VERSION,
    )


def _body(rows: list[str]) -> bytes:
    return ("[" + ",".join(rows) + "]").encode()


def _wire(body: bytes, retrieval: str, call_id: str) -> WireCallResult:
    instant = parse_aware_instant(retrieval)
    return WireCallResult(
        body=body,
        attempts=(
            ProviderCallAttempt(
                provider_call_id=call_id,
                endpoint_id=ProviderEndpoint.TIINGO_PRICES.value,
                retry_ordinal=0,
                retrieval_instant=instant,
                success=True,
                safe_response_metadata=SafeResponseMetadata(
                    status_family=2,
                    byte_count=len(body),
                    endpoint_id=ProviderEndpoint.TIINGO_PRICES.value,
                    provider_request_id=f"REQ-{call_id}",
                ),
                raw_response_digest="sha256-" + sha256(body).hexdigest(),
            ),
        ),
    )


def _sealed(
    request: AcquisitionRequest,
    fixture: dict[str, Any],
    rows: list[str],
    *,
    retrieval_key: str,
    call_id: str,
) -> SealedTiingoEodResponse:
    return SealedTiingoEodResponse(
        request.resolution_records[0],
        _wire(_body(rows), fixture[retrieval_key], call_id),
    )


def _assert_code(expected: str, call: Any) -> MarketDataSealError:
    with pytest.raises(MarketDataSealError) as captured:
        call()
    assert captured.value.code == FailureCode(expected)
    return captured.value


def test_exact_rows_raw_seal_and_snapshot_are_order_invariant(
    m2_001_fixture: dict[str, Any],
    m2_004_fixture: dict[str, Any],
) -> None:
    request = _request(m2_001_fixture, m2_004_fixture)
    rows = list(m2_004_fixture["wire_rows"])
    first_response = _sealed(
        request,
        m2_004_fixture,
        rows,
        retrieval_key="first_retrieval",
        call_id="CALL-FIRST",
    )
    first = build_tiingo_market_data_seal(
        request,
        (first_response,),
        acquisition_attempt_id="ACQUISITION-M2-004-FIRST",
        forecast_issued_at=parse_aware_instant(m2_004_fixture["first_forecast_issue"]),
    )
    replay_response = _sealed(
        request,
        m2_004_fixture,
        list(reversed(rows)),
        retrieval_key="replay_retrieval",
        call_id="CALL-REPLAY",
    )
    replay = build_tiingo_market_data_seal(
        request,
        (replay_response,),
        acquisition_attempt_id="ACQUISITION-M2-004-REPLAY",
        forecast_issued_at=parse_aware_instant(m2_004_fixture["replay_forecast_issue"]),
        previous_lineage=first.lineage,
    )

    expected = m2_004_fixture["expected"]
    assert first.canonical_table_digest == expected["canonical_table_digest"]
    assert first.data_vintage_id == expected["data_vintage_id"]
    assert first.market_snapshot.market_snapshot_id == expected["market_snapshot_id"]
    assert first.attempt.canonical_content_digest == expected["canonical_content_digest"]
    assert replay.market_snapshot.market_snapshot_id == first.market_snapshot.market_snapshot_id
    assert replay.canonical_table_digest == first.canonical_table_digest
    assert replay.attempt.canonical_content_digest == first.attempt.canonical_content_digest
    assert replay.attempt.raw_response_digest != first.attempt.raw_response_digest
    assert replay.lineage.correction_state is AcquisitionCorrectionState.UNCHANGED_REPLAY
    assert first.snapshot_payload_digest == first.market_snapshot.market_snapshot_id
    assert first.cache_entry.snapshot_id == first.market_snapshot.market_snapshot_id
    assert "100.00" not in repr(first_response)

    prices = first.market_snapshot.price_observations
    assert [row.trading_date.isoformat() for row in prices] == [
        "2026-07-06",
        "2026-07-07",
        "2026-07-08",
        "2026-07-09",
        "2026-07-10",
    ]
    assert prices[0].close == Decimal("100")
    assert prices[0].adjusted_close == Decimal("49")
    available = parse_aware_instant(m2_004_fixture["provider_finalization"])
    assert all(row.available_at == available for row in prices)
    actions = first.market_snapshot.corporate_actions
    assert [row.action_type.value for row in actions] == ["SPLIT", "CASH_DIVIDEND"]
    assert actions[0].effective_timestamp == USEquitiesCalendar().session(date(2026, 7, 7)).open_at
    assert actions[0].sequence_number == 0
    assert actions[0].split_ratio == Decimal("2")
    assert actions[1].sequence_number == 1
    assert actions[1].cash_dividend_per_post_action_share == Decimal("0.25")


def test_business_correction_creates_new_vintage_snapshot_and_lineage(
    m2_001_fixture: dict[str, Any],
    m2_004_fixture: dict[str, Any],
) -> None:
    request = _request(m2_001_fixture, m2_004_fixture)
    rows = list(m2_004_fixture["wire_rows"])
    first = build_tiingo_market_data_seal(
        request,
        (
            _sealed(
                request,
                m2_004_fixture,
                rows,
                retrieval_key="first_retrieval",
                call_id="CALL-A",
            ),
        ),
        acquisition_attempt_id="ACQUISITION-CORRECTION-A",
        forecast_issued_at=parse_aware_instant(m2_004_fixture["first_forecast_issue"]),
    )
    corrected_rows = [*rows[:-1], m2_004_fixture["corrected_final_row"]]
    corrected = build_tiingo_market_data_seal(
        request,
        (
            _sealed(
                request,
                m2_004_fixture,
                corrected_rows,
                retrieval_key="correction_retrieval",
                call_id="CALL-B",
            ),
        ),
        acquisition_attempt_id="ACQUISITION-CORRECTION-B",
        forecast_issued_at=parse_aware_instant(m2_004_fixture["correction_forecast_issue"]),
        previous_lineage=first.lineage,
    )

    assert corrected.lineage.correction_state is AcquisitionCorrectionState.CORRECTION
    assert corrected.lineage.previous_snapshot_id == first.market_snapshot.market_snapshot_id
    assert corrected.market_snapshot.market_snapshot_id != first.market_snapshot.market_snapshot_id
    assert corrected.data_vintage_id != first.data_vintage_id
    assert corrected.attempt.canonical_content_digest != first.attempt.canonical_content_digest
    assert (
        corrected.market_snapshot.price_observations[-1].source_revision_id
        != first.market_snapshot.price_observations[-1].source_revision_id
    )


@pytest.mark.parametrize(
    ("row_indexes", "expected"),
    [
        ([], "PROVIDER_HISTORY_MISSING"),
        ([0, 1, 2, 3], "PROVIDER_FINALIZED_SESSION_MISSING"),
        ([0, 1, 1, 2, 3, 4], "PROVIDER_RESPONSE_DUPLICATE"),
    ],
)
def test_missing_finalized_history_and_duplicate_dates_fail_closed(
    m2_001_fixture: dict[str, Any],
    m2_004_fixture: dict[str, Any],
    row_indexes: list[int],
    expected: str,
) -> None:
    request = _request(m2_001_fixture, m2_004_fixture)
    source = m2_004_fixture["wire_rows"]
    selected = [source[index] for index in row_indexes]
    response = _sealed(
        request,
        m2_004_fixture,
        selected,
        retrieval_key="first_retrieval",
        call_id="CALL-MISSING",
    )
    _assert_code(
        expected,
        lambda: build_tiingo_market_data_seal(
            request,
            (response,),
            acquisition_attempt_id="ACQUISITION-MISSING",
            forecast_issued_at=parse_aware_instant(m2_004_fixture["first_forecast_issue"]),
        ),
    )


def test_out_of_scope_invalid_adjustment_and_raw_tamper_are_rejected(
    m2_001_fixture: dict[str, Any],
    m2_004_fixture: dict[str, Any],
) -> None:
    request = _request(m2_001_fixture, m2_004_fixture)
    rows = list(m2_004_fixture["wire_rows"])
    outside = json.loads(rows[-1])
    outside["date"] = "2026-07-13T00:00:00.000Z"
    outside_row = json.dumps(outside, separators=(",", ":"))
    _assert_code(
        "PROVIDER_RESPONSE_OUT_OF_SCOPE",
        lambda: build_tiingo_market_data_seal(
            request,
            (
                _sealed(
                    request,
                    m2_004_fixture,
                    [*rows, outside_row],
                    retrieval_key="first_retrieval",
                    call_id="CALL-OUTSIDE",
                ),
            ),
            acquisition_attempt_id="ACQUISITION-OUTSIDE",
            forecast_issued_at=parse_aware_instant(m2_004_fixture["first_forecast_issue"]),
        ),
    )

    invalid = rows[-1].replace('"adjClose":51.22', '"adjClose":-51.22')
    with pytest.raises(Exception) as invalid_error:
        parse_tiingo_eod_rows(_body([invalid]))
    assert getattr(invalid_error.value, "code", None) == FailureCode(
        "PROVIDER_ADJUSTMENT_INCONSISTENT"
    )

    sealed = _sealed(
        request,
        m2_004_fixture,
        rows,
        retrieval_key="first_retrieval",
        call_id="CALL-TAMPER",
    )
    object.__setattr__(sealed, "body", sealed.body + b" ")
    _assert_code("ACQUISITION_RAW_RESPONSE_TAMPERED", sealed.require_valid)


def test_parser_preserves_exact_decimal_tokens_and_rejects_duplicate_json_keys(
    m2_004_fixture: dict[str, Any],
) -> None:
    row = parse_tiingo_eod_rows(_body([m2_004_fixture["wire_rows"][3]]))[0]
    assert row.adjusted_open == Decimal("50.08564453125")
    duplicate_key = m2_004_fixture["wire_rows"][0].replace(
        '"close":100.00',
        '"close":100.00,"close":101.00',
    )
    with pytest.raises(Exception) as duplicate:
        parse_tiingo_eod_rows(_body([duplicate_key]))
    assert getattr(duplicate.value, "code", None) == FailureCode("PROVIDER_RESPONSE_MALFORMED")
