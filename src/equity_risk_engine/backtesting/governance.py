"""Runtime-only D141 holdout lifecycle and D065 evidence assessment.

This module cannot select or promote a model.  Human dispositions and the final
governance record live outside the installed ``equity_risk_engine`` wheel.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Final, cast

from equity_risk_engine.backtesting.contracts import (
    CandidateState,
    ExactSealedPackageReference,
)
from equity_risk_engine.backtesting.evaluation import (
    BacktestEvidenceStatus,
    BacktestTerminalEvidence,
)
from equity_risk_engine.backtesting.protocol import (
    BACKTEST_FAILURE_POLICY_ID,
    BacktestProtocolDraft,
    BacktestProtocolGraph,
    LockedBacktestCandidate,
)
from equity_risk_engine.domain.calculation import CalculationIdentity, RunType
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.market_time import to_utc_instant
from equity_risk_engine.domain.vocabulary import (
    AttemptStatus,
    FailureCode,
    HistoricalMode,
    PortfolioMode,
)

MATERIAL_STATISTICAL_CONCERN: Final = FailureCode("MATERIAL_STATISTICAL_CONCERN")
PROMOTION_ASSESSMENT_POLICY_ID: Final = "D144_POST_EVIDENCE_PROMOTION_ASSESSMENT_V1"
_SHA256_ID: Final = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_UUID4: Final = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.ASCII,
)


class BacktestGovernanceError(ValueError):
    """Stable fail-closed runtime governance error."""

    __slots__ = ("code", "field")

    def __init__(self, code: str | FailureCode, *, field: str) -> None:
        self.code = code if type(code) is FailureCode else FailureCode(cast(str, code))
        self.field = field
        super().__init__(f"{self.code}: invalid {field}")


def _error(code: str | FailureCode, field: str) -> BacktestGovernanceError:
    return BacktestGovernanceError(code, field=field)


def _instant(value: object, *, field: str) -> datetime:
    try:
        return to_utc_instant(value)
    except ValueError:
        raise _error("BACKTEST_HOLDOUT_INSTANT_INVALID", field) from None


def _sha256_id(value: object, *, field: str) -> str:
    if type(value) is not str or _SHA256_ID.fullmatch(value) is None:
        raise _error("BACKTEST_GOVERNANCE_REFERENCE_INVALID", field)
    return value


class HoldoutState(StrEnum):
    DRAFT = "DRAFT"
    LOCKED = "LOCKED"
    OPENED = "OPENED"
    SPENT = "SPENT"


@dataclass(frozen=True, slots=True, init=False)
class HoldoutEvent:
    sequence_number: int
    state: HoldoutState
    event_at: datetime
    protocol_calculation_id: str | None
    previous_event_id: str | None
    event_id: str

    def __init__(
        self,
        *,
        sequence_number: object,
        state: object,
        event_at: object,
        protocol_calculation_id: object,
        previous_event_id: object,
    ) -> None:
        if (
            type(sequence_number) is not int
            or sequence_number < 0
            or type(state) is not HoldoutState
        ):
            raise _error("BACKTEST_HOLDOUT_TRANSITION_INVALID", "event")
        if state is HoldoutState.DRAFT:
            if protocol_calculation_id is not None or previous_event_id is not None:
                raise _error("BACKTEST_HOLDOUT_TRANSITION_INVALID", "draft_event")
            protocol_id = None
        else:
            protocol_id = _sha256_id(
                protocol_calculation_id,
                field="protocol_calculation_id",
            )
            if type(previous_event_id) is not str:
                raise _error("BACKTEST_HOLDOUT_TRANSITION_INVALID", "previous_event_id")
            _sha256_id(previous_event_id, field="previous_event_id")
        instant = _instant(event_at, field="event_at")
        payload = {
            "event_at": instant,
            "previous_event_id": previous_event_id,
            "protocol_calculation_id": protocol_id,
            "sequence_number": sequence_number,
            "state": state.value,
        }
        object.__setattr__(self, "sequence_number", sequence_number)
        object.__setattr__(self, "state", state)
        object.__setattr__(self, "event_at", instant)
        object.__setattr__(self, "protocol_calculation_id", protocol_id)
        object.__setattr__(self, "previous_event_id", previous_event_id)
        object.__setattr__(self, "event_id", canonical_sha256_id(payload))

    def canonical_payload(self) -> dict[str, object]:
        return {
            "event_at": self.event_at,
            "event_id": self.event_id,
            "previous_event_id": self.previous_event_id,
            "protocol_calculation_id": self.protocol_calculation_id,
            "sequence_number": self.sequence_number,
            "state": self.state.value,
        }


@dataclass(frozen=True, slots=True, init=False)
class HoldoutLifecycle:
    draft_id: str
    events: tuple[HoldoutEvent, ...]
    lifecycle_id: str

    def __init__(self, *, draft_id: object, events: object) -> None:
        checked_draft = _sha256_id(draft_id, field="draft_id")
        if (
            type(events) is not tuple
            or not events
            or any(type(row) is not HoldoutEvent for row in events)
        ):
            raise _error("BACKTEST_HOLDOUT_TRANSITION_INVALID", "events")
        typed = cast(tuple[HoldoutEvent, ...], events)
        if typed[0].state is not HoldoutState.DRAFT or typed[0].sequence_number != 0:
            raise _error("BACKTEST_HOLDOUT_TRANSITION_INVALID", "events")
        allowed = {
            HoldoutState.DRAFT: HoldoutState.LOCKED,
            HoldoutState.LOCKED: HoldoutState.OPENED,
            HoldoutState.OPENED: HoldoutState.SPENT,
        }
        for previous, current in zip(typed, typed[1:], strict=False):
            if (
                allowed.get(previous.state) is not current.state
                or current.sequence_number != previous.sequence_number + 1
                or current.previous_event_id != previous.event_id
                or current.event_at < previous.event_at
            ):
                raise _error("BACKTEST_HOLDOUT_TRANSITION_INVALID", "events")
            if (
                previous.protocol_calculation_id is not None
                and current.protocol_calculation_id != previous.protocol_calculation_id
            ):
                raise _error("BACKTEST_HOLDOUT_DEFINITION_MISMATCH", "protocol_calculation_id")
        if len(typed) > 4:
            raise _error("BACKTEST_HOLDOUT_TRANSITION_INVALID", "events")
        payload = {
            "draft_id": checked_draft,
            "events": [row.canonical_payload() for row in typed],
        }
        object.__setattr__(self, "draft_id", checked_draft)
        object.__setattr__(self, "events", typed)
        object.__setattr__(self, "lifecycle_id", canonical_sha256_id(payload))

    @property
    def state(self) -> HoldoutState:
        return self.events[-1].state

    @property
    def protocol_calculation_id(self) -> str | None:
        return self.events[-1].protocol_calculation_id

    def canonical_payload(self) -> dict[str, object]:
        return {
            "draft_id": self.draft_id,
            "events": [row.canonical_payload() for row in self.events],
            "lifecycle_id": self.lifecycle_id,
        }


def _draft_payload(draft: BacktestProtocolDraft) -> dict[str, object]:
    return {
        "end_date": draft.end_date,
        "historical_mode": draft.historical_mode.value,
        "history_origin": draft.history_origin.value,
        "origins": [row.canonical_payload() for row in draft.origins],
        "portfolio_mode": draft.portfolio_mode.value,
        "provider_vintage_domain_id": draft.provider_vintage_domain_id,
        "semantic_root_seed": draft.semantic_root_seed,
        "start_date": draft.start_date,
    }


def create_holdout_draft(
    draft: object,
    *,
    created_at: object,
) -> HoldoutLifecycle:
    if type(draft) is not BacktestProtocolDraft:
        raise _error("BACKTEST_HOLDOUT_TRANSITION_INVALID", "draft")
    draft_id = canonical_sha256_id(_draft_payload(draft))
    event = HoldoutEvent(
        sequence_number=0,
        state=HoldoutState.DRAFT,
        event_at=created_at,
        protocol_calculation_id=None,
        previous_event_id=None,
    )
    return HoldoutLifecycle(draft_id=draft_id, events=(event,))


def lock_holdout(
    lifecycle: object,
    draft: object,
    protocol: object,
) -> HoldoutLifecycle:
    if (
        type(lifecycle) is not HoldoutLifecycle
        or lifecycle.state is not HoldoutState.DRAFT
        or type(draft) is not BacktestProtocolDraft
        or type(protocol) is not BacktestProtocolGraph
    ):
        raise _error("BACKTEST_HOLDOUT_TRANSITION_INVALID", "lock")
    if lifecycle.draft_id != canonical_sha256_id(_draft_payload(draft)) or (
        draft.start_date,
        draft.end_date,
        draft.portfolio_mode,
        draft.historical_mode,
        draft.history_origin,
        draft.provider_vintage_domain_id,
        draft.semantic_root_seed,
        draft.origins,
    ) != (
        protocol.start_date,
        protocol.end_date,
        protocol.portfolio_mode,
        protocol.historical_mode,
        protocol.history_origin,
        protocol.provider_vintage_domain_id,
        protocol.semantic_root_seed,
        protocol.origins,
    ):
        raise _error("BACKTEST_HOLDOUT_DEFINITION_MISMATCH", "protocol")
    previous = lifecycle.events[-1]
    event = HoldoutEvent(
        sequence_number=1,
        state=HoldoutState.LOCKED,
        event_at=protocol.calculation.as_of_timestamp,
        protocol_calculation_id=protocol.calculation.calculation_id,
        previous_event_id=previous.event_id,
    )
    return HoldoutLifecycle(draft_id=lifecycle.draft_id, events=(*lifecycle.events, event))


def open_and_spend_holdout(
    lifecycle: object,
    protocol: object,
    *,
    opened_at: object,
) -> HoldoutLifecycle:
    """Grant inspection only by atomically returning the irreversible SPENT chain."""

    if type(lifecycle) is not HoldoutLifecycle:
        raise _error("BACKTEST_HOLDOUT_TRANSITION_INVALID", "lifecycle")
    if lifecycle.state is HoldoutState.SPENT:
        raise _error("BACKTEST_HOLDOUT_ALREADY_SPENT", "lifecycle")
    if lifecycle.state is not HoldoutState.LOCKED or type(protocol) is not BacktestProtocolGraph:
        raise _error("BACKTEST_HOLDOUT_TRANSITION_INVALID", "open")
    if lifecycle.protocol_calculation_id != protocol.calculation.calculation_id:
        raise _error("BACKTEST_HOLDOUT_DEFINITION_MISMATCH", "protocol")
    instant = _instant(opened_at, field="opened_at")
    previous = lifecycle.events[-1]
    if instant <= previous.event_at:
        raise _error("BACKTEST_HOLDOUT_TRANSITION_INVALID", "opened_at")
    opened = HoldoutEvent(
        sequence_number=2,
        state=HoldoutState.OPENED,
        event_at=instant,
        protocol_calculation_id=protocol.calculation.calculation_id,
        previous_event_id=previous.event_id,
    )
    spent = HoldoutEvent(
        sequence_number=3,
        state=HoldoutState.SPENT,
        event_at=instant,
        protocol_calculation_id=protocol.calculation.calculation_id,
        previous_event_id=opened.event_id,
    )
    return HoldoutLifecycle(
        draft_id=lifecycle.draft_id,
        events=(*lifecycle.events, opened, spent),
    )


class D065Gate(StrEnum):
    CLEAN_ACCEPTED_SOURCE = "CLEAN_ACCEPTED_SOURCE"
    PROTOCOL_LOCKED_BEFORE_OPEN = "PROTOCOL_LOCKED_BEFORE_OPEN"
    STRICT_POINT_IN_TIME_SNAPSHOT_SCHEDULE = "STRICT_POINT_IN_TIME_SNAPSHOT_SCHEDULE"
    REQUIRE_ALL_MODELS = "REQUIRE_ALL_MODELS"
    MINIMUM_COMPLETE_COMMON_OBSERVATIONS = "MINIMUM_COMPLETE_COMMON_OBSERVATIONS"
    NO_UNRESOLVED_CORE_FAILURE = "NO_UNRESOLVED_CORE_FAILURE"
    NO_INELIGIBLE_FALLBACK_OR_STALE_FIT = "NO_INELIGIBLE_FALLBACK_OR_STALE_FIT"
    REQUIRED_OUTPUTS_AND_CONTRIBUTIONS = "REQUIRED_OUTPUTS_AND_CONTRIBUTIONS"
    NUMERICAL_UNCERTAINTY_AND_CONVERGENCE = "NUMERICAL_UNCERTAINTY_AND_CONVERGENCE"
    NO_PREVENTABLE_REQUIRED_TEST_GAP = "NO_PREVENTABLE_REQUIRED_TEST_GAP"
    INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL = "INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL"


D065_GATE_ORDER: Final = tuple(D065Gate)


class GateStatus(StrEnum):
    SATISFIED = "SATISFIED"
    UNSATISFIED = "UNSATISFIED"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    NOT_EVALUATED = "NOT_EVALUATED"


@dataclass(frozen=True, slots=True)
class GateResult:
    gate: D065Gate
    status: GateStatus
    evidence_reference_ids: tuple[str, ...]
    reason_codes: tuple[FailureCode, ...]

    def __post_init__(self) -> None:
        if (
            type(self.gate) is not D065Gate
            or type(self.status) is not GateStatus
            or type(self.evidence_reference_ids) is not tuple
            or any(type(row) is not str or not row for row in self.evidence_reference_ids)
            or type(self.reason_codes) is not tuple
            or any(type(row) is not FailureCode for row in self.reason_codes)
            or self.evidence_reference_ids != tuple(sorted(set(self.evidence_reference_ids)))
            or self.reason_codes != tuple(sorted(set(self.reason_codes), key=lambda row: row.value))
        ):
            raise _error("PROMOTION_GATE_RESULT_INVALID", "gate_result")
        if self.status is GateStatus.SATISFIED and self.reason_codes:
            raise _error("PROMOTION_GATE_RESULT_INVALID", "reason_codes")
        if self.status is GateStatus.UNSATISFIED and not self.reason_codes:
            raise _error("PROMOTION_GATE_RESULT_INVALID", "reason_codes")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "evidence_reference_ids": list(self.evidence_reference_ids),
            "gate_id": self.gate.value,
            "reason_codes": [row.value for row in self.reason_codes],
            "status": self.status.value,
        }


@dataclass(frozen=True, slots=True, init=False)
class SourceBaselineAttestation:
    commit_id: str
    code_source_id: str
    configuration_id: str
    clean: bool
    accepted: bool
    attestation_id: str

    def __init__(
        self,
        *,
        commit_id: object,
        code_source_id: object,
        configuration_id: object,
        clean: object,
        accepted: object,
    ) -> None:
        if (
            type(commit_id) is not str
            or not commit_id
            or type(code_source_id) is not str
            or not code_source_id
            or type(configuration_id) is not str
            or not configuration_id
            or type(clean) is not bool
            or type(accepted) is not bool
        ):
            raise _error("PROMOTION_SOURCE_BASELINE_INVALID", "attestation")
        payload = {
            "accepted": accepted,
            "clean": clean,
            "code_source_id": code_source_id,
            "commit_id": commit_id,
            "configuration_id": configuration_id,
        }
        object.__setattr__(self, "commit_id", commit_id)
        object.__setattr__(self, "code_source_id", code_source_id)
        object.__setattr__(self, "configuration_id", configuration_id)
        object.__setattr__(self, "clean", clean)
        object.__setattr__(self, "accepted", accepted)
        object.__setattr__(self, "attestation_id", canonical_sha256_id(payload))


class AuditVerdict(StrEnum):
    PASS = "PASS"
    PASS_WITH_LIMITATIONS = "PASS_WITH_LIMITATIONS"
    FAIL = "FAIL"


@dataclass(frozen=True, slots=True, init=False)
class IndependentAuditAttestation:
    audit_id: str
    evidence_calculation_id: str
    evidence_attempt_id: str
    evidence_package_logical_digest: str
    audited_at: datetime
    verdict: AuditVerdict
    unresolved_critical_count: int
    unresolved_high_count: int
    attestation_id: str

    def __init__(
        self,
        *,
        audit_id: object,
        evidence_calculation_id: object,
        evidence_attempt_id: object,
        evidence_package_logical_digest: object,
        audited_at: object,
        verdict: object,
        unresolved_critical_count: object,
        unresolved_high_count: object,
    ) -> None:
        if (
            type(audit_id) is not str
            or not audit_id
            or type(evidence_attempt_id) is not str
            or _UUID4.fullmatch(evidence_attempt_id) is None
            or type(verdict) is not AuditVerdict
            or type(unresolved_critical_count) is not int
            or unresolved_critical_count < 0
            or type(unresolved_high_count) is not int
            or unresolved_high_count < 0
        ):
            raise _error("PROMOTION_INDEPENDENT_AUDIT_INVALID", "attestation")
        checked_audited_at = _instant(audited_at, field="audited_at")
        payload = {
            "audit_id": audit_id,
            "audited_at": checked_audited_at,
            "evidence_attempt_id": evidence_attempt_id,
            "evidence_calculation_id": _sha256_id(
                evidence_calculation_id,
                field="evidence_calculation_id",
            ),
            "evidence_package_logical_digest": _sha256_id(
                evidence_package_logical_digest,
                field="evidence_package_logical_digest",
            ),
            "unresolved_critical_count": unresolved_critical_count,
            "unresolved_high_count": unresolved_high_count,
            "verdict": verdict.value,
        }
        object.__setattr__(self, "audit_id", audit_id)
        object.__setattr__(self, "audited_at", checked_audited_at)
        object.__setattr__(
            self,
            "evidence_calculation_id",
            payload["evidence_calculation_id"],
        )
        object.__setattr__(self, "evidence_attempt_id", evidence_attempt_id)
        object.__setattr__(
            self,
            "evidence_package_logical_digest",
            payload["evidence_package_logical_digest"],
        )
        object.__setattr__(self, "verdict", verdict)
        object.__setattr__(self, "unresolved_critical_count", unresolved_critical_count)
        object.__setattr__(self, "unresolved_high_count", unresolved_high_count)
        object.__setattr__(self, "attestation_id", canonical_sha256_id(payload))


class ControlAttestationIssuer(StrEnum):
    """Closed authorities permitted to establish one external governance control."""

    SOURCE_BASELINE = "SOURCE_BASELINE"
    SEALED_EVIDENCE_EVALUATOR = "SEALED_EVIDENCE_EVALUATOR"
    NUMERICAL_VALIDATOR = "NUMERICAL_VALIDATOR"
    TEST_QUALIFICATION_AUDITOR = "TEST_QUALIFICATION_AUDITOR"
    INDEPENDENT_AUDITOR = "INDEPENDENT_AUDITOR"


class ExternalControlKind(StrEnum):
    """Externally established controls that can affect runtime review eligibility."""

    CLEAN_ACCEPTED_SOURCE = D065Gate.CLEAN_ACCEPTED_SOURCE
    NO_UNRESOLVED_CORE_FAILURE = D065Gate.NO_UNRESOLVED_CORE_FAILURE
    NO_INELIGIBLE_FALLBACK_OR_STALE_FIT = D065Gate.NO_INELIGIBLE_FALLBACK_OR_STALE_FIT
    REQUIRED_OUTPUTS_AND_CONTRIBUTIONS = D065Gate.REQUIRED_OUTPUTS_AND_CONTRIBUTIONS
    NUMERICAL_UNCERTAINTY_AND_CONVERGENCE = D065Gate.NUMERICAL_UNCERTAINTY_AND_CONVERGENCE
    NO_PREVENTABLE_REQUIRED_TEST_GAP = D065Gate.NO_PREVENTABLE_REQUIRED_TEST_GAP
    INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL = D065Gate.INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL
    MATERIAL_STATISTICAL_CONCERN = "MATERIAL_STATISTICAL_CONCERN"


EXTERNAL_CONTROL_ORDER: Final = tuple(ExternalControlKind)


class ControlAttestationOutcome(StrEnum):
    SATISFIED = "SATISFIED"
    UNSATISFIED = "UNSATISFIED"


_CONTROL_ISSUERS: Final = {
    ExternalControlKind.CLEAN_ACCEPTED_SOURCE: ControlAttestationIssuer.SOURCE_BASELINE,
    ExternalControlKind.NO_UNRESOLVED_CORE_FAILURE: (
        ControlAttestationIssuer.SEALED_EVIDENCE_EVALUATOR
    ),
    ExternalControlKind.NO_INELIGIBLE_FALLBACK_OR_STALE_FIT: (
        ControlAttestationIssuer.SEALED_EVIDENCE_EVALUATOR
    ),
    ExternalControlKind.REQUIRED_OUTPUTS_AND_CONTRIBUTIONS: (
        ControlAttestationIssuer.SEALED_EVIDENCE_EVALUATOR
    ),
    ExternalControlKind.NUMERICAL_UNCERTAINTY_AND_CONVERGENCE: (
        ControlAttestationIssuer.NUMERICAL_VALIDATOR
    ),
    ExternalControlKind.NO_PREVENTABLE_REQUIRED_TEST_GAP: (
        ControlAttestationIssuer.TEST_QUALIFICATION_AUDITOR
    ),
    ExternalControlKind.INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL: (
        ControlAttestationIssuer.INDEPENDENT_AUDITOR
    ),
    ExternalControlKind.MATERIAL_STATISTICAL_CONCERN: (
        ControlAttestationIssuer.SEALED_EVIDENCE_EVALUATOR
    ),
}


@dataclass(frozen=True, slots=True, init=False)
class CandidateControlAttestation:
    """Content-addressed, candidate-scoped evidence for one external control."""

    horizon_sessions: int
    model_id: str
    model_configuration_id: str
    fitted_configuration_identity: str
    model_semantic_version: str
    evaluation_method: str
    evidence_or_attestation_id: str
    issuer: ControlAttestationIssuer
    control_kind: ExternalControlKind
    evaluation_instant: datetime
    outcome: ControlAttestationOutcome
    reason_codes: tuple[FailureCode, ...]
    canonical_digest: str

    def __init__(
        self,
        *,
        horizon_sessions: object,
        model_id: object,
        model_configuration_id: object,
        fitted_configuration_identity: object,
        model_semantic_version: object,
        evaluation_method: object,
        evidence_or_attestation_id: object,
        issuer: object,
        control_kind: object,
        evaluation_instant: object,
        outcome: object,
        reason_codes: object = (),
    ) -> None:
        strings = (
            model_id,
            model_configuration_id,
            model_semantic_version,
            evaluation_method,
        )
        if (
            type(horizon_sessions) is not int
            or horizon_sessions not in {1, 10}
            or any(type(value) is not str or not value for value in strings)
            or type(issuer) is not ControlAttestationIssuer
            or type(control_kind) is not ExternalControlKind
            or _CONTROL_ISSUERS[control_kind] is not issuer
            or type(outcome) is not ControlAttestationOutcome
            or type(reason_codes) is not tuple
            or any(type(code) is not FailureCode for code in reason_codes)
        ):
            raise _error("PROMOTION_CONTROL_ATTESTATION_INVALID", "attestation")
        checked_reasons = tuple(sorted(set(cast(tuple[FailureCode, ...], reason_codes))))
        if (outcome is ControlAttestationOutcome.UNSATISFIED) != bool(checked_reasons):
            raise _error("PROMOTION_CONTROL_ATTESTATION_INVALID", "reason_codes")
        payload = {
            "control_kind": control_kind.value,
            "evaluation_instant": _instant(
                evaluation_instant,
                field="control_evaluation_instant",
            ),
            "evaluation_method": evaluation_method,
            "evidence_or_attestation_id": _sha256_id(
                evidence_or_attestation_id,
                field="evidence_or_attestation_id",
            ),
            "fitted_configuration_identity": _sha256_id(
                fitted_configuration_identity,
                field="fitted_configuration_identity",
            ),
            "horizon_sessions": horizon_sessions,
            "issuer": issuer.value,
            "model_configuration_id": model_configuration_id,
            "model_id": model_id,
            "model_semantic_version": model_semantic_version,
            "outcome": outcome.value,
            "reason_codes": [code.value for code in checked_reasons],
        }
        for field, value in payload.items():
            object.__setattr__(self, field, value)
        object.__setattr__(self, "issuer", issuer)
        object.__setattr__(self, "control_kind", control_kind)
        object.__setattr__(self, "outcome", outcome)
        object.__setattr__(self, "reason_codes", checked_reasons)
        object.__setattr__(self, "canonical_digest", canonical_sha256_id(payload))

    @property
    def scope_key(self) -> tuple[int, str, str, str, str, str]:
        return (
            self.horizon_sessions,
            self.model_id,
            self.evaluation_method,
            self.model_semantic_version,
            self.model_configuration_id,
            self.fitted_configuration_identity,
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "canonical_digest": self.canonical_digest,
            "control_kind": self.control_kind.value,
            "evaluation_instant": self.evaluation_instant,
            "evaluation_method": self.evaluation_method,
            "evidence_or_attestation_id": self.evidence_or_attestation_id,
            "fitted_configuration_identity": self.fitted_configuration_identity,
            "horizon_sessions": self.horizon_sessions,
            "issuer": self.issuer.value,
            "model_configuration_id": self.model_configuration_id,
            "model_id": self.model_id,
            "model_semantic_version": self.model_semantic_version,
            "outcome": self.outcome.value,
            "reason_codes": [code.value for code in self.reason_codes],
        }

    def digest_is_valid(self) -> bool:
        try:
            payload = self.canonical_payload()
            digest = cast(str, payload.pop("canonical_digest"))
            return digest == canonical_sha256_id(payload)
        except (AttributeError, TypeError, ValueError):
            return False


@dataclass(frozen=True, slots=True)
class CandidateControlEvidence:
    horizon_sessions: int
    model_id: str
    model_configuration_id: str
    fitted_configuration_identity: str
    model_semantic_version: str
    evaluation_method: str
    attestations: tuple[CandidateControlAttestation, ...]

    def __post_init__(self) -> None:
        if (
            type(self.horizon_sessions) is not int
            or self.horizon_sessions not in {1, 10}
            or type(self.model_id) is not str
            or not self.model_id
            or type(self.model_configuration_id) is not str
            or not self.model_configuration_id
            or type(self.model_semantic_version) is not str
            or not self.model_semantic_version
            or type(self.evaluation_method) is not str
            or not self.evaluation_method
            or _SHA256_ID.fullmatch(self.fitted_configuration_identity) is None
            or type(self.attestations) is not tuple
            or any(type(row) is not CandidateControlAttestation for row in self.attestations)
        ):
            raise _error("PROMOTION_CONTROL_EVIDENCE_INVALID", "candidate_key")
        expected_scope = (
            self.horizon_sessions,
            self.model_id,
            self.evaluation_method,
            self.model_semantic_version,
            self.model_configuration_id,
            self.fitted_configuration_identity,
        )
        if tuple(row.control_kind for row in self.attestations) != EXTERNAL_CONTROL_ORDER or any(
            row.scope_key != expected_scope for row in self.attestations
        ):
            raise _error("PROMOTION_CONTROL_EVIDENCE_INVALID", "attestations")

    @property
    def key(self) -> tuple[int, str, str]:
        return (self.horizon_sessions, self.model_id, self.evaluation_method)

    def attestation(self, kind: ExternalControlKind) -> CandidateControlAttestation:
        return self.attestations[EXTERNAL_CONTROL_ORDER.index(kind)]


@dataclass(frozen=True, slots=True)
class PromotionAssessmentRow:
    horizon_sessions: int
    model_id: str
    model_configuration_id: str
    fitted_configuration_identity: str
    model_semantic_version: str
    evaluation_method: str
    candidate_state: CandidateState
    control_attestations: tuple[CandidateControlAttestation, ...]
    gate_results: tuple[GateResult, ...]
    blocking_reason_codes: tuple[FailureCode, ...]
    material_concern_codes: tuple[FailureCode, ...]
    complete_common_observation_count: int
    longest_consecutive_common_observation_count: int
    full_common_schedule: bool
    runtime_promotion_permitted: bool = False

    def __post_init__(self) -> None:
        if (
            type(self.candidate_state) is not CandidateState
            or type(self.horizon_sessions) is not int
            or self.horizon_sessions not in {1, 10}
            or any(
                type(value) is not str or not value
                for value in (
                    self.model_id,
                    self.model_configuration_id,
                    self.fitted_configuration_identity,
                    self.model_semantic_version,
                    self.evaluation_method,
                )
            )
            or _SHA256_ID.fullmatch(self.fitted_configuration_identity) is None
            or tuple(row.control_kind for row in self.control_attestations)
            != EXTERNAL_CONTROL_ORDER
            or any(
                not row.digest_is_valid()
                or row.scope_key
                != (
                    self.horizon_sessions,
                    self.model_id,
                    self.evaluation_method,
                    self.model_semantic_version,
                    self.model_configuration_id,
                    self.fitted_configuration_identity,
                )
                for row in self.control_attestations
            )
            or tuple(row.gate for row in self.gate_results) != D065_GATE_ORDER
            or self.blocking_reason_codes
            != tuple(sorted(set(self.blocking_reason_codes), key=lambda row: row.value))
            or self.material_concern_codes
            != tuple(sorted(set(self.material_concern_codes), key=lambda row: row.value))
            or any(
                type(row) is not FailureCode
                for row in (*self.blocking_reason_codes, *self.material_concern_codes)
            )
            or type(self.complete_common_observation_count) is not int
            or self.complete_common_observation_count < 0
            or type(self.longest_consecutive_common_observation_count) is not int
            or not 0
            <= self.longest_consecutive_common_observation_count
            <= self.complete_common_observation_count
            or type(self.full_common_schedule) is not bool
            or self.runtime_promotion_permitted is not False
        ):
            raise _error("PROMOTION_ASSESSMENT_INVALID", "assessment_row")

    @property
    def key(self) -> tuple[int, str, str]:
        return (self.horizon_sessions, self.model_id, self.evaluation_method)

    def canonical_payload(self) -> dict[str, object]:
        return {
            "blocking_reason_codes": [row.value for row in self.blocking_reason_codes],
            "candidate_state": self.candidate_state.value,
            "complete_common_observation_count": self.complete_common_observation_count,
            "control_attestations": [row.canonical_payload() for row in self.control_attestations],
            "evaluation_method": self.evaluation_method,
            "fitted_configuration_identity": self.fitted_configuration_identity,
            "full_common_schedule": self.full_common_schedule,
            "gate_results": [row.canonical_payload() for row in self.gate_results],
            "horizon_sessions": self.horizon_sessions,
            "longest_consecutive_common_observation_count": (
                self.longest_consecutive_common_observation_count
            ),
            "material_concern_codes": [row.value for row in self.material_concern_codes],
            "model_configuration_id": self.model_configuration_id,
            "model_id": self.model_id,
            "model_semantic_version": self.model_semantic_version,
            "runtime_promotion_permitted": self.runtime_promotion_permitted,
        }


@dataclass(frozen=True, slots=True)
class PromotionAssessmentSet:
    protocol_calculation_id: str
    evidence_reference: ExactSealedPackageReference
    holdout_lifecycle_id: str
    holdout_state: HoldoutState
    source_baseline_attestation_id: str
    independent_audit_id: str
    rows: tuple[PromotionAssessmentRow, ...]
    calculation: CalculationIdentity

    def __post_init__(self) -> None:
        if (
            type(self.holdout_state) is not HoldoutState
            or type(self.evidence_reference) is not ExactSealedPackageReference
            or type(self.source_baseline_attestation_id) is not str
            or not self.source_baseline_attestation_id
            or type(self.independent_audit_id) is not str
            or not self.independent_audit_id
            or len(self.rows) != 6
            or tuple(sorted(self.rows, key=lambda row: row.key)) != self.rows
            or len({row.key for row in self.rows}) != 6
            or type(self.calculation) is not CalculationIdentity
            or self.calculation.run_type is not RunType.BACKTEST_PROMOTION_ASSESSMENT
        ):
            raise _error("PROMOTION_ASSESSMENT_INVALID", "rows")
        parameters = {
            "assessment_policy_id": PROMOTION_ASSESSMENT_POLICY_ID,
            "evidence_reference": self.evidence_reference.canonical_payload(),
            "holdout_lifecycle_id": self.holdout_lifecycle_id,
            "holdout_state": self.holdout_state.value,
            "independent_audit_id": self.independent_audit_id,
            "protocol_calculation_id": self.protocol_calculation_id,
            "source_baseline_attestation_id": self.source_baseline_attestation_id,
            "assessments": [row.canonical_payload() for row in self.rows],
        }
        expected = CalculationIdentity(
            run_type=RunType.BACKTEST_PROMOTION_ASSESSMENT,
            as_of_timestamp=self.calculation.as_of_timestamp,
            calculation_parameters=parameters,
            code_source_id=self.calculation.code_source_id,
            configuration_id=self.calculation.configuration_id,
        )
        if expected != self.calculation:
            raise _error("PROMOTION_ASSESSMENT_INVALID", "calculation")

    @property
    def assessment_id(self) -> str:
        return self.calculation.calculation_id

    def canonical_payload(self) -> dict[str, object]:
        return {
            "assessed_at": self.calculation.as_of_timestamp,
            "assessment_calculation_id": self.calculation.calculation_id,
            "assessment_policy_id": PROMOTION_ASSESSMENT_POLICY_ID,
            "evidence_reference": self.evidence_reference.canonical_payload(),
            "holdout_lifecycle_id": self.holdout_lifecycle_id,
            "holdout_state": self.holdout_state.value,
            "independent_audit_id": self.independent_audit_id,
            "protocol_calculation_id": self.protocol_calculation_id,
            "source_baseline_attestation_id": self.source_baseline_attestation_id,
            "assessments": [row.canonical_payload() for row in self.rows],
        }


def _gate(
    gate: D065Gate,
    satisfied: bool,
    references: tuple[str, ...],
    reason_codes: tuple[FailureCode, ...],
) -> GateResult:
    return GateResult(
        gate=gate,
        status=GateStatus.SATISFIED if satisfied else GateStatus.UNSATISFIED,
        evidence_reference_ids=references,
        reason_codes=() if satisfied else tuple(sorted(set(reason_codes))),
    )


def _not_evaluated_gates() -> tuple[GateResult, ...]:
    return tuple(
        GateResult(
            gate=gate,
            status=GateStatus.NOT_EVALUATED,
            evidence_reference_ids=(),
            reason_codes=(),
        )
        for gate in D065_GATE_ORDER
    )


def _not_applicable_gate(
    gate: D065Gate,
    references: tuple[str, ...],
    reason_code: FailureCode,
) -> GateResult:
    return GateResult(
        gate=gate,
        status=GateStatus.NOT_APPLICABLE,
        evidence_reference_ids=tuple(sorted(set(references))),
        reason_codes=(reason_code,),
    )


def _attested_gate(
    gate: D065Gate,
    control: CandidateControlEvidence,
    kind: ExternalControlKind,
) -> GateResult:
    attestation = control.attestation(kind)
    return _gate(
        gate,
        attestation.outcome is ControlAttestationOutcome.SATISFIED,
        (attestation.canonical_digest,),
        attestation.reason_codes,
    )


def _candidate_row(
    candidate: LockedBacktestCandidate,
    protocol: BacktestProtocolGraph,
    holdout: HoldoutLifecycle,
    evidence: BacktestTerminalEvidence,
    evidence_reference: ExactSealedPackageReference,
    control: CandidateControlEvidence,
    source_baseline: SourceBaselineAttestation,
    audit: IndependentAuditAttestation,
) -> PromotionAssessmentRow:
    common_schedule = (
        evidence.one_session_common_schedule
        if candidate.horizon_sessions == 1
        else evidence.ten_session_common_schedule
    )
    common_count = common_schedule.complete_count
    scheduled_count = common_schedule.scheduled_count
    longest = common_schedule.longest_contiguous_segment
    refs = (evidence_reference.package_logical_digest,)
    holdout_ok = (
        holdout.state is HoldoutState.SPENT
        and holdout.protocol_calculation_id == protocol.calculation.calculation_id
        and tuple(row.state for row in holdout.events)
        == (
            HoldoutState.DRAFT,
            HoldoutState.LOCKED,
            HoldoutState.OPENED,
            HoldoutState.SPENT,
        )
        and holdout.events[1].event_at < holdout.events[2].event_at
    )
    mode_ok = (
        protocol.historical_mode is HistoricalMode.STRICT_POINT_IN_TIME
        and protocol.portfolio_mode is PortfolioMode.HISTORICAL_SNAPSHOT_SCHEDULE
        and protocol.lock_spec.forecast_mode.value == "FORWARD_ISSUED"
        and candidate.horizon_sessions == 1
    )
    complete_ok = (
        evidence.status is not BacktestEvidenceStatus.PARTIAL
        and evidence.promotion_sample_eligible
        and common_count == scheduled_count
        and longest >= 1_000
    )
    gates = (
        _attested_gate(
            D065Gate.CLEAN_ACCEPTED_SOURCE,
            control,
            ExternalControlKind.CLEAN_ACCEPTED_SOURCE,
        ),
        _gate(
            D065Gate.PROTOCOL_LOCKED_BEFORE_OPEN,
            holdout_ok,
            (holdout.lifecycle_id,),
            (FailureCode("PROMOTION_HOLDOUT_NOT_PROPERLY_SPENT"),),
        ),
        _gate(
            D065Gate.STRICT_POINT_IN_TIME_SNAPSHOT_SCHEDULE,
            mode_ok,
            (protocol.calculation.calculation_id,),
            (FailureCode("PROMOTION_EVIDENCE_MODE_INELIGIBLE"),),
        ),
        _gate(
            D065Gate.REQUIRE_ALL_MODELS,
            BACKTEST_FAILURE_POLICY_ID == "REQUIRE_ALL_MODELS",
            (protocol.calculation.calculation_id,),
            (FailureCode("PROMOTION_FAILURE_POLICY_INELIGIBLE"),),
        ),
        (
            _gate(
                D065Gate.MINIMUM_COMPLETE_COMMON_OBSERVATIONS,
                complete_ok,
                refs,
                (
                    FailureCode("PROMOTION_EVALUATION_PARTIAL")
                    if evidence.status is BacktestEvidenceStatus.PARTIAL
                    else FailureCode("PROMOTION_COMMON_SCHEDULE_INCOMPLETE")
                    if common_count != scheduled_count
                    else FailureCode("PROMOTION_CONSECUTIVE_SAMPLE_INSUFFICIENT"),
                ),
            )
            if candidate.horizon_sessions == 1
            else _not_applicable_gate(
                D065Gate.MINIMUM_COMPLETE_COMMON_OBSERVATIONS,
                refs,
                FailureCode("PROMOTION_TEN_SESSION_HORIZON_INELIGIBLE"),
            )
        ),
        _attested_gate(
            D065Gate.NO_UNRESOLVED_CORE_FAILURE,
            control,
            ExternalControlKind.NO_UNRESOLVED_CORE_FAILURE,
        ),
        _attested_gate(
            D065Gate.NO_INELIGIBLE_FALLBACK_OR_STALE_FIT,
            control,
            ExternalControlKind.NO_INELIGIBLE_FALLBACK_OR_STALE_FIT,
        ),
        _attested_gate(
            D065Gate.REQUIRED_OUTPUTS_AND_CONTRIBUTIONS,
            control,
            ExternalControlKind.REQUIRED_OUTPUTS_AND_CONTRIBUTIONS,
        ),
        _attested_gate(
            D065Gate.NUMERICAL_UNCERTAINTY_AND_CONVERGENCE,
            control,
            ExternalControlKind.NUMERICAL_UNCERTAINTY_AND_CONVERGENCE,
        ),
        _attested_gate(
            D065Gate.NO_PREVENTABLE_REQUIRED_TEST_GAP,
            control,
            ExternalControlKind.NO_PREVENTABLE_REQUIRED_TEST_GAP,
        ),
        _attested_gate(
            D065Gate.INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL,
            control,
            ExternalControlKind.INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL,
        ),
    )
    blocking = tuple(
        sorted({code for gate in gates for code in gate.reason_codes}, key=lambda row: row.value)
    )
    concern_attestation = control.attestation(ExternalControlKind.MATERIAL_STATISTICAL_CONCERN)
    concerns = (
        concern_attestation.reason_codes
        if concern_attestation.outcome is ControlAttestationOutcome.UNSATISFIED
        else ()
    )
    if gates[2].status is GateStatus.UNSATISFIED:
        state = CandidateState.INELIGIBLE_EVIDENCE_MODE
    elif any(
        gates[index].status is GateStatus.UNSATISFIED for index in (0, 1, 3, 5, 6, 7, 8, 9, 10)
    ):
        state = CandidateState.INELIGIBLE_CONTROL_FAILURE
    elif gates[4].status is GateStatus.UNSATISFIED:
        state = CandidateState.INSUFFICIENT_EVIDENCE
    elif concerns:
        state = CandidateState.EVIDENCE_ELIGIBLE_WITH_MATERIAL_CONCERNS
    else:
        state = CandidateState.ELIGIBLE_FOR_OWNER_REVIEW
    return PromotionAssessmentRow(
        horizon_sessions=candidate.horizon_sessions,
        model_id=candidate.model_id,
        model_configuration_id=candidate.model_configuration_id,
        fitted_configuration_identity=control.fitted_configuration_identity,
        model_semantic_version=candidate.model_semantic_version,
        evaluation_method=candidate.evaluation_method.value,
        candidate_state=state,
        control_attestations=control.attestations,
        gate_results=gates,
        blocking_reason_codes=blocking,
        material_concern_codes=concerns,
        complete_common_observation_count=common_count,
        longest_consecutive_common_observation_count=longest,
        full_common_schedule=common_count == scheduled_count,
    )


def assess_all_candidates(
    protocol: object,
    holdout: object,
    *,
    evidence: object,
    evidence_reference: object,
    control_evidence: object,
    source_baseline: object,
    independent_audit: object,
    assessed_at: object,
    code_source_id: object,
    configuration_id: object,
) -> PromotionAssessmentSet:
    """Create D144's downstream six-row assessment; never a human decision."""

    assessed = _instant(assessed_at, field="assessed_at")
    if (
        type(protocol) is not BacktestProtocolGraph
        or type(holdout) is not HoldoutLifecycle
        or type(evidence) is not BacktestTerminalEvidence
        or type(evidence_reference) is not ExactSealedPackageReference
        or evidence_reference.run_type is not RunType.BACKTEST_EVIDENCE
        or evidence_reference.calculation_id != evidence.calculation.calculation_id
        or evidence.status
        not in {
            BacktestEvidenceStatus.COMPLETED,
            BacktestEvidenceStatus.COMPLETED_WITH_WARNINGS,
        }
        or evidence_reference.attempt_status
        is not {
            BacktestEvidenceStatus.COMPLETED: AttemptStatus.COMPLETED,
            BacktestEvidenceStatus.COMPLETED_WITH_WARNINGS: AttemptStatus.COMPLETED_WITH_WARNINGS,
        }[evidence.status]
        or ("backtest-evidence", "2.0") not in evidence_reference.schema_catalog
        or evidence.protocol_calculation_id != protocol.calculation.calculation_id
        or type(source_baseline) is not SourceBaselineAttestation
        or source_baseline.code_source_id != protocol.calculation.code_source_id
        or source_baseline.configuration_id != protocol.calculation.configuration_id
        or type(independent_audit) is not IndependentAuditAttestation
        or independent_audit.evidence_calculation_id != evidence_reference.calculation_id
        or independent_audit.evidence_attempt_id != evidence_reference.attempt_id
        or independent_audit.evidence_package_logical_digest
        != evidence_reference.package_logical_digest
        or type(control_evidence) is not tuple
        or any(type(row) is not CandidateControlEvidence for row in control_evidence)
    ):
        raise _error("PROMOTION_ASSESSMENT_INVALID", "evidence_inputs")
    candidates = protocol.lock_spec.candidate_registry
    controls = {
        row.key: row for row in cast(tuple[CandidateControlEvidence, ...], control_evidence)
    }
    expected_keys = {
        (row.horizon_sessions, row.model_id, row.evaluation_method.value) for row in candidates
    }
    if len(controls) != 6 or set(controls) != expected_keys:
        raise _error("PROMOTION_ASSESSMENT_INVALID", "control_evidence")
    audit_ok = (
        independent_audit.verdict in {AuditVerdict.PASS, AuditVerdict.PASS_WITH_LIMITATIONS}
        and independent_audit.unresolved_critical_count == 0
        and independent_audit.unresolved_high_count == 0
    )
    for candidate in candidates:
        control = controls[
            (
                candidate.horizon_sessions,
                candidate.model_id,
                candidate.evaluation_method.value,
            )
        ]
        if (
            control.model_configuration_id != candidate.model_configuration_id
            or control.model_semantic_version != candidate.model_semantic_version
        ):
            raise _error("PROMOTION_ASSESSMENT_INVALID", "control_scope")
        for attestation in control.attestations:
            if not attestation.digest_is_valid() or attestation.evaluation_instant > assessed:
                raise _error("PROMOTION_ASSESSMENT_INVALID", "control_attestation")
            if attestation.control_kind is ExternalControlKind.CLEAN_ACCEPTED_SOURCE:
                if attestation.evidence_or_attestation_id != source_baseline.attestation_id or (
                    attestation.outcome is ControlAttestationOutcome.SATISFIED
                ) != (source_baseline.clean and source_baseline.accepted):
                    raise _error("PROMOTION_ASSESSMENT_INVALID", "source_attestation")
            elif (
                attestation.control_kind
                is ExternalControlKind.INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL
            ):
                if (
                    attestation.evidence_or_attestation_id != independent_audit.attestation_id
                    or attestation.evaluation_instant != independent_audit.audited_at
                    or (attestation.outcome is ControlAttestationOutcome.SATISFIED) != audit_ok
                ):
                    raise _error("PROMOTION_ASSESSMENT_INVALID", "audit_attestation")
            elif (
                attestation.evidence_or_attestation_id != evidence_reference.package_logical_digest
                or attestation.evaluation_instant < evidence.calculation.as_of_timestamp
            ):
                raise _error("PROMOTION_ASSESSMENT_INVALID", "evidence_attestation")
    rows = tuple(
        _candidate_row(
            candidate,
            protocol,
            holdout,
            evidence,
            evidence_reference,
            controls[
                (
                    candidate.horizon_sessions,
                    candidate.model_id,
                    candidate.evaluation_method.value,
                )
            ],
            source_baseline,
            independent_audit,
        )
        for candidate in candidates
    )
    ordered = tuple(sorted(rows, key=lambda row: row.key))
    if not evidence.calculation.as_of_timestamp < independent_audit.audited_at <= assessed:
        raise _error("PROMOTION_ASSESSMENT_INVALID", "assessment_sequence")
    payload = {
        "assessment_policy_id": PROMOTION_ASSESSMENT_POLICY_ID,
        "evidence_reference": evidence_reference.canonical_payload(),
        "holdout_lifecycle_id": holdout.lifecycle_id,
        "holdout_state": holdout.state.value,
        "independent_audit_id": independent_audit.audit_id,
        "protocol_calculation_id": protocol.calculation.calculation_id,
        "source_baseline_attestation_id": source_baseline.attestation_id,
        "assessments": [row.canonical_payload() for row in ordered],
    }
    calculation = CalculationIdentity(
        run_type=RunType.BACKTEST_PROMOTION_ASSESSMENT,
        as_of_timestamp=assessed,
        calculation_parameters=payload,
        code_source_id=code_source_id,
        configuration_id=configuration_id,
    )
    return PromotionAssessmentSet(
        protocol_calculation_id=protocol.calculation.calculation_id,
        evidence_reference=evidence_reference,
        holdout_lifecycle_id=holdout.lifecycle_id,
        holdout_state=holdout.state,
        source_baseline_attestation_id=source_baseline.attestation_id,
        independent_audit_id=independent_audit.audit_id,
        rows=ordered,
        calculation=calculation,
    )


__all__ = [
    "D065_GATE_ORDER",
    "MATERIAL_STATISTICAL_CONCERN",
    "PROMOTION_ASSESSMENT_POLICY_ID",
    "AuditVerdict",
    "BacktestGovernanceError",
    "CandidateControlAttestation",
    "CandidateControlEvidence",
    "ControlAttestationIssuer",
    "ControlAttestationOutcome",
    "D065Gate",
    "GateResult",
    "GateStatus",
    "HoldoutEvent",
    "HoldoutLifecycle",
    "HoldoutState",
    "IndependentAuditAttestation",
    "EXTERNAL_CONTROL_ORDER",
    "ExternalControlKind",
    "PromotionAssessmentRow",
    "PromotionAssessmentSet",
    "SourceBaselineAttestation",
    "assess_all_candidates",
    "create_holdout_draft",
    "lock_holdout",
    "open_and_spend_holdout",
]
