# M1-009: Presentation, Accessibility, and Reconciliation Contract

- Status: **LOCALLY COMPLETE**
- Governing decisions: D102–D103 and D109
- Dependency: locally complete M1-007–M1-008 package

## Outcome and bounded interpretation

Implement static internal contracts for the six accepted retail information sections,
display availability, exact sealed-source reconciliation, partial/warning visibility,
accessibility state, and prohibited claims. This is presentation contract evidence only:
no React component, chart, browser storage, HTTP route, report renderer, financial
calculation, or executable public schema is created.

## Invariants

Every available financial metric carries an exact M1-007 source-cell reconciliation and
is read from the exact sealed attempt. Unavailable and failed metrics remain empty and
explicit rather than being filled. Presentation retains provider/vintage, evidence and
portfolio modes, method/horizon, warnings, fallbacks, limitations, and source identity;
it does not calculate or alter financial values.

The section order is portfolio builder, overview, comparison, drivers, backtesting, and
data/methodology/lineage. `PARTIAL` is permanently visible and cannot receive a success
headline. Under `TIINGO_EOD_V1`, sector concentration is `NOT_AVAILABLE`; scenario VaR
contribution remains `NOT_APPLICABLE`. Charts require keyboard access and table/text
alternatives, errors identify a focus target, reduced motion is supported, and meaning
does not depend on color.

User-facing calibration interpretation is closed to `NOT_ENOUGH_EVIDENCE`,
`NO_EVIDENCE_OF_MISCALIBRATION`, `WATCH`, and `CONCERN`. Claims of pass, safety,
accuracy, proof, a best/consensus model, recommendation, actual historical holdings or
performance, maximum loss, or regulatory capital are rejected while explicit
plain-language disclaimers remain permitted.

## Focused evidence and exclusions

Focused fixtures cover the closed tokens and claim corpus. Tests cover exact sealed-cell
reads and mismatches, unavailable/partial states, fixed section order, accessibility,
claim rejection, sector capability, scenario-contribution labeling, and immutability.
D109 defers the full suite, audit, and checkpoint to M1 close.

Focused verification: 7 presentation-contract tests pass; changed-file Ruff, format,
Mypy, and diff checks pass.
