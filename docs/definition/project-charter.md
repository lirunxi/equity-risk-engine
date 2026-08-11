# Project Charter

## Product statement

The Equity Risk Engine is a research-grade local platform that measures and compares
market risk. Its ordinary Release 1 retail workflow accepts long-only US-listed USD
common stocks. Internal quantity/research contracts retain long/short equity, ETF, and
settled-cash semantics, while SPY is a separately pinned system benchmark.

It runs multiple market models against the same immutable inputs, evaluates analytical
exposure models or translates joint market scenarios into portfolio P&L, calculates
VaR and Expected Shortfall, and judges model quality through leakage-free walk-forward
backtesting.

## Problem

A single VaR number hides assumptions about volatility, dependence, distribution tails, numerical error, and portfolio valuation. The project must make those assumptions visible and compare credible alternative models without treating any one of them as truth.

## Target users

- primary: project owner learning quantitative risk and professional software engineering;
- secondary: quantitative-risk reviewers and portfolio managers evaluating model behavior;
- future: developers extending the model or reporting layers.

## Release 1 outcome

A user supplies a session-close as-of boundary, an immutable portfolio snapshot, and
validated point-in-time or explicitly reconstructed market history. A strict historical
backtest additionally supplies one eligible immutable portfolio snapshot per forecast
session. The application produces:

- reconciled current portfolio value;
- a common typed risk summary from every enabled model evaluation;
- scenario P&L and tail scenarios from every scenario-capable evaluation, with explicit
  availability states for analytical or unrequested outputs;
- 95%, 97.5%, and 99% VaR;
- 97.5% and 99% Expected Shortfall;
- risk contributions where the approved method applies;
- numerical-uncertainty diagnostics;
- a walk-forward backtesting scorecard;
- immutable sealed JSON/Parquet artifacts and a separately derived, self-contained HTML
  report reconciled to source cells;
- complete data, model, configuration, code, and capability-applicable seed lineage.

## Success measures

### Correctness

- no future information enters a forecast;
- public VaR and ES conventions are consistent;
- cash-equity revaluation reconciles exactly;
- normal Monte Carlo converges to analytical delta-normal risk;
- analytical delta-t VaR/ES and signed Euler contributions match independent
  covariance-matched Student-t reference calculations;
- synthetic distributions recover expected properties within declared tolerances.

### Usefulness

- a reader can explain why models disagree;
- contributions identify major positions and risk concentrations;
- backtesting distinguishes coverage, clustering, breach severity, and responsiveness;
- warnings disclose data, calibration, convergence, and numerical limitations.

### Reproducibility

- identical snapshots, code source, configuration, capability-applicable seed, and
  numerical execution profile reproduce identical logical results independently of
  worker count;
- every calculation has deterministic identity and every execution has a distinct
  immutable attempt manifest;
- every model decision and material change is recorded.

### Engineering quality

- automated unit, integration, statistical, and regression tests;
- typed public interfaces;
- deterministic test fixtures;
- bounded runtime and memory;
- documented fallback and failure behavior.

## Constraints

- standard GIL-enabled CPython 3.11, 3.12, 3.13, or 3.14;
- daily close-to-close data;
- one-session primary risk target plus the accepted ten-session diagnostic risk pairs;
- USD base currency;
- up to 100 positions as the initial service target;
- local execution without a GPU;
- single-user local files and offline calculations/reports;
- no claim of regulatory approval.

## Non-goals

- investment recommendations or automated trading;
- formal Basel capital calculation;
- global multi-currency portfolios;
- options, futures, swaps, or volatility surfaces;
- counterparty credit risk;
- liquidity, market impact, or transaction costs;
- intraday risk;
- real-time service availability;
- hosted, LAN-accessible, or multi-user dashboard/service operation.

## Stakeholder responsibilities

### Project owner

- grants D123 permanent standing delegated authority to the Main Agent for every
  current and future in-scope Release 1 project decision, including Dxxx decisions,
  ADRs, design clarifications, audit remedies, permitted limitations, milestone entry,
  milestone acceptance, and milestone transition;
- provides representative portfolio or data fixtures only when external information is
  genuinely required;
- retains authority only for D123 pause conditions: credentials or secrets,
  destructive/irreversible action, external publication, material spending, legal
  authorization, Release 1 scope expansion, and platform-level permissions.

### Codex

- teaches the relevant concepts;
- completes the permanent Milestone Foundation Entry Gate, maintains the backlog
  as the compact accepted-work index, and converts each conflict-free foundation into
  bounded items without requesting separate approval;
- implements and verifies scoped work;
- updates only the directly affected authoritative design/decision source when final
  code intentionally differs from accepted design;
- chooses, accepts, records when material, implements, and verifies the smallest safe
  deterministic solution for every in-scope decision under D123, including genuine
  change-controlled conflicts or missing decisions;
- records an evidence-gated model-promotion outcome under delegated owner authority;
  product runtime never promotes automatically and the retained public
  `PROMOTED_BY_OWNER` vocabulary does not change;
- closes each verified milestone, completes the next milestone's Foundation Entry Gate,
  and immediately starts its first item when that gate passes.

### Independent reviewer

- reviews high-risk changes, public schemas, validation evidence, and release readiness;
- does not redefine project scope.

## Release principle

Simple verified models remain in the system after advanced models are added. They are controls and challengers, not disposable tutorials.

## Accepted DR-09 Release 1 replacement

**Status: OWNER-ACCEPTED; exact baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` owner-confirmed and the
design-finalization gate CLOSED on 2026-08-08 by
`4c5e47693f6482d781bb1bbb23886044d5606b65`.** D087–D107 and this replacement section
are the current Release 1 design. The charter above remains historical authority only
where DR-09 did not supersede or refine it. Exact dependency manifests and locks are
formally qualified: technical checks and the mandatory independent audit pass, and the
qualification commit `15c96cc4388564868fe15abee900616dc870b490` records the
package. Milestone 1 is complete at checkpoint
`21af7d994e0389d474bd21df0adaeb8d6b586901`. All eight M2 items, D115's strict
loopback workflow/API boundary, and D116's accessible bundled browser input flow are
complete. The M2 full suite and independent audit pass; checkpoint
`744a07da5a9cd517a829c8a125eaf734d70e842d` records the package. The M3 D112
foundation is READY under owner-accepted D118/ADR-0010; market models, risk
calculations, and backtests begin only after the dedicated gate-closure checkpoint.

Accepted DR-09 changes the primary user from an owner/quantitative reviewer to
a self-directed retail investor while retaining progressively disclosed reviewer
evidence. The primary surface is a polished, accessible local browser dashboard; the
accepted CLI remains a secondary diagnostics, automation, and release-evidence
adapter. The ordinary user enters a positive USD portfolio
amount, one to 100 distinct supported tickers, and positive long-only decimal weights
summing exactly to 100%. Amount and weights express a hypothetical current
allocation, not tax lots, historical trades, cash, cost basis, share quantities, or
realized performance. These are the only ordinary analysis inputs; the dashboard has
no market-data upload or manual-price field. Exact allocation dollars form a notional total-return
portfolio with initial value equal to the entered amount. Scenario value applies
returns directly to those dollars. The accepted primary one-session target remains
D025 cash-dividend HPL under `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D`, derived from
exact rational allocation/origin-close units plus raw closes and explicit actions. The
diagnostic ten-session target is the separate provider-reinvested
`STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION`, matching the adjusted-
return estimator rather than pretending to be D025 HPL. The two wealth processes are
never reconciled, pooled, or called actual performance. They invent no
tradable shares, user trades, fills, or residual cash. Positive-price long-only scenario loss could not
exceed entered notional, subject to the explicit exclusions for liquidity, fees, taxes,
and financing.

A separate nondeterministic `MARKET_DATA_ACQUISITION` request/attempt workflow uses
anonymous OpenFIGI v3 plus Tiingo catalog/metadata agreement to resolve exact common
stocks and acquires governed Tiingo EOD prices/actions after one-time local token
setup. D111/[ADR-0008](../adr/0008-openfigi-common-stock-resolution.md) rejects user
ETFs/ETPs and retains SPY only through a separately pinned system-benchmark path.
A canonical request ID and unique network-attempt IDs remain distinct from
content-addressed snapshots, browser workflow, downstream `calculation_id`, and sealed
financial `attempt_id`. It validates and seals provider resolution, raw-response
digest, canonical data, freshness/correction lineage, and immutable snapshots before
any network-isolated risk calculation or report begins. The accepted top-level
`RECONSTRUCTED_RESEARCH`/`STRICT_POINT_IN_TIME` modes remain closed;
`history_origin` distinguishes current provider reconstruction, prospectively
archived engine vintages, and externally archived strict vintages for display and
eligibility without pooling or relabeling.

Only a dedicated ephemeral same-origin setup request could carry the token. Stale-cache
consent after fresh failure expires at the earlier of three completed sessions or
seven calendar days. The dashboard API exposes separate connection/credential,
intent validation/resolution, workflow event/stale-consent/cancel, exact sealed-attempt
read, and report-render resources.

The accepted token custody is `TIINGO_CREDENTIAL_CUSTODY_V1`: consented storage only
in a qualified native OS secret store, explicit session-memory fallback, and opt-in
development-only `EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN`. Connection status is
secret-free and distinguishes configured custody from actual provider verification.

`market_data_cutoff` remains the selected official session close and
`forecast_issued_at` the later aware seal instant; strict forward evidence also
require sealing before the next target-session open.

The accepted financial design retains the accepted one-session model grid and replaces
random FHS resampling with deterministic complete-row enumeration. It
adds ten-session 99% VaR and matching 97.5% VaR/ES for both recursive deterministic FHS
and the mandatory `DIRECT_HISTORICAL_10D_CONTROL`. Both methods require the latest
1,250 aligned rows to be consecutive and enumerate exactly 1,241 chronological,
overlapping, non-circular ten-row blocks; otherwise 10D is unavailable. FHS applies
recursive GJR/GARCH variance to those blocks.
The control enumerates the corresponding aligned observed
ten-return blocks without filtering. Neither uses RNG, square-root-of-time scaling, or
within-horizon rebalancing. If either required method were unavailable, the dashboard
could retain one-session detail only as `PARTIAL` without a success headline.

The dashboard explains portfolio risk, model dispersion, supported contributions,
volatility, drawdown, fixed-SPY benchmark behavior, concentration, diversification,
tail episodes, data quality, and immutable lineage. Its backtest resets the input
amount and weights at every forecast origin, prohibit user-directed trades/cross-
holding rebalancing inside each horizon, and label all such results
`STATIC_TARGET_WEIGHT_RESEARCH`. One-session D025 HPL and ten-session provider-
reinvested realization retains separate identities/ledgers. Ten-session evidence uses
an overlap-aware ledger, dependence-aware bootstrap, immutable schedule-index
cohorts, separately reported complete/inferential counts, and tiers keyed only to the
inferential count. Reconstructed/static evidence remains
ineligible for model promotion, and no output could claim investment advice, safety,
maximum possible loss, actual investor history, regulatory capital, or proof of future
performance.

`RETAIL_ANALYTICS_V1` fixes descriptive current-mix calculations rather than leave
them to UI discretion: a 252-session target-weight return reconstruction for volatility,
SPY beta/correlation, and diversification; a latest-1,250-session (or disclosed
750–1,249 short-history) wealth path for drawdown; and exact HHI/effective-holdings
concentration. These analytics never enter model/backtest inputs implicitly.
Sector concentration is `NOT_AVAILABLE` under `TIINGO_EOD_V1` until a governed
taxonomy/vintage/licensing source is separately accepted. `RETAIL_PERFORMANCE_BUDGET_V1`
separately gates deterministic acquisition replay, network-isolated calculation,
dashboard projection/render/interactions, and report rendering; live-provider timing
is observational only.

DR-09 supersedes or refines the conflicting portions of D001, D004, D008,
D010, D011, D030–D031, D035, D039–D040, D044, D050, D056, D058, D061–D064,
D066–D071, D074, and D075. It preserves unaffected D001–D075 controls. Accepted D106
withdraws D076 and D080–D083 as superseded; only D077–D079 and D084–D086 remain a
narrowed **Proposed post-Release-1** Canadian regulatory-research package with no retail
implementation effect.

Owner-accepted D111 subsequently amends D028/D090 only for the ordinary Release 1
resolution path: OpenFIGI is the required identity/taxonomy source, Tiingo remains the
sole price/action provider, and user-entered holdings are exact common stocks only.
