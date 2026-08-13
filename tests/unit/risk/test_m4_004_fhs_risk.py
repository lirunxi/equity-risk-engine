"""Focused M4-004 weighted risk and exact source-tail clustering tests."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import date, timedelta

import pytest

from equity_risk_engine.domain.vocabulary import ResultAvailability
from equity_risk_engine.risk.filtered_historical import calculate_fhs_one_session_risk
from equity_risk_engine.risk.source_tail import (
    SourceInterval,
    SourceTailError,
    source_tail_for_es,
    source_tail_for_var,
)
from equity_risk_engine.risk.tails import (
    WeightedLossDistribution,
    WeightedLossScenario,
    weighted_expected_shortfall,
    weighted_var,
)
from equity_risk_engine.valuation.filtered_historical import (
    value_fhs_one_session_scenarios,
)
from tests.unit.valuation.test_m4_004_fhs_valuation import _market, _origin


def test_closed_grid_common_tails_contributions_and_model_vector_lineage() -> None:
    market = _market()
    valued = value_fhs_one_session_scenarios(
        market_scenarios=market,
        origin=_origin(market.ordered_risk_factor_ids),
        ordered_group_ids=("CORE", "HEDGE"),
    )
    result = calculate_fhs_one_session_risk(valued_scenarios=valued)
    assert tuple(row.result.confidence_level for row in result.var_measures) == (
        0.95,
        0.975,
        0.99,
    )
    assert tuple(row.result.confidence_level for row in result.es_measures) == (0.975, 0.99)
    assert all(
        row.contribution_availability is ResultAvailability.NOT_APPLICABLE
        for row in result.var_measures
    )
    assert all(
        row.contribution_availability is ResultAvailability.AVAILABLE
        and abs(row.contributions.position_plus_cash_total - row.result.raw_es)
        <= row.contributions.position_reconciliation_tolerance
        and abs(row.contributions.group_total - row.result.raw_es)
        <= row.contributions.group_reconciliation_tolerance
        for row in result.es_measures
    )
    assert result.var_measures[0].source_tail is None
    assert result.var_measures[1].source_tail is None
    assert result.var_measures[2].source_tail is not None
    assert result.var_measures[2].source_tail.tail_set_id == "tail-set-var-09900"
    assert tuple(row.source_tail.tail_set_id for row in result.es_measures) == (
        "tail-set-es-09750",
        "tail-set-es-09900",
    )
    assert all(
        tail.scenario_vector_id
        == next(
            row.scenario_vector_id
            for row in valued.scenarios
            if row.scenario_id == tail.scenario_id
        )
        and tuple(position.component_type for position in tail.positions)
        == ("POSITION", "POSITION", "CASH")
        for measure in result.es_measures
        for tail in measure.tail_scenarios
    )


def _distribution_and_intervals(
    indices: tuple[int, ...],
) -> tuple[WeightedLossDistribution, tuple[SourceInterval, ...]]:
    losses = (20.0, 20.0, 10.0, 0.0, -5.0)
    identifiers = tuple(f"scenario-{index}" for index in range(5))
    distribution = WeightedLossDistribution(
        tuple(
            WeightedLossScenario(scenario_id=scenario_id, loss=loss, weight=0.2)
            for scenario_id, loss in zip(identifiers, losses, strict=True)
        )
    )
    start = date(2024, 1, 2)
    intervals = tuple(
        SourceInterval(
            scenario_id=scenario_id,
            source_start_session=start + timedelta(days=offset),
            source_end_session=start + timedelta(days=offset),
            source_start_schedule_index=index,
            source_end_schedule_index=index,
        )
        for offset, (scenario_id, index) in enumerate(zip(identifiers, indices, strict=True))
    )
    return distribution, intervals


def test_equal_loss_fractional_boundary_is_proportional_and_adjacent_sources_cluster() -> None:
    distribution, intervals = _distribution_and_intervals((10, 11, 12, 13, 14))
    var = weighted_var(distribution, confidence_level=0.99)
    evidence = source_tail_for_var(
        distribution=distribution,
        result=var,
        intervals=intervals,
    )
    assert evidence.boundary.scenario_ids == ("scenario-0", "scenario-1")
    alpha = 1.0 - 0.99
    assert evidence.boundary.selected_fraction == (alpha / 0.4)
    assert evidence.boundary.selected_probability_mass == alpha
    assert evidence.effective_full_equivalent_tail_count == alpha / 0.2
    assert evidence.full_member_count == math.floor(alpha / 0.2)
    assert evidence.fractional_member_remainder == (alpha / 0.2 - math.floor(alpha / 0.2))
    assert evidence.distinct_cluster_count == 1
    assert evidence.clusters[0].cluster_id == "tail-cluster-00000"
    assert evidence.clusters[0].boundary_member_count == 2
    assert evidence.clusters[0].member_scenario_ids == ("scenario-0", "scenario-1")
    assert math.isclose(evidence.clusters[0].source_concentration, 1.0)
    assert math.fsum(row.selected_probability_mass for row in evidence.clusters) == alpha


def test_separated_sources_form_distinct_clusters_and_es_reuses_exact_allocations() -> None:
    distribution, intervals = _distribution_and_intervals((10, 12, 13, 14, 15))
    es = weighted_expected_shortfall(distribution, confidence_level=0.975)
    evidence = source_tail_for_es(
        distribution=distribution,
        result=es,
        intervals=intervals,
    )
    assert evidence.distinct_cluster_count == 2
    assert tuple(row.cluster_id for row in evidence.clusters) == (
        "tail-cluster-00000",
        "tail-cluster-00001",
    )
    alpha = 1.0 - 0.975
    assert (
        abs(math.fsum(row.selected_probability_mass for row in evidence.clusters) - alpha)
        <= es.tail_mass_tolerance
    )
    assert evidence.effective_full_equivalent_tail_count == alpha / 0.2
    assert evidence.full_member_count == math.floor(alpha / 0.2)
    assert evidence.fractional_member_remainder == (alpha / 0.2 - math.floor(alpha / 0.2))
    assert all(row.boundary_member_count == 1 for row in evidence.clusters)
    assert math.isclose(evidence.source_concentration, 0.5)
    forged = replace(
        es,
        tail_allocations=(
            replace(es.tail_allocations[0], loss=es.tail_allocations[0].loss + 1.0),
            *es.tail_allocations[1:],
        ),
    )
    with pytest.raises(SourceTailError, match="BOUNDARY_INVALID"):
        source_tail_for_es(
            distribution=distribution,
            result=forged,
            intervals=intervals,
        )


def test_symmetric_fallback_warning_and_factor_identity_propagate_unchanged() -> None:
    market = _market()
    fallback_code = "SYMMETRIC_GARCH_CALIBRATION_FALLBACK"
    warned = replace(
        market,
        fallback_factor_ids=(market.ordered_risk_factor_ids[0],),
        finding_codes=tuple(sorted((*market.finding_codes, fallback_code))),
    )
    valued = value_fhs_one_session_scenarios(
        market_scenarios=warned,
        origin=_origin(warned.ordered_risk_factor_ids),
    )
    result = calculate_fhs_one_session_risk(valued_scenarios=valued)
    assert result.fallback_factor_ids == (market.ordered_risk_factor_ids[0],)
    assert fallback_code in result.finding_codes
