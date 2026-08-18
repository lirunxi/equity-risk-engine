# ADR-0003: Bound the numerical runtime and dependency responsibilities

- Status: Accepted
- Design gate: Closed 2026-08-08 against confirmed baseline `b4aed678ebe3ca518fb6676eb991702894fe9047`
- Qualification: PASS — technical checks and mandatory independent audit pass; dedicated qualification commit records the package
- Activation: Qualified; M1-001 completed the accepted calendar responsibility under owner-accepted D108 fixed-range wrapping
- Date: 2026-07-25
- Amended: 2026-08-08 by accepted DR-09 and formal pre-M1 qualification
- Decisions: D049, D050, D067–D071
- Owners: Project owner and Codex

> **Accepted DR-09 amendment (2026-08-08):** DR-09 / D087–D107 selects a bundled
> React/TypeScript browser client and FastAPI/Python loopback architecture. The former
> statement below excluding a web framework, Pydantic, and browser runtime from
> Release 1 is superseded for that local-retail boundary. D050 and D067–D071 are also
> refined: FHS leaves stochastic runtime/replication ownership, while the prior
> CLI-only dependency posture is replaced. See
> [DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md)
> and [ADR-0005](0005-local-retail-dashboard-and-api-boundary.md).
>
> **Pre-M1 qualification PASS (2026-08-08):** Exact Python and Node manifests,
> universal/frozen locks, supported-runtime selectors, browser builds, security
> controls, and pinned CI now exist and pass the technical checks recorded below.
> The mandatory independent read-only audit returned PASS with no findings, and the
> dedicated qualification commit records the package. This package creates no
> application module, executable public schema, application test, or runtime asset.
> M1-001 subsequently began from qualification commit
> `15c96cc4388564868fe15abee900616dc870b490` and uses only the accepted calendar
> responsibility plus standard-library domain utilities. Owner-accepted D108 fixes the
> wrapper's construction domain at `1970-01-01` through `2100-12-31`; it does not alter
> the qualified dependency version or lock. The detailed evidence and formal controls are in
> the [pre-M1 dependency qualification record](../engineering/pre-m1-dependency-qualification.md).

## Context

Covariance, random streams, optimization, distributions, Parquet, calendars, strict
YAML, deterministic reporting, and benchmark measurement require mature libraries.
These dependencies can change numerical results, serialization, random sequences,
platform support, security exposure, and artifact bytes. The design gate closed before
the bounded pre-M1 qualification selected exact versions and produced the locks. Those
technical artifacts passed their mandatory independent audit and are recorded by the
dedicated qualification commit before bounded implementation begins.

## Decision drivers

- reproducible numerical behavior and complete lineage;
- bounded, wrapped third-party responsibilities;
- supported wheels on declared Python/platform combinations;
- one reviewable dependency truth and lock;
- deterministic local/offline calculations and reports;
- explicit upgrade, vulnerability, license, and reversal controls.

## Runtime and platform decision

Release 1 targets standard GIL-enabled CPython 3.11, 3.12, 3.13, and 3.14 with the
exact project bound `>=3.11,<3.15`. Pre-release, free-threaded, PyPy, GraalPy, and
Python 3.15 runtimes are unsupported until separately qualified.

Platform status is:

| Platform | Release status |
|---|---|
| macOS arm64 | primary; reference performance and full gates |
| Linux x86_64 | supported; full functional/statistical gates |
| macOS x86_64 | best effort; not acceptance evidence |
| Windows | unsupported in Release 1 |

Every accepted binary64 calculation includes
`NUMERICAL_EXECUTION_PROFILE_V1` in identity. The result contract defines its included
and excluded fields and worker-invariance requirement.

## Project-management and lock decision

Use exact `uv` 0.12.1 as project/dependency manager:

- `pyproject.toml` is the direct dependency/build metadata source;
- the qualified universal `uv.lock` is the single authoritative Python resolution;
- `[tool.uv].required-version = "==0.12.1"` rejects another manager version;
- `.python-version` selects CPython 3.13 for ordinary development;
- `.python-versions` lists 3.11–3.14 for compatibility automation;
- the resolver is limited to CPython on macOS arm64 and Linux x86_64 and requires all
  eight supported Python/platform environments;
- the qualified resolution uses the reviewed PyPI index, a fixed exclusion date, and
  the `fewest` fork strategy;
- qualification uses `uv lock --check`, `uv sync --locked`, and
  `uv run --locked`;
- direct Git-branch dependencies, editable third-party dependencies, prereleases, and
  unverified private indexes are forbidden;
- lock changes require an explicit dependency update, verification, license review,
  and ADR amendment when material.

Hatchling 1.31.0 is the exact build backend.

Node 24.18.1 and npm 11.16.0 are the exact browser build runtime and package manager.
`package.json` is the direct Node metadata source and `package-lock.json` is the frozen
resolution. `.node-version`, `packageManager`, and `engines` agree on those versions.
The npm registry is HTTPS-only, exact saves and strict peers/engines are required,
directory/file/Git/remote dependency sources are denied, ordinary packages have a
seven-day release-age floor, and lifecycle scripts are allowlisted strictly. The only
locked packages declaring install scripts are optional `fsevents` 2.3.2 and 2.3.3,
and both scripts are denied.

## Bounded dependency responsibilities

The qualified baseline pins this approved Python runtime responsibility map:

| Dependency | Exact version | Exclusive bounded responsibility |
|---|---:|---|
| Jinja2 | 3.1.6 | auto-escaped static report templates |
| exchange-calendars | 4.13.2 | wrapped US-equity sessions and early-close source |
| FastAPI | 0.141.1 | versioned loopback API translation and orchestration surface |
| keyring | 25.7.0 | OS credential-store access with explicit unavailable-backend handling |
| Matplotlib | 3.11.1 | non-interactive deterministic static SVG charts |
| NumPy | 2.4.6 | arrays, linear-algebra interface, `Generator`, `PCG64DXSM`, and `SeedSequence` |
| PyArrow | 25.0.0 | explicit Parquet schemas and I/O |
| Pydantic | 2.13.4 | strict API request/response validation and schema generation |
| Requests | 2.34.2 | allowlisted provider HTTPS transport only |
| ruamel.yaml | 0.19.1 | strict YAML-node parsing, duplicate-key, and alias controls |
| SciPy | 1.17.1 | distributions, optimization, matrix/statistical reference functions |
| Starlette | 1.3.1 | explicit ASGI/middleware security behavior used by the loopback service |
| Uvicorn | 0.52.1 | loopback ASGI serving only |

The exact non-runtime groups are:

| Surface | Exact packages |
|---|---|
| Build | Hatchling 1.31.0 |
| Test | coverage 7.15.2 with TOML support; HTTPX 0.28.1; pytest 9.1.1; pytest-cov 7.1.0 |
| Quality | mypy 2.3.0; Ruff 0.16.1 |
| Benchmark | psutil 7.2.2 |
| Audit | pip-audit 2.10.1; pip-licenses 5.5.5 |

`psutil` is isolated in the benchmark dependency group and is not an engine runtime
import. HTTPX is test-only and is not the provider transport. Standard-library
`argparse`, `dataclasses`, `decimal`, `hashlib`, `json`, and `csv` cover CLI/core domain
utilities. The pre-DR-09 exclusion of Pydantic and a web framework is superseded;
Pandas remains transitive to exchange-calendars and must not become a project import.
A database ORM, provider SDK, browser chart runtime, and cloud SDK remain excluded.

Third-party calls are wrapped behind project-owned module contracts. No library default
may silently determine a financial convention, quantile, matrix repair, RNG, YAML
behavior, schema inference, calendar rule, or report security behavior.

The exact Node direct graph is:

| Surface | Exact packages |
|---|---|
| Runtime | `react` 19.2.8; `react-dom` 19.2.8 |
| Language/build/test | TypeScript 6.0.3; Vite 8.2.0; Vitest 4.1.10; `@vitejs/plugin-react` 6.0.5; `@vitest/coverage-v8` 4.1.10; jsdom 30.0.1 |
| Browser/accessibility | `@playwright/test` and `playwright-core` 1.62.1; `@axe-core/playwright` 4.12.1; `@testing-library/dom` 10.4.1, `@testing-library/jest-dom` 7.0.0, `@testing-library/react` 16.3.2, and `@testing-library/user-event` 14.6.1 |
| Lint/types | `eslint` 10.8.0; `@eslint/js` 10.0.1; `typescript-eslint` 8.65.0; `eslint-plugin-react-hooks` 7.1.1; `eslint-plugin-react-refresh` 0.5.3; `globals` 17.8.0; `@types/node` 24.13.3; `@types/react` 19.2.18; `@types/react-dom` 19.2.4 |

The current lock forces `nanoid` 3.3.18 as the documented security override. D169
supersedes the originally qualified 3.3.17 override after the updated
`GHSA-2v37-7h3g-55p8` / `CVE-2026-67213` range made every version below 3.3.18 a High
severity blocker. Version 3.3.18 is the first patched 3.x release, remains MIT, retains
the same Node engine range and transitive responsibility, carries npm-registry
signature/provenance metadata, and had exceeded the ordinary seven-day release floor
before selection. No direct Node dependency or browser payload changes. There is no
chart dependency: later bounded implementation will use a project-owned accessible SVG
with table/text equivalents. Exact Playwright browser payloads are Chromium 151
revision 1234, Firefox 153 revision 1538, and WebKit 26.5 revision 2336.

D169 also raises only the Python full-suite job time budget in the pinned quality and
manual release-evidence workflows to 240 minutes. Real run `32130597222` proved that
all eight supported cells reached the unchanged 1,353-test coverage command and were
cancelled at the former 30-minute limit; the accepted local M7 suite required about two
hours and fifty minutes. The eight-cell matrix, exact commands, coverage, fail-fast
policy, platforms, runtimes, dependencies, and acceptance semantics are unchanged.
The larger budget is execution capacity, never evidence of a pass; actual hosted results
remain mandatory.

## Numerical and serialization constraints

- Ledoit-Wolf covariance behavior, matrix-health rules, and independent fixtures are
  versioned outside library defaults.
- Stochastic work uses explicit NumPy `Generator(PCG64DXSM)` and `SeedSequence` under
  the semantic stream contract; global random state and ambient entropy are forbidden.
- Optimizer algorithms, tolerances, deterministic starts, termination, and gradients
  are recorded and independently checked.
- PyArrow receives explicit schemas, row order, format/page/compression policy, and
  finite values; inference is forbidden.
- Calendar outputs are wrapped, versioned, and tested against committed session and
  early-close fixtures.
- YAML configuration rejects duplicate keys, aliases, implicit dates, unsupported
  tags, ambiguous numeric forms, and unknown keys.
- Jinja2 auto-escaping is mandatory; Matplotlib uses a non-interactive backend, fixed
  dimensions/fonts, deterministic SVG IDs, and disabled nondeterministic metadata.
- Calculations and reports require no network access.

Under the accepted DR-09 boundary, this last rule remains exact for
financial calculations and reports; only the separate pre-calculation
and nondeterministic `MARKET_DATA_ACQUISITION` request/attempt boundary may use an
allowlisted provider network before content-addressed inputs seal.

## Formal qualification record

This bounded qualification change selects exact versions, updates the Python and Node
manifests, creates the universal/frozen locks and runtime selectors, and pins CI. It
deliberately creates no executable schema, wrapper, application code, application test,
or browser asset. Its formal state is **PASS**: technical checks and the mandatory
independent read-only audit pass, and this dedicated qualification commit records the
package.

The completed qualification evidence covers:

- exact initial version/bounds and lock resolution;
- license and maintenance evidence;
- wheel availability across supported Python/platform targets;
- wrapper/module boundary and transitive-dependency review;
- affected determinism/numerical/serialization behavior;
- import, build-tool, browser-launch, and frozen-install canaries appropriate before
  application behavior exists;
- vulnerability/update procedure and reversal cost.

All eight required Python/platform cells have wheel-only resolution/install evidence.
Native macOS arm64 checks pass. The pinned Linux x86_64 CI enforcement exists, but its
first hosted native run remains outstanding. That run is mandatory before Linux
behavioral, statistical, performance, or release claims, but is not a prerequisite for
formal manifest qualification. Frozen Node recreation,
peer/import/tool checks, advisory/signature/license evidence, and all three exact
browser launch/render canaries pass locally.

The independent audit reviewed the immutable candidate package and returned PASS with
no findings. This dedicated qualification commit records the accepted result before
Milestone 1 starts. A future failed qualification update returns that package for
correction; it never authorizes an unreviewed substitute or application work.

## Consequences

### Positive

- dependencies have narrow auditable responsibilities;
- runtime and platform claims are explicit;
- numerical profile and lock changes cannot hide behind the same calculation ID;
- Python and Node resolution are explicit, reproducible, and reviewable before
  application implementation.

### Negative or limiting

- M1-001 followed its bounded test-first plan and passed its focused independent
  re-audit with no findings; every later M1
  item must independently satisfy the same entry controls;
- cross-profile results are compared under accepted tolerances, not promised
  byte-identical;
- upgrades require evidence and may create new calculation identities.

## Verification

The qualified baseline has passed lock consistency, wheel-only coverage for the supported
matrix, frozen environment recreation, dependency-graph checks, import canaries,
license/advisory scans, Node signature/peer/tool checks, lifecycle-script review, and
local exact-browser launch/render canaries. Pinned CI enforces the eight native Python
cells and Linux browser recreation. The first hosted Linux run is still outstanding
and gates Linux behavioral, statistical, performance, and release claims rather than
manifest qualification.

Formal dependency qualification evidence includes:

- the passed mandatory independent audit and this separate qualification commit;
- retention of the exact qualified locks, wheel identities, and build identities.

After qualification, later bounded implementation must provide tests for RNG streams,
batching, worker invariance, covariance/matrix health, optimizer references, explicit
Parquet schemas, calendar fixtures, YAML rejection, HTML escaping/resource isolation,
loopback security, credential handling, benchmark process-tree tracking, and
network-disabled calculation/report execution once those behaviors exist. Separately,
hosted native Linux evidence is mandatory before Linux behavioral, statistical,
performance, or release claims.

## Reversal plan

Wrappers permit a dependency replacement without changing domain interfaces. A
replacement that changes numerical, random, schema, calendar, or reporting semantics
requires an ADR amendment, new algorithm/profile identity, migration or compatibility
evidence, and preservation of prior sealed results.
