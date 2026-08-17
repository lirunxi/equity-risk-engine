# Accepted Milestone Backlog

- Status: **Accepted Release 1 backlog; Phase 0 complete 2026-08-08**
- Confirmed design baseline: `b4aed678ebe3ca518fb6676eb991702894fe9047`
- Design-finalization gate: **CLOSED 2026-08-08** by commit
  `4c5e47693f6482d781bb1bbb23886044d5606b65`
- Dependency qualification: **PASS — technical checks and mandatory independent audit
  pass; dedicated qualification commit records the package**
- Milestone 1: **COMPLETE — all ten items, full suite, independent milestone audit,
  and checkpoint `21af7d994e0389d474bd21df0adaeb8d6b586901` pass**
- Milestone 2: **COMPLETE — M2-001–M2-008, full suite, independent audit PASS WITH
  LIMITATIONS with no remaining findings, and checkpoint
  `744a07da5a9cd517a829c8a125eaf734d70e842d` passes under D109/D110**
- Milestone 3: **COMPLETE — M3-001–M3-008, exactly-once full suite, independent audit
  PASS WITH LIMITATIONS with no remaining findings after focused remedies, and the
  single milestone checkpoint `c2babf913db8cc3ec05ef9f3f5b5e0b5538a4b70` pass
  under D110/D112**
- Milestone 4: **COMPLETE — M4-001–M4-008, the exactly-once full suite, the formal
  all-model performance campaign, and the independent milestone audit pass; the
  audit's two findings were resolved by focused remedies and a focused re-audit that
  returned PASS WITH LIMITATIONS with no findings; this milestone-closure commit is
  the single M4 checkpoint and its exact hash is reported after Git creates it**
- Milestone 5: **COMPLETE — M5-001–M5-006, full suite, focused audit remedies and
  PASS WITH LIMITATIONS final audit; checkpoint
  `dee891bb292d1436e635e23221dd0c1452ebce7c` records the package**
- Milestone 6: **COMPLETE — M6-001–M6-008, one full suite, focused remedies, final
  independent PASS WITH LIMITATIONS audit with no findings, and checkpoint
  `f1fc3545db14b953448dca9079a94a541302d9ea` pass**
- Standing decision authority: **D123 — Main Agent accepts every in-scope Release 1
  decision without individual owner approval; D122 is accepted exactly as recommended**

The items below are the accepted replacement backlog. They preserve the unaffected
DR-01–DR-07 controls and put the contract spine, acquisition, valuation, local API,
and minimal accessible workflow ahead of market-model work. Exact dependency manifests
and locks are formally qualified: technical checks and the mandatory independent audit
pass, and qualification commit `15c96cc4388564868fe15abee900616dc870b490` records
the package. All ten M1 items, the full suite, independent milestone audit, and
checkpoint `21af7d994e0389d474bd21df0adaeb8d6b586901` are complete. M2 followed D109's
focused-item cadence; all eight items, the single full suite, focused audit remedies,
PASS WITH LIMITATIONS re-audit with no remaining findings, and checkpoint
`744a07da5a9cd517a829c8a125eaf734d70e842d` pass. M3's D112 source synthesis and
owner-accepted D118/ADR-0010 froze the protected executable identity, covariance, RNG,
reconciliation, and statistical-threshold decisions. All eight M3 items and their
focused tests are complete. The exactly-once full suite passed 492 Python tests at 88%
coverage, all frontend gates, Playwright 9/9, and fixed million-scenario convergence
evidence. D119/ADR-0011 resolved the audit-discovered evaluation-path collision. After
focused remedies, the independent audit returned PASS WITH LIMITATIONS with no
remaining findings; checkpoint `c2babf913db8cc3ec05ef9f3f5b5e0b5538a4b70` records
the single accepted M3 package. The M4 Foundation Entry Gate found no conflict in the
accepted financial methods, but exact numerical, identity, public-schema, tail-source,
and applicability decisions required a protected decision record. The owner accepted
D120/ADR-0012 on 2026-08-10; its focused independent contract re-audit passed with no
findings, and the synchronized M4 foundation is READY. During M4-001, owner-accepted
D121 resolved D120's only implementation-discovered §6 contradiction by adding the
required non-null fitted-model lineage to both v2 tail tables without changing their
keys, immutable v1 history, migration policy, or schema version.
D122 then resolved the protected optimizer-evidence, finding-vocabulary, evaluation-
index, termination-precedence, and ARCH-LM numerical gaps found at the M4-002 boundary,
while retaining unreleased schema `2.0`, semantic version `2.0.0`, and immutable v1.
D117/[ADR-0009](../adr/0009-analytical-delta-t.md) is the accepted future-model
amendment: Student-t semantic major 2 is deterministic analytical delta-t with signed
Euler contributions and no Student-t Monte Carlo capability.

## Permanent Milestone Foundation Entry Gate

This file is the authoritative compact index of accepted milestone work. Detailed
implementation instructions belong in each milestone foundation, not here. D112
established the gate; D123 preserves it and supersedes its former individual-owner-
disposition requirement. Every future milestone must pass the Foundation Entry Gate
before its first item begins.

At entry:

1. confirm the predecessor milestone's required full suite, independent audit, and
   checkpoint;
2. synthesize all relevant accepted governance, roadmap, definition, architecture,
   decision, engineering, predecessor-interface, code, and test sources;
3. create `milestone-NN-<descriptive-slug>.md` in this directory;
4. add a milestone index entry containing the foundation link, entry status, and
   predecessor evidence; and
5. add each numbered item with only its outcome, dependencies, focused verification,
   and foundation link.

The foundation records the objective, authoritative mapping, scope/non-goals, entry
evidence, ordered work, ownership/interfaces, governing conventions, verification,
milestone-close criteria, and classified risks/assumptions/uncertainties/limitations.
Do not duplicate those instructions here and do not perform routine per-item status
updates. At closure, update only the milestone's final outcome, independent-audit
result, and checkpoint.

A faithful foundation, including any material conflict resolved under D123, becomes the
active execution baseline and its first bounded item starts without separate approval.
A non-material implementation uncertainty uses the safest established industry
practice recorded with rationale in the foundation. A genuine conflict or missing
decision affecting a financial convention, public interface/schema,
architecture boundary, security/privacy control, supported instrument/currency,
provider policy, backtesting target, model promotion or fallback policy, material
dependencies, data source or corporate-action treatment, storage contract, or release
threshold is resolved by the Main Agent under D123 and recorded only in the directly
affected authoritative source before implementation.

During an open milestone, do not repeat repository-wide source discovery. Execute from
the foundation and its mapped sources unless code, tests, or audit evidence reveals a
genuine inconsistency. The milestone prospectively exempted from D112 uses its existing
accepted plans and mapped sources as the equivalent working set.

Future milestone entries use these compact fields:

| Milestone | Foundation | Entry status and predecessor evidence | Final outcome / audit / checkpoint |
|---|---|---|---|
| `MNN` | link to `milestone-NN-<descriptive-slug>.md` | `BLOCKED`, `READY`, or exact missing evidence | recorded once at closure |

| Item | Outcome | Dependencies | Focused verification | Foundation |
|---|---|---|---|---|
| `MNN-001` | compact accepted outcome | predecessor items/contracts | smallest discriminating checks | milestone foundation link |

## Milestone 1 — Contract spine

Final outcome: **COMPLETE. All ten bounded items, the full deterministic suite,
cross-document/offline-reference synchronization, independent milestone audit, and
checkpoint `21af7d994e0389d474bd21df0adaeb8d6b586901` pass. The earlier M1-001/M1-002
focused-audit limitations remain assigned to pinned CI and contain no findings.**

| ID | Accepted work item and ownership | Depends on | Required verification |
|---|---|---|---|
| M1-001 | **COMPLETE; AUDIT PASS WITH LIMITATIONS, NO FINDINGS.** D108 fixed-domain versioned session/calendar, aware-instant, exact-decimal, identifier, canonicalization, and order primitives | approved DR-09 package plus owner-accepted D108 | 39-test full suite, final gates, synchronized docs/offline reference, and focused audit pass; wider runtime matrix remains assigned to pinned CI |
| M1-002 | **COMPLETE; AUDIT PASS WITH LIMITATIONS, NO FINDINGS.** Typed status, finding, error, capability, evidence-mode, and failure-policy vocabulary plus pure precedence/transition policy | M1-001 | first-audit findings corrected; 25 focused/64 full tests, 100% focused-module/99.47% package coverage, synchronization, local gates, and focused re-audit pass; wider matrix assigned to pinned CI |
| M1-003 | `RETAIL_WEIGHT_PORTFOLIO_V1` intent: positive USD amount, 1–100 distinct ticker/weight rows, exact 100%, no silent normalization/cash residual | M1-001–002; D088–D089 | 1/100 boundary, amount precision, exact sum, duplicate/zero/negative/unsupported/ambiguity fixtures |
| M1-004 | Retained immutable quantity-snapshot research boundary and explicit separation from retail intent/static-weight semantics | M1-001–003; retained D031–D033 | long/short/cash, no mode pooling, mode/identity mismatch fixtures |
| M1-005 | Provider-neutral resolution and nondeterministic `MARKET_DATA_ACQUISITION` workflow interfaces, provider-policy identity, distinct `acquisition_request_id`/`acquisition_attempt_id`, and typed failures | M1-001–002; D089–D093 | exact/ambiguous/inactive resolution, identical-request/different-response, response-order/hash, retry/attempt fixtures using synthetic adapters |
| M1-006 | Canonical market/portfolio snapshot contracts; closed `historical_mode`; provider/archive `history_origin`; cutoff/issue/deadline semantics | M1-003–005; D092 | future/revision/vintage/correction, `market_data_cutoff`/`forecast_issued_at`/next-open, evidence-label, incompatible-mode fixtures |
| M1-007 | Calculation/attempt/result envelope, seal/checksum/compatibility/source-cell identity, and immutable partial/cancel behavior | M1-001–006; retained D039–D043, D066–D067; D105 | mutation/order, retry, cancellation, partial, schema/identity/checksum fixtures |
| M1-008 | Documented application workflow and versioned local API resource/state/error boundary with no financial math | M1-002–007; D094, D104–D105 | request/state/error/cancel/retry/sealed-only-read contract fixtures; no executable schema yet |
| M1-009 | Presentation/read-model contract, progressive disclosure, sealed-cell reconciliation, prohibited claims, and accessibility states | M1-002, M1-007–008; D102–D103 | source-cell, warning/availability, keyboard/chart-alternative/state fixtures against static data |
| M1-010 | Shareable synthetic fixture catalog and deterministic in-memory provider/application adapters covering the full contract spine | all prior | byte/logical reproducibility, no-network, no-secret, no-licensed-data, boundary/adversarial catalog review |

No production provider, runtime web surface, market model, VaR/ES estimator, stochastic
simulation, backtest, or full report belongs in M1.

## Milestone 2 — Acquisition and valuation vertical slice

Final outcome: **COMPLETE. All eight bounded items and the single milestone suite pass.
The mandatory independent audit's material findings were corrected with affected
focused tests; focused re-audit returned PASS WITH LIMITATIONS with no remaining
findings. The limitations are exact Node/npm and wider platform evidence assigned to
pinned CI, deliberately absent live-provider/real-credential/native-store acceptance,
and three-engine 320-CSS-pixel reflow in place of non-portable zoom automation. This
milestone checkpoint records the accepted package.**

| ID | Accepted work item | Required verification |
|---|---|---|
| M2-001 | D111 `OPENFIGI_TIINGO_COMMON_STOCK_RESOLUTION_V1` plus `TIINGO_EOD_V1` wire adapter, exact common-stock/user-SPY rejection and pinned-system-SPY resolution, bounded connection/retry/quota/rate-limit behavior, dual-source lineage, and attribution | synthetic/shareable two-source contract fixtures; taxonomy/mismatch/auth/rate-limit/quota/timeout/TLS/redirect/malformed/oversize failures |
| M2-002 | `TIINGO_CREDENTIAL_CUSTODY_V1`: allowlisted OS credential-store path, explicit session-only fallback, secret-free unverified status, dedicated ephemeral setup boundary, and opt-in `EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN` path | synthetic backend success/unavailable/write/read/delete failures and precedence; token absent from every other request, URLs, browser persistence, echoes, logs, exceptions, hashes, manifests, reports, fixtures, and commits |
| M2-003 | D114 finalized-session cutoff, separate forecast issue/forward-seal deadline, immutable correction/replay lineage, digest/scope/provider cache validation, and explicit stale-cache consent with exact Eastern offer/consent expiry at the earlier of three completed sessions or seven calendar days | pre/post-cutoff, late/research-only forecast, next-open deadline, correction/replay, outage, cache corruption/state/scope/expiry/delayed-consent, no provider-mixing fixtures |
| M2-004 | Raw-response sealing and deterministic canonical raw/adjusted prices, actions, resolution, and snapshot identity | response-row-order invariance, split/dividend/correction/missing-history and digest fixtures |
| M2-005 | Adjusted-total-return log returns, aligned intersections, and no-fill/future-data controls | hand returns, gaps, late/revised vintage, calendar/alignment fixtures |
| M2-006 | Exact current/static-weight allocation and frozen-within-horizon scenario valuation; retained one-session raw-close/action D025 HPL plus separate ten-session provider-reinvested total-return realization | hand allocation/valuation; dividend-before-terminal/later-price-move; no cross-holding rebalancing; horizon identity/ledger separation fixtures |
| M2-007 | Loopback application workflow/API vertical slice from provider connection/credential setup and intent resolution through stale consent/cancellation and exact sealed-attempt reads | Host/Origin/CSRF/CSP, typed state/error/cancel/retry, credential isolation, sealed-only read, network-disabled downstream tests |
| M2-008 | Minimal accessible portfolio-builder flow with resolution, validation, progress, and sealed-input review | keyboard/screen-reader/contrast/reflow/focus/error-summary/responsive success/failure/stale/cancel flows |

## Milestone 3 — Risk primitives and baseline models

| Milestone | Foundation | Entry status and predecessor evidence | Final outcome / audit / checkpoint |
|---|---|---|---|
| `M3` | [M3 foundation](milestone-03-risk-primitives-and-baseline-models.md) | **READY** — M2 suite/audit/checkpoint `744a07da5a9cd517a829c8a125eaf734d70e842d` pass; D118/ADR-0010 owner-accepted 2026-08-10 under D112 | **COMPLETE** — M3-001–M3-008 and exactly-once full suite pass; final independent audit **PASS WITH LIMITATIONS**, no remaining findings after focused remedies; checkpoint `c2babf913db8cc3ec05ef9f3f5b5e0b5538a4b70` records the package |

| Item | Outcome | Dependencies | Focused verification | Foundation |
|---|---|---|---|---|
| `M3-001` | Finite scenario/weight records, weighted inverse-CDF VaR, exact-tail-mass ES, and retained boundary evidence | accepted D045–D048; owner-accepted D118 | hand unequal/equal/tied/fractional/all-profitable tails; finite/weight/order/flooring failures | [M3](milestone-03-risk-primitives-and-baseline-models.md) |
| `M3-002` | Project-owned Ledoit–Wolf scaled-identity covariance and ordered fail-closed matrix health | M3-001; D049; owner-accepted D118 | independent direct formula; every threshold both sides; no clip/jitter/substitution/reuse/drop | [M3](milestone-03-risk-primitives-and-baseline-models.md) |
| `M3-003` | Closed typed model protocol, capabilities, findings/outcomes, and stable model/fitted identities | M3-002; D030/D039–D043/D074; owner-accepted D118 | golden preimages/IDs, mutation/collision, pair/applicability/lineage/layer failures | [M3](milestone-03-risk-primitives-and-baseline-models.md) |
| `M3-004` | Valuation-owned analytical exposure and delta-normal VaR/ES/signed Euler contributions | M3-002–003; M2 valuation; owner-accepted D118 | one/two asset, hedge/cash/group/zero/negative variance, raw reconciliation, no scenarios | [M3](milestone-03-risk-primitives-and-baseline-models.md) |
| `M3-005` | Canonical PCG64DXSM semantic streams, scenario IDs/order, and batch-invariant float64 normal draws | M3-003; D050; owner-accepted D118 | golden streams; seed bounds; purpose/date/replication separation; model/worker/batch invariance | [M3](milestone-03-risk-primitives-and-baseline-models.md) |
| `M3-006` | Normal-MC scenario validation with twenty-replication precision/status evidence | M3-001–005; D075; owner-accepted D118 | allocation/order/weights/tails/status/SE/interval/tolerance/replay/applicability | [M3](milestone-03-risk-primitives-and-baseline-models.md) |
| `M3-007` | Fixed synthetic analytical convergence ladder with moment/covariance and improvement evidence | M3-004/M3-006; owner-accepted D118 | 100k/250k/1m ladder, three-SE/two-percent/materiality, six-SE moments/covariance, half-width reduction | [M3](milestone-03-risk-primitives-and-baseline-models.md) |
| `M3-008` | One-session plain HS through shared valuation/risk, scenario ES contributions, and compatible sealed baseline results | M3-001–007; M1 seal; M2 returns/valuation | unchanged date rows/equal weights/no RNG, no-lookahead, tails/contributions, schemas/keys/seal/network isolation | [M3](milestone-03-risk-primitives-and-baseline-models.md) |

M3 closed under D110/D112 after one full suite, one independent milestone audit with
focused remedies/re-audit, and checkpoint
`c2babf913db8cc3ec05ef9f3f5b5e0b5538a4b70`.

## Milestone 4 — Advanced and multi-horizon models

| Milestone | Foundation | Entry status and predecessor evidence | Final outcome / audit / checkpoint |
|---|---|---|---|
| `M4` | [M4 foundation](milestone-04-advanced-and-multi-horizon-models.md) | **READY** — M3 full suite/audit/checkpoint `c2babf913db8cc3ec05ef9f3f5b5e0b5538a4b70` pass; accepted D120–D126 and ADR-0012 govern execution | **COMPLETE** — M4-001–M4-008 and the exactly-once full suite pass; formal warm-up plus three-cold-run performance campaign passes; final independent audit **PASS WITH LIMITATIONS**, no findings after focused remedies/re-audit; this closure commit is the single checkpoint and its exact hash is reported after creation |

| Item | Outcome | Dependencies | Focused verification | Foundation |
|---|---|---|---|---|
| `M4-001` | Exact M4 registry, horizons, configuration/fitted/scenario/component identities, applicability/failure vocabulary, and closed nested public schema generation 2.0; no model math | D120–D122; M3 contracts; D119 layout | golden preimages/IDs; capability/count matrix; v1-read/v2-write/no-mix; exact nested schema/key/nullability/path and rejection fixtures | [M4](milestone-04-advanced-and-multi-horizon-models.md) |
| `M4-002` | Deterministic zero-mean per-factor GJR-GARCH Gaussian-QMLE, exact rank-aware diagnostics, and sole explicit symmetric-GARCH warning fallback | M4-001; D122; qualified NumPy/SciPy | hand objectives/recursions; starts/optimizer/constraints/termination; exact ARCH-LM rank/degeneracy behavior; diagnostics/warnings/fallback/failures | [M4](milestone-04-advanced-and-multi-horizon-models.md) |
| `M4-003` | Complete aligned raw/centered/unit-sample-variance residual state and immutable FHS fit identity | M4-002; return/fitted contracts | denominator/reconciliation/order/hash; missing/zero/non-finite/gap/future/stale failures | [M4](milestone-04-advanced-and-multi-horizon-models.md) |
| `M4-004` | Deterministic FHS 1D exact residual-row enumeration through shared valuation/risk/tails/contributions and source clusters | M4-001–M4-003; M3 risk/valuation | count/order/IDs/weights/grid/tails/contributions/clusters; no RNG/count/drift; replay invariance | [M4](milestone-04-advanced-and-multi-horizon-models.md) |
| `M4-005` | Exact recursive FHS 10D enumeration of 1,241 blocks from the latest 1,250 consecutive sessions | M4-004 | hand ten-step states; exact block/gap/tail arithmetic; no wrap/scaling/rebalancing; partial behavior | [M4](milestone-04-advanced-and-multi-horizon-models.md) |
| `M4-006` | Mandatory direct-HS 10D control on the identical source window, separately identified and never substituted/averaged | M4-005; M3 HS; shared valuation | same-window observed-row/count/order/weight/terminal-value/source evidence; distinct identity; required-pair failure | [M4](milestone-04-advanced-and-multi-horizon-models.md) |
| `M4-007` | Covariance-matched Student-t fit/profile and analytical delta-t VaR/ES/signed Euler with no stochastic capability | M4-001; M3 covariance/exposure/contributions | likelihood/bounds/profile/recovery; scale/formulas/Euler; N/A/rejected stochastic fields; no fallback | [M4](milestone-04-advanced-and-multi-horizon-models.md) |
| `M4-008` | Coherent v2 all-model seal/read validation and accepted three-run all-model time/RSS evidence | M4-001–M4-007; seal/persistence/performance contracts | all-method package/tamper/partial/network/no-recompute plus deterministic 300-second/4-GiB reference gate | [M4](milestone-04-advanced-and-multi-horizon-models.md) |

M4 closed after one full suite, one independent milestone audit, focused remedies and
the required focused re-audit, a passing formal performance campaign, and this single
milestone checkpoint. The remaining limitation is wider pinned-runtime and installed-
wheel evidence assigned to CI/M7; it is not missing M4 behavior.

## Milestone 5 — Complete retail dashboard

| Milestone | Foundation | Entry status and predecessor evidence | Final outcome / audit / checkpoint |
|---|---|---|---|
| `M5` | [M5 foundation](milestone-05-complete-retail-dashboard.md) | **READY** — M4 suite/audit/formal campaign and checkpoint `560b46c61ef409a0a08f0c62f242fee5d21960b1` pass; D127–D134/ADR-0013 accepted under D123 | **COMPLETE** — exactly-once full suite PASS; mandatory audit remedies and focused re-audits complete; final audit recommendation **PASS WITH LIMITATIONS** with no findings; one milestone-close checkpoint records this package and its exact hash is reported after Git creates it |

| Item | Outcome | Dependencies | Focused verification | Foundation |
|---|---|---|---|---|
| `M5-001` | Closed append-only retail schemas/89-row registry, exact lineage/source cells, compact bounded dashboard/report API models and resource inventory | D127–D129; M1/M2 contracts; M4 v2 reader | registry/keys/lineage/independent 524,288-code-point and UTF-8-byte bounds; JSON/Parquet exact reads; legacy compatibility; API inventory; no math | [M5](milestone-05-complete-retail-dashboard.md) |
| `M5-002` | Sealed `RETAIL_ANALYTICS_V1`, holdings/correlation/context and all stored display-derived cells | M5-001; M2 snapshots/returns; M4 results | hand windows/formulas/failures; no-fill/look-ahead; availability; deterministic bytes | [M5](milestone-05-complete-retail-dashboard.md) |
| `M5-003` | Exact reconciled six-section `DASHBOARD_RESPONSE_V1` projection | M5-001–002; M1-009 | full/partial/warning goldens; every cell; claims/order/accessibility; no math/network | [M5](milestone-05-complete-retail-dashboard.md) |
| `M5-004` | Exact-attempt dashboard and safe report-render/content loopback resources | M5-003; D115 | success/failure/tamper/multi-attempt; report identity/download; security/no-provider/no-path | [M5](milestone-05-complete-retail-dashboard.md) |
| `M5-005` | Complete responsive accessible browser results experience | M5-003–004; D116 | state/reload/report Vitest; three-engine keyboard/axe/contrast/reflow/motion/chart alternatives | [M5](milestone-05-complete-retail-dashboard.md) |
| `M5-006` | Deterministic self-contained reconciled sealed retail report | M5-003–005; generic seal; Jinja2 | deterministic/escaped/script-free HTML; anchors/cells/source isolation/network/performance | [M5](milestone-05-complete-retail-dashboard.md) |

M5 is accepted automatically under D123. Its only retained limitations are managed-
macOS descendant-process observation and the wider pinned-runtime/installed-wheel
boundary assigned to CI/M7; neither is missing M5 behavior.

## Milestone 6 — Professional backtesting

| Milestone | Foundation | Entry status and predecessor evidence | Final outcome / audit / checkpoint |
|---|---|---|---|
| `M6` | [M6 foundation](milestone-06-professional-backtesting.md) | **COMPLETE** — M5 suite/audit and checkpoint `dee891bb292d1436e635e23221dd0c1452ebce7c` passed; D135–D153 accepted under D123 | **ACCEPTED under D123** — M6-001–M6-008 complete; the one full suite plus D148 focused performance evidence, final affected 205-test set, and final independent **PASS WITH LIMITATIONS** re-audit close with no findings; the closure commit containing this row is the single checkpoint and its exact hash becomes the M7 predecessor |

| Item | Outcome | Dependencies | Focused verification | Foundation |
|---|---|---|---|---|
| `M6-001` | Generation-2 executable types, identities, schemas, paths/keys, compatibility catalog, and backtest semantic-stream identity with no runtime behavior | D135; shared domain/model/seal contracts | canonical goldens; enum/applicability; exact schema/path/key/metadata; v1 prohibition; stream-domain isolation; M4/M5 invariance | [M6](milestone-06-professional-backtesting.md) |
| `M6-002` | Inclusive protocol/origin schedule, one-/ten-session targets, exact candidates, forward/replay timing, every-session fits, cache/resume/retry graph | M6-001; calendar/provenance/M4 model API | calendar edges; cutoff/no-look-ahead; child IDs; exact cache only; no latest/stale; resume/retry; unsupported pairs | [M6](milestone-06-professional-backtesting.md) |
| `M6-003` | Separate snapshot-bound 1D action-aware HPL and 10D adjusted-return realization children plus immutable pending/failure ledgers | M6-001–002; M2 valuation | hand actions/returns; distinct RunTypes/values; tenth-session delay; counts/gaps; no pool/relabel/mutate/future data | [M6](milestone-06-professional-backtesting.md) |
| `M6-004` | One-session exceptions, boundary evidence, CP/LR finite-sample references, proper scores, stationary bootstrap, Holm comparisons, rolling/regimes/classes | M6-003; D061–D064 | independent math/edge fixtures; deterministic adaptive streams; gaps; synthetic properties; regime no-look-ahead; thresholds/claims | [M6](milestone-06-professional-backtesting.md) |
| `M6-005` | Ten-session overlap-aware segments/bootstrap, complete same-origin pairs, ten immutable-index cohorts, origin counts, and tiers | M6-003–004; D101 | no gap crossing; segment/block rules; cohort non-renumbering; tier edges/empty cap; no pooled iid/ES pass/promotion | [M6](milestone-06-professional-backtesting.md) |
| `M6-006` | Immutable evaluation/evidence snapshots, terminal reconciliation, one-way holdout, eligibility assessment, and separate D123 governance record | M6-004–005; attempts/seals | predecessor immutability; pending block; all gates/transitions; runtime promotion prohibition; static/replay/10D ineligibility | [M6](milestone-06-professional-backtesting.md) |
| `M6-007` | Exact v2 JSON/Parquet write/read/seal, partitions, cross-package validation, source cells, and compatibility dispatch | M6-001–006; generic persistence | deterministic round trips; schema/key/lineage/digest tamper; partial/failure; no v1 manufacture; M4/M5 compatibility | [M6](milestone-06-professional-backtesting.md) |
| `M6-008` | Exact joined V2 dashboard/API/browser/reviewer report from independently sealed M5 current-risk and M6 backtest sources | M6-007; M5 presentation/API/browser/report | scope/digest join; every source cell; V1 compatibility; partial/claims/security; deterministic report; Vitest/three-engine accessibility | [M6](milestone-06-professional-backtesting.md) |

M6 is accepted automatically under D123 at checkpoint
`f1fc3545db14b953448dca9079a94a541302d9ea`. Its retained limitations are the wider pinned
runtime/OS/wheel matrix assigned to M7/CI and the local offline-reference visual
timeout; neither represents missing M6 behavior.

## Release 1 Feature Integration Gap Gate — closed before M7

| Item | Outcome | Dependencies | Focused verification | Plan |
|---|---|---|---|---|
| `LOCAL-MVP-001` | **HISTORICAL / SUPERSEDED AT COMPOSITION LAYER** — retained evidence for the D155/D156 one-origin checkpoint | D155–D160; completed M2–M6 contracts | prior focused and live-provider evidence remains valid for what it tested; it does not close D161 | [Local MVP Integration](local-mvp-integration.md) |
| `R1-FIG-001` | **IMPLEMENTED / VERIFIED** — D156 is replaced by the unchanged full eligible M6 multi-origin walk-forward composition | D161; M3–M6 engines | 41-origin/1,250-row no-look-ahead and full synthetic HTTP/dashboard/report evidence pass | [Feature Integration Gap Gate](release-1-feature-integration-gap-gate.md) |
| `R1-FIG-002` | **COMPLETE; AUDIT PASS WITH LIMITATIONS, NO FINDINGS** — D163 makes cancellation/result commit atomic, restores exact workflows/stale consent after reload, and retains safe async-failure details | D161; D163; M2 workflow/API/UI | forced race, focused HTTP, 19 component/error, and 6 three-browser remedy cases pass; live browser auto-opened the terminal attempt; focused re-audit passes | [Feature Integration Gap Gate](release-1-feature-integration-gap-gate.md) |
| `R1-FIG-003` | **IMPLEMENTED / VERIFIED** — exact process-local acquisition cache, matching failed-fresh offer, D114 consent, resume, and freshness lineage are connected | D161; D114/M2 freshness | matching scope/expiry/consent/restart/failure/no-secret focused evidence passes | [Feature Integration Gap Gate](release-1-feature-integration-gap-gate.md) |
| `R1-FIG-004` | **COMPLETE; AUDIT PASS WITH LIMITATIONS, NO FINDINGS** — complete dashboard/report population and real-provider journey pass | D161; D162; M5/M6 presentation | one full-suite/remedy cycle, real AAPL browser/report, exact live evidence, and focused re-audit pass | [Feature Integration Gap Gate](release-1-feature-integration-gap-gate.md) |

D155 no longer controls delivery. D161's four integration items are implemented and
verified. The first audit returned FAIL; its D163 remedies pass focused checks, and the
focused independent re-audit returned PASS WITH LIMITATIONS with no remaining findings.
The checkpoint containing this closure record is the single pre-M7 predecessor. It is
not a release certification or an external-gate pass.

## Milestone 7 — Hardening and Release 1

| Milestone | Foundation | Entry status and predecessor evidence | Final outcome / audit / checkpoint |
|---|---|---|---|
| `M7` | [M7 foundation](milestone-07-hardening-and-release-1.md) | **ACTIVE FROM THE CLOSED D161 INTEGRATION CHECKPOINT** — the integration suite, live journey, focused re-audit, and checkpoint pass; M6 predecessor evidence remains valid | **NOT COMPLETE / NOT PASSED** — coherent prior hardening is preserved; unresolved audit and external release gates remain not passed |

D161 restores the original completion objective, and its feature-integration predecessor
is now closed. The item definitions below are active; no release-evidence implementation
or workflow presence may be represented as an external gate, audit, certification, or
publication pass without the required evidence.

| Item | Outcome | Dependencies | Focused verification | Foundation |
|---|---|---|---|---|
| `M7-001` | Executable release manifest/checksum/source contract, complete schema/format registry and compatibility dispatch, zero-current-migration contract, and no-delete retention classification | D154; existing persistence/report readers | golden contracts; all schema/format coverage; v1/v2 invariance; mixed/unknown/higher-minor; no-target migration; exhaustive retention | [M7](milestone-07-hardening-and-release-1.md) |
| `M7-002` | Reproducible sdist/wheel, installed-package verification, exact dependency/build/runtime/SBOM/license/vulnerability evidence, and retained supported-matrix automation | M7-001; ADR-0003; locks/CI | distribution hashes/contents/imports; lock/metadata drift; 8 Python cells; Node/browser; shareability | [M7](milestone-07-hardening-and-release-1.md) |
| `M7-003` | Retained provider/license/credential/freshness, loopback/API/browser security/privacy/accessibility, secret scrub, and post-seal network-isolation evidence | M7-001–002; M2/M5/M6 | synthetic provider/custody attacks; Host/Origin/CSRF/CSP/storage; network denial; three-engine accessibility | [M7](milestone-07-hardening-and-release-1.md) |
| `M7-004` | Canonical FHS/direct-HS/delta-normal/delta-t/normal-MC and 1/2/4-worker conformance evidence | M7-001–002; M3/M4 references | known values; 1,241 blocks; Euler; convergence/precision; logical-output identity; tamper/drift | [M7](milestone-07-hardening-and-release-1.md) |
| `M7-005` | Exact multi-phase `RETAIL_PERFORMANCE_BUDGET_V1` campaign with retained process measurements | M7-003–004; M4/M5/M6 harnesses | unchanged acquisition/quota/calculation/dashboard/render/interaction/report time/RSS/network/determinism gates | [M7](milestone-07-hardening-and-release-1.md) |
| `M7-006` | Complete synthetic 1D/10D walk-forward evidence and deterministic fully reconciled joined V2 reference report | M7-003–005; M6 graph/report | schedule/stats/holdout/seals/source cells/report bytes/layout/offline/tamper | [M7](milestone-07-hardening-and-release-1.md) |
| `M7-007` | Create-new immutable release bundle, manifest/checksum/shareability validation, and truthful readiness preflight | M7-001–006 | bundle determinism; tag/commit/clean tree; paths/symlinks/file set/mutation/secrets; clean reproduction | [M7](milestone-07-hardening-and-release-1.md) |
| `M7-008` | Clean reproduction, immutable rollback/hotfix drills, final risk review, full suite, independent audit, D123 disposition, and checkpoint | M7-001–007 | prior-byte preservation; new identities; blockers; no High/Critical; exact milestone-close evidence | [M7](milestone-07-hardening-and-release-1.md) |

## Priority rule

1. contract, identity, time, evidence-mode, and failure truth;
2. governed acquisition and credential/license containment;
3. deterministic valuation and network-isolated sealed inputs;
4. local API/dashboard orchestration and accessibility without financial math;
5. risk primitives and independent baselines;
6. deterministic FHS, direct-HS control, analytical delta-t, and multi-horizon evidence;
7. overlap-aware backtesting, hardening, release evidence, and synchronized audit.
