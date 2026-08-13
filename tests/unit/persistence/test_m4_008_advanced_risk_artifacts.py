"""M4-008 coherent generation-2 persistence and tamper evidence."""

from __future__ import annotations

import gc
import json
import math
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import cast

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
import pytest

import equity_risk_engine.persistence.advanced_risk_artifacts as advanced_module
from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.canonical import canonical_json_bytes
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode, HistoricalMode
from equity_risk_engine.models.contracts import (
    DeltaNormalCovarianceState,
    FittedModel,
    ModelDescriptor,
    ModelFamily,
    ModelFitRequest,
)
from equity_risk_engine.persistence.advanced_risk_artifacts import (
    ALL_V2_SCHEMA_NAMES,
    AdvancedEvaluationArtifact,
    AdvancedFitArtifact,
    AdvancedRiskArtifactError,
    AdvancedTable,
    AdvancedTableRow,
    ValidatedAdvancedRiskArtifactPackage,
    build_advanced_risk_sealed_package,
    build_advanced_table,
    expected_advanced_table_paths,
    validate_advanced_risk_artifact_package,
    validate_risk_artifact_package_compatible,
)
from equity_risk_engine.persistence.contracts import ArtifactFile, build_sealed_package
from equity_risk_engine.risk.analytical import (
    AnalyticalCovarianceInput,
    AnalyticalMeasureType,
    calculate_analytical_delta_normal,
)
from equity_risk_engine.risk.covariance import estimate_ledoit_wolf_covariance
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput

SCHEMA_ROOT = Path(__file__).resolve().parents[3] / "schemas"
SHA_1 = "sha256-" + "1" * 64
SHA_2 = "sha256-" + "2" * 64
SHA_3 = "sha256-" + "3" * 64
SHA_4 = "sha256-" + "4" * 64
PORTFOLIO_ID = "sha256-" + "5" * 64
ATTEMPT_ID = "123e4567-e89b-42d3-a456-426614174000"
DATES = tuple(date(2026, 7, 27) + timedelta(days=index) for index in range(4))
FACTORS = ("risk-a", "risk-b")
RETURNS = ((0.01, -0.01), (0.02, 0.0), (-0.01, 0.01), (0.0, 0.02))


@pytest.mark.parametrize(
    ("confidence", "expected_boundary_index"),
    ((0.95, 9_499), (0.975, 9_749), (0.99, 9_899)),
)
def test_persistence_inverse_cdf_uses_the_accepted_compensated_prefix(
    confidence: float,
    expected_boundary_index: int,
) -> None:
    scenarios = tuple(
        {
            "loss": float(index),
            "scenario_id": f"scenario-{index:05d}",
            "scenario_weight": 0.0001,
        }
        for index in range(10_000)
    )

    boundary, group_weight, mass_before, mass_after = advanced_module._weighted_var_boundary(
        scenarios,
        confidence=confidence,
    )

    assert boundary == float(expected_boundary_index)
    assert group_weight == 0.0001
    assert mass_before < confidence <= mass_after
    assert mass_after - mass_before == pytest.approx(group_weight, abs=2e-16)


@pytest.mark.parametrize(
    ("confidence", "boundary_index", "expected_tail_count"),
    ((0.975, 9_750, 250), (0.99, 9_900, 100)),
)
def test_persistence_es_tail_clamps_only_binary64_tolerance_remainder(
    confidence: float,
    boundary_index: int,
    expected_tail_count: int,
) -> None:
    scenarios = {
        f"scenario-{index:05d}": {
            "loss": float(index),
            "scenario_id": f"scenario-{index:05d}",
            "scenario_weight": 0.0001,
        }
        for index in range(10_000)
    }

    allocations, alpha, boundary_mass, fraction = advanced_module._scenario_tail_allocations(
        confidence=confidence,
        boundary_loss=float(boundary_index),
        scenarios=scenarios,
    )
    var_boundary, _, _, _ = advanced_module._weighted_var_boundary(
        tuple(scenarios.values()),
        confidence=confidence,
    )

    assert len(allocations) == expected_tail_count
    assert float(boundary_index) == var_boundary + 1.0
    assert boundary_mass == 0.0001
    assert fraction == 1.0
    assert sum(allocations.values()) == pytest.approx(alpha, abs=3e-14)


def _calculation() -> CalculationIdentity:
    return CalculationIdentity(
        run_type=RunType.DAILY_RISK,
        as_of_timestamp=datetime(2026, 7, 30, 20, 0, tzinfo=UTC),
        calculation_parameters={"storage_profile": "FULL_DAILY_RISK"},
        code_source_id="code-source-v1",
        configuration_id=SHA_1,
        market_snapshot_id=SHA_3,
        portfolio_snapshot_id=PORTFOLIO_ID,
    )


def _attempt(calculation: CalculationIdentity, status: AttemptStatus) -> AttemptRecord:
    record = AttemptRecord.create(
        calculation.calculation_id,
        ATTEMPT_ID,
        datetime(2026, 8, 10, 20, 15, tzinfo=UTC),
    )
    record = record.transition(AttemptStatus.RUNNING, datetime(2026, 8, 10, 20, 15, 1, tzinfo=UTC))
    return record.transition(status, datetime(2026, 8, 10, 20, 15, 2, tzinfo=UTC))


def _fitted(calculation: CalculationIdentity) -> FittedModel:
    descriptor = ModelDescriptor(
        model_family=ModelFamily.DELTA_NORMAL,
        code_source_id="code-source-v1",
        model_semantic_version="1.0.0",
    )
    request = ModelFitRequest(
        child_calculation_id=calculation.calculation_id,
        code_source_id=descriptor.code_source_id,
        numerical_execution_profile_id="numerical-v1",
        forecast_as_of=datetime(2026, 7, 30, 20, 0, tzinfo=UTC),
        forecast_session=date(2026, 7, 30),
        return_snapshot_id=SHA_2,
        source_market_snapshot_id=SHA_3,
        selected_return_dates=DATES,
        ordered_source_schedule_indices=None,
        ordered_risk_factor_ids=FACTORS,
        return_matrix=RETURNS,
        source_return_id_matrix=None,
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        source_hashes=(SHA_4,),
        estimation_window_policy_id="LATEST_1250_MINIMUM_750_V1",
        data_quality_policy_id="EQUITY_RETURN_QUALITY_V1",
        model_configuration_id=descriptor.model_configuration_id,
    )
    return FittedModel(
        descriptor=descriptor,
        fit_request=request,
        fitted_state=DeltaNormalCovarianceState(
            estimate_ledoit_wolf_covariance(RETURNS, require_cholesky=True)
        ),
    )


def _fit_payload(fitted: FittedModel, calculation_id: str, attempt_id: str) -> dict[str, object]:
    descriptor = fitted.descriptor
    request = fitted.fit_request
    state = fitted.fitted_state
    assert isinstance(state, DeltaNormalCovarianceState)
    findings: list[str] = []
    return {
        "attempt_id": attempt_id,
        "calculation_id": calculation_id,
        "code_source_id": descriptor.code_source_id,
        "configuration_schema_version": descriptor.configuration_schema_version,
        "diagnostics_schema_version": descriptor.diagnostics_schema_version,
        "finding_codes": findings,
        "fit_algorithm_id": descriptor.fit_algorithm_id,
        "fit_request_identity": {
            "child_calculation_id": request.child_calculation_id,
            "code_source_id": request.code_source_id,
            "numerical_execution_profile_id": request.numerical_execution_profile_id,
            "forecast_as_of": request.forecast_as_of,
            "forecast_session": request.forecast_session,
            "return_snapshot_id": request.return_snapshot_id,
            "source_market_snapshot_id": request.source_market_snapshot_id,
            "selected_return_dates": list(request.selected_return_dates),
            "ordered_risk_factor_ids": list(request.ordered_risk_factor_ids),
            "historical_mode": request.historical_mode.value,
            "source_hashes": list(request.source_hashes),
            "estimation_window_policy_id": request.estimation_window_policy_id,
            "data_quality_policy_id": request.data_quality_policy_id,
            "model_configuration_id": request.model_configuration_id,
        },
        "fit_status": "COMPLETED_WITH_WARNINGS" if findings else "COMPLETED",
        "fitted_model_id": fitted.fitted_model_id,
        "fitted_model_identity_schema_version": "1.0",
        "fitted_state": state.canonical_payload(),
        "fitted_state_kind": "DELTA_NORMAL",
        "model_configuration_id": descriptor.model_configuration_id,
        "model_definition_id": descriptor.model_definition_id,
        "model_family": descriptor.model_family.value,
        "model_id": descriptor.model_id,
        "model_identity_schema_version": descriptor.model_identity_schema_version,
        "model_semantic_version": descriptor.model_semantic_version,
        "numerical_execution_profile_id": request.numerical_execution_profile_id,
        "registered_model_slug": descriptor.registered_model_slug,
        "schema_name": "fitted-model",
        "schema_version": "2.0",
        "table_paths": [],
    }


def _availability(paths: tuple[str, ...] = (), *, reason: str | None = None) -> dict[str, object]:
    return {
        "artifact_paths": list(paths),
        "diagnostic_reference": None,
        "error_code": None,
        "reason_code": reason,
        "request_reference": None,
        "state": "AVAILABLE" if paths else "NOT_APPLICABLE",
    }


def _row(schema_name: str) -> dict[str, object]:
    source = json.loads((SCHEMA_ROOT / f"{schema_name}.v2.schema.json").read_bytes())
    output: dict[str, object] = {}
    for name, physical_type, nullable in source["fields"]:
        if nullable:
            value: object = None
        elif physical_type == "UTF8":
            value = "VALUE"
        elif physical_type == "FLOAT64":
            value = 0.0
        elif physical_type == "INT64":
            value = 0
        elif physical_type == "BOOLEAN":
            value = False
        elif physical_type == "DATE32":
            value = date(2026, 7, 30)
        else:
            value = ()
        output[name] = value
    return output


def _ordered_rows(
    schema_name: str,
    rows: list[dict[str, object]],
) -> tuple[dict[str, object], ...]:
    source = json.loads((SCHEMA_ROOT / f"{schema_name}.v2.schema.json").read_bytes())
    primary_key = cast(list[str], source["primary_key"])
    return tuple(sorted(rows, key=lambda row: tuple(row[name] for name in primary_key)))


@dataclass(frozen=True)
class _FactorValidationFixture:
    result: dict[str, object]
    diagnostics: dict[str, object]
    fit_payload: dict[str, object]
    scenarios: dict[str, AdvancedTableRow]
    table: AdvancedTable
    rows: tuple[dict[str, object], ...]
    row_lineage: dict[str, object]
    fhs_fit_index: advanced_module._ValidatedFhsFitIndex | None


def _test_content_id(payload: object) -> str:
    return f"sha256-{sha256(canonical_json_bytes(payload)).hexdigest()}"


@dataclass(frozen=True)
class _ScenarioValidationFixture:
    result: dict[str, object]
    diagnostics: dict[str, object]
    table: AdvancedTable
    rows: tuple[dict[str, object], ...]
    row_lineage: dict[str, object]
    replication_counts: tuple[int, ...]


def _scenario_validation_fixture() -> _ScenarioValidationFixture:
    replication_counts = (2,) * 20
    total = sum(replication_counts)
    model_id = "model-sha256-" + "e" * 64
    fitted_model_id = "fitted-model-sha256-" + "f" * 64
    method = "NORMAL_MONTE_CARLO_VALIDATION"
    algorithm = "NORMAL_MONTE_CARLO_VALIDATION_V1"
    scenario_set_id = "sha256-" + "6" * 64
    stream_plan_id = "sha256-" + "7" * 64
    valuation_ids = tuple(f"sha256-{index + 1_000:064x}" for index in range(total))
    valued_scenario_set_id = _test_content_id(
        {
            "market_scenario_set_id": scenario_set_id,
            "portfolio_snapshot_id": PORTFOLIO_ID,
            "scenario_valuation_ids": list(valuation_ids),
            "stream_plan_id": stream_plan_id,
            "valuation_origin_id": SHA_4,
        }
    )
    result: dict[str, object] = {
        "calculation_id": SHA_1,
        "attempt_id": ATTEMPT_ID,
        "model_id": model_id,
        "fitted_model_id": fitted_model_id,
        "model_semantic_version": "1.0.0",
        "evaluation_method": method,
        "evaluation_algorithm_id": algorithm,
        "horizon": "ONE_US_SESSION",
        "horizon_sessions": 1,
        "fit_algorithm_id": "DELTA_NORMAL_COVARIANCE_FIT_V1",
        "capabilities": {
            "var_contributions": {"state": "NOT_APPLICABLE"},
            "es_contributions": {"state": "NOT_APPLICABLE"},
            "empirical_tail": {"state": "AVAILABLE"},
        },
    }
    diagnostics: dict[str, object] = {
        "portfolio_snapshot_id": PORTFOLIO_ID,
        "market_snapshot_id": SHA_3,
        "valuation_origin_id": SHA_4,
        "payload": {
            "total_scenario_count": total,
            "scenario_set_id": scenario_set_id,
            "valued_scenario_set_id": valued_scenario_set_id,
            "stream_plan_id": stream_plan_id,
        },
    }
    row_lineage = {
        "calculation_id": SHA_1,
        "attempt_id": ATTEMPT_ID,
        "model_id": model_id,
        "fitted_model_id": fitted_model_id,
        "model_semantic_version": "1.0.0",
        "evaluation_method": method,
        "horizon": "ONE_US_SESSION",
        "horizon_sessions": 1,
        "fit_algorithm_id": "DELTA_NORMAL_COVARIANCE_FIT_V1",
        "evaluation_algorithm_id": algorithm,
    }
    rows: list[dict[str, object]] = []
    enumeration_index = 0
    for replication_index, count in enumerate(replication_counts):
        for within_index in range(count):
            loss = float((enumeration_index % 10) - 4)
            row = _row("scenario-pnl")
            row.update(
                {
                    **row_lineage,
                    "scenario_id": (f"rep-{replication_index:04d}/scenario-{within_index:08d}"),
                    "source_date": None,
                    "scenario_weight": 1.0 / total,
                    "current_portfolio_value": 100.0,
                    "scenario_portfolio_value": 100.0 - loss,
                    "signed_portfolio_pnl": -loss,
                    "loss": loss,
                    "currency": "USD",
                    "amount_unit": "USD_ABSOLUTE",
                    "portfolio_snapshot_id": PORTFOLIO_ID,
                    "market_snapshot_id": SHA_3,
                    "valuation_origin_id": SHA_4,
                    "scenario_set_id": scenario_set_id,
                    "valued_scenario_set_id": valued_scenario_set_id,
                    "scenario_vector_id": f"sha256-{enumeration_index + 2_000:064x}",
                    "scenario_valuation_id": valuation_ids[enumeration_index],
                    "scenario_origin_kind": "STOCHASTIC_DRAW",
                    "enumeration_index": enumeration_index,
                    "source_start_session": None,
                    "source_end_session": None,
                    "source_start_schedule_index": None,
                    "source_end_schedule_index": None,
                }
            )
            rows.append(row)
            enumeration_index += 1
    ordered_rows = _ordered_rows("scenario-pnl", rows)
    return _ScenarioValidationFixture(
        result=result,
        diagnostics=diagnostics,
        table=build_advanced_table("scenario-pnl", ordered_rows),
        rows=ordered_rows,
        row_lineage=row_lineage,
        replication_counts=replication_counts,
    )


def _validate_scenario_fixture_rowwise(
    fixture: _ScenarioValidationFixture,
    *,
    table: AdvancedTable | None = None,
) -> dict[str, AdvancedTableRow]:
    checked_table = fixture.table if table is None else table
    return advanced_module._validate_scenario_rows_compact(
        result=fixture.result,
        diagnostics=fixture.diagnostics,
        row_count=len(checked_table.rows),
        rows=advanced_module._lineage_checked_rows(
            checked_table,
            fixture.row_lineage,
            code="ADVANCED_ARTIFACT_ROW_LINEAGE_MISMATCH",
        ),
        normal_mc_replication_counts=fixture.replication_counts,
    )


def _validate_scenario_fixture_dispatch(
    fixture: _ScenarioValidationFixture,
    *,
    table: AdvancedTable | None = None,
) -> dict[str, AdvancedTableRow] | advanced_module._CompactNormalMCScenarios:
    return advanced_module._validate_normal_mc_scenario_table(
        result=fixture.result,
        diagnostics=fixture.diagnostics,
        table=fixture.table if table is None else table,
        row_lineage=fixture.row_lineage,
        normal_mc_replication_counts=fixture.replication_counts,
    )


def _factor_validation_fixture(*, filtered: bool = False) -> _FactorValidationFixture:
    sessions = (
        date(2026, 7, 27),
        date(2026, 7, 28),
        date(2026, 7, 29),
        date(2026, 7, 30),
    )
    source_indices = advanced_module._absolute_schedule_indices(
        tuple(value.isoformat() for value in sessions)
    )
    factors = ("risk-a", "risk-b")
    source_rows = (
        (0.1, -0.2),
        (0.2, 0.3),
        (-0.1, 0.4),
        (0.3, -0.2),
    )
    source_row_ids = tuple(f"sha256-{index + 100:064x}" for index in range(len(sessions)))
    model_id = "model-sha256-" + ("a" if filtered else "c") * 64
    fitted_model_id = "fitted-model-sha256-" + ("b" if filtered else "d") * 64
    method = "DETERMINISTIC_FILTERED_HISTORICAL_1D" if filtered else "EMPIRICAL_HISTORICAL"
    algorithm = "DETERMINISTIC_FILTERED_HISTORICAL_1D_V2" if filtered else "EMPIRICAL_HISTORICAL_V2"
    origin = "NORMALIZED_RESIDUAL_ROW" if filtered else "OBSERVED_RETURN_ROW"
    horizon = "ONE_US_SESSION"
    weight = 1.0 / len(sessions)
    factor_states = [
        {
            "risk_factor_id": factor,
            "one_step_forecast_variance": variance,
            "omega": 0.00001,
            "alpha": 0.05,
            "gamma": 0.02,
            "beta": 0.9,
        }
        for factor, variance in zip(factors, (0.04, 0.09), strict=True)
    ]
    result: dict[str, object] = {
        "calculation_id": SHA_1,
        "attempt_id": ATTEMPT_ID,
        "model_id": model_id,
        "fitted_model_id": fitted_model_id,
        "model_semantic_version": "2.0.0",
        "evaluation_method": method,
        "evaluation_algorithm_id": algorithm,
        "horizon": horizon,
        "horizon_sessions": 1,
        "fit_algorithm_id": "FILTERED_HISTORICAL_GJR_GARCH_FIT_V2"
        if filtered
        else "HISTORICAL_MULTI_HORIZON_WINDOW_FIT_V2",
    }
    fit_request = {
        "ordered_risk_factor_ids": list(factors),
        "selected_return_dates": [value.isoformat() for value in sessions],
    }
    fit_payload: dict[str, object] = {"fit_request_identity": fit_request}
    fhs_fit_index: advanced_module._ValidatedFhsFitIndex | None = None
    if filtered:
        fit_payload["fitted_state"] = {
            "aligned_residual_state": {"ordered_risk_factor_ids": list(factors)},
            "ordered_factor_fit_states": factor_states,
        }
        fhs_fit_index = advanced_module._ValidatedFhsFitIndex(
            fitted_model_id=fitted_model_id,
            ordered_risk_factor_ids=factors,
            source_sessions=sessions,
            source_schedule_indices=source_indices,
            normalized_residual_row_ids=source_row_ids,
            normalized_residual_matrix=source_rows,
        )
    scenario_specs: list[dict[str, object]] = []
    source_inputs = zip(sessions, source_indices, source_row_ids, source_rows, strict=True)
    for enumeration_index, (
        source_session,
        source_index,
        source_row_id,
        source_values,
    ) in enumerate(source_inputs):
        scenario_id = (
            f"fhs-1d-{source_session.isoformat()}"
            if filtered
            else f"historical/date-{source_session.isoformat()}"
        )
        if filtered:
            generated = tuple(
                residual * math.sqrt(variance)
                for residual, variance in zip(source_values, (0.04, 0.09), strict=True)
            )
            variance_path: list[dict[str, object]] | None = [
                {
                    "conditional_variance_after": None,
                    "conditional_variance_before": variance,
                    "generated_step_log_return": generated_value,
                    "normalized_residual": residual,
                    "recursion_policy_id": None,
                    "risk_factor_id": factor,
                    "source_row_id": source_row_id,
                    "source_schedule_index": source_index,
                    "source_session": source_session,
                    "step_index": 1,
                }
                for factor, residual, variance, generated_value in zip(
                    factors,
                    source_values,
                    (0.04, 0.09),
                    generated,
                    strict=True,
                )
            ]
        else:
            generated = source_values
            variance_path = None
        vector_payload = {
            "child_calculation_id": SHA_1,
            "enumeration_index": enumeration_index,
            "evaluation_algorithm_id": algorithm,
            "evaluation_method": method,
            "fitted_model_id": fitted_model_id,
            "horizon": horizon,
            "model_id": model_id,
            "ordered_fhs_variance_path": variance_path,
            "ordered_joint_log_returns": list(generated),
            "ordered_risk_factor_ids": list(factors),
            "ordered_source_row_ids": [source_row_id],
            "ordered_source_session_ids": [source_session],
            "return_snapshot_id": SHA_2,
            "scenario_id": scenario_id,
            "scenario_vector_identity_schema_version": "2.0",
        }
        scenario_specs.append(
            {
                "enumeration_index": enumeration_index,
                "generated": generated,
                "scenario_id": scenario_id,
                "scenario_vector_id": _test_content_id(vector_payload),
                "source_index": source_index,
                "source_row_id": source_row_id,
                "source_session": source_session,
                "source_values": source_values,
                "variance_path": variance_path,
            }
        )
    entries = [
        {
            "enumeration_index": row["enumeration_index"],
            "ordered_source_row_ids": [row["source_row_id"]],
            "ordered_source_session_ids": [row["source_session"]],
            "scenario_id": row["scenario_id"],
            "scenario_vector_id": row["scenario_vector_id"],
            "weight": weight,
        }
        for row in scenario_specs
    ]
    scenario_set_payload = {
        "child_calculation_id": SHA_1,
        "enumeration_policy_id": algorithm,
        "evaluation_algorithm_id": algorithm,
        "evaluation_method": method,
        "fitted_model_id": fitted_model_id,
        "horizon": horizon,
        "model_id": model_id,
        "ordered_risk_factor_ids": list(factors),
        "ordered_scenarios": entries,
        "return_snapshot_id": SHA_2,
        "scenario_set_identity_schema_version": "2.0",
        "weight_policy_id": "EQUAL_WEIGHT_V1",
    }
    scenario_set_id = _test_content_id(scenario_set_payload)
    diagnostics: dict[str, object] = {
        "return_snapshot_id": SHA_2,
        "payload": {
            "enumeration_policy_id": algorithm,
            "scenario_set_id": scenario_set_id,
            "weight_policy_id": "EQUAL_WEIGHT_V1",
        },
    }
    scenarios: dict[str, AdvancedTableRow] = {}
    factor_rows: list[dict[str, object]] = []
    for spec in scenario_specs:
        scenario_id = cast(str, spec["scenario_id"])
        source_session = cast(date, spec["source_session"])
        source_index = cast(int, spec["source_index"])
        source_row_id = cast(str, spec["source_row_id"])
        scenario = _row("scenario-pnl")
        scenario.update(
            {
                "calculation_id": SHA_1,
                "attempt_id": ATTEMPT_ID,
                "model_id": model_id,
                "evaluation_method": method,
                "scenario_id": scenario_id,
                "source_date": source_session,
                "scenario_weight": weight,
                "current_portfolio_value": 100.0,
                "scenario_portfolio_value": 100.0,
                "signed_portfolio_pnl": 0.0,
                "loss": 0.0,
                "currency": "USD",
                "amount_unit": "USD_ABSOLUTE",
                "fitted_model_id": fitted_model_id,
                "portfolio_snapshot_id": PORTFOLIO_ID,
                "market_snapshot_id": SHA_3,
                "valuation_origin_id": SHA_4,
                "scenario_set_id": scenario_set_id,
                "valued_scenario_set_id": SHA_3,
                "scenario_vector_id": spec["scenario_vector_id"],
                "scenario_valuation_id": (
                    f"sha256-{cast(int, spec['enumeration_index']) + 500:064x}"
                ),
                "model_semantic_version": "2.0.0",
                "horizon": horizon,
                "horizon_sessions": 1,
                "fit_algorithm_id": result["fit_algorithm_id"],
                "evaluation_algorithm_id": algorithm,
                "scenario_origin_kind": origin,
                "enumeration_index": spec["enumeration_index"],
                "source_start_session": source_session,
                "source_end_session": source_session,
                "source_start_schedule_index": source_index,
                "source_end_schedule_index": source_index,
            }
        )
        scenarios[scenario_id] = AdvancedTableRow("scenario-pnl", scenario)
        spec_source_values = cast(tuple[float, ...], spec["source_values"])
        spec_generated = cast(tuple[float, ...], spec["generated"])
        for factor_index, factor in enumerate(factors):
            factor_row = _row("scenario-factor-state")
            factor_row.update(
                {
                    "calculation_id": SHA_1,
                    "attempt_id": ATTEMPT_ID,
                    "model_id": model_id,
                    "fitted_model_id": fitted_model_id,
                    "model_semantic_version": "2.0.0",
                    "evaluation_method": method,
                    "evaluation_algorithm_id": algorithm,
                    "horizon": horizon,
                    "horizon_sessions": 1,
                    "scenario_id": scenario_id,
                    "scenario_set_id": scenario_set_id,
                    "scenario_vector_id": spec["scenario_vector_id"],
                    "enumeration_index": spec["enumeration_index"],
                    "scenario_weight": weight,
                    "step_index": 1,
                    "risk_factor_id": factor,
                    "source_session": source_session,
                    "source_schedule_index": source_index,
                    "source_row_id": source_row_id,
                    "source_value_kind": (
                        "NORMALIZED_RESIDUAL" if filtered else "OBSERVED_LOG_RETURN"
                    ),
                    "source_value": spec_source_values[factor_index],
                    "conditional_variance_before": (
                        (0.04, 0.09)[factor_index] if filtered else None
                    ),
                    "generated_step_log_return": spec_generated[factor_index],
                    "conditional_variance_after": None,
                    "terminal_factor_log_return": spec_generated[factor_index],
                    "recursion_policy_id": None,
                }
            )
            factor_rows.append(factor_row)
    ordered_factor_rows = _ordered_rows("scenario-factor-state", factor_rows)
    row_lineage = {
        "calculation_id": SHA_1,
        "attempt_id": ATTEMPT_ID,
        "model_id": model_id,
        "fitted_model_id": fitted_model_id,
        "model_semantic_version": "2.0.0",
        "evaluation_method": method,
        "horizon": horizon,
        "horizon_sessions": 1,
        "fit_algorithm_id": result["fit_algorithm_id"],
        "evaluation_algorithm_id": algorithm,
    }
    return _FactorValidationFixture(
        result=result,
        diagnostics=diagnostics,
        fit_payload=fit_payload,
        scenarios=scenarios,
        table=build_advanced_table("scenario-factor-state", ordered_factor_rows),
        rows=ordered_factor_rows,
        row_lineage=row_lineage,
        fhs_fit_index=fhs_fit_index,
    )


def _analytical_artifacts(
    calculation: CalculationIdentity, attempt: AttemptRecord
) -> tuple[AdvancedFitArtifact, AdvancedEvaluationArtifact]:
    fitted = _fitted(calculation)
    fit = AdvancedFitArtifact(_fit_payload(fitted, calculation.calculation_id, attempt.attempt_id))
    state = fitted.fitted_state
    assert isinstance(state, DeltaNormalCovarianceState)
    exposure = AnalyticalExposureInput(
        portfolio_snapshot_id=PORTFOLIO_ID,
        valuation_policy_id="SYNTHETIC_ANALYTICAL_VALUATION_V1",
        currency="USD",
        current_value=1000.0,
        ordered_risk_factor_ids=FACTORS,
        signed_dollar_exposures=(600.0, 400.0),
        ordered_group_ids=("GROWTH", "VALUE"),
    )
    covariance = AnalyticalCovarianceInput(
        covariance=state.covariance,
        estimator_id=state.estimator_id,
        matrix_health_policy_id=state.matrix_health_policy_id,
    )
    risk = calculate_analytical_delta_normal(
        exposure,
        covariance,
        model_id=fitted.descriptor.model_id,
        fitted_model_id=fitted.fitted_model_id,
    )
    base = f"models/delta-normal/{fitted.descriptor.model_id}/evaluations/ANALYTICAL"
    risk_path = f"{base}/tables/risk-summary.v2/part-00000.parquet"
    contribution_path = f"{base}/tables/contribution.v2/part-00000.parquet"
    diagnostics_path = f"{base}/diagnostics.v2.json"
    capabilities = {
        "analytical_formula": _availability((diagnostics_path,)),
        "conditional_volatility": _availability(reason="METHOD_HAS_NO_CONDITIONAL_VARIANCE_PATH"),
        "empirical_tail": _availability(reason="ANALYTICAL_METHOD_HAS_NO_EMPIRICAL_TAIL"),
        "enumeration_evidence": _availability(reason="METHOD_HAS_NO_EXACT_ENUMERATION"),
        "es_contributions": _availability((contribution_path,)),
        "monte_carlo_precision": _availability(
            reason="ANALYTICAL_METHOD_HAS_NO_MONTE_CARLO_PRECISION"
        ),
        "random_stream": _availability(reason="ANALYTICAL_METHOD_HAS_NO_RANDOM_STREAM"),
        "requested_scenario_count": _availability(reason="ANALYTICAL_METHOD_HAS_NO_SCENARIOS"),
        "risk_summary": _availability((risk_path,)),
        "scenario_factor_state": _availability(reason="METHOD_HAS_NO_EXACT_ENUMERATION"),
        "scenario_pnl": _availability(reason="ANALYTICAL_METHOD_HAS_NO_SCENARIOS"),
        "tail_cluster_evidence": _availability(reason="METHOD_HAS_NO_HISTORICAL_SOURCE_INTERVAL"),
        "var_contributions": _availability((contribution_path,)),
    }
    model_result = {
        "attempt_id": attempt.attempt_id,
        "calculation_id": calculation.calculation_id,
        "capabilities": capabilities,
        "evaluation_method": "ANALYTICAL",
        "fitted_model_id": fitted.fitted_model_id,
        "horizon": "ONE_US_SESSION",
        "model_family": "DELTA_NORMAL",
        "model_id": fitted.descriptor.model_id,
        "model_result_status": "COMPLETED",
        "observed_scenario_count": None,
        "registered_model_slug": "delta-normal",
        "requested_scenario_count": None,
        "schema_name": "model-result",
        "schema_version": "2.0",
        "validation_only": False,
        "model_semantic_version": "1.0.0",
        "horizon_sessions": 1,
        "fit_algorithm_id": fitted.descriptor.fit_algorithm_id,
        "evaluation_algorithm_id": "ANALYTICAL_DELTA_NORMAL_V1",
    }
    diagnostics = {
        "attempt_id": attempt.attempt_id,
        "calculation_id": calculation.calculation_id,
        "code_source_id": fitted.descriptor.code_source_id,
        "diagnostics_kind": "ANALYTICAL_DELTA_NORMAL_V1",
        "evaluation_algorithm_id": "ANALYTICAL_DELTA_NORMAL_V1",
        "evaluation_method": "ANALYTICAL",
        "fit_algorithm_id": fitted.descriptor.fit_algorithm_id,
        "fitted_model_id": fitted.fitted_model_id,
        "horizon": "ONE_US_SESSION",
        "horizon_sessions": 1,
        "market_snapshot_id": None,
        "model_family": "DELTA_NORMAL",
        "model_id": fitted.descriptor.model_id,
        "model_semantic_version": "1.0.0",
        "numerical_execution_profile_id": fitted.fit_request.numerical_execution_profile_id,
        "payload": {
            "covariance_lineage": covariance.canonical_payload(),
            "evaluation_diagnostics": risk.canonical_payload(),
            "exposure_lineage": exposure.canonical_payload(),
            "finding_codes": [],
            "table_paths": sorted((risk_path, contribution_path)),
        },
        "portfolio_snapshot_id": PORTFOLIO_ID,
        "registered_model_slug": "delta-normal",
        "return_snapshot_id": SHA_2,
        "schema_name": "diagnostics",
        "schema_version": "2.0",
        "valuation_origin_id": None,
    }
    summary_rows: list[dict[str, object]] = []
    for confidence in (0.95, 0.975, 0.99):
        row = _row("risk-summary")
        var = next(
            item
            for item in risk.measures
            if item.confidence == confidence and item.measure_type is AnalyticalMeasureType.VAR
        )
        es = next(
            (
                item
                for item in risk.measures
                if item.confidence == confidence and item.measure_type is AnalyticalMeasureType.ES
            ),
            None,
        )
        row.update(
            {
                "calculation_id": calculation.calculation_id,
                "attempt_id": attempt.attempt_id,
                "model_id": fitted.descriptor.model_id,
                "evaluation_method": "ANALYTICAL",
                "confidence_level": confidence,
                "horizon": "ONE_US_SESSION",
                "current_portfolio_value": risk.current_value,
                "gross_market_exposure": risk.gross_market_exposure,
                "net_market_exposure": 1000.0,
                "currency": "USD",
                "amount_unit": "USD_ABSOLUTE",
                "analytical": True,
                "var_available": True,
                "var_algorithm_id": var.formula_id,
                "raw_var": var.raw_value,
                "public_var": var.public_value,
                "es_available": es is not None,
                "es_algorithm_id": None if es is None else es.formula_id,
                "raw_es": None if es is None else es.raw_value,
                "public_es": None if es is None else es.public_value,
                "var_contribution_availability": "AVAILABLE",
                "es_contribution_availability": "AVAILABLE" if es is not None else "NOT_APPLICABLE",
                "tail_availability": "NOT_APPLICABLE",
                "model_result_status": "COMPLETED",
                "fitted_model_id": fitted.fitted_model_id,
                "return_snapshot_id": SHA_2,
                "portfolio_snapshot_id": PORTFOLIO_ID,
                "model_semantic_version": "1.0.0",
                "horizon_sessions": 1,
                "fit_algorithm_id": fitted.descriptor.fit_algorithm_id,
                "evaluation_algorithm_id": "ANALYTICAL_DELTA_NORMAL_V1",
            }
        )
        summary_rows.append(row)
    contribution_rows: list[dict[str, object]] = []
    for measure in risk.measures:
        common_contribution = {
            "calculation_id": calculation.calculation_id,
            "attempt_id": attempt.attempt_id,
            "model_id": fitted.descriptor.model_id,
            "evaluation_method": "ANALYTICAL",
            "confidence_level": measure.confidence,
            "risk_measure": measure.measure_type.value,
            "contribution_method": "ANALYTICAL_EULER",
            "contribution_algorithm_id": "ANALYTICAL_EULER_DELTA_NORMAL_CONTRIBUTION_V1",
            "raw_portfolio_risk": measure.raw_value,
            "reconciliation_tolerance": measure.reconciliation_tolerance,
            "currency": "USD",
            "amount_unit": "USD_ABSOLUTE",
            "fitted_model_id": fitted.fitted_model_id,
            "portfolio_snapshot_id": PORTFOLIO_ID,
            "model_semantic_version": "1.0.0",
            "horizon": "ONE_US_SESSION",
            "horizon_sessions": 1,
            "fit_algorithm_id": fitted.descriptor.fit_algorithm_id,
            "evaluation_algorithm_id": "ANALYTICAL_DELTA_NORMAL_V1",
        }
        for position in measure.position_contributions:
            row = _row("contribution")
            row.update(
                {
                    **common_contribution,
                    "aggregation_dimension": "POSITION",
                    "member_id": position.risk_factor_id,
                    "group_id": position.group_id,
                    "signed_loss_contribution": position.contribution,
                }
            )
            contribution_rows.append(row)
        cash = _row("contribution")
        cash.update(
            {
                **common_contribution,
                "aggregation_dimension": "CASH",
                "member_id": "USD_CASH",
                "group_id": "CASH",
                "signed_loss_contribution": measure.cash_contribution,
            }
        )
        contribution_rows.append(cash)
        for group in measure.group_contributions:
            sector = _row("contribution")
            sector.update(
                {
                    **common_contribution,
                    "aggregation_dimension": "SECTOR",
                    "member_id": group.group_id,
                    "group_id": group.group_id,
                    "signed_loss_contribution": group.contribution,
                }
            )
            contribution_rows.append(sector)
    evaluation = AdvancedEvaluationArtifact(
        model_result,
        diagnostics,
        (
            build_advanced_table("risk-summary", _ordered_rows("risk-summary", summary_rows)),
            build_advanced_table(
                "contribution",
                _ordered_rows("contribution", contribution_rows),
            ),
        ),
    )
    return fit, evaluation


def test_analytical_v2_roundtrip_is_logically_and_byte_deterministic() -> None:
    calculation = _calculation()
    attempt = _attempt(calculation, AttemptStatus.COMPLETED)
    envelope = FinancialResultEnvelope(attempt, {"result": "available"})
    fit, evaluation = _analytical_artifacts(calculation, attempt)
    first = build_advanced_risk_sealed_package(
        calculation=calculation,
        attempt=attempt,
        result_envelope=envelope,
        fits=(fit,),
        evaluations=(evaluation,),
    )
    second = build_advanced_risk_sealed_package(
        calculation=calculation,
        attempt=attempt,
        result_envelope=envelope,
        fits=(fit,),
        evaluations=(evaluation,),
    )
    assert first == second
    assert [(row.relative_path, row.content) for row in first.files] == [
        (row.relative_path, row.content) for row in second.files
    ]
    expected_parquet_hashes = {
        "contribution": "2fea199ea32465391368c7b526ea10fbdc88a49c4b6cc552a6e1f99f34f2cb69",
        "risk-summary": "bc7a16e05bf8ae6e79e151a4d9eaecd2951b6af2f4020c424c71cae10fb6d785",
    }
    package_files = {row.relative_path: row.content for row in first.files}
    for table in evaluation.tables:
        rows = cast(advanced_module._CanonicalParquetRowSequence, table.rows)
        path = next(
            path
            for path in package_files
            if path.endswith(f"/tables/{table.schema_name}.v2/part-00000.parquet")
        )
        assert package_files[path] is rows.parts[0]
        assert sha256(package_files[path]).hexdigest() == expected_parquet_hashes[table.schema_name]
    validated = validate_advanced_risk_artifact_package(first)
    assert isinstance(validated, ValidatedAdvancedRiskArtifactPackage)
    assert validated.package is first
    assert validated.fits == (fit,)
    assert validated.evaluations == (evaluation,)
    for table in validated.evaluations[0].tables:
        rows = cast(advanced_module._CanonicalParquetRowSequence, table.rows)
        path = next(
            path
            for path in package_files
            if path.endswith(f"/tables/{table.schema_name}.v2/part-00000.parquet")
        )
        assert rows.parts[0] is package_files[path]
    assert validate_risk_artifact_package_compatible(first) == validated


def test_failed_and_cancelled_use_explicit_empty_v2_representation() -> None:
    calculation = _calculation()
    for status, code in (
        (AttemptStatus.FAILED, "MODEL_FIT_FAILED"),
        (AttemptStatus.CANCELLED, "CALCULATION_CANCELLED"),
    ):
        attempt = _attempt(calculation, status)
        package = build_advanced_risk_sealed_package(
            calculation=calculation,
            attempt=attempt,
            result_envelope=FinancialResultEnvelope(attempt, {}, failure_code=FailureCode(code)),
        )
        assert package.schema_catalog == ()
        validated = validate_risk_artifact_package_compatible(package)
        assert isinstance(validated, ValidatedAdvancedRiskArtifactPackage)
        assert validated.fits == ()
        assert validated.evaluations == ()


def test_noncanonical_instant_and_fit_path_tampering_fail_closed() -> None:
    calculation = _calculation()
    attempt = _attempt(calculation, AttemptStatus.COMPLETED)
    fit, evaluation = _analytical_artifacts(calculation, attempt)
    payload = fit.payload()
    cast(dict[str, object], payload["fit_request_identity"])["forecast_as_of"] = (
        "2026-07-30T20:00:00+00:00"
    )
    with pytest.raises(AdvancedRiskArtifactError) as invalid_instant:
        AdvancedFitArtifact(payload)
    assert str(invalid_instant.value.code) == "ADVANCED_ARTIFACT_JSON_SCHEMA_MISMATCH"

    envelope = FinancialResultEnvelope(attempt, {"result": "available"})
    package = build_advanced_risk_sealed_package(
        calculation=calculation,
        attempt=attempt,
        result_envelope=envelope,
        fits=(fit,),
        evaluations=(evaluation,),
    )
    artifacts = {
        row.relative_path: row.content
        for row in package.files
        if row.relative_path
        not in {
            "calculation-manifest.v1.json",
            "attempt-manifest.v1.json",
            "checksums.sha256",
            "seal.v1.json",
        }
    }
    fit_path = next(path for path in artifacts if path.endswith("/fitted-model.v2.json"))
    artifacts[fit_path.replace("/fits/", "/fits-wrong/")] = artifacts.pop(fit_path)
    resigned = build_sealed_package(
        calculation,
        attempt,
        envelope,
        artifacts,
        dict(package.schema_catalog),
    )
    with pytest.raises(AdvancedRiskArtifactError) as invalid_path:
        validate_advanced_risk_artifact_package(resigned)
    assert str(invalid_path.value.code) == "ADVANCED_ARTIFACT_PATH_MISMATCH"


def test_table_factory_freezes_rows_and_derives_exact_partition_paths() -> None:
    row = _row("student-t-profile")
    row.update(
        {
            "calculation_id": SHA_1,
            "attempt_id": ATTEMPT_ID,
            "model_id": "model-sha256-" + "a" * 64,
            "fitted_model_id": "fitted-model-sha256-" + "b" * 64,
            "model_semantic_version": "2.0.0",
            "point_kinds": ["FIXED_PROFILE_NODE"],
        }
    )
    table = build_advanced_table("student-t-profile", (row,))
    cast(list[str], row["point_kinds"]).append("SELECTED_OPTIMUM")
    assert table.rows[0].as_mapping()["point_kinds"] == ("FIXED_PROFILE_NODE",)
    assert expected_advanced_table_paths(
        schema_name="student-t-profile",
        row_count=1,
        registered_model_slug="student-t",
        model_id="model-sha256-" + "a" * 64,
        fitted_model_id="fitted-model-sha256-" + "b" * 64,
    ) == (
        "models/student-t/model-sha256-"
        + "a" * 64
        + "/fits/fitted-model-sha256-"
        + "b" * 64
        + "/tables/student-t-profile.v2/part-00000.parquet",
    )


def test_checksum_tamper_is_rejected_before_semantic_read() -> None:
    calculation = _calculation()
    attempt = _attempt(calculation, AttemptStatus.COMPLETED)
    fit, evaluation = _analytical_artifacts(calculation, attempt)
    package = build_advanced_risk_sealed_package(
        calculation=calculation,
        attempt=attempt,
        result_envelope=FinancialResultEnvelope(attempt, {"result": "available"}),
        fits=(fit,),
        evaluations=(evaluation,),
    )
    target = next(
        row for row in package.files if row.relative_path.endswith("/model-result.v2.json")
    )
    tampered_files = tuple(
        ArtifactFile(row.relative_path, row.content + b" ") if row == target else row
        for row in package.files
    )
    with pytest.raises(AdvancedRiskArtifactError) as failure:
        validate_advanced_risk_artifact_package(replace(package, files=tampered_files))
    assert str(failure.value.code) == "SEALED_PACKAGE_CHECKSUM_MISMATCH"


def test_duplicate_json_keys_are_rejected() -> None:
    calculation = _calculation()
    fit = _fitted(calculation)
    payload = _fit_payload(fit, calculation.calculation_id, ATTEMPT_ID)
    content = canonical_json_bytes(payload)
    duplicate = content[:-1] + b',"schema_name":"fitted-model"}'
    with pytest.raises(AdvancedRiskArtifactError) as failure:
        AdvancedFitArtifact(duplicate)
    assert str(failure.value.code) == "ADVANCED_ARTIFACT_JSON_INVALID"


def test_all_thirteen_v2_schemas_load_and_json_objects_are_closed() -> None:
    assert len(ALL_V2_SCHEMA_NAMES) == 13
    for schema_name in ALL_V2_SCHEMA_NAMES:
        source = advanced_module._schema_source(schema_name)
        if schema_name in advanced_module.TABLE_SCHEMA_NAMES:
            assert source["schema_name"] == schema_name
            assert source["schema_version"] == "2.0"
            advanced_module._table_contract(schema_name)
        else:
            assert source["additionalProperties"] is False
    calculation = _calculation()
    fitted = _fitted(calculation)
    payload = _fit_payload(fitted, calculation.calculation_id, ATTEMPT_ID)
    payload["unexpected_field"] = "closed"
    with pytest.raises(AdvancedRiskArtifactError) as failure:
        AdvancedFitArtifact(payload)
    assert str(failure.value.code) == "ADVANCED_ARTIFACT_JSON_SCHEMA_MISMATCH"


def test_generation_two_requires_daily_risk_and_rejects_unexpected_root_artifacts() -> None:
    wrong_calculation = CalculationIdentity(
        run_type=RunType.FOUNDATION_VALUATION,
        as_of_timestamp=datetime(2026, 8, 10, 20, 15, tzinfo=UTC),
        calculation_parameters={"storage_profile": "FULL_DAILY_RISK"},
        code_source_id="code-source-v1",
        configuration_id=SHA_1,
        market_snapshot_id=SHA_3,
        portfolio_snapshot_id=PORTFOLIO_ID,
    )
    wrong_attempt = _attempt(wrong_calculation, AttemptStatus.FAILED)
    wrong_package = build_sealed_package(
        wrong_calculation,
        wrong_attempt,
        FinancialResultEnvelope(
            wrong_attempt,
            {},
            failure_code=FailureCode("MODEL_FIT_FAILED"),
        ),
        {},
        {},
    )
    with pytest.raises(AdvancedRiskArtifactError) as wrong_run:
        validate_advanced_risk_artifact_package(wrong_package)
    assert str(wrong_run.value.code) == "ADVANCED_ARTIFACT_RUN_TYPE_INVALID"

    wrong_storage = CalculationIdentity(
        run_type=RunType.DAILY_RISK,
        as_of_timestamp=datetime(2026, 7, 30, 20, 0, tzinfo=UTC),
        calculation_parameters={"storage_profile": "BACKTEST_EVIDENCE"},
        code_source_id="code-source-v1",
        configuration_id=SHA_1,
        market_snapshot_id=SHA_3,
        portfolio_snapshot_id=PORTFOLIO_ID,
    )
    wrong_storage_attempt = _attempt(wrong_storage, AttemptStatus.FAILED)
    with pytest.raises(AdvancedRiskArtifactError) as storage_failure:
        build_advanced_risk_sealed_package(
            calculation=wrong_storage,
            attempt=wrong_storage_attempt,
            result_envelope=FinancialResultEnvelope(
                wrong_storage_attempt,
                {},
                failure_code=FailureCode("MODEL_FIT_FAILED"),
            ),
        )
    assert str(storage_failure.value.code) == "ADVANCED_ARTIFACT_RUN_TYPE_INVALID"

    calculation = _calculation()
    attempt = _attempt(calculation, AttemptStatus.COMPLETED)
    envelope = FinancialResultEnvelope(attempt, {"result": "available"})
    fit, evaluation = _analytical_artifacts(calculation, attempt)
    package = build_advanced_risk_sealed_package(
        calculation=calculation,
        attempt=attempt,
        result_envelope=envelope,
        fits=(fit,),
        evaluations=(evaluation,),
    )
    artifacts = {
        row.relative_path: row.content
        for row in package.files
        if row.relative_path
        not in {
            "calculation-manifest.v1.json",
            "attempt-manifest.v1.json",
            "checksums.sha256",
            "seal.v1.json",
        }
    }
    artifacts["unexpected.bin"] = b"closed-root"
    resigned = build_sealed_package(
        calculation,
        attempt,
        envelope,
        artifacts,
        dict(package.schema_catalog),
    )
    with pytest.raises(AdvancedRiskArtifactError) as unexpected:
        validate_advanced_risk_artifact_package(resigned)
    assert str(unexpected.value.code) == "ADVANCED_ARTIFACT_PATH_INVALID"


def test_compatible_dispatcher_rejects_mixed_schema_generations() -> None:
    calculation = _calculation()
    attempt = _attempt(calculation, AttemptStatus.COMPLETED)
    envelope = FinancialResultEnvelope(attempt, {"result": "available"})
    fit, evaluation = _analytical_artifacts(calculation, attempt)
    package = build_advanced_risk_sealed_package(
        calculation=calculation,
        attempt=attempt,
        result_envelope=envelope,
        fits=(fit,),
        evaluations=(evaluation,),
    )
    artifacts = {
        row.relative_path: row.content
        for row in package.files
        if row.relative_path
        not in {
            "calculation-manifest.v1.json",
            "attempt-manifest.v1.json",
            "checksums.sha256",
            "seal.v1.json",
        }
    }
    catalog = dict(package.schema_catalog)
    catalog["risk-summary"] = "1.0"
    mixed = build_sealed_package(calculation, attempt, envelope, artifacts, catalog)
    with pytest.raises(AdvancedRiskArtifactError) as failure:
        validate_risk_artifact_package_compatible(mixed)
    assert str(failure.value.code) == "ADVANCED_ARTIFACT_GENERATION_MIXED"


def test_table_generator_is_deterministic_and_unsorted_input_fails_closed() -> None:
    base = _row("student-t-profile")
    base.update(
        {
            "calculation_id": SHA_1,
            "attempt_id": ATTEMPT_ID,
            "model_id": "model-sha256-" + "a" * 64,
            "fitted_model_id": "fitted-model-sha256-" + "b" * 64,
            "model_semantic_version": "2.0.0",
            "point_kinds": ["FIXED_PROFILE_NODE"],
        }
    )

    def rows() -> Iterator[dict[str, object]]:
        return (
            {**base, "profile_point_index": index, "nu": float(index + 3)} for index in range(3)
        )

    generated = build_advanced_table("student-t-profile", rows())
    materialized = build_advanced_table("student-t-profile", tuple(rows()))
    assert generated == materialized
    assert type(generated.rows) is advanced_module._CanonicalParquetRowSequence
    assert len(generated.rows) == 3
    detached = generated.rows[0]
    assert generated.rows[-1]["profile_point_index"] == 2
    assert generated.rows[:2] == tuple(generated.rows)[:2]
    materialized_rows = tuple(generated.rows)
    assert generated.rows == materialized_rows
    assert tuple(generated.rows) == materialized_rows
    assert hash(generated.rows) == hash(materialized_rows)
    assert detached.values == tuple(generated.rows)[0].values
    assert detached.as_mapping()["nu"] == 3.0
    with pytest.raises(IndexError):
        _ = generated.rows[3]
    with pytest.raises(AdvancedRiskArtifactError) as failure:
        build_advanced_table(
            "student-t-profile",
            (
                {**base, "profile_point_index": 1, "nu": 4.0},
                {**base, "profile_point_index": 0, "nu": 3.0},
            ),
        )
    assert str(failure.value.code) == "ADVANCED_ARTIFACT_ROW_ORDER_INVALID"


def test_canonical_parts_reset_row_groups_and_preserve_global_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(advanced_module, "PARQUET_MAX_ROW_GROUP_ROWS", 3)
    monkeypatch.setattr(advanced_module, "PARQUET_MAX_PART_ROWS", 5)
    base = _row("student-t-profile")
    model_id = "model-sha256-" + "a" * 64
    fitted_model_id = "fitted-model-sha256-" + "b" * 64
    base.update(
        {
            "calculation_id": SHA_1,
            "attempt_id": ATTEMPT_ID,
            "model_id": model_id,
            "fitted_model_id": fitted_model_id,
            "model_semantic_version": "2.0.0",
            "point_kinds": ["FIXED_PROFILE_NODE"],
        }
    )

    def row(index: int) -> dict[str, object]:
        return {**base, "profile_point_index": index, "nu": float(index + 3)}

    table = build_advanced_table("student-t-profile", (row(index) for index in range(7)))
    rows = cast(advanced_module._CanonicalParquetRowSequence, table.rows)
    assert rows.part_row_counts == (5, 2)
    assert rows.row_group_counts == ((3, 2), (2,))
    directory = f"models/student-t/{model_id}/fits/{fitted_model_id}/tables/student-t-profile.v2"
    encoded = advanced_module._serialize_table(
        table,
        directory=directory,
        calculation_id=SHA_1,
        attempt_id=ATTEMPT_ID,
    )
    assert tuple(encoded) == (
        f"{directory}/part-00000.parquet",
        f"{directory}/part-00001.parquet",
    )
    assert tuple(encoded.values()) == rows.parts
    assert all(content is part for content, part in zip(encoded.values(), rows.parts, strict=True))
    decoded = advanced_module._read_table(
        files=encoded,
        schema_name="student-t-profile",
        directory=directory,
        calculation_id=SHA_1,
        attempt_id=ATTEMPT_ID,
    )
    assert decoded == table
    assert expected_advanced_table_paths(
        schema_name="student-t-profile",
        row_count=7,
        registered_model_slug="student-t",
        model_id=model_id,
        fitted_model_id=fitted_model_id,
    ) == tuple(encoded)

    for next_index, expected_code in (
        (4, "ADVANCED_ARTIFACT_PRIMARY_KEY_DUPLICATE"),
        (3, "ADVANCED_ARTIFACT_ROW_ORDER_INVALID"),
    ):
        next_table = build_advanced_table("student-t-profile", (row(next_index),))
        next_part = next(
            iter(
                advanced_module._serialize_table(
                    next_table,
                    directory=directory,
                    calculation_id=SHA_1,
                    attempt_id=ATTEMPT_ID,
                ).values()
            )
        )
        cross_part_tamper = {
            f"{directory}/part-00000.parquet": rows.parts[0],
            f"{directory}/part-00001.parquet": next_part,
        }
        with pytest.raises(AdvancedRiskArtifactError) as cross_part_failure:
            advanced_module._read_table(
                files=cross_part_tamper,
                schema_name="student-t-profile",
                directory=directory,
                calculation_id=SHA_1,
                attempt_id=ATTEMPT_ID,
            )
        assert str(cross_part_failure.value.code) == expected_code

    with pytest.raises(AdvancedRiskArtifactError) as failure:
        build_advanced_table(
            "student-t-profile",
            (row(index) for index in (0, 1, 2, 3, 4, 3)),
        )
    assert str(failure.value.code) == "ADVANCED_ARTIFACT_ROW_ORDER_INVALID"


@pytest.mark.parametrize(
    ("tamper_kind", "expected_code"),
    (
        ("closed_enum", "ADVANCED_ARTIFACT_ROW_ENUM_INVALID"),
        ("global_order", "ADVANCED_ARTIFACT_ROW_ORDER_INVALID"),
    ),
)
def test_deferred_reader_checks_rows_during_mandatory_semantic_iteration(
    tamper_kind: str,
    expected_code: str,
) -> None:
    base = _row("student-t-profile")
    model_id = "model-sha256-" + "a" * 64
    fitted_model_id = "fitted-model-sha256-" + "b" * 64
    base.update(
        {
            "calculation_id": SHA_1,
            "attempt_id": ATTEMPT_ID,
            "model_id": model_id,
            "fitted_model_id": fitted_model_id,
            "model_semantic_version": "2.0.0",
            "point_kinds": ["FIXED_PROFILE_NODE"],
        }
    )
    table = build_advanced_table(
        "student-t-profile",
        ({**base, "profile_point_index": index, "nu": float(index + 3)} for index in range(2)),
    )
    directory = f"models/student-t/{model_id}/fits/{fitted_model_id}/tables/student-t-profile.v2"
    encoded = advanced_module._serialize_table(
        table,
        directory=directory,
        calculation_id=SHA_1,
        attempt_id=ATTEMPT_ID,
    )
    path, content = next(iter(encoded.items()))
    arrow_table = pq.read_table(pa.BufferReader(content), use_threads=False)
    if tamper_kind == "closed_enum":
        column_index = arrow_table.schema.get_field_index("point_kinds")
        field = arrow_table.schema.field(column_index)
        values = arrow_table.column(column_index).to_pylist()
        values[0] = ["NOT_A_PROFILE_POINT_KIND"]
        arrow_table = arrow_table.set_column(
            column_index,
            field,
            pa.array(values, type=field.type),
        )
    else:
        arrow_table = arrow_table.take(pa.array((1, 0), type=pa.int64()))
    sink = pa.BufferOutputStream()
    pq.write_table(
        arrow_table,
        sink,
        version="2.6",
        compression="zstd",
        compression_level=3,
        use_dictionary=False,
        write_statistics=True,
        data_page_version="2.0",
        row_group_size=65_536,
    )
    tampered = {path: sink.getvalue().to_pybytes()}

    with pytest.raises(AdvancedRiskArtifactError) as eager_failure:
        advanced_module._read_table(
            files=tampered,
            schema_name="student-t-profile",
            directory=directory,
            calculation_id=SHA_1,
            attempt_id=ATTEMPT_ID,
        )
    assert str(eager_failure.value.code) == expected_code

    deferred = advanced_module._read_table(
        files=tampered,
        schema_name="student-t-profile",
        directory=directory,
        calculation_id=SHA_1,
        attempt_id=ATTEMPT_ID,
        defer_row_validation=True,
    )
    assert deferred is not None
    with pytest.raises(AdvancedRiskArtifactError) as deferred_failure:
        tuple(
            advanced_module._lineage_checked_rows(
                deferred,
                {
                    "calculation_id": SHA_1,
                    "attempt_id": ATTEMPT_ID,
                    "model_id": model_id,
                    "fitted_model_id": fitted_model_id,
                    "model_semantic_version": "2.0.0",
                },
                code="ADVANCED_ARTIFACT_FIT_LINEAGE_MISMATCH",
                fixed_field="fit_table",
            )
        )
    assert str(deferred_failure.value.code) == expected_code


def test_package_semantics_decodes_each_evaluation_table_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calculation = _calculation()
    attempt = _attempt(calculation, AttemptStatus.COMPLETED)
    envelope = FinancialResultEnvelope(attempt, {"result": "available"})
    fit, evaluation = _analytical_artifacts(calculation, attempt)
    original_iter = advanced_module._CanonicalParquetRowSequence.__iter__
    iteration_counts: dict[str, int] = {}

    def counted_iter(
        rows: advanced_module._CanonicalParquetRowSequence,
    ) -> Iterator[AdvancedTableRow]:
        iteration_counts[rows.schema_name] = iteration_counts.get(rows.schema_name, 0) + 1
        return original_iter(rows)

    monkeypatch.setattr(
        advanced_module._CanonicalParquetRowSequence,
        "__iter__",
        counted_iter,
    )
    package = build_advanced_risk_sealed_package(
        calculation=calculation,
        attempt=attempt,
        result_envelope=envelope,
        fits=(fit,),
        evaluations=(evaluation,),
    )
    assert iteration_counts == {"contribution": 1, "risk-summary": 1}

    iteration_counts.clear()
    validated = validate_advanced_risk_artifact_package(package)
    assert isinstance(validated, ValidatedAdvancedRiskArtifactPackage)
    assert iteration_counts == {"contribution": 1, "risk-summary": 1}


def _arrow_tampered_scenario_table(
    fixture: _ScenarioValidationFixture,
    tamper_kind: str,
) -> AdvancedTable:
    canonical = cast(advanced_module._CanonicalParquetRowSequence, fixture.table.rows)
    assert len(canonical.parts) == 1
    table = pq.read_table(pa.BufferReader(canonical.parts[0]), use_threads=False)
    if tamper_kind == "order":
        indices = (1, 0, *range(2, table.num_rows))
        table = table.take(pa.array(indices, type=pa.int64()))
    else:
        name = {
            "enum": "scenario_origin_kind",
            "nonfinite": "loss",
        }[tamper_kind]
        column_index = table.schema.get_field_index(name)
        field = table.schema.field(column_index)
        values = table.column(column_index).to_pylist()
        values[0] = {
            "enum": "NOT_A_SCENARIO_ORIGIN",
            "nonfinite": float("inf"),
        }[tamper_kind]
        table = table.set_column(column_index, field, pa.array(values, type=field.type))
    sink = pa.BufferOutputStream()
    pq.write_table(
        table,
        sink,
        version="2.6",
        compression="zstd",
        compression_level=3,
        use_dictionary=False,
        write_statistics=True,
        data_page_version="2.0",
        row_group_size=65_536,
    )
    directory = "models/test/tables/scenario-pnl.v2"
    decoded = advanced_module._read_table(
        files={f"{directory}/part-00000.parquet": sink.getvalue().to_pybytes()},
        schema_name="scenario-pnl",
        directory=directory,
        calculation_id=SHA_1,
        attempt_id=ATTEMPT_ID,
        defer_row_validation=True,
    )
    assert decoded is not None
    return decoded


def _semantic_tampered_scenario_table(
    fixture: _ScenarioValidationFixture,
    tamper_kind: str,
) -> AdvancedTable:
    rows = [dict(row) for row in fixture.rows]
    if tamper_kind == "lineage":
        rows[0]["calculation_id"] = SHA_2
    elif tamper_kind == "formula":
        rows[0]["signed_portfolio_pnl"] = cast(float, rows[0]["signed_portfolio_pnl"]) + 0.01
    elif tamper_kind == "forged_id":
        rows[0]["scenario_vector_id"] = "not-a-content-id"
    elif tamper_kind == "duplicate_id":
        rows[1]["scenario_valuation_id"] = rows[0]["scenario_valuation_id"]
    else:  # pragma: no cover - test helper invariant
        raise AssertionError(tamper_kind)
    return build_advanced_table("scenario-pnl", tuple(rows))


def _scenario_risk_rows(
    fixture: _ScenarioValidationFixture,
    scenarios: dict[str, AdvancedTableRow],
) -> list[dict[str, object]]:
    scenario_values = tuple(scenarios.values())
    rows: list[dict[str, object]] = []
    for confidence in (0.95, 0.975, 0.99):
        boundary, group_weight, before, after = advanced_module._weighted_var_boundary(
            scenario_values,
            confidence=confidence,
        )
        es_available = confidence in {0.975, 0.99}
        if es_available:
            allocations, alpha, _, fraction = advanced_module._scenario_tail_allocations(
                confidence=confidence,
                boundary_loss=boundary,
                scenarios=scenarios,
            )
            raw_es = (
                math.fsum(
                    cast(float, scenarios[scenario_id]["loss"]) * weight
                    for scenario_id, weight in allocations.items()
                )
                / alpha
            )
        else:
            alpha = None
            fraction = None
            raw_es = None
        rows.append(
            {
                "confidence_level": confidence,
                "analytical": False,
                "validation_only": True,
                "total_scenario_count": len(scenarios),
                "current_portfolio_value": 100.0,
                "var_available": True,
                "var_algorithm_id": "WEIGHTED_EMPIRICAL_INVERSE_CDF_V1",
                "raw_var": boundary,
                "public_var": max(0.0, boundary),
                "var_boundary_loss": boundary,
                "var_boundary_group_weight": group_weight,
                "var_cumulative_mass_before": before,
                "var_cumulative_mass_after": after,
                "weight_normalization_id": "EXPLICIT_WEIGHT_NORMALIZATION_V1",
                "original_weight_total": 1.0,
                "weight_normalization_factor": 1.0,
                "es_available": es_available,
                "es_algorithm_id": ("WEIGHTED_EXACT_TAIL_MASS_ES_V1" if es_available else None),
                "raw_es": raw_es,
                "public_es": None if raw_es is None else max(0.0, raw_es),
                "es_consumed_tail_mass": alpha,
                "es_effective_tail_count": (
                    None if alpha is None else alpha / (1.0 / len(scenarios))
                ),
                "es_boundary_loss": boundary if es_available else None,
                "es_boundary_consumed_fraction": fraction,
                "var_contribution_availability": "NOT_APPLICABLE",
                "es_contribution_availability": "NOT_APPLICABLE",
                "tail_availability": "AVAILABLE",
                "scenario_set_id": cast(dict[str, object], fixture.diagnostics["payload"])[
                    "scenario_set_id"
                ],
                "valued_scenario_set_id": cast(dict[str, object], fixture.diagnostics["payload"])[
                    "valued_scenario_set_id"
                ],
                "enumeration_policy_id": None,
                "source_start_session": None,
                "source_end_session": None,
                "source_scenario_count": None,
                "var_effective_tail_count": None,
                "var_distinct_source_cluster_count": None,
                "var_source_concentration": None,
                "es_distinct_source_cluster_count": None,
                "es_source_concentration": None,
            }
        )
    return rows


def test_normal_mc_scenario_fast_path_matches_oracle_and_preserves_golden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _scenario_validation_fixture()
    rowwise = _validate_scenario_fixture_rowwise(fixture)
    original_batches = advanced_module._CanonicalParquetRowSequence._iter_batches
    batch_scans = 0

    def counted_batches(
        rows: advanced_module._CanonicalParquetRowSequence,
    ) -> Iterator[pa.RecordBatch]:
        nonlocal batch_scans
        batch_scans += 1
        yield from original_batches(rows)

    def forbidden_rows(
        _: advanced_module._CanonicalParquetRowSequence,
    ) -> Iterator[AdvancedTableRow]:
        raise AssertionError("valid Normal-MC fast path materialized row objects")
        yield  # pragma: no cover

    monkeypatch.setattr(
        advanced_module._CanonicalParquetRowSequence,
        "_iter_batches",
        counted_batches,
    )
    monkeypatch.setattr(
        advanced_module._CanonicalParquetRowSequence,
        "__iter__",
        forbidden_rows,
    )
    compact = _validate_scenario_fixture_dispatch(fixture)
    assert isinstance(compact, advanced_module._CompactNormalMCScenarios)
    assert batch_scans == 1
    assert list(compact.losses) == [cast(float, row["loss"]) for row in rowwise.values()]
    assert "scenario_id" not in advanced_module._INTERNED_TABLE_FIELDS
    assert "scenario_vector_id" not in advanced_module._INTERNED_TABLE_FIELDS
    canonical = cast(advanced_module._CanonicalParquetRowSequence, fixture.table.rows)
    repeated = _scenario_validation_fixture()
    repeated_rows = cast(advanced_module._CanonicalParquetRowSequence, repeated.table.rows)
    assert canonical.parts == repeated_rows.parts
    assert sha256(canonical.parts[0]).hexdigest() == (
        "6a5df25090ea62797b6dbe230037c4840b39500e2d69e3f1713ff3325030edd0"
    )


def test_normal_mc_scenario_fast_path_scans_every_batch_and_part(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(advanced_module, "PARQUET_MAX_ROW_GROUP_ROWS", 7)
    monkeypatch.setattr(advanced_module, "PARQUET_MAX_PART_ROWS", 13)
    fixture = _scenario_validation_fixture()
    canonical = cast(advanced_module._CanonicalParquetRowSequence, fixture.table.rows)
    expected_batches = sum(len(groups) for groups in canonical.row_group_counts)
    original_batches = advanced_module._CanonicalParquetRowSequence._iter_batches
    yielded_batches = 0

    def counted_batches(
        rows: advanced_module._CanonicalParquetRowSequence,
    ) -> Iterator[pa.RecordBatch]:
        nonlocal yielded_batches
        for batch in original_batches(rows):
            yielded_batches += 1
            yield batch

    monkeypatch.setattr(
        advanced_module._CanonicalParquetRowSequence,
        "_iter_batches",
        counted_batches,
    )
    compact = _validate_scenario_fixture_dispatch(fixture)
    assert isinstance(compact, advanced_module._CompactNormalMCScenarios)
    assert yielded_batches == expected_batches
    assert canonical.part_row_counts == (13, 13, 13, 1)


@pytest.mark.parametrize(
    ("tamper_kind", "expected_code"),
    (
        ("enum", "ADVANCED_ARTIFACT_ROW_ENUM_INVALID"),
        ("nonfinite", "ADVANCED_ARTIFACT_ROW_INVALID"),
        ("order", "ADVANCED_ARTIFACT_ROW_ORDER_INVALID"),
    ),
)
def test_normal_mc_scenario_structural_fast_failure_matches_row_oracle(
    tamper_kind: str,
    expected_code: str,
) -> None:
    fixture = _scenario_validation_fixture()
    table = _arrow_tampered_scenario_table(fixture, tamper_kind)
    with pytest.raises(AdvancedRiskArtifactError) as dispatched:
        _validate_scenario_fixture_dispatch(fixture, table=table)
    with pytest.raises(AdvancedRiskArtifactError) as rowwise:
        _validate_scenario_fixture_rowwise(fixture, table=table)
    assert str(dispatched.value.code) == expected_code
    assert str(rowwise.value.code) == expected_code


@pytest.mark.parametrize(
    ("tamper_kind", "expected_code"),
    (
        ("lineage", "ADVANCED_ARTIFACT_ROW_LINEAGE_MISMATCH"),
        ("formula", "ADVANCED_ARTIFACT_SCENARIO_PNL_MISMATCH"),
        ("forged_id", "ADVANCED_ARTIFACT_SCENARIO_PNL_MISMATCH"),
        ("duplicate_id", "ADVANCED_ARTIFACT_SCENARIO_LINEAGE_MISMATCH"),
    ),
)
def test_normal_mc_scenario_semantic_fast_failure_matches_row_oracle(
    tamper_kind: str,
    expected_code: str,
) -> None:
    fixture = _scenario_validation_fixture()
    table = _semantic_tampered_scenario_table(fixture, tamper_kind)
    with pytest.raises(AdvancedRiskArtifactError) as dispatched:
        _validate_scenario_fixture_dispatch(fixture, table=table)
    with pytest.raises(AdvancedRiskArtifactError) as rowwise:
        _validate_scenario_fixture_rowwise(fixture, table=table)
    assert str(dispatched.value.code) == expected_code
    assert str(rowwise.value.code) == expected_code


def test_normal_mc_compact_boundaries_ties_and_summary_match_row_oracle() -> None:
    fixture = _scenario_validation_fixture()
    compact = advanced_module._validate_normal_mc_scenario_table_fast(
        result=fixture.result,
        diagnostics=fixture.diagnostics,
        table=fixture.table,
        row_lineage=fixture.row_lineage,
        normal_mc_replication_counts=fixture.replication_counts,
    )
    rowwise = _validate_scenario_fixture_rowwise(fixture)
    confidences = (0.95, 0.975, 0.99)
    compact_boundaries = advanced_module._compact_weighted_var_boundaries(
        compact,
        confidences=confidences,
    )
    rowwise_boundaries = {
        confidence: advanced_module._weighted_var_boundary(
            tuple(rowwise.values()),
            confidence=confidence,
        )
        for confidence in confidences
    }
    assert compact_boundaries == rowwise_boundaries
    risk_rows = _scenario_risk_rows(fixture, rowwise)
    compact_allocations = advanced_module._validate_scenario_summary(
        result=fixture.result,
        diagnostics=fixture.diagnostics,
        rows=risk_rows,
        scenarios=compact,
    )
    rowwise_allocations = advanced_module._validate_scenario_summary(
        result=fixture.result,
        diagnostics=fixture.diagnostics,
        rows=risk_rows,
        scenarios=rowwise,
    )
    assert compact_allocations == rowwise_allocations


def _validate_factor_fixture_rowwise(
    fixture: _FactorValidationFixture,
    *,
    table: AdvancedTable | None = None,
    scenarios: dict[str, AdvancedTableRow] | None = None,
) -> None:
    selected_table = fixture.table if table is None else table
    advanced_module._validate_factor_rows_rowwise(
        result=fixture.result,
        diagnostics=fixture.diagnostics,
        fit_payload=fixture.fit_payload,
        fit_tables={},
        scenarios=fixture.scenarios if scenarios is None else scenarios,
        rows=advanced_module._lineage_checked_rows(
            selected_table,
            fixture.row_lineage,
            code="ADVANCED_ARTIFACT_ROW_LINEAGE_MISMATCH",
        ),
    )


def _validate_factor_fixture_dispatch(
    fixture: _FactorValidationFixture,
    *,
    table: AdvancedTable | None = None,
    scenarios: dict[str, AdvancedTableRow] | None = None,
) -> None:
    advanced_module._validate_factor_table(
        result=fixture.result,
        diagnostics=fixture.diagnostics,
        fit_payload=fixture.fit_payload,
        fit_tables={},
        scenarios=fixture.scenarios if scenarios is None else scenarios,
        table=fixture.table if table is None else table,
        row_lineage=fixture.row_lineage,
        fhs_fit_index=fixture.fhs_fit_index,
    )


def _arrow_tampered_factor_table(
    fixture: _FactorValidationFixture,
    tamper_kind: str,
) -> AdvancedTable:
    canonical = cast(advanced_module._CanonicalParquetRowSequence, fixture.table.rows)
    assert len(canonical.parts) == 1
    table = pq.read_table(pa.BufferReader(canonical.parts[0]), use_threads=False)
    if tamper_kind == "order":
        table = table.take(pa.array(tuple(reversed(range(table.num_rows))), type=pa.int64()))
    elif tamper_kind == "incomplete":
        table = table.slice(0, table.num_rows - 1)
    else:
        column_name = {
            "closed_empty": "source_value_kind",
            "closed_nul": "source_value_kind",
            "enum": "source_value_kind",
            "lineage_empty": "calculation_id",
            "lineage_nul": "calculation_id",
            "nonfinite": "source_value",
        }[tamper_kind]
        column_index = table.schema.get_field_index(column_name)
        field = table.schema.field(column_index)
        values = table.column(column_index).to_pylist()
        values[0] = {
            "closed_empty": "",
            "closed_nul": "OBSERVED_RETURN_ROW\x00",
            "enum": "NOT_A_SOURCE_KIND",
            "lineage_empty": "",
            "lineage_nul": f"{SHA_1}\x00",
            "nonfinite": float("inf"),
        }[tamper_kind]
        table = table.set_column(column_index, field, pa.array(values, type=field.type))
    sink = pa.BufferOutputStream()
    pq.write_table(
        table,
        sink,
        version="2.6",
        compression="zstd",
        compression_level=3,
        use_dictionary=False,
        write_statistics=True,
        data_page_version="2.0",
        row_group_size=65_536,
    )
    directory = "models/test/tables/scenario-factor-state.v2"
    decoded = advanced_module._read_table(
        files={f"{directory}/part-00000.parquet": sink.getvalue().to_pybytes()},
        schema_name="scenario-factor-state",
        directory=directory,
        calculation_id=SHA_1,
        attempt_id=ATTEMPT_ID,
        defer_row_validation=True,
    )
    assert decoded is not None
    return decoded


def _semantic_tampered_factor_table(
    fixture: _FactorValidationFixture,
    tamper_kind: str,
) -> AdvancedTable:
    rows = [dict(row) for row in fixture.rows]
    if tamper_kind == "lineage":
        rows[0]["calculation_id"] = SHA_2
    elif tamper_kind == "source":
        rows[0]["source_value"] = cast(float, rows[0]["source_value"]) + 0.01
    elif tamper_kind == "weight":
        rows[0]["scenario_weight"] = cast(float, rows[0]["scenario_weight"]) / 2.0
    elif tamper_kind == "recursion":
        rows[0]["recursion_policy_id"] = "FORGED_RECURSION"
    elif tamper_kind == "terminal":
        rows[0]["terminal_factor_log_return"] = (
            cast(float, rows[0]["terminal_factor_log_return"]) + 0.01
        )
    elif tamper_kind == "forged_id":
        rows[0]["scenario_vector_id"] = SHA_4
    else:  # pragma: no cover - test helper invariant
        raise AssertionError(tamper_kind)
    return build_advanced_table("scenario-factor-state", tuple(rows))


def test_factor_state_single_batch_groups_are_zero_copy_record_batch_slices(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _factor_validation_fixture()
    canonical = cast(advanced_module._CanonicalParquetRowSequence, fixture.table.rows)
    batches = list(canonical._iter_batches())
    assert len(batches) == 1
    source_batch = batches[0]
    enumeration_index = advanced_module._field_indices("scenario-factor-state")["enumeration_index"]
    source_buffer = source_batch.column(enumeration_index).buffers()[1]
    assert source_buffer is not None

    def known_batch(
        rows: advanced_module._CanonicalParquetRowSequence,
    ) -> Iterator[pa.RecordBatch]:
        assert rows is canonical
        yield source_batch

    def forbidden_combine(_: object) -> pa.Table:
        raise AssertionError("a single-batch scenario group was materialized")

    monkeypatch.setattr(
        advanced_module._CanonicalParquetRowSequence,
        "_iter_batches",
        known_batch,
    )
    monkeypatch.setattr(advanced_module, "_combine_factor_group_parts", forbidden_combine)
    groups = list(
        advanced_module._iter_factor_scenario_groups(
            canonical,
            row_lineage=fixture.row_lineage,
        )
    )

    assert len(groups) == len(fixture.scenarios)
    assert all(isinstance(group, pa.RecordBatch) for _, group in groups)
    for _, group in groups:
        assert isinstance(group, pa.RecordBatch)
        group_buffer = group.column(enumeration_index).buffers()[1]
        assert group_buffer is not None
        assert group_buffer.address == source_buffer.address


def test_factor_state_fast_path_matches_row_oracle_and_decodes_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _factor_validation_fixture()
    _validate_factor_fixture_rowwise(fixture)
    original_batches = advanced_module._CanonicalParquetRowSequence._iter_batches
    batch_scans = 0
    row_scans = 0

    def counted_batches(
        rows: advanced_module._CanonicalParquetRowSequence,
    ) -> Iterator[pa.RecordBatch]:
        nonlocal batch_scans
        batch_scans += 1
        yield from original_batches(rows)

    def forbidden_rows(
        rows: advanced_module._CanonicalParquetRowSequence,
    ) -> Iterator[AdvancedTableRow]:
        nonlocal row_scans
        row_scans += 1
        raise AssertionError("valid factor-state fast path materialized row objects")
        yield  # pragma: no cover

    monkeypatch.setattr(
        advanced_module._CanonicalParquetRowSequence,
        "_iter_batches",
        counted_batches,
    )
    monkeypatch.setattr(
        advanced_module._CanonicalParquetRowSequence,
        "__iter__",
        forbidden_rows,
    )
    _validate_factor_fixture_dispatch(fixture)
    assert batch_scans == 1
    assert row_scans == 0
    canonical = cast(advanced_module._CanonicalParquetRowSequence, fixture.table.rows)
    repeated = _factor_validation_fixture()
    repeated_canonical = cast(
        advanced_module._CanonicalParquetRowSequence,
        repeated.table.rows,
    )
    assert canonical.parts == repeated_canonical.parts
    assert sha256(canonical.parts[0]).hexdigest() == (
        "91221add49c27c81b7821ba48a312db8afef9c7f4f25f7447658ecfdc8ce5704"
    )


def test_factor_state_groups_cross_row_group_and_part_boundaries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(advanced_module, "PARQUET_MAX_ROW_GROUP_ROWS", 3)
    monkeypatch.setattr(advanced_module, "PARQUET_MAX_PART_ROWS", 5)
    fixture = _factor_validation_fixture()
    canonical = cast(advanced_module._CanonicalParquetRowSequence, fixture.table.rows)
    assert canonical.part_row_counts == (5, 3)
    assert canonical.row_group_counts == ((3, 2), (3,))
    original_combine = advanced_module._combine_factor_group_parts
    combined_part_counts: list[int] = []

    def counted_combine(parts: object) -> pa.Table:
        checked = cast(list[pa.RecordBatch], parts)
        combined_part_counts.append(len(checked))
        return original_combine(checked)

    monkeypatch.setattr(advanced_module, "_combine_factor_group_parts", counted_combine)
    groups = list(
        advanced_module._iter_factor_scenario_groups(
            canonical,
            row_lineage=fixture.row_lineage,
        )
    )
    assert [type(group) for _, group in groups] == [
        pa.RecordBatch,
        pa.Table,
        pa.Table,
        pa.RecordBatch,
    ]
    assert combined_part_counts == [2, 2]
    _validate_factor_fixture_dispatch(fixture)
    assert combined_part_counts == [2, 2, 2, 2]


@pytest.mark.parametrize(
    ("tamper_kind", "expected_code"),
    (
        ("closed_empty", "ADVANCED_ARTIFACT_ROW_INVALID"),
        ("closed_nul", "ADVANCED_ARTIFACT_ROW_INVALID"),
        ("enum", "ADVANCED_ARTIFACT_ROW_ENUM_INVALID"),
        ("lineage_empty", "ADVANCED_ARTIFACT_ROW_INVALID"),
        ("lineage_nul", "ADVANCED_ARTIFACT_ROW_INVALID"),
        ("nonfinite", "ADVANCED_ARTIFACT_ROW_INVALID"),
        ("order", "ADVANCED_ARTIFACT_ROW_ORDER_INVALID"),
        ("incomplete", "ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH"),
    ),
)
def test_factor_state_structural_fast_failure_matches_row_oracle(
    tamper_kind: str,
    expected_code: str,
) -> None:
    fixture = _factor_validation_fixture()
    table = _arrow_tampered_factor_table(fixture, tamper_kind)
    with pytest.raises(AdvancedRiskArtifactError) as dispatched:
        _validate_factor_fixture_dispatch(fixture, table=table)
    with pytest.raises(AdvancedRiskArtifactError) as rowwise:
        _validate_factor_fixture_rowwise(fixture, table=table)
    assert str(dispatched.value.code) == expected_code
    assert str(rowwise.value.code) == expected_code


@pytest.mark.parametrize(
    ("tamper_kind", "expected_code"),
    (
        ("lineage", "ADVANCED_ARTIFACT_ROW_LINEAGE_MISMATCH"),
        ("source", "ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH"),
        ("weight", "ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH"),
        ("recursion", "ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH"),
        ("terminal", "ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH"),
        ("forged_id", "ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH"),
    ),
)
def test_factor_state_semantic_fast_failure_matches_row_oracle(
    tamper_kind: str,
    expected_code: str,
) -> None:
    fixture = _factor_validation_fixture()
    table = _semantic_tampered_factor_table(fixture, tamper_kind)
    with pytest.raises(AdvancedRiskArtifactError) as dispatched:
        _validate_factor_fixture_dispatch(fixture, table=table)
    with pytest.raises(AdvancedRiskArtifactError) as rowwise:
        _validate_factor_fixture_rowwise(fixture, table=table)
    assert str(dispatched.value.code) == expected_code
    assert str(rowwise.value.code) == expected_code


def test_consistently_forged_factor_vector_id_is_rejected() -> None:
    fixture = _factor_validation_fixture()
    scenario_id = sorted(fixture.scenarios)[0]
    forged_scenarios = dict(fixture.scenarios)
    forged_scenario = fixture.scenarios[scenario_id].as_mapping()
    forged_scenario["scenario_vector_id"] = SHA_4
    forged_scenarios[scenario_id] = AdvancedTableRow("scenario-pnl", forged_scenario)
    rows = [dict(row) for row in fixture.rows]
    for row in rows:
        if row["scenario_id"] == scenario_id:
            row["scenario_vector_id"] = SHA_4
    table = build_advanced_table("scenario-factor-state", tuple(rows))
    with pytest.raises(AdvancedRiskArtifactError) as failure:
        _validate_factor_fixture_dispatch(
            fixture,
            table=table,
            scenarios=forged_scenarios,
        )
    assert str(failure.value.code) == "ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH"


def test_fhs_factor_fast_path_reuses_validated_fit_index_without_fit_table_decode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _factor_validation_fixture(filtered=True)
    fallback_calls = 0

    def forbidden_fallback(**_: object) -> None:
        nonlocal fallback_calls
        fallback_calls += 1
        raise AssertionError("valid FHS fast path reread conditional-volatility-state")

    monkeypatch.setattr(
        advanced_module,
        "_validate_factor_rows_rowwise",
        forbidden_fallback,
    )
    _validate_factor_fixture_dispatch(fixture)
    _validate_factor_fixture_dispatch(fixture)
    assert fixture.fhs_fit_index is not None
    assert fallback_calls == 0


def test_scaled_table_uses_canonical_bytes_without_retained_rows() -> None:
    base = _row("student-t-profile")
    base.update(
        {
            "calculation_id": SHA_1,
            "attempt_id": ATTEMPT_ID,
            "model_id": "model-sha256-" + "a" * 64,
            "fitted_model_id": "fitted-model-sha256-" + "b" * 64,
            "model_semantic_version": "2.0.0",
            "point_kinds": ["FIXED_PROFILE_NODE"],
        }
    )
    gc.collect()
    baseline_row_objects = sum(type(value) is AdvancedTableRow for value in gc.get_objects())
    table = build_advanced_table(
        "student-t-profile",
        ({**base, "profile_point_index": index, "nu": float(index + 3)} for index in range(65_537)),
    )
    gc.collect()
    assert (
        sum(type(value) is AdvancedTableRow for value in gc.get_objects()) == baseline_row_objects
    )
    rows = cast(advanced_module._CanonicalParquetRowSequence, table.rows)
    assert rows.part_row_counts == (65_537,)
    assert rows.row_group_counts == ((65_536, 1),)
    directory = "models/test/tables/student-t-profile.v2"
    encoded = advanced_module._serialize_table(
        table,
        directory=directory,
        calculation_id=SHA_1,
        attempt_id=ATTEMPT_ID,
    )
    assert len(encoded) == 1
    content = next(iter(encoded.values()))
    assert content is rows.parts[0]
    assert len(content) == 155_879
    assert sha256(content).hexdigest() == (
        "37ad196d44e1611457829f31e92138e6acbc048d4509bd3d9406f1924c0e3e9e"
    )
    parquet_file = pq.ParquetFile(pa.BufferReader(content))
    assert parquet_file.metadata.num_rows == 65_537
    assert parquet_file.metadata.num_row_groups == 2
    decoded = advanced_module._read_table(
        files=encoded,
        schema_name="student-t-profile",
        directory=directory,
        calculation_id=SHA_1,
        attempt_id=ATTEMPT_ID,
    )
    assert decoded == table
    assert cast(advanced_module._CanonicalParquetRowSequence, decoded.rows).parts[0] is content


def test_scaled_100000_row_table_retains_only_canonical_parts() -> None:
    base = _row("student-t-profile")
    base.update(
        {
            "calculation_id": SHA_1,
            "attempt_id": ATTEMPT_ID,
            "model_id": "model-sha256-" + "a" * 64,
            "fitted_model_id": "fitted-model-sha256-" + "b" * 64,
            "model_semantic_version": "2.0.0",
            "point_kinds": ["FIXED_PROFILE_NODE"],
        }
    )
    gc.collect()
    baseline_row_objects = sum(type(value) is AdvancedTableRow for value in gc.get_objects())
    table = build_advanced_table(
        "student-t-profile",
        (
            {**base, "profile_point_index": index, "nu": float(index + 3)}
            for index in range(100_000)
        ),
    )
    gc.collect()
    assert (
        sum(type(value) is AdvancedTableRow for value in gc.get_objects()) == baseline_row_objects
    )
    rows = cast(advanced_module._CanonicalParquetRowSequence, table.rows)
    assert len(rows) == 100_000
    assert rows.part_row_counts == (100_000,)
    assert rows.row_group_counts == ((65_536, 34_464),)
    assert len(rows.parts) == 1
    assert len(rows.parts[0]) < 300_000


@pytest.mark.parametrize(
    ("format_version", "compression", "use_dictionary", "write_statistics"),
    (
        ("1.0", "zstd", False, True),
        ("2.6", None, False, True),
        ("2.6", "zstd", True, True),
        ("2.6", "zstd", False, False),
    ),
)
def test_resealed_parquet_with_wrong_physical_policy_fails_closed(
    format_version: str,
    compression: str | None,
    use_dictionary: bool,
    write_statistics: bool,
) -> None:
    calculation = _calculation()
    attempt = _attempt(calculation, AttemptStatus.COMPLETED)
    envelope = FinancialResultEnvelope(attempt, {"result": "available"})
    fit, evaluation = _analytical_artifacts(calculation, attempt)
    package = build_advanced_risk_sealed_package(
        calculation=calculation,
        attempt=attempt,
        result_envelope=envelope,
        fits=(fit,),
        evaluations=(evaluation,),
    )
    artifacts = {
        row.relative_path: row.content
        for row in package.files
        if row.relative_path
        not in {
            "calculation-manifest.v1.json",
            "attempt-manifest.v1.json",
            "checksums.sha256",
            "seal.v1.json",
        }
    }
    target_path = next(
        path for path in artifacts if path.endswith("risk-summary.v2/part-00000.parquet")
    )
    table = pq.read_table(pa.BufferReader(artifacts[target_path]), use_threads=False)
    sink = pa.BufferOutputStream()
    pq.write_table(
        table,
        sink,
        version=format_version,
        compression=compression,
        use_dictionary=use_dictionary,
        write_statistics=write_statistics,
        data_page_version="2.0",
        row_group_size=65_536,
    )
    artifacts[target_path] = sink.getvalue().to_pybytes()
    resigned = build_sealed_package(
        calculation,
        attempt,
        envelope,
        artifacts,
        dict(package.schema_catalog),
    )
    with pytest.raises(AdvancedRiskArtifactError) as failure:
        validate_advanced_risk_artifact_package(resigned)
    assert str(failure.value.code) == "ADVANCED_ARTIFACT_PARQUET_INVALID"


def test_resealed_analytical_summary_tamper_is_reconciled_to_diagnostics() -> None:
    calculation = _calculation()
    attempt = _attempt(calculation, AttemptStatus.COMPLETED)
    envelope = FinancialResultEnvelope(attempt, {"result": "available"})
    fit, evaluation = _analytical_artifacts(calculation, attempt)
    tables = {table.schema_name: table for table in evaluation.tables}
    summary_rows = [row.as_mapping() for row in tables["risk-summary"].rows]
    summary_rows[0]["raw_var"] = cast(float, summary_rows[0]["raw_var"]) + 1.0
    summary_rows[0]["public_var"] = summary_rows[0]["raw_var"]
    tampered_evaluation = AdvancedEvaluationArtifact(
        evaluation.model_result_json,
        evaluation.diagnostics_json,
        (
            build_advanced_table(
                "risk-summary",
                _ordered_rows("risk-summary", summary_rows),
            ),
            tables["contribution"],
        ),
    )
    fit_artifacts, fit_schemas = advanced_module._encode_fit(
        fit,
        calculation_id=calculation.calculation_id,
        attempt_id=attempt.attempt_id,
    )
    evaluation_artifacts, evaluation_schemas = advanced_module._encode_evaluation(
        tampered_evaluation,
        calculation_id=calculation.calculation_id,
        attempt_id=attempt.attempt_id,
    )
    artifacts = {**fit_artifacts, **evaluation_artifacts}
    catalog = {name: "2.0" for name in fit_schemas.union(evaluation_schemas)}
    resigned = build_sealed_package(
        calculation,
        attempt,
        envelope,
        artifacts,
        catalog,
    )
    with pytest.raises(AdvancedRiskArtifactError) as failure:
        validate_advanced_risk_artifact_package(resigned)
    assert str(failure.value.code) == "ADVANCED_ARTIFACT_RISK_SUMMARY_MISMATCH"


def test_partial_with_both_ten_session_results_absent_requires_exact_pair_failure() -> None:
    calculation = _calculation()
    attempt = _attempt(calculation, AttemptStatus.PARTIAL)
    fit, evaluation = _analytical_artifacts(calculation, attempt)
    exact = FinancialResultEnvelope(
        attempt,
        {"result": "partial"},
        failure_code=FailureCode("TEN_SESSION_REQUIRED_PAIR_INCOMPLETE"),
    )
    package = build_advanced_risk_sealed_package(
        calculation=calculation,
        attempt=attempt,
        result_envelope=exact,
        fits=(fit,),
        evaluations=(evaluation,),
    )
    assert validate_advanced_risk_artifact_package(package).package is package

    wrong = FinancialResultEnvelope(
        attempt,
        {"result": "partial"},
        failure_code=FailureCode("MODEL_FIT_FAILED"),
    )
    with pytest.raises(AdvancedRiskArtifactError) as failure:
        build_advanced_risk_sealed_package(
            calculation=calculation,
            attempt=attempt,
            result_envelope=wrong,
            fits=(fit,),
            evaluations=(evaluation,),
        )
    assert str(failure.value.code) == "TEN_SESSION_REQUIRED_PAIR_INCOMPLETE"


def test_warning_status_must_match_exact_fit_evaluation_and_attempt_findings() -> None:
    calculation = _calculation()
    attempt = _attempt(calculation, AttemptStatus.COMPLETED)
    fit, evaluation = _analytical_artifacts(calculation, attempt)
    fit_payload = fit.payload()
    fit_payload["fit_status"] = "COMPLETED_WITH_WARNINGS"
    phantom_fit_warning = AdvancedFitArtifact(fit_payload)
    with pytest.raises(AdvancedRiskArtifactError) as fit_failure:
        build_advanced_risk_sealed_package(
            calculation=calculation,
            attempt=attempt,
            result_envelope=FinancialResultEnvelope(attempt, {"result": "available"}),
            fits=(phantom_fit_warning,),
            evaluations=(evaluation,),
        )
    assert str(fit_failure.value.code) == "ADVANCED_ARTIFACT_FIT_STATUS_MISMATCH"

    result = evaluation.model_result_payload()
    result["model_result_status"] = "COMPLETED_WITH_WARNINGS"
    phantom_warning = AdvancedEvaluationArtifact(
        result,
        evaluation.diagnostics_json,
        evaluation.tables,
    )
    with pytest.raises(AdvancedRiskArtifactError) as evaluation_failure:
        build_advanced_risk_sealed_package(
            calculation=calculation,
            attempt=attempt,
            result_envelope=FinancialResultEnvelope(attempt, {"result": "available"}),
            fits=(fit,),
            evaluations=(phantom_warning,),
        )
    assert str(evaluation_failure.value.code) == ("ADVANCED_ARTIFACT_EVALUATION_STATUS_MISMATCH")

    warning_attempt = _attempt(calculation, AttemptStatus.COMPLETED_WITH_WARNINGS)
    warning_fit, warning_evaluation = _analytical_artifacts(calculation, warning_attempt)
    with pytest.raises(AdvancedRiskArtifactError) as attempt_failure:
        build_advanced_risk_sealed_package(
            calculation=calculation,
            attempt=warning_attempt,
            result_envelope=FinancialResultEnvelope(
                warning_attempt,
                {"result": "available"},
            ),
            fits=(warning_fit,),
            evaluations=(warning_evaluation,),
        )
    assert str(attempt_failure.value.code) == "ADVANCED_ARTIFACT_ATTEMPT_STATUS_INVALID"
