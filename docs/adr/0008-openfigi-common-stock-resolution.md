# ADR-0008: OpenFIGI Common-Stock Resolution

- Status: Accepted
- Date: 2026-08-09
- Accepted: 2026-08-09
- Activation: Governs M2-001 and later Release 1 acquisition behavior
- Deciders: Project owner, Codex
- Related decisions: D028, D089–D093, D102, D104–D105, D111, D159–D160
- Supersedes: the user-entered ETF portion of D028/DR-09 for Release 1 and the
  Tiingo-only resolution interpretation of D090; it does not change Tiingo's sole
  price/action-provider role

## Context

M2-001 qualification inspected Tiingo's current official EOD documentation, stable
daily supported-ticker catalog, metadata schema, beta search warning, developer rules,
pricing, and terms. The stable catalog supplies ticker, exchange, broad asset type,
price currency, and coverage dates. Stable EOD metadata supplies ticker, name,
exchange, description, and coverage dates. These sources can reject non-USD, OTC,
mutual-fund, unavailable, inconsistent, and preferred-symbol cases, but their only
asset classes are `Stock`, `ETF`, and `Mutual Fund`.

That taxonomy cannot prove the accepted distinctions between common stock and an ADR,
preferred, or closed-end fund; nor can it separate an ETF from an ETN or identify a
leveraged/inverse ETF. Tiingo's search endpoint exposes active and identifier fields but
is explicitly early beta and not recommended for production. It exposes the same broad
asset classes and therefore does not close the subtype gap even if beta use were
allowed. ADR-0006 required D090 to be amended before implementation if this exact
qualification failed.

OpenFIGI v3 is a stable public mapping API with composite/share-class FIGIs and explicit
instrument metadata including `Common Stock`, `ADR`, `Closed-End Fund`, `Preferred`,
and `Depositary Receipt`. FIGI identifiers and related descriptions are published for
open use. Anonymous mapping is sufficient for the accepted 100-symbol ceiling under a
bounded, preflighted request policy and requires no second user credential.

## Decision

Release 1 adopts `OPENFIGI_TIINGO_COMMON_STOCK_RESOLUTION_V1`:

1. OpenFIGI v3 is the explicit identity and instrument-taxonomy reference. Tiingo
   `TIINGO_EOD_V1` remains the sole source for EOD raw/adjusted prices, returns,
   dividends, and splits.
2. An ordinary user-entered ticker proceeds only when the sealed OpenFIGI response has
   exactly one compatible US equity mapping classified as both `securityType = Common
   Stock` and `securityType2 = Common Stock`, with a non-null composite FIGI, and the
   Tiingo stable catalog plus stable EOD metadata independently establish exactly one
   active USD US-listed `Stock` interval with matching provider symbol and exchange
   evidence.
3. The canonical `security_id` derives from the OpenFIGI composite FIGI. Provider
   symbol, Tiingo interval, OpenFIGI FIGIs, both response digests, both retrieval
   instants, endpoint-schema versions, and the resolution-policy version remain in
   immutable lineage. Ticker is still descriptive intent, never durable identity.
4. ADRs/depositary receipts, preferreds, closed-end funds, mutual funds, ETFs/ETPs,
   ETNs, derivatives, units, rights, warrants, unknown classes, OTC or non-US listings,
   non-USD instruments, multiple mappings, missing FIGIs, ticker-history
   discontinuities, and cross-source inconsistencies fail closed before price
   acquisition. No name heuristic, ticker guess, beta field, silent substitution, or
   user self-classification repairs missing taxonomy.
5. User-entered ETFs/ETPs are deferred until a governed source can distinguish ETF from
   ETN and explicitly identify leveraged/inverse structure. This is a deliberate
   Release 1 scope reduction, not a hidden limitation.
6. SPY is retained only as the accepted, separately pinned
   `BROAD_US_EQUITY_BENCHMARK_V1` system input. Its canonical identity pins OpenFIGI
   composite FIGI `BBG000BDTBL9` and Tiingo provider symbol `SPY`; every acquisition
   still revalidates current Tiingo availability and compatible OpenFIGI evidence.
   SPY cannot be supplied through the ordinary user-instrument path under this policy.
7. OpenFIGI Release 1 access is anonymous and sends only bounded mapping jobs. The
   application neither requests nor stores an OpenFIGI account or API key. If anonymous
   limits cannot finish the complete resolution set inside the 15-minute workflow
   ceiling, preflight fails before partial acquisition.
8. Amounts, weights, analytics, results, Tiingo credentials, browser state, and local
   paths are sent to neither reference source. Only canonical ticker/exchange mapping
   intent reaches OpenFIGI; only provider symbols/date ranges reach Tiingo.
9. Both sources are mandatory for ordinary resolution. Their typed timeout, TLS,
   redirect, rate-limit, malformed, oversized, ambiguity, and inconsistency failures
   preserve attempts and do not fall back to the other source or to cached unsealed
   metadata.
10. Tiingo catalog parsing validates the exact archive, member, header, row bound, and
    every row's shape plus non-empty ticker selector before selection. Complete field,
    date, support, uniqueness, interval, and metadata-agreement checks apply to every
    exact requested ticker. Incomplete non-key fields on unrequested rows are ignored;
    they are neither repaired nor retained and cannot affect requested-symbol evidence.
11. The local API projects a terminal required-source failure through
    `LOCAL_PROVIDER_FAILURE_PRESENTATION_V1`: the exact OpenFIGI mapping, Tiingo
    catalog, or authenticated Tiingo metadata stage is retained together with a safe
    credential/rate/network/TLS/provider-availability/response-invalid category.
    Classification uses typed attempt evidence only. Provider status details, bodies,
    request identifiers, and credentials remain internal and never enter the public
    response or browser presentation.

The existing no-provider-mixing rule continues to mean one coherent Tiingo
price/action vintage. The OpenFIGI/Tiingo cross-check is a declared two-source security
resolution policy, never price mixing or silent provider fallback.

## Consequences

### Positive

- Common-stock support is exact and uses a durable open identifier rather than ticker
  or name inference.
- The ordinary user still supplies only ticker, weight, and portfolio amount after the
  accepted one-time Tiingo setup; no OpenFIGI account is needed.
- ADR, preferred, fund, and ambiguous mappings fail before licensed price acquisition.
- Tiingo price/action lineage, correction behavior, and personal-use licensing remain
  unchanged.

### Negative or limiting

- User-entered ETFs, including ordinary broad-market ETFs, are unavailable in Release
  1 even though earlier accepted design included them.
- Resolution has two external availability/rate-limit dependencies and must record two
  safe response lineages.
- SPY requires a narrow system-only exception and explicit isolation tests.
- A future ETF-capable release needs a new qualified taxonomy source or provider,
  decision update, licensing review, policy version, and contract evidence.

## Verification

- synthetic exact-common-stock success with stable composite/share-class FIGIs;
- zero/multiple/missing-FIGI and cross-source ticker/exchange/interval mismatch;
- explicit ADR, preferred, closed-end-fund, mutual-fund, ETP/ETF, ETN, derivative,
  unit/right/warrant, OTC, non-US, non-USD, and unknown-class rejection;
- user SPY rejection plus pinned system-SPY success and identity mismatch failure;
- response-order invariance and both-source raw/canonical digest lineage;
- anonymous OpenFIGI batching/quota preflight for 1 and 100 symbols;
- typed auth/rate-limit/timeout/TLS/redirect/malformed/oversized failures for each
  applicable source, with no secret or raw licensed bytes in committed fixtures;
- valid requested rows remain resolvable when unrelated catalog rows have incomplete
  non-key fields, while an incomplete requested row or missing selector fails closed;
- proof that outbound payloads contain no amount, weight, analytics, results, Tiingo
  token, environment value, browser state, or private path; and
- downstream calculation/report tests with network access denied after sealing.

## Reversal plan

Keep `SecurityResolver` and `AcquisitionPort` provider-neutral. A later accepted policy
may add exact ETF support or select another source behind those ports. Existing sealed
resolution records retain their policy/source versions and remain readable; they are
never relabeled under a newer taxonomy policy.

## References

- [Tiingo EOD documentation](https://www.tiingo.com/documentation/end-of-day)
- [Tiingo search documentation](https://www.tiingo.com/documentation/utilities/search)
- [Tiingo symbology](https://www.tiingo.com/documentation/appendix/symbology)
- [Tiingo developer program](https://www.tiingo.com/documentation/appendix/developers)
- [OpenFIGI v3 API documentation](https://www.openfigi.com/api/documentation)
- [OpenFIGI terms of service](https://www.openfigi.com/docs/terms-of-service)
