# M1-006: Snapshot, Provenance, and Forecast-Timing Contracts

- Status: **LOCALLY COMPLETE — eight focused tests and changed-file quality checks pass;
  retained for the single M1 close suite, audit, and checkpoint**
- Governing decisions: D031–D039, D089–D092, and D109
- Dependency: locally complete M1-005 package

## Outcome and interpretation

Implement internal canonical quantity, retail, and market snapshot values plus closed
historical-origin and forecast-timing contracts. These are immutable internal domain
contracts, not public JSON/Pydantic schemas or persisted seals.

The accepted legacy market payload keeps `as_of_timestamp`; this implementation names
the same field `market_data_cutoff` and exposes `as_of_timestamp` as an equal property.
The mandatory DR-09 `history_origin` participates in the internal market-snapshot
identity so reconstructed and archived evidence cannot collide. `forecast_issued_at`
remains outside the reusable snapshot and enters the separate timing/provenance
contract and later calculation identity. This preserves the accepted distinctions
without inventing a public schema migration.

## Snapshot contracts

- Quantity snapshot hashes the accepted header and security-ID-sorted required position
  rows from M1-004. Portfolio mode remains outside snapshot identity.
- Retail snapshot hashes exact amount/weights/allocations, provider-resolution evidence,
  supported taxonomy, exact provider marks, and `STATIC_TARGET_WEIGHT_RESEARCH`; it has
  no cash or claimed shares.
- Market snapshot hashes cutoff, historical mode/origin, qualified calendar, selection
  policy, canonical price/action rows, and complete source vintages. Corrections change
  IDs; response row order does not.

Price/action records preserve exact decimals, immutable revision/vintage identity, and
aware availability. Future trading/effective data fails at construction. Strict
consumption separately requires every selected row and vintage to have been available
before the actual forecast issue time; reconstructed provider history remains labeled
research.

## Provenance and timing

Only provider-current/reconstructed, engine-archived/strict, and external-archived/
strict pairings are valid. Archived data must predate forecast issue. The market-data
cutoff is an official session close; forecast issue is a distinct later instant. Both
one- and ten-session forecasts must seal before the first following session opens to
be strict; their target sessions are respectively the first and tenth following
eligible sessions. A seal at or after the deadline is explicitly research-only.

## Focused evidence and exclusions

Focused fixtures cover order-invariant identities, one-field corrections, retail
resolution/mark completeness, future date/availability exclusion, provenance mapping,
and 1D/10D target/deadline behavior. No provider network, stale-cache implementation,
valuation, return, model, API, persistence seal, or public schema is added. D109 defers
the full suite, audit, and checkpoint to M1 close.

Test-first collection failed with the expected missing-module error. The completed
focused suite passes all eight cases; changed Python files pass Ruff lint/format and
strict MyPy, and the diff has no whitespace errors.
