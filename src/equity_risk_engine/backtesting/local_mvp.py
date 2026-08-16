"""D156 one-origin diagnostic backtest composed from existing M6 contracts."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from typing import Any, Final, cast
from uuid import uuid4

from equity_risk_engine.application.local_mvp_analysis import (
    LOCAL_MVP_DEPENDENCY_LOCK_ID,
    LocalMvpFullRiskBuild,
)
from equity_risk_engine.backtesting.contracts import (
    HISTORICAL_REPLAY_REASON_CODE,
    ONE_SESSION_CONFIDENCE_LEVELS,
    TEN_SESSION_CONFIDENCE_LEVELS,
    BacktestRowState,
    BacktestScoreId,
    EvaluationDisposition,
    ForecastIdentity,
    ForecastStatus,
    ForecastTimingMode,
    ForecastTimingTruth,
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
    EvaluationResultTableName,
    EvidencePresentationInputs,
    ForecastEvaluationSource,
    RealizationEvaluationSource,
    TenSessionEvidenceSlice,
    TenSessionObservationMetrics,
    build_evaluation_observation_table,
    calculate_backtest_evaluation_result,
)
from equity_risk_engine.backtesting.one_session import (
    ExpectedTargetSession,
    OneSessionRowInput,
    OneSessionRowMetrics,
    OneSessionSeries,
    PairedScorePlan,
    SpyRegimeAssignment,
    build_rolling_views,
    compare_paired_scores,
    evaluate_one_session_row,
    summarize_one_session,
    summarize_regimes,
)
from equity_risk_engine.backtesting.overlap import (
    TenSessionModelScores,
    TenSessionOriginVector,
    partition_ten_session_segments,
)
from equity_risk_engine.backtesting.protocol import (
    BacktestProtocolGraph,
    BacktestProtocolLockSpec,
    ForecastOriginLineage,
    PairedComparisonSpec,
    build_backtest_protocol,
    build_forecast_child_plans,
)
from equity_risk_engine.backtesting.random_draws import draw_boundary_uniform
from equity_risk_engine.backtesting.realizations import calculate_retail_realization_child
from equity_risk_engine.backtesting.streams import (
    BacktestSemanticStreamKey,
    BacktestStreamPurpose,
)
from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.canonical import canonical_sha256_id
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
from equity_risk_engine.persistence.advanced_risk_artifacts import (
    validate_advanced_risk_artifact_package,
)
from equity_risk_engine.persistence.backtest_artifacts import (
    BacktestTable,
    backtest_table_logical_digest,
    build_backtest_evaluation_sealed_package,
    build_backtest_evidence_sealed_package,
    build_backtest_forecast_sealed_package,
    build_backtest_protocol_sealed_package,
    build_backtest_realization_sealed_package,
    build_backtest_table,
    exact_sealed_package_reference,
    validate_backtest_package,
    validated_backtest_package_reference,
)
from equity_risk_engine.persistence.contracts import (
    SEAL_PATH,
    SealedPackage,
    read_sealed_artifact,
)
from equity_risk_engine.persistence.retail_results import (
    extract_retail_m4_source_evidence,
    validate_retail_result_package,
)
from equity_risk_engine.testing.m4_all_model_reference import (
    M4_REFERENCE_CODE_SOURCE_ID,
    M4_REFERENCE_NUMERICAL_PROFILE_ID,
)
from equity_risk_engine.valuation.retail import HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID

LOCAL_MVP_BACKTEST_CODE_SOURCE_ID: Final = "local-mvp-backtest-composition-v1"
LOCAL_MVP_BACKTEST_CONFIGURATION_ID: Final = "local-mvp-one-origin-replay-v1"
LOCAL_MVP_BACKTEST_ROOT_SEED: Final = 0x4C4F43414C4254


@dataclass(frozen=True, slots=True)
class LocalMvpBacktestBuild:
    """Joined result source and every exact package dependency needed to read it."""

    evidence: SealedPackage
    protocol: SealedPackage
    forecasts: tuple[SealedPackage, ...]
    realizations: tuple[SealedPackage, ...]
    evaluation: SealedPackage
    evidence_attempt: AttemptRecord
    packages: tuple[SealedPackage, ...]


@dataclass(frozen=True, slots=True)
class _RiskCell:
    method: str
    horizon: str
    confidence: float
    raw_var: float
    public_var: float
    raw_es: float | None
    public_es: float | None
    predictive_mass_above: float
    predictive_mass_at: float
    predictive_boundary_weight: float | None
    fitted_model_id: str


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _terminal_attempt(
    calculation: CalculationIdentity,
    *,
    status: AttemptStatus = AttemptStatus.COMPLETED,
    clock: Callable[[], datetime],
    attempt_id_factory: Callable[[], str],
) -> AttemptRecord:
    created = max(clock(), calculation.as_of_timestamp + timedelta(microseconds=1))
    attempt = AttemptRecord.create(calculation.calculation_id, attempt_id_factory(), created)
    attempt = attempt.transition(AttemptStatus.RUNNING, created + timedelta(microseconds=1))
    return attempt.transition(status, created + timedelta(microseconds=2))


def _table(schema_name: str, rows: Sequence[Mapping[str, object]]) -> BacktestTable:
    from equity_risk_engine.backtesting.schemas import BACKTEST_TABLE_CONTRACTS

    primary_key = BACKTEST_TABLE_CONTRACTS[schema_name].primary_key
    ordered = tuple(sorted(rows, key=lambda row: tuple(row[field] for field in primary_key)))
    return build_backtest_table(schema_name, ordered)


def _seal_digest(package: SealedPackage) -> str:
    return f"sha256-{sha256(read_sealed_artifact(package, SEAL_PATH)).hexdigest()}"


def _comparison_specs() -> tuple[PairedComparisonSpec, ...]:
    return (
        PairedComparisonSpec(
            comparison_id="ONE_SESSION_FHS_VS_HS",
            horizon_sessions=1,
            confidence_level=0.975,
            score_id=BacktestScoreId.QUANTILE,
            candidate_model_family=ModelFamily.FILTERED_HISTORICAL_SIMULATION,
            candidate_evaluation_method=EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
            challenger_model_family=ModelFamily.HISTORICAL_SIMULATION,
            challenger_evaluation_method=EvaluationMethod.EMPIRICAL_HISTORICAL,
        ),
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


def _descriptors() -> tuple[ModelDescriptor, ...]:
    return tuple(
        ModelDescriptor(
            model_family=family,
            code_source_id=M4_REFERENCE_CODE_SOURCE_ID,
            model_semantic_version=version,
            **(
                {"symmetric_fallback_enabled": True}
                if family is ModelFamily.FILTERED_HISTORICAL_SIMULATION
                else {}
            ),
        )
        for family, version in (
            (ModelFamily.DELTA_NORMAL, "1.0.0"),
            (ModelFamily.HISTORICAL_SIMULATION, "2.0.0"),
            (ModelFamily.FILTERED_HISTORICAL_SIMULATION, "2.0.0"),
            (ModelFamily.STUDENT_T, "2.0.0"),
        )
    )


def _scope_payload(current: SealedPackage, protocol: Mapping[str, object]) -> dict[str, object]:
    extension = validate_retail_result_package(current)
    context = extension.context
    benchmark = cast(dict[str, object], context["benchmark"])
    return {
        "backtest_historical_mode": protocol["historical_mode"],
        "backtest_portfolio_mode": protocol["portfolio_mode"],
        "backtest_provider_vintage_domain_id": protocol["provider_vintage_domain_id"],
        "calendar_id": context["calendar_id"],
        "calendar_version": context["calendar_version"],
        "current_risk_benchmark_provider_vintage_id": benchmark["provider_vintage_id"],
        "current_risk_historical_mode": context["historical_mode"],
        "current_risk_portfolio_mode": context["portfolio_mode"],
        "current_risk_provider_vintage_id": context["provider_vintage_id"],
        "entered_notional": context["portfolio_amount"],
        "entered_target_weights": [
            {"security_id": row["security_id"], "weight": row["weight"]}
            for row in extension.holdings
        ],
        "ordered_risk_factor_ids": context["ordered_risk_factor_ids"],
        "ordered_security_ids": context["ordered_security_ids"],
        "portfolio_currency": "USD",
        "provider_policy_id": context["provider_policy_id"],
        "realization_policy_ids": protocol["realization_policy_ids"],
    }


def _build_protocol(
    risk: LocalMvpFullRiskBuild,
    *,
    clock: Callable[[], datetime],
    attempt_id_factory: Callable[[], str],
) -> tuple[SealedPackage, dict[str, object], BacktestProtocolGraph]:
    current_context = validate_retail_result_package(risk.current).context
    vintage_domain_id = canonical_sha256_id(
        {
            "history_origin": HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION.value,
            "provider_vintage_id": risk.acquisition.provider_vintage_id,
            "replay_origin": risk.acquisition.origin_session,
        }
    )
    scope_context = {
        "historical_mode": HistoricalMode.RECONSTRUCTED_RESEARCH.value,
        "portfolio_mode": PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH.value,
        "provider_vintage_domain_id": vintage_domain_id,
        "realization_policy_ids": [HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID],
    }
    scope_id = canonical_sha256_id(_scope_payload(risk.current, scope_context))
    lock_spec = BacktestProtocolLockSpec(
        candidate_descriptors=_descriptors(),
        retail_portfolio_scope_id=scope_id,
        currency="USD",
        provider_id=current_context["provider_id"],
        provider_policy_id=current_context["provider_policy_id"],
        forecast_mode=ForecastTimingMode.HISTORICAL_REPLAY,
        numerical_execution_profile_id=M4_REFERENCE_NUMERICAL_PROFILE_ID,
        dependency_lock_id=LOCAL_MVP_DEPENDENCY_LOCK_ID,
        scoring_policy_id="D137_D138_SCORING_V1",
        bootstrap_policy_ids=(
            "BERNOULLI_PARAMETRIC_BOOTSTRAP_V1",
            "CONDITIONAL_INDEPENDENCE_PERMUTATION_V1",
            "OVERLAP_AWARE_SEGMENTED_STATIONARY_BOOTSTRAP_10D_V1",
            "STATIONARY_BOOTSTRAP_V1",
        ),
        multiplicity_policy_id="HOLM_FWER_5_PERCENT_BACKTEST_SCORE_FAMILY_V1",
        regime_policy_id="BROAD_US_EQUITY_BENCHMARK_VOLATILITY_REGIMES_V1",
        realization_policy_ids=(HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID),
        comparison_registry=_comparison_specs(),
        accepted_limitation_codes=(
            FailureCode("RECONSTRUCTED_RESEARCH_NOT_PROMOTION_ELIGIBLE"),
        ),
    )
    graph = build_backtest_protocol(
        start_date=risk.acquisition.one_session_target,
        end_date=risk.acquisition.one_session_target,
        portfolio_mode=PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH,
        historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        provider_vintage_domain_id=vintage_domain_id,
        semantic_root_seed=LOCAL_MVP_BACKTEST_ROOT_SEED,
        lock_spec=lock_spec,
        locked_at=max(
            clock(),
            risk.acquisition.user_ten_session_snapshot.provenance.forecast_issued_at,
        ),
        code_source_id=LOCAL_MVP_BACKTEST_CODE_SOURCE_ID,
        configuration_id=LOCAL_MVP_BACKTEST_CONFIGURATION_ID,
    )
    calculation = graph.calculation
    attempt = _terminal_attempt(
        calculation,
        clock=clock,
        attempt_id_factory=attempt_id_factory,
    )
    schedule = _table(
        "schedule",
        tuple(
            {
                "protocol_calculation_id": calculation.calculation_id,
                "horizon_sessions": row.identity.horizon_sessions,
                "expected_schedule_index": row.identity.expected_schedule_index,
                "forecast_origin_session": row.origin.forecast_origin_session,
                "target_session": row.target_session,
                "forecast_information_cutoff_at": row.origin.forecast_information_cutoff_at,
                "cohort_index": row.origin.cohort_index,
            }
            for row in graph.schedule_rows
        ),
    )
    parameters = cast(dict[str, Any], json.loads(calculation.calculation_parameters_json))
    locked = cast(dict[str, object], parameters["lock_spec"])
    payload = {
        "backtest_contract_id": parameters["backtest_contract_id"],
        "schema_name": "backtest-protocol",
        "schema_version": "2.0",
        "protocol_calculation_id": calculation.calculation_id,
        "protocol_attempt_id": attempt.attempt_id,
        "calendar_id": parameters["calendar_id"],
        "calendar_version": parameters["calendar_version"],
        "start_target_date": parameters["start_target_date"],
        "end_target_date": parameters["end_target_date"],
        "retail_portfolio_scope_id": locked["retail_portfolio_scope_id"],
        "currency": locked["currency"],
        "portfolio_mode": parameters["portfolio_mode"],
        "historical_mode": parameters["historical_mode"],
        "history_origin": parameters["history_origin"],
        "provider_id": locked["provider_id"],
        "provider_policy_id": locked["provider_policy_id"],
        "provider_vintage_domain_id": parameters["provider_vintage_domain_id"],
        "forecast_mode": locked["forecast_mode"],
        "supported_horizons": parameters["supported_horizons"],
        "candidate_registry": locked["candidate_registry"],
        "model_failure_policy": "REQUIRE_ALL_MODELS",
        "calibration_frequency": "EVERY_FORECAST_SESSION",
        "fit_cache_policy": "EXACT_CONTENT_ADDRESSED_FIT_ONLY_V1",
        "numerical_execution_profile_id": locked["numerical_execution_profile_id"],
        "code_source_id": calculation.code_source_id,
        "configuration_id": calculation.configuration_id,
        "dependency_lock_id": locked["dependency_lock_id"],
        "root_seed": str(parameters["semantic_root_seed"]),
        "scoring_policy_id": locked["scoring_policy_id"],
        "bootstrap_policy_ids": locked["bootstrap_policy_ids"],
        "multiplicity_policy_id": locked["multiplicity_policy_id"],
        "regime_policy_id": locked["regime_policy_id"],
        "realization_policy_ids": locked["realization_policy_ids"],
        "comparison_registry": locked["comparison_registry"],
        "promotion_gate_policy_id": locked["promotion_gate_policy_id"],
        "promotion_minimum_observations": locked["promotion_minimum_observations"],
        "promotion_target_observations": locked["promotion_target_observations"],
        "accepted_limitation_codes": locked["accepted_limitation_codes"],
        "allowed_outcomes": locked["allowed_outcomes"],
        "holdout_state": parameters["holdout_state"],
        "locked_at": calculation.as_of_timestamp,
        "schedule_row_count": len(schedule.rows),
        "schedule_digest": backtest_table_logical_digest(schedule),
        "calculation_parameters": parameters,
    }
    package = build_backtest_protocol_sealed_package(
        calculation,
        attempt,
        FinancialResultEnvelope(attempt, {"protocol_available": True}),
        payload,
        schedule,
    )
    return package, payload, graph


def _risk_grid(package: SealedPackage) -> dict[tuple[str, str, float], _RiskCell]:
    validated = validate_advanced_risk_artifact_package(package, require_all_models=True)
    output: dict[tuple[str, str, float], _RiskCell] = {}
    for evaluation in validated.evaluations:
        result = evaluation.model_result_payload()
        method = cast(str, result["evaluation_method"])
        fitted_model_id = cast(str, result["fitted_model_id"])
        for table in evaluation.tables:
            if table.schema_name != "risk-summary":
                continue
            for row_object in table.rows:
                row = row_object.as_mapping()
                confidence = cast(float, row["confidence_level"])
                if not cast(bool, row["var_available"]):
                    continue
                group_weight = row["var_boundary_group_weight"]
                if group_weight is None:
                    mass_above = 1.0 - confidence
                    mass_at = 0.0
                    boundary_weight = None
                else:
                    after = cast(float, row["var_cumulative_mass_after"])
                    mass_at = cast(float, group_weight)
                    mass_above = max(0.0, 1.0 - after)
                    boundary_weight = (1.0 - confidence - mass_above) / mass_at
                    boundary_weight = min(1.0, max(0.0, boundary_weight))
                key = (method, cast(str, row["horizon"]), confidence)
                output[key] = _RiskCell(
                    method=method,
                    horizon=key[1],
                    confidence=confidence,
                    raw_var=cast(float, row["raw_var"]),
                    public_var=cast(float, row["public_var"]),
                    raw_es=None if row["raw_es"] is None else cast(float, row["raw_es"]),
                    public_es=(None if row["public_es"] is None else cast(float, row["public_es"])),
                    predictive_mass_above=mass_above,
                    predictive_mass_at=mass_at,
                    predictive_boundary_weight=boundary_weight,
                    fitted_model_id=fitted_model_id,
                )
    return output


def _risk_cell_keys(horizon: int) -> tuple[tuple[float, str], ...]:
    if horizon == 1:
        return (
            (0.95, "VAR"),
            (0.975, "VAR"),
            (0.975, "ES"),
            (0.99, "VAR"),
            (0.99, "ES"),
        )
    return ((0.975, "VAR"), (0.975, "ES"), (0.99, "VAR"))


def _forecast_domain(protocol_id: str, candidate: Mapping[str, object]) -> dict[str, object]:
    return {
        "backtest_contract_id": "M6_BACKTEST_CONTRACT_V2",
        "evaluation_method": candidate["evaluation_method"],
        "expected_schedule_index": 0,
        "horizon_sessions": candidate["horizon_sessions"],
        "model_id": candidate["model_id"],
        "protocol_calculation_id": protocol_id,
        "schema_version": "2.0",
    }


def _build_forecasts(
    *,
    risk: LocalMvpFullRiskBuild,
    protocol: SealedPackage,
    protocol_payload: Mapping[str, object],
    protocol_graph: BacktestProtocolGraph,
    clock: Callable[[], datetime],
    attempt_id_factory: Callable[[], str],
) -> tuple[tuple[SealedPackage, ...], list[dict[str, object]]]:
    source_evidence = extract_retail_m4_source_evidence(risk.origin_m4)
    grid = _risk_grid(risk.origin_m4)
    lineage = ForecastOriginLineage(
        protocol=protocol_graph,
        expected_schedule_index=0,
        timing=ForecastTimingTruth(
            mode=ForecastTimingMode.HISTORICAL_REPLAY,
            forecast_information_cutoff_at=risk.acquisition.user_origin_snapshot.market_data_cutoff,
            reason_code=HISTORICAL_REPLAY_REASON_CODE,
        ),
        market_snapshot_id=risk.acquisition.user_origin_snapshot.market_snapshot_id,
        portfolio_snapshot_id=risk.backtest_origin.portfolio_snapshot.portfolio_snapshot_id,
        return_snapshot_id=risk.origin_returns.holding_return_snapshot_id,
        provider_vintage_domain_id=protocol_graph.provider_vintage_domain_id,
        provider_vintage_available_at=(
            risk.acquisition.user_origin_snapshot.provenance.vintage_available_at
        ),
        latest_observation_session=risk.acquisition.origin_session,
        ordered_risk_factor_ids=source_evidence.ordered_risk_factor_ids,
    )
    plans = build_forecast_child_plans(
        protocol_graph,
        protocol_graph.lock_spec.candidate_descriptors,
        (lineage,),
        numerical_execution_profile_id=protocol_graph.lock_spec.numerical_execution_profile_id,
    )
    candidates = cast(list[dict[str, object]], protocol_payload["candidate_registry"])
    candidate_by_key = {
        (row["horizon_sessions"], row["model_id"], row["evaluation_method"]): row
        for row in candidates
    }
    protocol_reference = exact_sealed_package_reference(protocol).canonical_payload()
    packages: list[SealedPackage] = []
    sources: list[dict[str, object]] = []
    for plan in plans:
        candidate = candidate_by_key[
            (
                plan.schedule.identity.horizon_sessions,
                plan.descriptor.model_id,
                plan.evaluation_method.value,
            )
        ]
        horizon = cast(int, candidate["horizon_sessions"])
        horizon_name = "ONE_US_SESSION" if horizon == 1 else "TEN_US_SESSIONS"
        cells = {
            confidence: grid[(plan.evaluation_method.value, horizon_name, confidence)]
            for confidence, _measure in _risk_cell_keys(horizon)
        }
        calculation = plan.calculation
        attempt = _terminal_attempt(
            calculation,
            clock=clock,
            attempt_id_factory=attempt_id_factory,
        )
        rows: list[dict[str, object]] = []
        for confidence, measure in _risk_cell_keys(horizon):
            cell = cells[confidence]
            raw = cell.raw_var if measure == "VAR" else cell.raw_es
            public = cell.public_var if measure == "VAR" else cell.public_es
            if raw is None or public is None:
                raise ValueError("LOCAL_MVP_FORECAST_CELL_MISSING")
            rows.append(
                {
                    "protocol_calculation_id": protocol.calculation_id,
                    "horizon_sessions": horizon,
                    "expected_schedule_index": 0,
                    "forecast_origin_session": risk.acquisition.origin_session,
                    "target_session": plan.schedule.target_session,
                    "model_id": candidate["model_id"],
                    "evaluation_method": candidate["evaluation_method"],
                    "confidence_level": confidence,
                    "risk_measure": measure,
                    "forecast_calculation_id": calculation.calculation_id,
                    "forecast_attempt_id": attempt.attempt_id,
                    "forecast_status": "AVAILABLE",
                    "reason_code": None,
                    "forecast_mode": ForecastTimingMode.HISTORICAL_REPLAY.value,
                    "forecast_information_cutoff_at": (
                        risk.acquisition.user_origin_snapshot.market_data_cutoff
                    ),
                    "forecast_issued_at": None,
                    "portfolio_snapshot_id": (
                        risk.backtest_origin.portfolio_snapshot.portfolio_snapshot_id
                    ),
                    "market_snapshot_id": risk.acquisition.user_origin_snapshot.market_snapshot_id,
                    "return_snapshot_id": risk.origin_returns.holding_return_snapshot_id,
                    "provider_vintage_id": risk.acquisition.provider_vintage_id,
                    "model_semantic_version": candidate["model_semantic_version"],
                    "fitted_model_id": cell.fitted_model_id,
                    "raw_forecast": raw,
                    "public_forecast": public,
                    "predictive_mass_above": (
                        cell.predictive_mass_above if measure == "VAR" else None
                    ),
                    "predictive_mass_at": cell.predictive_mass_at if measure == "VAR" else None,
                    "predictive_boundary_weight": (
                        cell.predictive_boundary_weight if measure == "VAR" else None
                    ),
                }
            )
        table = _table("forecast", rows)
        domain = _forecast_domain(protocol.calculation_id, candidate)
        domain_id = canonical_sha256_id(domain)
        if plan.identity.identity_id != domain_id:
            raise ValueError("LOCAL_MVP_FORECAST_IDENTITY_MISMATCH")
        payload = {
            "schema_name": "backtest-forecast",
            "schema_version": "2.0",
            "protocol_calculation_id": protocol.calculation_id,
            "protocol_reference": protocol_reference,
            "forecast_calculation_id": calculation.calculation_id,
            "forecast_attempt_id": attempt.attempt_id,
            "horizon_sessions": horizon,
            "expected_schedule_index": 0,
            "forecast_origin_session": risk.acquisition.origin_session.isoformat(),
            "target_session": plan.schedule.target_session.isoformat(),
            "schedule_identity_id": plan.schedule.identity.identity_id,
            "forecast_mode": ForecastTimingMode.HISTORICAL_REPLAY.value,
            "forecast_information_cutoff_at": (
                risk.acquisition.user_origin_snapshot.market_data_cutoff
            ),
            "forecast_issued_at": None,
            "timing_reason_code": HISTORICAL_REPLAY_REASON_CODE.value,
            "model_id": candidate["model_id"],
            "model_configuration_id": plan.descriptor.model_configuration_id,
            "model_code_source_id": plan.descriptor.code_source_id,
            "fitted_model_id": next(iter(cells.values())).fitted_model_id,
            "evaluation_method": candidate["evaluation_method"],
            "model_semantic_version": candidate["model_semantic_version"],
            "dependency_lock_id": plan.dependency_lock_id,
            "numerical_execution_profile_id": (
                protocol_graph.lock_spec.numerical_execution_profile_id
            ),
            "portfolio_snapshot_id": risk.backtest_origin.portfolio_snapshot.portfolio_snapshot_id,
            "market_snapshot_id": risk.acquisition.user_origin_snapshot.market_snapshot_id,
            "return_snapshot_id": risk.origin_returns.holding_return_snapshot_id,
            "ordered_risk_factor_ids": list(lineage.ordered_risk_factor_ids),
            "provider_vintage_id": risk.acquisition.provider_vintage_id,
            "provider_vintage_domain_id": lineage.provider_vintage_domain_id,
            "provider_vintage_available_at": lineage.provider_vintage_available_at,
            "status": "AVAILABLE",
            "failure_code": None,
            "forecast_table_digest": backtest_table_logical_digest(table),
        }
        package = build_backtest_forecast_sealed_package(
            calculation,
            attempt,
            FinancialResultEnvelope(attempt, {"forecast_available": True}),
            payload,
            table,
        )
        reference = validated_backtest_package_reference(
            package,
            expected_protocol_calculation_id=protocol.calculation_id,
            expected_domain_identity_id=domain_id,
        ).canonical_payload()
        sources.append(
            {
                "domain_key": domain,
                "status": "AVAILABLE",
                "failure_code": None,
                "package_reference": reference,
                "risk_cell_identity_ids": [
                    canonical_sha256_id(
                        {**domain, "confidence_level": confidence, "risk_measure": measure}
                    )
                    for confidence, measure in _risk_cell_keys(horizon)
                ],
            }
        )
        packages.append(package)
    sources.sort(
        key=lambda row: (
            cast(dict[str, object], row["domain_key"])["horizon_sessions"],
            cast(dict[str, object], row["domain_key"])["model_id"],
            cast(dict[str, object], row["domain_key"])["evaluation_method"],
        )
    )
    return tuple(packages), sources


def _realization_domain(protocol_id: str, horizon: int, policy: str) -> dict[str, object]:
    return {
        "backtest_contract_id": "M6_BACKTEST_CONTRACT_V2",
        "expected_schedule_index": 0,
        "horizon_sessions": horizon,
        "protocol_calculation_id": protocol_id,
        "realization_policy_id": policy,
        "run_type": (
            RunType.HPL_REALIZATION.value
            if horizon == 1
            else RunType.TOTAL_RETURN_REALIZATION.value
        ),
        "schema_version": "2.0",
    }


def _build_realizations(
    *,
    risk: LocalMvpFullRiskBuild,
    protocol: SealedPackage,
    protocol_graph: BacktestProtocolGraph,
    clock: Callable[[], datetime],
    attempt_id_factory: Callable[[], str],
) -> tuple[tuple[SealedPackage, ...], list[dict[str, object]], list[dict[str, object]]]:
    children = tuple(
        calculate_retail_realization_child(
            protocol_graph,
            protocol_graph.rows_for_horizon(horizon)[0],
            risk.backtest_origin,
            terminal,
            code_source_id=LOCAL_MVP_BACKTEST_CODE_SOURCE_ID,
            configuration_id=LOCAL_MVP_BACKTEST_CONFIGURATION_ID,
        )
        for horizon, terminal in (
            (1, risk.acquisition.user_one_session_snapshot),
            (10, risk.acquisition.user_ten_session_snapshot),
        )
    )
    protocol_reference = exact_sealed_package_reference(protocol).canonical_payload()
    packages: list[SealedPackage] = []
    sources: list[dict[str, object]] = []
    ledger_rows: list[dict[str, object]] = []
    for child in children:
        horizon = child.schedule.identity.horizon_sessions
        policy = child.identity.realization_policy_id
        domain = _realization_domain(protocol.calculation_id, horizon, policy)
        domain_id = canonical_sha256_id(domain)
        if child.identity.identity_id != domain_id:
            raise ValueError("LOCAL_MVP_REALIZATION_IDENTITY_MISMATCH")
        attempt = _terminal_attempt(
            child.calculation,
            clock=clock,
            attempt_id_factory=attempt_id_factory,
        )
        row = {
            "protocol_calculation_id": protocol.calculation_id,
            "horizon_sessions": horizon,
            "expected_schedule_index": 0,
            "realization_policy_id": policy,
            "forecast_origin_session": child.schedule.origin.forecast_origin_session,
            "target_session": child.schedule.target_session,
            "realization_calculation_id": child.calculation.calculation_id,
            "realization_attempt_id": attempt.attempt_id,
            "realization_run_type": child.calculation.run_type.value,
            "realization_status": "AVAILABLE",
            "reason_code": None,
            "valuation_origin_id": child.valuation_origin_id,
            "portfolio_snapshot_id": child.portfolio_snapshot_id,
            "origin_market_snapshot_id": child.origin_market_snapshot_id,
            "terminal_market_snapshot_id": child.terminal_market_snapshot_id,
            "realization_id": child.realization_id,
            "source_realization_payload_digest": child.source_realization_payload_digest,
            "scoring_pnl": child.scoring_pnl,
            "realized_loss": child.realized_loss,
        }
        payload = {
            "schema_name": "backtest-realization",
            "schema_version": "2.0",
            "protocol_calculation_id": protocol.calculation_id,
            "protocol_reference": protocol_reference,
            "realization_calculation_id": child.calculation.calculation_id,
            "realization_attempt_id": attempt.attempt_id,
            "realization_as_of": child.calculation.as_of_timestamp,
            "calculation_code_source_id": child.calculation.code_source_id,
            "calculation_configuration_id": child.calculation.configuration_id,
            "horizon_sessions": horizon,
            "expected_schedule_index": 0,
            "forecast_origin_session": child.schedule.origin.forecast_origin_session.isoformat(),
            "target_session": child.schedule.target_session.isoformat(),
            "run_type": child.calculation.run_type.value,
            "realization_policy_id": policy,
            "valuation_origin_id": child.valuation_origin_id,
            "portfolio_snapshot_id": child.portfolio_snapshot_id,
            "origin_market_snapshot_id": child.origin_market_snapshot_id,
            "terminal_market_snapshot_id": child.terminal_market_snapshot_id,
            "status": "AVAILABLE",
            "failure_code": None,
            "realization_id": child.realization_id,
            "source_realization_payload": child.source_payload(),
            "source_realization_payload_digest": child.source_realization_payload_digest,
            "scoring_pnl": child.scoring_pnl,
            "realized_loss": child.realized_loss,
            "realization_row_logical_digest": backtest_table_logical_digest(
                _table("realization", (row,))
            ),
        }
        package = build_backtest_realization_sealed_package(
            child.calculation,
            attempt,
            FinancialResultEnvelope(attempt, {"realization_available": True}),
            payload,
        )
        reference = validated_backtest_package_reference(
            package,
            expected_protocol_calculation_id=protocol.calculation_id,
            expected_domain_identity_id=domain_id,
        ).canonical_payload()
        sources.append(
            {
                "domain_key": domain,
                "status": "AVAILABLE",
                "failure_code": None,
                "package_reference": reference,
            }
        )
        ledger_rows.append(row)
        packages.append(package)
    return tuple(packages), sources, ledger_rows


def _ten_model_scores(
    by_method: Mapping[str, Mapping[str, object]],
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


def _one_session_metric(
    protocol: BacktestProtocolGraph,
    row: Mapping[str, object],
) -> OneSessionRowMetrics:
    identity = ObservationIdentity(
        forecast=ForecastIdentity(
            schedule=protocol.rows_for_horizon(1)[
                cast(int, row["expected_schedule_index"])
            ].identity,
            model_id=row["model_id"],
            evaluation_method=EvaluationMethod(cast(str, row["evaluation_method"])),
        ),
        confidence_level=cast(float, row["confidence_level"]),
    )
    return evaluate_one_session_row(
        OneSessionRowInput(
            identity=identity,
            target_session=cast(date, row["target_session"]),
            scoring_pnl=cast(float, row["scoring_pnl"]),
            raw_var=cast(float, row["raw_var"]),
            public_var=cast(float, row["public_var"]),
            predictive_mass_above=cast(float, row["predictive_mass_above"]),
            predictive_mass_at=cast(float, row["predictive_mass_at"]),
            predictive_boundary_weight=(
                None
                if row["predictive_boundary_weight"] is None
                else cast(float, row["predictive_boundary_weight"])
            ),
            raw_es=None if row["raw_es"] is None else cast(float, row["raw_es"]),
            public_es=(None if row["public_es"] is None else cast(float, row["public_es"])),
        ),
        root_seed=protocol.semantic_root_seed,
    )


def _typed_evaluation_inputs(
    protocol: BacktestProtocolGraph,
    observation_rows: list[dict[str, object]],
) -> tuple[
    EvaluationResultTable,
    tuple[OneSessionSeries, ...],
    tuple[tuple[SpyRegimeAssignment, ...], ...],
    tuple[TenSessionObservationMetrics, ...],
    tuple[TenSessionOriginVector, ...],
]:
    observation_table = build_evaluation_observation_table(observation_rows)
    expected_indices = tuple(range(len(protocol.origins)))
    included = [row for row in observation_rows if row["evaluation_disposition"] == "INCLUDED"]
    one_groups: dict[tuple[str, str, float], list[OneSessionRowMetrics]] = {}
    for row in included:
        if row["horizon_sessions"] != 1:
            continue
        metric = _one_session_metric(protocol, row)
        identity = metric.source.identity
        one_groups.setdefault(
            (
                identity.forecast.model_id,
                identity.forecast.evaluation_method.value,
                identity.confidence_level,
            ),
            [],
        ).append(metric)
    series = tuple(
        OneSessionSeries(expected_indices, tuple(rows)) for _key, rows in sorted(one_groups.items())
    )
    assignments = tuple(
        tuple(
            SpyRegimeAssignment(
                expected_schedule_index=row.expected_schedule_index,
                target_session=row.source.target_session,
                regime_definition_id=protocol.lock_spec.regime_policy_id,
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
            protocol_calculation_id=protocol.calculation.calculation_id,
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
                    protocol_calculation_id=protocol.calculation.calculation_id,
                    expected_schedule_index=index,
                    target_session=protocol.rows_for_horizon(10)[index].target_session,
                    common_scope_id=canonical_sha256_id(
                        {
                            "confidence_level": confidence,
                            "protocol_calculation_id": protocol.calculation.calculation_id,
                        }
                    ),
                    realization_id=canonical_sha256_id(
                        {
                            "expected_schedule_index": index,
                            "horizon_sessions": 10,
                            "protocol_calculation_id": protocol.calculation.calculation_id,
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


def _typed_evaluation_result(
    protocol: BacktestProtocolGraph,
    observation_rows: list[dict[str, object]],
) -> BacktestEvaluationResult:
    observation_table, series, assignments, ten_rows, vectors = _typed_evaluation_inputs(
        protocol,
        observation_rows,
    )
    return calculate_backtest_evaluation_result(
        protocol,
        observation_table,
        one_session_series=series,
        regime_assignments=assignments,
        ten_session_rows=ten_rows,
        ten_session_vectors=vectors,
    )


def _presentation_inputs(
    protocol: BacktestProtocolGraph,
    observation_rows: list[dict[str, object]],
) -> EvidencePresentationInputs:
    _, series, assignments, _, _ = _typed_evaluation_inputs(protocol, observation_rows)
    expected_targets = tuple(
        ExpectedTargetSession(row.identity.expected_schedule_index, row.target_session)
        for row in protocol.rows_for_horizon(1)
    )
    summaries = tuple(
        summarize_one_session(
            one,
            root_seed=protocol.semantic_root_seed,
            slice_id="FULL_MODEL_SET",
        )
        for one in series
    )
    primary_screens = tuple(
        screen
        for summary in summaries
        for screen in (
            summary.coverage.lr_uc_screen,
            summary.coverage.lr_ind_screen,
            summary.coverage.lr_cc_screen,
            summary.z2_screen,
        )
    )
    rolling_views = tuple(
        view
        for one in series
        for view in build_rolling_views(
            one,
            expected_targets,
            root_seed=protocol.semantic_root_seed,
        )
    )
    regime_views = tuple(
        summarize_regimes(one, regimes) for one, regimes in zip(series, assignments, strict=True)
    )
    series_by_scope = {
        (one.model_id, one.evaluation_method.value, one.confidence_level): one for one in series
    }
    comparisons = []
    for comparison in protocol.lock_spec.comparison_registry:
        if comparison.horizon_sessions != 1:
            continue
        candidate = series_by_scope.get(
            (
                comparison.candidate_identity.model_id,
                comparison.candidate_identity.evaluation_method.value,
                comparison.confidence_level,
            )
        )
        challenger = series_by_scope.get(
            (
                comparison.challenger_identity.model_id,
                comparison.challenger_identity.evaluation_method.value,
                comparison.confidence_level,
            )
        )
        if candidate is not None and challenger is not None:
            comparisons.append(
                compare_paired_scores(
                    PairedScorePlan(
                        protocol=protocol,
                        comparison_id=comparison.comparison_id,
                        expected_schedule_indices=tuple(range(len(protocol.origins))),
                        candidate_rows=candidate.rows,
                        challenger_rows=challenger.rows,
                    ),
                    root_seed=protocol.semantic_root_seed,
                )
            )
    return EvidencePresentationInputs(
        primary_screens,
        tuple(comparisons),
        rolling_views,
        regime_views,
    )


def _build_evaluation(
    *,
    protocol: SealedPackage,
    protocol_graph: BacktestProtocolGraph,
    current: SealedPackage,
    forecast_packages: tuple[SealedPackage, ...],
    forecast_sources: list[dict[str, object]],
    realization_packages: tuple[SealedPackage, ...],
    realization_sources: list[dict[str, object]],
    realization_rows: list[dict[str, object]],
    clock: Callable[[], datetime],
    attempt_id_factory: Callable[[], str],
) -> tuple[SealedPackage, BacktestEvaluationSnapshot, EvidencePresentationInputs]:
    forecast_by_calculation = {package.calculation_id: package for package in forecast_packages}
    realization_by_calculation = {
        package.calculation_id: package for package in realization_packages
    }
    typed_forecasts: list[ForecastEvaluationSource] = []
    for source in forecast_sources:
        domain = cast(dict[str, object], source["domain_key"])
        horizon = cast(int, domain["horizon_sessions"])
        index = cast(int, domain["expected_schedule_index"])
        forecast_identity = ForecastIdentity(
            schedule=protocol_graph.rows_for_horizon(horizon)[index].identity,
            model_id=domain["model_id"],
            evaluation_method=EvaluationMethod(cast(str, domain["evaluation_method"])),
        )
        reference = cast(dict[str, object], source["package_reference"])
        package = forecast_by_calculation[cast(str, reference["calculation_id"])]
        typed_forecasts.append(
            ForecastEvaluationSource(
                identity=forecast_identity,
                status=ForecastStatus.AVAILABLE,
                package_reference=validated_backtest_package_reference(
                    package,
                    expected_protocol_calculation_id=protocol.calculation_id,
                    expected_domain_identity_id=forecast_identity.identity_id,
                ),
            )
        )
    typed_realizations: list[RealizationEvaluationSource] = []
    for source in realization_sources:
        domain = cast(dict[str, object], source["domain_key"])
        horizon = cast(int, domain["horizon_sessions"])
        index = cast(int, domain["expected_schedule_index"])
        realization_identity = RealizationIdentity(
            schedule=protocol_graph.rows_for_horizon(horizon)[index].identity,
            realization_policy_id=domain["realization_policy_id"],
        )
        reference = cast(dict[str, object], source["package_reference"])
        package = realization_by_calculation[cast(str, reference["calculation_id"])]
        typed_realizations.append(
            RealizationEvaluationSource(
                identity=realization_identity,
                status=RealizationStatus.AVAILABLE,
                package_reference=validated_backtest_package_reference(
                    package,
                    expected_protocol_calculation_id=protocol.calculation_id,
                    expected_domain_identity_id=realization_identity.identity_id,
                ),
            )
        )
    realization_by_horizon = {
        row.identity.schedule.horizon_sessions: row for row in typed_realizations
    }
    realization_row_by_horizon = {
        cast(int, row["horizon_sessions"]): row for row in realization_rows
    }
    typed_observations: list[EvaluationObservation] = []
    observation_rows: list[dict[str, object]] = []
    for forecast in typed_forecasts:
        horizon = forecast.identity.schedule.horizon_sessions
        confidence_levels = (
            ONE_SESSION_CONFIDENCE_LEVELS if horizon == 1 else TEN_SESSION_CONFIDENCE_LEVELS
        )
        forecast_reference = forecast.package_reference
        if forecast_reference is None:
            raise ValueError("LOCAL_MVP_FORECAST_REFERENCE_MISSING")
        forecast_package = forecast_by_calculation[forecast_reference.calculation_id]
        forecast_table = validate_backtest_package(forecast_package).table("forecast")
        realization = realization_by_horizon[horizon]
        realization_reference = realization.package_reference
        if realization_reference is None:
            raise ValueError("LOCAL_MVP_REALIZATION_REFERENCE_MISSING")
        realization_row = realization_row_by_horizon[horizon]
        for confidence in confidence_levels:
            observation_identity = ObservationIdentity(
                forecast=forecast.identity,
                confidence_level=confidence,
            )
            typed_observations.append(
                EvaluationObservation(
                    identity=observation_identity,
                    state=BacktestRowState(
                        forecast_status=ForecastStatus.AVAILABLE,
                        realization_status=RealizationStatus.AVAILABLE,
                        evaluation_disposition=EvaluationDisposition.INCLUDED,
                        reason_codes=(),
                    ),
                )
            )
            cells = {
                cast(str, row["risk_measure"]): row
                for row in forecast_table.rows
                if row["confidence_level"] == confidence
            }
            var = cells["VAR"]
            es = cells.get("ES")
            raw_var = cast(float, var["raw_forecast"])
            public_var = cast(float, var["public_forecast"])
            raw_es = None if es is None else cast(float, es["raw_forecast"])
            public_es = None if es is None else cast(float, es["public_forecast"])
            scoring_pnl = cast(float, realization_row["scoring_pnl"])
            realized_loss = cast(float, realization_row["realized_loss"])
            if horizon == 1:
                preliminary = {
                    "expected_schedule_index": 0,
                    "target_session": protocol_graph.rows_for_horizon(1)[0].target_session,
                    "model_id": forecast.identity.model_id,
                    "evaluation_method": forecast.identity.evaluation_method.value,
                    "confidence_level": confidence,
                    "scoring_pnl": scoring_pnl,
                    "raw_var": raw_var,
                    "public_var": public_var,
                    "raw_es": raw_es,
                    "public_es": public_es,
                    "predictive_mass_above": cast(float, var["predictive_mass_above"]),
                    "predictive_mass_at": cast(float, var["predictive_mass_at"]),
                    "predictive_boundary_weight": var["predictive_boundary_weight"],
                }
                metric = _one_session_metric(protocol_graph, preliminary)
                scored = {
                    "boundary_uniform": metric.boundary_uniform,
                    "boundary_stream_manifest_id": metric.boundary_stream_manifest_id,
                    "model_exception": metric.model_exception,
                    "inclusive_exception": metric.inclusive_exception,
                    "public_limit_breach": metric.public_limit_breach,
                    "coverage_exception": metric.coverage_exception,
                    "excess_loss": metric.excess_loss,
                    "loss_to_var_ratio": metric.loss_to_var_ratio,
                    "quantile_score": metric.quantile_score,
                    "fz0_score": metric.fz0_score,
                    "boundary_tail_weight": metric.boundary_tail_weight,
                    "z2_term": metric.z2_term,
                }
            else:
                tail_probability = 1.0 - confidence
                model_exception = realized_loss > raw_var
                tie = realized_loss == raw_var
                mass_at = cast(float, var["predictive_mass_at"])
                if mass_at > 0.0:
                    boundary_draw = draw_boundary_uniform(
                        key=BacktestSemanticStreamKey(
                            protocol_calculation_id=protocol.calculation_id,
                            horizon_sessions=horizon,
                            expected_schedule_index_or_slice=(
                                forecast.identity.schedule.expected_schedule_index
                            ),
                            model_id=forecast.identity.model_id,
                            evaluation_method=forecast.identity.evaluation_method,
                            confidence_level=confidence,
                            statistic_id="VAR_BOUNDARY_RANDOMIZATION_V1",
                            block_length=None,
                            segment_index=None,
                            replication_index=None,
                            purpose=BacktestStreamPurpose.BOUNDARY_RANDOMIZATION,
                            paired_scope_id=None,
                        ),
                        root_seed=protocol_graph.semantic_root_seed,
                    )
                    boundary_uniform = boundary_draw.value
                    boundary_manifest = boundary_draw.evidence.stream_identity_id
                    boundary_weight = cast(float, var["predictive_boundary_weight"])
                    coverage_exception = model_exception or (
                        tie and boundary_uniform < boundary_weight
                    )
                    boundary_tail_weight = float(model_exception) + (
                        boundary_weight * float(tie)
                    )
                else:
                    boundary_uniform = None
                    boundary_manifest = None
                    coverage_exception = model_exception
                    boundary_tail_weight = float(model_exception)
                quantile = (float(model_exception) - tail_probability) * (realized_loss - raw_var)
                fz0 = (
                    None
                    if raw_es is None
                    else float(model_exception)
                    * (realized_loss - raw_var)
                    / (tail_probability * raw_es)
                    + raw_var / raw_es
                    + math.log(raw_es)
                    - 1.0
                )
                scored = {
                    "boundary_uniform": boundary_uniform,
                    "boundary_stream_manifest_id": boundary_manifest,
                    "model_exception": model_exception,
                    "inclusive_exception": realized_loss >= raw_var,
                    "public_limit_breach": realized_loss > public_var,
                    "coverage_exception": coverage_exception,
                    "excess_loss": max(0.0, realized_loss - raw_var),
                    "loss_to_var_ratio": (realized_loss / raw_var if raw_var > 0.0 else None),
                    "quantile_score": quantile,
                    "fz0_score": fz0,
                    "boundary_tail_weight": boundary_tail_weight if raw_es is not None else None,
                    "z2_term": (
                        None
                        if raw_es is None
                        else 1.0
                        - boundary_tail_weight * realized_loss / (tail_probability * raw_es)
                    ),
                }
            observation_rows.append(
                {
                    "protocol_calculation_id": protocol.calculation_id,
                    "horizon_sessions": horizon,
                    "expected_schedule_index": 0,
                    "target_session": protocol_graph.rows_for_horizon(horizon)[0].target_session,
                    "model_id": forecast.identity.model_id,
                    "evaluation_method": forecast.identity.evaluation_method.value,
                    "confidence_level": confidence,
                    "forecast_status": "AVAILABLE",
                    "realization_status": "AVAILABLE",
                    "evaluation_disposition": "INCLUDED",
                    "reason_codes": (),
                    "forecast_calculation_id": forecast_reference.calculation_id,
                    "forecast_attempt_id": forecast_reference.attempt_id,
                    "realization_calculation_id": realization_reference.calculation_id,
                    "realization_attempt_id": realization_reference.attempt_id,
                    "raw_var": raw_var,
                    "public_var": public_var,
                    "raw_es": raw_es,
                    "public_es": public_es,
                    "scoring_pnl": scoring_pnl,
                    "realized_loss": realized_loss,
                    "predictive_mass_above": cast(float, var["predictive_mass_above"]),
                    "predictive_mass_at": cast(float, var["predictive_mass_at"]),
                    "predictive_boundary_weight": var["predictive_boundary_weight"],
                    **scored,
                }
            )
    result = _typed_evaluation_result(protocol_graph, observation_rows)
    snapshot = BacktestEvaluationSnapshot(
        protocol_graph,
        protocol_reference=validated_backtest_package_reference(protocol),
        source_daily_risk_reference=validated_backtest_package_reference(current),
        forecast_sources=tuple(typed_forecasts),
        realization_sources=tuple(typed_realizations),
        observations=tuple(typed_observations),
        result=result,
        evaluated_at=clock(),
        code_source_id=LOCAL_MVP_BACKTEST_CODE_SOURCE_ID,
        configuration_id=LOCAL_MVP_BACKTEST_CONFIGURATION_ID,
    )
    attempt = _terminal_attempt(
        snapshot.calculation,
        clock=clock,
        attempt_id_factory=attempt_id_factory,
    )
    package = build_backtest_evaluation_sealed_package(
        snapshot,
        attempt,
        FinancialResultEnvelope(attempt, {"evaluation_complete": True}),
        _table("realization", realization_rows),
        protocol=protocol,
        forecasts=forecast_packages,
        realizations=realization_packages,
        current_risk=current,
    )
    validate_backtest_package(package)
    return package, snapshot, _presentation_inputs(protocol_graph, observation_rows)


def _ten_session_slices(
    snapshot: BacktestEvaluationSnapshot,
) -> tuple[TenSessionEvidenceSlice, ...]:
    observations = tuple(
        row.as_mapping()
        for row in snapshot.result.table(EvaluationResultTableName.OBSERVATION).rows
        if row["horizon_sessions"] == 10
    )
    realization = next(
        row for row in snapshot.realization_sources if row.identity.schedule.horizon_sessions == 10
    )
    realized_loss = next(
        cast(float, row["realized_loss"])
        for row in observations
        if row["confidence_level"] == TEN_SESSION_CONFIDENCE_LEVELS[0]
    )
    schedule = realization.identity.schedule
    common_scope_id = canonical_sha256_id(
        {
            "horizon_sessions": 10,
            "protocol_calculation_id": snapshot.protocol_calculation_id,
        }
    )
    realization_id = canonical_sha256_id(realization.canonical_payload())
    slices: list[TenSessionEvidenceSlice] = []
    for confidence in TEN_SESSION_CONFIDENCE_LEVELS:
        methods: dict[EvaluationMethod, TenSessionModelScores] = {}
        for method in (
            EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
            EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
        ):
            row = next(
                item
                for item in observations
                if item["confidence_level"] == confidence
                and item["evaluation_method"] == method.value
            )
            component_names = (
                ("FZ0_SCORE", "QUANTILE_SCORE", "Z2_TERM")
                if confidence == 0.975
                else ("QUANTILE_SCORE",)
            )
            field_by_component = {
                "FZ0_SCORE": "fz0_score",
                "QUANTILE_SCORE": "quantile_score",
                "Z2_TERM": "z2_term",
            }
            methods[method] = TenSessionModelScores(
                model_id=cast(str, row["model_id"]),
                evaluation_method=method,
                coverage_exception=cast(bool, row["coverage_exception"]),
                score_components=tuple(
                    (name, cast(float, row[field_by_component[name]])) for name in component_names
                ),
            )
        vector = TenSessionOriginVector(
            protocol_calculation_id=snapshot.protocol_calculation_id,
            expected_schedule_index=schedule.expected_schedule_index,
            target_session=cast(date, observations[0]["target_session"]),
            common_scope_id=common_scope_id,
            realization_id=realization_id,
            confidence_level=confidence,
            realized_loss=realized_loss,
            fhs=methods[EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D],
            direct_hs=methods[EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL],
        )
        slices.append(
            TenSessionEvidenceSlice(
                confidence,
                partition_ten_session_segments((0,), (vector,)),
            )
        )
    return tuple(slices)


def build_local_mvp_backtest(
    risk: LocalMvpFullRiskBuild,
    *,
    clock: Callable[[], datetime] = _utc_now,
    attempt_id_factory: Callable[[], str] = lambda: str(uuid4()),
) -> LocalMvpBacktestBuild:
    """Build one real, reconstructed, diagnostic-only M6 replay and joined source."""

    protocol, protocol_payload, protocol_graph = _build_protocol(
        risk,
        clock=clock,
        attempt_id_factory=attempt_id_factory,
    )
    forecasts, forecast_sources = _build_forecasts(
        risk=risk,
        protocol=protocol,
        protocol_payload=protocol_payload,
        protocol_graph=protocol_graph,
        clock=clock,
        attempt_id_factory=attempt_id_factory,
    )
    realizations, realization_sources, realization_rows = _build_realizations(
        risk=risk,
        protocol=protocol,
        protocol_graph=protocol_graph,
        clock=clock,
        attempt_id_factory=attempt_id_factory,
    )
    evaluation, evaluation_snapshot, presentation = _build_evaluation(
        protocol=protocol,
        protocol_graph=protocol_graph,
        current=risk.current,
        forecast_packages=forecasts,
        forecast_sources=forecast_sources,
        realization_packages=realizations,
        realization_sources=realization_sources,
        realization_rows=realization_rows,
        clock=clock,
        attempt_id_factory=attempt_id_factory,
    )
    terminal = BacktestTerminalEvidence(
        evaluation_snapshot,
        evaluation_reference=validated_backtest_package_reference(evaluation),
        ten_session_slices=_ten_session_slices(evaluation_snapshot),
        presentation_inputs=presentation,
        material_concern_codes=(),
        material_limitation_codes=(FindingCode("RECONSTRUCTED_RESEARCH_NOT_PROMOTION_ELIGIBLE"),),
        created_at=clock(),
        code_source_id=LOCAL_MVP_BACKTEST_CODE_SOURCE_ID,
        configuration_id=LOCAL_MVP_BACKTEST_CONFIGURATION_ID,
    )
    attempt = _terminal_attempt(
        terminal.calculation,
        status=AttemptStatus(terminal.status.value),
        clock=clock,
        attempt_id_factory=attempt_id_factory,
    )
    extension = validate_retail_result_package(risk.current)
    context = extension.context
    benchmark = cast(dict[str, object], context["benchmark"])
    scope = _scope_payload(risk.current, protocol_payload)
    join = {
        "schema_name": "dashboard-source-join",
        "schema_version": "2.0",
        "scope_id": canonical_sha256_id(scope),
        "current_risk_calculation_id": risk.current.calculation_id,
        "current_risk_attempt_id": risk.current.attempt_id,
        "current_risk_calculation_manifest_digest": risk.current.calculation_manifest_hash,
        "current_risk_attempt_manifest_digest": risk.current.attempt_manifest_hash,
        "current_risk_checksum_manifest_digest": risk.current.checksum_manifest_hash,
        "current_risk_seal_digest": _seal_digest(risk.current),
        "backtest_calculation_id": evaluation.calculation_id,
        "backtest_attempt_id": evaluation.attempt_id,
        "backtest_calculation_manifest_digest": evaluation.calculation_manifest_hash,
        "backtest_attempt_manifest_digest": evaluation.attempt_manifest_hash,
        "backtest_checksum_manifest_digest": evaluation.checksum_manifest_hash,
        "backtest_seal_digest": _seal_digest(evaluation),
        "source_aliases": ["CURRENT_RISK", "BACKTEST"],
        "portfolio_currency": "USD",
        "provider_policy_id": context["provider_policy_id"],
        "current_risk_provider_vintage_id": context["provider_vintage_id"],
        "current_risk_benchmark_provider_vintage_id": benchmark["provider_vintage_id"],
        "backtest_provider_vintage_domain_id": protocol_payload["provider_vintage_domain_id"],
        "calendar_id": context["calendar_id"],
        "calendar_version": context["calendar_version"],
        "current_risk_portfolio_mode": context["portfolio_mode"],
        "current_risk_historical_mode": context["historical_mode"],
        "backtest_portfolio_mode": protocol_payload["portfolio_mode"],
        "backtest_historical_mode": protocol_payload["historical_mode"],
        "realization_policy_ids": protocol_payload["realization_policy_ids"],
    }
    evidence = build_backtest_evidence_sealed_package(
        terminal,
        attempt,
        FinancialResultEnvelope(attempt, {"evidence_available": True}),
        join,
        evaluation=evaluation,
    )
    packages = (
        risk.current,
        protocol,
        *forecasts,
        *realizations,
        evaluation,
        evidence,
    )
    return LocalMvpBacktestBuild(
        evidence=evidence,
        protocol=protocol,
        forecasts=forecasts,
        realizations=realizations,
        evaluation=evaluation,
        evidence_attempt=attempt,
        packages=packages,
    )


__all__ = [
    "LOCAL_MVP_BACKTEST_CODE_SOURCE_ID",
    "LocalMvpBacktestBuild",
    "build_local_mvp_backtest",
]
