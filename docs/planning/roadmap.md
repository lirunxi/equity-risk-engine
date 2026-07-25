# Product Roadmap

## Phase 0 — Definition pack

Status: complete when this package is accepted.

Deliverables:

- charter;
- scope;
- conventions;
- data and result contracts;
- P&L/backtesting policy;
- architecture;
- engineering workflow;
- risk and decision logs;
- roadmap and initial backlog.

## Milestone 1 — Deterministic foundation

Deliver:

- domain objects;
- input validation;
- as-of market data;
- return construction;
- exact cash-equity valuation;
- run identity and manifest.

No market models.

## Milestone 2 — Risk primitives and baselines

Deliver:

- VaR and ES estimators;
- covariance estimation and health checks;
- analytical delta-normal;
- normal Monte Carlo;
- historical simulation;
- shared scenario runner.

## Milestone 3 — Conditional-volatility foundation

Deliver:

- GARCH/GJR-GARCH abstraction;
- fitting and parameter constraints;
- residual diagnostics;
- standardized innovation tables;
- deterministic recursion tests.

## Milestone 4 — FHS

Deliver:

- joint residual-vector resampling;
- current-volatility reconstruction;
- one-day FHS scenarios;
- FHS diagnostics;
- comparison with HS.

## Milestone 5 — Parametric Student-t

Deliver:

- fitted marginal/tail parameters;
- unit-variance Student-t shocks;
- shrinkage dependence;
- joint scenario simulation;
- tail and covariance recovery tests.

## Milestone 6 — Walk-forward backtesting

Deliver:

- forecast archive;
- frozen-position hypothetical P&L;
- coverage and independence tests;
- VaR/ES scores;
- rolling and regime results;
- eligibility gates.

## Milestone 7 — Reporting and Release 1

Deliver:

- JSON and Parquet results;
- HTML report;
- model comparison;
- warning and lineage presentation;
- runtime benchmark;
- independent audit;
- Release 1 package.

## Post-Release 1

- factor model;
- dynamic dependence;
- stress and reverse stress;
- global currency support;
- multi-day horizons;
- options and volatility risk;
- dashboard.
