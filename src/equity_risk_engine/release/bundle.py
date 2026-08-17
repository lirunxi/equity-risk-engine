"""Immutable, independently validated Release 1 evidence bundles.

This module is deliberately offline.  It assembles caller-supplied evidence bytes,
validates the final filesystem tree, and performs read-only release preflight checks.
It never changes Git, package metadata, a tag, or a published artifact.
"""

from __future__ import annotations

import argparse
import ctypes
import errno
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import Final, cast

from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.release.contracts import (
    RELEASE_CHECKSUM_PATH,
    RELEASE_MANIFEST_PATH,
    REQUIRED_COMPONENT_NAMES,
    AuditRecommendation,
    EvidenceClassification,
    EvidenceStatus,
    LimitationDisposition,
    ReleaseAudit,
    ReleaseComponent,
    ReleaseContractError,
    ReleaseEligibility,
    ReleaseFile,
    ReleaseLimitation,
    ReleaseManifest,
    ReleaseSourceIdentity,
)
from equity_risk_engine.release.security import (
    CandidateInventoryFile,
    EvidenceExecution,
    InventoryKind,
    InventoryScrubEvidence,
    scrub_candidate_inventory,
)

RELEASE_BUNDLE_CONTRACT_V1: Final = "RELEASE_EVIDENCE_BUNDLE_V1"
RELEASE_PREFLIGHT_CONTRACT_V1: Final = "RELEASE_READINESS_PREFLIGHT_V1"
RELEASE_READINESS_EVIDENCE_CONTRACT_V1: Final = "RELEASE_READINESS_EVIDENCE_V1"
RELEASE_GATE_ARTIFACT_CONTRACT_V1: Final = "RELEASE_GATE_ARTIFACT_V1"
RELEASE_GATE_CHECK_EVIDENCE_CONTRACT_V1: Final = "RELEASE_GATE_CHECK_EVIDENCE_V1"
RELEASE_GATE_AUTHORITY_CONTRACT_V1: Final = "RELEASE_GATE_AUTHORITY_V1"
RELEASE_CANDIDATE_SCOPE_CONTRACT_V1: Final = "RELEASE_CANDIDATE_SCOPE_V1"
RELEASE_CANDIDATE_BINDING_CONTRACT_V1: Final = "RELEASE_CANDIDATE_BINDING_V1"
RELEASE_BOUND_READINESS_CONTRACT_V1: Final = "RELEASE_BOUND_READINESS_V1"
FULL_SUITE_COLLECTION_EVIDENCE_V1: Final = "FULL_SUITE_COLLECTION_EVIDENCE_V1"
FULL_SUITE_MACHINE_EVIDENCE_V1: Final = "FULL_SUITE_MACHINE_EVIDENCE_V1"
FULL_SUITE_COLLECTION_COMMAND_V1: Final = "PYTEST_EXACT_PROJECT_COLLECTION_V1"
FULL_SUITE_COMMAND_V1: Final = "PYTEST_FULL_PROJECT_SUITE_V1"
RELEASE_READINESS_EVIDENCE_PATH: Final = "quality-gates/release-readiness-evidence.v1.json"
MAX_BUNDLE_FILE_BYTES: Final = 256 * 1024 * 1024
MAX_BUNDLE_FILE_COUNT: Final = 100_000
MAX_FULL_SUITE_CASE_COUNT: Final = 100_000

_SAFE_PATH = re.compile(
    r"^(?:"
    + "|".join(re.escape(item) for item in REQUIRED_COMPONENT_NAMES)
    + r")/[A-Za-z0-9._=@+,-]+(?:/[A-Za-z0-9._=@+,-]+)*$",
    re.ASCII,
)
_CHECKSUM_LINE = re.compile(r"^([0-9a-f]{64})  (.+)$", re.ASCII)
_RC_VERSION = re.compile(r"^1\.0\.0rc([1-9][0-9]*)$", re.ASCII)
_RC_TAG = re.compile(r"^v1\.0\.0-rc\.([1-9][0-9]*)$", re.ASCII)
_COMMIT = re.compile(r"^[0-9a-f]{40}$", re.ASCII)


class ReleaseBundleError(ValueError):
    """Stable fail-closed release-bundle or preflight failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: str, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> ReleaseBundleError:
    return ReleaseBundleError(code, field=field)


def _sha256_id(content: bytes) -> str:
    return f"sha256-{sha256(content).hexdigest()}"


def _safe_component_path(value: object) -> str:
    if (
        type(value) is not str
        or len(value) > 1_000
        or _SAFE_PATH.fullmatch(value) is None
        or "\\" in value
        or "\x00" in value
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
    ):
        raise _error("RELEASE_BUNDLE_PATH_INVALID", "relative_path")
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or path.as_posix() != value
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise _error("RELEASE_BUNDLE_PATH_INVALID", "relative_path")
    return value


def _strict_json(content: bytes, *, field: str) -> object:
    def pairs(rows: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in rows:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = value
        return result

    def constant(value: str) -> None:
        raise ValueError(value)

    try:
        return json.loads(
            content,
            object_pairs_hook=pairs,
            parse_constant=constant,
        )
    except (UnicodeError, json.JSONDecodeError, ValueError):
        raise _error("RELEASE_BUNDLE_JSON_INVALID", field) from None


def _closed_mapping(value: object, fields: set[str], *, field: str) -> dict[str, object]:
    if type(value) is not dict or set(cast(dict[object, object], value)) != fields:
        raise _error("RELEASE_MANIFEST_SCHEMA_INVALID", field)
    if any(type(key) is not str for key in cast(dict[object, object], value)):
        raise _error("RELEASE_MANIFEST_SCHEMA_INVALID", field)
    return cast(dict[str, object], value)


def _sequence(value: object, *, field: str) -> tuple[object, ...]:
    if type(value) is not list:
        raise _error("RELEASE_MANIFEST_SCHEMA_INVALID", field)
    return tuple(cast(list[object], value))


def _enum(enum_type: type[StrEnum], value: object, *, field: str) -> StrEnum:
    if type(value) is not str:
        raise _error("RELEASE_MANIFEST_SCHEMA_INVALID", field)
    try:
        return enum_type(value)
    except ValueError:
        raise _error("RELEASE_MANIFEST_SCHEMA_INVALID", field) from None


_SOURCE_FIELDS: Final = {
    "source_identity_id",
    "python_version",
    "release_tag",
    "source_commit",
    "code_source_id",
    "source_commit_exists",
    "tag_exists",
    "tag_resolves_to_source",
    "fresh_checkout_clean",
}
_FILE_FIELDS: Final = {"relative_path", "content_digest"}
_COMPONENT_FIELDS: Final = {
    "component_id",
    "component_name",
    "evidence_kind",
    "producer",
    "command",
    "execution_environment_id",
    "code_source_id",
    "dependency_lock_id",
    "configuration_id",
    "fixture_id",
    "duration_seconds",
    "status",
    "sealed",
    "compatible",
    "classification",
    "files",
    "limitation_ids",
}
_AUDIT_FIELDS: Final = {
    "audit_id",
    "recommendation",
    "status",
    "report_path",
    "report_digest",
    "critical_finding_count",
    "high_finding_count",
    "limitation_ids",
    "d123_dispositioned",
}
_LIMITATION_FIELDS: Final = {
    "limitation_id",
    "limitation_code",
    "description_digest",
    "evidence_reference",
    "disposition",
    "release_blocking",
}
_MANIFEST_FIELDS: Final = {
    "release_manifest_id",
    "contract_id",
    "schema_name",
    "schema_version",
    "source",
    "dependency_lock_ids",
    "build_lock_ids",
    "configuration_ids",
    "schema_ids",
    "template_ids",
    "fixture_ids",
    "code_source_ids",
    "components",
    "audit",
    "limitations",
    "eligibility",
}


def _release_file(value: object) -> ReleaseFile:
    row = _closed_mapping(value, _FILE_FIELDS, field="component.files")
    _safe_component_path(row["relative_path"])
    return ReleaseFile(relative_path=row["relative_path"], content_digest=row["content_digest"])


def _release_component(value: object) -> ReleaseComponent:
    row = _closed_mapping(value, _COMPONENT_FIELDS, field="components")
    files = tuple(_release_file(item) for item in _sequence(row["files"], field="files"))
    return ReleaseComponent(
        component_name=row["component_name"],
        evidence_kind=row["evidence_kind"],
        producer=row["producer"],
        command=row["command"],
        execution_environment_id=row["execution_environment_id"],
        code_source_id=row["code_source_id"],
        dependency_lock_id=row["dependency_lock_id"],
        configuration_id=row["configuration_id"],
        fixture_id=row["fixture_id"],
        duration_seconds=row["duration_seconds"],
        status=_enum(EvidenceStatus, row["status"], field="status"),
        sealed=row["sealed"],
        compatible=row["compatible"],
        classification=_enum(EvidenceClassification, row["classification"], field="classification"),
        files=files,
        limitation_ids=_sequence(row["limitation_ids"], field="limitation_ids"),
    )


def parse_release_manifest(content: bytes) -> ReleaseManifest:
    """Independently parse, schema-check, reconstruct, and identity-check a manifest."""

    decoded = _strict_json(content, field=RELEASE_MANIFEST_PATH)
    row = _closed_mapping(decoded, _MANIFEST_FIELDS, field=RELEASE_MANIFEST_PATH)
    if canonical_json_bytes(row) != content:
        raise _error("RELEASE_MANIFEST_NOT_CANONICAL", RELEASE_MANIFEST_PATH)
    source_row = _closed_mapping(row["source"], _SOURCE_FIELDS, field="source")
    source = ReleaseSourceIdentity(
        python_version=source_row["python_version"],
        release_tag=source_row["release_tag"],
        source_commit=source_row["source_commit"],
        code_source_id=source_row["code_source_id"],
        source_commit_exists=source_row["source_commit_exists"],
        tag_exists=source_row["tag_exists"],
        tag_resolves_to_source=source_row["tag_resolves_to_source"],
        fresh_checkout_clean=source_row["fresh_checkout_clean"],
    )
    audit_row = _closed_mapping(row["audit"], _AUDIT_FIELDS, field="audit")
    audit = ReleaseAudit(
        recommendation=_enum(
            AuditRecommendation, audit_row["recommendation"], field="recommendation"
        ),
        status=_enum(EvidenceStatus, audit_row["status"], field="status"),
        report_path=audit_row["report_path"],
        report_digest=audit_row["report_digest"],
        critical_finding_count=audit_row["critical_finding_count"],
        high_finding_count=audit_row["high_finding_count"],
        limitation_ids=_sequence(audit_row["limitation_ids"], field="limitation_ids"),
        d123_dispositioned=audit_row["d123_dispositioned"],
    )
    limitations = tuple(
        ReleaseLimitation(
            limitation_code=(
                limitation := _closed_mapping(item, _LIMITATION_FIELDS, field="limitations")
            )["limitation_code"],
            description_digest=limitation["description_digest"],
            evidence_reference=limitation["evidence_reference"],
            disposition=_enum(
                LimitationDisposition, limitation["disposition"], field="disposition"
            ),
            release_blocking=limitation["release_blocking"],
        )
        for item in _sequence(row["limitations"], field="limitations")
    )
    try:
        manifest = ReleaseManifest(
            source=source,
            dependency_lock_ids=_sequence(row["dependency_lock_ids"], field="dependency_lock_ids"),
            build_lock_ids=_sequence(row["build_lock_ids"], field="build_lock_ids"),
            configuration_ids=_sequence(row["configuration_ids"], field="configuration_ids"),
            schema_ids=_sequence(row["schema_ids"], field="schema_ids"),
            template_ids=_sequence(row["template_ids"], field="template_ids"),
            fixture_ids=_sequence(row["fixture_ids"], field="fixture_ids"),
            code_source_ids=_sequence(row["code_source_ids"], field="code_source_ids"),
            components=tuple(
                _release_component(item)
                for item in _sequence(row["components"], field="components")
            ),
            audit=audit,
            limitations=limitations,
        )
    except ReleaseContractError as exc:
        raise _error("RELEASE_MANIFEST_SCHEMA_INVALID", exc.field) from None
    if manifest.canonical_payload() != row or manifest.canonical_bytes() != content:
        raise _error("RELEASE_MANIFEST_IDENTITY_MISMATCH", RELEASE_MANIFEST_PATH)
    return manifest


@dataclass(frozen=True, slots=True, repr=False)
class BundlePayload:
    """One caller-supplied component file; bytes never appear in repr or evidence."""

    relative_path: str
    content: bytes
    classification: EvidenceClassification = EvidenceClassification.SHAREABLE

    def __post_init__(self) -> None:
        _safe_component_path(self.relative_path)
        if type(self.content) is not bytes or len(self.content) > MAX_BUNDLE_FILE_BYTES:
            raise _error("RELEASE_BUNDLE_PAYLOAD_INVALID", "content")
        if type(self.classification) is not EvidenceClassification:
            raise _error("RELEASE_BUNDLE_PAYLOAD_INVALID", "classification")

    def __repr__(self) -> str:
        return (
            f"BundlePayload(relative_path={self.relative_path!r}, content=<masked bytes>, "
            f"classification={self.classification.value!r})"
        )


@dataclass(frozen=True, slots=True)
class BundleChecksum:
    """One canonical checksum row, including the root manifest path."""

    relative_path: str
    content_digest: str

    def __post_init__(self) -> None:
        if self.relative_path not in {RELEASE_MANIFEST_PATH, RELEASE_CHECKSUM_PATH}:
            _safe_component_path(self.relative_path)
        if not re.fullmatch(r"sha256-[0-9a-f]{64}", self.content_digest, re.ASCII):
            raise _error("RELEASE_CHECKSUM_INVALID", "content_digest")

    def canonical_payload(self) -> dict[str, str]:
        return {
            "content_digest": self.content_digest,
            "relative_path": self.relative_path,
        }


@dataclass(frozen=True, slots=True, init=False)
class ReleaseCandidateBinding:
    """Acyclic candidate scope plus the exact post-validation bundle inventory."""

    bundle_id: str
    release_manifest_id: str
    manifest_eligibility: ReleaseEligibility
    python_version: str
    release_tag: str
    source_commit: str
    code_source_ids: tuple[str, ...]
    dependency_lock_ids: tuple[str, ...]
    build_lock_ids: tuple[str, ...]
    configuration_ids: tuple[str, ...]
    fixture_ids: tuple[str, ...]
    scope_inventory: tuple[BundleChecksum, ...]
    file_inventory: tuple[BundleChecksum, ...]
    candidate_scope_id: str
    candidate_binding_id: str

    def __init__(
        self,
        *,
        bundle_id: object,
        manifest: object,
        scope_inventory: object,
        file_inventory: object,
    ) -> None:
        if type(manifest) is not ReleaseManifest:
            raise _error("RELEASE_CANDIDATE_BINDING_INVALID", "manifest")
        checked_manifest = manifest
        for field, value in (
            ("scope_inventory", scope_inventory),
            ("file_inventory", file_inventory),
        ):
            if type(value) not in {tuple, list}:
                raise _error("RELEASE_CANDIDATE_BINDING_INVALID", field)
            rows = tuple(cast(Sequence[object], value))
            if any(type(item) is not BundleChecksum for item in rows):
                raise _error("RELEASE_CANDIDATE_BINDING_INVALID", field)
            typed = cast(tuple[BundleChecksum, ...], rows)
            if tuple(item.relative_path for item in typed) != tuple(
                sorted({item.relative_path for item in typed})
            ):
                raise _error("RELEASE_CANDIDATE_BINDING_INVALID", field)
            object.__setattr__(self, field, typed)
        object.__setattr__(self, "bundle_id", _readiness_digest(bundle_id, field="bundle_id"))
        object.__setattr__(self, "release_manifest_id", checked_manifest.release_manifest_id)
        object.__setattr__(self, "manifest_eligibility", checked_manifest.eligibility)
        object.__setattr__(self, "python_version", checked_manifest.source.python_version)
        object.__setattr__(self, "release_tag", checked_manifest.source.release_tag)
        object.__setattr__(self, "source_commit", checked_manifest.source.source_commit)
        object.__setattr__(self, "code_source_ids", checked_manifest.code_source_ids)
        object.__setattr__(self, "dependency_lock_ids", checked_manifest.dependency_lock_ids)
        object.__setattr__(self, "build_lock_ids", checked_manifest.build_lock_ids)
        object.__setattr__(self, "configuration_ids", checked_manifest.configuration_ids)
        object.__setattr__(self, "fixture_ids", checked_manifest.fixture_ids)
        object.__setattr__(self, "candidate_scope_id", canonical_sha256_id(self.scope_payload()))
        object.__setattr__(
            self, "candidate_binding_id", canonical_sha256_id(self.identity_payload())
        )

    def scope_payload(self) -> dict[str, object]:
        return {
            "build_lock_ids": list(self.build_lock_ids),
            "code_source_ids": list(self.code_source_ids),
            "configuration_ids": list(self.configuration_ids),
            "contract_id": RELEASE_CANDIDATE_SCOPE_CONTRACT_V1,
            "dependency_lock_ids": list(self.dependency_lock_ids),
            "fixture_ids": list(self.fixture_ids),
            "python_version": self.python_version,
            "release_tag": self.release_tag,
            "scope_inventory": [item.canonical_payload() for item in self.scope_inventory],
            "source_commit": self.source_commit,
        }

    def identity_payload(self) -> dict[str, object]:
        return {
            "bundle_id": self.bundle_id,
            "candidate_scope_id": self.candidate_scope_id,
            "contract_id": RELEASE_CANDIDATE_BINDING_CONTRACT_V1,
            "file_inventory": [item.canonical_payload() for item in self.file_inventory],
            "manifest_eligibility": self.manifest_eligibility.value,
            "release_manifest_id": self.release_manifest_id,
            "scope": self.scope_payload(),
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"candidate_binding_id": self.candidate_binding_id, **self.identity_payload()}

    def validate(self) -> None:
        _readiness_digest(self.bundle_id, field="bundle_id")
        _readiness_digest(self.release_manifest_id, field="release_manifest_id")
        if (
            type(self.manifest_eligibility) is not ReleaseEligibility
            or self.candidate_scope_id != canonical_sha256_id(self.scope_payload())
            or self.candidate_binding_id != canonical_sha256_id(self.identity_payload())
        ):
            raise _error("RELEASE_CANDIDATE_BINDING_INVALID", "candidate_binding_id")


@dataclass(frozen=True, slots=True)
class ValidatedReleaseBundle:
    """Digest-bound result of an independent release-bundle read."""

    manifest: ReleaseManifest
    checksums: tuple[BundleChecksum, ...]
    inventory: InventoryScrubEvidence
    bundle_id: str
    candidate_binding: ReleaseCandidateBinding

    def canonical_payload(self) -> dict[str, object]:
        return {
            "bundle_id": self.bundle_id,
            "contract_id": RELEASE_BUNDLE_CONTRACT_V1,
            "inventory_evidence_id": self.inventory.inventory_evidence_id,
            "release_manifest_id": self.manifest.release_manifest_id,
            "checksums": [item.canonical_payload() for item in self.checksums],
            "candidate_binding": self.candidate_binding.canonical_payload(),
        }


def _manifest_file_map(manifest: ReleaseManifest) -> dict[str, ReleaseFile]:
    return {
        file.relative_path: file for component in manifest.components for file in component.files
    }


def _scope_inventory(manifest: ReleaseManifest) -> tuple[BundleChecksum, ...]:
    return tuple(
        BundleChecksum(relative_path=path, content_digest=file.content_digest)
        for path, file in sorted(_manifest_file_map(manifest).items())
        if path not in _CONTROL_PATHS
    )


def derive_candidate_scope_id(manifest: ReleaseManifest) -> str:
    """Derive the acyclic source/lineage/base-file scope embedded by gate artifacts."""

    if type(manifest) is not ReleaseManifest:
        raise _error("RELEASE_CANDIDATE_BINDING_INVALID", "manifest")
    inventory = _scope_inventory(manifest)
    payload = {
        "build_lock_ids": list(manifest.build_lock_ids),
        "code_source_ids": list(manifest.code_source_ids),
        "configuration_ids": list(manifest.configuration_ids),
        "contract_id": RELEASE_CANDIDATE_SCOPE_CONTRACT_V1,
        "dependency_lock_ids": list(manifest.dependency_lock_ids),
        "fixture_ids": list(manifest.fixture_ids),
        "python_version": manifest.source.python_version,
        "release_tag": manifest.source.release_tag,
        "scope_inventory": [item.canonical_payload() for item in inventory],
        "source_commit": manifest.source.source_commit,
    }
    return canonical_sha256_id(payload)


def _expected_directories(paths: Sequence[str]) -> set[str]:
    directories = set(REQUIRED_COMPONENT_NAMES)
    for value in paths:
        parts = PurePosixPath(value).parts
        directories.update(
            PurePosixPath(*parts[:index]).as_posix() for index in range(2, len(parts))
        )
    return directories


def _checksum_bytes(files: Mapping[str, bytes]) -> bytes:
    return b"".join(
        f"{sha256(files[path]).hexdigest()}  {path}\n".encode("ascii") for path in sorted(files)
    )


def _parse_checksums(content: bytes) -> tuple[BundleChecksum, ...]:
    try:
        text = content.decode("ascii")
    except UnicodeError:
        raise _error("RELEASE_CHECKSUM_INVALID", RELEASE_CHECKSUM_PATH) from None
    if not text or not text.endswith("\n"):
        raise _error("RELEASE_CHECKSUM_INVALID", RELEASE_CHECKSUM_PATH)
    rows: list[BundleChecksum] = []
    for raw_line in text[:-1].split("\n"):
        match = _CHECKSUM_LINE.fullmatch(raw_line)
        if match is None:
            raise _error("RELEASE_CHECKSUM_INVALID", RELEASE_CHECKSUM_PATH)
        path = match.group(2)
        if path not in {RELEASE_MANIFEST_PATH}:
            _safe_component_path(path)
        rows.append(BundleChecksum(relative_path=path, content_digest=f"sha256-{match.group(1)}"))
    paths = tuple(item.relative_path for item in rows)
    if paths != tuple(sorted(set(paths))) or RELEASE_CHECKSUM_PATH in paths:
        raise _error("RELEASE_CHECKSUM_INVALID", RELEASE_CHECKSUM_PATH)
    return tuple(rows)


def _read_regular(path: Path, *, field: str) -> bytes:
    try:
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise _error("RELEASE_BUNDLE_FILE_TYPE_INVALID", field)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags)
        try:
            opened = os.fstat(descriptor)
            identity = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
            if (
                not stat.S_ISREG(opened.st_mode)
                or opened.st_nlink != 1
                or identity != (opened.st_dev, opened.st_ino, opened.st_size, opened.st_mtime_ns)
                or opened.st_size > MAX_BUNDLE_FILE_BYTES
            ):
                raise _error("RELEASE_BUNDLE_FILE_MUTATED", field)
            chunks: list[bytes] = []
            remaining = opened.st_size
            while remaining:
                chunk = os.read(descriptor, min(remaining, 1024 * 1024))
                if not chunk:
                    raise _error("RELEASE_BUNDLE_FILE_MUTATED", field)
                chunks.append(chunk)
                remaining -= len(chunk)
            if os.read(descriptor, 1):
                raise _error("RELEASE_BUNDLE_FILE_MUTATED", field)
            after_open = os.fstat(descriptor)
        finally:
            os.close(descriptor)
        after = path.lstat()
    except ReleaseBundleError:
        raise
    except OSError:
        raise _error("RELEASE_BUNDLE_READ_FAILED", field) from None
    final_identity = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
    open_identity = (
        after_open.st_dev,
        after_open.st_ino,
        after_open.st_size,
        after_open.st_mtime_ns,
    )
    if identity != open_identity or identity != final_identity or after.st_nlink != 1:
        raise _error("RELEASE_BUNDLE_FILE_MUTATED", field)
    return b"".join(chunks)


def _scan_bundle(root: Path) -> tuple[dict[str, bytes], set[str]]:
    try:
        root_stat = root.lstat()
    except OSError:
        raise _error("RELEASE_BUNDLE_ROOT_INVALID", "bundle_root") from None
    if not stat.S_ISDIR(root_stat.st_mode) or root.is_symlink():
        raise _error("RELEASE_BUNDLE_ROOT_INVALID", "bundle_root")
    files: dict[str, bytes] = {}
    directories: set[str] = set()
    stack = [root]
    while stack:
        directory = stack.pop()
        try:
            entries = tuple(os.scandir(directory))
        except OSError:
            raise _error("RELEASE_BUNDLE_READ_FAILED", "bundle_root") from None
        for entry in entries:
            path = Path(entry.path)
            relative = path.relative_to(root).as_posix()
            try:
                metadata = path.lstat()
            except OSError:
                raise _error("RELEASE_BUNDLE_READ_FAILED", relative) from None
            if stat.S_ISDIR(metadata.st_mode) and not stat.S_ISLNK(metadata.st_mode):
                directories.add(relative)
                stack.append(path)
            elif stat.S_ISREG(metadata.st_mode) and not stat.S_ISLNK(metadata.st_mode):
                if len(files) >= MAX_BUNDLE_FILE_COUNT:
                    raise _error("RELEASE_BUNDLE_INVENTORY_TOO_LARGE", "files")
                files[relative] = _read_regular(path, field=relative)
            else:
                raise _error("RELEASE_BUNDLE_FILE_TYPE_INVALID", relative)
    return files, directories


def validate_release_bundle(root: Path) -> ValidatedReleaseBundle:
    """Independently validate exact bundle bytes, tree shape, checksums, and safety."""

    if not isinstance(root, Path) or not root.is_absolute():
        raise _error("RELEASE_BUNDLE_ROOT_INVALID", "bundle_root")
    files, directories = _scan_bundle(root)
    if RELEASE_MANIFEST_PATH not in files or RELEASE_CHECKSUM_PATH not in files:
        raise _error("RELEASE_BUNDLE_FILE_SET_MISMATCH", "files")
    manifest = parse_release_manifest(files[RELEASE_MANIFEST_PATH])
    expected_component_files = _manifest_file_map(manifest)
    expected_files = set(expected_component_files) | {RELEASE_MANIFEST_PATH, RELEASE_CHECKSUM_PATH}
    if set(files) != expected_files:
        raise _error("RELEASE_BUNDLE_FILE_SET_MISMATCH", "files")
    if directories != _expected_directories(tuple(expected_component_files)):
        raise _error("RELEASE_BUNDLE_DIRECTORY_SET_MISMATCH", "directories")
    for path, record in expected_component_files.items():
        if _sha256_id(files[path]) != record.content_digest:
            raise _error("RELEASE_BUNDLE_COMPONENT_DIGEST_MISMATCH", path)
    if (
        manifest.audit.report_path not in files
        or _sha256_id(files[manifest.audit.report_path]) != manifest.audit.report_digest
    ):
        raise _error("RELEASE_BUNDLE_AUDIT_DIGEST_MISMATCH", "audit")
    for limitation in manifest.limitations:
        if (
            limitation.evidence_reference not in files
            or _sha256_id(files[limitation.evidence_reference]) != limitation.description_digest
        ):
            raise _error("RELEASE_BUNDLE_LIMITATION_DIGEST_MISMATCH", "limitations")
    checksums = _parse_checksums(files[RELEASE_CHECKSUM_PATH])
    covered = {item.relative_path: item.content_digest for item in checksums}
    expected_covered = {
        path: _sha256_id(content)
        for path, content in files.items()
        if path != RELEASE_CHECKSUM_PATH
    }
    if covered != expected_covered or files[RELEASE_CHECKSUM_PATH] != _checksum_bytes(
        {path: content for path, content in files.items() if path != RELEASE_CHECKSUM_PATH}
    ):
        raise _error("RELEASE_CHECKSUM_MISMATCH", RELEASE_CHECKSUM_PATH)
    classifications = {
        file.relative_path: component.classification
        for component in manifest.components
        for file in component.files
    }
    inventory = scrub_candidate_inventory(
        kind=InventoryKind.RELEASE_BUNDLE,
        files=tuple(
            CandidateInventoryFile(
                relative_path=path,
                content=files[path],
                classification=classifications.get(path, EvidenceClassification.SHAREABLE),
            )
            for path in sorted(files)
        ),
        evidence_reference=RELEASE_MANIFEST_PATH,
        code_source_id=manifest.source.code_source_id,
        dependency_lock_id=manifest.dependency_lock_ids[0],
        configuration_id=manifest.configuration_ids[0],
        fixture_id=manifest.fixture_ids[0],
        execution_environment_id="release-bundle-offline-reader-v1",
        command_id="validate-release-bundle-v1",
        duration_seconds=0.0,
    )
    file_inventory = tuple(
        BundleChecksum(relative_path=path, content_digest=_sha256_id(files[path]))
        for path in sorted(files)
    )
    bundle_id = canonical_sha256_id(
        {
            "checksums": [item.canonical_payload() for item in checksums],
            "contract_id": RELEASE_BUNDLE_CONTRACT_V1,
            "file_inventory": [item.canonical_payload() for item in file_inventory],
            "inventory_evidence_id": inventory.inventory_evidence_id,
            "release_manifest_id": manifest.release_manifest_id,
        }
    )
    binding = ReleaseCandidateBinding(
        bundle_id=bundle_id,
        manifest=manifest,
        scope_inventory=_scope_inventory(manifest),
        file_inventory=file_inventory,
    )
    return ValidatedReleaseBundle(
        manifest=manifest,
        checksums=checksums,
        inventory=inventory,
        bundle_id=bundle_id,
        candidate_binding=binding,
    )


def _inside(candidate: Path, parent: Path) -> bool:
    try:
        candidate.relative_to(parent)
    except ValueError:
        return False
    return True


def _write_new(path: Path, content: bytes) -> None:
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as target:
            target.write(content)
            target.flush()
            os.fsync(target.fileno())
    except OSError:
        raise _error("RELEASE_BUNDLE_CREATE_FAILED", path.name) from None


def _atomic_rename_no_replace(source: Path, destination: Path) -> None:
    """Use the supported platform's kernel-enforced exclusive atomic rename."""

    library = ctypes.CDLL(None, use_errno=True)
    source_bytes = os.fsencode(source)
    destination_bytes = os.fsencode(destination)
    try:
        if sys.platform == "darwin":
            rename = library.renamex_np
            rename.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
            rename.restype = ctypes.c_int
            result = rename(source_bytes, destination_bytes, 0x00000004)
        elif sys.platform.startswith("linux"):
            rename = library.renameat2
            rename.argtypes = (
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_uint,
            )
            rename.restype = ctypes.c_int
            result = rename(-100, source_bytes, -100, destination_bytes, 0x00000001)
        else:
            raise _error("RELEASE_BUNDLE_ATOMIC_CREATE_UNSUPPORTED", "platform")
    except AttributeError:
        raise _error("RELEASE_BUNDLE_ATOMIC_CREATE_UNSUPPORTED", "platform") from None
    if result != 0:
        error_number = ctypes.get_errno()
        if error_number in {errno.EEXIST, errno.ENOTEMPTY}:
            raise _error("RELEASE_BUNDLE_DESTINATION_EXISTS", "destination")
        raise _error("RELEASE_BUNDLE_FINALIZE_FAILED", "destination")


def assemble_release_bundle(
    *,
    source_checkout: Path,
    staging_parent: Path,
    destination: Path,
    manifest: ReleaseManifest,
    payloads: Sequence[BundlePayload],
) -> ValidatedReleaseBundle:
    """Create, validate, and atomically finalize a never-overwritten bundle."""

    if type(manifest) is not ReleaseManifest or not isinstance(payloads, Sequence):
        raise _error("RELEASE_BUNDLE_INPUT_INVALID", "inputs")
    try:
        source = source_checkout.resolve(strict=True)
        staging_base = staging_parent.resolve(strict=True)
        destination_parent = destination.parent.resolve(strict=True)
    except OSError:
        raise _error("RELEASE_BUNDLE_LOCATION_INVALID", "location") from None
    destination_resolved = destination_parent / destination.name
    if (
        not source.is_dir()
        or not staging_base.is_dir()
        or not destination.is_absolute()
        or not destination.name
        or _inside(staging_base, source)
        or _inside(destination_resolved, source)
        or staging_base == source
        or destination_resolved == source
        or staging_base.stat().st_dev != destination_parent.stat().st_dev
    ):
        raise _error("RELEASE_BUNDLE_SOURCE_CYCLE", "location")
    if destination.exists() or destination.is_symlink():
        raise _error("RELEASE_BUNDLE_DESTINATION_EXISTS", "destination")
    checked = tuple(payloads)
    if not checked or any(type(item) is not BundlePayload for item in checked):
        raise _error("RELEASE_BUNDLE_INPUT_INVALID", "payloads")
    paths = tuple(item.relative_path for item in checked)
    if paths != tuple(sorted(set(paths))) or len(paths) > MAX_BUNDLE_FILE_COUNT:
        raise _error("RELEASE_BUNDLE_PAYLOAD_SET_INVALID", "payloads")
    expected = _manifest_file_map(manifest)
    if set(paths) != set(expected):
        raise _error("RELEASE_BUNDLE_FILE_SET_MISMATCH", "payloads")
    for payload in checked:
        if _sha256_id(payload.content) != expected[
            payload.relative_path
        ].content_digest or payload.classification is not next(
            component.classification
            for component in manifest.components
            if payload.relative_path in {item.relative_path for item in component.files}
        ):
            raise _error("RELEASE_BUNDLE_PAYLOAD_MISMATCH", payload.relative_path)
    lock_path = destination_parent / f".{destination.name}.release-bundle.lock"
    lock_descriptor: int | None = None
    stage: Path | None = None
    try:
        lock_descriptor = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        if destination.exists() or destination.is_symlink():
            raise _error("RELEASE_BUNDLE_DESTINATION_EXISTS", "destination")
        stage = Path(tempfile.mkdtemp(prefix=f".{destination.name}.stage-", dir=staging_base))
        for directory in sorted(_expected_directories(paths)):
            (stage / directory).mkdir(exist_ok=False)
        content_by_path = {item.relative_path: item.content for item in checked}
        for path in sorted(content_by_path):
            _write_new(stage / PurePosixPath(path), content_by_path[path])
        manifest_bytes = manifest.canonical_bytes()
        _write_new(stage / RELEASE_MANIFEST_PATH, manifest_bytes)
        content_by_path[RELEASE_MANIFEST_PATH] = manifest_bytes
        _write_new(stage / RELEASE_CHECKSUM_PATH, _checksum_bytes(content_by_path))
        validated = validate_release_bundle(stage.resolve())
        if destination.exists() or destination.is_symlink():
            raise _error("RELEASE_BUNDLE_DESTINATION_EXISTS", "destination")
        _atomic_rename_no_replace(stage, destination)
        stage = None
        final = validate_release_bundle(destination.resolve())
        if final.bundle_id != validated.bundle_id:
            raise _error("RELEASE_BUNDLE_FINALIZE_MUTATED", "destination")
        return final
    except ReleaseBundleError:
        raise
    except OSError:
        raise _error("RELEASE_BUNDLE_FINALIZE_FAILED", "destination") from None
    finally:
        if stage is not None and stage.exists():
            shutil.rmtree(stage)
        if lock_descriptor is not None:
            os.close(lock_descriptor)
            with suppress(OSError):
                lock_path.unlink()


class ReleaseReadinessBlocker(StrEnum):
    """Closed, ordered reasons a preflight cannot claim Release 1 eligibility."""

    PACKAGE_VERSION_MISMATCH = "PACKAGE_VERSION_MISMATCH"
    SOURCE_COMMIT_MISSING = "SOURCE_COMMIT_MISSING"
    CHECKOUT_COMMIT_MISMATCH = "CHECKOUT_COMMIT_MISMATCH"
    EXACT_TAG_MISSING = "EXACT_TAG_MISSING"
    TAG_RESOLUTION_MISMATCH = "TAG_RESOLUTION_MISMATCH"
    WORKTREE_DIRTY = "WORKTREE_DIRTY"
    LOCK_EVIDENCE_MISSING = "LOCK_EVIDENCE_MISSING"
    DISTRIBUTION_EVIDENCE_MISSING = "DISTRIBUTION_EVIDENCE_MISSING"
    COMPONENT_EVIDENCE_MISSING = "COMPONENT_EVIDENCE_MISSING"
    MATRIX_EVIDENCE_MISSING = "MATRIX_EVIDENCE_MISSING"
    PROVIDER_EVIDENCE_MISSING = "PROVIDER_EVIDENCE_MISSING"
    LEGAL_EVIDENCE_MISSING = "LEGAL_EVIDENCE_MISSING"
    INDEPENDENT_AUDIT_MISSING = "INDEPENDENT_AUDIT_MISSING"
    LIMITATION_DISPOSITION_MISSING = "LIMITATION_DISPOSITION_MISSING"
    PUBLICATION_EVIDENCE_MISSING = "PUBLICATION_EVIDENCE_MISSING"
    BUNDLE_MANIFEST_INELIGIBLE = "BUNDLE_MANIFEST_INELIGIBLE"
    BUNDLE_SOURCE_MISMATCH = "BUNDLE_SOURCE_MISMATCH"


class ReleaseReadinessGate(StrEnum):
    """Exact evidence inventory required by the Release 1 preflight."""

    LOCK = "LOCK"
    DISTRIBUTION = "DISTRIBUTION"
    COMPONENTS = "COMPONENTS"
    SUPPORTED_MATRIX = "SUPPORTED_MATRIX"
    PROVIDER = "PROVIDER"
    LEGAL = "LEGAL"
    INDEPENDENT_AUDIT = "INDEPENDENT_AUDIT"
    LIMITATIONS = "LIMITATIONS"
    PUBLICATION = "PUBLICATION"


class GateEvidenceOrigin(StrEnum):
    """Origin declared by the parsed gate artifact, never by its readiness index."""

    RETAINED_EXECUTED_EVIDENCE = "RETAINED_EXECUTED_EVIDENCE"
    SYNTHETIC_TEST_FIXTURE = "SYNTHETIC_TEST_FIXTURE"


class GateAuthorityDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    UNRESOLVED = "UNRESOLVED"


class GateAuthorityOrigin(StrEnum):
    AUTHORIZED_EXTERNAL_RECORD = "AUTHORIZED_EXTERNAL_RECORD"
    SYNTHETIC_TEST_FIXTURE = "SYNTHETIC_TEST_FIXTURE"


class GateAuthorityScope(StrEnum):
    LIVE_PROVIDER_RELEASE_USE = "LIVE_PROVIDER_RELEASE_USE"
    RELEASE_1_LEGAL_APPROVAL = "RELEASE_1_LEGAL_APPROVAL"
    RELEASE_1_PUBLICATION = "RELEASE_1_PUBLICATION"


_AUTHORITY_GATES: Final = {
    ReleaseReadinessGate.PROVIDER,
    ReleaseReadinessGate.LEGAL,
    ReleaseReadinessGate.PUBLICATION,
}
_GATE_COMPONENT: Final[Mapping[ReleaseReadinessGate, str]] = {
    ReleaseReadinessGate.LOCK: "source-and-lock",
    ReleaseReadinessGate.DISTRIBUTION: "distributions",
    ReleaseReadinessGate.COMPONENTS: "quality-gates",
    ReleaseReadinessGate.SUPPORTED_MATRIX: "quality-gates",
    ReleaseReadinessGate.PROVIDER: "provider-and-licensing",
    ReleaseReadinessGate.LEGAL: "provider-and-licensing",
    ReleaseReadinessGate.INDEPENDENT_AUDIT: "audit",
    ReleaseReadinessGate.LIMITATIONS: "limitations",
    ReleaseReadinessGate.PUBLICATION: "distributions",
}
_GATE_BLOCKER: Final[Mapping[ReleaseReadinessGate, ReleaseReadinessBlocker]] = {
    ReleaseReadinessGate.LOCK: ReleaseReadinessBlocker.LOCK_EVIDENCE_MISSING,
    ReleaseReadinessGate.DISTRIBUTION: ReleaseReadinessBlocker.DISTRIBUTION_EVIDENCE_MISSING,
    ReleaseReadinessGate.COMPONENTS: ReleaseReadinessBlocker.COMPONENT_EVIDENCE_MISSING,
    ReleaseReadinessGate.SUPPORTED_MATRIX: ReleaseReadinessBlocker.MATRIX_EVIDENCE_MISSING,
    ReleaseReadinessGate.PROVIDER: ReleaseReadinessBlocker.PROVIDER_EVIDENCE_MISSING,
    ReleaseReadinessGate.LEGAL: ReleaseReadinessBlocker.LEGAL_EVIDENCE_MISSING,
    ReleaseReadinessGate.INDEPENDENT_AUDIT: ReleaseReadinessBlocker.INDEPENDENT_AUDIT_MISSING,
    ReleaseReadinessGate.LIMITATIONS: ReleaseReadinessBlocker.LIMITATION_DISPOSITION_MISSING,
    ReleaseReadinessGate.PUBLICATION: ReleaseReadinessBlocker.PUBLICATION_EVIDENCE_MISSING,
}
_GATE_ARTIFACT_PATH: Final[Mapping[ReleaseReadinessGate, str]] = {
    ReleaseReadinessGate.LOCK: "source-and-lock/lock-gate.v1.json",
    ReleaseReadinessGate.DISTRIBUTION: "distributions/distribution-gate.v1.json",
    ReleaseReadinessGate.COMPONENTS: "quality-gates/components-gate.v1.json",
    ReleaseReadinessGate.SUPPORTED_MATRIX: "quality-gates/supported-matrix-gate.v1.json",
    ReleaseReadinessGate.PROVIDER: "provider-and-licensing/provider-gate.v1.json",
    ReleaseReadinessGate.LEGAL: "provider-and-licensing/legal-gate.v1.json",
    ReleaseReadinessGate.INDEPENDENT_AUDIT: "audit/independent-audit-gate.v1.json",
    ReleaseReadinessGate.LIMITATIONS: "limitations/limitations-gate.v1.json",
    ReleaseReadinessGate.PUBLICATION: "distributions/publication-gate.v1.json",
}
_GATE_AUTHORITY_PATH: Final[Mapping[ReleaseReadinessGate, str]] = {
    ReleaseReadinessGate.PROVIDER: "provider-and-licensing/provider-authority.v1.json",
    ReleaseReadinessGate.LEGAL: "provider-and-licensing/legal-authority.v1.json",
    ReleaseReadinessGate.PUBLICATION: "distributions/publication-authority.v1.json",
}
_GATE_AUTHORITY_SCOPE: Final[Mapping[ReleaseReadinessGate, GateAuthorityScope]] = {
    ReleaseReadinessGate.PROVIDER: GateAuthorityScope.LIVE_PROVIDER_RELEASE_USE,
    ReleaseReadinessGate.LEGAL: GateAuthorityScope.RELEASE_1_LEGAL_APPROVAL,
    ReleaseReadinessGate.PUBLICATION: GateAuthorityScope.RELEASE_1_PUBLICATION,
}
SUPPORTED_RELEASE_MATRIX_CELLS: Final = (
    "cpython-3.11-darwin-arm64",
    "cpython-3.11-linux-x86_64",
    "cpython-3.12-darwin-arm64",
    "cpython-3.12-linux-x86_64",
    "cpython-3.13-darwin-arm64",
    "cpython-3.13-linux-x86_64",
    "cpython-3.14-darwin-arm64",
    "cpython-3.14-linux-x86_64",
    "node-browser-linux-x86_64",
)
_REQUIRED_GATE_CHECKS: Final[Mapping[ReleaseReadinessGate, tuple[str, ...]]] = {
    ReleaseReadinessGate.LOCK: ("LOCK_CONSISTENCY", "FROZEN_INSTALL"),
    ReleaseReadinessGate.DISTRIBUTION: (
        "WHEEL_PRESENT",
        "SDIST_PRESENT",
        "BUILD_PAIR_BYTE_REPRODUCIBLE",
        "CLEAN_INSTALL",
    ),
    ReleaseReadinessGate.COMPONENTS: (
        "MILESTONE_ITEMS_COMPLETE",
        "FULL_SUITE",
        "SCHEMA_VALIDATION",
        "SECURITY_SCRUB",
        "FRONTEND",
        "STATISTICAL_EVIDENCE",
        "SECURITY_QUALIFICATION",
        "PERFORMANCE_CAMPAIGN",
        "WALK_FORWARD_EVIDENCE",
        "REFERENCE_REPORT",
    ),
    ReleaseReadinessGate.SUPPORTED_MATRIX: SUPPORTED_RELEASE_MATRIX_CELLS,
    ReleaseReadinessGate.PROVIDER: (
        "PROVIDER_CONTRACT",
        "CREDENTIAL_CUSTODY",
        "LIVE_PROVIDER",
    ),
    ReleaseReadinessGate.LEGAL: (
        "LICENSE_INVENTORY",
        "ATTRIBUTION",
        "LEGAL_REVIEW",
    ),
    ReleaseReadinessGate.INDEPENDENT_AUDIT: ("AUDIT_PACKAGE", "AUDIT_REPORT"),
    ReleaseReadinessGate.LIMITATIONS: ("LIMITATION_REVIEW",),
    ReleaseReadinessGate.PUBLICATION: (
        "TAG_PUBLICATION",
        "WHEEL_PUBLICATION",
        "SDIST_PUBLICATION",
    ),
}
_CONTROL_PATHS: Final = frozenset(
    {
        RELEASE_READINESS_EVIDENCE_PATH,
        *_GATE_ARTIFACT_PATH.values(),
        *_GATE_AUTHORITY_PATH.values(),
    }
)


def _readiness_identifier(value: object, *, field: str) -> str:
    if type(value) is not str or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,299}", value) is None:
        raise _error("RELEASE_PREFLIGHT_EVIDENCE_INVALID", field)
    return value


def _readiness_digest(value: object, *, field: str) -> str:
    if type(value) is not str or re.fullmatch(r"sha256-[0-9a-f]{64}", value) is None:
        raise _error("RELEASE_PREFLIGHT_EVIDENCE_INVALID", field)
    return value


@dataclass(frozen=True, slots=True, init=False)
class GateObservation:
    """One closed check pointer; semantic truth comes from the referenced bytes."""

    code: str
    evidence_reference: str
    evidence_digest: str

    def __init__(
        self,
        *,
        code: object,
        evidence_reference: object,
        evidence_digest: object,
    ) -> None:
        object.__setattr__(self, "code", _readiness_identifier(code, field="code"))
        object.__setattr__(self, "evidence_reference", _safe_component_path(evidence_reference))
        object.__setattr__(
            self, "evidence_digest", _readiness_digest(evidence_digest, field="evidence_digest")
        )

    def canonical_payload(self) -> dict[str, str]:
        return {
            "code": self.code,
            "evidence_digest": self.evidence_digest,
            "evidence_reference": self.evidence_reference,
        }


@dataclass(frozen=True, slots=True, init=False)
class GateLimitationObservation:
    limitation_id: str
    disposition: LimitationDisposition
    release_blocking: bool
    evidence_reference: str
    evidence_digest: str

    def __init__(
        self,
        *,
        limitation_id: object,
        disposition: object,
        release_blocking: object,
        evidence_reference: object,
        evidence_digest: object,
    ) -> None:
        if type(disposition) is not LimitationDisposition or type(release_blocking) is not bool:
            raise _error("RELEASE_GATE_LIMITATION_INVALID", "limitation")
        object.__setattr__(
            self, "limitation_id", _readiness_digest(limitation_id, field="limitation_id")
        )
        object.__setattr__(self, "disposition", disposition)
        object.__setattr__(self, "release_blocking", release_blocking)
        object.__setattr__(self, "evidence_reference", _safe_component_path(evidence_reference))
        object.__setattr__(
            self, "evidence_digest", _readiness_digest(evidence_digest, field="evidence_digest")
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "disposition": self.disposition.value,
            "evidence_digest": self.evidence_digest,
            "evidence_reference": self.evidence_reference,
            "limitation_id": self.limitation_id,
            "release_blocking": self.release_blocking,
        }


@dataclass(frozen=True, slots=True)
class _ParsedGateObservations:
    payload: dict[str, object]
    checks: tuple[GateObservation, ...]
    limitations: tuple[GateLimitationObservation, ...]
    recommendation: AuditRecommendation | None
    critical_finding_count: int | None
    high_finding_count: int | None
    release_tag: str | None

    @property
    def referenced_files(self) -> tuple[BundleChecksum, ...]:
        rows = (
            *((item.evidence_reference, item.evidence_digest) for item in self.checks),
            *((item.evidence_reference, item.evidence_digest) for item in self.limitations),
        )
        unique = {path: digest for path, digest in rows}
        if len(unique) != len(rows):
            raise _error("RELEASE_GATE_OBSERVATION_INVALID", "evidence_reference")
        return tuple(
            BundleChecksum(relative_path=path, content_digest=digest)
            for path, digest in sorted(unique.items())
        )


def _gate_mapping(value: object, fields: set[str], *, field: str) -> dict[str, object]:
    if type(value) is not dict or set(cast(dict[object, object], value)) != fields:
        raise _error("RELEASE_GATE_ARTIFACT_INVALID", field)
    if any(type(key) is not str for key in cast(dict[object, object], value)):
        raise _error("RELEASE_GATE_ARTIFACT_INVALID", field)
    return cast(dict[str, object], value)


def _gate_sequence(value: object, *, field: str) -> tuple[object, ...]:
    if type(value) is not list:
        raise _error("RELEASE_GATE_ARTIFACT_INVALID", field)
    return tuple(cast(list[object], value))


def _readiness_identifiers(value: object, *, field: str) -> tuple[str, ...]:
    if type(value) not in {tuple, list}:
        raise _error("RELEASE_GATE_ARTIFACT_INVALID", field)
    result = tuple(
        _readiness_identifier(item, field=field) for item in cast(Sequence[object], value)
    )
    if not result or result != tuple(sorted(set(result))):
        raise _error("RELEASE_GATE_ARTIFACT_INVALID", field)
    return result


_CHECK_FACT_FIELDS: Final[Mapping[str, frozenset[str]]] = {
    "LOCK_CONSISTENCY": frozenset(
        {
            "dependency_lock_ids",
            "build_lock_ids",
            "resolved_dependency_count",
            "lock_drift_count",
        }
    ),
    "FROZEN_INSTALL": frozenset(
        {
            "installed_distribution_count",
            "unresolved_requirement_count",
            "lock_mutation_count",
        }
    ),
    "WHEEL_PRESENT": frozenset({"distribution_kind", "filename", "content_digest", "byte_length"}),
    "SDIST_PRESENT": frozenset({"distribution_kind", "filename", "content_digest", "byte_length"}),
    "BUILD_PAIR_BYTE_REPRODUCIBLE": frozenset(
        {
            "build_count",
            "wheel_digest_a",
            "wheel_digest_b",
            "sdist_digest_a",
            "sdist_digest_b",
        }
    ),
    "CLEAN_INSTALL": frozenset(
        {
            "installed_version",
            "expected_version",
            "import_count",
            "unresolved_requirement_count",
        }
    ),
    "MILESTONE_ITEMS_COMPLETE": frozenset(
        {"required_item_count", "completed_item_count", "incomplete_item_ids"}
    ),
    "FULL_SUITE": frozenset(
        {
            "collected_count",
            "passed_count",
            "skipped_count",
            "failed_count",
            "error_count",
            "exit_code",
        }
    ),
    "SCHEMA_VALIDATION": frozenset(
        {
            "schema_catalog_count",
            "validated_schema_count",
            "invalid_schema_count",
            "missing_schema_count",
        }
    ),
    "SECURITY_SCRUB": frozenset({"scanned_file_count", "finding_count", "scanner_contract"}),
    "FRONTEND": frozenset(
        {
            "typecheck_exit_code",
            "unit_failed_count",
            "build_exit_code",
            "browser_engine_count",
            "accessibility_violation_count",
        }
    ),
    "STATISTICAL_EVIDENCE": frozenset(
        {
            "content_digest",
            "statistical_evidence_id",
            "reference_case_count",
            "worker_execution_count",
        }
    ),
    "SECURITY_QUALIFICATION": frozenset(
        {
            "content_digest",
            "security_qualification_id",
            "provider_control_count",
            "loopback_control_count",
            "network_phase_count",
            "browser_engine_count",
            "browser_control_count",
            "inventory_scrub_count",
        }
    ),
    "PERFORMANCE_CAMPAIGN": frozenset(
        {"content_digest", "campaign_id", "measurement_count", "workflow_pair_count"}
    ),
    "WALK_FORWARD_EVIDENCE": frozenset(
        {
            "content_digest",
            "reference_evidence_id",
            "origin_count",
            "schedule_row_count",
            "forecast_package_count",
            "realization_package_count",
            "included_observation_count",
            "complete_ten_session_origin_count",
            "short_segment_exclusion_count",
            "package_record_count",
            "promotion_state_count",
        }
    ),
    "REFERENCE_REPORT": frozenset(
        {
            "content_digest",
            "report_html_digest",
            "report_context_digest",
            "report_reconciliation_digest",
            "source_cell_count",
        }
    ),
    "PROVIDER_CONTRACT": frozenset({"control_count", "unresolved_control_count", "endpoint_count"}),
    "CREDENTIAL_CUSTODY": frozenset(
        {"secret_store_backend_count", "token_exposure_count", "raw_credential_value_count"}
    ),
    "LIVE_PROVIDER": frozenset(
        {
            "market_data_provider",
            "resolution_provider",
            "observed_request_count",
            "raw_credential_value_count",
        }
    ),
    "LICENSE_INVENTORY": frozenset({"package_count", "unknown_license_count"}),
    "ATTRIBUTION": frozenset({"required_attribution_count", "observed_attribution_count"}),
    "LEGAL_REVIEW": frozenset({"reviewed_obligation_count", "unresolved_obligation_count"}),
    "AUDIT_PACKAGE": frozenset(
        {"required_item_count", "retained_item_count", "missing_item_count"}
    ),
    "AUDIT_REPORT": frozenset({"recommendation", "critical_finding_count", "high_finding_count"}),
    "LIMITATION_REVIEW": frozenset(
        {
            "manifest_limitation_count",
            "dispositioned_count",
            "unresolved_count",
            "blocking_count",
        }
    ),
    "TAG_PUBLICATION": frozenset({"release_tag", "resolved_source_commit", "tag_object_digest"}),
    "WHEEL_PUBLICATION": frozenset({"repository_name", "published_version", "published_digest"}),
    "SDIST_PUBLICATION": frozenset({"repository_name", "published_version", "published_digest"}),
}
_MATRIX_PYTHON_FACT_FIELDS: Final = frozenset(
    {
        "cell_id",
        "python_version",
        "operating_system",
        "architecture",
        "quality_exit_code",
        "statistical_exit_code",
        "installed_wheel_digest",
    }
)
_MATRIX_NODE_FACT_FIELDS: Final = frozenset(
    {
        "cell_id",
        "node_version",
        "npm_version",
        "browser_engine_count",
        "frontend_exit_code",
        "installed_wheel_digest",
    }
)
_CHECK_INTEGER_FACTS: Final = frozenset(
    {
        "resolved_dependency_count",
        "lock_drift_count",
        "installed_distribution_count",
        "unresolved_requirement_count",
        "lock_mutation_count",
        "byte_length",
        "build_count",
        "import_count",
        "required_item_count",
        "completed_item_count",
        "collected_count",
        "passed_count",
        "skipped_count",
        "failed_count",
        "error_count",
        "exit_code",
        "schema_catalog_count",
        "validated_schema_count",
        "invalid_schema_count",
        "missing_schema_count",
        "scanned_file_count",
        "finding_count",
        "typecheck_exit_code",
        "unit_failed_count",
        "build_exit_code",
        "browser_engine_count",
        "accessibility_violation_count",
        "reference_case_count",
        "worker_execution_count",
        "provider_control_count",
        "loopback_control_count",
        "network_phase_count",
        "browser_control_count",
        "inventory_scrub_count",
        "origin_count",
        "schedule_row_count",
        "forecast_package_count",
        "realization_package_count",
        "included_observation_count",
        "complete_ten_session_origin_count",
        "short_segment_exclusion_count",
        "horizon_sessions",
        "promotion_state_count",
        "package_record_count",
        "measurement_count",
        "workflow_pair_count",
        "source_cell_count",
        "quality_exit_code",
        "statistical_exit_code",
        "frontend_exit_code",
        "control_count",
        "unresolved_control_count",
        "endpoint_count",
        "secret_store_backend_count",
        "token_exposure_count",
        "raw_credential_value_count",
        "observed_request_count",
        "package_count",
        "unknown_license_count",
        "required_attribution_count",
        "observed_attribution_count",
        "reviewed_obligation_count",
        "unresolved_obligation_count",
        "retained_item_count",
        "missing_item_count",
        "critical_finding_count",
        "high_finding_count",
        "manifest_limitation_count",
        "dispositioned_count",
        "unresolved_count",
        "blocking_count",
    }
)
_CHECK_DIGEST_FACTS: Final = frozenset(
    {
        "content_digest",
        "wheel_digest_a",
        "wheel_digest_b",
        "sdist_digest_a",
        "sdist_digest_b",
        "installed_wheel_digest",
        "tag_object_digest",
        "published_digest",
        "statistical_evidence_id",
        "terminal_evidence_digest",
        "campaign_id",
        "security_qualification_id",
        "reference_evidence_id",
        "report_html_digest",
        "report_context_digest",
        "report_reconciliation_digest",
    }
)
_CHECK_IDENTIFIER_LIST_FACTS: Final = frozenset(
    {"dependency_lock_ids", "build_lock_ids", "incomplete_item_ids"}
)


def _check_code(value: object) -> str:
    code = _readiness_identifier(value, field="check_code")
    known = set(_CHECK_FACT_FIELDS) | set(SUPPORTED_RELEASE_MATRIX_CELLS)
    if code not in known:
        raise _error("RELEASE_GATE_CHECK_INVALID", "check_code")
    return code


def _check_mapping(
    value: object, fields: frozenset[str] | set[str], *, field: str
) -> dict[str, object]:
    if type(value) is not dict or set(cast(dict[object, object], value)) != set(fields):
        raise _error("RELEASE_GATE_CHECK_INVALID", field)
    if any(type(key) is not str for key in cast(dict[object, object], value)):
        raise _error("RELEASE_GATE_CHECK_INVALID", field)
    return cast(dict[str, object], value)


def _check_identifier_list(value: object, *, field: str, allow_empty: bool) -> list[str]:
    if type(value) is not list:
        raise _error("RELEASE_GATE_CHECK_INVALID", field)
    values = [_readiness_identifier(item, field=field) for item in cast(list[object], value)]
    if (not allow_empty and not values) or values != sorted(set(values)):
        raise _error("RELEASE_GATE_CHECK_INVALID", field)
    return values


def _check_text(value: object, *, field: str) -> str:
    if (
        type(value) is not str
        or not value
        or len(value) > 300
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
    ):
        raise _error("RELEASE_GATE_CHECK_INVALID", field)
    return value


def _parse_check_facts(code: str, value: object) -> dict[str, object]:
    fields = (
        _MATRIX_NODE_FACT_FIELDS
        if code == "node-browser-linux-x86_64"
        else _MATRIX_PYTHON_FACT_FIELDS
        if code in SUPPORTED_RELEASE_MATRIX_CELLS
        else _CHECK_FACT_FIELDS[code]
    )
    facts = _check_mapping(value, fields, field="facts")
    normalized: dict[str, object] = {}
    for field in sorted(fields):
        item = facts[field]
        if field in _CHECK_INTEGER_FACTS:
            if type(item) is not int or item < 0:
                raise _error("RELEASE_GATE_CHECK_INVALID", field)
            normalized[field] = item
        elif field in _CHECK_DIGEST_FACTS:
            normalized[field] = _readiness_digest(item, field=field)
        elif field in _CHECK_IDENTIFIER_LIST_FACTS:
            normalized[field] = _check_identifier_list(
                item, field=field, allow_empty=field == "incomplete_item_ids"
            )
        else:
            normalized[field] = _check_text(item, field=field)
    if code in {"WHEEL_PRESENT", "SDIST_PRESENT"} and normalized["distribution_kind"] not in {
        "WHEEL",
        "SDIST",
    }:
        raise _error("RELEASE_GATE_CHECK_INVALID", "distribution_kind")
    if code == "AUDIT_REPORT" and normalized["recommendation"] not in {
        AuditRecommendation.PASS.value,
        AuditRecommendation.PASS_WITH_LIMITATIONS.value,
        AuditRecommendation.FAIL.value,
    }:
        raise _error("RELEASE_GATE_CHECK_INVALID", "recommendation")
    return normalized


@dataclass(frozen=True, slots=True, init=False)
class ReleaseGateCheckEvidence:
    """Canonical concrete facts for one check and their exact bundled subjects."""

    check_code: str
    subjects: tuple[BundleChecksum, ...]
    facts: dict[str, object]
    check_evidence_id: str

    def __init__(self, *, check_code: object, subjects: object, facts: object) -> None:
        code = _check_code(check_code)
        if type(subjects) not in {tuple, list}:
            raise _error("RELEASE_GATE_CHECK_INVALID", "subjects")
        values = tuple(cast(Sequence[object], subjects))
        if any(type(item) is not BundleChecksum for item in values):
            raise _error("RELEASE_GATE_CHECK_INVALID", "subjects")
        typed = cast(tuple[BundleChecksum, ...], values)
        if tuple(item.relative_path for item in typed) != tuple(
            sorted({item.relative_path for item in typed})
        ):
            raise _error("RELEASE_GATE_CHECK_INVALID", "subjects")
        object.__setattr__(self, "check_code", code)
        object.__setattr__(self, "subjects", typed)
        object.__setattr__(self, "facts", _parse_check_facts(code, facts))
        object.__setattr__(self, "check_evidence_id", canonical_sha256_id(self.identity_payload()))

    def identity_payload(self) -> dict[str, object]:
        return {
            "check_code": self.check_code,
            "contract_id": RELEASE_GATE_CHECK_EVIDENCE_CONTRACT_V1,
            "facts": self.facts,
            "subjects": [item.canonical_payload() for item in self.subjects],
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"check_evidence_id": self.check_evidence_id, **self.identity_payload()}

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())

    def validate(self) -> None:
        if _parse_check_facts(
            self.check_code, self.facts
        ) != self.facts or self.check_evidence_id != canonical_sha256_id(self.identity_payload()):
            raise _error("RELEASE_GATE_CHECK_IDENTITY_INVALID", "check_evidence_id")


_GATE_CHECK_FIELDS: Final = {
    "check_evidence_id",
    "contract_id",
    "check_code",
    "subjects",
    "facts",
}


def parse_release_gate_check_evidence(content: bytes) -> ReleaseGateCheckEvidence:
    decoded = _strict_json(content, field="gate_check_evidence")
    row = _check_mapping(decoded, _GATE_CHECK_FIELDS, field="gate_check_evidence")
    if (
        canonical_json_bytes(row) != content
        or row["contract_id"] != RELEASE_GATE_CHECK_EVIDENCE_CONTRACT_V1
    ):
        raise _error("RELEASE_GATE_CHECK_NOT_CANONICAL", "gate_check_evidence")
    subjects: list[BundleChecksum] = []
    if type(row["subjects"]) is not list:
        raise _error("RELEASE_GATE_CHECK_INVALID", "subjects")
    for item in cast(list[object], row["subjects"]):
        subject = _check_mapping(item, {"relative_path", "content_digest"}, field="subject")
        subjects.append(
            BundleChecksum(
                relative_path=_safe_component_path(subject["relative_path"]),
                content_digest=_readiness_digest(subject["content_digest"], field="content_digest"),
            )
        )
    evidence = ReleaseGateCheckEvidence(
        check_code=row["check_code"], subjects=tuple(subjects), facts=row["facts"]
    )
    if row != evidence.canonical_payload():
        raise _error("RELEASE_GATE_CHECK_IDENTITY_INVALID", "check_evidence_id")
    return evidence


def _parse_gate_observations(gate: ReleaseReadinessGate, value: object) -> _ParsedGateObservations:
    fields = {"checks"}
    if gate is ReleaseReadinessGate.INDEPENDENT_AUDIT:
        fields |= {"recommendation", "critical_finding_count", "high_finding_count"}
    elif gate is ReleaseReadinessGate.LIMITATIONS:
        fields |= {"limitations"}
    elif gate is ReleaseReadinessGate.PUBLICATION:
        fields |= {"release_tag"}
    row = _gate_mapping(value, fields, field="observations")
    checks: list[GateObservation] = []
    for item in _gate_sequence(row["checks"], field="checks"):
        check = _gate_mapping(
            item,
            {"code", "evidence_reference", "evidence_digest"},
            field="check",
        )
        checks.append(
            GateObservation(
                code=check["code"],
                evidence_reference=check["evidence_reference"],
                evidence_digest=check["evidence_digest"],
            )
        )
    typed_checks = tuple(checks)
    if tuple(item.code for item in typed_checks) != _REQUIRED_GATE_CHECKS[gate]:
        raise _error("RELEASE_GATE_OBSERVATION_INCOMPLETE", gate.value)
    recommendation: AuditRecommendation | None = None
    critical: int | None = None
    high: int | None = None
    limitations: tuple[GateLimitationObservation, ...] = ()
    release_tag: str | None = None
    if gate is ReleaseReadinessGate.INDEPENDENT_AUDIT:
        recommendation = cast(
            AuditRecommendation,
            _enum(AuditRecommendation, row["recommendation"], field="recommendation"),
        )
        critical = row["critical_finding_count"]  # type: ignore[assignment]
        high = row["high_finding_count"]  # type: ignore[assignment]
        if type(critical) is not int or type(high) is not int or critical < 0 or high < 0:
            raise _error("RELEASE_GATE_AUDIT_INVALID", "finding_count")
    elif gate is ReleaseReadinessGate.LIMITATIONS:
        limitation_rows: list[GateLimitationObservation] = []
        for item in _gate_sequence(row["limitations"], field="limitations"):
            limitation = _gate_mapping(
                item,
                {
                    "limitation_id",
                    "disposition",
                    "release_blocking",
                    "evidence_reference",
                    "evidence_digest",
                },
                field="limitation",
            )
            limitation_rows.append(
                GateLimitationObservation(
                    limitation_id=limitation["limitation_id"],
                    disposition=_enum(
                        LimitationDisposition, limitation["disposition"], field="disposition"
                    ),
                    release_blocking=limitation["release_blocking"],
                    evidence_reference=limitation["evidence_reference"],
                    evidence_digest=limitation["evidence_digest"],
                )
            )
        limitations = tuple(limitation_rows)
        if tuple(item.limitation_id for item in limitations) != tuple(
            sorted({item.limitation_id for item in limitations})
        ):
            raise _error("RELEASE_GATE_LIMITATION_INVALID", "limitations")
    elif gate is ReleaseReadinessGate.PUBLICATION:
        if type(row["release_tag"]) is not str or _RC_TAG.fullmatch(row["release_tag"]) is None:
            raise _error("RELEASE_GATE_PUBLICATION_INVALID", "release_tag")
        release_tag = row["release_tag"]
    return _ParsedGateObservations(
        payload={
            "checks": [item.canonical_payload() for item in typed_checks],
            **(
                {
                    "recommendation": recommendation.value,
                    "critical_finding_count": critical,
                    "high_finding_count": high,
                }
                if recommendation is not None
                else {}
            ),
            **(
                {"limitations": [item.canonical_payload() for item in limitations]}
                if gate is ReleaseReadinessGate.LIMITATIONS
                else {}
            ),
            **({"release_tag": release_tag} if release_tag is not None else {}),
        },
        checks=typed_checks,
        limitations=limitations,
        recommendation=recommendation,
        critical_finding_count=critical,
        high_finding_count=high,
        release_tag=release_tag,
    )


@dataclass(frozen=True, slots=True, init=False)
class ReleaseGateArtifact:
    """Strict gate lineage and pointers; it cannot independently claim pass state."""

    gate: ReleaseReadinessGate
    candidate_scope_id: str
    source_commit: str
    code_source_id: str
    dependency_lock_ids: tuple[str, ...]
    build_lock_ids: tuple[str, ...]
    configuration_ids: tuple[str, ...]
    fixture_ids: tuple[str, ...]
    command: str
    execution_environment_id: str
    execution: EvidenceExecution
    origin: GateEvidenceOrigin
    classification: EvidenceClassification
    observations: dict[str, object]
    gate_artifact_id: str

    def __init__(
        self,
        *,
        gate: object,
        candidate_scope_id: object,
        source_commit: object,
        code_source_id: object,
        dependency_lock_ids: object,
        build_lock_ids: object,
        configuration_ids: object,
        fixture_ids: object,
        command: object,
        execution_environment_id: object,
        execution: object,
        origin: object,
        classification: object,
        observations: object,
    ) -> None:
        if (
            type(gate) is not ReleaseReadinessGate
            or type(execution) is not EvidenceExecution
            or type(origin) is not GateEvidenceOrigin
            or type(classification) is not EvidenceClassification
        ):
            raise _error("RELEASE_GATE_ARTIFACT_INVALID", "type")
        if type(source_commit) is not str or _COMMIT.fullmatch(source_commit) is None:
            raise _error("RELEASE_GATE_ARTIFACT_INVALID", "source_commit")
        if type(command) is not str or not command or len(command) > 2_000:
            raise _error("RELEASE_GATE_ARTIFACT_INVALID", "command")
        parsed = _parse_gate_observations(gate, observations)
        object.__setattr__(self, "gate", gate)
        object.__setattr__(
            self,
            "candidate_scope_id",
            _readiness_digest(candidate_scope_id, field="candidate_scope_id"),
        )
        object.__setattr__(self, "source_commit", source_commit)
        object.__setattr__(
            self, "code_source_id", _readiness_identifier(code_source_id, field="code_source_id")
        )
        for field, value in (
            ("dependency_lock_ids", dependency_lock_ids),
            ("build_lock_ids", build_lock_ids),
            ("configuration_ids", configuration_ids),
            ("fixture_ids", fixture_ids),
        ):
            object.__setattr__(self, field, _readiness_identifiers(value, field=field))
        object.__setattr__(self, "command", command)
        object.__setattr__(
            self,
            "execution_environment_id",
            _readiness_identifier(execution_environment_id, field="execution_environment_id"),
        )
        object.__setattr__(self, "execution", execution)
        object.__setattr__(self, "origin", origin)
        object.__setattr__(self, "classification", classification)
        object.__setattr__(self, "observations", parsed.payload)
        object.__setattr__(self, "gate_artifact_id", canonical_sha256_id(self.identity_payload()))

    @property
    def referenced_files(self) -> tuple[BundleChecksum, ...]:
        return _parse_gate_observations(self.gate, self.observations).referenced_files

    @property
    def audit_recommendation(self) -> AuditRecommendation | None:
        self.validate()
        return _parse_gate_observations(self.gate, self.observations).recommendation

    @property
    def critical_finding_count(self) -> int | None:
        self.validate()
        return _parse_gate_observations(self.gate, self.observations).critical_finding_count

    @property
    def high_finding_count(self) -> int | None:
        self.validate()
        return _parse_gate_observations(self.gate, self.observations).high_finding_count

    def identity_payload(self) -> dict[str, object]:
        return {
            "build_lock_ids": list(self.build_lock_ids),
            "candidate_scope_id": self.candidate_scope_id,
            "classification": self.classification.value,
            "code_source_id": self.code_source_id,
            "command": self.command,
            "configuration_ids": list(self.configuration_ids),
            "contract_id": RELEASE_GATE_ARTIFACT_CONTRACT_V1,
            "dependency_lock_ids": list(self.dependency_lock_ids),
            "execution": self.execution.value,
            "execution_environment_id": self.execution_environment_id,
            "fixture_ids": list(self.fixture_ids),
            "gate": self.gate.value,
            "observations": self.observations,
            "origin": self.origin.value,
            "source_commit": self.source_commit,
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"gate_artifact_id": self.gate_artifact_id, **self.identity_payload()}

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())

    def validate(self) -> None:
        parsed = _parse_gate_observations(self.gate, self.observations)
        if parsed.payload != self.observations or self.gate_artifact_id != canonical_sha256_id(
            self.identity_payload()
        ):
            raise _error("RELEASE_GATE_ARTIFACT_IDENTITY_INVALID", "gate_artifact_id")


_GATE_ARTIFACT_FIELDS: Final = {
    "gate_artifact_id",
    "contract_id",
    "gate",
    "candidate_scope_id",
    "source_commit",
    "code_source_id",
    "dependency_lock_ids",
    "build_lock_ids",
    "configuration_ids",
    "fixture_ids",
    "command",
    "execution_environment_id",
    "execution",
    "origin",
    "classification",
    "observations",
}


def parse_release_gate_artifact(content: bytes) -> ReleaseGateArtifact:
    decoded = _strict_json(content, field="gate_artifact")
    row = _gate_mapping(decoded, _GATE_ARTIFACT_FIELDS, field="gate_artifact")
    if (
        canonical_json_bytes(row) != content
        or row["contract_id"] != RELEASE_GATE_ARTIFACT_CONTRACT_V1
    ):
        raise _error("RELEASE_GATE_ARTIFACT_NOT_CANONICAL", "gate_artifact")
    artifact = ReleaseGateArtifact(
        gate=_enum(ReleaseReadinessGate, row["gate"], field="gate"),
        candidate_scope_id=row["candidate_scope_id"],
        source_commit=row["source_commit"],
        code_source_id=row["code_source_id"],
        dependency_lock_ids=_gate_sequence(row["dependency_lock_ids"], field="dependency_lock_ids"),
        build_lock_ids=_gate_sequence(row["build_lock_ids"], field="build_lock_ids"),
        configuration_ids=_gate_sequence(row["configuration_ids"], field="configuration_ids"),
        fixture_ids=_gate_sequence(row["fixture_ids"], field="fixture_ids"),
        command=row["command"],
        execution_environment_id=row["execution_environment_id"],
        execution=_enum(EvidenceExecution, row["execution"], field="execution"),
        origin=_enum(GateEvidenceOrigin, row["origin"], field="origin"),
        classification=_enum(EvidenceClassification, row["classification"], field="classification"),
        observations=row["observations"],
    )
    if row != artifact.canonical_payload():
        raise _error("RELEASE_GATE_ARTIFACT_IDENTITY_INVALID", "gate_artifact_id")
    return artifact


@dataclass(frozen=True, slots=True, init=False)
class ReleaseGateAuthority:
    """Closed, source-scoped authority decision for an external release gate."""

    gate: ReleaseReadinessGate
    scope: GateAuthorityScope
    decision: GateAuthorityDecision
    origin: GateAuthorityOrigin
    candidate_scope_id: str
    python_version: str
    release_tag: str
    source_commit: str
    code_source_ids: tuple[str, ...]
    dependency_lock_ids: tuple[str, ...]
    build_lock_ids: tuple[str, ...]
    configuration_ids: tuple[str, ...]
    fixture_ids: tuple[str, ...]
    authority_id: str

    def __init__(
        self,
        *,
        gate: object,
        scope: object,
        decision: object,
        origin: object,
        candidate_scope_id: object,
        python_version: object,
        release_tag: object,
        source_commit: object,
        code_source_ids: object,
        dependency_lock_ids: object,
        build_lock_ids: object,
        configuration_ids: object,
        fixture_ids: object,
    ) -> None:
        if (
            type(gate) is not ReleaseReadinessGate
            or gate not in _AUTHORITY_GATES
            or type(scope) is not GateAuthorityScope
            or scope is not _GATE_AUTHORITY_SCOPE[gate]
            or type(decision) is not GateAuthorityDecision
            or type(origin) is not GateAuthorityOrigin
        ):
            raise _error("RELEASE_GATE_AUTHORITY_INVALID", "authority")
        if (
            type(python_version) is not str
            or _RC_VERSION.fullmatch(python_version) is None
            or type(release_tag) is not str
            or _RC_TAG.fullmatch(release_tag) is None
            or type(source_commit) is not str
            or _COMMIT.fullmatch(source_commit) is None
        ):
            raise _error("RELEASE_GATE_AUTHORITY_INVALID", "source")
        object.__setattr__(self, "gate", gate)
        object.__setattr__(self, "scope", scope)
        object.__setattr__(self, "decision", decision)
        object.__setattr__(self, "origin", origin)
        object.__setattr__(
            self,
            "candidate_scope_id",
            _readiness_digest(candidate_scope_id, field="candidate_scope_id"),
        )
        object.__setattr__(self, "python_version", python_version)
        object.__setattr__(self, "release_tag", release_tag)
        object.__setattr__(self, "source_commit", source_commit)
        for field, value in (
            ("code_source_ids", code_source_ids),
            ("dependency_lock_ids", dependency_lock_ids),
            ("build_lock_ids", build_lock_ids),
            ("configuration_ids", configuration_ids),
            ("fixture_ids", fixture_ids),
        ):
            object.__setattr__(self, field, _readiness_identifiers(value, field=field))
        object.__setattr__(self, "authority_id", canonical_sha256_id(self.identity_payload()))

    @property
    def eligible(self) -> bool:
        """Remain fail-closed until an in-process authority verifier exists."""

        self.validate()
        return False

    def identity_payload(self) -> dict[str, object]:
        return {
            "build_lock_ids": list(self.build_lock_ids),
            "candidate_scope_id": self.candidate_scope_id,
            "code_source_ids": list(self.code_source_ids),
            "configuration_ids": list(self.configuration_ids),
            "contract_id": RELEASE_GATE_AUTHORITY_CONTRACT_V1,
            "decision": self.decision.value,
            "dependency_lock_ids": list(self.dependency_lock_ids),
            "fixture_ids": list(self.fixture_ids),
            "gate": self.gate.value,
            "origin": self.origin.value,
            "python_version": self.python_version,
            "release_tag": self.release_tag,
            "scope": self.scope.value,
            "source_commit": self.source_commit,
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"authority_id": self.authority_id, **self.identity_payload()}

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())

    def validate(self) -> None:
        if (
            self.gate not in _AUTHORITY_GATES
            or self.scope is not _GATE_AUTHORITY_SCOPE[self.gate]
            or self.authority_id != canonical_sha256_id(self.identity_payload())
        ):
            raise _error("RELEASE_GATE_AUTHORITY_IDENTITY_INVALID", "authority_id")


_GATE_AUTHORITY_FIELDS: Final = {
    "authority_id",
    "contract_id",
    "gate",
    "scope",
    "decision",
    "origin",
    "candidate_scope_id",
    "python_version",
    "release_tag",
    "source_commit",
    "code_source_ids",
    "dependency_lock_ids",
    "build_lock_ids",
    "configuration_ids",
    "fixture_ids",
}


def parse_release_gate_authority(content: bytes) -> ReleaseGateAuthority:
    decoded = _strict_json(content, field="gate_authority")
    row = _gate_mapping(decoded, _GATE_AUTHORITY_FIELDS, field="gate_authority")
    if (
        canonical_json_bytes(row) != content
        or row["contract_id"] != RELEASE_GATE_AUTHORITY_CONTRACT_V1
    ):
        raise _error("RELEASE_GATE_AUTHORITY_NOT_CANONICAL", "gate_authority")
    authority = ReleaseGateAuthority(
        gate=_enum(ReleaseReadinessGate, row["gate"], field="gate"),
        scope=_enum(GateAuthorityScope, row["scope"], field="scope"),
        decision=_enum(GateAuthorityDecision, row["decision"], field="decision"),
        origin=_enum(GateAuthorityOrigin, row["origin"], field="origin"),
        candidate_scope_id=row["candidate_scope_id"],
        python_version=row["python_version"],
        release_tag=row["release_tag"],
        source_commit=row["source_commit"],
        code_source_ids=_gate_sequence(row["code_source_ids"], field="code_source_ids"),
        dependency_lock_ids=_gate_sequence(row["dependency_lock_ids"], field="dependency_lock_ids"),
        build_lock_ids=_gate_sequence(row["build_lock_ids"], field="build_lock_ids"),
        configuration_ids=_gate_sequence(row["configuration_ids"], field="configuration_ids"),
        fixture_ids=_gate_sequence(row["fixture_ids"], field="fixture_ids"),
    )
    if row != authority.canonical_payload():
        raise _error("RELEASE_GATE_AUTHORITY_IDENTITY_INVALID", "authority_id")
    return authority


@dataclass(frozen=True, slots=True, init=False)
class RetainedGateEvidence:
    """A strict readiness index pointer; it carries no caller-selected pass state."""

    gate: ReleaseReadinessGate
    artifact_digest: str
    artifact_reference: str
    artifact_id: str
    authority_reference: str | None
    authority_digest: str | None
    gate_evidence_id: str

    def __init__(
        self,
        *,
        gate: object,
        artifact_reference: object,
        artifact_digest: object,
        artifact_id: object,
        authority_reference: object,
        authority_digest: object,
    ) -> None:
        if type(gate) is not ReleaseReadinessGate:
            raise _error("RELEASE_PREFLIGHT_EVIDENCE_INVALID", "gate")
        reference = _safe_component_path(artifact_reference)
        if reference != _GATE_ARTIFACT_PATH[gate]:
            raise _error("RELEASE_PREFLIGHT_EVIDENCE_INVALID", "artifact_reference")
        if gate in _AUTHORITY_GATES:
            if authority_reference != _GATE_AUTHORITY_PATH[gate]:
                raise _error("RELEASE_PREFLIGHT_AUTHORITY_INVALID", "authority_reference")
            authority = _readiness_digest(authority_digest, field="authority_digest")
        elif authority_reference is not None or authority_digest is not None:
            raise _error("RELEASE_PREFLIGHT_AUTHORITY_INVALID", "authority_reference")
        else:
            authority = None
        object.__setattr__(self, "gate", gate)
        object.__setattr__(self, "artifact_reference", reference)
        object.__setattr__(
            self, "artifact_digest", _readiness_digest(artifact_digest, field="artifact_digest")
        )
        object.__setattr__(self, "artifact_id", _readiness_digest(artifact_id, field="artifact_id"))
        object.__setattr__(self, "authority_reference", authority_reference)
        object.__setattr__(self, "authority_digest", authority)
        object.__setattr__(self, "gate_evidence_id", canonical_sha256_id(self.identity_payload()))

    def identity_payload(self) -> dict[str, object]:
        return {
            "artifact_digest": self.artifact_digest,
            "artifact_id": self.artifact_id,
            "artifact_reference": self.artifact_reference,
            "authority_digest": self.authority_digest,
            "authority_reference": self.authority_reference,
            "gate": self.gate.value,
        }

    def canonical_payload(self) -> dict[str, object]:
        return {"gate_evidence_id": self.gate_evidence_id, **self.identity_payload()}


@dataclass(frozen=True, slots=True, init=False)
class ReleaseReadinessEvidence:
    """Exact, immutable readiness-gate inventory; pass state is always derived."""

    records: tuple[RetainedGateEvidence, ...]
    readiness_evidence_id: str

    def __init__(self, records: object) -> None:
        if type(records) not in {tuple, list}:
            raise _error("RELEASE_PREFLIGHT_EVIDENCE_INVALID", "records")
        checked = tuple(cast(Sequence[object], records))
        if any(type(item) is not RetainedGateEvidence for item in checked):
            raise _error("RELEASE_PREFLIGHT_EVIDENCE_INVALID", "records")
        typed = cast(tuple[RetainedGateEvidence, ...], checked)
        if tuple(item.gate for item in typed) != tuple(ReleaseReadinessGate):
            raise _error("RELEASE_PREFLIGHT_EVIDENCE_INCOMPLETE", "records")
        object.__setattr__(self, "records", typed)
        object.__setattr__(
            self, "readiness_evidence_id", canonical_sha256_id(self.identity_payload())
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "contract_id": RELEASE_READINESS_EVIDENCE_CONTRACT_V1,
            "records": [item.canonical_payload() for item in self.records],
        }

    def canonical_payload(self) -> dict[str, object]:
        return {"readiness_evidence_id": self.readiness_evidence_id, **self.identity_payload()}

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())

    def record(self, gate: ReleaseReadinessGate) -> RetainedGateEvidence:
        return self.records[tuple(ReleaseReadinessGate).index(gate)]


_GATE_EVIDENCE_FIELDS: Final = {
    "gate_evidence_id",
    "artifact_digest",
    "artifact_id",
    "artifact_reference",
    "authority_digest",
    "authority_reference",
    "gate",
}


def parse_release_readiness_evidence(content: bytes) -> ReleaseReadinessEvidence:
    """Parse a strict canonical evidence file; no caller assertion becomes a pass."""

    decoded = _strict_json(content, field="readiness_evidence")
    row = _closed_mapping(
        decoded,
        {"readiness_evidence_id", "contract_id", "records"},
        field="readiness_evidence",
    )
    if (
        canonical_json_bytes(row) != content
        or row["contract_id"] != RELEASE_READINESS_EVIDENCE_CONTRACT_V1
    ):
        raise _error("RELEASE_PREFLIGHT_EVIDENCE_NOT_CANONICAL", "readiness_evidence")
    records: list[RetainedGateEvidence] = []
    for value in _sequence(row["records"], field="records"):
        record = _closed_mapping(value, _GATE_EVIDENCE_FIELDS, field="record")
        evidence = RetainedGateEvidence(
            gate=_enum(ReleaseReadinessGate, record["gate"], field="gate"),
            artifact_reference=record["artifact_reference"],
            artifact_digest=record["artifact_digest"],
            artifact_id=record["artifact_id"],
            authority_reference=record["authority_reference"],
            authority_digest=record["authority_digest"],
        )
        if record["gate_evidence_id"] != evidence.gate_evidence_id:
            raise _error("RELEASE_PREFLIGHT_EVIDENCE_IDENTITY_MISMATCH", "gate_evidence_id")
        records.append(evidence)
    result = ReleaseReadinessEvidence(tuple(records))
    if row != result.canonical_payload():
        raise _error("RELEASE_PREFLIGHT_EVIDENCE_IDENTITY_MISMATCH", "readiness_evidence_id")
    return result


def _component_for_path(manifest: ReleaseManifest, path: str) -> ReleaseComponent:
    matches = tuple(
        component
        for component in manifest.components
        if path in {item.relative_path for item in component.files}
    )
    if len(matches) != 1:
        raise _error("RELEASE_GATE_BINDING_INVALID", path)
    return matches[0]


def _inventory_map(binding: ReleaseCandidateBinding) -> dict[str, str]:
    return {item.relative_path: item.content_digest for item in binding.file_inventory}


def _fact_int(facts: Mapping[str, object], field: str) -> int:
    return cast(int, facts[field])


def _fact_str(facts: Mapping[str, object], field: str) -> str:
    return cast(str, facts[field])


def _fact_strings(facts: Mapping[str, object], field: str) -> tuple[str, ...]:
    return tuple(cast(list[str], facts[field]))


def _archive_member_safe(value: str) -> bool:
    path = PurePosixPath(value)
    return (
        bool(value)
        and not path.is_absolute()
        and path.as_posix() == value
        and all(part not in {"", ".", ".."} for part in path.parts)
    )


def _valid_wheel_bytes(content: bytes, *, python_version: str) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(content), mode="r") as archive:
            members = archive.infolist()
            names = tuple(item.filename for item in members)
            metadata_path = f"equity_risk_engine-{python_version}.dist-info/METADATA"
            metadata_rows = tuple(item for item in members if item.filename == metadata_path)
            if len(metadata_rows) != 1:
                return False
            metadata = archive.read(metadata_rows[0]).decode("utf-8")
            name_values = tuple(
                line.removeprefix("Name: ")
                for line in metadata.splitlines()
                if line.startswith("Name: ")
            )
            version_values = tuple(
                line.removeprefix("Version: ")
                for line in metadata.splitlines()
                if line.startswith("Version: ")
            )
            return (
                bool(members)
                and names == tuple(dict.fromkeys(names))
                and all(_archive_member_safe(name.rstrip("/")) for name in names)
                and all(item.flag_bits & 0x1 == 0 for item in members)
                and archive.testzip() is None
                and name_values == ("equity-risk-engine",)
                and version_values == (python_version,)
            )
    except (OSError, UnicodeError, ValueError, zipfile.BadZipFile):
        return False


def _valid_sdist_bytes(content: bytes, *, python_version: str) -> bool:
    try:
        with tarfile.open(fileobj=io.BytesIO(content), mode="r:gz") as archive:
            members = archive.getmembers()
            names = tuple(item.name for item in members)
            root = f"equity_risk_engine-{python_version}"
            project_path = f"{root}/pyproject.toml"
            project_rows = tuple(item for item in members if item.name == project_path)
            if len(project_rows) != 1:
                return False
            project_stream = archive.extractfile(project_rows[0])
            if project_stream is None:
                return False
            project = tomllib.loads(project_stream.read().decode("utf-8"))["project"]
            return (
                bool(members)
                and names == tuple(dict.fromkeys(names))
                and all(_archive_member_safe(name.rstrip("/")) for name in names)
                and all(item.isfile() or item.isdir() for item in members)
                and all(name == root or name.startswith(f"{root}/") for name in names)
                and type(project) is dict
                and project.get("name") == "equity-risk-engine"
                and project.get("version") == python_version
            )
    except (
        KeyError,
        OSError,
        UnicodeError,
        ValueError,
        tarfile.TarError,
        tomllib.TOMLDecodeError,
    ):
        return False


def _single_subject_content(
    evidence: ReleaseGateCheckEvidence,
    supports: tuple[BundlePayload, ...],
) -> bytes | None:
    if len(evidence.subjects) != 1 or len(supports) != 1:
        return None
    return supports[0].content


def _xml_local_name(tag: object) -> str:
    if type(tag) is not str:
        raise _error("RELEASE_FULL_SUITE_INVALID", "junit.tag")
    return tag.rsplit("}", maxsplit=1)[-1]


def _xml_count(value: object, *, field: str) -> int:
    if type(value) is not str or re.fullmatch(r"0|[1-9][0-9]*", value) is None:
        raise _error("RELEASE_FULL_SUITE_INVALID", field)
    return int(value)


def _junit_case_id(case: ET.Element[str]) -> str:
    classname = case.attrib.get("classname")
    name = case.attrib.get("name")
    if (
        type(classname) is not str
        or type(name) is not str
        or not classname
        or not name
        or len(classname) > 1_000
        or len(name) > 1_000
        or any(ord(character) < 32 or ord(character) == 127 for character in classname + name)
    ):
        raise _error("RELEASE_FULL_SUITE_INVALID", "junit.node_id")
    return f"{classname}::{name}"


def _junit_summary(content: bytes) -> tuple[int, int, int, int, int, tuple[str, ...]]:
    """Parse bounded pytest JUnit output and derive terminal counts and case identities."""

    if (
        type(content) is not bytes
        or not content
        or len(content) > 32 * 1024 * 1024
        or b"<!DOCTYPE" in content.upper()
        or b"<!ENTITY" in content.upper()
    ):
        raise _error("RELEASE_FULL_SUITE_INVALID", "junit")
    try:
        root = ET.fromstring(content)
    except (ET.ParseError, UnicodeError):
        raise _error("RELEASE_FULL_SUITE_INVALID", "junit") from None
    root_name = _xml_local_name(root.tag)
    suites: tuple[ET.Element[str], ...]
    if root_name == "testsuite":
        suites = (root,)
    elif root_name == "testsuites":
        suites = tuple(child for child in root if _xml_local_name(child.tag) == "testsuite")
        if not suites or any(
            _xml_local_name(child.tag) not in {"testsuite", "properties"} for child in root
        ):
            raise _error("RELEASE_FULL_SUITE_INVALID", "junit.suites")
    else:
        raise _error("RELEASE_FULL_SUITE_INVALID", "junit.root")

    collected = passed = skipped = failed = errors = 0
    node_ids: list[str] = []
    seen_node_ids: set[str] = set()
    for suite in suites:
        cases = tuple(child for child in suite if _xml_local_name(child.tag) == "testcase")
        if any(
            _xml_local_name(child.tag) not in {"testcase", "properties", "system-out", "system-err"}
            for child in suite
        ):
            raise _error("RELEASE_FULL_SUITE_INVALID", "junit.suite")
        suite_skipped = suite_failed = suite_errors = 0
        for case in cases:
            node_id = _junit_case_id(case)
            if node_id in seen_node_ids or collected >= MAX_FULL_SUITE_CASE_COUNT:
                raise _error("RELEASE_FULL_SUITE_INVALID", "junit.node_ids")
            seen_node_ids.add(node_id)
            node_ids.append(node_id)
            outcomes = tuple(
                _xml_local_name(child.tag)
                for child in case
                if _xml_local_name(child.tag) in {"skipped", "failure", "error"}
            )
            if len(outcomes) > 1 or any(
                _xml_local_name(child.tag)
                not in {"skipped", "failure", "error", "system-out", "system-err", "properties"}
                for child in case
            ):
                raise _error("RELEASE_FULL_SUITE_INVALID", "junit.testcase")
            collected += 1
            if not outcomes:
                passed += 1
            elif outcomes[0] == "skipped":
                skipped += 1
                suite_skipped += 1
            elif outcomes[0] == "failure":
                failed += 1
                suite_failed += 1
            else:
                errors += 1
                suite_errors += 1
        expected = {
            "tests": len(cases),
            "skipped": suite_skipped,
            "failures": suite_failed,
            "errors": suite_errors,
        }
        for field, value in expected.items():
            if (
                field in suite.attrib
                and _xml_count(suite.attrib[field], field=f"junit.{field}") != value
            ):
                raise _error("RELEASE_FULL_SUITE_INVALID", f"junit.{field}")
    if root_name == "testsuites":
        expected_root = {
            "tests": collected,
            "skipped": skipped,
            "failures": failed,
            "errors": errors,
        }
        for field, value in expected_root.items():
            if (
                field in root.attrib
                and _xml_count(root.attrib[field], field=f"junit.root.{field}") != value
            ):
                raise _error("RELEASE_FULL_SUITE_INVALID", f"junit.root.{field}")
    if collected == 0:
        raise _error("RELEASE_FULL_SUITE_INVALID", "junit.tests")
    return collected, passed, skipped, failed, errors, tuple(node_ids)


def _full_suite_collection(
    content: bytes,
    *,
    binding: ReleaseCandidateBinding,
) -> tuple[tuple[str, ...], str]:
    row = _check_mapping(
        _strict_json(content, field="full_suite_collection"),
        {
            "collection_command_id",
            "collection_id",
            "contract_id",
            "node_ids",
            "source_commit",
            "test_source_inventory_digest",
        },
        field="full_suite_collection",
    )
    if canonical_json_bytes(row) != content:
        raise _error("RELEASE_FULL_SUITE_INVALID", "collection.canonical")
    raw_node_ids = row["node_ids"]
    if type(raw_node_ids) is not list:
        raise _error("RELEASE_FULL_SUITE_INVALID", "collection.node_ids")
    node_ids = tuple(cast(list[object], raw_node_ids))
    if (
        not node_ids
        or len(node_ids) > MAX_FULL_SUITE_CASE_COUNT
        or any(
            type(item) is not str
            or not item
            or len(item) > 2_002
            or "::" not in item
            or any(ord(character) < 32 or ord(character) == 127 for character in item)
            for item in node_ids
        )
        or len(set(node_ids)) != len(node_ids)
        or row["contract_id"] != FULL_SUITE_COLLECTION_EVIDENCE_V1
        or row["collection_command_id"] != FULL_SUITE_COLLECTION_COMMAND_V1
        or row["source_commit"] != binding.source_commit
    ):
        raise _error("RELEASE_FULL_SUITE_INVALID", "collection")
    inventory_digest = _readiness_digest(
        row["test_source_inventory_digest"],
        field="collection.test_source_inventory_digest",
    )
    identity = {key: value for key, value in row.items() if key != "collection_id"}
    if row["collection_id"] != canonical_sha256_id(identity):
        raise _error("RELEASE_FULL_SUITE_INVALID", "collection.collection_id")
    return cast(tuple[str, ...], node_ids), inventory_digest


def _full_suite_semantic_pass(
    evidence: ReleaseGateCheckEvidence,
    *,
    supports: tuple[BundlePayload, ...],
    binding: ReleaseCandidateBinding,
) -> bool:
    if len(supports) != 3:
        return False
    collections = tuple(
        item for item in supports if item.relative_path.endswith("-collection.v1.json")
    )
    envelopes = tuple(item for item in supports if item.relative_path.endswith("-machine.v1.json"))
    junit = tuple(item for item in supports if item.relative_path.endswith(".xml"))
    if len(collections) != 1 or len(envelopes) != 1 or len(junit) != 1:
        return False
    collection_node_ids, test_source_inventory_digest = _full_suite_collection(
        collections[0].content,
        binding=binding,
    )
    envelope = _check_mapping(
        _strict_json(envelopes[0].content, field="full_suite_envelope"),
        {
            "collection_digest",
            "command_id",
            "contract_id",
            "exit_code",
            "junit_digest",
            "source_commit",
            "test_source_inventory_digest",
        },
        field="full_suite_envelope",
    )
    if canonical_json_bytes(envelope) != envelopes[0].content:
        return False
    if (
        envelope["contract_id"] != FULL_SUITE_MACHINE_EVIDENCE_V1
        or envelope["command_id"] != FULL_SUITE_COMMAND_V1
        or envelope["source_commit"] != binding.source_commit
        or type(envelope["exit_code"]) is not int
        or envelope["exit_code"] != 0
        or envelope["collection_digest"] != _sha256_id(collections[0].content)
        or envelope["junit_digest"] != _sha256_id(junit[0].content)
        or envelope["test_source_inventory_digest"] != test_source_inventory_digest
    ):
        return False
    collected, passed, skipped, failed, errors, junit_node_ids = _junit_summary(junit[0].content)
    facts = evidence.facts
    if not (
        junit_node_ids == collection_node_ids
        and _fact_int(facts, "collected_count") == collected
        and _fact_int(facts, "passed_count") == passed
        and _fact_int(facts, "skipped_count") == skipped
        and _fact_int(facts, "failed_count") == failed == 0
        and _fact_int(facts, "error_count") == errors == 0
        and _fact_int(facts, "exit_code") == envelope["exit_code"] == 0
        and passed + skipped == collected
    ):
        return False
    # D168: exact caller-authored bytes can be internally reconciled but cannot
    # authenticate that this was the complete collection or the command that ran.
    # Keep the release check false until an independent runner attestation verifies
    # both the source-bound collection and invocation.
    return False


def _parsed_component_semantic_pass(
    evidence: ReleaseGateCheckEvidence,
    *,
    supports: tuple[BundlePayload, ...],
    binding: ReleaseCandidateBinding,
    manifest: ReleaseManifest,
) -> bool | None:
    """Derive D164 component truth from owner-parsed subject bytes.

    ``None`` means that this function does not own the check code.  Every owned
    result is reconciled against the wrapper facts; those facts never create truth.
    """

    code = evidence.check_code
    facts = evidence.facts
    content = _single_subject_content(evidence, supports)
    try:
        if code == "FULL_SUITE":
            return _full_suite_semantic_pass(evidence, supports=supports, binding=binding)
        if code == "SCHEMA_VALIDATION":
            from equity_risk_engine.release.compatibility import (
                ARTIFACT_FORMAT_REGISTRY,
                PACKAGED_SCHEMA_PATHS,
            )

            expected = {
                descriptor.packaged_schema_path: descriptor.packaged_schema_digest
                for descriptor in ARTIFACT_FORMAT_REGISTRY.values()
                if descriptor.packaged_schema_path is not None
            }
            support_by_name = {
                PurePosixPath(item.relative_path).name: item.content for item in supports
            }
            if (
                not supports
                or len(support_by_name) != len(supports)
                or set(support_by_name) != set(PACKAGED_SCHEMA_PATHS)
                or set(expected) != set(PACKAGED_SCHEMA_PATHS)
                or any(not item.relative_path.startswith("schema-catalog/") for item in supports)
            ):
                return False
            for name, raw in support_by_name.items():
                _strict_json(raw, field=f"schema.{name}")
                if _sha256_id(raw) != expected[name]:
                    return False
            count = len(PACKAGED_SCHEMA_PATHS)
            return (
                len(manifest.schema_ids) == count
                and _fact_int(facts, "schema_catalog_count") == count
                and _fact_int(facts, "validated_schema_count") == count
                and _fact_int(facts, "invalid_schema_count") == 0
                and _fact_int(facts, "missing_schema_count") == 0
            )
        if code in {
            "SECURITY_SCRUB",
            "SECURITY_QUALIFICATION",
            "PROVIDER_CONTRACT",
            "CREDENTIAL_CUSTODY",
        }:
            if content is None:
                return False
            from equity_risk_engine.release.security import (
                ALLOWED_ACQUISITION_ENDPOINT_IDS,
                parse_security_qualification_evidence,
            )

            qualification = parse_security_qualification_evidence(content)
            if code == "SECURITY_SCRUB":
                return (
                    _fact_int(facts, "scanned_file_count")
                    == sum(len(item.files) for item in qualification.inventory_scrubs)
                    and _fact_int(facts, "finding_count") == 0
                    and _fact_str(facts, "scanner_contract")
                    == "RELEASE_CANDIDATE_INVENTORY_SCRUB_V1"
                )
            if code == "PROVIDER_CONTRACT":
                return (
                    _fact_int(facts, "control_count") == len(qualification.provider_controls)
                    and _fact_int(facts, "unresolved_control_count") == 0
                    and _fact_int(facts, "endpoint_count") == len(ALLOWED_ACQUISITION_ENDPOINT_IDS)
                )
            if code == "CREDENTIAL_CUSTODY":
                custody = qualification.credential_custody
                return (
                    _fact_int(facts, "secret_store_backend_count") == 1
                    and _fact_int(facts, "token_exposure_count") == 0
                    and _fact_int(facts, "raw_credential_value_count") == 0
                    and custody.synthetic_backend
                    and not custody.credential_value_retained
                    and not custody.real_credential_accessed
                )
            return (
                _fact_str(facts, "content_digest") == _sha256_id(content)
                and _fact_str(facts, "security_qualification_id")
                == qualification.security_qualification_id
                and _fact_int(facts, "provider_control_count")
                == len(qualification.provider_controls)
                and _fact_int(facts, "loopback_control_count")
                == len(qualification.loopback_controls)
                and _fact_int(facts, "network_phase_count") == len(qualification.network_phases)
                and _fact_int(facts, "browser_engine_count") == len(qualification.browser_engines)
                and _fact_int(facts, "browser_control_count")
                == sum(len(item.controls) for item in qualification.browser_engines)
                and _fact_int(facts, "inventory_scrub_count") == len(qualification.inventory_scrubs)
            )
        if code == "STATISTICAL_EVIDENCE":
            if content is None:
                return False
            from equity_risk_engine.release.statistics import (
                parse_statistical_evidence_package,
            )

            package = parse_statistical_evidence_package(content)
            return (
                _fact_str(facts, "content_digest") == _sha256_id(content)
                and _fact_str(facts, "statistical_evidence_id") == package.statistical_evidence_id
                and _fact_int(facts, "reference_case_count") == len(package.references)
                and _fact_int(facts, "worker_execution_count") == len(package.worker_executions)
            )
        if code == "PERFORMANCE_CAMPAIGN":
            if content is None:
                return False
            from equity_risk_engine.release.performance import parse_performance_campaign

            campaign = parse_performance_campaign(content)
            return (
                _fact_str(facts, "content_digest") == _sha256_id(content)
                and _fact_str(facts, "campaign_id") == campaign.campaign_id
                and _fact_int(facts, "measurement_count") == len(campaign.measurements)
                and _fact_int(facts, "workflow_pair_count") == len(campaign.workflow_pairs)
            )
        if code in {"WALK_FORWARD_EVIDENCE", "REFERENCE_REPORT"}:
            if content is None:
                return False
            from equity_risk_engine.release import reference as reference_module

            parser = getattr(reference_module, "parse_release_reference_archive", None)
            if not callable(parser):
                return False
            build = parser(content)
            reference = build.evidence
            if code == "REFERENCE_REPORT":
                return (
                    _fact_str(facts, "content_digest") == _sha256_id(content)
                    and _fact_str(facts, "report_html_digest") == reference.report_html_digest
                    and _fact_str(facts, "report_context_digest") == reference.report_context_digest
                    and _fact_str(facts, "report_reconciliation_digest")
                    == reference.report_reconciliation_digest
                    and _fact_int(facts, "source_cell_count") == len(reference.source_cells)
                )
            return (
                _fact_str(facts, "content_digest") == _sha256_id(content)
                and _fact_str(facts, "reference_evidence_id") == reference.evidence_id
                and _fact_int(facts, "origin_count") == reference.origin_count
                and _fact_int(facts, "schedule_row_count") == reference.schedule_row_count
                and _fact_int(facts, "forecast_package_count") == reference.forecast_package_count
                and _fact_int(facts, "realization_package_count")
                == reference.realization_package_count
                and _fact_int(facts, "included_observation_count")
                == reference.included_observation_count
                and _fact_int(facts, "complete_ten_session_origin_count")
                == reference.complete_ten_session_origin_count
                and _fact_int(facts, "short_segment_exclusion_count")
                == reference.short_segment_exclusion_count
                and _fact_int(facts, "package_record_count") == len(reference.package_records)
                and _fact_int(facts, "promotion_state_count") == len(reference.promotion_states)
            )
        if code in {"AUDIT_PACKAGE", "AUDIT_REPORT"}:
            from equity_risk_engine.release.drills import (
                MILESTONE_AUDIT_REPORT_PATH,
                RETAINED_AUDIT_PACKAGE_PATH,
                parse_milestone_audit_report,
                parse_retained_audit_package,
            )

            support_by_path = {item.relative_path: item.content for item in supports}
            input_content = {
                path: value
                for path, value in support_by_path.items()
                if path.startswith("audit/input/")
            }
            expected_paths = {
                RETAINED_AUDIT_PACKAGE_PATH,
                *input_content,
            }
            if code == "AUDIT_REPORT":
                expected_paths.add(MILESTONE_AUDIT_REPORT_PATH)
            if set(support_by_path) != expected_paths:
                return False
            retained = parse_retained_audit_package(
                support_by_path[RETAINED_AUDIT_PACKAGE_PATH],
                content_by_reference=input_content,
                candidate_binding=binding,
            )
            if code == "AUDIT_PACKAGE":
                if not (
                    _fact_int(facts, "required_item_count") == len(retained.items) == 8
                    and _fact_int(facts, "retained_item_count") == len(retained.items)
                    and _fact_int(facts, "missing_item_count") == 0
                ):
                    return False
                # D166: these bytes are structurally exact, but the retained snapshot
                # does not reconstruct an eligible prior-candidate readiness graph.
                return False
            report_bytes = support_by_path[MILESTONE_AUDIT_REPORT_PATH]
            report = parse_milestone_audit_report(report_bytes)
            if not (
                report.candidate_binding_id == retained.candidate_binding_id
                and report.audit_package_id == retained.audit_package_id
                and manifest.audit.report_path == MILESTONE_AUDIT_REPORT_PATH
                and manifest.audit.report_digest == _sha256_id(report_bytes)
                and manifest.audit.recommendation is report.recommendation
                and manifest.audit.critical_finding_count == report.open_critical_finding_count
                and manifest.audit.high_finding_count == report.open_high_finding_count
                and _fact_str(facts, "recommendation") == report.recommendation.value
                and _fact_int(facts, "critical_finding_count") == report.open_critical_finding_count
                and _fact_int(facts, "high_finding_count") == report.open_high_finding_count
            ):
                return False
            # Self-hashed auditor fields are not authenticated authority.  Keep this
            # gate false until an independent attestation verifier is registered.
            return False
        if code == "LIMITATION_REVIEW":
            if content is None:
                return False
            from equity_risk_engine.release.drills import (
                RISK_LIMITATIONS_REVIEW_PATH,
                parse_risk_limitations_review,
            )

            if supports[0].relative_path != RISK_LIMITATIONS_REVIEW_PATH:
                return False
            review = parse_risk_limitations_review(content)
            accepted = sum(
                item.disposition is LimitationDisposition.ACCEPTED_UNDER_D123
                for item in manifest.limitations
            )
            unresolved = sum(
                item.disposition is LimitationDisposition.UNRESOLVED
                for item in manifest.limitations
            )
            blocking = sum(item.release_blocking for item in manifest.limitations)
            return (
                review.limitation_ids
                == tuple(sorted(item.limitation_id for item in manifest.limitations))
                and review.complete
                and review.no_unresolved_critical_or_high
                and accepted == len(manifest.limitations)
                and unresolved == 0
                and blocking == 0
                and _fact_int(facts, "manifest_limitation_count") == len(manifest.limitations)
                and _fact_int(facts, "dispositioned_count") == accepted
                and _fact_int(facts, "unresolved_count") == unresolved
                and _fact_int(facts, "blocking_count") == blocking
            )
    except (AttributeError, ImportError, KeyError, TypeError, ValueError):
        return False
    return None


def _check_semantic_pass(
    evidence: ReleaseGateCheckEvidence,
    *,
    supports: tuple[BundlePayload, ...],
    binding: ReleaseCandidateBinding,
    manifest: ReleaseManifest,
) -> bool:
    evidence.validate()
    code = evidence.check_code
    facts = evidence.facts
    if tuple(item.relative_path for item in supports) != tuple(
        item.relative_path for item in evidence.subjects
    ) or any(
        _sha256_id(item.content) != subject.content_digest
        for item, subject in zip(supports, evidence.subjects, strict=True)
    ):
        raise _error("RELEASE_GATE_CHECK_SUBJECT_MISMATCH", code)
    support_by_path = {item.relative_path: item.content for item in supports}
    subject_digests = {_sha256_id(item.content) for item in supports}
    if not evidence.subjects:
        # D164: a canonical wrapper proves only that the wrapper bytes are stable.
        # Semantic truth must be derived from at least one exact bundled subject.
        return False
    parsed_component = _parsed_component_semantic_pass(
        evidence,
        supports=supports,
        binding=binding,
        manifest=manifest,
    )
    if parsed_component is not None:
        return parsed_component
    raw_support_codes = {
        "WHEEL_PRESENT",
        "SDIST_PRESENT",
        "BUILD_PAIR_BYTE_REPRODUCIBLE",
        "WHEEL_PUBLICATION",
        "SDIST_PUBLICATION",
        *SUPPORTED_RELEASE_MATRIX_CELLS,
    }
    if code not in raw_support_codes:
        # A check without an owner parser cannot become true from its wrapper facts.
        return False
    if code == "LOCK_CONSISTENCY":
        return (
            _fact_strings(facts, "dependency_lock_ids") == binding.dependency_lock_ids
            and _fact_strings(facts, "build_lock_ids") == binding.build_lock_ids
            and _fact_int(facts, "resolved_dependency_count") > 0
            and _fact_int(facts, "lock_drift_count") == 0
        )
    if code == "FROZEN_INSTALL":
        return (
            _fact_int(facts, "installed_distribution_count") > 0
            and _fact_int(facts, "unresolved_requirement_count") == 0
            and _fact_int(facts, "lock_mutation_count") == 0
        )
    if code in {"WHEEL_PRESENT", "SDIST_PRESENT"}:
        suffix = ".whl" if code == "WHEEL_PRESENT" else ".tar.gz"
        kind = "WHEEL" if code == "WHEEL_PRESENT" else "SDIST"
        return (
            len(evidence.subjects) == 1
            and evidence.subjects[0].relative_path.endswith(suffix)
            and PurePosixPath(evidence.subjects[0].relative_path).name
            == _fact_str(facts, "filename")
            and _fact_str(facts, "distribution_kind") == kind
            and _fact_str(facts, "content_digest") == evidence.subjects[0].content_digest
            and _fact_int(facts, "byte_length")
            == len(support_by_path[evidence.subjects[0].relative_path])
            and _fact_int(facts, "byte_length") > 0
            and (
                _valid_wheel_bytes(
                    support_by_path[evidence.subjects[0].relative_path],
                    python_version=binding.python_version,
                )
                if code == "WHEEL_PRESENT"
                else _valid_sdist_bytes(
                    support_by_path[evidence.subjects[0].relative_path],
                    python_version=binding.python_version,
                )
            )
        )
    if code == "BUILD_PAIR_BYTE_REPRODUCIBLE":
        wheels = tuple(item for item in evidence.subjects if item.relative_path.endswith(".whl"))
        sdists = tuple(item for item in evidence.subjects if item.relative_path.endswith(".tar.gz"))
        if (
            len(evidence.subjects) != 4
            or len(wheels) != 2
            or len(sdists) != 2
            or tuple(PurePosixPath(item.relative_path).parts[1] for item in wheels)
            != ("build-a", "build-b")
            or tuple(PurePosixPath(item.relative_path).parts[1] for item in sdists)
            != ("build-a", "build-b")
        ):
            return False
        wheel_a = _sha256_id(support_by_path[wheels[0].relative_path])
        wheel_b = _sha256_id(support_by_path[wheels[1].relative_path])
        sdist_a = _sha256_id(support_by_path[sdists[0].relative_path])
        sdist_b = _sha256_id(support_by_path[sdists[1].relative_path])
        return (
            _fact_int(facts, "build_count") == 2
            and _fact_str(facts, "wheel_digest_a") == wheel_a
            and _fact_str(facts, "wheel_digest_b") == wheel_b
            and _fact_str(facts, "sdist_digest_a") == sdist_a
            and _fact_str(facts, "sdist_digest_b") == sdist_b
            and wheel_a == wheel_b
            and sdist_a == sdist_b
            and all(
                _valid_wheel_bytes(
                    support_by_path[item.relative_path],
                    python_version=binding.python_version,
                )
                for item in wheels
            )
            and all(
                _valid_sdist_bytes(
                    support_by_path[item.relative_path],
                    python_version=binding.python_version,
                )
                for item in sdists
            )
        )
    if code == "CLEAN_INSTALL":
        return (
            _fact_str(facts, "installed_version") == binding.python_version
            and _fact_str(facts, "expected_version") == binding.python_version
            and _fact_int(facts, "import_count") > 0
            and _fact_int(facts, "unresolved_requirement_count") == 0
        )
    if code == "MILESTONE_ITEMS_COMPLETE":
        return (
            _fact_int(facts, "required_item_count") == 8
            and _fact_int(facts, "completed_item_count") == 8
            and not _fact_strings(facts, "incomplete_item_ids")
        )
    if code == "FULL_SUITE":
        collected = _fact_int(facts, "collected_count")
        return (
            collected > 0
            and _fact_int(facts, "passed_count") + _fact_int(facts, "skipped_count") == collected
            and _fact_int(facts, "failed_count") == 0
            and _fact_int(facts, "error_count") == 0
            and _fact_int(facts, "exit_code") == 0
        )
    if code == "SCHEMA_VALIDATION":
        expected = len(manifest.schema_ids)
        return (
            expected > 0
            and _fact_int(facts, "schema_catalog_count") == expected
            and _fact_int(facts, "validated_schema_count") == expected
            and _fact_int(facts, "invalid_schema_count") == 0
            and _fact_int(facts, "missing_schema_count") == 0
        )
    if code == "SECURITY_SCRUB":
        return (
            _fact_int(facts, "scanned_file_count") > 0
            and _fact_int(facts, "finding_count") == 0
            and _fact_str(facts, "scanner_contract") == "RELEASE_CANDIDATE_INVENTORY_SCRUB_V1"
        )
    if code == "FRONTEND":
        return (
            _fact_int(facts, "typecheck_exit_code") == 0
            and _fact_int(facts, "unit_failed_count") == 0
            and _fact_int(facts, "build_exit_code") == 0
            and _fact_int(facts, "browser_engine_count") == 3
            and _fact_int(facts, "accessibility_violation_count") == 0
        )
    if code in SUPPORTED_RELEASE_MATRIX_CELLS:
        # Matrix exit assertions cannot be derived from an installed wheel.  Until
        # a closed runner-output parser is implemented, the matrix gate is ineligible.
        return False
    if code == "PROVIDER_CONTRACT":
        return (
            _fact_int(facts, "control_count") > 0
            and _fact_int(facts, "unresolved_control_count") == 0
            and _fact_int(facts, "endpoint_count") == 2
        )
    if code == "CREDENTIAL_CUSTODY":
        return (
            _fact_int(facts, "secret_store_backend_count") > 0
            and _fact_int(facts, "token_exposure_count") == 0
            and _fact_int(facts, "raw_credential_value_count") == 0
        )
    if code == "LIVE_PROVIDER":
        return (
            _fact_str(facts, "market_data_provider") == "Tiingo"
            and _fact_str(facts, "resolution_provider") == "OpenFIGI"
            and _fact_int(facts, "observed_request_count") > 0
            and _fact_int(facts, "raw_credential_value_count") == 0
        )
    if code == "LICENSE_INVENTORY":
        return (
            _fact_int(facts, "package_count") > 0 and _fact_int(facts, "unknown_license_count") == 0
        )
    if code == "ATTRIBUTION":
        return (
            _fact_int(facts, "required_attribution_count") == 2
            and _fact_int(facts, "observed_attribution_count") == 2
        )
    if code == "LEGAL_REVIEW":
        return (
            _fact_int(facts, "reviewed_obligation_count") > 0
            and _fact_int(facts, "unresolved_obligation_count") == 0
        )
    if code == "AUDIT_PACKAGE":
        return (
            _fact_int(facts, "required_item_count") == 8
            and _fact_int(facts, "retained_item_count") == 8
            and _fact_int(facts, "missing_item_count") == 0
        )
    if code == "AUDIT_REPORT":
        return (
            _fact_str(facts, "recommendation")
            in {
                AuditRecommendation.PASS.value,
                AuditRecommendation.PASS_WITH_LIMITATIONS.value,
            }
            and _fact_int(facts, "critical_finding_count") == 0
            and _fact_int(facts, "high_finding_count") == 0
        )
    if code == "LIMITATION_REVIEW":
        expected = len(manifest.limitations)
        return (
            _fact_int(facts, "manifest_limitation_count") == expected
            and _fact_int(facts, "dispositioned_count") == expected
            and _fact_int(facts, "unresolved_count") == 0
            and _fact_int(facts, "blocking_count") == 0
        )
    if code == "TAG_PUBLICATION":
        # A claimed tag digest cannot prove Git tag publication without an in-process
        # tag-object verifier.  Keep the check descriptive and fail closed.
        return False
    if code in {"WHEEL_PUBLICATION", "SDIST_PUBLICATION"}:
        suffix = ".whl" if code == "WHEEL_PUBLICATION" else ".tar.gz"
        published_digest = _fact_str(facts, "published_digest")
        return (
            _fact_str(facts, "published_version") == binding.python_version
            and published_digest in subject_digests
            and any(
                item.relative_path.endswith(suffix)
                and item.content_digest == published_digest
                and (
                    _valid_wheel_bytes(
                        support_by_path[item.relative_path],
                        python_version=binding.python_version,
                    )
                    if code == "WHEEL_PUBLICATION"
                    else _valid_sdist_bytes(
                        support_by_path[item.relative_path],
                        python_version=binding.python_version,
                    )
                )
                for item in evidence.subjects
            )
        )
    return False


def _gate_semantic_pass(
    *,
    artifact: ReleaseGateArtifact,
    checks: tuple[ReleaseGateCheckEvidence, ...],
    supports: tuple[tuple[BundlePayload, ...], ...],
    binding: ReleaseCandidateBinding,
    manifest: ReleaseManifest,
) -> bool:
    parsed = _parse_gate_observations(artifact.gate, artifact.observations)
    semantic = all(
        _check_semantic_pass(
            item,
            supports=item_supports,
            binding=binding,
            manifest=manifest,
        )
        for item, item_supports in zip(checks, supports, strict=True)
    )
    if artifact.gate is ReleaseReadinessGate.INDEPENDENT_AUDIT:
        semantic = (
            semantic
            and parsed.recommendation
            in {
                AuditRecommendation.PASS,
                AuditRecommendation.PASS_WITH_LIMITATIONS,
            }
            and parsed.critical_finding_count == 0
            and parsed.high_finding_count == 0
        )
    elif artifact.gate is ReleaseReadinessGate.LIMITATIONS:
        semantic = semantic and all(
            item.disposition is LimitationDisposition.ACCEPTED_UNDER_D123
            and not item.release_blocking
            for item in parsed.limitations
        )
    return semantic


def _validate_artifact_binding(
    *,
    record: RetainedGateEvidence,
    artifact: ReleaseGateArtifact,
    authority: ReleaseGateAuthority | None,
    checks: tuple[ReleaseGateCheckEvidence, ...],
    supports: tuple[tuple[BundlePayload, ...], ...],
    binding: ReleaseCandidateBinding,
    manifest: ReleaseManifest,
) -> None:
    binding.validate()
    artifact.validate()
    if record.gate is not artifact.gate or record.artifact_id != artifact.gate_artifact_id:
        raise _error("RELEASE_GATE_BINDING_INVALID", record.gate.value)
    component = _component_for_path(manifest, record.artifact_reference)
    if (
        artifact.candidate_scope_id != binding.candidate_scope_id
        or artifact.source_commit != binding.source_commit
        or artifact.code_source_id != manifest.source.code_source_id
        or artifact.code_source_id != component.code_source_id
        or artifact.dependency_lock_ids != binding.dependency_lock_ids
        or component.dependency_lock_id not in artifact.dependency_lock_ids
        or artifact.build_lock_ids != binding.build_lock_ids
        or artifact.configuration_ids != binding.configuration_ids
        or component.configuration_id not in artifact.configuration_ids
        or artifact.fixture_ids != binding.fixture_ids
        or component.fixture_id not in artifact.fixture_ids
        or artifact.command != component.command
        or artifact.execution_environment_id != component.execution_environment_id
        or artifact.classification is not component.classification
    ):
        raise _error("RELEASE_GATE_LINEAGE_MISMATCH", record.gate.value)
    inventory = _inventory_map(binding)
    manifest_files = _manifest_file_map(manifest)
    for subordinate in artifact.referenced_files:
        if (
            inventory.get(subordinate.relative_path) != subordinate.content_digest
            or manifest_files.get(subordinate.relative_path) is None
            or manifest_files[subordinate.relative_path].content_digest
            != subordinate.content_digest
            or _component_for_path(manifest, subordinate.relative_path).classification
            is not EvidenceClassification.SHAREABLE
        ):
            raise _error("RELEASE_GATE_SUBORDINATE_MISMATCH", record.gate.value)
    parsed = _parse_gate_observations(artifact.gate, artifact.observations)
    if tuple(item.check_code for item in checks) != _REQUIRED_GATE_CHECKS[artifact.gate] or len(
        supports
    ) != len(checks):
        raise _error("RELEASE_GATE_CHECK_INCOMPLETE", record.gate.value)
    for pointer, evidence, item_supports in zip(parsed.checks, checks, supports, strict=True):
        evidence.validate()
        if pointer.code != evidence.check_code or pointer.evidence_digest != _sha256_id(
            evidence.canonical_bytes()
        ):
            raise _error("RELEASE_GATE_CHECK_BINDING_INVALID", pointer.code)
        if tuple(item.relative_path for item in item_supports) != tuple(
            item.relative_path for item in evidence.subjects
        ):
            raise _error("RELEASE_GATE_CHECK_SUBJECT_MISMATCH", pointer.code)
        for payload, subject in zip(item_supports, evidence.subjects, strict=True):
            if (
                payload.classification is not EvidenceClassification.SHAREABLE
                or _sha256_id(payload.content) != subject.content_digest
            ):
                raise _error("RELEASE_GATE_CHECK_SUBJECT_MISMATCH", pointer.code)
        for subject in evidence.subjects:
            file = manifest_files.get(subject.relative_path)
            if (
                inventory.get(subject.relative_path) != subject.content_digest
                or file is None
                or file.content_digest != subject.content_digest
                or _component_for_path(manifest, subject.relative_path).classification
                is not EvidenceClassification.SHAREABLE
            ):
                raise _error("RELEASE_GATE_CHECK_SUBJECT_MISMATCH", pointer.code)
    if artifact.gate is ReleaseReadinessGate.DISTRIBUTION:
        by_code = {item.check_code: item for item in checks}
        if not any(
            item.relative_path.endswith(".whl") for item in by_code["WHEEL_PRESENT"].subjects
        ) or not any(
            item.relative_path.endswith(".tar.gz") for item in by_code["SDIST_PRESENT"].subjects
        ):
            raise _error("RELEASE_GATE_DISTRIBUTION_INVALID", "distribution_pair")
    elif artifact.gate is ReleaseReadinessGate.INDEPENDENT_AUDIT:
        report = {item.check_code: item for item in checks}["AUDIT_REPORT"]
        from equity_risk_engine.release.drills import MILESTONE_AUDIT_REPORT_PATH

        report_supports = {
            evidence.check_code: item_supports
            for evidence, item_supports in zip(checks, supports, strict=True)
        }["AUDIT_REPORT"]
        report_subjects = tuple(
            item for item in report_supports if item.relative_path == MILESTONE_AUDIT_REPORT_PATH
        )
        if (
            parsed.recommendation is not manifest.audit.recommendation
            or parsed.critical_finding_count != manifest.audit.critical_finding_count
            or parsed.high_finding_count != manifest.audit.high_finding_count
            or manifest.audit.report_path != MILESTONE_AUDIT_REPORT_PATH
            or _fact_str(report.facts, "recommendation") != manifest.audit.recommendation.value
            or _fact_int(report.facts, "critical_finding_count")
            != manifest.audit.critical_finding_count
            or _fact_int(report.facts, "high_finding_count") != manifest.audit.high_finding_count
        ):
            raise _error("RELEASE_GATE_AUDIT_INVALID", "manifest_audit")
        if report_subjects and (
            len(report_subjects) != 1
            or manifest.audit.report_digest != _sha256_id(report_subjects[0].content)
        ):
            raise _error("RELEASE_GATE_AUDIT_INVALID", "manifest_audit_report")
    elif artifact.gate is ReleaseReadinessGate.LIMITATIONS:
        expected = tuple(
            (
                item.limitation_id,
                item.disposition,
                item.release_blocking,
                item.evidence_reference,
                item.description_digest,
            )
            for item in manifest.limitations
        )
        observed = tuple(
            (
                item.limitation_id,
                item.disposition,
                item.release_blocking,
                item.evidence_reference,
                item.evidence_digest,
            )
            for item in parsed.limitations
        )
        if observed != expected:
            raise _error("RELEASE_GATE_LIMITATION_INVALID", "manifest_limitations")
    elif artifact.gate is ReleaseReadinessGate.PUBLICATION:
        if parsed.release_tag != binding.release_tag:
            raise _error("RELEASE_GATE_PUBLICATION_INVALID", "release_tag")
    if artifact.gate in _AUTHORITY_GATES:
        if authority is None:
            raise _error("RELEASE_GATE_AUTHORITY_INVALID", record.gate.value)
        authority.validate()
        if (
            authority.gate is not record.gate
            or authority.candidate_scope_id != binding.candidate_scope_id
            or authority.python_version != binding.python_version
            or authority.release_tag != binding.release_tag
            or authority.source_commit != binding.source_commit
            or authority.code_source_ids != binding.code_source_ids
            or authority.dependency_lock_ids != binding.dependency_lock_ids
            or authority.build_lock_ids != binding.build_lock_ids
            or authority.configuration_ids != binding.configuration_ids
            or authority.fixture_ids != binding.fixture_ids
        ):
            raise _error("RELEASE_GATE_AUTHORITY_SCOPE_MISMATCH", record.gate.value)
    elif authority is not None:
        raise _error("RELEASE_GATE_AUTHORITY_INVALID", record.gate.value)


@dataclass(frozen=True, slots=True, init=False)
class BoundGateEvidence:
    """Parsed semantic evidence bound to one exact validated release candidate."""

    record: RetainedGateEvidence
    artifact: ReleaseGateArtifact
    authority: ReleaseGateAuthority | None
    checks: tuple[ReleaseGateCheckEvidence, ...]
    supports: tuple[tuple[BundlePayload, ...], ...]
    candidate_binding: ReleaseCandidateBinding
    manifest: ReleaseManifest
    candidate_binding_id: str
    bound_gate_evidence_id: str

    def __init__(
        self,
        *,
        record: RetainedGateEvidence,
        artifact: ReleaseGateArtifact,
        authority: ReleaseGateAuthority | None,
        checks: object,
        supports: object,
        binding: ReleaseCandidateBinding,
        manifest: ReleaseManifest,
    ) -> None:
        if type(checks) not in {tuple, list}:
            raise _error("RELEASE_GATE_CHECK_INCOMPLETE", record.gate.value)
        values = tuple(cast(Sequence[object], checks))
        if any(type(item) is not ReleaseGateCheckEvidence for item in values):
            raise _error("RELEASE_GATE_CHECK_INCOMPLETE", record.gate.value)
        typed_checks = cast(tuple[ReleaseGateCheckEvidence, ...], values)
        if type(supports) not in {tuple, list}:
            raise _error("RELEASE_GATE_CHECK_INCOMPLETE", record.gate.value)
        support_rows = tuple(cast(Sequence[object], supports))
        if any(
            type(row) not in {tuple, list}
            or any(type(item) is not BundlePayload for item in cast(Sequence[object], row))
            for row in support_rows
        ):
            raise _error("RELEASE_GATE_CHECK_INCOMPLETE", record.gate.value)
        typed_supports = tuple(tuple(cast(Sequence[BundlePayload], row)) for row in support_rows)
        _validate_artifact_binding(
            record=record,
            artifact=artifact,
            authority=authority,
            checks=typed_checks,
            supports=typed_supports,
            binding=binding,
            manifest=manifest,
        )
        object.__setattr__(self, "record", record)
        object.__setattr__(self, "artifact", artifact)
        object.__setattr__(self, "authority", authority)
        object.__setattr__(self, "checks", typed_checks)
        object.__setattr__(self, "supports", typed_supports)
        object.__setattr__(self, "candidate_binding", binding)
        object.__setattr__(self, "manifest", manifest)
        object.__setattr__(self, "candidate_binding_id", binding.candidate_binding_id)
        object.__setattr__(
            self, "bound_gate_evidence_id", canonical_sha256_id(self.identity_payload())
        )

    @property
    def semantic_pass(self) -> bool:
        self.validate_identity()
        return _gate_semantic_pass(
            artifact=self.artifact,
            checks=self.checks,
            supports=self.supports,
            binding=self.candidate_binding,
            manifest=self.manifest,
        )

    @property
    def eligible(self) -> bool:
        self.validate_identity()
        return (
            self.semantic_pass
            and self.artifact.execution is EvidenceExecution.EXECUTED
            and self.artifact.origin is GateEvidenceOrigin.RETAINED_EXECUTED_EVIDENCE
            and self.artifact.classification is EvidenceClassification.SHAREABLE
            and (self.authority is None or self.authority.eligible)
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "artifact": self.artifact.canonical_payload(),
            "authority": None if self.authority is None else self.authority.canonical_payload(),
            "candidate_binding_id": self.candidate_binding_id,
            "checks": [item.canonical_payload() for item in self.checks],
            "record": self.record.canonical_payload(),
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate_identity()
        return {"bound_gate_evidence_id": self.bound_gate_evidence_id, **self.identity_payload()}

    def validate_identity(self) -> None:
        self.candidate_binding.validate()
        self.artifact.validate()
        if self.authority is not None:
            self.authority.validate()
        _validate_artifact_binding(
            record=self.record,
            artifact=self.artifact,
            authority=self.authority,
            checks=self.checks,
            supports=self.supports,
            binding=self.candidate_binding,
            manifest=self.manifest,
        )
        if (
            self.candidate_binding_id != self.candidate_binding.candidate_binding_id
            or self.bound_gate_evidence_id != canonical_sha256_id(self.identity_payload())
        ):
            raise _error("RELEASE_BOUND_GATE_IDENTITY_INVALID", "bound_gate_evidence_id")

    def validate(self, binding: ReleaseCandidateBinding, manifest: ReleaseManifest) -> None:
        self.validate_identity()
        if self.candidate_binding_id != binding.candidate_binding_id:
            raise _error("RELEASE_BOUND_GATE_REPLAY", self.record.gate.value)
        _validate_artifact_binding(
            record=self.record,
            artifact=self.artifact,
            authority=self.authority,
            checks=self.checks,
            supports=self.supports,
            binding=binding,
            manifest=manifest,
        )


@dataclass(frozen=True, slots=True, init=False)
class BoundReleaseReadinessEvidence:
    """Complete gate inventory bound to one manifest and exact final bundle."""

    index: ReleaseReadinessEvidence
    candidate_binding: ReleaseCandidateBinding
    manifest: ReleaseManifest
    records: tuple[BoundGateEvidence, ...]
    bound_readiness_id: str

    def __init__(
        self,
        *,
        index: ReleaseReadinessEvidence,
        candidate_binding: ReleaseCandidateBinding,
        manifest: ReleaseManifest,
        records: object,
    ) -> None:
        if (
            type(index) is not ReleaseReadinessEvidence
            or type(candidate_binding) is not ReleaseCandidateBinding
        ):
            raise _error("RELEASE_BOUND_READINESS_INVALID", "evidence")
        if type(manifest) is not ReleaseManifest or type(records) not in {tuple, list}:
            raise _error("RELEASE_BOUND_READINESS_INVALID", "records")
        values = tuple(cast(Sequence[object], records))
        if any(type(item) is not BoundGateEvidence for item in values):
            raise _error("RELEASE_BOUND_READINESS_INVALID", "records")
        typed = cast(tuple[BoundGateEvidence, ...], values)
        if tuple(item.record.gate for item in typed) != tuple(ReleaseReadinessGate):
            raise _error("RELEASE_BOUND_READINESS_INVALID", "records")
        object.__setattr__(self, "index", index)
        object.__setattr__(self, "candidate_binding", candidate_binding)
        object.__setattr__(self, "manifest", manifest)
        object.__setattr__(self, "records", typed)
        object.__setattr__(self, "bound_readiness_id", canonical_sha256_id(self.identity_payload()))
        self.validate()

    def record(self, gate: ReleaseReadinessGate) -> BoundGateEvidence:
        self.validate()
        return self.records[tuple(ReleaseReadinessGate).index(gate)]

    def identity_payload(self) -> dict[str, object]:
        return {
            "candidate_binding": self.candidate_binding.canonical_payload(),
            "contract_id": RELEASE_BOUND_READINESS_CONTRACT_V1,
            "index": self.index.canonical_payload(),
            "records": [item.canonical_payload() for item in self.records],
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"bound_readiness_id": self.bound_readiness_id, **self.identity_payload()}

    def validate(self) -> None:
        self.candidate_binding.validate()
        if self.manifest.release_manifest_id != self.candidate_binding.release_manifest_id:
            raise _error("RELEASE_BOUND_READINESS_INVALID", "manifest")
        if tuple(item.record for item in self.records) != self.index.records:
            raise _error("RELEASE_BOUND_READINESS_INVALID", "index")
        for item in self.records:
            item.validate(self.candidate_binding, self.manifest)
        if self.bound_readiness_id != canonical_sha256_id(self.identity_payload()):
            raise _error("RELEASE_BOUND_READINESS_IDENTITY_INVALID", "bound_readiness_id")


@dataclass(frozen=True, slots=True)
class GitSourceObservation:
    """Non-sensitive facts obtained exclusively through read-only Git/source reads."""

    project_version: str
    requested_version: str
    release_tag: str
    source_commit: str
    source_commit_exists: bool
    checkout_at_source_commit: bool
    tag_exists: bool
    tag_resolves_to_source: bool
    worktree_clean: bool

    def __post_init__(self) -> None:
        if (
            type(self.project_version) is not str
            or type(self.requested_version) is not str
            or _RC_VERSION.fullmatch(self.requested_version) is None
            or type(self.release_tag) is not str
            or _RC_TAG.fullmatch(self.release_tag) is None
            or type(self.source_commit) is not str
            or _COMMIT.fullmatch(self.source_commit) is None
            or any(
                type(value) is not bool
                for value in (
                    self.source_commit_exists,
                    self.checkout_at_source_commit,
                    self.tag_exists,
                    self.tag_resolves_to_source,
                    self.worktree_clean,
                )
            )
        ):
            raise _error("RELEASE_PREFLIGHT_SOURCE_INVALID", "source")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "checkout_at_source_commit": self.checkout_at_source_commit,
            "project_version": self.project_version,
            "release_tag": self.release_tag,
            "requested_version": self.requested_version,
            "source_commit": self.source_commit,
            "source_commit_exists": self.source_commit_exists,
            "tag_exists": self.tag_exists,
            "tag_resolves_to_source": self.tag_resolves_to_source,
            "worktree_clean": self.worktree_clean,
        }


@dataclass(frozen=True, slots=True, init=False)
class ReleasePreflight:
    """Derived source and bound-artifact disposition; no status input is accepted."""

    source: GitSourceObservation
    candidate_binding: ReleaseCandidateBinding | None
    bundle_id: str | None
    evidence: BoundReleaseReadinessEvidence | None
    blockers: tuple[ReleaseReadinessBlocker, ...]
    local_ready: bool
    release_eligible: bool
    publication_complete: bool
    preflight_id: str

    def __init__(
        self,
        *,
        source: object,
        candidate_binding: object = None,
        evidence: object = None,
    ) -> None:
        if type(source) is not GitSourceObservation:
            raise _error("RELEASE_PREFLIGHT_SOURCE_INVALID", "source")
        if (candidate_binding is None) != (evidence is None):
            raise _error("RELEASE_PREFLIGHT_BINDING_INVALID", "evidence")
        if candidate_binding is not None and (
            type(candidate_binding) is not ReleaseCandidateBinding
            or type(evidence) is not BoundReleaseReadinessEvidence
        ):
            raise _error("RELEASE_PREFLIGHT_BINDING_INVALID", "evidence")
        binding = candidate_binding
        bound = cast(BoundReleaseReadinessEvidence | None, evidence)
        blockers, local_ready, eligible, publication = _derive_preflight_state(
            source, binding, bound
        )
        object.__setattr__(self, "source", source)
        object.__setattr__(self, "candidate_binding", binding)
        object.__setattr__(self, "bundle_id", None if binding is None else binding.bundle_id)
        object.__setattr__(self, "evidence", bound)
        object.__setattr__(self, "blockers", blockers)
        object.__setattr__(self, "local_ready", local_ready)
        object.__setattr__(self, "release_eligible", eligible)
        object.__setattr__(self, "publication_complete", publication)
        object.__setattr__(self, "preflight_id", canonical_sha256_id(self.identity_payload()))

    def identity_payload(self) -> dict[str, object]:
        return {
            "blockers": [item.value for item in self.blockers],
            "bundle_id": self.bundle_id,
            "candidate_binding": (
                None
                if self.candidate_binding is None
                else self.candidate_binding.canonical_payload()
            ),
            "contract_id": RELEASE_PREFLIGHT_CONTRACT_V1,
            "evidence": None if self.evidence is None else self.evidence.canonical_payload(),
            "local_ready": self.local_ready,
            "publication_complete": self.publication_complete,
            "release_eligible": self.release_eligible,
            "source": self.source.canonical_payload(),
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"preflight_id": self.preflight_id, **self.identity_payload()}

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())

    def validate(self) -> None:
        blockers, local_ready, eligible, publication = _derive_preflight_state(
            self.source, self.candidate_binding, self.evidence
        )
        if (
            self.bundle_id
            != (None if self.candidate_binding is None else self.candidate_binding.bundle_id)
            or self.blockers != blockers
            or self.local_ready != local_ready
            or self.release_eligible != eligible
            or self.publication_complete != publication
            or self.preflight_id != canonical_sha256_id(self.identity_payload())
        ):
            raise _error("RELEASE_PREFLIGHT_IDENTITY_INVALID", "preflight")


def _derive_preflight_state(
    source: GitSourceObservation,
    binding: ReleaseCandidateBinding | None,
    evidence: BoundReleaseReadinessEvidence | None,
) -> tuple[tuple[ReleaseReadinessBlocker, ...], bool, bool, bool]:
    blockers: list[ReleaseReadinessBlocker] = []
    source_checks = (
        (
            source.project_version == source.requested_version,
            ReleaseReadinessBlocker.PACKAGE_VERSION_MISMATCH,
        ),
        (source.source_commit_exists, ReleaseReadinessBlocker.SOURCE_COMMIT_MISSING),
        (source.checkout_at_source_commit, ReleaseReadinessBlocker.CHECKOUT_COMMIT_MISMATCH),
        (source.tag_exists, ReleaseReadinessBlocker.EXACT_TAG_MISSING),
        (source.tag_resolves_to_source, ReleaseReadinessBlocker.TAG_RESOLUTION_MISMATCH),
        (source.worktree_clean, ReleaseReadinessBlocker.WORKTREE_DIRTY),
    )
    blockers.extend(blocker for passed, blocker in source_checks if not passed)
    if binding is not None:
        binding.validate()
        if evidence is None:
            raise _error("RELEASE_PREFLIGHT_BINDING_INVALID", "evidence")
        evidence.validate()
        if evidence.candidate_binding.candidate_binding_id != binding.candidate_binding_id:
            raise _error("RELEASE_PREFLIGHT_BINDING_INVALID", "candidate_binding")
        if (
            binding.python_version != source.requested_version
            or binding.release_tag != source.release_tag
            or binding.source_commit != source.source_commit
        ):
            blockers.append(ReleaseReadinessBlocker.BUNDLE_SOURCE_MISMATCH)
        if binding.manifest_eligibility is not ReleaseEligibility.ELIGIBLE:
            blockers.append(ReleaseReadinessBlocker.BUNDLE_MANIFEST_INELIGIBLE)
    blockers.extend(
        _GATE_BLOCKER[gate]
        for gate in ReleaseReadinessGate
        if evidence is None or not evidence.record(gate).eligible
    )
    external = {
        ReleaseReadinessBlocker.MATRIX_EVIDENCE_MISSING,
        ReleaseReadinessBlocker.PROVIDER_EVIDENCE_MISSING,
        ReleaseReadinessBlocker.LEGAL_EVIDENCE_MISSING,
        ReleaseReadinessBlocker.INDEPENDENT_AUDIT_MISSING,
        ReleaseReadinessBlocker.PUBLICATION_EVIDENCE_MISSING,
    }
    local_ready = not any(blocker not in external for blocker in blockers)
    candidate = not any(
        blocker is not ReleaseReadinessBlocker.PUBLICATION_EVIDENCE_MISSING for blocker in blockers
    )
    publication = (
        candidate
        and evidence is not None
        and evidence.record(ReleaseReadinessGate.PUBLICATION).eligible
    )
    return tuple(blockers), local_ready, candidate, publication


def _git(project_root: Path, arguments: Sequence[str]) -> tuple[bool, str]:
    environment = os.environ.copy()
    environment["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        result = subprocess.run(
            ("git", "-C", os.fspath(project_root), "--no-optional-locks", *arguments),
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="strict",
            env=environment,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise _error("RELEASE_PREFLIGHT_GIT_FAILED", "git") from None
    return result.returncode == 0, result.stdout.strip()


def _project_version(project_root: Path) -> str:
    path = project_root / "pyproject.toml"
    try:
        metadata = tomllib.loads(_read_regular(path, field="pyproject.toml").decode("utf-8"))
        project = metadata["project"]
        version = project["version"]
    except (KeyError, TypeError, UnicodeError, tomllib.TOMLDecodeError):
        raise _error("RELEASE_PREFLIGHT_METADATA_INVALID", "project.version") from None
    if type(version) is not str:
        raise _error("RELEASE_PREFLIGHT_METADATA_INVALID", "project.version")
    return version


def _bound_readiness_evidence(
    bundle_root: Path,
    bundle: ValidatedReleaseBundle,
) -> BoundReleaseReadinessEvidence:
    files = _manifest_file_map(bundle.manifest)
    readiness_file = files.get(RELEASE_READINESS_EVIDENCE_PATH)
    classifications = {
        file.relative_path: component.classification
        for component in bundle.manifest.components
        for file in component.files
    }
    if (
        readiness_file is None
        or classifications.get(RELEASE_READINESS_EVIDENCE_PATH)
        is not EvidenceClassification.SHAREABLE
    ):
        raise _error("RELEASE_PREFLIGHT_EVIDENCE_NOT_IN_BUNDLE", "readiness_evidence")
    content = _read_regular(
        bundle_root / PurePosixPath(RELEASE_READINESS_EVIDENCE_PATH),
        field=RELEASE_READINESS_EVIDENCE_PATH,
    )
    if _sha256_id(content) != readiness_file.content_digest:
        raise _error("RELEASE_PREFLIGHT_EVIDENCE_DIGEST_MISMATCH", "readiness_evidence")
    index = parse_release_readiness_evidence(content)

    def member(path: str, digest: str, *, field: str) -> bytes:
        referenced = files.get(path)
        if (
            referenced is None
            or classifications.get(path) is not EvidenceClassification.SHAREABLE
            or referenced.content_digest != digest
            or _inventory_map(bundle.candidate_binding).get(path) != digest
        ):
            raise _error("RELEASE_PREFLIGHT_EVIDENCE_DIGEST_MISMATCH", field)
        member_content = _read_regular(bundle_root / PurePosixPath(path), field=path)
        if _sha256_id(member_content) != digest:
            raise _error("RELEASE_PREFLIGHT_EVIDENCE_DIGEST_MISMATCH", field)
        return member_content

    bound_records: list[BoundGateEvidence] = []
    for record in index.records:
        artifact = parse_release_gate_artifact(
            member(
                record.artifact_reference,
                record.artifact_digest,
                field=record.gate.value,
            )
        )
        if artifact.gate_artifact_id != record.artifact_id:
            raise _error("RELEASE_GATE_BINDING_INVALID", record.gate.value)
        observations = _parse_gate_observations(artifact.gate, artifact.observations)
        checks = tuple(
            parse_release_gate_check_evidence(
                member(
                    item.evidence_reference,
                    item.evidence_digest,
                    field=f"{record.gate.value}.{item.code}",
                )
            )
            for item in observations.checks
        )
        supports = tuple(
            tuple(
                BundlePayload(
                    relative_path=subject.relative_path,
                    content=member(
                        subject.relative_path,
                        subject.content_digest,
                        field=f"{record.gate.value}.{check.check_code}.subject",
                    ),
                )
                for subject in check.subjects
            )
            for check in checks
        )
        authority = (
            None
            if record.authority_reference is None or record.authority_digest is None
            else parse_release_gate_authority(
                member(
                    record.authority_reference,
                    record.authority_digest,
                    field=f"{record.gate.value}.authority",
                )
            )
        )
        bound_records.append(
            BoundGateEvidence(
                record=record,
                artifact=artifact,
                authority=authority,
                checks=checks,
                supports=supports,
                binding=bundle.candidate_binding,
                manifest=bundle.manifest,
            )
        )
    return BoundReleaseReadinessEvidence(
        index=index,
        candidate_binding=bundle.candidate_binding,
        manifest=bundle.manifest,
        records=tuple(bound_records),
    )


def release_preflight(
    *,
    project_root: Path,
    requested_version: str,
    release_tag: str,
    source_commit: str,
    bundle_root: Path | None = None,
) -> ReleasePreflight:
    """Inspect local Git/source state without mutation, network, providers, or inference."""

    if (
        not isinstance(project_root, Path)
        or not project_root.is_absolute()
        or (bundle_root is not None and not isinstance(bundle_root, Path))
        or type(requested_version) is not str
        or type(release_tag) is not str
        or type(source_commit) is not str
        or (version_match := _RC_VERSION.fullmatch(requested_version)) is None
        or (tag_match := _RC_TAG.fullmatch(release_tag)) is None
        or version_match.group(1) != tag_match.group(1)
        or _COMMIT.fullmatch(source_commit) is None
    ):
        raise _error("RELEASE_PREFLIGHT_REQUEST_INVALID", "request")
    try:
        root = project_root.resolve(strict=True)
    except OSError:
        raise _error("RELEASE_PREFLIGHT_ROOT_INVALID", "project_root") from None
    root_ok, git_root = _git(root, ("rev-parse", "--show-toplevel"))
    try:
        resolved_git_root = Path(git_root).resolve(strict=True)
    except OSError:
        resolved_git_root = Path()
    if not root_ok or resolved_git_root != root:
        raise _error("RELEASE_PREFLIGHT_ROOT_INVALID", "project_root")
    project_version = _project_version(root)
    validated_bundle: ValidatedReleaseBundle | None = None
    evidence: BoundReleaseReadinessEvidence | None = None
    if bundle_root is not None:
        try:
            checked_bundle_root = bundle_root.resolve(strict=True)
        except OSError:
            raise _error("RELEASE_PREFLIGHT_BUNDLE_INVALID", "bundle_root") from None
        validated_bundle = validate_release_bundle(checked_bundle_root)
        evidence = _bound_readiness_evidence(checked_bundle_root, validated_bundle)
    commit_exists, resolved_commit = _git(
        root, ("rev-parse", "--verify", f"{source_commit}^{{commit}}")
    )
    commit_exists = commit_exists and resolved_commit == source_commit
    head_ok, head = _git(root, ("rev-parse", "--verify", "HEAD^{commit}"))
    checkout_at_source = head_ok and head == source_commit
    tag_exists, resolved_tag = _git(
        root, ("rev-parse", "--verify", f"refs/tags/{release_tag}^{{commit}}")
    )
    tag_resolves = tag_exists and resolved_tag == source_commit
    status_ok, status_output = _git(root, ("status", "--porcelain=v1", "--untracked-files=all"))
    if not status_ok:
        raise _error("RELEASE_PREFLIGHT_GIT_FAILED", "status")
    source = GitSourceObservation(
        project_version=project_version,
        requested_version=requested_version,
        release_tag=release_tag,
        source_commit=source_commit,
        source_commit_exists=commit_exists,
        checkout_at_source_commit=checkout_at_source,
        tag_exists=tag_exists,
        tag_resolves_to_source=tag_resolves,
        worktree_clean=not status_output,
    )
    return ReleasePreflight(
        source=source,
        candidate_binding=(
            None if validated_bundle is None else validated_bundle.candidate_binding
        ),
        evidence=evidence,
    )


def _absolute_path(value: str) -> Path:
    return Path(value).resolve()


def _main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m equity_risk_engine.release.bundle")
    subparsers = parser.add_subparsers(dest="command", required=True)
    preflight = subparsers.add_parser("preflight")
    preflight.add_argument("--project-root", required=True, type=_absolute_path)
    preflight.add_argument("--requested-version", required=True)
    preflight.add_argument("--release-tag", required=True)
    preflight.add_argument("--source-commit", required=True)
    preflight.add_argument("--bundle-root", type=_absolute_path)
    arguments = parser.parse_args(argv)
    result = release_preflight(
        project_root=arguments.project_root,
        requested_version=arguments.requested_version,
        release_tag=arguments.release_tag,
        source_commit=arguments.source_commit,
        bundle_root=arguments.bundle_root,
    )
    sys.stdout.buffer.write(result.canonical_bytes() + b"\n")
    return 0


__all__ = [
    "MAX_BUNDLE_FILE_BYTES",
    "MAX_BUNDLE_FILE_COUNT",
    "RELEASE_BUNDLE_CONTRACT_V1",
    "RELEASE_BOUND_READINESS_CONTRACT_V1",
    "RELEASE_CANDIDATE_BINDING_CONTRACT_V1",
    "RELEASE_CANDIDATE_SCOPE_CONTRACT_V1",
    "RELEASE_GATE_ARTIFACT_CONTRACT_V1",
    "RELEASE_GATE_AUTHORITY_CONTRACT_V1",
    "RELEASE_GATE_CHECK_EVIDENCE_CONTRACT_V1",
    "RELEASE_PREFLIGHT_CONTRACT_V1",
    "RELEASE_READINESS_EVIDENCE_CONTRACT_V1",
    "RELEASE_READINESS_EVIDENCE_PATH",
    "SUPPORTED_RELEASE_MATRIX_CELLS",
    "BoundGateEvidence",
    "BoundReleaseReadinessEvidence",
    "BundleChecksum",
    "BundlePayload",
    "GateAuthorityDecision",
    "GateAuthorityOrigin",
    "GateAuthorityScope",
    "GateEvidenceOrigin",
    "GitSourceObservation",
    "ReleaseBundleError",
    "ReleaseCandidateBinding",
    "ReleaseGateArtifact",
    "ReleaseGateAuthority",
    "ReleaseGateCheckEvidence",
    "ReleasePreflight",
    "ReleaseReadinessBlocker",
    "ReleaseReadinessEvidence",
    "ReleaseReadinessGate",
    "RetainedGateEvidence",
    "ValidatedReleaseBundle",
    "assemble_release_bundle",
    "derive_candidate_scope_id",
    "parse_release_gate_artifact",
    "parse_release_gate_authority",
    "parse_release_gate_check_evidence",
    "parse_release_manifest",
    "parse_release_readiness_evidence",
    "release_preflight",
    "validate_release_bundle",
]


if __name__ == "__main__":
    raise SystemExit(_main())
