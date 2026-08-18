# Release 1 Feature Integration Gap Gate

- Decisions: **D161 / `RELEASE_1_FEATURE_INTEGRATION_GAP_GATE_V1`**, **D162**, and
  **D163 / `ATOMIC_WORKFLOW_RESULT_AND_RECOVERY_V1`**
- Status: **CLOSED -- independent audit PASS WITH LIMITATIONS, no findings**
- Feature baseline: completed M6 checkpoint
  `f1fc3545db14b953448dca9079a94a541302d9ea`
- Composition baseline: local-MVP checkpoints through provider-diagnostic commit
  `d9285c0772c24e1f622cbc9f4c24701c49f384c6`

## Objective and evidence rule

Prove that the accepted M1--M6 engine is one usable Release 1 product rather than a
collection of separately completed components. A capability is **fully integrated**
only when an ordinary supported user can reach it through the production composition,
the existing exact API/dashboard or report contract presents it, and deterministic
integration evidence exercises that path. Unit or milestone tests alone prove the
component, not the application connection.

The four classifications are:

- **Fully integrated** -- production path, public projection, and integration evidence
  exist and agree.
- **Partially integrated** -- the component and public contract exist, but production
  composition or end-to-end evidence is incomplete.
- **Missing** -- an accepted user-facing path is absent from the production composition.
- **Intentionally internal** -- the accepted capability is engine, governance, release,
  or reviewer machinery that must not become retail-dashboard content.

## Final traceability assessment

| Milestone capability | Accepted source | Baseline classification | Runtime evidence and required disposition |
|---|---|---|---|
| Calendar, exact decimal, canonical identity, immutable status/failure vocabulary | M1-001--M1-002 | Intentionally internal | Used by every API/calculation/package; expose only safe dates, IDs, states, and codes. |
| Portfolio, snapshot, return, valuation, calculation/attempt, result, persistence, and report contracts | M1-003--M1-010 | Intentionally internal | Production calculations already use them; the dashboard must project stored cells rather than expose implementation records. |
| Retail USD amount, 1--100 ticker/weight input, exact 100% validation, correction as new intent | M2-001, D115--D116 | Fully integrated | Browser builder -> strict V1 API -> immutable intent; retain current validation/error summary. |
| Session/native-OS Tiingo credential setup, safe status, and deletion | M2-002, D113 | Fully integrated | Dedicated same-origin request; credential never enters calculation requests, browser storage, logs, artifacts, or reports. |
| Exact OpenFIGI plus Tiingo common-stock resolution and pinned system SPY | M2-002, D111, D159--D160 | Fully integrated | Review-resolved-listings step and stage/category-specific safe failures are live. |
| Fresh Tiingo EOD acquisition, finalized-session selection, canonical snapshot, and no provider mixing | M2-003--M2-004 | Fully integrated | Production Run fetches one exact 1,301-session user/SPY scope and seals it before calculation. |
| Eligible stale-cache offer, exact D114 consent/expiry, and stale-result labeling | M2-003, D114 | Fully integrated | Production retains only an exact eligible acquisition snapshot, first attempts fresh prices, offers only after a matching retryable price failure, rechecks consent expiry, and carries `STALE_CACHE_WITH_CONSENT` into calculation identity and result lineage. |
| Workflow status/events, visible progress, cancellation, failed/cancelled retry, refresh/reload | M2-005--M2-008 | Fully integrated | Creation returns an active process-local workflow, browser polling exposes progress, cooperative cancellation prevents later publication, and exact failed/cancelled lineage supports retry. |
| Partial result for 750--1,249 aligned returns and unavailable 10D pair | M2/M4 D158 | Fully integrated | Exact V1 partial dashboard, warning, reason, and no-success-headline behavior are exercised. |
| Loopback Host/Origin/CSRF/CSP/body/route limits and bundled browser assets | M2-007--M2-008, D115--D116 | Fully integrated | Existing adversarial API and browser suites remain authoritative; production binds only `127.0.0.1`. |
| Delta-normal, HS, deterministic FHS, analytical delta-t, and normal-MC validation | M3, M4 | Fully integrated for current risk | Current M4 calculation executes the complete accepted method matrix; no model is selected by the browser. |
| Current 1D VaR 95/97.5/99, ES 97.5/99; 10D FHS/direct-HS VaR and ES; raw/public sign and tail conventions | M3, M4, D120--D122 | Fully integrated | M5 result and dashboard model/horizon comparison resolve every applicable stored cell and explicit unavailable state. |
| Volatility, drawdown, SPY beta/correlation, concentration/effective holdings, diversification, contributions, tails, dispersion | M5-001--M5-004 | Fully integrated | Overview/comparison/drivers sections project reconciled M5 cells; sector remains explicitly unavailable. |
| Data freshness, quality flags/exclusions, capability state, warnings, methods, limitations, and exact lineage | M5-005 | Fully integrated | Data/methodology/lineage section uses sealed source locators; retain provider-current reconstruction and static-weight limitations. |
| Responsive accessible six-section retail dashboard and exact-attempt states | M5-006 | Fully integrated | Existing keyboard/screen-reader/contrast/reflow/reduced-motion tests cover the component; final gate repeats the real journey. |
| Deterministic self-contained offline HTML report from the exact sealed result | M5-007, M6-008 | Fully integrated | Browser button creates an exact joined report attempt and attachment path. The live gate journey validated the attachment status, source IDs, complete-origin evidence, freshness, and retained limitations. |
| Complete inclusive multi-origin protocol and daily refit graph | M6-001--M6-002 | Fully integrated | The production composition schedules all 41 eligible origins from the exact 1,301-session source; every origin fits only its own preceding 1,250 returns and retains the accepted forecast-child graph. |
| Separate 1D action-aware HPL and overlapping 10D total-return realization ledgers | M6-003 | Fully integrated | Production creates all 41 one-session and all 41 ten-session realization children and preserves their separate horizon semantics and identities. |
| One-session exceptions, calibration intervals/screens, severity, proper scores, paired comparisons, rolling 60/250 views | M6-004 | Fully integrated | The full schedule populates the accepted evaluation. The dashboard presents stored results and explicit `NOT_APPLICABLE`/`NOT_AVAILABLE` states where 41 origins cannot meet the accepted inferential or rolling-window minima. |
| Ex-ante SPY volatility regimes | M6-004, D152 | Fully integrated | Provider-current reconstruction truthfully projects sealed `REGIME_REFERENCE_DATA_UNAVAILABLE`; strict archived-vintage regime computation remains an internal evidence mode and no regime is fabricated. |
| Ten-session complete/inferential counts, segmented overlap-aware evidence, paired FHS/direct-HS results, ten immutable cohorts, evidence tier | M6-005 | Fully integrated | The dashboard presents 41 complete origins and all 40 method/confidence cohort rows. D162 exposes each stored confidence level so the four 41-origin scopes are unambiguous; the accepted tier remains `NOT_ENOUGH_EVIDENCE`. |
| Holdout lifecycle, promotion assessment, human governance record, primary-model decision | M6-006 | Intentionally internal | Product runtime must never promote. Do not add these controls or tokens to the retail dashboard. |
| V2 persistence graph, seals, exact compatibility dispatch, tamper rejection | M6-007 | Intentionally internal | Required beneath public reads; users see only exact IDs/lineage and safe failure states. |
| Joined current-risk/backtest V2 dashboard with nine evidence blocks | M6-008 | Fully integrated | Production binds the exact independently sealed M5 current-risk and full M6 evidence packages; all nine blocks are rendered without browser statistical math. |
| Joined reviewer report with both source identities and reconciled backtest tables | M6-008 | Fully integrated | The live report binds the exact current-risk calculation and backtest attempt and reproduces the complete-origin, freshness, warning, limitation, and lineage evidence. |

## Bounded gap work and execution order

### FIG-001 -- full M6 walk-forward composition

Replace only D156's composition. Keep the provider request at the existing 1,301
eligible-session window. For a complete consecutive response, schedule every origin
that has exactly 1,250 prior aligned returns plus realized next- and tenth-session
targets. This produces 41 contiguous origins, indices `0..40`, 246 forecast children,
82 realization children, complete observation ledgers, all ten cohorts, and the exact
existing M6 evaluation/evidence/persistence/join/report graph.

Every origin refits the accepted four model families from its own trailing window.
Normal MC remains current-risk validation only and is not a backtest candidate. No
forecast uses a price, return, action, benchmark value, or target realization after its
origin cutoff. The reconstructed/current-provider mode and static-target-weight label
remain visible and promotion-ineligible. At 41 complete origins, inference and rolling
60/250 views remain truthfully unavailable or descriptive; the sample counts, scores,
exceptions, cohorts, and `NOT_ENOUGH_EVIDENCE` interpretation are still real results.

### FIG-002 -- production workflow lifecycle

Run the long calculation behind the existing workflow resource so creation returns an
active exact workflow, events/progress become observable, cancellation stops before a
later calculation stage or origin, terminal failures remain retryable by exact workflow
identity, and refresh/reload reads process-local state. Preserve all resource paths,
request schemas, financial schemas, and one-workflow/one-result identity rules. D163's
nullable safe terminal-failure member is the sole workflow-response correction.

### FIG-003 -- stale-cache composition

Retain the latest exact complete sealed acquisition for the same process-local security
scope. After a matching failed fresh price acquisition, invoke the existing D114
candidate validator and pause at the existing consent state. Resume only after exact,
unexpired consent and label all downstream freshness cells `STALE_CACHE_WITH_CONSENT`.
Resolution/authentication failures that cannot establish the exact acquisition scope do
not receive a stale offer. For the same immutable resolved intent only, reuse the exact
cached pinned-SPY resolution record to construct the matching fresh price request; this
does not reuse price content and exists solely to preserve D114's exact security scope.
Restarting the process or changing the intent clears that eligibility. The consented
freshness state must enter both calculation identity and the retail-result context.

### FIG-004 -- joined retail surface and report verification

Require the dashboard/report to show the complete applicable current-risk metrics,
model/horizon comparisons, walk-forward schedule and sample counts, exceptions,
calibration/scores, rolling/regime availability, ten-session cohorts/tier, failure and
exclusion counts, data quality, source lineage, limitations, and supported report
download. No financial or statistical calculation moves into API, presentation,
browser, or reporting code.

## Implemented integration evidence

- **FIG-001:** production now executes the accepted M6 graph over indices `0..40`,
  with 246 forecast children, 82 horizon-specific realization children, and exact
  per-origin 1,250-return trailing windows. Focused schedule/cache/evaluator tests
  passed 19/19, including explicit post-origin-data exclusion. The complete synthetic
  HTTP journey, joined projection, four method/confidence cohort scopes, and report
  passed in 1,463.62 seconds.
- **FIG-002:** workflow creation is asynchronous, terminal updates are published under
  the exact workflow ID, and the browser polls automatically. D163 serializes complete
  sealed-package registration with successful terminal publication against
  cancellation, so either cancellation wins with no package/child reference or
  completion wins and later cancellation is rejected. The non-secret workflow-ID
  fragment restores active polling and exact stale consent across reload. Typed
  background failures retain safe category, provider stage, remediation, and
  retryability. The forced race, production HTTP failure, 19 component/error tests,
  and six focused Chromium/Firefox/WebKit cases pass.
- **FIG-003:** the exact same-intent acquisition cache, fresh-failure offer, D114
  candidate/consent expiry checks, consented resume, and freshness identity are
  exercised with synthetic providers. Authentication, resolution, scope mismatch,
  restart, corruption, and ineligible failures remain fail-closed.
- **FIG-004:** the live 2026-08-17 browser journey used qualified OS credential custody
  without reading or displaying the credential, resolved `$1,000 / AAPL / 100%` as
  Apple Inc. / `OPENFIGI:BBG000B9XRY4` / NASDAQ / USD through real OpenFIGI and Tiingo,
  and completed workflow `WORKFLOW-85158d84-fe86-423b-8cbd-e83973af75c6`. The browser
  automatically opened sealed backtest attempt
  `85ba1f93-8637-48ca-9228-9487bf00d062`, showing `FRESH_PROVIDER`, seven model/horizon
  rows, eight overview metrics, 41 complete origins, zero short-segment exclusions,
  and 40 cohort rows whose four method/confidence scopes each reconcile to 41 origins.
  Exact unavailable states and `RECONSTRUCTED_RESEARCH_NOT_PROMOTION_ELIGIBLE` remained
  visible. Report attempt `3d1245cf-37e4-4ec6-8de4-6841e5dc632c` returned the hardened
  94,459-byte HTML attachment and reconciled the exact current-risk calculation and
  backtest attempt. Local joined-report rendering took roughly ten minutes and remains
  a disclosed responsiveness limitation, not missing evidence or a passed release gate.
- **Full-suite discipline:** the one repository-wide Python run completed 1,278 passes,
  one intentional skip, 87% coverage, and two failures. Both failures were isolated to
  an instrumented test timeout and stale built-asset hashes; the timeout bound and exact
  asset expectations were corrected, and the affected journey/asset tests pass. The
  production cohort review then exposed the missing confidence label; D162 corrected
  that public projection and all affected Python/frontend checks pass. The frontend
  type, lint, 48-test component, and production-build gates pass. The single loaded
  27-case Playwright run passed 24 and timed out three cases under host contention;
  each affected case then passed 3/3 across Chromium, Firefox, and WebKit in focused
  reruns. No second repository-wide suite was run, as required by the milestone policy.

The first independent read-only audit returned **FAIL** with one High and two Medium
findings: late cancellation/result publication was non-atomic, reload could strand an
active or stale-consent workflow, and asynchronous provider failures lost safe D160
details. D163 records and implements the smallest remedies. Their affected focused
tests pass, and the required focused independent re-audit returned **PASS WITH
LIMITATIONS** with no remaining findings across atomic cancellation/completion, reload
recovery, safe asynchronous failure projection, stale-offer retryability, and
first-unreleased V1 compatibility/security.

The retained limitations are explicit: milestone policy forbids a second full suite
after focused remedies; the provider-failure branch is proven synthetically rather
than by deliberately inducing a live failure; recovery is intentionally process-local
and cannot survive an application restart; and external CI/platform, provider/legal,
authenticated-containment, version/tag, publication, and certification evidence is not
created by this gate. None is represented as passed.

## Verification and closure criteria

The gate closes only when all of the following evidence exists:

1. focused deterministic tests prove the 41-origin schedule, exact 1,250-row trailing
   fit windows, immutable indices/cohorts, horizon-specific targets, and exclusion of
   all post-origin economic observations;
2. focused HTTP/browser tests prove active progress, cancellation/retry, stale consent,
   full joined dashboard content, exact report download, secret scrubbing, and no
   browser financial math;
3. the full project suite runs exactly once after all gap implementation is complete;
4. a restarted production app completes a real AAPL/OpenFIGI/Tiingo browser journey
   from credential entry through the full multi-origin dashboard and report without
   exposing the credential;
5. one independent read-only audit returns no unresolved material finding across
   financial semantics, no-look-ahead, provider/cache/credential security, public API,
   joined presentation/reporting, and the supplied evidence; and
6. one clearly identified pre-M7 integration checkpoint leaves a clean worktree. The
   checkpoint is not itself Release 1 certification and passes no external gate.

All six criteria are satisfied. The one pre-M7 integration checkpoint containing this
closure record leaves the gate's audited implementation recoverable; its exact hash is
reported after Git creates it. This checkpoint is not Release 1 certification and
passes no external gate.

The accepted M7 foundation is reactivated from that checkpoint at its earliest
incomplete item. External CI/platform, provider/legal, authenticated-containment,
version/tag, publication, and certification states remain blocked until their own
exact evidence is actually present.
