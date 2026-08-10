# ADR-0010: Freeze the Milestone 3 executable risk contract

- Status: **Accepted**
- Proposed: 2026-08-09
- Accepted: 2026-08-10 by the project owner under D112
- Owners: Project owner and Codex
- Decision: D118
- Related decisions: D030, D039–D052, D066–D067, D074–D075, D098, D109–D112,
  D117
- Activation: effective after the synchronized D118 gate-closure checkpoint

## Context

The accepted design fixes the financial meaning of finite weighted VaR/ES,
delta-normal, Historical Simulation, Ledoit–Wolf covariance, semantic random streams,
signed contributions, and replicated normal-MC precision. The M2 predecessor is
complete at checkpoint `744a07da5a9cd517a829c8a125eaf734d70e842d`, and the qualified
NumPy/SciPy runtime is sufficient.

The D112 foundation review found no contradiction in those financial methods, but it
found missing decisions that implementation cannot safely invent:

- exact M3 fit/evaluation/contribution algorithm IDs and fitted-state identity;
- the exact project-owned scaled-identity Ledoit–Wolf mathematical version and
  symmetry residual;
- the exact meaning of requested scenario count for deterministic Historical
  Simulation;
- the canonical `SeedSequence` mapping, normal draw order, and transform identity;
- roundoff, tail-mass, ES/VaR, and contribution reconciliation tolerances; and
- the normal-MC materiality boundary, moment/covariance acceptance tolerances, formal
  convergence ladder, and improvement gate.

Those choices affect public identities/interfaces, covariance and risk semantics,
storage evidence, and release thresholds. D112 explicitly reserves them to the owner;
D110 cannot auto-accept them.

## Decision Drivers

- deterministic reproduction across worker count, batching, and model order;
- one exact meaning for every persisted model and algorithm identifier;
- independent numerical verification without a new dependency;
- statistically defensible, low-flake Monte Carlo evidence;
- fail-closed behavior with no hidden matrix or tail repair;
- compatibility with the accepted M1/M2 canonical identity and seal contracts; and
- a narrow M3 boundary that does not prematurely activate dashboard, backtest, FHS, or
  Student-t runtime behavior.

## Options Considered

### Leave details to numerical-library defaults

This is rejected. Library defaults may change with versions, cannot define project
financial semantics, and would make model IDs and reproduction evidence ambiguous.

### Add scikit-learn and use its Ledoit–Wolf implementation

This supplies a reference implementation but adds an unqualified material dependency,
changes the lock, and still leaves project identity, RNG, and statistical thresholds
undefined. It is rejected for M3.

### Freeze one project-owned executable contract

This makes the accepted methods auditable, uses the already qualified NumPy/SciPy
surface, and gives later models permanent common primitives. This is recommended.

## Decision D118

Accept the exact M3 contract below. Any later change to one of these mathematical,
identity, stream, schema, or threshold meanings requires a new algorithm/schema version
and change-control evidence. Historical results retain their original identities.

### 1. Scope and capability applicability

M3 implements only these current calculation pairs:

| Family | Semantic version | Method | Output | Requested count/profile | Random stream |
|---|---:|---|---|---|---|
| `DELTA_NORMAL` | `1.0.0` | `ANALYTICAL` | `ANALYTICAL_RISK` | prohibited | prohibited |
| `DELTA_NORMAL` | `1.0.0` | `NORMAL_MONTE_CARLO_VALIDATION` | `SCENARIO` | required | required |
| `HISTORICAL_SIMULATION` | `1.0.0` | `EMPIRICAL_HISTORICAL` | `SCENARIO` | prohibited; count is derived from eligible rows | prohibited |

This resolves the shortened historical phrase “scenario count is mandatory for
scenario capabilities.” Requested scenario count/profile is mandatory only for the
stochastic normal-MC validation capability. Historical Simulation rejects it and
records its observed eligible-row count. Deterministic FHS/direct-HS and analytical
delta-t retain their accepted M4 identities but are not executable M3 behavior.

M3 creates no new loopback HTTP or browser risk-result fields. Existing public
dashboard/report result resources continue to return the accepted unavailable state
until later milestones consume compatible sealed artifacts.

### 2. Exact model and algorithm registry

All first M3 descriptors use `configuration_schema_version = "1.0"`,
`diagnostics_schema_version = "1.0"`, and the accepted model-identity schema `1.0`.

| Meaning | Exact identifier |
|---|---|
| Delta-normal fit | `DELTA_NORMAL_COVARIANCE_FIT_V1` |
| Analytical delta-normal evaluation | `ANALYTICAL_DELTA_NORMAL_V1` |
| Normal-MC validation evaluation | `NORMAL_MONTE_CARLO_VALIDATION_V1` |
| Historical-window fit | `HISTORICAL_WINDOW_FIT_V1` |
| Empirical Historical Simulation evaluation | `EMPIRICAL_HISTORICAL_ENUMERATION_V1` |
| Covariance estimator | `LEDOIT_WOLF_SCALED_IDENTITY_V1` |
| Matrix health | `COVARIANCE_HEALTH_V1` |
| Delta-normal VaR formula | `ANALYTICAL_DELTA_NORMAL_VAR_V1` |
| Delta-normal ES formula | `ANALYTICAL_DELTA_NORMAL_ES_V1` |
| Delta-normal contribution | `ANALYTICAL_EULER_DELTA_NORMAL_CONTRIBUTION_V1` |
| Scenario ES contribution | `SCENARIO_EXACT_TAIL_MASS_ES_CONTRIBUTION_V1` |
| RNG | `NUMPY_GENERATOR_PCG64DXSM_V1` |
| Semantic stream derivation | `SEMANTIC_SEEDSEQUENCE_STREAMS_V1` |
| Normal float64 draw transform/order | `NUMPY_STANDARD_NORMAL_FLOAT64_SCENARIO_MAJOR_V1` |
| Scenario weight normalization | `EXPLICIT_WEIGHT_NORMALIZATION_V1` |
| Replicated precision | `REPLICATED_NORMAL_MC_PRECISION_V1` |
| Convergence evidence | `NORMAL_MC_ANALYTICAL_CONVERGENCE_V1` |
| Binary64 reconciliation | `BINARY64_RISK_RECONCILIATION_V1` |
| Negative variance roundoff | `BILINEAR_VARIANCE_ROUNDOFF_V1` |

The accepted finite-tail algorithm IDs remain unchanged:
`WEIGHTED_EMPIRICAL_INVERSE_CDF_V1` and
`WEIGHTED_EXACT_TAIL_MASS_ES_V1`.

Normalized model-configuration payloads contain exactly:

```json
{
  "configuration_schema_version": "1.0",
  "covariance_policy_id": "LEDOIT_WOLF_SCALED_IDENTITY_V1",
  "matrix_health_policy_id": "COVARIANCE_HEALTH_V1"
}
```

for `DELTA_NORMAL`, and:

```json
{
  "configuration_schema_version": "1.0",
  "historical_return_policy_id": "UNCHANGED_ALIGNED_LOG_RETURN_ROWS_V1",
  "scenario_weight_policy_id": "EQUAL_OBSERVED_DATE_WEIGHT_V1"
}
```

for `HISTORICAL_SIMULATION`. Estimation-window selection, scenario profiles, root seed,
confidence levels, requested outputs, storage profile, and valuation inputs are
calculation/fit/evaluation inputs; they are not hidden model configuration.

The existing exact `model_id` preimage remains normative. Capability rows use this
order inside each descriptor: `ANALYTICAL`, `NORMAL_MONTE_CARLO_VALIDATION`, then
`EMPIRICAL_HISTORICAL` where applicable.

### 3. Exact fitted-state identity boundary

`fitted_model_id` is `fitted-model-sha256-<64-lowercase-hex>` over canonical UTF-8 JSON
with exactly these top-level keys:

```text
fitted_model_identity_schema_version
model_id
model_configuration_id
fit_algorithm_id
fit_as_of
forecast_session
return_snapshot_id
source_market_snapshot_id
ordered_risk_factor_ids
selected_return_start_session
selected_return_end_session
selected_observation_count
code_source_id
numerical_execution_profile_id
fitted_state
```

The key `fitted_model_id` itself is absent. The referenced `return_snapshot_id` already
commits to the exact finite return matrix, selected dates, factor order, historical
mode/origin, source vintages, exclusions, and data-quality/window policies; those values
are validated against the fit request and are not duplicated incompletely in the ID.

For delta-normal, `fitted_state` contains exactly the ordered covariance matrix,
estimator ID, observation/factor counts, target scale, raw/capped shrinkage numerator,
target distance, shrinkage intensity, matrix-health policy ID, original symmetry
residual, whether recorded symmetrization occurred, minimum/maximum eigenvalues,
condition number, and Cholesky status.

For Historical Simulation, `fitted_state` contains exactly the unchanged-row policy ID,
equal-weight policy ID, ordered selected end-session dates, observed scenario count, and
the return snapshot ID. The returns are not copied into a second mutable identity
source.

Attempt ID, host, worker scheduling, start/end wall time, duration, and operational
paths are excluded. A failed or partial object has no `fitted_model_id` usable by
evaluation.

### 4. Project-owned Ledoit–Wolf scaled-identity estimator

For a validated finite `n x p` aligned return matrix `R`, with `n >= 2`, center each
column in binary64 using the project-owned deterministic reduction order:

```text
X_t = R_t - column_mean(R)
S   = (1 / n) * sum_t X_t X_t'
mu  = trace(S) / p
F   = mu * I
d2  = ||S - F||_F^2
bbar2 = (1 / n^2) * sum_t ||X_t X_t' - S||_F^2
b2  = min(max(bbar2, 0), d2)
lambda = 0                    when d2 = 0
lambda = b2 / d2              otherwise
C = (1 - lambda) * S + lambda * F
```

This is the project mathematical version of the 2004 linear shrinkage estimator toward
the scaled identity. `S` uses denominator `n`, not `n-1`. Frobenius norms include every
matrix entry. `bbar2`, `b2`, `d2`, `mu`, `lambda`, `n`, and `p` are retained. If
`d2 = 0`, `S = F`, so `lambda = 0` is the canonical diagnostic and leaves the same
matrix. A materially negative intermediate, non-finite value, or shrinkage intensity
outside `[0,1]` after the explicit bound is a typed failure; no alternate covariance is
substituted.

The implementation uses only qualified NumPy operations and is verified against a
separate direct-loop formula. Block/chunk size may change memory use only; it must not
change the logical result under the same numerical profile.

### 5. Exact matrix-health and variance-roundoff rules

For a finite candidate covariance `A`, health checks run in this order:

1. require a square matrix and strictly positive diagonal;
2. compute
   `relative_symmetry_residual = ||A - A'||_F / ||A||_F` on the original matrix;
3. if the residual is `<= 1e-12`, record whether it was non-zero and use
   `(A + A') / 2`; if it is greater, fail;
4. use a symmetric eigensolver; require every eigenvalue strictly positive;
5. calculate `condition_number = lambda_max / lambda_min`; strictly greater than
   `1e8` warns and strictly greater than `1e12` fails; and
6. require Cholesky success before normal scenario generation.

The positive diagonal makes `||A||_F` non-zero. No epsilon denominator, eigenvalue
clip, diagonal jitter, sample-covariance substitution, prior covariance, or asset drop
is allowed.

For analytical portfolio variance `v = x' C x`, define:

```text
tau_v = 64 * eps_binary64 * lambda_max(C) * ||x||_2^2
```

If `v < -tau_v`, evaluation fails. If `-tau_v <= v < 0`, the service records
`BILINEAR_VARIANCE_ROUNDOFF_V1` and uses zero. A non-negative value is not rounded to
zero by this policy. Every intermediate must be finite.

### 6. Exact finite-mass and contribution reconciliation

All weight and financial reductions use deterministic compensated summation. The
accepted scenario-weight normalization bound remains absolute `1e-12` from one; a
valid total inside that bound is explicitly normalized and the original total/factor
are retained.

Let `eps` be binary64 machine epsilon. Define:

```text
tau_mass = 128 * eps * max(1, alpha)
tau_risk(a, b, scale) = 256 * eps * max(1 USD, |a|, |b|, scale)
```

where `alpha = 1-c` and `scale` is the compensated sum of absolute contributing loss
terms. The following must hold:

- consumed ES tail mass equals `alpha` within `tau_mass`;
- remaining tail mass cannot be less than `-tau_mass` or greater than
  `alpha + tau_mass` at any step;
- for one confidence, raw ES is not below raw VaR by more than
  `tau_risk(raw_es, raw_var, tail_loss_scale)`;
- signed position plus cash contributions reconcile to raw portfolio risk within
  `tau_risk(sum_contributions, raw_risk, sum_abs_contributions)`; and
- each group is an exact deterministic aggregation of its position rows and the group
  total passes the same rule.

These tolerances validate binary64 arithmetic only. They never alter a loss, boundary
membership, contribution, raw risk, or public risk. Failure is explicit.

### 7. Canonical semantic streams and normal draw order

The root seed is an integer in `[0, 2^128 - 1]`. For one normal-MC replication, build
this canonical JSON semantic key:

```json
{
  "calculation_schema_version": "...",
  "child_calculation_id": "...",
  "evaluation_method": "NORMAL_MONTE_CARLO_VALIDATION",
  "forecast_session": "YYYY-MM-DD",
  "model_family": "DELTA_NORMAL",
  "purpose": "SCENARIO",
  "replication_index": 0,
  "stream_schema_version": "1.0",
  "target_session": "YYYY-MM-DD"
}
```

`target_session` is the one-session forecast target. Purpose is a closed value
`FIT`, `SCENARIO`, or `UNCERTAINTY`; M3 normal draws use `SCENARIO`. Hash the canonical
UTF-8 bytes with SHA-256, split the digest in byte order into eight consecutive
big-endian unsigned 32-bit words, and construct:

```text
SeedSequence(
    entropy=root_seed,
    spawn_key=(0x45524501, word_0, ..., word_7),
)
```

`0x45524501` is the domain separator for Equity Risk Engine semantic streams version 1.
The child generator is `Generator(PCG64DXSM(seed_sequence))`.

Normal draws use exactly one float64 call in scenario-major order:

```text
Z = generator.standard_normal((replication_scenario_count, factor_count), dtype=float64)
R = Z @ cholesky(C).T
```

Factor index is the fastest-changing logical draw within a scenario. Legal batches use
the same successive `(batch_scenarios, factor_count)` calls and concatenation order;
they must be bit-for-bit identical to the corresponding prefix of the unbatched draw
matrix under qualified NumPy 2.4.6. Batch size therefore remains operational and out of
calculation identity only while that invariant passes. NumPy version, bit generator,
SeedSequence version, transform/order algorithm ID, root seed, semantic key/hash,
replication index, and scenario range are retained.

### 8. Normal-MC precision and convergence thresholds

The existing twenty-replication allocation, required statistics, finite-tail rule,
precision formulas/tolerance, status precedence, and profile counts remain unchanged.

Formal synthetic convergence uses exactly:

```text
[100000, 250000, 1000000]
```

pooled scenarios with the same declared root seed and semantic policy. The final cell
is exactly 1,000,000. Development 10,000 remains non-evidence; daily-final 100,000 may
support ordinary precision but is not the final convergence cell.

For a statistic with gross exposure `G`, the two-percent relative-error gate applies
only when the analytical magnitude is at least:

```text
VaR materiality = max(1 USD, 0.0001 * G)
ES materiality  = max(1 USD, 0.0002 * G)
```

Below that bound the existing absolute precision tolerance remains mandatory and the
relative-error result is `NOT_APPLICABLE_BELOW_MATERIALITY`, not silently passed.

At the final cell, for each factor `i`:

```text
|sample_mean_i| <= 6 * sqrt(C_ii / N)
```

and for each covariance entry `(i,j)`:

```text
|sample_cov_ij - C_ij|
  <= 6 * sqrt((C_ij^2 + C_ii*C_jj) / (N - 1))
     + 256 * eps * max(1, |C_ij|, sqrt(C_ii*C_jj))
```

The sample covariance here is the centered unbiased diagnostic with denominator
`N-1`; it is evidence only and is not the fitted Ledoit–Wolf estimator. Six standard
errors provide a bounded low false-failure rate across the small versioned synthetic
fixture catalog while remaining sensitive to wrong scale, orientation, or dependence.

Every required VaR/ES statistic must satisfy the existing final three-estimated-SE gate
and, where material, the two-percent relative-error gate. In addition:

- at least four of the five required statistic half-widths at 1,000,000 must be smaller
  than their 100,000-scenario half-widths; and
- the median final-to-small half-width ratio across the five statistics must be at most
  `0.50`.

This aggregate improvement gate avoids demanding monotonic noise reduction at every
intermediate cell while requiring the final simulation to demonstrate the expected
precision gain. Every fixture freezes its portfolio, covariance, seed, analytical
values, observed deterministic result, and evidence hash.

### 9. Typed schema and storage boundary

M3 instantiates only the already accepted internal/common model and artifact inventory:

- closed frozen Python records for descriptors, capabilities, fit/evaluation requests,
  fitted state, outcomes, findings, availability, scenarios, analytical risk, empirical
  tails, contributions, and Monte Carlo precision;
- one canonical `model-result.v1` JSON record for each enabled
  `(model_id, evaluation_method)`;
- explicit-schema Parquet `risk-summary.v1`, `contribution.v1`, and, only when the
  capability exists, `scenario-pnl.v1`, `tail-scenario.v1`, and
  `tail-scenario-position.v1` tables at the accepted paths; and
- existing calculation/attempt manifests, checksum manifest, schema catalog, and seal.

D119/ADR-0011 refines the physical placement, without changing this inventory or any
identity: every record and applicable table above lives under
`models/<registered-model-slug>/<model_id>/evaluations/<EVALUATION_METHOD>/`. The
evaluation token is closed and validated. The unscoped pre-D119 sketch is not a legacy
format because the collision was corrected before the first M3 checkpoint or released
M3 artifact.

The exact accepted field inventory, units, physical types, paths, primary-key orders,
availability states, and capability conditionality in the result contract are binding.
M3 may make that inventory executable as closed schema version `1.0`; it may not add a
new field meaning, use schema inference, encode unavailability as absence/empty data,
put P&L in model output, or let persistence recompute a value. A field required only to
carry already accepted lineage/diagnostics uses its exact accepted meaning and type;
any new business meaning or compatibility behavior requires another D112 disposition.

Normal-MC validation artifacts are explicitly labeled validation-only. HS has observed
scenario count and no requested count/stream/precision row. Analytical delta-normal has
no scenario/tail rows. A scenario VaR contribution is `NOT_APPLICABLE`; scenario ES
contributions are required for HS.

## Consequences

### Positive

- M3 can start without numerical or identity invention.
- The covariance implementation is independently inspectable and needs no new package.
- Streams are stable under model order, worker scheduling, and legal batching.
- Tail and contribution checks distinguish arithmetic tolerance from financial repair.
- Monte Carlo evidence has fixed low-flake statistical thresholds and a clear
  materiality rule.
- HS and normal-MC can share scenario valuation/risk without sharing stochastic inputs.

### Negative or limiting

- Algorithm IDs and golden streams become compatibility commitments.
- NumPy transform behavior is bound to the numerical profile; changing NumPy requires
  new reproduction evidence and may require a new transform ID.
- The million-scenario convergence cell is intentionally a slow statistical test.
- M3 does not expose risk results in the dashboard and does not complete the final
  report or performance gate.
- A later superior covariance/RNG/precision method requires a versioned new identity,
  not an in-place change.

## Verification

Acceptance requires:

- direct hand and independent-formula finite-tail/covariance/analytical-risk fixtures;
- golden model/fitted IDs and semantic streams;
- threshold-both-sides matrix, mass, variance, and reconciliation tests;
- model/worker/order/batch invariance;
- exact twenty-replication precision/status tests;
- the fixed convergence ladder and moment/covariance/analytical references;
- HS unchanged-row/equal-weight/no-RNG evidence through shared valuation;
- artifact schema, primary-key, capability, checksum, and seal tamper tests;
- one full M3 suite and one independent milestone audit; and
- no dependency/lock change, live provider, credential, licensed fixture, M4 method,
  public dashboard risk schema, or backtest.

## Reversal Plan

Until owner acceptance, this ADR is a proposal and no code uses its identifiers. If
rejected, keep checkpoint `744a07da5a9cd517a829c8a125eaf734d70e842d` unchanged and
replace the proposal before M3 begins.

After acceptance, a changed formula, ID, stream, reconciliation policy, schema meaning,
or statistical threshold receives a new algorithm/schema/semantic version and a
migration/compatibility decision. Existing fitted states, calculations, and artifacts
remain readable under their original immutable identities; they are never rewritten or
reinterpreted.

## Owner Disposition

Accepted as written by the project owner on 2026-08-10. ADR-0010 is accepted and the
M3 foundation moves from `BLOCKED` to `READY`, effective after the synchronized
gate-closure checkpoint is created and verified.
