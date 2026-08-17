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

## Consequences

- Release evidence can name its source truthfully without a self-hash cycle.
- Existing financial schemas and readers remain unchanged while their compatibility
  coverage becomes complete and auditable.
- Unsupported migration and no-prune behavior become executable rather than implicit.
- M7 can finish all locally authorized engineering and produce a truthful readiness
  result without fabricating unavailable platform, credential, legal, tag, or
  publication evidence.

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
