# Documentation Index

## Offline reference

- [Design & Engineering Reference](equity-risk-engine-design.html) — self-contained
  derived teaching/navigation artifact; the Markdown documents and accepted decisions
  remain normative.
- [Factor FHS Process Guide](reference/factor-fhs-process.html) — self-contained
  conceptual walkthrough from multi-asset risk factors to CAD scenario P&L, VaR, and
  Expected Shortfall; it is explicitly non-normative and not implemented behavior.
- Current Phase 0 status: **design finalization complete**. The owner confirmed exact
  candidate design-baseline commit
  `b4aed678ebe3ca518fb6676eb991702894fe9047` on 2026-08-08, and the separate
  gate-closure commit `4c5e47693f6482d781bb1bbb23886044d5606b65` closes the
  design-finalization gate. The ADR-0003 pre-M1 dependency package passed its
  technical checks and mandatory independent read-only audit with no findings; its
  qualification commit `15c96cc4388564868fe15abee900616dc870b490` records the PASS.
  Milestone 1's ten contract-spine items, full suite, independent milestone audit, and
  checkpoint `21af7d994e0389d474bd21df0adaeb8d6b586901` pass. All eight M2 items,
  D115's strict loopback HTTP boundary, and D116's bundled accessible dashboard are
  complete under D109/D110. The one M2 full suite passes; the independent audit
  returned PASS WITH LIMITATIONS with no remaining findings; and checkpoint
  `744a07da5a9cd517a829c8a125eaf734d70e842d` records the package. M3 is complete at
  checkpoint `c2babf913db8cc3ec05ef9f3f5b5e0b5538a4b70`: its exactly-once suite
  passed and the final audit result is PASS WITH LIMITATIONS with no findings.
  D118/ADR-0010 and D119/ADR-0011 govern its executable identity and evaluation-scoped
  artifact layout. The owner accepted D120/ADR-0012 on 2026-08-10 after its focused
  independent contract re-audit passed with no findings. The synchronized M4 D112
  foundation is **READY**, and M4-001 is the first authorized bounded item. Owner-
  accepted D121 resolves D120's only implementation-discovered §6 conflict by adding
  non-null `fitted_model_id` to the two v2 tail-table append lists without changing
  their keys, v1 history, migration policy, or schema version `2.0`.
  Owner-accepted D122 closes the subsequent optimizer-evidence and residual-diagnostic
  gaps by fixing JSON-safe invalid-state evidence, exact evaluation indexing and
  termination precedence, closed volatility findings, and rank-aware ARCH-LM
  semantics without changing the unreleased v2 or immutable v1 version boundaries.
  Under accepted D106, DR-08 D076/D080–D083 are withdrawn as superseded; only
  D077–D079/D084–D086 remain as a narrowed **proposed post-Release-1** track with no
  retail implementation effect.
  Owner-accepted D111/ADR-0008 is a post-gate Release 1 amendment: anonymous OpenFIGI
  v3 supplies mandatory identity/taxonomy evidence, Tiingo remains the sole
  price/action provider, ordinary holdings are exact common stocks only, user
  ETFs/ETPs fail closed, and SPY is system-only.
  D113, accepted under D110 for the already-active M2 boundary, fixes
  `TIINGO_CREDENTIAL_CUSTODY_V1`: qualified native OS-store persistence with consent,
  visible session fallback, disabled-by-default named development source, and
  secret-free status that does not claim provider verification.
  Owner-accepted D117/ADR-0009 is a D112-governed post-gate model amendment: the
  covariance-matched multivariate Student-t fit now evaluates through deterministic
  analytical delta-t VaR/ES and Euler contributions, with no Student-t scenarios,
  RNG, replication, or Monte Carlo precision capability.
  [Accepted D118/ADR-0010](adr/0010-milestone-3-executable-risk-contract.md) is the
  consolidated M3 executable identity, covariance, RNG, reconciliation, and
  statistical-threshold decision. M3 code may use it only after the gate checkpoint.

## Definition

- [Project charter](definition/project-charter.md)
- [Release 1 scope](definition/scope.md)
- [Conventions and glossary](definition/conventions-and-glossary.md)
- [Data contract](definition/data-contract.md)
- [P&L and backtesting policy](definition/pnl-and-backtesting-policy.md)
- [Acceptance criteria](definition/acceptance-criteria.md)
- [Risk register](definition/risk-register.md)
- [Decision log](definition/decision-log.md)

## Architecture

- [System architecture](architecture/system-architecture.md)
- [Repository map](architecture/repository-map.md)
- [Market-model contract](architecture/model-contract.md)
- [Calculation, attempt, and result contract](architecture/result-contract.md)

## Engineering

- [Development workflow](engineering/development-workflow.md)
- [Testing strategy](engineering/testing-strategy.md)
- [Quality gates](engineering/quality-gates.md)
- [Release process](engineering/release-process.md)
- [Codex playbook](engineering/codex-playbook.md)
- [Pre-M1 dependency qualification](engineering/pre-m1-dependency-qualification.md)
  — **PASS**; audited dependency/toolchain evidence and M1 entry baseline

## Planning

- [Roadmap](planning/roadmap.md)
- [Initial backlog](planning/backlog.md)
- [Milestone 1](planning/milestone-01-foundation.md)
- [Milestone 3 risk primitives and baseline-model foundation](planning/milestone-03-risk-primitives-and-baseline-models.md)
  — **COMPLETE at checkpoint `c2babf913db8cc3ec05ef9f3f5b5e0b5538a4b70`**
- [Milestone 4 advanced and multi-horizon model foundation](planning/milestone-04-advanced-and-multi-horizon-models.md)
  — **READY under owner-accepted D120–D122 and ADR-0012**
- [M1-001 domain primitives plan and evidence](planning/m1-001-domain-primitives.md)
- [M1-002 typed vocabulary and status-policy plan](planning/m1-002-typed-vocabulary.md)
- [M2-001 OpenFIGI/Tiingo resolution and wire-adapter plan](planning/m2-001-openfigi-tiingo-adapter.md)
- [M2-002 Tiingo credential-custody plan](planning/m2-002-credential-custody.md)
- [M2-003 freshness, correction, and stale-cache consent plan](planning/m2-003-freshness-and-stale-cache.md)
- [M2-004 canonical market-data and raw-response seal plan](planning/m2-004-canonical-market-data-seal.md)
- [M2-005 adjusted return-history plan](planning/m2-005-adjusted-return-history.md)
- [M2-006 retail valuation and realization plan](planning/m2-006-retail-valuation-and-realizations.md)
- [M2-007 loopback workflow and API plan](planning/m2-007-loopback-workflow-api.md)
- [M2-008 accessible dashboard input-flow plan](planning/m2-008-accessible-dashboard-input-flow.md)
- [Design finalization](planning/design-finalization.md)
- [Design review decision sheet](planning/design-review-decision-sheet.md)
- [Design review 01: scope and model capabilities](planning/design-review-01-scope-and-capabilities.md)
- [Design review 02: time, data, and valuation inputs](planning/design-review-02-time-data-and-valuation-inputs.md)
- [Design review 03: identity, controls, and interfaces](planning/design-review-03-identity-controls-and-interfaces.md)
- [Design review 04: risk primitives and baselines](planning/design-review-04-risk-primitives-and-baselines.md)
- [Design review 05: advanced market models](planning/design-review-05-advanced-market-models.md)
- [Design review 06: walk-forward backtesting and model promotion](planning/design-review-06-backtesting-and-promotion.md)
- [Design review 07: persistence, reporting, performance, and release](planning/design-review-07-persistence-reporting-and-release.md)
- [Design review 08: Canadian regulatory alignment and ten-day management VaR](planning/design-review-08-canadian-regulatory-alignment.md)
  — **proposed post-Release-1; narrowed by accepted DR-09 D106**
- [Design review 09: retail dashboard, online data, and deterministic FHS](planning/design-review-09-retail-dashboard-online-data-and-deterministic-fhs.md)
  — **accepted Release 1 design; owner-approved 2026-08-08**

## Architecture decisions

- [ADR template](adr/0000-template.md)
- [Common model contract](adr/0001-common-model-contract.md)
- [Calculation, attempt, and artifact contract](adr/0002-calculation-attempt-and-artifact-contract.md)
- [Numerical runtime and dependencies](adr/0003-numerical-runtime-and-dependencies.md)
- [Separate regulatory and management risk profiles](adr/0004-separate-regulatory-and-management-risk-profiles.md)
  — **proposed post-Release-1 remainder; narrowed by accepted DR-09/D106**
- [Local retail dashboard and API boundary](adr/0005-local-retail-dashboard-and-api-boundary.md)
  — **accepted under DR-09 on 2026-08-08**
- [Governed online end-of-day market data](adr/0006-governed-online-eod-market-data.md)
  — **accepted under DR-09 on 2026-08-08**
- [Deterministic FHS and ten-session backtesting](adr/0007-deterministic-fhs-and-ten-session-backtesting.md)
  — **accepted under DR-09 on 2026-08-08**
- [OpenFIGI common-stock resolution](adr/0008-openfigi-common-stock-resolution.md)
  — **owner-accepted D111 post-gate amendment on 2026-08-09**
- [Analytical delta-t](adr/0009-analytical-delta-t.md)
  — **owner-accepted D117 under D112 on 2026-08-09**
- [Milestone 3 executable risk contract](adr/0010-milestone-3-executable-risk-contract.md)
  — **accepted D118 on 2026-08-10 under D112**
- [Evaluation-scoped risk artifact layout](adr/0011-evaluation-scoped-risk-artifact-layout.md)
  — **accepted D119 on 2026-08-10 under D112**
- [Milestone 4 executable advanced-model contract](adr/0012-milestone-4-executable-advanced-model-contract.md)
  — **accepted D120 with D121/D122 amendments on 2026-08-10 under D112**

## Milestone delivery rule

Run focused tests per item, then one full suite, one independent audit, and one
checkpoint for the completed milestone. Routine progress does not synchronize this
index or the derived offline reference. If final code intentionally differs from
accepted design, update only the directly affected authoritative source.

Every future milestone begins with
`docs/planning/milestone-NN-<descriptive-slug>.md` and a compact entry in the
authoritative backlog index. Under D123 the Main Agent resolves, accepts, and narrowly
records every in-scope Release 1 decision without individual owner approval, including
any material foundation conflict or missing decision. D112's entry-gate mechanics
remain mandatory.
The M4 foundation found such missing decisions. Owner-accepted D120/ADR-0012 resolves
them; D121 resolves the implementation-discovered tail-table schema conflict; D122
resolves the optimizer-evidence, finding-vocabulary, index, precedence, and ARCH-LM
gaps; and the synchronized READY foundation authorizes M4 execution.
