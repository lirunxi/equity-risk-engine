"""Process-local D161 workflow, attempt, and exact stale-cache composition."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from threading import RLock, Thread
from uuid import uuid4

from equity_risk_engine.acquisition.contracts import (
    FailedAcquisitionAttempt,
    ProviderRequestFailure,
)
from equity_risk_engine.acquisition.freshness import (
    CacheFreshnessError,
    acquisition_security_scope_id,
    build_stale_cache_candidate,
)
from equity_risk_engine.acquisition.providers import OpenFigiTiingoResolver
from equity_risk_engine.application.local_mvp_analysis import (
    LocalMvpAcquisition,
    LocalMvpAcquisitionPlan,
    LocalMvpFullRiskBuild,
    acquire_local_mvp_market_data,
    build_local_mvp_current_risk,
    plan_local_mvp_market_data,
)
from equity_risk_engine.application.vertical_slice import (
    ResolvedPortfolioIntent,
    SafeWorkflowFailure,
    safe_workflow_failure,
)
from equity_risk_engine.application.workflow import AnalysisWorkflow, WorkflowState
from equity_risk_engine.backtesting.local_mvp import build_local_mvp_backtest
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.persistence.contracts import (
    PersistenceContractError,
    SealedPackage,
    validate_sealed_package,
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class MutableExactAttemptStore:
    """Thread-safe process-local package registry with validation on write and read."""

    __slots__ = ("_lock", "_packages")

    def __init__(self) -> None:
        self._packages: dict[str, SealedPackage] = {}
        self._lock = RLock()

    def add(self, packages: Iterable[SealedPackage]) -> None:
        checked = tuple(validate_sealed_package(package) for package in packages)
        if len({package.attempt_id for package in checked}) != len(checked):
            raise PersistenceContractError(
                FailureCode("SEALED_PACKAGE_ATTEMPT_MISMATCH"),
                field="attempt_id",
            )
        with self._lock:
            for package in checked:
                existing = self._packages.get(package.attempt_id)
                if existing is not None and existing != package:
                    raise PersistenceContractError(
                        FailureCode("SEALED_PACKAGE_ATTEMPT_MISMATCH"),
                        field="attempt_id",
                    )
            self._packages.update({package.attempt_id: package for package in checked})

    def read(self, attempt_id: object) -> SealedPackage:
        if type(attempt_id) is not str:
            raise PersistenceContractError(
                FailureCode("SEALED_PACKAGE_ATTEMPT_MISMATCH"),
                field="attempt_id",
            )
        with self._lock:
            package = self._packages.get(attempt_id)
        if package is None:
            raise PersistenceContractError(
                FailureCode("SEALED_PACKAGE_ATTEMPT_MISMATCH"),
                field="attempt_id",
            )
        return validate_sealed_package(package)


class _WorkflowStopped(RuntimeError):
    """Private cooperative stop signal; never crosses the application boundary."""


_PublishWorkflow = Callable[[AnalysisWorkflow], bool]
_CommitWorkflow = Callable[[AnalysisWorkflow, tuple[SealedPackage, ...]], bool]
_FailWorkflow = Callable[[AnalysisWorkflow, SafeWorkflowFailure], bool]
_IsWorkflowActive = Callable[[], bool]


class LocalMvpWorkflowStarter:
    """Drive existing M2--M6 boundaries synchronously or on one local worker."""

    __slots__ = (
        "_attempt_store",
        "_cache",
        "_cache_by_intent",
        "_clock",
        "_id_factory",
        "_lock",
        "_pending_stale",
        "_resolver",
    )

    def __init__(
        self,
        *,
        resolver: OpenFigiTiingoResolver,
        attempt_store: MutableExactAttemptStore,
        clock: Callable[[], datetime] = _utc_now,
        id_factory: Callable[[], str] = lambda: str(uuid4()),
    ) -> None:
        if not callable(clock) or not callable(id_factory):
            raise TypeError("local MVP workflow configuration is invalid")
        self._resolver = resolver
        self._attempt_store = attempt_store
        self._clock = clock
        self._id_factory = id_factory
        self._cache: dict[str, LocalMvpAcquisition] = {}
        self._cache_by_intent: dict[str, LocalMvpAcquisition] = {}
        self._pending_stale: dict[str, LocalMvpAcquisition] = {}
        self._lock = RLock()

    def _event_at(self, workflow: AnalysisWorkflow) -> datetime:
        return max(self._clock(), workflow.events[-1].event_at + timedelta(microseconds=1))

    def _advance(
        self,
        workflow: AnalysisWorkflow,
        state: WorkflowState,
        progress_percent: int,
    ) -> AnalysisWorkflow:
        return workflow.advance(
            state,
            self._event_at(workflow),
            progress_percent=progress_percent,
        )

    @staticmethod
    def _publish(workflow: AnalysisWorkflow, publish: _PublishWorkflow) -> AnalysisWorkflow:
        if not publish(workflow):
            raise _WorkflowStopped
        return workflow

    def _advance_and_publish(
        self,
        workflow: AnalysisWorkflow,
        state: WorkflowState,
        progress_percent: int,
        publish: _PublishWorkflow,
    ) -> AnalysisWorkflow:
        return self._publish(self._advance(workflow, state, progress_percent), publish)

    def _remember_acquisition(
        self,
        resolved_intent_id: str,
        acquisition: LocalMvpAcquisition,
    ) -> None:
        scope_id = acquisition_security_scope_id(acquisition.request)
        with self._lock:
            self._cache[scope_id] = acquisition
            self._cache_by_intent[resolved_intent_id] = acquisition

    def _stale_candidate(
        self,
        *,
        workflow: AnalysisWorkflow,
        plan: LocalMvpAcquisitionPlan,
        failure: ProviderRequestFailure,
    ) -> tuple[AnalysisWorkflow, LocalMvpAcquisition] | None:
        with self._lock:
            cached = self._cache.get(acquisition_security_scope_id(plan.request))
        if cached is None:
            return None
        last_attempt = failure.attempts[-1] if failure.attempts else None
        failed_at = max(
            self._clock(),
            (
                last_attempt.retrieval_instant
                if last_attempt is not None
                else workflow.events[-1].event_at + timedelta(microseconds=1)
            ),
        )
        failed = FailedAcquisitionAttempt(
            acquisition_attempt_id=self._id_factory(),
            request=plan.request,
            retrieval_instant=failed_at,
            failure_code=failure.code,
            remediation_code=failure.remediation_code,
            safe_response_metadata=(
                None if last_attempt is None else last_attempt.safe_response_metadata
            ),
            retry_ordinal=0,
        )
        evaluated_at = max(
            self._clock(),
            failed.retrieval_instant + timedelta(microseconds=1),
            workflow.events[-1].event_at + timedelta(microseconds=1),
        )
        try:
            candidate = build_stale_cache_candidate(
                cached.cache_entry,
                snapshot_payload=cached.snapshot_payload,
                fresh_request=plan.request,
                fresh_failure=failed,
                evaluated_at=evaluated_at,
            )
        except CacheFreshnessError:
            return None
        awaiting = workflow.await_stale_cache(
            candidate,
            evaluated_at,
            progress_percent=15,
        )
        with self._lock:
            self._pending_stale[workflow.workflow_id] = cached
        return awaiting, cached

    def _drive_acquired(
        self,
        resolved_intent: ResolvedPortfolioIntent,
        workflow: AnalysisWorkflow,
        acquisition: LocalMvpAcquisition,
        *,
        publish: _PublishWorkflow,
        commit: _CommitWorkflow,
        is_active: _IsWorkflowActive,
    ) -> AnalysisWorkflow:
        driven = workflow
        if driven.state is WorkflowState.ACQUIRING:
            driven = self._advance_and_publish(
                driven,
                WorkflowState.SEALING_INPUTS,
                25,
                publish,
            )
        driven = self._advance_and_publish(driven, WorkflowState.CALCULATING_1D, 35, publish)
        driven = self._advance_and_publish(driven, WorkflowState.CALCULATING_10D, 45, publish)
        driven = self._advance_and_publish(driven, WorkflowState.BACKTESTING, 55, publish)

        def checkpoint(_complete: int, _total: int) -> None:
            if not is_active():
                raise _WorkflowStopped

        risk = build_local_mvp_current_risk(
            resolved=resolved_intent,
            acquisition=acquisition,
            clock=self._clock,
            attempt_id_factory=self._id_factory,
            backtest_progress=checkpoint,
        )
        if not is_active():
            raise _WorkflowStopped
        if not isinstance(risk, LocalMvpFullRiskBuild):
            driven = self._advance_and_publish(
                driven,
                WorkflowState.SEALING_RESULTS,
                92,
                publish,
            )
            if not is_active():
                raise _WorkflowStopped
            completed = self._advance(
                driven.add_child_attempt(risk.current_attempt, sealed=True),
                WorkflowState.RENDERING,
                99,
            )
            completed = completed.complete(
                risk.current.attempt_status,
                (risk.current.attempt_id,),
                self._event_at(completed),
            )
            if not commit(completed, (risk.current,)):
                raise _WorkflowStopped
            return completed
        backtest = build_local_mvp_backtest(
            risk,
            clock=self._clock,
            attempt_id_factory=self._id_factory,
        )
        driven = self._advance_and_publish(
            driven,
            WorkflowState.SEALING_RESULTS,
            92,
            publish,
        )
        if not is_active():
            raise _WorkflowStopped
        completed = self._advance(
            driven.add_child_attempt(backtest.evidence_attempt, sealed=True),
            WorkflowState.RENDERING,
            99,
        )
        outcome = backtest.evidence.attempt_status
        if outcome not in {
            AttemptStatus.COMPLETED,
            AttemptStatus.COMPLETED_WITH_WARNINGS,
            AttemptStatus.PARTIAL,
        }:
            raise ValueError("LOCAL_MVP_RESULT_STATUS_INVALID")
        completed = completed.complete(
            outcome,
            (backtest.evidence.attempt_id,),
            self._event_at(completed),
        )
        if not commit(completed, backtest.packages):
            raise _WorkflowStopped
        return completed

    def _drive(
        self,
        resolved_intent: ResolvedPortfolioIntent,
        workflow: AnalysisWorkflow,
        *,
        publish: _PublishWorkflow,
        commit: _CommitWorkflow,
        is_active: _IsWorkflowActive,
    ) -> AnalysisWorkflow:
        driven = self._advance_and_publish(workflow, WorkflowState.RESOLVING, 5, publish)
        driven = self._advance_and_publish(driven, WorkflowState.ACQUIRING, 10, publish)
        plan: LocalMvpAcquisitionPlan | None = None
        with self._lock:
            prior = self._cache_by_intent.get(resolved_intent.resolved_intent_id)
        try:
            plan = plan_local_mvp_market_data(
                resolved=resolved_intent,
                resolver=self._resolver,
                observed_at=self._clock(),
                benchmark_resolution=(None if prior is None else prior.benchmark_resolution),
            )
            acquisition = acquire_local_mvp_market_data(
                resolved=resolved_intent,
                resolver=self._resolver,
                observed_at=self._clock(),
                attempt_id_factory=self._id_factory,
                plan=plan,
            )
        except ProviderRequestFailure as failure:
            failure_details = safe_workflow_failure(failure)
            stale = (
                None
                if plan is None or not failure_details.retryable
                else self._stale_candidate(
                    workflow=driven,
                    plan=plan,
                    failure=failure,
                )
            )
            if stale is None:
                raise
            return self._publish(stale[0], publish)
        self._remember_acquisition(resolved_intent.resolved_intent_id, acquisition)
        return self._drive_acquired(
            resolved_intent,
            driven,
            acquisition,
            publish=publish,
            commit=commit,
            is_active=is_active,
        )

    def _run_background(
        self,
        operation: Callable[[_PublishWorkflow], AnalysisWorkflow],
        *,
        initial: AnalysisWorkflow,
        publish: _PublishWorkflow,
        fail: _FailWorkflow,
    ) -> None:
        latest = initial

        def tracking_publish(successor: AnalysisWorkflow) -> bool:
            nonlocal latest
            retained = publish(successor)
            if retained:
                latest = successor
            return retained

        try:
            operation(tracking_publish)
        except _WorkflowStopped:
            return
        except Exception as error:
            try:
                details = safe_workflow_failure(error)
                failed = latest.fail(self._event_at(latest), details.error_code)
                fail(failed, details)
            except (TypeError, ValueError):
                return

    def start_background(
        self,
        resolved_intent: ResolvedPortfolioIntent,
        workflow: AnalysisWorkflow,
        *,
        publish: _PublishWorkflow,
        commit: _CommitWorkflow,
        fail: _FailWorkflow,
        is_active: _IsWorkflowActive,
    ) -> None:
        """Return immediately while one daemon worker publishes immutable successors."""

        Thread(
            target=self._run_background,
            kwargs={
                "operation": lambda tracked_publish: self._drive(
                    resolved_intent,
                    workflow,
                    publish=tracked_publish,
                    commit=commit,
                    is_active=is_active,
                ),
                "initial": workflow,
                "publish": publish,
                "fail": fail,
            },
            name="equity-risk-workflow",
            daemon=True,
        ).start()

    def resume_stale_cache_background(
        self,
        resolved_intent: ResolvedPortfolioIntent,
        workflow: AnalysisWorkflow,
        *,
        publish: _PublishWorkflow,
        commit: _CommitWorkflow,
        fail: _FailWorkflow,
        is_active: _IsWorkflowActive,
    ) -> None:
        """Resume only the exact D114 snapshot to which the workflow consented."""

        with self._lock:
            cached = self._pending_stale.pop(workflow.workflow_id, None)
        if (
            cached is None
            or workflow.stale_cache_consent_snapshot_id != cached.cache_entry.snapshot_id
        ):
            raise ValueError("LOCAL_MVP_STALE_CACHE_CONSENT_MISMATCH")
        stale = replace(cached, freshness_state="STALE_CACHE_WITH_CONSENT")
        Thread(
            target=self._run_background,
            kwargs={
                "operation": lambda tracked_publish: self._drive_acquired(
                    resolved_intent,
                    workflow,
                    stale,
                    publish=tracked_publish,
                    commit=commit,
                    is_active=is_active,
                ),
                "initial": workflow,
                "publish": publish,
                "fail": fail,
            },
            name="equity-risk-stale-workflow",
            daemon=True,
        ).start()

    def cancel_background(self, workflow_id: str) -> None:
        with self._lock:
            self._pending_stale.pop(workflow_id, None)

    def start(
        self,
        resolved_intent: ResolvedPortfolioIntent,
        workflow: AnalysisWorkflow,
    ) -> AnalysisWorkflow:
        """Retain a synchronous adapter for direct deterministic integration tests."""

        latest = workflow

        def retain(successor: AnalysisWorkflow) -> bool:
            nonlocal latest
            latest = successor
            return True

        def commit(successor: AnalysisWorkflow, packages: tuple[SealedPackage, ...]) -> bool:
            self._attempt_store.add(packages)
            return retain(successor)

        return self._drive(
            resolved_intent,
            workflow,
            publish=retain,
            commit=commit,
            is_active=lambda: True,
        )


__all__ = ["LocalMvpWorkflowStarter", "MutableExactAttemptStore"]
