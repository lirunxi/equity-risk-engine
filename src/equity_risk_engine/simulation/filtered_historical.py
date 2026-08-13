"""Deterministic one-session Filtered Historical Simulation enumeration."""

from __future__ import annotations

import math
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import Final

from equity_risk_engine.domain.vocabulary import FailureCode, FindingCode
from equity_risk_engine.models.contracts import (
    DETERMINISTIC_FILTERED_HISTORICAL_1D_ID,
    DETERMINISTIC_FILTERED_HISTORICAL_10D_ID,
    TEN_SESSION_RECURSION_POLICY_ID,
    TEN_SESSION_WEIGHT_POLICY_ID,
    EvaluationMethod,
    FhsVarianceStep,
    FilteredHistoricalState,
    FittedModel,
    Horizon,
    ModelContractError,
    ModelEvaluationRequest,
    ModelFamily,
    ScenarioSetEntry,
    ScenarioSetIdentity,
    ScenarioVectorIdentity,
    TenSessionAvailability,
    VolatilityFactorFitState,
    _FilteredHistoricalConstructionEvidence,
    validate_evaluation_request,
)

FHS_ONE_SESSION_SCENARIO_ID_POLICY_ID: Final = "FHS_SOURCE_DATE_SCENARIO_ID_1D_V1"
FHS_TEN_SESSION_SCENARIO_ID_POLICY_ID: Final = "FHS_SOURCE_BLOCK_SCENARIO_ID_10D_V1"


class FilteredHistoricalSimulationError(ValueError):
    """Stable fail-closed error at the deterministic FHS boundary."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> FilteredHistoricalSimulationError:
    return FilteredHistoricalSimulationError(FailureCode(code), field=field)


def _validate_finding_codes(value: object, *, field: str) -> tuple[str, ...]:
    if type(value) is not tuple:
        raise _error("FHS_SIMULATION_LINEAGE_MISMATCH", field)
    try:
        checked = tuple(FindingCode(item).value for item in value)
    except (TypeError, ValueError):
        raise _error("FHS_SIMULATION_LINEAGE_MISMATCH", field) from None
    if checked != tuple(sorted(set(checked))):
        raise _error("FHS_SIMULATION_LINEAGE_MISMATCH", field)
    return checked


@dataclass(frozen=True, slots=True)
class FhsOneSessionScenario:
    """One source residual row scaled by the current forecast variance."""

    vector_identity: ScenarioVectorIdentity
    weight: float

    def __post_init__(self) -> None:
        if (
            type(self.vector_identity) is not ScenarioVectorIdentity
            or self.vector_identity.evaluation_method
            is not EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D
            or type(self.weight) is not float
            or not math.isfinite(self.weight)
            or self.weight <= 0.0
        ):
            raise _error("FHS_SIMULATION_IDENTITY_MISMATCH", "scenario")

    @property
    def scenario_id(self) -> str:
        return self.vector_identity.scenario_id

    @property
    def scenario_vector_id(self) -> str:
        return self.vector_identity.scenario_vector_id

    @property
    def ordered_log_returns(self) -> tuple[float, ...]:
        return self.vector_identity.ordered_joint_log_returns

    def canonical_payload(self) -> dict[str, object]:
        return {
            "scenario_vector_id": self.scenario_vector_id,
            "vector_identity": self.vector_identity.canonical_payload(),
            "weight": self.weight,
        }


@dataclass(frozen=True, slots=True)
class FhsOneSessionScenarioSet:
    """Exact complete-row enumeration plus immutable set identity and warnings."""

    scenario_set_identity: ScenarioSetIdentity
    scenarios: tuple[FhsOneSessionScenario, ...]
    fallback_factor_ids: tuple[str, ...]
    finding_codes: tuple[str, ...]
    scenario_id_policy_id: str = FHS_ONE_SESSION_SCENARIO_ID_POLICY_ID

    def __post_init__(self) -> None:
        _validate_finding_codes(self.finding_codes, field="finding_codes")
        if (
            type(self.scenario_set_identity) is not ScenarioSetIdentity
            or type(self.scenarios) is not tuple
            or not self.scenarios
            or any(type(row) is not FhsOneSessionScenario for row in self.scenarios)
            or self.scenario_id_policy_id != FHS_ONE_SESSION_SCENARIO_ID_POLICY_ID
        ):
            raise _error("FHS_SIMULATION_IDENTITY_MISMATCH", "scenario_set")
        entries = self.scenario_set_identity.ordered_scenarios
        if len(entries) != len(self.scenarios):
            raise _error("FHS_SIMULATION_IDENTITY_MISMATCH", "ordered_scenarios")
        for scenario, entry in zip(self.scenarios, entries, strict=True):
            vector = scenario.vector_identity
            if (
                entry.scenario_id != vector.scenario_id
                or entry.scenario_vector_id != vector.scenario_vector_id
                or entry.enumeration_index != vector.enumeration_index
                or entry.weight != scenario.weight
                or entry.ordered_source_session_ids != vector.ordered_source_session_ids
                or entry.ordered_source_row_ids != vector.ordered_source_row_ids
                or vector.model_id != self.scenario_set_identity.model_id
                or vector.fitted_model_id != self.scenario_set_identity.fitted_model_id
                or vector.return_snapshot_id != self.scenario_set_identity.return_snapshot_id
                or vector.ordered_risk_factor_ids
                != self.scenario_set_identity.ordered_risk_factor_ids
                or vector.child_calculation_id != self.scenario_set_identity.child_calculation_id
                or vector.evaluation_method is not self.scenario_set_identity.evaluation_method
                or vector.evaluation_algorithm_id
                != self.scenario_set_identity.evaluation_algorithm_id
                or vector.horizon is not self.scenario_set_identity.horizon
            ):
                raise _error("FHS_SIMULATION_IDENTITY_MISMATCH", "ordered_scenarios")
        source_indices = tuple(
            row.vector_identity.ordered_fhs_variance_path[0].source_schedule_index
            for row in self.scenarios
            if row.vector_identity.ordered_fhs_variance_path is not None
        )
        factors = self.scenario_set_identity.ordered_risk_factor_ids
        expected_fallback = tuple(item for item in factors if item in self.fallback_factor_ids)
        if (
            len(source_indices) != len(self.scenarios)
            or source_indices != tuple(sorted(source_indices))
            or len(set(source_indices)) != len(source_indices)
            or self.fallback_factor_ids != expected_fallback
            or bool(self.fallback_factor_ids)
            is not ("SYMMETRIC_GARCH_CALIBRATION_FALLBACK" in self.finding_codes)
        ):
            raise _error("FHS_SIMULATION_LINEAGE_MISMATCH", "source_or_fallback")

    @property
    def scenario_set_id(self) -> str:
        return self.scenario_set_identity.scenario_set_id

    @property
    def model_id(self) -> str:
        return self.scenario_set_identity.model_id

    @property
    def fitted_model_id(self) -> str:
        return self.scenario_set_identity.fitted_model_id

    @property
    def return_snapshot_id(self) -> str:
        return self.scenario_set_identity.return_snapshot_id

    @property
    def ordered_risk_factor_ids(self) -> tuple[str, ...]:
        return self.scenario_set_identity.ordered_risk_factor_ids

    def canonical_payload(self) -> dict[str, object]:
        return {
            "fallback_factor_ids": list(self.fallback_factor_ids),
            "finding_codes": list(self.finding_codes),
            "scenario_id_policy_id": self.scenario_id_policy_id,
            "scenario_set_id": self.scenario_set_id,
            "scenario_set_identity": self.scenario_set_identity.canonical_payload(),
            "scenarios": [row.canonical_payload() for row in self.scenarios],
        }


@dataclass(frozen=True, slots=True)
class FhsTenSessionScenario:
    """One exact non-circular ten-row recursive residual block."""

    vector_identity: ScenarioVectorIdentity
    weight: float

    def __post_init__(self) -> None:
        if (
            type(self.vector_identity) is not ScenarioVectorIdentity
            or self.vector_identity.evaluation_method
            is not EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D
            or self.vector_identity.horizon is not Horizon.TEN_US_SESSIONS
            or type(self.weight) is not float
            or not math.isfinite(self.weight)
            or self.weight <= 0.0
        ):
            raise _error("FHS_SIMULATION_IDENTITY_MISMATCH", "scenario")

    @property
    def scenario_id(self) -> str:
        return self.vector_identity.scenario_id

    @property
    def scenario_vector_id(self) -> str:
        return self.vector_identity.scenario_vector_id

    @property
    def ordered_log_returns(self) -> tuple[float, ...]:
        return self.vector_identity.ordered_joint_log_returns

    def canonical_payload(self) -> dict[str, object]:
        return {
            "scenario_vector_id": self.scenario_vector_id,
            "vector_identity": self.vector_identity.canonical_payload(),
            "weight": self.weight,
        }


@dataclass(frozen=True, slots=True)
class FhsTenSessionScenarioSet:
    """The exact 1,241 recursive blocks plus selected fitted recursion state."""

    scenario_set_identity: ScenarioSetIdentity
    scenarios: tuple[FhsTenSessionScenario, ...]
    fallback_factor_ids: tuple[str, ...]
    finding_codes: tuple[str, ...]
    scenario_id_policy_id: str = FHS_TEN_SESSION_SCENARIO_ID_POLICY_ID
    _factor_recursion_states: tuple[VolatilityFactorFitState, ...] = dataclass_field(
        default=(),
        repr=False,
        compare=False,
    )

    def __post_init__(self) -> None:
        _validate_finding_codes(self.finding_codes, field="finding_codes")
        identity = self.scenario_set_identity
        if (
            type(identity) is not ScenarioSetIdentity
            or identity.evaluation_method
            is not EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D
            or identity.evaluation_algorithm_id != DETERMINISTIC_FILTERED_HISTORICAL_10D_ID
            or identity.horizon is not Horizon.TEN_US_SESSIONS
            or type(self.scenarios) is not tuple
            or len(self.scenarios) != 1241
            or any(type(row) is not FhsTenSessionScenario for row in self.scenarios)
            or self.scenario_id_policy_id != FHS_TEN_SESSION_SCENARIO_ID_POLICY_ID
            or type(self._factor_recursion_states) is not tuple
            or any(
                type(row) is not VolatilityFactorFitState for row in self._factor_recursion_states
            )
            or tuple(row.risk_factor_id for row in self._factor_recursion_states)
            != identity.ordered_risk_factor_ids
        ):
            raise _error("FHS_SIMULATION_IDENTITY_MISMATCH", "scenario_set")
        entries = identity.ordered_scenarios
        if len(entries) != len(self.scenarios):
            raise _error("FHS_SIMULATION_IDENTITY_MISMATCH", "ordered_scenarios")
        factors = identity.ordered_risk_factor_ids
        expected_fallback = tuple(item for item in factors if item in self.fallback_factor_ids)
        if self.fallback_factor_ids != expected_fallback or bool(self.fallback_factor_ids) is not (
            "SYMMETRIC_GARCH_CALIBRATION_FALLBACK" in self.finding_codes
        ):
            raise _error("FHS_SIMULATION_LINEAGE_MISMATCH", "fallback")
        starts: list[int] = []
        previous_sessions: tuple[object, ...] | None = None
        previous_rows: tuple[str, ...] | None = None
        for scenario, entry in zip(self.scenarios, entries, strict=True):
            vector = scenario.vector_identity
            path = vector.ordered_fhs_variance_path
            if path is None:
                raise _error("FHS_SIMULATION_LINEAGE_MISMATCH", "variance_path")
            if (
                entry.scenario_id != vector.scenario_id
                or entry.scenario_vector_id != vector.scenario_vector_id
                or entry.enumeration_index != vector.enumeration_index
                or entry.weight != scenario.weight
                or entry.ordered_source_session_ids != vector.ordered_source_session_ids
                or entry.ordered_source_row_ids != vector.ordered_source_row_ids
                or vector.child_calculation_id != identity.child_calculation_id
                or vector.model_id != identity.model_id
                or vector.fitted_model_id != identity.fitted_model_id
                or vector.return_snapshot_id != identity.return_snapshot_id
                or vector.ordered_risk_factor_ids != factors
                or vector.evaluation_method is not identity.evaluation_method
                or vector.evaluation_algorithm_id != identity.evaluation_algorithm_id
                or vector.horizon is not identity.horizon
            ):
                raise _error("FHS_SIMULATION_IDENTITY_MISMATCH", "ordered_scenarios")
            source_indices = tuple(
                path[step * len(factors)].source_schedule_index for step in range(10)
            )
            starts.append(source_indices[0])
            if source_indices != tuple(range(source_indices[0], source_indices[0] + 10)):
                raise _error("FHS_SIMULATION_LINEAGE_MISMATCH", "source_schedule_indices")
            if (
                previous_sessions is not None
                and previous_rows is not None
                and (
                    vector.ordered_source_session_ids[:-1] != previous_sessions[1:]
                    or vector.ordered_source_row_ids[:-1] != previous_rows[1:]
                )
            ):
                raise _error("FHS_SIMULATION_LINEAGE_MISMATCH", "overlapping_blocks")
            previous_sessions = vector.ordered_source_session_ids
            previous_rows = vector.ordered_source_row_ids
            for factor_index, factor_state in enumerate(self._factor_recursion_states):
                factor_path = path[factor_index :: len(factors)]
                expected_before = factor_state.one_step_forecast_variance
                for step in factor_path:
                    shock_square = step.generated_step_log_return * step.generated_step_log_return
                    expected_after = (
                        factor_state.omega
                        + factor_state.alpha * shock_square
                        + (
                            factor_state.gamma * shock_square
                            if step.generated_step_log_return < 0.0
                            else 0.0
                        )
                        + factor_state.beta * expected_before
                    )
                    if (
                        step.conditional_variance_before != expected_before
                        or step.conditional_variance_after != expected_after
                        or step.recursion_policy_id != TEN_SESSION_RECURSION_POLICY_ID
                    ):
                        raise _error("FHS_SIMULATION_RECURSION_MISMATCH", "variance_path")
                    expected_before = expected_after
        if tuple(starts) != tuple(range(starts[0], starts[0] + 1241)):
            raise _error("FHS_SIMULATION_LINEAGE_MISMATCH", "block_order")

    @property
    def scenario_set_id(self) -> str:
        return self.scenario_set_identity.scenario_set_id

    @property
    def model_id(self) -> str:
        return self.scenario_set_identity.model_id

    @property
    def fitted_model_id(self) -> str:
        return self.scenario_set_identity.fitted_model_id

    @property
    def return_snapshot_id(self) -> str:
        return self.scenario_set_identity.return_snapshot_id

    @property
    def ordered_risk_factor_ids(self) -> tuple[str, ...]:
        return self.scenario_set_identity.ordered_risk_factor_ids

    def canonical_payload(self) -> dict[str, object]:
        return {
            "fallback_factor_ids": list(self.fallback_factor_ids),
            "finding_codes": list(self.finding_codes),
            "scenario_id_policy_id": self.scenario_id_policy_id,
            "scenario_set_id": self.scenario_set_id,
            "scenario_set_identity": self.scenario_set_identity.canonical_payload(),
            "scenarios": [row.canonical_payload() for row in self.scenarios],
        }


def enumerate_fhs_one_session_scenarios(
    *,
    fitted_model: object,
    request: object,
) -> FhsOneSessionScenarioSet:
    """Enumerate every normalized residual row once in immutable source order."""

    if type(fitted_model) is not FittedModel or type(request) is not ModelEvaluationRequest:
        raise _error("FHS_SIMULATION_INPUT_INVALID", "fitted_model_request")
    fitted = fitted_model
    checked_request = request
    if fitted.descriptor.model_family is not ModelFamily.FILTERED_HISTORICAL_SIMULATION:
        raise _error("FHS_SIMULATION_INPUT_INVALID", "model_family")
    try:
        capability = validate_evaluation_request(fitted.descriptor, fitted, checked_request)
    except ModelContractError as exc:
        raise FilteredHistoricalSimulationError(exc.code, field=exc.field) from None
    if (
        capability.evaluation_method is not EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D
        or capability.evaluation_algorithm_id != DETERMINISTIC_FILTERED_HISTORICAL_1D_ID
        or checked_request.horizon is not Horizon.ONE_US_SESSION
        or type(fitted.fitted_state) is not FilteredHistoricalState
    ):
        raise _error("FHS_SIMULATION_INPUT_INVALID", "capability")

    state = fitted.fitted_state
    evidence = state._construction_evidence
    if type(evidence) is not _FilteredHistoricalConstructionEvidence:
        raise _error("FHS_SIMULATION_LINEAGE_MISMATCH", "construction_evidence")
    rows = evidence.normalized_residual_rows
    factor_states = state.ordered_factor_fit_states
    factors = state.aligned_residual_state.ordered_risk_factor_ids
    if (
        not rows
        or tuple(row.risk_factor_id for row in factor_states) != factors
        or tuple(row.source_session for row in rows)
        != state.aligned_residual_state.ordered_source_sessions
        or tuple(row.source_schedule_index for row in rows)
        != state.aligned_residual_state.ordered_source_schedule_indices
        or any(row.ordered_risk_factor_ids != factors for row in rows)
        or any(len(row.ordered_normalized_residuals) != len(factors) for row in rows)
    ):
        raise _error("FHS_SIMULATION_LINEAGE_MISMATCH", "residual_rows")

    count = len(rows)
    weight = 1.0 / count
    normalized_row_ids = tuple(row.normalized_residual_row_id for row in rows)
    model_id = fitted.descriptor.model_id
    fitted_model_id = fitted.fitted_model_id
    scenarios: list[FhsOneSessionScenario] = []
    entries: list[ScenarioSetEntry] = []
    for enumeration_index, (source_row, source_row_id) in enumerate(
        zip(rows, normalized_row_ids, strict=True)
    ):
        generated_returns = tuple(
            residual * math.sqrt(factor_state.one_step_forecast_variance)
            for residual, factor_state in zip(
                source_row.ordered_normalized_residuals,
                factor_states,
                strict=True,
            )
        )
        if any(not math.isfinite(value) for value in generated_returns):
            raise _error("FHS_SIMULATION_NUMERICAL_INVALID", "generated_return")
        path = tuple(
            FhsVarianceStep(
                step_index=1,
                risk_factor_id=factor,
                source_session=source_row.source_session,
                source_schedule_index=source_row.source_schedule_index,
                source_row_id=source_row_id,
                normalized_residual=residual,
                conditional_variance_before=factor_state.one_step_forecast_variance,
                generated_step_log_return=generated,
                conditional_variance_after=None,
                recursion_policy_id=None,
            )
            for factor, residual, generated, factor_state in zip(
                factors,
                source_row.ordered_normalized_residuals,
                generated_returns,
                factor_states,
                strict=True,
            )
        )
        vector = ScenarioVectorIdentity(
            child_calculation_id=checked_request.child_calculation_id,
            model_id=model_id,
            fitted_model_id=fitted_model_id,
            evaluation_method=EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
            evaluation_algorithm_id=DETERMINISTIC_FILTERED_HISTORICAL_1D_ID,
            horizon=Horizon.ONE_US_SESSION,
            scenario_id=f"fhs-1d-{source_row.source_session.isoformat()}",
            enumeration_index=enumeration_index,
            return_snapshot_id=state.return_snapshot_id,
            ordered_risk_factor_ids=factors,
            ordered_source_session_ids=(source_row.source_session,),
            ordered_source_row_ids=(source_row_id,),
            ordered_joint_log_returns=generated_returns,
            ordered_fhs_variance_path=path,
        )
        scenario = FhsOneSessionScenario(vector_identity=vector, weight=weight)
        scenarios.append(scenario)
        entries.append(
            ScenarioSetEntry(
                scenario_id=vector.scenario_id,
                scenario_vector_id=vector.scenario_vector_id,
                enumeration_index=enumeration_index,
                weight=weight,
                ordered_source_session_ids=vector.ordered_source_session_ids,
                ordered_source_row_ids=vector.ordered_source_row_ids,
            )
        )
    set_identity = ScenarioSetIdentity(
        child_calculation_id=checked_request.child_calculation_id,
        model_id=model_id,
        fitted_model_id=fitted_model_id,
        evaluation_method=EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
        evaluation_algorithm_id=DETERMINISTIC_FILTERED_HISTORICAL_1D_ID,
        horizon=Horizon.ONE_US_SESSION,
        enumeration_policy_id=DETERMINISTIC_FILTERED_HISTORICAL_1D_ID,
        weight_policy_id=TEN_SESSION_WEIGHT_POLICY_ID,
        return_snapshot_id=state.return_snapshot_id,
        ordered_risk_factor_ids=factors,
        ordered_scenarios=tuple(entries),
    )
    fallback_factors = tuple(row.risk_factor_id for row in factor_states if row.fallback_used)
    findings = tuple(sorted({code for row in factor_states for code in row.finding_codes}))
    return FhsOneSessionScenarioSet(
        scenario_set_identity=set_identity,
        scenarios=tuple(scenarios),
        fallback_factor_ids=fallback_factors,
        finding_codes=findings,
    )


def enumerate_fhs_ten_session_scenarios(
    *,
    fitted_model: object,
    request: object,
) -> FhsTenSessionScenarioSet:
    """Enumerate the exact 1,241 recursive non-circular ten-session blocks."""

    if type(fitted_model) is not FittedModel or type(request) is not ModelEvaluationRequest:
        raise _error("FHS_SIMULATION_INPUT_INVALID", "fitted_model_request")
    fitted = fitted_model
    checked_request = request
    if fitted.descriptor.model_family is not ModelFamily.FILTERED_HISTORICAL_SIMULATION:
        raise _error("FHS_SIMULATION_INPUT_INVALID", "model_family")
    try:
        capability = validate_evaluation_request(fitted.descriptor, fitted, checked_request)
    except ModelContractError as exc:
        raise FilteredHistoricalSimulationError(exc.code, field=exc.field) from None
    if (
        capability.evaluation_method
        is not EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D
        or capability.evaluation_algorithm_id != DETERMINISTIC_FILTERED_HISTORICAL_10D_ID
        or checked_request.horizon is not Horizon.TEN_US_SESSIONS
        or type(fitted.fitted_state) is not FilteredHistoricalState
    ):
        raise _error("FHS_SIMULATION_INPUT_INVALID", "capability")

    state = fitted.fitted_state
    if state.ten_session_availability is TenSessionAvailability.FAILED:
        if state.ten_session_reason_code is None:  # pragma: no cover - state invariant
            raise _error("MODEL_TEN_SESSION_STATE_INVALID", "ten_session_reason_code")
        raise _error(state.ten_session_reason_code, "ten_session_availability")
    if state.ten_session_availability is not TenSessionAvailability.AVAILABLE:
        raise _error("MODEL_TEN_SESSION_STATE_INVALID", "ten_session_availability")
    evidence = state._construction_evidence
    if type(evidence) is not _FilteredHistoricalConstructionEvidence:
        raise _error("FHS_SIMULATION_LINEAGE_MISMATCH", "construction_evidence")
    rows = evidence.normalized_residual_rows
    factor_states = state.ordered_factor_fit_states
    factors = state.aligned_residual_state.ordered_risk_factor_ids
    sessions = tuple(row.source_session for row in rows)
    indices = tuple(row.source_schedule_index for row in rows)
    if (
        len(rows) != 1250
        or state.ten_session_observed_block_count != 1241
        or state.ten_session_source_session_ids != sessions
        or state.ten_session_source_start_session != sessions[0]
        or state.ten_session_source_end_session != sessions[-1]
        or state.aligned_residual_state.ordered_source_sessions != sessions
        or state.aligned_residual_state.ordered_source_schedule_indices != indices
        or indices != tuple(range(indices[0], indices[0] + 1250))
        or tuple(row.risk_factor_id for row in factor_states) != factors
        or any(row.ordered_risk_factor_ids != factors for row in rows)
        or any(len(row.ordered_normalized_residuals) != len(factors) for row in rows)
    ):
        raise _error("FHS_SIMULATION_LINEAGE_MISMATCH", "ten_session_source_window")

    count = 1241
    weight = 1.0 / count
    normalized_row_ids = tuple(row.normalized_residual_row_id for row in rows)
    model_id = fitted.descriptor.model_id
    fitted_model_id = fitted.fitted_model_id
    scenarios: list[FhsTenSessionScenario] = []
    entries: list[ScenarioSetEntry] = []
    for enumeration_index in range(count):
        block = rows[enumeration_index : enumeration_index + 10]
        block_row_ids = normalized_row_ids[enumeration_index : enumeration_index + 10]
        current_variances = [row.one_step_forecast_variance for row in factor_states]
        generated_by_factor: list[list[float]] = [[] for _ in factors]
        path: list[FhsVarianceStep] = []
        for step_index, (source_row, source_row_id) in enumerate(
            zip(block, block_row_ids, strict=True),
            start=1,
        ):
            for factor_index, (factor, factor_state, residual) in enumerate(
                zip(
                    factors,
                    factor_states,
                    source_row.ordered_normalized_residuals,
                    strict=True,
                )
            ):
                before = current_variances[factor_index]
                generated = residual * math.sqrt(before)
                shock_square = generated * generated
                after = (
                    factor_state.omega
                    + factor_state.alpha * shock_square
                    + (factor_state.gamma * shock_square if generated < 0.0 else 0.0)
                    + factor_state.beta * before
                )
                if not math.isfinite(generated) or not math.isfinite(after) or after <= 0.0:
                    raise _error("FHS_SIMULATION_NUMERICAL_INVALID", "variance_recursion")
                path.append(
                    FhsVarianceStep(
                        step_index=step_index,
                        risk_factor_id=factor,
                        source_session=source_row.source_session,
                        source_schedule_index=source_row.source_schedule_index,
                        source_row_id=source_row_id,
                        normalized_residual=residual,
                        conditional_variance_before=before,
                        generated_step_log_return=generated,
                        conditional_variance_after=after,
                        recursion_policy_id=TEN_SESSION_RECURSION_POLICY_ID,
                    )
                )
                generated_by_factor[factor_index].append(generated)
                current_variances[factor_index] = after
        terminal_returns = tuple(math.fsum(values) for values in generated_by_factor)
        source_sessions = tuple(row.source_session for row in block)
        source_row_ids = block_row_ids
        vector = ScenarioVectorIdentity(
            child_calculation_id=checked_request.child_calculation_id,
            model_id=model_id,
            fitted_model_id=fitted_model_id,
            evaluation_method=(EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D),
            evaluation_algorithm_id=DETERMINISTIC_FILTERED_HISTORICAL_10D_ID,
            horizon=Horizon.TEN_US_SESSIONS,
            scenario_id=(
                f"fhs-10d-{source_sessions[0].isoformat()}--{source_sessions[-1].isoformat()}"
            ),
            enumeration_index=enumeration_index,
            return_snapshot_id=state.return_snapshot_id,
            ordered_risk_factor_ids=factors,
            ordered_source_session_ids=source_sessions,
            ordered_source_row_ids=source_row_ids,
            ordered_joint_log_returns=terminal_returns,
            ordered_fhs_variance_path=tuple(path),
        )
        scenario = FhsTenSessionScenario(vector_identity=vector, weight=weight)
        scenarios.append(scenario)
        entries.append(
            ScenarioSetEntry(
                scenario_id=vector.scenario_id,
                scenario_vector_id=vector.scenario_vector_id,
                enumeration_index=enumeration_index,
                weight=weight,
                ordered_source_session_ids=source_sessions,
                ordered_source_row_ids=source_row_ids,
            )
        )
    set_identity = ScenarioSetIdentity(
        child_calculation_id=checked_request.child_calculation_id,
        model_id=model_id,
        fitted_model_id=fitted_model_id,
        evaluation_method=(EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D),
        evaluation_algorithm_id=DETERMINISTIC_FILTERED_HISTORICAL_10D_ID,
        horizon=Horizon.TEN_US_SESSIONS,
        enumeration_policy_id=DETERMINISTIC_FILTERED_HISTORICAL_10D_ID,
        weight_policy_id=TEN_SESSION_WEIGHT_POLICY_ID,
        return_snapshot_id=state.return_snapshot_id,
        ordered_risk_factor_ids=factors,
        ordered_scenarios=tuple(entries),
    )
    fallback_factors = tuple(row.risk_factor_id for row in factor_states if row.fallback_used)
    findings = tuple(sorted({code for row in factor_states for code in row.finding_codes}))
    return FhsTenSessionScenarioSet(
        scenario_set_identity=set_identity,
        scenarios=tuple(scenarios),
        fallback_factor_ids=fallback_factors,
        finding_codes=findings,
        _factor_recursion_states=factor_states,
    )


__all__ = [
    "FHS_ONE_SESSION_SCENARIO_ID_POLICY_ID",
    "FHS_TEN_SESSION_SCENARIO_ID_POLICY_ID",
    "FhsOneSessionScenario",
    "FhsOneSessionScenarioSet",
    "FhsTenSessionScenario",
    "FhsTenSessionScenarioSet",
    "FilteredHistoricalSimulationError",
    "enumerate_fhs_one_session_scenarios",
    "enumerate_fhs_ten_session_scenarios",
]
