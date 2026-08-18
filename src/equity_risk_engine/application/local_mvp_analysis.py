"""D161 composition of governed market data and the existing M4/M5 engine."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Final, cast
from uuid import uuid4

from equity_risk_engine.acquisition.contracts import (
    TIINGO_EOD_FINALIZED_SESSION_POLICY_ID,
    AcquisitionRequest,
    ProviderPolicyRef,
    ProviderResolutionRecord,
    ResolutionRequest,
    require_supported_resolution_record,
    select_provider_finalized_session,
)
from equity_risk_engine.acquisition.credentials import TiingoCredentialCustody
from equity_risk_engine.acquisition.freshness import SealedSnapshotCacheEntry
from equity_risk_engine.acquisition.market_data import (
    SealedTiingoEodResponse,
    build_tiingo_market_data_seal,
)
from equity_risk_engine.acquisition.providers import (
    OpenFigiTiingoResolver,
    ProviderWireClient,
    required_provider_calls,
)
from equity_risk_engine.application.retail_results import (
    RETAIL_BENCHMARK_POLICY_ID,
    RETAIL_DISPLAY_POLICY_ID,
    RETAIL_TARGET_SESSION_POLICY_ID,
    RetailResultContextInput,
    calculate_and_seal_retail_results,
)
from equity_risk_engine.application.vertical_slice import ResolvedPortfolioIntent
from equity_risk_engine.data.returns import AlignedReturnHistory, build_aligned_return_history
from equity_risk_engine.data.snapshots import MarketSnapshot
from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_SUPPORT_START,
    US_EQUITIES_CALENDAR_VERSION,
    USEquitiesCalendar,
)
from equity_risk_engine.domain.portfolio_intent import RetailPortfolioIntent
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.models.contracts import (
    AnalyticalRiskOutput,
    EvaluationMethod,
    EvaluationOutcomeStatus,
    Horizon,
    ModelDescriptor,
    ModelFamily,
)
from equity_risk_engine.models.delta_normal import DeltaNormalModel
from equity_risk_engine.models.student_t import StudentTModel
from equity_risk_engine.persistence.advanced_risk_artifacts import (
    build_advanced_risk_sealed_package,
)
from equity_risk_engine.persistence.contracts import SealedPackage
from equity_risk_engine.risk.filtered_historical import FhsOneSessionRiskResult
from equity_risk_engine.risk.historical import HistoricalV2RiskResult
from equity_risk_engine.risk.retail_analytics import (
    RETAIL_ANALYTICS_POLICY_ID,
    RetailReturnPanel,
)
from equity_risk_engine.testing.m4_all_model_reference import (
    M4_REFERENCE_CODE_SOURCE_ID,
    M4_REFERENCE_DATA_QUALITY_POLICY_ID,
    M4_REFERENCE_ESTIMATION_WINDOW_POLICY_ID,
    M4_REFERENCE_NUMERICAL_PROFILE_ID,
    M4ReferenceFixture,
    evaluate_m4_available_models,
    evaluate_m4_reference_delta_normal,
    evaluate_m4_reference_fhs_one_session,
    evaluate_m4_reference_fhs_ten_session,
    evaluate_m4_reference_historical_one_session,
    evaluate_m4_reference_historical_ten_session,
    evaluate_m4_reference_student_t,
    fit_m4_reference_models,
)
from equity_risk_engine.testing.m4_reference_artifacts import project_m4_available_artifacts
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput
from equity_risk_engine.valuation.retail import RetailValuationOrigin, build_retail_valuation_origin

LOCAL_MVP_INTEGRATION_ID: Final = "RELEASE_1_FEATURE_INTEGRATION_V1"
LOCAL_MVP_CONFIGURATION_ID: Final = "RELEASE_1_FULL_WALK_FORWARD_CONFIGURATION_V1"
LOCAL_MVP_ROOT_SEED: Final = 0x4C4F43414C4D5650
LOCAL_MVP_PRICE_SESSION_COUNT: Final = 1301
LOCAL_MVP_ESTIMATION_RETURN_COUNT: Final = 1250
LOCAL_MVP_REALIZATION_HORIZON: Final = 10
LOCAL_MVP_COMPLETE_ORIGIN_COUNT: Final = (
    LOCAL_MVP_PRICE_SESSION_COUNT
    - LOCAL_MVP_ESTIMATION_RETURN_COUNT
    - LOCAL_MVP_REALIZATION_HORIZON
)
LOCAL_MVP_WORKER_COUNT: Final = 1
LOCAL_MVP_DEPENDENCY_LOCK_ID: Final = "uv-lock-2026-08-02"


def provider_policy() -> ProviderPolicyRef:
    """Return the exact accepted Tiingo/OpenFIGI provider-policy identity."""

    return ProviderPolicyRef(
        provider_policy_id="TIINGO_EOD_V1",
        provider="TIINGO_EOD_V1",
        provider_version="TIINGO_EOD_V1",
        endpoint_schema_version="TIINGO_OPENFIGI_WIRE_V1",
        resolution_policy_version="OPENFIGI_TIINGO_COMMON_STOCK_RESOLUTION_V1",
        freshness_policy_version="TIINGO_EOD_FINALIZED_SESSION_V1",
        retry_policy_version="PROVIDER_RETRY_POLICY_V1",
        attribution_version="TIINGO_ATTRIBUTION_V1",
        licensing_policy_version="TIINGO_PERSONAL_INTERNAL_USE_V1",
    )


class BatchRetailPortfolioResolver:
    """Application adapter for the resolver's governed 1--100 symbol batch path."""

    __slots__ = ("_resolver",)

    def __init__(self, resolver: OpenFigiTiingoResolver) -> None:
        self._resolver = resolver

    def resolve(self, intent: RetailPortfolioIntent) -> tuple[ProviderResolutionRecord, ...]:
        requests = tuple(
            ResolutionRequest(
                source_intent_id=intent.source_intent_id,
                entered_ticker=row.entered_ticker,
                lookup_ticker=row.lookup_ticker,
                provider_policy=self._resolver.provider_policy,
            )
            for row in intent.holding_rows
        )
        allowance = required_provider_calls(len(requests))
        records = self._resolver.resolve_batch(
            requests,
            openfigi_remaining=allowance.openfigi_calls,
            tiingo_remaining=allowance.tiingo_calls,
        )
        checked = tuple(require_supported_resolution_record(row) for row in records)
        if len(checked) != len(requests) or any(
            record.source_intent_id != intent.source_intent_id
            or record.user_ticker != source.entered_ticker
            or record.lookup_ticker != source.lookup_ticker
            for source, record in zip(intent.holding_rows, checked, strict=True)
        ):
            raise ValueError("LOCAL_MVP_RESOLUTION_MISMATCH")
        return checked


@dataclass(frozen=True, slots=True)
class LocalMvpAcquisition:
    """Fresh user/benchmark source snapshots retained without provider wire bytes."""

    finalized_session: date
    origin_session: date
    one_session_target: date
    backtest_origin_sessions: tuple[date, ...]
    backtest_one_session_targets: tuple[date, ...]
    backtest_ten_session_targets: tuple[date, ...]
    user_resolution_records: tuple[ProviderResolutionRecord, ...]
    benchmark_resolution: ProviderResolutionRecord
    user_current_snapshot: MarketSnapshot
    benchmark_current_snapshot: MarketSnapshot
    user_origin_snapshot: MarketSnapshot
    benchmark_origin_snapshot: MarketSnapshot
    user_one_session_snapshot: MarketSnapshot
    user_ten_session_snapshot: MarketSnapshot
    provider_vintage_id: str
    request: AcquisitionRequest
    cache_entry: SealedSnapshotCacheEntry
    snapshot_payload: bytes
    freshness_state: str


@dataclass(frozen=True, slots=True)
class LocalMvpAcquisitionPlan:
    """Exact fresh request and schedule fixed before any Tiingo price call."""

    finalized_session: date
    origin_session: date
    one_session_target: date
    backtest_origin_sessions: tuple[date, ...]
    backtest_one_session_targets: tuple[date, ...]
    backtest_ten_session_targets: tuple[date, ...]
    benchmark_resolution: ProviderResolutionRecord
    request: AcquisitionRequest


@dataclass(frozen=True, slots=True)
class LocalMvpRiskBuild:
    """Current M5 result and exact market inputs, even when 10D is unavailable."""

    current: SealedPackage
    current_attempt: AttemptRecord
    current_origin: RetailValuationOrigin
    current_returns: RetailReturnPanel
    acquisition: LocalMvpAcquisition


@dataclass(frozen=True, slots=True)
class LocalMvpFullRiskBuild(LocalMvpRiskBuild):
    """Current result with every complete replay-origin source required by M6."""

    backtest_origins: tuple[LocalMvpBacktestOriginBuild, ...]


@dataclass(frozen=True, slots=True)
class LocalMvpForecastCell:
    """One unchanged M4 candidate VaR/ES forecast retained for M6 composition."""

    evaluation_method: EvaluationMethod
    horizon: Horizon
    confidence_level: float
    raw_var: float
    public_var: float
    raw_es: float | None
    public_es: float | None
    predictive_mass_above: float
    predictive_mass_at: float
    predictive_boundary_weight: float | None
    fitted_model_id: str


@dataclass(frozen=True, slots=True)
class LocalMvpBacktestOriginBuild:
    """One no-look-ahead origin plus its separate horizon realization sources."""

    expected_schedule_index: int
    origin_session: date
    one_session_target: date
    ten_session_target: date
    origin_snapshot: MarketSnapshot
    one_session_snapshot: MarketSnapshot
    ten_session_snapshot: MarketSnapshot
    valuation_origin: RetailValuationOrigin
    return_snapshot_id: str
    ordered_risk_factor_ids: tuple[str, ...]
    forecast_cells: tuple[LocalMvpForecastCell, ...]


@dataclass(frozen=True, slots=True)
class _LocalMvpFixtureSpec:
    root_seed: int
    forecast_session: date
    position_count: int
    return_count: int
    portfolio_amount: Decimal


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _snapshot_subset(
    snapshot: MarketSnapshot,
    *,
    security_ids: Iterable[str],
    cutoff_session: date,
) -> MarketSnapshot:
    selected = frozenset(security_ids)
    calendar = USEquitiesCalendar()
    cutoff = calendar.session(cutoff_session).close_at
    prices = tuple(
        row
        for row in snapshot.price_observations
        if row.security_id in selected and row.trading_date <= cutoff_session
    )
    actions = tuple(
        row
        for row in snapshot.corporate_actions
        if row.security_id in selected and row.effective_timestamp <= cutoff
    )
    if {row.security_id for row in prices if row.trading_date == cutoff_session} != selected:
        raise ValueError("LOCAL_MVP_CURRENT_MARK_MISSING")
    return MarketSnapshot(
        market_data_cutoff=cutoff,
        provenance=snapshot.provenance,
        calendar_id=snapshot.calendar_id,
        calendar_version=snapshot.calendar_version,
        selection_policy_version=snapshot.selection_policy_version,
        price_observations=prices,
        corporate_actions=actions,
        source_vintages=snapshot.source_vintages,
    )


def plan_local_mvp_market_data(
    *,
    resolved: ResolvedPortfolioIntent,
    resolver: OpenFigiTiingoResolver,
    observed_at: datetime,
    benchmark_resolution: ProviderResolutionRecord | None = None,
) -> LocalMvpAcquisitionPlan:
    """Fix the exact current request before any authenticated price retrieval."""

    policy = resolver.provider_policy
    finalized = select_provider_finalized_session(
        observed_at,
        TIINGO_EOD_FINALIZED_SESSION_POLICY_ID,
    ).session_date
    calendar = USEquitiesCalendar()
    supported = calendar.sessions_in_range(US_EQUITIES_CALENDAR_SUPPORT_START, finalized)
    if len(supported) < LOCAL_MVP_PRICE_SESSION_COUNT:
        raise ValueError("LOCAL_MVP_HISTORY_RANGE_INSUFFICIENT")
    requested_sessions = supported[-LOCAL_MVP_PRICE_SESSION_COUNT:]
    start_session = requested_sessions[0].session_date
    first_origin_position = LOCAL_MVP_ESTIMATION_RETURN_COUNT
    final_origin_position = len(requested_sessions) - LOCAL_MVP_REALIZATION_HORIZON - 1
    backtest_origins = tuple(
        requested_sessions[position].session_date
        for position in range(first_origin_position, final_origin_position + 1)
    )
    one_targets = tuple(
        requested_sessions[position + 1].session_date
        for position in range(first_origin_position, final_origin_position + 1)
    )
    ten_targets = tuple(
        requested_sessions[position + LOCAL_MVP_REALIZATION_HORIZON].session_date
        for position in range(first_origin_position, final_origin_position + 1)
    )
    if (
        len(backtest_origins) != LOCAL_MVP_COMPLETE_ORIGIN_COUNT
        or len(one_targets) != len(backtest_origins)
        or len(ten_targets) != len(backtest_origins)
    ):
        raise ValueError("LOCAL_MVP_BACKTEST_SCHEDULE_INVALID")
    origin = backtest_origins[-1]
    one_target = one_targets[-1]

    if benchmark_resolution is None:
        benchmark_request = ResolutionRequest(
            source_intent_id=resolved.intent.source_intent_id,
            entered_ticker="SPY",
            lookup_ticker="SPY",
            provider_policy=policy,
        )
        benchmark = resolver.resolve_system_benchmark(benchmark_request)
    else:
        benchmark = benchmark_resolution
        if (
            benchmark.source_intent_id != resolved.intent.source_intent_id
            or benchmark.user_ticker != "SPY"
            or benchmark.lookup_ticker != "SPY"
            or benchmark.provider != policy.provider
            or benchmark.provider_policy_id != policy.provider_policy_id
        ):
            raise ValueError("LOCAL_MVP_BENCHMARK_RESOLUTION_MISMATCH")
    all_resolutions = (*resolved.resolution_records, benchmark)
    request = AcquisitionRequest(
        provider_policy=policy,
        resolution_records=all_resolutions,
        start_date=start_session,
        end_date=finalized,
        finalized_session_date=finalized,
        calendar_id=US_EQUITIES_CALENDAR_ID,
        calendar_version=US_EQUITIES_CALENDAR_VERSION,
    )
    return LocalMvpAcquisitionPlan(
        finalized_session=finalized,
        origin_session=origin,
        one_session_target=one_target,
        backtest_origin_sessions=backtest_origins,
        backtest_one_session_targets=one_targets,
        backtest_ten_session_targets=ten_targets,
        benchmark_resolution=benchmark,
        request=request,
    )


def acquire_local_mvp_market_data(
    *,
    resolved: ResolvedPortfolioIntent,
    resolver: OpenFigiTiingoResolver,
    observed_at: datetime,
    attempt_id_factory: Callable[[], str] = lambda: str(uuid4()),
    plan: LocalMvpAcquisitionPlan | None = None,
) -> LocalMvpAcquisition:
    """Fetch one fresh, complete source grid and derive cutoff-bounded snapshots."""

    acquisition_plan = plan or plan_local_mvp_market_data(
        resolved=resolved,
        resolver=resolver,
        observed_at=observed_at,
    )
    request = acquisition_plan.request
    finalized = acquisition_plan.finalized_session
    origin = acquisition_plan.origin_session
    one_target = acquisition_plan.one_session_target
    benchmark = acquisition_plan.benchmark_resolution
    start_session = request.start_date
    all_resolutions = request.resolution_records
    sealed_responses = tuple(
        SealedTiingoEodResponse(
            resolution,
            resolver.fetch_eod(resolution, start_session, finalized),
        )
        for resolution in all_resolutions
    )
    issued_at = max(
        _utc_now(),
        max(row.evidence.retrieval_instant for row in sealed_responses) + timedelta(microseconds=1),
    )
    acquisition = build_tiingo_market_data_seal(
        request,
        sealed_responses,
        acquisition_attempt_id=attempt_id_factory(),
        forecast_issued_at=issued_at,
    )
    combined = acquisition.market_snapshot
    user_ids = tuple(row.security_id for row in resolved.resolution_records)
    benchmark_ids = (benchmark.security_id,)
    return LocalMvpAcquisition(
        finalized_session=finalized,
        origin_session=origin,
        one_session_target=one_target,
        backtest_origin_sessions=acquisition_plan.backtest_origin_sessions,
        backtest_one_session_targets=acquisition_plan.backtest_one_session_targets,
        backtest_ten_session_targets=acquisition_plan.backtest_ten_session_targets,
        user_resolution_records=resolved.resolution_records,
        benchmark_resolution=benchmark,
        user_current_snapshot=_snapshot_subset(
            combined,
            security_ids=user_ids,
            cutoff_session=finalized,
        ),
        benchmark_current_snapshot=_snapshot_subset(
            combined,
            security_ids=benchmark_ids,
            cutoff_session=finalized,
        ),
        user_origin_snapshot=_snapshot_subset(
            combined,
            security_ids=user_ids,
            cutoff_session=origin,
        ),
        benchmark_origin_snapshot=_snapshot_subset(
            combined,
            security_ids=benchmark_ids,
            cutoff_session=origin,
        ),
        user_one_session_snapshot=_snapshot_subset(
            combined,
            security_ids=user_ids,
            cutoff_session=one_target,
        ),
        user_ten_session_snapshot=_snapshot_subset(
            combined,
            security_ids=user_ids,
            cutoff_session=finalized,
        ),
        provider_vintage_id=acquisition.data_vintage_id,
        request=request,
        cache_entry=acquisition.cache_entry,
        snapshot_payload=acquisition.snapshot_payload,
        freshness_state="FRESH_PROVIDER",
    )


_METHOD_DETAILS: Final[dict[EvaluationMethod, tuple[str, int]]] = {
    EvaluationMethod.ANALYTICAL: ("ANALYTICAL_DELTA_NORMAL_V1", 1),
    EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION: ("NORMAL_MONTE_CARLO_VALIDATION_V1", 1),
    EvaluationMethod.EMPIRICAL_HISTORICAL: ("EMPIRICAL_HISTORICAL_ENUMERATION_V1", 1),
    EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL: (
        "DIRECT_HISTORICAL_10D_ENUMERATION_V1",
        10,
    ),
    EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D: (
        "DETERMINISTIC_FILTERED_HISTORICAL_ENUMERATION_1D_V1",
        1,
    ),
    EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D: (
        "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_ENUMERATION_10D_V1",
        10,
    ),
    EvaluationMethod.ANALYTICAL_DELTA_T: ("ANALYTICAL_DELTA_T_V1", 1),
}


def _descriptors() -> tuple[ModelDescriptor, ...]:
    return (
        DeltaNormalModel(code_source_id=M4_REFERENCE_CODE_SOURCE_ID).descriptor(),
        ModelDescriptor(
            model_family=ModelFamily.HISTORICAL_SIMULATION,
            code_source_id=M4_REFERENCE_CODE_SOURCE_ID,
            model_semantic_version="2.0.0",
        ),
        ModelDescriptor(
            model_family=ModelFamily.FILTERED_HISTORICAL_SIMULATION,
            code_source_id=M4_REFERENCE_CODE_SOURCE_ID,
            model_semantic_version="2.0.0",
            symmetric_fallback_enabled=True,
        ),
        StudentTModel(code_source_id=M4_REFERENCE_CODE_SOURCE_ID).descriptor(),
    )


def _evaluation_methods(family: ModelFamily) -> tuple[EvaluationMethod, ...]:
    return {
        ModelFamily.DELTA_NORMAL: (
            EvaluationMethod.ANALYTICAL,
            EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
        ),
        ModelFamily.HISTORICAL_SIMULATION: (
            EvaluationMethod.EMPIRICAL_HISTORICAL,
            EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
        ),
        ModelFamily.FILTERED_HISTORICAL_SIMULATION: (
            EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
            EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
        ),
        ModelFamily.STUDENT_T: (EvaluationMethod.ANALYTICAL_DELTA_T,),
    }[family]


def _inventories(
    *,
    ten_session_available: bool,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    models: set[tuple[str, str, str, str, str]] = set()
    evaluations: set[tuple[str, str, str, str]] = set()
    for descriptor in _descriptors():
        for method in _evaluation_methods(descriptor.model_family):
            if not ten_session_available and method in {
                EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
                EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
            }:
                continue
            evaluation_algorithm, horizon = _METHOD_DETAILS[method]
            models.add(
                (
                    descriptor.fit_algorithm_id,
                    descriptor.model_configuration_id,
                    descriptor.model_id,
                    descriptor.model_semantic_version,
                    descriptor.registered_model_slug,
                )
            )
            evaluations.add(
                (
                    evaluation_algorithm,
                    method.value,
                    (Horizon.ONE_US_SESSION if horizon == 1 else Horizon.TEN_US_SESSIONS).value,
                    descriptor.model_id,
                )
            )
    return (
        [
            {
                "fit_algorithm_id": row[0],
                "model_configuration_id": row[1],
                "model_id": row[2],
                "model_semantic_version": row[3],
                "registered_model_slug": row[4],
            }
            for row in sorted(models)
        ],
        [
            {
                "evaluation_algorithm_id": row[0],
                "evaluation_method": row[1],
                "horizon": row[2],
                "model_id": row[3],
            }
            for row in sorted(evaluations)
        ],
    )


def _target_sessions(as_of: date) -> list[dict[str, object]]:
    calendar = USEquitiesCalendar()
    current = calendar.session(as_of)
    output: list[dict[str, object]] = []
    for step in range(1, 11):
        current = calendar.next_session(current.session_date)
        if step in {1, 10}:
            output.append(
                {"horizon_sessions": step, "target_session": current.session_date.isoformat()}
            )
    return output


def _calculation_parameters(
    *,
    origin: RetailValuationOrigin,
    history: AlignedReturnHistory,
    benchmark_history: AlignedReturnHistory,
    benchmark_resolution: ProviderResolutionRecord,
    provider_vintage_id: str,
    freshness_state: str,
) -> dict[str, object]:
    models, evaluations = _inventories(
        ten_session_available=(
            len(history.aligned_rows) == 1250 and history.selected_dates_are_consecutive
        )
    )
    amount = float(
        sum(
            (row.allocation_amount for row in origin.portfolio_snapshot.holdings),
            Decimal(0),
        )
    )
    as_of = history.aligned_rows[-1].end_date
    return {
        "as_of_session": as_of.isoformat(),
        "benchmark_market_snapshot_id": benchmark_history.source_market_snapshot_id,
        "benchmark_policy_id": RETAIL_BENCHMARK_POLICY_ID,
        "benchmark_provider_vintage_id": provider_vintage_id,
        "benchmark_resolution_id": benchmark_resolution.provider_resolution_id,
        "benchmark_return_snapshot_id": benchmark_history.return_snapshot_id,
        "benchmark_security_id": benchmark_resolution.security_id,
        "calendar_id": US_EQUITIES_CALENDAR_ID,
        "calendar_version": US_EQUITIES_CALENDAR_VERSION,
        "evaluation_inventory": evaluations,
        "forecast_issue_time": history.forecast_issued_at,
        "freshness_state": freshness_state,
        "historical_mode": history.historical_mode.value,
        "history_origin": history.history_origin.value,
        "market_data_cutoff": history.market_data_cutoff,
        "model_inventory": models,
        "ordered_risk_factor_ids": list(history.ordered_security_ids),
        "portfolio_amount": amount,
        "portfolio_mode": "STATIC_TARGET_WEIGHT_RESEARCH",
        "provider_id": "TIINGO_EOD_V1",
        "provider_policy_id": "TIINGO_EOD_V1",
        "provider_vintage_id": provider_vintage_id,
        "retail_analytics_policy_id": RETAIL_ANALYTICS_POLICY_ID,
        "retail_display_policy_id": RETAIL_DISPLAY_POLICY_ID,
        "return_snapshot_id": history.return_snapshot_id,
        "storage_profile": "FULL_DAILY_RISK",
        "target_sessions": _target_sessions(as_of),
        "target_session_policy_id": RETAIL_TARGET_SESSION_POLICY_ID,
    }


def _absolute_schedule_indices(sessions: tuple[date, ...]) -> tuple[int, ...]:
    calendar = USEquitiesCalendar()
    available = calendar.sessions_in_range(US_EQUITIES_CALENDAR_SUPPORT_START, sessions[-1])
    by_date = {row.session_date: index for index, row in enumerate(available)}
    try:
        return tuple(by_date[row] for row in sessions)
    except KeyError:
        raise ValueError("LOCAL_MVP_RETURN_SCHEDULE_INVALID") from None


def _m4_fixture(
    *,
    intent: RetailPortfolioIntent,
    resolutions: tuple[ProviderResolutionRecord, ...],
    user_snapshot: MarketSnapshot,
    benchmark_snapshot: MarketSnapshot,
    benchmark_resolution: ProviderResolutionRecord,
    provider_vintage_id: str,
    freshness_state: str,
) -> tuple[M4ReferenceFixture, RetailReturnPanel, RetailValuationOrigin]:
    history = build_aligned_return_history(user_snapshot)
    benchmark_history = build_aligned_return_history(benchmark_snapshot)
    returns = RetailReturnPanel(history, benchmark_history)
    origin = build_retail_valuation_origin(intent, resolutions, user_snapshot)
    selected_dates = tuple(row.end_date for row in history.aligned_rows)
    spec = _LocalMvpFixtureSpec(
        root_seed=LOCAL_MVP_ROOT_SEED,
        forecast_session=selected_dates[-1],
        position_count=len(history.ordered_security_ids),
        return_count=len(selected_dates),
        portfolio_amount=intent.portfolio_amount,
    )
    fixture_id = canonical_sha256_id(
        {
            "integration_id": LOCAL_MVP_INTEGRATION_ID,
            "market_snapshot_id": history.source_market_snapshot_id,
            "portfolio_snapshot_id": origin.portfolio_snapshot.portfolio_snapshot_id,
            "return_snapshot_id": history.return_snapshot_id,
            "root_seed": spec.root_seed,
        }
    )
    calculation = CalculationIdentity(
        run_type=RunType.DAILY_RISK,
        as_of_timestamp=history.market_data_cutoff,
        calculation_parameters=_calculation_parameters(
            origin=origin,
            history=history,
            benchmark_history=benchmark_history,
            benchmark_resolution=benchmark_resolution,
            provider_vintage_id=provider_vintage_id,
            freshness_state=freshness_state,
        ),
        code_source_id=M4_REFERENCE_CODE_SOURCE_ID,
        configuration_id=canonical_sha256_id(
            {
                "configuration": LOCAL_MVP_CONFIGURATION_ID,
                "fixture_id": fixture_id,
                "data_quality_policy_id": M4_REFERENCE_DATA_QUALITY_POLICY_ID,
                "estimation_window_policy_id": M4_REFERENCE_ESTIMATION_WINDOW_POLICY_ID,
                "numerical_profile_id": M4_REFERENCE_NUMERICAL_PROFILE_ID,
            }
        ),
        market_snapshot_id=history.source_market_snapshot_id,
        portfolio_snapshot_id=origin.portfolio_snapshot.portfolio_snapshot_id,
    )
    fixture = M4ReferenceFixture(
        spec=cast(Any, spec),
        fixture_id=fixture_id,
        calculation=calculation,
        ordered_risk_factor_ids=history.ordered_security_ids,
        selected_return_dates=selected_dates,
        ordered_source_schedule_indices=_absolute_schedule_indices(selected_dates),
        return_matrix=tuple(row.log_returns for row in history.aligned_rows),
        source_return_id_matrix=tuple(row.return_ids for row in history.aligned_rows),
        return_snapshot_id=history.return_snapshot_id,
        source_market_snapshot_id=history.source_market_snapshot_id,
        source_hashes=(
            canonical_sha256_id(
                {
                    "market_snapshot_id": history.source_market_snapshot_id,
                    "provider_vintage_id": provider_vintage_id,
                }
            ),
        ),
        aligned_return_history=history,
        valuation_origin=origin,
        analytical_exposure=AnalyticalExposureInput.from_retail_origin(origin),
    )
    return fixture, returns, origin


def _terminal_attempt(
    calculation: CalculationIdentity,
    *,
    status: AttemptStatus,
    clock: Callable[[], datetime],
    attempt_id_factory: Callable[[], str],
) -> AttemptRecord:
    created = max(clock(), calculation.as_of_timestamp + timedelta(microseconds=1))
    attempt = AttemptRecord.create(calculation.calculation_id, attempt_id_factory(), created)
    attempt = attempt.transition(AttemptStatus.RUNNING, created + timedelta(microseconds=1))
    return attempt.transition(status, created + timedelta(microseconds=2))


def _ten_session_source_available(fixture: M4ReferenceFixture) -> bool:
    return len(fixture.selected_return_dates) == 1250 and all(
        right == left + 1
        for left, right in zip(
            fixture.ordered_source_schedule_indices,
            fixture.ordered_source_schedule_indices[1:],
            strict=False,
        )
    )


def _analytical_forecast_cells(
    outcome: object,
    *,
    method: EvaluationMethod,
) -> tuple[LocalMvpForecastCell, ...]:
    """Project an accepted analytical result into the common backtest forecast grid."""

    status = getattr(outcome, "status", None)
    output = getattr(outcome, "output", None)
    if (
        status is EvaluationOutcomeStatus.EVALUATION_FAILED
        or type(output) is not AnalyticalRiskOutput
    ):
        raise ValueError("LOCAL_MVP_ANALYTICAL_FORECAST_INVALID")
    payload = output.analytical_payload.canonical_payload()
    raw_measures = payload.get("measures")
    if not isinstance(raw_measures, list) or any(not isinstance(row, dict) for row in raw_measures):
        raise ValueError("LOCAL_MVP_ANALYTICAL_FORECAST_INVALID")
    measures = cast(list[dict[str, object]], raw_measures)
    by_key = {
        (cast(str, row.get("measure_type")), cast(float, row.get("confidence"))): row
        for row in measures
    }
    cells: list[LocalMvpForecastCell] = []
    for confidence in (0.95, 0.975, 0.99):
        var = by_key.get(("VAR", confidence))
        es = by_key.get(("ES", confidence))
        if var is None or (confidence in {0.975, 0.99} and es is None):
            raise ValueError("LOCAL_MVP_ANALYTICAL_FORECAST_INVALID")
        cells.append(
            LocalMvpForecastCell(
                evaluation_method=method,
                horizon=Horizon.ONE_US_SESSION,
                confidence_level=confidence,
                raw_var=cast(float, var["raw_value"]),
                public_var=cast(float, var["public_value"]),
                raw_es=None if es is None else cast(float, es["raw_value"]),
                public_es=None if es is None else cast(float, es["public_value"]),
                predictive_mass_above=1.0 - confidence,
                predictive_mass_at=0.0,
                predictive_boundary_weight=None,
                fitted_model_id=output.fitted_model_id,
            )
        )
    return tuple(cells)


def _scenario_forecast_cells(
    risk: HistoricalV2RiskResult | FhsOneSessionRiskResult,
) -> tuple[LocalMvpForecastCell, ...]:
    """Project unchanged HS/FHS tail objects with their exact discrete boundary mass."""

    es_by_confidence = {row.result.confidence_level: row.result for row in risk.es_measures}
    cells: list[LocalMvpForecastCell] = []
    for measure in risk.var_measures:
        result = measure.result
        confidence = result.confidence_level
        es = es_by_confidence.get(confidence)
        boundary = result.boundary
        mass_above = max(0.0, 1.0 - boundary.cumulative_mass_after)
        mass_at = boundary.group_weight
        if mass_at <= 0.0:
            raise ValueError("LOCAL_MVP_SCENARIO_FORECAST_INVALID")
        boundary_weight = (1.0 - confidence - mass_above) / mass_at
        cells.append(
            LocalMvpForecastCell(
                evaluation_method=risk.evaluation_method,
                horizon=risk.horizon,
                confidence_level=confidence,
                raw_var=result.raw_var,
                public_var=result.public_var,
                raw_es=None if es is None else es.raw_es,
                public_es=None if es is None else es.public_es,
                predictive_mass_above=mass_above,
                predictive_mass_at=mass_at,
                predictive_boundary_weight=min(1.0, max(0.0, boundary_weight)),
                fitted_model_id=risk.fitted_model_id,
            )
        )
    return tuple(cells)


def _build_backtest_origin(
    *,
    expected_schedule_index: int,
    origin_session: date,
    one_session_target: date,
    ten_session_target: date,
    resolved: ResolvedPortfolioIntent,
    acquisition: LocalMvpAcquisition,
) -> LocalMvpBacktestOriginBuild:
    """Fit every accepted M6 candidate from one exact trailing origin window."""

    user_ids = tuple(row.security_id for row in resolved.resolution_records)
    benchmark_ids = (acquisition.benchmark_resolution.security_id,)
    origin_snapshot = _snapshot_subset(
        acquisition.user_current_snapshot,
        security_ids=user_ids,
        cutoff_session=origin_session,
    )
    benchmark_snapshot = _snapshot_subset(
        acquisition.benchmark_current_snapshot,
        security_ids=benchmark_ids,
        cutoff_session=origin_session,
    )
    one_snapshot = _snapshot_subset(
        acquisition.user_current_snapshot,
        security_ids=user_ids,
        cutoff_session=one_session_target,
    )
    ten_snapshot = _snapshot_subset(
        acquisition.user_current_snapshot,
        security_ids=user_ids,
        cutoff_session=ten_session_target,
    )
    fixture, returns, valuation_origin = _m4_fixture(
        intent=resolved.intent,
        resolutions=resolved.resolution_records,
        user_snapshot=origin_snapshot,
        benchmark_snapshot=benchmark_snapshot,
        benchmark_resolution=acquisition.benchmark_resolution,
        provider_vintage_id=acquisition.provider_vintage_id,
        freshness_state=acquisition.freshness_state,
    )
    if not _ten_session_source_available(fixture):
        raise ValueError("LOCAL_MVP_BACKTEST_ORIGIN_HISTORY_INVALID")
    fits = fit_m4_reference_models(fixture, worker_count=LOCAL_MVP_WORKER_COUNT)
    delta = evaluate_m4_reference_delta_normal(fixture, fits.delta_normal)
    historical_one = evaluate_m4_reference_historical_one_session(fixture, fits.historical)
    historical_ten = evaluate_m4_reference_historical_ten_session(fixture, fits.historical)
    fhs_one = evaluate_m4_reference_fhs_one_session(
        fixture,
        fits.filtered_historical.fitted_model,
    )
    fhs_ten = evaluate_m4_reference_fhs_ten_session(
        fixture,
        fits.filtered_historical.fitted_model,
    )
    student = evaluate_m4_reference_student_t(fixture, fits.student_t)
    cells = (
        *_analytical_forecast_cells(delta, method=EvaluationMethod.ANALYTICAL),
        *_scenario_forecast_cells(historical_one.risk),
        *_scenario_forecast_cells(historical_ten.risk),
        *_scenario_forecast_cells(fhs_one.risk),
        *_scenario_forecast_cells(fhs_ten.risk),
        *_analytical_forecast_cells(student, method=EvaluationMethod.ANALYTICAL_DELTA_T),
    )
    return LocalMvpBacktestOriginBuild(
        expected_schedule_index=expected_schedule_index,
        origin_session=origin_session,
        one_session_target=one_session_target,
        ten_session_target=ten_session_target,
        origin_snapshot=origin_snapshot,
        one_session_snapshot=one_snapshot,
        ten_session_snapshot=ten_snapshot,
        valuation_origin=valuation_origin,
        return_snapshot_id=returns.holding_return_snapshot_id,
        ordered_risk_factor_ids=fixture.ordered_risk_factor_ids,
        forecast_cells=tuple(
            sorted(
                cells,
                key=lambda row: (
                    row.horizon.value,
                    row.evaluation_method.value,
                    row.confidence_level,
                ),
            )
        ),
    )


def _build_m4_package(
    fixture: M4ReferenceFixture,
    *,
    clock: Callable[[], datetime],
    attempt_id_factory: Callable[[], str],
) -> tuple[SealedPackage, AttemptRecord]:
    fits = fit_m4_reference_models(fixture, worker_count=LOCAL_MVP_WORKER_COUNT)
    evaluations = evaluate_m4_available_models(
        fixture,
        fits,
        worker_count=LOCAL_MVP_WORKER_COUNT,
    )
    attempt_id = attempt_id_factory()
    artifacts = project_m4_available_artifacts(
        fixture=fixture,
        fits=fits,
        evaluations=evaluations,
        attempt_id=attempt_id,
    )
    warnings = any(
        row.payload()["fit_status"] == AttemptStatus.COMPLETED_WITH_WARNINGS.value
        for row in artifacts.fits
    ) or any(
        row.model_result_payload()["model_result_status"]
        == AttemptStatus.COMPLETED_WITH_WARNINGS.value
        for row in artifacts.evaluations
    )
    partial = not evaluations.ten_session_available
    attempt = _terminal_attempt(
        fixture.calculation,
        status=(
            AttemptStatus.PARTIAL
            if partial
            else AttemptStatus.COMPLETED_WITH_WARNINGS
            if warnings
            else AttemptStatus.COMPLETED
        ),
        clock=clock,
        attempt_id_factory=lambda: attempt_id,
    )
    result_id = canonical_sha256_id(
        {
            "fixture_id": fixture.fixture_id,
            "fitted_model_ids": list(fits.fitted_model_ids),
            "integration_id": LOCAL_MVP_INTEGRATION_ID,
        }
    )
    package = build_advanced_risk_sealed_package(
        calculation=fixture.calculation,
        attempt=attempt,
        result_envelope=FinancialResultEnvelope(
            attempt,
            {"local_mvp_result_id": result_id},
            failure_code=(FailureCode("TEN_SESSION_REQUIRED_PAIR_INCOMPLETE") if partial else None),
        ),
        fits=artifacts.fits,
        evaluations=artifacts.evaluations,
        require_all_models=not partial,
    )
    return package, attempt


def build_local_mvp_current_risk(
    *,
    resolved: ResolvedPortfolioIntent,
    acquisition: LocalMvpAcquisition,
    clock: Callable[[], datetime] = _utc_now,
    attempt_id_factory: Callable[[], str] = lambda: str(uuid4()),
    backtest_progress: Callable[[int, int], None] | None = None,
) -> LocalMvpRiskBuild:
    """Run current M4/M5 and every no-look-ahead M6 candidate origin."""

    current_fixture, current_returns, current_origin = _m4_fixture(
        intent=resolved.intent,
        resolutions=resolved.resolution_records,
        user_snapshot=acquisition.user_current_snapshot,
        benchmark_snapshot=acquisition.benchmark_current_snapshot,
        benchmark_resolution=acquisition.benchmark_resolution,
        provider_vintage_id=acquisition.provider_vintage_id,
        freshness_state=acquisition.freshness_state,
    )
    current_m4, current_attempt = _build_m4_package(
        current_fixture,
        clock=clock,
        attempt_id_factory=attempt_id_factory,
    )
    warnings = {
        str(flag)
        for row in current_fixture.aligned_return_history.aligned_rows
        for flag in row.quality_flags
    }
    ten_session_reason: str | None = None
    if current_m4.attempt_status is AttemptStatus.PARTIAL:
        ten_session_reason = (
            "TEN_SESSION_HISTORY_REQUIRES_1250_ROWS"
            if len(current_fixture.selected_return_dates) < 1250
            else "TEN_SESSION_HISTORY_NOT_CONSECUTIVE"
        )
        if len(current_fixture.selected_return_dates) < 1250:
            warnings.add("SHORT_HISTORY_WARNING")
    capability_states: tuple[tuple[str, str, str | None], ...] = (
        ("RETAIL_ANALYTICS", "AVAILABLE", None),
    )
    if ten_session_reason is not None:
        capability_states += (("TEN_SESSION_RISK", "NOT_AVAILABLE", ten_session_reason),)
    current_extension = calculate_and_seal_retail_results(
        source_m4_package=current_m4,
        portfolio=current_origin.portfolio_snapshot,
        returns=current_returns,
        context_input=RetailResultContextInput(
            benchmark_provider_vintage_id=acquisition.provider_vintage_id,
            benchmark_resolution_id=acquisition.benchmark_resolution.provider_resolution_id,
            capability_states=capability_states,
            exclusion_codes=("NO_FEES", "NO_INTRADAY_MOVES"),
            freshness_state=acquisition.freshness_state,
            limitation_codes=(
                "PROVIDER_CURRENT_RECONSTRUCTION",
                "STATIC_TARGET_WEIGHT_RESEARCH",
            ),
            provider_vintage_id=acquisition.provider_vintage_id,
            warning_codes=tuple(sorted(warnings)),
        ),
    )

    current_build = LocalMvpRiskBuild(
        current=current_extension.package,
        current_attempt=current_attempt,
        current_origin=current_origin,
        current_returns=current_returns,
        acquisition=acquisition,
    )
    if current_m4.attempt_status is AttemptStatus.PARTIAL:
        return current_build

    schedule = tuple(
        zip(
            acquisition.backtest_origin_sessions,
            acquisition.backtest_one_session_targets,
            acquisition.backtest_ten_session_targets,
            strict=True,
        )
    )
    origins: list[LocalMvpBacktestOriginBuild] = []
    for index, (origin_session, one_target, ten_target) in enumerate(schedule):
        origins.append(
            _build_backtest_origin(
                expected_schedule_index=index,
                origin_session=origin_session,
                one_session_target=one_target,
                ten_session_target=ten_target,
                resolved=resolved,
                acquisition=acquisition,
            )
        )
        if backtest_progress is not None:
            backtest_progress(index + 1, len(schedule))
    if len(origins) != LOCAL_MVP_COMPLETE_ORIGIN_COUNT:
        raise ValueError("LOCAL_MVP_BACKTEST_SCHEDULE_INVALID")
    return LocalMvpFullRiskBuild(
        current=current_build.current,
        current_attempt=current_build.current_attempt,
        current_origin=current_build.current_origin,
        current_returns=current_build.current_returns,
        acquisition=current_build.acquisition,
        backtest_origins=tuple(origins),
    )


def build_production_provider_stack(
    custody: TiingoCredentialCustody,
) -> tuple[OpenFigiTiingoResolver, BatchRetailPortfolioResolver]:
    """Create the sole production wire caller and its application resolution adapter."""

    resolver = OpenFigiTiingoResolver(
        provider_policy(),
        ProviderWireClient(),
        custody.require_token,
    )
    return resolver, BatchRetailPortfolioResolver(resolver)


__all__ = [
    "LOCAL_MVP_DEPENDENCY_LOCK_ID",
    "LOCAL_MVP_COMPLETE_ORIGIN_COUNT",
    "LOCAL_MVP_INTEGRATION_ID",
    "BatchRetailPortfolioResolver",
    "LocalMvpAcquisition",
    "LocalMvpAcquisitionPlan",
    "LocalMvpBacktestOriginBuild",
    "LocalMvpForecastCell",
    "LocalMvpFullRiskBuild",
    "LocalMvpRiskBuild",
    "acquire_local_mvp_market_data",
    "build_local_mvp_current_risk",
    "build_production_provider_stack",
    "provider_policy",
    "plan_local_mvp_market_data",
]
