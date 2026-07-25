# Testing Strategy

## Test pyramid

### Unit tests

Verify:

- schemas and validation;
- return calculations;
- current and simulated valuation;
- P&L signs;
- VaR and ES estimators;
- deterministic GARCH recursion;
- covariance utilities;
- configuration parsing.

### Integration tests

Verify:

- input files to canonical snapshots;
- model scenario to portfolio P&L;
- daily risk run to stored manifest;
- walk-forward forecast to hypothetical P&L;
- result tables to HTML report.

### Statistical tests

Verify seeded properties with declared tolerances:

- normal moments and quantiles;
- target covariance recovery;
- Student-t tail and variance behavior;
- GARCH conditional-variance evolution;
- FHS row-wise residual sampling;
- Monte Carlo convergence;
- backtesting-test size and known fixtures.

Statistical tests must avoid flaky pass/fail boundaries. Use deterministic seeds, sufficiently large samples, and justified tolerances.

### Regression tests

Use small reference portfolios with committed expected summaries:

- long-only diversified portfolio;
- concentrated portfolio;
- market-neutral long/short portfolio;
- optionally a synthetic crisis fixture.

Golden artifacts must be small, inspectable, and deliberately updated.

## Required adversarial tests

- missing price;
- duplicated security/date;
- stock split not adjusted;
- stale price;
- short position;
- zero portfolio value edge case;
- all-positive scenario P&L;
- invalid confidence level;
- non-positive-definite covariance;
- GARCH non-convergence;
- Student-t degrees of freedom near the variance boundary;
- identical securities causing rank deficiency;
- future observation accidentally present;
- model output asset order mismatch;
- report generated from incompatible schema.

## Reference calculations

For critical math, maintain hand-calculated or independently generated fixtures:

- two-asset covariance;
- analytical normal portfolio VaR;
- finite-sample VaR and ES;
- one-step GARCH update;
- one FHS reconstructed return vector;
- Kupiec likelihood ratio;
- Christoffersen transition counts.

## Test markers

Planned markers:

- `unit`;
- `integration`;
- `statistical`;
- `slow`;
- `regression`.

Pull-request checks run all non-slow tests. Release checks run the full suite.

## Coverage

Coverage is supporting evidence, not the goal. Critical conventions, failure paths, leakage controls, and numerical routines require direct behavioral tests regardless of percentage.
