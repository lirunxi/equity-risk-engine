"""Focused M7-006 sealed walk-forward and joined-reference evidence."""

from __future__ import annotations

import ast
import copy
import json
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from equity_risk_engine.domain.calculation import RunType
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.vocabulary import AttemptStatus
from equity_risk_engine.persistence.backtest_artifacts import (
    validate_backtest_evaluation_package,
    validate_backtest_evidence_package,
    validate_backtest_promotion_assessment_package,
    validate_backtest_protocol_package,
)
from equity_risk_engine.persistence.contracts import (
    ArtifactFile,
    SealedPackage,
    read_sealed_artifact,
)
from equity_risk_engine.persistence.retail_results import validate_retail_result_package
from equity_risk_engine.release.reference import (
    RELEASE_REFERENCE_EVIDENCE_V1,
    ReferencePackageRecord,
    ReleaseReferenceBuild,
    ReleaseReferenceError,
    build_release_reference_evidence,
    validate_reference_shareability,
    validate_release_reference_evidence,
)
from equity_risk_engine.reporting.joined_reviewer_report import (
    JOINED_REPORT_CONTEXT_PATH,
    JOINED_REPORT_HTML_PATH,
    JOINED_REPORT_RECONCILIATION_PATH,
)
from equity_risk_engine.valuation.retail import (
    HPL_1D_POLICY_ID,
    TOTAL_RETURN_10D_POLICY_ID,
)


@pytest.fixture(scope="module")
def reference() -> ReleaseReferenceBuild:
    return build_release_reference_evidence()


def _packages_by_run_type(
    reference: ReleaseReferenceBuild,
) -> dict[RunType, list[SealedPackage]]:
    output: dict[RunType, list[SealedPackage]] = {}
    for package in reference.package_map().values():
        from equity_risk_engine.persistence.contracts import read_sealed_calculation

        run_type = read_sealed_calculation(package).run_type
        output.setdefault(run_type, []).append(package)
    return output


def test_release_reference_source_has_no_test_package_import() -> None:
    source = Path("src/equity_risk_engine/release/reference.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported_modules = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    } | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }

    assert not any(module == "tests" or module.startswith("tests.") for module in imported_modules)
    assert "build_m4_reference_fixture" not in source
    assert "evaluate_m4_reference_models" not in source


def test_compact_current_risk_is_truthful_partial_and_release_ineligible(
    reference: ReleaseReferenceBuild,
) -> None:
    by_run_type = _packages_by_run_type(reference)
    current = by_run_type[RunType.DAILY_RISK][0]
    extension = validate_retail_result_package(current)

    assert current.attempt_status is AttemptStatus.PARTIAL
    assert current.result_envelope.failure_code is not None
    assert str(current.result_envelope.failure_code) == "TEN_SESSION_REQUIRED_PAIR_INCOMPLETE"
    assert extension.context["historical_mode"] == "RECONSTRUCTED_RESEARCH"
    assert reference.evidence.release_eligible is False
    assert reference.evidence.limitation_codes == (
        "CURRENT_RISK_PARTIAL",
        "RECONSTRUCTED_RESEARCH_NOT_PROMOTION_ELIGIBLE",
        "SYNTHETIC_REFERENCE_ONLY",
    )


def test_complete_terminal_one_and_ten_session_evidence_is_separate_and_closed(
    reference: ReleaseReferenceBuild,
) -> None:
    by_run_type = _packages_by_run_type(reference)
    protocol = validate_backtest_protocol_package(by_run_type[RunType.BACKTEST_PROTOCOL][0])
    evaluation = validate_backtest_evaluation_package(
        by_run_type[RunType.BACKTEST_EVALUATION_SNAPSHOT][0]
    )
    evidence = validate_backtest_evidence_package(reference.terminal_evidence_package)
    protocol_document = protocol.document("backtest-protocol")
    evaluation_document = evaluation.document("backtest-evaluation")
    evidence_document = evidence.document("backtest-evidence")

    schedule = protocol.table("schedule").rows
    assert [(row["horizon_sessions"], row["expected_schedule_index"]) for row in schedule] == [
        (1, 0),
        (10, 0),
    ]
    assert protocol_document["realization_policy_ids"] == [
        HPL_1D_POLICY_ID,
        TOTAL_RETURN_10D_POLICY_ID,
    ]
    assert len(by_run_type[RunType.HPL_REALIZATION]) == 1
    assert len(by_run_type[RunType.TOTAL_RETURN_REALIZATION]) == 1
    assert evaluation_document["status"] == "COMPLETE"
    assert evaluation_document["pending_row_count"] == 0
    assert evaluation_document["terminal_failed_row_count"] == 0
    assert evaluation_document["included_row_count"] == 16

    common = evaluation_document["common_schedules"]
    assert [row["horizon_sessions"] for row in common] == [1, 10]
    assert all(row["scheduled_indices"] == [0] for row in common)
    assert all(row["complete_indices"] == [0] for row in common)
    assert all(row["gap_count"] == 0 for row in common)
    assert evidence_document["one_session_common_schedule"] == common[0]
    assert evidence_document["promotion_sample_eligible"] is False

    ten = evidence_document["ten_session_evidence"]
    assert [row["confidence_level"] for row in ten] == [0.975, 0.99]
    assert all(row["complete_indices"] == [0] for row in ten)
    assert all(row["complete_origin_count"] == 1 for row in ten)
    assert all(row["inferential_origin_count"] == 0 for row in ten)
    assert all(row["short_segment_exclusion_count"] == 1 for row in ten)
    assert all(row["evidence_tier"] == "NOT_ENOUGH_EVIDENCE" for row in ten)
    cohorts = evidence.table("cohort").rows
    cohort_scopes = {
        (
            cast(str, row["evaluation_method"]),
            cast(float, row["confidence_level"]),
        )
        for row in cohorts
    }
    assert len(cohorts) == 40
    assert cohort_scopes == {
        ("DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D", 0.975),
        ("DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D", 0.99),
        ("DIRECT_HISTORICAL_10D_CONTROL", 0.975),
        ("DIRECT_HISTORICAL_10D_CONTROL", 0.99),
    }
    for evaluation_method, confidence_level in cohort_scopes:
        scoped = [
            row
            for row in cohorts
            if row["evaluation_method"] == evaluation_method
            and row["confidence_level"] == confidence_level
        ]
        assert [row["cohort_index"] for row in scoped] == list(range(10))
        assert scoped[0]["scheduled_origin_count"] == 1
        assert scoped[0]["complete_origin_count"] == 1
        assert all(row["scheduled_origin_count"] == 0 for row in scoped[1:])
        assert all(row["complete_origin_count"] == 0 for row in scoped[1:])


def test_promotion_assessment_is_governance_input_only_and_all_candidates_ineligible(
    reference: ReleaseReferenceBuild,
) -> None:
    assessment = validate_backtest_promotion_assessment_package(
        reference.promotion_assessment_package
    ).document("promotion-assessment")
    rows = assessment["assessments"]

    assert len(rows) == 6
    assert all(row["candidate_state"] == "INELIGIBLE_EVIDENCE_MODE" for row in rows)
    assert all(row["runtime_promotion_permitted"] is False for row in rows)
    assert all(len(row["gate_results"]) == 11 for row in rows)
    assert all(len(row["control_attestations"]) == 8 for row in rows)
    assert all(
        control["outcome"] == "UNSATISFIED"
        for row in rows
        for control in row["control_attestations"]
    )
    assert all(
        state[3] != "ELIGIBLE_FOR_OWNER_REVIEW" for state in reference.evidence.promotion_states
    )


def test_joined_report_is_reparsed_closed_and_every_displayed_value_is_source_bound(
    reference: ReleaseReferenceBuild,
) -> None:
    report = reference.report_package
    context = json.loads(read_sealed_artifact(report, JOINED_REPORT_CONTEXT_PATH))
    reconciliation = json.loads(read_sealed_artifact(report, JOINED_REPORT_RECONCILIATION_PATH))
    html = read_sealed_artifact(report, JOINED_REPORT_HTML_PATH)
    html_text = html.decode("utf-8")
    lowered = html.lower()

    assert canonical_sha256_id(context) == reference.evidence.report_context_digest
    assert canonical_sha256_id(reconciliation) == reference.evidence.report_reconciliation_digest
    assert len(reconciliation) == len(reference.evidence.source_cells) == 269
    assert html.count(b'data-report-value="true"') == len(reconciliation)
    assert {row["source_alias"] for row in reconciliation} == {"CURRENT_RISK", "BACKTEST"}
    assert all(cell.source_relative_path for cell in reference.evidence.source_cells)
    assert all(cell.source_field for cell in reference.evidence.source_cells)
    assert b"<script" not in lowered
    assert b"http://" not in lowered and b"https://" not in lowered
    assert b"script-src &#39;none&#39;" in lowered or b"script-src 'none'" in lowered
    assert b"@media print" in lowered
    assert '<h1 class="partial">Partial analysis — review persistent warnings</h1>' in html_text
    assert b"generated locally without scripts, remote assets, network requests" in lowered
    assert "PARTIAL" in json.dumps(context, sort_keys=True)


def test_package_and_source_inventories_are_canonical_and_retry_stable(
    reference: ReleaseReferenceBuild,
) -> None:
    repeated = build_release_reference_evidence()
    payload = reference.evidence.canonical_payload()

    assert repeated is reference
    assert payload["contract_id"] == RELEASE_REFERENCE_EVIDENCE_V1
    assert len(reference.packages) == 14
    assert len(reference.evidence.package_records) == 14
    assert tuple(
        (row.role, row.calculation_id, row.attempt_id) for row in reference.evidence.package_records
    ) == tuple(
        sorted(
            (row.role, row.calculation_id, row.attempt_id)
            for row in reference.evidence.package_records
        )
    )
    assert all(
        path == Path(path).as_posix() and not path.startswith("/")
        for record in reference.evidence.package_records
        for path, _, _ in record.file_inventory
    )


def test_tamper_private_licensed_and_partial_promotion_claims_fail_closed(
    reference: ReleaseReferenceBuild,
) -> None:
    forged_evidence = copy.deepcopy(reference.evidence)
    object.__setattr__(forged_evidence, "evidence_id", canonical_sha256_id({"forged": True}))
    with pytest.raises(ReleaseReferenceError, match="RELEASE_REFERENCE_EVIDENCE_TAMPERED"):
        forged_evidence.canonical_payload()

    protocol_record = next(
        row for row in reference.evidence.package_records if row.role == "PROTOCOL"
    )
    forecast = next(
        package
        for package in reference.package_map().values()
        if package.attempt_id
        == next(
            row.attempt_id for row in reference.evidence.package_records if row.role == "FORECAST"
        )
    )
    with pytest.raises(ReleaseReferenceError, match="RELEASE_REFERENCE_PACKAGE_MISMATCH"):
        protocol_record.validate_package(forecast)

    with pytest.raises(ReleaseReferenceError, match="RELEASE_REFERENCE_SHAREABILITY_FAILED"):
        validate_reference_shareability({"evidence/private.txt": b"/" + b"Users/investor/account"})
    with pytest.raises(ReleaseReferenceError, match="RELEASE_REFERENCE_SHAREABILITY_FAILED"):
        validate_reference_shareability({"evidence/provider.bin": b"LICENSED_RAW_PROVIDER_PAYLOAD"})

    current = next(
        package
        for package in reference.package_map().values()
        if package.attempt_status is AttemptStatus.PARTIAL
    )
    assert ReferencePackageRecord("CURRENT_RISK", current).attempt_status == "PARTIAL"
    assert reference.evidence.release_eligible is False
    assert all(
        state[3] == "INELIGIBLE_EVIDENCE_MODE" for state in reference.evidence.promotion_states
    )


def test_one_byte_report_mutation_is_not_accepted_by_exact_record(
    reference: ReleaseReferenceBuild,
) -> None:
    report_record = next(
        row for row in reference.evidence.package_records if row.role == "JOINED_V2_REPORT"
    )
    files = list(reference.report_package.files)
    index = next(
        index
        for index, artifact in enumerate(files)
        if artifact.relative_path == JOINED_REPORT_HTML_PATH
    )
    artifact = files[index]
    files[index] = ArtifactFile(artifact.relative_path, artifact.content + b" ")
    forged = replace(reference.report_package, files=tuple(files))

    with pytest.raises(Exception, match="CHECKSUM|PACKAGE"):
        report_record.validate_package(forged)


def test_full_cached_build_revalidates_exact_graph_and_report(
    reference: ReleaseReferenceBuild,
) -> None:
    assert validate_release_reference_evidence(reference) is reference
