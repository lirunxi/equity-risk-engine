"""Deterministic one-session Historical Simulation return enumeration.

This boundary owns immutable market-return scenarios only.  It preserves each
selected aligned row unchanged and carries no portfolio, valuation, P&L, or risk
meaning.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Final

from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.models.contracts import (
    EMPIRICAL_HISTORICAL_ENUMERATION_ID,
    EQUAL_WEIGHT_POLICY_ID,
    UNCHANGED_ROW_POLICY_ID,
    EvaluationMethod,
    FittedModel,
    HistoricalWindowState,
    Horizon,
    ModelContractError,
    ModelEvaluationRequest,
    ModelFamily,
    validate_evaluation_request,
)

HISTORICAL_SCENARIO_ID_POLICY_ID: Final = "HISTORICAL_SOURCE_DATE_SCENARIO_ID_V1"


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


__all__ = [
    "HISTORICAL_SCENARIO_ID_POLICY_ID",
    "HistoricalReturnScenario",
    "HistoricalReturnScenarioSet",
    "HistoricalSimulationError",
    "enumerate_historical_return_scenarios",
    "historical_scenario_id",
]
