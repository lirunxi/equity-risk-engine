# Conventions and Glossary

## Time

- The as-of timestamp identifies the market close and portfolio snapshot used for a forecast.
- Release 1 uses one trading-day close-to-close risk.
- All fitting observations must be available at the as-of timestamp.
- Trading calendars use the relevant US market calendar.

## Prices and returns

- Adjusted close or an equivalent total-return series is used for historical return estimation.
- Current valuation uses the approved current mark.
- Log return:

  `r[t] = log(P[t] / P[t-1])`

- Simulated future price:

  `P* = P0 * exp(r*)`

- `P*` is a synthetic total-return-equivalent scenario price. It is the value that produces the modeled total shareholder return, not a forecast of an unadjusted exchange close around a dividend or split.
- One-day drift defaults to zero unless a model configuration explicitly says otherwise.

## Portfolio valuation

- Quantity is positive for a long position and negative for a short position.
- Current value:

  `V0 = cash + sum(quantity[i] * current_price[i])`

- Scenario value:

  `V* = cash + sum(quantity[i] * simulated_price[i])`

- Release 1 USD cash is frozen and receives no one-day interest.

## Corporate actions and realized hypothetical P&L

Model estimation uses total-return-adjusted history. Actual next-day hypothetical P&L is reconstructed from unadjusted approved closes plus explicit corporate actions:

- a split changes quantity by the split ratio and does not itself create P&L;
- a cash dividend creates cash on the effective ex-dividend interval;
- quantity after a split is used for subsequent price value and per-post-action-share dividend cash;
- supported same-interval actions are applied in recorded effective order.

For one security:

```text
ending value = post-action quantity * next raw close + dividend cash
starting value = starting quantity * current raw close
hypothetical P&L = ending value - starting value
```

If required corporate-action data are missing or ambiguous, hypothetical P&L fails closed. It is not approximated from a silently revised adjusted series.

## P&L

- Internal signed P&L:

  `PnL = V* - V0`

- Gain is positive.
- Loss is negative.
- Loss variable, when used:

  `L = -PnL`

## VaR

Public VaR is reported as a non-negative loss amount:

`VaR(c) = max(0, -quantile(PnL, 1-c))`

The untruncated quantile is retained internally so unusual portfolios are not silently distorted.

## Expected Shortfall

Expected Shortfall is calculated from the worst `1-c` probability mass of the raw loss distribution, using scenario weights and a fractional boundary observation when required. It is not conditioned on publicly truncated VaR.

The engine retains:

- raw loss quantile;
- raw tail-mean loss;
- public VaR: `max(0, raw loss quantile)`;
- public ES: `max(0, raw tail-mean loss)`.

Therefore an all-profitable scenario set has zero public VaR and ES while retaining negative raw loss statistics for diagnosis. The exact weighted finite-sample algorithm and interpolation version are recorded in the run manifest.

## Scenario

One scenario is one joint return vector for every modeled risk factor at the same horizon. Revaluing the frozen portfolio under that vector produces one portfolio P&L.

## Historical Simulation

Uses aligned historical return vectors as scenarios without volatility filtering.

## Filtered Historical Simulation

Removes estimated conditional volatility from historical returns, resamples standardized same-date residual vectors, and rescales them using current conditional volatility.

## Parametric Student-t Monte Carlo

Draws new joint shocks from a fitted Student-t model, applies dependence and volatility, reconstructs returns, and revalues the portfolio.

## Hypothetical P&L

The next-day value change of the prior day’s frozen positions under actual next-day market changes. It excludes new trades and is the primary backtesting target.

## Actual P&L

Observed business P&L that may include new trades, intraday activity, fees, and other effects. It is not the primary model-isolation target.

## Run

A complete calculation identified by immutable inputs, code version, configuration, random seed, and as-of timestamp.
