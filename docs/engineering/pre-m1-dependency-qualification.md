# Pre-M1 Dependency Qualification

## Status

**FORMAL QUALIFICATION PASS — TECHNICAL CHECKS PASS; INDEPENDENT AUDIT PASS WITH NO
FINDINGS; RECORDED BY THIS DEDICATED QUALIFICATION COMMIT.**

This record qualifies the candidate dependency and toolchain package built after the
owner-confirmed design baseline `b4aed678ebe3ca518fb6676eb991702894fe9047` and the
separate design-gate closure commit `4c5e47693f6482d781bb1bbb23886044d5606b65`.
The recorded technical checks passed. The mandatory independent read-only audit of
the exact candidate returned **PASS** with no critical, high, medium, or low findings.
This dedicated qualification commit preserves the audited package and becomes the
next development baseline; its exact hash is reported to the owner after Git creates
it because a commit cannot self-identify its own hash.

At completion of this qualification record, application implementation had **not**
begun. No dashboard, provider adapter, loopback API, executable public schema,
valuation, market model, risk calculation, or backtest behavior was activated by
qualification. This record made M1-001 ready as the first bounded implementation item;
M1-001 subsequently began only from the dedicated qualification commit.

## Qualified candidate boundary

| Surface | Candidate decision |
|---|---|
| Resolution cutoff | `2026-08-02T00:00:00Z` |
| Python runtime | Standard GIL-enabled CPython 3.11, 3.12, 3.13, and 3.14 |
| Python platforms | macOS arm64 primary; Linux x86_64 supported |
| Python manager and lock | `uv` 0.12.1 and one universal `uv.lock` |
| Ordinary development Python | CPython 3.13; compatibility list 3.11–3.14 |
| Node runtime | Node 24.18.1 |
| Node package manager and lock | npm 11.16.0 and `package-lock.json` |
| Browser-test runtime | Playwright 1.62.1 |
| CI platforms | pinned `macos-15` and `ubuntu-24.04` runners |

The Python lock declares all eight required CPython/platform cells: four CPython
versions on macOS arm64 and the same four on Linux x86_64. Python prereleases,
free-threaded builds, PyPy, GraalPy, CPython 3.15, Windows, and other unqualified
platforms remain outside Release 1 acceptance. macOS x86_64 remains best effort only.

## Direct Python dependency source

[`pyproject.toml`](../../pyproject.toml) is the direct Python dependency source. The
qualified candidate pins:

| Group | Exact direct dependencies |
|---|---|
| Build | `hatchling==1.31.0` |
| Runtime | `Jinja2==3.1.6`; `exchange-calendars==4.13.2`; `fastapi==0.141.1`; `keyring==25.7.0`; `matplotlib==3.11.1`; `numpy==2.4.6`; `pyarrow==25.0.0`; `pydantic==2.13.4`; `requests==2.34.2`; `ruamel.yaml==0.19.1`; `scipy==1.17.1`; `starlette==1.3.1`; `uvicorn==0.52.1` |
| Test | `coverage[toml]==7.15.2`; `httpx==0.28.1`; `pytest==9.1.1`; `pytest-cov==7.1.0` |
| Quality | `mypy==2.3.0`; `ruff==0.16.1` |
| Benchmark | `psutil==7.2.2` |
| Audit | `pip-audit==2.10.1`; `pip-licenses==5.5.5` |

The `dev` group includes the test and quality groups. [`uv.lock`](../../uv.lock),
rather than this summary, is the authoritative transitive resolution.

## Direct Node dependency source

[`package.json`](../../package.json) is the direct Node dependency source and
[`package-lock.json`](../../package-lock.json) is the authoritative transitive
resolution.

| Group | Exact direct dependencies |
|---|---|
| Runtime | `react@19.2.8`; `react-dom@19.2.8` |
| Development | `@axe-core/playwright@4.12.1`; `@eslint/js@10.0.1`; `@playwright/test@1.62.1`; `@testing-library/dom@10.4.1`; `@testing-library/jest-dom@7.0.0`; `@testing-library/react@16.3.2`; `@testing-library/user-event@14.6.1`; `@types/node@24.13.3`; `@types/react@19.2.18`; `@types/react-dom@19.2.4`; `@vitejs/plugin-react@6.0.5`; `@vitest/coverage-v8@4.1.10`; `eslint@10.8.0`; `eslint-plugin-react-hooks@7.1.1`; `eslint-plugin-react-refresh@0.5.3`; `globals@17.8.0`; `jsdom@30.0.1`; `playwright-core@1.62.1`; `typescript@6.0.3`; `typescript-eslint@8.65.0`; `vite@8.2.0`; `vitest@4.1.10` |

At the original pre-M1 qualification, the only exact security override was
`nanoid@3.3.17`. D169 supersedes that historical override in the current candidate with
`nanoid@3.3.18`, the first patched 3.x release after the updated
`GHSA-2v37-7h3g-55p8` / `CVE-2026-67213` range classified every version below 3.3.18
as vulnerable. The ordinary seven-day package release cooldown remains active;
3.3.18 was published on 2026-08-07 and had aged beyond it before selection. The
zero-day value used by the signature-verification command does not relax ordinary
dependency resolution. The original qualification digests below remain historical
evidence for their exact baseline and are not current-lock digests.

## Direct license and maintenance disposition

Every exact direct dependency listed above is present in its authoritative lock and
was checked against official registry metadata and its upstream project on 2026-08-08.
The Python resolver admits only releases uploaded before
`2026-08-02T00:00:00Z`; npm ordinary resolution requires a seven-day cooling period.
All selected direct releases support their assigned runtime and peer graph, and every
direct surface passed its applicable import or tool-entry canary. No direct Git, path,
remote-tarball, prerelease, abandoned-project substitution, or private-index package
is accepted. These checks establish the initial maintenance baseline, not a promise of
future maintenance; a withdrawn, unsupported, or materially stale package reopens the
bounded qualification and ADR-0003 disposition.

Direct-license evidence is complete and has no unknown or GPL-family result:

- Python direct packages are MIT, Apache-2.0, BSD-family, PSF-family, or the recorded
  permissive NumPy composite. `uv` is `MIT OR Apache-2.0`; Hatchling and
  `pip-licenses` are MIT. Matplotlib is PSF-family. The exact inventory records, not
  this grouping, control release notices.
- Every Node direct package is MIT except `@playwright/test`, `playwright-core`, and
  TypeScript (Apache-2.0) and `@axe-core/playwright` (MPL-2.0). Node uses its MIT-style
  license plus bundled notices; npm 11.16.0 is Artistic-2.0.
- MPL-2.0 and Creative Commons transitive components remain acceptable for this local
  technical qualification subject to the release-stage obligations below.

## Technical evidence

| Check | Recorded result |
|---|---|
| Universal Python lock | one `uv.lock`; all eight required platform/version cells materialized wheel-only |
| macOS arm64 native Python | imports, `uv pip check`, and existing baseline tests passed on CPython 3.11, 3.12, 3.13, and 3.14 |
| Linux x86_64 Python | wheel-only materialization passed on CPython 3.11–3.14; native execution is enforced by pinned CI but was not locally available |
| Python vulnerability audit | full-lock Python 3.11 Linux environment: 90 of 90 third-party packages audited, 0 known vulnerabilities; macOS/universal-marker resolution: 82 dependencies, 0; corroborating Python 3.14 Linux wheel environment: 87 installed locked packages, 0 |
| Python license inventory | full-lock Python 3.11 Linux environment: 90 of 90 third-party packages have known licenses (86 emitted by `pip-licenses`, 4 tool exclusions supplemented from installed metadata); macOS inventory: 79 packages, 0 unknown; corroborating Python 3.14 Linux inventory: 83 packages, 0 unknown |
| Frozen Node install | offline `npm ci` completed with 264 installed packages |
| Node vulnerability audit | 0 vulnerabilities |
| Registry signatures | 0 invalid or missing signatures |
| Lifecycle scripts | only `fsevents` 2.3.2 and 2.3.3 declared install scripts; both are explicitly denied |
| Node SBOM and licenses | lock scope: 284 components; installed scope: 261 components; 0 missing licenses |
| Python SBOM and licenses | `uv` SBOM: 90 components; license fields absent, with the gap covered by the macOS/Linux `pip-licenses` inventories |

The different package and component totals reflect the scopes and formats of the
individual tools; they must not be substituted for one another. In particular, the
headline Python 3.11 Linux environment materialized all 90 third-party packages from
the 91-package universal lock; the root project is the 91st entry. Its 90-of-90 audit
is the full-lock advisory result. The 82-package macOS/universal-marker and 87-package
Python 3.14 Linux scopes are separate passing scans, not count discrepancies to
normalize. License inventories likewise report the packages visible to their distinct
environments. For the full-lock Linux inventory, `pip-licenses` intentionally omitted
itself plus `pip`, `prettytable`, and `wcwidth`; installed `License-Expression`
metadata supplied `pip` (MIT), `pip-licenses` (MIT), `prettytable` (BSD-3-Clause), and
`wcwidth` (MIT). This yields complete 90-of-90 known-license coverage.

The candidate control-artifact SHA-256 values are:

| Artifact | SHA-256 |
|---|---|
| `pyproject.toml` | `6298c4c1600bd2a49d2184c431d144b578575cc8f2cc17433a3a87d30677512e` |
| `uv.lock` | `3191531c249394dd76738c46f9abd21029ec11b042714eb108fa2f215f410340` |
| `package.json` | `454023aa8dadb6780001ac8e97ea4da1c912a2761d0d2cf7be5eab10c4e747cf` |
| `package-lock.json` | `896f45fa019cfe86c7bcea9efb3f46a94217a2bbc479dff6da958d931be0924a` |
| `.npmrc` | `b2b5cfe924c87192caab4ffde47a55908f8474a85d2b9b36775873b91df87eb4` |
| `.python-version` | `02e735b3dfe1c32833eb550b7ff8ffa17f5f2bc3fa1e7bae61a8f5a3883ce398` |
| `.python-versions` | `cbbfbc350e064cc074299eeb3a6a06b6db037571b0d26fd573f0e27fb00641f1` |
| `.node-version` | `73771b301eb6d0b0c20a8bb83ed7d8a428e4d4fe3a099ab7e38aa07f2e54a3ae` |
| `.github/workflows/quality.yml` | `93bea7dda64905609ccb9563e26cb3eda9e548ff7acb896a8066323a56c8f08f` |

The downloaded official Node 24.18.1 macOS arm64 archive was checked against its
official `SHASUMS256.txt`; both expected and observed SHA-256 were
`1d60b703fe5d7e7072489be8187f430f1a095a658c31e5e1e281331a5873fac3`.
Downloaded runtimes, wheels, browser payloads, caches, SBOM files, and inventories
remain temporary qualification evidence and are not committed runtime assets.

## Browser evidence

Playwright 1.62.1 downloaded, launched, and rendered a deterministic local page in
each selected engine:

| Engine | Exact browser build |
|---|---|
| Chromium | 151.0.7922.34, Playwright revision 1234 |
| Firefox | 153, Playwright revision 1538 |
| WebKit | 26.5, Playwright revision 2336 |

This is toolchain qualification evidence only. Product workflow, accessibility,
loopback security, CSP, Host/Origin, anti-CSRF, sealed-result, and browser financial-
recalculation protections remain future M1 and release acceptance work.

## CI enforcement

The candidate [CI workflow](../../.github/workflows/quality.yml) uses exact action SHAs
rather than mutable tags:

| Action | Version label | Pinned SHA |
|---|---|---|
| `actions/checkout` | v7.0.1 | `3d3c42e5aac5ba805825da76410c181273ba90b1` |
| `actions/setup-python` | v7.0.0 | `5fda3b95a4ea91299a34e894583c3862153e4b97` |
| `actions/setup-node` | v7.0.0 | `820762786026740c76f36085b0efc47a31fe5020` |

CI enforces the four-version Python matrix on both macOS arm64 and Linux x86_64,
locked wheel-only materialization, frozen installation, dependency-graph and import
canaries, baseline quality/tests, the Node lock and lifecycle policy, advisory and
signature checks, tool imports, SBOM generation, and all three browser launches.

Linux native execution could not be run in the local macOS qualification environment.
[ADR-0003](../adr/0003-numerical-runtime-and-dependencies.md)'s activation criterion
for this dependency-manifest gate is supported-cell resolution and installation, which
the eight wheel-only materializations satisfy. The pinned Linux job is the later
native-execution control: a successful run is mandatory before claiming Linux
behavioral, statistical, performance, or release evidence, but is not a blocker to
formal pre-M1 dependency qualification.

## License disposition

No GPL-family or unknown license was found in the recorded inventories. MPL-licensed
and Creative Commons-licensed components are not a pre-M1 technical blocker, but their
notice, attribution, distribution, source-availability, and compatibility obligations
must be reviewed again and satisfied before a Release 1 candidate is distributed.

The Python `uv` SBOM does not populate license fields. It is not, by itself, license
acceptance evidence; the 86-package full-lock Python 3.11 Linux, 79-package macOS, and
83-package Python 3.14 Linux `pip-licenses` inventories, supplemented by the four
documented tool-exclusion metadata records above, close the current qualification gap.
All 90 third-party packages in the full-lock environment have known licenses. Release
work must regenerate and retain current inventories and supplements for the exact
release lock.

## Boundary between qualification and M1 tests

The existing smoke/baseline tests prove that the candidate package can be installed
and exercised. They do not prove any accepted financial, API, browser-product, data,
lineage, or statistical contract. Semantic and statistical wrapper tests remain M1
work because executable application tests were prohibited before dependency
qualification. Their absence from this pre-M1 package is not a qualification failure
and must not be described as evidence that the future behavior already works.

## Formal completion record

Formal qualification passed because all required controls occurred:

1. an independent read-only auditor reviewed the design baseline and gate-closure
   ancestry, candidate manifests and locks, tool output, pinned CI enforcement and the
   disclosed Linux native-execution limitation, vulnerabilities, licenses, lifecycle
   policy, SBOMs, browser builds, documentation consistency, and worktree artifacts;
2. the audit returned **PASS** with no findings, so no corrective change was required;
3. the audited candidate is captured by this clean qualification commit, whose exact
   hash is reported to the owner and becomes the next development baseline; a commit
   is not required to self-identify its own hash; and
4. the audit identified no new material limitation or decision outside the accepted
   design requiring owner disposition under the policy then in force; D123 now
   supersedes that prospective approval requirement for in-scope Release 1 decisions.

Formal status is **PASS**. At this record's completion, M1 entry was ready and M1-001
had not begun. This qualification commit contains no application implementation;
M1-001's later bounded changes are separate descendants of it.

## Update and reversal procedure

Any direct version, transitive lock, cutoff, runtime, browser build, platform, package-
manager policy, install-script allowance, override, or pinned CI action change opens a
new bounded qualification change. Regenerate the affected locks and inventories, run
the smallest discriminating check first, repeat the full affected platform/toolchain
matrix, compare vulnerabilities and licenses, update this record, and obtain the
required audit before using the result as accepted evidence. Automated audit fixes do
not constitute qualification evidence.

A failed update is reversed by restoring the last formally qualified manifests,
locks, policies, CI definition, browser builds, and evidence as one coherent package.
Do not silently substitute a dependency, wheel, browser, platform, numerical build, or
fallback. Reopen or amend ADR-0003 before implementation when a material dependency
cannot satisfy qualification. Changes that alter numerical, random, schema, calendar,
reporting, or other accepted semantics also require the applicable ADR/profile update,
migration evidence, new identity where specified, and preservation of prior results.
