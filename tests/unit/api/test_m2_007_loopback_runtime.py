import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from equity_risk_engine.acquisition.contracts import ProviderCallAttempt, SafeResponseMetadata
from equity_risk_engine.acquisition.providers import ProviderEndpoint, ResolutionSourceFailure
from equity_risk_engine.api import schemas as api_schemas
from equity_risk_engine.api.contracts import API_RESOURCES
from equity_risk_engine.api.runtime import (
    CONTENT_SECURITY_POLICY,
    CSRF_HEADER_NAME,
    LOOPBACK_BIND_HOST,
    MAX_API_BODY_BYTES,
    LoopbackSecurityContext,
    create_loopback_app,
    create_loopback_server_config,
)
from equity_risk_engine.domain.vocabulary import FailureCode
from tests.unit.m2_007_support import (
    StaleWorkflowStarter,
    SyntheticPortfolioResolver,
    application_service,
    sealed_test_package,
)

BASE_URL = "http://127.0.0.1:8765"
CSRF_VALUE = "synthetic-m2-007-csrf-value-0001"


class LocalAsgiClient:
    def __init__(self, app: FastAPI) -> None:
        self._app = app

    def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        async def invoke() -> httpx.Response:
            transport = httpx.ASGITransport(app=self._app, raise_app_exceptions=True)
            async with httpx.AsyncClient(
                transport=transport,
                base_url=BASE_URL,
            ) as client:
                return await client.request(method, path, **kwargs)

        return asyncio.run(invoke())

    def get(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.request("POST", path, **kwargs)

    def put(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.request("PUT", path, **kwargs)

    def delete(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.request("DELETE", path, **kwargs)

    def options(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.request("OPTIONS", path, **kwargs)


def _runtime(m1_007_fixture: dict[str, Any]) -> tuple[LocalAsgiClient, FastAPI]:
    service = application_service(m1_007_fixture)
    context = LoopbackSecurityContext(CSRF_VALUE)
    app = create_loopback_app(service, security_context=context)
    return LocalAsgiClient(app), app


def _unsafe_headers() -> dict[str, str]:
    return {"Origin": BASE_URL, CSRF_HEADER_NAME: CSRF_VALUE}


def _intent_payload() -> dict[str, object]:
    return {
        "schema_version": "RETAIL_WEIGHT_PORTFOLIO_V1",
        "portfolio_amount": "10000.00",
        "holdings": [
            {"ticker": "aapl", "weight": "0.60"},
            {"ticker": "MSFT", "weight": "0.40"},
        ],
    }


def test_intent_resolution_workflow_stale_cancel_retry_and_sse_vertical_slice(
    m1_007_fixture: dict[str, Any],
) -> None:
    client, _ = _runtime(m1_007_fixture)
    validated = client.post(
        "/api/v1/portfolio-intents:validate",
        json=_intent_payload(),
        headers=_unsafe_headers(),
    )
    assert validated.status_code == 200
    assert validated.json()["portfolio_amount"] == "10000"
    assert [row["allocation_amount"] for row in validated.json()["holdings"]] == [
        "6000",
        "4000",
    ]
    numeric_amount = _intent_payload()
    numeric_amount["portfolio_amount"] = 10000.0
    strict_failure = client.post(
        "/api/v1/portfolio-intents:validate",
        json=numeric_amount,
        headers=_unsafe_headers(),
    )
    assert strict_failure.status_code == 422
    assert strict_failure.json()["error_code"] == "API_REQUEST_INVALID"

    resolved = client.post(
        "/api/v1/portfolio-intents:resolve",
        json=_intent_payload(),
        headers=_unsafe_headers(),
    )
    assert resolved.status_code == 200
    resolved_body = resolved.json()
    assert resolved_body["resolved_intent_id"].startswith("sha256-")
    assert [row["security_id"] for row in resolved_body["holdings"]] == [
        "OPENFIGI:BBG000M200001",
        "OPENFIGI:BBG000M200002",
    ]

    started = client.post(
        "/api/v1/analysis-workflows",
        json={
            "schema_version": "ANALYSIS_WORKFLOW_START_REQUEST_V1",
            "resolved_intent_id": resolved_body["resolved_intent_id"],
            "retry_of_workflow_id": None,
        },
        headers=_unsafe_headers(),
    )
    assert started.status_code == 200
    started_body = started.json()
    assert started_body["state"] == "AWAITING_STALE_CACHE_CONSENT"
    assert started_body["pending_stale_cache"]["snapshot_id"] == (StaleWorkflowStarter.snapshot_id)
    workflow_id = started_body["workflow_id"]

    events = client.get(f"/api/v1/analysis-workflows/{workflow_id}/events")
    assert events.status_code == 200
    assert events.headers["content-type"].startswith("text/event-stream")
    assert events.text.count("event: workflow") == 4
    resumed = client.get(
        f"/api/v1/analysis-workflows/{workflow_id}/events",
        headers={"Last-Event-ID": "2"},
    )
    assert resumed.text.count("event: workflow") == 1
    assert "\nid: 3\n" in f"\n{resumed.text}"

    stale = client.post(
        f"/api/v1/analysis-workflows/{workflow_id}:use-stale-cache",
        json={
            "schema_version": "STALE_CACHE_CONSENT_REQUEST_V1",
            "snapshot_id": StaleWorkflowStarter.snapshot_id,
        },
        headers=_unsafe_headers(),
    )
    assert stale.status_code == 200
    assert stale.json()["state"] == "SEALING_INPUTS"
    assert stale.json()["stale_cache_consent_snapshot_id"] == (StaleWorkflowStarter.snapshot_id)

    cancelled = client.post(
        f"/api/v1/analysis-workflows/{workflow_id}:cancel",
        json={"schema_version": "WORKFLOW_CANCEL_REQUEST_V1"},
        headers=_unsafe_headers(),
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["outcome"] == "CANCELLED"
    retry = client.post(
        "/api/v1/analysis-workflows",
        json={
            "schema_version": "ANALYSIS_WORKFLOW_START_REQUEST_V1",
            "resolved_intent_id": resolved_body["resolved_intent_id"],
            "retry_of_workflow_id": workflow_id,
        },
        headers=_unsafe_headers(),
    )
    assert retry.status_code == 200
    assert retry.json()["workflow_id"] != workflow_id
    assert retry.json()["retry_of_workflow_id"] == workflow_id
    assert client.get(f"/api/v1/analysis-workflows/{workflow_id}").json() == (cancelled.json())


def test_credential_route_is_the_only_secret_input_and_never_echoes(
    m1_007_fixture: dict[str, Any],
) -> None:
    client, app = _runtime(m1_007_fixture)
    secret = "synthetic-private-tiingo-value"
    status = client.get("/api/v1/provider-connections/tiingo")
    assert status.status_code == 200
    assert status.json()["state"] == "NOT_CONFIGURED"
    assert status.json()["provider_verified"] is False

    configured = client.put(
        "/api/v1/provider-connections/tiingo/credential",
        json={
            "schema_version": "TIINGO_CREDENTIAL_SETUP_REQUEST_V1",
            "credential": secret,
            "persist_to_os_store": True,
        },
        headers=_unsafe_headers(),
    )
    assert configured.status_code == 200
    assert configured.json()["state"] == "CONFIGURED_OS_STORE"
    assert secret not in configured.text
    assert secret not in repr(app.state.loopback_security_context)

    malformed = client.put(
        "/api/v1/provider-connections/tiingo/credential",
        json={
            "schema_version": "TIINGO_CREDENTIAL_SETUP_REQUEST_V1",
            "credential": secret,
            "persist_to_os_store": True,
            "unsafe_echo": secret,
        },
        headers=_unsafe_headers(),
    )
    assert malformed.status_code == 422
    assert malformed.json()["schema_version"] == "LOCAL_API_ERROR_V1"
    assert secret not in malformed.text
    assert "input" not in malformed.text.lower()

    removed = client.delete(
        "/api/v1/provider-connections/tiingo/credential",
        headers=_unsafe_headers(),
    )
    assert removed.status_code == 200
    assert removed.json()["state"] == "NOT_CONFIGURED"
    assert secret not in json.dumps(app.openapi(), sort_keys=True)


def test_exact_sealed_attempt_read_and_capability_unavailable_are_typed(
    m1_007_fixture: dict[str, Any],
) -> None:
    package = sealed_test_package(m1_007_fixture)
    client, _ = _runtime(m1_007_fixture)
    attempt = client.get(f"/api/v1/attempts/{package.attempt_id}")
    assert attempt.status_code == 200
    assert attempt.json()["attempt_id"] == package.attempt_id
    assert attempt.json()["calculation_id"] == package.calculation_id
    assert attempt.json()["has_public_financial_result"] is True
    assert "portfolio_var" not in attempt.text

    dashboard = client.get(f"/api/v1/attempts/{package.attempt_id}/dashboard")
    assert dashboard.status_code == 409
    assert dashboard.json()["error_code"] == "DASHBOARD_PROJECTION_NOT_AVAILABLE"
    report = client.post(
        "/api/v1/report-renders",
        json={
            "schema_version": "REPORT_RENDER_REQUEST_V1",
            "attempt_id": package.attempt_id,
        },
        headers=_unsafe_headers(),
    )
    assert report.status_code == 409
    assert report.json()["error_code"] == "REPORT_RENDER_NOT_AVAILABLE"
    report_content = client.get(
        "/api/v1/report-renders/123e4567-e89b-42d3-a456-426614174098/content"
    )
    assert report_content.status_code == 409
    assert report_content.json() == {
        "schema_version": "LOCAL_API_ERROR_V1",
        "error_code": "REPORT_RENDER_NOT_AVAILABLE",
        "remediation_code": "WAIT_FOR_REPORT_CAPABILITY",
        "field": "report_attempt_id",
        "retryable": False,
    }
    assert SyntheticPortfolioResolver.network_call_count == 0
    assert StaleWorkflowStarter.network_call_count == 0
    unknown = client.get("/api/v1/attempts/123e4567-e89b-42d3-a456-426614174099")
    assert unknown.status_code == 404
    assert unknown.json()["error_code"] == "SEALED_PACKAGE_ATTEMPT_MISMATCH"


def test_loopback_host_origin_csrf_cors_query_body_and_headers_fail_closed(
    m1_007_fixture: dict[str, Any],
) -> None:
    client, app = _runtime(m1_007_fixture)
    path = "/api/v1/portfolio-intents:validate"
    payload = _intent_payload()

    bad_host = client.post(
        path,
        json=payload,
        headers={
            "Host": "evil.example",
            "Origin": "http://evil.example",
            CSRF_HEADER_NAME: CSRF_VALUE,
        },
    )
    assert bad_host.status_code == 403
    assert bad_host.json()["error_code"] == "LOOPBACK_HOST_REJECTED"
    missing_origin = client.post(
        path,
        json=payload,
        headers={CSRF_HEADER_NAME: CSRF_VALUE},
    )
    assert missing_origin.status_code == 403
    assert missing_origin.json()["error_code"] == "CSRF_REJECTED"
    wrong_origin = client.post(
        path,
        json=payload,
        headers={"Origin": "http://localhost:8765", CSRF_HEADER_NAME: CSRF_VALUE},
    )
    assert wrong_origin.status_code == 403
    assert wrong_origin.json()["error_code"] == "ORIGIN_REJECTED"
    wrong_csrf = client.post(
        path,
        json=payload,
        headers={"Origin": BASE_URL, CSRF_HEADER_NAME: "x" * 32},
    )
    assert wrong_csrf.status_code == 403
    assert wrong_csrf.json()["error_code"] == "CSRF_REJECTED"
    duplicate_origin = client.post(
        path,
        json=payload,
        headers=[
            ("Origin", BASE_URL),
            ("Origin", BASE_URL),
            (CSRF_HEADER_NAME, CSRF_VALUE),
        ],
    )
    assert duplicate_origin.status_code == 403
    assert duplicate_origin.json()["error_code"] == "ORIGIN_REJECTED"
    duplicate_csrf = client.post(
        path,
        json=payload,
        headers=[
            ("Origin", BASE_URL),
            (CSRF_HEADER_NAME, CSRF_VALUE),
            (CSRF_HEADER_NAME, CSRF_VALUE),
        ],
    )
    assert duplicate_csrf.status_code == 403
    assert duplicate_csrf.json()["error_code"] == "CSRF_REJECTED"
    duplicate_csrf_on_safe_get = client.get(
        "/api/v1/provider-connections/tiingo",
        headers=[
            (CSRF_HEADER_NAME, CSRF_VALUE),
            (CSRF_HEADER_NAME, CSRF_VALUE),
        ],
    )
    assert duplicate_csrf_on_safe_get.status_code == 403
    assert duplicate_csrf_on_safe_get.json()["error_code"] == "CSRF_REJECTED"

    query = client.get("/api/v1/provider-connections/tiingo?credential=no")
    assert query.status_code == 400
    assert query.json()["error_code"] == "API_QUERY_NOT_ALLOWED"
    preflight = client.options(
        "/api/v1/provider-connections/tiingo",
        headers={"Origin": "http://evil.example"},
    )
    assert preflight.status_code == 403
    assert "access-control-allow-origin" not in preflight.headers
    wrong_media = client.post(
        path,
        content=json.dumps(payload),
        headers=_unsafe_headers() | {"Content-Type": "text/plain"},
    )
    assert wrong_media.status_code == 415
    oversized = client.post(
        path,
        content=b"{" + b"x" * MAX_API_BODY_BYTES + b"}",
        headers=_unsafe_headers() | {"Content-Type": "application/json"},
    )
    assert oversized.status_code == 413

    async def unbounded_json() -> Any:
        yield json.dumps(payload).encode()

    unbounded = client.post(
        path,
        content=unbounded_json(),
        headers=_unsafe_headers() | {"Content-Type": "application/json"},
    )
    assert unbounded.status_code == 400
    assert unbounded.json()["error_code"] == "API_CONTENT_LENGTH_REQUIRED"

    safe = client.get("/api/v1/provider-connections/tiingo")
    assert safe.status_code == 200
    assert safe.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
    assert safe.headers["cache-control"] == "no-store"
    assert safe.headers["x-content-type-options"] == "nosniff"
    assert safe.headers["referrer-policy"] == "no-referrer"
    assert safe.headers["x-frame-options"] == "DENY"
    assert "img-src 'self'" in safe.headers["content-security-policy"].split("; ")
    assert "form-action 'none'" in safe.headers["content-security-policy"].split("; ")
    assert "data:" not in safe.headers["content-security-policy"]
    assert "access-control-allow-origin" not in safe.headers
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404
    assert (
        client.get("/docs", headers={"Host": "evil.example"}).json()["error_code"]
        == "LOOPBACK_HOST_REJECTED"
    )

    config = create_loopback_server_config(app, port=8765)
    assert config.host == LOOPBACK_BIND_HOST
    assert config.port == 8765
    assert config.access_log is False
    assert config.proxy_headers is False
    assert config.server_header is False
    assert config.forwarded_allow_ips == []


def test_unknown_trailing_slash_routes_never_redirect(
    m1_007_fixture: dict[str, Any],
) -> None:
    client, _ = _runtime(m1_007_fixture)

    safe = client.get("/api/v1/provider-connections/tiingo/")
    assert safe.status_code == 404
    assert safe.json()["schema_version"] == "LOCAL_API_ERROR_V1"
    assert safe.json()["error_code"] == "API_RESOURCE_NOT_FOUND"
    assert "location" not in safe.headers

    unsafe = client.post(
        "/api/v1/portfolio-intents:validate/",
        json=_intent_payload(),
        headers=_unsafe_headers(),
    )
    assert unsafe.status_code == 404
    assert unsafe.json()["schema_version"] == "LOCAL_API_ERROR_V1"
    assert unsafe.json()["error_code"] == "API_RESOURCE_NOT_FOUND"
    assert "location" not in unsafe.headers


def test_workflow_event_cursor_is_bounded_before_integer_conversion(
    m1_007_fixture: dict[str, Any],
) -> None:
    client, _ = _runtime(m1_007_fixture)
    path = "/api/v1/analysis-workflows/UNKNOWN-WORKFLOW/events"

    signed_64_boundary = client.get(
        path,
        headers={"Last-Event-ID": "9223372036854775807"},
    )
    assert signed_64_boundary.status_code == 404
    assert signed_64_boundary.json()["error_code"] == "WORKFLOW_NOT_FOUND"

    for cursor in ("9" * 20, "9223372036854775808", "01", "-1", ""):
        response = client.get(path, headers={"Last-Event-ID": cursor})
        assert response.status_code == 422
        assert response.json() == {
            "schema_version": "LOCAL_API_ERROR_V1",
            "error_code": "WORKFLOW_EVENT_CURSOR_INVALID",
            "remediation_code": "RECONNECT_WORKFLOW_EVENTS",
            "field": "last_event_id",
            "retryable": True,
        }


def test_executable_openapi_contains_only_accepted_resources_and_one_secret_field(
    m1_007_fixture: dict[str, Any],
) -> None:
    _, app = _runtime(m1_007_fixture)
    schema = app.openapi()
    assert schema["info"]["version"] == api_schemas.LOCAL_API_VERSION
    expected = {(resource.path, resource.method.value.lower()) for resource in API_RESOURCES}
    observed = {
        (path, method) for path, operations in schema["paths"].items() for method in operations
    }
    assert observed == expected

    components = schema["components"]["schemas"]
    credential_models = [
        name
        for name, component in components.items()
        if "credential" in component.get("properties", {})
    ]
    assert credential_models == ["CredentialSetupRequest"]
    assert components["CredentialSetupRequest"]["properties"]["credential"]["format"] == (
        "password"
    )
    assert components["CredentialSetupRequest"]["additionalProperties"] is False
    assert all(
        component.get("additionalProperties") is False
        for component in components.values()
        if component.get("type") == "object"
    )


def test_every_public_json_contract_is_versioned_and_finitely_bounded(
    m1_007_fixture: dict[str, Any],
) -> None:
    _, app = _runtime(m1_007_fixture)
    components = app.openapi()["components"]["schemas"]
    versioned_roots = {
        "ApiErrorResponse",
        "AttemptResponse",
        "CredentialConnectionResponse",
        "CredentialSetupRequest",
        "DashboardResponse",
        "PortfolioIntentRequest",
        "PortfolioIntentValidationResponse",
        "ReportRenderRequest",
        "ReportRenderResponse",
        "ResolvedPortfolioIntentResponse",
        "StaleCacheConsentRequest",
        "WorkflowCancelRequest",
        "WorkflowResponse",
        "WorkflowStartRequest",
    }
    assert versioned_roots <= components.keys()
    for name in versioned_roots:
        version_schema = components[name]["properties"]["schema_version"]
        assert type(version_schema.get("const")) is str

    event_version = api_schemas.WorkflowEventResponse.model_json_schema()["properties"][
        "schema_version"
    ]
    assert event_version["const"] == "WORKFLOW_EVENT_V1"

    def walk(value: object) -> list[dict[str, Any]]:
        if isinstance(value, dict):
            nodes = [value]
            for child in value.values():
                nodes.extend(walk(child))
            return nodes
        if isinstance(value, list):
            nodes = []
            for child in value:
                nodes.extend(walk(child))
            return nodes
        return []

    public_schemas = dict(components)
    public_schemas["WorkflowEventResponse"] = api_schemas.WorkflowEventResponse.model_json_schema()
    for name, component in public_schemas.items():
        for node in walk(component):
            if node.get("type") == "string":
                assert "maxLength" in node or node.get("format") in {"date", "date-time"}, (
                    f"unbounded public string in {name}: {node}"
                )
            if node.get("type") == "array":
                assert 1 <= node.get("maxItems", 0) <= api_schemas.MAX_PUBLIC_COLLECTION_ITEMS, (
                    f"incorrect public list cap in {name}: {node}"
                )
            if node.get("type") == "object" and isinstance(node.get("additionalProperties"), dict):
                assert (
                    1 <= node.get("maxProperties", 0) <= api_schemas.MAX_PUBLIC_COLLECTION_ITEMS
                ), f"incorrect public dict cap in {name}: {node}"

    for path, operations in app.openapi()["paths"].items():
        for operation in operations.values():
            for parameter in operation.get("parameters", []):
                for node in walk(parameter["schema"]):
                    if node.get("type") == "string":
                        assert "maxLength" in node, (
                            f"unbounded public parameter in {path}: {parameter}"
                        )


def test_unexpected_internal_exception_is_redacted_at_the_http_boundary(
    m1_007_fixture: dict[str, Any],
) -> None:
    private_value = "synthetic-private-provider-body"

    class MaliciousResolver:
        def resolve(self, intent: Any) -> Any:
            del intent
            raise RuntimeError(private_value)

    service = application_service(m1_007_fixture, resolver=MaliciousResolver())
    app = create_loopback_app(
        service,
        security_context=LoopbackSecurityContext(CSRF_VALUE),
    )
    client = LocalAsgiClient(app)
    response = client.post(
        "/api/v1/portfolio-intents:resolve",
        json=_intent_payload(),
        headers=_unsafe_headers(),
    )
    assert response.status_code == 500
    assert response.json()["error_code"] == "INTERNAL_APPLICATION_ERROR"
    assert private_value not in response.text
    assert "runtimeerror" not in response.text.lower()


def _failed_provider_attempt(
    endpoint: ProviderEndpoint,
    code: str,
    remediation: str,
    ordinal: int,
) -> ProviderCallAttempt:
    return ProviderCallAttempt(
        provider_call_id=f"CALL-PROVIDER-FAILURE-{ordinal}",
        endpoint_id=endpoint.value,
        retry_ordinal=ordinal,
        retrieval_instant=datetime(2026, 8, 16, 12, ordinal, tzinfo=UTC),
        success=False,
        safe_response_metadata=SafeResponseMetadata(
            status_family=4,
            byte_count=0,
            endpoint_id=endpoint.value,
            provider_request_id=f"PRIVATE-REQUEST-{ordinal}",
        ),
        failure_code=FailureCode(code),
        remediation_code=FailureCode(remediation),
    )


@pytest.mark.parametrize(
    ("attempts", "expected"),
    [
        (
            (
                _failed_provider_attempt(
                    ProviderEndpoint.TIINGO_METADATA,
                    "PROVIDER_AUTHENTICATION_FAILED",
                    "CHECK_PROVIDER_TOKEN",
                    0,
                ),
            ),
            {
                "schema_version": "LOCAL_API_ERROR_V1",
                "error_code": "PROVIDER_AUTHENTICATION_FAILED",
                "remediation_code": "CHECK_PROVIDER_TOKEN",
                "field": "provider.tiingo_metadata",
                "retryable": False,
            },
        ),
        (
            (
                _failed_provider_attempt(
                    ProviderEndpoint.OPENFIGI_MAPPING,
                    "PROVIDER_AUTHENTICATION_FAILED",
                    "CHECK_PROVIDER_TOKEN",
                    0,
                ),
            ),
            {
                "schema_version": "LOCAL_API_ERROR_V1",
                "error_code": "PROVIDER_UNAVAILABLE",
                "remediation_code": "RETRY_LATER_OR_CONTACT_PROVIDER",
                "field": "provider.openfigi_mapping",
                "retryable": False,
            },
        ),
        (
            (
                _failed_provider_attempt(
                    ProviderEndpoint.OPENFIGI_MAPPING,
                    "PROVIDER_RATE_LIMITED",
                    "RETRY_AFTER_PROVIDER_WINDOW",
                    0,
                ),
                _failed_provider_attempt(
                    ProviderEndpoint.OPENFIGI_MAPPING,
                    "PROVIDER_RETRY_EXHAUSTED",
                    "RETRY_LATER_OR_CONTACT_PROVIDER",
                    1,
                ),
            ),
            {
                "schema_version": "LOCAL_API_ERROR_V1",
                "error_code": "PROVIDER_RATE_LIMITED",
                "remediation_code": "RETRY_AFTER_PROVIDER_WINDOW",
                "field": "provider.openfigi_mapping",
                "retryable": True,
            },
        ),
        (
            (
                _failed_provider_attempt(
                    ProviderEndpoint.TIINGO_CATALOG,
                    "PROVIDER_RESPONSE_MALFORMED",
                    "RETRY_LATER_OR_CONTACT_PROVIDER",
                    0,
                ),
            ),
            {
                "schema_version": "LOCAL_API_ERROR_V1",
                "error_code": "PROVIDER_RESPONSE_INVALID",
                "remediation_code": "CHECK_FOR_APPLICATION_UPDATE",
                "field": "provider.tiingo_catalog",
                "retryable": False,
            },
        ),
        (
            (
                _failed_provider_attempt(
                    ProviderEndpoint.TIINGO_METADATA,
                    "PROVIDER_HTTP_ERROR",
                    "RETRY_LATER_OR_CONTACT_PROVIDER",
                    0,
                ),
                _failed_provider_attempt(
                    ProviderEndpoint.TIINGO_METADATA,
                    "PROVIDER_RETRY_EXHAUSTED",
                    "RETRY_LATER_OR_CONTACT_PROVIDER",
                    1,
                ),
            ),
            {
                "schema_version": "LOCAL_API_ERROR_V1",
                "error_code": "PROVIDER_UNAVAILABLE",
                "remediation_code": "RETRY_LATER_OR_CONTACT_PROVIDER",
                "field": "provider.tiingo_metadata",
                "retryable": True,
            },
        ),
        (
            (
                _failed_provider_attempt(
                    ProviderEndpoint.OPENFIGI_MAPPING,
                    "PROVIDER_CONNECTION_FAILED",
                    "RETRY_UNDER_POLICY",
                    0,
                ),
                _failed_provider_attempt(
                    ProviderEndpoint.OPENFIGI_MAPPING,
                    "PROVIDER_RETRY_EXHAUSTED",
                    "RETRY_LATER_OR_CONTACT_PROVIDER",
                    1,
                ),
            ),
            {
                "schema_version": "LOCAL_API_ERROR_V1",
                "error_code": "PROVIDER_NETWORK_UNAVAILABLE",
                "remediation_code": "CHECK_NETWORK_AND_RETRY",
                "field": "provider.openfigi_mapping",
                "retryable": True,
            },
        ),
        (
            (
                _failed_provider_attempt(
                    ProviderEndpoint.TIINGO_CATALOG,
                    "PROVIDER_TLS_FAILED",
                    "VERIFY_SYSTEM_TIME_AND_TRUST_STORE",
                    0,
                ),
            ),
            {
                "schema_version": "LOCAL_API_ERROR_V1",
                "error_code": "PROVIDER_TLS_FAILED",
                "remediation_code": "VERIFY_SYSTEM_TIME_AND_TRUST_STORE",
                "field": "provider.tiingo_catalog",
                "retryable": False,
            },
        ),
    ],
)
def test_resolution_provider_failures_are_safely_classified_at_the_http_boundary(
    m1_007_fixture: dict[str, Any],
    attempts: tuple[ProviderCallAttempt, ...],
    expected: dict[str, object],
) -> None:
    class FailedResolution:
        def resolve(self, intent: Any) -> Any:
            del intent
            raise ResolutionSourceFailure(attempts)

    service = application_service(m1_007_fixture, resolver=FailedResolution())
    app = create_loopback_app(
        service,
        security_context=LoopbackSecurityContext(CSRF_VALUE),
    )
    response = LocalAsgiClient(app).post(
        "/api/v1/portfolio-intents:resolve",
        json=_intent_payload(),
        headers=_unsafe_headers(),
    )

    assert response.status_code == 503
    assert response.json() == expected
    assert "PRIVATE-REQUEST" not in response.text
