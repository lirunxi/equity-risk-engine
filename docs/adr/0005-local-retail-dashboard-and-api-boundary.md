# ADR-0005: Local Retail Dashboard and API Boundary

- Status: Accepted
- Date: 2026-08-03
- Accepted: 2026-08-08
- Design gate: Closed 2026-08-08 against confirmed baseline `b4aed678ebe3ca518fb6676eb991702894fe9047`
- Activation: Dependency prerequisites qualified; D115/M2-007 loopback workflow/API,
  D116/M2-008 accessible browser input flow, M2 full suite, independent audit, and
  checkpoint `744a07da5a9cd517a829c8a125eaf734d70e842d` pass; M3 entry is READY under
  owner-accepted D118/ADR-0010 after its gate-closure checkpoint
- Deciders: Project owner, Codex
- Related decisions: D087, D088, D089, D094, D102–D105, D113, D115–D116,
  D160, D163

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

The backend service used by these later routes is fixed by M2-002 as
`TIINGO_CREDENTIAL_CUSTODY_V1`: consented persistence only through an allowlisted OS
credential backend, explicit session-only fallback, and the disabled-by-default
development source `EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN`. Its status can report
configured custody and persistence but never the token or a token derivative and never
claims provider verification. This does not weaken the route-level Host, Origin,
anti-CSRF and no-echo route controls implemented by D115/M2-007; browser clearing and
storage evidence remain owned by M2-008.
Deletion scrubs session custody first and reports `CREDENTIAL_STORE_UNAVAILABLE`
instead of claiming persistent removal when no qualified store can be inspected.

The stale-consent route later receives only the exact pending D114 candidate. The
application workflow rejects replacement evidence and rechecks the candidate's
exclusive fourth-session/eighth-day deadline at the action instant; an offer cannot be
replayed after expiry. Cache qualification and financial identity remain outside the
HTTP layer.

D115 activates the bounded M2-007 HTTP contract as `LOCAL_LOOPBACK_API_V1`. Strict
top-level versioned Pydantic bodies reject unknown fields and carry exact decimals as
strings; closed nested components are never independent bodies and inherit the exact
version of their parent contract;
safe errors contain codes, a safe field, and retryability only. Public collections are
uniformly capped at 100 entries, identifiers at 200 characters, codes/safe fields at
100, and resumable event cursors at signed-64 maximum. The dedicated
credential request alone contains a masked `SecretStr`, which is never echoed. Exact
resolved-intent/workflow records remain process-local, retries create new workflow
identities, stale consent reuses and rechecks the already-bound D114 candidate, and
every attempt-facing route revalidates one exact seal. Dashboard/report routes fail
explicitly as unavailable until later milestones create their compatible stored
artifacts; the API never fills that gap with financial computation.

D160 adds `LOCAL_PROVIDER_FAILURE_PRESENTATION_V1` without changing the
`LOCAL_API_ERROR_V1` shape or exposing provider internals. A resolution-source failure
uses the existing safe `field` as the closed provider stage
(`provider.openfigi_mapping`, `provider.tiingo_catalog`, or
`provider.tiingo_metadata`) and projects one stable public category:
`PROVIDER_AUTHENTICATION_FAILED`, `PROVIDER_RATE_LIMITED`,
`PROVIDER_NETWORK_UNAVAILABLE`, `PROVIDER_TLS_FAILED`, `PROVIDER_UNAVAILABLE`, or
`PROVIDER_RESPONSE_INVALID`. Retry exhaustion is peeled back only through retained
typed attempts for the same endpoint, so a terminal rate limit, network failure, or
provider 5xx is not collapsed into a generic resolution outage. The response still
contains only category, remediation, stage, and retryability; it never contains an
HTTP status detail, response byte, provider request identifier, credential, or token
derivative. Unknown internal failure types retain the conservative generic
`RESOLUTION_SOURCE_UNAVAILABLE` fallback.

D163 adds `ATOMIC_WORKFLOW_RESULT_AND_RECOVERY_V1` as the D161 audit remedy. The
production application service serializes cancellation against one terminal-result
commit: it validates the terminal successor, registers the complete package set, and
publishes that successor while holding the same service lock used by cancellation and
attempt reads. If cancellation wins, terminal commit is rejected and neither a result
package nor child reference becomes public. If completion wins, later cancellation is
rejected because the workflow is already terminal. Intermediate `SEALING_RESULTS`
progress may be visible, but the child reference, `RENDERING` event, result IDs, and
packages become public only in the one completed successor.

The D161 focused independent re-audit accepted this atomic boundary, reload recovery,
safe asynchronous-failure projection, and retryability behavior with **PASS WITH
LIMITATIONS** and no remaining findings.

The first-unreleased `ANALYSIS_WORKFLOW_RESPONSE_V1` appends nullable
`terminal_failure`. It is null except for a safely classified asynchronous `FAILED`
workflow, uses the unchanged nested `LOCAL_API_ERROR_V1` fields, and must carry the
same error code as `outcome_code`. D160's closed safe-stage projection now also covers
`provider.tiingo_prices`; it still exposes only category, remediation, stage, and
retryability. No response bytes, request IDs, credentials, provider status detail, or
derivatives are retained. Resource paths, request schemas, financial/storage schemas,
and every financial calculation remain unchanged.

The browser writes only the non-secret process-local workflow ID to
`#workflow=<workflow_id>` while a workflow is active, failed, cancelled, or awaiting
stale consent. A reload reads that exact workflow and resumes polling or reconstructs
the same pending decision. Successful completion replaces the fragment with the
existing `#attempt=<attempt_id>`. URL fragments are not sent in HTTP requests; no
credential, portfolio, provider payload, result, or licensed datum enters browser
storage, and application restart still invalidates process-local workflow recovery.

The corresponding server configuration is fixed to `127.0.0.1` with no proxy-header
trust, access log, server banner, exposed API documentation, CORS middleware, query
parameters, or host override. The API enforces exact Host, same-host Origin on unsafe
methods, a random per-launch CSRF header, 64-KiB JSON bodies, restrictive CSP/security
headers, and bounded same-origin SSE state snapshots. M2-008 receives the masked launch
token only through its trusted local bootstrap renderer and must not persist it.

D116 fixes that renderer and the bounded first browser flow as
`LOCAL_DASHBOARD_INPUT_FLOW_V1`. The bundled index contains one escaped CSRF meta
placeholder and external same-origin Vite assets only; the backend accepts an immutable
allowlisted/size-bounded bundle with no source maps, traversal, symlinks, remote
runtime, inline executable content, or SPA catch-all. Root/assets remain outside the
OpenAPI inventory. The client never uses browser persistence or binary floating point
for business input: visible percentage strings convert to fraction strings by exact
character/`BigInt` arithmetic, while the server remains authoritative for canonical
weights and allocations. Editing invalidates resolved review; the investor confirms
exact listing identity before analysis. The credential is uncontrolled and cleared
after every setup attempt. Typed errors, exact stale/cancel/retry identity, accessible
focus/status semantics, reduced motion, contrast, and 320-pixel reflow are mandatory.
No financial projection or risk value is created in this M2 surface.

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
package. M1 implements the shared contract spine. D115/M2-007 now implements the
strict loopback API/application boundary and D116/M2-008 implements the bounded
dashboard bootstrap and portfolio-input workflow. Compatible financial result cells,
complete retail analytics, charts, and report rendering remain later work.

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
