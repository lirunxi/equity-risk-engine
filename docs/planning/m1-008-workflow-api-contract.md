# M1-008: Workflow and Local-API Contract Boundary

- Status: **LOCALLY COMPLETE**
- Governing decisions: D094, D104–D105, and D109
- Dependency: locally complete M1-007 package

## Outcome and bounded interpretation

Implement immutable internal workflow records, stale-cache consent validation, exact
attempt selection, typed safe error descriptors, and the accepted `/api/v1` resource
inventory. These objects are contract evidence only: no FastAPI routes, request/response
models, OpenAPI/JSON Schema, network listener, or executable public schema is created.

The accepted documents list workflow states but not an exhaustive public transition
graph. M1-008 therefore uses one internal synthetic orchestration trace for focused
verification: the documented phase order, with the stale-consent branch between
acquisition and input sealing. This does not freeze runtime retry/cancellation HTTP
semantics. Failure/cancellation may terminate any active phase; successful, warning,
or partial completion occurs only after rendering.

## Invariants

Workflow identity is operational and never aliases or replaces financial identities.
Ordered child calculation/attempt references are append-only. Progress is optional,
bounded, and excluded from financial-reference content. Cancellation prevents future
work while preserving every existing child; a retry is represented by another exact
attempt reference, never mutation of the earlier attempt.

Stale consent is accepted only in `AWAITING_STALE_CACHE_CONSENT`, for the exact pending
complete/valid/sealed snapshot, through both the three-completed-session and seven-day
bounds. Exact-attempt reads validate the M1-007 seal and never choose by calculation ID.
API error descriptors carry only stable codes, a safe field, and retryability; no raw
message/context, secret, path, or licensed payload is retained.

## Focused evidence and exclusions

Focused fixtures cover the complete token/resource inventories, internal transition
matrix, terminal/cancel behavior, retry lineage, stale-consent bounds, exact-attempt
lookup, safe errors, and proof that every resource performs no financial computation.
No credential storage, provider network, financial calculation, browser, report render,
or public HTTP schema is added. D109 defers the full suite, audit, and checkpoint to M1
close.

Focused verification: 10 workflow/API contract tests pass; changed-file Ruff, format,
Mypy, and diff checks pass.
