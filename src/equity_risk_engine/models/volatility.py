"""Deterministic D120/D122 one-factor conditional-volatility boundary.

This module owns the numerical GJR-GARCH/GARCH fit only.  It deliberately does not
construct the public FHS fitted state, normalize residual matrices, generate scenarios,
or perform valuation, risk, persistence, provider, or user-interface work.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from datetime import date
from typing import Final, Protocol, cast

import numpy as np
import numpy.typing as npt
from scipy import linalg as _scipy_linalg  # type: ignore[import-untyped]
from scipy.optimize import (  # type: ignore[import-untyped]
    LinearConstraint,
    OptimizeResult,
    minimize,
)
from scipy.stats import chi2  # type: ignore[import-untyped]

from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.vocabulary import FindingCode
from equity_risk_engine.models.contracts import (
    VOLATILITY_DIAGNOSTICS_POLICY_ID,
    VolatilityObjectiveRecord,
    VolatilityObjectiveRecordKind,
    VolatilityOptimizerAttempt,
    VolatilityResidualDiagnostics,
    VolatilitySpecification,
    VolatilityTerminationCode,
)

INITIALIZATION_FLOOR_ABSOLUTE: Final = 1e-12
INITIALIZATION_FLOOR_RELATIVE: Final = 1e-8
STATIONARITY_MARGIN: Final = 1e-6
NEAR_INTEGRATED_THRESHOLD: Final = 0.999
NONNEGATIVITY_WARNING_DISTANCE: Final = 1e-6
RELATIVE_OBJECTIVE_TOLERANCE: Final = 1e-9
OBJECTIVE_RECONCILIATION_EPS_MULTIPLIER: Final = 256.0
FINITE_DIFFERENCE_RELATIVE_STEP: Final = 6.055454452393343e-06
SLSQP_MAX_ITERATIONS: Final = 2000
SLSQP_FTOL: Final = 1e-9

VOLATILITY_RESIDUAL_MEAN_WARNING: Final = FindingCode("VOLATILITY_RESIDUAL_MEAN_WARNING")
VOLATILITY_RESIDUAL_SAMPLE_VARIANCE_WARNING: Final = FindingCode(
    "VOLATILITY_RESIDUAL_SAMPLE_VARIANCE_WARNING"
)
VOLATILITY_RESIDUAL_LJUNG_BOX_WARNING: Final = FindingCode("VOLATILITY_RESIDUAL_LJUNG_BOX_WARNING")
VOLATILITY_SQUARED_RESIDUAL_LJUNG_BOX_WARNING: Final = FindingCode(
    "VOLATILITY_SQUARED_RESIDUAL_LJUNG_BOX_WARNING"
)
VOLATILITY_ARCH_LM_WARNING: Final = FindingCode("VOLATILITY_ARCH_LM_WARNING")
VOLATILITY_NONNEGATIVITY_BOUNDARY_WARNING: Final = FindingCode(
    "VOLATILITY_NONNEGATIVITY_BOUNDARY_WARNING"
)
VOLATILITY_NEAR_INTEGRATED_WARNING: Final = FindingCode("VOLATILITY_NEAR_INTEGRATED_WARNING")
SYMMETRIC_GARCH_CALIBRATION_FALLBACK: Final = FindingCode("SYMMETRIC_GARCH_CALIBRATION_FALLBACK")

VOLATILITY_PRESAMPLE_VARIANCE_INVALID: Final = FindingCode("VOLATILITY_PRESAMPLE_VARIANCE_INVALID")
VOLATILITY_CALIBRATION_FAILED: Final = FindingCode("VOLATILITY_CALIBRATION_FAILED")
VOLATILITY_RESIDUAL_DIAGNOSTICS_FAILED: Final = FindingCode(
    "VOLATILITY_RESIDUAL_DIAGNOSTICS_FAILED"
)
MODEL_FIT_REQUEST_INVALID: Final = FindingCode("MODEL_FIT_REQUEST_INVALID")

_STARTS: Final[tuple[tuple[float, float, float], ...]] = (
    (0.05, 0.00, 0.90),
    (0.05, 0.10, 0.85),
    (0.10, 0.10, 0.80),
    (0.03, 0.06, 0.92),
)
_RETURNED_PARAMETER_FIELDS: Final[tuple[str, ...]] = (
    "returned_kappa",
    "returned_alpha",
    "returned_gamma",
    "returned_beta",
)

Float64Vector = npt.NDArray[np.float64]
_scipy_lstsq = _scipy_linalg.lstsq


class _Minimize(Protocol):
    def __call__(
        self,
        fun: object,
        x0: object,
        *,
        method: str,
        jac: str,
        bounds: object,
        constraints: object,
        callback: object,
        options: dict[str, object],
    ) -> OptimizeResult: ...


@dataclass(frozen=True, slots=True)
class VolatilityReturnPoint:
    """One accepted, ordered return observation with immutable source lineage."""

    source_session: date
    source_schedule_index: int
    source_return_id: str
    return_value: float

    def __post_init__(self) -> None:
        if type(self.source_session) is not date:
            raise ValueError("source_session must be a date")
        if type(self.source_schedule_index) is not int or self.source_schedule_index < 0:
            raise ValueError("source_schedule_index must be a non-negative integer")
        try:
            source_return_id = normalize_identifier(self.source_return_id)
        except ValueError:
            raise ValueError("source_return_id must be a valid identifier") from None
        if type(self.return_value) is not float or not math.isfinite(self.return_value):
            raise ValueError("return_value must be a finite Python float")
        object.__setattr__(self, "source_return_id", source_return_id)
        object.__setattr__(self, "return_value", _canonical_zero(self.return_value))


@dataclass(frozen=True, slots=True)
class VolatilityFactorInput:
    """One factor's exact estimation window and as-of boundary."""

    risk_factor_id: str
    return_snapshot_id: str
    forecast_session: date
    ordered_points: tuple[VolatilityReturnPoint, ...]

    def __post_init__(self) -> None:
        try:
            risk_factor_id = normalize_identifier(self.risk_factor_id)
            return_snapshot_id = normalize_identifier(self.return_snapshot_id)
        except ValueError:
            raise ValueError("factor and snapshot IDs must be valid identifiers") from None
        if type(self.forecast_session) is not date:
            raise ValueError("forecast_session must be a date")
        if (
            type(self.ordered_points) is not tuple
            or len(self.ordered_points) < 2
            or any(type(point) is not VolatilityReturnPoint for point in self.ordered_points)
        ):
            raise ValueError("ordered_points must contain at least two return points")
        order = tuple(
            (point.source_session, point.source_schedule_index) for point in self.ordered_points
        )
        if order != tuple(sorted(order)) or len(set(order)) != len(order):
            raise ValueError("ordered_points must be strictly ordered and unique")
        source_ids = tuple(point.source_return_id for point in self.ordered_points)
        if len(set(source_ids)) != len(source_ids):
            raise ValueError("source_return_id values must be unique")
        if any(point.source_session > self.forecast_session for point in self.ordered_points):
            raise ValueError("return observations cannot be after the forecast session")
        object.__setattr__(self, "risk_factor_id", risk_factor_id)
        object.__setattr__(self, "return_snapshot_id", return_snapshot_id)

    @property
    def ordered_returns(self) -> tuple[float, ...]:
        return tuple(point.return_value for point in self.ordered_points)


@dataclass(frozen=True, slots=True)
class VolatilityParameters:
    """One finite GJR-GARCH or symmetric GARCH parameter point."""

    specification: VolatilitySpecification
    omega: float
    alpha: float
    gamma: float
    beta: float

    def __post_init__(self) -> None:
        if type(self.specification) is not VolatilitySpecification:
            raise ValueError("specification must be a VolatilitySpecification")
        for field in ("omega", "alpha", "gamma", "beta"):
            value = getattr(self, field)
            if type(value) is not float or not math.isfinite(value):
                raise ValueError(f"{field} must be a finite Python float")
            object.__setattr__(self, field, _canonical_zero(value))
        if self.specification is VolatilitySpecification.SYMMETRIC_GARCH_1_1 and self.gamma != 0.0:
            raise ValueError("symmetric GARCH requires gamma exactly zero")

    @property
    def persistence(self) -> float:
        return self.alpha + self.beta + self.gamma / 2.0


@dataclass(frozen=True, slots=True)
class ConditionalVolatilityFitResult:
    """Internal successful one-factor calibration and diagnostic evidence."""

    risk_factor_id: str
    return_snapshot_id: str
    selected_specification: VolatilitySpecification
    parameters: VolatilityParameters
    presample_variance: float
    initialization_floor: float
    conditional_variances: tuple[float, ...]
    one_step_forecast_variance: float
    raw_standardized_residuals: tuple[float, ...]
    residual_diagnostics: VolatilityResidualDiagnostics
    ordered_optimizer_attempts: tuple[VolatilityOptimizerAttempt, ...]
    selected_attempt_index: int
    selected_start_number: int
    primary_failure_codes: tuple[VolatilityTerminationCode, ...]
    fallback_used: bool
    finding_codes: tuple[FindingCode, ...]


class VolatilityFitError(ValueError):
    """Typed, evidence-retaining hard failure for the bounded volatility fit."""

    __slots__ = ("code", "field", "ordered_optimizer_attempts")

    def __init__(
        self,
        code: FindingCode,
        *,
        field: str,
        ordered_optimizer_attempts: tuple[VolatilityOptimizerAttempt, ...] = (),
    ) -> None:
        self.code = code
        self.field = field
        self.ordered_optimizer_attempts = ordered_optimizer_attempts
        super().__init__(f"{code}: invalid {field}")


class _InvalidNumericalTrial(ArithmeticError):
    __slots__ = ("evaluation_index",)

    def __init__(self, evaluation_index: int) -> None:
        self.evaluation_index = evaluation_index
        super().__init__(f"invalid numerical trial at evaluation {evaluation_index}")


@dataclass(slots=True)
class _Evaluator:
    returns: tuple[float, ...]
    presample_variance: float
    specification: VolatilitySpecification
    next_evaluation_index: int = 0
    invalid_trial_evaluation_index: int | None = None

    def evaluate(self, coordinates: object) -> tuple[float, tuple[float, ...], float]:
        evaluation_index = self.next_evaluation_index
        self.next_evaluation_index += 1
        try:
            parameters = _parameters_from_coordinates(
                coordinates,
                specification=self.specification,
                presample_variance=self.presample_variance,
            )
            path, forecast = _conditional_variance_path_unchecked(
                self.returns,
                presample_variance=self.presample_variance,
                parameters=parameters,
            )
            objective = _objective_from_path(self.returns, path)
        except (ArithmeticError, TypeError, ValueError, OverflowError):
            if self.invalid_trial_evaluation_index is None:
                self.invalid_trial_evaluation_index = evaluation_index
            raise _InvalidNumericalTrial(self.invalid_trial_evaluation_index) from None
        return objective, path, forecast


@dataclass(frozen=True, slots=True)
class _AttemptOutcome:
    attempt: VolatilityOptimizerAttempt
    parameters: VolatilityParameters | None
    conditional_variances: tuple[float, ...] | None


def _canonical_zero(value: float) -> float:
    return 0.0 if value == 0.0 else value


def _finite_float(value: object, *, field: str) -> float:
    if type(value) is not float or not math.isfinite(value):
        raise VolatilityFitError(MODEL_FIT_REQUEST_INVALID, field=field)
    return _canonical_zero(value)


def compute_presample_variance(returns: object) -> float:
    """Return the exact unbiased binary64 sample variance; fail closed otherwise."""

    if (
        type(returns) is not tuple
        or len(returns) < 2
        or any(type(value) is not float or not math.isfinite(value) for value in returns)
    ):
        raise VolatilityFitError(VOLATILITY_PRESAMPLE_VARIANCE_INVALID, field="returns")
    values = cast(tuple[float, ...], returns)
    try:
        mean = math.fsum(values) / len(values)
        squared = math.fsum((value - mean) * (value - mean) for value in values)
        variance = squared / (len(values) - 1)
    except (ArithmeticError, OverflowError):
        raise VolatilityFitError(
            VOLATILITY_PRESAMPLE_VARIANCE_INVALID, field="presample_variance"
        ) from None
    if not math.isfinite(variance) or variance <= 0.0:
        raise VolatilityFitError(VOLATILITY_PRESAMPLE_VARIANCE_INVALID, field="presample_variance")
    return variance


def _validate_math_inputs(
    returns: object,
    presample_variance: object,
    parameters: object,
) -> tuple[tuple[float, ...], float, VolatilityParameters]:
    if (
        type(returns) is not tuple
        or not returns
        or any(type(value) is not float or not math.isfinite(value) for value in returns)
    ):
        raise VolatilityFitError(MODEL_FIT_REQUEST_INVALID, field="returns")
    if type(presample_variance) is not float or not math.isfinite(presample_variance):
        raise VolatilityFitError(MODEL_FIT_REQUEST_INVALID, field="presample_variance")
    if presample_variance <= 0.0:
        raise VolatilityFitError(VOLATILITY_PRESAMPLE_VARIANCE_INVALID, field="presample_variance")
    if type(parameters) is not VolatilityParameters:
        raise VolatilityFitError(MODEL_FIT_REQUEST_INVALID, field="parameters")
    return cast(tuple[float, ...], returns), presample_variance, parameters


def _conditional_variance_path_unchecked(
    returns: tuple[float, ...],
    *,
    presample_variance: float,
    parameters: VolatilityParameters,
) -> tuple[tuple[float, ...], float]:
    variance = presample_variance
    path: list[float] = []
    for return_value in returns:
        if not math.isfinite(variance) or variance <= 0.0:
            raise ArithmeticError("conditional variance is not finite and positive")
        path.append(_canonical_zero(variance))
        squared_return = return_value * return_value
        variance = (
            parameters.omega
            + parameters.alpha * squared_return
            + parameters.gamma * (return_value < 0.0) * squared_return
            + parameters.beta * variance
        )
    if not math.isfinite(variance) or variance <= 0.0:
        raise ArithmeticError("forecast variance is not finite and positive")
    return tuple(path), _canonical_zero(variance)


def conditional_variance_path(
    returns: object,
    *,
    presample_variance: object,
    parameters: object,
) -> tuple[tuple[float, ...], float]:
    """Filter one ordered return vector and return ``h[1..n]`` plus ``h[n+1]``."""

    checked_returns, checked_variance, checked_parameters = _validate_math_inputs(
        returns, presample_variance, parameters
    )
    try:
        return _conditional_variance_path_unchecked(
            checked_returns,
            presample_variance=checked_variance,
            parameters=checked_parameters,
        )
    except ArithmeticError:
        raise VolatilityFitError(
            VOLATILITY_CALIBRATION_FAILED, field="conditional_variance"
        ) from None


def filter_conditional_volatility(
    returns: object,
    *,
    presample_variance: object,
    parameters: object,
) -> tuple[float, ...]:
    """The four-operation boundary's filter operation: return only ``h[1..n]``."""

    path, _ = conditional_variance_path(
        returns,
        presample_variance=presample_variance,
        parameters=parameters,
    )
    return path


def forecast_one_step_volatility(
    *,
    parameters: object,
    latest_return: object,
    latest_variance: object,
) -> float:
    """The four-operation boundary's one-step forecast from the latest filtered state."""

    if (
        type(parameters) is not VolatilityParameters
        or type(latest_return) is not float
        or type(latest_variance) is not float
        or not math.isfinite(latest_return)
        or not math.isfinite(latest_variance)
        or latest_variance <= 0.0
    ):
        raise VolatilityFitError(MODEL_FIT_REQUEST_INVALID, field="forecast_inputs")
    squared_return = latest_return * latest_return
    forecast = (
        parameters.omega
        + parameters.alpha * squared_return
        + parameters.gamma * (latest_return < 0.0) * squared_return
        + parameters.beta * latest_variance
    )
    if not math.isfinite(forecast) or forecast <= 0.0:
        raise VolatilityFitError(VOLATILITY_CALIBRATION_FAILED, field="one_step_forecast_variance")
    return _canonical_zero(forecast)


def _objective_from_path(returns: tuple[float, ...], path: tuple[float, ...]) -> float:
    try:
        terms = (
            0.5
            * (
                math.log(2.0 * math.pi)
                + math.log(variance)
                + return_value * return_value / variance
            )
            for return_value, variance in zip(returns, path, strict=True)
        )
        objective = math.fsum(terms) / len(returns)
    except (ArithmeticError, OverflowError, ValueError):
        raise ArithmeticError("objective is invalid") from None
    if not math.isfinite(objective):
        raise ArithmeticError("objective is non-finite")
    return _canonical_zero(objective)


def gaussian_qmle_average_nll(
    returns: object,
    *,
    presample_variance: object,
    parameters: object,
) -> float:
    """Compute the constant-including, per-observation zero-mean Gaussian QMLE."""

    checked_returns, checked_variance, checked_parameters = _validate_math_inputs(
        returns, presample_variance, parameters
    )
    try:
        path, _ = _conditional_variance_path_unchecked(
            checked_returns,
            presample_variance=checked_variance,
            parameters=checked_parameters,
        )
        return _objective_from_path(checked_returns, path)
    except ArithmeticError:
        raise VolatilityFitError(VOLATILITY_CALIBRATION_FAILED, field="objective") from None


def raw_standardized_residuals(returns: object, conditional_variances: object) -> tuple[float, ...]:
    """Return raw fitted residuals without the M4-003 centering/scaling step."""

    if (
        type(returns) is not tuple
        or type(conditional_variances) is not tuple
        or not returns
        or len(returns) != len(conditional_variances)
    ):
        raise VolatilityFitError(MODEL_FIT_REQUEST_INVALID, field="residual_inputs")
    residuals: list[float] = []
    for return_value, variance in zip(returns, conditional_variances, strict=True):
        if (
            type(return_value) is not float
            or type(variance) is not float
            or not math.isfinite(return_value)
            or not math.isfinite(variance)
            or variance <= 0.0
        ):
            raise VolatilityFitError(
                VOLATILITY_RESIDUAL_DIAGNOSTICS_FAILED, field="residual_inputs"
            )
        residual = return_value / math.sqrt(variance)
        if not math.isfinite(residual):
            raise VolatilityFitError(
                VOLATILITY_RESIDUAL_DIAGNOSTICS_FAILED, field="raw_standardized_residual"
            )
        residuals.append(_canonical_zero(residual))
    return tuple(residuals)


def _autocorrelation(series: tuple[float, ...], lag: int) -> float:
    mean = math.fsum(series) / len(series)
    centered = tuple(value - mean for value in series)
    denominator = math.fsum(value * value for value in centered)
    if not math.isfinite(denominator) or denominator <= 0.0 or lag >= len(series):
        raise ArithmeticError("autocorrelation denominator is invalid")
    numerator = math.fsum(
        centered[index] * centered[index - lag] for index in range(lag, len(series))
    )
    result = numerator / denominator
    if not math.isfinite(result):
        raise ArithmeticError("autocorrelation is invalid")
    return _canonical_zero(result)


def _ljung_box(series: tuple[float, ...], lag: int) -> tuple[float, float]:
    n = len(series)
    if lag >= n:
        raise ArithmeticError("Ljung-Box lag is unavailable")
    total = math.fsum(
        _autocorrelation(series, current_lag) ** 2 / (n - current_lag)
        for current_lag in range(1, lag + 1)
    )
    statistic = n * (n + 2) * total
    p_value = float(chi2.sf(statistic, lag))
    if (
        not math.isfinite(statistic)
        or statistic < 0.0
        or not math.isfinite(p_value)
        or not 0.0 <= p_value <= 1.0
    ):
        raise ArithmeticError("Ljung-Box result is invalid")
    return _canonical_zero(statistic), _canonical_zero(p_value)


def _arch_lm(residuals: tuple[float, ...], lag: int) -> tuple[float, float]:
    squared = np.square(np.asarray(residuals, dtype=np.float64))
    n = len(residuals)
    row_count = n - lag
    if row_count <= lag + 1:
        raise ArithmeticError("ARCH-LM has insufficient rows")
    y = np.array(squared[lag:], dtype=np.float64, order="C", copy=True)
    design = np.empty((row_count, lag + 1), dtype=np.float64, order="C")
    design[:, 0] = 1.0
    for column in range(1, lag + 1):
        design[:, column] = squared[lag - column : n - column]
    try:
        coefficients, _, rank, singular_values = _scipy_lstsq(
            design,
            y,
            cond=np.finfo(np.float64).eps * max(row_count, lag + 1),
            lapack_driver="gelsd",
            overwrite_a=False,
            overwrite_b=False,
            check_finite=True,
        )
    except Exception:  # qualified SciPy solver failures map to one hard diagnostic finding
        raise ArithmeticError("ARCH-LM least squares failed") from None
    fitted = design @ coefficients
    residual = y - fitted
    y_mean = math.fsum(float(value) for value in y) / row_count
    sse = math.fsum(float(value) * float(value) for value in residual)
    tss = math.fsum((float(value) - y_mean) ** 2 for value in y)
    if (
        rank != lag + 1
        or not bool(np.all(np.isfinite(coefficients)))
        or not bool(np.all(np.isfinite(singular_values)))
        or not bool(np.all(np.isfinite(fitted)))
        or not bool(np.all(np.isfinite(residual)))
        or not math.isfinite(sse)
        or not math.isfinite(tss)
        or tss <= 0.0
    ):
        raise ArithmeticError("ARCH-LM regression evidence is invalid")
    r_squared = 1.0 - sse / tss
    if not math.isfinite(r_squared) or not 0.0 <= r_squared <= 1.0:
        raise ArithmeticError("ARCH-LM R-squared is invalid")
    statistic = row_count * r_squared
    p_value = float(chi2.sf(statistic, lag))
    if (
        not math.isfinite(statistic)
        or statistic < 0.0
        or not math.isfinite(p_value)
        or not 0.0 <= p_value <= 1.0
    ):
        raise ArithmeticError("ARCH-LM result is invalid")
    return _canonical_zero(statistic), _canonical_zero(p_value)


def calculate_volatility_diagnostics(
    residuals: object,
    *,
    parameters: object,
    presample_variance: object,
) -> VolatilityResidualDiagnostics:
    """Calculate the closed D122 residual diagnostics and warning vocabulary."""

    if (
        type(residuals) is not tuple
        or len(residuals) <= 41
        or any(type(value) is not float or not math.isfinite(value) for value in residuals)
        or type(parameters) is not VolatilityParameters
        or type(presample_variance) is not float
        or not math.isfinite(presample_variance)
        or presample_variance <= 0.0
    ):
        raise VolatilityFitError(VOLATILITY_RESIDUAL_DIAGNOSTICS_FAILED, field="diagnostic_inputs")
    checked = cast(tuple[float, ...], residuals)
    checked_parameters = parameters
    n = len(checked)
    try:
        mean = math.fsum(checked) / n
        centered = tuple(value - mean for value in checked)
        centered_squares = tuple(value * value for value in centered)
        centered_sum_squares = math.fsum(centered_squares)
        population_variance = centered_sum_squares / n
        sample_variance = centered_sum_squares / (n - 1)
        if not math.isfinite(population_variance) or population_variance <= 0.0:
            raise ArithmeticError("residual population variance is invalid")
        population_sd = math.sqrt(population_variance)
        skewness = math.fsum(value * value * value for value in centered) / n / population_sd**3
        excess_kurtosis = (
            math.fsum(value * value * value * value for value in centered)
            / n
            / population_variance**2
            - 3.0
        )
        squares = tuple(value * value for value in checked)
        residual_acf_10 = _autocorrelation(checked, 10)
        residual_acf_20 = _autocorrelation(checked, 20)
        squared_acf_10 = _autocorrelation(squares, 10)
        squared_acf_20 = _autocorrelation(squares, 20)
        residual_lb_10, residual_lb_p_10 = _ljung_box(checked, 10)
        residual_lb_20, residual_lb_p_20 = _ljung_box(checked, 20)
        squared_lb_10, squared_lb_p_10 = _ljung_box(squares, 10)
        squared_lb_20, squared_lb_p_20 = _ljung_box(squares, 20)
        arch_stat_10, arch_p_10 = _arch_lm(checked, 10)
        arch_stat_20, arch_p_20 = _arch_lm(checked, 20)
        kappa = checked_parameters.omega / presample_variance
        boundary_values = (
            (kappa, checked_parameters.alpha, checked_parameters.beta)
            if checked_parameters.specification is VolatilitySpecification.SYMMETRIC_GARCH_1_1
            else (
                kappa,
                checked_parameters.alpha,
                checked_parameters.gamma,
                checked_parameters.beta,
            )
        )
        boundary_distance = min(boundary_values)
        persistence = checked_parameters.persistence
        all_scalars = (
            mean,
            sample_variance,
            skewness,
            excess_kurtosis,
            min(checked),
            max(checked),
            boundary_distance,
            persistence,
        )
        if any(not math.isfinite(value) for value in all_scalars):
            raise ArithmeticError("diagnostic scalar is non-finite")
    except (ArithmeticError, OverflowError, ValueError):
        raise VolatilityFitError(
            VOLATILITY_RESIDUAL_DIAGNOSTICS_FAILED, field="residual_diagnostics"
        ) from None

    findings: list[FindingCode] = []
    if abs(mean) > 0.05:
        findings.append(VOLATILITY_RESIDUAL_MEAN_WARNING)
    if sample_variance < 0.8 or sample_variance > 1.2:
        findings.append(VOLATILITY_RESIDUAL_SAMPLE_VARIANCE_WARNING)
    if residual_lb_p_10 < 0.01 or residual_lb_p_20 < 0.01:
        findings.append(VOLATILITY_RESIDUAL_LJUNG_BOX_WARNING)
    if squared_lb_p_10 < 0.01 or squared_lb_p_20 < 0.01:
        findings.append(VOLATILITY_SQUARED_RESIDUAL_LJUNG_BOX_WARNING)
    if arch_p_10 < 0.01 or arch_p_20 < 0.01:
        findings.append(VOLATILITY_ARCH_LM_WARNING)
    if boundary_distance <= NONNEGATIVITY_WARNING_DISTANCE:
        findings.append(VOLATILITY_NONNEGATIVITY_BOUNDARY_WARNING)
    if persistence > NEAR_INTEGRATED_THRESHOLD:
        findings.append(VOLATILITY_NEAR_INTEGRATED_WARNING)
    finding_codes = tuple(sorted(str(code) for code in findings))

    return VolatilityResidualDiagnostics(
        diagnostics_policy_id=VOLATILITY_DIAGNOSTICS_POLICY_ID,
        residual_observation_count=n,
        residual_mean=_canonical_zero(mean),
        residual_sample_variance=_canonical_zero(sample_variance),
        residual_skewness=_canonical_zero(skewness),
        residual_excess_kurtosis=_canonical_zero(excess_kurtosis),
        residual_minimum=_canonical_zero(min(checked)),
        residual_maximum=_canonical_zero(max(checked)),
        residual_autocorrelation_lag_10=residual_acf_10,
        residual_autocorrelation_lag_20=residual_acf_20,
        squared_residual_autocorrelation_lag_10=squared_acf_10,
        squared_residual_autocorrelation_lag_20=squared_acf_20,
        residual_ljung_box_q_10=residual_lb_10,
        residual_ljung_box_p_10=residual_lb_p_10,
        residual_ljung_box_q_20=residual_lb_20,
        residual_ljung_box_p_20=residual_lb_p_20,
        squared_residual_ljung_box_q_10=squared_lb_10,
        squared_residual_ljung_box_p_10=squared_lb_p_10,
        squared_residual_ljung_box_q_20=squared_lb_20,
        squared_residual_ljung_box_p_20=squared_lb_p_20,
        arch_lm_statistic_10=arch_stat_10,
        arch_lm_p_10=arch_p_10,
        arch_lm_statistic_20=arch_stat_20,
        arch_lm_p_20=arch_p_20,
        nonnegativity_boundary_distance=_canonical_zero(boundary_distance),
        persistence=_canonical_zero(persistence),
        finding_codes=finding_codes,
    )


def _initial_parameters(
    specification: VolatilitySpecification,
    *,
    start_number: int,
    presample_variance: float,
) -> tuple[VolatilityParameters, float]:
    alpha, gjr_gamma, beta = _STARTS[start_number - 1]
    gamma = 0.0 if specification is VolatilitySpecification.SYMMETRIC_GARCH_1_1 else gjr_gamma
    initialization_floor = max(
        INITIALIZATION_FLOOR_ABSOLUTE,
        INITIALIZATION_FLOOR_RELATIVE * presample_variance,
    )
    omega = max(
        (1.0 - alpha - beta - gamma / 2.0) * presample_variance,
        initialization_floor,
    )
    return (
        VolatilityParameters(
            specification=specification,
            omega=omega,
            alpha=alpha,
            gamma=gamma,
            beta=beta,
        ),
        initialization_floor,
    )


def _coordinates_from_parameters(
    parameters: VolatilityParameters, presample_variance: float
) -> Float64Vector:
    values: tuple[float, ...]
    if parameters.specification is VolatilitySpecification.GJR_GARCH_1_1:
        values = (
            parameters.omega / presample_variance,
            parameters.alpha,
            parameters.gamma,
            parameters.beta,
        )
    else:
        values = (
            parameters.omega / presample_variance,
            parameters.alpha,
            parameters.beta,
        )
    return np.asarray(values, dtype=np.float64)


def _parameters_from_coordinates(
    coordinates: object,
    *,
    specification: VolatilitySpecification,
    presample_variance: float,
) -> VolatilityParameters:
    array = np.asarray(coordinates, dtype=np.float64)
    expected_size = 4 if specification is VolatilitySpecification.GJR_GARCH_1_1 else 3
    if array.ndim != 1 or array.size != expected_size or not bool(np.all(np.isfinite(array))):
        raise ArithmeticError("optimizer coordinates are invalid")
    values = tuple(float(value) for value in array)
    if specification is VolatilitySpecification.GJR_GARCH_1_1:
        kappa, alpha, gamma, beta = values
    else:
        kappa, alpha, beta = values
        gamma = 0.0
    omega = kappa * presample_variance
    return VolatilityParameters(
        specification=specification,
        omega=float(omega),
        alpha=float(alpha),
        gamma=float(gamma),
        beta=float(beta),
    )


def _linear_constraint(specification: VolatilitySpecification) -> LinearConstraint:
    coefficients = (
        np.asarray([[0.0, 1.0, 0.5, 1.0]], dtype=np.float64)
        if specification is VolatilitySpecification.GJR_GARCH_1_1
        else np.asarray([[0.0, 1.0, 1.0]], dtype=np.float64)
    )
    return LinearConstraint(
        coefficients,
        lb=np.asarray([-np.inf], dtype=np.float64),
        ub=np.asarray([1.0 - STATIONARITY_MARGIN], dtype=np.float64),
    )


def _empty_attempt(
    *,
    attempt_index: int,
    specification: VolatilitySpecification,
    start_number: int,
    initial: VolatilityParameters,
    initial_objective: float | None,
    records: tuple[VolatilityObjectiveRecord, ...],
    invalid_index: int | None,
    termination_code: VolatilityTerminationCode,
) -> VolatilityOptimizerAttempt:
    return VolatilityOptimizerAttempt(
        attempt_index=attempt_index,
        specification=specification,
        start_number=start_number,
        initial_kappa=initial.omega / 1.0,  # replaced by caller when scale is known
        initial_omega=initial.omega,
        initial_alpha=initial.alpha,
        initial_gamma=initial.gamma,
        initial_beta=initial.beta,
        initial_objective=initial_objective,
        solver_success=False,
        solver_status_code=None,
        iteration_count=0,
        function_evaluation_count=0,
        jacobian_evaluation_count=0,
        ordered_objective_records=records,
        invalid_trial_evaluation_index=invalid_index,
        returned_kappa=None,
        returned_omega=None,
        returned_alpha=None,
        returned_gamma=None,
        returned_beta=None,
        returned_objective=None,
        returned_nonfinite_fields=(),
        relative_objective_change=None,
        constraint_margin=None,
        minimum_conditional_variance=None,
        one_step_forecast_variance=None,
        objective_reconciliation_residual=None,
        termination_code=termination_code,
        selected=False,
    )


def _result_count(result: OptimizeResult, field: str) -> int:
    value = result.get(field, 0)
    try:
        converted = int(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    return max(0, converted)


def _returned_fields(
    result: OptimizeResult,
    *,
    specification: VolatilitySpecification,
    presample_variance: float,
) -> tuple[dict[str, float | None], tuple[str, ...], Float64Vector | None, float | None]:
    expected_size = 4 if specification is VolatilitySpecification.GJR_GARCH_1_1 else 3
    try:
        coordinates = np.asarray(result.x, dtype=np.float64)
    except (AttributeError, TypeError, ValueError, OverflowError):
        coordinates = np.full(expected_size, np.nan, dtype=np.float64)
    if coordinates.ndim != 1 or coordinates.size != expected_size:
        coordinates = np.full(expected_size, np.nan, dtype=np.float64)
    if specification is VolatilitySpecification.GJR_GARCH_1_1:
        raw = (coordinates[0], coordinates[1], coordinates[2], coordinates[3])
    else:
        raw = (coordinates[0], coordinates[1], np.float64(0.0), coordinates[2])
    names = _RETURNED_PARAMETER_FIELDS
    observed: dict[str, float | None] = {}
    nonfinite: list[str] = []
    for name, value in zip(names, raw, strict=True):
        converted = float(value)
        if math.isfinite(converted):
            observed[name] = _canonical_zero(converted)
        else:
            observed[name] = None
            nonfinite.append(name)
    kappa = observed["returned_kappa"]
    observed["returned_omega"] = (
        None if kappa is None else _canonical_zero(kappa * presample_variance)
    )
    if observed["returned_omega"] is None:
        nonfinite.append("returned_omega")
    try:
        raw_fun = float(result.fun)
    except (AttributeError, TypeError, ValueError, OverflowError):
        raw_fun = math.nan
    returned_fun = _canonical_zero(raw_fun) if math.isfinite(raw_fun) else None
    if returned_fun is None:
        nonfinite.append("returned_objective")
    observed["returned_objective"] = returned_fun
    finite_coordinates = coordinates if bool(np.all(np.isfinite(coordinates))) else None
    return observed, tuple(sorted(set(nonfinite))), finite_coordinates, returned_fun


def _run_attempt(
    returns: tuple[float, ...],
    *,
    presample_variance: float,
    specification: VolatilitySpecification,
    start_number: int,
    attempt_index: int,
    minimize_impl: _Minimize,
) -> _AttemptOutcome:
    initial, _ = _initial_parameters(
        specification, start_number=start_number, presample_variance=presample_variance
    )
    initial_coordinates = _coordinates_from_parameters(initial, presample_variance)
    evaluator = _Evaluator(returns, presample_variance, specification)
    records: list[VolatilityObjectiveRecord] = []
    try:
        initial_objective, _, _ = evaluator.evaluate(initial_coordinates)
    except _InvalidNumericalTrial as exc:
        attempt = _empty_attempt(
            attempt_index=attempt_index,
            specification=specification,
            start_number=start_number,
            initial=initial,
            initial_objective=None,
            records=(),
            invalid_index=exc.evaluation_index,
            termination_code=VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL,
        )
        return _AttemptOutcome(
            replace(attempt, initial_kappa=initial.omega / presample_variance), None, None
        )
    records.append(
        VolatilityObjectiveRecord(
            record_index=0,
            record_kind=VolatilityObjectiveRecordKind.INITIAL,
            objective_per_observation=initial_objective,
        )
    )

    def objective(coordinates: object) -> float:
        return evaluator.evaluate(coordinates)[0]

    def callback(coordinates: object) -> None:
        callback_objective = evaluator.evaluate(coordinates)[0]
        records.append(
            VolatilityObjectiveRecord(
                record_index=len(records),
                record_kind=VolatilityObjectiveRecordKind.CALLBACK,
                objective_per_observation=callback_objective,
            )
        )

    dimension = len(initial_coordinates)
    try:
        result = minimize_impl(
            objective,
            initial_coordinates,
            method="SLSQP",
            jac="3-point",
            bounds=tuple((0.0, None) for _ in range(dimension)),
            constraints=(_linear_constraint(specification),),
            callback=callback,
            options={
                "disp": False,
                "finite_diff_rel_step": FINITE_DIFFERENCE_RELATIVE_STEP,
                "ftol": SLSQP_FTOL,
                "maxiter": SLSQP_MAX_ITERATIONS,
                "workers": 1,
            },
        )
    except _InvalidNumericalTrial as exc:
        attempt = _empty_attempt(
            attempt_index=attempt_index,
            specification=specification,
            start_number=start_number,
            initial=initial,
            initial_objective=initial_objective,
            records=tuple(records),
            invalid_index=exc.evaluation_index,
            termination_code=VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL,
        )
        return _AttemptOutcome(
            replace(attempt, initial_kappa=initial.omega / presample_variance), None, None
        )
    except Exception:  # SciPy is an intentionally closed external boundary.
        attempt = _empty_attempt(
            attempt_index=attempt_index,
            specification=specification,
            start_number=start_number,
            initial=initial,
            initial_objective=initial_objective,
            records=tuple(records),
            invalid_index=None,
            termination_code=VolatilityTerminationCode.OPTIMIZER_EXCEPTION,
        )
        return _AttemptOutcome(
            replace(attempt, initial_kappa=initial.omega / presample_variance), None, None
        )

    observed, nonfinite_fields, finite_coordinates, returned_fun = _returned_fields(
        result,
        specification=specification,
        presample_variance=presample_variance,
    )
    returned_path: tuple[float, ...] | None = None
    recomputed_objective: float | None = None
    invalid_index: int | None
    if finite_coordinates is not None:
        try:
            recomputed_objective, _, _ = evaluator.evaluate(finite_coordinates)
        except _InvalidNumericalTrial as exc:
            termination = VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL
            invalid_index = exc.evaluation_index
            observed["returned_objective"] = None
            returned_fun = None
        else:
            termination = VolatilityTerminationCode.ACCEPTED
            invalid_index = None
            if returned_fun is not None:
                records.append(
                    VolatilityObjectiveRecord(
                        record_index=len(records),
                        record_kind=VolatilityObjectiveRecordKind.RETURNED,
                        objective_per_observation=returned_fun,
                    )
                )
    else:
        termination = VolatilityTerminationCode.ACCEPTED
        invalid_index = None
        observed["returned_objective"] = None
        returned_fun = None

    solver_success = bool(result.get("success", False))
    raw_status = result.get("status", None)
    try:
        solver_status = int(raw_status)
    except (TypeError, ValueError, OverflowError):
        solver_status = None
    if solver_status not in {-1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9}:
        solver_status = None
    if solver_status is None:
        # A returned result without a qualified status cannot be represented as a
        # solver result. An already observed invalid trial still wins by D122.
        missing_status_termination = (
            VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL
            if termination is VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL
            else VolatilityTerminationCode.OPTIMIZER_EXCEPTION
        )
        attempt = _empty_attempt(
            attempt_index=attempt_index,
            specification=specification,
            start_number=start_number,
            initial=initial,
            initial_objective=initial_objective,
            records=tuple(
                records[:-1]
                if records and records[-1].record_kind is VolatilityObjectiveRecordKind.RETURNED
                else records
            ),
            invalid_index=(
                invalid_index
                if missing_status_termination is VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL
                else None
            ),
            termination_code=missing_status_termination,
        )
        return _AttemptOutcome(
            replace(attempt, initial_kappa=initial.omega / presample_variance), None, None
        )

    relative_change: float | None = None
    constraint_margin: float | None = None
    minimum_variance: float | None = None
    forecast_variance: float | None = None
    reconciliation_residual: float | None = None
    parameters: VolatilityParameters | None = None
    postcheck_passed = False

    if termination is not VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL:
        if not solver_success:
            termination = VolatilityTerminationCode.SOLVER_DID_NOT_CONVERGE
        elif nonfinite_fields:
            termination = VolatilityTerminationCode.RETURNED_POINT_NONFINITE
        else:
            assert finite_coordinates is not None
            parameters = _parameters_from_coordinates(
                finite_coordinates,
                specification=specification,
                presample_variance=presample_variance,
            )
            kappa = parameters.omega / presample_variance
            constraint_margin = 1.0 - STATIONARITY_MARGIN - parameters.persistence
            coefficient_values = (
                (kappa, parameters.alpha, parameters.beta)
                if specification is VolatilitySpecification.SYMMETRIC_GARCH_1_1
                else (kappa, parameters.alpha, parameters.gamma, parameters.beta)
            )
            if (
                kappa <= 0.0
                or any(value < 0.0 for value in coefficient_values[1:])
                or constraint_margin < 0.0
            ):
                termination = VolatilityTerminationCode.PARAMETER_CONSTRAINT_FAILED
            else:
                try:
                    postcheck_path, postcheck_forecast = _conditional_variance_path_unchecked(
                        returns,
                        presample_variance=presample_variance,
                        parameters=parameters,
                    )
                except (ArithmeticError, OverflowError, ValueError):
                    postcheck_path = ()
                    postcheck_forecast = math.nan
                if (
                    not postcheck_path
                    or any(not math.isfinite(value) or value <= 0.0 for value in postcheck_path)
                    or not math.isfinite(postcheck_forecast)
                    or postcheck_forecast <= 0.0
                ):
                    termination = VolatilityTerminationCode.CONDITIONAL_VARIANCE_POSTCHECK_FAILED
                    if postcheck_path and all(math.isfinite(value) for value in postcheck_path):
                        minimum_variance = min(postcheck_path)
                    if math.isfinite(postcheck_forecast):
                        forecast_variance = postcheck_forecast
                    postcheck_passed = False
                else:
                    returned_path = postcheck_path
                    minimum_variance = min(postcheck_path)
                    forecast_variance = postcheck_forecast
                    postcheck_passed = True
            if termination is VolatilityTerminationCode.ACCEPTED and postcheck_passed:
                objective_values = tuple(record.objective_per_observation for record in records)
                if len(objective_values) >= 2:
                    previous, last = objective_values[-2:]
                    relative_change = abs(last - previous) / max(1.0, abs(last), abs(previous))
                if relative_change is None or relative_change > RELATIVE_OBJECTIVE_TOLERANCE:
                    termination = VolatilityTerminationCode.RELATIVE_OBJECTIVE_CHANGE_FAILED
                else:
                    assert recomputed_objective is not None and returned_fun is not None
                    reconciliation_residual = abs(recomputed_objective - returned_fun)
                    tolerance = (
                        OBJECTIVE_RECONCILIATION_EPS_MULTIPLIER
                        * np.finfo(np.float64).eps
                        * max(1.0, abs(returned_fun))
                    )
                    if reconciliation_residual > tolerance:
                        termination = VolatilityTerminationCode.OBJECTIVE_RECONCILIATION_FAILED
                    else:
                        termination = VolatilityTerminationCode.ACCEPTED

    returned_kappa = observed["returned_kappa"]
    returned_alpha = observed["returned_alpha"]
    returned_gamma = observed["returned_gamma"]
    returned_beta = observed["returned_beta"]
    returned_omega = observed["returned_omega"]
    returned_objective = observed["returned_objective"]
    attempt = VolatilityOptimizerAttempt(
        attempt_index=attempt_index,
        specification=specification,
        start_number=start_number,
        initial_kappa=initial.omega / presample_variance,
        initial_omega=initial.omega,
        initial_alpha=initial.alpha,
        initial_gamma=initial.gamma,
        initial_beta=initial.beta,
        initial_objective=initial_objective,
        solver_success=solver_success,
        solver_status_code=solver_status,
        iteration_count=_result_count(result, "nit"),
        function_evaluation_count=_result_count(result, "nfev"),
        jacobian_evaluation_count=_result_count(result, "njev"),
        ordered_objective_records=tuple(records),
        invalid_trial_evaluation_index=invalid_index,
        returned_kappa=returned_kappa,
        returned_omega=returned_omega,
        returned_alpha=returned_alpha,
        returned_gamma=returned_gamma,
        returned_beta=returned_beta,
        returned_objective=returned_objective,
        returned_nonfinite_fields=nonfinite_fields,
        relative_objective_change=relative_change,
        constraint_margin=constraint_margin,
        minimum_conditional_variance=minimum_variance,
        one_step_forecast_variance=forecast_variance,
        objective_reconciliation_residual=reconciliation_residual,
        termination_code=termination,
        selected=False,
    )
    return _AttemptOutcome(
        attempt=attempt,
        parameters=parameters if termination is VolatilityTerminationCode.ACCEPTED else None,
        conditional_variances=(
            returned_path if termination is VolatilityTerminationCode.ACCEPTED else None
        ),
    )


def _run_four_starts(
    returns: tuple[float, ...],
    *,
    presample_variance: float,
    specification: VolatilitySpecification,
    first_attempt_index: int,
    minimize_impl: _Minimize,
) -> tuple[_AttemptOutcome, ...]:
    return tuple(
        _run_attempt(
            returns,
            presample_variance=presample_variance,
            specification=specification,
            start_number=start_number,
            attempt_index=first_attempt_index + start_number - 1,
            minimize_impl=minimize_impl,
        )
        for start_number in range(1, 5)
    )


def fit_conditional_volatility_factor(
    factor_input: object,
    *,
    symmetric_fallback_enabled: object,
    _minimize_impl: _Minimize = minimize,
) -> ConditionalVolatilityFitResult:
    """Fit one factor using exact primary-all-starts then optional symmetric fallback."""

    if type(factor_input) is not VolatilityFactorInput:
        raise VolatilityFitError(MODEL_FIT_REQUEST_INVALID, field="factor_input")
    if type(symmetric_fallback_enabled) is not bool:
        raise VolatilityFitError(MODEL_FIT_REQUEST_INVALID, field="symmetric_fallback_enabled")
    checked_input = factor_input
    returns = checked_input.ordered_returns
    try:
        presample_variance = compute_presample_variance(returns)
    except VolatilityFitError as exc:
        raise VolatilityFitError(VOLATILITY_PRESAMPLE_VARIANCE_INVALID, field=exc.field) from None
    initialization_floor = max(
        INITIALIZATION_FLOOR_ABSOLUTE,
        INITIALIZATION_FLOOR_RELATIVE * presample_variance,
    )

    primary = _run_four_starts(
        returns,
        presample_variance=presample_variance,
        specification=VolatilitySpecification.GJR_GARCH_1_1,
        first_attempt_index=0,
        minimize_impl=_minimize_impl,
    )
    candidates = tuple(
        outcome
        for outcome in primary
        if outcome.attempt.termination_code is VolatilityTerminationCode.ACCEPTED
    )
    fallback: tuple[_AttemptOutcome, ...] = ()
    fallback_used = False
    if not candidates and symmetric_fallback_enabled:
        fallback = _run_four_starts(
            returns,
            presample_variance=presample_variance,
            specification=VolatilitySpecification.SYMMETRIC_GARCH_1_1,
            first_attempt_index=4,
            minimize_impl=_minimize_impl,
        )
        candidates = tuple(
            outcome
            for outcome in fallback
            if outcome.attempt.termination_code is VolatilityTerminationCode.ACCEPTED
        )
        fallback_used = bool(candidates)
    outcomes = primary + fallback
    attempts = tuple(outcome.attempt for outcome in outcomes)
    if not candidates:
        raise VolatilityFitError(
            VOLATILITY_CALIBRATION_FAILED,
            field="optimizer_attempts",
            ordered_optimizer_attempts=attempts,
        )

    selected_outcome = min(
        candidates,
        key=lambda outcome: (
            cast(float, outcome.attempt.returned_objective),
            outcome.attempt.start_number,
        ),
    )
    selected_attempt = replace(selected_outcome.attempt, selected=True)
    attempts = tuple(
        selected_attempt if attempt.attempt_index == selected_attempt.attempt_index else attempt
        for attempt in attempts
    )
    assert selected_outcome.parameters is not None
    assert selected_outcome.conditional_variances is not None
    parameters = selected_outcome.parameters
    conditional_variances = selected_outcome.conditional_variances
    residuals = raw_standardized_residuals(returns, conditional_variances)
    try:
        diagnostics = calculate_volatility_diagnostics(
            residuals,
            parameters=parameters,
            presample_variance=presample_variance,
        )
    except VolatilityFitError as exc:
        raise VolatilityFitError(
            VOLATILITY_RESIDUAL_DIAGNOSTICS_FAILED,
            field=exc.field,
            ordered_optimizer_attempts=attempts,
        ) from None

    finding_codes = [FindingCode(code) for code in diagnostics.finding_codes]
    if fallback_used:
        finding_codes.append(SYMMETRIC_GARCH_CALIBRATION_FALLBACK)
    return ConditionalVolatilityFitResult(
        risk_factor_id=checked_input.risk_factor_id,
        return_snapshot_id=checked_input.return_snapshot_id,
        selected_specification=parameters.specification,
        parameters=parameters,
        presample_variance=presample_variance,
        initialization_floor=initialization_floor,
        conditional_variances=conditional_variances,
        one_step_forecast_variance=cast(float, selected_attempt.one_step_forecast_variance),
        raw_standardized_residuals=residuals,
        residual_diagnostics=diagnostics,
        ordered_optimizer_attempts=attempts,
        selected_attempt_index=selected_attempt.attempt_index,
        selected_start_number=selected_attempt.start_number,
        primary_failure_codes=(
            tuple(outcome.attempt.termination_code for outcome in primary) if fallback_used else ()
        ),
        fallback_used=fallback_used,
        finding_codes=tuple(sorted(set(finding_codes))),
    )


__all__ = [
    "ConditionalVolatilityFitResult",
    "SYMMETRIC_GARCH_CALIBRATION_FALLBACK",
    "VOLATILITY_ARCH_LM_WARNING",
    "VOLATILITY_CALIBRATION_FAILED",
    "VOLATILITY_NEAR_INTEGRATED_WARNING",
    "VOLATILITY_NONNEGATIVITY_BOUNDARY_WARNING",
    "VOLATILITY_PRESAMPLE_VARIANCE_INVALID",
    "VOLATILITY_RESIDUAL_DIAGNOSTICS_FAILED",
    "VOLATILITY_RESIDUAL_LJUNG_BOX_WARNING",
    "VOLATILITY_RESIDUAL_MEAN_WARNING",
    "VOLATILITY_RESIDUAL_SAMPLE_VARIANCE_WARNING",
    "VOLATILITY_SQUARED_RESIDUAL_LJUNG_BOX_WARNING",
    "VolatilityFactorInput",
    "VolatilityFitError",
    "VolatilityParameters",
    "VolatilityReturnPoint",
    "calculate_volatility_diagnostics",
    "compute_presample_variance",
    "conditional_variance_path",
    "fit_conditional_volatility_factor",
    "filter_conditional_volatility",
    "forecast_one_step_volatility",
    "gaussian_qmle_average_nll",
    "raw_standardized_residuals",
]
