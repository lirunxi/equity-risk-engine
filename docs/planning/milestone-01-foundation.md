# Milestone 1: Contract Spine

## Status and entry gate

- Design: **Accepted under DR-09/D087–D107 and ADR-0005–ADR-0007 on 2026-08-08;
  D108 calendar support-domain refinement owner-accepted 2026-08-09.**
- Confirmed design baseline: `b4aed678ebe3ca518fb6676eb991702894fe9047`
- Design-finalization gate: **CLOSED 2026-08-08** by commit
  `4c5e47693f6482d781bb1bbb23886044d5606b65`
- Historical baseline: DR-01–DR-07 remain accepted records; their unaffected controls
  are incorporated here without rewriting those reviews.
- Implementation: **COMPLETE; all ten items, the full deterministic suite, independent
  milestone audit, and checkpoint `21af7d994e0389d474bd21df0adaeb8d6b586901` pass.**
- Entry status: synchronization, audit, exact-hash confirmation, and design-gate
  closure are complete. Exact dependencies and locks are formally qualified: technical
  checks and the mandatory independent audit pass, and the dedicated qualification
  commit records the package. M1-001 entered from qualification commit
  `15c96cc4388564868fe15abee900616dc870b490`; its bounded implementation and local
  deterministic gates pass, including D108's fixed 1970-01-01..2100-12-31 calendar
  domain and stable boundary failures. Its focused independent re-audit returned PASS
  WITH LIMITATIONS with no findings; the wider runtime matrix remains assigned to
  pinned CI. M1-002's first-audit findings were corrected and its focused re-audit
  returned PASS WITH LIMITATIONS with no findings. M1-003 through M1-010 then completed
  under the accepted bounded-item cadence; the milestone full suite, independent audit,
  and checkpoint pass. Native Linux hosted CI remains pending its first run for later Linux behavioral and release
  claims; it is not an additional M1 entry condition.

## Objective

Build the versioned, deterministic contract spine shared by retail intent, governed
market-data acquisition, calculations, the local API, presentation, the retained
research CLI, and every later model. Establish meaning and identity before connecting a
production provider or implementing financial models.

## Why this must precede market models

A model cannot repair an ambiguous ticker, mixed provider vintage, premature session,
silent weight normalization, leaked credential, incompatible result cell, or incorrect
portfolio/evidence mode. The engine must first know exactly which security, session,
price vintage, portfolio semantics, horizon, workflow state, and sealed interface it
is modeling. This keeps later statistical differences about model assumptions rather
than input or orchestration accidents.

## In scope

- M1-001 through M1-010 in the accepted backlog;
- versioned `US_EQUITIES` calendar/session and timezone-aware instant primitives;
- exact decimal amount/weight/allocation semantics and canonical identifiers;
- typed statuses, findings, capabilities, errors, evidence modes, and failure policy;
- documented `RETAIL_WEIGHT_PORTFOLIO_V1` intent and explicit separation from the
  retained quantity-snapshot research path;
- provider-neutral security-resolution and acquisition interfaces;
- nondeterministic `MARKET_DATA_ACQUISITION` workflow identity with distinct canonical
  `acquisition_request_id` and unique `acquisition_attempt_id`, separate from browser
  workflow and downstream financial calculation/attempt identities;
- closed `RECONSTRUCTED_RESEARCH`/`STRICT_POINT_IN_TIME` historical mode plus required
  provider/archive `history_origin` and display-label vocabulary;
- distinct `market_data_cutoff`, later `forecast_issued_at`, and forward seal-deadline
  semantics;
- canonical `PortfolioSnapshot` and `MarketSnapshot` content/identity boundaries;
- immutable calculation/attempt/result envelopes, checksum/seal/compatibility, and
  source-cell identity;
- documented versioned workflow/API state, cancellation, retry, partial-result, and
  sealed-only-read behavior, including separate provider connection/credential,
  intent validation/resolution, workflow event/stale-consent/cancel, exact-attempt
  dashboard, and report-render resources;
- presentation/read-model, accessibility-state, prohibited-claim, and exact
  source-cell-reconciliation contracts;
- synthetic/shareable fixtures and deterministic in-memory fake adapters.

These are documented implementation contracts. No executable schema has started. Exact
executable schemas are generated only after formal pre-M1 qualification closes and the
bounded implementation item authorizes them.

## Out of scope

- production Tiingo or any other live provider connection;
- OS credential-store integration, real tokens, licensed raw fixtures, network cache,
  or provider-specific persistence;
- runtime FastAPI service, React client, browser bundle, or production CLI behavior;
- current/scenario/HPL valuation, returns, VaR, ES, covariance, model fitting,
  Historical Simulation, Monte Carlo, GARCH, FHS, Student-t, backtest inference,
  promotion, report rendering, or dashboard charts;
- dependency changes outside ADR-0003's qualified update procedure, or executable
  public schemas outside a separately accepted bounded M1 item;
- DR-08 regulatory or direct-HS management-risk profiles.

## Accepted synthetic fixture catalog

Every expected value is committed as inspectable text/table evidence. Provider fixtures
must be synthetic or deliberately redistributable; no credential or licensed raw
payload may enter the repository.

| Fixture | Required evidence |
|---|---|
| Retail amount and weights | exact decimal allocation, one/100-row boundaries, exact 100% total |
| Invalid retail intent | duplicate ticker, zero/negative weight, over-precision amount, non-100% total, no silent normalization/cash residual |
| Resolution exact match | provider symbol/stable ID/exchange/currency/type/effective interval retained |
| Resolution ambiguity | multiple/inactive/unsupported/history-discontinuous candidates fail with stable remediation |
| Provider response permutations | canonical snapshot identity independent of response-row order; raw digest remains response-specific |
| Session cutoff | previous finalized session before cutoff and current finalized session after cutoff |
| Historical provenance | closed historical mode and provider/archive `history_origin` cannot be pooled, fabricated, or relabeled |
| Forecast timing | market-data cutoff, actual forecast issue time, and next-open deadline remain distinct; late forecasts are research-only |
| Attempt lineage | retry/cancel/failure creates immutable attempts without mutating sealed children |
| Partial model state | explicit partial status and unavailable cells; never complete evidence |
| Sealed source cell | compatible read succeeds; unsealed/checksum/schema/identity mismatch fails |
| Workflow state machine | all valid transitions, terminal outcomes, retry, cancellation, and unknown state rejection |
| Presentation state | value/units/model/horizon/provider/freshness/evidence/fallback source-cell reconciliation |
| Accessibility state | stable labels, error summary, focus target, table alternative, and no color-only meaning |
| Secret/licensed-data exclusion | tokens/raw licensed payloads absent from identities, fixtures, logs, errors, browser-shaped data, and reports |
| Network boundary | fake acquisition is explicit; downstream calculation-shaped readers require sealed inputs and no network |

## Acceptance evidence

1. Every documented contract has an owner, deterministic identity content, stable
   failure behavior, and a synthetic/shareable fixture.
2. Amount/weight boundaries, exact 100% sum, duplicates, unsupported listings, and
   ambiguity fail without normalization, aggregation, substitution, or inferred cash.
3. Ticker remains user intent; canonical security and provider-resolution identity are
   distinct, versioned, and deterministic.
4. Acquisition request/attempt, browser workflow, and downstream financial
   calculation/attempt identities are separate; identical requests may produce
   corrected bytes and a new snapshot without rewriting prior calculations.
5. `historical_mode` remains closed; `history_origin`, display label,
   `STATIC_TARGET_WEIGHT_RESEARCH`, its separate one-session D025-HPL and ten-session
   provider-reinvested realization identities, and quantity-snapshot mode cannot be
   reconciled, pooled, upgraded, fabricated, or relabeled.
6. `market_data_cutoff`, actual `forecast_issued_at`, and the applicable forward seal
   deadline cannot be conflated; a late forecast is research-only.
7. Calculation and attempt identities remain separate; retry and cancellation preserve
   sealed children and prior attempts.
8. API/application/presentation/web boundaries contain no valuation, model, scenario,
   risk, or backtesting math and serve only compatible sealed source cells. Dedicated
   credential input is ephemeral, never echoed/logged/browser-persisted, and cannot
   appear in an analysis request; financial reads require exact `attempt_id`.
9. No provider credential, authorization header, URL query secret, absolute home path,
   or licensed raw payload appears in any public or committed artifact.
10. Synthetic fake-adapter downstream content is deterministic across ordering and
    worker differences promised by the contract, while acquisition attempts preserve
    legitimate response/retry variation.
11. Each item passes its focused contract tests. After M1-010, run one full project
    suite, one independent M1 audit, and create one M1 checkpoint. Update documentation
    only for a final intentional code/design difference in the directly affected
    authoritative source.

## Recommended implementation sequence after formal pre-M1 qualification

1. M1-001 calendar/decimal/identifier/canonicalization primitives — **complete with
   owner-accepted D108 correction; final documentation and focused re-audit pass**.
2. M1-002 status/finding/error/capability/evidence vocabulary — **complete; first-audit
   findings corrected; tests/synchronization/local gates and focused re-audit pass**.
3. M1-003 retail portfolio intent.
4. M1-004 retained quantity-snapshot and portfolio-mode separation.
5. M1-005 provider-neutral resolution/acquisition interfaces.
6. M1-006 snapshot/history-origin/timing contracts.
7. M1-007 calculation/attempt/result/seal/source-cell contracts.
8. M1-008 workflow/local-API state and error contracts.
9. M1-009 presentation/accessibility/reconciliation contracts.
10. M1-010 complete synthetic fixture and fake-adapter package.

## First Codex instruction after formal pre-M1 qualification passes — completed

```text
Start M1-001 only after verifying confirmed design baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047`, gate-closure commit
`4c5e47693f6482d781bb1bbb23886044d5606b65`, the passing dependency independent audit,
and the exact qualification commit. Confirm M1-001 is still first and not in progress.
Read AGENTS.md, the accepted
definition/architecture contracts, testing strategy, backlog, and this milestone.
Teach me the primitives and failure modes, inspect the clean baseline, and propose the
exact bounded interfaces/tests/files. Do not implement until the work-item plan is
decision-complete.
```
