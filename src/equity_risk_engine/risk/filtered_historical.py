"""Common weighted risk over deterministic one-session FHS valuations."""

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
from equity_risk_engine.risk.source_tail import (
    SourceInterval,
    SourceTailError,
    SourceTailEvidence,
    source_tail_for_es,
    source_tail_for_var,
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
from equity_risk_engine.valuation.filtered_historical import FhsValuedScenarioSet

FHS_ONE_SESSION_VAR_CONFIDENCES: Final = (0.95, 0.975, 0.99)
FHS_ONE_SESSION_ES_CONFIDENCES: Final = (0.975, 0.99)
FHS_TEN_SESSION_VAR_CONFIDENCES: Final = (0.975, 0.99)
FHS_TEN_SESSION_ES_CONFIDENCES: Final = (0.975,)


class FilteredHistoricalRiskError(ValueError):
    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> FilteredHistoricalRiskError:
    return FilteredHistoricalRiskError(FailureCode(code), field=field)


@dataclass(frozen=True, slots=True)
class FhsTailPosition:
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
class FhsTailScenario:
    confidence_level: float
    tail_set_id: str
    tail_rank: int
    scenario_id: str
    scenario_vector_id: str
    scenario_valuation_id: str
    source_session: date
    source_end_session: date
    source_schedule_index: int
    source_end_schedule_index: int
    source_row_id: str
    source_end_row_id: str
    loss: float
    signed_portfolio_pnl: float
    original_scenario_weight: float
    selected_weight: float
    selected_fraction: float
    positions: tuple[FhsTailPosition, ...]

    def canonical_payload(self) -> dict[str, object]:
        return {
            "confidence_level": self.confidence_level,
            "loss": self.loss,
            "original_scenario_weight": self.original_scenario_weight,
            "positions": [row.canonical_payload() for row in self.positions],
            "scenario_id": self.scenario_id,
            "scenario_valuation_id": self.scenario_valuation_id,
            "scenario_vector_id": self.scenario_vector_id,
            "selected_fraction": self.selected_fraction,
            "selected_weight": self.selected_weight,
            "signed_portfolio_pnl": self.signed_portfolio_pnl,
            "source_row_id": self.source_row_id,
            "source_end_row_id": self.source_end_row_id,
            "source_end_schedule_index": self.source_end_schedule_index,
            "source_end_session": self.source_end_session,
            "source_schedule_index": self.source_schedule_index,
            "source_session": self.source_session,
            "tail_rank": self.tail_rank,
            "tail_set_id": self.tail_set_id,
        }


@dataclass(frozen=True, slots=True)
class FhsVaRMeasure:
    result: WeightedVaRResult
    contribution_availability: ResultAvailability
    contribution_reason: str
    source_tail: SourceTailEvidence | None

    def canonical_payload(self) -> dict[str, object]:
        return {
            "contribution_availability": self.contribution_availability.value,
            "contribution_reason": self.contribution_reason,
            "risk": self.result.canonical_payload(),
            "source_tail": None
            if self.source_tail is None
            else self.source_tail.canonical_payload(),
        }


@dataclass(frozen=True, slots=True)
class FhsESMeasure:
    result: WeightedExpectedShortfallResult
    contributions: ScenarioESContributionResult
    tail_scenarios: tuple[FhsTailScenario, ...]
    source_tail: SourceTailEvidence
    contribution_availability: ResultAvailability

    def canonical_payload(self) -> dict[str, object]:
        return {
            "contribution_availability": self.contribution_availability.value,
            "contributions": self.contributions.canonical_payload(),
            "risk": self.result.canonical_payload(),
            "source_tail": self.source_tail.canonical_payload(),
            "tail_scenarios": [row.canonical_payload() for row in self.tail_scenarios],
        }


@dataclass(frozen=True, slots=True)
class FhsOneSessionRiskResult:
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
    var_measures: tuple[FhsVaRMeasure, ...]
    es_measures: tuple[FhsESMeasure, ...]
    fallback_factor_ids: tuple[str, ...]
    finding_codes: tuple[str, ...]

    def canonical_payload(self) -> dict[str, object]:
        return {
            "current_portfolio_value": self.current_portfolio_value,
            "es_measures": [row.canonical_payload() for row in self.es_measures],
            "evaluation_method": self.evaluation_method.value,
            "fallback_factor_ids": list(self.fallback_factor_ids),
            "finding_codes": list(self.finding_codes),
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


@dataclass(frozen=True, slots=True)
class FhsTenSessionRiskResult(FhsOneSessionRiskResult):
    """Closed stored 10D VaR/ES grid over exact recursive FHS blocks."""


def _distribution(valued: FhsValuedScenarioSet) -> WeightedLossDistribution:
    if not valued.scenarios:
        raise _error("FHS_RISK_INPUT_INVALID", "scenarios")
    expected_weight = 1.0 / len(valued.scenarios)
    if (
        tuple(row.enumeration_index for row in valued.scenarios)
        != tuple(range(len(valued.scenarios)))
        or len({row.scenario_id for row in valued.scenarios}) != len(valued.scenarios)
        or any(row.scenario_weight != expected_weight for row in valued.scenarios)
        or any(
            row.portfolio_loss != -row.signed_portfolio_pnl or not math.isfinite(row.portfolio_loss)
            for row in valued.scenarios
        )
        or any(
            right.source_schedule_index <= left.source_schedule_index
            for left, right in zip(valued.scenarios, valued.scenarios[1:], strict=False)
        )
        or abs(math.fsum(row.scenario_weight for row in valued.scenarios) - 1.0) > 1e-12
    ):
        raise _error("FHS_RISK_INPUT_INVALID", "scenarios")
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
        raise FilteredHistoricalRiskError(exc.code, field=exc.field) from None


def _intervals(valued: FhsValuedScenarioSet) -> tuple[SourceInterval, ...]:
    return tuple(
        SourceInterval(
            scenario_id=row.scenario_id,
            source_start_session=row.source_session,
            source_end_session=row.source_end_session,
            source_start_schedule_index=row.source_schedule_index,
            source_end_schedule_index=row.source_end_schedule_index,
        )
        for row in valued.scenarios
    )


def _tail_rows(
    valued: FhsValuedScenarioSet,
    result: WeightedExpectedShortfallResult,
) -> tuple[FhsTailScenario, ...]:
    by_id = {row.scenario_id: row for row in valued.scenarios}
    output = []
    for rank, allocation in enumerate(
        sorted(result.tail_allocations, key=lambda row: (-row.loss, row.scenario_id)),
        start=1,
    ):
        row = by_id.get(allocation.scenario_id)
        if row is None:
            raise _error("FHS_RISK_TAIL_MISMATCH", "scenario_id")
        output.append(
            FhsTailScenario(
                confidence_level=result.confidence_level,
                tail_set_id=f"tail-set-es-{int(round(result.confidence_level * 10_000)):05d}",
                tail_rank=rank,
                scenario_id=row.scenario_id,
                scenario_vector_id=row.scenario_vector_id,
                scenario_valuation_id=row.scenario_valuation_id,
                source_session=row.source_session,
                source_end_session=row.source_end_session,
                source_schedule_index=row.source_schedule_index,
                source_end_schedule_index=row.source_end_schedule_index,
                source_row_id=row.source_row_id,
                source_end_row_id=row.source_end_row_id,
                loss=row.portfolio_loss,
                signed_portfolio_pnl=row.signed_portfolio_pnl,
                original_scenario_weight=row.scenario_weight,
                selected_weight=allocation.consumed_weight,
                selected_fraction=allocation.consumed_fraction,
                positions=tuple(
                    FhsTailPosition(
                        component_type="POSITION",
                        component_id=holding.security_id,
                        group_id=holding.group_id,
                        signed_pnl=holding.signed_pnl,
                        loss=-holding.signed_pnl,
                    )
                    for holding in row.holdings
                )
                + (
                    FhsTailPosition(
                        component_type="CASH",
                        component_id="USD_CASH",
                        group_id="CASH",
                        signed_pnl=0.0,
                        loss=0.0,
                    ),
                ),
            )
        )
    return tuple(output)


def calculate_fhs_one_session_risk(*, valued_scenarios: object) -> FhsOneSessionRiskResult:
    """Calculate the closed 1D grid using only common weighted-tail primitives."""

    if type(valued_scenarios) is not FhsValuedScenarioSet:
        raise _error("FHS_RISK_INPUT_INVALID", "valued_scenarios")
    valued = valued_scenarios
    if (
        valued.evaluation_method is not EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D
        or valued.horizon is not Horizon.ONE_US_SESSION
    ):
        raise _error("FHS_RISK_INPUT_INVALID", "evaluation_method_horizon")
    var_measures, es_measures, distribution = _calculate_fhs_measures(
        valued=valued,
        var_confidences=FHS_ONE_SESSION_VAR_CONFIDENCES,
        es_confidences=FHS_ONE_SESSION_ES_CONFIDENCES,
    )
    return FhsOneSessionRiskResult(
        model_id=valued.model_id,
        fitted_model_id=valued.fitted_model_id,
        evaluation_method=valued.evaluation_method,
        horizon=valued.horizon,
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
        fallback_factor_ids=valued.fallback_factor_ids,
        finding_codes=valued.finding_codes,
    )


def calculate_fhs_ten_session_risk(*, valued_scenarios: object) -> FhsTenSessionRiskResult:
    """Calculate stored 97.5/99 VaR and 97.5 ES for exact recursive FHS blocks."""

    if type(valued_scenarios) is not FhsValuedScenarioSet:
        raise _error("FHS_RISK_INPUT_INVALID", "valued_scenarios")
    valued = valued_scenarios
    if (
        valued.evaluation_method
        is not EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D
        or valued.horizon is not Horizon.TEN_US_SESSIONS
        or len(valued.scenarios) != 1241
    ):
        raise _error("FHS_RISK_INPUT_INVALID", "evaluation_method_horizon")
    var_measures, es_measures, distribution = _calculate_fhs_measures(
        valued=valued,
        var_confidences=FHS_TEN_SESSION_VAR_CONFIDENCES,
        es_confidences=FHS_TEN_SESSION_ES_CONFIDENCES,
    )
    return FhsTenSessionRiskResult(
        model_id=valued.model_id,
        fitted_model_id=valued.fitted_model_id,
        evaluation_method=valued.evaluation_method,
        horizon=valued.horizon,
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
        fallback_factor_ids=valued.fallback_factor_ids,
        finding_codes=valued.finding_codes,
    )


def _calculate_fhs_measures(
    *,
    valued: FhsValuedScenarioSet,
    var_confidences: tuple[float, ...],
    es_confidences: tuple[float, ...],
) -> tuple[
    tuple[FhsVaRMeasure, ...],
    tuple[FhsESMeasure, ...],
    WeightedLossDistribution,
]:
    distribution = _distribution(valued)
    intervals = _intervals(valued)
    try:
        var_results = tuple(
            weighted_var(distribution, confidence_level=confidence)
            for confidence in var_confidences
        )
        es_results = tuple(
            weighted_expected_shortfall(distribution, confidence_level=confidence)
            for confidence in es_confidences
        )
        var_measures = tuple(
            FhsVaRMeasure(
                result=result,
                contribution_availability=ResultAvailability.NOT_APPLICABLE,
                contribution_reason=SCENARIO_VAR_CONTRIBUTION_REASON,
                source_tail=(
                    source_tail_for_var(
                        distribution=distribution,
                        result=result,
                        intervals=intervals,
                    )
                    if result.confidence_level == 0.99
                    else None
                ),
            )
            for result in var_results
        )
        es_measures = tuple(
            FhsESMeasure(
                result=result,
                contributions=calculate_scenario_es_contributions(
                    valued_scenarios=valued,
                    expected_shortfall=result,
                ),
                tail_scenarios=_tail_rows(valued, result),
                source_tail=source_tail_for_es(
                    distribution=distribution,
                    result=result,
                    intervals=intervals,
                ),
                contribution_availability=ResultAvailability.AVAILABLE,
            )
            for result in es_results
        )
    except (WeightedRiskError, ScenarioContributionError, SourceTailError) as exc:
        raise FilteredHistoricalRiskError(exc.code, field=exc.field) from None
    return var_measures, es_measures, distribution


__all__ = [
    "FHS_ONE_SESSION_ES_CONFIDENCES",
    "FHS_ONE_SESSION_VAR_CONFIDENCES",
    "FHS_TEN_SESSION_ES_CONFIDENCES",
    "FHS_TEN_SESSION_VAR_CONFIDENCES",
    "FhsESMeasure",
    "FhsOneSessionRiskResult",
    "FhsTailScenario",
    "FhsTailPosition",
    "FhsTenSessionRiskResult",
    "FhsVaRMeasure",
    "FilteredHistoricalRiskError",
    "calculate_fhs_one_session_risk",
    "calculate_fhs_ten_session_risk",
]
