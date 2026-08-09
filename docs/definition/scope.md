# Release 1 Scope

## Supported positions

- long and short US-listed common equities;
- long and short US-listed ETFs;
- portfolio-level settled USD cash.

Index exposure must be represented by a supported ETF. A direct index level may be
used as a benchmark or future model factor, but it is not a Release 1 portfolio
position.

## Supported portfolio behavior

- finite non-zero signed quantities, with at most one position per `security_id`;
- daily immutable position snapshots;
- frozen positions over the one-day risk horizon;
- exact cash-equity revaluation from simulated prices.

## Supported risk models

1. Analytical delta-normal benchmark using signed dollar exposure and accepted
   Ledoit–Wolf covariance.
2. Plain historical simulation using aligned return vectors.
3. FHS using zero-mean GJR-GARCH(1,1), a symmetric GARCH(1,1) fallback only when
   explicitly enabled, and complete centered/unit-variance residual-row resampling.
4. Zero-location covariance-matched multivariate Student-t Monte Carlo with one fitted
   common degrees-of-freedom parameter and one common scale shock per scenario.

Normal Monte Carlo is a scenario-capable validation method within the delta-normal
family. It uses production simulation, valuation, risk, and lineage contracts to prove
convergence to the analytical result, but it is not a fifth Release 1 model family or
an independent promotion candidate.

An advanced factor challenger is planned after Release 1 foundations are accepted.

## Supported risk outputs

- VaR: 95%, 97.5%, and 99%;
- Expected Shortfall: 97.5% and 99%;
- scenario P&L from scenario-capable evaluations;
- position and grouped contributions where supported by the approved method;
- tail scenarios from scenario-capable evaluations;
- model dispersion;
- Monte Carlo uncertainty from Monte Carlo evaluations;
- backtesting and model diagnostics.

Every enabled model family produces a common typed risk summary. Capability-dependent
outputs use explicit availability states so that an output that is not applicable or
not requested cannot be mistaken for a failed or silently omitted result.

## Supported evidence and artifact behavior

- daily and backtest calculations explicitly select `STRICT_POINT_IN_TIME` or
  `RECONSTRUCTED_RESEARCH`;
- strict historical claims and promotion use `HISTORICAL_SNAPSHOT_SCHEDULE`;
  `STATIC_QUANTITY_RESEARCH` is always visibly research-only;
- deterministic calculations and operational attempts have separate identities;
- public JSON/Parquet artifacts are versioned, checksummed, sealed, and immutable;
- HTML reports are separate self-contained render calculations and never recalculate
  risk;
- model promotion is an owner decision after locked/spent holdout evidence and
  independent audit;
- Release 1 is a single-user local application; calculations and reports require no
  network access, while governed market-data acquisition is the sole online boundary.

## Deferred

- derivatives;
- multiple base currencies;
- international trading calendars;
- intraday observations;
- liquidity horizons beyond one day;
- dynamic trading within scenarios;
- regulatory capital;
- automated limit enforcement;
- live order or execution integration.

## DR-08 disposition and remaining proposed post-Release-1 candidate

[DR-08](../planning/design-review-08-canadian-regulatory-alignment.md) was narrowed by
accepted D106 on 2026-08-08. D076 and D080–D083, including the separate
`MANAGEMENT_HS_10D_99` proposal, are **Withdrawn/Superseded**. D077–D079 and D084–D086
remain **Proposed post-Release-1** and do not remove multiple reporting currencies/FX
or regulatory capital from this Release 1 deferred list.

The remaining proposal would later add:

- supported cash-equity/FX components of the mandatory OSFI standardized approach,
  explicitly labeled as a partial rules reference until the full prudential perimeter
  is covered;
- optional, separately gated OSFI IMA cash-equity methods research; and
- institution/SMSB applicability, legal-entity and prudential-perimeter,
  reporting-currency/FX, book/desk, issuer/fund, regulatory-version, longer-history,
  APL/HPL/RTPL, price-verification, and governance data required by the selected
  profile.

No Canadian compliance, regulatory-capital-use, or regulator-approval claim is
proposed for the repository itself.

## Accepted DR-09 Release 1 replacement scope

**Status: OWNER-ACCEPTED; exact baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` owner-confirmed and design-finalization
gate CLOSED on 2026-08-08; still non-executable.** D087–D107 supersede or refine the
conflicting portions of D001, D004, D008, D010, D011, D030–D031, D035, D039–D040,
D044, D050, D056, D058, D061–D064, D066–D071, D074, and D075 while preserving
unaffected accepted controls. Gate closure is recorded by
`4c5e47693f6482d781bb1bbb23886044d5606b65`. Exact dependency manifests and locks are
formally qualified: technical checks and the mandatory independent audit pass, and the
qualification commit `15c96cc4388564868fe15abee900616dc870b490` records the
package. M1-001 subsequently implemented the accepted internal domain primitives and
is complete. M1-002 internal typed vocabulary/status policy and deterministic tests
pass local gates after the first-audit fixes; focused re-audit returned PASS WITH
LIMITATIONS with no findings. M1-002 is complete. No executable public schema or
M1-003+ runtime/application work has started.

The accepted ordinary retail workflow design adds:

- a local browser dashboard as the primary surface and the CLI as a secondary adapter;
- `RETAIL_WEIGHT_PORTFOLIO_V1`: a positive USD amount plus 1–100 distinct supported
  US-listed common-equity or ETF tickers and positive long-only decimal weights
  summing exactly to 100%, without silent normalization, cash residual, aggregation,
  or ticker substitution; these are the only ordinary analysis inputs, with no
  price/history upload or manual-price field;
- exact-dollar notional scenario valuation with `V0 = portfolio_amount`, plus
  action-aware `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D` using frozen exact rational
  synthetic units for the accepted primary one-session D025 target, plus separate
  provider-reinvested `STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION`
  for diagnostic ten-session scoring; the two wealth processes cannot be reconciled,
  pooled, or relabeled, and neither creates tradable-share/fill/residual-cash fiction;
- provider-neutral ticker resolution and `TIINGO_EOD_V1` acquisition into one sealed,
  coherent market/portfolio snapshot, with explicit freshness, correction, cache,
  credential, attribution, and licensing controls, including stale consent only until
  the earlier of three completed sessions or seven calendar days;
- retained closed `RECONSTRUCTED_RESEARCH`/`STRICT_POINT_IN_TIME` modes plus required
  provider/archive `history_origin` and `RECONSTRUCTED_PROVIDER_HISTORY`/
  `ARCHIVED_POINT_IN_TIME` display labels;
- `DETERMINISTIC_FILTERED_HISTORICAL_1D`, enumerating each complete normalized
  residual row exactly once, and `DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D`,
  requiring the latest 1,250 aligned rows to be consecutive eligible sessions and
  enumerating the resulting exact 1,241 chronological overlapping non-circular
  ten-row blocks with recursive conditional variance;
- the accepted one-session VaR/ES grid plus ten-session 99% VaR and matching 97.5%
  VaR/ES for deterministic FHS and the mandatory direct-HS control; and
- `STATIC_TARGET_WEIGHT_RESEARCH` dashboard history, professional one-session diagnostics,
  and a separate ten-session overlap-aware ledger with dependence-aware bootstrap,
  ten immutable schedule-index cohorts, complete/inferential counts, and predeclared
  evidence tiers keyed only to inferential count.

Both ten-session methods are required for an ordinary successful headline. If either
method or its history is unavailable while one-session work succeeds, only a sealed,
visibly explained `PARTIAL` result may retain the one-session detail.

The accepted six dashboard sections are portfolio builder, analysis overview, risk and
model comparison, risk drivers, backtesting, and data/methodology/lineage. They include
sealed-result dollar/percentage risk, model dispersion, volatility, drawdown,
provider-resolved SPY beta/correlation, concentration/effective holdings,
  diversification, supported contributions, tails, data quality, capability and evidence
  states, and accessible table/text equivalents. The dashboard cannot perform financial
math or emit recommendations, a consensus/“best” VaR, safe/pass/proven language, or a
  maximum-loss claim.

Sector concentration is `NOT_AVAILABLE` under `TIINGO_EOD_V1` until a separately
accepted governed taxonomy/vintage/licensing contract exists. The versioned loopback
API has separate connection/credential, intent validation/resolution, workflow status/
events/stale-consent/cancel, exact sealed-attempt dashboard, and report-render resources.

`RETAIL_ANALYTICS_V1` fixes 252-complete-session target-weight volatility, SPY beta/
correlation, and diversification; latest-1,250-session drawdown (or disclosed
750–1,249 short history); HHI concentration; and `1 / HHI` effective holdings. These
descriptive current-mix reconstructions do not become model or backtest inputs.

`RETAIL_PERFORMANCE_BUDGET_V1` separately gates deterministic synthetic acquisition
replay, network-isolated financial calculation, dashboard projection/render/
interactions, and report rendering; live-provider timing is observational only.

The accepted design removes only the dashboard, governed online EOD acquisition, and
specified FHS ten-session horizon from the Release 1 deferred list. It does
not add derivatives, non-US/global assets, non-USD listings/base currencies, intraday
data, liquidity/market-impact modeling, live trading, a hosted/multi-user service, or
regulatory capital. Accepted D106 withdraws D076/D080–D083 as superseded; only
D077–D079/D084–D086 remain a narrowed **Proposed post-Release-1** Canadian
regulatory-research package. None has retail implementation effect or may collide with
the retail methods.

## Scope-change rule

A deferred capability enters scope only after:

1. its user outcome is stated;
2. new assumptions and risks are recorded;
3. architecture and validation changes are identified;
4. acceptance criteria are approved;
5. the current milestone remains recoverable.
