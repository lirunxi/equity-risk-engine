# ADR-0006: Governed Online End-of-Day Market Data

- Status: Accepted
- Date: 2026-08-03
- Accepted: 2026-08-08
- Design gate: Closed 2026-08-08 against confirmed baseline `b4aed678ebe3ca518fb6676eb991702894fe9047`
- Activation: Dependency prerequisites qualified; M2-001–M2-008, full suite,
  independent audit, and checkpoint `744a07da5a9cd517a829c8a125eaf734d70e842d`
  pass; M2-003 implements D114 freshness/cache qualification; amended by accepted
  D111/ADR-0008 before M2-001 implementation; M3 entry is READY under owner-accepted
  D118/ADR-0010 after its gate checkpoint
- Deciders: Project owner, Codex
- Related decisions: D089–D093, D104–D105, D111, D113–D114

## Context

The owner requires an ordinary dashboard analysis to need no uploaded price file. An
online provider is mutable, credentialed, rate-limited, correction-prone, licensed,
and potentially unavailable. Making provider calls inside a risk calculation would
destroy deterministic identity and could mix data vintages or leak secrets.

## Decision

The owner accepts the following DR-09 boundary:

- add a separate nondeterministic `MARKET_DATA_ACQUISITION` request/attempt boundary
  and `acquisition` module;
- use `TIINGO_EOD_V1` as the first provider adapter and retain a provider-neutral
  canonical domain boundary;
- require a one-time per-user Tiingo token stored in the OS credential store, with a
  narrowly named environment-variable path permitted only for development;
- keep each analysis to one provider and one coherent sealed snapshot; never silently
  mix or fail over providers;
- retain the provider-resolution record, safe request metadata, raw-response digest,
  canonical tables, correction/freshness lineage, validation findings, and snapshot
  identity;
- select only a provider-finalized US session under a versioned cutoff policy;
- allow a valid sealed cache only through explicit stale-data consent after fresh
  acquisition fails, producing a distinct identity and warning, and only until the
  earlier of three completed sessions or seven calendar days under
  `STALE_CACHE_MAX_AGE_V1`;
- retain the closed `RECONSTRUCTED_RESEARCH`/`STRICT_POINT_IN_TIME` mode, add the
  provider/archive `history_origin` discriminator, and display
  `RECONSTRUCTED_PROVIDER_HISTORY`/`ARCHIVED_POINT_IN_TIME`; and
- prohibit network access during downstream calculation and report rendering.

## D111 amendment: exact common-stock resolution

M2-001 production qualification found that Tiingo's stable supported-ticker catalog
publishes only the broad `Stock`, `ETF`, and `Mutual Fund` classes. The stable catalog
and EOD metadata can establish Tiingo symbol, exchange, currency, coverage interval,
current EOD availability, and name, but cannot unambiguously distinguish common stock
from ADR/closed-end-fund forms or ETF from ETN and leveraged/inverse products. Tiingo's
richer search endpoint remains explicitly beta and is still prohibited in production.
This activated this ADR's required D090 amendment condition.

Under owner-accepted D111 and [ADR-0008](0008-openfigi-common-stock-resolution.md):

- OpenFIGI v3 is the explicit, separately versioned identity and instrument-taxonomy
  reference source; Tiingo remains the sole Release 1 source of prices, returns,
  dividends, and splits;
- ordinary user portfolios accept only an exact active US-listed USD instrument that
  OpenFIGI classifies as `Common Stock` and whose Tiingo stable catalog and EOD
  metadata agree;
- user-entered ETFs/ETPs, ETNs, ADRs, preferreds, closed-end funds, mutual funds,
  derivatives, unknown classes, and inconsistent or ambiguous mappings fail closed;
- SPY remains the separately pinned system benchmark, not an expansion of the
  user-entered instrument universe;
- both reference-source digests, versions, retrieval instants, identifiers, and
  mapping evidence enter resolution lineage, while neither source receives portfolio
  amount, weights, analytics, or results; and
- OpenFIGI is used without a user account or API key in Release 1. There is no fallback
  when either required resolution source is unavailable, ambiguous, or inconsistent.

The one-provider rule continues to prohibit mixing price/action providers or silently
failing over between them. The declared OpenFIGI/Tiingo resolution cross-check is one
versioned resolution policy, not a price-source fallback.

M2-002 implements the accepted credential boundary as
`TIINGO_CREDENTIAL_CUSTODY_V1`. Its fixed keyring entry is service
`equity-risk-engine.tiingo`, account `local-user`; only the explicitly qualified macOS
Keychain, Windows Credential Locker, Linux Secret Service/libsecret, and Linux KWallet
keyring backends may persist the token. Persistence requires explicit consent. An
unavailable or failed secure-store write yields an explicit session-only fallback, not
a persistence claim. The only environment source is
`EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN`, disabled unless development-environment access
was explicitly enabled when the process constructed the custody service. Status
exposes only configured source/persistence/store availability, always reports provider
verification as false, and never echoes, hashes, derives, logs, serializes, or chains
backend text containing the token. D115/M2-007 places this service behind the
same-origin loopback request; M2-002 itself creates no HTTP or browser surface and does
not access a real credential during tests.

## D114 refinement: exact stale-cache age and consent boundary

M2-003 fixes `STALE_CACHE_MAX_AGE_V1` without changing D091's accepted maxima.
Evaluation uses exact aware instants in `America/New_York`. Completed-session age is
the count of `US_EQUITIES` sessions strictly after the cached session through the
latest session selected by `TIINGO_EOD_FINALIZED_SESSION_V1`; calendar-day age is the
Eastern evaluation date minus the cached session date. The exclusive consent expiry is
the earlier of the 20:15 Eastern cutoff on the fourth subsequent session and midnight
Eastern beginning the eighth calendar day. Equality is expired.

A candidate exists only after an exact failed fresh attempt for the currently selected
provider-finalized session. The cache artifact must hash to its content-addressed
snapshot ID. Its `SEALED_SNAPSHOT_CACHE_MANIFEST_V1` digest also binds the snapshot ID
to the complete session, provider, scope, policy, lineage, timing, and state manifest;
both digests are recomputed before candidate consumption. The artifact must be complete,
valid, and sealed, match the current calendar, provider policy, freshness policy, and
canonical security scope, and name the same sole provider for prices and corporate
actions. The pending workflow binds that snapshot, cached and latest sessions, both
ages, evaluation/expiry instants, provider policy, and failure/remediation evidence.
Eligibility is checked at offer and again at consent so a delayed user action cannot
consume an expired candidate. Corrupt, relabeled, mixed, partial, invalid, unsealed,
future, mismatched, or failure-free cache paths fail with stable typed codes.

For identical acquisition requests, a later completed attempt with unchanged canonical
content is an immutable replay and retains snapshot identity; changed canonical content
is a correction and must create a new snapshot identity while retaining predecessor
attempt/snapshot references. Neither case mutates earlier lineage.

The accepted Tiingo cutoff is 20:15 America/New_York for the current session under
`TIINGO_EOD_FINALIZED_SESSION_V1`. It deliberately waits beyond the provider's stated
approximately 17:30 equity update and 20:00 correction window. Changing the provider
statement or cutoff changes policy identity.

`market_data_cutoff` is the selected official session close;
`forecast_issued_at` is the later instant when the forecast seals. A forward forecast
is strict only when its actual inputs were available and it seals before the next
target session opens. A downloaded current history remains reconstructed research;
today's retrieval time is never invented as a historical availability timestamp.

A canonical provider request has an `acquisition_request_id`, each network effort has
an `acquisition_attempt_id`, and validated canonical content determines snapshot IDs.
These are distinct from the browser `workflow_id`, downstream `calculation_id`, and
financial `attempt_id`. Identical requests may yield corrected content. The canonical
provider-work payload contains symbols/date ranges only—never amount, weights,
analytics, or results. In-memory transport authentication is operational secret
material outside identity and retained safe metadata.

Tiingo's developer program requires each user to supply a separate token and its
ordinary plans are internal-use only. Release 1 therefore remains local personal-use,
attributes Tiingo, and does not redistribute raw market data. A hosted product or
shared credential requires new licensing, privacy, security, and architecture review.
Public distribution also requires the documented developer-program notification and a
fresh terms/plan/field/limit review retained as release evidence.

The ADR-0003 qualified pre-M1 baseline exactly pins Requests 2.34.2 for allowlisted provider
HTTPS transport and keyring 25.7.0 for OS credential-store access, together with their
universal locked graph. Those dependency prerequisites pass technical checks and the
mandatory independent audit; the dedicated qualification commit records them. This does not
implement a provider adapter, credential flow, executable schema, or application test;
all acquisition behavior remains deferred to separately authorized bounded work.

## Alternatives considered

### Unauthenticated scraping or unofficial endpoints

Rejected because availability, schema, provenance, rate limits, and licensing are not
governed well enough for a professional risk engine.

### A project-owned shared provider token

Rejected for the local distributable design because it concentrates credential and
quota risk and can violate provider terms. It would also turn the project into a data
redistributor.

### Tiingo EOD first adapter

Recommended because official materials expose raw/adjusted prices, dividends, splits,
long history, update/correction timing, user-token integration, and explicit plan
limits. The currently beta search endpoint is not an accepted production dependency;
resolution needs a qualified stable metadata/symbol-master path. If Tiingo cannot
unambiguously enforce the instrument/ticker-history contract during qualification,
D090 must be amended before implementation. This is a design choice, not an accuracy
guarantee or endorsement.

That qualification condition was reached on 2026-08-09. D111/ADR-0008 now narrows the
ordinary Release 1 universe to exact common stocks, retains only the pinned SPY system
benchmark outside that universe, and adds OpenFIGI v3 as explicit identity/taxonomy
evidence without changing Tiingo's sole price/action-provider role.

### Massive first adapter

Deferred. Its official API is comprehensive, but dividend adjustment requires a
separate treatment and plan/licensing choices need a distinct qualification. It may be
added later as a separately selected adapter or independent reconciliation source,
never a silent fallback.

## Consequences

- Ordinary analysis is simpler for the investor but requires one-time provider setup.
- Immediate backtests are reconstructed research, not preserved point-in-time evidence.
- Corrections create new immutable snapshots rather than rewriting history.
- Provider outage can prevent fresh analysis; stale cache use is explicit.
- Licensed raw data and credentials require stronger secret, artifact, and retention
  controls.
- Exact resolution now depends on two declared reference calls. Failure or ambiguity
  in either blocks acquisition, and user-entered ETFs remain unavailable in Release 1.

## Verification

- synthetic/shareable provider contract fixtures and deterministic canonicalization;
- symbol ambiguity, inactive listing, share class, split, dividend, correction,
  freshness, missing history, rate limit, retry, timeout, TLS, redirect, malformed, and
  oversized-response tests;
- credential-absence proof across URLs, browser state, logs, exceptions, hashes,
  manifests, reports, and commits;
- cache corruption/expiry/consent and no-provider-mixing tests;
- network-denied risk/report execution after input sealing;
- licensing review plus independent security/public-interface audit; and
- exact OpenFIGI/Tiingo agreement, common-stock-only acceptance, rejected ETP/ADR/
  preferred/closed-end/unknown classes, pinned-SPY isolation, and dual-source lineage.

## References

- [Tiingo EOD product](https://www.tiingo.com/products/end-of-day-stock-price-data)
- [Tiingo developer program](https://www.tiingo.com/documentation/appendix/developers)
- [Tiingo connection guidance](https://www.tiingo.com/documentation/general/connecting)
- [Tiingo pricing](https://www.tiingo.com/about/pricing)
- [Tiingo search metadata](https://www.tiingo.com/documentation/utilities/search)
- [Tiingo terms of use](https://api.tiingo.com/tos/)
- [OpenFIGI v3 API documentation](https://www.openfigi.com/api/documentation)
- [OpenFIGI terms of service](https://www.openfigi.com/docs/terms-of-service)
