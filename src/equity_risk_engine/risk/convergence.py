"""Fail-closed analytical convergence assessment for validation-only normal MC."""

from __future__ import annotations

import math
import re
import statistics
import sys
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.risk.analytical import (
    AnalyticalCovarianceInput,
    AnalyticalDeltaNormalResult,
    AnalyticalRiskMeasure,
    calculate_analytical_delta_normal,
)
from equity_risk_engine.risk.precision import PrecisionStatisticKind, PrecisionStatus
from equity_risk_engine.simulation.normal_mc import allocate_normal_mc_scenarios
from equity_risk_engine.simulation.streams import MAX_ROOT_SEED
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput

NORMAL_MC_ANALYTICAL_CONVERGENCE_ID: Final = "NORMAL_MC_ANALYTICAL_CONVERGENCE_V1"
NORMAL_MC_CONVERGENCE_COUNT_LADDER: Final = (100_000, 250_000, 1_000_000)
NORMAL_MC_CONVERGENCE_STATISTIC_GRID: Final = (
    (PrecisionStatisticKind.VAR, 0.95),
    (PrecisionStatisticKind.VAR, 0.975),
    (PrecisionStatisticKind.VAR, 0.99),
    (PrecisionStatisticKind.ES, 0.975),
    (PrecisionStatisticKind.ES, 0.99),
)
ACCEPTED_FALSE_FAILURE_RATIONALE: Final = (
    "Six-standard-error moment and covariance bands and three-estimated-standard-error "
    "analytical bands intentionally retain a small non-zero false-failure probability; "
    "the fixed seed, exact replay, and aggregate precision-improvement gate make that "
    "risk reproducible and reviewable."
)

_SHA256_ID: Final = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_EPSILON: Final = sys.float_info.epsilon


class RelativeErrorStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    NOT_APPLICABLE_BELOW_MATERIALITY = "NOT_APPLICABLE_BELOW_MATERIALITY"


class NormalMCConvergenceError(ValueError):
    """Stable typed failure for malformed or non-convergent evidence."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> NormalMCConvergenceError:
    return NormalMCConvergenceError(FailureCode(code), field=field)


def convergence_cell_identity(*, fixture_id: str, scenario_count: int, identity_kind: str) -> str:
    """Return one domain-separated, count-bound convergence-cell identity."""

    if identity_kind not in {"input_content", "calculation", "child_calculation"}:
        raise _error("NORMAL_MC_CONVERGENCE_IDENTITY_INVALID", "identity_kind")
    return canonical_sha256_id(
        {
            "algorithm_id": NORMAL_MC_ANALYTICAL_CONVERGENCE_ID,
            "fixture_id": fixture_id,
            "identity_kind": identity_kind,
            "scenario_count": scenario_count,
        }
    )


@dataclass(frozen=True, slots=True)
class ConvergencePortfolio:
    portfolio_snapshot_id: str
    valuation_origin_id: str
    ordered_risk_factor_ids: tuple[str, ...]
    signed_dollar_exposures: tuple[float, ...]
    current_value: float
    gross_market_exposure: float

    def canonical_payload(self) -> dict[str, object]:
        return {
            "current_value": self.current_value,
            "gross_market_exposure": self.gross_market_exposure,
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "portfolio_snapshot_id": self.portfolio_snapshot_id,
            "signed_dollar_exposures": list(self.signed_dollar_exposures),
            "valuation_origin_id": self.valuation_origin_id,
        }


@dataclass(frozen=True, slots=True)
class ConvergenceStatisticObservation:
    statistic_kind: PrecisionStatisticKind
    confidence_level: float
    observed_value: float
    estimated_full_sample_standard_error: float
    interval_half_width: float
    precision_status: PrecisionStatus

    def canonical_payload(self) -> dict[str, object]:
        return {
            "confidence_level": self.confidence_level,
            "estimated_full_sample_standard_error": (self.estimated_full_sample_standard_error),
            "interval_half_width": self.interval_half_width,
            "observed_value": self.observed_value,
            "precision_status": self.precision_status.value,
            "statistic_kind": self.statistic_kind.value,
        }


@dataclass(frozen=True, slots=True)
class ConvergenceCellEvidence:
    scenario_count: int
    root_seed: int
    input_content_id: str
    calculation_id: str
    child_calculation_id: str
    ordered_risk_factor_ids: tuple[str, ...]
    replication_scenario_counts: tuple[int, ...]
    statistics: tuple[ConvergenceStatisticObservation, ...]

    def canonical_payload(self) -> dict[str, object]:
        return {
            "calculation_id": self.calculation_id,
            "child_calculation_id": self.child_calculation_id,
            "input_content_id": self.input_content_id,
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "replication_scenario_counts": list(self.replication_scenario_counts),
            "root_seed": self.root_seed,
            "scenario_count": self.scenario_count,
            "statistics": [row.canonical_payload() for row in self.statistics],
        }


@dataclass(frozen=True, slots=True)
class NormalMCConvergenceInput:
    algorithm_id: str
    fixture_id: str
    fixture_version: str
    root_seed: int
    portfolio: ConvergencePortfolio
    covariance: AnalyticalCovarianceInput
    analytical: AnalyticalDeltaNormalResult
    cells: tuple[ConvergenceCellEvidence, ...]
    final_sample_mean: tuple[float, ...]
    final_sample_covariance: tuple[tuple[float, ...], ...]
    accepted_false_failure_rationale: str


@dataclass(frozen=True, slots=True)
class StatisticConvergenceGate:
    statistic_kind: PrecisionStatisticKind
    confidence_level: float
    analytical_value: float
    observed_value: float
    absolute_error: float
    absolute_error_limit: float
    materiality_threshold: float
    relative_error: float | None
    relative_error_limit: float
    relative_error_status: RelativeErrorStatus
    absolute_gate_passed: bool
    precision_gate_passed: bool

    def canonical_payload(self) -> dict[str, object]:
        return {
            "absolute_error": self.absolute_error,
            "absolute_error_limit": self.absolute_error_limit,
            "absolute_gate_passed": self.absolute_gate_passed,
            "analytical_value": self.analytical_value,
            "confidence_level": self.confidence_level,
            "materiality_threshold": self.materiality_threshold,
            "observed_value": self.observed_value,
            "precision_gate_passed": self.precision_gate_passed,
            "relative_error": self.relative_error,
            "relative_error_limit": self.relative_error_limit,
            "relative_error_status": self.relative_error_status.value,
            "statistic_kind": self.statistic_kind.value,
        }


@dataclass(frozen=True, slots=True)
class RelativeErrorClassification:
    absolute_error: float
    materiality_threshold: float
    relative_error: float | None
    relative_error_limit: float
    status: RelativeErrorStatus


def classify_relative_error(
    *,
    statistic_kind: object,
    analytical_value: object,
    observed_value: object,
    gross_market_exposure: object,
) -> RelativeErrorClassification:
    """Classify the exact D118 two-percent gate without mislabeling failures."""

    if type(statistic_kind) is not PrecisionStatisticKind:
        raise _error("NORMAL_MC_CONVERGENCE_STATISTIC_INVALID", "statistic_kind")
    analytical = _finite(analytical_value, field="analytical_value", nonnegative=True)
    observed = _finite(observed_value, field="observed_value", nonnegative=True)
    gross = _finite(
        gross_market_exposure,
        field="gross_market_exposure",
        nonnegative=True,
    )
    materiality = max(
        1.0,
        (0.0001 if statistic_kind is PrecisionStatisticKind.VAR else 0.0002) * gross,
    )
    absolute_error = abs(observed - analytical)
    if analytical < materiality:
        return RelativeErrorClassification(
            absolute_error=absolute_error,
            materiality_threshold=materiality,
            relative_error=None,
            relative_error_limit=0.02,
            status=RelativeErrorStatus.NOT_APPLICABLE_BELOW_MATERIALITY,
        )
    relative_error = absolute_error / analytical if analytical > 0.0 else math.inf
    return RelativeErrorClassification(
        absolute_error=absolute_error,
        materiality_threshold=materiality,
        relative_error=relative_error,
        relative_error_limit=0.02,
        status=(
            RelativeErrorStatus.PASS
            if math.isfinite(relative_error) and relative_error <= 0.02
            else RelativeErrorStatus.FAIL
        ),
    )


@dataclass(frozen=True, slots=True)
class MeanRecoveryGate:
    risk_factor_id: str
    observed_mean: float
    absolute_error_limit: float
    passed: bool

    def canonical_payload(self) -> dict[str, object]:
        return {
            "absolute_error_limit": self.absolute_error_limit,
            "observed_mean": self.observed_mean,
            "passed": self.passed,
            "risk_factor_id": self.risk_factor_id,
        }


@dataclass(frozen=True, slots=True)
class CovarianceRecoveryGate:
    row_risk_factor_id: str
    column_risk_factor_id: str
    target_covariance: float
    observed_covariance: float
    absolute_error: float
    absolute_error_limit: float
    passed: bool

    def canonical_payload(self) -> dict[str, object]:
        return {
            "absolute_error": self.absolute_error,
            "absolute_error_limit": self.absolute_error_limit,
            "column_risk_factor_id": self.column_risk_factor_id,
            "observed_covariance": self.observed_covariance,
            "passed": self.passed,
            "row_risk_factor_id": self.row_risk_factor_id,
            "target_covariance": self.target_covariance,
        }


@dataclass(frozen=True, slots=True)
class PrecisionImprovementGate:
    final_smaller_count: int
    minimum_smaller_count: int
    final_to_small_half_width_ratios: tuple[float, ...]
    median_final_to_small_ratio: float
    maximum_median_ratio: float
    passed: bool

    def canonical_payload(self) -> dict[str, object]:
        return {
            "final_smaller_count": self.final_smaller_count,
            "final_to_small_half_width_ratios": list(self.final_to_small_half_width_ratios),
            "maximum_median_ratio": self.maximum_median_ratio,
            "median_final_to_small_ratio": self.median_final_to_small_ratio,
            "minimum_smaller_count": self.minimum_smaller_count,
            "passed": self.passed,
        }


@dataclass(frozen=True, slots=True)
class NormalMCConvergenceAssessment:
    algorithm_id: str
    fixture_id: str
    fixture_version: str
    root_seed: int
    portfolio: ConvergencePortfolio
    covariance_payload: dict[str, object]
    analytical_payload: dict[str, object]
    cells: tuple[ConvergenceCellEvidence, ...]
    final_sample_mean: tuple[float, ...]
    final_sample_covariance: tuple[tuple[float, ...], ...]
    statistic_gates: tuple[StatisticConvergenceGate, ...]
    mean_recovery_gates: tuple[MeanRecoveryGate, ...]
    covariance_recovery_gates: tuple[CovarianceRecoveryGate, ...]
    precision_improvement_gate: PrecisionImprovementGate
    accepted_false_failure_rationale: str
    evidence_hash: str

    def _payload_without_hash(self) -> dict[str, object]:
        return {
            "accepted_false_failure_rationale": self.accepted_false_failure_rationale,
            "algorithm_id": self.algorithm_id,
            "analytical": self.analytical_payload,
            "cells": [row.canonical_payload() for row in self.cells],
            "covariance": self.covariance_payload,
            "covariance_recovery_gates": [
                row.canonical_payload() for row in self.covariance_recovery_gates
            ],
            "final_sample_covariance": [list(row) for row in self.final_sample_covariance],
            "final_sample_mean": list(self.final_sample_mean),
            "fixture_id": self.fixture_id,
            "fixture_version": self.fixture_version,
            "mean_recovery_gates": [row.canonical_payload() for row in self.mean_recovery_gates],
            "portfolio": self.portfolio.canonical_payload(),
            "precision_improvement_gate": self.precision_improvement_gate.canonical_payload(),
            "root_seed": self.root_seed,
            "statistic_gates": [row.canonical_payload() for row in self.statistic_gates],
        }

    def canonical_payload(self) -> dict[str, object]:
        return {**self._payload_without_hash(), "evidence_hash": self.evidence_hash}


def _finite(value: object, *, field: str, nonnegative: bool = False) -> float:
    if type(value) is not float or not math.isfinite(value) or (nonnegative and value < 0.0):
        raise _error("NORMAL_MC_CONVERGENCE_NUMERICAL_INVALID", field)
    return value


def _identifier(value: object, *, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error("NORMAL_MC_CONVERGENCE_IDENTITY_INVALID", field) from None


def _validate_portfolio(portfolio: object) -> ConvergencePortfolio:
    if type(portfolio) is not ConvergencePortfolio:
        raise _error("NORMAL_MC_CONVERGENCE_PORTFOLIO_INVALID", "portfolio")
    if (
        type(portfolio.portfolio_snapshot_id) is not str
        or _SHA256_ID.fullmatch(portfolio.portfolio_snapshot_id) is None
        or type(portfolio.valuation_origin_id) is not str
        or _SHA256_ID.fullmatch(portfolio.valuation_origin_id) is None
        or type(portfolio.ordered_risk_factor_ids) is not tuple
        or not portfolio.ordered_risk_factor_ids
        or any(type(value) is not str for value in portfolio.ordered_risk_factor_ids)
        or len(set(portfolio.ordered_risk_factor_ids)) != len(portfolio.ordered_risk_factor_ids)
        or any(
            _identifier(value, field="ordered_risk_factor_ids") != value
            for value in portfolio.ordered_risk_factor_ids
        )
        or type(portfolio.signed_dollar_exposures) is not tuple
        or len(portfolio.signed_dollar_exposures) != len(portfolio.ordered_risk_factor_ids)
    ):
        raise _error("NORMAL_MC_CONVERGENCE_PORTFOLIO_INVALID", "portfolio")
    exposures = tuple(
        _finite(value, field="signed_dollar_exposures")
        for value in portfolio.signed_dollar_exposures
    )
    current = _finite(portfolio.current_value, field="current_value", nonnegative=True)
    gross = _finite(
        portfolio.gross_market_exposure,
        field="gross_market_exposure",
        nonnegative=True,
    )
    if current <= 0.0 or gross <= 0.0 or math.fsum(abs(value) for value in exposures) != gross:
        raise _error("NORMAL_MC_CONVERGENCE_PORTFOLIO_INVALID", "portfolio_reconciliation")
    return portfolio


def _analytical_values(
    evidence: NormalMCConvergenceInput,
) -> tuple[float, ...]:
    result = evidence.analytical
    portfolio = evidence.portfolio
    covariance = evidence.covariance
    if (
        type(result) is not AnalyticalDeltaNormalResult
        or type(covariance) is not AnalyticalCovarianceInput
        or result.ordered_risk_factor_ids != portfolio.ordered_risk_factor_ids
        or result.gross_market_exposure != portfolio.gross_market_exposure
        or result.current_value != portfolio.current_value
        or result.covariance_state_hash != covariance.covariance_state_hash
        or type(result.measures) is not tuple
        or len(result.measures) != len(NORMAL_MC_CONVERGENCE_STATISTIC_GRID)
        or any(type(row) is not AnalyticalRiskMeasure for row in result.measures)
        or tuple((row.measure_type.value, row.confidence) for row in result.measures)
        != tuple(
            (kind.value, confidence) for kind, confidence in NORMAL_MC_CONVERGENCE_STATISTIC_GRID
        )
    ):
        raise _error("NORMAL_MC_CONVERGENCE_ANALYTICAL_INVALID", "analytical")
    try:
        expected = calculate_analytical_delta_normal(
            AnalyticalExposureInput(
                portfolio_snapshot_id=portfolio.portfolio_snapshot_id,
                valuation_policy_id="NORMAL_MC_CONVERGENCE_ANALYTICAL_EXPOSURE_V1",
                currency="USD",
                current_value=portfolio.current_value,
                ordered_risk_factor_ids=portfolio.ordered_risk_factor_ids,
                signed_dollar_exposures=portfolio.signed_dollar_exposures,
            ),
            covariance,
            model_id=result.model_id,
            fitted_model_id=result.fitted_model_id,
        )
    except ValueError:
        raise _error("NORMAL_MC_CONVERGENCE_ANALYTICAL_INVALID", "analytical") from None
    if result != expected:
        raise _error("NORMAL_MC_CONVERGENCE_ANALYTICAL_INVALID", "analytical_reconciliation")
    return tuple(
        _finite(row.public_value, field="analytical_value", nonnegative=True)
        for row in result.measures
    )


def _validate_cells(
    evidence: NormalMCConvergenceInput,
) -> tuple[ConvergenceCellEvidence, ...]:
    cells = evidence.cells
    if type(cells) is not tuple or any(type(cell) is not ConvergenceCellEvidence for cell in cells):
        raise _error("NORMAL_MC_CONVERGENCE_LADDER_INVALID", "cells")
    if tuple(cell.scenario_count for cell in cells) != NORMAL_MC_CONVERGENCE_COUNT_LADDER:
        raise _error("NORMAL_MC_CONVERGENCE_LADDER_INVALID", "cells")
    all_ids: list[str] = []
    for cell in cells:
        if type(cell) is not ConvergenceCellEvidence:
            raise _error("NORMAL_MC_CONVERGENCE_CELL_INVALID", "cells")
        expected_ids = tuple(
            convergence_cell_identity(
                fixture_id=evidence.fixture_id,
                scenario_count=cell.scenario_count,
                identity_kind=kind,
            )
            for kind in ("input_content", "calculation", "child_calculation")
        )
        actual_ids = (
            cell.input_content_id,
            cell.calculation_id,
            cell.child_calculation_id,
        )
        if (
            cell.root_seed != evidence.root_seed
            or type(cell.replication_scenario_counts) is not tuple
            or type(cell.statistics) is not tuple
            or any(
                type(statistic) is not ConvergenceStatisticObservation
                for statistic in cell.statistics
            )
            or cell.ordered_risk_factor_ids != evidence.portfolio.ordered_risk_factor_ids
            or cell.replication_scenario_counts != allocate_normal_mc_scenarios(cell.scenario_count)
            or actual_ids != expected_ids
            or any(
                type(identity) is not str or _SHA256_ID.fullmatch(identity) is None
                for identity in actual_ids
            )
            or tuple((row.statistic_kind, row.confidence_level) for row in cell.statistics)
            != NORMAL_MC_CONVERGENCE_STATISTIC_GRID
        ):
            raise _error("NORMAL_MC_CONVERGENCE_CELL_INVALID", "cell_identity_or_order")
        all_ids.extend(actual_ids)
        for statistic in cell.statistics:
            if (
                type(statistic) is not ConvergenceStatisticObservation
                or type(statistic.statistic_kind) is not PrecisionStatisticKind
                or type(statistic.precision_status) is not PrecisionStatus
            ):
                raise _error("NORMAL_MC_CONVERGENCE_STATISTIC_INVALID", "statistics")
            _finite(statistic.observed_value, field="observed_value", nonnegative=True)
            _finite(
                statistic.estimated_full_sample_standard_error,
                field="estimated_full_sample_standard_error",
                nonnegative=True,
            )
            _finite(statistic.interval_half_width, field="interval_half_width", nonnegative=True)
            if statistic.precision_status is not PrecisionStatus.PRECISION_PASS:
                raise _error("NORMAL_MC_CONVERGENCE_GATE_FAILED", "precision_status")
    if len(set(all_ids)) != len(all_ids):
        raise _error("NORMAL_MC_CONVERGENCE_IDENTITY_INVALID", "cell_ids")
    return cells


def _validate_covariance_shape(
    covariance: tuple[tuple[float, ...], ...], factor_count: int, *, field: str
) -> tuple[tuple[float, ...], ...]:
    if type(covariance) is not tuple or len(covariance) != factor_count:
        raise _error("NORMAL_MC_CONVERGENCE_COVARIANCE_INVALID", field)
    for row in covariance:
        if type(row) is not tuple or len(row) != factor_count:
            raise _error("NORMAL_MC_CONVERGENCE_COVARIANCE_INVALID", field)
        for value in row:
            _finite(value, field=field)
    return covariance


def assess_normal_mc_convergence(value: object) -> NormalMCConvergenceAssessment:
    """Validate every D118 gate and return canonical release evidence or fail closed."""

    if type(value) is not NormalMCConvergenceInput:
        raise _error("NORMAL_MC_CONVERGENCE_INPUT_INVALID", "evidence")
    evidence = value
    if (
        evidence.algorithm_id != NORMAL_MC_ANALYTICAL_CONVERGENCE_ID
        or evidence.fixture_version != "1.0"
        or _identifier(evidence.fixture_id, field="fixture_id") != evidence.fixture_id
        or type(evidence.root_seed) is not int
        or not 0 <= evidence.root_seed <= MAX_ROOT_SEED
        or evidence.accepted_false_failure_rationale != ACCEPTED_FALSE_FAILURE_RATIONALE
    ):
        raise _error("NORMAL_MC_CONVERGENCE_IDENTITY_INVALID", "evidence_identity")
    portfolio = _validate_portfolio(evidence.portfolio)
    analytical_values = _analytical_values(evidence)
    cells = _validate_cells(evidence)
    factor_count = len(portfolio.ordered_risk_factor_ids)
    target_covariance = _validate_covariance_shape(
        evidence.covariance.covariance,
        factor_count,
        field="target_covariance",
    )
    if (
        type(evidence.final_sample_mean) is not tuple
        or len(evidence.final_sample_mean) != factor_count
    ):
        raise _error("NORMAL_MC_CONVERGENCE_MEAN_INVALID", "final_sample_mean")
    final_mean = tuple(
        _finite(item, field="final_sample_mean") for item in evidence.final_sample_mean
    )
    final_covariance = _validate_covariance_shape(
        evidence.final_sample_covariance,
        factor_count,
        field="final_sample_covariance",
    )
    if any(
        final_covariance[row][column] != final_covariance[column][row]
        for row in range(factor_count)
        for column in range(factor_count)
    ):
        raise _error(
            "NORMAL_MC_CONVERGENCE_COVARIANCE_INVALID",
            "final_sample_covariance_symmetry",
        )

    final_count = NORMAL_MC_CONVERGENCE_COUNT_LADDER[-1]
    mean_gates = tuple(
        MeanRecoveryGate(
            risk_factor_id=portfolio.ordered_risk_factor_ids[index],
            observed_mean=final_mean[index],
            absolute_error_limit=6.0 * math.sqrt(target_covariance[index][index] / final_count),
            passed=(
                abs(final_mean[index])
                <= 6.0 * math.sqrt(target_covariance[index][index] / final_count)
            ),
        )
        for index in range(factor_count)
    )
    covariance_gates: list[CovarianceRecoveryGate] = []
    for row_index in range(factor_count):
        for column_index in range(factor_count):
            target = target_covariance[row_index][column_index]
            sample_covariance = final_covariance[row_index][column_index]
            diagonal_scale = math.sqrt(
                target_covariance[row_index][row_index]
                * target_covariance[column_index][column_index]
            )
            limit = 6.0 * math.sqrt(
                (
                    target * target
                    + target_covariance[row_index][row_index]
                    * target_covariance[column_index][column_index]
                )
                / (final_count - 1)
            ) + 256.0 * _EPSILON * max(1.0, abs(target), diagonal_scale)
            error = abs(sample_covariance - target)
            covariance_gates.append(
                CovarianceRecoveryGate(
                    row_risk_factor_id=portfolio.ordered_risk_factor_ids[row_index],
                    column_risk_factor_id=portfolio.ordered_risk_factor_ids[column_index],
                    target_covariance=target,
                    observed_covariance=sample_covariance,
                    absolute_error=error,
                    absolute_error_limit=limit,
                    passed=error <= limit,
                )
            )

    final_cell = cells[-1]
    statistic_gates: list[StatisticConvergenceGate] = []
    for analytical, statistic in zip(analytical_values, final_cell.statistics, strict=True):
        relative = classify_relative_error(
            statistic_kind=statistic.statistic_kind,
            analytical_value=analytical,
            observed_value=statistic.observed_value,
            gross_market_exposure=portfolio.gross_market_exposure,
        )
        absolute_error = relative.absolute_error
        absolute_limit = 3.0 * statistic.estimated_full_sample_standard_error
        absolute_passed = absolute_error <= absolute_limit
        precision_passed = statistic.precision_status is PrecisionStatus.PRECISION_PASS
        statistic_gates.append(
            StatisticConvergenceGate(
                statistic_kind=statistic.statistic_kind,
                confidence_level=statistic.confidence_level,
                analytical_value=analytical,
                observed_value=statistic.observed_value,
                absolute_error=absolute_error,
                absolute_error_limit=absolute_limit,
                materiality_threshold=relative.materiality_threshold,
                relative_error=relative.relative_error,
                relative_error_limit=relative.relative_error_limit,
                relative_error_status=relative.status,
                absolute_gate_passed=absolute_passed,
                precision_gate_passed=precision_passed,
            )
        )

    small_widths = tuple(row.interval_half_width for row in cells[0].statistics)
    final_widths = tuple(row.interval_half_width for row in final_cell.statistics)
    if any(width <= 0.0 for width in small_widths):
        raise _error("NORMAL_MC_CONVERGENCE_GATE_FAILED", "small_half_width")
    ratios = tuple(final / small for final, small in zip(final_widths, small_widths, strict=True))
    smaller_count = sum(
        final < small for final, small in zip(final_widths, small_widths, strict=True)
    )
    median_ratio = float(statistics.median(ratios))
    improvement = PrecisionImprovementGate(
        final_smaller_count=smaller_count,
        minimum_smaller_count=4,
        final_to_small_half_width_ratios=ratios,
        median_final_to_small_ratio=median_ratio,
        maximum_median_ratio=0.50,
        passed=smaller_count >= 4 and median_ratio <= 0.50,
    )
    if (
        any(not row.passed for row in mean_gates)
        or any(not row.passed for row in covariance_gates)
        or any(
            not row.absolute_gate_passed
            or not row.precision_gate_passed
            or row.relative_error_status is RelativeErrorStatus.FAIL
            for row in statistic_gates
        )
        or not improvement.passed
    ):
        raise _error("NORMAL_MC_CONVERGENCE_GATE_FAILED", "release_gates")

    provisional = NormalMCConvergenceAssessment(
        algorithm_id=evidence.algorithm_id,
        fixture_id=evidence.fixture_id,
        fixture_version=evidence.fixture_version,
        root_seed=evidence.root_seed,
        portfolio=portfolio,
        covariance_payload=evidence.covariance.canonical_payload(),
        analytical_payload=evidence.analytical.canonical_payload(),
        cells=cells,
        final_sample_mean=final_mean,
        final_sample_covariance=final_covariance,
        statistic_gates=tuple(statistic_gates),
        mean_recovery_gates=mean_gates,
        covariance_recovery_gates=tuple(covariance_gates),
        precision_improvement_gate=improvement,
        accepted_false_failure_rationale=evidence.accepted_false_failure_rationale,
        evidence_hash="",
    )
    evidence_hash = canonical_sha256_id(provisional._payload_without_hash())
    return NormalMCConvergenceAssessment(
        algorithm_id=provisional.algorithm_id,
        fixture_id=provisional.fixture_id,
        fixture_version=provisional.fixture_version,
        root_seed=provisional.root_seed,
        portfolio=provisional.portfolio,
        covariance_payload=provisional.covariance_payload,
        analytical_payload=provisional.analytical_payload,
        cells=provisional.cells,
        final_sample_mean=provisional.final_sample_mean,
        final_sample_covariance=provisional.final_sample_covariance,
        statistic_gates=provisional.statistic_gates,
        mean_recovery_gates=provisional.mean_recovery_gates,
        covariance_recovery_gates=provisional.covariance_recovery_gates,
        precision_improvement_gate=provisional.precision_improvement_gate,
        accepted_false_failure_rationale=provisional.accepted_false_failure_rationale,
        evidence_hash=evidence_hash,
    )


__all__ = [
    "ACCEPTED_FALSE_FAILURE_RATIONALE",
    "NORMAL_MC_ANALYTICAL_CONVERGENCE_ID",
    "NORMAL_MC_CONVERGENCE_COUNT_LADDER",
    "NORMAL_MC_CONVERGENCE_STATISTIC_GRID",
    "ConvergenceCellEvidence",
    "ConvergencePortfolio",
    "ConvergenceStatisticObservation",
    "CovarianceRecoveryGate",
    "MeanRecoveryGate",
    "NormalMCConvergenceAssessment",
    "NormalMCConvergenceError",
    "NormalMCConvergenceInput",
    "PrecisionImprovementGate",
    "RelativeErrorClassification",
    "RelativeErrorStatus",
    "StatisticConvergenceGate",
    "assess_normal_mc_convergence",
    "classify_relative_error",
    "convergence_cell_identity",
]
