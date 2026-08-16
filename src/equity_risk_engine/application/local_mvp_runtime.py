"""Process-local D156 attempt store and synchronous workflow composition."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from threading import RLock
from uuid import uuid4

from equity_risk_engine.acquisition.providers import OpenFigiTiingoResolver
from equity_risk_engine.application.local_mvp_analysis import (
    LocalMvpFullRiskBuild,
    acquire_local_mvp_market_data,
    build_local_mvp_current_risk,
)
from equity_risk_engine.application.vertical_slice import ResolvedPortfolioIntent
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


class LocalMvpWorkflowStarter:
    """Drive one resolved intent through existing M2--M6 boundaries synchronously."""

    __slots__ = ("_attempt_store", "_clock", "_id_factory", "_resolver")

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

    def start(
        self,
        resolved_intent: ResolvedPortfolioIntent,
        workflow: AnalysisWorkflow,
    ) -> AnalysisWorkflow:
        driven = self._advance(workflow, WorkflowState.RESOLVING, 5)
        driven = self._advance(driven, WorkflowState.ACQUIRING, 10)
        acquisition = acquire_local_mvp_market_data(
            resolved=resolved_intent,
            resolver=self._resolver,
            observed_at=self._clock(),
            attempt_id_factory=self._id_factory,
        )
        driven = self._advance(driven, WorkflowState.SEALING_INPUTS, 25)
        driven = self._advance(driven, WorkflowState.CALCULATING_1D, 35)
        driven = self._advance(driven, WorkflowState.CALCULATING_10D, 55)
        risk = build_local_mvp_current_risk(
            resolved=resolved_intent,
            acquisition=acquisition,
            clock=self._clock,
            attempt_id_factory=self._id_factory,
        )
        driven = self._advance(driven, WorkflowState.BACKTESTING, 75)
        if not isinstance(risk, LocalMvpFullRiskBuild):
            driven = self._advance(driven, WorkflowState.SEALING_RESULTS, 92)
            self._attempt_store.add((risk.current,))
            driven = driven.add_child_attempt(risk.current_attempt, sealed=True)
            driven = self._advance(driven, WorkflowState.RENDERING, 99)
            return driven.complete(
                risk.current.attempt_status,
                (risk.current.attempt_id,),
                self._event_at(driven),
            )
        backtest = build_local_mvp_backtest(
            risk,
            clock=self._clock,
            attempt_id_factory=self._id_factory,
        )
        driven = self._advance(driven, WorkflowState.SEALING_RESULTS, 92)
        self._attempt_store.add(backtest.packages)
        driven = driven.add_child_attempt(backtest.evidence_attempt, sealed=True)
        driven = self._advance(driven, WorkflowState.RENDERING, 99)
        outcome = backtest.evidence.attempt_status
        if outcome not in {
            AttemptStatus.COMPLETED,
            AttemptStatus.COMPLETED_WITH_WARNINGS,
            AttemptStatus.PARTIAL,
        }:
            raise ValueError("LOCAL_MVP_RESULT_STATUS_INVALID")
        return driven.complete(
            outcome,
            (backtest.evidence.attempt_id,),
            self._event_at(driven),
        )


__all__ = ["LocalMvpWorkflowStarter", "MutableExactAttemptStore"]
