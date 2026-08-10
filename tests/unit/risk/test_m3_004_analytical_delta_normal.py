import math
from dataclasses import FrozenInstanceError

import pytest

from equity_risk_engine.domain.vocabulary import FailureCode, ResultAvailability
from equity_risk_engine.risk.analytical import (
    ANALYTICAL_DELTA_NORMAL_ES_FORMULA_ID,
    ANALYTICAL_DELTA_NORMAL_EVALUATION_ID,
    ANALYTICAL_DELTA_NORMAL_VAR_FORMULA_ID,
    ANALYTICAL_EULER_DELTA_NORMAL_CONTRIBUTION_ID,
    ANALYTICAL_ZERO_RISK_DIAGNOSTIC_ID,
    BILINEAR_VARIANCE_ROUNDOFF_ID,
    PERCENTAGE_RISK_NONPOSITIVE_CURRENT_VALUE,
    AnalyticalCovarianceInput,
    AnalyticalDeltaNormalResult,
    AnalyticalMeasureType,
    AnalyticalRiskError,
    AnalyticalRiskMeasure,
    calculate_analytical_delta_normal,
    classify_portfolio_variance,
)
from equity_risk_engine.risk.covariance import (
    COVARIANCE_HEALTH_POLICY_ID,
    LEDOIT_WOLF_SCALED_IDENTITY_ID,
)
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput

SHA_1 = "sha256-" + "1" * 64
MODEL_ID = "model-sha256-" + "2" * 64
FITTED_ID = "fitted-model-sha256-" + "3" * 64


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
    current_value: float = 100.0,
    groups: tuple[str, ...] | None = None,
) -> AnalyticalDeltaNormalResult:
    return calculate_analytical_delta_normal(
        _exposure(values, current_value=current_value, groups=groups),
        _covariance(covariance),
        model_id=MODEL_ID,
        fitted_model_id=FITTED_ID,
    )


def _measure(
    result: AnalyticalDeltaNormalResult,
    kind: AnalyticalMeasureType,
    confidence: float,
) -> AnalyticalRiskMeasure:
    return next(
        row for row in result.measures if row.measure_type is kind and row.confidence == confidence
    )


def test_one_asset_formulas_match_independent_known_normal_constants() -> None:
    result = _calculate((100.0,), ((0.04,),), current_value=125.0)
    var95 = _measure(result, AnalyticalMeasureType.VAR, 0.95)
    es975 = _measure(result, AnalyticalMeasureType.ES, 0.975)

    assert result.portfolio_variance.raw_variance == pytest.approx(400.0)
    assert result.portfolio_sigma == pytest.approx(20.0)
    assert var95.raw_value == pytest.approx(1.6448536269514722 * 20.0, rel=2e-15)
    assert es975.raw_value == pytest.approx(2.337802792201413 * 20.0, rel=2e-15)
    assert var95.public_value == var95.raw_value
    assert var95.formula_id == ANALYTICAL_DELTA_NORMAL_VAR_FORMULA_ID
    assert es975.formula_id == ANALYTICAL_DELTA_NORMAL_ES_FORMULA_ID
    assert result.evaluation_algorithm_id == ANALYTICAL_DELTA_NORMAL_EVALUATION_ID
    assert result.canonical_payload()["forecast_mean"] == 0.0
    assert result.canonical_payload()["horizon"] == "ONE_US_SESSION"
    assert result.canonical_payload()["contribution_algorithm_id"] == (
        ANALYTICAL_EULER_DELTA_NORMAL_CONTRIBUTION_ID
    )
    assert var95.percentage.state is ResultAvailability.AVAILABLE
    assert var95.percentage.raw_percent == pytest.approx(100.0 * var95.raw_value / 125.0)


def test_two_asset_variance_formula_and_signed_hedge_contribution_reconcile_to_raw() -> None:
    covariance = ((0.04, 0.018), (0.018, 0.01))
    result = _calculate((100.0, -50.0), covariance, groups=("GROWTH", "UNKNOWN"))
    var99 = _measure(result, AnalyticalMeasureType.VAR, 0.99)

    expected_variance = 100.0**2 * 0.04 + (-50.0) ** 2 * 0.01 + 2 * 100.0 * -50.0 * 0.018
    assert expected_variance == 245.0
    assert result.portfolio_variance.raw_variance == pytest.approx(expected_variance)
    assert var99.position_contributions[1].contribution < 0.0
    assert math.fsum(row.contribution for row in var99.position_contributions) == pytest.approx(
        var99.raw_value,
        abs=var99.reconciliation_tolerance,
    )
    assert var99.position_contribution_total == pytest.approx(
        var99.raw_value,
        abs=var99.reconciliation_tolerance,
    )
    assert var99.cash_contribution == 0.0
    assert tuple(row.group_id for row in var99.group_contributions) == ("GROWTH", "UNKNOWN")
    assert var99.group_contributions[0].ordered_risk_factor_ids == ("risk-0",)
    assert var99.group_contributions[1].ordered_risk_factor_ids == ("risk-1",)
    assert var99.group_contribution_total == pytest.approx(
        var99.raw_value,
        abs=var99.reconciliation_tolerance,
    )


def test_group_aggregation_is_deterministic_and_unknown_remains_visible() -> None:
    result = _calculate(
        (50.0, 30.0, 20.0),
        ((0.04, 0.0, 0.0), (0.0, 0.01, 0.0), (0.0, 0.0, 0.0225)),
        groups=("UNKNOWN", "VALUE", "VALUE"),
    )
    es99 = _measure(result, AnalyticalMeasureType.ES, 0.99)
    groups = {row.group_id: row for row in es99.group_contributions}

    assert tuple(row.group_id for row in es99.group_contributions) == ("UNKNOWN", "VALUE")
    assert groups["UNKNOWN"].contribution == es99.position_contributions[0].contribution
    assert groups["VALUE"].contribution == math.fsum(
        row.contribution for row in es99.position_contributions[1:]
    )
    assert math.fsum(row.contribution for row in es99.group_contributions) == pytest.approx(
        es99.raw_value,
        abs=es99.reconciliation_tolerance,
    )


def test_zero_exposure_returns_typed_zero_risk_and_zero_contributions() -> None:
    result = _calculate((0.0, 0.0), ((0.04, 0.01), (0.01, 0.09)))

    assert result.portfolio_variance.raw_variance == 0.0
    assert result.portfolio_sigma == 0.0
    assert ANALYTICAL_ZERO_RISK_DIAGNOSTIC_ID in result.diagnostic_codes
    for measure in result.measures:
        assert measure.raw_value == 0.0
        assert measure.public_value == 0.0
        assert measure.cash_contribution == 0.0
        assert all(row.contribution == 0.0 for row in measure.position_contributions)


def test_variance_classifier_distinguishes_tiny_roundoff_from_material_negative() -> None:
    tolerance = 64.0 * float.fromhex("0x1.0000000000000p-52") * 2.0 * 25.0
    tiny = classify_portfolio_variance(
        -0.5 * tolerance,
        maximum_eigenvalue=2.0,
        exposure_norm_squared=25.0,
    )
    assert tiny.raw_variance < 0.0
    assert tiny.effective_variance == 0.0
    assert tiny.diagnostic_code == BILINEAR_VARIANCE_ROUNDOFF_ID

    with pytest.raises(AnalyticalRiskError) as captured:
        classify_portfolio_variance(
            -1.01 * tolerance,
            maximum_eigenvalue=2.0,
            exposure_norm_squared=25.0,
        )
    assert captured.value.code == FailureCode("ANALYTICAL_VARIANCE_MATERIALLY_NEGATIVE")


@pytest.mark.parametrize("current_value", (0.0, -100.0))
def test_nonpositive_current_value_has_typed_percentage_unavailability_but_valid_dollars(
    current_value: float,
) -> None:
    result = _calculate((100.0,), ((0.04,),), current_value=current_value)
    for measure in result.measures:
        assert measure.raw_value > 0.0
        assert measure.percentage.state is ResultAvailability.NOT_APPLICABLE
        assert measure.percentage.reason_code == PERCENTAGE_RISK_NONPOSITIVE_CURRENT_VALUE
        assert measure.percentage.raw_percent is None
        assert measure.percentage.public_percent is None


def test_compensated_bilinear_reductions_replay_exactly_under_material_cancellation() -> None:
    covariance = ((1.0, 0.999999), (0.999999, 1.0))
    exposure = (100_000_000.0, -99_999_999.0)

    first = _calculate(exposure, covariance)
    replay = _calculate(exposure, covariance)

    assert first == replay
    assert first.canonical_payload() == replay.canonical_payload()
    assert first.portfolio_variance.raw_variance > 0.0
    assert first.portfolio_variance.raw_variance < (
        first.gross_market_exposure * first.gross_market_exposure * 1e-5
    )


def test_covariance_lineage_is_validated_and_result_is_immutable() -> None:
    with pytest.raises(AnalyticalRiskError) as captured:
        AnalyticalCovarianceInput(
            covariance=((1.0,),),
            estimator_id="SAMPLE_COVARIANCE",
            matrix_health_policy_id=COVARIANCE_HEALTH_POLICY_ID,
        )
    assert captured.value.code == FailureCode("ANALYTICAL_COVARIANCE_LINEAGE_INVALID")

    result = _calculate((10.0,), ((0.01,),))
    with pytest.raises(FrozenInstanceError):
        result.portfolio_sigma = 1.0  # type: ignore[misc]
    payload = result.canonical_payload()
    assert payload["units"] == "USD"
    assert payload["covariance_state_hash"] == result.covariance_state_hash
    assert payload["exposure_vector_hash"] == result.exposure_vector_hash
    assert payload["model_id"] == MODEL_ID
    assert payload["fitted_model_id"] == FITTED_ID
