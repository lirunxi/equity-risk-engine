# Design Finalization

- Status: **COMPLETE — Release 1 design finalized and Phase 0 closed 2026-08-08**
- Owner: Project owner
- Facilitator: Codex
- Design-finalization gate: **CLOSED 2026-08-08** by commit
  `4c5e47693f6482d781bb1bbb23886044d5606b65`
- Confirmed candidate baseline: `b4aed678ebe3ca518fb6676eb991702894fe9047`
- Dependency qualification: **PASS — technical checks and mandatory independent audit
  pass; dedicated qualification commit records the package**
- Milestone 1: **COMPLETE; checkpoint
  `21af7d994e0389d474bd21df0adaeb8d6b586901`**
- Historical owner acceptance: DR-01 through DR-07 accepted 2026-07-25
- Release 1 replacement acceptance: DR-09/D087–D107 and ADR-0005–ADR-0007 accepted 2026-08-08
- Post-baseline implementation decision: D108 deterministic calendar support domain accepted 2026-08-09
- Post-gate scope/architecture amendment: D111/ADR-0008 OpenFIGI/Tiingo exact
  common-stock resolution accepted 2026-08-09
- Post-gate financial/model amendment: D117/ADR-0009 replaces Release 1 Student-t
  Monte Carlo with semantic-major-v2 analytical delta-t, accepted 2026-08-09 under D112
- Active-M2 security refinement: D113 `TIINGO_CREDENTIAL_CUSTODY_V1` qualified native
  OS-store/session/development-source and secret-free status policy
- Active-M2 refinements: D114 exact finalized-session age/cache qualification, D115
  strict loopback workflow/API, and D116 accessible bundled browser input contract;
  all eight M2 items/full suite, independent audit PASS WITH LIMITATIONS with no
  remaining findings, and checkpoint
  `744a07da5a9cd517a829c8a125eaf734d70e842d` pass
- M3 Foundation Entry Gate: **READY** under owner-accepted D118/ADR-0010; implementation
  begins only after the dedicated gate-closure checkpoint
- Separate post-Release-1 proposal: D077–D079/D084–D086 and ADR-0004; D076/D080–D083 withdrawn/superseded

## Purpose

This document records completion of design finalization and the separate closure of
the design-finalization gate. On 2026-08-08 the project owner explicitly confirmed
candidate baseline `b4aed678ebe3ca518fb6676eb991702894fe9047`. This gate-closure
record closes Phase 0 without authorizing application implementation.

DR-01–DR-07 remain accepted historical records. On 2026-08-08 the owner accepted
DR-09/D087–D107 and ADR-0005–ADR-0007 as the Release 1 replacement for conflicting
product, interface, data-acquisition, FHS, horizon, presentation, and sequencing
decisions. Synchronization, deterministic validation, independent audit, candidate
baseline creation and verification, and exact-hash owner confirmation are complete.
The dependency manifests, locks, and technical qualification evidence pass. The
mandatory independent audit returned PASS with no findings, and qualification commit
`15c96cc4388564868fe15abee900616dc870b490` records the package as the development
baseline. M1-001 subsequently implemented only the accepted internal domain primitives
and tests. Its first mandatory audit identified clock-relative calendar defaults; the
owner accepted D108 on 2026-08-09, and the bounded fixed-range correction entered
focused re-audit. The focused re-audit returned PASS WITH LIMITATIONS with no
findings; pinned CI owns the disclosed wider runtime matrix. M1-001 is complete. M1-002
now implements only the accepted internal typed vocabulary/status policy and tests.
Its first audit's two Medium findings are corrected; 25 focused/64 full tests,
synchronization, and local gates pass. Focused re-audit returned PASS WITH LIMITATIONS
with no findings, and M1-002 is complete. M1-003 through M1-010 subsequently completed;
the full M1 suite, independent milestone audit, and checkpoint pass. All eight M2 items
are complete under D109/D110. D115 activates the strict loopback public
schema/workflow boundary and D116 its bounded accessible browser input flow without
reopening the closed design gate. The M2 full suite and independent audit pass,
checkpoint `744a07da5a9cd517a829c8a125eaf734d70e842d` records the package. The M3
D112 foundation is READY under owner-accepted D118/ADR-0010 after its gate checkpoint;
market models, risk calculations, and backtests remain absent before that checkpoint.

The closed gate remains historically valid. Owner-accepted D111/ADR-0008 is a
separately traceable post-gate amendment: M2-001 qualification activated ADR-0006's
D090 amendment condition, so ordinary user portfolios now accept exact common stocks
only through mandatory anonymous OpenFIGI v3 plus Tiingo catalog/metadata agreement.
Tiingo remains the sole price/action provider, user ETFs/ETPs fail closed, and SPY is a
system-only pinned benchmark.

The closed gate hashes also remain historical evidence after owner-accepted
D117/ADR-0009. That separately traceable D112 amendment replaces current Release 1
semantic-major-v1 Student-t Monte Carlo in full with semantic-major-v2
`STUDENT_T/ANALYTICAL_DELTA_T` producing `ANALYTICAL_RISK`. It preserves family
`STUDENT_T`, slug `student-t`, the zero-location covariance-matched multivariate-t fit,
one common fitted `nu`, no calibration fallback, and independent promotion-candidate
status. It requires linear loss `L = -xᵀr`, closed-form VaR/ES, and signed analytical
Euler VaR/ES contributions; it prohibits RNG, scenario count, replication, Monte Carlo
precision, scenario rows/weights/tails, and scenario contributions. Normal-MC
validation alone remains stochastic. Historical v1 identities/artifacts remain readable
and are never pooled with or reinterpreted as v2.

Accepted D106 withdrew D076 and D080–D083 as superseded. Only
D077–D079/D084–D086 remain as a narrowed proposed post-Release-1 Canadian regulatory
research track. No withdrawn direct-HS/FHS
management identity supplies either DR-09 retail ten-session method.

## Satisfied exit criteria

The following criteria were satisfied for confirmed candidate baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` before this separate closure record:

1. the supported Release 1 product boundary and ordinary user workflow are internally
   consistent;
2. financial, time, portfolio, P&L, VaR, ES, horizon, FHS, and backtesting conventions
   are accepted;
3. public portfolio, acquisition, data, model, result, workflow/API, dashboard,
   configuration, CLI, and error contracts are precise enough to implement without
   inventing requirements;
4. provider licensing/credential/freshness/cache boundaries, separate acquisition
   request/attempt versus financial identities, cutoff/issue/deadline timing, module
   ownership, dependency direction, failure behavior, and lineage are accepted;
5. one- and ten-session capability/evidence separation, overlap-aware inference, and
   prohibited claims are explicit;
6. every unresolved item is accepted, explicitly outcome-deferred with an owner and
   decision deadline, or removed from scope;
7. acceptance criteria are measurable and include deterministic FHS, provider, local
   API, browser, accessibility, security, performance, and backtesting evidence;
8. definitions, architecture, decisions, plans, engineering guidance, examples,
   repository maps, risk register, README/index, and offline design reference agree;
9. D106 is applied: withdrawn D076/D080–D083 are recorded as superseded and retained
   D077–D079/D084–D086 remain isolated as post-R1 proposals without conflicting
   identity, horizon, promotion, or regulatory claims;
10. an independent design-readiness audit has no unresolved critical or high finding;
11. unrelated/nested worktree artifacts have an explicit safe disposition;
12. a candidate design-baseline commit is created and its content/checks are verified;
13. the project owner explicitly confirms that exact candidate commit; and
14. this separate gate-closure record records the exact-hash confirmation and its
    affected checks pass before dependency qualification begins.

An item may be deferred beyond design finalization only when its present contract
defines the boundary, owner, permitted choices, evidence, and latest decision point
well enough that implementation cannot decide it accidentally.

## Historical accepted baseline

The 2026-07-25 owner acceptance remains historical evidence for:

- long/short US cash-equity/ETF and settled-cash research semantics;
- one-session adjusted-return modeling and raw-close/action frozen-position HPL;
- signed internal P&L and non-negative public VaR/ES;
- strict point-in-time and labeled reconstructed-research modes;
- delta-normal, Historical Simulation, FHS v1, and Student-t families, with normal MC
  as a validation capability;
- deterministic identity, typed failures, immutable attempts/artifacts, sealed reports,
  walk-forward evidence, and the historical human-governance promotion framework,
  whose individual-owner restriction is now superseded by D123 delegated authority
  without runtime automation;
- accepted runtime, dependency, security, quality, and release controls.

DR-09 acceptance does not rewrite this history. Where DR-09 conflicts, the old decision
remains an audit record but no longer controls the Release 1 baseline.

## Accepted Release 1 replacement

The owner accepted DR-09/D087–D107 and ADR-0005–ADR-0007 on 2026-08-08:

| Area | Accepted Release 1 disposition | Decision records |
|---|---|---|
| User and surface | self-directed retail investor; polished local loopback browser dashboard primary; CLI secondary | D087, D094, D102–D105; ADR-0005 |
| Portfolio | positive USD amount plus 1–100 distinct supported long-only exact common-stock ticker weights totaling exactly 100%; no user ETF/ETP, ordinary price/history upload, manual price, or silent normalization; SPY is system-only | D088–D089, D111; ADR-0008 |
| Data | provider-neutral governed online EOD acquisition; mandatory anonymous OpenFIGI v3 identity/taxonomy plus Tiingo catalog/metadata resolution agreement; `TIINGO_EOD_V1` sole price/action source; D113 qualified OS credential custody/session fallback/disabled-by-default named development source; distinct acquisition request/attempt identity, sealed snapshots, explicit cutoff/issue/deadline and freshness/cache consent limited to the earlier of three completed sessions or seven calendar days, no fallback or price-provider mixing | D089–D093, D111, D113; ADR-0006, ADR-0008 |
| Evidence semantics | `STATIC_TARGET_WEIGHT_RESEARCH`; accepted primary one-session D025 HPL under `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D`; separate provider-reinvested `STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION`; no reconciliation/pooling; closed historical modes plus provider/archive `history_origin`; retained quantity-snapshot evidence separation | D092, D099 |
| FHS | semantic-major-2 deterministic complete-row 1D and exact 1,241-block recursive non-circular 10D enumeration from the latest 1,250 consecutive sessions; otherwise 10D is unavailable; no FHS RNG/replication/scenario budget | D095–D098; ADR-0007 |
| Student-t | semantic-major-2 `ANALYTICAL_DELTA_T`/`ANALYTICAL_RISK`; zero-location covariance-matched multivariate-t fit with one common fitted `nu` and no fallback; linear-loss closed-form VaR/ES and signed Euler contributions; no RNG/scenario/tail/precision contract; v1 MC artifacts remain readable but non-poolable | D117; ADR-0009 |
| Risk horizons | retained one-session grid plus deterministic-FHS and mandatory direct-HS-control ten-session 99% VaR, 97.5% ES, and stored matching 97.5% VaR | D097 |
| Backtesting | retained one-session framework plus separate deterministic-FHS/direct-HS overlap-aware ten-session ledger, segment-preserving stationary bootstrap, immutable schedule-index cohorts, complete/inferential denominators, diagnostic-only tiers keyed to the inferential count, and `PARTIAL`/no-success-headline behavior when required 10D capability is missing | D100–D101 |
| Dashboard/API | six accessible sections; exact sealed-attempt reads; explicit secret-free unverified connection status and ephemeral credential setup/removal, resolution, progress, stale-consent, cancellation, and report resources; sector concentration unavailable under Tiingo EOD V1; deterministic performance budgets separate from live-provider observations | D102–D105, D113; ADR-0005 |
| Calendar implementation domain | project-owned XNYS construction fixed at 1970-01-01..2100-12-31; bounds and exact provider version in identity; stable outside-range/terminal-navigation errors; no implied price-history availability | D031, D108 |
| Sequencing | reopen Phase 0; contract spine and acquisition/valuation/local workflow precede market models | D107 |

The accepted package supersedes or refines the conflicting portions of D001, D004, D008,
D010, D011, D030–D031, D035, D039–D040, D044, D050, D056, D058, D061–D064,
D066–D071, D074, and D075 while retaining unaffected D001–D075 controls. No
executable schema, interface, code, application test, dependency, or lock is created
by approval or by this synchronization alone.

D117 subsequently supersedes D057's Student-t simulation clause and the remaining
Student-t portions of D030, D050, D052, D069, D074, D075, and D098. It preserves their
unaffected family, fit, failure, promotion, artifact-readability, and common-contract
controls.

## Resolution register

| Resolution area | Evidence | Current state |
|---|---|---|
| Historical foundation and cross-cutting controls | DR-01–DR-04 / D028–D052, D074–D075 | Accepted historical record; unaffected controls retained |
| Historical advanced models | DR-05 / D053–D057 | Accepted historical record; D056 superseded by deterministic FHS |
| Historical backtesting and promotion | DR-06 / D058–D065 | Accepted one-session controls retained; accepted ten-session overlay controls current R1 |
| Historical artifacts/report/runtime/release | DR-07 / D066–D073 | Accepted controls retained; DR-09 presentation/network/benchmark refinements current R1 |
| Retail product, local API/dashboard | DR-09 / D087–D089, D094, D102–D105 / ADR-0005 | Accepted 2026-08-08 |
| Governed online EOD acquisition | DR-09 / D089–D093, D104–D105 / ADR-0006 | Accepted 2026-08-08; nondeterministic acquisition request/attempt stays distinct from financial identity |
| Deterministic 1D/10D FHS, direct-HS control, and ten-session evidence | DR-09 / D095–D101 / ADR-0007 | Accepted 2026-08-08 |
| Analytical delta-t | D117 / ADR-0009 | Accepted post-gate amendment 2026-08-09 under D112; semantic-major-v1 Student-t MC retained only as readable, non-poolable history |
| Phase 0 and milestone resequencing | DR-09 / D107 | Accepted; Phase 0 completed and design gate closed 2026-08-08 |
| Canadian regulatory research | DR-08 / D077–D079, D084–D086 / ADR-0004 | Narrowed post-R1 proposal; D076/D080–D083 withdrawn/superseded 2026-08-08 |
| Worktree artifact disposition | DR-07 / D073 | Complete 2026-08-08: starter removed intact and quarantined outside worktree; offline HTML retained |
| Final baseline acceptance | exit criteria 10–14 | Complete 2026-08-08; owner confirmed `b4aed678ebe3ca518fb6676eb991702894fe9047`; gate closed by `4c5e47693f6482d781bb1bbb23886044d5606b65` |

## Safely outcome-deferred decisions

- D022 primary-model selection remains human-governed only after the applicable locked
  holdout is spent; the Main Agent records it under D123 delegated owner authority and
  no automated promotion is permitted.
- Exact Python/Node/browser dependency versions and locks are formally qualified under
  ADR-0003: technical checks and the mandatory independent audit pass, and the
  dedicated qualification commit records the package.
- Additional provider adapters require a decision update, contract/security/licensing
  evidence, and new provider-policy identity; they are never silent fallback.
- Hosted, LAN, multi-user, authenticated, telemetry, or shared-provider-token operation
  remains outside Release 1 and requires new licensing/privacy/security architecture.
- Only DR-08 D077–D079/D084–D086 remain separately proposed post-R1 regulatory
  research; D076/D080–D083 are withdrawn/superseded and cannot satisfy or
  replace either DR-09 ten-session retail method.

## Owner acceptance record

| Package | Accepted outcome | Decision records | Owner acceptance |
|---|---|---|---|
| DR-01 | scope and capability boundaries | D028–D030 | 2026-07-25 |
| DR-02 | time, data, valuation inputs, and foundation fixtures | D031–D038 | 2026-07-25 |
| DR-03 | identity, controls, configuration, and CLI interfaces | D039–D044 | 2026-07-25 |
| DR-04 | risk primitives, baseline protocol, and MC evidence | D045–D052, D074–D075 | 2026-07-25 |
| DR-05 | conditional volatility, FHS v1, and Student-t | D053–D057 | 2026-07-25 |
| DR-06 | backtesting, statistical evidence, holdout, and promotion | D058–D065 | 2026-07-25 |
| DR-07 | artifacts, reports, performance, runtime, security, and release | D066–D073 | 2026-07-25 |
| DR-09 | retail dashboard, governed online EOD, deterministic FHS/direct-HS control, professional backtesting, and resequencing | D087–D107; ADR-0005–ADR-0007 | 2026-08-08 |
| D117/ADR-0009 | replace Student-t MC with analytical delta-t while preserving the fitted multivariate-t family | D117; ADR-0009 | 2026-08-09 |

Package acceptance authorized synchronized design-document updates. The owner's later
confirmation of candidate baseline `b4aed678ebe3ca518fb6676eb991702894fe9047` closed
the design-finalization gate through commit
`4c5e47693f6482d781bb1bbb23886044d5606b65`, but did not authorize application
implementation.

## Accepted current package and retained post-R1 proposal

| Package | Outcome | Decisions | Status |
|---|---|---|---|
| DR-09 | Replace conflicting Release 1 product/interface/data/FHS/horizon/presentation/sequencing decisions with the retail dashboard, governed online EOD, deterministic FHS plus direct-HS ten-session control, and professional one-/ten-session evidence package | D087–D107 and ADR-0005–ADR-0007 | Accepted 2026-08-08 |
| D117/ADR-0009 | Replace Release 1 Student-t MC entirely with semantic-major-v2 analytical delta-t, signed analytical Euler contributions, and no stochastic/scenario capability while preserving v1 history without pooling | D117 and ADR-0009 | Accepted 2026-08-09 under D112 |
| DR-08 | Narrowed Canadian regulatory research after Release 1 | D077–D079/D084–D086 and ADR-0004 | Proposed; D076/D080–D083 withdrawn/superseded |

## Audit and candidate-baseline verification

The 2026-07-25 independent work and aggregate digest
`40cb773023c0973013e9a6b9d24cfd9b8670e55dc50a4c46e271e2bf590e56ff` remain
historical evidence for the exact pre-DR-08/pre-DR-09 package reviewed. They do not
cover the accepted DR-09 package, derived-reference changes, new architecture records,
or new provider/security/accessibility/statistical requirements.

Fresh deterministic source/link/anchor/terminology/HTML checks, rendered browser QA,
and an independent audit were completed over the synchronized Release 1 package. The
resulting candidate design-baseline commit was verified as
`b4aed678ebe3ca518fb6676eb991702894fe9047`, and the project owner confirmed that exact
hash on 2026-08-08. The 2026-07-25 evidence remains historical and was not reused as
current approval.

## Completed finalization actions

1. **Complete** — synchronized the owner-accepted package across the affected source
   and derived artifacts.
2. **Complete** — ran deterministic documentation and rendered-reference checks.
3. **Complete** — obtained an independent audit of the immutable synchronized package
   and resolved material findings.
4. **Complete** — created and verified candidate design-baseline commit
   `b4aed678ebe3ca518fb6676eb991702894fe9047`.
5. **Complete** — the project owner confirmed that exact hash on 2026-08-08.
6. **Complete in this separate record** — closed the design-finalization gate and
   Phase 0 without authorizing application implementation.

## Current dependency qualification and next action before Milestone 1

The technical qualification selected:

- `uv` 0.12.1, one universal `uv.lock`, and standard GIL-enabled CPython 3.11–3.14
  across macOS arm64 and Linux x86_64;
- Node 24.18.1, npm 11.16.0, and `package-lock.json`;
- exact direct Python and Node dependencies in `pyproject.toml` and `package.json`; and
- Playwright 1.62.1 with Chromium 151 revision 1234, Firefox 153 revision 1538, and
  WebKit 26.5 revision 2336.

Technical evidence is PASS: all eight required Python/platform wheel-only cells,
native macOS checks, full-lock Python audit of 90 of 90 third-party packages with 0
vulnerabilities, npm audit with 0 vulnerabilities, no unknown licenses, zero invalid
or missing registry signatures, and successful local launch/render checks for all
three browsers. The `nanoid` 3.3.17 override is an explicit security exception. The
only two install-script-bearing packages are the locked `fsevents` versions and both
scripts are denied. Native Linux hosted CI remains pending its first run for later
Linux behavioral and release claims, not for this manifest qualification.

Formal qualification status is **PASS**. The mandatory independent audit returned PASS
with no findings, and qualification commit
`15c96cc4388564868fe15abee900616dc870b490` records the package. M1-001 subsequently
started with a decision-complete plan and completed as the first bounded item.
Owner-accepted D108 corrects its audited calendar range; final gates, synchronized
documentation, and the focused independent re-audit pass. M1-002's first-audit fixes,
local gates, synchronization, and focused re-audit pass; it is complete. No executable
public schema or M1-003+ behavior has started.

## Owner confirmation record

On 2026-08-08 the project owner confirmed that the Equity Risk Engine design
requirements in candidate baseline commit
`b4aed678ebe3ca518fb6676eb991702894fe9047` are finalized and directed this separate
gate closure. The confirmation does not waive pre-M1 dependency qualification,
milestone boundaries, testing, review, ADR, cross-document synchronization, or
change-control requirements as they stood on that date. D109 and D123 later supersede
routine synchronization and individual-approval requirements. Gate closure is recorded
by commit
`4c5e47693f6482d781bb1bbb23886044d5606b65`; formal dependency qualification now
passes and is recorded by its dedicated commit.
