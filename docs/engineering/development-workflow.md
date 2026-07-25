# Development Workflow

## Branch and change model

Use small, reviewable changes tied to one backlog item.

Suggested branch names:

```text
feature/M1-001-position-schema
fix/M2-014-var-quantile-sign
docs/D013-estimation-window
```

Every change should state:

- requirement or defect;
- scope and non-goals;
- affected contracts;
- verification evidence;
- residual limitations.

## Work-item lifecycle

1. **Ready** — decision-complete, accepted criteria, dependencies available.
2. **In progress** — one owner, bounded write scope.
3. **Verification** — implementation finished; tests and artifact inspection running.
4. **Review** — evidence assembled; independent review when required.
5. **Done** — criteria met, documentation current, no material open issue.

## Implementation loop

1. Establish current behavior.
2. Make one coherent change.
3. Run the smallest discriminating test.
4. Inspect the behavior or artifact.
5. Run the relevant broader suite.
6. Record improvement or regression.
7. Preserve the verified state.

## Commit guidance

Each commit should:

- represent one coherent purpose;
- avoid unrelated formatting;
- include tests where behavior changes;
- keep generated data and reports out of source control;
- use an imperative summary.

Examples:

```text
Define immutable portfolio snapshot schema
Add exact cash-equity scenario valuation
Prevent future observations in rolling return queries
```

## Review requirements

Independent audit is required for:

- public schema or interface changes;
- look-ahead protections;
- P&L, VaR, or ES calculations;
- random-number and dependence logic;
- model promotion;
- destructive migrations;
- release candidates.

Routine wording or isolated low-risk refactors may use main-agent self-review.

## Documentation rule

Update documentation in the same change when behavior or a public contract changes. Do not maintain a separate undocumented implementation truth.

## Dependency policy

Add a dependency only when:

- the capability is not safely economical to maintain locally;
- the library is actively maintained and appropriately licensed;
- its behavior can be wrapped and tested;
- version bounds are recorded;
- an ADR is created for material statistical or storage dependencies.

## Security and privacy

- never commit licensed market data, credentials, or private portfolios;
- use synthetic or deliberately shareable fixtures;
- keep local data directories ignored;
- sanitize generated reports before sharing.
