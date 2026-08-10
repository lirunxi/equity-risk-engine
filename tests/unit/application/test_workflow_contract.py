from datetime import date, datetime
from typing import Any

import pytest

from equity_risk_engine.application.workflow import (
    AnalysisWorkflow,
    StaleCacheCandidate,
    WorkflowContractError,
    WorkflowState,
    is_valid_workflow_transition,
)
from equity_risk_engine.domain.calculation import AttemptRecord
from equity_risk_engine.domain.market_time import parse_aware_instant
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode


def _time(minute: int) -> datetime:
    return parse_aware_instant(f"2026-11-27T18:{minute:02d}:00Z")


def _assert_code(expected: str, call: Any) -> WorkflowContractError:
    with pytest.raises(WorkflowContractError) as captured:
        call()
    assert captured.value.code == FailureCode(expected)
    return captured.value


def _attempt(calculation_id: str, attempt_id: str, status: AttemptStatus) -> AttemptRecord:
    record = AttemptRecord.create(calculation_id, attempt_id, _time(1))
    record = record.transition(AttemptStatus.RUNNING, _time(2))
    return record.transition(status, _time(3))


def _stale_candidate(
    snapshot_id: str,
    *,
    completed_session_age: int,
    calendar_day_age: int,
) -> StaleCacheCandidate:
    return StaleCacheCandidate(
        snapshot_id=snapshot_id,
        snapshot_session_date=date(2026, 11, 20),
        latest_finalized_session_date=date(2026, 11, 27),
        evaluated_at=_time(2),
        completed_session_age=completed_session_age,
        calendar_day_age=calendar_day_age,
        consent_expires_at=parse_aware_instant("2026-12-04T01:15:00Z"),
        provider_policy_id="SYNTHETIC_PROVIDER_POLICY_V1",
        fresh_failure_attempt_id="ACQUISITION-FAILED-001",
        fresh_failure_code=FailureCode("PROVIDER_CONNECTION_FAILED"),
        fresh_failure_remediation_code=FailureCode("RETRY_UNDER_POLICY"),
        complete=True,
        valid=True,
        sealed=True,
    )


def test_workflow_tokens_and_transition_matrix_are_closed(m1_008_fixture: dict[str, Any]) -> None:
    assert [state.value for state in WorkflowState] == m1_008_fixture["workflow_states"]
    expected = {tuple(row) for row in m1_008_fixture["valid_transitions"]}
    for source in WorkflowState:
        for target in WorkflowState:
            assert is_valid_workflow_transition(source, target) is (
                (source.value, target.value) in expected
            )


def test_complete_workflow_trace_and_progress_exclusion() -> None:
    workflow = AnalysisWorkflow.create("WORKFLOW-001", _time(0), progress_percent=0)
    for minute, state in enumerate(
        (
            WorkflowState.RESOLVING,
            WorkflowState.ACQUIRING,
            WorkflowState.SEALING_INPUTS,
            WorkflowState.CALCULATING_1D,
            WorkflowState.CALCULATING_10D,
            WorkflowState.BACKTESTING,
            WorkflowState.SEALING_RESULTS,
            WorkflowState.RENDERING,
        ),
        start=1,
    ):
        workflow = workflow.advance(state, _time(minute), progress_percent=minute * 10)
    result = _attempt(
        "sha256-" + "a" * 64,
        "123e4567-e89b-42d3-a456-426614174012",
        AttemptStatus.COMPLETED,
    )
    workflow = workflow.add_child_attempt(result, sealed=True)
    terminal = workflow.complete(AttemptStatus.COMPLETED, (result.attempt_id,), _time(10))

    assert terminal.outcome is AttemptStatus.COMPLETED
    assert terminal.terminal_at == _time(10)
    assert terminal.result_attempt_ids == (result.attempt_id,)
    assert terminal.state is WorkflowState.RENDERING
    assert "progress_percent" not in repr(terminal.financial_references())
    _assert_code(
        "WORKFLOW_TERMINAL",
        lambda: terminal.advance(WorkflowState.RENDERING, _time(11)),
    )


def test_cancel_preserves_all_child_references() -> None:
    calculation_id = "sha256-" + "a" * 64
    failed = _attempt(
        calculation_id,
        "123e4567-e89b-42d3-a456-426614174010",
        AttemptStatus.FAILED,
    )
    retry = _attempt(
        calculation_id,
        "123e4567-e89b-42d3-a456-426614174011",
        AttemptStatus.COMPLETED,
    )
    workflow = AnalysisWorkflow.create("WORKFLOW-CHILDREN", _time(0))
    workflow = workflow.add_child_attempt(failed, sealed=False)
    workflow = workflow.add_child_attempt(retry, sealed=True)
    cancelled = workflow.cancel(_time(4), FailureCode("USER_CANCELLED"))

    assert cancelled.outcome is AttemptStatus.CANCELLED
    assert cancelled.terminal_at == _time(4)
    assert cancelled.child_attempts == workflow.child_attempts
    assert [child.attempt_id for child in cancelled.child_attempts] == [
        failed.attempt_id,
        retry.attempt_id,
    ]
    _assert_code(
        "WORKFLOW_CHILD_DUPLICATE",
        lambda: workflow.add_child_attempt(retry, sealed=True),
    )


def test_stale_consent_is_exact_state_bounded_and_fail_closed(
    m1_008_fixture: dict[str, Any],
) -> None:
    snapshot_id = "sha256-" + "b" * 64
    for session_age, day_age, expected in m1_008_fixture["stale_candidates"]:
        candidate = _stale_candidate(
            snapshot_id,
            completed_session_age=session_age,
            calendar_day_age=day_age,
        )
        assert candidate.is_eligible is expected

    workflow = AnalysisWorkflow.create("WORKFLOW-STALE", _time(0))
    workflow = workflow.advance(WorkflowState.RESOLVING, _time(1))
    workflow = workflow.advance(WorkflowState.ACQUIRING, _time(2))
    eligible = _stale_candidate(
        snapshot_id,
        completed_session_age=3,
        calendar_day_age=7,
    )
    awaiting = workflow.await_stale_cache(eligible, _time(3))
    resumed = awaiting.use_stale_cache(eligible, _time(4))
    assert resumed.state is WorkflowState.SEALING_INPUTS
    assert resumed.stale_cache_consent_snapshot_id == snapshot_id

    wrong = _stale_candidate(
        "sha256-" + "c" * 64,
        completed_session_age=1,
        calendar_day_age=1,
    )
    _assert_code(
        "STALE_CACHE_CONSENT_INVALID",
        lambda: awaiting.use_stale_cache(wrong, _time(4)),
    )
    replacement_with_same_id = _stale_candidate(
        snapshot_id,
        completed_session_age=2,
        calendar_day_age=7,
    )
    _assert_code(
        "STALE_CACHE_CONSENT_INVALID",
        lambda: awaiting.use_stale_cache(replacement_with_same_id, _time(4)),
    )


def test_constructor_rejects_terminal_bypasses_and_ineligible_results() -> None:
    active = AnalysisWorkflow.create("WORKFLOW-BYPASS", _time(0))
    _assert_code(
        "WORKFLOW_RESULT_INVALID",
        lambda: AnalysisWorkflow(
            workflow_id=active.workflow_id,
            events=active.events,
            outcome=AttemptStatus.COMPLETED,
            terminal_at=_time(1),
            result_attempt_ids=(),
        ),
    )

    failed_child = _attempt(
        "sha256-" + "d" * 64,
        "123e4567-e89b-42d3-a456-426614174013",
        AttemptStatus.FAILED,
    )
    rendering = active
    for minute, state in enumerate(
        (
            WorkflowState.RESOLVING,
            WorkflowState.ACQUIRING,
            WorkflowState.SEALING_INPUTS,
            WorkflowState.CALCULATING_1D,
            WorkflowState.CALCULATING_10D,
            WorkflowState.BACKTESTING,
            WorkflowState.SEALING_RESULTS,
            WorkflowState.RENDERING,
        ),
        start=1,
    ):
        rendering = rendering.advance(state, _time(minute))
    rendering = rendering.add_child_attempt(failed_child, sealed=True)
    _assert_code(
        "WORKFLOW_RESULT_INVALID",
        lambda: rendering.complete(
            AttemptStatus.COMPLETED,
            (failed_child.attempt_id,),
            _time(10),
        ),
    )

    failed = active.fail(_time(1), FailureCode("VALIDATION_FAILED"))
    assert failed.outcome is AttemptStatus.FAILED
    assert failed.terminal_at == _time(1)


def test_unknown_or_backward_state_and_progress_fail() -> None:
    workflow = AnalysisWorkflow.create("WORKFLOW-INVALID", _time(0))
    _assert_code(
        "WORKFLOW_TRANSITION_INVALID",
        lambda: workflow.advance(WorkflowState.ACQUIRING, _time(1)),
    )
    _assert_code(
        "WORKFLOW_PROGRESS_INVALID",
        lambda: AnalysisWorkflow.create("WORKFLOW-PROGRESS", _time(0), progress_percent=101),
    )
