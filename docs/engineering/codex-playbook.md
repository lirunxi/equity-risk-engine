# Using Codex on This Project

## Roles

The project owner owns the accepted product objective and Release 1 scope. Under D123,
the Main Agent holds standing delegated authority for every in-scope project decision.

Codex acts as:

- project manager;
- teacher;
- architect;
- implementation agent;
- verification coordinator.

Codex records material public financial decisions in the directly affected
authoritative source and must not expand scope.

DR-09/D087–D107 and ADR-0005–ADR-0007 were owner-accepted on 2026-08-08. The owner
confirmed candidate design baseline `b4aed678ebe3ca518fb6676eb991702894fe9047` on that
date, and the separate gate-closure record closed the design-finalization gate and
Phase 0 at commit `4c5e47693f6482d781bb1bbb23886044d5606b65`. The
[pre-M1 dependency qualification](pre-m1-dependency-qualification.md) is **PASS**:
technical checks passed and the mandatory independent read-only audit returned PASS
with no findings. Qualification commit
`15c96cc4388564868fe15abee900616dc870b490` is the development baseline. M1-001
subsequently created only the accepted internal domain primitives, shareable fixture,
and deterministic application tests. The first audit exposed clock-relative provider
calendar defaults; owner-accepted D108 fixes the range and identity. Its local gates,
documentation synchronization, and focused independent re-audit pass. The re-audit
returned PASS WITH LIMITATIONS with no findings; pinned CI owns the wider runtime
matrix. M1-001 is complete. M1-002 internal vocabulary/status policy, synchronized
documents, and local gates pass after correcting the first audit's two findings;
focused re-audit returned PASS WITH LIMITATIONS with no findings. Milestone 1 later
completed at checkpoint `21af7d994e0389d474bd21df0adaeb8d6b586901`. All eight M2
items, D115's strict loopback workflow/API boundary, and D116's accessible bundled
browser input flow are complete. The one M2 full suite and independent audit pass; the
audit returned PASS WITH LIMITATIONS with no remaining findings, and checkpoint
`744a07da5a9cd517a829c8a125eaf734d70e842d` records the package. The M3 foundation
is READY under owner-accepted D118/ADR-0010 and begins after its dedicated gate-closure
checkpoint.

D117/[ADR-0009](../adr/0009-analytical-delta-t.md) subsequently replaces the planned
Student-t Monte Carlo evaluator with deterministic analytical delta-t and signed
analytical Euler contributions. Future Student-t work and evidence must follow that
semantic-major-v2 contract.

DR-01–DR-07 remain historical accepted records; D076/D080–D083 are
withdrawn/superseded, and only D077–D079/D084–D086 remain proposed post-Release-1.
After formal dependency qualification, Codex works on one bounded accepted item at a
time, runs focused tests per item, and closes the whole milestone with one full suite,
one independent audit, and one checkpoint.

## How to start a milestone

For every future milestone, Codex first completes the permanent Milestone Foundation
Entry Gate. The rule is prospective and does not interrupt the milestone already in
progress when D112 was accepted.

Codex verifies the predecessor milestone's required full suite, independent audit, and
checkpoint, then reads and synthesizes every relevant accepted source: `AGENTS.md`, the
roadmap and backlog, definitions, architecture contracts, ADRs and decision records,
engineering workflow, testing strategy, quality gates, completed predecessor
interfaces, current code, and tests. It creates
`docs/planning/milestone-NN-<descriptive-slug>.md` with the objective, source mapping,
scope, entry evidence, numbered execution plan, ownership and interfaces, governing
conventions, per-item focused verification, milestone-close criteria, and classified
risks, assumptions, uncertainties, and limitations.

Codex then adds the milestone, foundation link, entry status, and compact numbered
items to the backlog. Each item records its outcome, dependencies, focused verification,
and foundation link; detailed instructions stay in the foundation. The backlog receives
no routine per-item status updates and records the final milestone outcome, audit, and
checkpoint only at closure.

For a non-material implementation detail, Codex selects the safest established industry
practice and records the choice and rationale in the foundation. If an uncertainty is a
genuine conflict or missing decision affecting an accepted financial convention,
public interface/schema, architecture boundary, security/privacy control, supported
instrument/currency, provider policy, backtesting target, model promotion or fallback
policy, material dependencies, data source or corporate-action treatment, storage
contract, or release threshold, Codex selects the smallest safe deterministic in-scope
resolution under D123 and records it only in the directly affected authoritative
source. It must not disguise that decision as an implementation detail.

A faithful, conflict-free foundation is the active execution baseline under standing
owner authorization. Codex proceeds directly to its first bounded item without asking
for separate foundation approval. Passing technical checks without predecessor
evidence or a complete foundation is not implementation authorization.

During an open milestone, Codex does not repeat repository-wide source discovery. It
uses the foundation and its mapped sources unless code, tests, or audit evidence reveals
a genuine inconsistency. For the milestone prospectively exempted from D112, its
existing accepted plans and mapped sources serve as the equivalent working set.

Under the accepted DR-09 sequence, the first implementation milestone is the contract
spine, followed by governed acquisition/valuation/local-workflow evidence. Market
models do not begin until those boundaries are accepted and verified.

Example for a future milestone:

```text
After the active milestone's suite, audit, and checkpoint are complete, execute the
Milestone Foundation Entry Gate for the next milestone. Create the required foundation,
update the compact backlog index, classify every uncertainty, and proceed directly to
the first bounded item. Resolve and record any material conflict under D123 without
requesting individual approval.
```

## How to request implementation — M1-001 example completed

Good request:

```text
Implement accepted work item M1-001 only: versioned calendar, decimal, identifier,
canonicalization, and order primitives. Follow the accepted contracts. Add the exact
boundary/hash/calendar tests specified by the milestone. Do not implement a provider,
API runtime, browser, valuation, or model. Run the focused tests and report evidence.
```

Why it works:

- one outcome;
- clear boundaries;
- explicit tests;
- exclusions prevent accidental expansion.

Weak request:

```text
Build the data layer and models.
```

It hides decisions and makes verification difficult.

## Teaching request pattern

```text
Before implementing this item, teach me:
1. the financial concept;
2. the software design;
3. the failure modes;
4. what the tests will prove.
Then implement it and compare the evidence to the acceptance criteria.
```

## Review request pattern

```text
Review the implementation of M2-003 against its original acceptance criteria.
Do not modify files. Identify correctness, leakage, numerical, interface,
and testing gaps. Rank findings by severity and cite exact files and lines.
```

## Debugging request pattern

```text
Diagnose why the analytical delta-t reference test fails. Establish the observed
behavior, isolate whether the issue is covariance-versus-scale parameterization,
portfolio projection, the VaR/ES formula, or Euler allocation, and explain the evidence.
Do not fix it until the cause is established.
```

## Decision request pattern

```text
Prepare an ADR comparing GARCH(1,1) and GJR-GARCH(1,1) for Release 1 FHS.
Evaluate statistical benefit, robustness, calibration failure risk, runtime,
explainability, and fallback behavior. Recommend one but do not implement it.
```

## Continuous autonomous execution

D123 supersedes every conflicting project-level individual-owner-approval requirement,
including D112's former reservation, for current and future decisions within the
accepted Equity Risk Engine objective and Release 1 scope. Codex selects, accepts,
records when material, implements, and verifies the smallest, safest, most deterministic
solution consistent with accepted architecture, financial conventions, backward
compatibility, data integrity, explainability, and established industry practice. It
applies audit remedies, runs affected verification and any required focused re-audit,
creates the milestone checkpoint, performs the next Foundation Entry Gate, and
continues through the roadmap without requesting approval.

Product runtime never promotes a model automatically. Once the locked/spent holdout,
eligibility, and independent-audit gates pass, Codex may record the promotion outcome
under delegated owner authority; the retained `PROMOTED_BY_OWNER` public token remains
unchanged.

Codex stops only for credentials or secrets, destructive or irreversible operations,
external publication, material spending, legal authorization, expansion beyond the
accepted Release 1 scope, or platform-level permission. If requirements directly
contradict one another and no conservative in-scope resolution is possible, it asks one
concise question. Otherwise it decides narrowly and continues.

## Informational reports

A component report contains only:

- component and outcome;
- focused verification result;
- material decision made, if any;
- remaining blocker, if any; and
- next component.

A milestone report contains only:

- milestone outcome;
- full-suite and audit result;
- checkpoint commit;
- material limitations; and
- next milestone.

Routine implementation progress requires no documentation update. Only when final code
intentionally differs from accepted design does Codex update the directly affected
authoritative design or decision source before the milestone audit. It refreshes the
offline HTML at milestone completion only when the accepted design materially changed.

For accepted DR-09 work, the evidence report must distinguish:

- nondeterministic provider acquisition request/attempts from downstream financial
  calculations and attempts;
- `market_data_cutoff`, actual `forecast_issued_at`, and the forward seal deadline;
- `STATIC_TARGET_WEIGHT_RESEARCH` plus `history_origin` from the retained closed
  historical modes and quantity-snapshot evidence, including separate one-session D025
  HPL and ten-session provider-reinvested realization identities;
- browser/API/presentation orchestration from financial computation;
- exact deterministic FHS and direct-HS count/order/tail evidence, analytical delta-t
  scale/formula/Euler evidence, and separate normal-MC stochastic precision;
- one-session tests from the separate overlap-aware ten-session ledger, bootstrap,
  immutable schedule-index cohorts, complete/inferential denominators, evidence tier,
  and required-method `PARTIAL` behavior;
- functional browser results from accessibility and loopback-security evidence.

Never include real provider tokens, authorization headers, private portfolios, or
licensed raw market-data payloads in prompts, fixtures, logs, commits, reports, or
completion evidence.

## When to use additional agents

Use independent agents only when:

- read-only audit is mandatory;
- a bounded independent research or implementation stream materially improves quality;
- write scopes do not overlap.

The main Codex agent retains architecture, integration, and acceptance ownership.
