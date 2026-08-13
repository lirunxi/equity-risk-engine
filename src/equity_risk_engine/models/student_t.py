"""Covariance-matched Student-t fit and five-operation semantic-v2 model.

The fit is deterministic.  This module owns the conditional likelihood, scalar
optimizer, profile-likelihood evidence, and fitted scale state.  It owns no market
data selection, valuation, scenario generation, random stream, persistence, or UI.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, Protocol, SupportsFloat, cast

import numpy as np
from scipy import __version__ as SCIPY_VERSION  # type: ignore[import-untyped]
from scipy.linalg import solve_triangular  # type: ignore[import-untyped]
from scipy.optimize import OptimizeResult, brentq, minimize_scalar  # type: ignore[import-untyped]

from equity_risk_engine.domain.findings import CanonicalObject, ControlFinding
from equity_risk_engine.domain.vocabulary import (
    FailureCode,
    FindingCode,
    FindingDisposition,
    FindingScope,
    FindingSeverity,
    FindingStage,
    ResultAvailability,
)
from equity_risk_engine.models.contracts import (
    ANALYTICAL_DELTA_T_ID,
    STUDENT_T_LIKELIHOOD_POLICY_ID,
    STUDENT_T_OPTIMIZER_POLICY_ID,
    STUDENT_T_UNCERTAINTY_POLICY_ID,
    AnalyticalRiskOutput,
    AvailabilityEnvelope,
    EvaluationCapability,
    EvaluationMethod,
    EvaluationOutcomeStatus,
    FitOutcomeStatus,
    FittedModel,
    Horizon,
    ModelContractError,
    ModelDescriptor,
    ModelDiagnostics,
    ModelEvaluationOutcome,
    ModelEvaluationRequest,
    ModelFamily,
    ModelFitOutcome,
    ModelFitRequest,
    ScaleMatrixHealth,
    StudentTCandidateSource,
    StudentTFittedState,
    StudentTObjectiveEvaluation,
    StudentTObjectivePhase,
    StudentTObjectiveProfile,
    StudentTOptimizerEvidence,
    StudentTProfileLikelihoodEvidence,
    StudentTProfilePoint,
    StudentTProfilePointKind,
    StudentTProfileRootEvaluation,
    StudentTProfileRootEvidence,
    StudentTProfileRootStatus,
    StudentTProfileSide,
    validate_evaluation_request,
    validate_fit_request,
)
from equity_risk_engine.risk.analytical import (
    ANALYTICAL_ZERO_RISK_DIAGNOSTIC_ID,
    BILINEAR_VARIANCE_ROUNDOFF_ID,
    AnalyticalCovarianceInput,
)
from equity_risk_engine.risk.covariance import (
    COVARIANCE_HEALTH_POLICY_ID,
    CovarianceError,
    LedoitWolfCovarianceEstimate,
    assess_covariance_health,
    estimate_ledoit_wolf_covariance,
)
from equity_risk_engine.risk.student_t import (
    AnalyticalDeltaTRiskError,
    calculate_analytical_delta_t,
)

ESTIMATION_WINDOW_POLICY_ID: Final = "LATEST_1250_MINIMUM_750_V1"
MINIMUM_OBSERVATIONS: Final = 750
TARGET_OBSERVATIONS: Final = 1250
DEGREES_OF_FREEDOM_LOWER_BOUND: Final = 2.05
DEGREES_OF_FREEDOM_UPPER_BOUND: Final = 200.0
OPTIMIZER_XATOL: Final = 1e-10
OPTIMIZER_MAXITER: Final = 2000
PROFILE_ROOT_XTOL: Final = 1e-12
PROFILE_ROOT_RTOL: Final = 8.881784197001252e-16
PROFILE_ROOT_MAXITER: Final = 200
LIKELIHOOD_RATIO_95: Final = 3.841458820694124
OBJECTIVE_RECONCILIATION_EPS_MULTIPLIER: Final = 256.0

SHORT_HISTORY_WARNING: Final = FindingCode("SHORT_ALIGNED_HISTORY_WARNING")
STUDENT_T_SEVERE_TAIL_WARNING: Final = FindingCode("STUDENT_T_SEVERE_TAIL_WARNING")
STUDENT_T_NORMAL_LIMIT_WARNING: Final = FindingCode("STUDENT_T_NORMAL_LIMIT_WARNING")
STUDENT_T_UPPER_BOUND_WARNING: Final = FindingCode("STUDENT_T_UPPER_BOUND_WARNING")
STUDENT_T_FLAT_PROFILE_WARNING: Final = FindingCode("STUDENT_T_FLAT_PROFILE_WARNING")

STUDENT_T_LIKELIHOOD_INVALID: Final = FailureCode("STUDENT_T_LIKELIHOOD_INVALID")
STUDENT_T_OPTIMIZER_FAILED: Final = FailureCode("STUDENT_T_OPTIMIZER_FAILED")
STUDENT_T_PROFILE_ROOT_FAILED: Final = FailureCode("STUDENT_T_PROFILE_ROOT_FAILED")
STUDENT_T_NU_LOWER_BOUND_FAILED: Final = FailureCode("STUDENT_T_NU_LOWER_BOUND_FAILED")
STUDENT_T_SCALE_MATRIX_INVALID: Final = FailureCode("STUDENT_T_SCALE_MATRIX_INVALID")

ANALYTICAL_METHOD_HAS_NO_SCENARIOS: Final = FindingCode("ANALYTICAL_METHOD_HAS_NO_SCENARIOS")
ANALYTICAL_METHOD_HAS_NO_EMPIRICAL_TAIL: Final = FindingCode(
    "ANALYTICAL_METHOD_HAS_NO_EMPIRICAL_TAIL"
)
ANALYTICAL_METHOD_HAS_NO_RANDOM_STREAM: Final = FindingCode(
    "ANALYTICAL_METHOD_HAS_NO_RANDOM_STREAM"
)
ANALYTICAL_METHOD_HAS_NO_MONTE_CARLO_PRECISION: Final = FindingCode(
    "ANALYTICAL_METHOD_HAS_NO_MONTE_CARLO_PRECISION"
)
ANALYTICAL_METHOD_HAS_NO_SCENARIO_CONTRIBUTIONS: Final = FindingCode(
    "ANALYTICAL_METHOD_HAS_NO_SCENARIO_CONTRIBUTIONS"
)

MODEL_POLICY_VERSION: Final = "STUDENT_T_MODEL_POLICY_V1"
_EPSILON: Final = float(np.finfo(np.float64).eps)


class _MinimizeScalar(Protocol):
    def __call__(
        self,
        fun: Callable[[float], float],
        *,
        method: str,
        bounds: tuple[float, float],
        options: dict[str, object],
    ) -> OptimizeResult: ...


class _RootResults(Protocol):
    converged: bool
    iterations: int
    function_calls: int


class _Brentq(Protocol):
    def __call__(
        self,
        function: Callable[[float], float],
        lower: float,
        upper: float,
        *,
        xtol: float,
        rtol: float,
        maxiter: int,
        full_output: bool,
        disp: bool,
    ) -> tuple[float, _RootResults]: ...


class StudentTFitError(ValueError):
    """Stable typed failure at a Student-t-specific numerical boundary."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _fit_error(code: FailureCode, field: str) -> StudentTFitError:
    return StudentTFitError(code, field=field)


def _finite(value: object, *, code: FailureCode, field: str) -> float:
    try:
        checked = float(cast(SupportsFloat, value))
    except (TypeError, ValueError, OverflowError):
        raise _fit_error(code, field) from None
    if not math.isfinite(checked):
        raise _fit_error(code, field)
    return 0.0 if checked == 0.0 else checked


def _result_count(result: OptimizeResult, field: str) -> int:
    value = result.get(field, None)
    if type(value) is not int or value < 0:
        raise _fit_error(STUDENT_T_OPTIMIZER_FAILED, field)
    return value


@dataclass(frozen=True, slots=True)
class StudentTLikelihoodInput:
    """Precomputed inverse-free inputs to the exact average Student-t NLL."""

    squared_mahalanobis_distances: tuple[float, ...]
    factor_count: int
    observation_count: int
    covariance_log_determinant: float

    def __post_init__(self) -> None:
        if (
            type(self.squared_mahalanobis_distances) is not tuple
            or not self.squared_mahalanobis_distances
            or type(self.factor_count) is not int
            or self.factor_count < 1
            or type(self.observation_count) is not int
            or self.observation_count != len(self.squared_mahalanobis_distances)
        ):
            raise _fit_error(STUDENT_T_LIKELIHOOD_INVALID, "likelihood_input")
        distances = tuple(
            _finite(value, code=STUDENT_T_LIKELIHOOD_INVALID, field="mahalanobis_distance")
            for value in self.squared_mahalanobis_distances
        )
        if any(value < 0.0 for value in distances):
            raise _fit_error(STUDENT_T_LIKELIHOOD_INVALID, "mahalanobis_distance")
        object.__setattr__(self, "squared_mahalanobis_distances", distances)
        object.__setattr__(
            self,
            "covariance_log_determinant",
            _finite(
                self.covariance_log_determinant,
                code=STUDENT_T_LIKELIHOOD_INVALID,
                field="covariance_log_determinant",
            ),
        )


@dataclass(frozen=True, slots=True)
class StudentTCandidateSelection:
    selected_candidate_source: StudentTCandidateSource
    selected_degrees_of_freedom: float
    candidate_objective_per_observation: float


@dataclass(frozen=True, slots=True)
class StudentTCalibrationResult:
    """Complete deterministic fit state plus the separately persisted profile rows."""

    fitted_state: StudentTFittedState
    objective_profile: StudentTObjectiveProfile


@dataclass(frozen=True, slots=True)
class StudentTFitArtifacts:
    """Complete fitted model and its non-duplicated objective-profile component."""

    fitted_model: FittedModel
    objective_profile: StudentTObjectiveProfile


def student_t_finding_codes(
    *,
    degrees_of_freedom: object,
    flat_profile_warning: object,
    covariance_finding_codes: tuple[str, ...] = (),
    scale_finding_codes: tuple[str, ...] = (),
) -> tuple[str, ...]:
    """Return the exact sorted fitted-state warning vocabulary for one accepted fit."""

    nu = _finite(
        degrees_of_freedom,
        code=STUDENT_T_LIKELIHOOD_INVALID,
        field="degrees_of_freedom",
    )
    if (
        not DEGREES_OF_FREEDOM_LOWER_BOUND < nu <= DEGREES_OF_FREEDOM_UPPER_BOUND
        or type(flat_profile_warning) is not bool
        or type(covariance_finding_codes) is not tuple
        or type(scale_finding_codes) is not tuple
        or any(type(code) is not str for code in covariance_finding_codes)
        or any(type(code) is not str for code in scale_finding_codes)
    ):
        raise _fit_error(STUDENT_T_LIKELIHOOD_INVALID, "finding_codes")
    finding_codes = set(covariance_finding_codes) | set(scale_finding_codes)
    if nu <= 2.5:
        finding_codes.add(str(STUDENT_T_SEVERE_TAIL_WARNING))
    if nu >= 100.0:
        finding_codes.add(str(STUDENT_T_NORMAL_LIMIT_WARNING))
    if DEGREES_OF_FREEDOM_UPPER_BOUND - nu <= 1.0:
        finding_codes.add(str(STUDENT_T_UPPER_BOUND_WARNING))
    if flat_profile_warning:
        finding_codes.add(str(STUDENT_T_FLAT_PROFILE_WARNING))
    return tuple(sorted(finding_codes))


def prepare_student_t_likelihood(
    return_matrix: object,
    covariance_estimate: object,
) -> StudentTLikelihoodInput:
    """Prepare triangular-solve distances from raw zero-location return rows."""

    if type(covariance_estimate) is not LedoitWolfCovarianceEstimate:
        raise _fit_error(STUDENT_T_LIKELIHOOD_INVALID, "covariance_estimate")
    estimate = covariance_estimate
    try:
        health = assess_covariance_health(estimate.covariance, require_cholesky=True)
    except CovarianceError:
        raise
    if (
        health.covariance != estimate.covariance
        or health.evidence.canonical_payload() != estimate.health.canonical_payload()
    ):
        raise CovarianceError(
            FailureCode("RISK_COVARIANCE_CHOLESKY_FAILED"),
            field="covariance_estimate",
        )
    try:
        returns = np.asarray(return_matrix, dtype=np.float64)
    except (TypeError, ValueError, OverflowError):
        raise _fit_error(STUDENT_T_LIKELIHOOD_INVALID, "return_matrix") from None
    n = estimate.estimation.observation_count
    p = estimate.estimation.factor_count
    if returns.ndim != 2 or returns.shape != (n, p) or not bool(np.all(np.isfinite(returns))):
        raise _fit_error(STUDENT_T_LIKELIHOOD_INVALID, "return_matrix")
    covariance = np.asarray(estimate.covariance, dtype=np.float64)
    try:
        lower = np.linalg.cholesky(covariance)
    except np.linalg.LinAlgError:
        raise CovarianceError(
            FailureCode("RISK_COVARIANCE_CHOLESKY_FAILED"),
            field="covariance",
        ) from None
    if not bool(np.all(np.isfinite(lower))) or any(float(value) <= 0.0 for value in np.diag(lower)):
        raise CovarianceError(
            FailureCode("RISK_COVARIANCE_CHOLESKY_FAILED"),
            field="cholesky_factor",
        )
    try:
        solved = solve_triangular(
            lower,
            returns.T,
            lower=True,
            check_finite=False,
            overwrite_b=False,
        )
    except Exception:  # qualified SciPy triangular-solve boundary
        raise _fit_error(STUDENT_T_LIKELIHOOD_INVALID, "triangular_solve") from None
    if not bool(np.all(np.isfinite(solved))):
        raise _fit_error(STUDENT_T_LIKELIHOOD_INVALID, "triangular_solve")
    distances = tuple(
        _finite(
            math.fsum(float(value) * float(value) for value in solved[:, index]),
            code=STUDENT_T_LIKELIHOOD_INVALID,
            field="mahalanobis_distance",
        )
        for index in range(n)
    )
    log_determinant = _finite(
        2.0 * math.fsum(math.log(float(value)) for value in np.diag(lower)),
        code=STUDENT_T_LIKELIHOOD_INVALID,
        field="covariance_log_determinant",
    )
    return StudentTLikelihoodInput(
        squared_mahalanobis_distances=distances,
        factor_count=p,
        observation_count=n,
        covariance_log_determinant=log_determinant,
    )


def student_t_average_negative_log_likelihood(
    nu: object,
    likelihood_input: object,
) -> float:
    """Evaluate the full covariance-matched average NLL without an inverse."""

    if type(likelihood_input) is not StudentTLikelihoodInput:
        raise _fit_error(STUDENT_T_LIKELIHOOD_INVALID, "likelihood_input")
    checked_nu = _finite(nu, code=STUDENT_T_LIKELIHOOD_INVALID, field="nu")
    if not DEGREES_OF_FREEDOM_LOWER_BOUND <= checked_nu <= DEGREES_OF_FREEDOM_UPPER_BOUND:
        raise _fit_error(STUDENT_T_LIKELIHOOD_INVALID, "nu")
    p = likelihood_input.factor_count
    n = likelihood_input.observation_count
    try:
        gamma_term = math.lgamma((checked_nu + p) / 2.0) - math.lgamma(checked_nu / 2.0)
        scale_log = math.log((checked_nu - 2.0) * math.pi)
        constant = gamma_term - 0.5 * (p * scale_log + likelihood_input.covariance_log_determinant)
        terms = tuple(
            constant - 0.5 * (checked_nu + p) * math.log1p(distance / (checked_nu - 2.0))
            for distance in likelihood_input.squared_mahalanobis_distances
        )
        objective = -math.fsum(terms) / n
    except (ArithmeticError, OverflowError, ValueError):
        raise _fit_error(STUDENT_T_LIKELIHOOD_INVALID, "objective") from None
    if (
        not math.isfinite(gamma_term)
        or not math.isfinite(scale_log)
        or not math.isfinite(constant)
        or any(not math.isfinite(value) for value in terms)
    ):
        raise _fit_error(STUDENT_T_LIKELIHOOD_INVALID, "objective")
    return _finite(
        objective,
        code=STUDENT_T_LIKELIHOOD_INVALID,
        field="objective_per_observation",
    )


def select_student_t_candidate(
    *,
    interior_candidate_nu: object,
    interior_candidate_objective: object,
    lower_endpoint_objective: object,
    upper_endpoint_objective: object,
) -> StudentTCandidateSelection:
    """Select the exact lowest candidate with interior/lower/upper tie priority."""

    interior_nu = _finite(
        interior_candidate_nu,
        code=STUDENT_T_OPTIMIZER_FAILED,
        field="interior_candidate_nu",
    )
    if not DEGREES_OF_FREEDOM_LOWER_BOUND < interior_nu < DEGREES_OF_FREEDOM_UPPER_BOUND:
        raise _fit_error(STUDENT_T_OPTIMIZER_FAILED, "interior_candidate_nu")
    interior_objective = _finite(
        interior_candidate_objective,
        code=STUDENT_T_OPTIMIZER_FAILED,
        field="interior_candidate_objective",
    )
    lower_objective = _finite(
        lower_endpoint_objective,
        code=STUDENT_T_OPTIMIZER_FAILED,
        field="lower_endpoint_objective",
    )
    upper_objective = _finite(
        upper_endpoint_objective,
        code=STUDENT_T_OPTIMIZER_FAILED,
        field="upper_endpoint_objective",
    )
    objective, source, selected_nu = min(
        (
            (interior_objective, StudentTCandidateSource.INTERIOR, interior_nu),
            (
                lower_objective,
                StudentTCandidateSource.LOWER_ENDPOINT,
                DEGREES_OF_FREEDOM_LOWER_BOUND,
            ),
            (
                upper_objective,
                StudentTCandidateSource.UPPER_ENDPOINT,
                DEGREES_OF_FREEDOM_UPPER_BOUND,
            ),
        ),
        key=lambda item: item[0],
    )
    return StudentTCandidateSelection(source, selected_nu, objective)


def optimize_student_t_degrees_of_freedom(
    likelihood_input: object,
    *,
    _minimize_scalar_impl: _MinimizeScalar = minimize_scalar,
) -> StudentTOptimizerEvidence:
    """Run the exact bounded optimizer and retain every objective callback."""

    if type(likelihood_input) is not StudentTLikelihoodInput:
        raise _fit_error(STUDENT_T_LIKELIHOOD_INVALID, "likelihood_input")
    checked_input = likelihood_input
    evaluations: list[StudentTObjectiveEvaluation] = []

    def evaluate(nu: object, phase: StudentTObjectivePhase) -> float:
        checked_nu = _finite(nu, code=STUDENT_T_LIKELIHOOD_INVALID, field="nu")
        objective = student_t_average_negative_log_likelihood(checked_nu, checked_input)
        evaluations.append(
            StudentTObjectiveEvaluation(
                evaluation_index=len(evaluations),
                phase=phase,
                nu=checked_nu,
                objective_per_observation=objective,
            )
        )
        return objective

    def optimizer_objective(nu: float) -> float:
        return evaluate(nu, StudentTObjectivePhase.BOUNDED_OPTIMIZER)

    try:
        result = _minimize_scalar_impl(
            optimizer_objective,
            method="bounded",
            bounds=(DEGREES_OF_FREEDOM_LOWER_BOUND, DEGREES_OF_FREEDOM_UPPER_BOUND),
            options={"xatol": OPTIMIZER_XATOL, "maxiter": OPTIMIZER_MAXITER},
        )
    except StudentTFitError:
        raise
    except Exception:  # qualified SciPy optimizer boundary
        raise _fit_error(STUDENT_T_OPTIMIZER_FAILED, "bounded_optimizer") from None
    success = result.get("success", False)
    interior_nu = _finite(
        result.get("x", math.nan),
        code=STUDENT_T_OPTIMIZER_FAILED,
        field="interior_candidate_nu",
    )
    interior_objective = _finite(
        result.get("fun", math.nan),
        code=STUDENT_T_OPTIMIZER_FAILED,
        field="interior_candidate_objective",
    )
    iteration_count = _result_count(result, "nit")
    function_count = _result_count(result, "nfev")
    if (
        success is not True
        or not DEGREES_OF_FREEDOM_LOWER_BOUND < interior_nu < DEGREES_OF_FREEDOM_UPPER_BOUND
        or function_count != len(evaluations)
        or not any(
            row.nu == interior_nu and row.objective_per_observation == interior_objective
            for row in evaluations
        )
    ):
        raise _fit_error(STUDENT_T_OPTIMIZER_FAILED, "bounded_optimizer_result")

    lower_objective = evaluate(
        DEGREES_OF_FREEDOM_LOWER_BOUND,
        StudentTObjectivePhase.LOWER_ENDPOINT,
    )
    upper_objective = evaluate(
        DEGREES_OF_FREEDOM_UPPER_BOUND,
        StudentTObjectivePhase.UPPER_ENDPOINT,
    )
    selected = select_student_t_candidate(
        interior_candidate_nu=interior_nu,
        interior_candidate_objective=interior_objective,
        lower_endpoint_objective=lower_objective,
        upper_endpoint_objective=upper_objective,
    )
    selected_objective = evaluate(
        selected.selected_degrees_of_freedom,
        StudentTObjectivePhase.SELECTED_RECOMPUTATION,
    )
    reconciliation_residual = abs(selected_objective - selected.candidate_objective_per_observation)
    tolerance = (
        OBJECTIVE_RECONCILIATION_EPS_MULTIPLIER
        * _EPSILON
        * max(
            1.0,
            abs(selected_objective),
        )
    )
    if not math.isfinite(reconciliation_residual) or reconciliation_residual > tolerance:
        raise _fit_error(STUDENT_T_OPTIMIZER_FAILED, "objective_reconciliation")
    try:
        return StudentTOptimizerEvidence(
            optimizer_policy_id=STUDENT_T_OPTIMIZER_POLICY_ID,
            lower_bound=DEGREES_OF_FREEDOM_LOWER_BOUND,
            upper_bound=DEGREES_OF_FREEDOM_UPPER_BOUND,
            xatol=OPTIMIZER_XATOL,
            maxiter=OPTIMIZER_MAXITER,
            optimizer_success=True,
            iteration_count=iteration_count,
            function_evaluation_count=function_count,
            ordered_objective_evaluations=tuple(evaluations),
            interior_candidate_nu=interior_nu,
            interior_candidate_objective=interior_objective,
            lower_endpoint_objective=lower_objective,
            upper_endpoint_objective=upper_objective,
            selected_candidate_source=selected.selected_candidate_source,
            selected_degrees_of_freedom=selected.selected_degrees_of_freedom,
            selected_objective_per_observation=selected_objective,
            lower_bound_distance=(
                selected.selected_degrees_of_freedom - DEGREES_OF_FREEDOM_LOWER_BOUND
            ),
            upper_bound_distance=(
                DEGREES_OF_FREEDOM_UPPER_BOUND - selected.selected_degrees_of_freedom
            ),
            objective_reconciliation_residual=reconciliation_residual,
            termination_code="ACCEPTED",
        )
    except ModelContractError:
        raise _fit_error(STUDENT_T_OPTIMIZER_FAILED, "optimizer_evidence") from None


def _profile_root(
    likelihood_input: StudentTLikelihoodInput,
    optimizer: StudentTOptimizerEvidence,
    *,
    side: StudentTProfileSide,
    brentq_impl: _Brentq,
) -> StudentTProfileRootEvidence:
    selected_nu = optimizer.selected_degrees_of_freedom
    selected_objective = optimizer.selected_objective_per_observation
    outer = (
        DEGREES_OF_FREEDOM_LOWER_BOUND
        if side is StudentTProfileSide.LOWER
        else DEGREES_OF_FREEDOM_UPPER_BOUND
    )
    bracket = (
        (DEGREES_OF_FREEDOM_LOWER_BOUND, selected_nu)
        if side is StudentTProfileSide.LOWER
        else (selected_nu, DEGREES_OF_FREEDOM_UPPER_BOUND)
    )
    evaluations: list[StudentTProfileRootEvaluation] = []

    def recording_g(nu: float) -> float:
        objective = student_t_average_negative_log_likelihood(nu, likelihood_input)
        g_value = _finite(
            likelihood_input.observation_count * (objective - selected_objective)
            - LIKELIHOOD_RATIO_95 / 2.0,
            code=STUDENT_T_LIKELIHOOD_INVALID,
            field="profile_g_value",
        )
        evaluations.append(
            StudentTProfileRootEvaluation(
                evaluation_index=len(evaluations),
                nu=float(nu),
                objective_per_observation=objective,
                g_value=g_value,
            )
        )
        return g_value

    outer_g = recording_g(outer)
    if outer_g <= 0.0:
        return StudentTProfileRootEvidence(
            side=side,
            status=StudentTProfileRootStatus.BOUND_TRUNCATED,
            bracket_lower=bracket[0],
            bracket_upper=bracket[1],
            endpoint=outer,
            iteration_count=0,
            function_evaluation_count=1,
            ordered_evaluations=tuple(evaluations),
        )
    try:
        root, root_result = brentq_impl(
            recording_g,
            bracket[0],
            bracket[1],
            xtol=PROFILE_ROOT_XTOL,
            rtol=PROFILE_ROOT_RTOL,
            maxiter=PROFILE_ROOT_MAXITER,
            full_output=True,
            disp=False,
        )
    except StudentTFitError:
        raise
    except Exception:  # qualified SciPy root boundary
        raise _fit_error(STUDENT_T_PROFILE_ROOT_FAILED, f"{side.value.lower()}_root") from None
    checked_root = _finite(
        root,
        code=STUDENT_T_PROFILE_ROOT_FAILED,
        field=f"{side.value.lower()}_root",
    )
    if (
        root_result.converged is not True
        or type(root_result.iterations) is not int
        or root_result.iterations < 1
        or type(root_result.function_calls) is not int
        or root_result.function_calls < 1
        or len(evaluations) != 1 + root_result.function_calls
        or not bracket[0] < checked_root < bracket[1]
        or not any(row.nu == checked_root for row in evaluations[1:])
    ):
        raise _fit_error(STUDENT_T_PROFILE_ROOT_FAILED, f"{side.value.lower()}_root")
    try:
        return StudentTProfileRootEvidence(
            side=side,
            status=StudentTProfileRootStatus.ROOT_FOUND,
            bracket_lower=bracket[0],
            bracket_upper=bracket[1],
            endpoint=checked_root,
            iteration_count=root_result.iterations,
            function_evaluation_count=1 + root_result.function_calls,
            ordered_evaluations=tuple(evaluations),
        )
    except ModelContractError:
        raise _fit_error(STUDENT_T_PROFILE_ROOT_FAILED, f"{side.value.lower()}_root") from None


def calculate_student_t_profile_likelihood(
    likelihood_input: object,
    optimizer_evidence: object,
    *,
    model_id: str,
    return_snapshot_id: str,
    ordered_risk_factor_ids: tuple[str, ...],
    covariance_estimate: LedoitWolfCovarianceEstimate,
    _brentq_impl: _Brentq = brentq,
) -> tuple[StudentTProfileLikelihoodEvidence, StudentTObjectiveProfile]:
    """Build exact LR roots and the 65-node-plus-special-point objective profile."""

    if type(likelihood_input) is not StudentTLikelihoodInput:
        raise _fit_error(STUDENT_T_LIKELIHOOD_INVALID, "likelihood_input")
    if type(optimizer_evidence) is not StudentTOptimizerEvidence:
        raise _fit_error(STUDENT_T_PROFILE_ROOT_FAILED, "optimizer_evidence")
    checked_input = likelihood_input
    optimizer = optimizer_evidence
    lower_root = _profile_root(
        checked_input,
        optimizer,
        side=StudentTProfileSide.LOWER,
        brentq_impl=_brentq_impl,
    )
    upper_root = _profile_root(
        checked_input,
        optimizer,
        side=StudentTProfileSide.UPPER,
        brentq_impl=_brentq_impl,
    )
    selected_nu = optimizer.selected_degrees_of_freedom
    selected_objective = optimizer.selected_objective_per_observation
    lower_95 = lower_root.endpoint
    upper_95 = upper_root.endpoint
    relative_width = _finite(
        (upper_95 - lower_95) / selected_nu,
        code=STUDENT_T_PROFILE_ROOT_FAILED,
        field="relative_profile_width",
    )
    lower_truncated = lower_root.status is StudentTProfileRootStatus.BOUND_TRUNCATED
    upper_truncated = upper_root.status is StudentTProfileRootStatus.BOUND_TRUNCATED
    flat_warning = lower_truncated or upper_truncated or relative_width >= 1.0
    cutoff = _finite(
        selected_objective + LIKELIHOOD_RATIO_95 / (2.0 * checked_input.observation_count),
        code=STUDENT_T_LIKELIHOOD_INVALID,
        field="likelihood_ratio_objective_cutoff",
    )

    fixed_nodes = (
        DEGREES_OF_FREEDOM_LOWER_BOUND,
        *(
            2.0 + math.exp(math.log(0.05) + (index / 64.0) * (math.log(198.0) - math.log(0.05)))
            for index in range(1, 64)
        ),
        DEGREES_OF_FREEDOM_UPPER_BOUND,
    )
    kinds_by_nu: dict[float, set[StudentTProfilePointKind]] = {}
    for nu in fixed_nodes:
        kinds_by_nu.setdefault(nu, set()).add(StudentTProfilePointKind.FIXED_PROFILE_NODE)
    for nu, kind in (
        (optimizer.interior_candidate_nu, StudentTProfilePointKind.OPTIMIZER_RESULT),
        (selected_nu, StudentTProfilePointKind.SELECTED_OPTIMUM),
        (lower_95, StudentTProfilePointKind.LR_LOWER),
        (upper_95, StudentTProfilePointKind.LR_UPPER),
    ):
        kinds_by_nu.setdefault(nu, set()).add(kind)
    kind_order = tuple(StudentTProfilePointKind)
    points = tuple(
        StudentTProfilePoint(
            profile_point_index=index,
            nu=nu,
            objective_per_observation=(
                objective := student_t_average_negative_log_likelihood(nu, checked_input)
            ),
            point_kinds=tuple(kind for kind in kind_order if kind in kinds_by_nu[nu]),
            likelihood_ratio_cutoff=cutoff,
            inside_likelihood_ratio_interval=objective <= cutoff,
        )
        for index, nu in enumerate(sorted(kinds_by_nu))
    )
    try:
        profile = StudentTObjectiveProfile(
            model_id=model_id,
            likelihood_policy_id=STUDENT_T_LIKELIHOOD_POLICY_ID,
            optimizer_policy_id=STUDENT_T_OPTIMIZER_POLICY_ID,
            uncertainty_policy_id=STUDENT_T_UNCERTAINTY_POLICY_ID,
            return_snapshot_id=return_snapshot_id,
            ordered_risk_factor_ids=ordered_risk_factor_ids,
            covariance_estimate=covariance_estimate,
            degrees_of_freedom_lower_bound=DEGREES_OF_FREEDOM_LOWER_BOUND,
            degrees_of_freedom_upper_bound=DEGREES_OF_FREEDOM_UPPER_BOUND,
            selected_degrees_of_freedom=selected_nu,
            ordered_profile_points=points,
        )
        evidence = StudentTProfileLikelihoodEvidence(
            uncertainty_policy_id=STUDENT_T_UNCERTAINTY_POLICY_ID,
            likelihood_ratio_constant=LIKELIHOOD_RATIO_95,
            likelihood_ratio_objective_cutoff=cutoff,
            lower_root=lower_root,
            upper_root=upper_root,
            lower_95=lower_95,
            upper_95=upper_95,
            lower_truncated=lower_truncated,
            upper_truncated=upper_truncated,
            relative_profile_width=relative_width,
            flat_profile_warning=flat_warning,
            objective_profile_id=profile.objective_profile_id,
        )
    except ModelContractError:
        raise _fit_error(STUDENT_T_PROFILE_ROOT_FAILED, "profile_evidence") from None
    return evidence, profile


def calibrate_student_t_state(
    *,
    descriptor: object,
    request: object,
    covariance_estimate: object,
    _minimize_scalar_impl: _MinimizeScalar = minimize_scalar,
    _brentq_impl: _Brentq = brentq,
) -> StudentTCalibrationResult:
    """Create one exact covariance-matched fitted state from an accepted covariance."""

    if (
        type(descriptor) is not ModelDescriptor
        or descriptor.model_family is not ModelFamily.STUDENT_T
        or descriptor.model_semantic_version != "2.0.0"
        or type(request) is not ModelFitRequest
        or type(covariance_estimate) is not LedoitWolfCovarianceEstimate
    ):
        raise _fit_error(STUDENT_T_LIKELIHOOD_INVALID, "calibration_input")
    estimate = covariance_estimate
    likelihood = prepare_student_t_likelihood(request.return_matrix, estimate)
    optimizer = optimize_student_t_degrees_of_freedom(
        likelihood,
        _minimize_scalar_impl=_minimize_scalar_impl,
    )
    if optimizer.lower_bound_distance <= 0.01:
        raise _fit_error(STUDENT_T_NU_LOWER_BOUND_FAILED, "degrees_of_freedom")
    profile_evidence, profile = calculate_student_t_profile_likelihood(
        likelihood,
        optimizer,
        model_id=descriptor.model_id,
        return_snapshot_id=request.return_snapshot_id,
        ordered_risk_factor_ids=request.ordered_risk_factor_ids,
        covariance_estimate=estimate,
        _brentq_impl=_brentq_impl,
    )
    nu = optimizer.selected_degrees_of_freedom
    scale_factor = (nu - 2.0) / nu
    scale_matrix = tuple(
        tuple(scale_factor * value for value in row) for row in estimate.covariance
    )
    try:
        scale_health_result = assess_covariance_health(scale_matrix, require_cholesky=True)
    except CovarianceError:
        raise _fit_error(STUDENT_T_SCALE_MATRIX_INVALID, "scale_matrix") from None
    if scale_health_result.covariance != scale_matrix:
        raise _fit_error(STUDENT_T_SCALE_MATRIX_INVALID, "scale_matrix")
    scale_evidence = scale_health_result.evidence
    scale_health = ScaleMatrixHealth(
        policy_id=scale_evidence.policy_id,
        original_relative_symmetry_residual=scale_evidence.original_relative_symmetry_residual,
        symmetrized=scale_evidence.symmetrized,
        minimum_eigenvalue=scale_evidence.minimum_eigenvalue,
        maximum_eigenvalue=scale_evidence.maximum_eigenvalue,
        condition_number=scale_evidence.condition_number,
        cholesky_status=scale_evidence.cholesky_status,
        finding_codes=tuple(str(code) for code in scale_evidence.finding_codes),
    )
    finding_codes = student_t_finding_codes(
        degrees_of_freedom=nu,
        flat_profile_warning=profile_evidence.flat_profile_warning,
        covariance_finding_codes=tuple(str(code) for code in estimate.health.finding_codes),
        scale_finding_codes=scale_health.finding_codes,
    )
    try:
        state = StudentTFittedState(
            covariance_estimate=estimate,
            matrix_health_policy_id=COVARIANCE_HEALTH_POLICY_ID,
            likelihood_policy_id=STUDENT_T_LIKELIHOOD_POLICY_ID,
            optimizer_policy_id=STUDENT_T_OPTIMIZER_POLICY_ID,
            uncertainty_policy_id=STUDENT_T_UNCERTAINTY_POLICY_ID,
            return_snapshot_id=request.return_snapshot_id,
            ordered_risk_factor_ids=request.ordered_risk_factor_ids,
            degrees_of_freedom_bounds=(
                DEGREES_OF_FREEDOM_LOWER_BOUND,
                DEGREES_OF_FREEDOM_UPPER_BOUND,
            ),
            degrees_of_freedom=nu,
            objective_per_observation=optimizer.selected_objective_per_observation,
            optimizer_evidence=optimizer,
            profile_likelihood_evidence=profile_evidence,
            objective_profile_id=profile.objective_profile_id,
            covariance_to_scale_factor=scale_factor,
            scale_matrix=scale_matrix,
            scale_matrix_health=scale_health,
            finding_codes=finding_codes,
            _objective_profile=profile,
        )
    except ModelContractError:
        raise _fit_error(STUDENT_T_SCALE_MATRIX_INVALID, "fitted_state") from None
    return StudentTCalibrationResult(fitted_state=state, objective_profile=profile)


def construct_student_t_fitted_model(
    descriptor: object,
    request: object,
    *,
    _minimize_scalar_impl: _MinimizeScalar = minimize_scalar,
    _brentq_impl: _Brentq = brentq,
) -> StudentTFitArtifacts:
    """Validate, estimate covariance, calibrate, and seal one Student-t fit."""

    if type(descriptor) is not ModelDescriptor or type(request) is not ModelFitRequest:
        raise ModelContractError(FailureCode("MODEL_FIT_REQUEST_INVALID"), field="request")
    if (
        descriptor.model_family is not ModelFamily.STUDENT_T
        or descriptor.model_semantic_version != "2.0.0"
    ):
        raise ModelContractError(FailureCode("MODEL_FIT_REQUEST_INVALID"), field="model_family")
    validate_fit_request(descriptor, request)
    count = len(request.selected_return_dates)
    if request.estimation_window_policy_id != ESTIMATION_WINDOW_POLICY_ID:
        raise ModelContractError(
            FailureCode("STUDENT_T_ESTIMATION_WINDOW_POLICY_INVALID"),
            field="estimation_window_policy_id",
        )
    if not MINIMUM_OBSERVATIONS <= count <= TARGET_OBSERVATIONS:
        raise ModelContractError(
            FailureCode(
                "STUDENT_T_HISTORY_INSUFFICIENT"
                if count < MINIMUM_OBSERVATIONS
                else "STUDENT_T_HISTORY_EXCEEDS_WINDOW"
            ),
            field="selected_return_dates",
        )
    estimate = estimate_ledoit_wolf_covariance(request.return_matrix, require_cholesky=True)
    calibration = calibrate_student_t_state(
        descriptor=descriptor,
        request=request,
        covariance_estimate=estimate,
        _minimize_scalar_impl=_minimize_scalar_impl,
        _brentq_impl=_brentq_impl,
    )
    fitted = FittedModel(
        descriptor=descriptor,
        fit_request=request,
        fitted_state=calibration.fitted_state,
    )
    return StudentTFitArtifacts(
        fitted_model=fitted,
        objective_profile=calibration.objective_profile,
    )


def _finding(
    *,
    code: FindingCode,
    severity: FindingSeverity,
    stage: FindingStage,
    model_id: str,
    message: str,
    context: object,
) -> ControlFinding:
    return ControlFinding(
        finding_code=code,
        severity=severity,
        stage=stage,
        scope=FindingScope.MODEL,
        entity_ids=(model_id,),
        message=message,
        context=context,
        policy_version=MODEL_POLICY_VERSION,
        disposition=FindingDisposition.UNRESOLVED,
    )


class StudentTModel:
    """Covariance-matched common-nu fit and deterministic analytical delta-t."""

    __slots__ = ("_descriptor",)

    def __init__(self, *, code_source_id: object) -> None:
        self._descriptor = ModelDescriptor(
            model_family=ModelFamily.STUDENT_T,
            code_source_id=code_source_id,
            model_semantic_version="2.0.0",
        )

    def descriptor(self) -> ModelDescriptor:
        return self._descriptor

    def capabilities(self) -> tuple[EvaluationCapability, ...]:
        return self._descriptor.supported_evaluation_capabilities

    def _fit_failure(self, code: FindingCode, *, field: str) -> ModelFitOutcome:
        diagnostics = ModelDiagnostics(
            payload={
                "failure_code": str(code),
                "failure_field": field,
                "fit_algorithm_id": self._descriptor.fit_algorithm_id,
                "model_id": self._descriptor.model_id,
            }
        )
        return ModelFitOutcome(
            status=FitOutcomeStatus.FIT_FAILED,
            fitted_model=None,
            findings=(
                _finding(
                    code=code,
                    severity=FindingSeverity.ERROR,
                    stage=FindingStage.FIT,
                    model_id=self._descriptor.model_id,
                    message="Student-t fit failed a typed contract or numerical control.",
                    context={"field": field},
                ),
            ),
            diagnostics=diagnostics,
        )

    def fit(self, request: ModelFitRequest) -> ModelFitOutcome:
        try:
            artifacts = construct_student_t_fitted_model(self._descriptor, request)
        except (ModelContractError, CovarianceError, StudentTFitError) as exc:
            return self._fit_failure(FindingCode(str(exc.code)), field=exc.field)
        fitted = artifacts.fitted_model
        state = cast(StudentTFittedState, fitted.fitted_state)
        warning_codes = set(state.finding_codes)
        if len(request.selected_return_dates) < TARGET_OBSERVATIONS:
            warning_codes.add(str(SHORT_HISTORY_WARNING))
        findings = tuple(
            _finding(
                code=FindingCode(code),
                severity=FindingSeverity.WARNING,
                stage=FindingStage.FIT,
                model_id=self._descriptor.model_id,
                message="Student-t fit completed with a typed warning.",
                context={"warning_code": code},
            )
            for code in sorted(warning_codes)
        )
        diagnostics = ModelDiagnostics(
            payload={
                "covariance_estimate": state.covariance_estimate.canonical_payload(),
                "effective_observation_count": len(request.selected_return_dates),
                "estimation_window_policy_id": ESTIMATION_WINDOW_POLICY_ID,
                "fit_algorithm_id": self._descriptor.fit_algorithm_id,
                "formula_library": {
                    "numpy_version": np.__version__,
                    "scipy_brentq": "scipy.optimize.brentq",
                    "scipy_minimize_scalar": "scipy.optimize.minimize_scalar",
                    "scipy_solve_triangular": "scipy.linalg.solve_triangular",
                    "scipy_version": SCIPY_VERSION,
                },
                "objective_profile": artifacts.objective_profile.canonical_payload(),
                "ordered_risk_factor_ids": list(request.ordered_risk_factor_ids),
                "student_t_fitted_state": state.canonical_payload(),
            },
            references=(state.objective_profile_id,),
        )
        return ModelFitOutcome(
            status=(
                FitOutcomeStatus.FIT_COMPLETED_WITH_WARNINGS
                if findings
                else FitOutcomeStatus.FIT_COMPLETED
            ),
            fitted_model=fitted,
            findings=findings,
            diagnostics=diagnostics,
        )

    def _evaluation_failure(self, code: FindingCode, *, field: str) -> ModelEvaluationOutcome:
        diagnostics = ModelDiagnostics(
            payload={
                "evaluation_algorithm_id": ANALYTICAL_DELTA_T_ID,
                "failure_code": str(code),
                "failure_field": field,
                "model_id": self._descriptor.model_id,
            }
        )
        return ModelEvaluationOutcome(
            status=EvaluationOutcomeStatus.EVALUATION_FAILED,
            output=None,
            findings=(
                _finding(
                    code=code,
                    severity=FindingSeverity.ERROR,
                    stage=FindingStage.RISK,
                    model_id=self._descriptor.model_id,
                    message="Analytical delta-t evaluation failed a typed control.",
                    context={"field": field},
                ),
            ),
            diagnostics=diagnostics,
        )

    def evaluate(
        self,
        fitted_model: FittedModel,
        request: ModelEvaluationRequest,
        random_stream: object | None,
    ) -> ModelEvaluationOutcome:
        try:
            validate_evaluation_request(self._descriptor, fitted_model, request)
        except ModelContractError as exc:
            return self._evaluation_failure(FindingCode(str(exc.code)), field=exc.field)
        if request.evaluation_method is not EvaluationMethod.ANALYTICAL_DELTA_T:
            return self._evaluation_failure(
                FindingCode("MODEL_METHOD_HORIZON_NOT_SUPPORTED"),
                field="evaluation_method",
            )
        if random_stream is not None:
            return self._evaluation_failure(
                FindingCode("MODEL_EVALUATION_FIELD_INAPPLICABLE"),
                field="random_stream",
            )
        exposure = request.analytical_exposure
        if exposure is None:  # common validation narrows this branch
            return self._evaluation_failure(
                FindingCode("MODEL_EVALUATION_EXPOSURE_REQUIRED"),
                field="analytical_exposure",
            )
        if exposure.ordered_risk_factor_ids != fitted_model.fit_request.ordered_risk_factor_ids:
            return self._evaluation_failure(
                FindingCode("MODEL_EVALUATION_LINEAGE_MISMATCH"),
                field="analytical_exposure.ordered_risk_factor_ids",
            )
        state = fitted_model.fitted_state
        if type(state) is not StudentTFittedState:
            return self._evaluation_failure(
                FindingCode("MODEL_FITTED_STATE_INVALID"),
                field="fitted_state",
            )
        try:
            covariance = AnalyticalCovarianceInput(
                covariance=state.covariance_estimate.covariance,
                estimator_id=state.covariance_estimate.estimation.estimator_id,
                matrix_health_policy_id=state.matrix_health_policy_id,
            )
            risk = calculate_analytical_delta_t(
                exposure,
                covariance,
                degrees_of_freedom=state.degrees_of_freedom,
                covariance_to_scale_factor=state.covariance_to_scale_factor,
                model_id=self._descriptor.model_id,
                fitted_model_id=fitted_model.fitted_model_id,
            )
        except AnalyticalDeltaTRiskError as exc:
            return self._evaluation_failure(FindingCode(str(exc.code)), field=exc.field)
        finding_codes = tuple(sorted(set(state.finding_codes) | set(risk.diagnostic_codes)))
        analytical_payload = risk.canonical_payload()
        diagnostics = ModelDiagnostics(
            payload={
                "covariance_lineage": covariance.canonical_payload(),
                "covariance_to_scale_factor": state.covariance_to_scale_factor,
                "degrees_of_freedom": state.degrees_of_freedom,
                "evaluation_diagnostics": analytical_payload,
                "exposure_lineage": exposure.canonical_payload(),
                "finding_codes": list(finding_codes),
                "objective_profile_id": state.objective_profile_id,
                "profile_likelihood_evidence": (
                    state.profile_likelihood_evidence.canonical_payload()
                ),
                "scale_matrix_health": state.scale_matrix_health.canonical_payload(),
                "table_paths": [],
            },
            references=(state.objective_profile_id,),
        )
        informational = tuple(
            _finding(
                code=FindingCode(code),
                severity=FindingSeverity.INFO,
                stage=FindingStage.RISK,
                model_id=self._descriptor.model_id,
                message="Analytical delta-t recorded a typed numerical diagnostic.",
                context={"diagnostic_code": code},
            )
            for code in risk.diagnostic_codes
            if code in {BILINEAR_VARIANCE_ROUNDOFF_ID, ANALYTICAL_ZERO_RISK_DIAGNOSTIC_ID}
        )
        output = AnalyticalRiskOutput(
            fitted_model_id=fitted_model.fitted_model_id,
            evaluation_method=EvaluationMethod.ANALYTICAL_DELTA_T,
            horizon=Horizon.ONE_US_SESSION,
            exposure_input_hash=exposure.exposure_vector_hash,
            analytical_payload=CanonicalObject(analytical_payload),
            scenario_availability=AvailabilityEnvelope[CanonicalObject](
                state=ResultAvailability.NOT_APPLICABLE,
                reason_code=ANALYTICAL_METHOD_HAS_NO_SCENARIOS,
            ),
            diagnostics=diagnostics,
        )
        return ModelEvaluationOutcome(
            status=EvaluationOutcomeStatus.EVALUATION_COMPLETED,
            output=output,
            findings=informational,
            diagnostics=diagnostics,
        )

    def diagnostics(self, fitted_model: FittedModel) -> ModelDiagnostics:
        if (
            type(fitted_model) is not FittedModel
            or fitted_model.descriptor != self._descriptor
            or type(fitted_model.fitted_state) is not StudentTFittedState
        ):
            raise ModelContractError(
                FailureCode("MODEL_FITTED_STATE_INVALID"),
                field="fitted_model",
            )
        state = fitted_model.fitted_state
        profile = state.objective_profile
        return ModelDiagnostics(
            payload={
                "fit_request": fitted_model.identity_payload(),
                "fitted_model_id": fitted_model.fitted_model_id,
                "fitted_state": state.canonical_payload(),
                "objective_profile": profile.canonical_payload(),
            },
            references=(profile.objective_profile_id,),
        )


__all__ = [
    "ANALYTICAL_METHOD_HAS_NO_EMPIRICAL_TAIL",
    "ANALYTICAL_METHOD_HAS_NO_MONTE_CARLO_PRECISION",
    "ANALYTICAL_METHOD_HAS_NO_RANDOM_STREAM",
    "ANALYTICAL_METHOD_HAS_NO_SCENARIOS",
    "ANALYTICAL_METHOD_HAS_NO_SCENARIO_CONTRIBUTIONS",
    "DEGREES_OF_FREEDOM_LOWER_BOUND",
    "DEGREES_OF_FREEDOM_UPPER_BOUND",
    "ESTIMATION_WINDOW_POLICY_ID",
    "LIKELIHOOD_RATIO_95",
    "MINIMUM_OBSERVATIONS",
    "OPTIMIZER_MAXITER",
    "OPTIMIZER_XATOL",
    "PROFILE_ROOT_MAXITER",
    "PROFILE_ROOT_RTOL",
    "PROFILE_ROOT_XTOL",
    "SHORT_HISTORY_WARNING",
    "STUDENT_T_FLAT_PROFILE_WARNING",
    "STUDENT_T_LIKELIHOOD_INVALID",
    "STUDENT_T_NORMAL_LIMIT_WARNING",
    "STUDENT_T_NU_LOWER_BOUND_FAILED",
    "STUDENT_T_OPTIMIZER_FAILED",
    "STUDENT_T_PROFILE_ROOT_FAILED",
    "STUDENT_T_SCALE_MATRIX_INVALID",
    "STUDENT_T_SEVERE_TAIL_WARNING",
    "STUDENT_T_UPPER_BOUND_WARNING",
    "TARGET_OBSERVATIONS",
    "StudentTCalibrationResult",
    "StudentTCandidateSelection",
    "StudentTFitArtifacts",
    "StudentTFitError",
    "StudentTLikelihoodInput",
    "StudentTModel",
    "calculate_student_t_profile_likelihood",
    "calibrate_student_t_state",
    "construct_student_t_fitted_model",
    "optimize_student_t_degrees_of_freedom",
    "prepare_student_t_likelihood",
    "select_student_t_candidate",
    "student_t_average_negative_log_likelihood",
    "student_t_finding_codes",
]
