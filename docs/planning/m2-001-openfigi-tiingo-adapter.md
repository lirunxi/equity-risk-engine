# M2-001: OpenFIGI/Tiingo Resolution and EOD Wire Adapter

- Work item: **M2-001**
- Status: **COMPLETE — M2 suite/audit/checkpoint PASS**
- Development baseline: `b6fe1626012134c94d33eec4b843f095c034484f`
- Governing decisions: D089–D093, D104–D105, D109, D111, ADR-0006, ADR-0008
- Dependency boundary: Requests 2.34.2 is already qualified; no dependency or lock
  change is permitted

## Outcome

Implement the production wire boundary needed to resolve an ordinary user ticker as an
exact US-listed USD common stock through mandatory OpenFIGI/Tiingo agreement and to
fetch Tiingo EOD wire responses behind bounded TLS-only controls. Retain safe call,
retry, source, attribution, and digest lineage without retaining a credential, URL,
header, or licensed raw body in an attempt record.

M2-001 validates provider wire schemas and returns bounded in-memory response bytes to
the next layer. M2-004 owns canonical price/action business rows, raw-response sealing,
and `MarketSnapshot` identity. M2-002 owns credential retrieval/persistence. M2-003
owns freshness/cache consent. M2-007 owns public HTTP workflow behavior. No financial
calculation, executable public schema, cache, OS credential access, or browser code is
created here.

## Exact resolution policy

`OPENFIGI_TIINGO_COMMON_STOCK_RESOLUTION_V1` requires all of the following:

1. User ticker syntax remains the accepted uppercase lookup intent. Tiingo share-class
   translation uses hyphens; OpenFIGI share-class translation uses slashes. Every
   translation is retained and aliases resolving to one FIGI still fail at portfolio
   composition.
2. OpenFIGI v3 mapping returns exactly one compatible `US` equity row with non-null
   `figi`, `compositeFIGI`, and `shareClassFIGI`, exact ticker intent, and both
   `securityType` and `securityType2` equal to `Common Stock`.
3. Tiingo's stable daily catalog contains exactly one row for the provider symbol. It
   must be a recognized US exchange, `Stock`, `USD`, and have a valid single coverage
   interval. A duplicate/recycled symbol is history-discontinuous and fails closed.
4. Tiingo stable EOD metadata succeeds and exactly agrees on provider symbol, exchange,
   start date, and end date. That endpoint's documented current-coverage semantics are
   the active-state evidence.
5. `security_id` is `OPENFIGI:<compositeFIGI>`. The provider-resolution ID is a
   canonical SHA-256 identifier over the policy, user/provider/OpenFIGI symbols,
   FIGIs, Tiingo interval, both source-evidence rows, and exact source-intent ID.
6. Every accepted record contains two ordered `ResolutionSourceEvidence` rows:
   `OPENFIGI_V3_MAPPING` and `TIINGO_EOD_V1_METADATA_CATALOG`, each with source/schema
   version, retrieval instant, and exact response digest. The legacy aggregate digest
   is the canonical hash of those two rows.
7. User SPY and every ETP/ETF, ETN, ADR, preferred, closed-end fund, mutual fund,
   derivative, unit, right, warrant, OTC, non-US, non-USD, unknown, missing-FIGI,
   ambiguous, unavailable, recycled, or inconsistent row fails before price fetch.
8. The separate system-benchmark method accepts only the exact pinned SPY composite
   FIGI `BBG000BDTBL9`, Tiingo symbol `SPY`, and compatible live evidence.

No provider name heuristic, beta Tiingo search field, user instrument declaration,
substitution, or partial match is permitted.

## Bounded connection policy

`PROVIDER_HTTPS_CONNECTION_V1` is internal and versioned:

| Control | Exact bound |
|---|---:|
| Allowed schemes | HTTPS only |
| Allowed hosts | endpoint-specific exact host; no caller-supplied host |
| Redirects | zero; every 3xx fails |
| TLS | Requests verification forced on; environment trust/proxy inheritance off |
| Automatic library retries | zero |
| Connect timeout | 5 seconds |
| Per-read timeout | 20 seconds |
| Total response-read deadline | 30 seconds, monotonic |
| Tiingo catalog compressed body | 16 MiB |
| Tiingo catalog uncompressed CSV | 32 MiB and 150,000 data rows |
| Tiingo metadata body | 256 KiB and one object |
| Tiingo EOD body | 16 MiB and 20,000 rows per symbol |
| OpenFIGI body | 2 MiB and 100 mapping rows per submitted job |
| Portfolio symbols | 1–100 |
| Header name/value | 128/4,096 ASCII characters; only an explicit safe allowlist retained |

Static endpoint IDs own fixed URL templates. Ticker/path/date values are validated and
percent-encoded; raw tokens are accepted only as ephemeral Tiingo Authorization-header
material and never appear in URLs, identities, retained objects, exceptions, or reprs.

## Retry and quota policy

`PROVIDER_RETRY_POLICY_V1` permits at most three physical calls: the initial call plus
two retries. Retryable outcomes are connect/read timeout, connection failure, HTTP 429,
and HTTP 500/502/503/504. Authentication, TLS, redirect, schema, oversize, unsupported
status, and invalid-request failures never retry. The deterministic fallback delays are
1 then 3 seconds. A valid non-negative integer `Retry-After` may replace the fallback
up to a 30-second cap; malformed or larger values use the bounded fallback rather than
sleeping unboundedly. Tests inject the monotonic clock, wall clock, sleeper, and unique
call IDs; every call attempt is returned in order.

OpenFIGI anonymous mapping uses at most five jobs per request and 20 requests for the
100-symbol ceiling. Quota preflight consumes declared current allowances and expected
call counts before any partial portfolio work. It fails `PROVIDER_QUOTA_INSUFFICIENT`
when either source cannot complete the whole requested set inside the accepted
15-minute workflow ceiling. Unknown allowance is not fabricated as sufficient.

## Typed failure matrix

The internal adapter exposes stable failure/remediation pairs:

| Failure | Remediation |
|---|---|
| `PROVIDER_AUTHENTICATION_FAILED` | `CHECK_PROVIDER_TOKEN` |
| `PROVIDER_RATE_LIMITED` | `RETRY_AFTER_PROVIDER_WINDOW` |
| `PROVIDER_QUOTA_INSUFFICIENT` | `WAIT_OR_UPGRADE_PROVIDER_PLAN` |
| `PROVIDER_CONNECT_TIMEOUT` / `PROVIDER_READ_TIMEOUT` / `PROVIDER_CONNECTION_FAILED` | `RETRY_UNDER_POLICY` |
| `PROVIDER_TLS_FAILED` | `VERIFY_SYSTEM_TIME_AND_TRUST_STORE` |
| `PROVIDER_REDIRECT_REJECTED` | `CHECK_PROVIDER_ENDPOINT_STATUS` |
| `PROVIDER_RESPONSE_MALFORMED` | `RETRY_LATER_OR_CONTACT_PROVIDER` |
| `PROVIDER_RESPONSE_OVERSIZED` / `PROVIDER_RESPONSE_ROWS_EXCEEDED` | `CONTACT_PROVIDER_SUPPORT` |
| `PROVIDER_HTTP_ERROR` | `RETRY_LATER_OR_CONTACT_PROVIDER` |
| `PROVIDER_ENDPOINT_NOT_ALLOWED` / `PROVIDER_REQUEST_INVALID` | `CONTACT_APPLICATION_SUPPORT` |
| `PROVIDER_RETRY_EXHAUSTED` | `RETRY_LATER_OR_CONTACT_PROVIDER` |

Resolution-specific failures continue through the M1 `RESOLUTION_*` contract, with
`RESOLUTION_SOURCE_UNAVAILABLE` for a terminal required-source call failure and
`RESOLUTION_SOURCE_INCONSISTENT` for cross-source disagreement.

## Attribution and license metadata

The adapter owns immutable versioned metadata for later presentation:

- Tiingo: `Data sourced by Tiingo`, `https://www.tiingo.com`,
  `TIINGO_ATTRIBUTION_V1`, `TIINGO_PERSONAL_INTERNAL_USE_V1`;
- OpenFIGI: `Instrument identifiers and metadata from OpenFIGI`,
  `https://www.openfigi.com`, `OPENFIGI_ATTRIBUTION_V1`,
  `OPENFIGI_PUBLIC_IDENTIFIER_TERMS_V1`.

No raw Tiingo payload enters repository fixtures. All tests use synthetic/shareable
JSON/CSV/ZIP bytes and synthetic tokens that are asserted absent from safe outputs.

## Files and ownership

M2-001 may change only:

- `src/equity_risk_engine/acquisition/contracts.py` for internal source/safe-call
  lineage extensions;
- new modules under `src/equity_risk_engine/acquisition/providers/`;
- focused M2-001 tests and one synthetic fixture under `tests/`;
- ADR-0006, ADR-0008, the decision log, and this plan as the directly governing
  change-controlled sources.

It must not modify credential, cache, snapshot, valuation, API, application, web,
model, risk, backtest, reporting, dependency, or lock files.

## Focused verification order

1. Establish the passing M1 acquisition baseline.
2. Add a failing exact common-stock resolution test using fully synthetic source bytes.
3. Implement source evidence, bounded transport, parsers, and resolver until that test
   passes.
4. Run the focused resolution rejection matrix, pinned-SPY isolation, source-order and
   digest tests.
5. Run focused connection/auth/rate/timeout/TLS/redirect/malformed/oversize/retry and
   quota tests.
6. Run only M1 acquisition regressions plus M2-001 tests, then changed-file Ruff,
   format, strict MyPy, diff checks, secret scan, and artifact inspection.

M2-001 is locally complete only when all focused evidence passes. It receives no item
commit, full suite, or item audit; those occur once after M2-008 under D109.

## Completion evidence

- 2026-08-09: M1 acquisition regressions plus all M2-001 resolution, transport,
  security, retry, quota, lineage, and EOD-wire tests passed (`48 passed`).
- Changed-file Ruff check and format check passed; strict MyPy passed for the shared
  acquisition contract, provider package, focused tests, and fixture loader.
- Diff validation and synthetic-fixture shareability checks passed. No live provider
  call, credential, licensed raw response, dependency change, item commit, full suite,
  or item audit was used.
