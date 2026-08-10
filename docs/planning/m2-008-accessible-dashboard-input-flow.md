# M2-008: Accessible Dashboard Input and Sealed-Input Flow

- Work item: **M2-008**
- Status: **COMPLETE — M2 suite/audit/checkpoint PASS**
- Development baseline: `b6fe1626012134c94d33eec4b843f095c034484f`
- Governing decisions: D087–D094, D102–D105, D109–D116; ADR-0005,
  ADR-0006, ADR-0008
- Dependency boundary: use only the qualified React/Vite/TypeScript/Vitest/Testing
  Library/axe/Playwright graph and the existing FastAPI/Pydantic boundary; no
  dependency or lock change is permitted

## Outcome

Deliver the first bundled local browser surface: an accessible, polished portfolio
builder that connects Tiingo custody, accepts only portfolio amount/ticker/weight
intent, validates and resolves every holding, makes the investor review the exact
resolved listings, starts one workflow by `resolved_intent_id`, and presents typed
progress, stale-cache consent, cancellation, retry, failure, and sealed-input/attempt
identity state. This is the end of Milestone 2's input/identity/valuation foundation.

It contains no market model, VaR/ES result, descriptive analytics, model comparison,
backtest result, financial chart, recommendation, report renderer, or browser-side
financial calculation. Those values may appear only when later milestones create and
seal compatible source cells. The dashboard says that analysis output is unavailable
rather than inventing a placeholder number.

This step must precede market models because it proves the user can express and verify
the exact security/weight intent, preserve credential privacy, understand acquisition
state and stale-data choice, and bind later calculations to one immutable resolved
identity without the browser changing a financial convention.

## D116 exact browser/bootstrap contract

1. `LOCAL_DASHBOARD_INPUT_FLOW_V1` has three visible stages: provider connection,
   portfolio entry, and resolved-input/workflow review. The form starts with no
   inferred holding, cash, price, sector, account, or historical-position data.
2. Weight controls are visibly percentages because the retail contract requires a
   persistent 100% total. The browser converts a valid percentage string to the D088
   decimal-fraction request string by exact character/`BigInt` arithmetic only; it
   never uses binary floating point, rounds, normalizes, redistributes, trims, or
   aggregates. The server remains authoritative and returns every canonical weight and
   allocation displayed in the resolution review.
3. Editing after resolution invalidates that review. Analysis remains disabled until
   the user explicitly confirms the exact resolved security name, exchange, currency,
   stable security ID, canonical weight, and allocation returned by the API. A retry
   creates a new workflow referencing the same immutable `resolved_intent_id` and the
   prior terminal workflow ID.
4. The credential is an uncontrolled password input read only for its dedicated
   request and cleared in `finally` after success or failure. It is absent from React
   state, URLs, errors, logs, other requests, and all browser storage. The UI shows the
   exact secret-free custody state and never claims provider verification.
5. The client reads the random launch CSRF value only from one server-rendered
   `<meta name="equity-risk-csrf">` value, keeps it in process memory, and sends it only
   on same-origin unsafe API requests. It never writes credentials, CSRF, portfolios,
   resolved evidence, workflow state, results, or licensed data to `localStorage`,
   `sessionStorage`, IndexedDB, service workers, caches, telemetry, or remote services.
6. The backend loads one immutable bounded Vite bundle at launch. The index template
   must contain exactly one escaped CSRF placeholder; scripts/styles are external
   same-origin assets, match an allowlisted path/type/size contract, and have no source
   maps, traversal, symlinks, inline executable content, CDN, runtime fetch, or SPA
   catch-all. `GET /` and bundled asset reads are excluded from OpenAPI; the accepted
   `/api/v1` inventory does not change.
7. Typed API failures map to plain-language summaries plus exact safe codes and field
   focus. A top error summary receives focus; inline errors remain associated with
   controls. Resolution/provider/stale/failure states never become success language.
   The stale action names the exact pending snapshot, dates, age, and fresh-failure
   code before consent.
8. Keyboard order, semantic landmarks/headings/fieldset/table markup, labels,
   descriptions, live status, focus restoration, 44-pixel targets, non-color status
   cues, WCAG AA contrast, reduced motion, 200% zoom/reflow, and 320-CSS-pixel layout
   are mandatory. No horizontal page scroll is permitted at the narrow evidence size.

## Files and ownership

M2-008 may add or narrowly change:

- `web/` React/TypeScript source, CSS, strict tool configuration, shareable synthetic
  tests/evidence, and the ignored build output only;
- `api/dashboard.py` plus narrow `api/runtime.py` integration for immutable bootstrap
  and bundled assets only;
- package scripts and pinned CI commands that use the already-locked graph, without
  changing dependency versions or the lock;
- Python bundle/bootstrap security tests and browser/component tests; and
- this plan, D116/ADR-0005's directly affected security/interface text, indexes,
  repository map, and synchronized offline reference.

It must not add a dependency, mutate a lock, add a public API resource, persist browser
state, call a provider from browser code, create a financial result/projection, add a
charting runtime, change valuation/model/risk/backtest contracts, or commit `web/dist`,
browser reports, screenshots, traces, caches, or test artifacts.

## Focused verification order

1. Preserve M2-007's strict API/security and 140-test relevant baseline.
2. Prove exact percentage parsing/request conversion, 100% total, row/amount/ticker
   client feedback, server-authoritative resolution display, and review invalidation.
3. Prove credential clearing, CSRF bootstrap/header use, no browser storage/service
   worker/remote asset, safe errors, and exact stale/cancel/retry identity behavior.
4. Prove keyboard-only flow, error-summary/focus behavior, semantic labels/live state,
   axe checks, non-color cues, reduced motion, contrast tokens, 320-pixel reflow, and
   responsive success/failure/stale/cancel paths in the qualified browser engines.
5. Prove backend index/asset bounds, placeholder escaping, no inline/external runtime,
   safe missing-asset behavior, security headers, and unchanged OpenAPI inventory.
6. Run the focused Python/API/browser/component regressions; then TypeScript, ESLint,
   Vite production build, Ruff, strict MyPy, secret/storage/source-map/diff/hygiene
   checks. The one full project suite, mandatory M2 audit, and checkpoint follow only
   after this item is locally complete.

## Completion evidence

1. Exact browser-input and component behavior passes 25 deterministic Vitest cases:
   exact character/`BigInt` percentage conversion and boundaries, exact 100% without
   normalization, amount/ticker/duplicate failures, linked/focused summaries,
   uncontrolled credential clearing and CSRF use, server-authoritative allocations,
   review invalidation, exact safe API/remediation codes and dotted-field focus, one-time
   in-memory CSRF bootstrap, and exact stale/cancel/retry lineage.
2. The D115/D116 backend integration passes 16 focused API/application/bootstrap
   tests. The production Vite build loads through the actual immutable Python bundle
   validator as two closed assets totaling 229,006 bytes; the placeholder, same-origin
   asset, source-map, path, symlink, size, OpenAPI, and absent-bundle controls pass.
3. Strict TypeScript, ESLint, Vite production build, Ruff, and MyPy pass. The build has
   no source map or remote asset; runtime request capture proves the browser contacts
   only `http://127.0.0.1:4173` in the synthetic flow and keeps local/session storage
   empty. The credential appears only in its dedicated CSRF-protected request and is
   cleared from the password control after completion.
4. All nine qualified-browser cells pass against the built bundle: three flows in each
   of Chromium, Firefox, and WebKit covering complete
   credential/portfolio/resolution/workflow entry, keyboard-linked error recovery at
   320 CSS pixels with reduced motion and no horizontal page overflow, and exact
   stale-cache/cancel/retry actions. Axe reports zero violations in both populated and
   narrow error states. The full run passed eight cells and identified only macOS
   WebKit's Safari-compatible Option-Tab link-navigation convention; the harness was
   corrected and that single affected WebKit cell passed on focused rerun. The later
   audit-remedy browser run passed all nine cells together and additionally proved
   keyboard activation/order plus empty IndexedDB, Cache Storage, and service-worker
   registrations.
5. Direct inspection of the built full-page workflow confirms the intended information
   hierarchy, readable state cards/table/lineage, non-advisory limitations, and explicit
   unavailability of risk analytics at M2. No market model, VaR/ES value, backtest,
   chart, report renderer, or browser financial calculation was added.
6. The single M2 project gate passed: the universal lock and 84-package installed graph
   check; Ruff and formatting; strict MyPy over 81 source files; 253 Python tests with
   87% package coverage; 27 final Vitest cases after audit remedies; strict TypeScript
   and ESLint; the Vite build
   and real bundle-loader check; browser evidence above; and diff hygiene. The gate
   initially stopped before tests on two formatter-only differences; the exact files
   were formatted and the same gate continued without restarting already-passed work.
   Local evidence uses CPython 3.13.5 and the available Node 24.14.0 runtime; the exact
   accepted Node 24.18.1/npm 11.16.0 and broader platform matrix remain enforced by
   pinned CI.
7. M2-008 and the complete eight-item M2 package passed the mandatory independent
   milestone audit after focused remedies. Focused re-audit returned PASS WITH
   LIMITATIONS with no remaining findings, and checkpoint
   `744a07da5a9cd517a829c8a125eaf734d70e842d` records the M2 package under D109.
