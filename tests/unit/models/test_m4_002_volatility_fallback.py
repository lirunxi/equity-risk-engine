"""Focused D120 symmetric-fallback sequencing and hard-failure tests."""

from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np
import pytest
from scipy.optimize import OptimizeResult  # type: ignore[import-untyped]

import equity_risk_engine.models.volatility as volatility
from equity_risk_engine.models.contracts import (
    VolatilitySpecification,
    VolatilityTerminationCode,
)
from equity_risk_engine.models.volatility import (
    SYMMETRIC_GARCH_CALIBRATION_FALLBACK,
    VOLATILITY_CALIBRATION_FAILED,
    VOLATILITY_PRESAMPLE_VARIANCE_INVALID,
    VOLATILITY_RESIDUAL_DIAGNOSTICS_FAILED,
    VolatilityFactorInput,
    VolatilityFitError,
    VolatilityReturnPoint,
    fit_conditional_volatility_factor,
)


def _factor_input(*, constant: bool = False) -> VolatilityFactorInput:
    start = date(2025, 1, 1)
    return VolatilityFactorInput(
        risk_factor_id="risk-fallback",
        return_snapshot_id="snapshot-fallback",
        forecast_session=date(2026, 1, 1),
        ordered_points=tuple(
            VolatilityReturnPoint(
                source_session=start + timedelta(days=index),
                source_schedule_index=index,
                source_return_id=f"return-{index}",
                return_value=(
                    0.01
                    if constant
                    else float(0.012 * math.sin(index * 0.71) + 0.007 * math.cos(index * 0.19))
                ),
            )
            for index in range(160)
        ),
    )


def _solver_result(
    fun: object,
    x0: object,
    *,
    callback: object,
    success: bool,
    status: int,
) -> OptimizeResult:
    value = fun(x0)  # type: ignore[operator]
    callback(x0)  # type: ignore[operator]
    return OptimizeResult(
        x=np.asarray(x0, dtype=np.float64),
        fun=value,
        success=success,
        status=status,
        nit=1,
        nfev=2,
        njev=1,
    )


def test_symmetric_fallback_runs_only_after_all_four_primary_failures() -> None:
    dimensions: list[int] = []

    def primary_fails_symmetric_succeeds(
        fun: object, x0: object, *, callback: object, **_kwargs: object
    ) -> OptimizeResult:
        dimension = len(np.asarray(x0))
        dimensions.append(dimension)
        return _solver_result(
            fun,
            x0,
            callback=callback,
            success=dimension == 3,
            status=0 if dimension == 3 else 9,
        )

    result = fit_conditional_volatility_factor(
        _factor_input(),
        symmetric_fallback_enabled=True,
        _minimize_impl=primary_fails_symmetric_succeeds,
    )
    assert dimensions == [4, 4, 4, 4, 3, 3, 3, 3]
    assert result.selected_specification is VolatilitySpecification.SYMMETRIC_GARCH_1_1
    assert result.fallback_used is True
    assert len(result.ordered_optimizer_attempts) == 8
    assert tuple(attempt.attempt_index for attempt in result.ordered_optimizer_attempts) == tuple(
        range(8)
    )
    assert result.primary_failure_codes == (VolatilityTerminationCode.SOLVER_DID_NOT_CONVERGE,) * 4
    assert SYMMETRIC_GARCH_CALIBRATION_FALLBACK in result.finding_codes
    assert result.parameters.gamma == 0.0
    assert sum(attempt.selected for attempt in result.ordered_optimizer_attempts) == 1


def test_disabled_fallback_stops_after_four_primary_attempts() -> None:
    dimensions: list[int] = []

    def all_fail(fun: object, x0: object, *, callback: object, **_kwargs: object) -> OptimizeResult:
        dimensions.append(len(np.asarray(x0)))
        return _solver_result(fun, x0, callback=callback, success=False, status=9)

    with pytest.raises(VolatilityFitError) as raised:
        fit_conditional_volatility_factor(
            _factor_input(),
            symmetric_fallback_enabled=False,
            _minimize_impl=all_fail,
        )
    assert raised.value.code == VOLATILITY_CALIBRATION_FAILED
    assert dimensions == [4, 4, 4, 4]
    assert len(raised.value.ordered_optimizer_attempts) == 4


def test_enabled_fallback_retains_eight_failures_when_both_specs_fail() -> None:
    dimensions: list[int] = []

    def all_fail(fun: object, x0: object, *, callback: object, **_kwargs: object) -> OptimizeResult:
        dimensions.append(len(np.asarray(x0)))
        return _solver_result(fun, x0, callback=callback, success=False, status=8)

    with pytest.raises(VolatilityFitError) as raised:
        fit_conditional_volatility_factor(
            _factor_input(),
            symmetric_fallback_enabled=True,
            _minimize_impl=all_fail,
        )
    assert raised.value.code == VOLATILITY_CALIBRATION_FAILED
    assert dimensions == [4, 4, 4, 4, 3, 3, 3, 3]
    assert len(raised.value.ordered_optimizer_attempts) == 8
    assert (
        tuple(attempt.specification for attempt in raised.value.ordered_optimizer_attempts)
        == (VolatilitySpecification.GJR_GARCH_1_1,) * 4
        + (VolatilitySpecification.SYMMETRIC_GARCH_1_1,) * 4
    )


def test_any_primary_success_suppresses_symmetric_fallback_but_not_other_primary_starts() -> None:
    dimensions: list[int] = []

    def fourth_primary_only(
        fun: object, x0: object, *, callback: object, **_kwargs: object
    ) -> OptimizeResult:
        coordinates = np.asarray(x0, dtype=np.float64)
        dimensions.append(len(coordinates))
        succeeds = bool(len(coordinates) == 4 and coordinates[-1] == 0.92)
        return _solver_result(
            fun,
            x0,
            callback=callback,
            success=succeeds,
            status=0 if succeeds else 9,
        )

    result = fit_conditional_volatility_factor(
        _factor_input(),
        symmetric_fallback_enabled=True,
        _minimize_impl=fourth_primary_only,
    )
    assert dimensions == [4, 4, 4, 4]
    assert result.fallback_used is False
    assert result.selected_start_number == 4
    assert result.primary_failure_codes == ()
    assert SYMMETRIC_GARCH_CALIBRATION_FALLBACK not in result.finding_codes


def test_selected_primary_diagnostic_failure_never_activates_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dimensions: list[int] = []

    def all_primary_succeed(
        fun: object, x0: object, *, callback: object, **_kwargs: object
    ) -> OptimizeResult:
        dimensions.append(len(np.asarray(x0)))
        return _solver_result(fun, x0, callback=callback, success=True, status=0)

    def diagnostics_fail(*_args: object, **_kwargs: object) -> object:
        raise VolatilityFitError(
            VOLATILITY_RESIDUAL_DIAGNOSTICS_FAILED,
            field="synthetic_diagnostics",
        )

    monkeypatch.setattr(volatility, "calculate_volatility_diagnostics", diagnostics_fail)
    with pytest.raises(VolatilityFitError) as raised:
        fit_conditional_volatility_factor(
            _factor_input(),
            symmetric_fallback_enabled=True,
            _minimize_impl=all_primary_succeed,
        )
    assert raised.value.code == VOLATILITY_RESIDUAL_DIAGNOSTICS_FAILED
    assert dimensions == [4, 4, 4, 4]
    assert len(raised.value.ordered_optimizer_attempts) == 4
    assert sum(attempt.selected for attempt in raised.value.ordered_optimizer_attempts) == 1


def test_invalid_presample_variance_never_invokes_optimizer_or_stale_state() -> None:
    calls = 0

    def must_not_run(
        fun: object, x0: object, *, callback: object, **_kwargs: object
    ) -> OptimizeResult:
        nonlocal calls
        calls += 1
        raise AssertionError("optimizer must not run")

    with pytest.raises(VolatilityFitError) as raised:
        fit_conditional_volatility_factor(
            _factor_input(constant=True),
            symmetric_fallback_enabled=True,
            _minimize_impl=must_not_run,
        )
    assert raised.value.code == VOLATILITY_PRESAMPLE_VARIANCE_INVALID
    assert raised.value.ordered_optimizer_attempts == ()
    assert calls == 0


def test_injected_fit_repeats_without_cross_factor_or_warm_state() -> None:
    calls: list[tuple[float, ...]] = []

    def deterministic(
        fun: object, x0: object, *, callback: object, **_kwargs: object
    ) -> OptimizeResult:
        calls.append(tuple(float(value) for value in np.asarray(x0)))
        return _solver_result(fun, x0, callback=callback, success=True, status=0)

    first = fit_conditional_volatility_factor(
        _factor_input(),
        symmetric_fallback_enabled=True,
        _minimize_impl=deterministic,
    )
    first_calls = tuple(calls)
    calls.clear()
    second = fit_conditional_volatility_factor(
        _factor_input(),
        symmetric_fallback_enabled=True,
        _minimize_impl=deterministic,
    )
    assert first == second
    assert tuple(calls) == first_calls
