from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta
from typing import cast

from equity_risk_engine.backtesting.contracts import (
    ONE_SESSION_CONFIDENCE_LEVELS,
    TEN_SESSION_CONFIDENCE_LEVELS,
    BacktestRowState,
    EvaluationDisposition,
    EvaluationStatus,
    ExactSealedPackageReference,
    ForecastIdentity,
    ForecastStatus,
    ForecastTimingMode,
    ObservationIdentity,
    RealizationIdentity,
    RealizationStatus,
)
from equity_risk_engine.backtesting.evaluation import (
    BacktestEvaluationResult,
    BacktestEvaluationSnapshot,
    BacktestTerminalEvidence,
    EvaluationObservation,
    EvaluationResultTable,
    EvaluationSnapshotPredecessor,
    EvidencePresentationInputs,
    ForecastEvaluationSource,
    RealizationEvaluationSource,
    TenSessionEvidenceSlice,
    TenSessionObservationMetrics,
    build_evaluation_observation_table,
    calculate_backtest_evaluation_result,
)
from equity_risk_engine.backtesting.one_session import (
    OneSessionRowInput,
    OneSessionRowMetrics,
    OneSessionSeries,
    SpyRegimeAssignment,
    evaluate_one_session_row,
)
from equity_risk_engine.backtesting.overlap import (
    TenSessionModelScores,
    TenSessionOriginVector,
    partition_ten_session_segments,
)
from equity_risk_engine.backtesting.protocol import (
    BacktestProtocolGraph,
    BacktestProtocolLockSpec,
    build_backtest_protocol,
)
from equity_risk_engine.domain.calculation import RunType
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.market_time import USEquitiesCalendar
from equity_risk_engine.domain.provenance import HistoryOrigin
from equity_risk_engine.domain.vocabulary import (
    AttemptStatus,
    FailureCode,
    FindingCode,
    HistoricalMode,
    PortfolioMode,
    ResultAvailability,
)
from equity_risk_engine.models.contracts import EvaluationMethod, ModelDescriptor, ModelFamily
from equity_risk_engine.valuation.retail import HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID
from tests.unit.backtesting.m6_comparison_fixtures import comparison_specs


def digest(number: int) -> str:
    return f"sha256-{number:064x}"


def lock_spec(
    forecast_mode: ForecastTimingMode = ForecastTimingMode.HISTORICAL_REPLAY,
) -> BacktestProtocolLockSpec:
    descriptors = tuple(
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
    return BacktestProtocolLockSpec(
        candidate_descriptors=descriptors,
        retail_portfolio_scope_id=digest(1),
        currency="USD",
        provider_id="TIINGO",
        provider_policy_id="TIINGO_D111_V1",
        forecast_mode=forecast_mode,
        numerical_execution_profile_id="numerical-profile",
        dependency_lock_id="dependency-lock",
        scoring_policy_id="D137_D138_SCORING_V1",
        bootstrap_policy_ids=(
            "BERNOULLI_PARAMETRIC_BOOTSTRAP_V1",
            "CONDITIONAL_INDEPENDENCE_PERMUTATION_V1",
            "STATIONARY_BOOTSTRAP_V1",
            "OVERLAP_AWARE_SEGMENTED_STATIONARY_BOOTSTRAP_10D_V1",
        ),
        multiplicity_policy_id="HOLM_FWER_5_PERCENT_BACKTEST_SCORE_FAMILY_V1",
        regime_policy_id="BROAD_US_EQUITY_BENCHMARK_VOLATILITY_REGIMES_V1",
        realization_policy_ids=(HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID),
        comparison_registry=comparison_specs(),
    )


def protocol(
    *,
    strict_forward: bool = False,
    injected_lock_spec: BacktestProtocolLockSpec | None = None,
    portfolio_mode: PortfolioMode | None = None,
    historical_mode: HistoricalMode | None = None,
    history_origin: HistoryOrigin | None = None,
    provider_vintage_domain_id: str | None = None,
    origin_count: int = 1,
) -> BacktestProtocolGraph:
    if type(origin_count) is not int or origin_count < 1:
        raise ValueError("origin_count must be positive")
    calendar = USEquitiesCalendar()
    start_target = date(2026, 1, 5)
    end_target = start_target
    for _ in range(origin_count - 1):
        end_target = calendar.next_session(end_target).session_date
    resolved_portfolio_mode = portfolio_mode or (
        PortfolioMode.HISTORICAL_SNAPSHOT_SCHEDULE
        if strict_forward
        else PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH
    )
    resolved_historical_mode = historical_mode or (
        HistoricalMode.STRICT_POINT_IN_TIME
        if strict_forward
        else HistoricalMode.RECONSTRUCTED_RESEARCH
    )
    resolved_history_origin = history_origin or (
        HistoryOrigin.ENGINE_ARCHIVED_VINTAGE
        if strict_forward
        else HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION
    )
    return build_backtest_protocol(
        start_date=start_target,
        end_date=end_target,
        portfolio_mode=resolved_portfolio_mode,
        historical_mode=resolved_historical_mode,
        history_origin=resolved_history_origin,
        provider_vintage_domain_id=provider_vintage_domain_id or digest(2),
        semantic_root_seed=41,
        lock_spec=injected_lock_spec
        or lock_spec(
            ForecastTimingMode.FORWARD_ISSUED
            if strict_forward
            else ForecastTimingMode.HISTORICAL_REPLAY
        ),
        locked_at=datetime(2025, 12, 1, tzinfo=UTC),
        code_source_id="code-source",
        configuration_id="configuration",
    )


def package_reference(
    run_type: RunType,
    *,
    calculation_id: str,
    schema_name: str,
    suffix: int,
    status: AttemptStatus = AttemptStatus.COMPLETED,
    protocol_calculation_id: str | None = None,
    domain_identity_id: str | None = None,
) -> ExactSealedPackageReference:
    return ExactSealedPackageReference(
        run_type=run_type,
        calculation_id=calculation_id,
        attempt_id=f"10000000-0000-4000-8000-{suffix:012d}",
        attempt_status=status,
        calculation_manifest_hash=digest(100 + suffix),
        attempt_manifest_hash=digest(200 + suffix),
        checksum_manifest_hash=digest(300 + suffix),
        seal_hash=digest(400 + suffix),
        package_logical_digest=digest(500 + suffix),
        schema_catalog=((schema_name, "2.0"),),
        protocol_calculation_id=protocol_calculation_id,
        domain_identity_id=domain_identity_id,
    )


def evaluation(
    locked: BacktestProtocolGraph,
    *,
    pending_horizon: int | None = None,
    failed_forecast_horizon: int | None = None,
    daily_risk_status: AttemptStatus = AttemptStatus.COMPLETED,
    evaluated_at: datetime | None = None,
    predecessor: EvaluationSnapshotPredecessor | None = None,
) -> BacktestEvaluationSnapshot:
    forecasts: list[ForecastEvaluationSource] = []
    realizations: list[RealizationEvaluationSource] = []
    observations: list[EvaluationObservation] = []
    forecast_suffix = 10
    realization_suffix = 100
    for origin in locked.origins:
        realization_by_horizon: dict[int, RealizationEvaluationSource] = {}
        for horizon, policy_id in (
            (1, HPL_1D_POLICY_ID),
            (10, TOTAL_RETURN_10D_POLICY_ID),
        ):
            schedule = locked.rows_for_horizon(horizon)[origin.expected_schedule_index].identity
            realization_identity = RealizationIdentity(
                schedule=schedule,
                realization_policy_id=policy_id,
            )
            if pending_horizon == horizon:
                realization_source = RealizationEvaluationSource(
                    identity=realization_identity,
                    status=RealizationStatus.PENDING,
                    failure_code=FailureCode("REALIZATION_PENDING"),
                )
            else:
                realization_source = RealizationEvaluationSource(
                    identity=realization_identity,
                    status=RealizationStatus.AVAILABLE,
                    package_reference=package_reference(
                        realization_identity.run_type,
                        calculation_id=digest(600 + realization_suffix),
                        schema_name="backtest-realization",
                        suffix=realization_suffix,
                        protocol_calculation_id=locked.calculation.calculation_id,
                        domain_identity_id=realization_identity.identity_id,
                    ),
                )
            realization_suffix += 1
            realizations.append(realization_source)
            realization_by_horizon[horizon] = realization_source
        failed_assigned = False
        for candidate in locked.lock_spec.candidate_registry:
            schedule = locked.rows_for_horizon(candidate.horizon_sessions)[
                origin.expected_schedule_index
            ].identity
            forecast_identity = ForecastIdentity(
                schedule=schedule,
                model_id=candidate.model_id,
                evaluation_method=candidate.evaluation_method,
            )
            should_fail = (
                failed_forecast_horizon is not None
                and candidate.horizon_sessions == failed_forecast_horizon
                and not failed_assigned
            )
            if should_fail:
                forecast_source = ForecastEvaluationSource(
                    identity=forecast_identity,
                    status=ForecastStatus.FAILED,
                    failure_code=FailureCode("FORECAST_CHILD_FAILED"),
                )
                failed_assigned = True
            else:
                forecast_source = ForecastEvaluationSource(
                    identity=forecast_identity,
                    status=ForecastStatus.AVAILABLE,
                    package_reference=package_reference(
                        RunType.BACKTEST_FORECAST,
                        calculation_id=digest(700 + forecast_suffix),
                        schema_name="backtest-forecast",
                        suffix=forecast_suffix,
                        protocol_calculation_id=locked.calculation.calculation_id,
                        domain_identity_id=forecast_identity.identity_id,
                    ),
                )
            forecast_suffix += 1
            forecasts.append(forecast_source)
            realization = realization_by_horizon[candidate.horizon_sessions]
            for confidence in (
                ONE_SESSION_CONFIDENCE_LEVELS
                if candidate.horizon_sessions == 1
                else TEN_SESSION_CONFIDENCE_LEVELS
            ):
                reasons = tuple(
                    sorted(
                        {
                            code
                            for code in (
                                forecast_source.failure_code,
                                realization.failure_code,
                            )
                            if code is not None
                        },
                        key=lambda code: code.value,
                    )
                )
                included = not reasons
                observations.append(
                    EvaluationObservation(
                        identity=ObservationIdentity(
                            forecast=forecast_identity,
                            confidence_level=confidence,
                        ),
                        state=BacktestRowState(
                            forecast_status=forecast_source.status,
                            realization_status=realization.status,
                            evaluation_disposition=(
                                EvaluationDisposition.INCLUDED
                                if included
                                else EvaluationDisposition.NOT_EVALUABLE
                            ),
                            reason_codes=reasons,
                        ),
                    )
                )
    forecast_by_key = {row.domain_key: row for row in forecasts}
    realization_by_key = {row.domain_key: row for row in realizations}
    observation_rows: list[dict[str, object]] = []
    for observation in observations:
        identity = observation.identity
        forecast = forecast_by_key[
            (
                identity.forecast.schedule.horizon_sessions,
                identity.forecast.schedule.expected_schedule_index,
                identity.forecast.model_id,
                identity.forecast.evaluation_method.value,
            )
        ]
        realization = realization_by_key[
            (
                identity.forecast.schedule.horizon_sessions,
                identity.forecast.schedule.expected_schedule_index,
            )
        ]
        forecast_reference = forecast.package_reference
        realization_reference = realization.package_reference
        included = observation.state.evaluation_disposition is EvaluationDisposition.INCLUDED
        confidence = identity.confidence_level
        has_es = any(
            cell.confidence_level == confidence and cell.risk_measure.value == "ES"
            for cell in forecast.risk_cell_identities
        )
        raw_var = 10.0
        raw_es = 12.0
        loss = 5.0
        tail_probability = 1.0 - confidence
        quantile_score = (0.0 - tail_probability) * (loss - raw_var)
        fz0_score = raw_var / raw_es + math.log(raw_es) - 1.0
        values: dict[str, object] = {
            "raw_var": raw_var,
            "public_var": raw_var,
            "raw_es": raw_es if has_es else None,
            "public_es": raw_es if has_es else None,
            "scoring_pnl": -loss,
            "realized_loss": loss,
            "predictive_mass_above": tail_probability,
            "predictive_mass_at": 0.0,
            "predictive_boundary_weight": None,
            "boundary_uniform": None,
            "boundary_stream_manifest_id": None,
            "model_exception": False,
            "inclusive_exception": False,
            "public_limit_breach": False,
            "coverage_exception": False,
            "excess_loss": 0.0,
            "loss_to_var_ratio": 0.5,
            "quantile_score": quantile_score,
            "fz0_score": fz0_score if has_es else None,
            "boundary_tail_weight": 0.0 if has_es else None,
            "z2_term": 1.0 if has_es else None,
        }
        if not included:
            values = {field: None for field in values}
        target = locked.rows_for_horizon(identity.forecast.schedule.horizon_sessions)[
            identity.forecast.schedule.expected_schedule_index
        ].target_session
        observation_rows.append(
            {
                "protocol_calculation_id": locked.calculation.calculation_id,
                "horizon_sessions": identity.forecast.schedule.horizon_sessions,
                "expected_schedule_index": identity.forecast.schedule.expected_schedule_index,
                "target_session": target,
                "model_id": identity.forecast.model_id,
                "evaluation_method": identity.forecast.evaluation_method.value,
                "confidence_level": confidence,
                "forecast_status": observation.state.forecast_status.value,
                "realization_status": observation.state.realization_status.value,
                "evaluation_disposition": observation.state.evaluation_disposition.value,
                "reason_codes": tuple(code.value for code in observation.state.reason_codes),
                "forecast_calculation_id": (
                    digest(999) if forecast_reference is None else forecast_reference.calculation_id
                ),
                "forecast_attempt_id": (
                    "10000000-0000-4000-8000-999999999999"
                    if forecast_reference is None
                    else forecast_reference.attempt_id
                ),
                "realization_calculation_id": (
                    None if realization_reference is None else realization_reference.calculation_id
                ),
                "realization_attempt_id": (
                    None if realization_reference is None else realization_reference.attempt_id
                ),
                **values,
            }
        )
    result = _evaluation_result(locked, observation_rows)
    return BacktestEvaluationSnapshot(
        locked,
        protocol_reference=package_reference(
            RunType.BACKTEST_PROTOCOL,
            calculation_id=locked.calculation.calculation_id,
            schema_name="backtest-protocol",
            suffix=1,
        ),
        source_daily_risk_reference=package_reference(
            RunType.DAILY_RISK,
            calculation_id=digest(3),
            schema_name="risk-result",
            suffix=2,
            status=daily_risk_status,
        ),
        forecast_sources=tuple(forecasts),
        realization_sources=tuple(realizations),
        observations=tuple(observations),
        result=result,
        evaluated_at=evaluated_at
        or datetime.combine(locked.origins[-1].ten_session_target, datetime.min.time(), UTC)
        + timedelta(days=1),
        code_source_id="code-source",
        configuration_id="configuration",
        predecessor=predecessor,
    )


def _ten_model_scores(
    by_method: dict[str, dict[str, object]],
    method: EvaluationMethod,
    confidence: float,
) -> TenSessionModelScores:
    row = by_method[method.value]
    components: list[tuple[str, float]] = [("QUANTILE_SCORE", cast(float, row["quantile_score"]))]
    if confidence == 0.975:
        components.extend(
            (
                ("FZ0_SCORE", cast(float, row["fz0_score"])),
                ("Z2_TERM", cast(float, row["z2_term"])),
            )
        )
    return TenSessionModelScores(
        model_id=cast(str, row["model_id"]),
        evaluation_method=method,
        coverage_exception=cast(bool, row["coverage_exception"]),
        score_components=tuple(components),
    )


def _evaluation_result(
    locked: BacktestProtocolGraph,
    observation_rows: list[dict[str, object]],
) -> BacktestEvaluationResult:
    observation_table, series, assignments, ten_rows, vectors = _typed_evaluation_inputs(
        locked,
        observation_rows,
    )
    return calculate_backtest_evaluation_result(
        locked,
        observation_table,
        one_session_series=series,
        regime_assignments=assignments,
        ten_session_rows=ten_rows,
        ten_session_vectors=vectors,
    )


def _typed_evaluation_inputs(
    locked: BacktestProtocolGraph,
    observation_rows: list[dict[str, object]],
) -> tuple[
    EvaluationResultTable,
    tuple[OneSessionSeries, ...],
    tuple[tuple[SpyRegimeAssignment, ...], ...],
    tuple[TenSessionObservationMetrics, ...],
    tuple[TenSessionOriginVector, ...],
]:
    observation_table = build_evaluation_observation_table(observation_rows)
    expected_indices = tuple(range(len(locked.origins)))
    included = [row for row in observation_rows if row["evaluation_disposition"] == "INCLUDED"]
    one_groups: dict[tuple[str, str, float], list[OneSessionRowMetrics]] = {}
    for row in included:
        if row["horizon_sessions"] != 1:
            continue
        candidate = next(
            candidate
            for candidate in locked.lock_spec.candidate_registry
            if candidate.model_id == row["model_id"]
            and candidate.evaluation_method.value == row["evaluation_method"]
        )
        index = cast(int, row["expected_schedule_index"])
        identity = ObservationIdentity(
            forecast=ForecastIdentity(
                schedule=locked.rows_for_horizon(1)[index].identity,
                model_id=candidate.model_id,
                evaluation_method=candidate.evaluation_method,
            ),
            confidence_level=cast(float, row["confidence_level"]),
        )
        metric = evaluate_one_session_row(
            OneSessionRowInput(
                identity=identity,
                target_session=locked.rows_for_horizon(1)[index].target_session,
                scoring_pnl=cast(float, row["scoring_pnl"]),
                raw_var=cast(float, row["raw_var"]),
                public_var=cast(float, row["public_var"]),
                predictive_mass_above=cast(float, row["predictive_mass_above"]),
                predictive_mass_at=cast(float, row["predictive_mass_at"]),
                predictive_boundary_weight=None,
                raw_es=None if row["raw_es"] is None else cast(float, row["raw_es"]),
                public_es=(None if row["public_es"] is None else cast(float, row["public_es"])),
            ),
            root_seed=locked.semantic_root_seed,
        )
        one_groups.setdefault(
            (candidate.model_id, candidate.evaluation_method.value, identity.confidence_level),
            [],
        ).append(metric)
    series = tuple(
        OneSessionSeries(expected_indices, tuple(rows)) for _, rows in sorted(one_groups.items())
    )
    assignments = tuple(
        tuple(
            SpyRegimeAssignment(
                expected_schedule_index=row.expected_schedule_index,
                target_session=row.source.target_session,
                regime_definition_id=locked.lock_spec.regime_policy_id,
                availability=ResultAvailability.NOT_APPLICABLE,
                reason_code=FindingCode("BACKTEST_REGIME_DATA_UNAVAILABLE"),
                regime=None,
                annualized_volatility=None,
                reference_observation_count=0,
                reference_window_start_session=None,
                reference_window_end_session=None,
                reference_window_checksum=None,
            )
            for row in one.rows
        )
        for one in series
    )

    ten_rows = tuple(
        TenSessionObservationMetrics(
            protocol_calculation_id=locked.calculation.calculation_id,
            expected_schedule_index=cast(int, row["expected_schedule_index"]),
            target_session=cast(date, row["target_session"]),
            confidence_level=cast(float, row["confidence_level"]),
            realized_loss=cast(float, row["realized_loss"]),
            scores=_ten_model_scores(
                {cast(str, row["evaluation_method"]): row},
                EvaluationMethod(cast(str, row["evaluation_method"])),
                cast(float, row["confidence_level"]),
            ),
        )
        for row in included
        if row["horizon_sessions"] == 10
    )

    vectors: list[TenSessionOriginVector] = []
    for confidence in TEN_SESSION_CONFIDENCE_LEVELS:
        for index in expected_indices:
            paired = [
                row
                for row in included
                if row["horizon_sessions"] == 10
                and row["expected_schedule_index"] == index
                and row["confidence_level"] == confidence
            ]
            if len(paired) != 2:
                continue
            by_method = {cast(str, row["evaluation_method"]): row for row in paired}

            vectors.append(
                TenSessionOriginVector(
                    protocol_calculation_id=locked.calculation.calculation_id,
                    expected_schedule_index=index,
                    target_session=locked.rows_for_horizon(10)[index].target_session,
                    common_scope_id=canonical_sha256_id(
                        {
                            "confidence_level": confidence,
                            "protocol_calculation_id": locked.calculation.calculation_id,
                        }
                    ),
                    realization_id=canonical_sha256_id(
                        {
                            "expected_schedule_index": index,
                            "horizon_sessions": 10,
                            "protocol_calculation_id": locked.calculation.calculation_id,
                        }
                    ),
                    confidence_level=confidence,
                    realized_loss=cast(float, paired[0]["realized_loss"]),
                    fhs=_ten_model_scores(
                        by_method,
                        EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
                        confidence,
                    ),
                    direct_hs=_ten_model_scores(
                        by_method,
                        EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
                        confidence,
                    ),
                )
            )
    return observation_table, series, assignments, ten_rows, tuple(vectors)


def eligible_ten_session_evaluation_result(
    locked: BacktestProtocolGraph,
) -> BacktestEvaluationResult:
    """Run the production aggregate factory with only one cheap 1D descriptive scope."""

    if len(locked.origins) < 250:
        raise ValueError("eligible 10D fixture requires at least 250 origins")
    one_candidate = next(
        row for row in locked.lock_spec.candidate_registry if row.horizon_sessions == 1
    )
    ten_candidates = tuple(
        row for row in locked.lock_spec.candidate_registry if row.horizon_sessions == 10
    )
    observation_rows: list[dict[str, object]] = []

    def append_row(
        *,
        horizon_sessions: int,
        expected_schedule_index: int,
        model_id: str,
        evaluation_method: str,
        confidence_level: float,
    ) -> None:
        has_es = horizon_sessions == 10 and confidence_level == 0.975
        target = locked.rows_for_horizon(horizon_sessions)[expected_schedule_index].target_session
        tail_probability = 1.0 - confidence_level
        raw_var = 10.0
        raw_es = 12.0
        loss = 5.0
        observation_rows.append(
            {
                "protocol_calculation_id": locked.calculation.calculation_id,
                "horizon_sessions": horizon_sessions,
                "expected_schedule_index": expected_schedule_index,
                "target_session": target,
                "model_id": model_id,
                "evaluation_method": evaluation_method,
                "confidence_level": confidence_level,
                "forecast_status": ForecastStatus.AVAILABLE.value,
                "realization_status": RealizationStatus.AVAILABLE.value,
                "evaluation_disposition": EvaluationDisposition.INCLUDED.value,
                "reason_codes": (),
                "forecast_calculation_id": digest(
                    10_000 + horizon_sessions * 1_000 + expected_schedule_index
                ),
                "forecast_attempt_id": "10000000-0000-4000-8000-000000000001",
                "realization_calculation_id": digest(
                    20_000 + horizon_sessions * 1_000 + expected_schedule_index
                ),
                "realization_attempt_id": "20000000-0000-4000-8000-000000000001",
                "raw_var": raw_var,
                "public_var": raw_var,
                "raw_es": raw_es if has_es else None,
                "public_es": raw_es if has_es else None,
                "scoring_pnl": -loss,
                "realized_loss": loss,
                "predictive_mass_above": tail_probability,
                "predictive_mass_at": 0.0,
                "predictive_boundary_weight": None,
                "boundary_uniform": None,
                "boundary_stream_manifest_id": None,
                "model_exception": False,
                "inclusive_exception": False,
                "public_limit_breach": False,
                "coverage_exception": False,
                "excess_loss": 0.0,
                "loss_to_var_ratio": 0.5,
                "quantile_score": tail_probability * (raw_var - loss),
                "fz0_score": (raw_var / raw_es + math.log(raw_es) - 1.0 if has_es else None),
                "boundary_tail_weight": 0.0 if has_es else None,
                "z2_term": 1.0 if has_es else None,
            }
        )

    append_row(
        horizon_sessions=1,
        expected_schedule_index=0,
        model_id=one_candidate.model_id,
        evaluation_method=one_candidate.evaluation_method.value,
        confidence_level=0.95,
    )
    for confidence_level in TEN_SESSION_CONFIDENCE_LEVELS:
        for expected_schedule_index in range(len(locked.origins)):
            for candidate in ten_candidates:
                append_row(
                    horizon_sessions=10,
                    expected_schedule_index=expected_schedule_index,
                    model_id=candidate.model_id,
                    evaluation_method=candidate.evaluation_method.value,
                    confidence_level=confidence_level,
                )
    return _evaluation_result(locked, observation_rows)


def ten_session_slices(
    snapshot: BacktestEvaluationSnapshot,
) -> tuple[TenSessionEvidenceSlice, TenSessionEvidenceSlice]:
    common = snapshot.common_schedule(10)
    candidates = {
        row.identity.evaluation_method: row.identity.model_id
        for row in snapshot.forecast_sources
        if row.identity.schedule.horizon_sessions == 10
    }
    output: list[TenSessionEvidenceSlice] = []
    for confidence in TEN_SESSION_CONFIDENCE_LEVELS:
        components = (
            (("FZ0_SCORE", 0.1), ("QUANTILE_SCORE", 0.2), ("Z2_TERM", 0.3))
            if confidence == 0.975
            else (("QUANTILE_SCORE", 0.2),)
        )
        vectors = tuple(
            TenSessionOriginVector(
                protocol_calculation_id=snapshot.protocol_calculation_id,
                expected_schedule_index=index,
                target_session=date(2026, 1, 20),
                common_scope_id=digest(6),
                realization_id=digest(7 + index),
                confidence_level=confidence,
                realized_loss=1.0,
                fhs=TenSessionModelScores(
                    model_id=candidates[
                        EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D
                    ],
                    evaluation_method=(
                        EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D
                    ),
                    coverage_exception=False,
                    score_components=components,
                ),
                direct_hs=TenSessionModelScores(
                    model_id=candidates[EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL],
                    evaluation_method=EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
                    coverage_exception=False,
                    score_components=components,
                ),
            )
            for index in common.complete_indices
        )
        output.append(
            TenSessionEvidenceSlice(
                confidence,
                partition_ten_session_segments(common.scheduled_indices, vectors),
            )
        )
    return output[0], output[1]


def terminal_evidence(
    snapshot: BacktestEvaluationSnapshot,
    *,
    material_concern_codes: tuple[FailureCode, ...] = (),
    material_limitation_codes: tuple[FindingCode, ...] = (),
    presentation_inputs: EvidencePresentationInputs | None = None,
) -> BacktestTerminalEvidence:
    attempt_status = (
        AttemptStatus.PARTIAL
        if snapshot.status is EvaluationStatus.PARTIAL
        else AttemptStatus.COMPLETED
    )
    return BacktestTerminalEvidence(
        snapshot,
        evaluation_reference=package_reference(
            RunType.BACKTEST_EVALUATION_SNAPSHOT,
            calculation_id=snapshot.calculation.calculation_id,
            schema_name="backtest-evaluation",
            suffix=200,
            status=attempt_status,
        ),
        ten_session_slices=ten_session_slices(snapshot),
        presentation_inputs=presentation_inputs or EvidencePresentationInputs((), (), (), ()),
        material_concern_codes=material_concern_codes,
        material_limitation_codes=material_limitation_codes,
        created_at=snapshot.evaluated_at + timedelta(seconds=1),
        code_source_id="code-source",
        configuration_id="configuration",
    )
