# Milestone 5: Complete Retail Dashboard

## Status and Foundation Entry Gate

- Foundation status: **READY — D127–D134/ADR-0013 accepted under D123**
- Prepared: 2026-08-12
- Predecessor checkpoint: `560b46c61ef409a0a08f0c62f242fee5d21960b1`
- Predecessor outcome: M4-001–M4-008 complete; exactly-once full suite and formal
  performance campaign pass; final independent audit **PASS WITH LIMITATIONS** with no
  findings after focused remedies/re-audit.
- Residual predecessor limitation: wider pinned-runtime and installed-wheel evidence
  remains assigned to CI/M7; it does not block M5.

The entry review found no conflict in the accepted six-section experience or retail
analytics formulas. It found protected executable gaps in retail artifact storage,
source-cell reads, dashboard response shape, report delivery, and the M5/M6
backtesting boundary. D127 resolves them conservatively in ADR-0013. This foundation
is therefore the active M5 execution baseline and M5-001 starts without another
approval.

M5-001 challenge review later found four executable contract gaps. D129 closes the
metric inventory, holding-cell addressability, calculation/M4 lineage, and bounded
correlation transport without changing the foundation's objective or work order.
The focused M5-001 audit then found three residual fail-open reconciliation paths.
D130 derives M4-backed availability/value before inspecting a claimed row, completes
calendar/model/evaluation lineage, and permits equality-only persistence checks to
reject forged holding fractions without moving financial production out of `risk`.
M5-002 then exposed the last closed-state ambiguity in benchmark and zero-variance
analytics. D131 fixes exact no-fill benchmark alignment and the corresponding
fail-closed availability/rejection tokens without changing a financial formula.
M5-003 then closes the intentionally deferred presentation block registry and exact
scalar-header reconciliation through D132 without adding a financial value.
M5-006 closes the retry-stable report manifest, schema, and element-identity details
through D133 without changing a displayed financial value or public resource.
The mandatory milestone audit then exposed four bounded publication/evidence gaps.
D134 independently bounds UTF-8 transport, corrects the report-configuration preimage,
retains failed report-attempt lineage, and fixes the maximum-scale campaign.

## Objective and Intended Outcome

M5 turns compatible sealed M4 model evidence into a complete, accessible retail
results experience without moving financial logic into the interface. It delivers:

1. a backward-compatible sealed retail context/analytics extension;
2. exact `RETAIL_ANALYTICS_V1` descriptive metrics and display-derived cells;
3. one typed six-section projection from one exact sealed attempt;
4. activated exact-attempt dashboard and report resources;
5. a polished responsive browser experience with accessible chart alternatives; and
6. one deterministic self-contained local retail report with complete reconciliation.

The intended outcome is a truthful explanation layer. The user sees useful risk
amounts, percentages, drivers, tail episodes, uncertainty, data provenance and limits,
while every financial value remains traceable to the immutable engine output.

## Why This Follows the Market Models

The dashboard could not safely be completed before M4 because it would either invent
results or freeze a public schema before the full one-/ten-session capability matrix
existed. M4 now provides the stable model, horizon, tail, contribution, warning,
fallback, lineage, and v2 storage evidence that presentation can consume. M5 adds only
the accepted descriptive analytics that need the same sealed inputs, then projects and
formats stored cells. M6 follows because backtest interpretations require immutable
walk-forward forecasts and realizations, not UI placeholders.

## Authoritative Source and Decision Mapping

| Area | Normative sources | Accepted decisions/evidence |
|---|---|---|
| Governance/cadence | `AGENTS.md`; [workflow](../engineering/development-workflow.md); [Codex playbook](../engineering/codex-playbook.md); [quality gates](../engineering/quality-gates.md) | D109, D112, D123 |
| Release 1/M5 scope | [scope](../definition/scope.md); [charter](../definition/project-charter.md); [roadmap](roadmap.md); [backlog](backlog.md); [DR-09](design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) | D087–D107 |
| Loopback/API/browser | [ADR-0005](../adr/0005-local-retail-dashboard-and-api-boundary.md); [system architecture](../architecture/system-architecture.md); current M2 code/tests | D094, D104–D105, D115–D116 |
| Presentation/accessibility/claims | [M1-009](m1-009-presentation-contract.md); [acceptance criteria](../definition/acceptance-criteria.md); [testing strategy](../engineering/testing-strategy.md) | D102–D103 |
| Financial inputs/model evidence | [conventions](../definition/conventions-and-glossary.md); [M4 foundation](milestone-04-advanced-and-multi-horizon-models.md); current M2/M3/M4 code/tests | D088–D101, D117–D126; M4 checkpoint |
| Persistence/report | [ADR-0002](../adr/0002-calculation-attempt-and-artifact-contract.md); [result contract](../architecture/result-contract.md); [DR-07](design-review-07-persistence-reporting-and-release.md) | D039–D043, D066–D068, D119–D127 |
| Executable M5 contract | [ADR-0013](../adr/0013-milestone-5-retail-results-contract.md) and this foundation | **D127–D134 accepted under D123** |

Later exact decisions govern shortened historical text. In particular, D127 preserves
M4 v2 artifacts and requires an append-only retail extension; D123 supersedes every
historical conversational approval reservation.

## Scope

### In scope

- accepted `RETAIL_ANALYTICS_V1`, including volatility, drawdown, SPY beta/correlation,
  HHI/effective holdings, diversification, model ranges/dispersion and stored display-
  derived values;
- exact holdings, allocations, marks, contributions, correlation, tail/source episode,
  provider/freshness/mode/capability/fallback/limitation presentation;
- explicit sector and scenario-VaR-contribution unavailability;
- compatible M4 v2 plus append-only retail schemas and source-cell reconciliation;
- six sections in the accepted order with persistent result header;
- typed success/warning/partial/failure/unavailable/stale/cancel/retry states;
- project SVG, tables/text, keyboard, screen-reader, contrast, 320-pixel reflow,
  reduced-motion, focus and responsive evidence;
- exact-attempt local API activation; and
- deterministic separate `REPORT_RENDER` HTML and same-origin download.

### Non-goals

- creating any walk-forward forecast, realization, backtest statistic/test/score,
  bootstrap/cohort/tier, holdout, or promotion decision; M6 owns them;
- presenting a successful backtest state before compatible M6 evidence exists;
- changing a market model, risk estimator, horizon, P&L/VaR/ES/sign convention,
  valuation, provider, instrument/currency, or corporate-action policy;
- live provider or credential tests, licensed fixtures, hosted/LAN/multi-user service,
  accounts, telemetry, browser persistence, advice, trading or regulatory capital;
- a new dependency or lock update; or
- formal release-wide performance/runtime/provider/security evidence assigned to M7.

## Entry Evidence and Current State

- Git HEAD and clean entry baseline are
  `560b46c61ef409a0a08f0c62f242fee5d21960b1`.
- M4 contains seven compatible evaluations across all four Release 1 families,
  exact one-/ten-session risk, contributions, source tails, diagnostics and v2 seals.
- The existing presentation contract already closes section order, availability,
  claims, partial headlines and basic source reconciliation.
- D115 routes and D116 bundled input flow already enforce loopback security, exact
  attempt reads, CSRF, no browser storage/remote assets, state handling and baseline
  accessibility.
- Dashboard/report endpoints intentionally return typed unavailable failures; no
  financial result view is fabricated.
- `reporting/` and `backtesting/` remain empty boundaries. Jinja2 and the complete
  browser/accessibility toolchain are already qualified and locked.
- No dependency manifest or lock changes are required.

## Ordered Bounded Work

### M5-001 — Executable retail result and public-interface contracts

**Outcome.** Implement D127–D130's closed retail artifact schemas and 89-row metric
registry, exact calculation/M4/benchmark lineage, directly locatable fixed holding
driver cells, compact source-indexed correlation response, exact format-aware
source-cell locators, dashboard/report response models, report-content resource
inventory, empty-terminal attempt correction, and compatibility dispatch without
financial-value production; D130 permits only equality-only tamper reconciliation.

**Dependencies.** D127–D130; M1 seal/presentation contracts; D115 API; M4 v2 reader.

**Focused verification.** Exact schemas/keys/types/tokens/paths/89-row registry;
calculation/M4/context mismatch rejection; directly locatable holding values;
100-by-100 compact correlation and independent 524,288-code-point/524,288-byte
aggregate bounds; six-section
order; JSON object/array and Parquet exact-cell reads; full-key and attempt/schema/tamper
failures; M4 old-package read/no-manufacture; empty failed/cancelled attempt response;
strict API request/response and resource inventory; proof no math/browser/report code.

### M5-002 — Sealed `RETAIL_ANALYTICS_V1`

**Outcome.** Calculate the accepted current-mix descriptive analytics in `risk`, create
all required stored display-derived cells/holding/correlation rows, and persist the
append-only retail extension with complete lineage.

**Dependencies.** M5-001; M2 portfolio/market/return snapshots; M4 sealed model rows.

**Focused verification.** Hand 252-row volatility/beta/correlation/diversification;
zero SPY variance; 750/1,249/1,250 drawdown; HHI/effective holdings; no-fill/future
exclusion; percentages/ranges/dispersion/ranks; symmetry/diagonal; availability;
sector prohibition; deterministic bytes and M4 invariance.

### M5-003 — Reconciled six-section projection

**Outcome.** Build one immutable `DASHBOARD_RESPONSE_V1` in `presentation` from an exact
compatible sealed attempt, with closed formatting, progressive disclosure, chart/table
blocks, persistent warnings and explicit M6-backtest unavailability. D132 fixes the
exact ordered block/column registry and four source-reconciled scalar header fields.

**Dependencies.** M5-001–M5-002; M1-009 claim/accessibility contract.

**Focused verification.** Golden full/partial/warning projections; every available
cell reconciles; unavailable never zero; duplicate/missing/incompatible/tampered cell
fails; fixed header/sections/limits; no success headline for partial; no prohibited
claim; no network or financial calculation.

### M5-004 — Application and loopback API activation

**Outcome.** Replace the result stubs with exact-attempt projection and synchronous
report orchestration ports, typed dashboard/report responses, registered report
attempts and safe same-origin content delivery while retaining D115 security.

**Dependencies.** M5-003 and report port contract from M5-001.

**Focused verification.** Exact-ID success; wrong/unsealed/corrupt/incompatible states;
multiple attempts never silently selected; report retry identity; download status,
headers/path bounds; Host/Origin/CSRF/CSP/body limits; no provider call, secret, path
exposure or financial recomputation.

### M5-005 — Complete accessible browser results experience

**Outcome.** Extend the existing input workflow into the accepted fixed-header,
six-section retail dashboard with project-owned SVG/table/text views, persistent state
and local report action, reading only API-provided values.

**Dependencies.** M5-003–M5-004; D116 bundle/input flow.

**Focused verification.** Vitest full/warning/partial/failure/stale/cancel/retry/report/
refresh/reload states; exact attempt identity; no math/storage/remote asset/prohibited
claim; Playwright Chromium/Firefox/WebKit keyboard, screen-reader/axe, contrast,
focus, 320-pixel/200% reflow, reduced motion, responsive and chart-equivalence checks.

### M5-006 — Deterministic reconciled retail report

**Outcome.** Implement the separate network-disabled `REPORT_RENDER` calculation,
self-contained auto-escaped HTML, deterministic inline SVG/CSS, full reconciliation
manifest, source immutability and downloadable sealed report.

**Dependencies.** M5-003–M5-005; qualified Jinja2; generic seal.

**Focused verification.** Byte-identical retry content; hostile metadata escaping;
no external resource/script; stable anchors/print/table alternatives; every financial
element reconciles; partial/warning/unavailable content; report/source ID separation;
render failure isolation with sealed terminal attempt lineage; network denied; valid
100-position/750-return 60-second/1-GiB focused reference evidence.

## Ownership and Interface Boundaries

| Module | M5 ownership | Forbidden responsibility |
|---|---|---|
| `data` | existing aligned stock/SPY histories and lineage | retail metric calculation or presentation |
| `risk` | D102 retail analytics and stored derived financial cells | UI formatting, provider calls, backtesting |
| `persistence` | retail schemas, exact JSON/Parquet reads, compatibility, seal | financial recomputation or explanations |
| `presentation` | exact sealed projection, closed formatting/explanations/reconciliation | returns, ratios, ranks, risk or backtest math |
| `application` | exact-attempt projection/report orchestration and registries | choosing a model or changing a value |
| `api` | strict response translation, resource security and content delivery | selecting attempts or recalculating output |
| `web` | state, navigation, layout, stored-point visualization/accessibility | any financial calculation or persistence |
| `reporting` | deterministic format/render/reparse/reconcile/seal | fit, scenario, valuation, risk or backtest |
| `backtesting` | remains unimplemented until M6 | any M5 placeholder statistic or interpretation |

```text
sealed portfolio/market/return inputs + precomputed M4 evaluations
  -> risk-owned retail analytics
  -> persistence validation + append-only sealed retail extension
  -> presentation exact-cell projection
  -> same projection to loopback browser and deterministic report
```

No arrow returns from an outward-facing layer to financial calculation.

## Governing Conventions

- P&L remains gain-positive; loss and public positive VaR/ES keep their accepted M4
  meanings. M5 never retails or rescales a risk horizon.
- All financial derived values are finite stored cells; formatting is presentation-only.
- Data use the same complete aligned no-fill rows, as-of cutoff and exact provider/
  vintage/history lineage. SPY remains a separately pinned visible system benchmark.
- Static-target-weight analytics are descriptive research, not actual holdings or
  performance, and never enter models/backtests implicitly.
- `PARTIAL` is persistent and has no success headline. Unavailable/failed values stay
  empty with exact reason codes. Fallbacks and limitations remain next to affected data.
- Sector concentration and scenario VaR contribution retain their explicit unavailable
  states. M5 backtesting is unavailable pending M6 evidence.
- Every result/report names exact calculation/attempt IDs and validates the source seal,
  checksums, schema, compatibility and source cell before display.
- Reports and downstream reads are network-disabled; no credentials, licensed raw
  payload, filesystem path or browser persistence crosses the boundary.

## Milestone Verification and Close Criteria

Each item runs only its focused discriminating suite while M5 is open. After M5-001–
M5-006 are complete:

1. run the full project suite exactly once, including Python, schemas, frontend,
   Playwright and declared deterministic performance evidence;
2. obtain exactly one independent read-only M5 audit of D127–D134, final diff, public
   schemas/API/security, financial/source-cell reconciliation, report, accessibility,
   performance and regression evidence;
3. apply the smallest compliant remedy to material findings and run affected focused
   tests plus a focused re-audit only when the higher-level audit rule requires it;
4. ensure no M6 statistic/promotion or M7 release claim, generated artifact,
   dependency/lock change, secret, provider payload or accidental browser build enters
   the package;
5. refresh the offline design HTML only if final M5 code materially changes accepted
   design; and
6. record automatic D123 milestone acceptance and exactly one M5 checkpoint, then
   begin the M6 Foundation Entry Gate automatically.

## Classified Risks, Assumptions, Uncertainties, and Limitations

### Resolved material gaps

- **B-M5-01 — resolved by D127.** Append-only retail artifact inventory and financial
  ownership make D102 metrics executable without altering M4.
- **B-M5-02 — resolved by D127.** The exact bounded dashboard response and format-aware
  source-cell reader close the public projection/reconciliation gap.
- **B-M5-03 — resolved by D127.** A same-origin report-content resource and separate
  sealed retail profile deliver export without exposing a local path.
- **B-M5-04 — resolved conservatively.** The complete Backtesting section is visible
  but explicitly unavailable until M6; M5 creates no evidence or interpretation.
- **B-M5-05 — resolved by D127.** D126 empty-catalog attempts are representable by the
  generic attempt response without manufacturing a schema.
- **B-M5-06 — resolved by D128–D129.** The sealed correlation artifact permits the
  exact 100-by-100 internal square; the public response uses one source-indexed compact
  grid and is rejected above the existing 524,288-character browser ceiling.
- **B-M5-07 — resolved by D129–D130.** The exact 89-row analytics registry, fixed
  headline-driver fields, typed source roles, and calculation/M4 lineage checks remove
  the open vocabulary and self-asserted lineage exposed by M5-001 challenge review;
  capability-derived availability/value and equality-only tamper reconciliation close
  the subsequent focused-audit findings.
- **B-M5-08 — resolved by D131.** Exact no-fill SPY alignment and closed insufficient-
  history and zero-variance outcomes prevent undefined beta, correlation, and relative
  diversification cells from being silently filled or represented as zero.
- **B-M5-09 — resolved by D133.** Exact report schemas, element traversal, context
  lineage, status mapping, and attempt-independent artifact bytes close the last
  storage and retry-identity gap before report implementation.
- **B-M5-10 — resolved by D134.** Independent UTF-8 transport enforcement, exact
  report-configuration identity, retained failed-render attempt lineage, and maximum-
  scale deterministic performance evidence close the four mandatory audit findings.

### Non-material implementation choices

- Use frozen dataclasses/tuples and existing canonical JSON/seal utilities.
- Use qualified Jinja2 autoescape and project-authored CSS/SVG; add no chart/template
  dependency.
- Use source-order/canonical-ID stable sorting and existing compensated sums/tolerances.
- Split React components by section for maintainability without changing API shape.
- Keep report rendering synchronous behind a port; reversal to background execution
  would require a later public workflow decision.

### Residual limitations

- Current-mix analytics do not reconstruct actual holdings or investor performance.
- Sector concentration remains unavailable; SPY is a broad-market benchmark, not a
  complete explanation of portfolio risk.
- Historical/FHS tails reflect observed episodes and finite exact enumeration; 10D
  blocks overlap and have limited tail resolution.
- M5 exposes no completed backtest evidence until M6.
- Wider pinned-runtime/installed-wheel and formal release-wide performance/provider/
  security claims remain assigned to CI/M7.

## Activated First Action

D127–D134 are accepted under D123. This `READY` foundation activates **M5-001 executable
retail result and public-interface contracts** with closed-schema, compatibility,
source-cell and API inventory tests. No additional approval is required.
