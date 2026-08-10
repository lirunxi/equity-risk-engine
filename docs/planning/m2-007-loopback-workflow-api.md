# M2-007: Loopback Workflow and API Vertical Slice

- Work item: **M2-007**
- Status: **COMPLETE — M2 suite/audit/checkpoint PASS; disclosed local render limitation retained**
- Development baseline: `b6fe1626012134c94d33eec4b843f095c034484f`
- Governing decisions: D089–D094, D099, D102–D105, D109–D115;
  ADR-0005, ADR-0006, ADR-0008
- Dependency boundary: the qualified FastAPI/Pydantic/Starlette/Uvicorn/httpx graph is
  sufficient; no dependency or lock change is permitted

## Outcome

Activate the accepted `/api/v1` resource inventory as a strict single-user loopback
HTTP boundary. The slice translates exact decimal retail intent, secret-safe Tiingo
custody, provider-neutral resolution, immutable workflow state, D114 stale consent,
cancellation/retry lineage, and exact sealed-attempt reads. It contains no financial
math, live-provider test, browser persistence, report renderer, dashboard calculation,
or market model.

This boundary must precede the browser and market models because it proves that
untrusted browser input cannot change financial conventions, expose a credential,
cross an origin boundary, invent a workflow transition, or read an unsealed or
implicitly selected result. M2-008 may then build the portfolio experience against one
stable, tested local contract; later model milestones receive only validated sealed
inputs behind the application boundary.

## D115 exact public contract

1. Every top-level JSON request or response is Pydantic-strict, rejects unknown fields,
   declares one exact schema token, and has bounded strings/collections. A nested
   component is never an independent body; it remains a closed part of, and is
   versioned by, its exact top-level contract. Monetary amount and weight values cross
   HTTP as decimal strings and are revalidated by `RetailPortfolioIntent`; JSON
   floating-point values, silent trimming, normalization, aliases, and defaults that
   alter intent are not accepted. `MAX_PUBLIC_COLLECTION_ITEMS = 100` is the uniform
   fail-closed bound for holdings, findings, child/result attempts, and schema-catalog
   entries; identifiers are at most 200 characters, codes and safe error fields at
   most 100, ticker strings at most 20, request decimal strings at most 40, canonical
   decimal strings and exact schema tokens at most 80, and the isolated credential at
   most 4,090 characters.
2. Public failures use only `LOCAL_API_ERROR_V1` with stable `error_code`,
   `remediation_code`, safe field, and retryability. Framework validation details,
   request values, exceptions, provider bodies, paths, tokens, and raw context are not
   returned. Unknown resources use the same safe envelope.
3. The dedicated credential request alone contains a Pydantic `SecretStr` credential
   plus an exact persistence-consent Boolean. The response is only the M2-002
   secret-free, never-provider-verified status. The value is absent from response
   bodies, URLs, query strings, exceptions, representations, workflow records,
   resolved intent, OpenAPI examples, and all other request models.
4. `ResolvedPortfolioIntent` content-addresses the exact source intent and complete
   supported provider-resolution evidence. It is stored only in the process-local
   application service. Starting or retrying analysis references that exact ID; a
   retry creates a new workflow ID and retains the prior workflow without mutation.
5. The application service owns an in-memory, lock-protected workflow record and calls
   injected resolution/start ports. It accepts only immutable `AnalysisWorkflow`
   successors. HTTP handlers translate state and never synthesize financial values or
   invoke downstream network access.
6. Stale consent carries only the pending candidate's exact snapshot ID. The service
   retrieves the immutable candidate already bound to that workflow, requires an exact
   match, and invokes `AnalysisWorkflow.use_stale_cache` at the action clock so the
   exclusive D114 deadline is rechecked. Cancellation preserves every child reference;
   repeat or terminal actions fail rather than appearing successful.
7. Attempt/status/dashboard/report routes first use `ExactAttemptReader`, which
   revalidates seal, checksums, identity, schema catalog, and exact `attempt_id` on
   every read. M2 exposes immutable attempt metadata only. Until later accepted items
   create a compatible stored dashboard projection or report renderer, those two
   routes return explicit typed `NOT_AVAILABLE` failures after successful seal
   validation; they never recalculate or return arbitrary financial payloads.
8. Workflow events are bounded same-origin `text/event-stream` records with canonical
   JSON, sequence IDs, and optional `Last-Event-ID` resume. They contain state/progress
   only and close after the current immutable event snapshot; polling/reconnection is
   a browser concern. A resume cursor is an unsigned decimal representation of a value
   from zero through signed-64 maximum `9,223,372,036,854,775,807`; longer, signed,
   non-decimal, or larger values return `WORKFLOW_EVENT_CURSOR_INVALID` before integer
   conversion.

## Loopback security contract

- The server configuration fixes `127.0.0.1`, disables proxy-header trust, access logs,
  the server banner, exposed OpenAPI/docs routes, and CORS middleware. No host override,
  LAN bind, wildcard, forwarded-host, CDN, telemetry, or remote service exists.
- API requests require an exact `Host` of `127.0.0.1` with an optional valid port.
  Any supplied `Origin` must equal `http://<Host>`; state-changing methods require that
  Origin plus an exact random per-launch `X-Equity-Risk-CSRF` value. Safe GET requests
  tolerate an absent browser Origin but reject a mismatched one. `OPTIONS` and API
  query strings fail closed.
- JSON request bodies are capped at 64 KiB, use `application/json`, and are never
  logged. Responses use `no-store`, `nosniff`, no-referrer, deny framing, a restrictive
  permissions policy, and a CSP limited to bundled same-origin assets with no inline
  script/style authority, objects, frames, workers, external connections, or form
  destinations.
- The launch CSRF value is masked in representations and is obtainable only by the
  trusted local bootstrap renderer that M2-008 will add; it is not an API resource or
  persisted browser/application value.

## Files and ownership

M2-007 may add or narrowly change:

- `application/vertical_slice.py` for resolved-intent/workflow orchestration only;
- `api/schemas.py`, `api/runtime.py`, and narrow package exports;
- synthetic/shareable unit, contract, integration, and security tests;
- this plan, D115/ADR-0005's directly affected public/security text, and exact
  index/repository-map/offline-reference synchronization; and
- a predecessor defect only if its accepted immutable contract cannot satisfy this
  item, followed by its focused regression.

It must not create a market model, risk measure, scenario, backtest statistic,
financial dashboard projection, report file, browser application, provider credential,
licensed payload, live provider call, persistent portfolio/workflow store, dependency,
or lock change. It must not serve on a non-loopback address or expose developer docs.

## Focused verification order

1. Preserve M2-001–M2-006 focused evidence.
2. Prove strict request/schema/error behavior; exact decimal intent; secret-safe
   credential status/setup/removal; and immutable resolved-intent/retry identity.
3. Prove workflow state/event/stale/cancel behavior and exact sealed-attempt status plus
   fail-closed unsealed, tampered, unknown, dashboard-unavailable, and report-unavailable
   reads with downstream network disabled.
4. Prove Host, Origin, CSRF, no-CORS, no-query, content type/body bound, CSP/security
   headers, no public docs, loopback-only Uvicorn configuration, safe SSE resume, and
   malicious validation/exception redaction.
5. Snapshot and inspect the executable OpenAPI object in memory: only the accepted
   `/api/v1` routes, strict component schemas, no credential field outside its single
   request, and no financial-computation operation.
6. Run the relevant credential, resolver, workflow, seal, API, and M2-007 focused
   regressions; then changed-file Ruff/format, strict MyPy, fixture/secret/diff/hygiene
   checks. The one full suite and mandatory interface/security audit occur only at M2
   close under D109.

## Completion evidence

- Nine focused application/API tests pass. They prove exact content-addressed
  resolution, immutable workflow/stale/cancel/retry behavior, safe SSE resume, strict
  decimal/schema failures, isolated no-echo credential setup/removal, exact sealed
  attempt reads, explicit unavailable dashboard/report outcomes, and malicious
  exception redaction.
- Adversarial HTTP evidence proves loopback Host, Origin, duplicate Origin/CSRF,
  per-launch CSRF, no-CORS/query/docs, content-type, required bounded length, 64-KiB
  body, CSP/security headers, no proxy trust/access logs, closed OpenAPI inventory,
  one secret-bearing request only, and network-independent downstream reads.
- The relevant M1/M2 provider, credential, freshness, market-data, return, valuation,
  workflow, API, and persistence regression passes: **140 tests passed**.
- Ruff passes; strict MyPy passes across all 79 source/test files; the five shareable-
  catalog/secret tests and `git diff --check` pass.
- D115 is synchronized across the governing ADR/decision, architecture, result,
  acceptance, risk, workflow/quality/release guidance, roadmap/backlog/status sources,
  repository map/index/README, and the offline reference. The offline HTML parser
  confirms 59 unique IDs, 135 resolving links, 74 local targets, and no external
  runtime resource. Its existing CSS/layout structure was not changed. A fresh direct
  visual load was not available because the in-app browser safety policy rejects local
  `file://` pages and forbids an alternate-browser bypass; this limitation is retained
  explicitly for milestone-close review rather than hidden.
- No dependency/lock, browser asset, market model, risk measure, backtest, report
  renderer, live credential/provider call, licensed payload, item commit, full suite,
  or item audit was introduced in M2-007. M2-008 subsequently implemented the separate
  bounded browser asset/input-flow boundary under D109/D110.
- The later M2 close gate passed. Its independent audit findings were corrected with
  focused tests, and focused re-audit returned PASS WITH LIMITATIONS with no remaining
  findings; this milestone checkpoint records the package.
