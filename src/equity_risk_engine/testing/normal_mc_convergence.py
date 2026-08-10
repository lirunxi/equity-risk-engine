"""Bounded-memory synthetic harness for M3-007 normal-MC release evidence."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Final, cast

import numpy as np
import numpy.typing as npt

import equity_risk_engine.valuation.retail as retail_valuation
from equity_risk_engine.data.snapshots import RetailPortfolioSnapshot
from equity_risk_engine.domain.calculation import CALCULATION_SCHEMA_VERSION
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.models.contracts import (
    EvaluationMethod,
    ModelFamily,
    StreamPurpose,
)
from equity_risk_engine.risk.analytical import (
    AnalyticalCovarianceInput,
    AnalyticalMeasureType,
    calculate_analytical_delta_normal,
)
from equity_risk_engine.risk.convergence import (
    ACCEPTED_FALSE_FAILURE_RATIONALE,
    NORMAL_MC_ANALYTICAL_CONVERGENCE_ID,
    NORMAL_MC_CONVERGENCE_COUNT_LADDER,
    NORMAL_MC_CONVERGENCE_STATISTIC_GRID,
    ConvergenceCellEvidence,
    ConvergencePortfolio,
    ConvergenceStatisticObservation,
    NormalMCConvergenceAssessment,
    NormalMCConvergenceInput,
    assess_normal_mc_convergence,
    convergence_cell_identity,
)
from equity_risk_engine.risk.covariance import (
    COVARIANCE_HEALTH_POLICY_ID,
    LEDOIT_WOLF_SCALED_IDENTITY_ID,
)
from equity_risk_engine.risk.precision import (
    PrecisionStatisticKind,
    PrecisionStatus,
    calculate_replicated_precision,
)
from equity_risk_engine.risk.tails import (
    WeightedLossDistribution,
    WeightedLossScenario,
    weighted_expected_shortfall,
    weighted_var,
)
from equity_risk_engine.simulation.normal_mc import allocate_normal_mc_scenarios
from equity_risk_engine.simulation.streams import (
    SEMANTIC_STREAM_SCHEMA_VERSION,
    SemanticStreamKey,
    draw_standard_normals,
)
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput
from equity_risk_engine.valuation.retail import (
    RETAIL_VALUATION_ORIGIN_POLICY_ID,
    RetailScenarioVector,
    RetailValuationOrigin,
    RetailValuationOriginHolding,
)


@dataclass(frozen=True, slots=True)
class NormalMCConvergenceFixture:
    fixture_id: str
    fixture_version: str
    root_seed: int
    forecast_session: date
    target_session: date
    ordered_risk_factor_ids: tuple[str, ...]
    allocation_amounts: tuple[Decimal, ...]
    covariance: tuple[tuple[float, ...], ...]
    model_id: str
    fitted_model_id: str
    portfolio_snapshot_id: str
    valuation_origin_id: str


_FIXTURE_ID: Final = "m3-007-two-factor-lognormal-v1"
_FACTOR_IDS: Final = ("synthetic-us-common-a", "synthetic-us-common-b")
_ALLOCATIONS: Final = (Decimal("600000000"), Decimal("400000000"))
M3_007_NORMAL_MC_CONVERGENCE_FIXTURE: Final = NormalMCConvergenceFixture(
    fixture_id=_FIXTURE_ID,
    fixture_version="1.0",
    root_seed=0x9E3779B97F4A7C15D1B54A32D192ED03,
    forecast_session=date(2026, 8, 7),
    target_session=date(2026, 8, 10),
    ordered_risk_factor_ids=_FACTOR_IDS,
    allocation_amounts=_ALLOCATIONS,
    covariance=((0.00000004, 0.0000000105), (0.0000000105, 0.0000000225)),
    model_id="model-sha256-" + "7" * 64,
    fitted_model_id="fitted-model-sha256-" + "8" * 64,
    portfolio_snapshot_id=canonical_sha256_id(
        {
            "allocation_amounts": list(_ALLOCATIONS),
            "fixture_id": _FIXTURE_ID,
            "ordered_risk_factor_ids": list(_FACTOR_IDS),
            "type": "portfolio_snapshot",
        }
    ),
    valuation_origin_id=canonical_sha256_id(
        {"fixture_id": _FIXTURE_ID, "type": "valuation_origin"}
    ),
)


@dataclass(frozen=True, slots=True)
class _PortfolioReference:
    portfolio_snapshot_id: str


class _CenteredCovarianceAccumulator:
    """Merge centered batch moments without retaining prior return rows."""

    __slots__ = ("_count", "_mean", "_sum_centered_products")

    def __init__(self, factor_count: int) -> None:
        self._count = 0
        self._mean = cast(npt.NDArray[np.float64], np.zeros(factor_count, dtype=np.float64))
        self._sum_centered_products = cast(
            npt.NDArray[np.float64],
            np.zeros((factor_count, factor_count), dtype=np.float64),
        )

    def add(self, rows: npt.NDArray[np.float64]) -> None:
        batch_count = rows.shape[0]
        batch_mean = cast(npt.NDArray[np.float64], np.mean(rows, axis=0, dtype=np.float64))
        centered = rows - batch_mean
        batch_products = centered.T @ centered
        if self._count == 0:
            self._count = batch_count
            self._mean = batch_mean
            self._sum_centered_products = batch_products
            return
        combined_count = self._count + batch_count
        delta = batch_mean - self._mean
        self._sum_centered_products += batch_products + np.outer(delta, delta) * (
            self._count * batch_count / combined_count
        )
        self._mean += delta * (batch_count / combined_count)
        self._count = combined_count

    def finalize(
        self, expected_count: int
    ) -> tuple[tuple[float, ...], tuple[tuple[float, ...], ...]]:
        if self._count != expected_count or self._count <= 1:
            raise ValueError("centered covariance count mismatch")
        covariance = self._sum_centered_products / (self._count - 1)
        if not bool(np.isfinite(self._mean).all()) or not bool(np.isfinite(covariance).all()):
            raise ValueError("centered covariance is non-finite")
        return (
            tuple(float(value) for value in self._mean),
            tuple(tuple(float(value) for value in row) for row in covariance),
        )


def _origin(fixture: NormalMCConvergenceFixture) -> RetailValuationOrigin:
    current_value = sum(fixture.allocation_amounts, Decimal(0))
    holdings = tuple(
        RetailValuationOriginHolding(
            security_id=factor_id,
            user_ticker=f"SYN{index + 1}",
            provider_resolution_id=f"synthetic-resolution-{index + 1}",
            allocation_amount=allocation,
            weight=allocation / current_value,
            approved_current_mark=Decimal("100"),
            origin_adjusted_close=Decimal("100"),
            raw_source_revision_id=f"synthetic-revision-{index + 1}",
            data_vintage_id="synthetic-vintage-v1",
        )
        for index, (factor_id, allocation) in enumerate(
            zip(fixture.ordered_risk_factor_ids, fixture.allocation_amounts, strict=True)
        )
    )
    origin = object.__new__(RetailValuationOrigin)
    object.__setattr__(origin, "holdings", holdings)
    object.__setattr__(origin, "current_value", current_value)
    object.__setattr__(origin, "valuation_origin_id", fixture.valuation_origin_id)
    object.__setattr__(
        origin,
        "portfolio_snapshot",
        cast(
            RetailPortfolioSnapshot,
            _PortfolioReference(portfolio_snapshot_id=fixture.portfolio_snapshot_id),
        ),
    )
    return origin


def _public_tail(
    distribution: WeightedLossDistribution,
    kind: PrecisionStatisticKind,
    confidence: float,
) -> float:
    if kind is PrecisionStatisticKind.VAR:
        return weighted_var(distribution, confidence_level=confidence).public_var
    return weighted_expected_shortfall(distribution, confidence_level=confidence).public_es


def _value_replication(
    *,
    fixture: NormalMCConvergenceFixture,
    origin: RetailValuationOrigin,
    scenario_ids: tuple[str, ...],
    returns: npt.NDArray[np.float64],
    pooled_weight: float,
    replication_weight: float,
) -> tuple[list[WeightedLossScenario], list[WeightedLossScenario]]:
    pooled: list[WeightedLossScenario] = []
    replication: list[WeightedLossScenario] = []
    for row_index, return_row in enumerate(returns):
        vector = RetailScenarioVector(
            scenario_id=scenario_ids[row_index],
            horizon_sessions=1,
            ordered_security_ids=fixture.ordered_risk_factor_ids,
            cumulative_log_returns=tuple(float(value) for value in return_row),
        )
        valuation = retail_valuation.value_retail_scenario(origin, vector)
        pooled.append(
            WeightedLossScenario(
                scenario_id=valuation.scenario_id,
                loss=valuation.scenario_loss,
                weight=pooled_weight,
            )
        )
        replication.append(
            WeightedLossScenario(
                scenario_id=valuation.scenario_id,
                loss=valuation.scenario_loss,
                weight=replication_weight,
            )
        )
    return pooled, replication


def _run_cell(
    *,
    fixture: NormalMCConvergenceFixture,
    origin: RetailValuationOrigin,
    scenario_count: int,
    cholesky: npt.NDArray[np.float64],
) -> tuple[
    ConvergenceCellEvidence,
    tuple[float, ...] | None,
    tuple[tuple[float, ...], ...] | None,
]:
    counts = allocate_normal_mc_scenarios(scenario_count)
    child_calculation_id = convergence_cell_identity(
        fixture_id=fixture.fixture_id,
        scenario_count=scenario_count,
        identity_kind="child_calculation",
    )
    pooled_rows: list[WeightedLossScenario] = []
    replication_estimates: list[list[float]] = [[] for _ in NORMAL_MC_CONVERGENCE_STATISTIC_GRID]
    moments = (
        _CenteredCovarianceAccumulator(len(fixture.ordered_risk_factor_ids))
        if scenario_count == NORMAL_MC_CONVERGENCE_COUNT_LADDER[-1]
        else None
    )
    for replication_index, replication_count in enumerate(counts):
        key = SemanticStreamKey(
            calculation_schema_version=CALCULATION_SCHEMA_VERSION,
            child_calculation_id=child_calculation_id,
            evaluation_method=EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
            forecast_session=fixture.forecast_session,
            model_family=ModelFamily.DELTA_NORMAL,
            purpose=StreamPurpose.SCENARIO,
            replication_index=replication_index,
            stream_schema_version=SEMANTIC_STREAM_SCHEMA_VERSION,
            target_session=fixture.target_session,
        )
        draws = draw_standard_normals(
            key=key,
            root_seed=fixture.root_seed,
            replication_scenario_count=replication_count,
            factor_count=len(fixture.ordered_risk_factor_ids),
        )
        standard_normals = np.asarray(draws.rows, dtype=np.float64)
        returns = standard_normals @ cholesky.T
        if returns.shape != (replication_count, len(fixture.ordered_risk_factor_ids)) or not bool(
            np.isfinite(returns).all()
        ):
            raise ValueError("generated return matrix is invalid")
        if moments is not None:
            moments.add(returns)
        pooled, replication = _value_replication(
            fixture=fixture,
            origin=origin,
            scenario_ids=draws.scenario_ids,
            returns=returns,
            pooled_weight=1.0 / scenario_count,
            replication_weight=1.0 / replication_count,
        )
        pooled_rows.extend(pooled)
        replication_distribution = WeightedLossDistribution(tuple(replication))
        for statistic_index, (kind, confidence) in enumerate(NORMAL_MC_CONVERGENCE_STATISTIC_GRID):
            replication_estimates[statistic_index].append(
                _public_tail(replication_distribution, kind, confidence)
            )

    pooled_distribution = WeightedLossDistribution(tuple(pooled_rows))
    pooled_rows.clear()
    observations: list[ConvergenceStatisticObservation] = []
    for statistic_index, (kind, confidence) in enumerate(NORMAL_MC_CONVERGENCE_STATISTIC_GRID):
        pooled_estimate = _public_tail(pooled_distribution, kind, confidence)
        precision = calculate_replicated_precision(
            statistic_kind=kind,
            confidence_level=confidence,
            pooled_estimate=pooled_estimate,
            replication_estimates=tuple(replication_estimates[statistic_index]),
            replication_scenario_counts=counts,
            gross_market_exposure=float(origin.current_value),
        )
        if (
            precision.precision_status is not PrecisionStatus.PRECISION_PASS
            or precision.full_sample_standard_error is None
            or precision.interval_half_width is None
        ):
            raise ValueError(
                f"normal-MC precision failed for {kind.value} {confidence}: "
                f"{precision.precision_status.value}"
            )
        observations.append(
            ConvergenceStatisticObservation(
                statistic_kind=kind,
                confidence_level=confidence,
                observed_value=pooled_estimate,
                estimated_full_sample_standard_error=precision.full_sample_standard_error,
                interval_half_width=precision.interval_half_width,
                precision_status=precision.precision_status,
            )
        )
    final_mean: tuple[float, ...] | None = None
    final_covariance: tuple[tuple[float, ...], ...] | None = None
    if moments is not None:
        final_mean, final_covariance = moments.finalize(scenario_count)
    return (
        ConvergenceCellEvidence(
            scenario_count=scenario_count,
            root_seed=fixture.root_seed,
            input_content_id=convergence_cell_identity(
                fixture_id=fixture.fixture_id,
                scenario_count=scenario_count,
                identity_kind="input_content",
            ),
            calculation_id=convergence_cell_identity(
                fixture_id=fixture.fixture_id,
                scenario_count=scenario_count,
                identity_kind="calculation",
            ),
            child_calculation_id=child_calculation_id,
            ordered_risk_factor_ids=fixture.ordered_risk_factor_ids,
            replication_scenario_counts=counts,
            statistics=tuple(observations),
        ),
        final_mean,
        final_covariance,
    )


def build_normal_mc_convergence_input(
    fixture: NormalMCConvergenceFixture = M3_007_NORMAL_MC_CONVERGENCE_FIXTURE,
) -> NormalMCConvergenceInput:
    """Execute the exact three-cell ladder and return unassessed typed evidence."""

    origin = _origin(fixture)
    exposures = tuple(float(value) for value in fixture.allocation_amounts)
    exposure_input = AnalyticalExposureInput(
        portfolio_snapshot_id=fixture.portfolio_snapshot_id,
        valuation_policy_id=RETAIL_VALUATION_ORIGIN_POLICY_ID,
        currency="USD",
        current_value=float(origin.current_value),
        ordered_risk_factor_ids=fixture.ordered_risk_factor_ids,
        signed_dollar_exposures=exposures,
    )
    covariance_input = AnalyticalCovarianceInput(
        covariance=fixture.covariance,
        estimator_id=LEDOIT_WOLF_SCALED_IDENTITY_ID,
        matrix_health_policy_id=COVARIANCE_HEALTH_POLICY_ID,
    )
    analytical = calculate_analytical_delta_normal(
        exposure_input,
        covariance_input,
        model_id=fixture.model_id,
        fitted_model_id=fixture.fitted_model_id,
    )
    if tuple((row.measure_type, row.confidence) for row in analytical.measures) != tuple(
        (
            AnalyticalMeasureType.VAR
            if kind is PrecisionStatisticKind.VAR
            else AnalyticalMeasureType.ES,
            confidence,
        )
        for kind, confidence in NORMAL_MC_CONVERGENCE_STATISTIC_GRID
    ):
        raise ValueError("analytical statistic grid mismatch")
    covariance_array = np.asarray(fixture.covariance, dtype=np.float64)
    cholesky = cast(npt.NDArray[np.float64], np.linalg.cholesky(covariance_array))
    if not bool(np.isfinite(cholesky).all()):
        raise ValueError("fixture Cholesky factor is non-finite")

    cells: list[ConvergenceCellEvidence] = []
    final_mean: tuple[float, ...] | None = None
    final_covariance: tuple[tuple[float, ...], ...] | None = None
    for scenario_count in NORMAL_MC_CONVERGENCE_COUNT_LADDER:
        cell, cell_mean, cell_covariance = _run_cell(
            fixture=fixture,
            origin=origin,
            scenario_count=scenario_count,
            cholesky=cholesky,
        )
        cells.append(cell)
        if cell_mean is not None:
            final_mean = cell_mean
            final_covariance = cell_covariance
    if final_mean is None or final_covariance is None:
        raise ValueError("final moment evidence is absent")
    gross = math.fsum(abs(value) for value in exposures)
    return NormalMCConvergenceInput(
        algorithm_id=NORMAL_MC_ANALYTICAL_CONVERGENCE_ID,
        fixture_id=fixture.fixture_id,
        fixture_version=fixture.fixture_version,
        root_seed=fixture.root_seed,
        portfolio=ConvergencePortfolio(
            portfolio_snapshot_id=fixture.portfolio_snapshot_id,
            valuation_origin_id=fixture.valuation_origin_id,
            ordered_risk_factor_ids=fixture.ordered_risk_factor_ids,
            signed_dollar_exposures=exposures,
            current_value=float(origin.current_value),
            gross_market_exposure=gross,
        ),
        covariance=covariance_input,
        analytical=analytical,
        cells=tuple(cells),
        final_sample_mean=final_mean,
        final_sample_covariance=final_covariance,
        accepted_false_failure_rationale=ACCEPTED_FALSE_FAILURE_RATIONALE,
    )


def run_normal_mc_convergence_fixture(
    fixture: NormalMCConvergenceFixture = M3_007_NORMAL_MC_CONVERGENCE_FIXTURE,
) -> NormalMCConvergenceAssessment:
    """Run and fail closed on the complete M3-007 release-evidence contract."""

    return assess_normal_mc_convergence(build_normal_mc_convergence_input(fixture))


__all__ = [
    "M3_007_NORMAL_MC_CONVERGENCE_FIXTURE",
    "NormalMCConvergenceFixture",
    "build_normal_mc_convergence_input",
    "run_normal_mc_convergence_fixture",
]
