"""Deterministic in-memory seal, compatibility, and exact source-cell contracts."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from pathlib import PurePosixPath
from typing import Final, cast

from equity_risk_engine.domain.calculation import (
    CALCULATION_SCHEMA_VERSION,
    AttemptEvent,
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.canonical import canonical_json, canonical_json_bytes
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.market_time import canonical_instant, parse_aware_instant
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode

SEAL_VERSION: Final = "1.0"
CALCULATION_MANIFEST_PATH: Final = "calculation-manifest.v1.json"
ATTEMPT_MANIFEST_PATH: Final = "attempt-manifest.v1.json"
CHECKSUM_MANIFEST_PATH: Final = "checksums.sha256"
SEAL_PATH: Final = "seal.v1.json"

_SCHEMA_VERSION_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$", re.ASCII
)


class PersistenceContractError(ValueError):
    """Stable internal artifact, seal, compatibility, or source-cell failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> PersistenceContractError:
    return PersistenceContractError(FailureCode(code), field=field)


def _identifier(value: object, *, code: str, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error(code, field) from None


def _safe_path(value: object) -> str:
    if type(value) is not str or not value or "\\" in value or "\x00" in value:
        raise _error("ARTIFACT_PATH_INVALID", "relative_path")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise _error("ARTIFACT_PATH_INVALID", "relative_path")
    if path.as_posix() != value:
        raise _error("ARTIFACT_PATH_INVALID", "relative_path")
    return value


def _sha256_bytes(value: bytes) -> str:
    return f"sha256-{sha256(value).hexdigest()}"


def _parse_schema_version(value: object) -> tuple[int, int]:
    if type(value) is not str:
        raise _error("SCHEMA_VERSION_INVALID", "schema_version")
    match = _SCHEMA_VERSION_PATTERN.fullmatch(value)
    if match is None:
        raise _error("SCHEMA_VERSION_INVALID", "schema_version")
    return (int(match.group(1)), int(match.group(2)))


def require_schema_compatible(
    writer_version: object,
    supported_version: object,
    *,
    consumed_fields_understood: object,
) -> str:
    """Apply major-strict and explicit higher-minor compatibility."""

    writer_major, writer_minor = _parse_schema_version(writer_version)
    supported_major, supported_minor = _parse_schema_version(supported_version)
    if type(consumed_fields_understood) is not bool:
        raise _error("SCHEMA_INCOMPATIBLE", "consumed_fields_understood")
    if writer_major != supported_major or (
        writer_minor > supported_minor and not consumed_fields_understood
    ):
        raise _error("SCHEMA_INCOMPATIBLE", "schema_version")
    return cast(str, writer_version)


@dataclass(frozen=True, slots=True, init=False)
class ArtifactFile:
    """One immutable in-memory artifact at a safe relative POSIX path."""

    relative_path: str
    content: bytes

    def __init__(self, relative_path: object, content: object) -> None:
        if type(content) is not bytes:
            raise _error("ARTIFACT_CONTENT_INVALID", "content")
        object.__setattr__(self, "relative_path", _safe_path(relative_path))
        object.__setattr__(self, "content", content)


@dataclass(frozen=True, slots=True, init=False)
class SourceCellLocator:
    """Typed source-cell identity: exact path, schema, primary key, and field."""

    source_relative_path: str
    source_schema_name: str
    source_schema_version: str
    source_primary_key_json: str
    source_field: str

    def __init__(
        self,
        *,
        source_relative_path: object,
        source_schema_name: object,
        source_schema_version: object,
        source_primary_key: object,
        source_field: object,
    ) -> None:
        if not isinstance(source_primary_key, Mapping):
            raise _error("SOURCE_CELL_PRIMARY_KEY_INVALID", "source_primary_key")
        try:
            primary_key_json = canonical_json(source_primary_key)
            parsed = json.loads(primary_key_json)
        except (ValueError, json.JSONDecodeError):
            raise _error("SOURCE_CELL_PRIMARY_KEY_INVALID", "source_primary_key") from None
        if not isinstance(parsed, dict) or not parsed:
            raise _error("SOURCE_CELL_PRIMARY_KEY_INVALID", "source_primary_key")
        _parse_schema_version(source_schema_version)
        object.__setattr__(self, "source_relative_path", _safe_path(source_relative_path))
        object.__setattr__(
            self,
            "source_schema_name",
            _identifier(
                source_schema_name,
                code="SOURCE_CELL_SCHEMA_INVALID",
                field="source_schema_name",
            ),
        )
        object.__setattr__(self, "source_schema_version", source_schema_version)
        object.__setattr__(self, "source_primary_key_json", primary_key_json)
        object.__setattr__(
            self,
            "source_field",
            _identifier(source_field, code="SOURCE_CELL_FIELD_INVALID", field="source_field"),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "source_field": self.source_field,
            "source_primary_key": json.loads(self.source_primary_key_json),
            "source_relative_path": self.source_relative_path,
            "source_schema_name": self.source_schema_name,
            "source_schema_version": self.source_schema_version,
        }


@dataclass(frozen=True, slots=True)
class SealedPackage:
    """One immutable in-memory representation of a sealed attempt package."""

    calculation_id: str
    attempt_id: str
    attempt_status: AttemptStatus
    result_envelope: FinancialResultEnvelope
    files: tuple[ArtifactFile, ...]
    checksum_lines: tuple[str, ...]
    checksum_manifest_hash: str
    calculation_manifest_hash: str
    attempt_manifest_hash: str
    schema_catalog: tuple[tuple[str, str], ...]
    seal_version: str = SEAL_VERSION


def _calculation_manifest(calculation: CalculationIdentity) -> bytes:
    return canonical_json_bytes(
        {
            "calculation_id": calculation.calculation_id,
            "calculation_identity_payload": calculation.canonical_payload(),
        }
    )


def _attempt_manifest(
    attempt: AttemptRecord,
    result: FinancialResultEnvelope,
) -> bytes:
    return canonical_json_bytes(
        {
            "attempt_id": attempt.attempt_id,
            "calculation_id": attempt.calculation_id,
            "comparison_availability": result.comparison_availability.value,
            "comparison_reason": (
                None if result.comparison_reason is None else str(result.comparison_reason)
            ),
            "events": [
                {
                    "event_at": canonical_instant(event.event_at),
                    "sequence_number": event.sequence_number,
                    "status": event.status.value,
                }
                for event in attempt.events
            ],
            "failure_code": None if result.failure_code is None else str(result.failure_code),
            "status": attempt.status.value,
        }
    )


def _schema_catalog(value: object) -> tuple[tuple[str, str], ...]:
    if not isinstance(value, Mapping):
        raise _error("SCHEMA_CATALOG_INVALID", "schema_catalog")
    rows: list[tuple[str, str]] = []
    for raw_name, raw_version in cast(Mapping[object, object], value).items():
        name = _identifier(raw_name, code="SCHEMA_CATALOG_INVALID", field="schema_name")
        _parse_schema_version(raw_version)
        rows.append((name, cast(str, raw_version)))
    if len({name for name, _ in rows}) != len(rows):
        raise _error("SCHEMA_CATALOG_INVALID", "schema_catalog")
    return tuple(sorted(rows))


def _result_artifacts(value: object) -> tuple[ArtifactFile, ...]:
    if not isinstance(value, Mapping):
        raise _error("ARTIFACT_CONTENT_INVALID", "result_artifacts")
    artifacts = tuple(
        ArtifactFile(path, content)
        for path, content in cast(Mapping[object, object], value).items()
    )
    reserved = {
        CALCULATION_MANIFEST_PATH,
        ATTEMPT_MANIFEST_PATH,
        CHECKSUM_MANIFEST_PATH,
        SEAL_PATH,
    }
    if any(artifact.relative_path in reserved for artifact in artifacts):
        raise _error("ARTIFACT_PATH_INVALID", "result_artifacts")
    if len({artifact.relative_path for artifact in artifacts}) != len(artifacts):
        raise _error("ARTIFACT_PATH_INVALID", "result_artifacts")
    return tuple(sorted(artifacts, key=lambda artifact: artifact.relative_path))


def _checksum_lines(files: tuple[ArtifactFile, ...]) -> tuple[str, ...]:
    return tuple(
        f"{sha256(artifact.content).hexdigest()}  {artifact.relative_path}"
        for artifact in sorted(files, key=lambda item: item.relative_path)
    )


def _checksum_bytes(lines: tuple[str, ...]) -> bytes:
    return ("\n".join(lines) + "\n").encode("utf-8")


def build_sealed_package(
    calculation: object,
    attempt: object,
    result_envelope: object,
    result_artifacts: object,
    schema_catalog: object,
) -> SealedPackage:
    """Build a deterministic in-memory package following the accepted seal order."""

    if type(calculation) is not CalculationIdentity:
        raise _error("SEALED_PACKAGE_CALCULATION_INVALID", "calculation")
    if type(attempt) is not AttemptRecord or not attempt.is_terminal:
        raise _error("SEALED_PACKAGE_ATTEMPT_INVALID", "attempt")
    if type(result_envelope) is not FinancialResultEnvelope:
        raise _error("SEALED_PACKAGE_RESULT_INVALID", "result_envelope")
    if (
        attempt.calculation_id != calculation.calculation_id
        or result_envelope.calculation_id != calculation.calculation_id
        or result_envelope.attempt_id != attempt.attempt_id
        or result_envelope.status is not attempt.status
    ):
        raise _error("SEALED_PACKAGE_IDENTITY_MISMATCH", "identity")
    artifacts = _result_artifacts(result_artifacts)
    if not result_envelope.has_public_financial_result and any(
        artifact.relative_path.startswith("results/") for artifact in artifacts
    ):
        raise _error("SEALED_PACKAGE_RESULT_INVALID", "result_artifacts")
    catalog = _schema_catalog(schema_catalog)
    if not catalog and (
        attempt.status not in {AttemptStatus.FAILED, AttemptStatus.CANCELLED} or artifacts
    ):
        raise _error("SCHEMA_CATALOG_INVALID", "schema_catalog")
    calculation_manifest = _calculation_manifest(calculation)
    attempt_manifest = _attempt_manifest(attempt, result_envelope)
    hashed_files = tuple(
        sorted(
            (
                ArtifactFile(CALCULATION_MANIFEST_PATH, calculation_manifest),
                ArtifactFile(ATTEMPT_MANIFEST_PATH, attempt_manifest),
                *artifacts,
            ),
            key=lambda artifact: artifact.relative_path,
        )
    )
    lines = _checksum_lines(hashed_files)
    checksum_content = _checksum_bytes(lines)
    calculation_hash = _sha256_bytes(calculation_manifest)
    attempt_hash = _sha256_bytes(attempt_manifest)
    checksum_hash = _sha256_bytes(checksum_content)
    seal_content = canonical_json_bytes(
        {
            "attempt_id": attempt.attempt_id,
            "attempt_manifest_hash": attempt_hash,
            "attempt_status": attempt.status.value,
            "calculation_id": calculation.calculation_id,
            "calculation_manifest_hash": calculation_hash,
            "checksum_manifest_hash": checksum_hash,
            "schema_catalog": [
                {"schema_name": name, "schema_version": version} for name, version in catalog
            ],
            "seal_version": SEAL_VERSION,
        }
    )
    all_files = tuple(
        sorted(
            (
                *hashed_files,
                ArtifactFile(CHECKSUM_MANIFEST_PATH, checksum_content),
                ArtifactFile(SEAL_PATH, seal_content),
            ),
            key=lambda artifact: artifact.relative_path,
        )
    )
    package = SealedPackage(
        calculation_id=calculation.calculation_id,
        attempt_id=attempt.attempt_id,
        attempt_status=attempt.status,
        result_envelope=result_envelope,
        files=all_files,
        checksum_lines=lines,
        checksum_manifest_hash=checksum_hash,
        calculation_manifest_hash=calculation_hash,
        attempt_manifest_hash=attempt_hash,
        schema_catalog=catalog,
    )
    return validate_sealed_package(package)


def _file_map(package: SealedPackage) -> dict[str, bytes]:
    if any(type(artifact) is not ArtifactFile for artifact in package.files):
        raise _error("SEALED_PACKAGE_INVALID", "files")
    output: dict[str, bytes] = {}
    for artifact in package.files:
        _safe_path(artifact.relative_path)
        if artifact.relative_path in output:
            raise _error("SEALED_PACKAGE_INVALID", "files")
        output[artifact.relative_path] = artifact.content
    return output


def _canonical_object(content: bytes, *, field: str) -> dict[str, object]:
    try:
        decoded = json.loads(content)
        if type(decoded) is not dict or canonical_json_bytes(decoded) != content:
            raise ValueError
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
        raise _error("SEALED_PACKAGE_MANIFEST_MISMATCH", field) from None
    return cast(dict[str, object], decoded)


def _validated_calculation_manifest(
    content: bytes,
    *,
    package_calculation_id: str,
) -> CalculationIdentity:
    manifest = _canonical_object(content, field="calculation_manifest")
    if set(manifest) != {"calculation_id", "calculation_identity_payload"}:
        raise _error("SEALED_PACKAGE_MANIFEST_MISMATCH", "calculation_manifest")
    payload = manifest["calculation_identity_payload"]
    if type(payload) is not dict:
        raise _error("SEALED_PACKAGE_MANIFEST_MISMATCH", "calculation_identity_payload")
    typed_payload = cast(dict[str, object], payload)
    try:
        if typed_payload.get("calculation_schema_version") != CALCULATION_SCHEMA_VERSION:
            raise ValueError
        raw_run_type = typed_payload.get("run_type")
        if type(raw_run_type) is not str:
            raise ValueError
        calculation = CalculationIdentity(
            run_type=RunType(raw_run_type),
            as_of_timestamp=parse_aware_instant(typed_payload.get("as_of_timestamp")),
            calculation_parameters=typed_payload.get("calculation_parameters"),
            code_source_id=typed_payload.get("code_source_id"),
            configuration_id=typed_payload.get("configuration_id"),
            market_snapshot_id=typed_payload.get("market_snapshot_id"),
            portfolio_snapshot_id=typed_payload.get("portfolio_snapshot_id"),
        )
    except (TypeError, ValueError):
        raise _error("SEALED_PACKAGE_MANIFEST_MISMATCH", "calculation_identity_payload") from None
    if (
        set(typed_payload) != set(calculation.canonical_payload())
        or canonical_json_bytes(typed_payload)
        != canonical_json_bytes(calculation.canonical_payload())
        or manifest["calculation_id"] != calculation.calculation_id
        or package_calculation_id != calculation.calculation_id
    ):
        raise _error("SEALED_PACKAGE_IDENTITY_MISMATCH", "calculation_manifest")
    return calculation


def _validated_attempt_manifest(
    content: bytes,
    *,
    calculation: CalculationIdentity,
    package: SealedPackage,
) -> AttemptRecord:
    manifest = _canonical_object(content, field="attempt_manifest")
    expected_keys = {
        "attempt_id",
        "calculation_id",
        "comparison_availability",
        "comparison_reason",
        "events",
        "failure_code",
        "status",
    }
    if set(manifest) != expected_keys or type(manifest["events"]) is not list:
        raise _error("SEALED_PACKAGE_MANIFEST_MISMATCH", "attempt_manifest")
    events: list[AttemptEvent] = []
    try:
        for raw_event in cast(list[object], manifest["events"]):
            if type(raw_event) is not dict or set(raw_event) != {
                "event_at",
                "sequence_number",
                "status",
            }:
                raise ValueError
            event = cast(dict[str, object], raw_event)
            raw_status = event["status"]
            if type(raw_status) is not str:
                raise ValueError
            events.append(
                AttemptEvent(
                    event["sequence_number"],
                    AttemptStatus(raw_status),
                    parse_aware_instant(event["event_at"]),
                )
            )
        attempt = AttemptRecord(
            manifest["calculation_id"],
            manifest["attempt_id"],
            events,
        )
    except (KeyError, TypeError, ValueError):
        raise _error("SEALED_PACKAGE_MANIFEST_MISMATCH", "attempt_manifest") from None
    if (
        not attempt.is_terminal
        or manifest["status"] != attempt.status.value
        or attempt.calculation_id != calculation.calculation_id
        or attempt.attempt_id != package.attempt_id
        or package.attempt_status is not attempt.status
    ):
        raise _error("SEALED_PACKAGE_IDENTITY_MISMATCH", "attempt_manifest")
    if type(package.result_envelope) is not FinancialResultEnvelope:
        raise _error("SEALED_PACKAGE_RESULT_INVALID", "result_envelope")
    try:
        payload = json.loads(package.result_envelope.financial_payload_json)
        reconstructed_result = FinancialResultEnvelope(
            attempt,
            payload,
            failure_code=package.result_envelope.failure_code,
        )
    except (json.JSONDecodeError, TypeError, ValueError):
        raise _error("SEALED_PACKAGE_RESULT_INVALID", "result_envelope") from None
    if reconstructed_result != package.result_envelope:
        raise _error("SEALED_PACKAGE_RESULT_INVALID", "result_envelope")
    if _attempt_manifest(attempt, reconstructed_result) != content:
        raise _error("SEALED_PACKAGE_MANIFEST_MISMATCH", "attempt_manifest")
    return attempt


def _validated_package_catalog(value: object) -> tuple[tuple[str, str], ...]:
    if type(value) is not tuple or any(
        type(row) is not tuple or len(row) != 2 for row in cast(tuple[object, ...], value)
    ):
        raise _error("SCHEMA_CATALOG_INVALID", "schema_catalog")
    typed_rows = cast(tuple[tuple[object, object], ...], value)
    if len({row[0] for row in typed_rows}) != len(typed_rows):
        raise _error("SCHEMA_CATALOG_INVALID", "schema_catalog")
    validated = _schema_catalog(dict(typed_rows))
    if value != validated:
        raise _error("SCHEMA_CATALOG_INVALID", "schema_catalog")
    return validated


def validate_sealed_package(package: object) -> SealedPackage:
    """Recompute seal, manifest, checksum, and identity evidence before reads."""

    if type(package) is not SealedPackage:
        raise _error("SEALED_PACKAGE_INVALID", "package")
    if package.seal_version != SEAL_VERSION or type(package.attempt_status) is not AttemptStatus:
        raise _error("SEALED_PACKAGE_SEAL_MISMATCH", "seal_version")
    catalog = _validated_package_catalog(package.schema_catalog)
    files = _file_map(package)
    required = {
        CALCULATION_MANIFEST_PATH,
        ATTEMPT_MANIFEST_PATH,
        CHECKSUM_MANIFEST_PATH,
        SEAL_PATH,
    }
    if not required.issubset(files):
        raise _error("SEALED_PACKAGE_INVALID", "files")
    hashed_files = tuple(
        ArtifactFile(path, content)
        for path, content in files.items()
        if path not in {CHECKSUM_MANIFEST_PATH, SEAL_PATH}
    )
    lines = _checksum_lines(hashed_files)
    checksum_content = _checksum_bytes(lines)
    if (
        package.checksum_lines != lines
        or files[CHECKSUM_MANIFEST_PATH] != checksum_content
        or package.checksum_manifest_hash != _sha256_bytes(checksum_content)
    ):
        raise _error("SEALED_PACKAGE_CHECKSUM_MISMATCH", "checksums")
    if package.calculation_manifest_hash != _sha256_bytes(
        files[CALCULATION_MANIFEST_PATH]
    ) or package.attempt_manifest_hash != _sha256_bytes(files[ATTEMPT_MANIFEST_PATH]):
        raise _error("SEALED_PACKAGE_MANIFEST_MISMATCH", "manifests")
    calculation = _validated_calculation_manifest(
        files[CALCULATION_MANIFEST_PATH],
        package_calculation_id=package.calculation_id,
    )
    attempt = _validated_attempt_manifest(
        files[ATTEMPT_MANIFEST_PATH],
        calculation=calculation,
        package=package,
    )
    if attempt.calculation_id != package.calculation_id:
        raise _error("SEALED_PACKAGE_IDENTITY_MISMATCH", "manifests")
    result_artifact_paths = set(files).difference(required)
    if not catalog and (
        attempt.status not in {AttemptStatus.FAILED, AttemptStatus.CANCELLED}
        or result_artifact_paths
    ):
        raise _error("SCHEMA_CATALOG_INVALID", "schema_catalog")
    expected_catalog = [
        {"schema_name": name, "schema_version": version} for name, version in catalog
    ]
    seal = _canonical_object(files[SEAL_PATH], field="seal")
    expected_seal_keys = {
        "attempt_id",
        "attempt_manifest_hash",
        "attempt_status",
        "calculation_id",
        "calculation_manifest_hash",
        "checksum_manifest_hash",
        "schema_catalog",
        "seal_version",
    }
    if (
        set(seal) != expected_seal_keys
        or seal.get("seal_version") != package.seal_version
        or seal.get("calculation_id") != package.calculation_id
        or seal.get("attempt_id") != package.attempt_id
        or seal.get("attempt_status") != package.attempt_status.value
        or seal.get("calculation_manifest_hash") != package.calculation_manifest_hash
        or seal.get("attempt_manifest_hash") != package.attempt_manifest_hash
        or seal.get("checksum_manifest_hash") != package.checksum_manifest_hash
        or seal.get("schema_catalog") != expected_catalog
    ):
        raise _error("SEALED_PACKAGE_SEAL_MISMATCH", "seal")
    if not package.result_envelope.has_public_financial_result and any(
        path.startswith("results/") for path in files
    ):
        raise _error("SEALED_PACKAGE_RESULT_INVALID", "result_artifacts")
    return package


def read_sealed_calculation(package: object) -> CalculationIdentity:
    """Return the exact calculation identity after revalidating the complete seal."""

    checked_package = validate_sealed_package(package)
    files = _file_map(checked_package)
    return _validated_calculation_manifest(
        files[CALCULATION_MANIFEST_PATH],
        package_calculation_id=checked_package.calculation_id,
    )


def read_sealed_artifact(package: object, relative_path: object) -> bytes:
    """Read one fixed internal artifact path only after complete seal validation."""

    checked_package = validate_sealed_package(package)
    checked_path = _safe_path(relative_path)
    content = _file_map(checked_package).get(checked_path)
    if content is None:
        raise _error("ARTIFACT_NOT_FOUND", "relative_path")
    return content


def read_source_cell(
    package: object,
    locator: object,
    *,
    expected_attempt_id: object,
    consumed_fields_understood: object,
) -> object:
    """Resolve one exact cell only after seal, attempt, and schema validation."""

    if type(locator) is not SourceCellLocator:
        raise _error("SOURCE_CELL_LOCATOR_INVALID", "locator")
    from equity_risk_engine.backtesting.schemas import BACKTEST_SCHEMA_CATALOG

    if locator.source_schema_name in BACKTEST_SCHEMA_CATALOG:
        from equity_risk_engine.persistence.backtest_artifacts import (
            BacktestArtifactError,
            read_backtest_source_cell,
        )

        try:
            return read_backtest_source_cell(
                package,
                locator,
                expected_attempt_id=expected_attempt_id,
                consumed_fields_understood=consumed_fields_understood,
            )
        except BacktestArtifactError as exc:
            raise PersistenceContractError(exc.code, field=exc.field) from None
    if locator.source_relative_path.endswith(".parquet") or locator.source_schema_name.startswith(
        "retail-"
    ):
        from equity_risk_engine.persistence.retail_results import (
            RetailResultArtifactError,
            read_format_aware_source_cell,
        )

        try:
            return read_format_aware_source_cell(
                package,
                locator,
                expected_attempt_id=expected_attempt_id,
                consumed_fields_understood=consumed_fields_understood,
            )
        except RetailResultArtifactError as exc:
            raise PersistenceContractError(exc.code, field=exc.field) from None
    checked_package = validate_sealed_package(package)
    if type(expected_attempt_id) is not str or expected_attempt_id != checked_package.attempt_id:
        raise _error("SEALED_PACKAGE_ATTEMPT_MISMATCH", "attempt_id")
    catalog = dict(checked_package.schema_catalog)
    writer_version = catalog.get(locator.source_schema_name)
    if writer_version is None:
        raise _error("SOURCE_CELL_SCHEMA_MISMATCH", "source_schema_name")
    require_schema_compatible(
        writer_version,
        locator.source_schema_version,
        consumed_fields_understood=consumed_fields_understood,
    )
    files = _file_map(checked_package)
    content = files.get(locator.source_relative_path)
    if content is None:
        raise _error("SOURCE_CELL_NOT_FOUND", "source_relative_path")
    try:
        decoded = json.loads(content)
        primary_key = json.loads(locator.source_primary_key_json)
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError):
        raise _error("SOURCE_CELL_NOT_FOUND", "source_content") from None
    if not isinstance(decoded, list) or not isinstance(primary_key, dict):
        raise _error("SOURCE_CELL_NOT_FOUND", "source_content")
    matches = [
        row
        for row in decoded
        if isinstance(row, dict)
        and all(key in row and row[key] == value for key, value in primary_key.items())
    ]
    if len(matches) != 1 or locator.source_field not in matches[0]:
        raise _error("SOURCE_CELL_NOT_FOUND", "source_primary_key")
    return matches[0][locator.source_field]
