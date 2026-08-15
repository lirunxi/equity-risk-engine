"""Declared 100-position M5 response, dashboard, and report performance evidence."""

from __future__ import annotations

import gc
import json
import threading
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, TypeVar, cast

import psutil  # type: ignore[import-untyped]
from coverage import Coverage

from equity_risk_engine.acquisition.contracts import ProviderResolutionRecord
from equity_risk_engine.application.retail_results import (
    RetailResultContextInput,
    _target_sessions,
    calculate_and_seal_retail_results,
)
from equity_risk_engine.data.returns import (
    AlignedReturnHistory,
    AlignedReturnRow,
    DerivedReturnObservation,
)
from equity_risk_engine.data.snapshots import (
    MarketPriceObservation,
    MarketSnapshot,
    RetailPortfolioSnapshot,
    SourceVintage,
)
from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_VERSION,
    USEquitiesCalendar,
)
from equity_risk_engine.domain.portfolio_intent import RetailPortfolioIntent, RetailWeightRow
from equity_risk_engine.domain.provenance import HistoryOrigin, HistoryProvenance
from equity_risk_engine.domain.quantity_portfolio import QuantityInstrumentType
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode, HistoricalMode
from equity_risk_engine.models.contracts import (
    ONE_SESSION_ES_CONFIDENCES,
    ONE_SESSION_VAR_CONFIDENCES,
    EvaluationMethod,
    Horizon,
    ModelEvaluationRequest,
    OutputDiscriminant,
    StorageProfile,
)
from equity_risk_engine.models.delta_normal import DeltaNormalModel
from equity_risk_engine.models.fit_lineage import assemble_model_fit_request
from equity_risk_engine.persistence.advanced_risk_artifacts import (
    build_advanced_risk_sealed_package,
)
from equity_risk_engine.persistence.retail_results import (
    build_retail_result_sealed_package,
    validate_retail_result_package,
)
from equity_risk_engine.presentation.retail_dashboard import project_retail_dashboard
from equity_risk_engine.reporting.retail_report import DeterministicRetailReportRenderer
from equity_risk_engine.risk.retail_analytics import RetailReturnPanel
from equity_risk_engine.testing.m4_reference_artifacts import (
    _analytical_evaluation_artifact,
    _fit_artifact,
)
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput

POSITION_COUNT = 100
RETURN_COUNT = 750
PORTFOLIO_AMOUNT = Decimal("1000000")
FINAL_SESSION = date(2026, 8, 7)
AVAILABLE_AT = datetime(2026, 8, 8, 0, 15, tzinfo=UTC)
FORECAST_ISSUED_AT = datetime(2026, 8, 8, 0, 20, tzinfo=UTC)
SOURCE_ATTEMPT_ID = "55555555-5555-4555-8555-555555555555"
WALL_LIMITS = {"response": 30.0, "dashboard": 2.0, "report": 60.0}
RSS_LIMITS = {
    "response": 2 * 1024**3,
    "dashboard": 512 * 1024**2,
    "report": 1024**3,
}

T = TypeVar("T")


def _sessions() -> tuple[date, ...]:
    calendar = USEquitiesCalendar()
    values = [calendar.session(FINAL_SESSION).session_date]
    for _ in range(RETURN_COUNT - 1):
        values.append(calendar.previous_session(values[-1]).session_date)
    return tuple(reversed(values))


def _portfolio(security_ids: tuple[str, ...]) -> RetailPortfolioSnapshot:
    weight = Decimal(1) / Decimal(POSITION_COUNT)
    intent = RetailPortfolioIntent(
        PORTFOLIO_AMOUNT,
        tuple(RetailWeightRow(f"S{index:03d}", weight) for index in range(POSITION_COUNT)),
    )
    records = tuple(
        ProviderResolutionRecord(
            provider="TIINGO_EOD_V1",
            provider_policy_id="TIINGO_EOD_V1",
            resolution_policy_version="SYNTHETIC_M5_REFERENCE_RESOLUTION_V1",
            user_ticker=f"S{index:03d}",
            lookup_ticker=f"S{index:03d}",
            provider_symbol=f"S{index:03d}",
            stable_provider_identifier=f"BBG00M5{index:05d}",
            exchange="NASDAQ",
            currency="USD",
            instrument_type=QuantityInstrumentType.EQUITY,
            active=True,
            security_name=f"Synthetic Common Stock {index:03d}",
            effective_from=date(2000, 1, 3),
            effective_to=date(2100, 12, 31),
            retrieval_instant=AVAILABLE_AT,
            response_digest=canonical_sha256_id(
                {"kind": "m5-performance-resolution", "ordinal": index}
            ),
            security_id=security_ids[index],
            provider_resolution_id=f"m5-resolution-{index:03d}",
            source_intent_id=intent.source_intent_id,
            finding_codes=(),
        )
        for index in range(POSITION_COUNT)
    )
    return RetailPortfolioSnapshot(
        intent,
        records,
        {security_id: Decimal("100") for security_id in security_ids},
    )


def _market_snapshot(
    security_ids: tuple[str, ...],
    *,
    vintage_id: str,
) -> MarketSnapshot:
    provenance = HistoryProvenance(
        historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        vintage_available_at=AVAILABLE_AT,
        forecast_issued_at=FORECAST_ISSUED_AT,
    )
    vintage = SourceVintage(
        data_vintage_id=vintage_id,
        source="TIINGO_EOD_V1",
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        available_at=AVAILABLE_AT,
        canonical_table_digest=canonical_sha256_id(
            {"kind": "m5-performance-market-table", "vintage_id": vintage_id}
        ),
    )
    prices = tuple(
        MarketPriceObservation(
            security_id=security_id,
            trading_date=FINAL_SESSION,
            close=Decimal("100"),
            adjusted_close=Decimal("100"),
            currency="USD",
            source="TIINGO_EOD_V1",
            ingestion_timestamp=AVAILABLE_AT,
            available_at=AVAILABLE_AT,
            data_vintage_id=vintage_id,
            source_revision_id=f"m5-current-mark-{index:03d}",
        )
        for index, security_id in enumerate(security_ids)
    )
    return MarketSnapshot(
        market_data_cutoff=USEquitiesCalendar().session(FINAL_SESSION).close_at,
        provenance=provenance,
        calendar_id=US_EQUITIES_CALENDAR_ID,
        calendar_version=US_EQUITIES_CALENDAR_VERSION,
        selection_policy_version="SYNTHETIC_M5_REFERENCE_SELECTION_V1",
        price_observations=prices,
        corporate_actions=(),
        source_vintages=(vintage,),
    )


def _holding_return(row_index: int, column_index: int) -> float:
    common = ((row_index % 17) - 8) * 0.00025
    idiosyncratic = (((row_index + 3) * (column_index + 5)) % 29 - 14) * 0.00008
    return common + idiosyncratic


def _history(
    security_ids: tuple[str, ...],
    *,
    vintage_id: str,
    benchmark: bool = False,
) -> AlignedReturnHistory:
    snapshot = _market_snapshot(security_ids, vintage_id=vintage_id)
    calendar = USEquitiesCalendar()
    rows: list[AlignedReturnRow] = []
    for row_index, session in enumerate(_sessions()):
        start = calendar.previous_session(session).session_date
        observations = []
        for column_index, security_id in enumerate(security_ids):
            value = (
                _holding_return(row_index, 0) * 0.7 + _holding_return(row_index, 1) * 0.3
                if benchmark
                else _holding_return(row_index, column_index)
            )
            observations.append(
                DerivedReturnObservation(
                    security_id=security_id,
                    start_date=start,
                    end_date=session,
                    log_return=value,
                    data_snapshot_id=snapshot.market_snapshot_id,
                    start_data_vintage_id=vintage_id,
                    end_data_vintage_id=vintage_id,
                    start_source_revision_id=(f"m5-start-{row_index:04d}-{column_index:03d}"),
                    end_source_revision_id=f"m5-end-{row_index:04d}-{column_index:03d}",
                    start_available_at=AVAILABLE_AT,
                    end_available_at=AVAILABLE_AT,
                    quality_flags=(),
                )
            )
        rows.append(AlignedReturnRow(tuple(observations), security_ids))
    return AlignedReturnHistory(
        snapshot=snapshot,
        source_vintage_ids=(vintage_id,),
        ordered_security_ids=security_ids,
        aligned_rows=tuple(rows),
        exclusions=(),
        candidate_session_count=RETURN_COUNT,
        eligible_aligned_count=RETURN_COUNT,
        gap_count=0,
        longest_contiguous_segment=RETURN_COUNT,
    )


def _source_package() -> Any:
    security_ids = tuple(f"S{index:03d}" for index in range(POSITION_COUNT))
    portfolio = _portfolio(security_ids)
    holding_history = _history(security_ids, vintage_id="m5-holdings-vintage-v1")
    benchmark_history = _history(
        ("OPENFIGI:BBG000BDTBL9",),
        vintage_id="m5-benchmark-vintage-v1",
        benchmark=True,
    )
    panel = RetailReturnPanel(holding_history, benchmark_history)
    model = DeltaNormalModel(code_source_id="m5-performance-source-v1")
    descriptor = model.descriptor()
    model_inventory = [
        {
            "fit_algorithm_id": descriptor.fit_algorithm_id,
            "model_configuration_id": descriptor.model_configuration_id,
            "model_id": descriptor.model_id,
            "model_semantic_version": descriptor.model_semantic_version,
            "registered_model_slug": descriptor.registered_model_slug,
        }
    ]
    evaluation_inventory = [
        {
            "evaluation_algorithm_id": "ANALYTICAL_DELTA_NORMAL_V1",
            "evaluation_method": "ANALYTICAL",
            "horizon": "ONE_US_SESSION",
            "model_id": descriptor.model_id,
        }
    ]
    calculation = CalculationIdentity(
        run_type=RunType.DAILY_RISK,
        as_of_timestamp=holding_history.market_data_cutoff,
        calculation_parameters={
            "as_of_session": FINAL_SESSION.isoformat(),
            "benchmark_market_snapshot_id": benchmark_history.source_market_snapshot_id,
            "benchmark_policy_id": "BROAD_US_EQUITY_BENCHMARK_V1",
            "benchmark_provider_vintage_id": "m5-benchmark-vintage-v1",
            "benchmark_resolution_id": "openfigi-tiingo-spy-v1",
            "benchmark_return_snapshot_id": benchmark_history.return_snapshot_id,
            "benchmark_security_id": "OPENFIGI:BBG000BDTBL9",
            "calendar_id": US_EQUITIES_CALENDAR_ID,
            "calendar_version": US_EQUITIES_CALENDAR_VERSION,
            "evaluation_inventory": evaluation_inventory,
            "forecast_issue_time": holding_history.forecast_issued_at,
            "freshness_state": "FRESH_PROVIDER",
            "historical_mode": holding_history.historical_mode.value,
            "history_origin": holding_history.history_origin.value,
            "market_data_cutoff": holding_history.market_data_cutoff,
            "model_inventory": model_inventory,
            "ordered_risk_factor_ids": list(security_ids),
            "portfolio_amount": float(PORTFOLIO_AMOUNT),
            "portfolio_mode": "STATIC_TARGET_WEIGHT_RESEARCH",
            "provider_id": "TIINGO_EOD_V1",
            "provider_policy_id": "TIINGO_EOD_V1",
            "provider_vintage_id": "m5-holdings-vintage-v1",
            "retail_analytics_policy_id": "RETAIL_ANALYTICS_V1",
            "retail_display_policy_id": "RETAIL_DISPLAY_POLICY_V1",
            "return_snapshot_id": holding_history.return_snapshot_id,
            "storage_profile": "FULL_DAILY_RISK",
            "target_sessions": _target_sessions(FINAL_SESSION),
            "target_session_policy_id": "XNYS_NEXT_SESSION_HORIZONS_V1",
        },
        code_source_id=descriptor.code_source_id,
        configuration_id=canonical_sha256_id({"profile": "M5_REFERENCE_RESPONSE_V1"}),
        market_snapshot_id=holding_history.source_market_snapshot_id,
        portfolio_snapshot_id=portfolio.portfolio_snapshot_id,
    )
    request = assemble_model_fit_request(
        holding_history,
        descriptor,
        child_calculation_id=calculation.calculation_id,
        numerical_execution_profile_id="numpy-scipy-binary64-qualified-v1",
        source_hashes=(canonical_sha256_id({"source": "m5-performance"}),),
        forecast_as_of=holding_history.market_data_cutoff,
        forecast_session=FINAL_SESSION,
        estimation_window_policy_id="LATEST_1250_MINIMUM_750_V1",
        data_quality_policy_id="EQUITY_RETURN_QUALITY_V1",
    )
    fit_outcome = model.fit(request)
    if fit_outcome.fitted_model is None:
        raise AssertionError("reference delta-normal fit failed")
    fitted = fit_outcome.fitted_model
    analytical_exposure = AnalyticalExposureInput(
        portfolio_snapshot_id=portfolio.portfolio_snapshot_id,
        valuation_policy_id="RETAIL_VALUATION_ORIGIN_V1",
        currency="USD",
        current_value=float(PORTFOLIO_AMOUNT),
        ordered_risk_factor_ids=security_ids,
        signed_dollar_exposures=tuple(
            float(holding.allocation_amount) for holding in portfolio.holdings
        ),
    )
    evaluation = model.evaluate(
        fitted,
        ModelEvaluationRequest(
            child_calculation_id=calculation.calculation_id,
            fitted_model_id=fitted.fitted_model_id,
            evaluation_method=EvaluationMethod.ANALYTICAL,
            horizon=Horizon.ONE_US_SESSION,
            requested_var_confidences=ONE_SESSION_VAR_CONFIDENCES,
            requested_es_confidences=ONE_SESSION_ES_CONFIDENCES,
            ordered_risk_factor_ids=security_ids,
            requested_output=OutputDiscriminant.ANALYTICAL_RISK,
            storage_profile=StorageProfile.FULL_DAILY_RISK,
            analytical_exposure=analytical_exposure,
        ),
        None,
    )
    if evaluation.output is None:
        raise AssertionError("reference delta-normal evaluation failed")
    attempt = AttemptRecord.create(
        calculation.calculation_id,
        SOURCE_ATTEMPT_ID,
        FORECAST_ISSUED_AT + timedelta(seconds=1),
    ).transition(AttemptStatus.RUNNING, FORECAST_ISSUED_AT + timedelta(seconds=2))
    attempt = attempt.transition(AttemptStatus.PARTIAL, FORECAST_ISSUED_AT + timedelta(seconds=3))
    fit_artifact = _fit_artifact(
        fitted=fitted,
        calculation_id=calculation.calculation_id,
        attempt_id=attempt.attempt_id,
    )
    fixture_view = SimpleNamespace(
        calculation_id=calculation.calculation_id,
        analytical_exposure=analytical_exposure,
    )
    evaluation_artifact = _analytical_evaluation_artifact(
        fixture=cast(Any, fixture_view),
        fitted=fitted,
        outcome=evaluation,
        attempt_id=attempt.attempt_id,
        fit_tables=fit_artifact.tables,
    )
    m4_package = build_advanced_risk_sealed_package(
        calculation=calculation,
        attempt=attempt,
        result_envelope=FinancialResultEnvelope(
            attempt,
            {"result": "partial"},
            failure_code=FailureCode("TEN_SESSION_REQUIRED_PAIR_INCOMPLETE"),
        ),
        fits=(fit_artifact,),
        evaluations=(evaluation_artifact,),
    )
    context = RetailResultContextInput(
        benchmark_provider_vintage_id="m5-benchmark-vintage-v1",
        benchmark_resolution_id="openfigi-tiingo-spy-v1",
        capability_states=(("RETAIL_ANALYTICS", "AVAILABLE", None),),
        exclusion_codes=("NO_FEES", "NO_INTRADAY_MOVES"),
        freshness_state="FRESH_PROVIDER",
        limitation_codes=("STATIC_TARGET_WEIGHT_RESEARCH",),
        provider_vintage_id="m5-holdings-vintage-v1",
    )
    return calculate_and_seal_retail_results(
        source_m4_package=m4_package,
        portfolio=portfolio,
        returns=panel,
        context_input=context,
    ).package


def _aggregate_rss_bytes() -> tuple[int, bool]:
    process = psutil.Process()
    try:
        processes = (process, *process.children(recursive=True))
        process_tree_observable = True
    except (OSError, psutil.Error):
        # The managed macOS test sandbox denies the sysctl process listing. These
        # synchronous M5 operations create no child process, so root RSS remains the
        # complete observed workload; unsandboxed/CI runs retain descendant sampling.
        processes = (process,)
        process_tree_observable = False
    total = 0
    for candidate in processes:
        try:
            total += candidate.memory_info().rss
        except (psutil.AccessDenied, psutil.NoSuchProcess):
            continue
    return total, process_tree_observable


def _measure(operation: Callable[[], T]) -> tuple[T, dict[str, object]]:
    # D148: coverage remains a separate full-suite gate, but its tracing overhead is
    # not product latency. Warm-up and assertions stay instrumented; only this exact
    # timed/RSS-sampled operation is measured without the qualified coverage observer.
    active_coverage = Coverage.current()
    if active_coverage is not None:
        active_coverage.stop()
    try:
        stopped = threading.Event()
        samples: list[tuple[int, int, bool]] = []
        started_ns = time.monotonic_ns()

        def sample() -> None:
            while not stopped.is_set():
                rss_bytes, observable = _aggregate_rss_bytes()
                samples.append((time.monotonic_ns() - started_ns, rss_bytes, observable))
                stopped.wait(0.025)

        monitor = threading.Thread(target=sample, name="m5-reference-rss", daemon=True)
        cpu_started = time.process_time_ns()
        monitor.start()
        try:
            result = operation()
        finally:
            stopped.set()
            monitor.join()
        elapsed_ns = time.monotonic_ns() - started_ns
        rss_bytes, observable = _aggregate_rss_bytes()
        samples.append((elapsed_ns, rss_bytes, observable))
        return result, {
            "cpu_seconds": (time.process_time_ns() - cpu_started) / 1e9,
            "elapsed_seconds": elapsed_ns / 1e9,
            "peak_process_tree_rss_bytes": max(value for _elapsed, value, _observed in samples),
            "process_tree_observable": all(row[2] for row in samples),
            "rss_sample_count": len(samples),
            "rss_sample_interval_seconds": 0.025,
        }
    finally:
        if active_coverage is not None:
            active_coverage.start()


def test_reference_100_position_response_dashboard_and_report_budgets() -> None:
    source = _source_package()
    validated = validate_retail_result_package(source)
    assert len(validated.holdings) == POSITION_COUNT
    assert len(validated.correlations) == POSITION_COUNT**2

    # One unmeasured functional warm-up precedes three retained measurements.
    project_retail_dashboard(source)
    DeterministicRetailReportRenderer(
        reporting_code_source_id="m5-report-render-v1",
        dependency_lock_id="uv-lock-2026-08-08-v1",
        numerical_execution_profile_id="cpython-3.13-arm64-macos-v1",
        attempt_id_factory=lambda: "60000000-0000-4000-8000-000000000000",
        clock=lambda: datetime(2026, 8, 12, 20, 0, tzinfo=UTC),
    ).render(source)
    gc.collect()

    evidence: dict[str, list[dict[str, object]]] = {
        "response": [],
        "dashboard": [],
        "report": [],
    }
    replay_packages = []
    for _ in range(3):
        replay, measurement = _measure(
            lambda: (
                build_retail_result_sealed_package(
                    source_m4_package=validated.advanced_risk.package,
                    context_payload=validated.context,
                    analytics_payload=list(validated.analytics),
                    holdings_payload=list(validated.holdings),
                    correlations_payload=list(validated.correlations),
                ).package
            )
        )
        replay_packages.append(replay)
        evidence["response"].append(measurement)

    dashboards = []
    for _ in range(3):
        dashboard, measurement = _measure(lambda: project_retail_dashboard(source))
        dashboards.append(dashboard)
        evidence["dashboard"].append(measurement)

    reports = []
    report_attempt_ids = iter(
        (
            "61111111-1111-4111-8111-111111111111",
            "62222222-2222-4222-8222-222222222222",
            "63333333-3333-4333-8333-333333333333",
        )
    )
    renderer = DeterministicRetailReportRenderer(
        reporting_code_source_id="m5-report-render-v1",
        dependency_lock_id="uv-lock-2026-08-08-v1",
        numerical_execution_profile_id="cpython-3.13-arm64-macos-v1",
        attempt_id_factory=lambda: next(report_attempt_ids),
        clock=lambda: datetime(2026, 8, 12, 20, 0, tzinfo=UTC),
    )
    for _ in range(3):
        report, measurement = _measure(lambda: renderer.render(source))
        reports.append(report)
        evidence["report"].append(measurement)

    assert all(package == source for package in replay_packages)
    assert all(dashboard == dashboards[0] for dashboard in dashboards)
    assert len({report.calculation_id for report in reports}) == 1
    assert len({report.attempt_id for report in reports}) == 3
    report_payloads = [
        {
            artifact.relative_path: artifact.content
            for artifact in report.files
            if artifact.relative_path.startswith("report/")
        }
        for report in reports
    ]
    assert report_payloads[0] == report_payloads[1] == report_payloads[2]
    for phase, measurements in evidence.items():
        assert len(measurements) == 3
        wall_failures = [
            row for row in measurements if cast(float, row["elapsed_seconds"]) >= WALL_LIMITS[phase]
        ]
        rss_failures = [
            row
            for row in measurements
            if cast(int, row["peak_process_tree_rss_bytes"]) >= RSS_LIMITS[phase]
        ]
        assert not wall_failures, (
            f"{phase} exceeded its {WALL_LIMITS[phase]} second wall limit: "
            f"{json.dumps(wall_failures, sort_keys=True)}"
        )
        assert not rss_failures, (
            f"{phase} exceeded its {RSS_LIMITS[phase]} byte RSS limit: "
            f"{json.dumps(rss_failures, sort_keys=True)}"
        )
        assert all(cast(int, row["rss_sample_count"]) >= 2 for row in measurements)

    print(
        json.dumps(
            {
                "harness_id": "M5_RETAIL_REFERENCE_PERFORMANCE_V1",
                "policy_id": "RETAIL_PERFORMANCE_BUDGET_V1",
                "position_count": POSITION_COUNT,
                "return_count": RETURN_COUNT,
                "warmup_count": 1,
                "measurement_count": 3,
                "evidence": evidence,
            },
            sort_keys=True,
        )
    )
