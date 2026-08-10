"""M3-006 replicated precision formulas, status precedence, and common tails."""

from __future__ import annotations

import math

import pytest

from equity_risk_engine.models.contracts import ScenarioProfile
from equity_risk_engine.risk.normal_mc import (
    NormalMCRiskError,
    NormalMCRiskOutcomeStatus,
    calculate_normal_mc_risk,
)
from equity_risk_engine.risk.precision import (
    STUDENT_T_CRITICAL_0_975_DF19,
    NormalMCPrecisionError,
    PrecisionStatisticKind,
    PrecisionStatus,
    ReplicatedPrecisionResult,
    calculate_replicated_precision,
)
from equity_risk_engine.valuation.normal_mc import (
    NormalMCValuedScenario,
    NormalMCValuedScenarioSet,
)


def _precision(
    *,
    kind: PrecisionStatisticKind = PrecisionStatisticKind.VAR,
    confidence: float = 0.99,
    pooled: float = 100.0,
    estimates: tuple[float, ...] = (100.0,) * 20,
    counts: tuple[int, ...] = (5_000,) * 20,
    gross: float = 1_000.0,
) -> ReplicatedPrecisionResult:
    return calculate_replicated_precision(
        statistic_kind=kind,
        confidence_level=confidence,
        pooled_estimate=pooled,
        replication_estimates=estimates,
        replication_scenario_counts=counts,
        gross_market_exposure=gross,
    )


def test_hand_replication_mean_denominator_19_se_interval_relative_se_and_tolerance() -> None:
    estimates = tuple(float(value) for value in range(1, 21))
    result = calculate_replicated_precision(
        statistic_kind=PrecisionStatisticKind.VAR,
        confidence_level=0.95,
        pooled_estimate=10.5,
        replication_estimates=estimates,
        replication_scenario_counts=(5_000,) * 20,
        gross_market_exposure=10_000.0,
    )
    expected_std = math.sqrt(35.0)
    expected_se = expected_std / math.sqrt(20.0)
    expected_half_width = STUDENT_T_CRITICAL_0_975_DF19 * expected_se
    assert result.replication_mean == 10.5
    assert result.sample_standard_deviation == expected_std
    assert result.full_sample_standard_error == expected_se
    assert result.student_t_critical == STUDENT_T_CRITICAL_0_975_DF19
    assert result.interval_half_width == expected_half_width
    assert result.confidence_interval == (
        10.5 - expected_half_width,
        10.5 + expected_half_width,
    )
    assert result.relative_standard_error == expected_se / 10.5
    assert result.pooled_minus_replication_mean == 0.0
    assert result.tolerance is not None
    assert result.tolerance.pooled_relative_component == 0.21
    assert result.tolerance.gross_exposure_component == 1.0
    assert result.tolerance.one_usd_floor_component == 1.0
    assert result.tolerance.final_tolerance == 1.0
    assert result.precision_status is PrecisionStatus.INTERVAL_TOO_WIDE


def test_es_tolerance_components_and_exact_precision_pass() -> None:
    result = calculate_replicated_precision(
        statistic_kind=PrecisionStatisticKind.ES,
        confidence_level=0.975,
        pooled_estimate=100.0,
        replication_estimates=(100.0,) * 20,
        replication_scenario_counts=(5_000,) * 20,
        gross_market_exposure=30_000.0,
    )
    assert result.tolerance is not None
    assert result.tolerance.pooled_relative_component == 5.0
    assert result.tolerance.gross_exposure_component == 6.0
    assert result.tolerance.final_tolerance == 6.0
    assert result.sample_standard_deviation == 0.0
    assert result.full_sample_standard_error == 0.0
    assert result.interval_half_width == 0.0
    assert result.precision_status is PrecisionStatus.PRECISION_PASS


def test_all_five_precision_statuses_and_precedence() -> None:
    nonfinite = _precision(
        pooled=math.nan,
        estimates=(0.0, 1000.0) * 10,
        counts=(500,) * 20,
    )
    assert nonfinite.precision_status is PrecisionStatus.NONFINITE
    assert nonfinite.nonfinite_fields == ("pooled_estimate",)

    insufficient = _precision(
        estimates=(0.0, 1000.0) * 10,
        counts=(1_999,) * 20,
    )
    assert insufficient.precision_status is PrecisionStatus.INSUFFICIENT_REPLICATION_TAIL
    assert min(insufficient.expected_tail_counts) < 20.0

    wide = _precision(estimates=(0.0, 1000.0) * 10)
    assert wide.precision_status is PrecisionStatus.INTERVAL_TOO_WIDE

    mismatch = _precision(pooled=200.0, estimates=(100.0,) * 20)
    assert mismatch.precision_status is PrecisionStatus.POOLED_REPLICATION_MISMATCH
    assert mismatch.absolute_pooled_mean_difference == 100.0

    passed = _precision()
    assert passed.precision_status is PrecisionStatus.PRECISION_PASS


def test_expected_tail_boundary_is_inclusive_and_count_never_auto_increases() -> None:
    at_boundary = _precision(counts=(2_000,) * 20)
    below = _precision(counts=(1_999,) * 20)
    assert min(at_boundary.expected_tail_counts) >= 20.0
    assert at_boundary.precision_status is PrecisionStatus.PRECISION_PASS
    assert below.precision_status is PrecisionStatus.INSUFFICIENT_REPLICATION_TAIL
    assert below.replication_scenario_counts == (1_999,) * 20


def test_structural_inputs_fail_typed_and_zero_mean_relative_se_is_explicit() -> None:
    with pytest.raises(NormalMCPrecisionError, match="NORMAL_MC_PRECISION_REPLICATIONS_INVALID"):
        calculate_replicated_precision(
            statistic_kind=PrecisionStatisticKind.VAR,
            confidence_level=0.99,
            pooled_estimate=1.0,
            replication_estimates=(1.0,) * 19,
            replication_scenario_counts=(5_000,) * 20,
            gross_market_exposure=1.0,
        )
    zero = _precision(pooled=0.0, estimates=(0.0,) * 20)
    assert zero.relative_standard_error == 0.0
    assert zero.relative_standard_error_denominator is None


def _valued_fixture(
    *,
    profile: ScenarioProfile,
) -> NormalMCValuedScenarioSet:
    total = 10_000 if profile is ScenarioProfile.DEVELOPMENT else 100_000
    count = total // 20
    pooled_weight = 1.0 / total
    replication_weight = 1.0 / count
    rows: list[NormalMCValuedScenario] = []
    for replication in range(20):
        for within in range(count):
            # Every replication has the exact same 5,000-point empirical distribution.
            # The resulting replicated standard error is therefore deterministically zero.
            loss = float((within % 100) - 50) / 10.0
            rows.append(
                NormalMCValuedScenario(
                    scenario_id=f"rep-{replication:04d}/scenario-{within:08d}",
                    replication_index=replication,
                    within_replication_index=within,
                    pooled_weight=pooled_weight,
                    replication_weight=replication_weight,
                    scenario_vector_id=f"vector-{replication}-{within}",
                    scenario_valuation_id=f"valuation-{replication}-{within}",
                    signed_portfolio_pnl=-loss,
                    portfolio_loss=loss,
                    holdings=(),
                    holding_pnl_sum=-loss,
                    holding_pnl_absolute_scale=abs(loss),
                    pnl_reconciliation_tolerance=1e-12,
                )
            )
    return NormalMCValuedScenarioSet(
        market_scenario_set_id="sha256-" + "1" * 64,
        stream_plan_id="sha256-" + "2" * 64,
        valuation_origin_id="sha256-" + "3" * 64,
        portfolio_snapshot_id="sha256-" + "4" * 64,
        ordered_risk_factor_ids=("risk-a",),
        gross_market_exposure=1_000.0,
        scenarios=tuple(rows),
        valued_scenario_set_id="sha256-" + "5" * 64,
    )


def test_development_common_tails_retain_boundaries_but_warn_for_expected_tail() -> None:
    result = calculate_normal_mc_risk(
        valued_scenarios=_valued_fixture(profile=ScenarioProfile.DEVELOPMENT),
        scenario_profile=ScenarioProfile.DEVELOPMENT,
    )
    assert result.outcome_status is NormalMCRiskOutcomeStatus.COMPLETED_WITH_WARNINGS
    assert result.warning_statuses == (PrecisionStatus.INSUFFICIENT_REPLICATION_TAIL,)
    assert len(result.statistics) == 5
    assert result.weight_evidence.pooled_weight == 1.0 / 10_000
    assert result.weight_evidence.replication_weights == (1.0 / 500,) * 20
    assert all(
        row.precision.precision_status is PrecisionStatus.INSUFFICIENT_REPLICATION_TAIL
        for row in result.statistics
    )
    assert all(row.pooled_tail.canonical_payload()["boundary"] for row in result.statistics)


def test_fixed_daily_final_100000_fixture_passes_all_five_precision_gates() -> None:
    result = calculate_normal_mc_risk(
        valued_scenarios=_valued_fixture(profile=ScenarioProfile.DAILY_FINAL),
        scenario_profile=ScenarioProfile.DAILY_FINAL,
    )
    assert result.outcome_status is NormalMCRiskOutcomeStatus.COMPLETED
    assert result.warning_statuses == ()
    assert result.weight_evidence.total_scenario_count == 100_000
    assert result.weight_evidence.replication_scenario_counts == (5_000,) * 20
    assert result.weight_evidence.pooled_weight == 1.0 / 100_000
    assert result.weight_evidence.replication_weights == (1.0 / 5_000,) * 20
    assert result.weight_evidence.pooled_weight_total == 1.0
    assert result.weight_evidence.replication_weight_totals == (1.0,) * 20
    assert all(
        row.precision.precision_status is PrecisionStatus.PRECISION_PASS
        for row in result.statistics
    )
    es_rows = [row for row in result.statistics if row.statistic_kind is PrecisionStatisticKind.ES]
    assert [row.pooled_effective_full_equivalent_tail_count for row in es_rows] == pytest.approx(
        [2_500.0, 1_000.0],
        rel=0.0,
        abs=1e-9,
    )


def test_common_risk_rejects_profile_weight_order_and_nonfinite_losses() -> None:
    valued = _valued_fixture(profile=ScenarioProfile.DEVELOPMENT)
    with pytest.raises(NormalMCRiskError, match="NORMAL_MC_SCENARIO_PROFILE_INVALID"):
        calculate_normal_mc_risk(
            valued_scenarios=valued,
            scenario_profile=ScenarioProfile.DAILY_FINAL,
        )
    first = valued.scenarios[0]
    wrong = NormalMCValuedScenarioSet(
        market_scenario_set_id=valued.market_scenario_set_id,
        stream_plan_id=valued.stream_plan_id,
        valuation_origin_id=valued.valuation_origin_id,
        portfolio_snapshot_id=valued.portfolio_snapshot_id,
        ordered_risk_factor_ids=valued.ordered_risk_factor_ids,
        gross_market_exposure=valued.gross_market_exposure,
        scenarios=(
            NormalMCValuedScenario(
                scenario_id=first.scenario_id,
                replication_index=first.replication_index,
                within_replication_index=first.within_replication_index,
                pooled_weight=0.5,
                replication_weight=first.replication_weight,
                scenario_vector_id=first.scenario_vector_id,
                scenario_valuation_id=first.scenario_valuation_id,
                signed_portfolio_pnl=first.signed_portfolio_pnl,
                portfolio_loss=first.portfolio_loss,
                holdings=first.holdings,
                holding_pnl_sum=first.holding_pnl_sum,
                holding_pnl_absolute_scale=first.holding_pnl_absolute_scale,
                pnl_reconciliation_tolerance=first.pnl_reconciliation_tolerance,
            ),
            *valued.scenarios[1:],
        ),
        valued_scenario_set_id=valued.valued_scenario_set_id,
    )
    with pytest.raises(NormalMCRiskError, match="NORMAL_MC_VALUED_SCENARIO_INVALID"):
        calculate_normal_mc_risk(
            valued_scenarios=wrong,
            scenario_profile=ScenarioProfile.DEVELOPMENT,
        )
