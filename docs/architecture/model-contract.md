# Market-Model Contract

> **Accepted baseline:** The main body preserves the pre-DR-09 D074 / D001–D075
> contract where it remains compatible. The final DR-09 section is the owner-approved
> semantic-major replacement accepted 2026-08-08. Pre-v2 randomized FHS remains
> historical truth only for artifacts carrying its original identifiers.
> **Accepted D117/ADR-0009 amendment (2026-08-09):** New Release 1 Student-t
> calculations retain the zero-location covariance-matched multivariate fit and common
> fitted `nu`, but replace `STUDENT_T_MONTE_CARLO` with semantic-major-2
> `ANALYTICAL_DELTA_T`. Student-t now returns `ANALYTICAL_RISK`, requires analytical
> exposure, and prohibits scenarios, RNG, requested counts, replications, and Monte
> Carlo precision. Historical semantic-major-v1 artifacts retain their original
> meaning and are never relabeled or pooled as v2 evidence. See
> [ADR-0009](../adr/0009-analytical-delta-t.md).
> **Design-finalization gate: CLOSED** on 2026-08-08 against the owner-confirmed exact
> baseline `b4aed678ebe3ca518fb6676eb991702894fe9047`. Dependency prerequisites are
> formally qualified: technical checks and the mandatory independent audit pass, and
> the dedicated qualification commit records the package. Model schema, runtime code,
> and model tests remain deferred. M1-001 implements shared calendar, decimal,
> identifier, canonicalization, hash, and order primitives; M1-002 adds only shared
> internal vocabulary/status policy. Neither activates this market-model contract.

## Purpose and boundary

Every Release 1 market model fits only validated, as-of-eligible market information and
returns either joint market returns or an analytical risk result through one closed,
typed protocol. A model never selects source data, derives portfolio marks, values
positions, calculates scenario P&L, persists artifacts, or renders reports. Valuation
produces analytical exposure inputs and translates scenario returns into position and
portfolio P&L; shared risk services calculate empirical risk and contributions.

This document is the accepted concrete protocol defined by D074. Changes to its
identifiers, operations, discriminants, request fields, or outcome meaning require a
decision-log or ADR update and a compatible schema-version change.

## Registered model and evaluation identifiers

Closed Release 1 `model_family` values are:

- `DELTA_NORMAL`;
- `HISTORICAL_SIMULATION`;
- `FILTERED_HISTORICAL_SIMULATION`;
- `STUDENT_T`.

Closed Release 1 combinations are:

| Model family | Registered slug | Evaluation method | Output discriminant | Random stream | Forecast/promotion candidate |
|---|---|---|---|---|---|
| `DELTA_NORMAL` | `delta-normal` | `ANALYTICAL` | `ANALYTICAL_RISK` | prohibited | yes, as the delta-normal family |
| `DELTA_NORMAL` | `delta-normal` | `NORMAL_MONTE_CARLO_VALIDATION` | `SCENARIO` | required | no |
| `HISTORICAL_SIMULATION` | `historical-simulation` | `EMPIRICAL_HISTORICAL` | `SCENARIO` | prohibited | yes |
| `FILTERED_HISTORICAL_SIMULATION` | `filtered-historical-simulation` | `FILTERED_HISTORICAL` | `SCENARIO` | required | yes |
| `STUDENT_T` | `student-t` | `ANALYTICAL_DELTA_T` | `ANALYTICAL_RISK` | prohibited | yes |

No other family/method pair is a Release 1 public value. Normal Monte Carlo is
validation evidence within `DELTA_NORMAL`, not a fifth model, independent forecast
family, or promotion candidate.

The first Student-t implementation under D117 is semantic version `2.0.0` with
evaluation algorithm `ANALYTICAL_DELTA_T_V1`. `STUDENT_T_MONTE_CARLO` is a readable
historical semantic-major-v1 value only and is rejected for new Release 1 requests.

## Model identity

`ModelDescriptor` contains:

```text
model_definition_id
model_configuration_id
model_id
model_family
registered_model_slug
model_semantic_version
fit_algorithm_id
supported_evaluation_capabilities[]
code_source_id
configuration_schema_version
diagnostics_schema_version
```

Identifier meanings are distinct:

- `model_definition_id` is
  `ere:<registered_model_slug>:<MAJOR.MINOR.PATCH>`;
- `model_configuration_id` is
  `config-sha256-<64-lowercase-hex>`, the SHA-256 of canonical UTF-8 JSON containing
  only validated normalized model-specific configuration;
- `model_id` is `model-sha256-<64-lowercase-hex>` and identifies one configured
  candidate implementation, not a fit or calculation;
- `fitted_model_id` is `fitted-model-sha256-<64-lowercase-hex>` and commits to the
  model ID plus immutable fitted state.

The `model_id` preimage contains exactly:

```json
{
  "code_source_id": "...",
  "evaluation_capabilities": [
    {
      "evaluation_algorithm_id": "...",
      "evaluation_method": "...",
      "output_discriminant": "..."
    }
  ],
  "fit_algorithm_id": "...",
  "model_configuration_id": "config-sha256-...",
  "model_family": "...",
  "model_identity_schema_version": "1.0",
  "model_semantic_version": "MAJOR.MINOR.PATCH",
  "registered_model_slug": "..."
}
```

Capability rows use the table order above. The derived `model_id` is absent from its
preimage. The payload uses the canonical JSON rules in the result contract; the ID is
the literal prefix plus the lowercase SHA-256 hex digest of those bytes. Identical
payloads have identical IDs. Any configuration, capability algorithm, fit algorithm,
semantic version, or code-source change changes the ID, allowing multiple same-family
variants without collision.

Within a calculation there may be at most one result for each
`(model_id, evaluation_method)` pair. A duplicate is a validation error, never an
overwrite.

## Protocol operations

The language-neutral `MarketModel` protocol has exactly five operations:

```text
descriptor() -> ModelDescriptor
capabilities() -> ordered EvaluationCapability[]
fit(ModelFitRequest) -> ModelFitOutcome
evaluate(FittedModel, ModelEvaluationRequest, RandomStream?) -> ModelEvaluationOutcome
diagnostics(FittedModel) -> ModelDiagnostics
```

### Fit request and outcome

`ModelFitRequest` contains:

- child calculation ID and code-source/numerical-execution-profile IDs;
- forecast as-of timestamp and session;
- return-snapshot ID/hash, exact selected dates, ordered risk-factor IDs, validated
  finite return matrix, and the D124 paired row-major source schedule/return-ID lineage;
- point-in-time/data-vintage mode and source hashes;
- estimation-window and data-quality policy IDs;
- normalized model and optimizer configuration ID/hash.

It contains no portfolio positions, marks, scenario prices, report settings, or mutable
runtime services. Every Release 1 method prohibits an optional prior state; a future
state-reuse capability requires a separately accepted exact cache identity.

D124 makes semantic-major-v2 source lineage executable without changing the five
operations. In exact field order around the existing matrix boundary, the request is:

```text
selected_return_dates [DATE]
ordered_source_schedule_indices [INT64]?
ordered_risk_factor_ids [ID]
return_matrix [[FLOAT64]]
source_return_id_matrix [[ID]]?
```

The two nullable fields are present or absent together. They are mandatory whenever
`model_identity_schema_version="2.0"`; semantic-major-v1 descriptors may retain both
absent for compatibility, and fully validate both when supplied. For `n` dates and `p`
factors, the schedule vector is exactly `n` and the return-ID matrix exactly `n × p`.
Dates and indices are strictly increasing and unique, every cell ID is an exact
existing `sha256-<64-lowercase-hex>` aligned-return ID and unique across the selected
matrix, and no value is reconstructed or substituted.

`source_schedule_index(d)` is the absolute, zero-based ordinal of session `d` in the
complete qualified D108 `US_EQUITIES`/XNYS sequence:

```text
len(USEquitiesCalendar.sessions_in_range(1970-01-01, d)) - 1
```

The first supported session, 1970-01-02, is index zero. The index is independent of
window/model and never compressed; a missing source session therefore leaves an
integer gap. It is distinct from the protocol-relative M6 `expected_schedule_index`.

A pure models-boundary assembler consumes one validated `AlignedReturnHistory` and
copies dates, factor order, values, per-cell return IDs, snapshot/provenance fields,
and absolute schedule indices atomically. It recomputes the return-history identity and
checks the supplied forecast/configuration/code inputs before returning a request.
M4-003 consumes only that completed request plus M4-002 numeric outputs. Simulation and
risk consume immutable component/row identities; persistence validates and encodes
them and never looks them up, derives them, or joins them later.

The exact fit-stage failures are:

```text
MODEL_FIT_SOURCE_LINEAGE_INVALID
MODEL_FIT_SOURCE_SCHEDULE_MISMATCH
MODEL_FIT_SOURCE_LINEAGE_MISMATCH
MODEL_FIT_SOURCE_LOOKAHEAD_DETECTED
```

They respectively cover missing/partial/malformed/dimension/order/duplicate lineage;
calendar-ordinal mismatch; history/request or component/request mismatch; and a source
session, cutoff, availability, or forecast-provenance breach. They precede numerical
optimization, produce no fitted model, and permit no fallback. Existing final aggregate
state mismatches retain `MODEL_FITTED_STATE_MISMATCH`.

For cell `(i,j)`, conditional variance copies the request date, schedule index, return
ID, and value exactly; the raw-residual point copies the first three fields from that
conditional point. Series, matrices, normalized/observed rows, scenario rows, and
persistence tables reconcile transitively to this mapping. Ten-session eligibility
additionally requires the latest 1,250 absolute indices to advance by exactly one;
one-session lineage remains valid when a gap makes ten-session history unavailable.

Neither lineage field enters the top-level `fitted_model_id` preimage or the public v2
`fit_request_identity` object: `return_snapshot_id` already commits the exact dates,
values, return IDs, policies, calendar, vintages, and exclusions. D120 component and
row IDs retain their existing preimages and now receive authoritative source values,
so FHS fitted identity remains transitively source-sensitive. Public schema `2.0`,
semantic version `2.0.0`, v1 artifacts, and migration policy remain unchanged.

`ModelFitOutcome` is exhaustive:

- `FIT_COMPLETED` or `FIT_COMPLETED_WITH_WARNINGS` with exactly one immutable
  `FittedModel`;
- `FIT_FAILED` with typed `ControlFinding` records and no fitted state.

`FittedModel` contains the exact descriptor, fit boundary, ordered factors, estimation
dates and effective count, input/configuration/code/dependency/numerical-profile
lineage, finite parameters, algorithm IDs, convergence/fallback records, and common
plus model-specific diagnostics. Its content-addressed ID includes `model_id`.
Attempt ID, host, start/end time, and duration are excluded. A failed or partial object
is never a fitted state.

### Evaluation request and outcome

`ModelEvaluationRequest` contains:

- child calculation ID, `fitted_model_id`, and requested `evaluation_method`;
- one-US-session horizon and exact requested confidence levels;
- ordered risk-factor IDs exactly equal to fitted order;
- requested output capabilities and storage profile;
- scenario count/profile and semantic stream identity only for stochastic methods;
- `AnalyticalExposureInput` for `DELTA_NORMAL/ANALYTICAL` and
  `STUDENT_T/ANALYTICAL_DELTA_T` only.

`AnalyticalExposureInput` is produced by valuation and contains portfolio snapshot hash,
valuation-policy ID, USD current value, ordered signed dollar exposure vector, gross
market exposure, and exposure-vector hash. The model cannot derive quantities, marks,
cash, or portfolio value.

`ModelEvaluationOutcome` is exhaustive:

- `EVALUATION_COMPLETED` or `EVALUATION_COMPLETED_WITH_WARNINGS` with exactly one
  `ScenarioModelOutput` or `AnalyticalRiskOutput`;
- `EVALUATION_FAILED` with typed findings and no success payload.

`ScenarioModelOutput` contains joint finite log returns in exact factor order, unique
stable scenario IDs, explicit weights, horizon, algorithm/version IDs, applicable
stream lineage, availability states, and diagnostics. It contains no portfolio value,
position P&L, portfolio P&L, or loss.

`AnalyticalRiskOutput` contains exposure-input hash, covariance/state lineage, formula
IDs, supported levels, raw/public VaR and ES, units, approved contributions,
availability states, and reproduction diagnostics. It contains no fabricated scenario
rows, weights, empirical tail, or worst-scenario output.

### Protocol validation and errors

- The requested family/method must appear in `capabilities()`.
- Descriptor, fitted state, code source, configuration, factor order, as-of boundary,
  and lineage must match exactly.
- A random stream is mandatory for stochastic capabilities and rejected for
  deterministic capabilities.
- Analytical exposure is mandatory for `DELTA_NORMAL/ANALYTICAL` and
  `STUDENT_T/ANALYTICAL_DELTA_T`, and rejected elsewhere.
- Scenario count is mandatory only for scenario capabilities.
- Expected data, validation, matrix, calibration, or numerical failures return stable
  typed findings; they are not exceptions or empty success payloads.
- Unexpected software defects propagate as internal errors and cannot be relabeled as
  model failure.
- Outputs are validated before completion and then mapped exhaustively to the
  capability and whole-attempt status contracts.

## Capability-aware result availability

Every optional or capability-dependent output uses exactly one envelope:

| State | Meaning | Required accompanying data |
|---|---|---|
| `AVAILABLE` | Requested output completed | typed value and lineage |
| `NOT_APPLICABLE` | Capability cannot meaningfully produce it | stable reason code |
| `NOT_REQUESTED` | Capability exists but request disabled it | request/configuration reference |
| `FAILED` | Requested output did not complete | stable error code and diagnostic reference |

Absent fields are reserved for schema evolution. They never encode a business state.
Analytical delta-normal and analytical delta-t mark scenarios, scenario weights, and
worst scenarios `NOT_APPLICABLE`, rather than emitting empty arrays. Analytical
delta-t uses the exact reason codes defined below; absence never substitutes for an
availability state.

## Common estimation and risk primitives

### Estimation window

Baseline fitting uses the most recent 1,250 eligible aligned daily log returns ending
at the forecast boundary. The common minimum is 750. Counts from 750 through 1,249
complete with a short-history warning; fewer than 750 fail. Missing rows are never
filled. A non-default/model-specific window is a calculation input and must be common
across compared models unless an approved requirement is disclosed.

Covariance estimation centers its sample, but the one-day forecast mean is zero.
Analytical normal and normal Monte Carlo therefore use zero-mean shocks. Historical
Simulation uses observed aligned vectors unchanged, with no centering, scaling,
clipping, or winsorization.

### Finite weighted VaR

For finite loss `L` and confidence `c`, algorithm
`WEIGHTED_EMPIRICAL_INVERSE_CDF_V1` uses:

```text
q_c = inf { l : F_L(l) >= c }
raw_var = q_c
public_var = max(0, q_c)
```

Validate finite losses and weights; sort ascending by loss and use `scenario_id` only
as deterministic tie-breaker; combine equal-loss mass for cumulative evaluation; use
compensated summation; select the first loss whose cumulative mass reaches `c`; retain
before/after mass, boundary IDs, raw value, and algorithm ID. It never interpolates
between observed losses. Public levels are 0.95, 0.975, and 0.99.

### Finite weighted Expected Shortfall

`WEIGHTED_EXACT_TAIL_MASS_ES_V1` averages exactly `alpha = 1-c` worst loss mass. Sort
losses descending, consume each full weight and then the required fractional boundary
weight, divide weighted loss by `alpha`, and retain raw ES, boundary fraction, effective
full-equivalent tail count, and selected IDs. Tied boundary mass is allocated
proportionally over every tied scenario, never arbitrarily by ID. Public ES is
`max(0, raw_es)`; flooring never changes tail membership or raw contributions. Public
levels are 0.975 and 0.99.

### Analytical delta-normal

For ordered signed current dollar exposure `x`, validated one-day covariance `Sigma`,
`sigma_p = sqrt(x' Sigma x)`, standard-normal quantile `z_c`, and density `phi`:

```text
raw VaR(c) = z_c * sigma_p
raw ES(c)  = phi(z_c) / (1-c) * sigma_p
```

Cash exposure is zero. Negative portfolio variance is an error unless the matrix-health
service first classifies the value under its approved floating-point policy; there is
no silent floor. Zero variance produces zero raw/public risk and a zero-risk
diagnostic. Absolute-dollar risk remains valid for zero or negative net portfolio
value; percentage risk may be unavailable.

### Analytical delta-t

For ordered signed current dollar exposure `x`, accepted one-day covariance `C`, and
the fitted common degrees of freedom `nu > 2`, define:

```text
v       = x' C x
sigma_p = sqrt(v)
s_p     = sigma_p * sqrt((nu - 2) / nu)
q_c     = inverse_standard_student_t_cdf(c, nu)
f_c     = standard_student_t_density(q_c, nu)
```

The zero-location delta P&L and loss are:

```text
delta P&L = x' r
loss L    = -x' r
```

Because a linear projection of the accepted multivariate Student-t distribution is a
univariate Student-t with the same `nu`, the closed-form risk is:

```text
raw VaR(c) = s_p * q_c
raw ES(c)  = s_p * ((nu + q_c^2) / (nu - 1)) * f_c / (1 - c)
```

Formula IDs are `COVARIANCE_MATCHED_STUDENT_T_VAR_V1` and
`COVARIANCE_MATCHED_STUDENT_T_ES_V1`. The `sqrt((nu - 2) / nu)` factor is mandatory:
`C` is covariance, whereas `s_p` is a Student-t scale parameter. Public risk is
`max(0, raw risk)`. Cash exposure is zero. A matrix-health-classified zero variance
produces zero raw/public risk and zero analytical contributions. A materially negative
variance, non-finite intermediate, invalid quantile/density, or formula failure returns
a typed evaluation failure without flooring or substitution.

This method intentionally uses first-order log-return P&L instead of exact scenario
P&L `sum_i x_i * (exp(r_i) - 1)`. It emits no scenario value or P&L. Its symmetric
delta loss is unbounded and can exceed a long-only portfolio's current value in a
sufficiently extreme modeled tail; no layer caps or relabels it as exact positive-price
loss. Frozen-position raw-close/corporate-action HPL remains the unchanged one-session
backtesting realization.

Analytical delta-t has these exact capability reasons:

- scenario returns/IDs/counts/weights/values/P&L/losses:
  `ANALYTICAL_METHOD_HAS_NO_SCENARIOS`;
- empirical boundary/tail membership, effective empirical tail mass/count,
  worst/tail rows, and scenario-tail contributions:
  `ANALYTICAL_METHOD_HAS_NO_EMPIRICAL_TAIL`;
- root seed, RNG, stream, draw, and batch lineage:
  `ANALYTICAL_METHOD_HAS_NO_RANDOM_STREAM`;
- replication estimates, Monte Carlo SE/interval/tolerance/status:
  `ANALYTICAL_METHOD_HAS_NO_MONTE_CARLO_PRECISION`; and
- any retained migration field specifically for scenario contributions:
  `ANALYTICAL_METHOD_HAS_NO_SCENARIO_CONTRIBUTIONS`.

A calculation-wide request for an unsupported optional output maps to the applicable
`NOT_APPLICABLE` envelope. It is distinct from attaching method-specific stochastic
configuration to the Student-t child; a random stream, seed, scenario count/profile,
batch size, replication allocation, or precision policy on that child is invalid and fails
evaluation.

### Covariance and matrix health

Delta-normal, normal Monte Carlo, and Student-t use the accepted Ledoit-Wolf linear
shrinkage estimator with scaled-identity target on centered aligned daily log returns.
Record estimator mathematical/implementation versions, shrinkage intensity, target
scale, observations, and ordered assets.

Matrix-health order is:

1. all entries finite and diagonal variances strictly positive;
2. measure relative symmetry residual before normalization;
3. residual at most `1e-12` permits recorded `(Sigma + Sigma') / 2`; larger fails;
4. compute eigenvalues with a symmetric eigensolver; minimum must be strictly positive;
5. condition number above `1e8` warns and above `1e12` fails;
6. Cholesky must succeed before normal scenario generation and before the
   multivariate Student-t conditional-likelihood/matrix-health calculation.

Release calculations never clip eigenvalues, add unrecorded jitter, substitute sample
covariance, reuse prior covariance, or drop a security to pass.

### Scenario weights and finite values

Every stored scenario has an explicit finite, non-negative binary64 weight. Compensated
summation is mandatory. A total within `1e-12` absolute of one is explicitly normalized
under a versioned policy and the prior sum/factor are retained; larger deviation fails.
Zero-weight scenarios are not stored. Returns, prices, values, P&L, losses, weights,
parameters, and statistics must be finite. Overflow fails the affected model without
clipping or maximum-loss substitution. Scenario IDs are stable and unique, and factor
ordering must exactly match valuation.

Historical Simulation uses one equal-weight scenario per aligned historical date and
no random stream.

## Random streams

Every accepted stochastic calculation uses an explicit NumPy `Generator` backed by
`PCG64DXSM`. A user-supplied unsigned 128-bit root seed is mandatory. `SeedSequence`
derives independent children from versioned integer codes for:

```text
calculation schema version
child calculation ID
model family
evaluation method
purpose (fit / scenario / uncertainty)
forecast session and target session when time-indexed
replication index
```

No global generator, time seed, OS entropy, worker/scheduling key, cross-family common
random numbers, or cross-date common random numbers is permitted. Adding/reordering
models and changing worker count cannot change another stream. Scenario order is stable
within each replication. Batching must equal the unbatched sequence or batch size
becomes a calculation input. Record generator, bit generator, SeedSequence, NumPy,
distribution-transform, draw-order, and stream-derivation versions. Development tooling
may generate a seed only if it records it before the first draw.

Normal MC uses its own delta-normal validation stream. New analytical delta-t rejects
every random-stream, root-seed, draw-order, batch, scenario-count, and replication
input. Historical semantic-major-v1 Student-t and FHS artifacts retain their recorded
stream meaning only under their original identities; current deterministic FHS uses no
random stream.

## Contributions

For delta-normal:

```text
marginal_sigma_i = (Sigma x)_i / sigma_p
sigma_contribution_i = x_i * marginal_sigma_i
VaR_contribution_i = z_c * sigma_contribution_i
ES_contribution_i = phi(z_c)/(1-c) * sigma_contribution_i
```

For analytical delta-t with `v = x' C x > 0`, raw analytical risk from the formulas
above, and contribution algorithm
`ANALYTICAL_EULER_STUDENT_T_CONTRIBUTION_V1`:

```text
risk_share_i = x_i * (C x)_i / v
VaR_contribution_i = risk_share_i * raw_VaR
ES_contribution_i = risk_share_i * raw_ES
```

For a classified zero-variance portfolio, every analytical delta-t contribution is
zero. No scenario-tail membership is created to calculate these rows.

Contributions are signed loss contributions; negative values identify hedges. Position
rows reconcile to raw portfolio VaR/ES within the versioned tolerance. Cash is zero.
Groups are exact sums using snapshot classifications, and `UNKNOWN` remains visible.

Scenario ES contributions retain additive position scenario P&L, convert it to loss,
and apply the exact portfolio ES tail weights including proportional tied-boundary
mass. Positions plus cash reconcile to raw ES. Contributions are never individually
floored; if public ES is zero while raw ES is negative, reports label them raw
diagnostic contributions.

Availability is fixed:

- analytical delta-normal and analytical delta-t VaR and ES contributions: required;
- HS and FHS scenario ES contributions: required;
- scenario VaR contributions for scenario methods: `NOT_APPLICABLE`;
- normal-MC contributions: validation evidence, not promoted output.

## Replicated Monte Carlo precision

`NORMAL_MONTE_CARLO_VALIDATION` is the only Release 1 market-model Monte Carlo
capability. It reports a pooled point estimate and deterministic replicated precision
evidence. `total_scenario_count = N` is the pooled total. Release 1 uses exactly 20
independent semantic child streams. Replication `r` receives
`N // 20 + 1` scenarios when `r < N % 20`, otherwise `N // 20`.

IDs are `rep-rrrr/scenario-ssssssss`; pooled order is ascending replication and
within-replication index. Normal-MC weights are `1/N`. Retain the root/child streams,
allocation vector, and ID ranges.

For statistic `T`, calculate all `T_r`, their mean, full-sample standard error
`sample_std(T_r)/sqrt(20)`, and 95% Student-t half-width
`h = t_(0.975,19) * sample_std(T_r)/sqrt(20)`. The pooled estimate is public; report
both estimates and their difference.

Normal MC requires VaR at 0.95/0.975/0.99 and ES at 0.975/0.99 for convergence
evidence. Every replication must satisfy
`n_r * (1 - max_requested_confidence) >= 20`. Let `G` be valuation's gross market
exposure, excluding cash:

```text
VaR tolerance = max(0.02 * abs(T_pooled), 0.0001 * G, USD 1)
ES tolerance  = max(0.05 * abs(T_pooled), 0.0002 * G, USD 1)
```

Require `h <= tolerance` and
`abs(T_pooled - mean(T_r)) <= max(h, tolerance)`. Exactly one status applies in
precedence order: `NONFINITE`, `INSUFFICIENT_REPLICATION_TAIL`,
`INTERVAL_TOO_WIDE`, `POOLED_REPLICATION_MISMATCH`, `PRECISION_PASS`.

Accepted release, promotion, benchmark, and regression evidence requires every required
statistic to be `PRECISION_PASS`. Research may retain a non-passing precision result with
`COMPLETED_WITH_WARNINGS`. Increasing `N` creates a new configuration/calculation; it
is never automatic. Holdout `N` is locked before opening.

Profiles are `DEVELOPMENT = 10,000`, `DAILY_FINAL = 100,000`, and
`CONVERGENCE_SLOW >= 1,000,000` pooled normal-MC scenarios. Historical Simulation and
deterministic FHS use their observed/enumerated counts; analytical delta-normal and
delta-t have no scenario count or Monte Carlo precision profile.

Normal MC must also pass fixed-seed reproducibility, moment/covariance tolerances, and
at the final synthetic ladder count both:

- VaR and ES absolute error no greater than three estimated standard errors;
- relative error no greater than 2% when the analytical value is materially non-zero.

The ladder must statistically demonstrate reduced error or interval width versus a
smaller sample, without requiring monotonic improvement at every step.

## Advanced-model contracts consumed by this protocol

FHS uses one zero-mean univariate conditional-volatility fit per ordered factor. The
fitted state retains specification/version, factor, dates, return hash, constraints,
presample variance, optimizer/multistart policy, termination, diagnostics, fallback,
and one-step positive variance. Invalid variance or failed calibration emits no
residuals or forecast. GJR-GARCH(1,1) is primary; explicitly enabled symmetric
GARCH(1,1) is the only fallback and makes the result
`COMPLETED_WITH_WARNINGS` and promotion-ineligible. No EWMA, constant/stale/prior, or
cross-security substitution is allowed.

The conditional-volatility boundary has exactly four operations:

```text
fit(ordered_returns, as_of_timestamp, configuration) -> FittedVolatilityModel
filter(FittedVolatilityModel, ordered_returns) -> ConditionalVarianceSeries
forecast_one_step(FittedVolatilityModel, latest_return, latest_variance) -> PositiveVariance
diagnostics(FittedVolatilityModel, variance_series, standardized_residuals) -> VolatilityDiagnostics
```

It cannot select data, generate cross-asset dependence, or value positions. Variance
and residual dates must equal input dates; conditional variances and the one-step
forecast must be finite and strictly positive.

FHS centers and sample-standardizes aligned residual columns, requires post-normalized
mean/variance reconciliation within `1e-12`, and resamples complete same-date rows
uniformly with replacement. It preserves sampled date/index lineage, uses one-step
forecast volatility, and never adds drift or recursively evolves volatility.

Student-t is a zero-location multivariate t with one fitted common `nu` and accepted
Ledoit-Wolf covariance `C`. Its covariance-matched scale matrix is:

```text
S(nu) = ((nu - 2) / nu) * C
```

The former common-scale construction
`sqrt((nu - 2) / u) * chol(C) * z` remains the mathematical distribution
characterization and historical semantic-major-v1 simulation definition, not a current
evaluation algorithm. Conditional fitting maximizes the covariance-matched
multivariate-t likelihood over `2.05 <= nu <= 200`. It records the objective profile,
iterations, termination, bound distance, and a versioned profile-likelihood or
curvature uncertainty diagnostic. It has no Gaussian, fixed-`nu`, or stale fallback;
invalid likelihood, optimizer, covariance, Cholesky, or lower-bound result fails.

Evaluation is only `ANALYTICAL_DELTA_T_V1` using the analytical exposure, formula, and
Euler contracts above. It rejects random/scenario inputs and emits no joint return
rows. Required Student-t diagnostics include the fitted `nu`, fit bounds/objective and
uncertainty, covariance and `S(nu)` health, ordered factors, `v`, `sigma_p`, `s_p`,
per-level quantiles/densities/risk multipliers, formula/library versions, warnings,
contribution reconciliation, and complete fit/exposure lineage.

## Diagnostics

Common model diagnostics include effective/excluded observations, convergence and
boundary states, covariance health, residual moments and dependence diagnostics,
algorithm/configuration IDs, warnings, fallback records, analytical formula inputs, and
stream/scenario/precision evidence only where applicable. Operational host and duration
belong to the attempt manifest, not fitted-state identity.

## Accepted DR-09 deterministic-FHS and horizon-control contract

The owner approved DR-09 / D095–D101 on 2026-08-08. The following semantic-major-v2 FHS contract
and deterministic direct-HS control replace or extend only the accepted FHS
evaluation, random-stream, replication, and horizon rules above. They preserve the
common five-operation model boundary, deterministic GJR-GARCH/GARCH fit and fallback
policy, shared valuation, finite weighted VaR/ES, scenario ES contributions, sign
conventions, and normal-MC stochastic behavior. D117/ADR-0009 subsequently replaces
the Student-t stochastic behavior without altering the accepted FHS contract.

### Accepted capability matrix

The registered FHS family and slug stay `FILTERED_HISTORICAL_SIMULATION` and
`filtered-historical-simulation`, but FHS moves to semantic major version 2. The
accepted `HISTORICAL_SIMULATION` / `historical-simulation` family gains the separately
identified ten-session control. Accepted capabilities are:

| Model family | Evaluation method | Horizon | Output | Random stream | Requested scenario count | Point estimator |
|---|---|---:|---|---|---|---|
| `FILTERED_HISTORICAL_SIMULATION` | `DETERMINISTIC_FILTERED_HISTORICAL_1D` | one US session | `SCENARIO` | prohibited | prohibited | enumerate each eligible normalized residual row once |
| `FILTERED_HISTORICAL_SIMULATION` | `DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D` | ten US sessions | `SCENARIO` | prohibited | prohibited | enumerate each eligible chronological residual ten-row block once |
| `HISTORICAL_SIMULATION` | `DIRECT_HISTORICAL_10D_CONTROL` | ten US sessions | `SCENARIO` | prohibited | prohibited | enumerate each eligible chronological observed-return ten-row block once |

The one-session public output grid remains VaR at 95%, 97.5%, and 99% and ES at 97.5%
and 99% for every capable Release 1 family. The ten-session grid applies to
deterministic FHS and the direct-HS control only; each contains public 99% VaR, public
97.5% ES, and stored 97.5% VaR for the matching joint VaR/ES score. The two methods are
displayed side by side and never averaged or silently substituted. Every other
family/horizon/measure combination is explicit
`NOT_APPLICABLE` with a stable reason; no layer may manufacture a result using
square-root-of-time scaling.

`ModelEvaluationRequest` therefore carries a versioned exact horizon capability rather
than assuming one session. It carries scenario count/profile, semantic stream, and
replication inputs only for normal-MC validation. Analytical delta-t and both accepted
FHS methods and `DIRECT_HISTORICAL_10D_CONTROL` reject an RNG, root seed, stream,
replication, and requested scenario count if present. The existing
`FILTERED_HISTORICAL` method and semantic-major-v1 IDs remain readable historical
values but are not valid v2 requests and cannot be pooled with v2.

### Accepted shared residual construction

For each ordered factor `i`, fit the accepted deterministic zero-mean
GJR-GARCH(1,1) Gaussian-QMLE model. The only allowed fallback remains the explicitly
enabled accepted symmetric GARCH(1,1); it sets `gamma[i] = 0`, retains its warning and
eligibility effects, and is never silently selected.

For each complete aligned eligible session `t`, form the fitted standardized innovation
and then normalize each residual column by its own sample mean and sample standard
deviation. The result `Z[t,i]` is ordered by source session and must satisfy the
accepted mean, unit-sample-variance, and dependence reconciliation checks. Missing or
excluded sessions are never filled, independently selected, or joined across a gap.

With zero conditional mean, the normalization is:

```text
e[t,i] = r[t,i] / sqrt(h[t,i])
Z[t,i] = (e[t,i] - sample_mean(e[:,i])) / sample_sd(e[:,i], denominator=n-1)
```

### Accepted exact one-session enumeration

Let `h[T+1,i]` be the accepted positive one-step conditional-variance forecast and `n`
the number of complete normalized residual rows. In source-session order:

```text
r_star[t,i] = sqrt(h[T+1,i]) * Z[t,i]
scenario_weight[t] = 1 / n
```

Each row appears exactly once. Scenario identity and lineage contain its exact source
session and residual-row identity. Sampling, replacement, bootstrapping, drift,
replication, random ordering, and scenario-budget truncation are prohibited.

D125 fixes the remaining unreleased-v2 source-tail tokens and identity reconciliation.
Empirical tail sets use exact lowercase IDs `tail-set-var-NNNNN` or
`tail-set-es-NNNNN`, where the five digits are the supported confidence multiplied by
10,000 (`09500`, `09750`, or `09900`). Source clusters are zero-based in earliest-
source order and use `tail-cluster-{index:05d}`, beginning at
`tail-cluster-00000`. Boundary-member counts include every positive-mass member at the
complete equal-loss boundary, including fractional members; effective counts and
fractional remainders retain their unrounded binary64 values. Every cluster row repeats
the common maximum mass fraction as source concentration.

The v2 `scenario_vector_id` remains the model-owned D120 scenario-vector identity
through valuation, risk, tail, and persistence. The older retail valuation adapter's
vector digest is separate and remains committed only through `scenario_valuation_id`.
Scenario construction fails unless generated step returns reconcile to the normalized
residual/variance inputs, terminal factor returns reconcile to the ordered step path,
factor rows share each step's exact source index, and equal scenario weights reconcile
to total probability one within the accepted binary64 tolerance.

### Accepted exact ten-session recursive enumeration

Use the latest 1,250 aligned residual rows only when they span 1,250 consecutive
eligible US-equity sessions, then enumerate their 1,241 chronological, non-circular,
overlapping ten-row blocks exactly once. Any missing or excluded row inside the window
makes the ten-session capability unavailable; the method does not bridge the gap,
substitute older disjoint rows, or reduce the scenario count. Thus `n = 1,250` and
`m = n - 9 = 1,241` in the Release 1 ten-session contract.

For block start `b`, factor `i`, and step `k = 1..10`:

```text
v[1,i] = h[T+1,i]
r_star[k,i] = sqrt(v[k,i]) * Z[b+k-1,i]
v[k+1,i] = omega[i]
             + alpha[i] * r_star[k,i]^2
             + gamma[i] * I(r_star[k,i] < 0) * r_star[k,i]^2
             + beta[i] * v[k,i]
R_star_10D[b,i] = sum(k=1..10, r_star[k,i])
scenario_weight[b] = 1 / m
```

The scenario output retains block start/end sessions, all ten ordered residual-row
identities, every intermediate conditional-variance state, recursion/fitted-state
identity, terminal factor return, and equal weight.
It never wraps, selects factors or days independently, inserts drift, rebalances the
portfolio within the horizon, or applies square-root-of-ten scaling. Shared valuation
applies the terminal ten-session return once to the frozen starting allocation.

Ten-session FHS requires that exact consecutive 1,250-row window and exactly 1,241
blocks. Failure produces an explicit unavailable ten-session
capability; it does not fail an otherwise valid one-session result. The reverse is not
allowed. The result records exact row/block count, ordering, equal-weight policy,
earliest/latest block, effective 99% VaR and 97.5% ES tail mass, boundary fractions,
and distinct tail clusters. At 1,241 blocks it reports the unrounded 12.41-block 99%
tail probability mass and 31.025-block 97.5% ES mass. Under the accepted weighted
inverse-CDF and exact-tail-mass algorithms, this means the 13th-worst block is the 99%
VaR boundary and 97.5% ES consumes the 31 worst blocks plus 2.5% of the 32nd-worst
block's probability mass.

### Accepted direct Historical Simulation control

`DIRECT_HISTORICAL_10D_CONTROL` uses the same latest 1,250 consecutive aligned sessions
and enumerates their 1,241 chronological, overlapping, non-circular ten-row blocks
from the observed log-return matrix. For block start `b` and factor `i`:

```text
R_star_10D[b,i] = sum(k=1..10, r[b+k-1,i])
scenario_weight[b] = 1 / m
```

Any gap in the required window makes the ten-session method unavailable; the method
never emits a reduced block set. It preserves complete cross-factor rows,
applies the terminal total-return relative once to the same frozen starting allocation,
and retains all ten source-session identities. It has no volatility filter, conditional
variance recursion, resampling, RNG, drift, square-root scaling, circular wrap, or
within-horizon rebalancing. Its method/profile identity is distinct from FHS and from
DR-08's withdrawn `MANAGEMENT_HS_10D_99`; it is a visible simple challenger, not a
replacement, average, promotion choice, or regulatory-capital measure.

Both ten-session methods forecast a provider-adjusted total-return wealth process and
are scored against the distinct
`STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION`. This realization
includes provider-defined within-security distribution reinvestment and may not be
reconciled to or relabeled as accepted cash-dividend D025 HPL. The accepted primary
one-session HPL ledger remains separate.

### Accepted FHS evidence and backtest boundary

FHS v2 and the direct-HS control have no Monte Carlo point-estimate or precision
contract. Replication estimates,
Monte Carlo standard errors/intervals, random-stream lineage, and
`requested_scenario_count` are `NOT_APPLICABLE` or absent exactly as the future
machine-readable schema declares. Required evidence proves exact enumeration, count,
order, equal weight, complete-row/source lineage, gap handling, worker-count
invariance, finite weighted-tail boundary handling, and scenario/tail-cluster
concentration. The direct control also proves that filtering/recursion, not a hidden
horizon or portfolio change, explains dispersion from FHS.

Normal-MC retains the accepted PCG64DXSM semantic-stream, replication, precision, and
convergence contract. Under D117, analytical delta-t instead requires deterministic
formula, fit, scale, and Euler-reconciliation evidence and has no Monte Carlo precision
fields. Both ten-session methods are evaluated
only through the separate common-schedule overlap-aware result/backtest contract in
[`result-contract.md`](result-contract.md); pooled iid exception tests, ES pass/fail,
and automated model promotion are prohibited.
