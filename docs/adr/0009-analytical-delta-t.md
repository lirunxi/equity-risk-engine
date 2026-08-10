# ADR-0009: Replace Student-t Monte Carlo with analytical delta-t

- Status: Accepted
- Date: 2026-08-09
- Owners: Project owner and Codex
- Related decisions: D009, D018, D029–D030, D048–D052, D057, D074–D075,
  D098, D112, D117
- Activation: Design-only amendment governing the future Milestone 4 implementation;
  no executable market-model code or public schema exists yet

## Context

Release 1 originally paired a zero-location covariance-matched multivariate Student-t
fit with `STUDENT_T_MONTE_CARLO`. That evaluation generated joint log-return scenarios,
applied exact scenario valuation, estimated VaR and ES from a finite simulated tail,
and reported scenario-tail ES contributions plus replicated Monte Carlo precision.

For a one-session portfolio of cash equities, the accepted delta risk approximation is
linear in current signed dollar exposure. A linear projection of a multivariate
Student-t vector with one common degrees-of-freedom parameter is itself univariate
Student-t. Its VaR, ES, and additive Euler contributions therefore have closed-form
solutions. Simulation adds numerical noise, scenario-count and replication controls,
storage, and operational evidence without being necessary for those risk measures.

The owner explicitly directed replacement of the Student-t Monte Carlo evaluation with
the analytical method. This is an owner disposition under D112 because it changes a
financial/P&L convention, public evaluation capability, contribution method,
stochastic-evidence boundary, and promotion-candidate identity.

## Decision drivers

- deterministic and explainable one-session cash-equity risk;
- removal of avoidable Monte Carlo numerical error and scenario-budget sensitivity;
- consistency with the analytical delta-normal exposure boundary;
- exact additive VaR and ES contribution reconciliation;
- retention of the accepted multivariate heavy-tail/dependence hypothesis and fitted
  degrees of freedom;
- explicit disclosure of the difference between delta-linear loss and exact
  log-return scenario valuation;
- immutable identity and readable historical artifacts.

## Options considered

### Retain Student-t Monte Carlo

This preserves exact `exp(r) - 1` scenario valuation and synthetic joint tail rows, but
retains simulation noise, replication gates, random-stream lineage, and scenario
storage for a linear cash-equity portfolio.

### Replace it with analytical delta-t

This retains the multivariate Student-t fit and collapses it through current signed
dollar exposures to a univariate Student-t loss distribution. It provides deterministic
VaR, ES, and Euler contributions without scenario generation. It intentionally uses a
first-order log-return P&L approximation and cannot produce synthetic tail scenarios.

### Publish analytical delta-t and retain Student-t Monte Carlo as a second capability

This supports nonlinear comparison but preserves two Student-t forecast paths and the
stochastic machinery the replacement is intended to remove. The owner requested a
replacement, not an additional validation or diagnostic capability.

## Decision

### Identity and capability

The four Release 1 families remain unchanged. `STUDENT_T` and registered slug
`student-t` remain the Student-t family. New Release 1 calculations use only:

| Field | Accepted value |
|---|---|
| Model family | `STUDENT_T` |
| Registered slug | `student-t` |
| Model semantic version | `2.0.0` for the first implementation |
| Evaluation method | `ANALYTICAL_DELTA_T` |
| Evaluation algorithm ID | `ANALYTICAL_DELTA_T_V1` |
| Output discriminant | `ANALYTICAL_RISK` |
| Random stream | prohibited |
| Requested scenario count/profile/batch size | prohibited |
| Forecast/promotion candidate | yes, as the Student-t family |

`STUDENT_T_MONTE_CARLO` is not a valid method for a new Release 1 request. Any future
reader for a historical semantic-major-v1 artifact retains its original method,
scenario, seed, and precision meaning. It never relabels, pools, or compares that
artifact as semantic-major-v2 analytical delta-t evidence.

The first executable public/configuration schema must include the new method and
analytical contribution discriminants. Any schema that already encoded Monte-Carlo-
only Student-t fields as required would require a compatible next-major migration;
historical values are not rewritten in place.

### Fitted multivariate Student-t state

The analytical replacement preserves the accepted zero-location multivariate
Student-t fit:

- `C` is the accepted Ledoit-Wolf covariance matrix of centered, aligned daily log
  returns;
- `nu` is one common fitted degrees-of-freedom value with `nu > 2`;
- the covariance-matched multivariate-t scale matrix is
  `S(nu) = ((nu - 2) / nu) * C`;
- conditional likelihood, deterministic bounded optimization on
  `2.05 <= nu <= 200`, boundary warnings/failures, covariance health, and parameter-
  uncertainty diagnostics remain accepted; and
- Gaussian, fixed-`nu`, prior-fit, or stale-fit substitution remains prohibited.

The common-scale normal/chi-square construction remains a mathematical characterization
and historical simulation definition only. Analytical evaluation consumes no random
draws or draw lineage.

### Delta-linear P&L and loss

Let:

- `x` be the ordered signed current USD dollar-exposure vector supplied by valuation;
- `r` be the zero-location multivariate Student-t log-return vector;
- `C` be its accepted covariance matrix; and
- `nu` be the fitted common degrees of freedom.

The Student-t family now uses:

```text
delta P&L = x' r
loss L    = -x' r
```

This first-order mapping intentionally replaces exact Student-t scenario P&L
`sum_i x_i * (exp(r_i) - 1)`. Shared exact scenario valuation remains unchanged for
scenario-capable models. Frozen-position raw-close/corporate-action HPL remains the
primary one-session backtesting realization and is not linearized or relabeled.

Delta-linear Student-t loss is symmetric and unbounded. For a long-only portfolio it
can exceed current portfolio value in a sufficiently extreme modeled tail, unlike an
exact positive-price scenario loss. The engine must disclose this limitation and must
not cap, clip, or substitute the analytical result silently.

### Analytical VaR and Expected Shortfall

Define:

```text
v       = x' C x
sigma_p = sqrt(v)
s_p     = sigma_p * sqrt((nu - 2) / nu)
q_c     = inverse_standard_student_t_cdf(c, nu)
f_c     = standard_student_t_density(q_c, nu)
```

For the accepted one-session levels:

```text
raw VaR(c) = s_p * q_c
raw ES(c)  = s_p * ((nu + q_c^2) / (nu - 1)) * f_c / (1 - c)
```

Formula IDs are:

- `COVARIANCE_MATCHED_STUDENT_T_VAR_V1`;
- `COVARIANCE_MATCHED_STUDENT_T_ES_V1`.

Public values remain `max(0, raw value)` positive USD loss amounts. Raw values are
retained. A matrix-health-classified zero variance produces zero raw/public VaR and ES
plus a zero-risk diagnostic. A materially negative variance, non-finite intermediate,
invalid quantile/density, or formula failure is a typed model failure and is never
silently floored.

The Student-t `scale` parameter is not the covariance standard deviation. The factor
`sqrt((nu - 2) / nu)` is mandatory and independently verified.

### Analytical Euler contributions

For `v > 0`, define position `i`'s homogeneous risk share:

```text
a_i = x_i * (C x)_i / v
```

Required contributions are:

```text
VaR contribution_i = a_i * raw VaR
ES contribution_i  = a_i * raw ES
```

The contribution discriminator is `ANALYTICAL_EULER`; the algorithm ID is
`ANALYTICAL_EULER_STUDENT_T_CONTRIBUTION_V1`.

Contributions are signed loss contributions; negative values identify hedges. Position
rows reconcile to raw portfolio VaR and ES, cash contributes zero, approved groups are
exact position sums, and `UNKNOWN` remains visible. Contributions are never
individually floored. For a zero-variance portfolio every contribution is zero.

Student-t scenario-tail ES contribution and scenario VaR contribution are no longer
capabilities. They are not empty result sets and cannot substitute for the analytical
Euler rows.

### Availability and persistence

For analytical delta-t:

- one-session VaR at 95%, 97.5%, and 99% is `AVAILABLE`;
- one-session ES at 97.5% and 99% is `AVAILABLE`;
- analytical Euler VaR and ES contributions are `AVAILABLE` when required/requested;
- scenario returns, IDs, counts, weights, values, P&L, and losses are
  `NOT_APPLICABLE` with `ANALYTICAL_METHOD_HAS_NO_SCENARIOS`;
- empirical tail membership, boundary mass, effective empirical tail count, worst/tail
  scenarios, and scenario-tail contributions are `NOT_APPLICABLE` with
  `ANALYTICAL_METHOD_HAS_NO_EMPIRICAL_TAIL`;
- random-stream, root-seed, draw, and batch lineage is `NOT_APPLICABLE` with
  `ANALYTICAL_METHOD_HAS_NO_RANDOM_STREAM`;
- replications, Monte Carlo standard errors/intervals/tolerances/statuses are
  `NOT_APPLICABLE` with `ANALYTICAL_METHOD_HAS_NO_MONTE_CARLO_PRECISION`; and
- a retained legacy schema field specifically asking for scenario contributions is
  `NOT_APPLICABLE` with `ANALYTICAL_METHOD_HAS_NO_SCENARIO_CONTRIBUTIONS`.

A calculation-wide request for one of those optional outputs therefore receives the
typed `NOT_APPLICABLE` envelope; it does not fail merely because another enabled
method can supply the capability. By contrast, binding a random stream, scenario
count/profile, batch size, replication allocation, or precision-policy configuration
to the Student-t child evaluation is an invalid method input and fails that evaluation.

Persistence writes the analytical risk summary, fitted-state/scale/formula diagnostics,
and analytical contribution rows. It writes no Student-t scenario, scenario-P&L,
tail-scenario, or Monte Carlo precision rows. A storage profile cannot change these
capabilities or the risk value.

### Diagnostics, failures, backtesting, and promotion

Required diagnostics retain fitted `nu`, likelihood/bounds/objective/profile
uncertainty, covariance and scale-matrix health, ordered factors, estimator versions,
formula/library versions, `v`, `sigma_p`, `s_p`, per-level quantile/density/multipliers,
contribution reconciliation, warnings, and complete fit/exposure lineage. Simulated
moment recovery, common-scale draws, sample tails, seed/count/batch, and Monte Carlo
precision are not production diagnostics.

Analytical exposure is mandatory and must match fitted factor order and identity.
Method-specific random-stream, scenario-count/profile, batch-size, replication, or
stochastic-precision configuration is rejected. Existing fit/calibration/no-fallback
failures remain. Non-finite exposure,
formula, risk, or contribution values and failed contribution reconciliation fail the
evaluation with typed findings and no success payload.

The Student-t family remains independently backtested and eligible for the owner-only
promotion process. Its forecast identity includes `ANALYTICAL_DELTA_T`, semantic major
2, the fitted state, exposure input, formulas, and configuration. Required evidence is
deterministic formula, calibration, matrix, contribution, lineage, and backtest
evidence—not Student-t scenario-count or Monte Carlo precision evidence. Historical
semantic-major-v1 and new semantic-major-v2 forecasts are not pooled or silently
reclassified.

Normal Monte Carlo remains the scenario-capable validation method inside the
delta-normal family and retains its accepted stochastic stream, 20-replication
precision, and convergence requirements. D117 removes no unrelated bootstrap,
permutation, or inferential Monte Carlo controls.

## Consequences

### Positive

- Student-t VaR, ES, and contributions are deterministic for fixed fit/exposure inputs.
- Monte Carlo scenario-count, tail-resolution, replication, and batching error no
  longer affects the Student-t forecast.
- VaR and ES contributions are exact Euler reconciliations under the accepted
  delta-linear model.
- The family retains the fitted heavy-tail parameter and multivariate covariance
  dependence while using much less computation and storage.
- The analytical delta-normal and analytical delta-t families have parallel exposure
  boundaries and comparable deterministic outputs.

### Negative or limiting

- The Student-t family no longer produces synthetic joint shocks, worst scenarios,
  empirical tail membership, or scenario-level explanations.
- `x' r` is a first-order approximation to `sum_i x_i * (exp(r_i) - 1)` and the
  difference can be material in heavy tails.
- Long-only analytical loss is not bounded by portfolio value; no silent cap is
  permitted.
- One common `nu` retains elliptical symmetry, common tail thickness across linear
  combinations, time-invariant dependence, and finite-sample identification risk.
- Removing numerical simulation error does not remove covariance, parameter, model,
  or backtest uncertainty.

## Verification

- independent one- and multi-asset hand/reference VaR and ES calculations at every
  supported level and several `nu` values;
- explicit covariance-versus-Student-t-scale tests for `sqrt((nu - 2) / nu)`;
- deterministic fitted-`nu` recovery, bound, warning, likelihood, and no-fallback
  evidence;
- multivariate linear-projection tests showing variance `x' C x` and common `nu`;
- deterministic high-`nu` convergence to analytical delta-normal formulas;
- Euler finite-difference, signed-hedge, zero-cash, zero-variance, group/`UNKNOWN`, and
  exact contribution-sum tests;
- sign, public-floor, non-finite, order/hash mismatch, and prohibited stochastic-input
  tests;
- capability/persistence tests proving exact `NOT_APPLICABLE` reasons and absence of
  Student-t scenario/tail/precision rows;
- repeated-run and worker-count invariance without a Student-t seed;
- unchanged exact frozen-position HPL and continuous-forecast backtest evidence; and
- compatibility evidence that historical semantic-major-v1 artifacts remain readable
  but cannot be requested, relabeled, or pooled as analytical delta-t.

No production Student-t Monte Carlo convergence test is required after replacement.
An independent numerical reference may be used in tests, but it is not a retained
market-model capability or release precision gate.

## Reversal plan

Historical semantic-major-v1 Student-t Monte Carlo identities remain immutable and
readable. Reintroducing any Student-t scenario generator would require a new explicit
evaluation method, semantic/schema version, scenario/P&L convention, evidence and
promotion disposition, plus independent audit. It cannot be hidden beneath
`ANALYTICAL_DELTA_T` or reactivate `STUDENT_T_MONTE_CARLO` for new Release 1 requests.
