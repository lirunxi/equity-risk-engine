"""Immutable workflow, progress, child-attempt, and stale-consent contracts."""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import StrEnum
from typing import Final, Self

from equity_risk_engine.domain.calculation import AttemptRecord
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.market_time import to_utc_instant
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode


class WorkflowState(StrEnum):
    """Closed Release 1 workflow progress states."""

    VALIDATING = "VALIDATING"
    RESOLVING = "RESOLVING"
    ACQUIRING = "ACQUIRING"
    AWAITING_STALE_CACHE_CONSENT = "AWAITING_STALE_CACHE_CONSENT"
    SEALING_INPUTS = "SEALING_INPUTS"
    CALCULATING_1D = "CALCULATING_1D"
    CALCULATING_10D = "CALCULATING_10D"
    BACKTESTING = "BACKTESTING"
    SEALING_RESULTS = "SEALING_RESULTS"
    RENDERING = "RENDERING"


_VALID_TRANSITIONS: Final = frozenset(
    {
        (WorkflowState.VALIDATING, WorkflowState.RESOLVING),
        (WorkflowState.RESOLVING, WorkflowState.ACQUIRING),
        (WorkflowState.ACQUIRING, WorkflowState.AWAITING_STALE_CACHE_CONSENT),
        (WorkflowState.ACQUIRING, WorkflowState.SEALING_INPUTS),
        (WorkflowState.AWAITING_STALE_CACHE_CONSENT, WorkflowState.SEALING_INPUTS),
        (WorkflowState.SEALING_INPUTS, WorkflowState.CALCULATING_1D),
        (WorkflowState.CALCULATING_1D, WorkflowState.CALCULATING_10D),
        (WorkflowState.CALCULATING_10D, WorkflowState.BACKTESTING),
        (WorkflowState.BACKTESTING, WorkflowState.SEALING_RESULTS),
        (WorkflowState.SEALING_RESULTS, WorkflowState.RENDERING),
    }
)
_TERMINAL_OUTCOMES: Final = frozenset(
    {
        AttemptStatus.COMPLETED,
        AttemptStatus.COMPLETED_WITH_WARNINGS,
        AttemptStatus.PARTIAL,
        AttemptStatus.FAILED,
        AttemptStatus.CANCELLED,
    }
)
_PUBLIC_RESULT_OUTCOMES: Final = frozenset(
    {
        AttemptStatus.COMPLETED,
        AttemptStatus.COMPLETED_WITH_WARNINGS,
        AttemptStatus.PARTIAL,
    }
)


class WorkflowContractError(ValueError):
    """Stable internal workflow failure with no raw external context."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> WorkflowContractError:
    return WorkflowContractError(FailureCode(code), field=field)


def _identifier(value: object, *, code: str, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error(code, field) from None


def _instant(value: object, *, field: str) -> datetime:
    try:
        return to_utc_instant(value)
    except ValueError:
        raise _error("WORKFLOW_EVENT_INVALID", field) from None


def _sha256_id(value: object, *, code: str, field: str) -> str:
    if (
        type(value) is not str
        or len(value) != 71
        or not value.startswith("sha256-")
        or any(character not in "0123456789abcdef" for character in value[7:])
    ):
        raise _error(code, field)
    return value


def _progress(value: object) -> int | None:
    if value is None:
        return None
    if type(value) is not int or not 0 <= value <= 100:
        raise _error("WORKFLOW_PROGRESS_INVALID", "progress_percent")
    return value


def is_valid_workflow_transition(current: object, target: object) -> bool:
    """Return whether two exact typed states form the internal synthetic trace."""

    return (
        type(current) is WorkflowState
        and type(target) is WorkflowState
        and (current, target) in _VALID_TRANSITIONS
    )


@dataclass(frozen=True, slots=True, init=False)
class WorkflowEvent:
    """One append-only operational workflow event."""

    sequence_number: int
    state: WorkflowState
    event_at: datetime
    progress_percent: int | None

    def __init__(
        self,
        sequence_number: object,
        state: object,
        event_at: object,
        progress_percent: object = None,
    ) -> None:
        if type(sequence_number) is not int or sequence_number < 0:
            raise _error("WORKFLOW_EVENT_INVALID", "sequence_number")
        if type(state) is not WorkflowState:
            raise _error("WORKFLOW_EVENT_INVALID", "state")
        object.__setattr__(self, "sequence_number", sequence_number)
        object.__setattr__(self, "state", state)
        object.__setattr__(self, "event_at", _instant(event_at, field="event_at"))
        object.__setattr__(self, "progress_percent", _progress(progress_percent))


@dataclass(frozen=True, slots=True, init=False)
class WorkflowChildRef:
    """One exact child attempt reference retained through retry and cancellation."""

    calculation_id: str
    attempt_id: str
    status: AttemptStatus
    sealed: bool

    def __init__(self, attempt: object, *, sealed: object) -> None:
        if type(attempt) is not AttemptRecord or type(sealed) is not bool:
            raise _error("WORKFLOW_CHILD_INVALID", "attempt")
        if sealed and not attempt.is_terminal:
            raise _error("WORKFLOW_CHILD_INVALID", "sealed")
        object.__setattr__(self, "calculation_id", attempt.calculation_id)
        object.__setattr__(self, "attempt_id", attempt.attempt_id)
        object.__setattr__(self, "status", attempt.status)
        object.__setattr__(self, "sealed", sealed)


@dataclass(frozen=True, slots=True, init=False)
class StaleCacheCandidate:
    """A precise immutable stale snapshot offered for explicit user consent."""

    snapshot_id: str
    snapshot_session_date: date
    latest_finalized_session_date: date
    evaluated_at: datetime
    completed_session_age: int
    calendar_day_age: int
    consent_expires_at: datetime
    provider_policy_id: str
    fresh_failure_attempt_id: str
    fresh_failure_code: FailureCode
    fresh_failure_remediation_code: FailureCode
    complete: bool
    valid: bool
    sealed: bool

    def __init__(
        self,
        *,
        snapshot_id: object,
        snapshot_session_date: object,
        latest_finalized_session_date: object,
        evaluated_at: object,
        completed_session_age: object,
        calendar_day_age: object,
        consent_expires_at: object,
        provider_policy_id: object,
        fresh_failure_attempt_id: object,
        fresh_failure_code: object,
        fresh_failure_remediation_code: object,
        complete: object,
        valid: object,
        sealed: object,
    ) -> None:
        if (
            type(completed_session_age) is not int
            or completed_session_age < 0
            or type(calendar_day_age) is not int
            or calendar_day_age < 0
            or type(complete) is not bool
            or type(valid) is not bool
            or type(sealed) is not bool
        ):
            raise _error("STALE_CACHE_CANDIDATE_INVALID", "candidate")
        object.__setattr__(
            self,
            "snapshot_id",
            _sha256_id(
                snapshot_id,
                code="STALE_CACHE_CANDIDATE_INVALID",
                field="snapshot_id",
            ),
        )
        if (
            isinstance(snapshot_session_date, datetime)
            or not isinstance(snapshot_session_date, date)
            or isinstance(latest_finalized_session_date, datetime)
            or not isinstance(latest_finalized_session_date, date)
            or snapshot_session_date > latest_finalized_session_date
        ):
            raise _error("STALE_CACHE_CANDIDATE_INVALID", "sessions")
        checked_evaluated = _instant(evaluated_at, field="evaluated_at")
        checked_expiry = _instant(consent_expires_at, field="consent_expires_at")
        if checked_expiry <= checked_evaluated:
            raise _error("STALE_CACHE_CANDIDATE_INVALID", "consent_expires_at")
        if (
            type(fresh_failure_code) is not FailureCode
            or type(fresh_failure_remediation_code) is not FailureCode
        ):
            raise _error("STALE_CACHE_CANDIDATE_INVALID", "fresh_failure")
        object.__setattr__(self, "snapshot_session_date", snapshot_session_date)
        object.__setattr__(
            self,
            "latest_finalized_session_date",
            latest_finalized_session_date,
        )
        object.__setattr__(self, "evaluated_at", checked_evaluated)
        object.__setattr__(self, "completed_session_age", completed_session_age)
        object.__setattr__(self, "calendar_day_age", calendar_day_age)
        object.__setattr__(self, "consent_expires_at", checked_expiry)
        object.__setattr__(
            self,
            "provider_policy_id",
            _identifier(
                provider_policy_id,
                code="STALE_CACHE_CANDIDATE_INVALID",
                field="provider_policy_id",
            ),
        )
        object.__setattr__(
            self,
            "fresh_failure_attempt_id",
            _identifier(
                fresh_failure_attempt_id,
                code="STALE_CACHE_CANDIDATE_INVALID",
                field="fresh_failure_attempt_id",
            ),
        )
        object.__setattr__(self, "fresh_failure_code", fresh_failure_code)
        object.__setattr__(
            self,
            "fresh_failure_remediation_code",
            fresh_failure_remediation_code,
        )
        object.__setattr__(self, "complete", complete)
        object.__setattr__(self, "valid", valid)
        object.__setattr__(self, "sealed", sealed)

    @property
    def is_eligible(self) -> bool:
        return (
            self.complete
            and self.valid
            and self.sealed
            and self.completed_session_age <= 3
            and self.calendar_day_age <= 7
        )

    def is_eligible_at(self, event_at: object) -> bool:
        """Recheck the exclusive consent deadline at the actual user action instant."""

        try:
            checked_at = to_utc_instant(event_at)
        except ValueError:
            return False
        return self.is_eligible and self.evaluated_at <= checked_at < self.consent_expires_at


@dataclass(frozen=True, slots=True, init=False)
class AnalysisWorkflow:
    """Immutable orchestration trace separate from every financial identity."""

    workflow_id: str
    events: tuple[WorkflowEvent, ...]
    child_attempts: tuple[WorkflowChildRef, ...]
    outcome: AttemptStatus | None
    outcome_code: FailureCode | None
    terminal_at: datetime | None
    result_attempt_ids: tuple[str, ...]
    pending_stale_candidate: StaleCacheCandidate | None
    stale_cache_consent_snapshot_id: str | None

    def __init__(
        self,
        *,
        workflow_id: object,
        events: object,
        child_attempts: object = (),
        outcome: object = None,
        outcome_code: object = None,
        terminal_at: object = None,
        result_attempt_ids: object = (),
        pending_stale_candidate: object = None,
        stale_cache_consent_snapshot_id: object = None,
    ) -> None:
        if isinstance(events, (str, bytes, bytearray)) or not isinstance(events, Iterable):
            raise _error("WORKFLOW_EVENT_INVALID", "events")
        checked_events = tuple(events)
        if not checked_events or any(type(event) is not WorkflowEvent for event in checked_events):
            raise _error("WORKFLOW_EVENT_INVALID", "events")
        first = checked_events[0]
        if first.sequence_number != 0 or first.state is not WorkflowState.VALIDATING:
            raise _error("WORKFLOW_EVENT_INVALID", "events")
        for index, (current, target) in enumerate(
            zip(checked_events, checked_events[1:], strict=False), start=1
        ):
            if (
                target.sequence_number != index
                or target.event_at <= current.event_at
                or not is_valid_workflow_transition(current.state, target.state)
            ):
                raise _error("WORKFLOW_EVENT_INVALID", "events")

        if isinstance(child_attempts, (str, bytes, bytearray)) or not isinstance(
            child_attempts, Iterable
        ):
            raise _error("WORKFLOW_CHILD_INVALID", "child_attempts")
        checked_children = tuple(child_attempts)
        if any(type(child) is not WorkflowChildRef for child in checked_children) or len(
            {child.attempt_id for child in checked_children}
        ) != len(checked_children):
            raise _error("WORKFLOW_CHILD_INVALID", "child_attempts")

        if outcome is not None and type(outcome) is not AttemptStatus:
            raise _error("WORKFLOW_OUTCOME_INVALID", "outcome")
        if outcome is not None and outcome not in _TERMINAL_OUTCOMES:
            raise _error("WORKFLOW_OUTCOME_INVALID", "outcome")
        if outcome_code is not None and type(outcome_code) is not FailureCode:
            raise _error("WORKFLOW_OUTCOME_INVALID", "outcome_code")
        if outcome in {AttemptStatus.FAILED, AttemptStatus.CANCELLED}:
            if outcome_code is None:
                raise _error("WORKFLOW_OUTCOME_INVALID", "outcome_code")
        elif outcome_code is not None:
            raise _error("WORKFLOW_OUTCOME_INVALID", "outcome_code")

        if terminal_at is None:
            checked_terminal_at = None
        else:
            checked_terminal_at = _instant(terminal_at, field="terminal_at")
        if (outcome is None) != (checked_terminal_at is None):
            raise _error("WORKFLOW_OUTCOME_INVALID", "terminal_at")
        if checked_terminal_at is not None and checked_terminal_at <= checked_events[-1].event_at:
            raise _error("WORKFLOW_OUTCOME_INVALID", "terminal_at")

        if isinstance(result_attempt_ids, (str, bytes, bytearray)) or not isinstance(
            result_attempt_ids, Iterable
        ):
            raise _error("WORKFLOW_RESULT_INVALID", "result_attempt_ids")
        checked_result_ids = tuple(result_attempt_ids)
        sealed_children = {child.attempt_id: child for child in checked_children if child.sealed}
        if (
            any(type(value) is not str for value in checked_result_ids)
            or len(set(checked_result_ids)) != len(checked_result_ids)
            or any(value not in sealed_children for value in checked_result_ids)
        ):
            raise _error("WORKFLOW_RESULT_INVALID", "result_attempt_ids")
        if outcome is None and checked_result_ids:
            raise _error("WORKFLOW_RESULT_INVALID", "result_attempt_ids")
        if outcome in _PUBLIC_RESULT_OUTCOMES:
            if checked_events[-1].state is not WorkflowState.RENDERING or not checked_result_ids:
                raise _error("WORKFLOW_RESULT_INVALID", "result_attempt_ids")
            if any(
                sealed_children[attempt_id].status not in _PUBLIC_RESULT_OUTCOMES
                for attempt_id in checked_result_ids
            ):
                raise _error("WORKFLOW_RESULT_INVALID", "result_attempt_ids")
        elif outcome in {AttemptStatus.FAILED, AttemptStatus.CANCELLED} and checked_result_ids:
            raise _error("WORKFLOW_RESULT_INVALID", "result_attempt_ids")

        if pending_stale_candidate is None:
            checked_pending = None
        elif type(pending_stale_candidate) is StaleCacheCandidate:
            checked_pending = StaleCacheCandidate(
                snapshot_id=pending_stale_candidate.snapshot_id,
                snapshot_session_date=pending_stale_candidate.snapshot_session_date,
                latest_finalized_session_date=(
                    pending_stale_candidate.latest_finalized_session_date
                ),
                evaluated_at=pending_stale_candidate.evaluated_at,
                completed_session_age=pending_stale_candidate.completed_session_age,
                calendar_day_age=pending_stale_candidate.calendar_day_age,
                consent_expires_at=pending_stale_candidate.consent_expires_at,
                provider_policy_id=pending_stale_candidate.provider_policy_id,
                fresh_failure_attempt_id=pending_stale_candidate.fresh_failure_attempt_id,
                fresh_failure_code=pending_stale_candidate.fresh_failure_code,
                fresh_failure_remediation_code=(
                    pending_stale_candidate.fresh_failure_remediation_code
                ),
                complete=pending_stale_candidate.complete,
                valid=pending_stale_candidate.valid,
                sealed=pending_stale_candidate.sealed,
            )
            if not checked_pending.is_eligible:
                raise _error("STALE_CACHE_CANDIDATE_INVALID", "pending_stale_candidate")
        else:
            raise _error("STALE_CACHE_CANDIDATE_INVALID", "pending_stale_candidate")
        checked_consent = (
            None
            if stale_cache_consent_snapshot_id is None
            else _sha256_id(
                stale_cache_consent_snapshot_id,
                code="STALE_CACHE_CONSENT_INVALID",
                field="stale_cache_consent_snapshot_id",
            )
        )
        if checked_pending is not None and checked_consent is not None:
            raise _error("STALE_CACHE_CONSENT_INVALID", "snapshot_ids")
        if checked_events[-1].state is WorkflowState.AWAITING_STALE_CACHE_CONSENT:
            if checked_pending is None:
                raise _error("STALE_CACHE_CONSENT_INVALID", "pending_stale_candidate")
        elif checked_pending is not None:
            raise _error("STALE_CACHE_CONSENT_INVALID", "pending_stale_candidate")
        if checked_consent is not None and checked_events[-1].state in {
            WorkflowState.VALIDATING,
            WorkflowState.RESOLVING,
            WorkflowState.ACQUIRING,
            WorkflowState.AWAITING_STALE_CACHE_CONSENT,
        }:
            raise _error("STALE_CACHE_CONSENT_INVALID", "stale_cache_consent_snapshot_id")

        object.__setattr__(
            self,
            "workflow_id",
            _identifier(
                workflow_id,
                code="WORKFLOW_ID_INVALID",
                field="workflow_id",
            ),
        )
        object.__setattr__(self, "events", checked_events)
        object.__setattr__(self, "child_attempts", checked_children)
        object.__setattr__(self, "outcome", outcome)
        object.__setattr__(self, "outcome_code", outcome_code)
        object.__setattr__(self, "terminal_at", checked_terminal_at)
        object.__setattr__(self, "result_attempt_ids", checked_result_ids)
        object.__setattr__(self, "pending_stale_candidate", checked_pending)
        object.__setattr__(self, "stale_cache_consent_snapshot_id", checked_consent)

    @classmethod
    def create(
        cls,
        workflow_id: object,
        created_at: object,
        *,
        progress_percent: object = None,
    ) -> Self:
        return cls(
            workflow_id=workflow_id,
            events=(
                WorkflowEvent(
                    0,
                    WorkflowState.VALIDATING,
                    created_at,
                    progress_percent,
                ),
            ),
        )

    @property
    def state(self) -> WorkflowState:
        return self.events[-1].state

    @property
    def pending_stale_snapshot_id(self) -> str | None:
        if self.pending_stale_candidate is None:
            return None
        return self.pending_stale_candidate.snapshot_id

    @property
    def is_terminal(self) -> bool:
        return self.outcome is not None

    def _require_active(self) -> None:
        if self.is_terminal:
            raise _error("WORKFLOW_TERMINAL", "outcome")

    def advance(
        self,
        target: object,
        event_at: object,
        *,
        progress_percent: object = None,
    ) -> Self:
        self._require_active()
        if type(target) is not WorkflowState or not is_valid_workflow_transition(
            self.state, target
        ):
            raise _error("WORKFLOW_TRANSITION_INVALID", "state")
        checked_at = _instant(event_at, field="event_at")
        if checked_at <= self.events[-1].event_at:
            raise _error("WORKFLOW_EVENT_INVALID", "event_at")
        event = WorkflowEvent(len(self.events), target, checked_at, progress_percent)
        return replace(self, events=self.events + (event,))

    def add_child_attempt(self, attempt: object, *, sealed: object) -> Self:
        self._require_active()
        child = WorkflowChildRef(attempt, sealed=sealed)
        if any(existing.attempt_id == child.attempt_id for existing in self.child_attempts):
            raise _error("WORKFLOW_CHILD_DUPLICATE", "attempt_id")
        return replace(self, child_attempts=self.child_attempts + (child,))

    def await_stale_cache(
        self,
        candidate: object,
        event_at: object,
        *,
        progress_percent: object = None,
    ) -> Self:
        self._require_active()
        if self.state is not WorkflowState.ACQUIRING:
            raise _error("WORKFLOW_TRANSITION_INVALID", "state")
        checked_at = _instant(event_at, field="event_at")
        if type(candidate) is not StaleCacheCandidate or not candidate.is_eligible_at(checked_at):
            raise _error("STALE_CACHE_CANDIDATE_INVALID", "candidate")
        if checked_at <= self.events[-1].event_at:
            raise _error("WORKFLOW_EVENT_INVALID", "event_at")
        event = WorkflowEvent(
            len(self.events),
            WorkflowState.AWAITING_STALE_CACHE_CONSENT,
            checked_at,
            progress_percent,
        )
        return replace(
            self,
            events=self.events + (event,),
            pending_stale_candidate=candidate,
        )

    def use_stale_cache(
        self,
        candidate: object,
        event_at: object,
        *,
        progress_percent: object = None,
    ) -> Self:
        if (
            self.state is not WorkflowState.AWAITING_STALE_CACHE_CONSENT
            or type(candidate) is not StaleCacheCandidate
            or candidate != self.pending_stale_candidate
        ):
            raise _error("STALE_CACHE_CONSENT_INVALID", "candidate")
        checked_at = _instant(event_at, field="event_at")
        if not candidate.is_eligible_at(checked_at):
            raise _error("STALE_CACHE_CONSENT_EXPIRED", "candidate")
        if checked_at <= self.events[-1].event_at:
            raise _error("WORKFLOW_EVENT_INVALID", "event_at")
        event = WorkflowEvent(
            len(self.events),
            WorkflowState.SEALING_INPUTS,
            checked_at,
            progress_percent,
        )
        return replace(
            self,
            events=self.events + (event,),
            pending_stale_candidate=None,
            stale_cache_consent_snapshot_id=candidate.snapshot_id,
        )

    def cancel(self, event_at: object, code: object) -> Self:
        self._require_active()
        checked_at = _instant(event_at, field="event_at")
        if checked_at <= self.events[-1].event_at or type(code) is not FailureCode:
            raise _error("WORKFLOW_OUTCOME_INVALID", "cancellation")
        return replace(
            self,
            outcome=AttemptStatus.CANCELLED,
            outcome_code=code,
            terminal_at=checked_at,
        )

    def fail(self, event_at: object, code: object) -> Self:
        self._require_active()
        checked_at = _instant(event_at, field="event_at")
        if checked_at <= self.events[-1].event_at or type(code) is not FailureCode:
            raise _error("WORKFLOW_OUTCOME_INVALID", "failure")
        return replace(
            self,
            outcome=AttemptStatus.FAILED,
            outcome_code=code,
            terminal_at=checked_at,
        )

    def complete(
        self,
        outcome: object,
        result_attempt_ids: object,
        completed_at: object,
        *,
        failure_code: object = None,
    ) -> Self:
        self._require_active()
        checked_at = _instant(completed_at, field="completed_at")
        if (
            checked_at <= self.events[-1].event_at
            or self.state is not WorkflowState.RENDERING
            or type(outcome) is not AttemptStatus
            or outcome not in _PUBLIC_RESULT_OUTCOMES
            or failure_code is not None
        ):
            raise _error("WORKFLOW_OUTCOME_INVALID", "completed_at")
        return type(self)(
            workflow_id=self.workflow_id,
            events=self.events,
            child_attempts=self.child_attempts,
            outcome=outcome,
            outcome_code=failure_code,
            terminal_at=checked_at,
            result_attempt_ids=result_attempt_ids,
            pending_stale_candidate=self.pending_stale_candidate,
            stale_cache_consent_snapshot_id=self.stale_cache_consent_snapshot_id,
        )

    def financial_references(self) -> tuple[object, ...]:
        """Return identity-relevant references while excluding operational progress."""

        return (
            self.workflow_id,
            tuple(
                (child.calculation_id, child.attempt_id, child.status.value, child.sealed)
                for child in self.child_attempts
            ),
            self.result_attempt_ids,
            self.stale_cache_consent_snapshot_id,
        )
