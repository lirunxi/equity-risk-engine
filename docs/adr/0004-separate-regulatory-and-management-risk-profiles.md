# ADR-0004: Separate Canadian regulatory-research profiles

- Status: **Proposed — narrowed Canadian regulatory scope only**
- Date: 2026-07-29
- Narrowed: 2026-08-08 by accepted DR-09 / D106
- Owners: Project owner and Codex
- Active proposed decisions: DR-08 / D077–D079 and D084–D086
- Withdrawn as superseded: D076 and D080–D083

> **Accepted DR-09 disposition:** Owner approval of DR-09 / D106 on 2026-08-08
> withdraws D076 and D080–D083 as superseded proposal text. Only D077–D079 and
> D084–D086 remain proposed as a narrowed, separate post-Release-1 Canadian regulatory
> research track with no retail implementation effect. Retail
> `DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D` and
> `DIRECT_HISTORICAL_10D_CONTROL` are static-target-weight methods with distinct
> identities and a shared overlap-aware ledger; neither is this ADR's withdrawn
> `MANAGEMENT_HS_10D_99`, a Canadian regulatory-capital profile, or an OSFI measure.
> No retail result may substitute for, aggregate with, or inherit the approval/claim
> state of the retained regulatory proposal. See
> [DR-09](../planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md)
> and [ADR-0007](0007-deterministic-fhs-and-ten-session-backtesting.md).

## Context

DR-08 originally proposed both Canadian regulatory research and a separate 99%
ten-business-day management VaR. Accepted DR-09/D106 supersedes that management-risk
proposal with the Release 1 retail ten-session methods and withdraws D076/D080–D083.
This narrowed ADR now proposes only:

- Canadian OSFI cash-equity SA rules-reference and IMA methods-research
  calculations under D077–D079/D084–D086.

Current OSFI CAR uses a mandatory standardized approach and, for approved desks, an
optional internal models approach based primarily on 97.5% Expected Shortfall. The
Release 1 retail ten-session metrics are not those capital measures and remain outside
this proposal. If retail and Canadian regulatory purposes share a generic calculation,
configuration, key, or report label, a retail number could be mistaken for regulatory
capital or incompatible results could be aggregated.

## Decision drivers

- prevent regulatory-claim overstatement;
- preserve accepted Release 1 behavior;
- make horizon, purpose, rule version, and reporting currency unambiguous;
- prevent artifact and primary-key collisions;
- permit independent validation and change control by profile;
- keep standardized and IMA calculations distinct; and
- allow regulatory rules to evolve without rewriting historical results.

## Options considered

### Option A — One generic risk calculation with optional fields

Benefits:

- small apparent interface change;
- one command and one result family.

Costs and risks:

- null-heavy and ambiguous schemas;
- accidental aggregation across horizons and purposes;
- regulatory rule fields can silently affect internal results;
- the withdrawn ten-day management VaR could have been mislabeled as capital;
- incompatible backtests and approval states share one lifecycle.

### Option B — Separate end-to-end applications

Benefits:

- strong operational isolation.

Costs and risks:

- duplicates data, valuation, identity, controls, and evidence;
- encourages financial-convention drift;
- makes reconciliation between internal and regulatory views harder.

### Option C — Shared foundations with discriminated purpose profiles

Benefits:

- common immutable data, valuation, lineage, and persistence controls;
- exact separation of purpose-specific calculations and claims;
- one profile per calculation prevents mixed keys and reports;
- regulatory versions can be reproduced historically;
- accepted Release 1 remains recoverable.

Costs and risks:

- requires new profile-aware identities, schemas, reports, and backtest ledgers;
- requires a migration and compatibility design before implementation;
- introduces more explicit calculation types.

## Narrowed proposed decision

Choose Option C only for the retained Canadian regulatory proposal after separate owner
acceptance.

Every calculation under either proposed regulatory profile has exactly one closed,
versioned `risk_profile_id`. Profile
membership determines its valid inputs, algorithms, outputs, backtests, approval
states, and report language.

The initial profile set is:

```text
OSFI_SA_CASH_EQUITY_REFERENCE_2026
OSFI_IMA_CASH_EQUITY_METHODS_RESEARCH_2026
```

Shared services may provide point-in-time data, calendars, corporate actions,
valuation, signed P&L, deterministic identity, controls, persistence, and rendering.
They must not infer or convert one profile into another.

A profile-specific calculation identity includes every material discriminator:
purpose, horizon, confidence, reporting currency, regulatory rule set, capital
approach, supervisor, legal entity, prudential consolidation perimeter, regulatory
book, trading desk, supported-coverage status, approval reference, and claim status. A
field that does not apply is omitted by the discriminated schema.

Release 1 retail results never enter either profile. SA and IMA outputs are not
combined or substituted. A cash-equity SA reference result is never called
institution-wide SA or BCAR-ready without full-perimeter coverage. IMA methods-research
results do not receive an approval or filing-eligible state from application code.

## Consequences

### Positive

- retail, SA, and IMA numbers cannot collide or be confused;
- the accepted Release 1 retail baseline stays unchanged;
- regulatory source versions remain reproducible;
- each profile can have fit windows, horizons, P&L targets, tests, and governance
  appropriate to its use;
- reports can enforce purpose-specific wording and source citations.

### Negative or limiting

- public run-type/configuration/result contracts need an accepted version change;
- affected table keys need a profile/horizon discriminator or a proven one-profile-
  per-calculation invariant;
- cross-profile comparisons need explicit compatible-unit and purpose rules;
- OSFI alignment requires data and governance beyond the current US/USD risk engine.

## Verification

After separate owner acceptance and bounded implementation authorization:

- a calculation cannot validate with two profiles;
- changing profile, horizon, rule set, reporting currency, approach, supervisor, legal
  entity, prudential perimeter, desk, supported coverage, approval reference, or claim
  status changes calculation identity;
- absent inapplicable fields do not collide with applicable values;
- artifacts with the same model/method/confidence but different profiles cannot share
  a primary key or path;
- reports contain the exact required profile banner and reject prohibited regulatory
  phrases;
- no retail output enters SA, IMA, BCAR, or OSFI backtesting aggregation;
- no SA or IMA output enters a retail one- or ten-session ledger;
- partial cash-equity SA output cannot validate with an institution-wide or filing-ready
  claim state;
- historical regulatory results retain their original immutable rule-set identifier;
- Release 1 regression fixtures are byte/logically unchanged as applicable.

## Reversal plan

Until this ADR is accepted, it has no effect. After acceptance, a profile may be
deprecated by adding a new version and migration/read policy. Historical calculations
and their original profile identifiers are never rewritten. The accepted Release 1
profile remains the recoverable baseline.
