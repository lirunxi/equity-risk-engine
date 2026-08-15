from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import pytest

import equity_risk_engine.backtesting.protocol as protocol_module
from equity_risk_engine.backtesting.contracts import (
    HISTORICAL_REPLAY_REASON_CODE,
    BacktestScoreId,
    ExactSealedPackageReference,
    ForecastTimingMode,
    ForecastTimingTruth,
)
from equity_risk_engine.backtesting.protocol import (
    BacktestProtocolGraph,
    BacktestProtocolLockSpec,
    ChildExecutionAction,
    FitCacheEntry,
    FitCacheKey,
    ForecastChildPlan,
    ForecastOriginLineage,
    PairedComparisonSpec,
    PlannedForecastFit,
    bind_every_session_fit_request,
    build_backtest_protocol,
    build_forecast_child_plans,
    plan_forecast_child_execution,
    select_exact_fit_cache_entry,
)
from equity_risk_engine.domain.calculation import RunType
from equity_risk_engine.domain.canonical import canonical_json, canonical_sha256_id
from equity_risk_engine.domain.provenance import HistoryOrigin
from equity_risk_engine.domain.vocabulary import (
    AttemptStatus,
    HistoricalMode,
    PortfolioMode,
)
from equity_risk_engine.models.contracts import (
    EvaluationMethod,
    ModelDescriptor,
    ModelFamily,
    ModelFitRequest,
)
from equity_risk_engine.valuation.retail import HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID
from tests.unit.backtesting.m6_comparison_fixtures import comparison_specs


def _digest(character: str) -> str:
    return "sha256-" + character * 64


def _descriptors() -> tuple[ModelDescriptor, ...]:
    return (
        ModelDescriptor(
            model_family=ModelFamily.DELTA_NORMAL,
            code_source_id="code-source",
            model_semantic_version="1.0.0",
        ),
        ModelDescriptor(
            model_family=ModelFamily.HISTORICAL_SIMULATION,
            code_source_id="code-source",
            model_semantic_version="2.0.0",
        ),
        ModelDescriptor(
            model_family=ModelFamily.FILTERED_HISTORICAL_SIMULATION,
            code_source_id="code-source",
            model_semantic_version="2.0.0",
        ),
        ModelDescriptor(
            model_family=ModelFamily.STUDENT_T,
            code_source_id="code-source",
            model_semantic_version="2.0.0",
        ),
    )


def _lock_spec(
    forecast_mode: ForecastTimingMode = ForecastTimingMode.HISTORICAL_REPLAY,
    *,
    comparison_registry: object = None,
) -> BacktestProtocolLockSpec:
    return BacktestProtocolLockSpec(
        candidate_descriptors=_descriptors(),
        retail_portfolio_scope_id=_digest("9"),
        currency="USD",
        provider_id="TIINGO",
        provider_policy_id="TIINGO_D111_V1",
        forecast_mode=forecast_mode,
        numerical_execution_profile_id="numerical-profile",
        dependency_lock_id="dependency-lock",
        scoring_policy_id="D137_D138_SCORING_V1",
        bootstrap_policy_ids=(
            "BERNOULLI_PARAMETRIC_BOOTSTRAP_V1",
            "STATIONARY_BOOTSTRAP_V1",
            "OVERLAP_AWARE_SEGMENTED_STATIONARY_BOOTSTRAP_10D_V1",
        ),
        multiplicity_policy_id="HOLM_FWER_5_PERCENT_BACKTEST_SCORE_FAMILY_V1",
        regime_policy_id="BROAD_US_EQUITY_BENCHMARK_VOLATILITY_REGIMES_V1",
        realization_policy_ids=(HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID),
        comparison_registry=(
            comparison_specs() if comparison_registry is None else comparison_registry
        ),
    )


def _replay_protocol(
    start: date = date(2026, 7, 2),
    end: date = date(2026, 7, 7),
) -> BacktestProtocolGraph:
    return build_backtest_protocol(
        start_date=start,
        end_date=end,
        portfolio_mode=PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH,
        historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        provider_vintage_domain_id=_digest("a"),
        semantic_root_seed=41,
        lock_spec=_lock_spec(),
        locked_at=datetime(2026, 1, 1, tzinfo=UTC),
        code_source_id="code-source",
        configuration_id="configuration",
    )


def _lineages(protocol: BacktestProtocolGraph) -> tuple[ForecastOriginLineage, ...]:
    rows = []
    for origin in protocol.origins:
        timing = ForecastTimingTruth(
            mode=ForecastTimingMode.HISTORICAL_REPLAY,
            forecast_information_cutoff_at=origin.forecast_information_cutoff_at,
            reason_code=HISTORICAL_REPLAY_REASON_CODE,
        )
        rows.append(
            ForecastOriginLineage(
                protocol=protocol,
                expected_schedule_index=origin.expected_schedule_index,
                timing=timing,
                market_snapshot_id=_digest("b"),
                portfolio_snapshot_id=_digest("c"),
                return_snapshot_id=_digest("d"),
                provider_vintage_domain_id=_digest("a"),
                provider_vintage_available_at=origin.forecast_information_cutoff_at
                + timedelta(days=30),
                latest_observation_session=origin.forecast_origin_session,
                ordered_risk_factor_ids=("security-a", "security-b"),
            )
        )
    return tuple(rows)


def test_inclusive_schedule_omits_holiday_and_preserves_same_origin_indices() -> None:
    protocol = _replay_protocol()
    # July 3, 2026 is the observed Independence Day closure; weekend dates are absent.
    assert tuple(row.one_session_target for row in protocol.origins) == (
        date(2026, 7, 2),
        date(2026, 7, 6),
        date(2026, 7, 7),
    )
    assert tuple(row.expected_schedule_index for row in protocol.origins) == (0, 1, 2)
    one = protocol.rows_for_horizon(1)
    ten = protocol.rows_for_horizon(10)
    assert tuple(row.identity.expected_schedule_index for row in one) == (0, 1, 2)
    assert tuple(row.identity.expected_schedule_index for row in ten) == (0, 1, 2)
    assert tuple(row.origin.forecast_origin_session for row in one) == tuple(
        row.origin.forecast_origin_session for row in ten
    )
    assert all(row.target_session != one[index].target_session for index, row in enumerate(ten))
    assert [row.identity.horizon_sessions for row in protocol.schedule_rows] == [1, 10] * 3


def test_comparison_registry_is_exact_descriptor_bound_and_canonically_ordered() -> None:
    lock = _lock_spec(
        comparison_registry=tuple(reversed(comparison_specs(include_second_one_session=True)))
    )
    assert tuple(row.comparison_id for row in lock.comparison_registry) == (
        "ONE_SESSION_FHS_VS_HS",
        "ONE_SESSION_STUDENT_T_VS_DELTA_NORMAL",
        "TEN_SESSION_FHS_VS_DIRECT_HS",
    )
    first = lock.comparison_registry[0]
    assert first.score_id is BacktestScoreId.QUANTILE
    assert first.candidate_identity.model_semantic_version == "2.0.0"
    assert first.candidate_identity.model_configuration_id.startswith("config-sha256-")
    assert first.comparison_identity_id.startswith("sha256-")
    payload = lock.canonical_payload()
    assert "planned_comparison_ids" not in payload
    assert payload["comparison_registry"] == [
        row.canonical_payload() for row in lock.comparison_registry
    ]

    duplicate = PairedComparisonSpec(
        comparison_id="ONE_SESSION_FHS_VS_HS",
        horizon_sessions=1,
        confidence_level=0.975,
        score_id=BacktestScoreId.QUANTILE,
        candidate_model_family=ModelFamily.STUDENT_T,
        candidate_evaluation_method=EvaluationMethod.ANALYTICAL_DELTA_T,
        challenger_model_family=ModelFamily.DELTA_NORMAL,
        challenger_evaluation_method=EvaluationMethod.ANALYTICAL,
    )
    with pytest.raises(ValueError, match="BACKTEST_COMPARISON_REGISTRY_INVALID"):
        _lock_spec(comparison_registry=(*comparison_specs(), duplicate))


def test_early_close_is_the_exact_next_origin_cutoff_and_protocol_is_deterministic() -> None:
    first = _replay_protocol(date(2026, 11, 27), date(2026, 11, 30))
    second = _replay_protocol(date(2026, 11, 27), date(2026, 11, 30))
    assert first.calculation.calculation_id == second.calculation.calculation_id
    assert first.origins[1].forecast_origin_session == date(2026, 11, 27)
    assert first.origins[1].forecast_information_cutoff_at.hour == 18


def test_public_bounds_are_canonical_inclusive_one_session_targets() -> None:
    protocol = _replay_protocol(date(2026, 7, 4), date(2026, 7, 15))
    one_session_targets = tuple(row.target_session for row in protocol.rows_for_horizon(1))
    ten_session_targets = tuple(row.target_session for row in protocol.rows_for_horizon(10))
    assert protocol.start_target_date == one_session_targets[0]
    assert protocol.end_target_date == one_session_targets[-1]
    assert protocol.end_target_date < ten_session_targets[-1]
    parameters = json.loads(protocol.calculation.calculation_parameters_json)
    assert parameters["start_target_date"] == one_session_targets[0].isoformat()
    assert parameters["end_target_date"] == one_session_targets[-1].isoformat()


def test_calendar_bounds_fail_closed_without_target_compression() -> None:
    with pytest.raises(ValueError, match="BACKTEST_SCHEDULE_EMPTY"):
        _replay_protocol(date(1970, 1, 2), date(1970, 1, 2))
    with pytest.raises(ValueError, match="BACKTEST_SCHEDULE_TARGET_OUT_OF_RANGE"):
        _replay_protocol(date(2100, 12, 20), date(2100, 12, 31))


def test_history_modes_and_vintage_cutoffs_are_explicit() -> None:
    with pytest.raises(ValueError, match="BACKTEST_HISTORY_CONTRACT_INVALID"):
        build_backtest_protocol(
            start_date=date(2026, 1, 5),
            end_date=date(2026, 1, 5),
            portfolio_mode=PortfolioMode.HISTORICAL_SNAPSHOT_SCHEDULE,
            historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
            history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
            provider_vintage_domain_id=_digest("a"),
            semantic_root_seed=1,
            lock_spec=_lock_spec(),
            locked_at=datetime(2025, 1, 1, tzinfo=UTC),
            code_source_id="code-source",
            configuration_id="configuration",
        )
    strict = build_backtest_protocol(
        start_date=date(2026, 1, 5),
        end_date=date(2026, 1, 5),
        portfolio_mode=PortfolioMode.HISTORICAL_SNAPSHOT_SCHEDULE,
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        history_origin=HistoryOrigin.ENGINE_ARCHIVED_VINTAGE,
        provider_vintage_domain_id=_digest("a"),
        semantic_root_seed=1,
        lock_spec=_lock_spec(ForecastTimingMode.FORWARD_ISSUED),
        locked_at=datetime(2025, 1, 1, tzinfo=UTC),
        code_source_id="code-source",
        configuration_id="configuration",
    )
    origin = strict.origins[0]
    timing = ForecastTimingTruth(
        mode=ForecastTimingMode.FORWARD_ISSUED,
        forecast_information_cutoff_at=origin.forecast_information_cutoff_at,
        forecast_issued_at=origin.forecast_information_cutoff_at + timedelta(hours=1),
    )
    with pytest.raises(ValueError, match="BACKTEST_FORECAST_LOOKAHEAD_DETECTED"):
        ForecastOriginLineage(
            protocol=strict,
            expected_schedule_index=0,
            timing=timing,
            market_snapshot_id=_digest("b"),
            portfolio_snapshot_id=_digest("c"),
            return_snapshot_id=_digest("d"),
            provider_vintage_domain_id=_digest("a"),
            provider_vintage_available_at=origin.forecast_information_cutoff_at
            + timedelta(seconds=1),
            latest_observation_session=origin.forecast_origin_session,
            ordered_risk_factor_ids=("security-a",),
        )
    replay = _replay_protocol(date(2026, 1, 5), date(2026, 1, 5))
    assert _lineages(replay)[0].provider_vintage_available_at > (
        replay.origins[0].forecast_information_cutoff_at
    )


def test_forward_deadline_and_future_observation_fail_closed() -> None:
    protocol = _replay_protocol(date(2026, 1, 5), date(2026, 1, 5))
    origin = protocol.origins[0]
    late = ForecastTimingTruth(
        mode=ForecastTimingMode.FORWARD_ISSUED,
        forecast_information_cutoff_at=origin.forecast_information_cutoff_at,
        forecast_issued_at=origin.first_target_open_at,
    )
    with pytest.raises(ValueError, match="BACKTEST_FORECAST_DEADLINE_MISSED"):
        ForecastOriginLineage(
            protocol=protocol,
            expected_schedule_index=0,
            timing=late,
            market_snapshot_id=_digest("b"),
            portfolio_snapshot_id=_digest("c"),
            return_snapshot_id=_digest("d"),
            provider_vintage_domain_id=_digest("a"),
            provider_vintage_available_at=origin.forecast_information_cutoff_at,
            latest_observation_session=origin.forecast_origin_session,
            ordered_risk_factor_ids=("security-a",),
        )
    replay = ForecastTimingTruth(
        mode=ForecastTimingMode.HISTORICAL_REPLAY,
        forecast_information_cutoff_at=origin.forecast_information_cutoff_at,
        reason_code=HISTORICAL_REPLAY_REASON_CODE,
    )
    with pytest.raises(ValueError, match="BACKTEST_FORECAST_LOOKAHEAD_DETECTED"):
        ForecastOriginLineage(
            protocol=protocol,
            expected_schedule_index=0,
            timing=replay,
            market_snapshot_id=_digest("b"),
            portfolio_snapshot_id=_digest("c"),
            return_snapshot_id=_digest("d"),
            provider_vintage_domain_id=_digest("a"),
            provider_vintage_available_at=origin.forecast_information_cutoff_at,
            latest_observation_session=origin.one_session_target,
            ordered_risk_factor_ids=("security-a",),
        )


def test_exact_six_candidate_children_exist_for_every_origin() -> None:
    protocol = _replay_protocol()
    plans = build_forecast_child_plans(
        protocol,
        _descriptors(),
        _lineages(protocol),
        numerical_execution_profile_id="numerical-profile",
    )
    assert len(plans) == 6 * len(protocol.origins)
    for index in range(len(protocol.origins)):
        origin_plans = [
            row for row in plans if row.schedule.identity.expected_schedule_index == index
        ]
        assert len(origin_plans) == 6
        assert len({row.calculation.calculation_id for row in origin_plans}) == 6
        assert len({row.identity.identity_id for row in origin_plans}) == 6
    assert all(row.calculation.market_snapshot_id == _digest("b") for row in plans)


def _first_delta_fit(
    protocol: BacktestProtocolGraph,
    plans: tuple[ForecastChildPlan, ...],
) -> tuple[ForecastChildPlan, PlannedForecastFit]:
    child = next(
        row
        for row in plans
        if row.descriptor.model_family is ModelFamily.DELTA_NORMAL
        and row.schedule.identity.horizon_sessions == 1
    )
    origin = child.schedule.origin
    request = ModelFitRequest(
        child_calculation_id=child.calculation.calculation_id,
        code_source_id=child.descriptor.code_source_id,
        numerical_execution_profile_id="numerical-profile",
        forecast_as_of=origin.forecast_information_cutoff_at,
        forecast_session=origin.forecast_origin_session,
        return_snapshot_id=child.lineage.return_snapshot_id,
        source_market_snapshot_id=child.lineage.market_snapshot_id,
        selected_return_dates=(origin.forecast_origin_session,),
        ordered_risk_factor_ids=("security-a", "security-b"),
        return_matrix=((0.01, -0.02),),
        historical_mode=protocol.historical_mode,
        source_hashes=(_digest("e"),),
        estimation_window_policy_id="estimation-policy",
        data_quality_policy_id="quality-policy",
        model_configuration_id=child.descriptor.model_configuration_id,
    )
    return child, bind_every_session_fit_request(
        child,
        request,
        dependency_lock_id="dependency-lock",
    )


def _child_reference(
    child: ForecastChildPlan,
    status: AttemptStatus,
    *,
    suffix: int,
    calculation_id: str | None = None,
) -> ExactSealedPackageReference:
    return ExactSealedPackageReference(
        run_type=RunType.BACKTEST_FORECAST,
        calculation_id=calculation_id or child.calculation.calculation_id,
        attempt_id=f"10000000-0000-4000-8000-{suffix:012d}",
        attempt_status=status,
        calculation_manifest_hash=_digest("1"),
        attempt_manifest_hash=_digest("2"),
        checksum_manifest_hash=_digest("3"),
        seal_hash=_digest("4"),
        package_logical_digest=_digest("5"),
        schema_catalog=(("backtest-forecast", "2.0"),),
        protocol_calculation_id=child.identity.schedule.protocol_calculation_id,
        domain_identity_id=child.identity.identity_id,
    )


def test_fit_cache_is_exact_sealed_and_never_latest_or_stale() -> None:
    protocol = _replay_protocol(date(2026, 1, 5), date(2026, 1, 5))
    plans = build_forecast_child_plans(
        protocol,
        _descriptors(),
        _lineages(protocol),
        numerical_execution_profile_id="numerical-profile",
    )
    child, planned = _first_delta_fit(protocol, plans)
    fitted_model_id = "fitted-model-sha256-" + "f" * 64
    entry = FitCacheEntry(
        cache_key_id=planned.cache_key.cache_key_id,
        fitted_model_id=fitted_model_id,
        producing_reference=_child_reference(
            child,
            AttemptStatus.COMPLETED,
            suffix=1,
        ),
    )
    assert select_exact_fit_cache_entry(planned.cache_key, entry) is entry
    assert select_exact_fit_cache_entry(planned.cache_key) is None
    with pytest.raises(ValueError, match="BACKTEST_FIT_CACHE_KEY_INVALID"):
        FitCacheKey(
            canonical_input_json=planned.cache_key.canonical_input_json,
            cache_key_id=_digest("0"),
        )
    stale_payload = json.loads(planned.cache_key.canonical_input_json)
    stale_payload["dependency_lock_id"] = "different-lock"
    stale_key = FitCacheKey(
        canonical_input_json=canonical_json(stale_payload),
        cache_key_id=canonical_sha256_id(stale_payload),
    )
    with pytest.raises(ValueError, match="BACKTEST_FIT_CACHE_IDENTITY_MISMATCH"):
        select_exact_fit_cache_entry(stale_key, entry)


def test_fit_child_rejects_dependency_lock_mismatch_before_request_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    protocol = _replay_protocol(date(2026, 1, 5), date(2026, 1, 5))
    plans = build_forecast_child_plans(
        protocol,
        _descriptors(),
        _lineages(protocol),
        numerical_execution_profile_id="numerical-profile",
    )
    child, planned = _first_delta_fit(protocol, plans)
    assert child.dependency_lock_id == protocol.lock_spec.dependency_lock_id
    parameters = json.loads(child.calculation.calculation_parameters_json)
    assert parameters["dependency_lock_id"] == "dependency-lock"

    def fail_if_reached(*_args: object) -> None:
        raise AssertionError("fit validation was reached")

    monkeypatch.setattr(protocol_module, "validate_fit_request", fail_if_reached)
    with pytest.raises(ValueError, match="BACKTEST_FIT_DEPENDENCY_LOCK_MISMATCH"):
        bind_every_session_fit_request(
            child,
            planned.request,
            dependency_lock_id="different-lock",
        )


def test_validated_reference_resume_retry_and_identity_behavior_are_immutable() -> None:
    protocol = _replay_protocol(date(2026, 1, 5), date(2026, 1, 5))
    child = build_forecast_child_plans(
        protocol,
        _descriptors(),
        _lineages(protocol),
        numerical_execution_profile_id="numerical-profile",
    )[0]
    completed_reference = _child_reference(child, AttemptStatus.COMPLETED, suffix=1)
    reuse = plan_forecast_child_execution(
        child,
        completed_reference,
        new_attempt_id="10000000-0000-4000-8000-000000000002",
        created_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    assert reuse.action is ChildExecutionAction.REUSE_SEALED
    assert reuse.reused_attempt_id == completed_reference.attempt_id
    assert completed_reference.package_logical_digest.startswith("sha256-")

    failed_reference = _child_reference(child, AttemptStatus.FAILED, suffix=2)
    retry = plan_forecast_child_execution(
        child,
        failed_reference,
        new_attempt_id="10000000-0000-4000-8000-000000000003",
        created_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    assert retry.action is ChildExecutionAction.RETRY
    assert (
        retry.attempt is not None
        and retry.attempt.calculation_id == child.calculation.calculation_id
    )
    assert retry.reused_attempt_id == failed_reference.attempt_id

    mismatched = _child_reference(
        child,
        AttemptStatus.COMPLETED,
        suffix=4,
        calculation_id=_digest("0"),
    )
    with pytest.raises(ValueError, match="BACKTEST_CHILD_IDENTITY_MISMATCH"):
        plan_forecast_child_execution(
            child,
            mismatched,
            new_attempt_id="10000000-0000-4000-8000-000000000004",
            created_at=datetime(2026, 1, 2, tzinfo=UTC),
        )


def test_missing_existing_child_starts_without_consulting_other_attempts() -> None:
    protocol = _replay_protocol(date(2026, 1, 5), date(2026, 1, 5))
    child = build_forecast_child_plans(
        protocol,
        _descriptors(),
        _lineages(protocol),
        numerical_execution_profile_id="numerical-profile",
    )[0]
    decision = plan_forecast_child_execution(
        child,
        None,
        new_attempt_id="10000000-0000-4000-8000-000000000005",
        created_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    assert decision.action is ChildExecutionAction.START
    assert decision.attempt is not None
    assert decision.attempt.status is AttemptStatus.CREATED
