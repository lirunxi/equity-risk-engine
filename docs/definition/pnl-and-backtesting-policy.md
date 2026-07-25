# P&L and Backtesting Policy

## Purpose

Backtesting must judge the market-risk forecast rather than changes in trading activity.

## Primary target

The primary target is one-day frozen-position hypothetical P&L.

For forecast date `t`:

1. freeze positions and approved close marks at `t`;
2. fit using data available through `t`;
3. issue one-day risk forecasts;
4. apply market movements from `t` to `t+1` to the frozen positions;
5. record hypothetical P&L;
6. compare the loss with forecasts generated at `t`.

## Walk-forward rules

- No parameter estimate may use data after its forecast date.
- Model-selection holdout data may not be reused as ordinary training evidence.
- Cached fits and data slices must be keyed by as-of date and input hash.
- `STRICT_POINT_IN_TIME` mode requires observation availability no later than the forecast as-of timestamp.
- `RECONSTRUCTED_RESEARCH` mode permits later vintages only with mandatory labeling and cannot be presented as a strict point-in-time or production-validation test.
- Calibration frequency must be explicit.
- A failed forecast remains visible; it is not silently removed from the evaluation sample.

## Required comparisons

For each model and confidence level:

- exception indicator;
- observed and expected exception counts;
- exact binomial interval;
- Kupiec unconditional coverage;
- Christoffersen independence;
- Christoffersen conditional coverage;
- exception duration or clustering;
- breach magnitude;
- quantile loss;
- joint VaR–ES score;
- ES calibration diagnostic;
- rolling 60-day and 250-day behavior;
- regime-segmented results.

## Interpretation rules

- Passing one statistical test does not approve a model.
- A high p-value does not prove correctness.
- Zero exceptions may indicate excessive conservatism.
- A single 250-day 99% sample has limited power.
- Exception clustering is a material weakness even if the total count appears acceptable.
- Model comparisons must include numerical uncertainty and common evaluation dates.

## Missing forecasts or P&L

- Core missing P&L or forecast observations are control failures.
- Missing corporate-action data required to reconcile raw close-to-close P&L are core data failures.
- The report must state which days were excluded and why.
- Exclusions require a reason code.
- Backtest metrics must report the effective sample size.

## Model-promotion gates

A primary model must demonstrate:

1. acceptable data and calibration health;
2. acceptable coverage;
3. no material unexplained clustering;
4. acceptable tail-loss behavior;
5. stable numerical estimates;
6. reasonable responsiveness;
7. explainable risk contributions;
8. documented comparison with challengers.
