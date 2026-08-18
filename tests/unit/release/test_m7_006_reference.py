"""Focused M7-006 sealed walk-forward and joined-reference evidence."""

from __future__ import annotations

import ast
import copy
import json
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from typing import cast

import pytest

from equity_risk_engine.acquisition.contracts import require_supported_resolution_record
from equity_risk_engine.application.local_mvp_analysis import (
    LOCAL_MVP_COMPLETE_ORIGIN_COUNT,
    LOCAL_MVP_ESTIMATION_RETURN_COUNT,
    LOCAL_MVP_PRICE_SESSION_COUNT,
)
from equity_risk_engine.data.returns import build_aligned_return_history
from equity_risk_engine.domain.calculation import RunType
from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.domain.market_time import USEquitiesCalendar
from equity_risk_engine.domain.provenance import HistoryOrigin
from equity_risk_engine.domain.quantity_portfolio import QuantityInstrumentType
from equity_risk_engine.domain.vocabulary import AttemptStatus, HistoricalMode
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
    RELEASE_REFERENCE_ARCHIVE_V1,
    RELEASE_REFERENCE_EVIDENCE_V1,
    ReferencePackageRecord,
    ReleaseReferenceBuild,
    ReleaseReferenceError,
    _build_production_acquisition_fixture,
    build_release_reference_evidence,
    parse_release_reference_archive,
    serialize_release_reference_archive,
    validate_reference_shareability,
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


@pytest.fixture(scope="module")
def reference_archive(reference: ReleaseReferenceBuild) -> bytes:
    return serialize_release_reference_archive(reference)


@pytest.fixture(scope="module")
def reference_archive_payload(reference_archive: bytes) -> dict[str, object]:
    return cast(dict[str, object], json.loads(reference_archive))


def _packages_by_run_type(
    reference: ReleaseReferenceBuild,
) -> dict[RunType, list[SealedPackage]]:
    output: dict[RunType, list[SealedPackage]] = {}
    for package in reference.package_map().values():
        from equity_risk_engine.persistence.contracts import read_sealed_calculation

        run_type = read_sealed_calculation(package).run_type
        output.setdefault(run_type, []).append(package)
    return output


def _resign_archive(payload: dict[str, object]) -> bytes:
    body = {key: value for key, value in payload.items() if key != "archive_id"}
    body_bytes = canonical_json_bytes(body)
    archive_id = f"sha256-{sha256(body_bytes).hexdigest()}"
    return b'{"archive_id":"' + archive_id.encode("ascii") + b'",' + body_bytes[1:]


def _replace_first_package(
    payload: dict[str, object],
    package: dict[str, object],
) -> dict[str, object]:
    packages = list(cast(list[dict[str, object]], payload["packages"]))
    packages[0] = package
    return {**payload, "packages": packages}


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


def test_production_acquisition_fixture_is_exact_complete_and_cutoff_bounded() -> None:
    resolved, acquisition = _build_production_acquisition_fixture()
    repeated_resolved, repeated_acquisition = _build_production_acquisition_fixture()
    calendar = USEquitiesCalendar()

    assert repeated_resolved is resolved
    assert repeated_acquisition is acquisition
    assert [row.user_ticker for row in resolved.resolution_records] == ["AAPL", "MSFT"]
    assert all(
        require_supported_resolution_record(row) == row
        for row in (*resolved.resolution_records, acquisition.benchmark_resolution)
    )
    assert all(
        row.instrument_type is QuantityInstrumentType.EQUITY
        and row.currency == "USD"
        and row.security_id == f"OPENFIGI:{row.composite_figi}"
        and {source.source_id for source in row.source_evidence}
        == {"OPENFIGI_V3_MAPPING", "TIINGO_EOD_V1_METADATA_CATALOG"}
        for row in resolved.resolution_records
    )
    assert acquisition.benchmark_resolution.user_ticker == "SPY"
    assert acquisition.benchmark_resolution.security_id == "OPENFIGI:BBG000BDTBL9"
    assert acquisition.benchmark_resolution.instrument_type is QuantityInstrumentType.ETF
    assert acquisition.user_resolution_records == resolved.resolution_records
    assert set(acquisition.request.resolution_records) == {
        *resolved.resolution_records,
        acquisition.benchmark_resolution,
    }

    sessions = tuple(
        row.session_date
        for row in calendar.sessions_in_range(
            acquisition.request.start_date,
            acquisition.finalized_session,
        )
    )
    assert len(sessions) == LOCAL_MVP_PRICE_SESSION_COUNT == 1301
    assert len(acquisition.backtest_origin_sessions) == LOCAL_MVP_COMPLETE_ORIGIN_COUNT == 41
    assert len(acquisition.backtest_one_session_targets) == 41
    assert len(acquisition.backtest_ten_session_targets) == 41
    for security_id in (
        *(row.security_id for row in resolved.resolution_records),
        acquisition.benchmark_resolution.security_id,
    ):
        snapshot = (
            acquisition.benchmark_current_snapshot
            if security_id == acquisition.benchmark_resolution.security_id
            else acquisition.user_current_snapshot
        )
        assert (
            tuple(
                row.trading_date
                for row in snapshot.price_observations
                if row.security_id == security_id
            )
            == sessions
        )

    for index, (origin, one_target, ten_target) in enumerate(
        zip(
            acquisition.backtest_origin_sessions,
            acquisition.backtest_one_session_targets,
            acquisition.backtest_ten_session_targets,
            strict=True,
        )
    ):
        origin_position = LOCAL_MVP_ESTIMATION_RETURN_COUNT + index
        assert sessions[origin_position] == origin
        assert sessions[origin_position + 1] == one_target
        assert sessions[origin_position + 10] == ten_target
        assert len(sessions[: origin_position + 1]) - 1 == 1250 + index

    assert acquisition.origin_session == acquisition.backtest_origin_sessions[-1]
    assert acquisition.one_session_target == acquisition.backtest_one_session_targets[-1]
    assert (
        acquisition.user_origin_snapshot.market_data_cutoff
        == calendar.session(acquisition.origin_session).close_at
    )
    assert (
        acquisition.benchmark_origin_snapshot.market_data_cutoff
        == calendar.session(acquisition.origin_session).close_at
    )
    assert (
        acquisition.user_one_session_snapshot.market_data_cutoff
        == calendar.session(acquisition.one_session_target).close_at
    )
    assert (
        acquisition.user_ten_session_snapshot.market_data_cutoff
        == calendar.session(acquisition.backtest_ten_session_targets[-1]).close_at
    )
    assert all(
        row.trading_date <= acquisition.origin_session
        for row in acquisition.user_origin_snapshot.price_observations
    )
    assert any(
        row.trading_date > acquisition.origin_session
        for row in acquisition.user_current_snapshot.price_observations
    )
    assert len(acquisition.user_origin_snapshot.price_observations) == 2 * (
        LOCAL_MVP_ESTIMATION_RETURN_COUNT + LOCAL_MVP_COMPLETE_ORIGIN_COUNT
    )
    assert len(acquisition.benchmark_origin_snapshot.price_observations) == (
        LOCAL_MVP_ESTIMATION_RETURN_COUNT + LOCAL_MVP_COMPLETE_ORIGIN_COUNT
    )
    holding_origin_returns = build_aligned_return_history(acquisition.user_origin_snapshot)
    benchmark_origin_returns = build_aligned_return_history(acquisition.benchmark_origin_snapshot)
    assert len(holding_origin_returns.aligned_rows) == LOCAL_MVP_ESTIMATION_RETURN_COUNT
    assert len(benchmark_origin_returns.aligned_rows) == LOCAL_MVP_ESTIMATION_RETURN_COUNT
    assert (
        holding_origin_returns.aligned_rows[0].end_date == sessions[LOCAL_MVP_COMPLETE_ORIGIN_COUNT]
    )
    assert holding_origin_returns.aligned_rows[-1].end_date == acquisition.origin_session
    assert all(
        row.end_date <= acquisition.origin_session for row in holding_origin_returns.aligned_rows
    )

    snapshots = (
        acquisition.user_current_snapshot,
        acquisition.benchmark_current_snapshot,
        acquisition.user_origin_snapshot,
        acquisition.benchmark_origin_snapshot,
        acquisition.user_one_session_snapshot,
        acquisition.user_ten_session_snapshot,
    )
    assert all(
        snapshot.provenance.historical_mode is HistoricalMode.RECONSTRUCTED_RESEARCH
        and snapshot.provenance.history_origin is HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION
        for snapshot in snapshots
    )
    assert acquisition.cache_entry.acquisition_request_id == (
        acquisition.request.acquisition_request_id
    )
    assert acquisition.cache_entry.require_valid(acquisition.snapshot_payload) is (
        acquisition.cache_entry
    )


def test_production_current_risk_is_complete_and_release_ineligible(
    reference: ReleaseReferenceBuild,
) -> None:
    by_run_type = _packages_by_run_type(reference)
    current = by_run_type[RunType.DAILY_RISK][0]
    extension = validate_retail_result_package(current)

    assert current.attempt_status in {
        AttemptStatus.COMPLETED,
        AttemptStatus.COMPLETED_WITH_WARNINGS,
    }
    assert current.result_envelope.failure_code is None
    assert extension.context["historical_mode"] == "RECONSTRUCTED_RESEARCH"
    assert reference.evidence.release_eligible is False
    assert reference.evidence.limitation_codes == (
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
        (horizon, index) for horizon in (1, 10) for index in range(41)
    ]
    assert protocol_document["realization_policy_ids"] == [
        HPL_1D_POLICY_ID,
        TOTAL_RETURN_10D_POLICY_ID,
    ]
    assert len(by_run_type[RunType.BACKTEST_FORECAST]) == 246
    assert len(by_run_type[RunType.HPL_REALIZATION]) == 41
    assert len(by_run_type[RunType.TOTAL_RETURN_REALIZATION]) == 41
    assert evaluation_document["status"] == "COMPLETE"
    assert evaluation_document["pending_row_count"] == 0
    assert evaluation_document["terminal_failed_row_count"] == 0
    assert evaluation_document["included_row_count"] == 656

    common = evaluation_document["common_schedules"]
    assert [row["horizon_sessions"] for row in common] == [1, 10]
    assert all(row["scheduled_indices"] == list(range(41)) for row in common)
    assert all(row["complete_indices"] == list(range(41)) for row in common)
    assert all(row["gap_count"] == 0 for row in common)
    assert evidence_document["one_session_common_schedule"] == common[0]
    assert evidence_document["promotion_sample_eligible"] is False

    ten = evidence_document["ten_session_evidence"]
    assert [row["confidence_level"] for row in ten] == [0.975, 0.99]
    assert all(row["complete_indices"] == list(range(41)) for row in ten)
    assert all(row["complete_origin_count"] == 41 for row in ten)
    assert all(row["inferential_origin_count"] == 41 for row in ten)
    assert all(row["short_segment_exclusion_count"] == 0 for row in ten)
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
        assert sum(cast(int, row["scheduled_origin_count"]) for row in scoped) == 41
        assert sum(cast(int, row["complete_origin_count"]) for row in scoped) == 41
        assert all(row["complete_origin_count"] == row["scheduled_origin_count"] for row in scoped)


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
    assert len(reconciliation) == len(reference.evidence.source_cells) == 430
    assert sum(row["source_alias"] == "CURRENT_RISK" for row in reconciliation) == 174
    assert sum(row["source_alias"] == "BACKTEST" for row in reconciliation) == 256
    assert html.count(b'data-report-value="true"') == len(reconciliation)
    assert {row["source_alias"] for row in reconciliation} == {"CURRENT_RISK", "BACKTEST"}
    assert all(cell.source_relative_path for cell in reference.evidence.source_cells)
    assert all(cell.source_field for cell in reference.evidence.source_cells)
    assert b"<script" not in lowered
    assert b"http://" not in lowered and b"https://" not in lowered
    assert b"script-src &#39;none&#39;" in lowered or b"script-src 'none'" in lowered
    assert b"@media print" in lowered
    assert "<h1>Analysis completed</h1>" in html_text
    assert b"generated locally without scripts, remote assets, network requests" in lowered
    assert context["success_headline_allowed"] is True
    assert context["source_statuses"]["CURRENT_RISK"] != "PARTIAL"


def test_package_and_source_inventories_are_canonical_and_retry_stable(
    reference: ReleaseReferenceBuild,
) -> None:
    repeated = build_release_reference_evidence()
    payload = reference.evidence.canonical_payload()

    assert repeated is reference
    assert payload["contract_id"] == RELEASE_REFERENCE_EVIDENCE_V1
    assert len(reference.packages) == 334
    assert len(reference.evidence.package_records) == 334
    assert (
        reference.evidence.origin_count,
        reference.evidence.schedule_row_count,
        reference.evidence.forecast_package_count,
        reference.evidence.realization_package_count,
        reference.evidence.included_observation_count,
        reference.evidence.complete_ten_session_origin_count,
        reference.evidence.short_segment_exclusion_count,
        reference.evidence.current_risk_source_cell_count,
        reference.evidence.backtest_source_cell_count,
        len(reference.evidence.promotion_states),
        len(reference.evidence.source_cells),
    ) == (41, 82, 246, 82, 656, 41, 0, 174, 256, 6, 430)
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


def test_tamper_private_licensed_and_promotion_claims_fail_closed(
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

    current = _packages_by_run_type(reference)[RunType.DAILY_RISK][0]
    assert ReferencePackageRecord("CURRENT_RISK", current).attempt_status != "PARTIAL"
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


def test_retained_archive_round_trip_revalidates_without_generator_or_provider(
    reference: ReleaseReferenceBuild,
    reference_archive: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from equity_risk_engine.release import reference as reference_module

    def forbidden_generator(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("retained archive parsing must not regenerate evidence")

    monkeypatch.setattr(
        reference_module,
        "_build_production_reference_graph_state",
        forbidden_generator,
    )
    monkeypatch.setattr(
        reference_module,
        "build_release_reference_evidence",
        forbidden_generator,
    )
    parsed = parse_release_reference_archive(reference_archive)
    payload = cast(dict[str, object], json.loads(reference_archive))

    assert len(reference_archive) <= 256 * 1024 * 1024
    assert canonical_json_bytes(payload) == reference_archive
    assert payload["contract_id"] == RELEASE_REFERENCE_ARCHIVE_V1
    assert parsed.evidence == reference.evidence
    assert parsed.packages == reference.packages
    assert parsed.terminal_evidence_package == reference.terminal_evidence_package
    assert parsed.promotion_assessment_package == reference.promotion_assessment_package
    assert parsed.report_package == reference.report_package


def test_archive_rejects_noncanonical_duplicate_nonfinite_and_extra_envelopes(
    reference_archive: bytes,
    reference_archive_payload: dict[str, object],
) -> None:
    duplicate = reference_archive.replace(
        b'{"archive_id":',
        b'{"archive_id":"sha256-' + b"0" * 64 + b'","archive_id":',
        1,
    )
    nonfinite = reference_archive.replace(b'"origin_count":41', b'"origin_count":NaN', 1)
    extra = _resign_archive({**reference_archive_payload, "unexpected": True})

    for content in (b" " + reference_archive, duplicate, nonfinite, extra):
        with pytest.raises(ReleaseReferenceError, match="RELEASE_REFERENCE_ARCHIVE_INVALID"):
            parse_release_reference_archive(content)


@pytest.mark.parametrize(
    "attack",
    (
        "wrong-type",
        "oversized-int",
        "missing-package",
        "extra-package",
        "wrong-order",
        "cross-record",
    ),
)
def test_archive_rejects_type_bound_inventory_order_and_cross_record_attacks(
    reference_archive_payload: dict[str, object],
    attack: str,
) -> None:
    payload = dict(reference_archive_payload)
    if attack in {"wrong-type", "oversized-int"}:
        evidence = dict(cast(dict[str, object], payload["evidence"]))
        evidence["origin_count"] = "41" if attack == "wrong-type" else 2**600
        payload["evidence"] = evidence
    else:
        packages = list(cast(list[dict[str, object]], payload["packages"]))
        if attack == "missing-package":
            packages.pop()
        elif attack == "extra-package":
            packages.append(packages[-1])
        elif attack == "wrong-order":
            packages[0], packages[1] = packages[1], packages[0]
        else:
            first, second = packages[:2]
            packages[0] = {
                **first,
                "failure_code": second["failure_code"],
                "files": second["files"],
                "financial_payload": second["financial_payload"],
            }
        payload["packages"] = packages

    with pytest.raises(ReleaseReferenceError, match="RELEASE_REFERENCE_ARCHIVE"):
        parse_release_reference_archive(_resign_archive(payload))


@pytest.mark.parametrize(
    "attack",
    ("invalid-base64", "traversal", "wrong-size", "missing-file", "extra-file", "wrong-order"),
)
def test_archive_rejects_base64_path_size_file_inventory_attacks(
    reference_archive_payload: dict[str, object],
    attack: str,
) -> None:
    first = cast(dict[str, object], cast(list[object], reference_archive_payload["packages"])[0])
    files = [dict(cast(dict[str, object], row)) for row in cast(list[object], first["files"])]
    if attack == "invalid-base64":
        files[0]["content_base64"] = "!"
    elif attack == "traversal":
        files[0]["path"] = "../attempt-manifest.v1.json"
    elif attack == "wrong-size":
        files[0]["size_bytes"] = cast(int, files[0]["size_bytes"]) + 1
    elif attack == "missing-file":
        files.pop()
    elif attack == "extra-file":
        files.append(dict(files[-1]))
    else:
        files[0], files[1] = files[1], files[0]
    mutated_first = {**first, "files": files}
    payload = _replace_first_package(reference_archive_payload, mutated_first)

    with pytest.raises(ReleaseReferenceError, match="RELEASE_REFERENCE_ARCHIVE"):
        parse_release_reference_archive(_resign_archive(payload))


def test_archive_rejects_resigned_current_risk_result_payload_tamper(
    reference_archive_payload: dict[str, object],
) -> None:
    packages = list(cast(list[dict[str, object]], reference_archive_payload["packages"]))
    current_index = next(
        index for index, package in enumerate(packages) if package["role"] == "CURRENT_RISK"
    )
    packages[current_index] = {
        **packages[current_index],
        "financial_payload": {"local_mvp_result_id": f"sha256-{'0' * 64}"},
    }
    payload = {**reference_archive_payload, "packages": packages}

    with pytest.raises(
        ReleaseReferenceError,
        match="RELEASE_REFERENCE_RESULT_ENVELOPE_MISMATCH",
    ):
        parse_release_reference_archive(_resign_archive(payload))
