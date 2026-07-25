# Quality Gates

## Gate 0 — Requirement readiness

- scope is explicit;
- acceptance criteria are testable;
- conventions are settled;
- dependencies and risks are identified;
- no material ambiguity is delegated to implementation.

## Gate 1 — Design readiness

- affected module and contracts are identified;
- data lineage and failure behavior are defined;
- verification plan exists;
- ADR created if required.

## Gate 2 — Implementation completeness

- code and tests complete;
- formatting, linting, and typing pass;
- no unauthorized scope expansion;
- documentation updated.

## Gate 3 — Verification

- smallest discriminating tests pass;
- relevant suites pass;
- artifacts reconcile;
- numerical tolerance is justified;
- random seed and environment are recorded;
- no unexplained regression.

## Gate 4 — Independent review

Required review package:

- original requirement;
- accepted plan;
- applicable definitions and ADRs;
- final diff;
- test output;
- statistical or runtime evidence;
- unverified limitations.

Material findings are fixed and affected verification rerun.

## Gate 5 — Milestone acceptance

- all milestone criteria pass;
- decision and risk logs updated;
- known limitations accepted;
- rollback or last-known-good state exists;
- project owner accepts outcome.

## Release blockers

- future-data leakage;
- unreconciled valuation;
- inconsistent signs or units;
- hidden fallback;
- non-reproducible output;
- failed critical test;
- unresolved high-severity audit finding;
- missing data or model lineage;
- misleading report status.
