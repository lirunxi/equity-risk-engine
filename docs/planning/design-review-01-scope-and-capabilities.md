# Design Review 01: Scope and Model Capabilities

- Status: Accepted
- Owner approval: Accepted 2026-07-25
- Design-finalization items: DF-001, DF-002, DF-003
- Accepted decision records: D028, D029, D030
- Current implementation state: M1-001/M1-002 complete; public schemas and M1-003+
  are not started
- Design gate: Closed by `4c5e47693f6482d781bb1bbb23886044d5606b65`
- Confirmed design baseline: `b4aed678ebe3ca518fb6676eb991702894fe9047`

> **Historical record and accepted Release 1 overlay:** This file preserves the
> owner-accepted 2026-07-25 decisions. Owner-accepted DR-09/D087–D107 (2026-08-08)
> does not rewrite that history. The ordinary retail path is long-only ticker/weight
> intent, FHS uses deterministic one- and ten-session capabilities, a distinct
> direct-HS ten-session control is mandatory, and FHS Monte Carlo precision is
> `NOT_APPLICABLE`; the research CLI and unaffected capability controls remain.
> Pre-M1 dependency qualification passes its technical checks and mandatory
> independent audit; qualification commit `15c96cc4388564868fe15abee900616dc870b490`
> records it. M1-001 implements shared domain primitives and M1-002 adds only shared
> internal vocabulary/status policy; capability/model work in this review remains
> unstarted.

> **Accepted D117/ADR-0009 post-gate amendment (2026-08-09):** This historical review
> originally accepted Student-t Monte Carlo. D117 replaces that evaluation in full for
> current Release 1 calculations with semantic-major-v2 analytical delta-t while
> preserving family `STUDENT_T`, slug `student-t`, its covariance-matched multivariate-t
> fit, one common fitted `nu`, no calibration fallback, and independent-promotion status.
> The current capability is `ANALYTICAL_DELTA_T`/`ANALYTICAL_RISK`: RNG, scenario count,
> replication, Monte Carlo precision, scenarios, weights, and scenario-tail outputs are
> prohibited or `NOT_APPLICABLE`; signed analytical Euler VaR/ES contributions are
> required and cash contributes zero. Normal-MC validation alone remains stochastic.
> Historical semantic-major-v1 Student-t MC artifacts remain readable under their
> original identities and are never pooled with or reinterpreted as v2. See
> [ADR-0009](../adr/0009-analytical-delta-t.md).

## Review outcome

This accepted package resolves:

1. whether directly priced index positions belong in Release 1;
2. whether normal Monte Carlo is a fifth model or a validation capability;
3. which outputs each model capability must provide and how unavailable outputs appear.

These decisions are grouped because the supported instrument and model capabilities
determine the public result contract.

## Decision 1: Release 1 index exposure

### Conflict resolved by D028

The accepted project scope and position schema support long and short US equities and
ETFs. The scope document also permits an index exposure represented by a directly
priced index or ETF, but the position contract has no `INDEX` instrument type.

A directly priced index is not normally a cash instrument that can be held in a signed
share quantity. Supporting one would require a unit, multiplier, valuation, data, and
corporate-action policy distinct from the accepted cash-equity design.

### Options

#### Option A — Equity and ETF positions only

Index exposure is represented through a supported ETF. A market index may be used later
as an explanatory factor or benchmark, but it is not a Release 1 portfolio position.

Benefits:

- matches accepted decision D002 and the existing position schema;
- preserves exact cash-equity valuation;
- avoids inventing tradeable units for a non-tradeable index;
- needs no new instrument or corporate-action contract.

Limitation:

- a user cannot enter a direct index level as a portfolio position.

#### Option B — Add a directly priced `INDEX` position

Benefits:

- permits synthetic portfolios expressed directly in index units.

Costs and risks:

- expands accepted instrument scope;
- requires an `INDEX` enum, unit/multiplier contract, valuation semantics, data rules,
  contribution policy, and explicit non-tradeable-position labeling;
- weakens the promise of exact cash-equity revaluation.

#### Option C — Add a generic priced exposure

Benefits:

- flexible future abstraction.

Costs and risks:

- prematurely generalizes the domain;
- risks becoming an unvalidated path for unsupported instruments;
- conflicts with the Release 1 scope-control principle.

### Recommendation

Accept **Option A**.

Accepted D028:

> Release 1 portfolio positions are limited to long and short US-listed common
> equities and ETFs plus portfolio-level settled USD cash. Index exposure must be
> represented by a supported ETF. Direct index levels may be benchmarks or future
> model factors but are not Release 1 positions.

### Contract synchronization and future evidence

- [x] Remove “directly priced index” from `definition/scope.md`.
- [x] Clarify benchmark/index-factor use as non-position metadata.
- [x] Retain `EQUITY` and `ETF` as the complete Release 1 instrument enum.
- [x] Update the decision log and offline design reference.
- [ ] Add an explicit unsupported-`INDEX` adversarial fixture after application tests
  are authorized.

## Decision 2: Role of normal Monte Carlo

### Conflict resolved by D029

Release 1 names four model families:

1. delta-normal;
2. Historical Simulation;
3. FHS;
4. parametric Student-t.

Milestone 2 also requires normal Monte Carlo and its convergence to analytical
delta-normal VaR. Without clarification, normal Monte Carlo can be interpreted as a
fifth promoted model.

### Options

#### Option A — Fifth Release 1 model

Benefits:

- independent production result row;
- exposes simulation uncertainty for normal shocks.

Costs and risks:

- duplicates the delta-normal distributional assumption;
- changes the accepted four-model scope;
- complicates promotion and comparison without adding a distinct market hypothesis.

#### Option B — Delta-normal validation capability

Normal Monte Carlo uses the common scenario runner to simulate the same normal
distribution as analytical delta-normal. It is available in validation and diagnostic
runs, proves convergence, and exercises the scenario path, but it is not a fifth model
family or an independent promotion candidate.

Benefits:

- satisfies the convergence acceptance criterion;
- validates RNG, batching, covariance, valuation, and risk estimators end to end;
- preserves the accepted four-model comparison;
- provides Monte Carlo precision evidence without duplicating model governance.

Limitation:

- it is not normally displayed as a separate model in the primary scorecard.

#### Option C — Test-only utility

Benefits:

- smallest public surface.

Costs and risks:

- cannot provide retained calculation/attempt lineage or diagnostic artifacts for
  convergence;
- exercises less of the real scenario infrastructure;
- makes independent review harder.

### Recommendation

Accept **Option B**.

Accepted D029:

> Normal Monte Carlo is a scenario-capable validation mode within the delta-normal
> model family. It is not a fifth Release 1 model or an independent promotion
> candidate. It must use the production scenario, valuation, risk, seed, batching,
> lineage, and result contracts and must demonstrate convergence to the analytical
> delta-normal result within an approved tolerance.

### Identity and reporting

Recommended identifiers:

- `model_family = DELTA_NORMAL`;
- `evaluation_method = ANALYTICAL` for the primary benchmark;
- `evaluation_method = NORMAL_MONTE_CARLO_VALIDATION` for convergence evidence.

The validation result:

- receives its own calculation and attempt identity;
- is stored as reproducible evidence;
- appears in a validation/convergence section;
- is excluded from the four-family primary-model comparison and promotion gates.

## Decision 3: Model-output capability matrix

### Conflict resolved by D030

Before D030, the product charter promised scenario P&L from every enabled model, while
the accepted architecture permitted an analytical delta-normal result that could not
claim scenario P&L or worst scenarios unless it separately implemented a scenario
capability.

The public result must distinguish a valid unavailable output from a failed or omitted
calculation.

### Options

#### Option A — Force every model to generate scenarios

Benefits:

- uniform result rows.

Costs and risks:

- makes the analytical benchmark unnecessarily stochastic;
- hides the value of a closed-form control;
- introduces Monte Carlo noise into an otherwise exact result.

#### Option B — Capability-aware typed availability

Every evaluation declares its capability. Common risk summaries remain comparable,
while scenario-only fields explicitly report that they are unavailable for an
analytical evaluation.

Benefits:

- matches ADR-0001 and the existing model contract;
- preserves analytical precision;
- prevents null or empty data from hiding a failure;
- supports future capabilities without model-specific downstream branches.

Cost:

- requires a small typed availability envelope in public result schemas.

#### Option C — Omit unsupported fields

Benefits:

- small payloads.

Costs and risks:

- consumers cannot distinguish unsupported, unrequested, failed, and schema-mismatch
  cases;
- reports can silently hide missing results.

### Recommendation

Accept **Option B**.

Accepted D030:

> Release 1 outputs are capability-aware. Every enabled model family produces a common
> typed risk summary. Scenario-capable evaluations additionally produce scenario P&L
> and scenario-derived outputs. Analytical evaluations identify scenario-only outputs
> as unavailable by capability; they do not emit empty arrays, fabricated scenarios,
> or silent nulls.

### Accepted availability envelope

Every optional or capability-dependent result uses one of these states:

| State | Meaning | Required accompanying data |
|---|---|---|
| `AVAILABLE` | Requested calculation completed successfully | typed value and lineage |
| `NOT_APPLICABLE` | The evaluation capability cannot meaningfully produce it | stable reason code |
| `NOT_REQUESTED` | Capability exists but the request disabled it | request/configuration reference |
| `FAILED` | It was requested but did not complete | stable error code and diagnostic reference |

An absent field remains a schema-evolution concept and must not be used to encode one of
these business states.

### Current Release 1 capability matrix (D117 amended)

| Output | Delta-normal analytical | Normal MC validation | Historical Simulation | FHS | Analytical delta-t |
|---|---|---|---|---|---|
| Current portfolio value | Required, shared | Required, shared | Required, shared | Required, shared | Required, shared |
| VaR at 95%, 97.5%, 99% | Required | Required for convergence | Required | Required | Required |
| ES at 97.5%, 99% | Required analytical formula | Required for convergence | Required | Required | Required |
| Raw quantile and tail statistic | Required | Required | Required | Required | Required |
| Scenario P&L | `NOT_APPLICABLE` | Required | Required | Required | `NOT_APPLICABLE` |
| Explicit scenario weights | `NOT_APPLICABLE` | Required equal weights | Required equal weights | Required | `NOT_APPLICABLE` |
| Worst/tail scenarios | `NOT_APPLICABLE` | Validation evidence | Required | Required | `NOT_APPLICABLE` |
| Position/group contributions | Signed analytical Euler VaR/ES | Validation evidence | Scenario-tail ES | Scenario-tail ES | Signed analytical Euler VaR/ES |
| Monte Carlo uncertainty | `NOT_APPLICABLE` | Required | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` |
| Sample/tail-count diagnostics | Analytical diagnostics | Required | Required | Required | Analytical fit/formula diagnostics; tail count `NOT_APPLICABLE` |
| Backtesting forecast | Required | Not an independent forecast family | Required | Required | Required |
| Model-promotion eligibility | Challenger/control family | Not eligible separately | Challenger/control family | Challenger/control family | Challenger/control family |

For analytical delta-t, scenario rows, weights, empirical tails, scenario contributions,
and Monte Carlo precision are unavailable by capability, not failed or empty. Its
closed-form formulas and Euler algorithm are fixed by D117/ADR-0009. Normal-MC is the
only current consumer of the Monte Carlo interval estimator.

### Contract synchronization and future evidence

- [x] Change the charter promise to common risk summaries plus scenario P&L from
  scenario-capable evaluations.
- [x] Change acceptance wording to a common model-capability and result contract.
- [x] Add the availability envelope to the model and result contracts.
- [x] Update ADR-0001, the decision log, risk register R12, and the offline design
  reference.
- [ ] Add capability/status fields to model results and reports after implementation
  is authorized.
- [ ] Add report regression tests that distinguish all four availability states after
  implementation is authorized.

## Verification required by these decisions

After implementation is later authorized:

- an `INDEX` position must fail with a stable unsupported-instrument error;
- all equity and ETF fixtures must continue to use exact shared valuation;
- normal Monte Carlo must converge to analytical delta-normal VaR and ES within
  approved statistical tolerances;
- the same seed and inputs must reproduce validation scenarios and results;
- analytical delta-normal must produce no fabricated scenario records;
- analytical delta-t must produce no scenario, tail, weight, RNG, replication, or
  Monte Carlo-precision records and must reconcile its signed Euler VaR/ES
  contributions to raw portfolio risk with zero cash contribution;
- semantic-major-v1 Student-t MC results must remain readable only under their original
  identities and must never pool with or be reinterpreted as semantic-major-v2
  analytical delta-t;
- report and result fixtures must distinguish `NOT_APPLICABLE`, `NOT_REQUESTED`, and
  `FAILED`;
- the four-family comparison must not count normal MC validation as a fifth model.

## Consequences and reversal

These accepted decisions preserve the accepted Release 1 boundary and require no
application migration because implementation has not begun.

If direct index positions are later needed, they enter through the scope-change process
with a dedicated instrument and valuation ADR. If normal Monte Carlo later demonstrates
a distinct user outcome, it can be promoted through a separate decision without
changing the delta-normal family’s existing analytical result.

## Owner acceptance

On 2026-07-25, the project owner explicitly responded:

> Approve DR-01 as recommended.

D028, D029, and D030 are accepted. At that historical review point, this acceptance did
not open the design-finalization gate or authorize application implementation. The gate
was later closed on 2026-08-08 by
`4c5e47693f6482d781bb1bbb23886044d5606b65`; pre-M1 dependency qualification now
passes its technical checks and mandatory independent audit, and the dedicated commit
records the package. M1-001 implements shared domain primitives and M1-002 adds only
shared internal vocabulary/status policy; capability/model work remains unstarted.
