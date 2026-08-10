# Design Review 09: Retail Dashboard, Online Data, and Deterministic FHS

- Status: **Accepted**
- Prepared: 2026-08-03
- Owner approval: Accepted 2026-08-08
- Decisions: D087–D107
- Architecture records: accepted ADR-0005, ADR-0006, ADR-0007, and post-gate
  amendments ADR-0008 and ADR-0009
- Confirmed design baseline: `b4aed678ebe3ca518fb6676eb991702894fe9047`
- Design-finalization gate: Closed by
  `4c5e47693f6482d781bb1bbb23886044d5606b65`
- Dependency qualification: **PASS** — technical checks and mandatory independent
  audit pass; qualification commit `15c96cc4388564868fe15abee900616dc870b490`
  records the package
- Application implementation: **M1 complete; M2-001–M2-008/full suite pass; M2 audit
  and checkpoint pending** — M1's ten items, full suite, independent audit, and checkpoint
  `21af7d994e0389d474bd21df0adaeb8d6b586901` pass. D115's executable strict loopback
  HTTP boundary and D116's accessible bundled browser input flow exist locally; no
  market model, risk calculation, or backtest exists yet.

## Owner acceptance

The project owner accepted DR-09/D087–D107 and ADR-0005–ADR-0007 as the complete
Release 1 replacement package on 2026-08-08. Acceptance records the polished local
dashboard, ticker/weight/portfolio-amount input, governed online market-data
acquisition, deterministic rather than resampled FHS, ten-session 99% VaR,
ten-session 97.5% ES, and professional backtesting boundaries below. It authorizes
cross-document synchronization and audit, not application implementation. The owner
later confirmed candidate baseline `b4aed678ebe3ca518fb6676eb991702894fe9047` on
2026-08-08 and directed the separate gate closure, recorded by
`4c5e47693f6482d781bb1bbb23886044d5606b65`. Pre-M1 dependency qualification passes:
technical checks and the mandatory independent audit pass, and the dedicated
qualification commit `15c96cc4388564868fe15abee900616dc870b490` records the
package. M1-001 subsequently entered as the first bounded implementation item. Its
internal domain primitives, shareable fixture, tests, and owner-accepted D108
correction are implemented and pass local gates; focused independent re-audit is
complete with a PASS WITH LIMITATIONS recommendation and no findings. Its disclosed
wider runtime-matrix limitation remains assigned to pinned CI. M1-002 implements only
internal vocabulary/status policy and tests; its first-audit fixes and focused re-audit
pass. M1-003 through M1-010 then completed, and the full M1 suite, independent audit,
and checkpoint pass. All eight M2 items are complete under D109/D110. D115's executable
strict loopback HTTP schema/workflow boundary and D116's accessible bundled browser
input flow exist. The one M2 suite and independent audit pass; checkpoint
`744a07da5a9cd517a829c8a125eaf734d70e842d` records the package. The M3 D112
foundation is READY under owner-accepted D118/ADR-0010 and begins after its dedicated
gate-closure checkpoint. No market model, risk calculation, or backtest exists before
that checkpoint.

The first mandatory M1-001 audit found that the underlying calendar provider's
default construction range moved with wall-clock time. The owner accepted D108 on
2026-08-09 to remove that ambiguity. Project XNYS calendars are constructed over the
fixed inclusive domain `1970-01-01` through `2100-12-31`; the project calendar token
includes those bounds and the exact provider/version; out-of-domain requests and
navigation before the first or after the last supported session fail with stable
project `ValueError` messages. Calendar support does not imply that price history is
available for the same dates. This post-baseline implementation refinement closes an
M1-001 determinism defect; it does not reopen the design gate or change DR-09 product
scope.

On 2026-08-09 the owner accepted D111/[ADR-0008](../adr/0008-openfigi-common-stock-resolution.md)
after M2-001 qualification proved that Tiingo's stable taxonomy could not enforce the
accepted subtype boundary. D111 uses anonymous OpenFIGI v3 as mandatory
identity/taxonomy evidence, retains Tiingo as the sole price/action provider, narrows
ordinary user holdings to exact US-listed USD common stocks, rejects user ETFs/ETPs,
and retains SPY only as the separately pinned system benchmark. This is an accepted
post-gate amendment, not a reopening of DR-09's financial-model design.

On 2026-08-09 the owner also accepted D117/[ADR-0009](../adr/0009-analytical-delta-t.md)
under D112 change control. D117 replaces Release 1 semantic-major-v1 Student-t Monte
Carlo in full with semantic-major-v2 `STUDENT_T/ANALYTICAL_DELTA_T` producing
`ANALYTICAL_RISK`. The zero-location covariance-matched multivariate-t fit, one common
fitted `nu`, no calibration fallback, `student-t` slug, and independent promotion
candidate remain. Evaluation uses linear loss `L = -xᵀr`, closed-form VaR/ES, and
signed analytical Euler VaR/ES contributions; RNG, scenario count, replication,
Monte Carlo precision, scenarios, weights, tails, and scenario contributions are
prohibited or `NOT_APPLICABLE`. Normal-MC validation alone remains stochastic.
Historical v1 Student-t identities/artifacts remain readable and are never pooled with
or reinterpreted as v2. This accepted amendment does not rewrite the DR-09 acceptance
history or reopen the closed gate.

Owner acceptance supersedes or refines the conflicting portions of D001, D004, D008,
D010, D011, D030–D031, D035, D039–D040, D044, D050, D056, D058, D061–D064,
D066–D071, D074, and D075. It preserves the unaffected financial, identity, artifact,
failure, and verification controls in D001–D075. D106 narrows DR-08 to separate
post-Release-1 Canadian regulatory research: D076 and D080–D083 are withdrawn as
superseded, while D077–D079 and D084–D086 remain proposed and unimplemented.

### Accepted-decision disposition

| Existing decision boundary | Accepted disposition under DR-09 |
|---|---|
| D002/D028 supported position universe | Retain generic internal/secondary-research long/short equity/ETF plus settled-cash semantics. D111 subsequently constrains `RETAIL_WEIGHT_PORTFOLIO_V1` to long-only exact common stocks, rejects user ETFs/ETPs, and retains only pinned system SPY outside that user universe |
| D003, D005–D007, D009, D012–D020, D023–D027, D029, D032, D036–D038, D041–D043, D045–D049, D051–D055, D057, D059–D060, D065, D072–D073 | Retain; apply the same conventions and controls to the new surfaces and horizon where applicable |
| D033/D034 | Retain exact quantity-snapshot uniqueness/mark reconciliation for secondary workflows; in retail mode reject duplicates after stable resolution and use the one sealed provider raw close as the mark rather than inventing a second user price |
| D001 | Supersede “internal platform” as the primary product with local retail educational decision support; retain research-grade and non-regulatory limits |
| D004/D006 | Expand the one-session-only boundary; retain the complete one-session grid and add the exact ten-session grid in this review |
| D008 | Retain validated local inputs for secondary reviewer workflows; replace them with governed online acquisition for the ordinary dashboard |
| D010/D011/D021/D068 | Make the dashboard primary, CLI secondary, and keep the separate self-contained report; supersede only the dashboard deferral |
| D030 | Add horizon/method capability discrimination; preserve the accepted availability states |
| D031/D035 | Separate market-data cutoff from forecast issue time and refine reconstructed/strict provenance without weakening future-data exclusion |
| D039/D040/D066/D067 | Add portfolio intent, acquisition request/attempt, provider-resolution, snapshot, workflow, API, and horizon discriminators while preserving content-addressed snapshots and immutable sealed financial attempts |
| D044 | Extend the strict CLI/config principle to versioned local HTTP requests, responses, states, and typed errors |
| D050/D075 | Remove FHS from stochastic streams/replications; D117 further removes Student-t, leaving the accepted RNG and 20-replication precision/convergence evidence only for normal-MC validation |
| D056/D074 | Replace FHS sampling/evaluation with semantic-major-v2 deterministic methods; D117 separately replaces Student-t MC with semantic-major-v2 analytical delta-t while preserving the closed typed model contract |
| D058/D061–D064 | Add static-target-weight research and horizon-dependent overlap-aware inference/evidence tiers; retain immutable ledgers, proper scores, holdout, and owner-only promotion |
| D069–D071 | Add separate online-acquisition and browser/API budgets/threat controls; retain local privacy and network-disabled calculations/reports |

## User outcome

A retail investor opens a local browser dashboard and enters only:

1. total portfolio amount in USD;
2. one to 100 US-listed USD common-stock tickers; and
3. a positive long-only weight for each ticker.

After a one-time local Tiingo-token setup, the application resolves the holdings by
mandatory OpenFIGI/Tiingo agreement, downloads governed Tiingo end-of-day market data,
validates and seals the inputs, runs every
eligible Release 1 model, and displays understandable portfolio risk, model comparison,
data quality, and backtesting evidence. It never asks the investor to upload price or
corporate-action files for the ordinary dashboard workflow.

The product is educational decision support. It does not recommend trades, label a
portfolio safe, predict the maximum possible loss, calculate regulatory capital, or
claim that a reconstructed historical backtest proves future performance.

## Scope transition

| Topic | Accepted pre-DR-09 baseline | Accepted Release 1 replacement |
|---|---|---|
| Primary user | owner/quantitative reviewer | self-directed retail investor, with reviewer detail available |
| Primary surface | CLI | local interactive browser dashboard |
| Ordinary portfolio input | quantity snapshot in local files | USD amount plus ticker/weight rows |
| Ordinary market input | validated local CSV/Parquet | governed online EOD acquisition and sealed local snapshot |
| CLI | primary orchestration | secondary diagnostics, automation, and release evidence |
| FHS scenarios | random complete-row resampling | deterministic complete-row enumeration |
| Risk horizon | one US session | existing one-session suite plus deterministic-FHS estimate and direct-HS control at ten-session 99% VaR and 97.5% ES |
| Backtest presentation | reviewer-oriented evidence | same rigorous evidence with retail explanations and explicit evidence tiers |
| Runtime network | calculations offline | acquisition online; sealed calculations and reports remain network-isolated |
| Dashboard | deferred | required Release 1 surface |

## Product and portfolio contract

### Portfolio intent

The browser submits a `RETAIL_WEIGHT_PORTFOLIO_V1` intent. Its business content is:

- `base_currency = USD`;
- `portfolio_amount`, a positive finite base-10 decimal with at most 18 significant
  digits and no more than two fractional digits;
- one to 100 holding rows;
- each row contains a user-entered ticker and a positive finite decimal weight;
- ticker input is 1–20 ASCII letters/digits plus dot or hyphen, is case-normalized for
  lookup, and any provider symbology translation remains visible in the resolution
  record;
- canonical weights are fractions in `(0, 1]`, have at most 12 fractional digits and
  18 significant digits, and are supplied or displayed as percentages;
- canonical weights must sum exactly to `1` after decimal normalization; and
- duplicate canonical ticker entries, zero or negative weights, unsupported symbols,
  OTC instruments, preferred shares, mutual funds, derivatives, non-USD listings, and
  ambiguous resolutions fail before acquisition.

Under D111, supported retail common stock requires exactly one compatible OpenFIGI v3
mapping with `securityType` and `securityType2` both `Common Stock`, non-null FIGI/
composite/share-class identifiers, and matching Tiingo stable catalog/metadata
evidence. ADRs/depositary receipts, preferreds, closed-end funds, mutual funds,
ETFs/ETPs, ETNs, derivatives, OTC/non-US/non-USD listings, and missing, ambiguous, or
inconsistent taxonomy fail. SPY is system-only.

The interface may show a live total and allocation dollars, but it may not silently
normalize weights, infer a cash residual, aggregate duplicates, trim an unsupported
symbol into a supported one, or substitute a different listing. Corrections produce a
new portfolio intent.

`allocation_amount[i] = portfolio_amount * weight[i]` is exact decimal business data.
The input does not claim actual tax lots, historical trades, share quantities, cash,
cost basis, or realized investor performance. The ordinary dashboard is therefore
long-only. The existing quantity-snapshot contract remains available to the secondary
research CLI, but it is not the default retail workflow.

The retail valuation contract does not round to brokerage shares. At an origin, exact
allocation dollars `x[i] = amount * weight[i]` form a notional portfolio:

```text
V0 = amount = sum(x[i])
V_scenario = sum(x[i] * exp(R_scenario[i]))
PnL_scenario = V_scenario - V0
```

Scenario arithmetic converts exact allocation decimals once at the accepted binary64
numerical boundary. Realization semantics are horizon-specific and may not be pooled:

- the accepted primary one-session target remains frozen-position D025 HPL. Accepted
  retail identity `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D` represents
  `x[i] / raw_close[t,i]` as an exact rational synthetic-unit ratio, freezes that ratio,
  applies every eligible split and cash dividend in canonical order, and revalues at
  the next raw close. Missing or ambiguous actions fail closed. The exact rational
  monetary HPL converts to binary64 only for statistical scores; and
- the new diagnostic ten-session target is
  `STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION`. For terminal eligible
  session `u`, it uses the sealed provider adjusted-close gross relative
  `G[i] = adjusted_close[u,i] / adjusted_close[t,i]` and
  `PnL_10D = sum(x[i] * (G[i] - 1))`. This deliberately adopts the provider-defined
  distribution-reinvestment convention inside each security so it matches the
  adjusted-total-return process forecast by deterministic FHS and direct HS. It is not
  D025 HPL, actual investor performance, a brokerage-reinvestment simulation, or
  promotion/regulatory evidence.

Provider adjusted returns remain estimation data for the one-session model but never
override or replace D025 HPL. No exact multi-session reconciliation between
cash-accumulating D025 HPL and a reinvested provider total-return factor is required or
permitted: the two wealth processes differ whenever a distribution precedes the
terminal session and price subsequently moves. The rational one-session unit is a
mathematical notional, not a tradable share quantity or claim about the investor's
holdings. No share rounding, user trade, residual cash, or brokerage fill is invented.
Under positive-price long-only semantics, scenario loss cannot exceed the entered
notional, although this does not model liquidity, fees, taxes, or financing.

For retail mode the eligible provider raw close is the sole
`approved_current_mark`; it is sealed and displayed, but there is no fictitious
user-supplied position price to reconcile against. D034's independent position/raw-close
reconciliation remains mandatory for quantity-snapshot workflows.

### Ticker resolution

Ticker is user input, never the durable key. The acquisition adapter resolves it to an
immutable provider-resolution record containing provider, provider symbol, stable
provider identifier when available, exchange, currency, instrument type, active state,
name, effective interval, retrieval time, and response digest. Tiingo's `permaTicker`
is retained when returned, but the design does not assume that a beta or absent field
is always available.

The canonical `security_id` is derived from the approved resolution policy and stable
resolution content. An exact supported active match proceeds. Multiple plausible
matches, ticker-history discontinuity, an inactive security, an unsupported share
class, or inconsistent metadata requires an explicit user correction and a new intent;
the adapter never guesses. Two different entered tickers/aliases that resolve to the
same `security_id` are duplicate holdings and fail; they are not silently combined.

Before `Analyze portfolio` is enabled, every row displays resolved issuer/name,
exchange, instrument type, currency, stable ID, eligible-history depth, and allocation
dollars. Clicking the action confirms those visible resolutions; there is no separate
hidden confirmation or substituted listing.

### Static-weight research semantics

Risk at the current as-of session uses the entered allocation dollars. Historical
dashboard analysis is explicitly `STATIC_TARGET_WEIGHT_RESEARCH`:

- at each forecast origin, the same input amount and weights establish the hypothetical
  starting allocation;
- no user-directed trading or cross-holding rebalancing occurs inside the one- or
  ten-session realization horizon;
- the next forecast origin starts a new hypothetical portfolio at the input weights;
- raw closes plus explicit eligible splits/dividends produce the one-session
  `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D`; the separate ten-session realization uses
  the provider adjusted-close gross relative and its within-security distribution-
  reinvestment convention; and
- every result states that it is a backtest of today's mix, not the investor's actual
  historical holdings or performance.

Strict historical-portfolio evidence still requires the accepted immutable quantity
snapshot schedule and raw-close/corporate-action HPL contract. The two evidence modes
cannot be pooled or relabeled.

## Dashboard information architecture

### 1. Portfolio builder

- total amount input with USD formatting;
- editable ticker/weight rows, keyboard-friendly add/remove controls, and a persistent
  100% total;
- inline resolution and validation state per row;
- resolved security name/type/exchange so the investor can catch the wrong listing;
- one primary `Analyze portfolio` action; and
- one-time provider connection status outside the ordinary portfolio form.

### 2. Analysis overview

- current portfolio amount and as-of session;
- one-session VaR and ES model range rather than an invented single “best” number;
- deterministic-FHS and direct-HS-control ten-session 99% VaR and 97.5% ES in dollars
  and percent, presented side by side rather than averaged into a consensus;
- annualized volatility, historical maximum drawdown, benchmark beta/correlation,
  concentration, effective number of holdings, and diversification benefit;
- plain-language definitions, limits, and “loss threshold, not maximum loss” wording;
- visible provider, data vintage, freshness, evidence mode, model, horizon, and status.

The fixed result header also states input amount, selected market-data session/cutoff,
forecast issue time, target horizon/session, method/model version, provider vintage,
scenario/block count, portfolio/history mode, and sealed attempt ID. It remains visible
while the investor changes tabs.

The fixed Release 1 benchmark is the system-resolved SPY listing under
`BROAD_US_EQUITY_BENCHMARK_V1`, pinned to OpenFIGI composite FIGI `BBG000BDTBL9` and
Tiingo symbol `SPY`. It is a hidden system input only in the sense that the
user does not type it: the benchmark policy and resolved security are visible, versioned,
and included in deterministic identity.

`RETAIL_ANALYTICS_V1` fixes the descriptive metrics so the UI cannot improvise them:

- portfolio daily simple return is the current target-weight, daily-rebalanced return
  `sum(weight[i] * simple_return[t,i])` over complete aligned sessions;
- annualized volatility is sample standard deviation of the latest 252 such returns
  times `sqrt(252)`, with the actual count shown and `NOT_AVAILABLE` below 252;
- benchmark beta is sample covariance of portfolio and SPY simple returns divided by
  SPY sample variance over the same latest 252 complete sessions; correlation uses the
  same rows and fails if benchmark variance is zero;
- maximum drawdown is the largest peak-to-trough loss on the wealth index formed from
  the latest 1,250 target-weight daily returns, or all eligible rows when 750–1,249,
  with the exact period shown;
- concentration is `HHI = sum(weight[i]^2)` and effective holdings is `1 / HHI`;
- diversification benefit is both `sum(weight[i] * standalone_vol[i]) - portfolio_vol`
  and that difference divided by weighted standalone volatility, using the same
  252-session window; and
- correlation views use the same visible aligned-window policy and never fill missing
  observations; sector concentration remains unavailable under the initial provider
  contract as specified below.

These are descriptive current-mix reconstructions, not the user's actual historical
returns, and they never feed a model or backtest unless a separate accepted contract
explicitly says so. The `sqrt(252)` volatility display convention is not permission to
square-root-scale VaR or ES across horizons.

### 3. Risk and model comparison

- one-session VaR at 95%, 97.5%, and 99% and ES at 97.5% and 99% for every capable
  Release 1 model;
- ten-session 99% VaR and 97.5% ES for deterministic FHS and the direct Historical
  Simulation control, with the matching ten-session 97.5% VaR needed for joint VaR/ES
  evaluation;
- dollar and portfolio-percent values, common as-of data, and explicit capability
  states;
- distribution and tail views, model dispersion, and scenario count/effective tail
  count; and
- no automatic model promotion, averaged “consensus VaR,” green safe badge, or hidden
  fallback.

### 4. Risk drivers

- portfolio weights and dollar allocation;
- analytical delta-normal VaR contributions where mathematically supported;
- scenario-tail ES contributions for HS and deterministic FHS, plus signed analytical
  Euler VaR/ES contributions for delta-normal and analytical delta-t;
- top downside drivers, holding concentration, correlation heat map, and most
  consequential historical/FHS episodes; and
- exact reconciliation of contribution totals to their source metric.

Scenario VaR contributions remain unavailable in Release 1; the dashboard must not
mislabel ES contributions as VaR contributions.

Sector concentration is `NOT_AVAILABLE` under `TIINGO_EOD_V1`: the EOD adapter does
not silently source or infer a sector taxonomy. It enters the dashboard only through a
later governed metadata-source decision defining taxonomy, vintage, missing-sector
behavior, licensing, and reconciliation.

### 5. Backtesting

- a forecast-versus-realized-loss timeline with breach markers;
- observed/expected breach counts, confidence intervals, breach severity, and
  loss-to-VaR ratio;
- VaR quantile scores, joint VaR/ES FZ0 score, Z1/Z2 ES diagnostics, and paired model
  comparisons;
- sample completeness, evidence tier, reconstructed-versus-archived history, and
  static-weight warning;
- ten-session overlap disclosure and the ten staggered cohort results; and
- human language limited to `NOT_ENOUGH_EVIDENCE`, `NO_EVIDENCE_OF_MISCALIBRATION`,
  `WATCH`, and `CONCERN`.

### 6. Data, methodology, and lineage

- provider attribution, terms reminder, session/calendar, exact freshness cutoff, and
  cached/stale status;
- data-quality findings, missing-history reasons, corporate-action/adjustment lineage,
  and corrections;
- model formulas, fallback state, deterministic FHS scenario/block lineage, and tail
  concentration; and
- sealed calculation/attempt/report identifiers with an exportable local report.

The interface starts with plain language and progressively discloses reviewer detail.
Every chart has a table/text equivalent, keyboard access, sufficient contrast, reduced
motion support, and no meaning conveyed by color alone.

Every result states that it excludes liquidity, market impact, taxes, fees, financing,
intraday moves, position changes, and investment advice.

## Runtime architecture and module boundaries

```text
Browser on 127.0.0.1
  portfolio intent + navigation only
              |
       same-origin /api/v1
              |
        workflow orchestrator ---------------- progress events
          /           \
 online acquisition   sealed-result readers
          |                    |
 provider adapter       presentation view models
          |
 raw response -> validate -> canonicalize -> seal MarketSnapshot
                                          |
                         network-disabled calculation boundary
                                          |
       domain/data -> models/simulation -> valuation -> risk -> backtesting
                                          |
                       validate -> checksum -> seal artifacts
                                          |
                              dashboard and report read only
```

The recommended surface stack is a bundled React/TypeScript single-page client and a
FastAPI/Python loopback service. The ADR-0003 technical qualification now records exact
direct dependencies in `pyproject.toml` and `package.json`, `uv` 0.12.1 with one
universal `uv.lock` for standard GIL-enabled CPython 3.11–3.14 on macOS arm64/Linux
x86_64, and Node 24.18.1 with npm 11.16.0 and `package-lock.json`. The browser baseline
is Playwright 1.62.1 with Chromium 151 revision 1234, Firefox 153 revision 1538, and
WebKit 26.5 revision 2336. Formal qualification passes: technical checks and the
mandatory independent audit pass, and the dedicated commit records the package.
Browser assets are bundled; there is no
CDN. The backend binds to `127.0.0.1`, uses a random
per-launch anti-CSRF/session token, restricts Host/Origin, and does not expose a LAN or
hosted service.

New module boundaries are:

- `acquisition`: online provider adapters, throttling, retries, raw-response lineage,
  licensing attribution, correction/freshness metadata, and provider failure mapping;
- `application`: workflow orchestration across acquisition, deterministic calculations,
  backtests, reports, and cancellation without financial math;
- `api`: versioned local HTTP request/response translation, validation, progress, and
  typed errors without financial computation;
- `presentation`: sealed-result read models and retail explanations; and
- `web`: browser state, forms, accessibility, navigation, and visualization only.

The existing `domain`, `data`, `valuation`, `models`, `simulation`, `risk`,
`backtesting`, `persistence`, and `reporting` ownership remains. `cli` becomes another
application adapter. Neither `web`, `api`, `presentation`, nor `application` may fit a
model, generate a scenario, value a position, calculate a metric, or alter a sealed
result.

## Online EOD acquisition contract

### Provider choice

`TIINGO_EOD_V1` is the accepted sole price/action adapter because its official EOD product
provides raw and adjusted prices plus dividend and split fields, publishes an explicit
equity update/correction window, offers long history, and explicitly documents a
developer mode in which every application user supplies their own API token. The
choice is provider-neutral at the domain boundary; adding or replacing an adapter
requires a decision update, contract tests, licensing review, and a new provider-policy
version.

The adapter may not make Tiingo's currently beta search endpoint a production
dependency. M2-001 qualification reached the D090 amendment condition because the
stable catalog exposes only broad `Stock`, `ETF`, and `Mutual Fund` classes. Under
D111/ADR-0008, `OPENFIGI_TIINGO_COMMON_STOCK_RESOLUTION_V1` therefore requires exact
anonymous OpenFIGI v3 common-stock mapping plus Tiingo stable catalog/EOD metadata
agreement. Both source versions, retrieval instants, exact response digests, symbols,
identifiers, and effective interval enter immutable resolution lineage. Neither source
receives amount, weights, analytics, or results. Failure or disagreement in either
required source blocks resolution; this is not price-provider mixing or fallback.

Tiingo's internal-use terms mean Release 1 is a local personal-use product. Each user
must configure their own token once, Tiingo must be attributed, and raw provider data
must not be redistributed. A future hosted or multi-user product requires a separate
license, security architecture, privacy review, and ADR.

Before any public distribution, the project owner must complete Tiingo's documented
developer-program notification/registration step and retain the resulting terms review
as release evidence. Provider pricing, limits, fields, and terms are externally mutable;
they are rechecked at dependency qualification and every release rather than frozen as
timeless facts in code.

Official design evidence, last checked 2026-08-03:

- [Tiingo EOD product](https://www.tiingo.com/products/end-of-day-stock-price-data)
- [Tiingo EOD fields and adjustment methodology](https://www.tiingo.com/documentation/end-of-day)
- [CRSP Market Indexes methodology](https://www.crsp.org/wp-content/uploads/guides/CRSP_Market_Indexes_Methodology_Guide-December_2025.pdf)
- [Tiingo developer program](https://www.tiingo.com/documentation/appendix/developers)
- [Tiingo connection guidance](https://www.tiingo.com/documentation/general/connecting)
- [Tiingo pricing and internal-use notice](https://www.tiingo.com/about/pricing)
- [Tiingo search/symbology fields](https://www.tiingo.com/documentation/utilities/search)
- [Tiingo terms of use](https://api.tiingo.com/tos/)
- [OpenFIGI v3 API documentation](https://www.openfigi.com/api/documentation)
- [OpenFIGI terms of service](https://www.openfigi.com/docs/terms-of-service)

### Acquisition identity and sealing

An online fetch is a `MARKET_DATA_ACQUISITION` workflow, not a deterministic financial
calculation: identical requests can legitimately return different corrected bytes. A
canonical request payload has an `acquisition_request_id`; each network effort has a
unique `acquisition_attempt_id`; validated business content determines the
`MarketSnapshot`/`PortfolioSnapshot` content hashes; and only a downstream sealed
financial run has a `calculation_id` and financial `attempt_id`. The top-level browser
`workflow_id` is distinct from all four identities. Acquisition records:

- provider/policy/endpoint schema versions and attribution;
- requested canonical symbols, time range, and calendar/session boundary in the
  canonical provider-work payload, but never portfolio amount, weights, analytics, or
  results; transport authentication is operational secret material outside identity;
- retrieval instant, HTTP status family, provider request identifier if safe, response
  byte count, rate-limit metadata, and retry schedule;
- cryptographic digests of raw response bytes and canonicalized tables;
- resolution records, price/action rows, availability convention, corrections, and
  validation findings; and
- the resulting sealed `MarketSnapshot` and `PortfolioSnapshot` identifiers.

The downstream `DAILY_RISK` or backtest calculation is deterministic over those sealed
snapshot identifiers and performs no network I/O. Provider tokens, request
authorization headers, URL query secrets, environment values, absolute home paths,
and raw licensed payloads never enter public artifacts, hashes, logs, browser storage,
or error messages.

### Freshness and correction window

Ordinary analysis uses the most recent `US_EQUITIES` session whose provider-specific
finalization cutoff has passed. For `TIINGO_EOD_V1`, the accepted conservative cutoff
is 20:15 America/New_York on the session date because the provider states that equity
data normally updates around 17:30 Eastern and exchange corrections can continue until
20:00. Before that cutoff, the previous finalized session is selected. The dashboard
shows the selected session, retrieval time, provider cutoff policy, and whether the
data came from network or cache.

`market_data_cutoff` is the official close of the selected session. `forecast_issued_at`
is the later aware instant when validated acquisition and the forecast become sealed.
They are never conflated. A forward one-session forecast is strict only if it is sealed
after its inputs are available and before the next target session opens; a ten-session
forecast uses the same origin and targets the tenth following eligible session. A late
forecast is research-only. Historical provider downloads never receive invented
historical `available_at` values from their trading dates or today's retrieval time.

There is no silent fallback or provider mixing. Authentication failure, rate limit,
timeout, TLS failure, malformed data, unavailable finalized session, missing history,
ambiguous symbol, unsupported instrument, inconsistent adjustment, or missing action
fails with a typed remediation message. A retry follows only the bounded versioned
policy and preserves every attempt.

A complete valid cached snapshot may be used only after an explicit user choice when
fresh acquisition fails. That creates a distinct calculation identity and a prominent
`STALE_CACHED_DATA` warning with the exact age. `STALE_CACHE_MAX_AGE_V1` permits consent
only when the snapshot is no more than three completed `US_EQUITIES` sessions behind
the latest provider-finalized session and no more than seven calendar days old. Older,
invalid, partial, or unsealed cache entries are not consumable. The pending workflow
names the exact snapshot, session, age, and missing freshness before consent.
D114 defines those bounds at exact Eastern instants: completed-session age counts
sessions strictly after the cached session through the latest provider-finalized
session; calendar age uses the Eastern evaluation date; and exclusive expiry is the
earlier fourth-subsequent-session 20:15 cutoff or eighth-day midnight. The offer binds
an exact failed fresh attempt and digest-verified complete/valid/sealed same-policy,
same-scope, single-price/action-provider cache; the deadline is rechecked at consent.

### Historical evidence classes

The accepted top-level `historical_mode` remains closed to `RECONSTRUCTED_RESEARCH` or
`STRICT_POINT_IN_TIME`. DR-09 adds a required `history_origin` qualifier and display
label:

- `PROVIDER_CURRENT_RECONSTRUCTION` is `RECONSTRUCTED_RESEARCH` and displays
  `RECONSTRUCTED_PROVIDER_HISTORY`. It is the provider's current historical view,
  possibly corrected after the forecast date, and is the immediate dashboard mode.
- `ENGINE_ARCHIVED_VINTAGE` may use `STRICT_POINT_IN_TIME` only when the engine captured
  and sealed the exact data before the forecast-issue boundary. It displays
  `ARCHIVED_POINT_IN_TIME` and accumulates prospectively; sealing today's download does
  not recreate yesterday's vintage.
- `EXTERNAL_ARCHIVED_VINTAGE` retains the accepted strict mode for externally supplied
  preserved vintages in secondary CLI/reviewer workflows.

Later corrections create new acquisition and snapshot identities. They never rewrite a
sealed calculation or retroactively relabel reconstructed history as point-in-time.

## Deterministic Filtered Historical Simulation

### Shared conditional-volatility fit

For each ordered risk factor, fit the accepted deterministic zero-mean
GJR-GARCH(1,1) Gaussian-QMLE model. The sole approved warning fallback remains the
accepted deterministic symmetric GARCH(1,1) fit when its explicit policy is enabled.
No stale fit, alternate family, or silent parameter repair is allowed.

For each complete aligned session `t` and factor `i`, standardize the fitted innovation
by its conditional scale, then center each residual column and divide by its sample
standard deviation. The resulting normalized residual matrix `Z[t,i]` must pass the
accepted mean/variance/dependence reconciliation checks.

### One-session method

`DETERMINISTIC_FILTERED_HISTORICAL_1D` enumerates each complete normalized residual row
exactly once in source-session order. With the one-step conditional variance forecast
`h[T+1,i]`:

```text
r_star[t,i] = sqrt(h[T+1,i]) * Z[t,i]
scenario_weight[t] = 1 / n
```

It performs no random draw, bootstrap, replacement, scenario-count request,
replication, or random-stream allocation. The exact source session is scenario
lineage.

### Ten-session method

`DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D` requires the latest 1,250 aligned
residual rows to correspond to 1,250 consecutive eligible `US_EQUITIES` sessions and
enumerates every chronological, non-circular, overlapping block of ten rows exactly
once. The Release 1 contract therefore has `n = 1,250` and `m = n - 9 = 1,241`. A
missing session or excluded residual inside that window makes ten-session FHS
unavailable; rows are not bridged, replaced, or drawn from an older disjoint run.
Blocks never wrap and individual days or factors are never sampled independently.

For block start `b`, factor `i`, and step `k = 1..10`:

```text
v[1,i] = h[T+1,i]
r_star[k,i] = sqrt(v[k,i]) * Z[b+k-1,i]
v[k+1,i] = omega[i]
             + alpha[i] * r_star[k,i]^2
             + gamma[i] * I(r_star[k,i] < 0) * r_star[k,i]^2
             + beta[i] * v[k,i]
R_star_10D[b,i] = sum(k=1..10, r_star[k,i])
scenario_weight[b] = 1 / m
```

For the symmetric fallback, `gamma = 0`. The terminal return is applied once to the
frozen starting allocation. There is no daily portfolio rebalancing inside a scenario,
square-root-of-time scaling, circular block, drift, ordinary bootstrap, or Monte Carlo
noise.

Each block retains all ten source session/row identifiers and every intermediate
conditional-variance state. The ten-session metric reports its 1,241-block count,
effective 99% VaR tail mass, effective
97.5% ES tail mass, distinct tail clusters, and the earliest/latest source block. At
1,241 blocks, the 99% tail contains only 12.41 blocks of probability and the 97.5% ES
tail contains 31.025; this limitation is prominent rather than rounded away.

### Direct Historical Simulation control

`DIRECT_HISTORICAL_10D_CONTROL` is the mandatory simple challenger. It enumerates every
valid chronological, overlapping, non-circular block of ten consecutive eligible
`US_EQUITIES` sessions from the aligned observed log-return matrix, sums each factor's
ten returns, applies the terminal total-return relative to the same frozen starting
allocation, and equal-weights the resulting `m = n - 9` scenarios. Gaps invalidate
crossing blocks. It uses no volatility filter, recursion, resampling, RNG, drift,
square-root scaling, circular wrap, or within-horizon rebalancing. It uses the same
same latest 1,250-consecutive-session window and aligned session set as ten-session FHS so their
dispersion is interpretable rather than a window artifact.

The control receives the same ten-session 99% VaR and matching 97.5% VaR/ES outputs
and backtest schedule as FHS. The dashboard displays both methods and their dispersion;
it does not average them or silently promote either. This retail control has its own
profile/method identity and is not the withdrawn DR-08 `MANAGEMENT_HS_10D_99` proposal.
Both ten-session methods are evaluated against
`STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION`, never against D025 cash-
accumulating HPL. Provider-index distribution reinvestment is part of that return
definition; it is not user-directed trading or cross-holding rebalancing.

### Risk outputs and model capability

The existing one-session output grid remains:

- VaR at 95%, 97.5%, and 99%; and
- ES at 97.5% and 99%.

The Release 1 ten-session grid is deliberately narrower and limited to deterministic
FHS plus the direct-HS control:

- public 99% VaR;
- public 97.5% ES; and
- stored 97.5% VaR for the matching VaR/ES pair required by joint scoring.

Other model/horizon combinations return an explicit `NOT_APPLICABLE` capability state.
The dashboard does not manufacture them with square-root-of-time scaling. Both
ten-session methods are retail internal-management metrics with identities distinct
from the withdrawn DR-08 `MANAGEMENT_HS_10D_99` proposal; neither is a Canadian capital
measure.

FHS moves to model semantic major version 2. Its identities include horizon,
enumeration/block policy, conditional-variance recursion, residual order, and tail
policy. Under D117, Monte Carlo precision and replication evidence apply only to
normal-MC validation; analytical delta-t accepts none of those inputs and emits no
scenario/tail outputs.

## Professional backtesting framework

“Professional” means a pre-declared, point-in-time-aware, walk-forward evaluation with
complete ledgers, proper scoring rules, dependence-aware inference, immutable evidence,
and human promotion—not a single traffic-light test or a library brand.

### Common protocol

- one forecast per eligible origin with model fit using only information eligible at
  that origin;
- daily refit under the accepted exact fit-cache identity;
- immutable forecast, realization, evaluation, and evidence calculations;
- a complete schedule ledger including success, pending, failed, excluded, and reason;
- no pooling across horizons, portfolio modes, evidence modes, model versions, or
  provider vintages; and
- frozen starting allocation over the evaluated horizon, with one-session D025 HPL
  and the distinct ten-session total-return research realization never relabeled or
  pooled.

The dashboard backtest is `STATIC_TARGET_WEIGHT_RESEARCH`, uses
`historical_mode = RECONSTRUCTED_RESEARCH`, and normally displays
`RECONSTRUCTED_PROVIDER_HISTORY`. It cannot supply promotion or production-validation
evidence at any sample size. A prospectively captured `ENGINE_ARCHIVED_VINTAGE`
strengthens the data-vintage claim but does not turn a hypothetical target-weight
portfolio into historical-portfolio evidence. Promotion eligibility still requires
the accepted `HISTORICAL_SNAPSHOT_SCHEDULE`, action-aware HPL, `STRICT_POINT_IN_TIME`
data, locked/spent holdout, all-model gates, and independent audit.

### One-session diagnostics

Retain the accepted framework: observed and expected exceptions; exact
Clopper–Pearson interval; strict/inclusive boundary sensitivity; finite-sample
unconditional-coverage, independence, and conditional-coverage references; exception
severity; quantile score; joint FZ0 score; Z1/Z2 ES diagnostics; rolling 60/250-session
views; regimes; paired score differences with deterministic stationary-bootstrap
intervals; and locked/spent holdout governance.

### Ten-session diagnostics

Daily-origin ten-session outcomes overlap and are serially dependent. The pooled
overlapping ledger therefore prohibits ordinary iid Kupiec/Christoffersen p-values and
regulatory traffic-light labels.

Required evidence is:

- full overlapping-origin exception count/rate, severity, loss/VaR,
  predictive-boundary randomization evidence, quantile score, FZ0, and Z1/Z2 series;
- dependence-aware `OVERLAP_AWARE_SEGMENTED_STATIONARY_BOOTSTRAP_10D_V1` intervals on
  the exception rate, calibration diagnostics, and complete same-origin score vectors;
- ten non-overlapping staggered cohorts defined by
  `expected_schedule_index mod 10`, with exact
  counts/intervals and explicitly sensitivity-only iid-reference diagnostics inside
  each cohort;
- paired candidate-score differences with family and multiplicity policy fixed before
  evaluation; and
- no binary ES pass/fail claim and no automated primary-model selection.

`expected_schedule_index` is the immutable zero-based position in the full eligible
US-equity forecast-origin schedule. Failed, missing, cancelled, pending, and excluded
slots retain their index; complete rows are never compressed or renumbered after a
gap. `origin_index` is an alias for that exact field and no other index is permitted for
cohort construction.

The bootstrap partitions observations into contiguous eligible-origin segments and
resamples every complete same-origin model/diagnostic vector together. It independently
resamples each segment to its original length; a block may wrap only inside its segment
and never crosses a missing or ineligible origin. Segments shorter than ten remain in
descriptive output but are excluded from inference with an explicit count.
`complete_origin_count` counts every complete forecast/realization vector;
`inferential_origin_count` is the sum of complete observations in contiguous segments
whose length is at least ten. Both are reported. Evidence tiers and permission to run
pooled dependence-aware inference use only `n = inferential_origin_count`, never the
larger complete count. Default expected block length is
`max(10, ceil(n^(1/3)))`, capped at each segment's length. Sensitivity uses
`max(10, ceil(default/2))` and `min(n, 2 * default)`, with the same segment cap. The
accepted deterministic replication stream, extension/stopping, Monte Carlo-error, and
same-vector pairing rules otherwise remain. Pooled iid exact intervals and pooled
Kupiec/Christoffersen references are unavailable.

Evidence tiers are fixed before seeing results:

| Inferential ten-session origins (`inferential_origin_count`) | Dashboard interpretation |
|---:|---|
| fewer than 250 | `NOT_ENOUGH_EVIDENCE`; descriptive charts only |
| 250–999 | `LIMITED_EVIDENCE`; diagnostics are unstable |
| 1,000–2,499 | `DIAGNOSTIC_EVIDENCE`; dependence-aware inference allowed, no promotion |
| 2,500–4,999 | `DEEP_DIAGNOSTIC_EVIDENCE` with all ten cohorts; still not promotion evidence |
| 5,000 or more | `TARGET_DIAGNOSTIC_DEPTH`; tail scarcity and overlap warnings still apply |

Deep 99% diagnostic evidence at 2,500 inferential ten-session origins requires
roughly 3,760 eligible sessions once the 1,250-session initial fit and final realization
horizon are included. Provider/security-history feasibility is therefore checked before
the dashboard advertises an evidence tier; newer holdings may never reach it in the
available history. All ten schedule-preserving cohort outputs and their counts must be
present for `DEEP_DIAGNOSTIC_EVIDENCE`; an empty cohort caps the display at
`DIAGNOSTIC_EVIDENCE` even when pooled `n` is larger.

P-values are diagnostics, never automatic truth. User-facing calibration language is
limited to `NOT_ENOUGH_EVIDENCE`, `NO_EVIDENCE_OF_MISCALIBRATION`, `WATCH`, and
`CONCERN`. “Passed,” “safe,” “accurate,” and “proven” are prohibited.

## Local API and workflow contract

The exact machine-readable schemas will be generated only after pre-M1 dependency
qualification passes and a bounded accepted implementation item authorizes them.
The accepted documented public resource shape is:

| Method and path | Purpose | Financial computation? |
|---|---|---|
| `POST /api/v1/portfolio-intents:validate` | validate syntax and return canonical display errors | no |
| `GET /api/v1/provider-connections/tiingo` | return connected/not-connected status without secret material | no |
| `PUT /api/v1/provider-connections/tiingo/credential` | accept a token ephemerally and save to the OS credential store only with explicit consent | no |
| `DELETE /api/v1/provider-connections/tiingo/credential` | explicitly remove the local stored token | no |
| `POST /api/v1/portfolio-intents:resolve` | validate the three inputs, resolve every ticker, and return one immutable resolved intent plus visible metadata/history | acquisition metadata only |
| `POST /api/v1/analysis-workflows` | reference one resolved intent and start market acquisition/calculation | orchestration only |
| `GET /api/v1/analysis-workflows/{workflow_id}` | typed state and progress | no |
| `GET /api/v1/analysis-workflows/{workflow_id}/events` | same-origin server-sent progress events | no |
| `POST /api/v1/analysis-workflows/{workflow_id}:use-stale-cache` | explicitly consent to one exact eligible stale snapshot shown by the pending workflow | no |
| `POST /api/v1/analysis-workflows/{workflow_id}:cancel` | request cancellation without altering a sealed child | no |
| `GET /api/v1/attempts/{attempt_id}/dashboard` | read one explicitly selected compatible sealed attempt as a dashboard view | no recalculation |
| `POST /api/v1/report-renders` | start a report render from one sealed source | render only |
| `GET /api/v1/attempts/{attempt_id}` | immutable attempt status/findings | no |

The workflow states are
`VALIDATING`, `RESOLVING`, `ACQUIRING`, `AWAITING_STALE_CACHE_CONSENT`,
`SEALING_INPUTS`, `CALCULATING_1D`,
`CALCULATING_10D`, `BACKTESTING`, `SEALING_RESULTS`, and `RENDERING`, with terminal
`COMPLETED`, `COMPLETED_WITH_WARNINGS`, `PARTIAL`, `FAILED`, or `CANCELLED` outcomes.
Progress percentages are optional operational estimates and never become financial
identity. A result endpoint serves only compatible sealed results. Cancellation stops
unstarted work but never deletes or mutates a sealed child calculation.

The workflow returns the exact sealed result `attempt_id`; the API never silently
chooses among multiple attempts sharing a `calculation_id`. An ordinary resolve or
analysis request contains no provider credential. The dedicated credential request is
same-origin loopback only, never logged or echoed, clears the browser input after the
response, and persists only with explicit OS-credential-store consent; a session-only
backend credential is the fallback when secure persistence is unavailable. A narrowly
named environment variable is permitted only for development. The token is never
persisted by the browser. No
portfolio or result is stored in `localStorage`, `sessionStorage`, IndexedDB, a service
worker cache, analytics, telemetry, or a remote service.

D113 fixes the M2-002 backend policy as `TIINGO_CREDENTIAL_CUSTODY_V1`: keyring service
`equity-risk-engine.tiingo`, account `local-user`, consented persistence only through
explicitly qualified native macOS/Windows/Linux secret-store backends, visible
session-only fallback, and development source
`EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN` disabled unless enabled at process construction.
The closed secret-free status distinguishes not configured, OS-store, session-only,
and development-environment custody; token presence never claims provider verification.
M2-007/M2-008 still own same-origin request enforcement and browser clearing/storage
evidence.

## Failure and partial-result behavior

Core resolution, acquisition, data, domain, valuation, identity, lineage, and sealing
failures fail the workflow. They do not produce a risk number. Under the accepted
research-only `ALLOW_PARTIAL_MODELS` policy, an individual model failure may produce a
sealed `PARTIAL` result, but the overview shows a persistent partial banner, unavailable
comparisons are explicit, and the result is ineligible for release/promotion evidence.

If ten-session history or either required ten-session method is unavailable but
one-session contracts pass, one-session detail may be preserved only in a sealed
`PARTIAL` result with the ten-session capability/reason explicit; the dashboard may not
show a successful headline or completion badge. The inverse is not allowed. A missing
required ticker, incomplete page, or incomplete ordinary one-session history fails the
acquisition rather than dropping the holding. A fallback is visible next to the
affected metric and in every result/export; it is never reduced to a log message.

## Security, privacy, and licensing boundary

- single user, one local process, loopback only, no accounts or multi-user authorization;
- same-origin browser client, CORS disabled, strict Host/Origin checks, per-launch anti-CSRF token,
  restrictive CSP, no inline untrusted HTML, and escaped provider/security metadata;
- outbound network allowlisted to the selected provider's TLS endpoints and permitted
  only to `acquisition`;
- redirect-to-new-host rejected; certificate verification mandatory; bounded response,
  row, symbol, retry, time, and bandwidth limits;
- credentials in OS keychain or development environment only, redacted at source;
- portfolios, raw data, and artifacts private by default and never committed;
- no telemetry, advertising, remote error collection, hosted surface, or CDN; and
- explicit provider attribution and user responsibility for provider terms.

The offline Design & Engineering Reference is a project document and contains no
licensed market data. Generated personal reports remain local and must not be treated
as authorization to redistribute provider data.

## Performance and resource budgets

Provider latency and quota waiting are observed separately from deterministic local
performance. `RETAIL_PERFORMANCE_BUDGET_V1` uses the accepted reference hardware and
retains the existing 100-position/1,250-row/all-model calculation gate:

- replay/canonicalize/validate/seal a synthetic 100-position EOD acquisition response
  within 30 seconds and 2 GiB aggregate RSS; no live-network timing can satisfy this
  deterministic gate;
- preflight provider request count/quota before network work, show an ETA, and fail
  `PROVIDER_QUOTA_INSUFFICIENT` before partial acquisition when the current allowance
  cannot complete within the 15-minute workflow ceiling;
- complete the network-disabled all-model financial calculation within the accepted
  300 seconds and 4 GiB aggregate RSS, while recording an aspirational 60-second
  dashboard target separately from the hard gate;
- build/read the sealed dashboard projection within 2 seconds and 512 MiB, render its
  initial overview within 2 seconds after receipt, and respond to ordinary local UI
  interactions within 100 milliseconds on the reference browser;
- retain the separate 60-second/1-GiB self-contained report-render gate; and
- bound browser/server progress buffers, chart points, response bodies, provider
  retries, concurrent requests, and cancellation latency in the qualified runtime.

Live provider probes record DNS/TLS/first-byte/download/rate-limit timing and success
but are operational observations, not reproducible release pass/fail evidence. A plan
whose current rate limit cannot serve a cold large portfolio remains an explicit
provider limitation; the engine never drops holdings to appear faster.

## Verification and release evidence

No implementation is acceptable without all of the following:

### Portfolio and UI

- boundary/property tests for decimal amount and exact 100% weights, duplicates,
  ticker normalization, 1/100-position limits, and unsupported instruments;
- keyboard-only, screen-reader, contrast, zoom/reflow, reduced-motion, focus, error
  summary, chart table-equivalent, and responsive-layout evidence;
- browser tests proving every displayed financial value comes from an identified
  sealed result cell and no browser code recalculates it;
- end-to-end success, validation failure, provider failure, stale-cache consent,
  partial model, cancellation, retry, report, refresh, and reload flows.

### Online data

- provider adapter contract fixtures recorded from deliberately redistributable or
  synthetic responses; no licensed raw fixture committed without permission;
- symbol ambiguity, delisting, share class, split, dividend, correction, stale session,
  rate limit, retry-after, timeout, malformed JSON, oversized response, auth failure,
  redirect, TLS, and cache corruption tests;
- proof that credentials are absent from URLs, browser storage, logs, exceptions,
  hashes, manifests, reports, snapshots, and committed files;
- deterministic canonicalization and snapshot identity independent of response-row
  order; and
- proof that `market_data_cutoff`, `forecast_issued_at`, next-open deadline, and
  reconstructed-versus-archived origin cannot be conflated or fabricated; and
- network-denied calculation/report tests after acquisition sealing.

### Deterministic FHS and horizons

- hand-calculated GJR/GARCH recursion, residual normalization, exact one-row enumeration,
  ten-step variance recursion, horizon-one reduction, non-circular block construction,
  consecutive-session/gap rules, leverage-indicator updates, equal weights,
  intermediate-state/source lineage, compounding, overflow, and terminal return tests;
- direct ten-session HS block/count/weight/gap/terminal-value controls against the FHS
  result, including cross-asset complete-row integrity;
- no-RNG/no-replication contract tests for FHS and analytical delta-t, including
  Student-t rejection of scenario-count/precision inputs, plus unchanged RNG evidence
  for normal-MC;
- worker-count/order/retry determinism and byte/logical artifact reproducibility;
- exact weighted finite VaR/ES boundary tests, including the 1,241-block 13th-worst
  99% VaR and 31-full-plus-2.5%-of-the-32nd 97.5% ES tail arithmetic;
- proof that positive-price long-only scenario loss cannot exceed input notional and
  that static target weights reconstitute at each origin but never inside a horizon;
- a hand-worked multi-session fixture with a cash dividend before the terminal session
  and a later price move, proving that one-session D025 cash HPL and ten-session
  provider-reinvested total-return realization have distinct identities, values, and
  ledgers and are never forced to reconcile;
- explicit prohibition tests for square-root-of-time, random row resampling, circular
  blocks, independent factor/day sampling, and within-horizon rebalancing.

### Backtesting

- future-data exclusion and revised-vintage contamination tests;
- synthetic calibrated/miscalibrated/heavy-tail/clustered processes with known
  properties and declared statistical tolerances;
- one-session regression against accepted tests/scores;
- ten-session overlapping-ledger, realization delay, schedule-preserving staggered-
  cohort, block-bootstrap, score-pairing, missing-origin, complete-versus-inferential
  denominator, and evidence-tier tests;
- proof that pooled iid p-values and pass/safe language cannot be emitted for
  overlapping ten-session evidence.

### Operational and release

- local API schema/compatibility/error/CORS/CSRF/Host/CSP tests;
- DNS-rebinding, XSS, browser-storage, provider-origin/redirect, SSRF, and secret-leak
  tests;
- bounded 100-position end-to-end benchmark including acquisition separately from
  network-isolated risk calculation;
- clean source/lock/config/fixture/artifact/report/audit evidence, dependency/security
  scan, license review, and independent audit of public interfaces/core cross-module
  behavior; and
- synchronized Markdown, ADRs, configuration examples, diagrams, roadmap, acceptance
  criteria, risk register, and offline HTML.

## Accepted decisions

| ID | Accepted decision | Status |
|---|---|---|
| D087 | Make a polished local browser dashboard the Release 1 primary surface for self-directed retail investors; retain CLI only as a secondary adapter and keep the product educational, non-advisory, and non-regulatory | Accepted |
| D088 | Use `RETAIL_WEIGHT_PORTFOLIO_V1`: the only ordinary analysis inputs are positive USD amount, 1–100 distinct supported tickers, and positive long-only decimal weights summing exactly to 100%; there is no price/history upload, manual price, silent normalization, or cash residual | Accepted |
| D089 | Resolve ticker intent into a sealed provider-resolution and portfolio snapshot; ticker is not a key, ambiguity fails, and amount/weights do not claim actual positions or performance | Accepted |
| D090 | Add a separate nondeterministic online `MARKET_DATA_ACQUISITION` request/attempt boundary and use `TIINGO_EOD_V1` as the first provider adapter with one-time per-user token setup, attribution, sealed canonical/raw-digest lineage, and no silent provider mix/fallback | Accepted |
| D091 | Select only a provider-finalized US session, show as-of/freshness, allow explicit stale-cache consent after fresh failure only until the earlier of three completed sessions or seven calendar days, and fail acquisition anomalies with typed remediation | Accepted |
| D092 | Retain closed `RECONSTRUCTED_RESEARCH`/`STRICT_POINT_IN_TIME` modes, add provider/archive `history_origin`, display `RECONSTRUCTED_PROVIDER_HISTORY`/`ARCHIVED_POINT_IN_TIME`, and never promote current vendor history into point-in-time evidence | Accepted |
| D093 | Keep calculations/reports network-isolated; exclude credentials from ordinary local analysis/acquisition API payloads, canonical identities, browser persistence, artifacts, hashes, logs, and configuration examples; allow only the dedicated ephemeral same-origin credential-setup request and in-memory outbound provider authentication | Accepted |
| D094 | Use a bundled React/TypeScript client and FastAPI/Python loopback service behind versioned same-origin APIs; UI/application layers orchestrate and visualize but perform no financial math | Accepted |
| D095 | Replace random FHS row resampling with `DETERMINISTIC_FILTERED_HISTORICAL_1D`, enumerating every complete normalized residual row once with equal weight and no RNG/replication/scenario-count input | Accepted |
| D096 | Add `DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D`: require the latest 1,250 aligned rows to be consecutive eligible US-equity sessions, enumerate the resulting exact 1,241 overlapping non-circular ten-row residual blocks, recursively update GJR/GARCH variance, and prohibit square-root-of-time scaling | Accepted |
| D097 | Preserve the one-session risk grid and add ten-session 99% VaR plus matching 97.5% VaR/ES for deterministic FHS and a direct-HS control; make all other unsupported horizon/model pairs explicit `NOT_APPLICABLE` | Accepted |
| D098 | Version FHS as semantic major 2, make its scenario precision exact-enumeration evidence, and reserve Monte Carlo replication/precision for Student-t and normal-MC | Accepted historical wording; Student-t clause superseded by D117 |
| D099 | Label dashboard history `STATIC_TARGET_WEIGHT_RESEARCH`: reset current amount/weights at each origin; use exact-rational raw-close/action `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D` for the accepted primary one-session D025 target; use separate provider-reinvested `STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION` for ten-session diagnostics; never reconcile, pool, or relabel the two wealth processes or claim actual holdings/performance or promotion evidence | Accepted |
| D100 | Preserve the accepted immutable one-session walk-forward tests, proper scores, regimes, holdout, and owner-only promotion framework | Accepted |
| D101 | Evaluate deterministic-FHS and direct-HS ten-session outcomes in a separate overlap-aware ledger with segmented dependence-aware bootstrap, ten staggered cohorts keyed by immutable uncompressed `expected_schedule_index`, separately reported complete/inferential origin counts, predeclared evidence tiers keyed only to `inferential_origin_count` after short-segment exclusion, no pooled iid tests, no ES pass/fail, and no automated promotion | Accepted |
| D102 | Use the six-section retail information architecture and include volatility, drawdown, fixed-benchmark beta/correlation, concentration/effective holdings, diversification, supported contributions, tails, model dispersion, data quality, and backtests; sector concentration is unavailable under Tiingo EOD V1 until a governed taxonomy source is accepted | Accepted |
| D103 | Require progressive disclosure, accessible charts/tables, sealed-cell reconciliation, plain-language limitations, evidence/status labels, and no safe/pass/proven or recommendation language | Accepted |
| D104 | Add `acquisition`, `application`, `api`, `presentation`, and `web` boundaries while preserving valuation/model/risk separation and immutable artifact publication | Accepted |
| D105 | Adopt the versioned connection/credential, intent validation/resolution, workflow event/stale-consent/cancel, exact-attempt dashboard, report-render, state, and typed-error API contract in this review; serve financial results only from compatible sealed artifacts and never mutate sealed children on cancellation/retry | Accepted |
| D106 | If DR-09 is accepted, withdraw proposed D076 and D080–D083 as superseded, and retain only D077–D079/D084–D086 as a narrowed, separate post-Release-1 Canadian regulatory research proposal with no retail implementation effect | Accepted |
| D107 | Reopen Phase 0, replace the prior candidate-baseline sequence with DR-09 synchronization/audit/approval, and resequence the roadmap and Milestone 1 around the new contract spine before market-model implementation | Accepted |
| D113 | Fix `TIINGO_CREDENTIAL_CUSTODY_V1` native OS-store allowlisting, session-only fallback, opt-in named development source, secret-free custody states, and no provider-verification claim from token presence | Accepted under D110 for active M2 implementation |
| D114 | Fix exact Eastern `STALE_CACHE_MAX_AGE_V1` session/day age and exclusive expiry semantics; require failed-current-fresh-attempt plus digest/seal/scope/policy/single-provider validation; recheck expiry at consent | Accepted under D110 for active M2 implementation |
| D117 | Replace Release 1 Student-t Monte Carlo entirely with semantic-major-v2 `ANALYTICAL_DELTA_T`/`ANALYTICAL_RISK`; preserve the covariance-matched zero-location multivariate-t fit, common fitted `nu`, no fallback, family/slug, and independent promotion status; require closed-form VaR/ES and signed analytical Euler contributions; prohibit stochastic/scenario/tail/precision contracts; preserve v1 artifacts as non-poolable historical values | Accepted under D112; ADR-0009 |

## Consequences and trade-offs

### Benefits

- the ordinary workflow matches the intended retail user and requires no manual market
  data preparation;
- financial math remains testable and independent of the browser and provider;
- deterministic FHS removes simulation noise and exposes exact historical episode
  lineage;
- ten-session risk is measured directly through a specified path process rather than
  scaled from one day;
- rigorous backtesting remains honest about overlap, reconstructed history, and sparse
  tails; and
- provider failures, credentials, and licensing are contained at a governed boundary.

### Costs and limitations

- a one-time Tiingo account/token setup is necessary even though each portfolio run has
  only three business inputs;
- current provider history cannot reconstruct what the provider knew on every past
  date, so immediate backtests remain research evidence;
- deterministic FHS is limited to observed residual episodes and has coarse extreme
  tails; it is deterministic, not omniscient;
- ten-session FHS is the only multi-horizon Release 1 family; cross-model ten-session
  comparison is deferred rather than synthesized by an unapproved scaling rule;
- today's weights do not reconstruct actual historical holdings; and
- the dashboard/API/provider work expands Release 1 and delays market-model coding,
  but resolving it first prevents model code from binding to the wrong input and
  presentation contracts.

## Build sequence after design finalization

1. **Complete 2026-08-08 — accepted-design baseline:** synchronize the accepted DR-09
   package and D106 disposition, validate/render the offline reference, obtain independent audit,
   verify the completed worktree-artifact disposition, create and confirm the exact
   design-baseline commit `b4aed678ebe3ca518fb6676eb991702894fe9047`, then close the
   gate in this separate closure record.
2. **Complete — formally qualified clean engineering baseline:** exact manifests and
   locks exist; wheel, advisory, license, signature, install-script, native macOS, and
   local three-browser checks pass. The mandatory independent audit returned PASS with
   no findings, and the dedicated qualification commit records the package. Native
   Linux hosted CI awaits its first run for later Linux evidence claims only.
3. **Complete — Milestone 1 contract spine:** all ten bounded items, full suite,
   independent milestone audit, and checkpoint
   `21af7d994e0389d474bd21df0adaeb8d6b586901` pass.
4. **Active — Milestone 2 acquisition and valuation vertical slice:** all eight
   provider, credential, freshness/cache, canonical-data, adjusted-return,
   retail-valuation, D115 strict loopback workflow/API, and D116 accessible bundled
   browser-input boundaries, one full suite, independent audit, and checkpoint
   `744a07da5a9cd517a829c8a125eaf734d70e842d` pass. No market model yet; the M3
   D112 foundation is READY under owner-accepted D118/ADR-0010 after its checkpoint.
5. **Milestone 3 — risk primitives and baseline models:** weighted VaR/ES, contributions,
   delta-normal, normal-MC convergence, and Historical Simulation through shared
   valuation and sealed outputs.
6. **Milestone 4 — advanced models and multi-horizon risk:** deterministic GJR/GARCH,
   1D/10D FHS, analytical delta-t, exact-enumeration evidence, normal-MC-only precision,
   capability-appropriate tail/Euler contribution outputs, and performance evidence.
7. **Milestone 5 — complete retail dashboard:** overview, risk comparison, drivers,
   tail episodes, data/methodology/lineage, responsive accessibility, and local report
   export, all reading sealed results.
8. **Milestone 6 — professional backtesting:** one- and ten-session immutable ledgers,
   scores/tests/bootstrap/cohorts/evidence tiers, visual diagnostics, locked holdout,
   and reviewer evidence.
9. **Milestone 7 — hardening and Release 1:** compatibility/migrations, end-to-end
   security/privacy/license/accessibility/performance validation, clean evidence bundle,
   independent audit, automatic D110 release-milestone acceptance, rollback, and
   release readiness; tag/publication remains separately authorized.

The contract spine and acquisition/valuation slice must precede market models because
models are only meaningful after the engine knows exactly which security, session,
price vintage, portfolio semantics, horizon, and sealed interface they are modeling.
Writing models first would force later rewrites and could hide look-ahead, ticker,
weight, corporate-action, and sign errors behind statistically plausible output.
