"""Deterministic product-neutral M4 all-model reference workload.

The module builds a compact synthetic specification into the exact 100-position,
1,250-session reference calculation.  It calls production fit, simulation, valuation,
risk, and persistence boundaries; it owns no user workflow, provider I/O, or financial
formula.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Final, cast

import numpy as np

from equity_risk_engine.acquisition.contracts import (
    ProviderResolutionRecord,
    provider_finalization_instant,
)
from equity_risk_engine.data.returns import (
    ESTIMATION_WINDOW_POLICY_ID,
    RETURN_QUALITY_POLICY_ID,
    AlignedReturnHistory,
    build_aligned_return_history,
)
from equity_risk_engine.data.snapshots import MarketPriceObservation, MarketSnapshot, SourceVintage
from equity_risk_engine.domain.calculation import CalculationIdentity, RunType
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.findings import CanonicalObject
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_SUPPORT_START,
    US_EQUITIES_CALENDAR_VERSION,
    USEquitiesCalendar,
)
from equity_risk_engine.domain.portfolio_intent import RetailPortfolioIntent, RetailWeightRow
from equity_risk_engine.domain.provenance import HistoryOrigin, HistoryProvenance
from equity_risk_engine.domain.quantity_portfolio import QuantityInstrumentType
from equity_risk_engine.domain.vocabulary import HistoricalMode
from equity_risk_engine.models.contracts import (
    ONE_SESSION_ES_CONFIDENCES,
    ONE_SESSION_VAR_CONFIDENCES,
    TEN_SESSION_ES_CONFIDENCES,
    TEN_SESSION_VAR_CONFIDENCES,
    AnalyticalRiskOutput,
    EvaluationMethod,
    EvaluationOutcomeStatus,
    FitOutcomeStatus,
    FittedModel,
    Horizon,
    ModelDescriptor,
    ModelEvaluationOutcome,
    ModelEvaluationRequest,
    ModelFamily,
    ModelFitRequest,
    OutputDiscriminant,
    ScenarioProfile,
    StorageProfile,
)
from equity_risk_engine.models.delta_normal import DeltaNormalModel
from equity_risk_engine.models.filtered_historical import (
    FilteredHistoricalFitArtifacts,
    construct_filtered_historical_model,
)
from equity_risk_engine.models.fit_lineage import assemble_model_fit_request
from equity_risk_engine.models.historical import construct_historical_multi_horizon_model
from equity_risk_engine.models.student_t import StudentTModel
from equity_risk_engine.models.volatility import (
    ConditionalVolatilityFitResult,
    VolatilityFactorInput,
    VolatilityReturnPoint,
    fit_conditional_volatility_factor,
)
from equity_risk_engine.risk.filtered_historical import (
    FhsOneSessionRiskResult,
    FhsTenSessionRiskResult,
    calculate_fhs_one_session_risk,
    calculate_fhs_ten_session_risk,
)
from equity_risk_engine.risk.historical import (
    HistoricalV2RiskResult,
    calculate_historical_v2_risk,
)
from equity_risk_engine.risk.normal_mc import (
    NormalMCRiskResult,
    calculate_normal_mc_compact_risk,
)
from equity_risk_engine.risk.precision import PrecisionStatus
from equity_risk_engine.simulation.filtered_historical import (
    FhsOneSessionScenarioSet,
    FhsTenSessionScenarioSet,
    enumerate_fhs_one_session_scenarios,
    enumerate_fhs_ten_session_scenarios,
)
from equity_risk_engine.simulation.historical import (
    HistoricalV2ScenarioSet,
    enumerate_direct_historical_ten_session_scenarios,
    enumerate_historical_v2_one_session_scenarios,
)
from equity_risk_engine.simulation.normal_mc import (
    NormalMCMarketScenarioStream,
    NormalMCStreamPlan,
    prepare_normal_mc_market_scenario_stream,
    validate_normal_mc_stream_plan,
)
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput
from equity_risk_engine.valuation.filtered_historical import (
    FhsValuedScenarioSet,
    value_fhs_one_session_scenarios,
    value_fhs_ten_session_scenarios,
)
from equity_risk_engine.valuation.historical import (
    HistoricalV2ValuedScenarioSet,
    value_historical_v2_scenarios,
)
from equity_risk_engine.valuation.normal_mc import (
    NormalMCCompactValuationBatch,
    NormalMCCompactValuedScenarioSet,
    assemble_normal_mc_compact_valued_scenario_set,
    value_normal_mc_scenario_stream_partition_compact,
)
from equity_risk_engine.valuation.retail import RetailValuationOrigin, build_retail_valuation_origin

M4_REFERENCE_FIXTURE_SCHEMA_VERSION: Final = "M4_ALL_MODEL_REFERENCE_FIXTURE_V1"
M4_REFERENCE_RETURN_ALGORITHM_ID: Final = "PCG64DXSM_COMMON_NU8_FACTOR_RETURNS_V1"
M4_REFERENCE_CODE_SOURCE_ID: Final = "m4-reference-code-source-v1"
M4_REFERENCE_NUMERICAL_PROFILE_ID: Final = "numpy-scipy-binary64-qualified-v1"
M4_REFERENCE_ESTIMATION_WINDOW_POLICY_ID: Final = "LATEST_1250_MINIMUM_750_V1"
M4_REFERENCE_DATA_QUALITY_POLICY_ID: Final = "EQUITY_RETURN_QUALITY_V1"
M4_REFERENCE_WORKER_COUNTS: Final = (1, 2, 4)
M4_REFERENCE_ROOT_SEED: Final = 0x4D34524546455245
M4_REFERENCE_FORECAST_SESSION: Final = date(2026, 8, 7)
_VOLATILITY_CONCURRENT_FIT_LIMIT: Final = 1
_VOLATILITY_THREAD_NAME_PREFIX: Final = "m4-reference-volatility"
_NORMAL_MC_THREAD_NAME_PREFIX: Final = "m4-reference-normal-mc"


class M4ReferenceError(ValueError):
    """Stable benchmark-only validation or orchestration failure."""


@dataclass(frozen=True, slots=True)
class M4ReferenceFixtureSpec:
    """Compact canonical specification; no large matrix is committed or serialized."""

    schema_version: str = M4_REFERENCE_FIXTURE_SCHEMA_VERSION
    return_generation_algorithm_id: str = M4_REFERENCE_RETURN_ALGORITHM_ID
    root_seed: int = M4_REFERENCE_ROOT_SEED
    forecast_session: date = M4_REFERENCE_FORECAST_SESSION
    position_count: int = 100
    return_count: int = 1250
    portfolio_amount: Decimal = Decimal("1000000")

    def __post_init__(self) -> None:
        if (
            self.schema_version != M4_REFERENCE_FIXTURE_SCHEMA_VERSION
            or self.return_generation_algorithm_id != M4_REFERENCE_RETURN_ALGORITHM_ID
            or type(self.root_seed) is not int
            or self.root_seed < 0
            or type(self.forecast_session) is not date
            or self.position_count != 100
            or self.return_count != 1250
            or self.portfolio_amount != Decimal("1000000")
        ):
            raise M4ReferenceError("M4_REFERENCE_FIXTURE_SPEC_INVALID")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "forecast_session": self.forecast_session,
            "portfolio_amount": self.portfolio_amount,
            "position_count": self.position_count,
            "return_count": self.return_count,
            "return_generation_algorithm_id": self.return_generation_algorithm_id,
            "root_seed": self.root_seed,
            "schema_version": self.schema_version,
        }

    @property
    def fixture_id(self) -> str:
        return canonical_sha256_id(self.canonical_payload())


M4_REFERENCE_FIXTURE_SPEC: Final = M4ReferenceFixtureSpec()


@dataclass(frozen=True, slots=True)
class M4ReferenceFixture:
    """Generated in-memory workload and exact source/valuation lineage."""

    spec: M4ReferenceFixtureSpec
    fixture_id: str
    calculation: CalculationIdentity
    ordered_risk_factor_ids: tuple[str, ...]
    selected_return_dates: tuple[date, ...]
    ordered_source_schedule_indices: tuple[int, ...]
    return_matrix: tuple[tuple[float, ...], ...]
    source_return_id_matrix: tuple[tuple[str, ...], ...]
    return_snapshot_id: str
    source_market_snapshot_id: str
    source_hashes: tuple[str, ...]
    aligned_return_history: AlignedReturnHistory
    valuation_origin: RetailValuationOrigin
    analytical_exposure: AnalyticalExposureInput

    @property
    def calculation_id(self) -> str:
        return self.calculation.calculation_id

    def fit_request(self, descriptor: ModelDescriptor) -> ModelFitRequest:
        return assemble_model_fit_request(
            self.aligned_return_history,
            descriptor,
            child_calculation_id=self.calculation_id,
            numerical_execution_profile_id=M4_REFERENCE_NUMERICAL_PROFILE_ID,
            source_hashes=self.source_hashes,
            forecast_as_of=self.aligned_return_history.market_data_cutoff,
            forecast_session=self.spec.forecast_session,
            estimation_window_policy_id=ESTIMATION_WINDOW_POLICY_ID,
            data_quality_policy_id=RETURN_QUALITY_POLICY_ID,
        )

    def evaluation_child_id(self, method: EvaluationMethod) -> str:
        if type(method) is not EvaluationMethod:
            raise M4ReferenceError("M4_REFERENCE_EVALUATION_METHOD_INVALID")
        return self.calculation_id


def _synthetic_returns(spec: M4ReferenceFixtureSpec) -> tuple[tuple[float, ...], ...]:
    rng = np.random.Generator(np.random.PCG64DXSM(spec.root_seed))
    common = rng.standard_normal((spec.return_count, 1))
    sectors = rng.standard_normal((spec.return_count, 10))
    idiosyncratic = rng.standard_normal((spec.return_count, spec.position_count))
    scale = np.sqrt(8.0 / rng.chisquare(8.0, size=(spec.return_count, 1)))
    sector_index = np.arange(spec.position_count, dtype=np.int64) % 10
    mixed = (
        math.sqrt(0.20) * common
        + math.sqrt(0.15) * sectors[:, sector_index]
        + math.sqrt(0.65) * idiosyncratic
    )
    returns = np.asarray(0.01 * scale * mixed, dtype=np.float64)
    if returns.shape != (spec.return_count, spec.position_count) or not bool(
        np.isfinite(returns).all()
    ):
        raise M4ReferenceError("M4_REFERENCE_RETURN_GENERATION_FAILED")
    covariance = np.cov(returns, rowvar=False, ddof=1)
    eigenvalues = np.linalg.eigvalsh(covariance)
    if not bool(np.isfinite(eigenvalues).all()) or float(eigenvalues[0]) <= 0.0:
        raise M4ReferenceError("M4_REFERENCE_COVARIANCE_SINGULAR")
    return tuple(tuple(float(value) for value in row) for row in returns)


def _historical_aligned_return_history(
    *,
    spec: M4ReferenceFixtureSpec,
    fixture_id: str,
    factor_ids: tuple[str, ...],
    target_returns: tuple[tuple[float, ...], ...],
    price_dates: tuple[date, ...],
    revision_mutation: tuple[int, int] | None,
) -> AlignedReturnHistory:
    """Build the fit source through public price-to-return lineage boundaries."""

    if len(price_dates) != spec.return_count + 1:
        raise M4ReferenceError("M4_REFERENCE_PRICE_SESSION_COUNT_INVALID")
    finalization = provider_finalization_instant(
        spec.forecast_session,
        "TIINGO_EOD_FINALIZED_SESSION_V1",
    )
    issued = finalization + timedelta(minutes=5)
    vintage_id = "synthetic-m4-reference-history-vintage-v1"
    prices: list[MarketPriceObservation] = []
    for factor_index, factor_id in enumerate(factor_ids):
        current = 100.0 + factor_index / 100.0
        factor_prices = [current]
        for row in target_returns:
            current *= math.exp(row[factor_index])
            if not math.isfinite(current) or current <= 0.0:
                raise M4ReferenceError("M4_REFERENCE_PRICE_GENERATION_FAILED")
            factor_prices.append(current)
        for price_index, (trading_date, value) in enumerate(
            zip(price_dates, factor_prices, strict=True)
        ):
            mutated = revision_mutation == (price_index, factor_index)
            revision_id = (
                "sha256-"
                + sha256(
                    (
                        f"{fixture_id}|price-cell|{price_index:04d}|{factor_index:03d}|"
                        f"{value.hex()}|{'MUTATED' if mutated else 'BASE'}"
                    ).encode("ascii")
                ).hexdigest()
            )
            prices.append(
                MarketPriceObservation(
                    security_id=factor_id,
                    trading_date=trading_date,
                    close=Decimal(repr(value)),
                    adjusted_close=Decimal(repr(value)),
                    currency="USD",
                    source="SYNTHETIC_M4_EOD",
                    ingestion_timestamp=finalization,
                    available_at=finalization,
                    data_vintage_id=vintage_id,
                    source_revision_id=revision_id,
                )
            )
    table_digest = canonical_sha256_id(
        {
            "fixture_id": fixture_id,
            "kind": "synthetic-history-table",
            "revision_mutation": (None if revision_mutation is None else list(revision_mutation)),
            "source_revision_ids": [row.source_revision_id for row in prices],
        }
    )
    provenance = HistoryProvenance(
        historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        vintage_available_at=finalization,
        forecast_issued_at=issued,
    )
    snapshot = MarketSnapshot(
        market_data_cutoff=USEquitiesCalendar().session(spec.forecast_session).close_at,
        provenance=provenance,
        calendar_id=US_EQUITIES_CALENDAR_ID,
        calendar_version=US_EQUITIES_CALENDAR_VERSION,
        selection_policy_version="SYNTHETIC_M4_REFERENCE_HISTORY_SELECTION_V1",
        price_observations=tuple(prices),
        corporate_actions=(),
        source_vintages=(
            SourceVintage(
                data_vintage_id=vintage_id,
                source="SYNTHETIC_M4_EOD",
                history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
                available_at=finalization,
                canonical_table_digest=table_digest,
            ),
        ),
    )
    history = build_aligned_return_history(snapshot)
    if (
        history.selected_observation_count != spec.return_count
        or history.ordered_security_ids != factor_ids
        or not history.selected_dates_are_consecutive
    ):
        raise M4ReferenceError("M4_REFERENCE_ALIGNED_HISTORY_INVALID")
    return history


def _valuation_origin(
    *,
    spec: M4ReferenceFixtureSpec,
    fixture_id: str,
    factor_ids: tuple[str, ...],
) -> RetailValuationOrigin:
    weight = Decimal(1) / Decimal(spec.position_count)
    intent = RetailPortfolioIntent(
        spec.portfolio_amount,
        tuple(RetailWeightRow(f"SYN{index:03d}", weight) for index in range(spec.position_count)),
    )
    finalization = provider_finalization_instant(
        spec.forecast_session,
        "TIINGO_EOD_FINALIZED_SESSION_V1",
    )
    issued = finalization + timedelta(minutes=5)
    vintage_id = "synthetic-m4-reference-vintage-v1"
    resolutions = tuple(
        ProviderResolutionRecord(
            provider="TIINGO_EOD_V1",
            provider_policy_id="TIINGO_EOD_V1",
            resolution_policy_version="SYNTHETIC_M4_REFERENCE_RESOLUTION_V1",
            user_ticker=f"SYN{index:03d}",
            lookup_ticker=f"SYN{index:03d}",
            provider_symbol=f"SYN{index:03d}",
            stable_provider_identifier=f"BBG00M4SYN{index:03d}",
            exchange="NASDAQ",
            currency="USD",
            instrument_type=QuantityInstrumentType.EQUITY,
            active=True,
            security_name=f"Synthetic M4 Common Stock {index:03d}",
            effective_from=date(2000, 1, 3),
            effective_to=date(2100, 12, 31),
            retrieval_instant=finalization,
            response_digest=canonical_sha256_id(
                {"fixture_id": fixture_id, "kind": "resolution", "ordinal": index}
            ),
            security_id=factor_ids[index],
            provider_resolution_id=f"synthetic-m4-resolution-{index:03d}",
            source_intent_id=intent.source_intent_id,
            finding_codes=(),
        )
        for index in range(spec.position_count)
    )
    price_rows = tuple(
        MarketPriceObservation(
            security_id=factor_id,
            trading_date=spec.forecast_session,
            close=Decimal("100"),
            adjusted_close=Decimal("100"),
            currency="USD",
            source="TIINGO_EOD_V1",
            ingestion_timestamp=finalization,
            available_at=finalization,
            data_vintage_id=vintage_id,
            source_revision_id=canonical_sha256_id(
                {"fixture_id": fixture_id, "kind": "current-mark", "security_id": factor_id}
            ),
        )
        for factor_id in factor_ids
    )
    table_digest = canonical_sha256_id(
        {
            "fixture_id": fixture_id,
            "kind": "synthetic-market-table",
            "source_revision_ids": [row.source_revision_id for row in price_rows],
        }
    )
    provenance = HistoryProvenance(
        historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        vintage_available_at=finalization,
        forecast_issued_at=issued,
    )
    market_snapshot = MarketSnapshot(
        market_data_cutoff=USEquitiesCalendar().session(spec.forecast_session).close_at,
        provenance=provenance,
        calendar_id=US_EQUITIES_CALENDAR_ID,
        calendar_version=US_EQUITIES_CALENDAR_VERSION,
        selection_policy_version="SYNTHETIC_M4_REFERENCE_MARKET_SELECTION_V1",
        price_observations=price_rows,
        corporate_actions=(),
        source_vintages=(
            SourceVintage(
                data_vintage_id=vintage_id,
                source="TIINGO_EOD_V1",
                history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
                available_at=finalization,
                canonical_table_digest=table_digest,
            ),
        ),
    )
    return build_retail_valuation_origin(intent, resolutions, market_snapshot)


def build_m4_reference_fixture(
    spec: M4ReferenceFixtureSpec = M4_REFERENCE_FIXTURE_SPEC,
    *,
    revision_mutation: tuple[int, int] | None = None,
) -> M4ReferenceFixture:
    """Generate the exact shareable reference matrix, calendar, and public origin."""

    if type(spec) is not M4ReferenceFixtureSpec:
        raise M4ReferenceError("M4_REFERENCE_FIXTURE_SPEC_INVALID")
    calendar = USEquitiesCalendar()
    available = calendar.sessions_in_range(
        US_EQUITIES_CALENDAR_SUPPORT_START,
        spec.forecast_session,
    )
    if len(available) < spec.return_count + 1:
        raise M4ReferenceError("M4_REFERENCE_CALENDAR_RANGE_INSUFFICIENT")
    if revision_mutation is not None and (
        type(revision_mutation) is not tuple
        or len(revision_mutation) != 2
        or any(type(value) is not int for value in revision_mutation)
        or not 0 <= revision_mutation[0] <= spec.return_count
        or not 0 <= revision_mutation[1] < spec.position_count
    ):
        raise M4ReferenceError("M4_REFERENCE_REVISION_MUTATION_INVALID")
    price_sessions = available[-(spec.return_count + 1) :]
    selected = price_sessions[1:]
    dates = tuple(row.session_date for row in selected)
    ordinal_start = len(available) - spec.return_count
    indices = tuple(ordinal_start + index for index in range(spec.return_count))
    if dates[-1] != spec.forecast_session or any(
        right != left + 1 for left, right in zip(indices, indices[1:], strict=False)
    ):
        raise M4ReferenceError("M4_REFERENCE_CALENDAR_NOT_CONSECUTIVE")
    factor_ids = tuple(f"synthetic-us-common-{index:03d}" for index in range(spec.position_count))
    target_returns = _synthetic_returns(spec)
    aligned_history = _historical_aligned_return_history(
        spec=spec,
        fixture_id=spec.fixture_id,
        factor_ids=factor_ids,
        target_returns=target_returns,
        price_dates=tuple(row.session_date for row in price_sessions),
        revision_mutation=revision_mutation,
    )
    dates = tuple(row.end_date for row in aligned_history.aligned_rows)
    returns = tuple(row.log_returns for row in aligned_history.aligned_rows)
    source_ids = tuple(row.return_ids for row in aligned_history.aligned_rows)
    return_snapshot_id = aligned_history.return_snapshot_id
    source_hash = canonical_sha256_id({"fixture_id": spec.fixture_id, "kind": "synthetic-source"})
    origin = _valuation_origin(spec=spec, fixture_id=spec.fixture_id, factor_ids=factor_ids)
    calculation = CalculationIdentity(
        run_type=RunType.DAILY_RISK,
        as_of_timestamp=origin.market_data_cutoff,
        calculation_parameters={
            "fixture_id": spec.fixture_id,
            "horizons": [
                Horizon.ONE_US_SESSION.value,
                Horizon.TEN_US_SESSIONS.value,
            ],
            "model_semantic_major": "2.0",
            "normal_mc_replication_count": 20,
            "normal_mc_total_scenario_count": 100_000,
            "scenario_profile": ScenarioProfile.DAILY_FINAL.value,
            "storage_profile": StorageProfile.FULL_DAILY_RISK.value,
            "workload_schema_version": M4_REFERENCE_FIXTURE_SCHEMA_VERSION,
        },
        code_source_id=M4_REFERENCE_CODE_SOURCE_ID,
        configuration_id=canonical_sha256_id(
            {
                "fixture_id": spec.fixture_id,
                "reference_configuration_version": ("M4_ALL_MODEL_REFERENCE_CONFIGURATION_V1"),
                "return_generation_algorithm_id": (spec.return_generation_algorithm_id),
            }
        ),
        market_snapshot_id=origin.market_snapshot_id,
        portfolio_snapshot_id=origin.portfolio_snapshot.portfolio_snapshot_id,
    )
    fixture = M4ReferenceFixture(
        spec=spec,
        fixture_id=spec.fixture_id,
        calculation=calculation,
        ordered_risk_factor_ids=factor_ids,
        selected_return_dates=dates,
        ordered_source_schedule_indices=indices,
        return_matrix=returns,
        source_return_id_matrix=source_ids,
        return_snapshot_id=return_snapshot_id,
        source_market_snapshot_id=aligned_history.source_market_snapshot_id,
        source_hashes=(source_hash,),
        aligned_return_history=aligned_history,
        valuation_origin=origin,
        analytical_exposure=AnalyticalExposureInput.from_retail_origin(origin),
    )
    if (
        len(fixture.ordered_risk_factor_ids) != 100
        or len(fixture.selected_return_dates) != 1250
        or any(len(row) != 100 for row in fixture.return_matrix)
        or fixture.analytical_exposure.ordered_risk_factor_ids != fixture.ordered_risk_factor_ids
    ):
        raise M4ReferenceError("M4_REFERENCE_FIXTURE_RECONCILIATION_FAILED")
    return fixture


@dataclass(frozen=True, slots=True)
class M4ReferenceFits:
    """The four accepted family fits in canonical family order."""

    delta_normal: FittedModel
    historical: FittedModel
    filtered_historical: FilteredHistoricalFitArtifacts
    student_t: FittedModel

    @property
    def fitted_model_ids(self) -> tuple[str, ...]:
        return (
            self.delta_normal.fitted_model_id,
            self.historical.fitted_model_id,
            self.filtered_historical.fitted_model.fitted_model_id,
            self.student_t.fitted_model_id,
        )


def _volatility_factor_input(
    fixture: M4ReferenceFixture,
    factor_index: int,
) -> VolatilityFactorInput:
    return VolatilityFactorInput(
        risk_factor_id=fixture.ordered_risk_factor_ids[factor_index],
        return_snapshot_id=fixture.return_snapshot_id,
        forecast_session=fixture.spec.forecast_session,
        ordered_points=tuple(
            VolatilityReturnPoint(
                source_session=session,
                source_schedule_index=fixture.ordered_source_schedule_indices[row_index],
                source_return_id=fixture.source_return_id_matrix[row_index][factor_index],
                return_value=fixture.return_matrix[row_index][factor_index],
            )
            for row_index, session in enumerate(fixture.selected_return_dates)
        ),
    )


class _ValidatedPrefitResolver:
    __slots__ = ("_fallback_enabled", "_fixture", "_index_by_factor_id", "_results")

    def __init__(
        self,
        fixture: M4ReferenceFixture,
        results: tuple[ConditionalVolatilityFitResult, ...],
        fallback_enabled: bool,
    ) -> None:
        if (
            type(fallback_enabled) is not bool
            or type(results) is not tuple
            or any(type(row) is not ConditionalVolatilityFitResult for row in results)
            or len(results) != fixture.spec.position_count
            or tuple(row.risk_factor_id for row in results) != fixture.ordered_risk_factor_ids
            or any(
                row.return_snapshot_id != fixture.return_snapshot_id
                or len(row.conditional_variances) != len(fixture.selected_return_dates)
                or len(row.raw_standardized_residuals) != len(fixture.selected_return_dates)
                for row in results
            )
        ):
            raise M4ReferenceError("M4_REFERENCE_VOLATILITY_RESULT_ORDER_INVALID")
        self._fixture = fixture
        self._results = results
        self._fallback_enabled = fallback_enabled
        self._index_by_factor_id = {
            factor_id: index for index, factor_id in enumerate(fixture.ordered_risk_factor_ids)
        }

    def __call__(
        self,
        factor_input: object,
        *,
        symmetric_fallback_enabled: object,
    ) -> ConditionalVolatilityFitResult:
        if (
            type(factor_input) is not VolatilityFactorInput
            or type(symmetric_fallback_enabled) is not bool
            or symmetric_fallback_enabled is not self._fallback_enabled
        ):
            raise M4ReferenceError("M4_REFERENCE_VOLATILITY_INPUT_INVALID")
        index = self._index_by_factor_id.get(factor_input.risk_factor_id)
        if index is None:
            raise M4ReferenceError("M4_REFERENCE_VOLATILITY_LINEAGE_MISMATCH")
        points = factor_input.ordered_points
        if (
            factor_input.return_snapshot_id != self._fixture.return_snapshot_id
            or factor_input.forecast_session != self._fixture.spec.forecast_session
            or len(points) != len(self._fixture.selected_return_dates)
            or any(
                point.source_session != self._fixture.selected_return_dates[row_index]
                or point.source_schedule_index
                != self._fixture.ordered_source_schedule_indices[row_index]
                or point.source_return_id != self._fixture.source_return_id_matrix[row_index][index]
                or point.return_value != self._fixture.return_matrix[row_index][index]
                for row_index, point in enumerate(points)
            )
        ):
            raise M4ReferenceError("M4_REFERENCE_VOLATILITY_LINEAGE_MISMATCH")
        return self._results[index]


def _fit_volatility_factor_task(
    *,
    fixture: M4ReferenceFixture,
    fallback_enabled: bool,
    factor_index: int,
) -> tuple[int, ConditionalVolatilityFitResult]:
    """Construct, fit, and release one transient factor input inside its worker."""

    factor_input = _volatility_factor_input(fixture, factor_index)
    try:
        result = fit_conditional_volatility_factor(
            factor_input,
            symmetric_fallback_enabled=fallback_enabled,
        )
    finally:
        del factor_input
    return factor_index, result


def _validated_volatility_task_result(
    value: object,
    *,
    fixture: M4ReferenceFixture,
    expected_factor_index: int,
) -> ConditionalVolatilityFitResult:
    """Validate a completed thread result before assigning its canonical slot."""

    if type(value) is not tuple or len(value) != 2:
        raise M4ReferenceError("M4_REFERENCE_VOLATILITY_WORKER_FAILED")
    factor_index, result = cast(tuple[object, object], value)
    if (
        type(factor_index) is not int
        or factor_index != expected_factor_index
        or not 0 <= factor_index < fixture.spec.position_count
        or type(result) is not ConditionalVolatilityFitResult
    ):
        raise M4ReferenceError("M4_REFERENCE_VOLATILITY_WORKER_FAILED")
    checked = result
    if (
        checked.risk_factor_id != fixture.ordered_risk_factor_ids[factor_index]
        or checked.return_snapshot_id != fixture.return_snapshot_id
        or len(checked.conditional_variances) != len(fixture.selected_return_dates)
        or len(checked.raw_standardized_residuals) != len(fixture.selected_return_dates)
    ):
        raise M4ReferenceError("M4_REFERENCE_VOLATILITY_WORKER_FAILED")
    return checked


def _coordinate_volatility_threads(
    *,
    fixture: M4ReferenceFixture,
    fallback_enabled: bool,
    worker_count: int,
) -> tuple[ConditionalVolatilityFitResult, ...]:
    """Keep at most one transient factor per bounded thread and order by factor index."""

    factor_count = fixture.spec.position_count
    if type(factor_count) is not int or factor_count <= 0:
        raise M4ReferenceError("M4_REFERENCE_VOLATILITY_PARTITION_INVALID")
    result_by_index: list[ConditionalVolatilityFitResult | None] = [None] * factor_count

    if worker_count == 1:
        try:
            for factor_index in range(factor_count):
                task_result = _fit_volatility_factor_task(
                    fixture=fixture,
                    fallback_enabled=fallback_enabled,
                    factor_index=factor_index,
                )
                result_by_index[factor_index] = _validated_volatility_task_result(
                    task_result,
                    fixture=fixture,
                    expected_factor_index=factor_index,
                )
        except M4ReferenceError:
            raise
        except Exception:
            raise M4ReferenceError("M4_REFERENCE_VOLATILITY_WORKER_FAILED") from None
    else:
        # SLSQP repeatedly calls the Python objective, so simultaneous factor fits do
        # not improve this GIL-enabled reference workload.  Keep the accepted worker
        # pool available while admitting one optimizer at a time; this avoids four
        # concurrent SciPy scratch arenas and preserves exact worker-count invariance.
        active_limit = min(_VOLATILITY_CONCURRENT_FIT_LIMIT, factor_count)
        executor = ThreadPoolExecutor(
            max_workers=worker_count,
            thread_name_prefix=_VOLATILITY_THREAD_NAME_PREFIX,
        )
        pending: dict[Future[tuple[int, ConditionalVolatilityFitResult]], int] = {}
        next_factor_index = 0

        def submit(factor_index: int) -> None:
            pending[
                executor.submit(
                    _fit_volatility_factor_task,
                    fixture=fixture,
                    fallback_enabled=fallback_enabled,
                    factor_index=factor_index,
                )
            ] = factor_index

        try:
            while next_factor_index < active_limit:
                submit(next_factor_index)
                next_factor_index += 1
            while pending:
                completed, _ = wait(tuple(pending), return_when=FIRST_COMPLETED)
                for future in sorted(completed, key=pending.__getitem__):
                    expected_factor_index = pending.pop(future)
                    checked = _validated_volatility_task_result(
                        future.result(),
                        fixture=fixture,
                        expected_factor_index=expected_factor_index,
                    )
                    if result_by_index[expected_factor_index] is not None:
                        raise M4ReferenceError("M4_REFERENCE_VOLATILITY_WORKER_FAILED")
                    result_by_index[expected_factor_index] = checked
                    if next_factor_index < factor_count:
                        submit(next_factor_index)
                        next_factor_index += 1
        except M4ReferenceError:
            raise
        except Exception:
            raise M4ReferenceError("M4_REFERENCE_VOLATILITY_WORKER_FAILED") from None
        finally:
            for future in pending:
                future.cancel()
            executor.shutdown(wait=True, cancel_futures=True)

    if any(result is None for result in result_by_index):
        raise M4ReferenceError("M4_REFERENCE_VOLATILITY_RESULT_ORDER_INVALID")
    return tuple(cast(ConditionalVolatilityFitResult, result) for result in result_by_index)


def _parallel_volatility_fits(
    *,
    fixture: M4ReferenceFixture,
    fallback_enabled: bool,
    worker_count: int,
) -> tuple[ConditionalVolatilityFitResult, ...]:
    if type(worker_count) is not int or worker_count not in M4_REFERENCE_WORKER_COUNTS:
        raise M4ReferenceError("M4_REFERENCE_WORKER_COUNT_INVALID")
    if type(fallback_enabled) is not bool:
        raise M4ReferenceError("M4_REFERENCE_VOLATILITY_INPUT_INVALID")
    results = _coordinate_volatility_threads(
        fixture=fixture,
        fallback_enabled=fallback_enabled,
        worker_count=worker_count,
    )
    if (
        len(results) != fixture.spec.position_count
        or tuple(row.risk_factor_id for row in results) != fixture.ordered_risk_factor_ids
    ):
        raise M4ReferenceError("M4_REFERENCE_VOLATILITY_RESULT_ORDER_INVALID")
    return results


def fit_m4_reference_models(
    fixture: M4ReferenceFixture,
    *,
    worker_count: int,
    stage_observer: Callable[[str], None] | None = None,
) -> M4ReferenceFits:
    """Fit every family, parallelizing only independent volatility columns."""

    if type(fixture) is not M4ReferenceFixture:
        raise M4ReferenceError("M4_REFERENCE_FIXTURE_INVALID")
    delta_model = DeltaNormalModel(code_source_id=M4_REFERENCE_CODE_SOURCE_ID)
    delta_outcome = delta_model.fit(fixture.fit_request(delta_model.descriptor()))
    if delta_outcome.status is FitOutcomeStatus.FIT_FAILED or delta_outcome.fitted_model is None:
        raise M4ReferenceError("M4_REFERENCE_DELTA_NORMAL_FIT_FAILED")
    if stage_observer is not None:
        stage_observer("DELTA_NORMAL_FIT_COMPLETE")

    historical_descriptor = ModelDescriptor(
        model_family=ModelFamily.HISTORICAL_SIMULATION,
        code_source_id=M4_REFERENCE_CODE_SOURCE_ID,
        model_semantic_version="2.0.0",
    )
    historical_fitted = construct_historical_multi_horizon_model(
        historical_descriptor,
        fixture.fit_request(historical_descriptor),
    )
    if stage_observer is not None:
        stage_observer("HISTORICAL_FIT_COMPLETE")

    fhs_descriptor = ModelDescriptor(
        model_family=ModelFamily.FILTERED_HISTORICAL_SIMULATION,
        code_source_id=M4_REFERENCE_CODE_SOURCE_ID,
        model_semantic_version="2.0.0",
        symmetric_fallback_enabled=True,
    )
    fhs_request = fixture.fit_request(fhs_descriptor)
    fallback_enabled = cast(
        bool,
        fhs_descriptor.configuration_payload()["symmetric_fallback_enabled"],
    )
    factor_results = _parallel_volatility_fits(
        fixture=fixture,
        fallback_enabled=fallback_enabled,
        worker_count=worker_count,
    )
    if stage_observer is not None:
        stage_observer("VOLATILITY_FACTOR_FITS_COMPLETE")
    fhs_fitted = construct_filtered_historical_model(
        fhs_descriptor,
        fhs_request,
        fit_factor=_ValidatedPrefitResolver(
            fixture,
            factor_results,
            fallback_enabled,
        ),
    )
    if stage_observer is not None:
        stage_observer("FILTERED_HISTORICAL_FIT_COMPLETE")

    student_model = StudentTModel(code_source_id=M4_REFERENCE_CODE_SOURCE_ID)
    student_outcome = student_model.fit(fixture.fit_request(student_model.descriptor()))
    if (
        student_outcome.status is FitOutcomeStatus.FIT_FAILED
        or student_outcome.fitted_model is None
    ):
        raise M4ReferenceError("M4_REFERENCE_STUDENT_T_FIT_FAILED")
    if stage_observer is not None:
        stage_observer("STUDENT_T_FIT_COMPLETE")
    return M4ReferenceFits(
        delta_normal=delta_outcome.fitted_model,
        historical=historical_fitted,
        filtered_historical=fhs_fitted,
        student_t=student_outcome.fitted_model,
    )


def _scenario_request(
    *,
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
    method: EvaluationMethod,
    horizon: Horizon,
) -> ModelEvaluationRequest:
    return ModelEvaluationRequest(
        child_calculation_id=fixture.evaluation_child_id(method),
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=method,
        horizon=horizon,
        requested_var_confidences=(
            ONE_SESSION_VAR_CONFIDENCES
            if horizon is Horizon.ONE_US_SESSION
            else TEN_SESSION_VAR_CONFIDENCES
        ),
        requested_es_confidences=(
            ONE_SESSION_ES_CONFIDENCES
            if horizon is Horizon.ONE_US_SESSION
            else TEN_SESSION_ES_CONFIDENCES
        ),
        ordered_risk_factor_ids=fitted.fit_request.ordered_risk_factor_ids,
        requested_output=OutputDiscriminant.SCENARIO,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
    )


@dataclass(frozen=True, slots=True)
class M4ReferenceNormalMCEvaluation:
    stream_plan: NormalMCStreamPlan
    market_stream: NormalMCMarketScenarioStream
    valued: NormalMCCompactValuedScenarioSet
    risk: NormalMCRiskResult


def _value_normal_mc_replication_task(
    *,
    market_stream: NormalMCMarketScenarioStream,
    origin: RetailValuationOrigin,
    replication_index: int,
) -> tuple[int, NormalMCCompactValuationBatch]:
    """Generate and value one transient replication entirely inside its worker."""

    batch = value_normal_mc_scenario_stream_partition_compact(
        market_stream=market_stream,
        origin=origin,
        replication_indices=(replication_index,),
    )
    return replication_index, batch


def _validated_normal_mc_task_result(
    value: object,
    *,
    market_stream: NormalMCMarketScenarioStream,
    origin: RetailValuationOrigin,
    expected_replication_index: int,
) -> NormalMCCompactValuationBatch:
    """Validate singleton batch, replication, scenario, and immutable lineage."""

    if type(value) is not tuple or len(value) != 2:
        raise M4ReferenceError("M4_REFERENCE_NORMAL_MC_WORKER_FAILED")
    replication_index, batch = cast(tuple[object, object], value)
    replication_count = len(market_stream.stream_plan.replications)
    if (
        type(replication_index) is not int
        or replication_index != expected_replication_index
        or not 0 <= replication_index < replication_count
        or type(batch) is not NormalMCCompactValuationBatch
    ):
        raise M4ReferenceError("M4_REFERENCE_NORMAL_MC_WORKER_FAILED")
    checked = batch
    replication = market_stream.stream_plan.replications[replication_index]
    expected_security_ids = tuple(row.security_id for row in origin.holdings)
    if len(checked.replication_evidence) != 1:
        raise M4ReferenceError("M4_REFERENCE_NORMAL_MC_WORKER_FAILED")
    evidence = checked.replication_evidence[0]
    stream_evidence = evidence.stream
    if (
        checked.market_scenario_set_id != market_stream.scenario_set_id
        or checked.stream_plan_id != market_stream.stream_plan.stream_plan_id
        or checked.valuation_origin_id != origin.valuation_origin_id
        or checked.portfolio_snapshot_id != origin.portfolio_snapshot.portfolio_snapshot_id
        or checked.ordered_risk_factor_ids != expected_security_ids
        or checked.ordered_risk_factor_ids != market_stream.ordered_risk_factor_ids
        or checked.replication_indices != (replication_index,)
        or evidence.replication_index != replication_index
        or evidence.scenario_id_range != replication.scenario_id_range
        or stream_evidence.semantic_key != replication.semantic_key
        or stream_evidence.root_seed != market_stream.stream_plan.root_seed
        or stream_evidence.replication_index != replication_index
        or stream_evidence.replication_id != replication.replication_id
        or stream_evidence.replication_scenario_count != replication.scenario_count
        or stream_evidence.scenario_id_range != replication.scenario_id_range
        or len(checked.scenarios) != replication.scenario_count
        or any(
            row.replication_index != replication_index
            or row.within_replication_index != within_index
            or row.scenario_id != f"rep-{replication_index:04d}/scenario-{within_index:08d}"
            or row.pooled_weight != replication.pooled_scenario_weight
            or row.replication_weight != replication.replication_scenario_weight
            for within_index, row in enumerate(checked.scenarios)
        )
    ):
        raise M4ReferenceError("M4_REFERENCE_NORMAL_MC_WORKER_FAILED")
    return checked


def _parallel_normal_mc_valuation(
    *,
    market_stream: NormalMCMarketScenarioStream,
    origin: RetailValuationOrigin,
    worker_count: int,
) -> NormalMCCompactValuedScenarioSet:
    """Bound singleton replication work and merge only by canonical scenario identity."""

    if type(worker_count) is not int or worker_count not in M4_REFERENCE_WORKER_COUNTS:
        raise M4ReferenceError("M4_REFERENCE_WORKER_COUNT_INVALID")
    replication_count = len(market_stream.stream_plan.replications)
    if replication_count < worker_count:
        raise M4ReferenceError("M4_REFERENCE_NORMAL_MC_PARTITION_INVALID")
    batch_by_index: list[NormalMCCompactValuationBatch | None] = [None] * replication_count

    if worker_count == 1:
        try:
            for replication_index in range(replication_count):
                task_result = _value_normal_mc_replication_task(
                    market_stream=market_stream,
                    origin=origin,
                    replication_index=replication_index,
                )
                batch_by_index[replication_index] = _validated_normal_mc_task_result(
                    task_result,
                    market_stream=market_stream,
                    origin=origin,
                    expected_replication_index=replication_index,
                )
        except M4ReferenceError:
            raise
        except Exception:
            raise M4ReferenceError("M4_REFERENCE_NORMAL_MC_WORKER_FAILED") from None
    else:
        executor = ThreadPoolExecutor(
            max_workers=worker_count,
            thread_name_prefix=_NORMAL_MC_THREAD_NAME_PREFIX,
        )
        pending: dict[Future[tuple[int, NormalMCCompactValuationBatch]], int] = {}
        next_replication_index = 0

        def submit(replication_index: int) -> None:
            pending[
                executor.submit(
                    _value_normal_mc_replication_task,
                    market_stream=market_stream,
                    origin=origin,
                    replication_index=replication_index,
                )
            ] = replication_index

        try:
            while next_replication_index < min(worker_count, replication_count):
                submit(next_replication_index)
                next_replication_index += 1
            while pending:
                completed, _ = wait(tuple(pending), return_when=FIRST_COMPLETED)
                for future in sorted(completed, key=pending.__getitem__):
                    expected_replication_index = pending.pop(future)
                    checked = _validated_normal_mc_task_result(
                        future.result(),
                        market_stream=market_stream,
                        origin=origin,
                        expected_replication_index=expected_replication_index,
                    )
                    if batch_by_index[expected_replication_index] is not None:
                        raise M4ReferenceError("M4_REFERENCE_NORMAL_MC_WORKER_FAILED")
                    batch_by_index[expected_replication_index] = checked
                    if next_replication_index < replication_count:
                        submit(next_replication_index)
                        next_replication_index += 1
        except M4ReferenceError:
            raise
        except Exception:
            raise M4ReferenceError("M4_REFERENCE_NORMAL_MC_WORKER_FAILED") from None
        finally:
            for future in pending:
                future.cancel()
            executor.shutdown(wait=True, cancel_futures=True)

    if any(batch is None for batch in batch_by_index):
        raise M4ReferenceError("M4_REFERENCE_NORMAL_MC_WORKER_FAILED")
    batches = tuple(cast(NormalMCCompactValuationBatch, batch) for batch in batch_by_index)
    return assemble_normal_mc_compact_valued_scenario_set(
        market_stream=market_stream,
        origin=origin,
        batches=batches,
    )


@dataclass(frozen=True, slots=True)
class M4ReferenceHistoricalEvaluation:
    market: HistoricalV2ScenarioSet
    valued: HistoricalV2ValuedScenarioSet
    risk: HistoricalV2RiskResult


@dataclass(frozen=True, slots=True)
class M4ReferenceFhsOneSessionEvaluation:
    market: FhsOneSessionScenarioSet
    valued: FhsValuedScenarioSet
    risk: FhsOneSessionRiskResult


@dataclass(frozen=True, slots=True)
class M4ReferenceFhsTenSessionEvaluation:
    market: FhsTenSessionScenarioSet
    valued: FhsValuedScenarioSet
    risk: FhsTenSessionRiskResult


@dataclass(frozen=True, slots=True)
class M4ReferenceEvaluations:
    """All seven accepted evaluations and their unchanged production evidence."""

    delta_normal: ModelEvaluationOutcome
    normal_mc: M4ReferenceNormalMCEvaluation
    historical_one_session: M4ReferenceHistoricalEvaluation
    historical_ten_session: M4ReferenceHistoricalEvaluation
    fhs_one_session: M4ReferenceFhsOneSessionEvaluation
    fhs_ten_session: M4ReferenceFhsTenSessionEvaluation
    student_t: ModelEvaluationOutcome

    def logical_payload(self, fits: M4ReferenceFits) -> dict[str, object]:
        if (
            type(self.delta_normal.output) is not AnalyticalRiskOutput
            or type(self.student_t.output) is not AnalyticalRiskOutput
        ):
            raise M4ReferenceError("M4_REFERENCE_ANALYTICAL_OUTPUT_MISSING")
        return {
            "delta_normal": self.delta_normal.output.analytical_payload.canonical_payload(),
            "fhs_one_session": {
                "risk": self.fhs_one_session.risk.canonical_payload(),
                "scenario_set_id": self.fhs_one_session.market.scenario_set_id,
                "valued_scenario_set_id": self.fhs_one_session.valued.valued_scenario_set_id,
            },
            "fhs_ten_session": {
                "risk": self.fhs_ten_session.risk.canonical_payload(),
                "scenario_set_id": self.fhs_ten_session.market.scenario_set_id,
                "valued_scenario_set_id": self.fhs_ten_session.valued.valued_scenario_set_id,
            },
            "fitted_model_ids": list(fits.fitted_model_ids),
            "historical_one_session": {
                "risk": self.historical_one_session.risk.canonical_payload(),
                "scenario_set_id": self.historical_one_session.market.scenario_set_id,
                "valued_scenario_set_id": (
                    self.historical_one_session.valued.valued_scenario_set_id
                ),
            },
            "historical_ten_session": {
                "risk": self.historical_ten_session.risk.canonical_payload(),
                "scenario_set_id": self.historical_ten_session.market.scenario_set_id,
                "valued_scenario_set_id": (
                    self.historical_ten_session.valued.valued_scenario_set_id
                ),
            },
            "normal_mc": {
                "risk": self.normal_mc.risk.canonical_payload(),
                "scenario_set_id": self.normal_mc.market_stream.scenario_set_id,
                "stream_plan_id": self.normal_mc.stream_plan.stream_plan_id,
                "valued_scenario_set_id": self.normal_mc.valued.valued_scenario_set_id,
            },
            "student_t": self.student_t.output.analytical_payload.canonical_payload(),
        }

    def logical_hash(self, fits: M4ReferenceFits) -> str:
        return canonical_sha256_id(self.logical_payload(fits))


@dataclass(frozen=True, slots=True)
class M4AvailableEvaluations:
    """Every available evaluation for a valid 750--1,250-row fit window."""

    delta_normal: ModelEvaluationOutcome
    normal_mc: M4ReferenceNormalMCEvaluation
    historical_one_session: M4ReferenceHistoricalEvaluation
    historical_ten_session: M4ReferenceHistoricalEvaluation | None
    fhs_one_session: M4ReferenceFhsOneSessionEvaluation
    fhs_ten_session: M4ReferenceFhsTenSessionEvaluation | None
    student_t: ModelEvaluationOutcome

    def __post_init__(self) -> None:
        if (self.historical_ten_session is None) != (self.fhs_ten_session is None):
            raise M4ReferenceError("M4_REFERENCE_TEN_SESSION_PAIR_INCOMPLETE")

    @property
    def ten_session_available(self) -> bool:
        return self.historical_ten_session is not None


def _analytical_request(
    *,
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
    method: EvaluationMethod,
) -> ModelEvaluationRequest:
    return ModelEvaluationRequest(
        child_calculation_id=fixture.evaluation_child_id(method),
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=method,
        horizon=Horizon.ONE_US_SESSION,
        requested_var_confidences=ONE_SESSION_VAR_CONFIDENCES,
        requested_es_confidences=ONE_SESSION_ES_CONFIDENCES,
        ordered_risk_factor_ids=fitted.fit_request.ordered_risk_factor_ids,
        requested_output=OutputDiscriminant.ANALYTICAL_RISK,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        analytical_exposure=fixture.analytical_exposure,
    )


def evaluate_m4_reference_delta_normal(
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
) -> ModelEvaluationOutcome:
    """Evaluate the analytical delta-normal reference child."""

    model = DeltaNormalModel(code_source_id=M4_REFERENCE_CODE_SOURCE_ID)
    if model.descriptor() != fitted.descriptor:
        raise M4ReferenceError("M4_REFERENCE_DELTA_NORMAL_DESCRIPTOR_MISMATCH")
    outcome = model.evaluate(
        fitted,
        _analytical_request(
            fixture=fixture,
            fitted=fitted,
            method=EvaluationMethod.ANALYTICAL,
        ),
        None,
    )
    if outcome.status is EvaluationOutcomeStatus.EVALUATION_FAILED or outcome.output is None:
        raise M4ReferenceError("M4_REFERENCE_DELTA_NORMAL_EVALUATION_FAILED")
    return outcome


def evaluate_m4_reference_normal_mc(
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
    *,
    worker_count: int,
) -> M4ReferenceNormalMCEvaluation:
    """Evaluate the replicated 100,000-scenario normal-MC reference child."""

    plan = NormalMCStreamPlan(
        fitted_model=fitted,
        child_calculation_id=fixture.evaluation_child_id(
            EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION
        ),
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        scenario_profile=ScenarioProfile.DAILY_FINAL,
        total_scenario_count=100_000,
        root_seed=fixture.spec.root_seed,
    )
    request = ModelEvaluationRequest(
        child_calculation_id=plan.child_calculation_id,
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
        horizon=Horizon.ONE_US_SESSION,
        requested_var_confidences=ONE_SESSION_VAR_CONFIDENCES,
        requested_es_confidences=ONE_SESSION_ES_CONFIDENCES,
        ordered_risk_factor_ids=fitted.fit_request.ordered_risk_factor_ids,
        requested_output=OutputDiscriminant.SCENARIO,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        requested_scenario_count=100_000,
        scenario_profile=ScenarioProfile.DAILY_FINAL,
        semantic_stream_identity=CanonicalObject(plan.canonical_payload()),
    )
    validate_normal_mc_stream_plan(
        plan=plan,
        descriptor=fitted.descriptor,
        fitted_model=fitted,
        request=request,
    )
    stream = prepare_normal_mc_market_scenario_stream(
        plan=plan,
        covariance_state=fitted.fitted_state,
    )
    valued = _parallel_normal_mc_valuation(
        market_stream=stream,
        origin=fixture.valuation_origin,
        worker_count=worker_count,
    )
    risk = calculate_normal_mc_compact_risk(
        valued_scenarios=valued,
        scenario_profile=ScenarioProfile.DAILY_FINAL,
    )
    if (
        len(plan.replications) != 20
        or len(valued.scenarios) != 100_000
        or any(
            row.precision.precision_status is not PrecisionStatus.PRECISION_PASS
            for row in risk.statistics
        )
    ):
        raise M4ReferenceError("M4_REFERENCE_NORMAL_MC_PRECISION_FAILED")
    return M4ReferenceNormalMCEvaluation(
        stream_plan=plan,
        market_stream=stream,
        valued=valued,
        risk=risk,
    )


def _reference_group_ids(fixture: M4ReferenceFixture) -> tuple[str, ...]:
    """Use only classification evidence carried by the accepted retail boundary."""

    return fixture.analytical_exposure.ordered_group_ids


def evaluate_m4_reference_historical_one_session(
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
) -> M4ReferenceHistoricalEvaluation:
    """Evaluate every selected row in a valid one-session historical child."""

    request = _scenario_request(
        fixture=fixture,
        fitted=fitted,
        method=EvaluationMethod.EMPIRICAL_HISTORICAL,
        horizon=Horizon.ONE_US_SESSION,
    )
    market = enumerate_historical_v2_one_session_scenarios(
        fitted_model=fitted,
        request=request,
    )
    valued = value_historical_v2_scenarios(
        market_scenarios=market,
        origin=fixture.valuation_origin,
        ordered_group_ids=_reference_group_ids(fixture),
    )
    risk = calculate_historical_v2_risk(valued_scenarios=valued)
    expected = len(fixture.selected_return_dates)
    if not 750 <= expected <= 1250 or len(market.scenarios) != expected:
        raise M4ReferenceError("M4_REFERENCE_EMPIRICAL_COUNT_INVALID")
    return M4ReferenceHistoricalEvaluation(market=market, valued=valued, risk=risk)


def evaluate_m4_reference_historical_ten_session(
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
) -> M4ReferenceHistoricalEvaluation:
    """Evaluate the exact 1,241-block direct historical control child."""

    request = _scenario_request(
        fixture=fixture,
        fitted=fitted,
        method=EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
        horizon=Horizon.TEN_US_SESSIONS,
    )
    market = enumerate_direct_historical_ten_session_scenarios(
        fitted_model=fitted,
        request=request,
    )
    valued = value_historical_v2_scenarios(
        market_scenarios=market,
        origin=fixture.valuation_origin,
        ordered_group_ids=_reference_group_ids(fixture),
    )
    risk = calculate_historical_v2_risk(valued_scenarios=valued)
    if len(market.scenarios) != 1241:
        raise M4ReferenceError("M4_REFERENCE_EMPIRICAL_COUNT_INVALID")
    return M4ReferenceHistoricalEvaluation(market=market, valued=valued, risk=risk)


def evaluate_m4_reference_fhs_one_session(
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
) -> M4ReferenceFhsOneSessionEvaluation:
    """Evaluate every selected residual in a valid one-session FHS child."""

    request = _scenario_request(
        fixture=fixture,
        fitted=fitted,
        method=EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
        horizon=Horizon.ONE_US_SESSION,
    )
    market = enumerate_fhs_one_session_scenarios(
        fitted_model=fitted,
        request=request,
    )
    valued = value_fhs_one_session_scenarios(
        market_scenarios=market,
        origin=fixture.valuation_origin,
        ordered_group_ids=_reference_group_ids(fixture),
    )
    risk = calculate_fhs_one_session_risk(valued_scenarios=valued)
    expected = len(fixture.selected_return_dates)
    if not 750 <= expected <= 1250 or len(market.scenarios) != expected:
        raise M4ReferenceError("M4_REFERENCE_EMPIRICAL_COUNT_INVALID")
    return M4ReferenceFhsOneSessionEvaluation(market=market, valued=valued, risk=risk)


def evaluate_m4_reference_fhs_ten_session(
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
) -> M4ReferenceFhsTenSessionEvaluation:
    """Evaluate the exact 1,241-block recursive FHS reference child."""

    request = _scenario_request(
        fixture=fixture,
        fitted=fitted,
        method=EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
        horizon=Horizon.TEN_US_SESSIONS,
    )
    market = enumerate_fhs_ten_session_scenarios(
        fitted_model=fitted,
        request=request,
    )
    valued = value_fhs_ten_session_scenarios(
        market_scenarios=market,
        origin=fixture.valuation_origin,
        ordered_group_ids=_reference_group_ids(fixture),
    )
    risk = calculate_fhs_ten_session_risk(valued_scenarios=valued)
    if len(market.scenarios) != 1241:
        raise M4ReferenceError("M4_REFERENCE_EMPIRICAL_COUNT_INVALID")
    return M4ReferenceFhsTenSessionEvaluation(market=market, valued=valued, risk=risk)


def evaluate_m4_reference_student_t(
    fixture: M4ReferenceFixture,
    fitted: FittedModel,
) -> ModelEvaluationOutcome:
    """Evaluate the analytical covariance-matched delta-t reference child."""

    model = StudentTModel(code_source_id=M4_REFERENCE_CODE_SOURCE_ID)
    if model.descriptor() != fitted.descriptor:
        raise M4ReferenceError("M4_REFERENCE_STUDENT_T_DESCRIPTOR_MISMATCH")
    outcome = model.evaluate(
        fitted,
        _analytical_request(
            fixture=fixture,
            fitted=fitted,
            method=EvaluationMethod.ANALYTICAL_DELTA_T,
        ),
        None,
    )
    if outcome.status is EvaluationOutcomeStatus.EVALUATION_FAILED or outcome.output is None:
        raise M4ReferenceError("M4_REFERENCE_STUDENT_T_EVALUATION_FAILED")
    return outcome


def evaluate_m4_reference_models(
    fixture: M4ReferenceFixture,
    fits: M4ReferenceFits,
    *,
    worker_count: int,
) -> M4ReferenceEvaluations:
    """Run every accepted M4 method and exact horizon/risk grid once."""

    delta_model = DeltaNormalModel(code_source_id=M4_REFERENCE_CODE_SOURCE_ID)
    if delta_model.descriptor() != fits.delta_normal.descriptor:
        raise M4ReferenceError("M4_REFERENCE_DELTA_NORMAL_DESCRIPTOR_MISMATCH")
    delta = delta_model.evaluate(
        fits.delta_normal,
        _analytical_request(
            fixture=fixture,
            fitted=fits.delta_normal,
            method=EvaluationMethod.ANALYTICAL,
        ),
        None,
    )
    if delta.status is EvaluationOutcomeStatus.EVALUATION_FAILED or delta.output is None:
        raise M4ReferenceError("M4_REFERENCE_DELTA_NORMAL_EVALUATION_FAILED")

    normal_plan = NormalMCStreamPlan(
        fitted_model=fits.delta_normal,
        child_calculation_id=fixture.evaluation_child_id(
            EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION
        ),
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        scenario_profile=ScenarioProfile.DAILY_FINAL,
        total_scenario_count=100_000,
        root_seed=fixture.spec.root_seed,
    )
    normal_request = ModelEvaluationRequest(
        child_calculation_id=normal_plan.child_calculation_id,
        fitted_model_id=fits.delta_normal.fitted_model_id,
        evaluation_method=EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
        horizon=Horizon.ONE_US_SESSION,
        requested_var_confidences=ONE_SESSION_VAR_CONFIDENCES,
        requested_es_confidences=ONE_SESSION_ES_CONFIDENCES,
        ordered_risk_factor_ids=fits.delta_normal.fit_request.ordered_risk_factor_ids,
        requested_output=OutputDiscriminant.SCENARIO,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        requested_scenario_count=100_000,
        scenario_profile=ScenarioProfile.DAILY_FINAL,
        semantic_stream_identity=CanonicalObject(normal_plan.canonical_payload()),
    )
    validate_normal_mc_stream_plan(
        plan=normal_plan,
        descriptor=fits.delta_normal.descriptor,
        fitted_model=fits.delta_normal,
        request=normal_request,
    )
    normal_stream = prepare_normal_mc_market_scenario_stream(
        plan=normal_plan,
        covariance_state=fits.delta_normal.fitted_state,
    )
    normal_valued = _parallel_normal_mc_valuation(
        market_stream=normal_stream,
        origin=fixture.valuation_origin,
        worker_count=worker_count,
    )
    normal_risk = calculate_normal_mc_compact_risk(
        valued_scenarios=normal_valued,
        scenario_profile=ScenarioProfile.DAILY_FINAL,
    )
    if (
        len(normal_plan.replications) != 20
        or len(normal_valued.scenarios) != 100_000
        or any(
            row.precision.precision_status is not PrecisionStatus.PRECISION_PASS
            for row in normal_risk.statistics
        )
    ):
        raise M4ReferenceError("M4_REFERENCE_NORMAL_MC_PRECISION_FAILED")

    groups = _reference_group_ids(fixture)
    historical_one_request = _scenario_request(
        fixture=fixture,
        fitted=fits.historical,
        method=EvaluationMethod.EMPIRICAL_HISTORICAL,
        horizon=Horizon.ONE_US_SESSION,
    )
    historical_one_market = enumerate_historical_v2_one_session_scenarios(
        fitted_model=fits.historical,
        request=historical_one_request,
    )
    historical_one_valued = value_historical_v2_scenarios(
        market_scenarios=historical_one_market,
        origin=fixture.valuation_origin,
        ordered_group_ids=groups,
    )
    historical_one_risk = calculate_historical_v2_risk(valued_scenarios=historical_one_valued)

    historical_ten_request = _scenario_request(
        fixture=fixture,
        fitted=fits.historical,
        method=EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
        horizon=Horizon.TEN_US_SESSIONS,
    )
    historical_ten_market = enumerate_direct_historical_ten_session_scenarios(
        fitted_model=fits.historical,
        request=historical_ten_request,
    )
    historical_ten_valued = value_historical_v2_scenarios(
        market_scenarios=historical_ten_market,
        origin=fixture.valuation_origin,
        ordered_group_ids=groups,
    )
    historical_ten_risk = calculate_historical_v2_risk(valued_scenarios=historical_ten_valued)

    fhs_fitted = fits.filtered_historical.fitted_model
    fhs_one_request = _scenario_request(
        fixture=fixture,
        fitted=fhs_fitted,
        method=EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
        horizon=Horizon.ONE_US_SESSION,
    )
    fhs_one_market = enumerate_fhs_one_session_scenarios(
        fitted_model=fhs_fitted,
        request=fhs_one_request,
    )
    fhs_one_valued = value_fhs_one_session_scenarios(
        market_scenarios=fhs_one_market,
        origin=fixture.valuation_origin,
        ordered_group_ids=groups,
    )
    fhs_one_risk = calculate_fhs_one_session_risk(valued_scenarios=fhs_one_valued)

    fhs_ten_request = _scenario_request(
        fixture=fixture,
        fitted=fhs_fitted,
        method=EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
        horizon=Horizon.TEN_US_SESSIONS,
    )
    fhs_ten_market = enumerate_fhs_ten_session_scenarios(
        fitted_model=fhs_fitted,
        request=fhs_ten_request,
    )
    fhs_ten_valued = value_fhs_ten_session_scenarios(
        market_scenarios=fhs_ten_market,
        origin=fixture.valuation_origin,
        ordered_group_ids=groups,
    )
    fhs_ten_risk = calculate_fhs_ten_session_risk(valued_scenarios=fhs_ten_valued)

    student_model = StudentTModel(code_source_id=M4_REFERENCE_CODE_SOURCE_ID)
    if student_model.descriptor() != fits.student_t.descriptor:
        raise M4ReferenceError("M4_REFERENCE_STUDENT_T_DESCRIPTOR_MISMATCH")
    student = student_model.evaluate(
        fits.student_t,
        _analytical_request(
            fixture=fixture,
            fitted=fits.student_t,
            method=EvaluationMethod.ANALYTICAL_DELTA_T,
        ),
        None,
    )
    if student.status is EvaluationOutcomeStatus.EVALUATION_FAILED or student.output is None:
        raise M4ReferenceError("M4_REFERENCE_STUDENT_T_EVALUATION_FAILED")
    if (
        len(historical_one_market.scenarios) != 1250
        or len(historical_ten_market.scenarios) != 1241
        or len(fhs_one_market.scenarios) != 1250
        or len(fhs_ten_market.scenarios) != 1241
    ):
        raise M4ReferenceError("M4_REFERENCE_EMPIRICAL_COUNT_INVALID")
    return M4ReferenceEvaluations(
        delta_normal=delta,
        normal_mc=M4ReferenceNormalMCEvaluation(
            stream_plan=normal_plan,
            market_stream=normal_stream,
            valued=normal_valued,
            risk=normal_risk,
        ),
        historical_one_session=M4ReferenceHistoricalEvaluation(
            market=historical_one_market,
            valued=historical_one_valued,
            risk=historical_one_risk,
        ),
        historical_ten_session=M4ReferenceHistoricalEvaluation(
            market=historical_ten_market,
            valued=historical_ten_valued,
            risk=historical_ten_risk,
        ),
        fhs_one_session=M4ReferenceFhsOneSessionEvaluation(
            market=fhs_one_market,
            valued=fhs_one_valued,
            risk=fhs_one_risk,
        ),
        fhs_ten_session=M4ReferenceFhsTenSessionEvaluation(
            market=fhs_ten_market,
            valued=fhs_ten_valued,
            risk=fhs_ten_risk,
        ),
        student_t=student,
    )


def evaluate_m4_available_models(
    fixture: M4ReferenceFixture,
    fits: M4ReferenceFits,
    *,
    worker_count: int,
) -> M4AvailableEvaluations:
    """Evaluate the accepted matrix while omitting only an unavailable 10D pair."""

    count = len(fixture.selected_return_dates)
    consecutive = count == 1250 and all(
        right == left + 1
        for left, right in zip(
            fixture.ordered_source_schedule_indices,
            fixture.ordered_source_schedule_indices[1:],
            strict=False,
        )
    )
    if not 750 <= count <= 1250:
        raise M4ReferenceError("M4_REFERENCE_EMPIRICAL_COUNT_INVALID")
    if consecutive:
        complete = evaluate_m4_reference_models(
            fixture,
            fits,
            worker_count=worker_count,
        )
        return M4AvailableEvaluations(
            delta_normal=complete.delta_normal,
            normal_mc=complete.normal_mc,
            historical_one_session=complete.historical_one_session,
            historical_ten_session=complete.historical_ten_session,
            fhs_one_session=complete.fhs_one_session,
            fhs_ten_session=complete.fhs_ten_session,
            student_t=complete.student_t,
        )
    return M4AvailableEvaluations(
        delta_normal=evaluate_m4_reference_delta_normal(fixture, fits.delta_normal),
        normal_mc=evaluate_m4_reference_normal_mc(
            fixture,
            fits.delta_normal,
            worker_count=worker_count,
        ),
        historical_one_session=evaluate_m4_reference_historical_one_session(
            fixture,
            fits.historical,
        ),
        historical_ten_session=None,
        fhs_one_session=evaluate_m4_reference_fhs_one_session(
            fixture,
            fits.filtered_historical.fitted_model,
        ),
        fhs_ten_session=None,
        student_t=evaluate_m4_reference_student_t(fixture, fits.student_t),
    )


__all__ = [
    "M4_REFERENCE_FIXTURE_SCHEMA_VERSION",
    "M4_REFERENCE_FIXTURE_SPEC",
    "M4_REFERENCE_ROOT_SEED",
    "M4_REFERENCE_WORKER_COUNTS",
    "M4AvailableEvaluations",
    "M4ReferenceError",
    "M4ReferenceEvaluations",
    "M4ReferenceFhsOneSessionEvaluation",
    "M4ReferenceFhsTenSessionEvaluation",
    "M4ReferenceFits",
    "M4ReferenceFixture",
    "M4ReferenceFixtureSpec",
    "M4ReferenceHistoricalEvaluation",
    "M4ReferenceNormalMCEvaluation",
    "build_m4_reference_fixture",
    "evaluate_m4_reference_delta_normal",
    "evaluate_m4_available_models",
    "evaluate_m4_reference_fhs_one_session",
    "evaluate_m4_reference_fhs_ten_session",
    "evaluate_m4_reference_historical_one_session",
    "evaluate_m4_reference_historical_ten_session",
    "evaluate_m4_reference_models",
    "evaluate_m4_reference_normal_mc",
    "evaluate_m4_reference_student_t",
    "fit_m4_reference_models",
]
