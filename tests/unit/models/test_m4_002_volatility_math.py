"""Focused D120 volatility recursion, likelihood, lineage, and replay tests."""

from __future__ import annotations

import math
from datetime import date, timedelta

import pytest

from equity_risk_engine.models.contracts import VolatilitySpecification
from equity_risk_engine.models.volatility import (
    VOLATILITY_PRESAMPLE_VARIANCE_INVALID,
    ConditionalVolatilityFitResult,
    VolatilityFactorInput,
    VolatilityFitError,
    VolatilityParameters,
    VolatilityReturnPoint,
    compute_presample_variance,
    conditional_variance_path,
    filter_conditional_volatility,
    fit_conditional_volatility_factor,
    forecast_one_step_volatility,
    gaussian_qmle_average_nll,
    raw_standardized_residuals,
)


def _synthetic_input(count: int = 160) -> VolatilityFactorInput:
    start = date(2025, 1, 1)
    return VolatilityFactorInput(
        risk_factor_id="risk-a",
        return_snapshot_id="snapshot-a",
        forecast_session=date(2026, 1, 1),
        ordered_points=tuple(
            VolatilityReturnPoint(
                source_session=start + timedelta(days=index),
                source_schedule_index=index,
                source_return_id=f"return-{index}",
                return_value=float(0.012 * math.sin(index * 0.71) + 0.007 * math.cos(index * 0.19)),
            )
            for index in range(count)
        ),
    )


def test_hand_gjr_path_forecast_objective_and_raw_residuals() -> None:
    returns = (0.1, -0.2, 0.05)
    parameters = VolatilityParameters(
        specification=VolatilitySpecification.GJR_GARCH_1_1,
        omega=0.01,
        alpha=0.1,
        gamma=0.2,
        beta=0.7,
    )
    path, forecast = conditional_variance_path(
        returns,
        presample_variance=0.04,
        parameters=parameters,
    )
    expected_path = (
        0.04,
        0.01 + 0.1 * 0.1**2 + 0.7 * 0.04,
        0.01 + 0.1 * 0.2**2 + 0.2 * 0.2**2 + 0.7 * 0.039,
    )
    expected_forecast = 0.01 + 0.1 * 0.05**2 + 0.7 * expected_path[-1]
    assert path == pytest.approx(expected_path, rel=0.0, abs=1e-16)
    assert forecast == pytest.approx(expected_forecast, rel=0.0, abs=1e-16)

    expected_objective = math.fsum(
        0.5 * (math.log(2.0 * math.pi) + math.log(h) + r * r / h)
        for r, h in zip(returns, expected_path, strict=True)
    ) / len(returns)
    assert gaussian_qmle_average_nll(
        returns,
        presample_variance=0.04,
        parameters=parameters,
    ) == pytest.approx(expected_objective, rel=0.0, abs=1e-15)
    assert raw_standardized_residuals(returns, path) == pytest.approx(
        tuple(value / math.sqrt(h) for value, h in zip(returns, path, strict=True)),
        rel=0.0,
        abs=1e-15,
    )
    assert (
        filter_conditional_volatility(
            returns,
            presample_variance=0.04,
            parameters=parameters,
        )
        == path
    )
    assert (
        forecast_one_step_volatility(
            parameters=parameters,
            latest_return=returns[-1],
            latest_variance=path[-1],
        )
        == forecast
    )


def test_symmetric_path_excludes_leverage_and_first_observation_uses_s2() -> None:
    parameters = VolatilityParameters(
        specification=VolatilitySpecification.SYMMETRIC_GARCH_1_1,
        omega=0.002,
        alpha=0.08,
        gamma=0.0,
        beta=0.87,
    )
    returns = (-0.03, 0.03)
    path, forecast = conditional_variance_path(
        returns,
        presample_variance=0.001,
        parameters=parameters,
    )
    assert path[0] == 0.001
    assert path[1] == 0.002 + 0.08 * 0.03**2 + 0.87 * 0.001
    assert forecast == 0.002 + 0.08 * 0.03**2 + 0.87 * path[1]


def test_unbiased_presample_variance_is_not_demeaned_in_likelihood() -> None:
    values = (1.0, 2.0, 4.0, 8.0)
    mean = math.fsum(values) / len(values)
    expected = math.fsum((value - mean) ** 2 for value in values) / 3
    assert compute_presample_variance(values) == expected

    shifted = tuple(value + 10.0 for value in values)
    assert compute_presample_variance(shifted) == expected
    parameters = VolatilityParameters(
        specification=VolatilitySpecification.SYMMETRIC_GARCH_1_1,
        omega=0.2,
        alpha=0.1,
        gamma=0.0,
        beta=0.7,
    )
    assert gaussian_qmle_average_nll(
        shifted, presample_variance=expected, parameters=parameters
    ) != gaussian_qmle_average_nll(values, presample_variance=expected, parameters=parameters)


@pytest.mark.parametrize("values", ((), (1.0,), (1.0, 1.0), (1.0, math.nan)))
def test_presample_variance_fails_closed(values: tuple[float, ...]) -> None:
    with pytest.raises(VolatilityFitError) as raised:
        compute_presample_variance(values)
    assert raised.value.code == VOLATILITY_PRESAMPLE_VARIANCE_INVALID


def test_factor_input_preserves_exact_order_ids_and_lookahead_boundary() -> None:
    factor_input = _synthetic_input(50)
    assert factor_input.ordered_returns == tuple(
        point.return_value for point in factor_input.ordered_points
    )
    assert tuple(point.source_return_id for point in factor_input.ordered_points) == tuple(
        f"return-{index}" for index in range(50)
    )

    with pytest.raises(ValueError, match="strictly ordered"):
        VolatilityFactorInput(
            risk_factor_id=factor_input.risk_factor_id,
            return_snapshot_id=factor_input.return_snapshot_id,
            forecast_session=factor_input.forecast_session,
            ordered_points=tuple(reversed(factor_input.ordered_points)),
        )
    future = VolatilityReturnPoint(date(2027, 1, 1), 999, "future-return", 0.01)
    with pytest.raises(ValueError, match="forecast session"):
        VolatilityFactorInput(
            risk_factor_id="risk-a",
            return_snapshot_id="snapshot-a",
            forecast_session=date(2026, 1, 1),
            ordered_points=(factor_input.ordered_points[0], future),
        )


def test_real_scipy_slsqp_fit_is_positive_complete_and_exactly_replayable() -> None:
    factor_input = _synthetic_input()
    first = fit_conditional_volatility_factor(factor_input, symmetric_fallback_enabled=True)
    second = fit_conditional_volatility_factor(factor_input, symmetric_fallback_enabled=True)

    assert type(first) is ConditionalVolatilityFitResult
    assert first == second
    assert len(first.ordered_optimizer_attempts) == 4
    assert 0 <= first.selected_attempt_index < 4
    assert sum(attempt.selected for attempt in first.ordered_optimizer_attempts) == 1
    assert all(value > 0.0 and math.isfinite(value) for value in first.conditional_variances)
    assert first.one_step_forecast_variance > 0.0
    assert math.isfinite(first.residual_diagnostics.residual_mean)
    assert tuple(point.source_session for point in factor_input.ordered_points) == tuple(
        sorted(point.source_session for point in factor_input.ordered_points)
    )

    replay_path, replay_forecast = conditional_variance_path(
        factor_input.ordered_returns,
        presample_variance=first.presample_variance,
        parameters=first.parameters,
    )
    assert replay_path == first.conditional_variances
    assert replay_forecast == first.one_step_forecast_variance


def test_nonfinite_or_nonpositive_math_inputs_never_get_repaired() -> None:
    parameters = VolatilityParameters(
        specification=VolatilitySpecification.GJR_GARCH_1_1,
        omega=-1.0,
        alpha=0.0,
        gamma=0.0,
        beta=0.0,
    )
    with pytest.raises(VolatilityFitError) as raised:
        conditional_variance_path(
            (0.01, -0.01),
            presample_variance=0.0001,
            parameters=parameters,
        )
    assert str(raised.value.code) == "VOLATILITY_CALIBRATION_FAILED"

    with pytest.raises(VolatilityFitError):
        raw_standardized_residuals((0.01,), (0.0,))
