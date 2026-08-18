from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Event, Thread
from typing import Any

import pytest

from equity_risk_engine.acquisition.contracts import (
    ProviderCallAttempt,
    ProviderRequestFailure,
)
from equity_risk_engine.acquisition.providers import ProviderEndpoint
from equity_risk_engine.application.local_mvp_analysis import (
    LOCAL_MVP_COMPLETE_ORIGIN_COUNT,
    LOCAL_MVP_ESTIMATION_RETURN_COUNT,
    BatchRetailPortfolioResolver,
    LocalMvpAcquisition,
    _m4_fixture,
    _snapshot_subset,
    acquire_local_mvp_market_data,
    plan_local_mvp_market_data,
)
from equity_risk_engine.application.local_mvp_runtime import (
    LocalMvpWorkflowStarter,
    MutableExactAttemptStore,
)
from equity_risk_engine.application.vertical_slice import (
    LocalApplicationService,
    ResolvedPortfolioIntent,
)
from equity_risk_engine.application.workflow import (
    AnalysisWorkflow,
    WorkflowContractError,
    WorkflowState,
)
from equity_risk_engine.data.returns import build_aligned_return_history
from equity_risk_engine.domain.calculation import AttemptRecord
from equity_risk_engine.domain.market_time import USEquitiesCalendar
from equity_risk_engine.domain.portfolio_intent import RetailPortfolioIntent, RetailWeightRow
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.persistence.contracts import PersistenceContractError, SealedPackage
from tests.integration.local_mvp_support import synthetic_custody, synthetic_resolver
from tests.unit.m2_007_support import sealed_test_package


def test_full_walk_forward_schedule_is_deterministic_and_cutoff_bounded() -> None:
    custody = synthetic_custody()
    custody.put("synthetic-no-look-ahead-token", persist_to_os_store=False)
    resolver, _wire = synthetic_resolver(custody)
    intent = RetailPortfolioIntent(
        Decimal("1000"),
        (
            RetailWeightRow("AAPL", Decimal("0.6")),
            RetailWeightRow("MSFT", Decimal("0.4")),
        ),
    )
    resolved = ResolvedPortfolioIntent(
        intent,
        BatchRetailPortfolioResolver(resolver).resolve(intent),
    )
    observed_at = datetime(2026, 8, 16, 22, 0, tzinfo=UTC)
    first = plan_local_mvp_market_data(
        resolved=resolved,
        resolver=resolver,
        observed_at=observed_at,
    )
    repeated = plan_local_mvp_market_data(
        resolved=resolved,
        resolver=resolver,
        observed_at=observed_at,
        benchmark_resolution=first.benchmark_resolution,
    )

    assert first == repeated
    assert len(first.backtest_origin_sessions) == LOCAL_MVP_COMPLETE_ORIGIN_COUNT == 41
    acquisition = acquire_local_mvp_market_data(
        resolved=resolved,
        resolver=resolver,
        observed_at=observed_at,
        plan=first,
    )
    calendar = USEquitiesCalendar()
    user_ids = tuple(row.security_id for row in resolved.resolution_records)
    benchmark_ids = (acquisition.benchmark_resolution.security_id,)

    for origin, one_target, ten_target in zip(
        acquisition.backtest_origin_sessions,
        acquisition.backtest_one_session_targets,
        acquisition.backtest_ten_session_targets,
        strict=True,
    ):
        expected = calendar.session(origin)
        assert calendar.next_session(origin).session_date == one_target
        for _step in range(10):
            expected = calendar.next_session(expected.session_date)
        assert expected.session_date == ten_target
        assert origin < one_target <= ten_target

        user_origin = _snapshot_subset(
            acquisition.user_current_snapshot,
            security_ids=user_ids,
            cutoff_session=origin,
        )
        benchmark_origin = _snapshot_subset(
            acquisition.benchmark_current_snapshot,
            security_ids=benchmark_ids,
            cutoff_session=origin,
        )
        user_history = build_aligned_return_history(user_origin)
        benchmark_history = build_aligned_return_history(benchmark_origin)
        assert len(user_history.aligned_rows) == LOCAL_MVP_ESTIMATION_RETURN_COUNT == 1250
        assert len(benchmark_history.aligned_rows) == LOCAL_MVP_ESTIMATION_RETURN_COUNT
        assert user_history.aligned_rows[-1].end_date == origin
        assert benchmark_history.aligned_rows[-1].end_date == origin
        assert all(row.end_date <= origin for row in user_history.aligned_rows)
        assert all(row.end_date <= origin for row in benchmark_history.aligned_rows)
        assert all(row.trading_date <= origin for row in user_origin.price_observations)
        assert all(
            row.effective_timestamp <= user_origin.market_data_cutoff
            for row in user_origin.corporate_actions
        )
        assert any(
            row.trading_date > origin
            for row in acquisition.user_current_snapshot.price_observations
        )


def test_stale_consent_is_part_of_the_underlying_calculation_identity() -> None:
    custody = synthetic_custody()
    custody.put("synthetic-lineage-token", persist_to_os_store=False)
    resolver, _wire = synthetic_resolver(custody)
    intent = RetailPortfolioIntent(
        Decimal("1000"),
        (RetailWeightRow("AAPL", Decimal("1")),),
    )
    resolved = ResolvedPortfolioIntent(
        intent,
        BatchRetailPortfolioResolver(resolver).resolve(intent),
    )
    acquisition = acquire_local_mvp_market_data(
        resolved=resolved,
        resolver=resolver,
        observed_at=datetime(2026, 8, 16, 22, 0, tzinfo=UTC),
    )
    stale = replace(acquisition, freshness_state="STALE_CACHE_WITH_CONSENT")
    fixture, _returns, _origin = _m4_fixture(
        intent=resolved.intent,
        resolutions=resolved.resolution_records,
        user_snapshot=stale.user_current_snapshot,
        benchmark_snapshot=stale.benchmark_current_snapshot,
        benchmark_resolution=stale.benchmark_resolution,
        provider_vintage_id=stale.provider_vintage_id,
        freshness_state=stale.freshness_state,
    )

    parameters = json.loads(fixture.calculation.calculation_parameters_json)
    assert parameters["freshness_state"] == "STALE_CACHE_WITH_CONSENT"


def test_exact_prior_acquisition_is_offered_and_resumed_only_with_d114_consent(
    monkeypatch: Any,
) -> None:
    custody = synthetic_custody()
    custody.put("synthetic-stale-cache-token", persist_to_os_store=False)
    resolver, wire = synthetic_resolver(custody)
    intent = RetailPortfolioIntent(
        Decimal("1000"),
        (RetailWeightRow("AAPL", Decimal("1")),),
    )
    resolved = ResolvedPortfolioIntent(
        intent,
        BatchRetailPortfolioResolver(resolver).resolve(intent),
    )
    observed_at = datetime.now(UTC)
    plan = plan_local_mvp_market_data(
        resolved=resolved,
        resolver=resolver,
        observed_at=observed_at,
    )
    acquisition = acquire_local_mvp_market_data(
        resolved=resolved,
        resolver=resolver,
        observed_at=observed_at,
        plan=plan,
    )
    starter = LocalMvpWorkflowStarter(
        resolver=resolver,
        attempt_store=MutableExactAttemptStore(),
    )
    starter._remember_acquisition(resolved.resolved_intent_id, acquisition)

    wire.fail_prices = True
    initial = AnalysisWorkflow.create("WORKFLOW-D161-STALE", datetime.now(UTC))
    awaiting = starter.start(resolved, initial)

    assert awaiting.state is WorkflowState.AWAITING_STALE_CACHE_CONSENT
    candidate = awaiting.pending_stale_candidate
    assert candidate is not None
    assert candidate.snapshot_id == acquisition.cache_entry.snapshot_id
    assert candidate.fresh_failure_code == FailureCode("PROVIDER_CONNECTION_FAILED")
    assert candidate.completed_session_age == 0
    assert candidate.calendar_day_age >= 0

    consented = awaiting.use_stale_cache(
        candidate,
        max(datetime.now(UTC), awaiting.events[-1].event_at + timedelta(microseconds=1)),
    )
    captured: list[str] = []
    resumed = Event()

    def capture_stale(
        _self: LocalMvpWorkflowStarter,
        _resolved: ResolvedPortfolioIntent,
        workflow: AnalysisWorkflow,
        stale_acquisition: LocalMvpAcquisition,
        **_kwargs: object,
    ) -> AnalysisWorkflow:
        captured.append(stale_acquisition.freshness_state)
        resumed.set()
        return workflow

    monkeypatch.setattr(LocalMvpWorkflowStarter, "_drive_acquired", capture_stale)
    starter.resume_stale_cache_background(
        resolved,
        consented,
        publish=lambda _workflow: True,
        commit=lambda _workflow, _packages: True,
        fail=lambda _workflow, _failure: True,
        is_active=lambda: True,
    )

    assert resumed.wait(timeout=2.0)
    assert captured == ["STALE_CACHE_WITH_CONSENT"]


def test_nonretryable_price_failure_does_not_offer_stale_cache(
    monkeypatch: Any,
) -> None:
    custody = synthetic_custody()
    custody.put("synthetic-nonretryable-token", persist_to_os_store=False)
    resolver, _wire = synthetic_resolver(custody)
    intent = RetailPortfolioIntent(
        Decimal("1000"),
        (RetailWeightRow("AAPL", Decimal("1")),),
    )
    resolved = ResolvedPortfolioIntent(
        intent,
        BatchRetailPortfolioResolver(resolver).resolve(intent),
    )
    acquisition = acquire_local_mvp_market_data(
        resolved=resolved,
        resolver=resolver,
        observed_at=datetime.now(UTC),
    )
    starter = LocalMvpWorkflowStarter(
        resolver=resolver,
        attempt_store=MutableExactAttemptStore(),
    )
    starter._remember_acquisition(resolved.resolved_intent_id, acquisition)

    def reject_authentication(**_kwargs: object) -> LocalMvpAcquisition:
        raise ProviderRequestFailure(
            code=FailureCode("PROVIDER_AUTHENTICATION_FAILED"),
            remediation_code=FailureCode("CHECK_PROVIDER_TOKEN"),
            attempts=(
                ProviderCallAttempt(
                    provider_call_id="PROVIDER-CALL-D161-NONRETRYABLE",
                    endpoint_id=ProviderEndpoint.TIINGO_PRICES.value,
                    retry_ordinal=0,
                    retrieval_instant=datetime.now(UTC),
                    success=False,
                    failure_code=FailureCode("PROVIDER_AUTHENTICATION_FAILED"),
                    remediation_code=FailureCode("CHECK_PROVIDER_TOKEN"),
                ),
            ),
        )

    monkeypatch.setattr(
        "equity_risk_engine.application.local_mvp_runtime.acquire_local_mvp_market_data",
        reject_authentication,
    )
    initial = AnalysisWorkflow.create("WORKFLOW-D161-NONRETRYABLE", datetime.now(UTC))

    with pytest.raises(ProviderRequestFailure) as failure:
        starter.start(resolved, initial)
    assert failure.value.code == FailureCode("PROVIDER_AUTHENTICATION_FAILED")


def test_terminal_result_registration_is_atomic_with_late_cancellation(
    m1_007_fixture: dict[str, Any],
) -> None:
    package = sealed_test_package(m1_007_fixture)

    class CommitBoundaryStarter:
        def __init__(self, result: SealedPackage) -> None:
            self.result = result
            self.ready = Event()
            self.release = Event()
            self.done = Event()
            self.committed: bool | None = None

        def start_background(
            self,
            _resolved: ResolvedPortfolioIntent,
            workflow: AnalysisWorkflow,
            *,
            publish: Any,
            commit: Any,
            fail: Any,
            is_active: Any,
        ) -> None:
            del fail, is_active

            def run() -> None:
                driven = workflow
                event_at = workflow.events[-1].event_at
                for ordinal, (state, progress) in enumerate(
                    (
                        (WorkflowState.RESOLVING, 5),
                        (WorkflowState.ACQUIRING, 10),
                        (WorkflowState.SEALING_INPUTS, 25),
                        (WorkflowState.CALCULATING_1D, 35),
                        (WorkflowState.CALCULATING_10D, 45),
                        (WorkflowState.BACKTESTING, 55),
                        (WorkflowState.SEALING_RESULTS, 92),
                    ),
                    start=1,
                ):
                    driven = driven.advance(
                        state,
                        event_at + timedelta(microseconds=ordinal),
                        progress_percent=progress,
                    )
                    assert publish(driven)
                attempt = AttemptRecord.create(
                    self.result.calculation_id,
                    self.result.attempt_id,
                    event_at + timedelta(seconds=1),
                ).transition(
                    AttemptStatus.RUNNING,
                    event_at + timedelta(seconds=2),
                )
                attempt = attempt.transition(
                    self.result.attempt_status,
                    event_at + timedelta(seconds=3),
                )
                completed = driven.add_child_attempt(attempt, sealed=True).advance(
                    WorkflowState.RENDERING,
                    event_at + timedelta(seconds=4),
                    progress_percent=99,
                )
                completed = completed.complete(
                    self.result.attempt_status,
                    (self.result.attempt_id,),
                    event_at + timedelta(seconds=5),
                )
                self.ready.set()
                assert self.release.wait(timeout=2.0)
                self.committed = commit(completed, (self.result,))
                self.done.set()

            Thread(target=run, daemon=True).start()

        def resume_stale_cache_background(
            self,
            _resolved: ResolvedPortfolioIntent,
            _workflow: AnalysisWorkflow,
            *,
            publish: Any,
            commit: Any,
            fail: Any,
            is_active: Any,
        ) -> None:
            del publish, commit, fail, is_active
            raise AssertionError("stale-cache resume is not part of this atomic-commit test")

        def cancel_background(self, _workflow_id: str) -> None:
            return

    def service_with(starter: CommitBoundaryStarter) -> tuple[LocalApplicationService, str]:
        custody = synthetic_custody()
        custody.put("synthetic-atomic-commit-token", persist_to_os_store=False)
        resolver, _wire = synthetic_resolver(custody)
        store = MutableExactAttemptStore()
        clock_values = iter(
            (
                datetime(2026, 8, 16, 12, 0, tzinfo=UTC),
                datetime(2026, 8, 16, 12, 1, tzinfo=UTC),
                datetime(2026, 8, 16, 12, 2, tzinfo=UTC),
            )
        )
        service = LocalApplicationService(
            credential_custody=custody,
            resolver=BatchRetailPortfolioResolver(resolver),
            attempt_reader=store,
            workflow_starter=starter,
            clock=lambda: next(clock_values),
            workflow_id_factory=lambda: "WORKFLOW-D161-ATOMIC",
        )
        intent = RetailPortfolioIntent(
            Decimal("1000"),
            (RetailWeightRow("AAPL", Decimal("1")),),
        )
        resolved = service.resolve_intent(intent)
        return service, resolved.resolved_intent_id

    cancellation_wins = CommitBoundaryStarter(package)
    service, resolved_id = service_with(cancellation_wins)
    started = service.start_workflow(resolved_id)
    assert cancellation_wins.ready.wait(timeout=2.0)
    cancelled = service.cancel_workflow(started.workflow.workflow_id)
    cancellation_wins.release.set()
    assert cancellation_wins.done.wait(timeout=2.0)
    assert cancellation_wins.committed is False
    assert cancelled.workflow.outcome is AttemptStatus.CANCELLED
    assert cancelled.workflow.child_attempts == ()
    with pytest.raises(PersistenceContractError):
        service.read_attempt(package.attempt_id)

    completion_wins = CommitBoundaryStarter(package)
    service, resolved_id = service_with(completion_wins)
    started = service.start_workflow(resolved_id)
    assert completion_wins.ready.wait(timeout=2.0)
    completion_wins.release.set()
    assert completion_wins.done.wait(timeout=2.0)
    assert completion_wins.committed is True
    completed = service.read_workflow(started.workflow.workflow_id)
    assert completed.workflow.outcome is AttemptStatus.COMPLETED
    assert service.read_attempt(package.attempt_id) == package
    with pytest.raises(WorkflowContractError) as terminal:
        service.cancel_workflow(started.workflow.workflow_id)
    assert terminal.value.code == FailureCode("WORKFLOW_TERMINAL")
