# Market-Model Contract

## Purpose

Every market model must fit historical information and produce either joint return scenarios or an analytical result compatible with the shared risk layer.

## Conceptual interface

```python
class MarketModel:
    def fit(
        self,
        returns,
        as_of_date,
        configuration,
    ) -> FittedModel: ...

    def capability(self) -> ModelCapability: ...

    def evaluate(
        self,
        fitted_model,
        request,
        random_stream=None,
    ) -> ScenarioModelOutput | AnalyticalRiskOutput: ...

    def diagnostics(self, fitted_model) -> ModelDiagnostics: ...
```

`ModelCapability` is a discriminant with `SCENARIO` and `ANALYTICAL` values. The orchestration layer exhaustively handles the returned union:

- `ScenarioModelOutput` flows through shared valuation and risk measurement.
- `AnalyticalRiskOutput` flows directly to typed risk-result persistence and comparison and identifies unavailable scenario-only outputs.

The concrete typed protocol will be finalized in Milestone 2.

## Fit contract

Inputs:

- aligned returns available at or before the as-of date;
- stable ordered security or factor identifiers;
- validated configuration;
- optional prior approved model state.

Outputs:

- model name and semantic version;
- as-of date;
- estimation-window boundaries;
- fitted parameters;
- input snapshot hash;
- configuration hash;
- convergence status;
- parameter and residual diagnostics;
- warnings;
- approved fallback metadata if used.

## Scenario-model output contract

Each scenario batch contains:

- model ID;
- run ID;
- scenario IDs;
- ordered risk-factor IDs;
- horizon;
- simulated log-return matrix;
- optional standardized innovations;
- optional weights;
- seed or random-stream lineage;
- warning state.

Requirements:

- scenario identifiers are stable within a reproducible run;
- output contains finite values;
- asset ordering cannot be implicit;
- weights default to equal only when explicitly encoded;
- model code cannot directly value the portfolio.

## Diagnostics contract

Common fields:

- convergence;
- effective observations;
- missing or excluded observations;
- parameter-boundary warnings;
- covariance eigenvalue and conditioning status;
- residual mean and scale;
- residual autocorrelation;
- squared-residual autocorrelation;
- tail diagnostics;
- runtime.

Model-specific diagnostics are allowed but must not replace common fields.

## Model policies

### Historical Simulation

- preserves same-date vector alignment;
- reports sample length and tail observation count.

### FHS

- reports volatility-model convergence per asset;
- samples complete residual rows;
- reports standardized-residual health;
- never independently resamples asset residuals in the joint model.

### Student-t

- reports degrees of freedom;
- standardizes innovation variance consistently;
- validates the dependence matrix;
- documents parameter bounds and estimator.

### Analytical model

An analytical model returns `AnalyticalRiskOutput`, containing covariance or volatility inputs, the portfolio exposure vector, formula version, supported confidence levels, risk results, units, and diagnostics required for independent reproduction. It cannot claim scenario P&L, worst scenarios, or empirical ES unless it declares and implements a separate scenario capability.
