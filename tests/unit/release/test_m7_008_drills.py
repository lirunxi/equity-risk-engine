"""Focused M7-008 reproduction, rollback, hotfix, and closure drill tests."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any, cast

import pytest

import equity_risk_engine.release.drills as drills_module
from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.release import reference as reference_module
from equity_risk_engine.release.bundle import (
    GitSourceObservation,
    ReleasePreflight,
    ReleaseReadinessBlocker,
    ReleaseReadinessGate,
    assemble_release_bundle,
    release_preflight,
)
from equity_risk_engine.release.contracts import (
    AuditRecommendation,
    EvidenceClassification,
)
from equity_risk_engine.release.drills import (
    AUDIT_FINAL_DIFF_V1,
    AUDIT_FOUNDATION_DECISIONS_V1,
    AUDIT_MACHINE_SUITE_V1,
    AUDIT_ORIGINAL_REQUEST_V1,
    FULL_SUITE_COLLECTION_AUTHORITY_UNAVAILABLE,
    PRE_AUDIT_READINESS_SNAPSHOT_V1,
    AuditFindingDisposition,
    AuditPackage,
    AuditPackageItem,
    AuditPackageKind,
    CleanReproductionEvidence,
    CleanReproductionSnapshot,
    ClosureEvidence,
    DrillEvidenceOrigin,
    HotfixGate,
    HotfixPlan,
    ImmutableBytes,
    M7ClosureBlocker,
    M7ReleaseDisposition,
    MilestoneAuditEvidence,
    MilestoneAuditFinding,
    MilestoneAuditReport,
    PreservationProof,
    PriorReleaseSnapshot,
    RegeneratedResult,
    ReleaseDrillError,
    ReproductionObjectKind,
    RetainedAuditPackage,
    RiskDisposition,
    RiskLimitationsReview,
    RiskRecord,
    RiskSeverity,
    RollbackPlan,
    WithdrawalDecision,
    parse_milestone_audit_report,
    parse_retained_audit_package,
    parse_risk_limitations_review,
)
from equity_risk_engine.release.performance import ProcessContainmentAttestation
from equity_risk_engine.release.security import EvidenceExecution
from tests.unit.release import test_m7_005_performance as performance_fixtures
from tests.unit.release import test_m7_007_bundle as bundle_fixtures

SHA_A = "sha256-" + "a" * 64
PROJECT_ROOT = Path(__file__).resolve().parents[3]
_AUDIT_CONTENTS: dict[str, dict[str, bytes]] = {}
_OWNER_REFERENCE_ARCHIVE = canonical_json_bytes(
    {"contract_id": "SYNTHETIC_OWNER_REFERENCE_ARCHIVE_TEST_FIXTURE_V1"}
)


@pytest.fixture(autouse=True)
def _authenticated_performance_containment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Model a verified retained campaign only inside this synthetic audit fixture."""

    monkeypatch.setattr(
        ProcessContainmentAttestation,
        "qualifies",
        property(lambda _: True),
    )

    def parse_test_reference_archive(content: bytes) -> object:
        if content != _OWNER_REFERENCE_ARCHIVE:
            raise reference_module.ReleaseReferenceError(
                "RELEASE_REFERENCE_ARCHIVE_INVALID",
                field="content",
            )
        return {"owner_parsed": True}

    monkeypatch.setattr(
        reference_module,
        "parse_release_reference_archive",
        parse_test_reference_archive,
        raising=False,
    )


def _immutable(name: str, suffix: str = "v1") -> ImmutableBytes:
    return ImmutableBytes(object_id=f"{name}-{suffix}", content=f"{name}:{suffix}".encode())


def _reproduction_snapshot(
    *,
    changed_kind: ReproductionObjectKind | None = None,
    changed_identity: bool = False,
    clean: bool = True,
) -> CleanReproductionSnapshot:
    def item_for(kind: ReproductionObjectKind) -> ImmutableBytes:
        baseline = _immutable(kind.value.casefold())
        if kind is not changed_kind:
            return baseline
        if changed_identity:
            return _immutable(kind.value.casefold(), "changed-id")
        return ImmutableBytes(object_id=baseline.object_id, content=b"changed-exact-bytes")

    return CleanReproductionSnapshot(
        objects=tuple((kind, item_for(kind)) for kind in ReproductionObjectKind),
        source_checkout_clean=clean,
    )


def _reproduction(
    *,
    origin: DrillEvidenceOrigin = DrillEvidenceOrigin.RETAINED_EXECUTED_EVIDENCE,
    changed_kind: ReproductionObjectKind | None = None,
    clean: bool = True,
) -> CleanReproductionEvidence:
    return CleanReproductionEvidence(
        expected=_reproduction_snapshot(),
        reconstructed=_reproduction_snapshot(changed_kind=changed_kind, clean=clean),
        origin=origin,
        execution=EvidenceExecution.EXECUTED,
        classification=EvidenceClassification.SHAREABLE,
        retained=True,
    )


def _prior(*, artifact_suffixes: tuple[str, ...] = ("a", "b")) -> PriorReleaseSnapshot:
    return PriorReleaseSnapshot(
        accepted_version="1.0.0rc1",
        accepted_tag="v1.0.0-rc.1",
        wheel=_immutable("wheel"),
        sdist=_immutable("sdist"),
        dependency_lock=_immutable("lock"),
        configuration=_immutable("configuration"),
        fixture_catalog=_immutable("fixture"),
        evidence_bundle=_immutable("evidence"),
        sealed_artifacts=tuple(
            _immutable(f"sealed-artifact-{suffix}") for suffix in artifact_suffixes
        ),
    )


def _result(*, suffix: str = "a", reuse: str | None = None) -> RegeneratedResult:
    return RegeneratedResult(
        source_attempt_id=f"old-attempt-{suffix}",
        source_calculation_id=f"old-calculation-{suffix}",
        source_report_id=f"old-report-{suffix}",
        new_attempt_id=reuse or f"new-attempt-{suffix}",
        new_calculation_id=f"new-calculation-{suffix}",
        new_report_id=f"new-report-{suffix}",
    )


def _risk_review(
    *,
    severity: RiskSeverity = RiskSeverity.MEDIUM,
    disposition: RiskDisposition = RiskDisposition.ACCEPTED_UNDER_D123,
) -> RiskLimitationsReview:
    return RiskLimitationsReview(
        records=(
            RiskRecord(
                risk_id="m7-platform-limitation",
                severity=severity,
                disposition=disposition,
                evidence_digest=SHA_A,
            ),
        ),
        limitation_ids=("B-M7-08",),
    )


def _canonical_record(payload: dict[str, object], identity_field: str) -> bytes:
    return canonical_json_bytes({identity_field: canonical_sha256_id(payload), **payload})


_AUDIT_PATHS = {
    AuditPackageKind.ORIGINAL_REQUEST: "audit/input/original-request.v1.json",
    AuditPackageKind.FOUNDATION_AND_DECISIONS: "audit/input/foundation-decisions.v1.json",
    AuditPackageKind.FINAL_DIFF: "audit/input/final-diff.v1.json",
    AuditPackageKind.FULL_SUITE_OUTPUT: "audit/input/full-suite-output.v1.json",
    AuditPackageKind.RELEASE_EVIDENCE: "audit/input/pre-audit-readiness.v1.json",
    AuditPackageKind.BENCHMARK: "audit/input/performance-campaign.v1.json",
    AuditPackageKind.REFERENCE_REPORT: "audit/input/release-reference-archive.v1.json",
    AuditPackageKind.RISK_AND_LIMITATIONS: "audit/input/risk-limitations-review.v1.json",
}


def _audit_contents(source_commit: str, variant: bytes) -> dict[str, bytes]:
    request = _canonical_record(
        {
            "contract_id": AUDIT_ORIGINAL_REQUEST_V1,
            "request_text": "Complete Milestone 7 under the accepted Release 1 scope.",
        },
        "record_id",
    )
    foundation = _canonical_record(
        {
            "accepted": True,
            "contract_id": AUDIT_FOUNDATION_DECISIONS_V1,
            "decision_ids": ["D154", "D164"],
            "foundation_id": "milestone-07-hardening-and-release-1",
        },
        "record_id",
    )
    final_diff = _canonical_record(
        {
            "base_commit": "0" * 40,
            "changed_paths": ["src/equity_risk_engine/release/drills.py"],
            "contract_id": AUDIT_FINAL_DIFF_V1,
            "diff_digest": canonical_sha256_id({"variant": variant.decode("ascii")}),
            "source_commit": source_commit,
        },
        "record_id",
    )
    full_suite = _canonical_record(
        {
            "collection_digest": SHA_A,
            "collected_count": 100,
            "command_id": "PYTEST_FULL_PROJECT_SUITE_V1",
            "contract_id": AUDIT_MACHINE_SUITE_V1,
            "eligible": False,
            "error_count": 0,
            "exit_code": 0,
            "failed_count": 0,
            "full_suite_check_evidence_id": SHA_A,
            "junit_digest": SHA_A,
            "passed_count": 98,
            "reason_code": FULL_SUITE_COLLECTION_AUTHORITY_UNAVAILABLE,
            "semantic_pass": False,
            "skipped_count": 2,
            "source_commit": source_commit,
        },
        "suite_id",
    )
    included_gates = sorted(
        gate.value
        for gate in ReleaseReadinessGate
        if gate not in {ReleaseReadinessGate.INDEPENDENT_AUDIT, ReleaseReadinessGate.PUBLICATION}
    )
    pre_audit = _canonical_record(
        {
            "contract_id": PRE_AUDIT_READINESS_SNAPSHOT_V1,
            "included_gates": included_gates,
            "release_tag": "v1.0.0-rc.1",
            "release_version": "1.0.0rc1",
            "source_commit": source_commit,
        },
        "snapshot_id",
    )
    return {
        _AUDIT_PATHS[AuditPackageKind.ORIGINAL_REQUEST]: request,
        _AUDIT_PATHS[AuditPackageKind.FOUNDATION_AND_DECISIONS]: foundation,
        _AUDIT_PATHS[AuditPackageKind.FINAL_DIFF]: final_diff,
        _AUDIT_PATHS[AuditPackageKind.FULL_SUITE_OUTPUT]: full_suite,
        _AUDIT_PATHS[AuditPackageKind.RELEASE_EVIDENCE]: pre_audit,
        _AUDIT_PATHS[
            AuditPackageKind.BENCHMARK
        ]: performance_fixtures._campaign().canonical_bytes(),
        _AUDIT_PATHS[AuditPackageKind.REFERENCE_REPORT]: _OWNER_REFERENCE_ARCHIVE,
        _AUDIT_PATHS[AuditPackageKind.RISK_AND_LIMITATIONS]: _risk_review().canonical_bytes(),
    }


def _bound_preflight(
    tmp_path: Path,
    *,
    name: str = "candidate",
    variant: bytes = b"a",
    audit_overrides: dict[str, bytes] | None = None,
) -> ReleasePreflight:
    workspace = tmp_path / name
    workspace.mkdir()
    root, commit = bundle_fixtures._clean_release_checkout(workspace)
    audit_contents = _audit_contents(commit, variant)
    if audit_overrides is not None:
        audit_contents.update(audit_overrides)
    manifest, payloads, _, _, _ = bundle_fixtures._candidate_with_readiness(
        commit,
        variant=variant,
        extra_contents=audit_contents,
    )
    staging = workspace / "staging"
    output = workspace / "output"
    staging.mkdir()
    output.mkdir()
    destination = output / "bundle"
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
    assert preflight.candidate_binding is not None
    _AUDIT_CONTENTS[preflight.candidate_binding.candidate_binding_id] = audit_contents
    return preflight


def _audit_package(preflight: ReleasePreflight) -> AuditPackage:
    assert preflight.candidate_binding is not None
    inventory = {
        item.relative_path: item.content_digest
        for item in preflight.candidate_binding.file_inventory
    }
    return AuditPackage(
        preflight=preflight,
        items=tuple(
            AuditPackageItem(
                kind=kind,
                evidence_reference=_AUDIT_PATHS[kind],
                evidence_digest=inventory[_AUDIT_PATHS[kind]],
            )
            for kind in AuditPackageKind
        ),
        content_by_reference=_AUDIT_CONTENTS[preflight.candidate_binding.candidate_binding_id],
    )


def _audit_report(
    package: AuditPackage,
    *,
    recommendation: AuditRecommendation = AuditRecommendation.PASS,
    findings: tuple[MilestoneAuditFinding, ...] = (),
) -> MilestoneAuditReport:
    return MilestoneAuditReport(
        candidate_binding_id=package.candidate_binding_id,
        audit_package_id=package.audit_package_id,
        auditor_id="independent-auditor-v1",
        auditor_identity_digest=canonical_sha256_id({"auditor": "independent-auditor-v1"}),
        recommendation=recommendation,
        findings=findings,
    )


def _unbound_preflight(
    *,
    version_match: bool = True,
    tag_present: bool = True,
) -> ReleasePreflight:
    return ReleasePreflight(
        source=GitSourceObservation(
            project_version="1.0.0rc1" if version_match else "0.0.0",
            requested_version="1.0.0rc1",
            release_tag="v1.0.0-rc.1",
            source_commit="1" * 40,
            source_commit_exists=True,
            checkout_at_source_commit=True,
            tag_exists=tag_present,
            tag_resolves_to_source=tag_present,
            worktree_clean=True,
        )
    )


def test_clean_reproduction_compares_every_exact_identity_and_byte_deterministically() -> None:
    first = _reproduction()
    second = _reproduction()

    assert first.eligible
    assert first.byte_exact
    assert first.mismatched_kinds == ()
    assert first.reproduction_id == second.reproduction_id
    assert first.canonical_bytes() == second.canonical_bytes()
    assert len(first.expected.objects) == len(ReproductionObjectKind) == 9


@pytest.mark.parametrize("kind", tuple(ReproductionObjectKind))
def test_clean_reproduction_detects_each_identity_or_byte_mismatch(
    kind: ReproductionObjectKind,
) -> None:
    evidence = _reproduction(changed_kind=kind)

    assert evidence.mismatched_kinds == (kind,)
    assert not evidence.byte_exact
    assert not evidence.eligible


def test_dirty_synthetic_or_configured_reproduction_never_qualifies() -> None:
    assert not _reproduction(clean=False).eligible
    assert not _reproduction(origin=DrillEvidenceOrigin.SYNTHETIC_TEST_FIXTURE).eligible
    assert not _reproduction(origin=DrillEvidenceOrigin.CONFIGURED_NOT_EXECUTED).eligible


def test_immutable_bytes_masks_retained_content_from_repr() -> None:
    value = ImmutableBytes(object_id="credential-free-evidence", content=b"sensitive-fixture")

    assert "sensitive-fixture" not in repr(value)
    assert value.content_digest in repr(value)


def test_preservation_proof_is_exact_deterministic_and_byte_bound() -> None:
    first = _prior()
    second = _prior()
    proof = PreservationProof(before=first, after=second)

    assert proof.before_snapshot_id == proof.after_snapshot_id
    assert proof.preserved_object_ids == tuple(item.object_id for _, item in first.named_objects())
    assert proof.proof_id == PreservationProof(before=first, after=second).proof_id


def test_preservation_rejects_changed_deleted_and_added_prior_inventory() -> None:
    before = _prior()
    changed = PriorReleaseSnapshot(
        accepted_version=before.accepted_version,
        accepted_tag=before.accepted_tag,
        wheel=ImmutableBytes(object_id=before.wheel.object_id, content=b"changed-wheel"),
        sdist=before.sdist,
        dependency_lock=before.dependency_lock,
        configuration=before.configuration,
        fixture_catalog=before.fixture_catalog,
        evidence_bundle=before.evidence_bundle,
        sealed_artifacts=before.sealed_artifacts,
    )
    with pytest.raises(ReleaseDrillError, match="RELEASE_PRIOR_BYTES_CHANGED"):
        PreservationProof(before=before, after=changed)
    with pytest.raises(ReleaseDrillError, match="RELEASE_PRIOR_INVENTORY_CHANGED"):
        PreservationProof(before=before, after=_prior(artifact_suffixes=("a",)))
    with pytest.raises(ReleaseDrillError, match="RELEASE_PRIOR_INVENTORY_CHANGED"):
        PreservationProof(before=before, after=_prior(artifact_suffixes=("a", "b", "c")))


def test_prior_snapshot_and_result_records_reject_reused_identities() -> None:
    duplicate = _immutable("duplicate")
    with pytest.raises(ReleaseDrillError, match="RELEASE_PRIOR_SNAPSHOT_INVALID"):
        PriorReleaseSnapshot(
            accepted_version="1.0.0rc1",
            accepted_tag="v1.0.0-rc.1",
            wheel=duplicate,
            sdist=duplicate,
            dependency_lock=_immutable("lock"),
            configuration=_immutable("configuration"),
            fixture_catalog=_immutable("fixture"),
            evidence_bundle=_immutable("evidence"),
            sealed_artifacts=(_immutable("artifact"),),
        )
    with pytest.raises(ReleaseDrillError, match="RELEASE_RESULT_ID_REUSED"):
        _result(reuse="old-attempt-a")


def test_prior_version_and_tag_must_map_exactly() -> None:
    prior = _prior()
    with pytest.raises(ReleaseDrillError, match="RELEASE_DRILL_VERSION_TAG_MISMATCH"):
        PriorReleaseSnapshot(
            accepted_version="1.0.0rc2",
            accepted_tag=prior.accepted_tag,
            wheel=prior.wheel,
            sdist=prior.sdist,
            dependency_lock=prior.dependency_lock,
            configuration=prior.configuration,
            fixture_catalog=prior.fixture_catalog,
            evidence_bundle=prior.evidence_bundle,
            sealed_artifacts=prior.sealed_artifacts,
        )


def test_rollback_is_explicit_canonical_and_maps_every_old_result_to_new_ids() -> None:
    prior = _prior()
    plan = RollbackPlan(
        prior=prior,
        reason="critical-model-regression",
        affected_attempt_ids=("old-attempt-a",),
        affected_calculation_ids=("old-calculation-a",),
        affected_report_ids=("old-report-a",),
        regenerated_results=(_result(),),
    )
    repeated = RollbackPlan(
        prior=prior,
        reason="critical-model-regression",
        affected_attempt_ids=("old-attempt-a",),
        affected_calculation_ids=("old-calculation-a",),
        affected_report_ids=("old-report-a",),
        regenerated_results=(_result(),),
    )

    assert plan.prior_version == "1.0.0rc1"
    assert plan.prior_wheel_id == prior.wheel.object_id
    assert plan.prior_evidence_bundle_id == prior.evidence_bundle.object_id
    assert plan.rollback_plan_id == repeated.rollback_plan_id
    assert plan.canonical_bytes() == repeated.canonical_bytes()


def test_rollback_rejects_incomplete_affected_coverage_and_reused_old_id() -> None:
    prior = _prior()
    with pytest.raises(ReleaseDrillError, match="RELEASE_AFFECTED_RESULT_COVERAGE_INVALID"):
        RollbackPlan(
            prior=prior,
            reason="regression",
            affected_attempt_ids=("old-attempt-a", "old-attempt-b"),
            affected_calculation_ids=("old-calculation-a",),
            affected_report_ids=("old-report-a",),
            regenerated_results=(_result(),),
        )
    reused = RegeneratedResult(
        source_attempt_id="old-attempt-a",
        source_calculation_id="old-calculation-a",
        source_report_id="old-report-a",
        new_attempt_id=prior.wheel.object_id,
        new_calculation_id="new-calculation-a",
        new_report_id="new-report-a",
    )
    with pytest.raises(ReleaseDrillError, match="RELEASE_RESULT_ID_REUSED"):
        RollbackPlan(
            prior=prior,
            reason="regression",
            affected_attempt_ids=("old-attempt-a",),
            affected_calculation_ids=("old-calculation-a",),
            affected_report_ids=("old-report-a",),
            regenerated_results=(reused,),
        )


def test_hotfix_fixes_exact_regression_scope_and_requires_every_gate() -> None:
    plan = HotfixPlan(
        prior=_prior(),
        regression_fixture_id="synthetic-regression-fixture-v1",
        regression_fixture_digest=SHA_A,
        affected_versions=("1.0.0rc1",),
        affected_attempt_ids=("old-attempt-a",),
        affected_calculation_ids=("old-calculation-a",),
        affected_report_ids=("old-report-a",),
        branch_name="hotfix/1.0.1",
        patch_version="1.0.1",
        required_gates=tuple(HotfixGate),
        withdrawal_decision=WithdrawalDecision.WITHDRAW_FROM_USE,
        withdrawal_reason="risk-values-invalid-for-affected-version",
        corrected_results=(_result(),),
    )

    assert plan.required_gates == tuple(HotfixGate)
    assert plan.affected_versions == ("1.0.0rc1",)
    assert plan.corrected_results[0].new_calculation_id == "new-calculation-a"
    assert plan.hotfix_plan_id == canonical_sha256_id(plan.identity_payload())


def test_hotfix_rejects_missing_gate_same_version_and_unmapped_result() -> None:
    arguments = dict(
        prior=_prior(),
        regression_fixture_id="synthetic-regression-fixture-v1",
        regression_fixture_digest=SHA_A,
        affected_versions=("1.0.0rc1",),
        affected_attempt_ids=("old-attempt-a",),
        affected_calculation_ids=("old-calculation-a",),
        affected_report_ids=("old-report-a",),
        branch_name="hotfix/1.0.1",
        patch_version="1.0.1",
        required_gates=tuple(HotfixGate),
        withdrawal_decision=WithdrawalDecision.RETAIN_WITH_WARNING,
        withdrawal_reason="historical-only-not-current-advice",
        corrected_results=(_result(),),
    )
    missing_gate = dict(arguments)
    missing_gate["required_gates"] = tuple(HotfixGate)[:-1]
    with pytest.raises(ReleaseDrillError, match="RELEASE_HOTFIX_GATE_SET_INCOMPLETE"):
        HotfixPlan(**cast(Any, missing_gate))
    same_version = dict(arguments)
    same_version["patch_version"] = "1.0.0rc1"
    same_version["branch_name"] = "hotfix/1.0.0rc1"
    with pytest.raises(ReleaseDrillError, match="RELEASE_HOTFIX_PATCH_INVALID"):
        HotfixPlan(**cast(Any, same_version))
    non_monotonic = dict(arguments)
    non_monotonic["patch_version"] = "1.0.0"
    non_monotonic["branch_name"] = "hotfix/1.0.0"
    with pytest.raises(ReleaseDrillError, match="RELEASE_HOTFIX_PATCH_INVALID"):
        HotfixPlan(**cast(Any, non_monotonic))
    cross_minor = dict(arguments)
    cross_minor["patch_version"] = "1.1.0"
    cross_minor["branch_name"] = "hotfix/1.1.0"
    with pytest.raises(ReleaseDrillError, match="RELEASE_HOTFIX_PATCH_INVALID"):
        HotfixPlan(**cast(Any, cross_minor))


def test_risk_limitations_review_bytes_are_strict_canonical_and_identity_bound() -> None:
    review = RiskLimitationsReview(
        records=(
            RiskRecord(
                risk_id="a-risk",
                severity=RiskSeverity.LOW,
                disposition=RiskDisposition.RESOLVED,
                evidence_digest=SHA_A,
            ),
            RiskRecord(
                risk_id="b-risk",
                severity=RiskSeverity.MEDIUM,
                disposition=RiskDisposition.ACCEPTED_UNDER_D123,
                evidence_digest=SHA_A,
            ),
        ),
        limitation_ids=("B-M7-01", "B-M7-08"),
    )
    content = review.canonical_bytes()
    assert parse_risk_limitations_review(content) == review

    duplicate = content.replace(b'{"contract_id":', b'{"contract_id":"duplicate","contract_id":', 1)
    nonfinite = content.replace(b'"limitation_ids":', b'"unexpected":NaN,"limitation_ids":', 1)
    unknown = json.loads(content)
    unknown["unexpected"] = True
    reordered = json.loads(content)
    reordered["records"].reverse()
    reordered_identity = dict(reordered)
    reordered_identity.pop("review_id")
    reordered["review_id"] = canonical_sha256_id(reordered_identity)
    unknown_enum = json.loads(content)
    unknown_enum["records"][0]["severity"] = "URGENT"
    enum_identity = dict(unknown_enum)
    enum_identity.pop("review_id")
    unknown_enum["review_id"] = canonical_sha256_id(enum_identity)
    tampered_identity = json.loads(content)
    tampered_identity["review_id"] = SHA_A

    for attacked in (
        duplicate,
        nonfinite,
        canonical_json_bytes(unknown),
        canonical_json_bytes(reordered),
        canonical_json_bytes(unknown_enum),
        canonical_json_bytes(tampered_identity),
    ):
        with pytest.raises(ReleaseDrillError):
            parse_risk_limitations_review(attacked)


def test_milestone_audit_report_parses_findings_and_derives_open_counts() -> None:
    package_id = canonical_sha256_id({"package": "pre-audit"})
    candidate_id = canonical_sha256_id({"candidate": "exact"})
    findings = (
        MilestoneAuditFinding(
            sequence_number=1,
            finding_id="critical-resolved",
            severity=RiskSeverity.CRITICAL,
            disposition=AuditFindingDisposition.RESOLVED,
            evidence_digest=SHA_A,
        ),
        MilestoneAuditFinding(
            sequence_number=2,
            finding_id="high-open",
            severity=RiskSeverity.HIGH,
            disposition=AuditFindingDisposition.OPEN,
            evidence_digest=SHA_A,
        ),
    )
    report = MilestoneAuditReport(
        candidate_binding_id=candidate_id,
        audit_package_id=package_id,
        auditor_id="independent-auditor-v1",
        auditor_identity_digest=SHA_A,
        recommendation=AuditRecommendation.FAIL,
        findings=findings,
    )
    parsed = parse_milestone_audit_report(report.canonical_bytes())
    assert parsed == report
    assert parsed.open_critical_finding_count == 0
    assert parsed.open_high_finding_count == 1


def test_milestone_audit_report_rejects_counts_bad_order_enums_and_identity_claims() -> None:
    finding = MilestoneAuditFinding(
        sequence_number=1,
        finding_id="accepted-limitation",
        severity=RiskSeverity.MEDIUM,
        disposition=AuditFindingDisposition.ACCEPTED_UNDER_D123,
        evidence_digest=SHA_A,
    )
    report = MilestoneAuditReport(
        candidate_binding_id=canonical_sha256_id({"candidate": "exact"}),
        audit_package_id=canonical_sha256_id({"package": "pre-audit"}),
        auditor_id="independent-auditor-v1",
        auditor_identity_digest=SHA_A,
        recommendation=AuditRecommendation.PASS_WITH_LIMITATIONS,
        findings=(finding,),
    )
    content = report.canonical_bytes()
    duplicate = content.replace(
        b'{"audit_package_id":', b'{"audit_package_id":"x","audit_package_id":', 1
    )
    nonfinite = content.replace(b'"findings":', b'"open_high_finding_count":NaN,"findings":', 1)
    claimed_count = json.loads(content)
    claimed_count["high_finding_count"] = 0
    bad_sequence = json.loads(content)
    bad_sequence["findings"][0]["sequence_number"] = 2
    sequence_identity = dict(bad_sequence)
    sequence_identity.pop("report_id")
    bad_sequence["report_id"] = canonical_sha256_id(sequence_identity)
    bad_enum = json.loads(content)
    bad_enum["findings"][0]["disposition"] = "IGNORED"
    enum_identity = dict(bad_enum)
    enum_identity.pop("report_id")
    bad_enum["report_id"] = canonical_sha256_id(enum_identity)
    bad_identity = json.loads(content)
    bad_identity["report_id"] = SHA_A

    for attacked in (
        duplicate,
        nonfinite,
        canonical_json_bytes(claimed_count),
        canonical_json_bytes(bad_sequence),
        canonical_json_bytes(bad_enum),
        canonical_json_bytes(bad_identity),
    ):
        with pytest.raises(ReleaseDrillError):
            parse_milestone_audit_report(attacked)


def test_audit_package_is_exact_candidate_bound_complete_and_synthetic_ineligible(
    tmp_path: Path,
) -> None:
    preflight = _bound_preflight(tmp_path)
    assert preflight.candidate_binding is not None
    package = _audit_package(preflight)
    assert tuple(item.kind for item in package.items) == tuple(AuditPackageKind)
    assert package.candidate_binding_id == preflight.candidate_binding.candidate_binding_id
    assert package.audit_package_id == canonical_sha256_id(package.identity_payload())
    assert not package.eligible
    with pytest.raises(ReleaseDrillError, match="RELEASE_AUDIT_PACKAGE_INCOMPLETE"):
        AuditPackage(preflight=preflight, items=package.items[:-1])
    wrong = AuditPackageItem(
        kind=package.items[0].kind,
        evidence_reference=package.items[0].evidence_reference,
        evidence_digest="sha256-" + "f" * 64,
    )
    with pytest.raises(ReleaseDrillError, match="RELEASE_AUDIT_PACKAGE_BINDING_INVALID"):
        AuditPackage(
            preflight=preflight,
            items=(wrong, *package.items[1:]),
            content_by_reference=package.content_by_reference,
        )
    inventory = {
        item.relative_path: item.content_digest
        for item in preflight.candidate_binding.file_inventory
    }
    wrong_path = "source-and-lock/lock-gate.v1.json"
    substituted = AuditPackageItem(
        kind=package.items[0].kind,
        evidence_reference=wrong_path,
        evidence_digest=inventory[wrong_path],
    )
    with pytest.raises(ReleaseDrillError, match="RELEASE_AUDIT_PACKAGE_BINDING_INVALID"):
        AuditPackage(
            preflight=preflight,
            items=(substituted, *package.items[1:]),
            content_by_reference=package.content_by_reference,
        )


def test_retained_audit_package_roundtrips_exact_original_without_preflight(
    tmp_path: Path,
) -> None:
    preflight = _bound_preflight(tmp_path)
    assert preflight.candidate_binding is not None
    package = _audit_package(preflight)

    retained = parse_retained_audit_package(
        package.canonical_bytes(),
        content_by_reference=package.content_by_reference,
        candidate_binding=preflight.candidate_binding,
    )

    assert type(retained) is RetainedAuditPackage
    assert retained.canonical_bytes() == package.canonical_bytes()
    assert retained.items == package.items
    assert retained.audit_package_id == package.audit_package_id
    assert retained.pre_audit_snapshot_id == package.pre_audit_snapshot_id
    assert retained.risk_review == package.risk_review
    assert retained.final_candidate_binding is preflight.candidate_binding

    different_retained_binding = json.loads(package.canonical_bytes())
    different_retained_binding["candidate_binding_id"] = canonical_sha256_id(
        {"retained": "pre-audit"}
    )
    different_identity = dict(different_retained_binding)
    different_identity.pop("audit_package_id")
    different_retained_binding["audit_package_id"] = canonical_sha256_id(different_identity)
    parsed_different = parse_retained_audit_package(
        canonical_json_bytes(different_retained_binding),
        content_by_reference=package.content_by_reference,
        candidate_binding=preflight.candidate_binding,
    )
    assert parsed_different.candidate_binding_id != preflight.candidate_binding.candidate_binding_id


def test_machine_suite_audit_input_is_explicitly_blocked_and_source_bound() -> None:
    source_commit = "a" * 40
    content = _audit_contents(source_commit, b"a")[_AUDIT_PATHS[AuditPackageKind.FULL_SUITE_OUTPUT]]
    assert drills_module._parse_machine_suite(
        content,
        source_commit=source_commit,
    ).startswith("sha256-")

    for field, value in (
        ("semantic_pass", True),
        ("eligible", True),
        ("reason_code", "PASSED"),
        ("source_commit", "b" * 40),
        ("command_id", "PYTEST_CALLER_SELECTED_SUBSET"),
    ):
        attacked = json.loads(content)
        attacked[field] = value
        identity = dict(attacked)
        identity.pop("suite_id")
        attacked["suite_id"] = canonical_sha256_id(identity)
        with pytest.raises(ReleaseDrillError, match="RELEASE_AUDIT_PACKAGE_CONTENT_INVALID"):
            drills_module._parse_machine_suite(
                canonical_json_bytes(attacked),
                source_commit=source_commit,
            )


def test_retained_audit_package_rejects_nonexact_record_items_content_and_ids(
    tmp_path: Path,
) -> None:
    preflight = _bound_preflight(tmp_path)
    assert preflight.candidate_binding is not None
    package = _audit_package(preflight)
    content = package.canonical_bytes()

    def sealed(mutated: dict[str, Any]) -> bytes:
        identity = dict(mutated)
        identity.pop("audit_package_id", None)
        mutated["audit_package_id"] = canonical_sha256_id(identity)
        return canonical_json_bytes(mutated)

    duplicate = content.replace(
        b'{"audit_package_id":',
        b'{"audit_package_id":"x","audit_package_id":',
        1,
    )
    noncanonical = json.dumps(json.loads(content), indent=2).encode()

    wrong_item = json.loads(content)
    wrong_item["items"][0], wrong_item["items"][1] = (
        wrong_item["items"][1],
        wrong_item["items"][0],
    )

    wrong_path = json.loads(content)
    wrong_path["items"][0]["evidence_reference"] = "audit/input/substitute.v1.json"
    path_identity = dict(wrong_path["items"][0])
    path_identity.pop("evidence_id")
    wrong_path["items"][0]["evidence_id"] = canonical_sha256_id(path_identity)

    wrong_digest = json.loads(content)
    wrong_digest["items"][0]["evidence_digest"] = SHA_A
    digest_identity = dict(wrong_digest["items"][0])
    digest_identity.pop("evidence_id")
    wrong_digest["items"][0]["evidence_id"] = canonical_sha256_id(digest_identity)

    wrong_snapshot = json.loads(content)
    wrong_snapshot["pre_audit_snapshot_id"] = SHA_A

    wrong_package_id = json.loads(content)
    wrong_package_id["audit_package_id"] = SHA_A

    for attacked in (
        duplicate,
        noncanonical,
        sealed(wrong_item),
        sealed(wrong_path),
        sealed(wrong_digest),
        sealed(wrong_snapshot),
        canonical_json_bytes(wrong_package_id),
    ):
        with pytest.raises(ReleaseDrillError):
            parse_retained_audit_package(
                attacked,
                content_by_reference=package.content_by_reference,
                candidate_binding=preflight.candidate_binding,
            )

    wrong_content = dict(package.content_by_reference)
    wrong_content[_AUDIT_PATHS[AuditPackageKind.ORIGINAL_REQUEST]] = canonical_json_bytes(
        {"contract_id": AUDIT_ORIGINAL_REQUEST_V1}
    )
    with pytest.raises(ReleaseDrillError):
        parse_retained_audit_package(
            content,
            content_by_reference=wrong_content,
            candidate_binding=preflight.candidate_binding,
        )


def test_audit_package_requires_exact_bytes_and_rejects_wrong_kind_or_tampered_content(
    tmp_path: Path,
) -> None:
    preflight = _bound_preflight(tmp_path, name="valid")
    package = _audit_package(preflight)
    with pytest.raises(ReleaseDrillError, match="RELEASE_AUDIT_PACKAGE_CONTENT_MISSING"):
        AuditPackage(preflight=preflight, items=package.items)

    extra = dict(package.content_by_reference)
    extra["audit/input/unexpected.json"] = canonical_json_bytes({"unexpected": True})
    with pytest.raises(ReleaseDrillError, match="RELEASE_AUDIT_PACKAGE_CONTENT_MISSING"):
        AuditPackage(preflight=preflight, items=package.items, content_by_reference=extra)

    wrong_kind = _canonical_record(
        {
            "accepted": True,
            "contract_id": AUDIT_FOUNDATION_DECISIONS_V1,
            "decision_ids": ["D164"],
            "foundation_id": "not-an-original-request",
        },
        "record_id",
    )
    wrong_preflight = _bound_preflight(
        tmp_path,
        name="wrong-kind",
        audit_overrides={_AUDIT_PATHS[AuditPackageKind.ORIGINAL_REQUEST]: wrong_kind},
    )
    with pytest.raises(ReleaseDrillError, match="RELEASE_AUDIT_PACKAGE_CONTENT_INVALID"):
        _audit_package(wrong_preflight)

    tampered = canonical_json_bytes(
        {
            "contract_id": AUDIT_ORIGINAL_REQUEST_V1,
            "record_id": SHA_A,
            "request_text": "Tampered but manifest-bound request.",
        }
    )
    tampered_preflight = _bound_preflight(
        tmp_path,
        name="tampered",
        audit_overrides={_AUDIT_PATHS[AuditPackageKind.ORIGINAL_REQUEST]: tampered},
    )
    with pytest.raises(ReleaseDrillError, match="RELEASE_AUDIT_PACKAGE_CONTENT_INVALID"):
        _audit_package(tampered_preflight)

    false_suite = _canonical_record(
        {
            "collection_digest": SHA_A,
            "collected_count": 100,
            "command_id": "PYTEST_FULL_PROJECT_SUITE_V1",
            "contract_id": AUDIT_MACHINE_SUITE_V1,
            "eligible": False,
            "error_count": 0,
            "exit_code": 0,
            "failed_count": 0,
            "full_suite_check_evidence_id": SHA_A,
            "junit_digest": SHA_A,
            "passed_count": 100,
            "reason_code": FULL_SUITE_COLLECTION_AUTHORITY_UNAVAILABLE,
            "semantic_pass": False,
            "skipped_count": 2,
            "source_commit": "0" * 40,
        },
        "suite_id",
    )
    false_suite_preflight = _bound_preflight(
        tmp_path,
        name="false-suite",
        audit_overrides={_AUDIT_PATHS[AuditPackageKind.FULL_SUITE_OUTPUT]: false_suite},
    )
    with pytest.raises(ReleaseDrillError, match="RELEASE_AUDIT_PACKAGE_CONTENT_INVALID"):
        _audit_package(false_suite_preflight)

    wrong_reference_preflight = _bound_preflight(
        tmp_path,
        name="wrong-reference",
        audit_overrides={
            _AUDIT_PATHS[AuditPackageKind.REFERENCE_REPORT]: canonical_json_bytes(
                {"wrong_kind": True}
            )
        },
    )
    with pytest.raises(ReleaseDrillError, match="RELEASE_AUDIT_PACKAGE_CONTENT_INVALID"):
        _audit_package(wrong_reference_preflight)


def test_milestone_audit_evidence_rejects_cross_candidate_or_pre_audit_package_report(
    tmp_path: Path,
) -> None:
    first = _audit_package(_bound_preflight(tmp_path, name="first", variant=b"a"))
    second = _audit_package(_bound_preflight(tmp_path, name="second", variant=b"b"))
    report = _audit_report(first)

    with pytest.raises(ReleaseDrillError, match="RELEASE_MILESTONE_AUDIT_BINDING_INVALID"):
        MilestoneAuditEvidence(audit_package=second, report_bytes=report.canonical_bytes())


def test_audit_package_fails_closed_without_reference_owner_parser(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    preflight = _bound_preflight(tmp_path)
    monkeypatch.delattr(reference_module, "parse_release_reference_archive")
    with pytest.raises(ReleaseDrillError, match="RELEASE_AUDIT_PACKAGE_OWNER_PARSER_MISSING"):
        _audit_package(preflight)


def test_full_suite_and_audit_closure_are_derived_only_from_bound_preflight(
    tmp_path: Path,
) -> None:
    preflight = _bound_preflight(tmp_path)
    assert preflight.evidence is not None
    assert preflight.candidate_binding is not None
    full_suite = ClosureEvidence(preflight=preflight, gate=ReleaseReadinessGate.COMPONENTS)
    package = _audit_package(preflight)
    audit = MilestoneAuditEvidence(
        audit_package=package,
        report_bytes=_audit_report(package).canonical_bytes(),
    )
    assert (
        full_suite.bound_gate_evidence_id
        == preflight.evidence.record(ReleaseReadinessGate.COMPONENTS).bound_gate_evidence_id
    )
    assert (
        audit.candidate_binding_id
        == preflight.candidate_binding.candidate_binding_id
        == package.candidate_binding_id
    )
    assert audit.recommendation is AuditRecommendation.PASS
    assert audit.critical_finding_count == 0
    assert audit.high_finding_count == 0
    assert not full_suite.eligible
    assert not audit.eligible


def test_synthetic_bound_candidate_retains_preflight_and_derived_closure_blockers(
    tmp_path: Path,
) -> None:
    preflight = _bound_preflight(tmp_path)
    disposition = M7ReleaseDisposition(
        preflight=preflight,
        reproduction=_reproduction(),
        preservation=PreservationProof(before=_prior(), after=_prior()),
        risk_review=_risk_review(),
        audit_package=_audit_package(preflight),
    )
    assert disposition.blockers == tuple(item.value for item in preflight.blockers) + (
        M7ClosureBlocker.AUDIT_PACKAGE_INCOMPLETE.value,
        M7ClosureBlocker.FULL_SUITE_EVIDENCE_MISSING.value,
        M7ClosureBlocker.MILESTONE_AUDIT_EVIDENCE_MISSING.value,
    )
    assert disposition.full_suite is not None
    assert disposition.milestone_audit is None
    assert not disposition.candidate_eligible
    assert not disposition.milestone_closed
    assert not disposition.checkpoint_authorized
    assert not disposition.publication_complete


def test_unbound_preflight_and_missing_sources_are_derived_and_retained_exactly() -> None:
    preflight = _unbound_preflight(version_match=False, tag_present=False)
    disposition = M7ReleaseDisposition(
        preflight=preflight,
        reproduction=_reproduction(origin=DrillEvidenceOrigin.CONFIGURED_NOT_EXECUTED),
        preservation=None,
        risk_review=_risk_review(
            severity=RiskSeverity.HIGH, disposition=RiskDisposition.UNRESOLVED
        ),
        audit_package=None,
    )
    expected_preflight = (
        ReleaseReadinessBlocker.PACKAGE_VERSION_MISMATCH,
        ReleaseReadinessBlocker.EXACT_TAG_MISSING,
        ReleaseReadinessBlocker.TAG_RESOLUTION_MISMATCH,
        ReleaseReadinessBlocker.LOCK_EVIDENCE_MISSING,
        ReleaseReadinessBlocker.DISTRIBUTION_EVIDENCE_MISSING,
        ReleaseReadinessBlocker.COMPONENT_EVIDENCE_MISSING,
        ReleaseReadinessBlocker.MATRIX_EVIDENCE_MISSING,
        ReleaseReadinessBlocker.PROVIDER_EVIDENCE_MISSING,
        ReleaseReadinessBlocker.LEGAL_EVIDENCE_MISSING,
        ReleaseReadinessBlocker.INDEPENDENT_AUDIT_MISSING,
        ReleaseReadinessBlocker.LIMITATION_DISPOSITION_MISSING,
        ReleaseReadinessBlocker.PUBLICATION_EVIDENCE_MISSING,
    )
    assert preflight.blockers == expected_preflight
    assert disposition.blockers == tuple(item.value for item in expected_preflight) + (
        M7ClosureBlocker.CLEAN_REPRODUCTION_MISSING.value,
        M7ClosureBlocker.PRIOR_RELEASE_PRESERVATION_MISSING.value,
        M7ClosureBlocker.RISK_REVIEW_INCOMPLETE.value,
        M7ClosureBlocker.CRITICAL_OR_HIGH_FINDINGS.value,
        M7ClosureBlocker.AUDIT_PACKAGE_INCOMPLETE.value,
        M7ClosureBlocker.FULL_SUITE_EVIDENCE_MISSING.value,
        M7ClosureBlocker.MILESTONE_AUDIT_EVIDENCE_MISSING.value,
    )


@pytest.mark.parametrize("severity", (RiskSeverity.CRITICAL, RiskSeverity.HIGH))
def test_resolved_high_risk_removes_only_the_risk_blocker(
    tmp_path: Path,
    severity: RiskSeverity,
) -> None:
    risk_review = _risk_review(severity=severity, disposition=RiskDisposition.RESOLVED)
    preflight = _bound_preflight(
        tmp_path,
        audit_overrides={
            _AUDIT_PATHS[AuditPackageKind.RISK_AND_LIMITATIONS]: risk_review.canonical_bytes()
        },
    )
    result = M7ReleaseDisposition(
        preflight=preflight,
        reproduction=_reproduction(),
        preservation=PreservationProof(before=_prior(), after=_prior()),
        risk_review=risk_review,
        audit_package=_audit_package(preflight),
    )
    assert M7ClosureBlocker.CRITICAL_OR_HIGH_FINDINGS.value not in result.blockers
    assert not result.checkpoint_authorized


@pytest.mark.parametrize(
    "risk_disposition",
    (RiskDisposition.ACCEPTED_UNDER_D123, RiskDisposition.UNRESOLVED),
)
@pytest.mark.parametrize("severity", (RiskSeverity.CRITICAL, RiskSeverity.HIGH))
def test_accepted_or_unresolved_high_risk_blocks_checkpoint(
    tmp_path: Path,
    severity: RiskSeverity,
    risk_disposition: RiskDisposition,
) -> None:
    risk_review = _risk_review(severity=severity, disposition=risk_disposition)
    preflight = _bound_preflight(
        tmp_path,
        audit_overrides={
            _AUDIT_PATHS[AuditPackageKind.RISK_AND_LIMITATIONS]: risk_review.canonical_bytes()
        },
    )
    result = M7ReleaseDisposition(
        preflight=preflight,
        reproduction=_reproduction(),
        preservation=PreservationProof(before=_prior(), after=_prior()),
        risk_review=risk_review,
        audit_package=_audit_package(preflight),
    )
    assert M7ClosureBlocker.CRITICAL_OR_HIGH_FINDINGS.value in result.blockers
    assert not result.checkpoint_authorized


def test_caller_cannot_supply_fabricated_full_suite_or_audit_hashes(
    tmp_path: Path,
) -> None:
    preflight = _bound_preflight(tmp_path)
    constructor = cast(Any, M7ReleaseDisposition)
    with pytest.raises(TypeError):
        constructor(
            preflight=preflight,
            reproduction=_reproduction(),
            preservation=PreservationProof(before=_prior(), after=_prior()),
            risk_review=_risk_review(),
            audit_package=_audit_package(preflight),
            full_suite="sha256-" + "a" * 64,
            milestone_audit="sha256-" + "b" * 64,
        )


def test_cross_bundle_audit_package_replay_is_rejected(tmp_path: Path) -> None:
    first = _bound_preflight(tmp_path, name="first", variant=b"a")
    second = _bound_preflight(tmp_path, name="second", variant=b"b")
    with pytest.raises(ReleaseDrillError, match="RELEASE_AUDIT_PACKAGE_BINDING_INVALID"):
        M7ReleaseDisposition(
            preflight=second,
            reproduction=_reproduction(),
            preservation=PreservationProof(before=_prior(), after=_prior()),
            risk_review=_risk_review(),
            audit_package=_audit_package(first),
        )


def test_every_aggregate_identity_and_binding_fails_closed_after_direct_mutation(
    tmp_path: Path,
) -> None:
    expected = _reproduction_snapshot()
    reproduction = _reproduction()
    prior = _prior()
    preservation = PreservationProof(before=prior, after=_prior())
    rollback = RollbackPlan(
        prior=prior,
        reason="regression",
        affected_attempt_ids=("old-attempt-a",),
        affected_calculation_ids=("old-calculation-a",),
        affected_report_ids=("old-report-a",),
        regenerated_results=(_result(),),
    )
    hotfix = HotfixPlan(
        prior=prior,
        regression_fixture_id="synthetic-regression-fixture-v1",
        regression_fixture_digest=SHA_A,
        affected_versions=("1.0.0rc1",),
        affected_attempt_ids=("old-attempt-a",),
        affected_calculation_ids=("old-calculation-a",),
        affected_report_ids=("old-report-a",),
        branch_name="hotfix/1.0.1",
        patch_version="1.0.1",
        required_gates=tuple(HotfixGate),
        withdrawal_decision=WithdrawalDecision.WITHDRAW_FROM_USE,
        withdrawal_reason="affected-values-invalid",
        corrected_results=(_result(),),
    )
    risk = _risk_review()
    preflight = _bound_preflight(tmp_path)
    package = _audit_package(preflight)
    closure = ClosureEvidence(preflight=preflight, gate=ReleaseReadinessGate.COMPONENTS)
    audit = MilestoneAuditEvidence(
        audit_package=package,
        report_bytes=_audit_report(package).canonical_bytes(),
    )
    final = M7ReleaseDisposition(
        preflight=preflight,
        reproduction=_reproduction(),
        preservation=PreservationProof(before=_prior(), after=_prior()),
        risk_review=_risk_review(),
        audit_package=package,
    )
    aggregates = (
        (expected, "snapshot_id"),
        (reproduction, "reproduction_id"),
        (prior, "snapshot_id"),
        (preservation, "proof_id"),
        (rollback, "rollback_plan_id"),
        (hotfix, "hotfix_plan_id"),
        (risk, "review_id"),
        (final, "disposition_id"),
        (package, "audit_package_id"),
        (closure, "closure_record_id"),
        (audit, "audit_evidence_id"),
    )
    for aggregate, identity_field in aggregates:
        original = getattr(aggregate, identity_field)
        object.__setattr__(aggregate, identity_field, "sha256-" + "f" * 64)
        with pytest.raises(ReleaseDrillError):
            aggregate.canonical_payload()
        object.__setattr__(aggregate, identity_field, original)
    for aggregate, binding_field in (
        (package, "candidate_binding_id"),
        (closure, "bound_gate_evidence_id"),
        (final, "preflight_id"),
    ):
        original = getattr(aggregate, binding_field)
        object.__setattr__(aggregate, binding_field, "sha256-" + "e" * 64)
        with pytest.raises(ReleaseDrillError):
            aggregate.canonical_payload()
        object.__setattr__(aggregate, binding_field, original)


def test_drill_module_is_static_pure_and_has_no_mutating_or_external_imports() -> None:
    path = PROJECT_ROOT / "src/equity_risk_engine/release/drills.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported_roots = {
        alias.name.split(".", 1)[0]
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    forbidden_imports = {
        "sub" + "process",
        "os",
        "socket",
        "urllib",
        "requests",
        "httpx",
        "tiingo",
        "openfigi",
    }
    assert imported_roots.isdisjoint(forbidden_imports)

    forbidden_calls = {
        "unlink",
        "rmtree",
        "remove",
        "rename",
        "replace",
        "run",
        "Popen",
        "system",
        "connect",
        "request",
    }
    called_attributes = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert called_attributes.isdisjoint(forbidden_calls)
