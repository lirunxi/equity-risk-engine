"""Deterministic calculation identity and immutable attempt/result envelopes."""

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Final, Self, cast
from uuid import RFC_4122, UUID

from equity_risk_engine.domain.canonical import canonical_json, canonical_sha256_id
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.market_time import to_utc_instant
from equity_risk_engine.domain.status_policy import require_attempt_transition
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode, ResultAvailability

CALCULATION_SCHEMA_VERSION: Final = "CALCULATION_IDENTITY_V1"

_TERMINAL_STATUSES: Final = frozenset(
    {
        AttemptStatus.COMPLETED,
        AttemptStatus.COMPLETED_WITH_WARNINGS,
        AttemptStatus.PARTIAL,
        AttemptStatus.FAILED,
        AttemptStatus.CANCELLED,
    }
)
_PUBLIC_RESULT_STATUSES: Final = frozenset(
    {
        AttemptStatus.COMPLETED,
        AttemptStatus.COMPLETED_WITH_WARNINGS,
        AttemptStatus.PARTIAL,
    }
)


class RunType(StrEnum):
    """Closed Release 1 deterministic calculation discriminants."""

    DATA_VALIDATION = "DATA_VALIDATION"
    FOUNDATION_VALUATION = "FOUNDATION_VALUATION"
    DAILY_RISK = "DAILY_RISK"
    MODEL_VALIDATION = "MODEL_VALIDATION"
    BACKTEST_PROTOCOL = "BACKTEST_PROTOCOL"
    BACKTEST_FORECAST = "BACKTEST_FORECAST"
    HPL_REALIZATION = "HPL_REALIZATION"
    TOTAL_RETURN_REALIZATION = "TOTAL_RETURN_REALIZATION"
    BACKTEST_EVALUATION_SNAPSHOT = "BACKTEST_EVALUATION_SNAPSHOT"
    BACKTEST_EVIDENCE = "BACKTEST_EVIDENCE"
    BACKTEST_PROMOTION_ASSESSMENT = "BACKTEST_PROMOTION_ASSESSMENT"
    REPORT_RENDER = "REPORT_RENDER"
    SCHEMA_MIGRATION = "SCHEMA_MIGRATION"


_SNAPSHOT_BOUND_RUN_TYPES: Final = frozenset(
    {
        RunType.FOUNDATION_VALUATION,
        RunType.DAILY_RISK,
        RunType.BACKTEST_FORECAST,
        RunType.HPL_REALIZATION,
        RunType.TOTAL_RETURN_REALIZATION,
    }
)


class ResultContractError(ValueError):
    """Stable internal calculation/attempt/result failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> ResultContractError:
    return ResultContractError(FailureCode(code), field=field)


def _identifier(value: object, *, code: str, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error(code, field) from None


def _instant(value: object, *, code: str, field: str) -> datetime:
    try:
        return to_utc_instant(value)
    except ValueError:
        raise _error(code, field) from None


def _attempt_id(value: object) -> str:
    if type(value) is not str:
        raise _error("ATTEMPT_ID_INVALID", "attempt_id")
    try:
        parsed = UUID(value)
    except (ValueError, AttributeError):
        raise _error("ATTEMPT_ID_INVALID", "attempt_id") from None
    if parsed.version != 4 or parsed.variant != RFC_4122 or str(parsed) != value:
        raise _error("ATTEMPT_ID_INVALID", "attempt_id")
    return value


def _sha256_id(value: object, *, code: str, field: str) -> str:
    if (
        type(value) is not str
        or not value.startswith("sha256-")
        or len(value) != 71
        or any(character not in "0123456789abcdef" for character in value[7:])
    ):
        raise _error(code, field)
    return value


@dataclass(frozen=True, slots=True, init=False)
class CalculationIdentity:
    """One canonical deterministic calculation envelope."""

    run_type: RunType
    as_of_timestamp: datetime
    calculation_parameters_json: str
    code_source_id: str
    configuration_id: str
    market_snapshot_id: str | None
    portfolio_snapshot_id: str | None
    calculation_id: str

    def __init__(
        self,
        *,
        run_type: object,
        as_of_timestamp: object,
        calculation_parameters: object,
        code_source_id: object,
        configuration_id: object,
        market_snapshot_id: object = None,
        portfolio_snapshot_id: object = None,
    ) -> None:
        if type(run_type) is not RunType:
            raise _error("CALCULATION_RUN_TYPE_INVALID", "run_type")
        if not isinstance(calculation_parameters, Mapping):
            raise _error("CALCULATION_PARAMETERS_INVALID", "calculation_parameters")
        try:
            parameters_json = canonical_json(calculation_parameters)
            parsed_parameters = json.loads(parameters_json)
        except (ValueError, json.JSONDecodeError):
            raise _error("CALCULATION_PARAMETERS_INVALID", "calculation_parameters") from None
        if not isinstance(parsed_parameters, dict):
            raise _error("CALCULATION_PARAMETERS_INVALID", "calculation_parameters")
        checked_market = (
            None
            if market_snapshot_id is None
            else _sha256_id(
                market_snapshot_id,
                code="CALCULATION_SNAPSHOT_ID_INVALID",
                field="market_snapshot_id",
            )
        )
        checked_portfolio = (
            None
            if portfolio_snapshot_id is None
            else _sha256_id(
                portfolio_snapshot_id,
                code="CALCULATION_SNAPSHOT_ID_INVALID",
                field="portfolio_snapshot_id",
            )
        )
        if run_type in _SNAPSHOT_BOUND_RUN_TYPES:
            if checked_market is None or checked_portfolio is None:
                raise _error("CALCULATION_SNAPSHOT_ID_INVALID", "snapshot_ids")
        elif checked_market is not None or checked_portfolio is not None:
            raise _error("CALCULATION_SNAPSHOT_ID_INAPPLICABLE", "snapshot_ids")

        object.__setattr__(self, "run_type", run_type)
        object.__setattr__(
            self,
            "as_of_timestamp",
            _instant(
                as_of_timestamp,
                code="CALCULATION_AS_OF_INVALID",
                field="as_of_timestamp",
            ),
        )
        object.__setattr__(self, "calculation_parameters_json", parameters_json)
        object.__setattr__(
            self,
            "code_source_id",
            _identifier(code_source_id, code="CODE_SOURCE_ID_INVALID", field="code_source_id"),
        )
        object.__setattr__(
            self,
            "configuration_id",
            _identifier(
                configuration_id,
                code="CONFIGURATION_ID_INVALID",
                field="configuration_id",
            ),
        )
        object.__setattr__(self, "market_snapshot_id", checked_market)
        object.__setattr__(self, "portfolio_snapshot_id", checked_portfolio)
        object.__setattr__(self, "calculation_id", canonical_sha256_id(self.canonical_payload()))

    def canonical_payload(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "as_of_timestamp": self.as_of_timestamp,
            "calculation_parameters": json.loads(self.calculation_parameters_json),
            "calculation_schema_version": CALCULATION_SCHEMA_VERSION,
            "code_source_id": self.code_source_id,
            "configuration_id": self.configuration_id,
            "run_type": self.run_type.value,
        }
        if self.market_snapshot_id is not None:
            payload["market_snapshot_id"] = self.market_snapshot_id
        if self.portfolio_snapshot_id is not None:
            payload["portfolio_snapshot_id"] = self.portfolio_snapshot_id
        return payload


@dataclass(frozen=True, slots=True, init=False)
class AttemptEvent:
    """One ordered append-only status event."""

    sequence_number: int
    status: AttemptStatus
    event_at: datetime

    def __init__(self, sequence_number: object, status: object, event_at: object) -> None:
        if type(sequence_number) is not int or sequence_number < 0:
            raise _error("ATTEMPT_EVENT_INVALID", "sequence_number")
        if type(status) is not AttemptStatus:
            raise _error("ATTEMPT_EVENT_INVALID", "status")
        object.__setattr__(self, "sequence_number", sequence_number)
        object.__setattr__(self, "status", status)
        object.__setattr__(
            self,
            "event_at",
            _instant(event_at, code="ATTEMPT_EVENT_INVALID", field="event_at"),
        )


@dataclass(frozen=True, slots=True, init=False)
class AttemptRecord:
    """Immutable attempt identity with an append-only status history."""

    calculation_id: str
    attempt_id: str
    events: tuple[AttemptEvent, ...]

    def __init__(
        self,
        calculation_id: object,
        attempt_id: object,
        events: object,
    ) -> None:
        checked_calculation = _sha256_id(
            calculation_id,
            code="CALCULATION_ID_INVALID",
            field="calculation_id",
        )
        checked_attempt = _attempt_id(attempt_id)
        if isinstance(events, (str, bytes, bytearray)) or not isinstance(events, Iterable):
            raise _error("ATTEMPT_EVENT_INVALID", "events")
        checked_events = tuple(events)
        if not checked_events or any(type(event) is not AttemptEvent for event in checked_events):
            raise _error("ATTEMPT_EVENT_INVALID", "events")
        first = checked_events[0]
        if first.sequence_number != 0 or first.status is not AttemptStatus.CREATED:
            raise _error("ATTEMPT_EVENT_INVALID", "events")
        for index, (current, target) in enumerate(
            zip(checked_events, checked_events[1:], strict=False),
            start=1,
        ):
            if target.sequence_number != index or target.event_at <= current.event_at:
                raise _error("ATTEMPT_EVENT_INVALID", "events")
            try:
                require_attempt_transition(current.status, target.status)
            except ValueError:
                raise _error("ATTEMPT_TRANSITION_INVALID", "events") from None
        object.__setattr__(self, "calculation_id", checked_calculation)
        object.__setattr__(self, "attempt_id", checked_attempt)
        object.__setattr__(self, "events", checked_events)

    @classmethod
    def create(
        cls,
        calculation_id: object,
        attempt_id: object,
        created_at: object,
    ) -> Self:
        created_event = AttemptEvent(0, AttemptStatus.CREATED, created_at)
        return cls(calculation_id, attempt_id, (created_event,))

    @property
    def status(self) -> AttemptStatus:
        return self.events[-1].status

    @property
    def is_terminal(self) -> bool:
        return self.status in _TERMINAL_STATUSES

    def transition(self, status: object, event_at: object) -> Self:
        if type(status) is not AttemptStatus:
            raise _error("ATTEMPT_TRANSITION_INVALID", "status")
        try:
            require_attempt_transition(self.status, status)
        except ValueError:
            raise _error("ATTEMPT_TRANSITION_INVALID", "status") from None
        event = AttemptEvent(len(self.events), status, event_at)
        return type(self)(self.calculation_id, self.attempt_id, self.events + (event,))

    def retry(self, new_attempt_id: object, created_at: object) -> Self:
        if not self.is_terminal:
            raise _error("ATTEMPT_RETRY_INVALID", "status")
        return type(self).create(self.calculation_id, new_attempt_id, created_at)


@dataclass(frozen=True, slots=True, init=False)
class FinancialResultEnvelope:
    """Terminal result visibility without conflating partial and complete evidence."""

    calculation_id: str
    attempt_id: str
    status: AttemptStatus
    financial_payload_json: str
    failure_code: FailureCode | None
    comparison_availability: ResultAvailability
    comparison_reason: FailureCode | None

    def __init__(
        self,
        attempt: object,
        financial_payload: object,
        *,
        failure_code: object = None,
    ) -> None:
        if type(attempt) is not AttemptRecord or not attempt.is_terminal:
            raise _error("RESULT_ENVELOPE_INVALID", "attempt")
        if not isinstance(financial_payload, Mapping):
            raise _error("RESULT_ENVELOPE_INVALID", "financial_payload")
        try:
            payload_json = canonical_json(financial_payload)
            parsed_payload = json.loads(payload_json)
        except (ValueError, json.JSONDecodeError):
            raise _error("RESULT_ENVELOPE_INVALID", "financial_payload") from None
        if not isinstance(parsed_payload, dict):
            raise _error("RESULT_ENVELOPE_INVALID", "financial_payload")
        checked_failure = failure_code
        if checked_failure is not None and type(checked_failure) is not FailureCode:
            raise _error("RESULT_ENVELOPE_INVALID", "failure_code")

        if attempt.status in {AttemptStatus.FAILED, AttemptStatus.CANCELLED}:
            if parsed_payload or checked_failure is None:
                raise _error("RESULT_ENVELOPE_INVALID", "financial_payload")
            availability = ResultAvailability.FAILED
            comparison_reason = checked_failure
        elif attempt.status is AttemptStatus.PARTIAL:
            if not parsed_payload or checked_failure is None:
                raise _error("RESULT_ENVELOPE_INVALID", "financial_payload")
            availability = ResultAvailability.NOT_APPLICABLE
            comparison_reason = FailureCode("NOT_APPLICABLE_PARTIAL_ATTEMPT")
        else:
            if not parsed_payload or checked_failure is not None:
                raise _error("RESULT_ENVELOPE_INVALID", "financial_payload")
            availability = ResultAvailability.AVAILABLE
            comparison_reason = None

        object.__setattr__(self, "calculation_id", attempt.calculation_id)
        object.__setattr__(self, "attempt_id", attempt.attempt_id)
        object.__setattr__(self, "status", attempt.status)
        object.__setattr__(self, "financial_payload_json", payload_json)
        object.__setattr__(self, "failure_code", checked_failure)
        object.__setattr__(self, "comparison_availability", availability)
        object.__setattr__(self, "comparison_reason", comparison_reason)

    @property
    def has_public_financial_result(self) -> bool:
        return self.status in _PUBLIC_RESULT_STATUSES

    def public_payload(self) -> dict[str, object]:
        if not self.has_public_financial_result:
            raise _error("FINANCIAL_RESULT_UNAVAILABLE", "financial_payload")
        return cast(dict[str, object], json.loads(self.financial_payload_json))
