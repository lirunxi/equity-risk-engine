# Release Process

## Versioning

Use semantic versioning once the first public result contract is implemented.

- major: incompatible schema or convention;
- minor: backward-compatible capability;
- patch: backward-compatible correction.

The repository remains `0.x` until Release 1 acceptance.

## Release candidate

A release candidate requires:

- frozen code revision;
- frozen configuration set;
- reference data fixtures;
- dependency lock;
- complete test output;
- performance benchmark;
- generated reference report;
- model limitations;
- independent audit.

## Release checklist

1. Confirm scope and accepted decisions.
2. Run formatting, linting, and typing.
3. Run all tests.
4. Run statistical convergence suite.
5. Run reference portfolios.
6. Run a full walk-forward backtest.
7. Reconcile generated report to stored results.
8. Review risk register and known limitations.
9. Complete independent audit.
10. Tag version and archive evidence.

## Rollback

- retain prior approved package and configuration;
- never overwrite prior run artifacts;
- use immutable schema versions;
- record reason for rollback;
- rerun affected forecasts only under a new run ID.

## Hotfix

A critical calculation fix:

- receives a focused regression test;
- identifies affected versions and runs;
- does not rewrite historical artifacts;
- documents whether historical risk reports require regeneration.
