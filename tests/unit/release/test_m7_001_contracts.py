"""Focused M7-001 canonical manifest, schema, and eligibility tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from equity_risk_engine.persistence.advanced_risk_artifacts import (
    AdvancedRiskArtifactError,
    _validate_json_schema,
)
from equity_risk_engine.release.contracts import (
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

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "schemas" / "release-manifest.v1.schema.json"
SHA_A = "sha256-" + "a" * 64
SHA_B = "sha256-" + "b" * 64
SHA_C = "sha256-" + "c" * 64


def _source(
    *,
    tag_exists: bool = True,
    code_source_id: str = "release-source-v1",
) -> ReleaseSourceIdentity:
    return ReleaseSourceIdentity(
        python_version="1.0.0rc7",
        release_tag="v1.0.0-rc.7",
        source_commit="1" * 40,
        code_source_id=code_source_id,
        source_commit_exists=True,
        tag_exists=tag_exists,
        tag_resolves_to_source=True,
        fresh_checkout_clean=True,
    )


def _limitation(*, blocking: bool = False) -> ReleaseLimitation:
    return ReleaseLimitation(
        limitation_code="PINNED_RUNTIME_MATRIX_LIMITATION",
        description_digest=SHA_B,
        evidence_reference="limitations/runtime-matrix.json",
        disposition=LimitationDisposition.ACCEPTED_UNDER_D123,
        release_blocking=blocking,
    )


def _audit(
    limitation_id: str,
    *,
    high_findings: int = 0,
    limitation_ids: tuple[str, ...] | None = None,
) -> ReleaseAudit:
    return ReleaseAudit(
        recommendation=AuditRecommendation.PASS_WITH_LIMITATIONS,
        status=EvidenceStatus.PASSED,
        report_path="audit/independent-audit.json",
        report_digest=SHA_C,
        critical_finding_count=0,
        high_finding_count=high_findings,
        limitation_ids=(limitation_id,) if limitation_ids is None else limitation_ids,
        d123_dispositioned=True,
    )


def _component(
    name: str,
    limitation_id: str,
    *,
    status: EvidenceStatus = EvidenceStatus.PASSED,
    sealed: bool = True,
    compatible: bool = True,
    classification: EvidenceClassification = EvidenceClassification.SHAREABLE,
    limitation_ids: tuple[str, ...] | None = None,
    code_source_id: str = "release-source-v1",
    dependency_lock_id: str = "uv-lock-v1",
    configuration_id: str = "release-config-v1",
    fixture_id: str = "synthetic-release-fixture-v1",
) -> ReleaseComponent:
    return ReleaseComponent(
        component_name=name,
        evidence_kind=f"{name}-evidence",
        producer="m7-release-evidence",
        command=f"verify {name}",
        execution_environment_id="cpython-3.13-macos-arm64",
        code_source_id=code_source_id,
        dependency_lock_id=dependency_lock_id,
        configuration_id=configuration_id,
        fixture_id=fixture_id,
        duration_seconds=1.25,
        status=status,
        sealed=sealed,
        compatible=compatible,
        classification=classification,
        files=(ReleaseFile(relative_path=f"{name}/evidence.json", content_digest=SHA_A),),
        limitation_ids=(
            ((limitation_id,) if name == "limitations" else ())
            if limitation_ids is None
            else limitation_ids
        ),
    )


def _manifest(
    *,
    source: ReleaseSourceIdentity | None = None,
    audit: ReleaseAudit | None = None,
    limitation: ReleaseLimitation | None = None,
    components: tuple[ReleaseComponent, ...] | None = None,
    dependency_lock_ids: tuple[str, ...] = ("package-lock-v1", "uv-lock-v1"),
    configuration_ids: tuple[str, ...] = ("release-config-v1",),
    fixture_ids: tuple[str, ...] = ("synthetic-release-fixture-v1",),
    code_source_ids: tuple[str, ...] = ("release-source-v1",),
) -> ReleaseManifest:
    checked_limitation = limitation or _limitation()
    return ReleaseManifest(
        source=source or _source(),
        dependency_lock_ids=dependency_lock_ids,
        build_lock_ids=("node-build-lock-v1", "python-build-lock-v1"),
        configuration_ids=configuration_ids,
        schema_ids=("artifact-registry-v1", "release-manifest-v1"),
        template_ids=("joined-report-v2", "retail-report-v1"),
        fixture_ids=fixture_ids,
        code_source_ids=code_source_ids,
        components=components
        or tuple(
            _component(name, checked_limitation.limitation_id) for name in REQUIRED_COMPONENT_NAMES
        ),
        audit=audit or _audit(checked_limitation.limitation_id),
        limitations=(checked_limitation,),
    )


def test_canonical_manifest_has_stable_golden_identity_and_payload() -> None:
    manifest = _manifest()

    assert manifest.eligibility is ReleaseEligibility.ELIGIBLE
    assert manifest.release_manifest_id == (
        "sha256-57839251e876764f220955a1a3516078f434cb0456d02baccb519bc59ae1a84d"
    )
    payload = json.loads(manifest.canonical_bytes())
    assert payload == manifest.canonical_payload()
    assert payload["contract_id"] == "RELEASE_EVIDENCE_CONTRACT_V1"
    assert payload["schema_name"] == "release-manifest"
    assert payload["schema_version"] == "1.0"
    assert [row["component_name"] for row in payload["components"]] == list(
        REQUIRED_COMPONENT_NAMES
    )
    assert manifest.require_eligible() is manifest


def test_source_identity_matches_rc_version_and_tag_and_fails_closed_without_tag() -> None:
    source = _source(tag_exists=False)
    assert source.source_identity_id.startswith("sha256-")
    assert not source.eligible
    manifest = _manifest(source=source)
    assert manifest.eligibility is ReleaseEligibility.INELIGIBLE
    with pytest.raises(ReleaseContractError, match="RELEASE_CANDIDATE_INELIGIBLE"):
        manifest.require_eligible()

    with pytest.raises(ReleaseContractError, match="RELEASE_VERSION_TAG_MISMATCH"):
        ReleaseSourceIdentity(
            python_version="1.0.0rc7",
            release_tag="v1.0.0-rc.8",
            source_commit="1" * 40,
            code_source_id="release-source-v1",
            source_commit_exists=True,
            tag_exists=True,
            tag_resolves_to_source=True,
            fresh_checkout_clean=True,
        )


def test_manifest_rejects_source_code_identity_outside_closed_inventory() -> None:
    with pytest.raises(ReleaseContractError) as raised:
        _manifest(source=_source(code_source_id="release-source-v2"))

    assert raised.value.code == "RELEASE_SOURCE_LINEAGE_INVALID"
    assert raised.value.field == "source.code_source_id"


@pytest.mark.parametrize(
    ("override", "expected_code", "expected_field"),
    [
        (
            {"code_source_id": "other-release-source"},
            "RELEASE_COMPONENT_SOURCE_MISMATCH",
            "components.quality-gates.code_source_id",
        ),
        (
            {"dependency_lock_id": "unlisted-lock"},
            "RELEASE_COMPONENT_LINEAGE_INVALID",
            "components.quality-gates.dependency_lock_id",
        ),
        (
            {"configuration_id": "unlisted-config"},
            "RELEASE_COMPONENT_LINEAGE_INVALID",
            "components.quality-gates.configuration_id",
        ),
        (
            {"fixture_id": "unlisted-fixture"},
            "RELEASE_COMPONENT_LINEAGE_INVALID",
            "components.quality-gates.fixture_id",
        ),
    ],
)
def test_manifest_rejects_every_component_lineage_mismatch(
    override: dict[str, str],
    expected_code: str,
    expected_field: str,
) -> None:
    limitation = _limitation()
    components = tuple(
        _component(name, limitation.limitation_id, **override)  # type: ignore[arg-type]
        if name == "quality-gates"
        else _component(name, limitation.limitation_id)
        for name in REQUIRED_COMPONENT_NAMES
    )

    with pytest.raises(ReleaseContractError) as raised:
        _manifest(limitation=limitation, components=components)

    assert raised.value.code == expected_code
    assert raised.value.field == expected_field


def test_manifest_accepts_truthful_members_from_multi_identity_inventories() -> None:
    limitation = _limitation()
    components = tuple(
        _component(
            name,
            limitation.limitation_id,
            dependency_lock_id="uv-lock-v2",
            configuration_id="release-config-v2",
            fixture_id="synthetic-release-fixture-v2",
        )
        if name in {"quality-gates", "statistical-evidence"}
        else _component(name, limitation.limitation_id)
        for name in REQUIRED_COMPONENT_NAMES
    )

    manifest = _manifest(
        limitation=limitation,
        components=components,
        dependency_lock_ids=("package-lock-v1", "uv-lock-v1", "uv-lock-v2"),
        configuration_ids=("release-config-v1", "release-config-v2"),
        fixture_ids=("synthetic-release-fixture-v1", "synthetic-release-fixture-v2"),
        code_source_ids=("accepted-historical-source", "release-source-v1"),
    )

    assert manifest.eligibility is ReleaseEligibility.ELIGIBLE
    assert manifest.components[3].dependency_lock_id == "uv-lock-v2"


def test_manifest_revalidates_all_identity_bearing_nested_records() -> None:
    source = _source()
    object.__setattr__(source, "source_identity_id", SHA_A)
    with pytest.raises(ReleaseContractError) as raised_source:
        _manifest(source=source)
    assert raised_source.value.code == "RELEASE_SOURCE_IDENTITY_MISMATCH"

    limitation = _limitation()
    components = tuple(
        _component(name, limitation.limitation_id) for name in REQUIRED_COMPONENT_NAMES
    )
    object.__setattr__(components[3], "component_id", SHA_A)
    with pytest.raises(ReleaseContractError) as raised_component:
        _manifest(limitation=limitation, components=components)
    assert raised_component.value.code == "RELEASE_COMPONENT_IDENTITY_MISMATCH"

    limitation = _limitation()
    audit = _audit(limitation.limitation_id)
    object.__setattr__(audit, "audit_id", SHA_A)
    with pytest.raises(ReleaseContractError) as raised_audit:
        _manifest(limitation=limitation, audit=audit)
    assert raised_audit.value.code == "RELEASE_AUDIT_IDENTITY_MISMATCH"

    limitation = _limitation()
    object.__setattr__(limitation, "limitation_id", SHA_A)
    with pytest.raises(ReleaseContractError) as raised_limitation:
        _manifest(limitation=limitation)
    assert raised_limitation.value.code == "RELEASE_LIMITATION_IDENTITY_MISMATCH"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("status", EvidenceStatus.PARTIAL),
        ("status", EvidenceStatus.FAILED),
        ("status", EvidenceStatus.CANCELLED),
        ("sealed", False),
        ("compatible", False),
        ("classification", EvidenceClassification.PRIVATE),
        ("classification", EvidenceClassification.LICENSED_RAW),
        ("classification", EvidenceClassification.SECRET_BEARING),
    ],
)
def test_every_ineligible_component_state_fails_closed(field: str, value: object) -> None:
    limitation = _limitation()
    components = tuple(
        _component(name, limitation.limitation_id, **{field: value})  # type: ignore[arg-type]
        if name == "quality-gates"
        else _component(name, limitation.limitation_id)
        for name in REQUIRED_COMPONENT_NAMES
    )

    assert _manifest(limitation=limitation, components=components).eligibility is (
        ReleaseEligibility.INELIGIBLE
    )


def test_audit_findings_and_blocking_limitation_are_ineligible() -> None:
    limitation = _limitation()
    audit = _audit(limitation.limitation_id, high_findings=1)
    assert _manifest(limitation=limitation, audit=audit).eligibility is (
        ReleaseEligibility.INELIGIBLE
    )

    blocking = _limitation(blocking=True)
    assert (
        _manifest(
            limitation=blocking,
            audit=_audit(blocking.limitation_id),
        ).eligibility
        is ReleaseEligibility.INELIGIBLE
    )


def test_component_inventory_paths_and_limitation_references_are_exact() -> None:
    limitation = _limitation()
    components = tuple(
        _component(name, limitation.limitation_id) for name in reversed(REQUIRED_COMPONENT_NAMES)
    )
    with pytest.raises(ReleaseContractError, match="RELEASE_COMPONENT_INVENTORY_INVALID"):
        _manifest(limitation=limitation, components=components)

    with pytest.raises(ReleaseContractError, match="RELEASE_COMPONENT_PATH_INVALID"):
        ReleaseComponent(
            component_name="audit",
            evidence_kind="audit-evidence",
            producer="audit",
            command="audit",
            execution_environment_id="local",
            code_source_id="source",
            dependency_lock_id="lock",
            configuration_id="config",
            fixture_id="fixture",
            duration_seconds=1,
            status=EvidenceStatus.PASSED,
            sealed=True,
            compatible=True,
            classification=EvidenceClassification.SHAREABLE,
            files=(ReleaseFile(relative_path="limitations/wrong.json", content_digest=SHA_A),),
            limitation_ids=(),
        )

    unreferenced = _component("limitations", limitation.limitation_id, limitation_ids=())
    components = tuple(
        unreferenced if name == "limitations" else _component(name, limitation.limitation_id)
        for name in REQUIRED_COMPONENT_NAMES
    )
    audit = _audit(limitation.limitation_id, limitation_ids=())
    with pytest.raises(ReleaseContractError, match="RELEASE_LIMITATION_REFERENCE_INVALID"):
        _manifest(limitation=limitation, components=components, audit=audit)


def test_release_manifest_schema_is_closed_at_every_level() -> None:
    schema = json.loads(SCHEMA_PATH.read_bytes())
    payload = _manifest().canonical_payload()
    _validate_json_schema(payload, schema, field="release-manifest")

    for path in (
        (),
        ("source",),
        ("components", 0),
        ("components", 0, "files", 0),
        ("audit",),
        ("limitations", 0),
    ):
        tampered = json.loads(json.dumps(payload))
        target: object = tampered
        for part in path:
            target = target[part]  # type: ignore[index]
        target["unknown"] = True  # type: ignore[index]
        with pytest.raises(AdvancedRiskArtifactError):
            _validate_json_schema(tampered, schema, field="release-manifest")


def test_schema_rejects_component_reordering_bad_paths_and_extra_items() -> None:
    schema = json.loads(SCHEMA_PATH.read_bytes())
    payload = _manifest().canonical_payload()

    reordered = json.loads(json.dumps(payload))
    reordered["components"][0], reordered["components"][1] = (
        reordered["components"][1],
        reordered["components"][0],
    )
    with pytest.raises(AdvancedRiskArtifactError):
        _validate_json_schema(reordered, schema, field="release-manifest")

    unsafe = json.loads(json.dumps(payload))
    unsafe["components"][0]["files"][0]["relative_path"] = "../escape.json"
    with pytest.raises(AdvancedRiskArtifactError):
        _validate_json_schema(unsafe, schema, field="release-manifest")

    extra = json.loads(json.dumps(payload))
    extra["components"].append(extra["components"][-1])
    with pytest.raises(AdvancedRiskArtifactError):
        _validate_json_schema(extra, schema, field="release-manifest")
