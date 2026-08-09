# M1-007: Calculation, Attempt, Result, Seal, and Source-Cell Contracts

- Status: **LOCALLY COMPLETE — eight focused tests and changed-file quality checks pass;
  retained for the single M1 close suite, audit, and checkpoint**
- Governing decisions: D026, D039–D043, D066–D067, D105, and D109
- Dependency: locally complete M1-006 package

## Outcome and bounded interpretation

Implement pure internal calculation/attempt/result values and a deterministic in-memory
artifact package that exercises the accepted checksum, seal, compatibility, and exact
source-cell rules. M1-007 does not publish to the filesystem and does not create public
JSON/Parquet schemas; actual staging, atomic rename, retention, and migration remain
later persistence work.

## Identity and status

`CalculationIdentity` hashes the accepted discriminated envelope and omits inapplicable
snapshot fields. Its parameters are canonicalized defensively so caller mutation cannot
change the recorded preimage. An operational attempt uses a canonical lowercase UUIDv4,
has append-only ordered status events, and may be retried only as a new attempt sharing
the calculation ID. Only attempts can be cancelled.

A result envelope exposes financial content only for completed, warning-completed, or
partial attempts. Partial content retains successful cells but makes complete comparison
`NOT_APPLICABLE_PARTIAL_ATTEMPT`; failed/cancelled attempts expose no financial payload.

## In-memory seal contract

The package contains exact canonical calculation and attempt manifests, caller-supplied
synthetic result artifacts, lexicographically ordered two-space SHA-256 checksum lines,
and a seal committing to both manifests, checksum manifest, terminal status, schema
catalog, and seal version. Readers validate all of this before exposure. Paths are
strict relative POSIX paths with no traversal. This proves contract behavior without
claiming physical atomic publication.

Schema compatibility is major-strict; a higher minor is accepted only when all consumed
fields/tokens are explicitly understood. A typed source-cell locator identifies exact
path, schema, primary key, and field. Reads require an exact attempt ID and a valid seal;
there is no calculation-ID-only selection and no source-cell hash invented in M1-007.

## Focused evidence and exclusions

Focused fixtures cover canonical identity, immutable retry/cancel, partial/failed
availability, deterministic checksums, tampering, schema compatibility, source-cell
success/mismatch, and unsafe paths. No valuation, model, risk, provider, workflow/API,
dashboard, report rendering, disk publication, or public schema is added. D109 defers
the full suite, audit, and checkpoint to M1 close.

Test-first collection failed with the expected missing-module error. The completed
focused suite passes all eight cases; changed Python files pass Ruff lint/format and
strict MyPy, and the diff has no whitespace errors.
