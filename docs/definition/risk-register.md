# Risk Register

| ID | Risk | Likelihood | Impact | Mitigation | Evidence |
|---|---|---:|---:|---|---|
| R01 | Look-ahead bias | Medium | Critical | as-of data APIs, walk-forward tests, immutable snapshots | leakage test suite |
| R02 | Corporate-action error | Medium | High | adjusted-return controls, outlier review, source lineage | split fixture |
| R03 | Incorrect P&L sign or quantile | Medium | Critical | centralized conventions, hand fixtures | risk-metric unit tests |
| R04 | FHS destroys dependence | Medium | High | sample full residual rows, dependence test | FHS statistical test |
| R05 | Covariance is singular or unstable | High | High | shrinkage, eigenvalue checks, factor extension | matrix-health report |
| R06 | GARCH fails or overfits | Medium | High | constraints, diagnostics, explicit fallback | calibration report |
| R07 | Student-t variance mishandled | Medium | High | unit-variance standardization, recovery tests | simulation fixture |
| R08 | Monte Carlo noise masks differences | High | Medium | convergence checks, uncertainty intervals | MC precision report |
| R09 | Backtest has weak statistical power | High | Medium | multiple levels, long samples, scoring and severity | backtest limitations |
| R10 | Model selection overfits holdout | Medium | High | predefined candidates, holdout governance | decision log |
| R11 | Scope expands before foundation is stable | High | High | gated roadmap and non-goals | milestone acceptance |
| R12 | Reports hide failures | Medium | High | typed warning severity, fail-closed controls | report regression tests |
| R13 | Data licensing prevents reproducibility | Medium | Medium | local fixtures, provider interface, no raw commits | fixture policy |
| R14 | Advanced model becomes unexplainable | Medium | Medium | benchmarks, attribution, challenger policy | model inventory |
| R15 | Regulatory language is overstated | Low | High | explicit non-regulatory status | documentation review |

## Review cadence

- Review at every milestone boundary.
- Add newly discovered risks immediately.
- A critical risk without an accepted mitigation blocks release.
- Closed risks remain in history with closure evidence.
