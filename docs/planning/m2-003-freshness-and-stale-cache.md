# M2-003: Freshness, Correction, and Stale-Cache Consent

- Work item: **M2-003**
- Status: **COMPLETE — M2 suite/audit/checkpoint PASS 2026-08-09**
- Development baseline: `b6fe1626012134c94d33eec4b843f095c034484f`
- Governing decisions: D025, D089–D093, D109–D111, D113–D114, ADR-0006,
  ADR-0008
- Dependency boundary: no dependency or lock change is permitted

## Outcome

Enforce the accepted distinction between the latest provider-finalized market session,
the selected session's official close, the later forecast-seal instant, and the next
target-session open. Preserve immutable correction/replay lineage. Validate an exact
sealed cache artifact and expose it for consent only after a failed fresh acquisition,
only for the same provider policy and security scope, and only until the earlier
accepted age boundary.

M2-003 owns timing/freshness evaluation, acquisition correction classification, cache
manifest validation, and the exact pending-consent evidence. M2-004 owns provider raw
response sealing and canonical market-data tables/snapshots. M2-005 owns return history
and alignment. M2-007 owns HTTP translation. No financial model, valuation, live
provider call, credential access, licensed fixture, filesystem cache repository, or
public HTTP schema is created here.

## Exact D114 age and expiry semantics

`STALE_CACHE_MAX_AGE_V1` is enforced at exact aware instants in
`America/New_York`:

1. `completed_session_age` is the count of `US_EQUITIES` sessions strictly after the
   cached snapshot session through the latest session selected by
   `TIINGO_EOD_FINALIZED_SESSION_V1` at evaluation time.
2. `calendar_day_age` is the difference between the evaluation instant's Eastern
   calendar date and the cached snapshot session date.
3. Consent is valid only while both ages are at most three and seven respectively.
   The exclusive expiry instant is the earlier of the 20:15 Eastern cutoff on the
   fourth subsequent `US_EQUITIES` session and midnight Eastern beginning the eighth
   calendar day after the cached session.
4. Eligibility is checked when the candidate is offered and again when consent is
   recorded. Equality with the expiry instant is expired.
5. The pending candidate binds the exact snapshot, cached and latest finalized
   sessions, both exact ages, evaluation/expiry instants, provider policy, and the
   exact failed fresh-acquisition attempt/failure/remediation evidence.

This removes ambiguity at weekends, holidays, daylight-saving boundaries, the Tiingo
cutoff instant, and a delayed user response. It does not change the accepted maximums.

## Freshness and correction lineage

- The provider-finalization helper returns the exact cutoff instant for one accepted
  session and policy; the session selector uses the same helper so the boundary cannot
  drift between selection and cache expiry.
- A network snapshot lineage binds one completed acquisition attempt to its exact
  request, provider/freshness policy, security scope, finalized session, official
  market close, retrieval time, raw/canonical digests, and resulting snapshot ID.
- A later completed attempt for the identical acquisition request is `UNCHANGED_REPLAY`
  when canonical content is unchanged and must retain the same snapshot ID. Changed
  canonical content is `CORRECTION`, must create a different snapshot ID, and retains
  the prior attempt/snapshot references. The prior lineage is never mutated.
- Retrieval before the selected session's provider-finalization cutoff fails closed.

## Cache validation and consent

One cache entry names the exact canonical snapshot-payload digest through its
content-addressed snapshot ID, originating acquisition lineage, provider/freshness and
cutoff policies, calendar, security-scope fingerprint, session/close/retrieval times,
price provider, action provider, and complete/valid/sealed states. The versioned
`SEALED_SNAPSHOT_CACHE_MANIFEST_V1` digest covers that complete semantic manifest,
including the snapshot ID, and is recomputed at candidate consumption together with
the snapshot-payload digest. A valid payload cannot therefore be relabeled with a
different session, provider, scope, policy, lineage identity, or state without failing
the sealed-manifest check.

Before a candidate can be offered, validation proves:

1. the supplied canonical snapshot payload hashes to the recorded snapshot ID and the
   complete semantic manifest hashes to its recorded versioned manifest digest;
2. the entry is complete, valid, and sealed;
3. its policy, calendar, and canonical security scope match the failed current request;
4. price and corporate-action providers both equal the request's sole market-data
   provider;
5. the current request targeted the latest provider-finalized session at the fresh
   failure's evaluation instant;
6. an exact failed acquisition attempt exists for that current request and precedes
   the evaluation instant; and
7. the cached session is not future-dated and remains inside both D114 limits.

Corrupt, partial, invalid, unsealed, mixed-provider, mismatched-scope/policy, future,
expired, or failure-free cache paths return stable typed failures and never produce a
consent candidate. Consent preserves the exact pending object and adds its snapshot ID
to downstream financial references so fresh and stale paths cannot alias.

## Files and ownership

M2-003 may change only:

- `src/equity_risk_engine/acquisition/contracts.py` for the shared provider-cutoff
  instant helper;
- a new `src/equity_risk_engine/acquisition/freshness.py` contract module and acquisition
  exports;
- `src/equity_risk_engine/application/workflow.py` for exact, expiring candidate
  evidence;
- focused M2-003 acquisition/application tests and one synthetic fixture;
- D114, ADR-0006, directly affected contract/testing/planning sources, and the mandatory
  offline Design & Engineering Reference.

It must not modify raw/canonical market-row construction, valuation, returns,
persistence repositories, API handlers, browser UI, models, risk, backtesting,
reporting, dependencies, or lockfiles.

## Focused verification order

1. Retain the passing M2-001/M2-002 and M1 timing/workflow baselines.
2. Add failing pre/post-cutoff, forward-deadline, correction/replay, cache-validation,
   outage, age/expiry, delayed-consent, and provider-mixing tests.
3. Implement the smallest shared cutoff helper, freshness/cache contracts, and exact
   workflow expiry check that satisfy those tests.
4. Run only M1 acquisition/snapshot/workflow regressions plus M2-001–M2-003 tests.
5. Run changed-file Ruff, format, strict MyPy, diff/secret/artifact checks, affected
   Markdown/link checks, and rendered offline-HTML validation.

M2-003 is locally complete only when all focused evidence passes. It receives no item
commit, full suite, or item audit; those occur once after M2-008 under D109.

## Completion evidence

- 18 focused M2-003/workflow tests pass, including exact cutoff/forecast separation,
  correction versus unchanged replay, digest/state/policy/scope/provider rejection,
  fresh-failure binding, exclusive expiry, delayed consent, and a 2001 market-closure
  case in which the eighth-calendar-day boundary governs before the fourth later
  session.
- 103 M1 acquisition/snapshot/workflow plus M2-001–M2-003 focused regression tests
  pass.
- Changed-file Ruff formatting/checks and strict MyPy pass.
- Diff whitespace, secret-pattern, JSON/YAML parsing, Markdown link, and offline-HTML
  parser/anchor/external-resource checks pass.
- The self-contained HTML reference passes Chromium desktop and 390×844 responsive
  inspection with no document or diagram overflow and working D114 navigation.
- Per D109, no item commit, full suite, or item audit was performed. M2-004 is the next
  bounded item; one full suite, independent audit, and checkpoint remain deferred until
  M2-008 is locally complete.
