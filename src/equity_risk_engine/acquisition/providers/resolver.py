"""Mandatory OpenFIGI/Tiingo exact common-stock resolution adapter."""

from collections.abc import Callable, Iterable, Mapping
from datetime import date
from typing import Protocol

from equity_risk_engine.acquisition.contracts import (
    AcquisitionContractError,
    ProviderCallAttempt,
    ProviderInstrumentClass,
    ProviderPolicyRef,
    ProviderRequestFailure,
    ProviderResolutionCandidate,
    ProviderResolutionRecord,
    ResolutionEndpointEvidence,
    ResolutionRequest,
    ResolutionSourceEvidence,
    require_supported_resolution_record,
    resolve_candidate,
)
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.quantity_portfolio import QuantityInstrumentType
from equity_risk_engine.domain.vocabulary import FailureCode

from .metadata import RESOLUTION_POLICY_VERSION, ProviderEndpoint, required_provider_calls
from .parsing import (
    OpenFigiMappingRow,
    TiingoCatalogRow,
    TiingoMetadataRow,
    parse_openfigi_mapping,
    parse_openfigi_mappings,
    parse_system_spy_mapping,
    parse_tiingo_catalog,
    parse_tiingo_catalog_rows,
    validate_tiingo_eod,
    validate_tiingo_metadata,
    validate_tiingo_resolution_row,
)
from .transport import WireCallResult


def _contract_error(code: str, field: str) -> AcquisitionContractError:
    return AcquisitionContractError(FailureCode(code), field=field)


class WireClient(Protocol):
    """Narrow injectable client surface used by the resolver and EOD handoff."""

    def call(
        self,
        endpoint: ProviderEndpoint,
        *,
        path_values: Mapping[str, str] | None = None,
        params: Mapping[str, str] | None = None,
        json_body: object = None,
        authorization_token: str | None = None,
    ) -> WireCallResult: ...


class ResolutionSourceFailure(AcquisitionContractError):
    """Resolution-level source failure retaining safe physical-call lineage."""

    __slots__ = ("attempts",)

    def __init__(self, attempts: tuple[ProviderCallAttempt, ...]) -> None:
        self.attempts = attempts
        super().__init__(FailureCode("RESOLUTION_SOURCE_UNAVAILABLE"), field="resolution_source")


class ResolutionDecisionFailure(AcquisitionContractError):
    """Resolution-policy rejection retaining already-completed safe call lineage."""

    __slots__ = ("attempts",)

    def __init__(
        self,
        error: AcquisitionContractError,
        attempts: tuple[ProviderCallAttempt, ...],
    ) -> None:
        self.attempts = attempts
        super().__init__(error.code, field=error.field)


def tiingo_symbol(lookup_ticker: str) -> str:
    """Translate the accepted descriptive share-class separator for Tiingo."""

    if type(lookup_ticker) is not str or not lookup_ticker:
        raise _contract_error("RESOLUTION_TICKER_INVALID", "lookup_ticker")
    return lookup_ticker.replace(".", "-")


def openfigi_symbol(lookup_ticker: str) -> str:
    """Translate the accepted descriptive share-class separator for OpenFIGI."""

    if type(lookup_ticker) is not str or not lookup_ticker:
        raise _contract_error("RESOLUTION_TICKER_INVALID", "lookup_ticker")
    return lookup_ticker.replace(".", "/")


def _mapping_job(symbol: str) -> list[dict[str, str]]:
    return [
        {
            "idType": "TICKER",
            "idValue": symbol,
            "exchCode": "US",
            "marketSecDes": "Equity",
        }
    ]


def _successful_attempt(result: WireCallResult) -> ProviderCallAttempt:
    attempt = result.attempts[-1]
    if not attempt.success or attempt.raw_response_digest is None:
        raise ValueError("wire result lacks a successful terminal attempt")
    return attempt


def _provider_parse_failure(
    result: WireCallResult,
    error: AcquisitionContractError,
) -> tuple[ProviderCallAttempt, ...] | None:
    remediation_by_code = {
        FailureCode("PROVIDER_RESPONSE_MALFORMED"): FailureCode("RETRY_LATER_OR_CONTACT_PROVIDER"),
        FailureCode("PROVIDER_RESPONSE_OVERSIZED"): FailureCode("CONTACT_PROVIDER_SUPPORT"),
        FailureCode("PROVIDER_RESPONSE_ROWS_EXCEEDED"): FailureCode("CONTACT_PROVIDER_SUPPORT"),
    }
    remediation = remediation_by_code.get(error.code)
    if remediation is None:
        return None
    terminal = _successful_attempt(result)
    replacement = ProviderCallAttempt(
        provider_call_id=terminal.provider_call_id,
        endpoint_id=terminal.endpoint_id,
        retry_ordinal=terminal.retry_ordinal,
        retrieval_instant=terminal.retrieval_instant,
        success=False,
        safe_response_metadata=terminal.safe_response_metadata,
        raw_response_digest=terminal.raw_response_digest,
        failure_code=error.code,
        remediation_code=remediation,
    )
    return (*result.attempts[:-1], replacement)


def _source_evidence(
    mapping: OpenFigiMappingRow,
    catalog: TiingoCatalogRow,
    metadata: TiingoMetadataRow,
    openfigi_result: WireCallResult,
    catalog_result: WireCallResult,
    metadata_result: WireCallResult,
) -> tuple[ResolutionSourceEvidence, ResolutionSourceEvidence]:
    openfigi_attempt = _successful_attempt(openfigi_result)
    catalog_attempt = _successful_attempt(catalog_result)
    metadata_attempt = _successful_attempt(metadata_result)
    openfigi_endpoint = ResolutionEndpointEvidence(
        endpoint_id=ProviderEndpoint.OPENFIGI_MAPPING.value,
        endpoint_schema_version="OPENFIGI_V3_MAPPING_RESPONSE_V1",
        retrieval_instant=openfigi_attempt.retrieval_instant,
        response_digest=openfigi_attempt.raw_response_digest,
        accepted_values=(
            ("composite_figi", mapping.composite_figi),
            ("exchange_code", mapping.exchange_code),
            ("figi", mapping.figi),
            ("market_sector", mapping.market_sector),
            ("name", mapping.name),
            ("security_type", mapping.security_type),
            ("security_type2", mapping.security_type2),
            ("share_class_figi", mapping.share_class_figi),
            ("ticker", mapping.ticker),
        ),
    )
    tiingo_endpoints = (
        ResolutionEndpointEvidence(
            endpoint_id=ProviderEndpoint.TIINGO_CATALOG.value,
            endpoint_schema_version="TIINGO_EOD_V1_CATALOG_RESPONSE_V1",
            retrieval_instant=catalog_attempt.retrieval_instant,
            response_digest=catalog_attempt.raw_response_digest,
            accepted_values=(
                ("asset_type", catalog.asset_type),
                ("currency", catalog.currency),
                ("effective_from", catalog.start_date.isoformat()),
                ("effective_to", catalog.end_date.isoformat()),
                ("exchange", catalog.exchange),
                ("ticker", catalog.ticker),
            ),
        ),
        ResolutionEndpointEvidence(
            endpoint_id=ProviderEndpoint.TIINGO_METADATA.value,
            endpoint_schema_version="TIINGO_EOD_V1_METADATA_RESPONSE_V1",
            retrieval_instant=metadata_attempt.retrieval_instant,
            response_digest=metadata_attempt.raw_response_digest,
            accepted_values=(
                ("effective_from", metadata.start_date.isoformat()),
                ("effective_to", metadata.end_date.isoformat()),
                ("exchange", metadata.exchange),
                ("name", metadata.name),
                ("ticker", metadata.ticker),
            ),
        ),
    )
    tiingo_digest = canonical_sha256_id([row.canonical_payload() for row in tiingo_endpoints])
    return (
        ResolutionSourceEvidence(
            source_id="OPENFIGI_V3_MAPPING",
            source_version="OPENFIGI_V3",
            endpoint_schema_version="OPENFIGI_V3_MAPPING_RESPONSE_V1",
            retrieval_instant=openfigi_attempt.retrieval_instant,
            response_digest=openfigi_attempt.raw_response_digest,
            endpoint_evidence=(openfigi_endpoint,),
        ),
        ResolutionSourceEvidence(
            source_id="TIINGO_EOD_V1_METADATA_CATALOG",
            source_version="TIINGO_EOD_V1",
            endpoint_schema_version="TIINGO_EOD_V1_METADATA_CATALOG_V1",
            retrieval_instant=max(
                catalog_attempt.retrieval_instant,
                metadata_attempt.retrieval_instant,
            ),
            response_digest=tiingo_digest,
            endpoint_evidence=tiingo_endpoints,
        ),
    )


def _aggregate_digest(source_evidence: tuple[ResolutionSourceEvidence, ...]) -> str:
    return canonical_sha256_id([row.canonical_payload() for row in source_evidence])


def _resolution_id(
    request: ResolutionRequest,
    mapping: OpenFigiMappingRow,
    catalog: TiingoCatalogRow,
    metadata: TiingoMetadataRow,
    source_evidence: tuple[ResolutionSourceEvidence, ...],
    *,
    provider_symbol: str,
    openfigi_lookup_symbol: str,
) -> str:
    return canonical_sha256_id(
        {
            "effective_from": catalog.start_date,
            "effective_to": catalog.end_date,
            "exchange": metadata.exchange,
            "figi": mapping.figi,
            "openfigi_lookup_symbol": openfigi_lookup_symbol,
            "policy_version": request.provider_policy.resolution_policy_version,
            "provider_symbol": provider_symbol,
            "share_class_figi": mapping.share_class_figi,
            "source_evidence": [row.canonical_payload() for row in source_evidence],
            "source_intent_id": request.source_intent_id,
            "stable_provider_identifier": mapping.composite_figi,
            "user_ticker": request.entered_ticker,
        }
    )


def _common_stock_record(
    request: ResolutionRequest,
    mapping: OpenFigiMappingRow,
    catalog: TiingoCatalogRow,
    metadata: TiingoMetadataRow,
    openfigi_result: WireCallResult,
    catalog_result: WireCallResult,
    metadata_result: WireCallResult,
    *,
    provider_symbol: str,
    openfigi_lookup_symbol: str,
) -> ProviderResolutionRecord:
    evidence = _source_evidence(
        mapping,
        catalog,
        metadata,
        openfigi_result,
        catalog_result,
        metadata_result,
    )
    response_digest = _aggregate_digest(evidence)
    retrieval = max(row.retrieval_instant for row in evidence)
    candidate = ProviderResolutionCandidate(
        provider=request.provider_policy.provider,
        provider_symbol=provider_symbol,
        stable_provider_identifier=mapping.composite_figi,
        exchange=metadata.exchange,
        currency=catalog.currency,
        instrument_class=ProviderInstrumentClass.COMMON_EQUITY,
        active=True,
        security_name=metadata.name,
        effective_from=metadata.start_date,
        effective_to=metadata.end_date,
        retrieval_instant=retrieval,
        response_digest=response_digest,
        history_continuous=True,
        us_listed=True,
        metadata_consistent=True,
        security_id=f"OPENFIGI:{mapping.composite_figi}",
        provider_resolution_id=_resolution_id(
            request,
            mapping,
            catalog,
            metadata,
            evidence,
            provider_symbol=provider_symbol,
            openfigi_lookup_symbol=openfigi_lookup_symbol,
        ),
        source_evidence=evidence,
        figi=mapping.figi,
        composite_figi=mapping.composite_figi,
        share_class_figi=mapping.share_class_figi,
    )
    return resolve_candidate(request, (candidate,))


class OpenFigiTiingoResolver:
    """Provider-neutral resolver implementation for ordinary common stocks and SPY."""

    def __init__(
        self,
        provider_policy: ProviderPolicyRef,
        client: WireClient,
        token_supplier: Callable[[], str],
    ) -> None:
        if (
            type(provider_policy) is not ProviderPolicyRef
            or provider_policy.provider_policy_id != "TIINGO_EOD_V1"
            or provider_policy.provider != "TIINGO_EOD_V1"
            or provider_policy.provider_version != "TIINGO_EOD_V1"
            or provider_policy.endpoint_schema_version != "TIINGO_OPENFIGI_WIRE_V1"
            or provider_policy.resolution_policy_version != RESOLUTION_POLICY_VERSION
            or provider_policy.freshness_policy_version != "TIINGO_EOD_FINALIZED_SESSION_V1"
            or provider_policy.retry_policy_version != "PROVIDER_RETRY_POLICY_V1"
            or provider_policy.attribution_version != "TIINGO_ATTRIBUTION_V1"
            or provider_policy.licensing_policy_version != "TIINGO_PERSONAL_INTERNAL_USE_V1"
        ):
            raise _contract_error("PROVIDER_POLICY_INVALID", "provider_policy")
        if not callable(token_supplier):
            raise _contract_error("PROVIDER_POLICY_INVALID", "token_supplier")
        self.provider_policy = provider_policy
        self._client = client
        self._token_supplier = token_supplier

    def _source_calls(
        self,
        request: ResolutionRequest,
    ) -> tuple[WireCallResult, WireCallResult, WireCallResult, str, str]:
        if (
            type(request) is not ResolutionRequest
            or request.provider_policy != self.provider_policy
        ):
            raise _contract_error("RESOLUTION_REQUEST_INVALID", "request")
        tiingo_lookup = tiingo_symbol(request.lookup_ticker)
        openfigi_lookup = openfigi_symbol(request.lookup_ticker)
        token = self._token_supplier()
        attempts: list[ProviderCallAttempt] = []
        try:
            openfigi_result = self._client.call(
                ProviderEndpoint.OPENFIGI_MAPPING,
                json_body=_mapping_job(openfigi_lookup),
            )
            attempts.extend(openfigi_result.attempts)
            catalog_result = self._client.call(ProviderEndpoint.TIINGO_CATALOG)
            attempts.extend(catalog_result.attempts)
            metadata_result = self._client.call(
                ProviderEndpoint.TIINGO_METADATA,
                path_values={"ticker": tiingo_lookup},
                authorization_token=token,
            )
            attempts.extend(metadata_result.attempts)
        except ProviderRequestFailure as exc:
            attempts.extend(exc.attempts)
            raise ResolutionSourceFailure(tuple(attempts)) from None
        return openfigi_result, catalog_result, metadata_result, tiingo_lookup, openfigi_lookup

    def resolve(self, request: ResolutionRequest) -> ProviderResolutionRecord:
        """Resolve only an exact user-entered US/USD common stock."""

        if request.lookup_ticker == "SPY":
            raise _contract_error("RESOLUTION_INSTRUMENT_UNSUPPORTED", "system_benchmark")
        openfigi_result, catalog_result, metadata_result, tiingo_lookup, openfigi_lookup = (
            self._source_calls(request)
        )
        try:
            mapping = parse_openfigi_mapping(openfigi_result.body, openfigi_lookup)
        except AcquisitionContractError as exc:
            attempts = _provider_parse_failure(openfigi_result, exc)
            if attempts is None:
                raise ResolutionDecisionFailure(exc, openfigi_result.attempts) from None
            raise ResolutionSourceFailure(attempts) from None
        try:
            catalog = parse_tiingo_catalog(catalog_result.body, tiingo_lookup)
        except AcquisitionContractError as exc:
            catalog_attempts = _provider_parse_failure(catalog_result, exc)
            if catalog_attempts is None:
                raise ResolutionDecisionFailure(
                    exc,
                    (*openfigi_result.attempts, *catalog_result.attempts),
                ) from None
            raise ResolutionSourceFailure((*openfigi_result.attempts, *catalog_attempts)) from None
        try:
            validate_tiingo_resolution_row(catalog)
        except AcquisitionContractError as exc:
            raise ResolutionDecisionFailure(
                exc,
                (*openfigi_result.attempts, *catalog_result.attempts),
            ) from None
        try:
            metadata = validate_tiingo_metadata(metadata_result.body, catalog)
        except AcquisitionContractError as exc:
            metadata_attempts = _provider_parse_failure(metadata_result, exc)
            if metadata_attempts is None:
                raise ResolutionDecisionFailure(
                    exc,
                    (
                        *openfigi_result.attempts,
                        *catalog_result.attempts,
                        *metadata_result.attempts,
                    ),
                ) from None
            raise ResolutionSourceFailure(
                (
                    *openfigi_result.attempts,
                    *catalog_result.attempts,
                    *metadata_attempts,
                )
            ) from None
        return _common_stock_record(
            request,
            mapping,
            catalog,
            metadata,
            openfigi_result,
            catalog_result,
            metadata_result,
            provider_symbol=tiingo_lookup,
            openfigi_lookup_symbol=openfigi_lookup,
        )

    def resolve_batch(
        self,
        requests: Iterable[ResolutionRequest],
        *,
        openfigi_remaining: int | None,
        tiingo_remaining: int | None,
    ) -> tuple[ProviderResolutionRecord, ...]:
        """Preflight and resolve 1–100 ordinary positions with five-job mapping batches."""

        if isinstance(requests, (str, bytes, bytearray)):
            raise _contract_error("RESOLUTION_REQUEST_INVALID", "requests")
        rows = tuple(requests)
        try:
            required = required_provider_calls(len(rows))
        except ValueError:
            raise ProviderRequestFailure(
                code=FailureCode("PROVIDER_REQUEST_INVALID"),
                remediation_code=FailureCode("CONTACT_APPLICATION_SUPPORT"),
                attempts=(),
            ) from None
        if (
            type(openfigi_remaining) is not int
            or openfigi_remaining < required.openfigi_calls
            or type(tiingo_remaining) is not int
            or tiingo_remaining < required.tiingo_calls
        ):
            raise ProviderRequestFailure(
                code=FailureCode("PROVIDER_QUOTA_INSUFFICIENT"),
                remediation_code=FailureCode("WAIT_OR_UPGRADE_PROVIDER_PLAN"),
                attempts=(),
            )
        if any(
            type(row) is not ResolutionRequest
            or row.provider_policy != self.provider_policy
            or row.lookup_ticker == "SPY"
            for row in rows
        ):
            raise _contract_error("RESOLUTION_REQUEST_INVALID", "requests")
        tiingo_symbols = tuple(tiingo_symbol(row.lookup_ticker) for row in rows)
        openfigi_symbols = tuple(openfigi_symbol(row.lookup_ticker) for row in rows)
        if len(set(tiingo_symbols)) != len(tiingo_symbols) or len(set(openfigi_symbols)) != len(
            openfigi_symbols
        ):
            raise _contract_error("RESOLUTION_DUPLICATE_SECURITY", "requests")
        token = self._token_supplier()

        accumulated: list[ProviderCallAttempt] = []
        mapping_rows: list[OpenFigiMappingRow] = []
        mapping_results: list[WireCallResult] = []
        for offset in range(0, len(rows), 5):
            symbols = openfigi_symbols[offset : offset + 5]
            try:
                result = self._client.call(
                    ProviderEndpoint.OPENFIGI_MAPPING,
                    json_body=[job for symbol in symbols for job in _mapping_job(symbol)],
                )
            except ProviderRequestFailure as exc:
                raise ResolutionSourceFailure((*accumulated, *exc.attempts)) from None
            accumulated.extend(result.attempts)
            try:
                parsed = parse_openfigi_mappings(result.body, symbols)
            except AcquisitionContractError as exc:
                failed = _provider_parse_failure(result, exc)
                if failed is not None:
                    raise ResolutionSourceFailure(
                        (*accumulated[: -len(result.attempts)], *failed)
                    ) from None
                raise ResolutionDecisionFailure(exc, tuple(accumulated)) from None
            mapping_rows.extend(parsed)
            mapping_results.extend(result for _ in symbols)

        mapping_security_ids = tuple(row.composite_figi for row in mapping_rows)
        if len(set(mapping_security_ids)) != len(mapping_security_ids):
            raise ResolutionDecisionFailure(
                _contract_error("RESOLUTION_DUPLICATE_SECURITY", "security_id"),
                tuple(accumulated),
            )

        try:
            catalog_result = self._client.call(ProviderEndpoint.TIINGO_CATALOG)
        except ProviderRequestFailure as exc:
            raise ResolutionSourceFailure((*accumulated, *exc.attempts)) from None
        accumulated.extend(catalog_result.attempts)
        try:
            catalog_rows = parse_tiingo_catalog_rows(catalog_result.body, tiingo_symbols)
        except AcquisitionContractError as exc:
            failed = _provider_parse_failure(catalog_result, exc)
            if failed is not None:
                raise ResolutionSourceFailure(
                    (*accumulated[: -len(catalog_result.attempts)], *failed)
                ) from None
            raise ResolutionDecisionFailure(exc, tuple(accumulated)) from None

        records: list[ProviderResolutionRecord] = []
        seen_security_ids: set[str] = set()
        for request, openfigi_lookup, provider_symbol, mapping, mapping_result, catalog in zip(
            rows,
            openfigi_symbols,
            tiingo_symbols,
            mapping_rows,
            mapping_results,
            catalog_rows,
            strict=True,
        ):
            try:
                validate_tiingo_resolution_row(catalog)
            except AcquisitionContractError as exc:
                raise ResolutionDecisionFailure(exc, tuple(accumulated)) from None
            try:
                metadata_result = self._client.call(
                    ProviderEndpoint.TIINGO_METADATA,
                    path_values={"ticker": provider_symbol},
                    authorization_token=token,
                )
            except ProviderRequestFailure as exc:
                raise ResolutionSourceFailure((*accumulated, *exc.attempts)) from None
            accumulated.extend(metadata_result.attempts)
            try:
                metadata = validate_tiingo_metadata(metadata_result.body, catalog)
            except AcquisitionContractError as exc:
                failed = _provider_parse_failure(metadata_result, exc)
                if failed is not None:
                    raise ResolutionSourceFailure(
                        (*accumulated[: -len(metadata_result.attempts)], *failed)
                    ) from None
                raise ResolutionDecisionFailure(exc, tuple(accumulated)) from None
            record = _common_stock_record(
                request,
                mapping,
                catalog,
                metadata,
                mapping_result,
                catalog_result,
                metadata_result,
                provider_symbol=provider_symbol,
                openfigi_lookup_symbol=openfigi_lookup,
            )
            if record.security_id in seen_security_ids:
                raise ResolutionDecisionFailure(
                    _contract_error("RESOLUTION_DUPLICATE_SECURITY", "security_id"),
                    tuple(accumulated),
                )
            seen_security_ids.add(record.security_id)
            records.append(record)
        return tuple(records)

    def resolve_system_benchmark(self, request: ResolutionRequest) -> ProviderResolutionRecord:
        """Resolve only the separately pinned SPY system benchmark identity."""

        if type(request) is not ResolutionRequest or request.lookup_ticker != "SPY":
            raise _contract_error("RESOLUTION_IDENTITY_INVALID", "system_benchmark")
        openfigi_result, catalog_result, metadata_result, tiingo_lookup, openfigi_lookup = (
            self._source_calls(request)
        )
        try:
            mapping = parse_system_spy_mapping(openfigi_result.body)
        except AcquisitionContractError as exc:
            attempts = _provider_parse_failure(openfigi_result, exc)
            if attempts is None:
                raise ResolutionDecisionFailure(exc, openfigi_result.attempts) from None
            raise ResolutionSourceFailure(attempts) from None
        try:
            catalog = parse_tiingo_catalog(catalog_result.body, "SPY")
        except AcquisitionContractError as exc:
            catalog_attempts = _provider_parse_failure(catalog_result, exc)
            if catalog_attempts is None:
                raise ResolutionDecisionFailure(
                    exc,
                    (*openfigi_result.attempts, *catalog_result.attempts),
                ) from None
            raise ResolutionSourceFailure((*openfigi_result.attempts, *catalog_attempts)) from None
        try:
            validate_tiingo_resolution_row(catalog, system_spy=True)
        except AcquisitionContractError as exc:
            raise ResolutionDecisionFailure(
                exc,
                (*openfigi_result.attempts, *catalog_result.attempts),
            ) from None
        try:
            metadata = validate_tiingo_metadata(metadata_result.body, catalog)
        except AcquisitionContractError as exc:
            metadata_attempts = _provider_parse_failure(metadata_result, exc)
            if metadata_attempts is None:
                raise ResolutionDecisionFailure(
                    exc,
                    (
                        *openfigi_result.attempts,
                        *catalog_result.attempts,
                        *metadata_result.attempts,
                    ),
                ) from None
            raise ResolutionSourceFailure(
                (
                    *openfigi_result.attempts,
                    *catalog_result.attempts,
                    *metadata_attempts,
                )
            ) from None
        evidence = _source_evidence(
            mapping,
            catalog,
            metadata,
            openfigi_result,
            catalog_result,
            metadata_result,
        )
        response_digest = _aggregate_digest(evidence)
        retrieval = max(row.retrieval_instant for row in evidence)
        return ProviderResolutionRecord(
            provider=self.provider_policy.provider,
            provider_policy_id=self.provider_policy.provider_policy_id,
            resolution_policy_version=self.provider_policy.resolution_policy_version,
            user_ticker=request.entered_ticker,
            lookup_ticker=request.lookup_ticker,
            provider_symbol=tiingo_lookup,
            stable_provider_identifier=mapping.composite_figi,
            exchange=metadata.exchange,
            currency=catalog.currency,
            instrument_type=QuantityInstrumentType.ETF,
            active=True,
            security_name=metadata.name,
            effective_from=metadata.start_date,
            effective_to=metadata.end_date,
            retrieval_instant=retrieval,
            response_digest=response_digest,
            security_id="OPENFIGI:BBG000BDTBL9",
            provider_resolution_id=_resolution_id(
                request,
                mapping,
                catalog,
                metadata,
                evidence,
                provider_symbol=tiingo_lookup,
                openfigi_lookup_symbol=openfigi_lookup,
            ),
            source_intent_id=request.source_intent_id,
            finding_codes=(),
            source_evidence=evidence,
            figi=mapping.figi,
            composite_figi=mapping.composite_figi,
            share_class_figi=mapping.share_class_figi,
        )

    def fetch_eod(
        self,
        resolution: ProviderResolutionRecord,
        start_date: date,
        end_date: date,
    ) -> WireCallResult:
        """Fetch and validate bounded EOD wire bytes for the later M2-004 sealing layer."""

        if (
            type(resolution) is not ProviderResolutionRecord
            or resolution.provider != self.provider_policy.provider
            or type(start_date) is not date
            or type(end_date) is not date
            or start_date > end_date
        ):
            raise _contract_error("ACQUISITION_REQUEST_INVALID", "request")
        try:
            checked_resolution = require_supported_resolution_record(resolution)
        except AcquisitionContractError:
            raise _contract_error("ACQUISITION_REQUEST_INVALID", "resolution") from None
        if (
            checked_resolution.provider_policy_id != self.provider_policy.provider_policy_id
            or checked_resolution.resolution_policy_version
            != self.provider_policy.resolution_policy_version
        ):
            raise _contract_error("ACQUISITION_REQUEST_INVALID", "resolution")
        result = self._client.call(
            ProviderEndpoint.TIINGO_PRICES,
            path_values={"ticker": checked_resolution.provider_symbol},
            params={"startDate": start_date.isoformat(), "endDate": end_date.isoformat()},
            authorization_token=self._token_supplier(),
        )
        try:
            validate_tiingo_eod(result.body)
        except AcquisitionContractError as exc:
            attempts = _provider_parse_failure(result, exc)
            if attempts is None:
                raise
            terminal = attempts[-1]
            if terminal.failure_code is None or terminal.remediation_code is None:
                raise AssertionError("provider parse failure lacks terminal codes") from None
            raise ProviderRequestFailure(
                code=terminal.failure_code,
                remediation_code=terminal.remediation_code,
                attempts=attempts,
            ) from None
        return result
