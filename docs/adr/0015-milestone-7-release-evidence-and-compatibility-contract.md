# ADR-0015: Milestone 7 Release Evidence and Compatibility Contract

- Status: **Accepted contract; reactivated by D161 after the Feature Integration Gap Gate**
- Date: 2026-08-14
- Decision: D154
- Milestone: M7 Hardening and Release 1
- Supersedes: no accepted financial, model, provider, API, schema, or retention rule

D155 historically preserved the implemented D154 hardening while pausing further
release-evidence and certification work. D161 supersedes that pause and reactivates
this contract only after the Feature Integration Gap Gate closes. Neither decision is
evidence that M7 or Release 1 passed.

## Context

Release 1 already fixes the required release tree, runtime matrix, dependency locks,
quality/statistical/security evidence, rollback/hotfix behavior, and package/tag
mapping. The repository also has exact v1 and v2 financial schemas and family-specific
compatibility readers. It does not yet have one executable release-evidence contract,
one complete schema/format registry, a migration evidence boundary, or a retention
classifier.

Two implementation gaps are change controlled:

1. a release manifest must name the exact clean tagged source commit, but a manifest
   committed inside that same source commit would create an impossible self-reference;
2. the accepted higher-minor, unknown-major, migration, and indefinite-retention rules
   cannot be verified across every shipped artifact from the existing duplicated
   family catalogs alone.

Neither gap permits changing a financial byte, manufacturing a v1/v2 migration, or
weakening a release gate.

## Decision D154

### 1. Contract identity and ownership

`RELEASE_EVIDENCE_CONTRACT_V1` is an internal, machine-readable release-control
contract. It does not add a financial API, calculation output, model capability, or
provider surface. Code lives under `equity_risk_engine.release`; financial package
validation remains delegated to the existing persistence/report validators.

The first manifest is `release-manifest.v1.json`, schema version `1.0`. JSON is UTF-8,
canonical, finite, duplicate-key-free, and closed to unknown fields. Every identity or
digest is derived from the exact bytes or canonical preimage it names.

### 2. Source commit, tag, and bundle boundary

A release-eligible candidate names exactly:

- a Python version `1.0.0rcN`, where `N` is a positive integer without leading zero;
- a Git tag `v1.0.0-rc.N` with the same `N`;
- one full lowercase 40-hex source commit;
- the exact qualified dependency/build-lock identities; and
- the exact configuration, schema, template, fixture, and code-source identities.

The source commit must exist, the local tag must resolve exactly to it, and a fresh
checkout of that commit must be clean. Creating or publishing the tag and publishing
any distribution remain separately controlled operations. A preflight may validate a
reserved tag name and source commit, but it is explicitly **not release eligible**
until the exact tag exists and every required evidence cell passes.

The final evidence bundle is assembled in a create-new staging root outside the tagged
source checkout, then finalized atomically to a previously nonexistent bundle path.
This removes the manifest/commit self-cycle. `release-evidence/` in the repository is
a destination only for a separately reviewed import of an already finalized bundle;
it is never the live output root inside the source checkout being attested. Importing
or publishing a bundle does not change the source tag it records.

### 3. Closed evidence inventory and eligibility

The exact required component directories are:

1. `source-and-lock`;
2. `schema-catalog`;
3. `fixtures`;
4. `quality-gates`;
5. `statistical-evidence`;
6. `provider-and-licensing`;
7. `local-api-security`;
8. `browser-accessibility`;
9. `walk-forward`;
10. `ten-session-evidence`;
11. `benchmark`;
12. `reference-report`;
13. `audit`;
14. `limitations`; and
15. `distributions`.

The manifest contains one ordered component record for every directory. Each record
names its exact relative files, content digests, evidence kind, command or producer,
status, execution environment, and limitations. Required status is `PASSED`; the
independent audit recommendation is `PASS` or `PASS_WITH_LIMITATIONS`; every accepted
limitation is explicit and D123-dispositioned. Missing, duplicated, pending, partial,
failed, cancelled, unsealed, incompatible, private, licensed-raw, or secret-bearing
evidence fails closed.

`checksums.sha256` is ASCII, sorted by relative POSIX path, duplicate-free, and contains
every regular bundle file except itself, including `release-manifest.v1.json`. Lines
use lowercase SHA-256 hex, two spaces, and the path. The finalizer rejects symlinks,
special files, traversal, absolute paths, unexpected directories, file-set mismatch,
and mutation. It never overwrites an existing bundle.

### 4. Complete artifact-format registry

M7 adds one immutable registry covering every shipped public JSON/Parquet schema and
every cataloged non-JSON format such as `report-html`. Each descriptor fixes:

- schema/format name and MAJOR.MINOR version;
- media/physical format and packaged schema source when one exists;
- owning family and supported run types;
- reader and optional writer identifiers;
- primary-key/path policy where applicable; and
- exact consumed field and closed-enum surface used for higher-minor assessment.

The registry is derived and checked against packaged schema bytes plus every live
family catalog. `report-html` is an explicitly validator-owned HTML format descriptor,
not a missing JSON schema. Existing v1/v2 files, paths, field order, keys, validators,
and writers remain byte-for-byte unchanged.

One top-level compatibility dispatcher selects by exact run type and catalog generation
and delegates to the existing family validator. Ambiguous, mixed, empty where
disallowed, or unknown generations fail closed. Existing family dispatchers remain
supported wrappers.

Higher-minor acceptance is registry-derived: all consumed fields must retain compatible
types/meaning and all encountered closed-enum values must be understood. A caller
boolean alone cannot establish compatibility. Unknown major versions always fail.

### 5. Migration and retention

A migration is a new `SCHEMA_MIGRATION` calculation and sealed attempt that references
the exact immutable source seal, source/target catalogs, migration algorithm, and new
artifact identity. It may never edit, delete, rename, relabel, or overwrite the source.

Release 1 registers **no financial v1-to-v2 migration algorithms**. The v1/v2
differences intentionally lack manufactured backfills; a request therefore returns the
typed `MIGRATION_NOT_SUPPORTED` failure before creating a target. The executable
contract and tests prove source immutability and make future migrations explicit.

Retention classification is pure and has no delete API:

- accepted milestone, promotion, audit, benchmark, release, rollback, hotfix, and
  reference evidence: `RETAIN_INDEFINITELY`;
- sealed ordinary calculation/report attempts: `RETAIN`;
- explicitly identified reproducible caches only: `CACHE_DELETION_ELIGIBLE`.

No automatic pruning, artifact deletion, or evidence replacement exists in Release 1.

### 6. Release acceptance and publication

M7 may implement and validate preflight bundles before a release tag exists, but such a
bundle must report its missing tag/platform/provider/legal evidence and cannot be
accepted as Release 1. D123 may record release-milestone acceptance only after all
required technical evidence, independent audit, and permitted limitation dispositions
are present. Real provider credentials, provider/legal authorization, unavailable
platform evidence, and external tag/distribution publication remain pause conditions
under `AGENTS.md`.

The repository/package version remains `0.x` until those release-acceptance criteria
pass. A version bump, local tag, or distribution is not implied by completing an
individual M7 item.

## D164 parsed-subject release evidence correction

The resumed M7 review reproduced the prior High evidence-binding finding. A canonical
gate/check wrapper could carry no subject while asserting passing counts, and the
release reader treated those scalar facts as semantic proof. Candidate hashes and
scope binding prevented accidental mutation and cross-candidate replay but could not
prevent a caller from constructing a new internally consistent false claim.

`RELEASE_GATE_PARSED_SUBJECT_BINDING_V1` therefore requires every readiness check to
name at least one exact shareable bundled subject and to have a registered owner parser
that derives the semantic result from those bytes. Check facts only reconcile values
derived by that parser. A missing parser, empty subject set, opaque or wrong-kind
subject, mismatch, unsupported result, or unauthenticated authority is semantically
false regardless of `EXECUTED`, retained-origin, status, or recomputed identity fields.
The component inventory explicitly includes the statistical package, security
qualification, performance campaign, complete walk-forward graph, and reconciled
reference report rather than relying on unexamined component presence.

The independent audit consumes a distinct acyclic pre-audit readiness snapshot plus
the original request, accepted foundation/decisions, final diff, machine suite output,
performance campaign, reference archive, and risk/limitations review. The audit report
and final readiness record may cite that fixed package; neither may be an input to its
own identity. Matrix, live-provider/legal, authenticated process containment, tag,
publication, and every other check without an honest parser or external verifier stay
ineligible. This corrects the first-unreleased internal V1 and changes no application,
financial, provider, public API, dashboard, or stored-result contract.

## D165 integrated M7 reference correction

M7-006 must qualify the D161 product rather than the historical one-origin
demonstration. Its stable synthetic reference therefore uses the production
`build_local_mvp_current_risk` and `build_local_mvp_backtest` composition over every 41
eligible origin supported by the 1,301-session source. Each origin retains its exact
1,250-return trailing fit window, distinct one-/ten-session targets, and M6 identities;
the joined V2 report retains all 40 confidence-qualified cohort rows and, under D167,
430 exact source cells after D162.

The fixture remains reconstructed-research, synthetic/shareable, and
promotion-ineligible. Release code does not copy, scale, or reimplement M6 formulas,
and no financial threshold, model, score, horizon, provider, or no-look-ahead rule
changes.

## D167 production report inventory correction

The first complete D165 execution proved that the fully integrated production report
contains 430 exact reconciled source cells: 174 current-risk cells plus 256 backtest
cells. The previously recorded 309 count combined the legacy partial-current report's
53 cells with the same 256 backtest cells. It therefore described the older projection,
not the D161 production-composed current-risk surface.

The exact 121-cell current-risk difference is accounted for by one available headline
header, 74 complete risk/model comparison cells, and 46 available contribution and
tail-episode driver cells. The retained reference derives and reconciles this complete
inventory. No source cell is removed and no financial calculation, model, horizon,
cohort, source locator, or report formula changes to satisfy the corrected count.

## D166 fail-closed audit authority correction

The D164 package/report parser closes opaque and wrong-kind audit inputs, but strict
canonical structure is not independent authority. Adversarial review proved two
remaining first-unreleased V1 gaps: the pre-audit snapshot self-hashed only the
expected gate names plus source/version/tag, without reconstructing the exact prior
eligible gate graph; and the report accepted arbitrary self-hashed auditor identity
fields without an authenticated verifier.

`RELEASE_AUDIT_AUTHORITY_FAIL_CLOSED_V1` therefore keeps both audit readiness checks
and `AuditPackage`/milestone-audit eligibility false after structural parsing. Exact
eight-item order, fixed paths, content digests, owner parsing, source/version/tag,
package/report identities, actual ordered findings, open-severity counts, and the
manifest's separate owner-report path still reconcile and fail closed on any mismatch.
They do not authorize Release 1.

The gate can change only after two real inputs exist: a retained prior-candidate
archive that reconstructs the exact pre-audit candidate binding, bound-readiness
identity, ordered gate identities, artifacts, checks, and subjects and proves every
included gate eligible; and a separately bundled auditor attestation authenticated by
an independent verifier over the report, audit-package, and pre-audit-snapshot
identities. The prior-candidate archive is retained by the later candidate, so this
future shape is acyclic. No signature, credential, authority record, or trust service
is fabricated in its absence.

## D168 fail-closed full-suite authority correction

The final M7 audit proved that parsing JUnit terminal counts did not prove that the
caller ran the complete project suite. A caller-selected subset with unique,
internally consistent passing counts could use the accepted command identifier and
make `FULL_SUITE` semantically true. The retained audit input repeated those
self-authored aggregate counts without retaining an independently verifiable exact
collection or invocation.

`RELEASE_FULL_SUITE_AUTHORITY_FAIL_CLOSED_V1` corrects the first-unreleased internal
V1. The owner parser now requires bounded JUnit with unique case identities, an exact
source-bound collection artifact with unique ordered identities and test-source
inventory digest, and a machine envelope binding the collection, JUnit, source
commit, command, inventory, and zero exit code. Counts remain reconciliation-only and
the JUnit identities must equal the collection identities exactly. Subsets,
duplicates, altered inventory/order, source replay, noncanonical bytes, and digest or
count mismatches fail closed.

Those caller-authored artifacts still cannot authenticate which collection or command
actually ran. `FULL_SUITE` therefore remains semantically false until an independent
qualified runner attestation verifies the exact source-bound collection and
invocation. The audit-package machine-suite record is structural negative evidence:
it must bind the exact digests and source while explicitly recording
`semantic_pass=false`, `eligible=false`, and
`FULL_SUITE_COLLECTION_AUTHORITY_UNAVAILABLE`. It cannot represent a release pass.
The successful local M7 campaign remains valid engineering evidence, but it does not
close the Release 1 full-suite gate.

## Consequences

- Release evidence can name its source truthfully without a self-hash cycle.
- Existing financial schemas and readers remain unchanged while their compatibility
  coverage becomes complete and auditable.
- Unsupported migration and no-prune behavior become executable rather than implicit.
- M7 can finish all locally authorized engineering and produce a truthful readiness
  result without fabricating unavailable platform, credential, legal, tag, or
  publication evidence.
- Local suite artifacts remain useful verification but cannot become Release 1
  authority without independently verified exact collection and invocation evidence.

## Verification

- golden manifest and bundle preimages;
- exact schema/format registry coverage and packaged-schema digests;
- current v1/v2 reader invariance, mixed/unknown-major failures, and registry-proven
  higher-minor cases;
- unsupported migration source-byte immutability and no-target proof;
- exhaustive retention classification and absence of deletion operations;
- create-new/atomic finalization, checksum mutation, symlink/path/file-set, secret,
  licensed-data, incomplete-evidence, tag/commit, and clean-tree failures; and
- independent M7 audit against the final diff and retained release-readiness evidence.
