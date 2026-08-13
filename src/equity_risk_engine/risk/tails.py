"""Finite weighted VaR and exact-tail-mass Expected Shortfall primitives."""

import math
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Final, cast

from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.vocabulary import FailureCode

WEIGHTED_EMPIRICAL_INVERSE_CDF_ID: Final = "WEIGHTED_EMPIRICAL_INVERSE_CDF_V1"
WEIGHTED_EXACT_TAIL_MASS_ES_ID: Final = "WEIGHTED_EXACT_TAIL_MASS_ES_V1"
EXPLICIT_WEIGHT_NORMALIZATION_ID: Final = "EXPLICIT_WEIGHT_NORMALIZATION_V1"
BINARY64_RISK_RECONCILIATION_ID: Final = "BINARY64_RISK_RECONCILIATION_V1"

WEIGHT_TOTAL_TOLERANCE: Final = 1e-12
VAR_CONFIDENCE_LEVELS: Final = (0.95, 0.975, 0.99)
ES_CONFIDENCE_LEVELS: Final = (0.975, 0.99)
_BINARY64_EPSILON: Final = sys.float_info.epsilon


class WeightedRiskError(ValueError):
    """Stable fail-closed error for finite weighted risk primitives."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> WeightedRiskError:
    return WeightedRiskError(FailureCode(code), field=field)


def _identifier(value: object) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error("RISK_SCENARIO_ID_INVALID", "scenario_id") from None


def _finite_float(value: object, *, code: str, field: str) -> float:
    if type(value) is not float or not math.isfinite(value):
        raise _error(code, field)
    return 0.0 if value == 0.0 else value


def _confidence(value: object, *, allowed: tuple[float, ...]) -> float:
    checked = _finite_float(
        value,
        code="RISK_CONFIDENCE_LEVEL_INVALID",
        field="confidence_level",
    )
    if checked not in allowed:
        raise _error("RISK_CONFIDENCE_LEVEL_INVALID", "confidence_level")
    return checked


def _safe_fsum(values: Iterable[float], *, field: str) -> float:
    try:
        total = math.fsum(values)
    except (OverflowError, ValueError):
        raise _error("RISK_NUMERICAL_INVALID", field) from None
    if not math.isfinite(total):
        raise _error("RISK_NUMERICAL_INVALID", field)
    return 0.0 if total == 0.0 else total


@dataclass(frozen=True, slots=True, init=False)
class WeightedLossScenario:
    """One signed loss observation and its explicit finite probability weight."""

    scenario_id: str
    loss: float
    weight: float

    def __init__(self, *, scenario_id: object, loss: object, weight: object) -> None:
        checked_weight = _finite_float(
            weight,
            code="RISK_WEIGHT_INVALID",
            field="weight",
        )
        if checked_weight < 0.0:
            raise _error("RISK_WEIGHT_INVALID", "weight")
        object.__setattr__(self, "scenario_id", _identifier(scenario_id))
        object.__setattr__(
            self,
            "loss",
            _finite_float(loss, code="RISK_LOSS_INVALID", field="loss"),
        )
        object.__setattr__(self, "weight", checked_weight)

    def canonical_payload(self) -> dict[str, object]:
        return {
            "loss": self.loss,
            "scenario_id": self.scenario_id,
            "weight": self.weight,
        }


@dataclass(frozen=True, slots=True)
class WeightNormalizationEvidence:
    """Evidence for the sole accepted near-one scenario-weight normalization."""

    algorithm_id: str
    tolerance: float
    original_total: float
    normalization_factor: float
    normalized: bool

    def canonical_payload(self) -> dict[str, object]:
        return {
            "algorithm_id": self.algorithm_id,
            "normalization_factor": self.normalization_factor,
            "normalized": self.normalized,
            "original_total": self.original_total,
            "tolerance": self.tolerance,
        }


def _scenario_rows(value: object) -> tuple[WeightedLossScenario, ...]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Iterable):
        raise _error("RISK_SCENARIO_INVALID", "scenarios")
    rows = tuple(cast(Iterable[object], value))
    if not rows:
        raise _error("RISK_SCENARIOS_EMPTY", "scenarios")
    if any(type(row) is not WeightedLossScenario for row in rows):
        raise _error("RISK_SCENARIO_INVALID", "scenarios")
    return cast(tuple[WeightedLossScenario, ...], rows)


@dataclass(frozen=True, slots=True, init=False)
class WeightedLossDistribution:
    """Canonical scenario-ID order with explicitly normalized probability weights."""

    scenarios: tuple[WeightedLossScenario, ...]
    normalization: WeightNormalizationEvidence
    _loss_ordered_scenarios: tuple[WeightedLossScenario, ...] = field(
        compare=False,
        repr=False,
    )

    def __init__(self, scenarios: object) -> None:
        source_rows = _scenario_rows(scenarios)
        if all(
            left.scenario_id < right.scenario_id
            for left, right in zip(source_rows, source_rows[1:], strict=False)
        ):
            rows = source_rows
        else:
            rows = tuple(sorted(source_rows, key=lambda row: row.scenario_id))
            if any(
                left.scenario_id == right.scenario_id
                for left, right in zip(rows, rows[1:], strict=False)
            ):
                raise _error("RISK_SCENARIO_ID_DUPLICATE", "scenario_id")

        original_total = _safe_fsum((row.weight for row in rows), field="weight_total")
        if original_total <= 0.0 or abs(original_total - 1.0) > WEIGHT_TOTAL_TOLERANCE:
            raise _error("RISK_WEIGHT_TOTAL_INVALID", "weight_total")
        normalization_factor = 1.0 / original_total
        if not math.isfinite(normalization_factor) or normalization_factor <= 0.0:
            raise _error("RISK_NUMERICAL_INVALID", "normalization_factor")

        if normalization_factor == 1.0:
            normalized_rows = rows
        else:
            normalized_output: list[WeightedLossScenario] = []
            for row in rows:
                normalized_weight = row.weight * normalization_factor
                if not math.isfinite(normalized_weight) or normalized_weight < 0.0:
                    raise _error("RISK_NUMERICAL_INVALID", "normalized_weight")
                if row.weight > 0.0 and normalized_weight == 0.0:
                    raise _error("RISK_NUMERICAL_INVALID", "normalized_weight")
                normalized_output.append(
                    WeightedLossScenario(
                        scenario_id=row.scenario_id,
                        loss=row.loss,
                        weight=normalized_weight,
                    )
                )
            normalized_rows = tuple(normalized_output)

        normalized_total = _safe_fsum(
            (row.weight for row in normalized_rows),
            field="normalized_weight_total",
        )
        if abs(normalized_total - 1.0) > WEIGHT_TOTAL_TOLERANCE:
            raise _error("RISK_WEIGHT_TOTAL_INVALID", "normalized_weight_total")

        object.__setattr__(self, "scenarios", normalized_rows)
        object.__setattr__(
            self,
            "_loss_ordered_scenarios",
            tuple(
                sorted(
                    (row for row in normalized_rows if row.weight > 0.0),
                    key=lambda row: (row.loss, row.scenario_id),
                )
            ),
        )
        object.__setattr__(
            self,
            "normalization",
            WeightNormalizationEvidence(
                algorithm_id=EXPLICIT_WEIGHT_NORMALIZATION_ID,
                tolerance=WEIGHT_TOTAL_TOLERANCE,
                original_total=original_total,
                normalization_factor=normalization_factor,
                normalized=original_total != 1.0,
            ),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "scenarios": [row.canonical_payload() for row in self.scenarios],
            "weight_normalization": self.normalization.canonical_payload(),
        }


@dataclass(frozen=True, slots=True)
class _LossGroup:
    loss: float
    scenarios: tuple[WeightedLossScenario, ...]
    weight: float


def _loss_groups(distribution: WeightedLossDistribution) -> tuple[_LossGroup, ...]:
    groups: list[_LossGroup] = []
    current: list[WeightedLossScenario] = []
    current_loss: float | None = None
    for row in distribution._loss_ordered_scenarios:
        if current and row.loss != current_loss:
            groups.append(
                _LossGroup(
                    loss=cast(float, current_loss),
                    scenarios=tuple(current),
                    weight=_safe_fsum((item.weight for item in current), field="group_weight"),
                )
            )
            current = []
        current_loss = row.loss
        current.append(row)
    if current:
        groups.append(
            _LossGroup(
                loss=cast(float, current_loss),
                scenarios=tuple(current),
                weight=_safe_fsum((item.weight for item in current), field="group_weight"),
            )
        )
    if not groups:
        raise _error("RISK_WEIGHT_TOTAL_INVALID", "positive_weight_total")
    return tuple(groups)


class _CompensatedSum:
    """Deterministic Neumaier accumulator for ordered prefix reductions."""

    __slots__ = ("_compensation", "_total")

    def __init__(self) -> None:
        self._total = 0.0
        self._compensation = 0.0

    def add(self, value: float) -> None:
        combined = self._total + value
        if abs(self._total) >= abs(value):
            self._compensation += (self._total - combined) + value
        else:
            self._compensation += (value - combined) + self._total
        self._total = combined

    @property
    def value(self) -> float:
        output = self._total + self._compensation
        if not math.isfinite(output):
            raise _error("RISK_NUMERICAL_INVALID", "compensated_sum")
        return 0.0 if output == 0.0 else output


@dataclass(frozen=True, slots=True)
class VaRBoundaryEvidence:
    """The complete equal-loss probability group selected by the inverse CDF."""

    loss: float
    scenario_ids: tuple[str, ...]
    group_weight: float
    cumulative_mass_before: float
    cumulative_mass_after: float

    def canonical_payload(self) -> dict[str, object]:
        return {
            "cumulative_mass_after": self.cumulative_mass_after,
            "cumulative_mass_before": self.cumulative_mass_before,
            "group_weight": self.group_weight,
            "loss": self.loss,
            "scenario_ids": list(self.scenario_ids),
        }


@dataclass(frozen=True, slots=True)
class WeightedVaRResult:
    """Raw and positive-loss public VaR plus complete boundary evidence."""

    confidence_level: float
    algorithm_id: str
    raw_var: float
    public_var: float
    public_floor_applied: bool
    boundary: VaRBoundaryEvidence
    weight_normalization: WeightNormalizationEvidence

    def canonical_payload(self) -> dict[str, object]:
        return {
            "algorithm_id": self.algorithm_id,
            "boundary": self.boundary.canonical_payload(),
            "confidence_level": self.confidence_level,
            "public_floor_applied": self.public_floor_applied,
            "public_var": self.public_var,
            "raw_var": self.raw_var,
            "weight_normalization": self.weight_normalization.canonical_payload(),
        }


def _distribution(value: object) -> WeightedLossDistribution:
    if type(value) is WeightedLossDistribution:
        return value
    return WeightedLossDistribution(value)


def _compute_var(
    distribution: WeightedLossDistribution,
    confidence_level: float,
) -> WeightedVaRResult:
    cumulative = _CompensatedSum()
    for group in _loss_groups(distribution):
        mass_before = cumulative.value
        cumulative.add(group.weight)
        mass_after = cumulative.value
        if mass_after >= confidence_level:
            raw_var = group.loss
            return WeightedVaRResult(
                confidence_level=confidence_level,
                algorithm_id=WEIGHTED_EMPIRICAL_INVERSE_CDF_ID,
                raw_var=raw_var,
                public_var=max(0.0, raw_var),
                public_floor_applied=raw_var < 0.0,
                boundary=VaRBoundaryEvidence(
                    loss=group.loss,
                    scenario_ids=tuple(row.scenario_id for row in group.scenarios),
                    group_weight=group.weight,
                    cumulative_mass_before=mass_before,
                    cumulative_mass_after=mass_after,
                ),
                weight_normalization=distribution.normalization,
            )
    raise _error("RISK_TAIL_MASS_RECONCILIATION_FAILED", "var_boundary")


def weighted_var(scenarios: object, *, confidence_level: object) -> WeightedVaRResult:
    """Calculate left-continuous finite weighted VaR without loss interpolation."""

    checked_confidence = _confidence(confidence_level, allowed=VAR_CONFIDENCE_LEVELS)
    return _compute_var(_distribution(scenarios), checked_confidence)


@dataclass(frozen=True, slots=True)
class TailMassAllocation:
    """One raw scenario's exact consumed mass in the ES tail."""

    scenario_id: str
    loss: float
    normalized_weight: float
    consumed_weight: float
    consumed_fraction: float

    def canonical_payload(self) -> dict[str, object]:
        return {
            "consumed_fraction": self.consumed_fraction,
            "consumed_weight": self.consumed_weight,
            "loss": self.loss,
            "normalized_weight": self.normalized_weight,
            "scenario_id": self.scenario_id,
        }


@dataclass(frozen=True, slots=True)
class ESBoundaryEvidence:
    """The equal-loss group that supplied the final ES tail mass."""

    loss: float
    scenario_ids: tuple[str, ...]
    group_weight: float
    consumed_weight: float
    consumed_fraction: float

    def canonical_payload(self) -> dict[str, object]:
        return {
            "consumed_fraction": self.consumed_fraction,
            "consumed_weight": self.consumed_weight,
            "group_weight": self.group_weight,
            "loss": self.loss,
            "scenario_ids": list(self.scenario_ids),
        }


@dataclass(frozen=True, slots=True)
class WeightedExpectedShortfallResult:
    """Raw/public ES with exact consumed tail mass and proportional tie evidence."""

    confidence_level: float
    alpha: float
    algorithm_id: str
    tie_allocation_algorithm_id: str
    reconciliation_algorithm_id: str
    raw_es: float
    public_es: float
    public_floor_applied: bool
    raw_var_at_confidence: float
    consumed_tail_mass: float
    tail_mass_tolerance: float
    risk_reconciliation_tolerance: float
    tail_loss_scale: float
    effective_full_equivalent_tail_count: float
    selected_scenario_ids: tuple[str, ...]
    tail_allocations: tuple[TailMassAllocation, ...]
    boundary: ESBoundaryEvidence
    weight_normalization: WeightNormalizationEvidence

    def canonical_payload(self) -> dict[str, object]:
        return {
            "algorithm_id": self.algorithm_id,
            "alpha": self.alpha,
            "boundary": self.boundary.canonical_payload(),
            "confidence_level": self.confidence_level,
            "consumed_tail_mass": self.consumed_tail_mass,
            "effective_full_equivalent_tail_count": (self.effective_full_equivalent_tail_count),
            "public_es": self.public_es,
            "public_floor_applied": self.public_floor_applied,
            "raw_es": self.raw_es,
            "raw_var_at_confidence": self.raw_var_at_confidence,
            "reconciliation_algorithm_id": self.reconciliation_algorithm_id,
            "risk_reconciliation_tolerance": self.risk_reconciliation_tolerance,
            "selected_scenario_ids": list(self.selected_scenario_ids),
            "tail_allocations": [row.canonical_payload() for row in self.tail_allocations],
            "tail_loss_scale": self.tail_loss_scale,
            "tail_mass_tolerance": self.tail_mass_tolerance,
            "tie_allocation_algorithm_id": self.tie_allocation_algorithm_id,
            "weight_normalization": self.weight_normalization.canonical_payload(),
        }


def weighted_expected_shortfall(
    scenarios: object,
    *,
    confidence_level: object,
) -> WeightedExpectedShortfallResult:
    """Average exactly the worst ``1-c`` raw loss mass, including proportional ties."""

    checked_confidence = _confidence(confidence_level, allowed=ES_CONFIDENCE_LEVELS)
    distribution = _distribution(scenarios)
    alpha = 1.0 - checked_confidence
    tail_mass_tolerance = 128.0 * _BINARY64_EPSILON * max(1.0, alpha)
    consumed = _CompensatedSum()
    allocations: list[TailMassAllocation] = []
    weighted_loss_terms: list[float] = []
    absolute_loss_terms: list[float] = []
    full_equivalent_terms: list[float] = []
    boundary: ESBoundaryEvidence | None = None

    for group in reversed(_loss_groups(distribution)):
        remaining = alpha - consumed.value
        if remaining <= tail_mass_tolerance:
            break
        group_consumed = min(group.weight, remaining)
        if group_consumed <= 0.0:
            continue
        fraction = group_consumed / group.weight
        if not math.isfinite(fraction) or fraction <= 0.0 or fraction > 1.0:
            raise _error("RISK_NUMERICAL_INVALID", "boundary_fraction")

        group_allocations: list[TailMassAllocation] = []
        for row in group.scenarios:
            row_consumed = row.weight * fraction
            weighted_loss = row_consumed * row.loss
            if (
                not math.isfinite(row_consumed)
                or row_consumed <= 0.0
                or not math.isfinite(weighted_loss)
            ):
                raise _error("RISK_NUMERICAL_INVALID", "tail_allocation")
            group_allocations.append(
                TailMassAllocation(
                    scenario_id=row.scenario_id,
                    loss=row.loss,
                    normalized_weight=row.weight,
                    consumed_weight=row_consumed,
                    consumed_fraction=fraction,
                )
            )
            weighted_loss_terms.append(weighted_loss)
            absolute_loss_terms.append(abs(weighted_loss))
            full_equivalent_terms.append(fraction)

        actual_group_consumed = _safe_fsum(
            (row.consumed_weight for row in group_allocations),
            field="group_consumed_weight",
        )
        consumed.add(actual_group_consumed)
        if consumed.value < -tail_mass_tolerance or consumed.value > alpha + tail_mass_tolerance:
            raise _error("RISK_TAIL_MASS_RECONCILIATION_FAILED", "remaining_tail_mass")
        allocations.extend(group_allocations)
        boundary = ESBoundaryEvidence(
            loss=group.loss,
            scenario_ids=tuple(row.scenario_id for row in group.scenarios),
            group_weight=group.weight,
            consumed_weight=actual_group_consumed,
            consumed_fraction=fraction,
        )
        if fraction < 1.0:
            break

    consumed_tail_mass = consumed.value
    if boundary is None or abs(consumed_tail_mass - alpha) > tail_mass_tolerance:
        raise _error("RISK_TAIL_MASS_RECONCILIATION_FAILED", "consumed_tail_mass")

    weighted_loss_total = _safe_fsum(weighted_loss_terms, field="weighted_tail_loss")
    raw_es = weighted_loss_total / alpha
    if not math.isfinite(raw_es):
        raise _error("RISK_NUMERICAL_INVALID", "raw_es")
    tail_loss_scale = _safe_fsum(absolute_loss_terms, field="tail_loss_scale")
    var = _compute_var(distribution, checked_confidence)
    risk_tolerance = (
        256.0
        * _BINARY64_EPSILON
        * max(
            1.0,
            abs(raw_es),
            abs(var.raw_var),
            tail_loss_scale,
        )
    )
    if raw_es < var.raw_var - risk_tolerance:
        raise _error("RISK_ES_VAR_RECONCILIATION_FAILED", "raw_es")

    effective_count = _safe_fsum(
        full_equivalent_terms,
        field="effective_full_equivalent_tail_count",
    )
    return WeightedExpectedShortfallResult(
        confidence_level=checked_confidence,
        alpha=alpha,
        algorithm_id=WEIGHTED_EXACT_TAIL_MASS_ES_ID,
        tie_allocation_algorithm_id=WEIGHTED_EXACT_TAIL_MASS_ES_ID,
        reconciliation_algorithm_id=BINARY64_RISK_RECONCILIATION_ID,
        raw_es=raw_es,
        public_es=max(0.0, raw_es),
        public_floor_applied=raw_es < 0.0,
        raw_var_at_confidence=var.raw_var,
        consumed_tail_mass=consumed_tail_mass,
        tail_mass_tolerance=tail_mass_tolerance,
        risk_reconciliation_tolerance=risk_tolerance,
        tail_loss_scale=tail_loss_scale,
        effective_full_equivalent_tail_count=effective_count,
        selected_scenario_ids=tuple(row.scenario_id for row in allocations),
        tail_allocations=tuple(allocations),
        boundary=boundary,
        weight_normalization=distribution.normalization,
    )
