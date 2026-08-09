# ADR-0006: Governed Online End-of-Day Market Data

- Status: Accepted
- Date: 2026-08-03
- Accepted: 2026-08-08
- Design gate: Closed 2026-08-08 against confirmed baseline `b4aed678ebe3ca518fb6676eb991702894fe9047`
- Activation: Dependency prerequisites formally qualified; activates only through applicable bounded milestone items; M1-001 not started
- Deciders: Project owner, Codex
- Related decisions: D089–D093, D104–D105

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

## Verification

- synthetic/shareable provider contract fixtures and deterministic canonicalization;
- symbol ambiguity, inactive listing, share class, split, dividend, correction,
  freshness, missing history, rate limit, retry, timeout, TLS, redirect, malformed, and
  oversized-response tests;
- credential-absence proof across URLs, browser state, logs, exceptions, hashes,
  manifests, reports, and commits;
- cache corruption/expiry/consent and no-provider-mixing tests;
- network-denied risk/report execution after input sealing; and
- licensing review plus independent security/public-interface audit.

## References

- [Tiingo EOD product](https://www.tiingo.com/products/end-of-day-stock-price-data)
- [Tiingo developer program](https://www.tiingo.com/documentation/appendix/developers)
- [Tiingo connection guidance](https://www.tiingo.com/documentation/general/connecting)
- [Tiingo pricing](https://www.tiingo.com/about/pricing)
- [Tiingo search metadata](https://www.tiingo.com/documentation/utilities/search)
- [Tiingo terms of use](https://api.tiingo.com/tos/)
