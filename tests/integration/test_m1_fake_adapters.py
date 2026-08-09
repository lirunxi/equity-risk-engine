import socket
from datetime import date
from typing import Any

import pytest

from equity_risk_engine.acquisition.contracts import (
    AcquisitionPort,
    AcquisitionRecordType,
    AcquisitionRequest,
    CanonicalAcquisitionRecord,
    CompletedAcquisitionAttempt,
    FailedAcquisitionAttempt,
    ProviderInstrumentClass,
    ProviderPolicyRef,
    ProviderResolutionCandidate,
    ResolutionRequest,
    SecurityResolver,
)
from equity_risk_engine.application.workflow import AnalysisWorkflow, WorkflowState
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_VERSION,
    parse_aware_instant,
)
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.testing.fakes import (
    AcquisitionScriptStep,
    InMemoryAcquisitionAdapter,
    InMemorySecurityResolver,
    InMemoryWorkflowStore,
    SyntheticAdapterError,
)


def _policy(fixture: dict[str, Any]) -> ProviderPolicyRef:
    return ProviderPolicyRef(**fixture["provider_policy"])


def _candidate(fixture: dict[str, Any], key: str) -> ProviderResolutionCandidate:
    values = dict(fixture[key])
    values["provider"] = "SYNTHETIC_EOD"
    values["instrument_class"] = ProviderInstrumentClass(values["instrument_class"])
    values["effective_from"] = date.fromisoformat(values["effective_from"])
    values["effective_to"] = date.fromisoformat(values["effective_to"])
    values["retrieval_instant"] = parse_aware_instant(values["retrieval_instant"])
    return ProviderResolutionCandidate(**values)


def _records(fixture: dict[str, Any]) -> tuple[CanonicalAcquisitionRecord, ...]:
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


def _request(fixture: dict[str, Any], resolver: SecurityResolver) -> AcquisitionRequest:
    resolved = tuple(
        resolver.resolve(
            ResolutionRequest(
                source_intent_id="sha256-" + "1" * 64,
                entered_ticker=ticker.lower(),
                lookup_ticker=ticker,
                provider_policy=resolver.provider_policy,
            )
        )
        for ticker in ("AAA", "LEV")
    )
    acquisition = fixture["acquisition"]
    return AcquisitionRequest(
        provider_policy=resolver.provider_policy,
        resolution_records=resolved,
        start_date=date.fromisoformat(acquisition["start_date"]),
        end_date=date.fromisoformat(acquisition["end_date"]),
        finalized_session_date=date.fromisoformat(acquisition["finalized_session_date"]),
        calendar_id=US_EQUITIES_CALENDAR_ID,
        calendar_version=US_EQUITIES_CALENDAR_VERSION,
    )


def test_provider_fakes_preserve_retry_lineage_determinism_and_no_network(
    m1_005_fixture: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden_socket(*args: object, **kwargs: object) -> None:
        raise AssertionError(f"network call attempted: {args!r} {kwargs!r}")

    monkeypatch.setattr(socket, "socket", forbidden_socket)
    resolver = InMemorySecurityResolver(
        _policy(m1_005_fixture),
        {
            "AAA": (_candidate(m1_005_fixture, "exact_candidate"),),
            "LEV": (_candidate(m1_005_fixture, "complex_etf_candidate"),),
        },
    )
    resolver_port: SecurityResolver = resolver
    request = _request(m1_005_fixture, resolver_port)
    records = _records(m1_005_fixture)
    response = m1_005_fixture["acquisition"]["raw_response_one"].encode()
    steps = (
        AcquisitionScriptStep.failure(
            parse_aware_instant("2026-11-27T18:06:00Z"),
            FailureCode("PROVIDER_TIMEOUT"),
            FailureCode("RETRY_UNDER_POLICY"),
        ),
        AcquisitionScriptStep.success(
            parse_aware_instant("2026-11-27T18:07:00Z"),
            response,
            tuple(reversed(records)),
        ),
    )
    adapter: AcquisitionPort = InMemoryAcquisitionAdapter(steps)
    assert isinstance(adapter, InMemoryAcquisitionAdapter)
    failed = adapter.acquire(request, acquisition_attempt_id="SYNTHETIC-ATTEMPT-FAILED")
    completed = adapter.acquire(request, acquisition_attempt_id="SYNTHETIC-ATTEMPT-SUCCESS")

    assert isinstance(failed, FailedAcquisitionAttempt)
    assert isinstance(completed, CompletedAcquisitionAttempt)
    assert failed.retry_ordinal == 0
    assert completed.retry_ordinal == 1
    assert adapter.attempts == (failed, completed)
    assert adapter.network_call_count == 0
    assert resolver.network_call_count == 0

    replay = InMemoryAcquisitionAdapter(steps)
    replay.acquire(request, acquisition_attempt_id="SYNTHETIC-REPLAY-FAILED")
    replay_result = replay.acquire(request, acquisition_attempt_id="SYNTHETIC-REPLAY-SUCCESS")
    assert isinstance(replay_result, CompletedAcquisitionAttempt)
    assert replay_result.canonical_content_digest == completed.canonical_content_digest
    assert replay_result.raw_response_digest == completed.raw_response_digest

    with pytest.raises(SyntheticAdapterError) as captured:
        adapter.acquire(request, acquisition_attempt_id="SYNTHETIC-ATTEMPT-EXHAUSTED")
    assert captured.value.code == FailureCode("SYNTHETIC_SCRIPT_EXHAUSTED")


def test_application_fake_is_exact_append_only_and_offline() -> None:
    store = InMemoryWorkflowStore()
    workflow = AnalysisWorkflow.create(
        "WORKFLOW-FAKE-001",
        parse_aware_instant("2026-11-27T18:00:00Z"),
    )
    store.insert(workflow)
    advanced = workflow.advance(
        WorkflowState.RESOLVING,
        parse_aware_instant("2026-11-27T18:01:00Z"),
    )
    jumped = advanced.advance(
        WorkflowState.ACQUIRING,
        parse_aware_instant("2026-11-27T18:02:00Z"),
    )
    with pytest.raises(SyntheticAdapterError) as captured:
        store.update(jumped)
    assert captured.value.code == FailureCode("SYNTHETIC_WORKFLOW_REGRESSION")
    store.update(advanced)

    assert store.read_exact(workflow.workflow_id) == advanced
    assert store.network_call_count == 0
    with pytest.raises(SyntheticAdapterError) as captured:
        store.update(workflow)
    assert captured.value.code == FailureCode("SYNTHETIC_WORKFLOW_REGRESSION")
    with pytest.raises(SyntheticAdapterError) as captured:
        store.read_exact("WORKFLOW-MISSING")
    assert captured.value.code == FailureCode("SYNTHETIC_WORKFLOW_NOT_FOUND")

    terminal_store = InMemoryWorkflowStore()
    terminal = AnalysisWorkflow.create(
        "WORKFLOW-NOT-FRESH",
        parse_aware_instant("2026-11-27T18:00:00Z"),
    ).cancel(
        parse_aware_instant("2026-11-27T18:01:00Z"),
        FailureCode("USER_CANCELLED"),
    )
    with pytest.raises(SyntheticAdapterError) as captured:
        terminal_store.insert(terminal)
    assert captured.value.code == FailureCode("SYNTHETIC_WORKFLOW_INVALID")
