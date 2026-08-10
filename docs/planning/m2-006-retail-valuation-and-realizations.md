# M2-006: Retail Valuation and Horizon-Separated Realizations

- Work item: **M2-006**
- Status: **COMPLETE — M2 suite/audit/checkpoint PASS**
- Development baseline: `b6fe1626012134c94d33eec4b843f095c034484f`
- Governing decisions: D007, D025, D032–D034, D037, D039, D089, D092,
  D099, D109–D110; ADR-0007
- Dependency boundary: no dependency or lock change is permitted

## Outcome

Bind one accepted retail intent and its exact resolutions to the sealed raw marks at an
origin, retain exact static allocation dollars, value finite cumulative-return
scenarios without invented shares or residual cash, and construct two deliberately
separate realized-P&L artifacts:

- the primary one-session, raw-close/action-aware
  `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D`; and
- the diagnostic ten-session, provider-adjusted
  `STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION`.

This is the final financial-math boundary required before M2 workflow/UI integration.
Market models must wait for it because models generate return scenarios, not portfolio
P&L: the shared valuation layer must establish the exact allocation, sign, horizon,
corporate-action, loss-bound, and reconciliation semantics that every later model uses.

## Decision-complete valuation contracts

1. `RetailValuationOrigin` is built only from an immutable `RetailPortfolioIntent`, its
   exact supported `ProviderResolutionRecord` set, and one identity-valid
   `MarketSnapshot` at its official cutoff session. For every holding it selects
   exactly one cutoff raw/adjusted close and source revision. The sealed raw close is
   the sole `approved_current_mark`; no manual price or tolerance exists. It delegates
   exact `allocation_amount = portfolio_amount * weight` and resolution identity to
   the accepted `RetailPortfolioSnapshot`, then binds that snapshot to the market
   snapshot, cutoff, adjusted mark, and source-vintage lineage.
   The origin also binds the sole price provider and selection-policy identity. A
   realization snapshot must retain that exact provider, selection policy, historical
   mode, and history origin; provider or policy mixing fails closed.
2. Current value is exact decimal `sum(allocation_amount) = portfolio_amount`.
   Holdings remain notional allocation dollars. They are never rounded or labeled as
   tradable shares, lots, cost basis, cash, or actual performance.
3. `RetailScenarioVector` has one finite cumulative binary64 log return per exact
   ordered holding. Scenario valuation converts each exact allocation decimal once to
   binary64, applies `x[i] * exp(R[i])`, and uses deterministic `fsum` aggregation.
   It stores gain-positive P&L and its negative loss. Every price relative must remain
   finite and strictly positive; scenario value must be nonnegative and long-only loss
   may not exceed entered notional. No drift, fee, tax, financing, impact, rounding,
   cross-holding transfer, or within-horizon rebalancing is inserted.

## One-session D025 realization

`STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D` requires a separate identity-valid realization
snapshot whose cutoff is exactly the immediately following `US_EQUITIES` session.
For every holding it requires complete origin/terminal rows, exact reconciliation of
the realization snapshot's origin raw/adjusted pair to the sealed origin, compatible
vintage/action lineage, and unambiguous action ordering.

For each holding, exact `Fraction` arithmetic retains
`synthetic_units = allocation_amount / origin_raw_close`. Eligible actions satisfy
`origin_close < effective_timestamp <= terminal_close` and are applied by
`(effective_timestamp, sequence_number, corporate_action_id)`. A split multiplies the
synthetic units without creating P&L; a later cash dividend uses the then-current
post-action units. Ending value is final units times terminal raw close plus accumulated
dividend cash. Holding and portfolio HPL remain exact numerator/denominator rationals;
only a separately stored scoring value converts once to finite binary64.

The realization validates unique action IDs, source revisions, and unique
security/effective-time/sequence slots. Conflicting active revisions, unsupported
terms, origin corrections, missing endpoint rows, future/late ineligible data, or an
invalid horizon fail rather than using adjusted closes as an HPL fallback.

## Ten-session diagnostic realization

`STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION` requires a separate
snapshot ending at exactly the tenth subsequent qualified session and complete
portfolio-security rows across the eleven-session origin/terminal grid. For each
holding it stores the exact provider decimals and exact rational
`G[i] = terminal_adjusted_close / origin_adjusted_close`, then applies
`allocation_amount[i] * (G[i] - 1)` to the frozen origin allocation. The exact result
also has a separate finite binary64 scoring value.

This provider-defined within-security distribution-reinvestment wealth process never
uses the D025 action cash ledger and is never reconciled to, pooled with, or relabeled
as the one-session target. The two artifact types, policy IDs, horizon counts, ledger
IDs, canonical identities, and source evidence remain different even when a numeric
value happens to coincide. A dividend before the terminal date followed by a price
move is an explicit divergence fixture.

## Files and ownership

M2-006 may change only:

- a new `src/equity_risk_engine/valuation/retail.py` module and narrow valuation export;
- synthetic/shareable M2-006 fixture and focused tests;
- this plan plus direct index/repository-map references; and
- a predecessor defect only when its accepted immutable input cannot satisfy this
  plan, with the affected focused regression rerun.

It must not create a market model, risk measure, backtest score, public HTTP schema,
browser calculation, persistence format, live provider call, credential path,
dependency, or lock change. The retained secondary quantity-snapshot valuation path is
not redefined by this retail item.

## Focused verification order

1. Preserve the passing 119-test M1/M2-001–M2-005 focused baseline.
2. Add failing exact allocation/current-mark, hand scenario, positive-relative/loss-
   bound, split/dividend ordering, no-action, ambiguous-action, origin-correction,
   one-/ten-session horizon, provider-adjusted pair, dividend/later-price divergence,
   input-order, frozen-allocation, fixed-identity, and ledger-separation cases.
3. Implement the smallest immutable rational/binary64 boundary satisfying them.
4. Run the relevant M1 portfolio/snapshot and M2-004–M2-006 focused regressions only.
5. Run changed-file Ruff, format, strict MyPy, diff, fixture, secret, and repository
   hygiene checks.

M2-006 is locally complete only when all focused evidence passes. It receives no item
commit, full suite, item audit, or routine broad documentation sweep; those occur once
after M2-008 under D109.

## Completion evidence

- Seven focused M2-006 tests pass. They prove exact allocation/current-mark binding,
  fixed and input-order-invariant identities, finite scenario valuation and the
  long-only loss bound, exact split-then-dividend HPL, the separate ten-session
  provider-adjusted wealth process, horizon/grid/origin-correction rejection,
  ambiguous or conflicting action rejection, and provider/selection-policy isolation.
- The relevant 62-test portfolio, acquisition-seal, snapshot, adjusted-return, and
  valuation regression passes.
- Ruff format/lint and strict MyPy pass for the 36-file source tree; fixture JSON and
  the repository diff pass structural checks.
- No dependency/lock, model, risk measure, backtest, runtime HTTP surface, live
  provider call, credential, licensed datum, item commit, full suite, or item audit was
  introduced. M2-007 is next under D109/D110.
