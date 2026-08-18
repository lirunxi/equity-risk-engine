# Milestone 7: Hardening and Release 1

## Status and Foundation Entry Gate

- Foundation status: **LOCAL HARDENING VERIFIED; RELEASE 1 CLOSURE BLOCKED**
- Prepared: 2026-08-14
- Predecessor checkpoint: `f1fc3545db14b953448dca9079a94a541302d9ea`
- Predecessor outcome: M6-001–M6-008 complete; the one M6 full suite, affected
  post-audit verification, and final independent **PASS WITH LIMITATIONS** audit close
  with no findings; the worktree was clean at the checkpoint.
- Retained predecessor limitations: wider pinned runtime/OS/installed-wheel evidence
  and a managed local offline-reference visual timeout are assigned here. Neither
  hides missing M6 behavior.

## D161 Reactivation and Integration Predecessor

On 2026-08-16 the owner superseded D155 and restored the original Release 1 completion
objective. D155 and the text below remain historical records of the local-MVP pause;
they no longer authorize stopping Release 1 work. D161 requires the
[Release 1 Feature Integration Gap Gate](release-1-feature-integration-gap-gate.md) to
close before any additional M7 work. Its focused no-look-ahead evidence, one full
suite/remedy cycle, real online-data browser/report journey, focused independent
re-audit, and checkpoint now pass, so this foundation is active again at the earliest
incomplete M7 item.

No external provider/legal, CI/platform, authenticated-containment, version/tag,
publication, or certification gate is passed by D161 or by the integration gate.

The single final local campaign passed 1,347 Python tests with one intentionally gated
reference campaign skipped and 86% coverage, 51 frontend unit tests, all static/build
gates, and 33 installed Chromium/Firefox/WebKit tests. The independent M7 audit found
one High full-suite-authority bypass; D168 closed it with 110 affected focused tests,
and the required focused re-audit returned **PASS WITH LIMITATIONS** with no findings.
No second full suite ran. The limitations are release blockers: D166 audit authority,
D168 qualified-runner collection/invocation authority, supported matrix, provider/legal,
containment, exact version/tag, publication, and certification evidence. Therefore no
M7 checkpoint or Release 1 certification is recorded.

## Historical D155 Local MVP / Pre-release Disposition

The active goal is now a personal, local MVP rather than a formally certified
Release 1. Completed M6 checkpoint
`f1fc3545db14b953448dca9079a94a541302d9ea` is the MVP feature baseline. Existing
coherent M7 hardening is preserved, but M7 certification expansion stops here: no new
evidence parsers, trust framework, or release architecture will be added.

This disposition does not weaken or mark any release gate passed. The one M7 full
suite already executed reported 1,242 passed and one skipped Python test; frontend
type/lint/unit/build checks reported 40 tests and the three-engine browser run reported
27 tests. The mandatory milestone audit and focused re-audit did **not** accept M7.
The remaining High finding is that required release-readiness evidence can still be
self-declared or bound to semantically unrelated artifacts instead of being proven by
closed artifact-specific parsing; this includes full-suite counts and audit-package
content/path semantics. That finding is **DEFERRED, NOT PASSED**.

The focused re-audit also reported a Medium process-containment forgery path. The
mutable private authority flag was removed and 36 focused tests passed, but D155
prohibits another audit; formal audit closure of that finding is therefore also
**DEFERRED, NOT PASSED**, not inferred from the local remedy.

The following gates are also **DEFERRED, NOT PASSED**:

- the complete CPython 3.11–3.14 macOS-arm64/Linux-x86_64 installed-wheel CI matrix;
- an exact non-`0.x` release-candidate version, source commit, and matching Git tag;
- live-provider qualification and provider/licensing/legal authority;
- an authenticated external process-containment authority;
- the final qualified benchmark/reference-evidence campaign and artifact-semantic
  release bundle/audit package;
- an independent M7 audit recommendation of PASS; and
- tag, wheel, sdist, evidence-bundle, or other external publication.

This historical disposition was superseded by D161. Its negative evidence and deferred
gate states remain valid until replaced by actual evidence; its stop-work instruction
does not.

The entry review synthesized `AGENTS.md`, roadmap/backlog, Release 1 definitions,
architecture contracts, ADRs and decision records, release/workflow/testing/quality
documents, the M6 checkpoint interfaces, current source, schemas, tests, manifests,
locks, and CI. Accepted financial, provider, security, performance, and release
thresholds agree. The review found a protected release-manifest self-cycle and missing
executable compatibility/migration/retention contracts. D154/ADR-0015 resolves those
gaps conservatively without changing financial behavior or weakening a gate.

The D161 predecessor gate is closed, so this foundation is the active execution
baseline. Its remaining work and every external gate remain not passed until their
exact required evidence exists.

## Objective and Intended Outcome

M7 turns the complete Release 1 application into an independently reproducible,
security-reviewed, compatibility-proven release candidate. It delivers:

1. complete executable schema/format compatibility, migration, retention, and release-
   evidence contracts;
2. reproducible distributions and exact dependency/build/platform evidence;
3. provider/license/credential, loopback API, privacy, accessibility, and offline-
   calculation security evidence;
4. one canonical statistical and worker-determinism evidence package for every Release
   1 method;
5. exact `RETAIL_PERFORMANCE_BUDGET_V1` measurements;
6. complete one-/ten-session walk-forward evidence and one reconciled reference report;
7. an immutable, shareable, checksum-validated release bundle; and
8. clean reproduction, rollback/hotfix drills, independent audit, and a truthful D123
   release-readiness disposition.

No step changes the portfolio, return, P&L, VaR/ES, model, backtest, provider,
instrument, currency, API, or dashboard financial conventions.

## Authoritative Source and Decision Mapping

| Area | Normative sources | M7 application |
|---|---|---|
| Governance/cadence | `AGENTS.md`; [workflow](../engineering/development-workflow.md); [quality gates](../engineering/quality-gates.md); [Codex playbook](../engineering/codex-playbook.md) | D112/D123; one milestone suite/audit/checkpoint |
| Release objective/scope | [charter](../definition/project-charter.md); [scope](../definition/scope.md); [roadmap](roadmap.md); [backlog](backlog.md); [acceptance](../definition/acceptance-criteria.md) | Release 1 only; no scope expansion |
| Financial/model truth | [conventions](../definition/conventions-and-glossary.md); [P&L policy](../definition/pnl-and-backtesting-policy.md); model/result contracts; ADR-0007/0009/0010/0012 | Reuse and verify; no recalculation by release tooling |
| Artifacts/compatibility | [result contract](../architecture/result-contract.md); [repository map](../architecture/repository-map.md); ADR-0002/0011/0013/0014 | D154 registry, pure dispatch, no manufactured migration, no pruning |
| Dependencies/build | [ADR-0003](../adr/0003-numerical-runtime-and-dependencies.md); [qualification](../engineering/pre-m1-dependency-qualification.md); manifests/locks; CI | exact existing pins; wheel/sdist/install/matrix/SBOM/license/security evidence |
| Provider/security | ADR-0005/0008; D111/D113/D114; [system architecture](../architecture/system-architecture.md); [DR-09](design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md) | synthetic contract/custody evidence; live credential/legal gates remain explicit |
| Backtest/governance | DR-06/DR-09; ADR-0014; M6 code/tests/checkpoint | complete terminal 1D/10D sources; no automatic promotion |
| Performance/statistics | [testing strategy](../engineering/testing-strategy.md); [release process](../engineering/release-process.md) | exact deterministic evidence and unchanged budgets |
| Release contract | [ADR-0015](../adr/0015-milestone-7-release-evidence-and-compatibility-contract.md) | **D154 accepted under D123** |

## Entry Evidence and Current Repository State

- Git `HEAD` is the exact M6 checkpoint
  `f1fc3545db14b953448dca9079a94a541302d9ea`; no remote or release tag is configured.
- Python metadata remains `0.0.0`, supported standard GIL CPython is `>=3.11,<3.15`,
  and exact `uv`/universal-lock qualification is retained.
- Node metadata remains `0.0.0`; exact Node 24.18.1, npm 11.16.0, package lock, and
  Playwright engines are retained. The runtimes are available through the qualified
  workspace toolchain, not the default shell path.
- Pinned CI already covers macOS arm64 and Linux x86_64 across Python 3.11–3.14 plus a
  Linux Node/browser job, but it does not retain release evidence, build/install the
  final wheel, or run all release-only scans/campaigns.
- Thirty-six packaged JSON schemas, cataloged HTML formats, exact v1/v2 family readers,
  in-memory seals, M4 all-model reference machinery, M5 performance/report machinery,
  and M6 complete backtest/joined-report machinery exist.
- There is no release package, release manifest schema, unified registry, migration
  executor, retention classifier, release evidence bundle, or rollback/hotfix drill.
- No real provider credential, live-provider evidence, licensed raw payload, legal
  approval, hosted Linux result, release tag, or distribution exists in the worktree.

## Scope

### In scope

- D154 release manifest/bundle contracts, complete schema/format registry, compatibility
  dispatch, zero-current-migration registry, and no-delete retention classifier;
- exact wheel/sdist construction and installed-package/schema/browser validation;
- qualified dependency, SBOM, license, vulnerability, build, numerical-environment,
  and supported-matrix evidence automation;
- synthetic OpenFIGI/Tiingo/provider/custody/freshness contract evidence, attribution
  and licensing records, repository/evidence scrub, loopback threat model, API/browser
  privacy/accessibility, and end-to-end post-seal network isolation;
- canonical FHS/direct-HS/delta-t/normal-MC, worker-count, lineage, and tolerance
  evidence composition without changing any algorithm;
- exact synthetic 100-position acquisition replay/quota preflight, daily risk,
  dashboard build/read/render/interaction, report, RSS, determinism, and precision
  measurements;
- complete synthetic one-/ten-session backtest evidence and joined V2 reference report;
- immutable bundle assembly/validation, clean reproduction, rollback/hotfix drills,
  final risk/limitations review, independent audit, and D123 disposition; and
- release-readiness automation that fails closed on missing external evidence.

### Non-goals

- any financial/model/backtest/provider/instrument/currency/API contract change;
- live trading, brokerage integration, accounts, remote hosting, telemetry, global or
  intraday assets, options, regulatory capital, or investment advice;
- real credentials, committed licensed/private data, or a live-provider timing claim;
- automatic model promotion or rewriting any accepted artifact;
- inventing a v1-to-v2 migration/backfill;
- deleting/pruning accepted evidence or ordinary sealed attempts;
- relaxing a runtime, statistical, security, accessibility, or performance threshold;
- claiming unavailable Linux/native/provider/legal evidence by simulation; or
- externally publishing a Git tag, wheel, sdist, bundle, or release.

## D154 Executable Baseline

- `RELEASE_EVIDENCE_CONTRACT_V1` and `release-manifest.v1` are internal release-control
  contracts; they do not become financial API output.
- A candidate is release eligible only when exact version/tag/commit/clean-tree,
  component, checksum, matrix, provider/license, security, statistical, performance,
  backtest, report, audit, and limitation evidence all pass.
- Final bundles are create-new and finalized outside the tagged source checkout; a
  reviewed later import cannot change the recorded source tag.
- Every existing schema and cataloged format is registry-covered. Current family
  validators remain the source of content truth.
- Unknown major/mixed generation fails. Higher-minor acceptance is based on registry-
  proven consumed fields/enums, never on an unverified caller assertion.
- Release 1 registers no financial migrations. Unsupported requests create no output.
- Retention is pure and contains no deletion API.
- `0.x` remains until the complete release acceptance gate passes; individual M7 items
  do not imply a version bump, tag, or publication.

## D164–D168 resumed-execution corrections

The preserved implementation is not accepted merely because its focused tests pass.
The resumed review reproduced the prior High evidence-binding bypass: subjectless
canonical check wrappers could make caller facts authoritative. D164 requires a
non-empty exact bundled subject and check-specific semantic parser for every readiness
check, makes scalar facts reconciliation-only, adds the omitted statistical/security/
performance/reference checks, and uses an acyclic pre-audit snapshot. Unsupported or
unauthenticated checks remain false.

The same review found that M7-006 still exercised its historical handwritten one-origin
fixture. D165 replaces that composition with the unchanged D161/M6 production path over
all 41 eligible origins and the D162-qualified joined report. D167 corrects its exact
inventory to 430 reconciled cells: 174 current-risk plus 256 backtest. The earlier 309
combined the legacy partial-current 53-cell projection with the same backtest inventory.
The fixture stays synthetic, shareable, reconstructed-research, and
promotion-ineligible; no M6 formula or financial convention is reimplemented or
changed.

The retained audit package and actual-finding report now have strict owner parsers and
separate subject/check paths, but D166 records that canonical bytes cannot authenticate
their own provenance. Until an exact retained prior-candidate readiness graph and an
independently verified auditor attestation actually exist, both audit checks and the
drill-level audit eligibility remain false. This removes the false-certification path;
it does not mark the audit gate passed or manufacture a new trust service.

The final M7 audit also proved that a caller-selected passing JUnit subset could satisfy
`FULL_SUITE`. D168 requires unique exact JUnit/collection identities plus source,
inventory, command, and digest reconciliation, but keeps the gate false because those
caller-authored bytes do not authenticate the collection or invocation. The retained
audit input must explicitly record the unavailable-authority reason and false semantic/
eligibility states. Exact qualified-runner collection/invocation attestation is a
release blocker, not an inferred local pass.

## Ordered Bounded Work

### M7-001 — Release, compatibility, migration, and retention contract spine

**Outcome.** Implement D154's typed manifest/component/checksum/source identity,
complete schema/format registry, registry-derived compatibility assessment, top-level
pure dispatcher, no-current-migration contract, and retention classifier. Add the
machine-readable release manifest schema. Do not build a distribution, run a release
campaign, write a release bundle, change a package version, or create a tag.

**Ownership/interfaces.** New `equity_risk_engine.release` contracts and narrowly
delegating persistence interfaces; existing financial writers/readers stay unchanged.

**Focused verification.** Golden canonical IDs/payloads; exact 36-schema plus cataloged
format coverage; packaged schema digests; v1/v2 byte/read invariance; mixed/unknown
major/higher-minor field+enum cases; exact dispatch; unsupported migration creates no
target and preserves source bytes; exhaustive retention; closed manifest schema and
eligibility failures.

### M7-002 — Qualified distributions and supported-environment automation

**Outcome.** Extend pinned automation to build the exact sdist/wheel, inspect contents,
install the wheel in a clean locked environment, validate metadata/schema/assets,
record numerical/build/GIL/OS/architecture identities, regenerate Python/Node SBOM,
license and vulnerability evidence, and retain every supported matrix result. Keep all
accepted dependency versions and locks unless an actual security blocker requires a
new D123 decision.

**Dependencies.** M7-001; ADR-0003; existing manifests/locks/CI.

**Focused verification.** Deterministic distribution contents; installed-wheel imports
and schema lookup; metadata/lock mismatch; sdist/wheel hash and prohibited-file scan;
CI contract assertions for 8 Python cells and exact Node/browser job; offline no-CDN
build; generated evidence schema/shareability checks.

### M7-003 — Provider, licensing, security, privacy, and accessibility qualification

**Outcome.** Compose retained release evidence over D111/D113/D114 provider and
credential contracts, attribution/license obligations, secret/private/licensed-data
scrubbing, strict loopback API/browser threat model, sealed-cell reconciliation,
three-engine accessibility/privacy, and complete post-acquisition network isolation.
Real provider evidence is referenced only when separately authorized and never stores
raw data or credentials.

**Dependencies.** M7-001–002; M2/M5/M6 security and browser interfaces.

**Focused verification.** Exact endpoint/TLS/redirect/quota/error/attribution tests;
synthetic credential backend and redaction matrix; freshness/cache attacks; Host/
Origin/CSRF/CSP/size/path/browser-storage tests; repository/bundle token, home-path,
licensed-payload and external-resource scan; network denial for risk, backtest,
dashboard-result read, and report; three-engine axe/keyboard/contrast/reflow/focus/
motion/chart alternatives.

### M7-004 — Canonical model/statistical and worker-determinism evidence

**Outcome.** Compose one versioned evidence package over existing independent
references for deterministic FHS 1D/10D, direct-HS 10D, analytical delta-normal,
analytical delta-t and Euler, weighted tails, normal-MC convergence/precision, and
worker counts 1/2/4. Record fixture/code/lock/profile/command/duration/tolerance/hash and
limitations; do not reimplement financial math.

**Dependencies.** M7-001–002; M3/M4 model/risk/reference interfaces.

**Focused verification.** Known hand/golden values; exact 1,241 block enumeration;
FHS no-RNG proof; direct-HS same-window control; delta-t scale/Euler reconciliation;
normal-MC analytical convergence and semantic streams; complete sealed logical-output
identity for workers 1/2/4; tamper/missing/reference-drift failures.

### M7-005 — Exact `RETAIL_PERFORMANCE_BUDGET_V1` campaign

**Outcome.** Provide one process-observed campaign covering synthetic 100-position
acquisition response replay/canonicalization/validation/sealing, quota preflight,
network-disabled all-model daily risk, dashboard build/read, received-overview render,
ordinary interactions, and joined report. Retain one warm-up plus three cold runs,
25-ms process-tree RSS, required pressure/swap samples, output identities, and raw
measurements.

**Dependencies.** M7-003–004; M4 benchmark; M5/M6 joined experience.

**Focused verification.** Unchanged limits: acquisition 30s/2GiB; impossible allowance
fails before partial work and before 15 minutes; calculation 300s/4GiB; dashboard
build/read 2s/512MiB; overview render 2s; interactions 100ms; report 60s/1GiB;
calculation+report 360s. Prove deterministic outputs, network denial, no escaped worker,
no swap growth/critical pressure/OOM, and exact observer handling under coverage.

### M7-006 — Complete walk-forward and reference-report evidence

**Outcome.** Promote a stable synthetic sealed graph fixture into release-owned code;
produce complete terminal one-session and separate overlap-aware ten-session backtest
evidence, promotion-assessment/governance inputs without runtime promotion, and one
deterministic joined V2 reference report whose every displayed value reconciles to an
exact source cell.

**Dependencies.** M7-003–005; M6 protocol/evidence/join/report contracts.

**Focused verification.** Full schedule/terminal disposition/count/gap/tier/cohort/
bootstrap/Holm reconciliation; holdout and eligibility gates; sealed package graph and
source inventories; report byte identity, reparsing, source-cell values, banners,
availability, escaping, print/browser layout artifacts, no scripts/external resources;
tamper/private/licensed/partial-ineligible failures.

### M7-007 — Immutable release bundle and readiness validation

**Outcome.** Implement create-new staged assembly, canonical final manifest, exact
closed directory/file inventory, checksum finalization, independent read validation,
shareability scrubbing, and a preflight/reproduction command over evidence from
M7-002–006. It must truthfully distinguish complete local readiness from missing tag,
platform, provider/legal, audit, or publication evidence.

**Dependencies.** M7-001–006.

**Focused verification.** Deterministic bundle bytes/IDs; exclusive create and atomic
finalize; tag/commit/clean-tree/lock/distribution/component/audit/limitation checks;
checksum/file-set/path/symlink/special-file/duplicate/mutation attacks; secret/private/
licensed-data exclusions; every ineligible status; reproduction from a clean checkout
fixture; no source-tree self-cycle.

### M7-008 — Reproduction, rollback/hotfix drills, audit, and release disposition

**Outcome.** Run clean-source reproduction; exercise rollback and hotfix plans without
rewriting prior packages/artifacts/evidence; finalize the current risk and limitations
review; run the one milestone full suite and one independent milestone audit; remedy
material findings with affected focused tests; record D123's truthful milestone and
release-readiness outcome; and create the one M7 checkpoint. A local/external tag and
distribution remain separate actions.

**Dependencies.** M7-001–007 and all accepted Release 1 gates.

**Focused verification.** Prior bundle/artifact byte preservation; explicit rollback
version/reason/new identities; hotfix regression/affected-version/new-result behavior;
clean reconstruction hashes; release blocker inventory; no Critical/High finding;
audit package completeness. The milestone closes only if required evidence is present;
otherwise the checkpoint is withheld and the exact D123 pause condition is reported.

## Module and Interface Boundaries

| Module | Owns | Must not own |
|---|---|---|
| `release.contracts` | typed manifest/component/source/audit/limitation eligibility | financial calculations, Git mutation, filesystem publication |
| `release.compatibility` | registry, compatibility, dispatch, migration plan, retention classification | schema mutation, manufactured backfill, artifact deletion |
| `release.qualification` | dependency/build/provider/security/platform evidence records | secrets, raw licensed data, live calls in deterministic tests |
| `release.statistics` | composition of existing reference outputs and tolerances | model/risk formula implementations |
| `release.performance` | process observation and budget disposition | threshold changes, business math |
| `release.reference` | stable synthetic sealed graph and report evidence | user/private data, presentation-side recalculation |
| `release.bundle` | create-new staging/finalization/checksum/read validation | source-tag mutation, overwrites, hidden evidence repair |
| `release.drills` | reproduction/rollback/hotfix plans and immutable proof | operational deletion, silent rollback, old-ID reuse |
| existing financial modules | accepted source calculations and validators | release eligibility policy |
| CI/workflows | supported environment execution and retained results | acceptance by mere job presence |

## Governing Conventions

### Financial and data truth

- VaR remains a positive loss; scenario P&L stays signed internally; ES and Euler
  conventions do not change.
- Frozen-position 1D HPL and separate 10D adjusted-return realization remain the two
  backtest targets; no pooling, square-root scaling, or look-ahead is permitted.
- Release composition validates source outputs and references; it never recomputes or
  repairs a financial value.
- Only synthetic/shareable fixtures and derived evidence enter a bundle. Credentials,
  environment dumps, private portfolios, licensed raw/provider bytes, usernames, home
  paths, device IDs, and serial numbers are forbidden.

### Identity, lineage, and failure

- Every evidence record names code source, lock, fixture/config, environment class,
  command/producer, status, duration, digest, and limitations.
- A sealed result is accepted only by exact attempt ID after checksum/schema/identity
  validation. `PARTIAL`, failed, cancelled, pending, unsealed, or incompatible sources
  cannot satisfy release evidence.
- Missing evidence is an explicit blocker, never a default, waiver, or inferred pass.
- Deterministic seeds/streams and all calculation/attempt lineage remain complete.

### Security and publication

- Provider network access exists only at acquisition; every downstream release path is
  proven network isolated.
- Tests use synthetic credential stores and never read a real token.
- The local application stays on `127.0.0.1` with strict Host/Origin/CSRF/CSP and no
  browser persistence, telemetry, CDN, or service worker.
- Release tooling does not create/push a tag, publish a distribution, contact a real
  provider, or claim legal approval without the separately required authority.

## Verification and Milestone Closure

During M7, each item runs only its smallest discriminating and focused suite. After all
items are locally complete:

1. run the full Python project suite exactly once, including declared release/
   statistical evidence under the qualified local profile;
2. run frontend type/lint/unit/build and the three-engine browser suite once;
3. validate distribution contents, all machine schemas, release bundle/checksums,
   offline HTML when refreshed, and clean-tree/no-generated-artifact state;
4. obtain one independent read-only M7 audit over request, foundation/decisions, final
   diff, suite output, release evidence, benchmark, reference report, and limitations;
5. apply the smallest D123 remedies and affected focused tests, with one focused
   re-audit only when required by a material fix;
6. record automatic milestone/release-readiness acceptance only if no required blocker
   remains; and
7. create exactly one M7 checkpoint commit.

No routine second full suite or second broad audit is allowed.

## Risks, Assumptions, Uncertainties, and Limitations

| ID | Classification | Resolution / gate |
|---|---|---|
| B-M7-01 | **Resolved material conflict** — manifest/source self-cycle | D154: bundle finalized outside tagged checkout; reviewed import is separate |
| B-M7-02 | **Resolved material gap** — no complete compatibility/migration/retention contract | D154 registry, pure dispatch, zero migration, no-delete classifier |
| B-M7-03 | External platform evidence | Native Linux x86_64 and full 3.11–3.14 matrix must come from pinned CI/qualified runners; workflow presence alone is not evidence and cannot be simulated |
| B-M7-04 | Credential/legal pause condition | Synthetic provider/custody evidence proceeds; live-provider and licensing/legal acceptance require separately supplied authority and never store raw data/token |
| B-M7-05 | Publication pause condition | Local/external tag creation and distribution publication remain separate; preflight is truthful but ineligible without the exact tag |
| B-M7-06 | Non-material implementation detail | Use canonical JSON, SHA-256, create-new writes, safe relative POSIX paths, and atomic rename—the established repository patterns |
| B-M7-07 | Non-material implementation detail | Treat `report-html` as validator-owned non-JSON format descriptor; do not invent a JSON schema |
| B-M7-08 | Retained environment limitation | Managed macOS may limit descendant/pressure or offline-reference visual observation; disclose exact unobserved fields and assign wider proof to qualified runners rather than relax thresholds |
| B-M7-09 | Release blocker | Package version remains `0.x` and M7 checkpoint is withheld if required tag/matrix/provider/legal/audit evidence is absent at final disposition |
| B-M7-10 | Release blocker | D166 keeps the audit gate ineligible until an exact prior-candidate readiness archive and authenticated independent-auditor attestation verifier exist; canonical package/report bytes alone are not authority |
| B-M7-11 | Release blocker | D168 keeps `FULL_SUITE` ineligible until a qualified independent runner authenticates the exact source-bound test collection and invocation; local JUnit/count reconciliation alone is not authority |

There is no hidden assumption that an unavailable external gate passed. The foundation
authorizes all safe local engineering now and requires a concise pause report only when
the remaining work genuinely needs credentials, legal authority, external publication,
or a platform capability unavailable to this workspace.
