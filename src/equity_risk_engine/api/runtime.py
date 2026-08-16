"""Strict FastAPI translation for the single-user LOCAL_LOOPBACK_API_V1 surface."""

from __future__ import annotations

import re
import secrets
from hmac import compare_digest
from typing import Annotated, Any, Final, cast

import uvicorn
from fastapi import FastAPI, Header
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import SecretStr
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.types import ASGIApp

from equity_risk_engine.acquisition.contracts import (
    AcquisitionContractError,
    ProviderRequestFailure,
)
from equity_risk_engine.acquisition.credentials import (
    CredentialConnectionStatus,
    CredentialCustodyError,
)
from equity_risk_engine.acquisition.providers import ProviderEndpoint, ResolutionSourceFailure
from equity_risk_engine.api.dashboard import DashboardAssetBundle
from equity_risk_engine.api.schemas import (
    LOCAL_API_VERSION,
    ApiErrorResponse,
    AttemptResponse,
    CanonicalPortfolioHoldingResponse,
    CredentialConnectionResponse,
    CredentialSetupRequest,
    CredentialStateToken,
    DashboardResponse,
    IdentifierString,
    JoinedDashboardResponse,
    PendingStaleCacheResponse,
    PortfolioIntentRequest,
    PortfolioIntentValidationResponse,
    ReportRenderRequest,
    ReportRenderResponse,
    ResolvedHoldingResponse,
    ResolvedPortfolioIntentResponse,
    StaleCacheConsentRequest,
    TerminalOutcomeToken,
    WorkflowCancelRequest,
    WorkflowChildResponse,
    WorkflowEventResponse,
    WorkflowResponse,
    WorkflowStartRequest,
)
from equity_risk_engine.application.vertical_slice import (
    LocalApplicationService,
    ReportRuntimeRecord,
    ResolvedPortfolioIntent,
    VerticalSliceError,
    WorkflowRuntimeRecord,
)
from equity_risk_engine.application.workflow import WorkflowContractError
from equity_risk_engine.domain.canonical import canonical_json
from equity_risk_engine.domain.decimal_values import canonical_decimal
from equity_risk_engine.domain.portfolio_intent import (
    RetailPortfolioIntent,
    RetailPortfolioIntentError,
)
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.persistence.contracts import (
    PersistenceContractError,
    SealedPackage,
)

LOOPBACK_BIND_HOST: Final = "127.0.0.1"
CSRF_HEADER_NAME: Final = "X-Equity-Risk-CSRF"
MAX_API_BODY_BYTES: Final = 65_536
CONTENT_SECURITY_POLICY: Final = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self'; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "frame-ancestors 'none'; "
    "form-action 'none'; "
    "frame-src 'none'; "
    "worker-src 'none'; "
    "manifest-src 'self'"
)

_HOST_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^127\.0\.0\.1(?::([1-9][0-9]{0,4}))?$",
    re.ASCII,
)
_SAFE_FIELD_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^[A-Za-z][A-Za-z0-9_.\[\]-]{0,99}$",
    re.ASCII,
)
_STATE_CHANGING_METHODS: Final = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_JSON_BODY_METHODS: Final = frozenset({"POST", "PUT", "PATCH"})
# Bound the public resume cursor to a portable non-negative signed 64-bit value before
# conversion; real workflow sequences are many orders of magnitude smaller.
_MAX_WORKFLOW_EVENT_CURSOR: Final = 9_223_372_036_854_775_807
_MAX_WORKFLOW_EVENT_CURSOR_TEXT: Final = str(_MAX_WORKFLOW_EVENT_CURSOR)
_WORKFLOW_EVENT_CURSOR_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^(?:0|[1-9][0-9]*)$",
    re.ASCII,
)

_ERROR_RESPONSES: Final[dict[int | str, dict[str, Any]]] = {
    400: {"model": ApiErrorResponse},
    403: {"model": ApiErrorResponse},
    404: {"model": ApiErrorResponse},
    405: {"model": ApiErrorResponse},
    409: {"model": ApiErrorResponse},
    413: {"model": ApiErrorResponse},
    415: {"model": ApiErrorResponse},
    422: {"model": ApiErrorResponse},
    500: {"model": ApiErrorResponse},
    503: {"model": ApiErrorResponse},
}


def _safe_field(value: object) -> str:
    if type(value) is not str or _SAFE_FIELD_PATTERN.fullmatch(value) is None:
        return "request"
    lowered = value.lower()
    if any(token in lowered for token in ("token", "secret", "password", "authorization")):
        return "credential"
    return value


def _error_model(
    code: str,
    remediation: str,
    field: str,
    *,
    retryable: bool = False,
) -> ApiErrorResponse:
    return ApiErrorResponse(
        error_code=code,
        remediation_code=remediation,
        field=_safe_field(field),
        retryable=retryable,
    )


def _security_error(
    code: str,
    remediation: str,
    field: str,
    status_code: int,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=_error_model(code, remediation, field).model_dump(mode="json"),
    )


def _add_security_headers(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["Permissions-Policy"] = (
        "camera=(), geolocation=(), microphone=(), payment=(), usb=()"
    )


def _header_count(request: Request, name: bytes) -> int:
    return sum(raw_name.lower() == name for raw_name, _ in request.scope["headers"])


def _valid_host(value: str) -> bool:
    match = _HOST_PATTERN.fullmatch(value)
    if match is None:
        return False
    raw_port = match.group(1)
    return raw_port is None or int(raw_port) <= 65_535


class LoopbackSecurityContext:
    """Per-launch CSRF state masked from representations and ordinary API output."""

    __slots__ = ("_csrf_token",)

    def __init__(self, csrf_token: object = None) -> None:
        token = secrets.token_urlsafe(32) if csrf_token is None else csrf_token
        if (
            type(token) is not str
            or not 32 <= len(token) <= 200
            or not token.isascii()
            or any(not 33 <= ord(character) <= 126 for character in token)
        ):
            raise ValueError("loopback security context is invalid")
        self._csrf_token = token

    def __repr__(self) -> str:
        return "LoopbackSecurityContext(csrf_token=<masked per-launch value>)"

    def token_for_trusted_bootstrap(self) -> str:
        """Return the launch value only to M2-008's trusted local bootstrap renderer."""

        return self._csrf_token

    def matches(self, candidate: object) -> bool:
        return type(candidate) is str and compare_digest(self._csrf_token, candidate)


class LoopbackSecurityMiddleware(BaseHTTPMiddleware):
    """Fail closed on non-loopback Host/Origin/CSRF and unbounded API requests."""

    def __init__(self, app: ASGIApp, *, context: LoopbackSecurityContext) -> None:
        super().__init__(app)
        self._context = context

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        is_api = request.url.path.startswith("/api/v1/")
        response: Response
        host = request.headers.get("host", "")
        if _header_count(request, b"host") != 1 or not _valid_host(host):
            response = _security_error(
                "LOOPBACK_HOST_REJECTED",
                "USE_LOCAL_DASHBOARD",
                "host",
                403,
            )
            _add_security_headers(response)
            return response
        origin = request.headers.get("origin")
        if _header_count(request, b"origin") > 1 or (
            origin is not None and origin != f"http://{host}"
        ):
            response = _security_error(
                "ORIGIN_REJECTED",
                "USE_SAME_ORIGIN_REQUEST",
                "origin",
                403,
            )
            _add_security_headers(response)
            return response
        csrf_header_count = _header_count(
            request,
            CSRF_HEADER_NAME.lower().encode("ascii"),
        )
        if csrf_header_count > 1:
            response = _security_error(
                "CSRF_REJECTED",
                "RELOAD_LOCAL_DASHBOARD",
                "csrf",
                403,
            )
            _add_security_headers(response)
            return response
        if is_api:
            if request.scope.get("query_string", b""):
                response = _security_error(
                    "API_QUERY_NOT_ALLOWED",
                    "REMOVE_QUERY_PARAMETERS",
                    "query",
                    400,
                )
                _add_security_headers(response)
                return response
            if request.method == "OPTIONS":
                response = _security_error(
                    "CORS_NOT_ALLOWED",
                    "USE_SAME_ORIGIN_REQUEST",
                    "origin",
                    403,
                )
                _add_security_headers(response)
                return response

            if request.method in _STATE_CHANGING_METHODS:
                csrf = request.headers.get(CSRF_HEADER_NAME)
                if origin is None or csrf_header_count != 1 or not self._context.matches(csrf):
                    response = _security_error(
                        "CSRF_REJECTED",
                        "RELOAD_LOCAL_DASHBOARD",
                        "csrf",
                        403,
                    )
                    _add_security_headers(response)
                    return response

            raw_length = request.headers.get("content-length")
            if raw_length is not None and (
                not raw_length.isascii()
                or not raw_length.isdigit()
                or int(raw_length) > MAX_API_BODY_BYTES
            ):
                response = _security_error(
                    "API_BODY_TOO_LARGE",
                    "REDUCE_REQUEST_SIZE",
                    "request_body",
                    413,
                )
                _add_security_headers(response)
                return response
            content_length = 0 if raw_length is None else int(raw_length)
            if request.method in {"GET", "DELETE"} and content_length != 0:
                response = _security_error(
                    "API_BODY_NOT_ALLOWED",
                    "REMOVE_REQUEST_BODY",
                    "request_body",
                    400,
                )
                _add_security_headers(response)
                return response
            if request.method in _JSON_BODY_METHODS:
                if raw_length is None:
                    response = _security_error(
                        "API_CONTENT_LENGTH_REQUIRED",
                        "SEND_BOUNDED_JSON",
                        "content_length",
                        400,
                    )
                    _add_security_headers(response)
                    return response
                if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != (
                    "application/json"
                ):
                    response = _security_error(
                        "API_MEDIA_TYPE_UNSUPPORTED",
                        "SEND_APPLICATION_JSON",
                        "content_type",
                        415,
                    )
                    _add_security_headers(response)
                    return response
                body = await request.body()
                if len(body) > MAX_API_BODY_BYTES or len(body) != int(raw_length):
                    response = _security_error(
                        "API_BODY_TOO_LARGE",
                        "SEND_BOUNDED_JSON",
                        "request_body",
                        413,
                    )
                    _add_security_headers(response)
                    return response

        try:
            response = await call_next(request)
        except Exception as exc:
            status_code, error = _exception_error(exc)
            response = JSONResponse(
                status_code=status_code,
                content=error.model_dump(mode="json"),
            )
        _add_security_headers(response)
        return response


def _intent(request: PortfolioIntentRequest) -> RetailPortfolioIntent:
    return LocalApplicationService.validate_intent(
        request.portfolio_amount,
        ((row.ticker, row.weight) for row in request.holdings),
    )


def _intent_response(intent: RetailPortfolioIntent) -> PortfolioIntentValidationResponse:
    return PortfolioIntentValidationResponse(
        schema_version="PORTFOLIO_INTENT_VALIDATION_RESPONSE_V1",
        source_intent_id=intent.source_intent_id,
        portfolio_amount=canonical_decimal(intent.portfolio_amount),
        holdings=[
            CanonicalPortfolioHoldingResponse(
                entered_ticker=row.entered_ticker,
                lookup_ticker=row.lookup_ticker,
                weight=canonical_decimal(row.weight),
                allocation_amount=canonical_decimal(allocation),
            )
            for row, allocation in zip(
                intent.holding_rows,
                intent.allocation_amounts,
                strict=True,
            )
        ],
    )


def _credential_response(
    status: CredentialConnectionStatus,
) -> CredentialConnectionResponse:
    payload = status.safe_payload()
    return CredentialConnectionResponse(
        schema_version="TIINGO_CONNECTION_STATUS_RESPONSE_V1",
        provider_id="TIINGO_EOD_V1",
        policy_version=cast(str, payload["policy_version"]),
        state=cast(CredentialStateToken, payload["state"]),
        credential_available=cast(bool, payload["credential_available"]),
        persists_after_process_exit=cast(bool, payload["persists_after_process_exit"]),
        secure_store_available=cast(bool, payload["secure_store_available"]),
        provider_verified=False,
        finding_codes=list(cast(tuple[str, ...], payload["finding_codes"])),
    )


def _resolved_response(
    resolved: ResolvedPortfolioIntent,
) -> ResolvedPortfolioIntentResponse:
    first = resolved.resolution_records[0]
    allocations = resolved.intent.allocation_amounts
    return ResolvedPortfolioIntentResponse(
        schema_version="RESOLVED_PORTFOLIO_INTENT_RESPONSE_V1",
        resolved_intent_id=resolved.resolved_intent_id,
        source_intent_id=resolved.intent.source_intent_id,
        provider_id=first.provider,
        provider_policy_id=first.provider_policy_id,
        resolution_policy_version=first.resolution_policy_version,
        portfolio_amount=canonical_decimal(resolved.intent.portfolio_amount),
        holdings=[
            ResolvedHoldingResponse(
                entered_ticker=source.entered_ticker,
                lookup_ticker=source.lookup_ticker,
                weight=canonical_decimal(source.weight),
                allocation_amount=canonical_decimal(allocation),
                security_id=record.security_id,
                provider_resolution_id=record.provider_resolution_id,
                provider_symbol=record.provider_symbol,
                security_name=record.security_name,
                exchange=record.exchange,
                currency="USD",
                instrument_type="EQUITY",
                active=True,
                effective_from=record.effective_from,
                effective_to=record.effective_to,
                finding_codes=[str(code) for code in record.finding_codes],
            )
            for source, allocation, record in zip(
                resolved.intent.holding_rows,
                allocations,
                resolved.resolution_records,
                strict=True,
            )
        ],
    )


def _pending_stale(record: WorkflowRuntimeRecord) -> PendingStaleCacheResponse | None:
    candidate = record.workflow.pending_stale_candidate
    if candidate is None:
        return None
    return PendingStaleCacheResponse(
        snapshot_id=candidate.snapshot_id,
        snapshot_session_date=candidate.snapshot_session_date,
        latest_finalized_session_date=candidate.latest_finalized_session_date,
        completed_session_age=candidate.completed_session_age,
        calendar_day_age=candidate.calendar_day_age,
        consent_expires_at=candidate.consent_expires_at,
        provider_policy_id=candidate.provider_policy_id,
        fresh_failure_attempt_id=candidate.fresh_failure_attempt_id,
        fresh_failure_code=str(candidate.fresh_failure_code),
        fresh_failure_remediation_code=str(candidate.fresh_failure_remediation_code),
    )


def _workflow_response(record: WorkflowRuntimeRecord) -> WorkflowResponse:
    workflow = record.workflow
    return WorkflowResponse(
        schema_version="ANALYSIS_WORKFLOW_RESPONSE_V1",
        workflow_id=workflow.workflow_id,
        resolved_intent_id=record.resolved_intent_id,
        retry_of_workflow_id=record.retry_of_workflow_id,
        state=workflow.state.value,
        progress_percent=workflow.events[-1].progress_percent,
        outcome=(
            None if workflow.outcome is None else cast(TerminalOutcomeToken, workflow.outcome.value)
        ),
        outcome_code=None if workflow.outcome_code is None else str(workflow.outcome_code),
        terminal_at=workflow.terminal_at,
        result_attempt_ids=list(workflow.result_attempt_ids),
        child_attempts=[
            WorkflowChildResponse(
                calculation_id=child.calculation_id,
                attempt_id=child.attempt_id,
                status=child.status.value,
                sealed=child.sealed,
            )
            for child in workflow.child_attempts
        ],
        pending_stale_cache=_pending_stale(record),
        stale_cache_consent_snapshot_id=workflow.stale_cache_consent_snapshot_id,
    )


def _attempt_response(package: SealedPackage) -> AttemptResponse:
    return AttemptResponse(
        schema_version="SEALED_ATTEMPT_RESPONSE_V1",
        attempt_id=package.attempt_id,
        calculation_id=package.calculation_id,
        status=cast(TerminalOutcomeToken, package.attempt_status.value),
        has_public_financial_result=package.result_envelope.has_public_financial_result,
        failure_code=(
            None
            if package.result_envelope.failure_code is None
            else str(package.result_envelope.failure_code)
        ),
        schema_catalog=dict(package.schema_catalog),
    )


def _report_response(record: ReportRuntimeRecord) -> ReportRenderResponse:
    downloadable = record.status.value in {"COMPLETED", "COMPLETED_WITH_WARNINGS"}
    return ReportRenderResponse(
        schema_version="REPORT_RENDER_RESPONSE_V1",
        source_attempt_id=record.source_attempt_id,
        report_calculation_id=record.report_calculation_id,
        report_attempt_id=record.report_attempt_id,
        status=cast(Any, record.status.value),
        failure_code=None if record.failure_code is None else str(record.failure_code),
        download_path=(
            f"/api/v1/report-renders/{record.report_attempt_id}/content" if downloadable else None
        ),
    )


def _validation_field(exc: RequestValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "request"
    location = errors[0].get("loc", ())
    if not isinstance(location, tuple):
        return "request"
    safe_parts = [str(part) for part in location if part not in {"body", "path", "query"}]
    return _safe_field(".".join(safe_parts) or "request")


def _is_workflow_event_cursor_validation(exc: RequestValidationError) -> bool:
    for error in exc.errors():
        location = error.get("loc", ())
        if (
            isinstance(location, tuple)
            and len(location) == 2
            and location[0] == "header"
            and str(location[1]).lower() == "last-event-id"
        ):
            return True
    return False


def _status_for_code(code: str) -> int:
    if code.endswith("NOT_FOUND") or code in {"SEALED_PACKAGE_ATTEMPT_MISMATCH"}:
        return 404
    if code in {
        "DASHBOARD_PROJECTION_NOT_AVAILABLE",
        "REPORT_CONTENT_NOT_AVAILABLE",
        "REPORT_RENDER_FAILED",
        "REPORT_RENDER_IDENTITY_MISMATCH",
        "REPORT_RENDER_NOT_AVAILABLE",
        "REPORT_RENDER_OUTPUT_INVALID",
        "WORKFLOW_TERMINAL",
        "WORKFLOW_RETRY_INVALID",
        "STALE_CACHE_CONSENT_EXPIRED",
        "STALE_CACHE_CONSENT_INVALID",
    }:
        return 409
    if code.startswith("CREDENTIAL_STORE") or code in {
        "CREDENTIAL_NOT_CONFIGURED",
        "CREDENTIAL_ENVIRONMENT_READ_FAILED",
        "PROVIDER_AUTHENTICATION_FAILED",
        "PROVIDER_NETWORK_UNAVAILABLE",
        "PROVIDER_RESPONSE_INVALID",
        "PROVIDER_TLS_FAILED",
        "PROVIDER_UNAVAILABLE",
        "RESOLUTION_SOURCE_UNAVAILABLE",
        "PROVIDER_QUOTA_INSUFFICIENT",
        "PROVIDER_TIMEOUT",
        "PROVIDER_CONNECTION_FAILED",
        "PROVIDER_RATE_LIMITED",
    }:
        return 503
    if code.startswith("RETAIL_INTENT_") or code.endswith("_INVALID"):
        return 422
    if code.startswith("SEALED_PACKAGE_"):
        return 409
    return 400


_PROVIDER_STAGE_FIELD: Final = {
    ProviderEndpoint.OPENFIGI_MAPPING.value: "provider.openfigi_mapping",
    ProviderEndpoint.TIINGO_CATALOG.value: "provider.tiingo_catalog",
    ProviderEndpoint.TIINGO_METADATA.value: "provider.tiingo_metadata",
}


def _resolution_source_error(
    exc: ResolutionSourceFailure,
) -> tuple[int, ApiErrorResponse]:
    terminal = next((attempt for attempt in reversed(exc.attempts) if not attempt.success), None)
    if terminal is None or terminal.failure_code is None:
        return (
            503,
            _error_model(
                "RESOLUTION_SOURCE_UNAVAILABLE",
                "RETRY_RESOLUTION",
                "resolution_source",
                retryable=True,
            ),
        )

    terminal_code = str(terminal.failure_code)
    source_code = terminal_code
    if terminal_code == "PROVIDER_RETRY_EXHAUSTED":
        prior = next(
            (
                attempt
                for attempt in reversed(exc.attempts)
                if not attempt.success
                and attempt.endpoint_id == terminal.endpoint_id
                and attempt.failure_code is not None
                and str(attempt.failure_code) != "PROVIDER_RETRY_EXHAUSTED"
            ),
            None,
        )
        if prior is not None and prior.failure_code is not None:
            source_code = str(prior.failure_code)

    field = _PROVIDER_STAGE_FIELD.get(terminal.endpoint_id, "resolution_source")
    if (
        source_code == "PROVIDER_AUTHENTICATION_FAILED"
        and terminal.endpoint_id == ProviderEndpoint.TIINGO_METADATA.value
    ):
        error_code, remediation_code, retryable = (
            "PROVIDER_AUTHENTICATION_FAILED",
            "CHECK_PROVIDER_TOKEN",
            False,
        )
    elif source_code == "PROVIDER_AUTHENTICATION_FAILED":
        error_code, remediation_code, retryable = (
            "PROVIDER_UNAVAILABLE",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
            False,
        )
    elif source_code == "PROVIDER_RATE_LIMITED":
        error_code, remediation_code, retryable = (
            "PROVIDER_RATE_LIMITED",
            "RETRY_AFTER_PROVIDER_WINDOW",
            True,
        )
    elif source_code == "PROVIDER_TLS_FAILED":
        error_code, remediation_code, retryable = (
            "PROVIDER_TLS_FAILED",
            "VERIFY_SYSTEM_TIME_AND_TRUST_STORE",
            False,
        )
    elif source_code in {
        "PROVIDER_CONNECT_TIMEOUT",
        "PROVIDER_CONNECTION_FAILED",
        "PROVIDER_READ_TIMEOUT",
    }:
        error_code, remediation_code, retryable = (
            "PROVIDER_NETWORK_UNAVAILABLE",
            "CHECK_NETWORK_AND_RETRY",
            True,
        )
    elif source_code in {
        "PROVIDER_REDIRECT_REJECTED",
        "PROVIDER_RESPONSE_MALFORMED",
        "PROVIDER_RESPONSE_OVERSIZED",
        "PROVIDER_RESPONSE_ROWS_EXCEEDED",
    }:
        error_code, remediation_code, retryable = (
            "PROVIDER_RESPONSE_INVALID",
            "CHECK_FOR_APPLICATION_UPDATE",
            False,
        )
    elif source_code in {"PROVIDER_HTTP_ERROR", "PROVIDER_RETRY_EXHAUSTED"}:
        error_code, remediation_code, retryable = (
            "PROVIDER_UNAVAILABLE",
            "RETRY_LATER_OR_CONTACT_PROVIDER",
            terminal_code == "PROVIDER_RETRY_EXHAUSTED",
        )
    else:
        error_code, remediation_code, retryable = (
            "RESOLUTION_SOURCE_UNAVAILABLE",
            "RETRY_RESOLUTION",
            True,
        )
    return (
        _status_for_code(error_code),
        _error_model(error_code, remediation_code, field, retryable=retryable),
    )


def _exception_error(exc: Exception) -> tuple[int, ApiErrorResponse]:
    if isinstance(exc, VerticalSliceError):
        code = str(exc.code)
        return (
            _status_for_code(code),
            _error_model(
                code,
                str(exc.remediation_code),
                exc.field,
                retryable=exc.retryable,
            ),
        )
    if isinstance(exc, ProviderRequestFailure):
        code = str(exc.code)
        return (
            _status_for_code(code),
            _error_model(
                code,
                str(exc.remediation_code),
                "provider_connection",
                retryable=True,
            ),
        )
    if isinstance(exc, CredentialCustodyError):
        code = str(exc.code)
        retryable = code not in {"CREDENTIAL_INVALID", "CREDENTIAL_REQUEST_INVALID"}
        return (
            _status_for_code(code),
            _error_model(
                code,
                "REVIEW_CREDENTIAL_CUSTODY",
                "credential",
                retryable=retryable,
            ),
        )
    if isinstance(exc, RetailPortfolioIntentError):
        field = exc.field
        if exc.row_index is not None:
            field = f"holdings[{exc.row_index}].{field}"
        return (
            422,
            _error_model(
                str(exc.code),
                "CORRECT_PORTFOLIO_INTENT",
                field,
            ),
        )
    if isinstance(exc, ResolutionSourceFailure):
        return _resolution_source_error(exc)
    if isinstance(exc, AcquisitionContractError):
        code = str(exc.code)
        retryable = code == "RESOLUTION_SOURCE_UNAVAILABLE"
        return (
            _status_for_code(code),
            _error_model(
                code,
                "RETRY_RESOLUTION" if retryable else "CORRECT_PORTFOLIO_INTENT",
                exc.field,
                retryable=retryable,
            ),
        )
    if isinstance(exc, WorkflowContractError):
        code = str(exc.code)
        return (
            _status_for_code(code),
            _error_model(code, "RELOAD_WORKFLOW_STATE", exc.field),
        )
    if isinstance(exc, PersistenceContractError):
        code = str(exc.code)
        return (
            _status_for_code(code),
            _error_model(code, "SELECT_VALID_SEALED_ATTEMPT", exc.field),
        )
    return (
        500,
        _error_model(
            "INTERNAL_APPLICATION_ERROR",
            "RESTART_APPLICATION",
            "application",
        ),
    )


def create_loopback_app(
    service: LocalApplicationService,
    *,
    security_context: LoopbackSecurityContext | None = None,
    dashboard_assets: DashboardAssetBundle | None = None,
) -> FastAPI:
    """Build the closed local API without exposing docs, CORS, or a host override."""

    if type(service) is not LocalApplicationService:
        raise TypeError("loopback application service is invalid")
    if dashboard_assets is not None and type(dashboard_assets) is not DashboardAssetBundle:
        raise TypeError("dashboard asset bundle is invalid")
    context = security_context or LoopbackSecurityContext()
    app = FastAPI(
        title="Equity Risk Engine Local API",
        version=LOCAL_API_VERSION,
        redirect_slashes=False,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.loopback_security_context = context
    app.add_middleware(LoopbackSecurityMiddleware, context=context)

    @app.exception_handler(RequestValidationError)
    async def request_validation_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        del request
        if _is_workflow_event_cursor_validation(exc):
            return JSONResponse(
                status_code=422,
                content=_error_model(
                    "WORKFLOW_EVENT_CURSOR_INVALID",
                    "RECONNECT_WORKFLOW_EVENTS",
                    "last_event_id",
                    retryable=True,
                ).model_dump(mode="json"),
            )
        return JSONResponse(
            status_code=422,
            content=_error_model(
                "API_REQUEST_INVALID",
                "CORRECT_REQUEST",
                _validation_field(exc),
            ).model_dump(mode="json"),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        del request
        if exc.status_code == 404:
            error = _error_model(
                "API_RESOURCE_NOT_FOUND",
                "USE_DOCUMENTED_API_RESOURCE",
                "resource",
            )
        elif exc.status_code == 405:
            error = _error_model(
                "API_METHOD_NOT_ALLOWED",
                "USE_DOCUMENTED_API_METHOD",
                "method",
            )
        else:
            error = _error_model(
                "API_REQUEST_REJECTED",
                "CORRECT_REQUEST",
                "request",
            )
        return JSONResponse(status_code=exc.status_code, content=error.model_dump(mode="json"))

    async def safe_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        del request
        status_code, error = _exception_error(exc)
        return JSONResponse(status_code=status_code, content=error.model_dump(mode="json"))

    for handled_type in (
        VerticalSliceError,
        ProviderRequestFailure,
        CredentialCustodyError,
        RetailPortfolioIntentError,
        AcquisitionContractError,
        WorkflowContractError,
        PersistenceContractError,
    ):
        app.add_exception_handler(handled_type, safe_exception_handler)

    @app.get("/", include_in_schema=False)
    def dashboard_index() -> Response:
        if dashboard_assets is None:
            raise StarletteHTTPException(status_code=404)
        return Response(
            content=dashboard_assets.render_index(context.token_for_trusted_bootstrap()),
            media_type="text/html",
        )

    @app.get("/assets/{asset_name}", include_in_schema=False)
    def dashboard_asset(asset_name: str) -> Response:
        if dashboard_assets is None:
            raise StarletteHTTPException(status_code=404)
        asset = dashboard_assets.read_asset(asset_name)
        if asset is None:
            raise StarletteHTTPException(status_code=404)
        return Response(content=asset.body, media_type=asset.media_type)

    @app.post(
        "/api/v1/portfolio-intents:validate",
        response_model=PortfolioIntentValidationResponse,
        responses=_ERROR_RESPONSES,
    )
    def validate_portfolio_intent(
        request: PortfolioIntentRequest,
    ) -> PortfolioIntentValidationResponse:
        return _intent_response(_intent(request))

    @app.get(
        "/api/v1/provider-connections/tiingo",
        response_model=CredentialConnectionResponse,
        responses=_ERROR_RESPONSES,
    )
    def provider_connection() -> CredentialConnectionResponse:
        return _credential_response(service.credential_status())

    @app.put(
        "/api/v1/provider-connections/tiingo/credential",
        response_model=CredentialConnectionResponse,
        responses=_ERROR_RESPONSES,
    )
    def put_provider_credential(
        request: CredentialSetupRequest,
    ) -> CredentialConnectionResponse:
        credential: SecretStr = request.credential
        status = service.put_credential(
            credential.get_secret_value(),
            persist_to_os_store=request.persist_to_os_store,
        )
        return _credential_response(status)

    @app.delete(
        "/api/v1/provider-connections/tiingo/credential",
        response_model=CredentialConnectionResponse,
        responses=_ERROR_RESPONSES,
    )
    def delete_provider_credential() -> CredentialConnectionResponse:
        return _credential_response(service.delete_credential())

    @app.post(
        "/api/v1/portfolio-intents:resolve",
        response_model=ResolvedPortfolioIntentResponse,
        responses=_ERROR_RESPONSES,
    )
    def resolve_portfolio_intent(
        request: PortfolioIntentRequest,
    ) -> ResolvedPortfolioIntentResponse:
        return _resolved_response(service.resolve_intent(_intent(request)))

    @app.post(
        "/api/v1/analysis-workflows",
        response_model=WorkflowResponse,
        responses=_ERROR_RESPONSES,
    )
    def create_analysis_workflow(request: WorkflowStartRequest) -> WorkflowResponse:
        return _workflow_response(
            service.start_workflow(
                request.resolved_intent_id,
                retry_of_workflow_id=request.retry_of_workflow_id,
            )
        )

    @app.get(
        "/api/v1/analysis-workflows/{workflow_id}",
        response_model=WorkflowResponse,
        responses=_ERROR_RESPONSES,
    )
    def read_analysis_workflow(workflow_id: IdentifierString) -> WorkflowResponse:
        return _workflow_response(service.read_workflow(workflow_id))

    @app.get(
        "/api/v1/analysis-workflows/{workflow_id}/events",
        response_class=Response,
        responses=_ERROR_RESPONSES,
    )
    def read_analysis_workflow_events(
        workflow_id: IdentifierString,
        last_event_id: Annotated[
            str | None,
            Header(alias="Last-Event-ID", min_length=1, max_length=19),
        ] = None,
    ) -> Response:
        if last_event_id is None:
            after = -1
        elif (
            len(last_event_id) <= len(_MAX_WORKFLOW_EVENT_CURSOR_TEXT)
            and _WORKFLOW_EVENT_CURSOR_PATTERN.fullmatch(last_event_id) is not None
            and (
                len(last_event_id) < len(_MAX_WORKFLOW_EVENT_CURSOR_TEXT)
                or last_event_id <= _MAX_WORKFLOW_EVENT_CURSOR_TEXT
            )
        ):
            after = int(last_event_id)
        else:
            raise VerticalSliceError(
                FailureCode("WORKFLOW_EVENT_CURSOR_INVALID"),
                remediation_code=FailureCode("RECONNECT_WORKFLOW_EVENTS"),
                field="last_event_id",
                retryable=True,
            )
        records = []
        for event in service.workflow_events(workflow_id, after_sequence=after):
            payload = WorkflowEventResponse(
                schema_version="WORKFLOW_EVENT_V1",
                workflow_id=workflow_id,
                sequence_number=event.sequence_number,
                state=event.state.value,
                event_at=event.event_at,
                progress_percent=event.progress_percent,
            )
            data = canonical_json(payload.model_dump(mode="json"))
            records.append(f"id: {event.sequence_number}\nevent: workflow\ndata: {data}\n\n")
        return Response(
            content="".join(records),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    @app.post(
        "/api/v1/analysis-workflows/{workflow_id}:use-stale-cache",
        response_model=WorkflowResponse,
        responses=_ERROR_RESPONSES,
    )
    def use_stale_cache(
        workflow_id: IdentifierString,
        request: StaleCacheConsentRequest,
    ) -> WorkflowResponse:
        return _workflow_response(service.use_stale_cache(workflow_id, request.snapshot_id))

    @app.post(
        "/api/v1/analysis-workflows/{workflow_id}:cancel",
        response_model=WorkflowResponse,
        responses=_ERROR_RESPONSES,
    )
    def cancel_workflow(
        workflow_id: IdentifierString,
        request: WorkflowCancelRequest,
    ) -> WorkflowResponse:
        del request
        return _workflow_response(service.cancel_workflow(workflow_id))

    @app.get(
        "/api/v1/attempts/{attempt_id}/dashboard",
        response_model=DashboardResponse | JoinedDashboardResponse,
        responses=_ERROR_RESPONSES,
    )
    def read_attempt_dashboard(
        attempt_id: IdentifierString,
    ) -> DashboardResponse | JoinedDashboardResponse:
        projected = service.read_dashboard(attempt_id)
        if getattr(projected, "schema_version", None) == "DASHBOARD_RESPONSE_V2":
            return JoinedDashboardResponse.model_validate(projected)
        return DashboardResponse.model_validate(projected)

    @app.post(
        "/api/v1/report-renders",
        response_model=ReportRenderResponse,
        responses=_ERROR_RESPONSES,
    )
    def render_report(request: ReportRenderRequest) -> ReportRenderResponse:
        return _report_response(service.render_report(request.attempt_id))

    @app.get(
        "/api/v1/report-renders/{report_attempt_id}/content",
        response_class=Response,
        responses=_ERROR_RESPONSES,
    )
    def read_report_content(report_attempt_id: IdentifierString) -> Response:
        return Response(
            content=service.read_report_content(report_attempt_id),
            media_type="text/html",
            headers={
                "Content-Disposition": 'attachment; filename="equity-risk-report.html"',
            },
        )

    @app.get(
        "/api/v1/attempts/{attempt_id}",
        response_model=AttemptResponse,
        responses=_ERROR_RESPONSES,
    )
    def read_attempt(attempt_id: IdentifierString) -> AttemptResponse:
        return _attempt_response(service.read_attempt(attempt_id))

    return app


def create_loopback_server_config(
    app: FastAPI,
    *,
    port: int,
) -> uvicorn.Config:
    """Create a fixed loopback-only Uvicorn configuration with no proxy trust/logging."""

    if type(app) is not FastAPI or type(port) is not int or not 1 <= port <= 65_535:
        raise ValueError("loopback server configuration is invalid")
    return uvicorn.Config(
        app,
        host=LOOPBACK_BIND_HOST,
        port=port,
        access_log=False,
        proxy_headers=False,
        forwarded_allow_ips=[],
        server_header=False,
        date_header=False,
        ws="none",
        limit_concurrency=32,
        backlog=64,
    )


__all__ = [
    "CONTENT_SECURITY_POLICY",
    "CSRF_HEADER_NAME",
    "LOOPBACK_BIND_HOST",
    "MAX_API_BODY_BYTES",
    "LoopbackSecurityContext",
    "create_loopback_app",
    "create_loopback_server_config",
]
