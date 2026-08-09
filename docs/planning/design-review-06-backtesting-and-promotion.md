# Design Review 06: Walk-Forward Backtesting and Model Promotion

- Status: Accepted
- Owner approval: Accepted 2026-07-25
- Design-finalization items: DF-301, DF-302, DF-303
- Existing decisions addressed: D012, D020, D022
- Accepted decision records: D058-D065
- Current implementation state: M1-001/M1-002 complete; backtesting, scoring,
  evidence, and promotion work is not started
- Design gate: Closed by `4c5e47693f6482d781bb1bbb23886044d5606b65`
- Confirmed design baseline: `b4aed678ebe3ca518fb6676eb991702894fe9047`

> **Historical record and accepted Release 1 overlay:** This file preserves the
> owner-accepted 2026-07-25 one-session walk-forward and promotion framework.
> Owner-accepted DR-09/D087–D107 (2026-08-08) retains it and adds a distinct
> reconstructed
> `STATIC_TARGET_WEIGHT_RESEARCH` portfolio mode plus a separate overlap-aware
> ten-session ledger for deterministic FHS and its mandatory direct-HS control,
> segment-preserving stationary bootstrap, ten sensitivity-only staggered cohorts, and
> predeclared evidence tiers; pooled iid tests, ES pass/fail, and automated promotion
> remain prohibited. Pre-M1 dependency qualification passes its technical checks and
> mandatory independent audit; the dedicated commit records it. M1-001 implements
> shared domain primitives and M1-002 adds only shared internal vocabulary/status
> policy; backtesting and promotion work remains unstarted.

## Review outcome

This package defines:

1. the forecast and realization time axis;
2. the portfolio evidence required for historical hypothetical P&L;
3. daily recalibration, exact cache identity, and resumable execution;
4. the immutable observation ledger and missing/failed-forecast treatment;
5. exact VaR exception, coverage, and independence calculations;
6. quantile loss, joint VaR-ES scoring, and ES calibration diagnostics;
7. rolling-window, volatility-regime, and paired-comparison rules;
8. holdout governance and human model-promotion gates.

The design deliberately separates three questions:

- **Was the forecast process complete and trustworthy?**
- **Was the forecast statistically calibrated and useful?**
- **Should the owner promote one eligible model?**

A test p-value cannot answer all three. Promotion remains an owner decision and every
Release 1 model remains available as a benchmark or challenger.

## Decision 1: Forecast time axis and portfolio evidence

### One-day observation

Let `u` be a requested **target session** and let `t` be the immediately preceding
`US_EQUITIES` regular session.

For one walk-forward observation:

1. select the portfolio and market snapshots at the official close of `t`;
2. use only information eligible at the forecast as-of timestamp;
3. fit or recompute every enabled model through `t`;
4. issue one-day forecasts for the close-to-close interval `t -> u`;
5. after the official close of `u`, reconstruct frozen-position hypothetical P&L;
6. link the immutable forecast and immutable realization in an evaluation observation.

`risk-engine backtest --start START --end END` interprets both dates as inclusive target
session dates. Non-session civil dates are not scheduled. A target is scheduled only when
its preceding forecast session exists and all requested dates use the same versioned
calendar.

The forecast artifact is never edited when the outcome becomes available. Realization and
evaluation are later immutable records that reference it.

### Historical portfolio problem

A current portfolio snapshot does not prove which positions were held on an earlier
forecast date. Reusing today's quantities throughout history can be useful for research,
but it is not historical portfolio HPL.

### Recommendation

Accepted D058:

> Release 1 backtesting has two explicit portfolio modes.
> `HISTORICAL_SNAPSHOT_SCHEDULE` requires one eligible immutable portfolio snapshot per
> forecast session and is the only mode eligible for strict production validation,
> held-out model promotion, or a claim about the historical portfolio.
> `STATIC_QUANTITY_RESEARCH` deliberately reuses one reference quantity, classification,
> and cash vector on every forecast date, re-marks it from eligible raw closes, and is
> always labeled as a synthetic static-composition replay.

#### `HISTORICAL_SNAPSHOT_SCHEDULE`

- one and only one portfolio snapshot is selected for each forecast session;
- no position or cash value is carried forward, backward, interpolated, or inferred;
- each snapshot has an immutable ID, content hash, source, vintage, and
  `available_at`;
- strict point-in-time mode requires snapshot availability no later than the forecast
  as-of timestamp;
- the as-of raw closes reconcile exactly to position prices under accepted D034;
- absence, duplication, or ineligibility of a required snapshot is a core failure.

#### `STATIC_QUANTITY_RESEARCH`

- the configured reference quantities, security metadata, and settled cash are reused
  without pretending that they were historically held;
- each forecast date receives a derived, content-addressed portfolio snapshot whose
  prices come from that date's eligible raw closes;
- corporate actions inside each one-day interval still follow accepted D037;
- the next interval starts again from the declared reference quantities;
- missing historical prices or unsupported securities fail rather than change the
  composition;
- every run and report displays `STATIC_PORTFOLIO_RESEARCH`;
- the evidence is useful for controlled model comparison on one composition but is
  ineligible for D022 primary-model promotion.

The project charter's single snapshot remains sufficient for a daily risk calculation.
After approval, it must clarify that an evidence-eligible historical backtest additionally
requires a snapshot schedule.

## Decision 2: Recalibration, cache identity, and resumption

### Alternatives

#### Option A - Refit only on a weekly or monthly schedule

Faster, but adds stale-state rules and makes conditional-model responsiveness partly a
calibration-schedule choice.

#### Option B - Recompute on every forecast session

Simpler to reason about and leakage-test. Performance work may use exact content-addressed
caches without changing the financial calculation.

#### Option C - Let each model choose silently

Operationally convenient but prevents fair comparison and reproducible interpretation.

### Recommendation

Accept **Option B**.

Accepted D059:

> The only Release 1 accepted-evidence calibration frequency is
> `EVERY_FORECAST_SESSION`. Every estimator and fitted model is recomputed for each
> forecast date from the latest eligible aligned window. Cache reuse is permitted only
> when an exact content-addressed key proves that every deterministic fit input is
> identical.

The fit/cache key contains:

- fit-cache schema and algorithm version;
- model family, method, and semantic version;
- exact `code_source_id`, including the clean commit or canonical source-tree content
  hash required by accepted D041;
- normalized model and optimizer configuration hashes;
- forecast as-of timestamp;
- ordered security IDs;
- exact selected return dates and return-snapshot hash;
- estimation-window and quality-policy versions;
- historical-data mode and source-vintage hashes;
- dependency-lock identity when numerical dependencies exist.

Rules:

- there is no "latest successful fit" lookup;
- a different as-of time, vintage, return row, order, parameter, model version, code
  source, or dependency identity creates a different key;
- a failed fit cannot populate the successful cache;
- stale parameters are never reused;
- cache hits record the producing calculation and artifact hashes;
- changing worker count may be operational, but it cannot change deterministic results;
- each forecast/model/scoring purpose receives a semantic child random stream under
  accepted D050 whose key includes the child calculation ID, forecast session, and
  target session; Release 1 does not reuse common random numbers across forecast dates.

### Resumable walk-forward job

- the parent backtest owns the target-session schedule and child calculation IDs;
- a completed child may be reused only after its manifest and result hashes validate
  against the expected calculation ID;
- a failed or cancelled attempt remains immutable; a retry creates a new attempt ID;
- a changed schedule, configuration, input vintage, code source, or scoring policy
  creates a new parent calculation ID;
- later dates continue after an isolated daily failure so the archive exposes the
  complete failure pattern;
- under `REQUIRE_ALL_MODELS`, any failed required observation makes the final parent
  attempt `FAILED`, even if diagnostic artifacts exist for other dates;
- resumption never changes a prior forecast, realization, or evaluation record.

### Immutable forecast, realization, and evaluation lifecycle

Release 1 does not leave one attempt unsealed while waiting for future market outcomes.
It uses an immutable derivation graph:

1. a `BACKTEST_PROTOCOL` calculation fixes and hashes the schedule, portfolio mode,
   candidate set, policies, seeds, and holdout state;
2. each `BACKTEST_FORECAST` child is sealed after the forecast is issued and references
   the protocol plus its exact input snapshots;
3. after the target close, a separate `HPL_REALIZATION` calculation is sealed and
   references the target session, frozen portfolio snapshot, market snapshots, and
   corporate-action lineage;
4. a `BACKTEST_EVALUATION_SNAPSHOT` calculation joins an ordered set of sealed
   forecasts with sealed realizations or explicit current dispositions and calculates
   observations and summaries;
5. a later realization creates a new evaluation-snapshot calculation ID and attempt;
   it never edits the earlier pending snapshot;
6. a final `BACKTEST_EVIDENCE` calculation is permitted only after every scheduled
   target has a terminal disposition and no row has
   `realization_status == PENDING`.

The evaluation-snapshot identity includes the protocol calculation ID, ordered target
schedule, exact forecast calculation IDs, exact realization calculation IDs or
disposition-record hashes, evaluation cutoff timestamp, and metric-policy versions.
Retries of identical inputs retain the calculation ID and receive new attempt IDs.
Reports reference one sealed evaluation attempt, so an interim report can never become
a final report through mutation.

## Decision 3: Observation ledger and missing-data treatment

### Recommendation

Accepted D060:

> A walk-forward backtest is an immutable ledger over the complete expected target
> schedule. Statistical summaries use only valid forecast-realization pairs, but every
> scheduled target remains in the denominator and carries a typed disposition.
> Missing and failed observations are never silently deleted, bridged, or relabeled as
> ordinary exclusions.

Minimum observation identity:

```text
backtest_calculation_id
target_session_date
forecast_session_date
forecast_as_of_timestamp
portfolio_snapshot_id
market_snapshot_id
model_id
confidence_level
```

Minimum observation state:

| Field | Values or meaning |
|---|---|
| `forecast_status` | `AVAILABLE`, `FAILED`, `CANCELLED` |
| `realization_status` | `AVAILABLE`, `PENDING`, `FAILED` |
| `evaluation_disposition` | `INCLUDED`, `NOT_EVALUABLE` |
| `reason_codes` | stable typed codes; never inferred from messages |
| `forecast_attempt_id` | immutable producing attempt |
| `realization_id` | immutable HPL artifact when available |
| `expected_schedule_index` | contiguous index on the versioned session schedule |

Initial reason-code namespace:

| Code | Scope |
|---|---|
| `PORTFOLIO_SNAPSHOT_MISSING` | no required historical portfolio snapshot |
| `PORTFOLIO_SNAPSHOT_INELIGIBLE` | snapshot violates as-of or validation policy |
| `MARKET_SNAPSHOT_FAILED` | core market selection or validation failed |
| `INSUFFICIENT_ALIGNED_HISTORY` | fewer than the model's required observations |
| `MODEL_CALIBRATION_FAILED` | model produced no valid fitted state |
| `MODEL_FALLBACK_INELIGIBLE` | a fallback result cannot enter this evidence context |
| `SCENARIO_GENERATION_FAILED` | scenario-capable model produced no valid scenarios |
| `RISK_METRIC_FAILED` | forecast distribution did not produce valid metrics |
| `REALIZED_CLOSE_MISSING` | target-session raw close required for HPL is absent |
| `CORPORATE_ACTION_RECONCILIATION_FAILED` | one-day action chain is incomplete or ambiguous |
| `HYPOTHETICAL_PNL_FAILED` | frozen-position valuation did not reconcile |
| `ATTEMPT_CANCELLED` | operational cancellation prevented completion |

Counts required at every level:

- scheduled targets;
- available forecasts;
- available realizations;
- included valid pairs;
- failed forecasts by code;
- failed realizations by code;
- pending observations;
- model-specific and all-model common effective sample sizes;
- longest contiguous valid segment;
- number and length of gaps.

Non-session dates and targets outside the requested inclusive period are not exclusions;
they were never part of the expected schedule.

### Metric and adjacency rule

- a metric may consume only `INCLUDED` pairs;
- a model-specific research summary reports its own effective set;
- a paired model comparison uses the explicit common valid set and reports what was
  removed from each model;
- a missing observation breaks a transition sequence and a rolling window;
- an independence test never treats observations on opposite sides of a gap as
  consecutive;
- promotion evidence requires complete common observations and therefore cannot use
  gap-based sample reduction.

## Decision 4: VaR exception and coverage tests

### Raw model quantile versus public loss limit

For observation `t` and confidence `c`, define:

```text
p = 1 - c
L[t] = -HPL[t]                    # realized loss; gains are negative losses
q[t] = raw model loss quantile    # may be negative
V[t] = max(0, q[t])               # public non-negative VaR
```

Two flags are required:

```text
model_exception[t] = 1{L[t] > q[t]}
public_limit_breach[t] = 1{L[t] > V[t]}
```

Statistical calibration uses `model_exception` and the raw quantile. The public-limit
flag explains whether an actual positive-loss limit was breached. This distinction
matters for cash-only or all-profitable forecast distributions and prevents public
truncation from changing the model statistic.

Equality is not an operational exception. Exact stored-binary64 `L[t] == q[t]` is
recorded as `BACKTEST_QUANTILE_BOUNDARY_TIE`; a tolerance is not used to move an
observation across the quantile. Strict and inclusive operational counts are always
reported.

### Predictive boundary probability and coverage indicator

A Bernoulli coverage test at nominal tail probability `p` cannot use the strict flag
when the forecast distribution has mass at `q`. For every forecast, retain:

```text
a[t] = P_forecast(L > q[t])
b[t] = P_forecast(L = q[t])
w[t] = (p - a[t]) / b[t]                    when b[t] > 0
```

The quantile contract guarantees `a[t] <= p <= a[t] + b[t]` within the accepted weight
tolerance. Scenario-capable evaluations calculate `a[t]` and `b[t]` from the exact
stored scenario weights. A declared continuous analytical distribution uses
`a[t] = p`, `b[t] = 0`.

Operational flags remain deterministic. Bernoulli coverage inference instead uses the
versioned randomized-boundary indicator:

```text
U[t] ~ Uniform[0, 1)

coverage_exception[t] =
    1{L[t] > q[t]}
  + 1{L[t] = q[t]} * 1{U[t] < w[t]}         when b[t] > 0
```

`U[t]` comes from a dedicated deterministic semantic stream keyed by the backtest
calculation, model family, evaluation method, confidence level, target session, and
`VAR_BOUNDARY_RANDOMIZATION_V1`. The uniform draw and stream lineage are stored. If
`b[t] = 0`, `coverage_exception` equals the strict operational exception.

Under a calibrated forecast and independent boundary stream,
`P(coverage_exception[t] = 1) = p`, including for finite empirical forecasts. The
randomized indicator is used only for coverage/independence inference. It never changes
VaR, ES, HPL, operational breach counts, scores, or owner-visible tail events. Strict,
inclusive, and randomized counts are displayed together. Any conclusion that differs
between strict and inclusive extremes carries
`BOUNDARY_RANDOMIZATION_MATERIAL_LIMITATION`.

### Exact binomial interval

For `n` valid observations and `k` randomized coverage exceptions, report:

```text
observed_rate = k / n
expected_count = n * p
```

The two-sided 95% Clopper-Pearson interval for the unknown exception probability is:

```text
lower = 0                                      if k = 0
        BetaQuantile(0.025, k, n - k + 1)      otherwise

upper = 1                                      if k = n
        BetaQuantile(0.975, k + 1, n - k)      otherwise
```

The interval, whether it contains `p`, its method/version, and the corresponding strict
and inclusive counts are stored. It is not described as proof that exceptions are
independent. Clopper-Pearson is not applied to the unrandomized strict count when any
`b[t] > 0`, because its null probability would be `a[t]`, not `p`.

### Kupiec unconditional coverage

Use the Bernoulli log likelihood on `coverage_exception`:

```text
logL(x; k, n) = k * log(x) + (n - k) * log(1 - x)
p_hat = k / n
LR_uc = 2 * (logL(p_hat; k, n) - logL(p; k, n))
```

Terms of the form `0 * log(0)` equal zero.

### Christoffersen independence

For consecutive valid scheduled observations, let `n_ij` count transitions in
`coverage_exception` from state `i` to state `j`:

```text
pi_01 = n_01 / (n_00 + n_01)
pi_11 = n_11 / (n_10 + n_11)
pi    = (n_01 + n_11) / (n_00 + n_01 + n_10 + n_11)
```

The unrestricted first-order Markov likelihood is compared with the independent
Bernoulli likelihood:

```text
logL_markov =
    n_00 * log(1 - pi_01) + n_01 * log(pi_01)
  + n_10 * log(1 - pi_11) + n_11 * log(pi_11)

logL_independent =
    (n_00 + n_10) * log(1 - pi)
  + (n_01 + n_11) * log(pi)

LR_ind = 2 * (logL_markov - logL_independent)
```

Conditional coverage is:

```text
LR_cc = LR_uc + LR_ind
```

### Finite-sample reference distribution

Two methods supply primary finite-sample p-values without mixing coverage error into the
independence-only null.

`BERNOULLI_PARAMETRIC_BOOTSTRAP_V1` applies to `LR_uc` and `LR_cc`:

1. simulate independent Bernoulli(`p`) indicators over the exact valid-observation
   block/gap structure;
2. calculate `LR_uc` and `LR_cc` with the same boundary-MLE and zero-log-zero rules as
   the observed sequence.

`CONDITIONAL_INDEPENDENCE_PERMUTATION_V1` applies to `LR_ind`:

1. condition on the observed total `k` randomized coverage exceptions;
2. uniformly permute the fixed multiset of `k` ones and `n-k` zeros across valid
   observation slots while preserving gap locations and adjacency blocks;
3. calculate `LR_ind` for each permutation;
4. when `k` is zero or `n`, report
   `NOT_APPLICABLE_NO_EXCEPTION_STATE_VARIATION`.

Both methods:

1. begin with 100,000 deterministic replications;
2. for statistic `T`, report
   `(1 + count(T_replication >= T_observed)) / (B + 1)`;
3. use separate dedicated streams keyed by calculation, model, level, method ID, and
   replication index;
4. retain the seed/stream, final `B`, exceedance count, Monte Carlo standard error,
   two-sided 99% Clopper-Pearson interval for the simulated exceedance probability, and
   statistic-distribution checksum.

Screen classification is emitted only when that 99% Monte Carlo interval lies wholly
inside one screen band: `[0, 0.01)`, `[0.01, 0.05)`, or `[0.05, 1]`. Otherwise the same
deterministic replication stream is extended on the fixed schedule 200,000, 400,000,
800,000, then 1,600,000. If the interval still crosses a threshold, the result is
`MONTE_CARLO_SCREEN_UNCERTAIN` and receives no red/amber/non-rejection classification.

A transition row with zero observations contributes zero to the maximized log
likelihood; its unused probability is stored as undefined rather than imputed.
Chi-square p-values with one degree of freedom for `LR_uc`/`LR_ind` and two for `LR_cc`
are secondary asymptotic diagnostics only. They are available only when all applicable
null expected transition counts are at least five and every fitted transition
probability is strictly between zero and one.

### Edge behavior and screening

Accepted D061:

> Release 1 implements deterministic strict/inclusive exception reporting,
> randomized-boundary Bernoulli inference, exact Clopper-Pearson intervals, and
> finite-sample bootstrap likelihood-ratio reference distributions at 95%, 97.5%, and
> 99%. P-values are diagnostic screens, not automatic evidence of correctness,
> ineligibility, or model selection.

Rules:

- Clopper-Pearson intervals and counts are available for every `n > 0`;
- inferential likelihood-ratio p-values with `n < 250` are
  `NOT_APPLICABLE_INSUFFICIENT_INFERENCE_SAMPLE`;
- `n * p < 10` creates `LOW_EXPECTED_EXCEPTION_COUNT`;
- independence requires at least two adjacent valid observations;
- zero/one transition MLEs use the zero-log-zero convention and carry
  `TRANSITION_MLE_BOUNDARY`; the primary finite-sample bootstrap remains available;
- expected or observed sparse transition cells carry `LOW_TRANSITION_INFORMATION`;
- gaps break adjacency and the bootstrap reproduces the same contiguous blocks;
  `LR_ind`/`LR_cc` are unavailable only when fewer than two valid adjacent observations
  remain;
- no continuity correction, pseudo-count, epsilon smoothing, or exception deletion is
  allowed;
- all p-values are stored unrounded and displayed with their method/version;
- bootstrap/permutation Monte Carlo error follows the fixed replication-extension rule
  above and never receives a guessed classification.

Screen colors:

For likelihood-ratio tests, classification uses the primary finite-sample parametric
bootstrap p-value. For Z2 it uses the stationary-bootstrap p-value defined below.
Secondary asymptotic p-values are displayed without an independent color.

| Result | Classification |
|---|---|
| p-value `< 0.01` | `RED_STATISTICAL_SCREEN` |
| p-value `>= 0.01` and `< 0.05` | `AMBER_STATISTICAL_SCREEN` |
| p-value `>= 0.05` | `NO_REJECTION_AT_5_PERCENT` |
| unavailable or boundary-sensitive | `INSUFFICIENT_OR_SENSITIVE` |

`NO_REJECTION_AT_5_PERCENT` must never be rendered as "model proven" or "test passed."
Each screen is explicitly labeled `UNADJUSTED_MULTIPLE_DIAGNOSTIC`. The complete
pre-registered family, minimum p-value, and number of red/amber screens are displayed,
but there is no aggregate family-wise rejection claim and no automatic eligibility
decision based on one or many p-values.

### Exception clustering and severity

In addition to the likelihood tests, store:

- transition counts `n_00`, `n_01`, `n_10`, `n_11`;
- exception-run count and longest consecutive exception run;
- inter-exception duration in scheduled observation steps, where adjacent exceptions
  have duration `1`;
- minimum, median, mean, and maximum inter-exception duration;
- `excess_loss = max(0, L - q)` for every model exception;
- breach ratio `L / q` only when `q > 0`;
- mean, median, maximum, and total excess loss;
- mean, median, and maximum defined breach ratio;
- an explicit unavailable count where ratios are undefined.

## Decision 5: VaR/ES scores and ES calibration

### Quantile score

For raw loss quantile `q`, realized loss `L`, and tail probability `p = 1 - c`:

```text
quantile_score(L, q, p) =
    (1{L > q} - p) * (L - q)
```

Equality has zero score, so strict versus inclusive indication does not change it.
Lower average score is better.

### FZ0 joint VaR-ES score

Let `e` be the raw model ES in the loss domain. When `e > 0` and `e >= q`:

```text
FZ0(L, q, e, p) =
    1{L > q} * (L - q) / (p * e)
  + q / e
  + log(e / one_base_currency_unit)
  - 1
```

This is the loss-domain transformation of the FZ0 score. Lower average score is better.
The logarithm is made dimensionless using one USD in Release 1. A currency-scale change
adds the same constant to models evaluated on the same observations, so only paired
comparisons on the same portfolio, currency, confidence level, and dates are valid.

Rules:

- scoring uses raw model VaR and raw ES, never public truncation;
- `e < q`, non-finite values, or missing values make the forecast invalid;
- `e <= 0` makes FZ0 and the ES calibration statistics `NOT_APPLICABLE_NONPOSITIVE_ES`;
- quantile score remains available when its inputs are finite;
- FZ0 is required only at the Release 1 ES levels, 97.5% and 99%;
- absolute FZ0 values are not compared across portfolios, currencies, or confidence
  levels.

### Predictive boundary mass for ES

ES calibration reuses the stored `a[t]`, `b[t]`, and `w[t]` from the coverage policy:

```text
J[t] = 1{L[t] > q[t]} + w[t] * 1{L[t] = q[t]}
```

`w[t]` must be finite and in `[0, 1]`. Continuous forecast laws use
`J[t] = 1{L[t] > q[t]}`. `J` is a fractional moment weight; it is not a binary
operational exception. VaR coverage inference uses the independently stored
randomized-boundary `coverage_exception`, while ES moments use `J` directly and add no
randomization noise.

### Acerbi-Szekely diagnostics

For `n` valid observations:

```text
Z1 = 1 - sum(J[t] * L[t] / e[t]) / sum(J[t])
     # available only when sum(J) > 0

g[t] = 1 - J[t] * L[t] / (p * e[t])
Z2 = mean(g[t])
```

Under correct VaR and ES forecasts, both statistics target zero. Negative values
indicate tail-risk underestimation in the direction relevant to the original tests.
`Z1` conditions on tail observations and is a breach-severity diagnostic. `Z2` combines
frequency and magnitude and is the primary Release 1 ES calibration moment.

### Time-series uncertainty

Accepted D062:

> Release 1 uses quantile score, FZ0, Acerbi-Szekely Z1, and Acerbi-Szekely Z2 with the
> exact loss-domain conventions above. Mean-score differences and Z2 uncertainty use a
> deterministic stationary bootstrap over complete common date rows. Z1 remains
> descriptive because it can have very few tail observations.

Stationary-bootstrap policy `STATIONARY_BOOTSTRAP_V1`:

- minimum inference sample: 250 complete consecutive observations;
- initial replications: 10,000;
- expected block length: `max(2, ceil(n^(1/3)))`;
- each block starts from a uniformly selected observation and has geometrically
  distributed length with restart probability equal to the inverse expected length;
- indices wrap circularly at the sample boundary;
- the full vector of same-date model scores and diagnostics is resampled together;
- randomness uses a named semantic child stream under accepted D050;
- report the estimate, bootstrap standard error, and two-sided 95% percentile interval;
- report sensitivity using half and twice the default expected block length, rounded up
  and bounded to `[2, n]`;
- below 250 observations, scores remain descriptive and inferential fields are
  unavailable.

For the one-sided Z2 underestimation screen, replication `b` has
`Z2_b_star = mean(g[index_b])` and null-centered statistic
`Z2_bootstrap_centered[b] = Z2_b_star - Z2_observed`. For final replication count `B`,
the lower-tail p-value is:

```text
(1 + count(Z2_bootstrap_centered <= Z2_observed)) / (B + 1)
```

The initial `B` is 10,000. Retain the dedicated stream identity, final `B`, lower-tail
count, Monte Carlo standard error, two-sided 99% Clopper-Pearson interval for the
simulated lower-tail probability, and centered-statistic distribution checksum. A
screen classification is emitted only when that interval lies wholly inside one
screen band: `[0, 0.01)`, `[0.01, 0.05)`, or `[0.05, 1]`. Otherwise extend the same
deterministic replication stream, preserving its existing prefix, to 20,000, 40,000,
80,000, and 160,000 replications. If the interval still crosses `0.01` or `0.05`, emit
`MONTE_CARLO_SCREEN_UNCERTAIN` and no red/amber/non-rejection classification.

Model-comparison output reports the paired mean score difference:

```text
mean(score_candidate - score_challenger)
```

Negative favors the candidate. The interval, not just the point estimate, must be
shown. Time-series bootstrap uncertainty and per-forecast Monte Carlo numerical
uncertainty are different quantities and appear separately.

## Decision 6: Rolling and volatility-regime views

### Rolling windows

Rolling results use the expected target-session index, not a compressed list of valid
rows.

- a 60-session window is available only when all 60 scheduled pairs are valid;
- a 250-session window is available only when all 250 scheduled pairs are valid;
- a gap makes each overlapping window `INCOMPLETE_WINDOW`;
- 60-session views emphasize recent exception count, excess loss, quantile score, FZ0,
  and Z2;
- 250-session views also show exact intervals and all mathematically available
  likelihood-ratio tests;
- rolling p-values are descriptive multiple looks and never independent promotion
  tests.

Every plot displays the window end target date, effective observations, expected
exceptions, incomplete-window state, and confidence level.

### Ex-ante volatility regimes

Regimes must be known at the forecast time. They may not be assigned after observing
the target loss.

Accepted D063:

> Release 1 defines relative `LOW_VOLATILITY`, `NORMAL_VOLATILITY`, and
> `HIGH_VOLATILITY` regimes from a required owner-approved broad US-market ETF reference
> series. Regime thresholds are learned once from a pre-evaluation calibration period,
> frozen before the holdout is opened, and never use evaluation outcomes.

Algorithm:

1. configuration names a stable `regime_reference_security_id`; there is no hidden
   ticker default;
2. the reference must be a supported US-listed broad-market ETF with eligible
   adjusted-close history, whether or not it is a portfolio position;
3. on each session, calculate the sample standard deviation of its latest 60 eligible
   log returns ending at that session and annualize by `sqrt(252)`;
4. use a pre-evaluation calibration series with at least 750 valid trailing-volatility
   observations;
5. calculate the one-third and two-thirds empirical inverse-CDF quantiles without
   interpolation;
6. freeze and hash both thresholds before any evaluation result is viewed;
7. assign the forecast session to low when volatility is at or below the lower
   threshold, normal when between thresholds, and high when above the upper threshold.

Regime reports include counts, expected/observed exceptions, scores, Z1/Z2, severity,
median risk amounts, and limitations. Regime cells with fewer than 250 observations are
descriptive only. Missing reference data makes the regime label unavailable; it never
causes a row to move to another regime.

The labels are relative volatility buckets, not claims of "crisis" or "normal market"
truth. Responsiveness is reviewed through rolling behavior, regime-conditioned risk
levels, exceptions, and scores. Release 1 does not invent one universal numeric
responsiveness ratio that would be invalid for changing or hedged portfolios.

## Decision 7: Common dates, sample size, and holdout governance

### Minimum evidence

Accepted D064:

> An exploratory backtest may report counts and descriptive scores at any positive
> sample size. Inferential statistics require at least 250 complete consecutive valid
> observations. Primary-model promotion requires at least 1,000 consecutive target
> sessions with complete common evidence for every candidate; 1,250 is the target.

Why 1,000:

- at 99% confidence it produces only 10 expected exceptions;
- fewer observations leave the most important Release 1 tail level especially weak;
- even 1,000 observations do not make a high p-value proof of correctness.

Evidence classes:

| Effective common sample | Evidence class |
|---:|---|
| `1-249` | `DESCRIPTIVE_ONLY` |
| `250-999` | `RESEARCH_INFERENCE_LIMITED_POWER` |
| `>= 1000` | `PROMOTION_SAMPLE_ELIGIBLE` |

The target of 1,250 does not replace the 1,250-observation rolling model-estimation
window. A 1,000-session held-out evaluation after a full estimation window therefore
requires substantially more than 1,000 price observations.

### Common comparison set

- all candidates use identical requested target dates and portfolio snapshots;
- model-specific summaries retain their full valid sets for diagnosis;
- paired score comparisons use the explicit intersection and report every omitted row;
- promotion requires the intersection to equal the entire expected schedule;
- scenario counts and numerical-precision profiles are locked before comparison;
- normal Monte Carlo validation is not a separate promotion candidate under accepted
  D029.

### Holdout lifecycle

The model-selection protocol has states:

```text
DRAFT -> LOCKED -> OPENED -> SPENT
```

Before `LOCKED`, the owner approves and hashes:

- candidate model families, versions, and configurations;
- estimation and evaluation dates;
- portfolio and historical-data modes;
- all-model failure policy;
- forecast/calibration and cache policies;
- scenario counts, seeds, and precision rules;
- score, test, regime, sample, and promotion policies;
- planned tables and comparisons;
- known limitations and allowed decision outcomes.

After `OPENED`:

- evaluation results may be read;
- candidate parameters, gates, dates, and metrics cannot be tuned and then presented as
  held-out evidence;
- any changed or added candidate is exploratory on the spent holdout;
- a fresh primary-model claim requires genuinely new forward observations or a
  previously untouched owner-approved holdout;
- the holdout becomes `SPENT` whether results are favorable or unfavorable.

Development data may be reused for engineering and model diagnosis. It cannot be
relabelled as new held-out evidence.

## Decision 8: Eligibility and human promotion

### Eligibility states

Accepted D065:

> Automated logic may determine evidence eligibility and statistical-screen status,
> but it may not promote a model. D022 is decided by the project owner after review of
> a locked, spent holdout package and an independent audit.

Candidate states:

- `NOT_EVALUATED`;
- `INELIGIBLE_CONTROL_FAILURE`;
- `INELIGIBLE_EVIDENCE_MODE`;
- `INSUFFICIENT_EVIDENCE`;
- `EVIDENCE_ELIGIBLE_WITH_MATERIAL_CONCERNS`;
- `ELIGIBLE_FOR_OWNER_REVIEW`;
- `PROMOTED_BY_OWNER`;
- `RETAINED_CHALLENGER`;
- `REJECTED_BY_OWNER`.

### Hard eligibility gates

A candidate reaches owner review only when:

1. source code and configuration come from a clean accepted Git commit;
2. the protocol was locked before the holdout was opened;
3. `STRICT_POINT_IN_TIME` data and `HISTORICAL_SNAPSHOT_SCHEDULE` are used;
4. `REQUIRE_ALL_MODELS` was active;
5. at least 1,000 complete consecutive common evaluation observations exist;
6. no unresolved core data, valuation, lineage, calibration, scenario, or metric error
   exists;
7. the candidate used no ineligible fallback or stale fitted state;
8. every required output and contribution capability is available under the accepted
   capability matrix;
9. numerical uncertainty and convergence criteria are satisfied;
10. no required test is unavailable because of a preventable implementation or data
    failure;
11. an independent audit finds no unresolved critical or high-severity issue.

### Statistical screens

- statistical p-values never change evidence eligibility automatically, individually
  or as a family;
- any red coverage, independence, conditional-coverage, or one-sided Z2 screen creates
  `MATERIAL_STATISTICAL_CONCERN`, moves the review presentation to
  `EVIDENCE_ELIGIBLE_WITH_MATERIAL_CONCERNS`, and requires explicit owner disposition
  plus independent-audit commentary;
- amber results and boundary-randomization sensitivity require an explicit
  owner-accepted limitation if the model is promoted;
- because the screen family is unadjusted, neither the minimum p-value nor the number of
  red results is presented as a family-wise rejection probability;
- zero exceptions are not an automatic success and remain visible in coverage, score,
  and conservatism evidence;
- rolling and regime results are diagnostic multiple views; a material unexplained
  weakness blocks owner approval even when full-sample p-values are not red;
- no fixed score-difference threshold automatically selects a model;
- the owner reviews paired quantile/FZ0 score estimates and intervals, breach severity,
  calibration, stability, responsiveness, contributions, complexity, runtime, and
  limitations together.

The owner may reject a model because of statistical concerns, retain it as a
challenger, or promote it with a written rationale and review/expiry trigger. That
decision is never described as a statistical "pass." If the project later wants an
automatic statistical exclusion gate, it requires a new decision defining one
pre-registered hypothesis family, aggregate error control, finite-sample method, and
power evidence.

If no candidate is eligible, no primary model is selected. The engine may remain a
research preview with all models labeled as challengers, but it cannot satisfy the
Release 1 primary-model promotion gate.

### Promotion record

D022 records:

- selected model family, method, and version;
- holdout protocol and result calculation IDs;
- owner decision date;
- gate table and accepted statistical/material limitations;
- challenger comparison;
- independent-audit reference;
- rationale and known limitations;
- review/expiry trigger;
- rollback model and criteria.

Promotion never removes delta-normal, HS, FHS, or Student-t from the comparison system.

## Accepted cross-document synchronization

The accepted D058–D065 contract is synchronized through:

- add D058-D065 to the decision log and mark D020 decided;
- keep D022 outcome-deferred until the locked holdout is spent;
- extend the portfolio contract with snapshot availability, vintage, and historical
  schedule rules;
- add the static-quantity research label and prohibition;
- update the P&L/backtesting policy with target-date semantics and raw/public exception
  flags;
- define protocol, forecast, realization, evaluation-snapshot, observation-ledger,
  randomized-boundary, metric, bootstrap, regime, holdout, and promotion schemas;
- add all reason codes and candidate states to the typed control/status contract;
- update configuration with explicit portfolio mode, target dates, calibration
  frequency, scoring policy, regime reference, and holdout protocol;
- update CLI documentation so `backtest --start/--end` means target sessions;
- update the result contract and offline design reference;
- resolve DF-301, DF-302, and DF-303.

All design-document synchronization items above are complete in the current worktree.
Historical execution, holdout spending, and promotion evidence remain gated work.

## Verification required by these decisions

When implementation is later authorized:

- a future observation cannot enter any daily fit, forecast, regime, or HPL;
- target/forecast session mapping covers weekends, holidays, and early closes;
- strict snapshot schedules reject missing, duplicate, late, and carried-forward
  portfolios;
- static-quantity replays always carry their prohibition label;
- exact cache identity reuses only byte-equivalent deterministic fit inputs including
  code-source content;
- resume reuses valid children and preserves failed/cancelled attempts;
- pending realizations create new immutable evaluation snapshots and never mutate a
  forecast or prior evaluation;
- the observation ledger preserves every scheduled target and reason code;
- missing dates break transition sequences and rolling windows;
- public-limit and raw-model exception fixtures cover negative raw VaR;
- strict/inclusive operational counts and seeded randomized-boundary counts match
  independent finite-distribution calculations;
- Clopper-Pearson, Kupiec, Christoffersen, and finite-sample parametric-bootstrap
  fixtures match independent calculations;
- zero exceptions, all exceptions, boundary ties, zero transition cells, gaps, and
  small samples follow the defined status rules;
- quantile, FZ0, Z1, and Z2 hand fixtures use the loss-domain sign convention;
- stationary-bootstrap results reproduce for a fixed semantic seed;
- bootstrap size and interval behavior are tested on seeded known distributions and
  dependent synthetic sequences;
- regime thresholds use only pre-evaluation information and remain frozen;
- paired comparisons use identical dates and resample same-date vectors together;
- a holdout cannot return from `OPENED` or `SPENT` to `LOCKED`;
- no automated path can create `PROMOTED_BY_OWNER`;
- red statistical screens create review concerns but do not masquerade as an adjusted
  family-wise or automatic eligibility gate;
- a deliberately failed gate blocks promotion while retaining diagnostic evidence.

## Research basis

- Paul H. Kupiec, "Techniques for Verifying the Accuracy of Risk Measurement Models,"
  *Journal of Derivatives* 3(2), 1995:
  <https://doi.org/10.3905/jod.1995.407942>.
- Peter F. Christoffersen, "Evaluating Interval Forecasts,"
  *International Economic Review* 39(4), 1998:
  <https://doi.org/10.2307/2527341>.
- C. J. Clopper and E. S. Pearson, "The Use of Confidence or Fiducial Limits
  Illustrated in the Case of the Binomial," *Biometrika* 26(4), 1934:
  <https://doi.org/10.1093/biomet/26.4.404>.
- Peter K. Dunn and Gordon K. Smyth, "Randomized Quantile Residuals,"
  *Journal of Computational and Graphical Statistics* 5(3), 1996:
  <https://doi.org/10.1080/10618600.1996.10474708>.
- Roger Koenker and Gilbert Bassett, "Regression Quantiles," *Econometrica* 46(1),
  1978: <https://doi.org/10.2307/1913643>.
- Tobias Fissler and Johanna F. Ziegel, "Higher Order Elicitability and Osband's
  Principle," *Annals of Statistics* 44(4), 2016:
  <https://doi.org/10.1214/16-AOS1439>.
- Andrew J. Patton, Johanna F. Ziegel, and Rui Chen, "Dynamic Semiparametric Models for
  Expected Shortfall (and Value-at-Risk)," *Journal of Econometrics* 211(2), 2019:
  <https://doi.org/10.1016/j.jeconom.2018.10.008>.
- Carlo Acerbi and Balazs Szekely, "Backtesting Expected Shortfall," 2014:
  <https://www.msci.com/documents/10199/238916/Research_Insight_Backtesting_Expecting_Shortfall_December_2014.pdf>.
- Dimitris N. Politis and Joseph P. Romano, "The Stationary Bootstrap,"
  *Journal of the American Statistical Association* 89(428), 1994:
  <https://doi.org/10.1080/01621459.1994.10476870>.

## Consequences and reversal

Daily recalibration and strict snapshot schedules maximize evidentiary clarity but make
walk-forward runs more expensive and demand more historical input. Content-addressed
caching and resumption recover performance without weakening the calculation.

The 1,000-observation promotion minimum intentionally makes D022 hard to earn. It
prevents a short 99% backtest with only a few expected exceptions from being presented
as strong evidence. Static-composition replay remains available for learning and model
diagnosis without mislabeling it.

Changing the time axis, portfolio mode eligibility, exception boundary, score formula,
bootstrap method, sample threshold, regime algorithm, screen levels, or holdout
lifecycle requires a versioned decision change, new fixtures, and re-evaluation. Prior
forecast, backtest, and promotion artifacts remain immutable.

## Owner acceptance

The project owner accepted DR-06 as recommended on 2026-07-25, including decisions
D058–D065. This acceptance authorizes synchronization of the design documents; it does
not by itself authorize application implementation. The design gate was later closed
on 2026-08-08 for confirmed baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` by
`4c5e47693f6482d781bb1bbb23886044d5606b65`; independent dependency audit and the
qualification commit still precede implementation.
