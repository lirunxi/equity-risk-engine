# ADR-0013: Freeze the Milestone 5 retail-results contract

- Status: **Accepted under D123**
- Accepted: 2026-08-12
- Owner: Main Agent under permanent delegated owner authority
- Decision: D127
- Related decisions: D039–D043, D066–D068, D087–D105, D109–D126, D128–D134, D148
- Predecessor checkpoint: `560b46c61ef409a0a08f0c62f242fee5d21960b1`
- Activation: active with the synchronized M5 Foundation Entry Gate

## Context

M4 sealed the complete Release 1 model-comparison set, but deliberately left its
dashboard and report routes unavailable. The accepted M5 design fixes the financial
formulas and six-section experience, yet the current executable boundary has no sealed
`RETAIL_ANALYTICS_V1` artifact, public dashboard response, production Parquet source-
cell reader, reconciliation schema, retail report profile, or report-download resource.
M6 also still owns every backtest forecast, realization, statistic, score, evidence
tier, and promotion decision.

Those gaps affect public schemas, storage, security, and architecture. They cannot be
chosen inside React components or inferred by a presentation adapter. D123 authorizes
the smallest conservative in-scope resolution below.

## Decision drivers

- every displayed financial number must remain an exact sealed source cell;
- presentation, API, application, browser, and reporting code must do no financial
  calculation or hidden aggregation;
- M4 v1/v2 packages must remain byte-for-byte readable and immutable;
- unavailable M6 evidence must never be fabricated or described as success;
- the local report must be deterministic, self-contained, safe to download, and a
  separate sealed calculation; and
- no dependency or lock change is necessary.

## Decision D127

### 1. One append-only retail result extension

Successful or partial M5 daily-risk attempts write the existing compatible M4 v2
model artifacts unchanged and append exactly these version-1 artifacts:

| Schema | Path | Format | Primary key / identity |
|---|---|---|---|
| `retail-result-context.v1` | `results/retail-result-context.v1.json` | canonical JSON object | one source `calculation_id` / `attempt_id` |
| `retail-analytics.v1` | `results/retail-analytics.v1.json` | canonical JSON row array | `metric_id` |
| `retail-holding.v1` | `results/retail-holdings.v1.json` | canonical JSON row array | `security_id` |
| `retail-correlation.v1` | `results/retail-correlation.v1.json` | canonical JSON row array | `(row_security_id, column_security_id)` |

The M4 model directories, v2 schemas, model/fitted/evaluation identities, and
compatibility reader are not rewritten. The M5 reader first validates the complete M4
package and then validates these append-only retail artifacts and their cross-lineage.
An older v1/v2 package without the extension remains a valid historical risk package
but is explicitly `DASHBOARD_PROJECTION_NOT_AVAILABLE`.

`retail-result-context.v1` carries only sealed display and lineage context: source
calculation/attempt/status, portfolio amount and snapshot ID, ordered holdings,
approved marks and allocations, market/return snapshot IDs, provider/policy/vintage,
calendar/session/cutoff/forecast-issue/freshness/history origin and portfolio mode,
benchmark policy and exact SPY identity, warning/fallback/capability states, algorithm
versions, scenario/block counts, and all required exclusions and limitations. It
contains no credential or raw licensed payload.

`retail-analytics.v1` stores every D102 `RETAIL_ANALYTICS_V1` scalar and every dashboard
financial transformation that is not already a direct model table cell. This includes
portfolio percentages derived from stored dollar risk, model minimum/maximum/dispersion,
HHI/effective holdings, volatility, drawdown, beta/correlation, both diversification
measures, deterministic top-driver ranks, and chart points. Each row carries:

```text
metric_id
section_id
availability
raw_value
unit
algorithm_id
observation_count
window_start_session
window_end_session
reason_code
source_inputs
```

`AVAILABLE` requires one finite `raw_value` and complete lineage; `NOT_AVAILABLE`,
`NOT_APPLICABLE`, and `FAILED` require `raw_value = null` and an exact reason code.
Sector concentration is always `NOT_AVAILABLE/GOVERNED_TAXONOMY_UNAVAILABLE` under
`TIINGO_EOD_V1`; scenario VaR contribution is always
`NOT_APPLICABLE/SCENARIO_VAR_CONTRIBUTION_UNAVAILABLE`. Values are never replaced by
zero. All arrays are canonically ordered and public collections remain capped at 100.

`retail-holding.v1` stores the exact resolved security, ticker/name/exchange/currency,
weight, allocation, approved current mark, and supported driver/contribution display
cells. `retail-correlation.v1` stores the complete symmetric position correlation
matrix in canonical security-ID order with unit diagonal and the same visible 252-row
no-fill window. Neither schema carries or infers sector taxonomy.

D128 clarifies the only collection-bound interaction: the sealed correlation artifact
is internal evidence and permits at most 10,000 rows, exactly the square of the accepted
100-holding portfolio cap. D129 supersedes D128's proposed cell-by-cell public shape
because its repeated source locators can exceed the already accepted browser response
ceiling.

### D129 M5-001 contract correction

The M5-001 challenge review found four protected gaps before financial implementation:
an open metric vocabulary, unbound context lineage, holding values hidden inside an
unaddressable nested array, and a worst-case correlation response larger than the
browser's 512-KiB character limit. D129 corrects those gaps without adding an artifact,
changing an M4 byte, or changing a financial model.

The `retail-analytics.v1` primary-key vocabulary is an exact 89-row registry:

- ten descriptive/capability rows: annualized portfolio volatility, maximum drawdown,
  SPY beta, SPY correlation, HHI, effective holdings, absolute and relative
  diversification benefit, governed sector concentration, and scenario VaR
  contribution;
- 31 portfolio-fraction rows, one for every supported M4 method/horizon/measure/
  confidence cell (five one-session cells for each of five methods and three
  ten-session cells for each of two methods); and
- 48 model-range rows: minimum, maximum, and dispersion (`maximum - minimum`) in USD
  and portfolio-fraction units for each of the five one-session and three ten-session
  measure/confidence cells.

The one-session range uses the four non-validation methods `ANALYTICAL`,
`EMPIRICAL_HISTORICAL`, `DETERMINISTIC_FILTERED_HISTORICAL_1D`, and
`ANALYTICAL_DELTA_T`; `NORMAL_MONTE_CARLO_VALIDATION` remains visible as its own
validation-only result but never influences the retail range. The ten-session range
uses only `DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D` and
`DIRECT_HISTORICAL_10D_CONTROL`. Every registry row is present in every extension.
Missing source capability produces an explicit unavailable row; a range needs at least
two available members and is otherwise `NOT_AVAILABLE/MODEL_RANGE_INSUFFICIENT`.
Charts reuse those sealed scalar cells and direct M4 cells, so no invented chart-point
metric IDs exist.

Each analytics row replaces free-form `source_input_ids` with canonically ordered
typed source inputs. Snapshot roles carry the exact snapshot ID. Model-cell roles carry
the canonical SHA-256 identity of the complete `SourceCellLocator` payload (path,
schema/version, full primary key, and field). The validator derives and checks the
required role set for each of the 89 metrics; an unexplained, missing, duplicated, or
extra role fails closed. Section, unit, algorithm, observation-count, window, and
availability rules are fixed by the registry rather than accepted as arbitrary row
content.

The four-artifact inventory remains exact. `retail-holding.v1` keeps primary key
`security_id` but removes the unaddressable `display_cells` array. Each row has fixed
top-level headline-driver fields for ten-session 97.5% deterministic-FHS ES:
availability/reason, signed USD contribution, signed fraction of portfolio ES, and
downside rank. Available rows rank signed loss contributions descending with
`security_id` as the exact tie-breaker; fractions divide by the same sealed public ES.
Their source inputs identify the exact M4 contribution cell and risk-summary cell.
When that source capability is absent, every driver value is null with
`HEADLINE_DRIVER_SOURCE_UNAVAILABLE`. Because these are top-level fields, an ordinary
`SourceCellLocator` addresses every displayed holding value directly.

Retail context is not self-asserted metadata. The extension reader reconstructs the
source `CalculationIdentity`, validates the M4 subset, and requires exact equality for
the calculation/attempt/status, portfolio and market snapshots, portfolio amount,
return snapshot, provider/policy/vintage, benchmark policy/security/resolution/
market/return/vintage, calendar/session/cutoff/forecast/target sessions, ordered risk
factors, and model/algorithm inventory. The M5 `DAILY_RISK` calculation parameters
must commit `RETAIL_ANALYTICS_V1`, the retail display policy, both return-snapshot
identities, provider policy/vintage, the pinned benchmark lineage, and target-session
policy before calculation. Context `scenario_count` and `block_count` mean only the
headline ten-session deterministic-FHS observed-scenario and source-block counts and
must equal its sealed M4 cells; other method counts remain direct M4 cells.

`retail-correlation.v1` also carries the exact return snapshot and the fixed
`RETAIL_HOLDING_CORRELATION_V1` algorithm on every row. The public projection does not
repeat one locator object 10,000 times. It emits one compact source-indexed correlation
matrix containing ordered security IDs, a same-sized square finite value grid, and one
source descriptor that fixes artifact path/schema/version, field, row-key field, and
column-key field. Coordinate `(i,j)` therefore resolves exactly to primary key
`(ordered_security_ids[i], ordered_security_ids[j])`. It retains an accessible table
identity and text alternative. The complete canonical `DASHBOARD_RESPONSE_V1` is
rejected above 524,288 Unicode scalar values and independently above 524,288 UTF-8
bytes. The browser applies both bounds to decoded response text before JSON parsing,
using code-point counting and `TextEncoder` respectively. Tests use the 100-by-100
boundary. Ordinary tables remain capped at 100 rows and 100 columns but
cannot be used to smuggle a second full correlation matrix.

M5-001 closes transport primitives and the sealed financial inventory. M5-003 owns the
exact six-section block registry and projection copy before it implements projection;
M5-006 owns the already-inventoried report-internal schemas before report rendering.
Neither deferral permits a new financial metric, public route, artifact, calculation,
or format policy without another change-controlled decision.

### D130 focused-audit reconciliation correction

The M5-001 focused audit found three remaining fail-open paths in D129's first
executable validator. D130 closes them without changing an estimator, displayed
metric, M4 artifact, artifact count, schema version, route, or response shape:

- availability for every M4-backed risk-fraction and model-range row is derived from
  the validated M4 source cells before the retail row is inspected; an available
  source cannot be relabeled unavailable, and each derived value must exactly equal
  the closed source-cell/portfolio-amount or minimum/maximum/dispersion formula;
- `retail-result-context.v1` carries a canonically ordered exact model/fitted/
  evaluation inventory. Its qualified `US_EQUITIES` calendar identity/version,
  source session and cutoff, issue time, D108 next-session targets, history mode,
  algorithm/version pairs, and model inventory reconcile to the source calculation
  parameters and validated M4 fit/evaluation evidence. Calculation parameters commit
  the model configuration and requested evaluation inventory; the post-fit context
  additionally records the fitted-model IDs without creating an identity cycle; and
- each holding explicitly records its aligned `risk_factor_id`. Persistence may
  repeat only closed equality predicates—M4 risk fraction/range arithmetic, signed
  contribution divided by the same nonzero sealed public ES, and deterministic rank
  order—solely to reject forged derived cells. It never produces, repairs, substitutes,
  or promotes a financial value. A present headline contribution with exactly zero
  portfolio ES is unavailable as `HEADLINE_DRIVER_ZERO_PORTFOLIO_ES`; division by zero
  and a fabricated fraction are forbidden.

These are storage/lineage and architecture-boundary clarifications, so D130 is
recorded here under D123. Focused adversarial tests must prove all three rejection
paths before M5-002.

### D131 benchmark and descriptive-availability clarification

M5-002's executable analytics seam exposed public availability states that the fixed
formulas did not spell out. D131 closes them without changing a formula, estimator,
metric inventory, M4 artifact, schema version, or supported instrument:

- align the pinned SPY series to holding returns only on exact adjacent-session
  `(start_date, end_date)` keys, with no fill or interpolation, and use the latest 252
  common rows for volatility, beta, correlation, diversification, and the holding
  correlation matrix;
- fewer than 252 common benchmark rows makes beta and correlation
  `NOT_AVAILABLE/BENCHMARK_OBSERVATIONS_INSUFFICIENT`; zero SPY sample variance makes
  both `NOT_AVAILABLE/BENCHMARK_ZERO_VARIANCE`;
- zero portfolio sample variance leaves beta available from the accepted covariance/
  benchmark-variance formula but makes correlation
  `NOT_AVAILABLE/PORTFOLIO_ZERO_VARIANCE`;
- zero weighted standalone holding volatility leaves the absolute diversification
  benefit available but makes the relative benefit
  `NOT_AVAILABLE/WEIGHTED_STANDALONE_VOLATILITY_ZERO`; and
- because `retail-correlation.v1` is one complete matrix without per-cell availability,
  any zero-variance holding fails the extension as
  `HOLDING_CORRELATION_ZERO_VARIANCE` rather than inventing or filling correlation
  cells. A zero headline portfolio ES retains D130's
  `HEADLINE_DRIVER_ZERO_PORTFOLIO_ES` treatment.

These are fail-closed public availability semantics. Focused tests cover every branch,
exact source lineage, deterministic ranking, source-package immutability, and sealed
end-to-end construction before M5-003.

### D132 presentation registry and scalar-header clarification

M5-003 closes the presentation details intentionally deferred by D129. The immutable
`DASHBOARD_RESPONSE_V1` accepts only this ordered block registry:

- `PORTFOLIO_BUILDER`: `PORTFOLIO_HOLDINGS`;
- `ANALYSIS_OVERVIEW`: the eight D102 descriptive metrics in registry order;
- `RISK_AND_MODEL_COMPARISON`: all 24 `model_range.*.portfolio_fraction` metrics in
  canonical registry order, `MODEL_RISK_COMPARISON`, and
  `MODEL_VAR_99_COMPARISON`;
- `RISK_DRIVERS`: the two governed unavailable metrics,
  `HEADLINE_ES_DRIVERS`, optional `CONSEQUENTIAL_TAIL_EPISODES`, and
  `HOLDING_CORRELATION_252D`;
- `BACKTESTING`: no blocks and the exact M6-unavailable state; and
- `DATA_METHODOLOGY_AND_LINEAGE`: `RESULT_LINEAGE`.

The response validator also fixes each table's ordered column registry, requires one
plain-language explanation and limitation per section, and permits no additional
metric, table, chart, or correlation identity. The optional episode table exposes
only exact scalar Parquet cells (`scenario_id`, method, horizon, and loss); it does not
coerce DATE32 cells into the public scalar vocabulary.

Every available header value must reconcile to one exact scalar source cell. Therefore
the unreleased `retail-result-context.v1` schema adds four required presentation fields:
fixed `headline_horizon_sessions=10`, exact `headline_target_session`, nullable
`headline_method_model_version`, and the deterministic
`headline_scenario_block_count` display token. The validator derives and reconciles
all four against the already-committed target/model/count evidence; presentation only
formats them. This retains schema `1.0`, changes no financial calculation or M4 byte,
and requires no migration because no M5 artifact has been released.

### 2. Financial ownership and identity

The `risk` boundary owns `RETAIL_ANALYTICS_V1`. It consumes the exact
`RetailPortfolioSnapshot`, aligned security and pinned-SPY returns, and already-
computed model artifacts. It applies only the accepted D102 formulas and deterministic
display-derived transformations. It cannot change model results or feed a model or
backtest. `persistence` validates/encodes the precomputed rows and rejects any mismatch;
it never recalculates them.

The existing `DAILY_RISK` calculation identity commits the retail analytics policy,
benchmark policy, display-derived policy, portfolio/market/return snapshots, all model
configuration/evaluation identities, code source, dependency lock, and numerical
profile before calculation. Attempt identity remains operational and distinct.

### 3. Exact source-cell reconciliation

`SourceCellLocator` gains closed format-aware reading for canonical JSON objects,
canonical JSON row arrays, and validated generation-2 Parquet tables. A locator always
names exact path, schema name/version, full primary key, and field. It validates the
source seal, checksum, schema compatibility, physical table metadata, unique row, and
field type before returning a value. No projection or report may query an ambiguous
partial key or calculate a replacement cell.

The dashboard response uses `DASHBOARD_RESPONSE_V1`. It is an immutable projection,
not another financial artifact. It contains the exact source calculation/attempt,
status, persistent warnings, success-headline permission, fixed visible result header,
and all six sections in accepted order. Each section contains bounded typed metric,
table, chart-series, explanation, limitation, and accessibility blocks. Every
`AVAILABLE` financial value carries its raw scalar, preformatted display string,
format-policy ID, and exact source locator; all unavailable states carry no raw/display
value. The API/presentation layer may only apply these closed formatting policies:
`USD_AMOUNT_2DP_V1`, `PORTFOLIO_PERCENT_2DP_V1`, `DECIMAL_4DP_V1`, `INTEGER_V1`,
`SESSION_DATE_V1`, and `IDENTIFIER_V1`. Formatting never feeds back into identity or
financial output.

The fixed section order is `PORTFOLIO_BUILDER`, `ANALYSIS_OVERVIEW`,
`RISK_AND_MODEL_COMPARISON`, `RISK_DRIVERS`, `BACKTESTING`, and
`DATA_METHODOLOGY_AND_LINEAGE`. M5 exposes the Backtesting section with explicit
`NOT_AVAILABLE/BACKTEST_EVIDENCE_NOT_YET_AVAILABLE` state until a future compatible M6
sealed attempt exists. It contains no forecast, realization, score, test, evidence
tier, calibration interpretation, or success claim before then.

D132's exact registry and scalar-header rules are part of this response contract; a
missing, duplicate, reordered, renamed, or extra block fails closed before delivery.

### 4. Exact-attempt API and safe report delivery

`GET /api/v1/attempts/{attempt_id}/dashboard` returns only
`DASHBOARD_RESPONSE_V1` from that exact compatible sealed source attempt. It never
selects by calculation ID. Failed, cancelled, unsealed, corrupt, incompatible, legacy-
without-extension, or non-financial attempts fail with a safe typed error.

`POST /api/v1/report-renders` keeps `REPORT_RENDER_REQUEST_V1` and returns
`REPORT_RENDER_RESPONSE_V1` naming the source attempt plus the new report calculation
and attempt IDs, terminal status, and exact same-origin download path. A render is
synchronous in M5 because the accepted hard bound is 60 seconds and the local API is
single-user; retry creates a new report attempt under the same deterministic report
calculation identity. `GET /api/v1/report-renders/{report_attempt_id}/content` returns
the completed UTF-8 HTML as `text/html; charset=utf-8` with attachment disposition,
`nosniff`, no-store caching, and the existing loopback security headers. It accepts no
filesystem path and never exposes an artifact-root path.

A report attempt is a separate `REPORT_RENDER` sealed package with:

- `report/report.v1.html`;
- `report/reconciliation.v1.json`, one row for every displayed financial element; and
- `report/report-context.v1.json`, binding source seal/checksum, template
  `RETAIL_RISK_REPORT_V1`, display policy, code/lock/profile, warnings and availability.

Report bytes depend on the report calculation identity but not the report attempt ID or
runtime timestamps, so retries of the same calculation are byte-identical. The
download resource identifies the report attempt externally; its manifests retain that
attempt. The document is auto-escaped, self-contained, script-free, uses deterministic
inline CSS/SVG only, has stable direct anchors and table/text alternatives, and is
reparsed to reconcile every element before sealing. A source-validation failure occurs
before report identity exists and fails the operation. After a valid source is
accepted, every render/material failure leaves the source attempt unchanged and
produces a registered, sealed terminal `FAILED` `REPORT_RENDER` calculation/attempt
with the exact safe failure code, empty schema catalog, and zero report artifacts; it
produces no downloadable success.

### 5. Public attempt correction

`SEALED_ATTEMPT_RESPONSE_V1.schema_catalog` permits zero entries only for D126's exact
failed/cancelled zero-artifact representation. It also exposes the source envelope's
safe failure code and closed status; it does not manufacture findings absent from the
sealed attempt. This is a backward-compatible validation correction, not a new
financial meaning.

### 6. Browser and claim boundary

The bundled browser reads one exact dashboard response and performs no division,
aggregation, ranking, quantile, contribution, dispersion, return, or risk math. Its
project-owned SVGs use only stored points and include equivalent tables/text. It keeps
the accepted no-storage/no-telemetry/no-remote-resource policy. `PARTIAL` and warnings
remain persistent; success headings are forbidden for partial results. Prohibited
claims and all accepted limitations remain enforced.

### D133 deterministic report manifest and element identity

M5-006 closes the report details intentionally left below the public resource boundary
in D127. A successful report package has exactly three logical schema entries,
`report-html`, `report-reconciliation`, and `report-context`, all at `1.0`, and exactly
the three report paths already fixed by D127. `report-reconciliation.v1` is a canonical
JSON row array with at most 12,000 rows. Each row has exactly the nine D068 fields and
one retry-stable `report-value-NNNNNN` element ID assigned by the fixed dashboard
header/section/block/row/cell traversal; repeated presentation of one source cell uses
distinct element IDs and reconciliation rows. Correlation cells derive their exact
two-field primary key from the already-sealed compact matrix axes, reread that cell,
and use `DECIMAL_4DP_V1`; they are never reconstructed from another correlation.

`report-context.v1` is one canonical JSON object binding the report calculation ID and
configuration, source calculation/attempt/status/seal/checksum and complete source
schema catalog, dashboard-projection digest/schema, template/style digests, display
policy, reporting code source, dependency lock, numerical profile, persistent warnings,
the six exact section availability states, and reconciliation count. It deliberately
contains no report attempt ID or render timestamp. Those operational facts remain only
in the generic attempt/seal manifests, so retries under one report calculation retain
different attempt IDs while all three report artifacts remain byte-identical.

The report calculation configuration ID is the canonical digest of the fixed template,
inline style, display policy, and exactly the reconciliation/context JSON-schema
versions. The HTML catalog schema version is recorded in lineage but is deliberately
excluded from this configuration preimage. The calculation
parameters commit that configuration plus every source/projection/template/style/lock/
profile input. A successfully rendered report is `COMPLETED` only when the source is
`COMPLETED` with no persistent warning; otherwise it is
`COMPLETED_WITH_WARNINGS`. A source `PARTIAL` state remains visible and never receives
a completion headline. Rendering uses the exact validated `DASHBOARD_RESPONSE_V1`,
rereads every available source cell, reparses the final HTML, rejects missing/duplicate
elements, external resources, scripts, event handlers, and broken anchors, and only
then seals. A failed render produces no report artifacts and never changes the source.

This clarification changes no estimator, model, source artifact, public route, response
schema, financial convention, or dependency. It makes the accepted report storage and
determinism rules executable before the first report implementation.

### D134 audit correction and maximum-scale evidence

The mandatory M5 audit exposed four narrow gaps, corrected without widening the
milestone. The independent UTF-8 transport bound and browser enforcement are fixed in
D129 above. The D133 report-configuration preimage is independently reconstructed from
the template, style, display policy, and only the two report JSON-schema versions; the
HTML catalog schema version remains visible in the catalog/context but cannot affect
configuration identity. Valid-source rendering failures retain the sealed terminal
attempt described in section 4 rather than disappearing behind an API error.

The reference campaign uses one valid, sealed, compact 100-position portfolio with 750
return observations and the full 100-by-100 correlation matrix. After one warmup it
records three deterministic measurements for response replay/validation/sealing,
dashboard projection, and report rendering using monotonic wall/CPU clocks plus 25 ms
peak-RSS sampling. The accepted budgets remain 30 seconds/2 GiB, 2 seconds/512 MiB, and
60 seconds/1 GiB respectively. Browser evidence renders the same maximum position and
matrix counts in Chromium, Firefox, and WebKit, measures initial overview completion
from the dashboard resource's `responseEnd` against 2 seconds, and measures an ordinary
anchor interaction against 100 ms. Where a managed local sandbox denies descendant
process enumeration, the harness records `process_tree_observable=false`; all measured
operations are synchronous and spawn no children, while unrestricted CI retains full
process-tree observation.

### D148 performance-observer isolation

The M6 full-suite run exposed a measurement-harness conflict rather than a product
regression. The qualified coverage tracer inflated the same deterministic 100-position
dashboard projection from 1.299–1.306 seconds in three uninstrumented measurements to
3.751–3.769 seconds in three traced measurements, while output equality and memory
evidence remained unchanged. Treating observer overhead as user-visible latency would
make the hard gate depend on whether coverage happened to be enabled rather than on
the released calculation.

The exact timed/RSS-sampled operation therefore pauses an already-active qualified
coverage observer and resumes it before assertions. The unmeasured warmup, functional
assertions, and the rest of the suite remain covered, so coverage remains an
independent full-suite quality gate. The accepted 30-second/2-GiB response,
2-second/512-MiB dashboard, and 60-second/1-GiB report limits, three repetitions,
monotonic/CPU clocks, 25-ms RSS sampling, inputs, outputs, and failure behavior are
unchanged. No arbitrary multiplier, threshold relaxation, skipped repetition, or
production optimization claim is introduced.

## Consequences

- M5 adds one narrow append-only result generation and a versioned read projection;
  it does not alter a model, estimator, horizon, sign convention, or M4 schema.
- M6 can later populate the already-visible Backtesting section only from separately
  compatible sealed backtest artifacts.
- Report HTML is locally downloadable without exposing filesystem paths or adding a
  hosted surface.
- Source-cell reading becomes format-aware but remains exact and fail-closed.
- No new dependency, provider, credential path, browser persistence, or networked
  calculation is introduced.

## Verification

- closed schema/version/order/bound tests and M4 legacy compatibility;
- hand-derived retail analytics including every sample/window boundary and failure;
- JSON/Parquet source-cell tamper, ambiguous-key, schema and attempt mismatch tests;
- exact dashboard response/API bounds, typed failures, no-network and no-recalculation
  evidence;
- browser reconciliation, state, claim, accessibility, reflow and chart-alternative
  evidence across the qualified engines;
- deterministic hostile-string-safe report bytes, reconciliation, anchors, response
  headers, separate seal and source immutability; and
- a valid 100-position/750-return deterministic performance campaign covering response,
  projection, report, and all three qualified browser engines; and
- the M5 one-full-suite, one independent audit, and one checkpoint policy.
