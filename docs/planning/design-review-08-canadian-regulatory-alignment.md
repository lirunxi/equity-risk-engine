# Design Review 08: Canadian Regulatory Alignment and Ten-Day Management VaR

- Status: **Narrowed proposal — D076/D080–D083 withdrawn and superseded; D077–D079/D084–D086 remain proposed**
- Date: 2026-07-29
- DR-09 disposition applied: 2026-08-08
- Regulatory source date: 2026-07-29
- Controlling regulatory baseline: OSFI CAR 2026, Chapter 9 — Market Risk
- Implementation authorization: **None; DR-08 remains proposed. Release 1 pre-M1
  dependency qualification passes, but that does not authorize this post-Release-1
  proposal**
- Confirmed Release 1 design baseline: `b4aed678ebe3ca518fb6676eb991702894fe9047`
- Design gate closure commit: `4c5e47693f6482d781bb1bbb23886044d5606b65`
- Accepted Release 1 effect: **None; retained decisions remain post-Release-1 proposals**

> **Accepted D106 disposition:** Owner acceptance of DR-09 on 2026-08-08 withdrew
> D076 and D080–D083 as superseded. Only D077–D079 and D084–D086 remain proposed as a
> narrowed, separate post-Release-1 Canadian regulatory research track with no retail
> implementation effect. The detailed management-HS/FHS sections below are retained
> only as historical withdrawn proposal text; they may not be implemented, pooled,
> promoted, or substituted for either accepted DR-09 ten-session method.

## Historical outcome sought and current narrowing

The original DR-08 proposal sought to extend the project after Release 1 so that it
could:

1. reproduce and explain the supported cash-equity/FX components of Canadian bank
   market-risk capital under OSFI's Capital Adequacy Requirements (CAR), without
   claiming complete institution-wide coverage;
2. preserve the existing one-day internal risk and frozen-position backtesting system;
3. add a separate 99% VaR over ten business days for internal management; and
4. prevent any internal risk result from being represented as an OSFI capital measure
   or regulatory approval.

Items 1 and 4 remain within the narrowed D077–D079/D084–D086 proposal. The one-day-
only baseline language and separate management ten-day VaR in items 2–3 were withdrawn
and superseded by accepted DR-09. This document authorizes no application code and
establishes no regulatory compliance.

## Historical profile proposal and current disposition

The original recommendation had four purpose-separated profiles:

| Profile | Purpose | Required measure | Current disposition |
|---|---|---|---|
| `INTERNAL_R1_1D` | Existing research and model comparison | Existing one-day VaR/ES | Withdrawn pre-DR-09 baseline reference; superseded by accepted Release 1 |
| `MANAGEMENT_HS_10D_99` | Internal ten-day loss-limit and concentration view | 99% ten-business-day VaR from direct historical ten-day scenarios | Withdrawn/Superseded under D106; historical proposal only |
| `OSFI_SA_CASH_EQUITY_REFERENCE_2026` | Reproduce supported cash-equity/FX components of the mandatory standardized approach | Equity/FX SBM + standardized DRC + RRAO applicability; component capital converted to RWA | Proposed post-R1 partial rules-reference calculation; not institution-wide SA or a filing |
| `OSFI_IMA_CASH_EQUITY_METHODS_RESEARCH_2026` | Study cash-equity-relevant methods in the optional internal models approach | 97.5% ES with liquidity horizons + SES/NMRF + DRC + eligibility tests | Proposed post-R1 methods research; regulatory use requires complete institutional integration and explicit OSFI approval by desk |

The 99% ten-day VaR must not be named, stored, aggregated, or reported as Canadian
regulatory capital. That number belongs to the superseded Basel VaR framework and may
still be useful for management, limits, comparisons, or legacy reporting. Current OSFI
FRTB capital uses the standardized approach or an approved internal models approach
whose primary market-risk measure is 97.5% Expected Shortfall.

## Regulatory perimeter comes before model choice

OSFI CAR Chapter 9 applies to internationally active institutions, all OSFI-designated
domestic systemically important banks, and any other institution to which OSFI applies
the framework case by case. It governs trading-book market risk, plus specified FX and
commodity risk in the banking book.

“Internationally active” is an institution/supervisory determination; it must not be
inferred merely because an institution holds foreign equities. For small and
medium-sized deposit-taking institutions (SMSBs), OSFI tells Category I and II
institutions whether Chapter 9 applies. CAR Chapters 4–9 are generally inapplicable to
Category III SMSBs.

Before any result can be described as an OSFI rules reference, an institution-owned
applicability record must identify:

- legal entity, institution type, prudential regulator, and any simultaneous
  dealer-level regulator;
- whether OSFI CAR Chapter 9 applies;
- D-SIB/internationally-active/SMSB category and the supporting OSFI determination or
  notice;
- regulatory reporting currency;
- regulatory book designation and approved trading-desk structure;
- prudential consolidation perimeter and permitted cross-entity offsets;
- standardized-approach or OSFI-approved IMA treatment by desk; and
- reporting return and effective rule-set version.

If the user is an investment dealer governed by CIRO rather than an OSFI-regulated
deposit-taking institution, CIRO's IDPC/Form 1 capital and inventory-margin rules are a
different regime. A bank-owned dealer may also sit inside an OSFI consolidated
perimeter while retaining CIRO solo-entity obligations. This package does not claim to
resolve or implement that dual-regulator treatment.

Chapter 9 must not be applied merely because an entity holds Canadian or US equities.
Provincial credit unions, insurers, pension funds, asset managers, standalone funds,
and foreign bank branches need their own applicable legal and regulatory analysis.

### Consequence for the current US/USD portfolio

Canadian regulation does not require the assets themselves to be Canadian. US-listed
cash equities may remain in scope. However, a Canadian institution whose regulatory
reporting currency is CAD normally has both:

- equity-price risk in the stock; and
- CAD/USD FX risk in the stock and USD cash.

The accepted USD-only project cannot claim complete OSFI market-risk coverage for that
entity unless its reporting currency is USD or the omitted FX exposure is proven
immaterial or outside the applicable perimeter. A Canadian-aligned profile therefore
needs reporting-currency and FX support even if the supported instruments remain US
cash equities and ETFs.

## What OSFI CAR 2026 requires

### 1. Standardized approach: mandatory for an in-scope institution

Every institution in scope must calculate the standardized approach. An institution
using IMA for any desk must still calculate standardized capital for all instruments
and standalone standardized capital for each IMA-eligible desk.

Standardized market-risk capital:

```text
SA capital = sensitivities-based method (SBM)
           + default risk capital (DRC)
           + residual risk add-on (RRAO)

market-risk RWA = 12.5 × SA capital
```

The calculation and OSFI reporting frequency is monthly, except for an approved
quarterly treatment for specified non-banking subsidiaries.

The current cash-equity-only repository can implement and independently reconcile only
the supported cash-equity/FX components. It cannot claim to reproduce an institution's
mandatory SA unless it covers every applicable market-risk position, desk,
aggregation, valuation adjustment, and reporting reconciliation in the confirmed
prudential perimeter.

For the supported cash-equity universe, the rules-reference engine would need at
least:

- equity spot delta sensitivities and, where applicable, equity repo-rate
  sensitivities;
- the 13 OSFI equity buckets based on market capitalization, economy, sector, and
  index status;
- the OSFI large-cap threshold of CAD 2.5 billion;
- prescribed equity spot risk weights of 15% to 70% and repo risk weights of 0.15%
  to 0.70%, with the prescribed within- and cross-bucket correlations and all three
  correlation scenarios;
- equity jump-to-default treatment under standardized DRC, including 100% equity LGD,
  issuer, rating, long/short, netting, and hedge-benefit rules; cash stocks must use a
  consistent permitted maturity assignment of three months or more than one year;
- fund/ETF look-through, index, mandate-based, or conservative fallback treatment as
  applicable; and
- FX standardized capital whenever the position currency differs from the
  institution's reporting currency.

Plain cash equities generally have equity delta and default risk but no option vega or
curvature. The engine must still evaluate every SA component and record
`NOT_APPLICABLE` rather than assuming a zero result silently.

Independent price verification, prudent valuation, and less-liquid-position
adjustments are separate regulatory controls. A risk calculation cannot infer that
these institution-level controls have passed.

### 2. Internal models approach: optional and approval-dependent

IMA is not a replacement for SA. It is permitted only for OSFI-approved trading desks
and remains subject to desk eligibility, coverage, qualitative, validation, and
ongoing-monitoring requirements.

The cash-equity-relevant IMA requirements include:

| Requirement | OSFI CAR 2026 specification |
|---|---|
| IMA coverage | At least 50% at all times, measured using the prescribed SA capital ratio for approved in-scope desks versus all desks, with paragraph-50 exclusions |
| Primary market-risk measure | Daily one-tailed 97.5% Expected Shortfall |
| Base horizon | Direct changes over ten days; scaling from a shorter horizon is prohibited |
| Ten-day observations | Overlapping observations are permitted |
| Liquidity-horizon grid | 10, 20, 40, 60, and 120 days |
| Cash equity factors | Spot: 10 days for large cap and 20 days for small cap; large-cap repo/dividend: 20 days; other equity repo/dividend and other equity factors: 60 days |
| Current calibration | Most recent 12-month observation period |
| Stress calibration | Most severe continuous 12-month period over an observation horizon that includes at least 2007–09; selected-period observations equally weighted |
| Reduced factor set | Subject to OSFI review/approval and at least 75% of full current ES on average over the preceding 12 weeks |
| Model class | Historical simulation, Monte Carlo, or an appropriate analytical method may be used if all material risks and other requirements are met |
| Modellability | RFET assessed quarterly: at least 24 real observations per year with no prior-12-month 90-day period below four, with this branch monitored monthly; or at least 100 observations in the prior 12 months |
| Non-modellable factors | Separate stressed Expected Shortfall capital requirement |
| IMA default risk | Separate weekly 99.9% one-year VaR model; equity default means price zero; a consistently designated equity subportfolio may use a 60-day liquidity horizon/PD subject to the rule; correlations require at least ten years including stress |

OSFI does not require bootstrap Monte Carlo as the ES engine. For cash equities,
historical simulation can be used if the full IMA system—including risk-factor
coverage, stress calibration, modellability, default risk, backtesting, PLA, data,
governance, and approval—meets the rule.

The accepted Release 1 target of 1,250 returns is not enough for IMA. The stress
observation horizon must reach at least the 2007–09 period unless OSFI approves its
removal, and IMA DRC correlations require at least ten years of permitted data.

### 3. IMA backtesting and P&L attribution remain one day

The capital measure has a ten-day base horizon, but regulatory model backtesting uses
one-day outcomes:

- institution-wide: one-day 99% VaR against both APL and HPL over 250 trading days;
- trading desk: one-day 97.5% and 99% VaR, calibrated to the latest 12 months of
  equally weighted observations, against both APL and HPL;
- institution-wide traffic light: 0–4 exceptions green, 5–9 amber, and 10 or more
  red, with OSFI's prescribed multipliers;
- desk loss of IMA eligibility: more than 12 exceptions at 99% or 30 or more at
  97.5% in the latest 12 months;
- PLA: latest 250 daily RTPL/HPL observations, using Spearman correlation and
  Kolmogorov–Smirnov distribution metrics; and
- PLA green: Spearman above 0.80 and KS below 0.09; red: Spearman below 0.70 or KS
  above 0.12; otherwise amber.

The existing frozen-position HPL is a useful foundation, but IMA alignment also
requires separately governed APL and RTPL, desk identity, OSFI-specific P&L inclusion
rules, missing-value exception treatment, exception explanations, and quarterly desk
eligibility assessment.

### 4. Governance and reporting are part of the requirement

An IMA calculation is not compliant merely because its formula is correct. The
framework also requires, among other controls:

- independent risk control with daily reports and limit analysis;
- initial and ongoing validation by a unit separate from model development, at least
  annually;
- senior-management involvement and a routine stress-testing programme whose results
  are reviewed at least monthly;
- independent internal audit or external review at least annually;
- documented model changes and prior OSFI approval for significant IMA changes;
- a model inventory, intended-use and limitation controls, monitoring, exceptions,
  escalation, and decommissioning under OSFI model-risk guidance; and
- reconciliation to the applicable BCAR return and source financial records.

For a new market-risk internal-model applicant, OSFI's capital-model assessment
process also calls for four quarters of market-risk capital-impact reporting and four
quarters of backtesting, a Chief Risk Officer attestation, CAR/E-23 self-assessment,
positive assurance from Internal Audit, use-test evidence, pro-forma regulatory
returns, and a generally longer parallel-run process.

OSFI's 2017 E-23 guideline remains relevant at this proposal date. The final revised
E-23 applies from 2027-05-01 and must be a forward implementation target. The
regulatory-rule registry must therefore distinguish effective and future-effective
requirements.

## Withdrawn proposal: 99% ten-business-day management VaR

### Purpose and name

The public result name is:

```text
MANAGEMENT_HS_10D_99
```

Required labels:

```text
purpose              = INTERNAL_MANAGEMENT
risk_measure         = VAR
confidence_level     = 0.99
horizon_sessions     = 10
regulatory_capital   = false
osfi_required_metric = false
```

No report may shorten this to “OSFI VaR”, “regulatory VaR”, or “capital VaR”.

### Primary estimator: direct deterministic ten-day historical simulation

For an as-of session, frozen current portfolio, and `n` aligned one-day factor log
return vectors:

1. Select the latest 1,250 eligible aligned one-day returns under the existing
   point-in-time rules.
2. Construct every valid consecutive ten-session vector:

   ```text
   R_i(10) = r_i + r_(i+1) + ... + r_(i+9)
   ```

3. A gap or ineligible observation invalidates every ten-session window crossing it.
   No missing observation may be bridged, filled, or treated as zero.
4. Apply the complete joint ten-day vector to current total-return-equivalent scenario
   values:

   ```text
   P*_i,j = approved_current_mark_j × exp(R_i,j(10))
   ```

   `P*` extends the accepted Release 1 convention: it is the synthetic terminal value
   that produces the modeled total shareholder return, not a forecast of an
   unadjusted exchange close around a split or dividend. No separate scenario dividend
   cash is added, which prevents double counting.
5. Revalue the frozen long/short cash-equity portfolio exactly. Settled cash remains
   unchanged. Securities-borrow cost, financing, cash yield, tax, and unsettled trades
   remain excluded unless a later scope decision adds their positions and data.
6. Store signed scenario P&L with gains positive and define loss as `-P&L`.
7. Give each observed ten-day window equal weight and apply the project's accepted
   left-continuous weighted VaR algorithm.
8. Retain the scenario start/end sessions, every component daily observation, action
   lineage, weight, P&L, loss, quantile boundary, and sample-limitation diagnostics.

This estimator uses no random number generator and has no Monte Carlo numerical error.

The management realization is different from the synthetic scenario value. Ten-day
frozen-position HPL must extend the accepted raw-close-plus-explicit-actions process
across all ten sessions: splits change share quantity without P&L; cash dividends
create cash for longs and obligations for shorts; actions use only as-of-eligible
terms; and missing or ambiguous terms fail closed. Rights, mergers, delistings, or
defaults require an accepted treatment before affected paths may be used. Equity and
FX valuation cut-offs must be aligned under an accepted multi-currency policy. The
report must state the excluded carry and financing terms above.

### Exact sample arithmetic

With 1,250 consecutive daily return vectors:

```text
number of overlapping ten-day windows = 1,250 - 10 + 1 = 1,241
weight per window                     = 1 / 1,241
                                       ≈ 0.000805802
                                       ≈ 0.0805802%
99% tail probability mass             = 1,241 × 1% = 12.41 windows
VaR boundary                           = ceil(0.99 × 1,241)
                                       = 1,229th ascending loss
                                       = 13th-worst observed loss
```

If a companion 99% ES is requested from the same scenarios, its exact empirical tail
contains the 12 worst windows plus 41% of the 13th-worst boundary window, divided by
12.41. The small effective tail must be disclosed prominently.
Because overlapping tail windows can be repeated views of one market episode, the
report must also count distinct tail clusters and show their date ranges.

### Why ordinary bootstrap Monte Carlo is not the primary estimator

Sampling 500,000 times with replacement from the 1,241 already constructed ten-day
windows does not create new market outcomes. It repeats each window about:

```text
500,000 / 1,241 ≈ 402.9 times on average
```

The bootstrap can estimate sampling uncertainty, but it cannot increase the historical
tail information beyond 12.41 empirical 1% tail windows. The deterministic empirical
quantile is therefore the primary point estimate.

Square-root-of-ten scaling of one-day VaR is also not the primary estimator. It relies
on independent, identically distributed increments and stable variance. It may be
reported only as a clearly labeled benchmark diagnostic. OSFI explicitly prohibits
shorter-horizon scaling for the IMA ten-day ES base calculation.

### FHS as an optional ten-step challenger

A recursive ten-step FHS challenger is materially different from resampling completed
ten-day windows:

1. fit each accepted conditional-volatility model as of the forecast date;
2. for each path day, sample one complete same-date standardized-residual row;
3. update every conditional variance recursively;
4. generate the joint return vector for that path day;
5. repeat for ten sessions and compound the returns; and
6. value the frozen portfolio at the terminal node.

With roughly 1,250 residual rows, the path space is approximately `1,250^10`, so
500,000 paths can be distinct combinations. This creates synthetic paths but not new
shock values. Its result depends on GJR-GARCH dynamics, residual exchangeability, and
the chosen treatment of serial dependence. It is therefore a challenger, not the
default cash-equity ten-day VaR.

FHS may be promoted only if held-out evidence shows stable incremental value over
direct ten-day HS in coverage, independence, quantile score, tail severity,
responsiveness, and model-risk cost. Scenario count controls numerical precision; it
does not cure parameter or distribution uncertainty.

## Accuracy and effectiveness framework

### Separate the one-day regulatory tests from the ten-day management tests

The following ledgers must never be pooled:

| Ledger | Forecast | Realization | Primary use |
|---|---|---|---|
| OSFI institution backtest | One-day 99% VaR | One-day APL and HPL | Regulatory IMA traffic light |
| OSFI desk backtest | One-day 97.5% and 99% VaR | One-day APL and HPL | Desk IMA eligibility |
| OSFI PLA | Daily RTPL | Daily HPL | Desk model/valuation adequacy |
| Management ten-day | Ten-day 99% VaR | Frozen-position HPL over the next ten eligible sessions | Internal model assessment |

### Ten-day management validation

Issue a forecast each session and seal it before outcomes are available. Realize it
after the tenth following eligible market session using the positions frozen at the
forecast as-of. The validation package must report:

- raw/public exceptions and exact equality treatment;
- observed versus expected exception frequency with confidence intervals;
- quantile score, breach severity, maximum loss/VaR ratio, and tail concentration;
- responsiveness across calm, volatile, crisis, and name-specific event regimes;
- direct-HS comparisons with analytical, square-root-of-time, and recursive-FHS
  challengers;
- sensitivity to 750, 1,250, and full-history windows where available;
- sensitivity to overlapping and ten staggered non-overlapping forecast cohorts;
- sampling uncertainty from a dependence-preserving block bootstrap used for
  intervals, never to replace the point estimator; and
- estimation-error-aware or dependence-robust multi-period tests before any formal
  inference claim.

Consecutive ten-day outcomes share nine daily returns. Standard iid Kupiec or
Christoffersen reference distributions and the OSFI one-day traffic-light table must
not be applied to that overlapping exception series without an accepted dependence
adjustment. The report must distinguish statistical non-rejection from proof of model
accuracy.

### Effectiveness decision

No single backtest statistic promotes a model. The owner reviews:

1. data and valuation integrity;
2. exception frequency and clustering;
3. quantile/tail loss scores;
4. stability across windows and regimes;
5. uncertainty and effective sample size;
6. concentration and stress coverage;
7. operational reproducibility and explainability; and
8. model complexity relative to demonstrated incremental value.

## Required project changes after acceptance

The table below is an implementation impact specification, not current behavior.

| Area | Current Release 1 | Proposed post-R1 change |
|---|---|---|
| Product claim | Internal research; no regulatory claim | Retain that claim; add separately labeled OSFI research profiles and an external approval/submission gate |
| Regulatory perimeter | None | Institution type/status, supervisor(s), legal entity, prudential consolidation scope, cross-entity offset rules, reporting currency, book, desk, approach, and rule-set records |
| Currency | USD only | CAD or institution reporting currency plus FX risk/hedges and aligned equity/FX valuation cut-offs as applicable |
| Positions | US equities, ETFs, USD cash | Keep instruments initially; add regulatory book/desk and ETF/fund look-through classifications |
| Security master | Price/action identity | Add issuer/obligor legal entity, economy, sector, global market cap in CAD, index/fund status, rating, maturity treatment, listing/real-price evidence, defaults, and delistings |
| Calendars | `US_EQUITIES`, one day | Ten consecutive eligible sessions; later multi-market calendar policy if Canadian-listed assets enter scope |
| Returns | One-day adjusted log returns | Direct overlapping ten-session vectors with complete-window lineage; separate OSFI current/stress histories |
| Valuation | Current, one-day total-return-equivalent scenario value, one-day frozen HPL | Extend `P*` to terminal ten-day scenario value; exact ten-day raw-close/action HPL; aligned FX; independent price-verification/prudent-valuation evidence; APL and RTPL for IMA |
| Risk methods | Internal VaR/ES models | Add deterministic management 10-day HS, SA SBM/DRC/RRAO, optional IMA ES/SES/DRC |
| FHS | One-step residual-row resampling | Preserve one-step R1; add a separate recursive ten-step challenger only |
| Backtesting | One-day internal HPL ledger | Add OSFI institution/desk APL/HPL and PLA ledgers plus an overlap-aware ten-day management ledger |
| Identity | One daily-risk purpose/horizon | Include profile, purpose, horizon, reporting currency, regulatory rule-set/version, capital approach, supervisor, legal entity, prudential perimeter, book/desk, supported coverage, approval reference, and claim status |
| Schemas/keys | Model/method/confidence oriented | Add every material profile/horizon/purpose/supervisor/perimeter/coverage discriminator to affected primary keys, or enforce exactly one compatible profile per calculation; no cross-profile or cross-perimeter aggregation |
| Configuration | One accepted R1 shape | Separate strict profile blocks; no generic horizon switch that silently changes semantics |
| Artifacts | Risk/backtest/report artifacts | Add supported-coverage status, SA-reference components, IMA-methods components, regulatory eligibility, BCAR component reconciliation, source-rule citations, approval references, and claim-status banners |
| Governance | Research promotion and audit | Add model inventory/rating, owner/developer/validator, intended use, limitations, approvals, changes, monitoring, exceptions, and regulatory source review |
| Testing | R1 deterministic/statistical suites | Add independent cash-equity SA fixtures, direct-ten-day arithmetic, overlap/gap/action/FX-cut-off tests, ES/LH/stress/RFET/NMRF/DRC/PLA fixtures, perimeter/profile collisions, partial-coverage claims, and wording tests |

### Proposed calculation identity

Every calculation has exactly one purpose profile. At minimum its deterministic
identity includes:

```text
risk_profile_id
purpose
horizon_sessions
confidence_levels
reporting_currency
regulatory_rule_set_id
capital_approach
supervisor_id
legal_entity_id
prudential_perimeter_id
regulatory_book_id
trading_desk_id
supported_coverage_status
approval_reference_id
claim_status
```

Fields that do not apply to a non-regulatory profile are omitted under a discriminated
schema; they are not filled with ambiguous nulls. A calculation cannot contain both
management VaR and regulatory capital outputs.

### Proposed rule-set registry

The first regulatory identifier is immutable:

```text
OSFI_CAR_2026_CH9_2025_09_11
```

It records source URL, publication date, effective date, paragraph mapping, BCAR
version, implementation interpretation, approval status, and checksum. OSFI CAR 2027
is still a draft as of this proposal date and may be monitored but cannot replace the
controlling identifier until its final text is published, reviewed, accepted, and
versioned.

## Delivery sequence

1. **DR-08 decision and applicability record** — resolve legal entity, regulator,
   reporting currency, book/desk scope, and accepted claims as a separate post-R1
   proposal; accepted D106 forbids it from superseding the Release 1 baseline.
2. **Management ten-day metric** — deterministic direct HS, terminal valuation,
   overlap-aware ledger, report labels, and independent fixtures.
3. **OSFI cash-equity SA rules reference** — regulatory data taxonomy, equity/FX SBM,
   standardized DRC, RRAO eligibility, component RWA, and BCAR line-item
   reconciliation. This is not institution-wide SA until the complete confirmed
   market-risk perimeter is covered.
4. **OSFI IMA cash-equity methods research** — one-day APL/HPL/RTPL, desk tests, PLA,
   RFET/NMRF, 97.5% ES/liquidity horizons/stress, and internal DRC feasibility.
5. **External readiness gate** — independent validation, internal audit, legal and
   regulatory interpretation, operational controls, parallel run, OSFI approval, and
   filing governance. Only this external process can authorize a compliance or
   regulatory-capital-use claim.

The management metric may be delivered before SA for learning or internal use, but it
must never be presented as a substitute for SA.

## Decision disposition

- **D076 — Withdrawn/Superseded 2026-08-08** — Preserve the accepted one-day Release 1 baseline. Treat Canadian
  regulatory alignment as a proposed post-Release-1 scope unless the owner explicitly
  reopens and supersedes the baseline.
- **D077 — Proposed** — Pin Canadian bank regulatory research to
  `OSFI_CAR_2026_CH9_2025_09_11`, subject to an institution-owned applicability and
  prudential-perimeter record, including any SMSB notice or dual OSFI/CIRO perimeter.
  Monitor, but do not implement as final, the draft 2027 CAR.
- **D078 — Proposed** — Implement and independently reconcile the supported cash-equity/FX SA
  components before any Canadian rules-alignment claim. Never claim institution-wide
  SA or BCAR readiness until every applicable market-risk position and aggregation in
  the confirmed prudential perimeter is covered.
- **D079 — Proposed** — Treat IMA as optional cash-equity methods research that never replaces
  SA and cannot be used for regulatory capital without complete institutional
  integration, the 50% coverage test, desk eligibility, and explicit OSFI approval.
- **D080 — Withdrawn/Superseded 2026-08-08** — Add 99% ten-business-day VaR only as
  `MANAGEMENT_HS_10D_99`, with explicit non-regulatory status.
- **D081 — Withdrawn/Superseded 2026-08-08** — Use direct, deterministic, equally weighted overlapping ten-session
  historical scenarios as the primary management estimator; prohibit square-root-of-
  time and ordinary resampling bootstrap as the production point estimator. Extend
  the accepted total-return-equivalent `P*` convention to ten days and use separate
  raw-close-plus-actions HPL for realization, with exact exclusions and FX cut-offs.
- **D082 — Withdrawn/Superseded 2026-08-08** — Permit recursive ten-step FHS only as a separately identified challenger
  whose complexity requires incremental held-out evidence.
- **D083 — Withdrawn/Superseded 2026-08-08** — Preserve one-day APL/HPL VaR backtesting and PLA for OSFI IMA; evaluate
  management ten-day VaR in a separate overlap-aware ledger.
- **D084 — Proposed** — Add institution/SMSB status, the prudential perimeter,
  reporting-currency/FX, issuer taxonomy, fund look-through, RFET, 2007–09-capable
  stress history, ten-year DRC history, independent-price-verification evidence, and
  APL/HPL/RTPL data needed by the selected profile; fail closed on missing required
  fields.
- **D085 — Proposed** — Put purpose profile, horizon, rule set, reporting currency, approach,
  supervisor, legal entity, prudential perimeter, book/desk, supported-coverage
  status, approval reference, and claim status in deterministic identity and every
  affected key, artifact, report, and comparison boundary.
- **D086 — Proposed** — Prohibit “OSFI compliant”, “regulator approved”, “regulatory capital
  model”, or filing-eligible claims until the full applicable calculation, governance,
  reconciliation, independent validation/audit, and external approval gates pass.

D076 and D080–D083 are withdrawn and superseded. Only D077–D079 and D084–D086 remain
proposed; none has Release 1 or implementation effect.

## Alternatives considered

### Replace Release 1 with one ten-day regulatory VaR

Rejected. It destroys the accepted one-day control/backtest design and incorrectly
uses a legacy VaR metric as current Canadian FRTB capital.

### Add only `horizon_sessions: 10`

Rejected. Horizon changes affect return construction, scenario generation, valuation,
corporate actions, backtesting dependence, identities, schemas, reports, performance,
and evidence. It also omits SA, ES, DRC, PLA, RFET/NMRF, FX, and governance.

### Make 500,000 bootstrap draws the ten-day cash-equity baseline

Rejected. Resampling a finite set of completed ten-day windows adds duplicates, not
tail information. Recursive FHS can create synthetic paths but is a different,
assumption-heavy model.

### Implement IMA first

Rejected. SA is mandatory for every in-scope institution, remains required alongside
IMA, and is the fallback when a desk is not eligible.

### Claim generic “Canadian compliance”

Rejected. OSFI and CIRO have different perimeters, and institution-specific
designations, approvals, controls, systems, and reporting cannot be inferred from a
standalone research repository.

## Retained-proposal acceptance evidence

Before D077–D079/D084–D086 can become accepted post-Release-1 design:

- owner confirms OSFI, rather than CIRO or another regime, is the target;
- owner confirms institution/SMSB status, legal entity, prudential consolidation
  perimeter, any simultaneous CIRO perimeter, reporting currency, trading-book and
  desk assumptions;
- owner confirms the ten-day exclusions for financing, securities borrow, cash yield,
  tax, and unsettled trades, plus the equity/FX valuation cut-off;
- owner confirms whether the intended end state is management risk, cash-equity SA
  rules reference, BCAR production support, or an eventual IMA application;
- every retained proposed decision is accepted, amended, or rejected explicitly;
- authoritative and derived documents are synchronized without changing accepted R1
  semantics accidentally;
- non-executable examples have no schema conflict with R1;
- links, IDs, terminology, and the offline HTML pass validation;
- an independent design audit reviews the complete changed package; and
- a new scoped baseline and change-control sequence is established for any accepted
  post-R1 addition.

Application acceptance later requires synthetic hand-calculated regulatory fixtures,
future-data exclusion, scenario reproducibility, sign/quantile tests, independent
reference calculations, BCAR reconciliation, statistical uncertainty evidence,
performance evidence, model validation, and audit.

## Future owner decision requested

To accept the narrowed recommendation in a future post-Release-1 decision:

> Accept retained DR-08 decisions D077–D079 and D084–D086 as the post-Release-1
> Canadian regulatory research design. Keep D076 and D080–D083 withdrawn and
> superseded, preserve accepted Release 1, and keep every compliance, filing,
> institution-wide SA, or regulatory-capital-use claim externally gated.

The owner must separately provide or approve the institution/SMSB status, legal entity,
prudential and any CIRO perimeter, reporting currency/cut-offs, book/desk perimeter,
intended end state, and delivery order before implementation planning.

## Sources

### Controlling and official

- OSFI, [CAR 2026 — Chapter 9, Market Risk](https://www.osfi-bsif.gc.ca/en/guidance/guidance-library/capital-adequacy-requirements-car-2026-chapter-9-market-risk),
  published 2025-09-11, effective November 2025 / January 2026.
- OSFI, [2026 Basel Capital Adequacy Reporting instructions](https://www.osfi-bsif.gc.ca/en/data-forms/reporting-returns/filing-financial-returns/financial-reporting-instructions/2026-basel-capital-adequacy-reporting-bcar).
- OSFI, [SMSB Capital and Liquidity Requirements 2026](https://www.osfi-bsif.gc.ca/en/guidance/guidance-library/small-medium-sized-deposit-taking-institutions-smsbs-capital-liquidity-requirements-guideline-2026).
- OSFI, [Assessment of Regulatory Capital Models for Deposit-Taking
  Institutions](https://www.osfi-bsif.gc.ca/en/guidance/guidance-library/assessment-regulatory-capital-models-deposit-taking-institutions).
- OSFI, [Internal Capital Adequacy Assessment Process (ICAAP) for Deposit-Taking
  Institutions](https://www.osfi-bsif.gc.ca/en/guidance/guidance-library/internal-capital-adequacy-assessment-process-icaap-deposit-taking-institutions-guideline-2010).
- OSFI, [Enterprise-Wide Model Risk Management for Deposit-Taking Institutions
  (2017)](https://www.osfi-bsif.gc.ca/en/guidance/guidance-library/enterprise-wide-model-risk-management-deposit-taking-institutions-guideline-2017).
- OSFI, [Guideline E-23 — Model Risk Management (2027)](https://www.osfi-bsif.gc.ca/en/guidance/guidance-library/guideline-e-23-model-risk-management-2027),
  final guideline effective 2027-05-01.
- OSFI, [Draft CAR 2027 letter](https://www.osfi-bsif.gc.ca/en/guidance/guidance-library/draft-capital-adequacy-requirements-guideline-2027-letter)
  and [draft Chapter 9](https://www.osfi-bsif.gc.ca/en/guidance/guidance-library/capital-adequacy-requirements-car-2027-chapter-9-market-risk);
  consultation closed, not controlling as of 2026-07-29.
- BCBS, [Basel Framework MAR33 — IMA capital requirements](https://www.bis.org/basel_framework/chapter/MAR/33.htm)
  and [MAR32 — backtesting and PLA](https://www.bis.org/basel_framework/chapter/MAR/32.htm).
- CIRO, [Investment Dealer and Partially Consolidated Rules](https://www.ciro.ca/sites/default/files/2026-01/IDPC-Rules-080126-EN.pdf),
  consulted only to identify the separate dealer perimeter.

### Methodology and validation

- Francis X. Diebold, Andrew Hickman, Atsushi Inoue, and Til Schuermann,
  [“Converting 1-Day Volatility to h-Day Volatility: Scaling by Root-h is Worse
  Than You Think”](https://econpapers.repec.org/paper/woppennin/97-34.htm), 1997.
- Giovanni Barone-Adesi, Kostas Giannopoulos, and Les Vosper,
  [“Backtesting Derivative Portfolios with Filtered Historical
  Simulation”](https://doi.org/10.1111/1468-036X.00175), *European Financial
  Management* 8(1), 2002.
- Sander Barendse, Erik Kole, and Dick van Dijk,
  [“Backtesting Value-at-Risk and Expected Shortfall in the Presence of Estimation
  Error”](https://doi.org/10.1093/jjfinec/nbab008), *Journal of Financial
  Econometrics* 21(2), 2023.
- Dimitris N. Politis and Joseph P. Romano,
  [“The Stationary Bootstrap”](https://statistics.stanford.edu/technical-reports/stationary-bootstrap),
  1993 working paper; later published in *Journal of the American Statistical
  Association* 89(428), 1994.
- Peter F. Christoffersen, [“Evaluating Interval
  Forecasts”](https://doi.org/10.2307/2527341), *International Economic Review*
  39(4), 1998.
- Paul H. Kupiec, [“Techniques for Verifying the Accuracy of Risk Measurement
  Models”](https://doi.org/10.3905/jod.1995.407942), *Journal of Derivatives* 3(2),
  1995.
- BCBS, [1996 Market Risk Amendment](https://www.bis.org/publ/bcbs24.htm),
  a superseded standard retained only to explain the historical origin of the requested
  ten-day 99% management metric.
