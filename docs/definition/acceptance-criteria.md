# Release 1 Acceptance Criteria

The exact algorithms, thresholds, states, and evidence protocols are defined by the
accepted DR-01 through DR-07 packages and the synchronized normative contracts. Release
acceptance requires all applicable criteria below; an unavailable required criterion
is not a pass.

Owner-accepted D117/[ADR-0009](../adr/0009-analytical-delta-t.md) supersedes the
Student-t Monte Carlo portions of those historical packages. New Student-t evaluation
is analytical, semantic-major 2, and subject to the exact criteria below.

## Functional and interface

- Delta-normal, Historical Simulation, FHS, and Student-t conform to the closed typed
  `MarketModel` protocol and share validated inputs, valuation, risk, identity,
  availability, failure, and persistence contracts.
- Normal Monte Carlo is retained only as delta-normal validation evidence.
- Every requested `(model_id, evaluation_method)` produces exactly one discriminated
  success/failure result and common typed risk summary.
- Scenario-capable methods produce joint returns and shared valuation produces P&L;
  model code never values positions.
- Capability-dependent output uses `AVAILABLE`, `NOT_APPLICABLE`, `NOT_REQUESTED`, or
  `FAILED`; empty arrays, silent nulls, and fabricated scenario outputs are prohibited.
- The strict configuration, CLI commands, stdout schema, stderr behavior, exit codes,
  and calculation/attempt idempotency rules match accepted D044.

## Data, time, and valuation

- All daily as-of boundaries are official closes from a versioned `US_EQUITIES`
  regular-session calendar, including early closes; timezone-naive and non-session
  daily as-of inputs fail.
- The qualified calendar is constructed explicitly for `1970-01-01` through
  `2100-12-31`; its version token includes both bounds and
  `exchange-calendars:4.13.2`. Outside-domain dates and navigation beyond the first or
  last actual session fail with stable project errors, independent of wall-clock date.
- Calendar support never substitutes for instrument/provider history eligibility.
- Canonical instants are UTC RFC 3339 with exactly six fractional-second digits and
  `Z`. Exact source decimals remain exact through current valuation and hypothetical
  P&L; non-finite values and premature monetary rounding fail.
- A snapshot contains at most one non-zero position per `security_id`; duplicates,
  zero quantities, unsupported instruments/currencies, and invalid prices fail without
  aggregation or repair.
- Every held position price exactly equals the eligible as-of raw close after decimal
  normalization. Neither source overrides the other; their common value is the
  `approved_current_mark`.
- Adjusted closes construct total returns; current value and realized hypothetical P&L
  use raw closes plus explicit eligible corporate actions.
- Every daily/backtest calculation declares `STRICT_POINT_IN_TIME` or
  `RECONSTRUCTED_RESEARCH`. Strict mode enforces availability; reconstructed mode is
  labeled `RECONSTRUCTED_HISTORY` and cannot support production-validation claims.
- No future observation, fill, interpolation, implicit zero return, or unapproved
  exclusion can enter a snapshot, fit, regime, forecast, or HPL.
- Every required factor has at least 750 eligible aligned returns; 750–1,249 produces a
  short-history warning and fewer than 750 fails.
- Three consecutive unchanged raw closes warn; five reaching a held current mark fail.
  `abs(log_return) > 0.25` requires a typed disposition before approved fitting; no
  clipping or winsorization is permitted.
- Corporate-action identity, revision, availability, and canonical
  `(effective_timestamp, sequence_number, corporate_action_id)` order validate.
  Split, dividend, combined-action, correction, and ambiguity fixtures reconcile or
  fail exactly as accepted.
- Current, scenario, and frozen-position valuation reconcile independently for long,
  short, and cash components.

## Risk-measure conventions

- Scenario P&L is signed gain-positive; loss is its negative. Raw loss statistics are
  retained and public VaR/ES are non-negative loss amounts.
- Finite VaR is the left-continuous weighted empirical loss quantile with no loss-value
  interpolation. Boundary, tie, algorithm, and raw/public evidence is retained.
- ES consumes exactly the worst `1-c` probability mass, including proportional
  fractional tied-boundary mass, independently of public VaR flooring.
- Hand-calculated equal/unequal-weight, tied-boundary, all-profitable, and extreme-tail
  fixtures pass.
- Delta-normal analytical VaR/ES and Euler contributions match independent
  calculations; cash contribution is zero and all raw-risk contributions reconcile.
- Analytical delta-t VaR/ES use the covariance-matched Student-t scale and match
  independent closed-form calculations; signed Euler VaR/ES contributions reconcile by
  position and approved groups, with zero cash contribution.
- Scenario-tail ES contributions for HS and FHS reconcile by position and approved
  groups. Scenario-VaR contribution for scenario methods is `NOT_APPLICABLE` in
  Release 1.

## Models, numerical methods, and simulation

- Baseline fitting uses the latest 1,250 eligible aligned daily log returns, zero
  forecast mean, and identical comparison windows unless an explicit accepted
  model-specific requirement says otherwise.
- Ledoit–Wolf scaled-identity covariance matches independent fixtures. Symmetry
  residual `<= 1e-12` may be recorded/normalized; larger residual fails. Condition
  number `> 1e8` warns, `> 1e12` fails; positive diagonal/eigenvalues and Cholesky are
  required. Clipping, hidden jitter, stale covariance, sample-covariance substitution,
  and asset dropping are prohibited.
- Stochastic methods use explicit `Generator`/`PCG64DXSM`, a persisted unsigned
  128-bit root seed, versioned semantic child streams, and no global RNG. Model order,
  worker scheduling, and proven-operational batch size do not change scenario streams
  or logical results.
- Every scenario ID/order/factor order is stable. Every stored weight is finite,
  non-negative, explicit, and normalizes only when its compensated sum is within
  `1e-12` of one; larger error or any non-finite result fails.
- GJR-GARCH/GARCH recursions, all parameter/stationarity boundaries, deterministic
  multi-start selection, positive variance, calibration failure, warnings, and the
  sole symmetric-GARCH fallback pass hand/synthetic fixtures. No stale state or
  unapproved fallback emits output.
- FHS centering, unit sample variance, complete same-date row resampling, source-row
  lineage, dependence preservation, and one-step volatility reconstruction reconcile.
- Student-t covariance/scale parameterization `S(nu) = ((nu - 2) / nu) C`, fitted
  `2.05 <= nu <= 200` behavior, boundary failures/warnings, deterministic likelihood,
  multivariate linear projection, required `sqrt((nu - 2) / nu)` portfolio scale,
  closed-form VaR/ES, high-`nu` normal limit, analytical Euler reconciliation, and
  no-fallback rule pass independent known-parameter fixtures.
- `STUDENT_T/ANALYTICAL_DELTA_T` rejects RNG, seed, scenario count/profile, batch size,
  replication, and stochastic-precision inputs. Its scenario, empirical-tail, and
  Monte Carlo capabilities carry the exact accepted `NOT_APPLICABLE` reasons; a legacy
  scenario-contribution field uses
  `ANALYTICAL_METHOD_HAS_NO_SCENARIO_CONTRIBUTIONS`; and no Student-t
  scenario/tail/precision row is persisted.
- Historical semantic-major-v1 Student-t Monte Carlo artifacts remain readable only
  under their original immutable identifiers and are never requested, relabeled,
  migrated into manufactured analytical evidence, or pooled with v2 forecasts.
- Normal MC partitions pooled `N` over exactly 20 stable replications, satisfies the
  required expected tail count, reports replicated precision intervals, and passes all
  required `PRECISION_PASS` interval-width and pooled-consistency gates.
- Normal Monte Carlo additionally converges to analytical delta-normal VaR/ES within
  three estimated standard errors and 2% relative error when materially non-zero,
  with independently accepted moment/covariance tolerances.

## Backtesting and promotion

- CLI start/end dates are inclusive target sessions; forecast/target mappings cover
  weekends, holidays, early closes, and missing predecessors.
- Strict historical claims use exactly one eligible immutable portfolio snapshot per
  forecast session. Static-quantity replay is always labeled
  `STATIC_PORTFOLIO_RESEARCH` and cannot support promotion.
- Every estimator/model recalibrates on every forecast session. Cache reuse requires
  exact content-addressed fit identity; there is no latest-successful or stale-fit
  lookup.
- Backtests publish immutable protocol, forecast, HPL realization, evaluation-snapshot,
  and terminal-evidence calculations. Resumption validates and reuses sealed children;
  no forecast or evaluation artifact is appended or mutated.
- The observation ledger retains every scheduled target and typed disposition.
  Missing/failed rows break transition sequences and overlapping rolling windows.
- Strict/inclusive/raw/public exception fixtures, predictive boundary mass,
  Clopper–Pearson, Kupiec, Christoffersen, conditional fixed-count independence
  permutation, finite-sample likelihood references, and their edge states match
  independent calculations.
- Quantile score, FZ0, Z1, Z2, stationary-bootstrap uncertainty, paired comparisons,
  60/250-session rolling views, and frozen ex-ante volatility regimes pass deterministic
  fixtures without future data.
- Inference requires at least 250 complete consecutive observations. Promotion requires
  at least 1,000 consecutive target sessions of complete common evidence; 1,250 is the
  target.
- Holdout transitions are one-way `DRAFT -> LOCKED -> OPENED -> SPENT`. Opening always
  spends the holdout. No code path can produce `PROMOTED_BY_OWNER`; the final outcome
  remains a separate human-governance decision after independent audit. Under D123 the
  Main Agent records that decision using delegated owner authority; product runtime
  never automates model promotion and the public token remains unchanged.

## Identity, artifacts, reports, and reproducibility

- Canonical portfolio/market content is order-stable and mutation-sensitive.
  Calculation identity uses the closed discriminated envelope; irrelevant fields and
  derived IDs are omitted from their own preimages.
- Configured model and fitted-state identities cannot collide across same-family
  variants. Duplicate `(model_id, evaluation_method)` results fail.
- Accepted milestone, regression, benchmark, backtest, and release evidence comes from
  a clean commit. Explicit dirty development runs are content-hashed and labeled
  `NON_BASELINE_SOURCE`.
- Same snapshots, code source, configuration, capability-applicable root seed, and
  `NUMERICAL_EXECUTION_PROFILE_V1` produce identical logical outputs; worker counts 1,
  2, and 4 do not change them. Analytical delta-t reproducibility requires no seed.
  Cross-profile comparisons meet declared semantic tolerances rather than claiming byte
  identity.
- Attempts use create-new staging, schema/key/reconciliation validation, SHA-256
  checksums, sealing, and same-filesystem atomic rename. Readers reject unsealed,
  corrupted, unsafe-path, symlinked, wrong-ID, or sibling-manifest-mismatched artifacts.
- JSON/Parquet schemas enforce declared types, order, keys, nullability, partitions,
  versions, and compatibility. Migrations create new derived artifacts and never
  rewrite history.
- A report is a separate `REPORT_RENDER` calculation from one sealed source. Every
  displayed financial value resolves through `reconciliation.v1`; HTML is auto-escaped,
  accessible, self-contained, deterministic across retries, and has no external
  resource or broken anchor.

## Failure, security, and reliability

- Core data, domain, lineage, valuation, persistence, or reconciliation errors fail the
  calculation. `ALLOW_PARTIAL_MODELS` is explicit research-only; accepted evidence
  requires `REQUIRE_ALL_MODELS`.
- Failed calibration never silently reuses state. Every fallback is pre-approved,
  typed, visible, and subject to its evidence eligibility; Student-t has no fallback.
- Calculations/reports require no network. Configuration has no credential field;
  safe YAML rejects tags, aliases, and duplicate keys; file readers enforce approved
  roots, traversal/symlink rejection, explicit schemas, and resource limits.
- Licensed/private data, credentials, absolute home paths, environment dumps, and
  sensitive generated artifacts do not enter source control or shareable evidence.

## Performance

On the accepted Apple M2 8-core/8-GiB reference class, using the amended synthetic
100-position, 1,250-return, all-model workload with 100,000 normal-MC validation
scenarios, exact observed/enumerated scenario counts for HS/FHS/direct-HS, and no
Student-t scenario budget:

- after one unmeasured warm-up, each of three cold-content-cache `DAILY_RISK`
  repetitions completes in at most 300 seconds;
- each of three separate `REPORT_RENDER` repetitions completes in at most 60 seconds;
- calculation aggregate process-tree RSS is at most 4 GiB and report RSS at most
  1 GiB, sampled every 25 milliseconds;
- calculation plus report completes in at most 360 seconds;
- no swap increase, critical memory pressure, untracked worker, OOM, determinism
  failure, or precision-gate failure occurs;
- scenario processing remains batched and never materializes a full scenario-price
  cube.

## Quality and release

- Formatting, linting, typing, unit, integration, statistical, regression,
  adversarial, compatibility, and release-evidence checks pass in their declared
  environments.
- The exact source, universal lock, configuration/fixtures, schemas, backtest,
  benchmark, reconciled report, limitations, checksums, and independent audit form one
  immutable release-evidence bundle.
- No unresolved critical/high audit finding or release blocker remains.
- For every milestone, predecessor suite/audit/checkpoint evidence,
  the required conflict-free milestone foundation, and its compact backlog index entry
  exist before the first item begins.
- Any intentional code/design difference is recorded in the directly affected
  authoritative source; routine progress and the offline reference are not synchronized.
- The Main Agent records automatic milestone/release acceptance and permitted
  limitations under D123 without conversational approval. It selects and records the
  smallest safe deterministic resolution for any in-scope change-controlled conflict
  or missing decision before implementation.

## Accepted DR-09 acceptance addendum

**Status: OWNER-ACCEPTED; exact baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` owner-confirmed and design-finalization
gate CLOSED on 2026-08-08 by
`4c5e47693f6482d781bb1bbb23886044d5606b65`.** These are the current Release 1
acceptance criteria where DR-09 supersedes or refines D001–D075. Dependency manifests
and locks are formally qualified: technical checks and the mandatory independent audit
pass, and qualification commit `15c96cc4388564868fe15abee900616dc870b490` records
the package. M1-001 implements and verifies the shared calendar, aware-instant,
exact-decimal, identifier, canonicalization, hash, and order criteria. M1-002 implements
the internal exact-token/code/transition/precedence subset; its first-audit fixes and
local gates pass, and focused re-audit returned PASS WITH LIMITATIONS with no findings.
Milestone 1 later completed at checkpoint
`21af7d994e0389d474bd21df0adaeb8d6b586901`. All eight M2 items are complete,
including D115's strict loopback workflow/API and D116's accessible bundled browser
input flow. The M2 full suite and independent audit pass, and checkpoint
`744a07da5a9cd517a829c8a125eaf734d70e842d` records the package. The M3 D112
foundation is READY under owner-accepted D118/ADR-0010; market-model, risk, and
backtest criteria remain pending bounded work after the gate-closure checkpoint.

### Accepted retail portfolio and dashboard evidence

- `RETAIL_WEIGHT_PORTFOLIO_V1` property/boundary tests cover positive USD amounts with
  at most 18 significant and two fractional digits, one/100-row limits, exact decimal
  100% weights with 12-fractional/18-significant-digit limits, zero/negative/over-100%
  cases, duplicates, 1–20-character ASCII ticker syntax/case normalization and
  ambiguity, unsupported listings/share classes, and correction-as-new-intent behavior.
- The dashboard never silently normalizes weights, infers cash, aggregates duplicates,
  substitutes listings, or represents amount/weights as shares, lots, cost basis,
  trading, or actual historical performance.
- Hand fixtures prove `V0 = amount`, scenario value as allocation dollars times
  exponentiated factor return, and one-session
  `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D` from exact rational allocation/origin-close
  synthetic units through D025 raw-close/split/dividend HPL. Separate ten-session
  fixtures prove `STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION` from
  sealed origin/terminal adjusted-close gross relatives. A dividend before the terminal
  session plus a later price move must make the cash-HPL and provider-reinvested values
  diverge as expected; identities, ledgers, and labels remain separate and no exact
  reconciliation is attempted. No tradable shares/residual cash are created;
  missing/ambiguous actions fail the one-session HPL, rational money converts to
  binary64 only for scores, and long-only scenario loss never exceeds input notional.
- Retail input has no user price: the eligible sealed provider raw close is the sole
  `approved_current_mark`, while accepted D034 reconciliation remains unchanged for
  quantity workflows. Duplicate stable resolutions fail after lookup. Exact common-
  stock success requires OpenFIGI/Tiingo agreement and ordered dual-source lineage.
  ADR/depositary receipt, preferred, closed-end-fund, mutual-fund, ETF/ETP, ETN,
  derivative, missing-FIGI/taxonomy, cross-source mismatch, and user-SPY rejection
  boundaries are explicit; pinned system SPY succeeds only with its exact identity.
- The six required sections—portfolio builder, overview, comparison, drivers,
  backtesting, and data/methodology/lineage—show dollars and percentages, common as-of
  data, model/horizon/capability/evidence states, data vintage, warnings, and sealed
  identifiers. Every displayed financial value reconciles to an identified compatible
  sealed result cell; browser/application/presentation code performs no financial math.
- Volatility, drawdown, provider-resolved SPY beta/correlation, concentration/effective
  holdings, diversification, supported contributions, distribution/tail views, model
  dispersion, data quality, and backtest outputs reconcile to independent fixtures.
  Scenario ES contributions reconcile; scenario VaR contribution remains unavailable.
- Under `TIINGO_EOD_V1`, sector concentration is explicitly `NOT_AVAILABLE` because
  the provider contract does not supply the governed point-in-time taxonomy needed for
  that metric. No label, sector, or classification is inferred from ticker text.
- `RETAIL_ANALYTICS_V1` hand fixtures cover 252-session target-weight annualized
  volatility, same-row SPY beta/correlation including zero variance, 1,250 and
  750–1,249-session drawdown, HHI/effective holdings, both diversification measures,
  missing-row exclusion, exact displayed windows, and proof the outputs do not feed
  model/backtest calculations.
- Keyboard-only, screen-reader, focus/error-summary, contrast, zoom/reflow,
  reduced-motion, responsive-layout, and chart table/text-equivalent evidence passes.
  No meaning relies on color alone.
- End-to-end success, validation failure, provider failure, stale-cache consent,
  partial-model, unavailable-ten-session, cancellation, retry, report, refresh, and
  reload flows preserve identity and visible state. Recommendation, consensus/best VaR,
  safe/pass/proven, maximum-loss, actual-performance, and regulatory claims cannot be
  emitted.
- Versioned contract tests cover portfolio validation, provider-connection status and
  dedicated ephemeral credential setup/removal, ticker resolution, workflow creation,
  status/events, exact stale-cache consent, cancellation, exact sealed-attempt
  dashboard reads, report rendering, and report-attempt status. A calculation request
  never contains a provider credential, and a read keyed only by `calculation_id` is
  prohibited.

### Accepted online acquisition evidence

- `MARKET_DATA_ACQUISITION` is a nondeterministic request/attempt workflow separate
  from downstream financial calculations. Fixtures distinguish canonical request,
  unique network attempt, workflow, content-addressed snapshots, downstream calculation,
  and sealed financial attempt; identical requests may produce corrected content.
  The canonical provider-work payload contains only bounded OpenFIGI mapping intent and
  Tiingo symbols/date ranges, never amount, weights, analytics, or results; in-memory
  Tiingo authentication is excluded from
  identity and retained safe metadata. Synthetic/shareable fixtures prove deterministic canonicalization and
  row-order-independent snapshot identity.
- OpenFIGI/Tiingo zero/multiple/missing/inconsistent mapping, symbol ambiguity/history,
  inactive/delisted listings, share class, currency/type, split, dividend, correction,
  stale session, missing history, quota preflight, rate limit/retry-after, timeout,
  malformed/oversized response, authentication, redirect, TLS, and cache corruption
  fail or warn exactly under the versioned policy. Neither required resolution source
  substitutes for the other and no price/action provider is mixed.
- `TIINGO_EOD_FINALIZED_SESSION_V1` selects the most recent session past 20:15
  America/New_York and otherwise the previous finalized session. A stale sealed cache
  is used only after fresh failure and explicit consent, with distinct identity, exact
  age, and `STALE_CACHED_DATA`; eligibility expires after the earlier of three
  completed US-equity sessions or seven calendar days. D114 fixtures prove exact
  Eastern age, exclusive fourth-session/eighth-day expiry, offer/consent recheck,
  matching failed fresh attempt, payload-digest integrity, same security scope/policy,
  and no price/action-provider mixing.
- Tests prove `market_data_cutoff` is the selected official close,
  `forecast_issued_at` is the later forecast seal, a strict forward forecast seals
  before next-session open, and current retrieval never fabricates historical
  availability. Closed `historical_mode` and required `history_origin` mappings cannot
  be conflated.
- Except for the dedicated ephemeral same-origin credential-setup request, credentials
  are absent from browser and API requests; they are never echoed or persisted by the
  browser and are absent from URLs, logs, errors, configs, environment dumps, hashes,
  manifests, artifacts, reports, fixtures, and commits. Raw licensed payloads are
  absent from browser persistence/service-worker caches and redistribution artifacts.
  Attribution/licensing review passes and raw provider data are not redistributed.
- `TIINGO_CREDENTIAL_CUSTODY_V1` accepts only exact graphic-ASCII tokens, persists
  only with consent through a qualified native OS secret-store backend, reports
  unavailable/write failure as a visible session-only fallback, and reads
  `EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN` only when development access was explicitly
  enabled. Its closed status is secret-free and cannot claim provider verification.
- Downstream risk, backtesting, and report execution pass with network denied and use
  one coherent sealed provider/snapshot lineage. Reconstructed, archived, and strict
  point-in-time evidence cannot be relabeled or pooled; corrections create new IDs.

### Accepted deterministic FHS and horizon evidence

- Hand-calculated fixtures prove GJR/GARCH residual normalization, exact one-row
  one-session enumeration, one-step/horizon-one scaling, ten-step variance/leverage
  recursion, intermediate states, the exact 1,241 chronological overlapping/non-circular
  blocks from the required latest 1,250 consecutive-session window, whole-capability
  gap invalidation, equal weights, complete source lineage,
  compounding/overflow behavior, terminal-return application, and frozen allocation.
- FHS exposes no RNG, requested scenario-count, or replication input and produces the
  same logical and byte-stable artifacts across worker count, order, batching, retry,
  and replay. Normal-MC RNG/precision behavior remains unchanged; analytical delta-t
  instead proves deterministic formula, fitted-scale, contribution, and no-stochastic-
  field behavior.
- Tests explicitly prohibit FHS replacement/resampling, circular blocks, independent
  factor/day selection, drift, square-root-of-time scaling, and within-horizon
  rebalancing.
- Ten-session FHS and direct HS use the same latest 1,250 aligned residual/return rows,
  and those rows must represent 1,250 consecutive eligible US-equity sessions. They
  therefore enumerate exactly 1,241 blocks; any gap makes both ten-session methods
  unavailable rather than reducing or bridging the block set. Exact block/tail probability,
  fractional boundary mass, distinct cluster count, and source range reconcile. At
  1,241 blocks, 99% VaR is the 13th-worst loss and 97.5% ES consumes the 31 worst plus
  2.5% of the 32nd-worst loss.
- Direct-HS count/weight/gap/terminal-value and cross-asset complete-row fixtures pass
  against deterministic FHS. The one-session grid is preserved; both required methods
  supply ten-session public 99% VaR, public 97.5% ES, and stored matching 97.5% VaR.
  Other model/horizon pairs are `NOT_APPLICABLE`; no scaled substitute is emitted.
- If either required ten-session method/history is unavailable, preserved one-session
  detail is sealed only as `PARTIAL`, with explicit reason and no successful headline
  or completion badge. The inverse is prohibited.

### Accepted static-weight and overlap-aware backtesting evidence

- Dashboard history resets the same amount/weights at each origin, holds the starting
  allocation without user-directed trading or cross-holding rebalancing inside each
  horizon, uses horizon-specific D025 HPL/total-return realization identities, and is
  visibly `STATIC_TARGET_WEIGHT_RESEARCH`, `historical_mode`, `history_origin`, and
  provider display label. It cannot be pooled
  with strict quantity-snapshot/raw-close-action HPL or used for promotion.
- Future-data and revised-vintage contamination tests cover fit, forecast, realization,
  cache, benchmark, and regime inputs for both horizons. Forecast/realization delay,
  pending states, missing origins, and complete-ledger reconciliation pass.
- Ten-session pooled exception/score/diagnostic intervals use only
  `OVERLAP_AWARE_SEGMENTED_STATIONARY_BOOTSTRAP_10D_V1` with base length
  `max(10, ceil(n^(1/3)))`, specified half/double sensitivities, complete same-origin
  vectors, `n = inferential_origin_count`, separately retained
  `complete_origin_count`/short-segment exclusions, and no gap bridging. Exact/Clopper–
  Pearson intervals and iid diagnostics are cohort-only across ten immutable
  `expected_schedule_index mod 10` cohorts; gaps preserve schedule slots and never
  trigger reindexing. Matching 97.5% VaR/ES FZ0,
  Z1/Z2, severity, loss/VaR, predictive-boundary evidence, and paired scores reconcile.
- Synthetic calibrated, miscalibrated, heavy-tail, and clustered processes meet declared
  tolerances. Pooled iid p-values, regulatory traffic lights, binary ES pass/fail, and
  automatic promotion cannot be emitted for overlapping ten-session evidence.
- Evidence-tier thresholds use only `inferential_origin_count` and render exactly at
  boundary cases: below 250
  `NOT_ENOUGH_EVIDENCE`, 250–999 `LIMITED_EVIDENCE`, 1,000–2,499
  `DIAGNOSTIC_EVIDENCE`, 2,500–4,999 `DEEP_DIAGNOSTIC_EVIDENCE`, and 5,000 or more
  `TARGET_DIAGNOSTIC_DEPTH`. Every tier remains diagnostic, promotion-ineligible, and
  limited to the approved calibration vocabulary without safe/pass/accurate/proven
  language. Both origin counts are displayed; an empty schedule-preserving cohort caps
  the result below `DEEP_DIAGNOSTIC_EVIDENCE`.

### Accepted security, compatibility, and release evidence

- Versioned API schemas, typed errors, workflow transitions, cancellation/retry,
  compatible sealed-only reads, CORS/Host/Origin/anti-CSRF/CSP controls, escaping,
  response/row/symbol/retry/time/bandwidth limits, and loopback-only binding pass
  adversarial and end-to-end tests.
- `LOCAL_LOOPBACK_API_V1` rejects unknown/coerced JSON, duplicate Host/Origin/CSRF
  headers, query strings, CORS preflight, non-loopback hosts, cross-origin requests,
  missing/incorrect CSRF, non-JSON or unbounded/over-64-KiB bodies, and exposed API
  documentation; secret inputs and unexpected exception context never appear in a
  response or executable schema outside the one dedicated credential request.
- Browser assets are bundled; there is no CDN, telemetry, remote persistence, hosted or
  LAN service, browser financial storage, or inline untrusted HTML. Exact dependency
  versions and locks are formally qualified under ADR-0003. D115's loopback service
  and D116's bounded browser assets, credential/storage isolation, input behavior, and
  baseline accessibility evidence are locally implemented; sealed financial-result
  presentation remains later dashboard work.
- The 100-position benchmark measures acquisition separately from network-isolated risk
  calculation. Source, lock, candidate config, synthetic fixtures, artifacts, reports,
  licenses, security scans, accessibility evidence, Markdown/ADR/config/diagram/roadmap/
  offline-HTML synchronization, and an independent public-interface/core-behavior audit
  form one clean immutable release package.
- `RETAIL_PERFORMANCE_BUDGET_V1` proves synthetic 100-position acquisition replay,
  canonicalization, validation, and sealing within 30 seconds/2 GiB; preflights quota
  and fails before partial acquisition if the workflow cannot complete within 15
  minutes; retains the 300-second/4-GiB financial-calculation and 60-second/1-GiB
  report gates; builds and reads the dashboard projection within 2 seconds/512 MiB;
  renders the received overview within 2 seconds; and keeps ordinary local UI
  interactions within 100 milliseconds. Live-provider timing is observational only.

Accepted D106 withdraws D076 and D080–D083 as superseded. D077–D079 and D084–D086
remain only a narrowed **Proposed post-Release-1** Canadian regulatory-research
package. No retained regulatory identity/evidence can substitute for or combine with
the retail ten-session methods.
