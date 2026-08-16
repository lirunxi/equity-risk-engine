"""Projection of the M4 reference calculation into the closed generation-2 seal.

The projector copies already-computed immutable model, scenario, valuation, and risk
evidence.  It does not refit models, recalculate risk, or invent missing lineage.
"""

from __future__ import annotations

import gc
import json
import math
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Final, cast

from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
)
from equity_risk_engine.domain.canonical import canonical_json, canonical_sha256_id
from equity_risk_engine.domain.vocabulary import AttemptStatus
from equity_risk_engine.models.contracts import (
    TAIL_SOURCE_POLICY_ID,
    TEN_SESSION_BLOCK_POLICY_ID,
    UNCHANGED_ROW_POLICY_ID,
    AnalyticalRiskOutput,
    EvaluationMethod,
    EvaluationOutcomeStatus,
    FilteredHistoricalState,
    FittedModel,
    Horizon,
    ModelEvaluationOutcome,
    ModelFamily,
    StudentTFittedState,
)
from equity_risk_engine.persistence.advanced_risk_artifacts import (
    AdvancedEvaluationArtifact,
    AdvancedFitArtifact,
    AdvancedTable,
    ValidatedAdvancedRiskArtifactPackage,
    build_advanced_risk_sealed_package,
    build_advanced_table,
    expected_advanced_table_paths,
    validate_advanced_risk_artifact_package,
)
from equity_risk_engine.persistence.contracts import SealedPackage
from equity_risk_engine.risk.filtered_historical import (
    FhsOneSessionRiskResult,
    FhsTenSessionRiskResult,
)
from equity_risk_engine.risk.historical import HistoricalV2RiskResult
from equity_risk_engine.risk.precision import ReplicatedPrecisionResult
from equity_risk_engine.risk.source_tail import SourceTailEvidence
from equity_risk_engine.risk.tails import (
    TailMassAllocation,
    WeightedExpectedShortfallResult,
    WeightedVaRResult,
)
from equity_risk_engine.simulation.filtered_historical import (
    FhsOneSessionScenarioSet,
    FhsTenSessionScenarioSet,
)
from equity_risk_engine.simulation.historical import HistoricalV2ScenarioSet
from equity_risk_engine.simulation.normal_mc import (
    NormalMCMarketScenario,
    iter_normal_mc_market_scenario_batches,
)
from equity_risk_engine.testing.m4_all_model_reference import (
    M4AvailableEvaluations,
    M4ReferenceEvaluations,
    M4ReferenceFits,
    M4ReferenceFixture,
    build_m4_reference_fixture,
    evaluate_m4_reference_delta_normal,
    evaluate_m4_reference_fhs_one_session,
    evaluate_m4_reference_fhs_ten_session,
    evaluate_m4_reference_historical_one_session,
    evaluate_m4_reference_historical_ten_session,
    evaluate_m4_reference_normal_mc,
    evaluate_m4_reference_student_t,
    fit_m4_reference_models,
)
from equity_risk_engine.valuation.filtered_historical import FhsValuedScenarioSet
from equity_risk_engine.valuation.historical import HistoricalV2ValuedScenarioSet
from equity_risk_engine.valuation.normal_mc import (
    NormalMCCompactValuedScenario,
    NormalMCCompactValuedScenarioSet,
)
from equity_risk_engine.valuation.retail import (
    RetailScenarioVector,
    value_retail_scenario,
)

M4_REFERENCE_ATTEMPT_ID: Final = "4d4a0008-0000-4000-8000-000000000001"

_METHOD_DETAILS: Final[dict[EvaluationMethod, tuple[str, int, str]]] = {
    EvaluationMethod.ANALYTICAL: (
        "ANALYTICAL_DELTA_NORMAL_V1",
        1,
        "ANALYTICAL_DELTA_NORMAL_V1",
    ),
    EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION: (
        "NORMAL_MONTE_CARLO_VALIDATION_V1",
        1,
        "NORMAL_MONTE_CARLO_VALIDATION_V1",
    ),
    EvaluationMethod.EMPIRICAL_HISTORICAL: (
        "EMPIRICAL_HISTORICAL_V1",
        1,
        "EMPIRICAL_HISTORICAL_ENUMERATION_V1",
    ),
    EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL: (
        "DIRECT_HISTORICAL_10D_CONTROL_V1",
        10,
        "DIRECT_HISTORICAL_10D_ENUMERATION_V1",
    ),
    EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D: (
        "DETERMINISTIC_FILTERED_HISTORICAL_V1",
        1,
        "DETERMINISTIC_FILTERED_HISTORICAL_ENUMERATION_1D_V1",
    ),
    EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D: (
        "DETERMINISTIC_FILTERED_HISTORICAL_V1",
        10,
        "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_ENUMERATION_10D_V1",
    ),
    EvaluationMethod.ANALYTICAL_DELTA_T: (
        "ANALYTICAL_DELTA_T_V1",
        1,
        "ANALYTICAL_DELTA_T_V1",
    ),
}

_DETERMINISTIC_METHODS: Final = frozenset(
    {
        EvaluationMethod.EMPIRICAL_HISTORICAL,
        EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
        EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
        EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
    }
)

_ORIGIN_KINDS: Final[dict[EvaluationMethod, str]] = {
    EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION: "STOCHASTIC_DRAW",
    EvaluationMethod.EMPIRICAL_HISTORICAL: "OBSERVED_RETURN_ROW",
    EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL: "OBSERVED_RETURN_BLOCK",
    EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D: ("NORMALIZED_RESIDUAL_ROW"),
    EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D: ("NORMALIZED_RESIDUAL_BLOCK"),
}


class M4ReferenceArtifactError(ValueError):
    """Stable reference-projector failure."""


def _schema_root() -> Path:
    packaged = Path(__file__).resolve().parents[1] / "schemas"
    if packaged.is_dir():
        return packaged
    source = Path(__file__).resolve().parents[3] / "schemas"
    if source.is_dir():
        return source
    raise M4ReferenceArtifactError("M4_REFERENCE_SCHEMA_SOURCE_MISSING")


@lru_cache(maxsize=16)
def _table_field_contract(
    schema_name: str,
) -> tuple[tuple[tuple[str, str, bool], ...], tuple[str, ...]]:
    try:
        source = json.loads(
            (_schema_root() / f"{schema_name}.v2.schema.json").read_text(encoding="utf-8")
        )
        fields = source["fields"]
        primary_key = source["primary_key"]
        if type(fields) is not list or type(primary_key) is not list:
            raise ValueError
        checked: list[tuple[str, str, bool]] = []
        for row in fields:
            if (
                type(row) is not list
                or len(row) != 3
                or type(row[0]) is not str
                or type(row[1]) is not str
                or type(row[2]) is not bool
            ):
                raise ValueError
            checked.append((row[0], row[1], row[2]))
        checked_names = {name for name, _, _ in checked}
        if (
            any(type(name) is not str for name in primary_key)
            or len(set(primary_key)) != len(primary_key)
            or not set(primary_key).issubset(checked_names)
        ):
            raise ValueError
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError, ValueError):
        raise M4ReferenceArtifactError("M4_REFERENCE_SCHEMA_CONTRACT_INVALID") from None
    return tuple(checked), tuple(cast(list[str], primary_key))


def _complete_row(schema_name: str, values: Mapping[str, object]) -> dict[str, object]:
    fields, _ = _table_field_contract(schema_name)
    names = {name for name, _, _ in fields}
    if not set(values).issubset(names):
        raise M4ReferenceArtifactError("M4_REFERENCE_TABLE_PROJECTION_INVALID")
    output = {name: (None if nullable else values.get(name)) for name, _, nullable in fields}
    output.update(values)
    if any(output[name] is None and not nullable for name, _, nullable in fields):
        raise M4ReferenceArtifactError("M4_REFERENCE_TABLE_PROJECTION_INCOMPLETE")
    return output


def _advanced_table(
    schema_name: str,
    rows: Iterable[Mapping[str, object]],
) -> AdvancedTable:
    return build_advanced_table(
        schema_name,
        (_complete_row(schema_name, row) for row in rows),
    )


def _advanced_table_sorted(
    schema_name: str,
    rows: Iterable[Mapping[str, object]],
) -> AdvancedTable:
    """Sort only small projection tables; giant tables use canonical generators."""

    _, primary_key = _table_field_contract(schema_name)
    materialized = [_complete_row(schema_name, row) for row in rows]
    materialized.sort(key=lambda row: tuple(row[name] for name in primary_key))
    return build_advanced_table(schema_name, materialized)


def _table_paths(
    table: AdvancedTable,
    *,
    fitted: FittedModel,
    evaluation_method: str | None = None,
) -> tuple[str, ...]:
    return expected_advanced_table_paths(
        schema_name=table.schema_name,
        row_count=len(table.rows),
        registered_model_slug=fitted.descriptor.registered_model_slug,
        model_id=fitted.descriptor.model_id,
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=evaluation_method,
    )


def _fit_request_identity(fitted: FittedModel) -> dict[str, object]:
    request = fitted.fit_request
    return {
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
    }


def _fit_finding_codes(fitted: FittedModel) -> tuple[str, ...]:
    state = fitted.fitted_state
    if type(state) is FilteredHistoricalState:
        return tuple(
            sorted(
                {
                    code
                    for factor in state.ordered_factor_fit_states
                    for code in factor.finding_codes
                }
            )
        )
    if type(state) is StudentTFittedState:
        return state.finding_codes
    return ()


def _fhs_fit_tables(
    *,
    fitted: FittedModel,
    artifacts: object,
    calculation_id: str,
    attempt_id: str,
) -> tuple[AdvancedTable, AdvancedTable]:
    from equity_risk_engine.models.filtered_historical import (
        FilteredHistoricalFitArtifacts,
    )

    if (
        type(artifacts) is not FilteredHistoricalFitArtifacts
        or artifacts.fitted_model is not fitted
        or type(fitted.fitted_state) is not FilteredHistoricalState
    ):
        raise M4ReferenceArtifactError("M4_REFERENCE_FHS_FIT_ARTIFACT_INVALID")
    state = fitted.fitted_state
    factor_states = state.ordered_factor_fit_states

    def factor_rows() -> Iterator[Mapping[str, object]]:
        for factor in factor_states:
            selected = factor.ordered_optimizer_attempts[factor.selected_attempt_index]
            yield {
                "calculation_id": calculation_id,
                "attempt_id": attempt_id,
                "model_id": fitted.descriptor.model_id,
                "fitted_model_id": fitted.fitted_model_id,
                "model_semantic_version": fitted.descriptor.model_semantic_version,
                "risk_factor_id": factor.risk_factor_id,
                "selected_specification": factor.selected_specification.value,
                "conditional_volatility_policy_id": factor.conditional_volatility_policy_id,
                "fit_algorithm_id": factor.fit_algorithm_id,
                "likelihood_algorithm_id": factor.likelihood_algorithm_id,
                "optimizer_policy_id": factor.optimizer_policy_id,
                "diagnostics_policy_id": factor.diagnostics_policy_id,
                "initialization_policy_id": factor.initialization_policy_id,
                "parameter_constraint_policy_id": factor.parameter_constraint_policy_id,
                "fallback_policy_id": factor.fallback_policy_id,
                "symmetric_fallback_enabled": factor.symmetric_fallback_enabled,
                "fallback_used": factor.fallback_used,
                "primary_failure_codes": tuple(row.value for row in factor.primary_failure_codes),
                "presample_variance": factor.presample_variance,
                "initialization_floor": factor.initialization_floor,
                "omega": factor.omega,
                "alpha": factor.alpha,
                "gamma": factor.gamma,
                "beta": factor.beta,
                "persistence": factor.persistence,
                "selected_start_number": factor.selected_start_number,
                "objective_per_observation": factor.objective_per_observation,
                "iteration_count": selected.iteration_count,
                "termination_code": selected.termination_code.value,
                "one_step_forecast_variance": factor.one_step_forecast_variance,
                "conditional_variance_series_id": factor.conditional_variance_series_id,
                "raw_residual_series_id": factor.raw_residual_series_id,
                "normalized_residual_series_id": factor.normalized_residual_series_id,
                "finding_codes": factor.finding_codes,
            }

    columns = {
        row.risk_factor_id: row for row in state.aligned_residual_state.ordered_column_states
    }
    conditional = {row.risk_factor_id: row for row in artifacts.conditional_variance_series}
    raw = {row.risk_factor_id: row for row in artifacts.raw_residual_series}
    normalized = {row.risk_factor_id: row for row in artifacts.normalized_residual_series}
    series_ids: dict[str, tuple[str, str, str]] = {}
    for factor in factor_states:
        factor_id = factor.risk_factor_id
        expected_ids = (
            factor.conditional_variance_series_id,
            factor.raw_residual_series_id,
            factor.normalized_residual_series_id,
        )
        if (
            conditional[factor_id].conditional_variance_series_id,
            raw[factor_id].raw_residual_series_id,
            normalized[factor_id].normalized_residual_series_id,
        ) != expected_ids:
            raise M4ReferenceArtifactError("M4_REFERENCE_FHS_SERIES_ID_MISMATCH")
        series_ids[factor_id] = expected_ids
    normalized_row_ids = tuple(
        row.normalized_residual_row_id for row in artifacts.normalized_residual_rows
    )

    def state_rows() -> Iterator[Mapping[str, object]]:
        for factor in factor_states:
            factor_id = factor.risk_factor_id
            column = columns[factor_id]
            conditional_series = conditional[factor_id]
            raw_series = raw[factor_id]
            normalized_series = normalized[factor_id]
            conditional_series_id, raw_series_id, normalized_series_id = series_ids[factor_id]
            for index, (conditional_point, raw_point, normalized_point) in enumerate(
                zip(
                    conditional_series.ordered_points,
                    raw_series.ordered_points,
                    normalized_series.ordered_points,
                    strict=True,
                )
            ):
                yield {
                    "calculation_id": calculation_id,
                    "attempt_id": attempt_id,
                    "model_id": fitted.descriptor.model_id,
                    "fitted_model_id": fitted.fitted_model_id,
                    "model_semantic_version": fitted.descriptor.model_semantic_version,
                    "risk_factor_id": factor_id,
                    "source_session": conditional_point.source_session,
                    "source_schedule_index": conditional_point.source_schedule_index,
                    "source_return_id": conditional_point.source_return_id,
                    "return_value": conditional_point.return_value,
                    "conditional_variance": conditional_point.conditional_variance,
                    "raw_standardized_residual": raw_point.raw_standardized_residual,
                    "normalization_mean": column.normalization_mean,
                    "normalization_sample_sd": column.normalization_sample_sd,
                    "normalized_residual": normalized_point.normalized_residual,
                    "normalized_residual_row_id": normalized_row_ids[index],
                    "conditional_variance_series_id": conditional_series_id,
                    "raw_residual_series_id": raw_series_id,
                    "normalized_residual_series_id": normalized_series_id,
                }

    return (
        _advanced_table("conditional-volatility-fit", factor_rows()),
        _advanced_table("conditional-volatility-state", state_rows()),
    )


def _student_t_profile_table(
    *,
    fitted: FittedModel,
    calculation_id: str,
    attempt_id: str,
) -> AdvancedTable:
    if type(fitted.fitted_state) is not StudentTFittedState:
        raise M4ReferenceArtifactError("M4_REFERENCE_STUDENT_T_STATE_INVALID")
    state = fitted.fitted_state
    profile = state.objective_profile
    return _advanced_table(
        "student-t-profile",
        (
            {
                "calculation_id": calculation_id,
                "attempt_id": attempt_id,
                "model_id": fitted.descriptor.model_id,
                "fitted_model_id": fitted.fitted_model_id,
                "model_semantic_version": fitted.descriptor.model_semantic_version,
                "profile_point_index": row.profile_point_index,
                "nu": row.nu,
                "objective_per_observation": row.objective_per_observation,
                "point_kinds": tuple(item.value for item in row.point_kinds),
                "likelihood_ratio_cutoff": row.likelihood_ratio_cutoff,
                "inside_likelihood_ratio_interval": (row.inside_likelihood_ratio_interval),
            }
            for row in profile.ordered_profile_points
        ),
    )


def _fit_artifact(
    *,
    fitted: FittedModel,
    calculation_id: str,
    attempt_id: str,
    fhs_artifacts: object = None,
) -> AdvancedFitArtifact:
    if fitted.descriptor.model_family is ModelFamily.FILTERED_HISTORICAL_SIMULATION:
        tables: tuple[AdvancedTable, ...] = _fhs_fit_tables(
            fitted=fitted,
            artifacts=fhs_artifacts,
            calculation_id=calculation_id,
            attempt_id=attempt_id,
        )
    elif fitted.descriptor.model_family is ModelFamily.STUDENT_T:
        tables = (
            _student_t_profile_table(
                fitted=fitted,
                calculation_id=calculation_id,
                attempt_id=attempt_id,
            ),
        )
    else:
        tables = ()
    findings = _fit_finding_codes(fitted)
    descriptor = fitted.descriptor
    document = {
        "attempt_id": attempt_id,
        "calculation_id": calculation_id,
        "code_source_id": descriptor.code_source_id,
        "configuration_schema_version": descriptor.configuration_schema_version,
        "diagnostics_schema_version": descriptor.diagnostics_schema_version,
        "finding_codes": list(findings),
        "fit_algorithm_id": descriptor.fit_algorithm_id,
        "fit_request_identity": _fit_request_identity(fitted),
        "fit_status": "COMPLETED_WITH_WARNINGS" if findings else "COMPLETED",
        "fitted_model_id": fitted.fitted_model_id,
        "fitted_model_identity_schema_version": "1.0",
        "fitted_state": fitted.fitted_state.canonical_payload(),
        "fitted_state_kind": {
            ModelFamily.DELTA_NORMAL: "DELTA_NORMAL",
            ModelFamily.HISTORICAL_SIMULATION: "HISTORICAL_MULTI_HORIZON",
            ModelFamily.FILTERED_HISTORICAL_SIMULATION: "FILTERED_HISTORICAL",
            ModelFamily.STUDENT_T: "STUDENT_T",
        }[descriptor.model_family],
        "model_configuration_id": descriptor.model_configuration_id,
        "model_definition_id": descriptor.model_definition_id,
        "model_family": descriptor.model_family.value,
        "model_id": descriptor.model_id,
        "model_identity_schema_version": descriptor.model_identity_schema_version,
        "model_semantic_version": descriptor.model_semantic_version,
        "numerical_execution_profile_id": (fitted.fit_request.numerical_execution_profile_id),
        "registered_model_slug": descriptor.registered_model_slug,
        "schema_name": "fitted-model",
        "schema_version": "2.0",
        "table_paths": sorted(
            path for table in tables for path in _table_paths(table, fitted=fitted)
        ),
    }
    return AdvancedFitArtifact(document, tables)


def _method_details(method: EvaluationMethod) -> tuple[str, int, str]:
    try:
        return _METHOD_DETAILS[method]
    except KeyError:
        raise M4ReferenceArtifactError("M4_REFERENCE_EVALUATION_METHOD_INVALID") from None


def _evaluation_table_paths(
    tables: Sequence[AdvancedTable],
    *,
    fitted: FittedModel,
    method: EvaluationMethod,
) -> dict[str, tuple[str, ...]]:
    return {
        table.schema_name: _table_paths(
            table,
            fitted=fitted,
            evaluation_method=method.value,
        )
        for table in tables
    }


def _diagnostics_path(fitted: FittedModel, method: EvaluationMethod) -> str:
    descriptor = fitted.descriptor
    return (
        f"models/{descriptor.registered_model_slug}/{descriptor.model_id}/"
        f"evaluations/{method.value}/diagnostics.v2.json"
    )


def _availability(
    paths: Sequence[str] = (),
    *,
    reason: str | None = None,
) -> dict[str, object]:
    ordered = tuple(sorted(paths))
    if bool(ordered) == (reason is not None):
        raise M4ReferenceArtifactError("M4_REFERENCE_CAPABILITY_INVALID")
    return {
        "artifact_paths": list(ordered),
        "diagnostic_reference": None,
        "error_code": None,
        "reason_code": reason,
        "request_reference": None,
        "state": "AVAILABLE" if ordered else "NOT_APPLICABLE",
    }


def _not_applicable_reason(method: EvaluationMethod, capability: str) -> str | None:
    analytical = method in {
        EvaluationMethod.ANALYTICAL,
        EvaluationMethod.ANALYTICAL_DELTA_T,
    }
    deterministic = method in _DETERMINISTIC_METHODS
    if capability == "analytical_formula" and not analytical:
        return "SCENARIO_METHOD_HAS_NO_ANALYTICAL_FORMULA"
    if capability == "conditional_volatility" and method not in {
        EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
        EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
    }:
        return (
            "DIRECT_HISTORICAL_HAS_NO_CONDITIONAL_VARIANCE_PATH"
            if method is EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL
            else "METHOD_HAS_NO_CONDITIONAL_VARIANCE_PATH"
        )
    if capability in {"enumeration_evidence", "scenario_factor_state"} and not deterministic:
        return "METHOD_HAS_NO_EXACT_ENUMERATION"
    if capability == "scenario_pnl" and analytical:
        return "ANALYTICAL_METHOD_HAS_NO_SCENARIOS"
    if capability == "empirical_tail" and analytical:
        return "ANALYTICAL_METHOD_HAS_NO_EMPIRICAL_TAIL"
    if capability == "tail_cluster_evidence" and not deterministic:
        return "METHOD_HAS_NO_HISTORICAL_SOURCE_INTERVAL"
    if capability in {"var_contributions", "es_contributions"} and method is (
        EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION
    ):
        return "NORMAL_MC_VALIDATION_HAS_NO_PROMOTED_CONTRIBUTIONS"
    if capability == "var_contributions" and deterministic:
        return "SCENARIO_VAR_CONTRIBUTIONS_NOT_APPLICABLE"
    if capability == "random_stream":
        if analytical:
            return "ANALYTICAL_METHOD_HAS_NO_RANDOM_STREAM"
        if deterministic:
            return "DETERMINISTIC_ENUMERATION_HAS_NO_RANDOM_STREAM"
    if capability == "monte_carlo_precision":
        if analytical:
            return "ANALYTICAL_METHOD_HAS_NO_MONTE_CARLO_PRECISION"
        if deterministic:
            return "DETERMINISTIC_ENUMERATION_HAS_NO_MONTE_CARLO_PRECISION"
    if capability == "requested_scenario_count" and method is not (
        EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION
    ):
        return (
            "ANALYTICAL_METHOD_HAS_NO_SCENARIOS"
            if analytical
            else "DETERMINISTIC_ENUMERATION_HAS_NO_REQUESTED_SCENARIO_COUNT"
        )
    return None


def _capabilities(
    *,
    fitted: FittedModel,
    method: EvaluationMethod,
    table_paths: Mapping[str, tuple[str, ...]],
    fit_tables: Sequence[AdvancedTable],
    planned_fit_paths: Sequence[str] | None = None,
) -> dict[str, object]:
    diagnostics = _diagnostics_path(fitted, method)
    contribution = table_paths.get("contribution", ())
    factor = table_paths.get("scenario-factor-state", ())
    analytical = method in {
        EvaluationMethod.ANALYTICAL,
        EvaluationMethod.ANALYTICAL_DELTA_T,
    }
    deterministic = method in _DETERMINISTIC_METHODS
    fit_paths = (
        tuple(planned_fit_paths)
        if planned_fit_paths is not None
        else tuple(path for table in fit_tables for path in _table_paths(table, fitted=fitted))
    )
    expected: dict[str, tuple[str, ...]] = {
        "analytical_formula": (diagnostics,) if analytical else (),
        "conditional_volatility": (
            fit_paths
            if method
            in {
                EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
                EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
            }
            else ()
        ),
        "empirical_tail": (
            (
                *table_paths.get("tail-scenario", ()),
                *table_paths.get("tail-scenario-position", ()),
            )
            if not analytical
            else ()
        ),
        "enumeration_evidence": (diagnostics, *factor) if deterministic else (),
        "es_contributions": (
            contribution if method is not EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION else ()
        ),
        "monte_carlo_precision": (
            (*table_paths.get("risk-summary", ()), diagnostics)
            if method is EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION
            else ()
        ),
        "random_stream": (
            (diagnostics,) if method is EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION else ()
        ),
        "requested_scenario_count": (
            (diagnostics,) if method is EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION else ()
        ),
        "risk_summary": table_paths.get("risk-summary", ()),
        "scenario_factor_state": factor if deterministic else (),
        "scenario_pnl": table_paths.get("scenario-pnl", ()) if not analytical else (),
        "tail_cluster_evidence": (table_paths.get("tail-cluster", ()) if deterministic else ()),
        "var_contributions": contribution if analytical else (),
    }
    output: dict[str, object] = {}
    for name, paths in expected.items():
        output[name] = (
            _availability(paths)
            if paths
            else _availability(reason=_not_applicable_reason(method, name))
        )
    return output


def _evaluation_status(outcome: ModelEvaluationOutcome) -> str:
    if outcome.status is EvaluationOutcomeStatus.EVALUATION_COMPLETED:
        return "COMPLETED"
    if outcome.status is EvaluationOutcomeStatus.EVALUATION_COMPLETED_WITH_WARNINGS:
        return "COMPLETED_WITH_WARNINGS"
    raise M4ReferenceArtifactError("M4_REFERENCE_EVALUATION_FAILED")


def _finding_codes(outcome: ModelEvaluationOutcome) -> tuple[str, ...]:
    return tuple(sorted({str(row.finding_code) for row in outcome.findings}))


def _model_result_document(
    *,
    fitted: FittedModel,
    method: EvaluationMethod,
    horizon: Horizon,
    calculation_id: str,
    attempt_id: str,
    status: str,
    requested_scenario_count: int | None,
    observed_scenario_count: int | None,
    capabilities: Mapping[str, object],
) -> dict[str, object]:
    _, horizon_sessions, evaluation_algorithm = _method_details(method)
    descriptor = fitted.descriptor
    return {
        "attempt_id": attempt_id,
        "calculation_id": calculation_id,
        "capabilities": capabilities,
        "evaluation_method": method.value,
        "fitted_model_id": fitted.fitted_model_id,
        "horizon": horizon.value,
        "model_family": descriptor.model_family.value,
        "model_id": descriptor.model_id,
        "model_result_status": status,
        "observed_scenario_count": observed_scenario_count,
        "registered_model_slug": descriptor.registered_model_slug,
        "requested_scenario_count": requested_scenario_count,
        "schema_name": "model-result",
        "schema_version": "2.0",
        "validation_only": method is EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
        "model_semantic_version": descriptor.model_semantic_version,
        "horizon_sessions": horizon_sessions,
        "fit_algorithm_id": descriptor.fit_algorithm_id,
        "evaluation_algorithm_id": evaluation_algorithm,
    }


def _diagnostics_document(
    *,
    fitted: FittedModel,
    method: EvaluationMethod,
    horizon: Horizon,
    calculation_id: str,
    attempt_id: str,
    portfolio_snapshot_id: str,
    market_snapshot_id: str | None,
    valuation_origin_id: str | None,
    payload: Mapping[str, object],
) -> dict[str, object]:
    diagnostics_kind, horizon_sessions, evaluation_algorithm = _method_details(method)
    descriptor = fitted.descriptor
    return {
        "attempt_id": attempt_id,
        "calculation_id": calculation_id,
        "code_source_id": descriptor.code_source_id,
        "diagnostics_kind": diagnostics_kind,
        "evaluation_algorithm_id": evaluation_algorithm,
        "evaluation_method": method.value,
        "fit_algorithm_id": descriptor.fit_algorithm_id,
        "fitted_model_id": fitted.fitted_model_id,
        "horizon": horizon.value,
        "horizon_sessions": horizon_sessions,
        "market_snapshot_id": market_snapshot_id,
        "model_family": descriptor.model_family.value,
        "model_id": descriptor.model_id,
        "model_semantic_version": descriptor.model_semantic_version,
        "numerical_execution_profile_id": (fitted.fit_request.numerical_execution_profile_id),
        "payload": payload,
        "portfolio_snapshot_id": portfolio_snapshot_id,
        "registered_model_slug": descriptor.registered_model_slug,
        "return_snapshot_id": fitted.fit_request.return_snapshot_id,
        "schema_name": "diagnostics",
        "schema_version": "2.0",
        "valuation_origin_id": valuation_origin_id,
    }


def _risk_summary_common(
    *,
    fitted: FittedModel,
    method: EvaluationMethod,
    horizon: Horizon,
    calculation_id: str,
    attempt_id: str,
    confidence: float,
    current_value: float,
    gross_exposure: float,
    net_exposure: float,
    status: str,
    requested_scenario_count: int | None,
    observed_scenario_count: int | None,
    portfolio_snapshot_id: str,
    market_snapshot_id: str | None,
    valuation_origin_id: str | None,
    scenario_set_id: str | None,
    valued_scenario_set_id: str | None,
) -> dict[str, object]:
    _, horizon_sessions, evaluation_algorithm = _method_details(method)
    analytical = method in {EvaluationMethod.ANALYTICAL, EvaluationMethod.ANALYTICAL_DELTA_T}
    total_scenario_count = (
        None
        if analytical
        else (
            requested_scenario_count
            if method is EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION
            else observed_scenario_count
        )
    )
    return {
        "calculation_id": calculation_id,
        "attempt_id": attempt_id,
        "model_id": fitted.descriptor.model_id,
        "evaluation_method": method.value,
        "confidence_level": confidence,
        "horizon": horizon.value,
        "current_portfolio_value": current_value,
        "gross_market_exposure": gross_exposure,
        "net_market_exposure": net_exposure,
        "currency": "USD",
        "amount_unit": "USD_ABSOLUTE",
        "analytical": analytical,
        "validation_only": method is EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
        "requested_scenario_count": requested_scenario_count,
        "observed_scenario_count": observed_scenario_count,
        "total_scenario_count": total_scenario_count,
        "model_result_status": status,
        "fitted_model_id": fitted.fitted_model_id,
        "return_snapshot_id": fitted.fit_request.return_snapshot_id,
        "portfolio_snapshot_id": portfolio_snapshot_id,
        "market_snapshot_id": market_snapshot_id,
        "valuation_origin_id": valuation_origin_id,
        "scenario_set_id": scenario_set_id,
        "valued_scenario_set_id": valued_scenario_set_id,
        "model_semantic_version": fitted.descriptor.model_semantic_version,
        "horizon_sessions": horizon_sessions,
        "fit_algorithm_id": fitted.descriptor.fit_algorithm_id,
        "evaluation_algorithm_id": evaluation_algorithm,
    }


def _analytical_evaluation_artifact(
    *,
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
    outcome: ModelEvaluationOutcome,
    attempt_id: str,
    fit_tables: Sequence[AdvancedTable],
) -> AdvancedEvaluationArtifact:
    if type(outcome.output) is not AnalyticalRiskOutput:
        raise M4ReferenceArtifactError("M4_REFERENCE_ANALYTICAL_OUTPUT_INVALID")
    output = outcome.output
    method = output.evaluation_method
    if method not in {EvaluationMethod.ANALYTICAL, EvaluationMethod.ANALYTICAL_DELTA_T}:
        raise M4ReferenceArtifactError("M4_REFERENCE_ANALYTICAL_METHOD_INVALID")
    risk = cast(dict[str, Any], output.analytical_payload.canonical_payload())
    measures = cast(list[dict[str, Any]], risk["measures"])
    by_key = {
        (cast(str, row["measure_type"]), cast(float, row["confidence"])): row for row in measures
    }
    diagnostic_source = cast(dict[str, Any], outcome.diagnostics.payload.canonical_payload())
    evaluation_diagnostics = dict(cast(dict[str, Any], diagnostic_source["evaluation_diagnostics"]))
    for name in (
        "empirical_tail_availability",
        "random_stream_availability",
        "scenario_availability",
    ):
        evaluation_diagnostics.pop(name, None)
    findings = set(_finding_codes(outcome))
    findings.update(cast(list[str], evaluation_diagnostics.get("diagnostic_codes", [])))
    findings.update(cast(list[str], diagnostic_source.get("finding_codes", [])))
    status = "COMPLETED_WITH_WARNINGS" if findings else _evaluation_status(outcome)
    exposure = fixture.analytical_exposure
    current_value = cast(float, risk["current_value"])
    gross_exposure = cast(float, risk["gross_market_exposure"])
    net_exposure = math.fsum(exposure.signed_dollar_exposures)

    summary_rows: list[Mapping[str, object]] = []
    for confidence in (0.95, 0.975, 0.99):
        var = by_key[("VAR", confidence)]
        es = by_key.get(("ES", confidence))
        row = _risk_summary_common(
            fitted=fitted,
            method=method,
            horizon=Horizon.ONE_US_SESSION,
            calculation_id=fixture.calculation_id,
            attempt_id=attempt_id,
            confidence=confidence,
            current_value=current_value,
            gross_exposure=gross_exposure,
            net_exposure=net_exposure,
            status=status,
            requested_scenario_count=None,
            observed_scenario_count=None,
            portfolio_snapshot_id=exposure.portfolio_snapshot_id,
            market_snapshot_id=None,
            valuation_origin_id=None,
            scenario_set_id=None,
            valued_scenario_set_id=None,
        )
        row.update(
            {
                "var_available": True,
                "var_algorithm_id": var["formula_id"],
                "raw_var": var["raw_value"],
                "public_var": var["public_value"],
                "es_available": es is not None,
                "es_algorithm_id": None if es is None else es["formula_id"],
                "raw_es": None if es is None else es["raw_value"],
                "public_es": None if es is None else es["public_value"],
                "var_contribution_availability": "AVAILABLE",
                "es_contribution_availability": (
                    "AVAILABLE" if es is not None else "NOT_APPLICABLE"
                ),
                "tail_availability": "NOT_APPLICABLE",
            }
        )
        summary_rows.append(row)

    contribution_rows: list[Mapping[str, object]] = []
    algorithm = cast(str, risk["contribution_algorithm_id"])
    _, sessions, evaluation_algorithm = _method_details(method)
    for measure in measures:
        common = {
            "calculation_id": fixture.calculation_id,
            "attempt_id": attempt_id,
            "model_id": fitted.descriptor.model_id,
            "evaluation_method": method.value,
            "confidence_level": measure["confidence"],
            "risk_measure": measure["measure_type"],
            "contribution_method": "ANALYTICAL_EULER",
            "contribution_algorithm_id": algorithm,
            "raw_portfolio_risk": measure["raw_value"],
            "reconciliation_tolerance": measure["reconciliation_tolerance"],
            "currency": "USD",
            "amount_unit": "USD_ABSOLUTE",
            "fitted_model_id": fitted.fitted_model_id,
            "portfolio_snapshot_id": exposure.portfolio_snapshot_id,
            "valuation_origin_id": None,
            "model_semantic_version": fitted.descriptor.model_semantic_version,
            "horizon": Horizon.ONE_US_SESSION.value,
            "horizon_sessions": sessions,
            "fit_algorithm_id": fitted.descriptor.fit_algorithm_id,
            "evaluation_algorithm_id": evaluation_algorithm,
        }
        for position in cast(list[dict[str, Any]], measure["position_contributions"]):
            contribution_rows.append(
                {
                    **common,
                    "aggregation_dimension": "POSITION",
                    "member_id": position["risk_factor_id"],
                    "group_id": position["group_id"],
                    "signed_loss_contribution": position["contribution"],
                }
            )
        contribution_rows.append(
            {
                **common,
                "aggregation_dimension": "CASH",
                "member_id": "USD_CASH",
                "group_id": "CASH",
                "signed_loss_contribution": measure["cash_contribution"],
            }
        )
        for group in cast(list[dict[str, Any]], measure["group_contributions"]):
            contribution_rows.append(
                {
                    **common,
                    "aggregation_dimension": "SECTOR",
                    "member_id": group["group_id"],
                    "group_id": group["group_id"],
                    "signed_loss_contribution": group["contribution"],
                }
            )
    tables = (
        _advanced_table_sorted("risk-summary", summary_rows),
        _advanced_table_sorted("contribution", contribution_rows),
    )
    paths = _evaluation_table_paths(tables, fitted=fitted, method=method)
    capabilities = _capabilities(
        fitted=fitted,
        method=method,
        table_paths=paths,
        fit_tables=fit_tables,
    )
    diagnostic_payload: dict[str, object]
    if method is EvaluationMethod.ANALYTICAL:
        diagnostic_payload = {
            "covariance_lineage": diagnostic_source["covariance_lineage"],
            "evaluation_diagnostics": evaluation_diagnostics,
            "exposure_lineage": diagnostic_source["exposure_lineage"],
            "finding_codes": sorted(findings),
            "table_paths": sorted(path for group in paths.values() for path in group),
        }
    else:
        diagnostic_payload = {
            name: diagnostic_source[name]
            for name in (
                "covariance_lineage",
                "covariance_to_scale_factor",
                "degrees_of_freedom",
                "exposure_lineage",
                "objective_profile_id",
                "profile_likelihood_evidence",
                "scale_matrix_health",
            )
        }
        diagnostic_payload.update(
            {
                "evaluation_diagnostics": evaluation_diagnostics,
                "finding_codes": sorted(findings),
                "table_paths": sorted(path for group in paths.values() for path in group),
            }
        )
    model_result = _model_result_document(
        fitted=fitted,
        method=method,
        horizon=Horizon.ONE_US_SESSION,
        calculation_id=fixture.calculation_id,
        attempt_id=attempt_id,
        status=status,
        requested_scenario_count=None,
        observed_scenario_count=None,
        capabilities=capabilities,
    )
    diagnostics = _diagnostics_document(
        fitted=fitted,
        method=method,
        horizon=Horizon.ONE_US_SESSION,
        calculation_id=fixture.calculation_id,
        attempt_id=attempt_id,
        portfolio_snapshot_id=exposure.portfolio_snapshot_id,
        market_snapshot_id=None,
        valuation_origin_id=None,
        payload=diagnostic_payload,
    )
    return AdvancedEvaluationArtifact(model_result, diagnostics, tables)


def _precision_columns(
    prefix: str,
    precision: ReplicatedPrecisionResult,
) -> dict[str, object]:
    tolerance = precision.tolerance
    interval = precision.confidence_interval
    return {
        f"{prefix}_replication_mean": precision.replication_mean,
        f"{prefix}_estimated_standard_error": precision.full_sample_standard_error,
        f"{prefix}_interval_half_width": precision.interval_half_width,
        f"{prefix}_precision_tolerance": (None if tolerance is None else tolerance.final_tolerance),
        f"{prefix}_precision_status": precision.precision_status.value,
        f"{prefix}_precision_algorithm_id": precision.algorithm_id,
        f"{prefix}_replication_count": precision.replication_count,
        f"{prefix}_replication_scenario_counts": precision.replication_scenario_counts,
        f"{prefix}_expected_tail_counts": precision.expected_tail_counts,
        f"{prefix}_maximum_requested_confidence": precision.maximum_requested_confidence,
        f"{prefix}_minimum_required_expected_tail_count": (
            precision.minimum_required_expected_tail_count
        ),
        f"{prefix}_pooled_estimate": precision.pooled_estimate,
        f"{prefix}_replication_estimates": precision.replication_estimates,
        f"{prefix}_sample_standard_deviation": precision.sample_standard_deviation,
        f"{prefix}_student_t_critical": precision.student_t_critical,
        f"{prefix}_student_t_critical_policy_id": (precision.student_t_critical_policy_id),
        f"{prefix}_interval_lower": None if interval is None else interval[0],
        f"{prefix}_interval_upper": None if interval is None else interval[1],
        f"{prefix}_pooled_minus_replication_mean": (precision.pooled_minus_replication_mean),
        f"{prefix}_absolute_pooled_mean_difference": (precision.absolute_pooled_mean_difference),
        f"{prefix}_relative_standard_error": precision.relative_standard_error,
        f"{prefix}_relative_standard_error_denominator": (
            precision.relative_standard_error_denominator
        ),
        f"{prefix}_tolerance_pooled_relative_component": (
            None if tolerance is None else tolerance.pooled_relative_component
        ),
        f"{prefix}_tolerance_gross_exposure_component": (
            None if tolerance is None else tolerance.gross_exposure_component
        ),
        f"{prefix}_tolerance_one_usd_floor_component": (
            None if tolerance is None else tolerance.one_usd_floor_component
        ),
        f"{prefix}_nonfinite_fields": precision.nonfinite_fields,
    }


def _weighted_var_columns(result: WeightedVaRResult) -> dict[str, object]:
    return {
        "var_available": True,
        "var_algorithm_id": result.algorithm_id,
        "raw_var": result.raw_var,
        "public_var": result.public_var,
        "var_boundary_loss": result.boundary.loss,
        "var_boundary_group_weight": result.boundary.group_weight,
        "var_cumulative_mass_before": result.boundary.cumulative_mass_before,
        "var_cumulative_mass_after": result.boundary.cumulative_mass_after,
        "weight_normalization_id": result.weight_normalization.algorithm_id,
        "original_weight_total": result.weight_normalization.original_total,
        "weight_normalization_factor": (result.weight_normalization.normalization_factor),
    }


def _weighted_es_columns(result: WeightedExpectedShortfallResult | None) -> dict[str, object]:
    if result is None:
        return {
            "es_available": False,
            "es_algorithm_id": None,
            "raw_es": None,
            "public_es": None,
            "es_consumed_tail_mass": None,
            "es_effective_tail_count": None,
            "es_boundary_loss": None,
            "es_boundary_consumed_fraction": None,
        }
    return {
        "es_available": True,
        "es_algorithm_id": result.algorithm_id,
        "raw_es": result.raw_es,
        "public_es": result.public_es,
        "es_consumed_tail_mass": result.consumed_tail_mass,
        "es_effective_tail_count": result.effective_full_equivalent_tail_count,
        "es_boundary_loss": result.boundary.loss,
        "es_boundary_consumed_fraction": result.boundary.consumed_fraction,
    }


def _tail_set_id(confidence: float) -> str:
    try:
        return {0.975: "tail-set-es-09750", 0.99: "tail-set-es-09900"}[confidence]
    except KeyError:
        raise M4ReferenceArtifactError("M4_REFERENCE_TAIL_CONFIDENCE_INVALID") from None


def _normal_tail_market_scenarios(
    *,
    evaluation: object,
    selected_ids: frozenset[str],
) -> dict[str, NormalMCMarketScenario]:
    from equity_risk_engine.testing.m4_all_model_reference import (
        M4ReferenceNormalMCEvaluation,
    )

    if type(evaluation) is not M4ReferenceNormalMCEvaluation:
        raise M4ReferenceArtifactError("M4_REFERENCE_NORMAL_MC_EVALUATION_INVALID")
    scenarios: dict[str, NormalMCMarketScenario] = {}
    for batch in iter_normal_mc_market_scenario_batches(stream=evaluation.market_stream):
        for scenario in batch.scenarios:
            if scenario.scenario_id not in selected_ids:
                continue
            if scenario.scenario_id in scenarios:
                raise M4ReferenceArtifactError("M4_REFERENCE_NORMAL_MC_TAIL_SCENARIO_DUPLICATE")
            scenarios[scenario.scenario_id] = scenario
    if set(scenarios) != set(selected_ids):
        raise M4ReferenceArtifactError("M4_REFERENCE_NORMAL_MC_TAIL_SCENARIO_MISSING")
    return scenarios


def _normal_tail_position_rows(
    *,
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
    attempt_id: str,
    valued: NormalMCCompactValuedScenarioSet,
    compact_by_id: Mapping[str, tuple[int, NormalMCCompactValuedScenario]],
    market_by_id: Mapping[str, NormalMCMarketScenario],
    allocations: Mapping[tuple[float, str], TailMassAllocation],
) -> Iterator[Mapping[str, object]]:
    """Revalue one selected draw at a time and emit the tail-position primary key."""

    method = EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION
    horizon = Horizon.ONE_US_SESSION
    group_by_id = dict(
        zip(
            fixture.analytical_exposure.ordered_risk_factor_ids,
            fixture.analytical_exposure.ordered_group_ids,
            strict=True,
        )
    )
    for confidence, scenario_id in sorted(allocations):
        allocation = allocations[(confidence, scenario_id)]
        enumeration_index, expected = compact_by_id[scenario_id]
        scenario = market_by_id[scenario_id]
        vector = RetailScenarioVector(
            scenario_id=scenario.scenario_id,
            horizon_sessions=1,
            ordered_security_ids=valued.ordered_risk_factor_ids,
            cumulative_log_returns=scenario.ordered_log_returns,
        )
        valuation = value_retail_scenario(fixture.valuation_origin, vector)
        if (
            expected.scenario_vector_id != vector.scenario_vector_id
            or expected.scenario_valuation_id != valuation.scenario_valuation_id
            or expected.initial_value != valuation.initial_value
            or expected.scenario_value != valuation.scenario_value
            or expected.signed_portfolio_pnl != valuation.scenario_pnl
            or expected.portfolio_loss != valuation.scenario_loss
            or tuple(row.security_id for row in valuation.holdings)
            != valued.ordered_risk_factor_ids
        ):
            raise M4ReferenceArtifactError("M4_REFERENCE_NORMAL_MC_TAIL_REVALUATION_MISMATCH")
        common = {
            "calculation_id": fixture.calculation_id,
            "attempt_id": attempt_id,
            "model_id": fitted.descriptor.model_id,
            "evaluation_method": method.value,
            "confidence_level": confidence,
            "tail_set_id": _tail_set_id(confidence),
            "scenario_id": scenario_id,
            "source_date": None,
            "original_scenario_weight": expected.pooled_weight,
            "es_consumed_weight": allocation.consumed_weight,
            "es_consumed_fraction": allocation.consumed_fraction,
            "scenario_set_id": valued.market_scenario_set_id,
            "valued_scenario_set_id": valued.valued_scenario_set_id,
            "scenario_valuation_id": expected.scenario_valuation_id,
            "fitted_model_id": fitted.fitted_model_id,
            "model_semantic_version": fitted.descriptor.model_semantic_version,
            "horizon": horizon.value,
            "horizon_sessions": 1,
            "fit_algorithm_id": fitted.descriptor.fit_algorithm_id,
            "evaluation_algorithm_id": _method_details(method)[2],
            "scenario_origin_kind": _ORIGIN_KINDS[method],
            "enumeration_index": enumeration_index,
            "source_start_session": None,
            "source_end_session": None,
            "source_start_schedule_index": None,
            "source_end_schedule_index": None,
            "source_tail_cluster_id": None,
        }
        yield {
            **common,
            "component_type": "CASH",
            "component_id": "USD_CASH",
            "group_id": "CASH",
            "signed_pnl": 0.0,
            "loss": 0.0,
        }
        for holding in valuation.holdings:
            yield {
                **common,
                "component_type": "POSITION",
                "component_id": holding.security_id,
                "group_id": group_by_id[holding.security_id],
                "signed_pnl": holding.scenario_pnl,
                "loss": -holding.scenario_pnl,
            }


def _normal_mc_evaluation_artifact(
    *,
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
    evaluation: object,
    attempt_id: str,
    fit_tables: Sequence[AdvancedTable],
) -> AdvancedEvaluationArtifact:
    from equity_risk_engine.testing.m4_all_model_reference import (
        M4ReferenceNormalMCEvaluation,
    )

    if (
        type(evaluation) is not M4ReferenceNormalMCEvaluation
        or type(evaluation.valued) is not NormalMCCompactValuedScenarioSet
    ):
        raise M4ReferenceArtifactError("M4_REFERENCE_NORMAL_MC_EVALUATION_INVALID")
    method = EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION
    horizon = Horizon.ONE_US_SESSION
    valued = evaluation.valued
    risk = evaluation.risk
    total = len(valued.scenarios)
    if total != evaluation.stream_plan.total_scenario_count:
        raise M4ReferenceArtifactError("M4_REFERENCE_NORMAL_MC_COUNT_MISMATCH")
    status = risk.outcome_status.value
    statistics = {(row.statistic_kind.value, row.confidence_level): row for row in risk.statistics}
    current_value = float(fixture.valuation_origin.current_value)
    market_snapshot_id = fixture.valuation_origin.market_snapshot_id
    portfolio_snapshot_id = fixture.valuation_origin.portfolio_snapshot.portfolio_snapshot_id
    summary_rows: list[Mapping[str, object]] = []
    for confidence in (0.95, 0.975, 0.99):
        var_stat = statistics[("VAR", confidence)]
        es_stat = statistics.get(("ES", confidence))
        if type(var_stat.pooled_tail) is not WeightedVaRResult or (
            es_stat is not None and type(es_stat.pooled_tail) is not WeightedExpectedShortfallResult
        ):
            raise M4ReferenceArtifactError("M4_REFERENCE_NORMAL_MC_TAIL_INVALID")
        row = _risk_summary_common(
            fitted=fitted,
            method=method,
            horizon=horizon,
            calculation_id=fixture.calculation_id,
            attempt_id=attempt_id,
            confidence=confidence,
            current_value=current_value,
            gross_exposure=risk.gross_market_exposure,
            net_exposure=current_value,
            status=status,
            requested_scenario_count=total,
            observed_scenario_count=total,
            portfolio_snapshot_id=portfolio_snapshot_id,
            market_snapshot_id=market_snapshot_id,
            valuation_origin_id=valued.valuation_origin_id,
            scenario_set_id=valued.market_scenario_set_id,
            valued_scenario_set_id=valued.valued_scenario_set_id,
        )
        row.update(_weighted_var_columns(var_stat.pooled_tail))
        row.update(
            _weighted_es_columns(
                None
                if es_stat is None
                else cast(WeightedExpectedShortfallResult, es_stat.pooled_tail)
            )
        )
        row.update(_precision_columns("var", var_stat.precision))
        if es_stat is not None:
            row.update(_precision_columns("es", es_stat.precision))
        row.update(
            {
                "var_contribution_availability": "NOT_APPLICABLE",
                "es_contribution_availability": "NOT_APPLICABLE",
                "tail_availability": "AVAILABLE",
            }
        )
        summary_rows.append(row)

    scenario_rows = (
        {
            "calculation_id": fixture.calculation_id,
            "attempt_id": attempt_id,
            "model_id": fitted.descriptor.model_id,
            "evaluation_method": method.value,
            "scenario_id": scenario.scenario_id,
            "source_date": None,
            "scenario_weight": scenario.pooled_weight,
            "current_portfolio_value": scenario.initial_value,
            "scenario_portfolio_value": scenario.scenario_value,
            "signed_portfolio_pnl": scenario.signed_portfolio_pnl,
            "loss": scenario.portfolio_loss,
            "currency": "USD",
            "amount_unit": "USD_ABSOLUTE",
            "fitted_model_id": fitted.fitted_model_id,
            "portfolio_snapshot_id": portfolio_snapshot_id,
            "market_snapshot_id": market_snapshot_id,
            "valuation_origin_id": valued.valuation_origin_id,
            "scenario_set_id": valued.market_scenario_set_id,
            "valued_scenario_set_id": valued.valued_scenario_set_id,
            "scenario_vector_id": scenario.scenario_vector_id,
            "scenario_valuation_id": scenario.scenario_valuation_id,
            "model_semantic_version": fitted.descriptor.model_semantic_version,
            "horizon": horizon.value,
            "horizon_sessions": 1,
            "fit_algorithm_id": fitted.descriptor.fit_algorithm_id,
            "evaluation_algorithm_id": _method_details(method)[2],
            "scenario_origin_kind": _ORIGIN_KINDS[method],
            "enumeration_index": enumeration_index,
            "source_start_session": None,
            "source_end_session": None,
            "source_start_schedule_index": None,
            "source_end_schedule_index": None,
        }
        for enumeration_index, scenario in enumerate(valued.scenarios)
    )

    es_statistics = tuple(statistics[("ES", confidence)] for confidence in (0.975, 0.99))
    ranked_allocations: list[tuple[float, int, TailMassAllocation]] = []
    allocation_by_key: dict[tuple[float, str], TailMassAllocation] = {}
    selected_ids: set[str] = set()
    for statistic in es_statistics:
        tail = cast(WeightedExpectedShortfallResult, statistic.pooled_tail)
        ordered = sorted(
            tail.tail_allocations,
            key=lambda row: (-row.loss, row.scenario_id),
        )
        for rank, allocation in enumerate(ordered, start=1):
            ranked_allocations.append((tail.confidence_level, rank, allocation))
            key = (tail.confidence_level, allocation.scenario_id)
            if key in allocation_by_key:
                raise M4ReferenceArtifactError("M4_REFERENCE_NORMAL_MC_TAIL_DUPLICATE")
            allocation_by_key[key] = allocation
            selected_ids.add(allocation.scenario_id)
    market_by_id = _normal_tail_market_scenarios(
        evaluation=evaluation,
        selected_ids=frozenset(selected_ids),
    )
    compact_by_id = {row.scenario_id: (index, row) for index, row in enumerate(valued.scenarios)}
    if len(compact_by_id) != len(valued.scenarios):
        raise M4ReferenceArtifactError("M4_REFERENCE_NORMAL_MC_SCENARIO_DUPLICATE")
    tail_rows: list[Mapping[str, object]] = []
    for confidence, rank, allocation in ranked_allocations:
        enumeration_index, scenario = compact_by_id[allocation.scenario_id]
        tail_set = _tail_set_id(confidence)
        common = {
            "calculation_id": fixture.calculation_id,
            "attempt_id": attempt_id,
            "model_id": fitted.descriptor.model_id,
            "evaluation_method": method.value,
            "confidence_level": confidence,
            "tail_set_id": tail_set,
            "scenario_id": scenario.scenario_id,
            "source_date": None,
            "original_scenario_weight": scenario.pooled_weight,
            "es_consumed_weight": allocation.consumed_weight,
            "es_consumed_fraction": allocation.consumed_fraction,
            "scenario_set_id": valued.market_scenario_set_id,
            "valued_scenario_set_id": valued.valued_scenario_set_id,
            "scenario_valuation_id": scenario.scenario_valuation_id,
            "fitted_model_id": fitted.fitted_model_id,
            "model_semantic_version": fitted.descriptor.model_semantic_version,
            "horizon": horizon.value,
            "horizon_sessions": 1,
            "fit_algorithm_id": fitted.descriptor.fit_algorithm_id,
            "evaluation_algorithm_id": _method_details(method)[2],
            "scenario_origin_kind": _ORIGIN_KINDS[method],
            "enumeration_index": enumeration_index,
            "source_start_session": None,
            "source_end_session": None,
            "source_start_schedule_index": None,
            "source_end_schedule_index": None,
            "source_tail_cluster_id": None,
        }
        tail_rows.append(
            {
                **common,
                "tail_rank": rank,
                "loss": scenario.portfolio_loss,
                "signed_portfolio_pnl": scenario.signed_portfolio_pnl,
                "selection_reason": (
                    "PROPORTIONAL_BOUNDARY_MASS"
                    if allocation.consumed_fraction < 1.0
                    else "FULL_TAIL_MASS"
                ),
                "scenario_vector_id": scenario.scenario_vector_id,
            }
        )
    tables = (
        _advanced_table_sorted("risk-summary", summary_rows),
        _advanced_table("scenario-pnl", scenario_rows),
        _advanced_table_sorted("tail-scenario", tail_rows),
        _advanced_table(
            "tail-scenario-position",
            _normal_tail_position_rows(
                fixture=fixture,
                fitted=fitted,
                attempt_id=attempt_id,
                valued=valued,
                compact_by_id=compact_by_id,
                market_by_id=market_by_id,
                allocations=allocation_by_key,
            ),
        ),
    )
    paths = _evaluation_table_paths(tables, fitted=fitted, method=method)
    capabilities = _capabilities(
        fitted=fitted,
        method=method,
        table_paths=paths,
        fit_tables=fit_tables,
    )
    findings = tuple(sorted(row.value for row in risk.warning_statuses))
    diagnostic_payload = {
        "gross_market_exposure": risk.gross_market_exposure,
        "precision_evidence": [row.precision.canonical_payload() for row in risk.statistics],
        "scenario_profile": risk.scenario_profile.value,
        "scenario_set_id": valued.market_scenario_set_id,
        "stream_evidence": [row.canonical_payload() for row in valued.replication_evidence],
        "stream_plan_canonical_json": canonical_json(evaluation.stream_plan.canonical_payload()),
        "stream_plan_id": evaluation.stream_plan.stream_plan_id,
        "total_scenario_count": total,
        "valued_scenario_set_id": valued.valued_scenario_set_id,
        "weight_evidence": risk.weight_evidence.canonical_payload(),
        "finding_codes": list(findings),
        "table_paths": sorted(path for group in paths.values() for path in group),
    }
    model_result = _model_result_document(
        fitted=fitted,
        method=method,
        horizon=horizon,
        calculation_id=fixture.calculation_id,
        attempt_id=attempt_id,
        status=status,
        requested_scenario_count=total,
        observed_scenario_count=total,
        capabilities=capabilities,
    )
    diagnostics = _diagnostics_document(
        fitted=fitted,
        method=method,
        horizon=horizon,
        calculation_id=fixture.calculation_id,
        attempt_id=attempt_id,
        portfolio_snapshot_id=portfolio_snapshot_id,
        market_snapshot_id=market_snapshot_id,
        valuation_origin_id=valued.valuation_origin_id,
        payload=diagnostic_payload,
    )
    return AdvancedEvaluationArtifact(model_result, diagnostics, tables)


def _deterministic_parts(
    evaluation: object,
) -> tuple[
    HistoricalV2ScenarioSet | FhsOneSessionScenarioSet | FhsTenSessionScenarioSet,
    HistoricalV2ValuedScenarioSet | FhsValuedScenarioSet,
    HistoricalV2RiskResult | FhsOneSessionRiskResult | FhsTenSessionRiskResult,
]:
    from equity_risk_engine.testing.m4_all_model_reference import (
        M4ReferenceFhsOneSessionEvaluation,
        M4ReferenceFhsTenSessionEvaluation,
        M4ReferenceHistoricalEvaluation,
    )

    if type(evaluation) is M4ReferenceHistoricalEvaluation:
        return evaluation.market, evaluation.valued, evaluation.risk
    if type(evaluation) is M4ReferenceFhsOneSessionEvaluation:
        return evaluation.market, evaluation.valued, evaluation.risk
    if type(evaluation) is M4ReferenceFhsTenSessionEvaluation:
        return evaluation.market, evaluation.valued, evaluation.risk
    raise M4ReferenceArtifactError("M4_REFERENCE_DETERMINISTIC_EVALUATION_INVALID")


def _source_tail_columns(
    prefix: str,
    evidence: SourceTailEvidence | None,
) -> dict[str, object]:
    return {
        f"{prefix}_effective_tail_count": (
            None if evidence is None else evidence.effective_full_equivalent_tail_count
        ),
        f"{prefix}_distinct_source_cluster_count": (
            None if evidence is None else evidence.distinct_cluster_count
        ),
        f"{prefix}_source_concentration": (
            None if evidence is None else evidence.source_concentration
        ),
    }


def _deterministic_summary_rows(
    *,
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
    risk: HistoricalV2RiskResult | FhsOneSessionRiskResult | FhsTenSessionRiskResult,
    attempt_id: str,
    status: str,
) -> Iterator[Mapping[str, object]]:
    method = risk.evaluation_method
    horizon = risk.horizon
    var_by_confidence = {row.result.confidence_level: row for row in risk.var_measures}
    es_by_confidence = {row.result.confidence_level: row for row in risk.es_measures}
    confidences = (0.95, 0.975, 0.99) if horizon is Horizon.ONE_US_SESSION else (0.975, 0.99)
    for confidence in confidences:
        var_measure = var_by_confidence[confidence]
        es_measure = es_by_confidence.get(confidence)
        row = _risk_summary_common(
            fitted=fitted,
            method=method,
            horizon=horizon,
            calculation_id=fixture.calculation_id,
            attempt_id=attempt_id,
            confidence=confidence,
            current_value=risk.current_portfolio_value,
            gross_exposure=risk.gross_market_exposure,
            net_exposure=risk.current_portfolio_value,
            status=status,
            requested_scenario_count=None,
            observed_scenario_count=risk.observed_scenario_count,
            portfolio_snapshot_id=risk.portfolio_snapshot_id,
            market_snapshot_id=risk.market_snapshot_id,
            valuation_origin_id=risk.valuation_origin_id,
            scenario_set_id=risk.market_scenario_set_id,
            valued_scenario_set_id=risk.valued_scenario_set_id,
        )
        row.update(_weighted_var_columns(var_measure.result))
        row.update(_weighted_es_columns(None if es_measure is None else es_measure.result))
        row.update(_source_tail_columns("var", var_measure.source_tail))
        row.update(
            _source_tail_columns("es", None if es_measure is None else es_measure.source_tail)
        )
        row.update(
            {
                "var_contribution_availability": "NOT_APPLICABLE",
                "es_contribution_availability": (
                    "AVAILABLE" if es_measure is not None else "NOT_APPLICABLE"
                ),
                "tail_availability": "AVAILABLE",
                "enumeration_policy_id": _method_details(method)[2],
                "source_start_session": fitted.fit_request.selected_return_dates[0],
                "source_end_session": fitted.fit_request.selected_return_dates[-1],
                "source_scenario_count": risk.observed_scenario_count,
            }
        )
        yield row


def _deterministic_scenario_rows(
    *,
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
    valued: HistoricalV2ValuedScenarioSet | FhsValuedScenarioSet,
    attempt_id: str,
) -> Iterator[Mapping[str, object]]:
    method = valued.evaluation_method
    horizon = valued.horizon
    sessions = _method_details(method)[1]
    algorithm = _method_details(method)[2]
    for scenario in valued.scenarios:
        yield {
            "calculation_id": fixture.calculation_id,
            "attempt_id": attempt_id,
            "model_id": fitted.descriptor.model_id,
            "evaluation_method": method.value,
            "scenario_id": scenario.scenario_id,
            "source_date": scenario.ordered_source_sessions[0],
            "scenario_weight": scenario.scenario_weight,
            "current_portfolio_value": scenario.initial_value,
            "scenario_portfolio_value": scenario.scenario_value,
            "signed_portfolio_pnl": scenario.signed_portfolio_pnl,
            "loss": scenario.portfolio_loss,
            "currency": "USD",
            "amount_unit": "USD_ABSOLUTE",
            "fitted_model_id": fitted.fitted_model_id,
            "portfolio_snapshot_id": valued.portfolio_snapshot_id,
            "market_snapshot_id": valued.market_snapshot_id,
            "valuation_origin_id": valued.valuation_origin_id,
            "scenario_set_id": valued.market_scenario_set_id,
            "valued_scenario_set_id": valued.valued_scenario_set_id,
            "scenario_vector_id": scenario.scenario_vector_id,
            "scenario_valuation_id": scenario.scenario_valuation_id,
            "model_semantic_version": fitted.descriptor.model_semantic_version,
            "horizon": horizon.value,
            "horizon_sessions": sessions,
            "fit_algorithm_id": fitted.descriptor.fit_algorithm_id,
            "evaluation_algorithm_id": algorithm,
            "scenario_origin_kind": _ORIGIN_KINDS[method],
            "enumeration_index": scenario.enumeration_index,
            "source_start_session": scenario.ordered_source_sessions[0],
            "source_end_session": scenario.ordered_source_sessions[-1],
            "source_start_schedule_index": scenario.ordered_source_schedule_indices[0],
            "source_end_schedule_index": scenario.ordered_source_schedule_indices[-1],
        }


def _deterministic_contribution_rows(
    *,
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
    risk: HistoricalV2RiskResult | FhsOneSessionRiskResult | FhsTenSessionRiskResult,
    attempt_id: str,
) -> Iterator[Mapping[str, object]]:
    method = risk.evaluation_method
    sessions = _method_details(method)[1]
    algorithm = _method_details(method)[2]
    for measure in risk.es_measures:
        contributions = measure.contributions
        common = {
            "calculation_id": fixture.calculation_id,
            "attempt_id": attempt_id,
            "model_id": fitted.descriptor.model_id,
            "evaluation_method": method.value,
            "confidence_level": measure.result.confidence_level,
            "risk_measure": "ES",
            "contribution_method": "SCENARIO_EXACT_TAIL_MASS",
            "contribution_algorithm_id": contributions.contribution_algorithm_id,
            "raw_portfolio_risk": contributions.raw_es,
            "currency": "USD",
            "amount_unit": "USD_ABSOLUTE",
            "fitted_model_id": fitted.fitted_model_id,
            "portfolio_snapshot_id": risk.portfolio_snapshot_id,
            "valuation_origin_id": risk.valuation_origin_id,
            "model_semantic_version": fitted.descriptor.model_semantic_version,
            "horizon": risk.horizon.value,
            "horizon_sessions": sessions,
            "fit_algorithm_id": fitted.descriptor.fit_algorithm_id,
            "evaluation_algorithm_id": algorithm,
        }
        for position in contributions.position_contributions:
            yield {
                **common,
                "aggregation_dimension": "POSITION",
                "member_id": position.security_id,
                "group_id": position.group_id,
                "signed_loss_contribution": position.signed_loss_contribution,
                "reconciliation_tolerance": (contributions.position_reconciliation_tolerance),
            }
        yield {
            **common,
            "aggregation_dimension": "CASH",
            "member_id": contributions.cash_contribution.member_id,
            "group_id": "CASH",
            "signed_loss_contribution": (contributions.cash_contribution.signed_loss_contribution),
            "reconciliation_tolerance": contributions.position_reconciliation_tolerance,
        }
        for group in contributions.group_contributions:
            yield {
                **common,
                "aggregation_dimension": "SECTOR",
                "member_id": group.group_id,
                "group_id": group.group_id,
                "signed_loss_contribution": group.signed_loss_contribution,
                "reconciliation_tolerance": contributions.group_reconciliation_tolerance,
            }


def _source_cluster_map(
    risk: HistoricalV2RiskResult | FhsOneSessionRiskResult | FhsTenSessionRiskResult,
) -> dict[tuple[float, str], str]:
    output: dict[tuple[float, str], str] = {}
    for measure in risk.es_measures:
        for cluster in measure.source_tail.clusters:
            for scenario_id in cluster.member_scenario_ids:
                key = (measure.result.confidence_level, scenario_id)
                if key in output:
                    raise M4ReferenceArtifactError("M4_REFERENCE_SOURCE_CLUSTER_DUPLICATE")
                output[key] = cluster.cluster_id
    return output


def _deterministic_tail_rows(
    *,
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
    valued: HistoricalV2ValuedScenarioSet | FhsValuedScenarioSet,
    risk: HistoricalV2RiskResult | FhsOneSessionRiskResult | FhsTenSessionRiskResult,
    attempt_id: str,
) -> tuple[list[Mapping[str, object]], list[Mapping[str, object]]]:
    method = risk.evaluation_method
    sessions = _method_details(method)[1]
    algorithm = _method_details(method)[2]
    valued_by_id = {row.scenario_id: row for row in valued.scenarios}
    clusters = _source_cluster_map(risk)
    tail_rows: list[Mapping[str, object]] = []
    position_rows: list[Mapping[str, object]] = []
    for measure in risk.es_measures:
        confidence = measure.result.confidence_level
        for tail in measure.tail_scenarios:
            scenario = valued_by_id[tail.scenario_id]
            cluster_id = clusters[(confidence, tail.scenario_id)]
            common = {
                "calculation_id": fixture.calculation_id,
                "attempt_id": attempt_id,
                "model_id": fitted.descriptor.model_id,
                "evaluation_method": method.value,
                "confidence_level": confidence,
                "tail_set_id": tail.tail_set_id,
                "scenario_id": tail.scenario_id,
                "source_date": scenario.ordered_source_sessions[0],
                "original_scenario_weight": tail.original_scenario_weight,
                "es_consumed_weight": tail.selected_weight,
                "es_consumed_fraction": tail.selected_fraction,
                "scenario_set_id": valued.market_scenario_set_id,
                "valued_scenario_set_id": valued.valued_scenario_set_id,
                "scenario_valuation_id": tail.scenario_valuation_id,
                "fitted_model_id": fitted.fitted_model_id,
                "model_semantic_version": fitted.descriptor.model_semantic_version,
                "horizon": risk.horizon.value,
                "horizon_sessions": sessions,
                "fit_algorithm_id": fitted.descriptor.fit_algorithm_id,
                "evaluation_algorithm_id": algorithm,
                "scenario_origin_kind": _ORIGIN_KINDS[method],
                "enumeration_index": scenario.enumeration_index,
                "source_start_session": scenario.ordered_source_sessions[0],
                "source_end_session": scenario.ordered_source_sessions[-1],
                "source_start_schedule_index": (scenario.ordered_source_schedule_indices[0]),
                "source_end_schedule_index": scenario.ordered_source_schedule_indices[-1],
                "source_tail_cluster_id": cluster_id,
            }
            tail_rows.append(
                {
                    **common,
                    "tail_rank": tail.tail_rank,
                    "loss": tail.loss,
                    "signed_portfolio_pnl": tail.signed_portfolio_pnl,
                    "selection_reason": (
                        "PROPORTIONAL_BOUNDARY_MASS"
                        if tail.selected_fraction < 1.0
                        else "FULL_TAIL_MASS"
                    ),
                    "scenario_vector_id": tail.scenario_vector_id,
                }
            )
            for position in tail.positions:
                position_rows.append(
                    {
                        **common,
                        "component_type": position.component_type,
                        "component_id": position.component_id,
                        "group_id": position.group_id,
                        "signed_pnl": position.signed_pnl,
                        "loss": position.loss,
                    }
                )
    return tail_rows, position_rows


def _factor_rows(
    *,
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
    market: HistoricalV2ScenarioSet | FhsOneSessionScenarioSet | FhsTenSessionScenarioSet,
    attempt_id: str,
) -> Iterator[Mapping[str, object]]:
    identity = market.scenario_set_identity
    method = identity.evaluation_method
    horizon = identity.horizon
    sessions = _method_details(method)[1]
    source_dates = fitted.fit_request.selected_return_dates
    source_indices = fitted.fit_request.ordered_source_schedule_indices
    if source_indices is None:
        raise M4ReferenceArtifactError("M4_REFERENCE_SOURCE_INDICES_MISSING")
    date_to_row = {source_date: index for index, source_date in enumerate(source_dates)}
    factors = fitted.fit_request.ordered_risk_factor_ids
    factor_index_by_id = {factor_id: index for index, factor_id in enumerate(factors)}
    scenario_set_id = identity.scenario_set_id
    model_id = fitted.descriptor.model_id
    fitted_model_id = fitted.fitted_model_id
    model_semantic_version = fitted.descriptor.model_semantic_version
    for scenario in market.scenarios:
        vector = scenario.vector_identity
        scenario_id = scenario.scenario_id
        scenario_vector_id = scenario.scenario_vector_id
        variance_path = vector.ordered_fhs_variance_path
        if variance_path is not None:
            for step in variance_path:
                try:
                    factor_index = factor_index_by_id[step.risk_factor_id]
                except KeyError:
                    raise M4ReferenceArtifactError(
                        "M4_REFERENCE_FACTOR_STATE_FACTOR_UNKNOWN"
                    ) from None
                yield {
                    "calculation_id": fixture.calculation_id,
                    "attempt_id": attempt_id,
                    "model_id": model_id,
                    "fitted_model_id": fitted_model_id,
                    "model_semantic_version": model_semantic_version,
                    "evaluation_method": method.value,
                    "evaluation_algorithm_id": identity.evaluation_algorithm_id,
                    "horizon": horizon.value,
                    "horizon_sessions": sessions,
                    "scenario_id": scenario_id,
                    "scenario_set_id": scenario_set_id,
                    "scenario_vector_id": scenario_vector_id,
                    "enumeration_index": vector.enumeration_index,
                    "scenario_weight": scenario.weight,
                    "step_index": step.step_index,
                    "risk_factor_id": step.risk_factor_id,
                    "source_session": step.source_session,
                    "source_schedule_index": step.source_schedule_index,
                    "source_row_id": step.source_row_id,
                    "source_value_kind": "NORMALIZED_RESIDUAL",
                    "source_value": step.normalized_residual,
                    "conditional_variance_before": (step.conditional_variance_before),
                    "generated_step_log_return": step.generated_step_log_return,
                    "conditional_variance_after": step.conditional_variance_after,
                    "terminal_factor_log_return": (vector.ordered_joint_log_returns[factor_index]),
                    "recursion_policy_id": step.recursion_policy_id,
                }
            continue
        for step_index, (source_session, source_row_id) in enumerate(
            zip(
                vector.ordered_source_session_ids,
                vector.ordered_source_row_ids,
                strict=True,
            ),
            start=1,
        ):
            return_row_index = date_to_row[source_session]
            for factor_index, factor_id in enumerate(factors):
                value = fitted.fit_request.return_matrix[return_row_index][factor_index]
                yield {
                    "calculation_id": fixture.calculation_id,
                    "attempt_id": attempt_id,
                    "model_id": model_id,
                    "fitted_model_id": fitted_model_id,
                    "model_semantic_version": model_semantic_version,
                    "evaluation_method": method.value,
                    "evaluation_algorithm_id": identity.evaluation_algorithm_id,
                    "horizon": horizon.value,
                    "horizon_sessions": sessions,
                    "scenario_id": scenario_id,
                    "scenario_set_id": scenario_set_id,
                    "scenario_vector_id": scenario_vector_id,
                    "enumeration_index": vector.enumeration_index,
                    "scenario_weight": scenario.weight,
                    "step_index": step_index,
                    "risk_factor_id": factor_id,
                    "source_session": source_session,
                    "source_schedule_index": source_indices[return_row_index],
                    "source_row_id": source_row_id,
                    "source_value_kind": "OBSERVED_LOG_RETURN",
                    "source_value": value,
                    "conditional_variance_before": None,
                    "generated_step_log_return": value,
                    "conditional_variance_after": None,
                    "terminal_factor_log_return": (vector.ordered_joint_log_returns[factor_index]),
                    "recursion_policy_id": None,
                }


def _cluster_rows(
    *,
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
    risk: HistoricalV2RiskResult | FhsOneSessionRiskResult | FhsTenSessionRiskResult,
    attempt_id: str,
) -> Iterator[Mapping[str, object]]:
    method = risk.evaluation_method
    sessions = _method_details(method)[1]
    algorithm = _method_details(method)[2]
    evidence_rows = tuple(
        row.source_tail for row in risk.var_measures if row.source_tail is not None
    ) + tuple(row.source_tail for row in risk.es_measures)
    for evidence in sorted(
        evidence_rows,
        key=lambda row: (row.confidence_level, row.risk_measure, row.tail_set_id),
    ):
        for cluster in evidence.clusters:
            yield {
                "calculation_id": fixture.calculation_id,
                "attempt_id": attempt_id,
                "model_id": fitted.descriptor.model_id,
                "fitted_model_id": fitted.fitted_model_id,
                "model_semantic_version": fitted.descriptor.model_semantic_version,
                "evaluation_method": method.value,
                "evaluation_algorithm_id": algorithm,
                "horizon": risk.horizon.value,
                "horizon_sessions": sessions,
                "confidence_level": cluster.confidence_level,
                "risk_measure": cluster.risk_measure,
                "tail_set_id": cluster.tail_set_id,
                "cluster_id": cluster.cluster_id,
                "cluster_index": cluster.cluster_index,
                "cluster_algorithm_id": cluster.cluster_algorithm_id,
                "source_start_session": cluster.source_start_session,
                "source_end_session": cluster.source_end_session,
                "source_start_schedule_index": cluster.source_start_schedule_index,
                "source_end_schedule_index": cluster.source_end_schedule_index,
                "member_scenario_ids": cluster.member_scenario_ids,
                "member_count": cluster.member_count,
                "boundary_member_count": cluster.boundary_member_count,
                "selected_probability_mass": cluster.selected_probability_mass,
                "equal_scenario_weight": cluster.equal_scenario_weight,
                "full_equivalent_member_count": cluster.full_equivalent_member_count,
                "total_tail_probability_mass": cluster.total_tail_probability_mass,
                "cluster_mass_fraction": cluster.cluster_mass_fraction,
                "source_concentration": cluster.source_concentration,
            }


def _deterministic_diagnostics_payload(
    *,
    fitted: FittedModel,
    market: HistoricalV2ScenarioSet | FhsOneSessionScenarioSet | FhsTenSessionScenarioSet,
    valued: HistoricalV2ValuedScenarioSet | FhsValuedScenarioSet,
    risk: HistoricalV2RiskResult | FhsOneSessionRiskResult | FhsTenSessionRiskResult,
    table_paths: Mapping[str, tuple[str, ...]],
) -> dict[str, object]:
    method = risk.evaluation_method
    identity = market.scenario_set_identity
    source_indices = fitted.fit_request.ordered_source_schedule_indices
    if source_indices is None:
        raise M4ReferenceArtifactError("M4_REFERENCE_SOURCE_INDICES_MISSING")
    common: dict[str, object] = {
        "enumeration_policy_id": identity.enumeration_policy_id,
        "observed_scenario_count": risk.observed_scenario_count,
        "scenario_weight": valued.scenarios[0].scenario_weight,
        "scenario_set_id": identity.scenario_set_id,
        "valued_scenario_set_id": valued.valued_scenario_set_id,
        "source_start_session": fitted.fit_request.selected_return_dates[0],
        "source_end_session": fitted.fit_request.selected_return_dates[-1],
        "source_start_schedule_index": source_indices[0],
        "source_end_schedule_index": source_indices[-1],
        "tail_source_policy_id": TAIL_SOURCE_POLICY_ID,
        "table_paths": sorted(path for paths in table_paths.values() for path in paths),
    }
    state = fitted.fitted_state
    if method in {
        EvaluationMethod.EMPIRICAL_HISTORICAL,
        EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
    }:
        payload = {
            **common,
            "historical_return_policy_id": UNCHANGED_ROW_POLICY_ID,
            "weight_policy_id": identity.weight_policy_id,
            "finding_codes": [],
        }
        if method is EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL:
            payload.update(
                {
                    "ten_session_block_policy_id": TEN_SESSION_BLOCK_POLICY_ID,
                    "source_row_count": len(fitted.fit_request.selected_return_dates),
                }
            )
        return payload
    if type(state) is not FilteredHistoricalState:
        raise M4ReferenceArtifactError("M4_REFERENCE_FHS_STATE_INVALID")
    if type(risk) not in {FhsOneSessionRiskResult, FhsTenSessionRiskResult}:
        raise M4ReferenceArtifactError("M4_REFERENCE_FHS_RISK_INVALID")
    fhs_risk = cast(FhsOneSessionRiskResult | FhsTenSessionRiskResult, risk)
    aligned = state.aligned_residual_state
    payload = {
        **common,
        "conditional_volatility_policy_id": state.conditional_volatility_policy_id,
        "fallback_policy_id": state.fallback_policy_id,
        "fallback_used_risk_factor_ids": list(fhs_risk.fallback_factor_ids),
        "residual_normalization_policy_id": state.residual_normalization_policy_id,
        "normalized_residual_matrix_id": aligned.normalized_residual_matrix_id,
        "weight_policy_id": identity.weight_policy_id,
        "source_row_count": aligned.post_filter_observation_count,
        "finding_codes": sorted(set(_fit_finding_codes(fitted)) | set(fhs_risk.finding_codes)),
    }
    if method is EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D:
        payload.update(
            {
                "ten_session_block_policy_id": state.ten_session_block_policy_id,
                "ten_session_recursion_policy_id": state.ten_session_recursion_policy_id,
            }
        )
    return payload


def _deterministic_evaluation_artifact(
    *,
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
    evaluation: object,
    attempt_id: str,
    fit_tables: Sequence[AdvancedTable],
    planned_fit_paths: Sequence[str] | None = None,
) -> AdvancedEvaluationArtifact:
    market, valued, risk = _deterministic_parts(evaluation)
    method = risk.evaluation_method
    if (
        method not in _DETERMINISTIC_METHODS
        or market.scenario_set_identity.evaluation_method is not method
        or valued.evaluation_method is not method
        or risk.model_id != fitted.descriptor.model_id
        or risk.fitted_model_id != fitted.fitted_model_id
    ):
        raise M4ReferenceArtifactError("M4_REFERENCE_DETERMINISTIC_LINEAGE_MISMATCH")
    findings = risk.finding_codes if isinstance(risk, FhsOneSessionRiskResult) else ()
    status = "COMPLETED_WITH_WARNINGS" if findings else "COMPLETED"
    tail_rows, tail_position_rows = _deterministic_tail_rows(
        fixture=fixture,
        fitted=fitted,
        valued=valued,
        risk=risk,
        attempt_id=attempt_id,
    )
    tables = (
        _advanced_table_sorted(
            "risk-summary",
            _deterministic_summary_rows(
                fixture=fixture,
                fitted=fitted,
                risk=risk,
                attempt_id=attempt_id,
                status=status,
            ),
        ),
        _advanced_table_sorted(
            "contribution",
            _deterministic_contribution_rows(
                fixture=fixture,
                fitted=fitted,
                risk=risk,
                attempt_id=attempt_id,
            ),
        ),
        _advanced_table(
            "scenario-pnl",
            _deterministic_scenario_rows(
                fixture=fixture,
                fitted=fitted,
                valued=valued,
                attempt_id=attempt_id,
            ),
        ),
        _advanced_table_sorted("tail-scenario", tail_rows),
        _advanced_table_sorted("tail-scenario-position", tail_position_rows),
        _advanced_table(
            "scenario-factor-state",
            _factor_rows(
                fixture=fixture,
                fitted=fitted,
                market=market,
                attempt_id=attempt_id,
            ),
        ),
        _advanced_table(
            "tail-cluster",
            _cluster_rows(
                fixture=fixture,
                fitted=fitted,
                risk=risk,
                attempt_id=attempt_id,
            ),
        ),
    )
    paths = _evaluation_table_paths(tables, fitted=fitted, method=method)
    capabilities = _capabilities(
        fitted=fitted,
        method=method,
        table_paths=paths,
        fit_tables=fit_tables,
        planned_fit_paths=planned_fit_paths,
    )
    diagnostic_payload = _deterministic_diagnostics_payload(
        fitted=fitted,
        market=market,
        valued=valued,
        risk=risk,
        table_paths=paths,
    )
    model_result = _model_result_document(
        fitted=fitted,
        method=method,
        horizon=risk.horizon,
        calculation_id=fixture.calculation_id,
        attempt_id=attempt_id,
        status=status,
        requested_scenario_count=None,
        observed_scenario_count=risk.observed_scenario_count,
        capabilities=capabilities,
    )
    diagnostics = _diagnostics_document(
        fitted=fitted,
        method=method,
        horizon=risk.horizon,
        calculation_id=fixture.calculation_id,
        attempt_id=attempt_id,
        portfolio_snapshot_id=risk.portfolio_snapshot_id,
        market_snapshot_id=risk.market_snapshot_id,
        valuation_origin_id=risk.valuation_origin_id,
        payload=diagnostic_payload,
    )
    return AdvancedEvaluationArtifact(model_result, diagnostics, tables)


@dataclass(frozen=True, slots=True)
class M4ReferenceAdvancedArtifacts:
    """Compact projected sources used only before deterministic seal encoding."""

    fits: tuple[AdvancedFitArtifact, ...]
    evaluations: tuple[AdvancedEvaluationArtifact, ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "evaluations",
            _canonical_evaluation_artifacts(self.evaluations),
        )


def _evaluation_artifact_key(
    artifact: AdvancedEvaluationArtifact,
) -> tuple[str, str, str]:
    payload = artifact.model_result_payload()
    values = (
        payload.get("model_id"),
        payload.get("evaluation_method"),
        payload.get("horizon"),
    )
    if any(type(value) is not str for value in values):
        raise M4ReferenceArtifactError("M4_REFERENCE_EVALUATION_IDENTITY_INVALID")
    return cast(tuple[str, str, str], values)


def _canonical_evaluation_artifacts(
    evaluations: Sequence[AdvancedEvaluationArtifact],
) -> tuple[AdvancedEvaluationArtifact, ...]:
    """Normalize execution-order permutations before deterministic seal encoding."""

    return tuple(sorted(evaluations, key=_evaluation_artifact_key))


def _fit_artifacts(
    *,
    fixture: M4ReferenceFixture,
    fits: M4ReferenceFits,
    attempt_id: str,
) -> tuple[AdvancedFitArtifact, ...]:
    return (
        _fit_artifact(
            fitted=fits.delta_normal,
            calculation_id=fixture.calculation_id,
            attempt_id=attempt_id,
        ),
        _fit_artifact(
            fitted=fits.historical,
            calculation_id=fixture.calculation_id,
            attempt_id=attempt_id,
        ),
        _fit_artifact(
            fitted=fits.filtered_historical.fitted_model,
            calculation_id=fixture.calculation_id,
            attempt_id=attempt_id,
            fhs_artifacts=fits.filtered_historical,
        ),
        _fit_artifact(
            fitted=fits.student_t,
            calculation_id=fixture.calculation_id,
            attempt_id=attempt_id,
        ),
    )


def _planned_fhs_fit_row_counts(fitted: FittedModel) -> dict[str, int]:
    """Derive the exact future FHS fit-table row counts from validated state."""

    state = fitted.fitted_state
    if (
        fitted.descriptor.model_family is not ModelFamily.FILTERED_HISTORICAL_SIMULATION
        or type(state) is not FilteredHistoricalState
    ):
        raise M4ReferenceArtifactError("M4_REFERENCE_FHS_STATE_INVALID")
    factor_count = len(state.ordered_factor_fit_states)
    observation_count = state.aligned_residual_state.post_filter_observation_count
    if factor_count <= 0 or observation_count <= 0:
        raise M4ReferenceArtifactError("M4_REFERENCE_FHS_STATE_INVALID")
    return {
        "conditional-volatility-fit": factor_count,
        "conditional-volatility-state": factor_count * observation_count,
    }


def _planned_fhs_fit_paths(fitted: FittedModel) -> tuple[str, ...]:
    """Derive the exact future fit-table paths without materializing either table."""

    row_counts = _planned_fhs_fit_row_counts(fitted)
    common = {
        "registered_model_slug": fitted.descriptor.registered_model_slug,
        "model_id": fitted.descriptor.model_id,
        "fitted_model_id": fitted.fitted_model_id,
    }
    return (
        *expected_advanced_table_paths(
            schema_name="conditional-volatility-fit",
            row_count=row_counts["conditional-volatility-fit"],
            **common,
        ),
        *expected_advanced_table_paths(
            schema_name="conditional-volatility-state",
            row_count=row_counts["conditional-volatility-state"],
            **common,
        ),
    )


def _validate_planned_fhs_fit_contract(
    *,
    fitted: FittedModel,
    tables: Sequence[AdvancedTable],
    planned_row_counts: Mapping[str, int],
    planned_paths: Sequence[str],
) -> None:
    """Fail closed unless deferred FHS fit projection matches its exact plan."""

    actual_row_counts: dict[str, int] = {}
    for table in tables:
        if table.schema_name in actual_row_counts:
            raise M4ReferenceArtifactError("M4_REFERENCE_FHS_FIT_ROW_COUNT_MISMATCH")
        actual_row_counts[table.schema_name] = len(table.rows)
    if actual_row_counts != planned_row_counts:
        raise M4ReferenceArtifactError("M4_REFERENCE_FHS_FIT_ROW_COUNT_MISMATCH")
    actual_paths = tuple(path for table in tables for path in _table_paths(table, fitted=fitted))
    if actual_paths != tuple(planned_paths):
        raise M4ReferenceArtifactError("M4_REFERENCE_FHS_FIT_PATH_MISMATCH")


def project_m4_reference_artifacts(
    *,
    fixture: M4ReferenceFixture,
    fits: M4ReferenceFits,
    evaluations: M4ReferenceEvaluations,
    attempt_id: str = M4_REFERENCE_ATTEMPT_ID,
) -> M4ReferenceAdvancedArtifacts:
    """Project the all-at-once test helper without recomputing any financial value."""

    fit_artifacts = _fit_artifacts(
        fixture=fixture,
        fits=fits,
        attempt_id=attempt_id,
    )
    fit_by_family = {
        cast(str, artifact.payload()["model_family"]): artifact for artifact in fit_artifacts
    }
    evaluations_out = (
        _analytical_evaluation_artifact(
            fixture=fixture,
            fitted=fits.delta_normal,
            outcome=evaluations.delta_normal,
            attempt_id=attempt_id,
            fit_tables=fit_by_family[ModelFamily.DELTA_NORMAL.value].tables,
        ),
        _normal_mc_evaluation_artifact(
            fixture=fixture,
            fitted=fits.delta_normal,
            evaluation=evaluations.normal_mc,
            attempt_id=attempt_id,
            fit_tables=fit_by_family[ModelFamily.DELTA_NORMAL.value].tables,
        ),
        _deterministic_evaluation_artifact(
            fixture=fixture,
            fitted=fits.historical,
            evaluation=evaluations.historical_one_session,
            attempt_id=attempt_id,
            fit_tables=fit_by_family[ModelFamily.HISTORICAL_SIMULATION.value].tables,
        ),
        _deterministic_evaluation_artifact(
            fixture=fixture,
            fitted=fits.historical,
            evaluation=evaluations.historical_ten_session,
            attempt_id=attempt_id,
            fit_tables=fit_by_family[ModelFamily.HISTORICAL_SIMULATION.value].tables,
        ),
        _deterministic_evaluation_artifact(
            fixture=fixture,
            fitted=fits.filtered_historical.fitted_model,
            evaluation=evaluations.fhs_one_session,
            attempt_id=attempt_id,
            fit_tables=fit_by_family[ModelFamily.FILTERED_HISTORICAL_SIMULATION.value].tables,
        ),
        _deterministic_evaluation_artifact(
            fixture=fixture,
            fitted=fits.filtered_historical.fitted_model,
            evaluation=evaluations.fhs_ten_session,
            attempt_id=attempt_id,
            fit_tables=fit_by_family[ModelFamily.FILTERED_HISTORICAL_SIMULATION.value].tables,
        ),
        _analytical_evaluation_artifact(
            fixture=fixture,
            fitted=fits.student_t,
            outcome=evaluations.student_t,
            attempt_id=attempt_id,
            fit_tables=fit_by_family[ModelFamily.STUDENT_T.value].tables,
        ),
    )
    return M4ReferenceAdvancedArtifacts(
        fits=fit_artifacts,
        evaluations=evaluations_out,
    )


def project_m4_available_artifacts(
    *,
    fixture: M4ReferenceFixture,
    fits: M4ReferenceFits,
    evaluations: M4AvailableEvaluations,
    attempt_id: str = M4_REFERENCE_ATTEMPT_ID,
) -> M4ReferenceAdvancedArtifacts:
    """Project the valid 1D matrix and the 10D pair only when both are available."""

    fit_artifacts = _fit_artifacts(
        fixture=fixture,
        fits=fits,
        attempt_id=attempt_id,
    )
    fit_by_family = {
        cast(str, artifact.payload()["model_family"]): artifact for artifact in fit_artifacts
    }
    projected = [
        _analytical_evaluation_artifact(
            fixture=fixture,
            fitted=fits.delta_normal,
            outcome=evaluations.delta_normal,
            attempt_id=attempt_id,
            fit_tables=fit_by_family[ModelFamily.DELTA_NORMAL.value].tables,
        ),
        _normal_mc_evaluation_artifact(
            fixture=fixture,
            fitted=fits.delta_normal,
            evaluation=evaluations.normal_mc,
            attempt_id=attempt_id,
            fit_tables=fit_by_family[ModelFamily.DELTA_NORMAL.value].tables,
        ),
        _deterministic_evaluation_artifact(
            fixture=fixture,
            fitted=fits.historical,
            evaluation=evaluations.historical_one_session,
            attempt_id=attempt_id,
            fit_tables=fit_by_family[ModelFamily.HISTORICAL_SIMULATION.value].tables,
        ),
        _deterministic_evaluation_artifact(
            fixture=fixture,
            fitted=fits.filtered_historical.fitted_model,
            evaluation=evaluations.fhs_one_session,
            attempt_id=attempt_id,
            fit_tables=fit_by_family[ModelFamily.FILTERED_HISTORICAL_SIMULATION.value].tables,
        ),
        _analytical_evaluation_artifact(
            fixture=fixture,
            fitted=fits.student_t,
            outcome=evaluations.student_t,
            attempt_id=attempt_id,
            fit_tables=fit_by_family[ModelFamily.STUDENT_T.value].tables,
        ),
    ]
    if evaluations.historical_ten_session is not None:
        projected.append(
            _deterministic_evaluation_artifact(
                fixture=fixture,
                fitted=fits.historical,
                evaluation=evaluations.historical_ten_session,
                attempt_id=attempt_id,
                fit_tables=fit_by_family[ModelFamily.HISTORICAL_SIMULATION.value].tables,
            )
        )
    if evaluations.fhs_ten_session is not None:
        projected.append(
            _deterministic_evaluation_artifact(
                fixture=fixture,
                fitted=fits.filtered_historical.fitted_model,
                evaluation=evaluations.fhs_ten_session,
                attempt_id=attempt_id,
                fit_tables=fit_by_family[ModelFamily.FILTERED_HISTORICAL_SIMULATION.value].tables,
            )
        )
    return M4ReferenceAdvancedArtifacts(
        fits=fit_artifacts,
        evaluations=tuple(projected),
    )


def _completed_attempt(
    fixture: M4ReferenceFixture,
    *,
    warnings: bool,
) -> AttemptRecord:
    input_available_at = max(
        fixture.calculation.as_of_timestamp,
        fixture.aligned_return_history.forecast_issued_at,
    )
    started = input_available_at + timedelta(seconds=1)
    attempt = AttemptRecord.create(
        fixture.calculation_id,
        M4_REFERENCE_ATTEMPT_ID,
        started,
    )
    attempt = attempt.transition(AttemptStatus.RUNNING, started + timedelta(seconds=1))
    return attempt.transition(
        (AttemptStatus.COMPLETED_WITH_WARNINGS if warnings else AttemptStatus.COMPLETED),
        started + timedelta(seconds=2),
    )


def _has_artifact_warnings(artifacts: M4ReferenceAdvancedArtifacts) -> bool:
    return any(
        artifact.payload()["fit_status"] == "COMPLETED_WITH_WARNINGS" for artifact in artifacts.fits
    ) or any(
        artifact.model_result_payload()["model_result_status"] == "COMPLETED_WITH_WARNINGS"
        for artifact in artifacts.evaluations
    )


@dataclass(frozen=True, slots=True)
class _M4ReferenceSealContext:
    """Only the immutable fixture values still needed by the production sealer."""

    calculation: CalculationIdentity
    fixture_id: str
    attempt: AttemptRecord


def _seal_context(
    fixture: M4ReferenceFixture,
    artifacts: M4ReferenceAdvancedArtifacts,
) -> _M4ReferenceSealContext:
    return _M4ReferenceSealContext(
        calculation=fixture.calculation,
        fixture_id=fixture.fixture_id,
        attempt=_completed_attempt(
            fixture,
            warnings=_has_artifact_warnings(artifacts),
        ),
    )


def _seal_advanced_reference(
    *,
    context: _M4ReferenceSealContext,
    artifacts: M4ReferenceAdvancedArtifacts,
) -> SealedPackage:
    result_id = canonical_sha256_id(
        {
            "fixture_id": context.fixture_id,
            "fitted_model_ids": sorted(
                cast(str, row.payload()["fitted_model_id"]) for row in artifacts.fits
            ),
            "model_result_keys": sorted(
                [
                    row.model_result_payload()["model_id"],
                    row.model_result_payload()["evaluation_method"],
                    row.model_result_payload()["horizon"],
                ]
                for row in artifacts.evaluations
            ),
        }
    )
    envelope = FinancialResultEnvelope(
        context.attempt,
        {
            "m4_reference_fixture_id": context.fixture_id,
            "m4_reference_result_id": result_id,
        },
    )
    return build_advanced_risk_sealed_package(
        calculation=context.calculation,
        attempt=context.attempt,
        result_envelope=envelope,
        fits=artifacts.fits,
        evaluations=artifacts.evaluations,
        require_all_models=True,
    )


def build_m4_reference_sealed_package(
    *,
    worker_count: int,
    stage_observer: Callable[[str], None] | None = None,
) -> SealedPackage:
    """Run/project one method at a time and return only the final immutable seal."""

    fixture = build_m4_reference_fixture()
    if stage_observer is not None:
        stage_observer("REFERENCE_FIXTURE_COMPLETE")
    fits = fit_m4_reference_models(
        fixture,
        worker_count=worker_count,
        stage_observer=stage_observer,
    )
    delta_fitted = fits.delta_normal
    historical_fitted = fits.historical
    fhs_fitted = fits.filtered_historical.fitted_model
    student_fitted = fits.student_t
    planned_fhs_fit_row_counts = _planned_fhs_fit_row_counts(fhs_fitted)
    planned_fhs_fit_paths = _planned_fhs_fit_paths(fhs_fitted)

    # Project the largest retained scenario graphs first.  Each live evaluation is
    # discarded immediately after projection; the final seal normalizes artifact
    # order independently of this bounded-memory execution order.
    evaluation_artifacts: list[AdvancedEvaluationArtifact] = []
    fhs_ten = evaluate_m4_reference_fhs_ten_session(fixture, fhs_fitted)
    if stage_observer is not None:
        stage_observer("FHS_10D_EVALUATION_COMPLETE")
    evaluation_artifacts.append(
        _deterministic_evaluation_artifact(
            fixture=fixture,
            fitted=fhs_fitted,
            evaluation=fhs_ten,
            attempt_id=M4_REFERENCE_ATTEMPT_ID,
            fit_tables=(),
            planned_fit_paths=planned_fhs_fit_paths,
        )
    )
    if stage_observer is not None:
        stage_observer("FHS_10D_PROJECTION_COMPLETE")
    del fhs_ten
    gc.collect()

    # The FHS fit tables are large enough to overlap materially with the 1.241M-step
    # production graph.  Materialize them only after that graph has been projected,
    # then fail closed unless their actual row counts and canonical paths match the
    # contract already carried by the evaluation capability envelope.
    fit_artifacts = _fit_artifacts(
        fixture=fixture,
        fits=fits,
        attempt_id=M4_REFERENCE_ATTEMPT_ID,
    )
    fit_by_family = {
        cast(str, artifact.payload()["model_family"]): artifact for artifact in fit_artifacts
    }
    fhs_fit_artifact = fit_by_family[ModelFamily.FILTERED_HISTORICAL_SIMULATION.value]
    _validate_planned_fhs_fit_contract(
        fitted=fhs_fitted,
        tables=fhs_fit_artifact.tables,
        planned_row_counts=planned_fhs_fit_row_counts,
        planned_paths=planned_fhs_fit_paths,
    )
    if stage_observer is not None:
        stage_observer("FIT_ARTIFACT_PROJECTION_COMPLETE")
    del fits
    gc.collect()

    historical_ten = evaluate_m4_reference_historical_ten_session(
        fixture,
        historical_fitted,
    )
    if stage_observer is not None:
        stage_observer("HISTORICAL_10D_EVALUATION_COMPLETE")
    evaluation_artifacts.append(
        _deterministic_evaluation_artifact(
            fixture=fixture,
            fitted=historical_fitted,
            evaluation=historical_ten,
            attempt_id=M4_REFERENCE_ATTEMPT_ID,
            fit_tables=fit_by_family[ModelFamily.HISTORICAL_SIMULATION.value].tables,
        )
    )
    if stage_observer is not None:
        stage_observer("HISTORICAL_10D_PROJECTION_COMPLETE")
    del historical_ten
    gc.collect()

    normal = evaluate_m4_reference_normal_mc(
        fixture,
        delta_fitted,
        worker_count=worker_count,
    )
    if stage_observer is not None:
        stage_observer("NORMAL_MC_EVALUATION_COMPLETE")
    evaluation_artifacts.append(
        _normal_mc_evaluation_artifact(
            fixture=fixture,
            fitted=delta_fitted,
            evaluation=normal,
            attempt_id=M4_REFERENCE_ATTEMPT_ID,
            fit_tables=fit_by_family[ModelFamily.DELTA_NORMAL.value].tables,
        )
    )
    if stage_observer is not None:
        stage_observer("NORMAL_MC_PROJECTION_COMPLETE")
    del normal
    gc.collect()

    fhs_one = evaluate_m4_reference_fhs_one_session(fixture, fhs_fitted)
    if stage_observer is not None:
        stage_observer("FHS_1D_EVALUATION_COMPLETE")
    evaluation_artifacts.append(
        _deterministic_evaluation_artifact(
            fixture=fixture,
            fitted=fhs_fitted,
            evaluation=fhs_one,
            attempt_id=M4_REFERENCE_ATTEMPT_ID,
            fit_tables=fit_by_family[ModelFamily.FILTERED_HISTORICAL_SIMULATION.value].tables,
        )
    )
    if stage_observer is not None:
        stage_observer("FHS_1D_PROJECTION_COMPLETE")
    del fhs_one
    del fhs_fitted
    gc.collect()

    historical_one = evaluate_m4_reference_historical_one_session(
        fixture,
        historical_fitted,
    )
    if stage_observer is not None:
        stage_observer("HISTORICAL_1D_EVALUATION_COMPLETE")
    evaluation_artifacts.append(
        _deterministic_evaluation_artifact(
            fixture=fixture,
            fitted=historical_fitted,
            evaluation=historical_one,
            attempt_id=M4_REFERENCE_ATTEMPT_ID,
            fit_tables=fit_by_family[ModelFamily.HISTORICAL_SIMULATION.value].tables,
        )
    )
    if stage_observer is not None:
        stage_observer("HISTORICAL_1D_PROJECTION_COMPLETE")
    del historical_one
    del historical_fitted
    gc.collect()

    delta = evaluate_m4_reference_delta_normal(fixture, delta_fitted)
    if stage_observer is not None:
        stage_observer("DELTA_NORMAL_EVALUATION_COMPLETE")
    evaluation_artifacts.append(
        _analytical_evaluation_artifact(
            fixture=fixture,
            fitted=delta_fitted,
            outcome=delta,
            attempt_id=M4_REFERENCE_ATTEMPT_ID,
            fit_tables=fit_by_family[ModelFamily.DELTA_NORMAL.value].tables,
        )
    )
    if stage_observer is not None:
        stage_observer("DELTA_NORMAL_PROJECTION_COMPLETE")
    del delta
    del delta_fitted
    gc.collect()

    student = evaluate_m4_reference_student_t(fixture, student_fitted)
    if stage_observer is not None:
        stage_observer("STUDENT_T_EVALUATION_COMPLETE")
    evaluation_artifacts.append(
        _analytical_evaluation_artifact(
            fixture=fixture,
            fitted=student_fitted,
            outcome=student,
            attempt_id=M4_REFERENCE_ATTEMPT_ID,
            fit_tables=fit_by_family[ModelFamily.STUDENT_T.value].tables,
        )
    )
    if stage_observer is not None:
        stage_observer("STUDENT_T_PROJECTION_COMPLETE")
    del student
    del student_fitted
    artifacts = M4ReferenceAdvancedArtifacts(
        fits=fit_artifacts,
        evaluations=tuple(evaluation_artifacts),
    )
    seal_context = _seal_context(fixture, artifacts)
    del fixture
    del fit_by_family
    del evaluation_artifacts
    del fit_artifacts
    del fhs_fit_artifact
    del planned_fhs_fit_paths
    del planned_fhs_fit_row_counts
    gc.collect()
    package = _seal_advanced_reference(context=seal_context, artifacts=artifacts)
    if stage_observer is not None:
        stage_observer("SEALED_PACKAGE_COMPLETE")
    return package


def validate_m4_reference_sealed_package(
    package: SealedPackage,
) -> ValidatedAdvancedRiskArtifactPackage:
    """Perform the independent sealed read and all-model semantic reconciliation."""

    return validate_advanced_risk_artifact_package(
        package,
        require_all_models=True,
    )


__all__ = [
    "M4_REFERENCE_ATTEMPT_ID",
    "M4ReferenceAdvancedArtifacts",
    "M4ReferenceArtifactError",
    "build_m4_reference_sealed_package",
    "project_m4_available_artifacts",
    "project_m4_reference_artifacts",
    "validate_m4_reference_sealed_package",
]
