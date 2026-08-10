# ADR-0001: Use a common market-model and capability-aware result contract

- Status: Accepted
- Date: 2026-07-24
- Amended: 2026-07-25 by D030, D045–D052, D074, and D075; 2026-08-08 by accepted DR-09; 2026-08-09 by D117/ADR-0009
- Owners: Project owner and Codex

> **Accepted DR-09 amendment (2026-08-08):** Owner approval of D095–D101 and ADR-0007
> refines D030/D050/D056/D074/D075: FHS moves to semantic major version 2, and the
> accepted randomized `FILTERED_HISTORICAL` capability is replaced for new Release 1
> calculations by deterministic one- and ten-session capabilities
> with no FHS RNG/scenario-budget/replication contract, and Historical Simulation gains
> the separately identified deterministic `DIRECT_HISTORICAL_10D_CONTROL`. The common
> five-operation boundary, shared valuation/risk ownership, typed availability, and all
> non-FHS decisions in this ADR remain accepted and unchanged. Semantic-major-v1 artifacts remain readable
> under their original identifiers and are never reinterpreted. See
> [`design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md`](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md),
> [ADR-0007](0007-deterministic-fhs-and-ten-session-backtesting.md), and the accepted
> contract in [`model-contract.md`](../architecture/model-contract.md).

> **Accepted D117/ADR-0009 amendment (2026-08-09):** Release 1 replaces the
> semantic-major-v1 `STUDENT_T_MONTE_CARLO` scenario evaluation in full with
> semantic-major-v2 `ANALYTICAL_DELTA_T`/`ANALYTICAL_RISK`. The `STUDENT_T` family and
> `student-t` slug remain stable, as do the zero-location covariance-matched
> multivariate-t fit, one common fitted `nu`, and no-fallback calibration policy. The
> v2 evaluation consumes valuation-produced signed dollar exposures and returns
> closed-form VaR, ES, and signed analytical Euler VaR/ES contributions. Random
> streams, seeds, scenario counts, replications, Monte Carlo precision, scenario rows,
> tail scenarios, scenario weights, and scenario contributions are prohibited or
> `NOT_APPLICABLE` for this method. Normal-MC validation is now the only Release 1
> stochastic evaluation. Semantic-major-v1 Student-t MC identities and artifacts
> remain readable historical values and are never pooled with or reinterpreted as v2.
> See [ADR-0009](0009-analytical-delta-t.md).

## Context

Delta-normal, historical simulation, FHS, and Student-t models generate risk differently.
Delta-normal and Student-t are analytical in the current Release 1 contract; Historical
Simulation and FHS emit finite scenario distributions; normal-MC remains a validation
capability. If each model also owns data selection, valuation, P&L, and reporting,
their results will not be comparable.

## Decision drivers

- comparability;
- testability;
- extensibility;
- independent validation;
- prevention of hidden convention drift.

## Options considered

### Independent end-to-end model pipelines

Easy initially, but duplicates valuation and reporting and encourages inconsistent definitions.

### Shared fit and capability-aware result contract

Requires more foundation work but centralizes valuation, P&L, risk measures, and lineage.

## Decision

All market models conform to the closed, typed five-operation protocol in
`docs/architecture/model-contract.md`: descriptor, capabilities, fit, evaluate, and
diagnostics. They generate joint market returns or a typed analytical risk result.
They do not select source data, derive marks, value portfolios, calculate scenario P&L,
persist results, or render reports.

Release 1 has four closed model families and five closed evaluation combinations.
Configured candidates use collision-resistant content-addressed `model_id` values;
fits use distinct `fitted_model_id` values; calculations and attempts remain distinct.
Expected validation/calibration failures are typed outcomes rather than empty results
or exceptions.

Every enabled model evaluation produces a common typed risk summary.
Capability-dependent outputs distinguish `AVAILABLE`, `NOT_APPLICABLE`,
`NOT_REQUESTED`, and `FAILED`; missing fields are not used to hide a business state.
Normal Monte Carlo is a scenario-capable validation method within the delta-normal
family, not a fifth model family or a separate promotion candidate.

The current `STUDENT_T` family is an independent promotion candidate with registered
slug `student-t`, semantic major 2, evaluation method `ANALYTICAL_DELTA_T`, and output
discriminant `ANALYTICAL_RISK`. It receives the same valuation-owned analytical
exposure shape as delta-normal. It does not receive or emit a stochastic stream or
scenario contract. Its raw analytical loss is linear, `L = -xᵀr`; public VaR and ES
are `max(0, raw)`, while contributions remain signed and reconcile to raw risk.

Analytical exposure is created by valuation. Scenario model output contains only joint
market returns, weights, identifiers, and lineage; shared valuation and risk layers
produce P&L, VaR, ES, and contributions. The architecture contract is normative for
the exact requests, outcomes, identities, algorithms, and capability matrix.

## Consequences

### Positive

- comparable model output;
- common backtesting;
- simpler challenger addition;
- centralized sign and quantile conventions.
- explicit distinction between unsupported, unrequested, and failed outputs.

### Negative or limiting

- a stable protocol and algorithm/version identifiers must be maintained before model
  implementation;
- model-specific information needs extensible diagnostics.

## Verification

- one reference portfolio runs through every enabled model;
- result tables share one capability-aware schema;
- all four availability states remain distinguishable in stored results and reports;
- normal Monte Carlo convergence evidence is retained without appearing as a fifth
  model family;
- valuation and risk layers contain no model-specific branches beyond typed capabilities.
- duplicate `(model_id, evaluation_method)` results fail validation;
- normal-MC rejects an absent random stream, while every deterministic/analytical
  method rejects a present random stream; delta-normal and analytical delta-t require
  their valuation-owned analytical exposure inputs and other methods reject them;
- analytical delta-t rejects RNG, scenario-count, replication, and Monte Carlo
  precision inputs and emits no scenario/tail/weight outputs;
- analytical delta-t signed Euler VaR/ES contributions reconcile to raw portfolio
  risk and cash contributes zero;
- semantic-major-v1 Student-t MC artifacts remain readable only under their original
  identities and are never pooled with or reinterpreted as semantic-major-v2 results;
- model output cannot contain portfolio valuation or scenario P&L.

## Reversal plan

Model adapters can translate specialized outputs into the common contract without changing downstream consumers.
