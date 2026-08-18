"""Focused HTTP proof for the D161 full Release 1 feature-integration journey."""

from __future__ import annotations

import asyncio
import re
import time
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI

from equity_risk_engine.api.dashboard import CSRF_PLACEHOLDER
from equity_risk_engine.api.runtime import CSRF_HEADER_NAME
from equity_risk_engine.application.local_mvp_analysis import LocalMvpAcquisition
from equity_risk_engine.application.local_mvp_runtime import LocalMvpWorkflowStarter
from equity_risk_engine.application.workflow import AnalysisWorkflow
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.local_mvp import create_local_mvp_app
from tests.integration.local_mvp_support import (
    SyntheticLocalMvpWireClient,
    synthetic_custody,
    synthetic_resolver,
)

_BASE_URL = "http://127.0.0.1:8765"
_TOKEN = "synthetic-browser-session-token"


class _Client:
    def __init__(self, app: FastAPI) -> None:
        self._app = app

    def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        async def invoke() -> httpx.Response:
            transport = httpx.ASGITransport(app=self._app, raise_app_exceptions=True)
            async with httpx.AsyncClient(
                transport=transport,
                base_url=_BASE_URL,
                timeout=180.0,
            ) as client:
                return await client.request(method, path, **kwargs)

        return asyncio.run(invoke())


def _minimal_assets(root: Path) -> Path:
    assets = root / "assets"
    assets.mkdir(parents=True)
    (root / "index.html").write_text(
        "<!doctype html><html><head>"
        f'<meta name="equity-risk-csrf" content="{CSRF_PLACEHOLDER}">'
        '<link rel="stylesheet" href="/assets/app.css">'
        '<script type="module" src="/assets/app.js"></script>'
        '</head><body><div id="root"></div></body></html>',
        encoding="utf-8",
    )
    (assets / "app.css").write_bytes(b"body { color: #102a43; }")
    (assets / "app.js").write_bytes(b"document.documentElement.dataset.ready='1';")
    return root


def _prepare_journey(
    tmp_path: Path,
    *,
    price_session_count: int | None = None,
) -> tuple[_Client, dict[str, str], dict[str, Any], SyntheticLocalMvpWireClient]:
    custody = synthetic_custody()
    resolver, wire = synthetic_resolver(
        custody,
        price_session_count=price_session_count,
    )
    client = _Client(
        create_local_mvp_app(
            _minimal_assets(tmp_path / "dist"),
            custody=custody,
            provider_resolver=resolver,
        )
    )
    root = client.request("GET", "/")
    token_match = re.search(r'name="equity-risk-csrf" content="([^"]+)"', root.text)
    assert root.status_code == 200
    assert token_match is not None
    headers = {"Origin": _BASE_URL, CSRF_HEADER_NAME: token_match.group(1)}

    connected = client.request(
        "PUT",
        "/api/v1/provider-connections/tiingo/credential",
        json={
            "schema_version": "TIINGO_CREDENTIAL_SETUP_REQUEST_V1",
            "credential": _TOKEN,
            "persist_to_os_store": False,
        },
        headers=headers,
    )
    assert connected.status_code == 200
    assert connected.json()["state"] == "CONFIGURED_SESSION_ONLY"
    assert _TOKEN not in connected.text

    resolved = client.request(
        "POST",
        "/api/v1/portfolio-intents:resolve",
        json={
            "schema_version": "RETAIL_WEIGHT_PORTFOLIO_V1",
            "portfolio_amount": "100000",
            "holdings": [
                {"ticker": "AAPL", "weight": "0.6"},
                {"ticker": "MSFT", "weight": "0.4"},
            ],
        },
        headers=headers,
    )
    assert resolved.status_code == 200, resolved.text
    resolved_body = resolved.json()
    assert [row["provider_symbol"] for row in resolved_body["holdings"]] == ["AAPL", "MSFT"]
    return client, headers, resolved_body, wire


def _start_workflow(
    client: _Client,
    headers: dict[str, str],
    resolved_body: dict[str, Any],
) -> httpx.Response:
    return client.request(
        "POST",
        "/api/v1/analysis-workflows",
        json={
            "schema_version": "ANALYSIS_WORKFLOW_START_REQUEST_V1",
            "resolved_intent_id": resolved_body["resolved_intent_id"],
            "retry_of_workflow_id": None,
        },
        headers=headers,
    )


def _wait_for_terminal_workflow(
    client: _Client,
    workflow: dict[str, Any],
    *,
    timeout_seconds: float = 1800.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    current = workflow
    while current["outcome"] is None:
        if time.monotonic() >= deadline:
            raise AssertionError("local integration workflow did not become terminal")
        time.sleep(0.25)
        response = client.request(
            "GET",
            f"/api/v1/analysis-workflows/{current['workflow_id']}",
        )
        assert response.status_code == 200, response.text
        current = response.json()
    return current


def _wait_for_workflow_state(
    client: _Client,
    workflow: dict[str, Any],
    state: str,
    *,
    timeout_seconds: float = 10.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    current = workflow
    while current["state"] != state:
        if time.monotonic() >= deadline:
            raise AssertionError(f"local integration workflow did not reach {state}")
        time.sleep(0.05)
        response = client.request(
            "GET",
            f"/api/v1/analysis-workflows/{current['workflow_id']}",
        )
        assert response.status_code == 200, response.text
        current = response.json()
    return current


def test_one_http_journey_returns_real_current_risk_and_backtest(tmp_path: Path) -> None:
    client, headers, resolved_body, wire = _prepare_journey(tmp_path)

    started = _start_workflow(client, headers, resolved_body)
    assert started.status_code == 200, started.text
    workflow = _wait_for_terminal_workflow(client, started.json())
    assert workflow["outcome"] in {"COMPLETED", "COMPLETED_WITH_WARNINGS", "PARTIAL"}
    assert len(workflow["result_attempt_ids"]) == 1

    dashboard = client.request(
        "GET",
        f"/api/v1/attempts/{workflow['result_attempt_ids'][0]}/dashboard",
    )
    assert dashboard.status_code == 200, dashboard.text
    body = dashboard.json()
    assert body["schema_version"] == "DASHBOARD_RESPONSE_V2"
    assert body["backtest_attempt_id"] == workflow["result_attempt_ids"][0]
    sections = {section["section_id"]: section for section in body["sections"]}
    assert tuple(sections) == (
        "PORTFOLIO_BUILDER",
        "ANALYSIS_OVERVIEW",
        "RISK_AND_MODEL_COMPARISON",
        "RISK_DRIVERS",
        "BACKTESTING",
        "DATA_METHODOLOGY_AND_LINEAGE",
    )
    assert sections["RISK_AND_MODEL_COMPARISON"]["availability"] == "AVAILABLE"
    assert sections["RISK_DRIVERS"]["availability"] == "AVAILABLE"
    assert sections["DATA_METHODOLOGY_AND_LINEAGE"]["availability"] == "AVAILABLE"
    backtest_blocks = {
        block["block_id"]: block for block in sections["BACKTESTING"]["backtest_blocks"]
    }
    assert tuple(backtest_blocks) == (
        "BACKTEST_EVIDENCE_SUMMARY",
        "BACKTEST_COMPLETENESS",
        "BACKTEST_PRIMARY_SCREENS",
        "BACKTEST_SCORE_COMPARISONS",
        "BACKTEST_ROLLING_TIMELINES_60_250",
        "BACKTEST_REGIMES",
        "BACKTEST_TEN_SESSION_COHORTS",
        "BACKTEST_FAILURE_COUNTS",
        "BACKTEST_LINEAGE",
    )
    completeness = {
        metric["metric_id"]: metric["value"]["raw_value"]
        for metric in backtest_blocks["BACKTEST_COMPLETENESS"]["metrics"]
    }
    assert completeness["complete_origin_count"] == 41
    assert completeness["inferential_origin_count"] == 41
    assert completeness["short_segment_exclusion_count"] == 0
    cohort_table = backtest_blocks["BACKTEST_TEN_SESSION_COHORTS"]["tables"][0]
    cohort_rows = cohort_table["rows"]
    assert len(cohort_rows) == 40

    def cohort_cell(row: dict[str, Any], column_id: str) -> Any:
        return next(
            cell["value"]["raw_value"] for cell in row["cells"] if cell["column_id"] == column_id
        )

    assert {
        cohort: sum(cohort_cell(row, "cohort_index") == cohort for row in cohort_rows)
        for cohort in range(10)
    } == {cohort: 4 for cohort in range(10)}
    scopes = {(row["label"], cohort_cell(row, "confidence_level")) for row in cohort_rows}
    assert len(scopes) == 4
    assert all(
        sum(
            cohort_cell(row, "complete_origin_count")
            for row in cohort_rows
            if (row["label"], cohort_cell(row, "confidence_level")) == scope
        )
        == 41
        for scope in scopes
    )
    rendered = client.request(
        "POST",
        "/api/v1/report-renders",
        json={
            "schema_version": "REPORT_RENDER_REQUEST_V1",
            "attempt_id": workflow["result_attempt_ids"][0],
        },
        headers=headers,
    )
    assert rendered.status_code == 200, rendered.text
    assert rendered.json()["status"] in {"COMPLETED", "COMPLETED_WITH_WARNINGS"}
    report = client.request("GET", rendered.json()["download_path"])
    assert report.status_code == 200, report.text
    assert "Exact joined reviewer report" in report.text
    assert "Backtest Completeness" in report.text
    assert body["current_risk_calculation_id"] in report.text
    assert body["backtest_calculation_id"] in report.text
    assert _TOKEN not in started.text + dashboard.text
    assert _TOKEN not in rendered.text + report.text
    assert wire.call_counts and all(count > 0 for count in wire.call_counts.values())


def test_short_history_journey_seals_partial_one_day_risk_without_fake_backtest(
    tmp_path: Path,
) -> None:
    client, headers, resolved_body, wire = _prepare_journey(
        tmp_path,
        price_session_count=761,
    )

    started = _start_workflow(client, headers, resolved_body)
    assert started.status_code == 200, started.text
    workflow = _wait_for_terminal_workflow(client, started.json())
    assert workflow["outcome"] == "PARTIAL"
    assert len(workflow["result_attempt_ids"]) == 1

    dashboard = client.request(
        "GET",
        f"/api/v1/attempts/{workflow['result_attempt_ids'][0]}/dashboard",
    )
    assert dashboard.status_code == 200, dashboard.text
    body = dashboard.json()
    assert body["schema_version"] == "DASHBOARD_RESPONSE_V1"
    assert body["status"] == "PARTIAL"
    assert body["success_headline_allowed"] is False
    assert {
        "SHORT_HISTORY_WARNING",
        "TEN_SESSION_REQUIRED_PAIR_INCOMPLETE",
    }.issubset(body["persistent_warning_codes"])
    sections = {section["section_id"]: section for section in body["sections"]}
    assert sections["RISK_AND_MODEL_COMPARISON"]["availability"] == "AVAILABLE"
    assert sections["BACKTESTING"]["availability"] == "NOT_AVAILABLE"
    assert sections["BACKTESTING"]["reason_code"] == "BACKTEST_EVIDENCE_NOT_YET_AVAILABLE"
    assert _TOKEN not in started.text + dashboard.text
    assert wire.call_counts and all(count > 0 for count in wire.call_counts.values())


def test_active_http_workflow_can_be_cancelled_and_retried_without_result_publication(
    tmp_path: Path,
) -> None:
    client, headers, resolved_body, _wire = _prepare_journey(tmp_path)

    started = _start_workflow(client, headers, resolved_body)
    assert started.status_code == 200, started.text
    first = started.json()
    assert first["outcome"] is None

    cancelled = client.request(
        "POST",
        f"/api/v1/analysis-workflows/{first['workflow_id']}:cancel",
        json={"schema_version": "WORKFLOW_CANCEL_REQUEST_V1"},
        headers=headers,
    )
    assert cancelled.status_code == 200, cancelled.text
    cancelled_body = cancelled.json()
    assert cancelled_body["outcome"] == "CANCELLED"
    assert cancelled_body["result_attempt_ids"] == []

    retried = client.request(
        "POST",
        "/api/v1/analysis-workflows",
        json={
            "schema_version": "ANALYSIS_WORKFLOW_START_REQUEST_V1",
            "resolved_intent_id": resolved_body["resolved_intent_id"],
            "retry_of_workflow_id": first["workflow_id"],
        },
        headers=headers,
    )
    assert retried.status_code == 200, retried.text
    retry_body = retried.json()
    assert retry_body["workflow_id"] != first["workflow_id"]
    assert retry_body["retry_of_workflow_id"] == first["workflow_id"]
    assert retry_body["outcome"] is None

    retry_cancelled = client.request(
        "POST",
        f"/api/v1/analysis-workflows/{retry_body['workflow_id']}:cancel",
        json={"schema_version": "WORKFLOW_CANCEL_REQUEST_V1"},
        headers=headers,
    )
    assert retry_cancelled.status_code == 200, retry_cancelled.text
    assert retry_cancelled.json()["outcome"] == "CANCELLED"
    assert retry_cancelled.json()["result_attempt_ids"] == []


def test_async_price_failure_retains_safe_stage_category_and_remediation(
    tmp_path: Path,
) -> None:
    client, headers, resolved_body, wire = _prepare_journey(tmp_path)
    wire.fail_prices = True

    started = _start_workflow(client, headers, resolved_body)
    assert started.status_code == 200, started.text
    terminal = _wait_for_terminal_workflow(client, started.json(), timeout_seconds=10.0)

    assert terminal["outcome"] == "FAILED"
    assert terminal["outcome_code"] == "PROVIDER_NETWORK_UNAVAILABLE"
    assert terminal["result_attempt_ids"] == []
    assert terminal["child_attempts"] == []
    assert terminal["terminal_failure"] == {
        "schema_version": "LOCAL_API_ERROR_V1",
        "error_code": "PROVIDER_NETWORK_UNAVAILABLE",
        "remediation_code": "CHECK_NETWORK_AND_RETRY",
        "field": "provider.tiingo_prices",
        "retryable": True,
    }
    assert _TOKEN not in started.text + repr(terminal)


def test_production_http_path_offers_and_resumes_only_the_exact_stale_snapshot(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    freshness_states: list[str] = []

    def stop_after_acquisition(
        _self: LocalMvpWorkflowStarter,
        _resolved: object,
        workflow: AnalysisWorkflow,
        acquisition: LocalMvpAcquisition,
        *,
        publish: Any,
        commit: Any,
        is_active: Any,
    ) -> AnalysisWorkflow:
        del commit
        assert is_active()
        freshness_states.append(acquisition.freshness_state)
        failed = workflow.fail(
            workflow.events[-1].event_at + timedelta(microseconds=1),
            FailureCode("WORKFLOW_START_FAILED"),
        )
        assert publish(failed)
        return failed

    monkeypatch.setattr(LocalMvpWorkflowStarter, "_drive_acquired", stop_after_acquisition)
    client, headers, resolved_body, wire = _prepare_journey(tmp_path)

    first_response = _start_workflow(client, headers, resolved_body)
    assert first_response.status_code == 200, first_response.text
    first = _wait_for_terminal_workflow(client, first_response.json(), timeout_seconds=10.0)
    assert first["outcome"] == "FAILED"
    assert freshness_states == ["FRESH_PROVIDER"]

    wire.fail_prices = True
    retried = client.request(
        "POST",
        "/api/v1/analysis-workflows",
        json={
            "schema_version": "ANALYSIS_WORKFLOW_START_REQUEST_V1",
            "resolved_intent_id": resolved_body["resolved_intent_id"],
            "retry_of_workflow_id": first["workflow_id"],
        },
        headers=headers,
    )
    assert retried.status_code == 200, retried.text
    awaiting = _wait_for_workflow_state(
        client,
        retried.json(),
        "AWAITING_STALE_CACHE_CONSENT",
    )
    candidate = awaiting["pending_stale_cache"]
    assert candidate is not None
    assert candidate["fresh_failure_code"] == "PROVIDER_CONNECTION_FAILED"

    consented = client.request(
        "POST",
        f"/api/v1/analysis-workflows/{awaiting['workflow_id']}:use-stale-cache",
        json={
            "schema_version": "STALE_CACHE_CONSENT_REQUEST_V1",
            "snapshot_id": candidate["snapshot_id"],
        },
        headers=headers,
    )
    assert consented.status_code == 200, consented.text
    terminal = _wait_for_terminal_workflow(client, consented.json(), timeout_seconds=10.0)
    assert terminal["outcome"] == "FAILED"
    assert terminal["stale_cache_consent_snapshot_id"] == candidate["snapshot_id"]
    assert freshness_states == ["FRESH_PROVIDER", "STALE_CACHE_WITH_CONSENT"]
    assert _TOKEN not in retried.text + consented.text
