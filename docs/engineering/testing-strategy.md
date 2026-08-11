# Testing Strategy

## Purpose

Tests are executable evidence for accepted requirements. They must prove financial
semantics, point-in-time integrity, deterministic identity, model behavior, failure
handling, artifact integrity, and report reconciliation. Statistical sophistication
never substitutes for direct tests of inputs, signs, lineage, or controls.

Application tests are added only after implementation is authorized. This document
preserves the evidence catalog accepted in D031–D075 and adds the **accepted** future
catalog from DR-09/D087–D107 and ADR-0005–ADR-0007, approved 2026-08-08. Design
baseline `b4aed678ebe3ca518fb6676eb991702894fe9047` was owner-confirmed on 2026-08-08,
and separate commit `4c5e47693f6482d781bb1bbb23886044d5606b65` closed the
design-finalization gate and Phase 0. The
[pre-M1 dependency qualification](pre-m1-dependency-qualification.md) is **PASS**:
technical checks passed and the mandatory independent read-only audit returned PASS
with no findings. Qualification commit
`15c96cc4388564868fe15abee900616dc870b490` is the M1 entry baseline. M1-001 is
complete. M1-002 now adds fixture-driven tests for exact closed tokens, distinct stable
codes, every attempt-state pair, availability mappings, and warning/failure/partial
precedence. After correcting the first audit's plain-string finding, 25 focused and 64
full tests pass with 100% M1-002-module and 99.47% package coverage. Local gates and
documentation synchronization pass; focused re-audit returned PASS WITH LIMITATIONS
with no findings. M1-002 is complete. M1-003 and later behavior/tests have not started.

D117/[ADR-0009](../adr/0009-analytical-delta-t.md) amends the accepted future evidence
catalog: Student-t is tested as deterministic analytical delta-t semantic major 2,
not as a Monte Carlo scenario method. Historical semantic-major-v1 Student-t Monte
Carlo fixtures may be retained only as migration/readability evidence under their old
identifiers.

The pre-M1 checks prove locked wheel availability, installation, dependency-graph and
import health, the existing package smoke baseline, supply-chain state, and browser-
engine launch/render capability. They do not prove accepted application semantics.
Financial, data, lineage, API, accessibility, security, and statistical wrapper tests
remain M1 items because application tests were prohibited before qualification. This
deliberate deferral is not a pre-M1 qualification failure and must not be converted
into a claim that the future behavior is already verified.

## Evidence layers

### Unit tests

Use small deterministic fixtures to verify:

- schemas, strict configuration, identifiers, and validation;
- retail amount/ticker/weight intent and exact decimal allocation;
- provider resolution, acquisition request/attempt identity, cutoff/issue/deadline,
  freshness, history-origin, and cache policy;
- local API/workflow states, typed errors, cancellation, partial results, and sealed
  source-cell compatibility;
- calendar/time and as-of eligibility;
- returns, current/scenario valuation, corporate actions, and HPL;
- P&L, loss, VaR, ES, and contribution conventions;
- canonical identity and status transitions;
- covariance and random-stream utilities;
- GJR/GARCH recursion and parameter constraints;
- deterministic FHS row/block enumeration and direct-HS ten-session control;
- backtesting counts, formulas, states, and reason codes.

### Integration tests

Verify complete bounded flows:

- retail intent through provider resolution/acquisition to immutable canonical
  snapshots, using synthetic/shareable provider responses;
- retained local quantity-snapshot inputs to their separately identified research
  snapshots;
- as-of selection to returns and reconciled current valuation;
- loopback workflow/API to sealed-result presentation with no browser financial math;
- each model output through shared valuation/risk contracts;
- daily calculation to sealed, content-addressed artifacts;
- backtest protocol to separate forecasts, realizations, evaluation snapshots, and
  terminal evidence;
- stored result tables to reconciled self-contained HTML;
- dashboard success/warning/partial/failure/stale/cancel/retry/report/refresh/reload
  states, including accessible equivalents;
- retry, resumption, migration, rollback, and hotfix derivation without mutation.

### Statistical tests

Use synthetic distributions with known properties, deterministic semantic streams,
declared sample sizes, and justified tolerances. Verify:

- normal moments, quantiles, covariance, and analytical convergence;
- weighted VaR/ES behavior;
- covariance shrinkage and health thresholds;
- GJR/GARCH calibration and conditional variance;
- FHS residual normalization, exact 1D row enumeration, exact recursive 10D block
  enumeration, and direct-HS ten-session control;
- analytical delta-t covariance matching, closed-form tails, Euler contributions, and
  fitted degrees of freedom;
- normal-Monte-Carlo precision and replication allocation;
- backtest finite-sample reference methods and stationary-bootstrap behavior;
- overlapping ten-session realization delay, dependence-aware bootstrap, staggered
  cohorts, paired scores, and evidence tiers.

Tests must not place a pass/fail boundary inside ordinary Monte Carlo noise. Every
stochastic assertion records the generator/version, root seed, semantic stream key,
sample size, expected property, tolerance derivation, and observed error.

### Regression tests

Use small, inspectable, deliberately versioned golden evidence:

- long-only diversified portfolio;
- retail exact-weight/amount portfolios at the one- and 100-row boundaries;
- concentrated portfolio;
- market-neutral long/short portfolio;
- cash-only validation/valuation fixture;
- corporate-action and data-quality fixtures;
- synthetic dependent returns and crisis-like regimes;
- sealed result/report packages without private or licensed data;
- synthetic provider responses, workflow/API results, and accessible dashboard states
  without credentials or licensed raw data.

A golden update requires the accepted decision or defect reference, independent
reconciliation, and review of every changed value. Regeneration is never approval.

## Time, data, portfolio, and valuation evidence

Tests must prove:

- timezone-naive input and non-session as-of values fail;
- early closes, holidays, weekends, and daylight-saving transitions follow the
  versioned `US_EQUITIES` calendar;
- the calendar is constructed with D108's fixed `1970-01-01` through `2100-12-31`
  support domain, the bounds appear in its version identity, and first/last/outside-
  range behavior cannot drift with the wall-clock date;
- the target session maps to its immediately preceding regular forecast session;
- exact source decimals and normalized identifiers produce deterministic hashes;
- reordered portfolio rows preserve snapshot identity, while a business-value change
  changes it;
- duplicate security IDs and zero quantities fail without silent aggregation;
- a cash-only snapshot is allowed only in its accepted validation/valuation contexts;
- position marks reconcile exactly to the eligible raw close;
- adjusted closes construct returns but never replace the authoritative current raw
  mark;
- `STRICT_POINT_IN_TIME` and `RECONSTRUCTED_RESEARCH` choose the correct vintages and
  mandatory labels;
- no missing observation is filled, interpolated, or silently dropped;
- 3-session warning and 5-session failure stale-price controls match hand fixtures;
- the 25% absolute log-return review trigger is exact;
- the 750-observation shared minimum and 1,250-observation model window select the
  expected aligned dates;
- splits and dividends apply in canonical effective order from explicit lineage;
- missing, duplicated, late, or ambiguous corporate actions fail;
- long, short, cash, split, dividend, combined-action, and all-profitable scenarios
  reconcile independently in both decimal source semantics and binary64 calculations;
- `RETAIL_WEIGHT_PORTFOLIO_V1` accepts only a positive USD decimal with at most 18
  significant digits and no more than two fractional digits, and 1–100
  distinct positive supported long-only ticker weights summing exactly to one after
  decimal normalization;
- the engine never normalizes weights, infers cash, aggregates duplicates, substitutes
  listings, or sends amount/weights/analytics/results to the provider;
- ticker intent resolves to immutable OpenFIGI composite identity only after exact
  OpenFIGI/Tiingo common-stock agreement. Ambiguous, inactive,
  history-discontinuous, unsupported, missing-FIGI, or cross-source-inconsistent
  matches fail; user ETFs/ETPs and SPY fail while exact pinned system SPY succeeds;
- canonical snapshot identity is independent of provider response-row order while raw
  response digests and acquisition attempts preserve actual bytes/operations;
- `market_data_cutoff` is the selected official session close,
  `forecast_issued_at` is the later actual seal instant, and the next-open forward
  deadline cannot be conflated or fabricated; late forecasts are research-only;
- `historical_mode` remains closed to `RECONSTRUCTED_RESEARCH` or
  `STRICT_POINT_IN_TIME`; required `history_origin` and display labels distinguish
  current provider reconstruction, prospective engine archive, and external archive;
- `STATIC_TARGET_WEIGHT_RESEARCH` reconstitutes input amount/weights at each forecast
  origin; one-session `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D` and ten-session
  `STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION` remain separately
  identified, unpooled wealth processes and never claim actual historical holdings or
  performance;
- provider corrections create new acquisition/snapshot identity without rewriting or
  upgrading earlier reconstructed evidence;
- fresh-acquisition failure can expose only one named valid sealed cache candidate;
  consent is rejected after the earlier of three completed US-equity sessions or seven
  calendar days, and consent creates distinct identity plus `STALE_CACHED_DATA`;
- D114 cache fixtures independently prove exact Eastern session/day ages, cutoff and
  deadline equality, delayed-consent expiry recheck, failed-current-request binding,
  payload corruption rejection, complete/valid/sealed state, exact provider-policy/
  security-scope match, and no price/action-provider mixing; and
- sector concentration remains `NOT_AVAILABLE` under `TIINGO_EOD_V1`, with no ticker-
  derived or silently sourced taxonomy.

### M1-001 evidence implemented

The shareable `m1_001_domain_primitives.v1.json` fixture and focused tests now prove
the first subset above: Independence Day non-session behavior, daylight-saving UTC
boundary shifts, the post-Thanksgiving early close, exact close validation, aware-
instant canonicalization, exact/non-finite decimal boundaries, NFC/case/control rules,
canonical JSON bytes and fixed SHA-256 identity, row-order invariance, semantic array
order, changed-business-value identity, duplicate-key failure, D108 fixed-bound and
first/last/outside-range calendar behavior, and rejection of invalid canonical values.
Portfolio/snapshot identity, data vintage, valuation, and model evidence remain owned
by later accepted items.

### M1-002 evidence implemented

The shareable `m1_002_vocabulary.v1.json` fixture and focused unit tests enumerate all
accepted closed tokens, valid attempt transitions, model-status availability mappings,
finding-precedence cases, and deliberately invalid tokens/codes. They exhaust all 49
attempt-status pairs, prove order-independent terminal-status derivation, distinguish
all-failed from mixed partial outcomes, and reject aliasing, trimming, case repair, and
cross-enum token confusion. The implementation is deterministic and performs no I/O.

## Identity, configuration, workflow/API, status, and CLI evidence

Tests must prove:

- source-file formatting and row order do not change content identity;
- snapshot, configuration, code-source, model, fitted-model, calculation, and attempt
  identities include exactly their accepted deterministic payloads;
- the calculation ID hashes the non-circular identity payload and matches its directory;
- separate attempts for identical inputs retain one calculation ID and distinct attempt
  IDs;
- one canonical provider request has an `acquisition_request_id`, every network effort
  has a unique `acquisition_attempt_id`, and both remain distinct from `workflow_id`,
  downstream `calculation_id`, and financial `attempt_id`;
- identical acquisition requests may return corrected bytes/content without violating
  deterministic financial identity; only validated canonical content determines
  snapshot IDs;
- model-free foundation calculations contain no invented model or RNG fields;
- configured-model IDs do not collide for distinct family/version/configuration/code
  payloads;
- every valid run type accepts its required parameters and generic/unknown run types
  fail;
- dirty source is rejected for accepted evidence while labeled development evidence
  retains complete source-tree lineage;
- strict configuration rejects unknown keys, duplicate keys, invalid enums, ambiguous
  numerics, and hidden deterministic environment overrides;
- all status, availability, finding, failure-policy, and exit-code transitions are
  exhaustive;
- `REQUIRE_ALL_MODELS` and `ALLOW_PARTIAL_MODELS` retain distinct outcomes;
- CLI standard output validates against its schema and does not leak credentials or
  uncontrolled traces;
- every local API request/response validates against its accepted version, valid
  workflow transitions are exhaustive, and typed errors remain stable;
- contract coverage includes provider connection status and ephemeral credential
  setup/removal, portfolio validation/resolution, workflow creation/status/events,
  `AWAITING_STALE_CACHE_CONSENT`, exact stale-snapshot consent, cancellation, exact
  sealed-attempt dashboard reads, report rendering, and immutable attempt status;
- cancellation stops unstarted work but never deletes/mutates sealed children; retries
  preserve every acquisition and financial attempt;
- dashboard endpoints serve only compatible sealed results and every displayed
  financial value identifies its source cell without recalculation;
- missing required ten-session history, deterministic FHS, or direct-HS control yields
  a sealed `PARTIAL` result with a persistent banner and no success headline;
- report commands consume stored results and never recalculate market risk;
- retries and resumption preserve all prior immutable attempts.

## Risk primitives, covariance, simulation, and contribution evidence

Maintain independent fixtures proving:

- empirical inverse-CDF weighted VaR at exact ties and unequal weights;
- weighted ES consumes exactly the required tail mass, including a fractional boundary
  scenario;
- public VaR/ES flooring never changes raw quantiles, raw tail membership, HPL, or
  model backtest statistics;
- analytical normal VaR, ES, and additive contributions match hand calculations;
- Ledoit-Wolf covariance and every recorded matrix diagnostic match an independent
  implementation;
- accepted positive-definite, warning, ill-conditioned, and invalid covariance
  boundaries are exercised on both sides;
- invalid covariance never receives silent clipping, jitter, or repair;
- `PCG64DXSM` semantic child streams reproduce independently of enabled-model order and
  worker count;
- random draw consumption is versioned and batch invariance is tested wherever promised;
- scenario weights are finite, non-negative, explicitly stored, and sum to one within
  the accepted tolerance;
- non-finite scenarios, asset-order mismatches, duplicate scenario IDs, and overflow
  fail closed;
- every registered family/method/capability pair returns the correct discriminated
  output and rejects invalid stream or exposure inputs with stable codes;
- model code never values a portfolio or derives a current mark;
- analytical-normal, analytical-delta-t, historical, and FHS contribution sums
  reconcile to raw portfolio risk under their accepted methods.

FHS v2 and `DIRECT_HISTORICAL_10D_CONTROL` are deterministic enumerations, not
stochastic production profiles. They must not carry random-stream, replication,
requested-scenario-count, or `PRECISION_PASS` fields. Analytical delta-t has the same
prohibitions and also has no scenario or empirical-tail output. The replication gates
below continue only for normal-MC validation under the accepted stochastic contract.

For the normal-MC stochastic profile, verify exact allocation of total scenarios over
20 deterministic replications:

```text
base = N // 20
remainder = N % 20
n[r] = base + 1{r < remainder}
```

Scenario IDs and pooled ordering must be stable. VaR at 95%, 97.5%, and 99% and ES at
97.5% and 99% must exercise:

```text
n[r] * (1 - maximum_requested_confidence_level) >= 20

VaR_tolerance = max(0.02 * abs(T_pooled), 0.0001 * gross_market_exposure, 1 USD)
ES_tolerance  = max(0.05 * abs(T_pooled), 0.0002 * gross_market_exposure, 1 USD)

h = t_(0.975, 19) * sample_std(T_r) / sqrt(20)
h <= tolerance
abs(T_pooled - mean(T_r)) <= max(h, tolerance)
```

Gross market exposure excludes settled cash. Fixtures must cover the precedence
`NONFINITE`, `INSUFFICIENT_REPLICATION_TAIL`, `INTERVAL_TOO_WIDE`,
`POOLED_REPLICATION_MISMATCH`, then `PRECISION_PASS`. A 99% request therefore needs at
least 2,000 scenarios in each replication. Normal Monte Carlo must pass the same generic
precision gates and converge to analytical delta-normal VaR and ES within the accepted
tolerances.

## Conditional-volatility and advanced-model evidence

### GJR-GARCH and symmetric GARCH

- GJR-GARCH(1,1) and GARCH(1,1) recursions match hand-calculated multi-step fixtures.
- `omega > 0`, non-negative `alpha`, `gamma`, and `beta`, and
  `alpha + beta + gamma/2 <= 1 - 1e-6` receive boundary tests.
- The `> 0.999` near-integration warning boundary is tested on both sides.
- Unbiased presample variance and fixed zero conditional mean match the accepted
  likelihood/recursion convention.
- All four accepted starts, initialization floor behavior, 2,000-iteration cap,
  `1e-9` relative objective tolerance, lowest-objective selection, and start-number
  tie-break are deterministic.
- Solver failure, non-finite likelihood, invalid parameters, non-positive recursion, and
  non-finite one-step forecast are hard failures.
- Residual moments, lag-10/20 residual and squared-residual diagnostics, Ljung-Box,
  ARCH-effect, objective-per-observation, and boundary warnings reconcile independently.
- Absolute residual mean above `0.05`, residual sample variance outside `[0.8, 1.2]`,
  diagnostic p-values below `0.01`, and non-negativity-boundary distance within `1e-6`
  produce their accepted warnings without becoming silent repairs.
- Failed calibration emits no standardized residuals, forecast, scenarios, or stale
  state.
- Symmetric GARCH is attempted only after complete GJR failure and only when explicitly
  enabled; it records `SYMMETRIC_GARCH_CALIBRATION_FALLBACK`.
- No EWMA, constant variance, prior-date fit, or other-security fit can enter the
  fallback path.

### Filtered Historical Simulation

- Raw standardized residuals use the aligned fitted conditional variance.
- Per-column centering and sample-standard-deviation scaling use denominator `n-1`.
- Normalized mean and sample variance reconcile to zero and one within `1e-12`.
- Zero/non-finite residual scale and insufficient aligned residual history fail.
- `DETERMINISTIC_FILTERED_HISTORICAL_1D` enumerates every complete same-date normalized
  residual row exactly once, in source-session order, at equal weight and never
  independently selects asset residuals.
- One-session reconstruction matches
  `r*[t,i] = sqrt(h[T+1,i]) * Z[t,i]` for every row, with exact source-session lineage.
- `DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D` requires the latest 1,250 aligned
  rows to be consecutive eligible US-equity sessions and enumerates the resulting
  exact 1,241 chronological, overlapping, non-circular ten-row blocks once; any gap
  makes the ten-session capability unavailable and rows/factors are never selected
  independently.
- Hand fixtures prove every step of GJR/GARCH variance recursion, leverage-indicator
  update, symmetric-fallback `gamma = 0`, intermediate state, ten-return aggregation,
  compounding/overflow behavior, and terminal valuation.
- Both methods use equal empirical weights, zero drift, no replacement/bootstrap point
  estimation, no RNG, no requested scenario count, no replication, no circular wrap,
  no square-root-of-time scaling, and no within-horizon rebalancing.
- One-session reduction and worker/order/retry invariance reproduce the same logical and
  promised byte artifacts under one execution profile.
- FHS semantic-major-2 identity includes horizon, enumeration/block policy,
  conditional-variance recursion, residual order, and tail policy; v1/v2 evidence is
  never pooled.
- With the required latest 1,250 consecutive complete residual rows, exactly 1,241
  ten-row blocks exist: the 99% VaR is
  the 13th-worst loss and the 97.5% ES consumes 31 full worst scenarios plus 2.5% of
  the 32nd scenario. Exact weighted VaR/ES and disclosed effective tail mass must
  reconcile without integer rounding.
- Tail evidence records distinct source clusters and earliest/latest blocks so exact
  determinism is never described as independent or fine-grained extreme-tail evidence.
- Any symmetric fallback produces `COMPLETED_WITH_WARNINGS` and is excluded from
  promotion evidence.

### Direct Historical Simulation ten-session control

- `DIRECT_HISTORICAL_10D_CONTROL` is mandatory whenever the accepted ten-session FHS
  result is required.
- It uses the same latest 1,250 consecutive aligned sessions and enumerates the
  resulting exact 1,241 chronological, overlapping, non-circular ten-session blocks
  from the complete aligned observed return matrix, sums each factor's returns, applies
  the terminal total-return relative to the same frozen starting allocation, and uses
  equal empirical weights.
- Whole-capability gap invalidation, exact count/order/weight, cross-asset complete-row integrity,
  positive-price long-only loss bound, terminal valuation, and source-block lineage
  match hand fixtures.
- It contains no volatility filter, variance recursion, RNG, drift, resampling,
  square-root scaling, circular wrap, or within-horizon rebalancing.
- It receives the same ten-session 99% VaR and matching 97.5% VaR/ES grid and forecast
  schedule as deterministic FHS, but retains a distinct method/profile identity; the
  dashboard displays their dispersion and never substitutes or averages them.
- It is not the withdrawn/superseded DR-08 `MANAGEMENT_HS_10D_99` proposal and cannot
  share that proposal's evidence or claims.
- Both ten-session methods are scored only against the provider-reinvested
  `STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION`; a multi-session fixture
  with a pre-terminal cash dividend and later price move proves it differs from D025
  cash HPL and that identities/ledgers are never reconciled or pooled.

### Parametric multivariate Student-t

- The registered `STUDENT_T/ANALYTICAL_DELTA_T` capability emits `ANALYTICAL_RISK`
  under semantic version `2.0.0` and rejects the legacy method for new requests.
- One-asset and two-asset fixtures independently reproduce analytical VaR and ES from
  `s = sqrt(x' C x) * sqrt((nu - 2) / nu)`, the Student-t quantile, and density.
- The fitted multivariate scale is exactly `S(nu) = ((nu - 2) / nu) * C`; tests reject
  treating covariance `C` itself as the Student-t scale or applying the factor twice.
- Portfolio projection is tested directly: `x'R` has univariate Student-t scale
  `sqrt(x' S(nu) x)` for nonzero frozen exposure `x`.
- Conditional likelihood recovers known `nu` within a declared finite-sample tolerance.
- Optimization is deterministic on `2.05 <= nu <= 200`.
- An optimum at or within `0.01` of the lower bound fails; `2.05 < nu <= 2.5` produces
  the severe warning; `nu >= 100` produces the normal-limit warning; an optimum within
  `1` of the upper bound and a flat profile produce their accepted warnings.
- Invalid covariance/Cholesky, unsuccessful/non-finite optimization, and prohibited
  Gaussian, fixed-`nu`, or prior-fit substitution fail.
- Raw analytical VaR and ES match independent reference calculations across accepted
  confidence levels, and the high-`nu` result approaches analytical delta-normal.
- Euler factors `a_i = x_i (Cx)_i / (x'Cx)` sum to one; signed position and group VaR/ES
  contributions sum to their raw portfolio measures, hedges may contribute negatively,
  settled cash contributes zero, and zero-variance portfolios return all zeros.
- Public flooring affects only public portfolio VaR/ES; it never alters raw analytical
  measures or signed additive contributions.
- The evaluator rejects scenario count/profile, batch size, random stream, seed,
  replication, and precision-policy inputs and emits the exact analytical
  not-applicable reason codes for scenarios, empirical tails, RNG, Monte Carlo
  precision, and any retained legacy scenario-contribution field, including
  `ANALYTICAL_METHOD_HAS_NO_SCENARIO_CONTRIBUTIONS` for the latter.
- Repeated evaluation is exact under one numerical execution profile and does not
  consume or persist any random-stream or scenario artifact.

Every fit, residual table, applicable scenario, and diagnostic must exclude future data
and carry complete return-snapshot, configuration, code, and dependency lineage.
Random-stream lineage is mandatory only for methods that declare stochastic capability.

## Walk-forward lifecycle and ledger evidence

Tests must prove:

- inclusive target dates schedule only valid sessions and use the prior regular session;
- `HISTORICAL_SNAPSHOT_SCHEDULE` rejects missing, duplicate, late, inferred, or
  carried-forward portfolios;
- `STATIC_QUANTITY_RESEARCH` re-marks the declared composition, always displays
  `STATIC_PORTFOLIO_RESEARCH`, and cannot enter promotion evidence;
- `STATIC_TARGET_WEIGHT_RESEARCH` reconstitutes the input amount/weights at every
  origin, preserves the applicable horizon-specific realization identity, uses
  `historical_mode = RECONSTRUCTED_RESEARCH` with the applicable `history_origin`, and
  cannot enter promotion/production-validation evidence;
- `EVERY_FORECAST_SESSION` recalculates all fits;
- fit-cache reuse occurs only for byte-equivalent deterministic inputs, including exact
  code-source and dependency identity;
- no latest-successful or stale-state lookup exists;
- a `BACKTEST_PROTOCOL`, forecast, realization, evaluation snapshot, and terminal
  evidence form separate sealed calculations;
- pending realizations create later immutable evaluation snapshots and never mutate a
  forecast or prior evaluation;
- valid completed children resume by expected calculation ID/hash, while failed and
  cancelled attempts remain immutable;
- the ledger preserves every target, model, level, status, disposition, attempt link,
  and reason code;
- every summary reconciles scheduled, available, included, failed, pending, common-set,
  contiguous-segment, and gap counts;
- missing rows break transition adjacency and every overlapping rolling window;
- paired comparisons use the exact common date set and promotion requires a complete
  common schedule;
- one- and ten-session forecasts, realizations, ledgers, scores, evidence modes,
  provider vintages, portfolio modes, and model versions are never pooled;
- a forward one-session forecast seals before the next target open and a ten-session
  forecast targets the tenth following eligible session from the same origin;
- overlapping ten-session realizations remain pending until the tenth target is
  eligible, create later immutable evaluations, and never leak a partial forward path;
- deterministic FHS and direct-HS control use the same eligible origins and complete
  same-origin vectors for paired inference;
- a missing required ten-session method/history produces `PARTIAL`, preserves only
  explicitly labeled one-session detail, and cannot produce a success headline or
  release/promotion evidence.

## Coverage, score, and bootstrap evidence

Independent fixtures must cover:

- realized loss, raw quantile, non-negative public VaR, model exception, public-limit
  breach, and exact equality behavior, including negative raw VaR;
- strict, inclusive, and deterministic randomized-boundary counts for analytical and
  finite weighted distributions;
- stored `a`, `b`, `w`, uniform draw, semantic stream, and
  `BOUNDARY_RANDOMIZATION_MATERIAL_LIMITATION`;
- Clopper-Pearson endpoints for zero, interior, and all exceptions;
- Kupiec `LR_uc`, Christoffersen transition counts/`LR_ind`, and `LR_cc`, including
  zero-log-zero behavior;
- fixed-gap Bernoulli bootstrap for `LR_uc`/`LR_cc` and fixed-exception-count conditional
  permutation for `LR_ind`;
- the exact 100,000→200,000→400,000→800,000→1,600,000 deterministic extension rule,
  99% Monte Carlo intervals, and uncertain classification;
- zero/all exceptions, zero transition rows, sparse transitions, fewer than two
  adjacent observations, `n < 250`, and `n*p < 10`;
- asymptotic p-values remain unavailable unless applicable null expected transition
  counts are at least five and every fitted transition probability is strictly
  interior;
- strict prohibition of pseudo-counts, continuity correction, smoothing, or deletion;
- red/amber/non-rejection bands and the `UNADJUSTED_MULTIPLE_DIAGNOSTIC` label;
- exception runs, durations, excess loss, and defined/undefined breach ratios;
- hand-calculated quantile score, loss-domain FZ0, fractional `J`, Z1, and Z2;
- non-positive or inconsistent ES availability/error behavior;
- stationary bootstrap circular/geometric indexing, expected block length
  `max(2, ceil(n^(1/3)))`, and same-date vector resampling;
- fixed-seed paired-score and Z2 results, half/double block sensitivity, and the exact
  10,000→20,000→40,000→80,000→160,000 Z2 extension rule;
- separation of backtest time-series uncertainty from per-forecast numerical
  uncertainty;
- the pooled overlapping ten-session ledger reports descriptive exception count/rate,
  severity, loss/VaR, predictive-boundary randomization, quantile score, FZ0, and Z1/Z2
  but emits no pooled iid exact interval, ordinary iid Kupiec/Christoffersen p-value, or
  traffic-light label;
- `OVERLAP_AWARE_SEGMENTED_STATIONARY_BOOTSTRAP_10D_V1` partitions contiguous
  eligible-origin segments, resamples complete same-origin model/diagnostic vectors
  together, restores each segment to its original length, wraps only within that
  segment, and never bridges a missing/ineligible origin;
- segments shorter than ten remain descriptive but are excluded from inference with an
  explicit count; `complete_origin_count` retains every complete vector while
  `inferential_origin_count` sums only observations in contiguous segments of length at
  least ten; both counts are sealed, and for `n = inferential_origin_count` the default expected block length
  is `max(10, ceil(n^(1/3)))`, capped per segment, with sensitivity
  `max(10, ceil(default/2))` and `min(n, 2 * default)` under the same cap;
- ten staggered non-overlapping cohorts use immutable
  `expected_schedule_index mod 10`; missing/failed/cancelled/pending/excluded slots
  preserve their indices, complete rows are never renumbered after a gap, and each
  cohort retains exact count/interval/gap evidence plus sensitivity-only iid-reference
  diagnostics;
- paired deterministic-FHS/direct-HS score differences preserve common origins and a
  predeclared family/multiplicity policy;
- ten-session ES emits no binary pass/fail and no automated promotion path.

## Regime, holdout, and promotion evidence

Tests must prove:

- regime volatility uses only the latest 60 eligible returns known at forecast time and
  annualizes by `sqrt(252)`;
- at least 750 pre-evaluation trailing-volatility observations determine the one-third
  and two-thirds non-interpolated thresholds;
- thresholds are frozen and hashed before holdout opening;
- boundary assignments, missing reference data, and cells below 250 observations follow
  their accepted states: lower is inclusive for low, upper is inclusive for normal, and
  only values above the upper threshold are high;
- 60/250 rolling windows use the expected schedule and gaps create
  `INCOMPLETE_WINDOW`;
- evidence classes change exactly at 250 and 1,000 complete common observations;
- ten-session evidence tiers use only `inferential_origin_count` and change exactly at
  250, 1,000, 2,500, and 5,000: `NOT_ENOUGH_EVIDENCE`, `LIMITED_EVIDENCE`, `DIAGNOSTIC_EVIDENCE`,
  `DEEP_DIAGNOSTIC_EVIDENCE`, and `TARGET_DIAGNOSTIC_DEPTH`; every tier remains
  diagnostic and promotion-ineligible; both counts render, and an empty cohort caps the
  result below `DEEP_DIAGNOSTIC_EVIDENCE`;
- evidence feasibility accounts for the 1,250-session initial fit and final ten-session
  realization horizon rather than advertising an unreachable tier;
- promotion requires at least 1,000 consecutive complete common sessions and retains
  the 1,250-session target;
- holdout transitions allow only `DRAFT -> LOCKED -> OPENED -> SPENT`;
- changing candidates, dates, configuration, metrics, or gates after opening cannot
  produce held-out evidence on the spent sample;
- every D065 hard eligibility gate can independently block owner review while retaining
  diagnostic evidence;
- a red screen creates `MATERIAL_STATISTICAL_CONCERN` without becoming an automatic
  family-wise or eligibility decision;
- no automated path can create `PROMOTED_BY_OWNER`;
- no ten-session path can emit `PASSED`, `SAFE`, `ACCURATE`, or `PROVEN`; permitted
  user-facing calibration states remain `NOT_ENOUGH_EVIDENCE`,
  `NO_EVIDENCE_OF_MISCALIBRATION`, `WATCH`, and `CONCERN`;
- a promotion record requires a Main-Agent decision under D123 delegated owner
  authority, independent audit, accepted limitations, challenger comparison,
  expiry/review trigger, and rollback model; product runtime cannot create it.

## Persistence, report, performance, security, and release evidence

Tests must prove:

- interrupted writes remain in staging and only sealed attempts are readable;
- the calculation manifest, artifacts, checksum list, and seal are inside the atomic
  attempt boundary;
- duplicate paths, wrong calculation-directory hashes, sibling-manifest mismatches,
  single-byte mutation, traversal, unsafe identifiers, and symlinks fail closed;
- JSON rejects duplicate keys/non-finite values and Parquet enforces exact types,
  nullability, ordered unique primary keys, and cross-table reconciliation;
- supported minor readers work, unknown major versions fail, and migrations derive new
  artifacts without rewriting sources;
- sealed `PARTIAL` attempts expose individual results but never masquerade as complete
  comparison/evidence;
- contribution and tail-position tables reconcile to portfolio totals;
- reports consume only sealed compatible sources and every displayed financial value
  maps to an identified source cell;
- the dashboard consumes only compatible sealed results; browser, API, application,
  and presentation layers never fit models, generate scenarios, value positions, or
  calculate/alter risk metrics;
- warnings, failures, fallback, reconstructed/static labels, and unavailable
  capabilities cannot be hidden;
- HTML is deterministic, self-contained, escaped, parseable, accessible, responsive,
  printable, and free of broken anchors or external resources;
- the browser workflow is keyboard-only operable, screen-reader labeled, sufficiently
  contrasted, usable at zoom/reflow and narrow widths, focus-managed, reduced-motion
  aware, free of color-only meaning, and gives every chart a table/text equivalent;
- local API tests cover version/schema compatibility, typed errors, state transitions,
  SSE progress, cancellation/retry, CORS/same-origin, strict Host/Origin, anti-CSRF,
  restrictive CSP, escaping, input/response bounds, and sealed-only reads;
- the service binds only to `127.0.0.1`; LAN/hosted access, telemetry, CDN, remote error
  collection, and browser persistence in local/session storage, IndexedDB, service
  workers, or analytics fail security checks;
- provider acquisition alone reaches the exact allowlisted OpenFIGI/Tiingo TLS
  endpoints; redirects, invalid certificates, unbounded responses, missing mandatory
  resolution-source agreement, and price/action-provider mixing fail; risk,
  backtest, dashboard-result, and report paths run with network denied after sealing;
- only the dedicated ephemeral same-origin credential-setup request can carry a token;
  credentials are absent from every other browser/API request, browser persistence,
  echoes, URLs, authorization-derived errors, logs, exceptions, hashes, snapshots,
  manifests, reports, fixtures, and committed files; provider tests use only
  synthetic/deliberately redistributable data;
- credential-custody tests use synthetic keyring backends only and cover exact native-
  backend allowlisting, consented persistence, session-only setup/fallback, read/write/
  delete failure redaction, source precedence, disabled-by-default
  `EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN`, closed secret-free status, and absence of any
  provider-verification claim before a separate provider interaction;
- identical report calculations produce identical bytes across attempts without
  embedding attempt identity;
- local path allowlists, permissions, secret redaction, size/row limits, malicious
  CSV/Parquet/HTML content, and network-disabled operation follow the accepted threat
  model;
- worker counts 1, 2, and 4 produce bitwise-identical logical results within one
  numerical execution profile;
- three cold reference benchmark repetitions meet time, memory, determinism, and
  precision gates with retained process-tree samples;
- every supported CPython/platform combination passes its required suite;
- dependency lock validation fails when project metadata and `uv.lock` disagree;
- release evidence recreates the wheel, fixtures, results, backtest, benchmark, and
  reference report from the clean tagged commit;
- bounded 100-position evidence measures provider acquisition separately from
  network-isolated calculation, dashboard reads, and report rendering and includes
  deterministic FHS/direct-HS exact enumeration rather than an FHS scenario budget;
- `RETAIL_PERFORMANCE_BUDGET_V1` proves synthetic acquisition replay/canonicalization/
  validation/sealing within 30 seconds and 2 GiB, fails quota preflight before partial
  work when the 15-minute ceiling is impossible, retains financial calculation at
  300 seconds/4 GiB and report rendering at 60 seconds/1 GiB, builds/reads the dashboard
  projection within 2 seconds/512 MiB, renders the received overview within 2 seconds,
  and responds to ordinary local interactions within 100 milliseconds; live-provider
  timing is observational only;
- rollback and hotfix drills preserve prior artifacts;
- the baseline contains no accidental nested repository, dependency tree, private
  portfolio, licensed market data, credential, or generated report.

## Required adversarial fixture catalog

At minimum retain fixtures for:

- missing, duplicate, stale, non-positive, extreme, late, or future price data;
- malformed identifiers, decimals, timestamps, calendars, portfolios, and
  configurations;
- invalid retail amount/weight totals; duplicate, ambiguous, inactive, unsupported,
  missing-FIGI, ETF/ETP, user-SPY, and cross-source-inconsistent tickers; exact pinned
  system SPY; provider corrections, quota preflight, rate limits, retry-after,
  timeouts, TLS/redirect/auth failures, malformed/oversized responses, and
  corrupt/expired cache;
- unsupported instrument/currency, short positions, zero or negative net portfolio
  value, and all-profitable P&L;
- missing/ambiguous splits and dividends;
- singular, indefinite, ill-conditioned, or non-finite covariance;
- GJR/GARCH non-convergence and boundary parameters;
- FHS zero residual scale and incomplete aligned rows;
- FHS random-row/resampling fields, circular/gap-crossing ten-row blocks, incorrect
  leverage recursion, square-root scaling, within-horizon rebalancing, and absent/
  mismatched direct-HS control;
- Student-t degrees of freedom near both bounds, covariance/scale-factor confusion,
  zero portfolio variance, prohibited stochastic inputs, and non-additive Euler output;
- scenario factor-order and weight failures;
- missing/failed forecasts, realizations, and corporate-action reconciliation;
- quantile boundary ties, gaps, sparse transitions, and small samples;
- incompatible or corrupt artifacts and report schemas;
- invalid API versions/states/origins/CSRF, unsealed dashboard sources, inaccessible
  forms/charts/errors, and secret/browser-storage leakage;
- malicious paths, symlinks, formula-like text, HTML/script payloads, and oversized
  inputs.

## Reference calculations

Maintain hand-calculated or independently generated fixtures for:

- calendar mapping, decimal normalization, snapshot hashes, and corporate-action HPL;
- two-asset covariance and analytical normal VaR/ES/contributions;
- weighted finite-sample VaR and ES;
- semantic stream derivation and scenario allocation;
- GJR/GARCH recursion, complete deterministic FHS 1D row enumeration, recursive 10D
  block, and direct-HS ten-session block;
- 1,241-block 13th-worst 99% VaR and 31-plus-2.5%-boundary 97.5% ES;
- covariance-matched analytical delta-t VaR/ES and signed Euler contributions;
- Clopper-Pearson, Kupiec, Christoffersen, quantile score, FZ0, Z1, and Z2;
- stationary-bootstrap indices and deterministic extension decisions;
- complete artifact checksums and displayed-value report reconciliation.

## Markers and execution order

Planned markers:

- `unit`;
- `integration`;
- `statistical`;
- `slow`;
- `regression`;
- `security`;
- `benchmark`;
- `release`;
- `provider_contract`;
- `browser`;
- `accessibility`.

For each behavior change, run the smallest discriminating deterministic test first,
then the relevant unit/integration/statistical suites. Pull-request checks run all
non-slow required tests. Release checks run the complete platform, lock, statistical,
security, benchmark, artifact, report, and reproduction suites.

The implemented D116 browser gate runs strict TypeScript, ESLint, deterministic Vitest
component/input tests, the source-map-free Vite production build, and Playwright/axe
flows in the exact qualified Chromium, Firefox, and WebKit builds. Those flows serve
the built bundle only from loopback, block service workers, intercept only synthetic
API fixtures, prove no remote request or browser storage, exercise exact credential/
resolution/stale/cancel/retry identities, and check keyboard focus, reduced motion,
WCAG AA contrast, and 320-CSS-pixel no-overflow behavior. `npm run check:web` is the
pinned aggregate CI command and must not rewrite `package-lock.json`.

## Coverage and evidence reporting

Coverage percentage is supporting evidence, not the goal. Critical conventions,
failure paths, leakage controls, numerical routines, immutable-state transitions, and
promotion gates require direct behavioral tests.

Every statistical or release evidence record states:

- accepted requirement and algorithm/schema version;
- fixture/input identities;
- code source and dependency lock;
- generator, seed, semantic streams, and replication counts, or the exact analytical
  not-applicable reason when the method has no stochastic capability;
- acquisition request/attempt and provider-policy identity, or explicit
  `NOT_APPLICABLE` for deterministic/non-provider evidence;
- portfolio mode, historical mode, history origin, market-data cutoff, forecast issue
  instant, horizon, and forward deadline where applicable;
- exact scenario/block count/order/weight/tail arithmetic for deterministic FHS and
  direct-HS control;
- expected result and independent derivation;
- tolerance or exact comparison rule;
- observed result and disposition;
- environment, command, duration, and retained artifact hashes;
- known limitations and unverified scope.
