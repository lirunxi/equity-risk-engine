"""Focused M7-003 retained provider/security/accessibility evidence tests."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from equity_risk_engine.release.contracts import EvidenceClassification, EvidenceStatus
from equity_risk_engine.release.security import (
    ALLOWED_ACQUISITION_ENDPOINT_IDS,
    PROVIDER_SECURITY_CONTRACT_ID,
    REQUIRED_BROWSER_CONTROLS,
    REQUIRED_BROWSER_ENGINES,
    REQUIRED_LOOPBACK_CONTROLS,
    REQUIRED_NETWORK_PHASES,
    REQUIRED_PROVIDER_CONTROLS,
    REQUIRED_REDACTION_SURFACES,
    BrowserEngine,
    BrowserEngineEvidence,
    CandidateInventoryFile,
    CredentialCustodyEvidence,
    EvidenceExecution,
    InventoryKind,
    InventoryScrubEvidence,
    LoopbackControlEvidence,
    NetworkDisposition,
    NetworkPhase,
    NetworkPhaseEvidence,
    ProviderControl,
    ProviderControlEvidence,
    ProviderEvidenceSource,
    RetainedEvidenceReference,
    SealedCellReconciliationEvidence,
    SecurityQualificationError,
    SecurityQualificationEvidence,
    scrub_candidate_inventory,
)

SHA_A = "sha256-" + "a" * 64
SHA_B = "sha256-" + "b" * 64
SHA_C = "sha256-" + "c" * 64
SHA_D = "sha256-" + "d" * 64
PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _reference(
    subject_id: str,
    *,
    status: EvidenceStatus = EvidenceStatus.PASSED,
    execution: EvidenceExecution = EvidenceExecution.EXECUTED,
    retained: bool = True,
    result_digest: str = SHA_A,
) -> RetainedEvidenceReference:
    return RetainedEvidenceReference(
        subject_id=subject_id,
        evidence_reference=f"provider-and-licensing/{subject_id.casefold().replace(':', '-')}.json",
        result_digest=result_digest,
        code_source_id="release-source-v1",
        dependency_lock_id="uv-lock-v1",
        configuration_id="release-security-config-v1",
        fixture_id="synthetic-security-fixture-v1",
        execution_environment_id="cpython-3.13-macos-arm64",
        command_id="m7-003-focused-security-v1",
        status=status,
        execution=execution,
        duration_seconds=1.25,
        retained=retained,
    )


def _provider_evidence() -> tuple[ProviderControlEvidence, ...]:
    return tuple(
        ProviderControlEvidence(
            control=control,
            provider_ids=(
                ("TIINGO_EOD_V1",)
                if control
                in {
                    ProviderControl.FRESHNESS_CUTOFF,
                    ProviderControl.CORRECTION_LINEAGE,
                    ProviderControl.STALE_CACHE_ATTACKS,
                }
                else ("OPENFIGI_V3", "TIINGO_EOD_V1")
            ),
            source=ProviderEvidenceSource.SYNTHETIC_CONTRACT,
            reference=_reference(f"PROVIDER:{control.value}"),
        )
        for control in REQUIRED_PROVIDER_CONTROLS
    )


def _credential_evidence() -> CredentialCustodyEvidence:
    return CredentialCustodyEvidence(reference=_reference("CREDENTIAL_CUSTODY"))


def _scrub(
    kind: InventoryKind,
    files: tuple[CandidateInventoryFile, ...],
    evidence_reference: str,
) -> InventoryScrubEvidence:
    return scrub_candidate_inventory(
        kind=kind,
        files=files,
        evidence_reference=evidence_reference,
        code_source_id="release-source-v1",
        dependency_lock_id="uv-lock-v1",
        configuration_id="release-security-config-v1",
        fixture_id="synthetic-security-fixture-v1",
        execution_environment_id="cpython-3.13-macos-arm64",
        command_id="m7-003-inventory-scrub-v1",
        duration_seconds=0.25,
    )


def _inventory_evidence() -> tuple[InventoryScrubEvidence, InventoryScrubEvidence]:
    repository = scrub_candidate_inventory(
        kind=InventoryKind.SOURCE_REPOSITORY,
        files=(
            CandidateInventoryFile("src/module.py", b"VALUE = 'shareable'\n"),
            CandidateInventoryFile(
                "docs/attribution.html",
                b'<a href="https://www.tiingo.com">Provider terms</a>',
            ),
        ),
        evidence_reference="provider-and-licensing/repository-scrub.json",
        code_source_id="release-source-v1",
        dependency_lock_id="uv-lock-v1",
        configuration_id="release-security-config-v1",
        fixture_id="synthetic-security-fixture-v1",
        execution_environment_id="cpython-3.13-macos-arm64",
        command_id="m7-003-inventory-scrub-v1",
        duration_seconds=0.25,
    )
    bundle = _scrub(
        InventoryKind.RELEASE_BUNDLE,
        (
            CandidateInventoryFile("release-manifest.v1.json", b'{"shareable":true}'),
            CandidateInventoryFile("browser-accessibility/result.json", b'{"passed":true}'),
        ),
        "provider-and-licensing/bundle-scrub.json",
    )
    return repository, bundle


def _loopback_evidence() -> tuple[LoopbackControlEvidence, ...]:
    return tuple(
        LoopbackControlEvidence(
            control=control,
            reference=_reference(f"LOOPBACK:{control.value}"),
        )
        for control in REQUIRED_LOOPBACK_CONTROLS
    )


def _browser_evidence() -> tuple[BrowserEngineEvidence, ...]:
    return tuple(
        BrowserEngineEvidence(
            engine=engine,
            engine_revision=f"qualified-{engine.value.casefold()}-revision",
            controls=REQUIRED_BROWSER_CONTROLS,
            reference=_reference(f"BROWSER:{engine.value}"),
        )
        for engine in REQUIRED_BROWSER_ENGINES
    )


def _network_evidence() -> tuple[NetworkPhaseEvidence, ...]:
    return tuple(
        NetworkPhaseEvidence(
            phase=phase,
            disposition=(
                NetworkDisposition.ALLOWLISTED_TLS
                if phase is NetworkPhase.PROVIDER_ACQUISITION
                else NetworkDisposition.DENIED
            ),
            allowed_endpoint_ids=(
                ALLOWED_ACQUISITION_ENDPOINT_IDS
                if phase is NetworkPhase.PROVIDER_ACQUISITION
                else ()
            ),
            reference=_reference(f"NETWORK:{phase.value}"),
        )
        for phase in REQUIRED_NETWORK_PHASES
    )


def _reconciliation() -> SealedCellReconciliationEvidence:
    return SealedCellReconciliationEvidence(
        source_attempt_id="123e4567-e89b-42d3-a456-426614174000",
        sealed_package_digest=SHA_B,
        dashboard_projection_digest=SHA_C,
        report_digest=SHA_D,
        reconciled_cell_count=42,
        reference=_reference("SEALED_CELL_RECONCILIATION"),
    )


def _qualification() -> SecurityQualificationEvidence:
    inventories = _inventory_evidence()
    return SecurityQualificationEvidence(
        provider_controls=_provider_evidence(),
        credential_custody=_credential_evidence(),
        inventory_scrubs=inventories,
        loopback_controls=_loopback_evidence(),
        browser_engines=_browser_evidence(),
        network_phases=_network_evidence(),
        sealed_cell_reconciliation=_reconciliation(),
    )


def test_complete_evidence_is_canonical_stable_digest_bound_and_secret_free() -> None:
    evidence = _qualification()
    reordered = SecurityQualificationEvidence(
        provider_controls=tuple(reversed(evidence.provider_controls)),
        credential_custody=evidence.credential_custody,
        inventory_scrubs=tuple(reversed(evidence.inventory_scrubs)),
        loopback_controls=tuple(reversed(evidence.loopback_controls)),
        browser_engines=tuple(reversed(evidence.browser_engines)),
        network_phases=tuple(reversed(evidence.network_phases)),
        sealed_cell_reconciliation=evidence.sealed_cell_reconciliation,
    )

    assert reordered.canonical_bytes() == evidence.canonical_bytes()
    assert evidence.security_qualification_id == (
        "sha256-b519badd0ad1492edbe0525649a64721f91db4d6a86af77bb3b18a348d384c1d"
    )
    payload = json.loads(evidence.canonical_bytes())
    assert payload == evidence.canonical_payload()
    assert payload["provider_contract_id"] == PROVIDER_SECURITY_CONTRACT_ID
    assert [row["phase"] for row in payload["network_phases"]] == sorted(
        phase.value for phase in REQUIRED_NETWORK_PHASES
    )
    assert "synthetic-secret-value-123" not in evidence.canonical_bytes().decode()


def test_credential_evidence_is_synthetic_complete_redacted_and_never_verifies_provider() -> None:
    evidence = _credential_evidence()
    assert evidence.redacted_surfaces == REQUIRED_REDACTION_SURFACES
    assert evidence.synthetic_backend
    assert not evidence.provider_verified

    for changes, code in (
        ({"synthetic_backend": False}, "CREDENTIAL_EVIDENCE_NON_SYNTHETIC"),
        ({"real_credential_accessed": True}, "CREDENTIAL_EVIDENCE_NON_SYNTHETIC"),
        ({"environment_accessed": True}, "CREDENTIAL_EVIDENCE_NON_SYNTHETIC"),
        ({"provider_verified": True}, "CREDENTIAL_EVIDENCE_SECRET_OR_CLAIM_PROHIBITED"),
        ({"credential_value_retained": True}, "CREDENTIAL_EVIDENCE_SECRET_OR_CLAIM_PROHIBITED"),
        (
            {"redacted_surfaces": REQUIRED_REDACTION_SURFACES[:-1]},
            "CREDENTIAL_REDACTION_INCOMPLETE",
        ),
    ):
        with pytest.raises(SecurityQualificationError, match=code):
            CredentialCustodyEvidence(reference=_reference("CREDENTIAL_CUSTODY"), **changes)


@pytest.mark.parametrize(
    ("file", "code"),
    [
        (
            CandidateInventoryFile("safe.txt", b"TIINGO_" + b"TOKEN=synthetic-secret-value-123"),
            "INVENTORY_SECRET_PROHIBITED",
        ),
        (
            CandidateInventoryFile(
                "request.json",
                b'{"Authoriza' + b'tion": "Bearer synthetic-secret-value-123"}',
            ),
            "INVENTORY_SECRET_PROHIBITED",
        ),
        (
            CandidateInventoryFile("safe.txt", b"raw_licensed_" + b"provider_payload"),
            "INVENTORY_LICENSED_RAW_PROHIBITED",
        ),
        (
            CandidateInventoryFile("data/raw/provider-response.json", b"opaque"),
            "INVENTORY_LICENSED_RAW_PROHIBITED",
        ),
        (
            CandidateInventoryFile("safe.txt", b"path=/Users/" + b"private-user/project"),
            "INVENTORY_HOME_PATH_PROHIBITED",
        ),
        (
            CandidateInventoryFile("safe.txt", b"HOME=/temporary\n" + b"PATH=/bin"),
            "INVENTORY_ENVIRONMENT_DUMP_PROHIBITED",
        ),
        (
            CandidateInventoryFile("app.js", b"localStorage." + b"setItem('x','y')"),
            "INVENTORY_BROWSER_PERSISTENCE_PROHIBITED",
        ),
        (
            CandidateInventoryFile(
                "index.html",
                b'<script src="https:' + b'//example.invalid/app.js"></script>',
            ),
            "INVENTORY_EXTERNAL_RESOURCE_PROHIBITED",
        ),
        (
            CandidateInventoryFile(
                "private.json",
                b"opaque",
                EvidenceClassification.PRIVATE,
            ),
            "INVENTORY_PRIVATE_DATA_PROHIBITED",
        ),
        (
            CandidateInventoryFile(
                "provider.json",
                b"opaque",
                EvidenceClassification.LICENSED_RAW,
            ),
            "INVENTORY_LICENSED_RAW_PROHIBITED",
        ),
    ],
)
def test_candidate_inventory_rejects_secret_private_licensed_and_executable_content(
    file: CandidateInventoryFile,
    code: str,
) -> None:
    with pytest.raises(SecurityQualificationError, match=code) as captured:
        scrub_candidate_inventory(
            kind=InventoryKind.RELEASE_BUNDLE,
            files=(file,),
            evidence_reference="provider-and-licensing/rejected-scrub.json",
            code_source_id="release-source-v1",
            dependency_lock_id="uv-lock-v1",
            configuration_id="release-security-config-v1",
            fixture_id="synthetic-security-fixture-v1",
            execution_environment_id="cpython-3.13-macos-arm64",
            command_id="m7-003-inventory-scrub-v1",
            duration_seconds=0.1,
        )
    assert "synthetic-secret-value-123" not in str(captured.value)
    assert "private-user" not in str(captured.value)


def test_inventory_scan_is_order_invariant_and_allows_non_executable_attribution_links() -> None:
    first, _ = _inventory_evidence()
    assert len(first.files) == 2
    assert tuple(row.relative_path for row in first.files) == tuple(
        sorted(row.relative_path for row in first.files)
    )
    assert all(row.content_digest.startswith("sha256-") for row in first.files)
    assert "https://www.tiingo.com" not in first.canonical_payload()

    placeholder = _scrub(
        InventoryKind.SOURCE_REPOSITORY,
        (CandidateInventoryFile("data/raw/.gitkeep", b""),),
        "provider-and-licensing/raw-placeholder-scrub.json",
    )
    assert placeholder.files[0].relative_path == "data/raw/.gitkeep"


def test_actual_candidate_repository_inventory_is_shareable_and_scrubbable() -> None:
    listed = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard", "-z"],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
    ).stdout
    relative_paths = tuple(item.decode("utf-8") for item in listed.split(b"\x00") if item)
    assert len(relative_paths) >= 400
    assert len(set(relative_paths)) == len(relative_paths)
    assert {
        "src/equity_risk_engine/testing/catalog.py",
        "tests/unit/testing/test_catalog.py",
        "tests/unit/reporting/test_m5_006_retail_report.py",
    }.issubset(relative_paths)
    files: list[CandidateInventoryFile] = []
    for relative_path in relative_paths:
        path = PROJECT_ROOT / relative_path
        assert path.is_file() and not path.is_symlink()
        files.append(CandidateInventoryFile(relative_path, path.read_bytes()))

    evidence = _scrub(
        InventoryKind.SOURCE_REPOSITORY,
        tuple(files),
        "provider-and-licensing/actual-repository-scrub.json",
    )

    assert len(evidence.files) == len(relative_paths)
    assert tuple(item.relative_path for item in evidence.files) == tuple(sorted(relative_paths))


@pytest.mark.parametrize(
    "content",
    (
        b"api_" + b'token="live-token-value-1234567890"',
        b"-----BEGIN " + b"PRIVATE KEY-----\nopaque-key-material",
    ),
)
def test_real_secret_markers_in_test_source_still_fail(content: bytes) -> None:
    with pytest.raises(SecurityQualificationError, match="INVENTORY_SECRET_PROHIBITED"):
        _scrub(
            InventoryKind.SOURCE_REPOSITORY,
            (CandidateInventoryFile("tests/unit/test_injected_secret.py", content),),
            "provider-and-licensing/rejected-test-secret.json",
        )


@pytest.mark.parametrize(
    ("kind", "relative_path", "content"),
    (
        (
            InventoryKind.SOURCE_REPOSITORY,
            "web/src/injected.ts",
            b'fetch("https:' + b'//example.invalid/payload")',
        ),
        (
            InventoryKind.SOURCE_REPOSITORY,
            "src/equity_risk_engine/reporting/injected.py",
            b"HTML = '<script src=\"https:" + b"//example.invalid/app.js\"></script>'",
        ),
        (
            InventoryKind.RELEASE_BUNDLE,
            "tests/unit/reporting/negative-fixture.py",
            b"def test_hostile_source_labels_are_text_escaped_without_remote_"
            b"or_script_surfaces():\n"
            b"    hostile = '<script src=\"https:" + b"//example.invalid/app.js\"></script>'\n"
            b"    validate_retail_report_package(report, package)\n"
            b"    assert hostile not in html\n"
            b'    assert "<script" not in html.lower()\n'
            b'    assert "<iframe" not in html.lower()\n',
        ),
    ),
)
def test_executable_external_resources_remain_strict_for_shipped_source_and_bundle(
    kind: InventoryKind,
    relative_path: str,
    content: bytes,
) -> None:
    with pytest.raises(SecurityQualificationError, match="INVENTORY_EXTERNAL_RESOURCE_PROHIBITED"):
        _scrub(
            kind,
            (CandidateInventoryFile(relative_path, content),),
            "provider-and-licensing/rejected-external-resource.json",
        )


def test_provider_evidence_requires_exact_scope_authorization_and_no_raw_payload() -> None:
    control = ProviderControl.TLS_CERTIFICATE_VALIDATION
    subject = f"PROVIDER:{control.value}"
    with pytest.raises(SecurityQualificationError, match="PROVIDER_EVIDENCE_SCOPE_MISMATCH"):
        ProviderControlEvidence(
            control=control,
            provider_ids=("TIINGO_EOD_V1",),
            source=ProviderEvidenceSource.SYNTHETIC_CONTRACT,
            reference=_reference(subject),
        )
    with pytest.raises(SecurityQualificationError, match="SECURITY_DIGEST_INVALID"):
        ProviderControlEvidence(
            control=control,
            provider_ids=("OPENFIGI_V3", "TIINGO_EOD_V1"),
            source=ProviderEvidenceSource.AUTHORIZED_EXTERNAL_REFERENCE,
            reference=_reference(subject),
        )
    with pytest.raises(SecurityQualificationError, match="PROVIDER_RAW_PAYLOAD_PROHIBITED"):
        ProviderControlEvidence(
            control=control,
            provider_ids=("OPENFIGI_V3", "TIINGO_EOD_V1"),
            source=ProviderEvidenceSource.AUTHORIZED_EXTERNAL_REFERENCE,
            authorization_reference_digest=SHA_D,
            raw_provider_payload_retained=True,
            reference=_reference(subject),
        )

    external = ProviderControlEvidence(
        control=control,
        provider_ids=("OPENFIGI_V3", "TIINGO_EOD_V1"),
        source=ProviderEvidenceSource.AUTHORIZED_EXTERNAL_REFERENCE,
        authorization_reference_digest=SHA_D,
        reference=_reference(subject),
    )
    assert external.authorization_reference_digest == SHA_D
    assert not external.raw_provider_payload_retained


def test_configured_unretained_failed_and_scope_swapped_results_never_count() -> None:
    subject = "NETWORK:RISK_CALCULATION"
    for changes in (
        {"status": EvidenceStatus.FAILED},
        {"execution": EvidenceExecution.CONFIGURED_ONLY},
        {"retained": False},
    ):
        reference = _reference(subject, **changes)
        with pytest.raises(SecurityQualificationError, match="SECURITY_EVIDENCE_NOT_PASSED"):
            NetworkPhaseEvidence(
                phase=NetworkPhase.RISK_CALCULATION,
                disposition=NetworkDisposition.DENIED,
                allowed_endpoint_ids=(),
                reference=reference,
            )

    with pytest.raises(SecurityQualificationError, match="SECURITY_EVIDENCE_SCOPE_MISMATCH"):
        NetworkPhaseEvidence(
            phase=NetworkPhase.RISK_CALCULATION,
            disposition=NetworkDisposition.DENIED,
            allowed_endpoint_ids=(),
            reference=_reference("NETWORK:REPORT"),
        )


def test_network_policy_is_exact_and_post_seal_is_denied() -> None:
    evidence = _network_evidence()
    acquisition = next(row for row in evidence if row.phase is NetworkPhase.PROVIDER_ACQUISITION)
    assert acquisition.disposition is NetworkDisposition.ALLOWLISTED_TLS
    assert acquisition.allowed_endpoint_ids == ALLOWED_ACQUISITION_ENDPOINT_IDS
    assert all(
        row.disposition is NetworkDisposition.DENIED and not row.allowed_endpoint_ids
        for row in evidence
        if row.phase is not NetworkPhase.PROVIDER_ACQUISITION
    )

    with pytest.raises(SecurityQualificationError, match="NETWORK_POLICY_MISMATCH"):
        NetworkPhaseEvidence(
            phase=NetworkPhase.REPORT,
            disposition=NetworkDisposition.ALLOWLISTED_TLS,
            allowed_endpoint_ids=ALLOWED_ACQUISITION_ENDPOINT_IDS,
            reference=_reference("NETWORK:REPORT"),
        )


def test_missing_duplicate_unknown_incomplete_and_tampered_evidence_fail_closed() -> None:
    complete = _qualification()
    with pytest.raises(SecurityQualificationError, match="SECURITY_EVIDENCE_INCOMPLETE"):
        SecurityQualificationEvidence(
            provider_controls=complete.provider_controls[:-1],
            credential_custody=complete.credential_custody,
            inventory_scrubs=complete.inventory_scrubs,
            loopback_controls=complete.loopback_controls,
            browser_engines=complete.browser_engines,
            network_phases=complete.network_phases,
            sealed_cell_reconciliation=complete.sealed_cell_reconciliation,
        )
    with pytest.raises(SecurityQualificationError, match="SECURITY_EVIDENCE_DUPLICATE"):
        SecurityQualificationEvidence(
            provider_controls=complete.provider_controls,
            credential_custody=complete.credential_custody,
            inventory_scrubs=complete.inventory_scrubs,
            loopback_controls=complete.loopback_controls,
            browser_engines=complete.browser_engines + (complete.browser_engines[0],),
            network_phases=complete.network_phases,
            sealed_cell_reconciliation=complete.sealed_cell_reconciliation,
        )
    with pytest.raises(SecurityQualificationError, match="BROWSER_EVIDENCE_INCOMPLETE"):
        BrowserEngineEvidence(
            engine=BrowserEngine.CHROMIUM,
            engine_revision="qualified-chromium-revision",
            controls=REQUIRED_BROWSER_CONTROLS[:-1],
            reference=_reference("BROWSER:CHROMIUM"),
        )
    with pytest.raises(SecurityQualificationError, match="BROWSER_EVIDENCE_INVALID"):
        BrowserEngineEvidence(
            engine="CHROMIUM",
            engine_revision="qualified-chromium-revision",
            controls=REQUIRED_BROWSER_CONTROLS,
            reference=_reference("BROWSER:CHROMIUM"),
        )

    tampered = complete.network_phases[0]
    object.__setattr__(tampered.reference, "result_digest", SHA_D)
    with pytest.raises(SecurityQualificationError, match="SECURITY_EVIDENCE_TAMPERED"):
        SecurityQualificationEvidence(
            provider_controls=complete.provider_controls,
            credential_custody=complete.credential_custody,
            inventory_scrubs=complete.inventory_scrubs,
            loopback_controls=complete.loopback_controls,
            browser_engines=complete.browser_engines,
            network_phases=complete.network_phases,
            sealed_cell_reconciliation=complete.sealed_cell_reconciliation,
        )
