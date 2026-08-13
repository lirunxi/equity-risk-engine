"""Focused M4-006 semantic-v2 Historical Simulation common-tail tests."""

from __future__ import annotations

import math
from dataclasses import fields, replace
from functools import lru_cache

import pytest

from equity_risk_engine.domain.vocabulary import ResultAvailability
from equity_risk_engine.risk.historical import (
    HistoricalRiskError,
    HistoricalV2RiskResult,
    calculate_historical_v2_risk,
)
from tests.unit.valuation.test_m4_006_direct_historical_valuation import (
    _direct_valued,
    _one_session_valued,
)


@lru_cache(maxsize=1)
def _direct_result() -> HistoricalV2RiskResult:
    return calculate_historical_v2_risk(valued_scenarios=_direct_valued())


def test_direct_grid_uses_common_tails_contributions_and_source_blocks() -> None:
    result = _direct_result()
    valued = _direct_valued()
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
    by_id = {row.scenario_id: row for row in valued.scenarios}
    assert all(
        row.source_end_schedule_index == row.source_start_schedule_index + 9
        and len(row.ordered_source_row_ids) == 10
        and row.scenario_vector_id == by_id[row.scenario_id].scenario_vector_id
        and row.valuation_vector_id == by_id[row.scenario_id].valuation_vector_id
        and tuple(position.component_type for position in row.positions) == ("POSITION", "CASH")
        for row in es.tail_scenarios
    )
    assert all(
        cluster.source_end_schedule_index >= cluster.source_start_schedule_index + 9
        for cluster in (*var_source.clusters, *es.source_tail.clusters)
    )


def test_1241_direct_tail_boundaries_are_13th_and_31_plus_fraction() -> None:
    result = _direct_result()
    valued = _direct_valued()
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
    expected_fraction = (
        alpha_es - math.fsum(row.consumed_weight for row in es.result.tail_allocations[:31])
    ) / weight
    assert es.result.tail_allocations[-1].consumed_fraction == expected_fraction
    assert math.isclose(es.result.tail_allocations[-1].consumed_fraction, 0.025)


def test_v2_one_session_keeps_full_grid_and_source_evidence() -> None:
    result = calculate_historical_v2_risk(valued_scenarios=_one_session_valued())
    assert result.observed_scenario_count == 1250
    assert tuple(row.result.confidence_level for row in result.var_measures) == (
        0.95,
        0.975,
        0.99,
    )
    assert tuple(row.result.confidence_level for row in result.es_measures) == (0.975, 0.99)
    assert tuple(row.source_tail is not None for row in result.var_measures) == (
        False,
        False,
        True,
    )
    assert result.var_measures[-1].source_tail is not None
    assert result.var_measures[-1].source_tail.tail_set_id == "tail-set-var-09900"
    assert tuple(row.source_tail.tail_set_id for row in result.es_measures) == (
        "tail-set-es-09750",
        "tail-set-es-09900",
    )
    assert all(
        tail.source_start_session == tail.source_end_session
        and tail.source_start_schedule_index == tail.source_end_schedule_index
        and len(tail.ordered_source_row_ids) == 1
        for measure in result.es_measures
        for tail in measure.tail_scenarios
    )


def test_v2_risk_rejects_legacy_valued_type() -> None:
    with pytest.raises(HistoricalRiskError, match="HISTORICAL_RISK_INPUT_INVALID"):
        calculate_historical_v2_risk(valued_scenarios=object())


def test_v2_risk_rechecks_identity_uniqueness_after_boundary_tampering() -> None:
    valued = _direct_valued()
    forged = object.__new__(type(valued))
    for field in fields(valued):
        object.__setattr__(forged, field.name, getattr(valued, field.name))
    first, second = valued.scenarios[:2]
    object.__setattr__(
        forged,
        "scenarios",
        (
            first,
            replace(second, scenario_valuation_id=first.scenario_valuation_id),
            *valued.scenarios[2:],
        ),
    )
    with pytest.raises(HistoricalRiskError, match="HISTORICAL_RISK_INPUT_INVALID"):
        calculate_historical_v2_risk(valued_scenarios=forged)
