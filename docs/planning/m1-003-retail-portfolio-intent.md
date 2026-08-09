# M1-003: Retail Portfolio Source-Intent Plan

- Work item: **M1-003**
- Status: **LOCALLY COMPLETE — focused tests pass; retained inside the open M1 package
  for the single milestone-level full suite, audit, and checkpoint required by D109**
- Started: 2026-08-09
- Development baseline: M1 implementation baseline through accepted D109 checkpoint
  `d0e55c1`
- M1-002 implementation checkpoint: `49115104898abb2258b9badb02cda79b0528d42e`
- Governing decisions: D088–D089, D109, accepted DR-09, and accepted M1-003

## Outcome

Create the smallest internal immutable representation of the unresolved
`RETAIL_WEIGHT_PORTFOLIO_V1` source intent. It accepts only the ordinary retail
business input already approved by the owner: one positive USD amount and one to 100
entered ticker/positive-weight rows whose exact decimal weights total exactly one.

M1-003 establishes source-input meaning, validation, exact allocation dollars, and a
separately named deterministic `source_intent_id`. It does not claim that a ticker is a
supported security and does not create the accepted resolved intent or
`PortfolioSnapshot` identity.

## Why this precedes provider acquisition and market models

A provider cannot safely resolve a portfolio if the upstream request has an ambiguous
numeric value, a hidden cash residual, duplicate lookup symbols, or silently repaired
weights. A model cannot later determine whether its starting dollar allocations came
from exact user intent or UI rounding. M1-003 freezes that source meaning before M1-005
adds provider evidence and before any valuation or model sees the portfolio.

## Accepted implementation boundary

### `domain/portfolio_intent.py`

Implement only:

- `RetailWeightRow`, an immutable validated pre-resolution row;
- `RetailPortfolioIntent`, an immutable validated source intent;
- `RetailPortfolioIntentError`, an internal `ValueError` subclass carrying one typed
  `FailureCode`; and
- exact module constants for the accepted schema, currency, row, ticker, amount, and
  weight limits.

The package root will not re-export these objects. M1-003 creates no Pydantic model,
JSON Schema, HTTP body, route, CLI behavior, browser asset, provider call, resolution
record, sealed snapshot, valuation, or model behavior.

### Source row semantics

Each `RetailWeightRow` commits to:

```text
entered_ticker       exact user-entered ASCII text
lookup_ticker        accepted uppercase lookup form
weight               positive exact canonical decimal fraction
```

Ticker input must be a plain string of one to 20 ASCII letters, digits, dots, or
hyphens. It is not trimmed, Unicode-normalized into another symbol, translated into
provider symbology, or treated as a security key. Case conversion is the only accepted
lookup transformation. A case-insensitive duplicate lookup ticker such as `aapl` and
`AAPL` fails before resolution; two different aliases remain distinct until M1-005 can
prove whether they resolve to one `security_id`.

### Exact decimal rules

- Parse only `str` or `Decimal` through the M1-001 exact parser. Reject floats,
  integers, booleans, percent-marked text, whitespace repair, NaN, and infinities.
- Apply limits to the canonically normalized numeric value. Trailing fractional zeros
  do not consume scale. Exponent spelling is accepted only when its expanded fixed-
  point canonical value satisfies every limit.
- Count digits in the expanded non-exponent canonical form, excluding only leading
  zeros before the first non-zero digit. Exponent notation cannot bypass the amount
  bound or create an unbounded canonical hash preimage; `1e17` has 18 amount digits and
  passes, while `1e18` has 19 and fails.
- `portfolio_amount` must be positive, have no more than 18 canonical digits, and have
  no more than two fractional digits.
- Each weight must be in `(0, 1]`, have no more than 18 canonical digits, and have no
  more than 12 fractional digits.
- Sum weights exactly to `Decimal("1")`; there is no tolerance, normalization, inferred
  cash, row aggregation, rounding, or quantization.
- Compute every `allocation_amount = portfolio_amount * weight` inside a project-owned
  local decimal context with precision 64 and traps for inexact, rounded, overflow,
  underflow, and invalid operations. Verify the exact allocations sum to the exact
  amount. Ambient decimal precision and rounding cannot affect allocations or identity.

### Source-intent identity

`source_intent_id` is a content-addressed identifier over this canonical preimage:

```text
intent_schema_version = RETAIL_WEIGHT_PORTFOLIO_V1
base_currency = USD
portfolio_amount
holding_rows[] in entered order
  entered_ticker
  lookup_ticker
  weight
  allocation_amount
```

The derived ID is excluded from its own preimage. Exact decimals use M1-001 canonical
serialization. The pre-resolution collection is explicitly ordered, so a row reorder
creates a different source-intent identity. Exact entered ticker case participates to
preserve the submitted source, while the uppercase lookup value separately governs
local duplicate detection and future resolution input.

This ID is deliberately not the accepted resolved-intent or `PortfolioSnapshot` ID.
M1-005 will add provider-resolution evidence and reject aliases that resolve to one
stable security. M1-006 will create the distinct canonical snapshot identity with
resolved holdings ordered by `security_id`.

### Stable failure behavior

`RetailPortfolioIntentError` carries one internal `FailureCode` and exposes no complete
public error envelope. Validation precedence is deterministic at each bounded object:

- `RetailWeightRow` validates ticker syntax before weight syntax/value and precision;
- `RetailPortfolioIntent` validates amount syntax/value and precision, then holding
  collection/count, exact row type and duplicate lookup ticker in entered order, exact
  total weight, and finally exact allocation/source-identity construction.

The future public request parser owns whole-payload field ordering; M1-003 does not
accept dictionaries or duplicate this internal validation into an executable schema.

The internal codes are:

| Failure code | Meaning |
|---|---|
| `RETAIL_INTENT_AMOUNT_INVALID` | amount is not an accepted positive finite exact decimal |
| `RETAIL_INTENT_AMOUNT_PRECISION` | amount exceeds canonical digit or scale limits |
| `RETAIL_INTENT_HOLDING_COUNT` | collection is missing, malformed, empty, or exceeds 100 rows |
| `RETAIL_INTENT_ROW_INVALID` | a row is not an exact `RetailWeightRow` |
| `RETAIL_INTENT_TICKER_INVALID` | ticker violates the exact lexical contract |
| `RETAIL_INTENT_DUPLICATE_TICKER` | uppercase lookup ticker repeats |
| `RETAIL_INTENT_WEIGHT_INVALID` | weight is not an accepted positive finite fraction |
| `RETAIL_INTENT_WEIGHT_PRECISION` | weight exceeds canonical digit or scale limits |
| `RETAIL_INTENT_WEIGHT_TOTAL` | exact canonical weights do not sum to one |
| `RETAIL_INTENT_ALLOCATION_INVALID` | exact allocation or identity invariant fails |

No unsupported, ambiguous, inactive, currency, exchange, taxonomy, or instrument-type
failure code is created in M1-003 because none can be supported by source syntax alone.

## Unsupported and ambiguous ticker boundary

The backlog's unsupported/ambiguity fixtures span M1-003 and M1-005 ownership:

- M1-003 records syntactically valid candidate tickers whose future synthetic provider
  outcomes are unsupported or ambiguous, proves that their exact entered/lookup values
  are forwarded without guessing, and proves that the source intent contains no
  `security_id`, provider resolution, taxonomy, or analysis-ready claim.
- M1-005 consumes those cases through the provider-neutral resolution contract and must
  prove the actual typed fail-closed outcomes before acquisition.

Rejecting a syntax-valid ticker as unsupported in M1-003 would require provider facts
inside `domain` and would violate D089 and the accepted `acquisition` ownership. Merely
constructing an unresolved source intent never makes the ticker supported or eligible
for analysis.

## Test-first file plan

1. Add `tests/fixtures/m1_003_retail_portfolio_intent.v1.json` with one-row and exact-
   allocation examples, numeric/ticker/duplicate/total failures, a 100-row recipe, a
   fixed canonical preimage/hash, and unsupported/ambiguous resolution-handoff cases.
2. Add `tests/unit/domain/test_portfolio_intent.py` and the fixture loader before the
   implementation; confirm collection fails because `domain.portfolio_intent` does not
   exist.
3. Implement the bounded module and run the smallest amount/weight/identity tests.
4. Prove one/100-row boundaries, exact decimal limits, exact total, duplicates,
   immutability, correction-as-new-intent, deterministic validation precedence, and
   explicit provider-resolution deferral.
5. Change ambient decimal precision/rounding and prove allocations, canonical preimage,
   and source ID remain identical.
6. Run the focused M1-003 tests and inspect the fixture and accidental artifacts.
   D109 defers the full suite, independent audit, and checkpoint to Milestone 1 close.

## Design conformance

No ADR or decision-log amendment is needed because this implementation conforms to
D088–D089 without changing their financial or architectural meaning. Under D109,
routine implementation status does not trigger broad documentation synchronization.
Any discovered need to classify provider support, change decimal limits, reorder
resolved holdings, or turn this internal type into a public executable schema stops
the item for owner review.

## Candidate implementation evidence

- Test-first collection failed as intended with `ModuleNotFoundError` before
  `domain.portfolio_intent` existed.
- `RetailWeightRow`, `RetailPortfolioIntent`, and `RetailPortfolioIntentError` now
  implement only the boundary above; the package root exports none of them.
- The focused suite passes 11 tests and covers all 140 statements in the M1-003 module.
- A pre-D109 development run of the full deterministic suite passed 75 tests and
  covered 515 package statements with only two pre-existing defensive calendar
  branches unexecuted (99.61%). This is supporting evidence, not the single accepted
  milestone-close suite.
- Pre-D109 development runs of Ruff lint/format, strict MyPy, `uv lock --check`, and
  dependency health passed locally.
- The fixture's canonical JSON independently hashes to
  `8c48a4ca22c26405240a9c8f3ed58fce9eab6698a60ecb790e979c47d6b02596`.
- The item is locally complete. The one accepted full suite, independent audit, and
  checkpoint remain deferred to Milestone 1 close under D109.

## Completion criteria

M1-003 is complete only when:

1. amount, weight, ticker, row-count, duplicate, and exact-total boundaries pass or fail
   exactly as accepted, with no repair;
2. exact allocation dollars and source identity are independent of ambient decimal
   context and use no binary numeric input;
3. source order and exact entered ticker text are preserved while uppercase lookup
   duplicate behavior is explicit;
4. unsupported/ambiguous handoff fixtures remain unresolved without a guessed support
   claim, and M1-005 ownership is explicit;
5. no provider, resolved security, snapshot, valuation, schema, API, CLI, browser, or
   model behavior is created;
6. focused tests pass and no accidental artifact is introduced; and
7. the item remains inside the open M1 package until the single milestone-level full
   suite, independent audit, and checkpoint complete under D109.
