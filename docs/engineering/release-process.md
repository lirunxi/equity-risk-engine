# Release Process

## Current Release 1 disposition

D161 supersedes D155 and restores the original completion objective. Before this
release process resumes, the Release 1 Feature Integration Gap Gate must prove that all
accepted M1--M6 user-facing capabilities are connected to the production application.
The pre-M7 integration checkpoint is not a release candidate, certification, tag, or
publication. None of the unresolved CI/platform, provider, legal,
containment-authority, audit, version/tag, bundle, or publication gates is passed or
waived by the goal change or integration work.

## Accepted DR-09 release requirements

DR-09/D087–D107 and ADR-0005–ADR-0007 were accepted on 2026-08-08. The requirements
below for provider acquisition, the local API/dashboard, accessibility, deterministic
FHS, direct-HS control, and ten-session evidence are part of Release 1. The owner
confirmed candidate design baseline `b4aed678ebe3ca518fb6676eb991702894fe9047` on
2026-08-08, and separate commit `4c5e47693f6482d781bb1bbb23886044d5606b65`
closed the design-finalization gate and Phase 0. The
[pre-M1 dependency qualification](pre-m1-dependency-qualification.md) is **PASS**:
technical checks passed and its mandatory independent read-only audit returned PASS
with no findings. Qualification commit
`15c96cc4388564868fe15abee900616dc870b490` records that package. M1-001 internal
primitives and tests now exist. Owner-accepted D108 fixes the calendar domain and
identity after the first audit. The correction, synchronized documentation, and
focused independent re-audit pass; the audit returned PASS WITH LIMITATIONS with no
findings and leaves the wider runtime matrix to pinned CI. M1-001 is complete. M1-002
internal vocabulary/status-policy code, deterministic tests, synchronization, and local
gates pass after its first-audit fixes; focused re-audit returned PASS WITH LIMITATIONS
with no findings. Milestone 1 later completed at checkpoint
`21af7d994e0389d474bd21df0adaeb8d6b586901`. All eight M2 items, D115's strict
loopback workflow/API boundary, and D116's accessible bundled browser input flow are
complete. The one M2 full suite and independent audit pass; focused re-audit returned
PASS WITH LIMITATIONS with no remaining findings, and checkpoint
`744a07da5a9cd517a829c8a125eaf734d70e842d` records the package. The M3 D112
foundation is READY under owner-accepted D118/ADR-0010 and begins after its dedicated
gate-closure checkpoint; no M3 release evidence exists yet.

D117/[ADR-0009](../adr/0009-analytical-delta-t.md) amends the Release 1 model package:
Student-t semantic major 2 is analytical delta-t, with deterministic formula/Euler
evidence and no scenario, RNG, replication, or Monte Carlo precision artifact.

## Versioning

Release 1 uses this exact mapping:

| Artifact | Release candidate | Final |
|---|---|---|
| Python package | `1.0.0rcN` | `1.0.0` |
| Git tag | `v1.0.0-rc.N` | `v1.0.0` |

The repository remains `0.x` until Release 1 criteria pass and the Main Agent records
D123 automatic release-milestone acceptance. After Release 1:

- major changes are incompatible public-schema or convention changes;
- minor changes add backward-compatible capability;
- patch changes are backward-compatible corrections.

Changing a physical artifact path/type, schema meaning, reporting technology, benchmark
workload, supported runtime, material dependency, retention rule, or release threshold
requires a decision or ADR plus migration/compatibility evidence.

## Runtime and dependency gate

A release candidate requires:

- standard GIL-enabled CPython within `>=3.11,<3.15`;
- full functional/statistical evidence on macOS arm64 and Linux x86_64 for CPython
  3.11, 3.12, 3.13, and 3.14;
- the exact accepted `uv` version and one committed universal `uv.lock`;
- `uv lock --check`, locked environment synchronization, and release commands executed
  with the lock;
- an exact dependency-lock hash and numerical-library/wheel/build identity in lineage;
- the accepted material-dependency ADR, including versions, bounds, licenses, wheel
  availability, determinism effects, verification, update procedure, and reversal
  cost.

The current pre-M1 candidate uses `uv` 0.12.1, cutoff
`2026-08-02T00:00:00Z`, one `uv.lock`, CPython 3.11–3.14, Node 24.18.1, npm 11.16.0,
one `package-lock.json`, and Playwright 1.62.1. All eight Python platform/version cells
materialized wheel-only; all four macOS arm64 native checks passed. Linux x86_64 native
execution is enforced by pinned CI but was not locally available. Eight-cell wheel-
only resolution/install satisfies the dependency-manifest gate; a successful Linux
native CI run remains mandatory before claiming Linux behavioral, statistical,
performance, or release evidence. These results qualify a candidate toolchain; they do
not replace the functional, semantic, statistical, compatibility, security,
performance, accessibility, and release evidence below.

Under accepted DR-09, the same gate qualifies exact Node/browser build and runtime
support, the React/TypeScript and FastAPI/Python responsibilities, frontend/API/browser
test tooling, deterministic bundled assets, licenses, supply-chain scans, and all
applicable locks. No CDN or runtime dependency download is allowed.

Python prereleases, free-threaded builds, PyPy, GraalPy, Python 3.15, Windows, and
unqualified platforms cannot supply Release 1 acceptance evidence. macOS x86_64 is
best-effort only.

The design gate is closed and formal pre-M1 dependency qualification passes. Exact
dependency selection, license/wheel/build review, Node/browser/tooling checks, lock
creation, vulnerability/signature review, supported-environment checks, and clean
baseline checks are recorded in the qualification record and its dedicated commit.
They do not themselves implement executable public schemas or application behavior.
Application implementation begins only through one selected bounded accepted M1 item.
M1-001 is complete and remains bounded to its primitives/tests; its D108 calendar
correction does not expand that boundary. M1-002 remains bounded to internal typed
vocabulary, pure status policy, fixtures, and tests while final gates/audit run. M1-003
and later work have not started.

MPL and Creative Commons components require notice/obligation review before release.
There are no recorded GPL-family or unknown licenses in the candidate inventories.
The Python `uv` SBOM lacks license fields, so release review must retain regenerated
`pip-licenses` inventories for the exact release lock rather than treating the SBOM as
complete license evidence.

## Release-candidate evidence

A Release 1 package is accepted only from:

- one clean tagged commit;
- one exact dependency lock;
- one frozen configuration and synthetic/shareable fixture set;
- complete quality, functional, statistical, compatibility, and security checks;
- D111 OpenFIGI/Tiingo resolution, exact common-stock/user-SPY rejection, pinned-system-
  SPY isolation, dual-source lineage, provider contract/licensing/credential-secrecy,
  and acquisition-attempt evidence;
- D113 exact credential-backend qualification, consent/session fallback, development-
  source opt-in, safe unverified status, and synthetic-only custody evidence;
- local API, loopback security, browser, sealed-cell reconciliation, and accessibility
  evidence;
- exact deterministic FHS/direct-HS enumeration, analytical delta-t formula/scale/Euler
  evidence, and separate normal-MC stochastic precision evidence;
- one complete walk-forward backtest with terminal dispositions;
- separate complete ten-session overlap-aware evidence with segmented bootstrap,
  immutable-schedule-index sensitivity cohorts, complete/inferential denominators,
  inferential-count evidence tier, and no pooled iid inference;
- one valid reference benchmark;
- one self-contained reconciled reference report;
- one current risk/limitations review;
- one independent audit;
- recorded D123 decisions and Main-Agent acceptance of permitted limitations.

The evidence is immutable and stored as:

```text
release-evidence/
└── v1.0.0-rc.N/
    ├── release-manifest.v1.json
    ├── source-and-lock/
    ├── schema-catalog/
    ├── fixtures/
    ├── quality-gates/
    ├── statistical-evidence/
    ├── provider-and-licensing/
    ├── local-api-security/
    ├── browser-accessibility/
    ├── walk-forward/
    ├── ten-session-evidence/
    ├── benchmark/
    ├── reference-report/
    ├── audit/
    ├── limitations/
    ├── distributions/
    └── checksums.sha256
```

The release manifest records the tag/commit and clean-tree proof; distribution hashes;
`uv` and lock hashes; Python/platform matrix; schema/config/template/fixture versions;
test commands, status, duration, and result hashes; statistical tolerances; complete
backtest/holdout references; benchmark environment/raw measurements; report
reconciliation hash; risk review; audit recommendation; and D123 decision records.

D154/ADR-0015 resolves the source-manifest self-reference. The exact clean tagged
source commit is verified in a fresh checkout. The final bundle is assembled create-new
in a staging root outside that tagged checkout and atomically finalized to a previously
nonexistent path. A later reviewed import under repository `release-evidence/` is an
evidence record, not part of or a mutation to the source tag it names. Live bundle
generation inside the checkout being attested is prohibited.

The checksum manifest lists every regular bundle file except itself, including the
release manifest, in sorted lowercase-SHA-256/path form. Exact component and file-set
equality, safe relative paths, no symlinks/special files, shareability, and mutation
checks are mandatory. A preflight with a reserved but nonexistent tag may report local
readiness, but it remains release-ineligible until the exact tag resolves to the exact
source commit and all platform/provider/legal/audit evidence is present.

All referenced calculation and report attempts must be sealed and checksum/schema
validated. `PARTIAL`, `FAILED`, `CANCELLED`, pending backtest, unsealed, incompatible,
or private/licensed-data artifacts are ineligible.

A required ten-session method/history failure therefore blocks a success headline and
release evidence even when a sealed `PARTIAL` result preserves one-session detail.

## Reference benchmark

The accepted benchmark environment class is an Apple M2 MacBook Air with eight CPU
cores, 8 GB memory, arm64 macOS, and standard GIL-enabled CPython 3.13. Evidence records
only non-sensitive OS/Python/dependency/numerical-build and available-memory metadata,
never a serial number, device UUID, user name, or home path.

The accepted pre-DR-09 `REFERENCE_BENCHMARK_HARNESS_V1` used a fixed synthetic
100-position portfolio, 1,250 aligned returns, every enabled Release 1 model, 100,000
scenarios for each stochastic scenario-capable production method, four deterministic
workers, one numerical-library thread per worker, no fit cache, and a local SSD
artifact root. Under accepted DR-09, FHS is removed from the scenario-budget concept:
the replacement workload enumerates every eligible 1D residual row and the exact 1,241
10D blocks from the required latest 1,250 consecutive-session window, includes the
mandatory direct-HS 10D control, and retains a scenario budget only for normal-MC
validation. D117 evaluates Student-t analytically from fitted `C`, `nu`, and frozen
exposures; its workload records formula and Euler-contribution diagnostics rather than
a scenario count or precision interval. These accepted amendments define the Release 1
benchmark profile.

Provider acquisition is timed/reported separately from the network-disabled risk
calculation. Local API/dashboard sealed-result reads and report rendering have separate
measurements. Live-provider latency or licensed payloads cannot make the deterministic
release fixture; use synthetic/shareable provider contract data while retaining a
separate controlled real-provider qualification record outside committed raw data.

Accepted `RETAIL_PERFORMANCE_BUDGET_V1` additionally requires synthetic
100-position response replay/canonicalization/validation/sealing within 30 seconds and
2 GiB; quota preflight that fails before partial acquisition when the current allowance
cannot finish inside 15 minutes; dashboard projection build/read within 2 seconds and
512 MiB; initial overview render within 2 seconds after receipt; and ordinary local UI
interactions within 100 milliseconds. The existing network-disabled calculation and
report gates remain 300 seconds/4 GiB and 60 seconds/1 GiB. Live-provider timing is
observational only and cannot satisfy these deterministic gates.

Required procedure:

1. verify the clean release-candidate commit and exact lock;
2. record the non-sensitive numerical execution environment;
3. run one unmeasured functional warm-up;
4. clear only the benchmark's named content cache and artifact target;
5. run three measured cold-content-cache `DAILY_RISK` calculations;
6. independently validate each sealed `FULL_DAILY_RISK` artifact;
7. from one validated source, run three measured `REPORT_RENDER` calculations;
8. retain monotonic wall/CPU time, 25-millisecond descendant-process RSS samples,
   one-second swap/pressure samples, exit state, artifact sizes, commands, harness
   configuration, and raw time series;
9. verify deterministic identities/logical outputs and every numerical precision gate.

Every calculation repetition must finish within 300 seconds and 4 GiB sampled aggregate
RSS. Every report repetition must finish within 60 seconds and 1 GiB. The corresponding
calculation-plus-report workflow must fit within 360 seconds. Swap growth, critical
memory pressure, escaped/untracked workers, out-of-memory termination, non-determinism,
or a failed precision gate invalidates the repetition.

## Release checklist

1. Confirm the release milestone passed its Foundation Entry Gate, then confirm
   Release 1 scope, accepted decisions, ADRs, limitations, and clean tagged source.
2. Prove project metadata and the universal lock agree; recreate the locked supported
   environments without rewriting the lock.
3. Run formatting, linting, typing, unit, integration, regression, security, and full
   statistical suites across the supported Python/platform matrix.
4. Run provider contract, token-leak, D114 exact Eastern cutoff/age/expiry,
   correction/replay, failed-fresh-attempt, cache digest/seal/scope/single-provider and
   delayed-consent, acquisition identity, local API/Host/Origin/CSRF/CSP, browser
   workflow, and accessibility suites across their qualified matrix.
5. Recreate hand/reference calculations, normal-Monte-Carlo convergence, exact FHS
   1D/10D enumeration, 1,241-block tail arithmetic, and direct-HS control evidence.
6. Validate immutable artifact publication, checksum mutation detection, schema
   compatibility, migration behavior, and sealed-only readers.
7. Run the complete one-session walk-forward protocol and the separate ten-session
   overlapping ledger with `OVERLAP_AWARE_SEGMENTED_STATIONARY_BOOTSTRAP_10D_V1`, ten
   immutable-schedule-index sensitivity cohorts, complete/inferential counts, evidence
   tiers keyed to inferential count, complete dispositions, and no pooled iid inference.
8. Run the exact reference benchmark and retain acquisition, network-disabled
   calculation, dashboard-read, and report measurements separately.
9. Render the self-contained reference report from a sealed source; reparse it,
   reconcile every displayed financial value, verify required banners/availability,
   inspect browser/print layouts, and prove it loads no external resource.
10. Prove every dashboard financial value maps to a sealed source cell; run keyboard,
    screen-reader, contrast, reflow/zoom, focus, reduced-motion, responsive, and chart-
    alternative evidence.
11. Demonstrate calculation, dashboard-result reads, backtesting, and report completion
    with network access disabled after acquisition sealing.
12. Review the risk register, provider licensing/attribution, local-only threat model,
    security/privacy limitations, model limitations, and
    licensed/private-data exclusions.
13. If final code intentionally differs from accepted design, update only the directly
    affected authoritative source; resolve and record a change-controlled difference
    under D123 before implementation.
14. Assemble the immutable evidence tree and checksum manifest without credentials or
    licensed raw provider payloads.
15. Obtain the independent release audit; automatically accept and apply the Main
    Agent's smallest safe compliant remedies and disposition permitted limitations
    under D123, recording any material decision only in the directly affected
    authoritative source.
16. Record automatic release-milestone acceptance and preserve the prior accepted
    package and evidence. Tag/distribution publication remains a separately authorized
    external action.

## Rollback

- Retain the prior accepted tag, wheel, lock, configuration, fixture set, and complete
  evidence bundle.
- Switch future calculations to a prior package only through an explicit rollback
  decision.
- Never overwrite, delete, relabel, or change the code version of prior sealed
  calculation/report artifacts.
- New attempts record the rollback package/version and reason.
- Identify calculations and reports affected by the superseded version.
- Regenerated financial results are new calculation/attempt artifacts with complete
  lineage, never replacements under an old identity.

## Hotfix

A critical correction must:

1. reproduce the defect with a focused synthetic regression fixture;
2. determine affected versions, calculations, and reports;
3. create a patch version from an explicit branch;
4. rerun every affected quality/statistical/security/benchmark/reference/audit gate;
5. preserve all historical artifacts and release evidence;
6. publish corrected results only as new calculation, attempt, and report artifacts;
7. record whether prior reports must be withdrawn from use and why.

## Code/design alignment release gate

Routine implementation and release progress does not trigger cross-document or offline-
HTML synchronization. If final code intentionally differs from accepted design, update
only the directly affected authoritative design or decision source after any required
D123 decision record. The offline HTML remains a non-authoritative snapshot and is
refreshed at milestone completion only if the accepted design materially changed.

The unrelated `engineering-docs-site/` starter was not release evidence or application
architecture. Its approved recoverability-aware disposition completed on 2026-08-08:
it was removed intact from the worktree and quarantined outside it, while
`docs/equity-risk-engine-design.html` was retained. The operational quarantine path is
not part of release identity or the baseline.
