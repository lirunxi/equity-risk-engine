"""Shareable synthetic support for the M2-007 application/API evidence."""

import json
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from typing import Any

from equity_risk_engine.acquisition.contracts import (
    ProviderResolutionRecord,
    ResolutionEndpointEvidence,
    ResolutionSourceEvidence,
)
from equity_risk_engine.acquisition.credentials import TiingoCredentialCustody
from equity_risk_engine.api.contracts import ExactAttemptReader
from equity_risk_engine.application.vertical_slice import (
    DashboardProjectionPort,
    LocalApplicationService,
    PortfolioResolutionPort,
    ReportRenderPort,
    ResolvedPortfolioIntent,
)
from equity_risk_engine.application.workflow import (
    AnalysisWorkflow,
    StaleCacheCandidate,
    WorkflowState,
)
from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.market_time import parse_aware_instant
from equity_risk_engine.domain.portfolio_intent import RetailPortfolioIntent
from equity_risk_engine.domain.quantity_portfolio import QuantityInstrumentType
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.persistence.contracts import SealedPackage, build_sealed_package


class SyntheticCredentialBackend:
    """In-memory backend accepted only by the injected test classifier."""

    def __init__(self) -> None:
        self.value: str | None = None

    def get_password(self, service: str, username: str) -> str | None:
        del service, username
        return self.value

    def set_password(self, service: str, username: str, password: str) -> None:
        del service, username
        self.value = password

    def delete_password(self, service: str, username: str) -> None:
        del service, username
        self.value = None


class SyntheticPortfolioResolver:
    """Deterministic no-network common-stock resolution port."""

    network_call_count = 0

    def resolve(
        self,
        intent: RetailPortfolioIntent,
    ) -> tuple[ProviderResolutionRecord, ...]:
        records = []
        for ordinal, row in enumerate(intent.holding_rows, start=1):
            provider_symbol = row.lookup_ticker.replace(".", "-")
            security_name = f"Synthetic {row.lookup_ticker}"
            figi = f"BBG000F2{ordinal:05d}"
            composite_figi = f"BBG000M2{ordinal:05d}"
            share_class_figi = f"BBG000S2{ordinal:05d}"
            retrieval = parse_aware_instant("2026-08-07T20:16:00Z")
            openfigi_endpoint = ResolutionEndpointEvidence(
                endpoint_id="OPENFIGI_V3_MAPPING",
                endpoint_schema_version="OPENFIGI_V3_MAPPING_RESPONSE_V1",
                retrieval_instant=retrieval,
                response_digest=f"sha256-{(ordinal * 3):064x}",
                accepted_values=(
                    ("composite_figi", composite_figi),
                    ("exchange_code", "US"),
                    ("figi", figi),
                    ("market_sector", "Equity"),
                    ("name", security_name),
                    ("security_type", "Common Stock"),
                    ("security_type2", "Common Stock"),
                    ("share_class_figi", share_class_figi),
                    ("ticker", row.lookup_ticker.replace(".", "/")),
                ),
            )
            tiingo_endpoints = (
                ResolutionEndpointEvidence(
                    endpoint_id="TIINGO_EOD_V1_CATALOG",
                    endpoint_schema_version="TIINGO_EOD_V1_CATALOG_RESPONSE_V1",
                    retrieval_instant=retrieval,
                    response_digest=f"sha256-{((ordinal * 3) + 1):064x}",
                    accepted_values=(
                        ("asset_type", "Stock"),
                        ("currency", "USD"),
                        ("effective_from", "2020-01-02"),
                        ("effective_to", "2030-12-31"),
                        ("exchange", "NASDAQ"),
                        ("ticker", provider_symbol),
                    ),
                ),
                ResolutionEndpointEvidence(
                    endpoint_id="TIINGO_EOD_V1_METADATA",
                    endpoint_schema_version="TIINGO_EOD_V1_METADATA_RESPONSE_V1",
                    retrieval_instant=retrieval,
                    response_digest=f"sha256-{((ordinal * 3) + 2):064x}",
                    accepted_values=(
                        ("effective_from", "2020-01-02"),
                        ("effective_to", "2030-12-31"),
                        ("exchange", "NASDAQ"),
                        ("name", security_name),
                        ("ticker", provider_symbol),
                    ),
                ),
            )
            evidence = (
                ResolutionSourceEvidence(
                    source_id="OPENFIGI_V3_MAPPING",
                    source_version="OPENFIGI_V3",
                    endpoint_schema_version="OPENFIGI_V3_MAPPING_RESPONSE_V1",
                    retrieval_instant=retrieval,
                    response_digest=openfigi_endpoint.response_digest,
                    endpoint_evidence=(openfigi_endpoint,),
                ),
                ResolutionSourceEvidence(
                    source_id="TIINGO_EOD_V1_METADATA_CATALOG",
                    source_version="TIINGO_EOD_V1",
                    endpoint_schema_version="TIINGO_EOD_V1_METADATA_CATALOG_V1",
                    retrieval_instant=retrieval,
                    response_digest=canonical_sha256_id(
                        [endpoint.canonical_payload() for endpoint in tiingo_endpoints]
                    ),
                    endpoint_evidence=tiingo_endpoints,
                ),
            )
            records.append(
                ProviderResolutionRecord(
                    provider="TIINGO_EOD_V1",
                    provider_policy_id="TIINGO_EOD_V1",
                    resolution_policy_version=("OPENFIGI_TIINGO_COMMON_STOCK_RESOLUTION_V1"),
                    user_ticker=row.entered_ticker,
                    lookup_ticker=row.lookup_ticker,
                    provider_symbol=provider_symbol,
                    stable_provider_identifier=composite_figi,
                    exchange="NASDAQ",
                    currency="USD",
                    instrument_type=QuantityInstrumentType.EQUITY,
                    active=True,
                    security_name=security_name,
                    effective_from=date(2020, 1, 2),
                    effective_to=date(2030, 12, 31),
                    retrieval_instant=retrieval,
                    response_digest=canonical_sha256_id(
                        [source.canonical_payload() for source in evidence]
                    ),
                    security_id=f"OPENFIGI:{composite_figi}",
                    provider_resolution_id=f"RESOLUTION-M2-{row.lookup_ticker}",
                    source_intent_id=intent.source_intent_id,
                    finding_codes=(),
                    source_evidence=evidence,
                    figi=figi,
                    composite_figi=composite_figi,
                    share_class_figi=share_class_figi,
                )
            )
        return tuple(records)


class StaleWorkflowStarter:
    """Advance a synthetic workflow to one exact eligible pending cache offer."""

    network_call_count = 0
    snapshot_id = "sha256-" + "b" * 64

    def start(
        self,
        resolved_intent: ResolvedPortfolioIntent,
        workflow: AnalysisWorkflow,
    ) -> AnalysisWorkflow:
        del resolved_intent
        started = workflow.events[-1].event_at
        workflow = workflow.advance(
            WorkflowState.RESOLVING,
            started + timedelta(minutes=1),
            progress_percent=10,
        )
        workflow = workflow.advance(
            WorkflowState.ACQUIRING,
            started + timedelta(minutes=2),
            progress_percent=25,
        )
        evaluated = started + timedelta(minutes=3)
        candidate = StaleCacheCandidate(
            snapshot_id=self.snapshot_id,
            snapshot_session_date=date(2026, 7, 31),
            latest_finalized_session_date=date(2026, 8, 5),
            evaluated_at=evaluated,
            completed_session_age=3,
            calendar_day_age=5,
            consent_expires_at=started + timedelta(hours=1),
            provider_policy_id="TIINGO_EOD_V1",
            fresh_failure_attempt_id="ACQUISITION-FAILED-M2-007",
            fresh_failure_code=FailureCode("PROVIDER_CONNECTION_FAILED"),
            fresh_failure_remediation_code=FailureCode("RETRY_UNDER_POLICY"),
            complete=True,
            valid=True,
            sealed=True,
        )
        return workflow.await_stale_cache(
            candidate,
            evaluated,
            progress_percent=30,
        )


class SequenceClock:
    def __init__(self) -> None:
        self._next = parse_aware_instant("2026-08-07T16:00:00Z")

    def __call__(self) -> datetime:
        value = self._next
        self._next += timedelta(minutes=10)
        return value


class SequenceWorkflowIds:
    def __init__(self) -> None:
        self._ordinal = 0

    def __call__(self) -> str:
        self._ordinal += 1
        return f"WORKFLOW-M2-007-{self._ordinal:03d}"


def sealed_test_package(fixture: dict[str, Any]) -> SealedPackage:
    values = fixture["calculation"]
    calculation = CalculationIdentity(
        run_type=RunType(values["run_type"]),
        as_of_timestamp=parse_aware_instant(values["as_of_timestamp"]),
        calculation_parameters=values["calculation_parameters"],
        code_source_id=values["code_source_id"],
        configuration_id=values["configuration_id"],
        market_snapshot_id=values["market_snapshot_id"],
        portfolio_snapshot_id=values["portfolio_snapshot_id"],
    )
    events = fixture["events"]
    attempt = AttemptRecord.create(
        calculation.calculation_id,
        fixture["attempt_id"],
        parse_aware_instant(events["created"]),
    )
    attempt = attempt.transition(
        AttemptStatus.RUNNING,
        parse_aware_instant(events["running"]),
    )
    attempt = attempt.transition(
        AttemptStatus.COMPLETED,
        parse_aware_instant(events["terminal"]),
    )
    envelope = FinancialResultEnvelope(attempt, {"portfolio_var": 125.5})
    artifact = fixture["result_artifact"]
    content = json.dumps(
        artifact["rows"],
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    return build_sealed_package(
        calculation,
        attempt,
        envelope,
        {artifact["path"]: content},
        {artifact["schema_name"]: artifact["writer_version"]},
    )


def application_service(
    fixture: dict[str, Any],
    *,
    packages: Mapping[str, SealedPackage] | None = None,
    resolver: PortfolioResolutionPort | None = None,
    dashboard_projector: DashboardProjectionPort | None = None,
    report_renderer: ReportRenderPort | None = None,
) -> LocalApplicationService:
    backend = SyntheticCredentialBackend()
    custody = TiingoCredentialCustody(
        backend_supplier=lambda: backend,
        backend_classifier=lambda value: value is backend,
        environment_reader=lambda name: None,
    )
    package = sealed_test_package(fixture)
    package_map = {package.attempt_id: package} if packages is None else dict(packages)
    return LocalApplicationService(
        credential_custody=custody,
        resolver=resolver or SyntheticPortfolioResolver(),
        attempt_reader=ExactAttemptReader(package_map),
        workflow_starter=StaleWorkflowStarter(),
        dashboard_projector=dashboard_projector,
        report_renderer=report_renderer,
        clock=SequenceClock(),
        workflow_id_factory=SequenceWorkflowIds(),
    )
