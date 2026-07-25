# Milestone 1: Deterministic Foundation

## Objective

Build the non-random core used by every future model: immutable portfolio and market snapshots, validated as-of data, returns, exact cash-equity valuation, hypothetical P&L, and run lineage.

## Why this comes first

If inputs, valuation, dates, and signs are wrong, every advanced model will produce a precise answer to the wrong problem.

## In scope

- M1-001 through M1-010 from the backlog;
- typed domain objects;
- CSV boundary fixtures;
- validation and explicit errors;
- adjusted-price log returns;
- current and scenario valuation;
- frozen-position hypothetical P&L;
- run manifest.

## Out of scope

- VaR and ES;
- covariance estimation;
- Monte Carlo;
- historical simulation;
- GARCH;
- FHS;
- Student-t;
- reports beyond small diagnostic representations.

## Acceptance evidence

1. A long/short reference portfolio reconciles exactly.
2. A hand-calculated scenario produces the expected P&L.
3. A two-date frozen-position example produces expected hypothetical P&L.
4. Future market observations are rejected by the as-of selector.
5. Missing, duplicate, stale, and non-positive prices produce expected control states.
6. Log returns match independent hand calculations.
7. Identical deterministic inputs create identical snapshot and `calculation_id` hashes while separate attempts retain distinct execution IDs.
8. No market-model dependency exists in the deterministic core.

## Recommended implementation sequence

1. M1-001 position and portfolio snapshot.
2. M1-002 market-price and snapshot.
3. M1-007 current valuation.
4. M1-008 scenario valuation.
5. M1-009 hypothetical P&L.
6. M1-003 ingestion boundary.
7. M1-004 validation.
8. M1-005 as-of selection.
9. M1-006 returns.
10. M1-010 run manifest.

This order creates early hand-verifiable behavior before file and data-pipeline complexity.

## First Codex instruction

```text
Start M1-001 only. Read AGENTS.md, the project charter, scope, conventions,
data contract, system architecture, testing strategy, and this milestone.
Teach me the domain design choices and failure modes. Then propose the exact
immutable position and portfolio snapshot interfaces, validation rules, tests,
and files to change. Do not implement until the plan is decision-complete.
```
