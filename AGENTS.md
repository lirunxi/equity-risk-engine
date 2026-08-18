# Project instructions for Codex

## Mission

Build a reproducible, explainable equity market-risk engine. Statistical sophistication must never outrun data integrity, contract clarity, or verification evidence.

## Current Release 1 completion goal

- D161 records the owner's 2026-08-16 supersession of D155 and restores the original
  Release 1 completion objective. D155 remains historical evidence for the local-MVP
  checkpoint; it no longer controls current delivery.
- Before resuming M7, complete the Release 1 Feature Integration Gap Gate against all
  accepted M1--M6 requirements. A completed engine component is not treated as an
  integrated product feature without an actual application/API/dashboard path and
  corresponding end-to-end evidence.
- Current gate state: **CLOSED**. The four bounded integration items, focused
  no-look-ahead evidence, one full-suite/remedy cycle, and real online AAPL
  browser/report journey are complete. The first independent audit returned FAIL;
  D163's atomic result, reload-recovery, and safe async-failure remedies pass affected
  focused checks. The required focused independent re-audit returned **PASS WITH
  LIMITATIONS** with no remaining findings. The single pre-M7 checkpoint containing
  this closure record is the M7 predecessor; its exact hash is reported after Git
  creates it.
- D156's one-origin demonstration is historical and must be replaced at the
  composition layer by the existing M6 multi-origin walk-forward protocol. Do not
  change or rebuild the accepted M6 financial, statistical, identity, or evidence
  framework.
- The integrated retail dashboard must expose the complete applicable current-risk,
  model/horizon, walk-forward, calibration, exclusion, data-quality, lineage,
  limitation, and reporting surfaces. Release/governance, holdout, promotion,
  compatibility, and certification machinery remains internal.
- Close the gate only after focused deterministic no-look-ahead evidence, one full
  project suite, a real online-data browser journey, and an independent read-only
  audit. Then resume the accepted M7 foundation automatically under D123.
- External provider qualification, legal/licensing authority, CI/platform cells,
  authenticated containment, version/tag identity, publication, and certification
  gates remain not passed until their exact required evidence exists. Never infer a
  pass from implementation or workflow presence.

## Working rules

- Read the relevant definition, architecture, and decision records before editing code.
- Work on one accepted milestone or bounded backlog item at a time.
- Do not change financial conventions implicitly. Record every material change in the
  directly affected authoritative source. Under D123, the Main Agent selects and
  accepts the smallest safe in-scope resolution without requesting individual owner
  approval.
- Do not add options, global assets, intraday data, regulatory capital, dashboards, or live trading unless the scope is explicitly expanded.
- Preserve frozen-position hypothetical P&L as the primary backtesting target.
- Apply D111/ADR-0008 at the retail acquisition boundary: ordinary user holdings are
  exact US-listed USD common stocks resolved by mandatory anonymous OpenFIGI v3 plus
  Tiingo catalog/metadata agreement; Tiingo alone supplies prices/actions; user
  ETFs/ETPs and user SPY fail closed; SPY is a separately pinned system benchmark.
- Apply D113/`TIINGO_CREDENTIAL_CUSTODY_V1` to every Tiingo token path: persist only
  with consent through an explicitly qualified native OS secret-store backend; expose
  session-only fallback; read only the disabled-by-default
  `EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN` development source; never echo, derive, hash,
  log, serialize, browser-persist, fixture, or claim provider verification from mere
  token presence. Tests use synthetic backends and never access a real credential.
- Apply D114/`STALE_CACHE_MAX_AGE_V1` at exact Eastern instants: completed-session
  age counts sessions after the cached session through the latest provider-finalized
  session; calendar age uses the Eastern evaluation date; consent expires exclusively
  at the earlier fourth-subsequent-session 20:15 cutoff or eighth-day midnight. Offer
  only an exact complete, valid, sealed, digest-verified, same-scope/same-provider
  snapshot after a matching failed fresh attempt, and recheck expiry at consent.
- Prevent look-ahead bias in every data query, cache, fit, and backtest.
- Keep model-specific code behind the common market-model contract.
- Keep valuation independent of scenario generation.
- Treat VaR as a positive loss number in public results.
- Store raw scenario P&L internally as signed values: gains positive, losses negative.
- Require deterministic seeds and complete calculation/attempt lineage.
- Never silently repair missing prices, invalid covariance matrices, failed calibrations, or unsupported instruments.
- Prefer explicit failures or documented approved fallbacks.

## Closed design-finalization gate

- Status: **CLOSED** by the separate gate-closure record after the project owner
  explicitly confirmed candidate design-baseline commit
  `b4aed678ebe3ca518fb6676eb991702894fe9047` on 2026-08-08.
- Finalized design package: DR-09/D087–D107 and ADR-0005–ADR-0007, together with the
  unaffected accepted controls retained in that exact baseline.
- Gate closure finalizes the design but does not by itself authorize application or
  runtime implementation. The bounded ADR-0003 pre-M1 dependency-qualification
  package is explicitly authorized to select, install, import, scan, and verify
  toolchain/runtime dependencies and to create or change only the dependency and
  toolchain manifests, version pins, and lockfiles required to record that evidence.
  It must not create application code, executable public schemas, or application tests.
- Complete, independently audit, and record that qualification package before any M1
  application code, executable public schema, or application test is created or
  changed, or before dependencies are used to implement application behavior.
- Current qualification state: **PASS**. Exact manifests, locks, versions,
  platform/wheel checks, security/license evidence, browser launch canaries, and
  pinned CI passed; the mandatory independent read-only audit returned **PASS** with
  no findings. The dedicated qualification commit records the audited package and
  becomes the next development baseline; its exact hash is reported to the owner
  after Git creates it.
- M1-001 is the completed first bounded item. Its decision-complete plan, internal domain
  primitives, shareable fixture, and deterministic application tests were created from
  qualification baseline `15c96cc4388564868fe15abee900616dc870b490`. Its first
  mandatory audit correctly rejected the provider's clock-relative calendar defaults;
  the owner accepted D108 on 2026-08-09, fixing the qualified XNYS construction domain
  at `1970-01-01` through `2100-12-31` and placing both bounds in calendar identity.
  The correction, 39-test local suite, synchronized documentation/offline reference,
  and final gates pass. The focused independent read-only re-audit returned **PASS
  WITH LIMITATIONS** with no findings; only the documented macOS/CPython 3.13 local-
  execution limitation remains assigned to pinned CI for the wider runtime matrix.
- M1-001 created no executable public schema and no provider, portfolio, API,
  dashboard, valuation, model, risk, or backtest behavior. Its exact checkpoint commits
  `696dfbbf14bb686757e9320edb45b8290373bd7e` and
  `02a7588f4df1985f96fc7e4a1a91b93a716e0a7b` were reported to the owner.
- M1-002 is the completed second bounded item. Its decision-complete plan, internal closed-token
  vocabulary, stable typed code scalars, pure status-policy functions, fixture, and
  deterministic tests exist. The first mandatory audit returned FAIL with two Medium
  findings: plain-string code enforcement and contradictory candidate-status wording.
  Both are corrected; 25 focused/64 full tests, synchronized documentation/offline
  reference, and all local gates pass. The focused independent re-audit returned **PASS
  WITH LIMITATIONS** with no findings; the limitation is the same disclosed local
  macOS/CPython 3.13 execution boundary assigned to pinned CI. M1-002 is complete and
  creates no executable public schema or M1-003+ behavior. Checkpoint commit
  `49115104898abb2258b9badb02cda79b0528d42e` records that package and has been
  reported to the owner.
- M1-003 through M1-010 subsequently completed. The single full M1 suite, independent
  milestone audit, and checkpoint `21af7d994e0389d474bd21df0adaeb8d6b586901` pass.
  All eight M2 items are complete under the D109 focused-item cadence. D115's strict
  executable loopback API/application boundary and D116's accessible bundled browser
  input flow now exist. The one M2 full suite passes; the independent audit returned
  **PASS WITH LIMITATIONS** with no remaining findings after focused remedies and
  re-audit; and checkpoint `744a07da5a9cd517a829c8a125eaf734d70e842d` records the
  package. That checkpoint itself predates all market-model and risk-result behavior.
- M3-001 through M3-008 are complete under the milestone delivery policy and accepted
  D118/ADR-0010. The owner accepted audit-discovered D119/ADR-0011 on 2026-08-10,
  placing each model evaluation beneath its own closed method namespace without
  changing model identity or financial semantics. The exactly-once full suite passed
  492 Python tests at 88% coverage, all frontend gates, Playwright 9/9, and the fixed
  million-scenario convergence evidence. The mandatory milestone audit's four High
  findings and one focused Medium schema finding were remedied with affected tests;
  its final focused re-audit returned **PASS WITH LIMITATIONS** with no findings. The
  limitations are the disclosed wider pinned-runtime and installed-wheel evidence
  boundaries. Checkpoint `c2babf913db8cc3ec05ef9f3f5b5e0b5538a4b70` is the single
  M3 milestone checkpoint.
- The M4 D112 Foundation Entry Gate verified the M3 predecessor and synthesized the
  accepted advanced-model, multi-horizon, result, testing, and release sources. The
  owner accepted D120/ADR-0012 as recommended on 2026-08-10, freezing the exact
  GJR/GARCH and Student-t numerical policies, M4 model/fitted identities, public
  schema/storage generation, tail-source concentration semantics, unsupported-horizon
  reason codes, and inherited availability behavior. The decision-complete proposal's
  focused independent re-audit returned **PASS** with no findings. The synchronized M4
  foundation is **READY**, and M4-001 is the first authorized bounded item. During
  M4-001 the owner accepted D121 on 2026-08-10, resolving D120's sole executable-schema
  conflict: `tail-scenario.v2` and `tail-scenario-position.v2` append non-null
  `fitted_model_id` as their first v2-only field, keep their primary keys unchanged,
  preserve v1 byte-for-byte, require no migration/backfill, and retain schema `2.0`.
  The owner accepted D122 on 2026-08-10 after the M4-002 entry review exposed four
  additional protected gaps. D122 freezes nullable/non-finite optimizer-attempt
  evidence, the objective-evaluation index space and termination precedence, exact
  volatility finding codes, and the deterministic rank-aware ARCH-LM calculation.
  It amends only unreleased v2 nested evidence and M4 numerical semantics, retains
  schema `2.0` and model semantic version `2.0.0`, and preserves every v1 artifact.

## Permanent delegated decision authority

- D123 replaces every project-level requirement for individual owner approval or
  disposition of a current or future Dxxx decision, ADR, design clarification, audit
  remedy, permitted limitation, foundation decision, milestone entry, milestone
  outcome, or milestone transition within the accepted Equity Risk Engine objective
  and Release 1 scope. This includes decisions previously reserved by D112. Historical
  records remain historical; their approval restrictions are no longer operative.
- For every decision, the Main Agent chooses, accepts, records when material,
  implements, and verifies the smallest, safest, most deterministic solution consistent
  with accepted architecture, financial conventions, backward compatibility, data
  integrity, explainability, and established industry practice. D122 is accepted
  exactly as recommended and remains the active M4 baseline.
- Record a material decision only in the directly affected authoritative ADR, decision
  log, architecture contract, or milestone foundation. Do not perform repository-wide
  documentation synchronization for routine implementation progress. Refresh
  `docs/equity-risk-engine-design.html` only at milestone completion and only when the
  accepted design materially changed during that milestone.
- A change-controlled decision still requires an ADR or decision-log entry, applicable
  focused tests, and the milestone suite/audit/checkpoint evidence. It does not require
  conversational approval. Product runtime must never promote a model automatically;
  after all existing evidence and audit gates pass, the Main Agent may record the
  human-governance promotion outcome under delegated owner authority without changing
  the retained public `PROMOTED_BY_OWNER` vocabulary.
- Pause only for credentials or secrets, destructive or irreversible operations,
  external publication, material spending, legal authorization, expansion beyond the
  accepted Release 1 scope, or a platform-level permission this policy cannot override.
  If requirements directly conflict and no conservative in-scope resolution is
  possible, ask one concise question. Otherwise decide narrowly and continue.
- Keep informational reports brief. A component report contains only the component and
  outcome, focused-verification result, any material decision, any remaining blocker,
  and the next component. A milestone report contains only the milestone outcome,
  full-suite and audit result, checkpoint commit, material limitations, and the next
  milestone.

## Permanent Milestone Foundation Entry Gate

- D112 established this gate prospectively. D123 preserves the gate for every future
  milestone while superseding D112's individual owner-disposition requirement. Before
  the first item of every later milestone, complete this gate.
- Confirm that the predecessor milestone's required full suite, independent audit, and
  checkpoint are complete. Then read and synthesize every relevant accepted source:
  `AGENTS.md`, the roadmap, backlog, definition documents, architecture contracts,
  ADRs, decision records, development workflow, testing strategy, quality gates,
  completed predecessor interfaces, current code, and tests.
- Create `docs/planning/milestone-NN-<descriptive-slug>.md`. It must record the
  objective and intended outcome; authoritative source/decision mapping; scope and
  non-goals; predecessor dependencies and entry evidence; numbered implementation
  items and execution order; module ownership and interface boundaries; financial,
  data, identity, lineage, security, and failure conventions; focused verification for
  every item; milestone-level full-suite, audit, and checkpoint criteria; and risks,
  assumptions, uncertainties, and residual limitations.
- Make `docs/planning/backlog.md` the authoritative compact index of accepted milestone
  work. When a foundation is created, add its milestone, foundation link, entry status,
  and numbered work items. For each item record its outcome, dependencies, focused
  verification, and foundation link. Keep detailed implementation instructions in the
  foundation, do not perform routine per-item status updates, and at milestone closure
  record only the final outcome, audit result, and checkpoint.
- Classify every uncertainty in the foundation. For a non-material implementation
  detail that changes none of the protected areas below, choose the safest established
  industry practice, record the choice and rationale, and proceed under standing
  authorization. For a genuine conflict or missing decision affecting a financial
  convention, public interface/schema, architecture boundary, security/privacy
  control, supported instrument/currency, provider policy, backtesting target, model
  promotion or fallback policy, material dependencies, data source or corporate-action
  treatment, storage contract, or release threshold, the Main Agent selects the
  smallest compliant resolution under D123, records it in the directly affected
  authoritative source, and proceeds. Never relabel a material design decision as an
  implementation detail.
- If the foundation faithfully consolidates accepted design, or conservatively resolves
  and records its material conflicts under D123, it becomes the active execution
  baseline. Update the backlog and proceed directly to the first bounded item without
  requesting separate foundation approval.
- During an open milestone, do not repeat repository-wide source discovery; use the
  foundation and its mapped sources unless code, tests, or audit evidence reveals a
  genuine inconsistency. For the milestone prospectively exempted from D112, use its
  existing accepted plans and mapped sources as the equivalent working set.

## Permanent milestone delivery policy

- This policy applies prospectively to the remaining work in the current milestone and
  to every later milestone. It supersedes per-item audit, checkpoint, full-suite,
  re-audit, and broad documentation-synchronization requirements elsewhere in the
  repository. Earlier completed-item checkpoints remain historical evidence.
- Implement one accepted bounded item at a time from the milestone and the normative
  Design & Engineering requirements. Run only that item's focused discriminating tests
  while the milestone remains open; fix the item until those tests pass.
- After every item in the milestone is implemented, run the full project suite exactly
  once, obtain exactly one independent read-only audit of the entire milestone, address
  material implementation findings with affected focused tests, and create exactly one
  milestone checkpoint commit. Do not create item-level checkpoints.
- Do not start a routine second full suite, re-audit, or review loop. If a higher-level
  audit rule requires a focused re-audit after a material fix, run it automatically.
- Routine implementation progress, tests, audit results, checkpoint hashes, and status
  do not require documentation, tracker, configuration-example, index, or
  `docs/equity-risk-engine-design.html` updates.
- If final code intentionally differs from accepted design, update only the directly
  affected authoritative design or decision record to match the code before the
  milestone audit. Resolve and record a change-controlled difference under D123 before
  implementation.
- For each audit finding, choose and apply the smallest compliant solution under D123,
  record a material decision only in the directly affected authoritative source, rerun
  affected verification, and continue.
- After a milestone checkpoint, immediately perform the next milestone's Foundation
  Entry Gate. If it passes, begin the first bounded item without asking. Continue
  sequentially until the accepted roadmap is complete or a D123 pause condition
  prevents progress.
- Standing authorization does not waive tests, audits, lineage, release blockers, or
  scope limits; automate product-runtime model promotion; authorize credentials or
  secrets, destructive/irreversible actions, external publication, material spending,
  legal authorization, Release 1 scope expansion, or platform-level permissions.

## Verification rules

- Add or update tests with every behavior change.
- Use synthetic distributions with known properties for statistical tests.
- Prove normal Monte Carlo convergence against analytical delta-normal VaR.
- Test future-data exclusion explicitly.
- Test scenario reproducibility.
- Test sign and quantile conventions.
- Report statistical tolerance and randomness-control choices.
- Run the smallest discriminating test first, followed only by the item's relevant
  focused suite while the milestone is open. Defer the full project suite to milestone
  close.

## Change control

Changes to any of the following require an Architecture Decision Record (ADR) or
decision-log entry. Under D123 the Main Agent selects, accepts, records, implements, and
verifies the smallest conservative in-scope resolution without requesting individual
owner approval:

- public schemas or interfaces;
- return, P&L, VaR, or ES conventions;
- supported instruments or currencies;
- backtesting target;
- model promotion or fallback policy;
- material dependencies;
- data source or corporate-action treatment;
- storage format;
- release acceptance thresholds.

## Definition of done

An item is locally complete when its implementation matches the accepted design and its
focused tests pass. It remains part of the open, unaudited milestone. A milestone is
complete only when:

1. every bounded item and its focused tests are complete;
2. lineage and error behavior are preserved;
3. any intentional code/design difference is recorded in the directly affected
   authoritative source;
4. the one full suite and one milestone audit are complete and material findings are
   addressed;
5. the Main Agent records automatic milestone acceptance under D123;
6. exactly one milestone checkpoint commit records the work;
7. no unresolved material ambiguity is hidden; and
8. the worktree contains no accidental generated artifacts.
