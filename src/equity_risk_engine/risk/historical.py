"""Common finite-tail risk over valued plain Historical Simulation scenarios."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Final

from equity_risk_engine.domain.vocabulary import FailureCode, ResultAvailability
from equity_risk_engine.models.contracts import EvaluationMethod, Horizon
from equity_risk_engine.risk.contributions import (
    SCENARIO_VAR_CONTRIBUTION_REASON,
    ScenarioContributionError,
    ScenarioESContributionResult,
    calculate_scenario_es_contributions,
)
from equity_risk_engine.risk.tails import (
    WeightedExpectedShortfallResult,
    WeightedLossDistribution,
    WeightedLossScenario,
    WeightedRiskError,
    WeightedVaRResult,
    WeightNormalizationEvidence,
    weighted_expected_shortfall,
    weighted_var,
)
from equity_risk_engine.valuation.historical import (
    HistoricalValuedScenario,
    HistoricalValuedScenarioSet,
)

HISTORICAL_REQUIRED_VAR_CONFIDENCES: Final = (0.95, 0.975, 0.99)
HISTORICAL_REQUIRED_ES_CONFIDENCES: Final = (0.975, 0.99)


class HistoricalRiskError(ValueError):
    """Stable fail-closed Historical Simulation risk error."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> HistoricalRiskError:
    return HistoricalRiskError(FailureCode(code), field=field)


def _tail_set_id(confidence_level: float) -> str:
    return f"historical-es-tail-{int(round(confidence_level * 10_000)):05d}"


@dataclass(frozen=True, slots=True)
class HistoricalTailPosition:
    component_type: str
    component_id: str
    group_id: str
    signed_pnl: float
    loss: float

    def canonical_payload(self) -> dict[str, object]:
        return {
            "component_id": self.component_id,
            "component_type": self.component_type,
            "group_id": self.group_id,
            "loss": self.loss,
            "signed_pnl": self.signed_pnl,
        }


@dataclass(frozen=True, slots=True)
class HistoricalTailScenario:
    confidence_level: float
    tail_set_id: str
    tail_rank: int
    scenario_id: str
    source_date: date
    loss: float
    signed_portfolio_pnl: float
    original_scenario_weight: float
    es_consumed_weight: float
    es_consumed_fraction: float
    selection_reason: str
    scenario_vector_id: str
    scenario_valuation_id: str
    positions: tuple[HistoricalTailPosition, ...]

    def canonical_payload(self) -> dict[str, object]:
        return {
            "confidence_level": self.confidence_level,
            "es_consumed_fraction": self.es_consumed_fraction,
            "es_consumed_weight": self.es_consumed_weight,
            "loss": self.loss,
            "original_scenario_weight": self.original_scenario_weight,
            "positions": [row.canonical_payload() for row in self.positions],
            "scenario_id": self.scenario_id,
            "scenario_valuation_id": self.scenario_valuation_id,
            "scenario_vector_id": self.scenario_vector_id,
            "selection_reason": self.selection_reason,
            "signed_portfolio_pnl": self.signed_portfolio_pnl,
            "source_date": self.source_date,
            "tail_rank": self.tail_rank,
            "tail_set_id": self.tail_set_id,
        }


@dataclass(frozen=True, slots=True)
class HistoricalVaRMeasure:
    result: WeightedVaRResult
    contribution_availability: ResultAvailability
    contribution_reason: str

    def canonical_payload(self) -> dict[str, object]:
        return {
            "contribution_availability": self.contribution_availability.value,
            "contribution_reason": self.contribution_reason,
            "risk": self.result.canonical_payload(),
        }


@dataclass(frozen=True, slots=True)
class HistoricalESMeasure:
    result: WeightedExpectedShortfallResult
    contributions: ScenarioESContributionResult
    tail_scenarios: tuple[HistoricalTailScenario, ...]
    contribution_availability: ResultAvailability

    def canonical_payload(self) -> dict[str, object]:
        return {
            "contribution_availability": self.contribution_availability.value,
            "contributions": self.contributions.canonical_payload(),
            "risk": self.result.canonical_payload(),
            "tail_scenarios": [row.canonical_payload() for row in self.tail_scenarios],
        }


@dataclass(frozen=True, slots=True)
class HistoricalRiskResult:
    model_id: str
    fitted_model_id: str
    evaluation_method: EvaluationMethod
    horizon: Horizon
    return_snapshot_id: str
    market_scenario_set_id: str
    valued_scenario_set_id: str
    valuation_origin_id: str
    portfolio_snapshot_id: str
    market_snapshot_id: str
    ordered_risk_factor_ids: tuple[str, ...]
    ordered_group_ids: tuple[str, ...]
    current_portfolio_value: float
    gross_market_exposure: float
    observed_scenario_count: int
    weight_normalization: WeightNormalizationEvidence
    var_measures: tuple[HistoricalVaRMeasure, ...]
    es_measures: tuple[HistoricalESMeasure, ...]

    def canonical_payload(self) -> dict[str, object]:
        return {
            "current_portfolio_value": self.current_portfolio_value,
            "es_measures": [row.canonical_payload() for row in self.es_measures],
            "evaluation_method": self.evaluation_method.value,
            "fitted_model_id": self.fitted_model_id,
            "gross_market_exposure": self.gross_market_exposure,
            "horizon": self.horizon.value,
            "market_scenario_set_id": self.market_scenario_set_id,
            "market_snapshot_id": self.market_snapshot_id,
            "model_id": self.model_id,
            "observed_scenario_count": self.observed_scenario_count,
            "ordered_group_ids": list(self.ordered_group_ids),
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "portfolio_snapshot_id": self.portfolio_snapshot_id,
            "return_snapshot_id": self.return_snapshot_id,
            "valuation_origin_id": self.valuation_origin_id,
            "valued_scenario_set_id": self.valued_scenario_set_id,
            "var_measures": [row.canonical_payload() for row in self.var_measures],
            "weight_normalization": self.weight_normalization.canonical_payload(),
        }


def _validated_distribution(
    valued: HistoricalValuedScenarioSet,
) -> WeightedLossDistribution:
    count = len(valued.scenarios)
    if count == 0:
        raise _error("HISTORICAL_RISK_INPUT_INVALID", "scenarios")
    expected_weight = 1.0 / count
    seen: set[str] = set()
    prior_date: date | None = None
    for row in valued.scenarios:
        if (
            type(row) is not HistoricalValuedScenario
            or row.scenario_id in seen
            or (prior_date is not None and row.source_date <= prior_date)
            or row.scenario_weight != expected_weight
            or not math.isfinite(row.signed_portfolio_pnl)
            or not math.isfinite(row.portfolio_loss)
            or row.portfolio_loss != -row.signed_portfolio_pnl
        ):
            raise _error("HISTORICAL_RISK_INPUT_INVALID", "scenarios")
        seen.add(row.scenario_id)
        prior_date = row.source_date
    if abs(math.fsum(row.scenario_weight for row in valued.scenarios) - 1.0) > 1e-12:
        raise _error("HISTORICAL_RISK_WEIGHT_INVALID", "scenario_weight")
    try:
        return WeightedLossDistribution(
            tuple(
                WeightedLossScenario(
                    scenario_id=row.scenario_id,
                    loss=row.portfolio_loss,
                    weight=row.scenario_weight,
                )
                for row in valued.scenarios
            )
        )
    except WeightedRiskError as exc:
        raise HistoricalRiskError(exc.code, field=exc.field) from None


def _tail_rows(
    *,
    valued: HistoricalValuedScenarioSet,
    result: WeightedExpectedShortfallResult,
) -> tuple[HistoricalTailScenario, ...]:
    by_id = {row.scenario_id: row for row in valued.scenarios}
    allocations = sorted(
        result.tail_allocations,
        key=lambda row: (-row.loss, row.scenario_id),
    )
    rows: list[HistoricalTailScenario] = []
    for rank, allocation in enumerate(allocations, start=1):
        scenario = by_id.get(allocation.scenario_id)
        if scenario is None:
            raise _error("HISTORICAL_RISK_TAIL_MISMATCH", "scenario_id")
        positions = tuple(
            HistoricalTailPosition(
                component_type="POSITION",
                component_id=holding.security_id,
                group_id=holding.group_id,
                signed_pnl=holding.signed_pnl,
                loss=-holding.signed_pnl,
            )
            for holding in scenario.holdings
        ) + (
            HistoricalTailPosition(
                component_type="CASH",
                component_id="USD_CASH",
                group_id="CASH",
                signed_pnl=0.0,
                loss=0.0,
            ),
        )
        rows.append(
            HistoricalTailScenario(
                confidence_level=result.confidence_level,
                tail_set_id=_tail_set_id(result.confidence_level),
                tail_rank=rank,
                scenario_id=scenario.scenario_id,
                source_date=scenario.source_date,
                loss=scenario.portfolio_loss,
                signed_portfolio_pnl=scenario.signed_portfolio_pnl,
                original_scenario_weight=scenario.scenario_weight,
                es_consumed_weight=allocation.consumed_weight,
                es_consumed_fraction=allocation.consumed_fraction,
                selection_reason=(
                    "PROPORTIONAL_BOUNDARY_MASS"
                    if allocation.consumed_fraction < 1.0
                    else "FULL_TAIL_MASS"
                ),
                scenario_vector_id=scenario.scenario_vector_id,
                scenario_valuation_id=scenario.scenario_valuation_id,
                positions=positions,
            )
        )
    return tuple(rows)


def calculate_historical_risk(*, valued_scenarios: object) -> HistoricalRiskResult:
    """Calculate the fixed M3 grid through the common weighted-tail primitives only."""

    if type(valued_scenarios) is not HistoricalValuedScenarioSet:
        raise _error("HISTORICAL_RISK_INPUT_INVALID", "valued_scenarios")
    valued = valued_scenarios
    distribution = _validated_distribution(valued)
    try:
        var_results = tuple(
            weighted_var(distribution, confidence_level=confidence)
            for confidence in HISTORICAL_REQUIRED_VAR_CONFIDENCES
        )
        es_results = tuple(
            weighted_expected_shortfall(distribution, confidence_level=confidence)
            for confidence in HISTORICAL_REQUIRED_ES_CONFIDENCES
        )
        var_measures = tuple(
            HistoricalVaRMeasure(
                result=result,
                contribution_availability=ResultAvailability.NOT_APPLICABLE,
                contribution_reason=SCENARIO_VAR_CONTRIBUTION_REASON,
            )
            for result in var_results
        )
        es_measures = tuple(
            HistoricalESMeasure(
                result=result,
                contributions=calculate_scenario_es_contributions(
                    valued_scenarios=valued,
                    expected_shortfall=result,
                ),
                tail_scenarios=_tail_rows(valued=valued, result=result),
                contribution_availability=ResultAvailability.AVAILABLE,
            )
            for result in es_results
        )
    except WeightedRiskError as exc:
        raise HistoricalRiskError(exc.code, field=exc.field) from None
    except ScenarioContributionError as exc:
        raise HistoricalRiskError(exc.code, field=exc.field) from None
    return HistoricalRiskResult(
        model_id=valued.model_id,
        fitted_model_id=valued.fitted_model_id,
        evaluation_method=EvaluationMethod.EMPIRICAL_HISTORICAL,
        horizon=Horizon.ONE_US_SESSION,
        return_snapshot_id=valued.return_snapshot_id,
        market_scenario_set_id=valued.market_scenario_set_id,
        valued_scenario_set_id=valued.valued_scenario_set_id,
        valuation_origin_id=valued.valuation_origin_id,
        portfolio_snapshot_id=valued.portfolio_snapshot_id,
        market_snapshot_id=valued.market_snapshot_id,
        ordered_risk_factor_ids=valued.ordered_risk_factor_ids,
        ordered_group_ids=valued.ordered_group_ids,
        current_portfolio_value=valued.current_portfolio_value,
        gross_market_exposure=valued.gross_market_exposure,
        observed_scenario_count=len(valued.scenarios),
        weight_normalization=distribution.normalization,
        var_measures=var_measures,
        es_measures=es_measures,
    )


__all__ = [
    "HISTORICAL_REQUIRED_ES_CONFIDENCES",
    "HISTORICAL_REQUIRED_VAR_CONFIDENCES",
    "HistoricalESMeasure",
    "HistoricalRiskError",
    "HistoricalRiskResult",
    "HistoricalTailPosition",
    "HistoricalTailScenario",
    "HistoricalVaRMeasure",
    "calculate_historical_risk",
]
