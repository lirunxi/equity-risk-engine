"""Deterministic twenty-replication normal-MC market-state generation.

This module owns allocation, semantic stream planning, and joint log-return generation.
It deliberately has no knowledge of portfolios, marks, P&L, losses, or risk measures.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from typing import Final, cast

import numpy as np

from equity_risk_engine.domain.calculation import CALCULATION_SCHEMA_VERSION
from equity_risk_engine.domain.canonical import canonical_json, canonical_sha256_id
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.market_time import USEquitiesCalendar
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.models.contracts import (
    NORMAL_MONTE_CARLO_VALIDATION_ID,
    ONE_SESSION_ES_CONFIDENCES,
    ONE_SESSION_VAR_CONFIDENCES,
    DeltaNormalCovarianceState,
    EvaluationMethod,
    FittedModel,
    Horizon,
    ModelDescriptor,
    ModelEvaluationRequest,
    ModelFamily,
    OutputDiscriminant,
    ScenarioProfile,
    StorageProfile,
    StreamPurpose,
)
from equity_risk_engine.risk.covariance import CholeskyStatus
from equity_risk_engine.simulation.streams import (
    MAX_ROOT_SEED,
    NORMAL_DRAW_TRANSFORM_ORDER_ID,
    NORMAL_MC_REPLICATION_COUNT,
    SEMANTIC_SEEDSEQUENCE_STREAMS_ID,
    SEMANTIC_STREAM_SCHEMA_VERSION,
    SemanticStreamError,
    SemanticStreamEvidence,
    SemanticStreamKey,
    _draw_standard_normal_matrix,
    draw_standard_normals,
    replication_id,
    scenario_id,
)

NORMAL_MC_PRECISION_ALGORITHM_ID: Final = "REPLICATED_NORMAL_MC_PRECISION_V1"

_SHA256_ID: Final = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_MODEL_ID: Final = re.compile(r"^model-sha256-[0-9a-f]{64}$", re.ASCII)
_FITTED_MODEL_ID: Final = re.compile(r"^fitted-model-sha256-[0-9a-f]{64}$", re.ASCII)


class NormalMCError(ValueError):
    """Stable fail-closed normal-MC planning or generation error."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> NormalMCError:
    return NormalMCError(FailureCode(code), field=field)


def _identifier(value: object, *, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error("NORMAL_MC_LINEAGE_INVALID", field) from None


def _pattern(value: object, pattern: re.Pattern[str], *, field: str) -> str:
    if type(value) is not str or pattern.fullmatch(value) is None:
        raise _error("NORMAL_MC_LINEAGE_INVALID", field)
    return value


def _profile_count_valid(profile: ScenarioProfile, count: int) -> bool:
    if profile is ScenarioProfile.DEVELOPMENT:
        return count == 10_000
    if profile is ScenarioProfile.DAILY_FINAL:
        return count == 100_000
    return count >= 1_000_000


def allocate_normal_mc_scenarios(total_scenario_count: object) -> tuple[int, ...]:
    """Allocate the declared pooled total over exactly twenty replications."""

    if type(total_scenario_count) is not int or total_scenario_count < NORMAL_MC_REPLICATION_COUNT:
        raise _error("NORMAL_MC_SCENARIO_COUNT_INVALID", "total_scenario_count")
    base, remainder = divmod(total_scenario_count, NORMAL_MC_REPLICATION_COUNT)
    allocation = tuple(
        base + (1 if index < remainder else 0) for index in range(NORMAL_MC_REPLICATION_COUNT)
    )
    if len(allocation) != NORMAL_MC_REPLICATION_COUNT or sum(allocation) != total_scenario_count:
        raise _error("NORMAL_MC_ALLOCATION_INVALID", "replication_allocation")
    return allocation


@dataclass(frozen=True, slots=True)
class NormalMCReplicationPlan:
    """One deterministic replication allocation and its exact semantic child key."""

    replication_index: int
    replication_id: str
    scenario_count: int
    scenario_id_range: tuple[str, str]
    pooled_scenario_weight: float
    replication_scenario_weight: float
    semantic_key: SemanticStreamKey

    def canonical_payload(self) -> dict[str, object]:
        return {
            "pooled_scenario_weight": self.pooled_scenario_weight,
            "replication_id": self.replication_id,
            "replication_index": self.replication_index,
            "replication_scenario_weight": self.replication_scenario_weight,
            "scenario_count": self.scenario_count,
            "scenario_id_range": list(self.scenario_id_range),
            "semantic_key": self.semantic_key.canonical_payload(),
        }


@dataclass(frozen=True, slots=True, init=False)
class NormalMCStreamPlan:
    """Immutable request-bound plan from one explicit root seed to twenty streams."""

    root_seed: int
    model_id: str
    fitted_model_id: str
    model_configuration_id: str
    code_source_id: str
    numerical_execution_profile_id: str
    child_calculation_id: str
    forecast_session: date
    target_session: date
    storage_profile: StorageProfile
    scenario_profile: ScenarioProfile
    total_scenario_count: int
    ordered_risk_factor_ids: tuple[str, ...]
    replications: tuple[NormalMCReplicationPlan, ...]
    stream_plan_id: str

    def __init__(
        self,
        *,
        fitted_model: object,
        child_calculation_id: object,
        storage_profile: object,
        scenario_profile: object,
        total_scenario_count: object,
        root_seed: object,
    ) -> None:
        if type(fitted_model) is not FittedModel or (
            fitted_model.descriptor.model_family is not ModelFamily.DELTA_NORMAL
            or type(fitted_model.fitted_state) is not DeltaNormalCovarianceState
        ):
            raise _error("NORMAL_MC_FITTED_MODEL_INVALID", "fitted_model")
        if type(storage_profile) is not StorageProfile:
            raise _error("NORMAL_MC_REQUEST_IDENTITY_INVALID", "storage_profile")
        if type(scenario_profile) is not ScenarioProfile:
            raise _error("NORMAL_MC_SCENARIO_PROFILE_INVALID", "scenario_profile")
        if type(total_scenario_count) is not int or not _profile_count_valid(
            scenario_profile, total_scenario_count
        ):
            raise _error("NORMAL_MC_SCENARIO_PROFILE_INVALID", "total_scenario_count")
        if type(root_seed) is not int or not 0 <= root_seed <= MAX_ROOT_SEED:
            raise _error("NORMAL_MC_ROOT_SEED_INVALID", "root_seed")

        fit_request = fitted_model.fit_request
        descriptor = fitted_model.descriptor
        checked_child = _pattern(
            child_calculation_id,
            _SHA256_ID,
            field="child_calculation_id",
        )
        try:
            target_session = (
                USEquitiesCalendar().next_session(fit_request.forecast_session).session_date
            )
        except ValueError:
            raise _error("NORMAL_MC_FORECAST_SESSION_INVALID", "forecast_session") from None
        allocation = allocate_normal_mc_scenarios(total_scenario_count)
        pooled_weight = 1.0 / total_scenario_count
        if not math.isfinite(pooled_weight) or pooled_weight <= 0.0:
            raise _error("NORMAL_MC_WEIGHT_INVALID", "pooled_scenario_weight")

        replications: list[NormalMCReplicationPlan] = []
        for index, count in enumerate(allocation):
            key = SemanticStreamKey(
                calculation_schema_version=CALCULATION_SCHEMA_VERSION,
                child_calculation_id=checked_child,
                evaluation_method=EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
                forecast_session=fit_request.forecast_session,
                model_family=ModelFamily.DELTA_NORMAL,
                purpose=StreamPurpose.SCENARIO,
                replication_index=index,
                stream_schema_version=SEMANTIC_STREAM_SCHEMA_VERSION,
                target_session=target_session,
            )
            replication_weight = 1.0 / count
            if not math.isfinite(replication_weight) or replication_weight <= 0.0:
                raise _error("NORMAL_MC_WEIGHT_INVALID", "replication_scenario_weight")
            replications.append(
                NormalMCReplicationPlan(
                    replication_index=index,
                    replication_id=replication_id(index),
                    scenario_count=count,
                    scenario_id_range=(scenario_id(index, 0), scenario_id(index, count - 1)),
                    pooled_scenario_weight=pooled_weight,
                    replication_scenario_weight=replication_weight,
                    semantic_key=key,
                )
            )

        object.__setattr__(self, "root_seed", root_seed)
        object.__setattr__(
            self, "model_id", _pattern(descriptor.model_id, _MODEL_ID, field="model_id")
        )
        object.__setattr__(
            self,
            "fitted_model_id",
            _pattern(fitted_model.fitted_model_id, _FITTED_MODEL_ID, field="fitted_model_id"),
        )
        object.__setattr__(
            self,
            "model_configuration_id",
            _identifier(descriptor.model_configuration_id, field="model_configuration_id"),
        )
        object.__setattr__(
            self, "code_source_id", _identifier(descriptor.code_source_id, field="code_source_id")
        )
        object.__setattr__(
            self,
            "numerical_execution_profile_id",
            _identifier(
                fit_request.numerical_execution_profile_id,
                field="numerical_execution_profile_id",
            ),
        )
        object.__setattr__(self, "child_calculation_id", checked_child)
        object.__setattr__(self, "forecast_session", fit_request.forecast_session)
        object.__setattr__(self, "target_session", target_session)
        object.__setattr__(self, "storage_profile", storage_profile)
        object.__setattr__(self, "scenario_profile", scenario_profile)
        object.__setattr__(self, "total_scenario_count", total_scenario_count)
        object.__setattr__(self, "ordered_risk_factor_ids", fit_request.ordered_risk_factor_ids)
        object.__setattr__(self, "replications", tuple(replications))
        object.__setattr__(
            self,
            "stream_plan_id",
            canonical_sha256_id(self.identity_payload()),
        )

    def request_identity_payload(self) -> dict[str, object]:
        """Return the exact non-recursive evaluation-request identity bound by the plan."""

        return {
            "child_calculation_id": self.child_calculation_id,
            "evaluation_method": EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION.value,
            "fitted_model_id": self.fitted_model_id,
            "horizon": Horizon.ONE_US_SESSION.value,
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "requested_es_confidences": list(ONE_SESSION_ES_CONFIDENCES),
            "requested_output": OutputDiscriminant.SCENARIO.value,
            "requested_scenario_count": self.total_scenario_count,
            "requested_var_confidences": list(ONE_SESSION_VAR_CONFIDENCES),
            "scenario_profile": self.scenario_profile.value,
            "storage_profile": self.storage_profile.value,
        }

    def identity_payload(self) -> dict[str, object]:
        return {
            "code_source_id": self.code_source_id,
            "evaluation_algorithm_id": NORMAL_MONTE_CARLO_VALIDATION_ID,
            "fitted_model_id": self.fitted_model_id,
            "model_configuration_id": self.model_configuration_id,
            "model_id": self.model_id,
            "normal_transform_algorithm_id": NORMAL_DRAW_TRANSFORM_ORDER_ID,
            "numerical_execution_profile_id": self.numerical_execution_profile_id,
            "precision_algorithm_id": NORMAL_MC_PRECISION_ALGORITHM_ID,
            "replication_count": NORMAL_MC_REPLICATION_COUNT,
            "replications": [row.canonical_payload() for row in self.replications],
            "request_identity": self.request_identity_payload(),
            "root_seed": self.root_seed,
            "stream_derivation_algorithm_id": SEMANTIC_SEEDSEQUENCE_STREAMS_ID,
        }

    def canonical_payload(self) -> dict[str, object]:
        return {**self.identity_payload(), "stream_plan_id": self.stream_plan_id}


def validate_normal_mc_stream_plan(
    *,
    plan: object,
    descriptor: object,
    fitted_model: object,
    request: object,
) -> NormalMCStreamPlan:
    """Require exact fitted/configuration/request/semantic-plan lineage agreement."""

    if type(plan) is not NormalMCStreamPlan:
        raise _error("NORMAL_MC_STREAM_PLAN_INVALID", "random_stream")
    if (
        type(descriptor) is not ModelDescriptor
        or type(fitted_model) is not FittedModel
        or type(request) is not ModelEvaluationRequest
    ):
        raise _error("NORMAL_MC_REQUEST_IDENTITY_INVALID", "evaluation_context")
    if (
        plan.model_id != descriptor.model_id
        or plan.fitted_model_id != fitted_model.fitted_model_id
        or plan.model_configuration_id != descriptor.model_configuration_id
        or plan.code_source_id != descriptor.code_source_id
        or plan.numerical_execution_profile_id
        != fitted_model.fit_request.numerical_execution_profile_id
        or plan.forecast_session != fitted_model.fit_request.forecast_session
        or plan.ordered_risk_factor_ids != fitted_model.fit_request.ordered_risk_factor_ids
    ):
        raise _error("NORMAL_MC_LINEAGE_MISMATCH", "fitted_lineage")
    actual_request = {
        "child_calculation_id": request.child_calculation_id,
        "evaluation_method": request.evaluation_method.value,
        "fitted_model_id": request.fitted_model_id,
        "horizon": request.horizon.value,
        "ordered_risk_factor_ids": list(request.ordered_risk_factor_ids),
        "requested_es_confidences": list(request.requested_es_confidences),
        "requested_output": request.requested_output.value,
        "requested_scenario_count": request.requested_scenario_count,
        "requested_var_confidences": list(request.requested_var_confidences),
        "scenario_profile": (
            None if request.scenario_profile is None else request.scenario_profile.value
        ),
        "storage_profile": request.storage_profile.value,
    }
    if actual_request != plan.request_identity_payload():
        raise _error("NORMAL_MC_REQUEST_IDENTITY_MISMATCH", "request_identity")
    if request.semantic_stream_identity is None or (
        request.semantic_stream_identity.canonical_json_text
        != canonical_json(plan.canonical_payload())
    ):
        raise _error("NORMAL_MC_STREAM_IDENTITY_MISMATCH", "semantic_stream_identity")
    return plan


@dataclass(frozen=True, slots=True)
class NormalMCMarketScenario:
    """One generated joint log-return state with both accepted probability weights."""

    scenario_id: str
    replication_index: int
    within_replication_index: int
    pooled_weight: float
    replication_weight: float
    ordered_log_returns: tuple[float, ...]

    def canonical_payload(self) -> dict[str, object]:
        return {
            "ordered_log_returns": list(self.ordered_log_returns),
            "pooled_weight": self.pooled_weight,
            "replication_index": self.replication_index,
            "replication_weight": self.replication_weight,
            "scenario_id": self.scenario_id,
            "within_replication_index": self.within_replication_index,
        }


@dataclass(frozen=True, slots=True)
class NormalMCReplicationGenerationEvidence:
    replication_index: int
    scenario_id_range: tuple[str, str]
    stream: SemanticStreamEvidence

    def canonical_payload(self) -> dict[str, object]:
        return {
            "replication_index": self.replication_index,
            "scenario_id_range": list(self.scenario_id_range),
            "stream": self.stream.canonical_payload(),
        }


@dataclass(frozen=True, slots=True)
class NormalMCMarketScenarioSet:
    """Immutable Python-owned generated return matrix and reconstruction evidence."""

    stream_plan: NormalMCStreamPlan
    ordered_risk_factor_ids: tuple[str, ...]
    cholesky_factor: tuple[tuple[float, ...], ...]
    cholesky_status: CholeskyStatus
    transform_expression: str
    transform_algorithm_id: str
    replication_evidence: tuple[NormalMCReplicationGenerationEvidence, ...]
    scenarios: tuple[NormalMCMarketScenario, ...]
    scenario_set_id: str

    def canonical_payload(self) -> dict[str, object]:
        return {
            "cholesky_factor": [list(row) for row in self.cholesky_factor],
            "cholesky_status": self.cholesky_status.value,
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "replication_evidence": [row.canonical_payload() for row in self.replication_evidence],
            "scenario_count": len(self.scenarios),
            "scenario_set_id": self.scenario_set_id,
            "scenarios": [row.canonical_payload() for row in self.scenarios],
            "stream_plan": self.stream_plan.canonical_payload(),
            "transform_algorithm_id": self.transform_algorithm_id,
            "transform_expression": self.transform_expression,
            "validation_only": True,
        }


@dataclass(frozen=True, slots=True)
class NormalMCMarketScenarioBatch:
    """One complete replication emitted without retaining sibling replications."""

    stream_plan_id: str
    scenario_set_id: str
    replication_evidence: NormalMCReplicationGenerationEvidence
    scenarios: tuple[NormalMCMarketScenario, ...]


@dataclass(frozen=True, slots=True)
class NormalMCMarketScenarioStream:
    """Deterministic metadata for a bounded-memory normal-MC replication stream."""

    stream_plan: NormalMCStreamPlan
    ordered_risk_factor_ids: tuple[str, ...]
    cholesky_factor: tuple[tuple[float, ...], ...]
    cholesky_status: CholeskyStatus
    transform_expression: str
    transform_algorithm_id: str
    scenario_set_id: str

    def canonical_payload(self) -> dict[str, object]:
        return {
            "cholesky_factor": [list(row) for row in self.cholesky_factor],
            "cholesky_status": self.cholesky_status.value,
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "scenario_count": self.stream_plan.total_scenario_count,
            "scenario_set_id": self.scenario_set_id,
            "stream_plan": self.stream_plan.canonical_payload(),
            "transform_algorithm_id": self.transform_algorithm_id,
            "transform_expression": self.transform_expression,
            "validation_only": True,
        }


def prepare_normal_mc_market_scenario_stream(
    *,
    plan: object,
    covariance_state: object,
) -> NormalMCMarketScenarioStream:
    """Prepare exact shared transform/identity state without generating scenario rows."""

    if type(plan) is not NormalMCStreamPlan:
        raise _error("NORMAL_MC_STREAM_PLAN_INVALID", "plan")
    if type(covariance_state) is not DeltaNormalCovarianceState:
        raise _error("NORMAL_MC_COVARIANCE_INVALID", "covariance_state")
    if (
        covariance_state.factor_count != len(plan.ordered_risk_factor_ids)
        or covariance_state.cholesky_status is not CholeskyStatus.SUCCEEDED
    ):
        raise _error("NORMAL_MC_COVARIANCE_MISMATCH", "covariance_state")
    try:
        covariance = np.array(covariance_state.covariance, dtype=np.float64, order="C", copy=True)
        cholesky = np.linalg.cholesky(covariance)
    except (TypeError, ValueError, OverflowError, np.linalg.LinAlgError):
        raise _error("NORMAL_MC_CHOLESKY_FAILED", "covariance") from None
    if cholesky.shape != (covariance_state.factor_count, covariance_state.factor_count) or not bool(
        np.isfinite(cholesky).all()
    ):
        raise _error("NORMAL_MC_CHOLESKY_FAILED", "cholesky_factor")
    immutable_cholesky = tuple(tuple(float(value) for value in row) for row in cholesky)
    identity_payload = {
        "cholesky_factor": [list(row) for row in immutable_cholesky],
        "fitted_model_id": plan.fitted_model_id,
        "ordered_risk_factor_ids": list(plan.ordered_risk_factor_ids),
        "scenario_ids": [
            scenario_id(replication.replication_index, within_index)
            for replication in plan.replications
            for within_index in range(replication.scenario_count)
        ],
        "stream_plan_id": plan.stream_plan_id,
        "transform_algorithm_id": NORMAL_DRAW_TRANSFORM_ORDER_ID,
    }
    return NormalMCMarketScenarioStream(
        stream_plan=plan,
        ordered_risk_factor_ids=plan.ordered_risk_factor_ids,
        cholesky_factor=immutable_cholesky,
        cholesky_status=CholeskyStatus.SUCCEEDED,
        transform_expression="R=Z@cholesky(C).T",
        transform_algorithm_id=NORMAL_DRAW_TRANSFORM_ORDER_ID,
        scenario_set_id=canonical_sha256_id(identity_payload),
    )


def iter_normal_mc_market_scenario_batches(
    *,
    stream: object,
    batch_partitions: object = None,
    replication_indices: object = None,
) -> Iterator[NormalMCMarketScenarioBatch]:
    """Emit one exact replication at a time in canonical pooled order."""

    if type(stream) is not NormalMCMarketScenarioStream:
        raise _error("NORMAL_MC_STREAM_PLAN_INVALID", "stream")
    partitions = _batch_partitions(batch_partitions)
    if replication_indices is None:
        selected_indices = tuple(range(NORMAL_MC_REPLICATION_COUNT))
    elif (
        type(replication_indices) is not tuple
        or not replication_indices
        or any(type(value) is not int for value in replication_indices)
    ):
        raise _error("NORMAL_MC_REPLICATION_PARTITION_INVALID", "replication_indices")
    else:
        selected_indices = cast(tuple[int, ...], replication_indices)
    if (
        selected_indices != tuple(sorted(selected_indices))
        or len(set(selected_indices)) != len(selected_indices)
        or any(not 0 <= value < NORMAL_MC_REPLICATION_COUNT for value in selected_indices)
    ):
        raise _error("NORMAL_MC_REPLICATION_PARTITION_INVALID", "replication_indices")
    cholesky = np.asarray(stream.cholesky_factor, dtype=np.float64)
    for replication_index in selected_indices:
        replication = stream.stream_plan.replications[replication_index]
        partition = partitions[replication_index]
        try:
            stream_evidence, draw_matrix = _draw_standard_normal_matrix(
                key=replication.semantic_key,
                root_seed=stream.stream_plan.root_seed,
                replication_scenario_count=replication.scenario_count,
                factor_count=len(stream.ordered_risk_factor_ids),
                batch_partition=partition,
            )
        except SemanticStreamError as exc:
            raise _error(str(exc.code), exc.field) from None
        standard_normals = np.array(draw_matrix, dtype=np.float64, order="C", copy=True)
        with np.errstate(over="ignore", invalid="ignore"):
            transformed = standard_normals @ cholesky.T
        if transformed.shape != (
            replication.scenario_count,
            len(stream.ordered_risk_factor_ids),
        ) or not bool(np.isfinite(transformed).all()):
            raise _error("NORMAL_MC_TRANSFORM_NONFINITE", "joint_log_returns")
        scenarios = tuple(
            NormalMCMarketScenario(
                scenario_id=scenario_id(replication.replication_index, within_index),
                replication_index=replication.replication_index,
                within_replication_index=within_index,
                pooled_weight=replication.pooled_scenario_weight,
                replication_weight=replication.replication_scenario_weight,
                ordered_log_returns=tuple(float(value) for value in values),
            )
            for within_index, values in enumerate(transformed)
        )
        if tuple(row.scenario_id for row in scenarios) != tuple(
            scenario_id(replication.replication_index, index)
            for index in range(replication.scenario_count)
        ):
            raise _error("NORMAL_MC_SCENARIO_ORDER_INVALID", "scenarios")
        evidence = NormalMCReplicationGenerationEvidence(
            replication_index=replication.replication_index,
            scenario_id_range=replication.scenario_id_range,
            stream=stream_evidence,
        )
        yield NormalMCMarketScenarioBatch(
            stream_plan_id=stream.stream_plan.stream_plan_id,
            scenario_set_id=stream.scenario_set_id,
            replication_evidence=evidence,
            scenarios=scenarios,
        )


def _batch_partitions(
    value: object,
) -> tuple[tuple[int, ...] | None, ...]:
    if value is None:
        return (None,) * NORMAL_MC_REPLICATION_COUNT
    if type(value) is not tuple or len(value) != NORMAL_MC_REPLICATION_COUNT:
        raise _error("NORMAL_MC_BATCH_PARTITION_INVALID", "batch_partitions")
    checked: list[tuple[int, ...] | None] = []
    for row in value:
        if row is not None and type(row) is not tuple:
            raise _error("NORMAL_MC_BATCH_PARTITION_INVALID", "batch_partitions")
        checked.append(cast(tuple[int, ...] | None, row))
    return tuple(checked)


def generate_normal_mc_market_scenarios(
    *,
    plan: object,
    covariance_state: object,
    batch_partitions: object = None,
) -> NormalMCMarketScenarioSet:
    """Generate zero-mean joint log returns with the exact accepted draw/transform order."""

    if type(plan) is not NormalMCStreamPlan:
        raise _error("NORMAL_MC_STREAM_PLAN_INVALID", "plan")
    if type(covariance_state) is not DeltaNormalCovarianceState:
        raise _error("NORMAL_MC_COVARIANCE_INVALID", "covariance_state")
    if (
        covariance_state.factor_count != len(plan.ordered_risk_factor_ids)
        or covariance_state.cholesky_status is not CholeskyStatus.SUCCEEDED
    ):
        raise _error("NORMAL_MC_COVARIANCE_MISMATCH", "covariance_state")
    partitions = _batch_partitions(batch_partitions)
    try:
        covariance = np.array(covariance_state.covariance, dtype=np.float64, order="C", copy=True)
        cholesky = np.linalg.cholesky(covariance)
    except (TypeError, ValueError, OverflowError, np.linalg.LinAlgError):
        raise _error("NORMAL_MC_CHOLESKY_FAILED", "covariance") from None
    if cholesky.shape != (covariance_state.factor_count, covariance_state.factor_count) or not bool(
        np.isfinite(cholesky).all()
    ):
        raise _error("NORMAL_MC_CHOLESKY_FAILED", "cholesky_factor")

    scenarios: list[NormalMCMarketScenario] = []
    evidence_rows: list[NormalMCReplicationGenerationEvidence] = []
    for replication, partition in zip(plan.replications, partitions, strict=True):
        try:
            draws = draw_standard_normals(
                key=replication.semantic_key,
                root_seed=plan.root_seed,
                replication_scenario_count=replication.scenario_count,
                factor_count=covariance_state.factor_count,
                batch_partition=partition,
            )
        except SemanticStreamError as exc:
            raise _error(str(exc.code), exc.field) from None
        standard_normals = np.array(draws.rows, dtype=np.float64, order="C", copy=True)
        with np.errstate(over="ignore", invalid="ignore"):
            transformed = standard_normals @ cholesky.T
        if (
            transformed.shape != (replication.scenario_count, covariance_state.factor_count)
            or transformed.dtype != np.dtype(np.float64)
            or not bool(np.isfinite(transformed).all())
        ):
            raise _error("NORMAL_MC_TRANSFORM_NONFINITE", "joint_log_returns")
        for within_index, (identifier, values) in enumerate(
            zip(draws.scenario_ids, transformed, strict=True)
        ):
            immutable_values = tuple(float(value) for value in values)
            if any(not math.isfinite(value) for value in immutable_values):
                raise _error("NORMAL_MC_TRANSFORM_NONFINITE", "joint_log_returns")
            scenarios.append(
                NormalMCMarketScenario(
                    scenario_id=identifier,
                    replication_index=replication.replication_index,
                    within_replication_index=within_index,
                    pooled_weight=replication.pooled_scenario_weight,
                    replication_weight=replication.replication_scenario_weight,
                    ordered_log_returns=immutable_values,
                )
            )
        evidence_rows.append(
            NormalMCReplicationGenerationEvidence(
                replication_index=replication.replication_index,
                scenario_id_range=replication.scenario_id_range,
                stream=draws.evidence,
            )
        )

    if len(scenarios) != plan.total_scenario_count or tuple(
        row.scenario_id for row in scenarios
    ) != tuple(
        scenario_id(replication.replication_index, within_index)
        for replication in plan.replications
        for within_index in range(replication.scenario_count)
    ):
        raise _error("NORMAL_MC_SCENARIO_ORDER_INVALID", "scenarios")
    immutable_cholesky = tuple(tuple(float(value) for value in row) for row in cholesky)
    identity_payload = {
        "cholesky_factor": [list(row) for row in immutable_cholesky],
        "fitted_model_id": plan.fitted_model_id,
        "ordered_risk_factor_ids": list(plan.ordered_risk_factor_ids),
        "scenario_ids": [row.scenario_id for row in scenarios],
        "stream_plan_id": plan.stream_plan_id,
        "transform_algorithm_id": NORMAL_DRAW_TRANSFORM_ORDER_ID,
    }
    return NormalMCMarketScenarioSet(
        stream_plan=plan,
        ordered_risk_factor_ids=plan.ordered_risk_factor_ids,
        cholesky_factor=immutable_cholesky,
        cholesky_status=CholeskyStatus.SUCCEEDED,
        transform_expression="R=Z@cholesky(C).T",
        transform_algorithm_id=NORMAL_DRAW_TRANSFORM_ORDER_ID,
        replication_evidence=tuple(evidence_rows),
        scenarios=tuple(scenarios),
        scenario_set_id=canonical_sha256_id(identity_payload),
    )


__all__ = [
    "NORMAL_MC_PRECISION_ALGORITHM_ID",
    "NormalMCError",
    "NormalMCMarketScenario",
    "NormalMCMarketScenarioBatch",
    "NormalMCMarketScenarioSet",
    "NormalMCMarketScenarioStream",
    "NormalMCReplicationGenerationEvidence",
    "NormalMCReplicationPlan",
    "NormalMCStreamPlan",
    "allocate_normal_mc_scenarios",
    "generate_normal_mc_market_scenarios",
    "iter_normal_mc_market_scenario_batches",
    "prepare_normal_mc_market_scenario_stream",
    "validate_normal_mc_stream_plan",
]
