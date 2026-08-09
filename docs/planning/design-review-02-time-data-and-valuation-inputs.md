# Design Review 02: Time, Data, and Valuation Inputs

- Status: Accepted
- Owner approval: Accepted 2026-07-25
- Design-finalization items: DF-004, DF-005, DF-007, DF-008, DF-011, DF-013, DF-015
- Accepted decision records: D031–D038; post-baseline D108 calendar support-domain
  refinement
- Current implementation state: M1-001 D031/D032 domain primitives/tests implemented;
  local Python gates pass; data snapshots and valuation are not started
- Design gate: Closed by `4c5e47693f6482d781bb1bbb23886044d5606b65`
- Confirmed design baseline: `b4aed678ebe3ca518fb6676eb991702894fe9047`

> **Historical record and accepted Release 1 overlay:** This file preserves the
> owner-accepted 2026-07-25 decisions. Owner-accepted DR-09/D087–D107 (2026-08-08)
> adds a retail amount/ticker/weight intent, provider-resolution records, governed
> online EOD acquisition, sealed provider snapshots, and
> `STATIC_TARGET_WEIGHT_RESEARCH`; it retains the closed
> `RECONSTRUCTED_RESEARCH`/`STRICT_POINT_IN_TIME` historical modes, adds
> `history_origin`, and preserves the local quantity-snapshot path for secondary CLI
> and strict historical evidence. Pre-M1 dependency qualification passes its technical
> checks and mandatory independent audit; qualification commit
> `15c96cc4388564868fe15abee900616dc870b490` records it. M1-001 implements the
> accepted calendar/time, decimal, identifier, canonicalization, hash, and order
> primitives only; portfolio/data/valuation behavior remains unstarted. During the
> M1-001 audit, the owner accepted D108 on 2026-08-09: the qualified XNYS construction
> domain is fixed at `1970-01-01` through `2100-12-31`, appears in calendar identity,
> and owns stable outside-range/navigation failures. This implementation refinement
> does not imply market-data availability across that range.

## Review outcome

This package defines the source of truth entering deterministic valuation:

1. canonical time and US-equity calendar semantics;
2. decimal and identifier semantics;
3. portfolio uniqueness and zero-quantity behavior;
4. the authoritative current mark and reconciliation;
5. strict point-in-time versus reconstructed-research selection;
6. missing, stale, extreme, and insufficient market history;
7. corporate-action identity and ordering;
8. the minimum synthetic fixture set.

The recommendations favor explicit rejection over silent repair. They deliberately avoid
adding an external data provider or choosing an implementation library.

## Decision 1: Canonical time and calendar semantics

### Problem

The design uses dates and timestamps but does not yet define timezone awareness,
precision, early closes, session identity, or canonical serialization at the domain
boundary.

### Options

#### Option A — Date-only as-of values

Simple, but cannot represent availability after a market close, early-close sessions,
corporate-action ordering, or strict point-in-time eligibility.

#### Option B — Canonical timezone-aware timestamps

Every instant is timezone-aware. Domain objects retain a versioned market-calendar ID
and session date. Hashes normalize timestamps to UTC while user-facing reports show the
configured market timezone.

#### Option C — Naive local timestamps

Easy to enter but ambiguous during daylight-saving changes and unsafe for lineage.

### Recommendation

Accept **Option B**.

Accepted D031:

> Release 1 uses a versioned `US_EQUITIES` regular-session calendar. Each forecast has
> a market session date and an official session-close timestamp, including scheduled
> early closes. Input instants must be timezone-aware. Domain comparisons use instants;
> canonical hashes use UTC RFC 3339 timestamps with exactly six fractional-second
> digits and `Z`; reports may additionally render America/New_York local time.

Required rules:

- `trading_date` is the US-equity session label, not a generic civil date;
- `as_of_timestamp` must equal an approved session boundary for daily Release 1 runs;
- `available_at`, `ingestion_timestamp`, and `effective_timestamp` are instants;
- naive timestamps are validation errors;
- daylight-saving and early-close behavior comes from the versioned calendar service,
  never from fixed wall-clock assumptions;
- a calendar implementation is selected later through the dependency policy and
  wrapped behind a project interface.

## Decision 2: Decimal, floating-point, and identifier semantics

### Problem

Prices, cash, quantities, returns, scenario values, and hashes cross exact-decimal and
floating-point domains. Without an explicit boundary, implementation can introduce
rounding and identity drift.

### Recommendation

Accepted D032:

> Source monetary values, quantities, split ratios, and dividends enter as finite
> base-10 decimals and retain exact decimal semantics through current valuation and
> realized hypothetical P&L. Returns, fitted parameters, simulated returns, simulated
> prices, and scenario risk calculations use finite IEEE-754 binary64 values. No
> monetary rounding occurs inside risk calculations; rounding is presentation-only.
> Canonical hashes serialize source decimals using the accepted canonical decimal
> lexical form.

Identifier rules:

- `portfolio_id`, `security_id`, source IDs, vintage IDs, and event IDs are required
  non-empty strings;
- surrounding whitespace is rejected rather than silently trimmed;
- control characters are rejected;
- identifiers are case-sensitive and preserved exactly;
- business identifiers use Unicode NFC before validation and hashing;
- ticker is descriptive metadata, uppercase in canonical outputs, and never a key;
- negative decimal zero is normalized to zero for comparison and hashing.

Numeric failure rules:

- NaN and positive or negative infinity are always errors;
- source prices, adjusted prices, and split ratios must be strictly positive;
- calculations that create a non-finite float fail explicitly;
- display formatting never feeds back into stored results or hashes.

## Decision 3: Position uniqueness and zero quantities

### Options

#### Option A — Aggregate duplicate security rows silently

Convenient, but can combine lots with different classifications or marks and makes the
ingested file differ from the valued portfolio.

#### Option B — Preserve multiple lots

Requires a stable lot ID and explicit lot-level reporting contract not currently in
scope.

#### Option C — One position per stable security ID

Reject duplicates and zero quantities. Upstream systems must deliberately aggregate
lots before creating the immutable portfolio snapshot.

### Recommendation

Accept **Option C**.

Accepted D033:

> A Release 1 portfolio snapshot contains at most one position for each
> `security_id`. Duplicate security IDs and zero quantities are errors. The ingestion
> boundary never silently aggregates or drops rows. Lot-level portfolios are outside
> Release 1; deliberate upstream aggregation must preserve its own source lineage.

Additional rules:

- position rows must repeat the exact portfolio ID and as-of instant from the header;
- a non-zero cash-only snapshot is valid for ingestion, validation, current-valuation,
  and deterministic zero-P&L fixtures;
- `DAILY_RISK`, model fitting, scenario generation, and backtesting require at least one
  supported non-zero security position; a cash-only request fails with
  `PORTFOLIO_NO_MARKET_RISK_FACTORS` rather than fabricating an empty model result;
- an empty portfolio with zero cash is invalid for an ordinary risk run;
- sector `UNKNOWN` remains allowed with a warning;
- country must be `US`, currency must be `USD`, and instrument type must be a Release 1
  supported enum.

This is the recommended cash-only policy included when the owner approves DR-02 as
recommended. Supporting ordinary cash-only risk reports later requires a deliberate
capability decision defining zero-risk model availability and comparison behavior.

## Decision 4: Authoritative current mark and reconciliation

### Problem

The position snapshot contains `price`; market history contains raw `close` and
`adjusted_close`; conventions refer to an “approved current mark.” The design must name
one value used by current valuation and scenario construction.

### Options

#### Option A — Position price wins even when market history differs

Preserves the portfolio source but creates different starting values for valuation,
returns, and realized hypothetical P&L.

#### Option B — Market close silently replaces position price

Creates a value different from the approved portfolio input and silently repairs a
reconciliation failure.

#### Option C — Exact reconciliation creates the approved mark

The position price and eligible raw market close must be equal as canonical decimals.
Neither silently overrides the other. After reconciliation, that common value becomes
the approved current mark.

### Recommendation

Accept **Option C** for Release 1.

Accepted D034:

> For each held security, `position.price` and the eligible as-of raw market `close`
> must match exactly after canonical decimal normalization. A mismatch is a core
> reconciliation error; neither value overrides the other. The matching value becomes
> `approved_current_mark`, drives current value, is the base price for simulated
> total-return-equivalent prices, and is the starting raw close for next-day
> hypothetical P&L.

Consequences:

- `adjusted_close` is used to estimate returns, not to value the current portfolio;
- data preparation must deliberately align portfolio and market snapshots;
- no tolerance can conceal different source vintages or timestamps;
- if real provider precision later makes exact equality impractical, changing the rule
  requires a recorded tolerance, tie-breaking source, and regression fixtures.

## Decision 5: Historical-data mode and as-of selection

### Recommendation

Accepted D035:

> Every daily or backtest calculation explicitly declares
> `STRICT_POINT_IN_TIME` or `RECONSTRUCTED_RESEARCH`. There is no silent default in the
> public configuration. Development examples use `RECONSTRUCTED_RESEARCH` unless they
> contain preserved vintages. Production-validation claims require
> `STRICT_POINT_IN_TIME`.

Selection pipeline:

1. validate the immutable source dataset independently of a forecast date;
2. select rows whose session date is no later than the forecast session;
3. in strict mode, also require `available_at <= forecast_as_of_timestamp`;
4. create an immutable `MarketSnapshot` from only eligible rows;
5. record candidate, selected, future-date-excluded, availability-excluded, missing,
   and duplicate counts;
6. fail if an already-declared `MarketSnapshot` contains an ineligible observation.

Important distinction:

- a reusable historical store may legitimately contain observations after an earlier
  backtest date;
- those rows are excluded by the selector and are not data errors;
- an immutable as-of snapshot claiming to be eligible may not contain them.

Missing `available_at` behavior:

- error in `STRICT_POINT_IN_TIME`;
- allowed only in `RECONSTRUCTED_RESEARCH` when the source explicitly uses a documented
  reconstructed availability convention;
- the run and every report must display `RECONSTRUCTED_HISTORY`.

Configuration changes after approval:

```yaml
data:
  historical_mode: RECONSTRUCTED_RESEARCH
  calendar_id: US_EQUITIES
```

The example value is not a production default.

## Decision 6: Missing, aligned, stale, and extreme observations

### Minimum history

Accepted D036 accepts D014 with refinement:

> The shared Release 1 data foundation requires at least 750 eligible aligned return
> observations for every required portfolio risk factor after as-of and quality
> selection. Fewer than 750 is an error. Between 750 and the configured estimation
> target is allowed with a visible short-history warning. A model may declare a higher
> minimum but never a lower one.

The 1,250-day estimation target remains D013 and is decided in the baseline-model
package.

### Missing observations

- no forward fill, backward fill, interpolation, or implicit zero return;
- a missing eligible as-of raw close or approved current mark for a held position is an
  error;
- a missing historical observation remains explicit;
- joint models use the intersection of eligible dates after quality selection;
- every excluded security-date receives a stable reason code;
- effective aligned sample size appears in diagnostics and acceptance evidence.

### Stale prices

Accepted policy:

- three consecutive sessions with exactly unchanged raw close:
  `STALE_PRICE_WARNING`;
- five consecutive sessions with exactly unchanged raw close:
  `STALE_PRICE_ERROR` when it reaches the as-of mark of a held security;
- a historical stale sequence not reaching the current mark is retained with flags and
  included or excluded only by an approved model-data policy;
- thresholds count eligible trading sessions, not calendar days;
- volume is optional and cannot be required to clear the flag.

Alternative owner choices:

- warning-only staleness;
- different 3/5 thresholds;
- security-class-specific thresholds, which add configuration and test scope.

Recommendation: accept the 3-session warning and 5-session current-mark error for the
initial research scope.

### Extreme returns

Accepted policy:

- `abs(log_return) > 0.25` creates `EXTREME_RETURN_REVIEW`;
- the observation remains present but cannot enter an approved model fit until it has a
  recorded disposition;
- a supported split/dividend reconciliation can explain but does not silently delete
  the flag;
- accepted dispositions are `CONFIRMED_MARKET_MOVE`, `EXPLAINED_CORPORATE_ACTION`, or
  `DATA_ERROR_REPLACED_BY_NEW_VINTAGE`;
- a data error is corrected only by ingesting a new immutable vintage;
- there is no winsorization or clipping in Release 1.

The threshold is a review trigger, not a claim that a return is impossible.

## Decision 7: Corporate-action identity and ordering

### Problem

The current schema requires recorded effective order but cannot disambiguate two events
with the same effective timestamp.

### Recommendation

Accepted D037:

> Every corporate action has a stable `corporate_action_id`, source revision ID,
> effective timestamp, and non-negative integer `sequence_number`. Within a security,
> actions are applied by `(effective_timestamp, sequence_number,
> corporate_action_id)`. Duplicate ordering keys, missing sequence for tied
> timestamps, conflicting active revisions, or ambiguous action terms are core errors.

Required fields:

| Field | Rule |
|---|---|
| `corporate_action_id` | stable, non-empty event identity |
| `security_id` | stable supported security identity |
| `effective_timestamp` | timezone-aware instant |
| `sequence_number` | integer `>= 0`; unique per security/effective timestamp |
| `action_type` | `SPLIT` or `CASH_DIVIDEND` |
| `split_ratio` | strictly positive and present only for `SPLIT` |
| `cash_dividend_per_post_action_share` | strictly positive USD decimal and present only for `CASH_DIVIDEND` |
| `available_at` | timezone-aware point-in-time availability |
| `data_vintage_id` | immutable dataset vintage |
| `source_revision_id` | immutable source event revision |

Application rules:

1. begin with the frozen starting quantity and raw close;
2. apply eligible actions in canonical order;
3. a split changes quantity but creates no P&L;
4. a later dividend uses the then-current post-action quantity;
5. ending price value uses final post-action quantity and next raw close;
6. dividend cash is added explicitly;
7. missing or ambiguous required actions fail hypothetical P&L.

Corrections:

- never mutate a completed run or prior vintage;
- ingest a new source revision and data vintage;
- point-in-time selection chooses only revisions available by the forecast boundary;
- cancellation/correction lifecycle needs a typed event-status extension before a data
  provider that emits such records is supported.

Milestone ownership after approval:

- M1-002 owns corporate-action domain objects;
- M1-003 owns their CSV ingestion;
- M1-004 owns validation and ambiguity controls;
- M1-005 owns as-of/revision selection;
- M1-009 owns their ordered application in hypothetical P&L.

## Decision 8: Required synthetic fixtures

### Recommendation

Accepted D038:

> Milestone 1 uses only synthetic or deliberately shareable fixtures. The owner
> approves the fixture specifications before implementation; fixture values and
> expected calculations are reviewed as part of the design baseline.

Minimum fixture catalog:

| Fixture | Required evidence |
|---|---|
| Long/short portfolio | signed quantities, explicit cash, exact current-value reconciliation |
| Duplicate-position portfolio | stable duplicate-security error |
| Unsupported instrument/currency | stable fail-closed control result |
| Zero and non-positive inputs | quantity and price validation |
| As-of price history | future session and late-availability exclusion |
| Reconstructed history | mandatory run/report label |
| Short history | error below 750; warning between minimum and target |
| Stale history | 3-session warning and 5-session current-mark error |
| Extreme return | review flag and recorded disposition |
| Log-return pair | independent hand calculation |
| Long/short scenario | exact signed scenario P&L |
| Split interval | quantity change with no artificial P&L |
| Dividend interval | explicit dividend cash |
| Split plus dividend | canonical action order and post-action-share dividend |
| Ambiguous action order | fail-closed result |
| Snapshot hashing | order-independent stable identity and mutation sensitivity |

All expected values are committed as inspectable text or tables, not opaque generated
binaries.

## Accepted data-control outcomes

The stable code namespace is finalized in the error-contract package, but these
behaviors are required:

| Condition | Severity | Continue? |
|---|---|---|
| Duplicate position security | Error | No |
| Zero position quantity | Error | No |
| Unsupported instrument/currency | Error | No |
| Missing held-security as-of price | Error | No |
| Non-positive price | Error | No |
| Position/raw-close mismatch | Error | No |
| Ineligible row inside claimed snapshot | Error | No |
| Missing availability in strict mode | Error | No |
| Fewer than 750 aligned returns | Error | No |
| Three-session unchanged close | Warning | Yes, unless another control fails |
| Five-session stale current mark | Error | No |
| Extreme return awaiting review | Error for approved fit | No fit until disposition |
| Sector `UNKNOWN` | Warning | Yes |
| Ambiguous corporate-action order | Error | No |

## Accepted cross-document synchronization

The accepted D031–D038 contract is synchronized through:

- add D031–D038 to the decision log;
- update `definition/conventions-and-glossary.md` with canonical time/numeric rules;
- update `definition/data-contract.md` with identity, uniqueness, selection, quality,
  corporate-action, and approved-mark contracts;
- update the example configuration with explicit historical mode and calendar ID;
- update M1 backlog ownership and acceptance fixtures;
- update the testing strategy and risk register;
- the offline design reference;
- mark DF-004, DF-005, DF-007, DF-008, DF-013, and DF-015 resolved;
- the full configuration schema accepted in DR-03 / D044.

All design-document synchronization items above are complete in the current worktree.
Executable schemas and test evidence remain gated implementation work.

## Verification required by these decisions

When implementation is later authorized:

- timezone-naive input and non-session as-of values fail;
- early closes and daylight-saving transitions use calendar evidence;
- exact decimals and identifiers produce deterministic hashes;
- reordered position rows produce the same snapshot identity;
- duplicate securities and zero quantities fail without aggregation;
- position/current raw marks reconcile exactly;
- strict and reconstructed modes select the correct vintages and labels;
- no missing observation is silently filled;
- stale/extreme controls reproduce hand fixtures;
- corporate actions apply in canonical order and ambiguous inputs fail;
- all fixture expected values reconcile independently.

## Consequences and reversal

These recommendations intentionally make the ingestion boundary strict. That increases
the preparation required of local data but sharply reduces hidden repair and ambiguous
lineage.

Thresholds may later change through a decision record and new regression fixtures.
Supporting portfolio lots, direct index positions, alternative calendars, or vendor
revision lifecycles would expand the schema and require an ADR.

## Owner acceptance

The project owner accepted DR-02 as recommended on 2026-07-25, including the cash-only
ordinary-run rule and decisions D031–D038. This acceptance authorizes synchronization
of the design documents; at that historical review point it did not by itself authorize
application implementation. The design gate was later closed on 2026-08-08 for
confirmed baseline `b4aed678ebe3ca518fb6676eb991702894fe9047` by
`4c5e47693f6482d781bb1bbb23886044d5606b65`; independent dependency audit and the
qualification commit still precede implementation.
