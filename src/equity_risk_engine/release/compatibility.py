"""D154 artifact registry, compatibility dispatch, migration, and retention policy."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from hashlib import sha256
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, TypeAlias, cast

from equity_risk_engine.domain.calculation import RunType
from equity_risk_engine.domain.canonical import canonical_json, canonical_sha256_id

SchemaKey: TypeAlias = tuple[str, str]
ClosedValue: TypeAlias = None | bool | int | float | str
PackageValidator: TypeAlias = Callable[[object, object], object]

PACKAGED_ARTIFACT_SCHEMA_PATHS: Final = frozenset(
    {
        "backtest-evaluation.v2.schema.json",
        "backtest-evidence.v2.schema.json",
        "backtest-forecast.v2.schema.json",
        "backtest-protocol.v2.schema.json",
        "backtest-realization.v2.schema.json",
        "conditional-volatility-fit.v2.schema.json",
        "conditional-volatility-state.v2.schema.json",
        "contribution.v1.schema.json",
        "contribution.v2.schema.json",
        "dashboard-source-join.v2.schema.json",
        "diagnostics.v1.schema.json",
        "diagnostics.v2.schema.json",
        "fitted-model.v2.schema.json",
        "model-governance-record.v2.schema.json",
        "model-result.v1.schema.json",
        "model-result.v2.schema.json",
        "promotion-assessment.v2.schema.json",
        "report-context.v1.schema.json",
        "report-context.v2.schema.json",
        "report-reconciliation.v1.schema.json",
        "report-reconciliation.v2.schema.json",
        "retail-analytics.v1.schema.json",
        "retail-correlation.v1.schema.json",
        "retail-holding.v1.schema.json",
        "retail-result-context.v1.schema.json",
        "risk-summary.v1.schema.json",
        "risk-summary.v2.schema.json",
        "scenario-factor-state.v2.schema.json",
        "scenario-pnl.v1.schema.json",
        "scenario-pnl.v2.schema.json",
        "student-t-profile.v2.schema.json",
        "tail-cluster.v2.schema.json",
        "tail-scenario-position.v1.schema.json",
        "tail-scenario-position.v2.schema.json",
        "tail-scenario.v1.schema.json",
        "tail-scenario.v2.schema.json",
    }
)
RELEASE_CONTROL_SCHEMA_PATHS: Final = frozenset({"release-manifest.v1.schema.json"})
PACKAGED_SCHEMA_PATHS: Final = PACKAGED_ARTIFACT_SCHEMA_PATHS | RELEASE_CONTROL_SCHEMA_PATHS

_SCHEMA_VERSION = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$", re.ASCII)
_SHA256_ID = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)

_RISK_NAMES: Final = frozenset(
    {
        "contribution",
        "diagnostics",
        "model-result",
        "risk-summary",
        "scenario-pnl",
        "tail-scenario-position",
        "tail-scenario",
    }
)
_ADVANCED_NAMES: Final = frozenset(
    {
        "conditional-volatility-fit",
        "conditional-volatility-state",
        "contribution",
        "diagnostics",
        "fitted-model",
        "model-result",
        "risk-summary",
        "scenario-factor-state",
        "scenario-pnl",
        "student-t-profile",
        "tail-cluster",
        "tail-scenario-position",
        "tail-scenario",
    }
)
_RETAIL_NAMES: Final = frozenset(
    {"retail-analytics", "retail-correlation", "retail-holding", "retail-result-context"}
)
_BACKTEST_JSON_NAMES: Final = frozenset(
    {
        "backtest-evaluation",
        "backtest-evidence",
        "backtest-forecast",
        "backtest-protocol",
        "backtest-realization",
        "dashboard-source-join",
        "model-governance-record",
        "promotion-assessment",
    }
)
_REPORT_NAMES: Final = frozenset({"report-context", "report-reconciliation"})
_M6_RUN_TYPES: Final = frozenset(
    {
        RunType.BACKTEST_PROTOCOL,
        RunType.BACKTEST_FORECAST,
        RunType.HPL_REALIZATION,
        RunType.TOTAL_RETURN_REALIZATION,
        RunType.BACKTEST_EVALUATION_SNAPSHOT,
        RunType.BACKTEST_EVIDENCE,
        RunType.BACKTEST_PROMOTION_ASSESSMENT,
    }
)


class ReleaseCompatibilityError(ValueError):
    """Stable registry, compatibility, dispatch, or migration failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: str, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> ReleaseCompatibilityError:
    return ReleaseCompatibilityError(code, field=field)


class ArtifactFamily(StrEnum):
    """Validator-owned artifact family, including internal release control."""

    RISK_V1 = "RISK_V1"
    ADVANCED_RISK_V2 = "ADVANCED_RISK_V2"
    RETAIL_RESULT_V1 = "RETAIL_RESULT_V1"
    BACKTEST_V2 = "BACKTEST_V2"
    REPORT_V1 = "REPORT_V1"
    REPORT_V2 = "REPORT_V2"
    RELEASE_CONTROL_V1 = "RELEASE_CONTROL_V1"


class CompatibilityDisposition(StrEnum):
    """Registry-derived schema compatibility result."""

    COMPATIBLE = "COMPATIBLE"
    INCOMPATIBLE = "INCOMPATIBLE"


class CompatibilityRoute(StrEnum):
    """Exact existing validator family selected for a sealed package."""

    RISK_V1 = "RISK_V1"
    ADVANCED_RISK_V2 = "ADVANCED_RISK_V2"
    RETAIL_RESULT_V1 = "RETAIL_RESULT_V1"
    BACKTEST_V2 = "BACKTEST_V2"
    REPORT_V1 = "REPORT_V1"
    REPORT_V2 = "REPORT_V2"


class RetentionClass(StrEnum):
    """Pure retention classification; this module intentionally exposes no deletion API."""

    RETAIN_INDEFINITELY = "RETAIN_INDEFINITELY"
    RETAIN = "RETAIN"
    CACHE_DELETION_ELIGIBLE = "CACHE_DELETION_ELIGIBLE"


class RetentionKind(StrEnum):
    """Exhaustive Release 1 artifact/evidence kinds accepted by the classifier."""

    ACCEPTED_MILESTONE_EVIDENCE = "ACCEPTED_MILESTONE_EVIDENCE"
    ACCEPTED_PROMOTION_EVIDENCE = "ACCEPTED_PROMOTION_EVIDENCE"
    ACCEPTED_AUDIT_EVIDENCE = "ACCEPTED_AUDIT_EVIDENCE"
    ACCEPTED_BENCHMARK_EVIDENCE = "ACCEPTED_BENCHMARK_EVIDENCE"
    ACCEPTED_RELEASE_EVIDENCE = "ACCEPTED_RELEASE_EVIDENCE"
    ACCEPTED_ROLLBACK_EVIDENCE = "ACCEPTED_ROLLBACK_EVIDENCE"
    ACCEPTED_HOTFIX_EVIDENCE = "ACCEPTED_HOTFIX_EVIDENCE"
    ACCEPTED_REFERENCE_EVIDENCE = "ACCEPTED_REFERENCE_EVIDENCE"
    SEALED_CALCULATION_ATTEMPT = "SEALED_CALCULATION_ATTEMPT"
    SEALED_REPORT_ATTEMPT = "SEALED_REPORT_ATTEMPT"
    REPRODUCIBLE_CACHE = "REPRODUCIBLE_CACHE"


@dataclass(frozen=True, slots=True)
class ConsumedField:
    """One consumed field path and exact type/constraint signature."""

    field_path: str
    type_signature: str


@dataclass(frozen=True, slots=True)
class ClosedEnum:
    """One closed-value path and the values understood by the current reader."""

    field_path: str
    understood_values: tuple[ClosedValue, ...]


@dataclass(frozen=True, slots=True)
class ArtifactSchemaSurface:
    """Machine-derived field and closed-enum surface for one schema version."""

    schema_name: str
    schema_version: str
    consumed_fields: tuple[ConsumedField, ...]
    closed_enums: tuple[ClosedEnum, ...]


@dataclass(frozen=True, slots=True)
class ArtifactFormatDescriptor:
    """One immutable public artifact or internal release-control format descriptor."""

    schema_name: str
    schema_version: str
    media_type: str
    physical_format: str
    packaged_schema_path: str | None
    packaged_schema_digest: str | None
    owner_family: ArtifactFamily
    supported_run_types: tuple[RunType, ...]
    reader_id: str
    writer_id: str | None
    path_policy: str
    primary_key: tuple[str, ...]
    surface: ArtifactSchemaSurface

    @property
    def key(self) -> SchemaKey:
        return (self.schema_name, self.schema_version)

    def canonical_payload(self) -> dict[str, object]:
        return {
            "closed_enums": [
                {"field_path": row.field_path, "understood_values": list(row.understood_values)}
                for row in self.surface.closed_enums
            ],
            "consumed_fields": [
                {"field_path": row.field_path, "type_signature": row.type_signature}
                for row in self.surface.consumed_fields
            ],
            "media_type": self.media_type,
            "owner_family": self.owner_family.value,
            "packaged_schema_digest": self.packaged_schema_digest,
            "packaged_schema_path": self.packaged_schema_path,
            "path_policy": self.path_policy,
            "physical_format": self.physical_format,
            "primary_key": list(self.primary_key),
            "reader_id": self.reader_id,
            "schema_name": self.schema_name,
            "schema_version": self.schema_version,
            "supported_run_types": [item.value for item in self.supported_run_types],
            "writer_id": self.writer_id,
        }

    @property
    def descriptor_id(self) -> str:
        return canonical_sha256_id(self.canonical_payload())


@dataclass(frozen=True, slots=True)
class CompatibilityAssessment:
    """One explicit compatibility result without a caller-provided trust boolean."""

    schema_name: str
    disposition: CompatibilityDisposition
    reason_code: str | None
    reader_descriptor_id: str | None
    writer_version: str
    writer_schema_digest: str

    def require_compatible(self) -> CompatibilityAssessment:
        if self.disposition is not CompatibilityDisposition.COMPATIBLE:
            raise _error(self.reason_code or "SCHEMA_INCOMPATIBLE", "schema_version")
        return self


_DISPATCH_EVIDENCE_PROVENANCE = object()


@dataclass(frozen=True, slots=True, init=False)
class CompatibilityDispatchEvidence:
    """Immutable package-bound proof produced only by compatibility dispatch."""

    route: CompatibilityRoute
    original_catalog: tuple[SchemaKey, ...]
    routing_catalog: tuple[SchemaKey, ...]
    assessments: tuple[CompatibilityAssessment, ...]
    writer_schemas: tuple[tuple[str, bytes], ...] = field(repr=False)
    calculation_id: str
    attempt_id: str
    checksum_manifest_hash: str
    _provenance: object

    @classmethod
    def _create(
        cls,
        *,
        package: object,
        route: CompatibilityRoute,
        original_catalog: tuple[SchemaKey, ...],
        routing_catalog: tuple[SchemaKey, ...],
        assessments: tuple[CompatibilityAssessment, ...],
        writer_schemas: tuple[tuple[str, bytes], ...],
    ) -> CompatibilityDispatchEvidence:
        from equity_risk_engine.persistence.contracts import SealedPackage

        if type(package) is not SealedPackage:
            raise _error("COMPATIBILITY_PACKAGE_INVALID", "package")
        checked = package
        result = object.__new__(cls)
        object.__setattr__(result, "route", route)
        object.__setattr__(result, "original_catalog", original_catalog)
        object.__setattr__(result, "routing_catalog", routing_catalog)
        object.__setattr__(result, "assessments", assessments)
        object.__setattr__(result, "writer_schemas", writer_schemas)
        object.__setattr__(result, "calculation_id", checked.calculation_id)
        object.__setattr__(result, "attempt_id", checked.attempt_id)
        object.__setattr__(result, "checksum_manifest_hash", checked.checksum_manifest_hash)
        object.__setattr__(result, "_provenance", _DISPATCH_EVIDENCE_PROVENANCE)
        return result

    def require_package(
        self,
        package: object,
        *,
        route: CompatibilityRoute,
    ) -> Mapping[str, str]:
        """Revalidate provenance, exact package binding, and every normalized row."""

        from equity_risk_engine.persistence.contracts import (
            PersistenceContractError,
            validate_sealed_package,
        )

        if type(self) is not CompatibilityDispatchEvidence or (
            self._provenance is not _DISPATCH_EVIDENCE_PROVENANCE
        ):
            raise _error("COMPATIBILITY_EVIDENCE_INVALID", "compatibility_evidence")
        try:
            checked = validate_sealed_package(package)
        except PersistenceContractError as exc:
            raise _error(str(exc.code), exc.field) from None
        if (
            self.route is not route
            or self.original_catalog != checked.schema_catalog
            or self.calculation_id != checked.calculation_id
            or self.attempt_id != checked.attempt_id
            or self.checksum_manifest_hash != checked.checksum_manifest_hash
        ):
            raise _error("COMPATIBILITY_EVIDENCE_PACKAGE_MISMATCH", "compatibility_evidence")
        original = dict(self.original_catalog)
        routing = dict(self.routing_catalog)
        if set(original) != set(routing):
            raise _error("COMPATIBILITY_EVIDENCE_INVALID", "routing_catalog")
        assessed = {row.schema_name: row for row in self.assessments}
        schema_bytes = dict(self.writer_schemas)
        if len(assessed) != len(self.assessments):
            raise _error("COMPATIBILITY_EVIDENCE_INVALID", "assessments")
        for name, writer_version in original.items():
            reader_version = routing[name]
            if writer_version == reader_version:
                continue
            assessment = assessed.get(name)
            content = schema_bytes.get(name)
            descriptor = FINANCIAL_ARTIFACT_REGISTRY.get((name, reader_version))
            if (
                assessment is None
                or content is None
                or assess_schema_compatibility(
                    schema_name=name,
                    writer_schema_bytes=content,
                )
                != assessment
                or assessment.writer_version != writer_version
                or assessment.disposition is not CompatibilityDisposition.COMPATIBLE
                or assessment.reason_code is not None
                or descriptor is None
                or assessment.reader_descriptor_id != descriptor.descriptor_id
            ):
                raise _error("COMPATIBILITY_EVIDENCE_INVALID", name)
        if set(assessed) - {name for name in original if original[name] != routing[name]}:
            raise _error("COMPATIBILITY_EVIDENCE_INVALID", "assessments")
        if set(schema_bytes) != set(assessed):
            raise _error("COMPATIBILITY_EVIDENCE_INVALID", "writer_schemas")
        return MappingProxyType(original)

    @property
    def writer_schema_bytes(self) -> Mapping[str, bytes]:
        """Exact immutable writer schemas whose derived assessments changed routing."""

        if self._provenance is not _DISPATCH_EVIDENCE_PROVENANCE:
            raise _error("COMPATIBILITY_EVIDENCE_INVALID", "compatibility_evidence")
        return MappingProxyType(dict(self.writer_schemas))


def _schema_root() -> Path:
    packaged = Path(__file__).resolve().parents[1] / "schemas"
    if packaged.is_dir():
        return packaged
    source = Path(__file__).resolve().parents[3] / "schemas"
    if source.is_dir():
        return source
    raise _error("RELEASE_SCHEMA_SOURCE_MISSING", "schemas")


def _reject_duplicate_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_nonfinite(value: str) -> None:
    raise ValueError(value)


def _decode_schema(content: bytes) -> dict[str, Any]:
    try:
        decoded = json.loads(
            content,
            object_pairs_hook=_reject_duplicate_pairs,
            parse_constant=_reject_nonfinite,
        )
    except (UnicodeError, json.JSONDecodeError, ValueError):
        raise _error("RELEASE_SCHEMA_SOURCE_INVALID", "schema") from None
    if type(decoded) is not dict:
        raise _error("RELEASE_SCHEMA_SOURCE_INVALID", "schema")
    return cast(dict[str, Any], decoded)


def _schema_identity(schema: Mapping[str, Any]) -> SchemaKey:
    raw_name = schema.get("schema_name")
    raw_version = schema.get("schema_version")
    properties = schema.get("properties")
    if type(properties) is dict:
        raw_name = raw_name or cast(dict[str, Any], properties).get("schema_name", {}).get("const")
        raw_version = raw_version or cast(dict[str, Any], properties).get("schema_version", {}).get(
            "const"
        )
    if (
        type(raw_name) is not str
        or not raw_name
        or type(raw_version) is not str
        or _SCHEMA_VERSION.fullmatch(raw_version) is None
    ):
        raise _error("RELEASE_SCHEMA_IDENTITY_INVALID", "schema")
    return (raw_name, raw_version)


def _field_signature(value: object, *, field_name: str, required: bool) -> str:
    if type(value) is not dict:
        return canonical_sha256_id({"required": required, "schema": value})
    reduced: dict[str, object] = {}
    for key, item in cast(dict[str, object], value).items():
        if key in {"properties", "$defs"}:
            continue
        if field_name == "schema_version" and key == "const":
            reduced["type"] = "string"
            continue
        if key == "items" and type(item) is dict and "properties" in cast(dict[str, object], item):
            reduced[key] = {
                child_key: child_value
                for child_key, child_value in cast(dict[str, object], item).items()
                if child_key != "properties"
            }
        else:
            reduced[key] = item
    return canonical_sha256_id({"required": required, "schema": reduced})


def _closed_values(value: object) -> tuple[ClosedValue, ...] | None:
    if type(value) is not list or not value:
        return None
    typed = cast(list[object], value)
    if any(item is not None and type(item) not in {bool, int, float, str} for item in typed):
        return None
    return tuple(sorted(cast(list[ClosedValue], typed), key=canonical_json))


def _json_surface(schema: Mapping[str, Any]) -> ArtifactSchemaSurface:
    schema_name, schema_version = _schema_identity(schema)
    fields: dict[str, str] = {}
    enums: dict[str, tuple[ClosedValue, ...]] = {}

    def visit(value: object, pointer: str) -> None:
        if type(value) is dict:
            typed = cast(dict[str, object], value)
            properties = typed.get("properties")
            if type(properties) is dict:
                raw_required = typed.get("required", [])
                if type(raw_required) is not list or any(
                    type(item) is not str for item in cast(list[object], raw_required)
                ):
                    raise _error("RELEASE_SCHEMA_SURFACE_INVALID", schema_name)
                required = set(cast(list[str], raw_required))
                for name, field_schema in cast(dict[str, object], properties).items():
                    field_pointer = f"{pointer}/properties/{name}"
                    fields[field_pointer] = _field_signature(
                        field_schema,
                        field_name=name,
                        required=name in required,
                    )
                    if type(field_schema) is dict:
                        field_value = cast(dict[str, object], field_schema)
                        understood = _closed_values(field_value.get("enum"))
                        if (
                            understood is None
                            and "const" in field_value
                            and name != "schema_version"
                        ):
                            understood = _closed_values([field_value["const"]])
                        if understood is not None:
                            enums[field_pointer] = understood
            for key, item in typed.items():
                visit(item, f"{pointer}/{key}")
        elif type(value) is list:
            for index, item in enumerate(cast(list[object], value)):
                visit(item, f"{pointer}/{index}")

    if type(schema.get("fields")) is list:
        for raw in cast(list[object], schema["fields"]):
            if (
                type(raw) is not list
                or len(raw) != 3
                or type(raw[0]) is not str
                or type(raw[1]) is not str
                or type(raw[2]) is not bool
            ):
                raise _error("RELEASE_SCHEMA_SURFACE_INVALID", schema_name)
            name, data_type, nullable = cast(list[object], raw)
            fields[f"/fields/{name}"] = f"{data_type};nullable={str(nullable).lower()}"
        closed = schema.get("closed_values", {})
        if type(closed) is not dict:
            raise _error("RELEASE_SCHEMA_SURFACE_INVALID", schema_name)
        for name, raw_values in cast(dict[str, object], closed).items():
            understood = _closed_values(raw_values)
            if understood is None:
                raise _error("RELEASE_SCHEMA_SURFACE_INVALID", schema_name)
            enums[f"/fields/{name}"] = understood
    else:
        visit(dict(schema), "")
    return ArtifactSchemaSurface(
        schema_name=schema_name,
        schema_version=schema_version,
        consumed_fields=tuple(ConsumedField(*row) for row in sorted(fields.items())),
        closed_enums=tuple(ClosedEnum(*row) for row in sorted(enums.items())),
    )


def _derive_json_schema_surface(content: object) -> ArtifactSchemaSurface:
    """Derive a compatibility surface from exact duplicate-free finite schema bytes."""

    if type(content) is not bytes:
        raise _error("RELEASE_SCHEMA_SOURCE_INVALID", "content")
    return _json_surface(_decode_schema(content))


def _family(name: str, version: str) -> ArtifactFamily:
    if name == "release-manifest" and version == "1.0":
        return ArtifactFamily.RELEASE_CONTROL_V1
    if name in _REPORT_NAMES:
        return ArtifactFamily.REPORT_V1 if version == "1.0" else ArtifactFamily.REPORT_V2
    if name in _RETAIL_NAMES and version == "1.0":
        return ArtifactFamily.RETAIL_RESULT_V1
    if name in _BACKTEST_JSON_NAMES and version == "2.0":
        return ArtifactFamily.BACKTEST_V2
    if name in _RISK_NAMES and version == "1.0":
        return ArtifactFamily.RISK_V1
    if name in _ADVANCED_NAMES and version == "2.0":
        return ArtifactFamily.ADVANCED_RISK_V2
    raise _error("RELEASE_SCHEMA_FAMILY_UNKNOWN", f"{name}.v{version}")


def _family_contract(
    family: ArtifactFamily,
) -> tuple[tuple[RunType, ...], str, str | None]:
    if family is ArtifactFamily.RISK_V1:
        return (
            (RunType.DAILY_RISK,),
            "equity_risk_engine.persistence.risk_artifacts.validate_risk_artifact_package",
            "equity_risk_engine.persistence.risk_artifacts.build_risk_sealed_package",
        )
    if family is ArtifactFamily.ADVANCED_RISK_V2:
        return (
            (RunType.DAILY_RISK,),
            "equity_risk_engine.persistence.advanced_risk_artifacts.validate_advanced_risk_artifact_package",
            "equity_risk_engine.persistence.advanced_risk_artifacts.build_advanced_risk_sealed_package",
        )
    if family is ArtifactFamily.RETAIL_RESULT_V1:
        return (
            (RunType.DAILY_RISK,),
            "equity_risk_engine.persistence.retail_results.validate_retail_result_package_compatible",
            "equity_risk_engine.persistence.retail_results.extend_retail_result_package",
        )
    if family is ArtifactFamily.BACKTEST_V2:
        return (
            tuple(sorted(_M6_RUN_TYPES, key=lambda item: item.value)),
            "equity_risk_engine.persistence.backtest_artifacts.validate_backtest_package",
            "equity_risk_engine.persistence.backtest_artifacts.build_backtest_sealed_package",
        )
    if family is ArtifactFamily.REPORT_V1:
        return (
            (RunType.REPORT_RENDER,),
            "equity_risk_engine.reporting.retail_report.validate_retail_report_package",
            "equity_risk_engine.reporting.retail_report.DeterministicRetailReportRenderer",
        )
    if family is ArtifactFamily.REPORT_V2:
        return (
            (RunType.REPORT_RENDER,),
            "equity_risk_engine.reporting.joined_reviewer_report.validate_joined_reviewer_report",
            "equity_risk_engine.reporting.joined_reviewer_report.DeterministicJoinedReviewerReportRenderer",
        )
    return (
        (),
        "equity_risk_engine.release.contracts.ReleaseManifest",
        None,
    )


def _physical_contract(schema: Mapping[str, Any]) -> tuple[str, str]:
    physical = schema.get("format")
    if type(physical) is not str:
        physical = (
            "CANONICAL_JSON_ARRAY" if schema.get("type") == "array" else "CANONICAL_JSON_OBJECT"
        )
    media_type = "application/vnd.apache.parquet" if physical == "PARQUET" else "application/json"
    return (physical, media_type)


def _packaged_descriptor(path: Path) -> ArtifactFormatDescriptor:
    content = path.read_bytes()
    schema = _decode_schema(content)
    surface = _json_surface(schema)
    family = _family(surface.schema_name, surface.schema_version)
    run_types, reader_id, writer_id = _family_contract(family)
    physical, media_type = _physical_contract(schema)
    raw_key = schema.get("primary_key", [])
    if type(raw_key) is not list or any(type(item) is not str for item in raw_key):
        raise _error("RELEASE_SCHEMA_PRIMARY_KEY_INVALID", path.name)
    path_policy = schema.get("path", "VALIDATOR_OWNED_FAMILY_PATH")
    if type(path_policy) is not str or not path_policy:
        raise _error("RELEASE_SCHEMA_PATH_POLICY_INVALID", path.name)
    return ArtifactFormatDescriptor(
        schema_name=surface.schema_name,
        schema_version=surface.schema_version,
        media_type=media_type,
        physical_format=physical,
        packaged_schema_path=path.name,
        packaged_schema_digest=f"sha256-{sha256(content).hexdigest()}",
        owner_family=family,
        supported_run_types=run_types,
        reader_id=reader_id,
        writer_id=writer_id,
        path_policy=path_policy,
        primary_key=tuple(cast(list[str], raw_key)),
        surface=surface,
    )


def _backtest_table_descriptors() -> tuple[ArtifactFormatDescriptor, ...]:
    from equity_risk_engine.backtesting.schemas import BACKTEST_TABLE_CONTRACTS

    run_types, reader_id, writer_id = _family_contract(ArtifactFamily.BACKTEST_V2)
    descriptors: list[ArtifactFormatDescriptor] = []
    for name, contract in sorted(BACKTEST_TABLE_CONTRACTS.items()):
        surface = ArtifactSchemaSurface(
            schema_name=name,
            schema_version=contract.schema_version,
            consumed_fields=tuple(
                ConsumedField(
                    f"/fields/{field.name}",
                    f"{field.type};nullable={str(field.nullable).lower()}",
                )
                for field in contract.arrow_schema
            ),
            closed_enums=(),
        )
        descriptors.append(
            ArtifactFormatDescriptor(
                schema_name=name,
                schema_version=contract.schema_version,
                media_type="application/vnd.apache.parquet",
                physical_format="PARQUET",
                packaged_schema_path=None,
                packaged_schema_digest=None,
                owner_family=ArtifactFamily.BACKTEST_V2,
                supported_run_types=run_types,
                reader_id=reader_id,
                writer_id=writer_id,
                path_policy=contract.relative_path_template,
                primary_key=contract.primary_key,
                surface=surface,
            )
        )
    return tuple(descriptors)


def _report_html_descriptor(version: str) -> ArtifactFormatDescriptor:
    family = ArtifactFamily.REPORT_V1 if version == "1.0" else ArtifactFamily.REPORT_V2
    run_types, reader_id, writer_id = _family_contract(family)
    path = "report/report.v1.html" if version == "1.0" else "report/report.v2.html"
    surface = ArtifactSchemaSurface(
        schema_name="report-html",
        schema_version=version,
        consumed_fields=(ConsumedField("/document", "VALIDATOR_OWNED_SELF_CONTAINED_HTML"),),
        closed_enums=(),
    )
    return ArtifactFormatDescriptor(
        schema_name="report-html",
        schema_version=version,
        media_type="text/html; charset=utf-8",
        physical_format="VALIDATED_SELF_CONTAINED_HTML",
        packaged_schema_path=None,
        packaged_schema_digest=None,
        owner_family=family,
        supported_run_types=run_types,
        reader_id=reader_id,
        writer_id=writer_id,
        path_policy=path,
        primary_key=(),
        surface=surface,
    )


def _build_registry() -> Mapping[SchemaKey, ArtifactFormatDescriptor]:
    root = _schema_root()
    actual = frozenset(path.name for path in root.glob("*.schema.json"))
    if actual != PACKAGED_SCHEMA_PATHS:
        raise _error("RELEASE_SCHEMA_INVENTORY_INVALID", "schemas")
    descriptors = [*(_packaged_descriptor(root / name) for name in sorted(actual))]
    descriptors.extend(_backtest_table_descriptors())
    descriptors.extend((_report_html_descriptor("1.0"), _report_html_descriptor("2.0")))
    registry = {descriptor.key: descriptor for descriptor in descriptors}
    if len(registry) != len(descriptors):
        raise _error("RELEASE_FORMAT_REGISTRY_DUPLICATE", "registry")
    return MappingProxyType(registry)


ARTIFACT_FORMAT_REGISTRY: Final = _build_registry()
FINANCIAL_ARTIFACT_REGISTRY: Final = MappingProxyType(
    {
        key: value
        for key, value in ARTIFACT_FORMAT_REGISTRY.items()
        if value.owner_family is not ArtifactFamily.RELEASE_CONTROL_V1
    }
)
ARTIFACT_FORMAT_REGISTRY_ID: Final = canonical_sha256_id(
    [ARTIFACT_FORMAT_REGISTRY[key].canonical_payload() for key in sorted(ARTIFACT_FORMAT_REGISTRY)]
)


def assess_schema_compatibility(
    *,
    schema_name: object,
    writer_schema_bytes: object,
) -> CompatibilityAssessment:
    """Assess compatibility from exact schema bytes, never a caller-asserted surface."""

    if type(schema_name) is not str or type(writer_schema_bytes) is not bytes:
        raise _error("SCHEMA_COMPATIBILITY_INPUT_INVALID", "schema")
    writer_schema_digest = f"sha256-{sha256(writer_schema_bytes).hexdigest()}"
    writer_surface = _derive_json_schema_surface(writer_schema_bytes)
    if writer_surface.schema_name != schema_name:
        raise _error("SCHEMA_COMPATIBILITY_INPUT_INVALID", "schema_name")
    match = _SCHEMA_VERSION.fullmatch(writer_surface.schema_version)
    if match is None:
        raise _error("SCHEMA_COMPATIBILITY_INPUT_INVALID", "schema_version")
    writer_major, writer_minor = int(match.group(1)), int(match.group(2))
    candidates = [
        descriptor
        for (name, version), descriptor in FINANCIAL_ARTIFACT_REGISTRY.items()
        if name == schema_name and int(version.split(".", maxsplit=1)[0]) == writer_major
    ]
    if not candidates:
        return CompatibilityAssessment(
            schema_name,
            CompatibilityDisposition.INCOMPATIBLE,
            "SCHEMA_MAJOR_UNKNOWN",
            None,
            writer_surface.schema_version,
            writer_schema_digest,
        )
    reader = max(candidates, key=lambda item: int(item.schema_version.split(".", maxsplit=1)[1]))
    reader_minor = int(reader.schema_version.split(".", maxsplit=1)[1])
    exact = FINANCIAL_ARTIFACT_REGISTRY.get((schema_name, writer_surface.schema_version))
    if writer_minor < reader_minor and exact is None:
        return CompatibilityAssessment(
            schema_name,
            CompatibilityDisposition.INCOMPATIBLE,
            "SCHEMA_VERSION_UNREGISTERED",
            reader.descriptor_id,
            writer_surface.schema_version,
            writer_schema_digest,
        )
    reference = exact or reader
    writer_enums = {row.field_path: row.understood_values for row in writer_surface.closed_enums}
    if any(
        writer_enums.get(closed.field_path) != closed.understood_values
        for closed in reference.surface.closed_enums
    ):
        return CompatibilityAssessment(
            schema_name,
            CompatibilityDisposition.INCOMPATIBLE,
            "SCHEMA_CLOSED_ENUM_INCOMPATIBLE",
            reference.descriptor_id,
            writer_surface.schema_version,
            writer_schema_digest,
        )
    writer_fields = {row.field_path: row.type_signature for row in writer_surface.consumed_fields}
    if any(
        writer_fields.get(field.field_path) != field.type_signature
        for field in reference.surface.consumed_fields
    ):
        return CompatibilityAssessment(
            schema_name,
            CompatibilityDisposition.INCOMPATIBLE,
            "SCHEMA_CONSUMED_FIELD_INCOMPATIBLE",
            reference.descriptor_id,
            writer_surface.schema_version,
            writer_schema_digest,
        )
    return CompatibilityAssessment(
        schema_name,
        CompatibilityDisposition.COMPATIBLE,
        None,
        reference.descriptor_id,
        writer_surface.schema_version,
        writer_schema_digest,
    )


def _checked_catalog(value: object) -> tuple[SchemaKey, ...]:
    if not isinstance(value, Mapping):
        raise _error("COMPATIBILITY_CATALOG_INVALID", "schema_catalog")
    rows: list[SchemaKey] = []
    for raw_name, raw_version in cast(Mapping[object, object], value).items():
        if type(raw_name) is not str or type(raw_version) is not str:
            raise _error("COMPATIBILITY_CATALOG_INVALID", "schema_catalog")
        key = (raw_name, raw_version)
        if key not in FINANCIAL_ARTIFACT_REGISTRY:
            raise _error("COMPATIBILITY_SCHEMA_UNKNOWN", "schema_catalog")
        rows.append(key)
    rows.sort()
    if len(rows) != len(set(rows)):
        raise _error("COMPATIBILITY_CATALOG_INVALID", "schema_catalog")
    return tuple(rows)


def _dispatch_catalog(
    value: object,
    *,
    writer_schema_bytes: object,
) -> tuple[
    tuple[SchemaKey, ...],
    tuple[CompatibilityAssessment, ...],
    tuple[tuple[str, bytes], ...],
]:
    """Normalize proven higher minors solely for validator-route selection."""

    if not isinstance(value, Mapping):
        raise _error("COMPATIBILITY_CATALOG_INVALID", "schema_catalog")
    raw_rows: list[SchemaKey] = []
    for raw_name, raw_version in cast(Mapping[object, object], value).items():
        if (
            type(raw_name) is not str
            or not raw_name
            or type(raw_version) is not str
            or _SCHEMA_VERSION.fullmatch(raw_version) is None
        ):
            raise _error("COMPATIBILITY_CATALOG_INVALID", "schema_catalog")
        raw_rows.append((raw_name, raw_version))
    raw_rows.sort()
    if len(raw_rows) != len(set(raw_rows)):
        raise _error("COMPATIBILITY_CATALOG_INVALID", "schema_catalog")

    if writer_schema_bytes is None:
        schema_sources: Mapping[object, object] = {}
    elif isinstance(writer_schema_bytes, Mapping):
        schema_sources = MappingProxyType(dict(cast(Mapping[object, object], writer_schema_bytes)))
    else:
        raise _error("COMPATIBILITY_SCHEMA_BYTES_INVALID", "writer_schema_bytes")
    if any(
        type(name) is not str or type(content) is not bytes
        for name, content in schema_sources.items()
    ):
        raise _error("COMPATIBILITY_SCHEMA_BYTES_INVALID", "writer_schema_bytes")
    catalog_names = {name for name, _ in raw_rows}
    if not set(cast(Mapping[str, bytes], schema_sources)).issubset(catalog_names):
        raise _error("COMPATIBILITY_SCHEMA_BYTES_INVALID", "writer_schema_bytes")

    normalized: list[SchemaKey] = []
    assessments: list[CompatibilityAssessment] = []
    for name, writer_version in raw_rows:
        exact = FINANCIAL_ARTIFACT_REGISTRY.get((name, writer_version))
        content = schema_sources.get(name)
        if exact is not None:
            if content is not None:
                if exact.packaged_schema_digest is None:
                    raise _error("COMPATIBILITY_SCHEMA_BYTES_UNEXPECTED", name)
                supplied_digest = f"sha256-{sha256(cast(bytes, content)).hexdigest()}"
                if supplied_digest != exact.packaged_schema_digest:
                    raise _error("COMPATIBILITY_SCHEMA_DIGEST_MISMATCH", name)
            normalized.append((name, writer_version))
            continue
        if content is None:
            raise _error("COMPATIBILITY_SCHEMA_BYTES_MISSING", name)
        assessment = assess_schema_compatibility(
            schema_name=name,
            writer_schema_bytes=content,
        )
        if assessment.writer_version != writer_version:
            raise _error("COMPATIBILITY_SCHEMA_IDENTITY_MISMATCH", name)
        assessment.require_compatible()
        descriptor_matches = tuple(
            descriptor
            for descriptor in FINANCIAL_ARTIFACT_REGISTRY.values()
            if descriptor.descriptor_id == assessment.reader_descriptor_id
        )
        if len(descriptor_matches) != 1 or descriptor_matches[0].schema_name != name:
            raise _error("COMPATIBILITY_SCHEMA_UNKNOWN", "schema_catalog")
        descriptor = descriptor_matches[0]
        normalized.append((name, descriptor.schema_version))
        if exact is None:
            assessments.append(assessment)
    if len({name for name, _ in normalized}) != len(normalized):
        raise _error("COMPATIBILITY_CATALOG_INVALID", "schema_catalog")
    higher_schema_bytes = tuple(
        (assessment.schema_name, cast(bytes, schema_sources[assessment.schema_name]))
        for assessment in assessments
    )
    return (tuple(normalized), tuple(assessments), higher_schema_bytes)


def select_compatibility_route(*, run_type: object, schema_catalog: object) -> CompatibilityRoute:
    """Select exactly one existing validator by run type and package-local catalog."""

    if type(run_type) is not RunType:
        raise _error("COMPATIBILITY_RUN_TYPE_INVALID", "run_type")
    catalog = _checked_catalog(schema_catalog)
    families = {FINANCIAL_ARTIFACT_REGISTRY[key].owner_family for key in catalog}
    if run_type in _M6_RUN_TYPES:
        if not catalog or families != {ArtifactFamily.BACKTEST_V2}:
            raise _error("COMPATIBILITY_ROUTE_AMBIGUOUS", "schema_catalog")
        return CompatibilityRoute.BACKTEST_V2
    if run_type is RunType.REPORT_RENDER:
        v1 = {
            ("report-context", "1.0"),
            ("report-html", "1.0"),
            ("report-reconciliation", "1.0"),
        }
        v2 = {
            ("report-context", "2.0"),
            ("report-html", "2.0"),
            ("report-reconciliation", "2.0"),
        }
        if set(catalog) == v1:
            return CompatibilityRoute.REPORT_V1
        if set(catalog) == v2:
            return CompatibilityRoute.REPORT_V2
        raise _error("COMPATIBILITY_ROUTE_AMBIGUOUS", "schema_catalog")
    if run_type is RunType.SCHEMA_MIGRATION:
        raise _error("MIGRATION_NOT_SUPPORTED", "run_type")
    if not catalog and run_type is RunType.DAILY_RISK:
        return CompatibilityRoute.ADVANCED_RISK_V2
    if not catalog:
        raise _error("COMPATIBILITY_ROUTE_AMBIGUOUS", "schema_catalog")
    if run_type is RunType.DAILY_RISK and ArtifactFamily.RETAIL_RESULT_V1 in families:
        if not families <= {ArtifactFamily.RETAIL_RESULT_V1, ArtifactFamily.ADVANCED_RISK_V2}:
            raise _error("COMPATIBILITY_ROUTE_AMBIGUOUS", "schema_catalog")
        return CompatibilityRoute.RETAIL_RESULT_V1
    if families == {ArtifactFamily.RISK_V1}:
        return CompatibilityRoute.RISK_V1
    if families == {ArtifactFamily.ADVANCED_RISK_V2}:
        return CompatibilityRoute.ADVANCED_RISK_V2
    raise _error("COMPATIBILITY_ROUTE_AMBIGUOUS", "schema_catalog")


def dispatch_compatible_package(
    package: object,
    *,
    writer_schema_bytes: Mapping[str, bytes] | None = None,
    report_v1_validator: PackageValidator | None = None,
    report_v2_validator: PackageValidator | None = None,
) -> object:
    """Prove routing compatibility, then delegate the original sealed package."""

    from equity_risk_engine.persistence.contracts import (
        PersistenceContractError,
        read_sealed_calculation,
        validate_sealed_package,
    )

    try:
        checked = validate_sealed_package(package)
        calculation = read_sealed_calculation(checked)
    except PersistenceContractError as exc:
        raise _error(str(exc.code), exc.field) from None
    routing_catalog, assessments, writer_schemas = _dispatch_catalog(
        dict(checked.schema_catalog),
        writer_schema_bytes=writer_schema_bytes,
    )
    route = select_compatibility_route(
        run_type=calculation.run_type,
        schema_catalog=dict(routing_catalog),
    )
    evidence = CompatibilityDispatchEvidence._create(
        package=checked,
        route=route,
        original_catalog=checked.schema_catalog,
        routing_catalog=routing_catalog,
        assessments=assessments,
        writer_schemas=writer_schemas,
    )
    if route is CompatibilityRoute.RISK_V1:
        from equity_risk_engine.persistence.risk_artifacts import (
            validate_risk_artifact_package_compatible,
        )

        return validate_risk_artifact_package_compatible(checked, evidence)
    if route is CompatibilityRoute.ADVANCED_RISK_V2:
        from equity_risk_engine.persistence.advanced_risk_artifacts import (
            validate_advanced_risk_artifact_package_compatible,
        )

        return validate_advanced_risk_artifact_package_compatible(checked, evidence)
    if route is CompatibilityRoute.RETAIL_RESULT_V1:
        from equity_risk_engine.persistence.retail_results import (
            validate_retail_result_package_compatible,
        )

        return validate_retail_result_package_compatible(checked, compatibility_evidence=evidence)
    if route is CompatibilityRoute.BACKTEST_V2:
        from equity_risk_engine.persistence.backtest_artifacts import (
            validate_backtest_package_compatible,
        )

        return validate_backtest_package_compatible(checked, compatibility_evidence=evidence)
    validator = (
        report_v1_validator if route is CompatibilityRoute.REPORT_V1 else report_v2_validator
    )
    if validator is None:
        raise _error("COMPATIBILITY_DELEGATE_REQUIRED", "report_validator")
    return validator(checked, evidence)


@dataclass(frozen=True, slots=True, init=False)
class MigrationRequest:
    """Exact immutable source and requested target catalogs for a future migration."""

    source_attempt_id: str
    source_seal_digest: str
    source_catalog: tuple[SchemaKey, ...]
    target_catalog: tuple[SchemaKey, ...]
    requested_algorithm_id: str

    def __init__(
        self,
        *,
        source_attempt_id: object,
        source_seal_digest: object,
        source_catalog: object,
        target_catalog: object,
        requested_algorithm_id: object,
    ) -> None:
        if type(source_attempt_id) is not str or not source_attempt_id:
            raise _error("MIGRATION_REQUEST_INVALID", "source_attempt_id")
        if type(source_seal_digest) is not str or _SHA256_ID.fullmatch(source_seal_digest) is None:
            raise _error("MIGRATION_REQUEST_INVALID", "source_seal_digest")
        source = _checked_catalog(source_catalog)
        target = _checked_catalog(target_catalog)
        if not source or not target or source == target:
            raise _error("MIGRATION_REQUEST_INVALID", "schema_catalog")
        if type(requested_algorithm_id) is not str or not requested_algorithm_id:
            raise _error("MIGRATION_REQUEST_INVALID", "requested_algorithm_id")
        object.__setattr__(self, "source_attempt_id", source_attempt_id)
        object.__setattr__(self, "source_seal_digest", source_seal_digest)
        object.__setattr__(self, "source_catalog", source)
        object.__setattr__(self, "target_catalog", target)
        object.__setattr__(self, "requested_algorithm_id", requested_algorithm_id)


@dataclass(frozen=True, slots=True)
class MigrationOutcome:
    """Typed Release 1 unsupported result; target bytes and target identity stay absent."""

    failure_code: str
    source_content_digest: str
    target_content: None = None
    target_artifact_id: None = None


MigrationRegistryKey: TypeAlias = tuple[tuple[SchemaKey, ...], tuple[SchemaKey, ...]]
FINANCIAL_MIGRATION_REGISTRY: Final[Mapping[MigrationRegistryKey, str]] = MappingProxyType({})


def request_financial_migration(request: object, *, source_content: object) -> MigrationOutcome:
    """Fail before target creation: Release 1 registers no financial migrations."""

    if type(request) is not MigrationRequest or type(source_content) is not bytes:
        raise _error("MIGRATION_REQUEST_INVALID", "request")
    source_digest = f"sha256-{sha256(source_content).hexdigest()}"
    return MigrationOutcome(
        failure_code="MIGRATION_NOT_SUPPORTED",
        source_content_digest=source_digest,
    )


_INDEFINITE_KINDS: Final = frozenset(
    {
        RetentionKind.ACCEPTED_MILESTONE_EVIDENCE,
        RetentionKind.ACCEPTED_PROMOTION_EVIDENCE,
        RetentionKind.ACCEPTED_AUDIT_EVIDENCE,
        RetentionKind.ACCEPTED_BENCHMARK_EVIDENCE,
        RetentionKind.ACCEPTED_RELEASE_EVIDENCE,
        RetentionKind.ACCEPTED_ROLLBACK_EVIDENCE,
        RetentionKind.ACCEPTED_HOTFIX_EVIDENCE,
        RetentionKind.ACCEPTED_REFERENCE_EVIDENCE,
    }
)


def classify_retention(kind: object) -> RetentionClass:
    """Classify retention without mutating an artifact or exposing an operational action."""

    if type(kind) is not RetentionKind:
        raise _error("RETENTION_KIND_INVALID", "kind")
    if kind in _INDEFINITE_KINDS:
        return RetentionClass.RETAIN_INDEFINITELY
    if kind in {RetentionKind.SEALED_CALCULATION_ATTEMPT, RetentionKind.SEALED_REPORT_ATTEMPT}:
        return RetentionClass.RETAIN
    if kind is RetentionKind.REPRODUCIBLE_CACHE:
        return RetentionClass.CACHE_DELETION_ELIGIBLE
    raise AssertionError("RetentionKind exhaustiveness failure")


__all__ = [
    "ARTIFACT_FORMAT_REGISTRY",
    "ARTIFACT_FORMAT_REGISTRY_ID",
    "FINANCIAL_ARTIFACT_REGISTRY",
    "FINANCIAL_MIGRATION_REGISTRY",
    "PACKAGED_ARTIFACT_SCHEMA_PATHS",
    "PACKAGED_SCHEMA_PATHS",
    "RELEASE_CONTROL_SCHEMA_PATHS",
    "ArtifactFamily",
    "ArtifactFormatDescriptor",
    "ArtifactSchemaSurface",
    "ClosedEnum",
    "CompatibilityAssessment",
    "CompatibilityDispatchEvidence",
    "CompatibilityDisposition",
    "CompatibilityRoute",
    "ConsumedField",
    "MigrationOutcome",
    "MigrationRequest",
    "ReleaseCompatibilityError",
    "RetentionClass",
    "RetentionKind",
    "assess_schema_compatibility",
    "classify_retention",
    "dispatch_compatible_package",
    "request_financial_migration",
    "select_compatibility_route",
]
