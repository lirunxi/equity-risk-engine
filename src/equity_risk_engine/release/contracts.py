"""Canonical D154 release-manifest evidence and fail-closed eligibility contracts."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Final, TypeAlias, cast

from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id

RELEASE_EVIDENCE_CONTRACT_V1: Final = "RELEASE_EVIDENCE_CONTRACT_V1"
RELEASE_MANIFEST_SCHEMA_NAME: Final = "release-manifest"
RELEASE_MANIFEST_SCHEMA_VERSION: Final = "1.0"
RELEASE_MANIFEST_PATH: Final = "release-manifest.v1.json"
RELEASE_CHECKSUM_PATH: Final = "checksums.sha256"

REQUIRED_COMPONENT_NAMES: Final = (
    "source-and-lock",
    "schema-catalog",
    "fixtures",
    "quality-gates",
    "statistical-evidence",
    "provider-and-licensing",
    "local-api-security",
    "browser-accessibility",
    "walk-forward",
    "ten-session-evidence",
    "benchmark",
    "reference-report",
    "audit",
    "limitations",
    "distributions",
)

_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,299}$", re.ASCII)
_SHA256_ID = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_COMMIT = re.compile(r"^[0-9a-f]{40}$", re.ASCII)
_PYTHON_RC = re.compile(r"^1\.0\.0rc([1-9][0-9]*)$", re.ASCII)
_TAG_RC = re.compile(r"^v1\.0\.0-rc\.([1-9][0-9]*)$", re.ASCII)


class ReleaseContractError(ValueError):
    """Stable release-control validation failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: str, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> ReleaseContractError:
    return ReleaseContractError(code, field=field)


def _identifier(value: object, *, field: str) -> str:
    if type(value) is not str or _IDENTIFIER.fullmatch(value) is None:
        raise _error("RELEASE_IDENTIFIER_INVALID", field)
    return value


def _digest(value: object, *, field: str) -> str:
    if type(value) is not str or _SHA256_ID.fullmatch(value) is None:
        raise _error("RELEASE_DIGEST_INVALID", field)
    return value


def _safe_path(value: object, *, component_name: str | None = None) -> str:
    if type(value) is not str or not value or "\\" in value or "\x00" in value:
        raise _error("RELEASE_PATH_INVALID", "relative_path")
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or path.as_posix() != value
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise _error("RELEASE_PATH_INVALID", "relative_path")
    if component_name is not None and path.parts[0] != component_name:
        raise _error("RELEASE_COMPONENT_PATH_INVALID", "relative_path")
    if value in {RELEASE_MANIFEST_PATH, RELEASE_CHECKSUM_PATH}:
        raise _error("RELEASE_COMPONENT_PATH_INVALID", "relative_path")
    return value


def _identifier_tuple(value: object, *, field: str) -> tuple[str, ...]:
    if type(value) not in {tuple, list}:
        raise _error("RELEASE_IDENTITY_SET_INVALID", field)
    checked = tuple(
        _identifier(item, field=field) for item in cast(tuple[object, ...] | list[object], value)
    )
    if not checked or checked != tuple(sorted(set(checked))):
        raise _error("RELEASE_IDENTITY_SET_INVALID", field)
    return checked


def _limitation_ids(value: object, *, allow_empty: bool = True) -> tuple[str, ...]:
    if type(value) not in {tuple, list}:
        raise _error("RELEASE_LIMITATION_SET_INVALID", "limitation_ids")
    checked = tuple(
        _identifier(item, field="limitation_id")
        for item in cast(tuple[object, ...] | list[object], value)
    )
    if (not allow_empty and not checked) or checked != tuple(sorted(set(checked))):
        raise _error("RELEASE_LIMITATION_SET_INVALID", "limitation_ids")
    return checked


def _require_nested_identity(
    *,
    identity_payload: Callable[[], dict[str, object]],
    actual_id: object,
    code: str,
    field: str,
) -> None:
    """Fail closed when a previously constructed nested record was mutated."""

    try:
        expected_id = canonical_sha256_id(identity_payload())
    except (AttributeError, TypeError, ValueError):
        raise _error(code, field) from None
    if type(actual_id) is not str or actual_id != expected_id:
        raise _error(code, field)


class EvidenceStatus(StrEnum):
    """Closed status for a required release-evidence cell."""

    PASSED = "PASSED"
    PENDING = "PENDING"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class EvidenceClassification(StrEnum):
    """Shareability classification; only SHAREABLE can enter a release bundle."""

    SHAREABLE = "SHAREABLE"
    PRIVATE = "PRIVATE"
    LICENSED_RAW = "LICENSED_RAW"
    SECRET_BEARING = "SECRET_BEARING"


class AuditRecommendation(StrEnum):
    """Closed independent-audit recommendation."""

    PASS = "PASS"
    PASS_WITH_LIMITATIONS = "PASS_WITH_LIMITATIONS"
    FAIL = "FAIL"


class LimitationDisposition(StrEnum):
    """D123 disposition of one explicit release limitation."""

    ACCEPTED_UNDER_D123 = "ACCEPTED_UNDER_D123"
    UNRESOLVED = "UNRESOLVED"
    REJECTED = "REJECTED"


class ReleaseEligibility(StrEnum):
    """Fail-closed release-candidate eligibility."""

    ELIGIBLE = "ELIGIBLE"
    INELIGIBLE = "INELIGIBLE"


@dataclass(frozen=True, slots=True, init=False)
class ReleaseFile:
    """One exact regular component file and its content digest."""

    relative_path: str
    content_digest: str

    def __init__(self, *, relative_path: object, content_digest: object) -> None:
        object.__setattr__(self, "relative_path", _safe_path(relative_path))
        object.__setattr__(
            self,
            "content_digest",
            _digest(content_digest, field="content_digest"),
        )

    def canonical_payload(self) -> dict[str, str]:
        return {
            "content_digest": self.content_digest,
            "relative_path": self.relative_path,
        }


ReleaseChecksum: TypeAlias = ReleaseFile


@dataclass(frozen=True, slots=True, init=False)
class ReleaseSourceIdentity:
    """Exact candidate version, Git source, tag, and clean-checkout evidence."""

    python_version: str
    release_tag: str
    source_commit: str
    code_source_id: str
    source_commit_exists: bool
    tag_exists: bool
    tag_resolves_to_source: bool
    fresh_checkout_clean: bool
    source_identity_id: str

    def __init__(
        self,
        *,
        python_version: object,
        release_tag: object,
        source_commit: object,
        code_source_id: object,
        source_commit_exists: object,
        tag_exists: object,
        tag_resolves_to_source: object,
        fresh_checkout_clean: object,
    ) -> None:
        if (
            type(python_version) is not str
            or (version_match := _PYTHON_RC.fullmatch(python_version)) is None
        ):
            raise _error("RELEASE_VERSION_INVALID", "python_version")
        if type(release_tag) is not str or (tag_match := _TAG_RC.fullmatch(release_tag)) is None:
            raise _error("RELEASE_TAG_INVALID", "release_tag")
        if version_match.group(1) != tag_match.group(1):
            raise _error("RELEASE_VERSION_TAG_MISMATCH", "release_tag")
        if type(source_commit) is not str or _COMMIT.fullmatch(source_commit) is None:
            raise _error("RELEASE_SOURCE_COMMIT_INVALID", "source_commit")
        for field, value in (
            ("source_commit_exists", source_commit_exists),
            ("tag_exists", tag_exists),
            ("tag_resolves_to_source", tag_resolves_to_source),
            ("fresh_checkout_clean", fresh_checkout_clean),
        ):
            if type(value) is not bool:
                raise _error("RELEASE_SOURCE_EVIDENCE_INVALID", field)
        object.__setattr__(self, "python_version", python_version)
        object.__setattr__(self, "release_tag", release_tag)
        object.__setattr__(self, "source_commit", source_commit)
        object.__setattr__(
            self,
            "code_source_id",
            _identifier(code_source_id, field="code_source_id"),
        )
        object.__setattr__(self, "source_commit_exists", source_commit_exists)
        object.__setattr__(self, "tag_exists", tag_exists)
        object.__setattr__(self, "tag_resolves_to_source", tag_resolves_to_source)
        object.__setattr__(self, "fresh_checkout_clean", fresh_checkout_clean)
        object.__setattr__(self, "source_identity_id", canonical_sha256_id(self.identity_payload()))

    def identity_payload(self) -> dict[str, object]:
        return {
            "code_source_id": self.code_source_id,
            "fresh_checkout_clean": self.fresh_checkout_clean,
            "python_version": self.python_version,
            "release_tag": self.release_tag,
            "source_commit": self.source_commit,
            "source_commit_exists": self.source_commit_exists,
            "tag_exists": self.tag_exists,
            "tag_resolves_to_source": self.tag_resolves_to_source,
        }

    def canonical_payload(self) -> dict[str, object]:
        return {"source_identity_id": self.source_identity_id, **self.identity_payload()}

    @property
    def eligible(self) -> bool:
        return all(
            (
                self.source_commit_exists,
                self.tag_exists,
                self.tag_resolves_to_source,
                self.fresh_checkout_clean,
            )
        )


@dataclass(frozen=True, slots=True, init=False)
class ReleaseLimitation:
    """One explicit, content-addressed, D123-dispositioned limitation."""

    limitation_code: str
    description_digest: str
    evidence_reference: str
    disposition: LimitationDisposition
    release_blocking: bool
    limitation_id: str

    def __init__(
        self,
        *,
        limitation_code: object,
        description_digest: object,
        evidence_reference: object,
        disposition: object,
        release_blocking: object,
    ) -> None:
        if type(disposition) is not LimitationDisposition:
            raise _error("RELEASE_LIMITATION_INVALID", "disposition")
        if type(release_blocking) is not bool:
            raise _error("RELEASE_LIMITATION_INVALID", "release_blocking")
        object.__setattr__(
            self,
            "limitation_code",
            _identifier(limitation_code, field="limitation_code"),
        )
        object.__setattr__(
            self,
            "description_digest",
            _digest(description_digest, field="description_digest"),
        )
        object.__setattr__(
            self,
            "evidence_reference",
            _safe_path(evidence_reference, component_name="limitations"),
        )
        object.__setattr__(self, "disposition", disposition)
        object.__setattr__(self, "release_blocking", release_blocking)
        object.__setattr__(self, "limitation_id", canonical_sha256_id(self.identity_payload()))

    def identity_payload(self) -> dict[str, object]:
        return {
            "description_digest": self.description_digest,
            "disposition": self.disposition.value,
            "evidence_reference": self.evidence_reference,
            "limitation_code": self.limitation_code,
            "release_blocking": self.release_blocking,
        }

    def canonical_payload(self) -> dict[str, object]:
        return {"limitation_id": self.limitation_id, **self.identity_payload()}

    @property
    def eligible(self) -> bool:
        return (
            self.disposition is LimitationDisposition.ACCEPTED_UNDER_D123
            and not self.release_blocking
        )


@dataclass(frozen=True, slots=True, init=False)
class ReleaseComponent:
    """One required release component with exact files, lineage, and status."""

    component_name: str
    evidence_kind: str
    producer: str
    command: str
    execution_environment_id: str
    code_source_id: str
    dependency_lock_id: str
    configuration_id: str
    fixture_id: str
    duration_seconds: float
    status: EvidenceStatus
    sealed: bool
    compatible: bool
    classification: EvidenceClassification
    files: tuple[ReleaseFile, ...]
    limitation_ids: tuple[str, ...]
    component_id: str

    def __init__(
        self,
        *,
        component_name: object,
        evidence_kind: object,
        producer: object,
        command: object,
        execution_environment_id: object,
        code_source_id: object,
        dependency_lock_id: object,
        configuration_id: object,
        fixture_id: object,
        duration_seconds: object,
        status: object,
        sealed: object,
        compatible: object,
        classification: object,
        files: object,
        limitation_ids: object,
    ) -> None:
        if type(component_name) is not str or component_name not in REQUIRED_COMPONENT_NAMES:
            raise _error("RELEASE_COMPONENT_INVALID", "component_name")
        if type(status) is not EvidenceStatus:
            raise _error("RELEASE_COMPONENT_INVALID", "status")
        if type(classification) is not EvidenceClassification:
            raise _error("RELEASE_COMPONENT_INVALID", "classification")
        if type(sealed) is not bool or type(compatible) is not bool:
            raise _error("RELEASE_COMPONENT_INVALID", "validation_state")
        if type(duration_seconds) not in {int, float}:
            raise _error("RELEASE_COMPONENT_INVALID", "duration_seconds")
        checked_duration = float(cast(int | float, duration_seconds))
        if not math.isfinite(checked_duration) or not 0 <= checked_duration < 1e12:
            raise _error("RELEASE_COMPONENT_INVALID", "duration_seconds")
        if type(files) not in {tuple, list} or not files:
            raise _error("RELEASE_COMPONENT_INVALID", "files")
        checked_files: tuple[object, ...] = tuple(cast(tuple[object, ...] | list[object], files))
        if any(type(item) is not ReleaseFile for item in checked_files):
            raise _error("RELEASE_COMPONENT_INVALID", "files")
        typed_files = cast(tuple[ReleaseFile, ...], checked_files)
        paths = tuple(item.relative_path for item in typed_files)
        if paths != tuple(sorted(set(paths))):
            raise _error("RELEASE_COMPONENT_INVALID", "files")
        for path in paths:
            _safe_path(path, component_name=component_name)
        object.__setattr__(self, "component_name", component_name)
        object.__setattr__(self, "evidence_kind", _identifier(evidence_kind, field="evidence_kind"))
        object.__setattr__(self, "producer", _identifier(producer, field="producer"))
        if type(command) is not str or not command or len(command) > 2_000:
            raise _error("RELEASE_COMPONENT_INVALID", "command")
        object.__setattr__(self, "command", command)
        object.__setattr__(
            self,
            "execution_environment_id",
            _identifier(execution_environment_id, field="execution_environment_id"),
        )
        object.__setattr__(
            self,
            "code_source_id",
            _identifier(code_source_id, field="code_source_id"),
        )
        object.__setattr__(
            self,
            "dependency_lock_id",
            _identifier(dependency_lock_id, field="dependency_lock_id"),
        )
        object.__setattr__(
            self,
            "configuration_id",
            _identifier(configuration_id, field="configuration_id"),
        )
        object.__setattr__(self, "fixture_id", _identifier(fixture_id, field="fixture_id"))
        object.__setattr__(self, "duration_seconds", checked_duration)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "sealed", sealed)
        object.__setattr__(self, "compatible", compatible)
        object.__setattr__(self, "classification", classification)
        object.__setattr__(self, "files", typed_files)
        object.__setattr__(self, "limitation_ids", _limitation_ids(limitation_ids))
        object.__setattr__(self, "component_id", canonical_sha256_id(self.identity_payload()))

    def identity_payload(self) -> dict[str, object]:
        return {
            "classification": self.classification.value,
            "code_source_id": self.code_source_id,
            "command": self.command,
            "compatible": self.compatible,
            "component_name": self.component_name,
            "configuration_id": self.configuration_id,
            "dependency_lock_id": self.dependency_lock_id,
            "duration_seconds": self.duration_seconds,
            "evidence_kind": self.evidence_kind,
            "execution_environment_id": self.execution_environment_id,
            "files": [item.canonical_payload() for item in self.files],
            "fixture_id": self.fixture_id,
            "limitation_ids": list(self.limitation_ids),
            "producer": self.producer,
            "sealed": self.sealed,
            "status": self.status.value,
        }

    def canonical_payload(self) -> dict[str, object]:
        return {"component_id": self.component_id, **self.identity_payload()}

    @property
    def eligible(self) -> bool:
        return (
            self.status is EvidenceStatus.PASSED
            and self.sealed
            and self.compatible
            and self.classification is EvidenceClassification.SHAREABLE
        )


@dataclass(frozen=True, slots=True, init=False)
class ReleaseAudit:
    """Exact independent-audit result and limitation linkage."""

    recommendation: AuditRecommendation
    status: EvidenceStatus
    report_path: str
    report_digest: str
    critical_finding_count: int
    high_finding_count: int
    limitation_ids: tuple[str, ...]
    d123_dispositioned: bool
    audit_id: str

    def __init__(
        self,
        *,
        recommendation: object,
        status: object,
        report_path: object,
        report_digest: object,
        critical_finding_count: object,
        high_finding_count: object,
        limitation_ids: object,
        d123_dispositioned: object,
    ) -> None:
        if type(recommendation) is not AuditRecommendation:
            raise _error("RELEASE_AUDIT_INVALID", "recommendation")
        if type(status) is not EvidenceStatus:
            raise _error("RELEASE_AUDIT_INVALID", "status")
        for field, value in (
            ("critical_finding_count", critical_finding_count),
            ("high_finding_count", high_finding_count),
        ):
            if type(value) is not int or value < 0:
                raise _error("RELEASE_AUDIT_INVALID", field)
        if type(d123_dispositioned) is not bool:
            raise _error("RELEASE_AUDIT_INVALID", "d123_dispositioned")
        object.__setattr__(self, "recommendation", recommendation)
        object.__setattr__(self, "status", status)
        object.__setattr__(
            self,
            "report_path",
            _safe_path(report_path, component_name="audit"),
        )
        object.__setattr__(self, "report_digest", _digest(report_digest, field="report_digest"))
        object.__setattr__(self, "critical_finding_count", critical_finding_count)
        object.__setattr__(self, "high_finding_count", high_finding_count)
        object.__setattr__(self, "limitation_ids", _limitation_ids(limitation_ids))
        object.__setattr__(self, "d123_dispositioned", d123_dispositioned)
        object.__setattr__(self, "audit_id", canonical_sha256_id(self.identity_payload()))

    def identity_payload(self) -> dict[str, object]:
        return {
            "critical_finding_count": self.critical_finding_count,
            "d123_dispositioned": self.d123_dispositioned,
            "high_finding_count": self.high_finding_count,
            "limitation_ids": list(self.limitation_ids),
            "recommendation": self.recommendation.value,
            "report_digest": self.report_digest,
            "report_path": self.report_path,
            "status": self.status.value,
        }

    def canonical_payload(self) -> dict[str, object]:
        return {"audit_id": self.audit_id, **self.identity_payload()}

    @property
    def eligible(self) -> bool:
        return (
            self.status is EvidenceStatus.PASSED
            and self.recommendation
            in {AuditRecommendation.PASS, AuditRecommendation.PASS_WITH_LIMITATIONS}
            and self.critical_finding_count == 0
            and self.high_finding_count == 0
            and self.d123_dispositioned
        )


@dataclass(frozen=True, slots=True, init=False)
class ReleaseManifest:
    """One strict, canonical manifest for a complete Release 1 evidence candidate."""

    source: ReleaseSourceIdentity
    dependency_lock_ids: tuple[str, ...]
    build_lock_ids: tuple[str, ...]
    configuration_ids: tuple[str, ...]
    schema_ids: tuple[str, ...]
    template_ids: tuple[str, ...]
    fixture_ids: tuple[str, ...]
    code_source_ids: tuple[str, ...]
    components: tuple[ReleaseComponent, ...]
    audit: ReleaseAudit
    limitations: tuple[ReleaseLimitation, ...]
    eligibility: ReleaseEligibility
    release_manifest_id: str

    def __init__(
        self,
        *,
        source: object,
        dependency_lock_ids: object,
        build_lock_ids: object,
        configuration_ids: object,
        schema_ids: object,
        template_ids: object,
        fixture_ids: object,
        code_source_ids: object,
        components: object,
        audit: object,
        limitations: object,
    ) -> None:
        if type(source) is not ReleaseSourceIdentity:
            raise _error("RELEASE_MANIFEST_INVALID", "source")
        if type(audit) is not ReleaseAudit:
            raise _error("RELEASE_MANIFEST_INVALID", "audit")
        _require_nested_identity(
            identity_payload=source.identity_payload,
            actual_id=source.source_identity_id,
            code="RELEASE_SOURCE_IDENTITY_MISMATCH",
            field="source.source_identity_id",
        )
        _require_nested_identity(
            identity_payload=audit.identity_payload,
            actual_id=audit.audit_id,
            code="RELEASE_AUDIT_IDENTITY_MISMATCH",
            field="audit.audit_id",
        )
        if type(components) not in {tuple, list}:
            raise _error("RELEASE_MANIFEST_INVALID", "components")
        checked_components: tuple[object, ...] = tuple(
            cast(tuple[object, ...] | list[object], components)
        )
        if any(type(item) is not ReleaseComponent for item in checked_components):
            raise _error("RELEASE_COMPONENT_INVENTORY_INVALID", "components")
        typed_components = cast(tuple[ReleaseComponent, ...], checked_components)
        if tuple(item.component_name for item in typed_components) != REQUIRED_COMPONENT_NAMES:
            raise _error("RELEASE_COMPONENT_INVENTORY_INVALID", "components")
        for component in typed_components:
            _require_nested_identity(
                identity_payload=component.identity_payload,
                actual_id=component.component_id,
                code="RELEASE_COMPONENT_IDENTITY_MISMATCH",
                field=f"components.{component.component_name}.component_id",
            )
        all_paths = tuple(
            file.relative_path for component in typed_components for file in component.files
        )
        if len(all_paths) != len(set(all_paths)):
            raise _error("RELEASE_COMPONENT_INVENTORY_INVALID", "files")
        if type(limitations) not in {tuple, list}:
            raise _error("RELEASE_MANIFEST_INVALID", "limitations")
        checked_limitations: tuple[object, ...] = tuple(
            cast(tuple[object, ...] | list[object], limitations)
        )
        if any(type(item) is not ReleaseLimitation for item in checked_limitations):
            raise _error("RELEASE_MANIFEST_INVALID", "limitations")
        typed_limitations = cast(tuple[ReleaseLimitation, ...], checked_limitations)
        for limitation in typed_limitations:
            _require_nested_identity(
                identity_payload=limitation.identity_payload,
                actual_id=limitation.limitation_id,
                code="RELEASE_LIMITATION_IDENTITY_MISMATCH",
                field="limitations.limitation_id",
            )
        limitation_ids = tuple(item.limitation_id for item in typed_limitations)
        if limitation_ids != tuple(sorted(set(limitation_ids))):
            raise _error("RELEASE_LIMITATION_SET_INVALID", "limitations")
        referenced_limitations = {
            item for component in typed_components for item in component.limitation_ids
        } | set(audit.limitation_ids)
        if referenced_limitations != set(limitation_ids):
            raise _error("RELEASE_LIMITATION_REFERENCE_INVALID", "limitation_ids")
        checked_dependency_lock_ids = _identifier_tuple(
            dependency_lock_ids,
            field="dependency_lock_ids",
        )
        checked_build_lock_ids = _identifier_tuple(build_lock_ids, field="build_lock_ids")
        checked_configuration_ids = _identifier_tuple(
            configuration_ids,
            field="configuration_ids",
        )
        checked_schema_ids = _identifier_tuple(schema_ids, field="schema_ids")
        checked_template_ids = _identifier_tuple(template_ids, field="template_ids")
        checked_fixture_ids = _identifier_tuple(fixture_ids, field="fixture_ids")
        checked_code_source_ids = _identifier_tuple(code_source_ids, field="code_source_ids")
        if source.code_source_id not in checked_code_source_ids:
            raise _error("RELEASE_SOURCE_LINEAGE_INVALID", "source.code_source_id")
        for component in typed_components:
            component_field = f"components.{component.component_name}"
            if component.code_source_id != source.code_source_id:
                raise _error(
                    "RELEASE_COMPONENT_SOURCE_MISMATCH",
                    f"{component_field}.code_source_id",
                )
            for value, inventory, field in (
                (
                    component.dependency_lock_id,
                    checked_dependency_lock_ids,
                    "dependency_lock_id",
                ),
                (component.configuration_id, checked_configuration_ids, "configuration_id"),
                (component.fixture_id, checked_fixture_ids, "fixture_id"),
            ):
                if value not in inventory:
                    raise _error(
                        "RELEASE_COMPONENT_LINEAGE_INVALID",
                        f"{component_field}.{field}",
                    )
        object.__setattr__(self, "source", source)
        object.__setattr__(self, "dependency_lock_ids", checked_dependency_lock_ids)
        object.__setattr__(self, "build_lock_ids", checked_build_lock_ids)
        object.__setattr__(self, "configuration_ids", checked_configuration_ids)
        object.__setattr__(self, "schema_ids", checked_schema_ids)
        object.__setattr__(self, "template_ids", checked_template_ids)
        object.__setattr__(self, "fixture_ids", checked_fixture_ids)
        object.__setattr__(self, "code_source_ids", checked_code_source_ids)
        object.__setattr__(self, "components", typed_components)
        object.__setattr__(self, "audit", audit)
        object.__setattr__(self, "limitations", typed_limitations)
        eligibility = (
            ReleaseEligibility.ELIGIBLE
            if source.eligible
            and all(component.eligible for component in typed_components)
            and audit.eligible
            and all(limitation.eligible for limitation in typed_limitations)
            else ReleaseEligibility.INELIGIBLE
        )
        object.__setattr__(self, "eligibility", eligibility)
        object.__setattr__(
            self,
            "release_manifest_id",
            canonical_sha256_id(self.identity_payload()),
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "audit": self.audit.canonical_payload(),
            "build_lock_ids": list(self.build_lock_ids),
            "code_source_ids": list(self.code_source_ids),
            "components": [component.canonical_payload() for component in self.components],
            "configuration_ids": list(self.configuration_ids),
            "contract_id": RELEASE_EVIDENCE_CONTRACT_V1,
            "dependency_lock_ids": list(self.dependency_lock_ids),
            "eligibility": self.eligibility.value,
            "fixture_ids": list(self.fixture_ids),
            "limitations": [limitation.canonical_payload() for limitation in self.limitations],
            "schema_ids": list(self.schema_ids),
            "schema_name": RELEASE_MANIFEST_SCHEMA_NAME,
            "schema_version": RELEASE_MANIFEST_SCHEMA_VERSION,
            "source": self.source.canonical_payload(),
            "template_ids": list(self.template_ids),
        }

    def canonical_payload(self) -> dict[str, object]:
        return {"release_manifest_id": self.release_manifest_id, **self.identity_payload()}

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())

    def require_eligible(self) -> ReleaseManifest:
        if self.eligibility is not ReleaseEligibility.ELIGIBLE:
            raise _error("RELEASE_CANDIDATE_INELIGIBLE", "eligibility")
        return self


__all__ = [
    "RELEASE_CHECKSUM_PATH",
    "RELEASE_EVIDENCE_CONTRACT_V1",
    "RELEASE_MANIFEST_PATH",
    "RELEASE_MANIFEST_SCHEMA_NAME",
    "RELEASE_MANIFEST_SCHEMA_VERSION",
    "REQUIRED_COMPONENT_NAMES",
    "AuditRecommendation",
    "EvidenceClassification",
    "EvidenceStatus",
    "LimitationDisposition",
    "ReleaseAudit",
    "ReleaseComponent",
    "ReleaseChecksum",
    "ReleaseContractError",
    "ReleaseEligibility",
    "ReleaseFile",
    "ReleaseLimitation",
    "ReleaseManifest",
    "ReleaseSourceIdentity",
]
