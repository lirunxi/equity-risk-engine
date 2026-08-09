# Decision Log

## Acceptance record

- D001–D012 and D023–D027 are the original accepted project baseline.
- D028–D030 were accepted through DR-01 on 2026-07-25.
- The project owner accepted DR-02 through DR-07 as recommended on 2026-07-25,
  accepting D031–D075 and the refinements to D013–D021.
- The accepted design-review packages retain the exact alternatives, formulas,
  thresholds, interfaces, failure behavior, verification evidence, and reversal rules.
  This log is the concise index, not a competing specification.
- D022's eventual primary-model outcome remains evidence-deferred. D065 has accepted
  the process: only the owner may decide it after a locked, spent holdout and
  independent audit.
- The project owner accepted DR-09, D087–D107, and ADR-0005–ADR-0007 in full on
  2026-08-08. They are the current Release 1 design and supersede or refine only the
  identified portions of D001–D075.
- On 2026-08-08 the owner confirmed exact candidate design-baseline commit
  `b4aed678ebe3ca518fb6676eb991702894fe9047` and directed this separate closure record;
  the design-finalization gate is **CLOSED** by
  `4c5e47693f6482d781bb1bbb23886044d5606b65`.
- The exact dependency manifests and locks now exist: `uv` 0.12.1 with one universal
  `uv.lock` for standard GIL-enabled CPython 3.11–3.14 on macOS arm64/Linux x86_64;
  Node 24.18.1 with npm 11.16.0 and `package-lock.json`; exact direct dependencies in
  `pyproject.toml` and `package.json`; and Playwright 1.62.1 with Chromium 151 revision
  1234, Firefox 153 revision 1538, and WebKit 26.5 revision 2336.
- Pre-M1 dependency qualification **PASS**: technical checks passed and the mandatory
  independent read-only audit returned PASS with no findings. Qualification commit
  `15c96cc4388564868fe15abee900616dc870b490` records the audited package as the
  development baseline. M1-001 subsequently implemented the accepted internal domain
  primitives and is complete. M1-002 internal closed tokens, typed stable codes, pure
  status policy, shareable fixture, and deterministic tests now exist. Its first audit's
  two Medium findings are corrected; 25 focused/64 full tests, synchronization, and
  local gates pass. Focused re-audit returned PASS WITH LIMITATIONS with no findings.
  M1-002 is complete; no executable public schema or M1-003+ behavior has started.
- Accepted D106 withdraws D076 and D080–D083 as superseded. D077–D079 and D084–D086
  remain proposed, narrowed post-Release-1 Canadian regulatory research.
- On 2026-08-09 the owner accepted D112's permanent Milestone Foundation Entry Gate.
  D111 is already allocated to separate active M2 work and remains outside this
  governance change. D112 applies after the milestone already in progress closes and
  therefore does not interrupt or retroactively re-plan that milestone.
- D112 also fixes the open-milestone working set: do not repeat repository-wide source
  discovery; use the foundation and its mapped sources unless code, tests, or audit
  evidence reveals a genuine inconsistency. The prospectively exempted milestone uses
  its existing accepted plans and mapped sources equivalently.

## Accepted decisions

| ID | Accepted decision | Status or detailed source |
|---|---|---|
| D001 | Build a research-grade internal risk and model-comparison platform without a regulatory-approval claim | Accepted baseline |
| D002 | Support long and short US cash equities and ETFs | Accepted baseline |
| D003 | Use USD as the Release 1 base currency | Accepted baseline |
| D004 | Use a one-US-trading-session close-to-close horizon | Accepted baseline |
| D005 | Use log returns and zero default drift | Accepted baseline |
| D006 | Report VaR at 95%, 97.5%, and 99% and ES at 97.5% and 99% | Accepted baseline |
| D007 | Use frozen-position hypothetical P&L as the primary backtesting target | Accepted baseline |
| D008 | Begin at validated local CSV/Parquet input boundaries | Accepted baseline |
| D009 | Use delta-normal, Historical Simulation, FHS, and Student-t as the four Release 1 families | Accepted baseline |
| D010 | Target a Python package, CLI, JSON/Parquet artifacts, and HTML reports | Accepted baseline |
| D011 | Defer options, global assets, dashboards, and regulatory capital | Accepted baseline |
| D012 | Make model promotion human-approved and evidence-based | Accepted baseline |
| D013 | Target the most recent 1,250 eligible aligned daily returns for baseline fitting | Accepted and refined by D045 |
| D014 | Require at least 750 eligible aligned returns for every required factor | Accepted and refined by D036 |
| D015 | Use Ledoit–Wolf linear shrinkage covariance with a scaled-identity target | Accepted and refined by D049 |
| D016 | Use Gaussian-QMLE GJR-GARCH(1,1), with symmetric GARCH(1,1) as the sole explicit FHS fallback | Accepted and refined by D053–D055 |
| D017 | Use centered, unit-sample-variance standardized residual rows for FHS | Accepted and refined by D056 |
| D018 | Use a covariance-matched zero-location multivariate Student-t with one fitted common degrees-of-freedom parameter | Accepted and refined by D057 |
| D019 | Use versioned left-continuous weighted VaR and exact probability-mass ES algorithms | Accepted and refined by D046–D047 |
| D020 | Use the exact coverage, independence, score, ES-calibration, and bootstrap diagnostics in DR-06 | Accepted and refined by D061–D062 |
| D021 | Use auto-escaped Jinja2 plus deterministic embedded Matplotlib SVG for self-contained HTML reports | Accepted and resolved by D068 |
| D023 | Represent cash as portfolio-level settled USD cash | Accepted baseline |
| D024 | Require observation availability and immutable data-vintage lineage | Accepted baseline |
| D025 | Reconstruct hypothetical P&L from raw closes plus explicit splits and dividends | Accepted baseline |
| D026 | Separate deterministic calculation identity from execution-attempt identity | Accepted baseline |
| D027 | Compute ES from raw probability-tail mass and floor only the public value | Accepted baseline |
| D028 | Limit positions to US-listed common equities and ETFs plus settled USD cash; use ETFs for index exposure | [Accepted DR-01](../planning/design-review-01-scope-and-capabilities.md) |
| D029 | Treat normal Monte Carlo as delta-normal validation, not a fifth family or promotion candidate | [Accepted DR-01](../planning/design-review-01-scope-and-capabilities.md) |
| D030 | Represent capability-dependent outputs with `AVAILABLE`, `NOT_APPLICABLE`, `NOT_REQUESTED`, or `FAILED` | [Accepted DR-01](../planning/design-review-01-scope-and-capabilities.md) |
| D031 | Use a versioned `US_EQUITIES` session calendar, aware instants, and canonical six-microsecond-digit UTC timestamps | [Accepted DR-02](../planning/design-review-02-time-data-and-valuation-inputs.md) |
| D032 | Preserve exact source decimals through current valuation/HPL; use finite binary64 for numerical calculations; round only for display | [Accepted DR-02](../planning/design-review-02-time-data-and-valuation-inputs.md) |
| D033 | Permit at most one non-zero position per `security_id`; reject duplicates and zero quantities without aggregation | [Accepted DR-02](../planning/design-review-02-time-data-and-valuation-inputs.md) |
| D034 | Require exact position-price/raw-close reconciliation and use the common value as `approved_current_mark` | [Accepted DR-02](../planning/design-review-02-time-data-and-valuation-inputs.md) |
| D035 | Require explicit `STRICT_POINT_IN_TIME` or `RECONSTRUCTED_RESEARCH` mode for every daily/backtest calculation | [Accepted DR-02](../planning/design-review-02-time-data-and-valuation-inputs.md) |
| D036 | Enforce 750 aligned observations, no filling, 3/5-session stale controls, and a 25% absolute-log-return review trigger | [Accepted DR-02](../planning/design-review-02-time-data-and-valuation-inputs.md) |
| D037 | Give corporate actions immutable revision/order identity and fail on ambiguous ordering or terms | [Accepted DR-02](../planning/design-review-02-time-data-and-valuation-inputs.md) |
| D038 | Use the approved synthetic/shareable Milestone 1 fixture catalog with inspectable expected values | [Accepted DR-02](../planning/design-review-02-time-data-and-valuation-inputs.md) |
| D039 | Content-address portfolio and market snapshots from schema-versioned canonical business content | [Accepted DR-03](../planning/design-review-03-identity-controls-and-interfaces.md) |
| D040 | Derive `calculation_id` from one canonical discriminated run-type envelope with irrelevant fields omitted | [Accepted DR-03](../planning/design-review-03-identity-controls-and-interfaces.md) |
| D041 | Require clean-commit source for accepted evidence and fully label/content-hash explicitly enabled dirty development runs | [Accepted DR-03](../planning/design-review-03-identity-controls-and-interfaces.md) |
| D042 | Separate typed control findings, calculation failures, operational events, fallbacks, and result availability | [Accepted DR-03](../planning/design-review-03-identity-controls-and-interfaces.md) |
| D043 | Allow only `REQUIRE_ALL_MODELS` or explicitly research-only `ALLOW_PARTIAL_MODELS`; accepted evidence requires all models | [Accepted DR-03](../planning/design-review-03-identity-controls-and-interfaces.md) |
| D044 | Use a strict versioned configuration and CLI contract with no unknown, duplicate, ambiguous, or hidden deterministic inputs | [Accepted DR-03](../planning/design-review-03-identity-controls-and-interfaces.md) |
| D045 | Fit baseline models on the latest 1,250 eligible aligned returns, warning at 750–1,249 and failing below 750 | [Accepted DR-04](../planning/design-review-04-risk-primitives-and-baselines.md) |
| D046 | Use left-continuous weighted empirical loss quantiles without loss interpolation; retain raw values/boundary evidence | [Accepted DR-04](../planning/design-review-04-risk-primitives-and-baselines.md) |
| D047 | Compute ES as the weighted mean of exactly the worst tail mass, including fractional tied-boundary mass | [Accepted DR-04](../planning/design-review-04-risk-primitives-and-baselines.md) |
| D048 | Use analytical delta-normal as the zero-mean signed-dollar-exposure control; cash has zero market exposure | [Accepted DR-04](../planning/design-review-04-risk-primitives-and-baselines.md) |
| D049 | Use versioned Ledoit–Wolf scaled-identity covariance with explicit matrix-health gates and no silent repair | [Accepted DR-04](../planning/design-review-04-risk-primitives-and-baselines.md) |
| D050 | Use NumPy `Generator`/`PCG64DXSM`, a mandatory unsigned 128-bit root seed, and stable semantic child streams | [Accepted DR-04](../planning/design-review-04-risk-primitives-and-baselines.md) |
| D051 | Store explicit finite non-negative scenario weights and normalize only totals within `1e-12` under a versioned policy | [Accepted DR-04](../planning/design-review-04-risk-primitives-and-baselines.md) |
| D052 | Require delta-normal VaR/ES contributions and scenario-tail ES contributions; do not claim Release 1 scenario VaR contributions | [Accepted DR-04](../planning/design-review-04-risk-primitives-and-baselines.md) |
| D053 | Use a zero-mean univariate conditional-volatility protocol per ordered risk factor | [Accepted DR-05](../planning/design-review-05-advanced-market-models.md) |
| D054 | Use constrained Gaussian-QMLE GJR-GARCH(1,1) with symmetric GARCH(1,1) as the only fallback | [Accepted DR-05](../planning/design-review-05-advanced-market-models.md) |
| D055 | Require deterministic versioned multi-start calibration and all convergence/constraint/recursion/diagnostic gates | [Accepted DR-05](../planning/design-review-05-advanced-market-models.md) |
| D056 | Build FHS from centered unit-sample-variance complete residual rows and current one-step volatility forecasts | [Accepted DR-05](../planning/design-review-05-advanced-market-models.md) |
| D057 | Use a zero-location covariance-matched multivariate Student-t with common fitted degrees of freedom and scenario scale; no fallback | [Accepted DR-05](../planning/design-review-05-advanced-market-models.md) |
| D058 | Distinguish evidence-eligible historical snapshot schedules from always-labeled static-quantity research replays | [Accepted DR-06](../planning/design-review-06-backtesting-and-promotion.md) |
| D059 | Recalibrate every forecast session and reuse cache only for exact content-addressed fit identity | [Accepted DR-06](../planning/design-review-06-backtesting-and-promotion.md) |
| D060 | Preserve an immutable complete-schedule observation ledger with typed dispositions and no silent deletion/bridging | [Accepted DR-06](../planning/design-review-06-backtesting-and-promotion.md) |
| D061 | Use strict/inclusive exception counts, randomized-boundary inference, exact intervals, and finite-sample likelihood references as diagnostic screens | [Accepted DR-06](../planning/design-review-06-backtesting-and-promotion.md) |
| D062 | Use quantile score, FZ0, Z1, and Z2 with deterministic stationary-bootstrap uncertainty | [Accepted DR-06](../planning/design-review-06-backtesting-and-promotion.md) |
| D063 | Define ex-ante low/normal/high volatility regimes from a frozen owner-approved broad-market ETF reference | [Accepted DR-06](../planning/design-review-06-backtesting-and-promotion.md) |
| D064 | Require 250 complete observations for inference and 1,000 complete common target sessions for promotion, targeting 1,250 | [Accepted DR-06](../planning/design-review-06-backtesting-and-promotion.md) |
| D065 | Permit automation to assess evidence, never promotion; only the owner decides after locked/spent holdout review and audit | [Accepted DR-06](../planning/design-review-06-backtesting-and-promotion.md) |
| D066 | Use a local content-addressed artifact store with immutable staged, validated, checksummed, sealed, atomically published attempts | [Accepted DR-07](../planning/design-review-07-persistence-reporting-and-release.md) |
| D067 | Use explicit versioned JSON/Parquet schemas, keys, ordering, nullability, compatibility, and retention; CSV is ingestion-only | [Accepted DR-07](../planning/design-review-07-persistence-reporting-and-release.md) |
| D068 | Produce one self-contained auto-escaped HTML report with deterministic embedded SVG and source-cell reconciliation | [Accepted DR-07](../planning/design-review-07-persistence-reporting-and-release.md) |
| D069 | Benchmark cold `DAILY_RISK` and separate `REPORT_RENDER` calculations against the accepted time/memory/determinism workload | [Accepted DR-07](../planning/design-review-07-persistence-reporting-and-release.md) |
| D070 | Support GIL CPython 3.11–3.14, identify numerical execution, and use one governed universal `uv.lock` | [Accepted DR-07](../planning/design-review-07-persistence-reporting-and-release.md) |
| D071 | Keep Release 1 single-user, local-file, offline, safe-parsing, provenance-focused, and private by default | [Accepted DR-07](../planning/design-review-07-persistence-reporting-and-release.md) |
| D072 | Accept Release 1 only from immutable clean-tagged source/lock/config/fixture/backtest/benchmark/report/audit evidence | [Accepted DR-07](../planning/design-review-07-persistence-reporting-and-release.md) |
| D073 | Keep the synchronized offline HTML reference and remove the nested site starter only after separate explicit approval | [Accepted DR-07](../planning/design-review-07-persistence-reporting-and-release.md) |
| D074 | Use the closed typed `MarketModel` protocol and collision-resistant definition/configuration/model/fitted-state identities | [Accepted DR-04](../planning/design-review-04-risk-primitives-and-baselines.md) |
| D075 | Use exactly 20 deterministic stochastic replications, pooled-total allocation, quantitative precision gates, and normal-MC convergence evidence | [Accepted DR-04](../planning/design-review-04-risk-primitives-and-baselines.md) |

## DR-08 disposition and remaining proposed post-Release-1 decisions

Accepted D106 withdrew D076 and D080–D083 on 2026-08-08. The other decisions below
remain proposed by
[DR-08](../planning/design-review-08-canadian-regulatory-alignment.md); they do not
change the accepted Release 1 retail design, the closed design-finalization gate, or
the formally qualified pre-M1 dependency baseline.

| ID | Proposed decision | Status or detailed source |
|---|---|---|
| D076 | Preserve the accepted one-day Release 1 baseline and treat Canadian regulatory alignment as post-Release-1 scope unless the owner explicitly reopens it | Withdrawn/Superseded on 2026-08-08 by [accepted D106 / DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) |
| D077 | Pin Canadian bank regulatory research to `OSFI_CAR_2026_CH9_2025_09_11`, subject to an institution-owned applicability and prudential-perimeter record, including SMSB notice or any dual OSFI/CIRO perimeter; monitor draft CAR 2027 without treating it as final | [Proposed DR-08](../planning/design-review-08-canadian-regulatory-alignment.md) |
| D078 | Implement and independently reconcile supported cash-equity/FX SA components before a Canadian rules-alignment claim; prohibit institution-wide SA or BCAR-readiness claims without complete confirmed-perimeter coverage | [Proposed DR-08](../planning/design-review-08-canadian-regulatory-alignment.md) |
| D079 | Treat IMA as optional cash-equity methods research that never replaces SA and cannot be used for capital without complete institutional integration, the 50% coverage test, desk eligibility, and explicit OSFI approval | [Proposed DR-08](../planning/design-review-08-canadian-regulatory-alignment.md) |
| D080 | Add 99% ten-business-day VaR only as the explicitly non-regulatory `MANAGEMENT_HS_10D_99` metric | Withdrawn/Superseded on 2026-08-08 by [accepted D106 / DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) |
| D081 | Use direct deterministic equally weighted overlapping ten-session historical scenarios as the primary management estimator; prohibit square-root-of-time and ordinary resampling bootstrap as its point estimator; extend total-return-equivalent `P*` scenarios and use separate raw-close/action HPL with governed FX cut-offs and exclusions | Withdrawn/Superseded on 2026-08-08 by [accepted D106 / DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) |
| D082 | Permit recursive ten-step FHS only as a separately identified challenger requiring incremental held-out evidence | Withdrawn/Superseded on 2026-08-08 by [accepted D106 / DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) |
| D083 | Preserve one-day APL/HPL VaR backtesting and PLA for OSFI IMA and evaluate management ten-day VaR in a separate overlap-aware ledger | Withdrawn/Superseded on 2026-08-08 by [accepted D106 / DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) |
| D084 | Add institution/SMSB status, prudential perimeter, reporting-currency/FX, issuer/fund taxonomy, RFET, 2007–09-capable stress history, ten-year DRC history, price-verification evidence, and APL/HPL/RTPL data; fail closed when required fields are missing | [Proposed DR-08](../planning/design-review-08-canadian-regulatory-alignment.md) |
| D085 | Include purpose profile, horizon, rule set, reporting currency, approach, supervisor, legal entity, prudential perimeter, book/desk, supported-coverage status, approval reference, and claim status in deterministic identity and every affected key, artifact, report, and comparison boundary | [Proposed DR-08](../planning/design-review-08-canadian-regulatory-alignment.md) and [proposed ADR-0004](../adr/0004-separate-regulatory-and-management-risk-profiles.md) |
| D086 | Prohibit regulatory-compliance, approval, capital-use, or filing-eligible claims until all applicable calculation, governance, reconciliation, validation/audit, and external approval gates pass | [Proposed DR-08](../planning/design-review-08-canadian-regulatory-alignment.md) |

## Accepted DR-09 Release 1 replacement decisions

The project owner accepted the following decisions in full on 2026-08-08 through
[DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md)
and ADR-0005/0006/0007. They supersede or refine the conflicting
portions of D001, D004, D008, D010, D011, D030–D031, D035, D039–D040, D044, D050,
D056, D058, D061–D064, D066–D071, D074, and D075 and preserve unaffected D001–D075
controls. D076 and D080–D083 are withdrawn/superseded; D077–D079 and D084–D086 remain
a narrowed proposed post-Release-1 Canadian regulatory-research package. The owner
confirmed exact candidate baseline `b4aed678ebe3ca518fb6676eb991702894fe9047` and
closed the design-finalization gate on 2026-08-08 through
`4c5e47693f6482d781bb1bbb23886044d5606b65`. Dependency manifests and locks are
formally qualified: technical checks and the mandatory independent audit pass, and the
qualification commit `15c96cc4388564868fe15abee900616dc870b490` records the
package. M1-001 subsequently implemented the accepted shared domain primitives and
tests only. During its mandatory audit, the owner accepted D108 on 2026-08-09 to make
the calendar support domain reproducible; the bounded correction and regression tests
are implemented. Final gates and synchronized documentation/offline reference pass,
and the focused independent re-audit returned PASS WITH LIMITATIONS with no findings;
pinned CI owns the disclosed wider runtime matrix. M1-001 is complete. M1-002 internal
vocabulary/status policy/tests pass local gates after the first-audit fixes; focused
re-audit returned PASS WITH LIMITATIONS with no findings. M1-002 is complete; no
executable public schema or M1-003+ bounded item has started.

| ID | Accepted decision | Status or detailed source |
|---|---|---|
| D087 | Make a polished local browser dashboard the Release 1 primary surface for self-directed retail investors; retain CLI only as a secondary adapter and keep the product educational, non-advisory, and non-regulatory | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) and [accepted ADR-0005](../adr/0005-local-retail-dashboard-and-api-boundary.md) |
| D088 | Use `RETAIL_WEIGHT_PORTFOLIO_V1`: the only ordinary analysis inputs are positive USD amount, 1–100 distinct supported tickers, and positive long-only decimal weights summing exactly to 100%; there is no price/history upload, manual price, silent normalization, or cash residual | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) and [accepted ADR-0005](../adr/0005-local-retail-dashboard-and-api-boundary.md) |
| D089 | Resolve ticker intent into a sealed provider-resolution and portfolio snapshot; ticker is not a key, ambiguity fails, and amount/weights do not claim actual positions or performance | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md), [accepted ADR-0005](../adr/0005-local-retail-dashboard-and-api-boundary.md), and [accepted ADR-0006](../adr/0006-governed-online-eod-market-data.md) |
| D090 | Add a separate nondeterministic online `MARKET_DATA_ACQUISITION` request/attempt boundary and use `TIINGO_EOD_V1` as the first provider adapter with one-time per-user token setup, attribution, sealed canonical/raw-digest lineage, and no silent provider mix/fallback | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) and [accepted ADR-0006](../adr/0006-governed-online-eod-market-data.md) |
| D091 | Select only a provider-finalized US session, show as-of/freshness, allow explicit stale-cache consent after fresh failure only until the earlier of three completed sessions or seven calendar days, and fail acquisition anomalies with typed remediation | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) and [accepted ADR-0006](../adr/0006-governed-online-eod-market-data.md) |
| D092 | Retain closed `RECONSTRUCTED_RESEARCH`/`STRICT_POINT_IN_TIME` modes, add provider/archive `history_origin`, display `RECONSTRUCTED_PROVIDER_HISTORY`/`ARCHIVED_POINT_IN_TIME`, and never promote current vendor history into point-in-time evidence | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) and [accepted ADR-0006](../adr/0006-governed-online-eod-market-data.md) |
| D093 | Keep calculations/reports network-isolated; exclude credentials from ordinary local analysis/acquisition API payloads, canonical identities, browser persistence, artifacts, hashes, logs, and configuration examples; allow only the dedicated ephemeral same-origin credential-setup request and in-memory outbound provider authentication | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) and [accepted ADR-0006](../adr/0006-governed-online-eod-market-data.md) |
| D094 | Use a bundled React/TypeScript client and FastAPI/Python loopback service behind versioned same-origin APIs; UI/application layers orchestrate and visualize but perform no financial math | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) and [accepted ADR-0005](../adr/0005-local-retail-dashboard-and-api-boundary.md) |
| D095 | Replace random FHS row resampling with `DETERMINISTIC_FILTERED_HISTORICAL_1D`, enumerating every complete normalized residual row once with equal weight and no RNG/replication/scenario-count input | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) and [accepted ADR-0007](../adr/0007-deterministic-fhs-and-ten-session-backtesting.md) |
| D096 | Add `DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D`: require the latest 1,250 aligned rows to be consecutive eligible US-equity sessions, enumerate the resulting exact 1,241 overlapping non-circular ten-row residual blocks, recursively update GJR/GARCH variance, and prohibit square-root-of-time scaling | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) and [accepted ADR-0007](../adr/0007-deterministic-fhs-and-ten-session-backtesting.md) |
| D097 | Preserve the one-session risk grid and add ten-session 99% VaR plus matching 97.5% VaR/ES for deterministic FHS and a direct-HS control; make all other unsupported horizon/model pairs explicit `NOT_APPLICABLE` | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) and [accepted ADR-0007](../adr/0007-deterministic-fhs-and-ten-session-backtesting.md) |
| D098 | Version FHS as semantic major 2, make its scenario precision exact-enumeration evidence, and reserve Monte Carlo replication/precision for Student-t and normal-MC | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) and [accepted ADR-0007](../adr/0007-deterministic-fhs-and-ten-session-backtesting.md) |
| D099 | Label dashboard history `STATIC_TARGET_WEIGHT_RESEARCH`: reset current amount/weights at each origin; use exact-rational raw-close/action `STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D` for the accepted primary one-session D025 target; use separate provider-reinvested `STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION` for ten-session diagnostics; never reconcile, pool, or relabel the two wealth processes or claim actual holdings/performance or promotion evidence | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) and [accepted ADR-0007](../adr/0007-deterministic-fhs-and-ten-session-backtesting.md) |
| D100 | Preserve the accepted immutable one-session walk-forward tests, proper scores, regimes, holdout, and owner-only promotion framework | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) and [accepted ADR-0007](../adr/0007-deterministic-fhs-and-ten-session-backtesting.md) |
| D101 | Evaluate deterministic-FHS and direct-HS ten-session outcomes in a separate overlap-aware ledger with segmented dependence-aware bootstrap, ten staggered cohorts keyed by immutable uncompressed `expected_schedule_index`, separately reported complete/inferential origin counts, predeclared evidence tiers keyed only to `inferential_origin_count` after short-segment exclusion, no pooled iid tests, no ES pass/fail, and no automated promotion | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) and [accepted ADR-0007](../adr/0007-deterministic-fhs-and-ten-session-backtesting.md) |
| D102 | Use the six-section retail information architecture and include volatility, drawdown, fixed-benchmark beta/correlation, concentration/effective holdings, diversification, supported contributions, tails, model dispersion, data quality, and backtests; sector concentration is unavailable under Tiingo EOD V1 until a governed taxonomy source is accepted | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) and [accepted ADR-0005](../adr/0005-local-retail-dashboard-and-api-boundary.md) |
| D103 | Require progressive disclosure, accessible charts/tables, sealed-cell reconciliation, plain-language limitations, evidence/status labels, and no safe/pass/proven or recommendation language | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) and [accepted ADR-0005](../adr/0005-local-retail-dashboard-and-api-boundary.md) |
| D104 | Add `acquisition`, `application`, `api`, `presentation`, and `web` boundaries while preserving valuation/model/risk separation and immutable artifact publication | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md), [accepted ADR-0005](../adr/0005-local-retail-dashboard-and-api-boundary.md), and [accepted ADR-0006](../adr/0006-governed-online-eod-market-data.md) |
| D105 | Adopt the versioned connection/credential, intent validation/resolution, workflow event/stale-consent/cancel, exact-attempt dashboard, report-render, state, and typed-error API contract in this review; serve financial results only from compatible sealed artifacts and never mutate sealed children on cancellation/retry | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) and [accepted ADR-0005](../adr/0005-local-retail-dashboard-and-api-boundary.md) |
| D106 | If DR-09 is accepted, withdraw proposed D076 and D080–D083 as superseded, and retain only D077–D079/D084–D086 as a narrowed, separate post-Release-1 Canadian regulatory research proposal with no retail implementation effect | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) |
| D107 | Reopen Phase 0, replace the prior candidate-baseline sequence with DR-09 synchronization/audit/approval, and resequence the roadmap and Milestone 1 around the new contract spine before market-model implementation | [Accepted DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) |
| D108 | Fix the project-owned `US_EQUITIES`/`XNYS` calendar construction domain at `1970-01-01` through `2100-12-31`, include both bounds and exact provider version in `calendar_version`, return stable project `ValueError` failures outside that domain or beyond first/last-session navigation, and never imply that calendar support proves price-history availability | Owner accepted 2026-08-09; [M1-001 plan and evidence](../planning/m1-001-domain-primitives.md) |
| D109 | Prospectively close each remaining milestone as one delivery unit: implement its accepted items one at a time with focused tests per item; after all items are complete, run one full project suite, obtain one independent audit of the entire milestone, address ordinary findings with affected focused tests and no routine re-audit/full-suite loop, then create one milestone checkpoint. Routine progress does not synchronize documentation. If final code intentionally differs from accepted design, update only the directly affected authoritative source to match the code; change-controlled differences require owner disposition first. This supersedes D073's broad synchronization requirement for implementation progress. | Owner accepted 2026-08-09; [development workflow](../engineering/development-workflow.md) |
| D110 | Grant the Main Agent standing owner authorization to choose and accept implementation plans, architecture/design-conflict resolutions, ADRs and decision entries, audit-finding remedies, permitted limitations, and milestone outcomes needed to complete the accepted roadmap without conversational approval. Every audit problem receives the smallest compliant proposed solution, which is deemed accepted, recorded when change-controlled, implemented, and verified; any higher-level required focused re-audit runs automatically. After each milestone checkpoint, begin the next accepted milestone immediately. This supersedes D109 and other guidance only where they require owner interaction. It does not waive evidence/release blockers or scope limits, automate product-runtime model promotion, authorize credentials/destructive actions/external publication, or override system-level approvals. D112 later narrows this authority: genuine conflicts or missing decisions in its change-controlled areas require owner disposition. | Owner accepted 2026-08-09; [development workflow](../engineering/development-workflow.md) |
| D112 | Establish a permanent Milestone Foundation Entry Gate, applied prospectively after the milestone already in progress: before the first item of every later milestone, verify the predecessor full suite, independent audit, and checkpoint; synthesize all relevant accepted governance, roadmap, backlog, definition, architecture, ADR/decision, workflow, testing, quality, predecessor-interface, code, and test sources; create `docs/planning/milestone-NN-<descriptive-slug>.md` with the required objective, mapping, scope, entry evidence, ordered items, ownership/interfaces, conventions, verification, close criteria, and classified risks/assumptions/uncertainties/limitations; and update the backlog as the compact authoritative milestone index. A faithful conflict-free foundation is the active execution baseline and needs no separate approval. Non-material details use the safest established industry practice with recorded rationale. A genuine conflict or missing decision affecting a financial convention, public interface/schema, architecture boundary, security/privacy control, supported instrument/currency, provider policy, backtesting target, model promotion or fallback policy, material dependencies, data source or corporate-action treatment, storage contract, or release threshold requires owner disposition and may not be auto-accepted under D110. Continue D109's focused-tests-per-item, one-full-suite, one-audit, one-checkpoint cadence. | Owner accepted 2026-08-09; [development workflow](../engineering/development-workflow.md) and [backlog](../planning/backlog.md) |

## Evidence-deferred outcome

| ID | Outcome | Accepted decision boundary | Latest decision point |
|---|---|---|---|
| D022 | Select the Release 1 primary model | No automated promotion. The owner decides only after D065's locked and spent holdout, complete eligible evidence, and independent audit. If no model is eligible, no primary model is selected. | Milestone 6 / release-candidate gate |

## Decision process

1. State the user outcome.
2. List realistic alternatives.
3. Compare statistical, engineering, operational, and reversal trade-offs.
4. Record the decision, status, and consequences in the directly authoritative source.
5. Add an ADR when the decision affects architecture or a public contract.
6. During a Milestone Foundation Entry Gate, record non-material implementation choices
   and rationale in the foundation. Escalate a genuine conflict or missing decision in
   a D112 change-controlled area for owner disposition before implementation.
7. During an open milestone, use the foundation and its mapped sources instead of
   repeating repository-wide source discovery unless code, tests, or audit evidence
   reveals a genuine inconsistency. Use existing accepted plans/source maps for the
   milestone prospectively exempted from D112.
8. Do not propagate routine implementation status. Align only a directly affected
   authoritative source when final code intentionally differs from accepted design.
