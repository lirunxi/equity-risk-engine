"""Pure M6 walk-forward protocol, schedule, forecast, and reuse graph.

The module fixes expected work before any model is run.  It deliberately contains no
provider transport, model fit, risk calculation, realization, statistic, or persistence
writer.  Sealed-package reads are used only to prove exact child resumption/cache truth.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Final, cast

from equity_risk_engine.backtesting.contracts import (
    BACKTEST_CONTRACT_ID,
    ONE_SESSION_CONFIDENCE_LEVELS,
    TEN_SESSION_CONFIDENCE_LEVELS,
    BacktestProtocolIdentity,
    BacktestScoreId,
    ExactSealedPackageReference,
    ForecastIdentity,
    ForecastTimingMode,
    ForecastTimingTruth,
    PairedComparisonDirection,
    ScheduleIdentity,
    release_one_candidate_registry,
)
from equity_risk_engine.domain.calculation import AttemptRecord, CalculationIdentity, RunType
from equity_risk_engine.domain.canonical import canonical_json, canonical_sha256_id
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.market_time import USEquitiesCalendar, to_utc_instant
from equity_risk_engine.domain.provenance import HistoryOrigin
from equity_risk_engine.domain.vocabulary import (
    AttemptStatus,
    FailureCode,
    HistoricalMode,
    PortfolioMode,
)
from equity_risk_engine.models.contracts import (
    EvaluationMethod,
    ModelDescriptor,
    ModelFamily,
    ModelFitRequest,
    validate_fit_request,
)

BACKTEST_SCHEDULE_POLICY_ID: Final = "INCLUSIVE_SAME_ORIGIN_XNYS_SCHEDULE_V1"
BACKTEST_CALIBRATION_POLICY_ID: Final = "EVERY_FORECAST_SESSION"
BACKTEST_FIT_CACHE_POLICY_ID: Final = "EXACT_CONTENT_ADDRESSED_FIT_ONLY_V1"
BACKTEST_FAILURE_POLICY_ID: Final = "REQUIRE_ALL_MODELS"
BACKTEST_MULTIPLICITY_POLICY_ID: Final = "HOLM_FWER_5_PERCENT_BACKTEST_SCORE_FAMILY_V1"
BACKTEST_NUMERICAL_POLICY_ID: Final = "NUMERICAL_EXECUTION_PROFILE_V1"
BACKTEST_PROMOTION_GATE_POLICY_ID: Final = "D065_PROMOTION_GATES_V1"
BACKTEST_PROMOTION_MINIMUM_OBSERVATIONS: Final = 1_000
BACKTEST_PROMOTION_TARGET_OBSERVATIONS: Final = 1_250

_SHA256_ID: Final = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_FITTED_MODEL_ID: Final = re.compile(r"^fitted-model-sha256-[0-9a-f]{64}$", re.ASCII)
_EXPECTED_MODEL_VERSIONS: Final = {
    ModelFamily.DELTA_NORMAL: "1.0.0",
    ModelFamily.HISTORICAL_SIMULATION: "2.0.0",
    ModelFamily.FILTERED_HISTORICAL_SIMULATION: "2.0.0",
    ModelFamily.STUDENT_T: "2.0.0",
}


class BacktestProtocolError(ValueError):
    """Stable fail-closed protocol-graph error."""

    __slots__ = ("code", "field")

    def __init__(self, code: str, *, field: str) -> None:
        self.code = FailureCode(code)
        self.field = field
        super().__init__(f"{self.code}: invalid {field}")


def _error(code: str, field: str) -> BacktestProtocolError:
    return BacktestProtocolError(code, field=field)


def _identifier(value: object, *, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error("BACKTEST_PROTOCOL_IDENTIFIER_INVALID", field) from None


def _sha256_id(value: object, *, field: str) -> str:
    if type(value) is not str or _SHA256_ID.fullmatch(value) is None:
        raise _error("BACKTEST_PROTOCOL_CONTENT_ID_INVALID", field)
    return value


def _date(value: object, *, field: str) -> date:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise _error("BACKTEST_SCHEDULE_DATE_INVALID", field)
    return value


def _instant(value: object, *, field: str) -> datetime:
    try:
        return to_utc_instant(value)
    except ValueError:
        raise _error("BACKTEST_PROTOCOL_INSTANT_INVALID", field) from None


def _history_contract(
    *,
    portfolio_mode: object,
    historical_mode: object,
    history_origin: object,
) -> tuple[PortfolioMode, HistoricalMode, HistoryOrigin]:
    if (
        type(portfolio_mode) is not PortfolioMode
        or type(historical_mode) is not HistoricalMode
        or type(history_origin) is not HistoryOrigin
    ):
        raise _error("BACKTEST_HISTORY_CONTRACT_INVALID", "history_contract")
    if historical_mode is HistoricalMode.RECONSTRUCTED_RESEARCH:
        if history_origin is not HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION:
            raise _error("BACKTEST_HISTORY_CONTRACT_INVALID", "history_origin")
    elif history_origin is HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION:
        raise _error("BACKTEST_HISTORY_CONTRACT_INVALID", "history_origin")
    if (
        portfolio_mode is PortfolioMode.HISTORICAL_SNAPSHOT_SCHEDULE
        and historical_mode is not HistoricalMode.STRICT_POINT_IN_TIME
    ):
        raise _error("BACKTEST_HISTORY_CONTRACT_INVALID", "portfolio_mode")
    if (
        portfolio_mode is PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH
        and historical_mode is not HistoricalMode.RECONSTRUCTED_RESEARCH
    ):
        raise _error("BACKTEST_HISTORY_CONTRACT_INVALID", "portfolio_mode")
    return portfolio_mode, historical_mode, history_origin


@dataclass(frozen=True, slots=True)
class BacktestScheduleOrigin:
    """One uncompressed origin index shared by one- and ten-session rows."""

    expected_schedule_index: int
    forecast_origin_session: date
    forecast_information_cutoff_at: datetime
    first_target_open_at: datetime
    one_session_target: date
    ten_session_target: date

    @property
    def cohort_index(self) -> int:
        return self.expected_schedule_index % 10

    def canonical_payload(self) -> dict[str, object]:
        return {
            "cohort_index": self.cohort_index,
            "expected_schedule_index": self.expected_schedule_index,
            "first_target_open_at": self.first_target_open_at,
            "forecast_information_cutoff_at": self.forecast_information_cutoff_at,
            "forecast_origin_session": self.forecast_origin_session,
            "one_session_target": self.one_session_target,
            "ten_session_target": self.ten_session_target,
        }


@dataclass(frozen=True, slots=True)
class BacktestScheduleRow:
    identity: ScheduleIdentity
    origin: BacktestScheduleOrigin
    target_session: date

    def canonical_payload(self) -> dict[str, object]:
        return {
            **self.identity.canonical_payload(),
            "cohort_index": self.origin.cohort_index,
            "forecast_information_cutoff_at": self.origin.forecast_information_cutoff_at,
            "forecast_origin_session": self.origin.forecast_origin_session,
            "target_session": self.target_session,
        }


@dataclass(frozen=True, slots=True)
class LockedBacktestCandidate:
    """One exact descriptor-bound candidate committed by the protocol lock."""

    horizon_sessions: int
    model_id: str
    model_family: ModelFamily
    model_configuration_id: str
    model_semantic_version: str
    evaluation_method: EvaluationMethod
    role: str

    def canonical_payload(self) -> dict[str, object]:
        return {
            "evaluation_method": self.evaluation_method.value,
            "horizon_sessions": self.horizon_sessions,
            "model_configuration_id": self.model_configuration_id,
            "model_family": self.model_family.value,
            "model_id": self.model_id,
            "model_semantic_version": self.model_semantic_version,
            "role": self.role,
        }


@dataclass(frozen=True, slots=True, init=False)
class PairedComparisonSpec:
    """Descriptor-independent input for one planned paired-score comparison."""

    comparison_id: str
    horizon_sessions: int
    confidence_level: float
    score_id: BacktestScoreId
    candidate_model_family: ModelFamily
    candidate_evaluation_method: EvaluationMethod
    challenger_model_family: ModelFamily
    challenger_evaluation_method: EvaluationMethod
    direction: PairedComparisonDirection

    def __init__(
        self,
        *,
        comparison_id: object,
        horizon_sessions: object,
        confidence_level: object,
        score_id: object,
        candidate_model_family: object,
        candidate_evaluation_method: object,
        challenger_model_family: object,
        challenger_evaluation_method: object,
        direction: object = (PairedComparisonDirection.CANDIDATE_MINUS_CHALLENGER_LOWER_IS_BETTER),
    ) -> None:
        if type(horizon_sessions) is not int or horizon_sessions not in {1, 10}:
            raise _error("BACKTEST_COMPARISON_REGISTRY_INVALID", "horizon_sessions")
        accepted_confidences = (
            ONE_SESSION_CONFIDENCE_LEVELS
            if horizon_sessions == 1
            else TEN_SESSION_CONFIDENCE_LEVELS
        )
        if (
            type(confidence_level) is not float
            or confidence_level not in accepted_confidences
            or type(score_id) is not BacktestScoreId
            or (
                score_id is BacktestScoreId.FZ0
                and (
                    confidence_level == 0.95
                    or (horizon_sessions == 10 and confidence_level != 0.975)
                )
            )
            or type(candidate_model_family) is not ModelFamily
            or type(candidate_evaluation_method) is not EvaluationMethod
            or type(challenger_model_family) is not ModelFamily
            or type(challenger_evaluation_method) is not EvaluationMethod
            or type(direction) is not PairedComparisonDirection
            or direction is not PairedComparisonDirection.CANDIDATE_MINUS_CHALLENGER_LOWER_IS_BETTER
        ):
            raise _error("BACKTEST_COMPARISON_REGISTRY_INVALID", "comparison_scope")
        checked_id = _identifier(comparison_id, field="comparison_id")
        if len(checked_id) > 300:
            raise _error("BACKTEST_COMPARISON_REGISTRY_INVALID", "comparison_id")
        object.__setattr__(self, "comparison_id", checked_id)
        object.__setattr__(self, "horizon_sessions", horizon_sessions)
        object.__setattr__(self, "confidence_level", confidence_level)
        object.__setattr__(self, "score_id", score_id)
        object.__setattr__(self, "candidate_model_family", candidate_model_family)
        object.__setattr__(self, "candidate_evaluation_method", candidate_evaluation_method)
        object.__setattr__(self, "challenger_model_family", challenger_model_family)
        object.__setattr__(self, "challenger_evaluation_method", challenger_evaluation_method)
        object.__setattr__(self, "direction", direction)


@dataclass(frozen=True, slots=True)
class LockedPairedComparison:
    """One exact descriptor-bound member of the protocol comparison registry."""

    comparison_id: str
    horizon_sessions: int
    confidence_level: float
    score_id: BacktestScoreId
    candidate_identity: LockedBacktestCandidate
    challenger_identity: LockedBacktestCandidate
    direction: PairedComparisonDirection

    @property
    def comparison_identity_id(self) -> str:
        return canonical_sha256_id(self.canonical_payload())

    def canonical_payload(self) -> dict[str, object]:
        return {
            "candidate_identity": self.candidate_identity.canonical_payload(),
            "challenger_identity": self.challenger_identity.canonical_payload(),
            "comparison_id": self.comparison_id,
            "confidence_level": self.confidence_level,
            "direction": self.direction.value,
            "horizon_sessions": self.horizon_sessions,
            "score_id": self.score_id.value,
        }


def _lock_comparison_registry(
    specs: object,
    candidates: tuple[LockedBacktestCandidate, ...],
) -> tuple[LockedPairedComparison, ...]:
    if (
        type(specs) is not tuple
        or not specs
        or len(specs) > 100
        or any(type(row) is not PairedComparisonSpec for row in cast(tuple[object, ...], specs))
    ):
        raise _error("BACKTEST_COMPARISON_REGISTRY_INVALID", "comparison_registry")
    typed = cast(tuple[PairedComparisonSpec, ...], specs)
    by_key = {
        (row.horizon_sessions, row.model_family, row.evaluation_method): row for row in candidates
    }
    output: list[LockedPairedComparison] = []
    for spec in typed:
        candidate = by_key.get(
            (
                spec.horizon_sessions,
                spec.candidate_model_family,
                spec.candidate_evaluation_method,
            )
        )
        challenger = by_key.get(
            (
                spec.horizon_sessions,
                spec.challenger_model_family,
                spec.challenger_evaluation_method,
            )
        )
        if candidate is None or challenger is None or candidate == challenger:
            raise _error("BACKTEST_COMPARISON_REGISTRY_INVALID", "candidate_pair")
        output.append(
            LockedPairedComparison(
                comparison_id=spec.comparison_id,
                horizon_sessions=spec.horizon_sessions,
                confidence_level=spec.confidence_level,
                score_id=spec.score_id,
                candidate_identity=candidate,
                challenger_identity=challenger,
                direction=spec.direction,
            )
        )
    ordered = tuple(
        sorted(
            output,
            key=lambda row: (
                row.horizon_sessions,
                row.confidence_level,
                row.score_id.value,
                row.comparison_id,
                row.comparison_identity_id,
            ),
        )
    )
    semantic_rows = {
        (
            row.horizon_sessions,
            row.confidence_level,
            row.score_id,
            row.candidate_identity,
            row.challenger_identity,
            row.direction,
        )
        for row in ordered
    }
    if (
        len({row.comparison_id for row in ordered}) != len(ordered)
        or len({row.comparison_identity_id for row in ordered}) != len(ordered)
        or len(semantic_rows) != len(ordered)
    ):
        raise _error("BACKTEST_COMPARISON_REGISTRY_INVALID", "comparison_registry")
    return ordered


@dataclass(frozen=True, slots=True, init=False)
class BacktestProtocolLockSpec:
    """Complete D141 lock input; none of these fields may be added after opening."""

    candidate_descriptors: tuple[ModelDescriptor, ...]
    candidate_registry: tuple[LockedBacktestCandidate, ...]
    retail_portfolio_scope_id: str
    currency: str
    provider_id: str
    provider_policy_id: str
    forecast_mode: ForecastTimingMode
    numerical_execution_profile_id: str
    dependency_lock_id: str
    scoring_policy_id: str
    bootstrap_policy_ids: tuple[str, ...]
    multiplicity_policy_id: str
    regime_policy_id: str
    realization_policy_ids: tuple[str, ...]
    comparison_registry: tuple[LockedPairedComparison, ...]
    promotion_gate_policy_id: str
    promotion_minimum_observations: int
    promotion_target_observations: int
    accepted_limitation_codes: tuple[FailureCode, ...]
    allowed_outcomes: tuple[str, ...]

    def __init__(
        self,
        *,
        candidate_descriptors: object,
        retail_portfolio_scope_id: object,
        currency: object,
        provider_id: object,
        provider_policy_id: object,
        forecast_mode: object,
        numerical_execution_profile_id: object,
        dependency_lock_id: object,
        scoring_policy_id: object,
        bootstrap_policy_ids: object,
        multiplicity_policy_id: object,
        regime_policy_id: object,
        realization_policy_ids: object,
        comparison_registry: object,
        promotion_gate_policy_id: object = BACKTEST_PROMOTION_GATE_POLICY_ID,
        promotion_minimum_observations: object = BACKTEST_PROMOTION_MINIMUM_OBSERVATIONS,
        promotion_target_observations: object = BACKTEST_PROMOTION_TARGET_OBSERVATIONS,
        accepted_limitation_codes: object = (),
        allowed_outcomes: object = (
            "PROMOTED_BY_OWNER",
            "RETAINED_CHALLENGER",
            "REJECTED_BY_OWNER",
            "NO_PRIMARY_MODEL",
        ),
    ) -> None:
        descriptor_map = _descriptor_registry(candidate_descriptors)
        descriptors = tuple(descriptor_map[family] for family in sorted(descriptor_map, key=str))
        candidates = tuple(
            LockedBacktestCandidate(
                horizon_sessions=candidate.horizon_sessions,
                model_id=descriptor_map[candidate.model_family].model_id,
                model_family=candidate.model_family,
                model_configuration_id=descriptor_map[
                    candidate.model_family
                ].model_configuration_id,
                model_semantic_version=descriptor_map[
                    candidate.model_family
                ].model_semantic_version,
                evaluation_method=candidate.evaluation_method,
                role=candidate.role.value,
            )
            for candidate in release_one_candidate_registry()
        )
        if currency != "USD":
            raise _error("BACKTEST_PROTOCOL_LOCK_INPUT_INVALID", "currency")
        if type(forecast_mode) is not ForecastTimingMode:
            raise _error("BACKTEST_PROTOCOL_LOCK_INPUT_INVALID", "forecast_mode")
        if (
            type(bootstrap_policy_ids) is not tuple
            or not bootstrap_policy_ids
            or any(type(item) is not str for item in bootstrap_policy_ids)
            or type(realization_policy_ids) is not tuple
            or len(realization_policy_ids) != 2
            or any(type(item) is not str for item in realization_policy_ids)
            or type(accepted_limitation_codes) is not tuple
            or any(type(item) is not FailureCode for item in accepted_limitation_codes)
            or type(allowed_outcomes) is not tuple
            or not allowed_outcomes
            or any(type(item) is not str for item in allowed_outcomes)
        ):
            raise _error("BACKTEST_PROTOCOL_LOCK_INPUT_INVALID", "ordered_collections")
        expected_outcomes = {
            "PROMOTED_BY_OWNER",
            "RETAINED_CHALLENGER",
            "REJECTED_BY_OWNER",
            "NO_PRIMARY_MODEL",
        }
        if set(cast(tuple[str, ...], allowed_outcomes)) != expected_outcomes:
            raise _error("BACKTEST_PROTOCOL_LOCK_INPUT_INVALID", "allowed_outcomes")
        minimum = promotion_minimum_observations
        target = promotion_target_observations
        if (
            type(minimum) is not int
            or minimum != BACKTEST_PROMOTION_MINIMUM_OBSERVATIONS
            or type(target) is not int
            or target != BACKTEST_PROMOTION_TARGET_OBSERVATIONS
        ):
            raise _error("BACKTEST_PROTOCOL_LOCK_INPUT_INVALID", "promotion_sample_gates")
        object.__setattr__(self, "candidate_descriptors", descriptors)
        object.__setattr__(self, "candidate_registry", candidates)
        object.__setattr__(
            self,
            "comparison_registry",
            _lock_comparison_registry(comparison_registry, candidates),
        )
        object.__setattr__(
            self,
            "retail_portfolio_scope_id",
            _sha256_id(retail_portfolio_scope_id, field="retail_portfolio_scope_id"),
        )
        object.__setattr__(self, "currency", "USD")
        object.__setattr__(self, "provider_id", _identifier(provider_id, field="provider_id"))
        object.__setattr__(
            self,
            "provider_policy_id",
            _identifier(provider_policy_id, field="provider_policy_id"),
        )
        object.__setattr__(self, "forecast_mode", forecast_mode)
        for field, value in (
            ("numerical_execution_profile_id", numerical_execution_profile_id),
            ("dependency_lock_id", dependency_lock_id),
            ("scoring_policy_id", scoring_policy_id),
            ("multiplicity_policy_id", multiplicity_policy_id),
            ("regime_policy_id", regime_policy_id),
            ("promotion_gate_policy_id", promotion_gate_policy_id),
        ):
            object.__setattr__(self, field, _identifier(value, field=field))
        if self.multiplicity_policy_id != BACKTEST_MULTIPLICITY_POLICY_ID:
            raise _error("BACKTEST_PROTOCOL_LOCK_INPUT_INVALID", "multiplicity_policy_id")
        object.__setattr__(
            self,
            "bootstrap_policy_ids",
            tuple(
                sorted(
                    _identifier(item, field="bootstrap_policy_ids") for item in bootstrap_policy_ids
                )
            ),
        )
        object.__setattr__(
            self,
            "realization_policy_ids",
            tuple(
                sorted(
                    _identifier(item, field="realization_policy_ids")
                    for item in realization_policy_ids
                )
            ),
        )
        object.__setattr__(self, "promotion_minimum_observations", minimum)
        object.__setattr__(self, "promotion_target_observations", target)
        object.__setattr__(
            self,
            "accepted_limitation_codes",
            tuple(sorted(cast(tuple[FailureCode, ...], accepted_limitation_codes))),
        )
        object.__setattr__(self, "allowed_outcomes", tuple(sorted(allowed_outcomes)))

    def canonical_payload(self) -> dict[str, object]:
        return {
            "accepted_limitation_codes": [row.value for row in self.accepted_limitation_codes],
            "allowed_outcomes": list(self.allowed_outcomes),
            "bootstrap_policy_ids": list(self.bootstrap_policy_ids),
            "candidate_registry": [row.canonical_payload() for row in self.candidate_registry],
            "comparison_registry": [row.canonical_payload() for row in self.comparison_registry],
            "currency": self.currency,
            "dependency_lock_id": self.dependency_lock_id,
            "forecast_mode": self.forecast_mode.value,
            "multiplicity_policy_id": self.multiplicity_policy_id,
            "numerical_execution_profile_id": self.numerical_execution_profile_id,
            "promotion_gate_policy_id": self.promotion_gate_policy_id,
            "promotion_minimum_observations": self.promotion_minimum_observations,
            "promotion_target_observations": self.promotion_target_observations,
            "provider_id": self.provider_id,
            "provider_policy_id": self.provider_policy_id,
            "realization_policy_ids": list(self.realization_policy_ids),
            "regime_policy_id": self.regime_policy_id,
            "retail_portfolio_scope_id": self.retail_portfolio_scope_id,
            "scoring_policy_id": self.scoring_policy_id,
        }

    def comparison_by_id(self, comparison_id: object) -> LockedPairedComparison:
        checked = _identifier(comparison_id, field="comparison_id")
        matches = tuple(row for row in self.comparison_registry if row.comparison_id == checked)
        if len(matches) != 1:
            raise _error("BACKTEST_COMPARISON_NOT_LOCKED", "comparison_id")
        return matches[0]

    def comparison_family(
        self,
        *,
        horizon_sessions: object,
        confidence_level: object,
        score_id: object,
    ) -> tuple[LockedPairedComparison, ...]:
        if (
            type(horizon_sessions) is not int
            or horizon_sessions not in {1, 10}
            or type(confidence_level) is not float
            or type(score_id) is not BacktestScoreId
        ):
            raise _error("BACKTEST_COMPARISON_FAMILY_INVALID", "family_scope")
        family = tuple(
            row
            for row in self.comparison_registry
            if row.horizon_sessions == horizon_sessions
            and row.confidence_level == confidence_level
            and row.score_id is score_id
        )
        if not family:
            raise _error("BACKTEST_COMPARISON_FAMILY_NOT_LOCKED", "family_scope")
        return family


@dataclass(frozen=True, slots=True)
class BacktestProtocolDraft:
    """In-memory schedule draft; deliberately has no calculation or public payload."""

    start_date: date
    end_date: date
    portfolio_mode: PortfolioMode
    historical_mode: HistoricalMode
    history_origin: HistoryOrigin
    provider_vintage_domain_id: str
    semantic_root_seed: int
    origins: tuple[BacktestScheduleOrigin, ...]


@dataclass(frozen=True, slots=True)
class BacktestProtocolGraph:
    calculation: CalculationIdentity
    identity: BacktestProtocolIdentity
    start_date: date
    end_date: date
    portfolio_mode: PortfolioMode
    historical_mode: HistoricalMode
    history_origin: HistoryOrigin
    provider_vintage_domain_id: str
    semantic_root_seed: int
    lock_spec: BacktestProtocolLockSpec
    origins: tuple[BacktestScheduleOrigin, ...]
    schedule_rows: tuple[BacktestScheduleRow, ...]

    @property
    def start_target_date(self) -> date:
        return self.start_date

    @property
    def end_target_date(self) -> date:
        return self.end_date

    def rows_for_horizon(self, horizon_sessions: int) -> tuple[BacktestScheduleRow, ...]:
        if type(horizon_sessions) is not int or horizon_sessions not in {1, 10}:
            raise _error("BACKTEST_SCHEDULE_HORIZON_INVALID", "horizon_sessions")
        return tuple(
            row for row in self.schedule_rows if row.identity.horizon_sessions == horizon_sessions
        )


def _target_after(calendar: USEquitiesCalendar, origin: date, steps: int) -> date:
    target = calendar.session(origin)
    try:
        for _ in range(steps):
            target = calendar.next_session(target.session_date)
    except ValueError:
        raise _error("BACKTEST_SCHEDULE_TARGET_OUT_OF_RANGE", "target_session") from None
    return target.session_date


def draft_backtest_protocol(
    *,
    start_date: object,
    end_date: object,
    portfolio_mode: object,
    historical_mode: object,
    history_origin: object,
    provider_vintage_domain_id: object,
    semantic_root_seed: object,
) -> BacktestProtocolDraft:
    """Build the schedule without creating a publishable protocol identity."""

    start = _date(start_date, field="start_date")
    end = _date(end_date, field="end_date")
    if start > end:
        raise _error("BACKTEST_SCHEDULE_DATE_INVALID", "date_range")
    portfolio, history, origin_kind = _history_contract(
        portfolio_mode=portfolio_mode,
        historical_mode=historical_mode,
        history_origin=history_origin,
    )
    if type(semantic_root_seed) is not int or not 0 <= semantic_root_seed < 1 << 128:
        raise _error("BACKTEST_PROTOCOL_ROOT_SEED_INVALID", "semantic_root_seed")
    vintage_domain = _sha256_id(
        provider_vintage_domain_id,
        field="provider_vintage_domain_id",
    )
    calendar = USEquitiesCalendar()
    try:
        targets = calendar.sessions_in_range(start, end)
    except ValueError:
        raise _error("BACKTEST_SCHEDULE_DATE_INVALID", "date_range") from None
    origins: list[BacktestScheduleOrigin] = []
    for target in targets:
        try:
            previous = calendar.previous_session(target.session_date)
        except ValueError:
            continue
        ten_target = _target_after(calendar, previous.session_date, 10)
        origins.append(
            BacktestScheduleOrigin(
                expected_schedule_index=len(origins),
                forecast_origin_session=previous.session_date,
                forecast_information_cutoff_at=previous.close_at,
                first_target_open_at=target.open_at,
                one_session_target=target.session_date,
                ten_session_target=ten_target,
            )
        )
    if not origins:
        raise _error("BACKTEST_SCHEDULE_EMPTY", "date_range")
    return BacktestProtocolDraft(
        start_date=origins[0].one_session_target,
        end_date=origins[-1].one_session_target,
        portfolio_mode=portfolio,
        historical_mode=history,
        history_origin=origin_kind,
        provider_vintage_domain_id=vintage_domain,
        semantic_root_seed=semantic_root_seed,
        origins=tuple(origins),
    )


def lock_backtest_protocol(
    draft: object,
    lock_spec: object,
    *,
    locked_at: object,
    code_source_id: object,
    configuration_id: object,
) -> BacktestProtocolGraph:
    """Create the sole immutable D141 protocol/holdout commitment."""

    if type(draft) is not BacktestProtocolDraft:
        raise _error("BACKTEST_PROTOCOL_DRAFT_INVALID", "draft")
    if type(lock_spec) is not BacktestProtocolLockSpec:
        raise _error("BACKTEST_PROTOCOL_LOCK_INPUT_REQUIRED", "lock_spec")
    if (
        draft.historical_mode is HistoricalMode.RECONSTRUCTED_RESEARCH
        and lock_spec.forecast_mode is not ForecastTimingMode.HISTORICAL_REPLAY
    ):
        raise _error("BACKTEST_HISTORY_CONTRACT_INVALID", "forecast_mode")
    calendar = USEquitiesCalendar()
    parameters = {
        "backtest_contract_id": BACKTEST_CONTRACT_ID,
        "calibration_policy_id": BACKTEST_CALIBRATION_POLICY_ID,
        "calendar_id": calendar.calendar_id,
        "calendar_version": calendar.calendar_version,
        "end_target_date": draft.end_date,
        "failure_policy_id": BACKTEST_FAILURE_POLICY_ID,
        "fit_cache_policy_id": BACKTEST_FIT_CACHE_POLICY_ID,
        "historical_mode": draft.historical_mode.value,
        "history_origin": draft.history_origin.value,
        "holdout_state": "LOCKED",
        "lock_spec": lock_spec.canonical_payload(),
        "numerical_policy_id": BACKTEST_NUMERICAL_POLICY_ID,
        "origins": [row.canonical_payload() for row in draft.origins],
        "portfolio_mode": draft.portfolio_mode.value,
        "provider_vintage_domain_id": draft.provider_vintage_domain_id,
        "schedule_policy_id": BACKTEST_SCHEDULE_POLICY_ID,
        "semantic_root_seed": draft.semantic_root_seed,
        "start_target_date": draft.start_date,
        "supported_horizons": [1, 10],
    }
    calculation = CalculationIdentity(
        run_type=RunType.BACKTEST_PROTOCOL,
        as_of_timestamp=_instant(locked_at, field="locked_at"),
        calculation_parameters=parameters,
        code_source_id=code_source_id,
        configuration_id=configuration_id,
    )
    identity = BacktestProtocolIdentity(calculation.calculation_id)
    rows = tuple(
        BacktestScheduleRow(
            identity=ScheduleIdentity(
                protocol_calculation_id=calculation.calculation_id,
                horizon_sessions=horizon,
                expected_schedule_index=origin.expected_schedule_index,
            ),
            origin=origin,
            target_session=(
                origin.one_session_target if horizon == 1 else origin.ten_session_target
            ),
        )
        for origin in draft.origins
        for horizon in (1, 10)
    )
    return BacktestProtocolGraph(
        calculation=calculation,
        identity=identity,
        start_date=draft.start_date,
        end_date=draft.end_date,
        portfolio_mode=draft.portfolio_mode,
        historical_mode=draft.historical_mode,
        history_origin=draft.history_origin,
        provider_vintage_domain_id=draft.provider_vintage_domain_id,
        semantic_root_seed=draft.semantic_root_seed,
        lock_spec=lock_spec,
        origins=draft.origins,
        schedule_rows=rows,
    )


def build_backtest_protocol(
    *,
    start_date: object,
    end_date: object,
    portfolio_mode: object,
    historical_mode: object,
    history_origin: object,
    provider_vintage_domain_id: object,
    semantic_root_seed: object,
    lock_spec: object,
    locked_at: object,
    code_source_id: object,
    configuration_id: object,
) -> BacktestProtocolGraph:
    """Compose an in-memory draft and an explicit complete lock specification."""

    draft = draft_backtest_protocol(
        start_date=start_date,
        end_date=end_date,
        portfolio_mode=portfolio_mode,
        historical_mode=historical_mode,
        history_origin=history_origin,
        provider_vintage_domain_id=provider_vintage_domain_id,
        semantic_root_seed=semantic_root_seed,
    )
    return lock_backtest_protocol(
        draft,
        lock_spec,
        locked_at=locked_at,
        code_source_id=code_source_id,
        configuration_id=configuration_id,
    )


def _descriptor_registry(
    descriptors: object,
) -> Mapping[ModelFamily, ModelDescriptor]:
    if type(descriptors) is not tuple or any(
        type(row) is not ModelDescriptor for row in cast(tuple[object, ...], descriptors)
    ):
        raise _error("BACKTEST_CANDIDATE_DESCRIPTOR_INVALID", "descriptors")
    typed = cast(tuple[ModelDescriptor, ...], descriptors)
    output = {row.model_family: row for row in typed}
    if len(output) != len(typed) or set(output) != set(_EXPECTED_MODEL_VERSIONS):
        raise _error("BACKTEST_CANDIDATE_DESCRIPTOR_INVALID", "descriptors")
    for family, expected_version in _EXPECTED_MODEL_VERSIONS.items():
        descriptor = output[family]
        required_methods = {
            candidate.evaluation_method
            for candidate in release_one_candidate_registry()
            if candidate.model_family is family
        }
        capabilities = {
            capability.evaluation_method
            for capability in descriptor.supported_evaluation_capabilities
        }
        if (
            descriptor.model_semantic_version != expected_version
            or not required_methods <= capabilities
        ):
            raise _error("BACKTEST_CANDIDATE_DESCRIPTOR_INVALID", "descriptors")
    return output


@dataclass(frozen=True, slots=True, init=False)
class ForecastOriginLineage:
    """Exact cutoff-bounded snapshot/vintage inputs for one origin index."""

    expected_schedule_index: int
    timing: ForecastTimingTruth
    market_snapshot_id: str
    portfolio_snapshot_id: str
    return_snapshot_id: str
    provider_vintage_domain_id: str
    provider_vintage_available_at: datetime
    latest_observation_session: date
    ordered_risk_factor_ids: tuple[str, ...]
    historical_mode: HistoricalMode

    def __init__(
        self,
        *,
        protocol: BacktestProtocolGraph,
        expected_schedule_index: object,
        timing: object,
        market_snapshot_id: object,
        portfolio_snapshot_id: object,
        return_snapshot_id: object,
        provider_vintage_domain_id: object,
        provider_vintage_available_at: object,
        latest_observation_session: object,
        ordered_risk_factor_ids: object,
    ) -> None:
        if type(protocol) is not BacktestProtocolGraph:
            raise _error("BACKTEST_FORECAST_LINEAGE_INVALID", "protocol")
        if type(expected_schedule_index) is not int or not 0 <= expected_schedule_index < len(
            protocol.origins
        ):
            raise _error("BACKTEST_FORECAST_LINEAGE_INVALID", "expected_schedule_index")
        if type(timing) is not ForecastTimingTruth:
            raise _error("BACKTEST_FORECAST_LINEAGE_INVALID", "timing")
        origin = protocol.origins[expected_schedule_index]
        if timing.forecast_information_cutoff_at != origin.forecast_information_cutoff_at:
            raise _error("BACKTEST_FORECAST_LINEAGE_INVALID", "forecast_information_cutoff_at")
        if timing.mode is ForecastTimingMode.FORWARD_ISSUED and (
            timing.forecast_issued_at is None
            or timing.forecast_issued_at >= origin.first_target_open_at
        ):
            raise _error("BACKTEST_FORECAST_DEADLINE_MISSED", "forecast_issued_at")
        latest = _date(latest_observation_session, field="latest_observation_session")
        if latest > origin.forecast_origin_session:
            raise _error("BACKTEST_FORECAST_LOOKAHEAD_DETECTED", "latest_observation_session")
        available = _instant(
            provider_vintage_available_at,
            field="provider_vintage_available_at",
        )
        provided_domain = _sha256_id(
            provider_vintage_domain_id,
            field="provider_vintage_domain_id",
        )
        if provided_domain != protocol.provider_vintage_domain_id:
            raise _error("BACKTEST_FORECAST_VINTAGE_MISMATCH", "provider_vintage_domain_id")
        if protocol.historical_mode is HistoricalMode.STRICT_POINT_IN_TIME:
            if available > origin.forecast_information_cutoff_at:
                raise _error(
                    "BACKTEST_FORECAST_LOOKAHEAD_DETECTED", "provider_vintage_available_at"
                )
        elif protocol.history_origin is not HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION:
            raise _error("BACKTEST_FORECAST_VINTAGE_MISMATCH", "history_origin")
        if (
            type(ordered_risk_factor_ids) is not tuple
            or not ordered_risk_factor_ids
            or any(type(row) is not str or not row for row in ordered_risk_factor_ids)
        ):
            raise _error("BACKTEST_FORECAST_LINEAGE_INVALID", "ordered_risk_factor_ids")
        factors = cast(tuple[str, ...], ordered_risk_factor_ids)
        if len(set(factors)) != len(factors):
            raise _error("BACKTEST_FORECAST_LINEAGE_INVALID", "ordered_risk_factor_ids")
        object.__setattr__(self, "expected_schedule_index", expected_schedule_index)
        object.__setattr__(self, "timing", timing)
        object.__setattr__(
            self, "market_snapshot_id", _sha256_id(market_snapshot_id, field="market_snapshot_id")
        )
        object.__setattr__(
            self,
            "portfolio_snapshot_id",
            _sha256_id(portfolio_snapshot_id, field="portfolio_snapshot_id"),
        )
        object.__setattr__(
            self, "return_snapshot_id", _sha256_id(return_snapshot_id, field="return_snapshot_id")
        )
        object.__setattr__(self, "provider_vintage_domain_id", provided_domain)
        object.__setattr__(self, "provider_vintage_available_at", available)
        object.__setattr__(self, "latest_observation_session", latest)
        object.__setattr__(self, "ordered_risk_factor_ids", factors)
        object.__setattr__(self, "historical_mode", protocol.historical_mode)


@dataclass(frozen=True, slots=True)
class ForecastChildPlan:
    protocol: BacktestProtocolGraph
    schedule: BacktestScheduleRow
    descriptor: ModelDescriptor
    evaluation_method: EvaluationMethod
    lineage: ForecastOriginLineage
    identity: ForecastIdentity
    calculation: CalculationIdentity
    dependency_lock_id: str


def build_forecast_child_plans(
    protocol: object,
    descriptors: object,
    origin_lineages: object,
    *,
    numerical_execution_profile_id: object,
) -> tuple[ForecastChildPlan, ...]:
    """Create every expected child ID before any fit; isolated failures delete none."""

    if type(protocol) is not BacktestProtocolGraph:
        raise _error("BACKTEST_PROTOCOL_GRAPH_INVALID", "protocol")
    descriptor_map = _descriptor_registry(descriptors)
    locked_descriptor_map = {
        descriptor.model_family: descriptor
        for descriptor in protocol.lock_spec.candidate_descriptors
    }
    if descriptor_map != locked_descriptor_map:
        raise _error("BACKTEST_PROTOCOL_CANDIDATE_REGISTRY_MISMATCH", "descriptors")
    if type(origin_lineages) is not tuple or any(
        type(row) is not ForecastOriginLineage for row in cast(tuple[object, ...], origin_lineages)
    ):
        raise _error("BACKTEST_FORECAST_LINEAGE_INVALID", "origin_lineages")
    lineages = cast(tuple[ForecastOriginLineage, ...], origin_lineages)
    by_index = {row.expected_schedule_index: row for row in lineages}
    if len(by_index) != len(lineages) or set(by_index) != set(range(len(protocol.origins))):
        raise _error("BACKTEST_FORECAST_LINEAGE_INVALID", "origin_lineages")
    numerical_profile = _identifier(
        numerical_execution_profile_id,
        field="numerical_execution_profile_id",
    )
    if numerical_profile != protocol.lock_spec.numerical_execution_profile_id:
        raise _error(
            "BACKTEST_PROTOCOL_CANDIDATE_REGISTRY_MISMATCH",
            "numerical_execution_profile_id",
        )
    candidates = release_one_candidate_registry()
    output: list[ForecastChildPlan] = []
    for schedule in protocol.schedule_rows:
        lineage = by_index[schedule.identity.expected_schedule_index]
        for candidate in candidates:
            if candidate.horizon_sessions != schedule.identity.horizon_sessions:
                continue
            descriptor = descriptor_map[candidate.model_family]
            identity = ForecastIdentity(
                schedule=schedule.identity,
                model_id=descriptor.model_id,
                evaluation_method=candidate.evaluation_method,
            )
            calculation = CalculationIdentity(
                run_type=RunType.BACKTEST_FORECAST,
                as_of_timestamp=lineage.timing.forecast_information_cutoff_at,
                calculation_parameters={
                    "backtest_contract_id": BACKTEST_CONTRACT_ID,
                    "dependency_lock_id": protocol.lock_spec.dependency_lock_id,
                    "evaluation_method": candidate.evaluation_method.value,
                    "forecast_identity_id": identity.identity_id,
                    "forecast_origin_session": schedule.origin.forecast_origin_session,
                    "forecast_timing": lineage.timing.canonical_payload(),
                    "horizon_sessions": schedule.identity.horizon_sessions,
                    "model_id": descriptor.model_id,
                    "model_semantic_version": descriptor.model_semantic_version,
                    "numerical_execution_profile_id": numerical_profile,
                    "ordered_risk_factor_ids": list(lineage.ordered_risk_factor_ids),
                    "protocol_calculation_id": protocol.calculation.calculation_id,
                    "provider_vintage_available_at": lineage.provider_vintage_available_at,
                    "provider_vintage_domain_id": lineage.provider_vintage_domain_id,
                    "return_snapshot_id": lineage.return_snapshot_id,
                    "schedule_identity_id": schedule.identity.identity_id,
                    "target_session": schedule.target_session,
                },
                code_source_id=descriptor.code_source_id,
                configuration_id=descriptor.model_configuration_id,
                market_snapshot_id=lineage.market_snapshot_id,
                portfolio_snapshot_id=lineage.portfolio_snapshot_id,
            )
            output.append(
                ForecastChildPlan(
                    protocol=protocol,
                    schedule=schedule,
                    descriptor=descriptor,
                    evaluation_method=candidate.evaluation_method,
                    lineage=lineage,
                    identity=identity,
                    calculation=calculation,
                    dependency_lock_id=protocol.lock_spec.dependency_lock_id,
                )
            )
    return tuple(output)


@dataclass(frozen=True, slots=True, init=False)
class FitCacheKey:
    canonical_input_json: str
    cache_key_id: str

    def __init__(self, *, canonical_input_json: object, cache_key_id: object) -> None:
        if type(canonical_input_json) is not str:
            raise _error("BACKTEST_FIT_CACHE_KEY_INVALID", "canonical_input_json")
        try:
            payload = json.loads(canonical_input_json)
        except json.JSONDecodeError:
            raise _error("BACKTEST_FIT_CACHE_KEY_INVALID", "canonical_input_json") from None
        if (
            type(payload) is not dict
            or canonical_json(payload) != canonical_input_json
            or canonical_sha256_id(payload) != cache_key_id
        ):
            raise _error("BACKTEST_FIT_CACHE_KEY_INVALID", "cache_key_id")
        object.__setattr__(self, "canonical_input_json", canonical_input_json)
        object.__setattr__(self, "cache_key_id", cache_key_id)

    def canonical_payload(self) -> dict[str, object]:
        return cast(dict[str, object], json.loads(self.canonical_input_json))


@dataclass(frozen=True, slots=True)
class PlannedForecastFit:
    child: ForecastChildPlan
    request: ModelFitRequest
    cache_key: FitCacheKey


def bind_every_session_fit_request(
    child: object,
    request: object,
    *,
    dependency_lock_id: object,
) -> PlannedForecastFit:
    """Validate one exact per-origin request and derive its no-stale cache key."""

    if type(child) is not ForecastChildPlan or type(request) is not ModelFitRequest:
        raise _error("BACKTEST_FIT_REQUEST_INVALID", "child_request")
    supplied_dependency_lock = _identifier(dependency_lock_id, field="dependency_lock_id")
    child_parameters = json.loads(child.calculation.calculation_parameters_json)
    if (
        child.protocol.lock_spec.dependency_lock_id != child.dependency_lock_id
        or child.schedule.identity.protocol_calculation_id
        != child.protocol.calculation.calculation_id
        or child_parameters.get("dependency_lock_id") != child.dependency_lock_id
        or supplied_dependency_lock != child.dependency_lock_id
    ):
        raise _error("BACKTEST_FIT_DEPENDENCY_LOCK_MISMATCH", "dependency_lock_id")
    try:
        validate_fit_request(child.descriptor, request)
    except ValueError:
        raise _error("BACKTEST_FIT_REQUEST_INVALID", "request") from None
    if (
        request.child_calculation_id != child.calculation.calculation_id
        or request.forecast_as_of != child.lineage.timing.forecast_information_cutoff_at
        or request.forecast_session != child.schedule.origin.forecast_origin_session
        or request.return_snapshot_id != child.lineage.return_snapshot_id
        or request.source_market_snapshot_id != child.lineage.market_snapshot_id
        or request.historical_mode is not child.lineage.historical_mode
        or request.ordered_risk_factor_ids != child.lineage.ordered_risk_factor_ids
        or request.selected_return_dates[-1] != child.lineage.latest_observation_session
    ):
        raise _error("BACKTEST_FIT_REQUEST_LINEAGE_MISMATCH", "request")
    payload = {
        "cache_policy_id": BACKTEST_FIT_CACHE_POLICY_ID,
        "code_source_id": request.code_source_id,
        "data_quality_policy_id": request.data_quality_policy_id,
        "dependency_lock_id": supplied_dependency_lock,
        "estimation_window_policy_id": request.estimation_window_policy_id,
        "evaluation_method": child.evaluation_method.value,
        "forecast_as_of": request.forecast_as_of,
        "historical_mode": request.historical_mode.value,
        "model_configuration_id": request.model_configuration_id,
        "model_id": child.descriptor.model_id,
        "model_semantic_version": child.descriptor.model_semantic_version,
        "numerical_execution_profile_id": request.numerical_execution_profile_id,
        "ordered_risk_factor_ids": list(request.ordered_risk_factor_ids),
        "ordered_source_schedule_indices": (
            None
            if request.ordered_source_schedule_indices is None
            else list(request.ordered_source_schedule_indices)
        ),
        "provider_vintage_domain_id": child.lineage.provider_vintage_domain_id,
        "return_snapshot_id": request.return_snapshot_id,
        "selected_return_dates": list(request.selected_return_dates),
        "source_hashes": list(request.source_hashes),
        "source_market_snapshot_id": request.source_market_snapshot_id,
    }
    canonical = canonical_json(payload)
    return PlannedForecastFit(
        child=child,
        request=request,
        cache_key=FitCacheKey(
            canonical_input_json=canonical, cache_key_id=canonical_sha256_id(payload)
        ),
    )


@dataclass(frozen=True, slots=True, init=False)
class FitCacheEntry:
    cache_key_id: str
    fitted_model_id: str
    producing_calculation_id: str
    producing_attempt_id: str
    package_checksum_manifest_hash: str

    def __init__(
        self,
        *,
        cache_key_id: object,
        fitted_model_id: object,
        producing_reference: object,
    ) -> None:
        checked_key = _sha256_id(cache_key_id, field="cache_key_id")
        if type(fitted_model_id) is not str or _FITTED_MODEL_ID.fullmatch(fitted_model_id) is None:
            raise _error("BACKTEST_FIT_CACHE_ENTRY_INVALID", "fitted_model_id")
        if (
            type(producing_reference) is not ExactSealedPackageReference
            or producing_reference.attempt_status
            not in {AttemptStatus.COMPLETED, AttemptStatus.COMPLETED_WITH_WARNINGS}
            or producing_reference.run_type is not RunType.BACKTEST_FORECAST
            or ("backtest-forecast", "2.0") not in producing_reference.schema_catalog
        ):
            raise _error("BACKTEST_FIT_CACHE_ENTRY_INVALID", "producing_reference")
        object.__setattr__(self, "cache_key_id", checked_key)
        object.__setattr__(self, "fitted_model_id", fitted_model_id)
        object.__setattr__(
            self,
            "producing_calculation_id",
            producing_reference.calculation_id,
        )
        object.__setattr__(self, "producing_attempt_id", producing_reference.attempt_id)
        object.__setattr__(
            self,
            "package_checksum_manifest_hash",
            producing_reference.checksum_manifest_hash,
        )


def select_exact_fit_cache_entry(
    expected_key: object,
    candidate: object = None,
) -> FitCacheEntry | None:
    """Return only one explicitly supplied byte-validated exact cache hit."""

    if type(expected_key) is not FitCacheKey:
        raise _error("BACKTEST_FIT_CACHE_KEY_INVALID", "expected_key")
    if candidate is None:
        return None
    if type(candidate) is not FitCacheEntry or candidate.cache_key_id != expected_key.cache_key_id:
        raise _error("BACKTEST_FIT_CACHE_IDENTITY_MISMATCH", "candidate")
    return candidate


class ChildExecutionAction(StrEnum):
    START = "START"
    REUSE_SEALED = "REUSE_SEALED"
    RETRY = "RETRY"


@dataclass(frozen=True, slots=True)
class ChildExecutionDecision:
    action: ChildExecutionAction
    attempt: AttemptRecord | None
    reused_attempt_id: str | None


def plan_forecast_child_execution(
    expected_child: object,
    existing_reference: object,
    *,
    new_attempt_id: object,
    created_at: object,
) -> ChildExecutionDecision:
    """Reuse only a valid exact seal; terminal non-success receives a new attempt."""

    if type(expected_child) is not ForecastChildPlan:
        raise _error("BACKTEST_CHILD_PLAN_INVALID", "expected_child")
    if existing_reference is None:
        return ChildExecutionDecision(
            action=ChildExecutionAction.START,
            attempt=AttemptRecord.create(
                expected_child.calculation.calculation_id,
                new_attempt_id,
                created_at,
            ),
            reused_attempt_id=None,
        )
    if type(existing_reference) is not ExactSealedPackageReference:
        raise _error("BACKTEST_CHILD_SEAL_INVALID", "existing_reference")
    reference = existing_reference
    if (
        reference.run_type is not RunType.BACKTEST_FORECAST
        or reference.calculation_id != expected_child.calculation.calculation_id
        or reference.protocol_calculation_id
        != expected_child.identity.schedule.protocol_calculation_id
        or reference.domain_identity_id != expected_child.identity.identity_id
    ):
        raise _error("BACKTEST_CHILD_IDENTITY_MISMATCH", "existing_reference")
    if reference.attempt_status in {
        AttemptStatus.COMPLETED,
        AttemptStatus.COMPLETED_WITH_WARNINGS,
    }:
        if ("backtest-forecast", "2.0") not in reference.schema_catalog:
            raise _error("BACKTEST_CHILD_SEAL_INVALID", "schema_catalog")
        return ChildExecutionDecision(
            action=ChildExecutionAction.REUSE_SEALED,
            attempt=None,
            reused_attempt_id=reference.attempt_id,
        )
    if reference.attempt_status not in {
        AttemptStatus.FAILED,
        AttemptStatus.CANCELLED,
        AttemptStatus.PARTIAL,
    }:
        raise _error("BACKTEST_CHILD_SEAL_INVALID", "attempt_status")
    return ChildExecutionDecision(
        action=ChildExecutionAction.RETRY,
        attempt=AttemptRecord.create(
            expected_child.calculation.calculation_id,
            new_attempt_id,
            created_at,
        ),
        reused_attempt_id=reference.attempt_id,
    )


__all__ = [
    "BACKTEST_CALIBRATION_POLICY_ID",
    "BACKTEST_FAILURE_POLICY_ID",
    "BACKTEST_FIT_CACHE_POLICY_ID",
    "BACKTEST_MULTIPLICITY_POLICY_ID",
    "BACKTEST_NUMERICAL_POLICY_ID",
    "BACKTEST_PROMOTION_GATE_POLICY_ID",
    "BACKTEST_PROMOTION_MINIMUM_OBSERVATIONS",
    "BACKTEST_PROMOTION_TARGET_OBSERVATIONS",
    "BACKTEST_SCHEDULE_POLICY_ID",
    "BacktestProtocolDraft",
    "BacktestProtocolError",
    "BacktestProtocolGraph",
    "BacktestProtocolLockSpec",
    "BacktestScheduleOrigin",
    "BacktestScheduleRow",
    "ChildExecutionAction",
    "ChildExecutionDecision",
    "FitCacheEntry",
    "FitCacheKey",
    "ForecastChildPlan",
    "ForecastOriginLineage",
    "LockedBacktestCandidate",
    "LockedPairedComparison",
    "PairedComparisonSpec",
    "PlannedForecastFit",
    "bind_every_session_fit_request",
    "build_backtest_protocol",
    "build_forecast_child_plans",
    "draft_backtest_protocol",
    "lock_backtest_protocol",
    "plan_forecast_child_execution",
    "select_exact_fit_cache_entry",
]
