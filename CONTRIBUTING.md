# Contributing

## Before working

1. Read `AGENTS.md`.
2. Identify the accepted backlog item.
3. Read applicable definitions, architecture documents, and ADRs.
4. Confirm that acceptance criteria and failure behavior are explicit.

DR-09/D087–D107 and ADR-0005–ADR-0007 were accepted on 2026-08-08. The owner confirmed
candidate design baseline `b4aed678ebe3ca518fb6676eb991702894fe9047` on that date,
and separate commit `4c5e47693f6482d781bb1bbb23886044d5606b65` closed Phase
0. The pre-M1 dependency qualification passed its technical checks and mandatory
independent audit with no findings. Qualification commit
`15c96cc4388564868fe15abee900616dc870b490` is the development baseline. M1-001 is
the completed first bounded item; its test-first implementation exists and local Python
gates pass. Owner-accepted D108 fixes the calendar domain at `1970-01-01` through
`2100-12-31` after the first mandatory audit identified clock-relative provider
defaults. Documentation and the offline reference are synchronized, and the focused
re-audit returned **PASS WITH LIMITATIONS** with no findings; the disclosed local-
runtime matrix limitation remains assigned to pinned CI. M1-001 is complete and its
checkpoint commits were reported to the owner. M1-002's synchronized documentation
and full local gates pass after correcting the
first audit's two findings; focused re-audit returned PASS WITH LIMITATIONS with no
findings. M1-002 is complete, and checkpoint commit
`49115104898abb2258b9badb02cda79b0528d42e` records the audited package. M1-003 is
the next bounded item and must begin from a decision-complete plan and its smallest
discriminating tests.

## During work

- keep the change bounded;
- preserve public conventions;
- add tests with behavior;
- do not use future information;
- do not commit private market or portfolio data;
- record material decisions;
- identify every document, ADR, plan, configuration example, interface description,
  diagram, and acceptance criterion affected by the change;
- update those related sources and the derived
  `docs/equity-risk-engine-design.html` reference in the same bounded change.

For the accepted retail Release 1 package, an impact scan must also cover portfolio
intent, provider/acquisition identity, credential and licensed-data boundaries,
freshness/cache behavior, loopback API state/errors, sealed-cell presentation,
accessibility, deterministic FHS, ten-session overlap-aware evidence, roadmap order,
and release qualification.

## Before review

Run the exact locked baseline:

```text
uv lock --check
uv sync --locked --all-groups --no-install-project --no-build
uv sync --locked --all-groups --no-editable
uv pip check
uv run --locked --no-sync ruff check .
uv run --locked --no-sync ruff format --check .
uv run --locked --no-sync mypy
uv run --locked --no-sync pytest --cov=equity_risk_engine --cov-report=term-missing
npm ci
npm audit --audit-level=moderate
npm audit signatures --min-release-age=0
npm ls --all
```

Then complete the pull-request evidence template.

Use the exact locked commands and versions in the qualification record rather than
inventing local frontend or provider checks. The signature command's zero-day release
age is only the documented `nanoid` security-fix exception; ordinary resolution keeps
the seven-day cooldown. Review evidence must distinguish provider acquisition from
network-disabled calculation/report execution and must never contain real tokens or
licensed raw market-data fixtures.

Documentation synchronization is part of completion, not follow-up cleanup. Before
review, confirm that:

- accepted versus proposed status is identical across the decision log, review
  packages, trackers, roadmap, and offline reference;
- interface names, formulas, thresholds, failure behavior, and milestone ownership
  agree everywhere they appear;
- Markdown links, HTML navigation anchors, and the self-contained offline rendering
  still work;
- no stale generated artifact or superseded contract remains in the worktree.
- provider, API, browser, accessibility, local-security, deterministic-FHS, and
  one-/ten-session backtesting evidence is included when the changed behavior touches
  those accepted boundaries;
- no credential, authorization header, query secret, browser persistence, private
  portfolio, or licensed raw provider payload appears in committed evidence.

## Financial convention changes

Do not change return definitions, P&L signs, VaR/ES semantics, confidence levels, backtesting targets, or supported instruments without an accepted decision record.

## Statistical changes

Statistical implementations require:

- source or derivation;
- parameterization documented in code and methodology;
- deterministic reference fixture;
- statistical recovery test;
- numerical tolerance rationale;
- model-limitations update.
