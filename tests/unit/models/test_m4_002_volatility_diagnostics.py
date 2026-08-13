"""Focused D122 residual, Ljung-Box, ARCH-LM, and warning-boundary tests."""

from __future__ import annotations

import math
from typing import cast

import numpy as np
import pytest

import equity_risk_engine.models.volatility as volatility
from equity_risk_engine.models.contracts import VolatilitySpecification
from equity_risk_engine.models.volatility import (
    VOLATILITY_ARCH_LM_WARNING,
    VOLATILITY_NEAR_INTEGRATED_WARNING,
    VOLATILITY_NONNEGATIVITY_BOUNDARY_WARNING,
    VOLATILITY_RESIDUAL_DIAGNOSTICS_FAILED,
    VOLATILITY_RESIDUAL_LJUNG_BOX_WARNING,
    VOLATILITY_RESIDUAL_MEAN_WARNING,
    VOLATILITY_RESIDUAL_SAMPLE_VARIANCE_WARNING,
    VOLATILITY_SQUARED_RESIDUAL_LJUNG_BOX_WARNING,
    VolatilityFitError,
    VolatilityParameters,
    calculate_volatility_diagnostics,
)


def _residuals(count: int = 160) -> tuple[float, ...]:
    return tuple(
        float(math.sin(index * index * 0.731) + 0.3 * math.cos(index * 1.17))
        for index in range(count)
    )


def _parameters(
    *,
    kappa: float = 0.04,
    alpha: float = 0.08,
    gamma: float = 0.10,
    beta: float = 0.84,
    specification: VolatilitySpecification = VolatilitySpecification.GJR_GARCH_1_1,
) -> VolatilityParameters:
    return VolatilityParameters(
        specification=specification,
        omega=kappa,
        alpha=alpha,
        gamma=(0.0 if specification is VolatilitySpecification.SYMMETRIC_GARCH_1_1 else gamma),
        beta=beta,
    )


def _quiet_serial_tests(monkeypatch: pytest.MonkeyPatch, *, p_value: float = 1.0) -> None:
    monkeypatch.setattr(volatility, "_ljung_box", lambda _series, _lag: (0.0, p_value))
    monkeypatch.setattr(volatility, "_arch_lm", lambda _series, _lag: (0.0, p_value))


def test_moments_autocorrelations_and_ljung_box_match_independent_hand_calculation() -> None:
    residuals = _residuals()
    diagnostics = calculate_volatility_diagnostics(
        residuals,
        parameters=_parameters(),
        presample_variance=1.0,
    )
    n = len(residuals)
    mean = math.fsum(residuals) / n
    centered = tuple(value - mean for value in residuals)
    sum_squares = math.fsum(value * value for value in centered)
    population_variance = sum_squares / n
    expected_skew = (
        math.fsum(value**3 for value in centered) / n / math.sqrt(population_variance) ** 3
    )
    expected_kurtosis = math.fsum(value**4 for value in centered) / n / population_variance**2 - 3.0

    def acf(series: tuple[float, ...], lag: int) -> float:
        series_mean = math.fsum(series) / len(series)
        values = tuple(value - series_mean for value in series)
        return math.fsum(
            values[index] * values[index - lag] for index in range(lag, len(values))
        ) / math.fsum(value * value for value in values)

    expected_q10 = (
        n * (n + 2) * math.fsum(acf(residuals, lag) ** 2 / (n - lag) for lag in range(1, 11))
    )
    assert diagnostics.residual_mean == mean
    assert diagnostics.residual_sample_variance == sum_squares / (n - 1)
    assert diagnostics.residual_skewness == expected_skew
    assert diagnostics.residual_excess_kurtosis == expected_kurtosis
    assert diagnostics.residual_autocorrelation_lag_10 == acf(residuals, 10)
    assert diagnostics.residual_ljung_box_q_10 == expected_q10


def test_arch_lm_uses_exact_orientation_cutoff_driver_and_lag_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    residuals = _residuals(100)
    calls: list[tuple[np.ndarray, np.ndarray, dict[str, object]]] = []
    real_lstsq = volatility._scipy_lstsq

    def spy_lstsq(
        design: np.ndarray, y: np.ndarray, **kwargs: object
    ) -> tuple[np.ndarray, np.ndarray, int, np.ndarray]:
        calls.append((design.copy(), y.copy(), kwargs))
        return cast(
            tuple[np.ndarray, np.ndarray, int, np.ndarray],
            real_lstsq(design, y, **kwargs),
        )

    monkeypatch.setattr(volatility, "_scipy_lstsq", spy_lstsq)
    calculate_volatility_diagnostics(
        residuals,
        parameters=_parameters(),
        presample_variance=1.0,
    )
    assert len(calls) == 2
    design, y, kwargs = calls[0]
    squared = np.square(np.asarray(residuals, dtype=np.float64))
    assert design.shape == (90, 11)
    assert np.array_equal(y, squared[10:])
    assert np.array_equal(design[:, 0], np.ones(90))
    for column in range(1, 11):
        assert np.array_equal(design[:, column], squared[10 - column : 100 - column])
    assert kwargs == {
        "check_finite": True,
        "cond": np.finfo(np.float64).eps * max(90, 11),
        "lapack_driver": "gelsd",
        "overwrite_a": False,
        "overwrite_b": False,
    }
    assert calls[1][0].shape == (80, 21)


def test_arch_lm_rank_failure_is_hard_and_lag_10_precedes_lag_20(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    def rank_deficient(
        design: np.ndarray, y: np.ndarray, **_kwargs: object
    ) -> tuple[np.ndarray, np.ndarray, int, np.ndarray]:
        nonlocal calls
        calls += 1
        width = design.shape[1]
        return np.zeros(width), np.array([0.0]), width - 1, np.ones(width)

    monkeypatch.setattr(volatility, "_scipy_lstsq", rank_deficient)
    with pytest.raises(VolatilityFitError) as raised:
        calculate_volatility_diagnostics(
            _residuals(),
            parameters=_parameters(),
            presample_variance=1.0,
        )
    assert raised.value.code == VOLATILITY_RESIDUAL_DIAGNOSTICS_FAILED
    assert calls == 1


def test_arch_lm_never_clips_invalid_negative_r_squared(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def zero_fit(
        design: np.ndarray, _y: np.ndarray, **_kwargs: object
    ) -> tuple[np.ndarray, np.ndarray, int, np.ndarray]:
        width = design.shape[1]
        return np.zeros(width), np.array([0.0]), width, np.ones(width)

    monkeypatch.setattr(volatility, "_scipy_lstsq", zero_fit)
    with pytest.raises(VolatilityFitError) as raised:
        calculate_volatility_diagnostics(
            _residuals(),
            parameters=_parameters(),
            presample_variance=1.0,
        )
    assert raised.value.code == VOLATILITY_RESIDUAL_DIAGNOSTICS_FAILED


def test_residual_mean_and_sample_variance_warning_boundaries_are_exact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _quiet_serial_tests(monkeypatch)
    count = 100

    base = _residuals(count)
    base_mean = math.fsum(base) / count
    centered = tuple(value - base_mean for value in base)
    base_sample_variance = math.fsum(value * value for value in centered) / (count - 1)

    def shaped(mean: float, sample_variance: float) -> tuple[float, ...]:
        scale = math.sqrt(sample_variance / base_sample_variance)
        values = [mean + scale * value for value in centered]
        values[0] += mean * count - math.fsum(values)
        return tuple(values)

    mean_boundary = calculate_volatility_diagnostics(
        shaped(0.05, 1.0),
        parameters=_parameters(),
        presample_variance=1.0,
    )
    mean_across = calculate_volatility_diagnostics(
        shaped(0.050000000001, 1.0),
        parameters=_parameters(),
        presample_variance=1.0,
    )
    assert str(VOLATILITY_RESIDUAL_MEAN_WARNING) not in mean_boundary.finding_codes
    assert str(VOLATILITY_RESIDUAL_MEAN_WARNING) in mean_across.finding_codes

    for boundary in (0.8, 1.2):
        diagnostics = calculate_volatility_diagnostics(
            shaped(0.0, boundary),
            parameters=_parameters(),
            presample_variance=1.0,
        )
        assert str(VOLATILITY_RESIDUAL_SAMPLE_VARIANCE_WARNING) not in diagnostics.finding_codes
    for across in (0.799999999999, 1.200000000001):
        diagnostics = calculate_volatility_diagnostics(
            shaped(0.0, across),
            parameters=_parameters(),
            presample_variance=1.0,
        )
        assert str(VOLATILITY_RESIDUAL_SAMPLE_VARIANCE_WARNING) in diagnostics.finding_codes


def test_serial_pvalue_warning_boundary_is_strictly_below_one_percent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _quiet_serial_tests(monkeypatch, p_value=0.01)
    boundary = calculate_volatility_diagnostics(
        _residuals(), parameters=_parameters(), presample_variance=1.0
    )
    serial_codes = {
        str(VOLATILITY_RESIDUAL_LJUNG_BOX_WARNING),
        str(VOLATILITY_SQUARED_RESIDUAL_LJUNG_BOX_WARNING),
        str(VOLATILITY_ARCH_LM_WARNING),
    }
    assert serial_codes.isdisjoint(boundary.finding_codes)

    _quiet_serial_tests(monkeypatch, p_value=math.nextafter(0.01, 0.0))
    across = calculate_volatility_diagnostics(
        _residuals(), parameters=_parameters(), presample_variance=1.0
    )
    assert serial_codes.issubset(across.finding_codes)


def test_parameter_warning_boundaries_and_symmetric_gamma_exclusion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _quiet_serial_tests(monkeypatch)
    residuals = _residuals()
    at_boundary = calculate_volatility_diagnostics(
        residuals,
        parameters=_parameters(kappa=1e-6, alpha=0.1, gamma=0.1, beta=0.8),
        presample_variance=1.0,
    )
    across_boundary = calculate_volatility_diagnostics(
        residuals,
        parameters=_parameters(
            kappa=math.nextafter(1e-6, math.inf),
            alpha=0.1,
            gamma=0.1,
            beta=0.8,
        ),
        presample_variance=1.0,
    )
    assert str(VOLATILITY_NONNEGATIVITY_BOUNDARY_WARNING) in at_boundary.finding_codes
    assert str(VOLATILITY_NONNEGATIVITY_BOUNDARY_WARNING) not in across_boundary.finding_codes

    at_integration = calculate_volatility_diagnostics(
        residuals,
        parameters=_parameters(alpha=0.099, gamma=0.0, beta=0.9),
        presample_variance=1.0,
    )
    across_integration = calculate_volatility_diagnostics(
        residuals,
        parameters=_parameters(alpha=0.099000000001, gamma=0.0, beta=0.9),
        presample_variance=1.0,
    )
    assert str(VOLATILITY_NEAR_INTEGRATED_WARNING) not in at_integration.finding_codes
    assert str(VOLATILITY_NEAR_INTEGRATED_WARNING) in across_integration.finding_codes

    symmetric = calculate_volatility_diagnostics(
        residuals,
        parameters=_parameters(
            kappa=0.02,
            alpha=0.05,
            beta=0.90,
            specification=VolatilitySpecification.SYMMETRIC_GARCH_1_1,
        ),
        presample_variance=1.0,
    )
    assert symmetric.nonnegativity_boundary_distance == 0.02
    assert str(VOLATILITY_NONNEGATIVITY_BOUNDARY_WARNING) not in symmetric.finding_codes


@pytest.mark.parametrize(
    "residuals",
    (
        tuple(1.0 for _ in range(100)),
        tuple(float("nan") if index == 4 else 1.0 for index in range(100)),
        tuple(0.1 * index for index in range(41)),
    ),
)
def test_degenerate_nonfinite_or_short_diagnostics_fail_closed(
    residuals: tuple[float, ...],
) -> None:
    with pytest.raises(VolatilityFitError) as raised:
        calculate_volatility_diagnostics(
            residuals,
            parameters=_parameters(),
            presample_variance=1.0,
        )
    assert raised.value.code == VOLATILITY_RESIDUAL_DIAGNOSTICS_FAILED
