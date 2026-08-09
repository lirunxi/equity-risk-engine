# Development Workflow

## Current implementation-control overlay

DR-09/D087–D107 and ADR-0005–ADR-0007 are the **accepted** Release 1 replacement as of
2026-08-08. The owner confirmed candidate design baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` on that date, and the separate closure
record closed the design-finalization gate and Phase 0. Application implementation is
still prohibited until pre-M1 dependency qualification passes. DR-01–DR-07 remain
historical accepted records; D076/D080–D083 are withdrawn/superseded, and only
D077–D079/D084–D086 remain proposed post-Release-1.

## Branch and change model

Use small, reviewable changes tied to one backlog item.

Suggested branch names:

```text
feature/M1-001-position-schema
fix/M2-014-var-quantile-sign
docs/D013-estimation-window
```

Every change should state:

- requirement or defect;
- scope and non-goals;
- affected contracts;
- verification evidence;
- residual limitations.

## Work-item lifecycle

1. **Ready** — decision-complete, accepted criteria, dependencies available.
2. **In progress** — one owner, bounded write scope.
3. **Verification** — implementation finished; tests and artifact inspection running.
4. **Review** — evidence assembled; independent review when required.
5. **Done** — criteria met, documentation current, no material open issue.

For a proposed package, `Ready` means ready for design disposition and documentation
verification, not ready for application implementation. A proposed backlog item cannot
enter implementation `In progress` merely because its interface is described.

## Implementation loop

1. Establish current behavior.
2. Make one coherent change.
3. Run the smallest discriminating test.
4. Inspect the behavior or artifact.
5. Run the relevant broader suite.
6. Record improvement or regression.
7. Preserve the verified state.

## Commit guidance

Each commit should:

- represent one coherent purpose;
- avoid unrelated formatting;
- include tests where behavior changes;
- keep generated data and reports out of source control;
- start accepted milestone, regression, benchmark, backtest, and release evidence from
  a clean commit; explicitly labeled dirty-source development evidence is never
  accepted evidence;
- use an imperative summary.

Examples:

```text
Define immutable portfolio snapshot schema
Add exact cash-equity scenario valuation
Prevent future observations in rolling return queries
```

## Review requirements

Independent audit is required for:

- public schema or interface changes;
- look-ahead protections;
- P&L, VaR, or ES calculations;
- random-number and dependence logic;
- model promotion;
- destructive migrations;
- release candidates.

Under the accepted retail package this includes provider/credential boundaries, the
loopback API and workflow state machine, public dashboard/result interfaces,
accessibility-critical behavior, deterministic FHS enumeration/recursion, and
ten-session overlap-aware backtesting.

Routine wording or isolated low-risk refactors may use main-agent self-review.

## Documentation rule

Update documentation in the same change when an owner-approved requirement, behavior,
public contract, financial convention, interface, milestone, or policy changes. Do not
maintain a separate undocumented implementation truth.

For every such change:

1. perform an impact scan across definitions, architecture, ADRs/decision log,
   planning, engineering guidance, configuration examples, acceptance criteria, risk
   register, README/index, and repository maps;
2. update every affected source document and
   `docs/equity-risk-engine-design.html` in the same bounded change;
3. preserve explicit `PROPOSED` versus `ACCEPTED` state everywhere;
4. verify terminology, decision IDs, interfaces, examples, links, anchors, diagrams,
   and rendered offline HTML before completion.

An incomplete cross-document update is unfinished work, not a documentation follow-up.

## Dependency policy

Add a dependency only when:

- the capability is not safely economical to maintain locally;
- the library is actively maintained and appropriately licensed;
- its behavior can be wrapped and tested;
- version bounds are recorded;
- an ADR is created for material statistical or storage dependencies.

Accepted Release 1 uses `uv`, one universal `uv.lock`, and the bounded responsibilities
in ADR-0003. Before any M1 application code:

1. qualify exact initial versions/bounds, licenses, maintenance, and required wheels;
2. update `pyproject.toml` under that ADR;
3. pin the accepted `uv` release and create `.python-version`, `.python-versions`, and
   `uv.lock`;
4. prove `uv lock --check` and recreate environments with `uv sync --locked`;
5. record the lock hash in code-source and numerical-execution lineage.

The design gate is closed. This bounded pre-M1 qualification is now the next authorized
project action, but it does not authorize application code, executable public schemas,
or application tests.

Under accepted DR-09, ADR-0003 qualification must also cover the Python loopback/API
stack, browser build/runtime stack, accessibility/browser-test tooling, licenses,
supported Node/browser versions, deterministic build inputs, supply-chain scanning,
and exact locks. Accepted ADR-0005 selects React/TypeScript and FastAPI/Python at the
architecture level; no exact version or dependency was activated during Phase 0, and
none is treated as qualified until the pre-M1 evidence passes.

## Security and privacy

- never commit licensed market data, credentials, or private portfolios;
- use synthetic or deliberately shareable fixtures;
- keep local data directories ignored;
- sanitize generated reports before sharing;
- calculations/reports require no network and configuration contains no credentials;
- restrict inputs/artifacts to approved roots; reject traversal, symlinks, unsafe YAML,
  duplicate keys, unbounded input, and external report resources.

Accepted DR-09 refines the network rule as follows:

- only `acquisition` may reach the allowlisted provider TLS endpoint;
- a fresh acquisition is separately identified and sealed before calculation;
- calculation, backtesting, dashboard-result reads, and report rendering consume
  compatible sealed artifacts with network access disabled;
- tokens remain in the OS credential store or narrowly named development environment
  path and never enter requests from the browser, URLs, logs, hashes, artifacts, or
  reports;
- the service binds only to loopback and enforces Host/Origin, anti-CSRF, CSP,
  response/input bounds, redirect-host rejection, and no telemetry/CDN/browser
  persistence;
- provider fixtures are synthetic or deliberately redistributable and licensing/
  attribution evidence accompanies release work.

## Accepted Release 1 implementation order

After pre-M1 dependency qualification passes for confirmed baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` and its separate gate-closure commit,
follow this accepted order, one bounded accepted item at a time:

1. contract spine with synthetic fixtures and fake adapters;
2. governed acquisition, sealed snapshots, valuation, local API, and minimal
   accessible portfolio workflow;
3. risk primitives and baseline models;
4. deterministic 1D/10D FHS and Student-t;
5. complete sealed-result retail dashboard;
6. one-session and separate overlap-aware ten-session backtesting;
7. compatibility, accessibility, security/privacy/licensing, performance, audit, and
   release hardening.

Do not start market-model code before the accepted portfolio/security/session/vintage/
horizon/sealed-interface spine and the acquisition/valuation vertical slice are
verified.
