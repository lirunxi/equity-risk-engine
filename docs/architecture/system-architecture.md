# System Architecture

## Architectural objective

Separate market uncertainty from deterministic valuation and keep every model behind common contracts.

## Logical flow

```text
External portfolio and market files
                 |
          ingestion adapters
                 |
         validation and lineage
                 |
       immutable canonical tables
                 |
         as-of data selection
                 |
     returns and feature construction
                 |
        market-model fit registry
                 |
     +-----------+-----------+-----------+-----------+
     |           |           |           |           |
 delta-normal    HS         FHS      Student-t    future models
     |           |           |           |           |
     +-------- discriminated scenario/analytical result contract --------+
                                 |
             +-------------------+------------------+
             |                                      |
       scenario output                       analytical output
             |                                      |
       valuation engine                    typed risk result
             |                                      |
       scenario portfolio P&L                         |
             +-------------------+------------------+
                                 |
                  risk measures and contributions
                                 |
                    forecast/result persistence
                                 |
              backtesting, comparison, and reporting
```

## Modules

### `domain`

Owns immutable business objects and identifiers:

- portfolio and position snapshot;
- market snapshot;
- scenario metadata;
- run identity;
- model identity;
- warning and control status.

It must not depend on statistical-model implementations.

### `data`

Owns:

- ingestion;
- canonical schemas;
- as-of selection;
- price and corporate-action validation;
- return construction;
- snapshot hashes;
- provider adapters.

### `valuation`

Owns:

- current cash-equity valuation;
- simulated-price valuation;
- frozen-position hypothetical P&L;
- portfolio reconciliation.

It receives market states. It does not generate them.

### `models`

Owns:

- market-model implementations;
- fitting;
- parameter validation;
- model diagnostics;
- model-specific scenario generation.

Every implementation conforms to the common contract.

### `simulation`

Owns:

- random-number generators;
- seed management;
- batch execution;
- scenario IDs;
- Monte Carlo convergence and uncertainty;
- common random-number coordination where appropriate.

### `risk`

Owns:

- VaR;
- Expected Shortfall;
- contributions;
- tail extraction;
- model dispersion;
- risk-measure conventions.

### `backtesting`

Owns:

- walk-forward orchestration;
- hypothetical P&L comparison;
- exception tests;
- scores;
- rolling and regime diagnostics;
- model eligibility results.

### `reporting`

Owns:

- JSON run summary;
- Parquet result tables;
- HTML report;
- warning presentation;
- report reconciliation.

### `cli`

Owns user commands and configuration loading. It contains no statistical logic.

## Dependency direction

```text
cli/reporting/backtesting
          |
risk/simulation/models/valuation
          |
       domain/data
```

Lower layers must not import higher layers.

## Runtime boundaries

### Daily risk run

1. resolve immutable portfolio and data snapshots;
2. validate and reconcile;
3. fit or load approved as-of model states;
4. generate analytical or simulated results;
5. revalue scenario-capable results;
6. calculate risk;
7. persist results and manifest;
8. generate report.

### Walk-forward backtest

1. enumerate forecast dates;
2. execute the daily-run core with strict as-of data;
3. obtain next-day hypothetical P&L;
4. append immutable forecast record;
5. calculate evaluation diagnostics over completed forecasts.

## Failure strategy

- Core data error: fail run.
- Unsupported instrument: fail run.
- Portfolio reconciliation error: fail run.
- Model calibration failure: model fails; entire run policy is configurable.
- Invalid dependence matrix: use only an explicitly approved repair or fallback.
- Report failure: preserve calculation artifacts and mark run incomplete.
- Warning: continue only if the result remains interpretable.

No failure may silently substitute stale parameters or another model.

## Scalability path

Release 1 targets 100 positions. Future scale comes through:

- factor compression;
- batched scenarios;
- columnar storage;
- avoidance of full scenario price cubes when only P&L is needed;
- cached immutable fits;
- parallel model execution after deterministic correctness is established.
