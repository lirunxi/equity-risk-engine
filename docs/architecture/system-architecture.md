# System Architecture

> **Accepted baseline:** The main body preserves the accepted D001–D075 architecture
> where DR-09 does not replace or refine it. The final section records the
> owner-approved DR-09 / D087–D107 Release 1 design, accepted 2026-08-08.
> **Design-finalization gate: CLOSED** on 2026-08-08 against the owner-confirmed exact
> baseline `b4aed678ebe3ca518fb6676eb991702894fe9047`. Exact dependency manifests,
> locks, runtime selectors, browsers, and CI are formally qualified: technical checks
> and the mandatory independent read-only audit pass, and qualification commit
> `15c96cc4388564868fe15abee900616dc870b490` records the package. Milestone 1's
> complete contract spine is checkpointed at
> `21af7d994e0389d474bd21df0adaeb8d6b586901`. All eight M2 items are locally
> complete: provider, credential, freshness, canonical-data, return, retail-valuation,
> D115 strict loopback workflow/API, and D116 bundled accessible-browser boundaries
> now exist. The milestone-wide suite passes; audit/checkpoint and later market models
> remain pending.
>
> **D117 analytical-delta-t overlay:** The owner-approved D117 / ADR-0009 amendment
> replaces the planned Student-t Monte Carlo evaluator with deterministic analytical
> delta-t. Student-t remains an independently fitted and promoted market-model family,
> but it has no scenario, RNG, replication, or Monte Carlo precision capability.

## Architectural objective

Separate market uncertainty from deterministic valuation, keep every model behind the
common market-model contract, and make every published result independently traceable
to immutable inputs and evidence.

## Logical flow

```text
Explicit local portfolio and market files
                    |
             safe ingestion adapters
                    |
        validation, lineage, and findings
                    |
      immutable point-in-time snapshots
                    |
       as-of selection and return features
                    |
          registered market-model fits
                    |
      +-------------+-------------+-------------+
      |             |             |             |
 delta-normal       HS           FHS        Student-t
      |             |             |             |
 analytical         +----- scenario results    analytical
 risk result                       |            delta-t result
      |                 deterministic shared       |
      |                       valuation             |
      |                           |                 |
      |                signed scenario P&L          |
      |                           |                 |
      +---------- VaR, ES, contributions, tails/N-A+
                              |
       stage -> validate -> checksum -> seal -> publish
                              |
                    sealed calculation attempt
                       /                 \
          immutable backtest graph     REPORT_RENDER
                                             |
                                  self-contained reconciled HTML
```

Normal Monte Carlo is a scenario-capable validation method within the delta-normal
family, not a fifth model family. Valuation is shared by every scenario-capable method
and remains independent of scenario generation. Analytical delta-normal and analytical
delta-t instead consume the same frozen portfolio exposure vector and never manufacture
scenarios merely to re-evaluate linear cash-equity P&L.

## Identity and lineage boundaries

- A portfolio or market `snapshot_id` is a content hash of canonical validated business
  content. Source bytes and ingestion events are lineage, not snapshot identity.
- A `calculation_id` identifies one deterministic calculation envelope. It excludes
  clocks, host names, local paths, process IDs, worker count, and operational outcomes.
- An `attempt_id` is a lowercase UUIDv4 for one execution. Multiple immutable attempts
  may share one calculation ID.
- A configured `model_id` identifies the registered model definition, version,
  algorithms, code source, capabilities, and normalized model configuration. A fitted
  model additionally identifies its fit inputs and fitted state.
- Binary64-producing calculations include
  `NUMERICAL_EXECUTION_PROFILE_V1` in deterministic identity. Worker counts 1, 2, and 4
  must preserve bitwise-identical logical results within one profile.
- Public schemas use the explicit names above. The informal word “run” is not a public
  identifier or physical field.

## Modules

### `domain`

Owns immutable portfolio, position, market, scenario, calculation, attempt, model,
finding, status, and availability objects. It has no dependency on statistical-model
implementations.

M1-001 implements the first bounded subset: a project-owned, versioned
`US_EQUITIES`/`XNYS` calendar wrapper; aware-instant normalization and canonical UTC
serialization; exact source-decimal parsing and canonicalization; Unicode-NFC
business identifiers and descriptive ticker uppercasing; canonical UTF-8 JSON and
SHA-256 identity preimages; and stable unique-key collection ordering. These internal
primitives expose no package-root or executable public schema. The calendar wrapper
constructs the provider for D108's fixed `1970-01-01` through `2100-12-31` domain,
includes those bounds in its identity, owns stable range/navigation failures, and
converts third-party timestamps to standard-library UTC `datetime` values. Calendar
support does not assert price availability. Pandas remains transitive and is not a
project import.

M1-002 implements the next internal subset: exact closed status, finding, failure,
availability, mode, and failure-policy tokens; distinct stable finding/failure code
scalars; validation precedence; legal calculation-attempt transitions; model-result
availability; and terminal-attempt derivation. It does not instantiate the complete
finding/result records, executable schemas, workflow state machine, or API boundary
owned by later accepted items.

### `data`

Owns safe local-file ingestion, canonical value validation, point-in-time selection,
price and corporate-action controls, return construction, source-vintage lineage, and
snapshot identity. It never silently imputes, aggregates duplicate positions, repairs
corporate actions, or admits future-available data.

### `valuation`

Owns current cash-equity valuation, the frozen cash-equity exposure vector used by
analytical delta methods, simulated-price valuation, frozen-position hypothetical P&L,
and reconciliation. It receives market states and never generates them.

### `models`

Owns registered market-model implementations, fitting, parameter validation,
model-specific analytical/scenario evaluation, and diagnostics. Every implementation
conforms to the common typed contract and cannot own portfolio valuation.

### `simulation`

Owns the deterministic seed hierarchy, semantic random streams, scenario identifiers,
batching, common-random-number coordination, and Monte Carlo precision evidence for
methods that declare stochastic capability. In Release 1 market-model validation that
is normal Monte Carlo only; analytical delta-t cannot call this module.

### `risk`

Owns finite-sample VaR and ES, analytical delta-normal and analytical delta-t risk,
analytical Euler and scenario-tail contributions, tail selection, model dispersion,
and public/raw sign conventions. It emits explicit not-applicable availability for
scenario, empirical-tail, RNG, and Monte Carlo-precision outputs when evaluating
analytical delta-t.

### `backtesting`

Owns the immutable walk-forward protocol graph, forecast and HPL-realization
calculations, evaluation snapshots, coverage/independence tests, scores, rolling and
regime diagnostics, and promotion evidence. It never edits or appends to a sealed
forecast or realization.

### `persistence`

Owns the local content-addressed artifact store, schema registry integration, explicit
JSON/Parquet encodings, staging, validation, checksums, sealing, atomic publication,
sealed-only reads, compatibility checks, and migration into new artifacts. It does not
calculate financial values.

### `reporting`

Owns a separate `REPORT_RENDER` calculation that reads compatible sealed artifacts,
formats stored financial values, creates deterministic static SVG, emits one
self-contained auto-escaped HTML report, and reconciles every displayed financial value
to an identified source cell. It never fits, simulates, values, or recalculates risk.

### `cli`

Owns strict configuration loading and command orchestration. It contains no financial
or statistical logic and never silently selects among attempts sharing a calculation
ID.

## Dependency direction

```text
                    cli
                     |
          reporting / backtesting
              |          |
          persistence   risk
              |       /  |  \
              |  simulation models valuation
              |       \   |   /
              +------ domain/data
```

Higher layers may orchestrate lower layers; lower layers never import user interfaces,
reports, backtesting policy, or model implementations. Machine-readable schemas under
the planned `schemas/` tree define physical interchange. Markdown explains those
schemas but is not a second executable schema implementation.

## Qualified dependency architecture

The bounded pre-M1 qualified baseline uses exact `uv` 0.12.1, CPython `>=3.11,<3.15`, ordinary
development CPython 3.13, and one universal `uv.lock` covering macOS arm64 and Linux
x86_64 for all four supported Python minors. Its detailed technical evidence and
formal controls are in the
[pre-M1 dependency qualification](../engineering/pre-m1-dependency-qualification.md).
Hatchling 1.31.0 is the build backend.
The direct runtime graph is Jinja2 3.1.6, exchange-calendars 4.13.2, FastAPI 0.141.1,
keyring 25.7.0, Matplotlib 3.11.1, NumPy 2.4.6, PyArrow 25.0.0, Pydantic 2.13.4,
Requests 2.34.2, ruamel.yaml 0.19.1, SciPy 1.17.1, Starlette 1.3.1, and Uvicorn
0.52.1. Exact test, quality, audit, and benchmark groups remain non-runtime surfaces;
psutil is benchmark-only and HTTPX is test-only.

The browser build uses exact Node 24.18.1, npm 11.16.0, and one frozen
`package-lock.json`. React/React DOM 19.2.8 are the only direct browser runtime
libraries. Exact TypeScript 6.0.3, Vite 8.2.0, Vitest 4.1.10, Playwright 1.62.1,
ESLint 10.8.0, Testing Library, axe, jsdom, and type/lint plugins are build/test
surfaces. There is no chart library; a later bounded implementation will own an
accessible SVG plus table/text equivalents. The lock forces `nanoid` 3.3.17 as the
reviewed security override, and npm policy denies unreviewed lifecycle scripts and
non-registry dependency sources.

All eight Python/platform cells have wheel-only coverage, native macOS checks pass,
and pinned Linux x86_64 CI enforcement exists. The first hosted native Linux run is
still outstanding and is mandatory before Linux behavioral, statistical, performance,
or release claims, but it does not block formal manifest qualification.
Exact Chromium 151 revision 1234, Firefox 153 revision 1538, and WebKit 26.5 revision
2336 launch/render canaries pass locally. Formal qualification is **PASS**. That record
is dependency evidence rather than application behavior. M1-001 uses only the
qualified `exchange-calendars` responsibility and standard-library domain utilities.
M1-002 uses only standard-library enum/dataclass/policy utilities. Neither activates
an executable public schema or later runtime surface.

## Artifact publication boundary

Release 1 publishes each attempt as one immutable transaction:

1. create a private, same-filesystem staging directory for a new `attempt_id`;
2. construct and hash the canonical calculation identity payload;
3. write calculation/attempt manifests and applicable outputs with create-new
   semantics;
4. close and flush every file;
5. validate schemas, primary keys, row order, row counts, statuses, and reconciliations;
6. hash every artifact except the checksum manifest and seal;
7. write the lexicographically ordered checksum manifest;
8. write the seal containing manifest/checksum hashes, status, schema catalog, and seal
   version;
9. atomically rename staging to the final content-addressed attempt path;
10. fail if the final attempt path already exists.

Readers accept only sealed attempts after validating the seal, every checksum, schema
compatibility, calculation-directory hash, nested calculation identity, and sibling
calculation-manifest agreement. Interrupted staging, symlinks, traversal, unknown schema
majors, and mutated bytes fail closed.

`COMPLETED` and `COMPLETED_WITH_WARNINGS` expose successful financial results.
`PARTIAL` may expose individually successful model results only under
`ALLOW_PARTIAL_MODELS`, with comparison outputs unavailable and a mandatory partial
banner. `FAILED` and `CANCELLED` preserve diagnostics but expose no public financial
result.

## Runtime boundaries

### Daily-risk calculation

1. load strict configuration and resolve immutable portfolio/market snapshots;
2. enforce the trading calendar, as-of availability, current-mark, data-quality, and
   reconciliation contracts;
3. construct eligible returns and fit requested registered models;
4. generate typed analytical or deterministic batched scenario results;
5. value scenario-capable results through the shared valuation engine;
6. calculate risk, contributions, diagnostics, and uncertainty;
7. publish one sealed `DAILY_RISK` attempt through the artifact transaction.

Report rendering is not step eight of this calculation. A later `REPORT_RENDER`
calculation identifies and validates one sealed source attempt and publishes a separate
sealed report attempt. A failed render leaves the source unchanged.

### Walk-forward backtest

The backtest is an immutable directed graph rather than one open job:

1. a sealed `BACKTEST_PROTOCOL` fixes schedule, candidates, portfolio policy, and
   holdout rules;
2. each `BACKTEST_FORECAST` is a separately sealed as-of calculation;
3. each `HPL_REALIZATION` separately seals raw-close frozen-position HPL and
   corporate-action lineage;
4. each `BACKTEST_EVALUATION_SNAPSHOT` references an ordered set of sealed forecasts,
   realizations, and terminal dispositions at one cutoff;
5. `BACKTEST_EVIDENCE` becomes final only when every scheduled target has a terminal
   disposition and no pending row remains.

New realizations create new derived evaluation calculations. No sealed table is
appended, replaced, or relabeled.

## Failure strategy

- A core data, domain, valuation, reconciliation, or lineage error fails the attempt.
- Unsupported instruments/currencies and future-data leakage fail closed.
- Under `REQUIRE_ALL_MODELS`, any requested model failure fails the attempt; successful
  model files remain diagnostic only.
- Under explicitly selected `ALLOW_PARTIAL_MODELS`, a model failure produces
  `PARTIAL`; successful results remain visible but complete comparison, promotion,
  release, regression, production-validation, and benchmark evidence are ineligible.
- Release, promotion, regression, benchmark, and production-validation calculations
  always require `REQUIRE_ALL_MODELS`.
- A fallback is allowed only when its versioned policy and approval decision are
  present; stale fitted parameters are never silently reused.
- Invalid dependence or covariance input follows only its accepted repair/failure
  policy.
- Warnings continue only when the result remains interpretable and stay visible in
  every consuming artifact and report.
- A report failure fails only the report attempt and never modifies or downgrades its
  sealed source.

## Local security and privacy boundary

Release 1 is a single-user local application over explicitly supplied local files.
Calculation and report execution require no network access. Inputs and artifacts remain
beneath user-approved roots; identifiers never become arbitrary paths; sealed packages
reject symlinks and traversal; safe YAML/CSV/Parquet limits prevent unsafe parsing or
unbounded allocation; and artifact directories are private by default where supported.

No credential, secret, environment dump, absolute home path, raw source record,
telemetry, external report resource, or data-provider request belongs in calculation
output. Filesystem access control, disk encryption, and backups remain owner operating
system responsibilities. Any hosted, cloud, authenticated, telemetric, or multi-user
use requires a new scope, threat model, and independent audit.

## Performance boundary

The Release 1 reference calculation is an end-to-end cold-content-cache `DAILY_RISK`
calculation for 100 positions, 1,250 aligned returns, and all enabled Release 1 models.
Normal-MC validation uses its accepted 100,000-scenario profile; deterministic HS/FHS
use their exact eligible observations or blocks; analytical delta-normal and delta-t
have no scenario budget. Each of three measured
calculation repetitions must complete within 300 seconds and 4 GiB sampled aggregate
RSS. Each of three separate report repetitions must complete within 60 seconds and
1 GiB. Swap growth, critical memory pressure, untracked workers, out-of-memory
termination, non-determinism, or a failed precision gate invalidates a repetition.

Scenario processing is batched and never materializes an unnecessary full scenario
price cube. The exact fixture, lock, execution profile, harness, 25-millisecond
process-tree samples, commands, artifacts, and validation evidence are retained.

## Accepted DR-09 retail architecture

The owner approved DR-09 / D087–D107 on 2026-08-08. This section replaces or refines only the
conflicting Release 1 surface, input, acquisition, FHS, horizon, and backtest portions
above. The unaffected D001–D075 identity, valuation, sign, artifact, failure, and
verification controls remain in force. Under accepted D106, DR-08 D076 and D080–D083
are withdrawn as superseded; only D077–D079/D084–D086 remain proposed as a
narrowed post-Release-1 Canadian regulatory research track. Neither accepted retail
ten-session method is a regulatory-capital measure.

### Accepted-decision disposition

| Pre-DR-09 accepted boundary | Owner-approved disposition |
|---|---|
| D002/D028 | Retain core and secondary-CLI long/short equity/ETF plus settled-cash support; constrain only `RETAIL_WEIGHT_PORTFOLIO_V1` to long-only equity/ETF allocation without implicit cash |
| D003, D005–D007, D009, D012–D020, D023–D027, D029, D032–D034, D036–D038, D041–D043, D045–D049, D051–D055, D057, D059–D060, D065, D072–D073 | Retain and apply the same conventions/controls to the new surfaces and horizon where applicable |
| D001 | Replace the internal-platform primary product with local retail educational decision support; retain research-grade and non-regulatory limits |
| D004/D006 | Expand one-session-only scope; retain the complete 1D grid and add only the exact 10D grid below |
| D008 | Retain validated local input for secondary workflows; use governed online acquisition for the ordinary dashboard |
| D010/D011/D021/D068 | Make dashboard primary and CLI secondary; retain the separate self-contained report and supersede only dashboard deferral |
| D030 | Add horizon/method capability discrimination; retain accepted availability states |
| D031/D035 | Separate market-data cutoff from forecast issue time and refine provenance without weakening future-data exclusion |
| D039/D040/D066/D067 | Add portfolio intent, acquisition request/attempt, provider resolution, snapshot, workflow, API, and horizon discriminators; retain content-addressed snapshots and immutable financial attempts |
| D044 | Extend strict CLI/configuration principles to versioned local HTTP requests/responses, workflow states, and typed errors |
| D050/D075 | Remove FHS from stochastic streams/replications; retain accepted RNG and 20-replication evidence for normal-MC validation only under D117 |
| D056/D074 | Replace FHS sampling/evaluation with semantic-major-v2 deterministic methods and extend the closed typed model contract; D117 separately replaces Student-t Monte Carlo with analytical delta-t semantic major 2 |
| D058/D061–D064 | Add static-target-weight research and overlap-aware horizon evidence; retain immutable ledgers, proper scores, holdout, and human-governed non-automated promotion recorded by the Main Agent under D123 delegated owner authority |
| D069–D071 | Add online-acquisition and browser/API budgets/threat controls; retain local privacy and network-disabled calculations/reports |

D111/[ADR-0008](../adr/0008-openfigi-common-stock-resolution.md) subsequently amends
the D002/D028/D090 retail portion: ordinary user holdings are exact common stocks only,
anonymous OpenFIGI v3 is mandatory identity/taxonomy evidence, Tiingo remains the sole
price/action provider, and SPY is a system-only pinned exception.

### Acquisition, sealing, and calculation boundary

```text
Browser on 127.0.0.1
  RETAIL_WEIGHT_PORTFOLIO_V1 intent + navigation
                     |
             same-origin /api/v1
                     |
          application workflow orchestrator -------- progress events
             /                         \
  online acquisition             sealed-result readers
       /             \                  |
OpenFIGI identity   Tiingo prices   presentation view models
   + taxonomy       + actions
       \             /
 raw response -> validate -> canonicalize -> seal MarketSnapshot
                                             |
                           network-disabled calculation boundary
                                             |
 domain/data -> models/simulation -> valuation -> risk -> backtesting
                                             |
                         validate -> checksum -> seal artifacts
                                             |
                         dashboard/report sealed reads only
```

Only `acquisition` may make an outbound provider request. D111 declares anonymous
OpenFIGI v3 plus Tiingo catalog/metadata as mandatory resolution evidence while Tiingo
alone supplies price/action data; this is not price-provider mixing or fallback. A
`MARKET_DATA_ACQUISITION` is a nondeterministic workflow boundary, not a financial
calculation: its canonical request has an `acquisition_request_id`, and each network
effort has a unique `acquisition_attempt_id`. It records source/provider/policy/schema
versions, bounded OpenFIGI mapping intent and requested Tiingo symbols/date range,
safe retrieval metadata, dual-source resolution records,
raw-response and canonical-table digests, freshness/correction lineage, findings, and
resulting content-addressed snapshot IDs. The canonical provider-work payload never
contains portfolio amount, weights, analytics, or results. Provider tokens are used
only as in-memory outbound transport authentication; they and other authorization material,
secret-bearing URLs, environment values, absolute home paths, and raw licensed
payloads are excluded from public artifacts, hashes, logs, errors, and browser storage.

`TIINGO_CREDENTIAL_CUSTODY_V1` is the only Tiingo token supplier. It uses keyring
service `equity-risk-engine.tiingo` and account `local-user`, accepts only the qualified
native macOS/Windows/Linux secret-store backends, and falls back visibly to process
memory when consent is absent or secure persistence is unavailable. The only
environment source is `EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN`, and the constructor must
explicitly enable it; it is lower precedence than session or OS custody. Its immutable
status contains only source/persistence/store-availability flags, always starts
`provider_verified = false`, and contains no token or derivative. D115/M2-007 provides
the strict same-origin HTTP translation; D116/M2-008 implements immediate
browser-input clearing and proves browser-storage isolation.

The acquisition must completely validate and seal content-addressed
`MarketSnapshot`/`PortfolioSnapshot` inputs before a `DAILY_RISK`, backtest, or
`REPORT_RENDER` calculation may start. The browser `workflow_id`,
`acquisition_request_id`, `acquisition_attempt_id`, snapshot IDs, downstream
`calculation_id`, and financial `attempt_id` are distinct. Downstream calculations
identify exact sealed snapshots and run with network access disabled. They never
refresh data, mix providers, choose a newer vintage, or call an adapter. A later
provider correction creates new acquisition-attempt and snapshot identities; it never
changes a sealed result. Explicit use of a complete sealed stale cache after fresh
acquisition fails gives the downstream calculation a distinct identity and a
`STALE_CACHED_DATA` warning. Consent is permitted only under
`STALE_CACHE_MAX_AGE_V1`: until the earlier of three completed sessions or seven
calendar days; older cache entries fail. D114 measures those bounds at exact Eastern
instants: session age counts sessions after the cached session through the latest
provider-finalized session, day age uses the Eastern evaluation date, and exclusive
expiry is the earlier fourth-session 20:15 cutoff or eighth-day midnight. The
acquisition layer validates digest, seal, completeness, provider/policy/security scope,
and the exact failed fresh attempt; the application layer preserves that exact pending
candidate and rechecks expiry at consent.

### Accepted ownership and dependency direction

- `acquisition` owns provider-neutral adapters, ticker resolution, bounded
  retries/throttling, credential use, provider failure mapping, raw-response lineage,
  attribution, and freshness/correction metadata. It owns no financial calculation.
- `application` owns workflows, child-calculation orchestration, cancellation, and
  progress. It never computes or transforms a financial value.
- `api` owns the versioned loopback HTTP translation, request validation, typed errors,
  and same-origin event transport. It never selects a model or financial convention.
- `presentation` owns sealed-result read models, formatting inputs, progressive retail
  explanations, capability disclosure, and reconciliation references, including stored
  `RETAIL_ANALYTICS_V1` cells. It cannot calculate or alter a stored value.
- `web` owns browser state, accessible forms, navigation, charts, and table/text
  equivalents. It persists no credential, portfolio, licensed data, or result in
  browser storage and performs no financial math.
- `cli` becomes a secondary adapter to `application` for diagnostics, automation, and
  release evidence.

The accepted `domain`, `data`, `valuation`, `models`, `simulation`, `risk`,
`backtesting`, `persistence`, and `reporting` ownership remains. Dependency flow is
inward from `web`/`cli` through `api` and `application`; acquisition hands off only
validated sealed inputs, and presentation reads only compatible sealed results.
Neither the provider nor any outward-facing layer is reachable from calculation math.

The accepted primary surface is a bundled React/TypeScript client and a FastAPI/Python
service bound only to `127.0.0.1`. D115 implements `LOCAL_LOOPBACK_API_V1` with one
exact Host, same-host Origin on unsafe requests, a random per-launch anti-CSRF token,
no CORS/query/API-doc/access-log/proxy-trust surface, a 64-KiB JSON limit, restrictive
security headers/CSP, bounded resumable SSE state snapshots, strict top-level versioned
schemas with closed parent-versioned components, 100-entry public collection bounds,
and a signed-64 resume-cursor cap. It contains no financial calculation. D116/M2-008 now supplies
the bounded immutable Vite bundle and accessible three-stage input workflow, without a
CDN, telemetry, remote error collection, browser persistence, LAN exposure, accounts,
or hosted service. ADR-0003 records the exact qualified Python, Node, and browser
baseline.

### Accepted portfolio and workflow boundary

`RETAIL_WEIGHT_PORTFOLIO_V1` contains one positive finite USD `portfolio_amount` with
at most 18 significant decimal digits and two fractional digits plus 1–100 distinct
resolved holdings. Canonical weights are positive finite decimal fractions in `(0,1]`
with at most 12 fractional and 18 significant digits and must sum exactly to `1` after
decimal normalization. Ticker input is 1–20 ASCII letters/digits plus dot or hyphen and
is case-normalized only for lookup. The exact business allocation is
`allocation_amount[i] = portfolio_amount * weight[i]`. No layer may normalize weights,
infer cash, aggregate duplicates, guess a listing, or reinterpret the input as tax
lots, historical trades, cost basis, share quantities, or realized performance.

With exact starting allocations `x[i]`, scenario valuation uses
`V0 = portfolio_amount = sum(x[i])` and terminal
`V_star = sum(x[i] * exp(R[i]))`. For the accepted primary one-session realization,
`STATIC_TARGET_WEIGHT_RESEARCH_HPL_1D` retains each exact decimal ratio
`x[i] / raw_close[t,i]` as a rational synthetic unit, freezes it for one session, and
revalues through eligible splits/dividends and the next raw close under D025. Missing
or ambiguous actions fail. The separate diagnostic ten-session
`STATIC_TARGET_WEIGHT_TOTAL_RETURN_RESEARCH_10D_REALIZATION` applies each sealed
`terminal_adjusted_close / origin_adjusted_close` gross relative to `x[i]`, including
the provider's within-security distribution-reinvestment convention. It is never
reconciled to or relabeled as cash-accumulating D025 HPL. Neither path invents brokerage
share rounding, user trades, residual cash, or cross-holding rebalancing. The eligible
sealed provider raw close is the sole retail `approved_current_mark`. Positive-price
long-only scenario loss cannot exceed `V0`; D034 price reconciliation remains unchanged
for quantity workflows.

Ticker text is intent, not identity. `acquisition` must seal an unambiguous supported
provider-resolution record and derived stable `security_id` before calculation. Two
aliases resolving to one `security_id` fail as a duplicate rather than aggregating. At
each dashboard backtest origin, `STATIC_TARGET_WEIGHT_RESEARCH` resets the same input
amount and weights as a hypothetical starting allocation, freezes that allocation
inside the one- or ten-session horizon, and labels the output as today's-mix research
rather than the investor's actual history. Horizon-specific realization identities and
ledgers remain separate.

The accepted `historical_mode` remains closed to `RECONSTRUCTED_RESEARCH` or
`STRICT_POINT_IN_TIME`; required `history_origin` distinguishes provider-current,
engine-archived, and external-archived vintages. `market_data_cutoff` is the selected
session's official close, while later `forecast_issued_at` is when the validated
forecast seals. They remain separate result/identity fields, and strict forward
evidence additionally requires sealing before the next target session opens.

The accepted versioned resources are:

| Resource | Boundary |
|---|---|
| `POST /api/v1/portfolio-intents:validate` | syntax/canonical display validation only |
| `GET /api/v1/provider-connections/tiingo` | credential connection status without secret material |
| `PUT/DELETE /api/v1/provider-connections/tiingo/credential` | explicit loopback-only credential setup/removal; no echo/log/browser persistence |
| `POST /api/v1/portfolio-intents:resolve` | acquire visible security resolution/history before analysis is enabled |
| `POST /api/v1/analysis-workflows` | reference a resolved intent and orchestrate acquisition, calculations, backtests, and render work |
| `GET /api/v1/analysis-workflows/{workflow_id}` | typed workflow state/progress plus nullable redacted terminal failure |
| `GET /api/v1/analysis-workflows/{workflow_id}/events` | same-origin progress events only |
| `POST /api/v1/analysis-workflows/{workflow_id}:use-stale-cache` | consent to one named eligible stale snapshot |
| `POST /api/v1/analysis-workflows/{workflow_id}:cancel` | cancel unstarted work without mutating sealed children |
| `GET /api/v1/attempts/{attempt_id}/dashboard` | read one explicitly selected compatible sealed attempt; no recalculation |
| `POST /api/v1/report-renders` | render one explicitly selected sealed source |
| `GET /api/v1/attempts/{attempt_id}` | immutable attempt status and findings |

Nonterminal workflow states are `VALIDATING`, `RESOLVING`, `ACQUIRING`,
`AWAITING_STALE_CACHE_CONSENT`,
`SEALING_INPUTS`, `CALCULATING_1D`, `CALCULATING_10D`, `BACKTESTING`,
`SEALING_RESULTS`, and `RENDERING`. Terminal outcomes are `COMPLETED`,
`COMPLETED_WITH_WARNINGS`, `PARTIAL`, `FAILED`, or `CANCELLED`. The workflow returns
the exact sealed result `attempt_id`; neither the API nor presentation may silently
choose among attempts that
share a `calculation_id`. Cancellation stops unstarted work and never deletes or
mutates a sealed child.

Under D163, successful terminal workflow publication and registration of its complete
sealed-package set form one application commit serialized against cancellation and
attempt reads. A cancelled workflow cannot expose an abandoned package or child
reference. The browser retains only `#workflow=<workflow_id>` for exact process-local
reload/polling/stale-consent recovery, then replaces it with the existing exact-attempt
fragment on success. Failed asynchronous workflows may carry nullable
`terminal_failure` in the unchanged nested `LOCAL_API_ERROR_V1` shape; no raw provider
or credential material is retained.

Under DR-09 and D117, the pre-DR-09 100,000-scenario reference assumption no longer
applies to FHS, the direct-HS ten-session control, or Student-t. FHS v2 evaluates every
eligible one-session row and ten-session residual block exactly once; the direct-HS control
evaluates the exact 1,241 observed-return blocks from the required latest 1,250
consecutive sessions exactly once. Their workloads record actual deterministic counts
and have no scenario-budget input. The Student-t stochastic evaluator is removed:
analytical delta-t records no scenario count, random stream, replication,
or Monte Carlo precision artifact. Normal-MC validation alone retains its accepted
scenario/precision profile. The 100-position benchmark measures acquisition separately
from the network-disabled calculation.

The accepted deterministic FHS horizon/capability contract and result,
lineage, status, and overlap-aware backtest records are defined in
[`model-contract.md`](model-contract.md) and [`result-contract.md`](result-contract.md).

`RETAIL_PERFORMANCE_BUDGET_V1` separately gates replayed 100-position acquisition
canonicalization/sealing (30 seconds, 2 GiB), the accepted network-disabled all-model
calculation (300 seconds, 4 GiB), sealed dashboard projection/read and initial render
(2 seconds each; 512 MiB projection budget), ordinary local interactions (100 ms), and
the accepted report render (60 seconds, 1 GiB). Live provider timing is observed rather
than used as deterministic release evidence; quota preflight fails before partial
acquisition when completion would exceed the 15-minute workflow ceiling.
