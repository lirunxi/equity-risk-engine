"""Exact replicated normal-MC precision diagnostics and status precedence."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, cast

from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.simulation.streams import NORMAL_MC_REPLICATION_COUNT

REPLICATED_NORMAL_MC_PRECISION_ID: Final = "REPLICATED_NORMAL_MC_PRECISION_V1"
STUDENT_T_CRITICAL_POLICY_ID: Final = "STUDENT_T_0_975_DF19_V1"
STUDENT_T_CRITICAL_0_975_DF19: Final = 2.0930240544083087
MINIMUM_EXPECTED_TAIL_COUNT: Final = 20.0


class PrecisionStatisticKind(StrEnum):
    VAR = "VAR"
    ES = "ES"


class PrecisionStatus(StrEnum):
    NONFINITE = "NONFINITE"
    INSUFFICIENT_REPLICATION_TAIL = "INSUFFICIENT_REPLICATION_TAIL"
    INTERVAL_TOO_WIDE = "INTERVAL_TOO_WIDE"
    POOLED_REPLICATION_MISMATCH = "POOLED_REPLICATION_MISMATCH"
    PRECISION_PASS = "PRECISION_PASS"


class NormalMCPrecisionError(ValueError):
    """Stable structural failure for replicated precision inputs."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> NormalMCPrecisionError:
    return NormalMCPrecisionError(FailureCode(code), field=field)


@dataclass(frozen=True, slots=True)
class PrecisionToleranceEvidence:
    """All three accepted tolerance components and their exact maximum."""

    pooled_relative_component: float
    gross_exposure_component: float
    one_usd_floor_component: float
    final_tolerance: float

    def canonical_payload(self) -> dict[str, object]:
        return {
            "final_tolerance": self.final_tolerance,
            "gross_exposure_component": self.gross_exposure_component,
            "one_usd_floor_component": self.one_usd_floor_component,
            "pooled_relative_component": self.pooled_relative_component,
        }


@dataclass(frozen=True, slots=True)
class ReplicatedPrecisionResult:
    """One required statistic's complete finite or explicitly non-finite evidence."""

    algorithm_id: str
    statistic_kind: PrecisionStatisticKind
    confidence_level: float
    replication_count: int
    replication_scenario_counts: tuple[int, ...]
    expected_tail_counts: tuple[float, ...]
    maximum_requested_confidence: float
    minimum_required_expected_tail_count: float
    pooled_estimate: float | None
    replication_estimates: tuple[float, ...] | None
    replication_mean: float | None
    sample_standard_deviation: float | None
    full_sample_standard_error: float | None
    student_t_critical: float
    student_t_critical_policy_id: str
    interval_half_width: float | None
    confidence_interval: tuple[float, float] | None
    pooled_minus_replication_mean: float | None
    absolute_pooled_mean_difference: float | None
    relative_standard_error: float | None
    relative_standard_error_denominator: float | None
    tolerance: PrecisionToleranceEvidence | None
    precision_status: PrecisionStatus
    nonfinite_fields: tuple[str, ...]

    def canonical_payload(self) -> dict[str, object]:
        return {
            "absolute_pooled_mean_difference": self.absolute_pooled_mean_difference,
            "algorithm_id": self.algorithm_id,
            "confidence_interval": (
                None if self.confidence_interval is None else list(self.confidence_interval)
            ),
            "confidence_level": self.confidence_level,
            "expected_tail_counts": list(self.expected_tail_counts),
            "full_sample_standard_error": self.full_sample_standard_error,
            "interval_half_width": self.interval_half_width,
            "maximum_requested_confidence": self.maximum_requested_confidence,
            "minimum_required_expected_tail_count": self.minimum_required_expected_tail_count,
            "nonfinite_fields": list(self.nonfinite_fields),
            "pooled_estimate": self.pooled_estimate,
            "pooled_minus_replication_mean": self.pooled_minus_replication_mean,
            "precision_status": self.precision_status.value,
            "relative_standard_error": self.relative_standard_error,
            "relative_standard_error_denominator": self.relative_standard_error_denominator,
            "replication_count": self.replication_count,
            "replication_estimates": (
                None if self.replication_estimates is None else list(self.replication_estimates)
            ),
            "replication_mean": self.replication_mean,
            "replication_scenario_counts": list(self.replication_scenario_counts),
            "sample_standard_deviation": self.sample_standard_deviation,
            "statistic_kind": self.statistic_kind.value,
            "student_t_critical": self.student_t_critical,
            "student_t_critical_policy_id": self.student_t_critical_policy_id,
            "tolerance": None if self.tolerance is None else self.tolerance.canonical_payload(),
        }


def _structural_inputs(
    *,
    statistic_kind: object,
    confidence_level: object,
    pooled_estimate: object,
    replication_estimates: object,
    replication_scenario_counts: object,
    gross_market_exposure: object,
    maximum_requested_confidence: object,
) -> tuple[
    PrecisionStatisticKind,
    float,
    float,
    tuple[float, ...],
    tuple[int, ...],
    float,
    float,
]:
    if type(statistic_kind) is not PrecisionStatisticKind:
        raise _error("NORMAL_MC_PRECISION_STATISTIC_INVALID", "statistic_kind")
    allowed = (0.95, 0.975, 0.99) if statistic_kind is PrecisionStatisticKind.VAR else (0.975, 0.99)
    if type(confidence_level) is not float or confidence_level not in allowed:
        raise _error("NORMAL_MC_PRECISION_CONFIDENCE_INVALID", "confidence_level")
    if type(pooled_estimate) is not float:
        raise _error("NORMAL_MC_PRECISION_VALUE_INVALID", "pooled_estimate")
    if (
        type(replication_estimates) is not tuple
        or len(replication_estimates) != NORMAL_MC_REPLICATION_COUNT
        or any(type(value) is not float for value in replication_estimates)
    ):
        raise _error("NORMAL_MC_PRECISION_REPLICATIONS_INVALID", "replication_estimates")
    if (
        type(replication_scenario_counts) is not tuple
        or len(replication_scenario_counts) != NORMAL_MC_REPLICATION_COUNT
        or any(type(value) is not int or value <= 0 for value in replication_scenario_counts)
    ):
        raise _error(
            "NORMAL_MC_PRECISION_REPLICATIONS_INVALID",
            "replication_scenario_counts",
        )
    if type(gross_market_exposure) is not float:
        raise _error("NORMAL_MC_PRECISION_VALUE_INVALID", "gross_market_exposure")
    if (
        type(maximum_requested_confidence) is not float
        or maximum_requested_confidence not in (0.95, 0.975, 0.99)
        or maximum_requested_confidence < confidence_level
    ):
        raise _error(
            "NORMAL_MC_PRECISION_CONFIDENCE_INVALID",
            "maximum_requested_confidence",
        )
    return (
        statistic_kind,
        confidence_level,
        pooled_estimate,
        cast(tuple[float, ...], replication_estimates),
        cast(tuple[int, ...], replication_scenario_counts),
        gross_market_exposure,
        maximum_requested_confidence,
    )


def _nonfinite_result(
    *,
    statistic_kind: PrecisionStatisticKind,
    confidence_level: float,
    pooled_estimate: float,
    replication_estimates: tuple[float, ...],
    replication_scenario_counts: tuple[int, ...],
    maximum_requested_confidence: float,
    expected_tail_counts: tuple[float, ...],
    nonfinite_fields: tuple[str, ...],
) -> ReplicatedPrecisionResult:
    return ReplicatedPrecisionResult(
        algorithm_id=REPLICATED_NORMAL_MC_PRECISION_ID,
        statistic_kind=statistic_kind,
        confidence_level=confidence_level,
        replication_count=NORMAL_MC_REPLICATION_COUNT,
        replication_scenario_counts=replication_scenario_counts,
        expected_tail_counts=expected_tail_counts,
        maximum_requested_confidence=maximum_requested_confidence,
        minimum_required_expected_tail_count=MINIMUM_EXPECTED_TAIL_COUNT,
        pooled_estimate=pooled_estimate if math.isfinite(pooled_estimate) else None,
        replication_estimates=(
            replication_estimates
            if all(math.isfinite(value) for value in replication_estimates)
            else None
        ),
        replication_mean=None,
        sample_standard_deviation=None,
        full_sample_standard_error=None,
        student_t_critical=STUDENT_T_CRITICAL_0_975_DF19,
        student_t_critical_policy_id=STUDENT_T_CRITICAL_POLICY_ID,
        interval_half_width=None,
        confidence_interval=None,
        pooled_minus_replication_mean=None,
        absolute_pooled_mean_difference=None,
        relative_standard_error=None,
        relative_standard_error_denominator=None,
        tolerance=None,
        precision_status=PrecisionStatus.NONFINITE,
        nonfinite_fields=nonfinite_fields,
    )


def calculate_replicated_precision(
    *,
    statistic_kind: object,
    confidence_level: object,
    pooled_estimate: object,
    replication_estimates: object,
    replication_scenario_counts: object,
    gross_market_exposure: object,
    maximum_requested_confidence: object = 0.99,
) -> ReplicatedPrecisionResult:
    """Apply the exact denominator-19 estimator, interval, tolerance, and precedence."""

    (
        kind,
        confidence,
        pooled,
        estimates,
        counts,
        gross,
        maximum_confidence,
    ) = _structural_inputs(
        statistic_kind=statistic_kind,
        confidence_level=confidence_level,
        pooled_estimate=pooled_estimate,
        replication_estimates=replication_estimates,
        replication_scenario_counts=replication_scenario_counts,
        gross_market_exposure=gross_market_exposure,
        maximum_requested_confidence=maximum_requested_confidence,
    )
    expected_tail_counts = tuple(count * (1.0 - maximum_confidence) for count in counts)
    nonfinite_fields: list[str] = []
    if not math.isfinite(pooled):
        nonfinite_fields.append("pooled_estimate")
    if any(not math.isfinite(value) for value in estimates):
        nonfinite_fields.append("replication_estimates")
    if not math.isfinite(gross) or gross < 0.0:
        nonfinite_fields.append("gross_market_exposure")
    if any(not math.isfinite(value) for value in expected_tail_counts):
        nonfinite_fields.append("expected_tail_counts")
    if nonfinite_fields:
        return _nonfinite_result(
            statistic_kind=kind,
            confidence_level=confidence,
            pooled_estimate=pooled,
            replication_estimates=estimates,
            replication_scenario_counts=counts,
            maximum_requested_confidence=maximum_confidence,
            expected_tail_counts=expected_tail_counts,
            nonfinite_fields=tuple(nonfinite_fields),
        )

    try:
        replication_mean = math.fsum(estimates) / NORMAL_MC_REPLICATION_COUNT
        squared_deviations = tuple((value - replication_mean) ** 2 for value in estimates)
        sample_variance = math.fsum(squared_deviations) / (NORMAL_MC_REPLICATION_COUNT - 1)
        sample_standard_deviation = math.sqrt(sample_variance)
        full_sample_standard_error = sample_standard_deviation / math.sqrt(
            NORMAL_MC_REPLICATION_COUNT
        )
        interval_half_width = STUDENT_T_CRITICAL_0_975_DF19 * full_sample_standard_error
        lower = replication_mean - interval_half_width
        upper = replication_mean + interval_half_width
        pooled_minus_mean = pooled - replication_mean
        absolute_difference = abs(pooled_minus_mean)
        pooled_component = (
            0.02 * abs(pooled) if kind is PrecisionStatisticKind.VAR else 0.05 * abs(pooled)
        )
        gross_component = 0.0001 * gross if kind is PrecisionStatisticKind.VAR else 0.0002 * gross
        final_tolerance = max(pooled_component, gross_component, 1.0)
    except (OverflowError, ValueError):
        return _nonfinite_result(
            statistic_kind=kind,
            confidence_level=confidence,
            pooled_estimate=pooled,
            replication_estimates=estimates,
            replication_scenario_counts=counts,
            maximum_requested_confidence=maximum_confidence,
            expected_tail_counts=expected_tail_counts,
            nonfinite_fields=("derived_precision_values",),
        )
    derived = (
        replication_mean,
        sample_standard_deviation,
        full_sample_standard_error,
        interval_half_width,
        lower,
        upper,
        pooled_minus_mean,
        absolute_difference,
        pooled_component,
        gross_component,
        final_tolerance,
    )
    if any(not math.isfinite(value) for value in derived):
        return _nonfinite_result(
            statistic_kind=kind,
            confidence_level=confidence,
            pooled_estimate=pooled,
            replication_estimates=estimates,
            replication_scenario_counts=counts,
            maximum_requested_confidence=maximum_confidence,
            expected_tail_counts=expected_tail_counts,
            nonfinite_fields=("derived_precision_values",),
        )

    relative_denominator = abs(replication_mean)
    relative_standard_error = (
        0.0
        if relative_denominator == 0.0 and full_sample_standard_error == 0.0
        else None
        if relative_denominator == 0.0
        else full_sample_standard_error / relative_denominator
    )
    if relative_standard_error is not None and not math.isfinite(relative_standard_error):
        return _nonfinite_result(
            statistic_kind=kind,
            confidence_level=confidence,
            pooled_estimate=pooled,
            replication_estimates=estimates,
            replication_scenario_counts=counts,
            maximum_requested_confidence=maximum_confidence,
            expected_tail_counts=expected_tail_counts,
            nonfinite_fields=("relative_standard_error",),
        )

    tolerance = PrecisionToleranceEvidence(
        pooled_relative_component=pooled_component,
        gross_exposure_component=gross_component,
        one_usd_floor_component=1.0,
        final_tolerance=final_tolerance,
    )
    if any(value < MINIMUM_EXPECTED_TAIL_COUNT for value in expected_tail_counts):
        status = PrecisionStatus.INSUFFICIENT_REPLICATION_TAIL
    elif interval_half_width > final_tolerance:
        status = PrecisionStatus.INTERVAL_TOO_WIDE
    elif absolute_difference > max(interval_half_width, final_tolerance):
        status = PrecisionStatus.POOLED_REPLICATION_MISMATCH
    else:
        status = PrecisionStatus.PRECISION_PASS

    return ReplicatedPrecisionResult(
        algorithm_id=REPLICATED_NORMAL_MC_PRECISION_ID,
        statistic_kind=kind,
        confidence_level=confidence,
        replication_count=NORMAL_MC_REPLICATION_COUNT,
        replication_scenario_counts=counts,
        expected_tail_counts=expected_tail_counts,
        maximum_requested_confidence=maximum_confidence,
        minimum_required_expected_tail_count=MINIMUM_EXPECTED_TAIL_COUNT,
        pooled_estimate=pooled,
        replication_estimates=estimates,
        replication_mean=replication_mean,
        sample_standard_deviation=sample_standard_deviation,
        full_sample_standard_error=full_sample_standard_error,
        student_t_critical=STUDENT_T_CRITICAL_0_975_DF19,
        student_t_critical_policy_id=STUDENT_T_CRITICAL_POLICY_ID,
        interval_half_width=interval_half_width,
        confidence_interval=(lower, upper),
        pooled_minus_replication_mean=pooled_minus_mean,
        absolute_pooled_mean_difference=absolute_difference,
        relative_standard_error=relative_standard_error,
        relative_standard_error_denominator=(
            None if relative_denominator == 0.0 else relative_denominator
        ),
        tolerance=tolerance,
        precision_status=status,
        nonfinite_fields=(),
    )


__all__ = [
    "MINIMUM_EXPECTED_TAIL_COUNT",
    "REPLICATED_NORMAL_MC_PRECISION_ID",
    "STUDENT_T_CRITICAL_0_975_DF19",
    "STUDENT_T_CRITICAL_POLICY_ID",
    "NormalMCPrecisionError",
    "PrecisionStatisticKind",
    "PrecisionStatus",
    "PrecisionToleranceEvidence",
    "ReplicatedPrecisionResult",
    "calculate_replicated_precision",
]
