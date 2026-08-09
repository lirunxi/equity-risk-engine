# Design Review 03: Identity, Controls, and Interfaces

- Status: Accepted
- Owner approval: Accepted 2026-07-25
- Design-finalization items: DF-006, DF-009, DF-010, DF-011, DF-012
- Accepted decision records: D039–D044
- Current implementation state: M1-001/M1-002 complete; later snapshot, calculation,
  workflow, and API records are not started
- Design gate: Closed by `4c5e47693f6482d781bb1bbb23886044d5606b65`
- Confirmed design baseline: `b4aed678ebe3ca518fb6676eb991702894fe9047`

> **Historical record and accepted Release 1 overlay:** This file preserves the
> owner-accepted 2026-07-25 identity, control, and CLI decisions. Owner-accepted
> DR-09/D087–D107 (2026-08-08) supersedes D044 only where it makes CLI the primary
> surface, extends the retained controls with nondeterministic acquisition
> request/attempt and workflow identities distinct from financial calculation/attempt
> identities, and makes the versioned loopback API/dashboard the primary adapter.
> Pre-M1 dependency qualification passes its technical checks and mandatory
> independent audit; qualification commit `15c96cc4388564868fe15abee900616dc870b490`
> records it. M1-001 implements the shared identity primitives; M1-002 adds exact
> internal status/finding/error tokens and pure policy. The snapshot, calculation,
> workflow/API, and complete typed record contracts remain unstarted.

## Review outcome

This package defines:

1. canonical portfolio and market snapshot identity;
2. calculation identity for model-free and model-driven runs;
3. execution-attempt identity and source lineage;
4. typed findings, statuses, failures, and fallbacks;
5. whole-run behavior when one model fails;
6. the configuration contract;
7. CLI command semantics, output discipline, and exit codes.

These are public and cross-module contracts. Approval requires a result-contract ADR
before implementation.

## Decision 1: Snapshot identity

### Problem

Milestone 1 requires repeatable portfolio and market snapshot hashes, but the current
canonicalization rules are defined only for the broader calculation identity.

### Options

#### Option A — Random snapshot identifiers

Easy operationally, but identical immutable data cannot be recognized reliably and
lineage depends on a database record.

#### Option B — Content-addressed identity

Each canonical snapshot has a schema-versioned SHA-256 identity derived only from its
deterministic business content.

#### Option C — Source-file hash

Simple, but harmless CSV row order, quoting, or whitespace changes would create
different business identities.

### Recommendation

Accept **Option B**.

Accepted D039:

> Portfolio and market snapshots are content-addressed. Their IDs are SHA-256 hashes
> of schema-versioned canonical UTF-8 JSON built from validated business content.
> Source-file bytes and ingestion-attempt metadata are lineage fields, not business
> snapshot identity.

### Portfolio snapshot payload

Required deterministic payload:

```text
schema_version
portfolio_id
as_of_timestamp
base_currency
cash_balance
snapshot_source
positions[]
```

Canonical position ordering:

1. `security_id`;
2. no secondary key is needed because duplicate security IDs are invalid.

Every required position field participates in the hash. Optional fields participate
when present according to the schema's explicit null/omission rule. Descriptive ticker
changes therefore create a new snapshot because the immutable snapshot content changed,
even though ticker is not the security key.

### Market snapshot payload

Required deterministic payload:

```text
schema_version
as_of_timestamp
historical_mode
calendar_id
calendar_version
price_observations[]
corporate_actions[]
source_vintages[]
selection_policy_version
```

Canonical price ordering:

1. `security_id`;
2. `trading_date`;
3. `available_at`;
4. `source_revision_id`.

Canonical corporate-action ordering:

1. `security_id`;
2. `effective_timestamp`;
3. `sequence_number`;
4. `corporate_action_id`;
5. `source_revision_id`.

The hash covers the exact selected records, not only a provider-supplied vintage label.
Replacing any selected value creates a different snapshot identity.

### Source lineage retained outside identity

- original file name and byte hash;
- ingestion attempt ID and timestamp;
- host/runtime;
- validation execution events;
- local path, which must not enter deterministic identity.

## Decision 2: Calculation identity by run type

### Problem

The current calculation payload assumes models, RNG, seed, and scenario count.
Milestone 1 includes model-free validation, valuation, return, and lineage calculations.

### Options

#### Option A — Fill irrelevant fields with sentinel values

Creates invented model and random-stream semantics.

#### Option B — One discriminated calculation envelope

Common deterministic inputs are shared; each versioned `run_type` owns a typed
calculation-parameters payload.

#### Option C — Separate unrelated identity algorithms

Works locally but makes lineage and schema evolution harder to reason about.

### Recommendation

Accept **Option B**.

Accepted D040:

> `calculation_id` is the SHA-256 hash of one canonical, discriminated calculation
> envelope. The envelope contains common deterministic inputs and a versioned
> run-type-specific parameter object. Irrelevant fields are omitted by schema; they are
> never populated with sentinels or operational timestamps.

Common envelope:

```json
{
  "calculation_schema_version": "...",
  "run_type": "...",
  "as_of_timestamp": "...",
  "portfolio_snapshot_id": "...",
  "market_snapshot_id": "...",
  "code_source_id": "...",
  "configuration_id": "...",
  "calculation_parameters": {}
}
```

Closed Release 1 run types:

| Run type | Purpose | Required calculation parameters |
|---|---|---|
| `DATA_VALIDATION` | Validate and select canonical data | validation-policy version, required controls |
| `FOUNDATION_VALUATION` | Current/scenario/HPL reference calculations | valuation-policy version, scenario fixture identity when applicable |
| `DAILY_RISK` | One as-of model run | enabled model family/method versions, estimator configuration, RNG/seed/count where applicable |
| `MODEL_VALIDATION` | Synthetic convergence and statistical validation | fixture ID/hash, candidate model IDs, validation-suite/policy versions, RNG/seed/count profile |
| `BACKTEST_PROTOCOL` | Lock a walk-forward experiment before execution | target-session schedule/hash, portfolio mode, candidate set, calibration/cache/scoring policies, seeds, holdout policy/state |
| `BACKTEST_FORECAST` | Issue one immutable forecast child | protocol calculation ID, forecast/target sessions, exact input snapshots, candidate model IDs, semantic stream identities |
| `HPL_REALIZATION` | Realize one frozen-position hypothetical P&L target | target session, frozen portfolio snapshot, prior/target raw-close market snapshots, corporate-action IDs/hashes, valuation-policy version |
| `BACKTEST_EVALUATION_SNAPSHOT` | Join a cutoff-bounded immutable ledger snapshot | protocol calculation ID, ordered forecast IDs, ordered realization IDs or disposition hashes, evaluation cutoff, metric-policy versions |
| `BACKTEST_EVIDENCE` | Seal terminal holdout and promotion evidence | terminal evaluation-snapshot ID, locked holdout state, gate-policy versions, evidence configuration |
| `REPORT_RENDER` | Deterministic rendering from stored results | source attempt ID and seal hash, report schema/template/display-policy versions |
| `SCHEMA_MIGRATION` | Derive a new schema version without rewriting history | source attempt ID and seal hash, ordered source/target schema versions, migration algorithm/version |

The former generic `BACKTEST` label is not a Release 1 value; the five explicit
backtest lifecycle types above prevent a mutable long-running job from sharing one
identity. `DAILY_RISK` is the only daily-risk enum value.

Rules:

- a report render has its own calculation identity but never changes its source risk
  calculation;
- deterministic analytical models omit RNG fields;
- scenario methods include generator name/version, seed derivation, and scenario count;
- arrays use contract-defined stable ordering;
- identical deterministic inputs produce the same calculation ID across attempts.

## Decision 3: Code-source and attempt identity

### Code-source options

#### Option A — Commit SHA only

Clear for clean repositories but cannot identify deliberate development runs from
uncommitted code.

#### Option B — Source-tree content identity

Hash the exact relevant source tree and metadata; record Git state separately.

#### Option C — Permit unidentified dirty source

Convenient but violates complete lineage.

### Recommendation

Use clean commits for accepted evidence and a content hash for explicitly labeled
development runs.

Accepted D041:

> Accepted milestone, backtest, regression, benchmark, and release evidence must run
> from a clean Git commit. A local development calculation may run from dirty source
> only when explicitly enabled; it records the Git commit, dirty flag, diff hash, and a
> canonical source-tree content hash and is labeled `NON_BASELINE_SOURCE`.

Code-source identity includes:

- package source files;
- project configuration and build metadata;
- schema and template files that affect deterministic output;
- exact dependency-lock identity once runtime dependencies exist.

It excludes:

- `.git` internals other than recorded commit identity;
- caches, virtual environments, generated results, and local data;
- timestamps and local file paths.

Attempt identity:

- `attempt_id` is a UUIDv4 generated for every operational execution;
- separate attempts may share one calculation ID;
- start/end timestamps, host, runtime, status transitions, and operational events belong
  only to the attempt;
- physical result tables use `attempt_id`, not an ambiguous `run_id`;
- user-facing text may call an attempt a “run,” but public fields remain explicit.

CLI consequence:

- replace `risk-engine report --run-id RUN_ID` with
  `risk-engine report --attempt-id ATTEMPT_ID`.

Lookup by calculation ID may list matching attempts but must not silently choose one.

## Decision 4: Typed findings and statuses

### Problem

`ERROR`, `WARNING`, and `INFO` exist, but there are no stable codes, scopes, stages,
status machines, or deterministic rules for representing unavailable and failed
outputs.

### Recommendation

Accepted D042:

> Controls, calculation failures, operational events, fallback use, and result
> availability are separate typed records. Stable codes—not free-form messages—drive
> program behavior and report reconciliation.

### Control finding

Required fields:

| Field | Meaning |
|---|---|
| `finding_code` | stable uppercase versioned code |
| `severity` | `INFO`, `WARNING`, or `ERROR` |
| `stage` | ingestion, selection, validation, valuation, fit, simulation, risk, backtest, persistence, or report |
| `scope` | dataset, record, portfolio, security, model, calculation, or attempt |
| `entity_ids` | typed affected identifiers |
| `message` | human-readable explanation |
| `context` | schema-valid non-sensitive values |
| `policy_version` | rule version producing the finding |
| `disposition` | unresolved, accepted limitation, corrected by new vintage, or not applicable |
| `diagnostic_reference` | optional immutable artifact reference |

Free-form messages may improve readability but never determine control flow.

### Status types

`ValidationStatus`:

- `PASSED`;
- `PASSED_WITH_WARNINGS`;
- `FAILED`.

`AttemptStatus`:

- `CREATED`;
- `RUNNING`;
- `COMPLETED`;
- `COMPLETED_WITH_WARNINGS`;
- `PARTIAL`;
- `FAILED`;
- `CANCELLED`.

`ModelResultStatus`:

- `COMPLETED`;
- `COMPLETED_WITH_WARNINGS`;
- `FAILED`;
- `NOT_REQUESTED`.

`ResultAvailability` remains the accepted DR-01 decision:

- `AVAILABLE`;
- `NOT_APPLICABLE`;
- `NOT_REQUESTED`;
- `FAILED`.

Rules:

- only an attempt may be `CANCELLED`;
- an error in a core control produces `FAILED`, not `PARTIAL`;
- `PARTIAL` requires at least one successful and one failed requested model after the
  deterministic core succeeded;
- a completed result cannot contain unresolved error-severity findings;
- warnings remain visible in every consuming report;
- status transitions are append-only operational events.

### Failure and fallback record

Required fields:

```text
failure_code
stage
model_id (when applicable)
original_diagnostic_reference
fallback_applied
fallback_policy_id
fallback_target
approval_decision_id
result_effect
```

A fallback is unavailable unless its exact policy and approval decision are present.
Failed calibration never reuses stale parameters.

## Decision 5: Whole-run model-failure policy

### Options

#### Option A — Always fail fast

Strong completeness but discards useful successful challenger evidence.

#### Option B — Always allow partial results

Useful for research but unsafe for release claims and may normalize chronic failures.

#### Option C — Explicit policy with context restrictions

Allow partial research results while requiring complete enabled-model success for
accepted evidence and release workflows.

### Recommendation

Accept **Option C**.

Accepted D043:

> Model-failure handling is an explicit calculation input with two allowed policies:
> `REQUIRE_ALL_MODELS` and `ALLOW_PARTIAL_MODELS`. Release, promotion, regression,
> benchmark, and production-validation calculations require `REQUIRE_ALL_MODELS`.
> Research/development calculations may explicitly choose `ALLOW_PARTIAL_MODELS`.

Behavior:

| Condition | Outcome |
|---|---|
| Core data, domain, valuation, or lineage error | Attempt `FAILED`; no model starts or no later model continues |
| One model fails under `REQUIRE_ALL_MODELS` | Attempt `FAILED`; successful model artifacts remain diagnostic and are not presented as a complete comparison |
| One model fails under `ALLOW_PARTIAL_MODELS` | Attempt `PARTIAL`; successful results persist; failed model and missing comparison remain prominent |
| Approved fallback succeeds | Model result carries warning and fallback record; eligibility follows the specific fallback policy |
| Report render fails | Source calculation remains unchanged; report attempt `FAILED` |

Backtesting:

- a failed forecast remains an immutable forecast record;
- partial-policy use cannot silently remove that date;
- effective sample size and missing/failed counts are mandatory;
- promotion evidence cannot use partial-policy output unless a later decision explicitly
  defines an accepted treatment.

## Decision 6: Configuration contract

### Principles

- configuration is validated before calculation identity is constructed;
- material values never come from hidden environment defaults;
- unknown or duplicate keys fail;
- normalized configuration is immutable and hashed;
- operational settings are separated from deterministic calculation settings.

### Recommendation

Accepted D044:

> Release 1 uses a versioned, strict configuration schema. Public configuration files
> contain all deterministic financial, data, model, failure, and output choices.
> Unknown keys, duplicate keys, invalid enum spelling, ambiguous numeric forms, and
> missing required fields are errors.

Top-level groups:

```yaml
schema_version: "1.0"
project: {}
data: {}
portfolio: {}
risk: {}
simulation: {}
backtest: {}
models: {}
failure_policy: {}
outputs: {}
operations: {}
```

Separation:

| Group | Calculation identity? | Examples |
|---|---|---|
| `project` | Yes | base currency, timezone, calendar |
| `data` | Yes | historical mode, validation-policy versions |
| `portfolio` | Yes | snapshot/mark reconciliation policy |
| `risk` | Yes | horizon, levels, return/P&L conventions |
| `simulation` | Yes when used | RNG, seed policy, count, batch size when numerically relevant |
| `backtest` | Yes when used | dates, calibration and scoring policies |
| `models` | Yes | enabled families and parameters |
| `failure_policy` | Yes | all-model versus partial behavior, approved fallback policies |
| `outputs` | Yes when result content changes | schema and requested result capabilities |
| `operations` | No | local artifact root, logging verbosity, worker count when deterministic |

Precedence:

1. versioned configuration file;
2. explicit CLI selectors allowed by that command;
3. no environment-variable override for deterministic fields.

CLI selectors such as as-of date and portfolio path are normalized into the calculation
request and identity. Environment variables may supply non-deterministic operational
paths or credentials only; credentials never enter configuration output, hashes, logs,
or manifests.

Numeric and YAML rules:

- confidence levels and deterministic decimal configuration values are parsed from
  exact lexical decimals;
- YAML implicit dates and implementation-specific tags are forbidden;
- anchors/aliases are rejected in the public configuration to keep the source
  inspectable;
- arrays preserve semantic order only when the schema says order matters;
- default values exist only when documented by the versioned schema;
- financial conventions marked required have no silent default.

The schema technology and parsing dependency are implementation choices subject to the
dependency policy; the behavior above is the contract.

## CLI contract

The CLI is an orchestration and evidence surface. It contains no financial or
statistical logic.

### Accepted CLI target commands

```text
risk-engine validate-data --config CONFIG
risk-engine run --config CONFIG --as-of YYYY-MM-DD --portfolio PORTFOLIO
risk-engine backtest --config CONFIG --start YYYY-MM-DD --end YYYY-MM-DD
risk-engine report --config CONFIG --attempt-id ATTEMPT_ID
```

Command behavior:

#### `validate-data`

- loads and validates configuration;
- ingests the configured local portfolio, prices, and corporate actions;
- applies selection/quality rules for the configured request boundary;
- writes immutable validation and snapshot artifacts;
- never fits a model or calculates risk.

#### `run`

- resolves and validates immutable snapshots;
- reconciles current portfolio value;
- executes enabled model capabilities;
- persists attempt, model, result, and manifest records;
- does not overwrite any prior attempt.

#### `backtest`

- enumerates the requested US-equity forecast sessions;
- creates immutable daily forecast attempts or resumable references;
- never changes previously completed forecast results;
- records missing and failed forecast dates explicitly;
- calculates evaluation summaries only from declared eligible records.

#### `report`

- reads one exact stored attempt and compatible result schemas;
- performs no market-model fit, scenario generation, valuation, or risk recalculation;
- creates a separate deterministic report-render attempt;
- fails on incompatible or unreconciled source schemas.

### Standard streams

- standard output emits one small machine-readable JSON command result;
- human-readable progress and diagnostics go to standard error;
- persisted artifacts contain the full evidence;
- no command emits credentials, private raw rows, or uncontrolled stack traces.

Minimum command-result fields:

```text
command_schema_version
command
status
attempt_id
calculation_id
artifact_manifest_location
finding_counts
```

Fields that do not apply use the versioned command-result availability contract rather
than ambiguous empty strings.

### Exit codes

| Code | Meaning |
|---:|---|
| `0` | completed successfully, with or without warning-severity findings |
| `2` | command usage or configuration error |
| `3` | core data, domain, valuation, lineage, or control failure |
| `4` | partial model result under an explicitly allowed partial policy |
| `5` | model/calculation failure |
| `6` | persistence or report-reconciliation failure |
| `70` | unexpected internal software error |
| `130` | user cancellation/interrupt |

Exit-code meaning is stable within a CLI major version.

### Idempotency and resumption

- identical deterministic inputs create the same calculation ID;
- every invocation creates a distinct attempt ID unless the command is an explicit
  backtest-resume operation;
- writes use an attempt-scoped staging location and publish a completed manifest only
  after required artifacts reconcile;
- no invocation overwrites an existing completed attempt;
- a backtest resume references completed forecast attempts by calculation ID and starts
  new attempts only for absent or explicitly retried failed calculations;
- retrying a failed calculation never mutates the failed attempt.

## Accepted cross-document synchronization

The accepted D039–D044 contract is synchronized through:

- add D039–D044 to the decision log;
- create a calculation/attempt/result contract ADR;
- update snapshot, calculation, attempt, status, finding, and fallback schemas;
- update `README.md` CLI targets to use explicit configuration and attempt identity;
- replace ambiguous public `run_id` fields with `attempt_id`;
- update the example configuration to the strict top-level schema;
- update the system failure strategy and backtesting missing-forecast rules;
- update testing strategy with canonicalization, status-transition, CLI, and
  partial-result fixtures;
- update the offline design reference;
- resolve DF-006, DF-009, DF-010, DF-012, and the remaining portion of DF-011.

All design-document synchronization items above are complete in the current worktree.
Executable schemas, CLI behavior, and test evidence remain gated implementation work.

## Verification required by these decisions

When implementation is later authorized:

- row order and source-file formatting do not change snapshot identity;
- any business-value change changes the relevant snapshot identity;
- model-free M1 calculations contain no invented model/RNG fields;
- identical calculations and separate attempts reproduce identity rules;
- accepted evidence rejects dirty source while explicitly labeled development runs
  retain complete content lineage;
- status transitions and findings pass exhaustive fixtures;
- core failures, required-all failures, and partial-policy failures produce distinct
  statuses and exit codes;
- unknown/duplicate configuration keys and hidden deterministic overrides fail;
- CLI stdout validates against its schema and reports never recalculate risk;
- retries and backtest resumption preserve prior immutable attempts.

## Consequences and reversal

These recommendations make interfaces more explicit before implementation, which adds
schema work but prevents later ambiguity across CLI, artifacts, reports, and audits.

Changing identity payloads later requires a new schema version; prior IDs and artifacts
remain valid under their original version. Additional CLI commands or status values may
be added compatibly only when older consumers can distinguish them safely.

## Owner acceptance

The project owner accepted DR-03 as recommended on 2026-07-25, including decisions
D039–D044. This acceptance authorizes synchronization of the design documents; it does
not by itself authorize application implementation. The design gate was later closed
on 2026-08-08 for confirmed baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` by
`4c5e47693f6482d781bb1bbb23886044d5606b65`; independent dependency audit and the
qualification commit still precede implementation.
