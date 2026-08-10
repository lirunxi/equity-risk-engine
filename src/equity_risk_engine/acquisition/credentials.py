"""Secret-safe Tiingo credential custody for the local single-user application."""

import os
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Protocol, cast

import keyring

from equity_risk_engine.domain.vocabulary import FailureCode, FindingCode

CREDENTIAL_POLICY_VERSION: Final = "TIINGO_CREDENTIAL_CUSTODY_V1"
KEYRING_SERVICE_NAME: Final = "equity-risk-engine.tiingo"
KEYRING_ACCOUNT_NAME: Final = "local-user"
DEVELOPMENT_TOKEN_ENVIRONMENT_VARIABLE: Final = "EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN"
MAX_TOKEN_LENGTH: Final = 4_090

_SESSION_FALLBACK_FINDING: Final = FindingCode("CREDENTIAL_SESSION_ONLY_FALLBACK")
_QUALIFIED_BACKENDS: Final = frozenset(
    {
        ("keyring.backends.macOS", "Keyring"),
        ("keyring.backends.Windows", "WinVaultKeyring"),
        ("keyring.backends.SecretService", "Keyring"),
        ("keyring.backends.libsecret", "Keyring"),
        ("keyring.backends.kwallet", "DBusKeyring"),
        ("keyring.backends.kwallet", "DBusKeyringKWallet4"),
    }
)


class CredentialCustodyError(RuntimeError):
    """Typed credential failure whose message and representation never include a token."""

    __slots__ = ("code",)

    def __init__(self, code: FailureCode) -> None:
        if type(code) is not FailureCode:
            raise TypeError("credential failure code must be a FailureCode")
        self.code = code
        super().__init__(f"{code}: credential operation failed")


def _error(code: str) -> CredentialCustodyError:
    return CredentialCustodyError(FailureCode(code))


def _validated_token(value: object) -> str:
    if (
        type(value) is not str
        or not 1 <= len(value) <= MAX_TOKEN_LENGTH
        or not value.isascii()
        or any(not 33 <= ord(character) <= 126 for character in value)
    ):
        raise _error("CREDENTIAL_INVALID")
    return value


class CredentialConnectionState(StrEnum):
    """Closed secret-free status vocabulary for the later loopback API."""

    NOT_CONFIGURED = "NOT_CONFIGURED"
    CONFIGURED_OS_STORE = "CONFIGURED_OS_STORE"
    CONFIGURED_SESSION_ONLY = "CONFIGURED_SESSION_ONLY"
    CONFIGURED_DEVELOPMENT_ENVIRONMENT = "CONFIGURED_DEVELOPMENT_ENVIRONMENT"


@dataclass(frozen=True, slots=True)
class CredentialConnectionStatus:
    """Immutable status with no token, token derivative, backend text, or private path."""

    policy_version: str
    state: CredentialConnectionState
    credential_available: bool
    persists_after_process_exit: bool
    secure_store_available: bool
    provider_verified: bool
    finding_codes: tuple[FindingCode, ...]

    def __post_init__(self) -> None:
        if self.policy_version != CREDENTIAL_POLICY_VERSION:
            raise ValueError("credential status policy version is invalid")
        if type(self.state) is not CredentialConnectionState:
            raise ValueError("credential status state is invalid")
        if any(
            type(value) is not bool
            for value in (
                self.credential_available,
                self.persists_after_process_exit,
                self.secure_store_available,
                self.provider_verified,
            )
        ):
            raise ValueError("credential status flags are invalid")
        if self.provider_verified:
            raise ValueError("credential custody cannot claim provider verification")
        expected_available = self.state is not CredentialConnectionState.NOT_CONFIGURED
        expected_persistent = self.state is CredentialConnectionState.CONFIGURED_OS_STORE
        if (
            self.credential_available != expected_available
            or self.persists_after_process_exit != expected_persistent
            or type(self.finding_codes) is not tuple
            or any(type(code) is not FindingCode for code in self.finding_codes)
            or len(set(self.finding_codes)) != len(self.finding_codes)
            or any(code != _SESSION_FALLBACK_FINDING for code in self.finding_codes)
            or (
                bool(self.finding_codes)
                and self.state is not CredentialConnectionState.CONFIGURED_SESSION_ONLY
            )
        ):
            raise ValueError("credential status invariants are invalid")

    def safe_payload(self) -> dict[str, object]:
        """Return the exact secret-free payload later translated by the API layer."""

        return {
            "credential_available": self.credential_available,
            "finding_codes": tuple(code.value for code in self.finding_codes),
            "persists_after_process_exit": self.persists_after_process_exit,
            "policy_version": self.policy_version,
            "provider_verified": self.provider_verified,
            "secure_store_available": self.secure_store_available,
            "state": self.state.value,
        }


class _CredentialBackend(Protocol):
    def get_password(self, service: str, username: str) -> str | None: ...

    def set_password(self, service: str, username: str, password: str) -> None: ...

    def delete_password(self, service: str, username: str) -> None: ...


def is_qualified_os_credential_backend(value: object) -> bool:
    """Accept only the explicitly qualified operating-system credential backends."""

    value_type = type(value)
    return (value_type.__module__, value_type.__qualname__) in _QUALIFIED_BACKENDS


def _default_backend_supplier() -> _CredentialBackend:
    return cast(_CredentialBackend, keyring.get_keyring())


def _default_environment_reader(name: str) -> str | None:
    return os.environ.get(name)


class TiingoCredentialCustody:
    """Own Tiingo token source precedence without serializing or deriving the secret."""

    __slots__ = (
        "_backend_classifier",
        "_backend_supplier",
        "_development_environment_enabled",
        "_environment_reader",
        "_session_fallback",
        "_session_token",
    )

    def __init__(
        self,
        *,
        development_environment_enabled: bool = False,
        backend_supplier: Callable[[], _CredentialBackend] = _default_backend_supplier,
        backend_classifier: Callable[[object], bool] = is_qualified_os_credential_backend,
        environment_reader: Callable[[str], str | None] = _default_environment_reader,
    ) -> None:
        if (
            type(development_environment_enabled) is not bool
            or not callable(backend_supplier)
            or not callable(backend_classifier)
            or not callable(environment_reader)
        ):
            raise TypeError("credential custody configuration is invalid")
        self._development_environment_enabled = development_environment_enabled
        self._backend_supplier = backend_supplier
        self._backend_classifier = backend_classifier
        self._environment_reader = environment_reader
        self._session_token: str | None = None
        self._session_fallback = False

    def _qualified_backend(self) -> _CredentialBackend | None:
        try:
            backend = self._backend_supplier()
            if not self._backend_classifier(backend):
                return None
            return backend
        except Exception:
            return None

    def _environment_token(self) -> str | None:
        if not self._development_environment_enabled:
            return None
        try:
            value = self._environment_reader(DEVELOPMENT_TOKEN_ENVIRONMENT_VARIABLE)
        except Exception:
            raise _error("CREDENTIAL_ENVIRONMENT_READ_FAILED") from None
        if value is None:
            return None
        return _validated_token(value)

    @staticmethod
    def _stored_token(backend: _CredentialBackend, *, operation_code: str) -> str | None:
        try:
            value = backend.get_password(KEYRING_SERVICE_NAME, KEYRING_ACCOUNT_NAME)
        except Exception:
            raise _error(operation_code) from None
        if value is None:
            return None
        try:
            return _validated_token(value)
        except CredentialCustodyError:
            raise _error("CREDENTIAL_STORED_VALUE_INVALID") from None

    def _status(
        self,
        state: CredentialConnectionState,
        *,
        secure_store_available: bool,
        session_fallback: bool = False,
    ) -> CredentialConnectionStatus:
        return CredentialConnectionStatus(
            policy_version=CREDENTIAL_POLICY_VERSION,
            state=state,
            credential_available=state is not CredentialConnectionState.NOT_CONFIGURED,
            persists_after_process_exit=state is CredentialConnectionState.CONFIGURED_OS_STORE,
            secure_store_available=secure_store_available,
            provider_verified=False,
            finding_codes=(_SESSION_FALLBACK_FINDING,) if session_fallback else (),
        )

    def status(self) -> CredentialConnectionStatus:
        """Inspect source availability without returning, hashing, or representing a token."""

        backend = self._qualified_backend()
        if self._session_token is not None:
            return self._status(
                CredentialConnectionState.CONFIGURED_SESSION_ONLY,
                secure_store_available=backend is not None,
                session_fallback=self._session_fallback,
            )
        if backend is not None:
            stored = self._stored_token(backend, operation_code="CREDENTIAL_STORE_READ_FAILED")
            if stored is not None:
                return self._status(
                    CredentialConnectionState.CONFIGURED_OS_STORE,
                    secure_store_available=True,
                )
        if self._environment_token() is not None:
            return self._status(
                CredentialConnectionState.CONFIGURED_DEVELOPMENT_ENVIRONMENT,
                secure_store_available=backend is not None,
            )
        return self._status(
            CredentialConnectionState.NOT_CONFIGURED,
            secure_store_available=backend is not None,
        )

    def put(
        self,
        token: object,
        *,
        persist_to_os_store: bool,
    ) -> CredentialConnectionStatus:
        """Accept one ephemeral token and retain it only in the explicitly selected custody."""

        checked_token = _validated_token(token)
        if type(persist_to_os_store) is not bool:
            raise _error("CREDENTIAL_REQUEST_INVALID")
        if not persist_to_os_store:
            self._session_token = checked_token
            self._session_fallback = False
            return self._status(
                CredentialConnectionState.CONFIGURED_SESSION_ONLY,
                secure_store_available=self._qualified_backend() is not None,
            )

        backend = self._qualified_backend()
        if backend is not None:
            try:
                backend.set_password(
                    KEYRING_SERVICE_NAME,
                    KEYRING_ACCOUNT_NAME,
                    checked_token,
                )
            except Exception:
                backend = None
            else:
                self._session_token = None
                self._session_fallback = False
                return self._status(
                    CredentialConnectionState.CONFIGURED_OS_STORE,
                    secure_store_available=True,
                )

        self._session_token = checked_token
        self._session_fallback = True
        return self._status(
            CredentialConnectionState.CONFIGURED_SESSION_ONLY,
            secure_store_available=False,
            session_fallback=True,
        )

    def require_token(self) -> str:
        """Return the raw token only to the in-memory outbound transport caller."""

        if self._session_token is not None:
            return self._session_token
        backend = self._qualified_backend()
        if backend is not None:
            stored = self._stored_token(backend, operation_code="CREDENTIAL_STORE_READ_FAILED")
            if stored is not None:
                return stored
        environment = self._environment_token()
        if environment is not None:
            return environment
        raise _error("CREDENTIAL_NOT_CONFIGURED")

    def delete(self) -> CredentialConnectionStatus:
        """Scrub session custody and idempotently remove the qualified OS-store entry."""

        self._session_token = None
        self._session_fallback = False
        backend = self._qualified_backend()
        if backend is None:
            raise _error("CREDENTIAL_STORE_UNAVAILABLE")
        try:
            stored = backend.get_password(KEYRING_SERVICE_NAME, KEYRING_ACCOUNT_NAME)
        except Exception:
            raise _error("CREDENTIAL_STORE_DELETE_FAILED") from None
        if stored is not None:
            try:
                backend.delete_password(KEYRING_SERVICE_NAME, KEYRING_ACCOUNT_NAME)
            except Exception:
                raise _error("CREDENTIAL_STORE_DELETE_FAILED") from None
        return self.status()


__all__ = [
    "CREDENTIAL_POLICY_VERSION",
    "DEVELOPMENT_TOKEN_ENVIRONMENT_VARIABLE",
    "KEYRING_ACCOUNT_NAME",
    "KEYRING_SERVICE_NAME",
    "CredentialConnectionState",
    "CredentialConnectionStatus",
    "CredentialCustodyError",
    "TiingoCredentialCustody",
    "is_qualified_os_credential_backend",
]
