from __future__ import annotations

import json
from pathlib import Path

from equity_risk_engine.backtesting.schemas import (
    BACKTEST_JSON_ARTIFACT_PATHS,
    BACKTEST_SCHEMA_CATALOG,
    BACKTEST_TABLE_CONTRACTS,
    require_backtest_schema_catalog,
)
from equity_risk_engine.backtesting.streams import (
    BACKTEST_STREAM_DOMAIN_SEPARATOR,
    FINITE_LR_REPLICATION_LADDER,
    SCORE_REPLICATION_LADDER,
    BacktestSemanticStreamKey,
    BacktestStreamPurpose,
    derive_backtest_stream_evidence,
)
from equity_risk_engine.models.contracts import EvaluationMethod
from equity_risk_engine.simulation.streams import SEMANTIC_STREAM_DOMAIN_SEPARATOR

_PROTOCOL = "sha256-" + "4" * 64
_MODEL = "model-sha256-" + "5" * 64
_SCHEMA_ROOT = Path(__file__).resolve().parents[3] / "schemas"


def test_exact_schema_catalog_paths_keys_fields_and_partitions() -> None:
    assert len(BACKTEST_JSON_ARTIFACT_PATHS) == 7
    assert len(BACKTEST_TABLE_CONTRACTS) == 11
    assert set(BACKTEST_SCHEMA_CATALOG) == {
        *BACKTEST_JSON_ARTIFACT_PATHS,
        *BACKTEST_TABLE_CONTRACTS,
    }
    assert require_backtest_schema_catalog(dict(BACKTEST_SCHEMA_CATALOG)) is BACKTEST_SCHEMA_CATALOG
    schedule = BACKTEST_TABLE_CONTRACTS["schedule"]
    assert schedule.primary_key == (
        "protocol_calculation_id",
        "horizon_sessions",
        "expected_schedule_index",
    )
    assert schedule.arrow_schema.names == [
        "protocol_calculation_id",
        "horizon_sessions",
        "expected_schedule_index",
        "forecast_origin_session",
        "target_session",
        "forecast_information_cutoff_at",
        "cohort_index",
    ]
    assert schedule.render_path(horizon_sessions=10, part_number=3) == (
        "backtest/tables/schedule.v2/horizon_sessions=10/part-00003.parquet"
    )
    assert (
        BACKTEST_TABLE_CONTRACTS["forecast"].render_path(
            horizon_sessions=1, target_year=2026, part_number=0
        )
        == "backtest/tables/forecast.v2/horizon_sessions=1/target_year=2026/part-00000.parquet"
    )
    assert (
        BACKTEST_TABLE_CONTRACTS["rolling"].render_path(window_size=250, part_number=9)
        == "backtest/tables/rolling.v2/window_size=250/part-00009.parquet"
    )
    assert all(
        ".v1" not in contract.relative_path_template
        for contract in BACKTEST_TABLE_CONTRACTS.values()
    )


def test_d136_realization_and_gap_schema_truth_is_exact() -> None:
    realization = BACKTEST_TABLE_CONTRACTS["realization"].arrow_schema
    assert realization.field("realization_calculation_id").nullable
    assert realization.field("realization_attempt_id").nullable
    assert realization.names[14:19] == [
        "terminal_market_snapshot_id",
        "realization_id",
        "source_realization_payload_digest",
        "scoring_pnl",
        "realized_loss",
    ]
    cohort = BACKTEST_TABLE_CONTRACTS["cohort"].arrow_schema
    assert cohort.names[11:15] == [
        "gap_count",
        "gap_run_count",
        "gap_run_lengths",
        "longest_contiguous_segment",
    ]

    context = json.loads(
        (_SCHEMA_ROOT / "backtest-realization.v2.schema.json").read_text(encoding="utf-8")
    )
    assert context["properties"]["status"]["enum"] == ["AVAILABLE", "FAILED"]
    assert "source_realization_payload" in context["required"]
    assert "source_realization_payload_digest" in context["required"]
    evaluation = json.loads(
        (_SCHEMA_ROOT / "backtest-evaluation.v2.schema.json").read_text(encoding="utf-8")
    )
    assert {
        "protocol_reference",
        "source_daily_risk_reference",
        "forecast_sources",
        "realization_sources",
        "scope_counts",
        "common_schedules",
    } <= set(evaluation["required"])
    common = evaluation["$defs"]["commonSchedule"]
    assert {"gap_count", "gap_run_lengths", "longest_contiguous_segment"} <= set(common["required"])
    observation = BACKTEST_TABLE_CONTRACTS["observation"].arrow_schema
    assert "reason_codes" in observation.names
    assert "reason_code" not in observation.names


def test_d137_boundary_and_replication_stream_lineage_is_explicit() -> None:
    observation = BACKTEST_TABLE_CONTRACTS["observation"].arrow_schema
    boundary_index = observation.names.index("boundary_uniform")
    assert observation.names[boundary_index : boundary_index + 2] == [
        "boundary_uniform",
        "boundary_stream_manifest_id",
    ]
    assert observation.field("boundary_stream_manifest_id").nullable

    bootstrap = BACKTEST_TABLE_CONTRACTS["bootstrap-evidence"]
    assert bootstrap.primary_key[-1] == "stream_manifest_id"
    assert bootstrap.arrow_schema.names[8:13] == [
        "stream_manifest_id",
        "stream_purpose",
        "requested_replication_count",
        "used_replication_count",
        "exceedance_count",
    ]
    assert "stream_identity_id" not in bootstrap.arrow_schema.names
    assert "replication_count" not in bootstrap.arrow_schema.names


def test_backtest_stream_identity_is_domain_separated_and_deterministic_without_draws() -> None:
    assert len({BACKTEST_STREAM_DOMAIN_SEPARATOR, SEMANTIC_STREAM_DOMAIN_SEPARATOR}) == 2
    assert FINITE_LR_REPLICATION_LADDER == (100_000, 200_000, 400_000, 800_000, 1_600_000)
    assert SCORE_REPLICATION_LADDER == (10_000, 20_000, 40_000, 80_000, 160_000)
    key = BacktestSemanticStreamKey(
        protocol_calculation_id=_PROTOCOL,
        horizon_sessions=1,
        expected_schedule_index_or_slice=8,
        model_id=_MODEL,
        evaluation_method=EvaluationMethod.ANALYTICAL,
        confidence_level=0.99,
        statistic_id="VAR_BOUNDARY_RANDOMIZATION_V1",
        block_length=None,
        segment_index=None,
        replication_index=None,
        purpose=BacktestStreamPurpose.BOUNDARY_RANDOMIZATION,
    )
    first = derive_backtest_stream_evidence(key=key, root_seed=17)
    second = derive_backtest_stream_evidence(key=key, root_seed=17)
    assert first == second
    assert first.initial_bit_generator_state_sha256.startswith("sha256-")
    assert first.semantic_key_canonical_json == key.canonical_json()


def test_replication_and_segment_applicability_prevents_stream_collision() -> None:
    one = BacktestSemanticStreamKey(
        protocol_calculation_id=_PROTOCOL,
        horizon_sessions=1,
        expected_schedule_index_or_slice="FULL_COMMON_SET",
        model_id=_MODEL,
        evaluation_method=EvaluationMethod.ANALYTICAL,
        confidence_level=0.975,
        statistic_id="LR_UC",
        block_length=None,
        segment_index=None,
        replication_index=0,
        purpose=BacktestStreamPurpose.BERNOULLI_BOOTSTRAP,
    )
    two = BacktestSemanticStreamKey(
        protocol_calculation_id=_PROTOCOL,
        horizon_sessions=1,
        expected_schedule_index_or_slice="FULL_COMMON_SET",
        model_id=_MODEL,
        evaluation_method=EvaluationMethod.ANALYTICAL,
        confidence_level=0.975,
        statistic_id="LR_UC",
        block_length=None,
        segment_index=None,
        replication_index=1,
        purpose=BacktestStreamPurpose.BERNOULLI_BOOTSTRAP,
    )
    assert one.canonical_json() != two.canonical_json()


def test_d138_segmented_stream_requires_exact_paired_scope_and_schema_evidence() -> None:
    paired_scope = "sha256-" + "6" * 64
    segmented = BacktestSemanticStreamKey(
        protocol_calculation_id=_PROTOCOL,
        horizon_sessions=10,
        expected_schedule_index_or_slice="TEN_DAY_COMPLETE_VECTOR",
        model_id=_MODEL,
        evaluation_method=EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
        confidence_level=0.975,
        statistic_id="PAIRED_QUANTILE_SCORE",
        block_length=10,
        segment_index=0,
        replication_index=0,
        purpose=BacktestStreamPurpose.SEGMENTED_STATIONARY_BOOTSTRAP,
        paired_scope_id=paired_scope,
    )
    assert segmented.paired_scope_id == paired_scope
    assert segmented.canonical_payload()["paired_scope_id"] == paired_scope

    bootstrap = BACKTEST_TABLE_CONTRACTS["bootstrap-evidence"].arrow_schema
    assert {
        "segment_manifest_id",
        "complete_origin_count",
        "inferential_origin_count",
        "short_segment_count",
        "short_segment_lengths",
        "effective_block_lengths",
        "cap_reason_codes",
    } <= set(bootstrap.names)
    cohort = BACKTEST_TABLE_CONTRACTS["cohort"].arrow_schema
    assert cohort.names[15:17] == ["evidence_tier", "tier_cap_reason_code"]


def test_d140_realization_child_is_json_only_with_exact_row_projection() -> None:
    context = json.loads(
        (_SCHEMA_ROOT / "backtest-realization.v2.schema.json").read_text(encoding="utf-8")
    )
    required = set(context["required"])
    assert {"scoring_pnl", "realized_loss", "realization_row_logical_digest"} <= required
    assert "realization_table_digest" not in required
    assert "realization_table_digest" not in context["properties"]
