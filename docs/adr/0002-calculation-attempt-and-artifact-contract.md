# ADR-0002: Separate calculation, attempt, and immutable artifact identity

- Status: Accepted
- Date: 2026-07-25
- Amended: 2026-08-08 by accepted DR-09
- Decisions: D039–D044 and D066–D068
- Owners: Project owner and Codex

> **Accepted DR-09 amendment (2026-08-08):** Owner approval of D087–D107 and
> ADR-0005/0006/0007 refines D039/D040/D044/D066–D068: the system
> gains a nondeterministic `MARKET_DATA_ACQUISITION` request/attempt boundary, retail
> portfolio-intent/content-addressed-snapshot lineage, horizon-discriminated financial
> result/backtest records, and an operational analysis-workflow API. Acquisition
> request/attempt IDs remain distinct from snapshot, workflow, calculation, and
> financial-attempt IDs; acquisition is not added to the deterministic run-type union.
> Dashboard/report reads must identify one exact sealed `attempt_id`; they never
> silently choose among attempts sharing a `calculation_id`. Acquisition may use the
> network only before its canonical inputs are sealed; downstream calculations and
> reports remain network-disabled. The accepted calculation/attempt split, immutable
> publication, sealed-only reads, status/failure rules, and historical artifacts remain
> unchanged.
> See [DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md),
> [ADR-0005](0005-local-retail-dashboard-and-api-boundary.md),
> [ADR-0006](0006-governed-online-eod-market-data.md),
> [ADR-0007](0007-deterministic-fhs-and-ten-session-backtesting.md), and the accepted
> contract in [`result-contract.md`](../architecture/result-contract.md).

## Context

The engine must reproduce deterministic financial results while retaining retries,
failures, cancellations, reports, migrations, and long-running backtests. A single
mutable “run” object would mix business inputs with host/time metadata, leave artifacts
open while future outcomes arrive, and let reports consume incomplete or incompatible
files.

## Decision drivers

- deterministic and independently verifiable identity;
- model-free Milestone 1 calculations without invented model/RNG fields;
- explicit statuses, failures, and partial research results;
- atomic local persistence and mutation detection;
- resumable backtests with immutable forecasts and realizations;
- reports that reconcile to stored source cells;
- compatible schema evolution without rewriting history.

## Options considered

### One mutable execution record

Simple initially, but retries and runtime metadata change identity, backtest records
must be edited, and readers can observe partial state.

### Separate calculation and attempt, but mutable shared calculation files

Separates runtime metadata but creates concurrency and recovery hazards when attempts
share a mutable manifest or result directory.

### Content-addressed calculations with immutable sealed attempts

Each deterministic calculation has one canonical identity; every execution publishes a
complete immutable package under its own attempt ID. Derived reports, migrations, and
backtest evaluations are new calculations.

## Decision

Accept the third option.

Portfolio and market snapshots are SHA-256 identities over canonical validated business
content. Source formatting and ingestion metadata remain lineage.

`calculation_id` hashes one versioned discriminated envelope. The closed run types and
their typed parameter objects are normative in
`docs/architecture/result-contract.md`. Irrelevant fields are omitted rather than
filled with sentinels. The derived ID is excluded from its own preimage.

`attempt_id` is a distinct UUIDv4 for one execution. Accepted evidence requires a clean
code source; explicitly enabled dirty development is content-addressed and labeled
`NON_BASELINE_SOURCE`. Runtime metadata never enters calculation identity.

Configuration is strict, versioned, normalized before hashing, and separates
deterministic inputs from operational settings. Findings, validation, attempt, model
result, and capability availability are distinct typed records. Model-failure policy
is exactly `REQUIRE_ALL_MODELS` or `ALLOW_PARTIAL_MODELS`; accepted evidence requires
the former.

Every attempt is written to private same-filesystem staging, schema-validated,
checksummed, sealed, and atomically published. Readers consume only sealed attempts.
No attempt path is overwritten. Completed-with-warning and explicitly allowed partial
attempts retain visible status; failed/cancelled attempts retain diagnostics but expose
no public financial result.

Backtesting is an immutable graph of protocol, forecast, HPL realization, evaluation
snapshot, and terminal evidence calculations. Reports and schema migrations are
separate derived calculations and cannot modify their source.

JSON and Parquet schemas, physical tables, primary keys, ordering, partitioning,
compatibility, report reconciliation, and retention rules are normative in the result
contract. The HTML risk report is self-contained, consumes only sealed compatible
artifacts, and reconciles every displayed financial value to a typed source cell.

## Consequences

### Positive

- identical inputs share identity while retries remain distinguishable;
- failed and partial work is auditable without being mistaken for accepted output;
- atomic publication prevents partial reads;
- backtests can resume without editing prior forecasts;
- reports, migrations, rollback, and hotfixes preserve source history;
- checksum, seal, schema, and cell reconciliation provide independent evidence.

### Negative or limiting

- more manifests, typed statuses, schemas, and validation steps;
- a retry consumes a new immutable path even when calculation content is identical;
- schema migration and report rendering require separate calculation/attempt packages;
- Release 1 intentionally has no automatic pruning.

## Verification

- row/source formatting permutations preserve snapshot IDs while business changes do
  not;
- each closed run type accepts only its typed parameters and model-free types contain
  no model/RNG sentinels;
- identical envelopes reproduce calculation IDs and separate invocations receive
  distinct attempts;
- derived IDs are never included in their own hash preimage;
- core, require-all, allowed-partial, failed, and cancelled cases produce exhaustive
  statuses and visibility;
- staging cannot be read and duplicate final paths fail;
- seal/checksum/schema/key/order/sibling-manifest corruption is detected;
- no public or physical field ambiguously aliases calculation and attempt identity;
- backtest children and evaluations remain immutable across resumption;
- reports fail on unsealed/incompatible sources and reconcile all displayed values;
- migrations create new artifacts without rewriting sources.

## Reversal plan

Prior sealed artifacts and IDs remain valid under their schema versions. Any identity
preimage, path, status, compatibility, or persistence semantic change requires a new
major schema/algorithm version and migration evidence; it cannot reinterpret or rewrite
existing packages.
