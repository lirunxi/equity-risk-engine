"""Focused M4-007 analytical delta-t risk and contribution tests."""

from __future__ import annotations

import math
from typing import cast

import pytest

from equity_risk_engine.domain.vocabulary import FailureCode, ResultAvailability
from equity_risk_engine.risk.analytical import (
    ANALYTICAL_ZERO_RISK_DIAGNOSTIC_ID,
    AnalyticalCovarianceInput,
    AnalyticalDeltaNormalResult,
    AnalyticalMeasureType,
    calculate_analytical_delta_normal,
)
from equity_risk_engine.risk.covariance import (
    COVARIANCE_HEALTH_POLICY_ID,
    LEDOIT_WOLF_SCALED_IDENTITY_ID,
)
from equity_risk_engine.risk.student_t import (
    ANALYTICAL_DELTA_T_EVALUATION_ID,
    ANALYTICAL_EULER_STUDENT_T_CONTRIBUTION_ID,
    COVARIANCE_MATCHED_STUDENT_T_ES_FORMULA_ID,
    COVARIANCE_MATCHED_STUDENT_T_VAR_FORMULA_ID,
    STUDENT_T_MEASURE_GRID,
    AnalyticalDeltaTMeasure,
    AnalyticalDeltaTResult,
    AnalyticalDeltaTRiskError,
    calculate_analytical_delta_t,
)
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput

SHA_1 = "sha256-" + "1" * 64
MODEL_ID = "model-sha256-" + "2" * 64
FITTED_ID = "fitted-model-sha256-" + "3" * 64
NU = 8.0
SCALE_FACTOR = (NU - 2.0) / NU


def _exposure(
    values: tuple[float, ...],
    *,
    current_value: float = 100.0,
    groups: tuple[str, ...] | None = None,
) -> AnalyticalExposureInput:
    factors = tuple(f"risk-{index}" for index in range(len(values)))
    return AnalyticalExposureInput(
        portfolio_snapshot_id=SHA_1,
        valuation_policy_id="SYNTHETIC_ANALYTICAL_VALUATION_V1",
        currency="USD",
        current_value=current_value,
        ordered_risk_factor_ids=factors,
        signed_dollar_exposures=values,
        ordered_group_ids=groups,
    )


def _covariance(values: tuple[tuple[float, ...], ...]) -> AnalyticalCovarianceInput:
    return AnalyticalCovarianceInput(
        covariance=values,
        estimator_id=LEDOIT_WOLF_SCALED_IDENTITY_ID,
        matrix_health_policy_id=COVARIANCE_HEALTH_POLICY_ID,
    )


def _calculate(
    values: tuple[float, ...],
    covariance: tuple[tuple[float, ...], ...],
    *,
    nu: float = NU,
    scale_factor: float | None = None,
    current_value: float = 100.0,
    groups: tuple[str, ...] | None = None,
) -> AnalyticalDeltaTResult:
    return calculate_analytical_delta_t(
        _exposure(values, current_value=current_value, groups=groups),
        _covariance(covariance),
        degrees_of_freedom=nu,
        covariance_to_scale_factor=(nu - 2.0) / nu if scale_factor is None else scale_factor,
        model_id=MODEL_ID,
        fitted_model_id=FITTED_ID,
    )


def _measure(
    result: AnalyticalDeltaTResult,
    kind: AnalyticalMeasureType,
    confidence: float,
) -> AnalyticalDeltaTMeasure:
    return next(
        row for row in result.measures if row.measure_type is kind and row.confidence == confidence
    )


def test_one_asset_var_and_es_match_independent_constants_at_every_level() -> None:
    result = _calculate((100.0,), ((0.04,),), current_value=125.0)
    expected = (
        (
            AnalyticalMeasureType.VAR,
            0.95,
            1.8595480375308975,
            0.0767895575991327,
            1.8595480375308975,
            32.20831680118511,
        ),
        (
            AnalyticalMeasureType.VAR,
            0.975,
            2.306004135204166,
            0.03902591398684407,
            2.306004135204166,
            39.94116324637545,
        ),
        (
            AnalyticalMeasureType.ES,
            0.975,
            2.306004135204166,
            0.03902591398684407,
            2.969906636170789,
            51.44029187583782,
        ),
        (
            AnalyticalMeasureType.VAR,
            0.99,
            2.896459447709622,
            0.01533681031391224,
            2.896459447709622,
            50.168149254959545,
        ),
        (
            AnalyticalMeasureType.ES,
            0.99,
            2.896459447709622,
            0.01533681031391224,
            3.5908900712645626,
            62.196040478248484,
        ),
    )

    assert result.portfolio_variance.raw_variance == pytest.approx(400.0)
    assert result.portfolio_sigma == pytest.approx(20.0)
    assert result.covariance_to_scale_factor == SCALE_FACTOR
    assert result.portfolio_student_t_scale == pytest.approx(17.32050807568877)
    assert tuple((row.measure_type, row.confidence) for row in result.measures) == (
        STUDENT_T_MEASURE_GRID
    )
    for measure, reference in zip(result.measures, expected, strict=True):
        kind, confidence, quantile, density, multiplier, raw = reference
        assert measure.measure_type is kind
        assert measure.confidence == confidence
        assert measure.student_t_quantile == pytest.approx(quantile, rel=2e-15)
        assert measure.student_t_density == pytest.approx(density, rel=2e-15)
        assert measure.risk_multiplier == pytest.approx(multiplier, rel=2e-15)
        assert measure.raw_value == pytest.approx(raw, rel=2e-15)
        assert measure.public_value == measure.raw_value
        assert measure.percentage.state is ResultAvailability.AVAILABLE
        assert measure.percentage.raw_percent == pytest.approx(100.0 * raw / 125.0)
        assert measure.formula_id == (
            COVARIANCE_MATCHED_STUDENT_T_VAR_FORMULA_ID
            if kind is AnalyticalMeasureType.VAR
            else COVARIANCE_MATCHED_STUDENT_T_ES_FORMULA_ID
        )


def test_two_asset_signed_hedge_group_and_cash_contributions_reconcile() -> None:
    covariance = ((0.04, 0.018), (0.018, 0.01))
    result = _calculate(
        (100.0, -50.0),
        covariance,
        groups=("GROWTH", "UNKNOWN"),
    )
    expected_variance = 100.0**2 * 0.04 + (-50.0) ** 2 * 0.01 + (2.0 * 100.0 * -50.0 * 0.018)
    assert expected_variance == 245.0
    assert result.portfolio_variance.raw_variance == pytest.approx(expected_variance)
    for measure in result.measures:
        assert measure.position_contributions[1].contribution < 0.0
        assert measure.cash_contribution == 0.0
        assert tuple(row.group_id for row in measure.group_contributions) == (
            "GROWTH",
            "UNKNOWN",
        )
        assert math.fsum(
            row.contribution for row in measure.position_contributions
        ) == pytest.approx(measure.raw_value, abs=measure.reconciliation_tolerance)
        assert measure.position_contribution_total == pytest.approx(
            measure.raw_value,
            abs=measure.reconciliation_tolerance,
        )
        assert measure.group_contribution_total == pytest.approx(
            measure.raw_value,
            abs=measure.reconciliation_tolerance,
        )


@pytest.mark.parametrize("wrong_factor", (1.0, SCALE_FACTOR * SCALE_FACTOR))
def test_omitted_or_double_covariance_to_scale_factor_fails_closed(
    wrong_factor: float,
) -> None:
    with pytest.raises(AnalyticalDeltaTRiskError) as captured:
        _calculate((100.0,), ((0.04,),), scale_factor=wrong_factor)
    assert captured.value.code == FailureCode("ANALYTICAL_STUDENT_T_SCALE_FACTOR_MISMATCH")


def test_high_nu_covariance_matched_result_approaches_delta_normal() -> None:
    values = (100.0, -50.0)
    covariance_values = ((0.04, 0.018), (0.018, 0.01))
    exposure = _exposure(values)
    covariance = _covariance(covariance_values)
    student = calculate_analytical_delta_t(
        exposure,
        covariance,
        degrees_of_freedom=200.0,
        covariance_to_scale_factor=(200.0 - 2.0) / 200.0,
        model_id=MODEL_ID,
        fitted_model_id=FITTED_ID,
    )
    normal: AnalyticalDeltaNormalResult = calculate_analytical_delta_normal(
        exposure,
        covariance,
        model_id=MODEL_ID,
        fitted_model_id=FITTED_ID,
    )
    for student_measure in student.measures:
        normal_measure = next(
            row
            for row in normal.measures
            if row.measure_type is student_measure.measure_type
            and row.confidence == student_measure.confidence
        )
        assert student_measure.raw_value == pytest.approx(
            normal_measure.raw_value,
            rel=0.006,
        )


def test_zero_exposure_has_zero_scale_risk_and_all_contributions() -> None:
    result = _calculate((0.0, 0.0), ((0.04, 0.01), (0.01, 0.09)))
    assert result.portfolio_variance.raw_variance == 0.0
    assert result.portfolio_sigma == 0.0
    assert result.portfolio_student_t_scale == 0.0
    assert ANALYTICAL_ZERO_RISK_DIAGNOSTIC_ID in result.diagnostic_codes
    for measure in result.measures:
        assert measure.raw_value == 0.0
        assert measure.public_value == 0.0
        assert measure.cash_contribution == 0.0
        assert measure.position_contribution_total == 0.0
        assert measure.group_contribution_total == 0.0
        assert all(row.contribution == 0.0 for row in measure.position_contributions)
        assert all(row.contribution == 0.0 for row in measure.group_contributions)


def test_factor_dimension_mismatch_and_nonfinite_parameters_fail_closed() -> None:
    with pytest.raises(AnalyticalDeltaTRiskError) as mismatch:
        calculate_analytical_delta_t(
            _exposure((1.0, 2.0)),
            _covariance(((0.04,),)),
            degrees_of_freedom=NU,
            covariance_to_scale_factor=SCALE_FACTOR,
            model_id=MODEL_ID,
            fitted_model_id=FITTED_ID,
        )
    assert mismatch.value.code == FailureCode("ANALYTICAL_FACTOR_ORDER_MISMATCH")

    with pytest.raises(AnalyticalDeltaTRiskError) as nonfinite_nu:
        _calculate((1.0,), ((0.04,),), nu=float("nan"))
    assert nonfinite_nu.value.code == FailureCode("ANALYTICAL_RISK_NUMERICAL_INVALID")

    with pytest.raises(AnalyticalDeltaTRiskError) as invalid_nu:
        _calculate((1.0,), ((0.04,),), nu=2.0)
    assert invalid_nu.value.code == FailureCode("ANALYTICAL_STUDENT_T_DEGREES_OF_FREEDOM_INVALID")


@pytest.mark.parametrize("failure_mode", ("quantile", "density", "formula"))
def test_nonfinite_distribution_quantile_density_or_es_formula_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
    failure_mode: str,
) -> None:
    class SyntheticDistribution:
        @staticmethod
        def ppf(confidence: float, degrees_of_freedom: float) -> float:
            del confidence, degrees_of_freedom
            if failure_mode == "quantile":
                return float("nan")
            if failure_mode == "formula":
                return 1e200
            return 1.0

        @staticmethod
        def pdf(quantile: float, degrees_of_freedom: float) -> float:
            del quantile, degrees_of_freedom
            return 0.0 if failure_mode == "density" else 1.0

    monkeypatch.setattr(
        "equity_risk_engine.risk.student_t.student_t_distribution",
        SyntheticDistribution(),
    )
    values = (0.0,) if failure_mode == "formula" else (1.0,)
    with pytest.raises(AnalyticalDeltaTRiskError) as captured:
        _calculate(values, ((0.04,),))
    assert captured.value.code == FailureCode("ANALYTICAL_RISK_NUMERICAL_INVALID")


def test_raw_negative_var_is_retained_while_only_public_value_is_floored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class NegativeQuantileDistribution:
        @staticmethod
        def ppf(confidence: float, degrees_of_freedom: float) -> float:
            del confidence, degrees_of_freedom
            return -2.0

        @staticmethod
        def pdf(quantile: float, degrees_of_freedom: float) -> float:
            del quantile, degrees_of_freedom
            return 0.1

    monkeypatch.setattr(
        "equity_risk_engine.risk.student_t.student_t_distribution",
        NegativeQuantileDistribution(),
    )
    result = _calculate((100.0,), ((0.04,),))
    var95 = _measure(result, AnalyticalMeasureType.VAR, 0.95)
    assert var95.raw_value < 0.0
    assert var95.public_value == 0.0
    assert var95.percentage.raw_percent is not None
    assert var95.percentage.raw_percent < 0.0
    assert var95.percentage.public_percent == 0.0
    assert var95.position_contribution_total == var95.raw_value


def test_exact_confidence_major_order_and_canonical_payload_shape() -> None:
    result = _calculate((100.0,), ((0.04,),))
    replay = _calculate((100.0,), ((0.04,),))
    assert result == replay
    assert result.evaluation_algorithm_id == ANALYTICAL_DELTA_T_EVALUATION_ID
    assert result.contribution_algorithm_id == ANALYTICAL_EULER_STUDENT_T_CONTRIBUTION_ID
    payload = result.canonical_payload()
    assert tuple(payload) == (
        "contribution_algorithm_id",
        "covariance_state_hash",
        "covariance_to_scale_factor",
        "current_value",
        "degrees_of_freedom",
        "diagnostic_codes",
        "evaluation_algorithm_id",
        "exposure_vector_hash",
        "fitted_model_id",
        "formula_library",
        "forecast_mean",
        "gross_market_exposure",
        "horizon",
        "measures",
        "model_id",
        "ordered_risk_factor_ids",
        "portfolio_sigma",
        "portfolio_student_t_scale",
        "portfolio_variance",
        "reconciliation_policy_id",
        "units",
    )
    measures = cast(list[dict[str, object]], payload["measures"])
    assert tuple(measures[0]) == (
        "cash_contribution",
        "confidence",
        "contribution_absolute_scale",
        "formula_id",
        "group_contribution_total",
        "group_contributions",
        "measure_type",
        "percentage",
        "position_contribution_total",
        "position_contributions",
        "public_value",
        "raw_value",
        "reconciliation_tolerance",
        "risk_multiplier",
        "student_t_density",
        "student_t_quantile",
        "units",
    )
    assert tuple((row["measure_type"], row["confidence"]) for row in measures) == tuple(
        (kind.value, confidence) for kind, confidence in STUDENT_T_MEASURE_GRID
    )
    assert "scenario_availability" not in payload
    assert "tail_availability" not in payload
    assert "random_stream_availability" not in payload
