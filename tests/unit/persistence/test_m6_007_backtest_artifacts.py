"""Focused D140/M6-007 sealed backtest artifact tests."""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import cast

import pytest

from equity_risk_engine.backtesting.evaluation import project_evaluation_aggregate_rows
from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.domain.vocabulary import AttemptStatus
from equity_risk_engine.persistence import backtest_artifacts as backtest_module
from equity_risk_engine.persistence.backtest_artifacts import (
    BacktestArtifactError,
    BacktestPackageDependencies,
    BacktestTable,
    backtest_source_cell_read_session,
    backtest_table_logical_digest,
    build_backtest_forecast_sealed_package,
    build_backtest_promotion_assessment_sealed_package,
    build_backtest_protocol_sealed_package,
    build_backtest_realization_sealed_package,
    build_backtest_table,
    exact_sealed_package_reference,
    validate_backtest_graph,
    validate_backtest_package,
    validate_backtest_promotion_assessment_package,
    validated_backtest_package_reference,
)
from equity_risk_engine.persistence.contracts import (
    ArtifactFile,
    PersistenceContractError,
    SealedPackage,
    SourceCellLocator,
    read_sealed_calculation,
    read_source_cell,
)
from tests.unit.persistence.test_m5_001_retail_results import _extended_package
from tests.unit.presentation.m6_008_sealed_graph_fixture import (
    _build_protocol as _build_real_protocol,
)
from tests.unit.presentation.m6_008_sealed_graph_fixture import (
    _terminal_attempt,
    build_real_joined_graph,
)

ATTEMPT_ID = "018f9684-fbb5-4da1-9c48-2efb231209ff"
SHA_A = "sha256-" + "a" * 64


@pytest.fixture(scope="module")
def real_validated_graph() -> tuple[
    backtest_module.ValidatedBacktestPackage,
    backtest_module.ValidatedBacktestPackage,
    backtest_module.ValidatedBacktestPackage,
    tuple[backtest_module.ValidatedBacktestPackage, ...],
    tuple[backtest_module.ValidatedBacktestPackage, ...],
]:
    _, _, packages = build_real_joined_graph()
    selected: dict[RunType, list[backtest_module.ValidatedBacktestPackage]] = {}
    for package in packages.values():
        run_type = read_sealed_calculation(package).run_type
        if run_type is RunType.DAILY_RISK:
            continue
        selected.setdefault(run_type, []).append(validate_backtest_package(package))
    return (
        selected[RunType.BACKTEST_PROTOCOL][0],
        selected[RunType.BACKTEST_EVALUATION_SNAPSHOT][0],
        selected[RunType.BACKTEST_EVIDENCE][0],
        tuple(selected[RunType.BACKTEST_FORECAST]),
        tuple(
            [
                *selected[RunType.HPL_REALIZATION],
                *selected[RunType.TOTAL_RETURN_REALIZATION],
            ]
        ),
    )


def _replace_table_value(
    validated: backtest_module.ValidatedBacktestPackage,
    schema_name: str,
    field: str,
    value: object,
) -> backtest_module.ValidatedBacktestPackage:
    original = validated.table(schema_name)
    rows = [dict(row.as_mapping()) for row in original.rows]
    rows[0][field] = value
    replacement = build_backtest_table(schema_name, rows)
    return replace(
        validated,
        tables=tuple(
            replacement if table.schema_name == schema_name else table for table in validated.tables
        ),
    )


def _replace_evaluation_evidence(
    validated: backtest_module.ValidatedBacktestPackage,
    evidence: dict[str, object],
) -> backtest_module.ValidatedBacktestPackage:
    payload = cast(dict[str, object], validated.document("backtest-evaluation"))
    payload["aggregate_calculation_evidence"] = evidence
    payload["aggregate_calculation_evidence_digest"] = canonical_sha256_id(evidence)
    encoded = canonical_json_bytes(payload)
    return replace(
        validated,
        documents=tuple(
            (schema_name, encoded if schema_name == "backtest-evaluation" else content)
            for schema_name, content in validated.documents
        ),
    )


def test_d146_daily_risk_reference_schema_accepts_only_current_source_statuses() -> None:
    source = backtest_module._schema_source("backtest-evaluation")
    daily_risk_reference = source["properties"]["source_daily_risk_reference"]
    assert daily_risk_reference["allOf"][1]["properties"]["attempt_status"]["enum"] == [
        "COMPLETED",
        "COMPLETED_WITH_WARNINGS",
        "PARTIAL",
    ]


def _calculation() -> CalculationIdentity:
    return CalculationIdentity(
        run_type=RunType.BACKTEST_PROTOCOL,
        as_of_timestamp=datetime(2026, 8, 14, 20, 0, tzinfo=UTC),
        calculation_parameters={"contract": "M6_BACKTEST_CONTRACT_V2"},
        code_source_id="code-source",
        configuration_id="configuration",
    )


def _attempt(calculation: CalculationIdentity, attempt_id: str = ATTEMPT_ID) -> AttemptRecord:
    attempt = AttemptRecord.create(
        calculation.calculation_id,
        attempt_id,
        datetime(2026, 8, 14, 20, 0, tzinfo=UTC),
    )
    attempt = attempt.transition(AttemptStatus.RUNNING, datetime(2026, 8, 14, 20, 0, 1, tzinfo=UTC))
    return attempt.transition(AttemptStatus.COMPLETED, datetime(2026, 8, 14, 20, 0, 2, tzinfo=UTC))


def _schedule(calculation: CalculationIdentity) -> BacktestTable:
    return build_backtest_table(
        "schedule",
        (
            {
                "protocol_calculation_id": calculation.calculation_id,
                "horizon_sessions": 1,
                "expected_schedule_index": 0,
                "forecast_origin_session": date(2026, 7, 30),
                "target_session": date(2026, 7, 31),
                "forecast_information_cutoff_at": datetime(2026, 7, 30, 20, 0, tzinfo=UTC),
                "cohort_index": 0,
            },
            {
                "protocol_calculation_id": calculation.calculation_id,
                "horizon_sessions": 10,
                "expected_schedule_index": 0,
                "forecast_origin_session": date(2026, 7, 30),
                "target_session": date(2026, 8, 14),
                "forecast_information_cutoff_at": datetime(2026, 7, 30, 20, 0, tzinfo=UTC),
                "cohort_index": 0,
            },
        ),
    )


def _protocol(
    calculation: CalculationIdentity, attempt: AttemptRecord, schedule: BacktestTable
) -> dict[str, object]:
    return {
        "backtest_contract_id": "M6_BACKTEST_CONTRACT_V2",
        "schema_name": "backtest-protocol",
        "schema_version": "2.0",
        "protocol_calculation_id": calculation.calculation_id,
        "protocol_attempt_id": attempt.attempt_id,
        "calendar_id": "US_EQUITIES",
        "calendar_version": "XNYS-1970-2100",
        "start_target_date": "2026-07-31",
        "end_target_date": "2026-08-14",
        "retail_portfolio_scope_id": SHA_A,
        "currency": "USD",
        "portfolio_mode": "STATIC_TARGET_WEIGHT_RESEARCH",
        "historical_mode": "RECONSTRUCTED_RESEARCH",
        "history_origin": "PROVIDER_CURRENT_RECONSTRUCTION",
        "provider_id": "TIINGO",
        "provider_policy_id": "TIINGO_ONLY_V1",
        "provider_vintage_domain_id": "sha256-" + "b" * 64,
        "forecast_mode": "HISTORICAL_REPLAY",
        "supported_horizons": [1, 10],
        "candidate_registry": [
            {
                "horizon_sessions": 1,
                "model_id": "model-sha256-" + "1" * 64,
                "model_family": "DELTA_NORMAL",
                "model_configuration_id": "config-sha256-" + "1" * 64,
                "model_semantic_version": "1.0.0",
                "evaluation_method": "ANALYTICAL",
                "role": "CANDIDATE",
            },
            {
                "horizon_sessions": 1,
                "model_id": "model-sha256-" + "2" * 64,
                "model_family": "FILTERED_HISTORICAL_SIMULATION",
                "model_configuration_id": "config-sha256-" + "2" * 64,
                "model_semantic_version": "2.0.0",
                "evaluation_method": "DETERMINISTIC_FILTERED_HISTORICAL_1D",
                "role": "CANDIDATE",
            },
            {
                "horizon_sessions": 1,
                "model_id": "model-sha256-" + "3" * 64,
                "model_family": "HISTORICAL_SIMULATION",
                "model_configuration_id": "config-sha256-" + "3" * 64,
                "model_semantic_version": "2.0.0",
                "evaluation_method": "EMPIRICAL_HISTORICAL",
                "role": "CANDIDATE",
            },
            {
                "horizon_sessions": 1,
                "model_id": "model-sha256-" + "4" * 64,
                "model_family": "STUDENT_T",
                "model_configuration_id": "config-sha256-" + "4" * 64,
                "model_semantic_version": "2.0.0",
                "evaluation_method": "ANALYTICAL_DELTA_T",
                "role": "CANDIDATE",
            },
            {
                "horizon_sessions": 10,
                "model_id": "model-sha256-" + "2" * 64,
                "model_family": "FILTERED_HISTORICAL_SIMULATION",
                "model_configuration_id": "config-sha256-" + "2" * 64,
                "model_semantic_version": "2.0.0",
                "evaluation_method": "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
                "role": "DIAGNOSTIC_CANDIDATE",
            },
            {
                "horizon_sessions": 10,
                "model_id": "model-sha256-" + "3" * 64,
                "model_family": "HISTORICAL_SIMULATION",
                "model_configuration_id": "config-sha256-" + "3" * 64,
                "model_semantic_version": "2.0.0",
                "evaluation_method": "DIRECT_HISTORICAL_10D_CONTROL",
                "role": "MANDATORY_DIAGNOSTIC_CHALLENGER",
            },
        ],
        "model_failure_policy": "REQUIRE_ALL_MODELS",
        "calibration_frequency": "EVERY_FORECAST_SESSION",
        "fit_cache_policy": "EXACT_CONTENT_ADDRESSED_FIT_ONLY_V1",
        "numerical_execution_profile_id": "NUMERICAL_V1",
        "code_source_id": "code-source",
        "configuration_id": "configuration",
        "dependency_lock_id": "dependency-lock",
        "root_seed": "41",
        "scoring_policy_id": "SCORING_V1",
        "bootstrap_policy_ids": ["BOOTSTRAP_V1"],
        "multiplicity_policy_id": "HOLM_FWER_5_PERCENT_BACKTEST_SCORE_FAMILY_V1",
        "regime_policy_id": "REGIME_V1",
        "realization_policy_ids": [
            "STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D",
            "STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION",
        ],
        "planned_comparison_ids": ["FHS_VS_DIRECT_HS_10D_V1"],
        "promotion_gate_policy_id": "D065_PROMOTION_GATES_V1",
        "promotion_minimum_observations": 1000,
        "promotion_target_observations": 1250,
        "accepted_limitation_codes": ["RECONSTRUCTED_RESEARCH_NOT_PROMOTION_ELIGIBLE"],
        "allowed_outcomes": [
            "NO_PRIMARY_MODEL",
            "PROMOTED_BY_OWNER",
            "REJECTED_BY_OWNER",
            "RETAINED_CHALLENGER",
        ],
        "holdout_state": "LOCKED",
        "locked_at": "2026-08-14T20:00:00.000000Z",
        "schedule_row_count": 2,
        "schedule_digest": backtest_table_logical_digest(schedule),
    }


def _package() -> tuple[SealedPackage, BacktestTable]:
    package, _, _ = _build_real_protocol(_extended_package())
    return package, validate_backtest_package(package).table("schedule")


def test_protocol_round_trip_uses_exact_local_catalog_and_qualified_parquet() -> None:
    package, schedule = _package()
    repeated, _ = _package()
    validated = validate_backtest_package(package)

    assert package.files == repeated.files
    reference = exact_sealed_package_reference(package)
    assert reference.calculation_id == package.calculation_id
    assert reference.attempt_id == package.attempt_id
    assert reference.canonical_payload()["schema_catalog"] == [
        {"schema_name": "backtest-protocol", "schema_version": "2.0"},
        {"schema_name": "schedule", "schema_version": "2.0"},
    ]
    assert dict(validated.package.schema_catalog) == {
        "backtest-protocol": "2.0",
        "schedule": "2.0",
    }
    assert validated.table("schedule").rows == schedule.rows
    assert validated.document("backtest-protocol")["schedule_digest"] == (
        backtest_table_logical_digest(schedule)
    )
    paths = [artifact.relative_path for artifact in validated.package.files]
    assert "backtest/tables/schedule.v2/horizon_sessions=1/part-00000.parquet" in paths


def test_exact_json_and_parquet_source_cells_share_validated_session() -> None:
    package, _ = _package()
    validated = validate_backtest_package(package)
    json_locator = SourceCellLocator(
        source_relative_path="backtest/backtest-protocol.v2.json",
        source_schema_name="backtest-protocol",
        source_schema_version="2.0",
        source_primary_key={
            "protocol_calculation_id": validated.package.calculation_id,
            "protocol_attempt_id": validated.package.attempt_id,
        },
        source_field="schedule_row_count",
    )
    parquet_locator = SourceCellLocator(
        source_relative_path=("backtest/tables/schedule.v2/horizon_sessions=1/part-00000.parquet"),
        source_schema_name="schedule",
        source_schema_version="2.0",
        source_primary_key={
            "protocol_calculation_id": validated.package.calculation_id,
            "horizon_sessions": 1,
            "expected_schedule_index": 0,
        },
        source_field="target_session",
    )

    with backtest_source_cell_read_session(validated):
        assert (
            read_source_cell(
                package,
                json_locator,
                expected_attempt_id=validated.package.attempt_id,
                consumed_fields_understood=True,
            )
            == 2
        )
        assert read_source_cell(
            package,
            parquet_locator,
            expected_attempt_id=validated.package.attempt_id,
            consumed_fields_understood=True,
        ) == date(2026, 7, 31)


def test_catalog_and_byte_tampering_fail_closed() -> None:
    package, _ = _package()
    catalog_tampered = replace(
        package,
        schema_catalog=(*package.schema_catalog, ("backtest-evidence", "2.0")),
    )
    with pytest.raises(BacktestArtifactError):
        validate_backtest_package(catalog_tampered)

    path = "backtest/backtest-protocol.v2.json"
    files = tuple(
        ArtifactFile(item.relative_path, item.content + b" ")
        if item.relative_path == path
        else item
        for item in package.files
    )
    with pytest.raises(BacktestArtifactError):
        validate_backtest_package(replace(package, files=files))


def test_noncanonical_document_and_inexact_key_fail_closed() -> None:
    package, schedule = _package()
    calculation = read_sealed_calculation(package)
    attempt = _terminal_attempt(calculation, 1)
    payload = validate_backtest_package(package).document("backtest-protocol")
    noncanonical = json.dumps(payload, indent=2).encode()
    with pytest.raises(BacktestArtifactError) as captured:
        build_backtest_protocol_sealed_package(
            calculation,
            attempt,
            FinancialResultEnvelope(attempt, {"protocol_available": True}),
            noncanonical,
            schedule,
        )
    assert str(captured.value.code) in {
        "BACKTEST_JSON_INVALID",
        "BACKTEST_JSON_SCHEMA_MISMATCH",
    }

    locator = SourceCellLocator(
        source_relative_path="backtest/backtest-protocol.v2.json",
        source_schema_name="backtest-protocol",
        source_schema_version="2.0",
        source_primary_key={"protocol_calculation_id": package.calculation_id},
        source_field="schedule_row_count",
    )
    with pytest.raises(PersistenceContractError) as source_error:
        read_source_cell(
            package,
            locator,
            expected_attempt_id=package.attempt_id,
            consumed_fields_understood=True,
        )
    assert str(source_error.value.code) == "SOURCE_CELL_NOT_FOUND"


def test_realization_package_is_json_only_and_checks_signed_loss_and_row_digest() -> None:
    protocol_package, _ = _package()
    protocol_reference = exact_sealed_package_reference(protocol_package).canonical_payload()
    realization_identity_id = canonical_sha256_id(
        {
            "backtest_contract_id": "M6_BACKTEST_CONTRACT_V2",
            "expected_schedule_index": 0,
            "horizon_sessions": 1,
            "protocol_calculation_id": protocol_package.calculation_id,
            "realization_policy_id": "STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D",
            "run_type": "HPL_REALIZATION",
            "schema_version": "2.0",
        }
    )
    schedule_identity_id = canonical_sha256_id(
        {
            "backtest_contract_id": "M6_BACKTEST_CONTRACT_V2",
            "expected_schedule_index": 0,
            "horizon_sessions": 1,
            "protocol_calculation_id": protocol_package.calculation_id,
            "schema_version": "2.0",
        }
    )
    source_payload = {
        "holdings": [{"security_id": "security-a"}],
        "horizon_sessions": 1,
        "ledger_id": "HPL_1D_LEDGER_V1",
        "origin_date": "2026-07-30",
        "realization_market_snapshot_id": "sha256-" + "f" * 64,
        "realization_policy_id": "STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D",
        "scoring_pnl": -5.0,
        "terminal_date": "2026-07-31",
        "total_pnl": {"denominator": "1", "numerator": "-5"},
        "valuation_origin_id": "sha256-" + "e" * 64,
    }
    realization_id = canonical_sha256_id(source_payload)
    source_payload_digest = canonical_sha256_id(source_payload)
    calculation = CalculationIdentity(
        run_type=RunType.HPL_REALIZATION,
        as_of_timestamp=datetime(2026, 8, 14, 20, 0, tzinfo=UTC),
        calculation_parameters={
            "protocol_calculation_id": protocol_package.calculation_id,
            "realization_identity_id": realization_identity_id,
            "realization_policy_id": "STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D",
            "realization_source_id": realization_id,
            "realization_source_payload_digest": source_payload_digest,
            "schedule_identity_id": schedule_identity_id,
            "target_session": "2026-07-31",
            "valuation_origin_id": "sha256-" + "e" * 64,
        },
        code_source_id="code-source",
        configuration_id="configuration",
        market_snapshot_id="sha256-" + "f" * 64,
        portfolio_snapshot_id="sha256-" + "c" * 64,
    )
    attempt = _attempt(calculation)
    payload: dict[str, object] = {
        "schema_name": "backtest-realization",
        "schema_version": "2.0",
        "protocol_calculation_id": protocol_package.calculation_id,
        "protocol_reference": protocol_reference,
        "realization_calculation_id": calculation.calculation_id,
        "realization_attempt_id": attempt.attempt_id,
        "realization_as_of": "2026-08-14T20:00:00.000000Z",
        "calculation_code_source_id": calculation.code_source_id,
        "calculation_configuration_id": calculation.configuration_id,
        "horizon_sessions": 1,
        "expected_schedule_index": 0,
        "forecast_origin_session": "2026-07-30",
        "target_session": "2026-07-31",
        "run_type": "HPL_REALIZATION",
        "realization_policy_id": "STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D",
        "valuation_origin_id": "sha256-" + "e" * 64,
        "portfolio_snapshot_id": calculation.portfolio_snapshot_id,
        "origin_market_snapshot_id": "sha256-" + "b" * 64,
        "terminal_market_snapshot_id": "sha256-" + "f" * 64,
        "status": "AVAILABLE",
        "failure_code": None,
        "realization_id": realization_id,
        "source_realization_payload": source_payload,
        "source_realization_payload_digest": source_payload_digest,
        "scoring_pnl": -5.0,
        "realized_loss": 5.0,
        "realization_row_logical_digest": SHA_A,
    }
    logical_row = build_backtest_table(
        "realization",
        (
            {
                "protocol_calculation_id": payload["protocol_calculation_id"],
                "horizon_sessions": 1,
                "expected_schedule_index": 0,
                "realization_policy_id": payload["realization_policy_id"],
                "forecast_origin_session": date(2026, 7, 30),
                "target_session": date(2026, 7, 31),
                "realization_calculation_id": calculation.calculation_id,
                "realization_attempt_id": attempt.attempt_id,
                "realization_run_type": "HPL_REALIZATION",
                "realization_status": "AVAILABLE",
                "reason_code": None,
                "valuation_origin_id": payload["valuation_origin_id"],
                "portfolio_snapshot_id": calculation.portfolio_snapshot_id,
                "origin_market_snapshot_id": "sha256-" + "b" * 64,
                "terminal_market_snapshot_id": payload["terminal_market_snapshot_id"],
                "realization_id": payload["realization_id"],
                "source_realization_payload_digest": payload["source_realization_payload_digest"],
                "scoring_pnl": -5.0,
                "realized_loss": 5.0,
            },
        ),
    )
    payload["realization_row_logical_digest"] = backtest_table_logical_digest(logical_row)
    package = build_backtest_realization_sealed_package(
        calculation,
        attempt,
        FinancialResultEnvelope(attempt, {"scoring_pnl": -5.0}),
        payload,
    )

    validated = validate_backtest_package(package)
    assert dict(validated.package.schema_catalog) == {"backtest-realization": "2.0"}
    assert not any(path.endswith(".parquet") for path, _ in validated.documents)
    assert all(not item.relative_path.endswith(".parquet") for item in package.files)

    payload["realized_loss"] = -5.0
    with pytest.raises(BacktestArtifactError) as sign_error:
        build_backtest_realization_sealed_package(
            calculation,
            attempt,
            FinancialResultEnvelope(attempt, {"scoring_pnl": -5.0}),
            payload,
        )
    assert str(sign_error.value.code) == "BACKTEST_REALIZATION_SIGN_MISMATCH"


def test_graph_rejects_a_forecast_with_a_nonmatching_protocol_reference() -> None:
    protocol_package, _ = _package()
    wrong_protocol_id = "sha256-" + "3" * 64
    wrong_protocol_reference = dict(
        exact_sealed_package_reference(protocol_package).canonical_payload()
    )
    wrong_protocol_reference["calculation_id"] = wrong_protocol_id
    model_id = "model-sha256-" + "1" * 64
    forecast_identity_id = canonical_sha256_id(
        {
            "backtest_contract_id": "M6_BACKTEST_CONTRACT_V2",
            "evaluation_method": "ANALYTICAL",
            "expected_schedule_index": 0,
            "horizon_sessions": 1,
            "model_id": model_id,
            "protocol_calculation_id": wrong_protocol_id,
            "schema_version": "2.0",
        }
    )
    schedule_identity_id = "sha256-" + "5" * 64
    model_configuration_id = "config-sha256-" + "6" * 64
    dependency_lock_id = "dependency-lock"
    numerical_execution_profile_id = "numerical-profile"
    ordered_risk_factor_ids = ["risk-factor-a"]
    provider_vintage_domain_id = "sha256-" + "7" * 64
    calculation = CalculationIdentity(
        run_type=RunType.BACKTEST_FORECAST,
        as_of_timestamp=datetime(2026, 7, 30, 20, 0, tzinfo=UTC),
        calculation_parameters={
            "backtest_contract_id": "M6_BACKTEST_CONTRACT_V2",
            "dependency_lock_id": dependency_lock_id,
            "evaluation_method": "ANALYTICAL",
            "forecast_identity_id": forecast_identity_id,
            "forecast_origin_session": "2026-07-30",
            "forecast_timing": {
                "forecast_information_cutoff_at": "2026-07-30T20:00:00.000000Z",
                "forecast_issued_at": None,
                "mode": "HISTORICAL_REPLAY",
                "reason_code": "HISTORICAL_REPLAY_NO_ORIGINAL_ISSUE_INSTANT",
            },
            "horizon_sessions": 1,
            "model_id": model_id,
            "model_semantic_version": "1.0.0",
            "numerical_execution_profile_id": numerical_execution_profile_id,
            "ordered_risk_factor_ids": ordered_risk_factor_ids,
            "protocol_calculation_id": wrong_protocol_id,
            "provider_vintage_available_at": "2026-07-30T20:00:00.000000Z",
            "provider_vintage_domain_id": provider_vintage_domain_id,
            "return_snapshot_id": "sha256-" + "4" * 64,
            "schedule_identity_id": schedule_identity_id,
            "target_session": "2026-07-31",
        },
        code_source_id="code-source",
        configuration_id=model_configuration_id,
        market_snapshot_id="sha256-" + "b" * 64,
        portfolio_snapshot_id="sha256-" + "c" * 64,
    )
    attempt = _attempt(calculation, "218f9684-fbb5-4da1-9c48-2efb231209ff")
    fitted_model_id = "fitted-model-sha256-" + "2" * 64
    table = build_backtest_table(
        "forecast",
        (
            {
                "protocol_calculation_id": wrong_protocol_id,
                "horizon_sessions": 1,
                "expected_schedule_index": 0,
                "forecast_origin_session": date(2026, 7, 30),
                "target_session": date(2026, 7, 31),
                "model_id": model_id,
                "evaluation_method": "ANALYTICAL",
                "confidence_level": 0.99,
                "risk_measure": "VAR",
                "forecast_calculation_id": calculation.calculation_id,
                "forecast_attempt_id": attempt.attempt_id,
                "forecast_status": "AVAILABLE",
                "reason_code": None,
                "forecast_mode": "HISTORICAL_REPLAY",
                "forecast_information_cutoff_at": datetime(2026, 7, 30, 20, 0, tzinfo=UTC),
                "forecast_issued_at": None,
                "portfolio_snapshot_id": calculation.portfolio_snapshot_id,
                "market_snapshot_id": calculation.market_snapshot_id,
                "return_snapshot_id": "sha256-" + "4" * 64,
                "provider_vintage_id": "provider-vintage",
                "model_semantic_version": "1.0.0",
                "fitted_model_id": fitted_model_id,
                "raw_forecast": 10.0,
                "public_forecast": 10.0,
                "predictive_mass_above": None,
                "predictive_mass_at": None,
                "predictive_boundary_weight": None,
            },
        ),
    )
    context = {
        "schema_name": "backtest-forecast",
        "schema_version": "2.0",
        "protocol_calculation_id": wrong_protocol_id,
        "protocol_reference": wrong_protocol_reference,
        "forecast_calculation_id": calculation.calculation_id,
        "forecast_attempt_id": attempt.attempt_id,
        "horizon_sessions": 1,
        "expected_schedule_index": 0,
        "forecast_origin_session": "2026-07-30",
        "target_session": "2026-07-31",
        "schedule_identity_id": schedule_identity_id,
        "forecast_mode": "HISTORICAL_REPLAY",
        "forecast_information_cutoff_at": "2026-07-30T20:00:00.000000Z",
        "forecast_issued_at": None,
        "timing_reason_code": "HISTORICAL_REPLAY_NO_ORIGINAL_ISSUE_INSTANT",
        "model_id": model_id,
        "model_configuration_id": model_configuration_id,
        "model_code_source_id": calculation.code_source_id,
        "fitted_model_id": fitted_model_id,
        "evaluation_method": "ANALYTICAL",
        "model_semantic_version": "1.0.0",
        "dependency_lock_id": dependency_lock_id,
        "numerical_execution_profile_id": numerical_execution_profile_id,
        "portfolio_snapshot_id": calculation.portfolio_snapshot_id,
        "market_snapshot_id": calculation.market_snapshot_id,
        "return_snapshot_id": "sha256-" + "4" * 64,
        "ordered_risk_factor_ids": ordered_risk_factor_ids,
        "provider_vintage_id": "provider-vintage",
        "provider_vintage_domain_id": provider_vintage_domain_id,
        "provider_vintage_available_at": "2026-07-30T20:00:00.000000Z",
        "status": "AVAILABLE",
        "failure_code": None,
        "forecast_table_digest": backtest_table_logical_digest(table),
    }
    forecast_package = build_backtest_forecast_sealed_package(
        calculation,
        attempt,
        FinancialResultEnvelope(attempt, {"forecast_available": True}),
        context,
        table,
    )
    reference = validated_backtest_package_reference(
        forecast_package,
        expected_protocol_calculation_id=wrong_protocol_id,
        expected_domain_identity_id=forecast_identity_id,
    )
    assert reference.protocol_calculation_id == wrong_protocol_id
    assert reference.domain_identity_id == forecast_identity_id

    with pytest.raises(BacktestArtifactError) as graph_error:
        validate_backtest_graph(
            BacktestPackageDependencies(
                protocol=protocol_package,
                forecasts=(forecast_package,),
            )
        )
    assert str(graph_error.value.code) == "BACKTEST_GRAPH_REFERENCE_MISMATCH"


def test_d143_d145_join_requires_exact_digests_and_source_qualified_modes() -> None:
    join = {
        "schema_name": "dashboard-source-join",
        "schema_version": "2.0",
        "scope_id": "sha256-" + "1" * 64,
        "current_risk_calculation_id": "sha256-" + "2" * 64,
        "current_risk_attempt_id": "418f9684-fbb5-4da1-9c48-2efb231209ff",
        "current_risk_calculation_manifest_digest": "sha256-" + "3" * 64,
        "current_risk_attempt_manifest_digest": "sha256-" + "4" * 64,
        "current_risk_checksum_manifest_digest": "sha256-" + "5" * 64,
        "current_risk_seal_digest": "sha256-" + "6" * 64,
        "backtest_calculation_id": "sha256-" + "7" * 64,
        "backtest_attempt_id": "518f9684-fbb5-4da1-9c48-2efb231209ff",
        "backtest_calculation_manifest_digest": "sha256-" + "8" * 64,
        "backtest_attempt_manifest_digest": "sha256-" + "9" * 64,
        "backtest_checksum_manifest_digest": "sha256-" + "a" * 64,
        "backtest_seal_digest": "sha256-" + "b" * 64,
        "source_aliases": ["CURRENT_RISK", "BACKTEST"],
        "portfolio_currency": "USD",
        "provider_policy_id": "TIINGO_ONLY_V1",
        "current_risk_provider_vintage_id": "provider-vintage",
        "current_risk_benchmark_provider_vintage_id": "benchmark-vintage",
        "backtest_provider_vintage_domain_id": "sha256-" + "c" * 64,
        "calendar_id": "US_EQUITIES",
        "calendar_version": "XNYS-1970-2100",
        "current_risk_portfolio_mode": "STATIC_TARGET_WEIGHT_RESEARCH",
        "current_risk_historical_mode": "STRICT_POINT_IN_TIME",
        "backtest_portfolio_mode": "HISTORICAL_SNAPSHOT_SCHEDULE",
        "backtest_historical_mode": "RECONSTRUCTED_RESEARCH",
        "realization_policy_ids": ["HPL_FROZEN_POSITION_1D_V1"],
    }
    encoded = backtest_module._encode_document(join, "dashboard-source-join")
    decoded = json.loads(encoded)
    assert decoded["backtest_checksum_manifest_digest"] == "sha256-" + "a" * 64
    assert decoded["current_risk_historical_mode"] != decoded["backtest_historical_mode"]
    assert decoded["current_risk_portfolio_mode"] != decoded["backtest_portfolio_mode"]

    for field in (
        "current_risk_checksum_manifest_digest",
        "backtest_checksum_manifest_digest",
    ):
        invalid = dict(join)
        invalid.pop(field)
        with pytest.raises(BacktestArtifactError):
            backtest_module._encode_document(invalid, "dashboard-source-join")

    legacy = dict(join)
    for field in (
        "current_risk_provider_vintage_id",
        "current_risk_benchmark_provider_vintage_id",
        "backtest_provider_vintage_domain_id",
        "current_risk_portfolio_mode",
        "current_risk_historical_mode",
        "backtest_portfolio_mode",
        "backtest_historical_mode",
    ):
        legacy.pop(field)
    legacy.update(
        provider_vintage_domain_id="provider-vintage",
        portfolio_mode="STATIC_TARGET_WEIGHT_RESEARCH",
        historical_mode="RECONSTRUCTED_RESEARCH",
    )
    with pytest.raises(BacktestArtifactError):
        backtest_module._encode_document(legacy, "dashboard-source-join")


def test_d149_evaluation_and_evidence_preserve_exact_logical_digests(
    real_validated_graph: tuple[
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        tuple[backtest_module.ValidatedBacktestPackage, ...],
        tuple[backtest_module.ValidatedBacktestPackage, ...],
    ],
) -> None:
    _, evaluation, evidence, forecasts, realizations = real_validated_graph
    evaluation_payload = evaluation.document("backtest-evaluation")
    evidence_payload = evidence.document("backtest-evidence")
    expected_result_digests = {
        name: digest for name, digest in evaluation.table_digests.items() if name != "realization"
    }

    assert evaluation_payload["result_table_digests"] == expected_result_digests
    assert evidence_payload["table_digests"] == expected_result_digests
    assert (
        evidence_payload["evaluation_input_logical_digest"]
        == (evaluation_payload["input_logical_digest"])
    )
    assert (
        evidence_payload["evaluation_output_logical_digest"]
        == (evaluation_payload["output_logical_digest"])
    )
    for child in forecasts:
        payload = child.document("backtest-forecast")
        calculation = read_sealed_calculation(child.package)
        assert json.loads(calculation.calculation_parameters_json) == (
            backtest_module._forecast_calculation_parameters(payload)
        )
    for child in realizations:
        payload = child.document("backtest-realization")
        calculation = read_sealed_calculation(child.package)
        assert json.loads(calculation.calculation_parameters_json) == (
            backtest_module._realization_calculation_parameters(payload)
        )


@pytest.mark.parametrize("node_kind", tuple(backtest_module.BacktestNodeKind))
@pytest.mark.parametrize("mutation", ("missing", "extra", "substitution"))
def test_every_backtest_node_kind_requires_the_complete_exact_calculation_preimage(
    node_kind: backtest_module.BacktestNodeKind,
    mutation: str,
    real_validated_graph: tuple[
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        tuple[backtest_module.ValidatedBacktestPackage, ...],
        tuple[backtest_module.ValidatedBacktestPackage, ...],
    ],
) -> None:
    protocol, evaluation, evidence, forecasts, realizations = real_validated_graph
    expected: dict[str, object]
    actual: dict[str, object]
    if node_kind is backtest_module.BacktestNodeKind.PROMOTION_ASSESSMENT:
        promotion_payload = {
            "assessment_policy_id": "D144_POST_EVIDENCE_PROMOTION_ASSESSMENT_V1",
            "assessments": [],
            "evidence_reference": {},
            "holdout_lifecycle_id": "sha256-" + "1" * 64,
            "holdout_state": "SPENT",
            "independent_audit_id": "audit-pass",
            "protocol_calculation_id": protocol.package.calculation_id,
            "source_baseline_attestation_id": "sha256-" + "2" * 64,
        }
        expected = backtest_module._promotion_calculation_parameters(promotion_payload)
        actual = deepcopy(expected)
    else:
        selected = {
            backtest_module.BacktestNodeKind.PROTOCOL: protocol,
            backtest_module.BacktestNodeKind.FORECAST: forecasts[0],
            backtest_module.BacktestNodeKind.REALIZATION: realizations[0],
            backtest_module.BacktestNodeKind.EVALUATION: evaluation,
            backtest_module.BacktestNodeKind.EVIDENCE: evidence,
        }[node_kind]
        payload = cast(
            dict[str, object],
            selected.document(backtest_module._NODE_JSON_SCHEMAS[node_kind][0]),
        )
        if node_kind is backtest_module.BacktestNodeKind.PROTOCOL:
            expected = cast(dict[str, object], payload["calculation_parameters"])
        elif node_kind is backtest_module.BacktestNodeKind.FORECAST:
            expected = backtest_module._forecast_calculation_parameters(payload)
        elif node_kind is backtest_module.BacktestNodeKind.REALIZATION:
            expected = backtest_module._realization_calculation_parameters(payload)
        elif node_kind is backtest_module.BacktestNodeKind.EVALUATION:
            expected = backtest_module._evaluation_calculation_parameters(payload)
        else:
            expected = backtest_module._evidence_calculation_parameters(payload)
        actual = cast(
            dict[str, object],
            json.loads(read_sealed_calculation(selected.package).calculation_parameters_json),
        )
    backtest_module._require_exact_calculation_preimage(node_kind, actual, expected)

    tampered = deepcopy(actual)
    if mutation == "missing":
        tampered.pop(sorted(tampered)[0])
    elif mutation == "extra":
        tampered["unexpected_preimage_field"] = "FORGED"
    else:
        tampered[sorted(tampered)[0]] = "FORGED"
    with pytest.raises(BacktestArtifactError) as failure:
        backtest_module._require_exact_calculation_preimage(
            node_kind,
            tampered,
            expected,
        )
    assert failure.value.field == "calculation_parameters"


def test_d149_all_seven_aggregate_families_recompute_exactly_from_typed_evidence(
    real_validated_graph: tuple[
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        tuple[backtest_module.ValidatedBacktestPackage, ...],
        tuple[backtest_module.ValidatedBacktestPackage, ...],
    ],
) -> None:
    _, evaluation, _, _, _ = real_validated_graph
    evidence = evaluation.document("backtest-evaluation")["aggregate_calculation_evidence"]
    projected = project_evaluation_aggregate_rows(evidence)

    assert {name.value for name in projected} == {
        "summary",
        "rolling",
        "regime",
        "score-comparison",
        "bootstrap-evidence",
        "cohort",
        "failure-count",
    }
    for table_name, expected_rows in projected.items():
        assert tuple(row.as_mapping() for row in evaluation.table(table_name.value).rows) == (
            expected_rows
        )


@pytest.mark.parametrize("mutation", ("unknown_source", "wrong_family", "extra_payload"))
def test_d149_source_kind_and_source_payload_tampering_fail_closed(
    mutation: str,
    real_validated_graph: tuple[
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        tuple[backtest_module.ValidatedBacktestPackage, ...],
        tuple[backtest_module.ValidatedBacktestPackage, ...],
    ],
) -> None:
    _, evaluation, _, _, _ = real_validated_graph
    evidence = deepcopy(
        evaluation.document("backtest-evaluation")["aggregate_calculation_evidence"]
    )
    record = evidence["families"]["summary"][0]
    if mutation == "unknown_source":
        record["source_kind"] = "FREE_FORM_AGGREGATE_SOURCE"
    elif mutation == "wrong_family":
        record["source_kind"] = "ROLLING_WINDOW_RESULT"
    else:
        record["typed_output"]["forged_field"] = 1

    with pytest.raises(ValueError, match="BACKTEST_AGGREGATE_EVIDENCE_INVALID"):
        project_evaluation_aggregate_rows(evidence)


@pytest.mark.parametrize(
    "family_name",
    (
        "summary",
        "rolling",
        "regime",
        "score-comparison",
        "bootstrap-evidence",
        "cohort",
        "failure-count",
    ),
)
@pytest.mark.parametrize(
    "mutation",
    ("omission", "duplication", "same_kind_scope_substitution", "extra"),
)
def test_d149_exact_source_inventory_fails_closed_for_every_family(
    family_name: str,
    mutation: str,
    real_validated_graph: tuple[
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        tuple[backtest_module.ValidatedBacktestPackage, ...],
        tuple[backtest_module.ValidatedBacktestPackage, ...],
    ],
) -> None:
    protocol, evaluation, _, _, _ = real_validated_graph
    evidence = deepcopy(
        cast(
            dict[str, object],
            evaluation.document("backtest-evaluation")["aggregate_calculation_evidence"],
        )
    )
    families = cast(dict[str, object], evidence["families"])
    records = cast(list[dict[str, object]], families[family_name])
    if mutation == "omission":
        records.pop(0)
    elif mutation == "duplication":
        records.append(deepcopy(records[0]))
    else:
        substituted = deepcopy(records[0])
        scope = cast(dict[str, object], substituted["scope"])
        scope["slice_id"] = f"{scope['slice_id']}_{mutation.upper()}"
        if mutation == "same_kind_scope_substitution":
            records[0] = substituted
        else:
            records.append(substituted)
    tampered = _replace_evaluation_evidence(evaluation, evidence)

    with pytest.raises(BacktestArtifactError) as failure:
        backtest_module._require_persisted_evaluation_aggregates(
            tampered,
            protocol=protocol,
        )
    if family_name == "failure-count" and mutation == "omission":
        # This fixture has the sole required NO_FAILURE record, so schema minItems
        # rejects its omission before the inventory read boundary is reached.
        assert str(failure.value.code) == "BACKTEST_JSON_SCHEMA_MISMATCH"
        assert failure.value.field == "backtest-evaluation"
    else:
        assert str(failure.value.code) == "BACKTEST_EVALUATION_AGGREGATE_MISMATCH"
        assert failure.value.field == "calculation_evidence"


@pytest.mark.parametrize("field", ("input_logical_digest", "output_logical_digest"))
def test_d149_evaluation_digest_tampering_fails_closed(
    field: str,
    real_validated_graph: tuple[
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        tuple[backtest_module.ValidatedBacktestPackage, ...],
        tuple[backtest_module.ValidatedBacktestPackage, ...],
    ],
) -> None:
    _, evaluation, _, _, _ = real_validated_graph
    payload = evaluation.document("backtest-evaluation")
    payload[field] = "sha256-" + "0" * 64

    with pytest.raises(BacktestArtifactError) as failure:
        backtest_module._require_evaluation_contract(payload, evaluation)
    assert str(failure.value.code) == "BACKTEST_LOGICAL_DIGEST_MISMATCH"


@pytest.mark.parametrize(
    ("field", "value", "error_field"),
    (
        ("raw_var", 11.0, "observation_values"),
        ("quantile_score", 999.0, "observation_scores"),
    ),
)
def test_d149_source_and_derived_observation_tampering_fails_closed(
    field: str,
    value: object,
    error_field: str,
    real_validated_graph: tuple[
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        tuple[backtest_module.ValidatedBacktestPackage, ...],
        tuple[backtest_module.ValidatedBacktestPackage, ...],
    ],
) -> None:
    _, evaluation, _, forecasts, realizations = real_validated_graph
    tampered = _replace_table_value(evaluation, "observation", field, value)

    with pytest.raises(BacktestArtifactError) as failure:
        backtest_module._require_observation_source_values(
            tampered,
            forecasts=forecasts,
            realizations=realizations,
        )
    assert failure.value.field == error_field


@pytest.mark.parametrize(
    ("schema_name", "field", "value", "error_field"),
    (
        ("summary", "estimate", 123.0, "summary_typed_output"),
        ("rolling", "estimate", 123.0, "rolling_typed_output"),
        ("regime", "estimate", 123.0, "regime_typed_output"),
        (
            "score-comparison",
            "multiplicity_policy_id",
            "FORGED",
            "score-comparison_typed_output",
        ),
        (
            "bootstrap-evidence",
            "requested_replication_count",
            123,
            "bootstrap-evidence_typed_output",
        ),
        ("cohort", "gap_count", 123, "cohort_typed_output"),
        ("failure-count", "failure_count", 123, "failure-count_typed_output"),
    ),
)
def test_d149_each_aggregate_family_tampering_fails_closed(
    schema_name: str,
    field: str,
    value: object,
    error_field: str,
    real_validated_graph: tuple[
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        tuple[backtest_module.ValidatedBacktestPackage, ...],
        tuple[backtest_module.ValidatedBacktestPackage, ...],
    ],
) -> None:
    protocol, evaluation, _, _, _ = real_validated_graph
    tampered = _replace_table_value(evaluation, schema_name, field, value)

    with pytest.raises(BacktestArtifactError) as failure:
        backtest_module._require_persisted_evaluation_aggregates(
            tampered,
            protocol=protocol,
        )
    assert failure.value.field == error_field


def test_d149_evidence_interpretation_tampering_fails_closed(
    real_validated_graph: tuple[
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        tuple[backtest_module.ValidatedBacktestPackage, ...],
        tuple[backtest_module.ValidatedBacktestPackage, ...],
    ],
) -> None:
    _, evaluation, evidence, _, _ = real_validated_graph
    evaluation_payload = evaluation.document("backtest-evaluation")
    evidence_payload = evidence.document("backtest-evidence")
    evidence_payload["aggregate_interpretation"] = "CONCERN"

    with pytest.raises(BacktestArtifactError) as failure:
        backtest_module._require_evidence_result_relationships(
            evidence_payload,
            evaluation=evaluation,
            evaluation_context=evaluation_payload,
        )
    assert str(failure.value.code) == "BACKTEST_EVIDENCE_RESULT_MISMATCH"


def test_d149_evidence_presentation_state_tampering_fails_closed(
    real_validated_graph: tuple[
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        tuple[backtest_module.ValidatedBacktestPackage, ...],
        tuple[backtest_module.ValidatedBacktestPackage, ...],
    ],
) -> None:
    _, evaluation, evidence, _, _ = real_validated_graph
    evaluation_payload = evaluation.document("backtest-evaluation")
    evidence_payload = evidence.document("backtest-evidence")
    blocks = deepcopy(evidence_payload["presentation_blocks"])
    blocks[4]["availability"] = "AVAILABLE"
    blocks[4]["reason_codes"] = []
    evidence_payload["presentation_blocks"] = blocks

    with pytest.raises(BacktestArtifactError) as failure:
        backtest_module._require_evidence_result_relationships(
            evidence_payload,
            evaluation=evaluation,
            evaluation_context=evaluation_payload,
        )
    assert str(failure.value.code) == "BACKTEST_EVIDENCE_RESULT_MISMATCH"


def test_d153_public_protocol_bounds_use_only_one_session_targets(
    real_validated_graph: tuple[
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        backtest_module.ValidatedBacktestPackage,
        tuple[backtest_module.ValidatedBacktestPackage, ...],
        tuple[backtest_module.ValidatedBacktestPackage, ...],
    ],
) -> None:
    protocol, _, _, _, _ = real_validated_graph
    payload = protocol.document("backtest-protocol")
    schedule = protocol.table("schedule")
    one_session_targets = [
        cast(date, row["target_session"]) for row in schedule.rows if row["horizon_sessions"] == 1
    ]
    ten_session_targets = [
        cast(date, row["target_session"]) for row in schedule.rows if row["horizon_sessions"] == 10
    ]
    assert payload["start_target_date"] == min(one_session_targets).isoformat()
    assert payload["end_target_date"] == max(one_session_targets).isoformat()
    assert max(ten_session_targets) > max(one_session_targets)

    tampered = deepcopy(payload)
    tampered["end_target_date"] = max(ten_session_targets).isoformat()
    tampered["calculation_parameters"]["end_target_date"] = tampered["end_target_date"]
    with pytest.raises(BacktestArtifactError) as failure:
        backtest_module._require_protocol_contract(tampered, schedule, field="schedule")
    assert str(failure.value.code) == "BACKTEST_PROTOCOL_SCHEDULE_MISMATCH"


def test_d140_evaluation_and_evidence_require_every_aggregate_family() -> None:
    aggregate_names = {
        "bootstrap-evidence",
        "cohort",
        "failure-count",
        "regime",
        "rolling",
        "score-comparison",
        "summary",
    }
    assert (
        backtest_module._NODE_REQUIRED_TABLES[backtest_module.BacktestNodeKind.EVALUATION]
        == {"realization", "observation"} | aggregate_names
    )
    assert (
        backtest_module._NODE_REQUIRED_TABLES[backtest_module.BacktestNodeKind.EVIDENCE]
        == {"observation"} | aggregate_names
    )


def test_d144_promotion_assessment_is_a_distinct_json_only_completed_package() -> None:
    protocol_package, schedule = _package()
    protocol = validate_backtest_package(protocol_package).document("backtest-protocol")
    gate_ids = (
        "CLEAN_ACCEPTED_SOURCE",
        "PROTOCOL_LOCKED_BEFORE_OPEN",
        "STRICT_POINT_IN_TIME_SNAPSHOT_SCHEDULE",
        "REQUIRE_ALL_MODELS",
        "MINIMUM_COMPLETE_COMMON_OBSERVATIONS",
        "NO_UNRESOLVED_CORE_FAILURE",
        "NO_INELIGIBLE_FALLBACK_OR_STALE_FIT",
        "REQUIRED_OUTPUTS_AND_CONTRIBUTIONS",
        "NUMERICAL_UNCERTAINTY_AND_CONVERGENCE",
        "NO_PREVENTABLE_REQUIRED_TEST_GAP",
        "INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL",
    )
    evidence_reference = {
        "attempt_id": "618f9684-fbb5-4da1-9c48-2efb231209ff",
        "attempt_manifest_hash": "sha256-" + "1" * 64,
        "attempt_status": "COMPLETED",
        "calculation_id": "sha256-" + "2" * 64,
        "calculation_manifest_hash": "sha256-" + "3" * 64,
        "checksum_manifest_hash": "sha256-" + "4" * 64,
        "package_logical_digest": "sha256-" + "5" * 64,
        "run_type": "BACKTEST_EVIDENCE",
        "schema_catalog": [{"schema_name": "backtest-evidence", "schema_version": "2.0"}],
        "seal_hash": "sha256-" + "6" * 64,
    }
    candidate_registry = protocol["candidate_registry"]
    assert isinstance(candidate_registry, list)

    control_kinds = (
        ("CLEAN_ACCEPTED_SOURCE", "SOURCE_BASELINE", "sha256-" + "8" * 64),
        (
            "NO_UNRESOLVED_CORE_FAILURE",
            "SEALED_EVIDENCE_EVALUATOR",
            evidence_reference["package_logical_digest"],
        ),
        (
            "NO_INELIGIBLE_FALLBACK_OR_STALE_FIT",
            "SEALED_EVIDENCE_EVALUATOR",
            evidence_reference["package_logical_digest"],
        ),
        (
            "REQUIRED_OUTPUTS_AND_CONTRIBUTIONS",
            "SEALED_EVIDENCE_EVALUATOR",
            evidence_reference["package_logical_digest"],
        ),
        (
            "NUMERICAL_UNCERTAINTY_AND_CONVERGENCE",
            "NUMERICAL_VALIDATOR",
            evidence_reference["package_logical_digest"],
        ),
        (
            "NO_PREVENTABLE_REQUIRED_TEST_GAP",
            "TEST_QUALIFICATION_AUDITOR",
            evidence_reference["package_logical_digest"],
        ),
        (
            "INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL",
            "INDEPENDENT_AUDITOR",
            "sha256-" + "9" * 64,
        ),
        (
            "MATERIAL_STATISTICAL_CONCERN",
            "SEALED_EVIDENCE_EVALUATOR",
            evidence_reference["package_logical_digest"],
        ),
    )

    def control_attestations(candidate: dict[str, object]) -> list[dict[str, object]]:
        fitted_identity = canonical_sha256_id(
            {
                "evaluation_method": candidate["evaluation_method"],
                "horizon_sessions": candidate["horizon_sessions"],
                "model_id": candidate["model_id"],
            }
        )
        output: list[dict[str, object]] = []
        for control_kind, issuer, evidence_id in control_kinds:
            payload = {
                "control_kind": control_kind,
                "evaluation_instant": "2026-08-14T20:59:59.000000Z",
                "evaluation_method": candidate["evaluation_method"],
                "evidence_or_attestation_id": evidence_id,
                "fitted_configuration_identity": fitted_identity,
                "horizon_sessions": candidate["horizon_sessions"],
                "issuer": issuer,
                "model_configuration_id": candidate["model_configuration_id"],
                "model_id": candidate["model_id"],
                "model_semantic_version": candidate["model_semantic_version"],
                "outcome": "SATISFIED",
                "reason_codes": [],
            }
            output.append({"canonical_digest": canonical_sha256_id(payload), **payload})
        return output

    assessments = [
        {
            "blocking_reason_codes": [],
            "candidate_state": "NOT_EVALUATED",
            "complete_common_observation_count": 0,
            "control_attestations": control_attestations(candidate),
            "evaluation_method": candidate["evaluation_method"],
            "fitted_configuration_identity": canonical_sha256_id(
                {
                    "evaluation_method": candidate["evaluation_method"],
                    "horizon_sessions": candidate["horizon_sessions"],
                    "model_id": candidate["model_id"],
                }
            ),
            "full_common_schedule": False,
            "gate_results": [
                {
                    "evidence_reference_ids": [],
                    "gate_id": gate_id,
                    "reason_codes": [],
                    "status": "NOT_EVALUATED",
                }
                for gate_id in gate_ids
            ],
            "horizon_sessions": candidate["horizon_sessions"],
            "longest_consecutive_common_observation_count": 0,
            "material_concern_codes": [],
            "model_configuration_id": candidate["model_configuration_id"],
            "model_id": candidate["model_id"],
            "model_semantic_version": candidate["model_semantic_version"],
            "runtime_promotion_permitted": False,
        }
        for candidate in sorted(
            candidate_registry,
            key=lambda row: (
                row["horizon_sessions"],
                row["model_id"],
                row["evaluation_method"],
            ),
        )
    ]
    parameters = {
        "assessment_policy_id": "D144_POST_EVIDENCE_PROMOTION_ASSESSMENT_V1",
        "evidence_reference": evidence_reference,
        "holdout_lifecycle_id": "sha256-" + "7" * 64,
        "holdout_state": "SPENT",
        "independent_audit_id": "audit-pass",
        "protocol_calculation_id": protocol_package.calculation_id,
        "source_baseline_attestation_id": "sha256-" + "8" * 64,
        "assessments": assessments,
    }
    calculation = CalculationIdentity(
        run_type=RunType.BACKTEST_PROMOTION_ASSESSMENT,
        as_of_timestamp=datetime(2026, 8, 14, 21, 0, tzinfo=UTC),
        calculation_parameters=parameters,
        code_source_id="code-source",
        configuration_id="configuration",
    )
    attempt = _attempt(calculation, "718f9684-fbb5-4da1-9c48-2efb231209ff")
    document = {
        **parameters,
        "assessed_at": "2026-08-14T21:00:00.000000Z",
        "assessment_attempt_id": attempt.attempt_id,
        "assessment_calculation_id": calculation.calculation_id,
        "schema_name": "promotion-assessment",
        "schema_version": "2.0",
    }
    package = build_backtest_promotion_assessment_sealed_package(
        calculation,
        attempt,
        FinancialResultEnvelope(attempt, {"assessment_available": True}),
        document,
    )
    validated = validate_backtest_promotion_assessment_package(package)

    assert dict(validated.package.schema_catalog) == {"promotion-assessment": "2.0"}
    assert all(not item.relative_path.endswith(".parquet") for item in package.files)
    assert validated.document("promotion-assessment")["assessments"] == assessments

    common_schedules = [
        {
            "complete_indices": [],
            "gap_count": 1,
            "gap_run_lengths": [1],
            "horizon_sessions": horizon,
            "longest_contiguous_segment": 0,
            "scheduled_indices": [0],
        }
        for horizon in (1, 10)
    ]
    backtest_module._require_promotion_assessment_graph_payload(
        document,
        protocol_calculation_id=protocol_package.calculation_id,
        evidence_reference=evidence_reference,
        candidate_registry=candidate_registry,
        common_schedules=common_schedules,
    )
    forged_reference = dict(evidence_reference)
    forged_reference["checksum_manifest_hash"] = "sha256-" + "0" * 64
    with pytest.raises(BacktestArtifactError) as graph_error:
        backtest_module._require_promotion_assessment_graph_payload(
            document,
            protocol_calculation_id=protocol_package.calculation_id,
            evidence_reference=forged_reference,
            candidate_registry=candidate_registry,
            common_schedules=common_schedules,
        )
    assert str(graph_error.value.code) == "BACKTEST_GRAPH_REFERENCE_MISMATCH"

    partial_reference = dict(evidence_reference)
    partial_reference["attempt_status"] = "PARTIAL"
    with pytest.raises(BacktestArtifactError):
        backtest_module._encode_document(
            {**document, "evidence_reference": partial_reference},
            "promotion-assessment",
        )

    warning_attempt = (
        AttemptRecord.create(
            calculation.calculation_id,
            "818f9684-fbb5-4da1-9c48-2efb231209ff",
            datetime(2026, 8, 14, 21, 0, tzinfo=UTC),
        )
        .transition(
            AttemptStatus.RUNNING,
            datetime(2026, 8, 14, 21, 0, 1, tzinfo=UTC),
        )
        .transition(
            AttemptStatus.COMPLETED_WITH_WARNINGS,
            datetime(2026, 8, 14, 21, 0, 2, tzinfo=UTC),
        )
    )
    warning_document = {
        **document,
        "assessment_attempt_id": warning_attempt.attempt_id,
    }
    with pytest.raises(BacktestArtifactError) as status_error:
        build_backtest_promotion_assessment_sealed_package(
            calculation,
            warning_attempt,
            FinancialResultEnvelope(warning_attempt, {"assessment_available": True}),
            warning_document,
        )
    assert str(status_error.value.code) == "BACKTEST_ATTEMPT_STATUS_MISMATCH"
