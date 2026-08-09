# Contributing

## Before working

1. Read `AGENTS.md`.
2. Identify the accepted backlog item.
3. Read applicable definitions, architecture documents, and ADRs.
4. Confirm that acceptance criteria and failure behavior are explicit.

DR-09/D087–D107 and ADR-0005–ADR-0007 were accepted on 2026-08-08. The owner confirmed
candidate design baseline `b4aed678ebe3ca518fb6676eb991702894fe9047` on that date,
and the separate gate-closure record closed Phase 0. Application implementation is
still not authorized: do not implement the dashboard, provider, local API,
deterministic FHS, ten-session risk, or any accepted backlog item until pre-M1
dependency qualification passes. After it passes, work on only one bounded accepted
M1 item at a time.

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

Run:

```text
ruff check .
mypy
pytest
```

Then complete the pull-request evidence template.

After browser/provider dependency qualification passes, use the exact locked
commands recorded by the project rather than inventing local frontend or provider
checks. Review evidence must distinguish provider acquisition from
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
