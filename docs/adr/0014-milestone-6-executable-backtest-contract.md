# ADR-0014: Freeze the Milestone 6 executable backtest contract

- Status: **Accepted under D123**
- Accepted: 2026-08-14
- Owner: Main Agent under permanent delegated owner authority
- Decisions: D135-D147, D149-D153
- Related decisions: D007, D025, D058-D065, D095-D101, D109, D112,
  D117-D126, D127-D134
- Predecessor checkpoint: `dee891bb292d1436e635e23221dd0c1452ebce7c`
- Activation: active with the synchronized M6 Foundation Entry Gate

## Context

M5 completed the sealed risk-result, dashboard, browser, and report experience while
deliberately keeping Backtesting unavailable. The accepted definition pack already
fixes the statistical meaning of one-session frozen-position HPL, the distinct
ten-session adjusted-close total-return realization, complete schedule ledgers,
finite-sample coverage diagnostics, proper scores, dependence-aware bootstrap,
holdout governance, and non-automated promotion. The repository, however, contains no
executable backtest contract, schema, stream identity, persistence reader, or joined
presentation boundary.

Several accepted architecture tables used `.v1` path sketches before the later DR-09
ten-session and D117-D126 model identities existed. Implementing those sketches as if
they were a released contract would conflate HPL with total return, leave replay issue
time ambiguous, and make the M5 single-source dashboard unable to reconcile a second
sealed evidence package. D123 authorizes the smallest conservative, backward-
compatible resolution below.

## Decision drivers

- no future observation may enter a forecast, fit, cache hit, regime, or holdout;
- one-session HPL and ten-session total-return realizations must remain distinct;
- missing schedule rows must stay visible and break adjacency;
- all randomness must be deterministic, domain-separated, prefix-stable, and fully
  reconstructible;
- statistical non-rejection must never become a pass, proof, or automatic promotion;
- every dashboard/report value must identify one exact sealed source package and cell;
- M4/M5 public artifacts, APIs, reports, and identities must remain readable and
  byte-for-byte unchanged; and
- no new dependency is necessary.

## Decision D135

### 1. First executable generation

The first executable backtest contract is `M6_BACKTEST_CONTRACT_V2`, with public
schema version `2.0` and `.v2` artifact names. The earlier `.v1` backtest paths were
design sketches and have no writer, reader, package, or user data. The engine creates
no v1 alias, migration, backfill, or manufactured compatibility artifact.

Generation 2 is append-only beside existing M4/M5 packages. It changes no existing
risk, retail, API, or report artifact. A reader dispatches by exact schema catalog and
fails an unknown generation closed.

### 2. Calculation graph and realization identity

The immutable graph remains:

```text
BACKTEST_PROTOCOL
  -> BACKTEST_FORECAST children
  -> HPL_REALIZATION children (one session only)
  -> TOTAL_RETURN_REALIZATION children (ten sessions only)
  -> BACKTEST_EVALUATION_SNAPSHOT(s)
  -> BACKTEST_EVIDENCE
  -> BACKTEST_PROMOTION_ASSESSMENT (post-evidence governance input)
```

`TOTAL_RETURN_REALIZATION` is added to the closed `RunType` vocabulary and is snapshot
bound. `HPL_REALIZATION` may publish only the D025 action-aware one-session HPL policy.
`TOTAL_RETURN_REALIZATION` may publish only the accepted ten-session provider-
reinvested adjusted-close target. Neither result can be relabeled, pooled, reconciled,
or substituted for the other.

No attempt waits open for a future close. A pending realization is represented by a
new sealed evaluation snapshot; later availability creates new immutable realization
and evaluation calculations. A terminal evidence package is permitted only when every
required schedule/model/level row is terminal and no realization is pending.

### 3. Schedule and timing

Protocol `start` and `end` are inclusive one-session target dates. Non-session dates
are omitted. Each target's immediately preceding XNYS session is its forecast origin.
That complete ordered origin set receives contiguous, zero-based
`expected_schedule_index` values before any child runs.

One-session target is the next eligible session after the origin. Ten-session target
is the tenth eligible session after the same origin. Failed, cancelled, pending,
missing, and excluded rows retain their original index. Cohorts use exactly
`expected_schedule_index mod 10`; no completed-row compression or renumbering is
allowed. D124's absolute input-return `source_schedule_index` remains a separate
lineage field and is never replaced by the protocol index.

Forecast timing has two explicit instants/states:

- `forecast_information_cutoff_at` is the latest eligible input instant;
- `FORWARD_ISSUED` requires a real `forecast_issued_at` after the cutoff and before the
  first target open; and
- `HISTORICAL_REPLAY` has `forecast_issued_at = null`, carries
  `HISTORICAL_REPLAY_NO_ORIGINAL_ISSUE_INSTANT`, and is permanently promotion-
  ineligible.

No replay fabricates a historical issue instant. Provider availability and source
vintages are checked under the declared historical mode at the information cutoff,
not at evaluation time. `STRICT_POINT_IN_TIME` requires every availability instant no
later than the cutoff. A later vintage is permitted only for the explicit
`RECONSTRUCTED_RESEARCH`/`PROVIDER_CURRENT_RECONSTRUCTION` combination; every economic
observation/session timestamp must still be no later than the cutoff and the replay is
permanently promotion-ineligible.

### 4. Protocol, children, and candidates

One protocol fixes the complete origin schedule, supported horizons, portfolio and
history modes, provider/calendar/vintage domain, candidate registry, failure/cache
policies, numerical profile, semantic root seed, scoring/bootstrap/multiplicity
policies, regime definition, and holdout state.

One forecast child exists per
`(protocol, horizon, expected_schedule_index, model_id, evaluation_method)` and stores
all applicable confidence/measure rows. One realization child exists per
`(protocol, horizon, expected_schedule_index, realization_policy_id)` and is shared by
all model forecasts at that origin.

The exact Release 1 forecast registry is:

| Horizon | Model family / evaluation method | Role |
|---:|---|---|
| 1 | `DELTA_NORMAL / ANALYTICAL` | candidate |
| 1 | `HISTORICAL_SIMULATION / EMPIRICAL_HISTORICAL` | candidate |
| 1 | `FILTERED_HISTORICAL_SIMULATION / DETERMINISTIC_FILTERED_HISTORICAL_1D` | candidate |
| 1 | `STUDENT_T / ANALYTICAL_DELTA_T` | candidate |
| 10 | `FILTERED_HISTORICAL_SIMULATION / DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D` | diagnostic candidate |
| 10 | `HISTORICAL_SIMULATION / DIRECT_HISTORICAL_10D_CONTROL` | mandatory diagnostic challenger |

`NORMAL_MONTE_CARLO_VALIDATION` remains numerical validation evidence for analytical
delta-normal and is not a separately backtested or promotable candidate. Unsupported
horizon/method combinations are absent from the registry and cannot be scaled into
existence.

`HISTORICAL_SNAPSHOT_SCHEDULE`, `STATIC_QUANTITY_RESEARCH`, and
`STATIC_TARGET_WEIGHT_RESEARCH` remain distinct. Only strict point-in-time historical
snapshots, forward-issued forecasts, one-session action-aware HPL, a locked/spent
holdout, and every D065 gate can become promotion eligible. Both static modes,
historical replay, reconstructed history, and all ten-session evidence remain research
or diagnostic at every sample size.

### 5. Closed states and failure behavior

The executable row states are:

```text
forecast_status       AVAILABLE | FAILED | CANCELLED
realization_status    AVAILABLE | PENDING | FAILED
evaluation_disposition INCLUDED | NOT_EVALUABLE
evaluation_status     COMPLETE | PARTIAL | PENDING
```

The accepted reason-code namespace is retained and extended only with exact timing,
join, schema, stream, and total-return failures. Every evaluation reports scheduled,
forecast-available, realization-available, included, pending, failed-by-code,
model/common sample, longest-contiguous-segment, and gap counts. Counts must reconcile
to the full schedule.

An evaluation snapshot may be sealed `PARTIAL` while retaining pending or failed
disposition rows. Under `REQUIRE_ALL_MODELS`, a failed/cancelled required child makes
the orchestration attempt `FAILED`, without deleting valid diagnostic children. A
terminal `BACKTEST_EVIDENCE` package requires a `COMPLETE` evaluation and no pending or
preventably missing required row.

### 6. Public artifact inventory

All paths are relative, canonical, and governed by the existing atomic seal. Parquet
uses the existing format 2.6/data-page 2.0/Zstandard-3 policy, explicit types,
non-nullability, canonical key order, and calculation/attempt/schema metadata.

| Package | Artifact path |
|---|---|
| protocol | `backtest/backtest-protocol.v2.json` |
| protocol | `backtest/tables/schedule.v2/horizon_sessions=<1|10>/part-NNNNN.parquet` |
| forecast | `backtest/backtest-forecast.v2.json` |
| forecast | `backtest/tables/forecast.v2/horizon_sessions=<H>/target_year=<YYYY>/part-NNNNN.parquet` |
| realization | `backtest/backtest-realization.v2.json` |
| realization | `backtest/tables/realization.v2/horizon_sessions=<H>/target_year=<YYYY>/part-NNNNN.parquet` |
| evaluation | `backtest/backtest-evaluation.v2.json` plus the evaluation tables below |
| evidence | `backtest/backtest-evidence.v2.json`, the complete evaluation tables, and `presentation/dashboard-source-join.v2.json` |
| promotion assessment | `backtest/promotion-assessment.v2.json` only; this distinct post-evidence package has no Parquet tables |

The evaluation/evidence table registry is:

```text
observation.v2
summary.v2
rolling.v2
regime.v2
score-comparison.v2
bootstrap-evidence.v2
cohort.v2
failure-count.v2
```

Forecast and observation partition by horizon and target year. Rolling additionally
partitions only by 60 or 250 sessions. Empty partitions are forbidden.

Minimum ordered keys are:

```text
schedule:
  protocol_calculation_id, horizon_sessions, expected_schedule_index

forecast:
  schedule key, model_id, evaluation_method, confidence_level, risk_measure

realization:
  schedule key, realization_policy_id

observation:
  schedule key, model_id, evaluation_method, confidence_level

aggregate tables:
  protocol_calculation_id, horizon_sessions, model_id, evaluation_method,
  confidence_level, metric_id, slice_type, slice_id
```

The exact JSON required fields and Arrow field order/nullability are executable source
in the M6-001 schemas. Every package reconciles parent/child calculation and attempt
IDs, manifests/seals/checksums, calendar/provider vintages, portfolio/history modes,
realization policy, model/fitted/method versions, code/configuration/lock identities,
root seed/stream version, completeness counts, and reason codes.

### 7. Backtest semantic streams

`BACKTEST_SEMANTIC_STREAMS_V1` reuses the qualified NumPy 2.4.6
`SeedSequence`/`PCG64DXSM` mechanism but has a distinct domain separator and never
touches ambient/global RNG state. Its canonical key contains:

```text
protocol_calculation_id
horizon_sessions
expected_schedule_index_or_slice
model_id
evaluation_method
confidence_level
statistic_id
block_length
segment_index
replication_index
purpose
```

Purposes are closed to `BOUNDARY_RANDOMIZATION`, `BERNOULLI_BOOTSTRAP`,
`CONDITIONAL_INDEPENDENCE_PERMUTATION`, `STATIONARY_BOOTSTRAP`, and
`SEGMENTED_STATIONARY_BOOTSTRAP`. Inapplicable fields use exact nulls; applicability is
validated so two purposes cannot collide.

- boundary randomization draws one independently keyed float64 uniform per observation;
- Bernoulli bootstrap draws exactly `n` null Bernoulli indicators per independently
  keyed replication while retaining the observed gap structure;
- conditional independence uniformly permutes the fixed observed exception count over
  valid slots while preserving gaps;
- stationary bootstrap chooses a uniform circular start and restarts with probability
  `1 / block_length`, resampling the complete same-date vector; and
- segmented ten-session bootstrap derives separate segment streams, preserves each
  segment's length, wraps only inside that segment, and resamples the complete
  same-origin cross-model vector.

Replication `b` has its own key, so extension never changes an earlier replication.
The finite-LR ladder is exactly 100,000, 200,000, 400,000, 800,000, and 1,600,000. The
score/Z2 ladder is exactly 10,000, 20,000, 40,000, 80,000, and 160,000. Stopping occurs
at the first prefix whose 99% Clopper-Pearson Monte Carlo interval does not cross 0.01
or 0.05; unresolved maximum prefixes emit `MONTE_CARLO_SCREEN_UNCERTAIN`. Evidence
retains requested/used counts, exceedances, error/interval, checksums, block/segment
parameters, generator/version, and stopping reason.

### 8. Statistical and comparison policy

All D061-D064 and D101 formulas, thresholds, edge states, no-gap-bridging rules, and
sample classes remain unchanged. One-session inference uses raw loss quantiles,
randomized boundary coverage, Clopper-Pearson, finite-sample LR references, quantile
score, FZ0, Z1/Z2, stationary bootstrap, 60/250 rolling windows, and frozen ex-ante
SPY regimes. Ten-session inference uses only the accepted segmented stationary
bootstrap and ten schedule-index cohorts; pooled iid intervals/tests and ES pass/fail
are structurally inapplicable.

The predeclared paired-score multiplicity policy is
`HOLM_FWER_5_PERCENT_BACKTEST_SCORE_FAMILY_V1`. A family contains every planned
candidate/challenger comparison for one protocol, horizon, confidence, and score.
Two-sided centered-bootstrap p-values are ordered by raw p-value then canonical pair
identity and adjusted by Holm step-down at family-wise 5%. Raw/adjusted p-values and
intervals remain diagnostic and cannot select or promote a model.

User interpretation stays limited to `NOT_ENOUGH_EVIDENCE`,
`NO_EVIDENCE_OF_MISCALIBRATION`, `WATCH`, and `CONCERN`. The first applies below the
relevant inference threshold. `CONCERN` requires a red primary screen; `WATCH` covers
amber, uncertain, boundary-sensitive, incomplete, or material-limitation evidence.
`NO_EVIDENCE_OF_MISCALIBRATION` requires every applicable primary screen to be
available and non-rejecting with no material limitation. It is never rendered as a
pass, safety, accuracy, proof, or recommendation.

### 9. Exact dashboard and report join

M5 `DASHBOARD_RESPONSE_V1` and its report remain unchanged. A M6 evaluation/evidence
calculation names one exact sealed M5 `DAILY_RISK` source attempt. Its
`presentation/dashboard-source-join.v2.json` stores both calculation/attempt IDs,
manifest/seal/checksum digests, and a canonical scope ID.

The scope ID commits the entered notional/weights, ordered security/risk-factor set,
USD currency, provider policy/vintage domain, calendar identity, portfolio/history
modes, and target-weight realization policy. A join is allowed only after both
packages independently validate and every committed scope field agrees. There is no
latest-attempt search, ambient session lookup, copying of source artifacts, or browser
calculation.

The existing exact-attempt GET route is retained:

- an M5 daily-risk attempt returns unchanged `DASHBOARD_RESPONSE_V1` with unavailable
  Backtesting; and
- a joined M6 evaluation/evidence attempt returns `DASHBOARD_RESPONSE_V2` whose source
  locators add the closed alias `CURRENT_RISK` or `BACKTEST` and are verified against
  the corresponding sealed package.

M6 report export adds `report-context.v2`, `report-reconciliation.v2`, and
`report.v2.html` under a new joined report profile. V1 report artifacts remain
unchanged. Dashboard, browser, API, and report consume the same joined projection and
may format or draw stored points, but may not calculate a financial or statistical
value.

### 10. Holdout and promotion governance

The one-way holdout lifecycle remains `DRAFT -> LOCKED -> OPENED -> SPENT`. Opening
spends the holdout regardless of outcome. Changed candidates, dates, policies, or
gates are exploratory on a spent holdout.

Runtime may calculate eligibility and emit every blocking reason, but cannot emit
`PROMOTED_BY_OWNER`. After strict forward evidence, all gates, the milestone/release
suite, and independent audit pass, the Main Agent may create the append-only governance
record under D123. It must name evidence, comparisons, accepted limitations, rationale,
review/expiry trigger, and rollback challenger. If no candidate is eligible, no
primary model is selected.

## D136 realization-ledger and exact-source clarification

M6-003 entry review exposed an internal contradiction in the unreleased D135 schemas:
a pending target cannot have a snapshot-bound realization calculation or attempt, and
the compact floating projection did not by itself retain the exact-rational M2 source
realization. Under D123, the first executable v2 contract is clarified before any
writer exists:

- `PENDING` is an evaluation/realization-ledger disposition only. It creates no
  realization calculation, attempt, or package; those IDs and all financial fields are
  null. A later cutoff creates a new immutable evaluation snapshot.
- The realization Parquet table is the complete schedule ledger. Its calculation and
  attempt IDs are nullable for `PENDING` and for a pre-calculation terminal failure.
  When either ID is present both are required. `AVAILABLE` requires both IDs and every
  source/value field. `FAILED` requires exactly one retained upstream failure code and
  no financial value.
- `backtest-realization.v2.json` describes an actual realization child package only,
  so its status is `AVAILABLE` or `FAILED`, never `PENDING`. An available package
  stores the complete canonical M2 source-realization payload and its SHA-256 content
  ID/digest; its table remains the binary64 scoring projection. Readers rehash the
  source payload and reconcile policy, horizon, dates, holdings/actions or adjusted
  returns, scoring P&L, and projected loss without recomputation or relabeling.
- Exact upstream valuation failure codes remain unchanged. M6 adds only
  `REALIZATION_PENDING` for the ledger disposition and
  `REALIZATION_SCHEDULE_MISMATCH` for an adapter identity/date mismatch; it does not
  collapse distinct price, action, provider, vintage, or numerical failures.
- `gap_count` means unavailable scheduled row slots, not runs. `gap_run_count`, ordered
  `gap_run_lengths`, and `longest_contiguous_segment` are separately retained. No gap
  changes an immutable schedule index or bridges adjacency.
- Ten-session realization continues to require the accepted complete eleven-session
  price grid even though the terminal adjusted-return formula uses its endpoints.

The ordinary Release 1 retail flow remains
`STATIC_TARGET_WEIGHT_RESEARCH`/`RECONSTRUCTED_RESEARCH`. M6 must not invent historical
holdings or falsely create promotion-eligible quantity snapshots. The governance
evaluator accepts exact pre-sealed strict-schedule evidence contracts, but if no actual
strict forward locked holdout exists, the truthful D022 outcome is no selected primary
model and the product remains a research preview.

## D137 one-session statistical and stochastic-evidence clarification

M6-004 exposed exact numerical and lineage choices that D061-D064 required but did not
fully serialize. Under D123, the first unreleased v2 contract is clarified before any
statistical writer exists:

- A terminal evidence package requires at least one complete common one-session
  observation. At zero, evidence generation fails closed with
  `BACKTEST_EVIDENCE_NO_COMMON_OBSERVATIONS`; it does not invent an evidence class.
- Predictive probabilities use a fixed `1e-12` validation tolerance only for the
  `a`, `b`, and `a+b` mass constraints. Exact stored binary64 equality alone defines a
  quantile tie or exception. Boundary randomization draws exactly one float64 uniform,
  uses `U < w`, and never changes an operational exception, score, forecast,
  realization, or visible tail event.
- `BOUNDARY_RANDOMIZATION_MATERIAL_LIMITATION` applies when strict and inclusive
  exception counts lead to different primary-screen bands or different containment of
  nominal tail probability in the exact 95% Clopper-Pearson interval. The randomized
  result remains the calibrated primary count; strict/inclusive results remain
  sensitivity evidence.
- Random draws are fixed to qualified NumPy `SeedSequence`/`PCG64DXSM`: Bernoulli uses
  `n` float64 uniforms; conditional independence uses `Generator.permutation(n)`;
  stationary bootstrap consumes `n` integer starts followed by `n-1` restart uniforms
  and uses the pre-drawn start at each restart. This fixes consumption independent of
  branch outcomes. Empirical intervals use inverse-CDF order statistics without
  interpolation; paired-score p-values use the centered two-sided bootstrap;
  Monte-Carlo standard error uses the realized exceedance fraction; distribution
  checksums hash an algorithm header plus replication-ordered little-endian float64
  values.
- Every boundary row with positive quantile mass retains its exact semantic-stream
  manifest ID. Every adaptive/bootstrap result retains a `stream_manifest_id` that
  commits the ordered per-replication semantic key, initial-state evidence, and draw
  checksum, plus separate requested and used replication counts. A single stream ID
  cannot stand in for an adaptive family.
- Exact count/likelihood values may be descriptive on a gapped sample, with transitions
  only between adjacent schedule indices. Primary LR inference and stationary-
  bootstrap inference require at least 250 complete consecutive observations. Gaps
  therefore never become an inferential sample and always block promotion.
- Holm-adjusted paired-score p-values are diagnostics. The engine emits no binary Holm
  pass/fail decision because adaptive uncertainty was not predeclared at every ordered
  Holm critical threshold.

The v2 observation table therefore appends nullable
`boundary_stream_manifest_id` immediately after `boundary_uniform`. The v2 bootstrap
table replaces ambiguous `stream_identity_id`/`replication_count` with non-null
`stream_manifest_id`, `requested_replication_count`, and `used_replication_count`; the
manifest becomes the final primary-key component. These are corrections to the first
unreleased v2 schema, not a new generation or migration.

## D138 ten-session overlap and paired-vector clarification

M6-005 exposed exact pairing and physical-evidence details that the accepted overlap
policy left implicit. Under D123, the first unreleased v2 contract is clarified before
any ten-session evaluator or writer exists:

- A complete ten-session origin vector contains both the deterministic recursive FHS
  candidate and direct-HS challenger for the same immutable schedule index, confidence,
  portfolio/currency/provider scope, target session, and one shared total-return
  realization. Every required VaR/ES score component must be available. An incomplete
  side excludes the whole origin from paired inference rather than shrinking one
  series independently.
- The complete-vector pair has a canonical `paired_scope_id` committing both ordered
  model/evaluation identities and their common scope. Every
  `SEGMENTED_STATIONARY_BOOTSTRAP` stream key requires that ID in addition to using the
  FHS candidate as the owning model/method; all other purposes require null. This
  prevents a joint-vector stream from colliding with a single-model or different-pair
  resample.
- Contiguous segments are maximal runs of original `expected_schedule_index` values.
  Segments shorter than ten remain descriptive and are excluded from inference. Each
  retained segment consumes a fixed vector of integer starts and restart uniforms,
  wraps only within itself, and keeps its original length. The complete cross-model,
  cross-score vector moves atomically. Every effective block length is capped to its
  segment and retained; no draw or statistic crosses a gap.
- Ten-session empirical intervals use the same inverse-CDF order-statistic convention
  as D137. Cohorts are permanently `expected_schedule_index mod 10`; missing rows never
  renumber a cohort. Each cohort may retain a 95% Clopper-Pearson interval and
  gap-aware LR values as sensitivity evidence, but pooled iid intervals, pooled iid LR
  p-values/traffic lights, binary ES pass/fail, and promotion are structurally
  unavailable.
- The published tier is controlled only by `inferential_origin_count`, using the fixed
  accepted boundaries. If any of the ten immutable cohorts is empty, a nominal deep or
  target tier is capped at `DIAGNOSTIC_EVIDENCE` with
  `TEN_SESSION_EMPTY_COHORT_TIER_CAP`. The uncapped count-derived tier remains retained
  as diagnostic evidence; no missing cohort is fabricated.
- The segment manifest commits every maximal segment and excluded short segment, its
  original indices, complete/inferential counts, per-profile effective block lengths,
  and cap/finding reasons. Bootstrap evidence retains its segment-manifest ID,
  short-segment count/lengths, requested/used replication counts, and per-replication
  stream manifest.

The semantic stream key therefore appends nullable `paired_scope_id`, required only
for segmented ten-session bootstrap. The v2 bootstrap table appends segment manifest,
complete/inferential count, short-segment, effective-block-length, and cap-reason
evidence. The v2 cohort table appends nullable evidence-tier and tier-cap reason. These
are corrections to the first unreleased v2 schema and change no model, realization,
score formula, threshold, generation, or migration.

## D139 joined dashboard and reviewer-report clarification

M6-008 entry review found that D135 fixed the two-package join and generation boundary
but not the exact response, bounded timeline, block, report-schema, or aggregate-status
contract. Under D123, the public V2 contract is frozen before implementation:

- Every M5 class, serialized V1 response, route behavior, report schema/path/template,
  and source locator remains unchanged. The existing exact-attempt dashboard GET
  returns V1 for an exact M5 daily-risk attempt and V2 only for an exact M6 evidence
  attempt. It never resolves a latest or ambient attempt.
- `DASHBOARD_RESPONSE_V2` contains schema version, canonical joined `scope_id`, exact
  current-risk calculation/attempt IDs, exact backtest calculation/attempt IDs,
  aggregate status and persistent warning codes, the existing header shape, and the
  same six ordered sections. `success_headline_allowed` is false when either package or
  the evaluation is partial. Completion and
  `NO_EVIDENCE_OF_MISCALIBRATION` never become pass/safe/accurate/proven or a
  recommendation.
- A V2 source locator is the complete V1 locator plus non-null source alias
  `CURRENT_RISK` or `BACKTEST`. Every displayed V2 scalar, table cell, and timeline
  point has one exact alias-qualified locator and is type/equality reconciled against
  that sealed source. The correlation descriptor names `CURRENT_RISK`; no V1 locator
  changes.
- The Backtesting section uses this closed ordered block registry:
  `BACKTEST_EVIDENCE_SUMMARY`, `BACKTEST_COMPLETENESS`,
  `BACKTEST_PRIMARY_SCREENS`, `BACKTEST_SCORE_COMPARISONS`,
  `BACKTEST_ROLLING_TIMELINES_60_250`, `BACKTEST_REGIMES`,
  `BACKTEST_TEN_SESSION_COHORTS`, `BACKTEST_FAILURE_COUNTS`, and
  `BACKTEST_LINEAGE`. All ten immutable cohorts are represented. Missing, partial, or
  inapplicable evidence remains typed and cannot create a headline.
- Each closed rolling trace selects the latest at most 100 already-stored rows by its
  canonical source key. The response stores total/returned counts and a truncation
  flag. Selection performs no interpolation, aggregation, financial/statistical
  calculation, or gap repair. Charts, when present, use the same stored points and
  include a table/text alternative. V2 independently obeys both 524,288 Unicode-scalar
  and 524,288 UTF-8-byte response limits.
- The join validator independently validates both seals/catalogs and reconciles exact
  calculation, attempt, calculation-manifest, attempt-manifest, checksum-manifest, and
  seal digests. Its scope hashes entered notional/weights, ordered securities and risk
  factors, USD, provider policy and vintage domain, calendar, portfolio/history modes,
  and realization policies from both sources. Any mismatch fails closed; artifacts are
  never copied across packages.
- The joined report is a new profile with exactly `report/report.v2.html`,
  `report/report-context.v2.json`, and `report/report-reconciliation.v2.json`.
  Reconciliation rows add the source alias; context commits both source identities and
  package digests, scope/join ID, and projection digest. Report calculation identity
  commits both source digests, V2 projection digest, template/style/code/lock/profile
  IDs. Attempt identity/time remain absent from rendered artifacts, so a retry is
  byte-identical. The report stays escaped, self-contained, script-free, network-free,
  and storage-free under the existing download controls.

This append-only V2 surface selects, validates, formats, and draws stored evidence
only. It cannot calculate, repair, reinterpret, or promote a model, and it creates no
V1 migration.

## D140 package ownership, logical digest, and status clarification

M6-007 entry review found circular and conflicting physical-package assignments in the
first unreleased v2 sketches. Under D123, package ownership and cross-seal comparison
are clarified before any persistence writer exists:

- A realization child package contains canonical `backtest-realization.v2.json` only.
  The JSON retains the complete source realization, digest, binary64 `scoring_pnl` and
  `realized_loss`, and a canonical single-row logical digest. An available row requires
  all fields and exact `loss = -P&L`; a failed row requires null source/value fields and
  its exact upstream code. The complete uncompressed realization Parquet ledger belongs
  to each evaluation snapshot. Pending creates no child package.
- `BACKTEST_SCHEMA_CATALOG` is the global generation registry only. Each graph-node
  package seals an exact package-local subset containing every and only the schemas
  physically present in that package. Mixed M4/M5/M6 catalogs, manufactured v1 aliases,
  missing entries, and dangling entries fail closed.
- A logical table digest is SHA-256 over canonical JSON containing schema name/version,
  the ordered primary-key field list, and all rows in canonical primary-key order.
  Evaluation and evidence packages must have identical logical digests for copied
  evaluation-table families. Their Parquet bytes may differ only because enclosing
  calculation/attempt metadata differs; each package still retains its own physical
  seal/checksum evidence.
- The dashboard join embedded inside an evidence package cannot hash its own enclosing
  seal. Its `backtest_*` digest fields therefore identify the prior exact sealed
  evaluation package. The enclosing evidence calculation/attempt and seal are supplied
  and validated independently by the exact-attempt route. V2 `BACKTEST` cell locators
  read the enclosing evidence package, whose copied table logical digests must equal
  that joined evaluation package.
- Protocol publication is completed-only. A forecast failed/cancelled child retains a
  sealed nonfinancial context/table. An attempted realization failure retains a sealed
  JSON context; pre-calculation failure remains only a nullable-ID evaluation row. A
  pending evaluation is a terminal operational `PARTIAL`; a `REQUIRE_ALL_MODELS`
  child failure makes the orchestration attempt `FAILED` while valid diagnostic rows
  remain nonfinancial artifacts. Evidence requires complete terminal dispositions and
  zero pending rows; a failed evidence-generation attempt has no evidence artifacts.

All JSON is canonical UTF-8. All Parquet uses the qualified M4 physical profile and
package-local calculation/attempt/schema metadata. Partitioning, ordered keys,
nonempty/noncontiguous parts, exact source-cell reads, and semantic validation fail
closed. Persistence may hash, encode, select by an exact key, and test equality; it may
not derive or repair a financial/statistical value.

## D141 protocol lock, evaluation evidence, and governance clarification

M6-006 entry review found that the original protocol preimage did not commit every
D065 holdout input and that evaluation/evidence references and promotion rows were too
ambiguous for immutable governance. Under D123, the first unreleased v2 contract is
clarified before governance implementation:

- The published `BACKTEST_PROTOCOL` `CalculationIdentity` is itself the sole protocol
  and holdout commitment. A draft is an in-memory builder state only and is not
  publishable, sealable, openable, or executable. Locking creates the calculation once
  and commits the complete schedule plus exact ordered candidate model IDs, families,
  configuration IDs, semantic versions, evaluation methods and roles; retail scope and
  currency; provider, calendar and vintage domain; portfolio/history/forecast modes;
  failure/cache/calibration/realization/scoring/bootstrap/multiplicity/regime policies;
  numerical/dependency/code/configuration identities; root seed; planned comparisons;
  sample/promotion gates; accepted limitations; allowed outcomes; and lock instant.
  Forecast children may reference only that locked calculation.
- Holdout events are append-only `DRAFT -> LOCKED -> OPENED -> SPENT`. The irreversible
  open-and-inspect operation appends `OPENED` and `SPENT` at one canonical instant and
  returns `SPENT` even when evaluation fails. No reopen, reversal, or parameter change
  is possible; a changed protocol is a distinct exploratory calculation.
- Every cross-package child reference is an exact domain key plus a package reference
  containing run type, calculation ID, attempt ID/status, calculation/attempt/checksum
  manifest hashes, seal hash, validated package logical digest, and exact package-local
  schema catalog. Bare attempt-ID lists are removed from the first unreleased schemas.
  This applies once to every direct graph edge: forecast and realization children name
  the protocol; evaluation names the protocol and its children; and evidence names the
  evaluation. Evidence retains the protocol calculation ID as a reconciled grouping
  key and proves the protocol package transitively through the evaluation reference;
  it does not duplicate a second direct protocol package reference.
- For `N` origin indices the full graph contains `6N` forecast children, `2N`
  realization slots, `16N` observation rows, and `26N` forecast risk cells. Counts are
  retained per horizon/scope rather than as ambiguous pooled scalars. Within every
  scope, `scheduled = included + pending + terminal_failed`; all model/common counts,
  gap runs/lengths, and child references reconcile to the same uncompressed schedule.
  Any pending row yields evaluation `PENDING`; otherwise any non-evaluable row yields
  `PARTIAL`; only all-included rows yield `COMPLETE`.
- Terminal evidence is allowed only with zero pending rows and a terminal disposition
  for every required row. A `COMPLETE` evaluation yields `COMPLETED` or
  `COMPLETED_WITH_WARNINGS`; a terminal `PARTIAL` evaluation may yield diagnostic-only
  `PARTIAL` evidence. `PENDING` blocks evidence. Zero common one-session observations
  fails with `BACKTEST_EVIDENCE_NO_COMMON_OBSERVATIONS`. Promotion requires a complete
  evaluation and the complete consecutive all-model common schedule; a partial package
  is always ineligible.
- `promotion-assessment.v2` is a canonical array of exactly the six locked candidate
  rows keyed by horizon, model ID, and evaluation method. Each retains the exact ordered
  eleven D065 gate outcomes and all blocking/material-concern codes. Product runtime may
  emit only `NOT_EVALUATED`, `INELIGIBLE_CONTROL_FAILURE`,
  `INELIGIBLE_EVIDENCE_MODE`, `INSUFFICIENT_EVIDENCE`,
  `EVIDENCE_ELIGIBLE_WITH_MATERIAL_CONCERNS`, or
  `ELIGIBLE_FOR_OWNER_REVIEW`; it cannot emit promoted, retained, rejected, or selected
  outcomes.
- Human governance is deliberately outside the installed runtime package in
  `governance_tools/main_agent_model_decision.py`. Its append-only
  `model-governance-record.v2` constructor requires exact sealed evidence, assessment,
  and independent-audit references; the complete gate table; accepted limitations;
  rationale; review/expiry trigger; a distinct rollback challenger; and optional
  superseded-record identity. It can explicitly record no primary model. It is never
  imported or callable from product application, API, browser, or workflow code.

These corrections add no automatic statistical exclusion or selection. A red primary
screen remains a material concern requiring recorded judgment; an amber or boundary-
sensitive result remains a limitation; and score differences remain diagnostic.

## D142 stored presentation-semantics clarification

M6-008 integration exposed one remaining public-boundary gap: D139 requires the joined
dashboard and report to display the approved cautious interpretation, availability,
and limitations, while presentation is prohibited from recalculating or reinterpreting
backtest evidence. The aggregate interpretation and block-level availability were not
yet owned by a sealed source cell. Under D123, the first unreleased v2 evidence contract
is clarified before any writer exists:

- `backtest-evidence.v2` stores required `aggregate_interpretation` using exactly
  `NOT_ENOUGH_EVIDENCE`, `NO_EVIDENCE_OF_MISCALIBRATION`, `WATCH`, or `CONCERN`.
- It also stores exactly nine unique `presentation_blocks` in D139's fixed order. Each
  row contains its closed block ID, stored availability, canonical sorted-unique reason
  codes, and a nullable value from the same four-state interpretation vocabulary.
- The Backtesting domain assigns these fields from the typed M6-004/M6-005 evidence.
  Summary and primary-screen interpretation is non-null; lineage and count-only blocks
  may use null when a calibration interpretation is structurally inapplicable.
- Persistence validates, seals, and returns the values verbatim. Presentation, API,
  browser, and report code may select and format them but may not derive a replacement
  status or interpretation from counts, p-values, classifications, or missing rows.

This is an append-only clarification to the first unreleased v2 schema. It changes no
statistical formula, screen, evidence tier, claim vocabulary, model outcome, V1
artifact, or presentation order.

## D143 joined-source checksum-manifest clarification

M6-008 integration exposed one final mismatch between D139's exact joined-source
identity and the first unreleased `dashboard-source-join.v2` schema. D139 requires
each source to retain its calculation-manifest, attempt-manifest, checksum-manifest,
and seal digests, but the draft join schema omitted the two checksum-manifest cells.
Under D123, the schema is corrected before any writer or user data exists:

- `dashboard-source-join.v2` adds required SHA-256 fields
  `current_risk_checksum_manifest_digest` and
  `backtest_checksum_manifest_digest` beside the existing manifest and seal digests;
- the `CURRENT_RISK` values identify the independently validated sealed M5 package;
- consistent with D140's self-cycle-free join, the `BACKTEST` join values identify
  the prior sealed evaluation package, while the exact-attempt reader independently
  validates the enclosing evidence package before it exposes a joined result; and
- persistence, presentation, API, browser, and report code compare these stored
  digests exactly and fail closed on absence or mismatch. They may not substitute a
  calculation-manifest, attempt-manifest, or seal digest for a checksum-manifest
  digest.

This corrects only the source-identity completeness of the first unreleased v2 join.
It changes no source package bytes, financial/statistical value, scope rule, route,
V1 artifact, schema version, or package-ownership boundary.

## D144 cycle-free promotion-assessment package

Final persistence integration exposed a second immutable-package cycle. The draft
evidence inventory embedded `promotion-assessment.v2`, while the complete eleven-gate
assessment requires an exact sealed evidence reference and an independent-audit
attestation. Neither can truthfully exist before the enclosing evidence bytes are
sealed and available for review. Replacing that reference with the prior evaluation
would misidentify the evidence actually assessed. Under D123, promotion assessment is
therefore placed on its correct downstream graph edge:

- add the non-snapshot-bound run type `BACKTEST_PROMOTION_ASSESSMENT`;
- a valid assessment is a separate JSON-only sealed package created after one exact
  `BACKTEST_EVIDENCE` package and its independent-audit attestation exist;
- `promotion-assessment.v2` retains one complete canonical assessment with the exact
  sealed evidence reference, protocol/holdout/source/audit identities, and exactly six
  ordered candidate rows containing the eleven D065 gates and runtime-only states;
- the assessment package has its own calculation/attempt/manifests/checksums/seal and
  exact package-local catalog. Valid assessment construction completes operationally;
  candidate blockers and concerns remain assessment content, not attempt failures.
  Invalid construction publishes no assessment artifact;
- `BACKTEST_EVIDENCE` no longer owns or advertises a promotion-assessment artifact.
  Dashboard, API, browser, and report remain evidence-only and do not resolve or expose
  the governance assessment; and
- the offline `model-governance-record.v2` references the evidence and the distinct
  assessment package exactly, reconciles the assessment's source-evidence identities,
  and still requires the independent audit, complete gate table, limitations,
  rationale, review/expiry trigger, and rollback or explicit no-primary outcome.

Product runtime still cannot emit a human decision or `PROMOTED_BY_OWNER`. This moves
only the first unreleased v2 assessment to the first point where its inputs can exist.
It changes no statistical formula, candidate/gate/state vocabulary, evidence value,
dashboard/report contract, schema version, V1 artifact, or migration policy.

## D145 source-explicit joined-scope identity

The first real sealed-graph M6-008 integration exposed two false-equivalence
requirements in D139's draft join. The sealed M5 current-risk context carries exact
holding and benchmark provider-vintage IDs, but no provider-vintage *domain*.
Separately, a valid M5 current-risk result and a valid backtest intentionally describe
different temporal analysis contexts: current risk is a point-in-time target-weight
calculation, while retail diagnostic backtesting is reconstructed target-weight
research and promotion-quality backtesting uses a historical snapshot schedule.
Deriving a domain M5 never recorded, or requiring these mode strings to be equal,
would make lineage false or every lawful join impossible.

Under D123, the first unreleased `dashboard-source-join.v2` contract is corrected as
follows:

- replace the ambiguous `provider_vintage_domain_id`, `portfolio_mode`, and
  `historical_mode` fields with required source-explicit fields
  `current_risk_provider_vintage_id`,
  `current_risk_benchmark_provider_vintage_id`,
  `backtest_provider_vintage_domain_id`, `current_risk_portfolio_mode`,
  `current_risk_historical_mode`, `backtest_portfolio_mode`, and
  `backtest_historical_mode`;
- validate the current-risk fields against the exact independently sealed M5 context
  and the backtest fields against the exact independently sealed protocol. Never
  derive one source's field from the other or require unlike modes to compare equal;
- define the canonical joined `scope_id` preimage to contain all seven fields
  separately, together with the existing entered notional/weights, ordered security
  and risk-factor sets, USD currency, shared provider policy, shared calendar
  identity, and backtest realization-policy IDs;
- continue requiring provider policy, calendar, currency, entered portfolio, ordered
  factors, exact package identities/digests, and the recomputed scope ID to reconcile.
  The recomputed scope must equal both the join field and the protocol's locked
  `retail_portfolio_scope_id`; and
- preserve the M5-derived response header, evidence-only dashboard/report behavior,
  every V1 byte, schema version `2.0`, and the no-migration/no-backfill rule.

This is a lineage correction, not a relaxation: both sources now contribute their
actual sealed dimensions to one scope without inventing equality. It changes no
financial/statistical value, model, provider, instrument, route, response metric,
report calculation, or promotion policy.

## D146 partial current-risk source compatibility

The real joined fixture also exposed a direct contradiction inside the first
unreleased v2 graph. D139 explicitly requires the joined response to handle an exact
sealed M5 current-risk attempt whose status is `PARTIAL`, but the draft
`backtest-evaluation.v2` source reference admitted only `COMPLETED` and
`COMPLETED_WITH_WARNINGS`. That made D139's required partial state impossible even
though M5 partial packages retain validated context, holdings, lineage, and every
available source cell.

Under D123, `source_daily_risk_reference.attempt_status` therefore admits exact
`PARTIAL` M5 attempts in addition to `COMPLETED` and `COMPLETED_WITH_WARNINGS`.
`FAILED` and `CANCELLED` remain forbidden, and the referenced package must still pass
the complete M5 seal, catalog, manifest, checksum, identity, and semantic validation.
A partial current-risk source forces the joined response to `PARTIAL`, keeps its
warning visible, and sets `success_headline_allowed=false`. It does not relabel the
independently computed M6 evaluation or evidence, alter a statistical value, or
change promotion eligibility.

This implements the already accepted D139 behavior and changes only the first
unreleased v2 reference-status enum. It changes no M5/V1 byte, schema version,
migration policy, route, financial convention, or model behavior.

## D147 V2 partitioned source-locator path compatibility

The real sealed-graph projection exposed a final mismatch between D135's accepted
partitioned table paths and D139's first-unreleased V2 source locators. M6 paths use
canonical `key=value` partition segments, while the V2 API and report-reconciliation
path regex inherited V1's character set, which excludes `=`. The persistence locator
correctly resolved the exact sealed cell, but the public projection could not encode
its truthful path.

Under D123, V2 source-relative paths therefore admit `=` in addition to V1's existing
safe character set. The change is confined to `SourceCellLocatorResponseV2` and
`report-reconciliation.v2`; V1 validators, responses, reports, schemas, and bytes stay
unchanged. Existing relative-path checks still reject absolute paths and empty, dot,
or parent segments, and the persistence reader still requires the exact sealed
artifact path, schema, primary key, and field before returning a value. No query,
fragment, backslash, whitespace, or arbitrary URI syntax is admitted.

This corrects only the path vocabulary of the first unreleased V2 presentation and
report contracts. It changes no source cell, artifact path, financial/statistical
value, route, schema version, migration policy, or model behavior.

## D149 derivation-bound calculation and evidence graph

The mandatory M6 audit found that package seals authenticated supplied bytes without
fully proving that those bytes were the outputs of the exact referenced calculations.
Under D123, every M6 graph node is tightened before release:

- the protocol calculation-parameter preimage equals the complete canonical D141 lock
  carried by the protocol document, with no subset or overlap-only comparison;
- forecast and realization inputs/outputs reconcile exactly with their calculation
  identities and referenced source packages;
- one immutable typed domain evaluation result owns its observation and aggregate
  tables. Persistence accepts that result, commits canonical input/output logical
  digests in the evaluation calculation preimage, and may serialize, compare, and
  reject it but may not invent or recalculate a statistical value;
- every observation row reconciles exact source VaR/ES, scoring P&L/loss, exception,
  boundary, and score cells with its exact forecast and realization children and the
  typed domain result; and
- every aggregate, bootstrap, rolling, regime, cohort, failure, interpretation, and
  presentation-semantics row reconciles with the typed domain result and its locked
  policy/stream evidence before sealing or read acceptance. Evidence may copy only an
  already validated evaluation result and must preserve its logical digests exactly.

Any source-value, score, bootstrap-policy, aggregate, interpretation, input-digest, or
output-digest mismatch fails closed. This strengthens derivation truth without changing
an accepted formula, financial convention, V1 artifact, schema major, or package owner.

The typed result carries the canonical `aggregate_calculation_evidence` document and
its digest. That document has exactly the seven aggregate families and admits only the
closed fifteen-value source-kind registry. Each source kind has one exact,
source-specific payload shape and one exact target family; unknown kinds, missing or
extra payload fields, wrong-family placement, and duplicate or omitted sources fail
closed. Named pure projectors regenerate every aggregate row from this already
calculated evidence. The persistence reader validates the evidence digest, runs those
deterministic projectors without replaying any random draw or model calculation, and
requires exact equality with every stored aggregate cell.

Source completeness is independent of the supplied evidence. Construction and read
acceptance derive the canonical expected record-identity set from the sealed protocol
lock, schedule, and observation ledger, then require duplicate-free exact set equality
in every family. The inventory comprises each included one-session scope's fixed
summary diagnostics; its 60/250-session scheduled rolling windows or truthful
no-window sentinel; the three locked regime cells; every locked comparison with its
observation-derived applicable/inapplicable kind; fixed one-session screens and
uncertainty roles plus only observation-eligible comparison bootstraps; both locked
ten-session methods at both confidences across all ten cohorts; and the exact observed
failure-code reduction or `NO_FAILURE` sentinel. A record identity consists of its
source kind, exact scope, and only the source-specific fields needed to distinguish
scheduled records. Omitting, duplicating, adding, or scope-substituting a record fails
before row reprojection, including when the remaining evidence and rows are mutually
consistent.

The typed result recursively canonicalizes its evidence at construction and retains no
caller-owned mutable mapping or sequence. Every serialized evidence payload is a deep,
copy-isolated JSON representation of that canonical snapshot. Mutating an original
input or a previously returned payload therefore cannot change the retained evidence,
its digest, any table, or the result's output logical digest.

Every protocol, forecast, realization, evaluation, evidence, and promotion node uses
its complete node-specific calculation-parameter preimage. Key sets and values are
both exact, so a missing, extra, or substituted parameter is invalid even when the
remaining values and outer seal are internally consistent. Bootstrap rows represent a
genuine no-draw outcome with null stream-manifest and distribution-checksum fields
only when the used replication count is zero; any used draw requires both canonical
digests. Fabricated placeholder identities are prohibited.

## D150 executable locked multiplicity and ten-session paired inference

Opaque planned-comparison IDs are replaced in the first-unreleased protocol by one
canonical ordered comparison registry. Each row names its comparison ID, horizon,
confidence, score, candidate identity, challenger identity, and direction. A paired
calculation must match one registry row exactly, and Holm adjustment requires the
complete locked family for one protocol/horizon/confidence/score—not a caller-selected
subset.

Ten-session paired evidence uses the already accepted maximal-segment, whole-vector,
fixed-consumption stationary draws to produce a centered two-sided paired p-value,
inverse-CDF interval, Monte Carlo uncertainty, per-replication manifest, and the same
adaptive `10_000, 20_000, 40_000, 80_000, 160_000` stopping ladder as the locked
policy. Every planned ten-session comparison then receives the complete-family Holm
adjustment. Caller-selected replication counts, missing family members, pooled iid
draws, and incomplete evidence fail closed. This completes D137/D138 rather than
changing their formulas or promotion meaning.

The Holm raw p-value is not stored or caller supplied. For one-session comparisons it
is a read-only projection of the bound paired screen's p-value; for ten-session
comparisons it is a read-only projection of the bound adaptive bootstrap p-value.
Construction or replacement with an independent raw p-value is impossible, and Holm
changes only the adjusted p-value field. Thus multiplicity results cannot be made from
evidence-disagreeing caller inputs.

## D151 sealed assessment and control-bound human governance

The offline governance constructor consumes the actual sealed evidence and promotion-
assessment packages, validates both packages and their exact references/digests, and
compares the supplied complete gate table field-for-field with the six immutable rows
inside `promotion-assessment.v2`. Candidate rows and human selections bind model ID,
evaluation method, horizon, model semantic version, configuration ID, and fitted-
configuration identity exactly; primary and rollback candidates cannot be substituted.

Every externally established D065 control enters runtime eligibility through a closed
attestation identity containing its candidate scope, evidence/attestation ID, canonical
digest, issuer/control kind, and evaluation instant. Assessment calculation identity
commits those attestations, and candidate gate evaluation rejects missing, duplicated,
mis-scoped, digest-invalid, or unrecognized evidence. Product runtime still emits only
review states; only the excluded offline constructor can record
`PROMOTED_BY_OWNER` or an explicit no-primary outcome.

This closes provenance and substitution gaps without automating promotion, weakening
a gate, or making `governance_tools` importable from the product wheel/runtime.

## D152 absolute SPY regime lineage

SPY regime inputs use absolute `source_schedule_index` plus exact session dates, never
the protocol-local `expected_schedule_index`. For any forecast origin—including origin
zero—the regime window is the latest 60 eligible finalized XNYS SPY returns strictly
before that origin, in consecutive absolute source/date order. Missing, duplicated,
nonconsecutive, same/future-session, or scope-mismatched observations make the regime
unavailable; they are never shifted, filled, or relabeled.

## D153 protocol-child lock and one-session public bounds

Every per-session fit child inherits the protocol's exact dependency-lock ID; a caller
cannot provide a different lock and any mismatch is rejected before cache-key creation
or fit. Public `start_target_date` and `end_target_date` reconcile with the inclusive
one-session target schedule fixed by D135, while ten-session targets retain their own
later realization dates and cannot redefine the protocol bound. These corrections
change no target session, cache semantics, or schema version.

## D162 confidence-qualified cohort projection

The D161 full composition produces 40 valid ten-session cohort rows: two accepted
methods by two confidence levels by ten immutable cohort indices. The sealed rows and
their source locators already contain `confidence_level`, but the joined dashboard
projection originally omitted that field. Consequently, two different confidence
scopes for the same method/cohort appeared identical to a user even though their
sealed primary keys differed.

Under D123, the existing `DASHBOARD_RESPONSE_V2` cohort table therefore projects the
stored `confidence_level` immediately after `cohort_index` and before schedule counts.
The browser labels the field `Confidence`, and the joined reviewer report consumes the
same exact projection. This changes neither response/schema version nor table-row
identity/order. It adds no presentation math and changes no origin, confidence,
exception, score, tier, financial value, statistical formula, source locator, V1
artifact, persistence schema, or migration rule.

The D161 focused independent re-audit accepted this D162 projection with **PASS WITH
LIMITATIONS** and no findings; the retained limitations are recorded in the Feature
Integration Gap Gate and do not alter M6 financial semantics.

## Consequences

- The generation-2 boundary makes the accepted post-DR-09 semantics explicit without
  pretending an unreleased v1 implementation existed.
- Separating total-return realization prevents a high-consequence HPL misstatement.
- A joined two-package presentation adds validation work but keeps each financial cell
  under its original immutable calculation identity.
- Per-replication semantic keys cost more identity records but make adaptive extension
  exactly reproducible and parallel-order invariant.
- Replayed retail history can deliver useful diagnostics immediately, but it cannot
  support primary-model promotion.

## Rejected alternatives

- **Implement the old `.v1` sketches.** Rejected because they predate the accepted
  ten-session realization and joined-source requirements.
- **Store ten-session adjusted return as HPL.** Rejected because it violates D025 and
  D099.
- **Mutate or copy M5 artifacts into evidence.** Rejected because it breaks source
  identity and seal truth.
- **Choose the latest matching attempt.** Rejected because it is non-deterministic and
  can cross portfolio/provider scope.
- **Use asymptotic-only tests or ordinary iid ten-session tests.** Rejected by the
  accepted finite-sample and overlap-aware policies.
- **Let runtime promote.** Rejected by D065/D123.

## Residual limitations

M6 evidence is synthetic/network-isolated locally. Wider pinned-runtime, installed-
wheel, provider-contract, and release-bundle evidence remains assigned to M7. Static,
replayed, reconstructed, and ten-session evidence remains promotion-ineligible by
design, not as an implementation limitation.
