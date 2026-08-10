from collections.abc import Callable

import pytest

from equity_risk_engine.acquisition import (
    CREDENTIAL_POLICY_VERSION,
    DEVELOPMENT_TOKEN_ENVIRONMENT_VARIABLE,
    KEYRING_ACCOUNT_NAME,
    KEYRING_SERVICE_NAME,
    CredentialConnectionState,
    CredentialCustodyError,
    TiingoCredentialCustody,
    is_qualified_os_credential_backend,
)
from equity_risk_engine.domain.vocabulary import FailureCode

TOKEN = "synthetic-tiingo-token-do-not-use"
SESSION_TOKEN = "synthetic-session-token-do-not-use"
ENVIRONMENT_TOKEN = "synthetic-development-token-do-not-use"


class FakeBackend:
    def __init__(
        self,
        *,
        stored: str | None = None,
        get_error: BaseException | None = None,
        set_error: BaseException | None = None,
        delete_error: BaseException | None = None,
    ) -> None:
        self.stored = stored
        self.get_error = get_error
        self.set_error = set_error
        self.delete_error = delete_error
        self.get_calls: list[tuple[str, str]] = []
        self.set_calls: list[tuple[str, str, str]] = []
        self.delete_calls: list[tuple[str, str]] = []

    def get_password(self, service: str, username: str) -> str | None:
        self.get_calls.append((service, username))
        if self.get_error is not None:
            raise self.get_error
        return self.stored

    def set_password(self, service: str, username: str, password: str) -> None:
        self.set_calls.append((service, username, password))
        if self.set_error is not None:
            raise self.set_error
        self.stored = password

    def delete_password(self, service: str, username: str) -> None:
        self.delete_calls.append((service, username))
        if self.delete_error is not None:
            raise self.delete_error
        self.stored = None


def _custody(
    backend: FakeBackend,
    *,
    qualified: bool = True,
    development: bool = False,
    environment_reader: Callable[[str], str | None] = lambda _name: None,
) -> TiingoCredentialCustody:
    return TiingoCredentialCustody(
        development_environment_enabled=development,
        backend_supplier=lambda: backend,
        backend_classifier=lambda _backend: qualified,
        environment_reader=environment_reader,
    )


def test_empty_status_is_secret_free_and_does_not_claim_provider_verification() -> None:
    custody = _custody(FakeBackend())

    status = custody.status()

    assert status.state is CredentialConnectionState.NOT_CONFIGURED
    assert status.policy_version == CREDENTIAL_POLICY_VERSION
    assert not status.credential_available
    assert not status.persists_after_process_exit
    assert status.secure_store_available
    assert not status.provider_verified
    assert status.finding_codes == ()
    assert TOKEN not in repr(status)
    assert TOKEN not in repr(status.safe_payload())
    assert set(status.safe_payload()) == {
        "credential_available",
        "finding_codes",
        "persists_after_process_exit",
        "policy_version",
        "provider_verified",
        "secure_store_available",
        "state",
    }


def test_explicit_persistence_uses_only_fixed_service_and_account() -> None:
    backend = FakeBackend()
    custody = _custody(backend)

    status = custody.put(TOKEN, persist_to_os_store=True)

    assert status.state is CredentialConnectionState.CONFIGURED_OS_STORE
    assert status.persists_after_process_exit
    assert backend.set_calls == [(KEYRING_SERVICE_NAME, KEYRING_ACCOUNT_NAME, TOKEN)]
    assert custody.require_token() == TOKEN
    assert TOKEN not in repr(custody)
    assert TOKEN not in repr(status)


def test_explicit_session_setup_never_writes_the_os_store_and_has_precedence() -> None:
    backend = FakeBackend(stored=TOKEN)
    custody = _custody(backend)

    status = custody.put(SESSION_TOKEN, persist_to_os_store=False)

    assert status.state is CredentialConnectionState.CONFIGURED_SESSION_ONLY
    assert not status.persists_after_process_exit
    assert status.finding_codes == ()
    assert backend.set_calls == []
    assert backend.get_calls == []
    assert custody.require_token() == SESSION_TOKEN


@pytest.mark.parametrize(
    "backend",
    [
        FakeBackend(),
        FakeBackend(set_error=RuntimeError(f"backend leaked {TOKEN}")),
    ],
)
def test_persistence_unavailable_or_failed_falls_back_without_leaking(
    backend: FakeBackend,
) -> None:
    qualified = backend.set_error is not None
    custody = _custody(backend, qualified=qualified)

    status = custody.put(TOKEN, persist_to_os_store=True)

    assert status.state is CredentialConnectionState.CONFIGURED_SESSION_ONLY
    assert not status.persists_after_process_exit
    assert not status.secure_store_available
    assert [code.value for code in status.finding_codes] == ["CREDENTIAL_SESSION_ONLY_FALLBACK"]
    assert custody.require_token() == TOKEN
    assert TOKEN not in repr(status)
    assert TOKEN not in repr(status.safe_payload())


def test_development_environment_is_opt_in_and_lowest_precedence() -> None:
    environment_reads: list[str] = []

    def environment_reader(name: str) -> str | None:
        environment_reads.append(name)
        return ENVIRONMENT_TOKEN

    disabled = _custody(
        FakeBackend(),
        qualified=False,
        environment_reader=lambda _name: (_ for _ in ()).throw(
            AssertionError("disabled environment source was read")
        ),
    )
    assert disabled.status().state is CredentialConnectionState.NOT_CONFIGURED
    with pytest.raises(CredentialCustodyError) as missing:
        disabled.require_token()
    assert missing.value.code == FailureCode("CREDENTIAL_NOT_CONFIGURED")

    enabled = _custody(
        FakeBackend(),
        qualified=False,
        development=True,
        environment_reader=environment_reader,
    )
    assert enabled.status().state is CredentialConnectionState.CONFIGURED_DEVELOPMENT_ENVIRONMENT
    assert enabled.require_token() == ENVIRONMENT_TOKEN
    assert environment_reads == [
        DEVELOPMENT_TOKEN_ENVIRONMENT_VARIABLE,
        DEVELOPMENT_TOKEN_ENVIRONMENT_VARIABLE,
    ]

    stored = _custody(
        FakeBackend(stored=TOKEN),
        development=True,
        environment_reader=environment_reader,
    )
    assert stored.require_token() == TOKEN
    stored.put(SESSION_TOKEN, persist_to_os_store=False)
    assert stored.require_token() == SESSION_TOKEN


@pytest.mark.parametrize(
    "invalid",
    [
        None,
        1,
        "",
        " leading",
        "trailing ",
        "embedded space",
        "line\nbreak",
        "non-ascii-é",
        "x" * 4_091,
    ],
)
def test_malformed_tokens_fail_before_custody_without_echo(invalid: object) -> None:
    backend = FakeBackend()
    custody = _custody(backend)

    with pytest.raises(CredentialCustodyError) as captured:
        custody.put(invalid, persist_to_os_store=True)

    assert captured.value.code == FailureCode("CREDENTIAL_INVALID")
    assert backend.get_calls == []
    assert backend.set_calls == []
    assert backend.delete_calls == []
    assert repr(invalid) not in str(captured.value)


def test_backend_read_error_is_typed_and_discards_backend_text() -> None:
    backend = FakeBackend(get_error=RuntimeError(f"unsafe backend detail {TOKEN}"))
    custody = _custody(backend)

    with pytest.raises(CredentialCustodyError) as captured:
        custody.status()

    assert captured.value.code == FailureCode("CREDENTIAL_STORE_READ_FAILED")
    assert TOKEN not in str(captured.value)
    assert TOKEN not in repr(captured.value)
    assert captured.value.__cause__ is None


def test_delete_is_idempotent_and_development_environment_remains_explicit() -> None:
    backend = FakeBackend(stored=TOKEN)
    custody = _custody(
        backend,
        development=True,
        environment_reader=lambda name: (
            ENVIRONMENT_TOKEN if name == DEVELOPMENT_TOKEN_ENVIRONMENT_VARIABLE else None
        ),
    )
    custody.put(SESSION_TOKEN, persist_to_os_store=False)

    status = custody.delete()

    assert backend.delete_calls == [(KEYRING_SERVICE_NAME, KEYRING_ACCOUNT_NAME)]
    assert status.state is CredentialConnectionState.CONFIGURED_DEVELOPMENT_ENVIRONMENT
    assert custody.require_token() == ENVIRONMENT_TOKEN

    second = custody.delete()
    assert second.state is CredentialConnectionState.CONFIGURED_DEVELOPMENT_ENVIRONMENT
    assert len(backend.delete_calls) == 1


def test_delete_failure_is_safe_and_session_copy_is_scrubbed() -> None:
    backend = FakeBackend(
        stored=TOKEN,
        delete_error=RuntimeError(f"unsafe deletion detail {TOKEN}"),
    )
    custody = _custody(backend)
    custody.put(SESSION_TOKEN, persist_to_os_store=False)

    with pytest.raises(CredentialCustodyError) as captured:
        custody.delete()

    assert captured.value.code == FailureCode("CREDENTIAL_STORE_DELETE_FAILED")
    assert SESSION_TOKEN not in str(captured.value)
    assert TOKEN not in str(captured.value)
    assert captured.value.__cause__ is None
    assert backend.delete_calls == [(KEYRING_SERVICE_NAME, KEYRING_ACCOUNT_NAME)]


def test_delete_removes_a_malformed_stored_value_without_echo_or_validation() -> None:
    backend = FakeBackend(stored="malformed stored value")
    custody = _custody(backend)

    status = custody.delete()

    assert backend.delete_calls == [(KEYRING_SERVICE_NAME, KEYRING_ACCOUNT_NAME)]
    assert backend.stored is None
    assert status.state is CredentialConnectionState.NOT_CONFIGURED


def test_delete_scrubs_session_but_reports_an_unavailable_store() -> None:
    backend = FakeBackend()
    custody = _custody(backend, qualified=False)
    custody.put(SESSION_TOKEN, persist_to_os_store=False)

    with pytest.raises(CredentialCustodyError) as captured:
        custody.delete()

    assert captured.value.code == FailureCode("CREDENTIAL_STORE_UNAVAILABLE")
    with pytest.raises(CredentialCustodyError) as missing:
        custody.require_token()
    assert missing.value.code == FailureCode("CREDENTIAL_NOT_CONFIGURED")
    assert backend.get_calls == []
    assert backend.delete_calls == []


def test_unknown_backend_never_qualifies_by_default() -> None:
    backend = FakeBackend(stored=TOKEN)

    assert not is_qualified_os_credential_backend(backend)

    custody = TiingoCredentialCustody(
        backend_supplier=lambda: backend,
        environment_reader=lambda _name: None,
    )
    assert custody.status().state is CredentialConnectionState.NOT_CONFIGURED
    assert backend.get_calls == []


@pytest.mark.parametrize(
    ("module", "name"),
    [
        ("keyring.backends.macOS", "Keyring"),
        ("keyring.backends.Windows", "WinVaultKeyring"),
        ("keyring.backends.SecretService", "Keyring"),
        ("keyring.backends.libsecret", "Keyring"),
        ("keyring.backends.kwallet", "DBusKeyring"),
        ("keyring.backends.kwallet", "DBusKeyringKWallet4"),
    ],
)
def test_only_exact_qualified_backend_classes_are_accepted(module: str, name: str) -> None:
    qualified_type = type(name, (), {"__module__": module})
    qualified = qualified_type()
    subclass = type(f"Synthetic{name}", (qualified_type,), {"__module__": module})()

    assert is_qualified_os_credential_backend(qualified)
    assert not is_qualified_os_credential_backend(subclass)
