# P&L and Backtesting Policy

## Purpose and accepted authority

Backtesting judges the market-risk forecast rather than changes in trading activity.
Release 1 uses the accepted one-day frozen-position hypothetical P&L (HPL) target and
the controls in D007, D025, and D058-D065. Statistical screens diagnose evidence; they
do not automatically approve, reject, or promote a model.

## Forecast and target sessions

Let `u` be a requested target session and `t` the immediately preceding regular
`US_EQUITIES` session under the versioned calendar.

For one walk-forward observation:

1. select the portfolio and market snapshots at the official close of `t`;
2. use only information eligible at the forecast as-of timestamp;
3. recompute every enabled estimator and fitted model through `t`;
4. seal one-day forecasts for the close-to-close interval `t -> u`;
5. after the official close of `u`, separately reconstruct frozen-position HPL;
6. link the immutable forecast and realization in a later evaluation snapshot.

`risk-engine backtest --start START --end END` treats both dates as inclusive target
session dates. Non-session civil dates are not scheduled. A target is scheduled only
when the immediately preceding forecast session exists under the same calendar version.

## Portfolio and historical-data evidence modes

Every backtest declares one portfolio mode and one historical-data mode.

### `HISTORICAL_SNAPSHOT_SCHEDULE`

- Exactly one immutable portfolio snapshot is selected for every forecast session.
- Each snapshot has an ID, content hash, source, vintage, and `available_at`.
- Strict point-in-time evidence requires availability no later than the forecast as-of
  timestamp.
- Position prices reconcile exactly to the eligible raw closes.
- Positions or cash are never carried forward, backward, interpolated, or inferred.
- A missing, duplicate, late, or otherwise ineligible snapshot is a core failure.
- This is the only portfolio mode eligible for strict production validation, held-out
  model promotion, or a claim about the historical portfolio.

### `STATIC_QUANTITY_RESEARCH`

- One declared reference quantity, classification, and settled-cash vector is re-marked
  from each forecast date's eligible raw closes.
- Each date receives a derived, content-addressed portfolio snapshot.
- One-day corporate actions still follow the accepted raw-close HPL policy; the next
  interval starts again from the declared reference quantities.
- Missing prices and unsupported securities fail rather than changing composition.
- Every result and report displays `STATIC_PORTFOLIO_RESEARCH`.
- This synthetic static-composition replay is useful for controlled research but is
  never historical-portfolio evidence and is ineligible for primary-model promotion.

`STRICT_POINT_IN_TIME` market data require every observation to have been available by
the forecast as-of timestamp. `RECONSTRUCTED_RESEARCH` may use a later vintage only with
the mandatory `RECONSTRUCTED_HISTORY` label and is ineligible for strict production
validation or promotion.

## Calibration, cache identity, and resumption

The only accepted-evidence calibration frequency is `EVERY_FORECAST_SESSION`. Every
estimator and fitted model is recomputed from the latest eligible aligned window.

A successful fit may be reused only when an exact content-addressed key proves equality
of every deterministic fit input, including:

- fit-cache schema and algorithm version;
- model family, method, semantic version, and exact code source;
- normalized model and optimizer configuration hashes;
- forecast as-of timestamp;
- ordered security IDs;
- exact selected return dates and return-snapshot hash;
- estimation-window, quality-policy, historical-mode, and source-vintage identities;
- dependency-lock identity when numerical dependencies are used.

There is no lookup for the latest successful fit. A failed fit cannot populate the
successful cache, and stale parameters are never reused. Cache hits retain the producing
calculation and artifact hashes.

Each forecast/model/scoring purpose receives a distinct semantic child stream keyed by
the child calculation, forecast session, and target session. Release 1 does not reuse
common random numbers across forecast dates.

The parent protocol owns the target schedule and expected child calculation IDs.
Resumption may reuse a completed child only after its manifest and result hashes validate
against the expected identity. Failed or cancelled attempts remain immutable; a retry
creates a new attempt. A changed schedule, configuration, vintage, code source, or
metric policy creates a new parent calculation. Later dates continue after an isolated
daily failure so the complete failure pattern remains visible. Under
`REQUIRE_ALL_MODELS`, any failed required observation makes the final parent attempt
`FAILED`, even when other dates retain diagnostic artifacts.

## Immutable backtest lifecycle

Release 1 uses a derivation graph rather than one mutable long-running artifact:

1. `BACKTEST_PROTOCOL` fixes and hashes the schedule, portfolio mode, candidates,
   policies, seeds, numerical-precision profile, and holdout state.
2. Each `BACKTEST_FORECAST` is sealed after issue and references the protocol and exact
   input snapshots.
3. Each `HPL_REALIZATION` is sealed after the target close and references the frozen
   portfolio, raw-close market snapshots, and corporate-action lineage.
4. Each `BACKTEST_EVALUATION_SNAPSHOT` joins an ordered set of sealed forecasts with
   sealed realizations or explicit current dispositions at a stated cutoff.
5. A newly available realization creates a new evaluation snapshot; no forecast,
   realization, or earlier evaluation is edited.
6. `BACKTEST_EVIDENCE` is permitted only when every scheduled target has a terminal
   disposition and no row has `realization_status == PENDING`.

Reports consume one sealed evaluation attempt. No attempt is left unsealed while waiting
for a future market close.

## Complete observation ledger

The ledger retains every expected target for every model, evaluation method, and
confidence level. Statistical summaries consume only valid forecast-realization pairs,
but scheduled failures and missing outcomes remain in the denominator and control
evidence.

Minimum identity:

```text
backtest_calculation_id
target_session_date
forecast_session_date
forecast_as_of_timestamp
portfolio_snapshot_id
market_snapshot_id
model_id
evaluation_method
confidence_level
expected_schedule_index
```

Minimum state:

- `forecast_status`: `AVAILABLE`, `FAILED`, or `CANCELLED`;
- `realization_status`: `AVAILABLE`, `PENDING`, or `FAILED`;
- `evaluation_disposition`: `INCLUDED` or `NOT_EVALUABLE`;
- immutable producing attempt and realization IDs;
- stable typed reason codes.

The initial reason-code namespace includes:

```text
PORTFOLIO_SNAPSHOT_MISSING
PORTFOLIO_SNAPSHOT_INELIGIBLE
MARKET_SNAPSHOT_FAILED
INSUFFICIENT_ALIGNED_HISTORY
MODEL_CALIBRATION_FAILED
MODEL_FALLBACK_INELIGIBLE
SCENARIO_GENERATION_FAILED
RISK_METRIC_FAILED
REALIZED_CLOSE_MISSING
CORPORATE_ACTION_RECONCILIATION_FAILED
HYPOTHETICAL_PNL_FAILED
ATTEMPT_CANCELLED
```

Every summary reports scheduled targets, available forecasts and realizations, included
pairs, failures by code, pending observations, model-specific and all-model common
sample sizes, longest contiguous valid segment, and gap counts and lengths.

A metric consumes only `INCLUDED` pairs. A missing observation breaks transition
adjacency and every overlapping rolling window; observations on opposite sides of a gap
are never treated as consecutive. Paired comparisons use the explicit common valid set
and disclose every removed row. Promotion requires the common set to equal the complete
expected schedule.

## Loss, raw forecasts, and operational exceptions

For confidence `c` and tail probability `p = 1 - c`:

```text
L[t] = -HPL[t]                    # realized loss
q[t] = raw model loss quantile    # may be negative
V[t] = max(0, q[t])               # public non-negative VaR

model_exception[t] = 1{L[t] > q[t]}
public_limit_breach[t] = 1{L[t] > V[t]}
```

Statistical calibration uses the raw quantile. Equality is not a strict operational
exception. An exact stored-binary64 equality is recorded as
`BACKTEST_QUANTILE_BOUNDARY_TIE`; no tolerance moves an observation across the
boundary. Strict, inclusive, and public-limit counts are retained.

## Predictive boundary mass and Bernoulli coverage

For every forecast retain:

```text
a[t] = P_forecast(L > q[t])
b[t] = P_forecast(L = q[t])
w[t] = (p - a[t]) / b[t]         when b[t] > 0
```

The quantile contract requires `a[t] <= p <= a[t] + b[t]` within the accepted weight
tolerance. Scenario methods calculate `a` and `b` from exact stored scenario weights. A
declared continuous analytical distribution uses `a = p` and `b = 0`. When present,
`w` must be finite and in `[0, 1]`.

Bernoulli inference uses:

```text
coverage_exception[t] =
    1{L[t] > q[t]}
  + 1{L[t] = q[t]} * 1{U[t] < w[t]}     when b[t] > 0
```

`U[t]` comes from the deterministic `VAR_BOUNDARY_RANDOMIZATION_V1` semantic stream
keyed by calculation, model family, evaluation method, confidence level, and target.
The draw and lineage are stored. This randomization changes no VaR, ES, HPL, operational
breach, score, or owner-visible tail event. A conclusion that differs between the strict
and inclusive extremes carries `BOUNDARY_RANDOMIZATION_MATERIAL_LIMITATION`.
When `b = 0`, `coverage_exception` equals the strict model exception.

## Coverage and independence diagnostics

For `n > 0` valid observations and `k` randomized coverage exceptions, report
`k / n`, `n * p`, and the two-sided 95% Clopper-Pearson interval:

```text
lower = 0                                      if k = 0
        BetaQuantile(0.025, k, n-k+1)          otherwise

upper = 1                                      if k = n
        BetaQuantile(0.975, k+1, n-k)          otherwise
```

Kupiec unconditional coverage uses:

```text
logL(x; k, n) = k*log(x) + (n-k)*log(1-x)
LR_uc = 2 * (logL(k/n; k, n) - logL(p; k, n))
```

For adjacent valid observations, Christoffersen independence uses:

```text
pi_01 = n_01 / (n_00 + n_01)
pi_11 = n_11 / (n_10 + n_11)
pi = (n_01 + n_11) / (n_00 + n_01 + n_10 + n_11)

logL_markov =
    n_00*log(1-pi_01) + n_01*log(pi_01)
  + n_10*log(1-pi_11) + n_11*log(pi_11)

logL_independent =
    (n_00+n_10)*log(1-pi)
  + (n_01+n_11)*log(pi)

LR_ind = 2 * (logL_markov - logL_independent)
LR_cc = LR_uc + LR_ind
```

Terms `0 * log(0)` are zero; an unused zero-count transition probability remains
undefined rather than imputed.

Primary finite-sample p-values use:

- `BERNOULLI_PARAMETRIC_BOOTSTRAP_V1` for `LR_uc` and `LR_cc`, simulating independent
  Bernoulli(`p`) indicators over the exact observed block/gap structure;
- `CONDITIONAL_INDEPENDENCE_PERMUTATION_V1` for `LR_ind`, uniformly permuting the fixed
  observed count of ones across valid slots while preserving gap locations.

When `k` is zero or `n`, independence is
`NOT_APPLICABLE_NO_EXCEPTION_STATE_VARIATION`. Both methods start with 100,000
deterministic replications and report:

```text
(1 + count(T_replication >= T_observed)) / (B + 1)
```

They retain stream identity, final `B`, exceedance count, Monte Carlo standard error,
the two-sided 99% Clopper-Pearson Monte Carlo interval, and a distribution checksum.
The two methods and every model/level combination use separate dedicated streams keyed
by calculation, model, confidence level, method ID, and replication index.
Classification is emitted only when the interval lies wholly in `[0, 0.01)`,
`[0.01, 0.05)`, or `[0.05, 1]`. Otherwise the same stream extends to 200,000, 400,000,
800,000, and 1,600,000. Remaining threshold overlap produces
`MONTE_CARLO_SCREEN_UNCERTAIN`.

Likelihood-ratio inference requires at least 250 complete consecutive observations;
Clopper-Pearson counts and intervals remain available for every `n > 0`.
`n * p < 10` creates `LOW_EXPECTED_EXCEPTION_COUNT`. Independence also requires at
least two adjacent valid observations. No continuity correction, pseudo-count, epsilon
smoothing, or exception deletion is permitted. Asymptotic chi-square p-values are
secondary diagnostics and are available only under the accepted transition-count and
interior-MLE conditions: one degree of freedom for `LR_uc` and `LR_ind`, two for
`LR_cc`.

Screen classifications are:

| Primary finite-sample p-value | Classification |
|---|---|
| `< 0.01` | `RED_STATISTICAL_SCREEN` |
| `>= 0.01` and `< 0.05` | `AMBER_STATISTICAL_SCREEN` |
| `>= 0.05` | `NO_REJECTION_AT_5_PERCENT` |
| unavailable or boundary-sensitive | `INSUFFICIENT_OR_SENSITIVE` |

Every screen is labeled `UNADJUSTED_MULTIPLE_DIAGNOSTIC`.
`NO_REJECTION_AT_5_PERCENT` is never rendered as “model proven” or “test passed.”

## Severity and scoring

Retain transition counts, exception runs, inter-exception durations, and:

```text
excess_loss = max(0, L - q)
breach_ratio = L / q                    only when q > 0
```

For raw loss quantile `q`:

```text
quantile_score(L, q, p) = (1{L > q} - p) * (L - q)
```

For raw loss-domain ES `e > 0` with `e >= q`:

```text
FZ0(L, q, e, p) =
    1{L > q} * (L - q) / (p * e)
  + q / e
  + log(e / one_USD)
  - 1
```

Lower mean quantile and FZ0 scores are better. Scores use raw forecasts, never public
floors. FZ0 is required only at 97.5% and 99%; invalid, missing, or `e < q` inputs fail
the forecast, while `e <= 0` makes FZ0 and ES calibration
`NOT_APPLICABLE_NONPOSITIVE_ES`.

For predictive boundary mass:

```text
J[t] = 1{L[t] > q[t]} + w[t] * 1{L[t] = q[t]}

Z1 = 1 - sum(J[t] * L[t] / e[t]) / sum(J[t])
g[t] = 1 - J[t] * L[t] / (p * e[t])
Z2 = mean(g[t])
```

`Z1` is available only when `sum(J) > 0` and remains descriptive. Negative Z1 or Z2
indicates tail-risk underestimation in the tested direction.

## Time-series uncertainty and paired comparison

`STATIONARY_BOOTSTRAP_V1` requires at least 250 complete consecutive observations,
starts with 10,000 deterministic replications, and uses expected block length
`max(2, ceil(n^(1/3)))`. Blocks start uniformly, have geometric length with restart
probability equal to the inverse expected length, and wrap circularly. The complete
same-date vector of model scores and diagnostics is resampled together.

Report the estimate, bootstrap standard error, two-sided 95% percentile interval, and
sensitivity at half and twice the default block length, rounded up and bounded to
`[2, n]`.

For the one-sided Z2 screen:

```text
Z2_b_star = mean(g[index_b])
Z2_bootstrap_centered[b] = Z2_b_star - Z2_observed
p_value = (1 + count(Z2_bootstrap_centered <= Z2_observed)) / (B + 1)
```

Retain the stream, final `B`, lower-tail count, Monte Carlo error, two-sided 99%
Clopper-Pearson Monte Carlo interval, and centered-distribution checksum. If the interval
crosses `0.01` or `0.05`, extend the same stream from 10,000 to 20,000, 40,000, 80,000,
then 160,000. Remaining overlap produces `MONTE_CARLO_SCREEN_UNCERTAIN`.

Paired output reports `mean(score_candidate - score_challenger)` over the same
portfolio, currency, confidence level, and dates; negative favors the candidate. It
shows the interval, not only the point estimate. Per-forecast Monte Carlo numerical
uncertainty remains separate from backtest time-series uncertainty.

## Rolling and volatility-regime views

Rolling windows use the expected target-session index:

- a 60-session or 250-session result requires every scheduled pair in that window;
- a gap makes each overlapping result `INCOMPLETE_WINDOW`;
- rolling p-values are descriptive multiple looks, not independent promotion tests.

Ex-ante regimes are `LOW_VOLATILITY`, `NORMAL_VOLATILITY`, and `HIGH_VOLATILITY`.
For Release 1, D111 fixes this system reference to pinned SPY under
`BROAD_US_EQUITY_BENCHMARK_V1`, OpenFIGI composite FIGI `BBG000BDTBL9`, and Tiingo
symbol `SPY`; it is never a user holding. Its forecast-time volatility is the sample
standard deviation of the latest 60 eligible log
returns, annualized by `sqrt(252)`. One-third and two-thirds empirical inverse-CDF
thresholds are estimated without interpolation from at least 750 valid pre-evaluation
trailing-volatility observations, then frozen and hashed before the holdout is opened.
Volatility at or below the lower threshold is low, above the lower and at or below the
upper threshold is normal, and above the upper threshold is high. Missing reference data
makes the label unavailable; it never reassigns the row. Regime cells below 250
observations are descriptive only.

## Evidence classes and holdout governance

| Complete common observations | Evidence class |
|---:|---|
| `1-249` | `DESCRIPTIVE_ONLY` |
| `250-999` | `RESEARCH_INFERENCE_LIMITED_POWER` |
| `>= 1000` | `PROMOTION_SAMPLE_ELIGIBLE` |

Promotion requires at least 1,000 consecutive target sessions with complete common
evidence for every candidate; 1,250 is the target.

The holdout lifecycle is irreversible:

```text
DRAFT -> LOCKED -> OPENED -> SPENT
```

Before `LOCKED`, the Main Agent, acting under D123 delegated owner authority, approves
and hashes candidates, model/configuration versions, dates, portfolio/data modes,
failure and cache policies, scenarios/seeds/precision, scores/tests/regimes/sample
gates, planned comparisons, known limitations, and allowed outcomes. After `OPENED`,
changed candidates, dates, gates, or metrics are exploratory on that spent holdout. A
new primary-model claim needs genuinely new forward observations or a previously
untouched approved holdout.

## Eligibility and human-governance promotion

Automation may determine evidence eligibility and statistical-screen status. It cannot
promote a model. A candidate reaches the retained `ELIGIBLE_FOR_OWNER_REVIEW` state,
whose decision is now exercised by the Main Agent under D123, only when:

1. source and configuration come from a clean accepted Git commit;
2. the protocol was locked before the holdout opened;
3. `STRICT_POINT_IN_TIME` and `HISTORICAL_SNAPSHOT_SCHEDULE` were used;
4. `REQUIRE_ALL_MODELS` was active;
5. at least 1,000 consecutive complete common observations exist;
6. no unresolved core data, valuation, lineage, calibration, scenario, or metric error
   exists;
7. no ineligible fallback or stale fitted state was used;
8. all required outputs and contribution capabilities are available;
9. numerical uncertainty and convergence gates pass;
10. no required test is unavailable because of preventable implementation/data failure;
11. independent audit finds no unresolved critical or high-severity issue.

Candidate states are:

```text
NOT_EVALUATED
INELIGIBLE_CONTROL_FAILURE
INELIGIBLE_EVIDENCE_MODE
INSUFFICIENT_EVIDENCE
EVIDENCE_ELIGIBLE_WITH_MATERIAL_CONCERNS
ELIGIBLE_FOR_OWNER_REVIEW
PROMOTED_BY_OWNER
RETAINED_CHALLENGER
REJECTED_BY_OWNER
```

A red coverage, independence, conditional-coverage, or one-sided Z2 screen creates
`MATERIAL_STATISTICAL_CONCERN`, moves the presentation to
`EVIDENCE_ELIGIBLE_WITH_MATERIAL_CONCERNS`, and requires a recorded Main-Agent decision
under D123 delegated owner authority plus audit commentary; it is not an automatic
statistical exclusion. Amber or boundary-sensitive evidence requires a limitation
accepted and recorded under D123 for promotion. No fixed score threshold selects a
model.

Product runtime may never create `PROMOTED_BY_OWNER`. After reviewing a locked, spent
holdout package and independent audit, the Main Agent may record that human-governance
outcome under D123 delegated owner authority. The retained public token is unchanged.
The promotion record names the selected model and version, evidence IDs, gate table,
accepted limitations, challenger comparison, rationale, review/expiry trigger, and
rollback model. If no candidate is eligible, no primary model is selected and Release
1 remains a research preview.

## Accepted DR-09 deterministic FHS and retail backtesting policy

**Status: OWNER-ACCEPTED; exact baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` owner-confirmed and design-finalization
gate CLOSED on 2026-08-08 by
`4c5e47693f6482d781bb1bbb23886044d5606b65`.** D095–D101 and the following policy are
the current Release 1 design. They replace random FHS point estimation, add the narrow
FHS/direct-HS ten-session horizon, and add retail static-target-weight evidence without
weakening the accepted strict quantity-snapshot HPL path. Dependency manifests and
locks are formally qualified: technical checks and the mandatory independent audit
pass, and qualification commit `15c96cc4388564868fe15abee900616dc870b490` records
the package. M1-001 implements shared calendar/decimal/identity primitives and M1-002
adds only shared internal vocabulary/status policy. This P&L and backtesting policy
remains an unimplemented target for its later bounded work.

### Accepted retail P&L target

The dashboard backtest declares `STATIC_TARGET_WEIGHT_RESEARCH`. At each forecast origin:

1. the same user-entered USD amount and exact weights establish the hypothetical
   starting allocation under the sealed marks at that origin;
2. the starting allocation has no user-directed trades or cross-holding rebalancing
   over the one- or ten-session realization horizon;
3. exact rational synthetic units plus raw closes and explicit eligible actions produce
   one-session `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D`; the distinct ten-session target
   is `STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION`; and
4. the next forecast origin establishes a new hypothetical portfolio from the original
   amount and weights.

At each origin, `x[i] = portfolio_amount * weight[i]` and accepted retail valuation is:

```text
V0 = portfolio_amount = sum(x[i])
V_scenario = sum(x[i] * exp(R_scenario[i]))
PnL_scenario = V_scenario - V0
```

For the accepted primary one-session target,
`STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D` derives exact rational synthetic units
`x[i] / raw_close[t,i]`, freezes them for one session, and applies eligible splits,
cash dividends, and the next raw close under D025. Missing or ambiguous actions fail
closed. Rational units are mathematical notionals, not tradable shares; exact monetary
HPL converts to binary64 only for scores.

For ten-session diagnostics, terminal eligible session `u` produces:

```text
G[i] = adjusted_close[u,i] / adjusted_close[t,i]
STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION
    = sum(x[i] * (G[i] - 1))
```

This target deliberately includes the provider adjusted-return convention's
distribution reinvestment inside each security so it matches the ten-session FHS and
direct-HS forecast wealth process. It is not D025 cash-dividend HPL, actual investor
performance, a brokerage reinvestment simulation, or promotion/regulatory evidence.
A distribution before the terminal session followed by a price move normally makes
the two values differ; exact reconciliation, pooling, or relabeling is prohibited. No
share rounding, user trade, fill, residual cash, or cross-holding rebalancing is
invented. Positive-price long-only scenario loss cannot exceed entered notional. This
bound does not model liquidity, market impact, fees, taxes, or financing.

This is a reconstruction of today's
mix, not the user's actual historical holdings, trading, P&L, or performance. It
uses `historical_mode = RECONSTRUCTED_RESEARCH`, normally has
`history_origin = PROVIDER_CURRENT_RECONSTRUCTION`, displays
`RECONSTRUCTED_PROVIDER_HISTORY`, and is ineligible for promotion.
The accepted `HISTORICAL_SNAPSHOT_SCHEDULE` and raw-close/corporate-action HPL contract
remains the separate strict historical-portfolio path; observations from the two modes
cannot be pooled.

### Accepted deterministic one-session FHS

For every ordered factor `i`, fit the accepted deterministic zero-mean GJR-GARCH(1,1)
Gaussian-QMLE model, with the accepted explicit symmetric-GARCH fallback as the only
fallback. For each complete session `t`, center fitted standardized residuals by column
and divide by the sample standard deviation to obtain `Z[t,i]`.

`DETERMINISTIC_FILTERED_HISTORICAL_1D` enumerates every complete row once in
source-session order:

```text
r_star[t,i] = sqrt(h[T+1,i]) * Z[t,i]
scenario_weight[t] = 1 / n
```

It accepts no random draw, replacement, bootstrap point estimator, requested scenario
count, replication, or random-stream allocation. The exact source session is retained
as scenario lineage.

### Accepted deterministic recursive ten-session FHS

`DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D` requires the latest 1,250 aligned
residual rows to span 1,250 consecutive eligible sessions, then enumerates their 1,241
chronological, overlapping, non-circular ten-row blocks once. A gap makes the
ten-session capability unavailable; rows are never bridged or replaced. For a block
beginning at `b`, step `k = 1..10`, and factor `i`:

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

For the symmetric fallback, `gamma = 0`; `n = 1,250` and `m = n - 9 = 1,241`.
The terminal return is applied once to
the frozen notional starting allocation. Drift, daily rebalancing, square-root-of-time scaling,
circular blocks, and Monte Carlo/ordinary bootstrap point estimation are prohibited.

Ten-session FHS requires that exact consecutive window and block count. The result
reports exact block count and weights, earliest/latest source block,
effective 99% VaR and 97.5% ES tail mass including fractional probability mass, and
distinct tail clusters. At 1,241 blocks the 99% tail has 12.41 blocks of probability
and the 97.5% ES tail has 31.025. Under the accepted weighted algorithms, 99% VaR is
the 13th-worst loss and 97.5% ES consumes the 31 worst losses plus 2.5% of the
32nd-worst loss. Those sparse-tail limitations remain visible and unrounded.

### Accepted direct Historical Simulation ten-session control

`DIRECT_HISTORICAL_10D_CONTROL` is a mandatory, separately identified challenger. It
uses the same consecutive 1,250-session window and enumerates its 1,241 chronological,
overlapping, non-circular ten-session blocks from the aligned observed log-return
matrix, sums each factor's ten returns, applies the
terminal total-return relative to the same frozen notional allocation, and gives each
valid block equal weight. Missing/excluded sessions invalidate crossing blocks. The
control uses no volatility filter, recursion, resampling, RNG, drift, square-root
scaling, circular wrap, or within-horizon rebalancing.

The control uses the same consecutive 1,250-row window and aligned session set as
ten-session FHS so their dispersion is not a window artifact.

It receives the same ten-session 99% VaR and matching 97.5% VaR/ES outputs and
backtest schedule as deterministic FHS. The dashboard shows both methods and their
dispersion; it neither averages them nor silently substitutes/promotes either. This
control has a retail method/profile identity distinct from the withdrawn DR-08
`MANAGEMENT_HS_10D_99` proposal.

Both ten-session methods are scored only against
`STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION`. The accepted primary
one-session D025 HPL ledger remains separate.

### Accepted risk grid and identity

The accepted one-session grid remains VaR at 95%, 97.5%, and 99% and ES at 97.5% and
99%. The accepted ten-session grid is required for deterministic FHS and
`DIRECT_HISTORICAL_10D_CONTROL`:

- public 99% VaR;
- public 97.5% ES; and
- stored 97.5% VaR, which supplies the matching VaR/ES pair for FZ0 and Z1/Z2 joint
  evaluation.

Every unsupported model/horizon pair is `NOT_APPLICABLE`; no value is manufactured by
scaling. FHS moves to semantic major version 2, whose identity includes horizon,
row/block enumeration, residual order, conditional-variance recursion, and tail
policy. Exact enumeration/count/order/weight/tail-cluster evidence replaces FHS Monte
Carlo precision and replications. Under D117/ADR-0009, Student-t is semantic-major-2
analytical delta-t with deterministic formula/Euler evidence and no RNG, scenario, or
precision contract. Normal-MC alone retains the market-model RNG/replicated-precision
contract.

These ten-session outputs are retail internal-management measures, not the withdrawn
DR-08 `MANAGEMENT_HS_10D_99` proposal, OSFI metrics, or regulatory capital. If
ten-session history or either required method is unavailable
while one-session contracts pass, one-session detail may survive only in a sealed
`PARTIAL` result with the reason visible; the dashboard cannot show a successful
headline or completion badge. The inverse is not allowed.

### Accepted common walk-forward protocol

The unaffected accepted immutable lifecycle, complete schedule ledger, future-data
exclusion, daily refit/exact cache identity, proper scores, holdout controls, and
human-governed non-automated promotion under D123 remain. In addition:

- ledgers never pool horizons, portfolio modes, `historical_mode`, `history_origin`,
  model semantic versions, or provider vintages;
- every forecast fits only information eligible at that origin;
- each horizon freezes its starting allocation through realization;
- reconstructed/static dashboard evidence cannot support production validation or
  promotion; and
- every forecast, realization, evaluation, retry, and terminal evidence object remains
  immutable and separately identified.

### Accepted ten-session overlap-aware evidence

Daily-origin ten-session outcomes overlap and are serially dependent. The pooled
overlapping ledger reports exception rate, severity, loss/VaR, predictive-boundary
evidence, quantile score, joint FZ0, and Z1/Z2 series, but it emits no iid exact or
Clopper–Pearson interval, iid Kupiec/Christoffersen p-value, or regulatory traffic-light
label.

`OVERLAP_AWARE_SEGMENTED_STATIONARY_BOOTSTRAP_10D_V1` supplies pooled exception-rate,
score, and diagnostic intervals by resampling complete same-origin vectors. It
partitions contiguous eligible-origin segments, independently resamples each to its
original length, permits wrap only within a segment, and excludes segments shorter
than ten from inference with explicit counts. `complete_origin_count` counts every
complete forecast/realization vector. `inferential_origin_count` is the sum of complete
observations in contiguous segments whose length is at least ten. Both counts and the
short-segment exclusion count are sealed and displayed; only
`n = inferential_origin_count` controls evidence tiers and pooled dependence-aware
inference. Its expected block length is `max(10, ceil(n^(1/3)))`; sensitivity lengths are
`max(10, ceil(base / 2))` and `min(n, 2 * base)`, capped per segment. Blocks and
resampled vectors never bridge an eligibility gap. The accepted deterministic stream,
replication extension/stopping, Monte Carlo error, and complete-vector pairing rules
otherwise remain. Ten non-overlapping staggered cohorts are fixed by
`expected_schedule_index mod 10`; exact intervals and iid-style diagnostics are sensitivity-only
and permitted only
inside each cohort. Paired candidate score families and multiplicity treatment are
fixed before evaluation. There is no binary ES pass/fail result and no automated
primary-model selection.

`expected_schedule_index` is the immutable zero-based position in the full eligible
US-equity forecast-origin schedule. Missing, failed, cancelled, pending, and excluded
slots retain their position; complete rows are never compressed or renumbered after a
gap. `origin_index` is an alias for this exact field only.

The accepted ten-session evidence tiers are:

| Inferential ten-session origins (`inferential_origin_count`) | Evidence tier and limit |
|---:|---|
| fewer than 250 | `NOT_ENOUGH_EVIDENCE`; descriptive charts only |
| 250–999 | `LIMITED_EVIDENCE`; diagnostics are unstable |
| 1,000–2,499 | `DIAGNOSTIC_EVIDENCE`; dependence-aware inference allowed, no promotion |
| 2,500–4,999 | `DEEP_DIAGNOSTIC_EVIDENCE` with all ten cohorts; no promotion |
| 5,000 or more | `TARGET_DIAGNOSTIC_DEPTH`; tail scarcity and overlap warnings still apply |

Deep diagnostic evidence at 2,500 inferential origins requires roughly 3,760 eligible
sessions after the 1,250-session initial fit and final ten-session realization are
included. Security/provider history feasibility is checked before advertising an
evidence tier; a newer holding may never reach the tier in available history. All ten
schedule-preserving cohort outputs and counts must be present for
`DEEP_DIAGNOSTIC_EVIDENCE`; an empty cohort caps the result at
`DIAGNOSTIC_EVIDENCE`.

`STATIC_TARGET_WEIGHT_RESEARCH` is capped at diagnostic use for every sample size.
Prospective provider archives strengthen vintage quality only; promotion still requires
the accepted actual `HISTORICAL_SNAPSHOT_SCHEDULE`, strict point-in-time data,
action-aware HPL, locked/spent holdout, all-model gates, and independent audit.

Evidence-tier names are not calibration conclusions. User-facing calibration language
is limited to `NOT_ENOUGH_EVIDENCE`, `NO_EVIDENCE_OF_MISCALIBRATION`, `WATCH`, and
`CONCERN`. “Passed,” “safe,” “accurate,” and “proven” are prohibited. P-values remain
diagnostic evidence and never determine promotion automatically.
