"""Focused M7-001 registry, compatibility, dispatch, migration, and retention tests."""

from __future__ import annotations

import hashlib
import inspect
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import MappingProxyType

import pytest

import equity_risk_engine.release.compatibility as compatibility_module
from equity_risk_engine.backtesting.schemas import BACKTEST_SCHEMA_CATALOG
from equity_risk_engine.domain.calculation import (
    AttemptEvent,
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.canonical import canonical_json_bytes
from equity_risk_engine.domain.market_time import parse_aware_instant
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.persistence.contracts import (
    ATTEMPT_MANIFEST_PATH,
    CALCULATION_MANIFEST_PATH,
    CHECKSUM_MANIFEST_PATH,
    SEAL_PATH,
    SealedPackage,
    build_sealed_package,
    read_sealed_artifact,
    read_sealed_calculation,
)
from equity_risk_engine.release.compatibility import (
    ARTIFACT_FORMAT_REGISTRY,
    ARTIFACT_FORMAT_REGISTRY_ID,
    FINANCIAL_ARTIFACT_REGISTRY,
    FINANCIAL_MIGRATION_REGISTRY,
    PACKAGED_ARTIFACT_SCHEMA_PATHS,
    PACKAGED_SCHEMA_PATHS,
    ArtifactFamily,
    CompatibilityDispatchEvidence,
    CompatibilityDisposition,
    CompatibilityRoute,
    MigrationRequest,
    ReleaseCompatibilityError,
    RetentionClass,
    RetentionKind,
    assess_schema_compatibility,
    classify_retention,
    dispatch_compatible_package,
    request_financial_migration,
    select_compatibility_route,
)
from equity_risk_engine.reporting.joined_reviewer_report import JOINED_REPORT_SCHEMA_CATALOG
from equity_risk_engine.reporting.retail_report import REPORT_SCHEMA_CATALOG
from tests.unit.persistence.test_m3_008_risk_artifacts import _package as _risk_package
from tests.unit.persistence.test_m4_008_advanced_risk_artifacts import (
    _analytical_artifacts,
)
from tests.unit.persistence.test_m4_008_advanced_risk_artifacts import (
    _attempt as _advanced_attempt,
)
from tests.unit.persistence.test_m4_008_advanced_risk_artifacts import (
    _calculation as _advanced_calculation,
)
from tests.unit.persistence.test_m5_001_retail_results import _extended_package
from tests.unit.persistence.test_m6_007_backtest_artifacts import _package as _backtest_package

SCHEMA_ROOT = Path(__file__).resolve().parents[3] / "schemas"


def test_registry_has_exact_packaged_and_validator_owned_format_coverage() -> None:
    packaged = [row for row in ARTIFACT_FORMAT_REGISTRY.values() if row.packaged_schema_path]
    validator_owned = [
        row for row in ARTIFACT_FORMAT_REGISTRY.values() if row.packaged_schema_path is None
    ]

    assert len(PACKAGED_ARTIFACT_SCHEMA_PATHS) == 36
    assert (
        PACKAGED_ARTIFACT_SCHEMA_PATHS | {"release-manifest.v1.schema.json"}
        == PACKAGED_SCHEMA_PATHS
    )
    assert {row.packaged_schema_path for row in packaged} == PACKAGED_SCHEMA_PATHS
    assert len(packaged) == 37
    assert len(validator_owned) == 13
    assert {(row.schema_name, row.schema_version) for row in validator_owned} == {
        *(
            (name, "2.0")
            for name in BACKTEST_SCHEMA_CATALOG
            if name
            not in {
                "backtest-protocol",
                "backtest-forecast",
                "backtest-realization",
                "backtest-evaluation",
                "backtest-evidence",
                "promotion-assessment",
                "dashboard-source-join",
            }
        ),
        ("report-html", "1.0"),
        ("report-html", "2.0"),
    }
    assert len(ARTIFACT_FORMAT_REGISTRY) == 50
    assert len(FINANCIAL_ARTIFACT_REGISTRY) == 49
    assert isinstance(ARTIFACT_FORMAT_REGISTRY, MappingProxyType)
    assert ARTIFACT_FORMAT_REGISTRY_ID == (
        "sha256-78cf1aeef2c52b3b89631d33fd850c6f7ec2c9c84d9e08ac98abf48448115c10"
    )


def test_every_packaged_descriptor_digest_matches_exact_schema_bytes() -> None:
    for descriptor in ARTIFACT_FORMAT_REGISTRY.values():
        if descriptor.packaged_schema_path is None:
            assert descriptor.packaged_schema_digest is None
            continue
        content = (SCHEMA_ROOT / descriptor.packaged_schema_path).read_bytes()
        import hashlib

        assert descriptor.packaged_schema_digest == f"sha256-{hashlib.sha256(content).hexdigest()}"
        assert descriptor.surface.schema_name == descriptor.schema_name
        assert descriptor.surface.schema_version == descriptor.schema_version
        assert descriptor.reader_id
        assert descriptor.path_policy


def test_live_catalogs_are_complete_registry_subsets_including_report_html() -> None:
    assert set(BACKTEST_SCHEMA_CATALOG.items()) <= set(FINANCIAL_ARTIFACT_REGISTRY)
    assert set(REPORT_SCHEMA_CATALOG.items()) <= set(FINANCIAL_ARTIFACT_REGISTRY)
    assert set(JOINED_REPORT_SCHEMA_CATALOG.items()) <= set(FINANCIAL_ARTIFACT_REGISTRY)
    assert FINANCIAL_ARTIFACT_REGISTRY[("report-html", "1.0")].physical_format == (
        "VALIDATED_SELF_CONTAINED_HTML"
    )
    assert FINANCIAL_ARTIFACT_REGISTRY[("report-html", "2.0")].media_type == (
        "text/html; charset=utf-8"
    )
    assert all(
        row.owner_family is ArtifactFamily.BACKTEST_V2
        for key, row in FINANCIAL_ARTIFACT_REGISTRY.items()
        if key in BACKTEST_SCHEMA_CATALOG.items()
    )


def test_current_and_proven_higher_minor_schema_bytes_are_compatible_and_bound() -> None:
    descriptor = FINANCIAL_ARTIFACT_REGISTRY[("report-context", "1.0")]
    current_bytes = (SCHEMA_ROOT / "report-context.v1.schema.json").read_bytes()
    current = assess_schema_compatibility(
        schema_name="report-context",
        writer_schema_bytes=current_bytes,
    )
    assert current.disposition is CompatibilityDisposition.COMPATIBLE
    assert current.require_compatible() is current
    assert current.writer_schema_digest == f"sha256-{hashlib.sha256(current_bytes).hexdigest()}"

    source = json.loads((SCHEMA_ROOT / "report-context.v1.schema.json").read_bytes())
    source["schema_version"] = "1.1"
    source["properties"]["schema_version"]["const"] = "1.1"
    source["properties"]["optional_future_field"] = {"type": "string"}
    source["required"].remove("persistent_warning_codes")
    source["required"].append("persistent_warning_codes")
    higher_bytes = json.dumps(source, separators=(",", ":"), sort_keys=True).encode()
    assessment = assess_schema_compatibility(
        schema_name="report-context",
        writer_schema_bytes=higher_bytes,
    )
    assert assessment.disposition is CompatibilityDisposition.COMPATIBLE
    assert assessment.reader_descriptor_id == descriptor.descriptor_id
    assert assessment.writer_schema_digest == f"sha256-{hashlib.sha256(higher_bytes).hexdigest()}"

    source["required"].remove("persistent_warning_codes")
    assert (
        assess_schema_compatibility(
            schema_name="report-context",
            writer_schema_bytes=json.dumps(source, separators=(",", ":"), sort_keys=True).encode(),
        ).reason_code
        == "SCHEMA_CONSUMED_FIELD_INCOMPATIBLE"
    )


def test_higher_minor_removed_or_changed_consumed_field_fails_closed() -> None:
    source = json.loads((SCHEMA_ROOT / "report-context.v1.schema.json").read_bytes())
    source["schema_version"] = "1.1"
    source["properties"]["schema_version"]["const"] = "1.1"
    source["properties"].pop("persistent_warning_codes")
    source["required"].remove("persistent_warning_codes")
    assessment = assess_schema_compatibility(
        schema_name="report-context",
        writer_schema_bytes=json.dumps(source, separators=(",", ":"), sort_keys=True).encode(),
    )
    assert assessment.disposition is CompatibilityDisposition.INCOMPATIBLE
    assert assessment.reason_code == "SCHEMA_CONSUMED_FIELD_INCOMPATIBLE"

    source = json.loads((SCHEMA_ROOT / "report-context.v1.schema.json").read_bytes())
    source["schema_version"] = "1.1"
    source["properties"]["schema_version"]["const"] = "1.1"
    source["properties"]["persistent_warning_codes"] = {"type": "integer"}
    assessment = assess_schema_compatibility(
        schema_name="report-context",
        writer_schema_bytes=json.dumps(source, separators=(",", ":"), sort_keys=True).encode(),
    )
    assert assessment.reason_code == "SCHEMA_CONSUMED_FIELD_INCOMPATIBLE"


def test_unknown_major_and_changed_closed_enum_fail_closed() -> None:
    source = json.loads((SCHEMA_ROOT / "diagnostics.v2.schema.json").read_bytes())
    source["properties"]["schema_version"]["const"] = "3.0"
    assessment = assess_schema_compatibility(
        schema_name="diagnostics",
        writer_schema_bytes=json.dumps(source, separators=(",", ":"), sort_keys=True).encode(),
    )
    assert assessment.reason_code == "SCHEMA_MAJOR_UNKNOWN"

    source = json.loads((SCHEMA_ROOT / "diagnostics.v2.schema.json").read_bytes())
    source["properties"]["schema_version"]["const"] = "2.1"
    source["properties"]["evaluation_method"]["enum"].append("FUTURE_UNKNOWN_METHOD")
    assessment = assess_schema_compatibility(
        schema_name="diagnostics",
        writer_schema_bytes=json.dumps(source, separators=(",", ":"), sort_keys=True).encode(),
    )
    assert assessment.disposition is CompatibilityDisposition.INCOMPATIBLE
    assert assessment.reason_code == "SCHEMA_CLOSED_ENUM_INCOMPATIBLE"

    source["properties"]["evaluation_method"]["enum"].pop()
    assessment = assess_schema_compatibility(
        schema_name="diagnostics",
        writer_schema_bytes=json.dumps(source, separators=(",", ":"), sort_keys=True).encode(),
    )
    assert assessment.disposition is CompatibilityDisposition.COMPATIBLE


def test_fabricated_surface_and_invalid_duplicate_or_nonfinite_schema_bytes_fail_closed() -> None:
    descriptor = FINANCIAL_ARTIFACT_REGISTRY[("report-context", "1.0")]
    with pytest.raises(ReleaseCompatibilityError, match="SCHEMA_COMPATIBILITY_INPUT_INVALID"):
        assess_schema_compatibility(
            schema_name="report-context",
            writer_schema_bytes=descriptor.surface,
        )

    for content in (
        b"{}",
        b'{"schema_name":"x","schema_name":"x","schema_version":"1.0"}',
        b'{"schema_name":"x","schema_version":"1.0","value":NaN}',
        b"not-json",
    ):
        with pytest.raises(ReleaseCompatibilityError):
            assess_schema_compatibility(schema_name="report-context", writer_schema_bytes=content)

    fabricated = {
        "schema_name": "report-context",
        "schema_version": "1.1",
        "type": "object",
        "properties": {
            "schema_name": {"const": "report-context"},
            "schema_version": {"const": "1.1"},
        },
        "required": ["schema_name", "schema_version"],
        "additionalProperties": True,
    }
    assessment = assess_schema_compatibility(
        schema_name="report-context",
        writer_schema_bytes=json.dumps(fabricated, separators=(",", ":")).encode(),
    )
    assert assessment.disposition is CompatibilityDisposition.INCOMPATIBLE
    assert assessment.reason_code == "SCHEMA_CLOSED_ENUM_INCOMPATIBLE"


@pytest.mark.parametrize(
    ("run_type", "catalog", "expected"),
    [
        (RunType.DAILY_RISK, {"risk-summary": "1.0"}, CompatibilityRoute.RISK_V1),
        (
            RunType.DAILY_RISK,
            {"risk-summary": "2.0"},
            CompatibilityRoute.ADVANCED_RISK_V2,
        ),
        (
            RunType.DAILY_RISK,
            {"risk-summary": "2.0", "retail-result-context": "1.0"},
            CompatibilityRoute.RETAIL_RESULT_V1,
        ),
        (
            RunType.BACKTEST_PROTOCOL,
            {"backtest-protocol": "2.0", "schedule": "2.0"},
            CompatibilityRoute.BACKTEST_V2,
        ),
        (RunType.REPORT_RENDER, REPORT_SCHEMA_CATALOG, CompatibilityRoute.REPORT_V1),
        (
            RunType.REPORT_RENDER,
            JOINED_REPORT_SCHEMA_CATALOG,
            CompatibilityRoute.REPORT_V2,
        ),
        (RunType.DAILY_RISK, {}, CompatibilityRoute.ADVANCED_RISK_V2),
    ],
)
def test_exact_route_selection(
    run_type: RunType,
    catalog: dict[str, str],
    expected: CompatibilityRoute,
) -> None:
    assert select_compatibility_route(run_type=run_type, schema_catalog=catalog) is expected


@pytest.mark.parametrize(
    ("run_type", "catalog"),
    [
        (RunType.DAILY_RISK, {"risk-summary": "1.0", "contribution": "2.0"}),
        (RunType.BACKTEST_PROTOCOL, {}),
        (RunType.BACKTEST_PROTOCOL, {"risk-summary": "2.0"}),
        (RunType.REPORT_RENDER, {"report-context": "1.0", "report-html": "2.0"}),
        (RunType.REPORT_RENDER, {}),
        (RunType.MODEL_VALIDATION, {}),
        (RunType.DAILY_RISK, {"unknown": "9.0"}),
    ],
)
def test_mixed_empty_disallowed_and_unknown_catalogs_fail_closed(
    run_type: RunType,
    catalog: dict[str, str],
) -> None:
    with pytest.raises(ReleaseCompatibilityError):
        select_compatibility_route(run_type=run_type, schema_catalog=catalog)


def _sealed_report(schema_catalog: dict[str, str]) -> SealedPackage:
    started_at = datetime(2026, 8, 15, tzinfo=UTC)
    calculation = CalculationIdentity(
        run_type=RunType.REPORT_RENDER,
        as_of_timestamp=started_at,
        calculation_parameters={},
        code_source_id="report-code-v1",
        configuration_id="report-config-v1",
    )
    attempt = AttemptRecord.create(
        calculation.calculation_id,
        "12345678-1234-4234-8234-123456789abc",
        started_at,
    ).transition(AttemptStatus.RUNNING, started_at + timedelta(microseconds=1))
    attempt = attempt.transition(AttemptStatus.COMPLETED, started_at + timedelta(microseconds=2))
    result = FinancialResultEnvelope(attempt, {"report": "available"})
    files = {"report/report.v1.html" if "report-html" in schema_catalog else "report/unused": b"x"}
    return build_sealed_package(calculation, attempt, result, files, schema_catalog)


def _report_context_schema(version: str, *, remove_consumed_field: bool = False) -> bytes:
    source = json.loads((SCHEMA_ROOT / "report-context.v1.schema.json").read_bytes())
    source["schema_version"] = version
    source["properties"]["schema_version"]["const"] = version
    source["properties"]["optional_future_field"] = {"type": "string"}
    if remove_consumed_field:
        source["properties"].pop("persistent_warning_codes")
        source["required"].remove("persistent_warning_codes")
    return json.dumps(source, separators=(",", ":"), sort_keys=True).encode()


def _higher_minor_schema(filename: str, version: str) -> bytes:
    source = json.loads((SCHEMA_ROOT / filename).read_bytes())
    source["schema_version"] = version
    source["properties"]["schema_version"]["const"] = version
    source["properties"]["optional_future_field"] = {"type": "string"}
    return json.dumps(source, separators=(",", ":"), sort_keys=True).encode()


def _with_unknown_closed_enum(content: bytes) -> bytes:
    source = json.loads(content)

    def amend(value: object) -> bool:
        if type(value) is dict:
            typed = value
            enum = typed.get("enum")
            if type(enum) is list and enum and all(type(item) is str for item in enum):
                enum.append("FUTURE_UNKNOWN_VALUE")
                return True
            return any(amend(item) for item in typed.values())
        if type(value) is list:
            return any(amend(item) for item in value)
        return False

    assert amend(source)
    return json.dumps(source, separators=(",", ":"), sort_keys=True).encode()


def _reseal_package(
    package: SealedPackage,
    *,
    schema_catalog: dict[str, str],
    overrides: dict[str, bytes],
) -> SealedPackage:
    calculation = read_sealed_calculation(package)
    attempt_manifest = json.loads(read_sealed_artifact(package, ATTEMPT_MANIFEST_PATH))
    attempt = AttemptRecord(
        calculation.calculation_id,
        package.attempt_id,
        tuple(
            AttemptEvent(
                event["sequence_number"],
                AttemptStatus(event["status"]),
                parse_aware_instant(event["event_at"]),
            )
            for event in attempt_manifest["events"]
        ),
    )
    files = {
        artifact.relative_path: artifact.content
        for artifact in package.files
        if artifact.relative_path
        not in {
            CALCULATION_MANIFEST_PATH,
            ATTEMPT_MANIFEST_PATH,
            CHECKSUM_MANIFEST_PATH,
            SEAL_PATH,
        }
    }
    files.update(overrides)
    return build_sealed_package(
        calculation,
        attempt,
        FinancialResultEnvelope(
            attempt,
            package.result_envelope.public_payload(),
            failure_code=package.result_envelope.failure_code,
        ),
        files,
        schema_catalog,
    )


def test_report_dispatch_calls_only_the_exact_selected_delegate() -> None:
    package = _sealed_report(dict(REPORT_SCHEMA_CATALOG))
    calls: list[SealedPackage] = []

    def v1_validator(value: object, evidence: object) -> object:
        assert type(value) is SealedPackage
        assert type(evidence) is CompatibilityDispatchEvidence
        calls.append(value)
        return "validated-v1"

    def v2_validator(value: object, evidence: object) -> object:
        raise AssertionError(f"wrong validator called: {value!r}")

    assert (
        dispatch_compatible_package(
            package,
            report_v1_validator=v1_validator,
            report_v2_validator=v2_validator,
        )
        == "validated-v1"
    )
    assert calls == [package]

    with pytest.raises(ReleaseCompatibilityError, match="COMPATIBILITY_DELEGATE_REQUIRED"):
        dispatch_compatible_package(package)


def test_higher_minor_package_dispatch_uses_schema_bytes_only_for_routing() -> None:
    catalog = dict(REPORT_SCHEMA_CATALOG)
    catalog["report-context"] = "1.1"
    package = _sealed_report(catalog)
    original_files = package.files
    original_catalog = package.schema_catalog
    calls: list[SealedPackage] = []

    def semantic_validator(value: object, evidence: object) -> object:
        assert type(value) is SealedPackage
        assert type(evidence) is CompatibilityDispatchEvidence
        checked = value
        assert checked is package
        assert checked.schema_catalog == tuple(sorted(catalog.items()))
        assert (
            next(
                artifact.content
                for artifact in checked.files
                if artifact.relative_path == "report/report.v1.html"
            )
            == b"x"
        )
        calls.append(checked)
        assert (
            dict(evidence.require_package(checked, route=CompatibilityRoute.REPORT_V1)) == catalog
        )
        return "semantically-validated-higher-minor"

    assert (
        dispatch_compatible_package(
            package,
            writer_schema_bytes={"report-context": _report_context_schema("1.1")},
            report_v1_validator=semantic_validator,
        )
        == "semantically-validated-higher-minor"
    )
    assert calls == [package]
    assert package.files is original_files
    assert package.schema_catalog is original_catalog


def test_higher_minor_dispatch_fails_closed_without_or_with_incompatible_bytes() -> None:
    catalog = dict(REPORT_SCHEMA_CATALOG)
    catalog["report-context"] = "1.1"
    package = _sealed_report(catalog)

    with pytest.raises(ReleaseCompatibilityError) as missing:
        dispatch_compatible_package(
            package,
            report_v1_validator=lambda value, evidence: value,
        )
    assert missing.value.code == "COMPATIBILITY_SCHEMA_BYTES_MISSING"

    with pytest.raises(ReleaseCompatibilityError) as incompatible:
        dispatch_compatible_package(
            package,
            writer_schema_bytes={
                "report-context": _report_context_schema(
                    "1.1",
                    remove_consumed_field=True,
                )
            },
            report_v1_validator=lambda value, evidence: value,
        )
    assert incompatible.value.code == "SCHEMA_CONSUMED_FIELD_INCOMPATIBLE"


def test_higher_minor_dispatch_fails_closed_for_unknown_major_or_ambiguous_family() -> None:
    unknown_catalog = dict(REPORT_SCHEMA_CATALOG)
    unknown_catalog["report-context"] = "3.0"
    with pytest.raises(ReleaseCompatibilityError) as unknown:
        dispatch_compatible_package(
            _sealed_report(unknown_catalog),
            writer_schema_bytes={"report-context": _report_context_schema("3.0")},
            report_v1_validator=lambda value, evidence: value,
        )
    assert unknown.value.code == "SCHEMA_MAJOR_UNKNOWN"

    mixed_catalog = dict(REPORT_SCHEMA_CATALOG)
    mixed_catalog["report-context"] = "1.1"
    mixed_catalog["report-html"] = "2.0"
    with pytest.raises(ReleaseCompatibilityError) as mixed:
        dispatch_compatible_package(
            _sealed_report(mixed_catalog),
            writer_schema_bytes={"report-context": _report_context_schema("1.1")},
            report_v1_validator=lambda value, evidence: value,
            report_v2_validator=lambda value, evidence: value,
        )
    assert mixed.value.code == "COMPATIBILITY_ROUTE_AMBIGUOUS"


def test_higher_minor_dispatch_rejects_schema_bytes_not_bound_to_catalog_identity() -> None:
    catalog = dict(REPORT_SCHEMA_CATALOG)
    catalog["report-context"] = "1.1"
    with pytest.raises(ReleaseCompatibilityError) as mismatch:
        dispatch_compatible_package(
            _sealed_report(catalog),
            writer_schema_bytes={"report-context": _report_context_schema("1.2")},
            report_v1_validator=lambda value, evidence: value,
        )
    assert mismatch.value.code == "COMPATIBILITY_SCHEMA_IDENTITY_MISMATCH"


def test_exact_dispatch_rejects_schema_drift_and_nonpackaged_schema_bytes() -> None:
    package = _sealed_report(dict(REPORT_SCHEMA_CATALOG))

    with pytest.raises(ReleaseCompatibilityError) as drift:
        dispatch_compatible_package(
            package,
            writer_schema_bytes={"report-context": _report_context_schema("1.0")},
            report_v1_validator=lambda value, evidence: value,
        )
    assert drift.value.code == "COMPATIBILITY_SCHEMA_DIGEST_MISMATCH"

    with pytest.raises(ReleaseCompatibilityError) as nonpackaged:
        dispatch_compatible_package(
            package,
            writer_schema_bytes={
                "report-html": (b'{"schema_name":"report-html","schema_version":"1.0","fields":[]}')
            },
            report_v1_validator=lambda value, evidence: value,
        )
    assert nonpackaged.value.code == "COMPATIBILITY_SCHEMA_BYTES_UNEXPECTED"

    packaged = (SCHEMA_ROOT / "report-context.v1.schema.json").read_bytes()
    assert (
        dispatch_compatible_package(
            package,
            writer_schema_bytes={"report-context": packaged},
            report_v1_validator=lambda value, evidence: value,
        )
        is package
    )


def test_risk_family_dispatch_validates_honest_optional_higher_minor(
    m1_007_fixture: dict[str, object],
) -> None:
    from equity_risk_engine.persistence.risk_artifacts import (
        RiskArtifactError,
        ValidatedRiskArtifactPackage,
    )

    base = _risk_package(m1_007_fixture)
    assert isinstance(dispatch_compatible_package(base), ValidatedRiskArtifactPackage)
    path = next(
        artifact.relative_path
        for artifact in base.files
        if artifact.relative_path.endswith("/model-result.v1.json")
    )
    payload = json.loads(read_sealed_artifact(base, path))
    payload["schema_version"] = "1.1"
    payload["optional_future_field"] = "ignored-by-v1-reader"
    catalog = dict(base.schema_catalog)
    catalog["model-result"] = "1.1"
    higher = _reseal_package(
        base,
        schema_catalog=catalog,
        overrides={path: canonical_json_bytes(payload)},
    )

    validated = dispatch_compatible_package(
        higher,
        writer_schema_bytes={
            "model-result": _higher_minor_schema("model-result.v1.schema.json", "1.1")
        },
    )
    assert isinstance(validated, ValidatedRiskArtifactPackage)
    assert validated.package is higher
    payload["optional_future_field"] = 7
    invalid_payload = _reseal_package(
        base,
        schema_catalog=catalog,
        overrides={path: canonical_json_bytes(payload)},
    )
    with pytest.raises(RiskArtifactError, match="RISK_ARTIFACT_JSON_SCHEMA_MISMATCH"):
        dispatch_compatible_package(
            invalid_payload,
            writer_schema_bytes={
                "model-result": _higher_minor_schema("model-result.v1.schema.json", "1.1")
            },
        )


def test_advanced_family_dispatch_validates_honest_optional_higher_minor_and_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import equity_risk_engine.persistence.advanced_risk_artifacts as advanced_module
    from equity_risk_engine.persistence.advanced_risk_artifacts import (
        AdvancedRiskArtifactError,
        ValidatedAdvancedRiskArtifactPackage,
        build_advanced_risk_sealed_package,
    )

    calculation = _advanced_calculation()
    attempt = _advanced_attempt(calculation, AttemptStatus.COMPLETED)
    fit, evaluation = _analytical_artifacts(calculation, attempt)
    base = build_advanced_risk_sealed_package(
        calculation=calculation,
        attempt=attempt,
        result_envelope=FinancialResultEnvelope(attempt, {"result": "available"}),
        fits=(fit,),
        evaluations=(evaluation,),
    )
    assert isinstance(dispatch_compatible_package(base), ValidatedAdvancedRiskArtifactPackage)
    path = next(
        artifact.relative_path
        for artifact in base.files
        if artifact.relative_path.endswith("/fitted-model.v2.json")
    )
    payload = json.loads(read_sealed_artifact(base, path))
    payload["schema_version"] = "2.1"
    payload["optional_future_field"] = "ignored-by-v2-reader"
    catalog = dict(base.schema_catalog)
    catalog["fitted-model"] = "2.1"
    higher = _reseal_package(
        base,
        schema_catalog=catalog,
        overrides={path: canonical_json_bytes(payload)},
    )
    writer_schemas = {"fitted-model": _higher_minor_schema("fitted-model.v2.schema.json", "2.1")}

    validated = dispatch_compatible_package(higher, writer_schema_bytes=writer_schemas)
    assert isinstance(validated, ValidatedAdvancedRiskArtifactPackage)
    assert validated.package is higher
    with pytest.raises(ReleaseCompatibilityError) as incompatible_enum:
        dispatch_compatible_package(
            higher,
            writer_schema_bytes={
                "fitted-model": _with_unknown_closed_enum(writer_schemas["fitted-model"])
            },
        )
    assert incompatible_enum.value.code == "SCHEMA_CLOSED_ENUM_INCOMPATIBLE"

    captured: list[CompatibilityDispatchEvidence] = []
    actual_validator = advanced_module.validate_advanced_risk_artifact_package_compatible

    def capture(package: object, evidence: object) -> object:
        assert type(evidence) is CompatibilityDispatchEvidence
        captured.append(evidence)
        return package

    monkeypatch.setattr(
        advanced_module,
        "validate_advanced_risk_artifact_package_compatible",
        capture,
    )
    assert dispatch_compatible_package(higher, writer_schema_bytes=writer_schemas) is higher
    monkeypatch.setattr(
        advanced_module,
        "validate_advanced_risk_artifact_package_compatible",
        actual_validator,
    )
    with pytest.raises(AdvancedRiskArtifactError, match="COMPATIBILITY_EVIDENCE_INVALID"):
        actual_validator(higher, object())
    object.__setattr__(captured[0], "assessments", ())
    with pytest.raises(AdvancedRiskArtifactError, match="COMPATIBILITY_EVIDENCE_INVALID"):
        actual_validator(higher, captured[0])


def test_retail_family_dispatch_validates_honest_optional_higher_minor() -> None:
    from equity_risk_engine.persistence.retail_results import (
        RetailResultCompatibility,
    )

    base = _extended_package()
    assert isinstance(dispatch_compatible_package(base), RetailResultCompatibility)
    path = "results/retail-result-context.v1.json"
    payload = json.loads(read_sealed_artifact(base, path))
    payload["schema_version"] = "1.1"
    payload["optional_future_field"] = "ignored-by-v1-reader"
    catalog = dict(base.schema_catalog)
    catalog["retail-result-context"] = "1.1"
    higher = _reseal_package(
        base,
        schema_catalog=catalog,
        overrides={path: canonical_json_bytes(payload)},
    )

    validated = dispatch_compatible_package(
        higher,
        writer_schema_bytes={
            "retail-result-context": _higher_minor_schema(
                "retail-result-context.v1.schema.json",
                "1.1",
            )
        },
    )
    assert isinstance(validated, RetailResultCompatibility)
    assert validated.package is higher


def test_backtest_family_dispatch_validates_honest_optional_higher_minor() -> None:
    from equity_risk_engine.persistence.backtest_artifacts import ValidatedBacktestPackage

    base, _ = _backtest_package()
    assert isinstance(dispatch_compatible_package(base), ValidatedBacktestPackage)
    path = "backtest/backtest-protocol.v2.json"
    payload = json.loads(read_sealed_artifact(base, path))
    payload["schema_version"] = "2.1"
    payload["optional_future_field"] = "ignored-by-v2-reader"
    catalog = dict(base.schema_catalog)
    catalog["backtest-protocol"] = "2.1"
    higher = _reseal_package(
        base,
        schema_catalog=catalog,
        overrides={path: canonical_json_bytes(payload)},
    )

    validated = dispatch_compatible_package(
        higher,
        writer_schema_bytes={
            "backtest-protocol": _higher_minor_schema(
                "backtest-protocol.v2.schema.json",
                "2.1",
            )
        },
    )
    assert isinstance(validated, ValidatedBacktestPackage)
    assert validated.package is higher
    assert validated.document("backtest-protocol")["optional_future_field"] == (
        "ignored-by-v2-reader"
    )


def test_financial_dispatch_delegates_to_existing_advanced_validator() -> None:
    started_at = datetime(2026, 8, 15, tzinfo=UTC)
    calculation = CalculationIdentity(
        run_type=RunType.DAILY_RISK,
        as_of_timestamp=started_at,
        calculation_parameters={"storage_profile": "FULL_DAILY_RISK"},
        code_source_id="model-validation-v2",
        configuration_id="model-validation-config-v2",
        market_snapshot_id="sha256-" + "1" * 64,
        portfolio_snapshot_id="sha256-" + "2" * 64,
    )
    attempt = AttemptRecord.create(
        calculation.calculation_id,
        "22345678-1234-4234-8234-123456789abc",
        started_at,
    ).transition(AttemptStatus.RUNNING, started_at + timedelta(microseconds=1))
    attempt = attempt.transition(AttemptStatus.FAILED, started_at + timedelta(microseconds=2))
    package = build_sealed_package(
        calculation,
        attempt,
        FinancialResultEnvelope(
            attempt,
            {},
            failure_code=FailureCode("MODEL_VALIDATION_FAILED"),
        ),
        {},
        {},
    )

    from equity_risk_engine.persistence.advanced_risk_artifacts import (
        ValidatedAdvancedRiskArtifactPackage,
    )

    assert isinstance(dispatch_compatible_package(package), ValidatedAdvancedRiskArtifactPackage)


def test_release_1_has_no_financial_migrations_and_preserves_source_bytes(tmp_path: Path) -> None:
    source_path = tmp_path / "source.v1"
    source_path.write_bytes(b"immutable-v1-financial-artifact")
    before = source_path.read_bytes()
    request = MigrationRequest(
        source_attempt_id="12345678-1234-4234-8234-123456789abc",
        source_seal_digest="sha256-" + "d" * 64,
        source_catalog={"risk-summary": "1.0"},
        target_catalog={"risk-summary": "2.0"},
        requested_algorithm_id="v1-to-v2",
    )

    outcome = request_financial_migration(request, source_content=before)

    assert dict(FINANCIAL_MIGRATION_REGISTRY) == {}
    assert outcome.failure_code == "MIGRATION_NOT_SUPPORTED"
    assert outcome.target_content is None
    assert outcome.target_artifact_id is None
    assert source_path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [source_path]


def test_retention_classifier_is_exhaustive_and_exposes_no_operational_action() -> None:
    expected = {
        RetentionKind.ACCEPTED_MILESTONE_EVIDENCE: RetentionClass.RETAIN_INDEFINITELY,
        RetentionKind.ACCEPTED_PROMOTION_EVIDENCE: RetentionClass.RETAIN_INDEFINITELY,
        RetentionKind.ACCEPTED_AUDIT_EVIDENCE: RetentionClass.RETAIN_INDEFINITELY,
        RetentionKind.ACCEPTED_BENCHMARK_EVIDENCE: RetentionClass.RETAIN_INDEFINITELY,
        RetentionKind.ACCEPTED_RELEASE_EVIDENCE: RetentionClass.RETAIN_INDEFINITELY,
        RetentionKind.ACCEPTED_ROLLBACK_EVIDENCE: RetentionClass.RETAIN_INDEFINITELY,
        RetentionKind.ACCEPTED_HOTFIX_EVIDENCE: RetentionClass.RETAIN_INDEFINITELY,
        RetentionKind.ACCEPTED_REFERENCE_EVIDENCE: RetentionClass.RETAIN_INDEFINITELY,
        RetentionKind.SEALED_CALCULATION_ATTEMPT: RetentionClass.RETAIN,
        RetentionKind.SEALED_REPORT_ATTEMPT: RetentionClass.RETAIN,
        RetentionKind.REPRODUCIBLE_CACHE: RetentionClass.CACHE_DELETION_ELIGIBLE,
    }
    assert set(expected) == set(RetentionKind)
    assert {kind: classify_retention(kind) for kind in RetentionKind} == expected
    with pytest.raises(ReleaseCompatibilityError, match="RETENTION_KIND_INVALID"):
        classify_retention("REPRODUCIBLE_CACHE")

    public_callables = {
        name
        for name, value in inspect.getmembers(compatibility_module, inspect.isfunction)
        if not name.startswith("_")
    }
    assert not any(
        token in name.lower()
        for name in public_callables
        for token in ("delete", "unlink", "remove", "prune")
    )
