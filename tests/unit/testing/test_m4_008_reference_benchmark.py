"""Focused M4-008 compact execution and benchmark-harness contract tests."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest

import equity_risk_engine.testing.m4_all_model_reference as reference
import equity_risk_engine.testing.m4_reference_benchmark as benchmark
from equity_risk_engine.data.snapshots import RetailPortfolioSnapshot
from equity_risk_engine.domain.calculation import FinancialResultEnvelope
from equity_risk_engine.domain.provenance import HistoryOrigin
from equity_risk_engine.domain.vocabulary import AttemptStatus, HistoricalMode, PortfolioMode
from equity_risk_engine.models.contracts import (
    ConditionalVarianceSeries,
    DeltaNormalCovarianceState,
    EvaluationMethod,
    FittedModel,
    Horizon,
    ModelDescriptor,
    ModelFamily,
    ModelFitRequest,
    NormalizedResidualRow,
    NormalizedResidualSeries,
    RawResidualSeries,
    ScenarioProfile,
    StorageProfile,
)
from equity_risk_engine.models.volatility import (
    ConditionalVolatilityFitResult,
    VolatilityFactorInput,
    fit_conditional_volatility_factor,
)
from equity_risk_engine.persistence.advanced_risk_artifacts import (
    ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION,
    ALL_V2_SCHEMA_NAMES,
    DIAGNOSTICS_SCHEMA_NAME,
    AdvancedEvaluationArtifact,
    AdvancedRiskArtifactError,
    _json_document,
    expected_advanced_table_paths,
)
from equity_risk_engine.persistence.contracts import (
    SEAL_PATH,
    build_sealed_package,
    validate_sealed_package,
)
from equity_risk_engine.risk.covariance import estimate_ledoit_wolf_covariance
from equity_risk_engine.risk.normal_mc import (
    calculate_normal_mc_compact_risk,
    calculate_normal_mc_risk,
)
from equity_risk_engine.simulation.normal_mc import (
    NormalMCMarketScenarioStream,
    NormalMCStreamPlan,
    generate_normal_mc_market_scenarios,
    prepare_normal_mc_market_scenario_stream,
)
from equity_risk_engine.testing.m4_all_model_reference import (
    M4ReferenceError,
    M4ReferenceFixture,
    _parallel_normal_mc_valuation,
)
from equity_risk_engine.testing.m4_reference_artifacts import (
    M4_REFERENCE_ATTEMPT_ID,
    M4ReferenceAdvancedArtifacts,
    M4ReferenceArtifactError,
    _completed_attempt,
    _deterministic_diagnostics_payload,
    _diagnostics_document,
    _factor_rows,
    _fhs_fit_tables,
    _M4ReferenceSealContext,
    _planned_fhs_fit_paths,
    _planned_fhs_fit_row_counts,
    _risk_summary_common,
    _seal_context,
    _table_paths,
    _validate_planned_fhs_fit_contract,
)
from equity_risk_engine.valuation.normal_mc import (
    NormalMCCompactValuationBatch,
    value_normal_mc_scenario_stream_partition_compact,
    value_normal_mc_scenarios,
)
from equity_risk_engine.valuation.retail import (
    RetailValuationOrigin,
    RetailValuationOriginHolding,
)

SHA_1 = "sha256-" + "1" * 64
SHA_2 = "sha256-" + "2" * 64
SHA_3 = "sha256-" + "3" * 64
SHA_4 = "sha256-" + "4" * 64

_DETERMINISTIC_EVALUATION_TABLES = (
    "risk-summary",
    "contribution",
    "scenario-pnl",
    "tail-scenario",
    "tail-scenario-position",
    "scenario-factor-state",
    "tail-cluster",
)


def _fitted() -> FittedModel:
    descriptor = ModelDescriptor(
        model_family=ModelFamily.DELTA_NORMAL,
        code_source_id="code-source-v1",
    )
    request = ModelFitRequest(
        child_calculation_id=SHA_1,
        code_source_id=descriptor.code_source_id,
        numerical_execution_profile_id="numerical-v1",
        forecast_as_of=datetime(2026, 8, 7, 20, tzinfo=UTC),
        forecast_session=date(2026, 8, 7),
        return_snapshot_id=SHA_2,
        source_market_snapshot_id=SHA_3,
        selected_return_dates=(
            date(2026, 8, 4),
            date(2026, 8, 5),
            date(2026, 8, 6),
            date(2026, 8, 7),
        ),
        ordered_risk_factor_ids=("risk-a", "risk-b"),
        return_matrix=((0.01, -0.02), (0.03, 0.01), (-0.02, 0.02), (0.0, -0.01)),
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        source_hashes=(SHA_4,),
        estimation_window_policy_id="LATEST_1250_MINIMUM_750_V1",
        data_quality_policy_id="EQUITY_RETURN_QUALITY_V1",
        model_configuration_id=descriptor.model_configuration_id,
    )
    estimate = estimate_ledoit_wolf_covariance(request.return_matrix, require_cholesky=True)
    return FittedModel(
        descriptor=descriptor,
        fit_request=request,
        fitted_state=DeltaNormalCovarianceState(estimate),
    )


def _origin() -> RetailValuationOrigin:
    holdings = tuple(
        RetailValuationOriginHolding(
            security_id=f"risk-{letter}",
            user_ticker=letter.upper(),
            provider_resolution_id=f"resolution-{letter}",
            allocation_amount=allocation,
            weight=weight,
            approved_current_mark=Decimal("1"),
            origin_adjusted_close=Decimal("1"),
            raw_source_revision_id=f"revision-{letter}",
            data_vintage_id="vintage-1",
        )
        for letter, allocation, weight in (
            ("a", Decimal("600"), Decimal("0.6")),
            ("b", Decimal("400"), Decimal("0.4")),
        )
    )
    origin = object.__new__(RetailValuationOrigin)
    values: dict[str, object] = {
        "portfolio_snapshot": cast(
            RetailPortfolioSnapshot,
            SimpleNamespace(portfolio_snapshot_id=SHA_2),
        ),
        "market_snapshot_id": SHA_3,
        "origin_date": date(2026, 8, 7),
        "market_data_cutoff": datetime(2026, 8, 7, 20, tzinfo=UTC),
        "historical_mode": HistoricalMode.RECONSTRUCTED_RESEARCH,
        "history_origin": HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        "selection_policy_version": "synthetic-selection-v1",
        "price_source": "synthetic-source-v1",
        "source_vintage_ids": ("vintage-1",),
        "holdings": holdings,
        "current_value": Decimal("1000"),
        "portfolio_mode": PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH,
        "valuation_origin_id": SHA_1,
    }
    for field, value in values.items():
        object.__setattr__(origin, field, value)
    return origin


def _volatility_fixture(
    *,
    factor_count: int = 4,
    observation_count: int = 64,
) -> M4ReferenceFixture:
    sessions = tuple(date(2026, 1, 1) + timedelta(days=index) for index in range(observation_count))
    factor_ids = tuple(f"risk-{index:03d}" for index in range(factor_count))
    rng = np.random.Generator(np.random.PCG64DXSM(880_008 + factor_count + observation_count))
    common = rng.standard_normal((observation_count, 1))
    idiosyncratic = rng.standard_normal((observation_count, factor_count))
    scale = np.sqrt(8.0 / rng.chisquare(8.0, size=(observation_count, 1)))
    generated = np.asarray(
        0.01 * scale * (np.sqrt(0.25) * common + np.sqrt(0.75) * idiosyncratic),
        dtype=np.float64,
    )
    return_matrix = tuple(
        tuple(float(value) for value in generated[row_index])
        for row_index in range(observation_count)
    )
    source_return_ids = tuple(
        tuple(
            f"sha256-{row_index * factor_count + factor_index + 1000:064x}"
            for factor_index in range(factor_count)
        )
        for row_index in range(observation_count)
    )
    return cast(
        M4ReferenceFixture,
        SimpleNamespace(
            spec=SimpleNamespace(
                position_count=factor_count,
                forecast_session=sessions[-1],
            ),
            ordered_risk_factor_ids=factor_ids,
            selected_return_dates=sessions,
            ordered_source_schedule_indices=tuple(range(observation_count)),
            return_matrix=return_matrix,
            source_return_id_matrix=source_return_ids,
            return_snapshot_id=SHA_2,
        ),
    )


def _deterministic_volatility_fit(
    factor_input: object,
    *,
    symmetric_fallback_enabled: object,
) -> ConditionalVolatilityFitResult:
    from tests.unit.models.test_m4_003_residual_state import _deterministic_fit

    return _deterministic_fit(
        factor_input,
        symmetric_fallback_enabled=symmetric_fallback_enabled,
    )


def _compact_stream() -> tuple[NormalMCMarketScenarioStream, RetailValuationOrigin]:
    fitted = _fitted()
    state = fitted.fitted_state
    assert type(state) is DeltaNormalCovarianceState
    plan = NormalMCStreamPlan(
        fitted_model=fitted,
        child_calculation_id=SHA_1,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
        total_scenario_count=10_000,
        root_seed=991,
    )
    return (
        prepare_normal_mc_market_scenario_stream(
            plan=plan,
            covariance_state=state,
        ),
        _origin(),
    )


class _EvaluationKeyStub:
    def __init__(self, key: tuple[str, str, str]) -> None:
        self.key = key

    def model_result_payload(self) -> dict[str, object]:
        return {
            "model_id": self.key[0],
            "evaluation_method": self.key[1],
            "horizon": self.key[2],
        }


def _singleton_batch(
    stream: NormalMCMarketScenarioStream,
    origin: RetailValuationOrigin,
    replication_index: int,
) -> NormalMCCompactValuationBatch:
    return value_normal_mc_scenario_stream_partition_compact(
        market_stream=stream,
        origin=origin,
        replication_indices=(replication_index,),
    )


def _assert_no_reference_workers() -> None:
    assert not tuple(
        thread
        for thread in threading.enumerate()
        if thread.name.startswith(
            (
                reference._VOLATILITY_THREAD_NAME_PREFIX,
                reference._NORMAL_MC_THREAD_NAME_PREFIX,
            )
        )
    )


def _closed_deterministic_diagnostics(
    *,
    fitted: FittedModel,
    market: Any,
    valued: Any,
    risk: Any,
) -> dict[str, object]:
    table_paths = {
        schema_name: expected_advanced_table_paths(
            schema_name=schema_name,
            row_count=1,
            registered_model_slug=fitted.descriptor.registered_model_slug,
            model_id=fitted.descriptor.model_id,
            fitted_model_id=fitted.fitted_model_id,
            evaluation_method=risk.evaluation_method.value,
        )
        for schema_name in _DETERMINISTIC_EVALUATION_TABLES
    }
    payload = _deterministic_diagnostics_payload(
        fitted=fitted,
        market=market,
        valued=valued,
        risk=risk,
        table_paths=table_paths,
    )
    return _diagnostics_document(
        fitted=fitted,
        method=risk.evaluation_method,
        horizon=risk.horizon,
        calculation_id=SHA_1,
        attempt_id=M4_REFERENCE_ATTEMPT_ID,
        portfolio_snapshot_id=risk.portfolio_snapshot_id,
        market_snapshot_id=risk.market_snapshot_id,
        valuation_origin_id=risk.valuation_origin_id,
        payload=payload,
    )


def test_volatility_thread_scheduler_serializes_optimizer_scratch_and_preserves_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _volatility_fixture(factor_count=12)
    template = _deterministic_volatility_fit(
        reference._volatility_factor_input(fixture, 0),
        symmetric_fallback_enabled=True,
    )
    state_lock = threading.Lock()
    index_by_factor = {
        factor_id: index for index, factor_id in enumerate(fixture.ordered_risk_factor_ids)
    }
    active_count = 0
    peak_active_count = 0
    thread_depths: dict[int, int] = {}
    peak_thread_depths: dict[int, int] = {}
    started_indices: list[int] = []
    completion_order: list[int] = []

    def controlled_fit(
        factor_input: object,
        *,
        symmetric_fallback_enabled: object,
    ) -> ConditionalVolatilityFitResult:
        nonlocal active_count, peak_active_count
        assert type(factor_input) is VolatilityFactorInput
        assert symmetric_fallback_enabled is True
        factor_index = index_by_factor[factor_input.risk_factor_id]
        thread_id = threading.get_ident()
        with state_lock:
            active_count += 1
            peak_active_count = max(peak_active_count, active_count)
            thread_depths[thread_id] = thread_depths.get(thread_id, 0) + 1
            peak_thread_depths[thread_id] = max(
                peak_thread_depths.get(thread_id, 0),
                thread_depths[thread_id],
            )
            started_indices.append(factor_index)
        try:
            result = replace(
                template,
                risk_factor_id=factor_input.risk_factor_id,
                return_snapshot_id=factor_input.return_snapshot_id,
            )
            with state_lock:
                completion_order.append(factor_index)
            return result
        finally:
            with state_lock:
                active_count -= 1
                thread_depths[thread_id] -= 1

    monkeypatch.setattr(reference, "fit_conditional_volatility_factor", controlled_fit)
    results = reference._parallel_volatility_fits(
        fixture=fixture,
        fallback_enabled=True,
        worker_count=4,
    )

    assert peak_active_count == reference._VOLATILITY_CONCURRENT_FIT_LIMIT == 1
    assert active_count == 0
    assert max(peak_thread_depths.values()) == 1
    assert tuple(started_indices) == tuple(range(12))
    assert tuple(completion_order) == tuple(range(12))
    assert tuple(row.risk_factor_id for row in results) == fixture.ordered_risk_factor_ids
    assert all(row.return_snapshot_id == fixture.return_snapshot_id for row in results)
    _assert_no_reference_workers()


def test_volatility_thread_scheduler_failure_joins_all_named_threads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _volatility_fixture(factor_count=8)
    template = _deterministic_volatility_fit(
        reference._volatility_factor_input(fixture, 0),
        symmetric_fallback_enabled=True,
    )
    index_by_factor = {
        factor_id: index for index, factor_id in enumerate(fixture.ordered_risk_factor_ids)
    }
    started_indices: list[int] = []
    state_lock = threading.Lock()

    def failing_fit(
        factor_input: object,
        *,
        symmetric_fallback_enabled: object,
    ) -> ConditionalVolatilityFitResult:
        assert type(factor_input) is VolatilityFactorInput
        assert symmetric_fallback_enabled is True
        factor_index = index_by_factor[factor_input.risk_factor_id]
        with state_lock:
            started_indices.append(factor_index)
        if factor_index == 0:
            raise RuntimeError("synthetic volatility failure")
        return replace(
            template,
            risk_factor_id=factor_input.risk_factor_id,
            return_snapshot_id=factor_input.return_snapshot_id,
        )

    monkeypatch.setattr(reference, "fit_conditional_volatility_factor", failing_fit)
    with pytest.raises(
        M4ReferenceError,
        match="M4_REFERENCE_VOLATILITY_WORKER_FAILED",
    ):
        reference._parallel_volatility_fits(
            fixture=fixture,
            fallback_enabled=True,
            worker_count=4,
        )

    assert started_indices == [0]
    _assert_no_reference_workers()


@pytest.mark.parametrize(
    "failure_kind",
    (
        "invalid_shape",
        "invalid_index",
        "invalid_result",
        "risk_factor_lineage",
        "snapshot_lineage",
        "series_length",
    ),
)
def test_volatility_thread_scheduler_rejects_invalid_results_indices_and_lineage(
    monkeypatch: pytest.MonkeyPatch,
    failure_kind: str,
) -> None:
    fixture = _volatility_fixture(factor_count=1)
    valid = _deterministic_volatility_fit(
        reference._volatility_factor_input(fixture, 0),
        symmetric_fallback_enabled=True,
    )
    invalid: object
    if failure_kind == "invalid_shape":
        invalid = object()
    elif failure_kind == "invalid_index":
        invalid = (1, valid)
    elif failure_kind == "invalid_result":
        invalid = (0, object())
    elif failure_kind == "risk_factor_lineage":
        invalid = (0, replace(valid, risk_factor_id="risk-wrong"))
    elif failure_kind == "snapshot_lineage":
        invalid = (0, replace(valid, return_snapshot_id=SHA_3))
    else:
        invalid = (
            0,
            replace(valid, conditional_variances=valid.conditional_variances[:-1]),
        )

    def invalid_task(**_: object) -> object:
        return invalid

    monkeypatch.setattr(reference, "_fit_volatility_factor_task", invalid_task)
    with pytest.raises(
        M4ReferenceError,
        match="M4_REFERENCE_VOLATILITY_WORKER_FAILED",
    ):
        reference._parallel_volatility_fits(
            fixture=fixture,
            fallback_enabled=True,
            worker_count=2,
        )
    _assert_no_reference_workers()


def test_validated_prefit_resolver_rechecks_complete_factor_lineage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _volatility_fixture()
    monkeypatch.setattr(
        reference,
        "fit_conditional_volatility_factor",
        _deterministic_volatility_fit,
    )
    results = reference._parallel_volatility_fits(
        fixture=fixture,
        fallback_enabled=True,
        worker_count=2,
    )

    resolver = reference._ValidatedPrefitResolver(fixture, results, True)
    assert not hasattr(resolver, "_inputs")
    factor_input = reference._volatility_factor_input(fixture, 3)
    monkeypatch.setattr(
        reference,
        "_volatility_factor_input",
        lambda *_args, **_kwargs: pytest.fail("resolver rebuilt a validated factor input"),
    )
    assert resolver(factor_input, symmetric_fallback_enabled=True) is results[3]
    first_point = factor_input.ordered_points[0]
    invalid_inputs = (
        replace(factor_input, return_snapshot_id=SHA_3),
        replace(factor_input, forecast_session=factor_input.forecast_session + timedelta(days=1)),
        replace(factor_input, ordered_points=factor_input.ordered_points[:-1]),
        replace(
            factor_input,
            ordered_points=(
                replace(
                    first_point,
                    source_session=first_point.source_session - timedelta(days=1),
                ),
                *factor_input.ordered_points[1:],
            ),
        ),
        replace(
            factor_input,
            ordered_points=(
                replace(
                    first_point,
                    source_schedule_index=first_point.source_schedule_index + 1,
                ),
                *factor_input.ordered_points[1:],
            ),
        ),
        replace(
            factor_input,
            ordered_points=(
                replace(first_point, source_return_id=SHA_3),
                *factor_input.ordered_points[1:],
            ),
        ),
        replace(
            factor_input,
            ordered_points=(
                replace(first_point, return_value=first_point.return_value + 0.001),
                *factor_input.ordered_points[1:],
            ),
        ),
    )
    for invalid_input in invalid_inputs:
        with pytest.raises(
            M4ReferenceError,
            match="M4_REFERENCE_VOLATILITY_LINEAGE_MISMATCH",
        ):
            resolver(invalid_input, symmetric_fallback_enabled=True)
    _assert_no_reference_workers()


def test_volatility_one_two_four_workers_preserve_exact_results_and_order() -> None:
    fixture = _volatility_fixture(observation_count=750)
    expected = tuple(
        fit_conditional_volatility_factor(
            reference._volatility_factor_input(fixture, index),
            symmetric_fallback_enabled=True,
        )
        for index in range(fixture.spec.position_count)
    )

    observed = tuple(
        reference._parallel_volatility_fits(
            fixture=fixture,
            fallback_enabled=True,
            worker_count=worker_count,
        )
        for worker_count in (1, 2, 4)
    )

    assert observed == (expected, expected, expected)
    assert (
        tuple(tuple(row.risk_factor_id for row in worker_results) for worker_results in observed)
        == (fixture.ordered_risk_factor_ids,) * 3
    )
    assert all(
        row.return_snapshot_id == fixture.return_snapshot_id
        for worker_results in observed
        for row in worker_results
    )
    _assert_no_reference_workers()


def test_normal_mc_real_production_one_two_four_equals_legacy_values_and_ids() -> None:
    fitted = _fitted()
    state = fitted.fitted_state
    assert type(state) is DeltaNormalCovarianceState
    plan = NormalMCStreamPlan(
        fitted_model=fitted,
        child_calculation_id=SHA_1,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
        total_scenario_count=10_000,
        root_seed=991,
    )
    stream = prepare_normal_mc_market_scenario_stream(
        plan=plan,
        covariance_state=state,
    )
    origin = _origin()
    worker_results = tuple(
        _parallel_normal_mc_valuation(
            market_stream=stream,
            origin=origin,
            worker_count=worker_count,
        )
        for worker_count in (1, 2, 4)
    )
    assert worker_results[1:] == worker_results[:1] * 2

    market = generate_normal_mc_market_scenarios(plan=plan, covariance_state=state)
    legacy = value_normal_mc_scenarios(market_scenarios=market, origin=origin)
    compact = worker_results[0]
    assert stream.scenario_set_id == market.scenario_set_id
    assert compact.valued_scenario_set_id == legacy.valued_scenario_set_id
    assert tuple(
        (
            row.scenario_id,
            row.scenario_vector_id,
            row.scenario_valuation_id,
            row.signed_portfolio_pnl,
            row.portfolio_loss,
        )
        for row in compact.scenarios
    ) == tuple(
        (
            row.scenario_id,
            row.scenario_vector_id,
            row.scenario_valuation_id,
            row.signed_portfolio_pnl,
            row.portfolio_loss,
        )
        for row in legacy.scenarios
    )
    assert calculate_normal_mc_compact_risk(
        valued_scenarios=compact,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
    ) == calculate_normal_mc_risk(
        valued_scenarios=legacy,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
    )
    _assert_no_reference_workers()


@pytest.mark.parametrize(
    ("method", "requested", "observed", "expected_total"),
    (
        (EvaluationMethod.ANALYTICAL, None, None, None),
        (EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION, 10_000, 10_000, 10_000),
        (EvaluationMethod.EMPIRICAL_HISTORICAL, None, 1_250, 1_250),
        (EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL, None, 1_241, 1_241),
    ),
)
def test_risk_summary_total_count_uses_observed_deterministic_enumeration(
    method: EvaluationMethod,
    requested: int | None,
    observed: int | None,
    expected_total: int | None,
) -> None:
    row = _risk_summary_common(
        fitted=_fitted(),
        method=method,
        horizon=(
            Horizon.TEN_US_SESSIONS
            if method is EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL
            else Horizon.ONE_US_SESSION
        ),
        calculation_id=SHA_1,
        attempt_id=M4_REFERENCE_ATTEMPT_ID,
        confidence=0.975,
        current_value=1_000.0,
        gross_exposure=1_000.0,
        net_exposure=1_000.0,
        status="COMPLETED",
        requested_scenario_count=requested,
        observed_scenario_count=observed,
        portfolio_snapshot_id=SHA_2,
        market_snapshot_id=None if method is EvaluationMethod.ANALYTICAL else SHA_3,
        valuation_origin_id=None if method is EvaluationMethod.ANALYTICAL else SHA_4,
        scenario_set_id=None if method is EvaluationMethod.ANALYTICAL else SHA_3,
        valued_scenario_set_id=None if method is EvaluationMethod.ANALYTICAL else SHA_4,
    )

    assert row["requested_scenario_count"] == requested
    assert row["observed_scenario_count"] == observed
    assert row["total_scenario_count"] == expected_total


def test_normal_mc_thread_scheduler_bounds_active_work_and_assembles_out_of_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream, origin = _compact_stream()
    expected = _parallel_normal_mc_valuation(
        market_stream=stream,
        origin=origin,
        worker_count=1,
    )
    original = value_normal_mc_scenario_stream_partition_compact
    first_wave = threading.Barrier(4)
    release_zero = threading.Event()
    state_lock = threading.Lock()
    active_count = 0
    peak_active_count = 0
    thread_depths: dict[int, int] = {}
    peak_thread_depths: dict[int, int] = {}
    started_indices: list[int] = []
    completion_order: list[int] = []

    def controlled_valuation(
        *,
        market_stream: object,
        origin: object,
        replication_indices: object,
        batch_partitions: object = None,
    ) -> NormalMCCompactValuationBatch:
        nonlocal active_count, peak_active_count
        assert type(replication_indices) is tuple and len(replication_indices) == 1
        replication_index = cast(tuple[int, ...], replication_indices)[0]
        thread_id = threading.get_ident()
        with state_lock:
            active_count += 1
            peak_active_count = max(peak_active_count, active_count)
            thread_depths[thread_id] = thread_depths.get(thread_id, 0) + 1
            peak_thread_depths[thread_id] = max(
                peak_thread_depths.get(thread_id, 0),
                thread_depths[thread_id],
            )
            started_indices.append(replication_index)
        try:
            if replication_index < 4:
                first_wave.wait(timeout=5.0)
            if replication_index == 0:
                assert release_zero.wait(timeout=5.0)
            batch = original(
                market_stream=market_stream,
                origin=origin,
                replication_indices=replication_indices,
                batch_partitions=batch_partitions,
            )
            with state_lock:
                completion_order.append(replication_index)
            if replication_index == 3:
                release_zero.set()
            return batch
        finally:
            with state_lock:
                active_count -= 1
                thread_depths[thread_id] -= 1

    monkeypatch.setattr(
        reference,
        "value_normal_mc_scenario_stream_partition_compact",
        controlled_valuation,
    )
    observed = _parallel_normal_mc_valuation(
        market_stream=stream,
        origin=origin,
        worker_count=4,
    )

    assert observed == expected
    assert peak_active_count == 4
    assert active_count == 0
    assert max(peak_thread_depths.values()) == 1
    assert tuple(sorted(started_indices)) == tuple(range(20))
    assert completion_order.index(3) < completion_order.index(0)
    _assert_no_reference_workers()


def test_normal_mc_thread_scheduler_failure_joins_all_named_threads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream, origin = _compact_stream()
    original = value_normal_mc_scenario_stream_partition_compact
    first_wave = threading.Barrier(4)
    failure_released = threading.Event()
    started_indices: list[int] = []
    state_lock = threading.Lock()

    def failing_valuation(
        *,
        market_stream: object,
        origin: object,
        replication_indices: object,
        batch_partitions: object = None,
    ) -> NormalMCCompactValuationBatch:
        assert type(replication_indices) is tuple and len(replication_indices) == 1
        replication_index = cast(tuple[int, ...], replication_indices)[0]
        with state_lock:
            started_indices.append(replication_index)
        if replication_index < 4:
            first_wave.wait(timeout=5.0)
        if replication_index == 0:
            failure_released.set()
            raise RuntimeError("synthetic normal-MC failure")
        assert failure_released.wait(timeout=5.0)
        return original(
            market_stream=market_stream,
            origin=origin,
            replication_indices=replication_indices,
            batch_partitions=batch_partitions,
        )

    monkeypatch.setattr(
        reference,
        "value_normal_mc_scenario_stream_partition_compact",
        failing_valuation,
    )
    with pytest.raises(
        M4ReferenceError,
        match="M4_REFERENCE_NORMAL_MC_WORKER_FAILED",
    ):
        _parallel_normal_mc_valuation(
            market_stream=stream,
            origin=origin,
            worker_count=4,
        )

    assert set(range(4)).issubset(started_indices)
    _assert_no_reference_workers()


@pytest.mark.parametrize(
    "failure_kind",
    (
        "invalid_shape",
        "invalid_index",
        "invalid_batch",
        "replication_partition",
        "stream_lineage",
        "origin_lineage",
        "evidence_replication",
        "scenario_replication",
        "scenario_within_index",
        "scenario_id",
    ),
)
def test_normal_mc_thread_scheduler_rejects_corrupt_batch_and_scenario_lineage(
    monkeypatch: pytest.MonkeyPatch,
    failure_kind: str,
) -> None:
    stream, origin = _compact_stream()
    original = value_normal_mc_scenario_stream_partition_compact

    def corrupt_task(
        *,
        market_stream: NormalMCMarketScenarioStream,
        origin: RetailValuationOrigin,
        replication_index: int,
    ) -> object:
        batch = original(
            market_stream=market_stream,
            origin=origin,
            replication_indices=(replication_index,),
        )
        other_index = (replication_index + 1) % len(market_stream.stream_plan.replications)
        if failure_kind == "invalid_shape":
            return object()
        if failure_kind == "invalid_index":
            return other_index, batch
        if failure_kind == "invalid_batch":
            return replication_index, object()
        if failure_kind == "replication_partition":
            corrupted = replace(
                batch,
                replication_indices=(replication_index, other_index),
            )
        elif failure_kind == "stream_lineage":
            corrupted = replace(batch, stream_plan_id=SHA_1)
        elif failure_kind == "origin_lineage":
            corrupted = replace(batch, valuation_origin_id=SHA_4)
        elif failure_kind == "evidence_replication":
            corrupted = replace(
                batch,
                replication_evidence=(
                    replace(batch.replication_evidence[0], replication_index=other_index),
                ),
            )
        else:
            scenario = batch.scenarios[0]
            if failure_kind == "scenario_replication":
                scenario = replace(scenario, replication_index=other_index)
            elif failure_kind == "scenario_within_index":
                scenario = replace(scenario, within_replication_index=1)
            else:
                scenario = replace(scenario, scenario_id="rep-9999/scenario-00000000")
            corrupted = replace(batch, scenarios=(scenario, *batch.scenarios[1:]))
        return replication_index, corrupted

    monkeypatch.setattr(reference, "_value_normal_mc_replication_task", corrupt_task)
    with pytest.raises(
        M4ReferenceError,
        match="M4_REFERENCE_NORMAL_MC_WORKER_FAILED",
    ):
        _parallel_normal_mc_valuation(
            market_stream=stream,
            origin=origin,
            worker_count=2,
        )
    _assert_no_reference_workers()


def test_reference_evaluation_permutations_normalize_before_sealing() -> None:
    keys = (
        ("model-fhs", "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D", "TEN_US_SESSIONS"),
        ("model-hs", "DIRECT_HISTORICAL_10D_CONTROL", "TEN_US_SESSIONS"),
        ("model-delta", "NORMAL_MONTE_CARLO_VALIDATION", "ONE_US_SESSION"),
        ("model-fhs", "DETERMINISTIC_FILTERED_HISTORICAL_1D", "ONE_US_SESSION"),
        ("model-hs", "EMPIRICAL_HISTORICAL", "ONE_US_SESSION"),
        ("model-delta", "ANALYTICAL", "ONE_US_SESSION"),
        ("model-student", "ANALYTICAL_DELTA_T", "ONE_US_SESSION"),
    )
    stubs = tuple(_EvaluationKeyStub(key) for key in keys)
    permutations = (stubs, tuple(reversed(stubs)), stubs[3:] + stubs[:3])
    normalized = tuple(
        M4ReferenceAdvancedArtifacts(
            fits=(),
            evaluations=cast(tuple[AdvancedEvaluationArtifact, ...], permutation),
        ).evaluations
        for permutation in permutations
    )

    assert normalized[1:] == normalized[:1] * 2
    assert tuple(cast(_EvaluationKeyStub, row).key for row in normalized[0]) == tuple(sorted(keys))


def test_compact_seal_context_preserves_exact_attempt_timing_without_fixture_retention() -> None:
    from tests.unit.persistence.test_m4_008_advanced_risk_artifacts import _calculation

    calculation = _calculation()
    forecast_issued_at = calculation.as_of_timestamp + timedelta(seconds=10)
    fixture = cast(
        M4ReferenceFixture,
        SimpleNamespace(
            calculation=calculation,
            calculation_id=calculation.calculation_id,
            fixture_id=SHA_4,
            aligned_return_history=SimpleNamespace(
                forecast_issued_at=forecast_issued_at,
            ),
        ),
    )
    artifacts = M4ReferenceAdvancedArtifacts(fits=(), evaluations=())

    context = _seal_context(fixture, artifacts)

    assert type(context) is _M4ReferenceSealContext
    assert context.calculation is calculation
    assert context.fixture_id == SHA_4
    assert context.attempt == _completed_attempt(fixture, warnings=False)
    assert tuple(event.event_at for event in context.attempt.events) == (
        forecast_issued_at + timedelta(seconds=1),
        forecast_issued_at + timedelta(seconds=2),
        forecast_issued_at + timedelta(seconds=3),
    )
    assert context.attempt.status is AttemptStatus.COMPLETED
    assert not hasattr(context, "aligned_return_history")


def test_seal_bytes_checksums_and_logical_result_ignore_artifact_insertion_order() -> None:
    from tests.unit.persistence.test_m4_008_advanced_risk_artifacts import (
        _attempt,
        _calculation,
    )

    calculation = _calculation()
    attempt = _attempt(calculation, AttemptStatus.COMPLETED)
    envelope = FinancialResultEnvelope(attempt, {"reference_order": "unchanged"})
    forward = {
        "results/model-z/evaluations/METHOD_Z/result.v2.json": b'{"value":"z"}\n',
        "results/model-a/evaluations/METHOD_A/result.v2.json": b'{"value":"a"}\n',
    }
    reverse = dict(reversed(tuple(forward.items())))
    first = build_sealed_package(
        calculation,
        attempt,
        envelope,
        forward,
        {"z-schema": "2.0", "a-schema": "2.0"},
    )
    second = build_sealed_package(
        calculation,
        attempt,
        envelope,
        reverse,
        {"a-schema": "2.0", "z-schema": "2.0"},
    )

    assert first == second
    assert first.checksum_lines == second.checksum_lines
    assert first.checksum_manifest_hash == second.checksum_manifest_hash
    assert tuple((row.relative_path, row.content) for row in first.files) == tuple(
        (row.relative_path, row.content) for row in second.files
    )
    assert next(row.content for row in first.files if row.relative_path == SEAL_PATH) == next(
        row.content for row in second.files if row.relative_path == SEAL_PATH
    )
    assert (
        validate_sealed_package(first).result_envelope
        == validate_sealed_package(second).result_envelope
    )


def _valid_child_summary() -> dict[str, object]:
    return {
        "artifact_byte_count": 1,
        "attempt_id": M4_REFERENCE_ATTEMPT_ID,
        "attempt_status": "COMPLETED_WITH_WARNINGS",
        "calculation_id": SHA_1,
        "checksum_manifest_hash": SHA_2,
        "elapsed_seconds": 1.0,
        "evaluation_count": 7,
        "file_count": 1,
        "fit_count": 4,
        "network_denied": True,
        "policy_id": benchmark.M4_REFERENCE_BENCHMARK_POLICY_ID,
        "schema_catalog": [
            [name, ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION] for name in sorted(ALL_V2_SCHEMA_NAMES)
        ],
        "stage_timings": [
            {"elapsed_monotonic_ns": index, "stage": stage}
            for index, stage in enumerate(benchmark._REFERENCE_STAGE_SEQUENCE, start=1)
        ],
        "worker_count": 4,
    }


def test_lightweight_parent_contract_matches_authoritative_m4_constants() -> None:
    assert (
        benchmark._EXPECTED_ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION
        == ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION
    )
    assert tuple(sorted(ALL_V2_SCHEMA_NAMES)) == benchmark._EXPECTED_V2_SCHEMA_NAMES
    assert benchmark._EXPECTED_M4_REFERENCE_ATTEMPT_ID == M4_REFERENCE_ATTEMPT_ID


def test_importing_benchmark_keeps_parent_scientific_graph_unloaded() -> None:
    module_names = (
        "numpy",
        "scipy",
        "pyarrow",
        "equity_risk_engine.testing.m4_reference_artifacts",
        "equity_risk_engine.persistence.advanced_risk_artifacts",
    )
    script = (
        "import json\n"
        "import sys\n"
        "import equity_risk_engine.testing.m4_reference_benchmark\n"
        f"names = {module_names!r}\n"
        "print(json.dumps({name: name in sys.modules for name in names}, sort_keys=True))\n"
    )

    completed = subprocess.run(
        [sys.executable, "-c", script],
        check=True,
        capture_output=True,
        text=True,
    )

    assert json.loads(completed.stdout) == {name: False for name in module_names}
    assert completed.stderr == ""


def test_lightweight_json_writer_preserves_exact_monitor_output(tmp_path: Path) -> None:
    output = tmp_path / "monitor.json"

    benchmark._write_json(
        output,
        {
            "z": [3, 2],
            "a": {"enabled": True},
            "amount": 1.25,
        },
    )

    assert output.read_bytes() == b'{"a":{"enabled":true},"amount":1.25,"z":[3,2]}\n'


def test_child_summary_and_stage_progress_are_closed_and_monotonic() -> None:
    assert benchmark._REFERENCE_STAGE_SEQUENCE[6:9] == (
        "FHS_10D_EVALUATION_COMPLETE",
        "FHS_10D_PROJECTION_COMPLETE",
        "FIT_ARTIFACT_PROJECTION_COMPLETE",
    )
    assert benchmark._REFERENCE_STAGE_SEQUENCE[9:21] == (
        "HISTORICAL_10D_EVALUATION_COMPLETE",
        "HISTORICAL_10D_PROJECTION_COMPLETE",
        "NORMAL_MC_EVALUATION_COMPLETE",
        "NORMAL_MC_PROJECTION_COMPLETE",
        "FHS_1D_EVALUATION_COMPLETE",
        "FHS_1D_PROJECTION_COMPLETE",
        "HISTORICAL_1D_EVALUATION_COMPLETE",
        "HISTORICAL_1D_PROJECTION_COMPLETE",
        "DELTA_NORMAL_EVALUATION_COMPLETE",
        "DELTA_NORMAL_PROJECTION_COMPLETE",
        "STUDENT_T_EVALUATION_COMPLETE",
        "STUDENT_T_PROJECTION_COMPLETE",
    )
    summary = _valid_child_summary()
    assert benchmark._validated_child_summary(summary, worker_count=4) is summary
    lines = "\n".join(
        f"M4_REFERENCE_STAGE {stage} {index}"
        for index, stage in enumerate(benchmark._REFERENCE_STAGE_SEQUENCE, start=1)
    )
    events, valid = benchmark._stage_progress(lines)
    assert valid
    assert events == summary["stage_timings"]

    invalid = dict(summary)
    invalid["fit_count"] = 3
    with pytest.raises(
        benchmark.M4ReferenceBenchmarkError,
        match="M4_REFERENCE_CHILD_SUMMARY_INVALID",
    ):
        benchmark._validated_child_summary(invalid, worker_count=4)
    _, invalid_progress = benchmark._stage_progress("M4_REFERENCE_STAGE HISTORICAL_FIT_COMPLETE 1")
    assert not invalid_progress


def test_darwin_pressure_parsers_retain_exact_observation_contract() -> None:
    swap = {
        "returncode": 0,
        "stdout": ("vm.swapusage: total = 8192.00M  used = 7303.31M  free = 888.69M  (encrypted)"),
        "stderr": "",
    }
    level = {
        "returncode": 0,
        "stdout": "kern.memorystatus_vm_pressure_level: 4",
        "stderr": "",
    }
    quiet = {
        "returncode": 0,
        "stdout": "System-wide memory free percentage: 43%",
        "stderr": "",
    }
    assert benchmark._darwin_swap_used_bytes(swap) == round(7303.31 * 1024**2)
    assert benchmark._darwin_pressure_level(level) == 4
    assert benchmark._darwin_free_percent(quiet) == 43
    assert benchmark._darwin_swap_used_bytes({"returncode": 1, "stdout": ""}) is None


def test_fhs_fit_projection_caches_content_ids_and_rejects_tamper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from equity_risk_engine.models.filtered_historical import (
        construct_filtered_historical_model,
    )
    from tests.unit.models.test_m4_003_residual_state import (
        _descriptor,
        _deterministic_fit,
        _request,
    )

    artifacts = construct_filtered_historical_model(
        _descriptor(),
        _request(750),
        fit_factor=_deterministic_fit,
    )
    fitted = artifacts.fitted_model
    classes = (
        (ConditionalVarianceSeries, "conditional_variance_series_id"),
        (RawResidualSeries, "raw_residual_series_id"),
        (NormalizedResidualSeries, "normalized_residual_series_id"),
        (NormalizedResidualRow, "normalized_residual_row_id"),
    )
    counts = {name: 0 for _, name in classes}
    originals = {name: getattr(owner, name) for owner, name in classes}
    for owner, name in classes:
        original = originals[name]

        def counted(self: object, *, name: str = name, original: object = original) -> str:
            counts[name] += 1
            return cast(str, cast(property, original).__get__(self, type(self)))

        monkeypatch.setattr(owner, name, property(counted))

    tables = _fhs_fit_tables(
        fitted=fitted,
        artifacts=artifacts,
        calculation_id=SHA_1,
        attempt_id=M4_REFERENCE_ATTEMPT_ID,
    )
    assert tuple(len(table.rows) for table in tables) == (2, 1_500)
    planned_row_counts = _planned_fhs_fit_row_counts(fitted)
    assert planned_row_counts == {
        "conditional-volatility-fit": 2,
        "conditional-volatility-state": 1_500,
    }
    planned_paths = _planned_fhs_fit_paths(fitted)
    assert planned_paths == tuple(
        path for table in tables for path in _table_paths(table, fitted=fitted)
    )
    _validate_planned_fhs_fit_contract(
        fitted=fitted,
        tables=tables,
        planned_row_counts=planned_row_counts,
        planned_paths=planned_paths,
    )
    with pytest.raises(
        M4ReferenceArtifactError,
        match="M4_REFERENCE_FHS_FIT_ROW_COUNT_MISMATCH",
    ):
        _validate_planned_fhs_fit_contract(
            fitted=fitted,
            tables=tables,
            planned_row_counts={**planned_row_counts, "conditional-volatility-state": 1_499},
            planned_paths=planned_paths,
        )
    with pytest.raises(
        M4ReferenceArtifactError,
        match="M4_REFERENCE_FHS_FIT_PATH_MISMATCH",
    ):
        _validate_planned_fhs_fit_contract(
            fitted=fitted,
            tables=tables,
            planned_row_counts=planned_row_counts,
            planned_paths=planned_paths[:-1],
        )
    assert counts == {
        "conditional_variance_series_id": 2,
        "raw_residual_series_id": 2,
        "normalized_residual_series_id": 2,
        "normalized_residual_row_id": 750,
    }

    monkeypatch.setattr(
        ConditionalVarianceSeries,
        "conditional_variance_series_id",
        property(lambda _: SHA_4),
    )
    with pytest.raises(M4ReferenceArtifactError, match="M4_REFERENCE_FHS_SERIES_ID_MISMATCH"):
        _fhs_fit_tables(
            fitted=fitted,
            artifacts=artifacts,
            calculation_id=SHA_1,
            attempt_id=M4_REFERENCE_ATTEMPT_ID,
        )


def test_factor_projection_caches_scenario_ids_and_source_contract_rejects_tamper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from equity_risk_engine.models.contracts import (
        ScenarioSetIdentity,
        ScenarioVectorIdentity,
    )
    from equity_risk_engine.simulation.filtered_historical import (
        FilteredHistoricalSimulationError,
        enumerate_fhs_one_session_scenarios,
    )
    from tests.unit.simulation.test_m4_004_fhs_one_session import _market

    fitted_value, request = _market()
    fitted = cast(FittedModel, fitted_value)
    market = enumerate_fhs_one_session_scenarios(
        fitted_model=fitted,
        request=request,
    )
    scenario_set_property = ScenarioSetIdentity.scenario_set_id
    scenario_vector_property = ScenarioVectorIdentity.scenario_vector_id
    expected_set_id = scenario_set_property.__get__(
        market.scenario_set_identity,
        ScenarioSetIdentity,
    )
    expected_vector_ids = tuple(
        scenario_vector_property.__get__(scenario.vector_identity, ScenarioVectorIdentity)
        for scenario in market.scenarios
    )
    counts = {"scenario_set_id": 0, "scenario_vector_id": 0}

    def counted_set_id(self: ScenarioSetIdentity) -> str:
        counts["scenario_set_id"] += 1
        return cast(str, scenario_set_property.__get__(self, ScenarioSetIdentity))

    def counted_vector_id(self: ScenarioVectorIdentity) -> str:
        counts["scenario_vector_id"] += 1
        return cast(str, scenario_vector_property.__get__(self, ScenarioVectorIdentity))

    monkeypatch.setattr(
        ScenarioSetIdentity,
        "scenario_set_id",
        property(counted_set_id),
    )
    monkeypatch.setattr(
        ScenarioVectorIdentity,
        "scenario_vector_id",
        property(counted_vector_id),
    )
    fixture = cast(M4ReferenceFixture, SimpleNamespace(calculation_id=SHA_1))
    rows = tuple(
        _factor_rows(
            fixture=fixture,
            fitted=fitted,
            market=market,
            attempt_id=M4_REFERENCE_ATTEMPT_ID,
        )
    )
    assert len(rows) == 1_500
    assert counts == {"scenario_set_id": 1, "scenario_vector_id": 750}
    assert {row["scenario_set_id"] for row in rows} == {expected_set_id}
    assert tuple(dict.fromkeys(cast(str, row["scenario_vector_id"]) for row in rows)) == (
        expected_vector_ids
    )

    entries = market.scenario_set_identity.ordered_scenarios
    tampered_identity = replace(
        market.scenario_set_identity,
        ordered_scenarios=(
            replace(entries[0], scenario_vector_id=SHA_4),
            *entries[1:],
        ),
    )
    with pytest.raises(
        FilteredHistoricalSimulationError,
        match="FHS_SIMULATION_IDENTITY_MISMATCH",
    ):
        replace(market, scenario_set_identity=tampered_identity)


def test_fhs_one_session_diagnostics_projection_matches_closed_schema() -> None:
    from equity_risk_engine.risk.filtered_historical import (
        calculate_fhs_one_session_risk,
    )
    from equity_risk_engine.simulation.filtered_historical import (
        enumerate_fhs_one_session_scenarios,
    )
    from equity_risk_engine.valuation.filtered_historical import (
        value_fhs_one_session_scenarios,
    )
    from tests.unit.simulation.test_m4_004_fhs_one_session import _market
    from tests.unit.valuation.test_m4_004_fhs_valuation import _origin as fhs_origin

    fitted_value, request = _market()
    fitted = cast(FittedModel, fitted_value)
    market = enumerate_fhs_one_session_scenarios(
        fitted_model=fitted,
        request=request,
    )
    valued = value_fhs_one_session_scenarios(
        market_scenarios=market,
        origin=fhs_origin(market.ordered_risk_factor_ids),
        ordered_group_ids=tuple("UNKNOWN" for _ in market.ordered_risk_factor_ids),
    )
    risk = calculate_fhs_one_session_risk(valued_scenarios=valued)
    document = _closed_deterministic_diagnostics(
        fitted=fitted,
        market=market,
        valued=valued,
        risk=risk,
    )

    encoded = _json_document(document, schema_name=DIAGNOSTICS_SCHEMA_NAME)
    decoded = json.loads(encoded)
    assert decoded["payload"]["enumeration_policy_id"] == (
        "DETERMINISTIC_FILTERED_HISTORICAL_ENUMERATION_1D_V1"
    )


def test_fhs_ten_session_diagnostics_accepts_recursive_token_and_rejects_old_typo() -> None:
    from tests.unit.risk.test_m4_005_fhs_ten_session_risk import _result
    from tests.unit.simulation.test_m4_005_fhs_ten_session import (
        _fitted as fhs_ten_fitted,
    )
    from tests.unit.simulation.test_m4_005_fhs_ten_session import (
        _market as fhs_ten_market,
    )
    from tests.unit.valuation.test_m4_005_fhs_ten_session_valuation import (
        _valued as fhs_ten_valued,
    )

    fitted = fhs_ten_fitted()
    market = fhs_ten_market()
    valued = fhs_ten_valued()
    risk = _result()
    document = _closed_deterministic_diagnostics(
        fitted=fitted,
        market=market,
        valued=valued,
        risk=risk,
    )
    encoded = _json_document(document, schema_name=DIAGNOSTICS_SCHEMA_NAME)
    decoded = json.loads(encoded)
    accepted_token = "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_ENUMERATION_10D_V1"
    assert decoded["payload"]["enumeration_policy_id"] == accepted_token

    payload = cast(dict[str, object], document["payload"])
    tampered = {
        **document,
        "payload": {
            **payload,
            "enumeration_policy_id": ("DETERMINISTIC_FILTERED_HISTORICAL_ENUMERATION_10D_V1"),
        },
    }
    with pytest.raises(
        AdvancedRiskArtifactError,
        match="ADVANCED_ARTIFACT_JSON_SCHEMA_MISMATCH",
    ):
        _json_document(tampered, schema_name=DIAGNOSTICS_SCHEMA_NAME)
