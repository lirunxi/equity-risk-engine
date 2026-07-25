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

## How to start a milestone

Ask Codex to inspect:

- the active milestone;
- relevant definition documents;
- relevant architecture contracts;
- current tests and code.

Then request a decision-complete plan before implementation.

Example:

```text
Start Milestone 1. Read the project charter, conventions, data contract,
acceptance criteria, architecture, and active milestone. Inspect the repository.
Explain the concepts I need to understand, identify any remaining ambiguity,
and propose a bounded implementation plan. Do not implement until the plan is
decision-complete.
```

## How to request implementation

Good request:

```text
Implement work item M1-001 only: immutable position and portfolio snapshot
objects. Follow the accepted data contract. Add unit tests for long and short
positions, duplicate security IDs, inconsistent as-of timestamps, unsupported
currency, and non-positive prices. Do not implement file ingestion or models.
Run the focused tests and report evidence.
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

## End-of-task evidence

Codex should report:

- what changed;
- why it satisfies the requirement;
- tests and direct inspection performed;
- limitations or deferred work;
- next ready work item.

## When to use additional agents

Use independent agents only when:

- read-only audit is mandatory;
- a bounded independent research or implementation stream materially improves quality;
- write scopes do not overlap.

The main Codex agent retains architecture, integration, and acceptance ownership.
