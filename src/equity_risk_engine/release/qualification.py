"""M7-002 distribution, lock, runtime, asset, and supported-matrix evidence."""

from __future__ import annotations

import argparse
import base64
import csv
import io
import json
import math
import platform
import re
import stat
import sys
import sysconfig
import tarfile
import tomllib
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from email.parser import BytesParser
from email.policy import compat32
from enum import StrEnum
from hashlib import sha256
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as distribution_version
from pathlib import Path, PurePosixPath
from typing import Final, cast

from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.release.contracts import EvidenceStatus

DISTRIBUTION_QUALIFICATION_CONTRACT_V1: Final = "DISTRIBUTION_QUALIFICATION_CONTRACT_V1"
SUPPORTED_MATRIX_CONTRACT_V1: Final = "SUPPORTED_RELEASE_MATRIX_V1"

SUPPORTED_PYTHON_VERSIONS: Final = ("3.11", "3.12", "3.13", "3.14")
PYTHON_MANAGER_VERSION: Final = "0.12.1"
BUILD_BACKEND: Final = "hatchling.build"
BUILD_BACKEND_VERSION: Final = "1.31.0"
NODE_VERSION: Final = "24.18.1"
NPM_VERSION: Final = "11.16.0"
PLAYWRIGHT_VERSION: Final = "1.62.1"
RESOLUTION_CUTOFF: Final = "2026-08-02T00:00:00Z"

MAX_ARCHIVE_FILE_COUNT: Final = 10_000
MAX_ARCHIVE_MEMBER_BYTES: Final = 32 * 1024 * 1024
MAX_ARCHIVE_TOTAL_BYTES: Final = 256 * 1024 * 1024
MAX_ARCHIVE_COMPRESSION_RATIO: Final = 250

_SHA256_ID = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,299}$", re.ASCII)
_NORMALIZED_NAME = re.compile(r"[-_.]+", re.ASCII)
_REQUIREMENT_NAME = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(.*)$", re.ASCII)
_DIST_INFO = re.compile(
    r"^equity_risk_engine-([0-9]+(?:\.[0-9]+)*(?:rc[1-9][0-9]*)?)\.dist-info/(.+)$",
    re.ASCII,
)
_SDIST_ROOT = re.compile(
    r"^equity_risk_engine-([0-9]+(?:\.[0-9]+)*(?:rc[1-9][0-9]*)?)$",
    re.ASCII,
)
_EXECUTABLE_REMOTE_RESOURCE = re.compile(
    rb"(?:fetch|import)\(\s*['\"`]https?://|(?:new\s+)?WebSocket\(\s*['\"`]wss?://",
    re.ASCII,
)
_CSS_REMOTE_RESOURCE = re.compile(
    rb"(?:@import\s+|url\(\s*)['\"]?(?:https?:)?//",
    re.ASCII,
)

_PROHIBITED_PARTS: Final = frozenset(
    {
        ".git",
        ".hg",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".svn",
        ".venv",
        "__pycache__",
        "node_modules",
        "playwright-report",
        "release-evidence",
        "test-results",
        "venv",
    }
)
_PROHIBITED_NAMES: Final = frozenset(
    {
        ".ds_store",
        ".env",
        "credentials.json",
        "id_dsa",
        "id_ed25519",
        "id_rsa",
        "secrets.json",
    }
)
_PROHIBITED_SUFFIXES: Final = frozenset({".key", ".map", ".pem", ".pyc", ".pyo"})


class QualificationError(ValueError):
    """Stable fail-closed M7-002 qualification failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: str, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> QualificationError:
    return QualificationError(code, field=field)


def _identifier(value: object, *, field: str) -> str:
    if type(value) is not str or _IDENTIFIER.fullmatch(value) is None:
        raise _error("QUALIFICATION_IDENTIFIER_INVALID", field)
    return value


def _digest(value: object, *, field: str) -> str:
    if type(value) is not str or _SHA256_ID.fullmatch(value) is None:
        raise _error("QUALIFICATION_DIGEST_INVALID", field)
    return value


def _python_specifier(value: object) -> str:
    if type(value) is not str:
        raise _error("DISTRIBUTION_METADATA_INVALID", "requires_python")
    parts = tuple(sorted(part.strip() for part in value.split(",")))
    if not parts or any(not part for part in parts):
        raise _error("DISTRIBUTION_METADATA_INVALID", "requires_python")
    return ",".join(parts)


def _sha256_id(content: bytes) -> str:
    return f"sha256-{sha256(content).hexdigest()}"


def _regular_file(path: Path, *, field: str) -> Path:
    if not isinstance(path, Path) or not path.is_absolute():
        raise _error("QUALIFICATION_PATH_INVALID", field)
    try:
        metadata = path.lstat()
    except OSError:
        raise _error("QUALIFICATION_FILE_MISSING", field) from None
    if not stat.S_ISREG(metadata.st_mode) or path.is_symlink():
        raise _error("QUALIFICATION_FILE_UNSAFE", field)
    return path


def _safe_archive_path(value: str, *, directory: bool = False) -> str:
    candidate = value[:-1] if directory and value.endswith("/") else value
    if (
        not candidate
        or "\\" in candidate
        or "\x00" in candidate
        or any(ord(character) < 32 or ord(character) == 127 for character in candidate)
    ):
        raise _error("DISTRIBUTION_PATH_INVALID", "archive_member")
    path = PurePosixPath(candidate)
    if (
        path.is_absolute()
        or path.as_posix() != candidate
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise _error("DISTRIBUTION_PATH_INVALID", "archive_member")
    if path.parts[0].endswith(":"):
        raise _error("DISTRIBUTION_PATH_INVALID", "archive_member")
    folded_parts = tuple(part.casefold() for part in path.parts)
    if any(part in _PROHIBITED_PARTS for part in folded_parts):
        raise _error("DISTRIBUTION_FILE_PROHIBITED", "archive_member")
    name = folded_parts[-1]
    if name in _PROHIBITED_NAMES or any(name.endswith(suffix) for suffix in _PROHIBITED_SUFFIXES):
        raise _error("DISTRIBUTION_FILE_PROHIBITED", "archive_member")
    if len(path.parts) >= 3 and folded_parts[-3:-1] == ("data", "raw") and name != ".gitkeep":
        raise _error("DISTRIBUTION_LICENSED_RAW_PROHIBITED", "archive_member")
    return candidate


def _decode_json(content: bytes, *, field: str) -> object:
    def reject_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = value
        return result

    def reject_constant(value: str) -> None:
        raise ValueError(value)

    try:
        return json.loads(
            content,
            object_pairs_hook=reject_duplicates,
            parse_constant=reject_constant,
        )
    except (UnicodeError, json.JSONDecodeError, ValueError):
        raise _error("QUALIFICATION_JSON_INVALID", field) from None


@dataclass(frozen=True, slots=True, init=False)
class QualifiedFile:
    """One safe regular file identified by exact bytes."""

    relative_path: str
    size_bytes: int
    content_digest: str

    def __init__(
        self,
        *,
        relative_path: object,
        size_bytes: object,
        content_digest: object,
    ) -> None:
        if type(relative_path) is not str:
            raise _error("QUALIFICATION_FILE_INVALID", "relative_path")
        checked_path = _safe_archive_path(relative_path)
        if type(size_bytes) is not int or not 0 <= size_bytes <= MAX_ARCHIVE_MEMBER_BYTES:
            raise _error("QUALIFICATION_FILE_INVALID", "size_bytes")
        object.__setattr__(self, "relative_path", checked_path)
        object.__setattr__(self, "size_bytes", size_bytes)
        object.__setattr__(self, "content_digest", _digest(content_digest, field="content_digest"))

    @classmethod
    def from_content(cls, relative_path: str, content: bytes) -> QualifiedFile:
        return cls(
            relative_path=relative_path,
            size_bytes=len(content),
            content_digest=_sha256_id(content),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "content_digest": self.content_digest,
            "relative_path": self.relative_path,
            "size_bytes": self.size_bytes,
        }


@dataclass(frozen=True, slots=True)
class SupportedPythonCell:
    """One exact standard-GIL CPython/platform acceptance cell."""

    runner_image: str
    operating_system: str
    architecture: str
    python_version: str

    @property
    def cell_id(self) -> str:
        return (
            f"cpython-{self.python_version}-{self.operating_system.casefold()}-"
            f"{self.architecture.casefold()}"
        )

    def canonical_payload(self) -> dict[str, str]:
        return {
            "architecture": self.architecture,
            "cell_id": self.cell_id,
            "gil_mode": "STANDARD_GIL",
            "implementation": "CPython",
            "operating_system": self.operating_system,
            "python_version": self.python_version,
            "runner_image": self.runner_image,
        }


SUPPORTED_PYTHON_MATRIX: Final = tuple(
    SupportedPythonCell(runner, operating_system, architecture, python_version)
    for runner, operating_system, architecture in (
        ("macos-15", "Darwin", "arm64"),
        ("ubuntu-24.04", "Linux", "x86_64"),
    )
    for python_version in SUPPORTED_PYTHON_VERSIONS
)


@dataclass(frozen=True, slots=True)
class NodeBrowserCell:
    """The exact Linux Node and three-engine browser acceptance cell."""

    runner_image: str = "ubuntu-24.04"
    operating_system: str = "Linux"
    architecture: str = "x86_64"
    node_version: str = NODE_VERSION
    npm_version: str = NPM_VERSION
    playwright_version: str = PLAYWRIGHT_VERSION
    chromium_revision: int = 1234
    firefox_revision: int = 1538
    webkit_revision: int = 2336

    @property
    def cell_id(self) -> str:
        return "node-browser-linux-x86_64"

    def canonical_payload(self) -> dict[str, object]:
        return {
            "architecture": self.architecture,
            "browsers": {
                "chromium": {"revision": self.chromium_revision, "version": "151.0.7922.34"},
                "firefox": {"revision": self.firefox_revision, "version": "153"},
                "webkit": {"revision": self.webkit_revision, "version": "26.5"},
            },
            "cell_id": self.cell_id,
            "node_version": self.node_version,
            "npm_version": self.npm_version,
            "operating_system": self.operating_system,
            "playwright_version": self.playwright_version,
            "runner_image": self.runner_image,
        }


NODE_BROWSER_MATRIX_CELL: Final = NodeBrowserCell()
SUPPORTED_MATRIX_CONTRACT_ID: Final = canonical_sha256_id(
    {
        "contract_id": SUPPORTED_MATRIX_CONTRACT_V1,
        "node_browser_cell": NODE_BROWSER_MATRIX_CELL.canonical_payload(),
        "python_cells": [cell.canonical_payload() for cell in SUPPORTED_PYTHON_MATRIX],
    }
)


class DistributionKind(StrEnum):
    """The two exact Python distribution forms required for Release 1."""

    WHEEL = "WHEEL"
    SDIST = "SDIST"


@dataclass(frozen=True, slots=True, init=False)
class PythonDistributionMetadata:
    """Canonical core metadata shared by the wheel and sdist."""

    name: str
    version: str
    requires_python: str
    requires_dist: tuple[str, ...]

    def __init__(
        self,
        *,
        name: object,
        version: object,
        requires_python: object,
        requires_dist: object,
    ) -> None:
        if type(name) is not str or _normalize_name(name) != "equity-risk-engine":
            raise _error("DISTRIBUTION_METADATA_INVALID", "name")
        if type(version) is not str or not version:
            raise _error("DISTRIBUTION_METADATA_INVALID", "version")
        checked_requires_python = _python_specifier(requires_python)
        if type(requires_dist) not in {list, tuple}:
            raise _error("DISTRIBUTION_METADATA_INVALID", "requires_dist")
        checked = tuple(cast(Sequence[object], requires_dist))
        if any(type(item) is not str for item in checked):
            raise _error("DISTRIBUTION_METADATA_INVALID", "requires_dist")
        normalized = tuple(sorted(_normalize_requirement(cast(str, item)) for item in checked))
        if normalized != tuple(sorted(set(normalized))):
            raise _error("DISTRIBUTION_METADATA_INVALID", "requires_dist")
        object.__setattr__(self, "name", "equity-risk-engine")
        object.__setattr__(self, "version", version)
        object.__setattr__(self, "requires_python", checked_requires_python)
        object.__setattr__(self, "requires_dist", normalized)

    def canonical_payload(self) -> dict[str, object]:
        return {
            "name": self.name,
            "requires_dist": list(self.requires_dist),
            "requires_python": self.requires_python,
            "version": self.version,
        }


@dataclass(frozen=True, slots=True)
class DistributionArchiveEvidence:
    """Validated exact distribution bytes and safe content inventory."""

    kind: DistributionKind
    archive_filename: str
    archive_digest: str
    metadata: PythonDistributionMetadata
    files: tuple[QualifiedFile, ...]
    schema_digests: tuple[tuple[str, str], ...]
    inventory_id: str

    def canonical_payload(self) -> dict[str, object]:
        return {
            "archive_digest": self.archive_digest,
            "archive_filename": self.archive_filename,
            "files": [item.canonical_payload() for item in self.files],
            "inventory_id": self.inventory_id,
            "kind": self.kind.value,
            "metadata": self.metadata.canonical_payload(),
            "schema_digests": [list(item) for item in self.schema_digests],
        }

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())


@dataclass(frozen=True, slots=True)
class ProjectLockEvidence:
    """Exact mutually consistent Python/Node manifests, locks, and selectors."""

    project_name: str
    project_version: str
    requires_python: str
    python_manager_version: str
    build_backend: str
    build_backend_version: str
    node_version: str
    npm_version: str
    files: tuple[QualifiedFile, ...]
    lock_evidence_id: str

    def canonical_payload(self) -> dict[str, object]:
        return {
            "build_backend": self.build_backend,
            "build_backend_version": self.build_backend_version,
            "files": [item.canonical_payload() for item in self.files],
            "lock_evidence_id": self.lock_evidence_id,
            "node_version": self.node_version,
            "npm_version": self.npm_version,
            "project_name": self.project_name,
            "project_version": self.project_version,
            "python_manager_version": self.python_manager_version,
            "requires_python": self.requires_python,
        }

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())


@dataclass(frozen=True, slots=True)
class RuntimeEnvironmentEvidence:
    """Non-sensitive standard-GIL runtime and numerical build identity."""

    operating_system: str
    operating_system_version: str
    architecture: str
    python_implementation: str
    python_version: str
    python_cache_tag: str
    standard_gil: bool
    numerical_versions: tuple[tuple[str, str], ...]
    blas: tuple[tuple[str, str], ...]
    lapack: tuple[tuple[str, str], ...]
    simd_baseline: tuple[str, ...]
    environment_id: str

    def canonical_payload(self) -> dict[str, object]:
        return {
            "architecture": self.architecture,
            "blas": dict(self.blas),
            "environment_id": self.environment_id,
            "lapack": dict(self.lapack),
            "numerical_versions": dict(self.numerical_versions),
            "operating_system": self.operating_system,
            "operating_system_version": self.operating_system_version,
            "python_cache_tag": self.python_cache_tag,
            "python_implementation": self.python_implementation,
            "python_version": self.python_version,
            "simd_baseline": list(self.simd_baseline),
            "standard_gil": self.standard_gil,
        }

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())


@dataclass(frozen=True, slots=True)
class DashboardAssetEvidence:
    """Closed offline Vite bundle inventory validated by the runtime asset loader."""

    files: tuple[QualifiedFile, ...]
    asset_evidence_id: str

    def canonical_payload(self) -> dict[str, object]:
        return {
            "asset_evidence_id": self.asset_evidence_id,
            "files": [item.canonical_payload() for item in self.files],
            "network_policy": "BUNDLED_SAME_ORIGIN_ONLY",
            "source_maps": "PROHIBITED",
        }

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())


@dataclass(frozen=True, slots=True, init=False)
class MatrixCellEvidence:
    """One retained execution result; the configured cell alone is never a pass."""

    cell_id: str
    status: EvidenceStatus
    result_digest: str
    execution_environment_id: str
    command_id: str
    duration_seconds: float
    retained: bool
    cell_evidence_id: str

    def __init__(
        self,
        *,
        cell_id: object,
        status: object,
        result_digest: object,
        execution_environment_id: object,
        command_id: object,
        duration_seconds: object,
        retained: object,
    ) -> None:
        supported_ids = {cell.cell_id for cell in SUPPORTED_PYTHON_MATRIX} | {
            NODE_BROWSER_MATRIX_CELL.cell_id
        }
        if type(cell_id) is not str or cell_id not in supported_ids:
            raise _error("MATRIX_CELL_UNKNOWN", "cell_id")
        if type(status) is not EvidenceStatus:
            raise _error("MATRIX_EVIDENCE_INVALID", "status")
        if type(duration_seconds) not in {int, float}:
            raise _error("MATRIX_EVIDENCE_INVALID", "duration_seconds")
        checked_duration = float(cast(int | float, duration_seconds))
        if not math.isfinite(checked_duration) or not 0 <= checked_duration < 1e9:
            raise _error("MATRIX_EVIDENCE_INVALID", "duration_seconds")
        if type(retained) is not bool:
            raise _error("MATRIX_EVIDENCE_INVALID", "retained")
        object.__setattr__(self, "cell_id", cell_id)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "result_digest", _digest(result_digest, field="result_digest"))
        object.__setattr__(
            self,
            "execution_environment_id",
            _identifier(execution_environment_id, field="execution_environment_id"),
        )
        object.__setattr__(self, "command_id", _identifier(command_id, field="command_id"))
        object.__setattr__(self, "duration_seconds", checked_duration)
        object.__setattr__(self, "retained", retained)
        object.__setattr__(self, "cell_evidence_id", canonical_sha256_id(self.identity_payload()))

    def identity_payload(self) -> dict[str, object]:
        return {
            "cell_id": self.cell_id,
            "command_id": self.command_id,
            "duration_seconds": self.duration_seconds,
            "execution_environment_id": self.execution_environment_id,
            "result_digest": self.result_digest,
            "retained": self.retained,
            "status": self.status.value,
        }

    def canonical_payload(self) -> dict[str, object]:
        return {"cell_evidence_id": self.cell_evidence_id, **self.identity_payload()}

    @property
    def passed(self) -> bool:
        return self.status is EvidenceStatus.PASSED and self.retained


@dataclass(frozen=True, slots=True, init=False)
class SupportedMatrixEvidence:
    """Exact nine-cell execution evidence with fail-closed completeness."""

    records: tuple[MatrixCellEvidence, ...]
    matrix_evidence_id: str

    def __init__(self, records: object) -> None:
        if type(records) not in {tuple, list}:
            raise _error("MATRIX_EVIDENCE_INVALID", "records")
        checked = tuple(cast(Sequence[object], records))
        if any(type(item) is not MatrixCellEvidence for item in checked):
            raise _error("MATRIX_EVIDENCE_INVALID", "records")
        typed = cast(tuple[MatrixCellEvidence, ...], checked)
        ordered = tuple(sorted(typed, key=lambda item: item.cell_id))
        if len({item.cell_id for item in ordered}) != len(ordered):
            raise _error("MATRIX_EVIDENCE_DUPLICATE", "records")
        object.__setattr__(self, "records", ordered)
        object.__setattr__(self, "matrix_evidence_id", canonical_sha256_id(self.identity_payload()))

    @property
    def required_cell_ids(self) -> tuple[str, ...]:
        return tuple(
            sorted(
                {cell.cell_id for cell in SUPPORTED_PYTHON_MATRIX}
                | {NODE_BROWSER_MATRIX_CELL.cell_id}
            )
        )

    @property
    def missing_cell_ids(self) -> tuple[str, ...]:
        observed = {record.cell_id for record in self.records}
        return tuple(cell_id for cell_id in self.required_cell_ids if cell_id not in observed)

    @property
    def eligible(self) -> bool:
        return not self.missing_cell_ids and all(record.passed for record in self.records)

    def identity_payload(self) -> dict[str, object]:
        return {
            "contract_id": SUPPORTED_MATRIX_CONTRACT_V1,
            "contract_identity": SUPPORTED_MATRIX_CONTRACT_ID,
            "eligible": self.eligible,
            "missing_cell_ids": list(self.missing_cell_ids),
            "records": [record.canonical_payload() for record in self.records],
        }

    def canonical_payload(self) -> dict[str, object]:
        return {"matrix_evidence_id": self.matrix_evidence_id, **self.identity_payload()}

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())

    def require_eligible(self) -> SupportedMatrixEvidence:
        if not self.eligible:
            raise _error("SUPPORTED_MATRIX_INCOMPLETE", "records")
        return self


def _normalize_name(value: str) -> str:
    return _NORMALIZED_NAME.sub("-", value).casefold()


def _normalize_requirement(value: str) -> str:
    collapsed = "".join(value.split())
    match = _REQUIREMENT_NAME.fullmatch(collapsed)
    if match is None:
        raise _error("DISTRIBUTION_METADATA_INVALID", "requires_dist")
    return f"{_normalize_name(match.group(1))}{match.group(2)}"


def _metadata_from_bytes(content: bytes) -> PythonDistributionMetadata:
    try:
        message = BytesParser(policy=compat32).parsebytes(content)
        name = message["Name"]
        version = message["Version"]
        requires_python = message["Requires-Python"]
        requires_dist = tuple(message.get_all("Requires-Dist", []))
    except (UnicodeError, ValueError):
        raise _error("DISTRIBUTION_METADATA_INVALID", "metadata") from None
    return PythonDistributionMetadata(
        name=name,
        version=version,
        requires_python=requires_python,
        requires_dist=requires_dist,
    )


def _archive_entries(path: Path, kind: DistributionKind) -> dict[str, bytes]:
    entries: dict[str, bytes] = {}
    seen_paths: set[str] = set()
    seen_casefolded_paths: set[str] = set()
    total = 0
    if kind is DistributionKind.WHEEL:
        try:
            with zipfile.ZipFile(path) as archive:
                for zip_item in archive.infolist():
                    checked_path = _safe_archive_path(
                        zip_item.filename,
                        directory=zip_item.is_dir(),
                    )
                    if (
                        checked_path in seen_paths
                        or checked_path.casefold() in seen_casefolded_paths
                    ):
                        raise _error("DISTRIBUTION_MEMBER_DUPLICATE", "archive_member")
                    seen_paths.add(checked_path)
                    seen_casefolded_paths.add(checked_path.casefold())
                    mode = zip_item.external_attr >> 16
                    file_type = stat.S_IFMT(mode)
                    if zip_item.is_dir():
                        if file_type not in {0, stat.S_IFDIR}:
                            raise _error("DISTRIBUTION_MEMBER_UNSAFE", "archive_member")
                        continue
                    if file_type not in {0, stat.S_IFREG} or zip_item.flag_bits & 0x1:
                        raise _error("DISTRIBUTION_MEMBER_UNSAFE", "archive_member")
                    if zip_item.file_size > MAX_ARCHIVE_MEMBER_BYTES:
                        raise _error("DISTRIBUTION_SIZE_EXCEEDED", "archive_member")
                    if zip_item.compress_size == 0:
                        if zip_item.file_size != 0:
                            raise _error("DISTRIBUTION_COMPRESSION_INVALID", "archive_member")
                    elif (
                        zip_item.file_size / zip_item.compress_size > MAX_ARCHIVE_COMPRESSION_RATIO
                    ):
                        raise _error("DISTRIBUTION_COMPRESSION_INVALID", "archive_member")
                    content = archive.read(zip_item)
                    if len(content) != zip_item.file_size:
                        raise _error("DISTRIBUTION_MEMBER_TRUNCATED", "archive_member")
                    entries[checked_path] = content
                    total += len(content)
        except (OSError, zipfile.BadZipFile, RuntimeError):
            raise _error("DISTRIBUTION_ARCHIVE_INVALID", "wheel") from None
    else:
        try:
            with tarfile.open(path, mode="r:gz") as archive:
                for tar_item in archive.getmembers():
                    checked_path = _safe_archive_path(
                        tar_item.name,
                        directory=tar_item.isdir(),
                    )
                    if (
                        checked_path in seen_paths
                        or checked_path.casefold() in seen_casefolded_paths
                    ):
                        raise _error("DISTRIBUTION_MEMBER_DUPLICATE", "archive_member")
                    seen_paths.add(checked_path)
                    seen_casefolded_paths.add(checked_path.casefold())
                    if tar_item.isdir():
                        continue
                    if not tar_item.isreg() or tar_item.size > MAX_ARCHIVE_MEMBER_BYTES:
                        code = (
                            "DISTRIBUTION_SIZE_EXCEEDED"
                            if tar_item.isreg()
                            else "DISTRIBUTION_MEMBER_UNSAFE"
                        )
                        raise _error(code, "archive_member")
                    extracted = archive.extractfile(tar_item)
                    if extracted is None:
                        raise _error("DISTRIBUTION_MEMBER_UNSAFE", "archive_member")
                    content = extracted.read(MAX_ARCHIVE_MEMBER_BYTES + 1)
                    if len(content) != tar_item.size:
                        raise _error("DISTRIBUTION_MEMBER_TRUNCATED", "archive_member")
                    entries[checked_path] = content
                    total += len(content)
        except (OSError, tarfile.TarError):
            raise _error("DISTRIBUTION_ARCHIVE_INVALID", "sdist") from None
    if not entries or len(entries) > MAX_ARCHIVE_FILE_COUNT or total > MAX_ARCHIVE_TOTAL_BYTES:
        raise _error("DISTRIBUTION_SIZE_EXCEEDED", "archive")
    regular_paths = set(entries)
    if any(
        any(parent.as_posix() in regular_paths for parent in PurePosixPath(path).parents)
        for path in regular_paths
    ):
        raise _error("DISTRIBUTION_MEMBER_CONFLICT", "archive_member")
    return entries


def _project_configuration(project_root: Path) -> tuple[dict[str, object], dict[str, object]]:
    pyproject_path = _regular_file(project_root / "pyproject.toml", field="pyproject.toml")
    package_path = _regular_file(project_root / "package.json", field="package.json")
    try:
        pyproject = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        raise _error("PROJECT_METADATA_INVALID", "pyproject.toml") from None
    package = _decode_json(package_path.read_bytes(), field="package.json")
    if type(pyproject) is not dict or type(package) is not dict:
        raise _error("PROJECT_METADATA_INVALID", "project")
    return cast(dict[str, object], pyproject), cast(dict[str, object], package)


def _expected_metadata(project_root: Path) -> PythonDistributionMetadata:
    pyproject, _ = _project_configuration(project_root)
    project = pyproject.get("project")
    if type(project) is not dict:
        raise _error("PROJECT_METADATA_INVALID", "project")
    typed = cast(dict[str, object], project)
    return PythonDistributionMetadata(
        name=typed.get("name"),
        version=typed.get("version"),
        requires_python=typed.get("requires-python"),
        requires_dist=typed.get("dependencies"),
    )


def _compare_exact_files(
    *,
    project_root: Path,
    entries: Mapping[str, bytes],
    archive_prefix: str,
    source_prefix: str,
    pattern: str,
) -> None:
    source_root = project_root / source_prefix
    expected = {
        path.relative_to(source_root).as_posix(): path.read_bytes()
        for path in source_root.glob(pattern)
        if path.is_file() and not path.is_symlink()
    }
    if not expected:
        raise _error("DISTRIBUTION_EXPECTATION_EMPTY", source_prefix)
    for relative_path, expected_content in expected.items():
        archived = entries.get(f"{archive_prefix}{relative_path}")
        if archived != expected_content:
            raise _error("DISTRIBUTION_CONTENT_MISMATCH", relative_path)


def _validate_wheel_record(entries: Mapping[str, bytes], *, dist_info_root: str) -> None:
    record_path = f"{dist_info_root}/RECORD"
    record_content = entries.get(record_path)
    if record_content is None:
        raise _error("WHEEL_RECORD_INVALID", "RECORD")
    try:
        rows = list(csv.reader(io.StringIO(record_content.decode("utf-8"), newline="")))
    except (UnicodeError, csv.Error):
        raise _error("WHEEL_RECORD_INVALID", "RECORD") from None
    recorded_paths: set[str] = set()
    for row in rows:
        if len(row) != 3:
            raise _error("WHEEL_RECORD_INVALID", "RECORD")
        relative_path, encoded_digest, size_text = row
        _safe_archive_path(relative_path)
        if relative_path in recorded_paths or relative_path not in entries:
            raise _error("WHEEL_RECORD_INVALID", "RECORD")
        recorded_paths.add(relative_path)
        if relative_path == record_path:
            if encoded_digest or size_text:
                raise _error("WHEEL_RECORD_INVALID", "RECORD")
            continue
        content = entries[relative_path]
        expected_digest = base64.urlsafe_b64encode(sha256(content).digest()).rstrip(b"=").decode()
        if encoded_digest != f"sha256={expected_digest}" or size_text != str(len(content)):
            raise _error("WHEEL_RECORD_INVALID", "RECORD")
    if recorded_paths != set(entries):
        raise _error("WHEEL_RECORD_INVALID", "RECORD")


def inspect_distribution_archive(
    archive_path: Path,
    *,
    project_root: Path,
    kind: DistributionKind,
) -> DistributionArchiveEvidence:
    """Inspect one wheel or sdist without extracting or following archive links."""

    checked_archive = _regular_file(archive_path, field="archive_path")
    if not isinstance(project_root, Path) or not project_root.is_absolute():
        raise _error("QUALIFICATION_PATH_INVALID", "project_root")
    expected = _expected_metadata(project_root)
    expected_base = f"equity_risk_engine-{expected.version}"
    expected_filename = (
        f"{expected_base}-py3-none-any.whl"
        if kind is DistributionKind.WHEEL
        else f"{expected_base}.tar.gz"
    )
    if checked_archive.name != expected_filename:
        raise _error("DISTRIBUTION_FILENAME_INVALID", "archive_filename")
    entries = _archive_entries(checked_archive, kind)

    if kind is DistributionKind.WHEEL:
        metadata_paths = [path for path in entries if path.endswith(".dist-info/METADATA")]
        if len(metadata_paths) != 1 or (match := _DIST_INFO.fullmatch(metadata_paths[0])) is None:
            raise _error("DISTRIBUTION_METADATA_INVALID", "METADATA")
        if match.group(1) != expected.version:
            raise _error("DISTRIBUTION_METADATA_MISMATCH", "version")
        dist_info_root = metadata_paths[0].rsplit("/", maxsplit=1)[0]
        metadata = _metadata_from_bytes(entries[metadata_paths[0]])
        wheel_metadata = entries.get(f"{dist_info_root}/WHEEL", b"")
        if b"Root-Is-Purelib: true" not in wheel_metadata or b"Tag: py3-none-any" not in (
            wheel_metadata
        ):
            raise _error("WHEEL_TAG_INVALID", "WHEEL")
        _validate_wheel_record(entries, dist_info_root=dist_info_root)
        _compare_exact_files(
            project_root=project_root,
            entries=entries,
            archive_prefix="equity_risk_engine/",
            source_prefix="src/equity_risk_engine",
            pattern="**/*.py",
        )
        schema_prefix = "equity_risk_engine/schemas/"
    else:
        roots = {PurePosixPath(path).parts[0] for path in entries}
        if len(roots) != 1 or (root := next(iter(roots))) != expected_base:
            raise _error("SDIST_ROOT_INVALID", "archive_root")
        if _SDIST_ROOT.fullmatch(root) is None:
            raise _error("SDIST_ROOT_INVALID", "archive_root")
        metadata_path = f"{root}/PKG-INFO"
        if metadata_path not in entries:
            raise _error("DISTRIBUTION_METADATA_INVALID", "PKG-INFO")
        metadata = _metadata_from_bytes(entries[metadata_path])
        for required in (
            "pyproject.toml",
            "uv.lock",
            "package.json",
            "package-lock.json",
            ".node-version",
            ".python-versions",
            "vite.config.ts",
            "web/index.html",
        ):
            content = entries.get(f"{root}/{required}")
            source = project_root / required
            if content is None or not source.is_file() or source.is_symlink():
                raise _error("SDIST_BUILD_INPUT_MISSING", required)
            if content != source.read_bytes():
                raise _error("DISTRIBUTION_CONTENT_MISMATCH", required)
        _compare_exact_files(
            project_root=project_root,
            entries=entries,
            archive_prefix=f"{root}/src/equity_risk_engine/",
            source_prefix="src/equity_risk_engine",
            pattern="**/*.py",
        )
        _compare_exact_files(
            project_root=project_root,
            entries=entries,
            archive_prefix=f"{root}/web/src/",
            source_prefix="web/src",
            pattern="**/*",
        )
        schema_prefix = f"{root}/schemas/"

    if metadata != expected:
        raise _error("DISTRIBUTION_METADATA_MISMATCH", "metadata")
    expected_schema_digests = tuple(
        (path.name, _sha256_id(path.read_bytes()))
        for path in sorted((project_root / "schemas").glob("*.schema.json"))
        if path.is_file() and not path.is_symlink()
    )
    if not expected_schema_digests:
        raise _error("DISTRIBUTION_SCHEMA_INVENTORY_INVALID", "schemas")
    actual_schema_names = {
        path.removeprefix(schema_prefix)
        for path in entries
        if path.startswith(schema_prefix) and path.endswith(".schema.json")
    }
    if actual_schema_names != {name for name, _ in expected_schema_digests}:
        raise _error("DISTRIBUTION_SCHEMA_INVENTORY_INVALID", "schemas")
    for name, digest in expected_schema_digests:
        if _sha256_id(entries[f"{schema_prefix}{name}"]) != digest:
            raise _error("DISTRIBUTION_SCHEMA_DIGEST_MISMATCH", name)

    files = tuple(QualifiedFile.from_content(path, entries[path]) for path in sorted(entries))
    inventory_id = canonical_sha256_id([item.canonical_payload() for item in files])
    return DistributionArchiveEvidence(
        kind=kind,
        archive_filename=checked_archive.name,
        archive_digest=_sha256_id(checked_archive.read_bytes()),
        metadata=metadata,
        files=files,
        schema_digests=expected_schema_digests,
        inventory_id=inventory_id,
    )


def qualify_project_locks(project_root: Path) -> ProjectLockEvidence:
    """Validate exact manifest/lock/selector agreement without changing any lock."""

    if not isinstance(project_root, Path) or not project_root.is_absolute():
        raise _error("QUALIFICATION_PATH_INVALID", "project_root")
    pyproject, package = _project_configuration(project_root)
    try:
        uv_lock = tomllib.loads(
            _regular_file(project_root / "uv.lock", field="uv.lock").read_text(encoding="utf-8")
        )
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        raise _error("LOCK_INVALID", "uv.lock") from None
    package_lock = _decode_json(
        _regular_file(project_root / "package-lock.json", field="package-lock.json").read_bytes(),
        field="package-lock.json",
    )
    if type(package_lock) is not dict:
        raise _error("LOCK_INVALID", "package-lock.json")
    project = pyproject.get("project")
    build = pyproject.get("build-system")
    tool = pyproject.get("tool")
    if type(project) is not dict or type(build) is not dict or type(tool) is not dict:
        raise _error("PROJECT_METADATA_INVALID", "pyproject.toml")
    project_typed = cast(dict[str, object], project)
    build_typed = cast(dict[str, object], build)
    tool_typed = cast(dict[str, object], tool)
    uv_tool = tool_typed.get("uv")
    expected_environments = [
        "sys_platform == 'darwin' and platform_machine == 'arm64' and "
        "implementation_name == 'cpython'",
        "sys_platform == 'linux' and platform_machine == 'x86_64' and "
        "implementation_name == 'cpython'",
    ]
    expected_required_environments = [
        f"sys_platform == '{system}' and platform_machine == '{architecture}' and "
        f"implementation_name == 'cpython' and python_version == '{python_version}'"
        for system, architecture in (("darwin", "arm64"), ("linux", "x86_64"))
        for python_version in SUPPORTED_PYTHON_VERSIONS
    ]
    if (
        type(uv_tool) is not dict
        or cast(dict[str, object], uv_tool).get("required-version") != f"=={PYTHON_MANAGER_VERSION}"
        or cast(dict[str, object], uv_tool).get("exclude-newer") != RESOLUTION_CUTOFF
        or cast(dict[str, object], uv_tool).get("fork-strategy") != "fewest"
        or cast(dict[str, object], uv_tool).get("environments") != expected_environments
        or cast(dict[str, object], uv_tool).get("required-environments")
        != expected_required_environments
        or build_typed.get("build-backend") != BUILD_BACKEND
        or build_typed.get("requires") != [f"hatchling=={BUILD_BACKEND_VERSION}"]
    ):
        raise _error("BUILD_LOCK_MISMATCH", "pyproject.toml")
    name = project_typed.get("name")
    version = project_typed.get("version")
    requires_python = project_typed.get("requires-python")
    if (
        type(name) is not str
        or _normalize_name(name) != "equity-risk-engine"
        or type(version) is not str
        or type(requires_python) is not str
        or _python_specifier(uv_lock.get("requires-python")) != _python_specifier(requires_python)
    ):
        raise _error("PYTHON_LOCK_MISMATCH", "project")
    lock_packages = uv_lock.get("package")
    if type(lock_packages) is not list:
        raise _error("LOCK_INVALID", "uv.lock")
    roots = [
        item
        for item in cast(list[object], lock_packages)
        if type(item) is dict and cast(dict[str, object], item).get("name") == "equity-risk-engine"
    ]
    if len(roots) != 1 or cast(dict[str, object], roots[0]).get("version") != version:
        raise _error("PYTHON_LOCK_MISMATCH", "project_version")
    root_metadata = cast(dict[str, object], roots[0]).get("metadata")
    if type(root_metadata) is not dict:
        raise _error("PYTHON_LOCK_MISMATCH", "project_metadata")
    locked_requirements = cast(dict[str, object], root_metadata).get("requires-dist")
    project_requirements = project_typed.get("dependencies")
    if type(locked_requirements) is not list or type(project_requirements) is not list:
        raise _error("PYTHON_LOCK_MISMATCH", "dependencies")
    normalized_locked_requirements: list[str] = []
    for raw_requirement in cast(list[object], locked_requirements):
        if type(raw_requirement) is not dict:
            raise _error("PYTHON_LOCK_MISMATCH", "dependencies")
        requirement = cast(dict[str, object], raw_requirement)
        requirement_name = requirement.get("name")
        specifier = requirement.get("specifier")
        if type(requirement_name) is not str or type(specifier) is not str:
            raise _error("PYTHON_LOCK_MISMATCH", "dependencies")
        normalized_locked_requirements.append(
            _normalize_requirement(f"{requirement_name}{specifier}")
        )
    normalized_project_requirements = sorted(
        _normalize_requirement(requirement)
        for requirement in cast(list[object], project_requirements)
        if type(requirement) is str
    )
    if (
        len(normalized_project_requirements) != len(project_requirements)
        or sorted(normalized_locked_requirements) != normalized_project_requirements
    ):
        raise _error("PYTHON_LOCK_MISMATCH", "dependencies")
    package_lock_typed = cast(dict[str, object], package_lock)
    locked_packages = package_lock_typed.get("packages")
    if (
        type(locked_packages) is not dict
        or type(cast(dict[str, object], locked_packages).get("")) is not dict
    ):
        raise _error("LOCK_INVALID", "package-lock.json")
    node_root = cast(dict[str, object], cast(dict[str, object], locked_packages)[""])
    for field in ("name", "version", "dependencies", "devDependencies", "engines"):
        if node_root.get(field) != package.get(field):
            raise _error("NODE_LOCK_MISMATCH", field)
    engines = package.get("engines")
    if (
        package.get("packageManager") != f"npm@{NPM_VERSION}"
        or type(engines) is not dict
        or cast(dict[str, object], engines).get("node") != NODE_VERSION
        or cast(dict[str, object], engines).get("npm") != NPM_VERSION
        or package_lock_typed.get("name") != name
        or package_lock_typed.get("version") != version
        or package_lock_typed.get("lockfileVersion") != 3
    ):
        raise _error("NODE_LOCK_MISMATCH", "runtime")
    selectors = (project_root / ".python-versions").read_text(encoding="utf-8").splitlines()
    if tuple(selectors) != SUPPORTED_PYTHON_VERSIONS:
        raise _error("PYTHON_SELECTOR_MISMATCH", ".python-versions")
    if (project_root / ".python-version").read_text(encoding="utf-8").strip() != "3.13":
        raise _error("PYTHON_SELECTOR_MISMATCH", ".python-version")
    if (project_root / ".node-version").read_text(encoding="utf-8").strip() != NODE_VERSION:
        raise _error("NODE_LOCK_MISMATCH", ".node-version")
    npmrc_lines = tuple(
        line.strip()
        for line in (project_root / ".npmrc").read_text(encoding="utf-8").splitlines()
        if line.strip()
    )
    expected_npmrc_lines = (
        "registry=https://registry.npmjs.org/",
        "strict-ssl=true",
        "save-exact=true",
        "strict-peer-deps=true",
        "engine-strict=true",
        "allow-directory=none",
        "allow-file=none",
        "allow-git=none",
        "allow-remote=none",
        "min-release-age=7",
        "strict-allow-scripts=true",
        "audit=true",
        "audit-level=moderate",
        "fund=false",
        "prefer-dedupe=true",
        "package-lock=true",
    )
    if npmrc_lines != expected_npmrc_lines:
        raise _error("NODE_LOCK_MISMATCH", ".npmrc")
    files = tuple(
        QualifiedFile.from_content(relative, (project_root / relative).read_bytes())
        for relative in (
            ".node-version",
            ".npmrc",
            ".python-version",
            ".python-versions",
            "package-lock.json",
            "package.json",
            "pyproject.toml",
            "uv.lock",
        )
    )
    payload = {
        "build_backend": BUILD_BACKEND,
        "build_backend_version": BUILD_BACKEND_VERSION,
        "files": [item.canonical_payload() for item in files],
        "node_version": NODE_VERSION,
        "npm_version": NPM_VERSION,
        "project_name": _normalize_name(name),
        "project_version": version,
        "python_manager_version": PYTHON_MANAGER_VERSION,
        "requires_python": requires_python,
    }
    return ProjectLockEvidence(
        project_name=_normalize_name(name),
        project_version=version,
        requires_python=requires_python,
        python_manager_version=PYTHON_MANAGER_VERSION,
        build_backend=BUILD_BACKEND,
        build_backend_version=BUILD_BACKEND_VERSION,
        node_version=NODE_VERSION,
        npm_version=NPM_VERSION,
        files=files,
        lock_evidence_id=canonical_sha256_id(payload),
    )


def _numerical_dependency(name: str, config: Mapping[str, object]) -> tuple[tuple[str, str], ...]:
    raw = config.get(name)
    if type(raw) is not dict:
        raise _error("NUMERICAL_BUILD_IDENTITY_MISSING", name)
    allowed = ("detection method", "found", "name", "openblas configuration", "version")
    output: list[tuple[str, str]] = []
    for field in allowed:
        value = cast(dict[str, object], raw).get(field)
        if value is None:
            continue
        if type(value) not in {bool, int, float, str}:
            raise _error("NUMERICAL_BUILD_IDENTITY_INVALID", name)
        rendered = str(value).casefold() if type(value) is bool else str(value)
        output.append((field.replace(" ", "_"), rendered))
    if not output:
        raise _error("NUMERICAL_BUILD_IDENTITY_MISSING", name)
    return tuple(output)


def capture_runtime_environment() -> RuntimeEnvironmentEvidence:
    """Capture only non-sensitive fields permitted in release numerical evidence."""

    implementation = platform.python_implementation()
    python_version = platform.python_version()
    minor = ".".join(python_version.split(".")[:2])
    operating_system = platform.system()
    architecture = platform.machine()
    expected_architecture = {"Darwin": "arm64", "Linux": "x86_64"}.get(operating_system)
    is_gil_enabled = getattr(sys, "_is_gil_enabled", None)
    standard_gil = not bool(sysconfig.get_config_var("Py_GIL_DISABLED")) and (
        is_gil_enabled is None or bool(is_gil_enabled())
    )
    if (
        implementation != "CPython"
        or minor not in SUPPORTED_PYTHON_VERSIONS
        or architecture != expected_architecture
        or not standard_gil
    ):
        raise _error("RUNTIME_ENVIRONMENT_UNSUPPORTED", "runtime")
    try:
        import numpy as np
    except ImportError:
        raise _error("NUMERICAL_BUILD_IDENTITY_MISSING", "numpy") from None
    build_dependencies = np.__config__.CONFIG.get("Build Dependencies")
    simd = np.__config__.CONFIG.get("SIMD Extensions")
    if type(build_dependencies) is not dict or type(simd) is not dict:
        raise _error("NUMERICAL_BUILD_IDENTITY_MISSING", "numpy_config")
    raw_baseline = cast(dict[str, object], simd).get("baseline")
    if type(raw_baseline) is not list or any(type(item) is not str for item in raw_baseline):
        raise _error("NUMERICAL_BUILD_IDENTITY_INVALID", "simd_baseline")
    numerical_versions: list[tuple[str, str]] = []
    for name in ("numpy", "pyarrow", "scipy"):
        try:
            numerical_versions.append((name, distribution_version(name)))
        except PackageNotFoundError:
            raise _error("NUMERICAL_BUILD_IDENTITY_MISSING", name) from None
    operating_system_version = (
        platform.mac_ver()[0] if operating_system == "Darwin" else platform.release()
    )
    cache_tag = sys.implementation.cache_tag
    if not operating_system_version or cache_tag is None:
        raise _error("RUNTIME_ENVIRONMENT_INVALID", "runtime")
    payload = {
        "architecture": architecture,
        "blas": dict(_numerical_dependency("blas", build_dependencies)),
        "lapack": dict(_numerical_dependency("lapack", build_dependencies)),
        "numerical_versions": dict(numerical_versions),
        "operating_system": operating_system,
        "operating_system_version": operating_system_version,
        "python_cache_tag": cache_tag,
        "python_implementation": implementation,
        "python_version": python_version,
        "simd_baseline": list(cast(list[str], raw_baseline)),
        "standard_gil": standard_gil,
    }
    return RuntimeEnvironmentEvidence(
        operating_system=operating_system,
        operating_system_version=operating_system_version,
        architecture=architecture,
        python_implementation=implementation,
        python_version=python_version,
        python_cache_tag=cache_tag,
        standard_gil=standard_gil,
        numerical_versions=tuple(numerical_versions),
        blas=_numerical_dependency("blas", build_dependencies),
        lapack=_numerical_dependency("lapack", build_dependencies),
        simd_baseline=tuple(cast(list[str], raw_baseline)),
        environment_id=canonical_sha256_id(payload),
    )


def inspect_dashboard_assets(directory: Path) -> DashboardAssetEvidence:
    """Validate the exact source-map-free, same-origin production dashboard bundle."""

    if not isinstance(directory, Path) or not directory.is_absolute():
        raise _error("QUALIFICATION_PATH_INVALID", "dashboard_directory")
    try:
        metadata = directory.lstat()
    except OSError:
        raise _error("DASHBOARD_BUILD_MISSING", "dashboard_directory") from None
    if not stat.S_ISDIR(metadata.st_mode) or directory.is_symlink():
        raise _error("DASHBOARD_BUILD_UNSAFE", "dashboard_directory")
    files: list[QualifiedFile] = []
    for path in sorted(directory.rglob("*")):
        if path.is_dir() and not path.is_symlink():
            continue
        if not path.is_file() or path.is_symlink():
            raise _error("DASHBOARD_BUILD_UNSAFE", "dashboard_asset")
        relative_path = path.relative_to(directory).as_posix()
        _safe_archive_path(relative_path)
        content = path.read_bytes()
        remote = (
            _CSS_REMOTE_RESOURCE.search(content)
            if path.suffix == ".css"
            else _EXECUTABLE_REMOTE_RESOURCE.search(content)
        )
        if remote is not None or b"sourceMappingURL=" in content:
            raise _error("DASHBOARD_EXTERNAL_RESOURCE_PROHIBITED", relative_path)
        files.append(QualifiedFile.from_content(relative_path, content))
    from equity_risk_engine.api.dashboard import DashboardAssetError, load_dashboard_asset_bundle

    try:
        load_dashboard_asset_bundle(directory)
    except DashboardAssetError:
        raise _error("DASHBOARD_BUILD_INVALID", "dashboard_directory") from None
    ordered = tuple(files)
    payload = {
        "files": [item.canonical_payload() for item in ordered],
        "network_policy": "BUNDLED_SAME_ORIGIN_ONLY",
        "source_maps": "PROHIBITED",
    }
    return DashboardAssetEvidence(ordered, canonical_sha256_id(payload))


def qualify_distribution_pair(
    *,
    project_root: Path,
    wheel_path: Path,
    sdist_path: Path,
) -> tuple[ProjectLockEvidence, DistributionArchiveEvidence, DistributionArchiveEvidence]:
    """Validate exact locks and mutually consistent wheel/sdist evidence."""

    locks = qualify_project_locks(project_root)
    wheel = inspect_distribution_archive(
        wheel_path,
        project_root=project_root,
        kind=DistributionKind.WHEEL,
    )
    sdist = inspect_distribution_archive(
        sdist_path,
        project_root=project_root,
        kind=DistributionKind.SDIST,
    )
    if wheel.metadata != sdist.metadata or wheel.schema_digests != sdist.schema_digests:
        raise _error("DISTRIBUTION_PAIR_MISMATCH", "distributions")
    return (locks, wheel, sdist)


def distribution_qualification_bytes(
    *,
    project_root: Path,
    wheel_path: Path,
    sdist_path: Path,
) -> bytes:
    """Return one canonical exact lock/wheel/sdist qualification record."""

    locks, wheel, sdist = qualify_distribution_pair(
        project_root=project_root,
        wheel_path=wheel_path,
        sdist_path=sdist_path,
    )
    identity_payload = {
        "contract_id": DISTRIBUTION_QUALIFICATION_CONTRACT_V1,
        "locks": locks.canonical_payload(),
        "sdist": sdist.canonical_payload(),
        "wheel": wheel.canonical_payload(),
    }
    return canonical_json_bytes(
        {
            "distribution_qualification_id": canonical_sha256_id(identity_payload),
            **identity_payload,
        }
    )


def retain_matrix_cell_evidence(
    *,
    cell_id: str,
    result_path: Path,
    command_id: str,
    duration_seconds: float,
) -> MatrixCellEvidence:
    """Create a pass record only from a retained gate result for the current exact cell."""

    result = _regular_file(result_path, field="result_path")
    if cell_id == NODE_BROWSER_MATRIX_CELL.cell_id:
        operating_system = platform.system()
        architecture = platform.machine()
        if (
            operating_system != NODE_BROWSER_MATRIX_CELL.operating_system
            or architecture != NODE_BROWSER_MATRIX_CELL.architecture
        ):
            raise _error("MATRIX_RUNTIME_MISMATCH", "node_browser_cell")
        execution_environment_id = canonical_sha256_id(NODE_BROWSER_MATRIX_CELL.canonical_payload())
    else:
        runtime = capture_runtime_environment()
        minor = ".".join(runtime.python_version.split(".")[:2])
        matching = [
            cell
            for cell in SUPPORTED_PYTHON_MATRIX
            if cell.operating_system == runtime.operating_system
            and cell.architecture == runtime.architecture
            and cell.python_version == minor
        ]
        if len(matching) != 1 or matching[0].cell_id != cell_id:
            raise _error("MATRIX_RUNTIME_MISMATCH", "python_cell")
        execution_environment_id = runtime.environment_id
    return MatrixCellEvidence(
        cell_id=cell_id,
        status=EvidenceStatus.PASSED,
        result_digest=_sha256_id(result.read_bytes()),
        execution_environment_id=execution_environment_id,
        command_id=command_id,
        duration_seconds=duration_seconds,
        retained=True,
    )


def _read_matrix_cell(path: Path) -> MatrixCellEvidence:
    content = _regular_file(path, field="matrix_cell").read_bytes()
    decoded = _decode_json(content, field="matrix_cell")
    if type(decoded) is not dict:
        raise _error("MATRIX_EVIDENCE_INVALID", "matrix_cell")
    row = cast(dict[str, object], decoded)
    expected_fields = {
        "cell_evidence_id",
        "cell_id",
        "command_id",
        "duration_seconds",
        "execution_environment_id",
        "result_digest",
        "retained",
        "status",
    }
    if set(row) != expected_fields:
        raise _error("MATRIX_EVIDENCE_INVALID", "matrix_cell")
    raw_status = row["status"]
    if type(raw_status) is not str:
        raise _error("MATRIX_EVIDENCE_INVALID", "status")
    try:
        status = EvidenceStatus(raw_status)
    except (TypeError, ValueError):
        raise _error("MATRIX_EVIDENCE_INVALID", "status") from None
    evidence = MatrixCellEvidence(
        cell_id=row["cell_id"],
        status=status,
        result_digest=row["result_digest"],
        execution_environment_id=row["execution_environment_id"],
        command_id=row["command_id"],
        duration_seconds=row["duration_seconds"],
        retained=row["retained"],
    )
    if row["cell_evidence_id"] != evidence.cell_evidence_id:
        raise _error("MATRIX_EVIDENCE_DIGEST_MISMATCH", "cell_evidence_id")
    return evidence


def assemble_supported_matrix_evidence(paths: Sequence[Path]) -> SupportedMatrixEvidence:
    """Read retained exact cell records and require complete passing 8+1 evidence."""

    return SupportedMatrixEvidence(
        tuple(_read_matrix_cell(path) for path in paths)
    ).require_eligible()


def _write_new(path: Path, content: bytes) -> None:
    if not isinstance(path, Path) or not path.is_absolute() or not path.parent.is_dir():
        raise _error("QUALIFICATION_OUTPUT_INVALID", "output")
    try:
        with path.open("xb") as target:
            target.write(content)
    except OSError:
        raise _error("QUALIFICATION_OUTPUT_INVALID", "output") from None


def _cli_path(value: str) -> Path:
    return Path(value).resolve()


def _main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m equity_risk_engine.release.qualification")
    subparsers = parser.add_subparsers(dest="command", required=True)

    locks_parser = subparsers.add_parser("locks")
    locks_parser.add_argument("--project-root", required=True, type=_cli_path)
    locks_parser.add_argument("--output", required=True, type=_cli_path)

    distribution_parser = subparsers.add_parser("distributions")
    distribution_parser.add_argument("--project-root", required=True, type=_cli_path)
    distribution_parser.add_argument("--wheel", required=True, type=_cli_path)
    distribution_parser.add_argument("--sdist", required=True, type=_cli_path)
    distribution_parser.add_argument("--output", required=True, type=_cli_path)

    runtime_parser = subparsers.add_parser("runtime")
    runtime_parser.add_argument("--output", required=True, type=_cli_path)

    dashboard_parser = subparsers.add_parser("dashboard")
    dashboard_parser.add_argument("--directory", required=True, type=_cli_path)
    dashboard_parser.add_argument("--output", required=True, type=_cli_path)

    cell_parser = subparsers.add_parser("matrix-cell")
    cell_parser.add_argument("--cell-id", required=True)
    cell_parser.add_argument("--result", required=True, type=_cli_path)
    cell_parser.add_argument("--command-id", required=True)
    cell_parser.add_argument("--duration-seconds", required=True, type=float)
    cell_parser.add_argument("--output", required=True, type=_cli_path)

    matrix_parser = subparsers.add_parser("matrix")
    matrix_parser.add_argument("--cell", required=True, action="append", type=_cli_path)
    matrix_parser.add_argument("--output", required=True, type=_cli_path)

    arguments = parser.parse_args(argv)
    if arguments.command == "locks":
        content = qualify_project_locks(arguments.project_root).canonical_bytes()
    elif arguments.command == "distributions":
        content = distribution_qualification_bytes(
            project_root=arguments.project_root,
            wheel_path=arguments.wheel,
            sdist_path=arguments.sdist,
        )
    elif arguments.command == "runtime":
        content = capture_runtime_environment().canonical_bytes()
    elif arguments.command == "dashboard":
        content = inspect_dashboard_assets(arguments.directory).canonical_bytes()
    elif arguments.command == "matrix-cell":
        content = canonical_json_bytes(
            retain_matrix_cell_evidence(
                cell_id=arguments.cell_id,
                result_path=arguments.result,
                command_id=arguments.command_id,
                duration_seconds=arguments.duration_seconds,
            ).canonical_payload()
        )
    else:
        content = assemble_supported_matrix_evidence(arguments.cell).canonical_bytes()
    _write_new(arguments.output, content + b"\n")
    return 0


__all__ = [
    "BUILD_BACKEND",
    "BUILD_BACKEND_VERSION",
    "DISTRIBUTION_QUALIFICATION_CONTRACT_V1",
    "MAX_ARCHIVE_FILE_COUNT",
    "MAX_ARCHIVE_MEMBER_BYTES",
    "MAX_ARCHIVE_TOTAL_BYTES",
    "NODE_BROWSER_MATRIX_CELL",
    "NODE_VERSION",
    "NPM_VERSION",
    "PLAYWRIGHT_VERSION",
    "PYTHON_MANAGER_VERSION",
    "SUPPORTED_MATRIX_CONTRACT_ID",
    "SUPPORTED_MATRIX_CONTRACT_V1",
    "SUPPORTED_PYTHON_MATRIX",
    "SUPPORTED_PYTHON_VERSIONS",
    "DashboardAssetEvidence",
    "DistributionArchiveEvidence",
    "DistributionKind",
    "MatrixCellEvidence",
    "NodeBrowserCell",
    "ProjectLockEvidence",
    "PythonDistributionMetadata",
    "QualificationError",
    "QualifiedFile",
    "RuntimeEnvironmentEvidence",
    "SupportedMatrixEvidence",
    "SupportedPythonCell",
    "capture_runtime_environment",
    "assemble_supported_matrix_evidence",
    "distribution_qualification_bytes",
    "inspect_dashboard_assets",
    "inspect_distribution_archive",
    "qualify_distribution_pair",
    "qualify_project_locks",
    "retain_matrix_cell_evidence",
]


if __name__ == "__main__":
    raise SystemExit(_main())
