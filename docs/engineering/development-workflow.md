# Development Workflow

## Current implementation-control overlay

DR-09/D087–D107 and ADR-0005–ADR-0007 are the **accepted** Release 1 replacement as of
2026-08-08. The owner confirmed candidate design baseline
`b4aed678ebe3ca518fb6676eb991702894fe9047` on that date, and the separate closure
commit `4c5e47693f6482d781bb1bbb23886044d5606b65` closed the design-finalization gate
and Phase 0. The [pre-M1 dependency qualification](pre-m1-dependency-qualification.md)
is **PASS**: technical checks passed and the mandatory independent read-only audit
returned PASS with no findings. Qualification commit
`15c96cc4388564868fe15abee900616dc870b490` is the development baseline. Milestone 1's
ten contract-spine items, full suite, independent milestone audit, and checkpoint
`21af7d994e0389d474bd21df0adaeb8d6b586901` pass. All eight M2 items are locally
complete under D109/D110: D115's strict loopback HTTP boundary and D116's accessible
browser input workflow are executable locally. The M2 full suite and independent audit
pass, and checkpoint `744a07da5a9cd517a829c8a125eaf734d70e842d` records the
package. The M3 D112 foundation is READY under owner-accepted D118/ADR-0010 and
activates at its dedicated gate checkpoint; no market model, risk calculation, or
backtest exists before that checkpoint.
DR-01–DR-07 remain
historical accepted records; D076/D080–D083
are withdrawn/superseded, and only D077–D079/D084–D086 remain proposed post-Release-1.

D117/[ADR-0009](../adr/0009-analytical-delta-t.md) is the accepted model amendment for
future implementation: Student-t semantic major 2 uses deterministic analytical
delta-t with analytical Euler contributions, not Student-t Monte Carlo.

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

## Milestone Foundation Entry Gate

This permanent gate applies before the first item of every future milestone. D112
created the gate; D123 preserves it and supersedes D112's former individual-owner-
disposition requirement. The next milestone and every milestone after it use this
gate.

1. Confirm that the predecessor milestone's required full suite, independent audit,
   and checkpoint are complete.
2. Read and synthesize every relevant accepted source: `AGENTS.md`, roadmap, backlog,
   definition documents, architecture contracts, ADRs, decision records, this workflow,
   testing strategy, quality gates, completed predecessor interfaces, current code, and
   tests. Resolve current behavior from code and tests rather than status prose.
3. Create `docs/planning/milestone-NN-<descriptive-slug>.md` as the detailed milestone
   foundation.
4. Include all of the following in the foundation:
   - objective and intended outcome;
   - authoritative source and decision mapping;
   - scope and non-goals;
   - predecessor dependencies and exact entry evidence;
   - numbered implementation items and execution order;
   - module ownership and interface boundaries;
   - financial, data, identity, lineage, security, and failure conventions;
   - focused verification for every item;
   - milestone-level full-suite, audit, and checkpoint criteria; and
   - risks, assumptions, classified uncertainties, and residual limitations.
5. Classify every uncertainty. For a non-material implementation detail that does not
   alter an accepted financial convention, public interface/schema, architecture
   boundary, security/privacy control, supported instrument/currency, provider policy,
   backtesting target, model promotion or fallback policy, material dependencies, data
   source or corporate-action treatment, storage contract, or release threshold,
   select the safest established industry practice, record the choice and rationale in
   the foundation, and proceed. A genuine conflict or missing decision affecting any
   of those change-controlled areas is resolved by the Main Agent under D123. Record
   the smallest safe deterministic resolution in only the directly affected
   authoritative source before implementation. Do not disguise a material design
   decision as an implementation detail.
6. Update the authoritative compact index in `docs/planning/backlog.md` with the
   milestone, foundation link, entry status, and numbered items. Each item records only
   its outcome, dependencies, focused verification, and foundation link; detailed
   instructions remain in the foundation.
7. If the foundation faithfully consolidates accepted design, including any material
   conflict resolved and recorded under D123, mark its entry status ready. It is the
   active execution baseline, so begin the first bounded item without requesting a
   separate foundation approval.

Do not perform routine per-item foundation or backlog status updates. At milestone
closure, record in the backlog only the final milestone outcome, audit result, and
checkpoint. The next milestone may not begin implementation until its own gate passes.

During an open milestone, do not repeat repository-wide source discovery. Use the
foundation and its mapped sources unless code, tests, or audit evidence reveals a
genuine inconsistency. For the milestone prospectively exempted from D112, its existing
accepted plans and mapped sources are the equivalent bounded working set. A targeted
read needed to resolve a concrete implementation question is not repository-wide
rediscovery.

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
3. for every audit finding, choose and apply the smallest safe compliant solution under
   D123, record any material decision only in the directly affected authoritative
   source, implement it, and rerun affected focused tests;
4. run a focused re-audit only when higher-level policy requires one;
5. record automatic milestone acceptance and create exactly one milestone checkpoint
   commit; and
6. immediately perform the next milestone's Foundation Entry Gate and, if it passes,
   begin its first bounded item without asking for approval.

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
for each item. Material findings are fixed and affected focused tests rerun without a
routine second full suite. Under D123 the Main Agent's smallest safe compliant remedy,
including a change-controlled remedy, is deemed accepted and is recorded only in the
directly affected authoritative source. If higher-level policy requires a focused
re-audit after a fix, run it automatically.

## Documentation rule

Routine implementation and milestone progress does not update documentation. If final
code intentionally differs from accepted design, update only the directly affected
authoritative design or decision record so it matches the code before the milestone
audit. Do not perform a broad impact scan or synchronize README, trackers, status prose,
configuration examples, or the index. A change-controlled difference is selected and
recorded under D123 before implementation. Refresh the derived offline HTML only at
milestone completion and only when the accepted design materially changed during that
milestone. Creating a future milestone foundation and its compact backlog entry is a
required gate record, not a routine implementation-status update.

## Decision authority and reporting

D123 delegates every in-scope Release 1 project decision to the Main Agent and
supersedes conflicting individual-owner-approval requirements in earlier decisions or
guidance. The Main Agent proceeds automatically through bounded items and milestones.
It pauses only for credentials or secrets, destructive or irreversible operations,
external publication, material spending, legal authorization, expansion beyond
accepted Release 1 scope, platform-level permission, or a direct contradiction with no
conservative in-scope resolution.

Component reports contain only: component and outcome; focused verification; material
decision, if any; remaining blocker, if any; and next component. Milestone reports
contain only: milestone outcome; full-suite and audit result; checkpoint commit;
material limitations; and next milestone.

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
schema, or application test. M1 began only from that dedicated qualification commit
and is now complete at checkpoint `21af7d994e0389d474bd21df0adaeb8d6b586901`.
All eight M2 items are complete without item commits under D109; D115 activates the
strict loopback workflow/API boundary and D116 activates its accessible bundled browser
input flow. The one milestone-close suite and independent audit pass; checkpoint
`744a07da5a9cd517a829c8a125eaf734d70e842d` records the package. The M3
foundation is READY under owner-accepted D118/ADR-0010 and begins after its dedicated
gate-closure checkpoint.
The D108 calendar correction remains inside M1-001.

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

- only `acquisition` may reach the exact allowlisted OpenFIGI/Tiingo TLS endpoints;
- D111 resolution requires both OpenFIGI identity/taxonomy and Tiingo
  catalog/metadata agreement for ordinary common stocks; Tiingo alone supplies
  price/action data, user ETFs/ETPs fail, and SPY is system-only;
- a fresh acquisition is separately identified and sealed before calculation;
- calculation, backtesting, dashboard-result reads, and report rendering consume
  compatible sealed artifacts with network access disabled;
- `TIINGO_CREDENTIAL_CUSTODY_V1` keeps tokens in a consented qualified OS credential
  store, explicit session memory, or the disabled-by-default development source
  `EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN`; status is secret-free and unverified, and
  tokens never enter ordinary browser requests, URLs, logs, hashes, artifacts, or
  reports;
- the service binds only to loopback and enforces Host/Origin, anti-CSRF, CSP,
  response/input bounds, redirect-host rejection, and no telemetry/CDN/browser
  persistence;
- provider fixtures are synthetic or deliberately redistributable and source-specific licensing/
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
4. deterministic 1D/10D FHS and analytical delta-t;
5. complete sealed-result retail dashboard;
6. one-session and separate overlap-aware ten-session backtesting;
7. compatibility, accessibility, security/privacy/licensing, performance, audit, and
   release hardening.

Do not start market-model code before the accepted portfolio/security/session/vintage/
horizon/sealed-interface spine and the acquisition/valuation vertical slice are
verified.
