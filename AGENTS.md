# Project instructions for Codex

## Mission

Build a reproducible, explainable equity market-risk engine. Statistical sophistication must never outrun data integrity, contract clarity, or verification evidence.

## Working rules

- Read the relevant definition, architecture, and decision records before editing code.
- Work on one accepted milestone or bounded backlog item at a time.
- Do not change financial conventions implicitly. Record the change in the decision log
  or an ADR first; D110 standing authorization lets the Main Agent accept that recorded
  choice without a separate owner interaction.
- Do not add options, global assets, intraday data, regulatory capital, dashboards, or live trading unless the scope is explicitly expanded.
- Preserve frozen-position hypothetical P&L as the primary backtesting target.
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
- M1-001 creates no executable public schema and no provider, portfolio, API,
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
  reported to the owner. M1-003 is the next accepted bounded item and remains not
  started until its decision-complete plan and smallest discriminating tests are set.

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
  milestone audit. Record a change-controlled financial, public-contract, or
  architecture difference in the applicable decision log or ADR first, then accept it
  under D110 standing authorization.
- D110 is the owner's standing authorization for the Main Agent to choose and accept
  implementation plans, design-conflict resolutions, ADRs/decision entries, audit-
  finding remedies, permitted limitations, and milestone outcomes needed to complete
  the accepted roadmap. Do not pause for conversational approval. For each audit
  finding, choose the smallest compliant solution, record it when change-controlled,
  implement it, rerun affected verification, and continue.
- After a milestone checkpoint, immediately start the next accepted milestone without
  asking. Continue sequentially until the accepted roadmap is complete or an external
  blocker prevents progress.
- Standing authorization does not waive tests, audits, lineage, release blockers, or
  scope limits; automate product-runtime model promotion; authorize credentials,
  destructive/irreversible actions, or external publication; or override system-level
  approval requirements.

## Verification rules

- Add or update tests with every behavior change.
- Use synthetic distributions with known properties for statistical tests.
- Prove normal Monte Carlo convergence against analytical delta-normal VaR.
- Test future-data exclusion explicitly.
- Test scenario reproducibility.
- Test sign and quantile conventions.
- Report statistical tolerance and randomness-control choices.
- Run the smallest discriminating test first, followed by the relevant suite.

## Change control

Changes to any of the following require an Architecture Decision Record (ADR) or
decision-log entry. The Main Agent may create and accept it under D110 without separate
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
5. the Main Agent records automatic milestone acceptance under D110;
6. exactly one milestone checkpoint commit records the work;
7. no unresolved material ambiguity is hidden; and
8. the worktree contains no accidental generated artifacts.
