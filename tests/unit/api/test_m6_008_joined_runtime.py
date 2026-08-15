"""Focused M6-008 exact-attempt V1/V2 application and loopback evidence."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from equity_risk_engine.acquisition.credentials import TiingoCredentialCustody
from equity_risk_engine.api.contracts import ExactAttemptReader
from equity_risk_engine.api.runtime import (
    CSRF_HEADER_NAME,
    LoopbackSecurityContext,
    create_loopback_app,
)
from equity_risk_engine.api.schemas import DashboardResponse
from equity_risk_engine.application.vertical_slice import (
    ExactDashboardProjectorDispatcher,
    ExactReportRendererDispatcher,
    LocalApplicationService,
    VerticalSliceError,
)
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.persistence.contracts import SealedPackage
from equity_risk_engine.presentation.joined_dashboard import SealedJoinedDashboardProjector
from equity_risk_engine.presentation.retail_dashboard import SealedRetailDashboardProjector
from equity_risk_engine.reporting.joined_reviewer_report import (
    DeterministicJoinedReviewerReportRenderer,
)
from tests.unit.m2_007_support import (
    SequenceClock,
    SequenceWorkflowIds,
    SyntheticCredentialBackend,
    SyntheticPortfolioResolver,
)
from tests.unit.presentation.test_m6_008_joined_dashboard import joined_fixture
from tests.unit.reporting.test_m6_008_joined_reviewer_report import _BacktestReader

_BASE_URL = "http://127.0.0.1:8765"
_CSRF = "synthetic-m6-008-csrf-value-0001"
_REPORT_TIME = datetime(2026, 8, 14, 20, 0, tzinfo=UTC)


class _LocalAsgiClient:
    def __init__(self, app: FastAPI) -> None:
        self._app = app

    def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        async def invoke() -> httpx.Response:
            transport = httpx.ASGITransport(app=self._app, raise_app_exceptions=True)
            async with httpx.AsyncClient(transport=transport, base_url=_BASE_URL) as client:
                return await client.request(method, path, **kwargs)

        return asyncio.run(invoke())


class _UnavailableRenderer:
    def render(self, source_package: SealedPackage) -> SealedPackage:
        raise AssertionError(f"unexpected V1 render for {source_package.attempt_id}")


class _ProjectionRecorder:
    def __init__(self, value: str) -> None:
        self.value = value
        self.calls: list[str] = []

    def project(self, package: SealedPackage) -> str:
        self.calls.append(package.attempt_id)
        return self.value


def _service() -> tuple[LocalApplicationService, SealedPackage, SealedPackage]:
    source, current = joined_fixture()
    evidence = source.evidence_package
    reader = ExactAttemptReader(
        {
            current.attempt_id: current,
            evidence.attempt_id: evidence,
        }
    )
    backtest_reader = _BacktestReader(source)
    dashboard = ExactDashboardProjectorDispatcher(
        retail=SealedRetailDashboardProjector(),
        joined=SealedJoinedDashboardProjector(
            attempt_reader=reader,
            backtest_reader=backtest_reader,
        ),
    )
    joined_report = DeterministicJoinedReviewerReportRenderer(
        attempt_reader=reader,
        backtest_reader=backtest_reader,
        reporting_code_source_id="m6-008-runtime-report-v2",
        dependency_lock_id="uv-lock-2026-08-08-v1",
        numerical_execution_profile_id="cpython-3.13-arm64-macos-v1",
        attempt_id_factory=lambda: "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
        clock=lambda: _REPORT_TIME,
    )
    report = ExactReportRendererDispatcher(
        retail=_UnavailableRenderer(),
        joined=joined_report,
    )
    backend = SyntheticCredentialBackend()
    custody = TiingoCredentialCustody(
        backend_supplier=lambda: backend,
        backend_classifier=lambda value: value is backend,
        environment_reader=lambda name: None,
    )
    service = LocalApplicationService(
        credential_custody=custody,
        resolver=SyntheticPortfolioResolver(),
        attempt_reader=reader,
        dashboard_projector=dashboard,
        report_renderer=report,
        clock=SequenceClock(),
        workflow_id_factory=SequenceWorkflowIds(),
    )
    return service, current, evidence


def test_dispatcher_selects_only_the_exact_source_run_type() -> None:
    source, current = joined_fixture()
    retail = _ProjectionRecorder("V1")
    joined = _ProjectionRecorder("V2")
    dispatcher = ExactDashboardProjectorDispatcher(retail=retail, joined=joined)

    assert dispatcher.project(current) == "V1"
    assert dispatcher.project(source.evidence_package) == "V2"
    with pytest.raises(VerticalSliceError) as unavailable:
        dispatcher.project(source.evaluation_package)
    assert unavailable.value.code == FailureCode("DASHBOARD_PROJECTION_NOT_AVAILABLE")
    assert retail.calls == [current.attempt_id]
    assert joined.calls == [source.evidence_package.attempt_id]


def test_loopback_preserves_v1_and_serves_v2_dashboard_and_report_by_exact_attempt() -> None:
    SyntheticPortfolioResolver.network_call_count = 0
    service, current, evidence = _service()
    client = _LocalAsgiClient(
        create_loopback_app(
            service,
            security_context=LoopbackSecurityContext(_CSRF),
        )
    )

    v1 = client.request("GET", f"/api/v1/attempts/{current.attempt_id}/dashboard")
    v2 = client.request("GET", f"/api/v1/attempts/{evidence.attempt_id}/dashboard")
    assert v1.status_code == 200
    assert v1.json()["schema_version"] == "DASHBOARD_RESPONSE_V1"
    assert v1.json()["source_attempt_id"] == current.attempt_id
    assert v2.status_code == 200
    assert v2.json()["schema_version"] == "DASHBOARD_RESPONSE_V2"
    assert v2.json()["current_risk_attempt_id"] == current.attempt_id
    assert v2.json()["backtest_attempt_id"] == evidence.attempt_id
    assert v2.headers["cache-control"] == "no-store"
    assert "promotion" not in v2.text.lower()
    assert "assessment" not in v2.text.lower()

    legacy_app = FastAPI()

    @legacy_app.get("/legacy-dashboard", response_model=DashboardResponse)
    def legacy_dashboard() -> DashboardResponse:
        return DashboardResponse.model_validate(service.read_dashboard(current.attempt_id))

    legacy = _LocalAsgiClient(legacy_app).request("GET", "/legacy-dashboard")
    assert legacy.status_code == 200
    assert v1.content == legacy.content

    rendered = client.request(
        "POST",
        "/api/v1/report-renders",
        json={
            "schema_version": "REPORT_RENDER_REQUEST_V1",
            "attempt_id": evidence.attempt_id,
        },
        headers={"Origin": _BASE_URL, CSRF_HEADER_NAME: _CSRF},
    )
    assert rendered.status_code == 200
    assert rendered.json()["source_attempt_id"] == evidence.attempt_id
    content = client.request("GET", rendered.json()["download_path"])
    assert content.status_code == 200
    assert "Exact joined reviewer report" in content.text
    assert evidence.calculation_id in content.text
    assert current.calculation_id in content.text
    assert "promotion" not in content.text.lower()
    assert "assessment" not in content.text.lower()

    missing = client.request(
        "GET",
        "/api/v1/attempts/dddddddd-dddd-4ddd-8ddd-dddddddddddd/dashboard",
    )
    assert missing.status_code == 404
    assert missing.json()["error_code"] == "SEALED_PACKAGE_ATTEMPT_MISMATCH"
    assert SyntheticPortfolioResolver.network_call_count == 0
