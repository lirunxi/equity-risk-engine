"""Closed internal market-model protocol and D118 content identities.

This module defines contract records only. It owns no fitting, scenario generation,
valuation, portfolio P&L, persistence, reporting, provider, or user-interface behavior.
"""

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from hashlib import sha256
from typing import Generic, Protocol, TypeVar, cast, runtime_checkable

from equity_risk_engine.domain.canonical import canonical_json_bytes
from equity_risk_engine.domain.findings import CanonicalObject, ControlFinding
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.market_time import to_utc_instant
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
    LedoitWolfCovarianceEstimate,
)
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput

MODEL_IDENTITY_SCHEMA_VERSION = "1.0"
FITTED_MODEL_IDENTITY_SCHEMA_VERSION = "1.0"
CONFIGURATION_SCHEMA_VERSION = "1.0"
DIAGNOSTICS_SCHEMA_VERSION = "1.0"

DELTA_NORMAL_COVARIANCE_FIT_ID = "DELTA_NORMAL_COVARIANCE_FIT_V1"
ANALYTICAL_DELTA_NORMAL_ID = "ANALYTICAL_DELTA_NORMAL_V1"
NORMAL_MONTE_CARLO_VALIDATION_ID = "NORMAL_MONTE_CARLO_VALIDATION_V1"
HISTORICAL_WINDOW_FIT_ID = "HISTORICAL_WINDOW_FIT_V1"
EMPIRICAL_HISTORICAL_ENUMERATION_ID = "EMPIRICAL_HISTORICAL_ENUMERATION_V1"
UNCHANGED_ROW_POLICY_ID = "UNCHANGED_ALIGNED_LOG_RETURN_ROWS_V1"
EQUAL_WEIGHT_POLICY_ID = "EQUAL_OBSERVED_DATE_WEIGHT_V1"

ONE_SESSION_VAR_CONFIDENCES = (0.95, 0.975, 0.99)
ONE_SESSION_ES_CONFIDENCES = (0.975, 0.99)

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


@dataclass(frozen=True, slots=True)
class EvaluationCapability:
    """One executable M3 family/method/output capability row."""

    evaluation_method: EvaluationMethod
    output_discriminant: OutputDiscriminant
    evaluation_algorithm_id: str
    stochastic: bool

    def __post_init__(self) -> None:
        accepted = {
            (
                EvaluationMethod.ANALYTICAL,
                OutputDiscriminant.ANALYTICAL_RISK,
                ANALYTICAL_DELTA_NORMAL_ID,
                False,
            ),
            (
                EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
                OutputDiscriminant.SCENARIO,
                NORMAL_MONTE_CARLO_VALIDATION_ID,
                True,
            ),
            (
                EvaluationMethod.EMPIRICAL_HISTORICAL,
                OutputDiscriminant.SCENARIO,
                EMPIRICAL_HISTORICAL_ENUMERATION_ID,
                False,
            ),
        }
        if (
            self.evaluation_method,
            self.output_discriminant,
            self.evaluation_algorithm_id,
            self.stochastic,
        ) not in accepted:
            raise _error("MODEL_CAPABILITY_NOT_EXECUTABLE_IN_M3", "capability")

    def identity_payload(self) -> dict[str, object]:
        return {
            "evaluation_algorithm_id": self.evaluation_algorithm_id,
            "evaluation_method": self.evaluation_method.value,
            "output_discriminant": self.output_discriminant.value,
        }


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

_M3_REGISTRY: dict[
    ModelFamily,
    tuple[str, str, str, tuple[EvaluationCapability, ...], dict[str, object]],
] = {
    ModelFamily.DELTA_NORMAL: (
        "delta-normal",
        "1.0.0",
        DELTA_NORMAL_COVARIANCE_FIT_ID,
        _DELTA_CAPABILITIES,
        {
            "configuration_schema_version": CONFIGURATION_SCHEMA_VERSION,
            "covariance_policy_id": LEDOIT_WOLF_SCALED_IDENTITY_ID,
            "matrix_health_policy_id": COVARIANCE_HEALTH_POLICY_ID,
        },
    ),
    ModelFamily.HISTORICAL_SIMULATION: (
        "historical-simulation",
        "1.0.0",
        HISTORICAL_WINDOW_FIT_ID,
        _HISTORICAL_CAPABILITIES,
        {
            "configuration_schema_version": CONFIGURATION_SCHEMA_VERSION,
            "historical_return_policy_id": UNCHANGED_ROW_POLICY_ID,
            "scenario_weight_policy_id": EQUAL_WEIGHT_POLICY_ID,
        },
    ),
}


@dataclass(frozen=True, slots=True, init=False)
class ModelDescriptor:
    """One exact configured M3 model identity and ordered capability registry."""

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

    def __init__(self, *, model_family: object, code_source_id: object) -> None:
        if type(model_family) is not ModelFamily:
            raise _error("MODEL_FAMILY_INVALID", "model_family")
        registry = _M3_REGISTRY.get(model_family)
        if registry is None:
            raise _error("MODEL_CAPABILITY_NOT_EXECUTABLE_IN_M3", "model_family")
        slug, semantic_version, fit_algorithm_id, capabilities, configuration = registry
        checked_code_source = _identifier(code_source_id, field="code_source_id")
        configuration_id = _content_id("config-sha256-", configuration)
        identity_payload = {
            "code_source_id": checked_code_source,
            "evaluation_capabilities": [row.identity_payload() for row in capabilities],
            "fit_algorithm_id": fit_algorithm_id,
            "model_configuration_id": configuration_id,
            "model_family": model_family.value,
            "model_identity_schema_version": MODEL_IDENTITY_SCHEMA_VERSION,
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
        object.__setattr__(self, "configuration_schema_version", CONFIGURATION_SCHEMA_VERSION)
        object.__setattr__(self, "diagnostics_schema_version", DIAGNOSTICS_SCHEMA_VERSION)

    def configuration_payload(self) -> dict[str, object]:
        return dict(_M3_REGISTRY[self.model_family][4])

    def identity_payload(self) -> dict[str, object]:
        return {
            "code_source_id": self.code_source_id,
            "evaluation_capabilities": [
                row.identity_payload() for row in self.supported_evaluation_capabilities
            ],
            "fit_algorithm_id": self.fit_algorithm_id,
            "model_configuration_id": self.model_configuration_id,
            "model_family": self.model_family.value,
            "model_identity_schema_version": MODEL_IDENTITY_SCHEMA_VERSION,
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
    ordered_risk_factor_ids: tuple[str, ...]
    return_matrix: tuple[tuple[float, ...], ...]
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
        ordered_risk_factor_ids: object,
        return_matrix: object,
        historical_mode: object,
        source_hashes: object,
        estimation_window_policy_id: object,
        data_quality_policy_id: object,
        model_configuration_id: object,
    ) -> None:
        dates = _dates(selected_return_dates, field="selected_return_dates")
        factors = _identifiers(ordered_risk_factor_ids, field="ordered_risk_factor_ids")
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
        object.__setattr__(self, "ordered_risk_factor_ids", factors)
        object.__setattr__(
            self,
            "return_matrix",
            _finite_matrix(return_matrix, row_count=len(dates), factor_count=len(factors)),
        )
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


FittedState = DeltaNormalCovarianceState | HistoricalWindowState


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
            if type(fitted_state) is not HistoricalWindowState:
                raise _error("MODEL_FITTED_STATE_INVALID", "fitted_state")
            if (
                fitted_state.ordered_selected_end_session_dates != fit_request.selected_return_dates
                or fitted_state.return_snapshot_id != fit_request.return_snapshot_id
            ):
                raise _error("MODEL_FITTED_STATE_MISMATCH", "historical_window")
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
    if request.horizon is not Horizon.ONE_US_SESSION:
        raise _error("MODEL_CAPABILITY_NOT_EXECUTABLE_IN_M3", "horizon")
    if (
        request.requested_var_confidences != ONE_SESSION_VAR_CONFIDENCES
        or request.requested_es_confidences != ONE_SESSION_ES_CONFIDENCES
    ):
        raise _error("MODEL_EVALUATION_CONFIDENCE_INVALID", "confidence_levels")
    capability = next(
        (
            row
            for row in descriptor.supported_evaluation_capabilities
            if row.evaluation_method is request.evaluation_method
        ),
        None,
    )
    if capability is None:
        raise _error("MODEL_CAPABILITY_NOT_EXECUTABLE_IN_M3", "evaluation_method")
    if request.requested_output is not capability.output_discriminant:
        raise _error("MODEL_EVALUATION_OUTPUT_INVALID", "requested_output")

    if request.evaluation_method is EvaluationMethod.ANALYTICAL:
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
    elif request.evaluation_method is EvaluationMethod.EMPIRICAL_HISTORICAL:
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
        raise _error("MODEL_CAPABILITY_NOT_EXECUTABLE_IN_M3", "evaluation_method")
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
        if self.evaluation_method not in {
            EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
            EvaluationMethod.EMPIRICAL_HISTORICAL,
        }:
            raise _error("MODEL_OUTPUT_INVALID", "evaluation_method")
        if self.horizon is not Horizon.ONE_US_SESSION:
            raise _error("MODEL_CAPABILITY_NOT_EXECUTABLE_IN_M3", "horizon")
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
    """Opaque M3-003 analytical payload boundary, completed by M3-004."""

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
        if self.evaluation_method is not EvaluationMethod.ANALYTICAL:
            raise _error("MODEL_OUTPUT_INVALID", "evaluation_method")
        if self.horizon is not Horizon.ONE_US_SESSION:
            raise _error("MODEL_CAPABILITY_NOT_EXECUTABLE_IN_M3", "horizon")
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
