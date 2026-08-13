"""Common finite-tail risk and replicated precision over valued normal-MC rows."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, cast

from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.models.contracts import ScenarioProfile
from equity_risk_engine.risk.precision import (
    PrecisionStatisticKind,
    PrecisionStatus,
    ReplicatedPrecisionResult,
    calculate_replicated_precision,
)
from equity_risk_engine.risk.tails import (
    WeightedExpectedShortfallResult,
    WeightedLossDistribution,
    WeightedLossScenario,
    WeightedRiskError,
    WeightedVaRResult,
    weighted_expected_shortfall,
    weighted_var,
)
from equity_risk_engine.simulation.streams import NORMAL_MC_REPLICATION_COUNT
from equity_risk_engine.valuation.normal_mc import (
    NormalMCCompactValuedScenario,
    NormalMCCompactValuedScenarioSet,
    NormalMCValuedScenario,
    NormalMCValuedScenarioSet,
)

NORMAL_MC_REQUIRED_VAR_CONFIDENCES: Final = (0.95, 0.975, 0.99)
NORMAL_MC_REQUIRED_ES_CONFIDENCES: Final = (0.975, 0.99)


class NormalMCRiskOutcomeStatus(StrEnum):
    COMPLETED = "COMPLETED"
    COMPLETED_WITH_WARNINGS = "COMPLETED_WITH_WARNINGS"


class NormalMCRiskError(ValueError):
    """Stable fail-closed error for valued normal-MC risk aggregation."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> NormalMCRiskError:
    return NormalMCRiskError(FailureCode(code), field=field)


@dataclass(frozen=True, slots=True)
class NormalMCWeightEvidence:
    """Exact pooled/replication probability and allocation reconciliation."""

    total_scenario_count: int
    replication_count: int
    replication_scenario_counts: tuple[int, ...]
    pooled_weight: float
    replication_weights: tuple[float, ...]
    pooled_weight_total: float
    replication_weight_totals: tuple[float, ...]
    scenario_id_ranges: tuple[tuple[str, str], ...]

    def canonical_payload(self) -> dict[str, object]:
        return {
            "pooled_weight": self.pooled_weight,
            "pooled_weight_total": self.pooled_weight_total,
            "replication_count": self.replication_count,
            "replication_scenario_counts": list(self.replication_scenario_counts),
            "replication_weight_totals": list(self.replication_weight_totals),
            "replication_weights": list(self.replication_weights),
            "scenario_id_ranges": [list(row) for row in self.scenario_id_ranges],
            "total_scenario_count": self.total_scenario_count,
        }


RiskTailResult = WeightedVaRResult | WeightedExpectedShortfallResult


@dataclass(frozen=True, slots=True)
class NormalMCRiskStatistic:
    """Pooled public point estimate, per-replication tails, and precision evidence."""

    statistic_kind: PrecisionStatisticKind
    confidence_level: float
    pooled_tail: RiskTailResult
    replication_tails: tuple[RiskTailResult, ...]
    pooled_public_estimate: float
    replication_public_estimates: tuple[float, ...]
    pooled_effective_full_equivalent_tail_count: float | None
    replication_effective_full_equivalent_tail_counts: tuple[float, ...] | None
    precision: ReplicatedPrecisionResult

    def canonical_payload(self) -> dict[str, object]:
        return {
            "confidence_level": self.confidence_level,
            "pooled_effective_full_equivalent_tail_count": (
                self.pooled_effective_full_equivalent_tail_count
            ),
            "pooled_public_estimate": self.pooled_public_estimate,
            "pooled_tail": self.pooled_tail.canonical_payload(),
            "precision": self.precision.canonical_payload(),
            "replication_effective_full_equivalent_tail_counts": (
                None
                if self.replication_effective_full_equivalent_tail_counts is None
                else list(self.replication_effective_full_equivalent_tail_counts)
            ),
            "replication_public_estimates": list(self.replication_public_estimates),
            "replication_tails": [row.canonical_payload() for row in self.replication_tails],
            "statistic_kind": self.statistic_kind.value,
        }


@dataclass(frozen=True, slots=True)
class NormalMCRiskResult:
    """The five required common-tail statistics and one exact completion status."""

    valued_scenario_set_id: str
    stream_plan_id: str
    scenario_profile: ScenarioProfile
    gross_market_exposure: float
    weight_evidence: NormalMCWeightEvidence
    statistics: tuple[NormalMCRiskStatistic, ...]
    outcome_status: NormalMCRiskOutcomeStatus
    warning_statuses: tuple[PrecisionStatus, ...]

    def canonical_payload(self) -> dict[str, object]:
        return {
            "gross_market_exposure": self.gross_market_exposure,
            "outcome_status": self.outcome_status.value,
            "scenario_profile": self.scenario_profile.value,
            "statistics": [row.canonical_payload() for row in self.statistics],
            "stream_plan_id": self.stream_plan_id,
            "valued_scenario_set_id": self.valued_scenario_set_id,
            "warning_statuses": [row.value for row in self.warning_statuses],
            "weight_evidence": self.weight_evidence.canonical_payload(),
        }


def _expected_profile_count(profile: ScenarioProfile, total: int) -> bool:
    if profile is ScenarioProfile.DEVELOPMENT:
        return total == 10_000
    if profile is ScenarioProfile.DAILY_FINAL:
        return total == 100_000
    return total >= 1_000_000


def _validated_replications(
    valued: NormalMCValuedScenarioSet | NormalMCCompactValuedScenarioSet,
    profile: ScenarioProfile,
) -> tuple[tuple[NormalMCValuedScenario | NormalMCCompactValuedScenario, ...], ...]:
    total = len(valued.scenarios)
    if not _expected_profile_count(profile, total):
        raise _error("NORMAL_MC_SCENARIO_PROFILE_INVALID", "scenario_count")
    if total < NORMAL_MC_REPLICATION_COUNT:
        raise _error("NORMAL_MC_SCENARIO_COUNT_INVALID", "scenario_count")
    base, remainder = divmod(total, NORMAL_MC_REPLICATION_COUNT)
    expected_counts = tuple(
        base + (1 if index < remainder else 0) for index in range(NORMAL_MC_REPLICATION_COUNT)
    )
    expected_pooled_weight = 1.0 / total
    output: list[tuple[NormalMCValuedScenario | NormalMCCompactValuedScenario, ...]] = []
    offset = 0
    for replication_index, count in enumerate(expected_counts):
        rows = cast(
            tuple[NormalMCValuedScenario | NormalMCCompactValuedScenario, ...],
            valued.scenarios[offset : offset + count],
        )
        expected_replication_weight = 1.0 / count
        if len(rows) != count:
            raise _error("NORMAL_MC_ALLOCATION_INVALID", "replication_count")
        for within_index, row in enumerate(rows):
            expected_id = f"rep-{replication_index:04d}/scenario-{within_index:08d}"
            if (
                type(row) not in {NormalMCValuedScenario, NormalMCCompactValuedScenario}
                or row.replication_index != replication_index
                or row.within_replication_index != within_index
                or row.scenario_id != expected_id
                or row.pooled_weight != expected_pooled_weight
                or row.replication_weight != expected_replication_weight
                or not math.isfinite(row.portfolio_loss)
                or not math.isfinite(row.signed_portfolio_pnl)
                or row.portfolio_loss != -row.signed_portfolio_pnl
            ):
                raise _error("NORMAL_MC_VALUED_SCENARIO_INVALID", "scenarios")
        output.append(rows)
        offset += count
    if offset != total:
        raise _error("NORMAL_MC_ALLOCATION_INVALID", "scenario_count")
    return tuple(output)


def _weight_evidence(
    replications: tuple[tuple[NormalMCValuedScenario | NormalMCCompactValuedScenario, ...], ...],
) -> NormalMCWeightEvidence:
    total = sum(len(rows) for rows in replications)
    pooled_weight = 1.0 / total
    pooled_total = math.fsum(row.pooled_weight for rows in replications for row in rows)
    replication_totals = tuple(
        math.fsum(row.replication_weight for row in rows) for rows in replications
    )
    if (
        not math.isfinite(pooled_total)
        or abs(pooled_total - 1.0) > 1e-12
        or any(not math.isfinite(value) or abs(value - 1.0) > 1e-12 for value in replication_totals)
    ):
        raise _error("NORMAL_MC_WEIGHT_RECONCILIATION_FAILED", "weights")
    return NormalMCWeightEvidence(
        total_scenario_count=total,
        replication_count=NORMAL_MC_REPLICATION_COUNT,
        replication_scenario_counts=tuple(len(rows) for rows in replications),
        pooled_weight=pooled_weight,
        replication_weights=tuple(1.0 / len(rows) for rows in replications),
        pooled_weight_total=pooled_total,
        replication_weight_totals=replication_totals,
        scenario_id_ranges=tuple(
            (rows[0].scenario_id, rows[-1].scenario_id) for rows in replications
        ),
    )


def _var_statistic(
    *,
    confidence_level: float,
    pooled: WeightedLossDistribution,
    replications: tuple[WeightedLossDistribution, ...],
    counts: tuple[int, ...],
    gross_market_exposure: float,
) -> NormalMCRiskStatistic:
    pooled_tail = weighted_var(pooled, confidence_level=confidence_level)
    replication_tails = tuple(
        weighted_var(rows, confidence_level=confidence_level) for rows in replications
    )
    estimates = tuple(row.public_var for row in replication_tails)
    precision = calculate_replicated_precision(
        statistic_kind=PrecisionStatisticKind.VAR,
        confidence_level=confidence_level,
        pooled_estimate=pooled_tail.public_var,
        replication_estimates=estimates,
        replication_scenario_counts=counts,
        gross_market_exposure=gross_market_exposure,
    )
    return NormalMCRiskStatistic(
        statistic_kind=PrecisionStatisticKind.VAR,
        confidence_level=confidence_level,
        pooled_tail=pooled_tail,
        replication_tails=replication_tails,
        pooled_public_estimate=pooled_tail.public_var,
        replication_public_estimates=estimates,
        pooled_effective_full_equivalent_tail_count=None,
        replication_effective_full_equivalent_tail_counts=None,
        precision=precision,
    )


def _es_statistic(
    *,
    confidence_level: float,
    pooled: WeightedLossDistribution,
    replications: tuple[WeightedLossDistribution, ...],
    counts: tuple[int, ...],
    gross_market_exposure: float,
) -> NormalMCRiskStatistic:
    pooled_tail = weighted_expected_shortfall(pooled, confidence_level=confidence_level)
    replication_tails = tuple(
        weighted_expected_shortfall(rows, confidence_level=confidence_level)
        for rows in replications
    )
    estimates = tuple(row.public_es for row in replication_tails)
    precision = calculate_replicated_precision(
        statistic_kind=PrecisionStatisticKind.ES,
        confidence_level=confidence_level,
        pooled_estimate=pooled_tail.public_es,
        replication_estimates=estimates,
        replication_scenario_counts=counts,
        gross_market_exposure=gross_market_exposure,
    )
    return NormalMCRiskStatistic(
        statistic_kind=PrecisionStatisticKind.ES,
        confidence_level=confidence_level,
        pooled_tail=pooled_tail,
        replication_tails=replication_tails,
        pooled_public_estimate=pooled_tail.public_es,
        replication_public_estimates=estimates,
        pooled_effective_full_equivalent_tail_count=(
            pooled_tail.effective_full_equivalent_tail_count
        ),
        replication_effective_full_equivalent_tail_counts=tuple(
            row.effective_full_equivalent_tail_count for row in replication_tails
        ),
        precision=precision,
    )


def _calculate_normal_mc_risk(
    valued: NormalMCValuedScenarioSet | NormalMCCompactValuedScenarioSet,
    scenario_profile: ScenarioProfile,
) -> NormalMCRiskResult:
    if not math.isfinite(valued.gross_market_exposure) or valued.gross_market_exposure < 0.0:
        raise _error("NORMAL_MC_RISK_INPUT_INVALID", "gross_market_exposure")
    replications = _validated_replications(valued, scenario_profile)
    evidence = _weight_evidence(replications)
    try:
        pooled_distribution = WeightedLossDistribution(
            tuple(
                WeightedLossScenario(
                    scenario_id=row.scenario_id,
                    loss=row.portfolio_loss,
                    weight=row.pooled_weight,
                )
                for rows in replications
                for row in rows
            )
        )
        replication_distributions = tuple(
            WeightedLossDistribution(
                tuple(
                    WeightedLossScenario(
                        scenario_id=row.scenario_id,
                        loss=row.portfolio_loss,
                        weight=row.replication_weight,
                    )
                    for row in rows
                )
            )
            for rows in replications
        )
        statistics = tuple(
            [
                _var_statistic(
                    confidence_level=confidence,
                    pooled=pooled_distribution,
                    replications=replication_distributions,
                    counts=evidence.replication_scenario_counts,
                    gross_market_exposure=valued.gross_market_exposure,
                )
                for confidence in NORMAL_MC_REQUIRED_VAR_CONFIDENCES
            ]
            + [
                _es_statistic(
                    confidence_level=confidence,
                    pooled=pooled_distribution,
                    replications=replication_distributions,
                    counts=evidence.replication_scenario_counts,
                    gross_market_exposure=valued.gross_market_exposure,
                )
                for confidence in NORMAL_MC_REQUIRED_ES_CONFIDENCES
            ]
        )
    except WeightedRiskError as exc:
        raise NormalMCRiskError(exc.code, field=exc.field) from None

    warning_statuses = tuple(
        dict.fromkeys(
            row.precision.precision_status
            for row in statistics
            if row.precision.precision_status is not PrecisionStatus.PRECISION_PASS
        )
    )
    return NormalMCRiskResult(
        valued_scenario_set_id=valued.valued_scenario_set_id,
        stream_plan_id=valued.stream_plan_id,
        scenario_profile=scenario_profile,
        gross_market_exposure=valued.gross_market_exposure,
        weight_evidence=evidence,
        statistics=statistics,
        outcome_status=(
            NormalMCRiskOutcomeStatus.COMPLETED_WITH_WARNINGS
            if warning_statuses
            else NormalMCRiskOutcomeStatus.COMPLETED
        ),
        warning_statuses=warning_statuses,
    )


def calculate_normal_mc_risk(
    *,
    valued_scenarios: object,
    scenario_profile: object,
) -> NormalMCRiskResult:
    """Calculate the five fixed common finite-tail statistics and precision evidence."""

    if type(valued_scenarios) is not NormalMCValuedScenarioSet:
        raise _error("NORMAL_MC_RISK_INPUT_INVALID", "valued_scenarios")
    if type(scenario_profile) is not ScenarioProfile:
        raise _error("NORMAL_MC_SCENARIO_PROFILE_INVALID", "scenario_profile")
    return _calculate_normal_mc_risk(valued_scenarios, scenario_profile)


def calculate_normal_mc_compact_risk(
    *,
    valued_scenarios: object,
    scenario_profile: object,
) -> NormalMCRiskResult:
    """Apply the unchanged tail/precision calculation to compact streamed valuations."""

    if type(valued_scenarios) is not NormalMCCompactValuedScenarioSet:
        raise _error("NORMAL_MC_RISK_INPUT_INVALID", "valued_scenarios")
    if type(scenario_profile) is not ScenarioProfile:
        raise _error("NORMAL_MC_SCENARIO_PROFILE_INVALID", "scenario_profile")
    return _calculate_normal_mc_risk(valued_scenarios, scenario_profile)


__all__ = [
    "NORMAL_MC_REQUIRED_ES_CONFIDENCES",
    "NORMAL_MC_REQUIRED_VAR_CONFIDENCES",
    "NormalMCRiskError",
    "NormalMCRiskOutcomeStatus",
    "NormalMCRiskResult",
    "NormalMCRiskStatistic",
    "NormalMCWeightEvidence",
    "calculate_normal_mc_compact_risk",
    "calculate_normal_mc_risk",
]
