# M2-005: Adjusted Return History, Quality, and Alignment

- Work item: **M2-005**
- Status: **COMPLETE — M2 suite/audit/checkpoint PASS**
- Development baseline: `b6fe1626012134c94d33eec4b843f095c034484f`
- Governing decisions: D005, D013–D014, D031–D036, D039, D045, D089,
  D099, D109–D110
- Dependency boundary: no dependency or lock change is permitted

## Outcome

Convert one immutable, sealed `MarketSnapshot` into a deterministic, model-ready
binary64 adjusted-total-return log-return history with exact source lineage, an
explicit complete-date intersection, stable exclusion reasons, no imputation, no
future-data admission, and the accepted 750/1,250 history controls. The result is a
content-addressed data artifact; it performs no valuation, model fit, scenario
generation, risk measure, backtest, provider access, or public API work.

This step must precede market models because every model must receive the same finite,
ordered, leakage-free matrix. Letting each model join prices, bridge gaps, choose
revisions, or interpret missing values independently would make model comparisons and
backtests irreproducible and could admit future information.

## Decision-complete construction

`ADJUSTED_LOG_RETURN_V1` and `ALIGNED_INTERSECTION_NO_FILL_V1` instantiate the
accepted D005/D032/D035/D036/D045 contracts:

1. Revalidate snapshot identity, cutoff, provenance, selected revisions, source
   vintages, and availability before reading prices. `STRICT_POINT_IN_TIME` rejects
   any price or vintage available after the exact forecast issue instant;
   `RECONSTRUCTED_RESEARCH` permits its declared later-vintage convention but retains
   its non-production provenance label. A selected future-session row, duplicate
   security/date revision, missing cutoff mark, unknown vintage, or identity mismatch
   fails closed.
2. For each security, sort by qualified `US_EQUITIES` session. Construct a one-session
   return only when both the current session and its immediately preceding qualified
   session have selected adjusted closes. A missing price therefore creates explicit
   missing-end and/or missing-start exclusions; the implementation never computes a
   multi-session value and labels it daily, and never fills, interpolates, carries, or
   inserts zero.
3. Convert the two validated exact source decimals to finite binary64 values and apply
   `log(current / previous)`. Retain both source revision IDs, dates, snapshot ID,
   quality flags, and a content-derived return ID. Adjusted closes are never used as
   current raw marks.
4. Enumerate the common candidate session range from the latest security-specific
   first-possible return session through the market cutoff. A row enters the aligned
   matrix only when every ordered security has an eligible one-session return for that
   same end session. Every absent security/date receives a stable reason; present rows
   excluded only because another security is absent receive
   `NOT_IN_ALIGNED_INTERSECTION`.
5. Detect exact raw-close staleness only across consecutive eligible sessions. A run
   reaching three sessions attaches `STALE_PRICE_WARNING` and remains included; a run
   reaching five sessions at a security's cutoff mark fails `STALE_PRICE_ERROR`.
   Missing sessions break the run, and volume never clears it.
6. Attach `EXTREME_RETURN_REVIEW` when `abs(log_return) > 0.25`, with equality not
   triggering. A fit-ready aligned artifact requires the typed accepted disposition
   `CONFIRMED_MARKET_MOVE` or `EXPLAINED_CORPORATE_ACTION`. The flag remains visible
   after disposition and values are never clipped or winsorized.
   `DATA_ERROR_REPLACED_BY_NEW_VINTAGE` cannot approve a still-selected row: the caller
   must supply the replacement snapshot instead.
7. Fail below 750 aligned observations. From 750 through 1,249, retain every aligned
   row and the visible `SHORT_ALIGNED_HISTORY_WARNING`. At 1,250 or more, select the
   latest 1,250 aligned rows and retain older-row exclusions. Baseline selection need
   not hide calendar gaps; exact gap count, longest contiguous segment, and consecutive
   status remain in diagnostics so later ten-session methods can require an unbroken
   1,250-session window.
8. Canonical identity commits policy versions, snapshot/provenance/vintage lineage,
   ordered securities, exact selected dates and binary64 returns, return/source IDs,
   quality flags and dispositions, exclusions, history counts, and gap diagnostics.
   Input ordering cannot change the result.

## Internal contracts

- `DerivedReturnObservation` is one immutable security/session return with full source
  pair and quality lineage.
- `ReturnExclusion` records one stable security/end-session reason.
- `AlignedReturnRow` contains the complete same-date vector in exact security order.
- `AlignedReturnHistory` is the content-addressed, fit-ready latest-window artifact and
  exposes both selected and total eligible counts, warning state, exclusions, and gap
  diagnostics.
- `construct_security_returns` exposes the pre-fit observation/quality stage so review
  flags can be inspected without weakening the fit-ready builder.

These are internal data-module contracts. They do not create or change the accepted
public HTTP schema.

## Files and ownership

M2-005 may change only:

- a new `src/equity_risk_engine/data/returns.py` module and narrow data-package export;
- synthetic/shareable M2-005 fixture and focused tests;
- this plan plus direct index/repository-map references; and
- an M2-004 defect only if its sealed snapshot cannot satisfy an already accepted
  input invariant, with focused M2-004 regression evidence.

It must not change provider, credential, freshness/cache, portfolio, valuation,
corporate-action, model, risk, backtest, persistence, dashboard, public API,
dependency, or financial-convention contracts.

## Focused verification order

1. Preserve the passing 110-test M1/M2-001–M2-004 focused baseline.
2. Add failing independent hand-return, 750/1,250 boundary, missing-session/intersection,
   no-fill, late-availability, revised-vintage, raw-stale, extreme-disposition,
   calendar, ordering, and fixed-identity cases.
3. Implement the smallest immutable return and alignment contracts satisfying them.
4. Run M1 snapshot/acquisition regressions plus M2-001–M2-005 focused tests only.
5. Run changed-file Ruff, format, strict MyPy, diff, fixture, secret, and repository
   hygiene checks.

M2-005 is locally complete only when all focused evidence passes. It receives no item
commit, full suite, item audit, or routine broad documentation sweep; those occur once
after M2-008 under D109.

## Completion evidence

- Nine focused M2-005 tests pass. They independently cover hand binary64 log-return
  arithmetic, source-pair lineage, fixed content identity and input-order invariance,
  the 749/750/1,250/1,251 boundaries, explicit gap/intersection exclusions, no gap
  bridging, strict late-availability rejection, reconstructed provenance, revised
  vintage identity, historical/current 3/5-session raw staleness, strict `> 0.25`
  review triggering, typed review dispositions, old out-of-window extremes, future
  sessions, identity tampering, and conflicting selected revisions.
- The M1 acquisition/snapshot/application regressions plus M2-001–M2-005 focused
  suites pass: **119 tests passed**.
- Ruff lint and format checks pass; strict MyPy passes for all 35 source files; the
  shareable fixture parses as JSON and `git diff --check` passes.
- No value is filled, clipped, winsorized, silently latest-wins selected, or used
  across a missing exchange session. No live provider, credential, valuation, model,
  risk, backtest, dashboard runtime, public schema, dependency, lockfile, commit, full
  suite, or item audit was used. M2-006 is next under D109/D110.
