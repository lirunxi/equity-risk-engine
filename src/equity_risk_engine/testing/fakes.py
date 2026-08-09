"""Deterministic offline provider and application adapters for contract tests."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Self, cast

from equity_risk_engine.acquisition.contracts import (
    AcquisitionAttempt,
    AcquisitionRequest,
    CanonicalAcquisitionRecord,
    CompletedAcquisitionAttempt,
    FailedAcquisitionAttempt,
    ProviderPolicyRef,
    ProviderResolutionCandidate,
    ProviderResolutionRecord,
    ResolutionRequest,
    SafeResponseMetadata,
    resolve_candidate,
)
from equity_risk_engine.application.workflow import AnalysisWorkflow, WorkflowState
from equity_risk_engine.domain.market_time import to_utc_instant
from equity_risk_engine.domain.vocabulary import FailureCode

_ZERO_NETWORK_CALLS: Final = 0


class SyntheticAdapterError(ValueError):
    """Stable deterministic-fake failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> SyntheticAdapterError:
    return SyntheticAdapterError(FailureCode(code), field=field)


class InMemorySecurityResolver:
    """Exact synthetic-candidate replay implementing the provider-neutral port."""

    __slots__ = ("provider_policy", "_candidates")

    def __init__(self, provider_policy: object, candidates_by_ticker: object) -> None:
        if type(provider_policy) is not ProviderPolicyRef or not isinstance(
            candidates_by_ticker, Mapping
        ):
            raise _error("SYNTHETIC_RESOLVER_INVALID", "configuration")
        checked: dict[str, tuple[ProviderResolutionCandidate, ...]] = {}
        for raw_ticker, raw_candidates in cast(
            Mapping[object, object], candidates_by_ticker
        ).items():
            if (
                type(raw_ticker) is not str
                or raw_ticker != raw_ticker.upper()
                or not raw_ticker
                or isinstance(raw_candidates, (str, bytes, bytearray))
                or not isinstance(raw_candidates, Iterable)
            ):
                raise _error("SYNTHETIC_RESOLVER_INVALID", "candidates")
            candidates = tuple(raw_candidates)
            if any(type(candidate) is not ProviderResolutionCandidate for candidate in candidates):
                raise _error("SYNTHETIC_RESOLVER_INVALID", "candidates")
            checked[raw_ticker] = candidates
        self.provider_policy = provider_policy
        self._candidates = tuple(sorted(checked.items()))

    @property
    def network_call_count(self) -> int:
        return _ZERO_NETWORK_CALLS

    def resolve(self, request: ResolutionRequest) -> ProviderResolutionRecord:
        if (
            type(request) is not ResolutionRequest
            or request.provider_policy != self.provider_policy
        ):
            raise _error("SYNTHETIC_RESOLUTION_REQUEST_INVALID", "request")
        candidates = dict(self._candidates).get(request.lookup_ticker, ())
        return resolve_candidate(request, candidates)


@dataclass(frozen=True, slots=True, init=False)
class AcquisitionScriptStep:
    """One immutable success or failure in a finite acquisition replay."""

    retrieval_instant: datetime
    raw_response: bytes | None
    canonical_records: tuple[CanonicalAcquisitionRecord, ...]
    failure_code: FailureCode | None
    remediation_code: FailureCode | None

    def __init__(
        self,
        *,
        retrieval_instant: object,
        raw_response: object,
        canonical_records: object,
        failure_code: object,
        remediation_code: object,
    ) -> None:
        try:
            checked_instant = to_utc_instant(retrieval_instant)
        except ValueError:
            raise _error("SYNTHETIC_SCRIPT_INVALID", "retrieval_instant") from None
        if isinstance(canonical_records, (str, bytes, bytearray)) or not isinstance(
            canonical_records, Iterable
        ):
            raise _error("SYNTHETIC_SCRIPT_INVALID", "canonical_records")
        checked_records = tuple(canonical_records)
        if any(type(record) is not CanonicalAcquisitionRecord for record in checked_records):
            raise _error("SYNTHETIC_SCRIPT_INVALID", "canonical_records")
        success = failure_code is None and remediation_code is None
        if success:
            if type(raw_response) is not bytes or not checked_records:
                raise _error("SYNTHETIC_SCRIPT_INVALID", "success")
        elif (
            type(failure_code) is not FailureCode
            or type(remediation_code) is not FailureCode
            or raw_response is not None
            or checked_records
        ):
            raise _error("SYNTHETIC_SCRIPT_INVALID", "failure")
        object.__setattr__(self, "retrieval_instant", checked_instant)
        object.__setattr__(self, "raw_response", raw_response)
        object.__setattr__(self, "canonical_records", checked_records)
        object.__setattr__(self, "failure_code", failure_code)
        object.__setattr__(self, "remediation_code", remediation_code)

    @classmethod
    def success(
        cls,
        retrieval_instant: object,
        raw_response: object,
        canonical_records: object,
    ) -> Self:
        return cls(
            retrieval_instant=retrieval_instant,
            raw_response=raw_response,
            canonical_records=canonical_records,
            failure_code=None,
            remediation_code=None,
        )

    @classmethod
    def failure(
        cls,
        retrieval_instant: object,
        failure_code: object,
        remediation_code: object,
    ) -> Self:
        return cls(
            retrieval_instant=retrieval_instant,
            raw_response=None,
            canonical_records=(),
            failure_code=failure_code,
            remediation_code=remediation_code,
        )

    @property
    def is_success(self) -> bool:
        return self.failure_code is None


class InMemoryAcquisitionAdapter:
    """Finite, deterministic, zero-network implementation of AcquisitionPort."""

    __slots__ = ("_script", "_attempts")

    def __init__(self, script: object) -> None:
        if isinstance(script, (str, bytes, bytearray)) or not isinstance(script, Iterable):
            raise _error("SYNTHETIC_SCRIPT_INVALID", "script")
        checked_script = tuple(script)
        if not checked_script or any(
            type(step) is not AcquisitionScriptStep for step in checked_script
        ):
            raise _error("SYNTHETIC_SCRIPT_INVALID", "script")
        self._script = checked_script
        self._attempts: list[AcquisitionAttempt] = []

    @property
    def network_call_count(self) -> int:
        return _ZERO_NETWORK_CALLS

    @property
    def attempts(self) -> tuple[AcquisitionAttempt, ...]:
        return tuple(self._attempts)

    def acquire(
        self,
        request: AcquisitionRequest,
        *,
        acquisition_attempt_id: str,
    ) -> AcquisitionAttempt:
        if type(request) is not AcquisitionRequest:
            raise _error("SYNTHETIC_ACQUISITION_REQUEST_INVALID", "request")
        if any(
            attempt.acquisition_attempt_id == acquisition_attempt_id for attempt in self._attempts
        ):
            raise _error("SYNTHETIC_ATTEMPT_DUPLICATE", "acquisition_attempt_id")
        ordinal = len(self._attempts)
        if ordinal >= len(self._script):
            raise _error("SYNTHETIC_SCRIPT_EXHAUSTED", "script")
        step = self._script[ordinal]
        if step.is_success:
            if step.raw_response is None:  # pragma: no cover - constructor invariant
                raise _error("SYNTHETIC_SCRIPT_INVALID", "raw_response")
            attempt: AcquisitionAttempt = CompletedAcquisitionAttempt(
                acquisition_attempt_id=acquisition_attempt_id,
                request=request,
                retrieval_instant=step.retrieval_instant,
                safe_response_metadata=SafeResponseMetadata(
                    status_family=2,
                    byte_count=len(step.raw_response),
                ),
                raw_response=step.raw_response,
                canonical_records=step.canonical_records,
                retry_ordinal=ordinal,
            )
        else:
            if step.failure_code is None or step.remediation_code is None:
                raise _error("SYNTHETIC_SCRIPT_INVALID", "failure")
            attempt = FailedAcquisitionAttempt(
                acquisition_attempt_id=acquisition_attempt_id,
                request=request,
                retrieval_instant=step.retrieval_instant,
                failure_code=step.failure_code,
                remediation_code=step.remediation_code,
                retry_ordinal=ordinal,
            )
        self._attempts.append(attempt)
        return attempt


class InMemoryWorkflowStore:
    """Exact, append-only, zero-network application workflow repository fake."""

    __slots__ = ("_workflows",)

    def __init__(self) -> None:
        self._workflows: dict[str, AnalysisWorkflow] = {}

    @property
    def network_call_count(self) -> int:
        return _ZERO_NETWORK_CALLS

    def insert(self, workflow: object) -> None:
        if type(workflow) is not AnalysisWorkflow:
            raise _error("SYNTHETIC_WORKFLOW_INVALID", "workflow")
        if workflow.workflow_id in self._workflows:
            raise _error("SYNTHETIC_WORKFLOW_DUPLICATE", "workflow_id")
        if (
            len(workflow.events) != 1
            or workflow.child_attempts
            or workflow.is_terminal
            or workflow.pending_stale_candidate is not None
            or workflow.stale_cache_consent_snapshot_id is not None
        ):
            raise _error("SYNTHETIC_WORKFLOW_INVALID", "initial_state")
        self._workflows[workflow.workflow_id] = workflow

    def update(self, workflow: object) -> None:
        if type(workflow) is not AnalysisWorkflow:
            raise _error("SYNTHETIC_WORKFLOW_INVALID", "workflow")
        current = self._workflows.get(workflow.workflow_id)
        if current is None:
            raise _error("SYNTHETIC_WORKFLOW_NOT_FOUND", "workflow_id")
        if not _is_valid_workflow_successor(current, workflow):
            raise _error("SYNTHETIC_WORKFLOW_REGRESSION", "workflow")
        self._workflows[workflow.workflow_id] = workflow

    def read_exact(self, workflow_id: object) -> AnalysisWorkflow:
        if type(workflow_id) is not str or workflow_id not in self._workflows:
            raise _error("SYNTHETIC_WORKFLOW_NOT_FOUND", "workflow_id")
        return self._workflows[workflow_id]


def _is_valid_workflow_successor(
    current: AnalysisWorkflow,
    candidate: AnalysisWorkflow,
) -> bool:
    if current.is_terminal or current.workflow_id != candidate.workflow_id:
        return False
    events_extend_one = (
        len(candidate.events) == len(current.events) + 1 and candidate.events[:-1] == current.events
    )
    children_extend_one = (
        len(candidate.child_attempts) == len(current.child_attempts) + 1
        and candidate.child_attempts[:-1] == current.child_attempts
    )
    same_events = candidate.events == current.events
    same_children = candidate.child_attempts == current.child_attempts

    if events_extend_one and same_children and not candidate.is_terminal:
        if candidate.result_attempt_ids or candidate.terminal_at is not None:
            return False
        if candidate.state is WorkflowState.AWAITING_STALE_CACHE_CONSENT:
            return (
                current.pending_stale_candidate is None
                and candidate.pending_stale_candidate is not None
                and candidate.stale_cache_consent_snapshot_id
                == current.stale_cache_consent_snapshot_id
            )
        if current.state is WorkflowState.AWAITING_STALE_CACHE_CONSENT:
            return (
                candidate.state is WorkflowState.SEALING_INPUTS
                and current.pending_stale_candidate is not None
                and candidate.pending_stale_candidate is None
                and candidate.stale_cache_consent_snapshot_id
                == current.pending_stale_candidate.snapshot_id
            )
        return (
            candidate.pending_stale_candidate == current.pending_stale_candidate
            and candidate.stale_cache_consent_snapshot_id == current.stale_cache_consent_snapshot_id
        )

    if children_extend_one and same_events and not candidate.is_terminal:
        return (
            candidate.pending_stale_candidate == current.pending_stale_candidate
            and candidate.stale_cache_consent_snapshot_id == current.stale_cache_consent_snapshot_id
            and not candidate.result_attempt_ids
            and candidate.terminal_at is None
        )

    if same_events and same_children and candidate.is_terminal:
        return (
            candidate.pending_stale_candidate == current.pending_stale_candidate
            and candidate.stale_cache_consent_snapshot_id == current.stale_cache_consent_snapshot_id
        )
    return False
