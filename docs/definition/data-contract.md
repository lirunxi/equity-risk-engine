# Data Contract

## Design principles

- Every dataset is immutable after ingestion.
- Every row has an as-of, trading, or effective time appropriate to its meaning.
- Stable internal security identifiers are distinct from mutable tickers.
- Missing observations are explicit.
- Data transformations are reproducible and versioned.
- Unsafe inputs fail explicitly; the ingestion boundary never silently repairs,
  aggregates, drops, fills, clips, or rounds business data.

## Canonical domain values

### Time and calendar

- Release 1 uses a versioned `US_EQUITIES` regular-session calendar.
- Accepted D108 fixes the qualified `XNYS` construction domain at `1970-01-01` through
  `2100-12-31`; both bounds and `exchange-calendars==4.13.2` are present in the exact
  calendar version token.
- Dates outside that domain and navigation beyond its first/last actual session fail
  through stable project errors. Inside-domain weekends and holidays remain valid
  civil dates but are not sessions.
- The calendar domain does not imply that any provider or security has observations
  throughout the full range; ordinary history requirements remain separate and fail
  when eligible observations are insufficient.
- A forecast records a session date and the calendar's official session-close instant,
  including scheduled early closes.
- An ordinary daily `as_of_timestamp` must equal an approved session boundary.
- `available_at`, `ingestion_timestamp`, `effective_timestamp`, and all other instants
  must be timezone-aware. Domain comparisons use instants; naive values are errors.
- Calendar evidence—not a fixed clock time—controls sessions, daylight-saving
  transitions, and early closes.
- Canonical instants are UTC RFC 3339 strings with exactly six fractional-second digits
  and a `Z` suffix. Dates use `YYYY-MM-DD`; reports may additionally render
  America/New_York local time.

These rules implement accepted D031 and D108.

### Decimals, computed numbers, and identifiers

- Source money, prices, quantities, split ratios, and dividends are finite base-10
  decimals and retain exact decimal semantics through current valuation and realized
  hypothetical P&L.
- Canonical decimals use minimal non-exponent form with trailing fractional zeros
  removed and negative zero normalized to zero.
- Returns, fitted parameters, simulated returns, simulated prices, and scenario-risk
  calculations are finite IEEE-754 binary64 values. NaN and infinities are errors.
- No monetary rounding occurs inside a calculation. Display formatting never feeds back
  into stored data, calculations, comparisons, or hashes.
- Business identifiers are non-empty, Unicode-NFC-normalized, case-sensitive strings.
  Surrounding whitespace and control characters are rejected rather than trimmed.
- Ticker is descriptive metadata, is never a key, and is uppercase in canonical output.

These rules implement accepted D032 and the accepted D067 physical-type boundary.

## Position snapshot

The portfolio snapshot consists of a portfolio header and a position table.

Required portfolio-header fields:

| Field | Type | Rule |
|---|---|---|
| portfolio_id | string | non-empty |
| as_of_timestamp | instant | official close of the declared session |
| base_currency | string | USD in Release 1 |
| cash_balance | decimal | signed USD amount; may be zero |
| snapshot_source | string | source or fixture identifier |

`cash_balance` represents settled, immediately available USD cash. It has no security ID, earns no simulated one-day interest in Release 1, is frozen over the risk horizon, and enters current and scenario value unchanged. Unsettled cash, financing, margin interest, and non-USD cash are unsupported.

Required position fields:

| Field | Type | Rule |
|---|---|---|
| portfolio_id | string | non-empty |
| as_of_timestamp | instant | exactly equals the header value |
| security_id | string | stable; unique across the snapshot |
| ticker | string | descriptive uppercase metadata, not a key |
| instrument_type | enum | EQUITY or ETF in Release 1 |
| quantity | decimal | signed and non-zero |
| currency | string | USD in Release 1 |
| price | decimal | positive; must reconcile to eligible raw close |
| sector | string | explicit UNKNOWN allowed with warning |
| country | string | US for Release 1 |

Optional fields:

- desk, strategy, book;
- issuer;
- benchmark;
- source identifiers.

Rules:

- every position repeats the exact `portfolio_id` and `as_of_timestamp` from the header;
- at most one position may exist for each `security_id`;
- duplicate security IDs and zero quantities are errors; no row is silently aggregated
  or dropped;
- deliberate upstream lot aggregation is outside Release 1 and retains its own source
  lineage;
- a non-zero cash-only snapshot is valid for ingestion, validation, current valuation,
  and deterministic zero-P&L fixtures;
- `DAILY_RISK`, model fitting, scenario generation, and backtesting require at least one
  supported non-zero security position; otherwise they fail
  `PORTFOLIO_NO_MARKET_RISK_FACTORS`;
- an empty zero-cash portfolio is invalid for an ordinary risk run;
- sector `UNKNOWN` is a warning; unsupported country, currency, or instrument type is an
  error.

These rules implement accepted D033. Historical backtest evidence additionally follows
accepted D058: `HISTORICAL_SNAPSHOT_SCHEDULE` requires exactly one eligible immutable
portfolio snapshot per forecast session and records its source, vintage, and
`available_at` lineage outside the D039 business-content payload;
`STATIC_QUANTITY_RESEARCH` creates explicitly labeled derived snapshots and is not
historical-portfolio evidence.

## Market snapshot

An immutable `MarketSnapshot` declares the exact selected observations and actions:

| Field | Type | Rule |
|---|---|---|
| as_of_timestamp | instant | approved forecast boundary |
| historical_mode | enum | explicit accepted mode below |
| calendar_id | enum | `US_EQUITIES` |
| calendar_version | string | immutable calendar-data version |
| selection_policy_version | string | immutable selector version |
| price_observations | collection | only eligible selected versions |
| corporate_actions | collection | only eligible selected revisions |
| source_vintages | collection | complete immutable lineage |

Its content-addressed identity and canonical collection ordering follow accepted
D039. A declared market snapshot containing any ineligible observation is invalid.

## Market-price observations

Required fields:

| Field | Type | Rule |
|---|---|---|
| security_id | string | stable identifier |
| trading_date | date | `US_EQUITIES` session label |
| close | decimal | positive |
| adjusted_close | decimal | positive |
| currency | string | USD |
| source | string | provider identifier |
| ingestion_timestamp | instant | recorded ingestion time |
| available_at | instant | earliest time this exact version was available to the engine |
| data_vintage_id | string | immutable dataset vintage |
| source_revision_id | string | immutable version or explicit `UNVERSIONED` |

Optional fields:

- split factor;
- cash dividend;
- volume;
- vendor-specific event identifiers.

### Authoritative current mark

For each held security, canonical `position.price` must equal the eligible as-of raw
market `close` exactly. Neither source overrides the other and there is no tolerance.
A mismatch is a core reconciliation error.

The matching decimal becomes `approved_current_mark`. It drives current value, is the
base for simulated total-return-equivalent prices, and is the starting raw close for
next-day hypothetical P&L. `adjusted_close` is used for return construction, not current
valuation. These rules implement accepted D034.

### Historical-data modes

Every daily-risk or backtest calculation selects one explicit mode. There is no public
default, and the mode is part of deterministic calculation identity.

#### `STRICT_POINT_IN_TIME`

An observation is eligible only when:

```text
trading_date <= forecast_date
and available_at <= forecast_as_of_timestamp
```

Missing `available_at` is an error. This mode uses preserved historical vintages and is
required for strict point-in-time and production-validation claims.

#### `RECONSTRUCTED_RESEARCH`

This mode may use a later vintage for an earlier forecast date, so it does not enforce
`available_at <= forecast_as_of_timestamp`. It still enforces
`trading_date <= forecast_date`, records the actual vintage and availability timestamp,
labels every run and report `RECONSTRUCTED_HISTORY`, and prohibits strict point-in-time
or production-validation claims.

A missing `available_at` is allowed only when the source explicitly declares and
documents a reconstructed availability convention.

The mode cannot be inferred from the data. It is a required configuration field and part of the calculation identity.

Replacing a historical price, adjustment, or corporate-action record creates a new
`data_vintage_id`; it never mutates a completed calculation or attempt.

### Selection pipeline and diagnostics

1. validate the immutable source dataset independently of a forecast date;
2. select rows no later than the forecast session;
3. in strict mode, also enforce the availability boundary;
4. build an immutable snapshot only from eligible selected versions;
5. record candidate, selected, future-date-excluded, availability-excluded, missing,
   and duplicate counts;
6. reject an already-declared snapshot that contains an ineligible observation.

A reusable store may contain later observations; selectors exclude them rather than
misclassifying the source store as invalid. These mode and selection rules implement
accepted D035.

## Corporate-action observations

Required when an action becomes effective across a hypothetical-P&L interval:

| Field | Type | Rule |
|---|---|---|
| corporate_action_id | string | stable event identity |
| security_id | string | stable identifier |
| effective_timestamp | instant | action effective time |
| sequence_number | integer | `>= 0`; unique per security/effective timestamp |
| action_type | enum | SPLIT or CASH_DIVIDEND in Release 1 |
| split_ratio | decimal | positive; present only for SPLIT |
| cash_dividend_per_post_action_share | decimal | positive USD; present only for CASH_DIVIDEND |
| available_at | instant | point-in-time availability |
| data_vintage_id | string | immutable lineage |
| source_revision_id | string | immutable source event revision |

Within a security, eligible actions are applied by
`(effective_timestamp, sequence_number, corporate_action_id)`. Duplicate ordering keys,
missing sequence for tied timestamps, conflicting active revisions, or ambiguous terms
are core errors.

Application order:

1. begin with the frozen starting quantity and raw close;
2. apply eligible actions in canonical order;
3. a split changes quantity and creates no P&L;
4. a later dividend uses the then-current post-action quantity;
5. ending price value uses final post-action quantity and next raw close;
6. add dividend cash explicitly;
7. fail hypothetical P&L if a required action is missing or ambiguous.

Corrections create a new source revision and data vintage; completed calculations and
prior vintages are never mutated. Point-in-time selection chooses only revisions
available at the forecast boundary. A provider cancellation/correction lifecycle needs
a typed event-status extension before support. These rules implement accepted D037.

## Derived return observations

| Field | Type | Rule |
|---|---|---|
| security_id | string | stable identifier |
| start_date | date | before end date |
| end_date | date | forecast-observable |
| log_return | float | finite |
| data_snapshot_id | string | immutable lineage |
| quality_flags | list | never silently discarded |

Return construction uses eligible adjusted closes after validation and as-of selection.
Joint models use the intersection of eligible dates; every excluded security-date has a
stable reason code, and effective aligned sample size is retained.

## History and observation-quality policy

### Minimum and missing history

- Every required portfolio risk factor needs at least 750 eligible aligned returns.
- Fewer than 750 is `INSUFFICIENT_ALIGNED_HISTORY` and fails.
- From 750 through one less than the configured estimation target is allowed with a
  visible short-history warning.
- A model may require more observations, never fewer.
- No forward fill, backward fill, interpolation, or implicit zero return is permitted.
- A missing eligible as-of raw close or approved mark for a held security is an error.

### Stale raw closes

- Three consecutive eligible sessions with exactly unchanged raw close produce
  `STALE_PRICE_WARNING`.
- Five consecutive eligible sessions with exactly unchanged raw close produce
  `STALE_PRICE_ERROR` when the sequence reaches a held security's as-of mark.
- Thresholds count eligible sessions, not calendar days.
- A historical stale sequence that does not reach the current mark remains flagged and
  follows only an approved model-data inclusion policy.
- Volume is optional and cannot be required to clear the flag.

### Extreme returns

- `abs(log_return) > 0.25` produces `EXTREME_RETURN_REVIEW`.
- The row remains present but cannot enter an approved fit without one recorded
  disposition: `CONFIRMED_MARKET_MOVE`, `EXPLAINED_CORPORATE_ACTION`, or
  `DATA_ERROR_REPLACED_BY_NEW_VINTAGE`.
- An explained action does not silently remove the flag.
- A data error is corrected only through a new immutable vintage.
- Release 1 performs no winsorization or clipping.

These rules implement accepted D036, which accepts and refines D014.

## Mandatory validation

- unique keys;
- monotonic dates;
- timezone-aware instants and valid versioned session boundaries;
- one non-zero position per security with exact header identity;
- no non-positive prices;
- no future session dates relative to the forecast;
- in `STRICT_POINT_IN_TIME`, no observation with `available_at` after the forecast as-of timestamp;
- explicit historical mode and reconstructed-history labeling;
- at least 750 eligible aligned return observations;
- aligned return dates for joint models;
- canonical corporate-action identity, revision, ordering, and ambiguity controls;
- 3/5-session stale-price controls;
- 25% absolute-log-return review and disposition;
- exact position/raw-close mark reconciliation;
- supported instrument and currency check.

## Storage targets

- CSV may be accepted at the ingestion boundary.
- Canonical tables use Parquet.
- Calculation summaries, manifests, and attempt records use JSON.
- Raw licensed data are excluded from version control.

## Data-quality severity

- **ERROR:** calculation cannot continue safely.
- **WARNING:** calculation may continue but the limitation appears prominently.
- **INFO:** non-material observation retained for traceability.

Each control is a typed accepted-D042 finding with a stable code, severity, stage,
scope, affected identifiers, policy version, disposition, and optional immutable
diagnostic reference. Free-form messages never drive control flow. Core data, domain,
valuation, or lineage errors fail the attempt before model work can continue.

## Milestone 1 fixture evidence

Accepted D038 requires synthetic or deliberately shareable, inspectable fixtures for:

- long/short value, duplicate positions, unsupported instrument/currency, and zero or
  non-positive inputs;
- future-session and late-availability exclusion plus reconstructed-history labeling;
- below-minimum and short history, 3/5-session staleness, and extreme-return
  disposition;
- hand-calculated log returns and long/short scenario P&L;
- split, dividend, split-plus-dividend, and ambiguous action ordering;
- order-independent stable snapshot identity and mutation sensitivity.

Expected values are committed as readable text or tables, never opaque generated
binaries.

## Accepted DR-09 retail and online-data contract

**Status: OWNER-ACCEPTED; exact baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` owner-confirmed and design-finalization
gate CLOSED on 2026-08-08 by
`4c5e47693f6482d781bb1bbb23886044d5606b65`.** This section is the current Release 1
retail/online-data design and supersedes or refines conflicting D001–D075 language. The
accepted quantity-snapshot path remains available to the secondary research CLI.
Dependency manifests and locks are formally qualified: technical checks and the
mandatory independent audit pass, and qualification commit
`15c96cc4388564868fe15abee900616dc870b490` records the package. M1-001 implements
the canonical time/calendar, decimal, identifier, JSON/hash, and order primitives used
by this contract. M1-002 implements only shared internal tokens/code scalars and status
policy; it does not instantiate a data record. Retail intent, resolution, snapshots,
provider data, and executable schemas remain targets for M1-003 and later accepted
items.

### Retail portfolio intent

The browser submits immutable `RETAIL_WEIGHT_PORTFOLIO_V1` business content:

This amount/ticker/weight intent is the only ordinary analysis input. OpenFIGI v3
supplies required identity/taxonomy evidence; Tiingo supplies prices, history,
corporate actions, and the separately pinned SPY benchmark rows. The ordinary
dashboard has no market-data upload or manual-price field.

| Field | Type | Accepted rule |
|---|---|---|
| `base_currency` | enum | exactly `USD` |
| `portfolio_amount` | decimal | positive, finite, at most 18 significant digits and two fractional digits |
| `holding_rows` | ordered collection | one to 100 rows before canonical resolution |
| `holding_rows[].ticker` | string | user intent; not a key; resolution required |
| `holding_rows[].weight` | decimal | positive finite fraction in `(0, 1]`; at most 12 fractional and 18 significant digits |

Canonical weights sum exactly to `1` after accepted decimal normalization.
`allocation_amount = portfolio_amount * weight` is exact decimal business data. The
input ticker is 1–20 ASCII letters/digits plus dot or hyphen and is case-normalized
only for lookup; provider symbology translation remains visible. The
input has no cash residual, signed/short weight, lot, quantity, trade, cost basis, or
realized-performance claim. It is invalid to normalize weights silently, aggregate a
duplicate, infer cash, trim an invalid ticker, or substitute another listing.

### Provider resolution and accepted portfolio snapshot derivation

Every ticker is resolved before price acquisition. The immutable resolution record
contains:

- Tiingo provider symbol and OpenFIGI `figi`, `compositeFIGI`, and `shareClassFIGI`;
- OpenFIGI- and Tiingo-specific source/schema versions, retrieval instants, and exact
  response digests plus their canonical aggregate digest;
- exchange, USD currency, exact `EQUITY` instrument type, active state, and security
  name;
- effective interval and `OPENFIGI_TIINGO_COMMON_STOCK_RESOLUTION_V1`; and
- the derived canonical `security_id` and exact source intent reference.

Only one exact active US-listed USD common-stock mapping with mandatory OpenFIGI/Tiingo
agreement proceeds. Multiple mappings, missing FIGIs, ticker-history discontinuity,
inactive/unsupported listings, OTC securities, preferred shares, ADRs/depositary
receipts, mutual or closed-end funds, ETFs/ETPs, ETNs, derivatives, non-USD listings,
missing taxonomy, and cross-source inconsistency fail before price acquisition.
Duplicate canonical `security_id` values fail; they are not aggregated. SPY is accepted
only through the pinned system-benchmark path. User correction creates a new intent.

The derived `PortfolioSnapshot` retains the intent identity, exact input amount,
weights, allocation dollars, ordered resolved securities, applicable approved marks,
`RETAIL_NOTIONAL_TOTAL_RETURN_V1` identity, and evidence mode. It represents a notional
total-return portfolio, not derived or actual share holdings:

```text
V0 = portfolio_amount = sum(allocation_amount[i])
V_scenario = sum(allocation_amount[i] * exp(R_scenario[i]))
PnL_scenario = V_scenario - V0
```

For the accepted primary one-session target,
`STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D` derives exact rational synthetic units as
`allocation_amount[i] / origin_raw_close[i]`, freezes them for one session, and applies
D025 raw-close, split, and dividend terms in canonical order. Missing or ambiguous
actions are a core error. The rational unit is not a tradable share and exact monetary
HPL converts to binary64 only for scores.

The separate diagnostic ten-session target,
`STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION`, derives each holding's
gross relative as `terminal_adjusted_close / origin_adjusted_close` and applies it to
the origin allocation dollars. It includes the provider's within-security distribution-
reinvestment convention and is never reconciled to, pooled with, or relabeled as D025
cash HPL. No share rounding, user trade, fill, residual cash, or cross-holding
rebalancing enters the snapshot. Under positive-price long-only semantics, scenario
loss is bounded by input notional. The provider-resolved SPY
listing under `BROAD_US_EQUITY_BENCHMARK_V1`, pinned to OpenFIGI composite FIGI
`BBG000BDTBL9` and Tiingo symbol `SPY`, is a visible, versioned system input for
benchmark statistics and calculation identity, not an implicit user holding.
Unlike accepted quantity ingestion, the retail user supplies no price: the eligible
sealed provider raw close is the sole `approved_current_mark`. Accepted D034 exact
position-price/raw-close reconciliation remains unchanged for quantity workflows.

### `MARKET_DATA_ACQUISITION`

Online fetch is a nondeterministic request/attempt workflow, not a financial calculation
and not part of `DAILY_RISK` or a backtest calculation. A canonical request has
`acquisition_request_id`; every network effort has unique `acquisition_attempt_id`;
validated canonical content determines snapshot hashes; and downstream financial work
alone has `calculation_id` and financial `attempt_id`. Browser `workflow_id` is distinct
from all of them. Under accepted D111, resolution calls use anonymous OpenFIGI v3 plus
Tiingo catalog/metadata; `TIINGO_EOD_V1` alone supplies prices/actions. Every
acquisition records:

- provider, policy, endpoint-schema, attribution, and licensing-policy versions;
- bounded OpenFIGI mapping intent and requested Tiingo canonical symbols, date range,
  calendar, and finalized-session boundary in provider-work identity, but never
  portfolio amount, weights, analytics, or results; in-memory Tiingo authentication
  remains outside identity and retained safe metadata;
- retrieval instant, safe HTTP status family, safe provider request identifier when
  available, response byte count, rate-limit metadata, and bounded retry schedule;
- SHA-256 or accepted cryptographic digests of exact raw response bytes and canonical
  tables;
- resolution records, price/action rows, availability convention, corrections,
  validation findings, and canonicalization version; and
- sealed `MarketSnapshot` and `PortfolioSnapshot` identifiers.

Canonical tables and snapshot identity are independent of provider response-row order.
Raw licensed payloads remain private and are not committed or redistributed. Provider
tokens, authorization headers, URL query secrets, environment values, absolute home
paths, and raw licensed payloads never enter public artifacts, hashes, logs, browser
storage, ordinary resolve/analysis requests, configuration examples, or error messages.
Only the dedicated same-origin credential-setup request may carry a token ephemerally;
it is never echoed/logged and persists only with explicit OS-store consent.

The M2-002 custody implementation is `TIINGO_CREDENTIAL_CUSTODY_V1`: keyring service
`equity-risk-engine.tiingo`, account `local-user`, allowlisted native OS secret-store
backends, explicit session-only fallback, and a disabled-by-default development source
named `EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN`. The secret-free status records only its
closed configured-source state, persistence/store availability, unverified-provider
flag, and optional session-fallback finding. Token content, length, hash, digest,
derived identifier, backend exception text, and environment value remain excluded.

### Finalized session, failure, and cache behavior

`TIINGO_EOD_FINALIZED_SESSION_V1` selects the latest `US_EQUITIES` session whose 20:15
America/New_York finalization cutoff has passed. Before the cutoff, it selects the
previous finalized session. The selected session, retrieval instant, policy version,
and network/cache source are visible.

`market_data_cutoff` is the selected session's official close;
`forecast_issued_at` is the later aware forecast-seal instant. A strict forward forecast
must seal after actual input availability and before the next target-session open. A
late forecast is research-only. Current provider retrieval never fabricates historical
`available_at` values from trading dates or today's retrieval time.

There is no price/action-provider mixing or silent fallback, and neither required
resolution source substitutes for the other. Authentication, rate-limit, timeout,
TLS, redirect, malformed/oversized response, missing finalized session/history,
ambiguous symbol, unsupported instrument, inconsistent adjustment, or missing action
produces a typed failure/remediation finding and preserves every attempt. Bounded retry
occurs only under its versioned policy.

After fresh acquisition fails, an already complete, valid, sealed snapshot may be used
only with explicit user consent. This produces a distinct calculation identity and
prominent `STALE_CACHED_DATA` warning with exact age. `STALE_CACHE_MAX_AGE_V1` limits
consent until the earlier of three completed sessions or seven calendar days; older,
partial, invalid, corrupted, or unsealed cache content is never consumable. D114
defines completed-session age as sessions strictly after the cached session through
the latest provider-finalized session, and calendar age from the Eastern evaluation
date. Consent expires exclusively at the earlier fourth-subsequent-session 20:15
Eastern cutoff or eighth-day Eastern midnight and is rechecked when recorded. The
candidate requires an exact failed current fresh attempt plus digest, calendar,
provider/freshness policy, security-scope, completeness, validity, seal, and same
price/action-provider checks.

### Accepted historical origin qualification

The accepted top-level `historical_mode` remains closed to `RECONSTRUCTED_RESEARCH` and
`STRICT_POINT_IN_TIME`. A required `history_origin` adds provenance/display detail:

| `history_origin` | Required mode and display | Evidence boundary |
|---|---|---|
| `PROVIDER_CURRENT_RECONSTRUCTION` | `RECONSTRUCTED_RESEARCH`; display `RECONSTRUCTED_PROVIDER_HISTORY` | ordinary dashboard research only; current corrected vendor history is never point-in-time/promotion evidence |
| `ENGINE_ARCHIVED_VINTAGE` | strict only when exact data were captured/sealed before forecast issue; display `ARCHIVED_POINT_IN_TIME` | prospective point-in-time evidence only for dates actually archived in time |
| `EXTERNAL_ARCHIVED_VINTAGE` | accepted `STRICT_POINT_IN_TIME` | retained CLI/reviewer externally preserved evidence |

Mode, origin, provider vintage, portfolio mode, and snapshot identity are never pooled
or relabeled. Sealing today does not recreate yesterday's vintage. Later corrections
create new acquisition, data vintage, and snapshots; sealed prior work is never mutated.

### Accepted static-weight and ten-session input rules

Dashboard history declares `STATIC_TARGET_WEIGHT_RESEARCH`. At each forecast origin, the same
input amount and weights establish a new hypothetical starting allocation. No user-
directed trade or cross-holding rebalancing occurs through the one- or ten-session
realization horizon; a new allocation is established only at the next origin.
Exact rational synthetic units and raw closes plus explicit
eligible splits/dividends produce one-session `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D`.
Ten-session diagnostics instead use
`STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION` from the sealed origin and
terminal adjusted closes. Results state which wealth process applies and that they
describe today's mix, not the user's actual historical holdings or performance.

Strict historical-portfolio evidence continues to require the accepted immutable
quantity snapshot schedule and raw-close/corporate-action HPL. The two modes cannot be
pooled or relabeled. Ten-session deterministic FHS and the direct-HS control require
the same latest 1,250 aligned rows spanning 1,250 consecutive eligible sessions,
yielding exactly 1,241 blocks. Any gap makes both ten-session methods unavailable;
rows are never filled, bridged, or replaced by an older disjoint run.

### Accepted validation and evidence

In addition to unaffected accepted controls, DR-09 requires:

- amount/weight decimal boundaries, exact 100% sum, 1/100-row bounds, duplicate
  resolution, ambiguity, share-class, instrument, exchange, currency, and active-state
  validation;
- deterministic resolution/canonicalization and order-independent snapshot identity;
- split, dividend, revision, correction-window, stale-session, missing-history, cache,
  and provider-failure fixtures using synthetic or deliberately redistributable data;
- a dividend-before-terminal plus later-price-move fixture proving that one-session
  cash HPL and the ten-session provider-reinvested realization remain distinct and are
  never forced to reconcile or share an identity;
- credential absence across URLs, browser persistence, ordinary API payloads, source,
  configs, logs, exceptions, manifests, hashes, artifacts, snapshots, reports, and
  commits, with only the dedicated ephemeral setup request and in-memory outbound
  authentication permitted; and
- proof that sealed calculations and reports execute with network denied and consume
  exactly one coherent provider/snapshot lineage.
