"""Project-owned covariance estimation and fail-closed matrix-health checks."""

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, SupportsFloat, cast

import numpy as np
import numpy.typing as npt

from equity_risk_engine.domain.vocabulary import FailureCode, FindingCode

LEDOIT_WOLF_SCALED_IDENTITY_ID: Final = "LEDOIT_WOLF_SCALED_IDENTITY_V1"
COVARIANCE_HEALTH_POLICY_ID: Final = "COVARIANCE_HEALTH_V1"

MAX_RELATIVE_SYMMETRY_RESIDUAL: Final = 1e-12
CONDITION_NUMBER_WARNING_THRESHOLD: Final = 1e8
CONDITION_NUMBER_FAILURE_THRESHOLD: Final = 1e12

COVARIANCE_CONDITION_WARNING: Final = FindingCode("COVARIANCE_CONDITION_WARNING")

Float64Matrix = npt.NDArray[np.float64]
ImmutableMatrix = tuple[tuple[float, ...], ...]


class CovarianceError(ValueError):
    """Stable typed failure for covariance estimation and health assessment."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> CovarianceError:
    return CovarianceError(FailureCode(code), field=field)


class CholeskyStatus(StrEnum):
    """Explicit status for the capability-conditional Cholesky gate."""

    NOT_REQUESTED = "NOT_REQUESTED"
    SUCCEEDED = "SUCCEEDED"


def _finite_scalar(value: object, *, field: str) -> float:
    try:
        checked = float(cast(SupportsFloat, value))
    except (TypeError, ValueError, OverflowError):
        raise _error("RISK_COVARIANCE_NUMERICAL_INVALID", field) from None
    if not math.isfinite(checked):
        raise _error("RISK_COVARIANCE_NUMERICAL_INVALID", field)
    return 0.0 if checked == 0.0 else checked


def _matrix(value: object, *, field: str) -> Float64Matrix:
    try:
        matrix = np.array(value, dtype=np.float64, order="C", copy=True)
    except (TypeError, ValueError, OverflowError):
        raise _error("RISK_MATRIX_INVALID", field) from None
    if matrix.ndim != 2:
        raise _error("RISK_MATRIX_INVALID", field)
    if not bool(np.all(np.isfinite(matrix))):
        raise _error("RISK_MATRIX_NONFINITE", field)
    return matrix


def _immutable_matrix(matrix: Float64Matrix) -> ImmutableMatrix:
    return tuple(
        tuple(0.0 if float(value) == 0.0 else float(value) for value in row) for row in matrix
    )


def _canonical_matrix(matrix: ImmutableMatrix) -> list[list[float]]:
    return [list(row) for row in matrix]


@dataclass(frozen=True, slots=True)
class CovarianceEstimationDiagnostics:
    """Complete D118 diagnostics for the centered scaled-identity estimator."""

    estimator_id: str
    observation_count: int
    factor_count: int
    target_scale: float
    target_distance: float
    raw_shrinkage_numerator: float
    capped_shrinkage_numerator: float
    shrinkage_intensity: float

    def canonical_payload(self) -> dict[str, object]:
        return {
            "capped_shrinkage_numerator": self.capped_shrinkage_numerator,
            "estimator_id": self.estimator_id,
            "factor_count": self.factor_count,
            "observation_count": self.observation_count,
            "raw_shrinkage_numerator": self.raw_shrinkage_numerator,
            "shrinkage_intensity": self.shrinkage_intensity,
            "target_distance": self.target_distance,
            "target_scale": self.target_scale,
        }


@dataclass(frozen=True, slots=True)
class CovarianceHealthEvidence:
    """Ordered matrix-health evidence retained without hidden repair."""

    policy_id: str
    original_relative_symmetry_residual: float
    symmetrized: bool
    minimum_eigenvalue: float
    maximum_eigenvalue: float
    condition_number: float
    cholesky_status: CholeskyStatus
    finding_codes: tuple[FindingCode, ...]

    def canonical_payload(self) -> dict[str, object]:
        return {
            "cholesky_status": self.cholesky_status.value,
            "condition_number": self.condition_number,
            "finding_codes": [str(code) for code in self.finding_codes],
            "maximum_eigenvalue": self.maximum_eigenvalue,
            "minimum_eigenvalue": self.minimum_eigenvalue,
            "original_relative_symmetry_residual": (self.original_relative_symmetry_residual),
            "policy_id": self.policy_id,
            "symmetrized": self.symmetrized,
        }


@dataclass(frozen=True, slots=True)
class CovarianceHealthResult:
    """The accepted symmetric covariance and its immutable health evidence."""

    covariance: ImmutableMatrix
    evidence: CovarianceHealthEvidence

    def canonical_payload(self) -> dict[str, object]:
        return {
            "covariance": _canonical_matrix(self.covariance),
            "matrix_health": self.evidence.canonical_payload(),
        }


@dataclass(frozen=True, slots=True)
class LedoitWolfCovarianceEstimate:
    """One healthy project-owned Ledoit-Wolf covariance estimate."""

    covariance: ImmutableMatrix
    estimation: CovarianceEstimationDiagnostics
    health: CovarianceHealthEvidence

    def canonical_payload(self) -> dict[str, object]:
        return {
            "covariance": _canonical_matrix(self.covariance),
            "estimation": self.estimation.canonical_payload(),
            "matrix_health": self.health.canonical_payload(),
        }


def assess_covariance_health(
    candidate: object,
    *,
    require_cholesky: bool = False,
) -> CovarianceHealthResult:
    """Apply the exact D118 covariance-health order and sole symmetry normalization."""

    if type(require_cholesky) is not bool:
        raise _error("RISK_COVARIANCE_REQUEST_INVALID", "require_cholesky")
    matrix = _matrix(candidate, field="covariance")
    if matrix.shape[0] == 0 or matrix.shape[0] != matrix.shape[1]:
        raise _error("RISK_COVARIANCE_NOT_SQUARE", "covariance")

    diagonal = np.diag(matrix)
    if not bool(np.all(diagonal > 0.0)):
        raise _error("RISK_COVARIANCE_DIAGONAL_NONPOSITIVE", "covariance_diagonal")

    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        denominator = np.linalg.norm(matrix, ord="fro")
        numerator = np.linalg.norm(matrix - matrix.T, ord="fro")
        relative_residual = numerator / denominator
    residual = _finite_scalar(relative_residual, field="relative_symmetry_residual")
    if residual > MAX_RELATIVE_SYMMETRY_RESIDUAL:
        raise _error("RISK_COVARIANCE_ASYMMETRIC", "relative_symmetry_residual")

    with np.errstate(over="ignore", invalid="ignore"):
        symmetric = (matrix + matrix.T) / 2.0
    if not bool(np.all(np.isfinite(symmetric))):
        raise _error("RISK_COVARIANCE_NUMERICAL_INVALID", "symmetrized_covariance")

    try:
        eigenvalues = np.linalg.eigvalsh(symmetric)
    except np.linalg.LinAlgError:
        raise _error("RISK_COVARIANCE_EIGENSOLVER_FAILED", "covariance") from None
    if not bool(np.all(np.isfinite(eigenvalues))):
        raise _error("RISK_COVARIANCE_NUMERICAL_INVALID", "eigenvalues")
    minimum_eigenvalue = _finite_scalar(eigenvalues[0], field="minimum_eigenvalue")
    maximum_eigenvalue = _finite_scalar(eigenvalues[-1], field="maximum_eigenvalue")
    if minimum_eigenvalue <= 0.0:
        raise _error("RISK_COVARIANCE_EIGENVALUE_NONPOSITIVE", "minimum_eigenvalue")

    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        raw_condition_number = maximum_eigenvalue / minimum_eigenvalue
    condition_number = _finite_scalar(raw_condition_number, field="condition_number")
    if condition_number > CONDITION_NUMBER_FAILURE_THRESHOLD:
        raise _error("RISK_COVARIANCE_CONDITION_EXCEEDED", "condition_number")
    finding_codes = (
        (COVARIANCE_CONDITION_WARNING,)
        if condition_number > CONDITION_NUMBER_WARNING_THRESHOLD
        else ()
    )

    cholesky_status = CholeskyStatus.NOT_REQUESTED
    if require_cholesky:
        try:
            cholesky = np.linalg.cholesky(symmetric)
        except np.linalg.LinAlgError:
            raise _error("RISK_COVARIANCE_CHOLESKY_FAILED", "covariance") from None
        if not bool(np.all(np.isfinite(cholesky))):
            raise _error("RISK_COVARIANCE_NUMERICAL_INVALID", "cholesky_factor")
        cholesky_status = CholeskyStatus.SUCCEEDED

    return CovarianceHealthResult(
        covariance=_immutable_matrix(symmetric),
        evidence=CovarianceHealthEvidence(
            policy_id=COVARIANCE_HEALTH_POLICY_ID,
            original_relative_symmetry_residual=residual,
            symmetrized=residual != 0.0,
            minimum_eigenvalue=minimum_eigenvalue,
            maximum_eigenvalue=maximum_eigenvalue,
            condition_number=condition_number,
            cholesky_status=cholesky_status,
            finding_codes=finding_codes,
        ),
    )


def estimate_ledoit_wolf_covariance(
    returns: object,
    *,
    require_cholesky: bool = False,
) -> LedoitWolfCovarianceEstimate:
    """Estimate the exact D118 centered denominator-n scaled-identity covariance."""

    matrix = _matrix(returns, field="returns")
    observation_count, factor_count = matrix.shape
    if observation_count < 2:
        raise _error("RISK_RETURN_OBSERVATION_COUNT_INVALID", "observation_count")
    if factor_count < 1:
        raise _error("RISK_RETURN_FACTOR_COUNT_INVALID", "factor_count")

    n = float(observation_count)
    p = float(factor_count)
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        column_means = np.sum(matrix, axis=0, dtype=np.float64) / n
        centered = matrix - column_means
        sample_covariance = (centered.T @ centered) / n
        target_scale_raw = np.trace(sample_covariance) / p
        target = target_scale_raw * np.eye(factor_count, dtype=np.float64)
        target_difference = sample_covariance - target
        target_distance_raw = np.sum(
            target_difference * target_difference,
            dtype=np.float64,
        )
        squared_deviations = centered[:, :, np.newaxis] * centered[:, np.newaxis, :]
        np.subtract(squared_deviations, sample_covariance, out=squared_deviations)
        np.square(squared_deviations, out=squared_deviations)
        raw_shrinkage_numerator_raw = np.sum(
            squared_deviations,
            dtype=np.float64,
        ) / (n * n)
        del squared_deviations

    for value, field in (
        (column_means, "column_means"),
        (centered, "centered_returns"),
        (sample_covariance, "sample_covariance"),
        (target, "shrinkage_target"),
    ):
        if not bool(np.all(np.isfinite(value))):
            raise _error("RISK_COVARIANCE_NUMERICAL_INVALID", field)

    target_scale = _finite_scalar(target_scale_raw, field="target_scale")
    target_distance = _finite_scalar(target_distance_raw, field="target_distance")
    raw_shrinkage_numerator = _finite_scalar(
        raw_shrinkage_numerator_raw,
        field="raw_shrinkage_numerator",
    )
    if target_scale < 0.0:
        raise _error("RISK_COVARIANCE_NEGATIVE_INTERMEDIATE", "target_scale")
    if target_distance < 0.0:
        raise _error("RISK_COVARIANCE_NEGATIVE_INTERMEDIATE", "target_distance")
    if raw_shrinkage_numerator < 0.0:
        raise _error("RISK_COVARIANCE_NEGATIVE_INTERMEDIATE", "raw_shrinkage_numerator")

    capped_shrinkage_numerator = min(max(raw_shrinkage_numerator, 0.0), target_distance)
    shrinkage_intensity = (
        0.0 if target_distance == 0.0 else capped_shrinkage_numerator / target_distance
    )
    shrinkage_intensity = _finite_scalar(
        shrinkage_intensity,
        field="shrinkage_intensity",
    )
    if not 0.0 <= shrinkage_intensity <= 1.0:
        raise _error("RISK_COVARIANCE_SHRINKAGE_INVALID", "shrinkage_intensity")

    with np.errstate(over="ignore", invalid="ignore"):
        covariance = (1.0 - shrinkage_intensity) * sample_covariance + shrinkage_intensity * target
    if not bool(np.all(np.isfinite(covariance))):
        raise _error("RISK_COVARIANCE_NUMERICAL_INVALID", "covariance")

    health = assess_covariance_health(covariance, require_cholesky=require_cholesky)
    return LedoitWolfCovarianceEstimate(
        covariance=health.covariance,
        estimation=CovarianceEstimationDiagnostics(
            estimator_id=LEDOIT_WOLF_SCALED_IDENTITY_ID,
            observation_count=observation_count,
            factor_count=factor_count,
            target_scale=target_scale,
            target_distance=target_distance,
            raw_shrinkage_numerator=raw_shrinkage_numerator,
            capped_shrinkage_numerator=capped_shrinkage_numerator,
            shrinkage_intensity=shrinkage_intensity,
        ),
        health=health.evidence,
    )
