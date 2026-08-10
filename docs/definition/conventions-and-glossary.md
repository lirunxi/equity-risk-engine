# Conventions and Glossary

## Time

- Release 1 uses the versioned `US_EQUITIES` regular-session calendar.
- Accepted D108 fixes its qualified `XNYS` construction domain at `1970-01-01` through
  `2100-12-31`. Its exact version token is
  `US_EQUITIES:XNYS:1970-01-01:2100-12-31:exchange-calendars:4.13.2`.
- Dates outside that construction domain and navigation before the first or after the
  last actual session fail with stable project errors. A supported civil date may
  still be a weekend or holiday and therefore not a session.
- Calendar support means session semantics only; it never asserts that eligible price
  history exists for a security on every supported date.
- Each forecast records both its US-equity session date and the calendar's official
  session-close timestamp, including scheduled early closes.
- Release 1 risk is one trading session, close to close.
- Input instants must be timezone-aware. Domain comparisons use instants; timezone-naive
  values are errors.
- `as_of_timestamp` must equal an approved session boundary for an ordinary daily run.
- `available_at`, `ingestion_timestamp`, and `effective_timestamp` are instants.
- Daylight-saving and early-close behavior comes from the versioned calendar service,
  never from a fixed wall-clock assumption.
- Canonical hashes serialize instants in UTC RFC 3339 form with exactly six
  fractional-second digits and a `Z` suffix. Reports may additionally show
  America/New_York local time.
- All fitting observations must be eligible at the forecast as-of boundary under the
  calculation's explicit historical-data mode.

These rules implement accepted D031 and D108.

## Scalar and identifier semantics

- Source monetary values, quantities, split ratios, and dividends enter as finite
  base-10 decimals. Exact decimal semantics continue through current valuation and
  realized hypothetical P&L.
- Returns, fitted parameters, simulated returns, simulated prices, and scenario-risk
  calculations use finite IEEE-754 binary64 values.
- Monetary rounding is presentation-only and never feeds back into stored values,
  calculations, comparisons, or hashes.
- Canonical hashes serialize source decimals in the accepted minimal non-exponent
  lexical form: trailing fractional zeros are removed and negative zero is normalized
  to zero.
- NaN and positive or negative infinity are always errors. A calculation that creates
  a non-finite value fails explicitly.
- Business identifiers are required non-empty strings, normalized to Unicode NFC before
  validation and hashing. They are case-sensitive and preserved exactly.
- Surrounding whitespace and control characters in identifiers are errors; they are not
  silently removed.
- Ticker is descriptive metadata, not a key. Canonical outputs render it uppercase.

These rules implement accepted D032.

## Prices and returns

- Adjusted close or an equivalent total-return series is used for historical return estimation.
- For every held security, `position.price` and the eligible as-of raw market `close`
  must match exactly after canonical decimal normalization. Neither source overrides the
  other. A mismatch is a core reconciliation error.
- The matching decimal is the `approved_current_mark`. It drives current value, is the
  base price for simulated total-return-equivalent prices, and is the starting raw close
  for next-day hypothetical P&L.
- Adjusted close is used for return estimation, not current valuation.
- Log return:

  `r[t] = log(P[t] / P[t-1])`

- Simulated future price:

  `P* = P0 * exp(r*)`

- `P*` is a synthetic total-return-equivalent scenario price. It is the value that produces the modeled total shareholder return, not a forecast of an unadjusted exchange close around a dividend or split.
- One-day drift defaults to zero unless a model configuration explicitly says otherwise.

### Historical-data modes

Every daily-risk or backtest calculation explicitly declares one mode; there is no
public default:

- `STRICT_POINT_IN_TIME` requires both a session date no later than the forecast session
  and `available_at <= forecast_as_of_timestamp`. It is required for strict
  point-in-time and production-validation claims.
- `RECONSTRUCTED_RESEARCH` may use a later vintage for an earlier forecast but still
  excludes later session dates. Every run and report is labeled
  `RECONSTRUCTED_HISTORY`, and the evidence cannot support strict point-in-time or
  production-validation claims.

A reusable source store may contain later observations; the as-of selector excludes
them. An immutable snapshot that claims as-of eligibility may not contain an ineligible
observation. These rules implement accepted D035.

### History and quality controls

- Every required portfolio risk factor needs at least 750 eligible aligned returns after
  as-of and quality selection. Fewer than 750 is an error; 750 through one less than the
  configured estimation target is permitted with a visible short-history warning. A
  model may require more, never less.
- Missing observations are never forward-filled, backward-filled, interpolated, or
  converted to implicit zero returns. Joint models use the intersection of eligible
  dates, with reason codes and effective sample size retained.
- Three consecutive eligible sessions with exactly unchanged raw close produce
  `STALE_PRICE_WARNING`.
- Five consecutive eligible sessions with exactly unchanged raw close produce
  `STALE_PRICE_ERROR` when the sequence reaches the as-of mark of a held security.
  Historical stale sequences that do not reach that mark remain flagged and follow only
  an approved model-data policy.
- `abs(log_return) > 0.25` produces `EXTREME_RETURN_REVIEW`. The observation remains
  present but cannot enter an approved fit until it has a recorded disposition:
  `CONFIRMED_MARKET_MOVE`, `EXPLAINED_CORPORATE_ACTION`, or
  `DATA_ERROR_REPLACED_BY_NEW_VINTAGE`.
- Release 1 does not winsorize or clip observations. A data error is corrected by a new
  immutable vintage.

Thresholds count eligible trading sessions, not calendar days. These rules implement
accepted D036.

## Portfolio valuation

- Quantity is positive for a long position and negative for a short position.
- A Release 1 portfolio contains at most one non-zero position for each stable
  `security_id`. Duplicate security IDs and zero quantities are errors; ingestion never
  aggregates or drops them silently.
- A non-zero cash-only snapshot is valid for ingestion, validation, deterministic
  current valuation, and zero-P&L fixtures. `DAILY_RISK`, model fitting, scenario
  generation, and backtesting require at least one supported non-zero security position
  and otherwise fail with `PORTFOLIO_NO_MARKET_RISK_FACTORS`.
- An empty portfolio with zero cash is invalid for an ordinary risk run.
- Current value:

  `V0 = cash + sum(quantity[i] * approved_current_mark[i])`

- Scenario value:

  `V* = cash + sum(quantity[i] * simulated_price[i])`

- Release 1 USD cash is frozen and receives no one-day interest.

Position uniqueness and cash-only behavior implement accepted D033. Current valuation
uses exact source decimals. Scenario valuation and scenario P&L use finite binary64
values without monetary rounding.

## Corporate actions and realized hypothetical P&L

Model estimation uses total-return-adjusted history. Actual next-day hypothetical P&L
is reconstructed from unadjusted approved closes plus explicit corporate actions.
Every action has a stable `corporate_action_id`, immutable `source_revision_id`,
timezone-aware `effective_timestamp` and `available_at`, and a non-negative integer
`sequence_number`. Within a security, actions are applied by:

```text
(effective_timestamp, sequence_number, corporate_action_id)
```

Duplicate ordering keys, missing sequence numbers for tied timestamps, conflicting
active revisions, and ambiguous action terms are core errors.

- a split changes quantity by the split ratio and does not itself create P&L;
- a cash dividend creates cash on the effective ex-dividend interval;
- quantity after a split is used for subsequent price value and per-post-action-share dividend cash;
- a later dividend uses the then-current post-action quantity;
- ending price value uses final post-action quantity and the next raw close;
- corrections create new source revisions and data vintages and never mutate a
  completed calculation.

For one security:

```text
ending value = post-action quantity * next raw close + dividend cash
starting value = starting quantity * current raw close
hypothetical P&L = ending value - starting value
```

If required corporate-action data are missing or ambiguous, hypothetical P&L fails closed. It is not approximated from a silently revised adjusted series.

These rules implement accepted D037. The accepted D038 synthetic fixture catalog
verifies long/short valuation, selection, history controls, action ordering, and exact
hand calculations using only inspectable, shareable text or table fixtures.

## P&L

- Internal signed P&L:

  `PnL = V* - V0`

- Gain is positive.
- Loss is negative.
- Loss variable, when used:

  `L = -PnL`

## VaR

Public VaR is reported as a non-negative loss amount:

`VaR(c) = max(0, -quantile(PnL, 1-c))`

The untruncated quantile is retained internally so unusual portfolios are not silently distorted.

## Expected Shortfall

Expected Shortfall is the raw mean loss in the worst `1-c` probability mass. Analytical
delta-normal and analytical delta-t use their accepted closed-form distributional
formulas. Scenario-capable methods use explicit scenario weights and a fractional
boundary observation when required. ES is not conditioned on publicly truncated VaR.

The engine retains:

- raw loss quantile;
- raw tail-mean loss;
- public VaR: `max(0, raw loss quantile)`;
- public ES: `max(0, raw tail-mean loss)`.

Therefore an all-profitable scenario set has zero public VaR and ES while retaining
negative raw loss statistics for diagnosis. The exact weighted finite-sample algorithm
and interpolation version are recorded in the calculation manifest.

## Scenario

One scenario is one joint return vector for every modeled risk factor at the same horizon. Revaluing the frozen portfolio under that vector produces one portfolio P&L.

## Historical Simulation

Uses aligned historical return vectors as scenarios without volatility filtering.

## Filtered Historical Simulation

Removes estimated conditional volatility from historical returns, resamples standardized same-date residual vectors, and rescales them using current conditional volatility.

## Analytical delta-t

Fits a zero-location covariance-matched multivariate Student-t distribution with one
common degrees-of-freedom parameter, then projects it through valuation-produced signed
dollar exposure. With `v = x' C x`, `sigma_p = sqrt(v)`, and
`s_p = sigma_p * sqrt((nu - 2) / nu)`, the delta loss `L = -x' r` is a univariate
Student-t variable with degrees of freedom `nu` and scale `s_p`. Closed-form Student-t
quantile/density formulas produce VaR and ES; homogeneous analytical Euler formulas
produce signed position and group contributions. It generates no scenario, random
draw, empirical tail, or Monte Carlo precision result.

## Hypothetical P&L

The next-day value change of the prior day’s frozen positions under actual next-day market changes. It excludes new trades and is the primary backtesting target.

## Actual P&L

Observed business P&L that may include new trades, intraday activity, fees, and other effects. It is not the primary model-isolation target.

## Calculation and execution attempt

A **calculation** is the deterministic financial work identified from its immutable
run-type-specific inputs, code source, normalized configuration, and applicable model
or random-stream inputs. Identical deterministic inputs have the same
`calculation_id`.

An **execution attempt** is one operational effort to produce that calculation. Its
`attempt_id`, timestamps, host, runtime, events, and final status do not change
calculation identity. Separate attempts may therefore share one `calculation_id`.

## Accepted DR-09 conventions

**Status: OWNER-ACCEPTED; exact baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` owner-confirmed and design-finalization
gate CLOSED on 2026-08-08 by
`4c5e47693f6482d781bb1bbb23886044d5606b65`.** D087–D107 and the following definitions
are the current Release 1 design. They supersede or refine only conflicting D001–D075
text; unaffected accepted conventions remain in force. Dependency manifests and locks
are formally qualified: technical checks and the mandatory independent audit pass,
and qualification commit `15c96cc4388564868fe15abee900616dc870b490` records the
package. M1-001 now implements the shared time/calendar, exact-decimal, identifier,
canonicalization, hash, and order definitions. Portfolio, provider, API, valuation,
model, risk, backtest, and presentation definitions remain targets for their later
bounded items.

### Retail weight portfolio intent

`RETAIL_WEIGHT_PORTFOLIO_V1` is the ordinary dashboard input intent:

It is the only ordinary analysis input: after one-time provider setup, prices, history,
corporate actions, and the SPY benchmark are acquired online. The ordinary dashboard
has no market-data upload or manual-price field.

- `base_currency` is USD;
- `portfolio_amount` is a positive finite base-10 decimal with at most 18 significant
  digits and no more than two fractional digits;
- there are one to 100 holding rows, each with a user-entered ticker and positive finite
  decimal weight;
- ticker syntax is 1–20 ASCII letters/digits plus dot or hyphen, case-normalized for
  lookup while visible provider translation is retained;
- canonical weights are fractions in `(0, 1]`, have at most 12 fractional and 18
  significant digits, and sum exactly to `1` after accepted decimal normalization; and
- duplicate resolved securities, zero/negative weights, ambiguity, unsupported
  instruments, non-USD listings, or invalid symbols fail before acquisition.

Under D111/ADR-0008, every ordinary holding must resolve through mandatory OpenFIGI v3
and Tiingo catalog/metadata agreement as an exact US-listed USD `Common Stock`.
ADRs/depositary receipts, preferreds, closed-end funds, mutual funds, ETFs/ETPs, ETNs,
derivatives, OTC listings, and ambiguous/missing/inconsistent taxonomy fail closed.
SPY remains available only through the separately pinned system-benchmark path; the
generic internal ETF vocabulary does not authorize a user ETF holding.

`allocation_amount[i] = portfolio_amount * weight[i]` is exact decimal business data.
The intent never implies actual shares, lots, cash, cost basis, trades, or historical
performance. The interface may display percentages, the running total, and allocation
dollars, but cannot silently normalize, create a cash residual, aggregate duplicates,
trim a symbol into another symbol, or substitute a listing. A correction is a new
intent.

Retail valuation is exact-dollar notional total-return math, not fractional-share
rounding. With `x[i] = portfolio_amount * weight[i]`:

```text
V0 = portfolio_amount = sum(x[i])
V_scenario = sum(x[i] * exp(R_scenario[i]))
PnL_scenario = V_scenario - V0
```

These equations apply only to scenario-capable evaluations. Analytical delta-normal
and analytical delta-t receive `x` from valuation and use first-order
`PnL_delta = x' r`; they do not create `V_scenario` or scenario P&L. The analytical
delta-t proxy is unbounded and may exceed entered notional in a sufficiently extreme
tail; it is never silently capped.

`STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D` is the retail form of the accepted primary
one-session D025 target. It represents `x[i] / raw_close[t,i]` as an exact rational
synthetic-unit ratio, freezes it for one session, and applies eligible splits/dividends
plus the next raw close in canonical D025 order. Missing or ambiguous actions fail.
The rational unit is mathematical notional, not a tradable share; monetary HPL remains
exact rational until binary64 statistical scoring.

`STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION` is a different,
diagnostic-only wealth process. For origin `t` and terminal eligible session `u`,
`G[i] = adjusted_close[u,i] / adjusted_close[t,i]` and
`PnL_10D = sum(x[i] * (G[i] - 1))`. It deliberately inherits the provider adjusted-
return convention, including distribution reinvestment inside each security, so it
matches the ten-session FHS/direct-HS forecast target. It is not D025 HPL, actual
performance, or promotion/regulatory evidence. A dividend before `u` followed by a
price move normally makes it differ from cash-accumulating D025 HPL; exact
reconciliation, pooling, or relabeling is prohibited.

No share rounding, user-directed trade, fill, residual cash, or cross-holding
rebalancing is invented. Positive-price long-only scenario loss cannot exceed entered
notional, although liquidity, fees, taxes, and financing remain unmodeled.

### Ticker and provider resolution

Ticker remains mutable user intent, never a durable key. A provider-resolution record
contains the provider and symbol, stable provider identifier when available, exchange,
currency, instrument type, active state, name, effective interval, retrieval instant,
and response digest. Tiingo `permaTicker` is retained when returned but is not assumed
to exist. `security_id` is derived under a versioned resolution policy from stable
resolution content. Multiple plausible matches, history discontinuity, inactive or
unsupported listings, and inconsistent metadata fail for explicit user correction;
the adapter never guesses.

### Accepted acquisition, history origin, and freshness

`MARKET_DATA_ACQUISITION` is a nondeterministic workflow boundary, not a financial
calculation. A canonical provider request has `acquisition_request_id`; each network
effort has a unique `acquisition_attempt_id`; validated canonical business content
determines snapshot hashes; and only the downstream network-isolated financial run has
`calculation_id` and financial `attempt_id`. `workflow_id` is distinct from all of
them. Identical requests may return corrected bytes.

The accepted top-level `historical_mode` stays closed to `RECONSTRUCTED_RESEARCH` and
`STRICT_POINT_IN_TIME`. Accepted DR-09 requires `history_origin`:

- `PROVIDER_CURRENT_RECONSTRUCTION` requires reconstructed mode and displays
  `RECONSTRUCTED_PROVIDER_HISTORY`; it is current vendor history and never point-in-time
  or promotion evidence;
- `ENGINE_ARCHIVED_VINTAGE` may use strict mode only when the exact data were captured
  and sealed before the forecast-issue boundary; it displays
  `ARCHIVED_POINT_IN_TIME`; and
- `EXTERNAL_ARCHIVED_VINTAGE` retains accepted strict mode for externally preserved
  CLI/reviewer vintages.

Mode, origin, and display label cannot be pooled or relabeled. Sealing today's download
does not recreate yesterday's vintage. Later corrections create new acquisition and
snapshot identities; they never rewrite prior evidence.

Under `TIINGO_EOD_FINALIZED_SESSION_V1`, the latest eligible session is the most recent
`US_EQUITIES` session whose 20:15 America/New_York finalization cutoff has passed.
Before that cutoff the previous finalized session is selected. `market_data_cutoff` is
that session's official close; `forecast_issued_at` is the later aware instant when the
forecast seals. A forward forecast is strict only when inputs were available and it
seals before the next target session opens. Historical downloads never invent past
`available_at` values from session dates or today's retrieval. Network and explicitly
consented sealed-cache use produce distinct downstream calculation identities; stale
cache use carries exact age and `STALE_CACHED_DATA`. `STALE_CACHE_MAX_AGE_V1` permits
consent only until the earlier of three completed sessions or seven calendar days.
D114 counts completed sessions strictly after the cached session through the latest
provider-finalized session and calendar days from the Eastern evaluation date. Its
exclusive deadline is the earlier fourth-subsequent-session 20:15 Eastern cutoff or
eighth-day Eastern midnight; offer and consent both enforce it.

### Static-weight research

`STATIC_TARGET_WEIGHT_RESEARCH` resets the same input amount and weights at each historical
forecast origin, freezes the resulting starting allocation over that one- or
ten-session realization horizon, and starts a new hypothetical portfolio at the next
origin. Exact rational synthetic units plus raw closes and explicit eligible actions
produce one-session `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D`. Ten-session diagnostics
instead use `STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION` from the
sealed provider adjusted-close gross relative. It is a backtest of today's mix, not the
investor's actual historical holdings or performance. The two horizon-specific wealth
processes cannot be reconciled or pooled. Accepted `HISTORICAL_SNAPSHOT_SCHEDULE` plus
raw-close/action HPL remains the strict historical-portfolio evidence path and cannot
be pooled with either static-weight research series.

### Accepted retail descriptive analytics

`RETAIL_ANALYTICS_V1` uses complete aligned simple-return rows and never fills missing
observations:

- the portfolio daily return is the current target-weight, daily-rebalanced
  `sum(weight[i] * simple_return[t,i])` reconstruction;
- annualized volatility is the latest 252-return sample standard deviation times
  `sqrt(252)` and is `NOT_AVAILABLE` below 252;
- SPY beta is same-row sample covariance divided by SPY sample variance, and correlation
  uses the same latest 252 rows; zero benchmark variance fails;
- maximum drawdown is the greatest peak-to-trough loss on the latest 1,250-return wealth
  index, or all eligible 750–1,249 rows with exact period disclosed;
- concentration is `HHI = sum(weight[i]^2)` and effective holdings is `1 / HHI`; and
- diversification benefit is weighted standalone volatility minus portfolio volatility,
  reported as both that absolute volatility difference and the difference divided by
  weighted standalone volatility, on the same 252 rows; correlation uses the same
  visible aligned-window/no-fill policy.

Sector concentration is `NOT_AVAILABLE` under `TIINGO_EOD_V1`; it requires a later
governed taxonomy/vintage/licensing/reconciliation decision and is never inferred.

These are descriptive current-mix reconstructions, not actual investor returns. They
never feed a model/backtest without a separately accepted contract. Display
annualization by `sqrt(252)` does not permit square-root scaling of VaR or ES.

### Deterministic FHS

Accepted DR-09 supersedes the earlier random-resampling FHS definition with
semantic-major version 2:

- `DETERMINISTIC_FILTERED_HISTORICAL_1D` enumerates every complete centered,
  unit-sample-variance normalized residual row once in source-session order, scales it
  by the current one-step conditional variance forecast, assigns weight `1 / n`, and
  retains the exact source session;
- `DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D` requires the latest 1,250 aligned
  rows to be consecutive eligible sessions and enumerates their 1,241 chronological,
  overlapping, non-circular blocks, recursively updates GJR/GARCH
  conditional variance through ten steps, sums the ten factor returns, and applies the
  terminal return once to the frozen starting allocation; and
- neither method accepts FHS RNG, replacement, bootstrap point estimation, a requested
  scenario count, replications, circular blocks, independent factor/day sampling,
  drift, square-root-of-time scaling, or within-horizon rebalancing.

A gap in the required window makes ten-session output unavailable. The symmetric
accepted fallback uses `gamma = 0`; no other fallback or silent repair is added.
Ten-session FHS requires exactly 1,241 blocks and prominently reports
block count, fractional 99% VaR and 97.5% ES tail mass, distinct tail clusters, and
source-block range. Exact enumeration is deterministic evidence, not a claim of tail
completeness.

`DIRECT_HISTORICAL_10D_CONTROL` is the mandatory simple challenger. On the same latest
1,250 aligned consecutive-session set, it equal-weights the resulting exact 1,241
chronological, overlapping, non-circular ten-row blocks of observed log returns, applies the summed
terminal return once to the frozen notional allocation, and uses no filter, recursion,
resampling, RNG, scaling, wrap, or rebalancing. It remains a separate method identity
and is displayed beside—not averaged into—FHS.

At the required 1,241 blocks, 99% VaR is the 13th-worst loss; the 97.5% ES tail contains
the 31 worst losses plus 2.5% of the 32nd-worst loss. Both the 12.41-block VaR tail
mass and 31.025-block ES mass remain visible.

### Accepted horizons, risk pair, and dashboard language

The one-session grid remains VaR at 95%, 97.5%, and 99% and ES at 97.5% and 99%. Both
deterministic FHS and the direct-HS control produce ten-session public 99% VaR, public
97.5% ES, and stored matching 97.5% VaR for joint scoring. Unsupported model/horizon
pairs are `NOT_APPLICABLE`; they are never scaled from one session. If either required
ten-session method/history is unavailable, one-session detail may survive only as a
sealed `PARTIAL` result without a success headline.

The accepted dashboard design renders VaR as a loss threshold, never maximum possible
loss.
Calibration language is limited to `NOT_ENOUGH_EVIDENCE`,
`NO_EVIDENCE_OF_MISCALIBRATION`, `WATCH`, and `CONCERN`; “safe,” “passed,” “accurate,”
and “proven” are prohibited. Accepted D106 withdraws D076/D080–D083 and leaves only
D077–D079/D084–D086 as narrowed **Proposed post-Release-1** Canadian regulatory
research. Neither retail ten-session method is an OSFI measure or regulatory capital.
