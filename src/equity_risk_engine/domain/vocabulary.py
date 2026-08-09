"""Closed shared vocabulary and stable finding/failure code primitives."""

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, TypeVar


class FindingSeverity(StrEnum):
    """Control-finding severity; only ERROR can block safe continuation."""

    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


class FindingStage(StrEnum):
    """Accepted stages at which a control finding can originate."""

    INGESTION = "INGESTION"
    SELECTION = "SELECTION"
    VALIDATION = "VALIDATION"
    VALUATION = "VALUATION"
    FIT = "FIT"
    SIMULATION = "SIMULATION"
    RISK = "RISK"
    BACKTEST = "BACKTEST"
    PERSISTENCE = "PERSISTENCE"
    REPORT = "REPORT"


class FindingScope(StrEnum):
    """Accepted business scopes affected by a control finding."""

    DATASET = "DATASET"
    RECORD = "RECORD"
    PORTFOLIO = "PORTFOLIO"
    SECURITY = "SECURITY"
    MODEL = "MODEL"
    CALCULATION = "CALCULATION"
    ATTEMPT = "ATTEMPT"


class FindingDisposition(StrEnum):
    """Accepted lifecycle disposition of one immutable finding."""

    UNRESOLVED = "UNRESOLVED"
    ACCEPTED_LIMITATION = "ACCEPTED_LIMITATION"
    CORRECTED_BY_NEW_VINTAGE = "CORRECTED_BY_NEW_VINTAGE"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class ValidationStatus(StrEnum):
    """Terminal status for one validation result."""

    PASSED = "PASSED"
    PASSED_WITH_WARNINGS = "PASSED_WITH_WARNINGS"
    FAILED = "FAILED"


class AttemptStatus(StrEnum):
    """Lifecycle status for one operational calculation attempt."""

    CREATED = "CREATED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    COMPLETED_WITH_WARNINGS = "COMPLETED_WITH_WARNINGS"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class ModelResultStatus(StrEnum):
    """Terminal status for one model result within an attempt."""

    COMPLETED = "COMPLETED"
    COMPLETED_WITH_WARNINGS = "COMPLETED_WITH_WARNINGS"
    FAILED = "FAILED"
    NOT_REQUESTED = "NOT_REQUESTED"


class ResultAvailability(StrEnum):
    """Explicit state for every optional or capability-dependent output."""

    AVAILABLE = "AVAILABLE"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    NOT_REQUESTED = "NOT_REQUESTED"
    FAILED = "FAILED"


class ModelFailurePolicy(StrEnum):
    """Accepted whole-run handling for requested model failures."""

    REQUIRE_ALL_MODELS = "REQUIRE_ALL_MODELS"
    ALLOW_PARTIAL_MODELS = "ALLOW_PARTIAL_MODELS"


class HistoricalMode(StrEnum):
    """Closed historical-data evidence modes."""

    STRICT_POINT_IN_TIME = "STRICT_POINT_IN_TIME"
    RECONSTRUCTED_RESEARCH = "RECONSTRUCTED_RESEARCH"


class PortfolioMode(StrEnum):
    """Closed historical portfolio evidence modes."""

    HISTORICAL_SNAPSHOT_SCHEDULE = "HISTORICAL_SNAPSHOT_SCHEDULE"
    STATIC_QUANTITY_RESEARCH = "STATIC_QUANTITY_RESEARCH"
    STATIC_TARGET_WEIGHT_RESEARCH = "STATIC_TARGET_WEIGHT_RESEARCH"


_CODE_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*$",
    flags=re.ASCII,
)
_ClosedToken = TypeVar("_ClosedToken", bound=StrEnum)


def _require_stable_code(value: object) -> str:
    if type(value) is not str or _CODE_PATTERN.fullmatch(value) is None:
        raise ValueError("code must use uppercase ASCII code segments")
    return value


@dataclass(frozen=True, slots=True, order=True)
class FindingCode:
    """One stable finding code, distinct from a calculation failure code."""

    value: str

    def __post_init__(self) -> None:
        _require_stable_code(self.value)

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True, order=True)
class FailureCode:
    """One stable failure code, distinct from a control finding code."""

    value: str

    def __post_init__(self) -> None:
        _require_stable_code(self.value)

    def __str__(self) -> str:
        return self.value


def parse_closed_token(enum_type: type[_ClosedToken], value: object) -> _ClosedToken:
    """Parse an exact closed token without aliases, trimming, or case repair."""

    if isinstance(value, StrEnum):
        if type(value) is enum_type:
            return value
        raise ValueError(f"unknown {enum_type.__name__} token")
    if not isinstance(value, str):
        raise ValueError("closed token must be an exact string")
    try:
        return enum_type(value)
    except ValueError as exc:
        raise ValueError(f"unknown {enum_type.__name__} token") from exc
