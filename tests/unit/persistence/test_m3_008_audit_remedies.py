"""Focused regressions for the four M3 milestone-audit findings."""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any, cast

import pytest

from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.canonical import (
    canonical_json,
    canonical_json_bytes,
    canonical_sha256_id,
)
from equity_risk_engine.domain.vocabulary import (
    AttemptStatus,
    FailureCode,
    HistoricalMode,
    ModelResultStatus,
    ResultAvailability,
)
from equity_risk_engine.models.contracts import (
    DeltaNormalCovarianceState,
    EvaluationMethod,
    FittedModel,
    ModelDescriptor,
    ModelFamily,
    ModelFitRequest,
    ScenarioProfile,
    StorageProfile,
    StreamPurpose,
)
from equity_risk_engine.persistence.contracts import (
    ATTEMPT_MANIFEST_PATH,
    CALCULATION_MANIFEST_PATH,
    CHECKSUM_MANIFEST_PATH,
    SEAL_PATH,
    ArtifactFile,
    SealedPackage,
    build_sealed_package,
)
from equity_risk_engine.persistence.risk_artifacts import (
    ContributionRow,
    NormalMCDiagnosticsArtifact,
    RiskArtifactBundle,
    RiskArtifactError,
    RiskSummaryRow,
    ScenarioPnlRow,
    TailScenarioPositionRow,
    TailScenarioRow,
    _validate_normal_mc_diagnostics_projection,
    build_model_result_artifact,
    build_normal_mc_diagnostics_artifact,
    build_risk_sealed_package,
    validate_risk_artifact_package,
)
from equity_risk_engine.risk.analytical import (
    ANALYTICAL_DELTA_NORMAL_ES_FORMULA_ID,
    ANALYTICAL_DELTA_NORMAL_VAR_FORMULA_ID,
    ANALYTICAL_EULER_DELTA_NORMAL_CONTRIBUTION_ID,
)
from equity_risk_engine.risk.covariance import estimate_ledoit_wolf_covariance
from equity_risk_engine.risk.normal_mc import (
    NormalMCRiskResult,
    calculate_normal_mc_risk,
)
from equity_risk_engine.risk.precision import (
    PrecisionStatisticKind,
    ReplicatedPrecisionResult,
)
from equity_risk_engine.risk.tails import (
    WeightedExpectedShortfallResult,
    WeightedVaRResult,
)
from equity_risk_engine.simulation.normal_mc import (
    NormalMCMarketScenarioSet,
    NormalMCStreamPlan,
    generate_normal_mc_market_scenarios,
)
from equity_risk_engine.simulation.streams import SemanticStreamKey, derive_stream_evidence
from equity_risk_engine.valuation.normal_mc import (
    NormalMCValuedScenario,
    NormalMCValuedScenarioSet,
)

RETURN_SNAPSHOT_ID = "sha256-" + "1" * 64
PORTFOLIO_SNAPSHOT_ID = "sha256-" + "2" * 64
MARKET_SNAPSHOT_ID = "sha256-" + "3" * 64
SOURCE_HASH_ID = "sha256-" + "4" * 64
VALUATION_ORIGIN_ID = "sha256-" + "5" * 64
VALUED_SCENARIO_SET_ID = "sha256-" + "7" * 64
CHILD_CALCULATION_ID = "sha256-" + "8" * 64
CURRENT_VALUE = 20_000.0
GROSS_EXPOSURE = 1_000.0
TOTAL_SCENARIOS = 10_000


@dataclass(frozen=True, slots=True)
class _DualMethodContext:
    calculation: CalculationIdentity
    attempt: AttemptRecord
    analytical_bundle: RiskArtifactBundle
    normal_bundle: RiskArtifactBundle
    package: SealedPackage


def _calculation() -> CalculationIdentity:
    return CalculationIdentity(
        run_type=RunType.DAILY_RISK,
        as_of_timestamp=datetime(2026, 8, 7, 20, tzinfo=UTC),
        calculation_parameters={"profile": "M3_AUDIT_REMEDY"},
        code_source_id="code-source-v1",
        configuration_id="configuration-v1",
        market_snapshot_id=MARKET_SNAPSHOT_ID,
        portfolio_snapshot_id=PORTFOLIO_SNAPSHOT_ID,
    )


def _attempt(calculation_id: str) -> AttemptRecord:
    created = datetime(2026, 8, 7, 20, 1, tzinfo=UTC)
    record = AttemptRecord.create(
        calculation_id,
        "123e4567-e89b-42d3-a456-426614174000",
        created,
    )
    record = record.transition(AttemptStatus.RUNNING, created + timedelta(seconds=1))
    return record.transition(
        AttemptStatus.COMPLETED_WITH_WARNINGS,
        created + timedelta(seconds=2),
    )


def _fitted_and_plan() -> tuple[FittedModel, NormalMCStreamPlan]:
    descriptor = ModelDescriptor(
        model_family=ModelFamily.DELTA_NORMAL,
        code_source_id="code-source-v1",
    )
    selected_dates = (
        date(2026, 8, 4),
        date(2026, 8, 5),
        date(2026, 8, 6),
        date(2026, 8, 7),
    )
    return_matrix = (
        (0.01, -0.02),
        (0.03, 0.01),
        (-0.02, 0.02),
        (0.0, -0.01),
    )
    request = ModelFitRequest(
        child_calculation_id=CHILD_CALCULATION_ID,
        code_source_id=descriptor.code_source_id,
        numerical_execution_profile_id="numerical-v1",
        forecast_as_of=datetime(2026, 8, 7, 20, tzinfo=UTC),
        forecast_session=date(2026, 8, 7),
        return_snapshot_id=RETURN_SNAPSHOT_ID,
        source_market_snapshot_id=MARKET_SNAPSHOT_ID,
        selected_return_dates=selected_dates,
        ordered_risk_factor_ids=("risk-a", "risk-b"),
        return_matrix=return_matrix,
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        source_hashes=(SOURCE_HASH_ID,),
        estimation_window_policy_id="LATEST_1250_MINIMUM_750_V1",
        data_quality_policy_id="EQUITY_RETURN_QUALITY_V1",
        model_configuration_id=descriptor.model_configuration_id,
    )
    fitted = FittedModel(
        descriptor=descriptor,
        fit_request=request,
        fitted_state=DeltaNormalCovarianceState(
            estimate_ledoit_wolf_covariance(return_matrix, require_cholesky=True)
        ),
    )
    plan = NormalMCStreamPlan(
        fitted_model=fitted,
        child_calculation_id=CHILD_CALCULATION_ID,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
        total_scenario_count=TOTAL_SCENARIOS,
        root_seed=119,
    )
    return fitted, plan


def _valued_scenarios(
    plan: NormalMCStreamPlan,
    scenario_set_id: str,
) -> NormalMCValuedScenarioSet:
    rows: list[NormalMCValuedScenario] = []
    global_index = 0
    for replication in plan.replications:
        for within_index in range(replication.scenario_count):
            loss = float(within_index % 100)
            rows.append(
                NormalMCValuedScenario(
                    scenario_id=f"rep-{replication.replication_index:04d}/scenario-"
                    f"{within_index:08d}",
                    replication_index=replication.replication_index,
                    within_replication_index=within_index,
                    pooled_weight=1.0 / TOTAL_SCENARIOS,
                    replication_weight=1.0 / replication.scenario_count,
                    scenario_vector_id=f"sha256-{global_index + 1000:064x}",
                    scenario_valuation_id=f"sha256-{global_index + 20_000:064x}",
                    signed_portfolio_pnl=-loss,
                    portfolio_loss=loss,
                    holdings=(),
                    holding_pnl_sum=-loss,
                    holding_pnl_absolute_scale=loss,
                    pnl_reconciliation_tolerance=1e-12,
                )
            )
            global_index += 1
    return NormalMCValuedScenarioSet(
        market_scenario_set_id=scenario_set_id,
        stream_plan_id=plan.stream_plan_id,
        valuation_origin_id=VALUATION_ORIGIN_ID,
        portfolio_snapshot_id=PORTFOLIO_SNAPSHOT_ID,
        ordered_risk_factor_ids=plan.ordered_risk_factor_ids,
        gross_market_exposure=GROSS_EXPOSURE,
        scenarios=tuple(rows),
        valued_scenario_set_id=VALUED_SCENARIO_SET_ID,
    )


def _market_scenarios(
    plan: NormalMCStreamPlan,
    fitted: FittedModel,
) -> NormalMCMarketScenarioSet:
    return generate_normal_mc_market_scenarios(
        plan=plan,
        covariance_state=fitted.fitted_state,
    )


def _precision_fields(
    prefix: str,
    precision: ReplicatedPrecisionResult | None,
) -> dict[str, Any]:
    names = (
        "replication_mean",
        "estimated_standard_error",
        "interval_half_width",
        "precision_tolerance",
        "precision_status",
        "precision_algorithm_id",
        "replication_count",
        "replication_scenario_counts",
        "expected_tail_counts",
        "maximum_requested_confidence",
        "minimum_required_expected_tail_count",
        "pooled_estimate",
        "replication_estimates",
        "sample_standard_deviation",
        "student_t_critical",
        "student_t_critical_policy_id",
        "interval_lower",
        "interval_upper",
        "pooled_minus_replication_mean",
        "absolute_pooled_mean_difference",
        "relative_standard_error",
        "relative_standard_error_denominator",
        "tolerance_pooled_relative_component",
        "tolerance_gross_exposure_component",
        "tolerance_one_usd_floor_component",
        "nonfinite_fields",
    )
    if precision is None:
        return {f"{prefix}_{name}": None for name in names}
    assert precision.tolerance is not None
    assert precision.confidence_interval is not None
    lower, upper = precision.confidence_interval
    tolerance = precision.tolerance
    values: tuple[Any, ...] = (
        precision.replication_mean,
        precision.full_sample_standard_error,
        precision.interval_half_width,
        tolerance.final_tolerance,
        precision.precision_status.value,
        precision.algorithm_id,
        precision.replication_count,
        precision.replication_scenario_counts,
        precision.expected_tail_counts,
        precision.maximum_requested_confidence,
        precision.minimum_required_expected_tail_count,
        precision.pooled_estimate,
        precision.replication_estimates,
        precision.sample_standard_deviation,
        precision.student_t_critical,
        precision.student_t_critical_policy_id,
        lower,
        upper,
        precision.pooled_minus_replication_mean,
        precision.absolute_pooled_mean_difference,
        precision.relative_standard_error,
        precision.relative_standard_error_denominator,
        tolerance.pooled_relative_component,
        tolerance.gross_exposure_component,
        tolerance.one_usd_floor_component,
        precision.nonfinite_fields,
    )
    return {f"{prefix}_{name}": value for name, value in zip(names, values, strict=True)}


def _normal_summary_rows(
    *,
    calculation_id: str,
    attempt_id: str,
    fitted: FittedModel,
    risk: NormalMCRiskResult,
    scenario_set_id: str,
) -> tuple[RiskSummaryRow, ...]:
    by_key = {(row.statistic_kind, row.confidence_level): row for row in risk.statistics}
    rows: list[RiskSummaryRow] = []
    for confidence in (0.95, 0.975, 0.99):
        var_statistic = by_key[(PrecisionStatisticKind.VAR, confidence)]
        var = cast(WeightedVaRResult, var_statistic.pooled_tail)
        es_statistic = by_key.get((PrecisionStatisticKind.ES, confidence))
        es = (
            None
            if es_statistic is None
            else cast(WeightedExpectedShortfallResult, es_statistic.pooled_tail)
        )
        precision_fields = _precision_fields("var", var_statistic.precision)
        precision_fields.update(
            _precision_fields(
                "es",
                None if es_statistic is None else es_statistic.precision,
            )
        )
        rows.append(
            RiskSummaryRow(
                calculation_id=calculation_id,
                attempt_id=attempt_id,
                model_id=fitted.descriptor.model_id,
                evaluation_method=EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION.value,
                confidence_level=confidence,
                horizon="ONE_US_SESSION",
                current_portfolio_value=CURRENT_VALUE,
                gross_market_exposure=GROSS_EXPOSURE,
                net_market_exposure=GROSS_EXPOSURE,
                currency="USD",
                amount_unit="USD_ABSOLUTE",
                analytical=False,
                validation_only=True,
                requested_scenario_count=TOTAL_SCENARIOS,
                observed_scenario_count=None,
                total_scenario_count=TOTAL_SCENARIOS,
                var_available=True,
                var_algorithm_id=var.algorithm_id,
                raw_var=var.raw_var,
                public_var=var.public_var,
                var_boundary_loss=var.boundary.loss,
                var_boundary_group_weight=var.boundary.group_weight,
                var_cumulative_mass_before=var.boundary.cumulative_mass_before,
                var_cumulative_mass_after=var.boundary.cumulative_mass_after,
                es_available=es is not None,
                es_algorithm_id=None if es is None else es.algorithm_id,
                raw_es=None if es is None else es.raw_es,
                public_es=None if es is None else es.public_es,
                es_consumed_tail_mass=None if es is None else es.consumed_tail_mass,
                es_effective_tail_count=(
                    None if es is None else es.effective_full_equivalent_tail_count
                ),
                es_boundary_loss=None if es is None else es.boundary.loss,
                es_boundary_consumed_fraction=(
                    None if es is None else es.boundary.consumed_fraction
                ),
                weight_normalization_id=var.weight_normalization.algorithm_id,
                original_weight_total=var.weight_normalization.original_total,
                weight_normalization_factor=var.weight_normalization.normalization_factor,
                var_contribution_availability=ResultAvailability.NOT_APPLICABLE.value,
                es_contribution_availability=ResultAvailability.NOT_APPLICABLE.value,
                tail_availability=ResultAvailability.AVAILABLE.value,
                model_result_status=ModelResultStatus.COMPLETED_WITH_WARNINGS.value,
                fitted_model_id=fitted.fitted_model_id,
                return_snapshot_id=RETURN_SNAPSHOT_ID,
                portfolio_snapshot_id=PORTFOLIO_SNAPSHOT_ID,
                market_snapshot_id=MARKET_SNAPSHOT_ID,
                valuation_origin_id=VALUATION_ORIGIN_ID,
                scenario_set_id=scenario_set_id,
                valued_scenario_set_id=VALUED_SCENARIO_SET_ID,
                **precision_fields,
            )
        )
    return tuple(rows)


def _normal_scenario_rows(
    *,
    calculation_id: str,
    attempt_id: str,
    fitted: FittedModel,
    valued: NormalMCValuedScenarioSet,
) -> tuple[ScenarioPnlRow, ...]:
    return tuple(
        ScenarioPnlRow(
            calculation_id=calculation_id,
            attempt_id=attempt_id,
            model_id=fitted.descriptor.model_id,
            evaluation_method=EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION.value,
            scenario_id=row.scenario_id,
            source_date=None,
            scenario_weight=row.pooled_weight,
            current_portfolio_value=CURRENT_VALUE,
            scenario_portfolio_value=CURRENT_VALUE + row.signed_portfolio_pnl,
            signed_portfolio_pnl=row.signed_portfolio_pnl,
            loss=row.portfolio_loss,
            currency="USD",
            amount_unit="USD_ABSOLUTE",
            fitted_model_id=fitted.fitted_model_id,
            portfolio_snapshot_id=PORTFOLIO_SNAPSHOT_ID,
            market_snapshot_id=MARKET_SNAPSHOT_ID,
            valuation_origin_id=VALUATION_ORIGIN_ID,
            scenario_set_id=valued.market_scenario_set_id,
            valued_scenario_set_id=VALUED_SCENARIO_SET_ID,
            scenario_vector_id=row.scenario_vector_id,
            scenario_valuation_id=row.scenario_valuation_id,
        )
        for row in valued.scenarios
    )


def _normal_tail_rows(
    *,
    calculation_id: str,
    attempt_id: str,
    fitted: FittedModel,
    valued: NormalMCValuedScenarioSet,
    risk: NormalMCRiskResult,
) -> tuple[tuple[TailScenarioRow, ...], tuple[TailScenarioPositionRow, ...]]:
    valued_by_id = {row.scenario_id: row for row in valued.scenarios}
    tails: list[TailScenarioRow] = []
    positions: list[TailScenarioPositionRow] = []
    for statistic in risk.statistics:
        if statistic.statistic_kind is not PrecisionStatisticKind.ES:
            continue
        result = cast(WeightedExpectedShortfallResult, statistic.pooled_tail)
        tail_set_id = f"normal-mc-es-tail-{int(result.confidence_level * 10_000):05d}"
        allocations = sorted(
            result.tail_allocations,
            key=lambda row: (-row.loss, row.scenario_id),
        )
        for rank, allocation in enumerate(allocations, start=1):
            scenario = valued_by_id[allocation.scenario_id]
            common: dict[str, Any] = {
                "calculation_id": calculation_id,
                "attempt_id": attempt_id,
                "model_id": fitted.descriptor.model_id,
                "evaluation_method": (EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION.value),
                "confidence_level": result.confidence_level,
                "tail_set_id": tail_set_id,
                "scenario_id": allocation.scenario_id,
                "source_date": None,
                "original_scenario_weight": allocation.normalized_weight,
                "es_consumed_weight": allocation.consumed_weight,
                "es_consumed_fraction": allocation.consumed_fraction,
                "scenario_set_id": valued.market_scenario_set_id,
                "valued_scenario_set_id": VALUED_SCENARIO_SET_ID,
            }
            tails.append(
                TailScenarioRow(
                    **common,
                    tail_rank=rank,
                    loss=allocation.loss,
                    signed_portfolio_pnl=-allocation.loss,
                    selection_reason=(
                        "FULL_TAIL_MASS"
                        if allocation.consumed_fraction == 1.0
                        else "PROPORTIONAL_BOUNDARY_MASS"
                    ),
                    scenario_vector_id=scenario.scenario_vector_id,
                    scenario_valuation_id=scenario.scenario_valuation_id,
                )
            )
            positions.extend(
                (
                    TailScenarioPositionRow(
                        **common,
                        component_type="POSITION",
                        component_id="risk-a",
                        group_id="CORE",
                        signed_pnl=-allocation.loss,
                        loss=allocation.loss,
                        scenario_valuation_id=scenario.scenario_valuation_id,
                    ),
                    TailScenarioPositionRow(
                        **common,
                        component_type="CASH",
                        component_id="USD_CASH",
                        group_id="CASH",
                        signed_pnl=0.0,
                        loss=0.0,
                        scenario_valuation_id=scenario.scenario_valuation_id,
                    ),
                )
            )
    return tuple(tails), tuple(positions)


def _normal_bundle(
    calculation_id: str,
    attempt_id: str,
    fitted: FittedModel,
    plan: NormalMCStreamPlan,
) -> RiskArtifactBundle:
    market = _market_scenarios(plan, fitted)
    valued = _valued_scenarios(plan, market.scenario_set_id)
    risk = calculate_normal_mc_risk(
        valued_scenarios=valued,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
    )
    diagnostics = build_normal_mc_diagnostics_artifact(
        calculation_id=calculation_id,
        attempt_id=attempt_id,
        model_id=fitted.descriptor.model_id,
        fitted_model_id=fitted.fitted_model_id,
        market_scenarios=market,
        risk_result=risk,
    )
    tails, positions = _normal_tail_rows(
        calculation_id=calculation_id,
        attempt_id=attempt_id,
        fitted=fitted,
        valued=valued,
        risk=risk,
    )
    return RiskArtifactBundle(
        model_result=build_model_result_artifact(
            calculation_id=calculation_id,
            attempt_id=attempt_id,
            model_family=ModelFamily.DELTA_NORMAL,
            model_id=fitted.descriptor.model_id,
            fitted_model_id=fitted.fitted_model_id,
            evaluation_method=EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
            model_result_status=ModelResultStatus.COMPLETED_WITH_WARNINGS,
            requested_scenario_count=TOTAL_SCENARIOS,
        ),
        normal_mc_diagnostics=diagnostics,
        risk_summary_rows=_normal_summary_rows(
            calculation_id=calculation_id,
            attempt_id=attempt_id,
            fitted=fitted,
            risk=risk,
            scenario_set_id=market.scenario_set_id,
        ),
        scenario_pnl_rows=_normal_scenario_rows(
            calculation_id=calculation_id,
            attempt_id=attempt_id,
            fitted=fitted,
            valued=valued,
        ),
        tail_scenario_rows=tails,
        tail_scenario_position_rows=positions,
    )


def _analytical_bundle(
    calculation_id: str,
    attempt_id: str,
    fitted: FittedModel,
) -> RiskArtifactBundle:
    risk_values = {
        (0.95, "VAR"): 10.0,
        (0.975, "VAR"): 12.0,
        (0.99, "VAR"): 14.0,
        (0.975, "ES"): 15.0,
        (0.99, "ES"): 17.0,
    }
    summaries: list[RiskSummaryRow] = []
    contributions: list[ContributionRow] = []
    for confidence in (0.95, 0.975, 0.99):
        raw_var = risk_values[(confidence, "VAR")]
        raw_es = risk_values.get((confidence, "ES"))
        summaries.append(
            RiskSummaryRow(
                calculation_id=calculation_id,
                attempt_id=attempt_id,
                model_id=fitted.descriptor.model_id,
                evaluation_method=EvaluationMethod.ANALYTICAL.value,
                confidence_level=confidence,
                horizon="ONE_US_SESSION",
                current_portfolio_value=CURRENT_VALUE,
                gross_market_exposure=GROSS_EXPOSURE,
                net_market_exposure=GROSS_EXPOSURE,
                currency="USD",
                amount_unit="USD_ABSOLUTE",
                analytical=True,
                validation_only=False,
                requested_scenario_count=None,
                observed_scenario_count=None,
                total_scenario_count=None,
                var_available=True,
                var_algorithm_id=ANALYTICAL_DELTA_NORMAL_VAR_FORMULA_ID,
                raw_var=raw_var,
                public_var=raw_var,
                var_boundary_loss=None,
                var_boundary_group_weight=None,
                var_cumulative_mass_before=None,
                var_cumulative_mass_after=None,
                es_available=raw_es is not None,
                es_algorithm_id=(None if raw_es is None else ANALYTICAL_DELTA_NORMAL_ES_FORMULA_ID),
                raw_es=raw_es,
                public_es=raw_es,
                es_consumed_tail_mass=None,
                es_effective_tail_count=None,
                es_boundary_loss=None,
                es_boundary_consumed_fraction=None,
                weight_normalization_id=None,
                original_weight_total=None,
                weight_normalization_factor=None,
                var_replication_mean=None,
                var_estimated_standard_error=None,
                var_interval_half_width=None,
                var_precision_tolerance=None,
                var_precision_status=None,
                es_replication_mean=None,
                es_estimated_standard_error=None,
                es_interval_half_width=None,
                es_precision_tolerance=None,
                es_precision_status=None,
                var_contribution_availability=ResultAvailability.AVAILABLE.value,
                es_contribution_availability=(
                    ResultAvailability.AVAILABLE.value
                    if raw_es is not None
                    else ResultAvailability.NOT_APPLICABLE.value
                ),
                tail_availability=ResultAvailability.NOT_APPLICABLE.value,
                model_result_status=ModelResultStatus.COMPLETED.value,
                fitted_model_id=fitted.fitted_model_id,
                return_snapshot_id=RETURN_SNAPSHOT_ID,
                portfolio_snapshot_id=PORTFOLIO_SNAPSHOT_ID,
                market_snapshot_id=MARKET_SNAPSHOT_ID,
                valuation_origin_id=VALUATION_ORIGIN_ID,
                scenario_set_id=None,
                valued_scenario_set_id=None,
            )
        )
    for (confidence, risk_measure), value in risk_values.items():
        for dimension, member, group, contribution in (
            ("POSITION", "risk-a", "CORE", value),
            ("CASH", "USD_CASH", "CASH", 0.0),
            ("SECTOR", "CORE", "CORE", value),
        ):
            contributions.append(
                ContributionRow(
                    calculation_id=calculation_id,
                    attempt_id=attempt_id,
                    model_id=fitted.descriptor.model_id,
                    evaluation_method=EvaluationMethod.ANALYTICAL.value,
                    confidence_level=confidence,
                    risk_measure=risk_measure,
                    aggregation_dimension=dimension,
                    member_id=member,
                    group_id=group,
                    contribution_method="ANALYTICAL_EULER",
                    contribution_algorithm_id=(ANALYTICAL_EULER_DELTA_NORMAL_CONTRIBUTION_ID),
                    signed_loss_contribution=contribution,
                    raw_portfolio_risk=value,
                    reconciliation_tolerance=1e-10,
                    currency="USD",
                    amount_unit="USD_ABSOLUTE",
                    fitted_model_id=fitted.fitted_model_id,
                    portfolio_snapshot_id=PORTFOLIO_SNAPSHOT_ID,
                    valuation_origin_id=VALUATION_ORIGIN_ID,
                )
            )
    return RiskArtifactBundle(
        model_result=build_model_result_artifact(
            calculation_id=calculation_id,
            attempt_id=attempt_id,
            model_family=ModelFamily.DELTA_NORMAL,
            model_id=fitted.descriptor.model_id,
            fitted_model_id=fitted.fitted_model_id,
            evaluation_method=EvaluationMethod.ANALYTICAL,
            model_result_status=ModelResultStatus.COMPLETED,
        ),
        risk_summary_rows=tuple(summaries),
        contribution_rows=tuple(contributions),
    )


@pytest.fixture(scope="module")
def dual_method_context() -> _DualMethodContext:
    calculation = _calculation()
    attempt = _attempt(calculation.calculation_id)
    fitted, plan = _fitted_and_plan()
    analytical = _analytical_bundle(calculation.calculation_id, attempt.attempt_id, fitted)
    normal = _normal_bundle(calculation.calculation_id, attempt.attempt_id, fitted, plan)
    envelope = FinancialResultEnvelope(attempt, {"risk_artifacts": "AVAILABLE"})
    package = build_risk_sealed_package(
        calculation=calculation,
        attempt=attempt,
        result_envelope=envelope,
        bundles=(analytical, normal),
    )
    return _DualMethodContext(calculation, attempt, analytical, normal, package)


def _sha256_id(content: bytes) -> str:
    return f"sha256-{sha256(content).hexdigest()}"


def _resign(package: SealedPackage, overrides: dict[str, bytes]) -> SealedPackage:
    files = {artifact.relative_path: artifact.content for artifact in package.files}
    files.update(overrides)
    hashed = {
        path: content
        for path, content in files.items()
        if path not in {CHECKSUM_MANIFEST_PATH, SEAL_PATH}
    }
    lines = tuple(
        f"{sha256(content).hexdigest()}  {path}" for path, content in sorted(hashed.items())
    )
    checksum_content = ("\n".join(lines) + "\n").encode()
    calculation_hash = _sha256_id(files[CALCULATION_MANIFEST_PATH])
    attempt_hash = _sha256_id(files[ATTEMPT_MANIFEST_PATH])
    checksum_hash = _sha256_id(checksum_content)
    seal_content = canonical_json_bytes(
        {
            "attempt_id": package.attempt_id,
            "attempt_manifest_hash": attempt_hash,
            "attempt_status": package.attempt_status.value,
            "calculation_id": package.calculation_id,
            "calculation_manifest_hash": calculation_hash,
            "checksum_manifest_hash": checksum_hash,
            "schema_catalog": [
                {"schema_name": name, "schema_version": version}
                for name, version in package.schema_catalog
            ],
            "seal_version": package.seal_version,
        }
    )
    files[CHECKSUM_MANIFEST_PATH] = checksum_content
    files[SEAL_PATH] = seal_content
    return replace(
        package,
        files=tuple(ArtifactFile(path, content) for path, content in sorted(files.items())),
        checksum_lines=lines,
        checksum_manifest_hash=checksum_hash,
        calculation_manifest_hash=calculation_hash,
        attempt_manifest_hash=attempt_hash,
    )


def _diagnostics_payload(
    context: _DualMethodContext,
) -> tuple[ArtifactFile, dict[str, Any]]:
    target = next(
        artifact
        for artifact in context.package.files
        if artifact.relative_path.endswith("/NORMAL_MONTE_CARLO_VALIDATION/diagnostics.v1.json")
    )
    return target, cast(dict[str, Any], json.loads(target.content))


def _rebind_stream_plan(payload: dict[str, Any], plan: dict[str, Any]) -> None:
    identity = {key: value for key, value in plan.items() if key != "stream_plan_id"}
    stream_plan_id = canonical_sha256_id(identity)
    plan["stream_plan_id"] = stream_plan_id
    payload["stream_plan_id"] = stream_plan_id
    payload["stream_plan_canonical_json"] = canonical_json(plan)


def test_v2_projection_reuses_exact_v1_stream_weight_and_precision_validation(
    dual_method_context: _DualMethodContext,
) -> None:
    _, source = _diagnostics_payload(dual_method_context)
    common = {
        "calculation_id": cast(str, source["calculation_id"]),
        "attempt_id": cast(str, source["attempt_id"]),
        "model_id": cast(str, source["model_id"]),
        "fitted_model_id": cast(str, source["fitted_model_id"]),
    }
    assert (
        _validate_normal_mc_diagnostics_projection(source, **common).stream_plan_id
        == (source["stream_plan_id"])
    )

    precision_tamper = cast(dict[str, Any], json.loads(canonical_json_bytes(source)))
    cast(list[dict[str, Any]], precision_tamper["precision_evidence"])[0]["replication_mean"] += 1.0
    with pytest.raises(RiskArtifactError):
        _validate_normal_mc_diagnostics_projection(precision_tamper, **common)

    stream_tamper = cast(dict[str, Any], json.loads(canonical_json_bytes(source)))
    plan = cast(dict[str, Any], json.loads(stream_tamper["stream_plan_canonical_json"]))
    plan["root_seed"] = cast(int, plan["root_seed"]) + 1
    _rebind_stream_plan(stream_tamper, plan)
    with pytest.raises(RiskArtifactError):
        _validate_normal_mc_diagnostics_projection(stream_tamper, **common)


def test_d119_evaluation_namespaces_allow_same_model_methods_and_roundtrip_full_evidence(
    dual_method_context: _DualMethodContext,
) -> None:
    validated = validate_risk_artifact_package(dual_method_context.package)
    paths = {artifact.relative_path for artifact in validated.package.files}
    model_id = dual_method_context.analytical_bundle.model_result.model_id
    base = f"models/delta-normal/{model_id}/evaluations"

    assert f"{base}/ANALYTICAL/model-result.v1.json" in paths
    assert f"{base}/NORMAL_MONTE_CARLO_VALIDATION/model-result.v1.json" in paths
    assert f"{base}/NORMAL_MONTE_CARLO_VALIDATION/diagnostics.v1.json" in paths
    assert len(validated.bundles) == 2
    by_method = {bundle.model_result.evaluation_method: bundle for bundle in validated.bundles}
    normal = by_method[EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION]
    diagnostics = cast(NormalMCDiagnosticsArtifact, normal.normal_mc_diagnostics)

    assert diagnostics == dual_method_context.normal_bundle.normal_mc_diagnostics
    assert len(diagnostics.stream_evidence) == 20
    assert len(diagnostics.precision_evidence) == 5
    assert all(row.replication_estimates is not None for row in diagnostics.precision_evidence)
    assert all(len(row.replication_scenario_counts) == 20 for row in diagnostics.precision_evidence)
    assert normal.risk_summary_rows == dual_method_context.normal_bundle.risk_summary_rows
    assert normal.risk_summary_rows[0].var_replication_estimates == (
        diagnostics.precision_evidence[0].replication_estimates
    )


def test_resigned_precision_tampering_is_recomputed_and_rejected(
    dual_method_context: _DualMethodContext,
) -> None:
    target = next(
        artifact
        for artifact in dual_method_context.package.files
        if artifact.relative_path.endswith("/NORMAL_MONTE_CARLO_VALIDATION/diagnostics.v1.json")
    )
    payload = json.loads(target.content)
    payload["precision_evidence"][0]["replication_estimates"][0] += 1.0
    resigned = _resign(
        dual_method_context.package,
        {target.relative_path: canonical_json_bytes(payload)},
    )

    with pytest.raises(RiskArtifactError, match="RISK_ARTIFACT_PRECISION_INVALID"):
        validate_risk_artifact_package(resigned)


def test_resigned_self_hashed_plan_with_wrong_replication_constant_is_rejected(
    dual_method_context: _DualMethodContext,
) -> None:
    target, payload = _diagnostics_payload(dual_method_context)
    plan = cast(dict[str, Any], json.loads(payload["stream_plan_canonical_json"]))
    plan["replication_count"] = 999
    _rebind_stream_plan(payload, plan)
    resigned = _resign(
        dual_method_context.package,
        {target.relative_path: canonical_json_bytes(payload)},
    )

    with pytest.raises(RiskArtifactError, match="RISK_ARTIFACT_DIAGNOSTICS_INVALID"):
        validate_risk_artifact_package(resigned)


def test_resigned_mixed_root_stream_evidence_is_rejected(
    dual_method_context: _DualMethodContext,
) -> None:
    target, payload = _diagnostics_payload(dual_method_context)
    payload["stream_evidence"][1]["stream"]["root_seed"] += 1
    resigned = _resign(
        dual_method_context.package,
        {target.relative_path: canonical_json_bytes(payload)},
    )

    with pytest.raises(RiskArtifactError, match="RISK_ARTIFACT_DIAGNOSTICS_INVALID"):
        validate_risk_artifact_package(resigned)


def test_resigned_internally_balanced_but_noncanonical_allocation_is_rejected(
    dual_method_context: _DualMethodContext,
) -> None:
    target, payload = _diagnostics_payload(dual_method_context)
    plan = cast(dict[str, Any], json.loads(payload["stream_plan_canonical_json"]))
    weight = payload["weight_evidence"]
    for index, count in ((0, 501), (1, 499)):
        replication_id = f"rep-{index:04d}"
        scenario_range = [
            f"{replication_id}/scenario-{0:08d}",
            f"{replication_id}/scenario-{count - 1:08d}",
        ]
        plan_replication = plan["replications"][index]
        plan_replication["scenario_count"] = count
        plan_replication["scenario_id_range"] = scenario_range
        plan_replication["replication_scenario_weight"] = 1.0 / count
        stream_row = payload["stream_evidence"][index]
        stream_row["scenario_id_range"] = scenario_range
        stream_row["stream"]["replication_scenario_count"] = count
        stream_row["stream"]["scenario_index_range"] = [0, count - 1]
        stream_row["stream"]["scenario_id_range"] = scenario_range
        weight["replication_scenario_counts"][index] = count
        weight["replication_weights"][index] = 1.0 / count
        weight["scenario_id_ranges"][index] = scenario_range
    _rebind_stream_plan(payload, plan)
    resigned = _resign(
        dual_method_context.package,
        {target.relative_path: canonical_json_bytes(payload)},
    )

    with pytest.raises(RiskArtifactError, match="RISK_ARTIFACT_DIAGNOSTICS_INVALID"):
        validate_risk_artifact_package(resigned)


def test_resigned_cross_replication_semantic_child_divergence_is_rejected(
    dual_method_context: _DualMethodContext,
) -> None:
    target, payload = _diagnostics_payload(dual_method_context)
    plan = cast(dict[str, Any], json.loads(payload["stream_plan_canonical_json"]))
    stream_payload = payload["stream_evidence"][1]["stream"]
    raw_key = stream_payload["semantic_key"]
    divergent_key = SemanticStreamKey(
        calculation_schema_version=raw_key["calculation_schema_version"],
        child_calculation_id="sha256-" + "9" * 64,
        evaluation_method=EvaluationMethod(raw_key["evaluation_method"]),
        forecast_session=date.fromisoformat(raw_key["forecast_session"]),
        model_family=ModelFamily(raw_key["model_family"]),
        purpose=StreamPurpose(raw_key["purpose"]),
        replication_index=raw_key["replication_index"],
        stream_schema_version=raw_key["stream_schema_version"],
        target_session=date.fromisoformat(raw_key["target_session"]),
    )
    divergent_stream = derive_stream_evidence(
        key=divergent_key,
        root_seed=stream_payload["root_seed"],
        replication_scenario_count=stream_payload["replication_scenario_count"],
    )
    payload["stream_evidence"][1]["stream"] = divergent_stream.canonical_payload()
    plan["replications"][1]["semantic_key"] = divergent_key.canonical_payload()
    _rebind_stream_plan(payload, plan)
    resigned = _resign(
        dual_method_context.package,
        {target.relative_path: canonical_json_bytes(payload)},
    )

    with pytest.raises(RiskArtifactError, match="RISK_ARTIFACT_DIAGNOSTICS_INVALID"):
        validate_risk_artifact_package(resigned)


def test_diagnostics_public_schema_closes_all_nested_reproduction_evidence() -> None:
    repository = Path(__file__).resolve().parents[3]
    schema = json.loads((repository / "schemas" / "diagnostics.v1.schema.json").read_bytes())
    definitions = schema["$defs"]

    assert schema["properties"]["stream_evidence"]["items"] == {
        "$ref": "#/$defs/replicationGenerationEvidence"
    }
    assert schema["properties"]["precision_evidence"]["items"] == {
        "$ref": "#/$defs/precisionEvidence"
    }
    assert schema["properties"]["weight_evidence"] == {"$ref": "#/$defs/weightEvidence"}
    for name in (
        "semanticKey",
        "semanticStreamEvidence",
        "replicationGenerationEvidence",
        "weightEvidence",
        "precisionTolerance",
        "precisionEvidence",
    ):
        definition = definitions[name]
        assert definition["additionalProperties"] is False
        assert set(definition["required"]) == set(definition["properties"])


def test_failed_attempts_cannot_build_or_read_model_artifacts(
    dual_method_context: _DualMethodContext,
) -> None:
    created = datetime(2026, 8, 7, 21, tzinfo=UTC)
    failed = AttemptRecord.create(
        dual_method_context.calculation.calculation_id,
        "223e4567-e89b-42d3-a456-426614174000",
        created,
    )
    failed = failed.transition(AttemptStatus.RUNNING, created + timedelta(seconds=1))
    failed = failed.transition(AttemptStatus.FAILED, created + timedelta(seconds=2))
    envelope = FinancialResultEnvelope(
        failed,
        {},
        failure_code=FailureCode("ONE_MODEL_FAILED"),
    )

    with pytest.raises(RiskArtifactError, match="RISK_ARTIFACT_RESULT_UNAVAILABLE"):
        build_risk_sealed_package(
            calculation=dual_method_context.calculation,
            attempt=failed,
            result_envelope=envelope,
            bundles=(dual_method_context.analytical_bundle,),
        )

    model_artifacts = {
        artifact.relative_path: artifact.content
        for artifact in dual_method_context.package.files
        if artifact.relative_path.startswith("models/")
    }
    forged = build_sealed_package(
        dual_method_context.calculation,
        failed,
        envelope,
        model_artifacts,
        dict(dual_method_context.package.schema_catalog),
    )
    with pytest.raises(RiskArtifactError, match="RISK_ARTIFACT_RESULT_UNAVAILABLE"):
        validate_risk_artifact_package(forged)


def test_correctly_resigned_cross_package_model_lineage_is_rejected(
    dual_method_context: _DualMethodContext,
) -> None:
    target = next(
        artifact
        for artifact in dual_method_context.package.files
        if artifact.relative_path.endswith("/ANALYTICAL/model-result.v1.json")
    )
    payload = json.loads(target.content)
    payload["calculation_id"] = "sha256-" + "9" * 64
    payload["attempt_id"] = "323e4567-e89b-42d3-a456-426614174000"
    resigned = _resign(
        dual_method_context.package,
        {target.relative_path: canonical_json_bytes(payload)},
    )

    with pytest.raises(RiskArtifactError, match="RISK_ARTIFACT_LINEAGE_MISMATCH"):
        validate_risk_artifact_package(resigned)
