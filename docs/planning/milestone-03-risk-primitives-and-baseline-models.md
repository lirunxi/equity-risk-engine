# Milestone 3: Risk Primitives and Baseline Models

## Status and Foundation Entry Gate

- Foundation status: **READY — D118 owner-accepted 2026-08-10**
- Prepared: 2026-08-09 under D112
- Activation: after the synchronized D118 gate-closure checkpoint
- Predecessor checkpoint:
  `744a07da5a9cd517a829c8a125eaf734d70e842d`
- Predecessor evidence: M2-001–M2-008 complete; the one M2 full suite passed; the
  mandatory independent audit returned **PASS WITH LIMITATIONS** with no remaining
  findings after focused remedies; the checkpoint is clean and dependency locks are
  unchanged.
- Accepted executable decisions:
  [D118 / ADR-0010](../adr/0010-milestone-3-executable-risk-contract.md), owner-accepted
  2026-08-10 under D112; and
  [D119 / ADR-0011](../adr/0011-evaluation-scoped-risk-artifact-layout.md),
  owner-accepted 2026-08-10 under D112 after the milestone audit exposed a physical
  evaluation-path collision
- Application state: no market-model, risk-measure, simulation, or backtest code has
  started. `models/`, `risk/`, and `simulation/` remain empty ownership boundaries.

D112 did not permit D110 to auto-accept the missing financial, public-identity,
storage, or release-threshold decisions. The owner accepted D118 on 2026-08-10,
freezing the executable algorithm identities, Ledoit–Wolf mathematical version,
random-stream mapping, reconciliation tolerances, and normal-Monte-Carlo acceptance
thresholds. This synchronized foundation is **READY** after its dedicated gate-closure
checkpoint.

## Objective and Intended Outcome

Milestone 3 creates the common, auditable risk foundation used by every later market
model. It will deliver:

1. exact finite weighted VaR and Expected Shortfall primitives;
2. a project-owned Ledoit–Wolf scaled-identity covariance estimator and fail-closed
   matrix-health service;
3. the closed typed five-operation `MarketModel` protocol with stable model and fitted
   identities;
4. valuation-owned analytical exposure plus analytical delta-normal VaR, ES, and
   signed Euler contributions;
5. deterministic PCG64DXSM semantic streams and the normal-MC validation capability;
6. replicated precision and analytical convergence evidence; and
7. one-session plain Historical Simulation through shared valuation, common empirical
   tails, scenario ES contributions, and immutable sealed results.

The intended outcome is not merely that three methods produce numbers. It is that the
same return snapshot, factor order, valuation origin, sign convention, risk algorithms,
lineage, typed failure behavior, and artifact seal make their results comparable and
reproducible.

## Why This Must Happen Before the Market Models

A sophisticated model cannot repair an ambiguous tail estimator, silently repaired
covariance, unstable seed derivation, different valuation path, or result whose
identity changes with worker order. These foundations precede GARCH, deterministic
FHS, analytical delta-t, and backtesting because they answer the questions every model
must share:

- what loss means and where public flooring occurs;
- which observations and factor order enter a fit;
- how covariance is estimated and rejected when unhealthy;
- which layer owns market states, exposure, valuation, risk, and persistence;
- how a model configuration, fit, evaluation, scenario, and result are identified;
- how deterministic randomness is reproduced without ambient entropy;
- how tail membership and signed contributions reconcile; and
- what evidence is strong enough to call a stochastic validation result acceptable.

Implementing advanced models first would freeze those answers accidentally inside
model-specific code. Milestone 3 instead establishes permanent independent baselines:
analytical delta-normal challenges stochastic normal generation, and plain Historical
Simulation challenges later conditional-volatility/FHS behavior.

## Authoritative Source and Decision Mapping

| Area | Normative sources | Accepted decisions or predecessor evidence |
|---|---|---|
| Governance and cadence | `AGENTS.md`; [development workflow](../engineering/development-workflow.md); [Codex playbook](../engineering/codex-playbook.md); [quality gates](../engineering/quality-gates.md) | D109, D110, D112 |
| Release 1 and M3 scope | [scope](../definition/scope.md); [roadmap](roadmap.md); [backlog](backlog.md); [project charter](../definition/project-charter.md) | D001–D012 as retained/refined by DR-09; M3 roadmap outcome |
| Sign, risk grid, and finite tails | [conventions](../definition/conventions-and-glossary.md); [DR-04](design-review-04-risk-primitives-and-baselines.md); [model contract](../architecture/model-contract.md); [acceptance criteria](../definition/acceptance-criteria.md) | D045–D048 |
| Covariance and health | [DR-04](design-review-04-risk-primitives-and-baselines.md); [model contract](../architecture/model-contract.md); [ADR-0003](../adr/0003-numerical-runtime-and-dependencies.md) | D049; qualified NumPy/SciPy boundary |
| Model protocol and identities | [ADR-0001](../adr/0001-common-model-contract.md); [model contract](../architecture/model-contract.md); [result contract](../architecture/result-contract.md) | D030, D039–D043, D066–D067, D074 |
| Random streams and precision | [DR-04](design-review-04-risk-primitives-and-baselines.md); [model contract](../architecture/model-contract.md); [testing strategy](../engineering/testing-strategy.md) | D050, D075, D098/D117 narrowing to normal-MC only |
| Contributions | [DR-04](design-review-04-risk-primitives-and-baselines.md); [model contract](../architecture/model-contract.md); [acceptance criteria](../definition/acceptance-criteria.md) | D052; D117 affects M4 Student-t only |
| Data and valuation inputs | [data contract](../definition/data-contract.md); [system architecture](../architecture/system-architecture.md); M2 return and valuation code/tests | D024–D038; M2-005/M2-006 |
| Persistence and seal | [ADR-0002](../adr/0002-calculation-attempt-and-artifact-contract.md); [ADR-0011](../adr/0011-evaluation-scoped-risk-artifact-layout.md); [result contract](../architecture/result-contract.md); M1 seal code/tests | D039–D043, D066–D067, D119; M1-007 |
| Failure and release blockers | [risk register](../definition/risk-register.md); [quality gates](../engineering/quality-gates.md); [release process](../engineering/release-process.md) | R03, R05, R18, R19 and accepted release blockers |
| Executable decision package | this foundation, [accepted ADR-0010](../adr/0010-milestone-3-executable-risk-contract.md), and [accepted ADR-0011](../adr/0011-evaluation-scoped-risk-artifact-layout.md) | **D118 and D119 owner-accepted 2026-08-10** |

When shortened historical text conflicts with a later explicit accepted amendment, the
later exact amendment governs. In particular, current Release 1 FHS is deterministic
semantic-major 2 and belongs to M4; Student-t is analytical semantic-major 2 and also
belongs to M4. Neither historical stochastic capability is implemented in M3.

## Entry Evidence

The predecessor gate is satisfied:

- Git checkpoint is exactly
  `744a07da5a9cd517a829c8a125eaf734d70e842d` and the worktree was clean at entry.
- M2 completed its eight bounded items, single full suite, mandatory independent audit,
  focused remedies, focused re-audit, and single checkpoint.
- The audit had no remaining finding. Its disclosed limitations remain: exact
  Node/npm and wider platform evidence are CI-owned; live OpenFIGI/Tiingo, real
  credentials, and native secret-store acceptance were intentionally absent; the
  accepted browser substitute is 320-CSS-pixel reflow across three engines; the local
  cache seal proves integrity rather than keyed authenticity.
- `pyproject.toml`, `uv.lock`, and `package-lock.json` did not change during M2.
- NumPy 2.4.6 and SciPy 1.17.1 are already qualified. Scikit-learn is not qualified or
  required. Adding it or another material numerical dependency would reopen D112 and
  dependency qualification.
- The current repository has fit-ready `AlignedReturnHistory`, exact retail scenario
  valuation, calculation/attempt identities, generic immutable seals, and typed status
  vocabulary. It has no model, risk, simulation, or backtest implementation.

## Scope

### In scope

- one-US-session baseline fitting from the latest at most 1,250 eligible aligned log
  returns, with 750 minimum and explicit 750–1,249 warning;
- VaR at 95%, 97.5%, and 99%; ES at 97.5% and 99%;
- finite weighted loss distributions, exact boundary evidence, and scenario-tail ES
  contribution weights;
- centered Ledoit–Wolf scaled-identity covariance and ordered matrix-health checks;
- `DELTA_NORMAL/ANALYTICAL` and
  `DELTA_NORMAL/NORMAL_MONTE_CARLO_VALIDATION`;
- `HISTORICAL_SIMULATION/EMPIRICAL_HISTORICAL`;
- valuation-owned signed USD analytical exposures;
- normal-MC semantic streams, twenty replications, precision evidence, and convergence
  to analytical delta-normal;
- common model/result identities, typed outcomes, availability envelopes, findings,
  diagnostics, and sealed `DAILY_RISK` results; and
- synthetic, shareable, network-free deterministic/statistical evidence.

### Non-goals

- GJR-GARCH, symmetric GARCH fallback, deterministic FHS, direct ten-session HS,
  analytical delta-t, or any ten-session risk calculation; those are M4;
- walk-forward backtesting, exception tests, scores, regimes, holdout, or model
  promotion; those are M6;
- the complete six-section risk dashboard or public risk-result HTTP resources; those
  are M5 after sealed risk artifacts exist;
- live provider calls, real credentials, licensed provider fixtures, data-source
  changes, new instruments, options, global equities, other currencies, intraday data,
  liquidity risk, regulatory capital, advice, or trading;
- a new dependency or lock change; and
- selecting a primary model. D022 remains human-governed after eligible locked-holdout
  evidence; the Main Agent records the later outcome under D123 delegated owner
  authority and product runtime cannot promote.

## Governing Conventions

### Financial and data

- Scenario P&L is gain-positive and loss is `-P&L`.
- Public VaR/ES is a positive loss number `max(0, raw)`; raw values and empirical tail
  membership are retained. Flooring never changes the tail or contributions.
- Weighted VaR is the left-continuous empirical inverse CDF with no interpolation.
- Weighted ES consumes exactly `1-c` worst loss mass, including a proportional
  fractional share of tied boundary mass.
- Covariance centers the selected sample; analytical normal and normal-MC shocks have
  zero forecast mean. Historical Simulation uses observed aligned vectors unchanged:
  no centering, scaling, filling, clipping, or winsorization.
- Scenario valuation remains exclusively in `valuation`: current allocation times
  `exp(log return)`, additive gain-positive P&L, and loss `=-P&L`. Analytical delta
  risk uses valuation-produced signed dollar exposure and is intentionally not capped
  by the positive-price scenario loss bound.
- Cash contributes zero. Signed negative contributions are valid hedge evidence.

### Identity, lineage, and reproducibility

- `model_id`, `fitted_model_id`, `calculation_id`, and `attempt_id` remain distinct.
- One calculation has at most one result per `(model_id, evaluation_method)`.
- The exact return snapshot, selected dates, factor order, fit boundary, configuration,
  code source, numerical profile, valuation origin, stream identity, and algorithm
  versions are retained.
- All NumPy values cross canonical boundaries only after finite validation and
  conversion to project-owned Python scalar/array structures.
- Normal-MC uses an explicit user-supplied unsigned 128-bit seed and no global RNG,
  clock seed, OS entropy, worker/scheduling key, or cross-family/date common stream.
- Logical results must be invariant for worker counts 1, 2, and 4 inside the same
  numerical profile.

### Failure, security, and storage

- Invalid data, factor order, weights, covariance, configuration, lineage, stream
  applicability, or output reconciliation returns a stable typed failure. No silent
  repair, covariance substitution, jitter, clipping, stale fit, dropped asset, or
  automatic scenario-count increase is allowed.
- Model code cannot value portfolios; valuation cannot generate market states; risk
  cannot select data or construct portfolios; persistence cannot recalculate risk.
- All M3 tests and calculations are network-disabled after sealed synthetic inputs.
- No browser/API risk schema is activated in M3. M2's dashboard/report result resources
  remain explicitly unavailable until a later milestone consumes compatible sealed
  artifacts.
- Public artifacts, when instantiated in M3, follow the accepted JSON/Parquet/seal
  contract and never rely on inferred schemas.

## Ordered Bounded Work

No item may start until D118 is accepted and synchronized. Once the gate becomes
`READY`, execute exactly this order.

### M3-001 — Finite weighted risk and tail primitives

**Outcome.** Implement finite scenario/weight validation,
`WEIGHTED_EMPIRICAL_INVERSE_CDF_V1`,
`WEIGHTED_EXACT_TAIL_MASS_ES_V1`, boundary/tail evidence, and raw/public risk records
inside `risk` without a market-model dependency.

**Focused verification.** Hand-calculated equal/unequal weights; exact cumulative
boundary; tied-loss permutation invariance; fractional and tied ES boundary mass;
all-profitable raw-negative/public-zero cases; compensated sums; non-finite, negative,
zero, duplicate-ID, and invalid-total failures; proof that flooring never alters tail
membership.

### M3-002 — Covariance estimation and matrix health

**Outcome.** Implement the D118 project-owned centered Ledoit–Wolf scaled-identity
formula and ordered covariance-health service in `risk`, with complete diagnostics and
no repair outside the one explicitly recorded tiny symmetry normalization.

**Dependencies.** M3-001 records and D118 numerical policy.

**Focused verification.** Independent direct-loop covariance fixtures; row/order
determinism; every matrix-health threshold on both sides; finite/diagonal/symmetry/
eigenvalue/condition/Cholesky failures; exact warning precedence; proof of no clipping,
jitter, sample-covariance substitution, stale reuse, or asset removal.

### M3-003 — Closed model protocol and content identities

**Outcome.** Implement closed tokens, descriptors, capabilities, fit/evaluation
requests, immutable fitted state, `ControlFinding`, exhaustive outcomes, availability
envelopes, and exact D118 model/fitted identities. Advanced M4 families may appear only
as closed vocabulary; no M4 behavior is implemented.

**Dependencies.** M3-002; M1 canonical/status/seal primitives; D118 identity registry.

**Focused verification.** Golden canonical preimages/IDs; mutation and collision
tests; allowed and rejected family/method/output/stream combinations; duplicate
`(model_id, method)` rejection; exact factor/as-of/config/code/lineage matching;
success/failure exclusivity; no model-owned marks, positions, P&L, persistence, or
reporting.

### M3-004 — Analytical exposure and delta-normal baseline

**Outcome.** Add valuation-owned `AnalyticalExposureInput`; fit the common covariance;
evaluate analytical delta-normal raw/public VaR/ES and signed Euler position, cash, and
group contributions; return typed zero-risk and failure states.

**Dependencies.** M3-002–M3-003; `RetailValuationOrigin` from M2-006.

**Focused verification.** One- and two-asset independent formulas; long/short hedge and
negative contribution; cash zero; group and `UNKNOWN` exact sums; exposure/current/
gross reconciliation; zero variance; D118 roundoff-classified tiny negative versus
materially negative variance; zero/negative NAV percentage unavailability; contribution
reconciliation to raw rather than floored public risk; scenario/RNG unavailability.

### M3-005 — Semantic PCG64DXSM streams

**Outcome.** Implement the D118 canonical semantic stream key, SeedSequence mapping,
PCG64DXSM generator, scenario/replication IDs, draw order, and batch-invariant normal
draw boundary in `simulation`.

**Dependencies.** M3-003 and qualified NumPy 2.4.6.

**Focused verification.** Golden keys and exact replay; unsigned 128-bit bounds;
distinct purpose/date/replication streams; invariance to model order, worker 1/2/4,
scheduling, and legal batch partitions; stable scenario IDs/order; no global RNG or
ambient entropy; changed semantic key changes the stream.

### M3-006 — Normal-MC validation and replicated precision

**Outcome.** Generate zero-mean joint normal scenarios from the accepted fitted
covariance; retain the exact twenty-replication allocation; value through shared
valuation; calculate weighted risk and the accepted precision diagnostics/statuses.
Normal-MC remains validation evidence within delta-normal, never a fifth model or
promotion candidate.

**Dependencies.** M3-001–M3-005.

**Focused verification.** Remainder allocation and stable pooled order; one-over-N
weights; expected tail count; status precedence; pooled result, replication mean, SE,
95% Student-t interval, tolerance components, and consistency gate; development profile
warning; daily-final pass fixture; finite/overflow/order/applicability failures; exact
fixed-seed replay.

### M3-007 — Analytical convergence evidence

**Outcome.** Prove normal-MC convergence to analytical delta-normal on versioned known
normal portfolios using D118's fixed count ladder, materiality definition, moment and
covariance tolerances, and aggregate precision-improvement gate.

**Dependencies.** M3-004 and M3-006.

**Focused verification.** Exact seed/count/analytical reference evidence; final result
within three estimated standard errors and two percent where material; six-standard-
error mean/covariance recovery; deterministic replay; required smaller-to-final
half-width improvement; recorded false-failure rationale. The million-scenario cell is
slow statistical evidence, not repeated in routine item tests.

### M3-008 — Historical Simulation and sealed baseline results

**Outcome.** Fit/evaluate one unchanged equal-weight scenario per selected historical
date, value only through shared valuation, calculate common VaR/ES/tails and signed
scenario ES contributions, mark scenario VaR contribution unavailable, and seal
compatible delta-normal, normal-MC-validation, and HS results without recomputation.
Under D119, every `(model_id, evaluation_method)` uses its own exact closed evaluation
namespace so analytical and validation results from the same model identity coexist.

**Dependencies.** M3-001–M3-007; M1 seal and M2 return/valuation contracts.

**Focused verification.** Latest-1,250/750 warning/failure boundaries; unchanged
observed vectors and date-derived stable IDs; observed count with no requested count or
RNG; exact one-over-N weights; no look-ahead; shared `exp(r)-1` valuation; hand tails,
tied-boundary position/group reconciliation, and worst rows; capability availability;
explicit artifact schemas/keys/order; input/result/checksum/seal tamper failures;
network-disabled execution; proof that persistence does not recalculate risk; same-
model multi-method path coexistence; failed-attempt and cross-package-lineage rejection;
and complete stream/replicated-precision round-trip plus re-signed tamper rejection.

## Ownership and Interface Boundaries

| Module | M3 ownership | Forbidden responsibility |
|---|---|---|
| `domain` | immutable common records/tokens/findings/availability used across boundaries | fitting, matrix math, valuation, persistence |
| `data` | existing fit-ready aligned return snapshot and lineage | model fitting or scenario generation |
| `valuation` | analytical exposure construction and exact shared scenario valuation | generating model returns or calculating VaR/ES |
| `models` | descriptors, model-specific fit/evaluate/diagnostics behind the five-operation protocol | selecting source data, marking/value/P&L, persistence, UI |
| `simulation` | semantic streams, scenario IDs/order/batching, normal draws, replication precision mechanics | portfolio valuation or promotion decisions |
| `risk` | weight validation, empirical VaR/ES, covariance health, analytical normal risk, tail extraction, contributions | portfolio construction, provider access, reporting |
| `persistence` | exact encodings, schemas, validation, checksums, immutable seal/publication | recomputing or reinterpreting financial results |
| `application` / `api` / `presentation` / `web` | no M3 financial behavior; later orchestration consumes sealed results | any financial/statistical math |

The dependency flow for one daily result is:

```text
sealed return snapshot
  -> model fit and analytical/scenario market output
  -> valuation-owned exposure or shared scenario valuation
  -> common risk, tails, contributions, and precision
  -> schema validation and immutable seal
```

## Milestone Close Criteria

Milestone 3 is complete only when:

1. D118 is owner-accepted and synchronized before M3-001 starts, and audit-discovered
   D119 is owner-accepted and synchronized before the M3 checkpoint;
2. all eight bounded items and their focused tests pass;
3. exact identities, lineage, availability, sign, tail, covariance, RNG, contribution,
   and failure behavior match the accepted foundation;
4. no M4/M5/M6 behavior, live provider, credential, licensed fixture, new dependency,
   or lock change entered the package;
5. the full project suite runs exactly once after all items and passes, including the
   declared slow statistical evidence;
6. the mandatory independent read-only milestone audit reviews the original request,
   accepted foundation/D118, final diff, full-suite output, statistical evidence,
   artifact/seal evidence, and limitations;
7. material audit findings receive the smallest compliant remedy and affected focused
   tests, without a routine second full suite or audit loop;
8. documentation changes are limited to D112/D118 or an intentional accepted
   code/design difference and the offline reference remains synchronized;
9. generated coverage/build/test/cache artifacts are absent from the worktree; and
10. one milestone checkpoint records the accepted package, after which M4's D112 gate
    begins automatically.

## Classified Risks, Assumptions, Uncertainties, and Limitations

### Resolved entry blocker

- **B-M3-01 — resolved 2026-08-10 by owner-accepted D118/ADR-0010.** Exact identity
  algorithms, covariance math, stream derivation, numerical reconciliation, and
  statistical thresholds are frozen. No M3 application code starts before the
  synchronized gate-closure checkpoint.

### Material risks with accepted controls

- **R03 sign/tail drift:** hand distributions, raw/public separation, exact boundary
  mass, and contribution reconciliation.
- **R05 unhealthy covariance or hidden repair:** ordered health gates and explicit
  failure; no clipping, jitter, substitution, stale reuse, or dropped security.
- **R18 identity collision/stale fit:** content-addressed model/fitted/calculation IDs,
  exact snapshot/order/config/code/numerical lineage, and mutation fixtures.
- **R19 scenario integrity:** stable IDs, explicit weights, finite values, factor-order
  checks, semantic streams, and shared valuation.
- **Statistical false confidence:** deterministic synthetic references, versioned
  counts/seeds/tolerances, replicated precision, and a mandatory independent audit.
- **Layer leakage:** import/boundary tests and proof that model output contains no
  portfolio P&L before valuation and persistence performs no calculation.

### Non-material implementation assumptions under D112

- Use project-owned `math.fsum`/equivalent compensated summation for finite scalar
  reductions; it implements the accepted compensated-summation rule without changing a
  financial convention.
- Use immutable frozen dataclasses and tuples at internal boundaries, consistent with
  M1/M2. Convert NumPy values before canonical hashing.
- Implement Ledoit–Wolf directly with NumPy and validate it against a separate direct
  formula; do not add scikit-learn.
- Use simple deterministic chunking only when the concatenated bitstream and logical
  result match the unbatched order exactly.

### Residual limitations

- M3 establishes internal model/risk artifacts but not the completed retail risk UI.
- Normal-MC is a finite simulation diagnostic and remains subject to disclosed
  precision; it is not a separate forecast family.
- Analytical delta-normal is a first-order linear, zero-mean, covariance-based baseline
  and does not model nonlinear payoff, liquidity, taxes, fees, financing, or execution.
- Historical Simulation replays the selected finite empirical window and cannot create
  an unobserved market episode.
- Exact native Linux statistical/performance/release claims remain unavailable until
  the pinned Linux matrix passes; local macOS evidence cannot substitute for that.
- Final all-model performance evidence belongs to M4 and exact retail release budgets
  belong to M7.

## First Action After Owner Disposition

The owner accepted D118 as recommended on 2026-08-10. Synchronize the decision and
foundation to `Accepted`/`READY`, verify all links, anchors, and statuses, create and
verify the dedicated gate-closure checkpoint, and then begin **M3-001 finite weighted
risk and tail primitives** with its smallest hand-calculated failing tests. No
additional milestone approval is required.
