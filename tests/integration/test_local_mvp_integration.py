"""Focused HTTP proof for the D156 provider-to-dashboard local MVP journey."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI

from equity_risk_engine.api.dashboard import CSRF_PLACEHOLDER
from equity_risk_engine.api.runtime import CSRF_HEADER_NAME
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
        "</head><body><div id=\"root\"></div></body></html>",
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


def test_one_http_journey_returns_real_current_risk_and_backtest(tmp_path: Path) -> None:
    client, headers, resolved_body, wire = _prepare_journey(tmp_path)

    started = _start_workflow(client, headers, resolved_body)
    assert started.status_code == 200, started.text
    workflow = started.json()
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
    assert sections["RISK_AND_MODEL_COMPARISON"]["availability"] == "AVAILABLE"
    assert sections["BACKTESTING"]["backtest_blocks"]
    assert _TOKEN not in started.text + dashboard.text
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
    workflow = started.json()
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
