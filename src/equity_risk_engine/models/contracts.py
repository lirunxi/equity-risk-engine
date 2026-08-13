"""Closed internal market-model protocol and D118/D120 content identities.

This module defines contract records only. It owns no fitting, scenario generation,
valuation, portfolio P&L, persistence, reporting, provider, or user-interface behavior.
"""

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import date, datetime
from enum import StrEnum
from hashlib import sha256
from typing import Generic, Protocol, TypeVar, cast, runtime_checkable

from equity_risk_engine.domain.canonical import canonical_json_bytes
from equity_risk_engine.domain.findings import CanonicalObject, ControlFinding
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_SUPPORT_START,
    USEquitiesCalendar,
    to_utc_instant,
)
from equity_risk_engine.domain.vocabulary import (
    FailureCode,
    FindingCode,
    FindingDisposition,
    FindingSeverity,
    HistoricalMode,
    ResultAvailability,
)
from equity_risk_engine.risk.covariance import (
    COVARIANCE_HEALTH_POLICY_ID,
    LEDOIT_WOLF_SCALED_IDENTITY_ID,
    CholeskyStatus,
    CovarianceError,
    LedoitWolfCovarianceEstimate,
    assess_covariance_health,
)
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput

MODEL_IDENTITY_SCHEMA_VERSION = "1.0"
MODEL_IDENTITY_SCHEMA_VERSION_V2 = "2.0"
FITTED_MODEL_IDENTITY_SCHEMA_VERSION = "1.0"
CONFIGURATION_SCHEMA_VERSION = "1.0"
CONFIGURATION_SCHEMA_VERSION_V2 = "2.0"
DIAGNOSTICS_SCHEMA_VERSION = "1.0"
DIAGNOSTICS_SCHEMA_VERSION_V2 = "2.0"

DELTA_NORMAL_COVARIANCE_FIT_ID = "DELTA_NORMAL_COVARIANCE_FIT_V1"
ANALYTICAL_DELTA_NORMAL_ID = "ANALYTICAL_DELTA_NORMAL_V1"
NORMAL_MONTE_CARLO_VALIDATION_ID = "NORMAL_MONTE_CARLO_VALIDATION_V1"
HISTORICAL_WINDOW_FIT_ID = "HISTORICAL_WINDOW_FIT_V1"
EMPIRICAL_HISTORICAL_ENUMERATION_ID = "EMPIRICAL_HISTORICAL_ENUMERATION_V1"
UNCHANGED_ROW_POLICY_ID = "UNCHANGED_ALIGNED_LOG_RETURN_ROWS_V1"
EQUAL_WEIGHT_POLICY_ID = "EQUAL_OBSERVED_DATE_WEIGHT_V1"

HISTORICAL_MULTI_HORIZON_WINDOW_FIT_ID = "HISTORICAL_MULTI_HORIZON_WINDOW_FIT_V2"
DIRECT_HISTORICAL_10D_ENUMERATION_ID = "DIRECT_HISTORICAL_10D_ENUMERATION_V1"
FILTERED_HISTORICAL_GJR_GARCH_FIT_ID = "FILTERED_HISTORICAL_GJR_GARCH_FIT_V2"
DETERMINISTIC_FILTERED_HISTORICAL_1D_ID = "DETERMINISTIC_FILTERED_HISTORICAL_ENUMERATION_1D_V1"
DETERMINISTIC_FILTERED_HISTORICAL_10D_ID = (
    "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_ENUMERATION_10D_V1"
)
COVARIANCE_MATCHED_STUDENT_T_FIT_ID = "COVARIANCE_MATCHED_STUDENT_T_FIT_V1"
ANALYTICAL_DELTA_T_ID = "ANALYTICAL_DELTA_T_V1"

TEN_SESSION_BLOCK_POLICY_ID = "LATEST_1250_CONSECUTIVE_10_SESSION_BLOCKS_V1"
TEN_SESSION_WEIGHT_POLICY_ID = "EQUAL_ENUMERATED_SCENARIO_WEIGHT_V1"
TAIL_SOURCE_POLICY_ID = "CONTIGUOUS_SOURCE_INTERVAL_TAIL_CONCENTRATION_V1"
CONDITIONAL_VOLATILITY_POLICY_ID = "ZERO_MEAN_GJR_GARCH_GAUSSIAN_QMLE_V1"
VOLATILITY_DIAGNOSTICS_POLICY_ID = "VOLATILITY_RESIDUAL_DIAGNOSTICS_V1"
VOLATILITY_FALLBACK_POLICY_ID = "SYMMETRIC_GARCH_ONLY_AFTER_GJR_FAILURE_V1"
VOLATILITY_INITIALIZATION_POLICY_ID = "GARCH_INITIAL_OMEGA_FLOOR_V1"
VOLATILITY_LIKELIHOOD_ID = "GAUSSIAN_QMLE_ZERO_MEAN_AVERAGE_NLL_V1"
VOLATILITY_OPTIMIZER_POLICY_ID = "SCIPY_SLSQP_CONSTRAINED_MULTISTART_V1"
VOLATILITY_CONSTRAINT_POLICY_ID = "GJR_GARCH_NONNEGATIVE_STATIONARITY_CONSTRAINTS_V1"
PRESAMPLE_VARIANCE_POLICY_ID = "UNBIASED_SAMPLE_VARIANCE_PRESAMPLE_V1"
RESIDUAL_NORMALIZATION_POLICY_ID = "CENTERED_UNIT_SAMPLE_VARIANCE_RESIDUALS_V1"
TEN_SESSION_RECURSION_POLICY_ID = "GJR_GARCH_RECURSIVE_VARIANCE_10D_V1"
STUDENT_T_LIKELIHOOD_POLICY_ID = "COVARIANCE_MATCHED_STUDENT_T_AVERAGE_NLL_V1"
STUDENT_T_OPTIMIZER_POLICY_ID = "SCIPY_BOUNDED_SCALAR_NU_OPTIMIZER_V1"
STUDENT_T_UNCERTAINTY_POLICY_ID = "STUDENT_T_PROFILE_LIKELIHOOD_LR95_V1"

ONE_SESSION_VAR_CONFIDENCES = (0.95, 0.975, 0.99)
ONE_SESSION_ES_CONFIDENCES = (0.975, 0.99)
TEN_SESSION_VAR_CONFIDENCES = (0.975, 0.99)
TEN_SESSION_ES_CONFIDENCES = (0.975,)

_SHA256_ID = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_CONFIG_ID = re.compile(r"^config-sha256-[0-9a-f]{64}$", re.ASCII)
_MODEL_ID = re.compile(r"^model-sha256-[0-9a-f]{64}$", re.ASCII)
_FITTED_MODEL_ID = re.compile(r"^fitted-model-sha256-[0-9a-f]{64}$", re.ASCII)


class ModelContractError(ValueError):
    """Stable typed validation failure at the internal model boundary."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> ModelContractError:
    return ModelContractError(FailureCode(code), field=field)


def _identifier(value: object, *, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error("MODEL_CONTRACT_IDENTIFIER_INVALID", field) from None


def _pattern_id(value: object, pattern: re.Pattern[str], *, code: str, field: str) -> str:
    if type(value) is not str or pattern.fullmatch(value) is None:
        raise _error(code, field)
    return value


def _content_id(prefix: str, payload: object) -> str:
    return f"{prefix}{sha256(canonical_json_bytes(payload)).hexdigest()}"


def _finite(value: object, *, field: str) -> float:
    if type(value) is not float or not math.isfinite(value):
        raise _error("MODEL_CONTRACT_FLOAT64_INVALID", field)
    return 0.0 if value == 0.0 else value


def _int64(value: object, *, field: str, minimum: int | None = None) -> int:
    if type(value) is not int or not -(2**63) <= value < 2**63:
        raise _error("MODEL_CONTRACT_INT64_INVALID", field)
    if minimum is not None and value < minimum:
        raise _error("MODEL_CONTRACT_INT64_INVALID", field)
    return value


def _identifier_tuple(
    value: object,
    *,
    field: str,
    allow_empty: bool = False,
    sorted_order: bool = False,
) -> tuple[str, ...]:
    if type(value) is not tuple or (not value and not allow_empty):
        raise _error("MODEL_CONTRACT_COLLECTION_INVALID", field)
    checked = tuple(_identifier(item, field=field) for item in value)
    if len(set(checked)) != len(checked) or (sorted_order and checked != tuple(sorted(checked))):
        raise _error("MODEL_CONTRACT_COLLECTION_INVALID", field)
    return checked


def _finite_tuple(value: object, *, field: str, allow_empty: bool = False) -> tuple[float, ...]:
    if type(value) is not tuple or (not value and not allow_empty):
        raise _error("MODEL_CONTRACT_COLLECTION_INVALID", field)
    return tuple(_finite(item, field=field) for item in value)


def _date_tuple(value: object, *, field: str, allow_empty: bool = False) -> tuple[date, ...]:
    if type(value) is not tuple or (not value and not allow_empty):
        raise _error("MODEL_CONTRACT_COLLECTION_INVALID", field)
    checked = tuple(_date(item, field=field) for item in value)
    if len(set(checked)) != len(checked) or checked != tuple(sorted(checked)):
        raise _error("MODEL_CONTRACT_COLLECTION_INVALID", field)
    return checked


def _int_tuple(value: object, *, field: str, allow_empty: bool = False) -> tuple[int, ...]:
    if type(value) is not tuple or (not value and not allow_empty):
        raise _error("MODEL_CONTRACT_COLLECTION_INVALID", field)
    return tuple(_int64(item, field=field) for item in value)


def _record_tuple(
    value: object,
    record_type: type[object],
    *,
    field: str,
    allow_empty: bool = False,
) -> tuple[object, ...]:
    if (
        type(value) is not tuple
        or (not value and not allow_empty)
        or any(type(item) is not record_type for item in value)
    ):
        raise _error("MODEL_CONTRACT_COLLECTION_INVALID", field)
    return cast(tuple[object, ...], value)


def _finding_code_tuple(value: object, *, field: str = "finding_codes") -> tuple[str, ...]:
    checked = _identifier_tuple(value, field=field, allow_empty=True, sorted_order=True)
    try:
        for item in checked:
            FindingCode(item)
    except ValueError:
        raise _error("MODEL_CONTRACT_FINDING_CODE_INVALID", field) from None
    return checked


class _CanonicalRecord(Protocol):
    def canonical_payload(self) -> dict[str, object]: ...


def _canonical_records(value: tuple[object, ...]) -> list[dict[str, object]]:
    return [cast(_CanonicalRecord, item).canonical_payload() for item in value]


def _date(value: object, *, field: str) -> date:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise _error("MODEL_CONTRACT_DATE_INVALID", field)
    return value


def _instant(value: object, *, field: str) -> datetime:
    try:
        return to_utc_instant(value)
    except ValueError:
        raise _error("MODEL_CONTRACT_INSTANT_INVALID", field) from None


def _identifiers(value: object, *, field: str, sorted_order: bool = False) -> tuple[str, ...]:
    if type(value) is not tuple or not value:
        raise _error("MODEL_CONTRACT_COLLECTION_INVALID", field)
    checked = tuple(_identifier(item, field=field) for item in value)
    if len(set(checked)) != len(checked) or (sorted_order and checked != tuple(sorted(checked))):
        raise _error("MODEL_CONTRACT_COLLECTION_INVALID", field)
    return checked


def _dates(value: object, *, field: str) -> tuple[date, ...]:
    if type(value) is not tuple or not value:
        raise _error("MODEL_CONTRACT_COLLECTION_INVALID", field)
    checked = tuple(_date(item, field=field) for item in value)
    if len(set(checked)) != len(checked) or checked != tuple(sorted(checked)):
        raise _error("MODEL_CONTRACT_COLLECTION_INVALID", field)
    return checked


def _finite_matrix(
    value: object,
    *,
    row_count: int,
    factor_count: int,
) -> tuple[tuple[float, ...], ...]:
    if type(value) is not tuple or len(value) != row_count:
        raise _error("MODEL_FIT_RETURN_MATRIX_INVALID", "return_matrix")
    output: list[tuple[float, ...]] = []
    for row in value:
        if type(row) is not tuple or len(row) != factor_count:
            raise _error("MODEL_FIT_RETURN_MATRIX_INVALID", "return_matrix")
        if any(type(item) is not float or not math.isfinite(item) for item in row):
            raise _error("MODEL_FIT_RETURN_MATRIX_INVALID", "return_matrix")
        output.append(cast(tuple[float, ...], row))
    return tuple(output)


class ModelFamily(StrEnum):
    DELTA_NORMAL = "DELTA_NORMAL"
    HISTORICAL_SIMULATION = "HISTORICAL_SIMULATION"
    FILTERED_HISTORICAL_SIMULATION = "FILTERED_HISTORICAL_SIMULATION"
    STUDENT_T = "STUDENT_T"


class EvaluationMethod(StrEnum):
    ANALYTICAL = "ANALYTICAL"
    NORMAL_MONTE_CARLO_VALIDATION = "NORMAL_MONTE_CARLO_VALIDATION"
    EMPIRICAL_HISTORICAL = "EMPIRICAL_HISTORICAL"
    DIRECT_HISTORICAL_10D_CONTROL = "DIRECT_HISTORICAL_10D_CONTROL"
    DETERMINISTIC_FILTERED_HISTORICAL_1D = "DETERMINISTIC_FILTERED_HISTORICAL_1D"
    DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D = (
        "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D"
    )
    ANALYTICAL_DELTA_T = "ANALYTICAL_DELTA_T"


class OutputDiscriminant(StrEnum):
    ANALYTICAL_RISK = "ANALYTICAL_RISK"
    SCENARIO = "SCENARIO"


class StreamPurpose(StrEnum):
    FIT = "FIT"
    SCENARIO = "SCENARIO"
    UNCERTAINTY = "UNCERTAINTY"


class Horizon(StrEnum):
    ONE_US_SESSION = "ONE_US_SESSION"
    TEN_US_SESSIONS = "TEN_US_SESSIONS"


class StorageProfile(StrEnum):
    FULL_DAILY_RISK = "FULL_DAILY_RISK"
    BACKTEST_EVIDENCE = "BACKTEST_EVIDENCE"


class ScenarioProfile(StrEnum):
    DEVELOPMENT = "DEVELOPMENT"
    DAILY_FINAL = "DAILY_FINAL"
    CONVERGENCE_SLOW = "CONVERGENCE_SLOW"


class FitOutcomeStatus(StrEnum):
    FIT_COMPLETED = "FIT_COMPLETED"
    FIT_COMPLETED_WITH_WARNINGS = "FIT_COMPLETED_WITH_WARNINGS"
    FIT_FAILED = "FIT_FAILED"


class EvaluationOutcomeStatus(StrEnum):
    EVALUATION_COMPLETED = "EVALUATION_COMPLETED"
    EVALUATION_COMPLETED_WITH_WARNINGS = "EVALUATION_COMPLETED_WITH_WARNINGS"
    EVALUATION_FAILED = "EVALUATION_FAILED"


class TenSessionAvailability(StrEnum):
    AVAILABLE = "AVAILABLE"
    FAILED = "FAILED"


class VolatilitySpecification(StrEnum):
    GJR_GARCH_1_1 = "GJR_GARCH_1_1"
    SYMMETRIC_GARCH_1_1 = "SYMMETRIC_GARCH_1_1"


class VolatilityObjectiveRecordKind(StrEnum):
    INITIAL = "INITIAL"
    CALLBACK = "CALLBACK"
    RETURNED = "RETURNED"


class VolatilityTerminationCode(StrEnum):
    INVALID_NUMERICAL_TRIAL = "INVALID_NUMERICAL_TRIAL"
    OPTIMIZER_EXCEPTION = "OPTIMIZER_EXCEPTION"
    SOLVER_DID_NOT_CONVERGE = "SOLVER_DID_NOT_CONVERGE"
    RETURNED_POINT_NONFINITE = "RETURNED_POINT_NONFINITE"
    PARAMETER_CONSTRAINT_FAILED = "PARAMETER_CONSTRAINT_FAILED"
    CONDITIONAL_VARIANCE_POSTCHECK_FAILED = "CONDITIONAL_VARIANCE_POSTCHECK_FAILED"
    RELATIVE_OBJECTIVE_CHANGE_FAILED = "RELATIVE_OBJECTIVE_CHANGE_FAILED"
    OBJECTIVE_RECONCILIATION_FAILED = "OBJECTIVE_RECONCILIATION_FAILED"
    ACCEPTED = "ACCEPTED"


_RETURNED_NONFINITE_FIELDS = frozenset(
    {
        "returned_alpha",
        "returned_beta",
        "returned_gamma",
        "returned_kappa",
        "returned_objective",
        "returned_omega",
    }
)


class StudentTObjectivePhase(StrEnum):
    BOUNDED_OPTIMIZER = "BOUNDED_OPTIMIZER"
    LOWER_ENDPOINT = "LOWER_ENDPOINT"
    UPPER_ENDPOINT = "UPPER_ENDPOINT"
    SELECTED_RECOMPUTATION = "SELECTED_RECOMPUTATION"


class StudentTCandidateSource(StrEnum):
    INTERIOR = "INTERIOR"
    LOWER_ENDPOINT = "LOWER_ENDPOINT"
    UPPER_ENDPOINT = "UPPER_ENDPOINT"


class StudentTProfileSide(StrEnum):
    LOWER = "LOWER"
    UPPER = "UPPER"


class StudentTProfileRootStatus(StrEnum):
    ROOT_FOUND = "ROOT_FOUND"
    BOUND_TRUNCATED = "BOUND_TRUNCATED"


class StudentTProfilePointKind(StrEnum):
    FIXED_PROFILE_NODE = "FIXED_PROFILE_NODE"
    OPTIMIZER_RESULT = "OPTIMIZER_RESULT"
    SELECTED_OPTIMUM = "SELECTED_OPTIMUM"
    LR_LOWER = "LR_LOWER"
    LR_UPPER = "LR_UPPER"


@dataclass(frozen=True, slots=True)
class EvaluationCapability:
    """One executable versioned family/method/horizon/output capability row."""

    evaluation_method: EvaluationMethod
    output_discriminant: OutputDiscriminant
    evaluation_algorithm_id: str
    stochastic: bool
    horizon: Horizon | None = None
    model_identity_schema_version: str = MODEL_IDENTITY_SCHEMA_VERSION

    def __post_init__(self) -> None:
        accepted = {
            (
                EvaluationMethod.ANALYTICAL,
                OutputDiscriminant.ANALYTICAL_RISK,
                ANALYTICAL_DELTA_NORMAL_ID,
                False,
                None,
                MODEL_IDENTITY_SCHEMA_VERSION,
            ),
            (
                EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
                OutputDiscriminant.SCENARIO,
                NORMAL_MONTE_CARLO_VALIDATION_ID,
                True,
                None,
                MODEL_IDENTITY_SCHEMA_VERSION,
            ),
            (
                EvaluationMethod.EMPIRICAL_HISTORICAL,
                OutputDiscriminant.SCENARIO,
                EMPIRICAL_HISTORICAL_ENUMERATION_ID,
                False,
                None,
                MODEL_IDENTITY_SCHEMA_VERSION,
            ),
            (
                EvaluationMethod.EMPIRICAL_HISTORICAL,
                OutputDiscriminant.SCENARIO,
                EMPIRICAL_HISTORICAL_ENUMERATION_ID,
                False,
                Horizon.ONE_US_SESSION,
                MODEL_IDENTITY_SCHEMA_VERSION_V2,
            ),
            (
                EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
                OutputDiscriminant.SCENARIO,
                DIRECT_HISTORICAL_10D_ENUMERATION_ID,
                False,
                Horizon.TEN_US_SESSIONS,
                MODEL_IDENTITY_SCHEMA_VERSION_V2,
            ),
            (
                EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
                OutputDiscriminant.SCENARIO,
                DETERMINISTIC_FILTERED_HISTORICAL_1D_ID,
                False,
                Horizon.ONE_US_SESSION,
                MODEL_IDENTITY_SCHEMA_VERSION_V2,
            ),
            (
                EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
                OutputDiscriminant.SCENARIO,
                DETERMINISTIC_FILTERED_HISTORICAL_10D_ID,
                False,
                Horizon.TEN_US_SESSIONS,
                MODEL_IDENTITY_SCHEMA_VERSION_V2,
            ),
            (
                EvaluationMethod.ANALYTICAL_DELTA_T,
                OutputDiscriminant.ANALYTICAL_RISK,
                ANALYTICAL_DELTA_T_ID,
                False,
                Horizon.ONE_US_SESSION,
                MODEL_IDENTITY_SCHEMA_VERSION_V2,
            ),
        }
        if (
            self.evaluation_method,
            self.output_discriminant,
            self.evaluation_algorithm_id,
            self.stochastic,
            self.horizon,
            self.model_identity_schema_version,
        ) not in accepted:
            raise _error("MODEL_METHOD_HORIZON_NOT_SUPPORTED", "capability")

    def identity_payload(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "evaluation_algorithm_id": self.evaluation_algorithm_id,
            "evaluation_method": self.evaluation_method.value,
            "output_discriminant": self.output_discriminant.value,
        }
        if self.model_identity_schema_version == MODEL_IDENTITY_SCHEMA_VERSION_V2:
            if self.horizon is None:  # pragma: no cover - constructor invariant
                raise _error("MODEL_METHOD_HORIZON_NOT_SUPPORTED", "horizon")
            payload["horizon"] = self.horizon.value
        return payload


_DELTA_CAPABILITIES = (
    EvaluationCapability(
        EvaluationMethod.ANALYTICAL,
        OutputDiscriminant.ANALYTICAL_RISK,
        ANALYTICAL_DELTA_NORMAL_ID,
        False,
    ),
    EvaluationCapability(
        EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
        OutputDiscriminant.SCENARIO,
        NORMAL_MONTE_CARLO_VALIDATION_ID,
        True,
    ),
)
_HISTORICAL_CAPABILITIES = (
    EvaluationCapability(
        EvaluationMethod.EMPIRICAL_HISTORICAL,
        OutputDiscriminant.SCENARIO,
        EMPIRICAL_HISTORICAL_ENUMERATION_ID,
        False,
    ),
)

_HISTORICAL_V2_CAPABILITIES = (
    EvaluationCapability(
        EvaluationMethod.EMPIRICAL_HISTORICAL,
        OutputDiscriminant.SCENARIO,
        EMPIRICAL_HISTORICAL_ENUMERATION_ID,
        False,
        Horizon.ONE_US_SESSION,
        MODEL_IDENTITY_SCHEMA_VERSION_V2,
    ),
    EvaluationCapability(
        EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
        OutputDiscriminant.SCENARIO,
        DIRECT_HISTORICAL_10D_ENUMERATION_ID,
        False,
        Horizon.TEN_US_SESSIONS,
        MODEL_IDENTITY_SCHEMA_VERSION_V2,
    ),
)
_FHS_V2_CAPABILITIES = (
    EvaluationCapability(
        EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
        OutputDiscriminant.SCENARIO,
        DETERMINISTIC_FILTERED_HISTORICAL_1D_ID,
        False,
        Horizon.ONE_US_SESSION,
        MODEL_IDENTITY_SCHEMA_VERSION_V2,
    ),
    EvaluationCapability(
        EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
        OutputDiscriminant.SCENARIO,
        DETERMINISTIC_FILTERED_HISTORICAL_10D_ID,
        False,
        Horizon.TEN_US_SESSIONS,
        MODEL_IDENTITY_SCHEMA_VERSION_V2,
    ),
)
_STUDENT_T_V2_CAPABILITIES = (
    EvaluationCapability(
        EvaluationMethod.ANALYTICAL_DELTA_T,
        OutputDiscriminant.ANALYTICAL_RISK,
        ANALYTICAL_DELTA_T_ID,
        False,
        Horizon.ONE_US_SESSION,
        MODEL_IDENTITY_SCHEMA_VERSION_V2,
    ),
)

_MODEL_REGISTRY: dict[
    tuple[ModelFamily, str],
    tuple[
        str,
        str,
        tuple[EvaluationCapability, ...],
        dict[str, object],
        str,
        str,
        str,
    ],
] = {
    (ModelFamily.DELTA_NORMAL, "1.0.0"): (
        "delta-normal",
        DELTA_NORMAL_COVARIANCE_FIT_ID,
        _DELTA_CAPABILITIES,
        {
            "configuration_schema_version": CONFIGURATION_SCHEMA_VERSION,
            "covariance_policy_id": LEDOIT_WOLF_SCALED_IDENTITY_ID,
            "matrix_health_policy_id": COVARIANCE_HEALTH_POLICY_ID,
        },
        MODEL_IDENTITY_SCHEMA_VERSION,
        CONFIGURATION_SCHEMA_VERSION,
        DIAGNOSTICS_SCHEMA_VERSION,
    ),
    (ModelFamily.HISTORICAL_SIMULATION, "1.0.0"): (
        "historical-simulation",
        HISTORICAL_WINDOW_FIT_ID,
        _HISTORICAL_CAPABILITIES,
        {
            "configuration_schema_version": CONFIGURATION_SCHEMA_VERSION,
            "historical_return_policy_id": UNCHANGED_ROW_POLICY_ID,
            "scenario_weight_policy_id": EQUAL_WEIGHT_POLICY_ID,
        },
        MODEL_IDENTITY_SCHEMA_VERSION,
        CONFIGURATION_SCHEMA_VERSION,
        DIAGNOSTICS_SCHEMA_VERSION,
    ),
    (ModelFamily.HISTORICAL_SIMULATION, "2.0.0"): (
        "historical-simulation",
        HISTORICAL_MULTI_HORIZON_WINDOW_FIT_ID,
        _HISTORICAL_V2_CAPABILITIES,
        {
            "configuration_schema_version": CONFIGURATION_SCHEMA_VERSION_V2,
            "historical_return_policy_id": UNCHANGED_ROW_POLICY_ID,
            "one_session_weight_policy_id": EQUAL_WEIGHT_POLICY_ID,
            "tail_source_policy_id": TAIL_SOURCE_POLICY_ID,
            "ten_session_block_policy_id": TEN_SESSION_BLOCK_POLICY_ID,
            "ten_session_weight_policy_id": TEN_SESSION_WEIGHT_POLICY_ID,
        },
        MODEL_IDENTITY_SCHEMA_VERSION_V2,
        CONFIGURATION_SCHEMA_VERSION_V2,
        DIAGNOSTICS_SCHEMA_VERSION_V2,
    ),
    (ModelFamily.FILTERED_HISTORICAL_SIMULATION, "2.0.0"): (
        "filtered-historical-simulation",
        FILTERED_HISTORICAL_GJR_GARCH_FIT_ID,
        _FHS_V2_CAPABILITIES,
        {
            "conditional_volatility_policy_id": CONDITIONAL_VOLATILITY_POLICY_ID,
            "configuration_schema_version": CONFIGURATION_SCHEMA_VERSION_V2,
            "diagnostics_policy_id": VOLATILITY_DIAGNOSTICS_POLICY_ID,
            "fallback_policy_id": VOLATILITY_FALLBACK_POLICY_ID,
            "initialization_policy_id": VOLATILITY_INITIALIZATION_POLICY_ID,
            "likelihood_algorithm_id": VOLATILITY_LIKELIHOOD_ID,
            "optimizer_policy_id": VOLATILITY_OPTIMIZER_POLICY_ID,
            "parameter_constraint_policy_id": VOLATILITY_CONSTRAINT_POLICY_ID,
            "presample_variance_policy_id": PRESAMPLE_VARIANCE_POLICY_ID,
            "residual_normalization_policy_id": RESIDUAL_NORMALIZATION_POLICY_ID,
            "symmetric_fallback_enabled": True,
            "tail_source_policy_id": TAIL_SOURCE_POLICY_ID,
            "ten_session_block_policy_id": TEN_SESSION_BLOCK_POLICY_ID,
            "ten_session_recursion_policy_id": TEN_SESSION_RECURSION_POLICY_ID,
            "weight_policy_id": TEN_SESSION_WEIGHT_POLICY_ID,
        },
        MODEL_IDENTITY_SCHEMA_VERSION_V2,
        CONFIGURATION_SCHEMA_VERSION_V2,
        DIAGNOSTICS_SCHEMA_VERSION_V2,
    ),
    (ModelFamily.STUDENT_T, "2.0.0"): (
        "student-t",
        COVARIANCE_MATCHED_STUDENT_T_FIT_ID,
        _STUDENT_T_V2_CAPABILITIES,
        {
            "configuration_schema_version": CONFIGURATION_SCHEMA_VERSION_V2,
            "covariance_policy_id": LEDOIT_WOLF_SCALED_IDENTITY_ID,
            "degrees_of_freedom_lower_bound": 2.05,
            "degrees_of_freedom_upper_bound": 200.0,
            "likelihood_policy_id": STUDENT_T_LIKELIHOOD_POLICY_ID,
            "matrix_health_policy_id": COVARIANCE_HEALTH_POLICY_ID,
            "optimizer_policy_id": STUDENT_T_OPTIMIZER_POLICY_ID,
            "uncertainty_policy_id": STUDENT_T_UNCERTAINTY_POLICY_ID,
        },
        MODEL_IDENTITY_SCHEMA_VERSION_V2,
        CONFIGURATION_SCHEMA_VERSION_V2,
        DIAGNOSTICS_SCHEMA_VERSION_V2,
    ),
}

_DEFAULT_SEMANTIC_VERSION = {
    ModelFamily.DELTA_NORMAL: "1.0.0",
    ModelFamily.HISTORICAL_SIMULATION: "1.0.0",
    ModelFamily.FILTERED_HISTORICAL_SIMULATION: "2.0.0",
    ModelFamily.STUDENT_T: "2.0.0",
}


@dataclass(frozen=True, slots=True, init=False)
class ModelDescriptor:
    """One exact configured version-aware model identity and capability registry."""

    model_definition_id: str
    model_configuration_id: str
    model_id: str
    model_family: ModelFamily
    registered_model_slug: str
    model_semantic_version: str
    fit_algorithm_id: str
    supported_evaluation_capabilities: tuple[EvaluationCapability, ...]
    code_source_id: str
    configuration_schema_version: str
    diagnostics_schema_version: str
    model_identity_schema_version: str
    _configuration: CanonicalObject

    def __init__(
        self,
        *,
        model_family: object,
        code_source_id: object,
        model_semantic_version: object = None,
        symmetric_fallback_enabled: object = None,
    ) -> None:
        if type(model_family) is not ModelFamily:
            raise _error("MODEL_FAMILY_INVALID", "model_family")
        if model_semantic_version is None:
            semantic_version = _DEFAULT_SEMANTIC_VERSION[model_family]
        elif type(model_semantic_version) is str:
            semantic_version = model_semantic_version
        else:
            raise _error("MODEL_VERSION_INVALID", "model_semantic_version")
        registry = _MODEL_REGISTRY.get((model_family, semantic_version))
        if registry is None:
            raise _error("MODEL_VERSION_INVALID", "model_semantic_version")
        (
            slug,
            fit_algorithm_id,
            capabilities,
            base_configuration,
            identity_schema_version,
            configuration_schema_version,
            diagnostics_schema_version,
        ) = registry
        configuration = dict(base_configuration)
        if model_family is ModelFamily.FILTERED_HISTORICAL_SIMULATION:
            if symmetric_fallback_enabled is None:
                fallback_enabled = True
            elif type(symmetric_fallback_enabled) is bool:
                fallback_enabled = symmetric_fallback_enabled
            else:
                raise _error("MODEL_CONFIGURATION_INVALID", "symmetric_fallback_enabled")
            configuration["symmetric_fallback_enabled"] = fallback_enabled
        elif symmetric_fallback_enabled is not None:
            raise _error("MODEL_CONFIGURATION_INVALID", "symmetric_fallback_enabled")
        checked_code_source = _identifier(code_source_id, field="code_source_id")
        configuration_id = _content_id("config-sha256-", configuration)
        identity_payload = {
            "code_source_id": checked_code_source,
            "evaluation_capabilities": [row.identity_payload() for row in capabilities],
            "fit_algorithm_id": fit_algorithm_id,
            "model_configuration_id": configuration_id,
            "model_family": model_family.value,
            "model_identity_schema_version": identity_schema_version,
            "model_semantic_version": semantic_version,
            "registered_model_slug": slug,
        }
        object.__setattr__(self, "model_definition_id", f"ere:{slug}:{semantic_version}")
        object.__setattr__(self, "model_configuration_id", configuration_id)
        object.__setattr__(self, "model_id", _content_id("model-sha256-", identity_payload))
        object.__setattr__(self, "model_family", model_family)
        object.__setattr__(self, "registered_model_slug", slug)
        object.__setattr__(self, "model_semantic_version", semantic_version)
        object.__setattr__(self, "fit_algorithm_id", fit_algorithm_id)
        object.__setattr__(self, "supported_evaluation_capabilities", capabilities)
        object.__setattr__(self, "code_source_id", checked_code_source)
        object.__setattr__(self, "configuration_schema_version", configuration_schema_version)
        object.__setattr__(self, "diagnostics_schema_version", diagnostics_schema_version)
        object.__setattr__(self, "model_identity_schema_version", identity_schema_version)
        object.__setattr__(self, "_configuration", CanonicalObject(configuration))

    def configuration_payload(self) -> dict[str, object]:
        return cast(dict[str, object], self._configuration.canonical_payload())

    def identity_payload(self) -> dict[str, object]:
        return {
            "code_source_id": self.code_source_id,
            "evaluation_capabilities": [
                row.identity_payload() for row in self.supported_evaluation_capabilities
            ],
            "fit_algorithm_id": self.fit_algorithm_id,
            "model_configuration_id": self.model_configuration_id,
            "model_family": self.model_family.value,
            "model_identity_schema_version": self.model_identity_schema_version,
            "model_semantic_version": self.model_semantic_version,
            "registered_model_slug": self.registered_model_slug,
        }

    def canonical_payload(self) -> dict[str, object]:
        return {
            **self.identity_payload(),
            "configuration_schema_version": self.configuration_schema_version,
            "diagnostics_schema_version": self.diagnostics_schema_version,
            "model_definition_id": self.model_definition_id,
            "model_id": self.model_id,
        }


@dataclass(frozen=True, slots=True, init=False)
class ModelFitRequest:
    """Exact immutable fit boundary over an already validated return snapshot."""

    child_calculation_id: str
    code_source_id: str
    numerical_execution_profile_id: str
    forecast_as_of: datetime
    forecast_session: date
    return_snapshot_id: str
    source_market_snapshot_id: str
    selected_return_dates: tuple[date, ...]
    ordered_source_schedule_indices: tuple[int, ...] | None
    ordered_risk_factor_ids: tuple[str, ...]
    return_matrix: tuple[tuple[float, ...], ...]
    source_return_id_matrix: tuple[tuple[str, ...], ...] | None
    historical_mode: HistoricalMode
    source_hashes: tuple[str, ...]
    estimation_window_policy_id: str
    data_quality_policy_id: str
    model_configuration_id: str

    def __init__(
        self,
        *,
        child_calculation_id: object,
        code_source_id: object,
        numerical_execution_profile_id: object,
        forecast_as_of: object,
        forecast_session: object,
        return_snapshot_id: object,
        source_market_snapshot_id: object,
        selected_return_dates: object,
        ordered_source_schedule_indices: object = None,
        ordered_risk_factor_ids: object,
        return_matrix: object,
        source_return_id_matrix: object = None,
        historical_mode: object,
        source_hashes: object,
        estimation_window_policy_id: object,
        data_quality_policy_id: object,
        model_configuration_id: object,
    ) -> None:
        dates = _dates(selected_return_dates, field="selected_return_dates")
        factors = _identifiers(ordered_risk_factor_ids, field="ordered_risk_factor_ids")
        if (ordered_source_schedule_indices is None) != (source_return_id_matrix is None):
            raise _error("MODEL_FIT_SOURCE_LINEAGE_INVALID", "source_lineage")
        schedule_indices: tuple[int, ...] | None = None
        source_return_ids: tuple[tuple[str, ...], ...] | None = None
        if ordered_source_schedule_indices is not None:
            if type(ordered_source_schedule_indices) is not tuple or len(
                ordered_source_schedule_indices
            ) != len(dates):
                raise _error(
                    "MODEL_FIT_SOURCE_LINEAGE_INVALID",
                    "ordered_source_schedule_indices",
                )
            if any(
                type(item) is not int or not 0 <= item < 2**63
                for item in ordered_source_schedule_indices
            ):
                raise _error(
                    "MODEL_FIT_SOURCE_LINEAGE_INVALID",
                    "ordered_source_schedule_indices",
                )
            schedule_indices = cast(tuple[int, ...], ordered_source_schedule_indices)
            if schedule_indices != tuple(sorted(schedule_indices)) or len(
                set(schedule_indices)
            ) != len(schedule_indices):
                raise _error(
                    "MODEL_FIT_SOURCE_LINEAGE_INVALID",
                    "ordered_source_schedule_indices",
                )
            if type(source_return_id_matrix) is not tuple or len(source_return_id_matrix) != len(
                dates
            ):
                raise _error("MODEL_FIT_SOURCE_LINEAGE_INVALID", "source_return_id_matrix")
            checked_rows: list[tuple[str, ...]] = []
            for row in source_return_id_matrix:
                if type(row) is not tuple or len(row) != len(factors):
                    raise _error("MODEL_FIT_SOURCE_LINEAGE_INVALID", "source_return_id_matrix")
                checked_rows.append(
                    tuple(
                        _pattern_id(
                            item,
                            _SHA256_ID,
                            code="MODEL_FIT_SOURCE_LINEAGE_INVALID",
                            field="source_return_id_matrix",
                        )
                        for item in row
                    )
                )
            flattened_ids = tuple(item for row in checked_rows for item in row)
            if len(set(flattened_ids)) != len(flattened_ids):
                raise _error("MODEL_FIT_SOURCE_LINEAGE_INVALID", "source_return_id_matrix")
            source_return_ids = tuple(checked_rows)
            try:
                sessions = USEquitiesCalendar().sessions_in_range(
                    US_EQUITIES_CALENDAR_SUPPORT_START,
                    dates[-1],
                )
            except ValueError:
                raise _error(
                    "MODEL_FIT_SOURCE_SCHEDULE_MISMATCH",
                    "ordered_source_schedule_indices",
                ) from None
            ordinals = {row.session_date: index for index, row in enumerate(sessions)}
            expected = tuple(ordinals.get(item) for item in dates)
            if any(item is None for item in expected) or schedule_indices != expected:
                raise _error(
                    "MODEL_FIT_SOURCE_SCHEDULE_MISMATCH",
                    "ordered_source_schedule_indices",
                )
        if type(historical_mode) is not HistoricalMode:
            raise _error("MODEL_FIT_LINEAGE_INVALID", "historical_mode")
        if type(source_hashes) is not tuple or not source_hashes:
            raise _error("MODEL_FIT_LINEAGE_INVALID", "source_hashes")
        hashes = tuple(
            _pattern_id(item, _SHA256_ID, code="MODEL_FIT_LINEAGE_INVALID", field="source_hashes")
            for item in source_hashes
        )
        if len(set(hashes)) != len(hashes) or hashes != tuple(sorted(hashes)):
            raise _error("MODEL_FIT_LINEAGE_INVALID", "source_hashes")
        object.__setattr__(
            self,
            "child_calculation_id",
            _pattern_id(
                child_calculation_id,
                _SHA256_ID,
                code="MODEL_FIT_LINEAGE_INVALID",
                field="child_calculation_id",
            ),
        )
        object.__setattr__(
            self, "code_source_id", _identifier(code_source_id, field="code_source_id")
        )
        object.__setattr__(
            self,
            "numerical_execution_profile_id",
            _identifier(numerical_execution_profile_id, field="numerical_execution_profile_id"),
        )
        object.__setattr__(self, "forecast_as_of", _instant(forecast_as_of, field="forecast_as_of"))
        object.__setattr__(
            self, "forecast_session", _date(forecast_session, field="forecast_session")
        )
        object.__setattr__(
            self,
            "return_snapshot_id",
            _pattern_id(
                return_snapshot_id,
                _SHA256_ID,
                code="MODEL_FIT_LINEAGE_INVALID",
                field="return_snapshot_id",
            ),
        )
        object.__setattr__(
            self,
            "source_market_snapshot_id",
            _pattern_id(
                source_market_snapshot_id,
                _SHA256_ID,
                code="MODEL_FIT_LINEAGE_INVALID",
                field="source_market_snapshot_id",
            ),
        )
        object.__setattr__(self, "selected_return_dates", dates)
        object.__setattr__(self, "ordered_source_schedule_indices", schedule_indices)
        object.__setattr__(self, "ordered_risk_factor_ids", factors)
        object.__setattr__(
            self,
            "return_matrix",
            _finite_matrix(return_matrix, row_count=len(dates), factor_count=len(factors)),
        )
        object.__setattr__(self, "source_return_id_matrix", source_return_ids)
        object.__setattr__(self, "historical_mode", historical_mode)
        object.__setattr__(self, "source_hashes", hashes)
        object.__setattr__(
            self,
            "estimation_window_policy_id",
            _identifier(estimation_window_policy_id, field="estimation_window_policy_id"),
        )
        object.__setattr__(
            self,
            "data_quality_policy_id",
            _identifier(data_quality_policy_id, field="data_quality_policy_id"),
        )
        object.__setattr__(
            self,
            "model_configuration_id",
            _pattern_id(
                model_configuration_id,
                _CONFIG_ID,
                code="MODEL_FIT_LINEAGE_INVALID",
                field="model_configuration_id",
            ),
        )


def validate_fit_request(descriptor: ModelDescriptor, request: ModelFitRequest) -> None:
    """Require descriptor/configuration/code lineage to match before fitting."""

    if type(descriptor) is not ModelDescriptor or type(request) is not ModelFitRequest:
        raise _error("MODEL_FIT_REQUEST_INVALID", "request")
    if descriptor.code_source_id != request.code_source_id:
        raise _error("MODEL_FIT_LINEAGE_MISMATCH", "code_source_id")
    if descriptor.model_configuration_id != request.model_configuration_id:
        raise _error("MODEL_FIT_LINEAGE_MISMATCH", "model_configuration_id")
    if descriptor.model_identity_schema_version == MODEL_IDENTITY_SCHEMA_VERSION_V2 and (
        request.ordered_source_schedule_indices is None or request.source_return_id_matrix is None
    ):
        raise _error("MODEL_FIT_SOURCE_LINEAGE_INVALID", "source_lineage")
    if any(item > request.forecast_session for item in request.selected_return_dates):
        raise _error("MODEL_FIT_SOURCE_LOOKAHEAD_DETECTED", "selected_return_dates")
    try:
        forecast_close = USEquitiesCalendar().session(request.forecast_session).close_at
    except ValueError:
        raise _error("MODEL_FIT_SOURCE_LOOKAHEAD_DETECTED", "forecast_session") from None
    if request.forecast_as_of < forecast_close:
        raise _error("MODEL_FIT_SOURCE_LOOKAHEAD_DETECTED", "forecast_as_of")


@dataclass(frozen=True, slots=True, init=False)
class DeltaNormalCovarianceState:
    """Exact Python-owned delta-normal covariance fitted-state payload."""

    covariance: tuple[tuple[float, ...], ...]
    estimator_id: str
    observation_count: int
    factor_count: int
    target_scale: float
    raw_shrinkage_numerator: float
    capped_shrinkage_numerator: float
    target_distance: float
    shrinkage_intensity: float
    matrix_health_policy_id: str
    original_relative_symmetry_residual: float
    symmetrized: bool
    minimum_eigenvalue: float
    maximum_eigenvalue: float
    condition_number: float
    cholesky_status: CholeskyStatus

    def __init__(self, estimate: object) -> None:
        if type(estimate) is not LedoitWolfCovarianceEstimate:
            raise _error("MODEL_FITTED_STATE_INVALID", "covariance_estimate")
        if (
            estimate.estimation.estimator_id != LEDOIT_WOLF_SCALED_IDENTITY_ID
            or estimate.health.policy_id != COVARIANCE_HEALTH_POLICY_ID
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "algorithm_ids")
        object.__setattr__(self, "covariance", estimate.covariance)
        object.__setattr__(self, "estimator_id", estimate.estimation.estimator_id)
        object.__setattr__(self, "observation_count", estimate.estimation.observation_count)
        object.__setattr__(self, "factor_count", estimate.estimation.factor_count)
        object.__setattr__(self, "target_scale", estimate.estimation.target_scale)
        object.__setattr__(
            self, "raw_shrinkage_numerator", estimate.estimation.raw_shrinkage_numerator
        )
        object.__setattr__(
            self,
            "capped_shrinkage_numerator",
            estimate.estimation.capped_shrinkage_numerator,
        )
        object.__setattr__(self, "target_distance", estimate.estimation.target_distance)
        object.__setattr__(self, "shrinkage_intensity", estimate.estimation.shrinkage_intensity)
        object.__setattr__(self, "matrix_health_policy_id", estimate.health.policy_id)
        object.__setattr__(
            self,
            "original_relative_symmetry_residual",
            estimate.health.original_relative_symmetry_residual,
        )
        object.__setattr__(self, "symmetrized", estimate.health.symmetrized)
        object.__setattr__(self, "minimum_eigenvalue", estimate.health.minimum_eigenvalue)
        object.__setattr__(self, "maximum_eigenvalue", estimate.health.maximum_eigenvalue)
        object.__setattr__(self, "condition_number", estimate.health.condition_number)
        object.__setattr__(self, "cholesky_status", estimate.health.cholesky_status)

    def canonical_payload(self) -> dict[str, object]:
        return {
            "capped_shrinkage_numerator": self.capped_shrinkage_numerator,
            "cholesky_status": self.cholesky_status.value,
            "condition_number": self.condition_number,
            "covariance": [list(row) for row in self.covariance],
            "estimator_id": self.estimator_id,
            "factor_count": self.factor_count,
            "matrix_health_policy_id": self.matrix_health_policy_id,
            "maximum_eigenvalue": self.maximum_eigenvalue,
            "minimum_eigenvalue": self.minimum_eigenvalue,
            "observation_count": self.observation_count,
            "original_relative_symmetry_residual": self.original_relative_symmetry_residual,
            "raw_shrinkage_numerator": self.raw_shrinkage_numerator,
            "shrinkage_intensity": self.shrinkage_intensity,
            "symmetrized": self.symmetrized,
            "target_distance": self.target_distance,
            "target_scale": self.target_scale,
        }


@dataclass(frozen=True, slots=True, init=False)
class HistoricalWindowState:
    """Unchanged historical-window identity without a second return-data copy."""

    unchanged_row_policy_id: str
    equal_weight_policy_id: str
    ordered_selected_end_session_dates: tuple[date, ...]
    observed_scenario_count: int
    return_snapshot_id: str

    def __init__(self, *, selected_end_sessions: object, return_snapshot_id: object) -> None:
        dates = _dates(selected_end_sessions, field="selected_end_sessions")
        object.__setattr__(self, "unchanged_row_policy_id", UNCHANGED_ROW_POLICY_ID)
        object.__setattr__(self, "equal_weight_policy_id", EQUAL_WEIGHT_POLICY_ID)
        object.__setattr__(self, "ordered_selected_end_session_dates", dates)
        object.__setattr__(self, "observed_scenario_count", len(dates))
        object.__setattr__(
            self,
            "return_snapshot_id",
            _pattern_id(
                return_snapshot_id,
                _SHA256_ID,
                code="MODEL_FITTED_STATE_INVALID",
                field="return_snapshot_id",
            ),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "equal_weight_policy_id": self.equal_weight_policy_id,
            "observed_scenario_count": self.observed_scenario_count,
            "ordered_selected_end_session_dates": list(self.ordered_selected_end_session_dates),
            "return_snapshot_id": self.return_snapshot_id,
            "unchanged_row_policy_id": self.unchanged_row_policy_id,
        }


@dataclass(frozen=True, slots=True)
class ConditionalVariancePoint:
    source_session: date
    source_schedule_index: int
    source_return_id: str
    return_value: float
    conditional_variance: float

    def __post_init__(self) -> None:
        _date(self.source_session, field="source_session")
        _int64(self.source_schedule_index, field="source_schedule_index", minimum=0)
        _pattern_id(
            self.source_return_id,
            _SHA256_ID,
            code="MODEL_COMPONENT_IDENTITY_INVALID",
            field="source_return_id",
        )
        object.__setattr__(self, "return_value", _finite(self.return_value, field="return_value"))
        variance = _finite(self.conditional_variance, field="conditional_variance")
        if variance <= 0.0:
            raise _error("MODEL_COMPONENT_VALUE_INVALID", "conditional_variance")
        object.__setattr__(self, "conditional_variance", variance)

    def canonical_payload(self) -> dict[str, object]:
        return {
            "conditional_variance": self.conditional_variance,
            "return_value": self.return_value,
            "source_return_id": self.source_return_id,
            "source_schedule_index": self.source_schedule_index,
            "source_session": self.source_session,
        }


@dataclass(frozen=True, slots=True)
class ConditionalVarianceSeries:
    model_id: str
    conditional_volatility_policy_id: str
    presample_variance_policy_id: str
    return_snapshot_id: str
    risk_factor_id: str
    selected_specification: VolatilitySpecification
    omega: float
    alpha: float
    gamma: float
    beta: float
    presample_variance: float
    ordered_points: tuple[ConditionalVariancePoint, ...]
    one_step_forecast_variance: float

    def __post_init__(self) -> None:
        _pattern_id(self.model_id, _MODEL_ID, code="MODEL_ID_INVALID", field="model_id")
        if self.conditional_volatility_policy_id != CONDITIONAL_VOLATILITY_POLICY_ID:
            raise _error("MODEL_COMPONENT_POLICY_INVALID", "conditional_volatility_policy_id")
        if self.presample_variance_policy_id != PRESAMPLE_VARIANCE_POLICY_ID:
            raise _error("MODEL_COMPONENT_POLICY_INVALID", "presample_variance_policy_id")
        _pattern_id(
            self.return_snapshot_id,
            _SHA256_ID,
            code="MODEL_COMPONENT_IDENTITY_INVALID",
            field="return_snapshot_id",
        )
        _identifier(self.risk_factor_id, field="risk_factor_id")
        if type(self.selected_specification) is not VolatilitySpecification:
            raise _error("MODEL_COMPONENT_VALUE_INVALID", "selected_specification")
        for field in ("omega", "alpha", "gamma", "beta"):
            object.__setattr__(self, field, _finite(getattr(self, field), field=field))
        if (
            self.selected_specification is VolatilitySpecification.SYMMETRIC_GARCH_1_1
            and self.gamma != 0.0
        ):
            raise _error("MODEL_COMPONENT_VALUE_INVALID", "gamma")
        presample = _finite(self.presample_variance, field="presample_variance")
        forecast = _finite(self.one_step_forecast_variance, field="one_step_forecast_variance")
        if presample <= 0.0 or forecast <= 0.0:
            raise _error("MODEL_COMPONENT_VALUE_INVALID", "variance")
        object.__setattr__(self, "presample_variance", presample)
        object.__setattr__(self, "one_step_forecast_variance", forecast)
        points = cast(
            tuple[ConditionalVariancePoint, ...],
            _record_tuple(self.ordered_points, ConditionalVariancePoint, field="ordered_points"),
        )
        order = tuple((row.source_session, row.source_schedule_index) for row in points)
        if order != tuple(sorted(order)) or len(set(order)) != len(order):
            raise _error("MODEL_COMPONENT_ORDER_INVALID", "ordered_points")

    def identity_payload(self) -> dict[str, object]:
        return {
            "alpha": self.alpha,
            "beta": self.beta,
            "conditional_variance_series_identity_schema_version": "1.0",
            "conditional_volatility_policy_id": self.conditional_volatility_policy_id,
            "gamma": self.gamma,
            "model_id": self.model_id,
            "omega": self.omega,
            "one_step_forecast_variance": self.one_step_forecast_variance,
            "ordered_points": _canonical_records(cast(tuple[object, ...], self.ordered_points)),
            "presample_variance": self.presample_variance,
            "presample_variance_policy_id": self.presample_variance_policy_id,
            "return_snapshot_id": self.return_snapshot_id,
            "risk_factor_id": self.risk_factor_id,
            "selected_specification": self.selected_specification.value,
        }

    def canonical_payload(self) -> dict[str, object]:
        return self.identity_payload()

    @property
    def conditional_variance_series_id(self) -> str:
        return _content_id("sha256-", self.identity_payload())


@dataclass(frozen=True, slots=True)
class RawResidualPoint:
    source_session: date
    source_schedule_index: int
    source_return_id: str
    raw_standardized_residual: float

    def __post_init__(self) -> None:
        _date(self.source_session, field="source_session")
        _int64(self.source_schedule_index, field="source_schedule_index", minimum=0)
        _pattern_id(
            self.source_return_id,
            _SHA256_ID,
            code="MODEL_COMPONENT_IDENTITY_INVALID",
            field="source_return_id",
        )
        object.__setattr__(
            self,
            "raw_standardized_residual",
            _finite(self.raw_standardized_residual, field="raw_standardized_residual"),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "raw_standardized_residual": self.raw_standardized_residual,
            "source_return_id": self.source_return_id,
            "source_schedule_index": self.source_schedule_index,
            "source_session": self.source_session,
        }


@dataclass(frozen=True, slots=True)
class RawResidualSeries:
    model_id: str
    conditional_variance_series_id: str
    return_snapshot_id: str
    risk_factor_id: str
    ordered_points: tuple[RawResidualPoint, ...]

    def __post_init__(self) -> None:
        _pattern_id(self.model_id, _MODEL_ID, code="MODEL_ID_INVALID", field="model_id")
        for field in ("conditional_variance_series_id", "return_snapshot_id"):
            _pattern_id(
                getattr(self, field),
                _SHA256_ID,
                code="MODEL_COMPONENT_IDENTITY_INVALID",
                field=field,
            )
        _identifier(self.risk_factor_id, field="risk_factor_id")
        points = cast(
            tuple[RawResidualPoint, ...],
            _record_tuple(self.ordered_points, RawResidualPoint, field="ordered_points"),
        )
        order = tuple((row.source_session, row.source_schedule_index) for row in points)
        if order != tuple(sorted(order)) or len(set(order)) != len(order):
            raise _error("MODEL_COMPONENT_ORDER_INVALID", "ordered_points")

    def identity_payload(self) -> dict[str, object]:
        return {
            "conditional_variance_series_id": self.conditional_variance_series_id,
            "model_id": self.model_id,
            "ordered_points": _canonical_records(cast(tuple[object, ...], self.ordered_points)),
            "raw_residual_series_identity_schema_version": "1.0",
            "return_snapshot_id": self.return_snapshot_id,
            "risk_factor_id": self.risk_factor_id,
        }

    def canonical_payload(self) -> dict[str, object]:
        return self.identity_payload()

    @property
    def raw_residual_series_id(self) -> str:
        return _content_id("sha256-", self.identity_payload())


@dataclass(frozen=True, slots=True)
class NormalizedResidualPoint:
    source_session: date
    source_schedule_index: int
    normalized_residual: float

    def __post_init__(self) -> None:
        _date(self.source_session, field="source_session")
        _int64(self.source_schedule_index, field="source_schedule_index", minimum=0)
        object.__setattr__(
            self,
            "normalized_residual",
            _finite(self.normalized_residual, field="normalized_residual"),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "normalized_residual": self.normalized_residual,
            "source_schedule_index": self.source_schedule_index,
            "source_session": self.source_session,
        }


@dataclass(frozen=True, slots=True)
class NormalizedResidualSeries:
    model_id: str
    residual_normalization_policy_id: str
    raw_residual_series_id: str
    return_snapshot_id: str
    risk_factor_id: str
    normalization_mean: float
    normalization_sample_sd: float
    ordered_points: tuple[NormalizedResidualPoint, ...]

    def __post_init__(self) -> None:
        _pattern_id(self.model_id, _MODEL_ID, code="MODEL_ID_INVALID", field="model_id")
        if self.residual_normalization_policy_id != RESIDUAL_NORMALIZATION_POLICY_ID:
            raise _error("MODEL_COMPONENT_POLICY_INVALID", "residual_normalization_policy_id")
        for field in ("raw_residual_series_id", "return_snapshot_id"):
            _pattern_id(
                getattr(self, field),
                _SHA256_ID,
                code="MODEL_COMPONENT_IDENTITY_INVALID",
                field=field,
            )
        _identifier(self.risk_factor_id, field="risk_factor_id")
        object.__setattr__(
            self,
            "normalization_mean",
            _finite(self.normalization_mean, field="normalization_mean"),
        )
        scale = _finite(self.normalization_sample_sd, field="normalization_sample_sd")
        if scale <= 0.0:
            raise _error("MODEL_COMPONENT_VALUE_INVALID", "normalization_sample_sd")
        object.__setattr__(self, "normalization_sample_sd", scale)
        points = cast(
            tuple[NormalizedResidualPoint, ...],
            _record_tuple(
                self.ordered_points,
                NormalizedResidualPoint,
                field="ordered_points",
            ),
        )
        order = tuple((row.source_session, row.source_schedule_index) for row in points)
        if order != tuple(sorted(order)) or len(set(order)) != len(order):
            raise _error("MODEL_COMPONENT_ORDER_INVALID", "ordered_points")

    def identity_payload(self) -> dict[str, object]:
        return {
            "model_id": self.model_id,
            "normalization_mean": self.normalization_mean,
            "normalization_sample_sd": self.normalization_sample_sd,
            "normalized_residual_series_identity_schema_version": "1.0",
            "ordered_points": _canonical_records(cast(tuple[object, ...], self.ordered_points)),
            "raw_residual_series_id": self.raw_residual_series_id,
            "residual_normalization_policy_id": self.residual_normalization_policy_id,
            "return_snapshot_id": self.return_snapshot_id,
            "risk_factor_id": self.risk_factor_id,
        }

    def canonical_payload(self) -> dict[str, object]:
        return self.identity_payload()

    @property
    def normalized_residual_series_id(self) -> str:
        return _content_id("sha256-", self.identity_payload())


@dataclass(frozen=True, slots=True)
class RawResidualMatrixRow:
    source_session: date
    source_schedule_index: int
    ordered_raw_standardized_residuals: tuple[float, ...]

    def __post_init__(self) -> None:
        _date(self.source_session, field="source_session")
        _int64(self.source_schedule_index, field="source_schedule_index", minimum=0)
        object.__setattr__(
            self,
            "ordered_raw_standardized_residuals",
            _finite_tuple(
                self.ordered_raw_standardized_residuals,
                field="ordered_raw_standardized_residuals",
            ),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "ordered_raw_standardized_residuals": list(self.ordered_raw_standardized_residuals),
            "source_schedule_index": self.source_schedule_index,
            "source_session": self.source_session,
        }


@dataclass(frozen=True, slots=True)
class RawResidualMatrix:
    model_id: str
    return_snapshot_id: str
    ordered_risk_factor_ids: tuple[str, ...]
    ordered_raw_residual_series_ids: tuple[str, ...]
    ordered_rows: tuple[RawResidualMatrixRow, ...]

    def __post_init__(self) -> None:
        _pattern_id(self.model_id, _MODEL_ID, code="MODEL_ID_INVALID", field="model_id")
        _pattern_id(
            self.return_snapshot_id,
            _SHA256_ID,
            code="MODEL_COMPONENT_IDENTITY_INVALID",
            field="return_snapshot_id",
        )
        factors = _identifier_tuple(self.ordered_risk_factor_ids, field="ordered_risk_factor_ids")
        series = _identifier_tuple(
            self.ordered_raw_residual_series_ids,
            field="ordered_raw_residual_series_ids",
        )
        if len(series) != len(factors) or any(
            _SHA256_ID.fullmatch(item) is None for item in series
        ):
            raise _error("MODEL_COMPONENT_DIMENSION_INVALID", "ordered_raw_residual_series_ids")
        rows = cast(
            tuple[RawResidualMatrixRow, ...],
            _record_tuple(self.ordered_rows, RawResidualMatrixRow, field="ordered_rows"),
        )
        if any(len(row.ordered_raw_standardized_residuals) != len(factors) for row in rows):
            raise _error("MODEL_COMPONENT_DIMENSION_INVALID", "ordered_rows")
        order = tuple((row.source_session, row.source_schedule_index) for row in rows)
        if order != tuple(sorted(order)) or len(set(order)) != len(order):
            raise _error("MODEL_COMPONENT_ORDER_INVALID", "ordered_rows")

    def identity_payload(self) -> dict[str, object]:
        return {
            "model_id": self.model_id,
            "ordered_raw_residual_series_ids": list(self.ordered_raw_residual_series_ids),
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "ordered_rows": _canonical_records(cast(tuple[object, ...], self.ordered_rows)),
            "raw_residual_matrix_identity_schema_version": "1.0",
            "return_snapshot_id": self.return_snapshot_id,
        }

    def canonical_payload(self) -> dict[str, object]:
        return self.identity_payload()

    @property
    def raw_residual_matrix_id(self) -> str:
        return _content_id("sha256-", self.identity_payload())


@dataclass(frozen=True, slots=True)
class NormalizedResidualRow:
    model_id: str
    return_snapshot_id: str
    residual_normalization_policy_id: str
    source_session: date
    source_schedule_index: int
    ordered_risk_factor_ids: tuple[str, ...]
    ordered_normalized_residuals: tuple[float, ...]

    def __post_init__(self) -> None:
        _pattern_id(self.model_id, _MODEL_ID, code="MODEL_ID_INVALID", field="model_id")
        _pattern_id(
            self.return_snapshot_id,
            _SHA256_ID,
            code="MODEL_COMPONENT_IDENTITY_INVALID",
            field="return_snapshot_id",
        )
        if self.residual_normalization_policy_id != RESIDUAL_NORMALIZATION_POLICY_ID:
            raise _error("MODEL_COMPONENT_POLICY_INVALID", "residual_normalization_policy_id")
        _date(self.source_session, field="source_session")
        _int64(self.source_schedule_index, field="source_schedule_index", minimum=0)
        factors = _identifier_tuple(self.ordered_risk_factor_ids, field="ordered_risk_factor_ids")
        values = _finite_tuple(
            self.ordered_normalized_residuals,
            field="ordered_normalized_residuals",
        )
        object.__setattr__(self, "ordered_normalized_residuals", values)
        if len(factors) != len(values):
            raise _error("MODEL_COMPONENT_DIMENSION_INVALID", "ordered_normalized_residuals")

    def identity_payload(self) -> dict[str, object]:
        return {
            "model_id": self.model_id,
            "normalized_residual_row_identity_schema_version": "1.0",
            "ordered_normalized_residuals": list(self.ordered_normalized_residuals),
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "residual_normalization_policy_id": self.residual_normalization_policy_id,
            "return_snapshot_id": self.return_snapshot_id,
            "source_schedule_index": self.source_schedule_index,
            "source_session": self.source_session,
        }

    def canonical_payload(self) -> dict[str, object]:
        return self.identity_payload()

    @property
    def normalized_residual_row_id(self) -> str:
        return _content_id("sha256-", self.identity_payload())


@dataclass(frozen=True, slots=True)
class NormalizedResidualMatrixRow:
    source_session: date
    source_schedule_index: int
    source_row_id: str
    ordered_normalized_residuals: tuple[float, ...]

    def __post_init__(self) -> None:
        _date(self.source_session, field="source_session")
        _int64(self.source_schedule_index, field="source_schedule_index", minimum=0)
        _pattern_id(
            self.source_row_id,
            _SHA256_ID,
            code="MODEL_COMPONENT_IDENTITY_INVALID",
            field="source_row_id",
        )
        object.__setattr__(
            self,
            "ordered_normalized_residuals",
            _finite_tuple(
                self.ordered_normalized_residuals,
                field="ordered_normalized_residuals",
            ),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "ordered_normalized_residuals": list(self.ordered_normalized_residuals),
            "source_row_id": self.source_row_id,
            "source_schedule_index": self.source_schedule_index,
            "source_session": self.source_session,
        }


@dataclass(frozen=True, slots=True)
class NormalizedResidualMatrix:
    model_id: str
    return_snapshot_id: str
    residual_normalization_policy_id: str
    raw_residual_matrix_id: str
    ordered_risk_factor_ids: tuple[str, ...]
    ordered_normalized_residual_series_ids: tuple[str, ...]
    ordered_rows: tuple[NormalizedResidualMatrixRow, ...]

    def __post_init__(self) -> None:
        _pattern_id(self.model_id, _MODEL_ID, code="MODEL_ID_INVALID", field="model_id")
        for field in ("return_snapshot_id", "raw_residual_matrix_id"):
            _pattern_id(
                getattr(self, field),
                _SHA256_ID,
                code="MODEL_COMPONENT_IDENTITY_INVALID",
                field=field,
            )
        if self.residual_normalization_policy_id != RESIDUAL_NORMALIZATION_POLICY_ID:
            raise _error("MODEL_COMPONENT_POLICY_INVALID", "residual_normalization_policy_id")
        factors = _identifier_tuple(self.ordered_risk_factor_ids, field="ordered_risk_factor_ids")
        series = _identifier_tuple(
            self.ordered_normalized_residual_series_ids,
            field="ordered_normalized_residual_series_ids",
        )
        if len(series) != len(factors) or any(
            _SHA256_ID.fullmatch(item) is None for item in series
        ):
            raise _error(
                "MODEL_COMPONENT_DIMENSION_INVALID",
                "ordered_normalized_residual_series_ids",
            )
        rows = cast(
            tuple[NormalizedResidualMatrixRow, ...],
            _record_tuple(
                self.ordered_rows,
                NormalizedResidualMatrixRow,
                field="ordered_rows",
            ),
        )
        if any(len(row.ordered_normalized_residuals) != len(factors) for row in rows):
            raise _error("MODEL_COMPONENT_DIMENSION_INVALID", "ordered_rows")
        order = tuple((row.source_session, row.source_schedule_index) for row in rows)
        if order != tuple(sorted(order)) or len(set(order)) != len(order):
            raise _error("MODEL_COMPONENT_ORDER_INVALID", "ordered_rows")

    def identity_payload(self) -> dict[str, object]:
        return {
            "model_id": self.model_id,
            "normalized_residual_matrix_identity_schema_version": "1.0",
            "ordered_normalized_residual_series_ids": list(
                self.ordered_normalized_residual_series_ids
            ),
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "ordered_rows": _canonical_records(cast(tuple[object, ...], self.ordered_rows)),
            "raw_residual_matrix_id": self.raw_residual_matrix_id,
            "residual_normalization_policy_id": self.residual_normalization_policy_id,
            "return_snapshot_id": self.return_snapshot_id,
        }

    def canonical_payload(self) -> dict[str, object]:
        return self.identity_payload()

    @property
    def normalized_residual_matrix_id(self) -> str:
        return _content_id("sha256-", self.identity_payload())


@dataclass(frozen=True, slots=True)
class ObservedReturnRow:
    return_snapshot_id: str
    source_session: date
    source_schedule_index: int
    ordered_risk_factor_ids: tuple[str, ...]
    ordered_source_return_ids: tuple[str, ...]
    ordered_log_returns: tuple[float, ...]

    def __post_init__(self) -> None:
        _pattern_id(
            self.return_snapshot_id,
            _SHA256_ID,
            code="MODEL_COMPONENT_IDENTITY_INVALID",
            field="return_snapshot_id",
        )
        _date(self.source_session, field="source_session")
        _int64(self.source_schedule_index, field="source_schedule_index", minimum=0)
        factors = _identifier_tuple(self.ordered_risk_factor_ids, field="ordered_risk_factor_ids")
        return_ids = _identifier_tuple(
            self.ordered_source_return_ids,
            field="ordered_source_return_ids",
        )
        values = _finite_tuple(self.ordered_log_returns, field="ordered_log_returns")
        object.__setattr__(self, "ordered_log_returns", values)
        if (
            len(return_ids) != len(factors)
            or len(values) != len(factors)
            or any(_SHA256_ID.fullmatch(item) is None for item in return_ids)
        ):
            raise _error("MODEL_COMPONENT_DIMENSION_INVALID", "observed_return_row")

    def identity_payload(self) -> dict[str, object]:
        return {
            "observed_return_row_identity_schema_version": "1.0",
            "ordered_log_returns": list(self.ordered_log_returns),
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "ordered_source_return_ids": list(self.ordered_source_return_ids),
            "return_snapshot_id": self.return_snapshot_id,
            "source_schedule_index": self.source_schedule_index,
            "source_session": self.source_session,
        }

    def canonical_payload(self) -> dict[str, object]:
        return self.identity_payload()

    @property
    def observed_return_row_id(self) -> str:
        return _content_id("sha256-", self.identity_payload())


@dataclass(frozen=True, slots=True)
class StudentTProfilePoint:
    profile_point_index: int
    nu: float
    objective_per_observation: float
    point_kinds: tuple[StudentTProfilePointKind, ...]
    likelihood_ratio_cutoff: float
    inside_likelihood_ratio_interval: bool

    def __post_init__(self) -> None:
        _int64(self.profile_point_index, field="profile_point_index", minimum=0)
        object.__setattr__(self, "nu", _finite(self.nu, field="nu"))
        object.__setattr__(
            self,
            "objective_per_observation",
            _finite(self.objective_per_observation, field="objective_per_observation"),
        )
        if (
            type(self.point_kinds) is not tuple
            or not self.point_kinds
            or any(type(item) is not StudentTProfilePointKind for item in self.point_kinds)
            or len(set(self.point_kinds)) != len(self.point_kinds)
            or self.point_kinds
            != tuple(
                sorted(
                    self.point_kinds, key=lambda item: list(StudentTProfilePointKind).index(item)
                )
            )
        ):
            raise _error("MODEL_COMPONENT_VALUE_INVALID", "point_kinds")
        object.__setattr__(
            self,
            "likelihood_ratio_cutoff",
            _finite(self.likelihood_ratio_cutoff, field="likelihood_ratio_cutoff"),
        )
        if type(self.inside_likelihood_ratio_interval) is not bool:
            raise _error("MODEL_COMPONENT_VALUE_INVALID", "inside_likelihood_ratio_interval")
        if not 2.05 <= self.nu <= 200.0:
            raise _error("MODEL_COMPONENT_VALUE_INVALID", "nu")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "inside_likelihood_ratio_interval": self.inside_likelihood_ratio_interval,
            "likelihood_ratio_cutoff": self.likelihood_ratio_cutoff,
            "nu": self.nu,
            "objective_per_observation": self.objective_per_observation,
            "point_kinds": [item.value for item in self.point_kinds],
            "profile_point_index": self.profile_point_index,
        }


@dataclass(frozen=True, slots=True)
class StudentTObjectiveProfile:
    model_id: str
    likelihood_policy_id: str
    optimizer_policy_id: str
    uncertainty_policy_id: str
    return_snapshot_id: str
    ordered_risk_factor_ids: tuple[str, ...]
    covariance_estimate: LedoitWolfCovarianceEstimate
    degrees_of_freedom_lower_bound: float
    degrees_of_freedom_upper_bound: float
    selected_degrees_of_freedom: float
    ordered_profile_points: tuple[StudentTProfilePoint, ...]

    def __post_init__(self) -> None:
        _pattern_id(self.model_id, _MODEL_ID, code="MODEL_ID_INVALID", field="model_id")
        expected = {
            "likelihood_policy_id": STUDENT_T_LIKELIHOOD_POLICY_ID,
            "optimizer_policy_id": STUDENT_T_OPTIMIZER_POLICY_ID,
            "uncertainty_policy_id": STUDENT_T_UNCERTAINTY_POLICY_ID,
        }
        for field, value in expected.items():
            if getattr(self, field) != value:
                raise _error("MODEL_COMPONENT_POLICY_INVALID", field)
        _pattern_id(
            self.return_snapshot_id,
            _SHA256_ID,
            code="MODEL_COMPONENT_IDENTITY_INVALID",
            field="return_snapshot_id",
        )
        factors = _identifier_tuple(self.ordered_risk_factor_ids, field="ordered_risk_factor_ids")
        if type(self.covariance_estimate) is not LedoitWolfCovarianceEstimate:
            raise _error("MODEL_COMPONENT_VALUE_INVALID", "covariance_estimate")
        if (
            self.covariance_estimate.estimation.factor_count != len(factors)
            or self.covariance_estimate.health.cholesky_status is not CholeskyStatus.SUCCEEDED
        ):
            raise _error("MODEL_COMPONENT_DIMENSION_INVALID", "covariance_estimate")
        lower = _finite(self.degrees_of_freedom_lower_bound, field="degrees_of_freedom_lower_bound")
        upper = _finite(self.degrees_of_freedom_upper_bound, field="degrees_of_freedom_upper_bound")
        selected = _finite(self.selected_degrees_of_freedom, field="selected_degrees_of_freedom")
        if lower != 2.05 or upper != 200.0 or not lower <= selected <= upper:
            raise _error("MODEL_COMPONENT_VALUE_INVALID", "degrees_of_freedom_bounds")
        points = cast(
            tuple[StudentTProfilePoint, ...],
            _record_tuple(
                self.ordered_profile_points,
                StudentTProfilePoint,
                field="ordered_profile_points",
            ),
        )
        if (
            tuple(row.profile_point_index for row in points) != tuple(range(len(points)))
            or tuple(row.nu for row in points) != tuple(sorted(row.nu for row in points))
            or len({row.nu for row in points}) != len(points)
        ):
            raise _error("MODEL_COMPONENT_ORDER_INVALID", "ordered_profile_points")
        fixed_nodes = (
            2.05,
            *(
                2.0 + math.exp(math.log(0.05) + (index / 64.0) * (math.log(198.0) - math.log(0.05)))
                for index in range(1, 64)
            ),
            200.0,
        )
        by_nu = {row.nu: row for row in points}
        if any(
            node not in by_nu
            or StudentTProfilePointKind.FIXED_PROFILE_NODE not in by_nu[node].point_kinds
            for node in fixed_nodes
        ):
            raise _error("MODEL_COMPONENT_VALUE_INVALID", "fixed_profile_nodes")
        special_counts = {
            kind: sum(kind in row.point_kinds for row in points)
            for kind in (
                StudentTProfilePointKind.OPTIMIZER_RESULT,
                StudentTProfilePointKind.SELECTED_OPTIMUM,
                StudentTProfilePointKind.LR_LOWER,
                StudentTProfilePointKind.LR_UPPER,
            )
        }
        selected_point = by_nu.get(selected)
        optimizer_point = next(
            (row for row in points if StudentTProfilePointKind.OPTIMIZER_RESULT in row.point_kinds),
            None,
        )
        lower_point = next(
            (row for row in points if StudentTProfilePointKind.LR_LOWER in row.point_kinds),
            None,
        )
        upper_point = next(
            (row for row in points if StudentTProfilePointKind.LR_UPPER in row.point_kinds),
            None,
        )
        if (
            selected_point is None
            or StudentTProfilePointKind.SELECTED_OPTIMUM not in selected_point.point_kinds
            or any(count != 1 for count in special_counts.values())
            or optimizer_point is None
            or not lower < optimizer_point.nu < upper
            or lower_point is None
            or lower_point.nu > selected
            or upper_point is None
            or upper_point.nu < selected
        ):
            raise _error("MODEL_COMPONENT_VALUE_INVALID", "profile_special_points")
        expected_nus = set(fixed_nodes)
        expected_nus.update((optimizer_point.nu, selected, lower_point.nu, upper_point.nu))
        cutoff = selected_point.objective_per_observation + 3.841458820694124 / (
            2.0 * self.covariance_estimate.estimation.observation_count
        )
        if (
            any(
                row.likelihood_ratio_cutoff != cutoff
                or row.inside_likelihood_ratio_interval
                != (row.objective_per_observation <= row.likelihood_ratio_cutoff)
                for row in points
            )
            or set(by_nu) != expected_nus
        ):
            raise _error("MODEL_COMPONENT_VALUE_INVALID", "ordered_profile_points")

    def identity_payload(self) -> dict[str, object]:
        return {
            "covariance_estimate": self.covariance_estimate.canonical_payload(),
            "degrees_of_freedom_lower_bound": self.degrees_of_freedom_lower_bound,
            "degrees_of_freedom_upper_bound": self.degrees_of_freedom_upper_bound,
            "likelihood_policy_id": self.likelihood_policy_id,
            "model_id": self.model_id,
            "optimizer_policy_id": self.optimizer_policy_id,
            "ordered_profile_points": _canonical_records(
                cast(tuple[object, ...], self.ordered_profile_points)
            ),
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "return_snapshot_id": self.return_snapshot_id,
            "selected_degrees_of_freedom": self.selected_degrees_of_freedom,
            "student_t_objective_profile_identity_schema_version": "1.0",
            "uncertainty_policy_id": self.uncertainty_policy_id,
        }

    def canonical_payload(self) -> dict[str, object]:
        return self.identity_payload()

    @property
    def objective_profile_id(self) -> str:
        return _content_id("sha256-", self.identity_payload())


def _validate_ten_session_state(
    *,
    availability: object,
    reason_code: object,
    source_start_session: object,
    source_end_session: object,
    source_session_ids: object,
    observed_block_count: object,
) -> None:
    if type(availability) is not TenSessionAvailability:
        raise _error("MODEL_TEN_SESSION_STATE_INVALID", "ten_session_availability")
    sessions = _date_tuple(
        source_session_ids,
        field="ten_session_source_session_ids",
        allow_empty=True,
    )
    count = _int64(
        observed_block_count,
        field="ten_session_observed_block_count",
        minimum=0,
    )
    if availability is TenSessionAvailability.AVAILABLE:
        valid = (
            reason_code is None
            and type(source_start_session) is date
            and not isinstance(source_start_session, datetime)
            and type(source_end_session) is date
            and not isinstance(source_end_session, datetime)
            and len(sessions) == 1250
            and count == 1241
            and source_start_session == sessions[0]
            and source_end_session == sessions[-1]
        )
    else:
        valid = (
            reason_code
            in {
                "TEN_SESSION_HISTORY_REQUIRES_1250_ROWS",
                "TEN_SESSION_HISTORY_NOT_CONSECUTIVE",
            }
            and source_start_session is None
            and source_end_session is None
            and not sessions
            and count == 0
        )
    if not valid:
        raise _error("MODEL_TEN_SESSION_STATE_INVALID", "ten_session_state")


@dataclass(frozen=True, slots=True)
class HistoricalMultiHorizonState:
    historical_return_policy_id: str
    one_session_weight_policy_id: str
    ten_session_block_policy_id: str
    ten_session_weight_policy_id: str
    tail_source_policy_id: str
    return_snapshot_id: str
    ordered_selected_end_session_dates: tuple[date, ...]
    observed_one_session_scenario_count: int
    ten_session_availability: TenSessionAvailability
    ten_session_reason_code: str | None
    ten_session_source_start_session: date | None
    ten_session_source_end_session: date | None
    ten_session_source_session_ids: tuple[date, ...]
    ten_session_observed_block_count: int

    def __post_init__(self) -> None:
        expected = {
            "historical_return_policy_id": UNCHANGED_ROW_POLICY_ID,
            "one_session_weight_policy_id": EQUAL_WEIGHT_POLICY_ID,
            "ten_session_block_policy_id": TEN_SESSION_BLOCK_POLICY_ID,
            "ten_session_weight_policy_id": TEN_SESSION_WEIGHT_POLICY_ID,
            "tail_source_policy_id": TAIL_SOURCE_POLICY_ID,
        }
        for field, value in expected.items():
            if getattr(self, field) != value:
                raise _error("MODEL_FITTED_STATE_INVALID", field)
        _pattern_id(
            self.return_snapshot_id,
            _SHA256_ID,
            code="MODEL_FITTED_STATE_INVALID",
            field="return_snapshot_id",
        )
        dates = _date_tuple(
            self.ordered_selected_end_session_dates,
            field="ordered_selected_end_session_dates",
        )
        observed_count = _int64(
            self.observed_one_session_scenario_count,
            field="observed_one_session_scenario_count",
            minimum=1,
        )
        if observed_count != len(dates):
            raise _error("MODEL_FITTED_STATE_MISMATCH", "observed_one_session_scenario_count")
        _validate_ten_session_state(
            availability=self.ten_session_availability,
            reason_code=self.ten_session_reason_code,
            source_start_session=self.ten_session_source_start_session,
            source_end_session=self.ten_session_source_end_session,
            source_session_ids=self.ten_session_source_session_ids,
            observed_block_count=self.ten_session_observed_block_count,
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "historical_return_policy_id": self.historical_return_policy_id,
            "observed_one_session_scenario_count": self.observed_one_session_scenario_count,
            "one_session_weight_policy_id": self.one_session_weight_policy_id,
            "ordered_selected_end_session_dates": list(self.ordered_selected_end_session_dates),
            "return_snapshot_id": self.return_snapshot_id,
            "tail_source_policy_id": self.tail_source_policy_id,
            "ten_session_availability": self.ten_session_availability.value,
            "ten_session_block_policy_id": self.ten_session_block_policy_id,
            "ten_session_observed_block_count": self.ten_session_observed_block_count,
            "ten_session_reason_code": self.ten_session_reason_code,
            "ten_session_source_end_session": self.ten_session_source_end_session,
            "ten_session_source_session_ids": list(self.ten_session_source_session_ids),
            "ten_session_source_start_session": self.ten_session_source_start_session,
            "ten_session_weight_policy_id": self.ten_session_weight_policy_id,
        }


@dataclass(frozen=True, slots=True)
class VolatilityObjectiveRecord:
    record_index: int
    record_kind: VolatilityObjectiveRecordKind
    objective_per_observation: float

    def __post_init__(self) -> None:
        _int64(self.record_index, field="record_index", minimum=0)
        if type(self.record_kind) is not VolatilityObjectiveRecordKind:
            raise _error("MODEL_FITTED_STATE_INVALID", "record_kind")
        object.__setattr__(
            self,
            "objective_per_observation",
            _finite(self.objective_per_observation, field="objective_per_observation"),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "objective_per_observation": self.objective_per_observation,
            "record_index": self.record_index,
            "record_kind": self.record_kind.value,
        }


@dataclass(frozen=True, slots=True)
class VolatilityOptimizerAttempt:
    attempt_index: int
    specification: VolatilitySpecification
    start_number: int
    initial_kappa: float
    initial_omega: float
    initial_alpha: float
    initial_gamma: float
    initial_beta: float
    initial_objective: float | None
    solver_success: bool
    solver_status_code: int | None
    iteration_count: int
    function_evaluation_count: int
    jacobian_evaluation_count: int
    ordered_objective_records: tuple[VolatilityObjectiveRecord, ...]
    invalid_trial_evaluation_index: int | None
    returned_kappa: float | None
    returned_omega: float | None
    returned_alpha: float | None
    returned_gamma: float | None
    returned_beta: float | None
    returned_objective: float | None
    returned_nonfinite_fields: tuple[str, ...]
    relative_objective_change: float | None
    constraint_margin: float | None
    minimum_conditional_variance: float | None
    one_step_forecast_variance: float | None
    objective_reconciliation_residual: float | None
    termination_code: VolatilityTerminationCode
    selected: bool

    def __post_init__(self) -> None:
        _int64(self.attempt_index, field="attempt_index", minimum=0)
        if type(self.specification) is not VolatilitySpecification:
            raise _error("MODEL_FITTED_STATE_INVALID", "specification")
        if not 1 <= _int64(self.start_number, field="start_number") <= 4:
            raise _error("MODEL_FITTED_STATE_INVALID", "start_number")
        for field in (
            "initial_kappa",
            "initial_omega",
            "initial_alpha",
            "initial_gamma",
            "initial_beta",
        ):
            object.__setattr__(self, field, _finite(getattr(self, field), field=field))
        if self.initial_objective is not None:
            object.__setattr__(
                self,
                "initial_objective",
                _finite(self.initial_objective, field="initial_objective"),
            )
        if self.specification is VolatilitySpecification.SYMMETRIC_GARCH_1_1 and (
            self.initial_gamma != 0.0
            or (self.returned_gamma is not None and self.returned_gamma != 0.0)
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "gamma")
        if type(self.solver_success) is not bool or type(self.selected) is not bool:
            raise _error("MODEL_FITTED_STATE_INVALID", "boolean")
        if self.solver_status_code is not None:
            status = _int64(self.solver_status_code, field="solver_status_code")
            if status not in {-1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9}:
                raise _error("MODEL_FITTED_STATE_INVALID", "solver_status_code")
        for field in ("iteration_count", "function_evaluation_count", "jacobian_evaluation_count"):
            _int64(getattr(self, field), field=field, minimum=0)
        records = cast(
            tuple[VolatilityObjectiveRecord, ...],
            _record_tuple(
                self.ordered_objective_records,
                VolatilityObjectiveRecord,
                field="ordered_objective_records",
                allow_empty=True,
            ),
        )
        returned_record_count = sum(
            row.record_kind is VolatilityObjectiveRecordKind.RETURNED for row in records
        )
        finite_initial = self.initial_objective is not None
        if finite_initial:
            valid_record_order = (
                bool(records)
                and records[0].record_kind is VolatilityObjectiveRecordKind.INITIAL
                and records[0].objective_per_observation == self.initial_objective
                and sum(row.record_kind is VolatilityObjectiveRecordKind.INITIAL for row in records)
                == 1
                and returned_record_count <= 1
                and (
                    returned_record_count == 0
                    or records[-1].record_kind is VolatilityObjectiveRecordKind.RETURNED
                )
                and all(
                    row.record_kind is VolatilityObjectiveRecordKind.CALLBACK
                    for row in records[1 : len(records) - returned_record_count]
                )
            )
        else:
            valid_record_order = not records
        if (
            tuple(row.record_index for row in records) != tuple(range(len(records)))
            or not valid_record_order
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "ordered_objective_records")
        if self.invalid_trial_evaluation_index is not None:
            _int64(
                self.invalid_trial_evaluation_index,
                field="invalid_trial_evaluation_index",
                minimum=0,
            )
        if type(self.termination_code) is not VolatilityTerminationCode:
            raise _error("MODEL_FITTED_STATE_INVALID", "termination_code")
        invalid_trial = self.invalid_trial_evaluation_index is not None
        if invalid_trial != (
            self.termination_code is VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "invalid_trial_evaluation_index")
        if finite_initial:
            if self.invalid_trial_evaluation_index == 0:
                raise _error("MODEL_FITTED_STATE_INVALID", "invalid_trial_evaluation_index")
        elif (
            self.invalid_trial_evaluation_index != 0
            or self.termination_code is not VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "initial_objective")
        returned_fields = (
            "returned_kappa",
            "returned_omega",
            "returned_alpha",
            "returned_gamma",
            "returned_beta",
            "returned_objective",
        )
        if (
            type(self.returned_nonfinite_fields) is not tuple
            or any(type(field) is not str for field in self.returned_nonfinite_fields)
            or len(set(self.returned_nonfinite_fields)) != len(self.returned_nonfinite_fields)
            or self.returned_nonfinite_fields != tuple(sorted(self.returned_nonfinite_fields))
            or any(
                field not in _RETURNED_NONFINITE_FIELDS for field in self.returned_nonfinite_fields
            )
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "returned_nonfinite_fields")
        returned_nonfinite = frozenset(self.returned_nonfinite_fields)
        for field in returned_fields + (
            "relative_objective_change",
            "constraint_margin",
            "minimum_conditional_variance",
            "one_step_forecast_variance",
            "objective_reconciliation_residual",
        ):
            value = getattr(self, field)
            if value is not None:
                object.__setattr__(self, field, _finite(value, field=field))
        if any(
            getattr(self, field) is not None and field in returned_nonfinite
            for field in returned_fields
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "returned_nonfinite_fields")

        result_exists = self.solver_status_code is not None
        returned_parameter_fields = returned_fields[:-1]
        if not result_exists:
            if (
                self.solver_success
                or any(getattr(self, field) is not None for field in returned_fields)
                or returned_nonfinite
            ):
                raise _error("MODEL_FITTED_STATE_INVALID", "returned_point")
        else:
            for field in returned_parameter_fields:
                if (getattr(self, field) is None) == (field not in returned_nonfinite):
                    raise _error("MODEL_FITTED_STATE_INVALID", "returned_point")
            if (
                self.returned_objective is None
                and "returned_objective" not in returned_nonfinite
                and not returned_nonfinite.intersection(returned_parameter_fields)
                and not invalid_trial
            ):
                raise _error("MODEL_FITTED_STATE_INVALID", "returned_objective")

        if self.initial_objective is None and result_exists:
            raise _error("MODEL_FITTED_STATE_INVALID", "initial_objective")

        if self.returned_objective is not None:
            if records[-1].record_kind is not VolatilityObjectiveRecordKind.RETURNED:
                raise _error("MODEL_FITTED_STATE_INVALID", "ordered_objective_records")
            if records[-1].objective_per_observation != self.returned_objective:
                raise _error("MODEL_FITTED_STATE_INVALID", "returned_objective")
        elif returned_record_count:
            raise _error("MODEL_FITTED_STATE_INVALID", "ordered_objective_records")

        if invalid_trial:
            expected_early_termination = VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL
        elif not result_exists:
            expected_early_termination = VolatilityTerminationCode.OPTIMIZER_EXCEPTION
        elif not self.solver_success:
            expected_early_termination = VolatilityTerminationCode.SOLVER_DID_NOT_CONVERGE
        elif returned_nonfinite:
            expected_early_termination = VolatilityTerminationCode.RETURNED_POINT_NONFINITE
        else:
            expected_early_termination = None
        if (
            expected_early_termination is not None
            and self.termination_code is not expected_early_termination
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "termination_code")
        if expected_early_termination is None and self.termination_code in {
            VolatilityTerminationCode.INVALID_NUMERICAL_TRIAL,
            VolatilityTerminationCode.OPTIMIZER_EXCEPTION,
            VolatilityTerminationCode.SOLVER_DID_NOT_CONVERGE,
            VolatilityTerminationCode.RETURNED_POINT_NONFINITE,
        }:
            raise _error("MODEL_FITTED_STATE_INVALID", "termination_code")
        postcheck_fields = (
            "constraint_margin",
            "minimum_conditional_variance",
            "one_step_forecast_variance",
            "relative_objective_change",
            "objective_reconciliation_residual",
        )
        required_postcheck_fields = {
            VolatilityTerminationCode.PARAMETER_CONSTRAINT_FAILED: postcheck_fields[:1],
            VolatilityTerminationCode.CONDITIONAL_VARIANCE_POSTCHECK_FAILED: (postcheck_fields[:3]),
            VolatilityTerminationCode.RELATIVE_OBJECTIVE_CHANGE_FAILED: (postcheck_fields[:4]),
            VolatilityTerminationCode.OBJECTIVE_RECONCILIATION_FAILED: postcheck_fields,
            VolatilityTerminationCode.ACCEPTED: postcheck_fields,
        }.get(self.termination_code, ())
        if any(
            (getattr(self, field) is not None) != (field in required_postcheck_fields)
            for field in postcheck_fields
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "postcheck_fields")
        if self.selected and self.termination_code is not VolatilityTerminationCode.ACCEPTED:
            raise _error("MODEL_FITTED_STATE_INVALID", "selected")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "attempt_index": self.attempt_index,
            "constraint_margin": self.constraint_margin,
            "function_evaluation_count": self.function_evaluation_count,
            "initial_alpha": self.initial_alpha,
            "initial_beta": self.initial_beta,
            "initial_gamma": self.initial_gamma,
            "initial_kappa": self.initial_kappa,
            "initial_objective": self.initial_objective,
            "initial_omega": self.initial_omega,
            "invalid_trial_evaluation_index": self.invalid_trial_evaluation_index,
            "iteration_count": self.iteration_count,
            "jacobian_evaluation_count": self.jacobian_evaluation_count,
            "minimum_conditional_variance": self.minimum_conditional_variance,
            "objective_reconciliation_residual": self.objective_reconciliation_residual,
            "one_step_forecast_variance": self.one_step_forecast_variance,
            "ordered_objective_records": _canonical_records(
                cast(tuple[object, ...], self.ordered_objective_records)
            ),
            "relative_objective_change": self.relative_objective_change,
            "returned_alpha": self.returned_alpha,
            "returned_beta": self.returned_beta,
            "returned_gamma": self.returned_gamma,
            "returned_kappa": self.returned_kappa,
            "returned_objective": self.returned_objective,
            "returned_nonfinite_fields": list(self.returned_nonfinite_fields),
            "returned_omega": self.returned_omega,
            "selected": self.selected,
            "solver_status_code": self.solver_status_code,
            "solver_success": self.solver_success,
            "specification": self.specification.value,
            "start_number": self.start_number,
            "termination_code": self.termination_code.value,
        }


@dataclass(frozen=True, slots=True)
class VolatilityResidualDiagnostics:
    diagnostics_policy_id: str
    residual_observation_count: int
    residual_mean: float
    residual_sample_variance: float
    residual_skewness: float
    residual_excess_kurtosis: float
    residual_minimum: float
    residual_maximum: float
    residual_autocorrelation_lag_10: float
    residual_autocorrelation_lag_20: float
    squared_residual_autocorrelation_lag_10: float
    squared_residual_autocorrelation_lag_20: float
    residual_ljung_box_q_10: float
    residual_ljung_box_p_10: float
    residual_ljung_box_q_20: float
    residual_ljung_box_p_20: float
    squared_residual_ljung_box_q_10: float
    squared_residual_ljung_box_p_10: float
    squared_residual_ljung_box_q_20: float
    squared_residual_ljung_box_p_20: float
    arch_lm_statistic_10: float
    arch_lm_p_10: float
    arch_lm_statistic_20: float
    arch_lm_p_20: float
    nonnegativity_boundary_distance: float
    persistence: float
    finding_codes: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.diagnostics_policy_id != VOLATILITY_DIAGNOSTICS_POLICY_ID:
            raise _error("MODEL_FITTED_STATE_INVALID", "diagnostics_policy_id")
        _int64(self.residual_observation_count, field="residual_observation_count", minimum=1)
        for field in (
            "residual_mean",
            "residual_sample_variance",
            "residual_skewness",
            "residual_excess_kurtosis",
            "residual_minimum",
            "residual_maximum",
            "residual_autocorrelation_lag_10",
            "residual_autocorrelation_lag_20",
            "squared_residual_autocorrelation_lag_10",
            "squared_residual_autocorrelation_lag_20",
            "residual_ljung_box_q_10",
            "residual_ljung_box_p_10",
            "residual_ljung_box_q_20",
            "residual_ljung_box_p_20",
            "squared_residual_ljung_box_q_10",
            "squared_residual_ljung_box_p_10",
            "squared_residual_ljung_box_q_20",
            "squared_residual_ljung_box_p_20",
            "arch_lm_statistic_10",
            "arch_lm_p_10",
            "arch_lm_statistic_20",
            "arch_lm_p_20",
            "nonnegativity_boundary_distance",
            "persistence",
        ):
            object.__setattr__(self, field, _finite(getattr(self, field), field=field))
        for field in (
            "residual_ljung_box_p_10",
            "residual_ljung_box_p_20",
            "squared_residual_ljung_box_p_10",
            "squared_residual_ljung_box_p_20",
            "arch_lm_p_10",
            "arch_lm_p_20",
        ):
            if not 0.0 <= getattr(self, field) <= 1.0:
                raise _error("MODEL_FITTED_STATE_INVALID", field)
        object.__setattr__(self, "finding_codes", _finding_code_tuple(self.finding_codes))

    def canonical_payload(self) -> dict[str, object]:
        return {
            "arch_lm_p_10": self.arch_lm_p_10,
            "arch_lm_p_20": self.arch_lm_p_20,
            "arch_lm_statistic_10": self.arch_lm_statistic_10,
            "arch_lm_statistic_20": self.arch_lm_statistic_20,
            "diagnostics_policy_id": self.diagnostics_policy_id,
            "finding_codes": list(self.finding_codes),
            "nonnegativity_boundary_distance": self.nonnegativity_boundary_distance,
            "persistence": self.persistence,
            "residual_autocorrelation_lag_10": self.residual_autocorrelation_lag_10,
            "residual_autocorrelation_lag_20": self.residual_autocorrelation_lag_20,
            "residual_excess_kurtosis": self.residual_excess_kurtosis,
            "residual_ljung_box_p_10": self.residual_ljung_box_p_10,
            "residual_ljung_box_p_20": self.residual_ljung_box_p_20,
            "residual_ljung_box_q_10": self.residual_ljung_box_q_10,
            "residual_ljung_box_q_20": self.residual_ljung_box_q_20,
            "residual_maximum": self.residual_maximum,
            "residual_mean": self.residual_mean,
            "residual_minimum": self.residual_minimum,
            "residual_observation_count": self.residual_observation_count,
            "residual_sample_variance": self.residual_sample_variance,
            "residual_skewness": self.residual_skewness,
            "squared_residual_autocorrelation_lag_10": (
                self.squared_residual_autocorrelation_lag_10
            ),
            "squared_residual_autocorrelation_lag_20": (
                self.squared_residual_autocorrelation_lag_20
            ),
            "squared_residual_ljung_box_p_10": self.squared_residual_ljung_box_p_10,
            "squared_residual_ljung_box_p_20": self.squared_residual_ljung_box_p_20,
            "squared_residual_ljung_box_q_10": self.squared_residual_ljung_box_q_10,
            "squared_residual_ljung_box_q_20": self.squared_residual_ljung_box_q_20,
        }


@dataclass(frozen=True, slots=True)
class VolatilityFactorFitState:
    risk_factor_id: str
    selected_specification: VolatilitySpecification
    conditional_volatility_policy_id: str
    fit_algorithm_id: str
    likelihood_algorithm_id: str
    optimizer_policy_id: str
    diagnostics_policy_id: str
    fallback_policy_id: str
    symmetric_fallback_enabled: bool
    fallback_used: bool
    primary_failure_codes: tuple[VolatilityTerminationCode, ...]
    initialization_policy_id: str
    parameter_constraint_policy_id: str
    presample_variance_policy_id: str
    presample_variance: float
    initialization_floor: float
    omega: float
    alpha: float
    gamma: float
    beta: float
    persistence: float
    ordered_optimizer_attempts: tuple[VolatilityOptimizerAttempt, ...]
    selected_attempt_index: int
    selected_start_number: int
    objective_per_observation: float
    conditional_variance_series_id: str
    raw_residual_series_id: str
    normalized_residual_series_id: str
    one_step_forecast_variance: float
    residual_diagnostics: VolatilityResidualDiagnostics
    finding_codes: tuple[str, ...]

    def __post_init__(self) -> None:
        _identifier(self.risk_factor_id, field="risk_factor_id")
        if type(self.selected_specification) is not VolatilitySpecification:
            raise _error("MODEL_FITTED_STATE_INVALID", "selected_specification")
        expected = {
            "conditional_volatility_policy_id": CONDITIONAL_VOLATILITY_POLICY_ID,
            "fit_algorithm_id": FILTERED_HISTORICAL_GJR_GARCH_FIT_ID,
            "likelihood_algorithm_id": VOLATILITY_LIKELIHOOD_ID,
            "optimizer_policy_id": VOLATILITY_OPTIMIZER_POLICY_ID,
            "diagnostics_policy_id": VOLATILITY_DIAGNOSTICS_POLICY_ID,
            "fallback_policy_id": VOLATILITY_FALLBACK_POLICY_ID,
            "initialization_policy_id": VOLATILITY_INITIALIZATION_POLICY_ID,
            "parameter_constraint_policy_id": VOLATILITY_CONSTRAINT_POLICY_ID,
            "presample_variance_policy_id": PRESAMPLE_VARIANCE_POLICY_ID,
        }
        for field, value in expected.items():
            if getattr(self, field) != value:
                raise _error("MODEL_FITTED_STATE_INVALID", field)
        if (
            type(self.symmetric_fallback_enabled) is not bool
            or type(self.fallback_used) is not bool
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "fallback")
        if type(self.primary_failure_codes) is not tuple or any(
            type(item) is not VolatilityTerminationCode for item in self.primary_failure_codes
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "primary_failure_codes")
        for field in (
            "presample_variance",
            "initialization_floor",
            "omega",
            "alpha",
            "gamma",
            "beta",
            "persistence",
            "objective_per_observation",
            "one_step_forecast_variance",
        ):
            object.__setattr__(self, field, _finite(getattr(self, field), field=field))
        if self.presample_variance <= 0.0 or self.one_step_forecast_variance <= 0.0:
            raise _error("MODEL_FITTED_STATE_INVALID", "variance")
        if self.selected_specification is VolatilitySpecification.SYMMETRIC_GARCH_1_1 and (
            self.gamma != 0.0 or not self.fallback_used
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "symmetric_fallback")
        attempts = cast(
            tuple[VolatilityOptimizerAttempt, ...],
            _record_tuple(
                self.ordered_optimizer_attempts,
                VolatilityOptimizerAttempt,
                field="ordered_optimizer_attempts",
            ),
        )
        expected_attempt_count = 8 if self.fallback_used else 4
        selected = [row for row in attempts if row.selected]
        selected_attempt_index = _int64(
            self.selected_attempt_index,
            field="selected_attempt_index",
            minimum=0,
        )
        selected_start_number = _int64(
            self.selected_start_number,
            field="selected_start_number",
            minimum=1,
        )
        if (
            len(attempts) != expected_attempt_count
            or tuple(row.attempt_index for row in attempts) != tuple(range(len(attempts)))
            or tuple(row.start_number for row in attempts[:4]) != (1, 2, 3, 4)
            or any(
                row.specification is not VolatilitySpecification.GJR_GARCH_1_1
                for row in attempts[:4]
            )
            or len(selected) != 1
            or selected_attempt_index >= len(attempts)
            or attempts[selected_attempt_index] is not selected[0]
            or selected_start_number != selected[0].start_number
            or selected[0].specification is not self.selected_specification
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "ordered_optimizer_attempts")
        if self.fallback_used:
            if (
                self.primary_failure_codes != tuple(row.termination_code for row in attempts[:4])
                or not self.symmetric_fallback_enabled
                or tuple(row.start_number for row in attempts[4:]) != (1, 2, 3, 4)
                or any(
                    row.specification is not VolatilitySpecification.SYMMETRIC_GARCH_1_1
                    for row in attempts[4:]
                )
            ):
                raise _error("MODEL_FITTED_STATE_INVALID", "primary_failure_codes")
        elif self.primary_failure_codes:
            raise _error("MODEL_FITTED_STATE_INVALID", "primary_failure_codes")
        for field in (
            "conditional_variance_series_id",
            "raw_residual_series_id",
            "normalized_residual_series_id",
        ):
            _pattern_id(
                getattr(self, field),
                _SHA256_ID,
                code="MODEL_FITTED_STATE_INVALID",
                field=field,
            )
        if type(self.residual_diagnostics) is not VolatilityResidualDiagnostics:
            raise _error("MODEL_FITTED_STATE_INVALID", "residual_diagnostics")
        object.__setattr__(self, "finding_codes", _finding_code_tuple(self.finding_codes))

    def canonical_payload(self) -> dict[str, object]:
        return {
            "alpha": self.alpha,
            "beta": self.beta,
            "conditional_variance_series_id": self.conditional_variance_series_id,
            "conditional_volatility_policy_id": self.conditional_volatility_policy_id,
            "diagnostics_policy_id": self.diagnostics_policy_id,
            "fallback_policy_id": self.fallback_policy_id,
            "fallback_used": self.fallback_used,
            "finding_codes": list(self.finding_codes),
            "fit_algorithm_id": self.fit_algorithm_id,
            "gamma": self.gamma,
            "initialization_floor": self.initialization_floor,
            "initialization_policy_id": self.initialization_policy_id,
            "likelihood_algorithm_id": self.likelihood_algorithm_id,
            "normalized_residual_series_id": self.normalized_residual_series_id,
            "objective_per_observation": self.objective_per_observation,
            "omega": self.omega,
            "one_step_forecast_variance": self.one_step_forecast_variance,
            "optimizer_policy_id": self.optimizer_policy_id,
            "ordered_optimizer_attempts": _canonical_records(
                cast(tuple[object, ...], self.ordered_optimizer_attempts)
            ),
            "parameter_constraint_policy_id": self.parameter_constraint_policy_id,
            "persistence": self.persistence,
            "presample_variance": self.presample_variance,
            "presample_variance_policy_id": self.presample_variance_policy_id,
            "primary_failure_codes": [item.value for item in self.primary_failure_codes],
            "raw_residual_series_id": self.raw_residual_series_id,
            "residual_diagnostics": self.residual_diagnostics.canonical_payload(),
            "risk_factor_id": self.risk_factor_id,
            "selected_attempt_index": self.selected_attempt_index,
            "selected_specification": self.selected_specification.value,
            "selected_start_number": self.selected_start_number,
            "symmetric_fallback_enabled": self.symmetric_fallback_enabled,
        }


@dataclass(frozen=True, slots=True)
class AlignedResidualColumnState:
    risk_factor_id: str
    raw_residual_series_id: str
    normalized_residual_series_id: str
    normalization_mean: float
    normalization_sample_sd: float
    post_normalization_mean: float
    post_normalization_sample_variance: float
    mean_reconciliation_residual: float
    variance_reconciliation_residual: float

    def __post_init__(self) -> None:
        _identifier(self.risk_factor_id, field="risk_factor_id")
        for field in ("raw_residual_series_id", "normalized_residual_series_id"):
            _pattern_id(
                getattr(self, field),
                _SHA256_ID,
                code="MODEL_FITTED_STATE_INVALID",
                field=field,
            )
        for field in (
            "normalization_mean",
            "normalization_sample_sd",
            "post_normalization_mean",
            "post_normalization_sample_variance",
            "mean_reconciliation_residual",
            "variance_reconciliation_residual",
        ):
            object.__setattr__(self, field, _finite(getattr(self, field), field=field))
        if self.normalization_sample_sd <= 0.0:
            raise _error("MODEL_FITTED_STATE_INVALID", "normalization_sample_sd")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "mean_reconciliation_residual": self.mean_reconciliation_residual,
            "normalization_mean": self.normalization_mean,
            "normalization_sample_sd": self.normalization_sample_sd,
            "normalized_residual_series_id": self.normalized_residual_series_id,
            "post_normalization_mean": self.post_normalization_mean,
            "post_normalization_sample_variance": self.post_normalization_sample_variance,
            "raw_residual_series_id": self.raw_residual_series_id,
            "risk_factor_id": self.risk_factor_id,
            "variance_reconciliation_residual": self.variance_reconciliation_residual,
        }


@dataclass(frozen=True, slots=True)
class AlignedResidualState:
    residual_normalization_policy_id: str
    return_snapshot_id: str
    ordered_risk_factor_ids: tuple[str, ...]
    pre_filter_observation_count: int
    post_filter_observation_count: int
    ordered_source_sessions: tuple[date, ...]
    ordered_source_schedule_indices: tuple[int, ...]
    ordered_exclusions: tuple[()]
    ordered_column_states: tuple[AlignedResidualColumnState, ...]
    raw_residual_matrix_id: str
    normalized_residual_matrix_id: str

    def __post_init__(self) -> None:
        if self.residual_normalization_policy_id != RESIDUAL_NORMALIZATION_POLICY_ID:
            raise _error("MODEL_FITTED_STATE_INVALID", "residual_normalization_policy_id")
        _pattern_id(
            self.return_snapshot_id,
            _SHA256_ID,
            code="MODEL_FITTED_STATE_INVALID",
            field="return_snapshot_id",
        )
        factors = _identifier_tuple(self.ordered_risk_factor_ids, field="ordered_risk_factor_ids")
        pre = _int64(
            self.pre_filter_observation_count, field="pre_filter_observation_count", minimum=1
        )
        post = _int64(
            self.post_filter_observation_count,
            field="post_filter_observation_count",
            minimum=1,
        )
        sessions = _date_tuple(self.ordered_source_sessions, field="ordered_source_sessions")
        indices = _int_tuple(
            self.ordered_source_schedule_indices,
            field="ordered_source_schedule_indices",
        )
        if type(self.ordered_exclusions) is not tuple or self.ordered_exclusions:
            raise _error("MODEL_FITTED_STATE_INVALID", "ordered_exclusions")
        columns = cast(
            tuple[AlignedResidualColumnState, ...],
            _record_tuple(
                self.ordered_column_states,
                AlignedResidualColumnState,
                field="ordered_column_states",
            ),
        )
        if (
            pre != post
            or pre != len(sessions)
            or len(indices) != len(sessions)
            or tuple(row.risk_factor_id for row in columns) != factors
        ):
            raise _error("MODEL_FITTED_STATE_MISMATCH", "aligned_residual_state")
        if indices != tuple(sorted(indices)) or len(set(indices)) != len(indices):
            raise _error("MODEL_FITTED_STATE_INVALID", "ordered_source_schedule_indices")
        for field in ("raw_residual_matrix_id", "normalized_residual_matrix_id"):
            _pattern_id(
                getattr(self, field),
                _SHA256_ID,
                code="MODEL_FITTED_STATE_INVALID",
                field=field,
            )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "normalized_residual_matrix_id": self.normalized_residual_matrix_id,
            "ordered_column_states": _canonical_records(
                cast(tuple[object, ...], self.ordered_column_states)
            ),
            "ordered_exclusions": [],
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "ordered_source_schedule_indices": list(self.ordered_source_schedule_indices),
            "ordered_source_sessions": list(self.ordered_source_sessions),
            "post_filter_observation_count": self.post_filter_observation_count,
            "pre_filter_observation_count": self.pre_filter_observation_count,
            "raw_residual_matrix_id": self.raw_residual_matrix_id,
            "residual_normalization_policy_id": self.residual_normalization_policy_id,
            "return_snapshot_id": self.return_snapshot_id,
        }


@dataclass(frozen=True, slots=True)
class _FilteredHistoricalConstructionEvidence:
    """Internal-only component bundle used to prove transitive FHS lineage."""

    conditional_variance_series: tuple[ConditionalVarianceSeries, ...]
    raw_residual_series: tuple[RawResidualSeries, ...]
    normalized_residual_series: tuple[NormalizedResidualSeries, ...]
    raw_residual_matrix: RawResidualMatrix
    normalized_residual_rows: tuple[NormalizedResidualRow, ...]
    normalized_residual_matrix: NormalizedResidualMatrix

    def __post_init__(self) -> None:
        _record_tuple(
            self.conditional_variance_series,
            ConditionalVarianceSeries,
            field="conditional_variance_series",
        )
        _record_tuple(
            self.raw_residual_series,
            RawResidualSeries,
            field="raw_residual_series",
        )
        _record_tuple(
            self.normalized_residual_series,
            NormalizedResidualSeries,
            field="normalized_residual_series",
        )
        if type(self.raw_residual_matrix) is not RawResidualMatrix:
            raise _error("MODEL_FITTED_STATE_INVALID", "raw_residual_matrix")
        _record_tuple(
            self.normalized_residual_rows,
            NormalizedResidualRow,
            field="normalized_residual_rows",
        )
        if type(self.normalized_residual_matrix) is not NormalizedResidualMatrix:
            raise _error("MODEL_FITTED_STATE_INVALID", "normalized_residual_matrix")


@dataclass(frozen=True, slots=True)
class FilteredHistoricalState:
    conditional_volatility_policy_id: str
    diagnostics_policy_id: str
    fallback_policy_id: str
    symmetric_fallback_enabled: bool
    initialization_policy_id: str
    likelihood_algorithm_id: str
    optimizer_policy_id: str
    parameter_constraint_policy_id: str
    presample_variance_policy_id: str
    residual_normalization_policy_id: str
    tail_source_policy_id: str
    ten_session_block_policy_id: str
    ten_session_recursion_policy_id: str
    weight_policy_id: str
    return_snapshot_id: str
    ordered_factor_fit_states: tuple[VolatilityFactorFitState, ...]
    aligned_residual_state: AlignedResidualState
    ten_session_availability: TenSessionAvailability
    ten_session_reason_code: str | None
    ten_session_source_start_session: date | None
    ten_session_source_end_session: date | None
    ten_session_source_session_ids: tuple[date, ...]
    ten_session_observed_block_count: int
    _construction_evidence: _FilteredHistoricalConstructionEvidence | None = dataclass_field(
        default=None,
        repr=False,
        compare=False,
    )

    def __post_init__(self) -> None:
        expected = {
            "conditional_volatility_policy_id": CONDITIONAL_VOLATILITY_POLICY_ID,
            "diagnostics_policy_id": VOLATILITY_DIAGNOSTICS_POLICY_ID,
            "fallback_policy_id": VOLATILITY_FALLBACK_POLICY_ID,
            "initialization_policy_id": VOLATILITY_INITIALIZATION_POLICY_ID,
            "likelihood_algorithm_id": VOLATILITY_LIKELIHOOD_ID,
            "optimizer_policy_id": VOLATILITY_OPTIMIZER_POLICY_ID,
            "parameter_constraint_policy_id": VOLATILITY_CONSTRAINT_POLICY_ID,
            "presample_variance_policy_id": PRESAMPLE_VARIANCE_POLICY_ID,
            "residual_normalization_policy_id": RESIDUAL_NORMALIZATION_POLICY_ID,
            "tail_source_policy_id": TAIL_SOURCE_POLICY_ID,
            "ten_session_block_policy_id": TEN_SESSION_BLOCK_POLICY_ID,
            "ten_session_recursion_policy_id": TEN_SESSION_RECURSION_POLICY_ID,
            "weight_policy_id": TEN_SESSION_WEIGHT_POLICY_ID,
        }
        for field, value in expected.items():
            if getattr(self, field) != value:
                raise _error("MODEL_FITTED_STATE_INVALID", field)
        if type(self.symmetric_fallback_enabled) is not bool:
            raise _error("MODEL_FITTED_STATE_INVALID", "symmetric_fallback_enabled")
        _pattern_id(
            self.return_snapshot_id,
            _SHA256_ID,
            code="MODEL_FITTED_STATE_INVALID",
            field="return_snapshot_id",
        )
        factors = cast(
            tuple[VolatilityFactorFitState, ...],
            _record_tuple(
                self.ordered_factor_fit_states,
                VolatilityFactorFitState,
                field="ordered_factor_fit_states",
            ),
        )
        if type(self.aligned_residual_state) is not AlignedResidualState:
            raise _error("MODEL_FITTED_STATE_INVALID", "aligned_residual_state")
        if (
            tuple(row.risk_factor_id for row in factors)
            != self.aligned_residual_state.ordered_risk_factor_ids
            or self.return_snapshot_id != self.aligned_residual_state.return_snapshot_id
            or any(
                row.symmetric_fallback_enabled != self.symmetric_fallback_enabled for row in factors
            )
        ):
            raise _error("MODEL_FITTED_STATE_MISMATCH", "factor_alignment")
        _validate_ten_session_state(
            availability=self.ten_session_availability,
            reason_code=self.ten_session_reason_code,
            source_start_session=self.ten_session_source_start_session,
            source_end_session=self.ten_session_source_end_session,
            source_session_ids=self.ten_session_source_session_ids,
            observed_block_count=self.ten_session_observed_block_count,
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "aligned_residual_state": self.aligned_residual_state.canonical_payload(),
            "conditional_volatility_policy_id": self.conditional_volatility_policy_id,
            "diagnostics_policy_id": self.diagnostics_policy_id,
            "fallback_policy_id": self.fallback_policy_id,
            "initialization_policy_id": self.initialization_policy_id,
            "likelihood_algorithm_id": self.likelihood_algorithm_id,
            "optimizer_policy_id": self.optimizer_policy_id,
            "ordered_factor_fit_states": _canonical_records(
                cast(tuple[object, ...], self.ordered_factor_fit_states)
            ),
            "parameter_constraint_policy_id": self.parameter_constraint_policy_id,
            "presample_variance_policy_id": self.presample_variance_policy_id,
            "residual_normalization_policy_id": self.residual_normalization_policy_id,
            "return_snapshot_id": self.return_snapshot_id,
            "symmetric_fallback_enabled": self.symmetric_fallback_enabled,
            "tail_source_policy_id": self.tail_source_policy_id,
            "ten_session_availability": self.ten_session_availability.value,
            "ten_session_block_policy_id": self.ten_session_block_policy_id,
            "ten_session_observed_block_count": self.ten_session_observed_block_count,
            "ten_session_reason_code": self.ten_session_reason_code,
            "ten_session_recursion_policy_id": self.ten_session_recursion_policy_id,
            "ten_session_source_end_session": self.ten_session_source_end_session,
            "ten_session_source_session_ids": list(self.ten_session_source_session_ids),
            "ten_session_source_start_session": self.ten_session_source_start_session,
            "weight_policy_id": self.weight_policy_id,
        }


@dataclass(frozen=True, slots=True)
class StudentTObjectiveEvaluation:
    evaluation_index: int
    phase: StudentTObjectivePhase
    nu: float
    objective_per_observation: float

    def __post_init__(self) -> None:
        _int64(self.evaluation_index, field="evaluation_index", minimum=0)
        if type(self.phase) is not StudentTObjectivePhase:
            raise _error("MODEL_FITTED_STATE_INVALID", "phase")
        object.__setattr__(self, "nu", _finite(self.nu, field="nu"))
        object.__setattr__(
            self,
            "objective_per_observation",
            _finite(self.objective_per_observation, field="objective_per_observation"),
        )
        if not 2.05 <= self.nu <= 200.0:
            raise _error("MODEL_FITTED_STATE_INVALID", "nu")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "evaluation_index": self.evaluation_index,
            "nu": self.nu,
            "objective_per_observation": self.objective_per_observation,
            "phase": self.phase.value,
        }


@dataclass(frozen=True, slots=True)
class StudentTOptimizerEvidence:
    optimizer_policy_id: str
    lower_bound: float
    upper_bound: float
    xatol: float
    maxiter: int
    optimizer_success: bool
    iteration_count: int
    function_evaluation_count: int
    ordered_objective_evaluations: tuple[StudentTObjectiveEvaluation, ...]
    interior_candidate_nu: float
    interior_candidate_objective: float
    lower_endpoint_objective: float
    upper_endpoint_objective: float
    selected_candidate_source: StudentTCandidateSource
    selected_degrees_of_freedom: float
    selected_objective_per_observation: float
    lower_bound_distance: float
    upper_bound_distance: float
    objective_reconciliation_residual: float
    termination_code: str

    def __post_init__(self) -> None:
        if self.optimizer_policy_id != STUDENT_T_OPTIMIZER_POLICY_ID:
            raise _error("MODEL_FITTED_STATE_INVALID", "optimizer_policy_id")
        for field in (
            "lower_bound",
            "upper_bound",
            "xatol",
            "interior_candidate_nu",
            "interior_candidate_objective",
            "lower_endpoint_objective",
            "upper_endpoint_objective",
            "selected_degrees_of_freedom",
            "selected_objective_per_observation",
            "lower_bound_distance",
            "upper_bound_distance",
            "objective_reconciliation_residual",
        ):
            object.__setattr__(self, field, _finite(getattr(self, field), field=field))
        if self.lower_bound != 2.05 or self.upper_bound != 200.0 or self.xatol != 1e-10:
            raise _error("MODEL_FITTED_STATE_INVALID", "optimizer_bounds")
        if self.maxiter != 2000:
            raise _error("MODEL_FITTED_STATE_INVALID", "maxiter")
        if self.optimizer_success is not True:
            raise _error("MODEL_FITTED_STATE_INVALID", "optimizer_success")
        _int64(self.iteration_count, field="iteration_count", minimum=0)
        _int64(self.function_evaluation_count, field="function_evaluation_count", minimum=1)
        evaluations = cast(
            tuple[StudentTObjectiveEvaluation, ...],
            _record_tuple(
                self.ordered_objective_evaluations,
                StudentTObjectiveEvaluation,
                field="ordered_objective_evaluations",
            ),
        )
        if (
            tuple(row.evaluation_index for row in evaluations) != tuple(range(len(evaluations)))
            or evaluations[-1].phase is not StudentTObjectivePhase.SELECTED_RECOMPUTATION
            or tuple(row.phase for row in evaluations[-3:])
            != (
                StudentTObjectivePhase.LOWER_ENDPOINT,
                StudentTObjectivePhase.UPPER_ENDPOINT,
                StudentTObjectivePhase.SELECTED_RECOMPUTATION,
            )
            or any(
                row.phase is not StudentTObjectivePhase.BOUNDED_OPTIMIZER
                for row in evaluations[:-3]
            )
            or self.function_evaluation_count
            != sum(row.phase is StudentTObjectivePhase.BOUNDED_OPTIMIZER for row in evaluations)
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "ordered_objective_evaluations")
        if type(self.selected_candidate_source) is not StudentTCandidateSource:
            raise _error("MODEL_FITTED_STATE_INVALID", "selected_candidate_source")
        optimizer_rows = evaluations[:-3]
        lower_row, upper_row, selected_row = evaluations[-3:]
        candidates = (
            (
                self.interior_candidate_objective,
                StudentTCandidateSource.INTERIOR,
                self.interior_candidate_nu,
            ),
            (
                self.lower_endpoint_objective,
                StudentTCandidateSource.LOWER_ENDPOINT,
                self.lower_bound,
            ),
            (
                self.upper_endpoint_objective,
                StudentTCandidateSource.UPPER_ENDPOINT,
                self.upper_bound,
            ),
        )
        expected_objective, expected_source, expected_nu = min(
            candidates,
            key=lambda item: item[0],
        )
        expected_residual = abs(self.selected_objective_per_observation - expected_objective)
        reconciliation_tolerance = (
            256.0
            * float.fromhex("0x1.0000000000000p-52")
            * max(1.0, abs(self.selected_objective_per_observation))
        )
        if (
            not self.lower_bound < self.interior_candidate_nu < self.upper_bound
            or not any(
                row.nu == self.interior_candidate_nu
                and row.objective_per_observation == self.interior_candidate_objective
                for row in optimizer_rows
            )
            or lower_row.nu != self.lower_bound
            or lower_row.objective_per_observation != self.lower_endpoint_objective
            or upper_row.nu != self.upper_bound
            or upper_row.objective_per_observation != self.upper_endpoint_objective
            or self.selected_candidate_source is not expected_source
            or self.selected_degrees_of_freedom != expected_nu
            or selected_row.nu != self.selected_degrees_of_freedom
            or selected_row.objective_per_observation != self.selected_objective_per_observation
            or self.lower_bound_distance != self.selected_degrees_of_freedom - self.lower_bound
            or self.upper_bound_distance != self.upper_bound - self.selected_degrees_of_freedom
            or self.objective_reconciliation_residual != expected_residual
            or expected_residual > reconciliation_tolerance
        ):
            raise _error("MODEL_FITTED_STATE_MISMATCH", "optimizer_evidence")
        if self.termination_code != "ACCEPTED":
            raise _error("MODEL_FITTED_STATE_INVALID", "termination_code")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "function_evaluation_count": self.function_evaluation_count,
            "interior_candidate_nu": self.interior_candidate_nu,
            "interior_candidate_objective": self.interior_candidate_objective,
            "iteration_count": self.iteration_count,
            "lower_bound": self.lower_bound,
            "lower_bound_distance": self.lower_bound_distance,
            "lower_endpoint_objective": self.lower_endpoint_objective,
            "maxiter": self.maxiter,
            "objective_reconciliation_residual": self.objective_reconciliation_residual,
            "optimizer_policy_id": self.optimizer_policy_id,
            "optimizer_success": self.optimizer_success,
            "ordered_objective_evaluations": _canonical_records(
                cast(tuple[object, ...], self.ordered_objective_evaluations)
            ),
            "selected_candidate_source": self.selected_candidate_source.value,
            "selected_degrees_of_freedom": self.selected_degrees_of_freedom,
            "selected_objective_per_observation": self.selected_objective_per_observation,
            "termination_code": self.termination_code,
            "upper_bound": self.upper_bound,
            "upper_bound_distance": self.upper_bound_distance,
            "upper_endpoint_objective": self.upper_endpoint_objective,
            "xatol": self.xatol,
        }


@dataclass(frozen=True, slots=True)
class StudentTProfileRootEvaluation:
    evaluation_index: int
    nu: float
    objective_per_observation: float
    g_value: float

    def __post_init__(self) -> None:
        _int64(self.evaluation_index, field="evaluation_index", minimum=0)
        for field in ("nu", "objective_per_observation", "g_value"):
            object.__setattr__(self, field, _finite(getattr(self, field), field=field))
        if not 2.05 <= self.nu <= 200.0:
            raise _error("MODEL_FITTED_STATE_INVALID", "nu")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "evaluation_index": self.evaluation_index,
            "g_value": self.g_value,
            "nu": self.nu,
            "objective_per_observation": self.objective_per_observation,
        }


@dataclass(frozen=True, slots=True)
class StudentTProfileRootEvidence:
    side: StudentTProfileSide
    status: StudentTProfileRootStatus
    bracket_lower: float
    bracket_upper: float
    endpoint: float
    iteration_count: int
    function_evaluation_count: int
    ordered_evaluations: tuple[StudentTProfileRootEvaluation, ...]

    def __post_init__(self) -> None:
        if (
            type(self.side) is not StudentTProfileSide
            or type(self.status) is not StudentTProfileRootStatus
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "profile_root")
        for field in ("bracket_lower", "bracket_upper", "endpoint"):
            object.__setattr__(self, field, _finite(getattr(self, field), field=field))
        _int64(self.iteration_count, field="iteration_count", minimum=0)
        _int64(self.function_evaluation_count, field="function_evaluation_count", minimum=1)
        evaluations = cast(
            tuple[StudentTProfileRootEvaluation, ...],
            _record_tuple(
                self.ordered_evaluations,
                StudentTProfileRootEvaluation,
                field="ordered_evaluations",
            ),
        )
        if (
            tuple(row.evaluation_index for row in evaluations) != tuple(range(len(evaluations)))
            or len(evaluations) != self.function_evaluation_count
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "ordered_evaluations")
        outer_bound = 2.05 if self.side is StudentTProfileSide.LOWER else 200.0
        if (
            evaluations[0].nu != outer_bound
            or self.bracket_lower > self.bracket_upper
            or any(not self.bracket_lower <= row.nu <= self.bracket_upper for row in evaluations)
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "profile_root_bracket")
        if self.status is StudentTProfileRootStatus.BOUND_TRUNCATED and (
            self.endpoint != outer_bound
            or self.iteration_count != 0
            or self.function_evaluation_count != 1
            or evaluations[0].g_value > 0.0
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "bound_truncated")
        if self.status is StudentTProfileRootStatus.ROOT_FOUND and (
            self.iteration_count < 1
            or self.function_evaluation_count < 2
            or evaluations[0].g_value <= 0.0
            or not self.bracket_lower < self.endpoint < self.bracket_upper
            or not any(row.nu == self.endpoint for row in evaluations[1:])
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "profile_root_result")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "bracket_lower": self.bracket_lower,
            "bracket_upper": self.bracket_upper,
            "endpoint": self.endpoint,
            "function_evaluation_count": self.function_evaluation_count,
            "iteration_count": self.iteration_count,
            "ordered_evaluations": _canonical_records(
                cast(tuple[object, ...], self.ordered_evaluations)
            ),
            "side": self.side.value,
            "status": self.status.value,
        }


@dataclass(frozen=True, slots=True)
class StudentTProfileLikelihoodEvidence:
    uncertainty_policy_id: str
    likelihood_ratio_constant: float
    likelihood_ratio_objective_cutoff: float
    lower_root: StudentTProfileRootEvidence
    upper_root: StudentTProfileRootEvidence
    lower_95: float
    upper_95: float
    lower_truncated: bool
    upper_truncated: bool
    relative_profile_width: float
    flat_profile_warning: bool
    objective_profile_id: str

    def __post_init__(self) -> None:
        if self.uncertainty_policy_id != STUDENT_T_UNCERTAINTY_POLICY_ID:
            raise _error("MODEL_FITTED_STATE_INVALID", "uncertainty_policy_id")
        for field in (
            "likelihood_ratio_constant",
            "likelihood_ratio_objective_cutoff",
            "lower_95",
            "upper_95",
            "relative_profile_width",
        ):
            object.__setattr__(self, field, _finite(getattr(self, field), field=field))
        if self.likelihood_ratio_constant != 3.841458820694124:
            raise _error("MODEL_FITTED_STATE_INVALID", "likelihood_ratio_constant")
        if (
            type(self.lower_root) is not StudentTProfileRootEvidence
            or self.lower_root.side is not StudentTProfileSide.LOWER
            or type(self.upper_root) is not StudentTProfileRootEvidence
            or self.upper_root.side is not StudentTProfileSide.UPPER
            or self.lower_95 != self.lower_root.endpoint
            or self.upper_95 != self.upper_root.endpoint
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "profile_roots")
        selected = self.lower_root.bracket_upper
        if (
            self.lower_root.bracket_lower != 2.05
            or self.upper_root.bracket_upper != 200.0
            or self.upper_root.bracket_lower != selected
            or not self.lower_95 <= selected <= self.upper_95
            or self.relative_profile_width != (self.upper_95 - self.lower_95) / selected
        ):
            raise _error("MODEL_FITTED_STATE_MISMATCH", "profile_root_brackets")
        if (
            type(self.lower_truncated) is not bool
            or type(self.upper_truncated) is not bool
            or type(self.flat_profile_warning) is not bool
            or self.lower_truncated
            != (self.lower_root.status is StudentTProfileRootStatus.BOUND_TRUNCATED)
            or self.upper_truncated
            != (self.upper_root.status is StudentTProfileRootStatus.BOUND_TRUNCATED)
            or self.flat_profile_warning
            != (self.lower_truncated or self.upper_truncated or self.relative_profile_width >= 1.0)
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "profile_flags")
        _pattern_id(
            self.objective_profile_id,
            _SHA256_ID,
            code="MODEL_FITTED_STATE_INVALID",
            field="objective_profile_id",
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "flat_profile_warning": self.flat_profile_warning,
            "likelihood_ratio_constant": self.likelihood_ratio_constant,
            "likelihood_ratio_objective_cutoff": self.likelihood_ratio_objective_cutoff,
            "lower_95": self.lower_95,
            "lower_root": self.lower_root.canonical_payload(),
            "lower_truncated": self.lower_truncated,
            "objective_profile_id": self.objective_profile_id,
            "relative_profile_width": self.relative_profile_width,
            "uncertainty_policy_id": self.uncertainty_policy_id,
            "upper_95": self.upper_95,
            "upper_root": self.upper_root.canonical_payload(),
            "upper_truncated": self.upper_truncated,
        }


@dataclass(frozen=True, slots=True)
class ScaleMatrixHealth:
    policy_id: str
    original_relative_symmetry_residual: float
    symmetrized: bool
    minimum_eigenvalue: float
    maximum_eigenvalue: float
    condition_number: float
    cholesky_status: CholeskyStatus
    finding_codes: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.policy_id != COVARIANCE_HEALTH_POLICY_ID:
            raise _error("MODEL_FITTED_STATE_INVALID", "policy_id")
        for field in (
            "original_relative_symmetry_residual",
            "minimum_eigenvalue",
            "maximum_eigenvalue",
            "condition_number",
        ):
            object.__setattr__(self, field, _finite(getattr(self, field), field=field))
        if (
            type(self.symmetrized) is not bool
            or self.cholesky_status is not CholeskyStatus.SUCCEEDED
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "matrix_health")
        object.__setattr__(self, "finding_codes", _finding_code_tuple(self.finding_codes))

    def canonical_payload(self) -> dict[str, object]:
        return {
            "cholesky_status": self.cholesky_status.value,
            "condition_number": self.condition_number,
            "finding_codes": list(self.finding_codes),
            "maximum_eigenvalue": self.maximum_eigenvalue,
            "minimum_eigenvalue": self.minimum_eigenvalue,
            "original_relative_symmetry_residual": self.original_relative_symmetry_residual,
            "policy_id": self.policy_id,
            "symmetrized": self.symmetrized,
        }


@dataclass(frozen=True, slots=True)
class StudentTFittedState:
    covariance_estimate: LedoitWolfCovarianceEstimate
    matrix_health_policy_id: str
    likelihood_policy_id: str
    optimizer_policy_id: str
    uncertainty_policy_id: str
    return_snapshot_id: str
    ordered_risk_factor_ids: tuple[str, ...]
    degrees_of_freedom_bounds: tuple[float, float]
    degrees_of_freedom: float
    objective_per_observation: float
    optimizer_evidence: StudentTOptimizerEvidence
    profile_likelihood_evidence: StudentTProfileLikelihoodEvidence
    objective_profile_id: str
    covariance_to_scale_factor: float
    scale_matrix: tuple[tuple[float, ...], ...]
    scale_matrix_health: ScaleMatrixHealth
    finding_codes: tuple[str, ...]
    _objective_profile: StudentTObjectiveProfile = dataclass_field(
        repr=False,
        compare=False,
    )

    def __post_init__(self) -> None:
        if type(self.covariance_estimate) is not LedoitWolfCovarianceEstimate:
            raise _error("MODEL_FITTED_STATE_INVALID", "covariance_estimate")
        expected = {
            "matrix_health_policy_id": COVARIANCE_HEALTH_POLICY_ID,
            "likelihood_policy_id": STUDENT_T_LIKELIHOOD_POLICY_ID,
            "optimizer_policy_id": STUDENT_T_OPTIMIZER_POLICY_ID,
            "uncertainty_policy_id": STUDENT_T_UNCERTAINTY_POLICY_ID,
        }
        for field, value in expected.items():
            if getattr(self, field) != value:
                raise _error("MODEL_FITTED_STATE_INVALID", field)
        _pattern_id(
            self.return_snapshot_id,
            _SHA256_ID,
            code="MODEL_FITTED_STATE_INVALID",
            field="return_snapshot_id",
        )
        factors = _identifier_tuple(self.ordered_risk_factor_ids, field="ordered_risk_factor_ids")
        if (
            type(self.degrees_of_freedom_bounds) is not tuple
            or len(self.degrees_of_freedom_bounds) != 2
        ):
            raise _error("MODEL_FITTED_STATE_INVALID", "degrees_of_freedom_bounds")
        lower, upper = (
            _finite(self.degrees_of_freedom_bounds[0], field="degrees_of_freedom_bounds"),
            _finite(self.degrees_of_freedom_bounds[1], field="degrees_of_freedom_bounds"),
        )
        if (lower, upper) != (2.05, 200.0):
            raise _error("MODEL_FITTED_STATE_INVALID", "degrees_of_freedom_bounds")
        object.__setattr__(self, "degrees_of_freedom_bounds", (lower, upper))
        for field in (
            "degrees_of_freedom",
            "objective_per_observation",
            "covariance_to_scale_factor",
        ):
            object.__setattr__(self, field, _finite(getattr(self, field), field=field))
        if not lower <= self.degrees_of_freedom <= upper:
            raise _error("MODEL_FITTED_STATE_INVALID", "degrees_of_freedom")
        if (
            type(self.optimizer_evidence) is not StudentTOptimizerEvidence
            or type(self.profile_likelihood_evidence) is not StudentTProfileLikelihoodEvidence
            or self.optimizer_evidence.selected_degrees_of_freedom != self.degrees_of_freedom
            or self.optimizer_evidence.selected_objective_per_observation
            != self.objective_per_observation
            or self.profile_likelihood_evidence.objective_profile_id != self.objective_profile_id
        ):
            raise _error("MODEL_FITTED_STATE_MISMATCH", "student_t_evidence")
        _pattern_id(
            self.objective_profile_id,
            _SHA256_ID,
            code="MODEL_FITTED_STATE_INVALID",
            field="objective_profile_id",
        )
        p = len(factors)
        if (
            self.covariance_estimate.estimation.factor_count != p
            or self.covariance_estimate.estimation.estimator_id != LEDOIT_WOLF_SCALED_IDENTITY_ID
            or self.covariance_estimate.health.policy_id != COVARIANCE_HEALTH_POLICY_ID
            or self.covariance_estimate.health.cholesky_status is not CholeskyStatus.SUCCEEDED
            or len(self.covariance_estimate.covariance) != p
            or any(len(row) != p for row in self.covariance_estimate.covariance)
            or type(self.scale_matrix) is not tuple
            or len(self.scale_matrix) != p
        ):
            raise _error("MODEL_FITTED_STATE_MISMATCH", "scale_matrix")
        checked_matrix: list[tuple[float, ...]] = []
        for row in self.scale_matrix:
            if type(row) is not tuple or len(row) != p:
                raise _error("MODEL_FITTED_STATE_MISMATCH", "scale_matrix")
            checked_matrix.append(tuple(_finite(item, field="scale_matrix") for item in row))
        object.__setattr__(self, "scale_matrix", tuple(checked_matrix))
        if type(self.scale_matrix_health) is not ScaleMatrixHealth:
            raise _error("MODEL_FITTED_STATE_INVALID", "scale_matrix_health")
        expected_factor = (self.degrees_of_freedom - 2.0) / self.degrees_of_freedom
        expected_scale = tuple(
            tuple(expected_factor * value for value in row)
            for row in self.covariance_estimate.covariance
        )
        if (
            self.degrees_of_freedom - lower <= 0.01
            or self.covariance_to_scale_factor != expected_factor
            or self.scale_matrix != expected_scale
        ):
            raise _error("MODEL_FITTED_STATE_MISMATCH", "covariance_scale_reconciliation")
        try:
            covariance_health = assess_covariance_health(
                self.covariance_estimate.covariance,
                require_cholesky=True,
            )
            scale_health = assess_covariance_health(
                self.scale_matrix,
                require_cholesky=True,
            )
        except CovarianceError:
            raise _error("MODEL_FITTED_STATE_INVALID", "matrix_health") from None
        if (
            covariance_health.covariance != self.covariance_estimate.covariance
            or covariance_health.evidence.canonical_payload()
            != self.covariance_estimate.health.canonical_payload()
            or scale_health.covariance != self.scale_matrix
            or scale_health.evidence.canonical_payload()
            != self.scale_matrix_health.canonical_payload()
        ):
            raise _error("MODEL_FITTED_STATE_MISMATCH", "matrix_health")
        n = self.covariance_estimate.estimation.observation_count
        if type(n) is not int or n < 1:
            raise _error("MODEL_FITTED_STATE_INVALID", "observation_count")
        expected_cutoff = self.objective_per_observation + (
            self.profile_likelihood_evidence.likelihood_ratio_constant / (2.0 * n)
        )
        if (
            self.profile_likelihood_evidence.likelihood_ratio_objective_cutoff != expected_cutoff
            or self.profile_likelihood_evidence.lower_root.bracket_upper != self.degrees_of_freedom
            or self.profile_likelihood_evidence.upper_root.bracket_lower != self.degrees_of_freedom
            or any(
                row.g_value
                != n * (row.objective_per_observation - self.objective_per_observation)
                - self.profile_likelihood_evidence.likelihood_ratio_constant / 2.0
                for root in (
                    self.profile_likelihood_evidence.lower_root,
                    self.profile_likelihood_evidence.upper_root,
                )
                for row in root.ordered_evaluations
            )
        ):
            raise _error("MODEL_FITTED_STATE_MISMATCH", "profile_likelihood_evidence")
        profile = self._objective_profile
        if type(profile) is not StudentTObjectiveProfile:
            raise _error("MODEL_FITTED_STATE_INVALID", "objective_profile")
        by_kind = {
            kind: next(row for row in profile.ordered_profile_points if kind in row.point_kinds)
            for kind in (
                StudentTProfilePointKind.OPTIMIZER_RESULT,
                StudentTProfilePointKind.SELECTED_OPTIMUM,
                StudentTProfilePointKind.LR_LOWER,
                StudentTProfilePointKind.LR_UPPER,
            )
        }
        if (
            profile.objective_profile_id != self.objective_profile_id
            or profile.return_snapshot_id != self.return_snapshot_id
            or profile.ordered_risk_factor_ids != self.ordered_risk_factor_ids
            or profile.covariance_estimate != self.covariance_estimate
            or profile.selected_degrees_of_freedom != self.degrees_of_freedom
            or by_kind[StudentTProfilePointKind.OPTIMIZER_RESULT].nu
            != self.optimizer_evidence.interior_candidate_nu
            or by_kind[StudentTProfilePointKind.SELECTED_OPTIMUM].objective_per_observation
            != self.objective_per_observation
            or by_kind[StudentTProfilePointKind.LR_LOWER].nu
            != self.profile_likelihood_evidence.lower_95
            or by_kind[StudentTProfilePointKind.LR_UPPER].nu
            != self.profile_likelihood_evidence.upper_95
        ):
            raise _error("MODEL_FITTED_STATE_MISMATCH", "objective_profile")
        findings = _finding_code_tuple(self.finding_codes)
        expected_findings = set(str(code) for code in self.covariance_estimate.health.finding_codes)
        expected_findings.update(self.scale_matrix_health.finding_codes)
        if 2.05 < self.degrees_of_freedom <= 2.5:
            expected_findings.add("STUDENT_T_SEVERE_TAIL_WARNING")
        if self.degrees_of_freedom >= 100.0:
            expected_findings.add("STUDENT_T_NORMAL_LIMIT_WARNING")
        if upper - self.degrees_of_freedom <= 1.0:
            expected_findings.add("STUDENT_T_UPPER_BOUND_WARNING")
        if self.profile_likelihood_evidence.flat_profile_warning:
            expected_findings.add("STUDENT_T_FLAT_PROFILE_WARNING")
        if findings != tuple(sorted(expected_findings)):
            raise _error("MODEL_FITTED_STATE_MISMATCH", "finding_codes")
        object.__setattr__(self, "finding_codes", findings)

    @property
    def objective_profile(self) -> StudentTObjectiveProfile:
        """Return immutable retained profile evidence without widening canonical identity."""

        return self._objective_profile

    def canonical_payload(self) -> dict[str, object]:
        return {
            "covariance_estimate": self.covariance_estimate.canonical_payload(),
            "covariance_to_scale_factor": self.covariance_to_scale_factor,
            "degrees_of_freedom": self.degrees_of_freedom,
            "degrees_of_freedom_bounds": {
                "lower": self.degrees_of_freedom_bounds[0],
                "upper": self.degrees_of_freedom_bounds[1],
            },
            "finding_codes": list(self.finding_codes),
            "likelihood_policy_id": self.likelihood_policy_id,
            "matrix_health_policy_id": self.matrix_health_policy_id,
            "objective_per_observation": self.objective_per_observation,
            "objective_profile_id": self.objective_profile_id,
            "optimizer_evidence": self.optimizer_evidence.canonical_payload(),
            "optimizer_policy_id": self.optimizer_policy_id,
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "profile_likelihood_evidence": self.profile_likelihood_evidence.canonical_payload(),
            "return_snapshot_id": self.return_snapshot_id,
            "scale_matrix": [list(row) for row in self.scale_matrix],
            "scale_matrix_health": self.scale_matrix_health.canonical_payload(),
            "uncertainty_policy_id": self.uncertainty_policy_id,
        }


@dataclass(frozen=True, slots=True)
class FhsVarianceStep:
    step_index: int
    risk_factor_id: str
    source_session: date
    source_schedule_index: int
    source_row_id: str
    normalized_residual: float
    conditional_variance_before: float
    generated_step_log_return: float
    conditional_variance_after: float | None
    recursion_policy_id: str | None

    def __post_init__(self) -> None:
        if not 1 <= _int64(self.step_index, field="step_index") <= 10:
            raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "step_index")
        _identifier(self.risk_factor_id, field="risk_factor_id")
        _date(self.source_session, field="source_session")
        _int64(self.source_schedule_index, field="source_schedule_index", minimum=0)
        _pattern_id(
            self.source_row_id,
            _SHA256_ID,
            code="MODEL_SCENARIO_IDENTITY_INVALID",
            field="source_row_id",
        )
        for field in (
            "normalized_residual",
            "conditional_variance_before",
            "generated_step_log_return",
        ):
            object.__setattr__(self, field, _finite(getattr(self, field), field=field))
        if self.conditional_variance_before <= 0.0:
            raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "conditional_variance_before")
        if self.generated_step_log_return != (
            self.normalized_residual * math.sqrt(self.conditional_variance_before)
        ):
            raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "generated_step_log_return")
        if self.conditional_variance_after is not None:
            after = _finite(self.conditional_variance_after, field="conditional_variance_after")
            if after <= 0.0:
                raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "conditional_variance_after")
            object.__setattr__(self, "conditional_variance_after", after)
        if (
            self.recursion_policy_id is not None
            and self.recursion_policy_id != TEN_SESSION_RECURSION_POLICY_ID
        ):
            raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "recursion_policy_id")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "conditional_variance_after": self.conditional_variance_after,
            "conditional_variance_before": self.conditional_variance_before,
            "generated_step_log_return": self.generated_step_log_return,
            "normalized_residual": self.normalized_residual,
            "recursion_policy_id": self.recursion_policy_id,
            "risk_factor_id": self.risk_factor_id,
            "source_row_id": self.source_row_id,
            "source_schedule_index": self.source_schedule_index,
            "source_session": self.source_session,
            "step_index": self.step_index,
        }


_DETERMINISTIC_SCENARIO_ALGORITHMS = {
    EvaluationMethod.EMPIRICAL_HISTORICAL: EMPIRICAL_HISTORICAL_ENUMERATION_ID,
    EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL: DIRECT_HISTORICAL_10D_ENUMERATION_ID,
    EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D: (
        DETERMINISTIC_FILTERED_HISTORICAL_1D_ID
    ),
    EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D: (
        DETERMINISTIC_FILTERED_HISTORICAL_10D_ID
    ),
}


def _expected_deterministic_scenario_id(
    method: EvaluationMethod,
    sessions: tuple[date, ...],
) -> str:
    if method is EvaluationMethod.EMPIRICAL_HISTORICAL:
        return f"historical/date-{sessions[0].isoformat()}"
    if method is EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D:
        return f"fhs-1d-{sessions[0].isoformat()}"
    prefix = (
        "fhs-10d"
        if method is EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D
        else "direct-hs-10d"
    )
    return f"{prefix}-{sessions[0].isoformat()}--{sessions[-1].isoformat()}"


@dataclass(frozen=True, slots=True)
class ScenarioVectorIdentity:
    child_calculation_id: str
    model_id: str
    fitted_model_id: str
    evaluation_method: EvaluationMethod
    evaluation_algorithm_id: str
    horizon: Horizon
    scenario_id: str
    enumeration_index: int
    return_snapshot_id: str
    ordered_risk_factor_ids: tuple[str, ...]
    ordered_source_session_ids: tuple[date, ...]
    ordered_source_row_ids: tuple[str, ...]
    ordered_joint_log_returns: tuple[float, ...]
    ordered_fhs_variance_path: tuple[FhsVarianceStep, ...] | None
    _scenario_vector_id: str = dataclass_field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        _pattern_id(
            self.child_calculation_id,
            _SHA256_ID,
            code="MODEL_SCENARIO_IDENTITY_INVALID",
            field="child_calculation_id",
        )
        _pattern_id(self.model_id, _MODEL_ID, code="MODEL_ID_INVALID", field="model_id")
        _pattern_id(
            self.fitted_model_id,
            _FITTED_MODEL_ID,
            code="MODEL_SCENARIO_IDENTITY_INVALID",
            field="fitted_model_id",
        )
        if (
            type(self.evaluation_method) is not EvaluationMethod
            or self.evaluation_method not in _DETERMINISTIC_SCENARIO_ALGORITHMS
            or self.evaluation_algorithm_id
            != _DETERMINISTIC_SCENARIO_ALGORITHMS[self.evaluation_method]
            or type(self.horizon) is not Horizon
        ):
            raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "method")
        expected_horizon = (
            Horizon.TEN_US_SESSIONS
            if self.evaluation_method
            in {
                EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
                EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
            }
            else Horizon.ONE_US_SESSION
        )
        if self.horizon is not expected_horizon:
            raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "horizon")
        _int64(self.enumeration_index, field="enumeration_index", minimum=0)
        _pattern_id(
            self.return_snapshot_id,
            _SHA256_ID,
            code="MODEL_SCENARIO_IDENTITY_INVALID",
            field="return_snapshot_id",
        )
        factors = _identifier_tuple(self.ordered_risk_factor_ids, field="ordered_risk_factor_ids")
        sessions = _date_tuple(
            self.ordered_source_session_ids,
            field="ordered_source_session_ids",
        )
        row_ids = _identifier_tuple(self.ordered_source_row_ids, field="ordered_source_row_ids")
        returns = _finite_tuple(self.ordered_joint_log_returns, field="ordered_joint_log_returns")
        object.__setattr__(self, "ordered_joint_log_returns", returns)
        expected_source_count = 10 if self.horizon is Horizon.TEN_US_SESSIONS else 1
        if (
            len(sessions) != expected_source_count
            or len(row_ids) != expected_source_count
            or any(_SHA256_ID.fullmatch(item) is None for item in row_ids)
            or len(returns) != len(factors)
            or self.scenario_id
            != _expected_deterministic_scenario_id(self.evaluation_method, sessions)
        ):
            raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "scenario_source")
        is_fhs = self.evaluation_method in {
            EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
            EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
        }
        if not is_fhs:
            if self.ordered_fhs_variance_path is not None:
                raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "ordered_fhs_variance_path")
            object.__setattr__(
                self,
                "_scenario_vector_id",
                _content_id("sha256-", self.identity_payload()),
            )
            return
        path = cast(
            tuple[FhsVarianceStep, ...],
            _record_tuple(
                self.ordered_fhs_variance_path,
                FhsVarianceStep,
                field="ordered_fhs_variance_path",
            ),
        )
        expected_steps = 10 if self.horizon is Horizon.TEN_US_SESSIONS else 1
        if len(path) != expected_steps * len(factors):
            raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "ordered_fhs_variance_path")
        expected_order = tuple(
            (step, factor) for step in range(1, expected_steps + 1) for factor in factors
        )
        if tuple((row.step_index, row.risk_factor_id) for row in path) != expected_order:
            raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "ordered_fhs_variance_path")
        if self.horizon is Horizon.ONE_US_SESSION:
            if any(
                row.conditional_variance_after is not None or row.recursion_policy_id is not None
                for row in path
            ):
                raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "one_session_recursion")
        elif any(
            row.conditional_variance_after is None
            or row.recursion_policy_id != TEN_SESSION_RECURSION_POLICY_ID
            for row in path
        ):
            raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "ten_session_recursion")
        factor_count = len(factors)
        generated_by_factor: list[list[float]] = [[] for _ in factors]
        previous_variance_after: list[float | None] = [None for _ in factors]
        continuity_mismatch = False
        source_indices: list[int] = []
        for step in range(expected_steps):
            block_start = step * factor_count
            block = path[block_start : block_start + factor_count]
            if any(
                row.source_session != sessions[step] or row.source_row_id != row_ids[step]
                for row in block
            ):
                raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "fhs_source")
            if len({row.source_schedule_index for row in block}) != 1:
                raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "fhs_source_schedule_index")
            source_indices.append(block[0].source_schedule_index)
            for factor_index, row in enumerate(block):
                if (
                    self.horizon is Horizon.TEN_US_SESSIONS
                    and step > 0
                    and previous_variance_after[factor_index] != row.conditional_variance_before
                ):
                    continuity_mismatch = True
                generated_by_factor[factor_index].append(row.generated_step_log_return)
                previous_variance_after[factor_index] = row.conditional_variance_after
        if self.horizon is Horizon.TEN_US_SESSIONS:
            if tuple(source_indices) != tuple(
                range(source_indices[0], source_indices[0] + expected_steps)
            ):
                raise _error(
                    "MODEL_SCENARIO_IDENTITY_INVALID",
                    "fhs_source_schedule_index",
                )
            if continuity_mismatch:
                raise _error(
                    "MODEL_SCENARIO_IDENTITY_INVALID",
                    "ten_session_variance_continuity",
                )
        reconstructed_returns = tuple(
            math.fsum(generated_returns) for generated_returns in generated_by_factor
        )
        if reconstructed_returns != returns:
            raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "ordered_joint_log_returns")
        object.__setattr__(
            self,
            "_scenario_vector_id",
            _content_id("sha256-", self.identity_payload()),
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "child_calculation_id": self.child_calculation_id,
            "enumeration_index": self.enumeration_index,
            "evaluation_algorithm_id": self.evaluation_algorithm_id,
            "evaluation_method": self.evaluation_method.value,
            "fitted_model_id": self.fitted_model_id,
            "horizon": self.horizon.value,
            "model_id": self.model_id,
            "ordered_fhs_variance_path": (
                None
                if self.ordered_fhs_variance_path is None
                else _canonical_records(cast(tuple[object, ...], self.ordered_fhs_variance_path))
            ),
            "ordered_joint_log_returns": list(self.ordered_joint_log_returns),
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "ordered_source_row_ids": list(self.ordered_source_row_ids),
            "ordered_source_session_ids": list(self.ordered_source_session_ids),
            "return_snapshot_id": self.return_snapshot_id,
            "scenario_id": self.scenario_id,
            "scenario_vector_identity_schema_version": "2.0",
        }

    def canonical_payload(self) -> dict[str, object]:
        return self.identity_payload()

    @property
    def scenario_vector_id(self) -> str:
        return self._scenario_vector_id


@dataclass(frozen=True, slots=True)
class ScenarioSetEntry:
    scenario_id: str
    scenario_vector_id: str
    enumeration_index: int
    weight: float
    ordered_source_session_ids: tuple[date, ...]
    ordered_source_row_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        _identifier(self.scenario_id, field="scenario_id")
        _pattern_id(
            self.scenario_vector_id,
            _SHA256_ID,
            code="MODEL_SCENARIO_IDENTITY_INVALID",
            field="scenario_vector_id",
        )
        _int64(self.enumeration_index, field="enumeration_index", minimum=0)
        weight = _finite(self.weight, field="weight")
        if weight <= 0.0:
            raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "weight")
        object.__setattr__(self, "weight", weight)
        sessions = _date_tuple(
            self.ordered_source_session_ids,
            field="ordered_source_session_ids",
        )
        row_ids = _identifier_tuple(self.ordered_source_row_ids, field="ordered_source_row_ids")
        if len(sessions) != len(row_ids) or any(
            _SHA256_ID.fullmatch(item) is None for item in row_ids
        ):
            raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "source_rows")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "enumeration_index": self.enumeration_index,
            "ordered_source_row_ids": list(self.ordered_source_row_ids),
            "ordered_source_session_ids": list(self.ordered_source_session_ids),
            "scenario_id": self.scenario_id,
            "scenario_vector_id": self.scenario_vector_id,
            "weight": self.weight,
        }


@dataclass(frozen=True, slots=True)
class ScenarioSetIdentity:
    child_calculation_id: str
    model_id: str
    fitted_model_id: str
    evaluation_method: EvaluationMethod
    evaluation_algorithm_id: str
    horizon: Horizon
    enumeration_policy_id: str
    weight_policy_id: str
    return_snapshot_id: str
    ordered_risk_factor_ids: tuple[str, ...]
    ordered_scenarios: tuple[ScenarioSetEntry, ...]

    def __post_init__(self) -> None:
        _pattern_id(
            self.child_calculation_id,
            _SHA256_ID,
            code="MODEL_SCENARIO_IDENTITY_INVALID",
            field="child_calculation_id",
        )
        _pattern_id(self.model_id, _MODEL_ID, code="MODEL_ID_INVALID", field="model_id")
        _pattern_id(
            self.fitted_model_id,
            _FITTED_MODEL_ID,
            code="MODEL_SCENARIO_IDENTITY_INVALID",
            field="fitted_model_id",
        )
        if (
            type(self.evaluation_method) is not EvaluationMethod
            or self.evaluation_method not in _DETERMINISTIC_SCENARIO_ALGORITHMS
            or self.evaluation_algorithm_id
            != _DETERMINISTIC_SCENARIO_ALGORITHMS[self.evaluation_method]
            or self.enumeration_policy_id != self.evaluation_algorithm_id
        ):
            raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "enumeration_policy_id")
        expected_horizon = (
            Horizon.TEN_US_SESSIONS
            if self.evaluation_method
            in {
                EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
                EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
            }
            else Horizon.ONE_US_SESSION
        )
        if self.horizon is not expected_horizon:
            raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "horizon")
        expected_weight = (
            EQUAL_WEIGHT_POLICY_ID
            if self.evaluation_method is EvaluationMethod.EMPIRICAL_HISTORICAL
            else TEN_SESSION_WEIGHT_POLICY_ID
        )
        if self.weight_policy_id != expected_weight:
            raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "weight_policy_id")
        _pattern_id(
            self.return_snapshot_id,
            _SHA256_ID,
            code="MODEL_SCENARIO_IDENTITY_INVALID",
            field="return_snapshot_id",
        )
        _identifier_tuple(self.ordered_risk_factor_ids, field="ordered_risk_factor_ids")
        rows = cast(
            tuple[ScenarioSetEntry, ...],
            _record_tuple(self.ordered_scenarios, ScenarioSetEntry, field="ordered_scenarios"),
        )
        if (
            not rows
            or tuple(row.enumeration_index for row in rows) != tuple(range(len(rows)))
            or len({row.scenario_id for row in rows}) != len(rows)
            or len({row.scenario_vector_id for row in rows}) != len(rows)
            or any(row.weight != rows[0].weight for row in rows)
            or abs(math.fsum(row.weight for row in rows) - 1.0) > 1e-12
        ):
            raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "ordered_scenarios")
        for row in rows:
            expected_source_count = 10 if self.horizon is Horizon.TEN_US_SESSIONS else 1
            if len(row.ordered_source_session_ids) != expected_source_count:
                raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "source_rows")
            if row.scenario_id != _expected_deterministic_scenario_id(
                self.evaluation_method,
                row.ordered_source_session_ids,
            ):
                raise _error("MODEL_SCENARIO_IDENTITY_INVALID", "scenario_id")

    def identity_payload(self) -> dict[str, object]:
        return {
            "child_calculation_id": self.child_calculation_id,
            "enumeration_policy_id": self.enumeration_policy_id,
            "evaluation_algorithm_id": self.evaluation_algorithm_id,
            "evaluation_method": self.evaluation_method.value,
            "fitted_model_id": self.fitted_model_id,
            "horizon": self.horizon.value,
            "model_id": self.model_id,
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "ordered_scenarios": _canonical_records(
                cast(tuple[object, ...], self.ordered_scenarios)
            ),
            "return_snapshot_id": self.return_snapshot_id,
            "scenario_set_identity_schema_version": "2.0",
            "weight_policy_id": self.weight_policy_id,
        }

    def canonical_payload(self) -> dict[str, object]:
        return self.identity_payload()

    @property
    def scenario_set_id(self) -> str:
        return _content_id("sha256-", self.identity_payload())


FittedState = (
    DeltaNormalCovarianceState
    | HistoricalWindowState
    | HistoricalMultiHorizonState
    | FilteredHistoricalState
    | StudentTFittedState
)


def _validate_filtered_historical_construction(
    descriptor: ModelDescriptor,
    request: ModelFitRequest,
    state: FilteredHistoricalState,
) -> None:
    """Reconcile every internal FHS component to the immutable request cell map."""

    evidence = state._construction_evidence
    if type(evidence) is not _FilteredHistoricalConstructionEvidence:
        raise _error("MODEL_FITTED_STATE_INVALID", "filtered_historical_construction_evidence")
    schedule_indices = request.ordered_source_schedule_indices
    return_ids = request.source_return_id_matrix
    if schedule_indices is None or return_ids is None:
        raise _error("MODEL_FIT_SOURCE_LINEAGE_INVALID", "source_lineage")
    factors = request.ordered_risk_factor_ids
    dates = request.selected_return_dates
    if not 750 <= len(dates) <= 1250:
        raise _error("MODEL_FITTED_STATE_MISMATCH", "selected_observation_count")
    factor_states = state.ordered_factor_fit_states
    conditional = evidence.conditional_variance_series
    raw = evidence.raw_residual_series
    normalized = evidence.normalized_residual_series
    if not (len(factor_states) == len(conditional) == len(raw) == len(normalized) == len(factors)):
        raise _error("MODEL_FITTED_STATE_MISMATCH", "factor_components")

    expected_raw_columns: list[tuple[float, ...]] = []
    expected_normalized_columns: list[tuple[float, ...]] = []
    for factor_index, factor in enumerate(factors):
        fit_state = factor_states[factor_index]
        variance_series = conditional[factor_index]
        raw_series = raw[factor_index]
        normalized_series = normalized[factor_index]
        if (
            fit_state.risk_factor_id != factor
            or variance_series.model_id != descriptor.model_id
            or variance_series.return_snapshot_id != request.return_snapshot_id
            or variance_series.risk_factor_id != factor
            or variance_series.selected_specification is not fit_state.selected_specification
            or variance_series.omega != fit_state.omega
            or variance_series.alpha != fit_state.alpha
            or variance_series.gamma != fit_state.gamma
            or variance_series.beta != fit_state.beta
            or variance_series.presample_variance != fit_state.presample_variance
            or variance_series.one_step_forecast_variance != fit_state.one_step_forecast_variance
            or fit_state.persistence != fit_state.alpha + fit_state.beta + fit_state.gamma / 2.0
            or fit_state.residual_diagnostics.residual_observation_count != len(dates)
            or fit_state.residual_diagnostics.persistence != fit_state.persistence
            or fit_state.conditional_variance_series_id
            != variance_series.conditional_variance_series_id
        ):
            raise _error("MODEL_FITTED_STATE_MISMATCH", "conditional_variance_series")
        if len(variance_series.ordered_points) != len(dates):
            raise _error("MODEL_FIT_SOURCE_LINEAGE_MISMATCH", "conditional_variance_series")
        for row_index, variance_source_point in enumerate(variance_series.ordered_points):
            if (
                variance_source_point.source_session != dates[row_index]
                or variance_source_point.source_schedule_index != schedule_indices[row_index]
                or variance_source_point.source_return_id != return_ids[row_index][factor_index]
                or variance_source_point.return_value
                != request.return_matrix[row_index][factor_index]
            ):
                raise _error(
                    "MODEL_FIT_SOURCE_LINEAGE_MISMATCH",
                    "conditional_variance_series",
                )

        if (
            raw_series.model_id != descriptor.model_id
            or raw_series.return_snapshot_id != request.return_snapshot_id
            or raw_series.risk_factor_id != factor
            or raw_series.conditional_variance_series_id
            != variance_series.conditional_variance_series_id
            or fit_state.raw_residual_series_id != raw_series.raw_residual_series_id
            or len(raw_series.ordered_points) != len(dates)
        ):
            raise _error("MODEL_FITTED_STATE_MISMATCH", "raw_residual_series")
        raw_column_values: list[float] = []
        for row_index, residual_point in enumerate(raw_series.ordered_points):
            variance_point = variance_series.ordered_points[row_index]
            expected_raw = variance_point.return_value / math.sqrt(
                variance_point.conditional_variance
            )
            if (
                residual_point.source_session != variance_point.source_session
                or residual_point.source_schedule_index != variance_point.source_schedule_index
                or residual_point.source_return_id != variance_point.source_return_id
                or residual_point.raw_standardized_residual != expected_raw
            ):
                raise _error("MODEL_FIT_SOURCE_LINEAGE_MISMATCH", "raw_residual_series")
            raw_column_values.append(expected_raw)
        checked_raw = tuple(raw_column_values)
        expected_raw_columns.append(checked_raw)

        mean = math.fsum(checked_raw) / len(checked_raw)
        if len(checked_raw) < 2:
            raise _error("MODEL_FITTED_STATE_INVALID", "normalization_observation_count")
        sample_variance = math.fsum((value - mean) ** 2 for value in checked_raw) / (
            len(checked_raw) - 1
        )
        if not math.isfinite(sample_variance) or sample_variance <= 0.0:
            raise _error("MODEL_FITTED_STATE_INVALID", "normalization_sample_sd")
        sample_sd = math.sqrt(sample_variance)
        expected_normalized = tuple((value - mean) / sample_sd for value in checked_raw)
        post_mean = math.fsum(expected_normalized) / len(expected_normalized)
        post_variance = math.fsum((value - post_mean) ** 2 for value in expected_normalized) / (
            len(expected_normalized) - 1
        )
        mean_residual = abs(post_mean)
        variance_residual = abs(post_variance - 1.0)
        if mean_residual > 1e-12 or variance_residual > 1e-12:
            raise _error("MODEL_FITTED_STATE_INVALID", "normalization_reconciliation")
        expected_normalized_columns.append(expected_normalized)
        if (
            normalized_series.model_id != descriptor.model_id
            or normalized_series.return_snapshot_id != request.return_snapshot_id
            or normalized_series.risk_factor_id != factor
            or normalized_series.raw_residual_series_id != raw_series.raw_residual_series_id
            or normalized_series.normalization_mean != mean
            or normalized_series.normalization_sample_sd != sample_sd
            or fit_state.normalized_residual_series_id
            != normalized_series.normalized_residual_series_id
            or len(normalized_series.ordered_points) != len(dates)
        ):
            raise _error("MODEL_FITTED_STATE_MISMATCH", "normalized_residual_series")
        for row_index, normalized_point in enumerate(normalized_series.ordered_points):
            if (
                normalized_point.source_session != dates[row_index]
                or normalized_point.source_schedule_index != schedule_indices[row_index]
                or normalized_point.normalized_residual != expected_normalized[row_index]
            ):
                raise _error(
                    "MODEL_FIT_SOURCE_LINEAGE_MISMATCH",
                    "normalized_residual_series",
                )
        column = state.aligned_residual_state.ordered_column_states[factor_index]
        if (
            column.risk_factor_id != factor
            or column.raw_residual_series_id != raw_series.raw_residual_series_id
            or column.normalized_residual_series_id
            != normalized_series.normalized_residual_series_id
            or column.normalization_mean != mean
            or column.normalization_sample_sd != sample_sd
            or column.post_normalization_mean != post_mean
            or column.post_normalization_sample_variance != post_variance
            or column.mean_reconciliation_residual != mean_residual
            or column.variance_reconciliation_residual != variance_residual
        ):
            raise _error("MODEL_FITTED_STATE_MISMATCH", "aligned_residual_column")

    raw_matrix = evidence.raw_residual_matrix
    normalized_rows = evidence.normalized_residual_rows
    normalized_matrix = evidence.normalized_residual_matrix
    if (
        raw_matrix.model_id != descriptor.model_id
        or raw_matrix.return_snapshot_id != request.return_snapshot_id
        or raw_matrix.ordered_risk_factor_ids != factors
        or raw_matrix.ordered_raw_residual_series_ids
        != tuple(item.raw_residual_series_id for item in raw)
        or len(raw_matrix.ordered_rows) != len(dates)
        or len(normalized_rows) != len(dates)
        or normalized_matrix.model_id != descriptor.model_id
        or normalized_matrix.return_snapshot_id != request.return_snapshot_id
        or normalized_matrix.raw_residual_matrix_id != raw_matrix.raw_residual_matrix_id
        or normalized_matrix.ordered_risk_factor_ids != factors
        or normalized_matrix.ordered_normalized_residual_series_ids
        != tuple(item.normalized_residual_series_id for item in normalized)
        or len(normalized_matrix.ordered_rows) != len(dates)
    ):
        raise _error("MODEL_FITTED_STATE_MISMATCH", "residual_matrices")
    for row_index, source_session in enumerate(dates):
        raw_row_values = tuple(column[row_index] for column in expected_raw_columns)
        normalized_values = tuple(column[row_index] for column in expected_normalized_columns)
        raw_row = raw_matrix.ordered_rows[row_index]
        normalized_row = normalized_rows[row_index]
        matrix_row = normalized_matrix.ordered_rows[row_index]
        if (
            raw_row.source_session != source_session
            or raw_row.source_schedule_index != schedule_indices[row_index]
            or raw_row.ordered_raw_standardized_residuals != raw_row_values
            or normalized_row.model_id != descriptor.model_id
            or normalized_row.return_snapshot_id != request.return_snapshot_id
            or normalized_row.source_session != source_session
            or normalized_row.source_schedule_index != schedule_indices[row_index]
            or normalized_row.ordered_risk_factor_ids != factors
            or normalized_row.ordered_normalized_residuals != normalized_values
            or matrix_row.source_session != source_session
            or matrix_row.source_schedule_index != schedule_indices[row_index]
            or matrix_row.source_row_id != normalized_row.normalized_residual_row_id
            or matrix_row.ordered_normalized_residuals != normalized_values
        ):
            raise _error("MODEL_FIT_SOURCE_LINEAGE_MISMATCH", "residual_matrix_row")

    aligned = state.aligned_residual_state
    if (
        aligned.return_snapshot_id != request.return_snapshot_id
        or aligned.ordered_risk_factor_ids != factors
        or aligned.pre_filter_observation_count != len(dates)
        or aligned.post_filter_observation_count != len(dates)
        or aligned.ordered_source_sessions != dates
        or aligned.ordered_source_schedule_indices != schedule_indices
        or aligned.ordered_exclusions
        or aligned.raw_residual_matrix_id != raw_matrix.raw_residual_matrix_id
        or aligned.normalized_residual_matrix_id != normalized_matrix.normalized_residual_matrix_id
    ):
        raise _error("MODEL_FITTED_STATE_MISMATCH", "aligned_residual_state")

    consecutive = len(schedule_indices) == 1250 and all(
        right == left + 1
        for left, right in zip(schedule_indices, schedule_indices[1:], strict=False)
    )
    expected_ten_session: tuple[TenSessionAvailability, str | None, tuple[date, ...]]
    if len(dates) < 1250:
        expected_ten_session = (
            TenSessionAvailability.FAILED,
            "TEN_SESSION_HISTORY_REQUIRES_1250_ROWS",
            (),
        )
    elif consecutive:
        expected_ten_session = (TenSessionAvailability.AVAILABLE, None, dates)
    else:
        expected_ten_session = (
            TenSessionAvailability.FAILED,
            "TEN_SESSION_HISTORY_NOT_CONSECUTIVE",
            (),
        )
    if (
        state.ten_session_availability is not expected_ten_session[0]
        or state.ten_session_reason_code != expected_ten_session[1]
        or state.ten_session_source_session_ids != expected_ten_session[2]
    ):
        raise _error("MODEL_FITTED_STATE_MISMATCH", "ten_session_eligibility")


@dataclass(frozen=True, slots=True, init=False)
class FittedModel:
    """A complete immutable fit; failed or partial fits cannot instantiate it."""

    descriptor: ModelDescriptor
    fit_request: ModelFitRequest
    fitted_state: FittedState
    fitted_model_id: str

    def __init__(
        self,
        *,
        descriptor: object,
        fit_request: object,
        fitted_state: object,
    ) -> None:
        if type(descriptor) is not ModelDescriptor or type(fit_request) is not ModelFitRequest:
            raise _error("MODEL_FITTED_STATE_INVALID", "fit_lineage")
        validate_fit_request(descriptor, fit_request)
        if descriptor.model_family is ModelFamily.DELTA_NORMAL:
            if type(fitted_state) is not DeltaNormalCovarianceState:
                raise _error("MODEL_FITTED_STATE_INVALID", "fitted_state")
            if fitted_state.observation_count != len(
                fit_request.selected_return_dates
            ) or fitted_state.factor_count != len(fit_request.ordered_risk_factor_ids):
                raise _error("MODEL_FITTED_STATE_MISMATCH", "covariance_dimensions")
        elif descriptor.model_family is ModelFamily.HISTORICAL_SIMULATION:
            if descriptor.model_semantic_version == "1.0.0":
                if type(fitted_state) is not HistoricalWindowState:
                    raise _error("MODEL_FITTED_STATE_INVALID", "fitted_state")
                if (
                    fitted_state.ordered_selected_end_session_dates
                    != fit_request.selected_return_dates
                    or fitted_state.return_snapshot_id != fit_request.return_snapshot_id
                ):
                    raise _error("MODEL_FITTED_STATE_MISMATCH", "historical_window")
            else:
                if type(fitted_state) is not HistoricalMultiHorizonState:
                    raise _error("MODEL_FITTED_STATE_INVALID", "fitted_state")
                if (
                    fitted_state.ordered_selected_end_session_dates
                    != fit_request.selected_return_dates
                    or fitted_state.return_snapshot_id != fit_request.return_snapshot_id
                ):
                    raise _error("MODEL_FITTED_STATE_MISMATCH", "historical_window")
        elif descriptor.model_family is ModelFamily.FILTERED_HISTORICAL_SIMULATION:
            if type(fitted_state) is not FilteredHistoricalState:
                raise _error("MODEL_FITTED_STATE_INVALID", "fitted_state")
            _validate_filtered_historical_construction(descriptor, fit_request, fitted_state)
            if (
                fitted_state.return_snapshot_id != fit_request.return_snapshot_id
                or fitted_state.aligned_residual_state.ordered_source_sessions
                != fit_request.selected_return_dates
                or fitted_state.aligned_residual_state.ordered_risk_factor_ids
                != fit_request.ordered_risk_factor_ids
                or fitted_state.symmetric_fallback_enabled
                != descriptor.configuration_payload()["symmetric_fallback_enabled"]
            ):
                raise _error("MODEL_FITTED_STATE_MISMATCH", "filtered_historical")
        elif descriptor.model_family is ModelFamily.STUDENT_T:
            if type(fitted_state) is not StudentTFittedState:
                raise _error("MODEL_FITTED_STATE_INVALID", "fitted_state")
            objective_profile = fitted_state._objective_profile
            if (
                fitted_state.return_snapshot_id != fit_request.return_snapshot_id
                or fitted_state.ordered_risk_factor_ids != fit_request.ordered_risk_factor_ids
                or fitted_state.covariance_estimate.estimation.observation_count
                != len(fit_request.selected_return_dates)
                or type(objective_profile) is not StudentTObjectiveProfile
                or objective_profile.model_id != descriptor.model_id
            ):
                raise _error("MODEL_FITTED_STATE_MISMATCH", "student_t")
        else:
            raise _error("MODEL_CAPABILITY_NOT_EXECUTABLE_IN_M3", "model_family")
        object.__setattr__(self, "descriptor", descriptor)
        object.__setattr__(self, "fit_request", fit_request)
        object.__setattr__(self, "fitted_state", fitted_state)
        object.__setattr__(
            self,
            "fitted_model_id",
            _content_id("fitted-model-sha256-", self.identity_payload()),
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "code_source_id": self.fit_request.code_source_id,
            "fit_algorithm_id": self.descriptor.fit_algorithm_id,
            "fit_as_of": self.fit_request.forecast_as_of,
            "fitted_model_identity_schema_version": FITTED_MODEL_IDENTITY_SCHEMA_VERSION,
            "fitted_state": self.fitted_state.canonical_payload(),
            "forecast_session": self.fit_request.forecast_session,
            "model_configuration_id": self.descriptor.model_configuration_id,
            "model_id": self.descriptor.model_id,
            "numerical_execution_profile_id": (self.fit_request.numerical_execution_profile_id),
            "ordered_risk_factor_ids": list(self.fit_request.ordered_risk_factor_ids),
            "return_snapshot_id": self.fit_request.return_snapshot_id,
            "selected_observation_count": len(self.fit_request.selected_return_dates),
            "selected_return_end_session": self.fit_request.selected_return_dates[-1],
            "selected_return_start_session": self.fit_request.selected_return_dates[0],
            "source_market_snapshot_id": self.fit_request.source_market_snapshot_id,
        }


@dataclass(frozen=True, slots=True, init=False)
class ModelEvaluationRequest:
    """Immutable request whose capability-specific fields are explicit, never absent."""

    child_calculation_id: str
    fitted_model_id: str
    evaluation_method: EvaluationMethod
    horizon: Horizon
    requested_var_confidences: tuple[float, ...]
    requested_es_confidences: tuple[float, ...]
    ordered_risk_factor_ids: tuple[str, ...]
    requested_output: OutputDiscriminant
    storage_profile: StorageProfile
    requested_scenario_count: int | None
    scenario_profile: ScenarioProfile | None
    semantic_stream_identity: CanonicalObject | None
    analytical_exposure: AnalyticalExposureInput | None

    def __init__(
        self,
        *,
        child_calculation_id: object,
        fitted_model_id: object,
        evaluation_method: object,
        horizon: object,
        requested_var_confidences: object,
        requested_es_confidences: object,
        ordered_risk_factor_ids: object,
        requested_output: object,
        storage_profile: object,
        requested_scenario_count: object = None,
        scenario_profile: object = None,
        semantic_stream_identity: object = None,
        analytical_exposure: object = None,
    ) -> None:
        if type(evaluation_method) is not EvaluationMethod:
            raise _error("MODEL_EVALUATION_METHOD_INVALID", "evaluation_method")
        if type(horizon) is not Horizon:
            raise _error("MODEL_EVALUATION_HORIZON_INVALID", "horizon")
        if type(requested_output) is not OutputDiscriminant:
            raise _error("MODEL_EVALUATION_OUTPUT_INVALID", "requested_output")
        if type(storage_profile) is not StorageProfile:
            raise _error("MODEL_EVALUATION_STORAGE_INVALID", "storage_profile")
        if (
            type(requested_var_confidences) is not tuple
            or any(type(value) is not float for value in requested_var_confidences)
            or type(requested_es_confidences) is not tuple
            or any(type(value) is not float for value in requested_es_confidences)
        ):
            raise _error("MODEL_EVALUATION_CONFIDENCE_INVALID", "confidence_levels")
        object.__setattr__(
            self,
            "child_calculation_id",
            _pattern_id(
                child_calculation_id,
                _SHA256_ID,
                code="MODEL_EVALUATION_LINEAGE_INVALID",
                field="child_calculation_id",
            ),
        )
        object.__setattr__(
            self,
            "fitted_model_id",
            _pattern_id(
                fitted_model_id,
                _FITTED_MODEL_ID,
                code="MODEL_EVALUATION_LINEAGE_INVALID",
                field="fitted_model_id",
            ),
        )
        object.__setattr__(self, "evaluation_method", evaluation_method)
        object.__setattr__(self, "horizon", horizon)
        object.__setattr__(self, "requested_var_confidences", requested_var_confidences)
        object.__setattr__(self, "requested_es_confidences", requested_es_confidences)
        object.__setattr__(
            self,
            "ordered_risk_factor_ids",
            _identifiers(ordered_risk_factor_ids, field="ordered_risk_factor_ids"),
        )
        object.__setattr__(self, "requested_output", requested_output)
        object.__setattr__(self, "storage_profile", storage_profile)
        if requested_scenario_count is not None and (
            type(requested_scenario_count) is not int or requested_scenario_count <= 0
        ):
            raise _error("MODEL_EVALUATION_SCENARIO_COUNT_INVALID", "requested_scenario_count")
        if scenario_profile is not None and type(scenario_profile) is not ScenarioProfile:
            raise _error("MODEL_EVALUATION_SCENARIO_PROFILE_INVALID", "scenario_profile")
        object.__setattr__(self, "requested_scenario_count", requested_scenario_count)
        object.__setattr__(self, "scenario_profile", scenario_profile)
        object.__setattr__(
            self,
            "semantic_stream_identity",
            None
            if semantic_stream_identity is None
            else (
                semantic_stream_identity
                if type(semantic_stream_identity) is CanonicalObject
                else CanonicalObject(semantic_stream_identity)
            ),
        )
        object.__setattr__(
            self,
            "analytical_exposure",
            None if analytical_exposure is None else analytical_exposure,
        )
        if (
            analytical_exposure is not None
            and type(analytical_exposure) is not AnalyticalExposureInput
        ):
            raise _error("MODEL_EVALUATION_EXPOSURE_INVALID", "analytical_exposure")


def _scenario_profile_count_valid(profile: ScenarioProfile, count: int) -> bool:
    if profile is ScenarioProfile.DEVELOPMENT:
        return count == 10_000
    if profile is ScenarioProfile.DAILY_FINAL:
        return count == 100_000
    return count >= 1_000_000


def validate_evaluation_request(
    descriptor: ModelDescriptor,
    fitted_model: FittedModel,
    request: ModelEvaluationRequest,
) -> EvaluationCapability:
    """Validate exact lineage, capability membership, and field applicability."""

    if (
        type(descriptor) is not ModelDescriptor
        or type(fitted_model) is not FittedModel
        or type(request) is not ModelEvaluationRequest
    ):
        raise _error("MODEL_EVALUATION_REQUEST_INVALID", "request")
    if descriptor != fitted_model.descriptor:
        raise _error("MODEL_EVALUATION_LINEAGE_MISMATCH", "descriptor")
    if request.fitted_model_id != fitted_model.fitted_model_id:
        raise _error("MODEL_EVALUATION_LINEAGE_MISMATCH", "fitted_model_id")
    if request.ordered_risk_factor_ids != fitted_model.fit_request.ordered_risk_factor_ids:
        raise _error("MODEL_EVALUATION_LINEAGE_MISMATCH", "ordered_risk_factor_ids")
    if (
        descriptor.model_identity_schema_version == MODEL_IDENTITY_SCHEMA_VERSION
        and request.horizon is not Horizon.ONE_US_SESSION
    ):
        raise _error("MODEL_CAPABILITY_NOT_EXECUTABLE_IN_M3", "horizon")
    expected_var = (
        ONE_SESSION_VAR_CONFIDENCES
        if request.horizon is Horizon.ONE_US_SESSION
        else TEN_SESSION_VAR_CONFIDENCES
    )
    expected_es = (
        ONE_SESSION_ES_CONFIDENCES
        if request.horizon is Horizon.ONE_US_SESSION
        else TEN_SESSION_ES_CONFIDENCES
    )
    if (
        request.requested_var_confidences != expected_var
        or request.requested_es_confidences != expected_es
    ):
        code = (
            "MODEL_EVALUATION_CONFIDENCE_UNSUPPORTED"
            if descriptor.model_identity_schema_version == MODEL_IDENTITY_SCHEMA_VERSION_V2
            else "MODEL_EVALUATION_CONFIDENCE_INVALID"
        )
        raise _error(code, "confidence_levels")
    capability = next(
        (
            row
            for row in descriptor.supported_evaluation_capabilities
            if row.evaluation_method is request.evaluation_method
            and (row.horizon is None or row.horizon is request.horizon)
        ),
        None,
    )
    if capability is None:
        code = (
            "MODEL_EVALUATION_HORIZON_UNSUPPORTED"
            if descriptor.model_identity_schema_version == MODEL_IDENTITY_SCHEMA_VERSION_V2
            else "MODEL_CAPABILITY_NOT_EXECUTABLE_IN_M3"
        )
        raise _error(code, "evaluation_method_horizon")
    if capability.horizon is None and request.horizon is not Horizon.ONE_US_SESSION:
        raise _error("MODEL_CAPABILITY_NOT_EXECUTABLE_IN_M3", "horizon")
    if request.requested_output is not capability.output_discriminant:
        raise _error("MODEL_EVALUATION_OUTPUT_INVALID", "requested_output")

    if request.evaluation_method in {
        EvaluationMethod.ANALYTICAL,
        EvaluationMethod.ANALYTICAL_DELTA_T,
    }:
        if any(
            value is not None
            for value in (
                request.requested_scenario_count,
                request.scenario_profile,
                request.semantic_stream_identity,
            )
        ):
            raise _error("MODEL_EVALUATION_FIELD_INAPPLICABLE", "scenario_or_stream")
        if request.analytical_exposure is None:
            raise _error("MODEL_EVALUATION_EXPOSURE_REQUIRED", "analytical_exposure")
    elif request.evaluation_method is EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION:
        if (
            request.requested_scenario_count is None
            or request.scenario_profile is None
            or request.semantic_stream_identity is None
        ):
            raise _error("MODEL_EVALUATION_SCENARIO_INPUT_REQUIRED", "scenario_or_stream")
        if not _scenario_profile_count_valid(
            request.scenario_profile, request.requested_scenario_count
        ):
            raise _error("MODEL_EVALUATION_SCENARIO_PROFILE_INVALID", "scenario_profile")
        if request.analytical_exposure is not None:
            raise _error("MODEL_EVALUATION_FIELD_INAPPLICABLE", "analytical_exposure")
    elif request.evaluation_method in {
        EvaluationMethod.EMPIRICAL_HISTORICAL,
        EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
        EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
        EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
    }:
        if any(
            value is not None
            for value in (
                request.requested_scenario_count,
                request.scenario_profile,
                request.semantic_stream_identity,
                request.analytical_exposure,
            )
        ):
            raise _error("MODEL_EVALUATION_FIELD_INAPPLICABLE", "scenario_or_stream")
    else:
        raise _error("MODEL_METHOD_HORIZON_NOT_SUPPORTED", "evaluation_method")
    return capability


@dataclass(frozen=True, slots=True, init=False)
class ModelDiagnostics:
    """Immutable common/model-specific diagnostic payload and references."""

    payload: CanonicalObject
    references: tuple[str, ...]

    def __init__(self, *, payload: object, references: object = ()) -> None:
        if type(references) is not tuple:
            raise _error("MODEL_DIAGNOSTICS_INVALID", "references")
        checked = tuple(_identifier(item, field="references") for item in references)
        if len(set(checked)) != len(checked) or checked != tuple(sorted(checked)):
            raise _error("MODEL_DIAGNOSTICS_INVALID", "references")
        object.__setattr__(
            self,
            "payload",
            payload if type(payload) is CanonicalObject else CanonicalObject(payload),
        )
        object.__setattr__(self, "references", checked)


_Value = TypeVar("_Value")


@dataclass(frozen=True, slots=True, init=False)
class AvailabilityEnvelope(Generic[_Value]):
    """Exhaustive capability-aware value availability; absence is never state."""

    state: ResultAvailability
    value: _Value | None
    lineage: CanonicalObject | None
    reason_code: FindingCode | None
    request_reference: str | None
    error_code: FailureCode | None
    diagnostic_reference: str | None

    def __init__(
        self,
        *,
        state: object,
        value: _Value | None = None,
        lineage: object = None,
        reason_code: object = None,
        request_reference: object = None,
        error_code: object = None,
        diagnostic_reference: object = None,
    ) -> None:
        if type(state) is not ResultAvailability:
            raise _error("RESULT_AVAILABILITY_INVALID", "state")
        checked_lineage = (
            None
            if lineage is None
            else lineage
            if type(lineage) is CanonicalObject
            else CanonicalObject(lineage)
        )
        checked_request = (
            None
            if request_reference is None
            else _identifier(request_reference, field="request_reference")
        )
        checked_diagnostic = (
            None
            if diagnostic_reference is None
            else _identifier(diagnostic_reference, field="diagnostic_reference")
        )
        if state is ResultAvailability.AVAILABLE:
            valid = (
                value is not None
                and checked_lineage is not None
                and reason_code is None
                and checked_request is None
                and error_code is None
                and checked_diagnostic is None
            )
        elif state is ResultAvailability.NOT_APPLICABLE:
            valid = (
                value is None
                and checked_lineage is None
                and type(reason_code) is FindingCode
                and checked_request is None
                and error_code is None
                and checked_diagnostic is None
            )
        elif state is ResultAvailability.NOT_REQUESTED:
            valid = (
                value is None
                and checked_lineage is None
                and reason_code is None
                and checked_request is not None
                and error_code is None
                and checked_diagnostic is None
            )
        else:
            valid = (
                value is None
                and checked_lineage is None
                and reason_code is None
                and checked_request is None
                and type(error_code) is FailureCode
                and checked_diagnostic is not None
            )
        if not valid:
            raise _error("RESULT_AVAILABILITY_INVALID", "payload")
        object.__setattr__(self, "state", state)
        object.__setattr__(self, "value", value)
        object.__setattr__(self, "lineage", checked_lineage)
        object.__setattr__(self, "reason_code", reason_code)
        object.__setattr__(self, "request_reference", checked_request)
        object.__setattr__(self, "error_code", error_code)
        object.__setattr__(self, "diagnostic_reference", checked_diagnostic)


@dataclass(frozen=True, slots=True)
class ScenarioModelOutput:
    """Model-owned joint return scenarios only; valuation and P&L are absent."""

    fitted_model_id: str
    evaluation_method: EvaluationMethod
    horizon: Horizon
    ordered_risk_factor_ids: tuple[str, ...]
    scenario_payload: CanonicalObject
    stream_lineage: AvailabilityEnvelope[CanonicalObject]
    diagnostics: ModelDiagnostics

    def __post_init__(self) -> None:
        _pattern_id(
            self.fitted_model_id,
            _FITTED_MODEL_ID,
            code="MODEL_OUTPUT_INVALID",
            field="fitted_model_id",
        )
        accepted_horizons = {
            EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION: Horizon.ONE_US_SESSION,
            EvaluationMethod.EMPIRICAL_HISTORICAL: Horizon.ONE_US_SESSION,
            EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL: Horizon.TEN_US_SESSIONS,
            EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D: Horizon.ONE_US_SESSION,
            EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D: (
                Horizon.TEN_US_SESSIONS
            ),
        }
        if self.evaluation_method not in accepted_horizons:
            raise _error("MODEL_OUTPUT_INVALID", "evaluation_method")
        if self.horizon is not accepted_horizons[self.evaluation_method]:
            raise _error("MODEL_EVALUATION_HORIZON_UNSUPPORTED", "horizon")
        _identifiers(self.ordered_risk_factor_ids, field="ordered_risk_factor_ids")
        if (
            type(self.scenario_payload) is not CanonicalObject
            or type(self.stream_lineage) is not AvailabilityEnvelope
            or type(self.diagnostics) is not ModelDiagnostics
        ):
            raise _error("MODEL_OUTPUT_INVALID", "payload")
        expected_stream_state = (
            ResultAvailability.AVAILABLE
            if self.evaluation_method is EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION
            else ResultAvailability.NOT_APPLICABLE
        )
        if self.stream_lineage.state is not expected_stream_state:
            raise _error("MODEL_OUTPUT_INVALID", "stream_lineage")


@dataclass(frozen=True, slots=True)
class AnalyticalRiskOutput:
    """Model-owned analytical risk payload with explicit scenario inapplicability."""

    fitted_model_id: str
    evaluation_method: EvaluationMethod
    horizon: Horizon
    exposure_input_hash: str
    analytical_payload: CanonicalObject
    scenario_availability: AvailabilityEnvelope[CanonicalObject]
    diagnostics: ModelDiagnostics

    def __post_init__(self) -> None:
        _pattern_id(
            self.fitted_model_id,
            _FITTED_MODEL_ID,
            code="MODEL_OUTPUT_INVALID",
            field="fitted_model_id",
        )
        _pattern_id(
            self.exposure_input_hash,
            _SHA256_ID,
            code="MODEL_OUTPUT_INVALID",
            field="exposure_input_hash",
        )
        if self.evaluation_method not in {
            EvaluationMethod.ANALYTICAL,
            EvaluationMethod.ANALYTICAL_DELTA_T,
        }:
            raise _error("MODEL_OUTPUT_INVALID", "evaluation_method")
        if self.horizon is not Horizon.ONE_US_SESSION:
            code = (
                "MODEL_EVALUATION_HORIZON_UNSUPPORTED"
                if self.evaluation_method is EvaluationMethod.ANALYTICAL_DELTA_T
                else "MODEL_CAPABILITY_NOT_EXECUTABLE_IN_M3"
            )
            raise _error(code, "horizon")
        if (
            type(self.analytical_payload) is not CanonicalObject
            or type(self.scenario_availability) is not AvailabilityEnvelope
            or type(self.diagnostics) is not ModelDiagnostics
            or self.scenario_availability.state is not ResultAvailability.NOT_APPLICABLE
        ):
            raise _error("MODEL_OUTPUT_INVALID", "payload")


ModelEvaluationOutput = ScenarioModelOutput | AnalyticalRiskOutput


def _findings(value: object) -> tuple[ControlFinding, ...]:
    if type(value) is not tuple or any(type(item) is not ControlFinding for item in value):
        raise _error("MODEL_OUTCOME_FINDINGS_INVALID", "findings")
    return cast(tuple[ControlFinding, ...], value)


def _validate_outcome_findings(
    *,
    completed_with_warnings: bool,
    failed: bool,
    findings: tuple[ControlFinding, ...],
) -> None:
    has_warning = any(item.severity is FindingSeverity.WARNING for item in findings)
    has_unresolved_error = any(
        item.severity is FindingSeverity.ERROR and item.disposition is FindingDisposition.UNRESOLVED
        for item in findings
    )
    if failed:
        valid = has_unresolved_error
    elif completed_with_warnings:
        valid = has_warning and not has_unresolved_error
    else:
        valid = not has_warning and not has_unresolved_error
    if not valid:
        raise _error("MODEL_OUTCOME_FINDINGS_INCONSISTENT", "findings")


@dataclass(frozen=True, slots=True, init=False)
class ModelFitOutcome:
    """Exhaustive fit outcome with strict complete/failure payload exclusivity."""

    status: FitOutcomeStatus
    fitted_model: FittedModel | None
    findings: tuple[ControlFinding, ...]
    diagnostics: ModelDiagnostics

    def __init__(
        self,
        *,
        status: object,
        fitted_model: object,
        findings: object,
        diagnostics: object,
    ) -> None:
        if type(status) is not FitOutcomeStatus or type(diagnostics) is not ModelDiagnostics:
            raise _error("MODEL_FIT_OUTCOME_INVALID", "outcome")
        checked_findings = _findings(findings)
        failed = status is FitOutcomeStatus.FIT_FAILED
        if failed == (fitted_model is not None) or (
            fitted_model is not None and type(fitted_model) is not FittedModel
        ):
            raise _error("MODEL_FIT_OUTCOME_INVALID", "fitted_model")
        _validate_outcome_findings(
            completed_with_warnings=status is FitOutcomeStatus.FIT_COMPLETED_WITH_WARNINGS,
            failed=failed,
            findings=checked_findings,
        )
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "fitted_model", fitted_model)
        object.__setattr__(self, "findings", checked_findings)
        object.__setattr__(self, "diagnostics", diagnostics)


@dataclass(frozen=True, slots=True, init=False)
class ModelEvaluationOutcome:
    """Exhaustive evaluation outcome with one success union or no success payload."""

    status: EvaluationOutcomeStatus
    output: ModelEvaluationOutput | None
    findings: tuple[ControlFinding, ...]
    diagnostics: ModelDiagnostics

    def __init__(
        self,
        *,
        status: object,
        output: object,
        findings: object,
        diagnostics: object,
    ) -> None:
        if type(status) is not EvaluationOutcomeStatus or type(diagnostics) is not ModelDiagnostics:
            raise _error("MODEL_EVALUATION_OUTCOME_INVALID", "outcome")
        checked_findings = _findings(findings)
        failed = status is EvaluationOutcomeStatus.EVALUATION_FAILED
        valid_output = type(output) in {ScenarioModelOutput, AnalyticalRiskOutput}
        if failed == (output is not None) or (output is not None and not valid_output):
            raise _error("MODEL_EVALUATION_OUTCOME_INVALID", "output")
        _validate_outcome_findings(
            completed_with_warnings=(
                status is EvaluationOutcomeStatus.EVALUATION_COMPLETED_WITH_WARNINGS
            ),
            failed=failed,
            findings=checked_findings,
        )
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "output", output)
        object.__setattr__(self, "findings", checked_findings)
        object.__setattr__(self, "diagnostics", diagnostics)


@dataclass(frozen=True, slots=True)
class ModelEvaluationResultKey:
    model_id: str
    evaluation_method: EvaluationMethod

    def __post_init__(self) -> None:
        _pattern_id(self.model_id, _MODEL_ID, code="MODEL_ID_INVALID", field="model_id")
        if type(self.evaluation_method) is not EvaluationMethod:
            raise _error("MODEL_EVALUATION_METHOD_INVALID", "evaluation_method")


def validate_unique_evaluation_pairs(
    rows: Iterable[ModelEvaluationResultKey],
) -> tuple[ModelEvaluationResultKey, ...]:
    """Reject a duplicate calculation result key instead of overwriting it."""

    checked = tuple(rows)
    if any(type(row) is not ModelEvaluationResultKey for row in checked):
        raise _error("MODEL_RESULT_KEY_INVALID", "rows")
    keys = {(row.model_id, row.evaluation_method) for row in checked}
    if len(keys) != len(checked):
        raise _error("MODEL_RESULT_DUPLICATE", "model_id_evaluation_method")
    return checked


@runtime_checkable
class MarketModel(Protocol):
    """The exact five-operation model boundary."""

    def descriptor(self) -> ModelDescriptor: ...

    def capabilities(self) -> tuple[EvaluationCapability, ...]: ...

    def fit(self, request: ModelFitRequest) -> ModelFitOutcome: ...

    def evaluate(
        self,
        fitted_model: FittedModel,
        request: ModelEvaluationRequest,
        random_stream: object | None,
    ) -> ModelEvaluationOutcome: ...

    def diagnostics(self, fitted_model: FittedModel) -> ModelDiagnostics: ...
