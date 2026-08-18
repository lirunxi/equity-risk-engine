"""M7-004 statistical-reference and worker-determinism evidence composition.

This module validates identities and composes already-produced evidence.  It does not
fit a model, generate a scenario, value a position, or calculate a risk measure.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Final, TypeVar, cast

from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.release.contracts import EvidenceStatus

STATISTICAL_EVIDENCE_CONTRACT_V1: Final = "STATISTICAL_EVIDENCE_CONTRACT_V1"
REQUIRED_WORKER_COUNTS: Final = (1, 2, 4)

_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,299}$", re.ASCII)
_SHA256_ID = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)


class StatisticalEvidenceError(ValueError):
    """Stable fail-closed M7-004 evidence validation error."""

    __slots__ = ("code", "field")

    def __init__(self, code: str, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> StatisticalEvidenceError:
    return StatisticalEvidenceError(code, field=field)


def _identifier(value: object, *, field: str) -> str:
    if type(value) is not str or _IDENTIFIER.fullmatch(value) is None:
        raise _error("STATISTICAL_IDENTIFIER_INVALID", field)
    return value


def _digest(value: object, *, field: str) -> str:
    if type(value) is not str or _SHA256_ID.fullmatch(value) is None:
        raise _error("STATISTICAL_DIGEST_INVALID", field)
    return value


def _safe_reference(value: object, *, field: str) -> str:
    if type(value) is not str or not value or "\\" in value or "\x00" in value:
        raise _error("STATISTICAL_REFERENCE_INVALID", field)
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or path.as_posix() != value
        or any(part in {"", ".", ".."} for part in path.parts)
        or path.parts[0] != "statistical-evidence"
    ):
        raise _error("STATISTICAL_REFERENCE_INVALID", field)
    return value


def _duration(value: object) -> float:
    if type(value) not in {int, float}:
        raise _error("STATISTICAL_DURATION_INVALID", "duration_seconds")
    try:
        checked = float(cast(int | float, value))
    except OverflowError:
        raise _error("STATISTICAL_DURATION_INVALID", "duration_seconds") from None
    if not math.isfinite(checked) or not 0 <= checked < 1e9:
        raise _error("STATISTICAL_DURATION_INVALID", "duration_seconds")
    return checked


def _limitations(value: object) -> tuple[str, ...]:
    if type(value) not in {tuple, list}:
        raise _error("STATISTICAL_LIMITATIONS_INVALID", "limitation_ids")
    checked = tuple(
        _identifier(item, field="limitation_ids")
        for item in cast(tuple[object, ...] | list[object], value)
    )
    if checked != tuple(sorted(set(checked))):
        raise _error("STATISTICAL_LIMITATIONS_INVALID", "limitation_ids")
    return checked


class StatisticalReferenceCase(StrEnum):
    """Exact required M7-004 independent-reference inventory."""

    FHS_1D_EXACT_ENUMERATION = "FHS_1D_EXACT_ENUMERATION"
    FHS_10D_EXACT_ENUMERATION = "FHS_10D_EXACT_ENUMERATION"
    DIRECT_HS_10D_SAME_WINDOW = "DIRECT_HS_10D_SAME_WINDOW"
    DELTA_NORMAL_ANALYTICAL_KNOWN_RESULT = "DELTA_NORMAL_ANALYTICAL_KNOWN_RESULT"
    DELTA_T_COVARIANCE_TAILS_EULER = "DELTA_T_COVARIANCE_TAILS_EULER"
    WEIGHTED_TAIL_BOUNDARY = "WEIGHTED_TAIL_BOUNDARY"
    NORMAL_MC_ANALYTICAL_CONVERGENCE = "NORMAL_MC_ANALYTICAL_CONVERGENCE"
    NORMAL_MC_REPLICATED_PRECISION = "NORMAL_MC_REPLICATED_PRECISION"


REQUIRED_STATISTICAL_REFERENCE_CASES: Final = tuple(StatisticalReferenceCase)


class ComparisonRule(StrEnum):
    """Closed comparison rule retained by an executed reference."""

    EXACT_CANONICAL_OUTPUT = "EXACT_CANONICAL_OUTPUT"
    INDEPENDENT_HAND_TOLERANCE = "INDEPENDENT_HAND_TOLERANCE"
    ANALYTICAL_CONVERGENCE_GATES = "ANALYTICAL_CONVERGENCE_GATES"
    REPLICATED_PRECISION_GATES = "REPLICATED_PRECISION_GATES"


class StatisticalExecution(StrEnum):
    """Distinguish actual execution from a configuration-only declaration."""

    EXECUTED = "EXECUTED"
    CONFIGURATION_ONLY = "CONFIGURATION_ONLY"


class ReferenceResultCompleteness(StrEnum):
    """Only a complete sealed source can satisfy M7-004."""

    FULL = "FULL"
    PARTIAL = "PARTIAL"


class EnumerationInputKind(StrEnum):
    """Closed deterministic source-row vocabulary."""

    NORMALIZED_RESIDUAL_ROWS = "NORMALIZED_RESIDUAL_ROWS"
    OBSERVED_RETURN_ROWS = "OBSERVED_RETURN_ROWS"


@dataclass(frozen=True, slots=True, init=False)
class DeterministicEnumerationEvidence:
    """Exact retained row/block enumeration facts; no stochastic fields exist."""

    input_kind: EnumerationInputKind
    source_window_id: str
    ordered_session_digest: str
    source_observation_count: int
    block_length: int
    enumerated_count: int
    chronological: bool
    overlapping: bool
    non_circular: bool
    complete_rows: bool
    equal_weight: bool
    enumeration_id: str

    def __init__(
        self,
        *,
        input_kind: object,
        source_window_id: object,
        ordered_session_digest: object,
        source_observation_count: object,
        block_length: object,
        enumerated_count: object,
        chronological: object,
        overlapping: object,
        non_circular: object,
        complete_rows: object,
        equal_weight: object,
    ) -> None:
        if type(input_kind) is not EnumerationInputKind:
            raise _error("STATISTICAL_ENUMERATION_INVALID", "input_kind")
        for field, value in (
            ("source_observation_count", source_observation_count),
            ("block_length", block_length),
            ("enumerated_count", enumerated_count),
        ):
            if type(value) is not int or value <= 0:
                raise _error("STATISTICAL_ENUMERATION_INVALID", field)
        for field, value in (
            ("chronological", chronological),
            ("overlapping", overlapping),
            ("non_circular", non_circular),
            ("complete_rows", complete_rows),
            ("equal_weight", equal_weight),
        ):
            if type(value) is not bool:
                raise _error("STATISTICAL_ENUMERATION_INVALID", field)
        object.__setattr__(self, "input_kind", input_kind)
        object.__setattr__(
            self,
            "source_window_id",
            _identifier(source_window_id, field="source_window_id"),
        )
        object.__setattr__(
            self,
            "ordered_session_digest",
            _digest(ordered_session_digest, field="ordered_session_digest"),
        )
        object.__setattr__(self, "source_observation_count", source_observation_count)
        object.__setattr__(self, "block_length", block_length)
        object.__setattr__(self, "enumerated_count", enumerated_count)
        object.__setattr__(self, "chronological", chronological)
        object.__setattr__(self, "overlapping", overlapping)
        object.__setattr__(self, "non_circular", non_circular)
        object.__setattr__(self, "complete_rows", complete_rows)
        object.__setattr__(self, "equal_weight", equal_weight)
        object.__setattr__(self, "enumeration_id", canonical_sha256_id(self.identity_payload()))

    def identity_payload(self) -> dict[str, object]:
        return {
            "block_length": self.block_length,
            "chronological": self.chronological,
            "complete_rows": self.complete_rows,
            "enumerated_count": self.enumerated_count,
            "equal_weight": self.equal_weight,
            "input_kind": self.input_kind.value,
            "non_circular": self.non_circular,
            "ordered_session_digest": self.ordered_session_digest,
            "overlapping": self.overlapping,
            "source_observation_count": self.source_observation_count,
            "source_window_id": self.source_window_id,
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"enumeration_id": self.enumeration_id, **self.identity_payload()}

    def validate(self) -> None:
        if canonical_sha256_id(self.identity_payload()) != self.enumeration_id:
            raise _error("STATISTICAL_ENUMERATION_TAMPERED", "enumeration_id")


@dataclass(frozen=True, slots=True, init=False)
class NormalMCExecutionEvidence:
    """Normal-MC-only seed, semantic-stream, replication, and precision lineage."""

    root_seed: int
    semantic_stream_schema_id: str
    semantic_stream_digest: str
    scenario_counts: tuple[int, ...]
    replication_count: int
    precision_evidence_digest: str
    analytical_reference_digest: str
    normal_mc_execution_id: str

    def __init__(
        self,
        *,
        root_seed: object,
        semantic_stream_schema_id: object,
        semantic_stream_digest: object,
        scenario_counts: object,
        replication_count: object,
        precision_evidence_digest: object,
        analytical_reference_digest: object,
    ) -> None:
        if type(root_seed) is not int or not 0 <= root_seed < 2**128:
            raise _error("NORMAL_MC_EVIDENCE_INVALID", "root_seed")
        if type(scenario_counts) not in {tuple, list}:
            raise _error("NORMAL_MC_EVIDENCE_INVALID", "scenario_counts")
        checked_counts = tuple(cast(Sequence[object], scenario_counts))
        if not checked_counts or any(
            type(value) is not int or value <= 0 for value in checked_counts
        ):
            raise _error("NORMAL_MC_EVIDENCE_INVALID", "scenario_counts")
        checked_integer_counts = cast(tuple[int, ...], checked_counts)
        if checked_integer_counts != tuple(sorted(set(checked_integer_counts))):
            raise _error("NORMAL_MC_EVIDENCE_INVALID", "scenario_counts")
        if type(replication_count) is not int or replication_count != 20:
            raise _error("NORMAL_MC_EVIDENCE_INVALID", "replication_count")
        object.__setattr__(self, "root_seed", root_seed)
        object.__setattr__(
            self,
            "semantic_stream_schema_id",
            _identifier(semantic_stream_schema_id, field="semantic_stream_schema_id"),
        )
        object.__setattr__(
            self,
            "semantic_stream_digest",
            _digest(semantic_stream_digest, field="semantic_stream_digest"),
        )
        object.__setattr__(self, "scenario_counts", checked_integer_counts)
        object.__setattr__(self, "replication_count", replication_count)
        object.__setattr__(
            self,
            "precision_evidence_digest",
            _digest(precision_evidence_digest, field="precision_evidence_digest"),
        )
        object.__setattr__(
            self,
            "analytical_reference_digest",
            _digest(analytical_reference_digest, field="analytical_reference_digest"),
        )
        object.__setattr__(
            self,
            "normal_mc_execution_id",
            canonical_sha256_id(self.identity_payload()),
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "analytical_reference_digest": self.analytical_reference_digest,
            "precision_evidence_digest": self.precision_evidence_digest,
            "replication_count": self.replication_count,
            "root_seed": self.root_seed,
            "scenario_counts": list(self.scenario_counts),
            "semantic_stream_digest": self.semantic_stream_digest,
            "semantic_stream_schema_id": self.semantic_stream_schema_id,
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"normal_mc_execution_id": self.normal_mc_execution_id, **self.identity_payload()}

    def validate(self) -> None:
        if canonical_sha256_id(self.identity_payload()) != self.normal_mc_execution_id:
            raise _error("NORMAL_MC_EVIDENCE_TAMPERED", "normal_mc_execution_id")


@dataclass(frozen=True, slots=True)
class _CaseContract:
    algorithm_ids: tuple[str, ...]
    comparison_rule: ComparisonRule
    enumeration: tuple[EnumerationInputKind, int, int, int, bool] | None = None
    normal_mc_counts: tuple[int, ...] | None = None


_CASE_CONTRACTS: Final = {
    StatisticalReferenceCase.FHS_1D_EXACT_ENUMERATION: _CaseContract(
        ("DETERMINISTIC_FILTERED_HISTORICAL_ENUMERATION_1D_V1",),
        ComparisonRule.EXACT_CANONICAL_OUTPUT,
        (EnumerationInputKind.NORMALIZED_RESIDUAL_ROWS, 1250, 1, 1250, False),
    ),
    StatisticalReferenceCase.FHS_10D_EXACT_ENUMERATION: _CaseContract(
        ("DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_ENUMERATION_10D_V1",),
        ComparisonRule.EXACT_CANONICAL_OUTPUT,
        (EnumerationInputKind.NORMALIZED_RESIDUAL_ROWS, 1250, 10, 1241, True),
    ),
    StatisticalReferenceCase.DIRECT_HS_10D_SAME_WINDOW: _CaseContract(
        ("DIRECT_HISTORICAL_10D_ENUMERATION_V1",),
        ComparisonRule.EXACT_CANONICAL_OUTPUT,
        (EnumerationInputKind.OBSERVED_RETURN_ROWS, 1250, 10, 1241, True),
    ),
    StatisticalReferenceCase.DELTA_NORMAL_ANALYTICAL_KNOWN_RESULT: _CaseContract(
        (
            "ANALYTICAL_DELTA_NORMAL_ES_V1",
            "ANALYTICAL_DELTA_NORMAL_V1",
            "ANALYTICAL_DELTA_NORMAL_VAR_V1",
            "ANALYTICAL_EULER_DELTA_NORMAL_CONTRIBUTION_V1",
        ),
        ComparisonRule.INDEPENDENT_HAND_TOLERANCE,
    ),
    StatisticalReferenceCase.DELTA_T_COVARIANCE_TAILS_EULER: _CaseContract(
        (
            "ANALYTICAL_DELTA_T_V1",
            "ANALYTICAL_EULER_STUDENT_T_CONTRIBUTION_V1",
            "COVARIANCE_MATCHED_STUDENT_T_ES_V1",
            "COVARIANCE_MATCHED_STUDENT_T_VAR_V1",
        ),
        ComparisonRule.INDEPENDENT_HAND_TOLERANCE,
    ),
    StatisticalReferenceCase.WEIGHTED_TAIL_BOUNDARY: _CaseContract(
        (
            "EXPLICIT_WEIGHT_NORMALIZATION_V1",
            "WEIGHTED_EMPIRICAL_INVERSE_CDF_V1",
            "WEIGHTED_EXACT_TAIL_MASS_ES_V1",
        ),
        ComparisonRule.EXACT_CANONICAL_OUTPUT,
    ),
    StatisticalReferenceCase.NORMAL_MC_ANALYTICAL_CONVERGENCE: _CaseContract(
        (
            "ANALYTICAL_DELTA_NORMAL_V1",
            "NORMAL_MC_ANALYTICAL_CONVERGENCE_V1",
            "REPLICATED_NORMAL_MC_PRECISION_V1",
            "SEMANTIC_SEEDSEQUENCE_STREAMS_V1",
        ),
        ComparisonRule.ANALYTICAL_CONVERGENCE_GATES,
        normal_mc_counts=(100_000, 250_000, 1_000_000),
    ),
    StatisticalReferenceCase.NORMAL_MC_REPLICATED_PRECISION: _CaseContract(
        (
            "REPLICATED_NORMAL_MC_PRECISION_V1",
            "SEMANTIC_SEEDSEQUENCE_STREAMS_V1",
        ),
        ComparisonRule.REPLICATED_PRECISION_GATES,
        normal_mc_counts=(100_000,),
    ),
}


def required_algorithm_ids(case: StatisticalReferenceCase) -> tuple[str, ...]:
    """Return the exact accepted algorithm inventory for one closed case."""

    if type(case) is not StatisticalReferenceCase:
        raise _error("STATISTICAL_CASE_UNKNOWN", "case")
    return _CASE_CONTRACTS[case].algorithm_ids


def required_comparison_rule(case: StatisticalReferenceCase) -> ComparisonRule:
    """Return the exact accepted comparison rule for one closed case."""

    if type(case) is not StatisticalReferenceCase:
        raise _error("STATISTICAL_CASE_UNKNOWN", "case")
    return _CASE_CONTRACTS[case].comparison_rule


@dataclass(frozen=True, slots=True, init=False)
class StatisticalReferenceEvidence:
    """One executed, retained, sealed and digest-bound independent reference."""

    case: StatisticalReferenceCase
    algorithm_ids: tuple[str, ...]
    attempt_id: str
    evidence_reference: str
    fixture_id: str
    fixture_digest: str
    code_source_id: str
    code_source_digest: str
    dependency_lock_id: str
    dependency_lock_digest: str
    numerical_profile_id: str
    numerical_profile_digest: str
    command_id: str
    command_digest: str
    comparison_rule: ComparisonRule
    tolerance_id: str
    tolerance_digest: str
    independent_reference_digest: str
    observed_result_digest: str
    comparison_result_digest: str
    logical_output_digest: str
    status: EvidenceStatus
    execution: StatisticalExecution
    duration_seconds: float
    retained: bool
    sealed: bool
    result_completeness: ReferenceResultCompleteness
    limitation_ids: tuple[str, ...]
    enumeration: DeterministicEnumerationEvidence | None
    normal_mc: NormalMCExecutionEvidence | None
    evidence_id: str

    def __init__(
        self,
        *,
        case: object,
        algorithm_ids: object,
        attempt_id: object,
        evidence_reference: object,
        fixture_id: object,
        fixture_digest: object,
        code_source_id: object,
        code_source_digest: object,
        dependency_lock_id: object,
        dependency_lock_digest: object,
        numerical_profile_id: object,
        numerical_profile_digest: object,
        command_id: object,
        command_digest: object,
        comparison_rule: object,
        tolerance_id: object,
        tolerance_digest: object,
        independent_reference_digest: object,
        observed_result_digest: object,
        comparison_result_digest: object,
        logical_output_digest: object,
        status: object,
        execution: object,
        duration_seconds: object,
        retained: object,
        sealed: object,
        result_completeness: object,
        limitation_ids: object = (),
        enumeration: object = None,
        normal_mc: object = None,
    ) -> None:
        if type(case) is not StatisticalReferenceCase:
            raise _error("STATISTICAL_CASE_UNKNOWN", "case")
        contract = _CASE_CONTRACTS[case]
        if type(algorithm_ids) not in {tuple, list}:
            raise _error("STATISTICAL_SCOPE_MISMATCH", "algorithm_ids")
        checked_algorithms = tuple(cast(Sequence[object], algorithm_ids))
        if checked_algorithms != contract.algorithm_ids:
            raise _error("STATISTICAL_SCOPE_MISMATCH", "algorithm_ids")
        if type(comparison_rule) is not ComparisonRule or comparison_rule is not (
            contract.comparison_rule
        ):
            raise _error("STATISTICAL_SCOPE_MISMATCH", "comparison_rule")
        self._validate_source_state(
            status=status,
            execution=execution,
            retained=retained,
            sealed=sealed,
            result_completeness=result_completeness,
        )
        self._validate_scope(contract, enumeration=enumeration, normal_mc=normal_mc)

        object.__setattr__(self, "case", case)
        object.__setattr__(self, "algorithm_ids", cast(tuple[str, ...], checked_algorithms))
        for field, value in (
            ("attempt_id", attempt_id),
            ("fixture_id", fixture_id),
            ("code_source_id", code_source_id),
            ("dependency_lock_id", dependency_lock_id),
            ("numerical_profile_id", numerical_profile_id),
            ("command_id", command_id),
            ("tolerance_id", tolerance_id),
        ):
            object.__setattr__(self, field, _identifier(value, field=field))
        object.__setattr__(
            self,
            "evidence_reference",
            _safe_reference(evidence_reference, field="evidence_reference"),
        )
        for field, value in (
            ("fixture_digest", fixture_digest),
            ("code_source_digest", code_source_digest),
            ("dependency_lock_digest", dependency_lock_digest),
            ("numerical_profile_digest", numerical_profile_digest),
            ("command_digest", command_digest),
            ("tolerance_digest", tolerance_digest),
            ("independent_reference_digest", independent_reference_digest),
            ("observed_result_digest", observed_result_digest),
            ("comparison_result_digest", comparison_result_digest),
            ("logical_output_digest", logical_output_digest),
        ):
            object.__setattr__(self, field, _digest(value, field=field))
        if (
            comparison_rule is ComparisonRule.EXACT_CANONICAL_OUTPUT
            and independent_reference_digest != observed_result_digest
        ):
            raise _error("STATISTICAL_REFERENCE_DRIFT", "observed_result_digest")
        object.__setattr__(self, "comparison_rule", comparison_rule)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "execution", execution)
        object.__setattr__(self, "duration_seconds", _duration(duration_seconds))
        object.__setattr__(self, "retained", retained)
        object.__setattr__(self, "sealed", sealed)
        object.__setattr__(self, "result_completeness", result_completeness)
        object.__setattr__(self, "limitation_ids", _limitations(limitation_ids))
        object.__setattr__(self, "enumeration", enumeration)
        object.__setattr__(self, "normal_mc", normal_mc)
        object.__setattr__(self, "evidence_id", canonical_sha256_id(self.identity_payload()))

    @staticmethod
    def _validate_source_state(
        *,
        status: object,
        execution: object,
        retained: object,
        sealed: object,
        result_completeness: object,
    ) -> None:
        if type(status) is not EvidenceStatus or status is not EvidenceStatus.PASSED:
            raise _error("STATISTICAL_EVIDENCE_NOT_PASSED", "status")
        if type(execution) is not StatisticalExecution or execution is not (
            StatisticalExecution.EXECUTED
        ):
            raise _error("STATISTICAL_EVIDENCE_NOT_EXECUTED", "execution")
        if type(retained) is not bool or not retained:
            raise _error("STATISTICAL_EVIDENCE_NOT_RETAINED", "retained")
        if type(sealed) is not bool or not sealed:
            raise _error("STATISTICAL_RESULT_NOT_SEALED", "sealed")
        if (
            type(result_completeness) is not ReferenceResultCompleteness
            or result_completeness is not ReferenceResultCompleteness.FULL
        ):
            raise _error("STATISTICAL_RESULT_NOT_FULL", "result_completeness")

    @staticmethod
    def _validate_scope(
        contract: _CaseContract,
        *,
        enumeration: object,
        normal_mc: object,
    ) -> None:
        expected_enumeration = contract.enumeration
        if expected_enumeration is None:
            if enumeration is not None:
                raise _error("STATISTICAL_SCOPE_MISMATCH", "enumeration")
        else:
            if type(enumeration) is not DeterministicEnumerationEvidence:
                raise _error("STATISTICAL_SCOPE_MISMATCH", "enumeration")
            kind, source_count, block_length, result_count, overlapping = expected_enumeration
            if (
                enumeration.input_kind is not kind
                or enumeration.source_observation_count != source_count
                or enumeration.block_length != block_length
                or enumeration.enumerated_count != result_count
                or enumeration.overlapping is not overlapping
                or not enumeration.chronological
                or not enumeration.non_circular
                or not enumeration.complete_rows
                or not enumeration.equal_weight
            ):
                raise _error("STATISTICAL_SCOPE_MISMATCH", "enumeration")
            enumeration.validate()
        expected_counts = contract.normal_mc_counts
        if expected_counts is None:
            if normal_mc is not None:
                raise _error("STATISTICAL_SCOPE_MISMATCH", "normal_mc")
        else:
            if type(normal_mc) is not NormalMCExecutionEvidence:
                raise _error("NORMAL_MC_EVIDENCE_MISSING", "normal_mc")
            if normal_mc.scenario_counts != expected_counts:
                raise _error("STATISTICAL_SCOPE_MISMATCH", "scenario_counts")
            normal_mc.validate()

    def identity_payload(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "algorithm_ids": list(self.algorithm_ids),
            "attempt_id": self.attempt_id,
            "case": self.case.value,
            "code_source_digest": self.code_source_digest,
            "code_source_id": self.code_source_id,
            "command_digest": self.command_digest,
            "command_id": self.command_id,
            "comparison_result_digest": self.comparison_result_digest,
            "comparison_rule": self.comparison_rule.value,
            "dependency_lock_digest": self.dependency_lock_digest,
            "dependency_lock_id": self.dependency_lock_id,
            "duration_seconds": self.duration_seconds,
            "evidence_reference": self.evidence_reference,
            "execution": self.execution.value,
            "fixture_digest": self.fixture_digest,
            "fixture_id": self.fixture_id,
            "independent_reference_digest": self.independent_reference_digest,
            "limitation_ids": list(self.limitation_ids),
            "logical_output_digest": self.logical_output_digest,
            "numerical_profile_digest": self.numerical_profile_digest,
            "numerical_profile_id": self.numerical_profile_id,
            "observed_result_digest": self.observed_result_digest,
            "result_completeness": self.result_completeness.value,
            "retained": self.retained,
            "sealed": self.sealed,
            "status": self.status.value,
            "tolerance_digest": self.tolerance_digest,
            "tolerance_id": self.tolerance_id,
        }
        if self.enumeration is not None:
            payload["enumeration"] = self.enumeration.canonical_payload()
        if self.normal_mc is not None:
            payload["normal_mc"] = self.normal_mc.canonical_payload()
        return payload

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"evidence_id": self.evidence_id, **self.identity_payload()}

    def validate(self) -> None:
        contract = _CASE_CONTRACTS.get(self.case)
        if contract is None or self.algorithm_ids != contract.algorithm_ids:
            raise _error("STATISTICAL_SCOPE_MISMATCH", "case")
        if self.comparison_rule is not contract.comparison_rule:
            raise _error("STATISTICAL_SCOPE_MISMATCH", "comparison_rule")
        self._validate_source_state(
            status=self.status,
            execution=self.execution,
            retained=self.retained,
            sealed=self.sealed,
            result_completeness=self.result_completeness,
        )
        self._validate_scope(contract, enumeration=self.enumeration, normal_mc=self.normal_mc)
        if (
            self.comparison_rule is ComparisonRule.EXACT_CANONICAL_OUTPUT
            and self.independent_reference_digest != self.observed_result_digest
        ):
            raise _error("STATISTICAL_REFERENCE_DRIFT", "observed_result_digest")
        if canonical_sha256_id(self.identity_payload()) != self.evidence_id:
            raise _error("STATISTICAL_EVIDENCE_TAMPERED", "evidence_id")


@dataclass(frozen=True, slots=True, init=False)
class WorkerExecutionEvidence:
    """One distinct physical execution of the common logical reference command."""

    worker_count: int
    physical_execution_id: str
    physical_execution_digest: str
    attempt_id: str
    evidence_reference: str
    fixture_id: str
    fixture_digest: str
    code_source_id: str
    code_source_digest: str
    dependency_lock_id: str
    dependency_lock_digest: str
    numerical_profile_id: str
    numerical_profile_digest: str
    command_id: str
    command_digest: str
    tolerance_id: str
    tolerance_digest: str
    sealed_result_digest: str
    logical_output_digest: str
    status: EvidenceStatus
    execution: StatisticalExecution
    duration_seconds: float
    retained: bool
    sealed: bool
    result_completeness: ReferenceResultCompleteness
    limitation_ids: tuple[str, ...]
    worker_evidence_id: str

    def __init__(
        self,
        *,
        worker_count: object,
        physical_execution_id: object,
        physical_execution_digest: object,
        attempt_id: object,
        evidence_reference: object,
        fixture_id: object,
        fixture_digest: object,
        code_source_id: object,
        code_source_digest: object,
        dependency_lock_id: object,
        dependency_lock_digest: object,
        numerical_profile_id: object,
        numerical_profile_digest: object,
        command_id: object,
        command_digest: object,
        tolerance_id: object,
        tolerance_digest: object,
        sealed_result_digest: object,
        logical_output_digest: object,
        status: object,
        execution: object,
        duration_seconds: object,
        retained: object,
        sealed: object,
        result_completeness: object,
        limitation_ids: object = (),
    ) -> None:
        if type(worker_count) is not int or worker_count not in REQUIRED_WORKER_COUNTS:
            raise _error("WORKER_COUNT_INVALID", "worker_count")
        StatisticalReferenceEvidence._validate_source_state(
            status=status,
            execution=execution,
            retained=retained,
            sealed=sealed,
            result_completeness=result_completeness,
        )
        object.__setattr__(self, "worker_count", worker_count)
        for field, value in (
            ("physical_execution_id", physical_execution_id),
            ("attempt_id", attempt_id),
            ("fixture_id", fixture_id),
            ("code_source_id", code_source_id),
            ("dependency_lock_id", dependency_lock_id),
            ("numerical_profile_id", numerical_profile_id),
            ("command_id", command_id),
            ("tolerance_id", tolerance_id),
        ):
            object.__setattr__(self, field, _identifier(value, field=field))
        object.__setattr__(
            self,
            "evidence_reference",
            _safe_reference(evidence_reference, field="evidence_reference"),
        )
        for field, value in (
            ("physical_execution_digest", physical_execution_digest),
            ("fixture_digest", fixture_digest),
            ("code_source_digest", code_source_digest),
            ("dependency_lock_digest", dependency_lock_digest),
            ("numerical_profile_digest", numerical_profile_digest),
            ("command_digest", command_digest),
            ("tolerance_digest", tolerance_digest),
            ("sealed_result_digest", sealed_result_digest),
            ("logical_output_digest", logical_output_digest),
        ):
            object.__setattr__(self, field, _digest(value, field=field))
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "execution", execution)
        object.__setattr__(self, "duration_seconds", _duration(duration_seconds))
        object.__setattr__(self, "retained", retained)
        object.__setattr__(self, "sealed", sealed)
        object.__setattr__(self, "result_completeness", result_completeness)
        object.__setattr__(self, "limitation_ids", _limitations(limitation_ids))
        object.__setattr__(
            self,
            "worker_evidence_id",
            canonical_sha256_id(self.identity_payload()),
        )

    def shared_semantics(self) -> tuple[str, ...]:
        return (
            self.fixture_id,
            self.fixture_digest,
            self.code_source_id,
            self.code_source_digest,
            self.dependency_lock_id,
            self.dependency_lock_digest,
            self.numerical_profile_id,
            self.numerical_profile_digest,
            self.command_id,
            self.command_digest,
            self.tolerance_id,
            self.tolerance_digest,
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "attempt_id": self.attempt_id,
            "code_source_digest": self.code_source_digest,
            "code_source_id": self.code_source_id,
            "command_digest": self.command_digest,
            "command_id": self.command_id,
            "dependency_lock_digest": self.dependency_lock_digest,
            "dependency_lock_id": self.dependency_lock_id,
            "duration_seconds": self.duration_seconds,
            "evidence_reference": self.evidence_reference,
            "execution": self.execution.value,
            "fixture_digest": self.fixture_digest,
            "fixture_id": self.fixture_id,
            "limitation_ids": list(self.limitation_ids),
            "logical_output_digest": self.logical_output_digest,
            "numerical_profile_digest": self.numerical_profile_digest,
            "numerical_profile_id": self.numerical_profile_id,
            "physical_execution_digest": self.physical_execution_digest,
            "physical_execution_id": self.physical_execution_id,
            "result_completeness": self.result_completeness.value,
            "retained": self.retained,
            "sealed": self.sealed,
            "sealed_result_digest": self.sealed_result_digest,
            "status": self.status.value,
            "tolerance_digest": self.tolerance_digest,
            "tolerance_id": self.tolerance_id,
            "worker_count": self.worker_count,
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"worker_evidence_id": self.worker_evidence_id, **self.identity_payload()}

    def validate(self) -> None:
        if self.worker_count not in REQUIRED_WORKER_COUNTS:
            raise _error("WORKER_COUNT_INVALID", "worker_count")
        StatisticalReferenceEvidence._validate_source_state(
            status=self.status,
            execution=self.execution,
            retained=self.retained,
            sealed=self.sealed,
            result_completeness=self.result_completeness,
        )
        if canonical_sha256_id(self.identity_payload()) != self.worker_evidence_id:
            raise _error("WORKER_EVIDENCE_TAMPERED", "worker_evidence_id")


_EvidenceT = TypeVar("_EvidenceT")


def _typed_tuple(value: object, expected: type[_EvidenceT], field: str) -> tuple[_EvidenceT, ...]:
    if type(value) not in {tuple, list}:
        raise _error("STATISTICAL_INVENTORY_INVALID", field)
    checked = tuple(cast(Sequence[object], value))
    if any(type(item) is not expected for item in checked):
        raise _error("STATISTICAL_INVENTORY_INVALID", field)
    return cast(tuple[_EvidenceT, ...], checked)


@dataclass(frozen=True, slots=True, init=False)
class StatisticalEvidencePackage:
    """The complete canonical M7-004 case and worker evidence package."""

    references: tuple[StatisticalReferenceEvidence, ...]
    worker_executions: tuple[WorkerExecutionEvidence, ...]
    statistical_evidence_id: str

    def __init__(self, *, references: object, worker_executions: object) -> None:
        checked_references = _typed_tuple(
            references,
            StatisticalReferenceEvidence,
            "references",
        )
        checked_workers = _typed_tuple(
            worker_executions,
            WorkerExecutionEvidence,
            "worker_executions",
        )
        ordered_references = tuple(sorted(checked_references, key=lambda item: item.case.value))
        ordered_workers = tuple(sorted(checked_workers, key=lambda item: item.worker_count))
        self._validate_inventory(ordered_references, ordered_workers)
        object.__setattr__(self, "references", ordered_references)
        object.__setattr__(self, "worker_executions", ordered_workers)
        object.__setattr__(
            self,
            "statistical_evidence_id",
            canonical_sha256_id(self.identity_payload()),
        )

    @staticmethod
    def _validate_inventory(
        references: tuple[StatisticalReferenceEvidence, ...],
        workers: tuple[WorkerExecutionEvidence, ...],
    ) -> None:
        cases = tuple(item.case for item in references)
        if len(cases) != len(set(cases)):
            raise _error("STATISTICAL_REFERENCE_DUPLICATE", "references")
        if set(cases) != set(REQUIRED_STATISTICAL_REFERENCE_CASES):
            raise _error("STATISTICAL_REFERENCE_INCOMPLETE", "references")
        counts = tuple(item.worker_count for item in workers)
        if len(counts) != len(set(counts)):
            raise _error("WORKER_EVIDENCE_DUPLICATE", "worker_executions")
        if set(counts) != set(REQUIRED_WORKER_COUNTS):
            raise _error("WORKER_EVIDENCE_INCOMPLETE", "worker_executions")
        for reference in references:
            reference.validate()
        for worker in workers:
            worker.validate()

        fhs = next(
            item
            for item in references
            if item.case is StatisticalReferenceCase.FHS_10D_EXACT_ENUMERATION
        )
        direct = next(
            item
            for item in references
            if item.case is StatisticalReferenceCase.DIRECT_HS_10D_SAME_WINDOW
        )
        if (
            fhs.enumeration is None
            or direct.enumeration is None
            or fhs.enumeration.source_window_id != direct.enumeration.source_window_id
            or fhs.enumeration.ordered_session_digest != direct.enumeration.ordered_session_digest
        ):
            raise _error("TEN_SESSION_WINDOW_MISMATCH", "references")

        if len({item.shared_semantics() for item in workers}) != 1:
            raise _error("WORKER_SEMANTICS_MISMATCH", "worker_executions")
        if len({item.logical_output_digest for item in workers}) != 1:
            raise _error("WORKER_LOGICAL_OUTPUT_MISMATCH", "worker_executions")
        for field, values in (
            ("physical_execution_id", {item.physical_execution_id for item in workers}),
            ("physical_execution_digest", {item.physical_execution_digest for item in workers}),
            ("attempt_id", {item.attempt_id for item in workers}),
            ("evidence_reference", {item.evidence_reference for item in workers}),
        ):
            if len(values) != len(REQUIRED_WORKER_COUNTS):
                raise _error("WORKER_PHYSICAL_EVIDENCE_NOT_DISTINCT", field)

    def identity_payload(self) -> dict[str, object]:
        return {
            "contract_id": STATISTICAL_EVIDENCE_CONTRACT_V1,
            "references": [item.canonical_payload() for item in self.references],
            "worker_executions": [item.canonical_payload() for item in self.worker_executions],
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {
            "statistical_evidence_id": self.statistical_evidence_id,
            **self.identity_payload(),
        }

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())

    def validate(self) -> None:
        self._validate_inventory(self.references, self.worker_executions)
        if canonical_sha256_id(self.identity_payload()) != self.statistical_evidence_id:
            raise _error("STATISTICAL_PACKAGE_TAMPERED", "statistical_evidence_id")

    def require_complete(self) -> StatisticalEvidencePackage:
        self.validate()
        return self


_ENUMERATION_FIELDS: Final = frozenset(
    {
        "block_length",
        "chronological",
        "complete_rows",
        "enumerated_count",
        "enumeration_id",
        "equal_weight",
        "input_kind",
        "non_circular",
        "ordered_session_digest",
        "overlapping",
        "source_observation_count",
        "source_window_id",
    }
)
_NORMAL_MC_FIELDS: Final = frozenset(
    {
        "analytical_reference_digest",
        "normal_mc_execution_id",
        "precision_evidence_digest",
        "replication_count",
        "root_seed",
        "scenario_counts",
        "semantic_stream_digest",
        "semantic_stream_schema_id",
    }
)
_REFERENCE_FIELDS: Final = frozenset(
    {
        "algorithm_ids",
        "attempt_id",
        "case",
        "code_source_digest",
        "code_source_id",
        "command_digest",
        "command_id",
        "comparison_result_digest",
        "comparison_rule",
        "dependency_lock_digest",
        "dependency_lock_id",
        "duration_seconds",
        "evidence_id",
        "evidence_reference",
        "execution",
        "fixture_digest",
        "fixture_id",
        "independent_reference_digest",
        "limitation_ids",
        "logical_output_digest",
        "numerical_profile_digest",
        "numerical_profile_id",
        "observed_result_digest",
        "result_completeness",
        "retained",
        "sealed",
        "status",
        "tolerance_digest",
        "tolerance_id",
    }
)
_WORKER_FIELDS: Final = frozenset(
    {
        "attempt_id",
        "code_source_digest",
        "code_source_id",
        "command_digest",
        "command_id",
        "dependency_lock_digest",
        "dependency_lock_id",
        "duration_seconds",
        "evidence_reference",
        "execution",
        "fixture_digest",
        "fixture_id",
        "limitation_ids",
        "logical_output_digest",
        "numerical_profile_digest",
        "numerical_profile_id",
        "physical_execution_digest",
        "physical_execution_id",
        "result_completeness",
        "retained",
        "sealed",
        "sealed_result_digest",
        "status",
        "tolerance_digest",
        "tolerance_id",
        "worker_count",
        "worker_evidence_id",
    }
)
_PACKAGE_FIELDS: Final = frozenset(
    {
        "contract_id",
        "references",
        "statistical_evidence_id",
        "worker_executions",
    }
)

_StatisticalEnumT = TypeVar("_StatisticalEnumT", bound=StrEnum)


def _strict_statistical_json(content: bytes) -> object:
    if type(content) is not bytes:
        raise _error("STATISTICAL_PACKAGE_JSON_INVALID", "content")

    def reject_duplicate_pairs(rows: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in rows:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = value
        return result

    def reject_constant(value: str) -> None:
        raise ValueError(value)

    def finite_float(value: str) -> float:
        result = float(value)
        if not math.isfinite(result):
            raise ValueError(value)
        return result

    try:
        decoded = content.decode("utf-8", errors="strict")
        return json.loads(
            decoded,
            object_pairs_hook=reject_duplicate_pairs,
            parse_constant=reject_constant,
            parse_float=finite_float,
        )
    except (UnicodeError, json.JSONDecodeError, ValueError, RecursionError):
        raise _error("STATISTICAL_PACKAGE_JSON_INVALID", "content") from None


def _statistical_mapping(value: object, *, field: str) -> dict[str, object]:
    if type(value) is not dict or any(
        type(key) is not str for key in cast(dict[object, object], value)
    ):
        raise _error("STATISTICAL_PACKAGE_SCHEMA_INVALID", field)
    return cast(dict[str, object], value)


def _closed_statistical_mapping(
    value: object,
    fields: frozenset[str],
    *,
    field: str,
) -> dict[str, object]:
    result = _statistical_mapping(value, field=field)
    if set(result) != fields:
        raise _error("STATISTICAL_PACKAGE_SCHEMA_INVALID", field)
    return result


def _statistical_sequence(value: object, *, field: str) -> tuple[object, ...]:
    if type(value) is not list:
        raise _error("STATISTICAL_PACKAGE_SCHEMA_INVALID", field)
    return tuple(cast(list[object], value))


def _statistical_enum(
    enum_type: type[_StatisticalEnumT],
    value: object,
    *,
    field: str,
) -> _StatisticalEnumT:
    if type(value) is not str:
        raise _error("STATISTICAL_PACKAGE_SCHEMA_INVALID", field)
    try:
        return enum_type(value)
    except ValueError:
        raise _error("STATISTICAL_PACKAGE_SCHEMA_INVALID", field) from None


def _require_statistical_payload(
    actual: Mapping[str, object],
    expected: Mapping[str, object],
    *,
    field: str,
) -> None:
    if actual != expected:
        raise _error("STATISTICAL_PACKAGE_IDENTITY_MISMATCH", field)


def _parse_enumeration(value: object) -> DeterministicEnumerationEvidence:
    row = _closed_statistical_mapping(
        value,
        _ENUMERATION_FIELDS,
        field="references.enumeration",
    )
    result = DeterministicEnumerationEvidence(
        input_kind=_statistical_enum(
            EnumerationInputKind,
            row["input_kind"],
            field="references.enumeration.input_kind",
        ),
        source_window_id=row["source_window_id"],
        ordered_session_digest=row["ordered_session_digest"],
        source_observation_count=row["source_observation_count"],
        block_length=row["block_length"],
        enumerated_count=row["enumerated_count"],
        chronological=row["chronological"],
        overlapping=row["overlapping"],
        non_circular=row["non_circular"],
        complete_rows=row["complete_rows"],
        equal_weight=row["equal_weight"],
    )
    _require_statistical_payload(
        row,
        result.canonical_payload(),
        field="references.enumeration",
    )
    return result


def _parse_normal_mc(value: object) -> NormalMCExecutionEvidence:
    row = _closed_statistical_mapping(
        value,
        _NORMAL_MC_FIELDS,
        field="references.normal_mc",
    )
    result = NormalMCExecutionEvidence(
        root_seed=row["root_seed"],
        semantic_stream_schema_id=row["semantic_stream_schema_id"],
        semantic_stream_digest=row["semantic_stream_digest"],
        scenario_counts=_statistical_sequence(
            row["scenario_counts"],
            field="references.normal_mc.scenario_counts",
        ),
        replication_count=row["replication_count"],
        precision_evidence_digest=row["precision_evidence_digest"],
        analytical_reference_digest=row["analytical_reference_digest"],
    )
    _require_statistical_payload(
        row,
        result.canonical_payload(),
        field="references.normal_mc",
    )
    return result


def _parse_statistical_reference(value: object) -> StatisticalReferenceEvidence:
    unclosed = _statistical_mapping(value, field="references")
    case = _statistical_enum(
        StatisticalReferenceCase,
        unclosed.get("case"),
        field="references.case",
    )
    contract = _CASE_CONTRACTS[case]
    fields = _REFERENCE_FIELDS
    if contract.enumeration is not None:
        fields |= {"enumeration"}
    if contract.normal_mc_counts is not None:
        fields |= {"normal_mc"}
    row = _closed_statistical_mapping(value, fields, field="references")
    result = StatisticalReferenceEvidence(
        case=case,
        algorithm_ids=_statistical_sequence(
            row["algorithm_ids"],
            field="references.algorithm_ids",
        ),
        attempt_id=row["attempt_id"],
        evidence_reference=row["evidence_reference"],
        fixture_id=row["fixture_id"],
        fixture_digest=row["fixture_digest"],
        code_source_id=row["code_source_id"],
        code_source_digest=row["code_source_digest"],
        dependency_lock_id=row["dependency_lock_id"],
        dependency_lock_digest=row["dependency_lock_digest"],
        numerical_profile_id=row["numerical_profile_id"],
        numerical_profile_digest=row["numerical_profile_digest"],
        command_id=row["command_id"],
        command_digest=row["command_digest"],
        comparison_rule=_statistical_enum(
            ComparisonRule,
            row["comparison_rule"],
            field="references.comparison_rule",
        ),
        tolerance_id=row["tolerance_id"],
        tolerance_digest=row["tolerance_digest"],
        independent_reference_digest=row["independent_reference_digest"],
        observed_result_digest=row["observed_result_digest"],
        comparison_result_digest=row["comparison_result_digest"],
        logical_output_digest=row["logical_output_digest"],
        status=_statistical_enum(
            EvidenceStatus,
            row["status"],
            field="references.status",
        ),
        execution=_statistical_enum(
            StatisticalExecution,
            row["execution"],
            field="references.execution",
        ),
        duration_seconds=row["duration_seconds"],
        retained=row["retained"],
        sealed=row["sealed"],
        result_completeness=_statistical_enum(
            ReferenceResultCompleteness,
            row["result_completeness"],
            field="references.result_completeness",
        ),
        limitation_ids=_statistical_sequence(
            row["limitation_ids"],
            field="references.limitation_ids",
        ),
        enumeration=(
            _parse_enumeration(row["enumeration"]) if contract.enumeration is not None else None
        ),
        normal_mc=(
            _parse_normal_mc(row["normal_mc"]) if contract.normal_mc_counts is not None else None
        ),
    )
    _require_statistical_payload(row, result.canonical_payload(), field="references")
    return result


def _parse_worker_execution(value: object) -> WorkerExecutionEvidence:
    row = _closed_statistical_mapping(value, _WORKER_FIELDS, field="worker_executions")
    result = WorkerExecutionEvidence(
        worker_count=row["worker_count"],
        physical_execution_id=row["physical_execution_id"],
        physical_execution_digest=row["physical_execution_digest"],
        attempt_id=row["attempt_id"],
        evidence_reference=row["evidence_reference"],
        fixture_id=row["fixture_id"],
        fixture_digest=row["fixture_digest"],
        code_source_id=row["code_source_id"],
        code_source_digest=row["code_source_digest"],
        dependency_lock_id=row["dependency_lock_id"],
        dependency_lock_digest=row["dependency_lock_digest"],
        numerical_profile_id=row["numerical_profile_id"],
        numerical_profile_digest=row["numerical_profile_digest"],
        command_id=row["command_id"],
        command_digest=row["command_digest"],
        tolerance_id=row["tolerance_id"],
        tolerance_digest=row["tolerance_digest"],
        sealed_result_digest=row["sealed_result_digest"],
        logical_output_digest=row["logical_output_digest"],
        status=_statistical_enum(
            EvidenceStatus,
            row["status"],
            field="worker_executions.status",
        ),
        execution=_statistical_enum(
            StatisticalExecution,
            row["execution"],
            field="worker_executions.execution",
        ),
        duration_seconds=row["duration_seconds"],
        retained=row["retained"],
        sealed=row["sealed"],
        result_completeness=_statistical_enum(
            ReferenceResultCompleteness,
            row["result_completeness"],
            field="worker_executions.result_completeness",
        ),
        limitation_ids=_statistical_sequence(
            row["limitation_ids"],
            field="worker_executions.limitation_ids",
        ),
    )
    _require_statistical_payload(
        row,
        result.canonical_payload(),
        field="worker_executions",
    )
    return result


def parse_statistical_evidence_package(content: bytes) -> StatisticalEvidencePackage:
    """Strictly reconstruct one exact canonical, complete M7-004 package."""

    decoded = _strict_statistical_json(content)
    try:
        canonical_content = canonical_json_bytes(decoded)
    except (TypeError, ValueError, RecursionError):
        raise _error("STATISTICAL_PACKAGE_JSON_INVALID", "content") from None
    if canonical_content != content:
        raise _error("STATISTICAL_PACKAGE_NOT_CANONICAL", "content")

    row = _closed_statistical_mapping(decoded, _PACKAGE_FIELDS, field="package")
    if (
        type(row["contract_id"]) is not str
        or row["contract_id"] != STATISTICAL_EVIDENCE_CONTRACT_V1
    ):
        raise _error("STATISTICAL_PACKAGE_CONTRACT_INVALID", "contract_id")
    result = StatisticalEvidencePackage(
        references=tuple(
            _parse_statistical_reference(item)
            for item in _statistical_sequence(row["references"], field="references")
        ),
        worker_executions=tuple(
            _parse_worker_execution(item)
            for item in _statistical_sequence(
                row["worker_executions"],
                field="worker_executions",
            )
        ),
    )
    _require_statistical_payload(row, result.canonical_payload(), field="package")
    if result.canonical_bytes() != content:
        raise _error("STATISTICAL_PACKAGE_IDENTITY_MISMATCH", "package")
    return result.require_complete()


__all__ = [
    "REQUIRED_STATISTICAL_REFERENCE_CASES",
    "REQUIRED_WORKER_COUNTS",
    "STATISTICAL_EVIDENCE_CONTRACT_V1",
    "ComparisonRule",
    "DeterministicEnumerationEvidence",
    "EnumerationInputKind",
    "NormalMCExecutionEvidence",
    "ReferenceResultCompleteness",
    "StatisticalEvidenceError",
    "StatisticalEvidencePackage",
    "StatisticalExecution",
    "StatisticalReferenceCase",
    "StatisticalReferenceEvidence",
    "WorkerExecutionEvidence",
    "parse_statistical_evidence_package",
    "required_algorithm_ids",
    "required_comparison_rule",
]
