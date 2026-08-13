"""Deterministic one-session Historical Simulation return enumeration.

This boundary owns immutable market-return scenarios only.  It preserves each
selected aligned row unchanged and carries no portfolio, valuation, P&L, or risk
meaning.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import date
from typing import Final

from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.models.contracts import (
    DIRECT_HISTORICAL_10D_ENUMERATION_ID,
    EMPIRICAL_HISTORICAL_ENUMERATION_ID,
    EQUAL_WEIGHT_POLICY_ID,
    TEN_SESSION_WEIGHT_POLICY_ID,
    UNCHANGED_ROW_POLICY_ID,
    EvaluationMethod,
    FittedModel,
    HistoricalMultiHorizonState,
    HistoricalWindowState,
    Horizon,
    ModelContractError,
    ModelEvaluationRequest,
    ModelFamily,
    ObservedReturnRow,
    ScenarioSetEntry,
    ScenarioSetIdentity,
    ScenarioVectorIdentity,
    TenSessionAvailability,
    validate_evaluation_request,
)

HISTORICAL_SCENARIO_ID_POLICY_ID: Final = "HISTORICAL_SOURCE_DATE_SCENARIO_ID_V1"
HISTORICAL_V2_ONE_SESSION_SCENARIO_ID_POLICY_ID: Final = "HISTORICAL_OBSERVED_ROW_SCENARIO_ID_1D_V2"
DIRECT_HISTORICAL_TEN_SESSION_SCENARIO_ID_POLICY_ID: Final = (
    "DIRECT_HISTORICAL_SOURCE_BLOCK_SCENARIO_ID_10D_V1"
)


class HistoricalSimulationError(ValueError):
    """Stable fail-closed error at the deterministic enumeration boundary."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> HistoricalSimulationError:
    return HistoricalSimulationError(FailureCode(code), field=field)


def historical_scenario_id(source_date: object) -> str:
    """Return the stable scenario ID owned solely by the observed source date."""

    if not isinstance(source_date, date) or type(source_date) is not date:
        raise _error("HISTORICAL_SCENARIO_DATE_INVALID", "source_date")
    return f"historical/date-{source_date.isoformat()}"


@dataclass(frozen=True, slots=True)
class HistoricalReturnScenario:
    """One unchanged complete joint log-return row and its exact equal weight."""

    scenario_id: str
    source_date: date
    scenario_weight: float
    ordered_log_returns: tuple[float, ...]

    def __post_init__(self) -> None:
        if self.scenario_id != historical_scenario_id(self.source_date):
            raise _error("HISTORICAL_SCENARIO_ID_INVALID", "scenario_id")
        if (
            type(self.scenario_weight) is not float
            or not math.isfinite(self.scenario_weight)
            or self.scenario_weight <= 0.0
        ):
            raise _error("HISTORICAL_SCENARIO_WEIGHT_INVALID", "scenario_weight")
        if (
            type(self.ordered_log_returns) is not tuple
            or not self.ordered_log_returns
            or any(
                type(value) is not float or not math.isfinite(value)
                for value in self.ordered_log_returns
            )
        ):
            raise _error("HISTORICAL_SCENARIO_RETURN_INVALID", "ordered_log_returns")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "ordered_log_returns": list(self.ordered_log_returns),
            "scenario_id": self.scenario_id,
            "scenario_weight": self.scenario_weight,
            "source_date": self.source_date,
        }


@dataclass(frozen=True, slots=True)
class HistoricalReturnScenarioSet:
    """Exact fit/evaluation lineage plus an unchanged date-ordered return matrix."""

    model_id: str
    fitted_model_id: str
    child_calculation_id: str
    return_snapshot_id: str
    ordered_risk_factor_ids: tuple[str, ...]
    scenarios: tuple[HistoricalReturnScenario, ...]
    evaluation_method: EvaluationMethod
    horizon: Horizon
    evaluation_algorithm_id: str
    unchanged_row_policy_id: str
    equal_weight_policy_id: str
    scenario_id_policy_id: str
    observed_scenario_count: int
    scenario_set_id: str

    def canonical_payload(self) -> dict[str, object]:
        return {**self.identity_payload(), "scenario_set_id": self.scenario_set_id}

    def identity_payload(self) -> dict[str, object]:
        return {
            "child_calculation_id": self.child_calculation_id,
            "equal_weight_policy_id": self.equal_weight_policy_id,
            "evaluation_algorithm_id": self.evaluation_algorithm_id,
            "evaluation_method": self.evaluation_method.value,
            "fitted_model_id": self.fitted_model_id,
            "horizon": self.horizon.value,
            "model_id": self.model_id,
            "observed_scenario_count": self.observed_scenario_count,
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "return_snapshot_id": self.return_snapshot_id,
            "scenario_id_policy_id": self.scenario_id_policy_id,
            "scenarios": [row.canonical_payload() for row in self.scenarios],
            "unchanged_row_policy_id": self.unchanged_row_policy_id,
        }


@dataclass(frozen=True, slots=True)
class HistoricalV2Scenario:
    """One D120 semantic-v2 observed-row or direct ten-row vector."""

    vector_identity: ScenarioVectorIdentity
    weight: float

    def __post_init__(self) -> None:
        if (
            type(self.vector_identity) is not ScenarioVectorIdentity
            or self.vector_identity.evaluation_method
            not in {
                EvaluationMethod.EMPIRICAL_HISTORICAL,
                EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
            }
            or type(self.weight) is not float
            or not math.isfinite(self.weight)
            or self.weight <= 0.0
        ):
            raise _error("HISTORICAL_SIMULATION_IDENTITY_MISMATCH", "scenario")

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
class HistoricalV2ScenarioSet:
    """One immutable D120 historical scenario set with atomic observed-row lineage."""

    scenario_set_identity: ScenarioSetIdentity
    scenarios: tuple[HistoricalV2Scenario, ...]
    scenario_id_policy_id: str
    _observed_rows: tuple[ObservedReturnRow, ...] = dataclass_field(
        default=(),
        repr=False,
        compare=False,
    )

    def __post_init__(self) -> None:
        identity = self.scenario_set_identity
        if (
            type(identity) is not ScenarioSetIdentity
            or identity.evaluation_method
            not in {
                EvaluationMethod.EMPIRICAL_HISTORICAL,
                EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
            }
            or type(self.scenarios) is not tuple
            or any(type(row) is not HistoricalV2Scenario for row in self.scenarios)
            or type(self._observed_rows) is not tuple
            or any(type(row) is not ObservedReturnRow for row in self._observed_rows)
        ):
            raise _error("HISTORICAL_SIMULATION_IDENTITY_MISMATCH", "scenario_set")
        direct = identity.evaluation_method is EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL
        expected_count = 1241 if direct else len(self._observed_rows)
        expected_policy = (
            DIRECT_HISTORICAL_TEN_SESSION_SCENARIO_ID_POLICY_ID
            if direct
            else HISTORICAL_V2_ONE_SESSION_SCENARIO_ID_POLICY_ID
        )
        if (
            len(self._observed_rows) < 750
            or len(self._observed_rows) > 1250
            or len(self.scenarios) != expected_count
            or self.scenario_id_policy_id != expected_policy
            or len(identity.ordered_scenarios) != expected_count
        ):
            raise _error("HISTORICAL_SIMULATION_IDENTITY_MISMATCH", "scenario_count")
        factors = identity.ordered_risk_factor_ids
        for index, (scenario, entry) in enumerate(
            zip(self.scenarios, identity.ordered_scenarios, strict=True)
        ):
            vector = scenario.vector_identity
            source_rows = (
                self._observed_rows[index : index + 10] if direct else (self._observed_rows[index],)
            )
            expected_returns = tuple(
                math.fsum(row.ordered_log_returns[factor_index] for row in source_rows)
                for factor_index in range(len(factors))
            )
            if (
                entry.scenario_id != vector.scenario_id
                or entry.scenario_vector_id != vector.scenario_vector_id
                or entry.enumeration_index != index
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
                or vector.ordered_source_session_ids
                != tuple(row.source_session for row in source_rows)
                or vector.ordered_source_row_ids
                != tuple(row.observed_return_row_id for row in source_rows)
                or vector.ordered_joint_log_returns != expected_returns
                or vector.ordered_fhs_variance_path is not None
            ):
                raise _error("HISTORICAL_SIMULATION_LINEAGE_MISMATCH", "scenario")
        if direct:
            indices = tuple(row.source_schedule_index for row in self._observed_rows)
            if (
                len(self._observed_rows) != 1250
                or indices != tuple(range(indices[0], indices[0] + 1250))
                or tuple(
                    self.scenarios[index + 1].vector_identity.ordered_source_row_ids[:-1]
                    == self.scenarios[index].vector_identity.ordered_source_row_ids[1:]
                    for index in range(1240)
                )
                != (True,) * 1240
            ):
                raise _error("HISTORICAL_SIMULATION_LINEAGE_MISMATCH", "source_window")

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

    @property
    def evaluation_method(self) -> EvaluationMethod:
        return self.scenario_set_identity.evaluation_method

    @property
    def horizon(self) -> Horizon:
        return self.scenario_set_identity.horizon

    def canonical_payload(self) -> dict[str, object]:
        return {
            "scenario_id_policy_id": self.scenario_id_policy_id,
            "scenario_set_id": self.scenario_set_id,
            "scenario_set_identity": self.scenario_set_identity.canonical_payload(),
            "scenarios": [row.canonical_payload() for row in self.scenarios],
        }


def enumerate_historical_return_scenarios(
    *,
    fitted_model: object,
    request: object,
) -> HistoricalReturnScenarioSet:
    """Enumerate every selected fit row once, unchanged and in source-date order."""

    if type(fitted_model) is not FittedModel or type(request) is not ModelEvaluationRequest:
        raise _error("HISTORICAL_SIMULATION_INPUT_INVALID", "fitted_model_request")
    if fitted_model.descriptor.model_family is not ModelFamily.HISTORICAL_SIMULATION:
        raise _error("HISTORICAL_SIMULATION_INPUT_INVALID", "model_family")
    try:
        capability = validate_evaluation_request(
            fitted_model.descriptor,
            fitted_model,
            request,
        )
    except ModelContractError as exc:
        raise HistoricalSimulationError(exc.code, field=exc.field) from None
    if (
        capability.evaluation_method is not EvaluationMethod.EMPIRICAL_HISTORICAL
        or capability.evaluation_algorithm_id != EMPIRICAL_HISTORICAL_ENUMERATION_ID
        or type(fitted_model.fitted_state) is not HistoricalWindowState
    ):
        raise _error("HISTORICAL_SIMULATION_INPUT_INVALID", "capability")

    fit_request = fitted_model.fit_request
    state = fitted_model.fitted_state
    count = len(fit_request.selected_return_dates)
    if (
        count != len(fit_request.return_matrix)
        or count != state.observed_scenario_count
        or state.ordered_selected_end_session_dates != fit_request.selected_return_dates
        or state.return_snapshot_id != fit_request.return_snapshot_id
        or state.unchanged_row_policy_id != UNCHANGED_ROW_POLICY_ID
        or state.equal_weight_policy_id != EQUAL_WEIGHT_POLICY_ID
    ):
        raise _error("HISTORICAL_SIMULATION_LINEAGE_MISMATCH", "historical_window")
    weight = 1.0 / count
    if not math.isfinite(weight) or weight <= 0.0:
        raise _error("HISTORICAL_SCENARIO_WEIGHT_INVALID", "scenario_weight")
    rows = tuple(
        HistoricalReturnScenario(
            scenario_id=historical_scenario_id(source_date),
            source_date=source_date,
            scenario_weight=weight,
            ordered_log_returns=returns,
        )
        for source_date, returns in zip(
            fit_request.selected_return_dates,
            fit_request.return_matrix,
            strict=True,
        )
    )
    if (
        tuple(row.source_date for row in rows) != fit_request.selected_return_dates
        or tuple(row.ordered_log_returns for row in rows) != fit_request.return_matrix
        or any(
            len(row.ordered_log_returns) != len(fit_request.ordered_risk_factor_ids) for row in rows
        )
        or len({row.scenario_id for row in rows}) != count
        or abs(math.fsum(row.scenario_weight for row in rows) - 1.0) > 1e-12
    ):
        raise _error("HISTORICAL_SIMULATION_RECONCILIATION_FAILED", "scenarios")

    common = {
        "child_calculation_id": request.child_calculation_id,
        "equal_weight_policy_id": EQUAL_WEIGHT_POLICY_ID,
        "evaluation_algorithm_id": EMPIRICAL_HISTORICAL_ENUMERATION_ID,
        "evaluation_method": EvaluationMethod.EMPIRICAL_HISTORICAL.value,
        "fitted_model_id": fitted_model.fitted_model_id,
        "horizon": Horizon.ONE_US_SESSION.value,
        "model_id": fitted_model.descriptor.model_id,
        "observed_scenario_count": count,
        "ordered_risk_factor_ids": list(fit_request.ordered_risk_factor_ids),
        "return_snapshot_id": fit_request.return_snapshot_id,
        "scenario_id_policy_id": HISTORICAL_SCENARIO_ID_POLICY_ID,
        "scenarios": [row.canonical_payload() for row in rows],
        "unchanged_row_policy_id": UNCHANGED_ROW_POLICY_ID,
    }
    return HistoricalReturnScenarioSet(
        model_id=fitted_model.descriptor.model_id,
        fitted_model_id=fitted_model.fitted_model_id,
        child_calculation_id=request.child_calculation_id,
        return_snapshot_id=fit_request.return_snapshot_id,
        ordered_risk_factor_ids=fit_request.ordered_risk_factor_ids,
        scenarios=rows,
        evaluation_method=EvaluationMethod.EMPIRICAL_HISTORICAL,
        horizon=Horizon.ONE_US_SESSION,
        evaluation_algorithm_id=EMPIRICAL_HISTORICAL_ENUMERATION_ID,
        unchanged_row_policy_id=UNCHANGED_ROW_POLICY_ID,
        equal_weight_policy_id=EQUAL_WEIGHT_POLICY_ID,
        scenario_id_policy_id=HISTORICAL_SCENARIO_ID_POLICY_ID,
        observed_scenario_count=count,
        scenario_set_id=canonical_sha256_id(common),
    )


def _v2_observed_rows(fitted_model: FittedModel) -> tuple[ObservedReturnRow, ...]:
    fit = fitted_model.fit_request
    indices = fit.ordered_source_schedule_indices
    source_ids = fit.source_return_id_matrix
    if indices is None or source_ids is None:
        raise _error("HISTORICAL_SIMULATION_LINEAGE_MISMATCH", "source_lineage")
    rows = tuple(
        ObservedReturnRow(
            return_snapshot_id=fit.return_snapshot_id,
            source_session=session,
            source_schedule_index=indices[index],
            ordered_risk_factor_ids=fit.ordered_risk_factor_ids,
            ordered_source_return_ids=source_ids[index],
            ordered_log_returns=fit.return_matrix[index],
        )
        for index, session in enumerate(fit.selected_return_dates)
    )
    if (
        tuple(row.source_session for row in rows) != fit.selected_return_dates
        or tuple(row.source_schedule_index for row in rows) != indices
        or tuple(row.ordered_source_return_ids for row in rows) != source_ids
        or tuple(row.ordered_log_returns for row in rows) != fit.return_matrix
    ):
        raise _error("HISTORICAL_SIMULATION_LINEAGE_MISMATCH", "observed_rows")
    return rows


def _validate_v2_evaluation(
    *,
    fitted_model: object,
    request: object,
    method: EvaluationMethod,
) -> tuple[
    FittedModel, ModelEvaluationRequest, HistoricalMultiHorizonState, tuple[ObservedReturnRow, ...]
]:
    if type(fitted_model) is not FittedModel or type(request) is not ModelEvaluationRequest:
        raise _error("HISTORICAL_SIMULATION_INPUT_INVALID", "fitted_model_request")
    fitted = fitted_model
    checked_request = request
    if (
        fitted.descriptor.model_family is not ModelFamily.HISTORICAL_SIMULATION
        or fitted.descriptor.model_semantic_version != "2.0.0"
        or type(fitted.fitted_state) is not HistoricalMultiHorizonState
    ):
        raise _error("HISTORICAL_SIMULATION_INPUT_INVALID", "fitted_state")
    try:
        capability = validate_evaluation_request(fitted.descriptor, fitted, checked_request)
    except ModelContractError as exc:
        raise HistoricalSimulationError(exc.code, field=exc.field) from None
    expected_algorithm = (
        DIRECT_HISTORICAL_10D_ENUMERATION_ID
        if method is EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL
        else EMPIRICAL_HISTORICAL_ENUMERATION_ID
    )
    expected_horizon = (
        Horizon.TEN_US_SESSIONS
        if method is EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL
        else Horizon.ONE_US_SESSION
    )
    if (
        capability.evaluation_method is not method
        or capability.evaluation_algorithm_id != expected_algorithm
        or checked_request.horizon is not expected_horizon
    ):
        raise _error("HISTORICAL_SIMULATION_INPUT_INVALID", "capability")
    return fitted, checked_request, fitted.fitted_state, _v2_observed_rows(fitted)


def _enumerate_historical_v2(
    *,
    fitted_model: object,
    request: object,
    method: EvaluationMethod,
) -> HistoricalV2ScenarioSet:
    fitted, checked_request, state, observed = _validate_v2_evaluation(
        fitted_model=fitted_model,
        request=request,
        method=method,
    )
    direct = method is EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL
    if direct and state.ten_session_availability is TenSessionAvailability.FAILED:
        if state.ten_session_reason_code is None:  # pragma: no cover - state invariant
            raise _error("MODEL_TEN_SESSION_STATE_INVALID", "ten_session_reason_code")
        raise _error(state.ten_session_reason_code, "ten_session_availability")
    if direct and state.ten_session_availability is not TenSessionAvailability.AVAILABLE:
        raise _error("MODEL_TEN_SESSION_STATE_INVALID", "ten_session_availability")
    count = 1241 if direct else len(observed)
    block_size = 10 if direct else 1
    weight = 1.0 / count
    factors = fitted.fit_request.ordered_risk_factor_ids
    algorithm = (
        DIRECT_HISTORICAL_10D_ENUMERATION_ID if direct else EMPIRICAL_HISTORICAL_ENUMERATION_ID
    )
    horizon = Horizon.TEN_US_SESSIONS if direct else Horizon.ONE_US_SESSION
    scenarios: list[HistoricalV2Scenario] = []
    entries: list[ScenarioSetEntry] = []
    for enumeration_index in range(count):
        source_rows = observed[enumeration_index : enumeration_index + block_size]
        sessions = tuple(row.source_session for row in source_rows)
        row_ids = tuple(row.observed_return_row_id for row in source_rows)
        returns = tuple(
            math.fsum(row.ordered_log_returns[factor_index] for row in source_rows)
            for factor_index in range(len(factors))
        )
        scenario_id = (
            f"direct-hs-10d-{sessions[0].isoformat()}--{sessions[-1].isoformat()}"
            if direct
            else historical_scenario_id(sessions[0])
        )
        vector = ScenarioVectorIdentity(
            child_calculation_id=checked_request.child_calculation_id,
            model_id=fitted.descriptor.model_id,
            fitted_model_id=fitted.fitted_model_id,
            evaluation_method=method,
            evaluation_algorithm_id=algorithm,
            horizon=horizon,
            scenario_id=scenario_id,
            enumeration_index=enumeration_index,
            return_snapshot_id=fitted.fit_request.return_snapshot_id,
            ordered_risk_factor_ids=factors,
            ordered_source_session_ids=sessions,
            ordered_source_row_ids=row_ids,
            ordered_joint_log_returns=returns,
            ordered_fhs_variance_path=None,
        )
        scenarios.append(HistoricalV2Scenario(vector_identity=vector, weight=weight))
        entries.append(
            ScenarioSetEntry(
                scenario_id=scenario_id,
                scenario_vector_id=vector.scenario_vector_id,
                enumeration_index=enumeration_index,
                weight=weight,
                ordered_source_session_ids=sessions,
                ordered_source_row_ids=row_ids,
            )
        )
    identity = ScenarioSetIdentity(
        child_calculation_id=checked_request.child_calculation_id,
        model_id=fitted.descriptor.model_id,
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=method,
        evaluation_algorithm_id=algorithm,
        horizon=horizon,
        enumeration_policy_id=algorithm,
        weight_policy_id=(TEN_SESSION_WEIGHT_POLICY_ID if direct else EQUAL_WEIGHT_POLICY_ID),
        return_snapshot_id=fitted.fit_request.return_snapshot_id,
        ordered_risk_factor_ids=factors,
        ordered_scenarios=tuple(entries),
    )
    return HistoricalV2ScenarioSet(
        scenario_set_identity=identity,
        scenarios=tuple(scenarios),
        scenario_id_policy_id=(
            DIRECT_HISTORICAL_TEN_SESSION_SCENARIO_ID_POLICY_ID
            if direct
            else HISTORICAL_V2_ONE_SESSION_SCENARIO_ID_POLICY_ID
        ),
        _observed_rows=observed,
    )


def enumerate_historical_v2_one_session_scenarios(
    *,
    fitted_model: object,
    request: object,
) -> HistoricalV2ScenarioSet:
    """Enumerate unchanged semantic-v2 observed rows with D120 identities."""

    return _enumerate_historical_v2(
        fitted_model=fitted_model,
        request=request,
        method=EvaluationMethod.EMPIRICAL_HISTORICAL,
    )


def enumerate_direct_historical_ten_session_scenarios(
    *,
    fitted_model: object,
    request: object,
) -> HistoricalV2ScenarioSet:
    """Enumerate all 1,241 exact non-circular observed ten-session blocks."""

    return _enumerate_historical_v2(
        fitted_model=fitted_model,
        request=request,
        method=EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
    )


__all__ = [
    "HISTORICAL_SCENARIO_ID_POLICY_ID",
    "HISTORICAL_V2_ONE_SESSION_SCENARIO_ID_POLICY_ID",
    "DIRECT_HISTORICAL_TEN_SESSION_SCENARIO_ID_POLICY_ID",
    "HistoricalReturnScenario",
    "HistoricalReturnScenarioSet",
    "HistoricalSimulationError",
    "HistoricalV2Scenario",
    "HistoricalV2ScenarioSet",
    "enumerate_direct_historical_ten_session_scenarios",
    "enumerate_historical_return_scenarios",
    "enumerate_historical_v2_one_session_scenarios",
    "historical_scenario_id",
]
