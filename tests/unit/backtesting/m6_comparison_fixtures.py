from __future__ import annotations

from datetime import UTC, date, datetime

from equity_risk_engine.backtesting.contracts import BacktestScoreId, ForecastTimingMode
from equity_risk_engine.backtesting.protocol import (
    BacktestProtocolGraph,
    BacktestProtocolLockSpec,
    PairedComparisonSpec,
    build_backtest_protocol,
)
from equity_risk_engine.domain.market_time import USEquitiesCalendar
from equity_risk_engine.domain.provenance import HistoryOrigin
from equity_risk_engine.domain.vocabulary import HistoricalMode, PortfolioMode
from equity_risk_engine.models.contracts import EvaluationMethod, ModelDescriptor, ModelFamily
from equity_risk_engine.valuation.retail import HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID


def model_descriptors() -> tuple[ModelDescriptor, ...]:
    return tuple(
        ModelDescriptor(
            model_family=family,
            code_source_id="code-source",
            model_semantic_version=version,
        )
        for family, version in (
            (ModelFamily.DELTA_NORMAL, "1.0.0"),
            (ModelFamily.HISTORICAL_SIMULATION, "2.0.0"),
            (ModelFamily.FILTERED_HISTORICAL_SIMULATION, "2.0.0"),
            (ModelFamily.STUDENT_T, "2.0.0"),
        )
    )


def comparison_specs(
    *,
    confidence_level: float = 0.975,
    score_id: BacktestScoreId = BacktestScoreId.QUANTILE,
    include_second_one_session: bool = False,
) -> tuple[PairedComparisonSpec, ...]:
    one_session = [
        PairedComparisonSpec(
            comparison_id="ONE_SESSION_FHS_VS_HS",
            horizon_sessions=1,
            confidence_level=confidence_level,
            score_id=score_id,
            candidate_model_family=ModelFamily.FILTERED_HISTORICAL_SIMULATION,
            candidate_evaluation_method=(EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D),
            challenger_model_family=ModelFamily.HISTORICAL_SIMULATION,
            challenger_evaluation_method=EvaluationMethod.EMPIRICAL_HISTORICAL,
        )
    ]
    if include_second_one_session:
        one_session.append(
            PairedComparisonSpec(
                comparison_id="ONE_SESSION_STUDENT_T_VS_DELTA_NORMAL",
                horizon_sessions=1,
                confidence_level=confidence_level,
                score_id=score_id,
                candidate_model_family=ModelFamily.STUDENT_T,
                candidate_evaluation_method=EvaluationMethod.ANALYTICAL_DELTA_T,
                challenger_model_family=ModelFamily.DELTA_NORMAL,
                challenger_evaluation_method=EvaluationMethod.ANALYTICAL,
            )
        )
    return (
        *one_session,
        PairedComparisonSpec(
            comparison_id="TEN_SESSION_FHS_VS_DIRECT_HS",
            horizon_sessions=10,
            confidence_level=0.975,
            score_id=BacktestScoreId.QUANTILE,
            candidate_model_family=ModelFamily.FILTERED_HISTORICAL_SIMULATION,
            candidate_evaluation_method=(
                EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D
            ),
            challenger_model_family=ModelFamily.HISTORICAL_SIMULATION,
            challenger_evaluation_method=EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
        ),
    )


def comparison_protocol(
    *,
    origin_count: int,
    confidence_level: float = 0.975,
    score_id: BacktestScoreId = BacktestScoreId.QUANTILE,
    include_second_one_session: bool = False,
    semantic_root_seed: int = 41,
) -> BacktestProtocolGraph:
    calendar = USEquitiesCalendar()
    start = date(2025, 1, 2)
    end = start
    for _ in range(origin_count - 1):
        end = calendar.next_session(end).session_date
    lock = BacktestProtocolLockSpec(
        candidate_descriptors=model_descriptors(),
        retail_portfolio_scope_id="sha256-" + "9" * 64,
        currency="USD",
        provider_id="TIINGO",
        provider_policy_id="TIINGO_D111_V1",
        forecast_mode=ForecastTimingMode.HISTORICAL_REPLAY,
        numerical_execution_profile_id="numerical-profile",
        dependency_lock_id="dependency-lock",
        scoring_policy_id="D137_D138_SCORING_V1",
        bootstrap_policy_ids=(
            "STATIONARY_BOOTSTRAP_V1",
            "OVERLAP_AWARE_SEGMENTED_STATIONARY_BOOTSTRAP_10D_V1",
        ),
        multiplicity_policy_id="HOLM_FWER_5_PERCENT_BACKTEST_SCORE_FAMILY_V1",
        regime_policy_id="BROAD_US_EQUITY_BENCHMARK_VOLATILITY_REGIMES_V1",
        realization_policy_ids=(HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID),
        comparison_registry=comparison_specs(
            confidence_level=confidence_level,
            score_id=score_id,
            include_second_one_session=include_second_one_session,
        ),
    )
    return build_backtest_protocol(
        start_date=start,
        end_date=end,
        portfolio_mode=PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH,
        historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        provider_vintage_domain_id="sha256-" + "a" * 64,
        semantic_root_seed=semantic_root_seed,
        lock_spec=lock,
        locked_at=datetime(2024, 1, 1, tzinfo=UTC),
        code_source_id="code-source",
        configuration_id="configuration",
    )


__all__ = ["comparison_protocol", "comparison_specs", "model_descriptors"]
