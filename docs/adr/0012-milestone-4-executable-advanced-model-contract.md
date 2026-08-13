# ADR-0012: Freeze the Milestone 4 executable advanced-model contract

- Status: **Accepted as amended by D121, D122, D124, D125, and D126**
- Proposed: 2026-08-10
- Accepted: 2026-08-10 by explicit project-owner approval under D112
- Owners: Project owner and Codex
- Decision: D120, amended by D121, D122, D124, D125, and D126
- Related decisions: D013–D018, D030, D045–D057, D074–D075, D095–D101,
  D109–D112, D117–D126
- Activation: active with the synchronized M4 foundation marked `READY` in the
  gate-closure commit

## Context

Milestone 3 is complete at checkpoint
`c2babf913db8cc3ec05ef9f3f5b5e0b5538a4b70`. Its exactly-once full suite passed,
the mandatory independent audit has no remaining findings, and D119 provides one
collision-free evaluation namespace per `(model_id, evaluation_method)`.

The accepted design already fixes the M4 financial methods: zero-mean per-factor
GJR-GARCH(1,1) with symmetric GARCH(1,1) as the sole explicit fallback;
centered/unit-sample-variance residuals; deterministic one-session FHS row
enumeration; exact recursive ten-session FHS and direct-HS enumeration of 1,241
overlapping non-circular blocks from the latest 1,250 consecutive sessions; and
covariance-matched analytical delta-t VaR, ES, and signed Euler contributions.

The D112 foundation review found no conflict in those methods, but it found executable
choices that the accepted text intentionally left open:

- exact GJR/GARCH likelihood normalization, positive initialization floor, numerical
  coordinates, optimizer, derivative step, termination, and diagnostic formulas;
- exact Student-t likelihood implementation, bounded optimizer, profile-likelihood
  uncertainty and flat-profile meaning, and finite-sample recovery threshold;
- exact M4 model/configuration/fitted-state and deterministic-scenario identities;
- the first multi-horizon public artifact generation, physical inventory, keys,
  applicability, and legacy behavior;
- exact historical-source cluster and concentration arithmetic; and
- exact unsupported model/horizon and ten-session failure tokens.

These affect model identity, numerical behavior, public schemas/storage, availability,
and release evidence. D112 reserves them to the owner; D110 cannot accept them.

## Decision Drivers

- no financial meaning may depend on a SciPy default or optimizer message;
- deterministic replay must include fit, scenario, source, and schema identity;
- small-scale volatility parameters must be optimized without an asset-price-scale
  bias;
- Student-t uncertainty must be interpretable without adding a dependency or a
  production RNG path;
- multi-horizon rows must never collide or be inferred from a physical path;
- exact enumeration must not be described as independent tail evidence; and
- M3 v1 artifacts must remain immutable and readable without manufactured M4 data.

## Options Considered

### Leave executable details to library defaults

Rejected. Defaults are not a stable model identity, do not define relative
termination or a public schema, and can change across a qualified dependency update.

### Let each bounded item choose its own details

Rejected. That would distribute protected financial, identity, storage, and release
decisions across implementation commits and could make the two horizons inconsistent.

### Freeze one M4 executable contract using the qualified runtime

Recommended. It uses NumPy 2.4.6, SciPy 1.17.1, and the existing PyArrow/persistence
boundary; adds no dependency; and makes every remaining protected choice reviewable
before code starts.

## Decision D120

Accept the contract below. A later change to a mathematical, optimization, identity,
schema, tail-source, applicability, or threshold meaning requires a new algorithm,
schema, or semantic version and change-control evidence. Historical artifacts keep
their recorded meaning.

### 1. Exact current registry and configuration identities

M3 descriptors retain the D118 model-identity preimage and schema version `1.0`.
New M4 descriptors use model-identity schema version `2.0`: the only structural change
is that each ordered capability identity row contains exact `horizon` in addition to
`evaluation_algorithm_id`, `evaluation_method`, and `output_discriminant`. Every other
D118 model-ID preimage field and its order remain unchanged. The D118 fitted-model
top-level preimage and its schema version `1.0` also remain unchanged; M4 adds the
closed model-specific `fitted_state` variants below. Delta-normal semantic version
`1.0.0` and all M3 algorithms remain unchanged.

| Family | Semantic version | Fit algorithm | Evaluation method | Evaluation algorithm | Horizon |
|---|---:|---|---|---|---|
| `HISTORICAL_SIMULATION` | `2.0.0` | `HISTORICAL_MULTI_HORIZON_WINDOW_FIT_V2` | `EMPIRICAL_HISTORICAL` | `EMPIRICAL_HISTORICAL_ENUMERATION_V1` | `ONE_US_SESSION` |
| `HISTORICAL_SIMULATION` | `2.0.0` | `HISTORICAL_MULTI_HORIZON_WINDOW_FIT_V2` | `DIRECT_HISTORICAL_10D_CONTROL` | `DIRECT_HISTORICAL_10D_ENUMERATION_V1` | `TEN_US_SESSIONS` |
| `FILTERED_HISTORICAL_SIMULATION` | `2.0.0` | `FILTERED_HISTORICAL_GJR_GARCH_FIT_V2` | `DETERMINISTIC_FILTERED_HISTORICAL_1D` | `DETERMINISTIC_FILTERED_HISTORICAL_ENUMERATION_1D_V1` | `ONE_US_SESSION` |
| `FILTERED_HISTORICAL_SIMULATION` | `2.0.0` | `FILTERED_HISTORICAL_GJR_GARCH_FIT_V2` | `DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D` | `DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_ENUMERATION_10D_V1` | `TEN_US_SESSIONS` |
| `STUDENT_T` | `2.0.0` | `COVARIANCE_MATCHED_STUDENT_T_FIT_V1` | `ANALYTICAL_DELTA_T` | `ANALYTICAL_DELTA_T_V1` | `ONE_US_SESSION` |

Historical Simulation moves to semantic major 2 because one configured descriptor now
has a public multi-horizon capability and a v2 fitted-state contract. Its unchanged
one-session point estimator retains `EMPIRICAL_HISTORICAL_ENUMERATION_V1`. Historical
Simulation v1 remains readable and is never silently relabeled as v2. FHS and
Student-t semantic-major-1 history retain only their original historical meanings.

The executable confidence grid is closed. Every capable one-session Release 1
evaluation produces VaR at exact binary64 confidences `0.95`, `0.975`, and `0.99` and
ES at `0.975` and `0.99`. Only deterministic FHS 10D and direct-HS 10D support the
ten-session grid: public VaR `0.99`, public ES `0.975`, and stored VaR `0.975` for the
matching joint VaR/ES score. No other ten-session family, measure, or confidence is a
valid child-evaluation request or a manufactured presentation result.

The three M4 normalized configuration payloads contain exactly:

```json
{
  "configuration_schema_version": "2.0",
  "historical_return_policy_id": "UNCHANGED_ALIGNED_LOG_RETURN_ROWS_V1",
  "one_session_weight_policy_id": "EQUAL_OBSERVED_DATE_WEIGHT_V1",
  "tail_source_policy_id": "CONTIGUOUS_SOURCE_INTERVAL_TAIL_CONCENTRATION_V1",
  "ten_session_block_policy_id": "LATEST_1250_CONSECUTIVE_10_SESSION_BLOCKS_V1",
  "ten_session_weight_policy_id": "EQUAL_ENUMERATED_SCENARIO_WEIGHT_V1"
}
```

for Historical Simulation;

```json
{
  "conditional_volatility_policy_id": "ZERO_MEAN_GJR_GARCH_GAUSSIAN_QMLE_V1",
  "configuration_schema_version": "2.0",
  "diagnostics_policy_id": "VOLATILITY_RESIDUAL_DIAGNOSTICS_V1",
  "fallback_policy_id": "SYMMETRIC_GARCH_ONLY_AFTER_GJR_FAILURE_V1",
  "initialization_policy_id": "GARCH_INITIAL_OMEGA_FLOOR_V1",
  "likelihood_algorithm_id": "GAUSSIAN_QMLE_ZERO_MEAN_AVERAGE_NLL_V1",
  "optimizer_policy_id": "SCIPY_SLSQP_CONSTRAINED_MULTISTART_V1",
  "parameter_constraint_policy_id": "GJR_GARCH_NONNEGATIVE_STATIONARITY_CONSTRAINTS_V1",
  "presample_variance_policy_id": "UNBIASED_SAMPLE_VARIANCE_PRESAMPLE_V1",
  "residual_normalization_policy_id": "CENTERED_UNIT_SAMPLE_VARIANCE_RESIDUALS_V1",
  "symmetric_fallback_enabled": true,
  "tail_source_policy_id": "CONTIGUOUS_SOURCE_INTERVAL_TAIL_CONCENTRATION_V1",
  "ten_session_block_policy_id": "LATEST_1250_CONSECUTIVE_10_SESSION_BLOCKS_V1",
  "ten_session_recursion_policy_id": "GJR_GARCH_RECURSIVE_VARIANCE_10D_V1",
  "weight_policy_id": "EQUAL_ENUMERATED_SCENARIO_WEIGHT_V1"
}
```

for the standard retail FHS configuration; and

```json
{
  "configuration_schema_version": "2.0",
  "covariance_policy_id": "LEDOIT_WOLF_SCALED_IDENTITY_V1",
  "degrees_of_freedom_lower_bound": 2.05,
  "degrees_of_freedom_upper_bound": 200.0,
  "likelihood_policy_id": "COVARIANCE_MATCHED_STUDENT_T_AVERAGE_NLL_V1",
  "matrix_health_policy_id": "COVARIANCE_HEALTH_V1",
  "optimizer_policy_id": "SCIPY_BOUNDED_SCALAR_NU_OPTIMIZER_V1",
  "uncertainty_policy_id": "STUDENT_T_PROFILE_LIKELIHOOD_LR95_V1"
}
```

for Student-t. `symmetric_fallback_enabled` is an explicit normalized model
configuration input and therefore changes `model_configuration_id` and `model_id`.
The standard retail configuration fixes it to `true`; there is no dashboard control.
An explicitly disabled research/test configuration may set it to `false` and cannot
inherit the standard model ID.

All three descriptors use `diagnostics_schema_version = "2.0"`. They add no user
option, provider behavior, instrument, currency, drift, or promotion rule.

### 2. Exact zero-mean GJR/GARCH Gaussian-QMLE

For one ordered factor with finite returns `r[1..n]`, let `s2` be their unbiased sample
variance with denominator `n-1`. Require finite `s2 > 0` and set `h[1] = s2`. For
GJR-GARCH:

```text
h[t+1] = omega
         + alpha * r[t]^2
         + gamma * I(r[t] < 0) * r[t]^2
         + beta * h[t]
```

For symmetric GARCH, `gamma` is exactly zero. The objective identifier is
`GAUSSIAN_QMLE_ZERO_MEAN_AVERAGE_NLL_V1` and its exact value is:

```text
Q(theta) = (1/n) * sum(t=1..n)
           0.5 * (log(2*pi) + log(h[t]) + r[t]^2 / h[t])
```

The first observation is included with `h[1] = s2`; the one-step forecast is
`h[n+1]` after the latest return. The constant is included, the objective is averaged
per observation, and no return demeaning/backcast/variance targeting enters the
recursion.

The four accepted starts retain the D055 coefficient table. For each start:

```text
GARCH_INITIAL_OMEGA_FLOOR_V1 = max(1e-12, 1e-8 * s2)
omega_start = max((1 - alpha - beta - gamma/2) * s2,
                  GARCH_INITIAL_OMEGA_FLOOR_V1)
```

The floor applies only to initialization and is retained in diagnostics. It never
floors an optimized parameter, fitted variance, forecast, or scenario state.
`GJR_GARCH_NONNEGATIVE_STATIONARITY_CONSTRAINTS_V1` names the exact non-negativity and
`1e-6` stationarity-margin constraints below; it adds no projection or repair.

Optimization policy `SCIPY_SLSQP_CONSTRAINED_MULTISTART_V1` uses qualified
`scipy.optimize.minimize` from SciPy 1.17.1 with:

- `method="SLSQP"` and dimensionless coordinate `kappa = omega / s2`;
- ordered coordinates `(kappa, alpha, gamma, beta)` for GJR and
  `(kappa, alpha, beta)` for symmetric GARCH;
- explicit non-negative bounds, with an accepted result requiring `kappa > 0`;
- the exact linear constraint
  `alpha + beta + gamma/2 <= 1 - 1e-6`, or `alpha + beta <= 1 - 1e-6` for GARCH;
- `jac="3-point"`, `finite_diff_rel_step=6.055454452393343e-06`,
  `maxiter=2000`, `ftol=1e-9`, `disp=false`, and one serial numerical worker;
- no random start, analytic-gradient substitution, Hessian approximation contract,
  callback mutation, warm state, prior fit, or library-default tolerance; and
- the qualified binary64 numerical execution profile in model/fit lineage.

`ftol=1e-9` is the recorded SLSQP Lagrangian-gradient/constraint/step/objective
tolerance. Independently, the initial objective, each callback objective, and the
returned-point objective are recorded. A successful start must have at least two
finite recorded values and satisfy:

```text
abs(Q_last - Q_previous)
    / max(1, abs(Q_last), abs(Q_previous)) <= 1e-9
```

A successful start additionally requires solver success; finite coordinates/objective;
the exact parameter constraints; every `h[t]` and `h[n+1]` finite and strictly
positive; and an independently recomputed objective equal to the retained value within
`256 * eps * max(1, abs(Q))`. An invalid numerical trial can make that start fail but
can never become an accepted point or a repaired variance. Select the exact lowest
binary64 objective among successful starts and break exact equality by the D055 start
number. Record all starts with closed termination codes, iterations, objective path,
constraint residuals, and selected status; exclude free-form SciPy messages from
identity.

The primary fit attempts all four GJR starts. Only if none succeeds and the explicit
configuration enables fallback does the same policy attempt four symmetric starts,
using the same `(alpha, beta)` entries with `gamma=0` and recomputing each omega start
with `gamma=0`. Any symmetric success records
`SYMMETRIC_GARCH_CALIBRATION_FALLBACK`, makes the result
`COMPLETED_WITH_WARNINGS`, and remains promotion-ineligible. Any factor with neither a
primary nor fallback success fails the whole FHS fit.

`VOLATILITY_RESIDUAL_DIAGNOSTICS_V1` fixes the diagnostic calculations:

- standardized residual moments use deterministic binary64 reductions; variance uses
  denominator `n-1`; skewness is the third centered moment divided by population
  standard deviation cubed; excess kurtosis is the fourth centered moment divided by
  population variance squared minus three;
- autocorrelation centers the tested series and uses the common full-sample sum of
  squares denominator;
- Ljung-Box uses
  `Q_m = n*(n+2)*sum(k=1..m, rho_k^2/(n-k))` for `m=10,20` on residuals and centered
  squared residuals, with `scipy.stats.chi2.sf(Q_m, m)`;
- ARCH-LM evaluates `m=10` and then `m=20`. For raw fitted standardized residuals
  `e[0..n-1]`, set `u[t]=e[t]^2`, `T=n-m`, `y[r]=u[m+r]`, `X[r,0]=1`, and
  `X[r,j]=u[m+r-j]` for `r=0..T-1`, `j=1..m`. Require `T > m+1` and call qualified
  SciPy 1.17.1 exactly as

  ```python
  scipy.linalg.lstsq(
      X,
      y,
      cond=eps64 * max(T, m + 1),
      lapack_driver="gelsd",
      overwrite_a=False,
      overwrite_b=False,
      check_finite=True,
  )
  ```

  Require returned rank exactly `m+1`; finite coefficients, singular values, fitted
  values, residuals, SSE, and TSS; and `TSS > 0`. With
  `R^2 = 1 - SSE/TSS`, require finite `R^2` in `[0,1]`; set
  `statistic=T*R^2`; require a finite non-negative statistic and finite
  `p=scipy.stats.chi2.sf(statistic,m)` in `[0,1]`. Never clip `R^2`, change the
  rank cutoff/driver, or substitute a statistic or p-value. Rank, degeneracy, solver,
  or finite/range failure produces `VOLATILITY_RESIDUAL_DIAGNOSTICS_FAILED`; lag 10
  failure precedes lag 20; and
- the accepted `0.05`, `[0.8,1.2]`, and p-value `<0.01` warning boundaries remain
  unchanged. Non-negativity-boundary distance uses
  `min(kappa, alpha, gamma, beta)` for GJR and `min(kappa, alpha, beta)` for GARCH;
  the fixed symmetric `gamma=0` is excluded. Distance `<=1e-6` warns.

The exact sorted, duplicate-free warning vocabulary and derivation is:

```text
VOLATILITY_RESIDUAL_MEAN_WARNING
    abs(residual_mean) > 0.05
VOLATILITY_RESIDUAL_SAMPLE_VARIANCE_WARNING
    residual_sample_variance < 0.8 or > 1.2
VOLATILITY_RESIDUAL_LJUNG_BOX_WARNING
    either residual Ljung-Box p-value < 0.01
VOLATILITY_SQUARED_RESIDUAL_LJUNG_BOX_WARNING
    either squared-residual Ljung-Box p-value < 0.01
VOLATILITY_ARCH_LM_WARNING
    either ARCH-LM p-value < 0.01
VOLATILITY_NONNEGATIVITY_BOUNDARY_WARNING
    nonnegativity_boundary_distance <= 1e-6
VOLATILITY_NEAR_INTEGRATED_WARNING
    persistence > 0.999
SYMMETRIC_GARCH_CALIBRATION_FALLBACK
    symmetric fallback selected
```

The exact hard-fit findings are:

```text
VOLATILITY_PRESAMPLE_VARIANCE_INVALID
VOLATILITY_CALIBRATION_FAILED
VOLATILITY_RESIDUAL_DIAGNOSTICS_FAILED
```

Existing `MODEL_*` input-contract failures remain unchanged. Diagnostic
`finding_codes` are exactly the derived diagnostic warning set. Factor finding codes
are their union with `SYMMETRIC_GARCH_CALIBRATION_FALLBACK` when applicable. The
presample, calibration, and diagnostics hard findings describe failed fit outcomes,
never a successful `VolatilityResidualDiagnostics` record. A residual-diagnostic
failure occurs only after selecting an accepted calibration, fails that factor, and
does not activate symmetric fallback; fallback remains restricted to all four primary
calibration starts failing. None of these warnings changes residuals, parameters, or
scenarios.

### 3. Exact residual state and deterministic enumeration identities

`CENTERED_UNIT_SAMPLE_VARIANCE_RESIDUALS_V1` retains the accepted equations and
denominator `n-1`. Column mean and sample standard deviation, the raw and normalized
matrix SHA-256 IDs, and the post-normalization mean/variance residuals are fitted state.
Every post-normalized column must reconcile to mean zero and sample variance one within
absolute `1e-12`; zero/non-finite scale fails.

Deterministic scenario IDs are exact lowercase ASCII:

```text
fhs-1d-YYYY-MM-DD
fhs-10d-YYYY-MM-DD--YYYY-MM-DD
direct-hs-10d-YYYY-MM-DD--YYYY-MM-DD
```

Dates are the source session or inclusive block endpoints. Enumeration order is source
session/start-session order, and enumeration indices are zero-based. The closed
`ID`/`UTF8`/`DATE`/`INT64`/`FLOAT64`/nullable/list notation is defined in section 5 and
applies to these records. A scenario-vector ID is `sha256-<digest>` over canonical JSON
with exactly:

```text
scenario_vector_identity_schema_version = "2.0"
child_calculation_id ID
model_id ID
fitted_model_id ID
evaluation_method UTF8
evaluation_algorithm_id UTF8
horizon = ONE_US_SESSION | TEN_US_SESSIONS
scenario_id UTF8
enumeration_index INT64
return_snapshot_id ID
ordered_risk_factor_ids [ID]
ordered_source_session_ids [DATE]
ordered_source_row_ids [ID]
ordered_joint_log_returns [FLOAT64]
ordered_fhs_variance_path [FhsVarianceStep]?
```

`ordered_fhs_variance_path` is `null` for plain/direct Historical Simulation. For FHS
it is an ordered array whose `FhsVarianceStep` records contain exactly:

```text
step_index
risk_factor_id
source_session
source_schedule_index
source_row_id
normalized_residual
conditional_variance_before
generated_step_log_return
conditional_variance_after
recursion_policy_id
```

Order is step-major and then `ordered_risk_factor_ids`. One-session FHS has one record
per factor: `step_index=1`, `conditional_variance_before=h[T+1]`, and exact
`conditional_variance_after=null` / `recursion_policy_id=null`; it does not perform or
fabricate a post-shock recursion. Ten-session FHS has exactly `10*p` records, all
variance and recursion fields non-null, with steps 1 through 10. The record's generated
step returns sum by factor to `ordered_joint_log_returns`. The ordered path and the
corresponding `scenario-factor-state` rows must reconcile exactly.

The scenario-set ID uses the same prefix and canonical JSON with exactly:

```text
scenario_set_identity_schema_version = "2.0"
child_calculation_id ID
model_id ID
fitted_model_id ID
evaluation_method UTF8
evaluation_algorithm_id UTF8
horizon = ONE_US_SESSION | TEN_US_SESSIONS
enumeration_policy_id UTF8
weight_policy_id UTF8
return_snapshot_id ID
ordered_risk_factor_ids [ID]
ordered_scenarios[] =
  {scenario_id UTF8, scenario_vector_id ID, enumeration_index INT64,
   weight FLOAT64, ordered_source_session_ids [DATE],
   ordered_source_row_ids [ID]}
```

FHS 10D additionally retains all ten normalized residual-row IDs and every per-factor
variance before and after each step. One-session FHS retains only the forecast variance
used to scale its row and never computes a next variance. Direct HS retains the ten
observed return-row IDs and no conditional-volatility value. The model-owned scenario
vector remains log returns only; valuation remains the sole owner of position and
portfolio P&L.

### 4. Exact covariance-matched Student-t fit

Let `p` be the factor count, `C` the healthy D118 Ledoit-Wolf covariance of centered
selected returns, `L` its lower Cholesky factor, and `r[t]` the selected raw return row
under the accepted zero-location model. Use triangular solves, never an explicit
inverse, to obtain `d[t] = ||L^-1 r[t]||^2` and
`logdet(C) = 2*sum(log(diag(L)))`.

`COVARIANCE_MATCHED_STUDENT_T_AVERAGE_NLL_V1` is:

```text
Q(nu) = -(1/n) * sum(t=1..n) [
    lgamma((nu+p)/2) - lgamma(nu/2)
    - 0.5 * (p*log((nu-2)*pi) + logdet(C))
    - 0.5 * (nu+p) * log1p(d[t]/(nu-2))
]
```

This includes the full constant, uses raw zero-location returns, and is exactly the
likelihood for `S(nu)=((nu-2)/nu)C`. Every intermediate must be finite.

`SCIPY_BOUNDED_SCALAR_NU_OPTIMIZER_V1` uses qualified
`scipy.optimize.minimize_scalar(method="bounded")` on the closed interval
`[2.05,200.0]` with `xatol=1e-10`, `maxiter=2000`, and no other option or warm state.
Evaluate both exact endpoints as well as the successful finite interior result; select
the exact lowest objective and break exact equality in the order interior, lower,
upper. Recompute the selected objective and require agreement within
`256 * eps * max(1, abs(Q))`. Record iterations, evaluations, bounds, selected source,
objective, and bound distances; exclude free-form SciPy messages from identity.

The accepted health boundaries remain exact:

- `nu_hat - 2.05 <= 0.01` fails;
- `2.05 < nu_hat <= 2.5` warns when the lower-bound failure does not apply;
- `nu_hat >= 100` warns; and
- `200 - nu_hat <= 1` warns.

`STUDENT_T_PROFILE_LIKELIHOOD_LR95_V1` uses the fixed one-degree-of-freedom 95%
likelihood-ratio constant `3.841458820694124`. Its accepted set is:

```text
n * (Q(nu) - Q(nu_hat)) <= 3.841458820694124 / 2
```

Define `g(nu) = n*(Q(nu)-Q(nu_hat))-3.841458820694124/2`. On the lower side, if
`g(2.05) <= 0`, use `2.05` and mark the side truncated; otherwise call
`scipy.optimize.brentq(recording_g, 2.05, nu_hat, xtol=1e-12,
rtol=8.881784197001252e-16, maxiter=200, full_output=True, disp=False)` and require the
returned `RootResults.converged` to be true. Apply the symmetric rule on
`[nu_hat,200.0]`, using `200.0` when `g(200.0) <= 0`. These complete bound-to-estimate
brackets are exact; no implementation-chosen scan or alternate component search is
permitted. Each side uses a fresh side-local evaluation recorder. It first evaluates
the outer bound exactly once as the truncation pre-check (`2.05` for `LOWER`, `200.0`
for `UPPER`) and records that call at index zero. If the side is not truncated, invoke
`brentq` with a recording wrapper around `g`; append every callback made by `brentq` in
actual call order, including repeated endpoint evaluations, without caching or
deduplication. Indices restart at zero on each side and are contiguous. Define:

```text
relative_profile_width = (upper_95 - lower_95) / nu_hat
```

Either truncated side or `relative_profile_width >= 1.0` records
`STUDENT_T_FLAT_PROFILE_WARNING`. The interval is a parameter-uncertainty diagnostic,
not a confidence interval for VaR/ES and not a fit fallback.

`STUDENT_T_NU_OBJECTIVE_PROFILE_V1` records 65 fixed nodes

```text
nu[j] = 2 + exp(log(0.05) + (j/64)*(log(198)-log(0.05))), j=0..64
```

Set node 0 to the exact literal `2.05` and node 64 to the exact literal `200.0`; use the
formula only for nodes 1 through 63. Add the selected estimate and both LR endpoints,
then sort by `nu` after exact binary64 duplicate removal. Profile evaluation never
changes the selected fit.

`STUDENT_T_SYNTHETIC_RECOVERY_FIXTURE_V1` is the fixed release test: 10,000 rows,
three factors, true `nu=8`, test-only
`Generator(PCG64DXSM(SeedSequence(120)))`, and covariance:

```text
1e-4 * [[ 1.00, 0.35, -0.10],
        [ 0.35, 0.80,  0.20],
        [-0.10, 0.20,  1.20]]
```

Draw `z = generator.standard_normal((10000,3), dtype=float64)` first and then
`u = generator.chisquare(8.0, size=10000)`. With the lower Cholesky factor `L` of the
literal covariance, construct scenario-major rows exactly as
`r = (z @ L.T) * sqrt(6.0/u)[:,None]`. Fit through the production Ledoit-Wolf and
Student-t wrappers; require `abs(nu_hat-8) <= 1.6`; and require true `nu=8` to lie
inside the retained 95% profile interval. The RNG exists only in the versioned
synthetic test and is not a Student-t production capability.

Analytical evaluation, covariance matching, VaR/ES formulas, signed Euler
contributions, warnings, no fallback, and all D117 not-applicable meanings remain
unchanged.

### 5. Exact fitted-state variants

The unchanged D118 fitted-model preimage hashes one of these closed canonical
`fitted_state` payloads. In the record catalog below, `UTF8` is a non-empty canonical
string, `ID` is the exact already-declared identifier pattern, `DATE` is an ISO date,
`INSTANT` is the existing canonical aware UTC instant, `UUID` is the existing UUIDv4
attempt-ID pattern,
`INT64` is an exact integer, `FLOAT64` is finite with negative zero canonicalized to
zero, `BOOLEAN` is literal true/false, `T?` is explicitly nullable, and `[T]` is an
ordered array. Every shown property is required, no unshown property is allowed, and
array order is semantic. Canonical JSON uses the existing project serializer.

#### 5.1 Closed component-content identities

Every component ID below is `sha256-<64-lowercase-hex>` over canonical JSON. The ID is
absent from its own preimage.

`conditional_variance_series_id` hashes exactly:

```text
conditional_variance_series_identity_schema_version = "1.0"
model_id ID
conditional_volatility_policy_id UTF8
presample_variance_policy_id UTF8
return_snapshot_id ID
risk_factor_id ID
selected_specification = GJR_GARCH_1_1 | SYMMETRIC_GARCH_1_1
omega FLOAT64
alpha FLOAT64
gamma FLOAT64
beta FLOAT64
presample_variance FLOAT64
ordered_points [
  {source_session DATE, source_schedule_index INT64,
   source_return_id ID, return_value FLOAT64, conditional_variance FLOAT64}
]
one_step_forecast_variance FLOAT64
```

`raw_residual_series_id` hashes exactly:

```text
raw_residual_series_identity_schema_version = "1.0"
model_id ID
conditional_variance_series_id ID
return_snapshot_id ID
risk_factor_id ID
ordered_points [
  {source_session DATE, source_schedule_index INT64,
   source_return_id ID, raw_standardized_residual FLOAT64}
]
```

`normalized_residual_series_id` hashes exactly:

```text
normalized_residual_series_identity_schema_version = "1.0"
model_id ID
residual_normalization_policy_id UTF8
raw_residual_series_id ID
return_snapshot_id ID
risk_factor_id ID
normalization_mean FLOAT64
normalization_sample_sd FLOAT64
ordered_points [
  {source_session DATE, source_schedule_index INT64,
   normalized_residual FLOAT64}
]
```

`raw_residual_matrix_id` hashes exactly:

```text
raw_residual_matrix_identity_schema_version = "1.0"
model_id ID
return_snapshot_id ID
ordered_risk_factor_ids [ID]
ordered_raw_residual_series_ids [ID]
ordered_rows [
  {source_session DATE, source_schedule_index INT64,
   ordered_raw_standardized_residuals [FLOAT64]}
]
```

Each `normalized_residual_row_id` hashes exactly:

```text
normalized_residual_row_identity_schema_version = "1.0"
model_id ID
return_snapshot_id ID
residual_normalization_policy_id UTF8
source_session DATE
source_schedule_index INT64
ordered_risk_factor_ids [ID]
ordered_normalized_residuals [FLOAT64]
```

`normalized_residual_matrix_id` hashes exactly:

```text
normalized_residual_matrix_identity_schema_version = "1.0"
model_id ID
return_snapshot_id ID
residual_normalization_policy_id UTF8
raw_residual_matrix_id ID
ordered_risk_factor_ids [ID]
ordered_normalized_residual_series_ids [ID]
ordered_rows [
  {source_session DATE, source_schedule_index INT64, source_row_id ID,
   ordered_normalized_residuals [FLOAT64]}
]
```

Each plain/direct Historical source-row ID hashes exactly:

```text
observed_return_row_identity_schema_version = "1.0"
return_snapshot_id ID
source_session DATE
source_schedule_index INT64
ordered_risk_factor_ids [ID]
ordered_source_return_ids [ID]
ordered_log_returns [FLOAT64]
```

Every row width equals the factor count and row order equals the aligned source-session
order. Series values, matrix columns, row IDs, and public state-table rows must
reconcile exactly.

`objective_profile_id` hashes exactly:

```text
student_t_objective_profile_identity_schema_version = "1.0"
model_id ID
likelihood_policy_id UTF8
optimizer_policy_id UTF8
uncertainty_policy_id UTF8
return_snapshot_id ID
ordered_risk_factor_ids [ID]
covariance_estimate CovarianceEstimate
degrees_of_freedom_lower_bound FLOAT64
degrees_of_freedom_upper_bound FLOAT64
selected_degrees_of_freedom FLOAT64
ordered_profile_points [StudentTProfilePoint]
```

`CovarianceEstimate` is the exact M3
`LedoitWolfCovarianceEstimate.canonical_payload()` record frozen at checkpoint
`c2babf913db8cc3ec05ef9f3f5b5e0b5538a4b70`, with exactly:

```text
covariance [[FLOAT64]]
estimation {
  estimator_id UTF8,
  observation_count INT64,
  factor_count INT64,
  target_scale FLOAT64,
  target_distance FLOAT64,
  raw_shrinkage_numerator FLOAT64,
  capped_shrinkage_numerator FLOAT64,
  shrinkage_intensity FLOAT64
}
matrix_health {
  policy_id UTF8,
  original_relative_symmetry_residual FLOAT64,
  symmetrized BOOLEAN,
  minimum_eigenvalue FLOAT64,
  maximum_eigenvalue FLOAT64,
  condition_number FLOAT64,
  cholesky_status = SUCCEEDED,
  finding_codes [UTF8]
}
```

`StudentTProfilePoint` contains exactly:

```text
profile_point_index INT64
nu FLOAT64
objective_per_observation FLOAT64
point_kinds [FIXED_PROFILE_NODE | OPTIMIZER_RESULT | SELECTED_OPTIMUM |
             LR_LOWER | LR_UPPER]
likelihood_ratio_cutoff FLOAT64
inside_likelihood_ratio_interval BOOLEAN
```

Point kinds are sorted in the displayed enum order and non-empty. Points sort by `nu`;
`profile_point_index` is their zero-based position after duplicate removal. The public
`student-t-profile.v2` table is an exact row projection of this preimage. For every
point, `likelihood_ratio_cutoff` is the average-objective threshold
`Q(nu_hat) + 3.841458820694124/(2*n)`, and interval membership is exact
`objective_per_observation <= likelihood_ratio_cutoff`.

#### 5.2 Inherited delta-normal fitted state

Delta-normal in a coherent v2 package retains the exact M3
`DeltaNormalCovarianceState.canonical_payload()` record; it is not rewritten as the
nested Student-t covariance-estimate shape. Its required fields are exactly:

```text
covariance [[FLOAT64]]
estimator_id UTF8
observation_count INT64
factor_count INT64
target_scale FLOAT64
raw_shrinkage_numerator FLOAT64
capped_shrinkage_numerator FLOAT64
target_distance FLOAT64
shrinkage_intensity FLOAT64
matrix_health_policy_id UTF8
original_relative_symmetry_residual FLOAT64
symmetrized BOOLEAN
minimum_eigenvalue FLOAT64
maximum_eigenvalue FLOAT64
condition_number FLOAT64
cholesky_status = SUCCEEDED
```

#### 5.3 Historical Simulation v2 fitted state

Historical Simulation v2 contains exactly:

```text
historical_return_policy_id UTF8
one_session_weight_policy_id UTF8
ten_session_block_policy_id UTF8
ten_session_weight_policy_id UTF8
tail_source_policy_id UTF8
return_snapshot_id ID
ordered_selected_end_session_dates [DATE]
observed_one_session_scenario_count INT64
ten_session_availability = AVAILABLE | FAILED
ten_session_reason_code UTF8?
ten_session_source_start_session DATE?
ten_session_source_end_session DATE?
ten_session_source_session_ids [DATE]
ten_session_observed_block_count INT64
```

`AVAILABLE` requires null reason, non-null bounds, exactly 1,250 source-session IDs and
block count 1,241. `FAILED` requires one of
`TEN_SESSION_HISTORY_REQUIRES_1250_ROWS` or
`TEN_SESSION_HISTORY_NOT_CONSECUTIVE`, null bounds, an empty source list, and count
zero. The one-session count equals the selected-date count.

#### 5.4 FHS v2 fitted state

FHS v2 contains exactly:

```text
conditional_volatility_policy_id UTF8
diagnostics_policy_id UTF8
fallback_policy_id UTF8
symmetric_fallback_enabled BOOLEAN
initialization_policy_id UTF8
likelihood_algorithm_id UTF8
optimizer_policy_id UTF8
parameter_constraint_policy_id UTF8
presample_variance_policy_id UTF8
residual_normalization_policy_id UTF8
tail_source_policy_id UTF8
ten_session_block_policy_id UTF8
ten_session_recursion_policy_id UTF8
weight_policy_id UTF8
return_snapshot_id ID
ordered_factor_fit_states [VolatilityFactorFitState]
aligned_residual_state AlignedResidualState
ten_session_availability = AVAILABLE | FAILED
ten_session_reason_code UTF8?
ten_session_source_start_session DATE?
ten_session_source_end_session DATE?
ten_session_source_session_ids [DATE]
ten_session_observed_block_count INT64
```

The ten-session conditional rules are identical to Historical Simulation v2. Factor
states exactly follow `ordered_risk_factor_ids`.

`VolatilityOptimizerAttempt` contains exactly:

```text
attempt_index INT64
specification = GJR_GARCH_1_1 | SYMMETRIC_GARCH_1_1
start_number INT64
initial_kappa FLOAT64
initial_omega FLOAT64
initial_alpha FLOAT64
initial_gamma FLOAT64
initial_beta FLOAT64
initial_objective FLOAT64?
solver_success BOOLEAN
solver_status_code INT64?
iteration_count INT64
function_evaluation_count INT64
jacobian_evaluation_count INT64
ordered_objective_records [VolatilityObjectiveRecord]
invalid_trial_evaluation_index INT64?
returned_kappa FLOAT64?
returned_omega FLOAT64?
returned_alpha FLOAT64?
returned_gamma FLOAT64?
returned_beta FLOAT64?
returned_objective FLOAT64?
returned_nonfinite_fields [VolatilityReturnedField]
relative_objective_change FLOAT64?
constraint_margin FLOAT64?
minimum_conditional_variance FLOAT64?
one_step_forecast_variance FLOAT64?
objective_reconciliation_residual FLOAT64?
termination_code VolatilityTerminationCode
selected BOOLEAN
```

`VolatilityReturnedField` is closed to the following lowercase field names. The
stored array is sorted by exact ASCII code point and duplicate-free:

```text
returned_alpha
returned_beta
returned_gamma
returned_kappa
returned_objective
returned_omega
```

`VolatilityObjectiveRecord` contains exactly:

```text
record_index INT64
record_kind = INITIAL | CALLBACK | RETURNED
objective_per_observation FLOAT64
```

`VolatilityTerminationCode` is exactly:

```text
INVALID_NUMERICAL_TRIAL
OPTIMIZER_EXCEPTION
SOLVER_DID_NOT_CONVERGE
RETURNED_POINT_NONFINITE
PARAMETER_CONSTRAINT_FAILED
CONDITIONAL_VARIANCE_POSTCHECK_FAILED
RELATIVE_OBJECTIVE_CHANGE_FAILED
OBJECTIVE_RECONCILIATION_FAILED
ACCEPTED
```

Qualified SciPy SLSQP status integers retain their 1.17.1 meaning exactly: `-1`
gradient evaluation required, `0` success, `1` function evaluation required, `2` too
many equality constraints, `3` least-squares subproblem iteration limit, `4`
incompatible inequality constraints, `5` singular matrix E, `6` singular matrix C,
`7` rank-deficient equality subproblem, `8` positive directional derivative, and `9`
iteration limit. `solver_status_code=null` means the call raised before returning a
result and maps to `OPTIMIZER_EXCEPTION`; free-form solver text is never persisted or
hashed.

Termination follows this exact precedence for one start:

1. first invalid objective or variance trial: `INVALID_NUMERICAL_TRIAL`;
2. otherwise optimizer exception: `OPTIMIZER_EXCEPTION`;
3. otherwise unsuccessful solver: `SOLVER_DID_NOT_CONVERGE`;
4. otherwise non-finite returned point: `RETURNED_POINT_NONFINITE`;
5. otherwise parameter-constraint failure: `PARAMETER_CONSTRAINT_FAILED`;
6. otherwise conditional-variance postcheck failure:
   `CONDITIONAL_VARIANCE_POSTCHECK_FAILED`;
7. otherwise relative-objective-change failure:
   `RELATIVE_OBJECTIVE_CHANGE_FAILED`;
8. otherwise objective-reconciliation failure:
   `OBJECTIVE_RECONCILIATION_FAILED`; and
9. otherwise `ACCEPTED`.

An invalid trial surfaced through an internal abort exception remains
`INVALID_NUMERICAL_TRIAL`, not `OPTIMIZER_EXCEPTION`. The first invalid objective or
non-positive/non-finite trial variance aborts only that start; no penalty objective is
invented.

`invalid_trial_evaluation_index` is the zero-based ordinal assigned immediately before
every invocation of the shared objective/variance-recursion evaluator for one start.
The explicit initial evaluation is index `0`. SLSQP objective calls, explicit callback
evaluations, and returned-point recomputation then consume indices in their actual call
order. The field identifies the first invalid invocation and is non-null exactly for
`INVALID_NUMERICAL_TRIAL`. It is not an objective `record_index`, iteration number,
SciPy status, or SciPy `nfev`.

Objective records contain finite values only and use their own contiguous zero-based
`record_index`. A finite initial evaluation requires non-null `initial_objective` and
exactly one leading `INITIAL` record equal to it. An invalid initial evaluation has
`initial_objective=null`, no objective records,
`invalid_trial_evaluation_index=0`, and `INVALID_NUMERICAL_TRIAL`. Finite callback
records follow in call order.

Returned numeric fields are independently nullable. Every observed finite returned
coordinate is retained. Every observed non-finite coordinate is serialized as null and
named in `returned_nonfinite_fields`; non-finite values never enter canonical JSON.
When no result object exists, all returned fields are null and the non-finite-field
array is empty. A returned objective that cannot produce a valid finite objective is
null; a non-finite objective is named in `returned_nonfinite_fields`, while a
non-positive/non-finite recursion variance is evidenced instead by
`INVALID_NUMERICAL_TRIAL` and its evaluation index. A finite returned-point evaluation
requires a final `RETURNED` objective record equal to `returned_objective`.

Nullable postcheck fields are non-null exactly when their stage was reached.
`selected=true` requires `termination_code=ACCEPTED`; exactly one attempt per
successful factor is selected.

`VolatilityResidualDiagnostics` contains exactly:

```text
diagnostics_policy_id UTF8
residual_observation_count INT64
residual_mean FLOAT64
residual_sample_variance FLOAT64
residual_skewness FLOAT64
residual_excess_kurtosis FLOAT64
residual_minimum FLOAT64
residual_maximum FLOAT64
residual_autocorrelation_lag_10 FLOAT64
residual_autocorrelation_lag_20 FLOAT64
squared_residual_autocorrelation_lag_10 FLOAT64
squared_residual_autocorrelation_lag_20 FLOAT64
residual_ljung_box_q_10 FLOAT64
residual_ljung_box_p_10 FLOAT64
residual_ljung_box_q_20 FLOAT64
residual_ljung_box_p_20 FLOAT64
squared_residual_ljung_box_q_10 FLOAT64
squared_residual_ljung_box_p_10 FLOAT64
squared_residual_ljung_box_q_20 FLOAT64
squared_residual_ljung_box_p_20 FLOAT64
arch_lm_statistic_10 FLOAT64
arch_lm_p_10 FLOAT64
arch_lm_statistic_20 FLOAT64
arch_lm_p_20 FLOAT64
nonnegativity_boundary_distance FLOAT64
persistence FLOAT64
finding_codes [UTF8]
```

`VolatilityFactorFitState` contains exactly:

```text
risk_factor_id ID
selected_specification = GJR_GARCH_1_1 | SYMMETRIC_GARCH_1_1
conditional_volatility_policy_id UTF8
fit_algorithm_id UTF8
likelihood_algorithm_id UTF8
optimizer_policy_id UTF8
diagnostics_policy_id UTF8
fallback_policy_id UTF8
symmetric_fallback_enabled BOOLEAN
fallback_used BOOLEAN
primary_failure_codes [VolatilityTerminationCode]
initialization_policy_id UTF8
parameter_constraint_policy_id UTF8
presample_variance_policy_id UTF8
presample_variance FLOAT64
initialization_floor FLOAT64
omega FLOAT64
alpha FLOAT64
gamma FLOAT64
beta FLOAT64
persistence FLOAT64
ordered_optimizer_attempts [VolatilityOptimizerAttempt]
selected_attempt_index INT64
selected_start_number INT64
objective_per_observation FLOAT64
conditional_variance_series_id ID
raw_residual_series_id ID
normalized_residual_series_id ID
one_step_forecast_variance FLOAT64
residual_diagnostics VolatilityResidualDiagnostics
finding_codes [UTF8]
```

Attempts are the four GJR starts in start-number order, followed only when all four fail
and fallback is enabled by the four symmetric starts. A primary success therefore has
four records, empty `primary_failure_codes`, and `fallback_used=false`; a fitted
symmetric fallback has eight records, the four primary termination codes in order, and
`fallback_used=true`. A disabled fallback with four primary failures or eight total
failures produces no FHS fitted model. Attempt indices are contiguous from zero,
start numbers are 1 through 4, and `selected_attempt_index` points to the sole selected
record. Finding-code arrays are sorted and duplicate-free.

`AlignedResidualColumnState` contains exactly:

```text
risk_factor_id ID
raw_residual_series_id ID
normalized_residual_series_id ID
normalization_mean FLOAT64
normalization_sample_sd FLOAT64
post_normalization_mean FLOAT64
post_normalization_sample_variance FLOAT64
mean_reconciliation_residual FLOAT64
variance_reconciliation_residual FLOAT64
```

`AlignedResidualState` contains exactly:

```text
residual_normalization_policy_id UTF8
return_snapshot_id ID
ordered_risk_factor_ids [ID]
pre_filter_observation_count INT64
post_filter_observation_count INT64
ordered_source_sessions [DATE]
ordered_source_schedule_indices [INT64]
ordered_exclusions []
ordered_column_states [AlignedResidualColumnState]
raw_residual_matrix_id ID
normalized_residual_matrix_id ID
```

For M4 v2 the fit request is already a complete aligned finite return matrix and every
accepted volatility fit has a positive variance for every selected date. Therefore
`ordered_exclusions` is the exact empty array and pre/post counts are equal; a missing,
non-finite, mismatched, or non-positive row fails instead of being silently filtered.
Column order equals factor order, session/index arrays have equal length, and every
series/matrix ID uses section 5.1.

#### 5.5 Student-t v2 fitted state

`StudentTObjectiveEvaluation` contains exactly:

```text
evaluation_index INT64
phase = BOUNDED_OPTIMIZER | LOWER_ENDPOINT | UPPER_ENDPOINT |
        SELECTED_RECOMPUTATION
nu FLOAT64
objective_per_observation FLOAT64
```

`StudentTOptimizerEvidence` contains exactly:

```text
optimizer_policy_id UTF8
lower_bound FLOAT64
upper_bound FLOAT64
xatol FLOAT64
maxiter INT64
optimizer_success BOOLEAN
iteration_count INT64
function_evaluation_count INT64
ordered_objective_evaluations [StudentTObjectiveEvaluation]
interior_candidate_nu FLOAT64
interior_candidate_objective FLOAT64
lower_endpoint_objective FLOAT64
upper_endpoint_objective FLOAT64
selected_candidate_source = INTERIOR | LOWER_ENDPOINT | UPPER_ENDPOINT
selected_degrees_of_freedom FLOAT64
selected_objective_per_observation FLOAT64
lower_bound_distance FLOAT64
upper_bound_distance FLOAT64
objective_reconciliation_residual FLOAT64
termination_code = ACCEPTED
```

A successful fitted state requires a successful finite interior optimizer result plus
both endpoint evaluations even when an endpoint wins. Evaluation indices are zero-based
call order; the selected recomputation is last.

`StudentTProfileRootEvaluation` contains exactly:

```text
evaluation_index INT64
nu FLOAT64
objective_per_observation FLOAT64
g_value FLOAT64
```

`StudentTProfileRootEvidence` contains exactly:

```text
side = LOWER | UPPER
status = ROOT_FOUND | BOUND_TRUNCATED
bracket_lower FLOAT64
bracket_upper FLOAT64
endpoint FLOAT64
iteration_count INT64
function_evaluation_count INT64
ordered_evaluations [StudentTProfileRootEvaluation]
```

`ROOT_FOUND` requires the Brent endpoint; `BOUND_TRUNCATED` requires the accepted
parameter bound, zero iterations, and the evaluated bound's non-positive `g_value`.
For `BOUND_TRUNCATED`, `ordered_evaluations` contains exactly the one outer-bound
pre-check and `function_evaluation_count=1`. For `ROOT_FOUND`, element zero is that
same pre-check, every later element is exactly one `brentq` callback including any
duplicate endpoint call, `function_evaluation_count` equals one plus
`RootResults.function_calls` and equals `len(ordered_evaluations)`, `iteration_count`
equals `RootResults.iterations`, and `endpoint` is the exact returned Brent root. No
evaluation is omitted, synthesized, cached, or deduplicated.

`StudentTProfileLikelihoodEvidence` contains exactly:

```text
uncertainty_policy_id UTF8
likelihood_ratio_constant FLOAT64
likelihood_ratio_objective_cutoff FLOAT64
lower_root StudentTProfileRootEvidence
upper_root StudentTProfileRootEvidence
lower_95 FLOAT64
upper_95 FLOAT64
lower_truncated BOOLEAN
upper_truncated BOOLEAN
relative_profile_width FLOAT64
flat_profile_warning BOOLEAN
objective_profile_id ID
```

The likelihood-ratio constant is the exact literal `3.841458820694124`; the objective
cutoff is exactly `Q(nu_hat) + 3.841458820694124/(2*n)` and matches every profile row.

`ScaleMatrixHealth` is the exact D118 `CovarianceHealthEvidence.canonical_payload()`
shape:

```text
policy_id UTF8
original_relative_symmetry_residual FLOAT64
symmetrized BOOLEAN
minimum_eigenvalue FLOAT64
maximum_eigenvalue FLOAT64
condition_number FLOAT64
cholesky_status = SUCCEEDED
finding_codes [UTF8]
```

Student-t v2 contains exactly:

```text
covariance_estimate CovarianceEstimate
matrix_health_policy_id UTF8
likelihood_policy_id UTF8
optimizer_policy_id UTF8
uncertainty_policy_id UTF8
return_snapshot_id ID
ordered_risk_factor_ids [ID]
degrees_of_freedom_bounds {lower FLOAT64, upper FLOAT64}
degrees_of_freedom FLOAT64
objective_per_observation FLOAT64
optimizer_evidence StudentTOptimizerEvidence
profile_likelihood_evidence StudentTProfileLikelihoodEvidence
objective_profile_id ID
covariance_to_scale_factor FLOAT64
scale_matrix [[FLOAT64]]
scale_matrix_health ScaleMatrixHealth
finding_codes [UTF8]
```

The covariance factor count, matrix dimensions, and ordered factor count must match.
`covariance_to_scale_factor=(nu-2)/nu`; the scale matrix equals that binary64 factor
times `covariance_estimate.covariance`; its health is recomputed, never copied by
assumption. The profile ID and evidence/table rows reconcile exactly.

Attempt ID, path, wall time, duration, host, free-form library message, worker schedule,
and UI state remain outside every fitted identity.

### 6. Public multi-horizon artifact generation 2.0

Every new M4 `DAILY_RISK` attempt writes one coherent public schema generation `2.0`
for all included evaluations, including unchanged delta-normal and normal-MC results.
It never mixes v1 and v2 of one schema name in the same sealed package. The M3 v1
reader remains immutable; a v1 artifact is never rewritten, aliased, or automatically
migrated. A new v2 calculation may recompute from compatible sealed inputs, but no
migration may manufacture a horizon, fit, source, analytical, or enumeration field.

D119's evaluation root remains exact. M4 adds a shared immutable fit root:

```text
models/<registered-model-slug>/<model_id>/fits/<fitted_model_id>/
```

The fit root contains `fitted-model.v2.json` and only applicable fit tables. Each
evaluation root contains `model-result.v2.json`, `diagnostics.v2.json`, and applicable
evaluation tables. Paths derive only from validated closed slugs/IDs/method tokens.

The complete v2 schema inventory is:

```text
fitted-model.v2.json
model-result.v2.json
diagnostics.v2.json
tables/risk-summary.v2/
tables/contribution.v2/
tables/scenario-pnl.v2/
tables/tail-scenario.v2/
tables/tail-scenario-position.v2/
tables/conditional-volatility-fit.v2/
tables/conditional-volatility-state.v2/
tables/student-t-profile.v2/
tables/scenario-factor-state.v2/
tables/tail-cluster.v2/
```

The five existing risk-table schemas retain every v1 field name, physical type,
nullability, and meaning. They add non-null `model_semantic_version`, `horizon`, and
`horizon_sessions` where absent, and non-null `fit_algorithm_id` and
`evaluation_algorithm_id`. Existing `risk-summary.horizon` remains one field, not a
duplicate. Primary keys are exactly:

```text
risk-summary:
  (model_id, evaluation_method, horizon, confidence_level)
contribution:
  (model_id, evaluation_method, horizon, confidence_level,
   risk_measure, aggregation_dimension, member_id)
scenario-pnl:
  (model_id, evaluation_method, horizon, scenario_id)
tail-scenario:
  (model_id, evaluation_method, horizon, confidence_level,
   tail_set_id, tail_rank, scenario_id)
tail-scenario-position:
  (model_id, evaluation_method, horizon, confidence_level,
   tail_set_id, scenario_id, component_type, component_id)
```

Scenario/tail rows additionally carry nullable source-start/end sessions and schedule
indices, non-null `scenario_origin_kind`, and zero-based enumeration index where
applicable. Closed origin values are `STOCHASTIC_DRAW`, `OBSERVED_RETURN_ROW`,
`NORMALIZED_RESIDUAL_ROW`, `OBSERVED_RETURN_BLOCK`, and
`NORMALIZED_RESIDUAL_BLOCK`.

The five new table primary keys are exactly:

```text
conditional-volatility-fit:
  (model_id, fitted_model_id, risk_factor_id)
conditional-volatility-state:
  (model_id, fitted_model_id, risk_factor_id, source_session)
student-t-profile:
  (model_id, fitted_model_id, profile_point_index)
scenario-factor-state:
  (model_id, evaluation_method, horizon, scenario_id,
   step_index, risk_factor_id)
tail-cluster:
  (model_id, evaluation_method, horizon, confidence_level, risk_measure,
   tail_set_id, cluster_id)
```

Every table includes `calculation_id`, `attempt_id`, `model_id`, and
`fitted_model_id`; evaluation tables also include `evaluation_method`, `horizon`, and
`horizon_sessions`. `conditional-volatility-fit` carries the exact per-factor selected
specification, parameters, policies, objective/termination, fallback, forecast, and
finding evidence. `conditional-volatility-state` carries source session/index, return,
conditional variance, raw standardized residual, normalization mean/sample scale, and
normalized residual. `student-t-profile` carries point index, `nu`, objective, point
kind, LR cutoff, and interval-membership state. `scenario-factor-state` carries source
session/index, source-row ID, step index, factor ID, normalized residual or observed
return as applicable, variance before/after as applicable, step log return, terminal
factor log return, recursion ID, enumeration index, and scenario weight.
`tail-cluster` carries the exact cluster arithmetic in section 7.

Field order is closed. For each carried-forward table, write all v1 fields in their
existing order and then append exactly the following `(name, physical type,
nullable)` rows:

```text
risk-summary:
  (model_semantic_version, UTF8, false)
  (horizon_sessions, INT64, false)
  (fit_algorithm_id, UTF8, false)
  (evaluation_algorithm_id, UTF8, false)
  (enumeration_policy_id, UTF8, true)
  (source_start_session, DATE32, true)
  (source_end_session, DATE32, true)
  (source_scenario_count, INT64, true)
  (var_effective_tail_count, FLOAT64, true)
  (var_distinct_source_cluster_count, INT64, true)
  (var_source_concentration, FLOAT64, true)
  (es_distinct_source_cluster_count, INT64, true)
  (es_source_concentration, FLOAT64, true)

contribution:
  (model_semantic_version, UTF8, false)
  (horizon, UTF8, false)
  (horizon_sessions, INT64, false)
  (fit_algorithm_id, UTF8, false)
  (evaluation_algorithm_id, UTF8, false)

scenario-pnl:
  (model_semantic_version, UTF8, false)
  (horizon, UTF8, false)
  (horizon_sessions, INT64, false)
  (fit_algorithm_id, UTF8, false)
  (evaluation_algorithm_id, UTF8, false)
  (scenario_origin_kind, UTF8, false)
  (enumeration_index, INT64, false)
  (source_start_session, DATE32, true)
  (source_end_session, DATE32, true)
  (source_start_schedule_index, INT64, true)
  (source_end_schedule_index, INT64, true)

tail-scenario and tail-scenario-position, in each schema:
  (fitted_model_id, UTF8, false)
  (model_semantic_version, UTF8, false)
  (horizon, UTF8, false)
  (horizon_sessions, INT64, false)
  (fit_algorithm_id, UTF8, false)
  (evaluation_algorithm_id, UTF8, false)
  (scenario_origin_kind, UTF8, false)
  (enumeration_index, INT64, false)
  (source_start_session, DATE32, true)
  (source_end_session, DATE32, true)
  (source_start_schedule_index, INT64, true)
  (source_end_schedule_index, INT64, true)
  (source_tail_cluster_id, UTF8, true)
```

`enumeration_index` is the stable pooled index for normal MC and the exact source/block
enumeration index for empirical methods. Source fields and `source_tail_cluster_id`
are null only when the method has no historical source interval or the row belongs to
an ES level for which source clustering is not required. No other appended field is
nullable.

D121 fixes `fitted_model_id` as the first v2-only row for both tail schemas,
immediately after the complete retained v1 prefix and before `model_semantic_version`.
It is lineage, not a row discriminator, so both primary keys remain exactly as stated
above. All v1 schemas/readers remain byte-immutable; no alias, migration, manufactured
backfill, or version relabel is permitted. Because the conflict was found in
uncommitted drafts before the first M4 checkpoint or released v2 artifact, the initial
public generation remains `schema_version = 2.0` rather than creating `2.1` or `3.0`.

The five new table field lists and order are exact:

```text
conditional-volatility-fit:
  calculation_id UTF8; attempt_id UTF8; model_id UTF8; fitted_model_id UTF8;
  model_semantic_version UTF8; risk_factor_id UTF8; selected_specification UTF8;
  conditional_volatility_policy_id UTF8; fit_algorithm_id UTF8;
  likelihood_algorithm_id UTF8; optimizer_policy_id UTF8;
  diagnostics_policy_id UTF8; initialization_policy_id UTF8;
  parameter_constraint_policy_id UTF8; fallback_policy_id UTF8;
  symmetric_fallback_enabled BOOLEAN; fallback_used BOOLEAN;
  primary_failure_codes UTF8_LIST; presample_variance FLOAT64;
  initialization_floor FLOAT64; omega FLOAT64;
  alpha FLOAT64; gamma FLOAT64; beta FLOAT64; persistence FLOAT64;
  selected_start_number INT64; objective_per_observation FLOAT64;
  iteration_count INT64; termination_code UTF8; one_step_forecast_variance FLOAT64;
  conditional_variance_series_id UTF8; raw_residual_series_id UTF8;
  normalized_residual_series_id UTF8; finding_codes UTF8_LIST

conditional-volatility-state:
  calculation_id UTF8; attempt_id UTF8; model_id UTF8; fitted_model_id UTF8;
  model_semantic_version UTF8; risk_factor_id UTF8; source_session DATE32;
  source_schedule_index INT64; source_return_id UTF8; return_value FLOAT64;
  conditional_variance FLOAT64;
  raw_standardized_residual FLOAT64; normalization_mean FLOAT64;
  normalization_sample_sd FLOAT64; normalized_residual FLOAT64;
  normalized_residual_row_id UTF8;
  conditional_variance_series_id UTF8; raw_residual_series_id UTF8;
  normalized_residual_series_id UTF8

student-t-profile:
  calculation_id UTF8; attempt_id UTF8; model_id UTF8; fitted_model_id UTF8;
  model_semantic_version UTF8; profile_point_index INT64; nu FLOAT64;
  objective_per_observation FLOAT64; point_kinds UTF8_LIST;
  likelihood_ratio_cutoff FLOAT64; inside_likelihood_ratio_interval BOOLEAN

scenario-factor-state:
  calculation_id UTF8; attempt_id UTF8; model_id UTF8; fitted_model_id UTF8;
  model_semantic_version UTF8; evaluation_method UTF8; evaluation_algorithm_id UTF8;
  horizon UTF8; horizon_sessions INT64; scenario_id UTF8; scenario_set_id UTF8;
  scenario_vector_id UTF8; enumeration_index INT64; scenario_weight FLOAT64;
  step_index INT64; risk_factor_id UTF8; source_session DATE32;
  source_schedule_index INT64; source_row_id UTF8; source_value_kind UTF8;
  source_value FLOAT64; conditional_variance_before FLOAT64 nullable;
  generated_step_log_return FLOAT64; conditional_variance_after FLOAT64 nullable;
  terminal_factor_log_return FLOAT64; recursion_policy_id UTF8 nullable

tail-cluster:
  calculation_id UTF8; attempt_id UTF8; model_id UTF8; fitted_model_id UTF8;
  model_semantic_version UTF8; evaluation_method UTF8; evaluation_algorithm_id UTF8;
  horizon UTF8; horizon_sessions INT64; confidence_level FLOAT64;
  risk_measure UTF8; tail_set_id UTF8; cluster_id UTF8; cluster_index INT64;
  cluster_algorithm_id UTF8; source_start_session DATE32; source_end_session DATE32;
  source_start_schedule_index INT64; source_end_schedule_index INT64;
  member_scenario_ids UTF8_LIST; member_count INT64; boundary_member_count INT64;
  selected_probability_mass FLOAT64; equal_scenario_weight FLOAT64;
  full_equivalent_member_count FLOAT64; total_tail_probability_mass FLOAT64;
  cluster_mass_fraction FLOAT64; source_concentration FLOAT64
```

Every new-table field is non-null except the three explicitly nullable
`scenario-factor-state` fields. Closed values are:

```text
selected_specification = GJR_GARCH_1_1 | SYMMETRIC_GARCH_1_1
source_value_kind = OBSERVED_LOG_RETURN | NORMALIZED_RESIDUAL
risk_measure = VAR | ES
point_kinds is a sorted non-empty subset of
  FIXED_PROFILE_NODE | OPTIMIZER_RESULT | SELECTED_OPTIMUM | LR_LOWER | LR_UPPER
```

`horizon_sessions` maps exactly `ONE_US_SESSION -> 1` and
`TEN_US_SESSIONS -> 10`; any mismatch fails. `step_index` is one for 1D and 1 through
10 for 10D. Plain/direct Historical Simulation has null variance/recursion fields.
One-session FHS requires non-null `conditional_variance_before`, null
`conditional_variance_after`, and null `recursion_policy_id`; its one generated return
is scaled by the retained forecast and no post-shock recursion is performed. Ten-
session FHS requires all three fields non-null on every step. Fit-root tables are
referenced by fitted-model paths and evaluation tables by D119 evaluation paths.
Plain/direct Historical rows use `source_value_kind=OBSERVED_LOG_RETURN` and
`generated_step_log_return=source_value`; FHS rows use
`source_value_kind=NORMALIZED_RESIDUAL`. In 1D, `terminal_factor_log_return` equals the
single generated return. In 10D, the same deterministic compensated ten-step factor
sum is repeated on that factor's ten rows and reconciles to the scenario vector.

All identifiers/codes/dates/counts/finite values use existing project UTF8/DATE32/
INT64/FLOAT64 conventions; ordered source IDs and finding codes use typed lists. The
accepted Parquet 2.6, data-page 2.0, Zstandard level 3, row-group, partition, digest,
canonical ordering, and seal policies remain unchanged. The executable
`schemas/*.v2.schema.json` files close every field, type, nullability, enum, and key
under these rules; an implementation may not add another artifact or field by
inference.

`model-result.v2` retains the v1 availability envelope and adds exact capability keys
`analytical_formula`, `conditional_volatility`, `enumeration_evidence`,
`requested_scenario_count`, `scenario_factor_state`, and `tail_cluster_evidence`.
`diagnostics.v2` is a closed tagged union with common calculation/model/fit/evaluation/
horizon/code/numerical/snapshot lineage and exactly these payload discriminants:

```text
ANALYTICAL_DELTA_NORMAL_V1
NORMAL_MONTE_CARLO_VALIDATION_V1
EMPIRICAL_HISTORICAL_V1
DETERMINISTIC_FILTERED_HISTORICAL_V1
DIRECT_HISTORICAL_10D_CONTROL_V1
ANALYTICAL_DELTA_T_V1
```

Each payload contains only its accepted formula, covariance, fit, stream, precision,
enumeration, source, tail, contribution, and table-reference evidence. Capability-
inapplicable material is represented by the model-result availability envelope, not
nullable fabricated diagnostics. `fitted-model.v2` is the canonical public projection
of the descriptor, fit boundary, exact fitted state, findings, and fit-table paths; its
operational attempt metadata remains outside `fitted_model_id`.

The three JSON top-level field sets are also closed. `fitted-model.v2` contains exactly:

```text
attempt_id UUID
calculation_id ID
code_source_id UTF8
configuration_schema_version = 1.0 | 2.0
diagnostics_schema_version = 1.0 | 2.0
finding_codes [UTF8]
fit_algorithm_id UTF8
fit_request_identity FitRequestIdentity
fit_status = COMPLETED | COMPLETED_WITH_WARNINGS
fitted_model_id ID
fitted_model_identity_schema_version = 1.0
fitted_state DeltaNormalFittedState | HistoricalMultiHorizonFittedState |
             FilteredHistoricalFittedState | StudentTFittedState
fitted_state_kind = DELTA_NORMAL | HISTORICAL_MULTI_HORIZON |
                    FILTERED_HISTORICAL | STUDENT_T
model_configuration_id ID
model_definition_id ID
model_family UTF8
model_id ID
model_identity_schema_version = 1.0 | 2.0
model_semantic_version UTF8
numerical_execution_profile_id UTF8
registered_model_slug UTF8
schema_name = fitted-model
schema_version = 2.0
table_paths [UTF8]
```

`FitRequestIdentity` contains exactly:

```text
child_calculation_id ID
code_source_id UTF8
numerical_execution_profile_id UTF8
forecast_as_of INSTANT
forecast_session DATE
return_snapshot_id ID
source_market_snapshot_id ID
selected_return_dates [DATE]
ordered_risk_factor_ids [ID]
historical_mode = RECONSTRUCTED_RESEARCH | STRICT_POINT_IN_TIME
source_hashes [ID]
estimation_window_policy_id UTF8
data_quality_policy_id UTF8
model_configuration_id ID
```

Dates and factors retain request order; source hashes sort lexicographically. The
return matrix remains committed by
`return_snapshot_id` and is not copied into this public identity projection.
`diagnostics_schema_version` is the immutable descriptor field: it remains `1.0` for
unchanged delta-normal and is `2.0` for the three M4 descriptors. It is distinct from
this document's public JSON artifact `schema_version=2.0` and is never rewritten to
make those labels match.
`fitted_state` is exactly one section-5 variant; `fitted_state_kind` is
`DELTA_NORMAL`, `HISTORICAL_MULTI_HORIZON`, `FILTERED_HISTORICAL`, or `STUDENT_T`;
and `table_paths` is a sorted, unique flat list of full POSIX-relative physical
`part-NNNNN.parquet` paths. Delta-normal and Historical Simulation require an empty
list. FHS permits only `conditional-volatility-fit.v2` and
`conditional-volatility-state.v2` parts beneath its exact fit root; Student-t permits
only `student-t-profile.v2` parts. Paths sort by Unicode code point and reconcile to the
schema catalog, checksums, seal, and actual files; directories and JSON files are not
table paths.

`model-result.v2` contains every v1 top-level field plus exactly
`model_semantic_version`, `horizon_sessions`, `fit_algorithm_id`, and
`evaluation_algorithm_id`. The inherited field and availability-envelope shapes come
from `schemas/model-result.v1.schema.json` at the M3 checkpoint, SHA-256
`c514f2c7c237ee0aaf8c1ea6f7e65d77361c73a248d550f0c8282a6cb9a15feb`;
v2 changes only the exact enums/horizon/capability additions declared here. Its
`capabilities` object has exactly:

```text
analytical_formula, conditional_volatility, empirical_tail, enumeration_evidence,
es_contributions, monte_carlo_precision, random_stream, requested_scenario_count,
risk_summary,
scenario_factor_state, scenario_pnl, tail_cluster_evidence, var_contributions
```

`risk_summary` is `AVAILABLE` for every completed evaluation. The remaining exact
capability states are:

| Evaluation | Analytical formula | Conditional volatility | Exact enumeration / factor state | Scenario P&L / empirical tail | Tail cluster | VaR / ES contributions | Random stream / MC precision |
|---|---|---|---|---|---|---|---|
| `ANALYTICAL` | available | N/A `METHOD_HAS_NO_CONDITIONAL_VARIANCE_PATH` | N/A `METHOD_HAS_NO_EXACT_ENUMERATION` | N/A `ANALYTICAL_METHOD_HAS_NO_SCENARIOS` | N/A `METHOD_HAS_NO_HISTORICAL_SOURCE_INTERVAL` | available / available | N/A `ANALYTICAL_METHOD_HAS_NO_RANDOM_STREAM` / N/A `ANALYTICAL_METHOD_HAS_NO_MONTE_CARLO_PRECISION` |
| `NORMAL_MONTE_CARLO_VALIDATION` | N/A `SCENARIO_METHOD_HAS_NO_ANALYTICAL_FORMULA` | N/A `METHOD_HAS_NO_CONDITIONAL_VARIANCE_PATH` | N/A `METHOD_HAS_NO_EXACT_ENUMERATION` | available / available | N/A `METHOD_HAS_NO_HISTORICAL_SOURCE_INTERVAL` | N/A `NORMAL_MC_VALIDATION_HAS_NO_PROMOTED_CONTRIBUTIONS` / same | available / available |
| `EMPIRICAL_HISTORICAL` | N/A `SCENARIO_METHOD_HAS_NO_ANALYTICAL_FORMULA` | N/A `METHOD_HAS_NO_CONDITIONAL_VARIANCE_PATH` | available / available | available / available | available | N/A `SCENARIO_VAR_CONTRIBUTIONS_NOT_APPLICABLE` / available | N/A `DETERMINISTIC_ENUMERATION_HAS_NO_RANDOM_STREAM` / N/A `DETERMINISTIC_ENUMERATION_HAS_NO_MONTE_CARLO_PRECISION` |
| `DIRECT_HISTORICAL_10D_CONTROL` | N/A `SCENARIO_METHOD_HAS_NO_ANALYTICAL_FORMULA` | N/A `DIRECT_HISTORICAL_HAS_NO_CONDITIONAL_VARIANCE_PATH` | available / available | available / available | available | N/A `SCENARIO_VAR_CONTRIBUTIONS_NOT_APPLICABLE` / available | N/A `DETERMINISTIC_ENUMERATION_HAS_NO_RANDOM_STREAM` / N/A `DETERMINISTIC_ENUMERATION_HAS_NO_MONTE_CARLO_PRECISION` |
| either deterministic FHS method | N/A `SCENARIO_METHOD_HAS_NO_ANALYTICAL_FORMULA` | available | available / available | available / available | available | N/A `SCENARIO_VAR_CONTRIBUTIONS_NOT_APPLICABLE` / available | N/A `DETERMINISTIC_ENUMERATION_HAS_NO_RANDOM_STREAM` / N/A `DETERMINISTIC_ENUMERATION_HAS_NO_MONTE_CARLO_PRECISION` |
| `ANALYTICAL_DELTA_T` | available | N/A `METHOD_HAS_NO_CONDITIONAL_VARIANCE_PATH` | N/A `METHOD_HAS_NO_EXACT_ENUMERATION` | N/A `ANALYTICAL_METHOD_HAS_NO_SCENARIOS` / N/A `ANALYTICAL_METHOD_HAS_NO_EMPIRICAL_TAIL` | N/A `METHOD_HAS_NO_HISTORICAL_SOURCE_INTERVAL` | available / available | N/A `ANALYTICAL_METHOD_HAS_NO_RANDOM_STREAM` / N/A `ANALYTICAL_METHOD_HAS_NO_MONTE_CARLO_PRECISION` |

The `requested_scenario_count` capability envelope is `AVAILABLE` only for
`NORMAL_MONTE_CARLO_VALIDATION`: `artifact_paths` contains exactly the evaluation's
`models/<registered-model-slug>/<model_id>/evaluations/NORMAL_MONTE_CARLO_VALIDATION/diagnostics.v2.json`
path, `diagnostic_reference` is null, all reason/request/error fields are null, and the
top-level scalar is the exact positive requested count. This preserves the inherited
M3 `AVAILABLE` invariant of a non-empty artifact list and null diagnostic reference.
It is `NOT_APPLICABLE` with
`DETERMINISTIC_ENUMERATION_HAS_NO_REQUESTED_SCENARIO_COUNT` for all deterministic
enumerations, and with the accepted `ANALYTICAL_METHOD_HAS_NO_SCENARIOS` for both
analytical methods; those envelopes have empty artifact paths and null diagnostic,
request, and error fields, and require the top-level scalar to be null. Binding a
scenario count to a deterministic or analytical child remains an invalid input that
fails before an output exists. The reason code describes only this persisted
capability cell; null alone never encodes applicability.

`diagnostics.v2` contains exactly:

```text
attempt_id UUID
calculation_id ID
code_source_id UTF8
diagnostics_kind = ANALYTICAL_DELTA_NORMAL_V1 |
                   NORMAL_MONTE_CARLO_VALIDATION_V1 |
                   EMPIRICAL_HISTORICAL_V1 |
                   DETERMINISTIC_FILTERED_HISTORICAL_V1 |
                   DIRECT_HISTORICAL_10D_CONTROL_V1 |
                   ANALYTICAL_DELTA_T_V1
evaluation_algorithm_id UTF8
evaluation_method UTF8
fit_algorithm_id UTF8
fitted_model_id ID
horizon = ONE_US_SESSION | TEN_US_SESSIONS
horizon_sessions = 1 | 10
market_snapshot_id ID?
model_family UTF8
model_id ID
model_semantic_version UTF8
numerical_execution_profile_id UTF8
payload DiagnosticsPayload
portfolio_snapshot_id ID
registered_model_slug UTF8
return_snapshot_id ID
schema_name = diagnostics
schema_version = 2.0
valuation_origin_id ID?
```

`market_snapshot_id` and `valuation_origin_id` are nullable only for an analytical
result whose accepted lineage does not have that object; all other top-level fields are
required and non-null. Every payload branch contains required sorted, duplicate-free
`finding_codes [UTF8]` and sorted, duplicate-free `table_paths [UTF8]`, plus only the
fields below. `table_paths` is the complete sorted unique list of every physical
evaluation-table `part-NNNNN.parquet` file for this evaluation under its AVAILABLE
capabilities and selected storage profile. It must equal the union of all AVAILABLE
`model-result.v2` capability `artifact_paths` restricted to evaluation-table parts,
and it must reconcile exactly to the schema catalog, checksums, seal, and actual
evaluation files. No applicable part may be omitted. It never contains a directory,
JSON file, fit-root table, or path outside the method's AVAILABLE capabilities and
selected storage profile.

The inherited record names in this subsection mean the exact `canonical_payload()`
field sets and types implemented at M3 checkpoint
`c2babf913db8cc3ec05ef9f3f5b5e0b5538a4b70`; M4 may import them but not widen them.
They are `AnalyticalCovarianceInput`, `AnalyticalExposureInput`,
`PortfolioVarianceClassification`, `PercentageRisk`,
`AnalyticalPositionContribution`, `AnalyticalGroupContribution`, and
`AnalyticalDeltaNormalResult`.

`ANALYTICAL_DELTA_NORMAL_V1` contains exactly:

```text
covariance_lineage AnalyticalCovarianceInput
evaluation_diagnostics AnalyticalDeltaNormalResult
exposure_lineage AnalyticalExposureInput
finding_codes [UTF8]
table_paths [UTF8]
```

`NORMAL_MONTE_CARLO_VALIDATION_V1` contains exactly:

```text
gross_market_exposure FLOAT64
precision_evidence [PrecisionEvidence]
scenario_profile UTF8
scenario_set_id ID
stream_evidence [ReplicationGenerationEvidence]
stream_plan_canonical_json UTF8
stream_plan_id ID
total_scenario_count INT64
valued_scenario_set_id ID
weight_evidence WeightEvidence
finding_codes [UTF8]
table_paths [UTF8]
```

`PrecisionEvidence`, `ReplicationGenerationEvidence`, and `WeightEvidence`, including
every nested field, const, count, and type, are imported verbatim from
`schemas/diagnostics.v1.schema.json` at the M3 checkpoint, whose SHA-256 is
`5ac72b86abc62640ca5eda8b7034c38d19994aa9ae67a4284977c5620fd60fad`.
The v1 document-wrapper fields move to the v2 top level and are not duplicated in the
payload.

`EMPIRICAL_HISTORICAL_V1` contains exactly:

```text
historical_return_policy_id UTF8
weight_policy_id UTF8
enumeration_policy_id = EMPIRICAL_HISTORICAL_ENUMERATION_V1
observed_scenario_count INT64
scenario_weight FLOAT64
scenario_set_id ID
valued_scenario_set_id ID
source_start_session DATE
source_end_session DATE
source_start_schedule_index INT64
source_end_schedule_index INT64
tail_source_policy_id UTF8
finding_codes [UTF8]
table_paths [UTF8]
```

`DETERMINISTIC_FILTERED_HISTORICAL_V1` has this exact common record:

```text
conditional_volatility_policy_id UTF8
fallback_policy_id UTF8
fallback_used_risk_factor_ids [ID]
residual_normalization_policy_id UTF8
normalized_residual_matrix_id ID
enumeration_policy_id UTF8
weight_policy_id UTF8
source_row_count INT64
observed_scenario_count INT64
scenario_weight FLOAT64
scenario_set_id ID
valued_scenario_set_id ID
source_start_session DATE
source_end_session DATE
source_start_schedule_index INT64
source_end_schedule_index INT64
tail_source_policy_id UTF8
finding_codes [UTF8]
table_paths [UTF8]
```

The top-level horizon closes two variants. One-session FHS has only those keys,
`source_row_count=observed_scenario_count`, and the 1D enumeration ID. Ten-session FHS
adds exactly `ten_session_block_policy_id UTF8` and
`ten_session_recursion_policy_id UTF8`, requires source-row count 1,250, scenario count
1,241, and the 10D enumeration ID. Fallback IDs remain in fitted state; the payload's
factor list is the factor-order subset for which fallback was used.

`DIRECT_HISTORICAL_10D_CONTROL_V1` contains exactly:

```text
historical_return_policy_id UTF8
ten_session_block_policy_id UTF8
weight_policy_id UTF8
enumeration_policy_id = DIRECT_HISTORICAL_10D_ENUMERATION_V1
source_row_count = 1250
observed_scenario_count = 1241
scenario_weight FLOAT64
scenario_set_id ID
valued_scenario_set_id ID
source_start_session DATE
source_end_session DATE
source_start_schedule_index INT64
source_end_schedule_index INT64
tail_source_policy_id UTF8
finding_codes [UTF8]
table_paths [UTF8]
```

`ANALYTICAL_DELTA_T_V1` contains exactly:

```text
covariance_lineage AnalyticalCovarianceInput
degrees_of_freedom FLOAT64
objective_profile_id ID
profile_likelihood_evidence StudentTProfileLikelihoodEvidence
covariance_to_scale_factor FLOAT64
scale_matrix_health ScaleMatrixHealth
exposure_lineage AnalyticalExposureInput
evaluation_diagnostics AnalyticalDeltaTResult
finding_codes [UTF8]
table_paths [UTF8]
```

`AnalyticalDeltaTResult` contains exactly:

```text
contribution_algorithm_id = ANALYTICAL_EULER_STUDENT_T_CONTRIBUTION_V1
covariance_state_hash ID
covariance_to_scale_factor FLOAT64
current_value FLOAT64
degrees_of_freedom FLOAT64
diagnostic_codes [UTF8]
evaluation_algorithm_id = ANALYTICAL_DELTA_T_V1
exposure_vector_hash ID
fitted_model_id ID
formula_library {
  numpy_version UTF8,
  scipy_student_t_distribution = scipy.stats.t,
  scipy_version = 1.17.1
}
forecast_mean = 0.0
gross_market_exposure FLOAT64
horizon = ONE_US_SESSION
measures [AnalyticalDeltaTMeasure]
model_id ID
ordered_risk_factor_ids [ID]
portfolio_sigma FLOAT64
portfolio_student_t_scale FLOAT64
portfolio_variance PortfolioVarianceClassification
reconciliation_policy_id = BINARY64_RISK_RECONCILIATION_V1
units = USD
```

The five `measures` are in confidence-major order: VaR 0.95, VaR 0.975, ES 0.975,
VaR 0.99, ES 0.99. `AnalyticalDeltaTMeasure` contains exactly:

```text
cash_contribution FLOAT64
confidence = 0.95 | 0.975 | 0.99
contribution_absolute_scale FLOAT64
formula_id = COVARIANCE_MATCHED_STUDENT_T_VAR_V1 |
             COVARIANCE_MATCHED_STUDENT_T_ES_V1
group_contribution_total FLOAT64
group_contributions [AnalyticalGroupContribution]
measure_type = VAR | ES
percentage PercentageRisk
position_contribution_total FLOAT64
position_contributions [AnalyticalPositionContribution]
public_value FLOAT64
raw_value FLOAT64
reconciliation_tolerance FLOAT64
risk_multiplier FLOAT64
student_t_density FLOAT64
student_t_quantile FLOAT64
units = USD
```

All analytical-t nested inherited records retain their M3 types and reconciliation
meaning. Diagnostics never repeat or fabricate a capability-unavailable object; those
states live only in `model-result.v2.capabilities`.

### 7. Exact tail-source cluster and concentration evidence

`CONTIGUOUS_SOURCE_INTERVAL_TAIL_CONCENTRATION_V1` applies to empirical scenario methods with
historical source sessions: one-session Historical Simulation, deterministic FHS 1D,
recursive FHS 10D, and direct HS 10D. Normal MC and analytical methods have no such
source interval.

Construct source-tail evidence for required 99% VaR and 97.5% ES, and for the
additional public ES 99% cell on the one-session grid. For ES, consume the exact
per-scenario allocations already produced by `WEIGHTED_EXACT_TAIL_MASS_ES_V1`. For
VaR source evidence only, select exactly `1-c` worst probability mass in descending
loss order without changing the left-continuous VaR value. Both allocations distribute
any boundary remainder proportionally across every equal-loss boundary scenario,
never by scenario ID. Any scenario with selected weight greater than zero is a source-
tail member. Its source interval is the inclusive immutable expected-schedule-index
range: one index for 1D and ten indices for 10D.

Sort tail members by `(source_start_index, source_end_index, scenario_id)`. Clusters
are the maximal connected components formed by extending the current component when:

```text
next.source_start_index <= current.maximum_source_end_index + 1
```

Thus overlapping or immediately consecutive historical source intervals form one
episode; a gap of at least one intervening eligible non-tail session separates
episodes. Cluster IDs are `tail-cluster-NNNNN` in earliest-source order.

For cluster `j`:

```text
cluster_selected_mass[j] = compensated sum of member selected weights
cluster_full_equivalent_count[j] = cluster_selected_mass[j] / equal_scenario_weight
cluster_mass_fraction[j] = cluster_selected_mass[j] / (1-confidence)
source_concentration = max_j(cluster_mass_fraction[j])
distinct_cluster_count = number of clusters
```

Retain cluster source bounds, member scenario IDs/count, full and fractional boundary
member counts, selected mass, full-equivalent count, mass fraction, risk measure, and
the common source concentration. Cluster mass must sum to exactly `1-confidence`
within D118's `tau_mass`; all fractions must be finite and in `[0,1]`. The source-tail
record also retains theoretical tail mass, effective tail count, full-count/fractional
remainder, the complete existing equal-loss VaR or ES boundary group, and mass strictly
worse than the boundary. This evidence never changes ES, VaR, public flooring, the
accepted ES allocations, or scenario weights. VaR remains the left-continuous observed
loss and is never interpolated. At `m=1,241`, 99% has effective count `12.41` and
boundary rank 13; 97.5% ES has effective count `31.025` and consumes 31 full rows plus
2.5% of the 32nd row's weight when there is no boundary tie.

### 8. Exact availability and failure tokens

An unsupported requested family/method/horizon or confidence grid fails validation;
it is never scaled or substituted. A presentation/comparison cell that is
intrinsically unsupported is `NOT_APPLICABLE`. Exact new reason codes are:

```text
MODEL_METHOD_HORIZON_NOT_SUPPORTED
MODEL_METHOD_CONFIDENCE_GRID_NOT_SUPPORTED
SCENARIO_METHOD_HAS_NO_ANALYTICAL_FORMULA
METHOD_HAS_NO_EXACT_ENUMERATION
METHOD_HAS_NO_CONDITIONAL_VARIANCE_PATH
METHOD_HAS_NO_HISTORICAL_SOURCE_INTERVAL
DIRECT_HISTORICAL_HAS_NO_CONDITIONAL_VARIANCE_PATH
DETERMINISTIC_ENUMERATION_HAS_NO_RANDOM_STREAM
DETERMINISTIC_ENUMERATION_HAS_NO_MONTE_CARLO_PRECISION
DETERMINISTIC_ENUMERATION_HAS_NO_REQUESTED_SCENARIO_COUNT
```

D117's exact analytical delta-t reason codes remain unchanged. Exact new request or
runtime failure codes are:

```text
MODEL_EVALUATION_HORIZON_UNSUPPORTED
MODEL_EVALUATION_CONFIDENCE_UNSUPPORTED
TEN_SESSION_HISTORY_REQUIRES_1250_ROWS
TEN_SESSION_HISTORY_NOT_CONSECUTIVE
TEN_SESSION_PARENT_FIT_UNAVAILABLE
TEN_SESSION_REQUIRED_PAIR_INCOMPLETE
```

The first two fail an invalid request. The next two fail only the affected 10D
capability when a valid 1D result remains. One-session fit failure prohibits 10D and
uses `TEN_SESSION_PARENT_FIT_UNAVAILABLE`. If either required FHS-10D or direct-HS-10D
result is unavailable, retain any valid method detail but seal the whole financial
attempt only as `PARTIAL`, attach `TEN_SESSION_REQUIRED_PAIR_INCOMPLETE`, and expose no
success headline or completion badge. Never relabel the surviving method as failed.

### 9. Performance and dependency boundary

M4 adds no dependency and does not rewrite a lock. NumPy 2.4.6, SciPy 1.17.1, and
PyArrow 25.0.0 remain the qualified numerical/storage boundary. A dependency or
numerical-profile change reopens ADR-0003 and D112 before use.

M4's all-model focused benchmark uses the already accepted reference workload and
`RETAIL_PERFORMANCE_BUDGET_V1`: 100 positions, 1,250 returns, exact FHS 1D and 1,241
FHS/direct-HS 10D blocks, analytical delta-t, and 100,000 normal-MC validation
scenarios. After one functional warm-up, three cold-content-cache financial runs must
each complete within 300 seconds and 4 GiB aggregate process-tree RSS on the accepted
Apple M2/8-core/8-GiB/arm64-macOS/CPython-3.13 class, while preserving every numerical,
identity, and seal gate. M4 creates no new performance threshold. Wider pinned-runtime
and installed-wheel release claims remain M7/CI evidence when not locally available.

## Consequences

### Positive

- Fits and uncertainty diagnostics are reproducible without new dependencies.
- FHS and direct HS retain full source/recursion evidence without moving valuation
  into models.
- One v2 artifact generation supports both horizons and all current families without
  key collision.
- Tail concentration describes clustered historical episodes rather than implying
  independent observations.
- Legacy v1 evidence remains readable and immutable.

### Costs and limitations

- The v2 package is larger because exact factor/step and volatility states are public
  evidence.
- SciPy optimizer behavior remains part of the numerical execution profile; a SciPy
  change requires requalification and new fit identity evidence.
- A profile-likelihood interval diagnoses fitted `nu` uncertainty but does not capture
  covariance, model, or forecast uncertainty.
- Deterministic FHS cannot invent shock shapes outside the residual window, and
  overlapping 10D blocks remain dependent even though point estimates are exact.
- Historical Simulation semantic major 2 is not a rewrite of v1; cross-version use
  must retain exact identities.

## Verification

- hand GJR/GARCH objectives, four starts, transformed omega coordinate, constraints,
  relative termination, selection, warnings, fallback, recursion, and diagnostics;
- adversarial solver-success/invalid-point, non-finite likelihood, non-positive
  variance, singular diagnostic regression, and no-stale-state fixtures;
- residual centering/sample scaling and `1e-12` reconciliation;
- exact 1D/10D scenario IDs, vector/set preimages, counts, order, weights, source rows,
  intermediate variance, gap invalidation, and worker/retry invariance;
- independent Student-t likelihood, endpoint, LR-root/profile, bound warning/failure,
  fixed recovery, scale, formula, normal-limit, and signed Euler evidence;
- golden model/config/fitted/scenario identities and mutation/collision tests;
- v1-read/v2-write/no-mix/no-manufactured-migration, exact schemas/keys/path, seal,
  lineage, unknown-field, capability, and tamper tests;
- hand ES cluster connectivity/mass/concentration with adjacent, separated, overlapping,
  tied, and fractional-boundary cases;
- exact unsupported/failed/partial reason and no-scaled-substitute tests; and
- the accepted three-run all-model time/RSS benchmark with deterministic output and
  complete artifacts.

## Owner Acceptance

The project owner explicitly accepted D120 as recommended on 2026-08-10. The final
focused independent review of the decision-complete contract returned **PASS** with no
findings. The synchronized M4 foundation is `READY`; the gate-closure commit authorizes
M4-001 and no additional milestone approval is required.

## D121 Amendment Acceptance

During M4-001, executable schema construction exposed one internal §6 contradiction:
the universal table-lineage rule required non-null `fitted_model_id`, while the exact
append lists omitted it from the only two v1 tail tables that did not already contain
it. A focused read-only consolidation found no other D120 §6 implementability
contradiction. The project owner accepted D121 as recommended on 2026-08-10, adopting
the exact field-order, key, compatibility, migration, and version treatment recorded
above.

## D122 Amendment Acceptance

The M4-002 entry review found four further protected implementability gaps. D120's
mandatory finite initial objective, finite-only objective records, and coupled returned
fields could not represent the required invalid initial and returned paths without
either prohibited NaN/Infinity values or missing stage evidence. D120 also left the
invalid-trial evaluation index space, exact optimizer termination precedence, most
public volatility finding tokens, and material ARCH-LM rank/degeneracy behavior open.

An independent read-only challenge confirmed that no accepted source resolved those
gaps and that they affect public nested fitted-model evidence and numerical semantics
reserved to the owner by D112. The project owner accepted D122 as recommended on
2026-08-10. The exact nullable evidence, closed field/finding vocabularies, evaluator
index, termination precedence, and rank-aware ARCH-LM policy are therefore part of
this ADR. Because generation 2 is still uncommitted and unreleased, the amendment
retains public schema version `2.0` and model semantic version `2.0.0`, creates no
migration or backfill, and preserves every v1 schema and reader byte-for-byte.

## D124 Amendment — Authoritative Fit-Source Lineage

M4-003 exposed a distinct lineage gap. `ModelFitRequest` carried selected dates,
factor order, return values, and the content-addressed return-snapshot ID, but not the
per-cell `DerivedReturnObservation.return_id` or an absolute gap-preserving source
session index. D120 nevertheless requires both values in conditional-variance,
residual, observed-row, scenario, cluster, and persistence identities. They cannot be
reconstructed safely: equal values may belong to different revisions, the snapshot
digest is one-way, and window-relative enumeration erases missing-session gaps.

Under D123, the Main Agent accepts D124 as the smallest conservative resolution.
Semantic-major-v2 `ModelFitRequest` adds the following paired source-lineage fields in
this exact local order:

```text
selected_return_dates [DATE]
ordered_source_schedule_indices [INT64]
ordered_risk_factor_ids [ID]
return_matrix [[FLOAT64]]
source_return_id_matrix [[ID]]
```

The two added fields are present or absent together. They are mandatory for every
descriptor with `model_identity_schema_version="2.0"`. Semantic-major-v1 requests may
retain both absent; if supplied, both are fully validated. With `n` selected dates and
`p` factors, the schedule vector is exactly `n` and the ID matrix exactly `n × p`.
Dates and indices are strictly increasing and unique; every cell ID is exact
`sha256-<64-lowercase-hex>` and unique across the selected matrix.

For selected row `i`, `source_schedule_index` is the absolute zero-based ordinal of
its date in the complete D108-qualified `US_EQUITIES`/XNYS sequence:

```text
len(USEquitiesCalendar.sessions_in_range(1970-01-01,
                                         selected_return_dates[i])) - 1
```

The first supported session, 1970-01-02, is index zero. The ordinal is
window-independent, model-independent, and uncompressed. A missing source session
leaves an integer gap; this value is not M6's protocol-relative
`expected_schedule_index`.

`source_return_id_matrix[i][j]` copies
`AlignedReturnHistory.aligned_rows[i].return_ids[j]` exactly. A pure models-boundary
assembler consumes one validated aligned history and constructs the request atomically,
copying its dates, ordered securities/factors, values, cell IDs, snapshot IDs,
historical mode, cutoff/as-of provenance, and schedule ordinals. It recomputes the
history identity and requires exact agreement with supplied forecast, code,
configuration, and policy inputs. No model, persistence adapter, or later join may
hash a replacement ID, compress indices, query mutable history, or substitute lineage.

Before numerical fitting, the request applies these exact failures:

```text
MODEL_FIT_SOURCE_LINEAGE_INVALID
    missing v2 fields; only one paired field; invalid type, dimensions, order,
    duplicate/malformed cell ID, or non-INT64 index
MODEL_FIT_SOURCE_SCHEDULE_MISMATCH
    a date/index pair differs from its D108 calendar ordinal
MODEL_FIT_SOURCE_LINEAGE_MISMATCH
    the request differs from its aligned history, or a component differs from its
    request cell
MODEL_FIT_SOURCE_LOOKAHEAD_DETECTED
    a source session, cutoff, availability, or forecast provenance exceeds the
    request boundary
```

Each produces no fitted model, permits no symmetric fallback, and precedes
optimization. The existing `MODEL_FITTED_STATE_MISMATCH` remains the final aggregate
state guard.

For cell `(i,j)`, M4-003 constructs a conditional-variance point by copying
`selected_return_dates[i]`, `ordered_source_schedule_indices[i]`,
`source_return_id_matrix[i][j]`, and `return_matrix[i][j]`. The matching raw residual
copies its source date/index/ID from that conditional point. Series, matrices, aligned
state, normalized/observed rows, scenarios, and public tables reconcile transitively
to the same mapping. Ten-session eligibility additionally requires the latest 1,250
absolute indices to advance by exactly one; a gap preserves valid 1D lineage but yields
`TEN_SESSION_HISTORY_NOT_CONSECUTIVE` for 10D.

The two fields do not enter the top-level `fitted_model_id` preimage and are not added
to public v2 `fit_request_identity`; the exact `return_snapshot_id` already commits the
complete dates, values, IDs, policies, calendar version, vintages, and exclusions.
D120 component and observed-row preimages are unchanged and now receive authoritative
values, making FHS fitted identity transitively source-sensitive. Retain public schema
`2.0`, model semantic version `2.0.0`, immutable v1 schemas/readers/goldens, and no
migration or backfill. Because M4 v2 remains uncommitted and unreleased, affected v2
component and fitted golden IDs may be corrected in place.

D123 subsequently supersedes D112's individual-owner-approval restriction for every
in-scope Release 1 decision. The D120–D122 acceptance history above remains evidence;
future clarification or remedy follows D123 standing delegated authority without a
separate approval pause.

## D125 Amendment — Deterministic Source-Tail and Valuation Identity Closure

M4-004 exposed two unreleased-v2 identity details that D120 described structurally but
did not spell exactly: the cluster-index origin and the tail-set token. It also exposed
an older retail-valuation vector digest whose meaning must not replace D120's model-
owned scenario-vector identity. Under D123, the Main Agent accepts the following
smallest deterministic closure before one-session FHS output is created.

For every empirical source-tail record, `cluster_index` is zero-based in earliest-
source order and its identifier is exactly:

```text
tail-cluster-{cluster_index:05d}
```

Thus the first cluster is `tail-cluster-00000`. Tail-set identifiers are method-
independent lowercase ASCII tokens determined only by risk measure and the closed
confidence grid:

```text
tail-set-var-09500
tail-set-var-09750
tail-set-var-09900
tail-set-es-09750
tail-set-es-09900
```

Only the D120-required source-cluster cells are emitted: VaR 0.99 and ES 0.975/0.99.
Within a cluster, `member_scenario_ids` remain ordered by
`(source_start_schedule_index, source_end_schedule_index, scenario_id)`.
`boundary_member_count` counts every positive-selected-mass member whose loss equals
the complete equal-loss boundary loss, including fractionally consumed members.
`source_concentration` is the common maximum cluster-mass fraction and is repeated
unchanged on every cluster row for that tail set. Effective full-equivalent tail count
is the binary64 ratio `(1-confidence)/equal_scenario_weight`; its full count is the
integer floor and its fractional remainder is retained without snapping or display
rounding. Accepted D118 mass tolerances validate these values but never alter them.

The `scenario_vector_id` carried by v2 scenario, valuation, risk, tail, and persistence
records is always D120's `ScenarioVectorIdentity.scenario_vector_id`. The existing
`RetailScenarioVector` digest remains an internal valuation-adapter input committed by
the separate `scenario_valuation_id`; it cannot replace or alias the model-owned ID.
The market scenario-set identity already commits every model scenario-vector ID, while
the valued-scenario-set identity commits that market set plus the existing valuation
IDs, so no new public field or top-level preimage is required.

The executable contracts must fail closed unless each FHS step's generated return
reconciles to its normalized residual and pre-step variance, step-factor returns sum
to the terminal joint return, all factor rows for a step share the same source index,
and equal deterministic scenario weights sum to one within the accepted binary64
weight tolerance. These are validations of D120's existing equations and identities,
not new calculations.

D125 changes no financial estimator, confidence grid, public field list, primary key,
schema version, semantic version, v1 artifact, migration policy, or valuation formula.
It fixes the initial unreleased v2 tokens and meanings in place.

## D126 Amendment — Zero-Artifact Terminal Seal

M4-008 exposed one generic seal invariant that could not represent D120's required
failed/cancelled publication behavior. The M1 package constructor required at least
one schema-catalog row, while a failed or cancelled M4 calculation may legitimately
have no fitted model, evaluation, table, diagnostic, or other non-manifest result
artifact. Advertising an unused schema or manufacturing an empty financial artifact
would make the catalog disagree with the physical package and would violate the
fail-closed result boundary.

Under D123, the Main Agent accepts D126 as the narrow terminal representation. The
canonical `schema_catalog` may be the exact empty list only when both conditions hold:

1. the sealed attempt status is `FAILED` or `CANCELLED`; and
2. the package contains zero non-manifest result artifacts.

The four seal-control files—`calculation-manifest.v1.json`,
`attempt-manifest.v1.json`, `checksums.sha256`, and `seal.v1.json`—remain mandatory.
The empty catalog is serialized canonically in `seal.v1.json`; that seal retains the
existing calculation-manifest, attempt-manifest, and checksum-manifest hashes. A
`COMPLETED`, `COMPLETED_WITH_WARNINGS`, or `PARTIAL` attempt with an empty catalog
fails closed. A failed/cancelled package with any
non-manifest result artifact and an empty catalog also fails closed; such a package
must use the ordinary complete non-empty catalog that exactly describes its physical
artifacts.

Every non-empty catalog rule remains unchanged. The immutable v1 risk-artifact reader
is not widened and no v1 artifact, schema version, alias, migration, or backfill is
created. The compatibility dispatcher recognizes only this exact failed/cancelled,
zero-result-artifact representation as an advanced generation-2 terminal package and
returns no fit or evaluation. Persistence never creates or recomputes financial
content to avoid the empty catalog.
