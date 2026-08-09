# ADR-0001: Use a common market-model and capability-aware result contract

- Status: Accepted
- Date: 2026-07-24
- Amended: 2026-07-25 by D030, D045–D052, D074, and D075; 2026-08-08 by accepted DR-09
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

## Context

Delta-normal, historical simulation, FHS, and Student-t models generate risk differently. If each model also owns data selection, valuation, P&L, and reporting, their results will not be comparable.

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
- stochastic and deterministic methods reject incorrectly present/absent random
  streams and analytical exposure inputs;
- model output cannot contain portfolio valuation or scenario P&L.

## Reversal plan

Model adapters can translate specialized outputs into the common contract without changing downstream consumers.
