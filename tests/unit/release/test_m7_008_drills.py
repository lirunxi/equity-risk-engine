"""Focused M7-008 reproduction, rollback, hotfix, and closure drill tests."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any, cast

import pytest

from equity_risk_engine.domain.canonical import canonical_sha256_id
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
    PreservationProof,
    PriorReleaseSnapshot,
    RegeneratedResult,
    ReleaseDrillError,
    ReproductionObjectKind,
    RiskDisposition,
    RiskLimitationsReview,
    RiskRecord,
    RiskSeverity,
    RollbackPlan,
    WithdrawalDecision,
)
from equity_risk_engine.release.security import EvidenceExecution
from tests.unit.release import test_m7_007_bundle as bundle_fixtures

SHA_A = "sha256-" + "a" * 64
PROJECT_ROOT = Path(__file__).resolve().parents[3]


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


def _bound_preflight(
    tmp_path: Path, *, name: str = "candidate", variant: bytes = b"a"
) -> ReleasePreflight:
    workspace = tmp_path / name
    workspace.mkdir()
    root, commit = bundle_fixtures._clean_release_checkout(workspace)
    manifest, payloads, _, _, _ = bundle_fixtures._candidate_with_readiness(commit, variant=variant)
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
    return release_preflight(
        project_root=root,
        requested_version="1.0.0rc1",
        release_tag="v1.0.0-rc.1",
        source_commit=commit,
        bundle_root=destination.resolve(),
    )


_AUDIT_PATHS = {
    AuditPackageKind.ORIGINAL_REQUEST: "source-and-lock/evidence.json",
    AuditPackageKind.FOUNDATION_AND_DECISIONS: "source-and-lock/lock-consistency.json",
    AuditPackageKind.FINAL_DIFF: "source-and-lock/frozen-install.json",
    AuditPackageKind.FULL_SUITE_OUTPUT: "quality-gates/full-suite.json",
    AuditPackageKind.RELEASE_EVIDENCE: "quality-gates/release-readiness-evidence.v1.json",
    AuditPackageKind.BENCHMARK: "benchmark/evidence.json",
    AuditPackageKind.REFERENCE_REPORT: "reference-report/evidence.json",
    AuditPackageKind.RISK_AND_LIMITATIONS: "limitations/evidence.json",
}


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
        AuditPackage(preflight=preflight, items=(wrong, *package.items[1:]))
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
        AuditPackage(preflight=preflight, items=(substituted, *package.items[1:]))


def test_full_suite_and_audit_closure_are_derived_only_from_bound_preflight(
    tmp_path: Path,
) -> None:
    preflight = _bound_preflight(tmp_path)
    assert preflight.evidence is not None
    full_suite = ClosureEvidence(preflight=preflight, gate=ReleaseReadinessGate.COMPONENTS)
    audit = MilestoneAuditEvidence(preflight=preflight)
    assert (
        full_suite.bound_gate_evidence_id
        == preflight.evidence.record(ReleaseReadinessGate.COMPONENTS).bound_gate_evidence_id
    )
    assert (
        audit.closure.bound_gate_evidence_id
        == preflight.evidence.record(ReleaseReadinessGate.INDEPENDENT_AUDIT).bound_gate_evidence_id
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
    assert disposition.milestone_audit is not None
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
    preflight = _bound_preflight(tmp_path)
    result = M7ReleaseDisposition(
        preflight=preflight,
        reproduction=_reproduction(),
        preservation=PreservationProof(before=_prior(), after=_prior()),
        risk_review=_risk_review(severity=severity, disposition=RiskDisposition.RESOLVED),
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
    preflight = _bound_preflight(tmp_path)
    result = M7ReleaseDisposition(
        preflight=preflight,
        reproduction=_reproduction(),
        preservation=PreservationProof(before=_prior(), after=_prior()),
        risk_review=_risk_review(severity=severity, disposition=risk_disposition),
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
    audit = MilestoneAuditEvidence(preflight=preflight)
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
