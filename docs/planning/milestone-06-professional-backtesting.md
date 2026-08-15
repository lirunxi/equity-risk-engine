# Milestone 6: Professional Backtesting

## Status and Foundation Entry Gate

- Foundation status: **COMPLETE — M6-001–M6-008 and D135–D153 accepted under D123**
- Prepared: 2026-08-14
- Predecessor checkpoint: `dee891bb292d1436e635e23221dd0c1452ebce7c`
- Predecessor outcome: M5-001–M5-006 complete; exactly-once full Python/frontend/
  browser suite passed; the mandatory independent audit's material findings were
  remedied with affected focused tests; final focused re-audit returned **PASS WITH
  LIMITATIONS** with no findings; the one M5 checkpoint is clean.
- Retained predecessor limitations: managed-macOS descendant-process observation and
  wider pinned-runtime/installed-wheel evidence remain assigned to CI/M7. Neither
  hides missing M5 behavior or blocks M6.

The entry review synthesized the accepted backtesting definition, DR-06/DR-09,
architecture contracts, M4 model interfaces, M5 source-cell/dashboard/report
interfaces, current code, and tests. It found no disagreement in the accepted
financial or statistical formulas. It found protected executable gaps in realization
run type, backtest schema generation, replay timing, stream identity, candidate
registry, and two-package presentation reconciliation. D135 resolves those gaps
conservatively in ADR-0014. D136 later clarifies the unrealized pending/source-payload
boundary before M6-003, and D137 freezes exact one-session numerical, stream-manifest,
and consecutive-inference semantics before M6-004. D138 freezes ten-session paired
scope, segment, cohort, and tier-cap evidence before M6-005. D139 freezes the exact
joined V2 dashboard/report contract before M6-008. D140 freezes physical package
ownership, package-local catalogs, logical table digests, self-cycle-free joins, and
status/artifact rules before M6-007. D141 freezes the complete protocol lock,
cross-package references/count equations, terminal diagnostic evidence, six-candidate
gate assessment, irreversible holdout, and offline governance boundary before M6-006.
During M6-008 integration, D142 assigns the four-state aggregate interpretation and
nine ordered presentation-block availability/reason/interpretation rows to sealed
Backtesting evidence so the joined presentation never infers user-facing meaning.
The same integration review records D143, adding the two omitted checksum-manifest
digests to the first unreleased joined-source schema and restoring D139's complete
exact-source identity without changing package ownership or any financial value.
Final persistence integration records D144: the complete promotion assessment is a
separate post-evidence JSON-only package because sealed-evidence and audit references
cannot truthfully exist inside the evidence bytes they identify. This preserves all
six candidates, eleven gates, runtime-only states, and offline human governance while
removing the immutable self-cycle.
The first real M6-008 sealed-graph integration records D145: the joined scope now
commits the current-risk vintages and modes separately from the backtest vintage
domain and modes. It therefore validates both sources without deriving a missing M5
domain or requiring intentionally different temporal modes to compare equal.
The same integration records D146: a fully validated sealed M5 `PARTIAL` attempt may
serve as the exact current-risk source required by D139, while failed/cancelled
sources remain forbidden and the joined result stays partial without a success
headline.
The real sealed-cell projection records D147: first-unreleased V2 dashboard and report
locators admit the canonical `key=value` M6 partition segments, while V1 path
validation and every exact sealed-cell reconciliation rule remain unchanged.
The one M6 full suite records D148 in ADR-0013: an already-active qualified coverage
observer is paused only around each exact M5 hard-budget measurement and resumed before
assertions. All limits, repetitions, inputs, outputs, RSS sampling, and the separate
coverage gate remain unchanged; this prevents tracer overhead from being mislabeled as
released-product latency.
The mandatory milestone audit initially returned **FAIL** with three High and three
Medium findings. D149–D153 accepted the smallest conservative remedies: complete
derivation-bound evaluation/persistence, an executable locked comparison family
including full ten-session paired inference, sealed assessment/control-bound
governance, absolute SPY source lineage, protocol-inherited dependency locks, and
one-session public target bounds. The final focused independent re-audit returned
**PASS WITH LIMITATIONS** with no findings after exact source-inventory and recursive
evidence-isolation remedies. The already consumed full suite was not restarted.
M6 is accepted automatically under D123 and the milestone-closure commit containing
this record is its single checkpoint; Git reports the exact hash after creation.

## Objective and Intended Outcome

M6 converts the complete Release 1 risk-model set into immutable, reproducible
walk-forward evidence. It delivers:

1. an exact generation-2 protocol/schedule/forecast/realization/evaluation/evidence
   contract;
2. one-session action-aware HPL backtesting with finite-sample coverage,
   independence, scores, stationary-bootstrap, rolling, and regime evidence;
3. a separate ten-session adjusted-return ledger with overlap-aware segmented
   bootstrap, ten schedule-index cohorts, proper scores, and evidence tiers;
4. complete missing-row, retry, cache, cutoff, stream, lineage, and seal truth;
5. irreversible holdout and eligibility governance with no automated promotion;
6. exact persistence and compatibility readers; and
7. joined dashboard, browser, reviewer report, and API evidence reconciled to the
   existing M5 risk attempt and the M6 backtest attempt independently.

The intended result is diagnostic evidence a retail investor can understand and an
expert can reproduce. It is not a guarantee, a regulatory test, actual historical
performance, or an automatic model-selection system.

## Why This Follows the Market Models and Dashboard

Backtesting cannot precede stable models because a forecast must name the exact model,
fit, method, horizon, configuration, and risk value that existed at its origin.
Otherwise the engine would backfit today's implementation onto yesterday's data and
mistake revised research for forward evidence. M4 supplied those immutable model and
multi-horizon identities.

Backtesting also cannot safely populate the interface until sealed dashboard cells and
source reconciliation exist. M5 supplied the exact-attempt projection and report
contract while intentionally showing Backtesting as unavailable. M6 now adds a second
sealed evidence source through an explicit join. That ordering prevents the browser
from calculating tests, selecting a convenient attempt, or displaying a result that
cannot be traced to immutable inputs.

## Authoritative Source and Decision Mapping

| Area | Normative sources | Accepted decisions/evidence |
|---|---|---|
| Governance/cadence | `AGENTS.md`; [workflow](../engineering/development-workflow.md); [Codex playbook](../engineering/codex-playbook.md); [quality gates](../engineering/quality-gates.md) | D109, D112, D123 |
| Release 1/M6 scope | [scope](../definition/scope.md); [charter](../definition/project-charter.md); [roadmap](roadmap.md); [backlog](backlog.md); [acceptance criteria](../definition/acceptance-criteria.md) | D001-D012 as refined; D087-D107 |
| P&L and schedule | [P&L/backtesting policy](../definition/pnl-and-backtesting-policy.md); [conventions](../definition/conventions-and-glossary.md); [DR-06](design-review-06-backtesting-and-promotion.md); [ADR-0007](../adr/0007-deterministic-fhs-and-ten-session-backtesting.md) | D007, D025, D058-D065, D095-D101 |
| Model/horizon inputs | [model contract](../architecture/model-contract.md); [M4 foundation](milestone-04-advanced-and-multi-horizon-models.md); current M3/M4 code/tests | D117-D126; M4 checkpoint `560b46c...` |
| Calculation/storage | [ADR-0002](../adr/0002-calculation-attempt-and-artifact-contract.md); [result contract](../architecture/result-contract.md); generic seal/current readers | D039-D043, D066-D068, D119, D126 |
| Presentation/API/report | [ADR-0005](../adr/0005-local-retail-dashboard-and-api-boundary.md); [ADR-0013](../adr/0013-milestone-5-retail-results-contract.md); M5 code/tests | D102-D105, D115-D116, D127-D134; M5 checkpoint |
| Testing/release evidence | [testing strategy](../engineering/testing-strategy.md); [risk register](../definition/risk-register.md); [release process](../engineering/release-process.md) | deterministic/statistical and release-blocker gates |
| Executable M6 contract | [ADR-0014](../adr/0014-milestone-6-executable-backtest-contract.md) and this foundation | **D135-D147 accepted under D123** |

Later exact decisions govern shortened historical wording. D095-D101 and D117-D135
supersede references to random FHS, stochastic Student-t, pooled ten-session iid tests,
or owner-by-conversation promotion approval.

## Entry Evidence and Current State

- Git HEAD is the exact clean M5 checkpoint
  `dee891bb292d1436e635e23221dd0c1452ebce7c`.
- The exactly-once M5 suite passed 813 Python tests with 83% coverage, 37 Vitest tests,
  and 18/18 Playwright cases across Chromium, Firefox, and WebKit. It is not rerun
  during M6 item work.
- M5's final independent recommendation was **PASS WITH LIMITATIONS**, with no open
  finding after the required focused re-audit.
- All six M5 sections, exact source-cell reads, loopback resources, browser states, and
  deterministic report exist. Backtesting is explicitly unavailable and cannot be
  populated by the V1 schema.
- M4 supplies the four accepted one-session candidate methods, the two accepted
  ten-session methods, exact v2 model/fitted/evaluation identities, and sealed risk
  artifacts.
- M2 valuation already supplies separate
  `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D` and
  `STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION` records.
- Shared `RunType`, calculation/attempt/result identities, modes, provenance, calendar,
  workflow states, source-cell locators, and generic seals exist.
- `src/equity_risk_engine/backtesting/` contains only `.gitkeep`; there are no backtest
  schemas, executable rows, algorithms, packages, or tests.
- The qualified NumPy/SciPy/PyArrow/browser/Jinja toolchain already covers M6; no
  dependency or lock change is required.

## Scope

### In scope

- generation-2 backtest schemas, types, identities, paths, keys, packages, and readers;
- inclusive origin schedule, one-/ten-session target mapping, exact issue/cutoff mode,
  expected child identities, daily refit, exact fit-cache reuse, resume/retry, and
  future-data exclusion;
- one-session D025 HPL and separate ten-session adjusted-return realization children;
- complete immutable ledgers, evaluation snapshots, missing/pending/failure counts,
  gaps, common sets, and terminal evidence;
- raw/public exception semantics, boundary mass/randomization, severity, quantile/FZ0,
  Z1/Z2;
- one-session Clopper-Pearson, finite-sample LR references, stationary bootstrap,
  paired scores, rolling, and frozen SPY regimes;
- ten-session segmented bootstrap, cohorts, paired scores, complete/inferential counts,
  and fixed evidence tiers;
- holdout lifecycle, evidence eligibility, promotion assessment, and D123 governance
  record boundary;
- joined V2 dashboard/report/API/browser backtesting evidence with accessible table/text
  alternatives; and
- synthetic, deterministic, network-disabled focused/statistical evidence.

### Non-goals

- changing a market model, estimator, VaR/ES/P&L convention, horizon, provider,
  instrument/currency, corporate-action treatment, or M4/M5 artifact;
- treating replayed, reconstructed, static, or ten-session evidence as promotion
  eligible;
- actual brokerage holdings/performance, investment recommendations, traffic-light
  regulation, capital, pass/safe/accurate/proven claims, or automated promotion;
- live provider calls, real credentials, licensed raw fixtures, hosted/LAN/multi-user
  service, accounts, telemetry, trading, options, global assets, intraday data, fees,
  tax, liquidity, or market impact;
- new dependencies or lock changes; or
- M7's release bundle, provider/license/security/privacy campaign, platform matrix,
  rollback drill, tag, or external publication.

## D135 Executable Baseline

- `M6_BACKTEST_CONTRACT_V2` is the first writer/reader; unreleased `.v1` sketches get no
  alias or migration.
- `TOTAL_RETURN_REALIZATION` is snapshot-bound and ten-session-only. HPL remains
  one-session-only.
- One protocol owns a complete, uncompressed origin schedule. Horizon is present in
  every key and aggregation.
- Forecast replay never fabricates issue time; only actual forward issue can become
  promotion evidence.
- The exact candidates, schema/table inventory, primary keys, semantic streams,
  adaptive ladders, Holm paired-score family, and presentation join are those in
  ADR-0014.
- M5 V1 remains unchanged. Joined M6 evidence returns dashboard/report V2 only when
  two exact sealed attempts and their canonical scope agree.

## Ordered Bounded Work

### M6-001 — Executable contracts and schema generation

**Outcome.** Implement D135's closed vocabulary, `TOTAL_RETURN_REALIZATION`, immutable
protocol/schedule/forecast/realization/observation/evidence identity records, exact
generation-2 JSON/Arrow schema definitions, paths/keys/partitions, compatibility
catalog, and generic backtest semantic-stream identity. This item performs no
scheduling, fit, forecast, realization, score, bootstrap, persistence write, API, or UI
behavior.

**Focused verification.** Golden canonical payloads/IDs; enum/applicability matrices;
schedule-index and horizon isolation; timing nullability; exact schema field order,
types, nullability, metadata, paths, keys, and catalog; M4/M5 invariance; stream-domain
collision/prefix-key tests; forbidden v1/pooled fields; unknown/tampered input failures.

### M6-002 — Protocol, schedule, and forecast graph

**Outcome.** Build inclusive schedules, one-/ten-session target mappings, protocol and
forecast children, exact candidate registry, forward/replay timing, every-session fit
requests, content-addressed cache/reuse, child resume/retry, and failure continuation.

**Dependencies.** M6-001; calendar/provenance/calculation contracts; M4 model API.

**Focused verification.** Weekend/holiday/early-close/bound schedules; same-origin
indexing; no target compression; cutoff/issue deadlines; provider vintage and future-
data exclusion; byte-equivalent cache hits only; no latest/stale fit; expected child
IDs; valid sealed resume and immutable failed/cancelled retry; exact candidates and
unsupported pairs.

### M6-003 — Horizon-isolated realization ledgers

**Outcome.** Adapt the existing one-session action-aware HPL and ten-session
adjusted-return valuation records into separate snapshot-bound realization children;
join them into immutable complete schedule rows with pending/failure dispositions and
count/gap reconciliation.

**Dependencies.** M6-001-M6-002; M2 realization contracts.

**Focused verification.** Hand dividend/split HPL; hand ten-session reinvested return;
distinct value/identity/RunType; shared model realization without duplication; tenth-
session delay; pending to new snapshot; missing action/close failures; no pooling,
relabeling, reconciliation, mutation, gap bridging, or future data.

### M6-004 — One-session evaluation and evidence statistics

**Outcome.** Calculate exact loss/raw/public exception records, predictive mass,
boundary streams, severity, quantile/FZ0/Z1/Z2, Clopper-Pearson, Kupiec/
Christoffersen finite-sample references, stationary-bootstrap uncertainty, paired
Holm comparisons, 60/250 rolling windows, ex-ante SPY regimes, and evidence classes.

**Dependencies.** M6-003; D061-D064; qualified NumPy/SciPy.

**Focused verification.** Independent hand math; strict/inclusive/public/tie cases;
`a/b/w` bounds; deterministic stream reconstruction and adaptive prefix ladders;
zero/all/sparse exceptions; zero-log-zero; gaps/transition counts; synthetic calibrated,
miscalibrated, heavy-tail, and clustered processes with declared tolerances; proper
scores; bootstrap blocks; Holm family; rolling gaps; regime freeze/no look-ahead;
249/250/999/1,000 boundaries; prohibited claims.

### M6-005 — Ten-session overlap-aware evaluation

**Outcome.** Build the distinct overlapping ten-session observation ledger, segmented
stationary bootstrap, same-origin paired FHS/direct-HS vectors, ten immutable-index
cohorts, score/evidence summaries, origin counts, short-segment exclusions, and fixed
diagnostic tiers.

**Dependencies.** M6-003-M6-004; deterministic FHS/direct-HS forecasts.

**Focused verification.** Complete/inferential counts; no gap crossing; segment-local
wrap and length restoration; segments below ten descriptive/excluded; base/half/double
lengths; joint vector pairing; cohort modulo and non-renumbering; empty-cohort cap;
249/250/999/1,000/2,499/2,500/4,999/5,000 tiers; explicit pooled-iid/ES-pass/promotion
inapplicability; overlap/tail-scarcity labels.

### M6-006 — Immutable snapshots, evidence, holdout, and governance

**Outcome.** Assemble immutable evaluation snapshots and terminal evidence, enforce
complete terminal disposition, reconcile every count/reference, implement one-way
holdout transitions and D065 eligibility assessment, and retain a separate Main-Agent
governance-record constructor inaccessible to product runtime.

**Dependencies.** M6-004-M6-005; generic attempts/seals.

**Focused verification.** New snapshots never edit predecessors; pending blocks
evidence; `REQUIRE_ALL_MODELS`; common complete schedule; every eligibility gate;
holdout hash and one-way transitions; changed spent protocol is exploratory; runtime
cannot emit `PROMOTED_BY_OWNER`; static/replay/10D ineligibility; no-candidate outcome;
governance record requires audit/evidence/limitations/rollback.

### M6-007 — Persistence, sealing, and compatibility

**Outcome.** Write/read every D135 JSON/Parquet artifact under exact partitions,
validate all cross-package references and deterministic bytes, seal each graph node,
and expose strict generation dispatch/source-cell reads without financial
recalculation.

**Dependencies.** M6-001-M6-006; generic seal and M4/M5 compatibility readers.

**Focused verification.** Exact schema/path/key/metadata round trips; canonical order;
year/horizon/window partitions; one-byte/schema/key/lineage/digest tamper failures;
pending/partial/failed package rules; unknown generation; no v1 manufacture; unchanged
M4/M5 reads; resumption digest checks; network disabled; deterministic logical/byte
evidence under the qualified profile.

### M6-008 — Joined dashboard, API, browser, and reviewer report

**Outcome.** Project one exact joined V2 dashboard/report from an independently sealed
M5 daily-risk attempt and M6 evaluation/evidence attempt, activate exact-attempt
loopback/API/browser states, and display timelines, counts, scores, completeness,
tiers, cohorts, interpretations, warnings, methodology, and lineage with accessible
alternatives.

**Dependencies.** M6-007; M5 source readers/browser/report; D115-D116.

**Focused verification.** Exact scope/digest join; wrong/missing/latest/mutated source
rejection; every cell reconciles by `CURRENT_RISK`/`BACKTEST`; V1 compatibility;
partial/no-headline behavior; approved wording only; API limits/security/no provider;
report deterministic/escaped/self-contained; Vitest states; Chromium/Firefox/WebKit
keyboard/axe/contrast/reflow/reduced-motion/chart-table equivalence; dashboard/report
same stored values.

## Ownership and Interface Boundaries

| Module | M6 ownership | Forbidden responsibility |
|---|---|---|
| `domain` | append-only run type/shared closed scalars only | backtest statistics or orchestration |
| `backtesting` | protocol, schedules, ledgers, statistics, streams, evidence, governance assessment | provider acquisition, portfolio valuation, persistence, UI |
| `models` | existing fit/forecast operations and immutable identities | HPL, score, test, promotion |
| `valuation` | existing horizon-specific financial realizations | forecast generation or statistical evaluation |
| `application` | child orchestration, exact repositories, joined-source selection by explicit identity | financial/statistical recomputation or latest lookup |
| `persistence` | exact v2 schemas, partitions, readers/writers, source cells, seal | repairs, fills, inference, presentation |
| `presentation` | stored-cell interpretation/formatting and two-source reconciliation | tests, scores, thresholds, promotion |
| `api` | strict exact-attempt V1/V2 translation and loopback security | attempt selection or math |
| `web` | accessible state/layout/charts/tables from API values | financial/statistical math or browser storage |
| `reporting` | deterministic joined V2 formatting/reconciliation | fitting, valuation, statistics, source mutation |

```text
sealed origin inputs
  -> model forecast child
  -> horizon-specific valuation realization child
  -> immutable evaluation snapshot
  -> backtesting-owned statistics/evidence
  -> persistence seal
  -> exact joined presentation with sealed M5 current-risk source
  -> loopback browser + deterministic reviewer report
```

No arrow from presentation, API, web, reporting, or persistence returns to a financial
or statistical calculation.

## Governing Conventions

### Financial, data, and time

- Raw P&L is gain-positive; realized loss is `-P&L`; public VaR/ES remains positive
  loss. Statistical exceptions use raw quantile `q`, never public flooring.
- One-session D025 cash/action HPL is primary. Ten-session provider-reinvested total
  return is a separate diagnostic target. Values and ledgers never reconcile or pool.
- `expected_schedule_index` belongs to the complete origin schedule; D124 source index
  belongs to input-return lineage.
- No fill, carried portfolio, inferred action, stale fit, cross-vintage pooling,
  future-date query, or latest-successful cache exists.
- Static target weights reset only at each origin, never within a horizon.

### Statistical and reproducibility

- Equality is exact stored binary64; no tolerance changes an exception.
- Randomized boundary inference never changes operational breach, VaR, ES, HPL, score,
  or visible tail event.
- All streams use explicit root seed, semantic keys, PCG64DXSM, qualified NumPy, and
  no OS/clock/global entropy. Worker order and adaptive extension do not change an
  earlier replication.
- Missing rows break transitions, rolling windows, and segments. Paired comparisons
  name the exact common set.
- One-session inference begins at 250 complete consecutive rows; promotion sample
  eligibility begins at 1,000 and targets 1,250. Ten-session tiers use only
  `inferential_origin_count`.
- Statistical screens are unadjusted diagnostics except the explicitly declared Holm
  paired-score family; neither can promote or prove a model.

### Identity, failure, security, and presentation

- Protocol, forecast, realization, evaluation, evidence, report, calculation, attempt,
  model, fitted model, and stream identities remain distinct.
- Every child/published row carries complete parent and source lineage. A mismatch,
  non-finite value, corrupt seal, unknown schema, or invalid state fails closed.
- `PARTIAL` remains visible and has no success headline. Unavailable is never zero.
- Only sealed exact-attempt reads are public. No credential, raw licensed payload,
  filesystem path, remote asset, network call, telemetry, or browser persistence
  crosses calculation/report boundaries.
- User calibration language is restricted to the four accepted tokens; no pass, safe,
  accurate, proven, recommendation, actual-performance, or regulatory claim.

## Milestone Verification and Close Criteria

While M6 is open, each item runs only its focused discriminating suite. After M6-001-
M6-008 are complete:

1. run the full project suite exactly once: Ruff, formatting, mypy, Python with
   coverage, schema/artifact checks, frontend TypeScript/ESLint/Vitest/build, and all
   Playwright engines, including declared deterministic statistical evidence;
2. obtain exactly one independent read-only M6 audit covering D135, all M6 code/diff,
   financial/sign/horizon behavior, future-data exclusion, public schemas/API,
   stochastic reproducibility, persistence/tamper, holdout/promotion, accessibility,
   security, and full-suite evidence;
3. apply the smallest D123-compliant remedy to every material finding and run only
   affected focused tests plus a focused re-audit when the higher-level audit rule
   requires it; do not run a routine second full suite;
4. verify no accidental generated artifact, secret, licensed provider payload,
   dependency/lock change, v1 manufacture, M7 release claim, or external publication;
5. update only a directly affected authoritative source for intentional code/design
   differences and refresh the offline design HTML because M6 materially adds the
   accepted backtesting architecture; and
6. record automatic D123 milestone acceptance and create exactly one M6 checkpoint,
   then start the M7 Foundation Entry Gate automatically.

## Classified Risks, Assumptions, Uncertainties, and Limitations

### Resolved material gaps

- **B-M6-01 — resolved by D135.** Generation-2 paths/schemas replace unreleased v1
  sketches without inventing a migration.
- **B-M6-02 — resolved by D135.** `TOTAL_RETURN_REALIZATION` prevents ten-session
  adjusted return from being mislabeled as HPL.
- **B-M6-03 — resolved by D135.** Forward issue and historical replay have distinct
  timing truth; replay cannot fabricate evidence.
- **B-M6-04 — resolved by D135.** The exact candidate registry excludes normal-MC as a
  backtest candidate and prevents unsupported horizon scaling.
- **B-M6-05 — resolved by D135.** Backtest stochastic keys/transforms/ladders are
  domain-separated from normal-MC and prefix-stable.
- **B-M6-06 — resolved by D135.** Holm FWER fixes the previously unnamed paired-score
  family/multiplicity policy without automated selection.
- **B-M6-07 — resolved by D135.** V2 exact two-package join populates Backtesting
  without mutating M5 or choosing a latest attempt.
- **B-M6-08 — resolved by D136.** Pending targets remain evaluation-ledger states with
  nullable child references rather than fabricated realization attempts; available
  children retain the exact M2 source payload, while gap slots/runs/lengths and
  strict-versus-reconstructed vintage eligibility remain explicit.
- **B-M6-09 — resolved by D137.** Fixed-consumption stochastic transforms,
  per-replication manifests, requested/used counts, exact empirical intervals and
  checksums, zero-sample behavior, boundary materiality, consecutive primary
  inference, and diagnostic-only Holm output close the one-session reproducibility and
  schema gaps without changing any accepted formula or threshold.
- **B-M6-10 — resolved by D138.** Exact cross-model pair identity, original-index
  segmentation, fixed-consumption segment-local resampling, complete-vector movement,
  inverse-CDF intervals, immutable cohorts, and empty-cohort tier capping close the
  ten-session reproducibility and evidence-storage gaps without adding iid or
  promotion claims.
- **B-M6-11 — resolved by D139.** Exact V1/V2 dispatch, alias-qualified source cells,
  the closed Backtesting block registry, bounded no-calculation rolling selection,
  aggregate status precedence, two-package scope/seal reconciliation, and deterministic
  joined report schemas close the public presentation gaps while preserving V1 bytes.
- **B-M6-12 — resolved by D140.** JSON-only realization-child ownership, evaluation-
  owned complete ledgers, package-local schema catalogs, ordered-row logical table
  digests, self-cycle-free join references, and exact status/artifact mappings close
  the persistence graph gaps without changing financial/statistical values.
- **B-M6-13 — resolved by D141.** The complete protocol lock preimage, exact package
  references and graph equations, per-scope evaluation/evidence status, six-candidate
  ordered gate assessment, irreversible holdout lifecycle, and runtime-inaccessible
  governance record close the promotion-control gaps without automating selection.
- **B-M6-14 — resolved by D142.** Sealed aggregate and nine-block presentation
  semantics make the Backtesting domain the sole owner of cautious user-facing
  interpretation and keep presentation free of statistical inference.
- **B-M6-15 — resolved by D143.** Required checksum-manifest digests complete the
  exact two-package join identity and preserve D140's self-cycle-free evaluation/
  evidence validation boundary.
- **B-M6-16 — resolved by D144.** A distinct post-evidence promotion-assessment
  package gives the eleven-gate runtime assessment exact sealed evidence and audit
  inputs without self-reference, while offline governance remains the only human
  decision boundary.
- **B-M6-17 — resolved by D145.** Source-explicit current-risk vintage/mode and
  backtest vintage-domain/mode fields replace false cross-source equivalence in the
  joined scope. The exact sealed sources and one canonical scope preimage now prove
  their real relationship without changing V1 or any financial/statistical value.
- **B-M6-18 — resolved by D146.** The exact M5 current-risk reference now admits a
  validated sealed `PARTIAL` attempt as D139 requires, while failed/cancelled sources
  remain forbidden and presentation preserves partial/no-headline truth.
- **B-M6-19 — resolved by D147.** V2 source locators can encode M6's canonical
  `key=value` partition paths while V1 remains unchanged and exact sealed source-cell
  reconciliation stays fail-closed.
- **B-M6-20 — resolved by D148.** The inherited hard performance gate measures the
  exact product operation independently of qualified coverage-observer overhead while
  retaining every threshold, repetition, and the separate coverage gate.
- **B-M6-21 — resolved by D149.** Complete node-specific calculation preimages,
  independently derived exact aggregate-source inventories, deterministic read-side
  reprojection, and recursively isolated evidence prevent sealed but false, omitted,
  duplicated, substituted, or aliased statistical results.
- **B-M6-22 — resolved by D150.** Locked comparison families and ten-session centered
  paired/adaptive/Holm evidence are complete and non-subsettable, while raw p-values
  are read-only projections of their bound calculated screens/bootstrap evidence.
- **B-M6-23 — resolved by D151.** Offline decisions and runtime controls bind actual
  sealed assessment content, exact candidate version/configuration, and scoped
  attestations.
- **B-M6-24 — resolved by D152–D153.** Regime history uses absolute prior source
  lineage; child fits inherit the protocol lock; public bounds use one-session targets.

### Non-material implementation choices

- Internal immutable Python records use frozen slotted dataclasses and exact enums,
  matching existing project practice.
- Pure calculation functions accept tuples and return tuples in canonical order;
  mutable NumPy generators remain inside narrow draw boundaries.
- Sequential `part-NNNNN` allocation, Arrow writer properties, JSON canonicalization,
  and checksum handling reuse existing persistence contracts.
- Statistical fixtures are synthetic and shareable; no real credential/provider call
  is needed.

### Residual limitations

- Local M6 evidence runs on the current macOS/CPython profile. The wider pinned Python/
  OS/wheel and release-environment matrix remains CI/M7 evidence.
- Static/replayed/reconstructed retail backtests diagnose today's target mix rather
  than actual holdings or performance and can never support promotion.
- Ten-session evidence remains overlapping, tail-sparse, diagnostic, and non-
  promotable at every tier.
- A true primary-model decision may remain absent if no strict forward locked holdout
  reaches every D065 gate. That is a valid truthful outcome, not a blocker to the
  research release.

## Milestone Closure Evidence

- M6-001–M6-008 and every bounded focused verification are complete.
- The one milestone suite collected 940 Python tests: 938 passed, one skipped, and the
  inherited M5 hard-budget test failed only while a qualified coverage observer was
  active. D148 retained every limit/repetition and the separate coverage gate; its
  exact focused response/dashboard/report measurements passed. Python static and
  coverage gates otherwise passed at 84% coverage.
- Frontend type, lint, 40-test Vitest, and production-build gates passed. The managed
  sandbox could not launch browsers, after which the permitted three-engine Playwright
  run passed 27/27.
- Audit remedies passed the final affected-only integration set at 205/205 plus Ruff,
  format, strict mypy, 23 V2-schema parses, diff hygiene, and dependency-manifest
  invariance.
- The final independent focused re-audit returned **PASS WITH LIMITATIONS** with no
  findings. Retained limitations are the wider pinned runtime/OS/wheel matrix assigned
  to M7/CI and the local offline-HTML visual timeout; neither hides missing M6 behavior.
- M6 is accepted automatically under D123. The milestone-closure commit containing
  this section is the sole checkpoint, and its exact hash is reported after Git creates
  it and becomes the M7 predecessor baseline.
