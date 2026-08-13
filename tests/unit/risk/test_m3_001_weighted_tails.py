import math
from collections.abc import Callable
from typing import cast

import pytest

from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.risk.tails import (
    EXPLICIT_WEIGHT_NORMALIZATION_ID,
    WEIGHTED_EMPIRICAL_INVERSE_CDF_ID,
    WEIGHTED_EXACT_TAIL_MASS_ES_ID,
    WeightedLossDistribution,
    WeightedLossScenario,
    WeightedRiskError,
    weighted_expected_shortfall,
    weighted_var,
)


def _rows(*entries: tuple[str, float, float]) -> tuple[WeightedLossScenario, ...]:
    return tuple(
        WeightedLossScenario(scenario_id=scenario_id, loss=loss, weight=weight)
        for scenario_id, loss, weight in entries
    )


def _assert_code(expected: str, call: Callable[[], object]) -> WeightedRiskError:
    with pytest.raises(WeightedRiskError) as captured:
        call()
    assert captured.value.code == FailureCode(expected)
    return captured.value


def test_equal_weight_hand_var_and_fractional_es_boundary() -> None:
    scenarios = _rows(
        ("SCENARIO-A", -5.0, 0.25),
        ("SCENARIO-B", 0.0, 0.25),
        ("SCENARIO-C", 10.0, 0.25),
        ("SCENARIO-D", 20.0, 0.25),
    )

    var = weighted_var(scenarios, confidence_level=0.95)
    assert var.algorithm_id == WEIGHTED_EMPIRICAL_INVERSE_CDF_ID
    assert var.raw_var == 20.0
    assert var.public_var == 20.0
    assert var.boundary.loss == 20.0
    assert var.boundary.scenario_ids == ("SCENARIO-D",)
    assert var.boundary.cumulative_mass_before == 0.75
    assert var.boundary.cumulative_mass_after == 1.0

    es = weighted_expected_shortfall(scenarios, confidence_level=0.975)
    assert es.algorithm_id == WEIGHTED_EXACT_TAIL_MASS_ES_ID
    assert es.raw_es == 20.0
    assert es.public_es == 20.0
    assert es.consumed_tail_mass == es.alpha
    assert math.isclose(es.boundary.consumed_fraction, 0.1, rel_tol=0.0, abs_tol=1e-15)
    assert math.isclose(
        es.effective_full_equivalent_tail_count,
        0.1,
        rel_tol=0.0,
        abs_tol=1e-15,
    )
    assert es.selected_scenario_ids == ("SCENARIO-D",)


def test_exact_cumulative_boundary_is_left_continuous_without_interpolation() -> None:
    scenarios = _rows(
        ("LOW", -2.0, 0.95),
        ("MIDDLE", 1.0, 0.025),
        ("HIGH", 7.0, 0.025),
    )

    result = weighted_var(scenarios, confidence_level=0.95)

    assert result.raw_var == -2.0
    assert result.public_var == 0.0
    assert result.public_floor_applied is True
    assert result.boundary.scenario_ids == ("LOW",)
    assert result.boundary.cumulative_mass_before == 0.0
    assert result.boundary.cumulative_mass_after == 0.95


def test_tied_var_and_es_are_permutation_invariant_with_proportional_boundary_mass() -> None:
    scenarios = _rows(
        ("LOW", 0.0, 0.94),
        ("WORST", 20.0, 0.01),
        ("TIE-A", 10.0, 0.02),
        ("TIE-B", 10.0, 0.03),
    )
    reversed_scenarios = tuple(reversed(scenarios))

    var = weighted_var(scenarios, confidence_level=0.95)
    reversed_var = weighted_var(reversed_scenarios, confidence_level=0.95)
    assert var == reversed_var
    assert var.raw_var == 10.0
    assert var.boundary.scenario_ids == ("TIE-A", "TIE-B")
    assert math.isclose(var.boundary.group_weight, 0.05, rel_tol=0.0, abs_tol=1e-17)

    es = weighted_expected_shortfall(scenarios, confidence_level=0.975)
    reversed_es = weighted_expected_shortfall(reversed_scenarios, confidence_level=0.975)
    assert es == reversed_es
    assert math.isclose(es.raw_es, 14.0, rel_tol=0.0, abs_tol=1e-12)
    assert es.boundary.loss == 10.0
    assert es.boundary.scenario_ids == ("TIE-A", "TIE-B")
    assert math.isclose(es.boundary.consumed_fraction, 0.3, rel_tol=0.0, abs_tol=1e-15)
    allocation = {row.scenario_id: row for row in es.tail_allocations}
    assert math.isclose(
        allocation["TIE-A"].consumed_weight,
        0.006,
        rel_tol=0.0,
        abs_tol=1e-17,
    )
    assert math.isclose(
        allocation["TIE-B"].consumed_weight,
        0.009,
        rel_tol=0.0,
        abs_tol=1e-16,
    )
    assert allocation["TIE-A"].consumed_fraction == allocation["TIE-B"].consumed_fraction


def test_all_profitable_raw_values_remain_negative_and_flooring_preserves_tail() -> None:
    scenarios = _rows(
        ("MORE-PROFIT", -10.0, 0.5),
        ("LESS-PROFIT", -5.0, 0.5),
    )

    var = weighted_var(scenarios, confidence_level=0.99)
    es = weighted_expected_shortfall(scenarios, confidence_level=0.99)

    assert var.raw_var == -5.0
    assert var.public_var == 0.0
    assert es.raw_es == -5.0
    assert es.public_es == 0.0
    assert es.public_floor_applied is True
    assert es.selected_scenario_ids == ("LESS-PROFIT",)
    assert es.tail_allocations[0].loss == -5.0


def test_compensated_total_and_explicit_within_tolerance_normalization() -> None:
    decimal_tenths = _rows(*((f"SCENARIO-{index:02d}", float(index), 0.1) for index in range(10)))
    exact = WeightedLossDistribution(decimal_tenths)
    assert exact.normalization.algorithm_id == EXPLICIT_WEIGHT_NORMALIZATION_ID
    assert exact.normalization.original_total == 1.0
    assert exact.normalization.normalized is False
    assert exact.scenarios is decimal_tenths
    assert exact._loss_ordered_scenarios == tuple(
        sorted(decimal_tenths, key=lambda row: (row.loss, row.scenario_id))
    )

    within_rows = _rows(("A", 0.0, 0.5), ("B", 1.0, 0.5000000000005))
    within = WeightedLossDistribution(within_rows)
    assert within.normalization.normalized is True
    assert within.scenarios is not within_rows
    assert within.normalization.original_total > 1.0
    assert within.normalization.normalization_factor < 1.0
    assert math.isclose(
        math.fsum(row.weight for row in within.scenarios),
        1.0,
        rel_tol=0.0,
        abs_tol=2e-16,
    )


def test_zero_weight_scenario_never_enters_probability_tail() -> None:
    scenarios = _rows(
        ("BASE", 0.0, 0.975),
        ("TAIL", 10.0, 0.025),
        ("ZERO-WEIGHT-OUTLIER", 999.0, 0.0),
    )

    result = weighted_expected_shortfall(scenarios, confidence_level=0.975)

    assert math.isclose(result.raw_es, 10.0, rel_tol=0.0, abs_tol=1e-12)
    assert result.selected_scenario_ids == ("TAIL",)
    assert all(row.scenario_id != "ZERO-WEIGHT-OUTLIER" for row in result.tail_allocations)


@pytest.mark.parametrize(
    ("expected", "call"),
    (
        ("RISK_SCENARIOS_EMPTY", lambda: WeightedLossDistribution(())),
        ("RISK_SCENARIO_INVALID", lambda: WeightedLossDistribution((object(),))),
        (
            "RISK_SCENARIO_ID_DUPLICATE",
            lambda: WeightedLossDistribution(
                _rows(("DUPLICATE", 1.0, 0.5), ("DUPLICATE", 2.0, 0.5))
            ),
        ),
        (
            "RISK_WEIGHT_TOTAL_INVALID",
            lambda: WeightedLossDistribution(_rows(("A", 1.0, 0.0), ("B", 2.0, 0.0))),
        ),
        (
            "RISK_WEIGHT_TOTAL_INVALID",
            lambda: WeightedLossDistribution(_rows(("A", 1.0, 0.5), ("B", 2.0, 0.5000000000011))),
        ),
    ),
)
def test_distribution_validation_fails_closed(
    expected: str,
    call: Callable[[], object],
) -> None:
    _assert_code(expected, call)


@pytest.mark.parametrize(
    ("expected", "call"),
    (
        (
            "RISK_LOSS_INVALID",
            lambda: WeightedLossScenario(scenario_id="A", loss=math.nan, weight=1.0),
        ),
        (
            "RISK_LOSS_INVALID",
            lambda: WeightedLossScenario(scenario_id="A", loss=math.inf, weight=1.0),
        ),
        (
            "RISK_WEIGHT_INVALID",
            lambda: WeightedLossScenario(scenario_id="A", loss=1.0, weight=math.inf),
        ),
        (
            "RISK_WEIGHT_INVALID",
            lambda: WeightedLossScenario(scenario_id="A", loss=1.0, weight=-0.1),
        ),
        (
            "RISK_SCENARIO_ID_INVALID",
            lambda: WeightedLossScenario(scenario_id=" A", loss=1.0, weight=1.0),
        ),
    ),
)
def test_scenario_validation_rejects_nonfinite_negative_and_invalid_identity(
    expected: str,
    call: Callable[[], object],
) -> None:
    _assert_code(expected, call)


@pytest.mark.parametrize(
    ("call", "field"),
    (
        (lambda rows: weighted_var(rows, confidence_level=0.9), "confidence_level"),
        (lambda rows: weighted_var(rows, confidence_level=95), "confidence_level"),
        (
            lambda rows: weighted_expected_shortfall(rows, confidence_level=0.95),
            "confidence_level",
        ),
    ),
)
def test_only_accepted_confidence_levels_are_enabled(
    call: Callable[[tuple[WeightedLossScenario, ...]], object],
    field: str,
) -> None:
    error = _assert_code(
        "RISK_CONFIDENCE_LEVEL_INVALID",
        lambda: call(_rows(("A", 1.0, 1.0))),
    )
    assert error.field == field


def test_result_payload_retains_raw_public_boundary_and_normalization_evidence() -> None:
    result = weighted_expected_shortfall(
        _rows(("A", -1.0, 0.975), ("B", 4.0, 0.025)),
        confidence_level=0.975,
    )

    payload = result.canonical_payload()
    assert payload["algorithm_id"] == WEIGHTED_EXACT_TAIL_MASS_ES_ID
    raw_es = payload["raw_es"]
    public_es = payload["public_es"]
    assert isinstance(raw_es, float)
    assert isinstance(public_es, float)
    assert math.isclose(raw_es, 4.0, rel_tol=0.0, abs_tol=1e-12)
    assert math.isclose(public_es, 4.0, rel_tol=0.0, abs_tol=1e-12)
    boundary = cast(dict[str, object], payload["boundary"])
    normalization = cast(dict[str, object], payload["weight_normalization"])
    assert boundary["scenario_ids"] == ["B"]
    assert normalization["algorithm_id"] == (EXPLICIT_WEIGHT_NORMALIZATION_ID)
