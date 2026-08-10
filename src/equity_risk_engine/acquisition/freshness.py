"""Provider freshness, correction lineage, and sealed stale-cache qualification."""

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import StrEnum
from typing import Final, Self
from zoneinfo import ZoneInfo

from equity_risk_engine.acquisition.contracts import (
    TIINGO_EOD_FINALIZED_SESSION_POLICY_ID,
    AcquisitionRequest,
    CompletedAcquisitionAttempt,
    CompletedAcquisitionBatchAttempt,
    FailedAcquisitionAttempt,
    provider_finalization_instant,
    select_provider_finalized_session,
    sha256_bytes_id,
)
from equity_risk_engine.application.workflow import StaleCacheCandidate
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_VERSION,
    USEquitiesCalendar,
    to_utc_instant,
)
from equity_risk_engine.domain.vocabulary import FailureCode

STALE_CACHE_MAX_AGE_POLICY_ID: Final = "STALE_CACHE_MAX_AGE_V1"
ACQUISITION_SCOPE_POLICY_ID: Final = "ACQUISITION_SECURITY_SCOPE_V1"
_CACHE_MANIFEST_SEAL_POLICY_ID: Final = "SEALED_SNAPSHOT_CACHE_MANIFEST_V1"
_BUILD_CACHE_MANIFEST_DIGEST: Final[object] = object()
STALE_CACHE_MAX_COMPLETED_SESSIONS: Final = 3
STALE_CACHE_MAX_CALENDAR_DAYS: Final = 7

_DIGEST_PATTERN: Final[re.Pattern[str]] = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_EASTERN: Final = ZoneInfo("America/New_York")


class CacheFreshnessError(ValueError):
    """Stable internal failure for freshness, correction, or cache qualification."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> CacheFreshnessError:
    return CacheFreshnessError(FailureCode(code), field=field)


def _identifier(value: object, *, code: str, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error(code, field) from None


def _digest(value: object, *, code: str, field: str) -> str:
    if type(value) is not str or _DIGEST_PATTERN.fullmatch(value) is None:
        raise _error(code, field)
    return value


def _instant(value: object, *, code: str, field: str) -> datetime:
    try:
        return to_utc_instant(value)
    except ValueError:
        raise _error(code, field) from None


def _date(value: object, *, code: str, field: str) -> date:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise _error(code, field)
    return value


def acquisition_security_scope_id(request: AcquisitionRequest) -> str:
    """Identify provider policy and resolved securities while excluding time range."""

    if type(request) is not AcquisitionRequest:
        raise _error("ACQUISITION_LINEAGE_INVALID", "request")
    return canonical_sha256_id(
        {
            "calendar_id": request.calendar_id,
            "calendar_version": request.calendar_version,
            "provider": request.provider_policy.provider,
            "provider_policy_id": request.provider_policy.provider_policy_id,
            "scope_policy_id": ACQUISITION_SCOPE_POLICY_ID,
            "securities": [
                {
                    "provider_resolution_id": row.provider_resolution_id,
                    "provider_symbol": row.provider_symbol,
                    "security_id": row.security_id,
                }
                for row in request.resolution_records
            ],
        }
    )


class AcquisitionCorrectionState(StrEnum):
    """Relationship of one completed network result to its immutable predecessor."""

    INITIAL = "INITIAL"
    UNCHANGED_REPLAY = "UNCHANGED_REPLAY"
    CORRECTION = "CORRECTION"


@dataclass(frozen=True, slots=True, init=False)
class NetworkSnapshotLineage:
    """One completed network acquisition bound to its resulting snapshot identity."""

    acquisition_request_id: str
    acquisition_attempt_id: str
    provider_policy_id: str
    provider: str
    freshness_policy_version: str
    cutoff_policy_id: str
    calendar_id: str
    calendar_version: str
    security_scope_id: str
    finalized_session_date: date
    market_data_cutoff: datetime
    retrieval_instant: datetime
    raw_response_digest: str
    canonical_content_digest: str
    snapshot_id: str
    correction_state: AcquisitionCorrectionState
    previous_acquisition_attempt_id: str | None
    previous_snapshot_id: str | None

    def __init__(
        self,
        *,
        request: object,
        attempt: object,
        snapshot_id: object,
        cutoff_policy_id: object,
        previous: object = None,
    ) -> None:
        if type(request) is not AcquisitionRequest:
            raise _error("ACQUISITION_LINEAGE_INVALID", "request_attempt")
        if type(attempt) is CompletedAcquisitionAttempt:
            checked_attempt: CompletedAcquisitionAttempt | CompletedAcquisitionBatchAttempt = (
                attempt
            )
        elif type(attempt) is CompletedAcquisitionBatchAttempt:
            checked_attempt = attempt
        else:
            raise _error("ACQUISITION_LINEAGE_INVALID", "request_attempt")
        if (
            checked_attempt.acquisition_request_id != request.acquisition_request_id
            or checked_attempt.provider_policy_id != request.provider_policy.provider_policy_id
        ):
            raise _error("ACQUISITION_LINEAGE_INVALID", "request_attempt")
        checked_snapshot = _digest(
            snapshot_id,
            code="ACQUISITION_LINEAGE_INVALID",
            field="snapshot_id",
        )
        checked_cutoff_policy = _identifier(
            cutoff_policy_id,
            code="ACQUISITION_LINEAGE_INVALID",
            field="cutoff_policy_id",
        )
        try:
            finalization_at = provider_finalization_instant(
                request.finalized_session_date,
                checked_cutoff_policy,
            )
            session = USEquitiesCalendar().session(request.finalized_session_date)
        except ValueError:
            raise _error("ACQUISITION_LINEAGE_INVALID", "finalized_session") from None
        if checked_attempt.retrieval_instant < finalization_at:
            raise _error("ACQUISITION_RETRIEVED_BEFORE_FINALIZATION", "retrieval_instant")

        if previous is None:
            state = AcquisitionCorrectionState.INITIAL
            previous_attempt_id = None
            previous_snapshot_id = None
        elif type(previous) is NetworkSnapshotLineage:
            if (
                previous.acquisition_request_id != request.acquisition_request_id
                or previous.provider_policy_id != request.provider_policy.provider_policy_id
                or previous.security_scope_id != acquisition_security_scope_id(request)
                or previous.cutoff_policy_id != checked_cutoff_policy
                or previous.acquisition_attempt_id == checked_attempt.acquisition_attempt_id
                or previous.retrieval_instant >= checked_attempt.retrieval_instant
            ):
                raise _error("ACQUISITION_CORRECTION_INVALID", "previous")
            content_changed = (
                previous.canonical_content_digest != checked_attempt.canonical_content_digest
            )
            if content_changed == (previous.snapshot_id == checked_snapshot):
                raise _error("ACQUISITION_CORRECTION_INVALID", "snapshot_id")
            state = (
                AcquisitionCorrectionState.CORRECTION
                if content_changed
                else AcquisitionCorrectionState.UNCHANGED_REPLAY
            )
            previous_attempt_id = previous.acquisition_attempt_id
            previous_snapshot_id = previous.snapshot_id
        else:
            raise _error("ACQUISITION_CORRECTION_INVALID", "previous")

        object.__setattr__(self, "acquisition_request_id", request.acquisition_request_id)
        object.__setattr__(
            self,
            "acquisition_attempt_id",
            checked_attempt.acquisition_attempt_id,
        )
        object.__setattr__(
            self,
            "provider_policy_id",
            request.provider_policy.provider_policy_id,
        )
        object.__setattr__(self, "provider", request.provider_policy.provider)
        object.__setattr__(
            self,
            "freshness_policy_version",
            request.provider_policy.freshness_policy_version,
        )
        object.__setattr__(self, "cutoff_policy_id", checked_cutoff_policy)
        object.__setattr__(self, "calendar_id", request.calendar_id)
        object.__setattr__(self, "calendar_version", request.calendar_version)
        object.__setattr__(self, "security_scope_id", acquisition_security_scope_id(request))
        object.__setattr__(self, "finalized_session_date", request.finalized_session_date)
        object.__setattr__(self, "market_data_cutoff", session.close_at)
        object.__setattr__(self, "retrieval_instant", checked_attempt.retrieval_instant)
        object.__setattr__(self, "raw_response_digest", checked_attempt.raw_response_digest)
        object.__setattr__(
            self,
            "canonical_content_digest",
            checked_attempt.canonical_content_digest,
        )
        object.__setattr__(self, "snapshot_id", checked_snapshot)
        object.__setattr__(self, "correction_state", state)
        object.__setattr__(self, "previous_acquisition_attempt_id", previous_attempt_id)
        object.__setattr__(self, "previous_snapshot_id", previous_snapshot_id)


@dataclass(frozen=True, slots=True, init=False)
class SealedSnapshotCacheEntry:
    """Safe manifest for one exact canonical snapshot payload in a local cache."""

    snapshot_id: str
    acquisition_request_id: str
    acquisition_attempt_id: str
    provider_policy_id: str
    provider: str
    freshness_policy_version: str
    cutoff_policy_id: str
    calendar_id: str
    calendar_version: str
    security_scope_id: str
    snapshot_session_date: date
    market_data_cutoff: datetime
    retrieval_instant: datetime
    price_provider: str
    corporate_action_provider: str
    complete: bool
    valid: bool
    sealed: bool
    cache_manifest_digest: str

    def __init__(
        self,
        *,
        snapshot_id: object,
        acquisition_request_id: object,
        acquisition_attempt_id: object,
        provider_policy_id: object,
        provider: object,
        freshness_policy_version: object,
        cutoff_policy_id: object,
        calendar_id: object,
        calendar_version: object,
        security_scope_id: object,
        snapshot_session_date: object,
        market_data_cutoff: object,
        retrieval_instant: object,
        price_provider: object,
        corporate_action_provider: object,
        complete: object,
        valid: object,
        sealed: object,
        cache_manifest_digest: object,
    ) -> None:
        checked_session = _date(
            snapshot_session_date,
            code="CACHE_ENTRY_INVALID",
            field="snapshot_session_date",
        )
        checked_cutoff = _instant(
            market_data_cutoff,
            code="CACHE_ENTRY_INVALID",
            field="market_data_cutoff",
        )
        checked_retrieval = _instant(
            retrieval_instant,
            code="CACHE_ENTRY_INVALID",
            field="retrieval_instant",
        )
        checked_cutoff_policy = _identifier(
            cutoff_policy_id,
            code="CACHE_ENTRY_INVALID",
            field="cutoff_policy_id",
        )
        if (
            type(calendar_id) is not str
            or calendar_id != US_EQUITIES_CALENDAR_ID
            or type(calendar_version) is not str
            or calendar_version != US_EQUITIES_CALENDAR_VERSION
        ):
            raise _error("CACHE_ENTRY_INVALID", "calendar")
        try:
            session = USEquitiesCalendar().require_session_close(checked_session, checked_cutoff)
            finalization_at = provider_finalization_instant(
                checked_session,
                checked_cutoff_policy,
            )
        except ValueError:
            raise _error("CACHE_ENTRY_INVALID", "session") from None
        if checked_retrieval < finalization_at or session.close_at != checked_cutoff:
            raise _error("CACHE_ENTRY_INVALID", "retrieval_instant")
        if type(complete) is not bool or type(valid) is not bool or type(sealed) is not bool:
            raise _error("CACHE_ENTRY_INVALID", "state")

        object.__setattr__(
            self,
            "snapshot_id",
            _digest(snapshot_id, code="CACHE_ENTRY_INVALID", field="snapshot_id"),
        )
        for field, value in (
            ("acquisition_request_id", acquisition_request_id),
            ("acquisition_attempt_id", acquisition_attempt_id),
            ("provider_policy_id", provider_policy_id),
            ("provider", provider),
            ("freshness_policy_version", freshness_policy_version),
            ("price_provider", price_provider),
            ("corporate_action_provider", corporate_action_provider),
        ):
            object.__setattr__(
                self,
                field,
                _identifier(value, code="CACHE_ENTRY_INVALID", field=field),
            )
        object.__setattr__(self, "cutoff_policy_id", checked_cutoff_policy)
        object.__setattr__(self, "calendar_id", calendar_id)
        object.__setattr__(self, "calendar_version", calendar_version)
        object.__setattr__(
            self,
            "security_scope_id",
            _digest(
                security_scope_id,
                code="CACHE_ENTRY_INVALID",
                field="security_scope_id",
            ),
        )
        object.__setattr__(self, "snapshot_session_date", checked_session)
        object.__setattr__(self, "market_data_cutoff", checked_cutoff)
        object.__setattr__(self, "retrieval_instant", checked_retrieval)
        object.__setattr__(self, "complete", complete)
        object.__setattr__(self, "valid", valid)
        object.__setattr__(self, "sealed", sealed)
        checked_manifest_digest = (
            canonical_sha256_id(self._manifest_payload())
            if cache_manifest_digest is _BUILD_CACHE_MANIFEST_DIGEST
            else _digest(
                cache_manifest_digest,
                code="CACHE_ENTRY_INVALID",
                field="cache_manifest_digest",
            )
        )
        object.__setattr__(self, "cache_manifest_digest", checked_manifest_digest)

    def _manifest_payload(self) -> dict[str, object]:
        return {
            "acquisition_attempt_id": self.acquisition_attempt_id,
            "acquisition_request_id": self.acquisition_request_id,
            "cache_manifest_seal_policy_id": _CACHE_MANIFEST_SEAL_POLICY_ID,
            "calendar_id": self.calendar_id,
            "calendar_version": self.calendar_version,
            "complete": self.complete,
            "corporate_action_provider": self.corporate_action_provider,
            "cutoff_policy_id": self.cutoff_policy_id,
            "freshness_policy_version": self.freshness_policy_version,
            "market_data_cutoff": self.market_data_cutoff,
            "price_provider": self.price_provider,
            "provider": self.provider,
            "provider_policy_id": self.provider_policy_id,
            "retrieval_instant": self.retrieval_instant,
            "sealed": self.sealed,
            "security_scope_id": self.security_scope_id,
            "snapshot_id": self.snapshot_id,
            "snapshot_session_date": self.snapshot_session_date,
            "valid": self.valid,
        }

    def require_valid(self, snapshot_payload: object) -> Self:
        """Revalidate the exact snapshot bytes and every sealed manifest label."""

        if (
            type(snapshot_payload) is not bytes
            or sha256_bytes_id(snapshot_payload) != self.snapshot_id
        ):
            raise _error("CACHE_CORRUPTED", "snapshot_payload")
        try:
            expected_manifest_digest = canonical_sha256_id(self._manifest_payload())
        except ValueError:
            raise _error("CACHE_CORRUPTED", "cache_manifest_digest") from None
        if expected_manifest_digest != self.cache_manifest_digest:
            raise _error("CACHE_CORRUPTED", "cache_manifest_digest")
        return self

    @classmethod
    def from_lineage(
        cls,
        lineage: object,
        *,
        price_provider: object,
        corporate_action_provider: object,
        complete: object,
        valid: object,
        sealed: object,
    ) -> Self:
        if type(lineage) is not NetworkSnapshotLineage:
            raise _error("CACHE_ENTRY_INVALID", "lineage")
        entry = cls(
            snapshot_id=lineage.snapshot_id,
            acquisition_request_id=lineage.acquisition_request_id,
            acquisition_attempt_id=lineage.acquisition_attempt_id,
            provider_policy_id=lineage.provider_policy_id,
            provider=lineage.provider,
            freshness_policy_version=lineage.freshness_policy_version,
            cutoff_policy_id=lineage.cutoff_policy_id,
            calendar_id=lineage.calendar_id,
            calendar_version=lineage.calendar_version,
            security_scope_id=lineage.security_scope_id,
            snapshot_session_date=lineage.finalized_session_date,
            market_data_cutoff=lineage.market_data_cutoff,
            retrieval_instant=lineage.retrieval_instant,
            price_provider=price_provider,
            corporate_action_provider=corporate_action_provider,
            complete=complete,
            valid=valid,
            sealed=sealed,
            cache_manifest_digest=_BUILD_CACHE_MANIFEST_DIGEST,
        )
        return entry


def stale_cache_consent_expiry(
    snapshot_session_date: object,
    policy_id: object,
) -> datetime:
    """Return D114's exclusive earlier-of-session-or-calendar consent deadline."""

    if type(policy_id) is not str or policy_id != STALE_CACHE_MAX_AGE_POLICY_ID:
        raise _error("CACHE_POLICY_MISMATCH", "stale_cache_policy_id")
    snapshot_session = _date(
        snapshot_session_date,
        code="CACHE_ENTRY_INVALID",
        field="snapshot_session_date",
    )
    calendar = USEquitiesCalendar()
    fourth = calendar.session(snapshot_session)
    for _ in range(STALE_CACHE_MAX_COMPLETED_SESSIONS + 1):
        fourth = calendar.next_session(fourth.session_date)
    session_expiry = provider_finalization_instant(
        fourth.session_date,
        TIINGO_EOD_FINALIZED_SESSION_POLICY_ID,
    )
    calendar_expiry = to_utc_instant(
        datetime.combine(
            snapshot_session + timedelta(days=STALE_CACHE_MAX_CALENDAR_DAYS + 1),
            time.min,
            tzinfo=_EASTERN,
        )
    )
    return min(session_expiry, calendar_expiry)


def build_stale_cache_candidate(
    entry: object,
    *,
    snapshot_payload: object,
    fresh_request: object,
    fresh_failure: object,
    evaluated_at: object,
) -> StaleCacheCandidate:
    """Validate one cache artifact after fresh failure and return exact consent evidence."""

    if type(entry) is not SealedSnapshotCacheEntry:
        raise _error("CACHE_ENTRY_INVALID", "entry")
    if type(snapshot_payload) is not bytes:
        raise _error("CACHE_ENTRY_INVALID", "snapshot_payload")
    if type(fresh_request) is not AcquisitionRequest:
        raise _error("CACHE_FRESH_FAILURE_REQUIRED", "fresh_request")
    if type(fresh_failure) is not FailedAcquisitionAttempt:
        raise _error("CACHE_FRESH_FAILURE_REQUIRED", "fresh_failure")
    evaluated = _instant(
        evaluated_at,
        code="CACHE_EVALUATION_INVALID",
        field="evaluated_at",
    )
    if (
        fresh_failure.acquisition_request_id != fresh_request.acquisition_request_id
        or fresh_failure.provider_policy_id != fresh_request.provider_policy.provider_policy_id
        or fresh_failure.retrieval_instant >= evaluated
    ):
        raise _error("CACHE_FRESH_FAILURE_REQUIRED", "fresh_failure")
    try:
        latest = select_provider_finalized_session(
            evaluated,
            TIINGO_EOD_FINALIZED_SESSION_POLICY_ID,
        )
    except ValueError:
        raise _error("CACHE_EVALUATION_INVALID", "evaluated_at") from None
    if fresh_request.finalized_session_date != latest.session_date:
        raise _error("CACHE_FRESH_REQUEST_NOT_CURRENT", "finalized_session_date")
    if fresh_failure.retrieval_instant < provider_finalization_instant(
        latest.session_date,
        TIINGO_EOD_FINALIZED_SESSION_POLICY_ID,
    ):
        raise _error("CACHE_FRESH_FAILURE_REQUIRED", "retrieval_instant")

    if not entry.complete:
        raise _error("CACHE_INCOMPLETE", "entry")
    if not entry.valid:
        raise _error("CACHE_INVALID", "entry")
    if not entry.sealed:
        raise _error("CACHE_UNSEALED", "entry")
    if sha256_bytes_id(snapshot_payload) != entry.snapshot_id:
        raise _error("CACHE_CORRUPTED", "snapshot_payload")
    if (
        entry.provider_policy_id != fresh_request.provider_policy.provider_policy_id
        or entry.provider != fresh_request.provider_policy.provider
        or entry.freshness_policy_version != fresh_request.provider_policy.freshness_policy_version
        or entry.cutoff_policy_id != TIINGO_EOD_FINALIZED_SESSION_POLICY_ID
    ):
        raise _error("CACHE_POLICY_MISMATCH", "provider_policy")
    if (
        entry.calendar_id != fresh_request.calendar_id
        or entry.calendar_version != fresh_request.calendar_version
    ):
        raise _error("CACHE_POLICY_MISMATCH", "calendar")
    if entry.security_scope_id != acquisition_security_scope_id(fresh_request):
        raise _error("CACHE_SCOPE_MISMATCH", "security_scope")
    if (
        entry.price_provider != fresh_request.provider_policy.provider
        or entry.corporate_action_provider != fresh_request.provider_policy.provider
        or entry.price_provider != entry.corporate_action_provider
    ):
        raise _error("CACHE_PROVIDER_MIXING", "providers")
    if entry.retrieval_instant > evaluated:
        raise _error("CACHE_FUTURE_DATA", "retrieval_instant")
    if entry.snapshot_session_date > latest.session_date:
        raise _error("CACHE_FUTURE_DATA", "snapshot_session_date")
    entry.require_valid(snapshot_payload)

    calendar = USEquitiesCalendar()
    try:
        sessions = calendar.sessions_in_range(
            entry.snapshot_session_date,
            latest.session_date,
        )
        if not sessions or sessions[0].session_date != entry.snapshot_session_date:
            raise ValueError("cache session missing")
        completed_session_age = len(sessions) - 1
        local_evaluation_date = evaluated.astimezone(_EASTERN).date()
        calendar_day_age = (local_evaluation_date - entry.snapshot_session_date).days
        expires_at = stale_cache_consent_expiry(
            entry.snapshot_session_date,
            STALE_CACHE_MAX_AGE_POLICY_ID,
        )
    except ValueError:
        raise _error("CACHE_ENTRY_INVALID", "age") from None
    if (
        calendar_day_age < 0
        or completed_session_age > STALE_CACHE_MAX_COMPLETED_SESSIONS
        or calendar_day_age > STALE_CACHE_MAX_CALENDAR_DAYS
        or evaluated >= expires_at
    ):
        raise _error("CACHE_EXPIRED", "age")

    return StaleCacheCandidate(
        snapshot_id=entry.snapshot_id,
        snapshot_session_date=entry.snapshot_session_date,
        latest_finalized_session_date=latest.session_date,
        evaluated_at=evaluated,
        completed_session_age=completed_session_age,
        calendar_day_age=calendar_day_age,
        consent_expires_at=expires_at,
        provider_policy_id=entry.provider_policy_id,
        fresh_failure_attempt_id=fresh_failure.acquisition_attempt_id,
        fresh_failure_code=fresh_failure.failure_code,
        fresh_failure_remediation_code=fresh_failure.remediation_code,
        complete=entry.complete,
        valid=entry.valid,
        sealed=entry.sealed,
    )
