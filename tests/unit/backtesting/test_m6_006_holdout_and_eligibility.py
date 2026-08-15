from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import pytest

from equity_risk_engine.backtesting.contracts import CandidateState, ExactSealedPackageReference
from equity_risk_engine.backtesting.evaluation import BacktestTerminalEvidence
from equity_risk_engine.backtesting.governance import (
    D065_GATE_ORDER,
    EXTERNAL_CONTROL_ORDER,
    PROMOTION_ASSESSMENT_POLICY_ID,
    AuditVerdict,
    CandidateControlAttestation,
    CandidateControlEvidence,
    ControlAttestationIssuer,
    ControlAttestationOutcome,
    ExternalControlKind,
    HoldoutLifecycle,
    HoldoutState,
    IndependentAuditAttestation,
    SourceBaselineAttestation,
    assess_all_candidates,
    create_holdout_draft,
    lock_holdout,
    open_and_spend_holdout,
)
from equity_risk_engine.backtesting.protocol import BacktestProtocolGraph, draft_backtest_protocol
from equity_risk_engine.domain.calculation import RunType
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.provenance import HistoryOrigin
from equity_risk_engine.domain.vocabulary import (
    AttemptStatus,
    HistoricalMode,
    PortfolioMode,
)
from tests.unit.backtesting.m6_006_fixtures import (
    digest,
    evaluation,
    package_reference,
    protocol,
    terminal_evidence,
)


def _spent_holdout() -> tuple[BacktestProtocolGraph, HoldoutLifecycle]:
    locked = protocol(strict_forward=True)
    draft = draft_backtest_protocol(
        start_date=date(2026, 1, 5),
        end_date=date(2026, 1, 5),
        portfolio_mode=PortfolioMode.HISTORICAL_SNAPSHOT_SCHEDULE,
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        history_origin=HistoryOrigin.ENGINE_ARCHIVED_VINTAGE,
        provider_vintage_domain_id=digest(2),
        semantic_root_seed=41,
    )
    lifecycle = create_holdout_draft(
        draft,
        created_at=datetime(2025, 11, 30, tzinfo=UTC),
    )
    lifecycle = lock_holdout(lifecycle, draft, locked)
    return locked, open_and_spend_holdout(
        lifecycle,
        locked,
        opened_at=datetime(2025, 12, 2, tzinfo=UTC),
    )


def _controls(
    locked: BacktestProtocolGraph,
    reference: ExactSealedPackageReference,
    baseline: SourceBaselineAttestation,
    audit: IndependentAuditAttestation,
) -> tuple[CandidateControlEvidence, ...]:
    issuers = {
        ExternalControlKind.CLEAN_ACCEPTED_SOURCE: ControlAttestationIssuer.SOURCE_BASELINE,
        ExternalControlKind.NO_UNRESOLVED_CORE_FAILURE: (
            ControlAttestationIssuer.SEALED_EVIDENCE_EVALUATOR
        ),
        ExternalControlKind.NO_INELIGIBLE_FALLBACK_OR_STALE_FIT: (
            ControlAttestationIssuer.SEALED_EVIDENCE_EVALUATOR
        ),
        ExternalControlKind.REQUIRED_OUTPUTS_AND_CONTRIBUTIONS: (
            ControlAttestationIssuer.SEALED_EVIDENCE_EVALUATOR
        ),
        ExternalControlKind.NUMERICAL_UNCERTAINTY_AND_CONVERGENCE: (
            ControlAttestationIssuer.NUMERICAL_VALIDATOR
        ),
        ExternalControlKind.NO_PREVENTABLE_REQUIRED_TEST_GAP: (
            ControlAttestationIssuer.TEST_QUALIFICATION_AUDITOR
        ),
        ExternalControlKind.INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL: (
            ControlAttestationIssuer.INDEPENDENT_AUDITOR
        ),
        ExternalControlKind.MATERIAL_STATISTICAL_CONCERN: (
            ControlAttestationIssuer.SEALED_EVIDENCE_EVALUATOR
        ),
    }
    output: list[CandidateControlEvidence] = []
    for index, row in enumerate(locked.lock_spec.candidate_registry):
        fitted_configuration_identity = digest(500 + index)
        attestations = tuple(
            CandidateControlAttestation(
                horizon_sessions=row.horizon_sessions,
                model_id=row.model_id,
                model_configuration_id=row.model_configuration_id,
                fitted_configuration_identity=fitted_configuration_identity,
                model_semantic_version=row.model_semantic_version,
                evaluation_method=row.evaluation_method.value,
                evidence_or_attestation_id=(
                    baseline.attestation_id
                    if kind is ExternalControlKind.CLEAN_ACCEPTED_SOURCE
                    else audit.attestation_id
                    if kind is ExternalControlKind.INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL
                    else reference.package_logical_digest
                ),
                issuer=issuers[kind],
                control_kind=kind,
                evaluation_instant=audit.audited_at,
                outcome=ControlAttestationOutcome.SATISFIED,
            )
            for kind in EXTERNAL_CONTROL_ORDER
        )
        output.append(
            CandidateControlEvidence(
                horizon_sessions=row.horizon_sessions,
                model_id=row.model_id,
                model_configuration_id=row.model_configuration_id,
                fitted_configuration_identity=fitted_configuration_identity,
                model_semantic_version=row.model_semantic_version,
                evaluation_method=row.evaluation_method.value,
                attestations=attestations,
            )
        )
    return tuple(output)


def _assessment_inputs(
    locked: BacktestProtocolGraph,
) -> tuple[
    BacktestTerminalEvidence,
    ExactSealedPackageReference,
    SourceBaselineAttestation,
    IndependentAuditAttestation,
]:
    evidence = terminal_evidence(evaluation(locked))
    reference = package_reference(
        RunType.BACKTEST_EVIDENCE,
        calculation_id=evidence.calculation.calculation_id,
        schema_name="backtest-evidence",
        suffix=400,
        status=AttemptStatus.COMPLETED_WITH_WARNINGS,
    )
    baseline = SourceBaselineAttestation(
        commit_id="accepted-commit",
        code_source_id=locked.calculation.code_source_id,
        configuration_id=locked.calculation.configuration_id,
        clean=True,
        accepted=True,
    )
    audit = IndependentAuditAttestation(
        audit_id="independent-audit-1",
        evidence_calculation_id=reference.calculation_id,
        evidence_attempt_id=reference.attempt_id,
        evidence_package_logical_digest=reference.package_logical_digest,
        audited_at=evidence.calculation.as_of_timestamp + timedelta(seconds=1),
        verdict=AuditVerdict.PASS,
        unresolved_critical_count=0,
        unresolved_high_count=0,
    )
    return evidence, reference, baseline, audit


def test_holdout_open_and_spend_is_atomic_one_way_and_protocol_bound() -> None:
    locked, spent = _spent_holdout()
    assert spent.state is HoldoutState.SPENT
    assert tuple(row.state for row in spent.events) == tuple(HoldoutState)
    assert spent.events[-2].event_at == spent.events[-1].event_at

    with pytest.raises(ValueError, match="BACKTEST_HOLDOUT_ALREADY_SPENT"):
        open_and_spend_holdout(spent, locked, opened_at=datetime(2025, 12, 3, tzinfo=UTC))
    changed = protocol(strict_forward=True, provider_vintage_domain_id=digest(99))
    with pytest.raises(ValueError, match="BACKTEST_HOLDOUT_ALREADY_SPENT"):
        open_and_spend_holdout(spent, changed, opened_at=datetime(2025, 12, 3, tzinfo=UTC))


def test_draft_is_not_publishable_and_lock_commits_the_complete_preimage() -> None:
    draft = draft_backtest_protocol(
        start_date=date(2026, 1, 5),
        end_date=date(2026, 1, 5),
        portfolio_mode=PortfolioMode.HISTORICAL_SNAPSHOT_SCHEDULE,
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        history_origin=HistoryOrigin.ENGINE_ARCHIVED_VINTAGE,
        provider_vintage_domain_id=digest(2),
        semantic_root_seed=41,
    )
    assert not hasattr(draft, "calculation")
    assert not hasattr(draft, "canonical_payload")

    locked = protocol(strict_forward=True)
    parameters = json.loads(locked.calculation.calculation_parameters_json)
    assert parameters["holdout_state"] == "LOCKED"
    assert parameters["lock_spec"] == locked.lock_spec.canonical_payload()
    assert set(parameters["lock_spec"]) == {
        "accepted_limitation_codes",
        "allowed_outcomes",
        "bootstrap_policy_ids",
        "candidate_registry",
        "currency",
        "dependency_lock_id",
        "forecast_mode",
        "multiplicity_policy_id",
        "numerical_execution_profile_id",
        "comparison_registry",
        "promotion_gate_policy_id",
        "promotion_minimum_observations",
        "promotion_target_observations",
        "provider_id",
        "provider_policy_id",
        "realization_policy_ids",
        "regime_policy_id",
        "retail_portfolio_scope_id",
        "scoring_policy_id",
    }
    candidates = parameters["lock_spec"]["candidate_registry"]
    assert len(candidates) == 6
    assert all(
        set(candidate)
        == {
            "evaluation_method",
            "horizon_sessions",
            "model_configuration_id",
            "model_family",
            "model_id",
            "model_semantic_version",
            "role",
        }
        for candidate in candidates
    )


def test_d144_assessment_has_six_rows_exact_gates_and_no_human_state() -> None:
    locked, spent = _spent_holdout()
    evidence, reference, baseline, audit = _assessment_inputs(locked)
    result = assess_all_candidates(
        locked,
        spent,
        evidence=evidence,
        evidence_reference=reference,
        control_evidence=_controls(locked, reference, baseline, audit),
        source_baseline=baseline,
        independent_audit=audit,
        assessed_at=audit.audited_at + timedelta(seconds=1),
        code_source_id="assessment-code",
        configuration_id="assessment-configuration",
    )

    assert result.calculation.run_type is RunType.BACKTEST_PROMOTION_ASSESSMENT
    assert PROMOTION_ASSESSMENT_POLICY_ID in result.calculation.calculation_parameters_json
    assert len(result.rows) == 6
    assert all(
        tuple(gate.gate for gate in row.gate_results) == D065_GATE_ORDER for row in result.rows
    )
    assert all(row.runtime_promotion_permitted is False for row in result.rows)
    assert all(
        row.candidate_state is CandidateState.INSUFFICIENT_EVIDENCE
        for row in result.rows
        if row.horizon_sessions == 1
    )
    assert all(
        row.candidate_state is CandidateState.INELIGIBLE_EVIDENCE_MODE
        for row in result.rows
        if row.horizon_sessions == 10
    )
    assert set(CandidateState) == {
        CandidateState.NOT_EVALUATED,
        CandidateState.INELIGIBLE_CONTROL_FAILURE,
        CandidateState.INELIGIBLE_EVIDENCE_MODE,
        CandidateState.INSUFFICIENT_EVIDENCE,
        CandidateState.EVIDENCE_ELIGIBLE_WITH_MATERIAL_CONCERNS,
        CandidateState.ELIGIBLE_FOR_OWNER_REVIEW,
    }


def test_assessment_rejects_failed_reference_wrong_audit_and_partial_evidence() -> None:
    locked, spent = _spent_holdout()
    evidence, reference, baseline, audit = _assessment_inputs(locked)
    failed_reference = package_reference(
        RunType.BACKTEST_EVIDENCE,
        calculation_id=evidence.calculation.calculation_id,
        schema_name="backtest-evidence",
        suffix=401,
        status=AttemptStatus.FAILED,
    )
    common = {
        "control_evidence": _controls(locked, reference, baseline, audit),
        "source_baseline": baseline,
        "assessed_at": audit.audited_at + timedelta(seconds=1),
        "code_source_id": "assessment-code",
        "configuration_id": "assessment-configuration",
    }
    with pytest.raises(ValueError, match="PROMOTION_ASSESSMENT_INVALID"):
        assess_all_candidates(
            locked,
            spent,
            evidence=evidence,
            evidence_reference=failed_reference,
            independent_audit=audit,
            **common,
        )

    wrong_audit = IndependentAuditAttestation(
        audit_id="wrong-evidence-audit",
        evidence_calculation_id=reference.calculation_id,
        evidence_attempt_id=reference.attempt_id,
        evidence_package_logical_digest=digest(999),
        audited_at=audit.audited_at,
        verdict=AuditVerdict.PASS,
        unresolved_critical_count=0,
        unresolved_high_count=0,
    )
    with pytest.raises(ValueError, match="PROMOTION_ASSESSMENT_INVALID"):
        assess_all_candidates(
            locked,
            spent,
            evidence=evidence,
            evidence_reference=reference,
            independent_audit=wrong_audit,
            **common,
        )

    partial = terminal_evidence(evaluation(locked, failed_forecast_horizon=10))
    partial_reference = package_reference(
        RunType.BACKTEST_EVIDENCE,
        calculation_id=partial.calculation.calculation_id,
        schema_name="backtest-evidence",
        suffix=402,
        status=AttemptStatus.PARTIAL,
    )
    partial_audit = IndependentAuditAttestation(
        audit_id="partial-audit",
        evidence_calculation_id=partial_reference.calculation_id,
        evidence_attempt_id=partial_reference.attempt_id,
        evidence_package_logical_digest=partial_reference.package_logical_digest,
        audited_at=partial.calculation.as_of_timestamp + timedelta(seconds=1),
        verdict=AuditVerdict.PASS,
        unresolved_critical_count=0,
        unresolved_high_count=0,
    )
    with pytest.raises(ValueError, match="PROMOTION_ASSESSMENT_INVALID"):
        assess_all_candidates(
            locked,
            spent,
            evidence=partial,
            evidence_reference=partial_reference,
            independent_audit=partial_audit,
            **{**common, "assessed_at": partial_audit.audited_at + timedelta(seconds=1)},
        )


def test_d151_control_attestations_reject_missing_duplicate_scope_digest_and_source() -> None:
    locked, spent = _spent_holdout()
    evidence, reference, baseline, audit = _assessment_inputs(locked)
    controls = _controls(locked, reference, baseline, audit)
    first = controls[0]

    with pytest.raises(ValueError, match="PROMOTION_CONTROL_EVIDENCE_INVALID"):
        CandidateControlEvidence(
            horizon_sessions=first.horizon_sessions,
            model_id=first.model_id,
            model_configuration_id=first.model_configuration_id,
            fitted_configuration_identity=first.fitted_configuration_identity,
            model_semantic_version=first.model_semantic_version,
            evaluation_method=first.evaluation_method,
            attestations=first.attestations[:-1],
        )
    with pytest.raises(ValueError, match="PROMOTION_CONTROL_EVIDENCE_INVALID"):
        CandidateControlEvidence(
            horizon_sessions=first.horizon_sessions,
            model_id=first.model_id,
            model_configuration_id=first.model_configuration_id,
            fitted_configuration_identity=first.fitted_configuration_identity,
            model_semantic_version=first.model_semantic_version,
            evaluation_method=first.evaluation_method,
            attestations=(first.attestations[0], *first.attestations[:-1]),
        )

    tampered_controls = list(controls)
    object.__setattr__(
        tampered_controls[0].attestations[1],
        "canonical_digest",
        digest(999),
    )
    with pytest.raises(ValueError, match="PROMOTION_ASSESSMENT_INVALID"):
        assess_all_candidates(
            locked,
            spent,
            evidence=evidence,
            evidence_reference=reference,
            control_evidence=tuple(tampered_controls),
            source_baseline=baseline,
            independent_audit=audit,
            assessed_at=audit.audited_at + timedelta(seconds=1),
            code_source_id="assessment-code",
            configuration_id="assessment-configuration",
        )

    unrecognized_controls = list(_controls(locked, reference, baseline, audit))
    unrecognized = unrecognized_controls[0].attestations[1]
    object.__setattr__(unrecognized, "evidence_or_attestation_id", digest(998))
    unrecognized_payload = unrecognized.canonical_payload()
    unrecognized_payload.pop("canonical_digest")
    object.__setattr__(
        unrecognized,
        "canonical_digest",
        canonical_sha256_id(unrecognized_payload),
    )
    with pytest.raises(ValueError, match="PROMOTION_ASSESSMENT_INVALID"):
        assess_all_candidates(
            locked,
            spent,
            evidence=evidence,
            evidence_reference=reference,
            control_evidence=tuple(unrecognized_controls),
            source_baseline=baseline,
            independent_audit=audit,
            assessed_at=audit.audited_at + timedelta(seconds=1),
            code_source_id="assessment-code",
            configuration_id="assessment-configuration",
        )

    candidate = locked.lock_spec.candidate_registry[0]
    wrong_scope = tuple(
        CandidateControlAttestation(
            horizon_sessions=candidate.horizon_sessions,
            model_id=candidate.model_id,
            model_configuration_id=candidate.model_configuration_id,
            fitted_configuration_identity=digest(700),
            model_semantic_version="9.9.9",
            evaluation_method=candidate.evaluation_method.value,
            evidence_or_attestation_id=(
                baseline.attestation_id
                if kind is ExternalControlKind.CLEAN_ACCEPTED_SOURCE
                else audit.attestation_id
                if kind is ExternalControlKind.INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL
                else reference.package_logical_digest
            ),
            issuer={
                ExternalControlKind.CLEAN_ACCEPTED_SOURCE: (
                    ControlAttestationIssuer.SOURCE_BASELINE
                ),
                ExternalControlKind.NO_UNRESOLVED_CORE_FAILURE: (
                    ControlAttestationIssuer.SEALED_EVIDENCE_EVALUATOR
                ),
                ExternalControlKind.NO_INELIGIBLE_FALLBACK_OR_STALE_FIT: (
                    ControlAttestationIssuer.SEALED_EVIDENCE_EVALUATOR
                ),
                ExternalControlKind.REQUIRED_OUTPUTS_AND_CONTRIBUTIONS: (
                    ControlAttestationIssuer.SEALED_EVIDENCE_EVALUATOR
                ),
                ExternalControlKind.NUMERICAL_UNCERTAINTY_AND_CONVERGENCE: (
                    ControlAttestationIssuer.NUMERICAL_VALIDATOR
                ),
                ExternalControlKind.NO_PREVENTABLE_REQUIRED_TEST_GAP: (
                    ControlAttestationIssuer.TEST_QUALIFICATION_AUDITOR
                ),
                ExternalControlKind.INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL: (
                    ControlAttestationIssuer.INDEPENDENT_AUDITOR
                ),
                ExternalControlKind.MATERIAL_STATISTICAL_CONCERN: (
                    ControlAttestationIssuer.SEALED_EVIDENCE_EVALUATOR
                ),
            }[kind],
            control_kind=kind,
            evaluation_instant=audit.audited_at,
            outcome=ControlAttestationOutcome.SATISFIED,
        )
        for kind in EXTERNAL_CONTROL_ORDER
    )
    substituted = CandidateControlEvidence(
        horizon_sessions=candidate.horizon_sessions,
        model_id=candidate.model_id,
        model_configuration_id=candidate.model_configuration_id,
        fitted_configuration_identity=digest(700),
        model_semantic_version="9.9.9",
        evaluation_method=candidate.evaluation_method.value,
        attestations=wrong_scope,
    )
    with pytest.raises(ValueError, match="PROMOTION_ASSESSMENT_INVALID"):
        assess_all_candidates(
            locked,
            spent,
            evidence=evidence,
            evidence_reference=reference,
            control_evidence=(substituted, *controls[1:]),
            source_baseline=baseline,
            independent_audit=audit,
            assessed_at=audit.audited_at + timedelta(seconds=1),
            code_source_id="assessment-code",
            configuration_id="assessment-configuration",
        )
