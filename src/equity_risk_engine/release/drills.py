"""Pure M7 reproduction, rollback, hotfix, and release-disposition contracts.

This module records plans and evidence only.  It has no filesystem, Git, provider,
network, deletion, branch, tag, or publication capability.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from enum import StrEnum
from hashlib import sha256
from pathlib import PurePosixPath
from types import MappingProxyType
from typing import Any, Final, cast

from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.release.bundle import (
    BoundGateEvidence,
    ReleaseCandidateBinding,
    ReleasePreflight,
    ReleaseReadinessBlocker,
    ReleaseReadinessGate,
)
from equity_risk_engine.release.contracts import (
    AuditRecommendation,
    EvidenceClassification,
)
from equity_risk_engine.release.security import EvidenceExecution

RELEASE_DRILL_CONTRACT_V1: Final = "RELEASE_DRILL_CONTRACT_V1"
CLEAN_REPRODUCTION_CONTRACT_V1: Final = "CLEAN_REPRODUCTION_CONTRACT_V1"
IMMUTABLE_PRESERVATION_CONTRACT_V1: Final = "IMMUTABLE_PRESERVATION_CONTRACT_V1"
ROLLBACK_PLAN_CONTRACT_V1: Final = "ROLLBACK_PLAN_CONTRACT_V1"
HOTFIX_PLAN_CONTRACT_V1: Final = "HOTFIX_PLAN_CONTRACT_V1"
M7_DISPOSITION_CONTRACT_V1: Final = "M7_DISPOSITION_CONTRACT_V1"
RISK_LIMITATIONS_REVIEW_V1: Final = "RISK_LIMITATIONS_REVIEW_V1"
MILESTONE_AUDIT_REPORT_V1: Final = "MILESTONE_AUDIT_REPORT_V1"
AUDIT_ORIGINAL_REQUEST_V1: Final = "AUDIT_ORIGINAL_REQUEST_V1"
AUDIT_FOUNDATION_DECISIONS_V1: Final = "AUDIT_FOUNDATION_DECISIONS_V1"
AUDIT_FINAL_DIFF_V1: Final = "AUDIT_FINAL_DIFF_V1"
AUDIT_MACHINE_SUITE_V1: Final = "AUDIT_MACHINE_SUITE_V1"
FULL_SUITE_COLLECTION_AUTHORITY_UNAVAILABLE: Final = "FULL_SUITE_COLLECTION_AUTHORITY_UNAVAILABLE"
PRE_AUDIT_READINESS_SNAPSHOT_V1: Final = "PRE_AUDIT_READINESS_SNAPSHOT_V1"
RETAINED_AUDIT_PACKAGE_PATH: Final = "audit/retained-audit-package.v1.json"
MILESTONE_AUDIT_REPORT_PATH: Final = "audit/milestone-audit-report.v1.json"
RISK_LIMITATIONS_REVIEW_PATH: Final = "limitations/risk-limitations-review.v1.json"

_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,299}$", re.ASCII)
_DIGEST = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:rc[1-9][0-9]*)?$", re.ASCII)
_TAG = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+(?:-rc\.[1-9][0-9]*)?$", re.ASCII)
_COMMIT = re.compile(r"^[0-9a-f]{40}$", re.ASCII)


class ReleaseDrillError(ValueError):
    """Stable fail-closed M7 drill validation failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: str, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> ReleaseDrillError:
    return ReleaseDrillError(code, field=field)


def _reject_duplicate_json_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_nonfinite_json(value: str) -> None:
    raise ValueError(value)


def _strict_canonical_mapping(
    content: object,
    fields: frozenset[str] | set[str],
    *,
    code: str,
    field: str,
) -> dict[str, Any]:
    if type(content) is not bytes or not content:
        raise _error(code, field)
    try:
        decoded = json.loads(
            content,
            object_pairs_hook=_reject_duplicate_json_keys,
            parse_constant=_reject_nonfinite_json,
        )
        if type(decoded) is not dict or set(cast(dict[object, object], decoded)) != set(fields):
            raise ValueError("closed field set mismatch")
        row = cast(dict[str, Any], decoded)
        if canonical_json_bytes(row) != content:
            raise ValueError("non-canonical JSON")
    except (UnicodeError, json.JSONDecodeError, TypeError, ValueError):
        raise _error(code, field) from None
    return row


def _closed_enum(enum_type: type[StrEnum], value: object, *, code: str, field: str) -> StrEnum:
    if type(value) is not str:
        raise _error(code, field)
    try:
        return enum_type(value)
    except ValueError:
        raise _error(code, field) from None


def _identifier(value: object, *, field: str) -> str:
    if type(value) is not str or _IDENTIFIER.fullmatch(value) is None:
        raise _error("RELEASE_DRILL_IDENTIFIER_INVALID", field)
    return value


def _digest(value: object, *, field: str) -> str:
    if type(value) is not str or _DIGEST.fullmatch(value) is None:
        raise _error("RELEASE_DRILL_DIGEST_INVALID", field)
    return value


def _safe_path(value: object, *, field: str) -> str:
    if type(value) is not str or not value or "\\" in value or "\x00" in value:
        raise _error("RELEASE_DRILL_PATH_INVALID", field)
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or path.as_posix() != value
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise _error("RELEASE_DRILL_PATH_INVALID", field)
    return value


def _version(value: object, *, field: str) -> str:
    if type(value) is not str or _VERSION.fullmatch(value) is None:
        raise _error("RELEASE_DRILL_VERSION_INVALID", field)
    return value


def _expected_tag(version: str) -> str:
    if "rc" in version:
        base, rc = version.split("rc", 1)
        return f"v{base}-rc.{rc}"
    return f"v{version}"


def _patch_release_key(version: str) -> tuple[int, int, int, int, int]:
    matched = _VERSION.fullmatch(version)
    if matched is None:  # validated callers only; keep mutation checks fail closed
        raise _error("RELEASE_DRILL_VERSION_INVALID", "version")
    base, separator, rc = version.partition("rc")
    major, minor, patch = (int(item) for item in base.split("."))
    return major, minor, patch, 0 if separator else 1, int(rc) if rc else 0


def _sorted_identifiers(value: object, *, field: str, allow_empty: bool = False) -> tuple[str, ...]:
    if type(value) not in {tuple, list}:
        raise _error("RELEASE_DRILL_IDENTITY_SET_INVALID", field)
    checked = tuple(_identifier(item, field=field) for item in cast(Sequence[object], value))
    if (not allow_empty and not checked) or checked != tuple(sorted(set(checked))):
        raise _error("RELEASE_DRILL_IDENTITY_SET_INVALID", field)
    return checked


class DrillEvidenceOrigin(StrEnum):
    """Execution truth for a drill or closure evidence record."""

    RETAINED_EXECUTED_EVIDENCE = "RETAINED_EXECUTED_EVIDENCE"
    SYNTHETIC_TEST_FIXTURE = "SYNTHETIC_TEST_FIXTURE"
    CONFIGURED_NOT_EXECUTED = "CONFIGURED_NOT_EXECUTED"


class ReproductionObjectKind(StrEnum):
    """Closed identity/byte inventory for clean candidate reconstruction."""

    SOURCE = "SOURCE"
    DEPENDENCY_LOCK = "DEPENDENCY_LOCK"
    CONFIGURATION = "CONFIGURATION"
    FIXTURE = "FIXTURE"
    SCHEMA_CATALOG = "SCHEMA_CATALOG"
    TEMPLATE_CATALOG = "TEMPLATE_CATALOG"
    WHEEL_DISTRIBUTION = "WHEEL_DISTRIBUTION"
    SDIST_DISTRIBUTION = "SDIST_DISTRIBUTION"
    RELEASE_BUNDLE = "RELEASE_BUNDLE"


@dataclass(frozen=True, slots=True, init=False)
class ImmutableBytes:
    """One immutable identity bound to its exact non-empty bytes."""

    object_id: str
    content: bytes = dataclass_field(repr=False)
    content_digest: str
    byte_length: int

    def __init__(self, *, object_id: object, content: object) -> None:
        if type(content) is not bytes or not content:
            raise _error("RELEASE_DRILL_BYTES_INVALID", "content")
        checked = content
        object.__setattr__(self, "object_id", _identifier(object_id, field="object_id"))
        object.__setattr__(self, "content", checked)
        object.__setattr__(self, "content_digest", f"sha256-{sha256(checked).hexdigest()}")
        object.__setattr__(self, "byte_length", len(checked))

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {
            "byte_length": self.byte_length,
            "content_digest": self.content_digest,
            "object_id": self.object_id,
        }

    def validate(self) -> None:
        _identifier(self.object_id, field="object_id")
        if (
            type(self.content) is not bytes
            or not self.content
            or self.byte_length != len(self.content)
            or self.content_digest != f"sha256-{sha256(self.content).hexdigest()}"
        ):
            raise _error("RELEASE_DRILL_BYTES_IDENTITY_INVALID", "content")


@dataclass(frozen=True, slots=True, init=False)
class CleanReproductionSnapshot:
    """Exact closed reconstruction inventory from one clean source checkout."""

    objects: tuple[tuple[ReproductionObjectKind, ImmutableBytes], ...]
    source_checkout_clean: bool
    snapshot_id: str

    def __init__(self, *, objects: object, source_checkout_clean: object) -> None:
        if type(source_checkout_clean) is not bool or type(objects) not in {tuple, list}:
            raise _error("RELEASE_REPRODUCTION_SNAPSHOT_INVALID", "snapshot")
        rows = tuple(cast(Sequence[object], objects))
        if any(
            type(row) is not tuple
            or len(cast(tuple[object, ...], row)) != 2
            or type(cast(tuple[object, ...], row)[0]) is not ReproductionObjectKind
            or type(cast(tuple[object, ...], row)[1]) is not ImmutableBytes
            for row in rows
        ):
            raise _error("RELEASE_REPRODUCTION_SNAPSHOT_INVALID", "objects")
        typed = cast(tuple[tuple[ReproductionObjectKind, ImmutableBytes], ...], rows)
        if tuple(kind for kind, _ in typed) != tuple(ReproductionObjectKind):
            raise _error("RELEASE_REPRODUCTION_INVENTORY_INCOMPLETE", "objects")
        object.__setattr__(self, "objects", typed)
        object.__setattr__(self, "source_checkout_clean", source_checkout_clean)
        object.__setattr__(self, "snapshot_id", canonical_sha256_id(self.identity_payload()))

    def identity_payload(self) -> dict[str, object]:
        return {
            "contract_id": CLEAN_REPRODUCTION_CONTRACT_V1,
            "objects": [
                {"kind": kind.value, **item.canonical_payload()} for kind, item in self.objects
            ],
            "source_checkout_clean": self.source_checkout_clean,
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"snapshot_id": self.snapshot_id, **self.identity_payload()}

    def item(self, kind: ReproductionObjectKind) -> ImmutableBytes:
        self.validate()
        return self.objects[tuple(ReproductionObjectKind).index(kind)][1]

    def validate(self) -> None:
        if type(self.source_checkout_clean) is not bool or tuple(
            kind for kind, _ in self.objects
        ) != tuple(ReproductionObjectKind):
            raise _error("RELEASE_REPRODUCTION_SNAPSHOT_INVALID", "snapshot")
        for _, item in self.objects:
            item.validate()
        identity = {
            "contract_id": CLEAN_REPRODUCTION_CONTRACT_V1,
            "objects": [
                {"kind": kind.value, **item.canonical_payload()} for kind, item in self.objects
            ],
            "source_checkout_clean": self.source_checkout_clean,
        }
        if self.snapshot_id != canonical_sha256_id(identity):
            raise _error("RELEASE_REPRODUCTION_SNAPSHOT_IDENTITY_INVALID", "snapshot_id")


@dataclass(frozen=True, slots=True, init=False)
class CleanReproductionEvidence:
    """Byte-for-byte clean reconstruction comparison with truthful execution origin."""

    expected: CleanReproductionSnapshot
    reconstructed: CleanReproductionSnapshot
    origin: DrillEvidenceOrigin
    execution: EvidenceExecution
    classification: EvidenceClassification
    retained: bool
    mismatched_kinds: tuple[ReproductionObjectKind, ...]
    reproduction_id: str

    def __init__(
        self,
        *,
        expected: object,
        reconstructed: object,
        origin: object,
        execution: object,
        classification: object,
        retained: object,
    ) -> None:
        if (
            type(expected) is not CleanReproductionSnapshot
            or type(reconstructed) is not CleanReproductionSnapshot
        ):
            raise _error("RELEASE_REPRODUCTION_EVIDENCE_INVALID", "snapshot")
        if (
            type(origin) is not DrillEvidenceOrigin
            or type(execution) is not EvidenceExecution
            or type(classification) is not EvidenceClassification
            or type(retained) is not bool
        ):
            raise _error("RELEASE_REPRODUCTION_EVIDENCE_INVALID", "execution")
        expected_snapshot = expected
        rebuilt_snapshot = reconstructed
        mismatches = tuple(
            kind
            for kind in ReproductionObjectKind
            if (
                expected_snapshot.item(kind).object_id != rebuilt_snapshot.item(kind).object_id
                or expected_snapshot.item(kind).content != rebuilt_snapshot.item(kind).content
            )
        )
        object.__setattr__(self, "expected", expected_snapshot)
        object.__setattr__(self, "reconstructed", rebuilt_snapshot)
        object.__setattr__(self, "origin", origin)
        object.__setattr__(self, "execution", execution)
        object.__setattr__(self, "classification", classification)
        object.__setattr__(self, "retained", retained)
        object.__setattr__(self, "mismatched_kinds", mismatches)
        object.__setattr__(self, "reproduction_id", canonical_sha256_id(self.identity_payload()))

    @property
    def byte_exact(self) -> bool:
        self.validate()
        return (
            not self.mismatched_kinds
            and self.expected.source_checkout_clean
            and self.reconstructed.source_checkout_clean
        )

    @property
    def eligible(self) -> bool:
        self.validate()
        return (
            self.byte_exact
            and self.origin is DrillEvidenceOrigin.RETAINED_EXECUTED_EVIDENCE
            and self.execution is EvidenceExecution.EXECUTED
            and self.classification is EvidenceClassification.SHAREABLE
            and self.retained
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "classification": self.classification.value,
            "contract_id": CLEAN_REPRODUCTION_CONTRACT_V1,
            "execution": self.execution.value,
            "expected": self.expected.canonical_payload(),
            "mismatched_kinds": [item.value for item in self.mismatched_kinds],
            "origin": self.origin.value,
            "reconstructed": self.reconstructed.canonical_payload(),
            "retained": self.retained,
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"reproduction_id": self.reproduction_id, **self.identity_payload()}

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())

    def validate(self) -> None:
        self.expected.validate()
        self.reconstructed.validate()
        expected_mismatches = tuple(
            kind
            for kind in ReproductionObjectKind
            if (
                self.expected.item(kind).object_id != self.reconstructed.item(kind).object_id
                or self.expected.item(kind).content != self.reconstructed.item(kind).content
            )
        )
        if (
            type(self.origin) is not DrillEvidenceOrigin
            or type(self.execution) is not EvidenceExecution
            or type(self.classification) is not EvidenceClassification
            or type(self.retained) is not bool
            or self.mismatched_kinds != expected_mismatches
        ):
            raise _error("RELEASE_REPRODUCTION_EVIDENCE_INVALID", "evidence")
        identity = {
            "classification": self.classification.value,
            "contract_id": CLEAN_REPRODUCTION_CONTRACT_V1,
            "execution": self.execution.value,
            "expected": self.expected.canonical_payload(),
            "mismatched_kinds": [item.value for item in self.mismatched_kinds],
            "origin": self.origin.value,
            "reconstructed": self.reconstructed.canonical_payload(),
            "retained": self.retained,
        }
        if self.reproduction_id != canonical_sha256_id(identity):
            raise _error("RELEASE_REPRODUCTION_IDENTITY_INVALID", "reproduction_id")


@dataclass(frozen=True, slots=True, init=False)
class PriorReleaseSnapshot:
    """Closed prior release and sealed-artifact byte inventory."""

    accepted_version: str
    accepted_tag: str
    wheel: ImmutableBytes
    sdist: ImmutableBytes
    dependency_lock: ImmutableBytes
    configuration: ImmutableBytes
    fixture_catalog: ImmutableBytes
    evidence_bundle: ImmutableBytes
    sealed_artifacts: tuple[ImmutableBytes, ...]
    snapshot_id: str

    def __init__(
        self,
        *,
        accepted_version: object,
        accepted_tag: object,
        wheel: object,
        sdist: object,
        dependency_lock: object,
        configuration: object,
        fixture_catalog: object,
        evidence_bundle: object,
        sealed_artifacts: object,
    ) -> None:
        version = _version(accepted_version, field="accepted_version")
        if type(accepted_tag) is not str or _TAG.fullmatch(accepted_tag) is None:
            raise _error("RELEASE_DRILL_TAG_INVALID", "accepted_tag")
        if accepted_tag != _expected_tag(version):
            raise _error("RELEASE_DRILL_VERSION_TAG_MISMATCH", "accepted_tag")
        values = (wheel, sdist, dependency_lock, configuration, fixture_catalog, evidence_bundle)
        if any(type(item) is not ImmutableBytes for item in values):
            raise _error("RELEASE_PRIOR_SNAPSHOT_INVALID", "release_objects")
        if type(sealed_artifacts) not in {tuple, list}:
            raise _error("RELEASE_PRIOR_SNAPSHOT_INVALID", "sealed_artifacts")
        artifacts = tuple(cast(Sequence[object], sealed_artifacts))
        if not artifacts or any(type(item) is not ImmutableBytes for item in artifacts):
            raise _error("RELEASE_PRIOR_SNAPSHOT_INVALID", "sealed_artifacts")
        typed_artifacts = cast(tuple[ImmutableBytes, ...], artifacts)
        if tuple(item.object_id for item in typed_artifacts) != tuple(
            sorted({item.object_id for item in typed_artifacts})
        ):
            raise _error("RELEASE_PRIOR_SNAPSHOT_INVALID", "sealed_artifacts")
        release_objects = cast(tuple[ImmutableBytes, ...], values)
        all_ids = tuple(item.object_id for item in (*release_objects, *typed_artifacts))
        if len(all_ids) != len(set(all_ids)):
            raise _error("RELEASE_PRIOR_SNAPSHOT_INVALID", "object_id")
        object.__setattr__(self, "accepted_version", version)
        object.__setattr__(self, "accepted_tag", accepted_tag)
        for field, item in zip(
            (
                "wheel",
                "sdist",
                "dependency_lock",
                "configuration",
                "fixture_catalog",
                "evidence_bundle",
            ),
            release_objects,
            strict=True,
        ):
            object.__setattr__(self, field, item)
        object.__setattr__(self, "sealed_artifacts", typed_artifacts)
        object.__setattr__(self, "snapshot_id", canonical_sha256_id(self.identity_payload()))

    def named_objects(self) -> tuple[tuple[str, ImmutableBytes], ...]:
        return (
            ("configuration", self.configuration),
            ("dependency_lock", self.dependency_lock),
            ("evidence_bundle", self.evidence_bundle),
            ("fixture_catalog", self.fixture_catalog),
            ("sdist", self.sdist),
            ("wheel", self.wheel),
            *((f"sealed_artifact:{item.object_id}", item) for item in self.sealed_artifacts),
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "accepted_tag": self.accepted_tag,
            "accepted_version": self.accepted_version,
            "objects": [
                {"role": role, **item.canonical_payload()} for role, item in self.named_objects()
            ],
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"snapshot_id": self.snapshot_id, **self.identity_payload()}

    def validate(self) -> None:
        version = _version(self.accepted_version, field="accepted_version")
        if self.accepted_tag != _expected_tag(version):
            raise _error("RELEASE_DRILL_VERSION_TAG_MISMATCH", "accepted_tag")
        release_objects = (
            self.wheel,
            self.sdist,
            self.dependency_lock,
            self.configuration,
            self.fixture_catalog,
            self.evidence_bundle,
        )
        for item in (*release_objects, *self.sealed_artifacts):
            item.validate()
        artifact_ids = tuple(item.object_id for item in self.sealed_artifacts)
        all_ids = tuple(item.object_id for item in (*release_objects, *self.sealed_artifacts))
        if (
            not artifact_ids
            or artifact_ids != tuple(sorted(set(artifact_ids)))
            or len(all_ids) != len(set(all_ids))
        ):
            raise _error("RELEASE_PRIOR_SNAPSHOT_INVALID", "object_id")
        objects = (
            ("configuration", self.configuration),
            ("dependency_lock", self.dependency_lock),
            ("evidence_bundle", self.evidence_bundle),
            ("fixture_catalog", self.fixture_catalog),
            ("sdist", self.sdist),
            ("wheel", self.wheel),
            *((f"sealed_artifact:{item.object_id}", item) for item in self.sealed_artifacts),
        )
        identity = {
            "accepted_tag": self.accepted_tag,
            "accepted_version": self.accepted_version,
            "objects": [{"role": role, **item.canonical_payload()} for role, item in objects],
        }
        if self.snapshot_id != canonical_sha256_id(identity):
            raise _error("RELEASE_PRIOR_SNAPSHOT_IDENTITY_INVALID", "snapshot_id")


@dataclass(frozen=True, slots=True, init=False)
class PreservationProof:
    """Proof that a drill left the exact prior inventory byte-for-byte untouched."""

    before_snapshot_id: str
    after_snapshot_id: str
    preserved_object_ids: tuple[str, ...]
    proof_id: str

    def __init__(self, *, before: PriorReleaseSnapshot, after: PriorReleaseSnapshot) -> None:
        before.validate()
        after.validate()
        before_rows = before.named_objects()
        after_rows = after.named_objects()
        if (
            before.accepted_version != after.accepted_version
            or before.accepted_tag != after.accepted_tag
            or tuple(role for role, _ in before_rows) != tuple(role for role, _ in after_rows)
        ):
            raise _error("RELEASE_PRIOR_INVENTORY_CHANGED", "inventory")
        for (before_role, before_item), (after_role, after_item) in zip(
            before_rows, after_rows, strict=True
        ):
            if (
                before_role != after_role
                or before_item.object_id != after_item.object_id
                or before_item.content != after_item.content
            ):
                raise _error("RELEASE_PRIOR_BYTES_CHANGED", before_role)
        ids = tuple(item.object_id for _, item in before_rows)
        identity = {
            "after_snapshot_id": after.snapshot_id,
            "before_snapshot_id": before.snapshot_id,
            "contract_id": IMMUTABLE_PRESERVATION_CONTRACT_V1,
            "preserved_object_ids": list(ids),
        }
        object.__setattr__(self, "before_snapshot_id", before.snapshot_id)
        object.__setattr__(self, "after_snapshot_id", after.snapshot_id)
        object.__setattr__(self, "preserved_object_ids", ids)
        object.__setattr__(self, "proof_id", canonical_sha256_id(identity))

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {
            "after_snapshot_id": self.after_snapshot_id,
            "before_snapshot_id": self.before_snapshot_id,
            "contract_id": IMMUTABLE_PRESERVATION_CONTRACT_V1,
            "preserved_object_ids": list(self.preserved_object_ids),
            "proof_id": self.proof_id,
        }

    def validate(self) -> None:
        for value in (self.before_snapshot_id, self.after_snapshot_id, self.proof_id):
            _digest(value, field="proof_identity")
        ids = tuple(
            _identifier(value, field="preserved_object_ids") for value in self.preserved_object_ids
        )
        if not ids or len(ids) != len(set(ids)):
            raise _error("RELEASE_DRILL_IDENTITY_SET_INVALID", "preserved_object_ids")
        if self.before_snapshot_id != self.after_snapshot_id:
            raise _error("RELEASE_PRIOR_INVENTORY_CHANGED", "snapshot_id")
        identity = {
            "after_snapshot_id": self.after_snapshot_id,
            "before_snapshot_id": self.before_snapshot_id,
            "contract_id": IMMUTABLE_PRESERVATION_CONTRACT_V1,
            "preserved_object_ids": list(ids),
        }
        if self.proof_id != canonical_sha256_id(identity):
            raise _error("RELEASE_PRESERVATION_IDENTITY_INVALID", "proof_id")


@dataclass(frozen=True, slots=True, init=False)
class RegeneratedResult:
    """One old result relationship mapped to three strictly new identities."""

    source_attempt_id: str
    source_calculation_id: str
    source_report_id: str
    new_attempt_id: str
    new_calculation_id: str
    new_report_id: str

    def __init__(
        self,
        *,
        source_attempt_id: object,
        source_calculation_id: object,
        source_report_id: object,
        new_attempt_id: object,
        new_calculation_id: object,
        new_report_id: object,
    ) -> None:
        values = tuple(
            _identifier(value, field=field)
            for field, value in (
                ("source_attempt_id", source_attempt_id),
                ("source_calculation_id", source_calculation_id),
                ("source_report_id", source_report_id),
                ("new_attempt_id", new_attempt_id),
                ("new_calculation_id", new_calculation_id),
                ("new_report_id", new_report_id),
            )
        )
        if len(values) != len(set(values)):
            raise _error("RELEASE_RESULT_ID_REUSED", "result_id")
        for field, value in zip(self.__slots__, values, strict=True):
            object.__setattr__(self, field, value)

    def canonical_payload(self) -> dict[str, str]:
        return {field: cast(str, getattr(self, field)) for field in self.__slots__}


def _validate_result_set(
    results: object,
    *,
    affected_attempt_ids: tuple[str, ...],
    affected_calculation_ids: tuple[str, ...],
    affected_report_ids: tuple[str, ...],
    prior_ids: frozenset[str],
) -> tuple[RegeneratedResult, ...]:
    if type(results) not in {tuple, list}:
        raise _error("RELEASE_RESULT_SET_INVALID", "regenerated_results")
    values = tuple(cast(Sequence[object], results))
    if not values or any(type(item) is not RegeneratedResult for item in values):
        raise _error("RELEASE_RESULT_SET_INVALID", "regenerated_results")
    typed = cast(tuple[RegeneratedResult, ...], values)
    source_keys = tuple(
        (item.source_attempt_id, item.source_calculation_id, item.source_report_id)
        for item in typed
    )
    if source_keys != tuple(sorted(set(source_keys))):
        raise _error("RELEASE_RESULT_SET_INVALID", "source_results")
    if (
        tuple(sorted({item.source_attempt_id for item in typed})) != affected_attempt_ids
        or tuple(sorted({item.source_calculation_id for item in typed})) != affected_calculation_ids
        or tuple(sorted({item.source_report_id for item in typed})) != affected_report_ids
    ):
        raise _error("RELEASE_AFFECTED_RESULT_COVERAGE_INVALID", "regenerated_results")
    old_ids = set(affected_attempt_ids) | set(affected_calculation_ids) | set(affected_report_ids)
    new_ids = tuple(
        identity
        for item in typed
        for identity in (item.new_attempt_id, item.new_calculation_id, item.new_report_id)
    )
    if len(new_ids) != len(set(new_ids)) or set(new_ids) & (old_ids | set(prior_ids)):
        raise _error("RELEASE_RESULT_ID_REUSED", "new_result_id")
    return typed


@dataclass(frozen=True, slots=True, init=False)
class RollbackPlan:
    """Explicit future-only rollback plan preserving every historical identity."""

    prior_snapshot_id: str
    prior_version: str
    prior_tag: str
    prior_wheel_id: str
    prior_sdist_id: str
    prior_lock_id: str
    prior_configuration_id: str
    prior_fixture_id: str
    prior_evidence_bundle_id: str
    reason: str
    affected_attempt_ids: tuple[str, ...]
    affected_calculation_ids: tuple[str, ...]
    affected_report_ids: tuple[str, ...]
    regenerated_results: tuple[RegeneratedResult, ...]
    rollback_plan_id: str

    def __init__(
        self,
        *,
        prior: PriorReleaseSnapshot,
        reason: object,
        affected_attempt_ids: object,
        affected_calculation_ids: object,
        affected_report_ids: object,
        regenerated_results: object,
    ) -> None:
        prior.validate()
        checked_reason = _identifier(reason, field="reason")
        attempts = _sorted_identifiers(affected_attempt_ids, field="affected_attempt_ids")
        calculations = _sorted_identifiers(
            affected_calculation_ids, field="affected_calculation_ids"
        )
        reports = _sorted_identifiers(affected_report_ids, field="affected_report_ids")
        prior_ids = frozenset(item.object_id for _, item in prior.named_objects())
        regenerated = _validate_result_set(
            regenerated_results,
            affected_attempt_ids=attempts,
            affected_calculation_ids=calculations,
            affected_report_ids=reports,
            prior_ids=prior_ids,
        )
        values: Mapping[str, object] = {
            "prior_snapshot_id": prior.snapshot_id,
            "prior_version": prior.accepted_version,
            "prior_tag": prior.accepted_tag,
            "prior_wheel_id": prior.wheel.object_id,
            "prior_sdist_id": prior.sdist.object_id,
            "prior_lock_id": prior.dependency_lock.object_id,
            "prior_configuration_id": prior.configuration.object_id,
            "prior_fixture_id": prior.fixture_catalog.object_id,
            "prior_evidence_bundle_id": prior.evidence_bundle.object_id,
            "reason": checked_reason,
            "affected_attempt_ids": attempts,
            "affected_calculation_ids": calculations,
            "affected_report_ids": reports,
            "regenerated_results": regenerated,
        }
        for field, value in values.items():
            object.__setattr__(self, field, value)
        object.__setattr__(self, "rollback_plan_id", canonical_sha256_id(self.identity_payload()))

    def identity_payload(self) -> dict[str, object]:
        return {
            "affected_attempt_ids": list(self.affected_attempt_ids),
            "affected_calculation_ids": list(self.affected_calculation_ids),
            "affected_report_ids": list(self.affected_report_ids),
            "contract_id": ROLLBACK_PLAN_CONTRACT_V1,
            "prior_configuration_id": self.prior_configuration_id,
            "prior_evidence_bundle_id": self.prior_evidence_bundle_id,
            "prior_fixture_id": self.prior_fixture_id,
            "prior_lock_id": self.prior_lock_id,
            "prior_sdist_id": self.prior_sdist_id,
            "prior_snapshot_id": self.prior_snapshot_id,
            "prior_tag": self.prior_tag,
            "prior_version": self.prior_version,
            "prior_wheel_id": self.prior_wheel_id,
            "reason": self.reason,
            "regenerated_results": [item.canonical_payload() for item in self.regenerated_results],
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"rollback_plan_id": self.rollback_plan_id, **self.identity_payload()}

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())

    def validate(self) -> None:
        _digest(self.prior_snapshot_id, field="prior_snapshot_id")
        version = _version(self.prior_version, field="prior_version")
        if self.prior_tag != _expected_tag(version):
            raise _error("RELEASE_DRILL_VERSION_TAG_MISMATCH", "prior_tag")
        prior_ids = frozenset(
            _identifier(value, field="prior_identity")
            for value in (
                self.prior_wheel_id,
                self.prior_sdist_id,
                self.prior_lock_id,
                self.prior_configuration_id,
                self.prior_fixture_id,
                self.prior_evidence_bundle_id,
            )
        )
        attempts = _sorted_identifiers(self.affected_attempt_ids, field="affected_attempt_ids")
        calculations = _sorted_identifiers(
            self.affected_calculation_ids, field="affected_calculation_ids"
        )
        reports = _sorted_identifiers(self.affected_report_ids, field="affected_report_ids")
        _identifier(self.reason, field="reason")
        _validate_result_set(
            self.regenerated_results,
            affected_attempt_ids=attempts,
            affected_calculation_ids=calculations,
            affected_report_ids=reports,
            prior_ids=prior_ids,
        )
        if self.rollback_plan_id != canonical_sha256_id(self.identity_payload()):
            raise _error("RELEASE_ROLLBACK_IDENTITY_INVALID", "rollback_plan_id")


class HotfixGate(StrEnum):
    """Every gate that an affected hotfix must rerun."""

    QUALITY = "QUALITY"
    STATISTICAL = "STATISTICAL"
    SECURITY = "SECURITY"
    BENCHMARK = "BENCHMARK"
    REFERENCE = "REFERENCE"
    INDEPENDENT_AUDIT = "INDEPENDENT_AUDIT"


class WithdrawalDecision(StrEnum):
    """Explicit usability disposition for reports affected by the defect."""

    WITHDRAW_FROM_USE = "WITHDRAW_FROM_USE"
    RETAIN_WITH_WARNING = "RETAIN_WITH_WARNING"


@dataclass(frozen=True, slots=True, init=False)
class HotfixPlan:
    """Synthetic-regression-led patch plan with no mutation of prior results."""

    regression_fixture_id: str
    regression_fixture_digest: str
    affected_versions: tuple[str, ...]
    affected_attempt_ids: tuple[str, ...]
    affected_calculation_ids: tuple[str, ...]
    affected_report_ids: tuple[str, ...]
    branch_name: str
    patch_version: str
    required_gates: tuple[HotfixGate, ...]
    withdrawal_decision: WithdrawalDecision
    withdrawal_reason: str
    corrected_results: tuple[RegeneratedResult, ...]
    hotfix_plan_id: str

    def __init__(
        self,
        *,
        prior: PriorReleaseSnapshot,
        regression_fixture_id: object,
        regression_fixture_digest: object,
        affected_versions: object,
        affected_attempt_ids: object,
        affected_calculation_ids: object,
        affected_report_ids: object,
        branch_name: object,
        patch_version: object,
        required_gates: object,
        withdrawal_decision: object,
        withdrawal_reason: object,
        corrected_results: object,
    ) -> None:
        prior.validate()
        fixture_id = _identifier(regression_fixture_id, field="regression_fixture_id")
        fixture_digest = _digest(regression_fixture_digest, field="regression_fixture_digest")
        if type(affected_versions) not in {tuple, list}:
            raise _error("RELEASE_HOTFIX_VERSION_SET_INVALID", "affected_versions")
        versions = tuple(
            _version(value, field="affected_versions")
            for value in cast(Sequence[object], affected_versions)
        )
        if not versions or versions != tuple(sorted(set(versions))):
            raise _error("RELEASE_HOTFIX_VERSION_SET_INVALID", "affected_versions")
        attempts = _sorted_identifiers(affected_attempt_ids, field="affected_attempt_ids")
        calculations = _sorted_identifiers(
            affected_calculation_ids, field="affected_calculation_ids"
        )
        reports = _sorted_identifiers(affected_report_ids, field="affected_report_ids")
        branch = _identifier(branch_name, field="branch_name")
        patch = _version(patch_version, field="patch_version")
        patch_key = _patch_release_key(patch)
        affected_keys = tuple(_patch_release_key(item) for item in versions)
        if (
            "rc" in patch
            or any(key[:2] != patch_key[:2] for key in affected_keys)
            or any(patch_key <= key or patch_key[2] <= key[2] for key in affected_keys)
            or branch.casefold().find(patch.casefold()) < 0
        ):
            raise _error("RELEASE_HOTFIX_PATCH_INVALID", "patch_version")
        if type(required_gates) not in {tuple, list} or tuple(
            cast(Sequence[object], required_gates)
        ) != tuple(HotfixGate):
            raise _error("RELEASE_HOTFIX_GATE_SET_INCOMPLETE", "required_gates")
        if type(withdrawal_decision) is not WithdrawalDecision:
            raise _error("RELEASE_HOTFIX_WITHDRAWAL_INVALID", "withdrawal_decision")
        reason = _identifier(withdrawal_reason, field="withdrawal_reason")
        corrected = _validate_result_set(
            corrected_results,
            affected_attempt_ids=attempts,
            affected_calculation_ids=calculations,
            affected_report_ids=reports,
            prior_ids=frozenset(item.object_id for _, item in prior.named_objects()),
        )
        values: Mapping[str, object] = {
            "regression_fixture_id": fixture_id,
            "regression_fixture_digest": fixture_digest,
            "affected_versions": versions,
            "affected_attempt_ids": attempts,
            "affected_calculation_ids": calculations,
            "affected_report_ids": reports,
            "branch_name": branch,
            "patch_version": patch,
            "required_gates": tuple(HotfixGate),
            "withdrawal_decision": withdrawal_decision,
            "withdrawal_reason": reason,
            "corrected_results": corrected,
        }
        for field, value in values.items():
            object.__setattr__(self, field, value)
        object.__setattr__(self, "hotfix_plan_id", canonical_sha256_id(self.identity_payload()))

    def identity_payload(self) -> dict[str, object]:
        return {
            "affected_attempt_ids": list(self.affected_attempt_ids),
            "affected_calculation_ids": list(self.affected_calculation_ids),
            "affected_report_ids": list(self.affected_report_ids),
            "affected_versions": list(self.affected_versions),
            "branch_name": self.branch_name,
            "contract_id": HOTFIX_PLAN_CONTRACT_V1,
            "corrected_results": [item.canonical_payload() for item in self.corrected_results],
            "patch_version": self.patch_version,
            "regression_fixture_digest": self.regression_fixture_digest,
            "regression_fixture_id": self.regression_fixture_id,
            "required_gates": [item.value for item in self.required_gates],
            "withdrawal_decision": self.withdrawal_decision.value,
            "withdrawal_reason": self.withdrawal_reason,
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"hotfix_plan_id": self.hotfix_plan_id, **self.identity_payload()}

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())

    def validate(self) -> None:
        _identifier(self.regression_fixture_id, field="regression_fixture_id")
        _digest(self.regression_fixture_digest, field="regression_fixture_digest")
        versions = tuple(
            _version(item, field="affected_versions") for item in self.affected_versions
        )
        if not versions or versions != tuple(sorted(set(versions))):
            raise _error("RELEASE_HOTFIX_VERSION_SET_INVALID", "affected_versions")
        attempts = _sorted_identifiers(self.affected_attempt_ids, field="affected_attempt_ids")
        calculations = _sorted_identifiers(
            self.affected_calculation_ids, field="affected_calculation_ids"
        )
        reports = _sorted_identifiers(self.affected_report_ids, field="affected_report_ids")
        branch = _identifier(self.branch_name, field="branch_name")
        patch = _version(self.patch_version, field="patch_version")
        patch_key = _patch_release_key(patch)
        affected_keys = tuple(_patch_release_key(item) for item in versions)
        if (
            "rc" in patch
            or any(key[:2] != patch_key[:2] for key in affected_keys)
            or any(patch_key <= key or patch_key[2] <= key[2] for key in affected_keys)
            or patch.casefold() not in branch.casefold()
        ):
            raise _error("RELEASE_HOTFIX_PATCH_INVALID", "patch_version")
        if self.required_gates != tuple(HotfixGate):
            raise _error("RELEASE_HOTFIX_GATE_SET_INCOMPLETE", "required_gates")
        if type(self.withdrawal_decision) is not WithdrawalDecision:
            raise _error("RELEASE_HOTFIX_WITHDRAWAL_INVALID", "withdrawal_decision")
        _identifier(self.withdrawal_reason, field="withdrawal_reason")
        _validate_result_set(
            self.corrected_results,
            affected_attempt_ids=attempts,
            affected_calculation_ids=calculations,
            affected_report_ids=reports,
            prior_ids=frozenset(),
        )
        if self.hotfix_plan_id != canonical_sha256_id(self.identity_payload()):
            raise _error("RELEASE_HOTFIX_IDENTITY_INVALID", "hotfix_plan_id")


class RiskSeverity(StrEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFORMATIONAL = "INFORMATIONAL"


class RiskDisposition(StrEnum):
    RESOLVED = "RESOLVED"
    ACCEPTED_UNDER_D123 = "ACCEPTED_UNDER_D123"
    UNRESOLVED = "UNRESOLVED"


@dataclass(frozen=True, slots=True, init=False)
class RiskRecord:
    risk_id: str
    severity: RiskSeverity
    disposition: RiskDisposition
    evidence_digest: str

    def __init__(
        self, *, risk_id: object, severity: object, disposition: object, evidence_digest: object
    ) -> None:
        if type(severity) is not RiskSeverity or type(disposition) is not RiskDisposition:
            raise _error("RELEASE_RISK_RECORD_INVALID", "risk")
        object.__setattr__(self, "risk_id", _identifier(risk_id, field="risk_id"))
        object.__setattr__(self, "severity", severity)
        object.__setattr__(self, "disposition", disposition)
        object.__setattr__(
            self, "evidence_digest", _digest(evidence_digest, field="evidence_digest")
        )

    def canonical_payload(self) -> dict[str, str]:
        return {
            "disposition": self.disposition.value,
            "evidence_digest": self.evidence_digest,
            "risk_id": self.risk_id,
            "severity": self.severity.value,
        }


@dataclass(frozen=True, slots=True, init=False)
class RiskLimitationsReview:
    records: tuple[RiskRecord, ...]
    limitation_ids: tuple[str, ...]
    review_id: str

    def __init__(self, *, records: object, limitation_ids: object) -> None:
        if type(records) not in {tuple, list}:
            raise _error("RELEASE_RISK_REVIEW_INVALID", "records")
        values = tuple(cast(Sequence[object], records))
        if not values or any(type(item) is not RiskRecord for item in values):
            raise _error("RELEASE_RISK_REVIEW_INVALID", "records")
        typed = cast(tuple[RiskRecord, ...], values)
        if tuple(item.risk_id for item in typed) != tuple(sorted({item.risk_id for item in typed})):
            raise _error("RELEASE_RISK_REVIEW_INVALID", "records")
        limitations = _sorted_identifiers(limitation_ids, field="limitation_ids", allow_empty=True)
        object.__setattr__(self, "records", typed)
        object.__setattr__(self, "limitation_ids", limitations)
        object.__setattr__(self, "review_id", canonical_sha256_id(self.identity_payload()))

    @property
    def complete(self) -> bool:
        self.validate()
        return all(item.disposition is not RiskDisposition.UNRESOLVED for item in self.records)

    @property
    def no_unresolved_critical_or_high(self) -> bool:
        self.validate()
        return all(
            item.severity not in {RiskSeverity.CRITICAL, RiskSeverity.HIGH}
            or item.disposition is RiskDisposition.RESOLVED
            for item in self.records
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "contract_id": RISK_LIMITATIONS_REVIEW_V1,
            "limitation_ids": list(self.limitation_ids),
            "records": [item.canonical_payload() for item in self.records],
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"review_id": self.review_id, **self.identity_payload()}

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())

    def validate(self) -> None:
        if not self.records or tuple(item.risk_id for item in self.records) != tuple(
            sorted({item.risk_id for item in self.records})
        ):
            raise _error("RELEASE_RISK_REVIEW_INVALID", "records")
        for item in self.records:
            _identifier(item.risk_id, field="risk_id")
            _digest(item.evidence_digest, field="evidence_digest")
            if (
                type(item.severity) is not RiskSeverity
                or type(item.disposition) is not RiskDisposition
            ):
                raise _error("RELEASE_RISK_RECORD_INVALID", "risk")
        _sorted_identifiers(self.limitation_ids, field="limitation_ids", allow_empty=True)
        if self.review_id != canonical_sha256_id(self.identity_payload()):
            raise _error("RELEASE_RISK_REVIEW_IDENTITY_INVALID", "review_id")


def parse_risk_limitations_review(content: bytes) -> RiskLimitationsReview:
    """Strictly reconstruct one exact canonical risk/limitations review."""

    row = _strict_canonical_mapping(
        content,
        {"contract_id", "limitation_ids", "records", "review_id"},
        code="RELEASE_RISK_REVIEW_PARSE_INVALID",
        field="content",
    )
    if row["contract_id"] != RISK_LIMITATIONS_REVIEW_V1 or type(row["records"]) is not list:
        raise _error("RELEASE_RISK_REVIEW_PARSE_INVALID", "content")
    records: list[RiskRecord] = []
    for index, value in enumerate(cast(list[object], row["records"])):
        if type(value) is not dict or set(cast(dict[object, object], value)) != {
            "disposition",
            "evidence_digest",
            "risk_id",
            "severity",
        }:
            raise _error("RELEASE_RISK_REVIEW_PARSE_INVALID", f"records[{index}]")
        item = cast(dict[str, object], value)
        records.append(
            RiskRecord(
                risk_id=item["risk_id"],
                severity=_closed_enum(
                    RiskSeverity,
                    item["severity"],
                    code="RELEASE_RISK_REVIEW_PARSE_INVALID",
                    field=f"records[{index}].severity",
                ),
                disposition=_closed_enum(
                    RiskDisposition,
                    item["disposition"],
                    code="RELEASE_RISK_REVIEW_PARSE_INVALID",
                    field=f"records[{index}].disposition",
                ),
                evidence_digest=item["evidence_digest"],
            )
        )
    try:
        result = RiskLimitationsReview(
            records=tuple(records),
            limitation_ids=row["limitation_ids"],
        )
    except ReleaseDrillError:
        raise
    if row["review_id"] != result.review_id or result.canonical_bytes() != content:
        raise _error("RELEASE_RISK_REVIEW_IDENTITY_INVALID", "review_id")
    return result


class AuditFindingDisposition(StrEnum):
    """Closed disposition for one actual independent-audit finding."""

    OPEN = "OPEN"
    RESOLVED = "RESOLVED"
    ACCEPTED_UNDER_D123 = "ACCEPTED_UNDER_D123"


@dataclass(frozen=True, slots=True, init=False)
class MilestoneAuditFinding:
    """One ordered finding retained by the independent auditor."""

    sequence_number: int
    finding_id: str
    severity: RiskSeverity
    disposition: AuditFindingDisposition
    evidence_digest: str

    def __init__(
        self,
        *,
        sequence_number: object,
        finding_id: object,
        severity: object,
        disposition: object,
        evidence_digest: object,
    ) -> None:
        if type(sequence_number) is not int or sequence_number < 1:
            raise _error("RELEASE_MILESTONE_AUDIT_FINDING_INVALID", "sequence_number")
        if type(severity) is not RiskSeverity or type(disposition) is not AuditFindingDisposition:
            raise _error("RELEASE_MILESTONE_AUDIT_FINDING_INVALID", "finding")
        object.__setattr__(self, "sequence_number", sequence_number)
        object.__setattr__(self, "finding_id", _identifier(finding_id, field="finding_id"))
        object.__setattr__(self, "severity", severity)
        object.__setattr__(self, "disposition", disposition)
        object.__setattr__(
            self,
            "evidence_digest",
            _digest(evidence_digest, field="finding.evidence_digest"),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "disposition": self.disposition.value,
            "evidence_digest": self.evidence_digest,
            "finding_id": self.finding_id,
            "sequence_number": self.sequence_number,
            "severity": self.severity.value,
        }


@dataclass(frozen=True, slots=True, init=False)
class MilestoneAuditReport:
    """Closed canonical independent-audit report over one exact pre-audit package."""

    candidate_binding_id: str
    audit_package_id: str
    auditor_id: str
    auditor_identity_digest: str
    recommendation: AuditRecommendation
    findings: tuple[MilestoneAuditFinding, ...]
    report_id: str

    def __init__(
        self,
        *,
        candidate_binding_id: object,
        audit_package_id: object,
        auditor_id: object,
        auditor_identity_digest: object,
        recommendation: object,
        findings: object,
    ) -> None:
        if type(recommendation) is not AuditRecommendation or type(findings) not in {tuple, list}:
            raise _error("RELEASE_MILESTONE_AUDIT_REPORT_INVALID", "report")
        raw_findings = tuple(cast(Sequence[object], findings))
        if any(type(item) is not MilestoneAuditFinding for item in raw_findings):
            raise _error("RELEASE_MILESTONE_AUDIT_REPORT_INVALID", "findings")
        typed = cast(tuple[MilestoneAuditFinding, ...], raw_findings)
        if tuple(item.sequence_number for item in typed) != tuple(range(1, len(typed) + 1)) or len(
            {item.finding_id for item in typed}
        ) != len(typed):
            raise _error("RELEASE_MILESTONE_AUDIT_REPORT_INVALID", "findings")
        if recommendation is AuditRecommendation.PASS and any(
            item.disposition is not AuditFindingDisposition.RESOLVED for item in typed
        ):
            raise _error("RELEASE_MILESTONE_AUDIT_RECOMMENDATION_INVALID", "recommendation")
        if recommendation is AuditRecommendation.PASS_WITH_LIMITATIONS and (
            not typed
            or any(item.disposition is AuditFindingDisposition.OPEN for item in typed)
            or not any(
                item.disposition is AuditFindingDisposition.ACCEPTED_UNDER_D123 for item in typed
            )
        ):
            raise _error("RELEASE_MILESTONE_AUDIT_RECOMMENDATION_INVALID", "recommendation")
        if recommendation is AuditRecommendation.FAIL and not any(
            item.disposition is AuditFindingDisposition.OPEN for item in typed
        ):
            raise _error("RELEASE_MILESTONE_AUDIT_RECOMMENDATION_INVALID", "recommendation")
        object.__setattr__(
            self,
            "candidate_binding_id",
            _digest(candidate_binding_id, field="candidate_binding_id"),
        )
        object.__setattr__(
            self,
            "audit_package_id",
            _digest(audit_package_id, field="audit_package_id"),
        )
        object.__setattr__(self, "auditor_id", _identifier(auditor_id, field="auditor_id"))
        object.__setattr__(
            self,
            "auditor_identity_digest",
            _digest(auditor_identity_digest, field="auditor_identity_digest"),
        )
        object.__setattr__(self, "recommendation", recommendation)
        object.__setattr__(self, "findings", typed)
        object.__setattr__(self, "report_id", canonical_sha256_id(self.identity_payload()))

    @property
    def open_critical_finding_count(self) -> int:
        self.validate()
        return sum(
            item.severity is RiskSeverity.CRITICAL
            and item.disposition is AuditFindingDisposition.OPEN
            for item in self.findings
        )

    @property
    def open_high_finding_count(self) -> int:
        self.validate()
        return sum(
            item.severity is RiskSeverity.HIGH and item.disposition is AuditFindingDisposition.OPEN
            for item in self.findings
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "audit_package_id": self.audit_package_id,
            "auditor_id": self.auditor_id,
            "auditor_identity_digest": self.auditor_identity_digest,
            "candidate_binding_id": self.candidate_binding_id,
            "contract_id": MILESTONE_AUDIT_REPORT_V1,
            "findings": [item.canonical_payload() for item in self.findings],
            "recommendation": self.recommendation.value,
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"report_id": self.report_id, **self.identity_payload()}

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())

    def validate(self) -> None:
        if (
            type(self.recommendation) is not AuditRecommendation
            or any(type(item) is not MilestoneAuditFinding for item in self.findings)
            or tuple(item.sequence_number for item in self.findings)
            != tuple(range(1, len(self.findings) + 1))
            or len({item.finding_id for item in self.findings}) != len(self.findings)
        ):
            raise _error("RELEASE_MILESTONE_AUDIT_REPORT_INVALID", "findings")
        for item in self.findings:
            _identifier(item.finding_id, field="finding_id")
            _digest(item.evidence_digest, field="finding.evidence_digest")
            if (
                type(item.severity) is not RiskSeverity
                or type(item.disposition) is not AuditFindingDisposition
            ):
                raise _error("RELEASE_MILESTONE_AUDIT_FINDING_INVALID", "finding")
        if self.recommendation is AuditRecommendation.PASS and any(
            item.disposition is not AuditFindingDisposition.RESOLVED for item in self.findings
        ):
            raise _error("RELEASE_MILESTONE_AUDIT_RECOMMENDATION_INVALID", "recommendation")
        if self.recommendation is AuditRecommendation.PASS_WITH_LIMITATIONS and (
            not self.findings
            or any(item.disposition is AuditFindingDisposition.OPEN for item in self.findings)
            or not any(
                item.disposition is AuditFindingDisposition.ACCEPTED_UNDER_D123
                for item in self.findings
            )
        ):
            raise _error("RELEASE_MILESTONE_AUDIT_RECOMMENDATION_INVALID", "recommendation")
        if self.recommendation is AuditRecommendation.FAIL and not any(
            item.disposition is AuditFindingDisposition.OPEN for item in self.findings
        ):
            raise _error("RELEASE_MILESTONE_AUDIT_RECOMMENDATION_INVALID", "recommendation")
        if self.report_id != canonical_sha256_id(self.identity_payload()):
            raise _error("RELEASE_MILESTONE_AUDIT_REPORT_IDENTITY_INVALID", "report_id")


def parse_milestone_audit_report(content: bytes) -> MilestoneAuditReport:
    """Strictly parse actual ordered findings; count fields are not accepted."""

    row = _strict_canonical_mapping(
        content,
        {
            "audit_package_id",
            "auditor_id",
            "auditor_identity_digest",
            "candidate_binding_id",
            "contract_id",
            "findings",
            "recommendation",
            "report_id",
        },
        code="RELEASE_MILESTONE_AUDIT_REPORT_PARSE_INVALID",
        field="content",
    )
    if row["contract_id"] != MILESTONE_AUDIT_REPORT_V1 or type(row["findings"]) is not list:
        raise _error("RELEASE_MILESTONE_AUDIT_REPORT_PARSE_INVALID", "content")
    findings: list[MilestoneAuditFinding] = []
    fields = {"disposition", "evidence_digest", "finding_id", "sequence_number", "severity"}
    for index, value in enumerate(cast(list[object], row["findings"])):
        if type(value) is not dict or set(cast(dict[object, object], value)) != fields:
            raise _error("RELEASE_MILESTONE_AUDIT_REPORT_PARSE_INVALID", f"findings[{index}]")
        item = cast(dict[str, object], value)
        findings.append(
            MilestoneAuditFinding(
                sequence_number=item["sequence_number"],
                finding_id=item["finding_id"],
                severity=_closed_enum(
                    RiskSeverity,
                    item["severity"],
                    code="RELEASE_MILESTONE_AUDIT_REPORT_PARSE_INVALID",
                    field=f"findings[{index}].severity",
                ),
                disposition=_closed_enum(
                    AuditFindingDisposition,
                    item["disposition"],
                    code="RELEASE_MILESTONE_AUDIT_REPORT_PARSE_INVALID",
                    field=f"findings[{index}].disposition",
                ),
                evidence_digest=item["evidence_digest"],
            )
        )
    report = MilestoneAuditReport(
        candidate_binding_id=row["candidate_binding_id"],
        audit_package_id=row["audit_package_id"],
        auditor_id=row["auditor_id"],
        auditor_identity_digest=row["auditor_identity_digest"],
        recommendation=_closed_enum(
            AuditRecommendation,
            row["recommendation"],
            code="RELEASE_MILESTONE_AUDIT_REPORT_PARSE_INVALID",
            field="recommendation",
        ),
        findings=tuple(findings),
    )
    if row["report_id"] != report.report_id or report.canonical_bytes() != content:
        raise _error("RELEASE_MILESTONE_AUDIT_REPORT_IDENTITY_INVALID", "report_id")
    return report


class AuditPackageKind(StrEnum):
    ORIGINAL_REQUEST = "ORIGINAL_REQUEST"
    FOUNDATION_AND_DECISIONS = "FOUNDATION_AND_DECISIONS"
    FINAL_DIFF = "FINAL_DIFF"
    FULL_SUITE_OUTPUT = "FULL_SUITE_OUTPUT"
    RELEASE_EVIDENCE = "RELEASE_EVIDENCE"
    BENCHMARK = "BENCHMARK"
    REFERENCE_REPORT = "REFERENCE_REPORT"
    RISK_AND_LIMITATIONS = "RISK_AND_LIMITATIONS"


@dataclass(frozen=True, slots=True, init=False)
class AuditPackageItem:
    kind: AuditPackageKind
    evidence_reference: str
    evidence_id: str
    evidence_digest: str

    def __init__(
        self,
        *,
        kind: object,
        evidence_reference: object,
        evidence_digest: object,
    ) -> None:
        if type(kind) is not AuditPackageKind:
            raise _error("RELEASE_AUDIT_PACKAGE_ITEM_INVALID", "item")
        object.__setattr__(self, "kind", kind)
        object.__setattr__(
            self,
            "evidence_reference",
            _safe_path(evidence_reference, field="evidence_reference"),
        )
        object.__setattr__(
            self, "evidence_digest", _digest(evidence_digest, field="evidence_digest")
        )
        object.__setattr__(
            self,
            "evidence_id",
            canonical_sha256_id(
                {
                    "evidence_digest": self.evidence_digest,
                    "evidence_reference": self.evidence_reference,
                    "kind": self.kind.value,
                }
            ),
        )

    def canonical_payload(self) -> dict[str, str]:
        return {
            "evidence_digest": self.evidence_digest,
            "evidence_id": self.evidence_id,
            "evidence_reference": self.evidence_reference,
            "kind": self.kind.value,
        }


_AUDIT_PACKAGE_PATH: Final[Mapping[AuditPackageKind, str]] = {
    AuditPackageKind.ORIGINAL_REQUEST: "audit/input/original-request.v1.json",
    AuditPackageKind.FOUNDATION_AND_DECISIONS: "audit/input/foundation-decisions.v1.json",
    AuditPackageKind.FINAL_DIFF: "audit/input/final-diff.v1.json",
    AuditPackageKind.FULL_SUITE_OUTPUT: "audit/input/full-suite-output.v1.json",
    AuditPackageKind.RELEASE_EVIDENCE: "audit/input/pre-audit-readiness.v1.json",
    AuditPackageKind.BENCHMARK: "audit/input/performance-campaign.v1.json",
    AuditPackageKind.REFERENCE_REPORT: "audit/input/release-reference-archive.v1.json",
    AuditPackageKind.RISK_AND_LIMITATIONS: "audit/input/risk-limitations-review.v1.json",
}

_PRE_AUDIT_GATES: Final = tuple(
    sorted(
        gate.value
        for gate in ReleaseReadinessGate
        if gate not in {ReleaseReadinessGate.INDEPENDENT_AUDIT, ReleaseReadinessGate.PUBLICATION}
    )
)


def _record_identity(row: Mapping[str, object], *, identity_field: str, code: str) -> None:
    payload = {key: value for key, value in row.items() if key != identity_field}
    if row[identity_field] != canonical_sha256_id(payload):
        raise _error(code, identity_field)


def _strict_text(value: object, *, field: str) -> str:
    if (
        type(value) is not str
        or not value.strip()
        or value != value.strip()
        or len(value) > 20_000
        or any(character == "\x00" for character in value)
    ):
        raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_INVALID", field)
    return value


def _string_list(
    value: object,
    *,
    field: str,
    identifier: bool = True,
    allow_empty: bool = False,
) -> tuple[str, ...]:
    if type(value) is not list:
        raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_INVALID", field)
    rows = tuple(
        _identifier(item, field=field) if identifier else _safe_path(item, field=field)
        for item in cast(list[object], value)
    )
    if (not allow_empty and not rows) or rows != tuple(sorted(set(rows))):
        raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_INVALID", field)
    return rows


def _parse_original_request(content: bytes) -> str:
    row = _strict_canonical_mapping(
        content,
        {"contract_id", "record_id", "request_text"},
        code="RELEASE_AUDIT_PACKAGE_CONTENT_INVALID",
        field=AuditPackageKind.ORIGINAL_REQUEST.value,
    )
    if row["contract_id"] != AUDIT_ORIGINAL_REQUEST_V1:
        raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_INVALID", "original_request.contract_id")
    request = _strict_text(row["request_text"], field="original_request.request_text")
    _record_identity(
        row,
        identity_field="record_id",
        code="RELEASE_AUDIT_PACKAGE_CONTENT_INVALID",
    )
    return request


def _parse_foundation_decisions(content: bytes) -> str:
    row = _strict_canonical_mapping(
        content,
        {"accepted", "contract_id", "decision_ids", "foundation_id", "record_id"},
        code="RELEASE_AUDIT_PACKAGE_CONTENT_INVALID",
        field=AuditPackageKind.FOUNDATION_AND_DECISIONS.value,
    )
    if row["contract_id"] != AUDIT_FOUNDATION_DECISIONS_V1 or row["accepted"] is not True:
        raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_INVALID", "foundation.accepted")
    foundation_id = _identifier(row["foundation_id"], field="foundation_id")
    _string_list(row["decision_ids"], field="decision_ids")
    _record_identity(
        row,
        identity_field="record_id",
        code="RELEASE_AUDIT_PACKAGE_CONTENT_INVALID",
    )
    return foundation_id


def _parse_final_diff(content: bytes, *, source_commit: str) -> str:
    row = _strict_canonical_mapping(
        content,
        {
            "base_commit",
            "changed_paths",
            "contract_id",
            "diff_digest",
            "record_id",
            "source_commit",
        },
        code="RELEASE_AUDIT_PACKAGE_CONTENT_INVALID",
        field=AuditPackageKind.FINAL_DIFF.value,
    )
    if (
        row["contract_id"] != AUDIT_FINAL_DIFF_V1
        or type(row["base_commit"]) is not str
        or _COMMIT.fullmatch(row["base_commit"]) is None
        or row["source_commit"] != source_commit
    ):
        raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_INVALID", "final_diff.source_commit")
    _string_list(row["changed_paths"], field="changed_paths", identifier=False)
    diff_digest = _digest(row["diff_digest"], field="diff_digest")
    _record_identity(
        row,
        identity_field="record_id",
        code="RELEASE_AUDIT_PACKAGE_CONTENT_INVALID",
    )
    return diff_digest


def _parse_machine_suite(content: bytes, *, source_commit: str) -> str:
    row = _strict_canonical_mapping(
        content,
        {
            "collection_digest",
            "collected_count",
            "command_id",
            "contract_id",
            "eligible",
            "error_count",
            "exit_code",
            "failed_count",
            "full_suite_check_evidence_id",
            "junit_digest",
            "passed_count",
            "reason_code",
            "semantic_pass",
            "skipped_count",
            "source_commit",
            "suite_id",
        },
        code="RELEASE_AUDIT_PACKAGE_CONTENT_INVALID",
        field=AuditPackageKind.FULL_SUITE_OUTPUT.value,
    )
    counts = tuple(
        row[field]
        for field in (
            "collected_count",
            "passed_count",
            "skipped_count",
            "failed_count",
            "error_count",
        )
    )
    if (
        row["contract_id"] != AUDIT_MACHINE_SUITE_V1
        or row["command_id"] != "PYTEST_FULL_PROJECT_SUITE_V1"
        or row["source_commit"] != source_commit
        or any(type(value) is not int or value < 0 for value in counts)
        or row["collected_count"] < 1
        or row["passed_count"] + row["skipped_count"] != row["collected_count"]
        or row["failed_count"] != 0
        or row["error_count"] != 0
        or row["exit_code"] != 0
        or row["semantic_pass"] is not False
        or row["eligible"] is not False
        or row["reason_code"] != FULL_SUITE_COLLECTION_AUTHORITY_UNAVAILABLE
    ):
        raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_INVALID", "full_suite")
    _digest(row["collection_digest"], field="collection_digest")
    _digest(row["junit_digest"], field="junit_digest")
    _digest(row["full_suite_check_evidence_id"], field="full_suite_check_evidence_id")
    _record_identity(
        row,
        identity_field="suite_id",
        code="RELEASE_AUDIT_PACKAGE_CONTENT_INVALID",
    )
    return cast(str, row["suite_id"])


def _parse_pre_audit_snapshot(content: bytes, *, binding: ReleaseCandidateBinding) -> str:
    row = _strict_canonical_mapping(
        content,
        {
            "contract_id",
            "included_gates",
            "release_tag",
            "release_version",
            "snapshot_id",
            "source_commit",
        },
        code="RELEASE_AUDIT_PACKAGE_CONTENT_INVALID",
        field=AuditPackageKind.RELEASE_EVIDENCE.value,
    )
    if (
        row["contract_id"] != PRE_AUDIT_READINESS_SNAPSHOT_V1
        or row["source_commit"] != binding.source_commit
        or row["release_version"] != binding.python_version
        or row["release_tag"] != binding.release_tag
        or type(row["included_gates"]) is not list
        or tuple(cast(list[object], row["included_gates"])) != _PRE_AUDIT_GATES
    ):
        raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_INVALID", "pre_audit_readiness")
    _record_identity(
        row,
        identity_field="snapshot_id",
        code="RELEASE_AUDIT_PACKAGE_CONTENT_INVALID",
    )
    return cast(str, row["snapshot_id"])


def _validate_audit_item_content(
    kind: AuditPackageKind,
    content: bytes,
    *,
    binding: ReleaseCandidateBinding,
) -> object:
    if kind is AuditPackageKind.ORIGINAL_REQUEST:
        return _parse_original_request(content)
    if kind is AuditPackageKind.FOUNDATION_AND_DECISIONS:
        return _parse_foundation_decisions(content)
    if kind is AuditPackageKind.FINAL_DIFF:
        return _parse_final_diff(content, source_commit=binding.source_commit)
    if kind is AuditPackageKind.FULL_SUITE_OUTPUT:
        return _parse_machine_suite(content, source_commit=binding.source_commit)
    if kind is AuditPackageKind.RELEASE_EVIDENCE:
        return _parse_pre_audit_snapshot(content, binding=binding)
    if kind is AuditPackageKind.BENCHMARK:
        from equity_risk_engine.release.performance import (
            PerformanceEvidenceError,
            parse_performance_campaign,
        )

        try:
            return parse_performance_campaign(content)
        except PerformanceEvidenceError:
            raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_INVALID", kind.value) from None
    if kind is AuditPackageKind.REFERENCE_REPORT:
        from equity_risk_engine.release import reference as reference_module

        parser = getattr(reference_module, "parse_release_reference_archive", None)
        if not callable(parser):
            raise _error("RELEASE_AUDIT_PACKAGE_OWNER_PARSER_MISSING", kind.value)
        try:
            parsed: object = parser(content)
        except reference_module.ReleaseReferenceError:
            raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_INVALID", kind.value) from None
        return parsed
    if kind is AuditPackageKind.RISK_AND_LIMITATIONS:
        return parse_risk_limitations_review(content)
    raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_INVALID", "kind")


@dataclass(frozen=True, slots=True, init=False)
class AuditPackage:
    preflight: ReleasePreflight = dataclass_field(repr=False)
    candidate_binding: ReleaseCandidateBinding = dataclass_field(repr=False)
    content_by_reference: Mapping[str, bytes] = dataclass_field(repr=False)
    risk_review: RiskLimitationsReview = dataclass_field(repr=False)
    candidate_binding_id: str
    pre_audit_snapshot_id: str
    items: tuple[AuditPackageItem, ...]
    audit_package_id: str

    def __init__(
        self,
        *,
        preflight: object,
        items: object,
        content_by_reference: object = None,
    ) -> None:
        if type(preflight) is not ReleasePreflight:
            raise _error("RELEASE_AUDIT_PACKAGE_BINDING_INVALID", "preflight")
        checked_preflight = preflight
        checked_preflight.validate()
        if checked_preflight.candidate_binding is None or checked_preflight.evidence is None:
            raise _error("RELEASE_AUDIT_PACKAGE_BINDING_INVALID", "candidate_binding")
        if type(items) not in {tuple, list}:
            raise _error("RELEASE_AUDIT_PACKAGE_INCOMPLETE", "items")
        values = tuple(cast(Sequence[object], items))
        if any(type(item) is not AuditPackageItem for item in values):
            raise _error("RELEASE_AUDIT_PACKAGE_INCOMPLETE", "items")
        typed = cast(tuple[AuditPackageItem, ...], values)
        if tuple(item.kind for item in typed) != tuple(AuditPackageKind):
            raise _error("RELEASE_AUDIT_PACKAGE_INCOMPLETE", "items")
        if len({item.evidence_reference for item in typed}) != len(typed):
            raise _error("RELEASE_AUDIT_PACKAGE_INCOMPLETE", "evidence_reference")
        if not isinstance(content_by_reference, Mapping):
            raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_MISSING", "content_by_reference")
        raw_content = dict(cast(Mapping[object, object], content_by_reference))
        expected_paths = {_AUDIT_PACKAGE_PATH[kind] for kind in AuditPackageKind}
        if set(raw_content) != expected_paths or any(
            type(path) is not str or type(content) is not bytes or not content
            for path, content in raw_content.items()
        ):
            raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_MISSING", "content_by_reference")
        contents = cast(dict[str, bytes], raw_content)
        binding = checked_preflight.candidate_binding
        binding.validate()
        inventory = {item.relative_path: item.content_digest for item in binding.file_inventory}
        parsed: dict[AuditPackageKind, object] = {}
        for item in typed:
            if item.evidence_reference != _AUDIT_PACKAGE_PATH[item.kind]:
                raise _error("RELEASE_AUDIT_PACKAGE_BINDING_INVALID", item.kind.value)
            content = contents[item.evidence_reference]
            if (
                inventory.get(item.evidence_reference) != item.evidence_digest
                or item.evidence_digest != f"sha256-{sha256(content).hexdigest()}"
            ):
                raise _error("RELEASE_AUDIT_PACKAGE_BINDING_INVALID", item.kind.value)
            parsed[item.kind] = _validate_audit_item_content(item.kind, content, binding=binding)
        risk_review = parsed[AuditPackageKind.RISK_AND_LIMITATIONS]
        pre_audit_snapshot_id = parsed[AuditPackageKind.RELEASE_EVIDENCE]
        if type(risk_review) is not RiskLimitationsReview or type(pre_audit_snapshot_id) is not str:
            raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_INVALID", "parsed_content")
        object.__setattr__(self, "preflight", checked_preflight)
        object.__setattr__(self, "candidate_binding", binding)
        object.__setattr__(self, "content_by_reference", MappingProxyType(dict(contents)))
        object.__setattr__(self, "risk_review", risk_review)
        object.__setattr__(self, "candidate_binding_id", binding.candidate_binding_id)
        object.__setattr__(self, "pre_audit_snapshot_id", pre_audit_snapshot_id)
        object.__setattr__(self, "items", typed)
        object.__setattr__(self, "audit_package_id", canonical_sha256_id(self.identity_payload()))

    @property
    def eligible(self) -> bool:
        self.validate()
        # D166: the current retained snapshot proves exact input bytes, but does not
        # yet reconstruct an eligible prior-candidate readiness graph.  Structural
        # validity is not release eligibility.
        return False

    def identity_payload(self) -> dict[str, object]:
        return {
            "candidate_binding_id": self.candidate_binding_id,
            "items": [item.canonical_payload() for item in self.items],
            "pre_audit_snapshot_id": self.pre_audit_snapshot_id,
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"audit_package_id": self.audit_package_id, **self.identity_payload()}

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())

    def validate(self) -> None:
        self.preflight.validate()
        self.candidate_binding.validate()
        if (
            self.preflight.candidate_binding is None
            or self.preflight.evidence is None
            or self.candidate_binding is not self.preflight.candidate_binding
            or self.candidate_binding_id != self.candidate_binding.candidate_binding_id
        ):
            raise _error("RELEASE_AUDIT_PACKAGE_BINDING_INVALID", "candidate_binding_id")
        if tuple(item.kind for item in self.items) != tuple(AuditPackageKind):
            raise _error("RELEASE_AUDIT_PACKAGE_INCOMPLETE", "items")
        expected_paths = {_AUDIT_PACKAGE_PATH[kind] for kind in AuditPackageKind}
        if (
            not isinstance(self.content_by_reference, Mapping)
            or set(self.content_by_reference) != expected_paths
        ):
            raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_MISSING", "content_by_reference")
        inventory = {
            item.relative_path: item.content_digest
            for item in self.candidate_binding.file_inventory
        }
        parsed_risk: RiskLimitationsReview | None = None
        parsed_snapshot_id: str | None = None
        for item in self.items:
            expected_id = canonical_sha256_id(
                {
                    "evidence_digest": item.evidence_digest,
                    "evidence_reference": item.evidence_reference,
                    "kind": item.kind.value,
                }
            )
            _digest(item.evidence_digest, field="evidence_digest")
            if (
                item.evidence_id != expected_id
                or item.evidence_reference != _AUDIT_PACKAGE_PATH[item.kind]
                or inventory.get(item.evidence_reference) != item.evidence_digest
                or self.content_by_reference.get(item.evidence_reference) is None
                or item.evidence_digest
                != (
                    "sha256-"
                    + sha256(self.content_by_reference[item.evidence_reference]).hexdigest()
                )
            ):
                raise _error("RELEASE_AUDIT_PACKAGE_BINDING_INVALID", item.kind.value)
            parsed = _validate_audit_item_content(
                item.kind,
                self.content_by_reference[item.evidence_reference],
                binding=self.candidate_binding,
            )
            if item.kind is AuditPackageKind.RISK_AND_LIMITATIONS:
                parsed_risk = cast(RiskLimitationsReview, parsed)
            elif item.kind is AuditPackageKind.RELEASE_EVIDENCE:
                parsed_snapshot_id = cast(str, parsed)
        if parsed_risk != self.risk_review or parsed_snapshot_id != self.pre_audit_snapshot_id:
            raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_INVALID", "parsed_content")
        if self.audit_package_id != canonical_sha256_id(self.identity_payload()):
            raise _error("RELEASE_AUDIT_PACKAGE_IDENTITY_INVALID", "audit_package_id")


@dataclass(frozen=True, slots=True, init=False)
class RetainedAuditPackage:
    """Strict acyclic view of an AuditPackage retained by a later candidate."""

    final_candidate_binding: ReleaseCandidateBinding = dataclass_field(repr=False)
    content_by_reference: Mapping[str, bytes] = dataclass_field(repr=False)
    risk_review: RiskLimitationsReview = dataclass_field(repr=False)
    candidate_binding_id: str
    pre_audit_snapshot_id: str
    items: tuple[AuditPackageItem, ...]
    audit_package_id: str

    def __init__(
        self,
        *,
        final_candidate_binding: object,
        candidate_binding_id: object,
        pre_audit_snapshot_id: object,
        items: object,
        audit_package_id: object,
        content_by_reference: object,
    ) -> None:
        if type(final_candidate_binding) is not ReleaseCandidateBinding:
            raise _error("RELEASE_AUDIT_PACKAGE_BINDING_INVALID", "candidate_binding")
        binding = final_candidate_binding
        binding.validate()
        retained_binding_id = _digest(candidate_binding_id, field="candidate_binding_id")
        snapshot_id = _digest(pre_audit_snapshot_id, field="pre_audit_snapshot_id")
        package_id = _digest(audit_package_id, field="audit_package_id")
        if type(items) not in {tuple, list}:
            raise _error("RELEASE_AUDIT_PACKAGE_INCOMPLETE", "items")
        values = tuple(cast(Sequence[object], items))
        if any(type(item) is not AuditPackageItem for item in values):
            raise _error("RELEASE_AUDIT_PACKAGE_INCOMPLETE", "items")
        typed = cast(tuple[AuditPackageItem, ...], values)
        if tuple(item.kind for item in typed) != tuple(AuditPackageKind):
            raise _error("RELEASE_AUDIT_PACKAGE_INCOMPLETE", "items")
        if not isinstance(content_by_reference, Mapping):
            raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_MISSING", "content_by_reference")
        raw_content = dict(cast(Mapping[object, object], content_by_reference))
        expected_paths = {_AUDIT_PACKAGE_PATH[kind] for kind in AuditPackageKind}
        if set(raw_content) != expected_paths or any(
            type(path) is not str or type(content) is not bytes or not content
            for path, content in raw_content.items()
        ):
            raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_MISSING", "content_by_reference")
        contents = cast(dict[str, bytes], raw_content)
        parsed_risk: RiskLimitationsReview | None = None
        parsed_snapshot_id: str | None = None
        for item in typed:
            expected_item_id = canonical_sha256_id(
                {
                    "evidence_digest": item.evidence_digest,
                    "evidence_reference": item.evidence_reference,
                    "kind": item.kind.value,
                }
            )
            if (
                item.evidence_id != expected_item_id
                or item.evidence_reference != _AUDIT_PACKAGE_PATH[item.kind]
            ):
                raise _error("RELEASE_AUDIT_PACKAGE_BINDING_INVALID", item.kind.value)
            content = contents[item.evidence_reference]
            if item.evidence_digest != f"sha256-{sha256(content).hexdigest()}":
                raise _error("RELEASE_AUDIT_PACKAGE_BINDING_INVALID", item.kind.value)
            parsed = _validate_audit_item_content(item.kind, content, binding=binding)
            if item.kind is AuditPackageKind.RISK_AND_LIMITATIONS:
                parsed_risk = cast(RiskLimitationsReview, parsed)
            elif item.kind is AuditPackageKind.RELEASE_EVIDENCE:
                parsed_snapshot_id = cast(str, parsed)
        if parsed_risk is None or parsed_snapshot_id != snapshot_id:
            raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_INVALID", "parsed_content")
        identity = {
            "candidate_binding_id": retained_binding_id,
            "items": [item.canonical_payload() for item in typed],
            "pre_audit_snapshot_id": snapshot_id,
        }
        if package_id != canonical_sha256_id(identity):
            raise _error("RELEASE_AUDIT_PACKAGE_IDENTITY_INVALID", "audit_package_id")
        object.__setattr__(self, "final_candidate_binding", binding)
        object.__setattr__(self, "content_by_reference", MappingProxyType(dict(contents)))
        object.__setattr__(self, "risk_review", parsed_risk)
        object.__setattr__(self, "candidate_binding_id", retained_binding_id)
        object.__setattr__(self, "pre_audit_snapshot_id", snapshot_id)
        object.__setattr__(self, "items", typed)
        object.__setattr__(self, "audit_package_id", package_id)

    def identity_payload(self) -> dict[str, object]:
        return {
            "candidate_binding_id": self.candidate_binding_id,
            "items": [item.canonical_payload() for item in self.items],
            "pre_audit_snapshot_id": self.pre_audit_snapshot_id,
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"audit_package_id": self.audit_package_id, **self.identity_payload()}

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())

    def validate(self) -> None:
        expected = RetainedAuditPackage(
            final_candidate_binding=self.final_candidate_binding,
            candidate_binding_id=self.candidate_binding_id,
            pre_audit_snapshot_id=self.pre_audit_snapshot_id,
            items=self.items,
            audit_package_id=self.audit_package_id,
            content_by_reference=self.content_by_reference,
        )
        if expected.risk_review != self.risk_review:
            raise _error("RELEASE_AUDIT_PACKAGE_CONTENT_INVALID", "risk_review")


def parse_retained_audit_package(
    package_bytes: object,
    *,
    content_by_reference: object,
    candidate_binding: object,
) -> RetainedAuditPackage:
    """Parse exact retained pre-audit bytes against a final candidate's identity."""

    row = _strict_canonical_mapping(
        package_bytes,
        {
            "audit_package_id",
            "candidate_binding_id",
            "items",
            "pre_audit_snapshot_id",
        },
        code="RELEASE_AUDIT_PACKAGE_PARSE_INVALID",
        field="audit_package",
    )
    if type(row["items"]) is not list:
        raise _error("RELEASE_AUDIT_PACKAGE_PARSE_INVALID", "items")
    item_rows = cast(list[object], row["items"])
    if len(item_rows) != len(AuditPackageKind):
        raise _error("RELEASE_AUDIT_PACKAGE_INCOMPLETE", "items")
    items: list[AuditPackageItem] = []
    for index, (raw_item, expected_kind) in enumerate(
        zip(item_rows, AuditPackageKind, strict=True)
    ):
        if type(raw_item) is not dict:
            raise _error("RELEASE_AUDIT_PACKAGE_PARSE_INVALID", f"items[{index}]")
        item_row = cast(dict[object, object], raw_item)
        if (
            set(item_row)
            != {
                "evidence_digest",
                "evidence_id",
                "evidence_reference",
                "kind",
            }
            or item_row["kind"] != expected_kind.value
        ):
            raise _error("RELEASE_AUDIT_PACKAGE_PARSE_INVALID", f"items[{index}]")
        item = AuditPackageItem(
            kind=expected_kind,
            evidence_reference=item_row["evidence_reference"],
            evidence_digest=item_row["evidence_digest"],
        )
        if item_row != item.canonical_payload():
            raise _error("RELEASE_AUDIT_PACKAGE_IDENTITY_INVALID", f"items[{index}]")
        items.append(item)
    retained = RetainedAuditPackage(
        final_candidate_binding=candidate_binding,
        candidate_binding_id=row["candidate_binding_id"],
        pre_audit_snapshot_id=row["pre_audit_snapshot_id"],
        items=tuple(items),
        audit_package_id=row["audit_package_id"],
        content_by_reference=content_by_reference,
    )
    if retained.canonical_bytes() != package_bytes:
        raise _error("RELEASE_AUDIT_PACKAGE_PARSE_INVALID", "audit_package")
    return retained


@dataclass(frozen=True, slots=True, init=False)
class ClosureEvidence:
    preflight: ReleasePreflight = dataclass_field(repr=False)
    gate_evidence: BoundGateEvidence = dataclass_field(repr=False)
    gate: ReleaseReadinessGate
    candidate_binding_id: str
    bound_gate_evidence_id: str
    closure_record_id: str

    def __init__(
        self,
        *,
        preflight: object,
        gate: object,
    ) -> None:
        if (
            type(preflight) is not ReleasePreflight
            or type(gate) is not ReleaseReadinessGate
            or gate
            not in {
                ReleaseReadinessGate.COMPONENTS,
                ReleaseReadinessGate.INDEPENDENT_AUDIT,
            }
        ):
            raise _error("RELEASE_CLOSURE_EVIDENCE_INVALID", "evidence")
        checked = preflight
        checked.validate()
        if checked.candidate_binding is None or checked.evidence is None:
            raise _error("RELEASE_CLOSURE_EVIDENCE_INVALID", "candidate_binding")
        gate_evidence = checked.evidence.record(gate)
        object.__setattr__(self, "preflight", checked)
        object.__setattr__(self, "gate_evidence", gate_evidence)
        object.__setattr__(self, "gate", gate)
        object.__setattr__(
            self, "candidate_binding_id", checked.candidate_binding.candidate_binding_id
        )
        object.__setattr__(self, "bound_gate_evidence_id", gate_evidence.bound_gate_evidence_id)
        object.__setattr__(self, "closure_record_id", canonical_sha256_id(self.identity_payload()))

    @property
    def eligible(self) -> bool:
        self.validate()
        return self.gate_evidence.eligible

    def identity_payload(self) -> dict[str, object]:
        return {
            "bound_gate_evidence_id": self.bound_gate_evidence_id,
            "candidate_binding_id": self.candidate_binding_id,
            "gate": self.gate.value,
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"closure_record_id": self.closure_record_id, **self.identity_payload()}

    def validate(self) -> None:
        self.preflight.validate()
        if (
            self.preflight.candidate_binding is None
            or self.preflight.evidence is None
            or self.candidate_binding_id != self.preflight.candidate_binding.candidate_binding_id
            or self.gate_evidence is not self.preflight.evidence.record(self.gate)
            or self.bound_gate_evidence_id != self.gate_evidence.bound_gate_evidence_id
        ):
            raise _error("RELEASE_CLOSURE_EVIDENCE_INVALID", "evidence")
        if self.closure_record_id != canonical_sha256_id(self.identity_payload()):
            raise _error("RELEASE_CLOSURE_IDENTITY_INVALID", "closure_record_id")


@dataclass(frozen=True, slots=True, init=False)
class MilestoneAuditEvidence:
    audit_package: AuditPackage = dataclass_field(repr=False)
    report_bytes: bytes = dataclass_field(repr=False)
    report: MilestoneAuditReport
    candidate_binding_id: str
    audit_package_id: str
    recommendation: AuditRecommendation
    critical_finding_count: int
    high_finding_count: int
    audit_evidence_id: str

    def __init__(
        self,
        *,
        audit_package: object,
        report_bytes: object,
    ) -> None:
        if type(audit_package) is not AuditPackage or type(report_bytes) is not bytes:
            raise _error("RELEASE_MILESTONE_AUDIT_INVALID", "audit")
        package = audit_package
        package.validate()
        report = parse_milestone_audit_report(report_bytes)
        if (
            report.candidate_binding_id != package.candidate_binding_id
            or report.audit_package_id != package.audit_package_id
        ):
            raise _error("RELEASE_MILESTONE_AUDIT_BINDING_INVALID", "report")
        object.__setattr__(self, "audit_package", package)
        object.__setattr__(self, "report_bytes", report_bytes)
        object.__setattr__(self, "report", report)
        object.__setattr__(self, "candidate_binding_id", package.candidate_binding_id)
        object.__setattr__(self, "audit_package_id", package.audit_package_id)
        object.__setattr__(self, "recommendation", report.recommendation)
        object.__setattr__(
            self,
            "critical_finding_count",
            report.open_critical_finding_count,
        )
        object.__setattr__(self, "high_finding_count", report.open_high_finding_count)
        object.__setattr__(self, "audit_evidence_id", canonical_sha256_id(self.identity_payload()))

    @property
    def eligible(self) -> bool:
        self.validate()
        return (
            self.audit_package.eligible
            and self.recommendation
            in {AuditRecommendation.PASS, AuditRecommendation.PASS_WITH_LIMITATIONS}
            and self.critical_finding_count == 0
            and self.high_finding_count == 0
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "audit_package_id": self.audit_package_id,
            "candidate_binding_id": self.candidate_binding_id,
            "critical_finding_count": self.critical_finding_count,
            "high_finding_count": self.high_finding_count,
            "recommendation": self.recommendation.value,
            "report": self.report.canonical_payload(),
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"audit_evidence_id": self.audit_evidence_id, **self.identity_payload()}

    def validate(self) -> None:
        self.audit_package.validate()
        expected = parse_milestone_audit_report(self.report_bytes)
        if (
            self.report != expected
            or self.candidate_binding_id != self.audit_package.candidate_binding_id
            or self.audit_package_id != self.audit_package.audit_package_id
            or expected.candidate_binding_id != self.candidate_binding_id
            or expected.audit_package_id != self.audit_package_id
            or self.recommendation is not expected.recommendation
            or self.critical_finding_count != expected.open_critical_finding_count
            or self.high_finding_count != expected.open_high_finding_count
        ):
            raise _error("RELEASE_MILESTONE_AUDIT_INVALID", "audit")
        if self.audit_evidence_id != canonical_sha256_id(self.identity_payload()):
            raise _error("RELEASE_MILESTONE_AUDIT_IDENTITY_INVALID", "audit_evidence_id")


class M7ClosureBlocker(StrEnum):
    CLEAN_REPRODUCTION_MISSING = "CLEAN_REPRODUCTION_MISSING"
    PRIOR_RELEASE_PRESERVATION_MISSING = "PRIOR_RELEASE_PRESERVATION_MISSING"
    RISK_REVIEW_INCOMPLETE = "RISK_REVIEW_INCOMPLETE"
    CRITICAL_OR_HIGH_FINDINGS = "CRITICAL_OR_HIGH_FINDINGS"
    AUDIT_PACKAGE_INCOMPLETE = "AUDIT_PACKAGE_INCOMPLETE"
    FULL_SUITE_EVIDENCE_MISSING = "FULL_SUITE_EVIDENCE_MISSING"
    MILESTONE_AUDIT_EVIDENCE_MISSING = "MILESTONE_AUDIT_EVIDENCE_MISSING"


@dataclass(frozen=True, slots=True, init=False)
class M7ReleaseDisposition:
    source_preflight: ReleasePreflight = dataclass_field(repr=False)
    source_reproduction: CleanReproductionEvidence = dataclass_field(repr=False)
    source_preservation: PreservationProof | None = dataclass_field(repr=False)
    source_risk_review: RiskLimitationsReview = dataclass_field(repr=False)
    source_audit_package: AuditPackage | None = dataclass_field(repr=False)
    source_milestone_audit_report_bytes: bytes | None = dataclass_field(repr=False)
    full_suite: ClosureEvidence | None = dataclass_field(repr=False)
    milestone_audit: MilestoneAuditEvidence | None = dataclass_field(repr=False)
    preflight_id: str
    reproduction_id: str
    preservation_proof_id: str | None
    risk_review_id: str
    audit_package_id: str | None
    full_suite_evidence_id: str | None
    milestone_audit_evidence_id: str | None
    blockers: tuple[str, ...]
    candidate_eligible: bool
    publication_complete: bool
    milestone_closed: bool
    checkpoint_authorized: bool
    disposition_id: str

    def __init__(
        self,
        *,
        preflight: ReleasePreflight,
        reproduction: CleanReproductionEvidence,
        preservation: PreservationProof | None,
        risk_review: RiskLimitationsReview,
        audit_package: AuditPackage | None,
        milestone_audit_report_bytes: bytes | None = None,
    ) -> None:
        if (
            type(preflight) is not ReleasePreflight
            or type(reproduction) is not CleanReproductionEvidence
            or type(risk_review) is not RiskLimitationsReview
            or (preservation is not None and type(preservation) is not PreservationProof)
            or (audit_package is not None and type(audit_package) is not AuditPackage)
            or (
                milestone_audit_report_bytes is not None
                and type(milestone_audit_report_bytes) is not bytes
            )
            or (milestone_audit_report_bytes is not None and audit_package is None)
        ):
            raise _error("RELEASE_DISPOSITION_SOURCE_INVALID", "source")
        preflight.validate()
        reproduction.validate()
        if preservation is not None:
            preservation.validate()
        risk_review.validate()
        if audit_package is not None:
            audit_package.validate()
            if (
                preflight.candidate_binding is None
                or audit_package.candidate_binding_id
                != preflight.candidate_binding.candidate_binding_id
                or audit_package.risk_review.review_id != risk_review.review_id
            ):
                raise _error("RELEASE_AUDIT_PACKAGE_BINDING_INVALID", "candidate_binding")
        full_suite: ClosureEvidence | None = None
        milestone_audit: MilestoneAuditEvidence | None = None
        if preflight.candidate_binding is not None and preflight.evidence is not None:
            full_suite = ClosureEvidence(preflight=preflight, gate=ReleaseReadinessGate.COMPONENTS)
        if audit_package is not None and milestone_audit_report_bytes is not None:
            milestone_audit = MilestoneAuditEvidence(
                audit_package=audit_package,
                report_bytes=milestone_audit_report_bytes,
            )
        exact_blockers, candidate, publication = _m7_disposition_state(
            preflight=preflight,
            reproduction=reproduction,
            preservation=preservation,
            risk_review=risk_review,
            audit_package=audit_package,
            full_suite=full_suite,
            milestone_audit=milestone_audit,
        )
        milestone_closed = candidate
        object.__setattr__(self, "source_preflight", preflight)
        object.__setattr__(self, "source_reproduction", reproduction)
        object.__setattr__(self, "source_preservation", preservation)
        object.__setattr__(self, "source_risk_review", risk_review)
        object.__setattr__(self, "source_audit_package", audit_package)
        object.__setattr__(
            self,
            "source_milestone_audit_report_bytes",
            milestone_audit_report_bytes,
        )
        object.__setattr__(self, "full_suite", full_suite)
        object.__setattr__(self, "milestone_audit", milestone_audit)
        object.__setattr__(self, "preflight_id", preflight.preflight_id)
        object.__setattr__(self, "reproduction_id", reproduction.reproduction_id)
        object.__setattr__(
            self, "preservation_proof_id", None if preservation is None else preservation.proof_id
        )
        object.__setattr__(self, "risk_review_id", risk_review.review_id)
        object.__setattr__(
            self,
            "audit_package_id",
            None if audit_package is None else audit_package.audit_package_id,
        )
        object.__setattr__(
            self,
            "full_suite_evidence_id",
            None if full_suite is None else full_suite.closure_record_id,
        )
        object.__setattr__(
            self,
            "milestone_audit_evidence_id",
            None if milestone_audit is None else milestone_audit.audit_evidence_id,
        )
        object.__setattr__(self, "blockers", exact_blockers)
        object.__setattr__(self, "candidate_eligible", candidate)
        object.__setattr__(self, "publication_complete", publication)
        object.__setattr__(self, "milestone_closed", milestone_closed)
        object.__setattr__(self, "checkpoint_authorized", milestone_closed)
        object.__setattr__(self, "disposition_id", canonical_sha256_id(self.identity_payload()))

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return self.identity_payload() | {"disposition_id": self.disposition_id}

    def identity_payload(self) -> dict[str, object]:
        return {
            "audit_package_id": self.audit_package_id,
            "blockers": list(self.blockers),
            "candidate_eligible": self.candidate_eligible,
            "checkpoint_authorized": self.checkpoint_authorized,
            "contract_id": M7_DISPOSITION_CONTRACT_V1,
            "full_suite_evidence_id": self.full_suite_evidence_id,
            "milestone_audit_evidence_id": self.milestone_audit_evidence_id,
            "milestone_closed": self.milestone_closed,
            "preflight_id": self.preflight_id,
            "preservation_proof_id": self.preservation_proof_id,
            "publication_complete": self.publication_complete,
            "reproduction_id": self.reproduction_id,
            "risk_review_id": self.risk_review_id,
        }

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())

    def validate(self) -> None:
        self.source_preflight.validate()
        self.source_reproduction.validate()
        if self.source_preservation is not None:
            self.source_preservation.validate()
        self.source_risk_review.validate()
        if self.source_audit_package is not None:
            self.source_audit_package.validate()
            if (
                self.source_preflight.candidate_binding is None
                or self.source_audit_package.candidate_binding_id
                != self.source_preflight.candidate_binding.candidate_binding_id
                or self.source_audit_package.risk_review.review_id
                != self.source_risk_review.review_id
            ):
                raise _error("RELEASE_AUDIT_PACKAGE_BINDING_INVALID", "candidate_binding")
        expected_full_suite: ClosureEvidence | None = None
        expected_audit: MilestoneAuditEvidence | None = None
        if (
            self.source_preflight.candidate_binding is not None
            and self.source_preflight.evidence is not None
        ):
            expected_full_suite = ClosureEvidence(
                preflight=self.source_preflight, gate=ReleaseReadinessGate.COMPONENTS
            )
        if (
            self.source_audit_package is not None
            and self.source_milestone_audit_report_bytes is not None
        ):
            expected_audit = MilestoneAuditEvidence(
                audit_package=self.source_audit_package,
                report_bytes=self.source_milestone_audit_report_bytes,
            )
        blockers, candidate, publication = _m7_disposition_state(
            preflight=self.source_preflight,
            reproduction=self.source_reproduction,
            preservation=self.source_preservation,
            risk_review=self.source_risk_review,
            audit_package=self.source_audit_package,
            full_suite=expected_full_suite,
            milestone_audit=expected_audit,
        )
        if (
            self.preflight_id != self.source_preflight.preflight_id
            or self.reproduction_id != self.source_reproduction.reproduction_id
            or self.preservation_proof_id
            != (None if self.source_preservation is None else self.source_preservation.proof_id)
            or self.risk_review_id != self.source_risk_review.review_id
            or self.audit_package_id
            != (
                None
                if self.source_audit_package is None
                else self.source_audit_package.audit_package_id
            )
            or self.full_suite_evidence_id
            != (None if expected_full_suite is None else expected_full_suite.closure_record_id)
            or self.milestone_audit_evidence_id
            != (None if expected_audit is None else expected_audit.audit_evidence_id)
            or self.blockers != blockers
            or self.candidate_eligible != candidate
            or self.publication_complete != publication
            or self.milestone_closed != candidate
            or self.checkpoint_authorized != candidate
            or self.disposition_id != canonical_sha256_id(self.identity_payload())
        ):
            raise _error("RELEASE_DISPOSITION_IDENTITY_INVALID", "disposition")


def _m7_disposition_state(
    *,
    preflight: ReleasePreflight,
    reproduction: CleanReproductionEvidence,
    preservation: PreservationProof | None,
    risk_review: RiskLimitationsReview,
    audit_package: AuditPackage | None,
    full_suite: ClosureEvidence | None,
    milestone_audit: MilestoneAuditEvidence | None,
) -> tuple[tuple[str, ...], bool, bool]:
    blockers = [item.value for item in preflight.blockers]
    closure_blockers: list[M7ClosureBlocker] = []
    if not reproduction.eligible:
        closure_blockers.append(M7ClosureBlocker.CLEAN_REPRODUCTION_MISSING)
    if preservation is None:
        closure_blockers.append(M7ClosureBlocker.PRIOR_RELEASE_PRESERVATION_MISSING)
    if not risk_review.complete:
        closure_blockers.append(M7ClosureBlocker.RISK_REVIEW_INCOMPLETE)
    if not risk_review.no_unresolved_critical_or_high:
        closure_blockers.append(M7ClosureBlocker.CRITICAL_OR_HIGH_FINDINGS)
    if audit_package is None or not audit_package.eligible:
        closure_blockers.append(M7ClosureBlocker.AUDIT_PACKAGE_INCOMPLETE)
    if full_suite is None or not full_suite.eligible:
        closure_blockers.append(M7ClosureBlocker.FULL_SUITE_EVIDENCE_MISSING)
    if milestone_audit is None or not milestone_audit.eligible:
        closure_blockers.append(M7ClosureBlocker.MILESTONE_AUDIT_EVIDENCE_MISSING)
    blockers.extend(item.value for item in closure_blockers)
    exact_blockers = tuple(dict.fromkeys(blockers))
    publication_only = {ReleaseReadinessBlocker.PUBLICATION_EVIDENCE_MISSING.value}
    candidate_blockers = tuple(item for item in exact_blockers if item not in publication_only)
    candidate = not candidate_blockers and preflight.release_eligible
    publication = candidate and preflight.publication_complete
    return exact_blockers, candidate, publication


__all__ = [
    "AUDIT_FINAL_DIFF_V1",
    "AUDIT_FOUNDATION_DECISIONS_V1",
    "AUDIT_MACHINE_SUITE_V1",
    "AUDIT_ORIGINAL_REQUEST_V1",
    "CLEAN_REPRODUCTION_CONTRACT_V1",
    "HOTFIX_PLAN_CONTRACT_V1",
    "IMMUTABLE_PRESERVATION_CONTRACT_V1",
    "M7_DISPOSITION_CONTRACT_V1",
    "MILESTONE_AUDIT_REPORT_V1",
    "MILESTONE_AUDIT_REPORT_PATH",
    "FULL_SUITE_COLLECTION_AUTHORITY_UNAVAILABLE",
    "PRE_AUDIT_READINESS_SNAPSHOT_V1",
    "RELEASE_DRILL_CONTRACT_V1",
    "RISK_LIMITATIONS_REVIEW_V1",
    "RISK_LIMITATIONS_REVIEW_PATH",
    "RETAINED_AUDIT_PACKAGE_PATH",
    "ROLLBACK_PLAN_CONTRACT_V1",
    "AuditPackage",
    "AuditPackageItem",
    "AuditPackageKind",
    "AuditFindingDisposition",
    "CleanReproductionEvidence",
    "CleanReproductionSnapshot",
    "ClosureEvidence",
    "DrillEvidenceOrigin",
    "HotfixGate",
    "HotfixPlan",
    "ImmutableBytes",
    "M7ClosureBlocker",
    "M7ReleaseDisposition",
    "MilestoneAuditFinding",
    "MilestoneAuditEvidence",
    "MilestoneAuditReport",
    "PreservationProof",
    "PriorReleaseSnapshot",
    "RegeneratedResult",
    "ReleaseDrillError",
    "RetainedAuditPackage",
    "ReproductionObjectKind",
    "RiskDisposition",
    "RiskLimitationsReview",
    "RiskRecord",
    "RiskSeverity",
    "RollbackPlan",
    "WithdrawalDecision",
    "parse_milestone_audit_report",
    "parse_retained_audit_package",
    "parse_risk_limitations_review",
]
