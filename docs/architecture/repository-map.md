# Repository Map

> **Accepted baseline:** The first tree preserves the D001–D075 target where DR-09 does
> not replace it. The later DR-09 delta is owner-approved as of 2026-08-08.
> **Design-finalization gate: CLOSED** on 2026-08-08 against the owner-confirmed exact
> baseline `b4aed678ebe3ca518fb6676eb991702894fe9047`. The bounded pre-M1 dependency
> package contains exact Python/Node manifests, locks, runtime selectors, and CI.
> Formal state is **PASS**: technical checks and the mandatory independent read-only
> audit pass, and qualification commit
> `15c96cc4388564868fe15abee900616dc870b490` records the package. Milestone 1 is
> checkpointed. All eight M2 items implement the provider, credential,
> freshness, canonical-data, adjusted-return, retail-valuation, D115 strict loopback
> workflow/API, and D116 accessible bundled-browser boundaries. Models, risk results,
> and backtesting remain uncreated; the one M2 suite and independent audit pass, and
> checkpoint `744a07da5a9cd517a829c8a125eaf734d70e842d` records the package. The M3
> D112 foundation is READY under owner-accepted D118/ADR-0010; no M3 source starts
> before the dedicated gate-closure checkpoint.
> Owner-accepted D111/ADR-0008 subsequently governs M2 resolution: OpenFIGI v3 is
> mandatory identity/taxonomy evidence, Tiingo remains the sole price/action provider,
> ordinary holdings are common stocks only, and SPY is a system-only pinned benchmark.
> Owner-accepted D117/ADR-0009 subsequently replaces the planned Student-t Monte Carlo
> capability with semantic-major-2 analytical delta-t; model implementation remains
> deferred.

The tree below combines the accepted Release 1 target with the formally qualified
dependency/toolchain infrastructure. Entries marked
**planned** are design commitments, not implemented behavior. Detailed evidence and
formal controls are recorded in the
[pre-M1 dependency qualification](../engineering/pre-m1-dependency-qualification.md).

```text
equity-risk-engine/
├── AGENTS.md
├── README.md
├── CONTRIBUTING.md
├── pyproject.toml                  qualified exact Python/build/group metadata
├── uv.lock                         qualified universal Python resolution
├── .python-version                 qualified local CPython 3.13 selector
├── .python-versions                qualified 3.11-3.14 compatibility list
├── .github/workflows/quality.yml   qualified pinned matrix enforcement
├── package.json                    qualified graph plus executable web gates
├── package-lock.json               qualified frozen npm resolution
├── playwright.config.ts            three-engine browser evidence configuration
├── vite.config.ts                  bounded production dashboard build
├── vitest.config.ts                component/unit browser-state tests
├── tsconfig.json                   strict browser type boundary
├── eslint.config.js                browser/source static-analysis policy
├── web/                            M2-008 bundled accessible input workflow
│   ├── index.html                  single trusted CSRF bootstrap placeholder
│   ├── src/                        React flow, exact input conversion, safe API client
│   ├── e2e/                        Playwright/axe cross-browser flow evidence
│   └── test-server.mjs             synthetic local-only built-bundle test host
├── config/
│   └── development.example.yaml
├── schemas/                        planned versioned JSON/Parquet contracts
├── data/
│   ├── raw/
│   └── processed/
├── artifacts/                      configured local artifact-root example
├── docs/
│   ├── equity-risk-engine-design.html
│   ├── definition/
│   ├── architecture/
│   ├── engineering/
│   ├── planning/
│   └── adr/
├── release-evidence/               planned immutable accepted-release bundles
├── src/equity_risk_engine/         bounded application package
│   ├── domain/                     M1-001/M1-002 implemented internal foundations
│   │   ├── market_time.py          D108 fixed-range sessions and aware instants
│   │   ├── decimal_values.py       exact decimal boundary
│   │   ├── identifiers.py          NFC identifiers and ticker metadata
│   │   ├── canonical.py            JSON/hash/order primitives
│   │   ├── vocabulary.py           exact tokens and stable typed codes
│   │   └── status_policy.py        transition/precedence derivation
│   ├── acquisition/
│   │   ├── contracts.py            provider-neutral resolution/acquisition contracts
│   │   ├── credentials.py          M2-002 Tiingo secret custody and safe status
│   │   ├── freshness.py            M2-003 correction/cache/expiry qualification
│   │   ├── market_data.py           M2-004 canonical EOD and raw-response seal
│   │   └── providers/              M2-001 OpenFIGI/Tiingo wire adapter
│   ├── application/
│   │   ├── workflow.py              exact state, cancellation, expiring stale consent
│   │   └── vertical_slice.py         M2-007 process-local orchestration records
│   ├── api/
│   │   ├── contracts.py             M1 static resource/state inventory
│   │   ├── schemas.py               D115 strict executable JSON models
│   │   ├── runtime.py               loopback HTTP/security/workflow translation
│   │   └── dashboard.py             D116 immutable bounded asset bootstrap
│   ├── data/
│   │   ├── snapshots.py            immutable portfolio/market snapshot contracts
│   │   └── returns.py              M2-005 adjusted returns and no-fill alignment
│   ├── valuation/
│   │   └── retail.py                M2-006 exact allocation/scenario/realization rules
│   ├── models/
│   ├── simulation/
│   ├── risk/
│   ├── backtesting/
│   ├── persistence/
│   ├── reporting/
│   └── cli/
└── tests/
    ├── unit/                       domain, contracts, M2 provider/credential/cache tests
    ├── integration/                contract-spine adapter tests
    ├── statistical/
    ├── regression/
    └── fixtures/
```

### Accepted DR-09 target-tree delta

DR-09 / D087–D107 extends the accepted tree above as follows. The package metadata,
lock, runtime selector, npm policy, and pinned CI began as dependency-qualification
artifacts; M2-008 now activates their already-qualified build/test scripts without a
dependency or lock change. Entries still marked planned remain target ownership
boundaries rather than implemented behavior.

```text
equity-risk-engine/
├── .node-version                   qualified Node 24.18.1 selector
├── .npmrc                          qualified frozen-source/security policy
├── package.json                    qualified exact Node 24.18.1/npm 11.16.0 graph
├── package-lock.json               qualified frozen npm resolution
├── schemas/
│   ├── api/                        planned versioned loopback API/workflow contracts
│   ├── acquisition/                planned provider-neutral acquisition contracts
│   └── presentation/               planned sealed-result view contracts
├── web/                            implemented M2-008 React/TypeScript input client
│   ├── src/                        forms, safe API state, exact percentages, accessibility
│   ├── e2e/                        browser/accessibility/security flow checks
│   └── index.html                  local bundled bootstrap only; no CDN resources
├── src/equity_risk_engine/
│   ├── acquisition/                online adapters, resolution, freshness, lineage
│   ├── application/                workflows, child orchestration, cancellation
│   ├── api/                        versioned loopback HTTP translation and events
│   └── presentation/               sealed-result read models and explanations
└── tests/
    ├── contract/                   API/provider/schema compatibility fixtures
    ├── browser/                    end-to-end local-dashboard flows
    ├── security/                   loopback, CSRF, CSP, credential/network isolation
    └── accessibility/              keyboard, screen-reader, reflow, contrast evidence
```

`web/` contains no financial algorithm and no persistence of credentials, portfolios,
licensed provider data, or results. `api/`, `application/`, and `presentation/` contain
no model fit, scenario generation, valuation, risk, or backtesting math.
`acquisition/` is the only module allowed provider network access and hands downstream
code only completely validated sealed snapshots. The existing financial and artifact
modules remain at their accepted paths. The CLI becomes a secondary adapter to the
application workflow rather than an independent financial pipeline.

npm 11.16.0 is the selected Node package manager and `package-lock.json` is its frozen
resolution. The exact direct graph includes React/React DOM 19.2.8 and the accepted
TypeScript, Vite, Vitest, Playwright, Testing Library, axe, ESLint, jsdom, and type
tooling. The lock forces the reviewed `nanoid` 3.3.17 security override. Strict npm
policy denies unreviewed lifecycle scripts and non-registry dependency sources. There
is no chart dependency; the later dashboard implementation owns an accessible project
SVG with table/text equivalents.

Formal dependency qualification is not runtime evidence. M1 instantiated the accepted
contract spine. M2-001 through M2-006 instantiate provider-wire, credential-custody,
freshness/cache, canonical market-data, adjusted-return/no-fill alignment, and exact
retail valuation/realization code. D115/M2-007 adds the strict process-local
application and loopback HTTP boundary; D116/M2-008 adds its immutable bundled,
accessible portfolio-input client. Models, financial results, and backtests remain
later bounded work.

Under accepted DR-09, provider-acquired raw response bytes are local, licensed, private
acquisition inputs rather than repository fixtures. They may exist only in the
qualified private acquisition/sealing store, remain excluded from version control and
shareable release evidence, and are never served to the browser. `data/raw` continues
to accept explicit local inputs for secondary CLI/reviewer workflows; it does not
become a public provider-data export directory.

## Directory policy

### `config`

Contains versioned examples for the strict public configuration schema. Examples are
not hidden defaults and must distinguish deterministic calculation inputs from
operational settings.

### `data/raw`

Contains explicitly supplied local inputs only. Licensed data, private portfolios, and
provider extracts are never committed.

### `data/processed`

Contains local derivable canonical datasets and caches. Every cache must identify its
inputs, as-of policy, code, and configuration. A cache is not an immutable result or
accepted evidence.

### `schemas` — planned

Will contain versioned machine-readable JSON and Parquet schema definitions packaged
with the Python distribution. Writers emit one declared version; readers enforce
compatibility; migrations produce new sealed artifacts and never rewrite sources.
Markdown architecture describes these contracts but is not a second schema
implementation.

Creating executable schema files was prohibited in qualification and remains outside
M1-001/M1-002; none exist. They remain deferred to the applicable separately accepted
bounded milestone item.

### `artifacts`

Represents one possible configured local artifact root. It is generated, private by
default, and excluded from version control. The canonical Release 1 shape is:

```text
<artifact_root>/
├── .staging/
│   └── <attempt-id>/
└── calculations/
    └── sha256-<calculation-digest>/
        └── attempts/
            └── <uuidv4-attempt-id>/
                ├── calculation-manifest.v1.json
                ├── attempt-manifest.v1.json
                ├── tables/
                ├── models/
                ├── backtest/
                ├── report/             REPORT_RENDER attempts only
                ├── checksums.sha256
                └── seal.v1.json
```

Only same-filesystem staging is mutable. A published attempt is immutable and readable
only after seal, checksum, identity, schema, and path validation. The artifact-root path
is operational and never participates in financial identity. Portfolio IDs, tickers,
source names, and other user text never become path components.

There is no separate mutable `reports/generated` result truth. A risk report is an
artifact of its own sealed `REPORT_RENDER` calculation and references one sealed source
attempt.

### `docs`

Contains the human-readable project system of record:

- `definition/` defines what the product means and what Release 1 promises;
- `architecture/` defines module boundaries and public contracts;
- `engineering/` defines how changes are built, tested, reviewed, and released;
- `planning/` contains the roadmap, authoritative compact backlog index, detailed
  milestone foundations, and design-review record;
- `adr/` records material choices, consequences, and reversals.

The accepted ADR set includes post-gate
[ADR-0008](../adr/0008-openfigi-common-stock-resolution.md) and
[ADR-0009](../adr/0009-analytical-delta-t.md), and the bounded M2-001
implementation plan is [m2-001-openfigi-tiingo-adapter.md](../planning/m2-001-openfigi-tiingo-adapter.md).
D113 credential custody and D114 freshness/cache qualification are recorded in the
[M2-002](../planning/m2-002-credential-custody.md) and
[M2-003](../planning/m2-003-freshness-and-stale-cache.md) bounded plans.
M2-004's canonical-data boundary is recorded in the
[canonical market-data seal plan](../planning/m2-004-canonical-market-data-seal.md).
M2-005's return/alignment boundary is recorded in the
[adjusted return-history plan](../planning/m2-005-adjusted-return-history.md).
M2-006's retail valuation boundary is recorded in the
[retail valuation and realization plan](../planning/m2-006-retail-valuation-and-realizations.md).
M2-007's complete executable loopback boundary is recorded in the
[workflow and API plan](../planning/m2-007-loopback-workflow-api.md).
M2-008's complete browser/bootstrap boundary is recorded in the
[accessible dashboard input-flow plan](../planning/m2-008-accessible-dashboard-input-flow.md).

`docs/equity-risk-engine-design.html` is an intentional, self-contained, derived Design
& Engineering Reference. Markdown and ADR sources remain normative. Under D123, refresh
the HTML only at milestone completion and only when the accepted design materially
changed during that milestone. When refreshed, it must show its source baseline/status,
load no external runtime resource, and pass link, anchor, parsing, and rendered-layout
checks. Routine item or milestone status does not update it.

### `release-evidence` — planned

Contains immutable, synthetic/shareable evidence bundles for accepted release
candidates and releases. It is not an ordinary runtime output directory and contains no
licensed or private source data.

Under D154, a final bundle is assembled and validated outside the clean tagged source
checkout so its manifest can truthfully name that source commit without a self-hash
cycle. This directory accepts only a separately reviewed import of an already finalized
bundle; it is never the live output root in the checkout being attested. Import or
publication cannot alter the recorded source tag, and no bundle may be overwritten.

### `src/equity_risk_engine` — contract spine plus bounded M2 acquisition work

Follows the module boundaries in `system-architecture.md`. In particular,
model-specific code remains behind `models/`, valuation remains independent of models,
and `persistence/` owns physical publication rather than `reporting/`.

The implemented domain/contract spine includes calendar, decimal, identifier,
canonicalization, vocabulary/status, intent, quantity, acquisition, snapshot, seal,
workflow/API-manifest, presentation, and synthetic adapter contracts. M2 additionally
contains the OpenFIGI/Tiingo wire boundary, Tiingo credential custody, D114
freshness/correction/cache qualification, canonical market data, adjusted returns,
retail valuation/realizations, D115's executable strict loopback schema/application
service/HTTP handler, and D116's bounded dashboard asset bootstrap. `market_time.py`
explicitly constructs XNYS for
`1970-01-01` through `2100-12-31`, includes the bounds in calendar identity, and owns
stable outside-range and end-navigation failures. Models, risk, backtesting, and
reporting runtime remain later bounded work. The browser application is implemented
only through input, resolution review, workflow state, and explicit unavailable-result
presentation; it contains no financial calculation.

Under the accepted DR-09 delta, this package also contains `acquisition/`,
`application/`, `api/`, and `presentation/` with the ownership restrictions stated
above. Browser-only code remains in top-level `web/`; it does not duplicate Python
domain, valuation, model, risk, backtest, persistence, or reporting behavior.

### `tests/unit`

Small deterministic contract and failure-path tests. M1-001 implements the calendar,
aware-instant, decimal, identifier, canonical JSON/hash, and order cases. M1-002 adds
exhaustive exact-token, typed-code, all-state-pair transition, availability, and
terminal-status precedence cases. Later M1 tests cover the contract spine; M2 adds
synthetic provider, credential-backend, correction, cache corruption/scope/provider,
age, outage, and delayed-consent cases without live credentials or licensed data.

### `tests/integration`

M1-001 implements the qualified US-equities calendar fixture across fixed support-
domain, first/last navigation, outside-range, DST, holiday, and early-close boundaries.
Later work adds cross-module flows, atomic publication,
sealed-only reads, schema compatibility, and artifact/report reconciliation.

### `tests/statistical`

Seeded property recovery, estimator behavior, convergence, coverage, scoring, and
dependence tests with declared tolerances.

### `tests/regression`

Small inspectable golden outputs for synthetic reference portfolios and reports.

### `tests/fixtures`

Synthetic, deliberately shareable, versioned inputs and independently calculated
references. Private or licensed data are forbidden.

## Dependency and generated-file policy

- `pyproject.toml` is the qualified direct dependency/build/group metadata source and
  pins the exact accepted Python surface.
- The qualified universal `uv.lock` is the sole Python resolution; exact `uv` 0.12.1,
  CPython 3.13 locally, and the CPython 3.11–3.14 compatibility range are explicit.
- `package.json` is the qualified direct Node source; exact Node 24.18.1/npm 11.16.0
  and `package-lock.json` define its frozen resolution.
- All eight supported Python/platform cells have wheel-only coverage, native macOS
  checks pass, and pinned Linux x86_64 CI enforcement exists. The first hosted native
  Linux run remains outstanding and is mandatory before Linux behavioral,
  statistical, performance, or release claims, but it does not block formal manifest
  qualification.
- Exact Chromium 151 revision 1234, Firefox 153 revision 1538, and WebKit 26.5 revision
  2336 launch/render canaries pass locally.
- These artifacts are formally qualified by the passing mandatory independent audit
  and this dedicated qualification commit.
- Build products, local environments, raw/processed private data, staging attempts,
  calculation/report artifacts, and ordinary benchmark output stay uncommitted.
- Deliberately accepted golden fixtures, the offline design reference, and immutable
  release-evidence bundles are reviewed exceptions, never accidental generated files.
- The unrelated uncommitted `engineering-docs-site/` starter is not part of this target
  architecture. It must not be ignored, adopted, copied into the engine, or removed
  without the separate explicit cleanup authorization required by D073.
