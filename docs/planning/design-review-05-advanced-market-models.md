# Design Review 05: Advanced Market Models

- Status: Accepted
- Owner approval: Accepted 2026-07-25
- Design-finalization items: DF-201–DF-204
- Existing decisions addressed: D016, D017, D018
- Accepted decision records: D053–D057
- Current implementation state: M1-001/M1-002 complete; GARCH, FHS, Student-t, and
  model tests are not started
- Design gate: Closed by `4c5e47693f6482d781bb1bbb23886044d5606b65`
- Confirmed design baseline: `b4aed678ebe3ca518fb6676eb991702894fe9047`

> **Historical record and accepted supersession notice:** This file preserves the
> owner-accepted 2026-07-25 model decisions. Owner-accepted DR-09/D087–D107
> (2026-08-08) supersedes D056's random complete-row FHS resampling with
> `DETERMINISTIC_FILTERED_HISTORICAL_1D` and
> `DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D` under accepted ADR-0007. The
> GJR/GARCH fit and sole symmetric fallback remain. Pre-M1 dependency qualification
> passes its technical checks and mandatory independent audit; the dedicated commit
> records it. M1-001 implements shared domain primitives and M1-002 adds only shared
> internal vocabulary/status policy; advanced market-model work remains unstarted.

> **Accepted D117/ADR-0009 post-gate amendment (2026-08-09):** The 2026-07-25 review
> remains historical. D117 replaces semantic-major-v1 Student-t Monte Carlo in full
> with semantic-major-v2 analytical delta-t for current Release 1 calculations. Family
> `STUDENT_T`, slug `student-t`, the zero-location covariance-matched multivariate-t fit,
> one common fitted `nu`, its bounds/health rules, no calibration fallback, and
> independent promotion-candidate status remain. Evaluation is
> `ANALYTICAL_DELTA_T`/`ANALYTICAL_RISK` using linear loss `L = -xᵀr`, closed-form
> VaR/ES, and signed analytical Euler contributions. RNG, scenario count, replication,
> Monte Carlo precision, scenario rows/weights/tails, and scenario contributions are
> prohibited or `NOT_APPLICABLE`; normal-MC validation alone remains stochastic.
> Historical v1 identities/artifacts remain readable and are never pooled with or
> reinterpreted as v2. See [ADR-0009](../adr/0009-analytical-delta-t.md).

## Review outcome

This package defines:

1. the conditional-variance interface shared by GARCH models;
2. the GJR-GARCH(1,1) primary specification;
3. deterministic calibration, diagnostics, and GARCH(1,1) fallback;
4. Filtered Historical Simulation residual construction and joint resampling;
5. the parametric multivariate Student-t model, fitting, analytical delta-t evaluation,
   and failure policy under the D117 amendment.

Every model remains behind the common market-model capability contract. No model values
the portfolio.

## Decision 1: Conditional-volatility interface

### Purpose

Conditional volatility is a reusable model service, not an FHS-specific procedural
detail. It consumes one ordered return series and produces a fitted state, an aligned
conditional-variance series, standardized residuals, diagnostics, and a one-step
forecast.

### Recommendation

Accepted D053:

> Release 1 defines a univariate conditional-volatility protocol used independently
> for each ordered portfolio risk factor. The protocol has fixed zero conditional mean,
> accepts only as-of-eligible returns, and returns immutable fitted state and complete
> lineage. It cannot select data, generate cross-asset dependence, or value positions.

Conceptual interface:

```python
class ConditionalVolatilityModel:
    def fit(
        returns,
        as_of_timestamp,
        configuration,
    ) -> FittedVolatilityModel: ...

    def filter(
        fitted_model,
        returns,
    ) -> ConditionalVarianceSeries: ...

    def forecast_one_step(
        fitted_model,
        latest_return,
        latest_variance,
    ) -> PositiveVariance: ...

    def diagnostics(
        fitted_model,
        variance_series,
        standardized_residuals,
    ) -> VolatilityDiagnostics: ...
```

Required fitted-state fields:

- specification and semantic version;
- ordered security ID;
- as-of timestamp and estimation dates;
- observation count and return-snapshot hash;
- fixed conditional-mean policy;
- parameter values and constraints;
- presample-variance method and value;
- objective/likelihood definition;
- optimizer name/version, deterministic starts, tolerances, iterations, and termination;
- convergence and boundary state;
- fallback record when applicable;
- one-step conditional-variance forecast;
- diagnostics and warnings.

Required invariants:

- conditional variances are finite and strictly positive;
- residual and variance dates align exactly to input dates;
- no future observation enters fit, filter, or forecast;
- reusing prior fitted state is prohibited unless a separately approved cache identity
  proves exact input equivalence;
- a failed calibration never emits standardized residuals or a forecast.

## Decision 2: GJR-GARCH(1,1) primary specification

### Model

For zero-mean daily return innovation `epsilon[t] = r[t]`:

```text
h[t] =
    omega
    + alpha × epsilon[t-1]^2
    + gamma × I(epsilon[t-1] < 0) × epsilon[t-1]^2
    + beta × h[t-1]
```

Under a symmetric innovation distribution, the persistence measure is:

```text
alpha + beta + gamma / 2
```

The asymmetric term allows negative equity shocks to increase subsequent variance more
than equal positive shocks.

### Options

#### Option A — Symmetric GARCH(1,1) only

Simpler and robust, but ignores the accepted equity leverage/asymmetry motivation for
the primary conditional-volatility challenger.

#### Option B — GJR-GARCH(1,1) primary with symmetric fallback

Models negative-shock asymmetry while retaining a nested deterministic fallback.

#### Option C — EGARCH or richer asymmetric model

Flexible but adds logarithmic-variance parameterization, interpretation, and calibration
risk before the foundation has evidence.

### Recommendation

Accept **Option B**.

Accepted D054 accepts D016:

> FHS uses zero-mean Gaussian-QMLE GJR-GARCH(1,1) as its primary per-security
> conditional-volatility model. Parameters obey strict positivity and covariance-
> stationarity constraints. Symmetric GARCH(1,1), obtained by fixing `gamma = 0`, is
> the only Release 1 calibration fallback.

Parameter constraints:

```text
omega > 0
alpha >= 0
gamma >= 0
beta >= 0
alpha + beta + gamma/2 <= 1 - 1e-6
```

The tighter warning boundary is:

```text
alpha + beta + gamma/2 > 0.999
```

which produces `VOLATILITY_NEAR_INTEGRATED_WARNING`.

Presample variance:

- use the unbiased sample variance of the eligible estimation window;
- it must be finite and strictly positive;
- it initializes the first recursion value;
- no parameter-dependent or library-default backcast is permitted in version 1.

Likelihood:

- Gaussian quasi-log-likelihood with fixed zero conditional mean;
- the innovation distribution used for likelihood does not replace the empirical FHS
  residual distribution;
- objective normalization and constant-term inclusion are versioned;
- calculate in binary64 with explicit non-finite failure.

## Decision 3: Deterministic calibration and fallback

### Calibration

Accepted D055:

> GJR-GARCH and GARCH calibration use deterministic constrained optimization with a
> versioned multi-start set. A fit succeeds only when solver convergence, parameter
> constraints, finite likelihood, positive recursion, and post-fit diagnostics all
> satisfy their declared policies.

Initial parameter starts:

| Start | `alpha` | `gamma` | `beta` |
|---:|---:|---:|---:|
| 1 | 0.05 | 0.00 | 0.90 |
| 2 | 0.05 | 0.10 | 0.85 |
| 3 | 0.10 | 0.10 | 0.80 |
| 4 | 0.03 | 0.06 | 0.92 |

For each start:

```text
omega =
    max(
        (1 - alpha - beta - gamma/2) × sample_variance,
        versioned_positive_parameter_floor
    )
```

The positive parameter floor exists only in parameter initialization. It is recorded and
does not repair a fitted conditional variance.

Required optimizer policy:

- one versioned deterministic optimizer implementation;
- maximum 2,000 iterations per start;
- relative objective-change tolerance `1e-9`;
- transformed or explicit constraints that cannot return an invalid accepted point;
- choose the lowest finite objective among successful starts;
- deterministic tie-breaking by start number;
- record every start and termination result.

An implementation-specific gradient tolerance is recorded and justified in its
dependency ADR because optimizers expose materially different gradient measures.

### Required post-fit checks

- parameter constraints and stationarity margin;
- every fitted conditional variance finite and positive;
- finite one-step forecast;
- standardized-residual mean, variance, skewness, excess kurtosis, and extrema;
- autocorrelation diagnostics for standardized residuals at lags 10 and 20;
- autocorrelation diagnostics for squared standardized residuals at lags 10 and 20;
- Ljung–Box and ARCH-effect diagnostic values and p-values;
- parameter-boundary distance;
- fit objective per observation;
- deterministic recursion fixture reconciliation.

Diagnostic severity:

- convergence, constraints, positive recursion, and finite forecast are hard gates;
- standardized-residual absolute mean above `0.05` before FHS recentering is a warning;
- standardized-residual sample variance outside `[0.8, 1.2]` before FHS rescaling is a
  warning;
- residual or squared-residual diagnostic p-value below `0.01` is a warning, not
  automatic model rejection;
- a parameter within `1e-6` of a non-negativity boundary is a warning;
- remaining diagnostic warnings affect promotion evidence and must be visible.

### Fallback

Fallback sequence:

1. fit primary GJR-GARCH using all deterministic starts;
2. if it fails and the configuration explicitly enables approved fallback D055, fit
   symmetric GARCH(1,1) with `gamma = 0`;
3. if symmetric GARCH succeeds, record
   `SYMMETRIC_GARCH_CALIBRATION_FALLBACK`;
4. if it fails, the security volatility fit fails and the FHS model fails;
5. never use EWMA, constant variance, stale parameters, a previous date's fit, or a
   different security's parameters.

Fallback consequences:

- an FHS result containing any symmetric fallback is
  `COMPLETED_WITH_WARNINGS`;
- the fallback security IDs and original diagnostics appear in results and reports;
- a fallback result remains available for research comparison;
- it is ineligible for primary-model promotion unless later evidence and an owner
  decision explicitly approve that fallback status;
- fallback policy is a calculation input.

## Decision 4: Filtered Historical Simulation

### Construction

For each security `i` and eligible date `t`:

```text
raw_standardized_residual[t,i] =
    return[t,i] / sqrt(conditional_variance[t,i])
```

Version 1 FHS normalizes each residual column:

```text
z[t,i] =
    (
        raw_standardized_residual[t,i]
        - column_sample_mean[i]
    )
    / column_sample_standard_deviation[i]
```

where sample standard deviation uses denominator `n-1`.

### Recommendation

Accepted D056 accepts D017:

> FHS constructs one aligned matrix of centered, unit-sample-variance standardized
> residuals and resamples complete same-date rows with equal probability. It never
> independently resamples asset residuals. Each sampled row is scaled by the current
> one-step conditional-volatility forecast to create a joint one-day return scenario.

Eligibility:

- begin with the common as-of aligned return window;
- fit one volatility model per ordered security;
- keep only dates for which every required conditional variance and residual is valid;
- fail if the resulting aligned residual matrix has fewer than the accepted minimum;
- do not fill residuals or substitute another date;
- record pre- and post-filter observation counts and reason codes.

Column normalization:

- raw column mean and sample standard deviation are diagnostics;
- zero or non-finite standard deviation is an error;
- centering and scaling parameters are stored in the fitted model;
- post-normalization mean and sample variance must reconcile to zero and one within
  `1e-12`;
- normalization is not a data repair; it is the versioned innovation convention.

Scenario algorithm:

1. derive the FHS scenario child stream from the recorded root seed;
2. sample an integer residual-row index uniformly with replacement;
3. take the entire ordered residual vector from that row;
4. calculate each scenario return:

   `r*[i] = sqrt(h_forecast[i]) × z[sampled_row,i]`;

5. preserve the sampled source date and row index in scenario lineage;
6. pass the joint return vector to shared valuation;
7. assign equal explicit scenario weights;
8. calculate risk and ES contributions through shared services.

One-day restriction:

- version 1 makes only a one-step variance forecast;
- it does not recursively simulate volatility after a sampled shock;
- it does not combine independently sampled residual dates;
- it does not add a drift or fitted conditional mean.

Diagnostics:

- primary/fallback specification for every security;
- parameters, convergence, forecast variance, and forecast volatility;
- aligned residual-row count;
- raw and normalized residual health by security;
- cross-sectional residual correlation;
- unique source-row count and resampling-frequency dispersion;
- maximum row reuse;
- current volatility versus historical distribution;
- sampled source dates for worst portfolio scenarios;
- random-stream and scenario-count lineage;
- all fallback and residual warnings.

Limitations disclosed:

- FHS cannot invent standardized shock shapes absent from history;
- repeated row sampling creates Monte Carlo uncertainty;
- per-security volatility fitting can fail or create mixed primary/fallback states;
- dependence is empirical and constant in standardized-residual space.

## Decision 5: Parametric multivariate Student-t

### Options

#### Option A — Independent univariate t shocks

Captures marginal tails but destroys joint tail dependence unless paired with a separate
copula.

#### Option B — Multivariate t with common degrees of freedom and common scale shock

Creates an elliptical joint heavy-tailed distribution with explicit covariance and
simultaneous tail co-movement.

#### Option C — t-copula with independently fitted marginals

Flexible but materially increases estimation, parameter, and explainability risk.

### Recommendation

Accept **Option B**.

Historical accepted D057 accepted D018:

> Release 1 parametric Student-t is a zero-location multivariate t distribution with one
> common fitted degrees-of-freedom parameter and the accepted Ledoit–Wolf covariance.
> Simulation uses one common chi-square scale variable per joint scenario. No Gaussian
> or fixed-degrees-of-freedom fallback is permitted.

D117 preserves the distribution and calibration clauses but supersedes the simulation
clause. Current Release 1 evaluates its linear portfolio projection analytically and
does not draw joint scenarios. The first implementation is model semantic version
`2.0.0`, evaluation algorithm `ANALYTICAL_DELTA_T_V1`, and output discriminant
`ANALYTICAL_RISK`.

### Current semantic-major-v2 parameterization

Let:

- `C` be the accepted Ledoit–Wolf covariance of centered aligned returns;
- `nu > 2` be common degrees of freedom;
- `x` be the valuation-owned ordered signed dollar-exposure vector;
- `v = xᵀ C x` and `sigma = sqrt(v)`;
- `s = sigma × sqrt((nu - 2) / nu)` be the portfolio Student-t scale.

The covariance-matched distribution can be represented for proof purposes as
`r = sqrt((nu - 2) / u) × Lz`, with `LLᵀ = C`, `z ~ N(0,I)`, and one common
`u ~ chi_square(nu)`. The analytical evaluation does not generate `z` or `u`. Under
linear portfolio loss:

```text
L_portfolio = -xᵀr
q = inverse_standard_t_cdf(confidence, nu)
raw_VaR = s × q
raw_ES = s × ((nu + q²) / (nu - 1))
             × standard_t_density(q, nu) / (1 - confidence)
public_VaR = max(0, raw_VaR)
public_ES = max(0, raw_ES)
```

This scaling makes the theoretical covariance of returns equal to `C` for `nu > 2`.
Confusing covariance `C` with the Student-t scale matrix, or omitting
`sqrt((nu - 2) / nu)`, is an error.

### Fitting degrees of freedom

The covariance-matched conditional likelihood retained for semantic major 2:

1. use the common 1,250-day eligible aligned window and zero location;
2. estimate `C` through the accepted Ledoit–Wolf service;
3. parameterize the multivariate t scale matrix as
   `S(nu) = ((nu - 2) / nu) × C`;
4. maximize the multivariate t log-likelihood over `nu` conditional on `C`;
5. use deterministic bounded scalar optimization on `2.05 <= nu <= 200`;
6. record objective profile, iterations, termination, and boundary distance;
7. calculate a versioned profile-likelihood or curvature diagnostic for parameter
   uncertainty.

Calibration health:

- non-finite likelihood or unsuccessful optimization: model failure;
- optimum at or within `0.01` of the lower bound: model failure;
- `2.05 < nu <= 2.5`: severe tail/variance-boundary warning;
- `nu >= 100`: normal-limit warning;
- optimum at or within `1` of the upper bound: upper-bound warning;
- poorly identified/flat profile: warning;
- invalid covariance or Cholesky: model failure;
- no substitution with normal Monte Carlo, a fixed `nu`, or a prior fit.

Analytical evaluation and contributions:

- evaluation requires `AnalyticalExposureInput` from valuation and never derives
  marks, quantities, cash, or current portfolio value;
- RNG, seed, scenario count, batching, replication, and Monte Carlo-precision inputs
  are rejected;
- scenario rows, scenario P&L, weights, worst/tail scenarios, and empirical tail
  contributions are `NOT_APPLICABLE` and are never represented as empty arrays;
- for `v > 0`, position risk share is `a_i = x_i(Cx)_i / v`;
- signed `VaR_contribution_i = a_i × raw_VaR` and
  `ES_contribution_i = a_i × raw_ES` reconcile to raw portfolio risk;
- cash contributes zero; a zero-variance portfolio returns zero raw/public risk and
  zero contributions with a zero-risk diagnostic; and
- public flooring never floors contributions individually or changes raw
  reconciliation; and
- contribution discriminator `ANALYTICAL_EULER` and algorithm
  `ANALYTICAL_EULER_STUDENT_T_CONTRIBUTION_V1` identify the v2 rows.

Required diagnostics:

- fitted `nu`, bounds, objective, and uncertainty diagnostic;
- covariance and scale matrix health;
- portfolio variance, standard deviation, covariance-matched Student-t scale, quantile,
  density, formula/library versions, and raw/public results;
- analytical contribution shares and reconciliation residuals;
- explicit `NOT_APPLICABLE` states for scenario, tail, and Monte Carlo precision
  capabilities;
- warnings and failure state.

Synthetic and analytical tests:

- independently calculated univariate Student-t VaR/ES for several `nu` values;
- covariance-versus-scale and linear-projection identities;
- fitted-`nu` recovery with declared finite-sample tolerance;
- behavior near `nu = 2`;
- normal-limit comparison at high `nu`;
- signed Euler contribution reconciliation, hedges, cash, and zero variance;
- rejection of every RNG/scenario-count/replication/precision input and absence of
  scenario/tail outputs; and
- v1/v2 identity separation with no pooling or reinterpretation.

Limitations disclosed:

- one common `nu` imposes the same tail-thickness parameter across linear combinations;
- elliptical symmetry does not model skew;
- dependence does not vary through time;
- `nu` can be weakly identified in finite samples;
- covariance shrinkage and t-tail estimation interact;
- linearized loss is unbounded and can exceed a long-only portfolio's notional in the
  far tail; analytical delta-t does not silently cap it or perform exact `exp(r)-1`
  revaluation.

## Common advanced-model failure policy

- invalid or insufficient input data fail before calibration;
- every calibration is keyed to as-of timestamp, return snapshot, configuration, and
  model version;
- cached fit reuse requires exact key equality;
- failed fits remain immutable diagnostic records;
- a model never substitutes stale parameters;
- FHS has only the approved symmetric GARCH fallback;
- Student-t has no Release 1 calibration fallback;
- model failure propagates through the DR-03 whole-run policy;
- fallback and warning status affect promotion eligibility.

## Accepted cross-document synchronization

The accepted D053–D057 contract is synchronized through:

- add D053–D057 to the decision log;
- add a conditional-volatility protocol to architecture;
- define GJR/GARCH fitted-state, recursion, diagnostic, and fallback schemas;
- define FHS fitted-state, residual-table, sampled-row lineage, and output schemas;
- define the Student-t covariance-versus-scale parameterization and analytical
  delta-t formulas in model documentation;
- update model failure, status, and promotion contracts;
- update configuration with versioned calibration, optimizer, fallback, residual, and
  Student-t settings;
- add model-specific synthetic and hand-recursion fixtures to testing strategy;
- update the risk register and offline design reference;
- resolve DF-201–DF-204.

All design-document synchronization items above are complete in the current worktree.
Calibration, model implementation, and statistical evidence remain gated work.

## Verification required by these decisions

When implementation is later authorized:

- GJR and GARCH recursions match hand-calculated fixtures;
- every parameter and stationarity constraint receives boundary tests;
- multi-start calibration is deterministic;
- failed calibration never emits analytical risk or stale state;
- fallback occurs only after complete primary failure and is fully disclosed;
- FHS samples complete residual rows and preserves ordered dependence;
- residual centering/scaling and one-step reconstruction match hand calculations;
- Student-t covariance scaling and every linear projection recover target variance;
- Student-t calibration and bounds pass known-parameter synthetic evidence;
- analytical VaR/ES and signed Euler contributions match independent calculations;
- Student-t v2 rejects stochastic inputs and emits no scenario/tail artifacts;
- all fits and evaluations exclude future data and reproduce under fixed lineage.

## Research basis

- Tim Bollerslev, “Generalized Autoregressive Conditional Heteroskedasticity,”
  *Journal of Econometrics* 31, 1986:
  <https://public.econ.duke.edu/~boller/Published_Papers/joe_86.pdf>.
- Lawrence R. Glosten, Ravi Jagannathan, and David E. Runkle, “On the Relation
  Between the Expected Value and the Volatility of the Nominal Excess Return on
  Stocks,” *Journal of Finance* 48(5), 1993:
  <https://doi.org/10.1111/j.1540-6261.1993.tb05128.x>.
- Giovanni Barone-Adesi, Kostas Giannopoulos, and Les Vosper, “Filtered Historical
  Simulation: Backtest Analysis,” 2000:
  <https://filteredhistoricalsimulation.com/downloads/var28.pdf>.
- Pi-Erh Lin, “Some Characterizations of the Multivariate t Distribution,”
  *Journal of Multivariate Analysis* 2(3), 1972:
  <https://doi.org/10.1016/0047-259X(72)90021-8>.

## Consequences and reversal

The GJR specification captures equity asymmetry but is operationally more demanding than
symmetric GARCH. Its fallback is nested, explicit, and visible. FHS preserves empirical
joint shock vectors while adapting them to current volatility. The Student-t model adds
new heavy-tailed joint shocks without introducing marginal/coupla complexity.

Changing the recursion, likelihood, initialization, optimizer, fallback, residual
normalization, t parameterization, or bounds requires a new model version and regression
evidence. Prior fitted states and results remain immutable.

## Owner acceptance

The project owner accepted DR-05 as recommended on 2026-07-25, including decisions
D053–D057. This acceptance authorizes synchronization of the design documents; it does
not by itself authorize application implementation. The design gate was later closed
on 2026-08-08 for confirmed baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` by
`4c5e47693f6482d781bb1bbb23886044d5606b65`; independent dependency audit and the
qualification commit still precede implementation.
