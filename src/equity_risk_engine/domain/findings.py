"""Immutable typed control findings and canonical diagnostic context."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast

from equity_risk_engine.domain.canonical import JSONValue, canonical_json
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.vocabulary import (
    FailureCode,
    FindingCode,
    FindingDisposition,
    FindingScope,
    FindingSeverity,
    FindingStage,
)


class FindingContractError(ValueError):
    """Stable fail-closed error for finding and diagnostic records."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> FindingContractError:
    return FindingContractError(FailureCode(code), field=field)


@dataclass(frozen=True, slots=True, init=False)
class CanonicalObject:
    """An immutable canonical JSON object boundary.

    The canonical text is the stored state. ``canonical_payload`` returns a fresh
    decoded copy, so callers cannot mutate the record through a retained mapping.
    """

    canonical_json_text: str

    def __init__(self, value: object) -> None:
        if not isinstance(value, Mapping):
            raise _error("CANONICAL_OBJECT_INVALID", "value")
        try:
            rendered = canonical_json(value)
            decoded = json.loads(rendered)
        except (ValueError, json.JSONDecodeError):
            raise _error("CANONICAL_OBJECT_INVALID", "value") from None
        if not isinstance(decoded, dict):
            raise _error("CANONICAL_OBJECT_INVALID", "value")
        object.__setattr__(self, "canonical_json_text", rendered)

    def canonical_payload(self) -> dict[str, JSONValue]:
        """Return a fresh ordinary mapping for canonical composition."""

        decoded = json.loads(self.canonical_json_text)
        return cast(dict[str, JSONValue], decoded)


def _entity_ids(value: object) -> tuple[str, ...]:
    if type(value) is not tuple:
        raise _error("CONTROL_FINDING_INVALID", "entity_ids")
    try:
        checked = tuple(normalize_identifier(item) for item in value)
    except ValueError:
        raise _error("CONTROL_FINDING_INVALID", "entity_ids") from None
    if len(set(checked)) != len(checked) or tuple(sorted(checked)) != checked:
        raise _error("CONTROL_FINDING_INVALID", "entity_ids")
    return checked


@dataclass(frozen=True, slots=True, init=False)
class ControlFinding:
    """One immutable, typed control fact; its message never controls behavior."""

    finding_code: FindingCode
    severity: FindingSeverity
    stage: FindingStage
    scope: FindingScope
    entity_ids: tuple[str, ...]
    message: str
    context: CanonicalObject
    policy_version: str
    disposition: FindingDisposition
    diagnostic_reference: str | None

    def __init__(
        self,
        *,
        finding_code: object,
        severity: object,
        stage: object,
        scope: object,
        entity_ids: object,
        message: object,
        context: object,
        policy_version: object,
        disposition: object,
        diagnostic_reference: object = None,
    ) -> None:
        if type(finding_code) is not FindingCode:
            raise _error("CONTROL_FINDING_INVALID", "finding_code")
        if type(severity) is not FindingSeverity:
            raise _error("CONTROL_FINDING_INVALID", "severity")
        if type(stage) is not FindingStage:
            raise _error("CONTROL_FINDING_INVALID", "stage")
        if type(scope) is not FindingScope:
            raise _error("CONTROL_FINDING_INVALID", "scope")
        if type(disposition) is not FindingDisposition:
            raise _error("CONTROL_FINDING_INVALID", "disposition")
        if type(message) is not str or not message or message != message.strip():
            raise _error("CONTROL_FINDING_INVALID", "message")
        try:
            checked_policy = normalize_identifier(policy_version)
            checked_diagnostic = (
                None if diagnostic_reference is None else normalize_identifier(diagnostic_reference)
            )
        except ValueError:
            raise _error("CONTROL_FINDING_INVALID", "identifier") from None
        checked_context = context if type(context) is CanonicalObject else CanonicalObject(context)

        object.__setattr__(self, "finding_code", finding_code)
        object.__setattr__(self, "severity", severity)
        object.__setattr__(self, "stage", stage)
        object.__setattr__(self, "scope", scope)
        object.__setattr__(self, "entity_ids", _entity_ids(entity_ids))
        object.__setattr__(self, "message", message)
        object.__setattr__(self, "context", checked_context)
        object.__setattr__(self, "policy_version", checked_policy)
        object.__setattr__(self, "disposition", disposition)
        object.__setattr__(self, "diagnostic_reference", checked_diagnostic)

    def canonical_payload(self) -> dict[str, object]:
        return {
            "context": self.context.canonical_payload(),
            "diagnostic_reference": self.diagnostic_reference,
            "disposition": self.disposition.value,
            "entity_ids": list(self.entity_ids),
            "finding_code": str(self.finding_code),
            "message": self.message,
            "policy_version": self.policy_version,
            "scope": self.scope.value,
            "severity": self.severity.value,
            "stage": self.stage.value,
        }
