# Quality Gates

The DR-09/D087–D107 retail Release 1 replacement and ADR-0005–ADR-0007 are **accepted**
as of 2026-08-08. The owner confirmed candidate design baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` on that date, and the separate closure
commit `4c5e47693f6482d781bb1bbb23886044d5606b65` closed the design-finalization gate
and Phase 0. The [pre-M1 dependency qualification](pre-m1-dependency-qualification.md)
is **PASS** for the exact versions, licenses, wheels/builds, Node/browser stack, locks,
tooling, supported environments, and baseline checks. Its mandatory independent
read-only audit returned PASS with no findings; qualification commit
`15c96cc4388564868fe15abee900616dc870b490` records the package. Milestone 1's ten
contract-spine items, full suite, independent milestone audit, and checkpoint
`21af7d994e0389d474bd21df0adaeb8d6b586901` pass. All eight M2 items are complete
under D109/D110. D115's strict loopback schema/workflow boundary and D116's accessible
bundled browser input flow are executable. The one M2 full suite and independent audit
pass; focused re-audit returned PASS WITH LIMITATIONS with no remaining findings, and
checkpoint `744a07da5a9cd517a829c8a125eaf734d70e842d` records the package. The M3
Foundation Entry Gate is **READY** under owner-accepted D118/ADR-0010 and activates at
its dedicated gate checkpoint; no market model, risk calculation, or backtest exists
before that checkpoint.

D117/[ADR-0009](../adr/0009-analytical-delta-t.md) is the accepted Student-t gate
amendment: semantic-major-v2 Student-t is deterministic analytical delta-t and must
not expose scenario, RNG, replication, or Monte Carlo precision capability.

## Pre-M1 qualification gate

- Technical checks: **PASS**.
- Formal independent audit: **PASS — no findings**.
- Dedicated qualification commit: **PASS — this qualification baseline**.
- Milestone 1: **COMPLETE; full suite, independent audit, and checkpoint pass**.
- Application implementation: **M2 COMPLETE; M2-001–M2-008, FULL SUITE, INDEPENDENT
  AUDIT PASS WITH LIMITATIONS / NO REMAINING FINDINGS, AND CHECKPOINT
  `744a07da5a9cd517a829c8a125eaf734d70e842d` PASS; M3 NOT STARTED**.
- Linux x86_64 native execution: enforced by pinned CI; it was not available in the
  local macOS qualification environment. Eight-cell wheel-only resolution/install
  satisfies this dependency-manifest gate; a successful native CI run is mandatory
  before claiming Linux behavioral or release evidence, not formal pre-M1
  qualification.
- M1 semantic/statistical wrapper tests: required during bounded M1 implementation,
  not missing pre-M1 qualification evidence, because application tests were prohibited
  before qualification.

The pre-M1 qualification gate passes. M1-001 satisfied its decision-complete,
test-first entry conditions, owner-approved D108 correction, synchronized-document
gate, and mandatory focused re-audit. Its PASS WITH LIMITATIONS result has no findings;
the stated runtime-matrix limitation remains assigned to pinned CI. M1-002 passed
exact-token/transition/precedence fixtures, deterministic Python gates,
cross-document/offline-reference synchronization, and mandatory focused independent
re-audit. M1-003 through M1-010 subsequently completed, and the single full M1 suite,
independent milestone audit, and checkpoint pass. Gate 0 continues to apply separately
to every later bounded item.

## Gate -1 — Milestone Foundation Entry

D112 established this permanent gate; D123 preserves it while superseding D112's
individual-owner-disposition requirement. Before the first item of every later
milestone:

- predecessor full-suite, independent-audit, and checkpoint evidence is complete;
- every relevant accepted governance, roadmap, backlog, definition, architecture,
  ADR/decision, workflow, testing, quality, predecessor-interface, code, and test source
  has been synthesized;
- `docs/planning/milestone-NN-<descriptive-slug>.md` contains the objective and outcome,
  source mapping, scope/non-goals, predecessor evidence, numbered order, ownership and
  interfaces, financial/data/identity/lineage/security/failure conventions, focused
  verification per item, milestone close criteria, and classified risks, assumptions,
  uncertainties, and residual limitations;
- the backlog contains the milestone, foundation link, entry status, and compact items
  with outcome, dependencies, focused verification, and foundation link;
- non-material details use the safest established industry practice with recorded
  rationale; and
- no genuine conflict or missing decision remains in a change-controlled financial,
  public-interface/schema, architecture, security/privacy, instrument/currency,
  provider, backtesting-target, model-promotion/fallback, material-dependency,
  data-source/corporate-action, storage, or release-threshold area.

A faithful foundation passes without separate approval and becomes the active execution
baseline. A genuine change-controlled conflict or missing decision is resolved and
recorded by the Main Agent under D123; entry pauses only for a D123 external-authority
condition or an irreconcilable direct contradiction with no conservative in-scope
resolution.

Current application: the [M3 foundation](../planning/milestone-03-risk-primitives-and-baseline-models.md)
passes predecessor verification and source synthesis. The owner accepted
[D118/ADR-0010](../adr/0010-milestone-3-executable-risk-contract.md) on 2026-08-10,
resolving the executable model/fitted identity, covariance/RNG semantics,
reconciliation-tolerance, and normal-MC release-threshold gaps. M3-001 and all
model/risk/simulation code remain prohibited until the synchronized gate checkpoint.

During an open milestone, do not repeat repository-wide source discovery. The
foundation and its mapped sources remain the working set unless code, tests, or audit
evidence reveals a genuine inconsistency. The milestone prospectively exempted from
D112 uses its existing accepted plans and mapped sources in the same way.

## Gate 0 — Requirement readiness

- scope is explicit;
- acceptance criteria are testable;
- conventions are settled;
- dependencies and risks are identified, with material responsibilities accepted by
  ADR and exact versions/locks formally qualified before application implementation;
- no material ambiguity is delegated to implementation;
- proposed-versus-accepted state is explicit, DR-08 remains conflict-isolated, and the
  contract-spine/acquisition/local-workflow sequence precedes market-model work;
- provider licensing, credential custody, freshness/correction/cache policy,
  D111 OpenFIGI/Tiingo exact-common-stock resolution and dual-source lineage,
  acquisition-versus-financial identity, cutoff/issue/deadline timing, local API threat
  model, accessibility target, deterministic-FHS/direct-HS horizon contract, and
  overlap-aware evidence rules are decision-complete before implementation;
- ordinary analysis needs only USD amount/tickers/weights after one-time provider
  setup; stale-cache expiry, sector unavailability, exact 1,250-consecutive-session/
  1,241-block 10D behavior, complete API resources/states, and deterministic
  performance budgets are explicit.

D114 cache readiness additionally requires the exact Eastern age/expiry definition,
payload-digest and seal validation, same provider/policy/security scope, an exact failed
fresh attempt for the current finalized session, and expiry recheck at consent.

Credential-custody evidence must prove `TIINGO_CREDENTIAL_CUSTODY_V1` native-backend
allowlisting, consented persistence, visible session-only fallback, opt-in exact
development variable, redacted failures, secret-free unverified status, and zero real
credential/environment/provider access in deterministic tests.

## Gate 1 — Design readiness

- affected module and contracts are identified;
- data lineage and failure behavior are defined;
- verification plan exists;
- ADR created if required;
- provider/acquisition, application, API, presentation, web, domain, valuation, model,
  risk, backtesting, persistence, and reporting ownership remains separated;
- every dashboard value has a sealed source cell and compatible unavailable state;
- historical mode/history origin/portfolio mode and one-/ten-session identities,
  ledgers, scores, and permitted claims cannot be pooled.

## Gate 2 — Implementation completeness

- code and tests complete;
- formatting, linting, and typing pass;
- no unauthorized scope expansion;
- focused tests pass for each completed item; full-suite execution is deferred until
  every item in the milestone is locally complete;
- no browser financial recalculation, secret persistence, provider mixing, unsealed
  result read, hidden fallback, silent weight normalization, or within-horizon
  rebalancing was introduced;
- user ETFs/ETPs and user SPY fail closed, exact pinned system SPY is isolated, and
  neither mandatory resolution source can substitute for the other;
- keyboard, screen-reader, contrast, zoom/reflow, focus, reduced-motion, responsive,
  and chart-table-equivalent behavior is complete for affected dashboard work.

## Gate 3 — Verification

Run this full project gate exactly once after every item in the milestone is locally
complete, not after each item.

- smallest discriminating tests pass;
- relevant suites pass;
- `npm run check:web` passes strict TypeScript, ESLint, Vitest, the production Vite
  build, and Playwright/axe in the exact qualified Chromium, Firefox, and WebKit
  payloads; the built bundle passes the D116 immutable bootstrap contract;
- artifacts reconcile;
- numerical tolerance is justified;
- random seed and semantic stream are recorded for stochastic methods; every method
  records its numerical execution profile and environment;
- every required stochastic statistic has `PRECISION_PASS`;
- FHS v2 and the direct-HS ten-session control have exact count/order/weight/source-
  session-or-block/tail-mass evidence; FHS contains no RNG, replication, or requested-
  scenario fields;
- the 1,241-block boundary proves the 13th-worst 99% VaR and 31-full-plus-2.5%-of-the-
  32nd 97.5% ES tail arithmetic, and any gap in the required latest 1,250 consecutive
  sessions makes both ten-session methods unavailable rather than shrinking the set;
- analytical delta-t matches independent covariance-scale, closed-form VaR/ES,
  portfolio-projection, and signed Euler-contribution references; its scenario,
  empirical-tail, RNG, replication, and precision fields are absent with the accepted
  not-applicable reasons;
- normal-MC alone retains market-model stochastic stream/replication/precision evidence
  and converges to analytical delta-normal under the accepted tolerance;
- ten-session evidence uses a separate overlapping-origin ledger, realization delay,
  `OVERLAP_AWARE_SEGMENTED_STATIONARY_BOOTSTRAP_10D_V1` without gap bridging, ten
  sensitivity-only staggered cohorts keyed to immutable schedule indices, separately
  sealed complete/inferential counts, and a predeclared tier keyed only to the
  inferential count;
- one-session D025 `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D` and provider-reinvested
  `STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION` have separate identities,
  ledgers, score targets, and dividend-before-terminal fixtures;
- only sealed, checksum/schema/identity-valid artifacts are consumed;
- no unexplained regression.

## Gate 4 — Independent review

Obtain exactly one independent read-only audit of the entire milestone after the one
full-suite run. Fix material implementation findings and rerun affected focused tests;
do not run a routine second full suite. Under D123, the Main Agent chooses and accepts
the smallest safe compliant remedy, records a material change only in the directly
affected authoritative source, and continues without individual owner interaction. Run
any focused re-audit required by higher-level policy automatically.

Required review package:

- original requirement;
- accepted plan;
- applicable definitions and ADRs;
- final diff;
- test output;
- statistical or runtime evidence;
- provider/license/credential, local API/security, browser/accessibility,
  deterministic-FHS/direct-HS, and overlap-aware backtest evidence when applicable;
- unverified limitations.

For pre-M1 qualification, the package must additionally contain the exact manifests
and locks, the resolution cutoff, eight-cell wheel evidence, macOS native checks,
pinned Linux CI enforcement and its disclosed local-execution limitation, Python/Node
vulnerability and license inventories, lifecycle-script and security-override
dispositions, SBOM limitations, browser build/launch evidence, and the proposed
qualification diff/commit identity.

Material findings are fixed and affected verification rerun.

## Gate 5 — Milestone acceptance

- all milestone criteria pass;
- accepted evidence is bound to the exact milestone candidate and `REQUIRE_ALL_MODELS`;
- any intentional code/design difference is recorded only in the directly affected
  authoritative source and a change-controlled difference is resolved under D123;
- exactly one checkpoint commit records the completed milestone;
- known limitations accepted by the Main Agent under D123;
- reconstructed/static-target-weight evidence is labeled and ineligible for promotion
  where required; provider data/license and local-only product limits are accepted;
- acquisition, calculation, dashboard, backtest, and report evidence reconcile without
  exposing credentials or licensed raw payloads;
- rollback or last-known-good state exists;
- the Main Agent records automatic milestone acceptance under D123, completes the next
  milestone's Foundation Entry Gate, and starts its first item only after that gate
  passes.

## Release blockers

- future-data leakage;
- unreconciled valuation;
- inconsistent signs or units;
- hidden fallback;
- stale fitted-state or covariance reuse;
- non-reproducible output;
- failed required numerical precision or convergence gate;
- analytical delta-t covariance/scale mismatch, formula mismatch, non-additive Euler
  contributions, stochastic-field leakage, or mislabeled semantic-major-v1 output;
- failed critical test;
- unresolved high-severity audit finding;
- missing data or model lineage;
- unsealed, corrupted, schema-incompatible, or identity-mismatched evidence;
- incomplete ledger or mutable forecast/evaluation evidence;
- altered/reused holdout or automated promotion;
- misleading report status or unreconciled displayed value;
- unsafe path, parser, network, credential, or private-data behavior;
- provider mixing, unapproved stale-cache use, revised-vintage contamination,
  cutoff/issue/deadline conflation, or a secret/licensed payload in browser/URL/log/
  hash/artifact/report/commit state;
- non-loopback exposure, failed Host/Origin/CSRF/CSP controls, browser financial math,
  or an unsealed/incompatible dashboard source cell;
- inaccessible core workflow or a chart without an equivalent accessible table/text
  representation;
- FHS RNG/resampling/replication/scenario-budget behavior, circular ten-session blocks,
  square-root-of-time production scaling, missing direct-HS control, or within-horizon
  rebalancing;
- pooled iid ten-session inference, a bootstrap block bridging a gap, missing cohort/
  bootstrap/denominator/evidence-tier lineage, compressed schedule indices, cash-HPL/
  total-return reconciliation or pooling, automated promotion, a success headline on
  required-ten-session `PARTIAL`, or pass/safe/accurate/proven claims;
- stale-cache consent after the earlier of three completed sessions or seven calendar
  days, ticker-derived sector classification, credential material outside the dedicated
  ephemeral setup request, calculation-ID-only result reads, or an unmet
  `RETAIL_PERFORMANCE_BUDGET_V1` hard gate;
