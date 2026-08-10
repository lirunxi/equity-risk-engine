import json
from dataclasses import FrozenInstanceError

import pytest

from equity_risk_engine.domain.findings import (
    CanonicalObject,
    ControlFinding,
    FindingContractError,
)
from equity_risk_engine.domain.vocabulary import (
    FailureCode,
    FindingCode,
    FindingDisposition,
    FindingScope,
    FindingSeverity,
    FindingStage,
)


def _finding(*, message: str = "Covariance requires review") -> ControlFinding:
    source = {"z": [2, 1], "a": {"finite": True}}
    finding = ControlFinding(
        finding_code=FindingCode("COVARIANCE_REVIEW_REQUIRED"),
        severity=FindingSeverity.WARNING,
        stage=FindingStage.FIT,
        scope=FindingScope.MODEL,
        entity_ids=("model-a", "risk-a"),
        message=message,
        context=source,
        policy_version="COVARIANCE_HEALTH_V1",
        disposition=FindingDisposition.UNRESOLVED,
        diagnostic_reference="diagnostic-a",
    )
    source["z"] = []
    return finding


def test_control_finding_has_exact_typed_fields_and_canonical_immutable_context() -> None:
    finding = _finding()

    assert finding.context.canonical_json_text == '{"a":{"finite":true},"z":[2,1]}'
    first = finding.context.canonical_payload()
    first["z"] = []
    assert finding.context.canonical_payload()["z"] == [2, 1]
    assert finding.canonical_payload() == {
        "context": {"a": {"finite": True}, "z": [2, 1]},
        "diagnostic_reference": "diagnostic-a",
        "disposition": "UNRESOLVED",
        "entity_ids": ["model-a", "risk-a"],
        "finding_code": "COVARIANCE_REVIEW_REQUIRED",
        "message": "Covariance requires review",
        "policy_version": "COVARIANCE_HEALTH_V1",
        "scope": "MODEL",
        "severity": "WARNING",
        "stage": "FIT",
    }
    json.dumps(finding.canonical_payload())


def test_control_finding_and_context_are_frozen() -> None:
    finding = _finding()

    with pytest.raises(FrozenInstanceError):
        finding.message = "changed"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        finding.context.canonical_json_text = "{}"  # type: ignore[misc]


def test_message_is_not_a_behavioral_code() -> None:
    first = _finding(message="First human explanation")
    second = _finding(message="Different human explanation")

    assert first.finding_code == second.finding_code
    assert first.severity is second.severity
    assert first.message != second.message


@pytest.mark.parametrize(
    ("field", "override"),
    (
        ("finding_code", "NOT_TYPED"),
        ("severity", "WARNING"),
        ("stage", "FIT"),
        ("scope", "MODEL"),
        ("entity_ids", ("risk-a", "model-a")),
        ("message", " surrounding "),
        ("context", []),
        ("policy_version", ""),
        ("disposition", "UNRESOLVED"),
    ),
)
def test_control_finding_rejects_untyped_or_noncanonical_fields(
    field: str,
    override: object,
) -> None:
    values: dict[str, object] = {
        "finding_code": FindingCode("CODE_A"),
        "severity": FindingSeverity.INFO,
        "stage": FindingStage.VALIDATION,
        "scope": FindingScope.DATASET,
        "entity_ids": ("a", "b"),
        "message": "Valid message",
        "context": {},
        "policy_version": "POLICY_V1",
        "disposition": FindingDisposition.NOT_APPLICABLE,
    }
    values[field] = override

    with pytest.raises(FindingContractError):
        ControlFinding(**values)


def test_canonical_object_rejects_nonobjects_and_nonfinite_values() -> None:
    invalid_values: tuple[object, ...] = ([], {"bad": float("nan")})
    for value in invalid_values:
        with pytest.raises(FindingContractError) as captured:
            CanonicalObject(value)
        assert captured.value.code == FailureCode("CANONICAL_OBJECT_INVALID")
