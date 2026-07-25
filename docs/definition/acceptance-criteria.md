# Release 1 Acceptance Criteria

## Functional

- All four Release 1 models use one common portfolio and scenario contract.
- The engine calculates VaR and ES at configured confidence levels.
- Every model produces scenario P&L or an explicit approved analytical result.
- Reports compare models on common dates and portfolios.
- Walk-forward backtesting uses frozen-position hypothetical P&L.

## Data

- No future observation can enter a forecast.
- Corporate-action and missing-data controls are exercised by tests.
- Current portfolio value reconciles to the approved input snapshot.
- Portfolio cash is explicit and remains frozen over the one-day horizon.
- Split and dividend fixtures reconcile raw-close hypothetical P&L without artificial gains or losses.
- Strict point-in-time runs exclude observations whose availability timestamp is after the forecast.
- Unsupported instruments and currencies fail explicitly.

## Statistical

- Simulated standard normals recover expected moments within declared test tolerance.
- Simulated covariance matches the target covariance within tolerance.
- Student-t shocks are standardized consistently and recover fitted tail behavior.
- FHS samples full same-date residual vectors.
- GARCH recursion is verified against hand-calculated fixtures.
- Normal Monte Carlo VaR converges to analytical delta-normal VaR.
- VaR and ES estimators pass known-distribution fixtures.
- Backtesting tests reproduce published or independently calculated fixtures.

## Reproducibility

- Same snapshot, code, configuration, and seed produce identical output.
- Identical deterministic inputs produce the same calculation ID; separate attempts remain distinguishable.
- Every run records complete lineage.
- Model configurations have stable hashes.
- Generated reports reconcile to stored result tables.

## Reliability

- Failed calibration cannot silently reuse stale parameters.
- Non-positive-definite dependence estimates follow an explicit policy.
- Missing core data fail closed.
- Approved fallback use appears in the report.

## Performance

- A 100-position, 100,000-scenario daily run completes within five minutes on the reference laptop.
- Simulation is batched and does not require storing unnecessary full price cubes.
- Walk-forward jobs are resumable without changing prior results.

## Quality

- Relevant unit, integration, statistical, and regression tests pass.
- Static checks pass.
- No unresolved critical or high-severity review findings.
- User documentation and model limitations are current.
- Independent audit recommends PASS or PASS WITH LIMITATIONS accepted by the owner.
