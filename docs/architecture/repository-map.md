# Repository Map

```text
equity-risk-engine/
├── AGENTS.md
├── README.md
├── pyproject.toml
├── config/
│   └── development.example.yaml
├── data/
│   ├── raw/
│   └── processed/
├── artifacts/
├── reports/
│   └── generated/
├── docs/
│   ├── definition/
│   ├── architecture/
│   ├── engineering/
│   ├── planning/
│   └── adr/
├── src/equity_risk_engine/
│   ├── domain/
│   ├── data/
│   ├── valuation/
│   ├── models/
│   ├── simulation/
│   ├── risk/
│   ├── backtesting/
│   ├── reporting/
│   └── cli/
└── tests/
    ├── unit/
    ├── integration/
    ├── statistical/
    ├── regression/
    └── fixtures/
```

## Directory policy

### `data/raw`

Local input files only. Never commit licensed or private data.

### `data/processed`

Canonical local datasets and caches. Every file must be derivable from raw input plus versioned code and configuration.

### `artifacts`

Run manifests, model states, scenario summaries, and machine-readable results. Generated and excluded from version control.

### `reports/generated`

Generated human-readable reports. Excluded from version control except deliberate golden fixtures.

### `docs/definition`

What the product means and what Release 1 promises.

### `docs/architecture`

System boundaries and public contracts.

### `docs/engineering`

How changes are planned, built, tested, reviewed, and released.

### `docs/planning`

Roadmap, backlog, and active milestone definitions.

### `docs/adr`

Architecture Decision Records for material choices and reversals.

### `tests/unit`

Small deterministic behavior tests.

### `tests/integration`

Cross-module flows and artifact reconciliation.

### `tests/statistical`

Seeded property recovery, estimator behavior, convergence, and dependence tests.

### `tests/regression`

Stable golden outputs for small reference portfolios and approved historical fixtures.
