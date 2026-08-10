# ADR-0007: Deterministic FHS and Ten-Session Backtesting

- Status: Accepted
- Date: 2026-08-03
- Accepted: 2026-08-08
- Design gate: Closed 2026-08-08 against confirmed baseline `b4aed678ebe3ca518fb6676eb991702894fe9047`
- Activation: Dependency prerequisites qualified; FHS/backtesting behavior awaits its bounded items; M1-001 does not activate this ADR
- Deciders: Project owner, Codex
- Related decisions: D095–D101, D106

> **Accepted D117/ADR-0009 amendment (2026-08-09):** References below to Student-t
> simulation and unchanged Student-t RNG/precision describe the accepted DR-09
> historical baseline only. Release 1 now replaces semantic-major-v1 Student-t Monte
> Carlo entirely with semantic-major-v2 `ANALYTICAL_DELTA_T`. Student-t accepts no RNG,
> scenario count, replication, or Monte Carlo precision contract and emits no scenario
> or tail artifacts. Normal-MC validation alone retains stochastic streams and the
> twenty-replication precision/convergence contract. Historical v1 Student-t artifacts
> remain readable under their original identities and are never reinterpreted as v2.
> See [ADR-0009](0009-analytical-delta-t.md).

## Context

The pre-DR-09 accepted FHS randomly resampled complete standardized residual rows and
used scenario counts, random streams, replications, and Monte Carlo precision. DR-09
requires deterministic FHS plus a ten-session 99% VaR and 97.5% ES. Ten-session
realizations from daily forecast origins overlap, so ordinary iid exception tests are
not valid on the pooled ledger.

## Decision

The owner accepts the following DR-09 boundary:

- replace accepted FHS resampling with
  `DETERMINISTIC_FILTERED_HISTORICAL_1D`, which enumerates every complete centered,
  unit-sample-variance normalized residual row once in session order and scales it by
  the current one-step conditional volatility;
- add `DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D`, which enumerates each valid
  overlapping, chronological, non-circular ten-row residual block from the latest
  1,250 consecutive eligible sessions once and recursively updates GJR/GARCH conditional
  variance through all ten steps;
- give scenarios/blocks equal empirical weight and retain exact source-session lineage;
- prohibit FHS RNG, replacement, bootstrap point estimation, requested scenario count,
  replication, circular blocks, independent factor/day selection, drift,
  square-root-of-time scaling, and within-horizon portfolio rebalancing;
- preserve the accepted deterministic GJR-GARCH/GARCH fit/fallback boundary;
- add `DIRECT_HISTORICAL_10D_CONTROL`, the equal-weight enumeration of every valid
  overlapping non-circular ten-session block of observed aligned returns, as the
  mandatory simple challenger with no filter, recursion, RNG, or scaling;
- retain one-session VaR 95/97.5/99 and ES 97.5/99, and add deterministic-FHS and
  direct-HS-control ten-session 99% VaR, 97.5% ES, and the stored matching 97.5% VaR
  needed for joint scoring;
- retain accepted D025 cash-dividend frozen-position HPL as the primary one-session
  realization under accepted retail identity `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D`,
  but evaluate both ten-session methods against the separate
  `STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION` derived from sealed
  provider adjusted-close gross relatives. The latter deliberately includes the
  provider's within-security distribution-reinvestment convention and is not HPL,
  actual performance, or promotion/regulatory evidence. These wealth processes may
  not be reconciled, pooled, or relabeled;
- move FHS to semantic major version 2 and replace Monte Carlo precision with exact
  enumeration/count/order/weight/tail-cluster evidence; and
- evaluate ten-session results in a separate overlap-aware ledger with the exact
  segmented stationary-bootstrap policy in DR-09, ten staggered non-overlapping
  sensitivity cohorts keyed by immutable uncompressed `expected_schedule_index mod
  10`, evidence tiers keyed only by `inferential_origin_count` after short-segment
  exclusion, no pooled iid tests, no ES pass/fail, and no automated promotion.

The exact equations, minimum history, tail-mass disclosures, backtesting metrics,
cohorts, and evidence tiers are normative in DR-09 and the synchronized model and P&L
contracts.

The retail ten-session methods are not a regulatory capital measure. Under accepted
DR-09/D106, DR-08's D076 and D080–D083 are withdrawn as superseded; D077–D079 and
D084–D086 remain a narrowed, separate post-Release-1 Canadian regulatory proposal.

The ADR-0003 qualified pre-M1 baseline exactly pins NumPy 2.4.6 and SciPy 1.17.1 across
the supported CPython 3.11–3.14 matrix. Those dependency prerequisites pass technical
checks and the mandatory independent audit; the dedicated qualification commit records
them. No FHS, ten-session model, result schema, backtest behavior, or application
test has been implemented; all such work remains deferred to a separately authorized
bounded milestone.

## Alternatives considered

### Seeded residual bootstrap

Rejected for FHS because it remains random and its point estimate changes with scenario
budget. At the DR-09 decision date, random simulation remained accepted for Student-t
and normal-MC validation; D117 subsequently superseded that statement for Student-t,
leaving normal-MC validation as the only Release 1 stochastic evaluation.

### Direct ten-session Historical Simulation as the only estimate

Rejected because it would not satisfy the owner's deterministic filtered-historical
requirement. It is accepted only as a visible, separately identified simple control;
the dashboard neither substitutes nor averages it into FHS.

### Square-root-of-ten scaling

Rejected because it assumes independent identically distributed returns and suppresses
volatility path dependence. It is not a production estimator in Release 1.

### Non-overlapping ten-session scenarios only

Rejected as the point estimator because the result would depend arbitrarily on start
phase and discard most history. Non-overlapping staggered cohorts are retained as
backtesting diagnostics.

## Consequences

- FHS is exactly repeatable across runs and scenario budget no longer exists.
- Extreme-tail resolution is limited by historical residual count and cluster
  dependence; the dashboard must disclose this.
- Ten-session GARCH recursion represents volatility feedback but cannot create residual
  episodes that never occurred.
- Direct ten-session HS preserves a transparent control and exposes how much filtering
  and current volatility change the answer.
- Ten-session scores target a provider-defined reinvested total-return wealth process,
  while accepted one-session promotion evidence continues to target cash-dividend D025
  HPL. The dashboard and artifacts must disclose that distinction.
- Ten-session risk becomes available only when the latest 1,250 aligned residual rows
  are consecutive eligible sessions, yielding exactly 1,241 blocks.
- FHS artifacts and model identity require a semantic-major migration; pre-v2 results
  remain readable under their original identifiers but are not directly pooled.
- Ten-session backtests need longer histories and more complex dependence-aware
  evidence than one-session tests.
- Static-target-weight dashboard evidence is diagnostic at every sample size; market
  vintage quality alone never makes it promotion-eligible under D058.

## Verification

- hand-computed residual normalization, one-step scaling, ten-step variance recursion,
  block formation, gap invalidation, terminal return, and equal-weight fixtures;
- exact scenario count/order/source lineage and worker-count determinism;
- direct-HS block/count/gap/weight/terminal-value and cross-asset row-integrity tests;
- explicit absence of FHS random-stream, replication, and requested-scenario fields;
- weighted finite VaR/ES fractional-boundary and tail-mass tests;
- regression proving normal-MC RNG/precision behavior is unchanged and Student-t v2
  rejects every RNG/scenario-count/replication/precision input;
- future-data exclusion, overlapping realization delay, immutable schedule-index
  cohort construction across gaps, complete/inferential denominator separation,
  dependence-aware bootstrap, paired scores, and evidence-tier tests;
- a multi-session dividend-before-terminal fixture with a later price move proving the
  distinct cash-HPL and reinvested-total-return values and identities; and
- independent statistical/public-contract audit.

## References

- [Tiingo EOD fields and adjustment methodology](https://www.tiingo.com/documentation/end-of-day)
- [CRSP Market Indexes methodology](https://www.crsp.org/wp-content/uploads/guides/CRSP_Market_Indexes_Methodology_Guide-December_2025.pdf)
