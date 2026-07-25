# Initial Backlog

## Milestone 1 — Deterministic foundation

| ID | Work item | Depends on | Verification |
|---|---|---|---|
| M1-001 | Immutable position and portfolio snapshot | data contract | unit fixtures |
| M1-002 | Market-price and market-snapshot objects | M1-001 | schema tests |
| M1-003 | CSV ingestion boundary | M1-001, M1-002 | malformed-file tests |
| M1-004 | Data-quality validation and severity | M1-002 | adversarial fixtures |
| M1-005 | As-of data selection | M1-002 | future-leakage test |
| M1-006 | Log-return construction | M1-004, M1-005 | hand calculations |
| M1-007 | Current portfolio valuation | M1-001, M1-002 | reconciliation fixture |
| M1-008 | Scenario cash-equity valuation | M1-007 | long/short fixture |
| M1-009 | Frozen-position hypothetical P&L | M1-008 | two-date fixture |
| M1-010 | Run ID and manifest | all prior | reproducibility test |

## Milestone 2 — Baselines

| ID | Work item | Verification |
|---|---|---|
| M2-001 | VaR finite-sample convention | known quantile fixtures |
| M2-002 | Expected Shortfall estimator | known tail fixtures |
| M2-003 | Covariance and matrix-health service | two-asset fixture |
| M2-004 | Delta-normal analytical model | hand calculation |
| M2-005 | Random-stream service | reproducibility |
| M2-006 | Batched normal scenarios | moment/covariance recovery |
| M2-007 | Historical simulation | aligned-vector fixture |
| M2-008 | Normal MC versus analytical convergence | statistical tolerance |

## Milestones 3–7

Detailed work items are created only after the preceding milestone is accepted. This avoids pretending that later tasks are decision-complete before foundational interfaces exist.

## Priority rule

1. correctness and leakage controls;
2. reproducibility and lineage;
3. baseline models;
4. advanced statistics;
5. performance;
6. presentation enhancements.
