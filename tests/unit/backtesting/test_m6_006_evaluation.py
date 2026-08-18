from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest

from equity_risk_engine.backtesting import evaluation as evaluation_module
from equity_risk_engine.backtesting.contracts import CandidateState, EvaluationStatus
from equity_risk_engine.backtesting.evaluation import (
    EVIDENCE_PRESENTATION_BLOCK_ORDER,
    AggregateEvidenceSourceKind,
    BacktestEvidenceStatus,
    EvaluationResultTable,
    EvaluationResultTableName,
    EvaluationSnapshotPredecessor,
    EvidenceBlockAvailability,
    EvidencePresentationInputs,
    calculate_backtest_evaluation_result,
)
from equity_risk_engine.backtesting.one_session import (
    CalibrationEvidenceInterpretation,
    MonteCarloScreen,
    OneSessionSeries,
    ScreenClassification,
)
from equity_risk_engine.domain.calculation import RunType
from equity_risk_engine.domain.vocabulary import AttemptStatus, FindingCode, ResultAvailability
from tests.unit.backtesting.m6_006_fixtures import (
    _typed_evaluation_inputs,
    eligible_ten_session_evaluation_result,
    evaluation,
    package_reference,
    protocol,
    terminal_evidence,
)


def _green_screen() -> MonteCarloScreen:
    return MonteCarloScreen(
        statistic_id="LR_UC_RANDOMIZED_BOUNDARY",
        availability=ResultAvailability.AVAILABLE,
        reason_code=None,
        observed_statistic=0.1,
        requested_replication_count=100_000,
        used_replication_count=100_000,
        exceedance_count=50_000,
        p_value=0.5,
        monte_carlo_standard_error=0.001,
        monte_carlo_interval=None,
        classification=ScreenClassification.NO_REJECTION_AT_5_PERCENT,
        distribution_checksum=None,
        stream_manifest=None,
        stopping_reason="FIXED_REPLICATION_COUNT",
    )


def test_exact_graph_cardinalities_scope_equations_and_complete_status() -> None:
    snapshot = evaluation(protocol())

    assert snapshot.status is EvaluationStatus.COMPLETE
    assert (
        snapshot.forecast_child_count,
        snapshot.realization_slot_count,
        snapshot.observation_row_count,
        snapshot.forecast_risk_cell_count,
    ) == (6, 2, 16, 26)
    assert len(snapshot.scope_counts) == 16
    assert all(
        row.scheduled_count == row.included_count + row.pending_count + row.terminal_failed_count
        for row in snapshot.scope_counts
    )
    assert snapshot.common_schedule(1).complete_indices == (0,)
    assert snapshot.common_schedule(10).complete_indices == (0,)
    summary_metric_ids = {
        row["metric_id"] for row in snapshot.result.table(EvaluationResultTableName.SUMMARY).rows
    }
    assert {
        "LR_UC_RANDOMIZED_BOUNDARY",
        "LR_IND_RANDOMIZED_BOUNDARY",
        "LR_CC_RANDOMIZED_BOUNDARY",
        "Z2_UNDERESTIMATION_SCREEN",
        "QUANTILE_SCORE_MEAN",
        "FZ0_SCORE_MEAN",
        "Z1",
        "Z2",
        "SEVERITY_EXCEPTION_COUNT",
        "SEVERITY_LONGEST_EXCEPTION_RUN",
        "SEVERITY_EXCESS_LOSS_MEAN",
        "SEVERITY_BREACH_RATIO_MEAN",
    } <= summary_metric_ids
    no_draw_rows = [
        row
        for row in snapshot.result.table(EvaluationResultTableName.BOOTSTRAP_EVIDENCE).rows
        if row["used_replication_count"] == 0
    ]
    assert no_draw_rows
    assert all(
        row["stream_manifest_id"] is None and row["distribution_checksum"] is None
        for row in no_draw_rows
    )


def test_public_builder_rejects_every_aggregate_family() -> None:
    assert not hasattr(evaluation_module, "build_evaluation_result_table")
    for table_name in EvaluationResultTableName:
        if table_name is EvaluationResultTableName.OBSERVATION:
            continue
        with pytest.raises(
            ValueError,
            match="BACKTEST_EVALUATION_RESULT_FACTORY_REQUIRED",
        ):
            EvaluationResultTable(table_name, ())


def test_d149_result_construction_requires_every_aggregate_source_family_inventory() -> None:
    locked = protocol()
    source = evaluation(locked).result

    for family_name in (
        "summary",
        "rolling",
        "regime",
        "score-comparison",
        "bootstrap-evidence",
        "cohort",
        "failure-count",
    ):
        evidence = source.calculation_evidence_payload()
        families = cast(dict[str, object], evidence["families"])
        cast(list[object], families[family_name]).pop(0)
        with pytest.raises(ValueError, match="BACKTEST_AGGREGATE_EVIDENCE_INVALID"):
            type(source)(
                locked,
                source.tables,
                evidence,
                _token=evaluation_module._RESULT_FACTORY_TOKEN,
            )


def test_d149_result_deeply_detaches_and_copy_isolates_calculation_evidence() -> None:
    locked = protocol()
    source = evaluation(locked).result
    mutable_input = source.calculation_evidence_payload()
    detached = type(source)(
        locked,
        source.tables,
        mutable_input,
        _token=evaluation_module._RESULT_FACTORY_TOKEN,
    )
    baseline_payload = detached.calculation_evidence_payload()
    baseline_evidence_digest = detached.aggregate_calculation_evidence_digest
    baseline_output_digest = detached.output_logical_digest
    baseline_table_digests = detached.table_digests
    baseline_rows = tuple(
        tuple(row.as_mapping() for row in table.rows) for table in detached.tables
    )

    input_families = cast(dict[str, object], mutable_input["families"])
    input_summary = cast(list[dict[str, object]], input_families["summary"])
    cast(dict[str, object], input_summary[0]["scope"])["slice_id"] = "MUTATED_INPUT"
    severity = next(
        record
        for record in input_summary
        if record["source_kind"] == "ONE_SESSION_SEVERITY_SUMMARY"
    )
    cast(list[str], cast(dict[str, object], severity["typed_output"])["reason_codes"]).append(
        "MUTATED_INPUT_CODE"
    )
    input_summary.append(deepcopy(input_summary[0]))

    returned = detached.calculation_evidence_payload()
    returned_families = cast(dict[str, object], returned["families"])
    returned_summary = cast(list[dict[str, object]], returned_families["summary"])
    cast(dict[str, object], returned_summary[0]["scope"])["slice_id"] = "MUTATED_RETURN"
    returned_summary.clear()

    assert detached.calculation_evidence_payload() == baseline_payload
    assert detached.aggregate_calculation_evidence_digest == baseline_evidence_digest
    assert detached.output_logical_digest == baseline_output_digest
    assert detached.table_digests == baseline_table_digests
    assert tuple(tuple(row.as_mapping() for row in table.rows) for table in detached.tables) == (
        baseline_rows
    )


def test_typed_one_session_score_must_equal_the_observation_row() -> None:
    locked = protocol()
    snapshot = evaluation(locked)
    observation_rows = [
        row.as_mapping()
        for row in snapshot.result.table(EvaluationResultTableName.OBSERVATION).rows
    ]
    observation_table, series, assignments, ten_rows, vectors = _typed_evaluation_inputs(
        locked,
        observation_rows,
    )
    first_series = series[0]
    first_metric = first_series.rows[0]
    tampered_metric = replace(first_metric, quantile_score=first_metric.quantile_score + 1.0)
    tampered_series = (
        OneSessionSeries(
            first_series.expected_schedule_indices,
            (tampered_metric, *first_series.rows[1:]),
        ),
        *series[1:],
    )

    with pytest.raises(ValueError, match="BACKTEST_TYPED_OUTPUT_MISMATCH"):
        calculate_backtest_evaluation_result(
            locked,
            observation_table,
            one_session_series=tampered_series,
            regime_assignments=assignments,
            ten_session_rows=ten_rows,
            ten_session_vectors=vectors,
        )


@pytest.mark.parametrize(
    "status",
    (
        AttemptStatus.COMPLETED,
        AttemptStatus.COMPLETED_WITH_WARNINGS,
        AttemptStatus.PARTIAL,
    ),
)
def test_d146_daily_risk_source_accepts_completed_warning_and_partial(
    status: AttemptStatus,
) -> None:
    snapshot = evaluation(protocol(), daily_risk_status=status)

    assert snapshot.source_daily_risk_reference.attempt_status is status


@pytest.mark.parametrize("status", (AttemptStatus.FAILED, AttemptStatus.CANCELLED))
def test_d146_daily_risk_source_rejects_failed_and_cancelled(status: AttemptStatus) -> None:
    with pytest.raises(
        ValueError,
        match="BACKTEST_EVALUATION_CHILD_REFERENCE_MISMATCH",
    ):
        evaluation(protocol(), daily_risk_status=status)


def test_pending_blocks_evidence_partial_is_diagnostic_and_zero_common_fails() -> None:
    locked = protocol()
    pending = evaluation(locked, pending_horizon=10)
    assert pending.status is EvaluationStatus.PENDING
    with pytest.raises(ValueError, match="BACKTEST_EVIDENCE_PENDING_REALIZATION"):
        terminal_evidence(pending)

    partial = evaluation(locked, failed_forecast_horizon=10)
    evidence = terminal_evidence(partial)
    assert partial.status is EvaluationStatus.PARTIAL
    assert evidence.status is BacktestEvidenceStatus.PARTIAL
    assert evidence.promotion_sample_eligible is False
    assert evidence.one_session_common_schedule.complete_count == 1
    assert evidence.ten_session_common_schedule.complete_count == 0

    zero_common = evaluation(locked, failed_forecast_horizon=1)
    with pytest.raises(ValueError, match="BACKTEST_EVIDENCE_NO_COMMON_OBSERVATIONS"):
        terminal_evidence(zero_common)


def test_eligible_ten_session_factory_uses_actual_adaptive_bootstrap_and_holm() -> None:
    result = eligible_ten_session_evaluation_result(protocol(origin_count=250))
    eligible_comparisons = [
        row
        for row in result.table(EvaluationResultTableName.SCORE_COMPARISON).rows
        if row["horizon_sessions"] == 10 and row["p_value"] is not None
    ]
    adaptive_bootstraps = [
        row
        for row in result.table(EvaluationResultTableName.BOOTSTRAP_EVIDENCE).rows
        if row["stream_purpose"] == "SEGMENTED_STATIONARY_BOOTSTRAP"
    ]
    assert eligible_comparisons
    assert all(row["adjusted_p_value"] is not None for row in eligible_comparisons)
    assert adaptive_bootstraps
    assert all(
        cast(int, row["used_replication_count"]) > 0
        and row["stream_manifest_id"] is not None
        and row["distribution_checksum"] is not None
        for row in adaptive_bootstraps
    )


def test_ten_session_comparisons_below_250_origins_are_explicitly_not_applicable() -> None:
    result = evaluation(protocol(origin_count=41)).result
    comparisons = [
        row
        for row in result.table(EvaluationResultTableName.SCORE_COMPARISON).rows
        if row["horizon_sessions"] == 10
    ]

    assert comparisons
    assert all(row["availability"] == "NOT_APPLICABLE" for row in comparisons)
    assert all(row["reason_code"] == "BACKTEST_PAIRED_SCORE_MINIMUM_NOT_MET" for row in comparisons)
    assert all(row["observation_count"] == 0 for row in comparisons)


def test_d142_blocks_are_exact_for_descriptive_and_warning_evidence() -> None:
    snapshot = evaluation(protocol())
    green = _green_screen()
    green_inputs = EvidencePresentationInputs((green,), (), (), ())
    clean = terminal_evidence(snapshot, presentation_inputs=green_inputs)
    assert clean.aggregate_interpretation is CalibrationEvidenceInterpretation.NOT_ENOUGH_EVIDENCE
    assert clean.status is BacktestEvidenceStatus.COMPLETED_WITH_WARNINGS

    limited = terminal_evidence(
        snapshot,
        presentation_inputs=green_inputs,
        material_limitation_codes=(FindingCode("BOUNDARY_SENSITIVE_RESULT"),),
    )
    assert limited.aggregate_interpretation is (
        CalibrationEvidenceInterpretation.NOT_ENOUGH_EVIDENCE
    )
    assert limited.status is BacktestEvidenceStatus.COMPLETED_WITH_WARNINGS

    amber = terminal_evidence(
        snapshot,
        presentation_inputs=EvidencePresentationInputs(
            (
                replace(
                    green,
                    classification=ScreenClassification.AMBER_STATISTICAL_SCREEN,
                ),
            ),
            (),
            (),
            (),
        ),
    )
    assert amber.aggregate_interpretation is (CalibrationEvidenceInterpretation.NOT_ENOUGH_EVIDENCE)
    assert amber.status is BacktestEvidenceStatus.COMPLETED_WITH_WARNINGS
    assert tuple(row.block_id for row in amber.presentation_blocks) == (
        EVIDENCE_PRESENTATION_BLOCK_ORDER
    )
    assert len(amber.presentation_blocks) == 9
    assert all(
        type(row.availability) is EvidenceBlockAvailability for row in amber.presentation_blocks
    )
    assert all(row.availability.value != "PARTIAL" for row in amber.presentation_blocks)
    assert amber.presentation_blocks[0].interpretation is not None
    assert amber.presentation_blocks[2].interpretation is not None


def test_terminal_predecessor_cannot_rewrite_a_failed_forecast() -> None:
    locked = protocol()
    previous = evaluation(
        locked,
        failed_forecast_horizon=10,
        evaluated_at=datetime(2026, 2, 1, tzinfo=UTC),
    )
    predecessor = EvaluationSnapshotPredecessor(
        previous,
        package_reference(
            RunType.BACKTEST_EVALUATION_SNAPSHOT,
            calculation_id=previous.calculation.calculation_id,
            schema_name="backtest-evaluation",
            suffix=300,
            status=AttemptStatus.PARTIAL,
        ),
    )
    with pytest.raises(ValueError, match="BACKTEST_EVALUATION_PREDECESSOR_INVALID"):
        evaluation(
            locked,
            evaluated_at=previous.evaluated_at + timedelta(seconds=1),
            predecessor=predecessor,
        )


def test_d141_d142_d144_public_schema_shapes_are_closed() -> None:
    schema_root = Path(__file__).resolve().parents[3] / "schemas"
    evidence_schema = json.loads(
        (schema_root / "backtest-evidence.v2.schema.json").read_text(encoding="utf-8")
    )
    promotion_schema = json.loads(
        (schema_root / "promotion-assessment.v2.schema.json").read_text(encoding="utf-8")
    )
    evaluation_schema = json.loads(
        (schema_root / "backtest-evaluation.v2.schema.json").read_text(encoding="utf-8")
    )
    assert "promotion_assessment_path" not in evidence_schema["properties"]
    assert len(evidence_schema["properties"]["presentation_blocks"]["prefixItems"]) == 9
    assert evidence_schema["$defs"]["availability"]["enum"] == [
        "AVAILABLE",
        "NOT_AVAILABLE",
        "NOT_APPLICABLE",
        "FAILED",
    ]
    assert promotion_schema["primary_key"] == [
        "assessment_calculation_id",
        "assessment_attempt_id",
    ]
    assert promotion_schema["$defs"]["candidateState"]["enum"] == [
        state.value for state in CandidateState
    ]
    assert len(promotion_schema["$defs"]["gateResults"]["prefixItems"]) == 11
    aggregate_record = evaluation_schema["$defs"]["aggregateEvidenceRecord"]
    assert aggregate_record["properties"]["source_kind"]["enum"] == [
        source.value for source in AggregateEvidenceSourceKind
    ]
    assert len(aggregate_record["oneOf"]) == len(AggregateEvidenceSourceKind)
