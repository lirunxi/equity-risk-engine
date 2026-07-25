# ADR-0001: Use a common market-model and scenario contract

- Status: Accepted
- Date: 2026-07-24
- Owners: Project owner and Codex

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

### Shared fit and scenario contract

Requires more foundation work but centralizes valuation, P&L, risk measures, and lineage.

## Decision

All market models will conform to one fit, simulate, and diagnostics contract. They generate joint market returns or a typed analytical result. They do not value portfolios.

## Consequences

### Positive

- comparable model output;
- common backtesting;
- simpler challenger addition;
- centralized sign and quantile conventions.

### Negative or limiting

- interfaces must be designed before advanced models;
- model-specific information needs extensible diagnostics.

## Verification

- one reference portfolio runs through every enabled model;
- result tables share one schema;
- valuation and risk layers contain no model-specific branches beyond typed capabilities.

## Reversal plan

Model adapters can translate specialized outputs into the common contract without changing downstream consumers.
