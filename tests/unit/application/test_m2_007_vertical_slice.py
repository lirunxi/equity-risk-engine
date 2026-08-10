from dataclasses import replace

import pytest

from equity_risk_engine.application.vertical_slice import (
    ResolvedPortfolioIntent,
    VerticalSliceError,
)
from equity_risk_engine.application.workflow import WorkflowState
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.persistence.contracts import PersistenceContractError
from tests.unit.m2_007_support import (
    StaleWorkflowStarter,
    application_service,
    sealed_test_package,
)


def test_resolved_intent_is_exact_content_addressed_and_repeatable(
    m1_007_fixture: dict[str, object],
) -> None:
    service = application_service(m1_007_fixture)
    intent = service.validate_intent(
        "10000.00",
        (("aapl", "0.60"), ("MSFT", "0.40")),
    )
    first = service.resolve_intent(intent)
    second = service.resolve_intent(intent)

    assert first == second
    assert first.resolved_intent_id == (
        "sha256-379a4fe449f3ca527b94a022955f44d5086168c90d1228246d33199359b64898"
    )
    assert first.intent is intent
    assert [row.user_ticker for row in first.resolution_records] == ["aapl", "MSFT"]
    assert all(not hasattr(row, "credential") for row in first.resolution_records)

    mixed = replace(first.resolution_records[1], provider="OTHER_EOD_V1")
    with pytest.raises(VerticalSliceError) as captured:
        ResolvedPortfolioIntent(intent, (first.resolution_records[0], mixed))
    assert captured.value.code == FailureCode("RESOLVED_INTENT_PROVIDER_MIXED")


def test_workflow_stale_consent_cancel_and_retry_preserve_prior_trace(
    m1_007_fixture: dict[str, object],
) -> None:
    service = application_service(m1_007_fixture)
    intent = service.validate_intent("1000", (("AAA", "1"),))
    resolved = service.resolve_intent(intent)
    first = service.start_workflow(resolved.resolved_intent_id)

    assert first.workflow.state is WorkflowState.AWAITING_STALE_CACHE_CONSENT
    assert first.workflow.pending_stale_snapshot_id == StaleWorkflowStarter.snapshot_id
    assert [event.sequence_number for event in first.workflow.events] == [0, 1, 2, 3]
    with pytest.raises(VerticalSliceError) as wrong:
        service.use_stale_cache(first.workflow.workflow_id, "sha256-" + "c" * 64)
    assert wrong.value.code == FailureCode("STALE_CACHE_CONSENT_INVALID")

    consented = service.use_stale_cache(
        first.workflow.workflow_id,
        StaleWorkflowStarter.snapshot_id,
    )
    assert consented.workflow.state is WorkflowState.SEALING_INPUTS
    assert consented.workflow.stale_cache_consent_snapshot_id == StaleWorkflowStarter.snapshot_id
    cancelled = service.cancel_workflow(first.workflow.workflow_id)
    assert cancelled.workflow.outcome is AttemptStatus.CANCELLED
    assert cancelled.workflow.child_attempts == first.workflow.child_attempts
    assert first.workflow.outcome is None

    retry = service.start_workflow(
        resolved.resolved_intent_id,
        retry_of_workflow_id=first.workflow.workflow_id,
    )
    assert retry.workflow.workflow_id != first.workflow.workflow_id
    assert retry.retry_of_workflow_id == first.workflow.workflow_id
    assert service.read_workflow(first.workflow.workflow_id) == cancelled
    assert [event.sequence_number for event in service.workflow_events(retry.workflow.workflow_id)]
    assert (
        service.workflow_events(retry.workflow.workflow_id, after_sequence=2)[0].sequence_number
        == 3
    )

    with pytest.raises(VerticalSliceError) as active_retry:
        service.start_workflow(
            resolved.resolved_intent_id,
            retry_of_workflow_id=retry.workflow.workflow_id,
        )
    assert active_retry.value.code == FailureCode("WORKFLOW_RETRY_INVALID")


def test_exact_attempt_read_precedes_explicit_unavailable_capabilities(
    m1_007_fixture: dict[str, object],
) -> None:
    package = sealed_test_package(m1_007_fixture)
    service = application_service(
        m1_007_fixture,
        packages={package.attempt_id: package},
    )
    assert service.read_attempt(package.attempt_id) == package
    with pytest.raises(VerticalSliceError) as dashboard:
        service.read_dashboard(package.attempt_id)
    assert dashboard.value.code == FailureCode("DASHBOARD_PROJECTION_NOT_AVAILABLE")
    with pytest.raises(VerticalSliceError) as report:
        service.render_report(package.attempt_id)
    assert report.value.code == FailureCode("REPORT_RENDER_NOT_AVAILABLE")

    with pytest.raises(PersistenceContractError) as unknown:
        service.read_dashboard("123e4567-e89b-42d3-a456-426614174099")
    assert unknown.value.code == FailureCode("SEALED_PACKAGE_ATTEMPT_MISMATCH")

    tampered = replace(
        package,
        checksum_manifest_hash="sha256-" + "0" * 64,
    )
    with pytest.raises(PersistenceContractError):
        application_service(
            m1_007_fixture,
            packages={tampered.attempt_id: tampered},
        )
