"""Deterministic status transition, availability, and precedence policies."""

from collections.abc import Iterable
from typing import Final, TypeAlias

from equity_risk_engine.domain.vocabulary import (
    AttemptStatus,
    FindingDisposition,
    FindingSeverity,
    ModelFailurePolicy,
    ModelResultStatus,
    ResultAvailability,
    ValidationStatus,
)

FindingClassification: TypeAlias = tuple[FindingSeverity, FindingDisposition]

_BLOCKING_ERROR_DISPOSITIONS: Final = frozenset(
    {
        FindingDisposition.UNRESOLVED,
        FindingDisposition.ACCEPTED_LIMITATION,
    }
)
_VALID_ATTEMPT_TRANSITIONS: Final = frozenset(
    {
        (AttemptStatus.CREATED, AttemptStatus.RUNNING),
        (AttemptStatus.RUNNING, AttemptStatus.COMPLETED),
        (AttemptStatus.RUNNING, AttemptStatus.COMPLETED_WITH_WARNINGS),
        (AttemptStatus.RUNNING, AttemptStatus.PARTIAL),
        (AttemptStatus.RUNNING, AttemptStatus.FAILED),
        (AttemptStatus.RUNNING, AttemptStatus.CANCELLED),
    }
)
_SUCCESSFUL_MODEL_STATUSES: Final = frozenset(
    {
        ModelResultStatus.COMPLETED,
        ModelResultStatus.COMPLETED_WITH_WARNINGS,
    }
)
_MODEL_AVAILABILITY: Final = {
    ModelResultStatus.COMPLETED: ResultAvailability.AVAILABLE,
    ModelResultStatus.COMPLETED_WITH_WARNINGS: ResultAvailability.AVAILABLE,
    ModelResultStatus.FAILED: ResultAvailability.FAILED,
    ModelResultStatus.NOT_REQUESTED: ResultAvailability.NOT_REQUESTED,
}


def derive_validation_status(findings: Iterable[FindingClassification]) -> ValidationStatus:
    """Derive validation status from immutable severity/disposition classifications."""

    checked_findings = tuple(findings)
    for finding in checked_findings:
        if not isinstance(finding, tuple) or len(finding) != 2:
            raise ValueError("finding must be a typed finding classification")
        severity, disposition = finding
        if type(severity) is not FindingSeverity or type(disposition) is not FindingDisposition:
            raise ValueError("finding must be a typed finding classification")

    blocking_error_present = any(
        severity is FindingSeverity.ERROR and disposition in _BLOCKING_ERROR_DISPOSITIONS
        for severity, disposition in checked_findings
    )
    if blocking_error_present:
        return ValidationStatus.FAILED

    warning_present = any(
        severity in {FindingSeverity.WARNING, FindingSeverity.ERROR}
        for severity, _ in checked_findings
    )
    if warning_present:
        return ValidationStatus.PASSED_WITH_WARNINGS
    return ValidationStatus.PASSED


def is_valid_attempt_transition(current: AttemptStatus, target: AttemptStatus) -> bool:
    """Return whether one exact append-only attempt transition is permitted."""

    if type(current) is not AttemptStatus or type(target) is not AttemptStatus:
        return False
    return (current, target) in _VALID_ATTEMPT_TRANSITIONS


def require_attempt_transition(current: AttemptStatus, target: AttemptStatus) -> None:
    """Reject an untyped or invalid append-only attempt status transition."""

    if type(current) is not AttemptStatus or type(target) is not AttemptStatus:
        raise ValueError("attempt transition requires typed AttemptStatus values")
    if not is_valid_attempt_transition(current, target):
        raise ValueError("invalid attempt status transition")


def availability_for_model_status(status: ModelResultStatus) -> ResultAvailability:
    """Map one typed model result into explicit capability availability."""

    if type(status) is not ModelResultStatus:
        raise ValueError("availability mapping requires typed ModelResultStatus")
    return _MODEL_AVAILABILITY[status]


def derive_attempt_terminal_status(
    core_status: ValidationStatus,
    model_statuses: Iterable[ModelResultStatus],
    failure_policy: ModelFailurePolicy,
) -> AttemptStatus:
    """Derive a terminal attempt status under the accepted model-failure policy."""

    if type(core_status) is not ValidationStatus:
        raise ValueError("attempt policy requires typed ValidationStatus")
    if type(failure_policy) is not ModelFailurePolicy:
        raise ValueError("attempt policy requires typed ModelFailurePolicy")

    checked_model_statuses = tuple(model_statuses)
    if any(type(status) is not ModelResultStatus for status in checked_model_statuses):
        raise ValueError("attempt policy requires typed ModelResultStatus values")

    if core_status is ValidationStatus.FAILED:
        return AttemptStatus.FAILED

    requested_statuses = tuple(
        status for status in checked_model_statuses if status is not ModelResultStatus.NOT_REQUESTED
    )
    failure_present = ModelResultStatus.FAILED in requested_statuses
    success_present = any(status in _SUCCESSFUL_MODEL_STATUSES for status in requested_statuses)

    if failure_present:
        if failure_policy is ModelFailurePolicy.REQUIRE_ALL_MODELS:
            return AttemptStatus.FAILED
        if success_present:
            return AttemptStatus.PARTIAL
        return AttemptStatus.FAILED

    warning_present = core_status is ValidationStatus.PASSED_WITH_WARNINGS or any(
        status is ModelResultStatus.COMPLETED_WITH_WARNINGS for status in requested_statuses
    )
    if warning_present:
        return AttemptStatus.COMPLETED_WITH_WARNINGS
    return AttemptStatus.COMPLETED
