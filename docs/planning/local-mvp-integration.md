# Local MVP Integration

- Decisions: **D156 / `LOCAL_MVP_INTEGRATION_V1`**,
  **D157 / `LOCAL_MVP_EXISTING_CONTRACT_CONFORMANCE_V1`**, and
  **D158 / `LOCAL_MVP_PARTIAL_AVAILABILITY_V1`**, with live-provider compatibility
  corrections **D159 / `TIINGO_CATALOG_REQUESTED_ROW_VALIDATION_V1`** and
  **D160 / `LOCAL_PROVIDER_FAILURE_PRESENTATION_V1`**
- Status: **HISTORICAL D155 checkpoint — D156 one-origin composition superseded by D161**
- Feature baseline: completed M6 checkpoint
  `f1fc3545db14b953448dca9079a94a541302d9ea`

## Outcome

One local command starts the loopback API and bundled browser dashboard. From one URL,
the owner can place a Tiingo token in approved session or native-OS custody, enter a
USD portfolio amount plus supported tickers/weights, review exact OpenFIGI/Tiingo
resolution, run the analysis, and view sealed current-risk and backtest results.

## Authoritative boundaries

- ADR-0005 and D115/D116 own loopback Host/Origin/CSRF/CSP, API translation, browser
  accessibility, no browser persistence, and no browser financial math.
- ADR-0006/0008 and D111/D113/D114 own online EOD acquisition, exact common-stock and
  system-SPY resolution, token custody, finalized-session selection, and fail-closed
  provider/data behavior.
- ADR-0007/0010/0012 own the unchanged risk, valuation, deterministic FHS, direct-HS,
  delta-normal, normal-MC, and analytical delta-t models.
- ADR-0013 owns the M5 retail result/dashboard/report; ADR-0014 owns the M6 protocol,
  realizations, evaluation, evidence, joined dashboard, and cautious claims.
- D155's deferral and D156's one-origin composition were superseded by D161 on
  2026-08-16. This document remains the evidence record for the bounded checkpoint;
  the active baseline is the
  [Release 1 Feature Integration Gap Gate](release-1-feature-integration-gap-gate.md).
- D157 fixes only representation/validation conformance discovered by real-notional
  integration: portfolio-scale binary64 reconciliation, warning-bearing artifact
  projection, accepted algorithm identities, and the existing D137 discrete boundary
  stream. It changes no financial calculation or backtest formula/parameter.
- D158 preserves D045/ADR-0012 behavior at the accepted 750–1,249-return boundary:
  publish valid one-session models as M4/M5 `PARTIAL`, omit the unavailable 10-session
  pair, and do not manufacture M6 evidence. It also makes calculation inventory and
  binary64 tail-boundary validation describe the already-produced artifacts exactly.
- D159 validates complete semantics only for exact requested catalog rows after the
  bounded archive/header/row/ticker-selector envelope passes. D160 preserves the V1
  API shape while safely identifying the exact provider stage and credential, rate,
  network, TLS, availability, or changed-response failure class.

## Scope and execution order

1. Add a process-local exact-attempt store and a production composition root.
2. Resolve user securities with anonymous OpenFIGI v3 plus Tiingo metadata, and resolve
   SPY only as the pinned system benchmark.
3. Acquire a fresh, complete Tiingo EOD window through the existing sealed acquisition
   boundary and select the latest finalized XNYS session.
4. Build current and historical-origin snapshots without filling data or admitting a
   later economic observation. Fit/evaluate the existing complete M4 model matrix and
   append the existing M5 retail analytics.
5. Build one M6 historical-replay origin ten sessions before current: use only prices
   through that origin for its fit, then score separate next-session HPL and tenth-
   session provider-reinvested total return. Seal M6 evaluation/evidence and join it to
   the current M5 result.
6. Drive the existing workflow to a terminal result, make the browser load that exact
   result after Run, and add one repository-local start command.
7. Verify the complete browser-to-real-API journey with synthetic provider transport,
   plus focused unit/API, frontend, build, static, and secret-scrub checks. No full M7
   suite, release audit, tag, bundle, or publication is part of this task.

## Non-goals and limitations

- No financial-model, confidence, sign, horizon, valuation, or backtest-policy change.
- No new provider, instrument, currency, persistence database, parser, release trust
  framework, release evidence, model promotion, tag, publication, or certification.
- The local backtest has one reconstructed historical-replay origin. It is useful as a
  transparent calculation example and end-to-end contract check, but statistically
  insufficient; all sample-dependent conclusions remain `NOT_ENOUGH_EVIDENCE`.
- A valid 750–1,249-return current window shows one-session risk as a warning-bearing
  partial result; 10-session risk and Backtesting remain unavailable. M6 evidence is
  produced only when current and replay-origin inputs each satisfy its full-history
  prerequisites.
- Tiingo current reconstruction is not strict point-in-time vintage data and cannot
  support promotion or an investment-performance claim.
- Attempts live only for the process lifetime; restarting the command clears results
  and scrubs any session-only credential.

## Completion evidence

- One command binds only `127.0.0.1` and prints one URL.
- A real browser can enter a synthetic token/portfolio, resolve, confirm, Run, and see
  current risk metrics plus M6 backtest blocks through the real API and projectors.
- No token appears in responses, logs, URLs, browser storage, sealed packages, test
  fixtures, or Git diff.
- Focused Python tests, frontend tests, production asset build, one-browser integration
  journey, Ruff, and Mypy pass for the changed surface.
- M7 stays deferred and no Release 1 claim is made.

The final focused integration evidence passed: Ruff; strict Mypy across 239 source files; five
affected persistence/application tests; both full-history and 760-return HTTP
journeys; one real-Chromium full user journey in 2.6 minutes; and the exact launcher,
loopback, security-header, and clean-shutdown canary. The focused independent re-audit
returned **PASS WITH LIMITATIONS** with no findings and confirmed the original
short-history High finding is resolved. On 2026-08-16 a separate live Local MVP
acceptance resolved AAPL through anonymous OpenFIGI plus the current Tiingo catalog
and authenticated metadata, acquired fresh Tiingo EOD data, and reached the exact
sealed joined current-risk/backtest dashboard for a $1,000 all-AAPL portfolio. That
acceptance observed real provider/qualified OS-store behavior without exposing the
credential. Exact 750/1,249 end-to-end cases, the full suite, and every M7/release gate
remain unverified or deferred—not passed.

The bounded D159/D160 live-provider correction received a focused independent audit
**PASS** with no findings. The audit confirmed exact-stage/error-class projection,
same-endpoint retry provenance, credential non-attribution for anonymous sources, and
the real AAPL-to-sealed-dashboard acceptance evidence.
