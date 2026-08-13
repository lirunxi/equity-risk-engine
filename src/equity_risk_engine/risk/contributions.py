"""Exact-tail scenario Expected Shortfall contribution attribution."""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from typing import Final, cast

from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.risk.tails import (
    BINARY64_RISK_RECONCILIATION_ID,
    EXPLICIT_WEIGHT_NORMALIZATION_ID,
    WEIGHT_TOTAL_TOLERANCE,
    WEIGHTED_EXACT_TAIL_MASS_ES_ID,
    TailMassAllocation,
    WeightedExpectedShortfallResult,
    WeightNormalizationEvidence,
)
from equity_risk_engine.valuation.filtered_historical import FhsValuedScenarioSet
from equity_risk_engine.valuation.historical import (
    HistoricalV2ValuedScenarioSet,
    HistoricalValuedScenarioSet,
)

SCENARIO_ES_CONTRIBUTION_ALGORITHM_ID: Final = "SCENARIO_EXACT_TAIL_MASS_ES_CONTRIBUTION_V1"
SCENARIO_VAR_CONTRIBUTION_REASON: Final = "SCENARIO_VAR_CONTRIBUTIONS_NOT_APPLICABLE"
USD_CASH_MEMBER_ID: Final = "USD_CASH"


class ScenarioContributionError(ValueError):
    """Stable fail-closed contribution or reconciliation error."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> ScenarioContributionError:
    return ScenarioContributionError(FailureCode(code), field=field)


def _finite_sum(values: object, *, field: str) -> float:
    try:
        total = math.fsum(values)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        raise _error("SCENARIO_CONTRIBUTION_NUMERICAL_INVALID", field) from None
    if not math.isfinite(total):
        raise _error("SCENARIO_CONTRIBUTION_NUMERICAL_INVALID", field)
    return 0.0 if total == 0.0 else total


def _tau_risk(a: float, b: float, scale: float) -> float:
    tolerance = 256.0 * sys.float_info.epsilon * max(1.0, abs(a), abs(b), scale)
    if not math.isfinite(tolerance):
        raise _error("SCENARIO_CONTRIBUTION_NUMERICAL_INVALID", "reconciliation_tolerance")
    return tolerance


def _tau_mass(scale: float) -> float:
    tolerance = 128.0 * sys.float_info.epsilon * max(1.0, abs(scale))
    if not math.isfinite(tolerance):
        raise _error("SCENARIO_CONTRIBUTION_NUMERICAL_INVALID", "tail_mass_tolerance")
    return tolerance


@dataclass(frozen=True, slots=True)
class ScenarioPositionContribution:
    security_id: str
    group_id: str
    signed_loss_contribution: float

    def canonical_payload(self) -> dict[str, object]:
        return {
            "group_id": self.group_id,
            "security_id": self.security_id,
            "signed_loss_contribution": self.signed_loss_contribution,
        }


@dataclass(frozen=True, slots=True)
class ScenarioCashContribution:
    member_id: str
    signed_loss_contribution: float

    def canonical_payload(self) -> dict[str, object]:
        return {
            "member_id": self.member_id,
            "signed_loss_contribution": self.signed_loss_contribution,
        }


@dataclass(frozen=True, slots=True)
class ScenarioGroupContribution:
    group_id: str
    ordered_security_ids: tuple[str, ...]
    signed_loss_contribution: float

    def canonical_payload(self) -> dict[str, object]:
        return {
            "group_id": self.group_id,
            "ordered_security_ids": list(self.ordered_security_ids),
            "signed_loss_contribution": self.signed_loss_contribution,
        }


@dataclass(frozen=True, slots=True)
class ScenarioESContributionResult:
    confidence_level: float
    alpha: float
    contribution_algorithm_id: str
    reconciliation_algorithm_id: str
    valued_scenario_set_id: str
    raw_es: float
    public_es: float
    tail_allocations: tuple[TailMassAllocation, ...]
    position_contributions: tuple[ScenarioPositionContribution, ...]
    cash_contribution: ScenarioCashContribution
    group_contributions: tuple[ScenarioGroupContribution, ...]
    position_plus_cash_total: float
    group_total: float
    contribution_absolute_scale: float
    position_reconciliation_tolerance: float
    group_reconciliation_tolerance: float

    def canonical_payload(self) -> dict[str, object]:
        return {
            "alpha": self.alpha,
            "cash_contribution": self.cash_contribution.canonical_payload(),
            "confidence_level": self.confidence_level,
            "contribution_absolute_scale": self.contribution_absolute_scale,
            "contribution_algorithm_id": self.contribution_algorithm_id,
            "group_contributions": [row.canonical_payload() for row in self.group_contributions],
            "group_reconciliation_tolerance": self.group_reconciliation_tolerance,
            "group_total": self.group_total,
            "position_contributions": [
                row.canonical_payload() for row in self.position_contributions
            ],
            "position_plus_cash_total": self.position_plus_cash_total,
            "position_reconciliation_tolerance": self.position_reconciliation_tolerance,
            "public_es": self.public_es,
            "raw_es": self.raw_es,
            "reconciliation_algorithm_id": self.reconciliation_algorithm_id,
            "tail_allocations": [row.canonical_payload() for row in self.tail_allocations],
            "valued_scenario_set_id": self.valued_scenario_set_id,
        }


def calculate_scenario_es_contributions(
    *,
    valued_scenarios: object,
    expected_shortfall: object,
) -> ScenarioESContributionResult:
    """Attribute raw ES solely with the primitive's exact consumed tail masses."""

    if type(valued_scenarios) not in {
        HistoricalValuedScenarioSet,
        HistoricalV2ValuedScenarioSet,
        FhsValuedScenarioSet,
    }:
        raise _error("SCENARIO_CONTRIBUTION_INPUT_INVALID", "valued_scenarios")
    valued = cast(
        HistoricalValuedScenarioSet | HistoricalV2ValuedScenarioSet | FhsValuedScenarioSet,
        valued_scenarios,
    )
    if type(expected_shortfall) is not WeightedExpectedShortfallResult:
        raise _error("SCENARIO_CONTRIBUTION_INPUT_INVALID", "expected_shortfall")
    if (
        type(expected_shortfall.alpha) is not float
        or expected_shortfall.alpha <= 0.0
        or not math.isfinite(expected_shortfall.alpha)
        or type(expected_shortfall.confidence_level) is not float
        or expected_shortfall.confidence_level not in {0.975, 0.99}
        or expected_shortfall.algorithm_id != WEIGHTED_EXACT_TAIL_MASS_ES_ID
        or expected_shortfall.tie_allocation_algorithm_id != WEIGHTED_EXACT_TAIL_MASS_ES_ID
        or expected_shortfall.reconciliation_algorithm_id != BINARY64_RISK_RECONCILIATION_ID
        or type(expected_shortfall.weight_normalization) is not WeightNormalizationEvidence
        or expected_shortfall.weight_normalization.algorithm_id != EXPLICIT_WEIGHT_NORMALIZATION_ID
    ):
        raise _error("SCENARIO_CONTRIBUTION_INPUT_INVALID", "alpha")
    mass_tolerance = _tau_mass(expected_shortfall.alpha)
    if abs(expected_shortfall.alpha - (1.0 - expected_shortfall.confidence_level)) > mass_tolerance:
        raise _error("SCENARIO_CONTRIBUTION_TAIL_MISMATCH", "alpha")
    valued_by_id = {row.scenario_id: row for row in valued.scenarios}
    if len(valued_by_id) != len(valued.scenarios):
        raise _error("SCENARIO_CONTRIBUTION_INPUT_INVALID", "scenario_id")
    source_weight_total = _finite_sum(
        (row.scenario_weight for row in valued.scenarios),
        field="source_weight_total",
    )
    if source_weight_total <= 0.0 or abs(source_weight_total - 1.0) > WEIGHT_TOTAL_TOLERANCE:
        raise _error("SCENARIO_CONTRIBUTION_TAIL_MISMATCH", "weight_normalization")
    normalization = expected_shortfall.weight_normalization
    source_normalization_factor = 1.0 / source_weight_total
    if (
        type(normalization.tolerance) is not float
        or normalization.tolerance != WEIGHT_TOTAL_TOLERANCE
        or type(normalization.original_total) is not float
        or not math.isfinite(normalization.original_total)
        or abs(normalization.original_total - source_weight_total) > mass_tolerance
        or type(normalization.normalization_factor) is not float
        or not math.isfinite(normalization.normalization_factor)
        or abs(normalization.normalization_factor - source_normalization_factor) > mass_tolerance
        or type(normalization.normalized) is not bool
        or normalization.normalized is not (source_weight_total != 1.0)
    ):
        raise _error("SCENARIO_CONTRIBUTION_TAIL_MISMATCH", "weight_normalization")
    allocations = expected_shortfall.tail_allocations
    if (
        type(allocations) is not tuple
        or not allocations
        or any(type(row) is not TailMassAllocation for row in allocations)
        or tuple(row.scenario_id for row in allocations) != expected_shortfall.selected_scenario_ids
        or len({row.scenario_id for row in allocations}) != len(allocations)
    ):
        raise _error("SCENARIO_CONTRIBUTION_TAIL_MISMATCH", "tail_allocations")
    weighted_losses: list[float] = []
    absolute_weighted_losses: list[float] = []
    for allocation in allocations:
        scenario = valued_by_id.get(allocation.scenario_id)
        if (
            scenario is None
            or scenario.portfolio_loss != allocation.loss
            or type(allocation.normalized_weight) is not float
            or not math.isfinite(allocation.normalized_weight)
            or allocation.normalized_weight <= 0.0
            or type(allocation.consumed_weight) is not float
            or not math.isfinite(allocation.consumed_weight)
            or allocation.consumed_weight <= 0.0
            or allocation.consumed_weight > allocation.normalized_weight
            or type(allocation.consumed_fraction) is not float
            or not math.isfinite(allocation.consumed_fraction)
            or allocation.consumed_fraction <= 0.0
            or allocation.consumed_fraction > 1.0
        ):
            raise _error("SCENARIO_CONTRIBUTION_TAIL_MISMATCH", "tail_allocations")
        source_normalized_weight = scenario.scenario_weight * source_normalization_factor
        if (
            not math.isfinite(source_normalized_weight)
            or abs(allocation.normalized_weight - source_normalized_weight) > mass_tolerance
            or abs(
                allocation.consumed_weight
                - allocation.normalized_weight * allocation.consumed_fraction
            )
            > mass_tolerance
        ):
            raise _error("SCENARIO_CONTRIBUTION_TAIL_MISMATCH", "tail_allocation_mass")
        weighted_loss = allocation.loss * allocation.consumed_weight
        if not math.isfinite(weighted_loss):
            raise _error("SCENARIO_CONTRIBUTION_NUMERICAL_INVALID", "weighted_tail_loss")
        weighted_losses.append(weighted_loss)
        absolute_weighted_losses.append(abs(weighted_loss))

    consumed_tail_mass = _finite_sum(
        (row.consumed_weight for row in allocations),
        field="consumed_tail_mass",
    )
    if (
        type(expected_shortfall.consumed_tail_mass) is not float
        or not math.isfinite(expected_shortfall.consumed_tail_mass)
        or abs(consumed_tail_mass - expected_shortfall.alpha) > mass_tolerance
        or abs(expected_shortfall.consumed_tail_mass - expected_shortfall.alpha) > mass_tolerance
        or abs(consumed_tail_mass - expected_shortfall.consumed_tail_mass) > mass_tolerance
    ):
        raise _error("SCENARIO_CONTRIBUTION_TAIL_MISMATCH", "consumed_tail_mass")
    weighted_loss_total = _finite_sum(weighted_losses, field="weighted_tail_loss")
    tail_loss_scale = _finite_sum(
        absolute_weighted_losses,
        field="tail_loss_scale",
    )
    calculated_raw_es = weighted_loss_total / expected_shortfall.alpha
    if (
        type(expected_shortfall.raw_es) is not float
        or not math.isfinite(expected_shortfall.raw_es)
        or type(expected_shortfall.public_es) is not float
        or not math.isfinite(expected_shortfall.public_es)
        or abs(calculated_raw_es - expected_shortfall.raw_es)
        > _tau_risk(calculated_raw_es, expected_shortfall.raw_es, tail_loss_scale)
        or expected_shortfall.public_es != max(0.0, expected_shortfall.raw_es)
    ):
        raise _error("SCENARIO_CONTRIBUTION_RECONCILIATION_FAILED", "tail_raw_es")

    factors = valued.ordered_risk_factor_ids
    groups = valued.ordered_group_ids
    if len(factors) != len(groups):
        raise _error("SCENARIO_CONTRIBUTION_INPUT_INVALID", "group_alignment")
    position_rows: list[ScenarioPositionContribution] = []
    for position_index, (security_id, group_id) in enumerate(zip(factors, groups, strict=True)):
        terms: list[float] = []
        for allocation in allocations:
            scenario = valued_by_id[allocation.scenario_id]
            if (
                len(scenario.holdings) != len(factors)
                or tuple(row.security_id for row in scenario.holdings) != factors
                or tuple(row.group_id for row in scenario.holdings) != groups
            ):
                raise _error("SCENARIO_CONTRIBUTION_INPUT_INVALID", "holding_alignment")
            term = (
                -scenario.holdings[position_index].signed_pnl
                * allocation.consumed_weight
                / expected_shortfall.alpha
            )
            if not math.isfinite(term):
                raise _error("SCENARIO_CONTRIBUTION_NUMERICAL_INVALID", "position_term")
            terms.append(term)
        position_rows.append(
            ScenarioPositionContribution(
                security_id=security_id,
                group_id=group_id,
                signed_loss_contribution=_finite_sum(terms, field="position_contribution"),
            )
        )

    cash = ScenarioCashContribution(
        member_id=USD_CASH_MEMBER_ID,
        signed_loss_contribution=0.0,
    )
    position_total = _finite_sum(
        (row.signed_loss_contribution for row in position_rows),
        field="position_plus_cash_total",
    )
    position_plus_cash_total = _finite_sum(
        (position_total, cash.signed_loss_contribution),
        field="position_plus_cash_total",
    )
    absolute_scale = _finite_sum(
        (abs(row.signed_loss_contribution) for row in position_rows),
        field="contribution_absolute_scale",
    )
    position_tolerance = _tau_risk(
        position_plus_cash_total,
        expected_shortfall.raw_es,
        absolute_scale,
    )
    if abs(position_plus_cash_total - expected_shortfall.raw_es) > position_tolerance:
        raise _error("SCENARIO_CONTRIBUTION_RECONCILIATION_FAILED", "position_total")

    group_rows: list[ScenarioGroupContribution] = []
    for group_id in sorted(set(groups)):
        members = tuple(row.security_id for row in position_rows if row.group_id == group_id)
        contribution = _finite_sum(
            (row.signed_loss_contribution for row in position_rows if row.group_id == group_id),
            field="group_contribution",
        )
        group_rows.append(
            ScenarioGroupContribution(
                group_id=group_id,
                ordered_security_ids=members,
                signed_loss_contribution=contribution,
            )
        )
    group_total = _finite_sum(
        (row.signed_loss_contribution for row in group_rows),
        field="group_total",
    )
    group_scale = _finite_sum(
        (abs(row.signed_loss_contribution) for row in group_rows),
        field="group_absolute_scale",
    )
    group_tolerance = _tau_risk(group_total, expected_shortfall.raw_es, group_scale)
    if abs(group_total - expected_shortfall.raw_es) > group_tolerance:
        raise _error("SCENARIO_CONTRIBUTION_RECONCILIATION_FAILED", "group_total")

    return ScenarioESContributionResult(
        confidence_level=expected_shortfall.confidence_level,
        alpha=expected_shortfall.alpha,
        contribution_algorithm_id=SCENARIO_ES_CONTRIBUTION_ALGORITHM_ID,
        reconciliation_algorithm_id=BINARY64_RISK_RECONCILIATION_ID,
        valued_scenario_set_id=valued.valued_scenario_set_id,
        raw_es=expected_shortfall.raw_es,
        public_es=expected_shortfall.public_es,
        tail_allocations=allocations,
        position_contributions=tuple(position_rows),
        cash_contribution=cash,
        group_contributions=tuple(group_rows),
        position_plus_cash_total=position_plus_cash_total,
        group_total=group_total,
        contribution_absolute_scale=absolute_scale,
        position_reconciliation_tolerance=position_tolerance,
        group_reconciliation_tolerance=group_tolerance,
    )


__all__ = [
    "SCENARIO_ES_CONTRIBUTION_ALGORITHM_ID",
    "SCENARIO_VAR_CONTRIBUTION_REASON",
    "USD_CASH_MEMBER_ID",
    "ScenarioCashContribution",
    "ScenarioContributionError",
    "ScenarioESContributionResult",
    "ScenarioGroupContribution",
    "ScenarioPositionContribution",
    "calculate_scenario_es_contributions",
]
