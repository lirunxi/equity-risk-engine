from dataclasses import FrozenInstanceError
from datetime import date
from typing import Any

import pytest

from equity_risk_engine.acquisition.contracts import (
    AcquisitionContractError,
    AcquisitionRecordType,
    AcquisitionRequest,
    CanonicalAcquisitionRecord,
    CompletedAcquisitionAttempt,
    FailedAcquisitionAttempt,
    ProviderInstrumentClass,
    ProviderPolicyRef,
    ProviderResolutionCandidate,
    ResolutionRequest,
    SafeResponseMetadata,
    resolve_candidate,
    resolve_retail_portfolio,
    select_provider_finalized_session,
    sha256_bytes_id,
)
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_VERSION,
    parse_aware_instant,
)
from equity_risk_engine.domain.portfolio_intent import RetailPortfolioIntent, RetailWeightRow
from equity_risk_engine.domain.quantity_portfolio import QuantityInstrumentType
from equity_risk_engine.domain.vocabulary import FailureCode, FindingCode


def _policy(fixture: dict[str, Any]) -> ProviderPolicyRef:
    return ProviderPolicyRef(**fixture["provider_policy"])


def _candidate(
    fixture: dict[str, Any],
    key: str = "exact_candidate",
    mutations: dict[str, object] | None = None,
    **overrides: object,
) -> ProviderResolutionCandidate:
    values = dict(fixture[key])
    values["instrument_class"] = ProviderInstrumentClass(values["instrument_class"])
    values["effective_from"] = date.fromisoformat(values["effective_from"])
    values["effective_to"] = date.fromisoformat(values["effective_to"])
    values["retrieval_instant"] = parse_aware_instant(values["retrieval_instant"])
    values["provider"] = "SYNTHETIC_EOD"
    if mutations is not None:
        values.update(mutations)
    values.update(overrides)
    return ProviderResolutionCandidate(**values)


def _request(fixture: dict[str, Any], ticker: str = "AAA") -> ResolutionRequest:
    return ResolutionRequest(
        source_intent_id="sha256-" + "1" * 64,
        entered_ticker=ticker.lower(),
        lookup_ticker=ticker,
        provider_policy=_policy(fixture),
    )


def _assert_code(expected: str, call: Any) -> AcquisitionContractError:
    with pytest.raises(AcquisitionContractError) as captured:
        call()
    assert captured.value.code == FailureCode(expected)
    return captured.value


def test_exact_resolution_retains_provider_evidence(m1_005_fixture: dict[str, Any]) -> None:
    request = _request(m1_005_fixture)
    record = resolve_candidate(request, (_candidate(m1_005_fixture),))

    assert record.user_ticker == "aaa"
    assert record.provider_symbol == "AAA"
    assert record.stable_provider_identifier == "PERMA-AAA"
    assert record.instrument_type is QuantityInstrumentType.EQUITY
    assert record.security_id == "SECURITY-AAA"
    assert record.provider_resolution_id == "RESOLUTION-AAA-V1"
    assert record.source_intent_id == request.source_intent_id
    assert record.finding_codes == ()


def test_complex_etf_retains_warning(m1_005_fixture: dict[str, Any]) -> None:
    request = _request(m1_005_fixture, "LEV")
    record = resolve_candidate(
        request,
        (_candidate(m1_005_fixture, "complex_etf_candidate"),),
    )

    assert record.instrument_type is QuantityInstrumentType.ETF
    assert record.finding_codes == (FindingCode("COMPLEX_ETF_PATH_DEPENDENCE_WARNING"),)


def test_ambiguous_missing_and_policy_mismatch_fail(m1_005_fixture: dict[str, Any]) -> None:
    request = _request(m1_005_fixture)
    candidate = _candidate(m1_005_fixture)

    _assert_code("RESOLUTION_NOT_FOUND", lambda: resolve_candidate(request, ()))
    _assert_code(
        "RESOLUTION_AMBIGUOUS",
        lambda: resolve_candidate(request, (candidate, candidate)),
    )
    _assert_code(
        "RESOLUTION_PROVIDER_MISMATCH",
        lambda: resolve_candidate(request, (_candidate(m1_005_fixture, provider="OTHER"),)),
    )


def test_resolution_failure_matrix_is_fail_closed(m1_005_fixture: dict[str, Any]) -> None:
    request = _request(m1_005_fixture)
    cases: dict[str, dict[str, object]] = {
        "inactive": {"active": False},
        "non_us": {"us_listed": False},
        "non_usd": {"currency": "CAD"},
        "unsupported_type": {"instrument_class": ProviderInstrumentClass.ADR},
        "discontinuous": {"history_continuous": False},
        "inconsistent": {"metadata_consistent": False},
    }
    for name, expected in m1_005_fixture["resolution_failures"]:
        _assert_code(
            expected,
            lambda name=name: resolve_candidate(
                request,
                (_candidate(m1_005_fixture, mutations=cases[name]),),
            ),
        )


def test_provider_finalization_cutoff_selects_before_at_and_weekend_sessions(
    m1_005_fixture: dict[str, Any],
) -> None:
    values = m1_005_fixture["finalization_cutoff"]

    before = select_provider_finalized_session(
        parse_aware_instant(values["immediately_before"]),
        values["policy_id"],
    )
    at_cutoff = select_provider_finalized_session(
        parse_aware_instant(values["at_cutoff"]),
        values["policy_id"],
    )
    weekend = select_provider_finalized_session(
        parse_aware_instant(values["weekend_observation"]),
        values["policy_id"],
    )

    assert before.session_date == date.fromisoformat(values["expected_before_session"])
    assert at_cutoff.session_date == date.fromisoformat(values["expected_at_session"])
    assert weekend.session_date == date.fromisoformat(values["expected_weekend_session"])
    _assert_code(
        "ACQUISITION_CUTOFF_POLICY_INVALID",
        lambda: select_provider_finalized_session(
            parse_aware_instant(values["at_cutoff"]),
            "UNKNOWN_POLICY",
        ),
    )


def _resolved_records(fixture: dict[str, Any]) -> tuple[Any, ...]:
    return (
        resolve_candidate(_request(fixture), (_candidate(fixture),)),
        resolve_candidate(
            _request(fixture, "LEV"),
            (_candidate(fixture, "complex_etf_candidate"),),
        ),
    )


def _acquisition_request(fixture: dict[str, Any], records: tuple[Any, ...]) -> AcquisitionRequest:
    values = fixture["acquisition"]
    return AcquisitionRequest(
        provider_policy=_policy(fixture),
        resolution_records=records,
        start_date=date.fromisoformat(values["start_date"]),
        end_date=date.fromisoformat(values["end_date"]),
        finalized_session_date=date.fromisoformat(values["finalized_session_date"]),
        calendar_id=US_EQUITIES_CALENDAR_ID,
        calendar_version=US_EQUITIES_CALENDAR_VERSION,
    )


def _canonical_records(fixture: dict[str, Any]) -> tuple[CanonicalAcquisitionRecord, ...]:
    return tuple(
        CanonicalAcquisitionRecord(
            record_type=AcquisitionRecordType(row[0]),
            security_id=row[1],
            observation_date=date.fromisoformat(row[2]),
            source_revision_id=row[3],
            business_value_digest=row[4],
        )
        for row in fixture["acquisition"]["canonical_records"]
    )


def test_request_identity_is_order_independent_and_provider_only(
    m1_005_fixture: dict[str, Any],
) -> None:
    records = _resolved_records(m1_005_fixture)
    first = _acquisition_request(m1_005_fixture, records)
    reordered = _acquisition_request(m1_005_fixture, tuple(reversed(records)))

    assert first.acquisition_request_id == reordered.acquisition_request_id
    assert first.acquisition_request_id == m1_005_fixture["acquisition"]["expected_request_id"]
    assert first.canonical_payload() == reordered.canonical_payload()
    payload = first.canonical_payload()
    for prohibited in ("portfolio_amount", "weight", "analytics", "credential", "token"):
        assert prohibited not in repr(payload).lower()


def test_attempt_raw_digest_preserves_bytes_while_content_is_order_invariant(
    m1_005_fixture: dict[str, Any],
) -> None:
    request = _acquisition_request(m1_005_fixture, _resolved_records(m1_005_fixture))
    records = _canonical_records(m1_005_fixture)
    response_one = m1_005_fixture["acquisition"]["raw_response_one"].encode()
    response_two = m1_005_fixture["acquisition"]["raw_response_permuted"].encode()
    metadata = SafeResponseMetadata(status_family=2, byte_count=len(response_one))
    first = CompletedAcquisitionAttempt(
        acquisition_attempt_id="ACQUISITION-ATTEMPT-001",
        request=request,
        retrieval_instant=parse_aware_instant("2026-11-27T18:06:00Z"),
        safe_response_metadata=metadata,
        raw_response=response_one,
        canonical_records=records,
        retry_ordinal=0,
    )
    second = CompletedAcquisitionAttempt(
        acquisition_attempt_id="ACQUISITION-ATTEMPT-002",
        request=request,
        retrieval_instant=parse_aware_instant("2026-11-27T18:07:00Z"),
        safe_response_metadata=SafeResponseMetadata(status_family=2, byte_count=len(response_two)),
        raw_response=response_two,
        canonical_records=tuple(reversed(records)),
        retry_ordinal=1,
    )

    assert first.acquisition_request_id == second.acquisition_request_id
    assert first.acquisition_attempt_id != second.acquisition_attempt_id
    assert first.raw_response_digest != second.raw_response_digest
    assert first.canonical_content_digest == second.canonical_content_digest
    assert first.raw_response_digest == sha256_bytes_id(response_one)
    assert not hasattr(first, "raw_response")

    with pytest.raises(FrozenInstanceError):
        first.retry_ordinal = 9  # type: ignore[misc]


def test_attempt_identity_and_metadata_fail_closed(m1_005_fixture: dict[str, Any]) -> None:
    request = _acquisition_request(m1_005_fixture, _resolved_records(m1_005_fixture))
    records = _canonical_records(m1_005_fixture)
    metadata = SafeResponseMetadata(status_family=2, byte_count=1)

    _assert_code(
        "ACQUISITION_ATTEMPT_ID_INVALID",
        lambda: CompletedAcquisitionAttempt(
            acquisition_attempt_id=request.acquisition_request_id,
            request=request,
            retrieval_instant=parse_aware_instant("2026-11-27T18:06:00Z"),
            safe_response_metadata=metadata,
            raw_response=b"x",
            canonical_records=records,
            retry_ordinal=0,
        ),
    )
    _assert_code(
        "ACQUISITION_RESPONSE_METADATA_INVALID",
        lambda: SafeResponseMetadata(status_family=2, byte_count=-1),
    )


def test_aliases_resolving_to_one_security_fail_without_aggregation(
    m1_005_fixture: dict[str, Any],
) -> None:
    policy = _policy(m1_005_fixture)
    candidate = _candidate(m1_005_fixture)

    class DuplicateResolver:
        provider_policy = policy

        def resolve(self, request: ResolutionRequest) -> Any:
            return resolve_candidate(request, (candidate,))

    intent = RetailPortfolioIntent(
        "100",
        (RetailWeightRow("AAA", "0.5"), RetailWeightRow("ALIAS", "0.5")),
    )
    _assert_code(
        "RESOLUTION_DUPLICATE_SECURITY",
        lambda: resolve_retail_portfolio(intent, DuplicateResolver()),
    )


def test_faulty_resolver_cannot_bypass_supported_record_invariants(
    m1_005_fixture: dict[str, Any],
) -> None:
    policy = _policy(m1_005_fixture)
    intent = RetailPortfolioIntent("100", (RetailWeightRow("aaa", "1"),))
    request = ResolutionRequest(
        source_intent_id=intent.source_intent_id,
        entered_ticker="aaa",
        lookup_ticker="AAA",
        provider_policy=policy,
    )
    corrupt = resolve_candidate(request, (_candidate(m1_005_fixture),))
    object.__setattr__(corrupt, "active", False)

    class CorruptResolver:
        provider_policy = policy

        def resolve(self, request: ResolutionRequest) -> Any:
            return corrupt

    _assert_code(
        "RESOLUTION_RECORD_INVALID",
        lambda: resolve_retail_portfolio(intent, CorruptResolver()),
    )


def test_failed_attempt_is_retained_before_successful_retry(
    m1_005_fixture: dict[str, Any],
) -> None:
    request = _acquisition_request(m1_005_fixture, _resolved_records(m1_005_fixture))
    failure = FailedAcquisitionAttempt(
        acquisition_attempt_id="ACQUISITION-ATTEMPT-FAILED",
        request=request,
        retrieval_instant=parse_aware_instant("2026-11-27T18:06:00Z"),
        failure_code=FailureCode("PROVIDER_TIMEOUT"),
        remediation_code=FailureCode("RETRY_UNDER_POLICY"),
        retry_ordinal=0,
    )
    response = b"recovered"
    success = CompletedAcquisitionAttempt(
        acquisition_attempt_id="ACQUISITION-ATTEMPT-SUCCESS",
        request=request,
        retrieval_instant=parse_aware_instant("2026-11-27T18:07:00Z"),
        safe_response_metadata=SafeResponseMetadata(
            status_family=2,
            byte_count=len(response),
        ),
        raw_response=response,
        canonical_records=_canonical_records(m1_005_fixture),
        retry_ordinal=1,
    )

    assert failure.acquisition_request_id == success.acquisition_request_id
    assert failure.acquisition_attempt_id != success.acquisition_attempt_id
    assert failure.failure_code == FailureCode("PROVIDER_TIMEOUT")
    assert failure.raw_response_digest is None
