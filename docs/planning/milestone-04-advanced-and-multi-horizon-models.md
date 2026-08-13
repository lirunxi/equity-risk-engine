# Milestone 4: Advanced and Multi-Horizon Models

## Status and Foundation Entry Gate

- Milestone status: **COMPLETE — accepted D120–D126 govern the verified package;
  D123 standing delegated authority is active**
- Prepared: 2026-08-10 under D112
- Owner acceptance: 2026-08-10 under D112
- Predecessor checkpoint:
  `c2babf913db8cc3ec05ef9f3f5b5e0b5538a4b70`
- Predecessor evidence: M3-001–M3-008 complete; the exactly-once full project suite
  passed 492 Python tests at 88% coverage, all frontend gates, Playwright 9/9, and the
  fixed million-scenario convergence evidence; the mandatory independent audit's
  findings were remedied with affected focused tests; its final focused re-audit
  returned **PASS WITH LIMITATIONS** with no findings; the single M3 checkpoint is
  clean.
- Required executable decision:
  [accepted D120–D122 and D124–D126 / ADR-0012](../adr/0012-milestone-4-executable-advanced-model-contract.md)
- Entry snapshot: at gate closure, no GJR/GARCH, symmetric fallback, deterministic
  FHS, direct-HS 10D, Student-t v2, M4 public schema, or multi-horizon result code/test
  existed.

The source synthesis found no contradiction in the accepted financial methods or M4
roadmap. It did find protected missing decisions for exact optimization, model/fitted
identity, public schema/storage, tail-source concentration, applicability/failure
tokens, and one Student-t release threshold. D120 consolidates the recommended
resolution. The owner explicitly accepted D120 as recommended on 2026-08-10, and the
decision-complete contract's focused independent re-audit returned PASS with no
findings. This synchronized foundation became the accepted M4 execution baseline.
During M4-001, executable schema construction exposed D120's sole internal §6
contradiction. The owner accepted D121 on 2026-08-10: both v2 tail tables append
non-null `fitted_model_id` first after their immutable v1 prefix, their primary keys
remain unchanged, no migration/backfill exists, and schema version `2.0` remains exact.
The M4-002 entry review then exposed four additional protected gaps: invalid optimizer
states were not JSON-representable, the invalid-trial index space and termination
precedence were open, volatility finding tokens were incomplete, and ARCH-LM rank and
degeneracy behavior was not fixed. The owner accepted D122 on 2026-08-10. Its exact
nullable evidence, closed findings, evaluator index, precedence, and deterministic
rank-aware ARCH-LM rules amend the unreleased v2 contract without changing schema
`2.0`, semantic version `2.0.0`, or any v1 artifact.

## Objective and Intended Outcome

Milestone 4 turns the M3 risk foundation into the complete Release 1 model-comparison
set. It will deliver:

1. deterministic zero-mean per-factor GJR-GARCH(1,1) Gaussian-QMLE with symmetric
   GARCH(1,1) as the sole explicitly enabled warning fallback;
2. auditable centered/unit-sample-variance complete-row residual state;
3. deterministic one-session FHS that enumerates every eligible residual row once;
4. exact recursive ten-session FHS that enumerates the 1,241 overlapping non-circular
   blocks from the latest 1,250 consecutive eligible sessions;
5. the mandatory direct-HS ten-session control on the identical source window;
6. covariance-matched Student-t fitting and analytical delta-t VaR, ES, and signed
   Euler contributions with no Student-t scenario/RNG/precision path;
7. one coherent version-2 multi-horizon sealed artifact generation with exact fit,
   scenario, source, tail-cluster, and capability evidence; and
8. accepted all-model functional and time/memory evidence.

The intended outcome is side-by-side, reproducible model evidence—not merely more risk
numbers. Conditional filtering, horizon, valuation, tail arithmetic, source dependence,
analytical approximation, fallback, and uncertainty must each remain visible and
independently attributable.

## Why This Follows the Baseline Models

M4 can safely add statistical sophistication only because M3 already fixed the common
questions that advanced models must not answer differently:

- M3 owns finite weights, left-continuous VaR, exact-tail-mass ES, public flooring, and
  signed contributions. M4 reuses them instead of creating model-local tails.
- M3 owns covariance math and health. Student-t reuses the exact same accepted `C`,
  so heavy-tail differences cannot hide a covariance change.
- M3 owns model/fitted identity, scenario valuation, availability envelopes, and
  evaluation-scoped persistence. M4 extends those contracts instead of mixing model,
  portfolio, storage, and UI responsibilities.
- Plain Historical Simulation and analytical delta-normal are transparent controls.
  They make it possible to explain what volatility filtering, recursive 10D paths, and
  heavy tails add.
- M3's deterministic normal-MC validation remains the only stochastic production
  evidence. M4 can therefore prove that FHS and Student-t consume no hidden RNG.

Starting with market models would have embedded tail, valuation, identity, storage,
and failure decisions inside GARCH or Student-t code. The current order keeps every
advanced method behind permanent shared contracts.

## Authoritative Source and Decision Mapping

| Area | Normative sources | Accepted decisions/evidence |
|---|---|---|
| Governance and cadence | `AGENTS.md`; [development workflow](../engineering/development-workflow.md); [Codex playbook](../engineering/codex-playbook.md); [quality gates](../engineering/quality-gates.md) | D109, D110, D112; permanent one-milestone delivery policy |
| Release 1 and M4 scope | [scope](../definition/scope.md); [charter](../definition/project-charter.md); [roadmap](roadmap.md); [backlog](backlog.md); [DR-09](design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) | D087–D107; M4 roadmap outcome |
| Conditional volatility and FHS fit | [DR-05](design-review-05-advanced-market-models.md); [model contract](../architecture/model-contract.md); [testing strategy](../engineering/testing-strategy.md) | D054–D056; retained by D095–D098; executable D120/D122 |
| Deterministic 1D/10D FHS | [ADR-0007](../adr/0007-deterministic-fhs-and-ten-session-backtesting.md); [DR-09](design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md); [model contract](../architecture/model-contract.md) | D095–D098 |
| Direct-HS 10D control and realization boundary | [ADR-0007](../adr/0007-deterministic-fhs-and-ten-session-backtesting.md); [P&L policy](../definition/pnl-and-backtesting-policy.md); [result contract](../architecture/result-contract.md) | D097, D099–D101; M2-006 realization identities |
| Analytical delta-t | [ADR-0009](../adr/0009-analytical-delta-t.md); [DR-05](design-review-05-advanced-market-models.md); [model contract](../architecture/model-contract.md) | D057, D117 |
| Shared tails/covariance/valuation | [M3 foundation](milestone-03-risk-primitives-and-baseline-models.md); [ADR-0010](../adr/0010-milestone-3-executable-risk-contract.md); current M3 code/tests | D045–D052, D118; M3-001–M3-008 |
| Model and fitted identity | [ADR-0001](../adr/0001-common-model-contract.md); [model contract](../architecture/model-contract.md); current `models/contracts.py` | D030, D074, D118 |
| Persistence and physical layout | [ADR-0002](../adr/0002-calculation-attempt-and-artifact-contract.md); [ADR-0011](../adr/0011-evaluation-scoped-risk-artifact-layout.md); [result contract](../architecture/result-contract.md); current M3 schemas/writer/reader | D039–D043, D066–D067, D119 |
| Performance/dependencies | [ADR-0003](../adr/0003-numerical-runtime-and-dependencies.md); [pre-M1 qualification](../engineering/pre-m1-dependency-qualification.md); [release process](../engineering/release-process.md); [acceptance criteria](../definition/acceptance-criteria.md) | qualified NumPy/SciPy/PyArrow; `RETAIL_PERFORMANCE_BUDGET_V1` |
| Executable M4 disposition | this foundation and [accepted ADR-0012](../adr/0012-milestone-4-executable-advanced-model-contract.md) | **D120–D122 owner-accepted 2026-08-10; READY** |

Later explicit amendments govern shortened historical wording. In particular, DR-09
replaces randomized FHS with deterministic semantic-major-2 enumeration, and
D117/ADR-0009 replaces Student-t Monte Carlo with analytical delta-t. Normal-MC alone
retains a production random-stream and replicated-precision contract.

## Entry Evidence

The predecessor requirements are satisfied:

- Git checkpoint is exactly
  `c2babf913db8cc3ec05ef9f3f5b5e0b5538a4b70`; the worktree was clean at M4 entry.
- M3 completed all eight bounded items, its one full suite, mandatory independent
  audit, focused remedies/re-audit, and single checkpoint.
- The final M3 audit result is **PASS WITH LIMITATIONS** with no findings. Limitations
  are wider pinned-runtime and installed-wheel execution evidence, not a missing M3
  behavior or contract.
- D119/ADR-0011 is accepted and implemented; same-model evaluations coexist under
  closed `evaluations/<EVALUATION_METHOD>/` paths.
- Dependency manifests and locks did not change. Qualified NumPy 2.4.6, SciPy 1.17.1,
  and PyArrow 25.0.0 cover M4's required linear algebra, probability distributions,
  optimization, special functions, root finding, and artifact storage. No new
  dependency is required or authorized.
- Current code provides fit-ready `AlignedReturnHistory`, valuation-owned analytical
  exposure, exact scenario valuation, D118 covariance/health, weighted risk/tails,
  signed contributions, model/fitted contracts, deterministic normal-MC, Historical
  Simulation, D119 persistence, immutable seals, and typed status/failure vocabulary.

The former entry blocker was design, not predecessor evidence. Owner-accepted D120 now
freezes the protected details before any M4 executable artifact exists.

## Scope

### In scope

- per-factor zero-mean GJR-GARCH/GARCH fitting on the common latest at-most-1,250
  eligible aligned returns, with the accepted 750 minimum and warning behavior;
- deterministic conditional-variance/residual construction and diagnostics;
- exact FHS 1D complete-row enumeration for the accepted one-session VaR/ES grid;
- exact FHS 10D recursive enumeration and direct-HS 10D control on the same required
  1,250-consecutive-session/1,241-block window;
- ten-session public 99% VaR, public 97.5% ES, and stored 97.5% VaR for both required
  methods;
- source intervals, intermediate variance, exact tail mass, ES cluster/concentration,
  fallback, gap, and applicability evidence;
- Student-t semantic-major-2 covariance-matched `nu` fit, profile diagnostics,
  analytical one-session VaR/ES, and signed Euler position/cash/group contributions;
- exact M4 descriptor/config/fitted/scenario identities;
- coherent public v2 fit/evaluation artifacts with immutable v1 readability; and
- network-disabled synthetic/shareable functional, numerical, sealing, and accepted
  all-model performance evidence.

### Non-goals

- the complete six-section retail result dashboard or public risk-result HTTP
  projection; that is M5 after v2 sealed artifacts exist;
- walk-forward forecast/realization ledgers, exception tests, dependence-aware
  bootstrap, scores, regimes, holdout, or model promotion; those are M6;
- automatic primary-model selection. D022 remains human-governed after eligible locked
  and spent holdout evidence; the Main Agent records the outcome under D123 delegated
  owner authority and product runtime cannot promote;
- live provider calls, real credentials, licensed raw data, or provider-policy change;
- portfolio rebalancing within a scenario, square-root-of-time scaling, drift,
  resampling/replacement, circular blocks, or independent factor/day selection;
- Student-t scenarios, random streams, scenario tails, replications, or Monte Carlo
  precision;
- options, global/non-US instruments, ETFs/ETPs for ordinary users, another currency
  or calendar, intraday data, liquidity/credit risk, regulatory capital, advice,
  trading, tax, financing, or execution modeling;
- a new dependency, lock update, or numerical-profile change; and
- a v1 rewrite or automatic migration.

## Governing Conventions

### Financial, data, and horizon

- Market-model returns are finite ordered log returns. Scenario P&L remains
  gain-positive; loss is `-P&L`; public VaR/ES remains positive loss
  `max(0, raw)` with raw values retained.
- M3's left-continuous weighted VaR and exact-tail-mass ES are reused unchanged.
  Public flooring never changes tail membership or signed contributions.
- Models select no data. Every fit consumes the exact as-of-eligible return snapshot,
  ordered factors, selected dates, code source, dependency lock, and numerical
  execution profile supplied by the common boundary.
- Conditional volatility and Student-t have zero location/forecast mean. FHS residual
  recentering/rescaling is the accepted empirical residual construction, not an added
  forecast drift.
- FHS 1D uses every complete normalized residual row once. Ten-session FHS and direct
  HS use only the latest exact 1,250 consecutive eligible sessions and exactly 1,241
  overlapping non-circular blocks. A gap makes the whole 10D capability unavailable.
- Ten-session FHS recursively updates each factor's conditional variance for every
  step. One-session FHS uses only the fitted next-session variance `h[T+1]` and performs
  no post-shock variance recursion. Direct HS sums observed factor log returns. All
  three apply only the terminal total-return relative to the frozen starting allocation
  through shared valuation; none rebalances.
- Ten-session risk targets the separate provider-reinvested
  `STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION`, never D025 one-session
  cash HPL or actual investor performance. M4 implements forecasts/results, not M6
  scoring.
- Student-t uses `S(nu)=((nu-2)/nu)C` and analytical delta-linear loss. It is unbounded
  and may exceed portfolio value; no cap or exact-scenario substitution is allowed.

### Identity, lineage, and reproducibility

- `model_id`, `fitted_model_id`, scenario-vector/set IDs, valued-scenario-set ID,
  calculation ID, and attempt ID remain distinct.
- The exact D120 registry/configuration/fitted-state and scenario preimages govern.
  Free-form solver messages, duration, host, path, and worker schedule never enter a
  financial identity.
- FHS and direct HS reject every random stream, seed, scenario-count/profile,
  replication, and precision input. Student-t additionally emits no scenario or
  empirical-tail output.
- Enumeration order, fitted state, logical output, and promised bytes are invariant to
  worker count 1/2/4, batching, retry, and model order inside one numerical profile.
- Every source session, block, residual row, conditional-variance state, fallback,
  objective/profile point, covariance/scale, exposure, formula, contribution, and
  availability state carries complete immutable lineage.
- No future session or provider revision outside the sealed snapshot may enter a fit,
  residual, block, scenario, forecast, or diagnostic.

### Failure, security, and storage

- Invalid sample variance, likelihood, solver state, constraints, recursion,
  residual scale, covariance/Cholesky, `nu`, formula, contribution, source window,
  lineage, schema, or reconciliation fails with a stable typed code. There is no
  clipping, jitter, backcast, stale/prior fit, alternate volatility family, fixed
  `nu`, Gaussian substitution, gap bridge, scenario reduction, or scaled substitute.
- Symmetric GARCH is attempted only after all four primary GJR starts fail and only
  when its exact configuration flag is true. Any use is visible and
  promotion-ineligible.
- A valid 1D result may survive a 10D failure only in a sealed `PARTIAL` attempt with
  exact reasons and no success headline. One-session failure can never yield 10D.
- Models own fitted market state/returns only; valuation owns exposure and P&L; risk
  owns tails/contributions; persistence validates/encodes but never recalculates;
  application/API/presentation/web do no M4 financial math.
- All post-snapshot M4 work and tests are network-disabled, use synthetic/shareable
  inputs, touch no real token, and persist no provider raw bytes beyond the existing
  accepted boundary.
- New attempts write only schema generation 2.0; v1 is read-only historical evidence.

## Ordered Bounded Work

D120 and its D121/D122 amendments plus the D124–D126 implementation resolutions are
accepted and synchronized. The completed milestone executed exactly this order.

### M4-001 — M4 contract, registry, identity, and schema generation

**Outcome.** Extend the closed model protocol from its deliberate M3-only executable
registry to the exact D120 Historical-v2, FHS-v2, and Student-t-v2 descriptors,
horizons, requests/outputs, configuration/fitted-state variants, scenario identities,
component-content preimages, availability/failure tokens, exact requested-count
envelope, and closed nested v2 schema sources. Preserve M3 behavior and v1 reader
semantics; implement no fit or risk calculation yet.

**Dependencies.** D120–D122; M3 model/fitted contracts; D119 persistence layout; M1
canonical/status/schema compatibility primitives.

**Focused verification.** Golden configuration/model/fitted/scenario preimages and IDs;
golden variance/residual/matrix/row/profile component preimages and IDs;
ordered capability registry; allowed/rejected family-method-horizon-grid/output/stream/
count/exposure combinations; v1-read/v2-write/no-mix/no-migration rules; exact JSON/
Parquet inventory/fields/nested records/keys/enums/nullability/paths; 1D FHS non-
recursive state and requested-count availability; unknown-field, duplicate-key, path,
capability, lineage, and collision failures; proof that no model math or UI/API field
is activated.

### M4-002 — Deterministic conditional-volatility fit and fallback

**Outcome.** Implement the four-operation zero-mean volatility boundary and exact
D120/D122 Gaussian-QMLE/SLSQP multistart GJR-GARCH fit, rank-aware diagnostics,
one-step forecast, and sole explicit symmetric fallback, one factor at a time behind
`models`.

**Dependencies.** M4-001; D122; qualified NumPy/SciPy; accepted return snapshot.

**Focused verification.** Hand objective/recursion/forecast; all four starts and omega
floor; coordinate scaling, constraints, derivative/tolerance/iteration settings,
success and tie selection; solver-success/invalid-point and non-finite failures;
exact objective-evaluation indices and termination precedence; boundary/near-
integration/residual/Ljung-Box/ARCH warnings; hand ARCH-LM orientation, rank cutoff,
constant/collinear/non-finite failures, and no clipping/substitution; primary-all-fail
before fallback; enabled/disabled fallback identity; no stale/EWMA/constant/other-
factor substitution.

### M4-003 — Aligned residual and fitted-state construction

**Outcome.** Filter fitted returns by their same-date variance, construct raw
standardized and centered/unit-sample-variance complete-row residual matrices, retain
exact factor/series/matrix lineage and ten-session eligibility, and instantiate the
immutable FHS fitted state.

**Dependencies.** M4-002; M3 fitted identity and return-history contracts; D124's exact
fit-source lineage amendment.

**Focused verification.** Hand residuals; denominator `n-1`; exact mean/variance
`1e-12` reconciliation; row/factor order; missing/non-finite/zero-scale/exclusion;
750/1,250 bounds; consecutive-session/gap classification; matrix/series hashes and
fitted-ID mutation; no fill, independent factor selection, future row, or stale state.

### M4-004 — Deterministic one-session FHS

**Outcome.** Enumerate every normalized residual row once in source order, scale by the
current one-step factor volatility, value through the existing frozen allocation, and
reuse common risk/tails/scenario ES contributions with exact source and enumeration
evidence.

**Dependencies.** M4-001–M4-003; M3 weighted risk/contributions; M2/M3 scenario
valuation.

**Focused verification.** One-row and multi-factor hand scenarios; exact count/order/
IDs/weights/vector/set identity; same-date dependence; no RNG/count/replication/drift;
forecast variance present with post-shock variance/recursion exactly null;
one-session confidence grid; valuation and P&L sign; tails/contributions; source
clusters including adjacent/separated/tied/fractional cases; worker/batch/retry/byte
invariance; fallback warning propagation.

### M4-005 — Exact recursive ten-session FHS

**Outcome.** On only the latest 1,250 consecutive normalized residual rows, enumerate
all 1,241 overlapping non-circular ten-row blocks, recurse conditional variance at
every factor/step, aggregate terminal factor log returns, value once through frozen
allocation, and emit the exact 10D grid and full recursion/source evidence.

**Dependencies.** M4-004 and D120 recursion/scenario/storage contracts.

**Focused verification.** Hand ten-step leverage/symmetric recursion and terminal
return; exact 1,250/1,241 boundaries, block endpoints/rows/IDs/order/weights, all
intermediate states, no wrap/gap bridge/reduced count/square-root scaling/rebalancing;
13th-worst 99% VaR and 31-plus-2.5%-boundary 97.5% ES; cluster concentration;
one-session-parent failure and `PARTIAL` behavior; deterministic replay.

### M4-006 — Mandatory direct Historical Simulation 10D control

**Outcome.** Extend Historical Simulation semantic major 2 with exact enumeration of
the identical 1,250-session/1,241-block observed-return window, terminal frozen
valuation, parallel risk/tail/source evidence, and mandatory pairing with FHS 10D.

**Dependencies.** M4-001, M4-005, M3 Historical Simulation/shared risk, M2 valuation.

**Focused verification.** Same-window identity with FHS; complete observed factor rows;
hand summed log return/terminal value; count/order/weight/gap and positive-price
long-only loss bound; no filter/recursion/RNG/drift/scaling/wrap/rebalancing; distinct
method/model/scenario IDs; side-by-side no substitution/average; required-pair partial
status and exact reason codes.

### M4-007 — Covariance-matched analytical delta-t

**Outcome.** Fit common `nu` with the exact D120 conditional likelihood, optimizer,
profile and fixed recovery evidence; retain healthy covariance/scale state; and
evaluate D117 closed-form one-session VaR/ES and signed analytical Euler position,
cash, and group contributions with explicit no-scenario capabilities.

**Dependencies.** M4-001; M3 covariance, analytical exposure, variance roundoff, and
contribution reconciliation; qualified SciPy.

**Focused verification.** Independent likelihood and endpoint selection; optimizer/
profile/root settings; lower failure, severe/normal/upper/flat warnings; fixed
10,000-row recovery and profile coverage; invalid covariance/Cholesky/likelihood/optimizer; exact
`S(nu)=((nu-2)/nu)C`; one/two-asset formulas and high-`nu` normal limit; signed
hedge/cash/group/zero-variance Euler reconciliation; rejection of every stochastic
field; exact D117 N/A states; no Student-t scenario/tail/precision persistence.

### M4-008 — Coherent v2 sealing and all-model performance evidence

**Outcome.** Write/read/validate one complete v2 all-model package containing exact
fit/evaluation tables, D119 method paths, source/recursion/profile/tail evidence, and
compatible partial behavior without recomputation; then run the accepted all-model
functional warm-up and three cold-content-cache performance repetitions.

**Dependencies.** M4-001–M4-007; M1 seal; M3 risk persistence; accepted benchmark
policy.

**Focused verification.** All four families and applicable methods/horizons in one
seal; exact schema catalog/path/primary-key/order/partition/checksum round-trip;
cross-fit/evaluation/calculation/attempt/horizon/source tamper rejection; v1 legacy
read/no-v2 manufacture; failed/cancelled/partial publication rules; network isolation;
no persistence recalculation; deterministic logical/byte evidence; each accepted
reference repetition within 300 seconds/4 GiB with complete numerical and seal gates,
or an explicitly scoped environment limitation assigned to pinned CI/M7 when the exact
reference class is unavailable.

## Ownership and Interface Boundaries

| Module | M4 ownership | Forbidden responsibility |
|---|---|---|
| `domain` | new closed horizon/applicability/failure tokens and immutable records shared across boundaries | likelihood, recursion, valuation, persistence |
| `data` | existing as-of aligned return snapshot/session lineage and exact consecutive-window evidence | volatility/Student-t fit or scenario generation |
| `models` | descriptors, exact GJR/GARCH and Student-t fit state, deterministic market-return evaluations, diagnostics | selecting provider data, deriving positions/marks/P&L, persistence/UI |
| `simulation` | deterministic FHS/direct-HS row/block construction, scenario IDs/order/source/intermediate state; no RNG for M4 methods | portfolio valuation, tail risk, promotion |
| `valuation` | existing analytical exposure and frozen terminal scenario valuation for 1D/10D | fit, market-state generation, VaR/ES |
| `risk` | reused weighted VaR/ES, Student-t analytical formulas/Euler, scenario ES contributions, source-cluster evidence | provider access, portfolio construction, fitting, UI |
| `persistence` | closed v2 schemas, fit/evaluation encodings, compatibility reader, validation/checksums/seal | recalculating fit, scenario, P&L, risk, cluster, or formula values |
| `application` | later orchestration may call completed internal M4 services; no new M4 public HTTP resource | financial/statistical math or mutable result projection |
| `api` / `presentation` / `web` | unchanged M2 unavailable result boundary until M5 | M4 computation or browser financial math |
| `backtest` | no M4 implementation; consumes sealed forecasts in M6 | M4 fit/evaluation or promotion |

The dependency flow is:

```text
sealed aligned return snapshot
  -> model-specific immutable fit
  -> analytical result or deterministic joint market-return enumeration
  -> valuation-owned exposure / frozen terminal P&L
  -> common risk, contributions, and source-cluster evidence
  -> v2 schema validation and immutable seal
```

No arrow points from persistence/UI back into financial calculation.

## Milestone Close Criteria

Milestone 4 is complete only when:

1. D120 and the implementation-discovered D121/D122 and D124–D126 amendments are
   accepted and synchronized before the affected contracts are finalized;
2. all eight bounded items and their focused discriminating tests pass in order;
3. exact optimization, identity, horizon, source, tail, capability, failure, and v2
   storage behavior matches D120–D126 and the accepted design;
4. no M5/M6/M7 behavior, promotion decision, live provider/credential, licensed raw
   fixture, new dependency, or lock change enters the package;
5. the full project suite runs exactly once after all items and passes, including the
   declared statistical, schema/seal, browser-regression, and performance evidence
   applicable at this milestone;
6. one mandatory independent read-only milestone audit reviews the request, accepted
   foundation/D120–D126, final diff, focused/full-suite output, numerical/statistical,
   identity/schema/seal, performance, and limitation evidence;
7. material audit findings receive the smallest compliant remedy and affected focused
   tests; a focused re-audit occurs only if the higher-level audit rule requires it;
8. any intentional code/design difference is accepted under D123 and recorded only in
   the directly authoritative source before audit;
9. generated benchmark/test/build/cache artifacts are absent from the worktree; and
10. one M4 checkpoint records the accepted package, after which the M5 Foundation
    Entry Gate begins automatically.

## Classified Risks, Assumptions, Uncertainties, and Limitations

### Resolved entry disposition

- **B-M4-01 — resolved by accepted D120.** Exact numerical fit policies,
  model/fitted/scenario identities, public v2 storage, source-cluster arithmetic,
  applicability/failure tokens, and Student-t recovery threshold are protected under
  change control. D120/ADR-0012 resolves them and authorizes M4-001 after this gate closure.
- **B-M4-02 — resolved by accepted D121/D122.** D121 closes the two-tail-table
  lineage contradiction. D122 closes invalid optimizer-state representation, finding
  vocabulary, evaluator indexing, termination precedence, and ARCH-LM numerical
  semantics before M4-001 closure and M4-002 execution.
- **B-M4-03 — resolved by D124 under D123.** The original fit request committed a
  return-snapshot digest but did not carry the per-cell return IDs or absolute,
  gap-preserving calendar indices required by D120 component identities. D124 adds
  paired row-major source lineage at the internal semantic-major-v2 fit boundary,
  requires atomic construction from one validated aligned history, and preserves the
  existing top-level fitted preimage and public schema because the snapshot and
  component identities already commit those values.
- **B-M4-04 — resolved by D125 under D123.** D120 fixed source-tail fields and
  arithmetic but left the cluster-index origin and exact tail-set token unstated, while
  the older retail valuation adapter carries a distinct internal vector digest. D125
  fixes zero-based cluster IDs, exact measure/confidence tail-set IDs and boundary/count
  meanings, preserves the model-owned scenario-vector ID across downstream records,
  and requires existing D120 step/terminal/source/weight equations to reconcile. It
  changes no estimator, field list, schema version, semantic version, or v1 artifact.
- **B-M4-05 — resolved by D126 under D123.** The generic seal required a non-empty
  schema catalog even when a failed/cancelled M4 attempt correctly emitted no result
  artifact. D126 permits the exact empty catalog only for terminal `FAILED` or
  `CANCELLED` attempts with zero non-manifest result artifacts, binds that empty list
  into the existing seal, and rejects it for successful/partial attempts or any
  package containing result artifacts. Non-empty catalogs and the v1 reader remain
  unchanged; no dummy artifact, migration, or financial recomputation is permitted.

### Material risks with accepted/proposed controls

- **Calibration instability:** four deterministic starts, exact constraints,
  independent postchecks, full attempt evidence, and one visible fallback only.
- **Hidden scale/default drift:** dimensionless omega coordinate, explicit likelihood,
  derivative/tolerance settings, qualified dependency/profile, and golden identities.
- **Look-ahead or row mixing:** sealed as-of snapshot, exact dates/factor order,
  complete-row residuals, mandatory consecutive window, and source-row/block lineage.
- **False 10D precision:** exact tail mass plus cluster/concentration evidence;
  overlapping blocks are never described as independent.
- **Student-t scale/fit confusion:** explicit covariance-to-scale conversion,
  independent likelihood/formula/recovery tests, profile warnings, and no fallback.
- **Schema/key collision:** coherent generation 2.0, horizon in every affected key,
  D119 method roots, shared fitted-state root, closed schemas, and tamper tests.
- **Layer leakage:** model returns only market state; valuation alone owns P&L; risk
  alone owns tails; persistence only validates/encodes.
- **Performance/storage growth:** exact partition policy, retained reference budget,
  process-tree RSS evidence, and no reduction of required states to pass a gate.

### Non-material implementation assumptions

- Use frozen dataclasses/tuples and the existing `CanonicalObject`/canonical JSON
  boundary; convert NumPy/SciPy values to finite project scalars before identity or
  persistence.
- Use qualified SciPy `gammaln`, triangular solve, chi-square survival function,
  SLSQP, bounded scalar minimization, and Brent root finding exactly as D120/D122; no
  independent optimization dependency is added.
- Reuse D118 compensated sums, matrix health, variance-roundoff, and reconciliation
  tolerances. D120/D122 add no alternate floating-point tolerance except where
  explicitly stated.
- Parallelize only independent factor fits or scenario blocks after proving stable
  semantic order and identical logical/byte output for worker counts 1, 2, and 4.
- Preserve the current model-evaluation outcome/status precedence and immutable seal
  mechanics; extend them exhaustively for the new closed methods rather than creating
  another protocol.

### Residual limitations

- GJR-GARCH is a univariate per-factor conditional-variance model with zero mean and
  static empirical residual dependence; it is not a dynamic correlation model.
- Symmetric fallback results are warnings and promotion-ineligible.
- FHS is limited by observed normalized residual episodes and cannot invent a new
  crisis shape; exact enumeration removes Monte Carlo error, not model/data uncertainty.
- The 1,241 ten-session blocks overlap and have limited tail resolution. Source
  clustering is descriptive evidence, not an independence correction or backtest.
- Analytical delta-t is first-order, elliptical, common-`nu`, and unbounded; profile
  uncertainty does not make it an exact price-scenario model.
- M4 emits sealed internal artifacts, not the completed retail results experience.
- Exact Linux/wider-version performance and installed-wheel release claims remain
  assigned to pinned CI/M7 where the local host cannot supply them.

## Milestone Outcome

M4-001–M4-008 and their focused verification are complete. The exactly-once full
project suite passed 754 Python tests with one intentional opt-in benchmark skip and
82% coverage, every frontend gate, and Playwright 9/9 after the sandbox-only loopback
permission retry. The formal all-model campaign then passed one functional warm-up and
three cold repetitions below 300 seconds and 4 GiB, with identical reference checksum,
no swap growth, and no critical memory pressure. The independent milestone audit's
High benchmark-evidence finding and Low decision-wording finding were resolved with
the formal campaign and focused documentation/memory remedies; the required focused
re-audit returned **PASS WITH LIMITATIONS** with no findings. The sole limitation is
wider pinned-runtime and installed-wheel evidence assigned to CI/M7. This milestone-
closure commit is the single M4 checkpoint; its exact Git hash is reported after
creation, and the M5 Foundation Entry Gate begins immediately afterward.
