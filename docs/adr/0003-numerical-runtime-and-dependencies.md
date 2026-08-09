# ADR-0003: Bound the numerical runtime and dependency responsibilities

- Status: Accepted
- Design gate: Closed 2026-08-08 against confirmed baseline `b4aed678ebe3ca518fb6676eb991702894fe9047`
- Activation: Deferred pending successful pre-M1 dependency qualification
- Date: 2026-07-25
- Amended: 2026-08-08 by accepted DR-09
- Decisions: D049, D050, D067–D071
- Owners: Project owner and Codex

> **Accepted DR-09 qualification amendment (2026-08-08):** DR-09 / D087–D107 selects
> a bundled React/TypeScript browser client and FastAPI/Python loopback architecture.
> The statement below that a web framework, Pydantic, and browser runtime are outside
> Release 1 is superseded only for this local-retail boundary. D050 and D067–D071 are
> refined: FHS leaves stochastic runtime/replication ownership, while the prior
> CLI-only dependency posture is replaced. This acceptance does not select or activate
> a package manager, exact dependency version, lock, executable schema, or application
> asset. Gate closure was confirmed on 2026-08-08, but closure alone does not activate
> dependencies. ADR-0003 must next be amended through a separate successful pre-M1
> dependency-qualification package covering the Python, Node, build, browser-test,
> accessibility, API-schema, and security surfaces before any bounded milestone
> implementation. The accepted numerical profile and numerical-library boundaries
> remain unchanged. See [DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md)
> and [ADR-0005](0005-local-retail-dashboard-and-api-boundary.md).

## Context

Covariance, random streams, optimization, distributions, Parquet, calendars, strict
YAML, deterministic reporting, and benchmark measurement require mature libraries.
These dependencies can change numerical results, serialization, random sequences,
platform support, security exposure, and artifact bytes. Before the design gate
closed, installing packages or generating a lock would have
prematurely changed the executable project. Gate closure now satisfies only that first
condition; qualification and bounded implementation authorization are still required.

## Decision drivers

- reproducible numerical behavior and complete lineage;
- bounded, wrapped third-party responsibilities;
- supported wheels on declared Python/platform combinations;
- one reviewable dependency truth and lock;
- deterministic local/offline calculations and reports;
- explicit upgrade, vulnerability, license, and reversal controls.

## Runtime and platform decision

Release 1 targets standard GIL-enabled CPython 3.11, 3.12, 3.13, and 3.14 with the
eventual project bound `>=3.11,<3.15`. Pre-release, free-threaded, PyPy, GraalPy, and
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

Use `uv` as project/dependency manager:

- `pyproject.toml` is the direct dependency/build metadata source;
- one committed universal `uv.lock` is the authoritative resolution;
- an exact `uv` version will be pinned in `[tool.uv].required-version`;
- `.python-version` will select CPython 3.13 for ordinary development;
- `.python-versions` will list 3.11–3.14 for compatibility automation;
- qualification uses `uv lock --check`, `uv sync --locked`, and
  `uv run --locked`;
- direct Git-branch dependencies, editable third-party dependencies, prereleases, and
  unverified private indexes are forbidden;
- lock changes require an explicit dependency update, verification, license review,
  and ADR amendment when material.

Hatchling remains the build backend.

## Bounded dependency responsibilities

The approved responsibility map is:

| Dependency | Exclusive bounded responsibility |
|---|---|
| NumPy | arrays, linear-algebra interface, `Generator`, `PCG64DXSM`, and `SeedSequence` |
| SciPy | distributions, optimization, matrix/statistical reference functions |
| PyArrow | explicit Parquet schemas and I/O |
| exchange-calendars | wrapped US-equity sessions and early-close source |
| ruamel.yaml | strict YAML-node parsing, duplicate-key, and alias controls |
| Jinja2 | auto-escaped static report templates |
| Matplotlib | non-interactive deterministic static SVG charts |
| psutil | benchmark-only descendant-process CPU/RSS/exit sampling |

`psutil` is isolated in the benchmark dependency group and is not an engine runtime
import. Standard-library `argparse`, `dataclasses`, `decimal`, `hashlib`, `json`, and
`csv` cover CLI/core domain utilities.

Pandas, Pydantic, a web framework, database ORM, browser chart runtime, and cloud SDK
are not direct Release 1 dependencies absent a later accepted ADR.

Third-party calls are wrapped behind project-owned module contracts. No library default
may silently determine a financial convention, quantile, matrix repair, RNG, YAML
behavior, schema inference, calendar rule, or report security behavior.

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

## Deferred activation and qualification gate

This ADR accepts the architecture, responsibility boundaries, runtime range, platform
policy, and `uv` strategy. It deliberately does **not** yet:

- select exact package versions or version bounds;
- edit `pyproject.toml`;
- create or change `uv.lock`, `.python-version`, or `.python-versions`;
- install or import a dependency;
- create executable schemas, wrappers, application code, or tests.

Those actions occur only in a separate pre-M1 dependency-qualification change after
the confirmed gate closure and before M1 implementation begins. Gate closure itself is
not activation. The qualification change must pass and provide, for every direct
dependency:

- exact initial version/bounds and lock resolution;
- license and maintenance evidence;
- wheel availability across supported Python/platform targets;
- wrapper/module boundary and transitive-dependency review;
- affected determinism/numerical/serialization behavior;
- synthetic, independent-reference, and regression evidence;
- vulnerability/update procedure and reversal cost.

Failure to qualify any package reopens this ADR before application code is written; it
does not authorize an unreviewed substitute.

## Consequences

### Positive

- dependencies have narrow auditable responsibilities;
- runtime and platform claims are explicit;
- numerical profile and lock changes cannot hide behind the same calculation ID;
- installation is postponed until architecture approval while the design remains
  decision-complete.

### Negative or limiting

- M1 cannot start until exact versions and wheels are qualified and locked;
- cross-profile results are compared under accepted tolerances, not promised
  byte-identical;
- upgrades require evidence and may create new calculation identities.

## Verification

Before activation:

- verify every supported environment can resolve/install the future qualified universal lock;
- run license, maintenance, vulnerability, and wheel checks;
- prove RNG streams, batching, worker invariance, covariance/matrix health, optimizer
  fixtures, schema bytes/logical rows, calendar fixtures, YAML rejection, HTML
  escaping/resource isolation, and benchmark process-tree tracking;
- record exact library/build/BLAS identities in the numerical profile;
- run calculations and report generation with network access disabled;
- independently audit the dependency change before M1.

## Reversal plan

Wrappers permit a dependency replacement without changing domain interfaces. A
replacement that changes numerical, random, schema, calendar, or reporting semantics
requires an ADR amendment, new algorithm/profile identity, migration or compatibility
evidence, and preservation of prior sealed results.
