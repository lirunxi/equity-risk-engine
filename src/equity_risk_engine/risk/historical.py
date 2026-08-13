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
from equity_risk_engine.valuation.historical import (
    HistoricalV2ValuedScenario,
    HistoricalV2ValuedScenarioSet,
    HistoricalValuedScenario,
    HistoricalValuedScenarioSet,
)

HISTORICAL_REQUIRED_VAR_CONFIDENCES: Final = (0.95, 0.975, 0.99)
HISTORICAL_REQUIRED_ES_CONFIDENCES: Final = (0.975, 0.99)
HISTORICAL_V2_ONE_SESSION_VAR_CONFIDENCES: Final = (0.95, 0.975, 0.99)
HISTORICAL_V2_ONE_SESSION_ES_CONFIDENCES: Final = (0.975, 0.99)
DIRECT_HISTORICAL_TEN_SESSION_VAR_CONFIDENCES: Final = (0.975, 0.99)
DIRECT_HISTORICAL_TEN_SESSION_ES_CONFIDENCES: Final = (0.975,)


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


@dataclass(frozen=True, slots=True)
class HistoricalV2TailPosition:
    """One signed position or explicit zero-cash member in a v2 ES tail row."""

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
class HistoricalV2TailScenario:
    """One exact consumed v2 ES tail scenario with complete source endpoints."""

    confidence_level: float
    tail_set_id: str
    tail_rank: int
    scenario_id: str
    scenario_vector_id: str
    valuation_vector_id: str
    scenario_valuation_id: str
    source_start_session: date
    source_end_session: date
    source_start_schedule_index: int
    source_end_schedule_index: int
    ordered_source_row_ids: tuple[str, ...]
    loss: float
    signed_portfolio_pnl: float
    original_scenario_weight: float
    selected_weight: float
    selected_fraction: float
    positions: tuple[HistoricalV2TailPosition, ...]

    def canonical_payload(self) -> dict[str, object]:
        return {
            "confidence_level": self.confidence_level,
            "loss": self.loss,
            "ordered_source_row_ids": list(self.ordered_source_row_ids),
            "original_scenario_weight": self.original_scenario_weight,
            "positions": [row.canonical_payload() for row in self.positions],
            "scenario_id": self.scenario_id,
            "scenario_valuation_id": self.scenario_valuation_id,
            "scenario_vector_id": self.scenario_vector_id,
            "selected_fraction": self.selected_fraction,
            "selected_weight": self.selected_weight,
            "signed_portfolio_pnl": self.signed_portfolio_pnl,
            "source_end_schedule_index": self.source_end_schedule_index,
            "source_end_session": self.source_end_session,
            "source_start_schedule_index": self.source_start_schedule_index,
            "source_start_session": self.source_start_session,
            "tail_rank": self.tail_rank,
            "tail_set_id": self.tail_set_id,
            "valuation_vector_id": self.valuation_vector_id,
        }


@dataclass(frozen=True, slots=True)
class HistoricalV2VaRMeasure:
    result: WeightedVaRResult
    contribution_availability: ResultAvailability
    contribution_reason: str
    source_tail: SourceTailEvidence | None

    def canonical_payload(self) -> dict[str, object]:
        return {
            "contribution_availability": self.contribution_availability.value,
            "contribution_reason": self.contribution_reason,
            "risk": self.result.canonical_payload(),
            "source_tail": (
                None if self.source_tail is None else self.source_tail.canonical_payload()
            ),
        }


@dataclass(frozen=True, slots=True)
class HistoricalV2ESMeasure:
    result: WeightedExpectedShortfallResult
    contributions: ScenarioESContributionResult
    tail_scenarios: tuple[HistoricalV2TailScenario, ...]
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
class HistoricalV2RiskResult:
    """Common-tail result for semantic-v2 1D HS or the direct 10D control."""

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
    var_measures: tuple[HistoricalV2VaRMeasure, ...]
    es_measures: tuple[HistoricalV2ESMeasure, ...]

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


def _validated_v2_distribution(
    valued: HistoricalV2ValuedScenarioSet,
) -> WeightedLossDistribution:
    if not valued.scenarios or any(
        type(row) is not HistoricalV2ValuedScenario for row in valued.scenarios
    ):
        raise _error("HISTORICAL_RISK_INPUT_INVALID", "scenarios")
    expected_weight = 1.0 / len(valued.scenarios)
    if (
        tuple(row.enumeration_index for row in valued.scenarios)
        != tuple(range(len(valued.scenarios)))
        or len({row.scenario_id for row in valued.scenarios}) != len(valued.scenarios)
        or len({row.scenario_vector_id for row in valued.scenarios}) != len(valued.scenarios)
        or len({row.valuation_vector_id for row in valued.scenarios}) != len(valued.scenarios)
        or len({row.scenario_valuation_id for row in valued.scenarios}) != len(valued.scenarios)
        or any(
            row.scenario_weight != expected_weight
            or not math.isfinite(row.signed_portfolio_pnl)
            or not math.isfinite(row.portfolio_loss)
            or row.portfolio_loss != -row.signed_portfolio_pnl
            for row in valued.scenarios
        )
        or abs(math.fsum(row.scenario_weight for row in valued.scenarios) - 1.0) > 1e-12
    ):
        raise _error("HISTORICAL_RISK_INPUT_INVALID", "scenarios")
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


def _v2_source_intervals(
    valued: HistoricalV2ValuedScenarioSet,
) -> tuple[SourceInterval, ...]:
    return tuple(
        SourceInterval(
            scenario_id=row.scenario_id,
            source_start_session=row.source_start_session,
            source_end_session=row.source_end_session,
            source_start_schedule_index=row.source_start_schedule_index,
            source_end_schedule_index=row.source_end_schedule_index,
        )
        for row in valued.scenarios
    )


def _v2_tail_rows(
    valued: HistoricalV2ValuedScenarioSet,
    result: WeightedExpectedShortfallResult,
) -> tuple[HistoricalV2TailScenario, ...]:
    by_id = {row.scenario_id: row for row in valued.scenarios}
    output: list[HistoricalV2TailScenario] = []
    for rank, allocation in enumerate(
        sorted(result.tail_allocations, key=lambda row: (-row.loss, row.scenario_id)),
        start=1,
    ):
        row = by_id.get(allocation.scenario_id)
        if row is None:
            raise _error("HISTORICAL_RISK_TAIL_MISMATCH", "scenario_id")
        output.append(
            HistoricalV2TailScenario(
                confidence_level=result.confidence_level,
                tail_set_id=(f"tail-set-es-{int(round(result.confidence_level * 10_000)):05d}"),
                tail_rank=rank,
                scenario_id=row.scenario_id,
                scenario_vector_id=row.scenario_vector_id,
                valuation_vector_id=row.valuation_vector_id,
                scenario_valuation_id=row.scenario_valuation_id,
                source_start_session=row.source_start_session,
                source_end_session=row.source_end_session,
                source_start_schedule_index=row.source_start_schedule_index,
                source_end_schedule_index=row.source_end_schedule_index,
                ordered_source_row_ids=row.ordered_source_row_ids,
                loss=row.portfolio_loss,
                signed_portfolio_pnl=row.signed_portfolio_pnl,
                original_scenario_weight=row.scenario_weight,
                selected_weight=allocation.consumed_weight,
                selected_fraction=allocation.consumed_fraction,
                positions=tuple(
                    HistoricalV2TailPosition(
                        component_type="POSITION",
                        component_id=holding.security_id,
                        group_id=holding.group_id,
                        signed_pnl=holding.signed_pnl,
                        loss=-holding.signed_pnl,
                    )
                    for holding in row.holdings
                )
                + (
                    HistoricalV2TailPosition(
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


def calculate_historical_v2_risk(*, valued_scenarios: object) -> HistoricalV2RiskResult:
    """Calculate the closed semantic-v2 HS grid through common tail primitives."""

    if type(valued_scenarios) is not HistoricalV2ValuedScenarioSet:
        raise _error("HISTORICAL_RISK_INPUT_INVALID", "valued_scenarios")
    valued = valued_scenarios
    var_confidences: tuple[float, ...]
    es_confidences: tuple[float, ...]
    if (
        valued.evaluation_method is EvaluationMethod.EMPIRICAL_HISTORICAL
        and valued.horizon is Horizon.ONE_US_SESSION
        and 750 <= len(valued.scenarios) <= 1250
    ):
        var_confidences = HISTORICAL_V2_ONE_SESSION_VAR_CONFIDENCES
        es_confidences = HISTORICAL_V2_ONE_SESSION_ES_CONFIDENCES
    elif (
        valued.evaluation_method is EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL
        and valued.horizon is Horizon.TEN_US_SESSIONS
        and len(valued.scenarios) == 1241
    ):
        var_confidences = DIRECT_HISTORICAL_TEN_SESSION_VAR_CONFIDENCES
        es_confidences = DIRECT_HISTORICAL_TEN_SESSION_ES_CONFIDENCES
    else:
        raise _error("HISTORICAL_RISK_INPUT_INVALID", "evaluation_method_horizon")
    distribution = _validated_v2_distribution(valued)
    intervals = _v2_source_intervals(valued)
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
            HistoricalV2VaRMeasure(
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
            HistoricalV2ESMeasure(
                result=result,
                contributions=calculate_scenario_es_contributions(
                    valued_scenarios=valued,
                    expected_shortfall=result,
                ),
                tail_scenarios=_v2_tail_rows(valued, result),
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
        raise HistoricalRiskError(exc.code, field=exc.field) from None
    return HistoricalV2RiskResult(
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
    )


__all__ = [
    "DIRECT_HISTORICAL_TEN_SESSION_ES_CONFIDENCES",
    "DIRECT_HISTORICAL_TEN_SESSION_VAR_CONFIDENCES",
    "HISTORICAL_REQUIRED_ES_CONFIDENCES",
    "HISTORICAL_REQUIRED_VAR_CONFIDENCES",
    "HISTORICAL_V2_ONE_SESSION_ES_CONFIDENCES",
    "HISTORICAL_V2_ONE_SESSION_VAR_CONFIDENCES",
    "HistoricalESMeasure",
    "HistoricalRiskError",
    "HistoricalRiskResult",
    "HistoricalTailPosition",
    "HistoricalTailScenario",
    "HistoricalV2ESMeasure",
    "HistoricalV2RiskResult",
    "HistoricalV2TailPosition",
    "HistoricalV2TailScenario",
    "HistoricalV2VaRMeasure",
    "HistoricalVaRMeasure",
    "calculate_historical_risk",
    "calculate_historical_v2_risk",
]
