"""Process-local M2 application orchestration behind the loopback API."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from hashlib import sha256
from threading import RLock
from typing import Protocol, cast
from uuid import uuid4

from equity_risk_engine.acquisition.contracts import (
    AcquisitionContractError,
    ProviderRequestFailure,
    ProviderResolutionRecord,
    SecurityResolver,
    require_supported_resolution_record,
    resolve_retail_portfolio,
)
from equity_risk_engine.acquisition.credentials import (
    CredentialConnectionStatus,
    CredentialCustodyError,
)
from equity_risk_engine.acquisition.providers.metadata import ProviderEndpoint
from equity_risk_engine.acquisition.providers.resolver import ResolutionSourceFailure
from equity_risk_engine.application.workflow import (
    AnalysisWorkflow,
    WorkflowContractError,
    WorkflowEvent,
)
from equity_risk_engine.domain.calculation import RunType
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.market_time import to_utc_instant
from equity_risk_engine.domain.portfolio_intent import RetailPortfolioIntent
from equity_risk_engine.domain.quantity_portfolio import QuantityInstrumentType
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.persistence.contracts import (
    SEAL_PATH,
    PersistenceContractError,
    SealedPackage,
    read_sealed_artifact,
    read_sealed_calculation,
    validate_sealed_package,
)

_REPORT_HTML_PATH = "report/report.v1.html"
_JOINED_REPORT_HTML_PATH = "report/report.v2.html"
_REPORT_TEMPLATE_ID = "RETAIL_RISK_REPORT_V1"
_REPORT_DISPLAY_POLICY_ID = "RETAIL_DISPLAY_POLICY_V1"
_PUBLIC_SOURCE_STATUSES = frozenset(
    {
        AttemptStatus.COMPLETED,
        AttemptStatus.COMPLETED_WITH_WARNINGS,
        AttemptStatus.PARTIAL,
    }
)
_REPORT_TERMINAL_STATUSES = frozenset(
    {
        AttemptStatus.COMPLETED,
        AttemptStatus.COMPLETED_WITH_WARNINGS,
        AttemptStatus.FAILED,
        AttemptStatus.CANCELLED,
    }
)


class VerticalSliceError(ValueError):
    """Safe application failure with exact remediation and no external context."""

    __slots__ = ("code", "field", "remediation_code", "retryable")

    def __init__(
        self,
        code: FailureCode,
        *,
        remediation_code: FailureCode,
        field: str,
        retryable: bool,
    ) -> None:
        if type(code) is not FailureCode or type(remediation_code) is not FailureCode:
            raise TypeError("vertical-slice failure codes must be typed")
        if type(field) is not str or not field or type(retryable) is not bool:
            raise TypeError("vertical-slice failure metadata is invalid")
        self.code = code
        self.remediation_code = remediation_code
        self.field = field
        self.retryable = retryable
        super().__init__(f"{code}: application operation failed")


def _error(
    code: str,
    remediation_code: str,
    field: str,
    *,
    retryable: bool = False,
) -> VerticalSliceError:
    return VerticalSliceError(
        FailureCode(code),
        remediation_code=FailureCode(remediation_code),
        field=field,
        retryable=retryable,
    )


def _resolution_payload(record: ProviderResolutionRecord) -> dict[str, object]:
    return {
        "active": record.active,
        "currency": record.currency,
        "effective_from": record.effective_from,
        "effective_to": record.effective_to,
        "exchange": record.exchange,
        "finding_codes": [str(code) for code in record.finding_codes],
        "instrument_type": record.instrument_type.value,
        "lookup_ticker": record.lookup_ticker,
        "provider": record.provider,
        "provider_policy_id": record.provider_policy_id,
        "provider_resolution_id": record.provider_resolution_id,
        "provider_symbol": record.provider_symbol,
        "resolution_policy_version": record.resolution_policy_version,
        "response_digest": record.response_digest,
        "retrieval_instant": record.retrieval_instant,
        "security_id": record.security_id,
        "security_name": record.security_name,
        "source_evidence": [row.canonical_payload() for row in record.source_evidence],
        "source_intent_id": record.source_intent_id,
        "stable_provider_identifier": record.stable_provider_identifier,
        "user_ticker": record.user_ticker,
    }


@dataclass(frozen=True, slots=True, init=False)
class ResolvedPortfolioIntent:
    """One content-addressed retail intent plus exact supported resolution evidence."""

    intent: RetailPortfolioIntent
    resolution_records: tuple[ProviderResolutionRecord, ...]
    resolved_intent_id: str

    def __init__(
        self,
        intent: object,
        resolution_records: object,
    ) -> None:
        if type(intent) is not RetailPortfolioIntent:
            raise _error(
                "RESOLVED_INTENT_INVALID",
                "CORRECT_PORTFOLIO_INTENT",
                "portfolio_intent",
            )
        if isinstance(resolution_records, (str, bytes, bytearray)) or not isinstance(
            resolution_records,
            Iterable,
        ):
            raise _error(
                "RESOLVED_INTENT_INVALID",
                "RETRY_RESOLUTION",
                "resolution_records",
            )
        raw_records = tuple(resolution_records)
        try:
            records = tuple(require_supported_resolution_record(row) for row in raw_records)
        except ValueError:
            raise _error(
                "RESOLVED_INTENT_INVALID",
                "RETRY_RESOLUTION",
                "resolution_records",
            ) from None
        if len(records) != len(intent.holding_rows):
            raise _error(
                "RESOLVED_INTENT_INVALID",
                "RETRY_RESOLUTION",
                "resolution_records",
            )
        policy_keys: set[tuple[str, str, str]] = set()
        security_ids: set[str] = set()
        for source, record in zip(intent.holding_rows, records, strict=True):
            if (
                record.source_intent_id != intent.source_intent_id
                or record.user_ticker != source.entered_ticker
                or record.lookup_ticker != source.lookup_ticker
                or record.instrument_type is not QuantityInstrumentType.EQUITY
                or record.security_id in security_ids
            ):
                raise _error(
                    "RESOLVED_INTENT_INVALID",
                    "CORRECT_OR_RETRY_RESOLUTION",
                    "resolution_records",
                )
            security_ids.add(record.security_id)
            policy_keys.add(
                (
                    record.provider,
                    record.provider_policy_id,
                    record.resolution_policy_version,
                )
            )
        if len(policy_keys) != 1:
            raise _error(
                "RESOLVED_INTENT_PROVIDER_MIXED",
                "RETRY_RESOLUTION",
                "resolution_records",
            )
        object.__setattr__(self, "intent", intent)
        object.__setattr__(self, "resolution_records", records)
        object.__setattr__(
            self,
            "resolved_intent_id",
            canonical_sha256_id(self.canonical_payload()),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "resolution_records": [
                _resolution_payload(record) for record in self.resolution_records
            ],
            "schema_version": "RESOLVED_PORTFOLIO_INTENT_V1",
            "source_intent_id": self.intent.source_intent_id,
        }


class PortfolioResolutionPort(Protocol):
    """Application-owned port for complete supported retail resolution."""

    def resolve(self, intent: RetailPortfolioIntent) -> tuple[ProviderResolutionRecord, ...]: ...


class ProviderNeutralPortfolioResolver:
    """Adapt the accepted provider-neutral row resolver to the application port."""

    __slots__ = ("_resolver",)

    def __init__(self, resolver: SecurityResolver) -> None:
        self._resolver = resolver

    def resolve(self, intent: RetailPortfolioIntent) -> tuple[ProviderResolutionRecord, ...]:
        return resolve_retail_portfolio(intent, self._resolver)


class WorkflowStartPort(Protocol):
    """Optional driver that advances a newly created workflow without changing APIs."""

    def start(
        self,
        resolved_intent: ResolvedPortfolioIntent,
        workflow: AnalysisWorkflow,
    ) -> AnalysisWorkflow: ...


class BackgroundWorkflowStartPort(Protocol):
    """Optional production driver that publishes immutable successors asynchronously."""

    def start_background(
        self,
        resolved_intent: ResolvedPortfolioIntent,
        workflow: AnalysisWorkflow,
        *,
        publish: Callable[[AnalysisWorkflow], bool],
        commit: Callable[[AnalysisWorkflow, tuple[SealedPackage, ...]], bool],
        fail: Callable[[AnalysisWorkflow, SafeWorkflowFailure], bool],
        is_active: Callable[[], bool],
    ) -> None: ...

    def resume_stale_cache_background(
        self,
        resolved_intent: ResolvedPortfolioIntent,
        workflow: AnalysisWorkflow,
        *,
        publish: Callable[[AnalysisWorkflow], bool],
        commit: Callable[[AnalysisWorkflow, tuple[SealedPackage, ...]], bool],
        fail: Callable[[AnalysisWorkflow, SafeWorkflowFailure], bool],
        is_active: Callable[[], bool],
    ) -> None: ...

    def cancel_background(self, workflow_id: str) -> None: ...


class PendingWorkflowStarter:
    """Default M2 driver: retain a valid pending workflow until later work is wired."""

    __slots__ = ()

    def start(
        self,
        resolved_intent: ResolvedPortfolioIntent,
        workflow: AnalysisWorkflow,
    ) -> AnalysisWorkflow:
        del resolved_intent
        return workflow


class CredentialCustodyPort(Protocol):
    def status(self) -> CredentialConnectionStatus: ...

    def put(
        self,
        token: object,
        *,
        persist_to_os_store: bool,
    ) -> CredentialConnectionStatus: ...

    def delete(self) -> CredentialConnectionStatus: ...


class ExactAttemptReadPort(Protocol):
    def read(self, attempt_id: object) -> SealedPackage: ...


class DashboardProjectionPort(Protocol):
    """Presentation-owned exact sealed-attempt projection boundary."""

    def project(self, package: SealedPackage) -> object: ...


class ReportRenderPort(Protocol):
    """Reporting-owned synchronous derivation boundary."""

    def render(self, source_package: SealedPackage) -> SealedPackage: ...


class ReportOutputValidationPort(Protocol):
    """Optional additive validator for a report profile selected by exact run type."""

    def validate_output(
        self,
        source_package: SealedPackage,
        report_package: SealedPackage,
    ) -> tuple[str, bytes]: ...


class ExactDashboardProjectorDispatcher:
    """Dispatch V1/V2 only from the exact sealed source calculation identity."""

    __slots__ = ("_joined", "_retail")

    def __init__(self, *, retail: DashboardProjectionPort, joined: DashboardProjectionPort) -> None:
        if not callable(getattr(retail, "project", None)) or not callable(
            getattr(joined, "project", None)
        ):
            raise TypeError("dashboard dispatcher ports are invalid")
        self._retail = retail
        self._joined = joined

    def project(self, package: SealedPackage) -> object:
        try:
            checked = validate_sealed_package(package)
            run_type = read_sealed_calculation(checked).run_type
        except PersistenceContractError:
            raise _error(
                "DASHBOARD_PROJECTION_NOT_AVAILABLE",
                "SELECT_VALID_SEALED_ATTEMPT",
                "attempt_id",
            ) from None
        if run_type is RunType.DAILY_RISK:
            return self._retail.project(checked)
        if run_type is RunType.BACKTEST_EVIDENCE:
            return self._joined.project(checked)
        raise _error(
            "DASHBOARD_PROJECTION_NOT_AVAILABLE",
            "SELECT_VALID_SEALED_ATTEMPT",
            "attempt_id",
        )


class ExactReportRendererDispatcher:
    """Select and validate the immutable report profile by exact source run type."""

    __slots__ = ("_joined", "_retail")

    def __init__(self, *, retail: ReportRenderPort, joined: ReportRenderPort) -> None:
        if not callable(getattr(retail, "render", None)) or not callable(
            getattr(joined, "render", None)
        ):
            raise TypeError("report dispatcher ports are invalid")
        self._retail = retail
        self._joined = joined

    @staticmethod
    def _run_type(package: SealedPackage) -> RunType:
        try:
            return read_sealed_calculation(validate_sealed_package(package)).run_type
        except PersistenceContractError:
            raise _error(
                "REPORT_RENDER_FAILED",
                "RETRY_REPORT_RENDER",
                "attempt_id",
                retryable=True,
            ) from None

    def render(self, source_package: SealedPackage) -> SealedPackage:
        run_type = self._run_type(source_package)
        if run_type is RunType.DAILY_RISK:
            return self._retail.render(source_package)
        if run_type is RunType.BACKTEST_EVIDENCE:
            return self._joined.render(source_package)
        raise _error(
            "REPORT_RENDER_NOT_AVAILABLE",
            "SELECT_VALID_SEALED_ATTEMPT",
            "attempt_id",
        )

    def validate_output(
        self,
        source_package: SealedPackage,
        report_package: SealedPackage,
    ) -> tuple[str, bytes]:
        run_type = self._run_type(source_package)
        if run_type is RunType.DAILY_RISK:
            from equity_risk_engine.reporting.retail_report import (
                validate_retail_report_package,
            )

            return _REPORT_HTML_PATH, validate_retail_report_package(
                report_package, source_package
            ).html
        if run_type is RunType.BACKTEST_EVIDENCE:
            validator = getattr(self._joined, "validate_output", None)
            if not callable(validator):
                raise _error(
                    "REPORT_RENDER_OUTPUT_INVALID",
                    "RETRY_REPORT_RENDER",
                    "report_attempt_id",
                    retryable=True,
                )
            path, content = validator(source_package, report_package)
            if path != _JOINED_REPORT_HTML_PATH or type(content) is not bytes:
                raise _error(
                    "REPORT_RENDER_OUTPUT_INVALID",
                    "RETRY_REPORT_RENDER",
                    "report_attempt_id",
                    retryable=True,
                )
            return path, content
        raise _error(
            "REPORT_RENDER_OUTPUT_INVALID",
            "RETRY_REPORT_RENDER",
            "report_attempt_id",
            retryable=True,
        )


@dataclass(frozen=True, slots=True)
class ReportRuntimeRecord:
    """One process-registered report attempt with no exposed filesystem path."""

    source_attempt_id: str
    report_package: SealedPackage
    content: bytes | None
    content_path: str = _REPORT_HTML_PATH

    @property
    def report_calculation_id(self) -> str:
        return self.report_package.calculation_id

    @property
    def report_attempt_id(self) -> str:
        return self.report_package.attempt_id

    @property
    def status(self) -> AttemptStatus:
        return self.report_package.attempt_status

    @property
    def failure_code(self) -> FailureCode | None:
        return self.report_package.result_envelope.failure_code


@dataclass(frozen=True, slots=True)
class SafeWorkflowFailure:
    """Redacted terminal failure retained for an asynchronous workflow response."""

    error_code: FailureCode
    remediation_code: FailureCode
    field: str
    retryable: bool

    def __post_init__(self) -> None:
        if (
            type(self.error_code) is not FailureCode
            or type(self.remediation_code) is not FailureCode
            or type(self.field) is not str
            or not self.field
            or len(self.field) > 100
            or type(self.retryable) is not bool
            or any(
                token in self.field.lower()
                for token in ("token", "secret", "password", "authorization")
            )
        ):
            raise TypeError("safe workflow failure metadata is invalid")


_PROVIDER_STAGE_FIELDS = {
    ProviderEndpoint.OPENFIGI_MAPPING.value: "provider.openfigi_mapping",
    ProviderEndpoint.TIINGO_CATALOG.value: "provider.tiingo_catalog",
    ProviderEndpoint.TIINGO_METADATA.value: "provider.tiingo_metadata",
    ProviderEndpoint.TIINGO_PRICES.value: "provider.tiingo_prices",
}


def safe_provider_failure(
    error: ProviderRequestFailure | ResolutionSourceFailure,
) -> SafeWorkflowFailure:
    """Project typed provider evidence to the closed D160 safe failure categories."""

    attempts = error.attempts
    terminal = next((attempt for attempt in reversed(attempts) if not attempt.success), None)
    if terminal is None or terminal.failure_code is None:
        if isinstance(error, ProviderRequestFailure):
            return SafeWorkflowFailure(
                error.code,
                error.remediation_code,
                "provider_connection",
                error.code not in {FailureCode("PROVIDER_REQUEST_INVALID")},
            )
        return SafeWorkflowFailure(
            FailureCode("RESOLUTION_SOURCE_UNAVAILABLE"),
            FailureCode("RETRY_RESOLUTION"),
            "resolution_source",
            True,
        )

    terminal_code = str(terminal.failure_code)
    source_code = terminal_code
    if terminal_code == "PROVIDER_RETRY_EXHAUSTED":
        prior = next(
            (
                attempt
                for attempt in reversed(attempts)
                if not attempt.success
                and attempt.endpoint_id == terminal.endpoint_id
                and attempt.failure_code is not None
                and str(attempt.failure_code) != "PROVIDER_RETRY_EXHAUSTED"
            ),
            None,
        )
        if prior is not None and prior.failure_code is not None:
            source_code = str(prior.failure_code)

    field = _PROVIDER_STAGE_FIELDS.get(terminal.endpoint_id, "provider_connection")
    if source_code == "PROVIDER_AUTHENTICATION_FAILED" and terminal.endpoint_id in {
        ProviderEndpoint.TIINGO_METADATA.value,
        ProviderEndpoint.TIINGO_PRICES.value,
    }:
        values = ("PROVIDER_AUTHENTICATION_FAILED", "CHECK_PROVIDER_TOKEN", False)
    elif source_code == "PROVIDER_AUTHENTICATION_FAILED":
        values = ("PROVIDER_UNAVAILABLE", "RETRY_LATER_OR_CONTACT_PROVIDER", False)
    elif source_code == "PROVIDER_RATE_LIMITED":
        values = ("PROVIDER_RATE_LIMITED", "RETRY_AFTER_PROVIDER_WINDOW", True)
    elif source_code == "PROVIDER_TLS_FAILED":
        values = ("PROVIDER_TLS_FAILED", "VERIFY_SYSTEM_TIME_AND_TRUST_STORE", False)
    elif source_code in {
        "PROVIDER_CONNECT_TIMEOUT",
        "PROVIDER_CONNECTION_FAILED",
        "PROVIDER_READ_TIMEOUT",
    }:
        values = ("PROVIDER_NETWORK_UNAVAILABLE", "CHECK_NETWORK_AND_RETRY", True)
    elif source_code in {
        "PROVIDER_REDIRECT_REJECTED",
        "PROVIDER_RESPONSE_MALFORMED",
        "PROVIDER_RESPONSE_OVERSIZED",
        "PROVIDER_RESPONSE_ROWS_EXCEEDED",
    }:
        values = ("PROVIDER_RESPONSE_INVALID", "CHECK_FOR_APPLICATION_UPDATE", False)
    elif source_code in {"PROVIDER_HTTP_ERROR", "PROVIDER_RETRY_EXHAUSTED"}:
        values = (
            "PROVIDER_UNAVAILABLE",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
            terminal_code == "PROVIDER_RETRY_EXHAUSTED",
        )
    else:
        values = ("RESOLUTION_SOURCE_UNAVAILABLE", "RETRY_RESOLUTION", True)
    return SafeWorkflowFailure(
        FailureCode(values[0]),
        FailureCode(values[1]),
        field,
        values[2],
    )


def safe_workflow_failure(error: Exception) -> SafeWorkflowFailure:
    """Retain only stable safe failure metadata from a background exception."""

    if isinstance(error, (ProviderRequestFailure, ResolutionSourceFailure)):
        return safe_provider_failure(error)
    if isinstance(error, VerticalSliceError):
        return SafeWorkflowFailure(
            error.code,
            error.remediation_code,
            error.field,
            error.retryable,
        )
    if isinstance(error, AcquisitionContractError):
        return SafeWorkflowFailure(
            error.code,
            FailureCode("RETRY_RESOLUTION"),
            error.field,
            True,
        )
    return SafeWorkflowFailure(
        FailureCode("WORKFLOW_START_FAILED"),
        FailureCode("RETRY_WORKFLOW"),
        "workflow",
        True,
    )


@dataclass(frozen=True, slots=True)
class WorkflowRuntimeRecord:
    """Process-local non-financial workflow metadata and immutable trace."""

    resolved_intent_id: str
    retry_of_workflow_id: str | None
    workflow: AnalysisWorkflow
    terminal_failure: SafeWorkflowFailure | None = None

    def __post_init__(self) -> None:
        if self.terminal_failure is not None and (
            self.workflow.outcome is not AttemptStatus.FAILED
            or self.workflow.outcome_code != self.terminal_failure.error_code
        ):
            raise TypeError("terminal workflow failure does not match workflow outcome")


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _workflow_id() -> str:
    return f"WORKFLOW-{uuid4()}"


def _valid_driver_result(
    initial: AnalysisWorkflow,
    driven: AnalysisWorkflow,
) -> bool:
    return (
        type(driven) is AnalysisWorkflow
        and driven.workflow_id == initial.workflow_id
        and driven.events[: len(initial.events)] == initial.events
        and driven.child_attempts[: len(initial.child_attempts)] == initial.child_attempts
    )


class LocalApplicationService:
    """Thread-safe process-local service consumed only by loopback HTTP translation."""

    __slots__ = (
        "_attempt_reader",
        "_clock",
        "_credential_custody",
        "_dashboard_projector",
        "_id_factory",
        "_lock",
        "_report_calculation_by_source",
        "_report_renderer",
        "_reports",
        "_resolved",
        "_resolver",
        "_starter",
        "_workflows",
    )

    def __init__(
        self,
        *,
        credential_custody: CredentialCustodyPort,
        resolver: PortfolioResolutionPort,
        attempt_reader: ExactAttemptReadPort,
        workflow_starter: WorkflowStartPort | BackgroundWorkflowStartPort | None = None,
        dashboard_projector: DashboardProjectionPort | None = None,
        report_renderer: ReportRenderPort | None = None,
        clock: Callable[[], datetime] = _utc_now,
        workflow_id_factory: Callable[[], str] = _workflow_id,
    ) -> None:
        if not all(
            callable(value)
            for value in (
                credential_custody.status,
                credential_custody.put,
                credential_custody.delete,
                resolver.resolve,
                attempt_reader.read,
                clock,
                workflow_id_factory,
            )
        ):
            raise TypeError("local application service ports are invalid")
        if dashboard_projector is not None and not callable(
            getattr(dashboard_projector, "project", None)
        ):
            raise TypeError("dashboard projection port is invalid")
        if report_renderer is not None and (
            dashboard_projector is None or not callable(getattr(report_renderer, "render", None))
        ):
            raise TypeError("report render port is invalid")
        self._credential_custody = credential_custody
        self._resolver = resolver
        self._attempt_reader = attempt_reader
        self._starter = workflow_starter or PendingWorkflowStarter()
        self._dashboard_projector = dashboard_projector
        self._report_renderer = report_renderer
        self._clock = clock
        self._id_factory = workflow_id_factory
        self._resolved: dict[str, ResolvedPortfolioIntent] = {}
        self._workflows: dict[str, WorkflowRuntimeRecord] = {}
        self._reports: dict[str, ReportRuntimeRecord] = {}
        self._report_calculation_by_source: dict[str, str] = {}
        self._lock = RLock()

    def credential_status(self) -> CredentialConnectionStatus:
        return self._credential_custody.status()

    def put_credential(
        self,
        credential: object,
        *,
        persist_to_os_store: bool,
    ) -> CredentialConnectionStatus:
        return self._credential_custody.put(
            credential,
            persist_to_os_store=persist_to_os_store,
        )

    def delete_credential(self) -> CredentialConnectionStatus:
        return self._credential_custody.delete()

    @staticmethod
    def validate_intent(
        portfolio_amount: object,
        holdings: Iterable[tuple[object, object]],
    ) -> RetailPortfolioIntent:
        from equity_risk_engine.domain.portfolio_intent import RetailWeightRow

        return RetailPortfolioIntent(
            portfolio_amount,
            tuple(RetailWeightRow(ticker, weight) for ticker, weight in holdings),
        )

    def resolve_intent(self, intent: RetailPortfolioIntent) -> ResolvedPortfolioIntent:
        records = self._resolver.resolve(intent)
        resolved = ResolvedPortfolioIntent(intent, records)
        with self._lock:
            current = self._resolved.get(resolved.resolved_intent_id)
            if current is not None and current != resolved:
                raise _error(
                    "RESOLVED_INTENT_ID_COLLISION",
                    "RESTART_APPLICATION",
                    "resolved_intent_id",
                )
            self._resolved[resolved.resolved_intent_id] = resolved
        return resolved

    def read_resolved_intent(self, resolved_intent_id: object) -> ResolvedPortfolioIntent:
        if type(resolved_intent_id) is not str:
            raise _error(
                "RESOLVED_INTENT_NOT_FOUND",
                "RESOLVE_PORTFOLIO_INTENT",
                "resolved_intent_id",
            )
        with self._lock:
            resolved = self._resolved.get(resolved_intent_id)
        if resolved is None:
            raise _error(
                "RESOLVED_INTENT_NOT_FOUND",
                "RESOLVE_PORTFOLIO_INTENT",
                "resolved_intent_id",
            )
        return resolved

    def _workflow_is_active(self, workflow_id: str) -> bool:
        with self._lock:
            record = self._workflows.get(workflow_id)
            return record is not None and not record.workflow.is_terminal

    def _publish_background_successor(self, workflow: AnalysisWorkflow) -> bool:
        """Atomically retain one valid successor or stop a cancelled/terminal worker."""

        with self._lock:
            current = self._workflows.get(workflow.workflow_id)
            if current is None or current.workflow.is_terminal:
                return False
            previous = current.workflow
            if (
                workflow == previous
                or workflow.events[: len(previous.events)] != previous.events
                or workflow.child_attempts[: len(previous.child_attempts)]
                != previous.child_attempts
            ):
                return False
            self._workflows[workflow.workflow_id] = replace(current, workflow=workflow)
        return True

    def _publish_background_failure(
        self,
        workflow: AnalysisWorkflow,
        failure: SafeWorkflowFailure,
    ) -> bool:
        """Atomically retain one terminal workflow and its redacted failure details."""

        if (
            not workflow.is_terminal
            or workflow.outcome is not AttemptStatus.FAILED
            or workflow.outcome_code != failure.error_code
        ):
            return False
        with self._lock:
            current = self._workflows.get(workflow.workflow_id)
            if current is None or current.workflow.is_terminal:
                return False
            previous = current.workflow
            if (
                workflow.events[: len(previous.events)] != previous.events
                or workflow.child_attempts[: len(previous.child_attempts)]
                != previous.child_attempts
            ):
                return False
            self._workflows[workflow.workflow_id] = replace(
                current,
                workflow=workflow,
                terminal_failure=failure,
            )
        return True

    def _commit_background_result(
        self,
        workflow: AnalysisWorkflow,
        packages: tuple[SealedPackage, ...],
    ) -> bool:
        """Atomically register packages and publish their one terminal workflow."""

        if (
            not workflow.is_terminal
            or workflow.outcome not in _PUBLIC_SOURCE_STATUSES
            or not packages
            or set(workflow.result_attempt_ids) - {package.attempt_id for package in packages}
        ):
            return False
        add = getattr(self._attempt_reader, "add", None)
        if not callable(add):
            raise _error(
                "WORKFLOW_DRIVER_INVALID",
                "RESTART_APPLICATION",
                "attempt_registry",
            )
        with self._lock:
            current = self._workflows.get(workflow.workflow_id)
            if current is None or current.workflow.is_terminal:
                return False
            previous = current.workflow
            if (
                workflow.events[: len(previous.events)] != previous.events
                or workflow.child_attempts[: len(previous.child_attempts)]
                != previous.child_attempts
            ):
                return False
            add(packages)
            self._workflows[workflow.workflow_id] = replace(current, workflow=workflow)
        return True

    def start_workflow(
        self,
        resolved_intent_id: object,
        *,
        retry_of_workflow_id: object = None,
    ) -> WorkflowRuntimeRecord:
        resolved = self.read_resolved_intent(resolved_intent_id)
        checked_retry: str | None
        if retry_of_workflow_id is None:
            checked_retry = None
        elif type(retry_of_workflow_id) is str:
            checked_retry = retry_of_workflow_id
        else:
            raise _error(
                "WORKFLOW_RETRY_INVALID",
                "START_NEW_WORKFLOW",
                "retry_of_workflow_id",
            )
        if checked_retry is not None:
            prior = self.read_workflow(checked_retry)
            if (
                prior.resolved_intent_id != resolved.resolved_intent_id
                or prior.workflow.outcome not in {AttemptStatus.FAILED, AttemptStatus.CANCELLED}
            ):
                raise _error(
                    "WORKFLOW_RETRY_INVALID",
                    "START_NEW_WORKFLOW",
                    "retry_of_workflow_id",
                )
        workflow_id = self._id_factory()
        if type(workflow_id) is not str:
            raise _error(
                "WORKFLOW_ID_INVALID",
                "RESTART_APPLICATION",
                "workflow_id",
            )
        try:
            created_at = to_utc_instant(self._clock())
            initial = AnalysisWorkflow.create(workflow_id, created_at, progress_percent=0)
            background = getattr(self._starter, "start_background", None)
            if callable(background):
                initial_record = WorkflowRuntimeRecord(
                    resolved_intent_id=resolved.resolved_intent_id,
                    retry_of_workflow_id=checked_retry,
                    workflow=initial,
                )
                with self._lock:
                    if workflow_id in self._workflows:
                        raise _error(
                            "WORKFLOW_ID_DUPLICATE",
                            "RETRY_WORKFLOW",
                            "workflow_id",
                            retryable=True,
                        )
                    self._workflows[workflow_id] = initial_record
                cast(BackgroundWorkflowStartPort, self._starter).start_background(
                    resolved,
                    initial,
                    publish=self._publish_background_successor,
                    commit=self._commit_background_result,
                    fail=self._publish_background_failure,
                    is_active=lambda: self._workflow_is_active(workflow_id),
                )
                return self.read_workflow(workflow_id)
            driven = cast(WorkflowStartPort, self._starter).start(resolved, initial)
        except (
            VerticalSliceError,
            ProviderRequestFailure,
            AcquisitionContractError,
            CredentialCustodyError,
            WorkflowContractError,
        ):
            raise
        except (TypeError, ValueError):
            raise _error(
                "WORKFLOW_START_FAILED",
                "RETRY_WORKFLOW",
                "workflow",
                retryable=True,
            ) from None
        if not _valid_driver_result(initial, driven):
            raise _error(
                "WORKFLOW_DRIVER_INVALID",
                "RESTART_APPLICATION",
                "workflow",
            )
        record = WorkflowRuntimeRecord(
            resolved_intent_id=resolved.resolved_intent_id,
            retry_of_workflow_id=checked_retry,
            workflow=driven,
        )
        with self._lock:
            if workflow_id in self._workflows:
                raise _error(
                    "WORKFLOW_ID_DUPLICATE",
                    "RETRY_WORKFLOW",
                    "workflow_id",
                    retryable=True,
                )
            self._workflows[workflow_id] = record
        return record

    def read_workflow(self, workflow_id: object) -> WorkflowRuntimeRecord:
        if type(workflow_id) is not str:
            raise _error(
                "WORKFLOW_NOT_FOUND",
                "START_NEW_WORKFLOW",
                "workflow_id",
            )
        with self._lock:
            record = self._workflows.get(workflow_id)
        if record is None:
            raise _error(
                "WORKFLOW_NOT_FOUND",
                "START_NEW_WORKFLOW",
                "workflow_id",
            )
        return record

    def record_workflow_successor(self, workflow: object) -> WorkflowRuntimeRecord:
        """Accept one immutable externally driven successor without rewriting its past."""

        if type(workflow) is not AnalysisWorkflow:
            raise _error(
                "WORKFLOW_SUCCESSOR_INVALID",
                "RETRY_WORKFLOW",
                "workflow",
            )
        with self._lock:
            current = self._workflows.get(workflow.workflow_id)
            if current is None or current.workflow.is_terminal:
                raise _error(
                    "WORKFLOW_SUCCESSOR_INVALID",
                    "RETRY_WORKFLOW",
                    "workflow",
                )
            previous = current.workflow
            if (
                workflow == previous
                or workflow.events[: len(previous.events)] != previous.events
                or workflow.child_attempts[: len(previous.child_attempts)]
                != previous.child_attempts
            ):
                raise _error(
                    "WORKFLOW_SUCCESSOR_INVALID",
                    "RETRY_WORKFLOW",
                    "workflow",
                )
            updated = replace(current, workflow=workflow)
            self._workflows[workflow.workflow_id] = updated
        return updated

    def workflow_events(
        self,
        workflow_id: object,
        *,
        after_sequence: int = -1,
    ) -> tuple[WorkflowEvent, ...]:
        if type(after_sequence) is not int or after_sequence < -1:
            raise _error(
                "WORKFLOW_EVENT_CURSOR_INVALID",
                "RECONNECT_WORKFLOW_EVENTS",
                "last_event_id",
            )
        events = self.read_workflow(workflow_id).workflow.events
        return tuple(event for event in events if event.sequence_number > after_sequence)

    def use_stale_cache(
        self,
        workflow_id: object,
        snapshot_id: object,
    ) -> WorkflowRuntimeRecord:
        if type(workflow_id) is not str or type(snapshot_id) is not str:
            raise _error(
                "STALE_CACHE_CONSENT_INVALID",
                "RETRY_ACQUISITION",
                "snapshot_id",
            )
        with self._lock:
            record = self._workflows.get(workflow_id)
            if record is None:
                raise _error(
                    "WORKFLOW_NOT_FOUND",
                    "START_NEW_WORKFLOW",
                    "workflow_id",
                )
            candidate = record.workflow.pending_stale_candidate
            if candidate is None or candidate.snapshot_id != snapshot_id:
                raise _error(
                    "STALE_CACHE_CONSENT_INVALID",
                    "RETRY_ACQUISITION",
                    "snapshot_id",
                )
            updated_workflow = record.workflow.use_stale_cache(candidate, self._clock())
            updated = replace(record, workflow=updated_workflow)
            self._workflows[workflow_id] = updated
        resume = getattr(self._starter, "resume_stale_cache_background", None)
        if callable(resume):
            resolved = self.read_resolved_intent(updated.resolved_intent_id)
            cast(BackgroundWorkflowStartPort, self._starter).resume_stale_cache_background(
                resolved,
                updated.workflow,
                publish=self._publish_background_successor,
                commit=self._commit_background_result,
                fail=self._publish_background_failure,
                is_active=lambda: self._workflow_is_active(workflow_id),
            )
        return updated

    def cancel_workflow(self, workflow_id: object) -> WorkflowRuntimeRecord:
        if type(workflow_id) is not str:
            raise _error(
                "WORKFLOW_NOT_FOUND",
                "START_NEW_WORKFLOW",
                "workflow_id",
            )
        with self._lock:
            record = self._workflows.get(workflow_id)
            if record is None:
                raise _error(
                    "WORKFLOW_NOT_FOUND",
                    "START_NEW_WORKFLOW",
                    "workflow_id",
                )
            cancelled = record.workflow.cancel(
                self._clock(),
                FailureCode("USER_CANCELLED"),
            )
            updated = replace(record, workflow=cancelled)
            self._workflows[workflow_id] = updated
        cancel = getattr(self._starter, "cancel_background", None)
        if callable(cancel):
            cast(BackgroundWorkflowStartPort, self._starter).cancel_background(workflow_id)
        return updated

    def read_attempt(self, attempt_id: object) -> SealedPackage:
        # Share the workflow commit lock so no API read can interleave between exact
        # package registration and terminal workflow publication.
        with self._lock:
            return self._attempt_reader.read(attempt_id)

    def read_dashboard(self, attempt_id: object) -> object:
        package = self.read_attempt(attempt_id)
        if self._dashboard_projector is None:
            raise _error(
                "DASHBOARD_PROJECTION_NOT_AVAILABLE",
                "WAIT_FOR_DASHBOARD_CAPABILITY",
                "attempt_id",
            )
        try:
            return self._dashboard_projector.project(package)
        except (PersistenceContractError, ValueError):
            raise _error(
                "DASHBOARD_PROJECTION_NOT_AVAILABLE",
                "SELECT_VALID_SEALED_ATTEMPT",
                "attempt_id",
            ) from None

    def _report_record(
        self,
        source_package: SealedPackage,
        report_package: object,
    ) -> ReportRuntimeRecord:
        try:
            source = validate_sealed_package(source_package)
            report = validate_sealed_package(report_package)
            source_calculation = read_sealed_calculation(source)
            report_calculation = read_sealed_calculation(report)
            parameters = json.loads(report_calculation.calculation_parameters_json)
            output_validator = getattr(self._report_renderer, "validate_output", None)
            source_run_type = source_calculation.run_type
            if source_run_type is RunType.BACKTEST_EVIDENCE and callable(output_validator):
                # The joined V2 renderer either returns one completely validated,
                # downloadable report or raises.  Accepting an arbitrary sealed
                # failed package here would bypass its dual-source validator.
                if report.attempt_status not in {
                    AttemptStatus.COMPLETED,
                    AttemptStatus.COMPLETED_WITH_WARNINGS,
                }:
                    raise ValueError("report status mismatch")
                content_path, content = output_validator(source, report)
                return ReportRuntimeRecord(
                    source_attempt_id=source.attempt_id,
                    report_package=report,
                    content=content,
                    content_path=content_path,
                )
            source_seal_hash = (
                f"sha256-{sha256(read_sealed_artifact(source, SEAL_PATH)).hexdigest()}"
            )
            if (
                source.attempt_status not in _PUBLIC_SOURCE_STATUSES
                or report.attempt_status not in _REPORT_TERMINAL_STATUSES
                or report.calculation_id == source.calculation_id
                or report.attempt_id == source.attempt_id
                or report_calculation.run_type is not RunType.REPORT_RENDER
                or report_calculation.as_of_timestamp != source_calculation.as_of_timestamp
                or parameters.get("source_calculation_id") != source.calculation_id
                or parameters.get("source_attempt_id") != source.attempt_id
                or parameters.get("source_checksum_manifest_hash") != source.checksum_manifest_hash
                or parameters.get("source_seal_hash") != source_seal_hash
                or parameters.get("template_id") != _REPORT_TEMPLATE_ID
                or parameters.get("display_policy_id") != _REPORT_DISPLAY_POLICY_ID
                or type(parameters.get("dependency_lock_id")) is not str
                or not parameters["dependency_lock_id"]
                or type(parameters.get("numerical_execution_profile_id")) is not str
                or not parameters["numerical_execution_profile_id"]
            ):
                raise ValueError("report identity mismatch")
            downloadable = report.attempt_status in {
                AttemptStatus.COMPLETED,
                AttemptStatus.COMPLETED_WITH_WARNINGS,
            }
            if downloadable:
                from equity_risk_engine.reporting.retail_report import (
                    validate_retail_report_package,
                )

                content = validate_retail_report_package(report, source).html
            else:
                content = None
                if any(file.relative_path == _REPORT_HTML_PATH for file in report.files):
                    raise ValueError("failed report contains content")
            return ReportRuntimeRecord(
                source_attempt_id=source.attempt_id,
                report_package=report,
                content=content,
                content_path=_REPORT_HTML_PATH,
            )
        except (PersistenceContractError, UnicodeDecodeError, ValueError):
            raise _error(
                "REPORT_RENDER_OUTPUT_INVALID",
                "RETRY_REPORT_RENDER",
                "report_attempt_id",
                retryable=True,
            ) from None

    def render_report(self, attempt_id: object) -> ReportRuntimeRecord:
        source = self.read_attempt(attempt_id)
        if self._report_renderer is None:
            raise _error(
                "REPORT_RENDER_NOT_AVAILABLE",
                "WAIT_FOR_REPORT_CAPABILITY",
                "attempt_id",
            )
        self.read_dashboard(attempt_id)
        try:
            rendered = self._report_renderer.render(source)
        except VerticalSliceError:
            raise
        except (PersistenceContractError, ValueError):
            raise _error(
                "REPORT_RENDER_FAILED",
                "RETRY_REPORT_RENDER",
                "attempt_id",
                retryable=True,
            ) from None
        record = self._report_record(source, rendered)
        with self._lock:
            prior_calculation = self._report_calculation_by_source.get(source.attempt_id)
            if record.report_attempt_id in self._reports or (
                prior_calculation is not None and prior_calculation != record.report_calculation_id
            ):
                raise _error(
                    "REPORT_RENDER_IDENTITY_MISMATCH",
                    "RETRY_REPORT_RENDER",
                    "report_attempt_id",
                    retryable=True,
                )
            self._reports[record.report_attempt_id] = record
            self._report_calculation_by_source[source.attempt_id] = record.report_calculation_id
        return record

    def read_report_content(self, report_attempt_id: object) -> bytes:
        if self._report_renderer is None:
            raise _error(
                "REPORT_RENDER_NOT_AVAILABLE",
                "WAIT_FOR_REPORT_CAPABILITY",
                "report_attempt_id",
            )
        if type(report_attempt_id) is not str:
            raise _error(
                "REPORT_ATTEMPT_NOT_FOUND",
                "RENDER_REPORT",
                "report_attempt_id",
            )
        with self._lock:
            record = self._reports.get(report_attempt_id)
        if record is None:
            raise _error(
                "REPORT_ATTEMPT_NOT_FOUND",
                "RENDER_REPORT",
                "report_attempt_id",
            )
        if record.content is None:
            raise _error(
                "REPORT_CONTENT_NOT_AVAILABLE",
                "RETRY_REPORT_RENDER",
                "report_attempt_id",
                retryable=True,
            )
        try:
            observed = read_sealed_artifact(record.report_package, record.content_path)
        except PersistenceContractError:
            raise _error(
                "REPORT_CONTENT_NOT_AVAILABLE",
                "RETRY_REPORT_RENDER",
                "report_attempt_id",
                retryable=True,
            ) from None
        if observed != record.content:
            raise _error(
                "REPORT_CONTENT_NOT_AVAILABLE",
                "RETRY_REPORT_RENDER",
                "report_attempt_id",
                retryable=True,
            )
        return observed


__all__ = [
    "CredentialCustodyPort",
    "DashboardProjectionPort",
    "ExactDashboardProjectorDispatcher",
    "ExactAttemptReadPort",
    "ExactReportRendererDispatcher",
    "LocalApplicationService",
    "PendingWorkflowStarter",
    "PortfolioResolutionPort",
    "ProviderNeutralPortfolioResolver",
    "ReportRenderPort",
    "ReportOutputValidationPort",
    "ReportRuntimeRecord",
    "ResolvedPortfolioIntent",
    "VerticalSliceError",
    "WorkflowRuntimeRecord",
    "WorkflowStartPort",
]
