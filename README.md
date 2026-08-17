# Equity Risk Engine

A reproducible, explainable market-risk and model-comparison platform. The ordinary
Release 1 dashboard accepts long-only US-listed USD common stocks; the internal
quantity/research boundary retains long/short equity, ETF, and settled-cash semantics,
and SPY is a separately pinned system benchmark rather than a user holding.

Release 1 calculates one-US-trading-session VaR and Expected Shortfall using four model
families:

- analytical delta-normal;
- Historical Simulation;
- Filtered Historical Simulation with GJR-GARCH volatility;
- analytical delta-t from a covariance-matched multivariate Student-t fit.

Normal Monte Carlo is a delta-normal validation method, not a fifth family. Every model
uses common point-in-time data, identity, valuation, sign, risk, lineage, failure, and
evidence contracts. Scenario and analytical capabilities remain explicitly
discriminated.

Owner-accepted D117/[ADR-0009](docs/adr/0009-analytical-delta-t.md) replaces the former
Student-t Monte Carlo evaluation. New Student-t results use deterministic closed-form
VaR/ES and signed analytical Euler contributions; they contain no synthetic scenarios,
random stream, scenario budget, replication, or Monte Carlo precision result.

## Release 1 integration status

D161 supersedes the former D155 local-MVP goal and restores the original Release 1
completion objective. The completed M6 checkpoint remains the engine baseline. The
Release 1 Feature Integration Gap Gate is **closed**: its one full-suite/remedy cycle,
real online AAPL browser/report journey, and focused independent re-audit pass with no
remaining findings. The single checkpoint containing that closure is the predecessor
from which M7 resumes.

Release 1 is still **not certified**. M7 is incomplete, the package remains version
`0.0.0`, and there is no release tag or published distribution. Prior M7 audit findings
must be independently closed against the resumed implementation. CI/platform,
provider/legal, containment-authority, tagging, bundle, publication, and certification
gates remain not passed until their exact evidence exists.

### Start the local MVP

After the locked Python and frontend dependencies below are installed, start the
complete loopback application from the repository root:

```text
./scripts/start-local-mvp
```

Open `http://127.0.0.1:8765/`. Enter the Tiingo token in session-only custody (or
explicitly consent to a qualified native OS store), enter the USD portfolio amount,
tickers, and weights, review the resolved listings, then select **Run risk analysis**.
The command starts the D161 composition: online OpenFIGI/Tiingo acquisition, the
complete accepted current-risk model matrix, and the unchanged M6 walk-forward process
over every eligible origin in the acquired 1,301-session window. A complete source
therefore produces 41 origins, each fitted from its own preceding 1,250 returns.

### Developer setup and focused MVP smoke checks

Use the exact locked environments:

```text
uv lock --check
uv sync --locked --all-groups --no-install-project --no-build
uv sync --locked --all-groups --no-editable
uv pip check
npm ci
npm run build
```

Run the focused M6 API/dashboard/report smoke set:

```text
uv run --locked --no-sync pytest \
  tests/unit/api/test_m6_008_joined_runtime.py \
  tests/unit/presentation/test_m6_008_joined_dashboard.py \
  tests/unit/reporting/test_m6_008_joined_reviewer_report.py
```

The local integration has deterministic synthetic-provider HTTP and Chromium journey
coverage; tests never use a real credential. Actual runs require outbound access to
anonymous OpenFIGI and authenticated Tiingo. Results and session-only credentials are
process-local and disappear when the command stops. Provider-current reconstruction
remains `NOT_ENOUGH_EVIDENCE` at 41 origins and is not promotion, certification, or
actual-investor-performance evidence. The dashboard exposes the exact counts,
method/confidence cohorts, unavailable inferential/rolling/regime states, exclusions,
lineage, and limitations rather than fabricating stronger evidence. A valid short
window with 750–1,249 aligned returns displays available one-session risk as a partial
result; 10-session risk and Backtesting remain unavailable. On the qualified local
machine, exact joined-report rendering may take about ten minutes after the dashboard
is available.

## Historical project status

The following chronology is retained for design and checkpoint provenance. Where it
describes an older current state, the D161 Release 1 integration status above takes
precedence.

**Phase 0 design finalized: DR-09/D087–D107 and ADR-0005–ADR-0007 owner-accepted;
exact baseline `b4aed678ebe3ca518fb6676eb991702894fe9047` owner-confirmed and the
design-finalization gate CLOSED on 2026-08-08.**

Post-gate owner-accepted D111/[ADR-0008](docs/adr/0008-openfigi-common-stock-resolution.md)
now governs Release 1 resolution: OpenFIGI v3 supplies exact identity/taxonomy,
Tiingo remains the sole price/action provider, ordinary user holdings are common
stocks only, user ETFs/ETPs fail closed, and SPY remains system-only.

DR-01 through DR-07 and unaffected D028–D075 controls remain accepted. Gate-closure
commit `4c5e47693f6482d781bb1bbb23886044d5606b65` and audited qualification commit
`15c96cc4388564868fe15abee900616dc870b490` precede application work. All ten
Milestone 1 contract-spine items, the full suite, independent audit, and checkpoint
`21af7d994e0389d474bd21df0adaeb8d6b586901` are complete.

Milestone 2 is complete under D109/D110. All eight bounded items are implemented:
the governed provider, credential, freshness, canonical-market-data, adjusted-return,
retail-valuation, D115 loopback workflow/API, and D116 accessible dashboard boundaries
now exist. The single M2 full suite passes, and the mandatory independent audit returned
PASS WITH LIMITATIONS with no remaining findings after focused remedies and re-audit.
Checkpoint `744a07da5a9cd517a829c8a125eaf734d70e842d` records the accepted package.

Milestone 3 has completed its D112 Foundation Entry review but has not started
implementation. The review confirmed the M2 predecessor and consistent financial
methods, then exposed protected executable identity, covariance, RNG, reconciliation,
and statistical-threshold decisions. The owner accepted
[D118/ADR-0010](docs/adr/0010-milestone-3-executable-risk-contract.md) on 2026-08-10.
The [M3 foundation](docs/planning/milestone-03-risk-primitives-and-baseline-models.md)
is **READY**; no market-model, risk-measure, simulation, or backtest code starts before
the dedicated gate-closure checkpoint.

[DR-08](docs/planning/design-review-08-canadian-regulatory-alignment.md) is narrowed by
accepted D106. D076 and D080–D083 are **Withdrawn/Superseded**; D077–D079 and
D084–D086 plus
[ADR-0004](docs/adr/0004-separate-regulatory-and-management-risk-profiles.md) remain
**Proposed post-Release-1** Canadian regulatory research with no retail implementation
effect.

The repository currently contains qualified manifests/locks and pinned CI; the M1
domain, portfolio, acquisition, snapshot, seal, workflow/API-manifest, presentation,
and synthetic-adapter contract spine; M2 provider, credential, freshness, canonical-
data, adjusted-return, and retail-valuation code; D115's executable strict loopback
workflow/API boundary; and D116's bundled accessible portfolio-input dashboard. It
still contains no market model, risk result, or backtest implementation.

[DR-09](docs/planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md)
is the **owner-accepted Release 1 design**, approved on 2026-08-08. D087–D107 and
[ADR-0005](docs/adr/0005-local-retail-dashboard-and-api-boundary.md),
[ADR-0006](docs/adr/0006-governed-online-eod-market-data.md), and
[ADR-0007](docs/adr/0007-deterministic-fhs-and-ten-session-backtesting.md) make a local
retail dashboard primary, add governed Tiingo EOD acquisition, and replace random FHS
resampling with deterministic one- and ten-session FHS. The owner-confirmed baseline
finalizes that design and the separate closure record closes the design gate; the
pre-M1 dependency qualification and checkpointed Milestone 1 now pass. All eight M2
items, the one milestone-close suite, the independent audit, and checkpoint
`744a07da5a9cd517a829c8a125eaf734d70e842d` pass.
DR-09 supersedes or refines the conflicting portions of
D001, D004, D008, D010, D011, D030–D031, D035, D039–D040, D044, D050, D056, D058,
D061–D064, D066–D071, D074, and D075 while preserving unaffected D001–D075 controls.
D111 and ADR-0008 subsequently amend only the Release 1 instrument-resolution source
and user-instrument boundary; they do not change the accepted financial methods.

## Start here

1. Open the self-contained
   [Design & Engineering Reference](docs/equity-risk-engine-design.html).
2. Read the [project charter](docs/definition/project-charter.md),
   [decision log](docs/definition/decision-log.md), and accepted
   [OpenFIGI/Tiingo resolution amendment](docs/adr/0008-openfigi-common-stock-resolution.md).
3. Review the [system architecture](docs/architecture/system-architecture.md),
   [model contract](docs/architecture/model-contract.md), and
   [result contract](docs/architecture/result-contract.md).
4. Follow the [development workflow](docs/engineering/development-workflow.md) and
   [Codex playbook](docs/engineering/codex-playbook.md).
5. Read the
   [pre-M1 dependency qualification record](docs/engineering/pre-m1-dependency-qualification.md),
   whose technical checks and independent audit pass; the
   [Milestone 1 foundation](docs/planning/milestone-01-foundation.md), whose checkpoint
   is complete; the
   [Milestone 4 foundation](docs/planning/milestone-04-advanced-and-multi-horizon-models.md),
   which is the active D123-governed execution baseline; and the
   [active backlog](docs/planning/backlog.md).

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
only mapping is not an executable schema. Milestone 1 checkpoint
`21af7d994e0389d474bd21df0adaeb8d6b586901` records the contract-spine baseline;
Milestone 2 checkpoint `744a07da5a9cd517a829c8a125eaf734d70e842d` records all
eight M2 items after the milestone-wide suite and independent review. M3 remains
unimplemented until the owner-accepted D118 gate package is checkpointed.

## Accepted DR-09 retail product design

The owner accepted this design and confirmed exact baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` on 2026-08-08. The design-finalization
gate is closed, and the separately audited pre-M1 dependency qualification passes.
The design is being implemented one bounded item at a time. Milestones 1 and 2 are
complete and checkpointed as described above.
The accepted Release 1 design defines exactly
three kinds of ordinary business input for a self-directed
retail investor:

- a positive USD portfolio amount;
- one to 100 distinct supported US-listed USD common-stock tickers; and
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
precision, user trades, fills, or residual cash. Positive-price long-only **scenario**
loss cannot exceed the entered notional. Analytical delta-normal and delta-t instead
use an unbounded first-order loss proxy and are never silently capped; liquidity,
taxes, fees, and financing remain outside scope.

After one-time local Tiingo-token setup, a provider-neutral acquisition boundary uses
anonymous OpenFIGI v3 identity/taxonomy plus Tiingo catalog/metadata agreement to
resolve exact common stocks, then acquires and validates a finalized Tiingo EOD
session, seals both resolution sources and price/action lineage, and hands
network-isolated snapshots to the financial engine. User ETFs/ETPs are rejected and
SPY is accepted only through the pinned system-benchmark path. The Tiingo token enters
only a dedicated ephemeral same-origin setup request, never an
analysis/acquisition request, browser persistence, configuration example, artifact,
hash, log, or report. `TIINGO_CREDENTIAL_CUSTODY_V1` stores it only in an explicitly
qualified OS keychain after consent, otherwise in session memory, and permits
`EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN` only when development-environment access was
explicitly enabled. Presence status never echoes or derives the token and does not
claim that Tiingo has verified it. Reconstructed provider history, locally archived point-in-time
history, and externally preserved strict point-in-time history remain distinct
evidence classes. A stale sealed cache requires explicit consent, a visible
warning, and age within the earlier of three completed sessions or seven calendar days.
D114 measures those limits at exact Eastern instants, verifies the canonical payload
digest, seal, provider/policy/security scope and failed current fresh attempt, and
rechecks the exclusive fourth-session/eighth-day deadline when consent is recorded.

The accepted top-level `historical_mode` remains closed; a required
`history_origin` drives reconstructed/archived display labels.
`market_data_cutoff` is the selected official close, while
`forecast_issued_at` is the later seal instant; current downloads cannot
fabricate historical availability.

The accepted dashboard design shows the one-session model grid plus side-by-side
deterministic-FHS and `DIRECT_HISTORICAL_10D_CONTROL` ten-session 99% VaR, matching
97.5% VaR/ES, and method dispersion. Both 10D methods require the exact latest 1,250
consecutive eligible sessions and enumerate exactly 1,241 blocks; any gap makes 10D
unavailable. It also shows analytical Euler contributions for delta-normal/delta-t,
scenario-tail ES contributions for HS/FHS, volatility, drawdown, fixed-SPY benchmark
statistics, concentration, diversification,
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
the directly affected authoritative source. D123 removes individual owner approval for
every in-scope Release 1 project decision, including Dxxx/ADR decisions, design
clarifications, audit remedies, permitted limitations, and milestone entry or
transition. The D112 Foundation Entry Gate remains mandatory for every future
milestone, and the Main Agent resolves and narrowly records any material conflict.
Refresh the offline HTML only at milestone completion and only if accepted design
materially changed.

## Important limitation

This is an internal research and risk-management project. It is not, by itself, a
regulator-approved internal model, an OSFI capital filing system, or an investment
recommendation system. A 99% ten-business-day management VaR is not labeled as the
current Canadian regulatory capital measure. Under **accepted DR-09**, the dashboard
is educational decision support: its risk thresholds are not maximum-loss
predictions, safety labels, trade recommendations, or claims about actual investor
performance.
