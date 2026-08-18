# Calculation, Attempt, Artifact, and Result Contract

> **Accepted baseline:** The main body preserves the D001–D075 contract where DR-09
> does not replace or refine it. The final section is the owner-approved DR-09
> major-version contract accepted 2026-08-08. **Design-finalization gate: CLOSED** on
> 2026-08-08 against the owner-confirmed exact baseline
> `b4aed678ebe3ca518fb6676eb991702894fe9047`. Dependency prerequisites are formally
> qualified: technical checks and the mandatory independent audit pass, and the
> dedicated qualification commit records the package. M1-001 implements and tests the
> canonical scalar/JSON/SHA-256/order primitives described below. M1-002 implements the
> accepted internal closed-token vocabulary and pure validation/attempt/model-
> availability precedence policy. Neither item activates a snapshot, calculation,
> attempt, artifact, or public schema contract; those executable records remain
> deferred to their accepted later items.
> **Accepted D117/ADR-0009 amendment (2026-08-09):** Semantic-major-2 Student-t is an
> analytical result. It persists formula/fit/contribution evidence and no scenario,
> tail, RNG, replication, or Monte Carlo precision rows. Historical semantic-major-v1
> artifacts retain their original schema and are never relabeled or pooled as v2.

## Purpose

Release 1 separates deterministic business identity, operational execution, model
identity, persisted results, and derived reports. Identical deterministic inputs share
one `calculation_id`; every execution receives a new `attempt_id`; no completed,
failed, partial, cancelled, backtest, migration, or report artifact is mutated.

## Canonical values and JSON

Content identities use canonical UTF-8 JSON:

- lexicographically sorted object keys and no insignificant whitespace;
- arrays in contract-defined semantic order;
- canonical source decimals as minimal non-exponent base-10 strings, removing trailing
  fractional zeros and normalizing negative zero to `"0"`;
- finite computed binary64 JSON values in shortest round-trip representation;
- timestamps normalized to UTC RFC 3339 with exactly six fractional digits and `Z`;
- dates as `YYYY-MM-DD` and enums as exact versioned uppercase strings;
- explicit JSON `null` only where the schema declares a present nullable field;
- omission only where the schema declares a field absent-and-omittable;
- no byte-order mark.

Unordered business collections become arrays sorted by stable IDs. Floating-point
calculation outputs never enter their own calculation identity. Configuration numbers
enter identity through validated lexical decimals. Identity preimages have no trailing
line feed; physical canonical JSON documents have exactly one.

## Snapshot identity

Portfolio and market snapshots are content-addressed SHA-256 identities over validated,
schema-versioned business content, not source-file formatting.

The portfolio payload contains, in order-independent object form:

```text
schema_version
portfolio_id
as_of_timestamp
base_currency
cash_balance
snapshot_source
positions[]
```

Positions are sorted by `security_id`; duplicate IDs are invalid. Every required field
and each schema-declared present optional field participates.

The market payload contains:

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

Prices sort by `(security_id, trading_date, available_at, source_revision_id)`.
Corporate actions sort by `(security_id, effective_timestamp, sequence_number,
corporate_action_id, source_revision_id)`. The selected records themselves, not only a
vintage label, enter identity.

Original file name/byte hash, ingestion attempt/time, host/runtime, validation events,
and local path are lineage outside business identity. Reformatting or row reordering
does not change an ID; any selected business-value change does.

## Calculation identity

`calculation_id` is `sha256-<64-lowercase-hex>`, derived from exactly one discriminated
canonical envelope:

```json
{
  "as_of_timestamp": "...",
  "calculation_parameters": {},
  "calculation_schema_version": "...",
  "code_source_id": "...",
  "configuration_id": "...",
  "market_snapshot_id": "...",
  "portfolio_snapshot_id": "...",
  "run_type": "..."
}
```

The schema declares when a snapshot ID is required or omitted. Irrelevant model, RNG,
scenario, portfolio, or market fields are omitted, never filled with sentinel values.
Every deterministic input, including the numerical execution profile for binary64
financial output, belongs in the envelope or its referenced content-addressed object.

Closed Release 1 run types are:

| Run type | Purpose | Required typed parameters |
|---|---|---|
| `DATA_VALIDATION` | Validate/select canonical data | validation-policy version and required controls |
| `FOUNDATION_VALUATION` | Current/scenario/HPL reference calculation | valuation-policy version and scenario-fixture identity when applicable |
| `DAILY_RISK` | One as-of risk calculation | model/method IDs, estimator configuration, and RNG/seed/count only where applicable |
| `MODEL_VALIDATION` | Synthetic/statistical validation | fixture hash, candidate model IDs, suite/policy versions, RNG/seed/count profile |
| `BACKTEST_PROTOCOL` | Lock walk-forward experiment | schedule/hash, portfolio mode, candidate set, calibration/cache/scoring policies, seeds, holdout state |
| `BACKTEST_FORECAST` | Seal one forecast child | protocol ID, forecast/target sessions, exact snapshots, candidate model IDs, semantic streams |
| `HPL_REALIZATION` | Seal frozen-position HPL | target session, frozen portfolio, prior/target raw-close snapshots, corporate actions, valuation policy |
| `BACKTEST_EVALUATION_SNAPSHOT` | Join a cutoff-bounded ledger | protocol ID, ordered forecast/realization or disposition IDs, cutoff, metric policies |
| `BACKTEST_EVIDENCE` | Seal terminal promotion evidence | terminal evaluation ID, locked holdout state, gate policies, evidence configuration |
| `REPORT_RENDER` | Render from sealed results | source attempt/seal, source calculation, template/display policy, reporting code/profile |
| `SCHEMA_MIGRATION` | Derive a new schema version | source attempt/seal, source/target schema versions, migration algorithm |

There is no generic backtest run type. `DAILY_RISK` is the only daily-risk value.
Analytical methods omit RNG; stochastic methods include generator/version, semantic
stream derivation, root seed, total count, and precision profile. Identical envelopes
produce the same calculation ID across attempts.

`calculation-manifest.v1.json` has exactly:

```json
{
  "calculation_id": "sha256-<64-lowercase-hex>",
  "calculation_identity_payload": {}
}
```

The nested payload is the exact envelope. The derived ID is excluded from its preimage.
Readers hash the nested canonical value and require the derived ID, stored ID, and
calculation-directory name to agree.

## Code source, numerical profile, and execution attempt

Accepted milestone, backtest, regression, benchmark, promotion, and release evidence
must come from a clean Git commit. Explicitly enabled dirty-source development records
the commit, dirty flag, diff hash, canonical relevant-source-tree hash, and label
`NON_BASELINE_SOURCE`.

`code_source_id` covers package source, build/project metadata, schemas/templates that
affect deterministic output, and the dependency-lock identity. It excludes caches,
virtual environments, generated results/data, local paths, and timestamps.

`NUMERICAL_EXECUTION_PROFILE_V1` enters every identity producing binary64 financial
output. It identifies exact CPython/build, supported OS/architecture class, dependency
lock and numerical builds, BLAS/LAPACK provider, floating-point instruction baseline,
locale/UTC/floating-point mode, one numerical-library thread per worker, and
deterministic reduction/execution-policy versions. It excludes hostname, local paths,
process IDs, timestamps, and application worker count. Worker counts 1, 2, and 4 must
produce identical logical financial output within one profile; different profiles get
different calculation IDs and compare under semantic tolerances.

`attempt_id` is a canonical lowercase UUIDv4 generated for each operational execution.
Start/end timestamps, host, duration, runtime environment, status transitions, and
operational events belong only to the attempt. Physical tables use `attempt_id`
explicitly. Lookup by calculation may list matching attempts but never silently choose
one.

## Typed findings, statuses, and failure records

`ControlFinding` contains:

```text
finding_code
severity: INFO | WARNING | ERROR
stage
scope
entity_ids
message
context
policy_version
disposition
diagnostic_reference?
```

Stages include ingestion, selection, validation, valuation, fit, simulation, risk,
backtest, persistence, and report. Scopes include dataset, record, portfolio, security,
model, calculation, and attempt. `disposition` is `UNRESOLVED`,
`ACCEPTED_LIMITATION`, `CORRECTED_BY_NEW_VINTAGE`, or `NOT_APPLICABLE`. Messages never
control behavior.

Closed status values:

- `ValidationStatus`: `PASSED`, `PASSED_WITH_WARNINGS`, `FAILED`;
- `AttemptStatus`: `CREATED`, `RUNNING`, `COMPLETED`,
  `COMPLETED_WITH_WARNINGS`, `PARTIAL`, `FAILED`, `CANCELLED`;
- `ModelResultStatus`: `COMPLETED`, `COMPLETED_WITH_WARNINGS`, `FAILED`,
  `NOT_REQUESTED`;
- `ResultAvailability`: `AVAILABLE`, `NOT_APPLICABLE`, `NOT_REQUESTED`, `FAILED`.

Only an attempt can be `CANCELLED`. A core-control error is `FAILED`, never `PARTIAL`.
`PARTIAL` requires a successful deterministic core plus at least one successful and one
failed requested model under `ALLOW_PARTIAL_MODELS`. Completed results cannot retain
unresolved error findings. Status transitions are append-only attempt events.

A failure/fallback record contains:

```text
failure_code
stage
model_id?
original_diagnostic_reference
fallback_applied
fallback_policy_id
fallback_target
approval_decision_id
result_effect
```

Only `REQUIRE_ALL_MODELS` and `ALLOW_PARTIAL_MODELS` are valid calculation policies.
Release, promotion, regression, benchmark, and production validation require
`REQUIRE_ALL_MODELS`. Research may explicitly choose partial. Core failure always
fails. A model failure under require-all fails the attempt; diagnostic successes are
not a complete comparison. Partial research persists successful results and prominently
marks missing comparisons. Failed calibration never reuses stale state. An approved
fallback carries warnings and its eligibility follows the exact fallback policy.

## Strict configuration and command result

Public configuration is versioned and contains top-level `project`, `data`,
`portfolio`, `risk`, `simulation`, `backtest`, `models`, `failure_policy`, `outputs`,
and `operations` groups. It is validated before identity construction. Unknown or
duplicate keys, invalid enum spelling, YAML implicit dates/tags, anchors/aliases,
ambiguous numbers, and absent required financial choices fail.

All deterministic choices are in normalized immutable configuration or explicit
command selectors normalized into the request. Environment variables may provide only
operational paths or credentials; credentials never appear in output, hashes, logs, or
manifests. `operations` does not enter identity unless evidence proves an operational
choice changes output, in which case it is reclassified.

The CLI orchestrates and contains no financial/statistical logic. Its exact Release 1
surface is:

```text
risk-engine validate-data --config CONFIG
risk-engine run --config CONFIG --as-of YYYY-MM-DD --portfolio PORTFOLIO
risk-engine backtest --config CONFIG --start YYYY-MM-DD --end YYYY-MM-DD
risk-engine report --config CONFIG --attempt-id ATTEMPT_ID
```

`validate-data` cannot fit or calculate risk. `report` reads one exact sealed attempt
and cannot fit, simulate, value, or recalculate risk. Standard output emits one small
schema-valid JSON result; diagnostics go to standard error. Minimum fields are command
schema/version, command, status,
`attempt_id`, `calculation_id`, artifact-manifest location, and finding counts.
Stable exit meanings are success `0`, usage/config `2`, core failure `3`, allowed
partial `4`, model/calculation failure `5`, persistence/report failure `6`, unexpected
internal error `70`, and cancellation `130`.

Each invocation creates a distinct attempt except an explicit resume operation.
Retries never mutate a failed attempt. Backtest resume validates completed children by
calculation ID and seal before reuse.

## Immutable artifact publication

The local operational artifact root is excluded from calculation identity. Canonical
layout is:

```text
<artifact_root>/
├── .staging/<attempt_id>/
└── calculations/sha256-<64-lowercase-hex>/attempts/<attempt_id>/
    ├── calculation-manifest.v1.json
    ├── attempt-manifest.v1.json
    ├── tables/
    ├── models/<registered-model-slug>/<model_id>/
    │   └── evaluations/<EVALUATION_METHOD>/
    │       ├── model-result.v1.json
    │       ├── diagnostics.v1.json       # when applicable
    │       └── tables/                   # capability-applicable tables only
    ├── backtest/
    ├── report/
    ├── checksums.sha256
    └── seal.v1.json
```

IDs must match their closed patterns; user-controlled portfolio/ticker/source values
never become path components. Paths must resolve beneath the root and symlinks are
forbidden in sealed attempts. Model paths include the closed slug, derived `model_id`,
and exact closed `evaluation_method` token under `evaluations/`. Only
run-type/capability-applicable branches exist. The report branch exists only in a
separate `REPORT_RENDER` attempt. D119/ADR-0011 is the sole M3 v1 layout; no unscoped
model-result alias is valid.

Publication:

1. create a private same-filesystem staging directory for a new attempt;
2. derive and independently validate the calculation manifest and destination;
3. create output without overwriting;
4. flush and close files;
5. validate schemas, primary keys, row order/counts, statuses, and reconciliations;
6. write the final attempt manifest;
7. SHA-256 hash every artifact except checksum/seal documents;
8. write `checksums.sha256` in lexicographic POSIX-relative-path order;
9. write the seal with attempt status, both manifest hashes, checksum-manifest hash,
   schema catalog, and seal version;
10. atomically rename staging to the final attempt path and fail if it exists.

Readers consume only sealed attempts and validate the seal, every checksum, manifest
identity, destination, and schema before exposing results. Sibling attempts under one
calculation must contain byte-identical canonical calculation manifests.

Completed and completed-with-warning attempts expose valid results. A partial attempt
exposes individual successes but marks complete comparison
`NOT_APPLICABLE_PARTIAL_ATTEMPT`. Failed/cancelled attempts preserve diagnostics but
expose no public financial result. Partial, failed, and cancelled attempts are
ineligible for accepted evidence.

Checksum lines contain `<64-lowercase-hex><two spaces><POSIX-relative-path>`.

## Physical schema and table contract

Public artifacts use versioned JSON for manifests/nested summaries and Parquet for
rectangular tables. CSV is ingestion-only. Schema inference is prohibited.

Canonical source decimals remain strings. Computed values are finite binary64. Dates
are Parquet `DATE32`/JSON dates; instants are UTC microsecond timestamps/canonical
JSON; identifiers/enums are strings. Parquet uses explicit schema, format 2.6,
data-page 2.0, Zstandard level 3, row groups no larger than 65,536, and at most
1,000,000 rows per sequential `part-NNNNN.parquet`. Rows sort by declared primary key.
Metadata includes schema name/version, calculation/attempt IDs, and primary-key fields.

Canonical logical tables and ordered keys are:

| Table | Relative path | Ordered primary key |
|---|---|---|
| findings | `tables/findings.v1/part-NNNNN.parquet` | `finding_sequence` |
| HPL realization | `tables/hpl-realization.v1/part-NNNNN.parquet` | target date, portfolio snapshot |
| risk summary | `models/<slug>/<model_id>/evaluations/<evaluation-method>/tables/risk-summary.v1/part-NNNNN.parquet` | model, method, confidence |
| contribution | `models/<slug>/<model_id>/evaluations/<evaluation-method>/tables/contribution.v1/part-NNNNN.parquet` | model, method, confidence, measure, dimension, member |
| scenario P&L | `models/<slug>/<model_id>/evaluations/<evaluation-method>/tables/scenario-pnl.v1/part-NNNNN.parquet` | model, method, scenario |
| tail scenario | `models/<slug>/<model_id>/evaluations/<evaluation-method>/tables/tail-scenario.v1/part-NNNNN.parquet` | model, method, confidence, tail set, rank, scenario |
| tail position | `models/<slug>/<model_id>/evaluations/<evaluation-method>/tables/tail-scenario-position.v1/part-NNNNN.parquet` | model, method, confidence, tail set, scenario, component type/ID |
| forecast | `backtest/tables/forecast.v1/target_year=<year>/part-NNNNN.parquet` | target date, model, method, confidence |
| observation | `backtest/tables/observation.v1/target_year=<year>/part-NNNNN.parquet` | target date, model, method, confidence |
| backtest summary | `backtest/tables/summary.v1/part-NNNNN.parquet` | model, method, confidence |
| rolling | `backtest/tables/rolling.v1/window_size=<sessions>/part-NNNNN.parquet` | window, end date, model, method, confidence |
| regime | `backtest/tables/regime.v1/part-NNNNN.parquet` | regime, model, method, confidence |
| score comparison | `backtest/tables/score-comparison.v1/part-NNNNN.parquet` | candidate model/method, challenger model/method, score, confidence |

Contribution dimensions are non-null `POSITION`, `CASH`, or a registered snapshot
classification; members are security ID, `USD_CASH`, or exact classification including
`UNKNOWN`. Tail tables retain original weight, ES-consumed boundary weight, selection
reason, lineage, and additive component P&L/loss.

Required JSON includes calculation/attempt manifests, model result, diagnostics,
promotion evidence, report reconciliation, and seal. Backtest forecast/observation
always partitions by target year; rolling always partitions by 60 and 250 sessions.
Empty partitions are forbidden.

`FULL_DAILY_RISK` retains all applicable scenario portfolio P&L/weights plus requested
capability-supported contributions/tails/diagnostics; for analytical delta-t that means
analytical risk, Euler contributions, and fit/formula diagnostics without scenario or
tail tables. `BACKTEST_EVIDENCE` retains forecasts, uncertainty,
diagnostics, HPL/evaluation links, and configured tail extracts, with full reproduction
lineage. Storage profile enters calculation identity but cannot change the risk value.

## Model and risk results

Every enabled `(model_id, evaluation_method)` has one
`models/<slug>/<model_id>/evaluations/<evaluation-method>/model-result.v1.json` record
with model status and an availability envelope for every schema-defined capability.
The reader derives that exact path from the record, rejects a mismatch or duplicate
pair, and requires every model/table calculation and attempt identity to equal the
validated sealed package. Failed or cancelled attempts may preserve non-financial
diagnostics but cannot contain or expose a model-result or model table.

Scenario market output is valued downstream into rows containing calculation/attempt,
model/method/scenario IDs, explicit weight, portfolio value, signed gain-positive P&L,
loss, USD currency, and `USD_ABSOLUTE` amount unit. Asset-level or position-level data
is stored only under the declared profile.

`STUDENT_T/ANALYTICAL_DELTA_T` instead persists one analytical model result, risk-summary
rows, fitted-`nu`/covariance/portfolio-scale/formula diagnostics, and
`ANALYTICAL_EULER` contribution rows. It persists no Student-t scenario-P&L,
tail-scenario, tail-position, random-stream, scenario-count, replication, or Monte Carlo
precision row. Capability envelopes use the exact analytical reason codes in the
market-model contract. A retained legacy scenario-contribution field uses
`ANALYTICAL_METHOD_HAS_NO_SCENARIO_CONTRIBUTIONS`; empty tables and silent nulls cannot
represent unavailability.

Each risk-summary row identifies:

- current portfolio value, gross/net exposure, currency, and unit;
- model ID, evaluation method, confidence, horizon, algorithm/formula IDs;
- raw/public VaR and ES plus applicable analytical or empirical boundary/tail
  diagnostics;
- analytical flag or total scenario count, according to capability;
- effective tail mass/count only for empirical/scenario methods;
- precision point/replication estimates, SE, interval, tolerances, and status only for
  Monte Carlo methods;
- contribution/tail availability;
- typed status, findings, fallback, and complete lineage.

The exact VaR, ES, analytical, covariance, weight, contribution, RNG, and precision
rules are normative in the market-model contract. Persistence cannot recompute or
reinterpret them.

For `NORMAL_MONTE_CARLO_VALIDATION`, the evaluation root also contains
`diagnostics.v1.json`. It retains the canonical stream-plan preimage/ID, all twenty
semantic stream reconstruction records, exact replication allocation and probability
evidence, scenario/valued-scenario lineage, gross exposure, and all five complete
replicated-precision records. The risk-summary rows retain the corresponding point,
replication, interval, tolerance, and status fields. Writers and readers reconcile
these records with each other and independently rederive streams and precision
evidence; an availability claim without complete valid evidence fails closed.

## Immutable backtest derivation graph

Backtesting uses:

```text
BACKTEST_PROTOCOL
  -> sealed BACKTEST_FORECAST children
  -> sealed HPL_REALIZATION children
  -> immutable BACKTEST_EVALUATION_SNAPSHOT(s)
  -> terminal BACKTEST_EVIDENCE
```

No attempt remains open waiting for a future close. Later realizations produce a new
evaluation snapshot. Final evidence requires every scheduled target to have a terminal
disposition and no pending realization.

The protocol selects exactly one portfolio mode:

- `HISTORICAL_SNAPSHOT_SCHEDULE` requires one eligible immutable snapshot at every
  forecast session and is the only mode eligible for strict production validation or
  held-out promotion;
- `STATIC_QUANTITY_RESEARCH` reuses declared quantities/classifications/cash, creates a
  newly marked content-addressed snapshot on every forecast date, always displays
  `STATIC_PORTFOLIO_RESEARCH`, and is promotion-ineligible.

Accepted-evidence calibration frequency is `EVERY_FORECAST_SESSION`. A fit cache may
reuse state only when a content-addressed key proves equality of model/method/version,
code/dependency/configuration, forecast time, ordered factors, exact dates/returns,
window/quality policy, historical mode, and source vintages. There is no “latest
successful” lookup.

The observation ledger retains every expected target. Its minimum identity is protocol
calculation ID, target/forecast sessions, forecast as-of timestamp, portfolio/market
snapshot IDs, model ID, evaluation method, and confidence. Forecast status is
`AVAILABLE`, `FAILED`, or `CANCELLED`; realization is `AVAILABLE`, `PENDING`, or
`FAILED`; evaluation disposition is `INCLUDED` or `NOT_EVALUABLE`. It also retains
reason codes, forecast attempt ID, realization artifact ID, and contiguous expected
schedule index.

The initial reason namespace is:

```text
PORTFOLIO_SNAPSHOT_MISSING
PORTFOLIO_SNAPSHOT_INELIGIBLE
MARKET_SNAPSHOT_FAILED
INSUFFICIENT_ALIGNED_HISTORY
MODEL_CALIBRATION_FAILED
MODEL_FALLBACK_INELIGIBLE
SCENARIO_GENERATION_FAILED
RISK_METRIC_FAILED
REALIZED_CLOSE_MISSING
CORPORATE_ACTION_RECONCILIATION_FAILED
HYPOTHETICAL_PNL_FAILED
ATTEMPT_CANCELLED
```

Every level reports scheduled, forecast/realization available, included, failure-by-code,
pending, effective common/model samples, longest contiguous segment, and gap counts.
Missing rows break adjacency and rolling windows; they are never bridged or removed
from schedule counts. Paired comparisons use an explicit common valid set. Promotion
evidence requires complete common observations.

Backtest records retain raw forecast quantiles, boundary probabilities/randomization
lineage, HPL, exception indicators, coverage/independence diagnostics, VaR/ES scores,
bootstrap uncertainty, rolling/regime views, eligibility, holdout state, and human
promotion decision. Statistical non-rejection is never represented as model proof.

Evidence class is `DESCRIPTIVE_ONLY` for 1–249 common observations,
`RESEARCH_INFERENCE_LIMITED_POWER` for 250–999, and
`PROMOTION_SAMPLE_ELIGIBLE` at 1,000 or more. Inference requires at least 250 complete
consecutive observations; promotion requires at least 1,000 complete consecutive
common target sessions, with 1,250 targeted.

Holdout state is append-only `DRAFT -> LOCKED -> OPENED -> SPENT`. Candidate
families/configurations, dates, modes, failure/cache/calibration policies,
seeds/scenario/precision settings, metrics/gates, tables, and allowed decisions are
hashed before `LOCKED`. Reading results opens the holdout; it becomes spent regardless
of outcome. Post-opening tuning is exploratory and cannot be relabeled held-out.

Closed candidate states are:

```text
NOT_EVALUATED
INELIGIBLE_CONTROL_FAILURE
INELIGIBLE_EVIDENCE_MODE
INSUFFICIENT_EVIDENCE
EVIDENCE_ELIGIBLE_WITH_MATERIAL_CONCERNS
ELIGIBLE_FOR_OWNER_REVIEW
PROMOTED_BY_OWNER
RETAINED_CHALLENGER
REJECTED_BY_OWNER
```

Automated logic may determine evidence/screen states but never promotes a model.
Promotion requires clean source, locked-before-open protocol, strict point-in-time
data, historical snapshot schedule, require-all policy, complete sample, no unresolved
core/model/numerical failure or ineligible fallback, every required capability and
precision gate, and an independent audit with no unresolved critical/high finding.
The Main Agent's human-governance decision under D123 delegated owner authority records
selected model/method/version, protocol/evidence IDs, gate table, limitations,
challenger comparison, audit, rationale, expiry/review trigger, and rollback model. The
retained public owner-review/promotion tokens remain unchanged for backward
compatibility.

## Deterministic report derivation

A risk report is a separate `REPORT_RENDER` calculation consuming exactly one sealed,
compatible source attempt. It never fits, simulates, values, or recalculates risk and
never writes into the source.

Report identity includes source calculation/attempt/seal/checksum, template/display
configuration, reporting code source, dependency lock, and numerical profile. The
self-contained UTF-8 HTML uses auto-escaped templates, deterministic embedded SVG/CSS,
no remote resource or server, and stable direct anchors. It displays source
calculation/attempt and report calculation IDs; its own attempt ID remains in the
enclosing manifests so retries of one calculation can produce identical HTML bytes.

`reconciliation.v1.json` records for each displayed financial value:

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

Rendering validates the source seal/checksums/schema, resolves typed source cells,
formats under a versioned policy, emits matching HTML element IDs, reparses and
reconciles every value, checks required statuses/warnings/availability, rejects
external resources and broken anchors, then seals its own attempt. Failure leaves the
source unchanged.

## Schema evolution, migration, and retention

Schemas use `MAJOR.MINOR`. Compatible optional additions or schema-declared extensible
enums increment minor. Field removal/rename, optional-to-required, sign/unit/key/null
or semantic changes increment major. Readers reject unknown majors and accept a higher
minor only when all consumed fields/enums are understood. Writers emit one version.

Migration is a new `SCHEMA_MIGRATION` calculation/attempt reading a sealed source; it
never rewrites history. Reports declare every source schema version.

The Student-t evaluation-method/output/contribution change is semantic-major. The first
executable schema admits `ANALYTICAL_DELTA_T` and `ANALYTICAL_EULER` under the new
model identity and rejects `STUDENT_T_MONTE_CARLO` for new Release 1 requests. A reader
may retain explicit legacy decoding for historical semantic-major-v1 artifacts, but no
migration may manufacture analytical exposure/formula evidence, discard stochastic
lineage, or pool v1 forecasts with v2 evidence.

Accepted milestone, promotion, audit, benchmark, release, rollback, and reference
evidence is retained indefinitely. Release 1 performs no automatic pruning. Derivable
caches are not immutable evidence. Licensed/private input bytes remain outside
shareable release packages and are referenced by IDs/hashes.

## Accepted DR-09 retail, acquisition, horizon, and workflow contract

The owner approved DR-09 / D087–D107 on 2026-08-08. This section replaces only conflicting
Release 1 portfolio-input, acquisition, FHS-horizon, dashboard-read, and backtest
contract portions above. Accepted calculation/attempt separation, canonical identity,
signed gain-positive P&L, positive public loss VaR/ES, immutable publication,
sealed-only reads, typed failure behavior, and report-cell reconciliation remain.
Historical accepted artifacts keep their declared schema and semantic versions.

### Accepted retail intent and snapshot identity

`RETAIL_WEIGHT_PORTFOLIO_V1` is a versioned portfolio intent, not a claim about owned
tax lots. Its canonical business content contains:

After one-time Tiingo setup, this intent is the only ordinary analysis input. Anonymous
OpenFIGI v3 supplies required identity/taxonomy evidence; price, history, action, and
the separately pinned SPY benchmark rows arrive from Tiingo through the governed online
acquisition boundary. The ordinary dashboard has no market-data upload or manual-price
field.

```text
intent_schema_version
base_currency = USD
portfolio_amount                 positive finite canonical base-10 decimal
holdings[]                       sorted by resolved security_id after resolution
  user_ticker                    lineage, not durable security identity
  security_id
  provider_resolution_id
  weight                         positive canonical decimal fraction
  allocation_amount              exact portfolio_amount * weight
```

`portfolio_amount` has at most 18 significant digits and no more than two fractional
digits. There are 1–100 distinct supported holdings; canonical weights are in `(0,1]`
with at most 12 fractional and 18 significant digits and sum exactly to `1` after
decimal normalization. Ticker input is 1–20 ASCII letters/digits plus dot or hyphen,
is case-normalized for lookup, and retains visible provider-symbol translation in its
resolution record. The intent/snapshot identity
commits to the exact amount, weights, resolution-policy version, sealed provider
resolution records, and supported instrument/currency decisions. It never silently
normalizes weights, infers cash, aggregates duplicates, guesses a listing, or claims
actual share quantities, historical trades, cash, cost basis, or realized performance.

Under D111/ADR-0008 the retail boundary admits only an exact active US-listed USD
common stock for which OpenFIGI v3 and Tiingo catalog/metadata agree. ADRs/depositary
receipts, closed-end funds, ETNs, preferreds, mutual funds, ETFs/ETPs, derivatives,
OTC securities, missing FIGIs, and missing, ambiguous, or inconsistent taxonomy fail.
SPY is admitted only through the separately pinned system-benchmark path; generic
internal ETF types do not authorize a user ETF holding.

Ticker input is retained for audit/display but never substitutes for `security_id`.
Each provider-resolution record identifies the Tiingo symbol; OpenFIGI FIGI,
composite-FIGI, and share-class FIGI; exchange, currency, instrument type, active
state, name, and effective interval; and two ordered source-evidence records with
source/schema version, retrieval time, and response digest. The aggregate resolution
digest canonically commits to both rows and `security_id` derives from the composite
FIGI. Ambiguous, inconsistent, inactive, unsupported, or discontinuous resolution
fails before a portfolio snapshot can seal. Different entered aliases that resolve to
the same `security_id` fail as a duplicate and are never silently aggregated.

For dashboard backtests, portfolio mode is `STATIC_TARGET_WEIGHT_RESEARCH`: every
forecast origin creates a hypothetical starting allocation from the same input amount
and weights, permits no user-directed trade or cross-holding rebalancing through that
origin's horizon, and resets only at the next origin.
Current risk uses the entered allocation dollars. Historical realization derives exact
rational synthetic units from allocation/raw-close at each origin for the accepted
primary one-session `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D`, applying raw closes plus
explicit eligible splits/dividends under D025; missing/ambiguous action lineage fails
closed. Ten-session diagnostics instead seal
`STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION` from origin/terminal
provider adjusted-close gross relatives and disclose within-security distribution
reinvestment. The identities and ledgers may not be reconciled, pooled, or relabeled.
Results must say that they reconstruct today's mix, not actual historical holdings or
performance. The accepted immutable
quantity-snapshot/raw-close/corporate-action HPL schedule remains the only strict
historical-portfolio evidence and cannot be pooled with static-weight research.
`HISTORICAL_SNAPSHOT_SCHEDULE` retains its accepted strict-evidence meaning.

The top-level `historical_mode` remains the accepted closed union:
`RECONSTRUCTED_RESEARCH` or `STRICT_POINT_IN_TIME`. DR-09 adds required
`history_origin`: `PROVIDER_CURRENT_RECONSTRUCTION` is reconstructed research displayed
as `RECONSTRUCTED_PROVIDER_HISTORY`; `ENGINE_ARCHIVED_VINTAGE` may be strict only when
the engine sealed that exact vintage before the forecast-issue boundary and is
displayed as `ARCHIVED_POINT_IN_TIME`; `EXTERNAL_ARCHIVED_VINTAGE` retains the accepted
strict secondary-CLI meaning. These modes/origins cannot be pooled or retroactively
relabeled. Sealing today's provider history never recreates a prior archived vintage,
and reconstructed history is never promotion evidence.

### Accepted retail notional valuation and horizon-specific research realizations

Let `x[i] = allocation_amount[i]` and `V0 = sum(i, x[i]) = portfolio_amount`. Retail
valuation is not implemented through fractional shares or a residual-cash plug. For a
scenario terminal cumulative log return `R[i]`:

```text
V_star = sum(i, x[i] * exp(R[i]))
scenario_pnl = V_star - V0
scenario_loss = V0 - V_star
```

Scenario allocation decimals convert once to binary64 under the numerical profile. For
the one-session `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D`, the exact decimal ratio
`x[i] / raw_close[t,i]` is stored as a canonical rational synthetic unit. D025's raw-
close/action sequence applies every eligible split and cash dividend and ends at the
next raw close. The exact rational monetary result converts to binary64 only for
scores. Required action lineage is mandatory; absence or ambiguity fails.

For terminal session `u`, the diagnostic ten-session
`STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION` stores each exact provider
decimal adjusted-close pair and derives `G[i] = adjusted_close[u,i] /
adjusted_close[t,i]`, then `sum(x[i] * (G[i] - 1))` at the accepted binary64 scoring
boundary. It includes provider-defined within-security distribution reinvestment and
is not D025 HPL. A pre-terminal distribution plus later price movement intentionally
produces different cash-HPL and total-return values; the result contract prohibits
exact reconciliation, pooling, or relabeling. The synthetic unit is not a brokerage
share or actual holding.
Finite positive price relatives and
long-only positive allocations imply `V_star >= 0` and `scenario_loss <= V0`; any
result breaching the input-notional loss bound fails valuation/reconciliation. The
engine never inserts financing, fees, taxes, market impact, intraday moves, or
within-horizon rebalancing into these formulas.

In retail mode, the eligible sealed provider raw close is the sole
`approved_current_mark` and is displayed. There is no invented user-supplied position
price to reconcile. D034's independent position-price/raw-close reconciliation remains
mandatory and unchanged for quantity-snapshot workflows.

### Accepted sealed retail descriptive analytics

`RETAIL_ANALYTICS_V1` is a versioned financial-result policy calculated outside
`web`, `api`, `application`, and `presentation`, sealed with the source financial
attempt, and exposed to presentation only as reconciled stored cells. It fixes:

- portfolio daily simple return as the current-target-weight daily-rebalanced return
  `sum(i, weight[i] * simple_return[t,i])` over complete aligned sessions;
- annualized volatility as sample standard deviation of the latest 252 such returns
  times `sqrt(252)`, showing actual count and returning `NOT_AVAILABLE` below 252;
- SPY benchmark beta as the same-window sample covariance divided by SPY sample
  variance and correlation on the same rows, failing when benchmark variance is zero;
- maximum drawdown as the greatest peak-to-trough wealth-index loss over the latest
  1,250 target-weight daily returns, or every eligible row when 750–1,249, with exact
  period displayed;
- `HHI = sum(i, weight[i]^2)` and effective holdings `1 / HHI`;
- diversification benefit as both
  `sum(i, weight[i] * standalone_vol[i]) - portfolio_vol` and that difference divided
  by weighted standalone volatility, using the same 252-session window; and
- correlation views on the same visible aligned-window policy without
  missing-observation filling.

Sector concentration is `NOT_AVAILABLE` under `TIINGO_EOD_V1`; no UI or result reader
may infer or silently source a taxonomy. A later governed metadata-source decision must
define taxonomy, vintage, missing-sector behavior, licensing, and reconciliation
before that capability becomes available.

The benchmark is the provider-resolved SPY listing under
`BROAD_US_EQUITY_BENCHMARK_V1`; its policy, resolution, data vintage, and window enter
deterministic identity. These metrics are current-mix descriptive reconstructions, not
actual investor returns, and never feed a model/backtest absent a later accepted
contract. Presentation may format and explain them but cannot recompute, substitute a
window, or infer a missing value.

### Accepted acquisition request/attempt and snapshot lineage

`MARKET_DATA_ACQUISITION` is a nondeterministic workflow boundary, not a member of the
closed deterministic financial `run_type` union: identical provider requests can
legitimately return corrected bytes. A canonical request payload has a content-derived
`acquisition_request_id`; every network effort receives a unique
`acquisition_attempt_id`; validated canonical business content alone determines the
content-addressed `MarketSnapshot` and `PortfolioSnapshot` IDs. The browser
`workflow_id`, acquisition request/attempt IDs, snapshot IDs, downstream
`calculation_id`, and financial `attempt_id` are distinct and never alias one another.

Acquisition lineage records requested resolved-symbol scope, time range,
`US_EQUITIES` session boundary, provider/policy/endpoint schema versions,
freshness/cutoff/retry policies, retrieval instant, safe response metadata,
raw-response and canonical-table digests, resolution records,
price/action/correction/availability content, validation findings, cache/network
source, explicit stale-cache consent when applicable, and resulting snapshot IDs.
The canonical provider-work payload contains symbols/date ranges only—never portfolio
amount, weights, analytics, or results. Transport authentication is in-memory
operational secret material and never part of identity or retained safe metadata.

Credentials, authorization headers, secret-bearing URL/query values, environment
values, absolute home paths, and raw licensed payloads never enter public artifacts,
hash preimages, browser storage, logs, reports, or errors. Acquisition and downstream
financial calculations are separate attempts/packages. A `DAILY_RISK`, backtest, or
report identifies exact compatible sealed snapshots/source financial attempts and
performs no provider network I/O. A corrected response creates a new acquisition
attempt and, when content changes, new snapshot IDs. Explicit stale-cache use changes
the downstream calculation identity and warning. `STALE_CACHE_MAX_AGE_V1` permits
consent only until the earlier of three completed sessions or seven calendar days; the
workflow names the exact candidate snapshot/session/age and rejects anything older, partial,
invalid, or unsealed. D114 counts sessions strictly after the cached session through the
latest provider-finalized session and calendar days from the Eastern evaluation date.
Its exclusive deadline is the earlier fourth-subsequent-session 20:15 Eastern cutoff
or eighth-day Eastern midnight, and the workflow rechecks it at consent. The candidate
also binds the provider policy and exact failed fresh-attempt/failure/remediation
evidence; the canonical snapshot payload must hash to its named ID and use the same
provider for prices and actions. No sealed snapshot/result is rewritten.

The internal credential status later translated by the provider-connection resource
is versioned as `TIINGO_CREDENTIAL_CUSTODY_V1`. Its state is exactly
`NOT_CONFIGURED`, `CONFIGURED_OS_STORE`, `CONFIGURED_SESSION_ONLY`, or
`CONFIGURED_DEVELOPMENT_ENVIRONMENT`; it may expose credential availability,
persistence-after-exit, secure-store availability, and the session-fallback finding.
It must expose `provider_verified = false` until a separate successful provider
interaction supplies verification. It contains no token, token hash/digest/length,
backend exception text, keyring value, or environment value. The fixed development
environment name is `EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN` and is disabled by default.
Credential deletion scrubs the session copy, removes a qualified stored entry
idempotently, and fails `CREDENTIAL_STORE_UNAVAILABLE` when persistent removal cannot
be verified; it never pretends an environment value was deleted.

The ordinary Tiingo policy selects only a provider-finalized session under
`TIINGO_EOD_FINALIZED_SESSION_V1`; the accepted current-session cutoff is 20:15
America/New_York. Authentication, rate-limit, timeout, TLS, redirect, malformed-data,
missing-history, ambiguous-symbol, inconsistent-adjustment, or unavailable finalized
session findings fail acquisition with typed remediation. There is no silent provider
mix, provider fallback, partial snapshot, or unsealed-cache read.

`market_data_cutoff` is the official close of the selected finalized session.
`forecast_issued_at` is the later aware instant when validated acquisition and the
financial forecast seal. They are never conflated or inferred from one another. A
forward one-session forecast is strict only when its actual inputs were available and
it seals before the next target session opens; ten-session uses the same origin and the
tenth following eligible session. A late forecast is research-only. Historical
downloads never gain fabricated historical `available_at` values from trading dates or
current retrieval time. The accepted major financial identity/result header includes
both instants, target session/horizon, `historical_mode`, `history_origin`, provider
vintage, and sealed financial `attempt_id`.

### Accepted FHS horizon and result identity

FHS semantic major version 2 uses only
`DETERMINISTIC_FILTERED_HISTORICAL_1D` and
`DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D` as specified in
[`model-contract.md`](model-contract.md). Calculation and model identities include
horizon, exact enumeration/block policy, residual order, conditional-variance
recursion, fitted-state and fallback identity, tail algorithm/policy, and required
source-session lineage. They exclude every FHS RNG, root seed, semantic stream,
scenario-budget, and replication input because all are prohibited.

The one-session result grid remains VaR 95/97.5/99 and ES 97.5/99. Deterministic FHS
and `DIRECT_HISTORICAL_10D_CONTROL` each add ten-session public 99% VaR, public 97.5%
ES, and stored 97.5% VaR for joint VaR/ES evaluation. The methods have separate
model/method/profile identities and are displayed side by side, never averaged or
silently substituted. All unsupported model/horizon/measure cells carry explicit
`NOT_APPLICABLE` availability and stable reasons. Ten-session insufficiency may leave a
valid one-session detail only inside a sealed `PARTIAL` financial result with the 10D
capability and reason explicit; the dashboard shows no successful headline or
completion badge. Either required ten-session method being unavailable has the same
effect. One-session failure cannot yield a ten-session public result.

The accepted major-version physical keys add `horizon_sessions` (or an equivalent
closed horizon ID) anywhere the accepted key could otherwise collide across horizons,
including risk summaries, contributions/tails, forecasts, observations, rolling or
cohort diagnostics, score comparisons, and presentation-cell identities. Each FHS
scenario row additionally carries exact enumeration position; source residual session
for 1D; ordered block start/end and all ten source-session identities for 10D; every
intermediate FHS conditional-variance state; scenario/block count; equal empirical
weight; terminal return; recursion-policy identity; and gap/exclusion lineage. Direct
HS control rows retain the complete observed-return block and no volatility state.
Financial rows retain signed gain-positive raw P&L and separate loss.

FHS v2 result records have exact-enumeration evidence rather than Monte Carlo
precision: count, semantic order, equal-weight reconciliation, earliest/latest source,
worker-count reproducibility, effective 99% VaR and 97.5% ES tail mass, fractional
boundary weight, distinct tail clusters, and source concentration. Monte Carlo
replication/SE/interval/stream fields are `NOT_APPLICABLE` or omitted only as declared
by the future schema. At 1,241 equal-weight blocks the 99% VaR boundary is the
13th-worst loss, and 97.5% ES consumes the 31 worst blocks plus 2.5% of the 32nd-worst
block's probability mass. The direct-HS control retains parallel count/order/weight,
complete-row, block/gap, and tail evidence. Under D117, analytical delta-t retains
deterministic fitted-scale/formula/Euler evidence and explicit no-scenario/no-precision
availability; normal-MC alone retains the market-model stochastic evidence.

### Accepted workflow and exact sealed-attempt reads

An `analysis_workflow` is an operational/application orchestration resource, not a
replacement financial identity and not a mutable calculation result. It records the
ordered child calculation and exact attempt references plus typed progress and failure
events. Workflow states are:

```text
VALIDATING
RESOLVING
ACQUIRING
AWAITING_STALE_CACHE_CONSENT
SEALING_INPUTS
CALCULATING_1D
CALCULATING_10D
BACKTESTING
SEALING_RESULTS
RENDERING
```

Terminal outcomes are `COMPLETED`, `COMPLETED_WITH_WARNINGS`, `PARTIAL`, `FAILED`, and
`CANCELLED`. Optional progress percentages are operational estimates and never enter
financial identity. Cancellation prevents uncommitted work; it cannot delete, append
to, downgrade, or otherwise mutate a previously committed sealed child
calculation/attempt. Under D163, the complete package set and successful terminal
workflow successor publish through one serialized application commit. Therefore
cancellation and completion cannot both win, and a cancellation that wins exposes
neither a result package nor child reference.

The accepted versioned API shape is:

| Method and resource | Contract |
|---|---|
| `POST /api/v1/portfolio-intents:validate` | syntax/canonical display validation; no acquisition or risk |
| `GET /api/v1/provider-connections/tiingo` | connection status without secret material |
| `PUT /api/v1/provider-connections/tiingo/credential` | ephemeral loopback credential input; persist only with OS-store consent |
| `DELETE /api/v1/provider-connections/tiingo/credential` | explicit local credential removal |
| `POST /api/v1/portfolio-intents:resolve` | validate and resolve all rows before analysis is enabled |
| `POST /api/v1/analysis-workflows` | reference one resolved intent and start orchestration |
| `GET /api/v1/analysis-workflows/{workflow_id}` | typed state, child references, progress, and optional safe terminal failure |
| `GET /api/v1/analysis-workflows/{workflow_id}/events` | same-origin progress events |
| `POST /api/v1/analysis-workflows/{workflow_id}:use-stale-cache` | consent to one exact eligible pending cache snapshot |
| `POST /api/v1/analysis-workflows/{workflow_id}:cancel` | cancel unstarted work without mutating sealed children |
| `GET /api/v1/attempts/{attempt_id}/dashboard` | one exact compatible sealed attempt rendered as a read model |
| `POST /api/v1/report-renders` | start a render from one exact sealed source attempt |
| `GET /api/v1/attempts/{attempt_id}` | immutable status/findings for one exact attempt |

D115 makes this inventory executable as `LOCAL_LOOPBACK_API_V1`. Every top-level JSON
body is a strict, closed, versioned schema; nested components are closed parts of and
versioned by that parent body, never independent bodies. Decimal business inputs remain strings. Public
failures expose only a stable code, remediation code, safe field, and retryability.
Public collections are capped at 100 entries, identifiers at 200 characters,
codes/safe fields at 100, and SSE resume cursors at signed-64 maximum. The credential
field exists only in its dedicated masked request. Resolved intents and workflows
remain process-local, retries receive new workflow identities, and stale consent
rechecks the exact already-bound candidate. Host, Origin, per-launch CSRF, 64-KiB JSON,
no-CORS/query/docs/access-log/proxy-trust, restrictive security headers, and bounded SSE
controls fail closed. At M2-007, the attempt-metadata route revalidates one exact seal;
dashboard and report routes return typed `NOT_AVAILABLE` failures after seal validation
until compatible stored projections/renderers exist.

D163 appends nullable `terminal_failure` to the first-unreleased
`ANALYSIS_WORKFLOW_RESPONSE_V1`. When present, it is exactly the existing closed
`LOCAL_API_ERROR_V1` shape, the workflow outcome is `FAILED`, and its error code equals
`outcome_code`. The safe provider-stage vocabulary includes OpenFIGI mapping, Tiingo
catalog, authenticated metadata, and Tiingo prices. The application retains no raw
exception/provider content. The browser may retain only the workflow ID in a URL
fragment for exact process-local reload; successful completion replaces it with the
exact result-attempt fragment.

Successful or partial workflows return each exact sealed result `attempt_id`. Every
dashboard/report read names an exact attempt and validates its seal, checksums, schema,
status, and compatibility. The service never silently chooses among attempts sharing a
`calculation_id`. Presentation formats stored cells and retains reconciliation
references; it never fits, simulates, values, recalculates, or fills unavailable cells.

Core resolution, acquisition, data, domain, valuation, identity, lineage, or sealing
errors fail the workflow and expose no risk number. An individual-model failure may
produce sealed `PARTIAL` output only under `ALLOW_PARTIAL_MODELS`, with a persistent
partial warning and comparison/evidence ineligibility. Every fallback and stale-data
warning remains adjacent to the affected metric and in all exports.

### Accepted one- and ten-session backtest output

The accepted one-session immutable derivation graph and diagnostics remain.
Deterministic FHS and the direct-HS control share a separate overlap-aware ten-session
schedule but retain distinct method/profile/result rows. The ledger is keyed by
protocol, `historical_mode`, `history_origin`, portfolio mode, model/method semantic
version, `horizon_sessions = 10`, confidence, forecast origin/session,
`market_data_cutoff`, `forecast_issued_at`, target session, portfolio/market/provider-
vintage snapshots, and exact forecast/realization financial attempt references. A
forecast uses only data available at its origin; its realization remains `PENDING`
until the complete horizon is available. No one-/ten-session ledger, history
origin/mode, provider vintage, portfolio mode, or method may be pooled.

The sealed ten-session output retains:

- every scheduled origin and terminal disposition, including failed, cancelled,
  pending, excluded, and reason code;
- VaR forecast, matching VaR/ES forecast pair, realized loss, breach and boundary
  sensitivity, severity, loss-to-VaR ratio, quantile score, FZ0 score, and Z1/Z2 series;
- observed/expected breach counts and rates for the full overlapping ledger, with no
  pooled iid exact interval;
- dependence-aware
  `OVERLAP_AWARE_SEGMENTED_STATIONARY_BOOTSTRAP_10D_V1` intervals for exception rate,
  calibration diagnostics, and complete same-origin score vectors, plus semantic seed,
  deterministic replication/extension/stopping/Monte-Carlo-error lineage and paired
  FHS/control score differences under a predeclared family/multiplicity policy;
- ten staggered non-overlapping cohorts keyed by
  `expected_schedule_index mod 10`, each with exact
  sample counts/intervals and explicitly sensitivity-only iid-reference diagnostics;
  and
- sample completeness, history mode/origin, static-target-weight
  warning, tail scarcity, overlap disclosure, and all capability/fallback/status
  fields.

`expected_schedule_index` is the immutable zero-based position in the full eligible
US-equity forecast-origin schedule. Every failed, missing, cancelled, pending, or
excluded slot retains its index; complete rows are never compressed or renumbered.
`origin_index`, if emitted for compatibility, equals this exact field.

The segmented bootstrap partitions contiguous eligible-origin segments and resamples
every complete same-origin model/diagnostic vector together. A block may wrap only
inside its segment and never cross a missing/ineligible origin. Segments shorter than
ten remain descriptive but are excluded from inference with an explicit count.
`complete_origin_count` counts every complete vector;
`inferential_origin_count` sums complete observations in contiguous segments of length
at least ten. Both and the short-segment exclusion count are sealed. With
`n = inferential_origin_count`, expected block length defaults to
`max(10, ceil(n^(1/3)))`, capped at segment length. Sensitivity uses
`max(10, ceil(default/2))` and `min(n, 2 * default)` with the same cap.

Pooled iid exact intervals, Kupiec/Christoffersen references, and traffic-light labels
are `NOT_APPLICABLE` for the overlapping ten-session ledger. There is no binary ES
pass/fail or automatic promotion. Ten-session evidence tiers are fixed before results:

| Inferential origins (`inferential_origin_count`) | Evidence tier and permitted use |
|---:|---|
| fewer than 250 | `NOT_ENOUGH_EVIDENCE`; descriptive charts only |
| 250–999 | `LIMITED_EVIDENCE`; diagnostics explicitly unstable |
| 1,000–2,499 | `DIAGNOSTIC_EVIDENCE`; dependence-aware inference, no promotion |
| 2,500–4,999 | `DEEP_DIAGNOSTIC_EVIDENCE` with all ten cohorts; no promotion |
| 5,000 or more | `TARGET_DIAGNOSTIC_DEPTH`; overlap and tail-scarcity warnings remain |

Deep 99% diagnostic evidence at 2,500 inferential origins requires roughly 3,760
eligible sessions after the 1,250-session initial fit and final realization horizon.
The dashboard checks provider/security-history feasibility before advertising a tier;
newer holdings may never reach it in available history. All ten schedule-preserving
cohort outputs and counts are required for `DEEP_DIAGNOSTIC_EVIDENCE`; an empty cohort
caps the result at `DIAGNOSTIC_EVIDENCE`.

`STATIC_TARGET_WEIGHT_RESEARCH` remains diagnostic at every sample size. An
`ENGINE_ARCHIVED_VINTAGE` strengthens only data provenance; promotion still requires
the accepted actual `HISTORICAL_SNAPSHOT_SCHEDULE`, strict point-in-time inputs,
action-aware HPL, locked/spent holdout, all-model gates, and independent audit.

User-facing calibration interpretation is limited to `NOT_ENOUGH_EVIDENCE`,
`NO_EVIDENCE_OF_MISCALIBRATION`, `WATCH`, and `CONCERN`. Neither result schemas nor
presentation may emit “passed,” “safe,” “accurate,” “proven,” actual-performance, or
regulatory-capital claims for this research ledger.
