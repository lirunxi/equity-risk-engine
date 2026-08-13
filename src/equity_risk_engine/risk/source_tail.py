"""Exact historical-source tail clustering shared by empirical scenario methods."""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from datetime import date
from typing import Final

from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.models.contracts import TAIL_SOURCE_POLICY_ID
from equity_risk_engine.risk.tails import (
    WEIGHTED_EMPIRICAL_INVERSE_CDF_ID,
    WEIGHTED_EXACT_TAIL_MASS_ES_ID,
    TailMassAllocation,
    WeightedExpectedShortfallResult,
    WeightedLossDistribution,
    WeightedVaRResult,
)

SOURCE_TAIL_CLUSTER_ALGORITHM_ID: Final = TAIL_SOURCE_POLICY_ID


class SourceTailError(ValueError):
    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> SourceTailError:
    return SourceTailError(FailureCode(code), field=field)


def _tau_mass(scale: float) -> float:
    return 128.0 * sys.float_info.epsilon * max(1.0, abs(scale))


@dataclass(frozen=True, slots=True)
class SourceInterval:
    scenario_id: str
    source_start_session: date
    source_end_session: date
    source_start_schedule_index: int
    source_end_schedule_index: int

    def __post_init__(self) -> None:
        try:
            normalize_identifier(self.scenario_id)
        except ValueError:
            raise _error("SOURCE_TAIL_INTERVAL_INVALID", "scenario_id") from None
        if (
            type(self.source_start_session) is not date
            or type(self.source_end_session) is not date
            or self.source_end_session < self.source_start_session
            or type(self.source_start_schedule_index) is not int
            or type(self.source_end_schedule_index) is not int
            or self.source_start_schedule_index < 0
            or self.source_end_schedule_index < self.source_start_schedule_index
        ):
            raise _error("SOURCE_TAIL_INTERVAL_INVALID", "source_interval")


@dataclass(frozen=True, slots=True)
class SourceTailBoundary:
    loss: float
    scenario_ids: tuple[str, ...]
    group_probability_mass: float
    selected_probability_mass: float
    selected_fraction: float
    mass_strictly_worse: float

    def __post_init__(self) -> None:
        try:
            checked_ids = tuple(normalize_identifier(item) for item in self.scenario_ids)
        except ValueError:
            raise _error("SOURCE_TAIL_BOUNDARY_INVALID", "scenario_ids") from None
        values = (
            self.loss,
            self.group_probability_mass,
            self.selected_probability_mass,
            self.selected_fraction,
            self.mass_strictly_worse,
        )
        if (
            any(type(value) is not float or not math.isfinite(value) for value in values)
            or type(self.scenario_ids) is not tuple
            or not self.scenario_ids
            or checked_ids != self.scenario_ids
            or len(set(self.scenario_ids)) != len(self.scenario_ids)
            or self.group_probability_mass <= 0.0
            or self.selected_probability_mass <= 0.0
            or self.selected_probability_mass > self.group_probability_mass
            or self.selected_fraction <= 0.0
            or self.selected_fraction > 1.0
            or self.mass_strictly_worse < 0.0
            or abs(
                self.selected_probability_mass
                - self.group_probability_mass * self.selected_fraction
            )
            > _tau_mass(self.selected_probability_mass)
        ):
            raise _error("SOURCE_TAIL_BOUNDARY_INVALID", "boundary")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "group_probability_mass": self.group_probability_mass,
            "loss": self.loss,
            "mass_strictly_worse": self.mass_strictly_worse,
            "scenario_ids": list(self.scenario_ids),
            "selected_fraction": self.selected_fraction,
            "selected_probability_mass": self.selected_probability_mass,
        }


@dataclass(frozen=True, slots=True)
class SourceTailCluster:
    risk_measure: str
    confidence_level: float
    tail_set_id: str
    cluster_id: str
    cluster_index: int
    cluster_algorithm_id: str
    source_start_session: date
    source_end_session: date
    source_start_schedule_index: int
    source_end_schedule_index: int
    member_scenario_ids: tuple[str, ...]
    member_count: int
    boundary_member_count: int
    selected_probability_mass: float
    equal_scenario_weight: float
    full_equivalent_member_count: float
    total_tail_probability_mass: float
    cluster_mass_fraction: float
    source_concentration: float

    def __post_init__(self) -> None:
        try:
            checked_ids = tuple(normalize_identifier(item) for item in self.member_scenario_ids)
        except ValueError:
            raise _error("SOURCE_TAIL_CLUSTER_INVALID", "member_scenario_ids") from None
        if (
            self.risk_measure not in {"VAR", "ES"}
            or self.tail_set_id != _tail_set_id(self.risk_measure, self.confidence_level)
            or self.cluster_id != f"tail-cluster-{self.cluster_index:05d}"
            or self.cluster_index < 0
            or self.cluster_algorithm_id != SOURCE_TAIL_CLUSTER_ALGORITHM_ID
            or self.source_end_session < self.source_start_session
            or self.source_end_schedule_index < self.source_start_schedule_index
            or self.member_count != len(self.member_scenario_ids)
            or checked_ids != self.member_scenario_ids
            or self.member_count <= 0
            or not 0 <= self.boundary_member_count <= self.member_count
            or len(set(self.member_scenario_ids)) != self.member_count
            or any(
                not math.isfinite(value)
                for value in (
                    self.selected_probability_mass,
                    self.equal_scenario_weight,
                    self.full_equivalent_member_count,
                    self.total_tail_probability_mass,
                    self.cluster_mass_fraction,
                    self.source_concentration,
                )
            )
            or self.selected_probability_mass <= 0.0
            or self.equal_scenario_weight <= 0.0
            or self.full_equivalent_member_count <= 0.0
            or self.total_tail_probability_mass <= 0.0
            or not 0.0 < self.cluster_mass_fraction <= 1.0
            or not 0.0 < self.source_concentration <= 1.0
            or abs(
                self.full_equivalent_member_count
                - self.selected_probability_mass / self.equal_scenario_weight
            )
            > _tau_mass(self.selected_probability_mass)
            or abs(
                self.cluster_mass_fraction
                - self.selected_probability_mass / self.total_tail_probability_mass
            )
            > _tau_mass(self.total_tail_probability_mass)
        ):
            raise _error("SOURCE_TAIL_CLUSTER_INVALID", "cluster")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "boundary_member_count": self.boundary_member_count,
            "cluster_algorithm_id": self.cluster_algorithm_id,
            "cluster_id": self.cluster_id,
            "cluster_index": self.cluster_index,
            "cluster_mass_fraction": self.cluster_mass_fraction,
            "confidence_level": self.confidence_level,
            "equal_scenario_weight": self.equal_scenario_weight,
            "full_equivalent_member_count": self.full_equivalent_member_count,
            "member_count": self.member_count,
            "member_scenario_ids": list(self.member_scenario_ids),
            "risk_measure": self.risk_measure,
            "selected_probability_mass": self.selected_probability_mass,
            "source_concentration": self.source_concentration,
            "source_end_schedule_index": self.source_end_schedule_index,
            "source_end_session": self.source_end_session,
            "source_start_schedule_index": self.source_start_schedule_index,
            "source_start_session": self.source_start_session,
            "tail_set_id": self.tail_set_id,
            "total_tail_probability_mass": self.total_tail_probability_mass,
        }


@dataclass(frozen=True, slots=True)
class SourceTailEvidence:
    risk_measure: str
    confidence_level: float
    tail_set_id: str
    tail_source_policy_id: str
    theoretical_tail_probability_mass: float
    equal_scenario_weight: float
    effective_full_equivalent_tail_count: float
    full_member_count: int
    fractional_member_remainder: float
    boundary: SourceTailBoundary
    distinct_cluster_count: int
    source_concentration: float
    clusters: tuple[SourceTailCluster, ...]

    def __post_init__(self) -> None:
        scalars = (
            self.confidence_level,
            self.theoretical_tail_probability_mass,
            self.equal_scenario_weight,
            self.effective_full_equivalent_tail_count,
            self.fractional_member_remainder,
            self.source_concentration,
        )
        if (
            any(type(value) is not float or not math.isfinite(value) for value in scalars)
            or self.equal_scenario_weight <= 0.0
            or not 0.0 < self.confidence_level < 1.0
            or type(self.full_member_count) is not int
            or self.full_member_count < 0
            or type(self.distinct_cluster_count) is not int
            or self.distinct_cluster_count <= 0
        ):
            raise _error("SOURCE_TAIL_EVIDENCE_INVALID", "scalar")
        alpha = 1.0 - self.confidence_level
        effective = alpha / self.equal_scenario_weight
        if (
            self.risk_measure not in {"VAR", "ES"}
            or self.tail_set_id != _tail_set_id(self.risk_measure, self.confidence_level)
            or self.tail_source_policy_id != TAIL_SOURCE_POLICY_ID
            or type(self.boundary) is not SourceTailBoundary
            or type(self.clusters) is not tuple
            or not self.clusters
            or any(type(row) is not SourceTailCluster for row in self.clusters)
            or self.distinct_cluster_count != len(self.clusters)
            or tuple(row.cluster_index for row in self.clusters) != tuple(range(len(self.clusters)))
            or self.theoretical_tail_probability_mass != alpha
            or not math.isfinite(self.equal_scenario_weight)
            or self.equal_scenario_weight <= 0.0
            or self.effective_full_equivalent_tail_count != effective
            or self.full_member_count != math.floor(effective)
            or self.fractional_member_remainder != effective - math.floor(effective)
            or self.source_concentration != max(row.cluster_mass_fraction for row in self.clusters)
            or any(
                row.risk_measure != self.risk_measure
                or row.confidence_level != self.confidence_level
                or row.tail_set_id != self.tail_set_id
                or row.equal_scenario_weight != self.equal_scenario_weight
                or row.total_tail_probability_mass != alpha
                or row.source_concentration != self.source_concentration
                for row in self.clusters
            )
            or abs(math.fsum(row.selected_probability_mass for row in self.clusters) - alpha)
            > _tau_mass(alpha)
        ):
            raise _error("SOURCE_TAIL_EVIDENCE_INVALID", "evidence")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "boundary": self.boundary.canonical_payload(),
            "clusters": [row.canonical_payload() for row in self.clusters],
            "confidence_level": self.confidence_level,
            "distinct_cluster_count": self.distinct_cluster_count,
            "effective_full_equivalent_tail_count": self.effective_full_equivalent_tail_count,
            "equal_scenario_weight": self.equal_scenario_weight,
            "fractional_member_remainder": self.fractional_member_remainder,
            "full_member_count": self.full_member_count,
            "risk_measure": self.risk_measure,
            "source_concentration": self.source_concentration,
            "tail_set_id": self.tail_set_id,
            "tail_source_policy_id": self.tail_source_policy_id,
            "theoretical_tail_probability_mass": self.theoretical_tail_probability_mass,
        }


def _tail_set_id(measure: str, confidence: float) -> str:
    mapping = {
        ("VAR", 0.99): "tail-set-var-09900",
        ("ES", 0.975): "tail-set-es-09750",
        ("ES", 0.99): "tail-set-es-09900",
    }
    try:
        return mapping[(measure, confidence)]
    except KeyError:
        raise _error("SOURCE_TAIL_CONFIDENCE_INVALID", "confidence_level") from None


def _clusters(
    *,
    allocations: tuple[TailMassAllocation, ...],
    intervals: dict[str, SourceInterval],
    measure: str,
    confidence: float,
    equal_weight: float,
    boundary_loss: float,
) -> tuple[SourceTailCluster, ...]:
    members = []
    allocation_by_id = {row.scenario_id: row for row in allocations}
    if len(allocation_by_id) != len(allocations):
        raise _error("SOURCE_TAIL_ALLOCATION_INVALID", "scenario_id")
    for allocation in allocations:
        if allocation.consumed_weight <= 0.0:
            continue
        interval = intervals.get(allocation.scenario_id)
        if interval is None:
            raise _error("SOURCE_TAIL_LINEAGE_MISMATCH", "source_interval")
        members.append(interval)
    members.sort(
        key=lambda row: (
            row.source_start_schedule_index,
            row.source_end_schedule_index,
            row.scenario_id,
        )
    )
    grouped: list[list[SourceInterval]] = []
    maximum_end = -1
    for member in members:
        if not grouped or member.source_start_schedule_index > maximum_end + 1:
            grouped.append([member])
            maximum_end = member.source_end_schedule_index
        else:
            grouped[-1].append(member)
            maximum_end = max(maximum_end, member.source_end_schedule_index)
    alpha = 1.0 - confidence
    masses = tuple(
        math.fsum(allocation_by_id[row.scenario_id].consumed_weight for row in group)
        for group in grouped
    )
    fractions = tuple(mass / alpha for mass in masses)
    if not grouped or any(
        not math.isfinite(value) or value <= 0.0 or value > 1.0 for value in fractions
    ):
        raise _error("SOURCE_TAIL_MASS_RECONCILIATION_FAILED", "cluster_fraction")
    concentration = max(fractions)
    tail_set_id = _tail_set_id(measure, confidence)
    output: list[SourceTailCluster] = []
    for index, (group, mass, fraction) in enumerate(zip(grouped, masses, fractions, strict=True)):
        output.append(
            SourceTailCluster(
                risk_measure=measure,
                confidence_level=confidence,
                tail_set_id=tail_set_id,
                cluster_id=f"tail-cluster-{index:05d}",
                cluster_index=index,
                cluster_algorithm_id=SOURCE_TAIL_CLUSTER_ALGORITHM_ID,
                source_start_session=group[0].source_start_session,
                source_end_session=max(
                    group, key=lambda row: row.source_end_schedule_index
                ).source_end_session,
                source_start_schedule_index=group[0].source_start_schedule_index,
                source_end_schedule_index=max(row.source_end_schedule_index for row in group),
                member_scenario_ids=tuple(row.scenario_id for row in group),
                member_count=len(group),
                boundary_member_count=sum(
                    allocation_by_id[row.scenario_id].loss == boundary_loss for row in group
                ),
                selected_probability_mass=mass,
                equal_scenario_weight=equal_weight,
                full_equivalent_member_count=mass / equal_weight,
                total_tail_probability_mass=alpha,
                cluster_mass_fraction=fraction,
                source_concentration=concentration,
            )
        )
    if abs(math.fsum(masses) - alpha) > _tau_mass(alpha):
        raise _error("SOURCE_TAIL_MASS_RECONCILIATION_FAILED", "cluster_mass")
    return tuple(output)


def _evidence(
    *,
    measure: str,
    confidence: float,
    distribution: WeightedLossDistribution,
    intervals: tuple[SourceInterval, ...],
    allocations: tuple[TailMassAllocation, ...],
    boundary_loss: float,
    boundary_ids: tuple[str, ...],
    boundary_group_mass: float,
) -> SourceTailEvidence:
    interval_map = {row.scenario_id: row for row in intervals}
    scenario_ids = {row.scenario_id for row in distribution.scenarios}
    if len(interval_map) != len(intervals) or set(interval_map) != scenario_ids:
        raise _error("SOURCE_TAIL_LINEAGE_MISMATCH", "scenario_id")
    weights = tuple(row.weight for row in distribution.scenarios)
    if (
        not weights
        or not math.isfinite(weights[0])
        or weights[0] <= 0.0
        or any(weight != weights[0] for weight in weights)
    ):
        raise _error("SOURCE_TAIL_WEIGHT_INVALID", "equal_scenario_weight")
    equal_weight = weights[0]
    alpha = 1.0 - confidence
    selected_mass = math.fsum(row.consumed_weight for row in allocations)
    if abs(selected_mass - alpha) > _tau_mass(alpha):
        raise _error("SOURCE_TAIL_MASS_RECONCILIATION_FAILED", "tail_mass")
    boundary_selected = math.fsum(
        row.consumed_weight for row in allocations if row.loss == boundary_loss
    )
    mass_worse = math.fsum(row.weight for row in distribution.scenarios if row.loss > boundary_loss)
    selected_fraction = boundary_selected / boundary_group_mass
    expected_boundary_ids = tuple(
        row.scenario_id for row in distribution.scenarios if row.loss == boundary_loss
    )
    distribution_by_id = {row.scenario_id: row for row in distribution.scenarios}
    actual_boundary_mass = math.fsum(
        row.weight for row in distribution.scenarios if row.loss == boundary_loss
    )
    expected_allocation_ids = {
        row.scenario_id for row in distribution.scenarios if row.loss >= boundary_loss
    }
    if (
        boundary_ids != expected_boundary_ids
        or boundary_group_mass != actual_boundary_mass
        or not math.isfinite(boundary_group_mass)
        or boundary_group_mass <= 0.0
        or not math.isfinite(selected_fraction)
        or selected_fraction <= 0.0
        or selected_fraction > 1.0
        or len({row.scenario_id for row in allocations}) != len(allocations)
        or {row.scenario_id for row in allocations} != expected_allocation_ids
        or abs(mass_worse + boundary_selected - alpha) > _tau_mass(alpha)
        or any(
            row.scenario_id not in scenario_ids
            or row.loss != distribution_by_id[row.scenario_id].loss
            or row.normalized_weight != distribution_by_id[row.scenario_id].weight
            or not math.isfinite(row.consumed_weight)
            or row.consumed_weight <= 0.0
            or not math.isfinite(row.consumed_fraction)
            or row.consumed_fraction <= 0.0
            or row.consumed_fraction > 1.0
            or abs(row.consumed_weight - row.normalized_weight * row.consumed_fraction)
            > _tau_mass(alpha)
            for row in allocations
        )
    ):
        raise _error("SOURCE_TAIL_BOUNDARY_INVALID", "boundary")
    clusters = _clusters(
        allocations=allocations,
        intervals=interval_map,
        measure=measure,
        confidence=confidence,
        equal_weight=equal_weight,
        boundary_loss=boundary_loss,
    )
    effective = alpha / equal_weight
    full_count = math.floor(effective)
    return SourceTailEvidence(
        risk_measure=measure,
        confidence_level=confidence,
        tail_set_id=_tail_set_id(measure, confidence),
        tail_source_policy_id=TAIL_SOURCE_POLICY_ID,
        theoretical_tail_probability_mass=alpha,
        equal_scenario_weight=equal_weight,
        effective_full_equivalent_tail_count=effective,
        full_member_count=full_count,
        fractional_member_remainder=effective - full_count,
        boundary=SourceTailBoundary(
            loss=boundary_loss,
            scenario_ids=boundary_ids,
            group_probability_mass=boundary_group_mass,
            selected_probability_mass=boundary_selected,
            selected_fraction=selected_fraction,
            mass_strictly_worse=mass_worse,
        ),
        distinct_cluster_count=len(clusters),
        source_concentration=max(row.cluster_mass_fraction for row in clusters),
        clusters=clusters,
    )


def source_tail_for_var(
    *,
    distribution: WeightedLossDistribution,
    result: WeightedVaRResult,
    intervals: tuple[SourceInterval, ...],
) -> SourceTailEvidence:
    """Allocate the exact worst VaR source mass with proportional boundary ties."""

    if (
        type(distribution) is not WeightedLossDistribution
        or type(result) is not WeightedVaRResult
        or result.confidence_level != 0.99
        or result.algorithm_id != WEIGHTED_EMPIRICAL_INVERSE_CDF_ID
    ):
        raise _error("SOURCE_TAIL_INPUT_INVALID", "var_result")
    confidence = result.confidence_level
    alpha = 1.0 - confidence
    boundary_loss = result.boundary.loss
    boundary_rows = tuple(row for row in distribution.scenarios if row.loss == boundary_loss)
    group_mass = math.fsum(row.weight for row in boundary_rows)
    worse = tuple(row for row in distribution.scenarios if row.loss > boundary_loss)
    worse_mass = math.fsum(row.weight for row in worse)
    remaining = alpha - worse_mass
    fraction = remaining / group_mass
    if not 0.0 < fraction <= 1.0:
        raise _error("SOURCE_TAIL_MASS_RECONCILIATION_FAILED", "var_boundary")
    allocations = tuple(
        TailMassAllocation(
            scenario_id=row.scenario_id,
            loss=row.loss,
            normalized_weight=row.weight,
            consumed_weight=row.weight,
            consumed_fraction=1.0,
        )
        for row in worse
    ) + tuple(
        TailMassAllocation(
            scenario_id=row.scenario_id,
            loss=row.loss,
            normalized_weight=row.weight,
            consumed_weight=row.weight * fraction,
            consumed_fraction=fraction,
        )
        for row in boundary_rows
    )
    return _evidence(
        measure="VAR",
        confidence=confidence,
        distribution=distribution,
        intervals=intervals,
        allocations=allocations,
        boundary_loss=boundary_loss,
        boundary_ids=result.boundary.scenario_ids,
        boundary_group_mass=group_mass,
    )


def source_tail_for_es(
    *,
    distribution: WeightedLossDistribution,
    result: WeightedExpectedShortfallResult,
    intervals: tuple[SourceInterval, ...],
) -> SourceTailEvidence:
    """Cluster the already accepted exact ES allocations without reselecting."""

    if (
        type(distribution) is not WeightedLossDistribution
        or type(result) is not WeightedExpectedShortfallResult
        or result.confidence_level not in {0.975, 0.99}
        or result.algorithm_id != WEIGHTED_EXACT_TAIL_MASS_ES_ID
        or result.tie_allocation_algorithm_id != WEIGHTED_EXACT_TAIL_MASS_ES_ID
    ):
        raise _error("SOURCE_TAIL_INPUT_INVALID", "es_result")
    return _evidence(
        measure="ES",
        confidence=result.confidence_level,
        distribution=distribution,
        intervals=intervals,
        allocations=result.tail_allocations,
        boundary_loss=result.boundary.loss,
        boundary_ids=result.boundary.scenario_ids,
        boundary_group_mass=result.boundary.group_weight,
    )


__all__ = [
    "SOURCE_TAIL_CLUSTER_ALGORITHM_ID",
    "SourceInterval",
    "SourceTailBoundary",
    "SourceTailCluster",
    "SourceTailError",
    "SourceTailEvidence",
    "source_tail_for_es",
    "source_tail_for_var",
]
