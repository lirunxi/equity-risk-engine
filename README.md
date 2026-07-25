# Equity Risk Engine

A research-grade, multi-model market-risk platform for long and short US cash equities and ETFs.

The first production release will calculate one-day VaR and Expected Shortfall using:

- delta-normal;
- historical simulation;
- Filtered Historical Simulation (FHS);
- parametric Student-t Monte Carlo.

Every model will use the same frozen portfolio, market-data snapshot, scenario contract, valuation engine, P&L convention, and walk-forward backtesting framework.

## Project status

**Phase 0: Definition and engineering foundation**

No statistical model is approved for implementation until the foundational conventions and contracts in `docs/definition/` and `docs/architecture/` are accepted.

## Start here

1. Read [`docs/definition/project-charter.md`](docs/definition/project-charter.md).
2. Review [`docs/definition/decision-log.md`](docs/definition/decision-log.md).
3. Read [`docs/architecture/system-architecture.md`](docs/architecture/system-architecture.md).
4. Follow [`docs/engineering/codex-playbook.md`](docs/engineering/codex-playbook.md).
5. Begin with [`docs/planning/milestone-01-foundation.md`](docs/planning/milestone-01-foundation.md).

## Intended Release 1 interface

```text
risk-engine validate-data --config config/development.yaml
risk-engine run --as-of YYYY-MM-DD --portfolio portfolio.csv
risk-engine backtest --start YYYY-MM-DD --end YYYY-MM-DD
risk-engine report --run-id RUN_ID
```

These commands are interface targets, not yet implemented.

## Repository map

See [`docs/architecture/repository-map.md`](docs/architecture/repository-map.md).

## Important limitation

This is an internal research and risk-management project. It is not, by itself, a regulator-approved internal model or investment recommendation system.
