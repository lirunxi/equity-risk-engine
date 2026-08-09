# M1-010: Synthetic Fixture Catalog and In-Memory Fakes

- Status: **LOCALLY COMPLETE**
- Governing source: accepted Milestone 1 fixture catalog and D109
- Dependency: locally complete M1-001–M1-009 package

## Outcome and bounded interpretation

Complete the Milestone 1 evidence spine with one content-addressed, closed catalog for
all 16 accepted synthetic fixture categories and deterministic in-memory provider and
application adapters. The package composes the already implemented M1 contracts; it
does not create a live provider, socket client, credential store, cache, executable API,
browser, valuation, model, risk estimator, backtest, or report.

## Invariants

Every catalog row names safe repository-relative text fixtures, stable expected codes,
an inspectable evidence statement, and explicit `network_allowed = false` and
`synthetic_shareable = true` controls. The catalog requires every accepted category
exactly once and has a canonical content ID. A bounded evidence scanner rejects
credential-shaped values, authorization material, private absolute paths, and an
explicit licensed-raw-payload marker.

The resolver fake implements the M1-005 provider-neutral port by replaying exact
synthetic candidates. The acquisition fake consumes a finite immutable success/failure
script, preserves unique attempts and retry ordinals, retains only the accepted digests
and safe metadata, and exposes a constant zero network-call count. The application fake
stores exact immutable M1-008 workflows and accepts only append-only event/child
extensions. Replaying the same script yields the same canonical downstream content;
legitimate attempt IDs and response bytes remain separate lineage.

## Focused evidence and exclusions

Focused tests verify catalog completeness/identity, safe paths, shareability scanning,
real-socket denial, exact resolution, failure-then-success retry lineage, replay
determinism, script exhaustion, exact workflow reads, and regression rejection. The
full M1 suite, repository-wide quality gates, independent audit, and sole M1 checkpoint
follow immediately under D109.

Focused verification: 6 catalog/fake-adapter tests pass; changed-file Ruff, format,
Mypy, and diff checks pass.
