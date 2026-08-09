# M1-001: Domain Primitives Implementation Plan

- Work item: **M1-001**
- Status: **COMPLETE — final gates and focused independent re-audit pass**
- Started: 2026-08-09
- Development baseline: `15c96cc4388564868fe15abee900616dc870b490`
- Confirmed design baseline: `b4aed678ebe3ca518fb6676eb991702894fe9047`
- Design-gate closure: `4c5e47693f6482d781bb1bbb23886044d5606b65`
- Governing decisions: D031, D032, D067, owner-accepted D108, and accepted M1-001

## Outcome

Create the smallest internal `domain` foundation that gives later contracts one
deterministic meaning for US-equity sessions, timezone-aware instants, exact source
decimals, business identifiers, canonical JSON identity preimages, SHA-256 content
identifiers, and order-independent business collections.

This work establishes meaning and identity only. It performs no acquisition,
portfolio construction, valuation, risk calculation, simulation, backtesting, API,
CLI, persistence, reporting, or browser behavior.

## Why this precedes market models

A statistically correct model can still produce an invalid result if it receives a
holiday as a trading day, assumes a fixed close through daylight-saving time, rounds a
source price, hashes two equivalent decimals differently, treats a mutable ticker as a
key, or depends on input row order. M1-001 removes those ambiguities before portfolio,
market-snapshot, valuation, and model contracts are executable.

## Accepted implementation boundary

### `domain/market_time.py`

- Wrap only the qualified `exchange-calendars==4.13.2` `XNYS` calendar behind the
  project identity `US_EQUITIES`.
- Under owner-accepted D108, construct it explicitly for `1970-01-01` through
  `2100-12-31`; never inherit the provider's wall-clock-relative default range.
- Expose the exact immutable version token
  `US_EQUITIES:XNYS:1970-01-01:2100-12-31:exchange-calendars:4.13.2`, containing the
  project ID, wrapped calendar, fixed bounds, provider, and exact provider version.
- Represent one immutable regular session with its session date and official UTC open
  and close instants.
- Validate session labels; expose inclusive session ranges and immediate previous/next
  sessions with explicit session-input semantics.
- Accept only timezone-aware `datetime` instants, normalize comparisons to UTC, parse
  aware ISO/RFC-3339 input, and serialize canonical UTC instants with exactly six
  fractional digits and `Z`.
- Validate an ordinary daily boundary by exact instant equality with the calendar's
  official close, including scheduled early closes.
- Fail dates outside the fixed construction domain and navigation before the first or
  after the last actual session with stable project `ValueError`; treat inside-domain
  weekends/holidays as non-sessions. Calendar support never implies price availability.
- Convert wrapped-library timestamps to standard-library `datetime`; project code does
  not import Pandas.

### `domain/decimal_values.py`

- Accept exact source values only as `str` or `Decimal`; reject binary floats, integers,
  booleans, empty text, and text with surrounding whitespace.
- Reject NaN and both infinities.
- Preserve the exact finite decimal value without calculation rounding.
- Serialize the canonical minimal non-exponent form, remove trailing fractional
  zeros, and normalize every signed zero to `"0"`.

Lexical amount/price/weight precision and positivity rules belong to the later schema
that owns each field; this primitive does not invent them.

### `domain/identifiers.py`

- Require strings, normalize them to Unicode NFC, then require a non-empty value.
- Reject surrounding Unicode whitespace and Unicode control characters instead of
  trimming or repairing them.
- Preserve business-identifier case exactly.
- Provide a separate descriptive-ticker canonicalizer that uppercases only after the
  same validation. It does not resolve a ticker, impose a listing grammar, or make the
  ticker a key.

### `domain/canonical.py`

- Convert validated JSON-shaped values using the accepted canonical scalar encodings:
  exact decimals, aware instants, dates, finite binary64 values, strings, integers,
  booleans, and null.
- Sort object keys lexicographically, preserve array order, emit no insignificant
  whitespace or byte-order mark, encode UTF-8, and place no trailing line feed in an
  identity preimage.
- Reject non-string object keys, non-finite floats, naive datetimes, invalid Unicode,
  and unsupported Python objects.
- Derive `sha256-<64-lowercase-hex>` from the canonical UTF-8 preimage.
- Provide a generic stable order helper that evaluates each caller-supplied business
  key once, sorts by that key, and rejects duplicate keys. Canonical JSON itself never
  guesses the semantic order of an unordered business collection.

Schema-specific field sets, nullability, enums, snapshot payloads, and physical JSON
documents are owned by M1-002 and later bounded items. M1-001 therefore does not create
an executable public schema.

## Failure behavior

All invalid inputs fail deterministically and are never trimmed, rounded, aggregated,
filled, repaired, or silently reordered. M1-001 uses `ValueError` with stable,
field-neutral messages. M1-002 owns the accepted typed status/error vocabulary and will
map these primitive failures at the contract boundary; M1-001 does not pre-empt that
public decision.

## Files and ownership

The bounded change may create or update only:

- `src/equity_risk_engine/domain/__init__.py`;
- `src/equity_risk_engine/domain/market_time.py`;
- `src/equity_risk_engine/domain/decimal_values.py`;
- `src/equity_risk_engine/domain/identifiers.py`;
- `src/equity_risk_engine/domain/canonical.py`;
- focused unit/integration tests and one synthetic JSON fixture under `tests/`;
- M1-001 status and implementation descriptions in affected planning, architecture,
  engineering, index/map, and offline-reference documentation.

The package root will not re-export the new symbols. This avoids declaring a Release 1
public API before the later versioned schema/API items own one.

## Test-first verification

The committed synthetic fixture and focused tests must prove:

1. the US Independence Day observation is not a session;
2. official UTC open/close shifts across the March daylight-saving transition;
3. the 2026 post-Thanksgiving session uses its scheduled early close;
4. fixed support bounds, first/last actual sessions, outside-range dates, and terminal
   navigation have deterministic D108 behavior independent of the current date;
5. naive instants and a non-close boundary fail, while equivalent aware offsets compare
   as the same instant;
6. exponent, trailing-zero, very small, and negative-zero decimals canonicalize without
   rounding, while whitespace, non-finite values, and non-decimal Python numerics fail;
7. decomposed Unicode normalizes to NFC, identifier case remains unchanged, ticker
   metadata uppercases, and empty/whitespace/control values fail;
8. canonical JSON has exact bytes, key order, scalar forms, array order, and a fixed
   independently checked SHA-256 identifier;
9. reordering an unordered input collection produces the same ordered payload/hash,
   while a business-value change changes the hash and a duplicate order key fails;
10. unsupported objects, non-string keys, non-finite floats, invalid Unicode, and naive
   datetimes fail explicitly.

Verification order is: smallest focused test, all M1-001 tests, full Python test suite,
Ruff, strict MyPy, offline-document link/anchor/parse/render checks, clean-worktree
artifact inspection, and the mandatory independent read-only audit for this shared
cross-module contract foundation.

## Candidate verification evidence

- Test-first baseline: the first exact-decimal test collection failed because the
  bounded module did not exist.
- Smallest implementation check: 10 exact-decimal tests passed.
- Combined focused primitive check: 34 calendar/time/decimal/identifier/canonical tests
  passed before later failure-path hardening.
- Current full suite: 39 tests pass on qualified local CPython 3.13.5 after the D108
  regression was added.
- Coverage: 99.10% (reported as 99%) overall for the application package; all M1-001
  paths pass except two defensive provider/version invariants.
- Fixed identity: an independent Ruby JSON extraction plus system `shasum` confirms
  fixture digest `fc4b31a11284e097fa694cf3544cb4964955cf2bede904dc130f061a8f59a33f`.
- Quality: Ruff lint, Ruff format check, and strict MyPy pass; `uv lock --check` and
  `uv pip check` pass without manifest or lock changes.
- Offline reference: local source links/self-anchors/IDs pass, all 52 navigation links
  resolve to 52 sections, the M1-001 link activates the correct section, search isolates
  it, browser console errors are zero, external runtime resources are zero, and desktop
  plus 390-pixel responsive rendering has no page-level horizontal overflow.

The first mandatory audit correctly returned FAIL because the provider's omitted
construction bounds were clock-relative and leaked provider boundary errors, and
because DR-09 was editor-locked. The owner accepted D108 on 2026-08-09; the fixed-range
correction and regression tests now pass. DR-09 and the offline reference are
synchronized. The focused independent re-audit returned **PASS WITH LIMITATIONS** with
no findings; its only limitation is local execution on macOS/CPython 3.13.5, while the
accepted 3.11–3.14 and Linux matrix remains assigned to pinned CI for later evidence.

## Completion and stop condition

M1-001 satisfies its completion conditions: the implementation, tests, fixture,
synchronized Markdown, and offline HTML agree; every required local check passes; the
independent audit has no findings; and this bounded checkpoint commit preserves the
evidence. M1-002, provider connectivity, portfolio behavior, valuation, API/dashboard
runtime, and every market model remain unstarted in this commit. The owner's separate
instruction authorizes sequential Milestone 1 continuation only after this checkpoint
is committed and reported.
