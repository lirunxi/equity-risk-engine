# Development Workflow

## Current implementation-control overlay

DR-09/D087–D107 and ADR-0005–ADR-0007 are the **accepted** Release 1 replacement as of
2026-08-08. The owner confirmed candidate design baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` on that date, and the separate closure
commit `4c5e47693f6482d781bb1bbb23886044d5606b65` closed the design-finalization gate
and Phase 0. The [pre-M1 dependency qualification](pre-m1-dependency-qualification.md)
is **PASS**: technical checks passed and the mandatory independent read-only audit
returned PASS with no findings. Qualification commit
`15c96cc4388564868fe15abee900616dc870b490` is the development baseline. M1-001 is
the completed first bounded item; implementation and local tests pass. Owner-accepted D108
fixes its calendar construction domain and identity after the first audit exposed
clock-relative provider defaults. Documentation synchronization is complete, and the
focused independent re-audit returned PASS WITH LIMITATIONS with no findings; pinned
CI owns the disclosed wider runtime matrix. M1-001 is complete. M1-002's first-audit
findings are corrected; its 25 focused/64 full tests, synchronized documents, local
gates, and focused re-audit pass with no findings. M1-002 implementation and audit are
complete; checkpoint commit `49115104898abb2258b9badb02cda79b0528d42e` records the
package, and M1-003 has not started. DR-01–DR-07 remain
historical accepted records; D076/D080–D083
are withdrawn/superseded, and only D077–D079/D084–D086 remain proposed post-Release-1.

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

## Work-item lifecycle inside an open milestone

1. **Ready** — decision-complete, accepted criteria, dependencies available.
2. **In progress** — one owner, bounded write scope.
3. **Focused verification** — implementation finished; item-specific tests and artifact
   inspection pass.
4. **Locally complete** — the item waits inside the open milestone; there is no item-
   level full suite, independent audit, documentation pass, or checkpoint.

For a proposed package, `Ready` means ready for design disposition and documentation
verification, not ready for application implementation. A proposed backlog item cannot
enter implementation `In progress` merely because its interface is described.

## Per-item implementation loop

1. Establish current behavior.
2. Make one coherent change.
3. Run the smallest discriminating test.
4. Inspect the behavior or artifact.
5. Fix the item until its focused tests pass.
6. Move to the next accepted item in the milestone.

## Milestone close

After every item in the milestone is locally complete:

1. run the full project suite exactly once;
2. obtain exactly one independent read-only audit of the entire milestone;
3. for every audit finding, choose and automatically accept the smallest compliant
   solution under D110, implement it, and rerun affected focused tests;
4. record and automatically accept any required decision/ADR or directly affected
   design update, and run a focused re-audit automatically if higher-level policy
   requires one;
5. record automatic milestone acceptance and create exactly one milestone checkpoint
   commit; and
6. immediately begin the next accepted milestone without asking for approval.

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

Do not create item-level checkpoint commits. The accepted checkpoint is the single
milestone checkpoint created after the full suite and milestone audit.

Examples:

```text
Define immutable portfolio snapshot schema
Add exact cash-equity scenario valuation
Prevent future observations in rolling return queries
```

## Review requirements

Exactly one independent read-only audit is required for the completed milestone, not
for each item. Ordinary implementation findings are fixed and affected focused tests
rerun without a routine second full suite. The Main Agent's proposed remedy is deemed
accepted under D110; record any change-controlled resolution before applying it. If
higher-level policy requires a focused re-audit after the fix, run it automatically
without asking the owner.

## Documentation rule

Routine implementation and milestone progress does not update documentation. If final
code intentionally differs from accepted design, update only the directly affected
authoritative design or decision record so it matches the code before the milestone
audit. Do not perform a broad impact scan or synchronize README, trackers, status prose,
configuration examples, the index, or the derived offline HTML. Change-controlled
differences first require the applicable recorded decision or ADR, which the Main Agent
may accept under D110 without separate owner approval.

## Dependency policy

Add a dependency only when:

- the capability is not safely economical to maintain locally;
- the library is actively maintained and appropriately licensed;
- its behavior can be wrapped and tested;
- version bounds are recorded;
- an ADR is created for material statistical or storage dependencies.

Accepted Release 1 uses `uv`, one universal `uv.lock`, and the bounded responsibilities
in ADR-0003. The qualified baseline pins `uv` 0.12.1, resolution cutoff
`2026-08-02T00:00:00Z`, CPython 3.11–3.14, Node 24.18.1, npm 11.16.0, Playwright
1.62.1, one `uv.lock`, and one `package-lock.json`. Before any M1 application code:

1. qualify exact versions/bounds, licenses, maintenance, required wheels, Node/browser
   builds, install-script policy, vulnerability state, and deterministic locks;
2. prove wheel-only materialization for all eight Python platform/version cells and
   native imports, dependency checks, and baseline tests for each available target;
3. verify that pinned CI enforces the macOS arm64/Linux x86_64 matrix and record that
   Linux native execution was not locally available;
4. obtain the independent qualification audit and fix any material finding;
5. preserve the exact audited package in a dedicated clean qualification commit; and
6. record the qualification/lock identity in code-source and numerical-execution
   lineage when those application contracts are implemented.

ADR-0003's pre-M1 activation criterion is supported-cell resolution and installation,
which the eight wheel-only materializations satisfy. A successful pinned Linux native
run is mandatory before claiming Linux behavioral, statistical, performance, or
release evidence, but is not a blocker to dependency-manifest qualification.

The design gate is closed and formal pre-M1 dependency qualification is **PASS**.
The qualification package itself contains no application code, executable public
schema, or application test. M1-001 began only from that dedicated qualification
commit and adds no executable public schema or later runtime behavior. M1-002 follows
its recorded checkpoint and adds only internal vocabulary/status policy and tests; its
boundary likewise creates no executable public schema. The M1-002 audit passes, and
checkpoint commit `49115104898abb2258b9badb02cda79b0528d42e` records the package.
M1-003 is next and may begin only from its decision-complete plan and smallest
discriminating tests. The D108 calendar correction remains inside M1-001.

Under accepted DR-09, ADR-0003 qualification must also cover the Python loopback/API
stack, browser build/runtime stack, accessibility/browser-test tooling, licenses,
supported Node/browser versions, deterministic build inputs, supply-chain scanning,
and exact locks. Accepted ADR-0005 selects React/TypeScript and FastAPI/Python at the
architecture level. The formally qualified exact versions are recorded in the
qualification record and preserved by its dedicated commit.

Every later dependency, lock, cutoff, browser build, package-manager policy, install-
script allowance, security override, platform, or pinned-action update opens a new
bounded qualification change. Regenerate affected locks/inventories, rerun the affected
matrix, review vulnerability/license deltas, obtain the required audit, and preserve
the evidence. If the update fails, restore the last formally qualified package as a
whole; never silently substitute a dependency, wheel, browser, platform, numerical
build, or fallback. Material failures or semantic changes require the applicable ADR
or execution-profile update before implementation.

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

After the pre-M1 qualification's independent audit and dedicated qualification commit
pass for confirmed baseline `b4aed678ebe3ca518fb6676eb991702894fe9047` and gate-
closure commit `4c5e47693f6482d781bb1bbb23886044d5606b65`, follow this accepted order, one
bounded accepted item at a time:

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
