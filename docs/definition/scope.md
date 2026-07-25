# Release 1 Scope

## Supported positions

- long and short US-listed common equities;
- long and short US-listed ETFs;
- index exposures represented by a directly priced index or ETF;
- USD cash.

## Supported portfolio behavior

- arbitrary quantities and weights;
- daily immutable position snapshots;
- frozen positions over the one-day risk horizon;
- exact cash-equity revaluation from simulated prices.

## Supported risk models

1. Delta-normal benchmark with a positive-definite covariance estimate.
2. Plain historical simulation using aligned return vectors.
3. FHS using conditional-volatility filtering and joint residual-vector resampling.
4. Parametric Student-t Monte Carlo.

An advanced factor challenger is planned after Release 1 foundations are accepted.

## Supported risk outputs

- VaR: 95%, 97.5%, and 99%;
- Expected Shortfall: 97.5% and 99%;
- scenario P&L;
- position and grouped contributions where mathematically supported;
- tail scenarios;
- model dispersion;
- Monte Carlo uncertainty;
- backtesting and model diagnostics.

## Deferred

- derivatives;
- multiple base currencies;
- international trading calendars;
- intraday observations;
- liquidity horizons beyond one day;
- dynamic trading within scenarios;
- regulatory capital;
- automated limit enforcement;
- live order or execution integration.

## Scope-change rule

A deferred capability enters scope only after:

1. its user outcome is stated;
2. new assumptions and risks are recorded;
3. architecture and validation changes are identified;
4. acceptance criteria are approved;
5. the current milestone remains recoverable.
