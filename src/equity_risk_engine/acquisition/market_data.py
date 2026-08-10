"""Exact Tiingo EOD canonicalization, response sealing, and snapshot construction."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Final, Self

from equity_risk_engine.acquisition.contracts import (
    TIINGO_EOD_FINALIZED_SESSION_POLICY_ID,
    AcquisitionContractError,
    AcquisitionRecordType,
    AcquisitionRequest,
    CanonicalAcquisitionRecord,
    CompletedAcquisitionBatchAttempt,
    ProviderResolutionRecord,
    RawResponseEvidence,
    provider_finalization_instant,
    sha256_bytes_id,
)
from equity_risk_engine.acquisition.freshness import (
    NetworkSnapshotLineage,
    SealedSnapshotCacheEntry,
)
from equity_risk_engine.acquisition.providers import (
    ProviderEndpoint,
    TiingoEodRow,
    WireCallResult,
    parse_tiingo_eod_rows,
)
from equity_risk_engine.data.snapshots import (
    CorporateActionObservation,
    CorporateActionType,
    MarketPriceObservation,
    MarketSnapshot,
    SourceVintage,
)
from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.domain.market_time import USEquitiesCalendar, to_utc_instant
from equity_risk_engine.domain.provenance import HistoryOrigin, HistoryProvenance
from equity_risk_engine.domain.vocabulary import FailureCode, HistoricalMode

TIINGO_EOD_CANONICALIZATION_POLICY_ID: Final = "TIINGO_EOD_CANONICALIZATION_V1"
TIINGO_RECONSTRUCTED_AVAILABILITY_POLICY_ID: Final = "TIINGO_RECONSTRUCTED_AVAILABILITY_V1"
TIINGO_DATA_VINTAGE_POLICY_ID: Final = "TIINGO_EOD_DATA_VINTAGE_V1"
TIINGO_MARKET_SELECTION_POLICY_ID: Final = "TIINGO_EOD_SELECTED_MARKET_DATA_V1"


class MarketDataSealError(ValueError):
    """Stable fail-closed error at the raw-response-to-snapshot boundary."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> MarketDataSealError:
    return MarketDataSealError(FailureCode(code), field=field)


def _resolution_payload(record: ProviderResolutionRecord) -> dict[str, object]:
    return {
        "active": record.active,
        "currency": record.currency,
        "effective_from": record.effective_from,
        "effective_to": record.effective_to,
        "exchange": record.exchange,
        "finding_codes": [str(code) for code in record.finding_codes],
        "instrument_type": record.instrument_type.value,
        "lookup_ticker": record.lookup_ticker,
        "provider": record.provider,
        "provider_policy_id": record.provider_policy_id,
        "provider_resolution_id": record.provider_resolution_id,
        "provider_symbol": record.provider_symbol,
        "resolution_policy_version": record.resolution_policy_version,
        "response_digest": record.response_digest,
        "retrieval_instant": record.retrieval_instant,
        "security_id": record.security_id,
        "security_name": record.security_name,
        "source_evidence": [row.canonical_payload() for row in record.source_evidence],
        "source_intent_id": record.source_intent_id,
        "stable_provider_identifier": record.stable_provider_identifier,
        "user_ticker": record.user_ticker,
    }


@dataclass(frozen=True, slots=True, init=False, repr=False)
class SealedTiingoEodResponse:
    """One exact EOD response bound to its resolved security and call evidence."""

    resolution: ProviderResolutionRecord
    evidence: RawResponseEvidence
    body: bytes

    def __init__(self, resolution: object, wire_result: object) -> None:
        if (
            type(resolution) is not ProviderResolutionRecord
            or resolution.provider != "TIINGO_EOD_V1"
            or type(wire_result) is not WireCallResult
        ):
            raise _error("ACQUISITION_RAW_RESPONSE_INVALID", "response")
        if wire_result.attempts[-1].endpoint_id != ProviderEndpoint.TIINGO_PRICES.value:
            raise _error("ACQUISITION_RAW_RESPONSE_INVALID", "endpoint_id")
        try:
            evidence = RawResponseEvidence(
                response_scope_id=resolution.provider_resolution_id,
                attempts=wire_result.attempts,
            )
        except AcquisitionContractError as exc:
            raise MarketDataSealError(exc.code, field=exc.field) from None
        object.__setattr__(self, "resolution", resolution)
        object.__setattr__(self, "evidence", evidence)
        object.__setattr__(self, "body", wire_result.body)
        self.require_valid()

    def __repr__(self) -> str:
        return (
            "SealedTiingoEodResponse("
            f"resolution={self.resolution.provider_resolution_id!r}, "
            "body=<sealed private bytes>)"
        )

    def require_valid(self) -> Self:
        """Recheck exact bytes and their immutable terminal-call evidence."""

        if (
            type(self.body) is not bytes
            or self.evidence.endpoint_id != ProviderEndpoint.TIINGO_PRICES.value
            or self.evidence.response_scope_id != self.resolution.provider_resolution_id
            or self.evidence.safe_response_metadata.byte_count != len(self.body)
            or sha256_bytes_id(self.body) != self.evidence.raw_response_digest
        ):
            raise _error("ACQUISITION_RAW_RESPONSE_TAMPERED", "body")
        return self


@dataclass(frozen=True, slots=True)
class SealedMarketDataAcquisition:
    """In-memory canonical handoff from provider bytes to M2 downstream work."""

    attempt: CompletedAcquisitionBatchAttempt
    lineage: NetworkSnapshotLineage
    market_snapshot: MarketSnapshot
    cache_entry: SealedSnapshotCacheEntry
    canonical_table_digest: str
    data_vintage_id: str
    snapshot_payload: bytes
    snapshot_payload_digest: str
    raw_responses: tuple[SealedTiingoEodResponse, ...]


@dataclass(frozen=True, slots=True)
class _ResolvedRows:
    response: SealedTiingoEodResponse
    rows: tuple[TiingoEodRow, ...]


@dataclass(frozen=True, slots=True)
class _ActionDescriptor:
    corporate_action_id: str
    security_id: str
    trading_date: object
    effective_timestamp: datetime
    sequence_number: int
    action_type: CorporateActionType
    split_ratio: Decimal | None
    cash_dividend: Decimal | None
    source_revision_id: str

    def canonical_payload(self) -> dict[str, object]:
        return {
            "action_type": self.action_type.value,
            "cash_dividend_per_post_action_share": self.cash_dividend,
            "corporate_action_id": self.corporate_action_id,
            "effective_timestamp": self.effective_timestamp,
            "security_id": self.security_id,
            "sequence_number": self.sequence_number,
            "source_revision_id": self.source_revision_id,
            "split_ratio": self.split_ratio,
            "trading_date": self.trading_date,
        }


def _price_revision(
    resolution: ProviderResolutionRecord,
    row: TiingoEodRow,
) -> str:
    return canonical_sha256_id(
        {
            "canonicalization_policy_id": TIINGO_EOD_CANONICALIZATION_POLICY_ID,
            "provider_resolution_id": resolution.provider_resolution_id,
            "row": row.canonical_payload(),
            "security_id": resolution.security_id,
        }
    )


def _action_descriptor(
    resolution: ProviderResolutionRecord,
    row: TiingoEodRow,
    *,
    action_type: CorporateActionType,
    sequence_number: int,
) -> _ActionDescriptor:
    session = USEquitiesCalendar().session(row.trading_date)
    event_id = canonical_sha256_id(
        {
            "action_type": action_type.value,
            "event_identity_policy_id": TIINGO_EOD_CANONICALIZATION_POLICY_ID,
            "security_id": resolution.security_id,
            "trading_date": row.trading_date,
        }
    )
    split_ratio = row.split_factor if action_type is CorporateActionType.SPLIT else None
    cash_dividend = row.cash_dividend if action_type is CorporateActionType.CASH_DIVIDEND else None
    revision = canonical_sha256_id(
        {
            "corporate_action_id": event_id,
            "effective_timestamp": session.open_at,
            "sequence_number": sequence_number,
            "source_row_revision_id": _price_revision(resolution, row),
            "terms": {
                "cash_dividend_per_post_action_share": cash_dividend,
                "split_ratio": split_ratio,
            },
        }
    )
    return _ActionDescriptor(
        corporate_action_id=event_id,
        security_id=resolution.security_id,
        trading_date=row.trading_date,
        effective_timestamp=session.open_at,
        sequence_number=sequence_number,
        action_type=action_type,
        split_ratio=split_ratio,
        cash_dividend=cash_dividend,
        source_revision_id=revision,
    )


def _descriptors(
    resolved_rows: tuple[_ResolvedRows, ...],
) -> tuple[_ActionDescriptor, ...]:
    output: list[_ActionDescriptor] = []
    for item in resolved_rows:
        for row in item.rows:
            if row.split_factor != 1:
                output.append(
                    _action_descriptor(
                        item.response.resolution,
                        row,
                        action_type=CorporateActionType.SPLIT,
                        sequence_number=0,
                    )
                )
            if row.cash_dividend > 0:
                output.append(
                    _action_descriptor(
                        item.response.resolution,
                        row,
                        action_type=CorporateActionType.CASH_DIVIDEND,
                        sequence_number=1,
                    )
                )
    return tuple(
        sorted(
            output,
            key=lambda row: (
                row.security_id,
                row.effective_timestamp,
                row.sequence_number,
                row.corporate_action_id,
            ),
        )
    )


def _parse_and_validate_responses(
    request: AcquisitionRequest,
    responses: object,
) -> tuple[_ResolvedRows, ...]:
    if isinstance(responses, (str, bytes, bytearray)) or not isinstance(
        responses,
        Iterable,
    ):
        raise _error("ACQUISITION_RAW_RESPONSE_INVALID", "responses")
    supplied = tuple(responses)
    if len(supplied) != len(request.resolution_records) or any(
        type(row) is not SealedTiingoEodResponse for row in supplied
    ):
        raise _error("ACQUISITION_RAW_RESPONSE_SCOPE_MISMATCH", "responses")
    by_security: dict[str, SealedTiingoEodResponse] = {}
    for untyped in supplied:
        response = untyped
        resolution = response.resolution
        if resolution.security_id in by_security:
            raise _error("ACQUISITION_RAW_RESPONSE_SCOPE_MISMATCH", "responses")
        by_security[resolution.security_id] = response.require_valid()

    output: list[_ResolvedRows] = []
    finalization = provider_finalization_instant(
        request.finalized_session_date,
        TIINGO_EOD_FINALIZED_SESSION_POLICY_ID,
    )
    for expected in request.resolution_records:
        response = by_security.get(expected.security_id)
        if (
            response is None
            or response.resolution != expected
            or response.evidence.response_scope_id != expected.provider_resolution_id
        ):
            raise _error("ACQUISITION_RAW_RESPONSE_SCOPE_MISMATCH", "responses")
        if response.evidence.retrieval_instant < finalization:
            raise _error("ACQUISITION_RETRIEVED_BEFORE_FINALIZATION", "retrieval_instant")
        try:
            parsed = parse_tiingo_eod_rows(response.body)
        except AcquisitionContractError as exc:
            raise MarketDataSealError(exc.code, field=exc.field) from None
        if not parsed:
            raise _error("PROVIDER_HISTORY_MISSING", "rows")
        dates = [row.trading_date for row in parsed]
        if len(dates) != len(set(dates)):
            raise _error("PROVIDER_RESPONSE_DUPLICATE", "trading_date")
        for row in parsed:
            if (
                not request.start_date <= row.trading_date <= request.end_date
                or not expected.effective_from <= row.trading_date <= expected.effective_to
            ):
                raise _error("PROVIDER_RESPONSE_OUT_OF_SCOPE", "trading_date")
        if request.finalized_session_date not in set(dates):
            raise _error("PROVIDER_FINALIZED_SESSION_MISSING", "trading_date")
        output.append(
            _ResolvedRows(response, tuple(sorted(parsed, key=lambda row: row.trading_date)))
        )
    return tuple(output)


def _canonical_table_payload(
    request: AcquisitionRequest,
    resolved_rows: tuple[_ResolvedRows, ...],
    actions: tuple[_ActionDescriptor, ...],
    available_at: datetime,
) -> dict[str, object]:
    return {
        "availability_convention": {
            "available_at": available_at,
            "cutoff_policy_id": TIINGO_EOD_FINALIZED_SESSION_POLICY_ID,
            "policy_id": TIINGO_RECONSTRUCTED_AVAILABILITY_POLICY_ID,
        },
        "calendar_id": request.calendar_id,
        "calendar_version": request.calendar_version,
        "canonicalization_policy_id": TIINGO_EOD_CANONICALIZATION_POLICY_ID,
        "corporate_actions": [row.canonical_payload() for row in actions],
        "provider_policy": request.provider_policy.canonical_payload(),
        "schema_version": "TIINGO_EOD_CANONICAL_TABLE_V1",
        "securities": [
            {
                "resolution": _resolution_payload(item.response.resolution),
                "rows": [row.canonical_payload() for row in item.rows],
            }
            for item in resolved_rows
        ],
    }


def _canonical_records(
    request: AcquisitionRequest,
    resolved_rows: tuple[_ResolvedRows, ...],
    actions: tuple[_ActionDescriptor, ...],
) -> tuple[CanonicalAcquisitionRecord, ...]:
    output: list[CanonicalAcquisitionRecord] = []
    for item in resolved_rows:
        resolution = item.response.resolution
        resolution_digest = canonical_sha256_id(_resolution_payload(resolution))
        output.append(
            CanonicalAcquisitionRecord(
                record_type=AcquisitionRecordType.AVAILABILITY,
                security_id=resolution.security_id,
                observation_date=request.finalized_session_date,
                source_revision_id=resolution.provider_resolution_id,
                business_value_digest=resolution_digest,
            )
        )
        for row in item.rows:
            revision = _price_revision(resolution, row)
            output.append(
                CanonicalAcquisitionRecord(
                    record_type=AcquisitionRecordType.PRICE,
                    security_id=resolution.security_id,
                    observation_date=row.trading_date,
                    source_revision_id=revision,
                    business_value_digest=revision,
                )
            )
    for action in actions:
        output.append(
            CanonicalAcquisitionRecord(
                record_type=AcquisitionRecordType.CORPORATE_ACTION,
                security_id=action.security_id,
                observation_date=action.trading_date,
                source_revision_id=action.source_revision_id,
                business_value_digest=canonical_sha256_id(action.canonical_payload()),
            )
        )
    return tuple(output)


def build_tiingo_market_data_seal(
    request: object,
    responses: object,
    *,
    acquisition_attempt_id: object,
    forecast_issued_at: object,
    previous_lineage: object = None,
    retry_ordinal: object = 0,
) -> SealedMarketDataAcquisition:
    """Build deterministic canonical market data from a complete response set."""

    if (
        type(request) is not AcquisitionRequest
        or request.provider_policy.provider != "TIINGO_EOD_V1"
    ):
        raise _error("ACQUISITION_REQUEST_INVALID", "request")
    resolved_rows = _parse_and_validate_responses(request, responses)
    try:
        issued_at = to_utc_instant(forecast_issued_at)
    except ValueError:
        raise _error("FORECAST_TIMING_INVALID", "forecast_issued_at") from None
    retrieval_at = max(item.response.evidence.retrieval_instant for item in resolved_rows)
    available_at = provider_finalization_instant(
        request.finalized_session_date,
        TIINGO_EOD_FINALIZED_SESSION_POLICY_ID,
    )
    if issued_at <= retrieval_at:
        raise _error("FORECAST_TIMING_INVALID", "forecast_issued_at")

    actions = _descriptors(resolved_rows)
    table_payload = _canonical_table_payload(
        request,
        resolved_rows,
        actions,
        available_at,
    )
    canonical_table_digest = canonical_sha256_id(table_payload)
    data_vintage_id = canonical_sha256_id(
        {
            "canonical_table_digest": canonical_table_digest,
            "data_vintage_policy_id": TIINGO_DATA_VINTAGE_POLICY_ID,
        }
    )
    prices = tuple(
        MarketPriceObservation(
            security_id=item.response.resolution.security_id,
            trading_date=row.trading_date,
            close=row.close,
            adjusted_close=row.adjusted_close,
            currency=item.response.resolution.currency,
            source=request.provider_policy.provider,
            ingestion_timestamp=item.response.evidence.retrieval_instant,
            available_at=available_at,
            data_vintage_id=data_vintage_id,
            source_revision_id=_price_revision(item.response.resolution, row),
        )
        for item in resolved_rows
        for row in item.rows
    )
    action_observations = tuple(
        CorporateActionObservation(
            corporate_action_id=action.corporate_action_id,
            security_id=action.security_id,
            effective_timestamp=action.effective_timestamp,
            sequence_number=action.sequence_number,
            action_type=action.action_type,
            split_ratio=action.split_ratio,
            cash_dividend_per_post_action_share=action.cash_dividend,
            available_at=available_at,
            data_vintage_id=data_vintage_id,
            source_revision_id=action.source_revision_id,
        )
        for action in actions
    )
    provenance = HistoryProvenance(
        historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        vintage_available_at=available_at,
        forecast_issued_at=issued_at,
    )
    market_cutoff = USEquitiesCalendar().session(request.finalized_session_date).close_at
    market_snapshot = MarketSnapshot(
        market_data_cutoff=market_cutoff,
        provenance=provenance,
        calendar_id=request.calendar_id,
        calendar_version=request.calendar_version,
        selection_policy_version=TIINGO_MARKET_SELECTION_POLICY_ID,
        price_observations=prices,
        corporate_actions=action_observations,
        source_vintages=(
            SourceVintage(
                data_vintage_id=data_vintage_id,
                source=request.provider_policy.provider,
                history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
                available_at=available_at,
                canonical_table_digest=canonical_table_digest,
            ),
        ),
    )
    records = _canonical_records(request, resolved_rows, actions)
    try:
        attempt = CompletedAcquisitionBatchAttempt(
            acquisition_attempt_id=acquisition_attempt_id,
            request=request,
            raw_response_evidence=tuple(item.response.evidence for item in resolved_rows),
            canonical_records=records,
            retry_ordinal=retry_ordinal,
        )
        lineage = NetworkSnapshotLineage(
            request=request,
            attempt=attempt,
            snapshot_id=market_snapshot.market_snapshot_id,
            cutoff_policy_id=TIINGO_EOD_FINALIZED_SESSION_POLICY_ID,
            previous=previous_lineage,
        )
    except AcquisitionContractError as exc:
        raise MarketDataSealError(exc.code, field=exc.field) from None
    snapshot_payload = canonical_json_bytes(market_snapshot.canonical_payload())
    snapshot_payload_digest = sha256_bytes_id(snapshot_payload)
    if snapshot_payload_digest != market_snapshot.market_snapshot_id:
        raise _error("CACHE_CORRUPTED", "snapshot_payload")
    cache_entry = SealedSnapshotCacheEntry.from_lineage(
        lineage,
        price_provider=request.provider_policy.provider,
        corporate_action_provider=request.provider_policy.provider,
        complete=True,
        valid=True,
        sealed=True,
    )
    return SealedMarketDataAcquisition(
        attempt=attempt,
        lineage=lineage,
        market_snapshot=market_snapshot,
        cache_entry=cache_entry,
        canonical_table_digest=canonical_table_digest,
        data_vintage_id=data_vintage_id,
        snapshot_payload=snapshot_payload,
        snapshot_payload_digest=snapshot_payload_digest,
        raw_responses=tuple(item.response for item in resolved_rows),
    )


__all__ = [
    "TIINGO_DATA_VINTAGE_POLICY_ID",
    "TIINGO_EOD_CANONICALIZATION_POLICY_ID",
    "TIINGO_MARKET_SELECTION_POLICY_ID",
    "TIINGO_RECONSTRUCTED_AVAILABILITY_POLICY_ID",
    "MarketDataSealError",
    "SealedMarketDataAcquisition",
    "SealedTiingoEodResponse",
    "build_tiingo_market_data_seal",
]
