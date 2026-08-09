# M1-005: Provider-Neutral Resolution and Acquisition Contracts

- Status: **LOCALLY COMPLETE — nine focused tests and changed-file quality checks pass;
  retained for the single M1 close suite, audit, and checkpoint**
- Governing decisions: D089–D093 and D109
- Dependency: locally complete M1-004 package

## Outcome

Create internal provider-neutral records and ports for exact security resolution and
the nondeterministic `MARKET_DATA_ACQUISITION` boundary. Preserve the separation among
retail source intent, provider resolution, canonical provider-work request, physical
acquisition attempt, and later snapshot/calculation identities.

## Conservative identity boundary

The accepted design does not freeze public formats or preimages for `security_id`,
`provider_resolution_id`, `provider_policy_id`, or `acquisition_attempt_id`. M1-005
therefore treats those as required validated opaque identifiers supplied by the owning
adapter/policy and does not mint a public format. The internal acquisition request ID
is content-addressed over the accepted provider-only work payload: schema token,
complete provider-policy reference, calendar/session boundary, date range, and sorted
resolved symbol scope. It contains no amount, weights, result, credential, or transport
authentication.

## Resolution policy

One exact active, metadata-consistent, history-continuous, US-listed USD common equity
or ETF candidate may proceed. No candidate, multiple candidates, inactivity,
unsupported listing/currency/taxonomy, discontinuous history, or inconsistent metadata
fails with a stable item-local `FailureCode`. Leveraged/inverse ETFs retain
`COMPLEX_ETF_PATH_DEPENDENCE_WARNING`. The record retains all accepted provider
evidence and the exact M1-003 source-intent reference.

## Acquisition attempt policy

Canonical symbol scope is sorted independently of provider response order. Every
physical effort has a distinct caller-supplied attempt ID and retains the common
request ID. Raw bytes are never stored in the contract object; only their SHA-256
digest and safe bounded metadata remain. Canonical acquisition-record digest is
order-independent. This slice creates no `MarketSnapshot` or seal; M1-006/M1-007 own
those identities.

## Focused evidence and non-goals

Synthetic fixtures cover exact equity and complex-ETF matches; ambiguity, inactivity,
unsupported and discontinuous cases; request-order invariance; same-request retries;
response-byte permutations; canonical-content invariance; immutable attempts; and
secret/business-input exclusion. No live Tiingo adapter, credential, network, licensed
payload, cache, workflow/API, provider-specific persistence, valuation, model, or risk
behavior is added. D109 defers the full suite, audit, and checkpoint to M1 close.

Test-first collection failed with the expected missing-package error. The completed
focused suite passes all nine cases; changed Python files pass Ruff lint/format and
strict MyPy. A separate standard-library reconstruction confirms the fixture's exact
acquisition-request SHA-256 preimage independently of the production helper.
