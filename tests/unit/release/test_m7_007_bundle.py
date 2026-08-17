"""Focused M7-007 immutable bundle, reader, and readiness tests."""

from __future__ import annotations

import gzip
import io
import json
import os
import subprocess
import sys
import tarfile
import zipfile
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

import equity_risk_engine.release.bundle as bundle_module
from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.release.bundle import (
    RELEASE_READINESS_EVIDENCE_PATH,
    BoundReleaseReadinessEvidence,
    BundleChecksum,
    BundlePayload,
    GateAuthorityDecision,
    GateAuthorityOrigin,
    GateEvidenceOrigin,
    ReleaseBundleError,
    ReleaseGateArtifact,
    ReleaseGateAuthority,
    ReleaseGateCheckEvidence,
    ReleasePreflight,
    ReleaseReadinessBlocker,
    ReleaseReadinessEvidence,
    ReleaseReadinessGate,
    RetainedGateEvidence,
    assemble_release_bundle,
    derive_candidate_scope_id,
    parse_release_gate_artifact,
    parse_release_gate_authority,
    parse_release_gate_check_evidence,
    parse_release_manifest,
    parse_release_readiness_evidence,
    release_preflight,
    validate_release_bundle,
)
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
    ReleaseFile,
    ReleaseLimitation,
    ReleaseManifest,
    ReleaseSourceIdentity,
)
from equity_risk_engine.release.drills import (
    AUDIT_FINAL_DIFF_V1,
    AUDIT_FOUNDATION_DECISIONS_V1,
    AUDIT_MACHINE_SUITE_V1,
    AUDIT_ORIGINAL_REQUEST_V1,
    FULL_SUITE_COLLECTION_AUTHORITY_UNAVAILABLE,
    MILESTONE_AUDIT_REPORT_PATH,
    PRE_AUDIT_READINESS_SNAPSHOT_V1,
    RETAINED_AUDIT_PACKAGE_PATH,
    RISK_LIMITATIONS_REVIEW_PATH,
    AuditPackageItem,
    AuditPackageKind,
    MilestoneAuditReport,
    RiskDisposition,
    RiskLimitationsReview,
    RiskRecord,
    RiskSeverity,
)
from equity_risk_engine.release.security import EvidenceExecution

SHA_A = "sha256-" + "a" * 64


def _digest(content: bytes) -> str:
    return f"sha256-{sha256(content).hexdigest()}"


def _wheel_bytes(*, name: str = "equity-risk-engine", version: str = "1.0.0rc1") -> bytes:
    normalized_name = name.replace("-", "_")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        for archive_name, content in (
            ("equity_risk_engine/__init__.py", b"__version__ = '1.0.0rc1'\n"),
            (
                f"{normalized_name}-{version}.dist-info/METADATA",
                (f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n").encode(),
            ),
        ):
            member = zipfile.ZipInfo(archive_name, date_time=(1980, 1, 1, 0, 0, 0))
            member.compress_type = zipfile.ZIP_DEFLATED
            member.external_attr = 0o644 << 16
            archive.writestr(member, content)
    return buffer.getvalue()


def _sdist_bytes(*, name: str = "equity-risk-engine", version: str = "1.0.0rc1") -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        content = f"[project]\nname='{name}'\nversion='{version}'\n".encode()
        normalized_name = name.replace("-", "_")
        member = tarfile.TarInfo(f"{normalized_name}-{version}/pyproject.toml")
        member.size = len(content)
        member.mode = 0o644
        member.mtime = 0
        archive.addfile(member, io.BytesIO(content))
    return gzip.compress(buffer.getvalue(), mtime=0)


def _candidate() -> tuple[ReleaseManifest, tuple[BundlePayload, ...]]:
    contents = {
        f"{name}/evidence.json": canonical_json_bytes({"component": name, "synthetic": True})
        for name in REQUIRED_COMPONENT_NAMES
    }
    contents[MILESTONE_AUDIT_REPORT_PATH] = canonical_json_bytes(
        {"recommendation": "PASS", "synthetic": True}
    )
    contents["limitations/evidence.json"] = canonical_json_bytes(
        {"disposition": "ACCEPTED_UNDER_D123", "synthetic": True}
    )
    limitation = ReleaseLimitation(
        limitation_code="SYNTHETIC_LIMITATION",
        description_digest=_digest(contents["limitations/evidence.json"]),
        evidence_reference="limitations/evidence.json",
        disposition=LimitationDisposition.ACCEPTED_UNDER_D123,
        release_blocking=False,
    )
    components = tuple(
        ReleaseComponent(
            component_name=name,
            evidence_kind=f"{name}-evidence",
            producer="m7-release-evidence",
            command=f"verify {name}",
            execution_environment_id="synthetic-offline",
            code_source_id="release-source-v1",
            dependency_lock_id="uv-lock-v1",
            configuration_id="release-config-v1",
            fixture_id="synthetic-release-fixture-v1",
            duration_seconds=1.0,
            status=EvidenceStatus.PASSED,
            sealed=True,
            compatible=True,
            classification=EvidenceClassification.SHAREABLE,
            files=tuple(
                ReleaseFile(
                    relative_path=path,
                    content_digest=_digest(content),
                )
                for path, content in sorted(contents.items())
                if path.startswith(f"{name}/")
            ),
            limitation_ids=(limitation.limitation_id,) if name == "limitations" else (),
        )
        for name in REQUIRED_COMPONENT_NAMES
    )
    audit = ReleaseAudit(
        recommendation=AuditRecommendation.PASS,
        status=EvidenceStatus.PASSED,
        report_path=MILESTONE_AUDIT_REPORT_PATH,
        report_digest=_digest(contents[MILESTONE_AUDIT_REPORT_PATH]),
        critical_finding_count=0,
        high_finding_count=0,
        limitation_ids=(),
        d123_dispositioned=True,
    )
    manifest = ReleaseManifest(
        source=ReleaseSourceIdentity(
            python_version="1.0.0rc1",
            release_tag="v1.0.0-rc.1",
            source_commit="1" * 40,
            code_source_id="release-source-v1",
            source_commit_exists=True,
            tag_exists=True,
            tag_resolves_to_source=True,
            fresh_checkout_clean=True,
        ),
        dependency_lock_ids=("uv-lock-v1",),
        build_lock_ids=("python-build-lock-v1",),
        configuration_ids=("release-config-v1",),
        schema_ids=("release-manifest-v1",),
        template_ids=("joined-report-v2",),
        fixture_ids=("synthetic-release-fixture-v1",),
        code_source_ids=("release-source-v1",),
        components=components,
        audit=audit,
        limitations=(limitation,),
    )
    payloads = tuple(
        BundlePayload(relative_path=path, content=content)
        for path, content in sorted(contents.items())
    )
    return manifest, payloads


def _assemble(tmp_path: Path) -> tuple[Path, ReleaseManifest]:
    manifest, payloads = _candidate()
    source = tmp_path / "source"
    staging = tmp_path / "staging"
    output = tmp_path / "output"
    source.mkdir()
    staging.mkdir()
    output.mkdir()
    destination = output / "v1.0.0-rc.1"
    assembled = assemble_release_bundle(
        source_checkout=source,
        staging_parent=staging,
        destination=destination,
        manifest=manifest,
        payloads=payloads,
    )
    assert assembled.manifest.release_manifest_id == manifest.release_manifest_id
    return destination, manifest


def test_golden_bundle_is_deterministic_exact_and_independently_readable(tmp_path: Path) -> None:
    first_root = tmp_path / "first"
    second_root = tmp_path / "second"
    first_root.mkdir()
    second_root.mkdir()
    first, manifest = _assemble(first_root)
    second, _ = _assemble(second_root)

    first_result = validate_release_bundle(first.resolve())
    second_result = validate_release_bundle(second.resolve())
    assert first_result.bundle_id == second_result.bundle_id
    assert first_result.manifest.canonical_bytes() == manifest.canonical_bytes()
    assert {path.name for path in first.iterdir() if path.is_dir()} == set(REQUIRED_COMPONENT_NAMES)
    assert {path.name for path in first.iterdir() if path.is_file()} == {
        RELEASE_MANIFEST_PATH,
        RELEASE_CHECKSUM_PATH,
    }
    assert (first / RELEASE_CHECKSUM_PATH).read_bytes() == (
        second / RELEASE_CHECKSUM_PATH
    ).read_bytes()
    checksum_paths = [
        line.split("  ", 1)[1] for line in (first / RELEASE_CHECKSUM_PATH).read_text().splitlines()
    ]
    assert checksum_paths == sorted(checksum_paths)
    assert RELEASE_MANIFEST_PATH in checksum_paths
    assert RELEASE_CHECKSUM_PATH not in checksum_paths


def test_create_is_exclusive_cleans_staging_and_rejects_source_cycle(tmp_path: Path) -> None:
    destination, manifest = _assemble(tmp_path)
    _, payloads = _candidate()
    with pytest.raises(ReleaseBundleError, match="RELEASE_BUNDLE_DESTINATION_EXISTS"):
        assemble_release_bundle(
            source_checkout=tmp_path / "source",
            staging_parent=tmp_path / "staging",
            destination=destination,
            manifest=manifest,
            payloads=payloads,
        )
    assert list((tmp_path / "staging").iterdir()) == []

    inside = tmp_path / "source" / "generated"
    inside.mkdir()
    with pytest.raises(ReleaseBundleError, match="RELEASE_BUNDLE_SOURCE_CYCLE"):
        assemble_release_bundle(
            source_checkout=tmp_path / "source",
            staging_parent=inside,
            destination=tmp_path / "output" / "second",
            manifest=manifest,
            payloads=payloads,
        )


def test_manifest_reader_rejects_noncanonical_duplicate_unknown_and_identity_tamper() -> None:
    manifest, _ = _candidate()
    payload = manifest.canonical_payload()
    pretty = json.dumps(payload, indent=2).encode()
    with pytest.raises(ReleaseBundleError, match="RELEASE_MANIFEST_NOT_CANONICAL"):
        parse_release_manifest(pretty)

    duplicate = manifest.canonical_bytes().replace(b'{"audit":', b'{"audit":null,"audit":', 1)
    with pytest.raises(ReleaseBundleError, match="RELEASE_BUNDLE_JSON_INVALID"):
        parse_release_manifest(duplicate)

    unknown = dict(payload)
    unknown["unknown"] = True
    with pytest.raises(ReleaseBundleError, match="RELEASE_MANIFEST_SCHEMA_INVALID"):
        parse_release_manifest(canonical_json_bytes(unknown))

    tampered = dict(payload)
    tampered["release_manifest_id"] = "sha256-" + "f" * 64
    with pytest.raises(ReleaseBundleError, match="RELEASE_MANIFEST_IDENTITY_MISMATCH"):
        parse_release_manifest(canonical_json_bytes(tampered))


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("source", "source_identity_id", "sha256-" + "f" * 64),
        ("component", "component_id", "sha256-" + "f" * 64),
        ("audit", "audit_id", "sha256-" + "f" * 64),
        ("limitation", "limitation_id", "sha256-" + "f" * 64),
        ("root", "eligibility", "INELIGIBLE"),
    ],
)
def test_manifest_reader_reconstructs_all_retained_identities(
    section: str, field: str, value: str
) -> None:
    manifest, _ = _candidate()
    payload = json.loads(manifest.canonical_bytes())
    if section == "source":
        payload["source"][field] = value
    elif section == "component":
        payload["components"][0][field] = value
    elif section == "audit":
        payload["audit"][field] = value
    elif section == "limitation":
        payload["limitations"][0][field] = value
    else:
        payload[field] = value
    with pytest.raises(ReleaseBundleError, match="RELEASE_MANIFEST_IDENTITY_MISMATCH"):
        parse_release_manifest(canonical_json_bytes(payload))


@pytest.mark.parametrize("attack", ["checksum", "component", "extra", "missing", "directory"])
def test_reader_rejects_checksum_component_and_exact_set_attacks(
    tmp_path: Path, attack: str
) -> None:
    destination, _ = _assemble(tmp_path)
    if attack == "checksum":
        path = destination / RELEASE_CHECKSUM_PATH
        path.write_bytes(path.read_bytes().replace(b"a", b"b", 1))
    elif attack == "component":
        (destination / "fixtures/evidence.json").write_bytes(b"{}")
    elif attack == "extra":
        (destination / "fixtures/extra.json").write_bytes(b"{}")
    elif attack == "missing":
        (destination / "fixtures/evidence.json").unlink()
    else:
        (destination / "fixtures/unexpected").mkdir()
    with pytest.raises(ReleaseBundleError):
        validate_release_bundle(destination.resolve())


@pytest.mark.parametrize("attack", ["duplicate", "traversal"])
def test_checksum_reader_rejects_duplicate_and_unsafe_paths(tmp_path: Path, attack: str) -> None:
    destination, _ = _assemble(tmp_path)
    checksum = destination / RELEASE_CHECKSUM_PATH
    lines = checksum.read_bytes().splitlines(keepends=True)
    if attack == "duplicate":
        checksum.write_bytes(b"".join((lines[0], lines[0], *lines[1:])))
    else:
        digest = lines[0].split(b"  ", 1)[0]
        checksum.write_bytes(b"".join((digest + b"  ../escape\n", *lines[1:])))
    with pytest.raises(ReleaseBundleError, match="RELEASE_(CHECKSUM|BUNDLE_PATH)"):
        validate_release_bundle(destination.resolve())


def test_regular_reader_detects_in_place_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "mutable.bin"
    path.write_bytes(b"a" * (2 * 1024 * 1024))
    original_read = os.read
    mutated = False

    def mutating_read(descriptor: int, count: int) -> bytes:
        nonlocal mutated
        content = original_read(descriptor, count)
        if content and not mutated:
            mutated = True
            path.write_bytes(b"b" * (2 * 1024 * 1024))
        return content

    monkeypatch.setattr(os, "read", mutating_read)
    with pytest.raises(ReleaseBundleError, match="RELEASE_BUNDLE_FILE_MUTATED"):
        bundle_module._read_regular(path, field="mutable.bin")


@pytest.mark.parametrize("attack", ["symlink", "hardlink", "fifo"])
def test_reader_rejects_symlink_hardlink_and_special_files(tmp_path: Path, attack: str) -> None:
    destination, _ = _assemble(tmp_path)
    path = destination / "fixtures/evidence.json"
    original = path.read_bytes()
    path.unlink()
    if attack == "symlink":
        path.symlink_to(destination / "quality-gates/evidence.json")
    elif attack == "hardlink":
        source = destination / "quality-gates/evidence.json"
        os.link(source, path)
    else:
        os.mkfifo(path)
    with pytest.raises(ReleaseBundleError, match="RELEASE_BUNDLE_FILE_TYPE_INVALID"):
        validate_release_bundle(destination.resolve())
    if attack == "fifo":
        path.unlink()
        path.write_bytes(original)


def test_payload_contract_rejects_unsafe_duplicate_digest_and_classification(
    tmp_path: Path,
) -> None:
    manifest, payloads = _candidate()
    with pytest.raises(ReleaseBundleError, match="RELEASE_BUNDLE_PATH_INVALID"):
        BundlePayload(relative_path="../escape", content=b"x")
    source = tmp_path / "source"
    staging = tmp_path / "staging"
    output = tmp_path / "output"
    source.mkdir()
    staging.mkdir()
    output.mkdir()
    with pytest.raises(ReleaseBundleError, match="RELEASE_BUNDLE_PAYLOAD_SET_INVALID"):
        assemble_release_bundle(
            source_checkout=source,
            staging_parent=staging,
            destination=output / "duplicate",
            manifest=manifest,
            payloads=tuple(sorted((*payloads, payloads[0]), key=lambda item: item.relative_path)),
        )
    changed = replace(payloads[0], content=b"changed")
    with pytest.raises(ReleaseBundleError, match="RELEASE_BUNDLE_PAYLOAD_MISMATCH"):
        assemble_release_bundle(
            source_checkout=source,
            staging_parent=staging,
            destination=output / "changed",
            manifest=manifest,
            payloads=tuple(sorted((changed, *payloads[1:]), key=lambda item: item.relative_path)),
        )


@pytest.mark.parametrize(
    "unsafe",
    [
        b"Authorization: Bear" + b"er synthetic-token-value",
        b"-----BEGIN " + b"PRIVATE KEY-----",
        b"/Us" + b"ers/private-user/project",
        b"tiin" + b"go_raw_response",
        b'<script src="https:' + b'//outside.invalid/a.js"></script>',
    ],
)
def test_strict_release_bundle_scrub_rejects_unshareable_content(
    tmp_path: Path, unsafe: bytes
) -> None:
    manifest, payloads = _candidate()
    target = next(item for item in payloads if item.relative_path == "fixtures/evidence.json")
    contents = {item.relative_path: item.content for item in payloads}
    contents[target.relative_path] = unsafe
    components = tuple(
        ReleaseComponent(
            component_name=component.component_name,
            evidence_kind=component.evidence_kind,
            producer=component.producer,
            command=component.command,
            execution_environment_id=component.execution_environment_id,
            code_source_id=component.code_source_id,
            dependency_lock_id=component.dependency_lock_id,
            configuration_id=component.configuration_id,
            fixture_id=component.fixture_id,
            duration_seconds=component.duration_seconds,
            status=component.status,
            sealed=component.sealed,
            compatible=component.compatible,
            classification=component.classification,
            files=tuple(
                ReleaseFile(
                    relative_path=file.relative_path,
                    content_digest=_digest(contents[file.relative_path]),
                )
                for file in component.files
            ),
            limitation_ids=component.limitation_ids,
        )
        for component in manifest.components
    )
    hostile_manifest = ReleaseManifest(
        source=manifest.source,
        dependency_lock_ids=manifest.dependency_lock_ids,
        build_lock_ids=manifest.build_lock_ids,
        configuration_ids=manifest.configuration_ids,
        schema_ids=manifest.schema_ids,
        template_ids=manifest.template_ids,
        fixture_ids=manifest.fixture_ids,
        code_source_ids=manifest.code_source_ids,
        components=components,
        audit=manifest.audit,
        limitations=manifest.limitations,
    )
    source = tmp_path / "source"
    staging = tmp_path / "staging"
    output = tmp_path / "output"
    source.mkdir()
    staging.mkdir()
    output.mkdir()
    with pytest.raises(ValueError, match="INVENTORY_"):
        assemble_release_bundle(
            source_checkout=source,
            staging_parent=staging,
            destination=output / "unsafe",
            manifest=hostile_manifest,
            payloads=tuple(
                BundlePayload(path, content) for path, content in sorted(contents.items())
            ),
        )
    assert not (output / "unsafe").exists()
    assert list(staging.iterdir()) == []


def _git(root: Path, *arguments: str) -> str:
    result = subprocess.run(
        ("git", "-C", os.fspath(root), *arguments),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return result.stdout.strip()


def _clean_release_checkout(tmp_path: Path) -> tuple[Path, str]:
    root = tmp_path / "checkout"
    root.mkdir()
    (root / "pyproject.toml").write_text(
        '[project]\nname = "synthetic-release"\nversion = "1.0.0rc1"\n',
        encoding="utf-8",
    )
    _git(root, "init", "-q")
    _git(root, "add", "pyproject.toml")
    _git(
        root,
        "-c",
        "user.name=Synthetic Test",
        "-c",
        "user.email=synthetic@example.invalid",
        "commit",
        "-q",
        "-m",
        "synthetic release source",
    )
    commit = _git(root, "rev-parse", "HEAD")
    _git(root, "tag", "v1.0.0-rc.1")
    return root.resolve(), commit


_AUTHORITY_GATES = {
    ReleaseReadinessGate.PROVIDER,
    ReleaseReadinessGate.LEGAL,
    ReleaseReadinessGate.PUBLICATION,
}
_GATE_BLOCKERS = {
    ReleaseReadinessBlocker.LOCK_EVIDENCE_MISSING,
    ReleaseReadinessBlocker.DISTRIBUTION_EVIDENCE_MISSING,
    ReleaseReadinessBlocker.COMPONENT_EVIDENCE_MISSING,
    ReleaseReadinessBlocker.MATRIX_EVIDENCE_MISSING,
    ReleaseReadinessBlocker.PROVIDER_EVIDENCE_MISSING,
    ReleaseReadinessBlocker.LEGAL_EVIDENCE_MISSING,
    ReleaseReadinessBlocker.INDEPENDENT_AUDIT_MISSING,
    ReleaseReadinessBlocker.LIMITATION_DISPOSITION_MISSING,
    ReleaseReadinessBlocker.PUBLICATION_EVIDENCE_MISSING,
}


_CHECK_PATHS: dict[ReleaseReadinessGate, dict[str, str]] = {
    ReleaseReadinessGate.LOCK: {
        "LOCK_CONSISTENCY": "source-and-lock/lock-consistency.json",
        "FROZEN_INSTALL": "source-and-lock/frozen-install.json",
    },
    ReleaseReadinessGate.DISTRIBUTION: {
        "WHEEL_PRESENT": "distributions/wheel-present-check.v1.json",
        "SDIST_PRESENT": "distributions/sdist-present-check.v1.json",
        "BUILD_PAIR_BYTE_REPRODUCIBLE": "distributions/reproducibility.json",
        "CLEAN_INSTALL": "distributions/clean-install.json",
    },
    ReleaseReadinessGate.COMPONENTS: {
        "MILESTONE_ITEMS_COMPLETE": "quality-gates/milestone-items.json",
        "FULL_SUITE": "quality-gates/full-suite.json",
        "SCHEMA_VALIDATION": "quality-gates/schema-validation.json",
        "SECURITY_SCRUB": "quality-gates/security-scrub.json",
        "FRONTEND": "quality-gates/frontend.json",
        "STATISTICAL_EVIDENCE": "quality-gates/statistical-evidence.json",
        "SECURITY_QUALIFICATION": "quality-gates/security-qualification.json",
        "PERFORMANCE_CAMPAIGN": "quality-gates/performance-campaign.json",
        "WALK_FORWARD_EVIDENCE": "quality-gates/walk-forward-evidence.json",
        "REFERENCE_REPORT": "quality-gates/reference-report.json",
    },
    ReleaseReadinessGate.SUPPORTED_MATRIX: {
        cell: f"quality-gates/matrix-{cell}.json"
        for cell in bundle_module.SUPPORTED_RELEASE_MATRIX_CELLS
    },
    ReleaseReadinessGate.PROVIDER: {
        "PROVIDER_CONTRACT": "provider-and-licensing/provider-contract.json",
        "CREDENTIAL_CUSTODY": "provider-and-licensing/credential-custody.json",
        "LIVE_PROVIDER": "provider-and-licensing/live-provider.json",
    },
    ReleaseReadinessGate.LEGAL: {
        "LICENSE_INVENTORY": "provider-and-licensing/license-inventory.json",
        "ATTRIBUTION": "provider-and-licensing/attribution.json",
        "LEGAL_REVIEW": "provider-and-licensing/legal-review.json",
    },
    ReleaseReadinessGate.INDEPENDENT_AUDIT: {
        "AUDIT_PACKAGE": "audit/audit-package-check.v1.json",
        "AUDIT_REPORT": "audit/audit-report-check.v1.json",
    },
    ReleaseReadinessGate.LIMITATIONS: {
        "LIMITATION_REVIEW": "limitations/limitation-review.json",
    },
    ReleaseReadinessGate.PUBLICATION: {
        "TAG_PUBLICATION": "distributions/tag-publication.json",
        "WHEEL_PUBLICATION": "distributions/wheel-publication.json",
        "SDIST_PUBLICATION": "distributions/sdist-publication.json",
    },
}

_WHEEL_PATH = "distributions/build-a/equity_risk_engine-1.0.0rc1-py3-none-any.whl"
_SDIST_PATH = "distributions/build-a/equity_risk_engine-1.0.0rc1.tar.gz"
_WHEEL_B_PATH = "distributions/build-b/equity_risk_engine-1.0.0rc1-py3-none-any.whl"
_SDIST_B_PATH = "distributions/build-b/equity_risk_engine-1.0.0rc1.tar.gz"
_CHECK_SUBJECTS: dict[str, tuple[str, ...]] = {
    "LOCK_CONSISTENCY": (),
    "FROZEN_INSTALL": (),
    "WHEEL_PRESENT": (_WHEEL_PATH,),
    "SDIST_PRESENT": (_SDIST_PATH,),
    "BUILD_PAIR_BYTE_REPRODUCIBLE": (
        _WHEEL_PATH,
        _SDIST_PATH,
        _WHEEL_B_PATH,
        _SDIST_B_PATH,
    ),
    "CLEAN_INSTALL": (),
    "MILESTONE_ITEMS_COMPLETE": (),
    "FULL_SUITE": (),
    "SCHEMA_VALIDATION": (),
    "SECURITY_SCRUB": (),
    "FRONTEND": (),
    "STATISTICAL_EVIDENCE": ("statistical-evidence/evidence.json",),
    "SECURITY_QUALIFICATION": ("local-api-security/evidence.json",),
    "PERFORMANCE_CAMPAIGN": ("benchmark/evidence.json",),
    "WALK_FORWARD_EVIDENCE": ("walk-forward/evidence.json",),
    "REFERENCE_REPORT": ("walk-forward/evidence.json",),
    **{cell: (_WHEEL_PATH,) for cell in bundle_module.SUPPORTED_RELEASE_MATRIX_CELLS},
    "PROVIDER_CONTRACT": (),
    "CREDENTIAL_CUSTODY": (),
    "LIVE_PROVIDER": (),
    "LICENSE_INVENTORY": (),
    "ATTRIBUTION": (),
    "LEGAL_REVIEW": (),
    "AUDIT_PACKAGE": (),
    "AUDIT_REPORT": (),
    "LIMITATION_REVIEW": (),
    "TAG_PUBLICATION": (),
    "WHEEL_PUBLICATION": (_WHEEL_PATH,),
    "SDIST_PUBLICATION": (_SDIST_PATH,),
}

_AUDIT_INPUT_PATHS = {
    AuditPackageKind.ORIGINAL_REQUEST: "audit/input/original-request.v1.json",
    AuditPackageKind.FOUNDATION_AND_DECISIONS: "audit/input/foundation-decisions.v1.json",
    AuditPackageKind.FINAL_DIFF: "audit/input/final-diff.v1.json",
    AuditPackageKind.FULL_SUITE_OUTPUT: "audit/input/full-suite-output.v1.json",
    AuditPackageKind.RELEASE_EVIDENCE: "audit/input/pre-audit-readiness.v1.json",
    AuditPackageKind.BENCHMARK: "audit/input/performance-campaign.v1.json",
    AuditPackageKind.REFERENCE_REPORT: "audit/input/release-reference-archive.v1.json",
    AuditPackageKind.RISK_AND_LIMITATIONS: "audit/input/risk-limitations-review.v1.json",
}


def _identified_content(payload: dict[str, object], *, identity_field: str) -> bytes:
    return canonical_json_bytes({identity_field: canonical_sha256_id(payload), **payload})


def _strict_audit_subject_contents(*, source_commit: str, limitation_id: str) -> dict[str, bytes]:
    request = _identified_content(
        {
            "contract_id": AUDIT_ORIGINAL_REQUEST_V1,
            "request_text": "Independently audit the exact Milestone 7 candidate.",
        },
        identity_field="record_id",
    )
    foundation = _identified_content(
        {
            "accepted": True,
            "contract_id": AUDIT_FOUNDATION_DECISIONS_V1,
            "decision_ids": ["D164", "D165", "D166"],
            "foundation_id": "M7_HARDENING_AND_RELEASE_1",
        },
        identity_field="record_id",
    )
    final_diff = _identified_content(
        {
            "base_commit": "1" * 40,
            "changed_paths": ["src/equity_risk_engine/release/bundle.py"],
            "contract_id": AUDIT_FINAL_DIFF_V1,
            "diff_digest": SHA_A,
            "source_commit": source_commit,
        },
        identity_field="record_id",
    )
    full_suite = _identified_content(
        {
            "collection_digest": SHA_A,
            "collected_count": 2,
            "command_id": "PYTEST_FULL_PROJECT_SUITE_V1",
            "contract_id": AUDIT_MACHINE_SUITE_V1,
            "eligible": False,
            "error_count": 0,
            "exit_code": 0,
            "failed_count": 0,
            "full_suite_check_evidence_id": SHA_A,
            "junit_digest": SHA_A,
            "passed_count": 2,
            "reason_code": FULL_SUITE_COLLECTION_AUTHORITY_UNAVAILABLE,
            "semantic_pass": False,
            "skipped_count": 0,
            "source_commit": source_commit,
        },
        identity_field="suite_id",
    )
    pre_audit = _identified_content(
        {
            "contract_id": PRE_AUDIT_READINESS_SNAPSHOT_V1,
            "included_gates": sorted(
                gate.value
                for gate in ReleaseReadinessGate
                if gate
                not in {
                    ReleaseReadinessGate.INDEPENDENT_AUDIT,
                    ReleaseReadinessGate.PUBLICATION,
                }
            ),
            "release_tag": "v1.0.0-rc.1",
            "release_version": "1.0.0rc1",
            "source_commit": source_commit,
        },
        identity_field="snapshot_id",
    )
    performance = canonical_json_bytes(
        {"contract_id": "TEST_PERFORMANCE_CAMPAIGN_V1", "retained": True}
    )
    reference = canonical_json_bytes(
        {"contract_id": "TEST_RELEASE_REFERENCE_ARCHIVE_V1", "retained": True}
    )
    risk_review = RiskLimitationsReview(
        records=(
            RiskRecord(
                risk_id="M7_TEST_RISK",
                severity=RiskSeverity.LOW,
                disposition=RiskDisposition.RESOLVED,
                evidence_digest=SHA_A,
            ),
        ),
        limitation_ids=(limitation_id,),
    ).canonical_bytes()
    content_by_reference = {
        _AUDIT_INPUT_PATHS[AuditPackageKind.ORIGINAL_REQUEST]: request,
        _AUDIT_INPUT_PATHS[AuditPackageKind.FOUNDATION_AND_DECISIONS]: foundation,
        _AUDIT_INPUT_PATHS[AuditPackageKind.FINAL_DIFF]: final_diff,
        _AUDIT_INPUT_PATHS[AuditPackageKind.FULL_SUITE_OUTPUT]: full_suite,
        _AUDIT_INPUT_PATHS[AuditPackageKind.RELEASE_EVIDENCE]: pre_audit,
        _AUDIT_INPUT_PATHS[AuditPackageKind.BENCHMARK]: performance,
        _AUDIT_INPUT_PATHS[AuditPackageKind.REFERENCE_REPORT]: reference,
        _AUDIT_INPUT_PATHS[AuditPackageKind.RISK_AND_LIMITATIONS]: risk_review,
    }
    items = tuple(
        AuditPackageItem(
            kind=kind,
            evidence_reference=_AUDIT_INPUT_PATHS[kind],
            evidence_digest=_digest(content_by_reference[_AUDIT_INPUT_PATHS[kind]]),
        )
        for kind in AuditPackageKind
    )
    snapshot_payload = json.loads(pre_audit)
    identity = {
        "candidate_binding_id": SHA_A,
        "items": [item.canonical_payload() for item in items],
        "pre_audit_snapshot_id": snapshot_payload["snapshot_id"],
    }
    package_id = canonical_sha256_id(identity)
    package = canonical_json_bytes({"audit_package_id": package_id, **identity})
    report = MilestoneAuditReport(
        candidate_binding_id=SHA_A,
        audit_package_id=package_id,
        auditor_id="independent-auditor",
        auditor_identity_digest=SHA_A,
        recommendation=AuditRecommendation.PASS,
        findings=(),
    ).canonical_bytes()
    return {
        **content_by_reference,
        RETAINED_AUDIT_PACKAGE_PATH: package,
        MILESTONE_AUDIT_REPORT_PATH: report,
        RISK_LIMITATIONS_REVIEW_PATH: risk_review,
    }


def _rebuild_manifest(
    base: ReleaseManifest,
    contents: dict[str, bytes],
    source_commit: str,
    *,
    fresh_checkout_clean: bool = True,
) -> ReleaseManifest:
    components = tuple(
        ReleaseComponent(
            component_name=component.component_name,
            evidence_kind=component.evidence_kind,
            producer=component.producer,
            command=component.command,
            execution_environment_id=component.execution_environment_id,
            code_source_id=component.code_source_id,
            dependency_lock_id=component.dependency_lock_id,
            configuration_id=component.configuration_id,
            fixture_id=component.fixture_id,
            duration_seconds=component.duration_seconds,
            status=component.status,
            sealed=component.sealed,
            compatible=component.compatible,
            classification=component.classification,
            files=tuple(
                ReleaseFile(relative_path=path, content_digest=_digest(content))
                for path, content in sorted(contents.items())
                if path.startswith(f"{component.component_name}/")
            ),
            limitation_ids=component.limitation_ids,
        )
        for component in base.components
    )
    return ReleaseManifest(
        source=ReleaseSourceIdentity(
            python_version="1.0.0rc1",
            release_tag="v1.0.0-rc.1",
            source_commit=source_commit,
            code_source_id=base.source.code_source_id,
            source_commit_exists=True,
            tag_exists=True,
            tag_resolves_to_source=True,
            fresh_checkout_clean=fresh_checkout_clean,
        ),
        dependency_lock_ids=base.dependency_lock_ids,
        build_lock_ids=base.build_lock_ids,
        configuration_ids=base.configuration_ids,
        schema_ids=base.schema_ids,
        template_ids=base.template_ids,
        fixture_ids=base.fixture_ids,
        code_source_ids=base.code_source_ids,
        components=components,
        audit=ReleaseAudit(
            recommendation=base.audit.recommendation,
            status=base.audit.status,
            report_path=base.audit.report_path,
            report_digest=_digest(contents[base.audit.report_path]),
            critical_finding_count=base.audit.critical_finding_count,
            high_finding_count=base.audit.high_finding_count,
            limitation_ids=base.audit.limitation_ids,
            d123_dispositioned=base.audit.d123_dispositioned,
        ),
        limitations=base.limitations,
    )


def _check_facts(
    code: str,
    manifest: ReleaseManifest,
    contents: dict[str, bytes],
    *,
    failed: bool,
) -> dict[str, object]:
    wheel_digest = _digest(contents[_WHEEL_PATH])
    sdist_digest = _digest(contents[_SDIST_PATH])
    wheel_b_digest = _digest(contents[_WHEEL_B_PATH])
    sdist_b_digest = _digest(contents[_SDIST_B_PATH])
    if code == "LOCK_CONSISTENCY":
        facts: dict[str, object] = {
            "dependency_lock_ids": list(manifest.dependency_lock_ids),
            "build_lock_ids": list(manifest.build_lock_ids),
            "resolved_dependency_count": 12,
            "lock_drift_count": 0,
        }
    elif code == "FROZEN_INSTALL":
        facts = {
            "installed_distribution_count": 12,
            "unresolved_requirement_count": 0,
            "lock_mutation_count": 0,
        }
    elif code in {"WHEEL_PRESENT", "SDIST_PRESENT"}:
        path = _WHEEL_PATH if code == "WHEEL_PRESENT" else _SDIST_PATH
        facts = {
            "distribution_kind": "WHEEL" if code == "WHEEL_PRESENT" else "SDIST",
            "filename": Path(path).name,
            "content_digest": _digest(contents[path]),
            "byte_length": len(contents[path]),
        }
    elif code == "BUILD_PAIR_BYTE_REPRODUCIBLE":
        facts = {
            "build_count": 2,
            "wheel_digest_a": wheel_digest,
            "wheel_digest_b": wheel_b_digest,
            "sdist_digest_a": sdist_digest,
            "sdist_digest_b": sdist_b_digest,
        }
    elif code == "CLEAN_INSTALL":
        facts = {
            "installed_version": manifest.source.python_version,
            "expected_version": manifest.source.python_version,
            "import_count": 1,
            "unresolved_requirement_count": 0,
        }
    elif code == "MILESTONE_ITEMS_COMPLETE":
        facts = {
            "required_item_count": 8,
            "completed_item_count": 8,
            "incomplete_item_ids": [],
        }
    elif code == "FULL_SUITE":
        facts = {
            "collected_count": 100,
            "passed_count": 100,
            "skipped_count": 0,
            "failed_count": 0,
            "error_count": 0,
            "exit_code": 0,
        }
    elif code == "SCHEMA_VALIDATION":
        facts = {
            "schema_catalog_count": len(manifest.schema_ids),
            "validated_schema_count": len(manifest.schema_ids),
            "invalid_schema_count": 0,
            "missing_schema_count": 0,
        }
    elif code == "SECURITY_SCRUB":
        facts = {
            "scanned_file_count": len(contents),
            "finding_count": 0,
            "scanner_contract": "RELEASE_CANDIDATE_INVENTORY_SCRUB_V1",
        }
    elif code == "FRONTEND":
        facts = {
            "typecheck_exit_code": 0,
            "unit_failed_count": 0,
            "build_exit_code": 0,
            "browser_engine_count": 3,
            "accessibility_violation_count": 0,
        }
    elif code == "STATISTICAL_EVIDENCE":
        facts = {
            "content_digest": _digest(contents["statistical-evidence/evidence.json"]),
            "statistical_evidence_id": SHA_A,
            "reference_case_count": 10,
            "worker_execution_count": 3,
        }
    elif code == "SECURITY_QUALIFICATION":
        facts = {
            "content_digest": _digest(contents["local-api-security/evidence.json"]),
            "security_qualification_id": SHA_A,
            "provider_control_count": 10,
            "loopback_control_count": 11,
            "network_phase_count": 5,
            "browser_engine_count": 3,
            "browser_control_count": 30,
            "inventory_scrub_count": 2,
        }
    elif code == "PERFORMANCE_CAMPAIGN":
        facts = {
            "content_digest": _digest(contents["benchmark/evidence.json"]),
            "campaign_id": SHA_A,
            "measurement_count": 30,
            "workflow_pair_count": 3,
        }
    elif code == "WALK_FORWARD_EVIDENCE":
        facts = {
            "content_digest": _digest(contents["walk-forward/evidence.json"]),
            "reference_evidence_id": SHA_A,
            "origin_count": 41,
            "schedule_row_count": 82,
            "forecast_package_count": 246,
            "realization_package_count": 82,
            "included_observation_count": 656,
            "complete_ten_session_origin_count": 41,
            "short_segment_exclusion_count": 0,
            "package_record_count": 334,
            "promotion_state_count": 6,
        }
    elif code == "REFERENCE_REPORT":
        facts = {
            "content_digest": _digest(contents["walk-forward/evidence.json"]),
            "report_html_digest": SHA_A,
            "report_context_digest": SHA_A,
            "report_reconciliation_digest": SHA_A,
            "source_cell_count": 430,
        }
    elif code in bundle_module.SUPPORTED_RELEASE_MATRIX_CELLS:
        if code == "node-browser-linux-x86_64":
            facts = {
                "cell_id": code,
                "node_version": "24.18.1",
                "npm_version": "11.16.0",
                "browser_engine_count": 3,
                "frontend_exit_code": 0,
                "installed_wheel_digest": wheel_digest,
            }
        else:
            _, python_version, operating_system, architecture = code.split("-", 3)
            facts = {
                "cell_id": code,
                "python_version": python_version,
                "operating_system": operating_system,
                "architecture": architecture,
                "quality_exit_code": 0,
                "statistical_exit_code": 0,
                "installed_wheel_digest": wheel_digest,
            }
    elif code == "PROVIDER_CONTRACT":
        facts = {"control_count": 6, "unresolved_control_count": 0, "endpoint_count": 2}
    elif code == "CREDENTIAL_CUSTODY":
        facts = {
            "secret_store_backend_count": 1,
            "token_exposure_count": 0,
            "raw_credential_value_count": 0,
        }
    elif code == "LIVE_PROVIDER":
        facts = {
            "market_data_provider": "Tiingo",
            "resolution_provider": "OpenFIGI",
            "observed_request_count": 2,
            "raw_credential_value_count": 0,
        }
    elif code == "LICENSE_INVENTORY":
        facts = {"package_count": 12, "unknown_license_count": 0}
    elif code == "ATTRIBUTION":
        facts = {"required_attribution_count": 2, "observed_attribution_count": 2}
    elif code == "LEGAL_REVIEW":
        facts = {"reviewed_obligation_count": 4, "unresolved_obligation_count": 0}
    elif code == "AUDIT_PACKAGE":
        facts = {"required_item_count": 8, "retained_item_count": 8, "missing_item_count": 0}
    elif code == "AUDIT_REPORT":
        facts = {
            "recommendation": manifest.audit.recommendation.value,
            "critical_finding_count": manifest.audit.critical_finding_count,
            "high_finding_count": manifest.audit.high_finding_count,
        }
    elif code == "LIMITATION_REVIEW":
        facts = {
            "manifest_limitation_count": len(manifest.limitations),
            "dispositioned_count": len(manifest.limitations),
            "unresolved_count": 0,
            "blocking_count": 0,
        }
    elif code == "TAG_PUBLICATION":
        facts = {
            "release_tag": manifest.source.release_tag,
            "resolved_source_commit": manifest.source.source_commit,
            "tag_object_digest": _digest(contents["source-and-lock/evidence.json"]),
        }
    elif code in {"WHEEL_PUBLICATION", "SDIST_PUBLICATION"}:
        path = _WHEEL_PATH if code == "WHEEL_PUBLICATION" else _SDIST_PATH
        facts = {
            "repository_name": "synthetic-release-repository",
            "published_version": manifest.source.python_version,
            "published_digest": _digest(contents[path]),
        }
    else:  # pragma: no cover - the fixture mirrors the closed production vocabulary
        raise AssertionError(code)
    if failed:
        failure: dict[str, tuple[str, object]] = {
            "LOCK_CONSISTENCY": ("lock_drift_count", 1),
            "FROZEN_INSTALL": ("unresolved_requirement_count", 1),
            "WHEEL_PRESENT": ("byte_length", 0),
            "SDIST_PRESENT": ("byte_length", 0),
            "BUILD_PAIR_BYTE_REPRODUCIBLE": ("build_count", 1),
            "CLEAN_INSTALL": ("unresolved_requirement_count", 1),
            "MILESTONE_ITEMS_COMPLETE": ("completed_item_count", 7),
            "FULL_SUITE": ("failed_count", 1),
            "SCHEMA_VALIDATION": ("invalid_schema_count", 1),
            "SECURITY_SCRUB": ("finding_count", 1),
            "FRONTEND": ("unit_failed_count", 1),
            "STATISTICAL_EVIDENCE": ("reference_case_count", 0),
            "SECURITY_QUALIFICATION": ("provider_control_count", 0),
            "PERFORMANCE_CAMPAIGN": ("measurement_count", 0),
            "WALK_FORWARD_EVIDENCE": ("origin_count", 0),
            "REFERENCE_REPORT": ("source_cell_count", 0),
            "PROVIDER_CONTRACT": ("unresolved_control_count", 1),
            "CREDENTIAL_CUSTODY": ("token_exposure_count", 1),
            "LIVE_PROVIDER": ("observed_request_count", 0),
            "LICENSE_INVENTORY": ("unknown_license_count", 1),
            "ATTRIBUTION": ("observed_attribution_count", 1),
            "LEGAL_REVIEW": ("unresolved_obligation_count", 1),
            "AUDIT_PACKAGE": ("missing_item_count", 1),
            "AUDIT_REPORT": ("high_finding_count", 1),
            "LIMITATION_REVIEW": ("unresolved_count", 1),
            "TAG_PUBLICATION": ("resolved_source_commit", "2" * 40),
            "WHEEL_PUBLICATION": ("published_version", "1.0.0rc2"),
            "SDIST_PUBLICATION": ("published_version", "1.0.0rc2"),
        }
        field, value = (
            ("frontend_exit_code", 1)
            if code == "node-browser-linux-x86_64"
            else ("quality_exit_code", 1)
            if code in bundle_module.SUPPORTED_RELEASE_MATRIX_CELLS
            else failure[code]
        )
        facts[field] = value
    return facts


def _observations(
    gate: ReleaseReadinessGate,
    contents: dict[str, bytes],
    manifest: ReleaseManifest,
) -> dict[str, object]:
    checks = [
        {
            "code": code,
            "evidence_reference": path,
            "evidence_digest": _digest(contents[path]),
        }
        for code, path in _CHECK_PATHS[gate].items()
    ]
    result: dict[str, object] = {"checks": checks}
    if gate is ReleaseReadinessGate.INDEPENDENT_AUDIT:
        result |= {
            "recommendation": manifest.audit.recommendation.value,
            "critical_finding_count": manifest.audit.critical_finding_count,
            "high_finding_count": manifest.audit.high_finding_count,
        }
    elif gate is ReleaseReadinessGate.LIMITATIONS:
        result["limitations"] = [
            {
                "limitation_id": item.limitation_id,
                "disposition": item.disposition.value,
                "release_blocking": item.release_blocking,
                "evidence_reference": item.evidence_reference,
                "evidence_digest": item.description_digest,
            }
            for item in manifest.limitations
        ]
    elif gate is ReleaseReadinessGate.PUBLICATION:
        result["release_tag"] = manifest.source.release_tag
    return result


def _candidate_with_readiness(
    source_commit: str,
    *,
    retained_artifact_gates: set[ReleaseReadinessGate] | None = None,
    external_authority_gates: set[ReleaseReadinessGate] | None = None,
    authority_decisions: dict[ReleaseReadinessGate, GateAuthorityDecision] | None = None,
    artifact_overrides: dict[ReleaseReadinessGate, dict[str, object]] | None = None,
    failed_gate: ReleaseReadinessGate | None = None,
    extra_contents: dict[str, bytes] | None = None,
    check_subject_overrides: dict[str, tuple[str, ...]] | None = None,
    check_content_overrides: dict[str, bytes] | None = None,
    check_fact_overrides: dict[str, dict[str, object]] | None = None,
    variant: bytes = b"a",
    replay_controls: dict[str, bytes] | None = None,
) -> tuple[
    ReleaseManifest,
    tuple[BundlePayload, ...],
    ReleaseReadinessEvidence,
    dict[ReleaseReadinessGate, ReleaseGateArtifact],
    dict[ReleaseReadinessGate, ReleaseGateAuthority],
]:
    base, payloads = _candidate()
    contents = {item.relative_path: item.content for item in payloads}
    contents["fixtures/replay-marker.json"] = canonical_json_bytes(
        {"synthetic": True, "variant": variant.decode("ascii")}
    )
    contents[_WHEEL_PATH] = _wheel_bytes()
    contents[_SDIST_PATH] = _sdist_bytes()
    contents[_WHEEL_B_PATH] = contents[_WHEEL_PATH]
    contents[_SDIST_B_PATH] = contents[_SDIST_PATH]
    if extra_contents is not None:
        contents.update(extra_contents)
    evidence_base = _rebuild_manifest(base, contents, source_commit)
    for gate, gate_paths in _CHECK_PATHS.items():
        for check_index, (code, path) in enumerate(gate_paths.items()):
            facts = _check_facts(
                code,
                evidence_base,
                contents,
                failed=gate is failed_gate and check_index == 0,
            )
            if check_fact_overrides is not None:
                facts.update(check_fact_overrides.get(code, {}))
            check = ReleaseGateCheckEvidence(
                check_code=code,
                subjects=tuple(
                    BundleChecksum(
                        relative_path=subject_path,
                        content_digest=_digest(contents[subject_path]),
                    )
                    for subject_path in sorted(
                        _CHECK_SUBJECTS[code]
                        if check_subject_overrides is None
                        else check_subject_overrides.get(code, _CHECK_SUBJECTS[code])
                    )
                ),
                facts=facts,
            )
            contents[path] = (
                check.canonical_bytes()
                if check_content_overrides is None
                else check_content_overrides.get(code, check.canonical_bytes())
            )
    interim = _rebuild_manifest(base, contents, source_commit)
    if replay_controls is not None:
        contents.update(replay_controls)
        final = _rebuild_manifest(base, contents, source_commit)
        replay_index = parse_release_readiness_evidence(contents[RELEASE_READINESS_EVIDENCE_PATH])
        replay_artifacts = {
            gate: parse_release_gate_artifact(contents[bundle_module._GATE_ARTIFACT_PATH[gate]])
            for gate in ReleaseReadinessGate
        }
        replay_authorities = {
            gate: parse_release_gate_authority(contents[bundle_module._GATE_AUTHORITY_PATH[gate]])
            for gate in _AUTHORITY_GATES
        }
        return (
            final,
            tuple(BundlePayload(path, content) for path, content in sorted(contents.items())),
            replay_index,
            replay_artifacts,
            replay_authorities,
        )
    scope_id = derive_candidate_scope_id(interim)
    artifacts: dict[ReleaseReadinessGate, ReleaseGateArtifact] = {}
    for gate in ReleaseReadinessGate:
        component = next(
            item
            for item in interim.components
            if item.component_name == bundle_module._GATE_COMPONENT[gate]
        )
        arguments: dict[str, object] = {
            "gate": gate,
            "candidate_scope_id": scope_id,
            "source_commit": source_commit,
            "code_source_id": interim.source.code_source_id,
            "dependency_lock_ids": interim.dependency_lock_ids,
            "build_lock_ids": interim.build_lock_ids,
            "configuration_ids": interim.configuration_ids,
            "fixture_ids": interim.fixture_ids,
            "command": component.command,
            "execution_environment_id": component.execution_environment_id,
            "execution": EvidenceExecution.EXECUTED,
            "origin": (
                GateEvidenceOrigin.RETAINED_EXECUTED_EVIDENCE
                if retained_artifact_gates is not None and gate in retained_artifact_gates
                else GateEvidenceOrigin.SYNTHETIC_TEST_FIXTURE
            ),
            "classification": EvidenceClassification.SHAREABLE,
            "observations": _observations(gate, contents, interim),
        }
        if artifact_overrides is not None:
            arguments.update(artifact_overrides.get(gate, {}))
        artifact = ReleaseGateArtifact(**arguments)
        artifacts[gate] = artifact
        contents[bundle_module._GATE_ARTIFACT_PATH[gate]] = artifact.canonical_bytes()
    authorities: dict[ReleaseReadinessGate, ReleaseGateAuthority] = {}
    for gate in _AUTHORITY_GATES:
        authority = ReleaseGateAuthority(
            gate=gate,
            scope=bundle_module._GATE_AUTHORITY_SCOPE[gate],
            decision=(
                GateAuthorityDecision.APPROVED
                if authority_decisions is None
                else authority_decisions.get(gate, GateAuthorityDecision.APPROVED)
            ),
            origin=(
                GateAuthorityOrigin.AUTHORIZED_EXTERNAL_RECORD
                if external_authority_gates is not None and gate in external_authority_gates
                else GateAuthorityOrigin.SYNTHETIC_TEST_FIXTURE
            ),
            candidate_scope_id=scope_id,
            python_version=interim.source.python_version,
            release_tag=interim.source.release_tag,
            source_commit=source_commit,
            code_source_ids=interim.code_source_ids,
            dependency_lock_ids=interim.dependency_lock_ids,
            build_lock_ids=interim.build_lock_ids,
            configuration_ids=interim.configuration_ids,
            fixture_ids=interim.fixture_ids,
        )
        authorities[gate] = authority
        contents[bundle_module._GATE_AUTHORITY_PATH[gate]] = authority.canonical_bytes()
    records = tuple(
        RetainedGateEvidence(
            gate=gate,
            artifact_reference=bundle_module._GATE_ARTIFACT_PATH[gate],
            artifact_digest=_digest(contents[bundle_module._GATE_ARTIFACT_PATH[gate]]),
            artifact_id=artifacts[gate].gate_artifact_id,
            authority_reference=(
                bundle_module._GATE_AUTHORITY_PATH[gate] if gate in _AUTHORITY_GATES else None
            ),
            authority_digest=(
                _digest(contents[bundle_module._GATE_AUTHORITY_PATH[gate]])
                if gate in _AUTHORITY_GATES
                else None
            ),
        )
        for gate in ReleaseReadinessGate
    )
    readiness_index = ReleaseReadinessEvidence(records)
    contents[RELEASE_READINESS_EVIDENCE_PATH] = readiness_index.canonical_bytes()
    final = _rebuild_manifest(base, contents, source_commit)
    assert derive_candidate_scope_id(final) == scope_id
    return (
        final,
        tuple(BundlePayload(path, content) for path, content in sorted(contents.items())),
        readiness_index,
        artifacts,
        authorities,
    )


def _materialize_preflight(
    tmp_path: Path,
    *,
    root: Path,
    commit: str,
    manifest: ReleaseManifest,
    payloads: tuple[BundlePayload, ...],
    name: str,
) -> ReleasePreflight:
    staging = tmp_path / f"{name}-staging"
    output = tmp_path / f"{name}-output"
    staging.mkdir()
    output.mkdir()
    destination = output / name
    assemble_release_bundle(
        source_checkout=root,
        staging_parent=staging,
        destination=destination,
        manifest=manifest,
        payloads=payloads,
    )
    return release_preflight(
        project_root=root,
        requested_version="1.0.0rc1",
        release_tag="v1.0.0-rc.1",
        source_commit=commit,
        bundle_root=destination.resolve(),
    )


def _with_source(manifest: ReleaseManifest, source: ReleaseSourceIdentity) -> ReleaseManifest:
    return ReleaseManifest(
        source=source,
        dependency_lock_ids=manifest.dependency_lock_ids,
        build_lock_ids=manifest.build_lock_ids,
        configuration_ids=manifest.configuration_ids,
        schema_ids=manifest.schema_ids,
        template_ids=manifest.template_ids,
        fixture_ids=manifest.fixture_ids,
        code_source_ids=manifest.code_source_ids,
        components=manifest.components,
        audit=manifest.audit,
        limitations=manifest.limitations,
    )


def test_clean_checkout_fixture_preflight_is_deterministic_ineligible_and_read_only(
    tmp_path: Path,
) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    before = (
        _git(root, "rev-parse", "HEAD"),
        _git(root, "tag", "--list"),
        _git(root, "status", "--porcelain=v1", "--untracked-files=all"),
    )
    first = release_preflight(
        project_root=root,
        requested_version="1.0.0rc1",
        release_tag="v1.0.0-rc.1",
        source_commit=commit,
        bundle_root=None,
    )
    second = release_preflight(
        project_root=root,
        requested_version="1.0.0rc1",
        release_tag="v1.0.0-rc.1",
        source_commit=commit,
        bundle_root=None,
    )
    after = (
        _git(root, "rev-parse", "HEAD"),
        _git(root, "tag", "--list"),
        _git(root, "status", "--porcelain=v1", "--untracked-files=all"),
    )
    assert not first.release_eligible and not first.local_ready
    assert set(first.blockers) == _GATE_BLOCKERS
    assert not first.publication_complete
    assert first.evidence is None
    assert first.canonical_bytes() == second.canonical_bytes()
    assert before == after


def test_preflight_independently_validates_and_cross_binds_bundle_evidence(
    tmp_path: Path,
) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    manifest, payloads, index, _, _ = _candidate_with_readiness(commit)
    staging = tmp_path / "staging"
    output = tmp_path / "output"
    staging.mkdir()
    output.mkdir()
    destination = output / "v1.0.0-rc.1"
    assembled = assemble_release_bundle(
        source_checkout=root,
        staging_parent=staging,
        destination=destination,
        manifest=manifest,
        payloads=payloads,
    )
    result = release_preflight(
        project_root=root,
        requested_version="1.0.0rc1",
        release_tag="v1.0.0-rc.1",
        source_commit=commit,
        bundle_root=destination.resolve(),
    )
    assert result.bundle_id == assembled.bundle_id
    assert type(result.evidence) is BoundReleaseReadinessEvidence
    assert result.evidence.index == index
    assert result.evidence.candidate_binding.bundle_id == assembled.bundle_id
    assert {
        gate for gate in ReleaseReadinessGate if not result.evidence.record(gate).semantic_pass
    } == set(ReleaseReadinessGate)
    assert set(result.blockers) == _GATE_BLOCKERS
    assert ReleaseReadinessBlocker.BUNDLE_MANIFEST_INELIGIBLE not in result.blockers
    assert ReleaseReadinessBlocker.BUNDLE_SOURCE_MISMATCH not in result.blockers


def test_semantically_valid_synthetic_fixture_never_authorizes_release_or_publication(
    tmp_path: Path,
) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    staging = tmp_path / "staging"
    output = tmp_path / "output"
    staging.mkdir()
    output.mkdir()
    candidate_manifest, candidate_payloads, _, _, _ = _candidate_with_readiness(
        commit,
    )
    candidate_root = output / "synthetic-candidate"
    assemble_release_bundle(
        source_checkout=root,
        staging_parent=staging,
        destination=candidate_root,
        manifest=candidate_manifest,
        payloads=candidate_payloads,
    )
    candidate = release_preflight(
        project_root=root,
        requested_version="1.0.0rc1",
        release_tag="v1.0.0-rc.1",
        source_commit=commit,
        bundle_root=candidate_root.resolve(),
    )
    assert not candidate.release_eligible
    assert not candidate.publication_complete
    assert set(candidate.blockers) == _GATE_BLOCKERS
    assert candidate.evidence is not None
    assert {
        gate for gate in ReleaseReadinessGate if not candidate.evidence.record(gate).semantic_pass
    } == set(ReleaseReadinessGate)
    assert not any(candidate.evidence.record(gate).eligible for gate in ReleaseReadinessGate)


def test_preflight_rejects_unbound_gate_digest_even_after_bundle_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    manifest, payloads, evidence, _, _ = _candidate_with_readiness(commit)
    staging = tmp_path / "staging"
    output = tmp_path / "output"
    staging.mkdir()
    output.mkdir()
    destination = output / "v1.0.0-rc.1"
    assemble_release_bundle(
        source_checkout=root,
        staging_parent=staging,
        destination=destination,
        manifest=manifest,
        payloads=payloads,
    )
    first = evidence.records[0]
    tampered_first = RetainedGateEvidence(
        gate=first.gate,
        artifact_reference=first.artifact_reference,
        artifact_digest="sha256-" + "f" * 64,
        artifact_id=first.artifact_id,
        authority_reference=first.authority_reference,
        authority_digest=first.authority_digest,
    )
    tampered = ReleaseReadinessEvidence((tampered_first, *evidence.records[1:]))
    monkeypatch.setattr(bundle_module, "parse_release_readiness_evidence", lambda _: tampered)
    with pytest.raises(ReleaseBundleError, match="RELEASE_PREFLIGHT_EVIDENCE_DIGEST_MISMATCH"):
        release_preflight(
            project_root=root,
            requested_version="1.0.0rc1",
            release_tag="v1.0.0-rc.1",
            source_commit=commit,
            bundle_root=destination.resolve(),
        )


def test_preflight_reports_bundle_source_mismatch_and_manifest_ineligibility(
    tmp_path: Path,
) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    staging = tmp_path / "staging"
    output = tmp_path / "output"
    staging.mkdir()
    output.mkdir()

    mismatch_manifest, mismatch_payloads, _, _, _ = _candidate_with_readiness("1" * 40)
    mismatch_root = output / "mismatch"
    assemble_release_bundle(
        source_checkout=root,
        staging_parent=staging,
        destination=mismatch_root,
        manifest=mismatch_manifest,
        payloads=mismatch_payloads,
    )
    mismatch = release_preflight(
        project_root=root,
        requested_version="1.0.0rc1",
        release_tag="v1.0.0-rc.1",
        source_commit=commit,
        bundle_root=mismatch_root.resolve(),
    )
    assert ReleaseReadinessBlocker.BUNDLE_SOURCE_MISMATCH in mismatch.blockers

    manifest, payloads, _, _, _ = _candidate_with_readiness(commit)
    ineligible_manifest = _with_source(
        manifest,
        ReleaseSourceIdentity(
            python_version="1.0.0rc1",
            release_tag="v1.0.0-rc.1",
            source_commit=commit,
            code_source_id=manifest.source.code_source_id,
            source_commit_exists=True,
            tag_exists=True,
            tag_resolves_to_source=True,
            fresh_checkout_clean=False,
        ),
    )
    ineligible_root = output / "ineligible"
    assemble_release_bundle(
        source_checkout=root,
        staging_parent=staging,
        destination=ineligible_root,
        manifest=ineligible_manifest,
        payloads=payloads,
    )
    ineligible = release_preflight(
        project_root=root,
        requested_version="1.0.0rc1",
        release_tag="v1.0.0-rc.1",
        source_commit=commit,
        bundle_root=ineligible_root.resolve(),
    )
    assert ReleaseReadinessBlocker.BUNDLE_MANIFEST_INELIGIBLE in ineligible.blockers


@pytest.mark.parametrize("gate", tuple(ReleaseReadinessGate))
def test_every_gate_derives_failure_from_its_closed_observations(
    tmp_path: Path,
    gate: ReleaseReadinessGate,
) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    manifest, payloads, _, _, _ = _candidate_with_readiness(commit, failed_gate=gate)
    staging = tmp_path / "staging"
    output = tmp_path / "output"
    staging.mkdir()
    output.mkdir()
    destination = output / "failed-gate"
    assemble_release_bundle(
        source_checkout=root,
        staging_parent=staging,
        destination=destination,
        manifest=manifest,
        payloads=payloads,
    )
    preflight = release_preflight(
        project_root=root,
        requested_version="1.0.0rc1",
        release_tag="v1.0.0-rc.1",
        source_commit=commit,
        bundle_root=destination.resolve(),
    )
    assert preflight.evidence is not None
    assert not preflight.evidence.record(gate).semantic_pass


def test_arbitrary_pass_json_and_origin_flip_do_not_become_evidence() -> None:
    with pytest.raises(ReleaseBundleError, match="RELEASE_GATE_ARTIFACT_INVALID"):
        parse_release_gate_artifact(canonical_json_bytes({"passed": True}))
    with pytest.raises(ReleaseBundleError, match="RELEASE_GATE_CHECK_INVALID"):
        parse_release_gate_check_evidence(
            canonical_json_bytes({"recommendation": "PASS", "synthetic": True})
        )

    _, _, index, artifacts, _ = _candidate_with_readiness("1" * 40)
    artifact_payload = artifacts[ReleaseReadinessGate.LOCK].canonical_payload()
    artifact_payload["origin"] = GateEvidenceOrigin.RETAINED_EXECUTED_EVIDENCE.value
    with pytest.raises(ReleaseBundleError, match="IDENTITY_INVALID"):
        parse_release_gate_artifact(canonical_json_bytes(artifact_payload))

    index_payload = index.canonical_payload()
    index_payload["records"][0]["origin"] = "RETAINED_EXECUTED_EVIDENCE"  # type: ignore[index]
    with pytest.raises(ReleaseBundleError, match="RELEASE_MANIFEST_SCHEMA_INVALID"):
        parse_release_readiness_evidence(canonical_json_bytes(index_payload))


def test_passing_full_suite_result_cannot_bind_opaque_failed_support(
    tmp_path: Path,
) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    opaque_path = "quality-gates/opaque-full-suite-output.log"
    opaque_content = b"failed/no tests ran"
    manifest, payloads, _, _, _ = _candidate_with_readiness(
        commit,
        retained_artifact_gates={ReleaseReadinessGate.COMPONENTS},
        extra_contents={opaque_path: opaque_content},
        check_subject_overrides={"FULL_SUITE": (opaque_path,)},
    )
    result = _materialize_preflight(
        tmp_path,
        root=root,
        commit=commit,
        manifest=manifest,
        payloads=payloads,
        name="opaque-full-suite",
    )
    assert result.evidence is not None
    components = result.evidence.record(ReleaseReadinessGate.COMPONENTS)
    full_suite = next(item for item in components.checks if item.check_code == "FULL_SUITE")
    assert full_suite.facts["failed_count"] == 0
    assert full_suite.subjects == (
        BundleChecksum(relative_path=opaque_path, content_digest=_digest(opaque_content)),
    )
    assert not components.semantic_pass
    assert not components.eligible


def test_recomputed_retained_fact_only_claims_never_become_semantic_truth(
    tmp_path: Path,
) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    affected = {
        ReleaseReadinessGate.COMPONENTS,
        ReleaseReadinessGate.INDEPENDENT_AUDIT,
        ReleaseReadinessGate.LIMITATIONS,
    }
    manifest, payloads, _, _, _ = _candidate_with_readiness(
        commit,
        retained_artifact_gates=affected,
    )
    result = _materialize_preflight(
        tmp_path,
        root=root,
        commit=commit,
        manifest=manifest,
        payloads=payloads,
        name="recomputed-fact-only-claims",
    )
    assert result.evidence is not None
    for gate, codes in {
        ReleaseReadinessGate.COMPONENTS: {
            "MILESTONE_ITEMS_COMPLETE",
            "FULL_SUITE",
            "FRONTEND",
        },
        ReleaseReadinessGate.INDEPENDENT_AUDIT: {"AUDIT_PACKAGE", "AUDIT_REPORT"},
        ReleaseReadinessGate.LIMITATIONS: {"LIMITATION_REVIEW"},
    }.items():
        bound = result.evidence.record(gate)
        assert bound.artifact.origin is GateEvidenceOrigin.RETAINED_EXECUTED_EVIDENCE
        assert all(not check.subjects for check in bound.checks if check.check_code in codes)
        assert not bound.semantic_pass
        assert not bound.eligible


def test_audit_and_limitation_gates_parse_exact_retained_owner_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from equity_risk_engine.release import performance as performance_module
    from equity_risk_engine.release import reference as reference_module

    root, commit = _clean_release_checkout(tmp_path)
    base, _ = _candidate()
    strict = _strict_audit_subject_contents(
        source_commit=commit,
        limitation_id=base.limitations[0].limitation_id,
    )
    input_paths = tuple(_AUDIT_INPUT_PATHS.values())
    package_subjects = (RETAINED_AUDIT_PACKAGE_PATH, *input_paths)
    report_subjects = (
        MILESTONE_AUDIT_REPORT_PATH,
        RETAINED_AUDIT_PACKAGE_PATH,
        *input_paths,
    )
    monkeypatch.setattr(
        performance_module,
        "parse_performance_campaign",
        lambda _: object(),
    )
    monkeypatch.setattr(
        reference_module,
        "parse_release_reference_archive",
        lambda _: object(),
        raising=False,
    )
    manifest, payloads, _, _, _ = _candidate_with_readiness(
        commit,
        retained_artifact_gates={
            ReleaseReadinessGate.INDEPENDENT_AUDIT,
            ReleaseReadinessGate.LIMITATIONS,
        },
        extra_contents=strict,
        check_subject_overrides={
            "AUDIT_PACKAGE": package_subjects,
            "AUDIT_REPORT": report_subjects,
            "LIMITATION_REVIEW": (RISK_LIMITATIONS_REVIEW_PATH,),
        },
    )
    result = _materialize_preflight(
        tmp_path,
        root=root,
        commit=commit,
        manifest=manifest,
        payloads=payloads,
        name="strict-audit-and-limitations",
    )
    assert result.evidence is not None
    audit = result.evidence.record(ReleaseReadinessGate.INDEPENDENT_AUDIT)
    limitations = result.evidence.record(ReleaseReadinessGate.LIMITATIONS)
    # D166 keeps structurally parsed audit bytes ineligible until the prior readiness
    # graph and auditor authority are independently verifiable.
    assert not audit.semantic_pass
    assert not audit.eligible
    assert limitations.semantic_pass and limitations.eligible
    assert manifest.audit.report_path == MILESTONE_AUDIT_REPORT_PATH
    assert manifest.audit.report_digest == _digest(strict[MILESTONE_AUDIT_REPORT_PATH])


def test_arbitrary_pass_report_cannot_replace_the_owner_audit_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from equity_risk_engine.release import performance as performance_module
    from equity_risk_engine.release import reference as reference_module

    root, commit = _clean_release_checkout(tmp_path)
    base, _ = _candidate()
    strict = _strict_audit_subject_contents(
        source_commit=commit,
        limitation_id=base.limitations[0].limitation_id,
    )
    strict[MILESTONE_AUDIT_REPORT_PATH] = canonical_json_bytes(
        {"recommendation": "PASS", "synthetic": True}
    )
    input_paths = tuple(_AUDIT_INPUT_PATHS.values())
    monkeypatch.setattr(performance_module, "parse_performance_campaign", lambda _: object())
    monkeypatch.setattr(
        reference_module,
        "parse_release_reference_archive",
        lambda _: object(),
        raising=False,
    )
    manifest, payloads, _, _, _ = _candidate_with_readiness(
        commit,
        retained_artifact_gates={ReleaseReadinessGate.INDEPENDENT_AUDIT},
        extra_contents=strict,
        check_subject_overrides={
            "AUDIT_PACKAGE": (RETAINED_AUDIT_PACKAGE_PATH, *input_paths),
            "AUDIT_REPORT": (
                MILESTONE_AUDIT_REPORT_PATH,
                RETAINED_AUDIT_PACKAGE_PATH,
                *input_paths,
            ),
        },
    )
    result = _materialize_preflight(
        tmp_path,
        root=root,
        commit=commit,
        manifest=manifest,
        payloads=payloads,
        name="arbitrary-owner-audit-report",
    )
    assert result.evidence is not None
    audit = result.evidence.record(ReleaseReadinessGate.INDEPENDENT_AUDIT)
    assert not audit.semantic_pass
    assert not audit.eligible


def test_full_suite_check_requires_exact_collection_but_stays_false_without_authority(
    tmp_path: Path,
) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    junit_path = "quality-gates/full-suite.junit.xml"
    collection_path = "quality-gates/full-suite-collection.v1.json"
    envelope_path = "quality-gates/full-suite-machine.v1.json"
    node_ids = ("unit::one", "unit::two", "unit::platform")
    junit = (
        b'<testsuites tests="3" failures="0" errors="0" skipped="1">'
        b'<testsuite name="pytest" tests="3" failures="0" errors="0" skipped="1">'
        b'<testcase classname="unit" name="one"/>'
        b'<testcase classname="unit" name="two"/>'
        b'<testcase classname="unit" name="platform"><skipped message="qualified CI"/>'
        b"</testcase>"
        b"</testsuite></testsuites>"
    )

    def collection(*, nodes: tuple[str, ...], source_commit: str = commit) -> bytes:
        return _identified_content(
            {
                "collection_command_id": "PYTEST_EXACT_PROJECT_COLLECTION_V1",
                "contract_id": "FULL_SUITE_COLLECTION_EVIDENCE_V1",
                "node_ids": list(nodes),
                "source_commit": source_commit,
                "test_source_inventory_digest": SHA_A,
            },
            identity_field="collection_id",
        )

    collection_content = collection(nodes=node_ids)
    envelope = canonical_json_bytes(
        {
            "collection_digest": _digest(collection_content),
            "command_id": "PYTEST_FULL_PROJECT_SUITE_V1",
            "contract_id": "FULL_SUITE_MACHINE_EVIDENCE_V1",
            "exit_code": 0,
            "junit_digest": _digest(junit),
            "source_commit": commit,
            "test_source_inventory_digest": SHA_A,
        }
    )
    manifest, payloads, _, _, _ = _candidate_with_readiness(
        commit,
        retained_artifact_gates={ReleaseReadinessGate.COMPONENTS},
        extra_contents={
            collection_path: collection_content,
            junit_path: junit,
            envelope_path: envelope,
        },
        check_subject_overrides={"FULL_SUITE": (collection_path, junit_path, envelope_path)},
        check_fact_overrides={
            "FULL_SUITE": {
                "collected_count": 3,
                "passed_count": 2,
                "skipped_count": 1,
            }
        },
    )
    result = _materialize_preflight(
        tmp_path,
        root=root,
        commit=commit,
        manifest=manifest,
        payloads=payloads,
        name="machine-full-suite",
    )
    assert result.evidence is not None
    assert result.candidate_binding is not None
    components = result.evidence.record(ReleaseReadinessGate.COMPONENTS)
    index = next(
        index for index, item in enumerate(components.checks) if item.check_code == "FULL_SUITE"
    )
    check = components.checks[index]
    supports = components.supports[index]
    assert bundle_module._junit_summary(junit)[-1] == node_ids
    assert bundle_module._full_suite_collection(
        collection_content,
        binding=result.candidate_binding,
    ) == (node_ids, SHA_A)
    assert not bundle_module._check_semantic_pass(
        check,
        supports=supports,
        binding=result.candidate_binding,
        manifest=manifest,
    )

    contradictory = ReleaseGateCheckEvidence(
        check_code="FULL_SUITE",
        subjects=check.subjects,
        facts=check.facts | {"passed_count": 3, "skipped_count": 0},
    )
    assert not bundle_module._check_semantic_pass(
        contradictory,
        supports=supports,
        binding=result.candidate_binding,
        manifest=manifest,
    )

    subset_junit = junit.replace(
        b'<testcase classname="unit" name="two"/>',
        b"",
    ).replace(b'tests="3"', b'tests="2"')
    subset_envelope = canonical_json_bytes(
        {
            **json.loads(envelope),
            "junit_digest": _digest(subset_junit),
        }
    )
    assert not bundle_module._full_suite_semantic_pass(
        check,
        supports=(
            BundlePayload(relative_path=collection_path, content=collection_content),
            BundlePayload(relative_path=junit_path, content=subset_junit),
            BundlePayload(relative_path=envelope_path, content=subset_envelope),
        ),
        binding=result.candidate_binding,
    )

    altered_collection = collection(nodes=("unit::one", "unit::two", "unit::changed"))
    altered_envelope = canonical_json_bytes(
        {
            **json.loads(envelope),
            "collection_digest": _digest(altered_collection),
        }
    )
    assert not bundle_module._full_suite_semantic_pass(
        check,
        supports=(
            BundlePayload(relative_path=collection_path, content=altered_collection),
            BundlePayload(relative_path=junit_path, content=junit),
            BundlePayload(relative_path=envelope_path, content=altered_envelope),
        ),
        binding=result.candidate_binding,
    )

    duplicate_junit = junit.replace(
        b'<testcase classname="unit" name="two"/>',
        b'<testcase classname="unit" name="one"/>',
    )
    with pytest.raises(ReleaseBundleError, match="RELEASE_FULL_SUITE_INVALID"):
        bundle_module._junit_summary(duplicate_junit)

    wrong_source_collection = collection(nodes=node_ids, source_commit="f" * 40)
    with pytest.raises(ReleaseBundleError, match="RELEASE_FULL_SUITE_INVALID"):
        bundle_module._full_suite_collection(
            wrong_source_collection,
            binding=result.candidate_binding,
        )


def test_matrix_pass_assertions_cannot_qualify_from_failed_opaque_output(
    tmp_path: Path,
) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    code = bundle_module.SUPPORTED_RELEASE_MATRIX_CELLS[0]
    opaque_path = "quality-gates/matrix-failed-output.log"
    opaque_content = b"failed/no tests ran"
    manifest, payloads, _, _, _ = _candidate_with_readiness(
        commit,
        retained_artifact_gates={ReleaseReadinessGate.SUPPORTED_MATRIX},
        extra_contents={opaque_path: opaque_content},
        check_subject_overrides={code: (opaque_path,)},
        check_fact_overrides={code: {"installed_wheel_digest": _digest(opaque_content)}},
    )
    result = _materialize_preflight(
        tmp_path,
        root=root,
        commit=commit,
        manifest=manifest,
        payloads=payloads,
        name="opaque-matrix",
    )
    assert result.evidence is not None
    matrix = result.evidence.record(ReleaseReadinessGate.SUPPORTED_MATRIX)
    asserted = next(item for item in matrix.checks if item.check_code == code)
    assert asserted.facts["quality_exit_code"] == 0
    assert not matrix.semantic_pass
    assert not matrix.eligible


def test_two_build_claim_cannot_qualify_from_only_one_distribution_pair(
    tmp_path: Path,
) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    manifest, payloads, _, _, _ = _candidate_with_readiness(
        commit,
        retained_artifact_gates={ReleaseReadinessGate.DISTRIBUTION},
        check_subject_overrides={"BUILD_PAIR_BYTE_REPRODUCIBLE": (_WHEEL_PATH, _SDIST_PATH)},
    )
    result = _materialize_preflight(
        tmp_path,
        root=root,
        commit=commit,
        manifest=manifest,
        payloads=payloads,
        name="single-build-pair",
    )
    assert result.evidence is not None
    distribution = result.evidence.record(ReleaseReadinessGate.DISTRIBUTION)
    build_pair = next(
        item for item in distribution.checks if item.check_code == "BUILD_PAIR_BYTE_REPRODUCIBLE"
    )
    assert build_pair.facts["build_count"] == 2
    assert len(build_pair.subjects) == 2
    assert not distribution.semantic_pass
    assert not distribution.eligible


@pytest.mark.parametrize(
    ("path", "content", "check_code"),
    (
        (_WHEEL_PATH, _wheel_bytes(name="unrelated-project"), "WHEEL_PRESENT"),
        (_WHEEL_PATH, _wheel_bytes(version="1.0.0rc2"), "WHEEL_PRESENT"),
        (_SDIST_PATH, _sdist_bytes(name="unrelated-project"), "SDIST_PRESENT"),
        (_SDIST_PATH, _sdist_bytes(version="1.0.0rc2"), "SDIST_PRESENT"),
    ),
    ids=("wheel-name", "wheel-version", "sdist-name", "sdist-version"),
)
def test_valid_unrelated_or_wrong_version_archive_cannot_satisfy_candidate(
    tmp_path: Path,
    path: str,
    content: bytes,
    check_code: str,
) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    manifest, payloads, _, _, _ = _candidate_with_readiness(
        commit,
        retained_artifact_gates={ReleaseReadinessGate.DISTRIBUTION},
        extra_contents={path: content},
    )
    result = _materialize_preflight(
        tmp_path,
        root=root,
        commit=commit,
        manifest=manifest,
        payloads=payloads,
        name=f"wrong-archive-{check_code.casefold()}",
    )
    assert result.evidence is not None
    distribution = result.evidence.record(ReleaseReadinessGate.DISTRIBUTION)
    asserted = next(item for item in distribution.checks if item.check_code == check_code)
    assert asserted.facts["content_digest"] == _digest(content)
    assert not distribution.semantic_pass
    assert not distribution.eligible


def test_arbitrary_pass_audit_gate_wrapper_is_rejected(
    tmp_path: Path,
) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    arbitrary = canonical_json_bytes({"recommendation": "PASS", "synthetic": True})
    manifest, payloads, _, _, _ = _candidate_with_readiness(
        commit,
        check_content_overrides={"AUDIT_REPORT": arbitrary},
    )
    assert manifest.audit.report_path == MILESTONE_AUDIT_REPORT_PATH
    assert manifest.audit.report_digest == _digest(arbitrary)
    with pytest.raises(ReleaseBundleError, match="RELEASE_GATE_CHECK_INVALID"):
        _materialize_preflight(
            tmp_path,
            root=root,
            commit=commit,
            manifest=manifest,
            payloads=payloads,
            name="arbitrary-audit-report",
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("source_commit", "2" * 40),
        ("code_source_id", "other-code-source"),
        ("dependency_lock_ids", ("other-dependency-lock",)),
        ("build_lock_ids", ("other-build-lock",)),
        ("configuration_ids", ("other-configuration",)),
        ("fixture_ids", ("other-fixture",)),
        ("command", "other command"),
        ("execution_environment_id", "other-environment"),
    ],
)
def test_preflight_rejects_every_gate_lineage_mismatch(
    tmp_path: Path, field: str, value: object
) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    manifest, payloads, _, _, _ = _candidate_with_readiness(
        commit,
        artifact_overrides={ReleaseReadinessGate.LOCK: {field: value}},
    )
    staging = tmp_path / "staging"
    output = tmp_path / "output"
    staging.mkdir()
    output.mkdir()
    destination = output / "lineage"
    assemble_release_bundle(
        source_checkout=root,
        staging_parent=staging,
        destination=destination,
        manifest=manifest,
        payloads=payloads,
    )
    with pytest.raises(ReleaseBundleError, match="RELEASE_GATE_LINEAGE_MISMATCH"):
        release_preflight(
            project_root=root,
            requested_version="1.0.0rc1",
            release_tag="v1.0.0-rc.1",
            source_commit=commit,
            bundle_root=destination.resolve(),
        )


def test_authority_must_be_exact_resolved_external_and_candidate_scoped(
    tmp_path: Path,
) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    manifest, payloads, _, _, _ = _candidate_with_readiness(
        commit,
        retained_artifact_gates={ReleaseReadinessGate.PROVIDER},
        external_authority_gates={ReleaseReadinessGate.PROVIDER},
        authority_decisions={ReleaseReadinessGate.PROVIDER: GateAuthorityDecision.UNRESOLVED},
    )
    staging = tmp_path / "staging"
    output = tmp_path / "output"
    staging.mkdir()
    output.mkdir()
    destination = output / "unresolved-authority"
    assemble_release_bundle(
        source_checkout=root,
        staging_parent=staging,
        destination=destination,
        manifest=manifest,
        payloads=payloads,
    )
    result = release_preflight(
        project_root=root,
        requested_version="1.0.0rc1",
        release_tag="v1.0.0-rc.1",
        source_commit=commit,
        bundle_root=destination.resolve(),
    )
    assert ReleaseReadinessBlocker.PROVIDER_EVIDENCE_MISSING in result.blockers


def test_approved_external_authority_enum_cannot_authorize_provider_use(
    tmp_path: Path,
) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    manifest, payloads, _, _, _ = _candidate_with_readiness(
        commit,
        retained_artifact_gates={ReleaseReadinessGate.PROVIDER},
        external_authority_gates={ReleaseReadinessGate.PROVIDER},
        authority_decisions={ReleaseReadinessGate.PROVIDER: GateAuthorityDecision.APPROVED},
    )
    result = _materialize_preflight(
        tmp_path,
        root=root,
        commit=commit,
        manifest=manifest,
        payloads=payloads,
        name="approved-provider-authority",
    )
    assert result.evidence is not None
    provider = result.evidence.record(ReleaseReadinessGate.PROVIDER)
    assert not provider.semantic_pass
    assert provider.authority is not None
    assert provider.authority.decision is GateAuthorityDecision.APPROVED
    assert provider.authority.origin is GateAuthorityOrigin.AUTHORIZED_EXTERNAL_RECORD
    assert not provider.authority.eligible
    assert not provider.eligible
    assert ReleaseReadinessBlocker.PROVIDER_EVIDENCE_MISSING in result.blockers


def test_fabricated_authority_digest_fails_bundle_cross_check(tmp_path: Path) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    manifest, payloads, index, _, _ = _candidate_with_readiness(commit)
    provider = index.record(ReleaseReadinessGate.PROVIDER)
    forged = RetainedGateEvidence(
        gate=provider.gate,
        artifact_reference=provider.artifact_reference,
        artifact_digest=provider.artifact_digest,
        artifact_id=provider.artifact_id,
        authority_reference=provider.authority_reference,
        authority_digest="sha256-" + "f" * 64,
    )
    records = list(index.records)
    records[tuple(ReleaseReadinessGate).index(ReleaseReadinessGate.PROVIDER)] = forged
    forged_index = ReleaseReadinessEvidence(tuple(records))
    contents = {item.relative_path: item.content for item in payloads}
    contents[RELEASE_READINESS_EVIDENCE_PATH] = forged_index.canonical_bytes()
    forged_manifest = _rebuild_manifest(manifest, contents, commit)
    staging = tmp_path / "staging"
    output = tmp_path / "output"
    staging.mkdir()
    output.mkdir()
    destination = output / "forged-authority"
    assemble_release_bundle(
        source_checkout=root,
        staging_parent=staging,
        destination=destination,
        manifest=forged_manifest,
        payloads=tuple(BundlePayload(path, content) for path, content in sorted(contents.items())),
    )
    with pytest.raises(ReleaseBundleError, match="EVIDENCE_DIGEST_MISMATCH"):
        release_preflight(
            project_root=root,
            requested_version="1.0.0rc1",
            release_tag="v1.0.0-rc.1",
            source_commit=commit,
            bundle_root=destination.resolve(),
        )


def test_cross_bundle_gate_replay_is_rejected_by_candidate_scope(tmp_path: Path) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    _, first_payloads, _, _, _ = _candidate_with_readiness(commit, variant=b"a")
    controls = {
        item.relative_path: item.content
        for item in first_payloads
        if item.relative_path in bundle_module._CONTROL_PATHS
    }
    manifest, payloads, _, _, _ = _candidate_with_readiness(
        commit,
        variant=b"b",
        replay_controls=controls,
    )
    staging = tmp_path / "staging"
    output = tmp_path / "output"
    staging.mkdir()
    output.mkdir()
    destination = output / "replay"
    assemble_release_bundle(
        source_checkout=root,
        staging_parent=staging,
        destination=destination,
        manifest=manifest,
        payloads=payloads,
    )
    with pytest.raises(ReleaseBundleError, match="RELEASE_GATE_LINEAGE_MISMATCH"):
        release_preflight(
            project_root=root,
            requested_version="1.0.0rc1",
            release_tag="v1.0.0-rc.1",
            source_commit=commit,
            bundle_root=destination.resolve(),
        )


def test_readiness_evidence_requires_exact_inventory_authorities_and_canonical_ids() -> None:
    _, _, evidence, _, _ = _candidate_with_readiness("1" * 40)
    assert parse_release_readiness_evidence(evidence.canonical_bytes()) == evidence
    with pytest.raises(ReleaseBundleError, match="RELEASE_PREFLIGHT_EVIDENCE_INCOMPLETE"):
        ReleaseReadinessEvidence(evidence.records[:-1])
    with pytest.raises(ReleaseBundleError, match="RELEASE_PREFLIGHT_AUTHORITY_INVALID"):
        RetainedGateEvidence(
            gate=ReleaseReadinessGate.PROVIDER,
            artifact_reference=bundle_module._GATE_ARTIFACT_PATH[ReleaseReadinessGate.PROVIDER],
            artifact_digest="sha256-" + "b" * 64,
            artifact_id="sha256-" + "c" * 64,
            authority_reference=None,
            authority_digest=None,
        )
    tampered = json.loads(evidence.canonical_bytes())
    tampered["records"][0]["gate_evidence_id"] = "sha256-" + "f" * 64
    with pytest.raises(ReleaseBundleError, match="IDENTITY_MISMATCH"):
        parse_release_readiness_evidence(canonical_json_bytes(tampered))


def test_preflight_reports_version_tag_commit_and_clean_tree_truthfully(tmp_path: Path) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    (root / "untracked.txt").write_text("dirty", encoding="utf-8")
    dirty = release_preflight(
        project_root=root,
        requested_version="1.0.0rc1",
        release_tag="v1.0.0-rc.1",
        source_commit=commit,
        bundle_root=None,
    )
    assert ReleaseReadinessBlocker.WORKTREE_DIRTY in dirty.blockers
    assert set(dirty.blockers) > _GATE_BLOCKERS

    (root / "untracked.txt").unlink()
    with pytest.raises(ReleaseBundleError, match="RELEASE_PREFLIGHT_REQUEST_INVALID"):
        release_preflight(
            project_root=root,
            requested_version="1.0.0rc1",
            release_tag="v1.0.0-rc.2",
            source_commit=commit,
            bundle_root=None,
        )

    _git(root, "tag", "-d", "v1.0.0-rc.1")
    no_tag = release_preflight(
        project_root=root,
        requested_version="1.0.0rc1",
        release_tag="v1.0.0-rc.1",
        source_commit=commit,
        bundle_root=None,
    )
    assert ReleaseReadinessBlocker.EXACT_TAG_MISSING in no_tag.blockers
    assert ReleaseReadinessBlocker.TAG_RESOLUTION_MISMATCH in no_tag.blockers

    missing_commit = release_preflight(
        project_root=root,
        requested_version="1.0.0rc1",
        release_tag="v1.0.0-rc.1",
        source_commit="f" * 40,
        bundle_root=None,
    )
    assert ReleaseReadinessBlocker.SOURCE_COMMIT_MISSING in missing_commit.blockers
    assert ReleaseReadinessBlocker.CHECKOUT_COMMIT_MISMATCH in missing_commit.blockers


def test_cli_emits_canonical_preflight_and_does_not_mutate_git(tmp_path: Path) -> None:
    root, commit = _clean_release_checkout(tmp_path)
    manifest, payloads, _, _, _ = _candidate_with_readiness(commit)
    staging = tmp_path / "cli-staging"
    output = tmp_path / "cli-output"
    staging.mkdir()
    output.mkdir()
    destination = output / "v1.0.0-rc.1"
    assemble_release_bundle(
        source_checkout=root,
        staging_parent=staging,
        destination=destination,
        manifest=manifest,
        payloads=payloads,
    )
    before = (
        _git(root, "rev-parse", "HEAD"),
        _git(root, "tag", "--list"),
        _git(root, "status", "--porcelain"),
    )
    command = [
        sys.executable,
        "-m",
        "equity_risk_engine.release.bundle",
        "preflight",
        "--project-root",
        os.fspath(root),
        "--requested-version",
        "1.0.0rc1",
        "--release-tag",
        "v1.0.0-rc.1",
        "--source-commit",
        commit,
        "--bundle-root",
        os.fspath(destination),
    ]
    executed = subprocess.run(command, check=True, capture_output=True)
    decoded = json.loads(executed.stdout)
    assert canonical_json_bytes(decoded) + b"\n" == executed.stdout
    assert decoded["release_eligible"] is False
    assert decoded["publication_complete"] is False
    after = (
        _git(root, "rev-parse", "HEAD"),
        _git(root, "tag", "--list"),
        _git(root, "status", "--porcelain"),
    )
    assert before == after

    manufactured = subprocess.run(
        [*command, "--lock-evidence-passed"],
        check=False,
        capture_output=True,
    )
    assert manufactured.returncode == 2
