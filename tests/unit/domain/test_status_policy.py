from enum import StrEnum
from itertools import permutations, product
from typing import Any, cast

import pytest

from equity_risk_engine.domain.status_policy import (
    availability_for_model_status,
    derive_attempt_terminal_status,
    derive_validation_status,
    is_valid_attempt_transition,
    require_attempt_transition,
)
from equity_risk_engine.domain.vocabulary import (
    AttemptStatus,
    FindingDisposition,
    FindingSeverity,
    ModelFailurePolicy,
    ModelResultStatus,
    ResultAvailability,
    ValidationStatus,
)


def _parse(enum_type: type[StrEnum], value: str) -> StrEnum:
    return enum_type(value)


def test_attempt_transition_matrix_is_exhaustive(m1_002_fixture: dict[str, Any]) -> None:
    expected = {
        (AttemptStatus(current), AttemptStatus(target))
        for current, target in m1_002_fixture["valid_attempt_transitions"]
    }

    for current, target in product(AttemptStatus, repeat=2):
        is_expected = (current, target) in expected
        assert is_valid_attempt_transition(current, target) is is_expected
        if is_expected:
            require_attempt_transition(current, target)
        else:
            with pytest.raises(ValueError, match="invalid attempt status transition"):
                require_attempt_transition(current, target)


def test_attempt_transitions_reject_cross_enum_string_aliases() -> None:
    aliased_failed = cast(AttemptStatus, ValidationStatus.FAILED)

    assert not is_valid_attempt_transition(AttemptStatus.RUNNING, aliased_failed)
    with pytest.raises(ValueError, match="typed AttemptStatus"):
        require_attempt_transition(AttemptStatus.RUNNING, aliased_failed)


def test_availability_mapping_matches_fixture(m1_002_fixture: dict[str, Any]) -> None:
    expected = m1_002_fixture["availability_mapping"]

    assert set(expected) == {status.value for status in ModelResultStatus}
    for model_status, availability in expected.items():
        assert availability_for_model_status(ModelResultStatus(model_status)) is ResultAvailability(
            availability
        )


def test_availability_mapping_rejects_cross_enum_string_alias() -> None:
    aliased_failed = cast(ModelResultStatus, ValidationStatus.FAILED)

    with pytest.raises(ValueError, match="typed ModelResultStatus"):
        availability_for_model_status(aliased_failed)


def test_validation_precedence_matches_fixture(m1_002_fixture: dict[str, Any]) -> None:
    for case in m1_002_fixture["validation_precedence"]:
        findings = [
            (FindingSeverity(severity), FindingDisposition(disposition))
            for severity, disposition in case["findings"]
        ]

        assert derive_validation_status(findings) is ValidationStatus(case["expected"])


def test_validation_precedence_is_order_independent() -> None:
    findings = (
        (FindingSeverity.INFO, FindingDisposition.UNRESOLVED),
        (FindingSeverity.WARNING, FindingDisposition.ACCEPTED_LIMITATION),
        (FindingSeverity.ERROR, FindingDisposition.UNRESOLVED),
    )

    assert {derive_validation_status(order) for order in permutations(findings)} == {
        ValidationStatus.FAILED
    }


def test_validation_precedence_rejects_untyped_classifications() -> None:
    untyped = cast(
        list[tuple[FindingSeverity, FindingDisposition]],
        [("WARNING", "UNRESOLVED")],
    )

    with pytest.raises(ValueError, match="typed finding classification"):
        derive_validation_status(untyped)

    malformed = cast(list[tuple[FindingSeverity, FindingDisposition]], [(FindingSeverity.INFO,)])
    with pytest.raises(ValueError, match="typed finding classification"):
        derive_validation_status(malformed)


def test_validation_type_failure_cannot_be_hidden_by_blocking_error_order() -> None:
    blocking = (FindingSeverity.ERROR, FindingDisposition.UNRESOLVED)
    untyped = cast(tuple[FindingSeverity, FindingDisposition], ("WARNING", "UNRESOLVED"))

    for findings in ((blocking, untyped), (untyped, blocking)):
        with pytest.raises(ValueError, match="typed finding classification"):
            derive_validation_status(findings)


def test_attempt_terminal_policy_matches_fixture(m1_002_fixture: dict[str, Any]) -> None:
    for case in m1_002_fixture["attempt_terminal_cases"]:
        result = derive_attempt_terminal_status(
            ValidationStatus(case["core"]),
            [ModelResultStatus(status) for status in case["models"]],
            ModelFailurePolicy(case["policy"]),
        )

        assert result is AttemptStatus(case["expected"])


def test_attempt_terminal_policy_is_model_order_independent() -> None:
    statuses = (
        ModelResultStatus.COMPLETED_WITH_WARNINGS,
        ModelResultStatus.FAILED,
        ModelResultStatus.NOT_REQUESTED,
    )

    assert {
        derive_attempt_terminal_status(
            ValidationStatus.PASSED,
            order,
            ModelFailurePolicy.ALLOW_PARTIAL_MODELS,
        )
        for order in permutations(statuses)
    } == {AttemptStatus.PARTIAL}


def test_attempt_terminal_policy_rejects_cross_enum_string_aliases() -> None:
    untyped_core = cast(ValidationStatus, ModelResultStatus.FAILED)
    untyped_model = cast(ModelResultStatus, ValidationStatus.FAILED)
    untyped_policy = cast(ModelFailurePolicy, "REQUIRE_ALL_MODELS")

    with pytest.raises(ValueError, match="typed ValidationStatus"):
        derive_attempt_terminal_status(
            untyped_core,
            (),
            ModelFailurePolicy.REQUIRE_ALL_MODELS,
        )
    with pytest.raises(ValueError, match="typed ModelResultStatus"):
        derive_attempt_terminal_status(
            ValidationStatus.PASSED,
            (untyped_model,),
            ModelFailurePolicy.REQUIRE_ALL_MODELS,
        )
    with pytest.raises(ValueError, match="typed ModelFailurePolicy"):
        derive_attempt_terminal_status(ValidationStatus.PASSED, (), untyped_policy)
