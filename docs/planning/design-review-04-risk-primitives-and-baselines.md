# Design Review 04: Risk Primitives and Baselines

- Status: Accepted
- Owner approval: Accepted 2026-07-25
- Design-finalization items: DF-101–DF-109
- Existing decisions addressed: D013, D015, D019
- Accepted decision records: D045–D052, D074–D075
- Current implementation state: M1-001/M1-002 complete; risk, models, and statistical
  tests are not started
- Design gate: Closed by `4c5e47693f6482d781bb1bbb23886044d5606b65`
- Confirmed design baseline: `b4aed678ebe3ca518fb6676eb991702894fe9047`

> **Historical record and accepted Release 1 overlay:** This file preserves the
> owner-accepted 2026-07-25 risk primitives. Owner-accepted DR-09/D087–D107
> (2026-08-08) retains the finite weighted VaR/ES, covariance, contribution, and
> stochastic-stream controls, makes FHS exact deterministic enumeration with no RNG,
> replication, or requested scenario count, and adds the narrower ten-session grid for
> deterministic FHS plus a mandatory separately identified direct-HS control.
> Pre-M1 dependency qualification passes its technical checks and mandatory
> independent audit; qualification commit `15c96cc4388564868fe15abee900616dc870b490`
> records it. M1-001 implements shared domain primitives and M1-002 adds only shared
> internal vocabulary/status policy; risk/model behavior remains unstarted.

> **Accepted D117/ADR-0009 post-gate amendment (2026-08-09):** The 2026-07-25 review
> remains historical, but current Release 1 replaces semantic-major-v1
> `STUDENT_T_MONTE_CARLO` entirely with semantic-major-v2
> `ANALYTICAL_DELTA_T`/`ANALYTICAL_RISK`. Student-t keeps the covariance-matched
> zero-location multivariate-t fit, one common fitted `nu`, no calibration fallback,
> family `STUDENT_T`, slug `student-t`, and independent-promotion status. Its evaluation
> accepts valuation-owned exposures, uses linear loss `L = -xᵀr`, calculates
> closed-form VaR/ES and signed analytical Euler contributions, and prohibits RNG,
> scenario count, replication, Monte Carlo precision, scenario/tail/weight artifacts,
> and scenario contributions. Normal-MC validation alone remains stochastic. Historical
> v1 identities/artifacts remain readable and are never pooled with or reinterpreted as
> v2. See [ADR-0009](../adr/0009-analytical-delta-t.md).

## Review outcome

This package defines the common mathematical primitives required before baseline models:

1. estimation windows and return treatment;
2. the finite weighted VaR convention;
3. the finite weighted Expected Shortfall algorithm;
4. analytical delta-normal VaR and ES;
5. covariance estimation and matrix health;
6. random-number generation and stream derivation;
7. scenario weights and finite-number policy;
8. contribution methods by capability;
9. Monte Carlo uncertainty and convergence evidence.

The recommendations preserve raw signed P&L internally and express public risk as
non-negative loss.

## Decision 1: Estimation window and return treatment

### Options

#### Option A — Use every available observation

Maximizes sample size but changes model memory unpredictably and can make comparisons
depend on security inception dates.

#### Option B — One common rolling window

Use the most recent eligible aligned observations with a fixed target and minimum.

#### Option C — Independent windows by model

May improve individual fits but weakens common-date model comparison and makes
differences harder to explain.

### Recommendation

Use a common Release 1 target, while allowing a model to declare a stricter minimum or
approved specialized window later.

Accepted D045 accepts D013:

> Release 1 baseline fitting uses the most recent 1,250 eligible aligned daily log
> returns ending at the forecast as-of boundary. The common minimum is 750. A sample of
> 750–1,249 observations is permitted with a short-history warning. Fewer than 750 is
> an error. A non-default window is an explicit calculation input and must be identical
> across compared models unless the report explains the approved model-specific
> requirement.

Return treatment:

- covariance estimators center the estimation sample when estimating covariance;
- the one-day forecast mean remains zero;
- analytical normal and normal Monte Carlo use zero-mean shocks;
- plain Historical Simulation uses observed aligned return vectors unchanged—no
  centering, volatility scaling, clipping, or winsorization;
- FHS and Student-t location/standardization rules are defined in their model packages;
- missing observations are never filled to reach the target.

This distinguishes statistical centering used to estimate covariance from an assumed
non-zero forecast drift.

## Decision 2: Finite weighted VaR

### Problem

Software packages expose several incompatible sample-quantile definitions. Linear
interpolation between observed losses can create a value that is not an outcome in the
finite weighted scenario distribution.

### Options

#### Option A — A generic software-library default

Convenient but dependency versions can change meaning, and unweighted interpolation
does not naturally generalize to scenario weights.

#### Option B — Weighted empirical inverse CDF

Treat the scenarios and their weights as the complete finite distribution. Select the
smallest loss whose cumulative probability reaches the confidence level.

#### Option C — Hyndman–Fan median-unbiased interpolation

Statistically motivated for estimating a continuous population quantile, but less
natural for a finite scenario distribution with explicit weights.

### Recommendation

Accept **Option B**.

Accepted D046 accepts D019:

> Version 1 finite-scenario VaR uses the left-continuous weighted empirical loss
> quantile
>
> `q_c = inf { l : F_L(l) >= c }`.
>
> It does not linearly interpolate loss values. Public VaR is `max(0, q_c)`. The raw
> loss quantile, confidence level, algorithm ID, and boundary scenario information are
> retained.

Algorithm:

1. validate finite loss values and probability weights;
2. sort loss ascending, using `scenario_id` as the deterministic tie-breaker;
3. combine equal loss values for cumulative-mass evaluation while retaining member IDs;
4. compute cumulative weight with compensated summation;
5. choose the first loss whose cumulative weight is greater than or equal to `c`;
6. retain the selected loss, cumulative mass immediately before/after it, and boundary
   IDs;
7. floor only the public value at zero.

Equivalently, one may scan losses from worst to best until worst-tail mass reaches
`1-c`; the versioned implementation must prove the two views agree.

Ties:

- VaR is the tied loss value;
- scenario IDs do not change the value;
- tie membership and probability mass remain diagnostic data.

Supported confidence levels:

- public Release 1 VaR: 0.95, 0.975, and 0.99;
- other levels are rejected by the Release 1 public schema rather than silently
  accepted as an undocumented extension.

## Decision 3: Finite weighted Expected Shortfall

### Problem

Conditioning only on losses greater than or equal to a sample VaR can consume too much
probability when the VaR boundary has a point mass. Expected Shortfall must use exactly
the worst `1-c` probability mass.

### Recommendation

Accepted D047 completes D027:

> Version 1 finite-scenario Expected Shortfall is the probability-weighted mean of
> exactly the worst `alpha = 1-c` loss mass. It consumes complete worst observations
> and a fractional boundary observation when required. It is calculated from the raw
> loss distribution and is not conditioned on publicly floored VaR.

Algorithm:

1. set `alpha = 1-c`;
2. sort losses descending, using `scenario_id` as deterministic tie-breaker;
3. initialize remaining mass to `alpha`;
4. for each loss, consume `min(weight, remaining_mass)`;
5. add consumed weight times loss;
6. stop when remaining mass is zero within the weight tolerance;
7. divide the accumulated weighted loss by `alpha`;
8. retain raw ES, boundary fraction, effective full-equivalent tail count, and selected
   scenario IDs;
9. public ES is `max(0, raw_ES)`.

Boundary ties:

- when several scenarios have the same boundary loss, the ES value is independent of
  which tied IDs supply the fractional mass;
- contribution allocation across tied scenarios uses proportional allocation over all
  tied boundary weight, not arbitrary scenario-ID order;
- the manifest records the tie-allocation algorithm version.

Expected properties:

- raw ES is greater than or equal to raw VaR for a valid loss distribution, within a
  versioned numerical tolerance;
- an all-profitable scenario set retains negative raw VaR/ES and reports zero public
  VaR/ES;
- zero public flooring never changes raw tail membership or raw contributions.

Supported public levels:

- 0.975 and 0.99.

## Decision 4: Analytical delta-normal risk

### Definition

Let:

- `x` be the ordered vector of signed current dollar exposures
  `quantity × approved_current_mark`;
- `Σ` be the estimated one-day covariance matrix of aligned asset log returns;
- `σ_p = sqrt(xᵀ Σ x)`;
- `z_c` be the standard-normal quantile at confidence `c`;
- `φ` be the standard-normal density.

With zero forecast mean:

```text
raw VaR(c) = z_c × σ_p
raw ES(c)  = φ(z_c) / (1-c) × σ_p
```

### Recommendation

Accepted D048:

> Delta-normal is the analytical Release 1 control. It uses signed current dollar
> exposure, zero one-day mean, and a validated one-day covariance matrix. It produces
> analytical VaR and ES without fabricating scenarios. Cash has zero market exposure.

Edge cases:

- `σ_p² < 0` is always an error;
- a tiny negative value attributable only to an approved floating-point tolerance is
  not silently floored; the matrix-health service must first classify it;
- `σ_p = 0` produces raw and public VaR/ES of zero plus a zero-risk diagnostic;
- zero or negative net portfolio value does not invalidate absolute-dollar risk because
  exposure, not portfolio percentage, drives the calculation;
- percentage risk may be unavailable when the chosen denominator is zero or invalid;
- analytical formula/library versions are retained in the model result.

### D117 analytical delta-t extension

For Student-t semantic major 2, let `C` be the accepted return covariance, `nu > 2`
the common fitted degrees of freedom, `v = xᵀCx`, `sigma = sqrt(v)`, and
`s = sigma × sqrt((nu - 2) / nu)`. For confidence `c`, let
`q = t_nu_inverse_cdf(c)` and `f_nu(q)` be the standard univariate Student-t density.
The covariance-matched multivariate-t closure under the linear loss `L = -xᵀr`
gives:

```text
raw VaR(c) = s × q
raw ES(c)  = s × ((nu + q²) / (nu - 1)) × f_nu(q) / (1 - c)
public VaR(c) = max(0, raw VaR(c))
public ES(c)  = max(0, raw ES(c))
```

`s` is the Student-t scale, not its standard deviation. The factor
`sqrt((nu - 2) / nu)` is therefore mandatory when `C` is covariance. No draw, exact
`exp(r)-1` revaluation, scenario tail, or long-only notional cap enters this analytical
method; its unbounded linear-loss limitation is disclosed. Evaluation algorithm ID is
`ANALYTICAL_DELTA_T_V1`; formula IDs are
`COVARIANCE_MATCHED_STUDENT_T_VAR_V1` and
`COVARIANCE_MATCHED_STUDENT_T_ES_V1`.

## Decision 5: Covariance estimation and matrix health

### Options

#### Option A — Sample covariance

Transparent but can be singular or unstable, especially with correlated positions or
limited aligned history.

#### Option B — Ledoit–Wolf linear shrinkage to a scaled identity target

Produces a better-conditioned baseline while remaining interpretable and deterministic.

#### Option C — Eigenvalue clipping

Can create a positive matrix but silently changes risk-factor structure unless governed
by a separately justified repair policy.

#### Option D — Factor covariance

Useful at scale but outside the Release 1 foundation.

### Recommendation

Accept **Option B** as the primary estimator and reject silent clipping.

Accepted D049 accepts D015:

> Delta-normal, normal Monte Carlo, and Student-t use the Ledoit–Wolf linear shrinkage
> covariance estimator with a scaled-identity target, applied to centered aligned daily
> log returns. The estimator name, mathematical version, implementation version,
> shrinkage intensity, target scale, observations, and ordered assets are recorded.

Matrix-health policy:

1. all entries must be finite;
2. diagonal variances must be strictly positive;
3. numerical symmetry residual is measured before any normalization;
4. a relative symmetry residual no greater than `1e-12` permits the explicit
   normalization `(Σ + Σᵀ)/2`, which is recorded;
5. a larger residual is an error;
6. eigenvalues are calculated with a symmetric eigensolver;
7. minimum eigenvalue must be strictly positive;
8. condition number above `1e8` is a warning;
9. condition number above `1e12` is an error;
10. Cholesky decomposition must succeed before normal scenario generation.

No release calculation:

- clips eigenvalues;
- adds an unrecorded diagonal jitter;
- substitutes sample covariance;
- reuses a prior covariance;
- drops a security to make the matrix pass.

If future evidence shows the thresholds are unsuitable, change them through a decision
record and matrix-health regression fixtures.

## Decision 6: Random generator and deterministic streams

### Options

#### Option A — Global NumPy random state

Simple but vulnerable to accidental consumption order, hidden coupling, and parallel
non-reproducibility.

#### Option B — Explicit `Generator`, fixed bit generator, and stable child streams

Every stochastic capability owns an explicit stream derived from the root seed and
stable semantic keys.

#### Option C — Operating-system entropy by default

Appropriate for unpredictable simulations but conflicts with mandatory reproducibility.

### Recommendation

Accept **Option B** using NumPy `PCG64DXSM` and `SeedSequence`, subject to a material
dependency ADR.

Accepted D050:

> Release 1 stochastic calculations use an explicit NumPy `Generator` backed by
> `PCG64DXSM`. A user-supplied unsigned 128-bit root seed is mandatory. Independent
> child streams are derived from stable semantic spawn keys, never from worker
> scheduling or ambient global state.

D117 narrows this current stochastic boundary to
`DELTA_NORMAL/NORMAL_MONTE_CARLO_VALIDATION`. Analytical delta-normal, analytical
delta-t, HS, and deterministic FHS prohibit random streams. The generic rules below
remain controls wherever a stochastic capability is present.

Stable stream dimensions:

```text
calculation schema version
child calculation ID
model family
evaluation method
purpose (fit / scenario / uncertainty)
forecast session and target session when time-indexed
replication index
```

Rules:

- model names map to versioned integer spawn-key codes;
- adding or reordering enabled models does not change another model's stream;
- worker count and task scheduling do not change streams;
- scenario order is stable within each replication;
- batching must reproduce the same scenario sequence as an unbatched run;
- batch size is operational only after a direct invariance test proves this for every
  distribution transform; otherwise it becomes a calculation input;
- no function accesses a module-global generator;
- generator, bit-generator, SeedSequence, NumPy, and distribution-transform versions
  are recorded;
- separate model families receive independent streams;
- common random numbers across different model families are disabled in Release 1;
- common random numbers across forecast dates are disabled in Release 1; the exact
  forecast/target session pair is part of every time-indexed stream key;
- normal MC validation uses its own declared delta-normal validation stream.

Seed behavior:

- no time-based or OS-generated seed for an accepted calculation;
- development tools may generate a seed only if they print and persist it before any
  draw, but that seed then becomes an ordinary calculation input;
- replay uses the recorded root seed and exact numerical dependency versions.

## Decision 7: Scenario weights and finite-number policy

### Recommendation

Accepted D051:

> Every stored scenario carries an explicit finite, non-negative binary64 weight.
> Weight validation uses compensated summation. A total within `1e-12` absolute of one
> is explicitly normalized to one under a versioned policy; a larger deviation is an
> error.

Rules:

- equal-weight methods construct weight `1/n` for every scenario;
- normalization factor and pre-normalization sum are retained in diagnostics;
- zero-weight scenarios are not stored in completed Release 1 results;
- positive total probability is mandatory;
- all returns, prices, values, P&L, losses, weights, and risk statistics must be finite;
- return, price, or valuation overflow fails the affected model—no clipping,
  winsorization, or maximum-loss substitution;
- scenario IDs are unique and stable within a calculation;
- ordered risk-factor IDs must exactly match valuation input ordering;
- Historical Simulation uses one scenario per aligned historical date with equal
  explicit weights and no random stream.

## Decision 8: Position and group contributions

### Options

#### Option A — One contribution method forced onto all models

Uniform in appearance but mathematically misleading because analytical and empirical
quantile risks have different differentiability.

#### Option B — Capability-appropriate additive contributions

Use Euler contributions for analytical elliptical risk and exact tail-average
position-loss contributions for scenario ES.

#### Option C — Defer all attribution

Avoids complexity but fails the Release 1 usefulness requirement.

### Recommendation

Accept **Option B** with explicit availability.

Accepted D052:

> Release 1 requires additive analytical VaR/ES contributions for delta-normal and
> additive scenario-tail ES contributions for scenario-capable models. Scenario VaR
> contributions are not claimed in Release 1 unless a later approved method proves
> meaningful and additive.

D117 extends the analytical elliptical branch to Student-t: analytical delta-t requires
signed Euler VaR and ES contributions using covariance marginal-risk shares, while
Student-t scenario-tail contributions are superseded and unavailable in v2.

Delta-normal contribution for position `i`:

```text
marginal_sigma_i = (Σx)_i / σ_p
sigma_contribution_i = x_i × marginal_sigma_i
VaR_contribution_i = z_c × sigma_contribution_i
ES_contribution_i = φ(z_c)/(1-c) × sigma_contribution_i
```

Rules:

- contributions are signed loss contributions; negative values identify hedges;
- position contributions sum to raw portfolio VaR/ES within tolerance;
- cash contribution is zero;
- groups are exact sums of position contributions using snapshot classifications;
- `UNKNOWN` classification remains its own visible group.

Scenario ES contributions:

1. retain position-level signed scenario P&L from additive cash-equity valuation;
2. convert each position to scenario loss;
3. apply the exact portfolio ES tail weights, including proportional tied-boundary
   mass;
4. average position losses with those tail weights;
5. verify that positions plus cash sum to raw portfolio ES.

Public flooring:

- contribution values remain tied to raw risk;
- they are not individually floored;
- if public ES is zero because raw ES is negative, the report labels raw diagnostic
  contributions and does not imply they sum to the floored public value.

Availability:

- delta-normal analytical VaR and ES contributions: required;
- analytical delta-t VaR and ES contributions: required;
- Historical Simulation and FHS scenario ES contributions: required;
- scenario VaR contributions: `NOT_APPLICABLE` in Release 1;
- normal MC validation contributions: validation evidence, not a promoted output.

For analytical delta-t, let `v = xᵀCx` and define
`a_i = x_i(Cx)_i / v` when `v > 0`. Then
`VaR_contribution_i = a_i × raw_VaR` and
`ES_contribution_i = a_i × raw_ES`. These remain signed, sum to raw portfolio risk,
and assign cash zero. The zero-variance portfolio returns zero risk and zero
contributions under the accepted zero-risk diagnostic.
The contribution discriminator is `ANALYTICAL_EULER` and its algorithm ID is
`ANALYTICAL_EULER_STUDENT_T_CONTRIBUTION_V1`.

## Decision 9: Concrete market-model protocol and identifiers

### Recommendation

Accepted D074:

> Release 1 uses one closed, typed `MarketModel` protocol. A model declares an immutable
> descriptor and supported evaluation capabilities, accepts only validated
> lineage-bearing fit/evaluation requests, and returns a discriminated success/failure
> outcome. Scenario methods emit joint market returns; the analytical delta-normal
> method consumes a valuation-produced exposure input and emits reproducible analytical
> risk. Expected data, validation, and calibration failures are typed outcomes, not
> exceptions or silent empty results.

D117 extends D074's analytical exposure/result clause to
`STUDENT_T/ANALYTICAL_DELTA_T`; delta-normal and delta-t are the two current
`ANALYTICAL_RISK` evaluations.

This decision makes DF-106 concrete. It refines the conceptual interface without
changing ADR-0001's module boundary.

### Registered identifiers

Closed Release 1 `model_family` values:

- `DELTA_NORMAL`;
- `HISTORICAL_SIMULATION`;
- `FILTERED_HISTORICAL_SIMULATION`;
- `STUDENT_T`.

Closed Release 1 `evaluation_method` values and capabilities:

| Model family | Evaluation method | Output discriminant | Stochastic stream | Independent forecast/promotion candidate |
|---|---|---|---|---|
| `DELTA_NORMAL` | `ANALYTICAL` | `ANALYTICAL_RISK` | prohibited | yes, as the delta-normal family |
| `DELTA_NORMAL` | `NORMAL_MONTE_CARLO_VALIDATION` | `SCENARIO` | required | no |
| `HISTORICAL_SIMULATION` | `EMPIRICAL_HISTORICAL` | `SCENARIO` | prohibited | yes |
| `FILTERED_HISTORICAL_SIMULATION` | `FILTERED_HISTORICAL` | `SCENARIO` | required | yes |
| `STUDENT_T` | `ANALYTICAL_DELTA_T` | `ANALYTICAL_RISK` | prohibited | yes |

The FHS row above records the 2026-07-25 semantic-major-v1 capability and is superseded
for current Release 1 calculations by DR-09's deterministic semantic-major-v2 methods.
The Student-t row is the current D117 semantic-major-v2 capability. Its v1
`STUDENT_T_MONTE_CARLO`/`SCENARIO` identity remains readable historical data only.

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

`registered_model_slug` is respectively `delta-normal`, `historical-simulation`,
`filtered-historical-simulation`, or `student-t`. `model_semantic_version` uses
`MAJOR.MINOR.PATCH`; any change to formulas, fitted-state meaning, parameterization,
default financial behavior, or output semantics increments at least the appropriate
semantic/algorithm version.

Identifiers have distinct meanings:

- `model_definition_id` is
  `ere:<registered_model_slug>:<model_semantic_version>`;
- `model_configuration_id` is
  `config-sha256-<64-lowercase-hex>`, the SHA-256 of canonical UTF-8 JSON containing
  only the validated, normalized model-specific configuration;
- public `model_id` is
  `model-sha256-<64-lowercase-hex>`, derived from the identity payload below.

The `model_id` identity payload contains exactly:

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

Capability rows use the closed Release 1 evaluation-method order in the table above.
The payload omits the derived `model_id`. Its canonical UTF-8 JSON follows accepted
D039; `model_id` equals the literal prefix `model-sha256-` followed by the lowercase
SHA-256 hex digest of those bytes. The exact same payload produces the same `model_id`;
any changed configuration, capability algorithm, fit algorithm, semantic version, or
code source produces a different one. Multiple same-family variants can therefore
coexist without collision.

`model_id` identifies the configured candidate implementation, not one fit or
calculation. `fitted_model_id` additionally commits to the model ID and immutable
fitted state, while `calculation_id` additionally commits to the run inputs and
numerical/dependency execution profile. Within one calculation, at most one result may
exist for each `(model_id, evaluation_method)` pair; a duplicate is a validation error,
not an overwrite. The exact code source and dependency/numerical execution profile
remain calculation-identity inputs, so a code change or execution-profile change
cannot hide behind an unchanged semantic version.

### Protocol operations

The language-neutral protocol has five operations:

```text
descriptor() -> ModelDescriptor
capabilities() -> ordered EvaluationCapability[]
fit(ModelFitRequest) -> ModelFitOutcome
evaluate(FittedModel, ModelEvaluationRequest, RandomStream?) -> ModelEvaluationOutcome
diagnostics(FittedModel) -> ModelDiagnostics
```

`ModelFitRequest` contains:

- child calculation ID and code-source/numerical-execution-profile IDs;
- forecast as-of timestamp and session;
- return-snapshot ID/hash plus ordered risk-factor IDs;
- exact selected return dates and validated finite return matrix;
- point-in-time/data-vintage mode and source hashes;
- estimation-window and data-quality policy IDs;
- normalized model/optimizer configuration ID and hash;
- an optional prior state only when a later decision explicitly authorizes that
  capability; every Release 1 method currently prohibits it.

The request contains no portfolio positions, current marks, scenario prices, report
settings, or mutable runtime services.

`ModelFitOutcome` is a discriminated union:

- `FIT_COMPLETED` or `FIT_COMPLETED_WITH_WARNINGS` with one immutable `FittedModel`;
- `FIT_FAILED` with typed `ControlFinding` records and no fitted state.

`FittedModel` contains:

- content-addressed `fitted_model_id`;
- the exact `ModelDescriptor`, including `model_id`;
- fit as-of time, ordered factors, estimation boundaries, and effective observations;
- input/configuration/code/dependency/numerical-profile lineage;
- finite fitted parameters and algorithm IDs;
- convergence, fallback, and common/model-specific diagnostics.

Its ID is `fitted-model-sha256-<64-lowercase-hex>`, the SHA-256 of canonical
deterministic fitted-state content including `model_id`. Operational duration, host,
and attempt ID are excluded. A failed or partial object can never be used as a fitted
state.

`ModelEvaluationRequest` contains:

- child calculation ID, `fitted_model_id`, and requested `evaluation_method`;
- one-US-session horizon and exact confidence levels;
- ordered risk-factor IDs, which must exactly equal the fitted order;
- scenario count/profile plus semantic stream identity only when the capability is
  stochastic;
- requested output capabilities and storage profile;
- `AnalyticalExposureInput` only for `DELTA_NORMAL/ANALYTICAL` and
  `STUDENT_T/ANALYTICAL_DELTA_T`.

`AnalyticalExposureInput` is produced by the valuation layer and contains its portfolio
snapshot hash, valuation-policy ID, USD current value, ordered signed dollar-exposure
vector, and exposure-vector hash. The model never derives marks, quantities, cash, or
portfolio value.

`ModelEvaluationOutcome` is a discriminated union:

- `EVALUATION_COMPLETED` or `EVALUATION_COMPLETED_WITH_WARNINGS` with exactly one
  `ScenarioModelOutput` or `AnalyticalRiskOutput`;
- `EVALUATION_FAILED` with typed findings and no success payload.

`ScenarioModelOutput` contains joint finite log returns in the exact factor order,
stable scenario IDs, explicit weights, horizon, stream lineage where applicable,
algorithm/version IDs, availability states, and diagnostics. It contains no portfolio
value or P&L; shared valuation and risk layers add those downstream.

`AnalyticalRiskOutput` contains the analytical exposure-input hash, covariance/state
lineage, formula IDs, supported levels, raw/public VaR and ES, units, approved
contributions, availability states, and reproduction diagnostics. It never fabricates
scenario rows or empirical tail scenarios.

### Exhaustive validation and failure behavior

- the requested family/method pair must appear in `capabilities()`;
- fitted descriptor, state ID, code source, configuration, factor order, as-of
  boundary, and request lineage must match exactly;
- a random stream is required for a stochastic capability and rejected for a
  deterministic capability;
- analytical exposure input is required for `DELTA_NORMAL/ANALYTICAL` and
  `STUDENT_T/ANALYTICAL_DELTA_T` and rejected elsewhere;
- `STUDENT_T/ANALYTICAL_DELTA_T` rejects random streams, scenario counts, replication
  settings, and Monte Carlo precision settings;
- scenario counts are required only for scenario capabilities;
- every output value, parameter, weight, identifier, and ordering rule is validated
  before the outcome can be completed;
- expected validation, matrix, calibration, or numerical failures return stable
  `ControlFinding` codes; unexpected software defects propagate to the orchestration
  layer as internal errors and can never be mislabeled as model failure;
- orchestration exhaustively maps the outcome to DR-01 availability states and accepted
  D043 whole-run policy.

## Monte Carlo uncertainty and convergence

Historical accepted D075, as narrowed first by DR-09 and then by D117, now applies only
to normal-MC validation:

> Every stochastic Release 1 scenario method reports a pooled-scenario point estimate
> plus deterministic replicated-simulation precision evidence. Exactly 20 independent
> semantic child streams partition the declared total scenario count and support a
> standard error, two-sided 95% Student-t interval, and the quantitative precision
> gates below. Normal Monte Carlo validation must also satisfy the declared convergence
> ladder and final analytical-error gates below.

### Replicated batch estimator

For every stochastic scenario method, `total_scenario_count = N` is the pooled total,
not a per-replication count. Release 1 uses exactly `R = 20` deterministic independent
replications derived from stable child streams. For zero-based replication `r`:

```text
base = N // R
remainder = N % R
n_r = base + 1  when r < remainder
n_r = base      otherwise
```

Replication `r` owns semantic child-stream ID `rep-rrrr` and its zero-based
within-replication scenarios have IDs
`rep-rrrr/scenario-ssssssss`. The pooled scenario order is ascending
`(replication_index, within_replication_index)`. Release 1 normal-MC validation
scenarios each have weight `1 / N`; the root seed, stream-derivation algorithm, every
child-stream ID, `n_r`, and scenario-ID range are retained. FHS uses deterministic
enumeration and analytical delta-t emits no scenarios.

For a risk estimator `T`:

1. calculate `T_r` for each replication;
2. calculate the mean replication estimate;
3. estimate full-sample standard error as
   `sample_std(T_r) / sqrt(R)`;
4. calculate half-width
   `h = t_(0.975, 19) * sample_std(T_r) / sqrt(20)` and report the corresponding
   two-sided 95% Student-t interval for the replication mean;
5. also calculate the pooled-scenario point estimate;
6. report both and their difference;
7. apply the finite-tail and quantitative precision gates below.

The pooled estimate is the public point result. Replication estimates support precision
diagnostics; they are not silently averaged in place of the declared estimator.

The required normal-MC validation statistics are VaR at `0.95`, `0.975`, and `0.99`
and ES at `0.975` and `0.99`. Each replication must satisfy:

```text
n_r * (1 - maximum_requested_confidence_level) >= 20
```

Thus a calculation requesting 99% risk needs at least 2,000 scenarios in every
replication. `DAILY_FINAL` supplies 5,000 per replication and is eligible for precision
evidence. `DEVELOPMENT` supplies 500 per replication, receives
`INSUFFICIENT_REPLICATION_TAIL`, and is never accepted evidence.

Let `G` be gross market exposure from the valuation layer: the sum of the absolute
signed USD dollar exposures of all equity and ETF positions; settled cash is excluded.
For each required statistic:

```text
VaR_tolerance = max(0.02 * abs(T_pooled), 0.0001 * G, 1 USD)
ES_tolerance  = max(0.05 * abs(T_pooled), 0.0002 * G, 1 USD)
```

The interval-width gate requires `h <= tolerance`. The pooled-consistency gate requires
`abs(T_pooled - mean(T_r)) <= max(h, tolerance)`. All inputs and derived values must be
finite, and every replication must satisfy the expected-tail rule.

Each statistic has exactly one `precision_status`, selected in this precedence order:

1. `NONFINITE`;
2. `INSUFFICIENT_REPLICATION_TAIL`;
3. `INTERVAL_TOO_WIDE`;
4. `POOLED_REPLICATION_MISMATCH`;
5. `PRECISION_PASS`.

Accepted release, benchmark, or regression evidence requires `PRECISION_PASS` for
every required normal-MC validation statistic. Research and development calculations
may retain a non-passing diagnostic with
`COMPLETED_WITH_WARNINGS`, but it is never accepted evidence. A failure never silently
increases `N`: a larger total is a new configuration and calculation ID. For holdout
evidence, `N` is locked before the holdout is opened.

Normal MC validation must pass these same generic finite-tail, interval-width, and
pooled-consistency gates and also the analytical convergence gate below. It remains
validation evidence rather than a fifth promotion candidate.

Required diagnostics:

- total scenario count, replication count, allocation vector, and scenario-ID ranges;
- root seed and child-stream identities;
- point estimate, standard error, confidence interval, and relative standard error;
- effective tail mass/count;
- pooled-versus-replication-mean difference;
- tolerance components, final tolerance, and `precision_status`;
- stability across a versioned scenario-count ladder for formal convergence tests.

### Normal MC convergence gate

The synthetic validation suite uses known zero-mean normal portfolios and a declared
scenario-count ladder. At the final count:

- Monte Carlo VaR and ES must be within three estimated standard errors of analytical
  values;
- relative error must also be no greater than 2% when the analytical value is
  materially non-zero;
- covariance recovery and first two moments must pass their independently declared
  tolerances;
- the fixed-seed result must be reproducible;
- a deliberately smaller sample must demonstrate the expected reduction in error or
  interval width statistically, not necessarily monotonically at every step.

Each synthetic fixture records its exact count, seed, analytical values, tolerance
rationale, and expected deterministic result. Statistical test thresholds are reviewed
for false-failure risk before acceptance.

### Default scenario counts

Accepted Release 1 profiles:

| Profile | Total scenarios | Use |
|---|---:|---|
| `DEVELOPMENT` | 10,000 | local iteration; not release evidence |
| `DAILY_FINAL` | 100,000 | ordinary normal-MC validation result |
| `CONVERGENCE_SLOW` | at least 1,000,000 | synthetic slow-suite evidence |

Scenario count is always a calculation input and means the pooled total under the
allocation rule above. A model may require a separately configured larger total to meet
an accepted precision threshold; the report must disclose the actual total and
allocation.

Historical Simulation uses its observed scenario count and does not use these profiles.

## Accepted cross-document synchronization

The accepted D045–D052 and D074–D075 contract is synchronized through:

- add D045–D052 and D074–D075 to the decision log;
- update conventions with loss-domain VaR and the exact finite ES algorithm;
- update the model contract with estimation, covariance, RNG, weight, and contribution
  capabilities plus the concrete D074 protocol;
- update result schemas with algorithm IDs, boundary diagnostics, matrix health,
  uncertainty, and contribution availability;
- update the example configuration with versioned risk, covariance, RNG, stream,
  scenario-profile, and tolerance settings;
- ADR-0003, which controls later numerical-dependency selection and activation;
- update testing strategy with exact finite distributions, matrix fixtures, seed/batch
  invariance, contribution reconciliation, and convergence ladders;
- update acceptance criteria and offline design reference;
- resolve DF-101–DF-109.

All design-document synchronization items above are complete in the current worktree.
Numerical dependencies, implementations, and statistical evidence remain gated work.

## Verification required by these decisions

When implementation is later authorized:

- hand-calculated weighted VaR handles ties and unequal weights;
- hand-calculated weighted ES consumes exactly the required mass;
- public flooring never changes raw tail membership;
- analytical normal VaR, ES, and contributions match independent calculations;
- Ledoit–Wolf covariance and matrix diagnostics match independent fixtures;
- invalid covariance never receives silent clipping or jitter;
- identical stable stream keys reproduce results independent of model order and worker
  count;
- batch-size invariance is directly tested or batch size enters calculation identity;
- scenario weights and asset ordering fail closed;
- every family/method capability pair returns the correct discriminated output, and
  mismatched methods, factors, stream presence, or analytical exposure inputs fail with
  stable codes;
- model code produces no scenario portfolio value/P&L and derives no current marks;
- contribution sums reconcile to raw portfolio risk;
- uncertainty intervals and normal MC convergence pass fixed-seed synthetic evidence.

## Research basis

- Rob J. Hyndman and Yanan Fan, “Sample Quantiles in Statistical Packages,”
  *The American Statistician* 50(4), 1996:
  <https://robjhyndman.com/publications/quantiles/>.
- Carlo Acerbi and Dirk Tasche, “On the Coherence of Expected Shortfall,”
  *Journal of Banking & Finance* 26(7), 2002:
  <https://arxiv.org/abs/cond-mat/0104295>.
- Olivier Ledoit and Michael Wolf, “A Well-Conditioned Estimator for
  Large-Dimensional Covariance Matrices,” *Journal of Multivariate Analysis* 88(2),
  2004: <https://doi.org/10.1016/S0047-259X(03)00096-4>.
- NumPy, “Random sampling,” “Bit generators,” and “Parallel random number generation”:
  <https://numpy.org/doc/stable/reference/random/>,
  <https://numpy.org/doc/stable/reference/random/bit_generators/index.html>, and
  <https://numpy.org/doc/stable/reference/random/parallel.html>.

## Consequences and reversal

The empirical inverse quantile is intentionally conservative relative to interpolated
sample values and generalizes directly to weights. The fractional-mass ES definition
handles discrete distributions without consuming excessive boundary probability.

Changing a quantile, ES, covariance, generator, stream, or contribution algorithm later
requires a new algorithm/schema version and regression evidence. Historical artifacts
retain their original semantics.

## Owner acceptance

The project owner accepted DR-04 as recommended on 2026-07-25, including decisions
D045–D052 and D074–D075. This acceptance authorizes synchronization of the design
documents; at that historical review point it did not by itself authorize application
implementation. The design gate was later closed on 2026-08-08 for confirmed baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` by
`4c5e47693f6482d781bb1bbb23886044d5606b65`; independent dependency audit and the
qualification commit still precede implementation.
