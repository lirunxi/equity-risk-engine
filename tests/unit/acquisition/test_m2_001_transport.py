from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

import pytest
import requests

from equity_risk_engine.acquisition.providers import (
    OPENFIGI_ATTRIBUTION,
    TIINGO_ATTRIBUTION,
    ProviderEndpoint,
    ProviderTransportError,
    ProviderWireClient,
    preflight_provider_quota,
)
from equity_risk_engine.domain.vocabulary import FailureCode


class FakeResponse:
    def __init__(
        self,
        status_code: int,
        body: bytes = b"",
        headers: dict[str, str] | None = None,
        chunks: Iterable[bytes] | None = None,
        stream_error: BaseException | None = None,
    ) -> None:
        self.status_code = status_code
        self.headers = headers or {}
        self._chunks = tuple(chunks) if chunks is not None else (body,)
        self._stream_error = stream_error
        self.closed = False

    def iter_content(self, chunk_size: int) -> Iterable[bytes]:
        del chunk_size
        yield from self._chunks
        if self._stream_error is not None:
            raise self._stream_error

    def close(self) -> None:
        self.closed = True


class FakeSession:
    def __init__(self, events: list[FakeResponse | BaseException]) -> None:
        self.events = list(events)
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.trust_env = True

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((method, url, kwargs))
        event = self.events.pop(0)
        if isinstance(event, BaseException):
            raise event
        return event


class Times:
    def __init__(self) -> None:
        self.tick = 0.0
        self.instant = datetime(2026, 8, 9, 12, 0, tzinfo=UTC)

    def monotonic(self) -> float:
        self.tick += 0.01
        return self.tick

    def wall(self) -> datetime:
        return self.instant


def _client(
    events: list[FakeResponse | BaseException],
    *,
    sleeps: list[float] | None = None,
) -> tuple[ProviderWireClient, FakeSession]:
    session = FakeSession(events)
    times = Times()
    sleep_log = [] if sleeps is None else sleeps
    serial = iter(("CALL-001", "CALL-002", "CALL-003"))
    return (
        ProviderWireClient(
            session=session,
            monotonic=times.monotonic,
            wall_clock=times.wall,
            sleeper=sleep_log.append,
            call_id_factory=lambda: next(serial),
        ),
        session,
    )


def test_https_call_forces_fixed_host_tls_no_redirect_and_secret_header() -> None:
    token = "synthetic-token-must-not-escape"
    client, session = _client(
        [FakeResponse(200, b'[{"ok":true}]', {"X-Request-ID": "SYNTHETIC-REQ-1"})]
    )

    result = client.call(
        ProviderEndpoint.TIINGO_METADATA,
        path_values={"ticker": "BRK-B"},
        authorization_token=token,
    )

    assert result.body == b'[{"ok":true}]'
    assert len(result.attempts) == 1
    assert result.attempts[0].success
    method, url, kwargs = session.calls[0]
    assert (method, url) == ("GET", "https://api.tiingo.com/tiingo/daily/BRK-B")
    assert kwargs["allow_redirects"] is False
    assert kwargs["verify"] is True
    assert kwargs["timeout"] == (5.0, 20.0)
    assert kwargs["stream"] is True
    assert kwargs["headers"]["Authorization"] == f"Token {token}"
    assert session.trust_env is False
    assert token not in repr(result)
    assert token not in repr(result.attempts)


@pytest.mark.parametrize(
    "token",
    [
        "synthetic token",
        "synthetic\ttoken",
        "synthetic\ntoken",
        "synthetic\x00token",
        "synthetic\x1ftoken",
        "synthetic\x7ftoken",
        "synthetic-é-token",
        "x" * 4_091,
    ],
)
def test_outbound_tiingo_token_requires_exact_graphic_ascii(token: str) -> None:
    client, session = _client([FakeResponse(200, b"ok")])

    with pytest.raises(ProviderTransportError) as captured:
        client.call(
            ProviderEndpoint.TIINGO_METADATA,
            path_values={"ticker": "SYN"},
            authorization_token=token,
        )

    assert captured.value.code == FailureCode("PROVIDER_REQUEST_INVALID")
    assert session.calls == []
    assert token not in str(captured.value)
    assert token not in repr(captured.value)


@pytest.mark.parametrize(
    ("event", "expected", "remediation"),
    [
        (FakeResponse(401), "PROVIDER_AUTHENTICATION_FAILED", "CHECK_PROVIDER_TOKEN"),
        (FakeResponse(403), "PROVIDER_AUTHENTICATION_FAILED", "CHECK_PROVIDER_TOKEN"),
        (
            requests.exceptions.SSLError("synthetic tls"),
            "PROVIDER_TLS_FAILED",
            "VERIFY_SYSTEM_TIME_AND_TRUST_STORE",
        ),
        (FakeResponse(302), "PROVIDER_REDIRECT_REJECTED", "CHECK_PROVIDER_ENDPOINT_STATUS"),
        (FakeResponse(418), "PROVIDER_HTTP_ERROR", "RETRY_LATER_OR_CONTACT_PROVIDER"),
    ],
)
def test_non_retryable_failures_are_typed(
    event: FakeResponse | BaseException,
    expected: str,
    remediation: str,
) -> None:
    client, session = _client([event])

    with pytest.raises(ProviderTransportError) as captured:
        client.call(ProviderEndpoint.TIINGO_CATALOG)

    assert captured.value.code == FailureCode(expected)
    assert captured.value.remediation_code == FailureCode(remediation)
    assert len(captured.value.attempts) == 1
    assert len(session.calls) == 1


def test_retry_policy_preserves_attempts_and_uses_bounded_delays() -> None:
    sleeps: list[float] = []
    client, _ = _client(
        [
            requests.exceptions.ConnectTimeout("synthetic timeout"),
            FakeResponse(429, headers={"Retry-After": "99"}),
            FakeResponse(200, b"recovered"),
        ],
        sleeps=sleeps,
    )

    result = client.call(ProviderEndpoint.TIINGO_CATALOG)

    assert result.body == b"recovered"
    assert sleeps == [1.0, 3.0]
    assert [row.provider_call_id for row in result.attempts] == [
        "CALL-001",
        "CALL-002",
        "CALL-003",
    ]
    assert [row.retry_ordinal for row in result.attempts] == [0, 1, 2]
    assert result.attempts[0].failure_code == FailureCode("PROVIDER_CONNECT_TIMEOUT")
    assert result.attempts[1].failure_code == FailureCode("PROVIDER_RATE_LIMITED")
    assert result.attempts[2].success


def test_valid_retry_after_replaces_fallback_within_cap() -> None:
    sleeps: list[float] = []
    client, _ = _client(
        [FakeResponse(503, headers={"Retry-After": "7"}), FakeResponse(200, b"ok")],
        sleeps=sleeps,
    )

    client.call(
        ProviderEndpoint.OPENFIGI_MAPPING,
        json_body=[
            {
                "idType": "TICKER",
                "idValue": "SYN",
                "exchCode": "US",
                "marketSecDes": "Equity",
            }
        ],
    )

    assert sleeps == [7.0]


def test_malformed_retry_after_uses_fallback_and_unsafe_headers_are_not_retained() -> None:
    sleeps: list[float] = []
    client, _ = _client(
        [
            FakeResponse(
                429,
                headers={
                    "Retry-After": "not-an-integer",
                    "X-Request-ID": "unsafe\nidentifier",
                    "X-RateLimit-Remaining": "-1",
                },
            ),
            FakeResponse(200, b"ok"),
        ],
        sleeps=sleeps,
    )

    result = client.call(ProviderEndpoint.TIINGO_CATALOG)

    assert sleeps == [1.0]
    failed_metadata = result.attempts[0].safe_response_metadata
    assert failed_metadata is not None
    assert failed_metadata.provider_request_id is None
    assert failed_metadata.rate_limit_remaining is None
    assert failed_metadata.retry_after_seconds is None


def test_non_byte_response_chunk_is_malformed_and_does_not_retry() -> None:
    client, session = _client([FakeResponse(200, chunks=("not-bytes",))])  # type: ignore[arg-type]

    with pytest.raises(ProviderTransportError) as captured:
        client.call(ProviderEndpoint.TIINGO_CATALOG)

    assert captured.value.code == FailureCode("PROVIDER_RESPONSE_MALFORMED")
    assert len(session.calls) == 1


def test_total_response_read_deadline_is_bounded_across_streaming() -> None:
    session = FakeSession(
        [FakeResponse(200, b"x"), FakeResponse(200, b"x"), FakeResponse(200, b"x")]
    )
    times = Times()
    serial = iter(("CALL-001", "CALL-002", "CALL-003"))

    def slow_monotonic() -> float:
        times.tick += 31.0
        return times.tick

    client = ProviderWireClient(
        session=session,
        monotonic=slow_monotonic,
        wall_clock=times.wall,
        sleeper=lambda _delay: None,
        call_id_factory=lambda: next(serial),
    )

    with pytest.raises(ProviderTransportError) as captured:
        client.call(ProviderEndpoint.TIINGO_CATALOG)

    assert captured.value.code == FailureCode("PROVIDER_RETRY_EXHAUSTED")
    assert [row.failure_code for row in captured.value.attempts] == [
        FailureCode("PROVIDER_READ_TIMEOUT"),
        FailureCode("PROVIDER_READ_TIMEOUT"),
        FailureCode("PROVIDER_RETRY_EXHAUSTED"),
    ]


@pytest.mark.parametrize(
    "chunks",
    [
        (b"",),
        (),
    ],
    ids=("slow-empty-chunk", "slow-eof"),
)
def test_total_response_read_deadline_covers_empty_chunks_and_eof(
    chunks: tuple[bytes, ...],
) -> None:
    session = FakeSession([FakeResponse(200, chunks=chunks) for _ in range(3)])
    times = Times()
    serial = iter(("CALL-001", "CALL-002", "CALL-003"))

    def slow_monotonic() -> float:
        times.tick += 31.0
        return times.tick

    client = ProviderWireClient(
        session=session,
        monotonic=slow_monotonic,
        wall_clock=times.wall,
        sleeper=lambda _delay: None,
        call_id_factory=lambda: next(serial),
    )

    with pytest.raises(ProviderTransportError) as captured:
        client.call(ProviderEndpoint.TIINGO_CATALOG)

    assert captured.value.code == FailureCode("PROVIDER_RETRY_EXHAUSTED")
    assert [row.failure_code for row in captured.value.attempts] == [
        FailureCode("PROVIDER_READ_TIMEOUT"),
        FailureCode("PROVIDER_READ_TIMEOUT"),
        FailureCode("PROVIDER_RETRY_EXHAUSTED"),
    ]


def test_retry_exhaustion_is_bounded_and_retains_underlying_failures() -> None:
    client, session = _client([FakeResponse(500), FakeResponse(502), FakeResponse(504)])

    with pytest.raises(ProviderTransportError) as captured:
        client.call(
            ProviderEndpoint.OPENFIGI_MAPPING,
            json_body=[
                {
                    "idType": "TICKER",
                    "idValue": "SYN",
                    "exchCode": "US",
                    "marketSecDes": "Equity",
                }
            ],
        )

    assert captured.value.code == FailureCode("PROVIDER_RETRY_EXHAUSTED")
    assert len(captured.value.attempts) == 3
    assert len(session.calls) == 3
    assert [row.failure_code for row in captured.value.attempts] == [
        FailureCode("PROVIDER_HTTP_ERROR"),
        FailureCode("PROVIDER_HTTP_ERROR"),
        FailureCode("PROVIDER_RETRY_EXHAUSTED"),
    ]


def test_oversize_and_stream_read_timeout_fail_without_body_retention() -> None:
    client, _ = _client(
        [
            FakeResponse(
                200,
                chunks=(b"x" * (128 * 1024), b"y" * (129 * 1024)),
            )
        ]
    )
    with pytest.raises(ProviderTransportError) as oversized:
        client.call(
            ProviderEndpoint.TIINGO_METADATA,
            path_values={"ticker": "SYN"},
            authorization_token="synthetic-token",
        )
    assert oversized.value.code == FailureCode("PROVIDER_RESPONSE_OVERSIZED")
    assert not hasattr(oversized.value, "body")

    read_client, _ = _client(
        [
            FakeResponse(200, chunks=(b"prefix",), stream_error=requests.exceptions.ReadTimeout()),
            FakeResponse(200, chunks=(b"prefix",), stream_error=requests.exceptions.ReadTimeout()),
            FakeResponse(200, chunks=(b"prefix",), stream_error=requests.exceptions.ReadTimeout()),
        ]
    )
    with pytest.raises(ProviderTransportError) as timed_out:
        read_client.call(ProviderEndpoint.TIINGO_CATALOG)
    assert timed_out.value.attempts[0].failure_code == FailureCode("PROVIDER_READ_TIMEOUT")
    assert timed_out.value.attempts[-1].failure_code == FailureCode("PROVIDER_RETRY_EXHAUSTED")


def test_request_validation_and_quota_preflight_fail_before_calls() -> None:
    client, session = _client([FakeResponse(200)])
    with pytest.raises(ProviderTransportError) as captured:
        client.call(
            ProviderEndpoint.TIINGO_METADATA,
            path_values={"ticker": "https://attacker.invalid"},
        )
    assert captured.value.code == FailureCode("PROVIDER_REQUEST_INVALID")
    assert session.calls == []

    with pytest.raises(ProviderTransportError) as quota:
        preflight_provider_quota(100, openfigi_remaining=None, tiingo_remaining=201)
    assert quota.value.code == FailureCode("PROVIDER_QUOTA_INSUFFICIENT")
    assert quota.value.attempts == ()

    allowance = preflight_provider_quota(100, openfigi_remaining=20, tiingo_remaining=201)
    assert allowance.openfigi_calls == 20
    assert allowance.tiingo_calls == 201


def test_provider_attribution_is_exact_and_versioned(m2_001_fixture: dict[str, Any]) -> None:
    expected = m2_001_fixture["attribution"]
    assert TIINGO_ATTRIBUTION.display_text == expected["tiingo_text"]
    assert TIINGO_ATTRIBUTION.homepage_url == expected["tiingo_url"]
    assert TIINGO_ATTRIBUTION.attribution_version == "TIINGO_ATTRIBUTION_V1"
    assert TIINGO_ATTRIBUTION.licensing_policy_version == "TIINGO_PERSONAL_INTERNAL_USE_V1"
    assert OPENFIGI_ATTRIBUTION.display_text == expected["openfigi_text"]
    assert OPENFIGI_ATTRIBUTION.homepage_url == expected["openfigi_url"]
