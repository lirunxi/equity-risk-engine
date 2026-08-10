"""Bounded Requests transport with safe immutable physical-call lineage."""

import re
import time
from collections.abc import Callable, Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol, cast
from urllib.parse import quote
from uuid import uuid4

import requests

from equity_risk_engine.acquisition.contracts import (
    ProviderCallAttempt,
    ProviderRequestFailure,
    SafeResponseMetadata,
    sha256_bytes_id,
)
from equity_risk_engine.domain.vocabulary import FailureCode

from .metadata import (
    CONNECT_TIMEOUT_SECONDS,
    ENDPOINTS,
    MAX_PHYSICAL_CALLS,
    MAX_RETRY_AFTER_SECONDS,
    READ_TIMEOUT_SECONDS,
    RESPONSE_READ_DEADLINE_SECONDS,
    RETRY_DELAYS_SECONDS,
    EndpointDefinition,
    ProviderEndpoint,
)

ProviderTransportError = ProviderRequestFailure

_TICKER = re.compile(r"^[A-Z0-9-]{1,20}$", re.ASCII)
_SAFE_HEADER_NAME_LENGTH = 128
_SAFE_HEADER_VALUE_LENGTH = 4096
_CHUNK_SIZE = 64 * 1024


class _Response(Protocol):
    status_code: int
    headers: Mapping[str, str]

    def iter_content(self, chunk_size: int) -> Iterable[bytes]: ...

    def close(self) -> None: ...


class _Session(Protocol):
    trust_env: bool

    def request(self, method: str, url: str, **kwargs: Any) -> object: ...


@dataclass(frozen=True, slots=True, repr=False)
class WireCallResult:
    """One bounded ephemeral response plus safe lineage for every physical call."""

    body: bytes
    attempts: tuple[ProviderCallAttempt, ...]

    def __post_init__(self) -> None:
        if (
            type(self.body) is not bytes
            or type(self.attempts) is not tuple
            or not self.attempts
            or any(type(attempt) is not ProviderCallAttempt for attempt in self.attempts)
            or tuple(attempt.retry_ordinal for attempt in self.attempts)
            != tuple(range(len(self.attempts)))
            or len({attempt.provider_call_id for attempt in self.attempts}) != len(self.attempts)
            or len({attempt.endpoint_id for attempt in self.attempts}) != 1
            or not self.attempts[-1].success
            or self.attempts[-1].raw_response_digest != sha256_bytes_id(self.body)
            or self.attempts[-1].safe_response_metadata is None
            or self.attempts[-1].safe_response_metadata.byte_count != len(self.body)
        ):
            raise ValueError("successful wire result is invalid")

    def __repr__(self) -> str:
        return f"WireCallResult(body=<bounded bytes>, attempts={self.attempts!r})"


def _failure(
    code: str,
    remediation: str,
    attempts: tuple[ProviderCallAttempt, ...] = (),
) -> ProviderRequestFailure:
    return ProviderRequestFailure(
        code=FailureCode(code),
        remediation_code=FailureCode(remediation),
        attempts=attempts,
    )


def _safe_header(headers: Mapping[str, str], names: tuple[str, ...]) -> str | None:
    for name in names:
        if len(name) > _SAFE_HEADER_NAME_LENGTH:
            continue
        value = headers.get(name)
        if value is None:
            continue
        if (
            type(value) is str
            and 0 < len(value) <= _SAFE_HEADER_VALUE_LENGTH
            and value.isascii()
            and all(character not in value for character in "\r\n")
        ):
            return value
    return None


def _nonnegative_header(headers: Mapping[str, str], names: tuple[str, ...]) -> int | None:
    value = _safe_header(headers, names)
    if value is None or not value.isdigit():
        return None
    parsed = int(value)
    return parsed if parsed <= (2**63 - 1) else None


def _provider_request_id(headers: Mapping[str, str]) -> str | None:
    value = _safe_header(headers, ("X-Request-ID", "Request-ID", "X-Tiingo-Request-ID"))
    if value is None or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", value):
        return None
    return value


def _metadata(
    endpoint_id: str,
    *,
    status_code: int,
    byte_count: int,
    headers: Mapping[str, str],
    elapsed_milliseconds: int,
) -> SafeResponseMetadata:
    retry_after = _nonnegative_header(headers, ("Retry-After",))
    return SafeResponseMetadata(
        status_family=max(1, min(5, status_code // 100)),
        byte_count=byte_count,
        provider_request_id=_provider_request_id(headers),
        rate_limit_remaining=_nonnegative_header(
            headers,
            ("X-RateLimit-Remaining", "X-Rate-Limit-Remaining"),
        ),
        endpoint_id=endpoint_id,
        retry_after_seconds=retry_after,
        rate_limit_reset_seconds=_nonnegative_header(
            headers,
            ("X-RateLimit-Reset", "X-Rate-Limit-Reset"),
        ),
        elapsed_milliseconds=elapsed_milliseconds,
    )


def _retry_delay(headers: Mapping[str, str], retry_ordinal: int) -> float:
    retry_after = _nonnegative_header(headers, ("Retry-After",))
    if retry_after is not None and retry_after <= MAX_RETRY_AFTER_SECONDS:
        return float(retry_after)
    return RETRY_DELAYS_SECONDS[retry_ordinal]


def _translated_url(
    definition: EndpointDefinition,
    path_values: Mapping[str, str],
) -> str:
    expected = {"ticker"} if "{ticker}" in definition.url_template else set()
    if set(path_values) != expected:
        raise _failure(
            "PROVIDER_REQUEST_INVALID",
            "CONTACT_APPLICATION_SUPPORT",
        )
    if not expected:
        return definition.url_template
    ticker = path_values["ticker"]
    if type(ticker) is not str or _TICKER.fullmatch(ticker) is None:
        raise _failure(
            "PROVIDER_REQUEST_INVALID",
            "CONTACT_APPLICATION_SUPPORT",
        )
    return definition.url_template.format(ticker=quote(ticker, safe="-"))


def _validate_json_body(endpoint: ProviderEndpoint, value: object) -> object:
    if endpoint is not ProviderEndpoint.OPENFIGI_MAPPING:
        if value is not None:
            raise _failure("PROVIDER_REQUEST_INVALID", "CONTACT_APPLICATION_SUPPORT")
        return None
    if not isinstance(value, list) or not 1 <= len(value) <= 5:
        raise _failure("PROVIDER_REQUEST_INVALID", "CONTACT_APPLICATION_SUPPORT")
    allowed = {"idType", "idValue", "exchCode", "marketSecDes"}
    checked: list[dict[str, str]] = []
    for job in value:
        if not isinstance(job, dict) or set(job) != allowed:
            raise _failure("PROVIDER_REQUEST_INVALID", "CONTACT_APPLICATION_SUPPORT")
        row = cast(dict[object, object], job)
        if any(type(item) is not str or not item or len(item) > 64 for item in row.values()):
            raise _failure("PROVIDER_REQUEST_INVALID", "CONTACT_APPLICATION_SUPPORT")
        if row["idType"] != "TICKER" or row["exchCode"] != "US" or row["marketSecDes"] != "Equity":
            raise _failure("PROVIDER_REQUEST_INVALID", "CONTACT_APPLICATION_SUPPORT")
        checked.append(cast(dict[str, str], dict(row)))
    return checked


def _validate_params(endpoint: ProviderEndpoint, value: Mapping[str, str]) -> dict[str, str]:
    if endpoint is not ProviderEndpoint.TIINGO_PRICES:
        if value:
            raise _failure("PROVIDER_REQUEST_INVALID", "CONTACT_APPLICATION_SUPPORT")
        return {}
    if set(value) != {"startDate", "endDate"}:
        raise _failure("PROVIDER_REQUEST_INVALID", "CONTACT_APPLICATION_SUPPORT")
    try:
        start = datetime.strptime(value["startDate"], "%Y-%m-%d").date()
        end = datetime.strptime(value["endDate"], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        raise _failure("PROVIDER_REQUEST_INVALID", "CONTACT_APPLICATION_SUPPORT") from None
    if start > end:
        raise _failure("PROVIDER_REQUEST_INVALID", "CONTACT_APPLICATION_SUPPORT")
    return dict(value)


def _authorization_header(endpoint: ProviderEndpoint, token: str | None) -> dict[str, str]:
    requires_token = endpoint in {ProviderEndpoint.TIINGO_METADATA, ProviderEndpoint.TIINGO_PRICES}
    if not requires_token:
        if token is not None:
            raise _failure("PROVIDER_REQUEST_INVALID", "CONTACT_APPLICATION_SUPPORT")
        return {"Accept": "application/json"}
    if (
        type(token) is not str
        or not token
        or len(token) > _SAFE_HEADER_VALUE_LENGTH - len("Token ")
        or not token.isascii()
        or any(not 33 <= ord(character) <= 126 for character in token)
    ):
        raise _failure("PROVIDER_REQUEST_INVALID", "CONTACT_APPLICATION_SUPPORT")
    return {"Accept": "application/json", "Authorization": f"Token {token}"}


def _outcome_for_exception(exc: BaseException) -> tuple[str, str, bool]:
    if isinstance(exc, requests.exceptions.SSLError):
        return "PROVIDER_TLS_FAILED", "VERIFY_SYSTEM_TIME_AND_TRUST_STORE", False
    if isinstance(exc, requests.exceptions.ConnectTimeout):
        return "PROVIDER_CONNECT_TIMEOUT", "RETRY_UNDER_POLICY", True
    if isinstance(exc, requests.exceptions.ReadTimeout | requests.exceptions.Timeout):
        return "PROVIDER_READ_TIMEOUT", "RETRY_UNDER_POLICY", True
    if isinstance(exc, requests.exceptions.ConnectionError):
        if exc.args and type(exc.args[0]).__name__ == "ReadTimeoutError":
            return "PROVIDER_READ_TIMEOUT", "RETRY_UNDER_POLICY", True
        return "PROVIDER_CONNECTION_FAILED", "RETRY_UNDER_POLICY", True
    if isinstance(exc, requests.exceptions.TooManyRedirects):
        return "PROVIDER_REDIRECT_REJECTED", "CHECK_PROVIDER_ENDPOINT_STATUS", False
    return (
        "PROVIDER_RESPONSE_MALFORMED",
        "RETRY_LATER_OR_CONTACT_PROVIDER",
        False,
    )


def _http_outcome(status_code: int) -> tuple[str, str, bool]:
    if status_code in {401, 403}:
        return "PROVIDER_AUTHENTICATION_FAILED", "CHECK_PROVIDER_TOKEN", False
    if 300 <= status_code <= 399:
        return "PROVIDER_REDIRECT_REJECTED", "CHECK_PROVIDER_ENDPOINT_STATUS", False
    if status_code == 429:
        return "PROVIDER_RATE_LIMITED", "RETRY_AFTER_PROVIDER_WINDOW", True
    if status_code in {500, 502, 503, 504}:
        return "PROVIDER_HTTP_ERROR", "RETRY_LATER_OR_CONTACT_PROVIDER", True
    return "PROVIDER_HTTP_ERROR", "RETRY_LATER_OR_CONTACT_PROVIDER", False


class ProviderWireClient:
    """Only production wire caller: fixed HTTPS endpoints and bounded retry behavior."""

    def __init__(
        self,
        *,
        session: _Session | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleeper: Callable[[float], None] = time.sleep,
        call_id_factory: Callable[[], str] = lambda: f"PROVIDER-CALL-{uuid4().hex.upper()}",
    ) -> None:
        if session is None:
            requests_session = requests.Session()
            requests_session.mount("https://", requests.adapters.HTTPAdapter(max_retries=0))
            owned_session = cast(_Session, requests_session)
        else:
            owned_session = session
        owned_session.trust_env = False
        self._session = owned_session
        self._monotonic = monotonic
        self._wall_clock = wall_clock
        self._sleeper = sleeper
        self._call_id_factory = call_id_factory

    def call(
        self,
        endpoint: ProviderEndpoint,
        *,
        path_values: Mapping[str, str] | None = None,
        params: Mapping[str, str] | None = None,
        json_body: object = None,
        authorization_token: str | None = None,
    ) -> WireCallResult:
        """Execute one logical request and retain every bounded physical attempt."""

        if type(endpoint) is not ProviderEndpoint:
            raise _failure("PROVIDER_ENDPOINT_NOT_ALLOWED", "CONTACT_APPLICATION_SUPPORT")
        definition = ENDPOINTS[endpoint]
        url = _translated_url(definition, {} if path_values is None else path_values)
        checked_body = _validate_json_body(endpoint, json_body)
        checked_params = _validate_params(endpoint, {} if params is None else params)
        headers = _authorization_header(endpoint, authorization_token)
        attempts: list[ProviderCallAttempt] = []

        for ordinal in range(MAX_PHYSICAL_CALLS):
            call_id = self._call_id_factory()
            retrieval = self._wall_clock()
            started = self._monotonic()
            response: _Response | None = None
            chunks: list[bytes] = []
            byte_count = 0
            try:
                response = cast(
                    _Response,
                    self._session.request(
                        definition.method,
                        url,
                        allow_redirects=False,
                        verify=True,
                        timeout=(CONNECT_TIMEOUT_SECONDS, READ_TIMEOUT_SECONDS),
                        stream=True,
                        headers=headers,
                        params=checked_params or None,
                        json=checked_body,
                    ),
                )
                status = response.status_code
                if type(status) is not int or not 100 <= status <= 599:
                    raise ValueError("invalid synthetic response status")
                if not 200 <= status <= 299:
                    code, remediation, retryable = _http_outcome(status)
                    terminal_exhaustion = retryable and ordinal == MAX_PHYSICAL_CALLS - 1
                    if terminal_exhaustion:
                        code, remediation = (
                            "PROVIDER_RETRY_EXHAUSTED",
                            "RETRY_LATER_OR_CONTACT_PROVIDER",
                        )
                    elapsed = max(0, round((self._monotonic() - started) * 1000))
                    safe = _metadata(
                        endpoint.value,
                        status_code=status,
                        byte_count=0,
                        headers=response.headers,
                        elapsed_milliseconds=elapsed,
                    )
                    attempts.append(
                        ProviderCallAttempt(
                            provider_call_id=call_id,
                            endpoint_id=endpoint.value,
                            retry_ordinal=ordinal,
                            retrieval_instant=retrieval,
                            success=False,
                            safe_response_metadata=safe,
                            failure_code=FailureCode(code),
                            remediation_code=FailureCode(remediation),
                        )
                    )
                    if not retryable or terminal_exhaustion:
                        raise _failure(code, remediation, tuple(attempts))
                    self._sleeper(_retry_delay(response.headers, ordinal))
                    continue

                try:
                    for chunk in response.iter_content(chunk_size=_CHUNK_SIZE):
                        if self._monotonic() - started > RESPONSE_READ_DEADLINE_SECONDS:
                            raise requests.exceptions.ReadTimeout
                        if type(chunk) is not bytes:
                            raise ValueError("invalid synthetic response chunk")
                        if not chunk:
                            continue
                        byte_count += len(chunk)
                        chunks.append(chunk)
                        if byte_count > definition.maximum_body_bytes:
                            raise OverflowError
                    if self._monotonic() - started > RESPONSE_READ_DEADLINE_SECONDS:
                        raise requests.exceptions.ReadTimeout
                except OverflowError:
                    elapsed = max(0, round((self._monotonic() - started) * 1000))
                    body = b"".join(chunks)
                    safe = _metadata(
                        endpoint.value,
                        status_code=status,
                        byte_count=byte_count,
                        headers=response.headers,
                        elapsed_milliseconds=elapsed,
                    )
                    attempts.append(
                        ProviderCallAttempt(
                            provider_call_id=call_id,
                            endpoint_id=endpoint.value,
                            retry_ordinal=ordinal,
                            retrieval_instant=retrieval,
                            success=False,
                            safe_response_metadata=safe,
                            raw_response_digest=sha256_bytes_id(body),
                            failure_code=FailureCode("PROVIDER_RESPONSE_OVERSIZED"),
                            remediation_code=FailureCode("CONTACT_PROVIDER_SUPPORT"),
                        )
                    )
                    raise _failure(
                        "PROVIDER_RESPONSE_OVERSIZED",
                        "CONTACT_PROVIDER_SUPPORT",
                        tuple(attempts),
                    ) from None
                except requests.exceptions.ReadTimeout:
                    elapsed = max(0, round((self._monotonic() - started) * 1000))
                    body = b"".join(chunks)
                    terminal = ordinal == MAX_PHYSICAL_CALLS - 1
                    code = "PROVIDER_RETRY_EXHAUSTED" if terminal else "PROVIDER_READ_TIMEOUT"
                    remediation = (
                        "RETRY_LATER_OR_CONTACT_PROVIDER" if terminal else "RETRY_UNDER_POLICY"
                    )
                    safe = _metadata(
                        endpoint.value,
                        status_code=status,
                        byte_count=byte_count,
                        headers=response.headers,
                        elapsed_milliseconds=elapsed,
                    )
                    attempts.append(
                        ProviderCallAttempt(
                            provider_call_id=call_id,
                            endpoint_id=endpoint.value,
                            retry_ordinal=ordinal,
                            retrieval_instant=retrieval,
                            success=False,
                            safe_response_metadata=safe,
                            raw_response_digest=None if not body else sha256_bytes_id(body),
                            failure_code=FailureCode(code),
                            remediation_code=FailureCode(remediation),
                        )
                    )
                    if terminal:
                        raise _failure(code, remediation, tuple(attempts)) from None
                    self._sleeper(RETRY_DELAYS_SECONDS[ordinal])
                    continue

                body = b"".join(chunks)
                elapsed = max(0, round((self._monotonic() - started) * 1000))
                safe = _metadata(
                    endpoint.value,
                    status_code=status,
                    byte_count=len(body),
                    headers=response.headers,
                    elapsed_milliseconds=elapsed,
                )
                attempts.append(
                    ProviderCallAttempt(
                        provider_call_id=call_id,
                        endpoint_id=endpoint.value,
                        retry_ordinal=ordinal,
                        retrieval_instant=retrieval,
                        success=True,
                        safe_response_metadata=safe,
                        raw_response_digest=sha256_bytes_id(body),
                    )
                )
                return WireCallResult(body, tuple(attempts))
            except ProviderRequestFailure:
                raise
            except Exception as exc:
                code, remediation, retryable = _outcome_for_exception(exc)
                terminal = retryable and ordinal == MAX_PHYSICAL_CALLS - 1
                if terminal:
                    code, remediation = (
                        "PROVIDER_RETRY_EXHAUSTED",
                        "RETRY_LATER_OR_CONTACT_PROVIDER",
                    )
                exception_metadata: SafeResponseMetadata | None = None
                partial_body = b"".join(chunks)
                if (
                    response is not None
                    and type(response.status_code) is int
                    and 100 <= response.status_code <= 599
                ):
                    exception_metadata = _metadata(
                        endpoint.value,
                        status_code=response.status_code,
                        byte_count=byte_count,
                        headers=response.headers,
                        elapsed_milliseconds=max(
                            0,
                            round((self._monotonic() - started) * 1000),
                        ),
                    )
                attempts.append(
                    ProviderCallAttempt(
                        provider_call_id=call_id,
                        endpoint_id=endpoint.value,
                        retry_ordinal=ordinal,
                        retrieval_instant=retrieval,
                        success=False,
                        safe_response_metadata=exception_metadata,
                        raw_response_digest=(
                            None if not partial_body else sha256_bytes_id(partial_body)
                        ),
                        failure_code=FailureCode(code),
                        remediation_code=FailureCode(remediation),
                    )
                )
                if not retryable or terminal:
                    raise _failure(code, remediation, tuple(attempts)) from None
                self._sleeper(RETRY_DELAYS_SECONDS[ordinal])
            finally:
                if response is not None:
                    with suppress(Exception):
                        response.close()
        raise AssertionError("bounded provider retry loop did not terminate")
