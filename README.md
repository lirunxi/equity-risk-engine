# Equity Risk Engine

A reproducible, explainable market-risk and model-comparison platform for long and
short US-listed common equities and ETFs plus settled USD cash.

Release 1 calculates one-US-trading-session VaR and Expected Shortfall using four model
families:

- analytical delta-normal;
- Historical Simulation;
- Filtered Historical Simulation with GJR-GARCH volatility;
- covariance-matched multivariate Student-t Monte Carlo.

Normal Monte Carlo is a delta-normal validation method, not a fifth family. Every model
uses common point-in-time data, identity, valuation, sign, risk, lineage, failure, and
evidence contracts. Scenario and analytical capabilities remain explicitly
discriminated.

## Project status

**Phase 0 design finalized: DR-09/D087–D107 and ADR-0005–ADR-0007 owner-accepted;
exact baseline `b4aed678ebe3ca518fb6676eb991702894fe9047` owner-confirmed and the
design-finalization gate CLOSED on 2026-08-08.**

DR-01 through DR-07 and decisions D028–D075 are owner-accepted. On 2026-08-08 the
owner confirmed exact candidate design baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` and directed the separate, verified
gate-closure commit `4c5e47693f6482d781bb1bbb23886044d5606b65`. The bounded
pre-Milestone-1 dependency package passed its technical checks and mandatory
independent read-only audit with no findings; qualification commit
`15c96cc4388564868fe15abee900616dc870b490` records that PASS as the development
baseline. M1-001 is now the completed first bounded item: its internal domain primitives,
shareable fixture, and deterministic tests are implemented and local Python gates
pass. Its first mandatory audit identified a clock-relative provider calendar range;
the owner accepted D108 on 2026-08-09, and the fixed `1970-01-01` through `2100-12-31`
calendar-domain correction and 39-test suite pass. Documentation and the offline
reference are synchronized; the focused independent re-audit returned **PASS WITH
LIMITATIONS** with no findings, with the wider runtime matrix left to pinned CI. No
executable public schema or later runtime/application work has started. Normative documents
and the offline HTML are
synchronized for the historical pre-DR-08 baseline; that package's source/browser
checks passed, and the corrected 39-file package received a focused independent
**PASS** with no remaining finding. D107 replaces that package's former candidate-
baseline sequence: DR-09 synchronization, audit, approval, and the exact-hash owner
confirmation above produced the finalized design; this change records the separate
gate closure.

[DR-08](docs/planning/design-review-08-canadian-regulatory-alignment.md) is narrowed by
accepted D106. D076 and D080–D083 are **Withdrawn/Superseded**; D077–D079 and
D084–D086 plus
[ADR-0004](docs/adr/0004-separate-regulatory-and-management-risk-profiles.md) remain
**Proposed post-Release-1** Canadian regulatory research with no retail implementation
effect.

The repository currently contains foundation package metadata, formally qualified
Python and Node manifests/locks, pinned CI, the completed M1-001 primitives, and the
completed M1-002 implementation: closed internal status/finding/failure/
availability/mode tokens, distinct stable code scalars, deterministic status policy,
shareable fixtures, and tests. It still contains no executable public schema,
dashboard, API, provider adapter,
executable public schema, portfolio contract, valuation, risk model, or backtest
implementation; those interfaces remain accepted targets rather than implemented
behavior.

[DR-09](docs/planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md)
is the **owner-accepted Release 1 design**, approved on 2026-08-08. D087–D107 and
[ADR-0005](docs/adr/0005-local-retail-dashboard-and-api-boundary.md),
[ADR-0006](docs/adr/0006-governed-online-eod-market-data.md), and
[ADR-0007](docs/adr/0007-deterministic-fhs-and-ten-session-backtesting.md) make a local
retail dashboard primary, add governed Tiingo EOD acquisition, and replace random FHS
resampling with deterministic one- and ten-session FHS. The owner-confirmed baseline
finalizes that design and the separate closure record closes the design gate; the
pre-M1 dependency qualification now passes. M1-001 is complete after documentation
synchronization and the mandatory focused re-audit of owner-accepted D108. M1-002 is
implemented within its internal vocabulary/status-policy boundary. Its first audit's
two Medium findings are corrected; 25 focused/64 full tests, documentation
synchronization, and local gates pass. Focused re-audit returned PASS WITH LIMITATIONS
with no findings. Checkpoint commit
`49115104898abb2258b9badb02cda79b0528d42e` records the completed M1-002 package;
M1-003 is next and has not started.
DR-09 supersedes or refines the conflicting portions of
D001, D004, D008, D010, D011, D030–D031, D035, D039–D040, D044, D050, D056, D058,
D061–D064, D066–D071, D074, and D075 while preserving unaffected D001–D075 controls.

## Start here

1. Open the self-contained
   [Design & Engineering Reference](docs/equity-risk-engine-design.html).
2. Read the [project charter](docs/definition/project-charter.md) and
   [decision log](docs/definition/decision-log.md).
3. Review the [system architecture](docs/architecture/system-architecture.md),
   [model contract](docs/architecture/model-contract.md), and
   [result contract](docs/architecture/result-contract.md).
4. Follow the [development workflow](docs/engineering/development-workflow.md) and
   [Codex playbook](docs/engineering/codex-playbook.md).
5. Read the
   [pre-M1 dependency qualification record](docs/engineering/pre-m1-dependency-qualification.md),
   whose technical checks and independent audit pass. Begin only the accepted bounded
   work in
   [Milestone 1](docs/planning/milestone-01-foundation.md).

## Accepted historical CLI targets; accepted secondary adapter

```text
risk-engine validate-data --config CONFIG
risk-engine run --config CONFIG --as-of YYYY-MM-DD --portfolio PORTFOLIO
risk-engine backtest --config CONFIG --start YYYY-MM-DD --end YYYY-MM-DD
risk-engine report --config CONFIG --attempt-id ATTEMPT_ID
```

- `backtest --start/--end` are inclusive target-session dates on the versioned
  `US_EQUITIES` calendar.
- Every command emits a small machine-readable JSON result on standard output and
  diagnostics on standard error.
- `report` reads one sealed attempt and creates a separate deterministic
  `REPORT_RENDER` calculation; it never recalculates financial results.
- Deterministic choices come from the strict versioned configuration. Operational
  settings are separated and cannot silently override financial inputs.

Under accepted DR-09 the local dashboard is the primary Release 1 surface and
these CLI operations remain secondary diagnostics, automation, and release-evidence
adapters.

See [`config/development.example.yaml`](config/development.example.yaml) for the
accepted configuration shape. It is deliberately research-labeled and is not accepted
production or promotion evidence. Its accepted DR-09 mapping remains documentation-
only outside executable schema 1.0. Closing the design gate did not activate it;
the separately recorded pre-M1 dependency qualification now passes. The documentation-
only mapping records M1-001 and M1-002 as complete. M1-002 checkpoint commit
`49115104898abb2258b9badb02cda79b0528d42e` is the next development baseline;
executable public schemas and M1-003+ items remain unstarted.

## Accepted DR-09 retail product design

The owner accepted this design and confirmed exact baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` on 2026-08-08. The design-finalization
gate is closed, and the separately audited pre-M1 dependency qualification passes.
The design is being implemented one bounded item at a time. M1-001 is complete. M1-002
internal vocabulary and status policy, including exhaustive transition and precedence
tests, exist and pass full local gates and synchronized-document checks. The first
audit's two findings are corrected and focused re-audit returned PASS WITH LIMITATIONS
with no findings. M1-002 is complete; the remainder of Milestone 1 remains a target.
The accepted Release 1 design defines exactly
three kinds of ordinary business input for a self-directed
retail investor:

- a positive USD portfolio amount;
- one to 100 distinct supported US-listed common-equity or ETF tickers; and
- positive long-only decimal weights summing exactly to 100%, with no silent
  normalization, cash residual, duplicate aggregation, or listing substitution.

Those are the only ordinary analysis inputs: market prices, history, corporate actions,
and SPY benchmark data are acquired online after one-time provider setup. The ordinary
dashboard has no price/history upload or manual-price field.

The retail valuation is an exact-dollar notional total-return portfolio, not a
fractional-share simulation: `V0 = amount`, each scenario values
`sum(allocation_amount[i] * exp(return[i]))`. The accepted primary one-session target
remains D025 cash-dividend HPL under retail identity
`STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D`, using exact rational allocation/origin-close
units and raw closes plus explicit actions. Ten-session diagnostics instead use
the separately identified provider-reinvested
`STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION`, matching the adjusted-
return wealth process used by ten-session FHS/direct HS. The two are never reconciled,
pooled, or called actual investor performance. Neither invents tradable share
precision, user trades, fills, or residual cash. With positive-price long-only
semantics, modeled loss cannot exceed the entered notional; liquidity, taxes, fees, and
financing remain outside scope.

After one-time local Tiingo-token setup, a provider-neutral acquisition boundary will
resolve tickers, acquire and validate a finalized EOD session, seal raw-response and
canonical lineage, and hand network-isolated snapshots to the financial engine. The
token enters only a dedicated ephemeral same-origin setup request, never an
analysis/acquisition request, browser persistence, configuration example, artifact,
hash, log, or report. Reconstructed provider history, locally archived point-in-time
history, and externally preserved strict point-in-time history remain distinct
evidence classes. A stale sealed cache requires explicit consent, a visible
warning, and age within the earlier of three completed sessions or seven calendar days.

The accepted top-level `historical_mode` remains closed; a required
`history_origin` drives reconstructed/archived display labels.
`market_data_cutoff` is the selected official close, while
`forecast_issued_at` is the later seal instant; current downloads cannot
fabricate historical availability.

The accepted dashboard design shows the one-session model grid plus side-by-side
deterministic-FHS and `DIRECT_HISTORICAL_10D_CONTROL` ten-session 99% VaR, matching
97.5% VaR/ES, and method dispersion. Both 10D methods require the exact latest 1,250
consecutive eligible sessions and enumerate exactly 1,241 blocks; any gap makes 10D
unavailable. It also shows supported contributions,
volatility, drawdown, fixed-SPY benchmark statistics, concentration, diversification,
tail episodes, data quality, and immutable lineage. Historical dashboard results are
visibly labeled `STATIC_TARGET_WEIGHT_RESEARCH`: today's amount and weights are reset at
each forecast origin and frozen inside the realization horizon, not represented as the
investor's actual historical holdings or performance. Ten-session backtests use
overlap-aware inference and ten staggered cohorts, never pooled iid tests or safe/pass
language. If either required ten-session method were unavailable, one-session detail
could survive only in a visibly sealed `PARTIAL` result without a successful headline.
Sector concentration is explicitly unavailable under Tiingo EOD V1 until a governed
taxonomy source is accepted; the engine never infers sector from ticker.

Accepted `RETAIL_ANALYTICS_V1` makes those descriptive statistics reproducible:
252 complete target-weight daily returns for annualized volatility, SPY beta/
correlation, and diversification; up to the latest 1,250 returns for drawdown; and
`HHI = sum(weight^2)` with effective holdings `1 / HHI`. These current-mix analytics
never feed a model or backtest implicitly.

`RETAIL_PERFORMANCE_BUDGET_V1` separately gates synthetic acquisition replay,
network-isolated financial calculation, dashboard projection/render/interactions, and
report rendering; live-provider timing remains an operational observation rather
than reproducible release evidence.

## Runtime and operating boundary

Release 1 targets standard GIL-enabled CPython 3.11–3.14 on macOS arm64 and Linux
x86_64. The qualified toolchain pins `uv` 0.12.1, Node 24.18.1, and npm 11.16.0,
with one universal `uv.lock` and one `package-lock.json`. All eight Python/platform
wheel cells, the native macOS checks, frozen offline Node recreation, advisory and
license scans, and exact Chromium/Firefox/WebKit launch canaries pass. Native Linux
execution is enforced by the pinned CI and remains evidence to collect on its first
hosted run for later Linux behavioral and release claims. Formal pre-M1 dependency
qualification passes and is recorded in the linked engineering evidence.

Release 1 is a single-user local application:

- calculations and reports require no network access;
- local inputs and artifacts remain private by default;
- credentials, private portfolios, licensed data, and generated reports are never
  committed;
- there is no hosted service, multi-user authorization, encryption-at-rest, telemetry,
  or regulatory-approval claim.

Under **accepted DR-09**, the single-user boundary remains local and adds a
bundled browser client and loopback service on `127.0.0.1`. Only acquisition could use
the network; sealed calculations and reports remain network-isolated. There is still
no hosted/LAN service, accounts, telemetry, CDN, remote persistence, or
regulatory-approval claim.

## Repository map

See the [repository map](docs/architecture/repository-map.md).

## Documentation consistency

Routine implementation progress does not trigger documentation synchronization. Each
item gets focused tests; each milestone gets one full suite, one independent audit, and
one checkpoint. If final code intentionally differs from accepted design, update only
the directly affected authoritative source. D110 removes conversational approval for
faithful foundations, non-material implementation choices, audit remedies, and
milestone acceptance. Under D112, every future milestone after the one already in
progress requires a foundation and compact backlog entry before its first item; a
genuine change-controlled conflict or missing decision still requires owner
disposition.

## Important limitation

This is an internal research and risk-management project. It is not, by itself, a
regulator-approved internal model, an OSFI capital filing system, or an investment
recommendation system. A 99% ten-business-day management VaR is not labeled as the
current Canadian regulatory capital measure. Under **accepted DR-09**, the dashboard
is educational decision support: its risk thresholds are not maximum-loss
predictions, safety labels, trade recommendations, or claims about actual investor
performance.
