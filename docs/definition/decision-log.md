# Decision Log

## Accepted decisions

| ID | Decision | Rationale | Status |
|---|---|---|---|
| D001 | Build a research-grade internal risk and model-comparison platform | professional controls without claiming regulatory approval | Accepted |
| D002 | Release 1 supports long/short US cash equities and ETFs | meaningful scope without derivatives valuation risk | Accepted |
| D003 | Use USD as the Release 1 base currency | avoids premature FX architecture | Accepted |
| D004 | Use one-day close-to-close risk | cleanest first backtesting target | Accepted |
| D005 | Use log returns and zero default drift | coherent positive prices and short-horizon simplicity | Accepted |
| D006 | Report VaR at 95%, 97.5%, and 99% and ES at 97.5% and 99% | calibration and tail coverage | Accepted |
| D007 | Use frozen-position hypothetical P&L as the primary backtest target | isolates modeled market risk | Accepted |
| D008 | Begin with validated local CSV/Parquet data | decouples core correctness from provider issues | Accepted |
| D009 | Initial models are delta-normal, HS, FHS, and Student-t | independent benchmark and challenger coverage | Accepted |
| D010 | Initial output is Python package, CLI, JSON/Parquet, and HTML | reproducible core before dashboard | Accepted |
| D011 | Options, global assets, dashboards, and Basel capital are deferred | prevents scope explosion | Accepted |
| D012 | Model promotion is human-approved and evidence-based | avoids automatic p-value selection | Accepted |
| D023 | Represent Release 1 cash as portfolio-level settled USD cash | avoids inventing a pseudo-security and makes valuation complete | Accepted |
| D024 | Require observation availability and immutable data-vintage lineage | prevents revised historical data from masquerading as point-in-time evidence | Accepted |
| D025 | Reconstruct hypothetical P&L from raw closes plus explicit splits and dividends | prevents false corporate-action gains, losses, and breaches | Accepted |
| D026 | Separate deterministic calculation identity from execution-attempt identity | preserves reproducibility without hashing runtime metadata | Accepted |
| D027 | Compute ES from raw probability-tail mass and truncate only the public display | handles all-profitable and weighted-scenario edge cases coherently | Accepted |

## Decisions to finalize during architecture or implementation

| ID | Decision | Proposed default | Needed by |
|---|---|---|---|
| D013 | Historical estimation window | 1,250 trading days, configurable | baseline models |
| D014 | Minimum security history | 750 aligned observations | data foundation |
| D015 | Covariance shrinkage estimator | Ledoit-Wolf or equivalent | delta-normal |
| D016 | GARCH specification | GJR-GARCH(1,1), GARCH(1,1) fallback | FHS |
| D017 | FHS innovation centering/scaling | empirical standardized residuals with diagnostics | FHS |
| D018 | Student-t dependence | shrinkage correlation, common degrees of freedom | parametric model |
| D019 | Quantile interpolation | explicit versioned finite-sample convention | risk metrics |
| D020 | ES backtest and joint scoring implementation | select documented methods | validation |
| D021 | HTML reporting technology | static templating plus embedded charts | reporting |
| D022 | Primary model | chosen after held-out evaluation | release |

## Decision process

1. State the user outcome.
2. List realistic alternatives.
3. Compare statistical, engineering, and operational trade-offs.
4. Record the decision and consequences.
5. Add an ADR when the decision affects architecture or a public contract.
