# M2-002: Tiingo Credential Custody and Ephemeral Setup Boundary

- Work item: **M2-002**
- Status: **COMPLETE — M2 suite/audit/checkpoint PASS**
- Development baseline: `b6fe1626012134c94d33eec4b843f095c034484f`
- Governing decisions: D090, D093, D105, D110, D113, ADR-0005, ADR-0006
- Dependency boundary: keyring 25.7.0 is already qualified; no dependency or lock
  change is permitted

## Outcome

Implement the internal credential-custody service used by the M2-001 Tiingo adapter
and later exposed only through the dedicated loopback credential resource in M2-007.
The service accepts a Tiingo token ephemerally, stores it in an explicitly qualified OS
credential backend only when persistence was requested, supports an explicit
session-memory fallback, and permits one narrowly named environment source only when
development mode was enabled at process construction.

M2-002 does not create an HTTP route, browser form, executable public schema, provider
call, portfolio workflow, or live-keyring test. M2-007 owns Host/Origin/anti-CSRF
enforcement and the request/response models; M2-008 owns immediate browser-input
clearing and browser-storage evidence. The internal service added here is the only
credential source those later boundaries may call.

## Exact custody policy

`TIINGO_CREDENTIAL_CUSTODY_V1` fixes the following internal values:

| Field | Exact value |
|---|---|
| Keyring service | `equity-risk-engine.tiingo` |
| Keyring account | `local-user` |
| Development-only environment variable | `EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN` |
| Default development-environment access | disabled |
| Maximum token length | 4,090 ASCII graphic characters |
| Token normalization | none; whitespace/control/non-ASCII input fails |
| Source precedence | explicit session memory, qualified OS store, development environment |
| OpenFIGI credential | none |

The token is operational secret material. It is never hashed, used as identity, placed
in a URL/query string, returned by status/setup/delete, included in `repr`, retained in
an exception, logged, serialized, written to configuration, or sent to OpenFIGI.

Only these keyring implementations qualify as OS credential stores in v1:

- macOS Keychain: `keyring.backends.macOS.Keyring`;
- Windows Credential Locker: `keyring.backends.Windows.WinVaultKeyring`;
- Linux Secret Service/libsecret: `keyring.backends.SecretService.Keyring` or
  `keyring.backends.libsecret.Keyring`;
- Linux KWallet: `keyring.backends.kwallet.DBusKeyring` or
  `keyring.backends.kwallet.DBusKeyringKWallet4`.

The null, fail, chained, third-party, plaintext, or unknown backend does not silently
qualify. A caller may still use a session-only token. A
request that asked for persistence falls back to session memory when the qualified
store is unavailable or the write fails, and returns that non-persistent state
explicitly; it never claims persistence.

## Safe status contract

The immutable status exposes no secret-derived value:

- state: `NOT_CONFIGURED`, `CONFIGURED_OS_STORE`, `CONFIGURED_SESSION_ONLY`, or
  `CONFIGURED_DEVELOPMENT_ENVIRONMENT`;
- `credential_available`;
- `persists_after_process_exit`;
- `secure_store_available`;
- `provider_verified = false` until a separate provider call succeeds; and
- optional stable finding `CREDENTIAL_SESSION_ONLY_FALLBACK`.

Presence is configuration status, not proof that Tiingo accepts the token. Status,
setup, deletion, and `require_token()` failures use stable internal codes and generic
messages with no backend exception text or chained secret-bearing exception.

## Setup, retrieval, and deletion

1. Reject malformed input before consulting an environment or backend.
2. With persistence requested, use only a qualified backend. On successful write,
   remove any session copy. On unavailable backend/write failure, retain the token
   only in process memory and report the session-only fallback.
3. Without persistence requested, retain the token only in process memory and do not
   call the OS store.
4. `require_token()` applies the fixed precedence and raises
   `CREDENTIAL_NOT_CONFIGURED` when no source exists.
5. Explicit deletion scrubs the in-memory copy and, when a qualified store is
   available, idempotently removes its entry. A backend deletion failure is reported
   safely and never echoes backend text. If no qualified store is available, deletion
   reports `CREDENTIAL_STORE_UNAVAILABLE` after scrubbing the session copy rather than
   claiming that a persistent entry was removed. An enabled development environment value
   cannot be deleted by the application and may therefore remain the active source;
   later UI text must tell the developer to unset it and restart.

## Files and ownership

M2-002 may change only:

- a new credential-custody module under `src/equity_risk_engine/acquisition/`;
- the acquisition package export surface;
- focused synthetic credential tests under `tests/unit/acquisition/`;
- this plan and directly affected credential/security/configuration documentation,
  including the synchronized offline Design & Engineering Reference.

It must not touch a real OS credential entry, read the real environment token, make a
live provider call, or change cache, snapshot, valuation, API runtime, browser, model,
risk, backtest, reporting, dependency, or lock files.

## Focused verification order

1. Preserve the passing M2-001 token-supplier boundary.
2. Prove malformed token rejection and secret-safe status/repr/errors.
3. Prove persistent success against a synthetic qualified backend, session-only
   explicit setup, unavailable/write-failure fallback, and source precedence.
4. Prove development environment is never read unless explicitly enabled and remains
   lower precedence than explicit session/OS custody.
5. Prove idempotent deletion, safe backend failures, and no token echo/hash/log/config
   representation.
6. Run only M2-001/M2-002 focused tests and affected acquisition regressions, followed
   by changed-file Ruff, format, strict MyPy, diff, secret-pattern, and artifact checks.

M2-002 is locally complete only when this evidence passes. It receives no item commit,
full suite, or item audit; those occur once after M2-008 under the accepted milestone
cadence.

## Completion evidence

- 2026-08-09: all M2-002 synthetic qualified/unqualified backend, persistence,
  session-fallback, development-source, precedence, status, deletion, and redaction
  tests passed together with M2-001 and M1 acquisition regressions (`75 passed`).
- Changed-file Ruff and format checks passed; strict MyPy passed across the acquisition
  package and focused tests; diff validation passed.
- YAML parsing, Markdown target checks, offline-HTML ID/link/external-runtime checks,
  desktop rendering, responsive 390-pixel rendering, direct navigation, and horizontal-
  overflow checks passed.
- No real keyring entry, process environment token, provider connection, licensed raw
  response, dependency change, item commit, full suite, or item audit was used.
