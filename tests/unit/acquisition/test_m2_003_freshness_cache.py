from dataclasses import fields, replace
from datetime import date
from typing import Any, cast

import pytest

from equity_risk_engine.acquisition.contracts import (
    AcquisitionRecordType,
    AcquisitionRequest,
    CanonicalAcquisitionRecord,
    CompletedAcquisitionAttempt,
    FailedAcquisitionAttempt,
    ProviderInstrumentClass,
    ProviderPolicyRef,
    ProviderResolutionCandidate,
    ProviderResolutionRecord,
    ResolutionRequest,
    SafeResponseMetadata,
    provider_finalization_instant,
    resolve_candidate,
    select_provider_finalized_session,
    sha256_bytes_id,
)
from equity_risk_engine.acquisition.freshness import (
    STALE_CACHE_MAX_AGE_POLICY_ID,
    AcquisitionCorrectionState,
    CacheFreshnessError,
    NetworkSnapshotLineage,
    SealedSnapshotCacheEntry,
    build_stale_cache_candidate,
    stale_cache_consent_expiry,
)
from equity_risk_engine.application.workflow import (
    AnalysisWorkflow,
    WorkflowContractError,
    WorkflowState,
)
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_VERSION,
    USEquitiesCalendar,
    parse_aware_instant,
)
from equity_risk_engine.domain.provenance import ForecastEvidenceState, ForecastTiming
from equity_risk_engine.domain.vocabulary import FailureCode


def _policy(fixture: dict[str, Any]) -> ProviderPolicyRef:
    return ProviderPolicyRef(**fixture["provider_policy"])


def _resolution(fixture: dict[str, Any]) -> ProviderResolutionRecord:
    policy = _policy(fixture)
    values = dict(fixture["exact_candidate"])
    values.update(
        instrument_class=ProviderInstrumentClass(values["instrument_class"]),
        effective_from=date.fromisoformat(values["effective_from"]),
        effective_to=date.fromisoformat(values["effective_to"]),
        retrieval_instant=parse_aware_instant(values["retrieval_instant"]),
        provider=policy.provider,
    )
    request = ResolutionRequest(
        source_intent_id="sha256-" + "1" * 64,
        entered_ticker="aaa",
        lookup_ticker="AAA",
        provider_policy=policy,
    )
    return resolve_candidate(request, (ProviderResolutionCandidate(**values),))


def _request(
    fixture: dict[str, Any],
    *,
    finalized_session: date,
    end_date: date,
) -> AcquisitionRequest:
    return AcquisitionRequest(
        provider_policy=_policy(fixture),
        resolution_records=(_resolution(fixture),),
        start_date=date(2026, 11, 25),
        end_date=end_date,
        finalized_session_date=finalized_session,
        calendar_id=US_EQUITIES_CALENDAR_ID,
        calendar_version=US_EQUITIES_CALENDAR_VERSION,
    )


def _record(*, corrected: bool = False) -> CanonicalAcquisitionRecord:
    return CanonicalAcquisitionRecord(
        record_type=AcquisitionRecordType.PRICE,
        security_id="SECURITY-AAA",
        observation_date=date(2026, 11, 27),
        source_revision_id="REV-2" if corrected else "REV-1",
        business_value_digest="sha256-" + ("d" if corrected else "c") * 64,
    )


def _completed(
    request: AcquisitionRequest,
    *,
    attempt_id: str,
    retrieval: str,
    corrected: bool = False,
) -> CompletedAcquisitionAttempt:
    raw = b"corrected-provider-response" if corrected else b"original-provider-response"
    return CompletedAcquisitionAttempt(
        acquisition_attempt_id=attempt_id,
        request=request,
        retrieval_instant=parse_aware_instant(retrieval),
        safe_response_metadata=SafeResponseMetadata(status_family=2, byte_count=len(raw)),
        raw_response=raw,
        canonical_records=(_record(corrected=corrected),),
        retry_ordinal=0,
    )


def _failed(
    request: AcquisitionRequest,
    fixture: dict[str, Any],
    *,
    attempt_id: str = "ACQUISITION-FRESH-FAILED",
    retrieval: str = "2026-12-03T01:16:00Z",
) -> FailedAcquisitionAttempt:
    return FailedAcquisitionAttempt(
        acquisition_attempt_id=attempt_id,
        request=request,
        retrieval_instant=parse_aware_instant(retrieval),
        failure_code=FailureCode(fixture["failure_code"]),
        remediation_code=FailureCode(fixture["remediation_code"]),
        retry_ordinal=0,
    )


def _cache_setup(
    m1_fixture: dict[str, Any],
    m2_fixture: dict[str, Any],
) -> tuple[
    bytes,
    AcquisitionRequest,
    NetworkSnapshotLineage,
    SealedSnapshotCacheEntry,
    AcquisitionRequest,
    FailedAcquisitionAttempt,
]:
    cached_request = _request(
        m1_fixture,
        finalized_session=date.fromisoformat(m2_fixture["cached_session"]),
        end_date=date.fromisoformat(m2_fixture["cached_session"]),
    )
    payload = m2_fixture["snapshot_payload"].encode("utf-8")
    lineage = NetworkSnapshotLineage(
        request=cached_request,
        attempt=_completed(
            cached_request,
            attempt_id="ACQUISITION-CACHED-SUCCESS",
            retrieval=m2_fixture["cached_retrieval"],
        ),
        snapshot_id=sha256_bytes_id(payload),
        cutoff_policy_id=m2_fixture["cutoff_policy_id"],
    )
    entry = SealedSnapshotCacheEntry.from_lineage(
        lineage,
        price_provider=cached_request.provider_policy.provider,
        corporate_action_provider=cached_request.provider_policy.provider,
        complete=True,
        valid=True,
        sealed=True,
    )
    fresh_request = _request(
        m1_fixture,
        finalized_session=date.fromisoformat(m2_fixture["fresh_session"]),
        end_date=date.fromisoformat(m2_fixture["fresh_session"]),
    )
    failure = _failed(fresh_request, m2_fixture)
    return payload, cached_request, lineage, entry, fresh_request, failure


def _assert_code(expected: str, call: Any) -> CacheFreshnessError:
    with pytest.raises(CacheFreshnessError) as captured:
        call()
    assert captured.value.code == FailureCode(expected)
    return captured.value


def test_provider_cutoff_and_forecast_deadline_remain_distinct(
    m1_005_fixture: dict[str, Any],
    m2_003_fixture: dict[str, Any],
) -> None:
    cutoff = m1_005_fixture["finalization_cutoff"]
    assert m2_003_fixture["stale_cache_policy_id"] == STALE_CACHE_MAX_AGE_POLICY_ID
    assert provider_finalization_instant(
        date.fromisoformat(m2_003_fixture["cached_session"]),
        m2_003_fixture["cutoff_policy_id"],
    ) == parse_aware_instant(m2_003_fixture["cached_finalization"])
    assert (
        select_provider_finalized_session(
            parse_aware_instant(cutoff["immediately_before"]),
            cutoff["policy_id"],
        ).session_date.isoformat()
        == cutoff["expected_before_session"]
    )
    assert (
        select_provider_finalized_session(
            parse_aware_instant(cutoff["at_cutoff"]),
            cutoff["policy_id"],
        ).session_date.isoformat()
        == cutoff["expected_at_session"]
    )

    strict = ForecastTiming(
        market_data_cutoff=parse_aware_instant(m2_003_fixture["cached_market_close"]),
        forecast_issued_at=parse_aware_instant(m2_003_fixture["strict_forecast_issue"]),
        horizon_sessions=1,
    )
    late = ForecastTiming(
        market_data_cutoff=parse_aware_instant(m2_003_fixture["cached_market_close"]),
        forecast_issued_at=parse_aware_instant(m2_003_fixture["next_session_open"]),
        horizon_sessions=10,
    )
    assert strict.forward_deadline == parse_aware_instant(m2_003_fixture["next_session_open"])
    assert strict.evidence_state is ForecastEvidenceState.STRICT_FORWARD
    assert late.forward_deadline == strict.forward_deadline
    assert late.evidence_state is ForecastEvidenceState.RESEARCH_ONLY_LATE


def test_calendar_day_limit_can_expire_before_fourth_completed_session() -> None:
    assert stale_cache_consent_expiry(
        date(2001, 9, 10),
        STALE_CACHE_MAX_AGE_POLICY_ID,
    ) == parse_aware_instant("2001-09-18T04:00:00Z")
    _assert_code(
        "CACHE_POLICY_MISMATCH",
        lambda: stale_cache_consent_expiry(date(2001, 9, 10), "OTHER_POLICY"),
    )


def test_correction_lineage_distinguishes_unchanged_replay_and_correction(
    m1_005_fixture: dict[str, Any],
    m2_003_fixture: dict[str, Any],
) -> None:
    request = _request(
        m1_005_fixture,
        finalized_session=date.fromisoformat(m2_003_fixture["cached_session"]),
        end_date=date.fromisoformat(m2_003_fixture["cached_session"]),
    )
    first = _completed(
        request,
        attempt_id="ACQUISITION-CORRECTION-1",
        retrieval="2026-11-28T01:16:00Z",
    )
    snapshot_one = "sha256-" + "1" * 64
    initial = NetworkSnapshotLineage(
        request=request,
        attempt=first,
        snapshot_id=snapshot_one,
        cutoff_policy_id=m2_003_fixture["cutoff_policy_id"],
    )
    replay = NetworkSnapshotLineage(
        request=request,
        attempt=_completed(
            request,
            attempt_id="ACQUISITION-CORRECTION-2",
            retrieval="2026-11-28T01:17:00Z",
        ),
        snapshot_id=snapshot_one,
        cutoff_policy_id=m2_003_fixture["cutoff_policy_id"],
        previous=initial,
    )
    correction = NetworkSnapshotLineage(
        request=request,
        attempt=_completed(
            request,
            attempt_id="ACQUISITION-CORRECTION-3",
            retrieval="2026-11-28T01:18:00Z",
            corrected=True,
        ),
        snapshot_id="sha256-" + "2" * 64,
        cutoff_policy_id=m2_003_fixture["cutoff_policy_id"],
        previous=replay,
    )

    assert initial.correction_state is AcquisitionCorrectionState.INITIAL
    assert replay.correction_state is AcquisitionCorrectionState.UNCHANGED_REPLAY
    assert correction.correction_state is AcquisitionCorrectionState.CORRECTION
    assert correction.previous_acquisition_attempt_id == replay.acquisition_attempt_id
    assert correction.previous_snapshot_id == replay.snapshot_id
    assert initial.previous_snapshot_id is None

    _assert_code(
        "ACQUISITION_CORRECTION_INVALID",
        lambda: NetworkSnapshotLineage(
            request=request,
            attempt=_completed(
                request,
                attempt_id="ACQUISITION-CORRECTION-4",
                retrieval="2026-11-28T01:19:00Z",
                corrected=True,
            ),
            snapshot_id=snapshot_one,
            cutoff_policy_id=m2_003_fixture["cutoff_policy_id"],
            previous=replay,
        ),
    )


def test_valid_stale_candidate_binds_failure_age_and_exclusive_expiry(
    m1_005_fixture: dict[str, Any],
    m2_003_fixture: dict[str, Any],
) -> None:
    payload, _, _, entry, fresh_request, failure = _cache_setup(m1_005_fixture, m2_003_fixture)
    evaluated_at = parse_aware_instant(m2_003_fixture["fresh_evaluation"])
    candidate = build_stale_cache_candidate(
        entry,
        snapshot_payload=payload,
        fresh_request=fresh_request,
        fresh_failure=failure,
        evaluated_at=evaluated_at,
    )

    assert candidate.snapshot_session_date == date.fromisoformat(m2_003_fixture["cached_session"])
    assert candidate.latest_finalized_session_date == date.fromisoformat(
        m2_003_fixture["fresh_session"]
    )
    assert candidate.completed_session_age == m2_003_fixture["expected_completed_session_age"]
    assert candidate.calendar_day_age == m2_003_fixture["expected_calendar_day_age"]
    assert candidate.consent_expires_at == parse_aware_instant(
        m2_003_fixture["expected_consent_expiry"]
    )
    assert candidate.fresh_failure_attempt_id == failure.acquisition_attempt_id
    assert candidate.fresh_failure_code == failure.failure_code
    assert candidate.is_eligible_at(parse_aware_instant("2026-12-03T01:21:00Z"))
    assert not candidate.is_eligible_at(candidate.consent_expires_at)

    workflow = AnalysisWorkflow.create(
        "WORKFLOW-M2-003-STALE", parse_aware_instant("2026-12-03T01:17:00Z")
    )
    workflow = workflow.advance(
        WorkflowState.RESOLVING, parse_aware_instant("2026-12-03T01:18:00Z")
    )
    workflow = workflow.advance(
        WorkflowState.ACQUIRING, parse_aware_instant("2026-12-03T01:19:00Z")
    )
    awaiting = workflow.await_stale_cache(candidate, parse_aware_instant("2026-12-03T01:21:00Z"))
    resumed = awaiting.use_stale_cache(candidate, parse_aware_instant("2026-12-03T01:22:00Z"))
    assert resumed.stale_cache_consent_snapshot_id == candidate.snapshot_id

    with pytest.raises(WorkflowContractError) as captured:
        awaiting.use_stale_cache(candidate, candidate.consent_expires_at)
    assert getattr(captured.value, "code", None) == FailureCode("STALE_CACHE_CONSENT_EXPIRED")


@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        ({"complete": False}, "CACHE_INCOMPLETE"),
        ({"valid": False}, "CACHE_INVALID"),
        ({"sealed": False}, "CACHE_UNSEALED"),
        ({"corporate_action_provider": "OTHER_PROVIDER"}, "CACHE_PROVIDER_MIXING"),
        ({"provider_policy_id": "OTHER_POLICY"}, "CACHE_POLICY_MISMATCH"),
        ({"security_scope_id": "sha256-" + "9" * 64}, "CACHE_SCOPE_MISMATCH"),
    ],
)
def test_cache_manifest_validation_fails_closed(
    m1_005_fixture: dict[str, Any],
    m2_003_fixture: dict[str, Any],
    mutation: dict[str, object],
    expected: str,
) -> None:
    payload, _, _, entry, fresh_request, failure = _cache_setup(m1_005_fixture, m2_003_fixture)
    changed = replace(entry, **cast(Any, mutation))
    _assert_code(
        expected,
        lambda: build_stale_cache_candidate(
            changed,
            snapshot_payload=payload,
            fresh_request=fresh_request,
            fresh_failure=failure,
            evaluated_at=parse_aware_instant(m2_003_fixture["fresh_evaluation"]),
        ),
    )


def test_cache_manifest_seal_rejects_semantic_relabeling(
    m1_005_fixture: dict[str, Any],
    m2_003_fixture: dict[str, Any],
) -> None:
    payload, _, lineage, entry, fresh_request, failure = _cache_setup(
        m1_005_fixture,
        m2_003_fixture,
    )
    sealed_fields = set(entry._manifest_payload()) - {"cache_manifest_seal_policy_id"}
    assert sealed_fields == {field.name for field in fields(entry)} - {"cache_manifest_digest"}
    earlier_session = USEquitiesCalendar().session(date(2026, 11, 25))
    mutations: tuple[dict[str, object], ...] = (
        {"acquisition_request_id": "RELABELLED-REQUEST"},
        {"acquisition_attempt_id": "RELABELLED-ATTEMPT"},
        {"provider_policy_id": "RELABELLED-PROVIDER-POLICY"},
        {"freshness_policy_version": "RELABELLED-FRESHNESS-POLICY"},
        {"provider": "RELABELLED-PROVIDER"},
        {"price_provider": "RELABELLED-PROVIDER"},
        {"security_scope_id": "sha256-" + "9" * 64},
        {
            "snapshot_session_date": earlier_session.session_date,
            "market_data_cutoff": earlier_session.close_at,
        },
        {"complete": False},
        {"valid": False},
        {"sealed": False},
    )
    for mutation in mutations:
        changed = replace(entry, **cast(Any, mutation))
        _assert_code(
            "CACHE_CORRUPTED",
            lambda changed=changed: changed.require_valid(payload),
        )

    incomplete = SealedSnapshotCacheEntry.from_lineage(
        lineage,
        price_provider=fresh_request.provider_policy.provider,
        corporate_action_provider=fresh_request.provider_policy.provider,
        complete=False,
        valid=True,
        sealed=True,
    )
    relabelled_complete = replace(incomplete, complete=True)
    _assert_code(
        "CACHE_CORRUPTED",
        lambda: build_stale_cache_candidate(
            relabelled_complete,
            snapshot_payload=payload,
            fresh_request=fresh_request,
            fresh_failure=failure,
            evaluated_at=parse_aware_instant(m2_003_fixture["fresh_evaluation"]),
        ),
    )


def test_corruption_expiry_and_missing_fresh_failure_are_rejected(
    m1_005_fixture: dict[str, Any],
    m2_003_fixture: dict[str, Any],
) -> None:
    payload, _, _, entry, fresh_request, failure = _cache_setup(m1_005_fixture, m2_003_fixture)
    _assert_code(
        "CACHE_CORRUPTED",
        lambda: build_stale_cache_candidate(
            entry,
            snapshot_payload=payload + b" ",
            fresh_request=fresh_request,
            fresh_failure=failure,
            evaluated_at=parse_aware_instant(m2_003_fixture["fresh_evaluation"]),
        ),
    )
    expired_request = _request(
        m1_005_fixture,
        finalized_session=date(2026, 12, 3),
        end_date=date(2026, 12, 3),
    )
    _assert_code(
        "CACHE_EXPIRED",
        lambda: build_stale_cache_candidate(
            entry,
            snapshot_payload=payload,
            fresh_request=expired_request,
            fresh_failure=_failed(
                expired_request,
                m2_003_fixture,
                attempt_id="ACQUISITION-EXPIRED-FAILURE",
                retrieval=m2_003_fixture["expected_consent_expiry"],
            ),
            evaluated_at=parse_aware_instant("2026-12-04T01:16:00Z"),
        ),
    )
    completed = _completed(
        fresh_request,
        attempt_id="ACQUISITION-NOT-FAILED",
        retrieval="2026-12-03T01:16:00Z",
    )
    _assert_code(
        "CACHE_FRESH_FAILURE_REQUIRED",
        lambda: build_stale_cache_candidate(
            entry,
            snapshot_payload=payload,
            fresh_request=fresh_request,
            fresh_failure=completed,
            evaluated_at=parse_aware_instant(m2_003_fixture["fresh_evaluation"]),
        ),
    )
    _assert_code(
        "CACHE_FRESH_FAILURE_REQUIRED",
        lambda: build_stale_cache_candidate(
            entry,
            snapshot_payload=payload,
            fresh_request=fresh_request,
            fresh_failure=_failed(
                fresh_request,
                m2_003_fixture,
                attempt_id="EQUAL-EVALUATION-FAILURE",
                retrieval=m2_003_fixture["fresh_evaluation"],
            ),
            evaluated_at=parse_aware_instant(m2_003_fixture["fresh_evaluation"]),
        ),
    )


def test_failure_must_target_current_finalized_session_and_exact_request(
    m1_005_fixture: dict[str, Any],
    m2_003_fixture: dict[str, Any],
) -> None:
    payload, _, _, entry, fresh_request, failure = _cache_setup(m1_005_fixture, m2_003_fixture)
    old_request = _request(
        m1_005_fixture,
        finalized_session=date(2026, 12, 1),
        end_date=date(2026, 12, 1),
    )
    _assert_code(
        "CACHE_FRESH_REQUEST_NOT_CURRENT",
        lambda: build_stale_cache_candidate(
            entry,
            snapshot_payload=payload,
            fresh_request=old_request,
            fresh_failure=_failed(old_request, m2_003_fixture, attempt_id="OLD-FAILURE"),
            evaluated_at=parse_aware_instant(m2_003_fixture["fresh_evaluation"]),
        ),
    )
    _assert_code(
        "CACHE_FRESH_FAILURE_REQUIRED",
        lambda: build_stale_cache_candidate(
            entry,
            snapshot_payload=payload,
            fresh_request=fresh_request,
            fresh_failure=_failed(old_request, m2_003_fixture, attempt_id="MISMATCHED-FAILURE"),
            evaluated_at=parse_aware_instant(m2_003_fixture["fresh_evaluation"]),
        ),
    )
