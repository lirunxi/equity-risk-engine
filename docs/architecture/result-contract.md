# Result and Run Contract

## Run manifest

Every run records:

- schema version;
- deterministic calculation ID;
- execution-attempt ID;
- run type;
- as-of timestamp;
- portfolio snapshot ID and hash;
- market-data snapshot ID and hash;
- code commit or source hash;
- configuration hash;
- model names and versions;
- estimation windows;
- random generator and seed;
- scenario count;
- start and completion timestamps;
- runtime environment;
- warnings, failures, and fallback use;
- final status.

### Calculation identity

`calculation_id` is a SHA-256 hash of canonical UTF-8 JSON containing only deterministic calculation inputs:

- schema version;
- as-of timestamp;
- portfolio snapshot hash;
- market-data vintage hash;
- code source hash;
- normalized model configuration;
- model versions;
- random-generator name and seed;
- scenario count.

Canonical JSON uses:

- UTF-8 encoding;
- lexicographically sorted object keys;
- arrays ordered by their contract-defined stable identifier, unless their order is semantically meaningful and already fixed by the contract;
- decimals serialized as base-10 strings in minimal non-exponent form, with trailing fractional zeros removed and negative zero normalized to `"0"`;
- timestamps converted to UTC and serialized as RFC 3339 with exactly six fractional-second digits and a `Z` suffix;
- dates serialized as `YYYY-MM-DD`;
- enums serialized by their exact versioned uppercase string value;
- JSON `null` for an explicitly present absent optional value;
- omitted keys for values declared absent-and-omittable by the schema;
- no insignificant whitespace.

Maps with unordered business collections must first be converted into arrays sorted by stable IDs. Floating-point computation results are not direct calculation-identity inputs; configuration numbers enter through validated decimal lexical values.

### Execution identity

`attempt_id` identifies one operational attempt and may contain a UUID. Start/completion timestamps, host and runtime environment, duration, execution warnings, and final status belong to the attempt record and are excluded from `calculation_id`.

Identical deterministic inputs create the same `calculation_id`; separate executions create distinct `attempt_id` values.

## Scenario result

Minimum fields:

| Field | Meaning |
|---|---|
| run_id | parent run |
| model_id | generating model |
| scenario_id | stable scenario identifier |
| weight | scenario probability weight |
| portfolio_value | value under simulated market |
| pnl | signed gain-positive P&L |
| loss | negative of P&L |
| currency | USD in Release 1 |
| amount_unit | `USD_ABSOLUTE` |

Asset-level scenarios may be stored separately to control size.

`run_id` in physical tables aliases `attempt_id`; `calculation_id` is stored alongside it.

Scenario weights must be finite and non-negative. Within a completed model result they sum to 1 within a versioned numerical tolerance. Unweighted Monte Carlo and historical scenarios store equal explicit weights.

## Risk summary

For each model:

- current portfolio value;
- currency and amount unit;
- confidence level;
- VaR;
- Expected Shortfall where requested;
- P&L quantile;
- raw loss quantile and raw tail-mean loss;
- scenario count or analytical flag;
- effective tail count;
- Monte Carlo standard error or interval;
- top contributions;
- worst scenarios;
- runtime;
- status and warnings.

## Backtest forecast

- forecast date;
- target date;
- model ID;
- VaR and ES by level;
- frozen portfolio snapshot;
- realized hypothetical P&L;
- exception flags;
- forecast health;
- effective model version and data hashes.

## Backtest summary

- evaluation period;
- effective observations;
- expected and observed exceptions;
- coverage tests;
- independence tests;
- breach severity;
- VaR/ES scores;
- rolling results;
- regime results;
- model eligibility gates;
- limitations.

## Schema evolution

- Schemas have explicit versions.
- Additive optional fields may be backward compatible.
- Sign, unit, key, or semantic changes require a new major schema version.
- Generated reports declare the schema versions they consume.
