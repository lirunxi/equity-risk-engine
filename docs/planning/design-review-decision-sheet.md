# Design Review Decision Sheet

- Status: **Release 1 design finalized; Phase 0 complete 2026-08-08**
- Updated: 2026-08-09
- Confirmed candidate baseline: `b4aed678ebe3ca518fb6676eb991702894fe9047`
- Design-finalization gate: **CLOSED 2026-08-08** by commit
  `4c5e47693f6482d781bb1bbb23886044d5606b65`
- Dependency qualification: **PASS — technical checks and mandatory independent audit
  pass; dedicated qualification commit records the package**
- Milestone 1: **COMPLETE; checkpoint
  `21af7d994e0389d474bd21df0adaeb8d6b586901`**
- Milestone 2: **COMPLETE; M2-001–M2-008/full suite pass; independent audit PASS WITH
  LIMITATIONS with no remaining findings; checkpoint
  `744a07da5a9cd517a829c8a125eaf734d70e842d` records the package**
- Milestone 3 entry: **READY under owner-accepted D118/ADR-0010; implementation begins
  only after the dedicated gate-closure checkpoint**

## Purpose

This is the owner's short control surface for the detailed design-review packages.
The owner accepted DR-09/D087–D107 and ADR-0005–ADR-0007 as one Release 1 replacement
package on 2026-08-08. D106 withdrew D076/D080–D083; only D077–D079/D084–D086 remain
as a separate post-Release-1 proposal and may not fill, replace, or reinterpret an
accepted DR-09 requirement. On the same date the owner confirmed exact candidate
baseline `b4aed678ebe3ca518fb6676eb991702894fe9047` and directed this separate gate
closure. The gate is closed by commit
`4c5e47693f6482d781bb1bbb23886044d5606b65`. Pre-M1 dependency qualification passes:
technical checks and the mandatory independent audit pass, and the dedicated
qualification commit `15c96cc4388564868fe15abee900616dc870b490` records the
package. Milestone 1's ten bounded contract-spine items, full suite, independent audit,
and checkpoint `21af7d994e0389d474bd21df0adaeb8d6b586901` are complete. M2-001
OpenFIGI/Tiingo wire qualification, M2-002 D113 credential custody, D114/M2-003 exact
freshness/correction/cache consent, M2-004–M2-006 market-data/return/valuation
boundaries, D115's M2-007 strict loopback workflow/API boundary, and D116's M2-008
browser input flow are complete. The M2 full suite, independent audit, and checkpoint
`744a07da5a9cd517a829c8a125eaf734d70e842d` pass; owner-accepted D118/ADR-0010
makes the M3 foundation READY after its gate checkpoint, and no risk model or backtest
is claimed before that checkpoint.

The owner separately accepted D117/ADR-0009 on 2026-08-09 under D112 change control.
It replaces current Release 1 Student-t Monte Carlo in full with semantic-major-v2
`STUDENT_T/ANALYTICAL_DELTA_T` producing `ANALYTICAL_RISK`, while preserving the
zero-location covariance-matched multivariate-t fit, one common fitted `nu`, no
calibration fallback, family/slug, and independent promotion-candidate status. The
method uses linear loss `L = -xᵀr`, closed-form VaR/ES, and signed analytical Euler
VaR/ES contributions. RNG, scenario count, replication, Monte Carlo precision,
scenario rows/weights/tails, and scenario contributions are prohibited or
`NOT_APPLICABLE`; normal-MC validation alone remains stochastic. Historical
semantic-major-v1 Student-t MC identities/artifacts remain readable and are never
pooled with or reinterpreted as v2. The closed-gate hashes remain historical evidence;
this amendment does not rewrite them.

## Historical accepted packages

| Package | Accepted outcome | Decisions | Date |
|---|---|---|---|
| DR-01 | equity/ETF research positions, normal MC validation role, capability-aware outputs | D028–D030 | 2026-07-25 |
| DR-02 | time, decimal, identity, current-mark, point-in-time, data-quality, corporate-action, and fixture contracts | D031–D038 | 2026-07-25 |
| DR-03 | snapshot/calculation/attempt identity, typed controls, failure policy, strict configuration, and CLI | D039–D044 | 2026-07-25 |
| DR-04 | estimation, finite VaR/ES, delta-normal, covariance, RNG, weights, contributions, model protocol, and MC precision | D045–D052, D074–D075 | 2026-07-25 |
| DR-05 | conditional volatility, GJR/GARCH, deterministic fallback, FHS v1, and Student-t | D053–D057 | 2026-07-25 |
| DR-06 | historical portfolio evidence, immutable backtests, tests/scores, regimes, holdout, and human promotion | D058–D065 | 2026-07-25 |
| DR-07 | immutable artifacts, schemas, offline reports, benchmark, runtime, security, release, and documentation policy | D066–D073 | 2026-07-25 |

These remain accepted historical records. Accepted DR-09 supersedes only conflicting
Release 1 portions; unaffected controls are retained. Package acceptance alone did not
authorize application implementation; the later exact-hash confirmation closed only
the design-finalization gate.

## Accepted Release 1 package

| Package | Accepted outcome | Decisions/ADRs | Owner decision |
|---|---|---|---|
| [DR-09](design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) | local retail dashboard; USD amount plus 1–100 ticker/weight rows; governed online Tiingo EOD acquisition; deterministic 1D/10D FHS plus mandatory direct-HS ten-session control; ten-session 99% VaR and matching 97.5% VaR/ES; professional one-/ten-session evidence; contract-spine-first sequence | D087–D107; ADR-0005–ADR-0007 | **Accepted 2026-08-08** |
| [M1-001 D108](m1-001-domain-primitives.md) | deterministic project calendar construction domain, identity, and stable boundary/navigation failure policy | D108 | **Accepted 2026-08-09** |
| [D117 / ADR-0009](../adr/0009-analytical-delta-t.md) | replace Student-t MC entirely with semantic-major-v2 analytical delta-t, closed-form VaR/ES, and signed Euler contributions; retain fit/family/promotion identity but prohibit stochastic/scenario capability and keep v1 history non-poolable | D117; ADR-0009 | **Accepted 2026-08-09 under D112** |

Owner acceptance supersedes or refines the conflicting portions of D001, D004, D008,
D010, D011, D030–D031, D035, D039–D040, D044, D050, D056, D058, D061–D064,
D066–D071, D074, and D075. It would not silently supersede unrelated controls,
activate dependencies, create executable schemas, or authorize code.

### Accepted DR-09 controls

- the ordinary user is a self-directed retail investor using a loopback-only bundled
  browser dashboard; CLI becomes secondary;
- portfolio intent is positive USD amount plus 1–100 distinct supported long-only
  ticker weights totaling exactly 100%, without normalization or inferred cash; the
  ordinary dashboard requires no price/history upload or manual price input;
- `TIINGO_EOD_V1` is the initial provider under a provider-neutral acquisition boundary,
  one token per user, explicit attribution/freshness/cache consent, and no mixing;
- stale-cache consent is available only after fresh failure and expires at the earlier
  of three completed US-equity sessions or seven calendar days;
- acquisition uses distinct nondeterministic request/attempt identities; it is not a
  financial calculation and never sends amount, weights, analytics, or results;
- `market_data_cutoff`, actual `forecast_issued_at`, and the next-open forward seal
  deadline remain distinct; a late forecast is research-only;
- acquisition is online but sealed calculation/report execution is network-disabled;
- `historical_mode` remains closed to `RECONSTRUCTED_RESEARCH` or
  `STRICT_POINT_IN_TIME`; `history_origin` and display labels distinguish current
  provider reconstruction from prospectively/external archived vintages;
- dashboard history is `STATIC_TARGET_WEIGHT_RESEARCH`, reconstituted at each origin
  with one-session exact-rational raw-close/action
  `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D` and separate provider-reinvested
  `STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION`; the two wealth
  processes are not reconciled, pooled, or relabeled, and remain diagnostic rather than
  promotion-eligible at every sample size;
- FHS v2 enumerates exact one-session rows and exact overlapping non-circular recursive
  ten-session blocks, with no RNG, replication, or scenario-count request; 10D requires
  the latest 1,250 aligned rows to be consecutive and otherwise is unavailable, so the
  successful point-estimate set is always exactly 1,241 blocks;
- Student-t semantic major 2 uses `ANALYTICAL_DELTA_T`/`ANALYTICAL_RISK`, the accepted
  covariance-matched zero-location fit and common fitted `nu`, linear closed-form
  VaR/ES, and signed Euler contributions; it has no RNG/scenario/tail/Monte Carlo
  precision capability, and its v1 MC artifacts are readable history only;
- `DIRECT_HISTORICAL_10D_CONTROL` is a mandatory separately identified simple
  challenger with the same ten-session grid; neither method is substituted or averaged;
- ten-session outputs for both methods are 99% VaR, 97.5% ES, and stored matching
  97.5% VaR, including exact 1,241-block fractional-tail evidence;
- ten-session evaluation uses a separate overlap-aware ledger,
  `OVERLAP_AWARE_SEGMENTED_STATIONARY_BOOTSTRAP_10D_V1`, sensitivity-only ten cohorts,
  immutable schedule indices, separate complete/inferential counts, and diagnostic-only
  evidence tiers keyed to the inferential count, with no pooled iid tests or promotion
  path;
- sector concentration is `NOT_AVAILABLE` under `TIINGO_EOD_V1` until a governed
  taxonomy/vintage/licensing decision is accepted; ticker text is never used to infer
  sector;
- the versioned local API includes separate credential status/setup/removal, intent
  validation/resolution, workflow status/events/stale-consent/cancellation, exact
  sealed-attempt dashboard reads, and report rendering; calculations never accept the
  provider token and result reads are never keyed only by `calculation_id`;
- D113 fixes token custody as consented qualified native OS storage or visible session
  fallback, with opt-in `EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN` and secret-free status
  that never equates token presence with provider verification;
- D114 fixes exact Eastern stale-cache age and exclusive fourth-session/eighth-day
  expiry, requires failed-fresh-attempt/digest/seal/scope/policy/single-provider
  qualification, and rechecks the deadline when consent is recorded;
- `RETAIL_PERFORMANCE_BUDGET_V1` separates live-provider observations from deterministic
  acquisition replay, financial calculation, dashboard projection/render/interaction,
  and report gates;
- missing history or either required ten-session method yields a sealed `PARTIAL`
  result with no success headline, even when one-session detail is preserved;
- Phase 0 was reopened by D107 and is now complete; contract
  spine/acquisition/valuation/local workflow still precede all market-model
  implementation.

## Separate proposed post-Release-1 package

| Package | Proposed outcome | Decisions/ADR | Release 1 treatment |
|---|---|---|---|
| [DR-08](design-review-08-canadian-regulatory-alignment.md) | narrowed Canadian regulatory research after Release 1 | retain D077–D079/D084–D086; proposed ADR-0004 | D076/D080–D083 withdrawn/superseded 2026-08-08 |

Accepted D106 withdrew D076 and D080–D083, including DR-08's management-HS/FHS
track, as superseded. Only D077–D079/D084–D086 remain as a narrowed post-R1 Canadian
regulatory proposal, with no retail implementation effect. The withdrawn identities,
evidence, and promotion state may never be pooled with or substituted for DR-09.

## Audit and candidate-baseline evidence

The 2026-07-25 read-only re-audit and aggregate SHA-256
`40cb773023c0973013e9a6b9d24cfd9b8670e55dc50a4c46e271e2bf590e56ff` remain valid
only for the exact historical package reviewed. They do not cover retained DR-08,
accepted DR-09, ADR-0004–ADR-0007, or current synchronization. Fresh validation and an
independent audit of the synchronized Release 1 package were completed before creating
candidate baseline `b4aed678ebe3ca518fb6676eb991702894fe9047`; the owner confirmed
that exact hash on 2026-08-08.

## Finalization and next-action record

| Order | Item | State |
|---:|---|---|
| 1 | Complete cross-document synchronization and source/link/anchor/terminology/HTML plus browser checks | **Complete** |
| 2 | Obtain a new independent audit of one immutable synchronized package and resolve material findings | **Complete** |
| 3 | Create and verify candidate design-baseline commit `b4aed678ebe3ca518fb6676eb991702894fe9047` | **Complete** |
| 4 | Confirm that exact candidate commit hash | **Owner confirmed 2026-08-08** |
| 5 | Record exact-hash confirmation and close the gate in a separate record | **Complete — `4c5e47693f6482d781bb1bbb23886044d5606b65`** |
| 6 | Qualify exact Python/Node/browser dependencies, versions, licenses, wheels, locks, tooling, and supported environments before M1 implementation | **Complete — PASS; independent audit PASS with no findings; dedicated qualification commit records package** |

## Pre-M1 qualification control surface

- Tool/runtime baseline: `uv` 0.12.1 with universal `uv.lock`; standard GIL-enabled
  CPython 3.11–3.14 on macOS arm64/Linux x86_64; Node 24.18.1 with npm 11.16.0 and
  `package-lock.json`.
- Dependency baseline: exact direct dependencies are recorded in `pyproject.toml` and
  `package.json`.
- Browser baseline: Playwright 1.62.1; Chromium 151 revision 1234; Firefox 153 revision
  1538; WebKit 26.5 revision 2336.
- Passing technical evidence: eight wheel-only Python/platform cells; native macOS
  checks; full-lock Python audit 90 of 90 with 0 vulnerable distributions; npm audit
  0 vulnerabilities; no unknown licenses; invalid/missing registry signatures 0;
  three-browser local launch/render.
- Explicit controls: `nanoid` 3.3.17 is a documented security override; the only two
  `fsevents` install scripts are denied.
- Formal qualification controls: independent audit **PASS with no findings**; this
  immutable qualification commit records the package. The first native Linux hosted-CI
  run separately gates later Linux behavioral, statistical, performance, and release
  claims.
- M1 state: **COMPLETE**; all ten items, full suite, independent milestone audit, and
  checkpoint `21af7d994e0389d474bd21df0adaeb8d6b586901` pass.
- M2 state: **COMPLETE**; all eight items and the one full suite pass; independent audit
  returned PASS WITH LIMITATIONS with no remaining findings; checkpoint
  `744a07da5a9cd517a829c8a125eaf734d70e842d` records the package under the
  focused-item cadence.
- M3 state: **FOUNDATION READY**; D118/ADR-0010 was owner-accepted on 2026-08-10
  under D112 and implementation begins after the dedicated gate-closure checkpoint.

## Worktree-artifact disposition

Complete 2026-08-08. The approved untracked `engineering-docs-site/` starter was
removed intact from the worktree and quarantined outside it; the retained
`docs/equity-risk-engine-design.html` remains the offline reference. The temporary
quarantine location is operational and is intentionally not recorded in the baseline.

## Owner confirmation record

On 2026-08-08 the project owner confirmed that the Equity Risk Engine design
requirements in candidate baseline commit
`b4aed678ebe3ca518fb6676eb991702894fe9047` are finalized and directed this separate
gate closure. Do not begin application implementation until the gate-closure commit is
verified, the dependency independent audit passes, and the qualification commit is
created and verified. That condition was satisfied. Milestone 1 is complete at
checkpoint `21af7d994e0389d474bd21df0adaeb8d6b586901`; Milestone 2 is complete under
D109/D110, with all eight items, the full suite, focused audit remedies, independent
PASS WITH LIMITATIONS re-audit, and checkpoint
`744a07da5a9cd517a829c8a125eaf734d70e842d` passing. M3 is READY under
owner-accepted D118/ADR-0010 after its dedicated gate-closure checkpoint.
