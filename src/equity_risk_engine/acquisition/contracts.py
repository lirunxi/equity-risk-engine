"""Provider-neutral security-resolution and acquisition boundary contracts."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time
from enum import StrEnum
from hashlib import sha256
from typing import Final, Protocol
from zoneinfo import ZoneInfo

from equity_risk_engine.domain.canonical import canonical_order, canonical_sha256_id
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_VERSION,
    MarketSession,
    USEquitiesCalendar,
    to_utc_instant,
)
from equity_risk_engine.domain.portfolio_intent import RetailPortfolioIntent
from equity_risk_engine.domain.quantity_portfolio import QuantityInstrumentType
from equity_risk_engine.domain.vocabulary import FailureCode, FindingCode

ACQUISITION_REQUEST_SCHEMA_VERSION: Final = "MARKET_DATA_ACQUISITION_REQUEST_V1"
TIINGO_EOD_FINALIZED_SESSION_POLICY_ID: Final = "TIINGO_EOD_FINALIZED_SESSION_V1"
_OPENFIGI_TIINGO_RESOLUTION_POLICY_ID: Final = "OPENFIGI_TIINGO_COMMON_STOCK_RESOLUTION_V1"

_DIGEST_PATTERN: Final[re.Pattern[str]] = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_TICKER_PATTERN: Final[re.Pattern[str]] = re.compile(r"^[A-Z0-9.-]{1,20}$", re.ASCII)
_TIINGO_FINALIZATION_TIME: Final = time(20, 15)
_TIINGO_TIME_ZONE: Final = ZoneInfo("America/New_York")


class AcquisitionContractError(ValueError):
    """Stable internal resolution/acquisition contract failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> AcquisitionContractError:
    return AcquisitionContractError(FailureCode(code), field=field)


def _identifier(value: object, *, code: str, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error(code, field) from None


def _optional_identifier(value: object, *, code: str, field: str) -> str | None:
    if value is None:
        return None
    return _identifier(value, code=code, field=field)


def _digest(value: object, *, code: str, field: str) -> str:
    if type(value) is not str or _DIGEST_PATTERN.fullmatch(value) is None:
        raise _error(code, field)
    return value


def _date(value: object, *, code: str, field: str) -> date:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise _error(code, field)
    return value


def _bool(value: object, *, code: str, field: str) -> bool:
    if type(value) is not bool:
        raise _error(code, field)
    return value


def sha256_bytes_id(value: bytes) -> str:
    """Hash exact response bytes without retaining them in an acquisition record."""

    if type(value) is not bytes:
        raise _error("ACQUISITION_RAW_RESPONSE_INVALID", "raw_response")
    return f"sha256-{sha256(value).hexdigest()}"


def provider_finalization_instant(
    session_date: object,
    cutoff_policy_id: object,
) -> datetime:
    """Return the exclusive freshness boundary for one accepted provider session."""

    if (
        type(cutoff_policy_id) is not str
        or cutoff_policy_id != TIINGO_EOD_FINALIZED_SESSION_POLICY_ID
    ):
        raise _error("ACQUISITION_CUTOFF_POLICY_INVALID", "cutoff_policy_id")
    checked_session = _date(
        session_date,
        code="ACQUISITION_FINALIZED_SESSION_INVALID",
        field="session_date",
    )
    try:
        USEquitiesCalendar().session(checked_session)
        local_cutoff = datetime.combine(
            checked_session,
            _TIINGO_FINALIZATION_TIME,
            tzinfo=_TIINGO_TIME_ZONE,
        )
        return to_utc_instant(local_cutoff)
    except ValueError:
        raise _error("ACQUISITION_FINALIZED_SESSION_INVALID", "session_date") from None


def select_provider_finalized_session(
    observed_at: object,
    cutoff_policy_id: object,
) -> MarketSession:
    """Select the latest session past the accepted Tiingo EOD cutoff."""

    if (
        type(cutoff_policy_id) is not str
        or cutoff_policy_id != TIINGO_EOD_FINALIZED_SESSION_POLICY_ID
    ):
        raise _error("ACQUISITION_CUTOFF_POLICY_INVALID", "cutoff_policy_id")
    try:
        local_observed = to_utc_instant(observed_at).astimezone(_TIINGO_TIME_ZONE)
        calendar = USEquitiesCalendar()
        local_date = local_observed.date()
        latest = calendar.latest_session_on_or_before(local_date)
        if latest.session_date == local_date and to_utc_instant(
            local_observed
        ) < provider_finalization_instant(latest.session_date, cutoff_policy_id):
            latest = calendar.previous_session(local_date)
    except ValueError:
        raise _error("ACQUISITION_FINALIZED_SESSION_INVALID", "observed_at") from None
    return latest


@dataclass(frozen=True, slots=True, init=False)
class ProviderPolicyRef:
    """Opaque policy identity plus the accepted safe provider version lineage."""

    provider_policy_id: str
    provider: str
    provider_version: str
    endpoint_schema_version: str
    resolution_policy_version: str
    freshness_policy_version: str
    retry_policy_version: str
    attribution_version: str
    licensing_policy_version: str

    def __init__(
        self,
        *,
        provider_policy_id: object,
        provider: object,
        provider_version: object,
        endpoint_schema_version: object,
        resolution_policy_version: object,
        freshness_policy_version: object,
        retry_policy_version: object,
        attribution_version: object,
        licensing_policy_version: object,
    ) -> None:
        fields = {
            "provider_policy_id": provider_policy_id,
            "provider": provider,
            "provider_version": provider_version,
            "endpoint_schema_version": endpoint_schema_version,
            "resolution_policy_version": resolution_policy_version,
            "freshness_policy_version": freshness_policy_version,
            "retry_policy_version": retry_policy_version,
            "attribution_version": attribution_version,
            "licensing_policy_version": licensing_policy_version,
        }
        for name, value in fields.items():
            object.__setattr__(
                self,
                name,
                _identifier(value, code="PROVIDER_POLICY_INVALID", field=name),
            )

    def canonical_payload(self) -> dict[str, str]:
        """Return the safe provider-policy lineage used by acquisition identity."""

        return {
            "attribution_version": self.attribution_version,
            "endpoint_schema_version": self.endpoint_schema_version,
            "freshness_policy_version": self.freshness_policy_version,
            "licensing_policy_version": self.licensing_policy_version,
            "provider": self.provider,
            "provider_policy_id": self.provider_policy_id,
            "provider_version": self.provider_version,
            "resolution_policy_version": self.resolution_policy_version,
            "retry_policy_version": self.retry_policy_version,
        }


def _accepted_endpoint_values(value: object) -> tuple[tuple[str, str], ...]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Iterable):
        raise _error("RESOLUTION_ENDPOINT_EVIDENCE_INVALID", "accepted_values")
    rows = tuple(value)
    if not rows or any(type(row) is not tuple or len(row) != 2 for row in rows):
        raise _error("RESOLUTION_ENDPOINT_EVIDENCE_INVALID", "accepted_values")
    checked = tuple(
        (
            _identifier(
                row[0],
                code="RESOLUTION_ENDPOINT_EVIDENCE_INVALID",
                field="accepted_value_name",
            ),
            _identifier(
                row[1],
                code="RESOLUTION_ENDPOINT_EVIDENCE_INVALID",
                field="accepted_value",
            ),
        )
        for row in rows
    )
    try:
        return canonical_order(checked, key=lambda row: row[0])
    except ValueError:
        raise _error(
            "RESOLUTION_ENDPOINT_EVIDENCE_INVALID",
            "accepted_values",
        ) from None


@dataclass(frozen=True, slots=True, init=False)
class ResolutionEndpointEvidence:
    """One immutable endpoint response and its accepted normalized resolution values."""

    endpoint_id: str
    endpoint_schema_version: str
    retrieval_instant: datetime
    response_digest: str
    accepted_values: tuple[tuple[str, str], ...]

    def __init__(
        self,
        *,
        endpoint_id: object,
        endpoint_schema_version: object,
        retrieval_instant: object,
        response_digest: object,
        accepted_values: object,
    ) -> None:
        try:
            checked_retrieval = to_utc_instant(retrieval_instant)
        except ValueError:
            raise _error(
                "RESOLUTION_ENDPOINT_EVIDENCE_INVALID",
                "retrieval_instant",
            ) from None
        object.__setattr__(
            self,
            "endpoint_id",
            _identifier(
                endpoint_id,
                code="RESOLUTION_ENDPOINT_EVIDENCE_INVALID",
                field="endpoint_id",
            ),
        )
        object.__setattr__(
            self,
            "endpoint_schema_version",
            _identifier(
                endpoint_schema_version,
                code="RESOLUTION_ENDPOINT_EVIDENCE_INVALID",
                field="endpoint_schema_version",
            ),
        )
        object.__setattr__(self, "retrieval_instant", checked_retrieval)
        object.__setattr__(
            self,
            "response_digest",
            _digest(
                response_digest,
                code="RESOLUTION_ENDPOINT_EVIDENCE_INVALID",
                field="response_digest",
            ),
        )
        object.__setattr__(self, "accepted_values", _accepted_endpoint_values(accepted_values))

    def canonical_payload(self) -> dict[str, object]:
        """Return the exact safe endpoint evidence committed by resolution identity."""

        return {
            "accepted_values": dict(self.accepted_values),
            "endpoint_id": self.endpoint_id,
            "endpoint_schema_version": self.endpoint_schema_version,
            "response_digest": self.response_digest,
            "retrieval_instant": self.retrieval_instant,
        }


def _resolution_endpoint_evidence(value: object) -> tuple[ResolutionEndpointEvidence, ...]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Iterable):
        raise _error("RESOLUTION_ENDPOINT_EVIDENCE_INVALID", "endpoint_evidence")
    rows = tuple(value)
    if any(type(row) is not ResolutionEndpointEvidence for row in rows):
        raise _error("RESOLUTION_ENDPOINT_EVIDENCE_INVALID", "endpoint_evidence")
    try:
        return canonical_order(rows, key=lambda row: row.endpoint_id)
    except ValueError:
        raise _error(
            "RESOLUTION_ENDPOINT_EVIDENCE_INVALID",
            "endpoint_evidence",
        ) from None


@dataclass(frozen=True, slots=True, init=False)
class ResolutionSourceEvidence:
    """One immutable source row retaining its distinct endpoint evidence."""

    source_id: str
    source_version: str
    endpoint_schema_version: str
    retrieval_instant: datetime
    response_digest: str
    endpoint_evidence: tuple[ResolutionEndpointEvidence, ...]

    def __init__(
        self,
        *,
        source_id: object,
        source_version: object,
        endpoint_schema_version: object,
        retrieval_instant: object,
        response_digest: object,
        endpoint_evidence: object = (),
    ) -> None:
        try:
            checked_retrieval = to_utc_instant(retrieval_instant)
        except ValueError:
            raise _error("RESOLUTION_SOURCE_EVIDENCE_INVALID", "retrieval_instant") from None
        object.__setattr__(
            self,
            "source_id",
            _identifier(
                source_id,
                code="RESOLUTION_SOURCE_EVIDENCE_INVALID",
                field="source_id",
            ),
        )
        object.__setattr__(
            self,
            "source_version",
            _identifier(
                source_version,
                code="RESOLUTION_SOURCE_EVIDENCE_INVALID",
                field="source_version",
            ),
        )
        object.__setattr__(
            self,
            "endpoint_schema_version",
            _identifier(
                endpoint_schema_version,
                code="RESOLUTION_SOURCE_EVIDENCE_INVALID",
                field="endpoint_schema_version",
            ),
        )
        checked_response_digest = _digest(
            response_digest,
            code="RESOLUTION_SOURCE_EVIDENCE_INVALID",
            field="response_digest",
        )
        try:
            checked_endpoint_evidence = _resolution_endpoint_evidence(endpoint_evidence)
        except AcquisitionContractError:
            raise _error(
                "RESOLUTION_SOURCE_EVIDENCE_INVALID",
                "endpoint_evidence",
            ) from None
        if checked_endpoint_evidence:
            expected_digest = (
                checked_endpoint_evidence[0].response_digest
                if len(checked_endpoint_evidence) == 1
                else canonical_sha256_id(
                    [row.canonical_payload() for row in checked_endpoint_evidence]
                )
            )
            if (
                checked_retrieval != max(row.retrieval_instant for row in checked_endpoint_evidence)
                or checked_response_digest != expected_digest
            ):
                raise _error(
                    "RESOLUTION_SOURCE_EVIDENCE_INVALID",
                    "endpoint_evidence",
                )
        object.__setattr__(self, "retrieval_instant", checked_retrieval)
        object.__setattr__(
            self,
            "response_digest",
            checked_response_digest,
        )
        object.__setattr__(self, "endpoint_evidence", checked_endpoint_evidence)

    def canonical_payload(self) -> dict[str, object]:
        """Return the safe identity payload; raw responses are never retained here."""

        payload: dict[str, object] = {
            "endpoint_schema_version": self.endpoint_schema_version,
            "response_digest": self.response_digest,
            "retrieval_instant": self.retrieval_instant,
            "source_id": self.source_id,
            "source_version": self.source_version,
        }
        if self.endpoint_evidence:
            payload["endpoint_evidence"] = [
                row.canonical_payload() for row in self.endpoint_evidence
            ]
        return payload


def _resolution_source_evidence(value: object) -> tuple[ResolutionSourceEvidence, ...]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Iterable):
        raise _error("RESOLUTION_SOURCE_EVIDENCE_INVALID", "source_evidence")
    rows = tuple(value)
    if any(type(row) is not ResolutionSourceEvidence for row in rows):
        raise _error("RESOLUTION_SOURCE_EVIDENCE_INVALID", "source_evidence")
    endpoint_ids = [endpoint.endpoint_id for row in rows for endpoint in row.endpoint_evidence]
    if len(endpoint_ids) != len(set(endpoint_ids)):
        raise _error("RESOLUTION_SOURCE_EVIDENCE_DUPLICATE", "endpoint_evidence")
    try:
        return canonical_order(rows, key=lambda row: row.source_id)
    except ValueError:
        raise _error("RESOLUTION_SOURCE_EVIDENCE_DUPLICATE", "source_evidence") from None


def _resolution_endpoint_values(
    source_evidence: tuple[ResolutionSourceEvidence, ...],
) -> dict[str, dict[str, str]]:
    return {
        endpoint.endpoint_id: dict(endpoint.accepted_values)
        for source in source_evidence
        for endpoint in source.endpoint_evidence
    }


def _accepted_resolution_evidence_matches(
    source_evidence: tuple[ResolutionSourceEvidence, ...],
    *,
    require_exact_evidence: bool,
    provider_symbol: str,
    exchange: str,
    currency: str,
    security_name: str,
    effective_from: date,
    effective_to: date,
    figi: str | None,
    composite_figi: str | None,
    share_class_figi: str | None,
) -> bool:
    endpoint_values = _resolution_endpoint_values(source_evidence)
    required_ids = {
        "OPENFIGI_V3_MAPPING",
        "TIINGO_EOD_V1_CATALOG",
        "TIINGO_EOD_V1_METADATA",
    }
    present_required_ids = required_ids.intersection(endpoint_values)
    if not present_required_ids:
        return not require_exact_evidence
    if present_required_ids != required_ids:
        return False
    if require_exact_evidence:
        source_endpoints = {
            source.source_id: {endpoint.endpoint_id for endpoint in source.endpoint_evidence}
            for source in source_evidence
        }
        if source_endpoints != {
            "OPENFIGI_V3_MAPPING": {"OPENFIGI_V3_MAPPING"},
            "TIINGO_EOD_V1_METADATA_CATALOG": {
                "TIINGO_EOD_V1_CATALOG",
                "TIINGO_EOD_V1_METADATA",
            },
        }:
            return False
    openfigi = endpoint_values["OPENFIGI_V3_MAPPING"]
    catalog = endpoint_values["TIINGO_EOD_V1_CATALOG"]
    metadata = endpoint_values["TIINGO_EOD_V1_METADATA"]
    expected_from = effective_from.isoformat()
    expected_to = effective_to.isoformat()
    return (
        openfigi.get("figi") == figi
        and openfigi.get("composite_figi") == composite_figi
        and openfigi.get("share_class_figi") == share_class_figi
        and catalog.get("ticker") == provider_symbol
        and metadata.get("ticker") == provider_symbol
        and catalog.get("exchange") == exchange
        and metadata.get("exchange") == exchange
        and catalog.get("currency") == currency
        and catalog.get("effective_from") == expected_from
        and metadata.get("effective_from") == expected_from
        and catalog.get("effective_to") == expected_to
        and metadata.get("effective_to") == expected_to
        and metadata.get("name") == security_name
    )


class ProviderInstrumentClass(StrEnum):
    """Provider-neutral taxonomy needed to apply the Release 1 support policy."""

    COMMON_EQUITY = "COMMON_EQUITY"
    ETF = "ETF"
    LEVERAGED_ETF = "LEVERAGED_ETF"
    INVERSE_ETF = "INVERSE_ETF"
    ADR = "ADR"
    CLOSED_END_FUND = "CLOSED_END_FUND"
    ETN = "ETN"
    PREFERRED = "PREFERRED"
    MUTUAL_FUND = "MUTUAL_FUND"
    DERIVATIVE = "DERIVATIVE"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True, init=False)
class ResolutionRequest:
    """One source-intent ticker request under an exact provider policy."""

    source_intent_id: str
    entered_ticker: str
    lookup_ticker: str
    provider_policy: ProviderPolicyRef

    def __init__(
        self,
        *,
        source_intent_id: object,
        entered_ticker: object,
        lookup_ticker: object,
        provider_policy: object,
    ) -> None:
        checked_source = _digest(
            source_intent_id,
            code="RESOLUTION_SOURCE_INTENT_INVALID",
            field="source_intent_id",
        )
        if type(entered_ticker) is not str or not entered_ticker:
            raise _error("RESOLUTION_TICKER_INVALID", "entered_ticker")
        if type(lookup_ticker) is not str or _TICKER_PATTERN.fullmatch(lookup_ticker) is None:
            raise _error("RESOLUTION_TICKER_INVALID", "lookup_ticker")
        if type(provider_policy) is not ProviderPolicyRef:
            raise _error("PROVIDER_POLICY_INVALID", "provider_policy")
        object.__setattr__(self, "source_intent_id", checked_source)
        object.__setattr__(self, "entered_ticker", entered_ticker)
        object.__setattr__(self, "lookup_ticker", lookup_ticker)
        object.__setattr__(self, "provider_policy", provider_policy)


@dataclass(frozen=True, slots=True, init=False)
class ProviderResolutionCandidate:
    """One immutable provider-neutral candidate before support selection."""

    provider: str
    provider_symbol: str
    stable_provider_identifier: str | None
    exchange: str
    currency: str
    instrument_class: ProviderInstrumentClass
    active: bool
    security_name: str
    effective_from: date
    effective_to: date
    retrieval_instant: datetime
    response_digest: str
    history_continuous: bool
    us_listed: bool
    metadata_consistent: bool
    security_id: str
    provider_resolution_id: str
    source_evidence: tuple[ResolutionSourceEvidence, ...]
    figi: str | None
    composite_figi: str | None
    share_class_figi: str | None

    def __init__(
        self,
        *,
        provider: object,
        provider_symbol: object,
        stable_provider_identifier: object,
        exchange: object,
        currency: object,
        instrument_class: object,
        active: object,
        security_name: object,
        effective_from: object,
        effective_to: object,
        retrieval_instant: object,
        response_digest: object,
        history_continuous: object,
        us_listed: object,
        metadata_consistent: object,
        security_id: object,
        provider_resolution_id: object,
        source_evidence: object = (),
        figi: object = None,
        composite_figi: object = None,
        share_class_figi: object = None,
    ) -> None:
        checked_from = _date(
            effective_from,
            code="RESOLUTION_EFFECTIVE_INTERVAL_INVALID",
            field="effective_from",
        )
        checked_to = _date(
            effective_to,
            code="RESOLUTION_EFFECTIVE_INTERVAL_INVALID",
            field="effective_to",
        )
        if checked_from > checked_to:
            raise _error("RESOLUTION_EFFECTIVE_INTERVAL_INVALID", "effective_interval")
        if type(instrument_class) is not ProviderInstrumentClass:
            raise _error("RESOLUTION_TAXONOMY_INVALID", "instrument_class")
        try:
            checked_retrieval = to_utc_instant(retrieval_instant)
        except ValueError:
            raise _error("RESOLUTION_RETRIEVAL_INSTANT_INVALID", "retrieval_instant") from None
        checked_response_digest = _digest(
            response_digest,
            code="RESOLUTION_RESPONSE_DIGEST_INVALID",
            field="response_digest",
        )
        checked_source_evidence = _resolution_source_evidence(source_evidence)
        if checked_source_evidence:
            if checked_retrieval != max(row.retrieval_instant for row in checked_source_evidence):
                raise _error(
                    "RESOLUTION_SOURCE_EVIDENCE_INVALID",
                    "retrieval_instant",
                )
            expected_digest = canonical_sha256_id(
                [row.canonical_payload() for row in checked_source_evidence]
            )
            if checked_response_digest != expected_digest:
                raise _error(
                    "RESOLUTION_SOURCE_EVIDENCE_INVALID",
                    "response_digest",
                )

        object.__setattr__(
            self,
            "provider",
            _identifier(provider, code="RESOLUTION_METADATA_INVALID", field="provider"),
        )
        object.__setattr__(
            self,
            "provider_symbol",
            _identifier(
                provider_symbol,
                code="RESOLUTION_METADATA_INVALID",
                field="provider_symbol",
            ),
        )
        object.__setattr__(
            self,
            "stable_provider_identifier",
            _optional_identifier(
                stable_provider_identifier,
                code="RESOLUTION_METADATA_INVALID",
                field="stable_provider_identifier",
            ),
        )
        object.__setattr__(
            self,
            "exchange",
            _identifier(exchange, code="RESOLUTION_METADATA_INVALID", field="exchange"),
        )
        object.__setattr__(
            self,
            "currency",
            _identifier(currency, code="RESOLUTION_METADATA_INVALID", field="currency"),
        )
        object.__setattr__(self, "instrument_class", instrument_class)
        object.__setattr__(
            self,
            "active",
            _bool(active, code="RESOLUTION_METADATA_INVALID", field="active"),
        )
        object.__setattr__(
            self,
            "security_name",
            _identifier(
                security_name,
                code="RESOLUTION_METADATA_INVALID",
                field="security_name",
            ),
        )
        object.__setattr__(self, "effective_from", checked_from)
        object.__setattr__(self, "effective_to", checked_to)
        object.__setattr__(self, "retrieval_instant", checked_retrieval)
        object.__setattr__(self, "response_digest", checked_response_digest)
        object.__setattr__(
            self,
            "history_continuous",
            _bool(
                history_continuous,
                code="RESOLUTION_METADATA_INVALID",
                field="history_continuous",
            ),
        )
        object.__setattr__(
            self,
            "us_listed",
            _bool(us_listed, code="RESOLUTION_METADATA_INVALID", field="us_listed"),
        )
        object.__setattr__(
            self,
            "metadata_consistent",
            _bool(
                metadata_consistent,
                code="RESOLUTION_METADATA_INVALID",
                field="metadata_consistent",
            ),
        )
        object.__setattr__(
            self,
            "security_id",
            _identifier(
                security_id,
                code="RESOLUTION_IDENTITY_INVALID",
                field="security_id",
            ),
        )
        object.__setattr__(
            self,
            "provider_resolution_id",
            _identifier(
                provider_resolution_id,
                code="RESOLUTION_IDENTITY_INVALID",
                field="provider_resolution_id",
            ),
        )
        for field, value in {
            "figi": figi,
            "composite_figi": composite_figi,
            "share_class_figi": share_class_figi,
        }.items():
            object.__setattr__(
                self,
                field,
                _optional_identifier(
                    value,
                    code="RESOLUTION_IDENTITY_INVALID",
                    field=field,
                ),
            )
        if any(
            value is not None for value in (self.figi, self.composite_figi, self.share_class_figi)
        ) and (
            self.figi is None
            or self.composite_figi is None
            or self.share_class_figi is None
            or self.stable_provider_identifier != self.composite_figi
            or self.security_id != f"OPENFIGI:{self.composite_figi}"
        ):
            raise _error("RESOLUTION_IDENTITY_INVALID", "openfigi_identity")
        if not _accepted_resolution_evidence_matches(
            checked_source_evidence,
            require_exact_evidence=False,
            provider_symbol=self.provider_symbol,
            exchange=self.exchange,
            currency=self.currency,
            security_name=self.security_name,
            effective_from=self.effective_from,
            effective_to=self.effective_to,
            figi=self.figi,
            composite_figi=self.composite_figi,
            share_class_figi=self.share_class_figi,
        ):
            raise _error("RESOLUTION_SOURCE_EVIDENCE_INVALID", "endpoint_evidence")
        object.__setattr__(self, "source_evidence", checked_source_evidence)


@dataclass(frozen=True, slots=True, init=False)
class ProviderResolutionRecord:
    """One accepted supported resolution with complete provider evidence."""

    provider: str
    provider_policy_id: str
    resolution_policy_version: str
    user_ticker: str
    lookup_ticker: str
    provider_symbol: str
    stable_provider_identifier: str | None
    exchange: str
    currency: str
    instrument_type: QuantityInstrumentType
    active: bool
    security_name: str
    effective_from: date
    effective_to: date
    retrieval_instant: datetime
    response_digest: str
    security_id: str
    provider_resolution_id: str
    source_intent_id: str
    finding_codes: tuple[FindingCode, ...]
    source_evidence: tuple[ResolutionSourceEvidence, ...]
    figi: str | None
    composite_figi: str | None
    share_class_figi: str | None

    def __init__(
        self,
        *,
        provider: object,
        provider_policy_id: object,
        resolution_policy_version: object,
        user_ticker: object,
        lookup_ticker: object,
        provider_symbol: object,
        stable_provider_identifier: object,
        exchange: object,
        currency: object,
        instrument_type: object,
        active: object,
        security_name: object,
        effective_from: object,
        effective_to: object,
        retrieval_instant: object,
        response_digest: object,
        security_id: object,
        provider_resolution_id: object,
        source_intent_id: object,
        finding_codes: object,
        source_evidence: object = (),
        figi: object = None,
        composite_figi: object = None,
        share_class_figi: object = None,
    ) -> None:
        checked_from = _date(
            effective_from,
            code="RESOLUTION_RECORD_INVALID",
            field="effective_from",
        )
        checked_to = _date(
            effective_to,
            code="RESOLUTION_RECORD_INVALID",
            field="effective_to",
        )
        if checked_from > checked_to:
            raise _error("RESOLUTION_RECORD_INVALID", "effective_interval")
        if (
            type(user_ticker) is not str
            or not user_ticker
            or _TICKER_PATTERN.fullmatch(user_ticker.upper()) is None
            or type(lookup_ticker) is not str
            or _TICKER_PATTERN.fullmatch(lookup_ticker) is None
            or user_ticker.upper() != lookup_ticker
            or type(currency) is not str
            or currency != "USD"
            or type(instrument_type) is not QuantityInstrumentType
            or instrument_type not in {QuantityInstrumentType.EQUITY, QuantityInstrumentType.ETF}
            or type(active) is not bool
            or not active
        ):
            raise _error("RESOLUTION_RECORD_INVALID", "supported_security")
        try:
            checked_retrieval = to_utc_instant(retrieval_instant)
        except ValueError:
            raise _error("RESOLUTION_RECORD_INVALID", "retrieval_instant") from None
        checked_response_digest = _digest(
            response_digest,
            code="RESOLUTION_RECORD_INVALID",
            field="response_digest",
        )
        try:
            checked_source_evidence = _resolution_source_evidence(source_evidence)
        except AcquisitionContractError:
            raise _error("RESOLUTION_RECORD_INVALID", "source_evidence") from None
        if checked_source_evidence:
            if checked_retrieval != max(row.retrieval_instant for row in checked_source_evidence):
                raise _error("RESOLUTION_RECORD_INVALID", "retrieval_instant")
            expected_digest = canonical_sha256_id(
                [row.canonical_payload() for row in checked_source_evidence]
            )
            if checked_response_digest != expected_digest:
                raise _error("RESOLUTION_RECORD_INVALID", "response_digest")
        if isinstance(finding_codes, (str, bytes, bytearray)) or not isinstance(
            finding_codes, Iterable
        ):
            raise _error("RESOLUTION_RECORD_INVALID", "finding_codes")
        checked_findings = tuple(finding_codes)
        if any(type(code) is not FindingCode for code in checked_findings) or len(
            set(checked_findings)
        ) != len(checked_findings):
            raise _error("RESOLUTION_RECORD_INVALID", "finding_codes")

        identifier_fields = {
            "provider": provider,
            "provider_policy_id": provider_policy_id,
            "resolution_policy_version": resolution_policy_version,
            "provider_symbol": provider_symbol,
            "exchange": exchange,
            "security_name": security_name,
            "security_id": security_id,
            "provider_resolution_id": provider_resolution_id,
        }
        for field, value in identifier_fields.items():
            object.__setattr__(
                self,
                field,
                _identifier(value, code="RESOLUTION_RECORD_INVALID", field=field),
            )
        object.__setattr__(self, "user_ticker", user_ticker)
        object.__setattr__(self, "lookup_ticker", lookup_ticker)
        object.__setattr__(
            self,
            "stable_provider_identifier",
            _optional_identifier(
                stable_provider_identifier,
                code="RESOLUTION_RECORD_INVALID",
                field="stable_provider_identifier",
            ),
        )
        object.__setattr__(self, "currency", currency)
        object.__setattr__(self, "instrument_type", instrument_type)
        object.__setattr__(self, "active", active)
        object.__setattr__(self, "effective_from", checked_from)
        object.__setattr__(self, "effective_to", checked_to)
        object.__setattr__(self, "retrieval_instant", checked_retrieval)
        object.__setattr__(self, "response_digest", checked_response_digest)
        object.__setattr__(
            self,
            "source_intent_id",
            _digest(
                source_intent_id,
                code="RESOLUTION_RECORD_INVALID",
                field="source_intent_id",
            ),
        )
        object.__setattr__(self, "finding_codes", checked_findings)
        for field, value in {
            "figi": figi,
            "composite_figi": composite_figi,
            "share_class_figi": share_class_figi,
        }.items():
            object.__setattr__(
                self,
                field,
                _optional_identifier(
                    value,
                    code="RESOLUTION_RECORD_INVALID",
                    field=field,
                ),
            )
        if any(
            value is not None for value in (self.figi, self.composite_figi, self.share_class_figi)
        ) and (
            self.figi is None
            or self.composite_figi is None
            or self.share_class_figi is None
            or self.stable_provider_identifier != self.composite_figi
            or self.security_id != f"OPENFIGI:{self.composite_figi}"
        ):
            raise _error("RESOLUTION_RECORD_INVALID", "openfigi_identity")
        exact_openfigi_tiingo_policy = (
            self.resolution_policy_version == _OPENFIGI_TIINGO_RESOLUTION_POLICY_ID
        )
        if exact_openfigi_tiingo_policy and (
            self.figi is None or self.composite_figi is None or self.share_class_figi is None
        ):
            raise _error("RESOLUTION_RECORD_INVALID", "openfigi_identity")
        if not _accepted_resolution_evidence_matches(
            checked_source_evidence,
            require_exact_evidence=exact_openfigi_tiingo_policy,
            provider_symbol=self.provider_symbol,
            exchange=self.exchange,
            currency=self.currency,
            security_name=self.security_name,
            effective_from=self.effective_from,
            effective_to=self.effective_to,
            figi=self.figi,
            composite_figi=self.composite_figi,
            share_class_figi=self.share_class_figi,
        ):
            raise _error("RESOLUTION_RECORD_INVALID", "endpoint_evidence")
        object.__setattr__(self, "source_evidence", checked_source_evidence)


def require_supported_resolution_record(value: object) -> ProviderResolutionRecord:
    """Defensively revalidate a record returned by an untrusted provider port."""

    if type(value) is not ProviderResolutionRecord:
        raise _error("RESOLUTION_RECORD_INVALID", "resolution_record")
    try:
        checked = ProviderResolutionRecord(
            provider=value.provider,
            provider_policy_id=value.provider_policy_id,
            resolution_policy_version=value.resolution_policy_version,
            user_ticker=value.user_ticker,
            lookup_ticker=value.lookup_ticker,
            provider_symbol=value.provider_symbol,
            stable_provider_identifier=value.stable_provider_identifier,
            exchange=value.exchange,
            currency=value.currency,
            instrument_type=value.instrument_type,
            active=value.active,
            security_name=value.security_name,
            effective_from=value.effective_from,
            effective_to=value.effective_to,
            retrieval_instant=value.retrieval_instant,
            response_digest=value.response_digest,
            security_id=value.security_id,
            provider_resolution_id=value.provider_resolution_id,
            source_intent_id=value.source_intent_id,
            finding_codes=value.finding_codes,
            source_evidence=value.source_evidence,
            figi=value.figi,
            composite_figi=value.composite_figi,
            share_class_figi=value.share_class_figi,
        )
    except (AcquisitionContractError, AttributeError):
        raise _error("RESOLUTION_RECORD_INVALID", "resolution_record") from None
    if checked != value:
        raise _error("RESOLUTION_RECORD_INVALID", "resolution_record")
    return checked


class SecurityResolver(Protocol):
    """Provider-neutral resolution port; implementations own identifier derivation."""

    provider_policy: ProviderPolicyRef

    def resolve(self, request: ResolutionRequest) -> ProviderResolutionRecord:
        """Return one exact supported record or raise a typed contract failure."""
        ...


def _candidates(value: object) -> tuple[ProviderResolutionCandidate, ...]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Iterable):
        raise _error("RESOLUTION_CANDIDATES_INVALID", "candidates")
    rows = tuple(value)
    if any(type(row) is not ProviderResolutionCandidate for row in rows):
        raise _error("RESOLUTION_CANDIDATES_INVALID", "candidates")
    return rows


def resolve_candidate(
    request: ResolutionRequest,
    candidates: object,
) -> ProviderResolutionRecord:
    """Select exactly one supported candidate without guessing or substitution."""

    if type(request) is not ResolutionRequest:
        raise _error("RESOLUTION_REQUEST_INVALID", "request")
    rows = _candidates(candidates)
    if not rows:
        raise _error("RESOLUTION_NOT_FOUND", "candidates")
    if len(rows) != 1:
        raise _error("RESOLUTION_AMBIGUOUS", "candidates")
    candidate = rows[0]
    if candidate.provider != request.provider_policy.provider:
        raise _error("RESOLUTION_PROVIDER_MISMATCH", "provider")
    if not candidate.active:
        raise _error("RESOLUTION_INACTIVE", "active")
    if not candidate.us_listed:
        raise _error("RESOLUTION_LISTING_UNSUPPORTED", "us_listed")
    if candidate.currency != "USD":
        raise _error("RESOLUTION_CURRENCY_UNSUPPORTED", "currency")
    if not candidate.history_continuous:
        raise _error("RESOLUTION_HISTORY_DISCONTINUOUS", "history_continuous")
    if not candidate.metadata_consistent:
        raise _error("RESOLUTION_METADATA_INCONSISTENT", "metadata_consistent")

    findings: tuple[FindingCode, ...] = ()
    if candidate.instrument_class is ProviderInstrumentClass.COMMON_EQUITY:
        instrument_type = QuantityInstrumentType.EQUITY
    elif candidate.instrument_class is ProviderInstrumentClass.ETF:
        instrument_type = QuantityInstrumentType.ETF
    elif candidate.instrument_class in {
        ProviderInstrumentClass.LEVERAGED_ETF,
        ProviderInstrumentClass.INVERSE_ETF,
    }:
        instrument_type = QuantityInstrumentType.ETF
        findings = (FindingCode("COMPLEX_ETF_PATH_DEPENDENCE_WARNING"),)
    else:
        raise _error("RESOLUTION_INSTRUMENT_UNSUPPORTED", "instrument_class")

    return ProviderResolutionRecord(
        provider=candidate.provider,
        provider_policy_id=request.provider_policy.provider_policy_id,
        resolution_policy_version=request.provider_policy.resolution_policy_version,
        user_ticker=request.entered_ticker,
        lookup_ticker=request.lookup_ticker,
        provider_symbol=candidate.provider_symbol,
        stable_provider_identifier=candidate.stable_provider_identifier,
        exchange=candidate.exchange,
        currency=candidate.currency,
        instrument_type=instrument_type,
        active=candidate.active,
        security_name=candidate.security_name,
        effective_from=candidate.effective_from,
        effective_to=candidate.effective_to,
        retrieval_instant=candidate.retrieval_instant,
        response_digest=candidate.response_digest,
        security_id=candidate.security_id,
        provider_resolution_id=candidate.provider_resolution_id,
        source_intent_id=request.source_intent_id,
        finding_codes=findings,
        source_evidence=candidate.source_evidence,
        figi=candidate.figi,
        composite_figi=candidate.composite_figi,
        share_class_figi=candidate.share_class_figi,
    )


def resolve_retail_portfolio(
    intent: RetailPortfolioIntent,
    resolver: SecurityResolver,
) -> tuple[ProviderResolutionRecord, ...]:
    """Resolve every entered row in order and reject canonical-security aliases."""

    if type(intent) is not RetailPortfolioIntent:
        raise _error("RESOLUTION_SOURCE_INTENT_INVALID", "intent")
    policy = resolver.provider_policy
    if type(policy) is not ProviderPolicyRef:
        raise _error("PROVIDER_POLICY_INVALID", "provider_policy")
    seen_security_ids: set[str] = set()
    records: list[ProviderResolutionRecord] = []
    for row in intent.holding_rows:
        request = ResolutionRequest(
            source_intent_id=intent.source_intent_id,
            entered_ticker=row.entered_ticker,
            lookup_ticker=row.lookup_ticker,
            provider_policy=policy,
        )
        record = require_supported_resolution_record(resolver.resolve(request))
        if (
            record.source_intent_id != intent.source_intent_id
            or record.user_ticker != row.entered_ticker
            or record.lookup_ticker != row.lookup_ticker
            or record.provider != policy.provider
            or record.provider_policy_id != policy.provider_policy_id
            or record.resolution_policy_version != policy.resolution_policy_version
        ):
            raise _error("RESOLUTION_RECORD_MISMATCH", "resolution_record")
        if record.security_id in seen_security_ids:
            raise _error("RESOLUTION_DUPLICATE_SECURITY", "security_id")
        seen_security_ids.add(record.security_id)
        records.append(record)
    return tuple(records)


def _resolution_records(value: object) -> tuple[ProviderResolutionRecord, ...]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Iterable):
        raise _error("ACQUISITION_SCOPE_INVALID", "resolution_records")
    rows = tuple(value)
    if not rows:
        raise _error("ACQUISITION_SCOPE_INVALID", "resolution_records")
    try:
        checked_rows = tuple(require_supported_resolution_record(row) for row in rows)
    except AcquisitionContractError:
        raise _error("ACQUISITION_SCOPE_INVALID", "resolution_records") from None
    try:
        return canonical_order(checked_rows, key=lambda row: row.security_id)
    except ValueError:
        raise _error("ACQUISITION_SCOPE_DUPLICATE_SECURITY", "resolution_records") from None


@dataclass(frozen=True, slots=True, init=False)
class AcquisitionRequest:
    """Canonical provider-only work request; not a financial calculation."""

    provider_policy: ProviderPolicyRef
    resolution_records: tuple[ProviderResolutionRecord, ...]
    start_date: date
    end_date: date
    finalized_session_date: date
    calendar_id: str
    calendar_version: str
    acquisition_request_id: str

    def __init__(
        self,
        *,
        provider_policy: object,
        resolution_records: object,
        start_date: object,
        end_date: object,
        finalized_session_date: object,
        calendar_id: object,
        calendar_version: object,
    ) -> None:
        if type(provider_policy) is not ProviderPolicyRef:
            raise _error("PROVIDER_POLICY_INVALID", "provider_policy")
        rows = _resolution_records(resolution_records)
        for row in rows:
            if (
                row.provider != provider_policy.provider
                or row.provider_policy_id != provider_policy.provider_policy_id
                or row.resolution_policy_version != provider_policy.resolution_policy_version
            ):
                raise _error("ACQUISITION_SCOPE_POLICY_MISMATCH", "resolution_records")
        checked_start = _date(start_date, code="ACQUISITION_DATE_RANGE_INVALID", field="start_date")
        checked_end = _date(end_date, code="ACQUISITION_DATE_RANGE_INVALID", field="end_date")
        checked_finalized = _date(
            finalized_session_date,
            code="ACQUISITION_FINALIZED_SESSION_INVALID",
            field="finalized_session_date",
        )
        if checked_start > checked_end or not checked_start <= checked_finalized <= checked_end:
            raise _error("ACQUISITION_DATE_RANGE_INVALID", "date_range")
        if (
            type(calendar_id) is not str
            or calendar_id != US_EQUITIES_CALENDAR_ID
            or type(calendar_version) is not str
            or calendar_version != US_EQUITIES_CALENDAR_VERSION
        ):
            raise _error("ACQUISITION_CALENDAR_INVALID", "calendar")
        try:
            if not USEquitiesCalendar().is_session(checked_finalized):
                raise _error("ACQUISITION_FINALIZED_SESSION_INVALID", "finalized_session_date")
        except ValueError:
            raise _error(
                "ACQUISITION_FINALIZED_SESSION_INVALID", "finalized_session_date"
            ) from None

        object.__setattr__(self, "provider_policy", provider_policy)
        object.__setattr__(self, "resolution_records", rows)
        object.__setattr__(self, "start_date", checked_start)
        object.__setattr__(self, "end_date", checked_end)
        object.__setattr__(self, "finalized_session_date", checked_finalized)
        object.__setattr__(self, "calendar_id", calendar_id)
        object.__setattr__(self, "calendar_version", calendar_version)
        object.__setattr__(
            self,
            "acquisition_request_id",
            canonical_sha256_id(self.canonical_payload()),
        )

    def canonical_payload(self) -> dict[str, object]:
        """Return a defensive provider-only acquisition request identity preimage."""

        return {
            "acquisition_schema_version": ACQUISITION_REQUEST_SCHEMA_VERSION,
            "calendar_id": self.calendar_id,
            "calendar_version": self.calendar_version,
            "end_date": self.end_date,
            "finalized_session_date": self.finalized_session_date,
            "provider_policy": self.provider_policy.canonical_payload(),
            "resolved_symbol_scope": [
                {
                    "provider_resolution_id": row.provider_resolution_id,
                    "provider_symbol": row.provider_symbol,
                    "security_id": row.security_id,
                }
                for row in self.resolution_records
            ],
            "start_date": self.start_date,
        }


class AcquisitionRecordType(StrEnum):
    """Canonical provider-content record families at the M1 handoff."""

    PRICE = "PRICE"
    CORPORATE_ACTION = "CORPORATE_ACTION"
    AVAILABILITY = "AVAILABILITY"
    CORRECTION = "CORRECTION"


@dataclass(frozen=True, slots=True, init=False)
class CanonicalAcquisitionRecord:
    """Orderable canonical-content evidence without retaining licensed raw values."""

    record_type: AcquisitionRecordType
    security_id: str
    observation_date: date
    source_revision_id: str
    business_value_digest: str

    def __init__(
        self,
        *,
        record_type: object,
        security_id: object,
        observation_date: object,
        source_revision_id: object,
        business_value_digest: object,
    ) -> None:
        if type(record_type) is not AcquisitionRecordType:
            raise _error("ACQUISITION_RECORD_INVALID", "record_type")
        object.__setattr__(self, "record_type", record_type)
        object.__setattr__(
            self,
            "security_id",
            _identifier(security_id, code="ACQUISITION_RECORD_INVALID", field="security_id"),
        )
        object.__setattr__(
            self,
            "observation_date",
            _date(
                observation_date,
                code="ACQUISITION_RECORD_INVALID",
                field="observation_date",
            ),
        )
        object.__setattr__(
            self,
            "source_revision_id",
            _identifier(
                source_revision_id,
                code="ACQUISITION_RECORD_INVALID",
                field="source_revision_id",
            ),
        )
        object.__setattr__(
            self,
            "business_value_digest",
            _digest(
                business_value_digest,
                code="ACQUISITION_RECORD_INVALID",
                field="business_value_digest",
            ),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "business_value_digest": self.business_value_digest,
            "observation_date": self.observation_date,
            "record_type": self.record_type.value,
            "security_id": self.security_id,
            "source_revision_id": self.source_revision_id,
        }


def _canonical_records(value: object) -> tuple[CanonicalAcquisitionRecord, ...]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Iterable):
        raise _error("ACQUISITION_RECORD_INVALID", "canonical_records")
    rows = tuple(value)
    if not rows or any(type(row) is not CanonicalAcquisitionRecord for row in rows):
        raise _error("ACQUISITION_RECORD_INVALID", "canonical_records")
    try:
        return canonical_order(
            rows,
            key=lambda row: (
                row.record_type.value,
                row.security_id,
                row.observation_date,
                row.source_revision_id,
            ),
        )
    except ValueError:
        raise _error("ACQUISITION_RECORD_DUPLICATE", "canonical_records") from None


def _optional_nonnegative_int(value: object, *, field: str) -> int | None:
    if value is None:
        return None
    if type(value) is not int or not 0 <= value <= (2**63 - 1):
        raise _error("ACQUISITION_RESPONSE_METADATA_INVALID", field)
    return value


@dataclass(frozen=True, slots=True, init=False)
class SafeResponseMetadata:
    """Bounded retained response metadata with no URL, header, body, or secret."""

    status_family: int
    byte_count: int
    provider_request_id: str | None
    rate_limit_remaining: int | None
    endpoint_id: str | None
    retry_after_seconds: int | None
    rate_limit_reset_seconds: int | None
    elapsed_milliseconds: int | None

    def __init__(
        self,
        *,
        status_family: object,
        byte_count: object,
        provider_request_id: object = None,
        rate_limit_remaining: object = None,
        endpoint_id: object = None,
        retry_after_seconds: object = None,
        rate_limit_reset_seconds: object = None,
        elapsed_milliseconds: object = None,
    ) -> None:
        if (
            type(status_family) is not int
            or not 1 <= status_family <= 5
            or type(byte_count) is not int
            or byte_count < 0
        ):
            raise _error("ACQUISITION_RESPONSE_METADATA_INVALID", "safe_response_metadata")
        checked_rate_limit = _optional_nonnegative_int(
            rate_limit_remaining,
            field="rate_limit_remaining",
        )
        checked_retry_after = _optional_nonnegative_int(
            retry_after_seconds,
            field="retry_after_seconds",
        )
        checked_rate_limit_reset = _optional_nonnegative_int(
            rate_limit_reset_seconds,
            field="rate_limit_reset_seconds",
        )
        checked_elapsed = _optional_nonnegative_int(
            elapsed_milliseconds,
            field="elapsed_milliseconds",
        )
        object.__setattr__(self, "status_family", status_family)
        object.__setattr__(self, "byte_count", byte_count)
        object.__setattr__(
            self,
            "provider_request_id",
            _optional_identifier(
                provider_request_id,
                code="ACQUISITION_RESPONSE_METADATA_INVALID",
                field="provider_request_id",
            ),
        )
        object.__setattr__(self, "rate_limit_remaining", checked_rate_limit)
        object.__setattr__(
            self,
            "endpoint_id",
            _optional_identifier(
                endpoint_id,
                code="ACQUISITION_RESPONSE_METADATA_INVALID",
                field="endpoint_id",
            ),
        )
        object.__setattr__(self, "retry_after_seconds", checked_retry_after)
        object.__setattr__(self, "rate_limit_reset_seconds", checked_rate_limit_reset)
        object.__setattr__(self, "elapsed_milliseconds", checked_elapsed)


@dataclass(frozen=True, slots=True, init=False)
class ProviderCallAttempt:
    """Safe immutable lineage for one physical provider HTTP call."""

    provider_call_id: str
    endpoint_id: str
    retry_ordinal: int
    retrieval_instant: datetime
    success: bool
    safe_response_metadata: SafeResponseMetadata | None
    raw_response_digest: str | None
    failure_code: FailureCode | None
    remediation_code: FailureCode | None

    def __init__(
        self,
        *,
        provider_call_id: object,
        endpoint_id: object,
        retry_ordinal: object,
        retrieval_instant: object,
        success: object,
        safe_response_metadata: object = None,
        raw_response_digest: object = None,
        failure_code: object = None,
        remediation_code: object = None,
    ) -> None:
        checked_call_id = _identifier(
            provider_call_id,
            code="PROVIDER_CALL_ATTEMPT_INVALID",
            field="provider_call_id",
        )
        checked_endpoint = _identifier(
            endpoint_id,
            code="PROVIDER_CALL_ATTEMPT_INVALID",
            field="endpoint_id",
        )
        if type(retry_ordinal) is not int or retry_ordinal < 0:
            raise _error("PROVIDER_CALL_ATTEMPT_INVALID", "retry_ordinal")
        try:
            checked_retrieval = to_utc_instant(retrieval_instant)
        except ValueError:
            raise _error("PROVIDER_CALL_ATTEMPT_INVALID", "retrieval_instant") from None
        if type(success) is not bool:
            raise _error("PROVIDER_CALL_ATTEMPT_INVALID", "success")
        if (
            safe_response_metadata is not None
            and type(safe_response_metadata) is not SafeResponseMetadata
        ):
            raise _error("PROVIDER_CALL_ATTEMPT_INVALID", "safe_response_metadata")
        if (
            safe_response_metadata is not None
            and safe_response_metadata.endpoint_id is not None
            and safe_response_metadata.endpoint_id != checked_endpoint
        ):
            raise _error("PROVIDER_CALL_ATTEMPT_INVALID", "endpoint_id")
        checked_raw_digest = (
            None
            if raw_response_digest is None
            else _digest(
                raw_response_digest,
                code="PROVIDER_CALL_ATTEMPT_INVALID",
                field="raw_response_digest",
            )
        )

        if success:
            if (
                type(safe_response_metadata) is not SafeResponseMetadata
                or safe_response_metadata.status_family != 2
                or checked_raw_digest is None
                or failure_code is not None
                or remediation_code is not None
            ):
                raise _error("PROVIDER_CALL_ATTEMPT_INVALID", "outcome")
            checked_failure = None
            checked_remediation = None
        else:
            if type(failure_code) is not FailureCode or type(remediation_code) is not FailureCode:
                raise _error("PROVIDER_CALL_ATTEMPT_INVALID", "outcome")
            checked_failure = failure_code
            checked_remediation = remediation_code

        object.__setattr__(self, "provider_call_id", checked_call_id)
        object.__setattr__(self, "endpoint_id", checked_endpoint)
        object.__setattr__(self, "retry_ordinal", retry_ordinal)
        object.__setattr__(self, "retrieval_instant", checked_retrieval)
        object.__setattr__(self, "success", success)
        object.__setattr__(self, "safe_response_metadata", safe_response_metadata)
        object.__setattr__(self, "raw_response_digest", checked_raw_digest)
        object.__setattr__(self, "failure_code", checked_failure)
        object.__setattr__(self, "remediation_code", checked_remediation)


@dataclass(frozen=True, slots=True, init=False)
class RawResponseEvidence:
    """One exact successful response digest with safe physical-call lineage."""

    response_scope_id: str
    endpoint_id: str
    attempts: tuple[ProviderCallAttempt, ...]
    retrieval_instant: datetime
    safe_response_metadata: SafeResponseMetadata
    raw_response_digest: str

    def __init__(
        self,
        *,
        response_scope_id: object,
        attempts: object,
    ) -> None:
        scope = _identifier(
            response_scope_id,
            code="ACQUISITION_RAW_RESPONSE_EVIDENCE_INVALID",
            field="response_scope_id",
        )
        if isinstance(attempts, (str, bytes, bytearray)) or not isinstance(attempts, Iterable):
            raise _error("ACQUISITION_RAW_RESPONSE_EVIDENCE_INVALID", "attempts")
        rows = tuple(attempts)
        if (
            not rows
            or any(type(row) is not ProviderCallAttempt for row in rows)
            or tuple(row.retry_ordinal for row in rows) != tuple(range(len(rows)))
            or len({row.provider_call_id for row in rows}) != len(rows)
            or len({row.endpoint_id for row in rows}) != 1
            or any(row.success for row in rows[:-1])
            or not rows[-1].success
            or rows[-1].safe_response_metadata is None
            or rows[-1].raw_response_digest is None
        ):
            raise _error("ACQUISITION_RAW_RESPONSE_EVIDENCE_INVALID", "attempts")
        terminal = rows[-1]
        object.__setattr__(self, "response_scope_id", scope)
        object.__setattr__(self, "endpoint_id", terminal.endpoint_id)
        object.__setattr__(self, "attempts", rows)
        object.__setattr__(self, "retrieval_instant", terminal.retrieval_instant)
        object.__setattr__(self, "safe_response_metadata", terminal.safe_response_metadata)
        object.__setattr__(self, "raw_response_digest", terminal.raw_response_digest)

    def canonical_content_payload(self) -> dict[str, object]:
        """Return the exact-byte set identity without operational call metadata."""

        return {
            "byte_count": self.safe_response_metadata.byte_count,
            "endpoint_id": self.endpoint_id,
            "raw_response_digest": self.raw_response_digest,
            "response_scope_id": self.response_scope_id,
        }


def _raw_response_evidence(value: object) -> tuple[RawResponseEvidence, ...]:
    if isinstance(value, (str, bytes, bytearray)) or not isinstance(value, Iterable):
        raise _error("ACQUISITION_RAW_RESPONSE_EVIDENCE_INVALID", "raw_response_evidence")
    rows = tuple(value)
    if not rows or any(type(row) is not RawResponseEvidence for row in rows):
        raise _error("ACQUISITION_RAW_RESPONSE_EVIDENCE_INVALID", "raw_response_evidence")
    try:
        return canonical_order(
            rows,
            key=lambda row: (row.endpoint_id, row.response_scope_id),
        )
    except ValueError:
        raise _error(
            "ACQUISITION_RAW_RESPONSE_EVIDENCE_DUPLICATE",
            "raw_response_evidence",
        ) from None


class ProviderRequestFailure(Exception):
    """Terminal safe provider-call failure retaining only typed attempt evidence."""

    __slots__ = ("attempts", "code", "remediation_code")

    def __init__(
        self,
        *,
        code: object,
        remediation_code: object,
        attempts: object,
    ) -> None:
        if type(code) is not FailureCode or type(remediation_code) is not FailureCode:
            raise _error("PROVIDER_REQUEST_FAILURE_INVALID", "failure")
        if isinstance(attempts, (str, bytes, bytearray)) or not isinstance(attempts, Iterable):
            raise _error("PROVIDER_REQUEST_FAILURE_INVALID", "attempts")
        checked_attempts = tuple(attempts)
        if any(type(attempt) is not ProviderCallAttempt for attempt in checked_attempts):
            raise _error("PROVIDER_REQUEST_FAILURE_INVALID", "attempts")
        if checked_attempts:
            last = checked_attempts[-1]
            if (
                last.success
                or last.failure_code != code
                or last.remediation_code != remediation_code
                or tuple(attempt.retry_ordinal for attempt in checked_attempts)
                != tuple(range(len(checked_attempts)))
                or len({attempt.provider_call_id for attempt in checked_attempts})
                != len(checked_attempts)
                or len({attempt.endpoint_id for attempt in checked_attempts}) != 1
            ):
                raise _error("PROVIDER_REQUEST_FAILURE_INVALID", "attempts")
        else:
            allowed_preflight_failures = {
                FailureCode("PROVIDER_ENDPOINT_NOT_ALLOWED"): FailureCode(
                    "CONTACT_APPLICATION_SUPPORT"
                ),
                FailureCode("PROVIDER_QUOTA_INSUFFICIENT"): FailureCode(
                    "WAIT_OR_UPGRADE_PROVIDER_PLAN"
                ),
                FailureCode("PROVIDER_REQUEST_INVALID"): FailureCode("CONTACT_APPLICATION_SUPPORT"),
            }
            if allowed_preflight_failures.get(code) != remediation_code:
                raise _error("PROVIDER_REQUEST_FAILURE_INVALID", "attempts")
        self.code = code
        self.remediation_code = remediation_code
        self.attempts = checked_attempts
        super().__init__(f"{code}: provider request failed")


@dataclass(frozen=True, slots=True, init=False)
class CompletedAcquisitionAttempt:
    """One immutable successful physical effort, distinct from its request."""

    acquisition_attempt_id: str
    acquisition_request_id: str
    provider_policy_id: str
    retrieval_instant: datetime
    safe_response_metadata: SafeResponseMetadata
    raw_response_digest: str
    canonical_records: tuple[CanonicalAcquisitionRecord, ...]
    canonical_content_digest: str
    retry_ordinal: int

    def __init__(
        self,
        *,
        acquisition_attempt_id: object,
        request: object,
        retrieval_instant: object,
        safe_response_metadata: object,
        raw_response: object,
        canonical_records: object,
        retry_ordinal: object,
    ) -> None:
        checked_attempt_id = _identifier(
            acquisition_attempt_id,
            code="ACQUISITION_ATTEMPT_ID_INVALID",
            field="acquisition_attempt_id",
        )
        if type(request) is not AcquisitionRequest:
            raise _error("ACQUISITION_REQUEST_INVALID", "request")
        if checked_attempt_id == request.acquisition_request_id:
            raise _error("ACQUISITION_ATTEMPT_ID_INVALID", "acquisition_attempt_id")
        try:
            checked_retrieval = to_utc_instant(retrieval_instant)
        except ValueError:
            raise _error("ACQUISITION_RETRIEVAL_INSTANT_INVALID", "retrieval_instant") from None
        if type(safe_response_metadata) is not SafeResponseMetadata:
            raise _error("ACQUISITION_RESPONSE_METADATA_INVALID", "safe_response_metadata")
        if type(raw_response) is not bytes:
            raise _error("ACQUISITION_RAW_RESPONSE_INVALID", "raw_response")
        if safe_response_metadata.byte_count != len(raw_response):
            raise _error("ACQUISITION_RESPONSE_METADATA_INVALID", "byte_count")
        if safe_response_metadata.status_family != 2:
            raise _error("ACQUISITION_RESPONSE_METADATA_INVALID", "status_family")
        if type(retry_ordinal) is not int or retry_ordinal < 0:
            raise _error("ACQUISITION_RETRY_ORDINAL_INVALID", "retry_ordinal")
        checked_records = _canonical_records(canonical_records)
        content_digest = canonical_sha256_id(
            [record.canonical_payload() for record in checked_records]
        )

        object.__setattr__(self, "acquisition_attempt_id", checked_attempt_id)
        object.__setattr__(self, "acquisition_request_id", request.acquisition_request_id)
        object.__setattr__(self, "provider_policy_id", request.provider_policy.provider_policy_id)
        object.__setattr__(self, "retrieval_instant", checked_retrieval)
        object.__setattr__(self, "safe_response_metadata", safe_response_metadata)
        object.__setattr__(self, "raw_response_digest", sha256_bytes_id(raw_response))
        object.__setattr__(self, "canonical_records", checked_records)
        object.__setattr__(self, "canonical_content_digest", content_digest)
        object.__setattr__(self, "retry_ordinal", retry_ordinal)


@dataclass(frozen=True, slots=True, init=False)
class CompletedAcquisitionBatchAttempt:
    """One successful multi-response effort without copying licensed response bodies."""

    acquisition_attempt_id: str
    acquisition_request_id: str
    provider_policy_id: str
    retrieval_instant: datetime
    raw_response_evidence: tuple[RawResponseEvidence, ...]
    raw_response_digest: str
    canonical_records: tuple[CanonicalAcquisitionRecord, ...]
    canonical_content_digest: str
    retry_ordinal: int

    def __init__(
        self,
        *,
        acquisition_attempt_id: object,
        request: object,
        raw_response_evidence: object,
        canonical_records: object,
        retry_ordinal: object,
    ) -> None:
        checked_attempt_id = _identifier(
            acquisition_attempt_id,
            code="ACQUISITION_ATTEMPT_ID_INVALID",
            field="acquisition_attempt_id",
        )
        if type(request) is not AcquisitionRequest:
            raise _error("ACQUISITION_REQUEST_INVALID", "request")
        if checked_attempt_id == request.acquisition_request_id:
            raise _error("ACQUISITION_ATTEMPT_ID_INVALID", "acquisition_attempt_id")
        evidence = _raw_response_evidence(raw_response_evidence)
        if type(retry_ordinal) is not int or retry_ordinal < 0:
            raise _error("ACQUISITION_RETRY_ORDINAL_INVALID", "retry_ordinal")
        checked_records = _canonical_records(canonical_records)

        object.__setattr__(self, "acquisition_attempt_id", checked_attempt_id)
        object.__setattr__(self, "acquisition_request_id", request.acquisition_request_id)
        object.__setattr__(
            self,
            "provider_policy_id",
            request.provider_policy.provider_policy_id,
        )
        object.__setattr__(
            self,
            "retrieval_instant",
            max(row.retrieval_instant for row in evidence),
        )
        object.__setattr__(self, "raw_response_evidence", evidence)
        object.__setattr__(
            self,
            "raw_response_digest",
            canonical_sha256_id([row.canonical_content_payload() for row in evidence]),
        )
        object.__setattr__(self, "canonical_records", checked_records)
        object.__setattr__(
            self,
            "canonical_content_digest",
            canonical_sha256_id([record.canonical_payload() for record in checked_records]),
        )
        object.__setattr__(self, "retry_ordinal", retry_ordinal)


@dataclass(frozen=True, slots=True, init=False)
class FailedAcquisitionAttempt:
    """One immutable failed effort retained before any explicit retry."""

    acquisition_attempt_id: str
    acquisition_request_id: str
    provider_policy_id: str
    retrieval_instant: datetime
    failure_code: FailureCode
    remediation_code: FailureCode
    safe_response_metadata: SafeResponseMetadata | None
    raw_response_digest: str | None
    retry_ordinal: int

    def __init__(
        self,
        *,
        acquisition_attempt_id: object,
        request: object,
        retrieval_instant: object,
        failure_code: object,
        remediation_code: object,
        safe_response_metadata: object = None,
        raw_response: object = None,
        retry_ordinal: object,
    ) -> None:
        checked_attempt_id = _identifier(
            acquisition_attempt_id,
            code="ACQUISITION_ATTEMPT_ID_INVALID",
            field="acquisition_attempt_id",
        )
        if type(request) is not AcquisitionRequest:
            raise _error("ACQUISITION_REQUEST_INVALID", "request")
        if checked_attempt_id == request.acquisition_request_id:
            raise _error("ACQUISITION_ATTEMPT_ID_INVALID", "acquisition_attempt_id")
        try:
            checked_retrieval = to_utc_instant(retrieval_instant)
        except ValueError:
            raise _error("ACQUISITION_RETRIEVAL_INSTANT_INVALID", "retrieval_instant") from None
        if type(failure_code) is not FailureCode or type(remediation_code) is not FailureCode:
            raise _error("ACQUISITION_FAILURE_INVALID", "failure")
        if (
            safe_response_metadata is not None
            and type(safe_response_metadata) is not SafeResponseMetadata
        ):
            raise _error("ACQUISITION_RESPONSE_METADATA_INVALID", "safe_response_metadata")
        if raw_response is not None and type(raw_response) is not bytes:
            raise _error("ACQUISITION_RAW_RESPONSE_INVALID", "raw_response")
        if (
            raw_response is not None
            and safe_response_metadata is not None
            and safe_response_metadata.byte_count != len(raw_response)
        ):
            raise _error("ACQUISITION_RESPONSE_METADATA_INVALID", "byte_count")
        if type(retry_ordinal) is not int or retry_ordinal < 0:
            raise _error("ACQUISITION_RETRY_ORDINAL_INVALID", "retry_ordinal")

        object.__setattr__(self, "acquisition_attempt_id", checked_attempt_id)
        object.__setattr__(self, "acquisition_request_id", request.acquisition_request_id)
        object.__setattr__(self, "provider_policy_id", request.provider_policy.provider_policy_id)
        object.__setattr__(self, "retrieval_instant", checked_retrieval)
        object.__setattr__(self, "failure_code", failure_code)
        object.__setattr__(self, "remediation_code", remediation_code)
        object.__setattr__(self, "safe_response_metadata", safe_response_metadata)
        object.__setattr__(
            self,
            "raw_response_digest",
            None if raw_response is None else sha256_bytes_id(raw_response),
        )
        object.__setattr__(self, "retry_ordinal", retry_ordinal)


AcquisitionAttempt = (
    CompletedAcquisitionAttempt | CompletedAcquisitionBatchAttempt | FailedAcquisitionAttempt
)


class AcquisitionPort(Protocol):
    """Provider-neutral physical acquisition port; M1 implements no live network adapter."""

    def acquire(
        self,
        request: AcquisitionRequest,
        *,
        acquisition_attempt_id: str,
    ) -> AcquisitionAttempt:
        """Perform one effort and return its immutable attempt record."""
        ...
