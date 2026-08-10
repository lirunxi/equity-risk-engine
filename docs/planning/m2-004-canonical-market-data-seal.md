# M2-004: Canonical Market Data and Raw-Response Seal

- Work item: **M2-004**
- Status: **COMPLETE — M2 suite/audit/checkpoint PASS**
- Development baseline: `b6fe1626012134c94d33eec4b843f095c034484f`
- Governing decisions: D025, D031–D039, D089–D093, D109–D114, ADR-0006,
  ADR-0008
- Dependency boundary: no dependency or lock change is permitted

## Outcome

Transform one complete set of bounded Tiingo EOD wire responses for an accepted
`AcquisitionRequest` into exact canonical price/action records, immutable raw-response
evidence, a content-addressed `MarketSnapshot`, correction/replay lineage, and a
digest-verifiable cache payload. Provider row order and physical retrieval details may
change acquisition evidence but must not change canonical business identity.

M2-004 owns provider-specific exact-decimal parsing, per-response sealing, canonical
price/action mapping, source-revision and table/vintage identity, provider-neutral
completed-batch evidence, and construction of the already accepted M1/M2 snapshot,
lineage, and cache contracts. M2-005 owns return construction, intersection/alignment,
gap handling, and history sufficiency. M2-006 owns portfolio allocation and valuation.
No live provider call, credential access, licensed fixture, filesystem repository,
public schema/API, valuation, return, model, risk, or backtest is created here.

## Decision-complete canonicalization

`TIINGO_EOD_CANONICALIZATION_V1` applies the accepted source and D025 conventions:

1. Parse JSON numeric tokens directly as exact `Decimal` values; never round-trip
   source prices, adjustments, dividends, or split factors through binary floating
   point. Reject duplicate JSON object keys, non-finite/non-numeric fields, invalid
   UTC dates, non-session dates, duplicate security/date rows, nonpositive prices or
   split factors, negative dividends/volumes, nonintegral volumes, and invalid raw or
   adjusted OHLC ranges.
2. Treat Tiingo `date` as the `US_EQUITIES` session label. Official Tiingo material
   identifies a non-zero `divCash` row as the dividend ex-date and a non-one
   `splitFactor` row as the split ex-date; the qualified calendar's session open is the
   action effective instant.
3. Map a non-one split factor to `SPLIT` sequence `0`. Map positive `divCash` to
   `CASH_DIVIDEND` sequence `1` and the accepted
   `cash_dividend_per_post_action_share` field. This faithfully instantiates the
   accepted split-before-dividend D025 ordering when both appear on one ex-date; it
   introduces no new action type or valuation rule.
4. Derive stable event identity from policy, security, ex-date, and action type. Derive
   immutable price/action source revisions from their exact canonical business values.
   A correction therefore changes its revision, canonical table/vintage, acquisition
   content, and snapshot identity without rewriting prior evidence.
5. Require a nonempty response and the exact finalized-session row for every requested
   security. Preserve earlier internal gaps without filling them so M2-005 can apply
   the accepted intersection, no-fill, and history-sufficiency rules.
6. Use the provider-finalization instant as the explicit reconstructed-history
   availability convention. Record actual response retrieval separately as ingestion
   and acquisition lineage. This keeps unchanged canonical replays at the same snapshot
   identity while making no historical point-in-time claim.
7. Commit the exact provider policy, accepted resolution records, full canonical raw
   and adjusted OHLCV rows, action rows, and availability convention to one canonical
   table digest and data-vintage identity. The `MarketSnapshot` exposes accepted
   close/adjusted-close and corporate-action contracts and commits to the full table
   through `SourceVintage`.

## Raw-response and attempt seal

Each successful `WireCallResult` is bound to exactly one request resolution and sealed
with its exact bytes, byte digest, endpoint, safe response metadata, and complete
physical-call/retry lineage. Its representation never prints the body. Every read
revalidates the body digest, byte count, endpoint, and successful terminal call.

The provider-neutral completed batch records the canonical ordered set of raw-response
digests without concatenating or duplicating up to 100 bounded bodies. Its aggregate
raw-response-set digest changes when exact bytes change; its canonical-content digest
changes only when validated business content changes. This preserves M2-003's
`UNCHANGED_REPLAY` versus `CORRECTION` distinction and stays inside the accepted 2 GiB
acquisition budget.

The output also contains the canonical `MarketSnapshot` bytes. Their SHA-256 digest is
the snapshot ID used by `NetworkSnapshotLineage` and `SealedSnapshotCacheEntry`.

## Files and ownership

M2-004 may change only:

- provider-neutral acquisition evidence in
  `src/equity_risk_engine/acquisition/contracts.py`;
- M2-003 lineage compatibility in `src/equity_risk_engine/acquisition/freshness.py`;
- exact Tiingo EOD parsing in
  `src/equity_risk_engine/acquisition/providers/parsing.py`;
- a new `src/equity_risk_engine/acquisition/market_data.py` orchestration/seal module
  and acquisition/provider exports;
- narrowly strengthened duplicate selected-record validation in
  `src/equity_risk_engine/data/snapshots.py` if required;
- focused synthetic M2-004 tests and one shareable fixture; and
- this plan, its index/repository-map references, and any directly affected accepted
  contract text/offline reference if implementation exposes an actual design mismatch.

It must not modify portfolio intent, public HTTP contracts, credential custody,
freshness maxima, return/valuation semantics, models, risk, backtesting, reporting,
dependencies, or lockfiles.

## Focused verification order

1. Retain passing M1 snapshot/acquisition plus M2-001–M2-003 baselines.
2. Add failing exact-decimal, response/order, split/dividend, correction/replay,
   missing-finalized-history, duplicate/out-of-range, raw-digest tamper, and fixed digest
   fixtures.
3. Implement the smallest response evidence, parser, canonicalizer, and snapshot seal
   satisfying those tests.
4. Run M1 acquisition/snapshot regressions plus M2-001–M2-004 focused tests only.
5. Run changed-file Ruff, format, strict MyPy, diff, secret, and fixture checks.

M2-004 is locally complete only when all focused evidence passes. It receives no item
commit, full suite, item audit, or routine broad documentation sweep; those occur once
after M2-008 under D109.

## Completion evidence

- The seven focused M2-004 tests pass with fixed canonical-table, data-vintage,
  market-snapshot, and canonical-content digests. They prove exact source-decimal
  preservation, raw-response tamper detection, provider-row-order invariance,
  unchanged-replay identity, correction lineage, split-before-dividend mapping,
  finalized-session presence, duplicate rejection, and request/effective-interval
  scope enforcement.
- The M1 acquisition/snapshot/application regressions plus M2-001–M2-004 focused
  suites pass: **110 tests passed**.
- Ruff lint and format checks pass for the source tree and changed focused tests;
  strict MyPy passes for all 34 source files.
- The synthetic fixture is valid JSON and contains no licensed response or credential.
- No live provider call, credential access, public schema, valuation, return, model,
  dashboard runtime, dependency, lockfile, commit, full suite, or item audit was used.
  M2-005 is the next bounded item under D109/D110.
