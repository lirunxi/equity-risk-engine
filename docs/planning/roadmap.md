# Product Roadmap

- Status: **Phase 0, Milestone 1, and Milestone 2 complete; pre-M1 qualification PASS;
  M2 checkpoint `744a07da5a9cd517a829c8a125eaf734d70e842d` PASS; M3 Foundation
  Entry Gate READY after owner acceptance of D118/ADR-0010 on 2026-08-10**
- Controlling decisions: DR-09/D087–D107 and ADR-0005–ADR-0007, accepted 2026-08-08;
  D108 calendar support-domain refinement and D117 analytical-delta-t amendment
  accepted 2026-08-09
- Confirmed candidate baseline: `b4aed678ebe3ca518fb6676eb991702894fe9047`
- Design-finalization gate: **CLOSED 2026-08-08** by commit
  `4c5e47693f6482d781bb1bbb23886044d5606b65`
- Application implementation: **M1 CHECKPOINT
  `21af7d994e0389d474bd21df0adaeb8d6b586901`; M2-001–M2-008, FULL SUITE,
  INDEPENDENT AUDIT PASS WITH LIMITATIONS / NO REMAINING FINDINGS, AND M2 CHECKPOINT
  `744a07da5a9cd517a829c8a125eaf734d70e842d` PASS; M3 NOT STARTED**

This sequence is the accepted Release 1 roadmap. DR-01–DR-07 remain accepted historical
records; their unaffected controls are carried forward. Every milestone begins only
after its accepted predecessor evidence is preserved. Under the permanent Foundation
Entry Gate, every future milestone also requires a
conflict-free `docs/planning/milestone-NN-<descriptive-slug>.md` foundation and compact
backlog index entry before its first item. The design gate is closed. Exact
dependency versions and deterministic locks are formally qualified: technical checks
and the mandatory independent audit pass, and the dedicated qualification commit
records the package. Milestone 1's ten-item contract spine, full suite, independent
audit, and checkpoint are complete. All eight M2 items are complete under D109/D110.
D115 activates a strict loopback-only public HTTP workflow boundary and D116 its
bounded accessible browser input flow. The one M2 suite and the independent audit pass;
the audit's disclosed CI/live-provider/OS-store/portable-zoom limitations contain no
remaining findings, and checkpoint `744a07da5a9cd517a829c8a125eaf734d70e842d`
records M2. Risk models, risk measures, and
backtests remain unimplemented. The [M3 foundation](milestone-03-risk-primitives-and-baseline-models.md)
completed its source synthesis and predecessor check, and the owner accepted
[D118/ADR-0010](../adr/0010-milestone-3-executable-risk-contract.md) on 2026-08-10 to
freeze the protected executable identity, covariance, RNG, reconciliation, and
statistical-threshold decisions. M3 code begins after the gate-closure checkpoint.
D117/[ADR-0009](../adr/0009-analytical-delta-t.md) replaces the planned Student-t Monte
Carlo evaluator with deterministic analytical delta-t semantic major 2 while retaining
Student-t as an independent fit, forecast, backtest, and promotion candidate.

Under D123 standing delegated authority, every faithful foundation, implementation
choice, in-scope design or architecture decision, compliant audit remedy, permitted
limitation, and milestone acceptance needs no conversational approval. After each
milestone's focused item tests, one full suite, audit, and checkpoint, the Main Agent
completes the next Foundation Entry Gate and immediately begins its first item if the
gate passes. It resolves and narrowly records genuine in-scope change-controlled
conflicts. Only credentials/secrets, destructive or irreversible action, external
publication, material spending, legal authorization, Release 1 scope expansion,
platform-level permission, or an irreconcilable direct contradiction pause execution.

## Phase 0 — Completed design baseline

Status: **Complete 2026-08-08.** D107 reopened Phase 0; synchronization, validation,
independent audit, candidate-baseline creation, exact-hash owner confirmation, and this
separate gate closure are complete. The earlier DR-01–DR-07 audit and synchronization
remain historical evidence for the exact package reviewed, but they do not cover the
retail dashboard, ticker/weight intent, online provider, deterministic FHS, ten-session
risk, or overlap-aware backtesting package accepted on 2026-08-08.

Completed evidence:

- accepted DR-09/D087–D107 and ADR-0005–ADR-0007 synchronized across every artifact;
- D106 applied: D076/D080–D083 withdrawn and superseded; only
  D077–D079/D084–D086 and ADR-0004 remain proposed post-Release-1;
- synchronized definitions, architecture, decisions, plans, engineering guidance,
  examples, risks, acceptance criteria, repository map, index, and offline reference;
- source/link/anchor/terminology/rendered-HTML verification;
- independent audit of the immutable synchronized package;
- completed disposition of the untracked `engineering-docs-site/` starter: removed
  intact from the worktree and quarantined outside it on 2026-08-08; the offline HTML
  reference was retained;
- verified candidate design-baseline commit
  `b4aed678ebe3ca518fb6676eb991702894fe9047`, confirmed by the owner on 2026-08-08;
  and
- gate-closure commit `4c5e47693f6482d781bb1bbb23886044d5606b65`.

No application code, executable schema or interface, or application test was activated
in Phase 0. Dependency manifests and locks were created later during the separate
pre-M1 qualification work.

## Pre-M1 dependency qualification — Complete; PASS

The technical qualification selected `uv` 0.12.1 with one universal `uv.lock` for
standard GIL-enabled CPython 3.11–3.14 on macOS arm64 and Linux x86_64, and Node
24.18.1 with npm 11.16.0 and `package-lock.json`. Exact direct dependencies are pinned
in `pyproject.toml` and `package.json`. Playwright 1.62.1 is paired with Chromium 151
revision 1234, Firefox 153 revision 1538, and WebKit 26.5 revision 2336.

Technical evidence is PASS: all eight Python/platform wheel-only resolution cells,
native macOS checks, full-lock Python audit of 90 of 90 third-party packages with 0
vulnerabilities, npm audit with 0 vulnerabilities, no unknown licenses, zero invalid
or missing registry signatures, and local launch/render checks for all three browsers.
The explicit `nanoid` 3.3.17 security override remains recorded; the only install-
script-bearing packages are the two locked `fsevents` versions and both are denied.
Native Linux hosted CI remains pending its first run for later Linux behavioral and
release claims; it is not a formal dependency-qualification blocker.

Formal qualification is **PASS**: the mandatory independent audit returned PASS with
no findings, and qualification commit
`15c96cc4388564868fe15abee900616dc870b490` records the exact package. Only one
bounded accepted M1 item may enter implementation at a time; M1-001 entered from that
baseline and its recorded checkpoint permits bounded M1-002.

## Milestone 1 — Contract spine

Status: **COMPLETE. All ten bounded items, the full project suite, independent
milestone audit, and checkpoint `21af7d994e0389d474bd21df0adaeb8d6b586901` are
complete.**

Deliver:

- versioned calendar, decimal, identifier, identity, status, finding, and typed-error
  primitives;
- documented `RETAIL_WEIGHT_PORTFOLIO_V1` intent and retained research quantity-snapshot
  boundary;
- provider-neutral resolution and acquisition interfaces, nondeterministic
  acquisition-request/attempt lineage distinct from financial calculation/attempt
  lineage, and history-origin vocabulary without expanding the closed historical mode;
- sealed `PortfolioSnapshot`, `MarketSnapshot`, result-envelope, and source-cell
  compatibility contracts;
- documented workflow state/cancellation/partial-result rules;
- deterministic synthetic fixtures and in-memory fake adapters for all boundaries.

No production provider, browser application, market model, VaR/ES estimator, stochastic
simulation, backtest, or full report is implemented in this milestone.

## Milestone 2 — Acquisition and valuation vertical slice

Deliver:

- D111 `OPENFIGI_TIINGO_COMMON_STOCK_RESOLUTION_V1`, requiring anonymous OpenFIGI v3
  identity/taxonomy plus Tiingo catalog/metadata agreement for ordinary common stocks,
  rejecting user ETFs/ETPs and user SPY, and retaining exact pinned system SPY;
- `TIINGO_EOD_V1` as the sole price/action adapter behind the provider-neutral boundary;
- `TIINGO_CREDENTIAL_CUSTODY_V1` with explicit OS-backend qualification, consented
  persistence, session-only fallback, secret-free unverified status, and opt-in
  `EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN`; bounded retry/rate-limit/TLS/redirect/response
  controls, attribution, and licensing evidence;
- finalized-session selection, correction/freshness lineage, cache validation, and
  explicit stale-cache consent only until the earlier of three completed sessions or
  seven calendar days, with D114 exact Eastern age/expiry, failed-fresh-attempt,
  digest/scope/provider validation, and consent-time recheck;
- canonical raw/adjusted price and corporate-action data, sealed snapshots, explicit
  `market_data_cutoff`/`forecast_issued_at`/next-open rules, and network-disabled
  downstream consumption;
- exact current and frozen-allocation scenario valuation, adjusted returns, one-session
  D025 `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D`, separate provider-reinvested
  `STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION`, and
  `STATIC_TARGET_WEIGHT_RESEARCH` reconstruction;
- versioned loopback workflow/API orchestration; and
- a minimal accessible portfolio-builder-to-sealed-input dashboard flow.

No market model is implemented before this end-to-end input/identity/valuation boundary
is accepted.

## Milestone 3 — Risk primitives and baseline models

Entry status: **BLOCKED under D112.** M2 suite, independent audit, and checkpoint
`744a07da5a9cd517a829c8a125eaf734d70e842d` pass. The decision-complete
[M3 foundation](milestone-03-risk-primitives-and-baseline-models.md) and compact
[backlog entry](backlog.md) are READY under owner-accepted D118/ADR-0010. M3-001 and
all model/risk/simulation code start only after the dedicated gate-closure checkpoint.

Deliver:

- weighted left-continuous VaR and exact-tail-mass ES;
- Ledoit–Wolf covariance plus complete matrix-health gates;
- closed `MarketModel` protocol and stable model/fitted identities;
- analytical delta-normal VaR/ES/contributions;
- explicit PCG64DXSM semantic streams and Monte Carlo replication/precision for
  normal-MC validation;
- normal-MC convergence against analytical delta-normal; and
- Historical Simulation, scenario weights, tail extraction, and scenario ES
  contributions through shared valuation and sealed outputs.

## Milestone 4 — Advanced models and multi-horizon risk

Deliver:

- deterministic GJR-GARCH(1,1) primary fit and symmetric GARCH(1,1) sole approved
  fallback;
- `DETERMINISTIC_FILTERED_HISTORICAL_1D` exact row enumeration;
- `DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D` exact non-circular overlapping
  enumeration of exactly 1,241 blocks from the required latest 1,250 consecutive
  eligible sessions and recursive variance, with 10D unavailable after any gap;
- mandatory `DIRECT_HISTORICAL_10D_CONTROL` exact observed-return block enumeration as
  a separately identified transparent challenger;
- FHS semantic-major-2 identity, source-session/block lineage, exact tail-mass and
  cluster evidence, and explicit no-RNG/no-replication behavior;
- FHS one-session grid plus deterministic-FHS and direct-HS-control ten-session 99%
  VaR, 97.5% ES, and stored matching 97.5% VaR, with exact 1,241-block tail arithmetic;
- covariance-matched analytical delta-t VaR/ES with signed analytical Euler position
  and group contributions, explicit analytical not-applicable capabilities, and no
  Student-t scenario/RNG/replication/precision path.

## Milestone 5 — Complete retail dashboard

Deliver:

- the six-section information architecture: portfolio builder, overview, model
  comparison, risk drivers, backtesting, and data/methodology/lineage;
- sealed-cell-reconciled volatility, drawdown, benchmark beta/correlation,
  concentration/effective holdings, diversification, contributions, tails, model
  dispersion, provider/freshness, and limitations;
- explicit `NOT_AVAILABLE` sector concentration under `TIINGO_EOD_V1`, without ticker-
  based taxonomy inference;
- keyboard, screen-reader, contrast, zoom/reflow, focus, reduced-motion, responsive,
  and chart-table-equivalent evidence;
- safe typed success/warning/partial/failure/stale/cancel/retry states; and
- local report export from compatible sealed results, with no browser financial math.

## Milestone 6 — Professional backtesting

Deliver:

- retained immutable one-session forecast/realization/evaluation evidence, tests,
  scores, regimes, holdout controls, and human-governed promotion recorded by the Main
  Agent under D123 delegated owner authority;
- separately identified `STATIC_TARGET_WEIGHT_RESEARCH`; closed
  `RECONSTRUCTED_RESEARCH`/`STRICT_POINT_IN_TIME` modes; and required provider/archive
  `history_origin` with `RECONSTRUCTED_PROVIDER_HISTORY`/`ARCHIVED_POINT_IN_TIME`
  display labels;
- separate one-session D025 cash-HPL and ten-session provider-reinvested realization
  identities, ledgers, scores, and user disclosures, with no reconciliation or pooling;
- a separate ten-session overlapping-origin ledger with realization-delay controls;
- segment-preserving `OVERLAP_AWARE_SEGMENTED_STATIONARY_BOOTSTRAP_10D_V1`, ten
  sensitivity-only cohorts keyed to immutable schedule indices, paired scores,
  separately sealed complete/inferential counts, predeclared evidence tiers keyed to
  inferential count, and complete missing-origin accounting;
- explicit prohibition of pooled iid tests, ES pass/fail, regulatory traffic lights,
  automated promotion, and safe/accurate/proven language; and
- sealed `PARTIAL` behavior with no success headline whenever required ten-session
  history, deterministic FHS, or the direct-HS control is unavailable; and
- dashboard and reviewer evidence reconciled to immutable source cells.

## Milestone 7 — Hardening and Release 1

Deliver:

- compatibility/migration/retention controls for all accepted public artifacts;
- qualified Python, browser, and build dependencies under ADR-0003 with exact locks;
- provider contract, credential-secrecy, licensing, local API, loopback threat-model,
  accessibility, privacy, and network-isolation evidence;
- deterministic FHS/direct-HS exact enumeration, analytical delta-t formula/Euler
  evidence, and normal-MC stochastic evidence across supported environments;
- `RETAIL_PERFORMANCE_BUDGET_V1`: bounded synthetic 100-position acquisition replay,
  quota/15-minute preflight, network-isolated calculation, dashboard projection/render/
  interaction, and report evidence, with live-provider timing observational only;
- complete one- and ten-session backtesting evidence with limitations;
- immutable release bundle, rollback/hotfix drills, independent audit, Main-Agent D123
  release acceptance, and separately authorized tag/distribution publication.

## Post-Release 1

- narrowed proposed DR-08 Canadian regulatory research (D077–D079/D084–D086), only
  after a separate future owner decision; D076/D080–D083 are withdrawn/superseded;
- factor model and dynamic dependence;
- stress and reverse stress;
- global currency support;
- derivatives and volatility risk;
- hosted, LAN, multi-user, or authenticated services only through new licensing,
  privacy, security, and architecture decisions.

### DR-08 conflict isolation

D076 and D080–D083 are withdrawn and superseded under accepted D106. Only D077–D079
and D084–D086 remain as a narrowed, unimplemented post-Release-1 Canadian regulatory
research proposal. No withdrawn DR-08 management/direct-HS/FHS identity,
evidence, report, promotion decision, or regulatory claim may be pooled with or
substituted for either DR-09 retail ten-session method.
