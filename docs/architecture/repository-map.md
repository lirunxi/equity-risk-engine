# Repository Map

> **Accepted baseline:** The first tree preserves the D001–D075 target where DR-09 does
> not replace it. The later DR-09 delta is owner-approved as of 2026-08-08.
> **Design-finalization gate: CLOSED** on 2026-08-08 against the owner-confirmed exact
> baseline `b4aed678ebe3ca518fb6676eb991702894fe9047`. All marked modules, executable
> schemas, dependencies, locks, and assets remain planned and uncreated until pre-M1
> dependency qualification passes and bounded milestone work is authorized.

The tree below is the accepted Release 1 target. Entries marked **planned** are design
commitments, not evidence that executable schemas, dependencies, or application modules
already exist.

```text
equity-risk-engine/
├── AGENTS.md
├── README.md
├── CONTRIBUTING.md
├── pyproject.toml
├── uv.lock                         planned after dependency ADR
├── .python-version                 planned local CPython 3.13 selector
├── .python-versions                planned 3.11-3.14 compatibility list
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
├── src/equity_risk_engine/         planned application package
│   ├── domain/
│   ├── data/
│   ├── valuation/
│   ├── models/
│   ├── simulation/
│   ├── risk/
│   ├── backtesting/
│   ├── persistence/
│   ├── reporting/
│   └── cli/
└── tests/
    ├── unit/
    ├── integration/
    ├── statistical/
    ├── regression/
    └── fixtures/
```

### Accepted DR-09 target-tree delta

DR-09 / D087–D107 extends the accepted tree above as follows. These
are target ownership boundaries only; the directories, schemas, packages, locks, and
runtime assets must not be created during design finalization.

```text
equity-risk-engine/
├── package.json                    planned only after Node dependency qualification
├── <node-lockfile>                 planned; tool and exact versions not yet selected
├── schemas/
│   ├── api/                        planned versioned loopback API/workflow contracts
│   ├── acquisition/                planned provider-neutral acquisition contracts
│   └── presentation/               planned sealed-result view contracts
├── web/                            planned bundled React/TypeScript browser client
│   ├── src/                        forms, navigation, accessibility, charts/tables
│   ├── tests/                      browser/component/accessibility checks
│   └── public/                     local bundled assets only; no CDN resources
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

The placeholder `<node-lockfile>` is intentional: DR-09 accepts a client stack, not a
package-manager or exact-version decision. ADR-0003 qualification after explicit gate
closure must select, document, and lock the Python and Node dependency surfaces before
any target entry is instantiated.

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

Creating executable schema files remains prohibited in this gate-closure package and
until pre-M1 dependency qualification passes and bounded milestone schema work is
authorized.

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
- `planning/` contains the roadmap, backlog, milestones, and design-review record;
- `adr/` records material choices, consequences, and reversals.

`docs/equity-risk-engine-design.html` is an intentional, self-contained, derived Design
& Engineering Reference. Markdown and ADR sources remain normative. The HTML must be
synchronized in every affected accepted change, show its source baseline/status, load
no external runtime resource, and pass link, anchor, parsing, and rendered-layout
checks.

### `release-evidence` — planned

Contains immutable, synthetic/shareable evidence bundles for accepted release
candidates and releases. It is not an ordinary runtime output directory and contains no
licensed or private source data.

### `src/equity_risk_engine` — planned

Follows the module boundaries in `system-architecture.md`. In particular,
model-specific code remains behind `models/`, valuation remains independent of models,
and `persistence/` owns physical publication rather than `reporting/`.

Under the accepted DR-09 delta, this package also contains `acquisition/`,
`application/`, `api/`, and `presentation/` with the ownership restrictions stated
above. Browser-only code remains in top-level `web/`; it does not duplicate Python
domain, valuation, model, risk, backtest, persistence, or reporting behavior.

### `tests/unit`

Small deterministic contract and failure-path tests.

### `tests/integration`

Cross-module flows, atomic publication, sealed-only reads, schema compatibility, and
artifact/report reconciliation.

### `tests/statistical`

Seeded property recovery, estimator behavior, convergence, coverage, scoring, and
dependence tests with declared tolerances.

### `tests/regression`

Small inspectable golden outputs for synthetic reference portfolios and reports.

### `tests/fixtures`

Synthetic, deliberately shareable, versioned inputs and independently calculated
references. Private or licensed data are forbidden.

## Dependency and generated-file policy

- `pyproject.toml` is the future direct dependency/build metadata source.
- One universal `uv.lock` becomes authoritative only after the required material
  dependency ADR accepts exact initial versions and bounds.
- `.python-version`, `.python-versions`, and the lock are created only through the
  separate successful pre-M1 dependency-qualification package, before application
  implementation; they are not created by gate closure.
- Build products, local environments, raw/processed private data, staging attempts,
  calculation/report artifacts, and ordinary benchmark output stay uncommitted.
- Deliberately accepted golden fixtures, the offline design reference, and immutable
  release-evidence bundles are reviewed exceptions, never accidental generated files.
- The unrelated uncommitted `engineering-docs-site/` starter is not part of this target
  architecture. It must not be ignored, adopted, copied into the engine, or removed
  without the separate explicit cleanup authorization required by D073.
