"""Closed M6 generation-2 backtesting vocabulary and content identities.

This module is intentionally declarative.  It defines immutable identities and the
accepted Release 1 candidate/status vocabulary; scheduling, model execution,
realization, statistical evaluation, and persistence belong to later bounded items.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Final, cast

from equity_risk_engine.domain.calculation import RunType
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.market_time import to_utc_instant
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.models.contracts import EvaluationMethod, ModelFamily
from equity_risk_engine.valuation.retail import HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID

BACKTEST_CONTRACT_ID: Final = "M6_BACKTEST_CONTRACT_V2"
BACKTEST_SCHEMA_VERSION: Final = "2.0"
HISTORICAL_REPLAY_REASON_CODE: Final = FailureCode("HISTORICAL_REPLAY_NO_ORIGINAL_ISSUE_INSTANT")

ONE_SESSION_CONFIDENCE_LEVELS: Final = (0.95, 0.975, 0.99)
TEN_SESSION_CONFIDENCE_LEVELS: Final = (0.975, 0.99)
SUPPORTED_HORIZONS: Final = (1, 10)

_SHA256_ID: Final = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_MODEL_ID: Final = re.compile(r"^model-sha256-[0-9a-f]{64}$", re.ASCII)
_UUID4: Final = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.ASCII,
)
_TERMINAL_ATTEMPT_STATUSES: Final = frozenset(
    {
        AttemptStatus.COMPLETED,
        AttemptStatus.COMPLETED_WITH_WARNINGS,
        AttemptStatus.PARTIAL,
        AttemptStatus.FAILED,
        AttemptStatus.CANCELLED,
    }
)


class BacktestContractError(ValueError):
    """Stable fail-closed validation error at the M6 contract boundary."""

    __slots__ = ("code", "field")

    def __init__(self, code: str, *, field: str) -> None:
        self.code = FailureCode(code)
        self.field = field
        super().__init__(f"{self.code}: invalid {field}")


def _error(code: str, field: str) -> BacktestContractError:
    return BacktestContractError(code, field=field)


def _sha256_id(value: object, *, field: str) -> str:
    if type(value) is not str or _SHA256_ID.fullmatch(value) is None:
        raise _error("BACKTEST_CONTENT_ID_INVALID", field)
    return value


def _model_id(value: object, *, field: str = "model_id") -> str:
    if type(value) is not str or _MODEL_ID.fullmatch(value) is None:
        raise _error("BACKTEST_MODEL_ID_INVALID", field)
    return value


def _identifier(value: object, *, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error("BACKTEST_IDENTIFIER_INVALID", field) from None


def _horizon(value: object) -> int:
    if type(value) is not int or value not in SUPPORTED_HORIZONS:
        raise _error("BACKTEST_HORIZON_INVALID", "horizon_sessions")
    return value


def _schedule_index(value: object) -> int:
    if type(value) is not int or value < 0:
        raise _error("BACKTEST_SCHEDULE_INDEX_INVALID", "expected_schedule_index")
    return value


def _confidence(value: object, *, horizon_sessions: int) -> float:
    accepted = (
        ONE_SESSION_CONFIDENCE_LEVELS if horizon_sessions == 1 else TEN_SESSION_CONFIDENCE_LEVELS
    )
    if type(value) is not float or not math.isfinite(value) or value not in accepted:
        raise _error("BACKTEST_CONFIDENCE_INVALID", "confidence_level")
    return value


def _instant(value: object, *, field: str) -> datetime:
    try:
        return to_utc_instant(value)
    except ValueError:
        raise _error("BACKTEST_FORECAST_TIMING_INVALID", field) from None


class BacktestRiskMeasure(StrEnum):
    VAR = "VAR"
    ES = "ES"


class CandidateRole(StrEnum):
    CANDIDATE = "CANDIDATE"
    DIAGNOSTIC_CANDIDATE = "DIAGNOSTIC_CANDIDATE"
    MANDATORY_DIAGNOSTIC_CHALLENGER = "MANDATORY_DIAGNOSTIC_CHALLENGER"


class ForecastTimingMode(StrEnum):
    FORWARD_ISSUED = "FORWARD_ISSUED"
    HISTORICAL_REPLAY = "HISTORICAL_REPLAY"


class ForecastStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class RealizationStatus(StrEnum):
    AVAILABLE = "AVAILABLE"
    PENDING = "PENDING"
    FAILED = "FAILED"


class EvaluationDisposition(StrEnum):
    INCLUDED = "INCLUDED"
    NOT_EVALUABLE = "NOT_EVALUABLE"


class EvaluationStatus(StrEnum):
    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    PENDING = "PENDING"


class EvidenceApplicability(StrEnum):
    APPLICABLE = "APPLICABLE"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class BacktestScoreId(StrEnum):
    """Closed score vocabulary shared by locked comparisons and evaluators."""

    QUANTILE = "QUANTILE_SCORE"
    FZ0 = "FZ0_SCORE"


class PairedComparisonDirection(StrEnum):
    """The only accepted Release 1 paired-score orientation."""

    CANDIDATE_MINUS_CHALLENGER_LOWER_IS_BETTER = "CANDIDATE_MINUS_CHALLENGER_LOWER_IS_BETTER"


class CandidateState(StrEnum):
    """Runtime-only evidence assessment; human decisions live outside the wheel."""

    NOT_EVALUATED = "NOT_EVALUATED"
    INELIGIBLE_CONTROL_FAILURE = "INELIGIBLE_CONTROL_FAILURE"
    INELIGIBLE_EVIDENCE_MODE = "INELIGIBLE_EVIDENCE_MODE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    EVIDENCE_ELIGIBLE_WITH_MATERIAL_CONCERNS = "EVIDENCE_ELIGIBLE_WITH_MATERIAL_CONCERNS"
    ELIGIBLE_FOR_OWNER_REVIEW = "ELIGIBLE_FOR_OWNER_REVIEW"


@dataclass(frozen=True, slots=True, init=False)
class ExactSealedPackageReference:
    """Pure D141 scalar reference created after M6-007 validates a sealed package."""

    run_type: RunType
    calculation_id: str
    attempt_id: str
    attempt_status: AttemptStatus
    calculation_manifest_hash: str
    attempt_manifest_hash: str
    checksum_manifest_hash: str
    seal_hash: str
    package_logical_digest: str
    schema_catalog: tuple[tuple[str, str], ...]
    protocol_calculation_id: str | None
    domain_identity_id: str | None

    def __init__(
        self,
        *,
        run_type: object,
        calculation_id: object,
        attempt_id: object,
        attempt_status: object,
        calculation_manifest_hash: object,
        attempt_manifest_hash: object,
        checksum_manifest_hash: object,
        seal_hash: object,
        package_logical_digest: object,
        schema_catalog: object,
        protocol_calculation_id: object = None,
        domain_identity_id: object = None,
    ) -> None:
        if type(run_type) is not RunType or type(attempt_status) is not AttemptStatus:
            raise _error("BACKTEST_PACKAGE_REFERENCE_INVALID", "type_status")
        if attempt_status not in _TERMINAL_ATTEMPT_STATUSES:
            raise _error("BACKTEST_PACKAGE_REFERENCE_INVALID", "attempt_status")
        if type(attempt_id) is not str or _UUID4.fullmatch(attempt_id) is None:
            raise _error("BACKTEST_PACKAGE_REFERENCE_INVALID", "attempt_id")
        if type(schema_catalog) is not tuple or any(
            type(row) is not tuple
            or len(row) != 2
            or any(type(item) is not str or not item for item in row)
            for row in schema_catalog
        ):
            raise _error("BACKTEST_PACKAGE_REFERENCE_INVALID", "schema_catalog")
        catalog = tuple(sorted(cast(tuple[tuple[str, str], ...], schema_catalog)))
        if len({name for name, _ in catalog}) != len(catalog):
            raise _error("BACKTEST_PACKAGE_REFERENCE_INVALID", "schema_catalog")
        object.__setattr__(self, "run_type", run_type)
        object.__setattr__(
            self,
            "calculation_id",
            _sha256_id(calculation_id, field="calculation_id"),
        )
        object.__setattr__(self, "attempt_id", attempt_id)
        object.__setattr__(self, "attempt_status", attempt_status)
        for field, value in (
            ("calculation_manifest_hash", calculation_manifest_hash),
            ("attempt_manifest_hash", attempt_manifest_hash),
            ("checksum_manifest_hash", checksum_manifest_hash),
            ("seal_hash", seal_hash),
            ("package_logical_digest", package_logical_digest),
        ):
            object.__setattr__(self, field, _sha256_id(value, field=field))
        object.__setattr__(self, "schema_catalog", catalog)
        object.__setattr__(
            self,
            "protocol_calculation_id",
            None
            if protocol_calculation_id is None
            else _sha256_id(protocol_calculation_id, field="protocol_calculation_id"),
        )
        object.__setattr__(
            self,
            "domain_identity_id",
            None
            if domain_identity_id is None
            else _sha256_id(domain_identity_id, field="domain_identity_id"),
        )
        is_child = run_type in {
            RunType.BACKTEST_FORECAST,
            RunType.HPL_REALIZATION,
            RunType.TOTAL_RETURN_REALIZATION,
        }
        if is_child != (
            self.protocol_calculation_id is not None and self.domain_identity_id is not None
        ):
            raise _error("BACKTEST_PACKAGE_REFERENCE_INVALID", "domain_binding")

    def canonical_payload(self) -> dict[str, object]:
        """Return only the public package reference; its domain key is the outer record."""

        return {
            "attempt_id": self.attempt_id,
            "attempt_manifest_hash": self.attempt_manifest_hash,
            "attempt_status": self.attempt_status.value,
            "calculation_id": self.calculation_id,
            "calculation_manifest_hash": self.calculation_manifest_hash,
            "checksum_manifest_hash": self.checksum_manifest_hash,
            "package_logical_digest": self.package_logical_digest,
            "run_type": self.run_type.value,
            "schema_catalog": [
                {"schema_name": name, "schema_version": version}
                for name, version in self.schema_catalog
            ],
            "seal_hash": self.seal_hash,
        }


@dataclass(frozen=True, slots=True)
class BacktestCandidate:
    """One exact D135 model-family/method/horizon registry member."""

    horizon_sessions: int
    model_family: ModelFamily
    evaluation_method: EvaluationMethod
    role: CandidateRole

    def __post_init__(self) -> None:
        if type(self.model_family) is not ModelFamily:
            raise _error("BACKTEST_CANDIDATE_INVALID", "model_family")
        if type(self.evaluation_method) is not EvaluationMethod:
            raise _error("BACKTEST_CANDIDATE_INVALID", "evaluation_method")
        if type(self.role) is not CandidateRole:
            raise _error("BACKTEST_CANDIDATE_INVALID", "role")
        key = (self.horizon_sessions, self.model_family, self.evaluation_method, self.role)
        if key not in _CANDIDATE_KEYS:
            raise _error("BACKTEST_CANDIDATE_INVALID", "candidate")

    @property
    def promotion_applicability(self) -> EvidenceApplicability:
        return (
            EvidenceApplicability.APPLICABLE
            if self.horizon_sessions == 1
            else EvidenceApplicability.NOT_APPLICABLE
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "evaluation_method": self.evaluation_method.value,
            "horizon_sessions": self.horizon_sessions,
            "model_family": self.model_family.value,
            "promotion_applicability": self.promotion_applicability.value,
            "role": self.role.value,
        }


_CANDIDATE_KEYS: Final = frozenset(
    {
        (
            1,
            ModelFamily.DELTA_NORMAL,
            EvaluationMethod.ANALYTICAL,
            CandidateRole.CANDIDATE,
        ),
        (
            1,
            ModelFamily.HISTORICAL_SIMULATION,
            EvaluationMethod.EMPIRICAL_HISTORICAL,
            CandidateRole.CANDIDATE,
        ),
        (
            1,
            ModelFamily.FILTERED_HISTORICAL_SIMULATION,
            EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
            CandidateRole.CANDIDATE,
        ),
        (
            1,
            ModelFamily.STUDENT_T,
            EvaluationMethod.ANALYTICAL_DELTA_T,
            CandidateRole.CANDIDATE,
        ),
        (
            10,
            ModelFamily.FILTERED_HISTORICAL_SIMULATION,
            EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
            CandidateRole.DIAGNOSTIC_CANDIDATE,
        ),
        (
            10,
            ModelFamily.HISTORICAL_SIMULATION,
            EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
            CandidateRole.MANDATORY_DIAGNOSTIC_CHALLENGER,
        ),
    }
)


def release_one_candidate_registry() -> tuple[BacktestCandidate, ...]:
    """Return the canonical six-member D135 registry without MC validation."""

    return tuple(
        BacktestCandidate(*key)
        for key in sorted(
            _CANDIDATE_KEYS,
            key=lambda item: (item[0], item[1].value, item[2].value, item[3].value),
        )
    )


@dataclass(frozen=True, slots=True, init=False)
class ForecastTimingTruth:
    """Forward issue truth or an explicit issue-less historical replay."""

    mode: ForecastTimingMode
    forecast_information_cutoff_at: datetime
    forecast_issued_at: datetime | None
    reason_code: FailureCode | None

    def __init__(
        self,
        *,
        mode: object,
        forecast_information_cutoff_at: object,
        forecast_issued_at: object = None,
        reason_code: object = None,
    ) -> None:
        if type(mode) is not ForecastTimingMode:
            raise _error("BACKTEST_FORECAST_TIMING_INVALID", "mode")
        cutoff = _instant(forecast_information_cutoff_at, field="forecast_information_cutoff_at")
        if mode is ForecastTimingMode.FORWARD_ISSUED:
            issued = _instant(forecast_issued_at, field="forecast_issued_at")
            if issued <= cutoff or reason_code is not None:
                raise _error("BACKTEST_FORECAST_TIMING_INVALID", "forecast_issued_at")
            checked_reason = None
        else:
            if forecast_issued_at is not None or reason_code != HISTORICAL_REPLAY_REASON_CODE:
                raise _error("BACKTEST_FORECAST_TIMING_INVALID", "forecast_issued_at")
            issued = None
            checked_reason = HISTORICAL_REPLAY_REASON_CODE
        object.__setattr__(self, "mode", mode)
        object.__setattr__(self, "forecast_information_cutoff_at", cutoff)
        object.__setattr__(self, "forecast_issued_at", issued)
        object.__setattr__(self, "reason_code", checked_reason)

    def canonical_payload(self) -> dict[str, object]:
        return {
            "forecast_information_cutoff_at": self.forecast_information_cutoff_at,
            "forecast_issued_at": self.forecast_issued_at,
            "mode": self.mode.value,
            "reason_code": None if self.reason_code is None else self.reason_code.value,
        }


@dataclass(frozen=True, slots=True, init=False)
class BacktestRowState:
    """One structurally consistent forecast/realization ledger disposition."""

    forecast_status: ForecastStatus
    realization_status: RealizationStatus
    evaluation_disposition: EvaluationDisposition
    reason_codes: tuple[FailureCode, ...]

    def __init__(
        self,
        *,
        forecast_status: object,
        realization_status: object,
        evaluation_disposition: object,
        reason_codes: object = (),
    ) -> None:
        if type(forecast_status) is not ForecastStatus:
            raise _error("BACKTEST_ROW_STATE_INVALID", "forecast_status")
        if type(realization_status) is not RealizationStatus:
            raise _error("BACKTEST_ROW_STATE_INVALID", "realization_status")
        if type(evaluation_disposition) is not EvaluationDisposition:
            raise _error("BACKTEST_ROW_STATE_INVALID", "evaluation_disposition")
        if type(reason_codes) is not tuple or any(
            type(code) is not FailureCode for code in reason_codes
        ):
            raise _error("BACKTEST_ROW_STATE_INVALID", "reason_codes")
        checked_reasons = tuple(sorted(reason_codes, key=lambda code: code.value))
        if len({code.value for code in checked_reasons}) != len(checked_reasons):
            raise _error("BACKTEST_ROW_STATE_INVALID", "reason_codes")
        includable = (
            forecast_status is ForecastStatus.AVAILABLE
            and realization_status is RealizationStatus.AVAILABLE
        )
        if evaluation_disposition is EvaluationDisposition.INCLUDED:
            if not includable or checked_reasons:
                raise _error("BACKTEST_ROW_STATE_INVALID", "evaluation_disposition")
        elif includable or not checked_reasons:
            raise _error("BACKTEST_ROW_STATE_INVALID", "evaluation_disposition")
        object.__setattr__(self, "forecast_status", forecast_status)
        object.__setattr__(self, "realization_status", realization_status)
        object.__setattr__(self, "evaluation_disposition", evaluation_disposition)
        object.__setattr__(self, "reason_codes", checked_reasons)


@dataclass(frozen=True, slots=True, init=False)
class BacktestProtocolIdentity:
    protocol_calculation_id: str
    identity_id: str

    def __init__(self, protocol_calculation_id: object) -> None:
        checked = _sha256_id(protocol_calculation_id, field="protocol_calculation_id")
        object.__setattr__(self, "protocol_calculation_id", checked)
        object.__setattr__(self, "identity_id", canonical_sha256_id(self.canonical_payload()))

    def canonical_payload(self) -> dict[str, object]:
        return {
            "backtest_contract_id": BACKTEST_CONTRACT_ID,
            "protocol_calculation_id": self.protocol_calculation_id,
            "schema_version": BACKTEST_SCHEMA_VERSION,
        }


@dataclass(frozen=True, slots=True, init=False)
class ScheduleIdentity:
    protocol_calculation_id: str
    horizon_sessions: int
    expected_schedule_index: int
    identity_id: str

    def __init__(
        self,
        *,
        protocol_calculation_id: object,
        horizon_sessions: object,
        expected_schedule_index: object,
    ) -> None:
        object.__setattr__(
            self,
            "protocol_calculation_id",
            _sha256_id(protocol_calculation_id, field="protocol_calculation_id"),
        )
        object.__setattr__(self, "horizon_sessions", _horizon(horizon_sessions))
        object.__setattr__(
            self, "expected_schedule_index", _schedule_index(expected_schedule_index)
        )
        object.__setattr__(self, "identity_id", canonical_sha256_id(self.canonical_payload()))

    def canonical_payload(self) -> dict[str, object]:
        return {
            "backtest_contract_id": BACKTEST_CONTRACT_ID,
            "expected_schedule_index": self.expected_schedule_index,
            "horizon_sessions": self.horizon_sessions,
            "protocol_calculation_id": self.protocol_calculation_id,
            "schema_version": BACKTEST_SCHEMA_VERSION,
        }


@dataclass(frozen=True, slots=True, init=False)
class ForecastIdentity:
    schedule: ScheduleIdentity
    model_id: str
    evaluation_method: EvaluationMethod
    identity_id: str

    def __init__(
        self,
        *,
        schedule: object,
        model_id: object,
        evaluation_method: object,
    ) -> None:
        if type(schedule) is not ScheduleIdentity:
            raise _error("BACKTEST_FORECAST_IDENTITY_INVALID", "schedule")
        if type(evaluation_method) is not EvaluationMethod:
            raise _error("BACKTEST_FORECAST_IDENTITY_INVALID", "evaluation_method")
        if not any(
            candidate.horizon_sessions == schedule.horizon_sessions
            and candidate.evaluation_method is evaluation_method
            for candidate in release_one_candidate_registry()
        ):
            raise _error("BACKTEST_FORECAST_IDENTITY_INVALID", "evaluation_method")
        object.__setattr__(self, "schedule", schedule)
        object.__setattr__(self, "model_id", _model_id(model_id))
        object.__setattr__(self, "evaluation_method", evaluation_method)
        object.__setattr__(self, "identity_id", canonical_sha256_id(self.canonical_payload()))

    def canonical_payload(self) -> dict[str, object]:
        return {
            **self.schedule.canonical_payload(),
            "evaluation_method": self.evaluation_method.value,
            "model_id": self.model_id,
        }


def require_risk_measure_applicability(
    *, horizon_sessions: object, confidence_level: object, risk_measure: object
) -> tuple[int, float, BacktestRiskMeasure]:
    """Validate the exact D135 horizon/confidence/measure matrix."""

    horizon = _horizon(horizon_sessions)
    confidence = _confidence(confidence_level, horizon_sessions=horizon)
    if type(risk_measure) is not BacktestRiskMeasure:
        raise _error("BACKTEST_RISK_MEASURE_INVALID", "risk_measure")
    if risk_measure is BacktestRiskMeasure.ES and confidence not in {0.975, 0.99}:
        raise _error("BACKTEST_RISK_MEASURE_INAPPLICABLE", "confidence_level")
    if horizon == 10 and risk_measure is BacktestRiskMeasure.ES and confidence != 0.975:
        raise _error("BACKTEST_RISK_MEASURE_INAPPLICABLE", "confidence_level")
    return horizon, confidence, risk_measure


@dataclass(frozen=True, slots=True, init=False)
class ForecastRiskCellIdentity:
    forecast: ForecastIdentity
    confidence_level: float
    risk_measure: BacktestRiskMeasure
    identity_id: str

    def __init__(
        self,
        *,
        forecast: object,
        confidence_level: object,
        risk_measure: object,
    ) -> None:
        if type(forecast) is not ForecastIdentity:
            raise _error("BACKTEST_FORECAST_CELL_IDENTITY_INVALID", "forecast")
        _, confidence, checked_measure = require_risk_measure_applicability(
            horizon_sessions=forecast.schedule.horizon_sessions,
            confidence_level=confidence_level,
            risk_measure=risk_measure,
        )
        object.__setattr__(self, "forecast", forecast)
        object.__setattr__(self, "confidence_level", confidence)
        object.__setattr__(self, "risk_measure", checked_measure)
        object.__setattr__(self, "identity_id", canonical_sha256_id(self.canonical_payload()))

    def canonical_payload(self) -> dict[str, object]:
        return {
            **self.forecast.canonical_payload(),
            "confidence_level": self.confidence_level,
            "risk_measure": self.risk_measure.value,
        }


@dataclass(frozen=True, slots=True, init=False)
class RealizationIdentity:
    schedule: ScheduleIdentity
    realization_policy_id: str
    run_type: RunType
    identity_id: str

    def __init__(self, *, schedule: object, realization_policy_id: object) -> None:
        if type(schedule) is not ScheduleIdentity:
            raise _error("BACKTEST_REALIZATION_IDENTITY_INVALID", "schedule")
        object.__setattr__(self, "schedule", schedule)
        checked_policy = _identifier(realization_policy_id, field="realization_policy_id")
        expected = (
            HPL_1D_POLICY_ID if schedule.horizon_sessions == 1 else TOTAL_RETURN_10D_POLICY_ID
        )
        if checked_policy != expected:
            raise _error("BACKTEST_REALIZATION_POLICY_INVALID", "realization_policy_id")
        object.__setattr__(self, "realization_policy_id", checked_policy)
        object.__setattr__(
            self,
            "run_type",
            RunType.HPL_REALIZATION
            if schedule.horizon_sessions == 1
            else RunType.TOTAL_RETURN_REALIZATION,
        )
        object.__setattr__(self, "identity_id", canonical_sha256_id(self.canonical_payload()))

    def canonical_payload(self) -> dict[str, object]:
        return {
            **self.schedule.canonical_payload(),
            "realization_policy_id": self.realization_policy_id,
            "run_type": self.run_type.value,
        }


@dataclass(frozen=True, slots=True, init=False)
class ObservationIdentity:
    forecast: ForecastIdentity
    confidence_level: float
    identity_id: str

    def __init__(self, *, forecast: object, confidence_level: object) -> None:
        if type(forecast) is not ForecastIdentity:
            raise _error("BACKTEST_OBSERVATION_IDENTITY_INVALID", "forecast")
        object.__setattr__(self, "forecast", forecast)
        object.__setattr__(
            self,
            "confidence_level",
            _confidence(confidence_level, horizon_sessions=forecast.schedule.horizon_sessions),
        )
        object.__setattr__(self, "identity_id", canonical_sha256_id(self.canonical_payload()))

    def canonical_payload(self) -> dict[str, object]:
        return {
            **self.forecast.canonical_payload(),
            "confidence_level": self.confidence_level,
        }


@dataclass(frozen=True, slots=True, init=False)
class AggregateIdentity:
    observation_scope: ObservationIdentity
    metric_id: str
    slice_type: str
    slice_id: str
    identity_id: str

    def __init__(
        self,
        *,
        observation_scope: object,
        metric_id: object,
        slice_type: object,
        slice_id: object,
    ) -> None:
        if type(observation_scope) is not ObservationIdentity:
            raise _error("BACKTEST_AGGREGATE_IDENTITY_INVALID", "observation_scope")
        object.__setattr__(self, "observation_scope", observation_scope)
        object.__setattr__(self, "metric_id", _identifier(metric_id, field="metric_id"))
        object.__setattr__(self, "slice_type", _identifier(slice_type, field="slice_type"))
        object.__setattr__(self, "slice_id", _identifier(slice_id, field="slice_id"))
        object.__setattr__(self, "identity_id", canonical_sha256_id(self.canonical_payload()))

    def canonical_payload(self) -> dict[str, object]:
        return {
            **self.observation_scope.canonical_payload(),
            "metric_id": self.metric_id,
            "slice_id": self.slice_id,
            "slice_type": self.slice_type,
        }


__all__ = [
    "AggregateIdentity",
    "BACKTEST_CONTRACT_ID",
    "BACKTEST_SCHEMA_VERSION",
    "BacktestCandidate",
    "BacktestContractError",
    "BacktestProtocolIdentity",
    "BacktestRiskMeasure",
    "BacktestScoreId",
    "BacktestRowState",
    "CandidateRole",
    "CandidateState",
    "EvaluationDisposition",
    "EvaluationStatus",
    "EvidenceApplicability",
    "ExactSealedPackageReference",
    "ForecastIdentity",
    "ForecastRiskCellIdentity",
    "ForecastStatus",
    "ForecastTimingMode",
    "ForecastTimingTruth",
    "HISTORICAL_REPLAY_REASON_CODE",
    "ObservationIdentity",
    "PairedComparisonDirection",
    "RealizationIdentity",
    "RealizationStatus",
    "ScheduleIdentity",
    "release_one_candidate_registry",
    "require_risk_measure_applicability",
]
