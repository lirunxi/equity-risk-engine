"""Focused M5-004 exact-attempt dashboard/report loopback evidence."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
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
    LocalApplicationService,
    ReportRenderPort,
    VerticalSliceError,
)
from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.persistence.contracts import (
    SEAL_PATH,
    PersistenceContractError,
    SealedPackage,
    build_sealed_package,
    read_sealed_artifact,
    read_sealed_calculation,
)
from equity_risk_engine.presentation.retail_dashboard import SealedRetailDashboardProjector
from equity_risk_engine.reporting.retail_report import DeterministicRetailReportRenderer
from tests.unit.m2_007_support import (
    SequenceClock,
    SequenceWorkflowIds,
    StaleWorkflowStarter,
    SyntheticCredentialBackend,
    SyntheticPortfolioResolver,
)
from tests.unit.persistence.test_m5_001_retail_results import (
    _extended_package,
    _m4_package,
)

BASE_URL = "http://127.0.0.1:8765"
CSRF = "synthetic-m5-004-csrf-value-0001"


class LocalAsgiClient:
    def __init__(self, app: FastAPI) -> None:
        self._app = app

    def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        async def invoke() -> httpx.Response:
            transport = httpx.ASGITransport(app=self._app, raise_app_exceptions=True)
            async with httpx.AsyncClient(transport=transport, base_url=BASE_URL) as client:
                return await client.request(method, path, **kwargs)

        return asyncio.run(invoke())

    def get(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.request("POST", path, **kwargs)


class SyntheticReportRenderer:
    """M5-004 adapter fixture using M5-006 output for successful attempts."""

    def __init__(
        self,
        attempt_ids: tuple[str, ...],
        *,
        status: AttemptStatus = AttemptStatus.COMPLETED_WITH_WARNINGS,
        configuration_id: str = "sha256-" + "d" * 64,
    ) -> None:
        self._attempt_ids = list(attempt_ids)
        self._status = status
        self._configuration_id = configuration_id
        self.calls = 0

    def render(self, source_package: SealedPackage) -> SealedPackage:
        source = read_sealed_calculation(source_package)
        attempt_id = self._attempt_ids[self.calls]
        self.calls += 1
        if self._status not in {AttemptStatus.FAILED, AttemptStatus.CANCELLED}:
            renderer = DeterministicRetailReportRenderer(
                reporting_code_source_id=(f"m5-report-render-test-{self._configuration_id[-8:]}"),
                dependency_lock_id="uv-lock-2026-08-08-v1",
                numerical_execution_profile_id="cpython-3.13-arm64-macos-v1",
                attempt_id_factory=lambda: attempt_id,
                clock=lambda: source.as_of_timestamp + timedelta(seconds=self.calls),
            )
            return renderer.render(source_package)

        source_seal_hash = (
            f"sha256-{sha256(read_sealed_artifact(source_package, SEAL_PATH)).hexdigest()}"
        )
        calculation = CalculationIdentity(
            run_type=RunType.REPORT_RENDER,
            as_of_timestamp=source.as_of_timestamp,
            calculation_parameters={
                "dependency_lock_id": "uv-lock-2026-08-08-v1",
                "display_policy_id": "RETAIL_DISPLAY_POLICY_V1",
                "numerical_execution_profile_id": "cpython-3.13-arm64-macos-v1",
                "source_attempt_id": source_package.attempt_id,
                "source_calculation_id": source_package.calculation_id,
                "source_checksum_manifest_hash": source_package.checksum_manifest_hash,
                "source_seal_hash": source_seal_hash,
                "template_id": "RETAIL_RISK_REPORT_V1",
            },
            code_source_id="m5-report-render-test-v1",
            configuration_id=self._configuration_id,
        )
        attempt = AttemptRecord.create(
            calculation.calculation_id,
            attempt_id,
            source.as_of_timestamp + timedelta(seconds=self.calls),
        ).transition(
            AttemptStatus.RUNNING,
            source.as_of_timestamp + timedelta(seconds=self.calls + 1),
        )
        attempt = attempt.transition(
            self._status,
            source.as_of_timestamp + timedelta(seconds=self.calls + 2),
        )
        return build_sealed_package(
            calculation,
            attempt,
            FinancialResultEnvelope(
                attempt,
                {},
                failure_code=FailureCode("REPORT_TEMPLATE_RENDER_FAILED"),
            ),
            {},
            {},
        )


def _service(
    packages: dict[str, SealedPackage],
    *,
    renderer: ReportRenderPort | None = None,
) -> LocalApplicationService:
    backend = SyntheticCredentialBackend()
    custody = TiingoCredentialCustody(
        backend_supplier=lambda: backend,
        backend_classifier=lambda value: value is backend,
        environment_reader=lambda name: None,
    )
    return LocalApplicationService(
        credential_custody=custody,
        resolver=SyntheticPortfolioResolver(),
        attempt_reader=ExactAttemptReader(packages),
        workflow_starter=StaleWorkflowStarter(),
        dashboard_projector=SealedRetailDashboardProjector(),
        report_renderer=renderer,
        clock=SequenceClock(),
        workflow_id_factory=SequenceWorkflowIds(),
    )


def _client(service: LocalApplicationService) -> LocalAsgiClient:
    app = create_loopback_app(
        service,
        security_context=LoopbackSecurityContext(CSRF),
    )
    return LocalAsgiClient(app)


def _unsafe_headers() -> dict[str, str]:
    return {"Origin": BASE_URL, CSRF_HEADER_NAME: CSRF}


def test_dashboard_reads_only_the_exact_compatible_sealed_attempt() -> None:
    package = _extended_package()
    legacy = _m4_package()
    service = _service({package.attempt_id: package})

    dashboard = DashboardResponse.model_validate(service.read_dashboard(package.attempt_id))
    assert dashboard.source_attempt_id == package.attempt_id
    assert dashboard.source_calculation_id == package.calculation_id
    assert dashboard.status == "PARTIAL"
    legacy_service = _service({legacy.attempt_id: legacy})
    with pytest.raises(VerticalSliceError) as incompatible:
        legacy_service.read_dashboard(legacy.attempt_id)
    assert incompatible.value.code == FailureCode("DASHBOARD_PROJECTION_NOT_AVAILABLE")
    with pytest.raises(PersistenceContractError) as unknown:
        service.read_dashboard("123e4567-e89b-42d3-a456-426614174099")
    assert unknown.value.code == FailureCode("SEALED_PACKAGE_ATTEMPT_MISMATCH")


def test_report_retry_identity_registration_and_content_are_exact() -> None:
    package = _extended_package()
    renderer = SyntheticReportRenderer(
        (
            "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
            "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
        )
    )
    service = _service({package.attempt_id: package}, renderer=renderer)

    first = service.render_report(package.attempt_id)
    second = service.render_report(package.attempt_id)
    assert first.report_attempt_id != second.report_attempt_id
    assert first.report_calculation_id == second.report_calculation_id
    assert service.read_report_content(first.report_attempt_id) == first.content
    assert service.read_report_content(second.report_attempt_id) == second.content
    assert first.content == second.content
    assert package == _extended_package()

    first_renderer = SyntheticReportRenderer(
        ("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",),
    )
    changed_renderer = SyntheticReportRenderer(
        ("cccccccc-cccc-4ccc-8ccc-cccccccccccc",),
        configuration_id="sha256-" + "e" * 64,
    )

    class ChangedRetryRenderer:
        def __init__(self) -> None:
            self.calls = 0

        def render(self, source_package: SealedPackage) -> SealedPackage:
            renderer = first_renderer if self.calls == 0 else changed_renderer
            self.calls += 1
            return renderer.render(source_package)

    changed_service = _service(
        {package.attempt_id: package},
        renderer=ChangedRetryRenderer(),
    )
    changed_service.render_report(package.attempt_id)
    with pytest.raises(VerticalSliceError) as mismatch:
        changed_service.render_report(package.attempt_id)
    assert mismatch.value.code == FailureCode("REPORT_RENDER_IDENTITY_MISMATCH")


def test_loopback_dashboard_report_and_safe_content_delivery() -> None:
    package = _extended_package()
    renderer = SyntheticReportRenderer(("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",))
    client = _client(_service({package.attempt_id: package}, renderer=renderer))

    dashboard = client.get(f"/api/v1/attempts/{package.attempt_id}/dashboard")
    assert dashboard.status_code == 200
    assert dashboard.json()["source_attempt_id"] == package.attempt_id
    rendered = client.post(
        "/api/v1/report-renders",
        json={
            "schema_version": "REPORT_RENDER_REQUEST_V1",
            "attempt_id": package.attempt_id,
        },
        headers=_unsafe_headers(),
    )
    assert rendered.status_code == 200
    body = rendered.json()
    assert body["source_attempt_id"] == package.attempt_id
    assert body["status"] == "COMPLETED_WITH_WARNINGS"
    assert body["download_path"] == (
        "/api/v1/report-renders/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa/content"
    )
    content = client.get(body["download_path"])
    assert content.status_code == 200
    assert content.headers["content-type"] == "text/html; charset=utf-8"
    assert content.headers["content-disposition"] == (
        'attachment; filename="equity-risk-report.html"'
    )
    assert content.headers["x-content-type-options"] == "nosniff"
    assert content.headers["cache-control"] == "no-store"
    assert package.attempt_id in content.text
    assert "/Users/" not in content.text

    unknown = client.get("/api/v1/report-renders/dddddddd-dddd-4ddd-8ddd-dddddddddddd/content")
    assert unknown.status_code == 404
    assert unknown.json()["error_code"] == "REPORT_ATTEMPT_NOT_FOUND"
    traversal = client.get(
        "/api/v1/report-renders/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa/content/../seal.v1.json"
    )
    assert traversal.status_code == 404
    assert "artifact" not in traversal.text.lower()


def test_failed_report_has_no_content_and_source_is_unchanged() -> None:
    package = _extended_package()
    renderer = SyntheticReportRenderer(
        ("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",),
        status=AttemptStatus.FAILED,
    )
    service = _service({package.attempt_id: package}, renderer=renderer)
    record = service.render_report(package.attempt_id)
    assert record.status is AttemptStatus.FAILED
    assert record.content is None
    assert record.failure_code == FailureCode("REPORT_TEMPLATE_RENDER_FAILED")
    with pytest.raises(VerticalSliceError) as unavailable:
        service.read_report_content(record.report_attempt_id)
    assert unavailable.value.code == FailureCode("REPORT_CONTENT_NOT_AVAILABLE")
    assert service.read_attempt(package.attempt_id) == package


def test_result_activation_has_no_provider_financial_math_or_path_surface() -> None:
    SyntheticPortfolioResolver.network_call_count = 0
    package = _extended_package()
    renderer = SyntheticReportRenderer(("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",))
    service = _service({package.attempt_id: package}, renderer=renderer)
    service.read_dashboard(package.attempt_id)
    service.render_report(package.attempt_id)
    assert SyntheticPortfolioResolver.network_call_count == 0

    root = Path(__file__).resolve().parents[3] / "src/equity_risk_engine"
    for relative_path in ("application/vertical_slice.py", "api/runtime.py"):
        source = (root / relative_path).read_text(encoding="utf-8")
        for forbidden in (
            "equity_risk_engine.risk",
            "equity_risk_engine.models",
            "equity_risk_engine.simulation",
            "equity_risk_engine.valuation",
            "import requests",
            "import httpx",
            "urllib.request",
        ):
            assert forbidden not in source


def test_corrupt_report_and_duplicate_attempt_fail_closed() -> None:
    package = _extended_package()
    report_id = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    renderer = SyntheticReportRenderer((report_id, report_id))
    service = _service({package.attempt_id: package}, renderer=renderer)
    service.render_report(package.attempt_id)
    with pytest.raises(VerticalSliceError) as duplicate:
        service.render_report(package.attempt_id)
    assert duplicate.value.code == FailureCode("REPORT_RENDER_IDENTITY_MISMATCH")

    clean = SyntheticReportRenderer((report_id,)).render(package)
    corrupt = replace(clean, checksum_manifest_hash="sha256-" + "0" * 64)

    class CorruptRenderer:
        def render(self, source_package: SealedPackage) -> SealedPackage:
            del source_package
            return corrupt

    bad_service = _service(
        {package.attempt_id: package},
        renderer=CorruptRenderer(),
    )
    with pytest.raises(VerticalSliceError) as invalid:
        bad_service.render_report(package.attempt_id)
    assert invalid.value.code == FailureCode("REPORT_RENDER_OUTPUT_INVALID")
