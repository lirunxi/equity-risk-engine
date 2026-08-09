# Project instructions for Codex

## Mission

Build a reproducible, explainable equity market-risk engine. Statistical sophistication must never outrun data integrity, contract clarity, or verification evidence.

## Working rules

- Read the relevant definition, architecture, and decision records before editing code.
- Work on one accepted milestone or bounded backlog item at a time.
- Do not change financial conventions implicitly. Propose a decision-log update first.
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
- Milestone 1 entry is ready, but M1-001 is **NOT IN PROGRESS** and no application
  code, executable public schema, or application test has started in the
  qualification package.
- Work on one accepted bounded M1 item at a time, starting with a decision-complete
  M1-001 plan and its smallest discriminating tests.

## Cross-document synchronization rule

- Every owner-approved requirement change and every accepted design, contract,
  behavior, interface, convention, milestone, or policy change must be propagated in
  the same bounded change across every affected project artifact.
- The impact scan must include, as applicable: `README.md`, `AGENTS.md`, the definition
  pack, architecture documents, ADRs and decision log, planning documents, engineering
  workflow/testing/quality/release guidance, configuration examples, repository maps,
  acceptance criteria, risk register, and documentation index.
- `docs/equity-risk-engine-design.html` is a mandatory synchronized Design &
  Engineering Reference. Update it whenever any source content it summarizes changes;
  keep its status labels, terminology, interfaces, diagrams, navigation, and decision
  state consistent with the Markdown sources.
- A proposal must be labeled as proposed everywhere it appears. Once the owner accepts
  it, update the authoritative documents, derived reference HTML, trackers, and
  decision records together; do not leave mixed proposed/accepted states.
- Before declaring the change complete, verify affected links and anchors, decision
  identifiers and statuses, terminology, examples, interfaces, and rendered HTML.
  If synchronization cannot be completed, report the inconsistency as a blocker and
  do not claim the task is done.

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

Changes to any of the following require an Architecture Decision Record (ADR) or decision-log entry:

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

A task is complete only when:

1. implementation matches an accepted requirement;
2. tests demonstrate the intended behavior;
3. lineage and error behavior are preserved;
4. relevant documentation is updated;
5. no unresolved material ambiguity is hidden;
6. the worktree contains no accidental generated artifacts.
