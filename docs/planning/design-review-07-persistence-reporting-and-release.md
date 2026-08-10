# Design Review 07: Persistence, Reporting, Performance, and Release

- Status: Accepted
- Owner approval: Accepted 2026-07-25
- Design-finalization items: DF-016, DF-304-DF-307
- Existing decisions addressed: D010, D021
- Accepted decision records: D066-D073
- Current implementation state: M1-001/M1-002 complete; persistence, reporting,
  performance, and release work is not started
- Design gate: Closed by `4c5e47693f6482d781bb1bbb23886044d5606b65`
- Confirmed design baseline: `b4aed678ebe3ca518fb6676eb991702894fe9047`

> **Historical record and accepted supersession notice:** This file preserves the
> owner-accepted 2026-07-25 persistence/report/release decisions. Owner-accepted
> DR-09/D087–D107 (2026-08-08) supersedes D068 where a static report is the main
> presentation, refines D071 so only governed acquisition may use the network while
> sealed calculation/report paths remain network-disabled, and requalifies D069 for exact FHS,
> the local API/dashboard, provider, accessibility, and security evidence. The
> immutable artifact and sealed-cell reconciliation controls remain. Pre-M1 dependency
> qualification passes its technical checks and mandatory independent audit; the
> dedicated commit records it. M1-001 implements shared domain primitives and M1-002
> adds only shared internal vocabulary/status policy; persistence, reporting,
> performance, and release behavior remains unstarted.

> **Accepted D117/ADR-0009 post-gate amendment (2026-08-09):** This historical review's
> Student-t scenario and benchmark assumptions are superseded for current Release 1.
> Semantic-major-v2 `STUDENT_T/ANALYTICAL_DELTA_T` produces `ANALYTICAL_RISK`, closed-
> form VaR/ES, and signed analytical Euler contributions; it prohibits RNG, scenario
> count, replication, Monte Carlo precision, scenario rows/weights/tails, and scenario
> contributions. Normal-MC validation alone retains the stochastic 100,000-scenario,
> twenty-replication path. Historical semantic-major-v1 Student-t MC artifacts remain
> readable under their original identities and are never pooled with or reinterpreted
> as v2. See [ADR-0009](../adr/0009-analytical-delta-t.md).

> **Accepted D119/ADR-0011 post-gate amendment (2026-08-10):** Every risk artifact is
> scoped below the exact closed `evaluations/<EVALUATION_METHOD>/` directory. This
> resolves the pre-M3-checkpoint collision between multiple methods sharing one model
> identity. Model/fitted identities and logical schema meanings are unchanged, and no
> legacy migration applies. See
> [ADR-0011](../adr/0011-evaluation-scoped-risk-artifact-layout.md).

## Review outcome

This package defines:

1. the immutable calculation/attempt artifact layout and publish protocol;
2. physical JSON and Parquet encodings, table names, partitioning, checksums, schema
   compatibility, and retention;
3. the self-contained HTML risk-report technology and report-to-table reconciliation;
4. the exact reference-laptop performance benchmark;
5. supported Python/platform versions and the dependency-lock workflow;
6. the Release 1 local security and privacy boundary;
7. the release-evidence, rollback, and hotfix package;
8. disposition of the offline design reference and unused nested site starter.

These decisions do not authorize application code or add a network service, dashboard,
cloud database, or live market-data provider.

## Decision 1: Artifact layout and immutable publication

### Design goals

The store must:

- distinguish deterministic calculation identity from operational attempts;
- retain failed and cancelled attempts without confusing them with completed results;
- avoid partial readers observing half-written tables;
- permit reports and audits to validate every consumed byte;
- support local paths without making those paths part of financial identity;
- never overwrite a prior attempt.

### Recommendation

Accepted D066:

> Release 1 uses a local, content-addressed artifact store rooted at an operationally
> configured path. Calculations are grouped by deterministic `calculation_id`; every
> execution has an immutable `attempt_id`. An attempt is written to same-filesystem
> staging, validated, checksummed, sealed, and atomically renamed into its final
> location. Readers consume only sealed attempts.

Canonical layout:

```text
<artifact_root>/
├── .staging/
│   └── <attempt_id>/
└── calculations/
    └── sha256-<64-lowercase-hex>/
        └── attempts/
            └── <uuidv4-lowercase>/
                ├── calculation-manifest.v1.json
                ├── attempt-manifest.v1.json
                ├── tables/
                │   ├── findings.v1/
                │   │   └── part-00000.parquet
                │   └── hpl-realization.v1/
                │       └── part-00000.parquet
                ├── models/
                │   └── <registered-model-slug>/
                │       └── <model-sha256-64-lowercase-hex>/
                │           └── evaluations/
                │               └── <EVALUATION_METHOD>/
                │                   ├── model-result.v1.json
                │                   ├── diagnostics.v1.json
                │                   └── tables/
                │                       ├── risk-summary.v1/
                │                       ├── contribution.v1/
                │                       ├── scenario-pnl.v1/
                │                       ├── tail-scenario.v1/
                │                       └── tail-scenario-position.v1/
                ├── backtest/
                │   ├── tables/
                │   │   ├── forecast.v1/
                │   │   ├── observation.v1/
                │   │   ├── summary.v1/
                │   │   ├── rolling.v1/
                │   │   ├── regime.v1/
                │   │   └── score-comparison.v1/
                │   └── promotion-evidence.v1.json
                ├── report/
                │   ├── risk-report.v1.html
                │   └── reconciliation.v1.json
                ├── checksums.sha256
                └── seal.v1.json
```

Only files applicable to the discriminated run type are present. Absent capabilities
are represented in typed result/status records, not empty placeholder files.
Every Parquet logical table is a directory named `<schema-name>.v<major>/`; its physical
files are sequential `part-NNNNN.parquet` files, including when the table has only one
part. A path ending directly in `<schema-name>.parquet` is not a Release 1 table.
The `report/` branch appears only in a separate `REPORT_RENDER` attempt; it is never
added to or updated inside the source daily-risk/backtest attempt.

### Safe path rules

- `calculation_id` must match `sha256-[0-9a-f]{64}`;
- `attempt_id` must be a canonical lowercase UUIDv4;
- model directory names come from a closed registered slug enum, never user text;
- the second model directory component is the derived public `model_id` from accepted
  D074 and must match `model-sha256-[0-9a-f]{64}`;
- portfolio IDs, tickers, source names, and file names from input never become path
  components;
- all resolved paths must remain beneath the configured artifact root;
- symlinks are forbidden inside a sealed attempt;
- absolute source paths are not persisted; manifests use logical source IDs and hashes;
- artifact-root location is operational and excluded from `calculation_id`.

### Publish transaction

1. create a new private staging directory for `attempt_id`;
2. construct the exact accepted-D040 calculation envelope as
   `calculation_identity_payload`, serialize that value alone with the identity
   canonicalization below, and derive
   `calculation_id = "sha256-" + SHA256(payload_bytes).hexdigest()`;
3. write `calculation-manifest.v1.json` and all calculation output using create-new
   semantics inside staging, then parse the manifest and independently recompute its
   ID from the nested identity payload; require the derived ID, stored ID, and
   destination calculation-directory name to match;
4. close and flush every file;
5. validate schemas, primary keys, row counts, statuses, and cross-table totals;
6. write `attempt-manifest.v1.json` with final status;
7. hash every artifact except `checksums.sha256` and `seal.v1.json`;
8. write `checksums.sha256` in lexicographic relative-path order;
9. write `seal.v1.json` containing attempt status, both manifest hashes, checksum-manifest
   hash, schema catalog, and seal version;
10. create or validate the owner-only calculation/attempt container directories; they
    contain no shared mutable manifest;
11. atomically rename staging to the final attempt directory on the same filesystem;
12. fail if the final attempt path already exists.

The same process seals `COMPLETED`, `COMPLETED_WITH_WARNINGS`, `PARTIAL`, `FAILED`, or
`CANCELLED` attempts:

- `COMPLETED` and `COMPLETED_WITH_WARNINGS` expose all successful financial results;
- `PARTIAL` is valid only under `ALLOW_PARTIAL_MODELS`; individually successful model
  results remain `AVAILABLE`, while complete-comparison outputs are
  `NOT_APPLICABLE_PARTIAL_ATTEMPT` and every reader/report displays the partial banner;
- `FAILED` and `CANCELLED` preserve diagnostics but expose no public financial result,
  even if physical diagnostic model files exist;
- `PARTIAL`, `FAILED`, and `CANCELLED` are ineligible for release, benchmark, regression,
  or promotion evidence.

`calculation-manifest.v1.json` has exactly two top-level fields:

```json
{
  "calculation_id": "sha256-<64-lowercase-hex>",
  "calculation_identity_payload": {
    "calculation_schema_version": "...",
    "run_type": "...",
    "as_of_timestamp": "...",
    "portfolio_snapshot_id": "...",
    "market_snapshot_id": "...",
    "code_source_id": "...",
    "configuration_id": "...",
    "calculation_parameters": {}
  }
}
```

The nested object is exactly the discriminated D040 envelope; every deterministic
identity input belongs inside it. The derived `calculation_id` is excluded from it, so
the hash is non-circular. For identity hashing, `payload_bytes` are the UTF-8 bytes of
that nested value serialized with lexicographically sorted object keys, contract
array order, canonical scalars, no byte-order mark, no insignificant whitespace, and
no trailing line feed. The physical manifest document follows D067 and therefore has
one trailing line feed, but its full file bytes are not the calculation-identity
preimage.

Each attempt contains its own checksummed calculation manifest. A reader first
validates the seal and checksums, enforces the exact two-field manifest shape,
reconstructs `payload_bytes`, recomputes the prefixed ID, verifies the stored ID and
calculation-directory name, and then compares canonical manifest bytes with every
sealed sibling attempt under the same calculation ID. Any mismatch is a critical
identity failure. Concurrent writers can publish different attempt IDs because no
identity-critical file is shared above the atomic attempt directory.

### Long-running backtest publication

The forecast/realization/evaluation lifecycle follows accepted D060:

- every forecast and realization is a separately sealed calculation;
- an interim `BACKTEST_EVALUATION_SNAPSHOT` may contain rows with
  `realization_status == PENDING`, but it is itself immutable and clearly interim;
- newly available realizations create a new evaluation calculation/attempt referencing
  the prior sealed children;
- `BACKTEST_EVIDENCE` is final only when every target has a terminal disposition and no
  pending row remains;
- no attempt remains unsealed while waiting for a future close, and no sealed table is
  appended or replaced.

### Checksum format

Each line is:

```text
<64-lowercase-hex><two spaces><POSIX-relative-path>
```

using SHA-256 over physical file bytes. File-byte checksums prove immutability; logical
result equivalence is tested separately because Parquet library versions can encode the
same table differently.

## Decision 2: Physical schemas, partitioning, evolution, and retention

### Common physical types

Accepted D067:

> Release 1 public artifacts use versioned JSON and Parquet schemas with explicit field
> order, primary keys, logical types, row ordering, and nullability. Schema inference is
> prohibited. JSON carries manifests and nested summaries; Parquet carries rectangular
> result tables. CSV remains ingestion-only.

Physical type rules:

| Domain value | Physical encoding |
|---|---|
| identifier or enum | UTF-8 string |
| canonical source decimal | canonical base-10 UTF-8 string |
| binary64 calculation value | Parquet `FLOAT64` or finite JSON number |
| boolean | native boolean |
| date | Parquet `DATE32`; JSON `YYYY-MM-DD` |
| instant | Parquet UTC timestamp at microsecond precision; canonical JSON RFC 3339 UTC |
| ordered list in JSON | array in contract-defined order |
| absent optional value | explicit null only when schema declares nullable; otherwise omitted in JSON |

Canonical source decimals remain strings physically in schema version 1. This preserves
the accepted arbitrary finite decimal lexical value without inventing an unapproved
precision/scale cap. Computed risk, return, parameter, and scenario values are finite
binary64.

JSON rules:

- UTF-8 without a byte-order mark;
- lexicographically sorted object keys;
- canonical scalar conventions from the result contract;
- shortest round-trip finite binary64 representation for computed JSON numbers;
- no NaN or infinity;
- no insignificant whitespace;
- one trailing line feed;
- JSON Schema validation before sealing.

Parquet rules:

- schema is supplied explicitly; inferred object columns are forbidden;
- Parquet format version 2.6 and data-page version 2.0;
- Zstandard compression level 3;
- maximum row group size 65,536 rows;
- maximum data file size 1,000,000 rows before the next sequential part;
- files use `part-00000.parquet`, `part-00001.parquet`, and so on;
- rows are sorted by the table's declared primary key before writing;
- file metadata contains `engine.schema_name`, `engine.schema_version`,
  `calculation_id`, `attempt_id`, and ordered primary-key fields;
- writer library/version and compression settings appear in the attempt manifest;
- reader behavior never depends on filesystem enumeration order.

The encoding choices are versioned physical policy. Reproducibility within the same
numerical execution profile expects identical logical rows; cross-profile comparisons
use accepted semantic tolerances and different calculation IDs rather than assuming
bitwise or byte identity.

### Release 1 table catalog

Paths below are relative to the sealed attempt. `<model-slug>` is a registered model
slug, `<model-id>` is its D074 `model-sha256-<64-lowercase-hex>` identity,
`<evaluation-method>` is the exact closed D119 method token, `<year>` is a four-digit
target year, and every terminal table directory contains
`part-00000.parquet` plus sequential parts when required.

| Logical schema | Canonical physical path | Grain and ordered primary key |
|---|---|---|
| `findings.v1` | `tables/findings.v1/part-NNNNN.parquet` | one control finding; `(finding_sequence)` |
| `hpl-realization.v1` | `tables/hpl-realization.v1/part-NNNNN.parquet` | one frozen-portfolio realization; `(target_date, portfolio_snapshot_id)` |
| `risk-summary.v1` | `models/<model-slug>/<model-id>/evaluations/<evaluation-method>/tables/risk-summary.v1/part-NNNNN.parquet` | one model/method/level; `(model_id, evaluation_method, confidence_level)` |
| `contribution.v1` | `models/<model-slug>/<model-id>/evaluations/<evaluation-method>/tables/contribution.v1/part-NNNNN.parquet` | one position, cash, or grouped contribution; `(model_id, evaluation_method, confidence_level, risk_measure, aggregation_dimension, member_id)` |
| `scenario-pnl.v1` | `models/<model-slug>/<model-id>/evaluations/<evaluation-method>/tables/scenario-pnl.v1/part-NNNNN.parquet` | one portfolio scenario; `(model_id, evaluation_method, scenario_id)` |
| `tail-scenario.v1` | `models/<model-slug>/<model-id>/evaluations/<evaluation-method>/tables/tail-scenario.v1/part-NNNNN.parquet` | one selected scenario/tail set; `(model_id, evaluation_method, confidence_level, tail_set_id, tail_rank, scenario_id)` |
| `tail-scenario-position.v1` | `models/<model-slug>/<model-id>/evaluations/<evaluation-method>/tables/tail-scenario-position.v1/part-NNNNN.parquet` | one position/cash component within a selected scenario; `(model_id, evaluation_method, confidence_level, tail_set_id, scenario_id, component_type, component_id)` |
| `backtest-forecast.v1` | `backtest/tables/forecast.v1/target_year=<year>/part-NNNNN.parquet` | one forecast/level; `(target_date, model_id, evaluation_method, confidence_level)` |
| `backtest-observation.v1` | `backtest/tables/observation.v1/target_year=<year>/part-NNNNN.parquet` | one evaluated forecast/level; `(target_date, model_id, evaluation_method, confidence_level)` |
| `backtest-summary.v1` | `backtest/tables/summary.v1/part-NNNNN.parquet` | one full-period result; `(model_id, evaluation_method, confidence_level)` |
| `backtest-rolling.v1` | `backtest/tables/rolling.v1/window_size=<sessions>/part-NNNNN.parquet` | one rolling window; `(window_size, window_end_date, model_id, evaluation_method, confidence_level)` |
| `backtest-regime.v1` | `backtest/tables/regime.v1/part-NNNNN.parquet` | one regime result; `(regime_id, model_id, evaluation_method, confidence_level)` |
| `score-comparison.v1` | `backtest/tables/score-comparison.v1/part-NNNNN.parquet` | one paired score contrast; `(candidate_model_id, candidate_method, challenger_model_id, challenger_method, score_id, confidence_level)` |

`aggregation_dimension` is non-null and equals `POSITION`, `CASH`, or a registered
snapshot classification field such as `SECTOR`. `member_id` is respectively the
`security_id`, `USD_CASH`, or the exact classification value including visible
`UNKNOWN`. This permits position, cash, and group rows without nullable primary-key
components. `component_type` is `POSITION` or `CASH`; `component_id` is the security ID
or `USD_CASH`.

`tail-scenario.v1` stores loss, original scenario weight, ES-consumed boundary weight,
selection reason, and scenario lineage. `tail-scenario-position.v1` stores the
component's signed P&L/loss and reconciles exactly to its parent scenario, enabling the
required worst-scenario position explanation without retaining every position for every
full scenario.

Required JSON documents:

| Logical schema | Canonical physical path | Purpose |
|---|---|---|
| `calculation-manifest.v1` | `calculation-manifest.v1.json` | deterministic calculation inputs and identity |
| `attempt-manifest.v1` | `attempt-manifest.v1.json` | operational execution, environment, status, and lineage |
| `model-result.v1` | `models/<model-slug>/<model-id>/evaluations/<evaluation-method>/model-result.v1.json` | capability availability and model result status |
| `diagnostics.v1` | `models/<model-slug>/<model-id>/evaluations/<evaluation-method>/diagnostics.v1.json` | typed method-specific fitted, stream, and precision diagnostics when applicable |
| `promotion-evidence.v1` | `backtest/promotion-evidence.v1.json` | locked protocol, gates, audit, and owner decision |
| `reconciliation.v1` | `report/reconciliation.v1.json` | HTML displayed-value and source-cell reconciliation |
| `seal.v1` | `seal.v1.json` | immutable package closure and checksum references |

### Partitioning

- a daily-risk attempt stores one model directory per enabled model and one D119
  evaluation directory per enabled method result;
- scenario P&L is split only by registered model, evaluation method, and sequential part
  number;
- no partition is created for portfolio, ticker, sector, security, or confidence level;
- backtest forecast and observation tables always partition by
  `target_year=YYYY/part-NNNNN.parquet`;
- rolling tables always partition by `window_size=60` and `window_size=250`;
- regime, summary, and score-comparison tables use only `part-00000.parquet` unless they
  exceed the one-million-row part limit;
- partition columns remain present in logical schemas even if the physical reader
  derives them from directory names;
- empty partitions are forbidden.

### Storage profiles

`FULL_DAILY_RISK`:

- retains all scenario portfolio P&L and weights for scenario-capable methods;
- retains requested contributions, tail scenarios, diagnostics, and summaries;
- is the default daily-risk and reference-report profile.

`BACKTEST_EVIDENCE`:

- retains immutable daily forecasts, risk metrics, boundary probabilities, numerical
  uncertainty, model diagnostics, HPL links, and evaluation rows;
- retains only configured worst/tail scenario extracts rather than every scenario for
  every historical day;
- retains sufficient seed, configuration, snapshot, and code lineage to reproduce any
  full child calculation;
- is mandatory for walk-forward archives unless an explicit full-scenario research
  profile is requested.

The storage profile is a deterministic calculation input. It changes what artifacts are
available but never changes the risk calculation itself.

### Schema source and compatibility

Versioned machine-readable schemas will live under the accepted repository root
`schemas/` and
are packaged with the Python distribution. Markdown architecture explains them but is
not a second schema implementation.

Schema versions use `MAJOR.MINOR`:

- adding an optional nullable field or new enum in a schema-defined extensible position
  increments minor;
- removing/renaming a field, making an optional field required, changing sign/unit/key,
  changing null semantics, or changing meaning increments major;
- readers reject unknown major versions;
- readers may accept a higher minor version only when all required fields and enum
  values used by that reader are understood;
- writers emit exactly one declared version;
- migrations read a sealed source and produce a new derived calculation/attempt; they
  never rewrite history.

Every report declares every source schema version and fails before rendering if a
required schema is incompatible.

### Retention

- accepted milestone, promotion, audit, benchmark, release, rollback, and reference
  evidence is retained indefinitely;
- ordinary local development attempts are retained by default;
- Release 1 performs no automatic age-, size-, or count-based deletion;
- generated caches may be deleted because they are derivable, but cache deletion is
  separate from immutable evidence deletion;
- a future `prune` command is out of scope until it has protected classes, dry-run,
  confirmation, manifest evidence, and recovery policy;
- raw licensed data are referenced by immutable IDs/hashes and are not copied into
  shareable release evidence;
- deleting local data manually can make reproduction impossible and must be disclosed
  by any later audit.

## Decision 3: Self-contained HTML risk report and reconciliation

### Technology

Accepted D068, resolving D021:

> Release 1 risk reports use Jinja2 with mandatory HTML auto-escaping and Matplotlib's
> non-interactive backend for deterministic static SVG charts. CSS, SVG, fonts,
> reconciliation metadata, and any progressive-enhancement JavaScript are embedded in
> one UTF-8 HTML file. The report loads no remote resource and runs no server.

Jinja2 and Matplotlib are material reporting dependencies and require the dependency ADR
and lock described below.

Report behavior:

- financial metrics are read from sealed JSON/Parquet artifacts;
- the reporting layer does not fit models, generate scenarios, value positions, or
  recalculate VaR/ES;
- display formatting and chart coordinates are permitted, but every financial value
  comes from an identified stored cell;
- all user/source strings are escaped before HTML insertion;
- inline SVG is generated with stable IDs, fixed dimensions, fixed fonts, and
  non-deterministic metadata disabled;
- identical `REPORT_RENDER` calculation inputs produce the same HTML and reconciliation
  bytes within one numerical execution profile;
- a report render is a separate `REPORT_RENDER` calculation/attempt and never writes
  inside the source attempt;
- report calculation identity includes the source calculation ID, source attempt ID,
  source seal/checksum hash, template/configuration hashes, reporting code-source ID,
  dependency lock, and numerical execution profile;
- the HTML displays the source calculation/attempt IDs and the report calculation ID;
  the report render's own attempt ID remains in its enclosing
  `attempt-manifest.v1.json` and `seal.v1.json` and is not embedded in the HTML;
- report failure never changes the source calculation.

This identity split makes byte determinism testable: retries of one report calculation
have different attempt IDs outside the HTML but produce identical report/reconciliation
bytes on the same numerical execution profile.

No external CDN, analytics, tracking pixel, web font, iframe, image URL, network API, or
browser storage is allowed.

### Required information architecture

The offline report contains:

1. **Identity and status banner** - source calculation/attempt IDs, report calculation
   ID, as-of, mode, status, fallback, and reconstructed/static/non-baseline labels;
2. **Executive risk comparison** - current value, model/level VaR and ES, uncertainty,
   availability, and limitations;
3. **Portfolio and reconciliation** - cash, gross/net exposure, marks, and control
   result;
4. **Contributions and concentrations** - available VaR/ES contributions and top
   positions;
5. **Worst scenarios** - loss, weight, contributing positions, and scenario lineage;
6. **Model diagnostics** - estimation sample, covariance, calibration, parameters,
   convergence, fallbacks, and precision;
7. **Backtesting** - schedule completeness, exceptions, coverage/independence, Z1/Z2,
   scores, rolling/regime views, and eligibility;
8. **Warnings and failures** - stable code, severity, scope, effect, and disposition;
9. **Lineage** - source/schema/model/config/code/lock/seed hashes;
10. **Limitations and non-regulatory statement**.

Unsupported or unavailable capabilities show the DR-01 availability state and reason;
the template never inserts a zero or blank in place of an unavailable result.

The report has:

- a left navigation sidebar and direct anchors;
- keyboard-visible focus, semantic headings/tables, and text alternatives;
- responsive and print CSS;
- meaningful content without JavaScript;
- optional small inline JavaScript only for search, collapsible detail, and navigation;
- a restrictive embedded Content Security Policy whose inline-script hash is generated
  with the report;
- no claim that a statistical non-rejection proves model correctness.

### Displayed-value reconciliation

`reconciliation.v1.json` contains one row for every displayed financial value:

```text
report_element_id
source_relative_path
source_schema_name
source_schema_version
source_primary_key
source_field
raw_value
display_value
format_policy_id
```

The renderer:

1. validates the sealed source and checksums;
2. resolves every report value through a typed source locator;
3. formats it under a versioned display policy;
4. emits the same `report_element_id` into HTML;
5. writes the reconciliation table;
6. reparses the final HTML and verifies every displayed value;
7. verifies required warnings/status banners and capability states;
8. rejects external resource dependencies and broken internal anchors;
9. hashes and seals the report attempt.

Golden report tests use only synthetic data. Visual inspection at release checks the
rendered browser output and print layout in addition to machine reconciliation.

## Decision 4: Reference-laptop performance benchmark

### Reference environment

The current owner machine establishes the Release 1 reference class:

```text
Apple MacBook Air
Apple M2, 8 CPU cores
8 GB memory
arm64 macOS
standard GIL-enabled CPython 3.13
```

No serial number, hardware UUID, user name, home path, or other device identifier is
recorded. The exact non-sensitive OS, Python patch, dependency lock, numerical-library
build, and available-memory metadata are captured at benchmark time.

### Benchmark workload

Historical accepted D069 benchmark baseline:

> The five-minute Release 1 performance criterion applies to an end-to-end, cold
> content-cache `DAILY_RISK` calculation through independent validation of its sealed
> `FULL_DAILY_RISK` artifact. It uses one deterministic synthetic 100-position
> portfolio, 1,250 aligned returns, every enabled Release 1 model, and 100,000 scenarios
> for each scenario-capable production method. `REPORT_RENDER` is a separate derived
> calculation with a separate 60-second threshold.

D117 amends the current benchmark workload without rewriting that historical record:

> The fixed `DAILY_RISK` benchmark still fits and evaluates every enabled Release 1
> family. Student-t now uses semantic-major-v2 analytical delta-t with no stochastic
> budget or scenario artifacts. Normal-MC validation alone uses 100,000 scenarios and
> twenty replications. Deterministic FHS enumerates its exact one-session rows and 1,241
> ten-session blocks, direct HS enumerates its exact 1,241 blocks, Historical Simulation
> enumerates its eligible observed rows, and both analytical families run closed-form.

The benchmark includes:

- canonical local portfolio/market snapshot loading;
- as-of selection, validation, return construction, and reconciliation;
- covariance and every model fit;
- scenario generation in fixed batches;
- cash-equity valuation;
- VaR, ES, contribution, uncertainty, and diagnostic calculation;
- `FULL_DAILY_RISK` artifact validation, checksums, and sealing.

It excludes:

- dependency installation;
- downloading or raw-provider ingestion;
- full walk-forward backtesting;
- HTML report rendering from the calculation-stage timer.

The separate report benchmark renders the accepted reference report from the sealed
daily-risk source, reparses and reconciles it, and seals the report attempt. The
combined user workflow therefore has a 360-second upper bound, while calculation and
report thresholds remain independently attributable.

Reference configuration:

- fixed accepted synthetic fixture and root seed;
- 100 positions including long, short, diversified, concentrated, and near-offsetting
  exposures;
- 1,250 complete aligned return observations;
- 100,000 scenarios for normal-MC validation only;
- analytical delta-normal and analytical delta-t plus HS under their accepted
  capability modes;
- exact deterministic FHS one-session rows and 1,241 ten-session blocks plus exact
  1,241 direct-HS ten-session blocks;
- scenario batch size 10,000 unless numerical evidence changes it;
- four deterministic worker processes;
- one numerical-library thread per worker;
- no fit cache and no prior calculation-artifact reuse;
- local SSD artifact root;
- computer connected to power, low-power mode disabled, and no known competing
  compute-heavy task.

Procedure:

1. verify a clean release-candidate commit and exact dependency lock;
2. record the non-sensitive environment manifest;
3. run one unmeasured functional warm-up to load executables and verify the fixture;
4. clear only the benchmark's explicitly named content cache and artifact target;
5. run three measured cold-content-cache calculation repetitions;
6. from one validated sealed source, run three measured report-render repetitions;
7. capture monotonic wall time, process CPU time, sampled aggregate resident memory,
   swap/pressure observations, exit state, and artifact sizes;
8. verify identical calculation/report IDs and logical/result-byte hashes where their
   identity contracts require them;
9. retain raw samples, commands, harness configuration, and a signed-off summary.

Measurement contract `REFERENCE_BENCHMARK_HARNESS_V1`:

- a pinned benchmark-only `psutil` dependency, approved and locked with the dependency
  ADR, launches the command directly and tracks the harness plus its complete descendant
  process tree;
- wall time uses `time.monotonic_ns()` from immediately before process creation through
  successful process exit and an independent seal/checksum/schema validation; Python
  startup and configuration loading are included;
- aggregate RSS is the sum of unique live process RSS values sampled every 25
  milliseconds; the threshold applies to the maximum sampled aggregate and the sampling
  limitation is disclosed;
- cumulative user/system CPU times and exit reasons are collected before each process
  is reaped;
- system swap usage and memory-pressure state are captured before launch, every second,
  and after validation; any increase in swap used, critical pressure state, OS
  out-of-memory termination, or escaped/untracked worker invalidates the repetition;
- artifact bytes are measured only after sealing; staging remnants are reported
  separately;
- the harness version, dependency lock, sampling cadence, command arguments,
  environment variables, worker/thread settings, and raw time series are retained.

Acceptance:

- every measured calculation repetition completes in at most 300 seconds;
- every measured report repetition completes in at most 60 seconds;
- calculation sampled aggregate RSS is at most 4 GiB and report sampled aggregate RSS
  is at most 1 GiB;
- no swap increase, critical memory pressure, untracked worker, or out-of-memory event
  is observed;
- results are deterministic and every applicable analytical, exact-enumeration, and
  normal-MC precision/convergence gate passes;
- scenario batching never materializes a full scenario-price cube;
- calculation plus its corresponding report complete in at most 360 seconds.

After D069 approval, the current acceptance-criteria phrase “daily run completes within
five minutes” is replaced by the two explicit calculation/report thresholds above.

If the reference machine changes, the old result remains in history. A new reference
class and threshold require an accepted decision update rather than silently replacing
the evidence.

## Decision 5: Python, platforms, dependencies, and locking

### Supported runtime

Accepted D070:

> Release 1 supports standard GIL-enabled CPython 3.11, 3.12, 3.13, and 3.14 and declares
> `requires-python = ">=3.11,<3.15"`. Python pre-releases, free-threaded builds, PyPy,
> GraalPy, and Python 3.15 are unsupported until separately qualified.

Platform status:

| Platform | Release status |
|---|---|
| macOS arm64 | Primary; reference performance and full gates |
| Linux x86_64 | Supported; full functional/statistical gates |
| macOS x86_64 | Best effort, not Release 1 acceptance evidence |
| Windows | Unsupported in Release 1 |

Every declared Python minor receives formatting/lint-independent unit, integration, and
statistical compatibility tests. Release evidence uses an exact CPython patch and
records it.

### Numerical execution identity

`NUMERICAL_EXECUTION_PROFILE_V1` is a deterministic calculation input for any
calculation that produces binary64 financial results. Its canonical hash includes:

- OS family/version and CPU architecture/model class, without serial or device IDs;
- exact CPython implementation, patch version, and build mode;
- dependency-lock hash and exact numerical-library/wheel/build identities;
- BLAS/LAPACK provider and version plus declared floating-point instruction baseline;
- fixed locale, UTC time-zone policy, floating-point mode, and one numerical-library
  thread per worker;
- deterministic execution-policy and reduction-algorithm versions.

The profile excludes host name, local paths, process IDs, timestamps, and application
worker count. Worker count remains operational because stable streams, canonical
scenario order, and deterministic ordered reductions must produce bitwise-identical
logical financial outputs for worker counts 1, 2, and 4 within one profile.

Identical deterministic inputs, seed, and numerical execution profile create the same
calculation ID and must produce bitwise-identical logical outputs regardless of worker
count. A different supported numerical profile creates a different calculation ID;
cross-profile results must satisfy versioned economic/numerical tolerances and sign,
ordering, and availability contracts, but are not claimed byte-identical.

After D070 approval, the Release 1 reproducibility criterion is refined to:

> Same snapshot, code source, configuration, seed, and numerical execution profile
> produce identical logical output; changing application worker count does not change
> that output.

### Dependency manager and lock

Use `uv` project management:

- `pyproject.toml` remains the direct dependency and build metadata source;
- one committed universal `uv.lock` is the authoritative resolution;
- `[tool.uv].required-version` pins an exact `uv` release;
- `.python-version` selects CPython 3.13 for ordinary local development;
- `.python-versions` lists 3.11, 3.12, 3.13, and 3.14 for compatibility automation;
- `uv lock --check` proves project metadata and lock agree;
- `uv sync --locked` creates the exact environment without rewriting the lock;
- release commands use `uv run --locked`;
- lock changes occur only in an explicit dependency update with tests, license review,
  and an ADR update when material;
- direct Git branch dependencies, editable third-party dependencies, prereleases, and
  unverified private indexes are forbidden;
- the exact lock hash enters code-source and calculation lineage.

The standard `pylock.toml` export may be included in a release evidence package for
tool-independent inspection. It is generated from `uv.lock` and is not a second
editable dependency truth.

### Accepted bounded runtime dependency responsibilities

Subject to one material dependency ADR before any application implementation:

| Dependency | Bounded responsibility |
|---|---|
| NumPy | arrays, linear algebra interface, `Generator`, `PCG64DXSM`, `SeedSequence` |
| SciPy | distributions, optimization, matrix/statistical reference functions |
| PyArrow | explicit Parquet schemas and I/O |
| exchange-calendars | wrapped US-equity sessions and early-close source |
| ruamel.yaml | strict YAML node parsing, duplicate-key and alias controls |
| Jinja2 | auto-escaped static report templates |
| Matplotlib | non-interactive deterministic SVG charts |

The benchmark dependency group additionally contains pinned `psutil`, used only by the
reference harness for process-tree CPU/RSS/exit sampling. It is not imported by the
runtime engine or distributed as a required application dependency.

Hatchling remains the build backend. `argparse`, `dataclasses`, `decimal`, `hashlib`,
`json`, and `csv` from the standard library cover CLI and core domain utilities.
Pandas, Pydantic, a web framework, database ORM, browser chart runtime, and cloud SDK
are not direct Release 1 dependencies unless a later accepted ADR demonstrates need.

The dependency ADR must record:

- exact accepted initial versions and bounds;
- license and maintenance evidence;
- wheel availability for required environments;
- wrapper/module boundary;
- determinism or numerical behavior affected;
- synthetic and regression verification;
- vulnerability/update procedure;
- reversal cost.

The lock was created after that ADR during pre-M1 qualification. Technical checks and
the mandatory independent audit pass, and the dedicated qualification commit records
the package. M1-001 implements shared domain primitives and M1-002 adds only shared
internal vocabulary/status policy; this decision's dependency/runtime controls remain
as accepted.

## Decision 6: Local security and privacy boundary

Accepted D071:

> Release 1 is a single-user local application operating on explicitly supplied local
> files. A calculation and report require no network access. The engine provides
> integrity, provenance, safe parsing, and private-by-default local permissions; it
> does not provide multi-user authorization, server isolation, or encryption at rest.

Required controls:

- no credential field in public configuration;
- no secrets, environment dumps, absolute home paths, or source records in logs or
  manifests;
- input paths are explicit and resolved beneath user-approved roots;
- artifact IDs never become arbitrary paths;
- create local artifact directories with owner-only permissions where supported;
- use create-new and atomic-rename semantics to resist accidental overwrite;
- reject symlinks and traversal in canonical artifact packages;
- YAML uses safe scalar/container types only and rejects tags, aliases, and duplicate
  keys;
- CSV/Parquet size, schema, type, and row-count limits fail before unbounded allocation;
- HTML auto-escapes all source strings and loads no external code/resource;
- runtime calculations never make telemetry, update, or data-provider requests;
- released fixtures and reports are synthetic or explicitly approved as shareable;
- local licensed/raw data, private portfolios, generated reports, and artifacts remain
  ignored by Git;
- error messages disclose identifiers only to the degree required for local diagnosis.

Limitations displayed in documentation:

- anyone with filesystem access permitted by the operating system may read local data;
- disk encryption and backups are the owner's operating-system responsibility;
- an HTML report can contain positions and is sensitive even though it is offline;
- moving an artifact outside the controlled local directory can expose it;
- Release 1 makes no regulatory-security or hosted-service claim.

Any future server, cloud storage, authentication, remote data provider, telemetry, or
multi-user use is a scope and threat-model change requiring security design and
independent audit.

## Decision 7: Release evidence, rollback, and hotfixes

Accepted D072:

> A Release 1 package is accepted only from one clean tagged commit, one exact
> dependency lock, one frozen configuration/fixture set, one complete backtest, one
> reference benchmark, one reconciled reference report, and one independent audit.
> Evidence is immutable and uses synthetic/shareable data.

Version mapping:

- Python package release candidate: `1.0.0rcN`;
- Git release-candidate tag: `v1.0.0-rc.N`;
- final Python package: `1.0.0`;
- final Git tag: `v1.0.0`;
- the repository remains `0.x` until Release 1 criteria pass and D110 automatic
  release-milestone acceptance is recorded.

Release evidence layout:

```text
release-evidence/
└── v1.0.0-rc.N/
    ├── release-manifest.v1.json
    ├── source-and-lock/
    ├── schema-catalog/
    ├── fixtures/
    ├── quality-gates/
    ├── statistical-evidence/
    ├── walk-forward/
    ├── benchmark/
    ├── reference-report/
    ├── audit/
    ├── limitations/
    ├── distributions/
    └── checksums.sha256
```

The manifest records:

- tag and commit;
- clean-tree proof;
- package/wheel hashes;
- `uv` and dependency-lock hashes;
- Python/platform matrix results;
- schema/config/template/fixture versions;
- test commands, exit status, duration, and result hashes;
- Monte Carlo/statistical tolerance evidence;
- complete backtest and holdout references;
- performance environment and measurements;
- report reconciliation hash;
- risk-register review;
- independent audit recommendation;
- D110/D112 decision records and Main-Agent-accepted permitted limitations.

Rollback:

- retain the prior accepted tag, wheel, lock, configuration, and evidence bundle;
- switch future calculations to the prior package only through an explicit rollback
  decision;
- never rewrite prior results or relabel their code version;
- new attempts record the rollback version and reason;
- identify calculations/reports affected by the superseded version.

Hotfix:

- reproduce the defect with a focused regression fixture;
- determine affected versions, calculations, and reports;
- create a patch version from an explicit branch;
- rerun affected gates, reference calculations, and audit scope;
- never mutate historical artifacts;
- regenerate results only as new calculation/attempt/report artifacts;
- record whether old reports must be withdrawn from use.

## Decision 8: Documentation and nested-site artifact disposition

### Evidence

At the time of the 2026-07-25 review, the worktree contained:

- `docs/equity-risk-engine-design.html`: the requested self-contained offline design
  reference;
- `engineering-docs-site/`: a separate uncommitted web-app starter with its own `.git`,
  hosting declaration, Next/React/Cloudflare stack, and installed dependencies;
- the nested starter currently occupies approximately 756 MB and has no commits.

The user requested an offline HTML file, not a hosted application. The nested starter
adds a second architecture, dependency stack, database/hosting surfaces, and generated
dependencies that are outside Release 1.

### Recommendation

Accepted D073:

> Keep `docs/equity-risk-engine-design.html` as an intentional offline documentation
> artifact and remove the entire uncommitted `engineering-docs-site/` starter after
> explicit owner approval. Do not ignore or silently retain the nested repository.

Offline reference policy:

> **Superseded for future implementation progress by owner-accepted D109
> (2026-08-09):** the offline HTML remains a non-authoritative snapshot. Routine item
> and milestone progress does not require same-change Markdown/HTML synchronization.
> Only an intentional final code/design difference updates the directly affected
> authoritative source.

- Markdown definition, architecture, engineering, planning, and ADR documents remain
  normative;
- the HTML file is a derived teaching/navigation reference and says so visibly;
- it contains no external runtime dependency;
- it displays the source design-baseline commit and design status;
- every accepted requirement, design, contract, engineering, milestone, or policy
  change that affects summarized content updates the Markdown sources and this HTML
  reference in the same bounded change;
- proposals and accepted decisions retain the same explicit status everywhere;
- automated checks verify HTML parsing, unique IDs, internal anchors, no external
  resources, local documentation links, and rendered navigation/content;
- it is committed with the accepted design baseline.

Nested starter policy:

- no file in it becomes Equity Risk Engine application architecture by accident;
- do not copy its hosting, authentication, database, framework, or package dependencies
  into this project;
- deletion is a separate, explicit, recoverability-aware action;
- if a hosted documentation portal is desired later, create and approve it as a
  separate scoped project rather than a nested untracked repository.

Acceptance of D073 does not delete the directory. The owner must separately approve
that exact destructive cleanup first.

## Accepted cross-document synchronization and activation

The accepted D066–D073 design contract is synchronized through:

- add D066-D073 to the decision log and mark D021 accepted;
- add the artifact-store, schema registry, report-render, and release-evidence flows to
  architecture;
- update calculation identity with `NUMERICAL_EXECUTION_PROFILE_V1` and refine the
  reproducibility acceptance wording;
- replace ambiguous `run_id` physical fields with explicit `calculation_id` and
  `attempt_id`;
- add `schemas/` to the repository map;
- define the table/JSON schemas and version compatibility rules;
- update reporting, security/privacy, release, rollback, and hotfix documentation;
- ADR-0003, with exact `pyproject.toml` dependency activation and `uv.lock` generation
  deliberately assigned to the post-gate/pre-M1 qualification before Milestone 1
  implementation;
- replace the ambiguous five-minute criterion with the calculation/report thresholds
  and add benchmark fixture/harness definitions;
- synchronize and commit the offline design reference;
- preserve the requirement for exact owner authorization before any nested-site removal;
- resolve DF-016 and DF-304-DF-307.

That design-document synchronization was complete for the reviewed package. Exact
dependency activation and lock generation subsequently completed their technical
checks; the mandatory independent audit returned PASS with no findings, and the
dedicated qualification commit records the package.
The owner subsequently authorized the nested-site disposition; it was completed on
2026-08-08 by removing the starter intact from the worktree and quarantining it outside
the worktree while retaining the offline HTML reference.

## Verification required by these decisions

When implementation is later authorized:

- only sealed attempts are readable;
- interrupted writes remain in staging and cannot appear complete;
- the calculation manifest is inside the atomic attempt/checksum boundary; duplicate
  attempt paths, wrong calculation-directory hashes, and sibling-manifest mismatches
  fail;
- sealed `PARTIAL` attempts expose successful individual models but never a complete
  comparison or accepted-evidence status;
- pending backtest evaluation snapshots remain immutable and later realizations create
  new derived calculations;
- checksums detect single-byte mutation;
- path traversal, symlink, unsafe identifier, and collision fixtures fail closed;
- JSON and Parquet schemas reject wrong types, duplicate keys, unsorted rows, and
  non-finite values;
- every table primary key is unique and every cross-table count reconciles;
- position/cash/group contributions and tail-scenario position details reconcile to
  portfolio totals;
- supported readers handle accepted minor versions and reject unknown majors;
- migrations create new artifacts without rewriting sources;
- report generation consumes no unsealed or incompatible source;
- every displayed financial value reconciles to an identified source cell;
- report statuses, warnings, and unavailable capabilities cannot be hidden;
- HTML is self-contained, escaped, parseable, accessible, and free of broken anchors;
- same report calculation produces the same HTML/reconciliation bytes across retry
  attempts, and the render attempt ID is not embedded;
- worker counts 1, 2, and 4 produce bitwise-identical logical results within one
  numerical execution profile;
- three reference benchmark repetitions meet time, memory, determinism, and precision
  gates with retained 25-millisecond process-tree samples;
- every declared Python/platform combination passes its required suite;
- lock checks fail when `pyproject.toml` and `uv.lock` disagree;
- calculations and reports complete with network access disabled;
- release evidence recreates the wheel, fixtures, results, and reference report;
- rollback and hotfix drills preserve prior artifacts;
- the accepted Git baseline contains no accidental nested repository or dependency
  tree.

## Current external basis

- Python's supported-version table currently lists CPython 3.11-3.14 as supported
  stable branches:
  <https://devguide.python.org/versions/>.
- `uv` documents a committed cross-platform lock, locked/frozen execution, exact
  syncing, and an enforceable `required-version`:
  <https://docs.astral.sh/uv/concepts/projects/layout/>,
  <https://docs.astral.sh/uv/concepts/projects/sync/>,
  <https://docs.astral.sh/uv/reference/settings/#required-version>.
- The standardized `pylock.toml` format is defined for reproducible Python dependency
  installation:
  <https://packaging.python.org/en/latest/specifications/pylock-toml/>.

These links justify the accepted tool strategy; the exact release lock remains a
repository artifact and never floats with an external page.

## Consequences and reversal

The artifact layout creates more small manifests and validation work, but gives every
report, retry, failure, and release a provable source. Keeping source decimals as
canonical strings sacrifices some ad hoc columnar arithmetic in exchange for exact
contract preservation.

Jinja2 plus static SVG avoids a browser application and keeps reports portable, but
charts are intentionally non-interactive beyond lightweight offline navigation.
Supporting four CPython minors increases verification cost; the upper bound prevents an
untested future interpreter from entering evidence silently.

Changing artifact paths, physical types, schema semantics, reporting technology,
benchmark workload, supported runtime, direct dependencies, or retention requires a
decision/ADR update and migration or compatibility evidence. Prior sealed artifacts and
release packages remain immutable.

## Owner acceptance

The project owner accepted DR-07 as recommended on 2026-07-25, including decisions
D066–D073. Separate authorization for the artifact disposition was later provided and
executed on 2026-08-08: `engineering-docs-site/` was removed intact from the worktree
and quarantined outside it, while `docs/equity-risk-engine-design.html` was retained.
The design-finalization gate is now closed for confirmed baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` by
`4c5e47693f6482d781bb1bbb23886044d5606b65`. Pre-M1 dependency qualification passes:
technical checks and the mandatory independent audit pass, and the dedicated
qualification commit records the package. M1-001 shared domain primitives are complete;
M1-002 first-audit fixes/local gates and focused re-audit pass; it is complete.
Persistence, reporting, performance, release, and M1-003+ work remain unstarted.
