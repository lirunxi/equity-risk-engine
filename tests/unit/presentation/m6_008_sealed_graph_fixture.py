"""Small real sealed M5/M6 graph used by the M6-008 persistence-reader tests."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import cast

from equity_risk_engine.backtesting.contracts import (
    HISTORICAL_REPLAY_REASON_CODE,
    ONE_SESSION_CONFIDENCE_LEVELS,
    TEN_SESSION_CONFIDENCE_LEVELS,
    BacktestRowState,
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
    BacktestEvaluationSnapshot,
    BacktestTerminalEvidence,
    EvaluationObservation,
    EvaluationResultTableName,
    EvidencePresentationInputs,
    ForecastEvaluationSource,
    RealizationEvaluationSource,
    TenSessionEvidenceSlice,
)
from equity_risk_engine.backtesting.one_session import (
    ExpectedTargetSession,
    PairedScorePlan,
    build_rolling_views,
    compare_paired_scores,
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
    build_backtest_protocol,
    build_forecast_child_plans,
)
from equity_risk_engine.backtesting.realizations import calculate_retail_realization_child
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
    FindingCode,
    HistoricalMode,
    PortfolioMode,
)
from equity_risk_engine.models.contracts import EvaluationMethod, ModelDescriptor, ModelFamily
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
from equity_risk_engine.persistence.retail_results import validate_retail_result_package
from equity_risk_engine.valuation.retail import HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID
from tests.unit.backtesting.m6_006_fixtures import _evaluation_result as _typed_evaluation_result
from tests.unit.backtesting.m6_006_fixtures import _typed_evaluation_inputs
from tests.unit.backtesting.m6_comparison_fixtures import comparison_specs
from tests.unit.persistence.test_m5_001_retail_results import _extended_package
from tests.unit.valuation.test_m2_006_retail_valuation import _origin_context, _snapshot

_PROTOCOL_AT = datetime(2026, 8, 14, 20, 0, tzinfo=UTC)
_FORECAST_AT = datetime(2026, 7, 30, 20, 0, tzinfo=UTC)
_EVALUATION_AT = datetime(2026, 8, 14, 21, 0, tzinfo=UTC)
_EVIDENCE_AT = datetime(2026, 8, 14, 22, 0, tzinfo=UTC)
_CODE_SOURCE_ID = "m6-008-real-sealed-graph-v1"
_CONFIGURATION_ID = "m6-008-real-sealed-graph-v1"
_VINTAGE_DOMAIN_ID = "sha256-" + "b" * 64
_PORTFOLIO_SNAPSHOT_ID = "sha256-" + "c" * 64
_MARKET_SNAPSHOT_ID = "sha256-" + "d" * 64
_RETURN_SNAPSHOT_ID = "sha256-" + "e" * 64
_TERMINAL_MARKET_SNAPSHOT_ID = "sha256-" + "f" * 64
_VALUATION_ORIGIN_ID = "sha256-" + "9" * 64


def _uuid(index: int) -> str:
    return f"10000000-0000-4000-8000-{index:012x}"


def _terminal_attempt(
    calculation: CalculationIdentity,
    index: int,
    status: AttemptStatus = AttemptStatus.COMPLETED,
) -> AttemptRecord:
    created = calculation.as_of_timestamp
    attempt = AttemptRecord.create(calculation.calculation_id, _uuid(index), created)
    attempt = attempt.transition(AttemptStatus.RUNNING, created + timedelta(microseconds=1))
    return attempt.transition(status, created + timedelta(microseconds=2))


def _table(schema_name: str, rows: Sequence[Mapping[str, object]]) -> BacktestTable:
    from equity_risk_engine.backtesting.schemas import BACKTEST_TABLE_CONTRACTS

    key = BACKTEST_TABLE_CONTRACTS[schema_name].primary_key
    ordered = tuple(sorted(rows, key=lambda row: tuple(row[field] for field in key)))
    return build_backtest_table(schema_name, ordered)


def _seal_digest(package: SealedPackage) -> str:
    from hashlib import sha256

    return f"sha256-{sha256(read_sealed_artifact(package, SEAL_PATH)).hexdigest()}"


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
    current: SealedPackage,
) -> tuple[SealedPackage, dict[str, object], BacktestProtocolGraph]:
    context = validate_retail_result_package(current).context
    scope_context = {
        "historical_mode": HistoricalMode.RECONSTRUCTED_RESEARCH.value,
        "portfolio_mode": PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH.value,
        "provider_vintage_domain_id": _VINTAGE_DOMAIN_ID,
        "realization_policy_ids": [HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID],
    }
    scope_id = canonical_sha256_id(_scope_payload(current, scope_context))
    descriptors = tuple(
        ModelDescriptor(
            model_family=family,
            code_source_id=_CODE_SOURCE_ID,
            model_semantic_version=version,
        )
        for family, version in (
            (ModelFamily.DELTA_NORMAL, "1.0.0"),
            (ModelFamily.HISTORICAL_SIMULATION, "2.0.0"),
            (ModelFamily.FILTERED_HISTORICAL_SIMULATION, "2.0.0"),
            (ModelFamily.STUDENT_T, "2.0.0"),
        )
    )
    lock_spec = BacktestProtocolLockSpec(
        candidate_descriptors=descriptors,
        retail_portfolio_scope_id=scope_id,
        currency="USD",
        provider_id=context["provider_id"],
        provider_policy_id=context["provider_policy_id"],
        forecast_mode=ForecastTimingMode.HISTORICAL_REPLAY,
        numerical_execution_profile_id="NUMERICAL_V1",
        dependency_lock_id="dependency-lock",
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
        comparison_registry=comparison_specs(),
        accepted_limitation_codes=(),
    )
    graph = build_backtest_protocol(
        start_date=date(2026, 7, 31),
        end_date=date(2026, 7, 31),
        portfolio_mode=PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH,
        historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        provider_vintage_domain_id=_VINTAGE_DOMAIN_ID,
        semantic_root_seed=41,
        lock_spec=lock_spec,
        locked_at=_PROTOCOL_AT,
        code_source_id=_CODE_SOURCE_ID,
        configuration_id=_CONFIGURATION_ID,
    )
    calculation = graph.calculation
    attempt = _terminal_attempt(calculation, 1)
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
    parameters = json.loads(calculation.calculation_parameters_json)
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


def _risk_cells(horizon_sessions: int) -> tuple[tuple[float, str], ...]:
    if horizon_sessions == 1:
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
    protocol: SealedPackage,
    protocol_payload: Mapping[str, object],
    protocol_graph: BacktestProtocolGraph,
) -> tuple[tuple[SealedPackage, ...], list[dict[str, object]]]:
    protocol_reference = exact_sealed_package_reference(protocol).canonical_payload()
    output: list[SealedPackage] = []
    sources: list[dict[str, object]] = []
    candidates = cast(list[dict[str, object]], protocol_payload["candidate_registry"])
    lineage = ForecastOriginLineage(
        protocol=protocol_graph,
        expected_schedule_index=0,
        timing=ForecastTimingTruth(
            mode=ForecastTimingMode.HISTORICAL_REPLAY,
            forecast_information_cutoff_at=_FORECAST_AT,
            reason_code=HISTORICAL_REPLAY_REASON_CODE,
        ),
        market_snapshot_id=_MARKET_SNAPSHOT_ID,
        portfolio_snapshot_id=_PORTFOLIO_SNAPSHOT_ID,
        return_snapshot_id=_RETURN_SNAPSHOT_ID,
        provider_vintage_domain_id=_VINTAGE_DOMAIN_ID,
        provider_vintage_available_at=_FORECAST_AT,
        latest_observation_session=date(2026, 7, 30),
        ordered_risk_factor_ids=("SECURITY-AAA",),
    )
    plans = build_forecast_child_plans(
        protocol_graph,
        protocol_graph.lock_spec.candidate_descriptors,
        (lineage,),
        numerical_execution_profile_id=(protocol_graph.lock_spec.numerical_execution_profile_id),
    )
    candidate_by_key = {
        (row["horizon_sessions"], row["model_id"], row["evaluation_method"]): row
        for row in candidates
    }
    for offset, plan in enumerate(plans, start=10):
        candidate = candidate_by_key[
            (
                plan.schedule.identity.horizon_sessions,
                plan.descriptor.model_id,
                plan.evaluation_method.value,
            )
        ]
        horizon = cast(int, candidate["horizon_sessions"])
        schedule_row = plan.schedule
        target = schedule_row.target_session
        domain = _forecast_domain(protocol.calculation_id, candidate)
        domain_id = canonical_sha256_id(domain)
        assert plan.identity.identity_id == domain_id
        calculation = plan.calculation
        attempt = _terminal_attempt(calculation, offset)
        fitted_id = "fitted-model-sha256-" + f"{offset:064x}"
        rows = []
        for confidence, measure in _risk_cells(horizon):
            value = float(10 + offset) + confidence
            tail_probability = 1.0 - confidence
            rows.append(
                {
                    "protocol_calculation_id": protocol.calculation_id,
                    "horizon_sessions": horizon,
                    "expected_schedule_index": 0,
                    "forecast_origin_session": date(2026, 7, 30),
                    "target_session": target,
                    "model_id": candidate["model_id"],
                    "evaluation_method": candidate["evaluation_method"],
                    "confidence_level": confidence,
                    "risk_measure": measure,
                    "forecast_calculation_id": calculation.calculation_id,
                    "forecast_attempt_id": attempt.attempt_id,
                    "forecast_status": "AVAILABLE",
                    "reason_code": None,
                    "forecast_mode": "HISTORICAL_REPLAY",
                    "forecast_information_cutoff_at": _FORECAST_AT,
                    "forecast_issued_at": None,
                    "portfolio_snapshot_id": _PORTFOLIO_SNAPSHOT_ID,
                    "market_snapshot_id": _MARKET_SNAPSHOT_ID,
                    "return_snapshot_id": _RETURN_SNAPSHOT_ID,
                    "provider_vintage_id": "tiingo-vintage-2026-07-30",
                    "model_semantic_version": candidate["model_semantic_version"],
                    "fitted_model_id": fitted_id,
                    "raw_forecast": value,
                    "public_forecast": value,
                    "predictive_mass_above": (tail_probability if measure == "VAR" else None),
                    "predictive_mass_at": 0.0 if measure == "VAR" else None,
                    "predictive_boundary_weight": None,
                }
            )
        table = _table("forecast", rows)
        payload = {
            "schema_name": "backtest-forecast",
            "schema_version": "2.0",
            "protocol_calculation_id": protocol.calculation_id,
            "protocol_reference": protocol_reference,
            "forecast_calculation_id": calculation.calculation_id,
            "forecast_attempt_id": attempt.attempt_id,
            "horizon_sessions": horizon,
            "expected_schedule_index": 0,
            "forecast_origin_session": "2026-07-30",
            "target_session": target.isoformat(),
            "schedule_identity_id": plan.schedule.identity.identity_id,
            "forecast_mode": "HISTORICAL_REPLAY",
            "forecast_information_cutoff_at": "2026-07-30T20:00:00.000000Z",
            "forecast_issued_at": None,
            "timing_reason_code": "HISTORICAL_REPLAY_NO_ORIGINAL_ISSUE_INSTANT",
            "model_id": candidate["model_id"],
            "model_configuration_id": plan.descriptor.model_configuration_id,
            "model_code_source_id": plan.descriptor.code_source_id,
            "fitted_model_id": fitted_id,
            "evaluation_method": candidate["evaluation_method"],
            "model_semantic_version": candidate["model_semantic_version"],
            "dependency_lock_id": plan.dependency_lock_id,
            "numerical_execution_profile_id": (
                protocol_graph.lock_spec.numerical_execution_profile_id
            ),
            "portfolio_snapshot_id": _PORTFOLIO_SNAPSHOT_ID,
            "market_snapshot_id": _MARKET_SNAPSHOT_ID,
            "return_snapshot_id": _RETURN_SNAPSHOT_ID,
            "ordered_risk_factor_ids": list(lineage.ordered_risk_factor_ids),
            "provider_vintage_id": "tiingo-vintage-2026-07-30",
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
                    for confidence, measure in _risk_cells(horizon)
                ],
            }
        )
        output.append(package)
    sources.sort(
        key=lambda row: (
            cast(dict[str, object], row["domain_key"])["horizon_sessions"],
            cast(dict[str, object], row["domain_key"])["model_id"],
            cast(dict[str, object], row["domain_key"])["evaluation_method"],
        )
    )
    return tuple(output), sources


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
    protocol: SealedPackage,
    protocol_graph: BacktestProtocolGraph,
) -> tuple[tuple[SealedPackage, ...], list[dict[str, object]], list[dict[str, object]]]:
    protocol_reference = exact_sealed_package_reference(protocol).canonical_payload()
    packages: list[SealedPackage] = []
    sources: list[dict[str, object]] = []
    ledger_rows: list[dict[str, object]] = []
    fixture_path = (
        Path(__file__).resolve().parents[2] / "fixtures" / ("m2_006_retail_valuation.v1.json")
    )
    fixture = cast(dict[str, object], json.loads(fixture_path.read_text(encoding="utf-8")))
    origin_session = protocol_graph.origins[0].forecast_origin_session
    fixture["origin_date"] = origin_session.isoformat()
    fixture["one_session_terminal_date"] = protocol_graph.rows_for_horizon(1)[
        0
    ].target_session.isoformat()
    fixture["ten_session_terminal_date"] = protocol_graph.rows_for_horizon(10)[
        0
    ].target_session.isoformat()
    origin = _origin_context(fixture)
    one_snapshot = _snapshot(
        fixture,
        cutoff_date=protocol_graph.rows_for_horizon(1)[0].target_session,
        include_from=origin_session,
        one_session_actions=True,
    )
    ten_snapshot = _snapshot(
        fixture,
        cutoff_date=protocol_graph.rows_for_horizon(10)[0].target_session,
        include_from=origin_session,
        ten_session_action=True,
    )
    children = tuple(
        calculate_retail_realization_child(
            protocol_graph,
            protocol_graph.rows_for_horizon(horizon)[0],
            origin,
            snapshot,
            code_source_id=_CODE_SOURCE_ID,
            configuration_id=_CONFIGURATION_ID,
        )
        for horizon, snapshot in ((1, one_snapshot), (10, ten_snapshot))
    )
    for offset, child in enumerate(children, start=30):
        horizon = child.schedule.identity.horizon_sessions
        policy = child.identity.realization_policy_id
        scoring_pnl = child.scoring_pnl
        run_type = child.calculation.run_type
        target = child.schedule.target_session
        domain = _realization_domain(protocol.calculation_id, horizon, policy)
        domain_id = canonical_sha256_id(domain)
        assert child.identity.identity_id == domain_id
        calculation = child.calculation
        attempt = _terminal_attempt(calculation, offset)
        source_payload = child.source_payload()
        row = {
            "protocol_calculation_id": protocol.calculation_id,
            "horizon_sessions": horizon,
            "expected_schedule_index": 0,
            "realization_policy_id": policy,
            "forecast_origin_session": child.schedule.origin.forecast_origin_session,
            "target_session": target,
            "realization_calculation_id": calculation.calculation_id,
            "realization_attempt_id": attempt.attempt_id,
            "realization_run_type": run_type.value,
            "realization_status": "AVAILABLE",
            "reason_code": None,
            "valuation_origin_id": child.valuation_origin_id,
            "portfolio_snapshot_id": child.portfolio_snapshot_id,
            "origin_market_snapshot_id": child.origin_market_snapshot_id,
            "terminal_market_snapshot_id": child.terminal_market_snapshot_id,
            "realization_id": child.realization_id,
            "source_realization_payload_digest": child.source_realization_payload_digest,
            "scoring_pnl": scoring_pnl,
            "realized_loss": child.realized_loss,
        }
        payload = {
            "schema_name": "backtest-realization",
            "schema_version": "2.0",
            "protocol_calculation_id": protocol.calculation_id,
            "protocol_reference": protocol_reference,
            "realization_calculation_id": calculation.calculation_id,
            "realization_attempt_id": attempt.attempt_id,
            "realization_as_of": calculation.as_of_timestamp,
            "calculation_code_source_id": calculation.code_source_id,
            "calculation_configuration_id": calculation.configuration_id,
            "horizon_sessions": horizon,
            "expected_schedule_index": 0,
            "forecast_origin_session": child.schedule.origin.forecast_origin_session.isoformat(),
            "target_session": target.isoformat(),
            "run_type": run_type.value,
            "realization_policy_id": policy,
            "valuation_origin_id": child.valuation_origin_id,
            "portfolio_snapshot_id": child.portfolio_snapshot_id,
            "origin_market_snapshot_id": child.origin_market_snapshot_id,
            "terminal_market_snapshot_id": child.terminal_market_snapshot_id,
            "status": "AVAILABLE",
            "failure_code": None,
            "realization_id": child.realization_id,
            "source_realization_payload": source_payload,
            "source_realization_payload_digest": child.source_realization_payload_digest,
            "scoring_pnl": scoring_pnl,
            "realized_loss": child.realized_loss,
            "realization_row_logical_digest": backtest_table_logical_digest(
                _table("realization", (row,))
            ),
        }
        package = build_backtest_realization_sealed_package(
            calculation,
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


def _aggregate_value_fields(
    *,
    availability: str = "AVAILABLE",
    reason_code: str | None = None,
    estimate: float | None = 0.0,
) -> dict[str, object]:
    return {
        "availability": availability,
        "reason_code": reason_code,
        "estimate": estimate,
        "observation_count": 1,
        "interval_lower": None,
        "interval_upper": None,
        "standard_error": None,
        "p_value": None,
        "adjusted_p_value": None,
        "classification": (
            "NOT_ENOUGH_EVIDENCE" if availability == "AVAILABLE" else "INSUFFICIENT_OR_SENSITIVE"
        ),
    }


def _aggregate_prefix(
    protocol: BacktestProtocolGraph,
    metric_id: str,
    *,
    candidate_index: int = 0,
) -> dict[str, object]:
    candidate = protocol.lock_spec.candidate_registry[candidate_index]
    return {
        "protocol_calculation_id": protocol.calculation.calculation_id,
        "horizon_sessions": candidate.horizon_sessions,
        "model_id": candidate.model_id,
        "evaluation_method": candidate.evaluation_method.value,
        "confidence_level": 0.99,
        "metric_id": metric_id,
        "slice_type": "OVERALL",
        "slice_id": "ALL",
    }


def _aggregate_tables(protocol: BacktestProtocolGraph) -> tuple[BacktestTable, ...]:
    summary = _table(
        "summary",
        (
            {
                **_aggregate_prefix(protocol, "LR_UC_RANDOMIZED_BOUNDARY"),
                **_aggregate_value_fields(),
                "estimate": 0.1,
                "standard_error": 0.001,
                "p_value": 0.5,
                "classification": "NO_REJECTION_AT_5_PERCENT",
            },
        ),
    )
    rolling = _table(
        "rolling",
        (
            {
                **_aggregate_prefix(protocol, "ROLLING_EXCEPTION_RATE"),
                "window_size": 60,
                "window_start_session": protocol.origins[0].one_session_target,
                "window_end_session": protocol.origins[-1].one_session_target,
                **_aggregate_value_fields(),
            },
        ),
    )
    regime = _table(
        "regime",
        (
            {
                **_aggregate_prefix(protocol, "REGIME_EXCEPTION_RATE"),
                "regime": "NORMAL_VOLATILITY",
                "regime_definition_id": protocol.lock_spec.regime_policy_id,
                **_aggregate_value_fields(
                    availability="NOT_REQUESTED",
                    reason_code="BACKTEST_PRESENTATION_BLOCK_SOURCE_UNAVAILABLE",
                    estimate=None,
                ),
            },
        ),
    )
    score_rows = tuple(
        {
            "protocol_calculation_id": protocol.calculation.calculation_id,
            "horizon_sessions": comparison.horizon_sessions,
            "model_id": comparison.candidate_identity.model_id,
            "evaluation_method": comparison.candidate_identity.evaluation_method.value,
            "confidence_level": comparison.confidence_level,
            "metric_id": comparison.comparison_id,
            "slice_type": "PAIRED_COMPARISON",
            "slice_id": comparison.comparison_id,
            "candidate_model_id": comparison.candidate_identity.model_id,
            "candidate_evaluation_method": (comparison.candidate_identity.evaluation_method.value),
            "challenger_model_id": comparison.challenger_identity.model_id,
            "challenger_evaluation_method": (
                comparison.challenger_identity.evaluation_method.value
            ),
            "score_id": comparison.score_id.value,
            "multiplicity_policy_id": protocol.lock_spec.multiplicity_policy_id,
            **_aggregate_value_fields(
                availability="NOT_REQUESTED",
                reason_code="BACKTEST_PRESENTATION_BLOCK_SOURCE_UNAVAILABLE",
                estimate=None,
            ),
        }
        for comparison in protocol.lock_spec.comparison_registry
    )
    score = _table(
        "score-comparison",
        score_rows,
    )
    bootstrap = _table(
        "bootstrap-evidence",
        (
            {
                **_aggregate_prefix(protocol, "STATIONARY_BOOTSTRAP"),
                "stream_manifest_id": "sha256-" + "1" * 64,
                "stream_purpose": "BERNOULLI_BOOTSTRAP",
                "requested_replication_count": 0,
                "used_replication_count": 0,
                "exceedance_count": None,
                "block_length": None,
                "segment_count": 0,
                "segment_manifest_id": None,
                "complete_origin_count": 0,
                "inferential_origin_count": 0,
                "short_segment_count": 0,
                "short_segment_lengths": (),
                "effective_block_lengths": (),
                "cap_reason_codes": (),
                "distribution_checksum": "sha256-" + "3" * 64,
                "stopping_reason": "BACKTEST_PAIRED_SCORE_MINIMUM_NOT_MET",
                **_aggregate_value_fields(
                    availability="NOT_APPLICABLE",
                    reason_code="BACKTEST_PAIRED_SCORE_MINIMUM_NOT_MET",
                    estimate=None,
                ),
            },
        ),
    )
    cohort_rows = []
    for index in range(10):
        cohort_rows.append(
            {
                **_aggregate_prefix(protocol, "TEN_SESSION_COHORT", candidate_index=4),
                "horizon_sessions": 10,
                "slice_type": "COHORT",
                "slice_id": f"COHORT_{index}",
                "cohort_index": index,
                "scheduled_origin_count": 1 if index == 0 else 0,
                "complete_origin_count": 1 if index == 0 else 0,
                "gap_count": 0,
                "gap_run_count": 0,
                "gap_run_lengths": (),
                "longest_contiguous_segment": 1 if index == 0 else 0,
                "evidence_tier": "NOT_ENOUGH_EVIDENCE",
                "tier_cap_reason_code": "TEN_SESSION_EMPTY_COHORT",
                **_aggregate_value_fields(),
            }
        )
    cohort = _table("cohort", cohort_rows)
    failures = _table(
        "failure-count",
        (
            {
                **_aggregate_prefix(protocol, "FAILURE_COUNT"),
                "failure_reason_code": "NO_FAILURE",
                "failure_count": 0,
            },
        ),
    )
    return summary, rolling, regime, score, bootstrap, cohort, failures


def _production_presentation_inputs(
    protocol_graph: BacktestProtocolGraph,
    observation_rows: list[dict[str, object]],
) -> EvidencePresentationInputs:
    _, series, assignments, _, _ = _typed_evaluation_inputs(
        protocol_graph,
        observation_rows,
    )
    expected_targets = tuple(
        ExpectedTargetSession(row.identity.expected_schedule_index, row.target_session)
        for row in protocol_graph.rows_for_horizon(1)
    )
    summaries = tuple(
        summarize_one_session(
            one,
            root_seed=protocol_graph.semantic_root_seed,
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
            root_seed=protocol_graph.semantic_root_seed,
        )
    )
    regime_views = tuple(
        summarize_regimes(one, regimes) for one, regimes in zip(series, assignments, strict=True)
    )
    series_by_scope = {
        (one.model_id, one.evaluation_method.value, one.confidence_level): one for one in series
    }
    comparisons = []
    for comparison in protocol_graph.lock_spec.comparison_registry:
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
                        protocol=protocol_graph,
                        comparison_id=comparison.comparison_id,
                        expected_schedule_indices=tuple(range(len(protocol_graph.origins))),
                        candidate_rows=candidate.rows,
                        challenger_rows=challenger.rows,
                    ),
                    root_seed=protocol_graph.semantic_root_seed,
                )
            )
    return EvidencePresentationInputs(
        primary_screens,
        tuple(comparisons),
        rolling_views,
        regime_views,
    )


def _build_evaluation(
    protocol: SealedPackage,
    protocol_graph: BacktestProtocolGraph,
    current: SealedPackage,
    forecast_packages: tuple[SealedPackage, ...],
    forecast_sources: list[dict[str, object]],
    realization_packages: tuple[SealedPackage, ...],
    realization_sources: list[dict[str, object]],
    realization_rows: list[dict[str, object]],
) -> tuple[SealedPackage, BacktestEvaluationSnapshot, EvidencePresentationInputs]:
    forecast_package_by_id = {package.calculation_id: package for package in forecast_packages}
    realization_package_by_id = {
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
        package = forecast_package_by_id[cast(str, reference["calculation_id"])]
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
        package = realization_package_by_id[cast(str, reference["calculation_id"])]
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
        assert forecast_reference is not None
        forecast_package = forecast_package_by_id[forecast_reference.calculation_id]
        forecast_table = validate_backtest_package(forecast_package).table("forecast")
        realization = realization_by_horizon[horizon]
        realization_reference = realization.package_reference
        assert realization_reference is not None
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
            scoring_pnl = cast(float, realization_row["scoring_pnl"])
            realized_loss = cast(float, realization_row["realized_loss"])
            tail_probability = 1.0 - confidence
            model_exception = realized_loss > raw_var
            inclusive_exception = realized_loss >= raw_var
            public_breach = realized_loss > public_var
            quantile_score = (float(model_exception) - tail_probability) * (realized_loss - raw_var)
            raw_es = None if es is None else cast(float, es["raw_forecast"])
            public_es = None if es is None else cast(float, es["public_forecast"])
            fz0_score = (
                None
                if raw_es is None
                else float(model_exception)
                * (realized_loss - raw_var)
                / (tail_probability * raw_es)
                + raw_var / raw_es
                + math.log(raw_es)
                - 1.0
            )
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
                    "predictive_mass_above": tail_probability,
                    "predictive_mass_at": 0.0,
                    "predictive_boundary_weight": None,
                    "boundary_uniform": None,
                    "boundary_stream_manifest_id": None,
                    "model_exception": model_exception,
                    "inclusive_exception": inclusive_exception,
                    "public_limit_breach": public_breach,
                    "coverage_exception": model_exception,
                    "excess_loss": max(0.0, realized_loss - raw_var),
                    "loss_to_var_ratio": (realized_loss / raw_var if raw_var > 0.0 else None),
                    "quantile_score": quantile_score,
                    "fz0_score": fz0_score,
                    "boundary_tail_weight": (float(model_exception) if es is not None else None),
                    "z2_term": (
                        None
                        if raw_es is None
                        else 1.0
                        - float(model_exception) * realized_loss / (tail_probability * raw_es)
                    ),
                }
            )
    realization_table = _table("realization", realization_rows)
    result = _typed_evaluation_result(protocol_graph, observation_rows)
    snapshot = BacktestEvaluationSnapshot(
        protocol_graph,
        protocol_reference=validated_backtest_package_reference(protocol),
        source_daily_risk_reference=validated_backtest_package_reference(current),
        forecast_sources=tuple(typed_forecasts),
        realization_sources=tuple(typed_realizations),
        observations=tuple(typed_observations),
        result=result,
        evaluated_at=_EVALUATION_AT,
        code_source_id=_CODE_SOURCE_ID,
        configuration_id=_CONFIGURATION_ID,
    )
    attempt = _terminal_attempt(snapshot.calculation, 40)
    package = build_backtest_evaluation_sealed_package(
        snapshot,
        attempt,
        FinancialResultEnvelope(attempt, {"evaluation_complete": True}),
        realization_table,
        protocol=protocol,
        forecasts=forecast_packages,
        realizations=realization_packages,
        current_risk=current,
    )
    validate_backtest_package(package)
    return (
        package,
        snapshot,
        _production_presentation_inputs(
            protocol_graph,
            observation_rows,
        ),
    )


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


def build_real_joined_graph(
    *, join_overrides: Mapping[str, object] | None = None
) -> tuple[SealedPackage, SealedPackage, dict[str, SealedPackage]]:
    """Return evidence, partial current risk, and every exact dependency by attempt ID."""

    current = _extended_package()
    protocol, protocol_payload, protocol_graph = _build_protocol(current)
    forecasts, forecast_sources = _build_forecasts(
        protocol,
        protocol_payload,
        protocol_graph,
    )
    realizations, realization_sources, realization_rows = _build_realizations(
        protocol,
        protocol_graph,
    )
    evaluation, evaluation_snapshot, presentation_inputs = _build_evaluation(
        protocol,
        protocol_graph,
        current,
        forecasts,
        forecast_sources,
        realizations,
        realization_sources,
        realization_rows,
    )
    terminal_evidence = BacktestTerminalEvidence(
        evaluation_snapshot,
        evaluation_reference=validated_backtest_package_reference(evaluation),
        ten_session_slices=_ten_session_slices(evaluation_snapshot),
        presentation_inputs=presentation_inputs,
        material_concern_codes=(),
        material_limitation_codes=(FindingCode("RECONSTRUCTED_RESEARCH_NOT_PROMOTION_ELIGIBLE"),),
        created_at=_EVIDENCE_AT,
        code_source_id=_CODE_SOURCE_ID,
        configuration_id=_CONFIGURATION_ID,
    )
    attempt = _terminal_attempt(
        terminal_evidence.calculation,
        50,
        AttemptStatus(terminal_evidence.status.value),
    )
    extension = validate_retail_result_package(current)
    context = extension.context
    benchmark = cast(dict[str, object], context["benchmark"])
    scope = _scope_payload(current, protocol_payload)
    join = {
        "schema_name": "dashboard-source-join",
        "schema_version": "2.0",
        "scope_id": canonical_sha256_id(scope),
        "current_risk_calculation_id": current.calculation_id,
        "current_risk_attempt_id": current.attempt_id,
        "current_risk_calculation_manifest_digest": current.calculation_manifest_hash,
        "current_risk_attempt_manifest_digest": current.attempt_manifest_hash,
        "current_risk_checksum_manifest_digest": current.checksum_manifest_hash,
        "current_risk_seal_digest": _seal_digest(current),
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
    if join_overrides is not None:
        join.update(join_overrides)
    evidence = build_backtest_evidence_sealed_package(
        terminal_evidence,
        attempt,
        FinancialResultEnvelope(attempt, {"evidence_available": True}),
        join,
        evaluation=evaluation,
    )
    packages = {
        package.attempt_id: package
        for package in (
            current,
            protocol,
            *forecasts,
            *realizations,
            evaluation,
            evidence,
        )
    }
    return evidence, current, packages
