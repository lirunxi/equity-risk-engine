"""M3-008 Historical Simulation tails and contribution evidence."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import date, timedelta

import pytest

from equity_risk_engine.domain.vocabulary import ResultAvailability
from equity_risk_engine.risk.contributions import (
    SCENARIO_ES_CONTRIBUTION_ALGORITHM_ID,
    SCENARIO_VAR_CONTRIBUTION_REASON,
    ScenarioContributionError,
    calculate_scenario_es_contributions,
)
from equity_risk_engine.risk.historical import calculate_historical_risk
from equity_risk_engine.risk.tails import (
    WEIGHTED_EMPIRICAL_INVERSE_CDF_ID,
    WEIGHTED_EXACT_TAIL_MASS_ES_ID,
)
from equity_risk_engine.valuation.historical import (
    HistoricalValuedHolding,
    HistoricalValuedScenario,
    HistoricalValuedScenarioSet,
)

SHA_1 = "sha256-" + "1" * 64
SHA_2 = "sha256-" + "2" * 64
SHA_3 = "sha256-" + "3" * 64
SHA_4 = "sha256-" + "4" * 64


def _valued_scenarios() -> HistoricalValuedScenarioSet:
    # The two equal worst-loss rows exercise proportional tied-boundary allocation.
    position_pnls = (
        (8.0, -3.0),
        (0.0, 0.0),
        (-12.0, 2.0),
        (-25.0, 5.0),
        (-23.0, 3.0),
    )
    start = date(2024, 1, 2)
    rows: list[HistoricalValuedScenario] = []
    for index, pnl_pair in enumerate(position_pnls):
        signed_pnl = math.fsum(pnl_pair)
        holdings = tuple(
            HistoricalValuedHolding(
                security_id=security_id,
                group_id=group_id,
                signed_pnl=pnl,
            )
            for security_id, group_id, pnl in zip(
                ("risk-a", "risk-b"),
                ("CORE", "HEDGE"),
                pnl_pair,
                strict=True,
            )
        )
        rows.append(
            HistoricalValuedScenario(
                scenario_id=f"historical/date-2024-01-{index + 2:02d}",
                source_date=start + timedelta(days=index),
                scenario_weight=0.2,
                scenario_vector_id=f"vector-{index}",
                scenario_valuation_id=f"valuation-{index}",
                initial_value=100.0,
                scenario_value=100.0 + signed_pnl,
                signed_portfolio_pnl=signed_pnl,
                portfolio_loss=-signed_pnl,
                holdings=holdings,
                holding_pnl_sum=signed_pnl,
                holding_pnl_absolute_scale=math.fsum(abs(value) for value in pnl_pair),
                pnl_reconciliation_tolerance=1e-12,
            )
        )
    return HistoricalValuedScenarioSet(
        market_scenario_set_id=SHA_1,
        model_id="historical-simulation-v1",
        fitted_model_id=SHA_2,
        return_snapshot_id=SHA_3,
        valuation_origin_id=SHA_4,
        portfolio_snapshot_id=SHA_1,
        market_snapshot_id=SHA_2,
        ordered_risk_factor_ids=("risk-a", "risk-b"),
        ordered_group_ids=("CORE", "HEDGE"),
        current_portfolio_value=100.0,
        gross_market_exposure=100.0,
        scenarios=tuple(rows),
        valued_scenario_set_id=SHA_3,
    )


def test_fixed_grid_uses_common_weighted_tails_and_explicit_var_na() -> None:
    result = calculate_historical_risk(valued_scenarios=_valued_scenarios())

    assert tuple(row.result.confidence_level for row in result.var_measures) == (
        0.95,
        0.975,
        0.99,
    )
    assert tuple(row.result.confidence_level for row in result.es_measures) == (0.975, 0.99)
    assert all(
        row.result.algorithm_id == WEIGHTED_EMPIRICAL_INVERSE_CDF_ID
        and row.contribution_availability is ResultAvailability.NOT_APPLICABLE
        and row.contribution_reason == SCENARIO_VAR_CONTRIBUTION_REASON
        for row in result.var_measures
    )
    assert all(
        row.result.algorithm_id == WEIGHTED_EXACT_TAIL_MASS_ES_ID
        and row.contributions.contribution_algorithm_id == SCENARIO_ES_CONTRIBUTION_ALGORITHM_ID
        and row.contribution_availability is ResultAvailability.AVAILABLE
        for row in result.es_measures
    )
    assert all(row.result.raw_var == 20.0 for row in result.var_measures)
    assert all(row.result.public_var == 20.0 for row in result.var_measures)
    assert all(row.result.raw_es == 20.0 for row in result.es_measures)
    assert all(row.result.public_es == 20.0 for row in result.es_measures)


def test_tied_tail_mass_and_signed_position_group_cash_contributions_reconcile() -> None:
    result = calculate_historical_risk(valued_scenarios=_valued_scenarios())

    for measure in result.es_measures:
        assert len(measure.tail_scenarios) == 2
        assert tuple(row.tail_rank for row in measure.tail_scenarios) == (1, 2)
        assert tuple(row.loss for row in measure.tail_scenarios) == (20.0, 20.0)
        assert all(
            row.selection_reason == "PROPORTIONAL_BOUNDARY_MASS" for row in measure.tail_scenarios
        )
        assert math.isclose(
            math.fsum(row.es_consumed_weight for row in measure.tail_scenarios),
            1.0 - measure.result.confidence_level,
            rel_tol=0.0,
            abs_tol=1e-15,
        )
        assert all(
            row.es_consumed_fraction == measure.result.tail_allocations[0].consumed_fraction
            for row in measure.tail_scenarios
        )
        contributions = measure.contributions
        by_position = {
            row.security_id: row.signed_loss_contribution
            for row in contributions.position_contributions
        }
        assert by_position == {"risk-a": 24.0, "risk-b": -4.0}
        assert contributions.cash_contribution.signed_loss_contribution == 0.0
        assert contributions.position_plus_cash_total == contributions.raw_es == 20.0
        assert contributions.group_total == contributions.raw_es
        assert {
            row.group_id: row.signed_loss_contribution for row in contributions.group_contributions
        } == {"CORE": 24.0, "HEDGE": -4.0}
        assert tuple(row.source_date for row in measure.tail_scenarios) == (
            date(2024, 1, 5),
            date(2024, 1, 6),
        )
        assert all(
            tuple(position.component_type for position in row.positions)
            == ("POSITION", "POSITION", "CASH")
            for row in measure.tail_scenarios
        )


def test_forged_expected_shortfall_evidence_fails_without_reselecting_a_tail() -> None:
    valued_scenarios = _valued_scenarios()
    expected_shortfall = (
        calculate_historical_risk(valued_scenarios=valued_scenarios).es_measures[0].result
    )
    first = expected_shortfall.tail_allocations[0]

    forged_results = (
        replace(
            expected_shortfall,
            tail_allocations=(
                replace(first, normalized_weight=first.normalized_weight + 0.01),
                *expected_shortfall.tail_allocations[1:],
            ),
        ),
        replace(
            expected_shortfall,
            tail_allocations=(
                replace(first, consumed_fraction=first.consumed_fraction + 0.01),
                *expected_shortfall.tail_allocations[1:],
            ),
        ),
        replace(
            expected_shortfall,
            tail_allocations=(
                replace(
                    first,
                    consumed_weight=first.consumed_weight * 0.5,
                    consumed_fraction=first.consumed_fraction * 0.5,
                ),
                *expected_shortfall.tail_allocations[1:],
            ),
        ),
        replace(expected_shortfall, raw_es=expected_shortfall.raw_es + 1.0),
        replace(expected_shortfall, public_es=expected_shortfall.public_es + 1.0),
    )

    for forged in forged_results:
        with pytest.raises(ScenarioContributionError, match="SCENARIO_CONTRIBUTION_"):
            calculate_scenario_es_contributions(
                valued_scenarios=valued_scenarios,
                expected_shortfall=forged,
            )
