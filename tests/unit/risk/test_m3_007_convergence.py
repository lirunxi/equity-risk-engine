"""Fast deterministic M3-007 convergence-assessor tests."""

from __future__ import annotations

from dataclasses import replace

import pytest

from equity_risk_engine.risk.analytical import (
    AnalyticalCovarianceInput,
    calculate_analytical_delta_normal,
)
from equity_risk_engine.risk.convergence import (
    ACCEPTED_FALSE_FAILURE_RATIONALE,
    NORMAL_MC_ANALYTICAL_CONVERGENCE_ID,
    NORMAL_MC_CONVERGENCE_COUNT_LADDER,
    NORMAL_MC_CONVERGENCE_STATISTIC_GRID,
    ConvergenceCellEvidence,
    ConvergencePortfolio,
    ConvergenceStatisticObservation,
    NormalMCConvergenceError,
    NormalMCConvergenceInput,
    RelativeErrorStatus,
    assess_normal_mc_convergence,
    classify_relative_error,
    convergence_cell_identity,
)
from equity_risk_engine.risk.covariance import (
    COVARIANCE_HEALTH_POLICY_ID,
    LEDOIT_WOLF_SCALED_IDENTITY_ID,
)
from equity_risk_engine.risk.precision import PrecisionStatisticKind, PrecisionStatus
from equity_risk_engine.simulation.normal_mc import allocate_normal_mc_scenarios
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput

FIXTURE_ID = "m3-007-unit-fixture-v1"
PORTFOLIO_ID = "sha256-" + "1" * 64
ORIGIN_ID = "sha256-" + "2" * 64


def _evidence(
    covariance_values: tuple[tuple[float, ...], ...] = (
        (0.00000004, 0.0000000105),
        (0.0000000105, 0.0000000225),
    ),
) -> NormalMCConvergenceInput:
    factors = ("factor-a", "factor-b")
    exposures = (600_000_000.0, 400_000_000.0)
    covariance = AnalyticalCovarianceInput(
        covariance=covariance_values,
        estimator_id=LEDOIT_WOLF_SCALED_IDENTITY_ID,
        matrix_health_policy_id=COVARIANCE_HEALTH_POLICY_ID,
    )
    analytical = calculate_analytical_delta_normal(
        AnalyticalExposureInput(
            portfolio_snapshot_id=PORTFOLIO_ID,
            valuation_policy_id="unit-valuation-v1",
            currency="USD",
            current_value=1_000_000_000.0,
            ordered_risk_factor_ids=factors,
            signed_dollar_exposures=exposures,
        ),
        covariance,
        model_id="model-unit-v1",
        fitted_model_id="fitted-model-unit-v1",
    )
    analytical_values = tuple(row.public_value for row in analytical.measures)
    cells = tuple(
        ConvergenceCellEvidence(
            scenario_count=count,
            root_seed=42,
            input_content_id=convergence_cell_identity(
                fixture_id=FIXTURE_ID,
                scenario_count=count,
                identity_kind="input_content",
            ),
            calculation_id=convergence_cell_identity(
                fixture_id=FIXTURE_ID,
                scenario_count=count,
                identity_kind="calculation",
            ),
            child_calculation_id=convergence_cell_identity(
                fixture_id=FIXTURE_ID,
                scenario_count=count,
                identity_kind="child_calculation",
            ),
            ordered_risk_factor_ids=factors,
            replication_scenario_counts=allocate_normal_mc_scenarios(count),
            statistics=tuple(
                ConvergenceStatisticObservation(
                    statistic_kind=kind,
                    confidence_level=confidence,
                    observed_value=analytical_values[index],
                    estimated_full_sample_standard_error=10.0,
                    interval_half_width=(100.0, 60.0, 40.0)[cell_index],
                    precision_status=PrecisionStatus.PRECISION_PASS,
                )
                for index, (kind, confidence) in enumerate(NORMAL_MC_CONVERGENCE_STATISTIC_GRID)
            ),
        )
        for cell_index, count in enumerate(NORMAL_MC_CONVERGENCE_COUNT_LADDER)
    )
    return NormalMCConvergenceInput(
        algorithm_id=NORMAL_MC_ANALYTICAL_CONVERGENCE_ID,
        fixture_id=FIXTURE_ID,
        fixture_version="1.0",
        root_seed=42,
        portfolio=ConvergencePortfolio(
            portfolio_snapshot_id=PORTFOLIO_ID,
            valuation_origin_id=ORIGIN_ID,
            ordered_risk_factor_ids=factors,
            signed_dollar_exposures=exposures,
            current_value=1_000_000_000.0,
            gross_market_exposure=1_000_000_000.0,
        ),
        covariance=covariance,
        analytical=analytical,
        cells=cells,
        final_sample_mean=(0.0, 0.0),
        final_sample_covariance=covariance.covariance,
        accepted_false_failure_rationale=ACCEPTED_FALSE_FAILURE_RATIONALE,
    )


def test_relative_error_classifier_has_explicit_pass_fail_and_not_applicable_states() -> None:
    passed = classify_relative_error(
        statistic_kind=PrecisionStatisticKind.VAR,
        analytical_value=200_000.0,
        observed_value=202_000.0,
        gross_market_exposure=1_000_000_000.0,
    )
    failed = classify_relative_error(
        statistic_kind=PrecisionStatisticKind.ES,
        analytical_value=300_000.0,
        observed_value=309_000.0,
        gross_market_exposure=1_000_000_000.0,
    )
    below = classify_relative_error(
        statistic_kind=PrecisionStatisticKind.ES,
        analytical_value=199_999.0,
        observed_value=1.0,
        gross_market_exposure=1_000_000_000.0,
    )

    assert passed.status is RelativeErrorStatus.PASS
    assert passed.relative_error == 0.01
    assert failed.status is RelativeErrorStatus.FAIL
    assert failed.relative_error == 0.03
    assert below.status is RelativeErrorStatus.NOT_APPLICABLE_BELOW_MATERIALITY
    assert below.relative_error is None


def test_exact_ladder_assessment_passes_and_replays_identically() -> None:
    evidence = _evidence()
    first = assess_normal_mc_convergence(evidence)
    replay = assess_normal_mc_convergence(evidence)

    assert first == replay
    assert first.evidence_hash.startswith("sha256-")
    assert first.precision_improvement_gate.final_smaller_count == 5
    assert first.precision_improvement_gate.median_final_to_small_ratio == 0.4
    assert all(row.absolute_gate_passed for row in first.statistic_gates)
    assert all(
        row.relative_error_status is RelativeErrorStatus.PASS for row in first.statistic_gates
    )


def test_wrong_ladder_identity_order_and_nonfinite_values_fail_closed() -> None:
    evidence = _evidence()
    with pytest.raises(NormalMCConvergenceError, match="NORMAL_MC_CONVERGENCE_LADDER_INVALID"):
        assess_normal_mc_convergence(replace(evidence, cells=evidence.cells[::-1]))

    wrong_identity = replace(evidence.cells[0], calculation_id="sha256-" + "f" * 64)
    with pytest.raises(NormalMCConvergenceError, match="NORMAL_MC_CONVERGENCE_CELL_INVALID"):
        assess_normal_mc_convergence(replace(evidence, cells=(wrong_identity, *evidence.cells[1:])))

    reversed_statistics = replace(evidence.cells[0], statistics=evidence.cells[0].statistics[::-1])
    with pytest.raises(NormalMCConvergenceError, match="NORMAL_MC_CONVERGENCE_CELL_INVALID"):
        assess_normal_mc_convergence(
            replace(evidence, cells=(reversed_statistics, *evidence.cells[1:]))
        )

    nonfinite = replace(evidence.cells[0].statistics[0], observed_value=float("nan"))
    changed_cell = replace(
        evidence.cells[0], statistics=(nonfinite, *evidence.cells[0].statistics[1:])
    )
    with pytest.raises(NormalMCConvergenceError, match="NORMAL_MC_CONVERGENCE_NUMERICAL_INVALID"):
        assess_normal_mc_convergence(replace(evidence, cells=(changed_cell, *evidence.cells[1:])))

    forged_measure = replace(
        evidence.analytical.measures[0],
        public_value=evidence.analytical.measures[0].public_value + 1.0,
    )
    forged_analytical = replace(
        evidence.analytical,
        measures=(forged_measure, *evidence.analytical.measures[1:]),
    )
    with pytest.raises(NormalMCConvergenceError, match="NORMAL_MC_CONVERGENCE_ANALYTICAL_INVALID"):
        assess_normal_mc_convergence(replace(evidence, analytical=forged_analytical))


def test_precision_absolute_moment_covariance_and_improvement_gates_fail_closed() -> None:
    evidence = _evidence()
    bad_precision = replace(
        evidence.cells[1].statistics[0],
        precision_status=PrecisionStatus.INTERVAL_TOO_WIDE,
    )
    precision_cell = replace(
        evidence.cells[1], statistics=(bad_precision, *evidence.cells[1].statistics[1:])
    )
    with pytest.raises(NormalMCConvergenceError, match="NORMAL_MC_CONVERGENCE_GATE_FAILED"):
        assess_normal_mc_convergence(
            replace(evidence, cells=(evidence.cells[0], precision_cell, evidence.cells[2]))
        )

    bad_absolute = replace(
        evidence.cells[-1].statistics[0],
        observed_value=evidence.cells[-1].statistics[0].observed_value + 31.0,
    )
    absolute_cell = replace(
        evidence.cells[-1], statistics=(bad_absolute, *evidence.cells[-1].statistics[1:])
    )
    with pytest.raises(NormalMCConvergenceError, match="NORMAL_MC_CONVERGENCE_GATE_FAILED"):
        assess_normal_mc_convergence(replace(evidence, cells=(*evidence.cells[:-1], absolute_cell)))

    with pytest.raises(NormalMCConvergenceError, match="NORMAL_MC_CONVERGENCE_GATE_FAILED"):
        assess_normal_mc_convergence(replace(evidence, final_sample_mean=(0.01, 0.0)))
    with pytest.raises(NormalMCConvergenceError, match="NORMAL_MC_CONVERGENCE_GATE_FAILED"):
        assess_normal_mc_convergence(
            replace(evidence, final_sample_covariance=((1.0, 0.0), (0.0, 1.0)))
        )

    wide_final = replace(
        evidence.cells[-1],
        statistics=tuple(
            replace(row, interval_half_width=60.0) for row in evidence.cells[-1].statistics
        ),
    )
    with pytest.raises(NormalMCConvergenceError, match="NORMAL_MC_CONVERGENCE_GATE_FAILED"):
        assess_normal_mc_convergence(replace(evidence, cells=(*evidence.cells[:-1], wide_final)))


def test_below_materiality_only_disables_relative_gate() -> None:
    evidence = _evidence(
        covariance_values=(
            (0.0000000004, 0.000000000105),
            (0.000000000105, 0.000000000225),
        )
    )

    assessment = assess_normal_mc_convergence(evidence)
    assert (
        assessment.statistic_gates[0].relative_error_status
        is RelativeErrorStatus.NOT_APPLICABLE_BELOW_MATERIALITY
    )
    assert assessment.statistic_gates[0].absolute_gate_passed

    matching_observation = evidence.cells[-1].statistics[0]
    large_absolute = replace(
        matching_observation,
        observed_value=matching_observation.observed_value + 31.0,
    )
    absolute_cell = replace(
        evidence.cells[-1],
        statistics=(large_absolute, *evidence.cells[-1].statistics[1:]),
    )
    with pytest.raises(NormalMCConvergenceError, match="NORMAL_MC_CONVERGENCE_GATE_FAILED"):
        assess_normal_mc_convergence(replace(evidence, cells=(*evidence.cells[:-1], absolute_cell)))

    failed_precision = replace(
        matching_observation,
        precision_status=PrecisionStatus.INTERVAL_TOO_WIDE,
    )
    precision_cell = replace(
        evidence.cells[-1],
        statistics=(failed_precision, *evidence.cells[-1].statistics[1:]),
    )
    with pytest.raises(NormalMCConvergenceError, match="NORMAL_MC_CONVERGENCE_GATE_FAILED"):
        assess_normal_mc_convergence(
            replace(evidence, cells=(*evidence.cells[:-1], precision_cell))
        )
