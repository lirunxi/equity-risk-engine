# Project Charter

## Product statement

The Equity Risk Engine is a research-grade internal platform that measures and compares one-day market risk for long and short US cash-equity and ETF portfolios.

It runs multiple market models against the same immutable inputs, translates joint market scenarios into portfolio P&L, calculates VaR and Expected Shortfall, and judges model quality through leakage-free walk-forward backtesting.

## Problem

A single VaR number hides assumptions about volatility, dependence, distribution tails, numerical error, and portfolio valuation. The project must make those assumptions visible and compare credible alternative models without treating any one of them as truth.

## Target users

- primary: project owner learning quantitative risk and professional software engineering;
- secondary: quantitative-risk reviewers and portfolio managers evaluating model behavior;
- future: developers extending the model or reporting layers.

## Release 1 outcome

A user supplies an as-of date, a portfolio snapshot, and validated historical prices. The application produces:

- reconciled current portfolio value;
- scenario P&L from every enabled model;
- 95%, 97.5%, and 99% VaR;
- 97.5% and 99% Expected Shortfall;
- risk contributions and worst scenarios;
- numerical-uncertainty diagnostics;
- a walk-forward backtesting scorecard;
- JSON/Parquet outputs and an HTML report;
- complete data, model, configuration, seed, and code lineage.

## Success measures

### Correctness

- no future information enters a forecast;
- public VaR and ES conventions are consistent;
- cash-equity revaluation reconciles exactly;
- normal Monte Carlo converges to analytical delta-normal risk;
- synthetic distributions recover expected properties within declared tolerances.

### Usefulness

- a reader can explain why models disagree;
- contributions identify major positions and risk concentrations;
- backtesting distinguishes coverage, clustering, breach severity, and responsiveness;
- warnings disclose data, calibration, convergence, and numerical limitations.

### Reproducibility

- identical inputs, code, configuration, and seed reproduce identical results;
- every result carries a run manifest;
- every model decision and material change is recorded.

### Engineering quality

- automated unit, integration, statistical, and regression tests;
- typed public interfaces;
- deterministic test fixtures;
- bounded runtime and memory;
- documented fallback and failure behavior.

## Constraints

- Python 3.11 or later;
- daily close-to-close data;
- one-day horizon in Release 1;
- USD base currency;
- up to 100 positions as the initial service target;
- local execution without a GPU;
- no claim of regulatory approval.

## Non-goals

- investment recommendations or automated trading;
- formal Basel capital calculation;
- global multi-currency portfolios;
- options, futures, swaps, or volatility surfaces;
- counterparty credit risk;
- liquidity, market impact, or transaction costs;
- intraday risk;
- real-time service availability;
- dashboard development before result contracts stabilize.

## Stakeholder responsibilities

### Project owner

- confirms requirements and material model decisions;
- provides or approves representative portfolio and data fixtures;
- accepts milestone outcomes;
- decides model promotion.

### Codex

- teaches the relevant concepts;
- converts approved milestones into bounded plans;
- implements and verifies scoped work;
- maintains documentation and decision evidence;
- raises ambiguity instead of silently changing conventions.

### Independent reviewer

- reviews high-risk changes, public schemas, validation evidence, and release readiness;
- does not redefine project scope.

## Release principle

Simple verified models remain in the system after advanced models are added. They are controls and challengers, not disposable tutorials.
