# M1-004: Quantity-Portfolio Source Boundary

- Status: **LOCALLY COMPLETE — seven focused tests and changed-file quality checks pass;
  retained for the single M1 close suite, audit, and checkpoint**
- Governing decisions: D031–D033, D058, D088–D089, D109
- Dependency: locally complete M1-003 package

## Outcome

Implement the retained immutable quantity-snapshot source boundary used by the
secondary research path. It preserves exact long, short, settled-USD-cash, price,
classification, and header meaning while proving that quantity evidence cannot be
pooled with the retail amount/weight path.

## Bounded implementation

`domain/quantity_portfolio.py` owns internal immutable `QuantityPosition` and
`QuantityPortfolioSource` values plus a pure source-to-`PortfolioMode` compatibility
guard. Required position/header fields follow the accepted data contract. Source
decimals remain exact, IDs use the M1-001 identifier rules, tickers are descriptive
uppercase metadata, and the as-of instant must equal the qualified calendar's official
session close.

The compatibility guard accepts a quantity source only for
`HISTORICAL_SNAPSHOT_SCHEDULE` or `STATIC_QUANTITY_RESEARCH`; it accepts an M1-003
retail intent only for `STATIC_TARGET_WEIGHT_RESEARCH`. Portfolio mode remains outside
snapshot business identity.

## Validation and failure order

Header ID/time/currency/cash/source validate first, followed by the finite position
collection, exact row type/header equality, duplicate stable security IDs, and the
empty-zero-cash rule. Position construction validates repeated IDs/time, ticker,
instrument type, nonzero quantity, USD currency, positive price, sector, and US
country. Failures use item-local stable `FailureCode` values and never aggregate,
drop, normalize, or convert a row.

A nonzero cash-only source is valid but `require_market_risk_factors()` fails with the
accepted `PORTFOLIO_NO_MARKET_RISK_FACTORS` code. `UNKNOWN` sector remains valid.

## Deliberate exclusions

M1-004 does not mint the final `PortfolioSnapshot` schema or ID; M1-006 owns that
contract. It adds no provider resolution, market snapshot, source-vintage selection,
raw-close reconciliation, valuation, HPL, schedule selection, executable public
schema, API, CLI, or browser behavior. It never converts retail weights into claimed
quantities.

## Focused evidence

The shareable fixture covers long equity, short ETF, signed cash, cash-only, duplicate
and zero quantities, header mismatch, unsupported type/currency/country, invalid time,
and the complete source/mode compatibility matrix. Focused tests prove immutability,
exact decimals, no silent aggregation, cash-only capability behavior, official-close
validation, defensive collections, and separation from retail static-target-weight
semantics. D109 defers the full suite, audit, and checkpoint to M1 close.

Test-first collection failed with the expected missing-module error before the source
module existed. The completed focused suite passes all seven tests; changed Python
files pass Ruff lint/format and strict MyPy, and the repository diff has no whitespace
errors.
