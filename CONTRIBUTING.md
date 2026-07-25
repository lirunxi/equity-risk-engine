# Contributing

## Before working

1. Read `AGENTS.md`.
2. Identify the accepted backlog item.
3. Read applicable definitions, architecture documents, and ADRs.
4. Confirm that acceptance criteria and failure behavior are explicit.

## During work

- keep the change bounded;
- preserve public conventions;
- add tests with behavior;
- do not use future information;
- do not commit private market or portfolio data;
- record material decisions.

## Before review

Run:

```text
ruff check .
mypy
pytest
```

Then complete the pull-request evidence template.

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
