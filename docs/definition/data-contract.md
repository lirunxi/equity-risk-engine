# Data Contract

## Design principles

- Every dataset is immutable after ingestion.
- Every row has an as-of or effective date.
- Stable internal security identifiers are distinct from mutable tickers.
- Missing observations are explicit.
- Data transformations are reproducible and versioned.

## Position snapshot

The portfolio snapshot consists of a portfolio header and a position table.

Required portfolio-header fields:

| Field | Type | Rule |
|---|---|---|
| portfolio_id | string | non-empty |
| as_of_timestamp | timestamp | approved market close |
| base_currency | string | USD in Release 1 |
| cash_balance | decimal | signed USD amount; may be zero |
| snapshot_source | string | source or fixture identifier |

`cash_balance` represents settled, immediately available USD cash. It has no security ID, earns no simulated one-day interest in Release 1, is frozen over the risk horizon, and enters current and scenario value unchanged. Unsettled cash, financing, margin interest, and non-USD cash are unsupported.

Required fields:

| Field | Type | Rule |
|---|---|---|
| portfolio_id | string | non-empty |
| as_of_timestamp | timestamp | identical within snapshot |
| security_id | string | stable and unique per position |
| ticker | string | descriptive, not primary key |
| instrument_type | enum | EQUITY or ETF in Release 1 |
| quantity | decimal | signed; non-zero unless explicitly retained |
| currency | string | USD in Release 1 |
| price | decimal | positive approved mark |
| sector | string | explicit UNKNOWN allowed with warning |
| country | string | US for Release 1 |

Optional fields:

- desk, strategy, book;
- issuer;
- benchmark;
- source identifiers.

## Market-price observations

Required fields:

| Field | Type | Rule |
|---|---|---|
| security_id | string | stable identifier |
| trading_date | date | market calendar date |
| close | decimal | positive |
| adjusted_close | decimal | positive |
| currency | string | USD |
| source | string | provider identifier |
| ingestion_timestamp | timestamp | recorded |
| available_at | timestamp | earliest time this exact version was available to the engine |
| data_vintage_id | string | immutable dataset vintage |
| source_revision_id | string | immutable version or explicit `UNVERSIONED` |

Optional fields:

- split factor;
- cash dividend;
- volume;
- vendor-specific event identifiers.

### Historical-data modes

Every backtest selects one explicit mode.

#### `STRICT_POINT_IN_TIME`

An observation is eligible only when:

```text
trading_date <= forecast_date
and available_at <= forecast_as_of_timestamp
```

This mode uses preserved historical vintages and supports strict point-in-time claims.

#### `RECONSTRUCTED_RESEARCH`

This mode may use a later vintage for an earlier forecast date, so it does not enforce `available_at <= forecast_as_of_timestamp`. It still enforces `trading_date <= forecast_date`, records the actual vintage and availability timestamp, labels every run and report `RECONSTRUCTED_HISTORY`, and prohibits strict point-in-time or production-validation claims.

The mode cannot be inferred from the data. It is a required configuration field and part of the calculation identity.

Replacing a historical price, adjustment, or corporate-action record creates a new `data_vintage_id`; it never mutates a completed run.

## Corporate-action observations

Required when an action becomes effective across a hypothetical-P&L interval:

| Field | Type | Rule |
|---|---|---|
| security_id | string | stable identifier |
| effective_timestamp | timestamp | action effective time |
| action_type | enum | SPLIT or CASH_DIVIDEND in Release 1 |
| split_ratio | decimal | new shares per old share; required for SPLIT |
| cash_dividend_per_post_action_share | decimal | USD; required for CASH_DIVIDEND |
| available_at | timestamp | point-in-time availability |
| data_vintage_id | string | immutable lineage |

## Derived return observations

| Field | Type | Rule |
|---|---|---|
| security_id | string | stable identifier |
| start_date | date | before end date |
| end_date | date | forecast-observable |
| log_return | float | finite |
| data_snapshot_id | string | immutable lineage |
| quality_flags | list | never silently discarded |

## Mandatory validation

- unique keys;
- monotonic dates;
- no non-positive prices;
- no future dates relative to run;
- in `STRICT_POINT_IN_TIME`, no observation with `available_at` after the forecast as-of timestamp;
- minimum history;
- aligned return dates for joint models;
- split and corporate-action anomaly detection;
- stale-price detection;
- extreme-return review;
- portfolio mark reconciliation;
- supported instrument and currency check.

## Storage targets

- CSV may be accepted at the ingestion boundary.
- Canonical tables use Parquet.
- Run summaries and manifests use JSON.
- Raw licensed data are excluded from version control.

## Data-quality severity

- **ERROR:** calculation cannot continue safely.
- **WARNING:** calculation may continue but the limitation appears prominently.
- **INFO:** non-material observation retained for traceability.
