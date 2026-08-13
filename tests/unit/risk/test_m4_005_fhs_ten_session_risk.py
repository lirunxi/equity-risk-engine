"""Focused M4-005 ten-session FHS weighted-tail and source evidence tests."""

from __future__ import annotations

import math
from functools import lru_cache

import pytest

from equity_risk_engine.domain.vocabulary import ResultAvailability
from equity_risk_engine.risk.filtered_historical import (
    FhsTenSessionRiskResult,
    FilteredHistoricalRiskError,
    calculate_fhs_ten_session_risk,
)
from equity_risk_engine.valuation.filtered_historical import value_fhs_one_session_scenarios
from tests.unit.valuation.test_m4_004_fhs_valuation import (
    _market as _one_session_market,
)
from tests.unit.valuation.test_m4_004_fhs_valuation import _origin
from tests.unit.valuation.test_m4_005_fhs_ten_session_valuation import _valued


@lru_cache(maxsize=1)
def _result() -> FhsTenSessionRiskResult:
    return calculate_fhs_ten_session_risk(valued_scenarios=_valued())


def test_closed_10d_grid_uses_common_tails_contributions_and_block_intervals() -> None:
    result = _result()
    assert result.observed_scenario_count == 1241
    assert tuple(row.result.confidence_level for row in result.var_measures) == (0.975, 0.99)
    assert tuple(row.result.confidence_level for row in result.es_measures) == (0.975,)
    assert all(
        row.contribution_availability is ResultAvailability.NOT_APPLICABLE
        for row in result.var_measures
    )
    es = result.es_measures[0]
    assert es.contribution_availability is ResultAvailability.AVAILABLE
    assert abs(es.contributions.position_plus_cash_total - es.result.raw_es) <= (
        es.contributions.position_reconciliation_tolerance
    )
    assert abs(es.contributions.group_total - es.result.raw_es) <= (
        es.contributions.group_reconciliation_tolerance
    )
    assert result.var_measures[0].source_tail is None
    var_source = result.var_measures[1].source_tail
    assert var_source is not None
    assert var_source.tail_set_id == "tail-set-var-09900"
    assert es.source_tail.tail_set_id == "tail-set-es-09750"
    assert all(
        row.source_end_schedule_index == row.source_schedule_index + 9
        and row.source_end_session >= row.source_session
        and row.scenario_vector_id
        == next(
            valued_row.scenario_vector_id
            for valued_row in _valued().scenarios
            if valued_row.scenario_id == row.scenario_id
        )
        and tuple(position.component_type for position in row.positions) == ("POSITION", "CASH")
        for row in es.tail_scenarios
    )
    assert all(
        cluster.source_end_schedule_index >= cluster.source_start_schedule_index + 9
        for cluster in (*var_source.clusters, *es.source_tail.clusters)
    )


def test_1241_binary64_tail_boundaries_are_13th_and_31_plus_fraction() -> None:
    result = _result()
    valued = _valued()
    weight = 1.0 / 1241
    var = result.var_measures[1]
    source = var.source_tail
    assert source is not None
    alpha_var = 1.0 - 0.99
    assert source.equal_scenario_weight == weight
    assert source.effective_full_equivalent_tail_count == alpha_var / weight
    assert source.full_member_count == 12
    assert source.fractional_member_remainder == alpha_var / weight - 12
    assert sum(row.portfolio_loss > var.result.boundary.loss for row in valued.scenarios) + 1 == 13

    es = result.es_measures[0]
    alpha_es = 1.0 - 0.975
    assert es.source_tail.effective_full_equivalent_tail_count == alpha_es / weight
    assert es.source_tail.full_member_count == 31
    assert es.source_tail.fractional_member_remainder == alpha_es / weight - 31
    assert len(es.result.tail_allocations) == 32
    assert all(row.consumed_fraction == 1.0 for row in es.result.tail_allocations[:31])
    assert (
        es.result.tail_allocations[-1].consumed_fraction
        == (alpha_es - math.fsum(row.consumed_weight for row in es.result.tail_allocations[:31]))
        / weight
    )
    assert math.isclose(es.result.tail_allocations[-1].consumed_fraction, 0.025)
    assert math.fsum(row.selected_probability_mass for row in es.source_tail.clusters) == alpha_es
    assert 0.0 < es.source_tail.source_concentration <= 1.0


def test_risk_rejects_a_one_session_valued_set_at_the_10d_boundary() -> None:
    market = _one_session_market()
    one_day = value_fhs_one_session_scenarios(
        market_scenarios=market,
        origin=_origin(market.ordered_risk_factor_ids),
    )
    with pytest.raises(FilteredHistoricalRiskError, match="FHS_RISK_INPUT_INVALID"):
        calculate_fhs_ten_session_risk(valued_scenarios=one_day)
