# ADR-0005: Local Retail Dashboard and API Boundary

- Status: Accepted
- Date: 2026-08-03
- Accepted: 2026-08-08
- Design gate: Closed 2026-08-08 against confirmed baseline `b4aed678ebe3ca518fb6676eb991702894fe9047`
- Activation: Dependency prerequisites qualified; dashboard/API behavior awaits its bounded items; M1-001 does not activate this ADR
- Deciders: Project owner, Codex
- Related decisions: D087, D088, D089, D094, D102–D105

## Context

The pre-DR-09 Release 1 design was CLI-primary and assumed explicit quantity and local
file inputs. The owner-approved DR-09 design redirects the product toward a
self-directed retail investor who enters only USD amount, tickers, and weights and
expects a polished, interactive risk dashboard. This changes the primary public
interface, portfolio semantics, runtime threat surface, module graph, and presentation
contract.

The financial engine must remain independent of both the browser and online provider.
Otherwise front-end rounding, mutable UI state, provider responses, or display logic
could silently alter risk results.

## Decision

The owner accepts the following DR-09 boundary:

- the primary surface is a bundled local browser dashboard served only on
  `127.0.0.1` by a FastAPI/Python application service;
- the client is React/TypeScript and communicates through a versioned same-origin
  `/api/v1` boundary;
- `RETAIL_WEIGHT_PORTFOLIO_V1` accepts one positive USD amount and 1–100 distinct
  positive long-only supported ticker weights summing exactly to 100%; these are the
  only ordinary analysis inputs, with no market-data upload or manual-price field;
- the workflow API, resource paths, state model, typed errors, cancellation behavior,
  and sealed-only reads are those specified in DR-09;
- every result read identifies one exact sealed `attempt_id`; the service never
  silently chooses among attempts that share a deterministic `calculation_id`;
- `web`, `api`, `presentation`, and `application` contain no valuation, model,
  scenario, risk, or backtesting math;
- every displayed financial value identifies and reconciles to a compatible sealed
  result cell;
- sector concentration is explicitly unavailable under Tiingo EOD V1 until a governed
  taxonomy source is accepted, and ticker text is never used to invent it;
- CLI remains a secondary application adapter for diagnostics, automation, and release
  evidence; and
- the offline Design & Engineering Reference remains documentation, not the runtime
  dashboard.

The loopback service uses strict Host/Origin checks, a random per-launch anti-CSRF
token, restrictive CSP, bundled assets, no CDN, no telemetry, and no browser-side
persistence of credentials, portfolios, results, or licensed data. Hosted, LAN,
multi-user, and authenticated-service operation are excluded.

The versioned API includes explicit credential status/setup/removal, pre-analysis
portfolio resolution, workflow progress/events, exact stale-cache consent, cancellation,
sealed-attempt dashboard reads, and report rendering. A credential is accepted only by
its dedicated same-origin loopback request, is never echoed/logged/stored by the
browser, and persists only with explicit OS-credential-store consent.
A session-only backend credential is the fallback when secure persistence is
unavailable; outbound provider authentication uses it only in memory.

`RETAIL_PERFORMANCE_BUDGET_V1` separately gates deterministic acquisition replay,
network-isolated calculation, dashboard projection/read, initial render and ordinary
interaction responsiveness, and report rendering. Live-provider timing is
observational only.

The ADR-0003 pre-M1 candidate now exactly locks React 19.2.8, React DOM 19.2.8,
FastAPI 0.141.1, Pydantic 2.13.4, Starlette 1.3.1, Uvicorn 0.52.1, Node 24.18.1,
npm 11.16.0, the TypeScript/Vite/Vitest/Playwright/testing/accessibility toolchain,
and their frozen Python/Node graphs. It selects no chart dependency; later bounded
implementation owns an accessible project SVG with table/text equivalents. The
dependency prerequisites are formally qualified: technical checks and the mandatory
independent read-only audit pass, and the dedicated qualification commit records the
package. M1-001 implements shared internal domain primitives/tests; M1-002 adds only
internal vocabulary/status policy/tests. No dashboard, API, executable schema, or
runtime asset governed by this ADR has been implemented.

## Alternatives considered

### Keep the CLI primary and emit a static report

Rejected because it does not satisfy interactive portfolio construction, validation,
progress, or exploration.

### Put the full calculation in the browser

Rejected because it duplicates financial logic, weakens deterministic numerical and
artifact controls, increases credential exposure, and makes Python model validation
harder.

### Host a multi-user web service

Rejected for Release 1 because it adds accounts, authorization, tenant isolation,
privacy, operational availability, server-side provider licensing, and a much larger
security boundary.

### Use an all-Python reactive UI framework

Not selected. It reduces initial surface code but couples UI lifecycle to computation
and provides weaker control over the durable, accessible component architecture sought
for the retail product. It remains a reversal option only through a later ADR.

## Consequences

- The dashboard becomes a real public contract and requires browser, accessibility,
  security, schema, and end-to-end evidence.
- Financial logic remains reusable and testable without a browser.
- The runtime now has an HTTP boundary, but only on loopback and without multi-user
  claims.
- Two build ecosystems and dependency qualification are required.
- Front-end work may proceed against sealed synthetic fixtures only after public result
  contracts are accepted and executable schemas are generated.

## Verification

- API schema, compatibility, typed-error, state-transition, cancellation, CORS, Host,
  Origin, anti-CSRF, CSP, and sealed-only-read tests;
- browser tests proving no financial recalculation and exact result-cell reconciliation;
- keyboard, screen-reader, contrast, reflow, focus, reduced-motion, and chart-alternative
  evidence;
- responsive success/failure/partial/stale/cancel/retry/report workflows; and
- independent audit because this changes public interfaces and core module boundaries.
