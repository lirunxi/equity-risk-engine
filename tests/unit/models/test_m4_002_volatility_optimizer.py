"""Focused D120/D122 SLSQP invocation, evidence, and termination tests."""

from __future__ import annotations

import math

import numpy as np
import pytest
from scipy.optimize import LinearConstraint, OptimizeResult  # type: ignore[import-untyped]

import equity_risk_engine.models.volatility as volatility
from equity_risk_engine.models.contracts import (
    VolatilityObjectiveRecordKind,
    VolatilitySpecification,
    VolatilityTerminationCode,
)

RETURNS = tuple(float(0.01 * math.sin(index * index * 0.37)) for index in range(80))
S2 = volatility.compute_presample_variance(RETURNS)


def _accepted_minimize(
    fun: object,
    x0: object,
    *,
    callback: object,
    returned_x: np.ndarray | None = None,
    objective_offset: float = 0.0,
    success: bool = True,
    status: int = 0,
    **_kwargs: object,
) -> OptimizeResult:
    callable_fun = fun  # keep the injected SciPy-shaped boundary explicit in tests
    callable_callback = callback
    coordinates = np.asarray(x0 if returned_x is None else returned_x, dtype=np.float64)
    value = callable_fun(coordinates)  # type: ignore[operator]
    callable_callback(coordinates)  # type: ignore[operator]
    return OptimizeResult(
        x=coordinates,
        fun=float(value) + objective_offset,
        success=success,
        status=status,
        nit=7,
        nfev=19,
        njev=6,
    )


def _attempt(
    minimize_impl: object,
    *,
    specification: VolatilitySpecification = VolatilitySpecification.GJR_GARCH_1_1,
) -> volatility._AttemptOutcome:
    return volatility._run_attempt(
        RETURNS,
        presample_variance=S2,
        specification=specification,
        start_number=1,
        attempt_index=0,
        minimize_impl=minimize_impl,  # type: ignore[arg-type]
    )


def test_exact_slsqp_invocation_coordinates_bounds_constraint_and_counts() -> None:
    captured: dict[str, object] = {}

    def recording_minimize(
        fun: object, x0: object, *, callback: object, **kwargs: object
    ) -> OptimizeResult:
        captured.update(kwargs)
        captured["x0"] = np.asarray(x0).copy()
        return _accepted_minimize(fun, x0, callback=callback)

    outcome = _attempt(recording_minimize)
    attempt = outcome.attempt
    assert attempt.termination_code is VolatilityTerminationCode.ACCEPTED
    assert attempt.iteration_count == 7
    assert attempt.function_evaluation_count == 19
    assert attempt.jacobian_evaluation_count == 6
    assert captured["method"] == "SLSQP"
    assert captured["jac"] == "3-point"
    assert captured["bounds"] == ((0.0, None),) * 4
    assert captured["options"] == {
        "disp": False,
        "finite_diff_rel_step": 6.055454452393343e-06,
        "ftol": 1e-9,
        "maxiter": 2000,
        "workers": 1,
    }
    constraints = captured["constraints"]
    assert isinstance(constraints, tuple) and len(constraints) == 1
    linear = constraints[0]
    assert type(linear) is LinearConstraint
    assert np.array_equal(linear.A, np.asarray([[0.0, 1.0, 0.5, 1.0]]))
    assert np.array_equal(linear.ub, np.asarray([1.0 - 1e-6]))
    assert np.array_equal(linear.lb, np.asarray([-np.inf]))
    assert tuple(record.record_kind for record in attempt.ordered_objective_records) == (
        VolatilityObjectiveRecordKind.INITIAL,
        VolatilityObjectiveRecordKind.CALLBACK,
        VolatilityObjectiveRecordKind.RETURNED,
    )


def test_initialization_table_omega_floor_and_all_four_primary_starts() -> None:
    outcomes = volatility._run_four_starts(
        RETURNS,
        presample_variance=S2,
        specification=VolatilitySpecification.GJR_GARCH_1_1,
        first_attempt_index=0,
        minimize_impl=_accepted_minimize,
    )
    assert tuple(outcome.attempt.start_number for outcome in outcomes) == (1, 2, 3, 4)
    assert tuple(outcome.attempt.attempt_index for outcome in outcomes) == (0, 1, 2, 3)
    expected_coefficients = (
        (0.05, 0.00, 0.90),
        (0.05, 0.10, 0.85),
        (0.10, 0.10, 0.80),
        (0.03, 0.06, 0.92),
    )
    floor = max(1e-12, 1e-8 * S2)
    for outcome, (alpha, gamma, beta) in zip(outcomes, expected_coefficients, strict=True):
        attempt = outcome.attempt
        assert (attempt.initial_alpha, attempt.initial_gamma, attempt.initial_beta) == (
            alpha,
            gamma,
            beta,
        )
        assert attempt.initial_omega == max(
            (1.0 - alpha - beta - gamma / 2.0) * S2,
            floor,
        )
        assert attempt.initial_kappa == attempt.initial_omega / S2


def test_invalid_objective_evaluation_index_is_separate_and_wins_exceptions() -> None:
    def invalid_first_solver_call(
        fun: object, x0: object, *, callback: object, **_kwargs: object
    ) -> OptimizeResult:
        dimension = len(np.asarray(x0))
        fun(np.full(dimension, np.nan))  # type: ignore[operator]
        raise RuntimeError("unreachable")

    first = _attempt(invalid_first_solver_call).attempt
    assert first.termination_code is VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL
    assert first.invalid_trial_evaluation_index == 1
    assert tuple(record.record_index for record in first.ordered_objective_records) == (0,)

    def invalid_callback(
        fun: object, x0: object, *, callback: object, **_kwargs: object
    ) -> OptimizeResult:
        fun(x0)  # type: ignore[operator]
        callback(np.full(len(np.asarray(x0)), np.nan))  # type: ignore[operator]
        raise RuntimeError("unreachable")

    callback_attempt = _attempt(invalid_callback).attempt
    assert callback_attempt.termination_code is VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL
    assert callback_attempt.invalid_trial_evaluation_index == 2
    assert tuple(record.record_index for record in callback_attempt.ordered_objective_records) == (
        0,
    )


def test_invalid_initial_evaluation_has_null_objective_and_index_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def invalid_path(*_args: object, **_kwargs: object) -> tuple[tuple[float, ...], float]:
        raise ArithmeticError("synthetic invalid initial variance")

    monkeypatch.setattr(volatility, "_conditional_variance_path_unchecked", invalid_path)
    attempt = _attempt(_accepted_minimize).attempt
    assert attempt.termination_code is VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL
    assert attempt.initial_objective is None
    assert attempt.ordered_objective_records == ()
    assert attempt.invalid_trial_evaluation_index == 0


def test_optimizer_exception_and_unsuccessful_solver_precedence() -> None:
    def raises(fun: object, x0: object, *, callback: object, **_kwargs: object) -> OptimizeResult:
        raise RuntimeError("synthetic SciPy failure")

    exception = _attempt(raises).attempt
    assert exception.termination_code is VolatilityTerminationCode.OPTIMIZER_EXCEPTION
    assert exception.solver_status_code is None

    def unsuccessful(
        fun: object, x0: object, *, callback: object, **_kwargs: object
    ) -> OptimizeResult:
        return _accepted_minimize(fun, x0, callback=callback, success=False, status=9)

    failed = _attempt(unsuccessful).attempt
    assert failed.termination_code is VolatilityTerminationCode.SOLVER_DID_NOT_CONVERGE
    assert failed.solver_status_code == 9
    assert failed.returned_objective is not None


def test_nonfinite_returned_point_is_json_safe_and_sorted() -> None:
    def nonfinite(
        fun: object, x0: object, *, callback: object, **_kwargs: object
    ) -> OptimizeResult:
        coordinates = np.asarray(x0, dtype=np.float64).copy()
        coordinates[0] = np.nan
        return OptimizeResult(
            x=coordinates,
            fun=np.nan,
            success=True,
            status=0,
            nit=1,
            nfev=1,
            njev=1,
        )

    attempt = _attempt(nonfinite).attempt
    assert attempt.termination_code is VolatilityTerminationCode.RETURNED_POINT_NONFINITE
    assert attempt.returned_kappa is None
    assert attempt.returned_omega is None
    assert attempt.returned_objective is None
    assert attempt.returned_nonfinite_fields == (
        "returned_kappa",
        "returned_objective",
        "returned_omega",
    )
    assert attempt.invalid_trial_evaluation_index is None


def test_returned_invalid_variance_uses_evaluator_index_not_nonfinite_field() -> None:
    def invalid_recursion(
        fun: object, x0: object, *, callback: object, **_kwargs: object
    ) -> OptimizeResult:
        return OptimizeResult(
            x=np.zeros(4),
            fun=0.0,
            success=True,
            status=0,
            nit=1,
            nfev=1,
            njev=1,
        )

    attempt = _attempt(invalid_recursion).attempt
    assert attempt.termination_code is VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL
    assert attempt.invalid_trial_evaluation_index == 1
    assert attempt.returned_objective is None
    assert attempt.returned_nonfinite_fields == ()


def test_invalid_trial_wins_collision_with_unqualified_solver_status() -> None:
    def invalid_recursion_and_status(
        fun: object, x0: object, *, callback: object, **_kwargs: object
    ) -> OptimizeResult:
        return OptimizeResult(
            x=np.zeros(4),
            fun=0.0,
            success=True,
            status=999,
            nit=1,
            nfev=1,
            njev=1,
        )

    attempt = _attempt(invalid_recursion_and_status).attempt
    assert attempt.termination_code is VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL
    assert attempt.invalid_trial_evaluation_index == 1
    assert attempt.solver_status_code is None
    assert attempt.returned_kappa is None


def test_parameter_relative_change_and_reconciliation_stages_are_ordered() -> None:
    invalid_parameters = np.asarray([0.1, 0.8, 0.4, 0.1], dtype=np.float64)

    def constraint_failure(
        fun: object, x0: object, *, callback: object, **_kwargs: object
    ) -> OptimizeResult:
        return _accepted_minimize(fun, x0, callback=callback, returned_x=invalid_parameters)

    constraint = _attempt(constraint_failure).attempt
    assert constraint.termination_code is VolatilityTerminationCode.PARAMETER_CONSTRAINT_FAILED
    assert constraint.constraint_margin is not None and constraint.constraint_margin < 0.0
    assert constraint.minimum_conditional_variance is None

    returned = np.asarray([0.05, 0.12, 0.08, 0.75], dtype=np.float64)

    def relative_failure(
        fun: object, x0: object, *, callback: object, **_kwargs: object
    ) -> OptimizeResult:
        # The callback records x0, while the returned point materially differs.
        callable_fun = fun
        callable_callback = callback
        callable_fun(x0)  # type: ignore[operator]
        callable_callback(x0)  # type: ignore[operator]
        returned_value = callable_fun(returned)  # type: ignore[operator]
        return OptimizeResult(
            x=returned,
            fun=returned_value,
            success=True,
            status=0,
            nit=2,
            nfev=3,
            njev=1,
        )

    relative = _attempt(relative_failure).attempt
    assert relative.termination_code is VolatilityTerminationCode.RELATIVE_OBJECTIVE_CHANGE_FAILED
    assert relative.relative_objective_change is not None
    assert relative.objective_reconciliation_residual is None

    def reconciliation_failure(
        fun: object, x0: object, *, callback: object, **_kwargs: object
    ) -> OptimizeResult:
        value = fun(x0)  # type: ignore[operator]
        callback(x0)  # type: ignore[operator]
        return OptimizeResult(
            x=np.asarray(x0),
            fun=float(value) + 1e-12,
            success=True,
            status=0,
            nit=1,
            nfev=2,
            njev=1,
        )

    reconciliation = _attempt(reconciliation_failure).attempt
    assert reconciliation.termination_code is (
        VolatilityTerminationCode.OBJECTIVE_RECONCILIATION_FAILED
    )
    assert reconciliation.relative_objective_change is not None
    assert reconciliation.relative_objective_change <= 1e-9
    assert reconciliation.objective_reconciliation_residual is not None


def test_independent_conditional_variance_postcheck_has_its_own_termination(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_path = volatility._conditional_variance_path_unchecked
    calls = 0

    def fails_only_postcheck(*args: object, **kwargs: object) -> tuple[tuple[float, ...], float]:
        nonlocal calls
        calls += 1
        if calls == 5:
            return (-1.0,) * len(RETURNS), -1.0
        return real_path(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(
        volatility,
        "_conditional_variance_path_unchecked",
        fails_only_postcheck,
    )
    attempt = _attempt(_accepted_minimize).attempt
    assert calls == 5
    assert attempt.termination_code is (
        VolatilityTerminationCode.CONDITIONAL_VARIANCE_POSTCHECK_FAILED
    )
    assert attempt.constraint_margin is not None
    assert attempt.minimum_conditional_variance == -1.0
    assert attempt.one_step_forecast_variance == -1.0
    assert attempt.relative_objective_change is None


def test_exact_objective_tie_selects_lowest_start_number() -> None:
    fixed = np.asarray([0.04, 0.08, 0.10, 0.84], dtype=np.float64)

    def tied(fun: object, x0: object, *, callback: object, **_kwargs: object) -> OptimizeResult:
        return _accepted_minimize(fun, x0, callback=callback, returned_x=fixed)

    outcomes = volatility._run_four_starts(
        RETURNS,
        presample_variance=S2,
        specification=VolatilitySpecification.GJR_GARCH_1_1,
        first_attempt_index=0,
        minimize_impl=tied,
    )
    accepted = tuple(
        outcome
        for outcome in outcomes
        if outcome.attempt.termination_code is VolatilityTerminationCode.ACCEPTED
    )
    selected = min(
        accepted,
        key=lambda outcome: (
            outcome.attempt.returned_objective,
            outcome.attempt.start_number,
        ),
    )
    assert len(accepted) == 4
    assert len({outcome.attempt.returned_objective for outcome in accepted}) == 1
    assert selected.attempt.start_number == 1
