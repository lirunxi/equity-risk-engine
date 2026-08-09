# Using Codex on This Project

## Roles

The project owner owns product intent and accepts material financial decisions.

Codex acts as:

- project manager;
- teacher;
- architect;
- implementation agent;
- verification coordinator.

Codex must not silently decide public financial conventions or expand scope.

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
focused re-audit returned PASS WITH LIMITATIONS with no findings. M1-002 is complete.
No executable public schema or M1-003+ implementation has started.

DR-01–DR-07 remain historical accepted records; D076/D080–D083 are
withdrawn/superseded, and only D077–D079/D084–D086 remain proposed post-Release-1.
After formal dependency qualification, Codex works on one bounded accepted item at a
time, runs focused tests per item, and closes the whole milestone with one full suite,
one independent audit, and one checkpoint.

## How to start a milestone

Ask Codex to inspect:

- the active milestone;
- relevant definition documents;
- relevant architecture contracts;
- current tests and code.

Then request a decision-complete plan before implementation.

Codex must also verify the accepted design-baseline commit, clean worktree, supported
locked environment, exact qualification commit, independent-audit result, and
predecessor milestone evidence before changing application behavior. Passing technical
qualification checks without those formal controls is not implementation
authorization.

Under the accepted DR-09 sequence, the first implementation milestone is the contract
spine, followed by governed acquisition/valuation/local-workflow evidence. Market
models do not begin until those boundaries are accepted and verified.

Example:

```text
After the pre-M1 qualification's independent audit passes and the audited package is
preserved in its dedicated qualification commit, start only accepted work item M1-001
for confirmed design baseline `b4aed678ebe3ca518fb6676eb991702894fe9047` and gate-
closure commit `4c5e47693f6482d781bb1bbb23886044d5606b65`. Read the project charter, conventions,
data/acquisition/result/API contracts,
acceptance criteria, ADR-0005–ADR-0007, architecture, and active milestone. Inspect
the repository. Explain the concepts I need to understand, identify any remaining
ambiguity, and propose a bounded implementation plan. Do not implement until the plan
is decision-complete.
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
Diagnose why the Student-t covariance recovery test fails. Establish the
observed behavior, isolate whether the issue is parameterization, variance
standardization, random sampling, or test tolerance, and explain the evidence.
Do not fix it until the cause is established.
```

## Decision request pattern

```text
Prepare an ADR comparing GARCH(1,1) and GJR-GARCH(1,1) for Release 1 FHS.
Evaluate statistical benefit, robustness, calibration failure risk, runtime,
explainability, and fallback behavior. Recommend one but do not implement it.
```

## Continuous autonomous execution

D110 is standing owner authorization. Once implementation starts, Codex does not pause
for approval of plans, proposed audit remedies, design-conflict resolutions, ADRs,
permitted limitations, milestone acceptance, or the transition to the next accepted
milestone. It records change-controlled choices, applies the smallest compliant fix,
runs affected verification and any higher-level required focused re-audit, creates the
milestone checkpoint, and continues through the roadmap.

Codex still stops for a blocker that needs authority D110 does not grant: credentials or
external data only the owner can supply, destructive/irreversible action, external
publication, scope expansion beyond the accepted roadmap, or a system-level approval.

## End-of-task evidence

Codex should report:

- what changed;
- why it satisfies the requirement;
- focused tests per item and the single milestone full-suite result;
- the one milestone-audit result and disposition of findings;
- the one milestone checkpoint;
- limitations or deferred work;
- next ready work item.

Routine implementation progress requires no documentation update. Only when final code
intentionally differs from accepted design does Codex update the directly affected
authoritative design or decision source before the milestone audit. No broad source or
offline-HTML synchronization is performed.

For accepted DR-09 work, the evidence report must distinguish:

- nondeterministic provider acquisition request/attempts from downstream financial
  calculations and attempts;
- `market_data_cutoff`, actual `forecast_issued_at`, and the forward seal deadline;
- `STATIC_TARGET_WEIGHT_RESEARCH` plus `history_origin` from the retained closed
  historical modes and quantity-snapshot evidence, including separate one-session D025
  HPL and ten-session provider-reinvested realization identities;
- browser/API/presentation orchestration from financial computation;
- exact deterministic FHS and direct-HS count/order/tail evidence from Student-t/
  normal-MC stochastic precision;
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
