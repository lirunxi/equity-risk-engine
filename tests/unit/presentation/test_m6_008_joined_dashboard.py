"""Focused M6-008 exact joined dashboard projection evidence."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import cast

import pytest
from pydantic import ValidationError

from equity_risk_engine.api.contracts import ExactAttemptReader
from equity_risk_engine.api.schemas import (
    SourceCellLocatorResponse,
    SourceCellLocatorResponseV2,
)
from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.persistence.contracts import (
    SEAL_PATH,
    SealedPackage,
    SourceCellLocator,
    build_sealed_package,
    read_sealed_artifact,
)
from equity_risk_engine.presentation.joined_dashboard import (
    BacktestDashboardSource,
    JoinedBacktestBlock,
    JoinedDashboardProjectionError,
    JoinedProjectionCell,
    JoinedProjectionRow,
    JoinedProjectionTable,
    JoinedTimelinePoint,
    JoinedTimelineTrace,
    PersistenceJoinedBacktestReader,
    _build_presentation_blocks,
    project_joined_dashboard,
)
from tests.unit.persistence.test_m5_001_retail_results import _extended_package
from tests.unit.presentation.m6_008_sealed_graph_fixture import build_real_joined_graph

_AS_OF = datetime(2026, 8, 12, 20, 0, tzinfo=UTC)
_EVALUATION_ATTEMPT = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
_EVIDENCE_ATTEMPT = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"
_BLOCKS = (
    "BACKTEST_EVIDENCE_SUMMARY",
    "BACKTEST_COMPLETENESS",
    "BACKTEST_PRIMARY_SCREENS",
    "BACKTEST_SCORE_COMPARISONS",
    "BACKTEST_ROLLING_TIMELINES_60_250",
    "BACKTEST_REGIMES",
    "BACKTEST_TEN_SESSION_COHORTS",
    "BACKTEST_FAILURE_COUNTS",
    "BACKTEST_LINEAGE",
)


def _package(run_type: RunType, attempt_id: str) -> SealedPackage:
    calculation = CalculationIdentity(
        run_type=run_type,
        as_of_timestamp=_AS_OF,
        calculation_parameters={"fixture": run_type.value},
        code_source_id="m6-008-fixture-v1",
        configuration_id="m6-008-fixture-v1",
    )
    attempt = AttemptRecord.create(calculation.calculation_id, attempt_id, _AS_OF).transition(
        AttemptStatus.RUNNING, _AS_OF + timedelta(microseconds=1)
    )
    attempt = attempt.transition(
        AttemptStatus.COMPLETED_WITH_WARNINGS, _AS_OF + timedelta(microseconds=2)
    )
    return build_sealed_package(
        calculation,
        attempt,
        FinancialResultEnvelope(attempt, {"fixture": run_type.value}),
        {"fixture/fixture.v2.json": b"{}"},
        {"fixture": "2.0"},
    )


def _seal_digest(package: SealedPackage) -> str:
    return f"sha256-{sha256(read_sealed_artifact(package, SEAL_PATH)).hexdigest()}"


def _locator(field: str, index: int = 0) -> SourceCellLocator:
    return SourceCellLocator(
        source_relative_path="backtest/tables/summary.v2/part-00000.parquet",
        source_schema_name="summary",
        source_schema_version="2.0",
        source_primary_key={"fixture_index": index},
        source_field=field,
    )


def _cohort_table() -> JoinedProjectionTable:
    return JoinedProjectionTable(
        table_id="BACKTEST_TEN_SESSION_COHORTS_TABLE",
        caption="All ten immutable ten-session cohorts are represented.",
        column_ids=("state",),
        rows=tuple(
            JoinedProjectionRow(
                row_id=f"COHORT_{index}",
                label=f"Cohort {index}",
                cells=(
                    JoinedProjectionCell(
                        "state",
                        None,
                        availability="NOT_AVAILABLE",
                        reason_code="COHORT_EVIDENCE_NOT_AVAILABLE",
                    ),
                ),
            )
            for index in range(10)
        ),
    )


def _blocks(*, trace: JoinedTimelineTrace | None = None) -> tuple[JoinedBacktestBlock, ...]:
    output: list[JoinedBacktestBlock] = []
    for block_id in _BLOCKS:
        if block_id == "BACKTEST_EVIDENCE_SUMMARY":
            output.append(
                JoinedBacktestBlock(
                    block_id,
                    "AVAILABLE",
                    (),
                    "WATCH",
                    metrics=(
                        (
                            "aggregate_interpretation",
                            "Aggregate interpretation",
                            "INTERPRETATION",
                            _locator("aggregate_interpretation"),
                            "Stored aggregate calibration interpretation.",
                            "Historical evidence is diagnostic and can change.",
                        ),
                    ),
                )
            )
        elif block_id == "BACKTEST_ROLLING_TIMELINES_60_250" and trace is not None:
            output.append(
                JoinedBacktestBlock(
                    block_id,
                    "AVAILABLE",
                    (),
                    "WATCH",
                    rolling_traces=(trace,),
                )
            )
        elif block_id == "BACKTEST_TEN_SESSION_COHORTS":
            output.append(
                JoinedBacktestBlock(
                    block_id,
                    "NOT_AVAILABLE",
                    ("COHORT_EVIDENCE_NOT_AVAILABLE",),
                    None,
                    tables=(_cohort_table(),),
                )
            )
        else:
            output.append(
                JoinedBacktestBlock(
                    block_id,
                    "NOT_AVAILABLE",
                    ("BACKTEST_BLOCK_NOT_AVAILABLE",),
                    None,
                )
            )
    return tuple(output)


def joined_fixture(
    *,
    blocks: tuple[JoinedBacktestBlock, ...] | None = None,
) -> tuple[BacktestDashboardSource, SealedPackage]:
    current = _extended_package()
    evaluation = _package(RunType.BACKTEST_EVALUATION_SNAPSHOT, _EVALUATION_ATTEMPT)
    evidence = _package(RunType.BACKTEST_EVIDENCE, _EVIDENCE_ATTEMPT)
    scope_payload = {
        "calendar_id": "US_EQUITIES",
        "currency": "USD",
        "portfolio_amount": 100000.0,
        "portfolio_mode": "STATIC_TARGET_WEIGHT_RESEARCH",
    }
    scope_id = canonical_sha256_id(scope_payload)
    join = {
        "scope_id": scope_id,
        "current_risk_calculation_id": current.calculation_id,
        "current_risk_attempt_id": current.attempt_id,
        "current_risk_calculation_manifest_digest": current.calculation_manifest_hash,
        "current_risk_attempt_manifest_digest": current.attempt_manifest_hash,
        "current_risk_checksum_manifest_digest": current.checksum_manifest_hash,
        "current_risk_seal_digest": _seal_digest(current),
        "backtest_calculation_id": evaluation.calculation_id,
        "backtest_attempt_id": evaluation.attempt_id,
        "backtest_calculation_manifest_digest": evaluation.calculation_manifest_hash,
        "backtest_attempt_manifest_digest": evaluation.attempt_manifest_hash,
        "backtest_checksum_manifest_digest": evaluation.checksum_manifest_hash,
        "backtest_seal_digest": _seal_digest(evaluation),
    }

    def read_cell(locator: SourceCellLocator) -> object:
        key = cast(dict[str, int], __import__("json").loads(locator.source_primary_key_json))
        if locator.source_field == "aggregate_interpretation":
            return "WATCH"
        if locator.source_field == "window_end_session":
            return f"2026-01-{key['fixture_index'] % 28 + 1:02d}"
        if locator.source_field == "estimate":
            return float(key["fixture_index"])
        raise ValueError("unknown fixture source")

    source = BacktestDashboardSource(
        evidence_package=evidence,
        evaluation_package=evaluation,
        join_payload=join,
        current_scope_payload=scope_payload,
        backtest_scope_payload=scope_payload,
        blocks=_blocks() if blocks is None else blocks,
        warning_codes=(
            "BACKTEST_BLOCK_NOT_AVAILABLE",
            "COHORT_EVIDENCE_NOT_AVAILABLE",
        ),
        interpretation="WATCH",
        read_evidence_cell=read_cell,
    )
    return source, current


def test_joined_projection_is_exact_alias_qualified_and_all_cohorts_are_typed() -> None:
    source, current = joined_fixture()
    response = project_joined_dashboard(source, current)

    assert response.schema_version == "DASHBOARD_RESPONSE_V2"
    assert response.current_risk_attempt_id == current.attempt_id
    assert response.backtest_attempt_id == source.evidence_package.attempt_id
    assert response.status == "PARTIAL"
    assert response.success_headline_allowed is False
    assert response.interpretation == "WATCH"
    assert [section.section_id for section in response.sections] == [
        "PORTFOLIO_BUILDER",
        "ANALYSIS_OVERVIEW",
        "RISK_AND_MODEL_COMPARISON",
        "RISK_DRIVERS",
        "BACKTESTING",
        "DATA_METHODOLOGY_AND_LINEAGE",
    ]
    assert response.header.portfolio_amount.source is not None
    assert response.header.portfolio_amount.source.source_alias == "CURRENT_RISK"
    summary = response.sections[4].backtest_blocks[0]
    assert summary.metrics[0].value.raw_value == "WATCH"
    assert summary.metrics[0].value.source is not None
    assert summary.metrics[0].value.source.source_alias == "BACKTEST"
    cohorts = response.sections[4].backtest_blocks[6].tables[0]
    assert [row.row_id for row in cohorts.rows] == [f"COHORT_{index}" for index in range(10)]
    assert all(row.cells[0].value.availability == "NOT_AVAILABLE" for row in cohorts.rows)


def test_real_sealed_graph_reader_preserves_d145_scope_and_d146_partial_truth() -> None:
    evidence, current, packages = build_real_joined_graph()
    source = PersistenceJoinedBacktestReader(ExactAttemptReader(packages)).read_projection(evidence)

    response = project_joined_dashboard(source, current)

    assert response.status == "PARTIAL"
    assert response.success_headline_allowed is False
    assert source.join_payload["current_risk_historical_mode"] == "STRICT_POINT_IN_TIME"
    assert source.join_payload["backtest_historical_mode"] == "RECONSTRUCTED_RESEARCH"
    assert source.join_payload["current_risk_portfolio_mode"] == ("STATIC_TARGET_WEIGHT_RESEARCH")
    assert source.join_payload["backtest_portfolio_mode"] == "STATIC_TARGET_WEIGHT_RESEARCH"
    completeness = response.sections[4].backtest_blocks[1]
    target = next(
        metric
        for metric in completeness.metrics
        if metric.metric_id == "first_canonical_observation_target"
    )
    assert target.value.raw_value == "2026-07-31"
    assert target.value.source is not None
    assert target.value.source.source_relative_path == (
        "backtest/tables/observation.v2/horizon_sessions=1/target_year=2026/part-00000.parquet"
    )
    cohorts = response.sections[4].backtest_blocks[6].tables[0]
    assert cohorts.column_ids == [
        "cohort_index",
        "confidence_level",
        "scheduled_origin_count",
        "complete_origin_count",
        "gap_count",
        "evidence_tier",
        "tier_cap_reason_code",
    ]
    assert all(
        next(cell for cell in row.cells if cell.column_id == "confidence_level").value.source
        is not None
        for row in cohorts.rows
    )
    assert [section.section_id for section in response.sections] == [
        "PORTFOLIO_BUILDER",
        "ANALYSIS_OVERVIEW",
        "RISK_AND_MODEL_COMPARISON",
        "RISK_DRIVERS",
        "BACKTESTING",
        "DATA_METHODOLOGY_AND_LINEAGE",
    ]


def test_d147_partitioned_locator_is_v2_only_and_remains_path_safe() -> None:
    source_path = "backtest/tables/rolling.v2/window_size=60/part-00000.parquet"
    primary_key: dict[str, str | float | int | bool] = {"window_end_session": "2026-07-31"}
    locator = SourceCellLocatorResponseV2(
        source_alias="BACKTEST",
        source_relative_path=source_path,
        source_schema_name="rolling",
        source_schema_version="2.0",
        source_primary_key=primary_key,
        source_field="estimate",
    )

    assert locator.source_relative_path == source_path
    with pytest.raises(ValidationError):
        SourceCellLocatorResponse(
            source_relative_path=source_path,
            source_schema_name="rolling",
            source_schema_version="2.0",
            source_primary_key=primary_key,
            source_field="estimate",
        )
    with pytest.raises(ValidationError):
        SourceCellLocatorResponseV2(
            source_alias="BACKTEST",
            source_relative_path="backtest/../secret=value",
            source_schema_name="rolling",
            source_schema_version="2.0",
            source_primary_key=primary_key,
            source_field="estimate",
        )


def test_real_sealed_graph_reader_rejects_a_d145_current_mode_mismatch() -> None:
    evidence, _, packages = build_real_joined_graph(
        join_overrides={"current_risk_historical_mode": "RECONSTRUCTED_RESEARCH"}
    )

    with pytest.raises(JoinedDashboardProjectionError) as captured:
        PersistenceJoinedBacktestReader(ExactAttemptReader(packages)).read_projection(evidence)

    assert captured.value.code == FailureCode("PRESENTATION_JOIN_SCOPE_MISMATCH")


def test_joined_projection_rejects_scope_and_prior_evaluation_digest_mismatch() -> None:
    source, current = joined_fixture()
    mismatched_scope = BacktestDashboardSource(
        evidence_package=source.evidence_package,
        evaluation_package=source.evaluation_package,
        join_payload=source.join_payload,
        current_scope_payload=source.current_scope_payload,
        backtest_scope_payload={"different": True},
        blocks=source.blocks,
        warning_codes=source.warning_codes,
        interpretation=source.interpretation,
        read_evidence_cell=source.read_evidence_cell,
    )
    with pytest.raises(JoinedDashboardProjectionError) as scope:
        project_joined_dashboard(mismatched_scope, current)
    assert scope.value.code == FailureCode("PRESENTATION_JOIN_SCOPE_MISMATCH")

    forged_join = dict(source.join_payload)
    forged_join["backtest_seal_digest"] = _seal_digest(source.evidence_package)
    forged = BacktestDashboardSource(
        evidence_package=source.evidence_package,
        evaluation_package=source.evaluation_package,
        join_payload=forged_join,
        current_scope_payload=source.current_scope_payload,
        backtest_scope_payload=source.backtest_scope_payload,
        blocks=source.blocks,
        warning_codes=source.warning_codes,
        interpretation=source.interpretation,
        read_evidence_cell=source.read_evidence_cell,
    )
    with pytest.raises(JoinedDashboardProjectionError) as digest:
        project_joined_dashboard(forged, current)
    assert digest.value.code == FailureCode("PRESENTATION_JOIN_INVALID")

    forged_checksum = dict(source.join_payload)
    forged_checksum["current_risk_checksum_manifest_digest"] = "sha256-" + "0" * 64
    forged = BacktestDashboardSource(
        evidence_package=source.evidence_package,
        evaluation_package=source.evaluation_package,
        join_payload=forged_checksum,
        current_scope_payload=source.current_scope_payload,
        backtest_scope_payload=source.backtest_scope_payload,
        blocks=source.blocks,
        warning_codes=source.warning_codes,
        interpretation=source.interpretation,
        read_evidence_cell=source.read_evidence_cell,
    )
    with pytest.raises(JoinedDashboardProjectionError) as checksum:
        project_joined_dashboard(forged, current)
    assert checksum.value.code == FailureCode("PRESENTATION_JOIN_INVALID")


def test_rolling_trace_selects_latest_100_stored_points_without_math_or_fill() -> None:
    points = tuple(
        JoinedTimelinePoint(
            point_id=f"POINT_{index:03d}",
            label=f"Stored point {index}",
            canonical_sort_key=f"{index:03d}",
            x_locator=_locator("window_end_session", index),
            y_locator=_locator("estimate", index),
        )
        for index in range(105)
    )
    trace = JoinedTimelineTrace(
        trace_id="ROLLING_60_VAR_99",
        title="Stored rolling 60-session evidence",
        accessible_label="Stored rolling 60-session evidence timeline",
        text_alternative="The table lists every returned stored point in canonical order.",
        points=points,
    )
    source, current = joined_fixture(blocks=_blocks(trace=trace))
    response = project_joined_dashboard(source, current)
    returned = response.sections[4].backtest_blocks[4].rolling_traces[0]

    assert returned.total_point_count == 105
    assert returned.returned_point_count == 100
    assert returned.truncated is True
    assert returned.points[0].point_id == "POINT_005"
    assert returned.points[-1].point_id == "POINT_104"
    assert returned.points[0].y.raw_value == 5.0


def test_concrete_adapter_consumes_exact_ordered_typed_d142_rows_without_defaults() -> None:
    class NoStoredTables:
        def table(self, schema_name: str) -> object:
            raise ValueError(schema_name)

    rows = [
        {
            "availability": (
                "AVAILABLE"
                if block_id
                in {
                    "BACKTEST_EVIDENCE_SUMMARY",
                    "BACKTEST_COMPLETENESS",
                    "BACKTEST_FAILURE_COUNTS",
                    "BACKTEST_LINEAGE",
                }
                else "NOT_AVAILABLE"
            ),
            "block_id": block_id,
            "interpretation": (
                "WATCH"
                if block_id in {"BACKTEST_EVIDENCE_SUMMARY", "BACKTEST_PRIMARY_SCREENS"}
                else None
            ),
            "reason_codes": (
                []
                if block_id
                in {
                    "BACKTEST_EVIDENCE_SUMMARY",
                    "BACKTEST_COMPLETENESS",
                    "BACKTEST_FAILURE_COUNTS",
                    "BACKTEST_LINEAGE",
                }
                else ["BACKTEST_PRESENTATION_BLOCK_SOURCE_UNAVAILABLE"]
            ),
        }
        for block_id in _BLOCKS
    ]
    blocks = _build_presentation_blocks(
        NoStoredTables(),
        {
            "aggregate_interpretation": "WATCH",
            "complete_origin_count": 10,
            "evidence_attempt_id": _EVIDENCE_ATTEMPT,
            "evidence_calculation_id": "sha256-" + "d" * 64,
            "evaluation_attempt_id": _EVALUATION_ATTEMPT,
            "evaluation_calculation_id": "sha256-" + "e" * 64,
            "inferential_origin_count": 10,
            "one_session_evidence_class": "DESCRIPTIVE_ONLY",
            "presentation_blocks": rows,
            "protocol_attempt_id": "33333333-3333-4333-8333-333333333333",
            "protocol_calculation_id": "sha256-" + "f" * 64,
            "short_segment_exclusion_count": 0,
            "stream_contract_id": "BACKTEST_SEMANTIC_STREAMS_V1",
            "multiplicity_policy_id": "HOLM_FWER_5_PERCENT_BACKTEST_SCORE_FAMILY_V1",
            "ten_session_evidence_tier": "NOT_ENOUGH_EVIDENCE",
        },
        {
            "backtest_attempt_id": _EVALUATION_ATTEMPT,
            "backtest_calculation_id": "sha256-" + "e" * 64,
        },
    )

    assert [block.block_id for block in blocks] == list(_BLOCKS)
    assert blocks[0].interpretation == "WATCH"
    assert blocks[4].reason_codes == ("BACKTEST_PRESENTATION_BLOCK_SOURCE_UNAVAILABLE",)
    assert len(blocks[6].tables[0].rows) == 10
    assert all(
        cell.availability == "NOT_AVAILABLE"
        and cell.reason_code == "BACKTEST_PRESENTATION_BLOCK_SOURCE_UNAVAILABLE"
        for row in blocks[6].tables[0].rows
        for cell in row.cells
    )

    rows[0], rows[1] = rows[1], rows[0]
    with pytest.raises(JoinedDashboardProjectionError) as invalid_order:
        _build_presentation_blocks(NoStoredTables(), {"presentation_blocks": rows})
    assert invalid_order.value.code == FailureCode("PRESENTATION_JOIN_INVALID")
