"""Pure D137 one-session backtest evaluation and statistical evidence.

The module consumes already joined, included one-session forecast/realization values.
It never values a portfolio, repairs a missing row, reads a provider, writes an artifact,
or selects/promotes a model.  Missing expected indices remain explicit in
``OneSessionSeries`` and prevent primary inference.
"""

from __future__ import annotations

import math
import re
import struct
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import StrEnum
from hashlib import sha256
from statistics import median
from typing import Final, Literal, cast

from scipy.stats import beta, chi2  # type: ignore[import-untyped]

from equity_risk_engine.backtesting.contracts import (
    BacktestScoreId,
    ObservationIdentity,
    PairedComparisonDirection,
)
from equity_risk_engine.backtesting.protocol import (
    BacktestProtocolGraph,
    LockedPairedComparison,
)
from equity_risk_engine.backtesting.random_draws import (
    LITTLE_ENDIAN_ARRAY_CHECKSUM_ID,
    BacktestDrawEvidence,
    BacktestStreamManifest,
    BacktestStreamManifestBuilder,
    RandomDraw,
    checksum_float64_values,
    draw_bernoulli_null,
    draw_boundary_uniform,
    draw_conditional_permutation,
    draw_stationary_indices,
)
from equity_risk_engine.backtesting.streams import (
    FINITE_LR_REPLICATION_LADDER,
    SCORE_REPLICATION_LADDER,
    BacktestSemanticStreamKey,
    BacktestStreamPurpose,
)
from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_SUPPORT_START,
    USEquitiesCalendar,
    canonical_instant,
    to_utc_instant,
)
from equity_risk_engine.domain.vocabulary import (
    FailureCode,
    FindingCode,
    ResultAvailability,
)
from equity_risk_engine.models.contracts import EvaluationMethod

ONE_SESSION_STATISTICS_POLICY_ID: Final = "ONE_SESSION_BACKTEST_STATISTICS_V1"
PREDICTIVE_MASS_TOLERANCE: Final = 1e-12
STATIONARY_BOOTSTRAP_POLICY_ID: Final = "STATIONARY_BOOTSTRAP_V1"
FINITE_BERNOULLI_POLICY_ID: Final = "BERNOULLI_PARAMETRIC_BOOTSTRAP_V1"
CONDITIONAL_PERMUTATION_POLICY_ID: Final = "CONDITIONAL_INDEPENDENCE_PERMUTATION_V1"
HOLM_POLICY_ID: Final = "HOLM_FWER_5_PERCENT_BACKTEST_SCORE_FAMILY_V1"
SPY_REGIME_POLICY_ID: Final = "BROAD_US_EQUITY_BENCHMARK_VOLATILITY_REGIMES_V1"
SPY_SECURITY_ID: Final = "BBG000BDTBL9"
SPY_TIINGO_SYMBOL: Final = "SPY"
SPY_BENCHMARK_POLICY_ID: Final = "BROAD_US_EQUITY_BENCHMARK_V1"
MINIMUM_INFERENCE_OBSERVATIONS: Final = 250
PROMOTION_SAMPLE_OBSERVATIONS: Final = 1_000
REGIME_CALIBRATION_OBSERVATIONS: Final = 750
REGIME_VOLATILITY_WINDOW: Final = 60
ROLLING_WINDOWS: Final = (60, 250)

_SHA256_ID: Final = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)

_TIE = FindingCode("BACKTEST_QUANTILE_BOUNDARY_TIE")
_BOUNDARY_LIMITATION = FindingCode("BOUNDARY_RANDOMIZATION_MATERIAL_LIMITATION")
_LOW_EXPECTED_COUNT = FindingCode("LOW_EXPECTED_EXCEPTION_COUNT")
_TRANSITION_BOUNDARY = FindingCode("TRANSITION_MLE_BOUNDARY")
_LOW_TRANSITION_INFORMATION = FindingCode("LOW_TRANSITION_INFORMATION")
_INSUFFICIENT_SAMPLE = FindingCode("NOT_APPLICABLE_INSUFFICIENT_INFERENCE_SAMPLE")
_NONCONSECUTIVE_SAMPLE = FindingCode("NOT_APPLICABLE_NONCONSECUTIVE_SAMPLE")
_NO_STATE_VARIATION = FindingCode("NOT_APPLICABLE_NO_EXCEPTION_STATE_VARIATION")
_INSUFFICIENT_ADJACENCY = FindingCode("NOT_APPLICABLE_INSUFFICIENT_ADJACENCY")
_NONPOSITIVE_ES = FindingCode("NOT_APPLICABLE_NONPOSITIVE_ES")
_NO_TAIL_WEIGHT = FindingCode("NOT_APPLICABLE_NO_TAIL_WEIGHT")
_ES_LEVEL_NOT_APPLICABLE = FindingCode("NOT_APPLICABLE_NO_ES_AT_CONFIDENCE_LEVEL")
_NO_EXCEPTIONS = FindingCode("NOT_APPLICABLE_NO_MODEL_EXCEPTIONS")
_NO_DURATIONS = FindingCode("NOT_APPLICABLE_INSUFFICIENT_EXCEPTION_DURATIONS")
_NO_COMMON_SCORE = FindingCode("NOT_APPLICABLE_NO_COMMON_SCORE_OBSERVATIONS")
_INCOMPLETE_WINDOW = FindingCode("INCOMPLETE_WINDOW")
_REGIME_DATA_UNAVAILABLE = FindingCode("REGIME_REFERENCE_DATA_UNAVAILABLE")
_REGIME_DESCRIPTIVE = FindingCode("REGIME_CELL_DESCRIPTIVE_ONLY")


class BacktestStatisticError(ValueError):
    """Stable fail-closed one-session calculation error."""

    __slots__ = ("code", "field")

    def __init__(self, code: str, *, field: str) -> None:
        self.code = FailureCode(code)
        self.field = field
        super().__init__(f"{self.code}: invalid {field}")


def _error(code: str, field: str) -> BacktestStatisticError:
    return BacktestStatisticError(code, field=field)


def _finite(value: object, *, field: str) -> float:
    if type(value) is not float or not math.isfinite(value):
        raise _error("BACKTEST_STATISTIC_VALUE_INVALID", field)
    return value


def _positive_zero(value: float) -> float:
    return 0.0 if value == 0.0 else value


def _findings(*groups: tuple[FindingCode, ...]) -> tuple[FindingCode, ...]:
    by_value = {finding.value: finding for group in groups for finding in group}
    return tuple(by_value[key] for key in sorted(by_value))


class ScreenClassification(StrEnum):
    RED_STATISTICAL_SCREEN = "RED_STATISTICAL_SCREEN"
    AMBER_STATISTICAL_SCREEN = "AMBER_STATISTICAL_SCREEN"
    NO_REJECTION_AT_5_PERCENT = "NO_REJECTION_AT_5_PERCENT"
    INSUFFICIENT_OR_SENSITIVE = "INSUFFICIENT_OR_SENSITIVE"
    MONTE_CARLO_SCREEN_UNCERTAIN = "MONTE_CARLO_SCREEN_UNCERTAIN"


class OneSessionEvidenceClass(StrEnum):
    DESCRIPTIVE_ONLY = "DESCRIPTIVE_ONLY"
    RESEARCH_INFERENCE_LIMITED_POWER = "RESEARCH_INFERENCE_LIMITED_POWER"
    PROMOTION_SAMPLE_ELIGIBLE = "PROMOTION_SAMPLE_ELIGIBLE"


class CalibrationEvidenceInterpretation(StrEnum):
    NOT_ENOUGH_EVIDENCE = "NOT_ENOUGH_EVIDENCE"
    NO_EVIDENCE_OF_MISCALIBRATION = "NO_EVIDENCE_OF_MISCALIBRATION"
    WATCH = "WATCH"
    CONCERN = "CONCERN"


class VolatilityRegime(StrEnum):
    LOW_VOLATILITY = "LOW_VOLATILITY"
    NORMAL_VOLATILITY = "NORMAL_VOLATILITY"
    HIGH_VOLATILITY = "HIGH_VOLATILITY"


ScoreId = BacktestScoreId


class BootstrapBlockRole(StrEnum):
    HALF = "HALF"
    DEFAULT = "DEFAULT"
    DOUBLE = "DOUBLE"


@dataclass(frozen=True, slots=True)
class ClopperPearsonInterval:
    confidence_level: float
    lower: float
    upper: float


@dataclass(frozen=True, slots=True)
class PercentileInterval:
    """A deterministic empirical inverse-CDF interval."""

    confidence_level: float
    lower: float
    upper: float


def clopper_pearson_interval(
    success_count: int,
    trial_count: int,
    *,
    confidence_level: float,
) -> ClopperPearsonInterval:
    """Return the exact two-sided binomial interval, including zero/all endpoints."""

    if (
        type(trial_count) is not int
        or trial_count <= 0
        or type(success_count) is not int
        or not 0 <= success_count <= trial_count
        or type(confidence_level) is not float
        or not math.isfinite(confidence_level)
        or not 0.0 < confidence_level < 1.0
    ):
        raise _error("BACKTEST_CLOPPER_PEARSON_INPUT_INVALID", "counts_or_level")
    alpha = 1.0 - confidence_level
    lower = (
        0.0
        if success_count == 0
        else float(beta.ppf(alpha / 2.0, success_count, trial_count - success_count + 1))
    )
    upper = (
        1.0
        if success_count == trial_count
        else float(beta.ppf(1.0 - alpha / 2.0, success_count + 1, trial_count - success_count))
    )
    if not math.isfinite(lower) or not math.isfinite(upper) or not 0.0 <= lower <= upper <= 1.0:
        raise _error("BACKTEST_CLOPPER_PEARSON_NUMERICAL_INVALID", "interval")
    return ClopperPearsonInterval(confidence_level, lower, upper)


@dataclass(frozen=True, slots=True)
class OneSessionRowInput:
    identity: ObservationIdentity
    target_session: date
    scoring_pnl: float
    raw_var: float
    public_var: float
    predictive_mass_above: float
    predictive_mass_at: float
    predictive_boundary_weight: float | None
    raw_es: float | None = None
    public_es: float | None = None


@dataclass(frozen=True, slots=True)
class OneSessionRowMetrics:
    source: OneSessionRowInput
    realized_loss: float
    model_exception: bool
    inclusive_exception: bool
    public_limit_breach: bool
    boundary_uniform: float | None
    boundary_stream_manifest_id: str | None
    boundary_draw_evidence: BacktestDrawEvidence | None
    coverage_exception: bool
    excess_loss: float
    loss_to_var_ratio: float | None
    quantile_score: float
    fz0_score: float | None
    boundary_tail_weight: float | None
    z2_term: float | None
    es_reason_code: FindingCode | None
    finding_codes: tuple[FindingCode, ...]

    @property
    def expected_schedule_index(self) -> int:
        return self.source.identity.forecast.schedule.expected_schedule_index


def _validate_row(row: OneSessionRowInput) -> tuple[float, float, float, float, float, float]:
    if type(row.identity) is not ObservationIdentity:
        raise _error("BACKTEST_ONE_SESSION_INPUT_INVALID", "identity")
    if row.identity.forecast.schedule.horizon_sessions != 1:
        raise _error("BACKTEST_ONE_SESSION_INPUT_INVALID", "horizon_sessions")
    if isinstance(row.target_session, datetime) or not isinstance(row.target_session, date):
        raise _error("BACKTEST_ONE_SESSION_INPUT_INVALID", "target_session")
    pnl = _finite(row.scoring_pnl, field="scoring_pnl")
    raw_var = _finite(row.raw_var, field="raw_var")
    public_var = _finite(row.public_var, field="public_var")
    mass_above = _finite(row.predictive_mass_above, field="predictive_mass_above")
    mass_at = _finite(row.predictive_mass_at, field="predictive_mass_at")
    expected_public = max(0.0, raw_var)
    if public_var != expected_public:
        raise _error("BACKTEST_PUBLIC_VAR_MISMATCH", "public_var")
    p = 1.0 - row.identity.confidence_level
    if (
        not 0.0 <= mass_above <= 1.0
        or not 0.0 <= mass_at <= 1.0
        or mass_above + mass_at > 1.0 + PREDICTIVE_MASS_TOLERANCE
        or mass_above > p + PREDICTIVE_MASS_TOLERANCE
        or p > mass_above + mass_at + PREDICTIVE_MASS_TOLERANCE
    ):
        raise _error("BACKTEST_PREDICTIVE_MASS_INVALID", "predictive_mass")
    if mass_at == 0.0:
        if row.predictive_boundary_weight is not None:
            raise _error("BACKTEST_PREDICTIVE_MASS_INVALID", "predictive_boundary_weight")
    else:
        weight = _finite(row.predictive_boundary_weight, field="predictive_boundary_weight")
        expected_weight = (p - mass_above) / mass_at
        if not 0.0 <= weight <= 1.0 or abs(weight - expected_weight) > PREDICTIVE_MASS_TOLERANCE:
            raise _error("BACKTEST_PREDICTIVE_MASS_INVALID", "predictive_boundary_weight")
    return pnl, raw_var, public_var, mass_above, mass_at, p


def evaluate_one_session_row(
    row: OneSessionRowInput,
    *,
    root_seed: int,
) -> OneSessionRowMetrics:
    """Calculate exact D137 row flags, scores, and boundary-stream evidence."""

    if type(row) is not OneSessionRowInput:
        raise _error("BACKTEST_ONE_SESSION_INPUT_INVALID", "row")
    pnl, raw_var, public_var, _mass_above, mass_at, p = _validate_row(row)
    loss = _positive_zero(-pnl)
    model_exception = loss > raw_var
    inclusive_exception = loss >= raw_var
    tie = loss == raw_var
    findings: tuple[FindingCode, ...] = (_TIE,) if tie else ()

    uniform: float | None = None
    boundary_evidence: BacktestDrawEvidence | None = None
    boundary_manifest_id: str | None = None
    boundary_tail_weight: float | None
    if mass_at > 0.0:
        key = BacktestSemanticStreamKey(
            protocol_calculation_id=row.identity.forecast.schedule.protocol_calculation_id,
            horizon_sessions=1,
            expected_schedule_index_or_slice=row.identity.forecast.schedule.expected_schedule_index,
            model_id=row.identity.forecast.model_id,
            evaluation_method=row.identity.forecast.evaluation_method,
            confidence_level=row.identity.confidence_level,
            statistic_id="VAR_BOUNDARY_RANDOMIZATION_V1",
            block_length=None,
            segment_index=None,
            replication_index=None,
            purpose=BacktestStreamPurpose.BOUNDARY_RANDOMIZATION,
            paired_scope_id=None,
        )
        draw = draw_boundary_uniform(key=key, root_seed=root_seed)
        uniform = draw.value
        boundary_evidence = draw.evidence
        boundary_manifest_id = draw.evidence.stream_identity_id
        weight = cast(float, row.predictive_boundary_weight)
        coverage_exception = model_exception or (tie and uniform < weight)
        boundary_tail_weight = float(model_exception) + weight * float(tie)
    else:
        coverage_exception = model_exception
        boundary_tail_weight = float(model_exception)

    excess_loss = _positive_zero(max(0.0, loss - raw_var))
    loss_to_var_ratio = _positive_zero(loss / raw_var) if raw_var > 0.0 else None
    quantile_score = _positive_zero((float(model_exception) - p) * (loss - raw_var))
    if not math.isfinite(quantile_score):
        raise _error("BACKTEST_STATISTIC_NUMERICAL_INVALID", "quantile_score")

    fz0: float | None = None
    z2_term: float | None = None
    es_reason: FindingCode | None = None
    if row.identity.confidence_level == 0.95:
        if row.raw_es is not None or row.public_es is not None:
            raise _error("BACKTEST_FORECAST_RISK_INVALID", "es_95")
        boundary_tail_weight = None
    else:
        if row.raw_es is None or row.public_es is None:
            raise _error("BACKTEST_FORECAST_RISK_INVALID", "raw_es")
        raw_es = _finite(row.raw_es, field="raw_es")
        public_es = _finite(row.public_es, field="public_es")
        if public_es != max(0.0, raw_es) or raw_es < raw_var:
            raise _error("BACKTEST_FORECAST_RISK_INVALID", "raw_es")
        if raw_es <= 0.0:
            es_reason = _NONPOSITIVE_ES
        else:
            fz0 = (
                float(model_exception) * (loss - raw_var) / (p * raw_es)
                + raw_var / raw_es
                + math.log(raw_es)
                - 1.0
            )
            z2_term = 1.0 - boundary_tail_weight * loss / (p * raw_es)
            if not math.isfinite(fz0) or not math.isfinite(z2_term):
                raise _error("BACKTEST_STATISTIC_NUMERICAL_INVALID", "es_score")
            fz0 = _positive_zero(fz0)
            z2_term = _positive_zero(z2_term)
    return OneSessionRowMetrics(
        source=row,
        realized_loss=loss,
        model_exception=model_exception,
        inclusive_exception=inclusive_exception,
        public_limit_breach=loss > public_var,
        boundary_uniform=uniform,
        boundary_stream_manifest_id=boundary_manifest_id,
        boundary_draw_evidence=boundary_evidence,
        coverage_exception=coverage_exception,
        excess_loss=excess_loss,
        loss_to_var_ratio=loss_to_var_ratio,
        quantile_score=quantile_score,
        fz0_score=fz0,
        boundary_tail_weight=boundary_tail_weight,
        z2_term=z2_term,
        es_reason_code=es_reason,
        finding_codes=findings,
    )


@dataclass(frozen=True, slots=True)
class OneSessionSeries:
    """One model/level slice over a complete expected schedule."""

    expected_schedule_indices: tuple[int, ...]
    rows: tuple[OneSessionRowMetrics, ...]

    def __post_init__(self) -> None:
        expected = self.expected_schedule_indices
        if (
            type(expected) is not tuple
            or not expected
            or any(type(index) is not int or index < 0 for index in expected)
            or any(right != left + 1 for left, right in zip(expected, expected[1:], strict=False))
            or type(self.rows) is not tuple
            or not self.rows
            or any(type(row) is not OneSessionRowMetrics for row in self.rows)
        ):
            raise _error("BACKTEST_ONE_SESSION_SERIES_INVALID", "series")
        indices = tuple(row.expected_schedule_index for row in self.rows)
        if indices != tuple(sorted(indices)) or len(set(indices)) != len(indices):
            raise _error("BACKTEST_ONE_SESSION_SERIES_INVALID", "rows")
        if not set(indices) <= set(expected):
            raise _error("BACKTEST_ONE_SESSION_SERIES_INVALID", "expected_schedule_indices")
        first = self.rows[0].source.identity
        scope = (
            first.forecast.schedule.protocol_calculation_id,
            first.forecast.model_id,
            first.forecast.evaluation_method,
            first.confidence_level,
        )
        if any(
            (
                row.source.identity.forecast.schedule.protocol_calculation_id,
                row.source.identity.forecast.model_id,
                row.source.identity.forecast.evaluation_method,
                row.source.identity.confidence_level,
            )
            != scope
            for row in self.rows
        ):
            raise _error("BACKTEST_ONE_SESSION_SERIES_INVALID", "observation_scope")

    @property
    def is_complete_consecutive(self) -> bool:
        return tuple(row.expected_schedule_index for row in self.rows) == (
            self.expected_schedule_indices
        )

    @property
    def observation_count(self) -> int:
        return len(self.rows)

    @property
    def protocol_calculation_id(self) -> str:
        return self.rows[0].source.identity.forecast.schedule.protocol_calculation_id

    @property
    def model_id(self) -> str:
        return self.rows[0].source.identity.forecast.model_id

    @property
    def evaluation_method(self) -> EvaluationMethod:
        return self.rows[0].source.identity.forecast.evaluation_method

    @property
    def confidence_level(self) -> float:
        return self.rows[0].source.identity.confidence_level


@dataclass(frozen=True, slots=True)
class TransitionCounts:
    n00: int
    n01: int
    n10: int
    n11: int

    @property
    def adjacent_count(self) -> int:
        return self.n00 + self.n01 + self.n10 + self.n11


def transition_counts(
    indicators: tuple[bool, ...], expected_schedule_indices: tuple[int, ...]
) -> TransitionCounts:
    """Count only transitions whose valid schedule slots are exactly adjacent."""

    if (
        type(indicators) is not tuple
        or type(expected_schedule_indices) is not tuple
        or len(indicators) != len(expected_schedule_indices)
        or any(type(value) is not bool for value in indicators)
        or any(type(index) is not int or index < 0 for index in expected_schedule_indices)
        or tuple(sorted(expected_schedule_indices)) != expected_schedule_indices
        or len(set(expected_schedule_indices)) != len(expected_schedule_indices)
    ):
        raise _error("BACKTEST_TRANSITION_INPUT_INVALID", "sequence")
    counts = [[0, 0], [0, 0]]
    for left, right, left_index, right_index in zip(
        indicators,
        indicators[1:],
        expected_schedule_indices,
        expected_schedule_indices[1:],
        strict=False,
    ):
        if right_index == left_index + 1:
            counts[int(left)][int(right)] += 1
    return TransitionCounts(counts[0][0], counts[0][1], counts[1][0], counts[1][1])


def _xlog(count: int, probability: float | None) -> float:
    if count == 0:
        return 0.0
    if probability is None or not 0.0 < probability <= 1.0:
        raise _error("BACKTEST_LIKELIHOOD_PROBABILITY_INVALID", "probability")
    return count * math.log(probability)


def _bernoulli_log_likelihood(probability: float, exception_count: int, count: int) -> float:
    return _xlog(exception_count, probability) + _xlog(count - exception_count, 1.0 - probability)


def _safe_lr(unrestricted: float, restricted: float) -> float:
    raw = 2.0 * (unrestricted - restricted)
    error_bound = 64.0 * math.ulp(1.0) * max(1.0, abs(unrestricted), abs(restricted))
    if raw < -error_bound or not math.isfinite(raw):
        raise _error("BACKTEST_LIKELIHOOD_RATIO_NUMERICAL_INVALID", "likelihood_ratio")
    return _positive_zero(max(0.0, raw))


@dataclass(frozen=True, slots=True)
class LikelihoodRatioValues:
    exception_count: int
    observation_count: int
    transition_counts: TransitionCounts
    p_hat: float
    pi01: float | None
    pi11: float | None
    pi: float | None
    lr_uc: float
    lr_ind: float | None
    lr_cc: float | None
    finding_codes: tuple[FindingCode, ...]
    independence_reason_code: FindingCode | None


def likelihood_ratio_values(
    indicators: tuple[bool, ...],
    expected_schedule_indices: tuple[int, ...],
    *,
    tail_probability: float,
    reference_replication: bool = False,
) -> LikelihoodRatioValues:
    """Calculate LR values with zero-log-zero and explicit observed applicability."""

    p = _finite(tail_probability, field="tail_probability")
    if not 0.0 < p < 1.0 or not indicators:
        raise _error("BACKTEST_LIKELIHOOD_INPUT_INVALID", "tail_probability_or_sequence")
    if len(indicators) != len(expected_schedule_indices):
        raise _error("BACKTEST_LIKELIHOOD_INPUT_INVALID", "sequence")
    count = len(indicators)
    exceptions = sum(indicators)
    p_hat = exceptions / count
    unrestricted_uc = _bernoulli_log_likelihood(p_hat, exceptions, count)
    restricted_uc = _bernoulli_log_likelihood(p, exceptions, count)
    lr_uc = _safe_lr(unrestricted_uc, restricted_uc)
    transitions = transition_counts(indicators, expected_schedule_indices)
    n0 = transitions.n00 + transitions.n01
    n1 = transitions.n10 + transitions.n11
    total = transitions.adjacent_count
    pi01 = None if n0 == 0 else transitions.n01 / n0
    pi11 = None if n1 == 0 else transitions.n11 / n1
    pi = None if total == 0 else (transitions.n01 + transitions.n11) / total
    findings: list[FindingCode] = []
    if count * p < 10.0:
        findings.append(_LOW_EXPECTED_COUNT)
    defined_probabilities = tuple(value for value in (pi01, pi11, pi) if value is not None)
    if any(value in {0.0, 1.0} for value in defined_probabilities):
        findings.append(_TRANSITION_BOUNDARY)

    reason: FindingCode | None = None
    lr_ind: float | None = None
    lr_cc: float | None = None
    if total == 0:
        reason = _INSUFFICIENT_ADJACENCY
    elif exceptions in {0, count} and not reference_replication:
        reason = _NO_STATE_VARIATION
    else:
        markov = (
            _xlog(transitions.n00, None if pi01 is None else 1.0 - pi01)
            + _xlog(transitions.n01, pi01)
            + _xlog(transitions.n10, None if pi11 is None else 1.0 - pi11)
            + _xlog(transitions.n11, pi11)
        )
        independent = _xlog(
            transitions.n00 + transitions.n10,
            None if pi is None else 1.0 - pi,
        ) + _xlog(transitions.n01 + transitions.n11, pi)
        lr_ind = _safe_lr(markov, independent)
        lr_cc = _positive_zero(lr_uc + lr_ind)

    if total > 0:
        expected_cells: tuple[float, ...] = ()
        if pi is not None:
            expected_cells = (
                n0 * (1.0 - pi),
                n0 * pi,
                n1 * (1.0 - pi),
                n1 * pi,
            )
        observed_cells = (transitions.n00, transitions.n01, transitions.n10, transitions.n11)
        if any(value < 5 for value in observed_cells) or any(
            value < 5.0 for value in expected_cells
        ):
            findings.append(_LOW_TRANSITION_INFORMATION)
    return LikelihoodRatioValues(
        exception_count=exceptions,
        observation_count=count,
        transition_counts=transitions,
        p_hat=p_hat,
        pi01=pi01,
        pi11=pi11,
        pi=pi,
        lr_uc=lr_uc,
        lr_ind=lr_ind,
        lr_cc=lr_cc,
        finding_codes=_findings(tuple(findings)),
        independence_reason_code=reason,
    )


@dataclass(frozen=True, slots=True)
class AsymptoticPValues:
    lr_uc_p_value: float | None
    lr_ind_p_value: float | None
    lr_cc_p_value: float | None
    reason_code: FindingCode | None


def asymptotic_lr_p_values(
    values: LikelihoodRatioValues,
    *,
    tail_probability: float,
) -> AsymptoticPValues:
    """Return secondary chi-square diagnostics only under the accepted interior gates."""

    p = _finite(tail_probability, field="tail_probability")
    n = values.observation_count
    uc_valid = 0.0 < values.p_hat < 1.0 and n * p >= 5.0 and n * (1.0 - p) >= 5.0
    transitions = values.transition_counts
    n0 = transitions.n00 + transitions.n01
    n1 = transitions.n10 + transitions.n11
    transition_probabilities = (values.pi01, values.pi11, values.pi)
    ind_valid = (
        values.lr_ind is not None
        and n0 > 0
        and n1 > 0
        and all(value is not None and 0.0 < value < 1.0 for value in transition_probabilities)
    )
    if ind_valid:
        pi = cast(float, values.pi)
        ind_valid = all(
            expected >= 5.0 for expected in (n0 * (1.0 - pi), n0 * pi, n1 * (1.0 - pi), n1 * pi)
        )
    uc = float(chi2.sf(values.lr_uc, 1)) if uc_valid else None
    ind = float(chi2.sf(cast(float, values.lr_ind), 1)) if ind_valid else None
    cc = (
        float(chi2.sf(values.lr_cc, 2))
        if uc_valid and ind_valid and values.lr_cc is not None
        else None
    )
    return AsymptoticPValues(
        lr_uc_p_value=uc,
        lr_ind_p_value=ind,
        lr_cc_p_value=cc,
        reason_code=(
            None
            if uc is not None and ind is not None and cc is not None
            else _LOW_TRANSITION_INFORMATION
        ),
    )


class _FloatDistributionDigest:
    __slots__ = ("_count", "_raw_values", "_statistic_id")

    def __init__(self, statistic_id: str) -> None:
        self._count = 0
        self._raw_values = bytearray()
        self._statistic_id = statistic_id

    def add(self, value: float) -> None:
        checked = _finite(value, field="replication_statistic")
        self._raw_values.extend(struct.pack("<d", checked))
        self._count += 1

    def finalize(self) -> str:
        if self._count <= 0:
            raise _error("BACKTEST_BOOTSTRAP_DISTRIBUTION_INVALID", "replication_count")
        header = canonical_json_bytes(
            {
                "algorithm_id": f"{self._statistic_id}_MONTE_CARLO_DISTRIBUTION_V1",
                "checksum_id": LITTLE_ENDIAN_ARRAY_CHECKSUM_ID,
                "dtype": "<f8",
                "shape": [self._count],
            }
        )
        digest = sha256()
        digest.update(len(header).to_bytes(8, "big"))
        digest.update(header)
        digest.update(self._raw_values)
        return f"sha256-{digest.hexdigest()}"


@dataclass(frozen=True, slots=True)
class MonteCarloScreen:
    statistic_id: str
    availability: ResultAvailability
    reason_code: FindingCode | None
    observed_statistic: float | None
    requested_replication_count: int
    used_replication_count: int
    exceedance_count: int | None
    p_value: float | None
    monte_carlo_standard_error: float | None
    monte_carlo_interval: ClopperPearsonInterval | None
    classification: ScreenClassification
    distribution_checksum: str | None
    stream_manifest: BacktestStreamManifest | None
    stopping_reason: str


def _unavailable_screen(statistic_id: str, reason: FindingCode) -> MonteCarloScreen:
    return MonteCarloScreen(
        statistic_id=statistic_id,
        availability=ResultAvailability.NOT_APPLICABLE,
        reason_code=reason,
        observed_statistic=None,
        requested_replication_count=0,
        used_replication_count=0,
        exceedance_count=None,
        p_value=None,
        monte_carlo_standard_error=None,
        monte_carlo_interval=None,
        classification=ScreenClassification.INSUFFICIENT_OR_SENSITIVE,
        distribution_checksum=None,
        stream_manifest=None,
        stopping_reason=reason.value,
    )


def _interval_band(interval: ClopperPearsonInterval) -> ScreenClassification | None:
    if interval.upper < 0.01:
        return ScreenClassification.RED_STATISTICAL_SCREEN
    if interval.lower >= 0.01 and interval.upper < 0.05:
        return ScreenClassification.AMBER_STATISTICAL_SCREEN
    if interval.lower >= 0.05:
        return ScreenClassification.NO_REJECTION_AT_5_PERCENT
    return None


def _adaptive_monte_carlo_screen(
    *,
    statistic_id: str,
    observed_statistic: float,
    replicate: Callable[[int], tuple[float, BacktestDrawEvidence]],
    comparison: Literal["UPPER", "LOWER", "TWO_SIDED"],
    replication_ladder: tuple[int, ...],
) -> MonteCarloScreen:
    """Run one prefix-stable adaptive screen; production callers pass only frozen ladders."""

    observed = _finite(observed_statistic, field="observed_statistic")
    if (
        type(replication_ladder) is not tuple
        or not replication_ladder
        or any(type(count) is not int or count <= 0 for count in replication_ladder)
        or any(
            right <= left
            for left, right in zip(
                replication_ladder,
                replication_ladder[1:],
                strict=False,
            )
        )
    ):
        raise _error("BACKTEST_REPLICATION_LADDER_INVALID", "replication_ladder")
    manifest_builder = BacktestStreamManifestBuilder()
    distribution = _FloatDistributionDigest(statistic_id)
    exceedances = 0
    used = 0
    interval: ClopperPearsonInterval | None = None
    classification: ScreenClassification | None = None
    for target in replication_ladder:
        for replication_index in range(used, target):
            value, evidence = replicate(replication_index)
            checked = _finite(value, field="replication_statistic")
            manifest_builder.add(evidence)
            distribution.add(checked)
            if comparison == "UPPER":
                exceedances += checked >= observed
            elif comparison == "LOWER":
                exceedances += checked <= observed
            else:
                exceedances += abs(checked) >= abs(observed)
        used = target
        interval = clopper_pearson_interval(exceedances, used, confidence_level=0.99)
        classification = _interval_band(interval)
        if classification is not None:
            break
    if interval is None:
        raise _error("BACKTEST_MONTE_CARLO_NUMERICAL_INVALID", "interval")
    unresolved = classification is None
    resolved_classification = (
        ScreenClassification.MONTE_CARLO_SCREEN_UNCERTAIN
        if unresolved
        else cast(ScreenClassification, classification)
    )
    raw_rate = exceedances / used
    standard_error = math.sqrt(raw_rate * (1.0 - raw_rate) / used)
    p_value = (1.0 + exceedances) / (used + 1.0)
    manifest = manifest_builder.finalize(requested_replication_count=replication_ladder[-1])
    return MonteCarloScreen(
        statistic_id=statistic_id,
        availability=ResultAvailability.AVAILABLE,
        reason_code=None,
        observed_statistic=observed,
        requested_replication_count=replication_ladder[-1],
        used_replication_count=used,
        exceedance_count=exceedances,
        p_value=p_value,
        monte_carlo_standard_error=standard_error,
        monte_carlo_interval=interval,
        classification=resolved_classification,
        distribution_checksum=distribution.finalize(),
        stream_manifest=manifest,
        stopping_reason=(
            "MONTE_CARLO_SCREEN_UNCERTAIN"
            if unresolved
            else "MONTE_CARLO_INTERVAL_WITHIN_SCREEN_BAND"
        ),
    )


def _replication_key(
    series: OneSessionSeries,
    *,
    statistic_id: str,
    slice_id: str,
    purpose: BacktestStreamPurpose,
    replication_index: int,
    block_length: int | None = None,
) -> BacktestSemanticStreamKey:
    return BacktestSemanticStreamKey(
        protocol_calculation_id=series.protocol_calculation_id,
        horizon_sessions=1,
        expected_schedule_index_or_slice=slice_id,
        model_id=series.model_id,
        evaluation_method=series.evaluation_method,
        confidence_level=series.confidence_level,
        statistic_id=statistic_id,
        block_length=block_length,
        segment_index=None,
        replication_index=replication_index,
        purpose=purpose,
        paired_scope_id=None,
    )


LRStatisticId = Literal["LR_UC", "LR_IND", "LR_CC"]


def finite_lr_screen(
    series: OneSessionSeries,
    indicators: tuple[bool, ...],
    *,
    statistic: LRStatisticId,
    statistic_id: str,
    slice_id: str,
    root_seed: int,
) -> MonteCarloScreen:
    """Calculate one accepted finite-sample LR reference distribution."""

    if len(indicators) != series.observation_count:
        raise _error("BACKTEST_LIKELIHOOD_INPUT_INVALID", "indicators")
    if series.observation_count < MINIMUM_INFERENCE_OBSERVATIONS:
        return _unavailable_screen(statistic_id, _INSUFFICIENT_SAMPLE)
    if not series.is_complete_consecutive:
        return _unavailable_screen(statistic_id, _NONCONSECUTIVE_SAMPLE)
    indices = tuple(row.expected_schedule_index for row in series.rows)
    p = 1.0 - series.confidence_level
    observed = likelihood_ratio_values(indicators, indices, tail_probability=p)
    observed_value = {
        "LR_UC": observed.lr_uc,
        "LR_IND": observed.lr_ind,
        "LR_CC": observed.lr_cc,
    }[statistic]
    if observed_value is None:
        return _unavailable_screen(
            statistic_id,
            observed.independence_reason_code or _INSUFFICIENT_ADJACENCY,
        )
    exception_count = sum(indicators)
    purpose = (
        BacktestStreamPurpose.CONDITIONAL_INDEPENDENCE_PERMUTATION
        if statistic == "LR_IND"
        else BacktestStreamPurpose.BERNOULLI_BOOTSTRAP
    )

    def replicate(replication_index: int) -> tuple[float, BacktestDrawEvidence]:
        key = _replication_key(
            series,
            statistic_id=statistic_id,
            slice_id=slice_id,
            purpose=purpose,
            replication_index=replication_index,
        )
        draw: RandomDraw[tuple[bool, ...]]
        if statistic == "LR_IND":
            draw = draw_conditional_permutation(
                key=key,
                root_seed=root_seed,
                observation_count=series.observation_count,
                exception_count=exception_count,
            )
        else:
            draw = draw_bernoulli_null(
                key=key,
                root_seed=root_seed,
                observation_count=series.observation_count,
                probability=p,
            )
        simulated = likelihood_ratio_values(
            draw.value,
            indices,
            tail_probability=p,
            reference_replication=True,
        )
        value = {
            "LR_UC": simulated.lr_uc,
            "LR_IND": simulated.lr_ind,
            "LR_CC": simulated.lr_cc,
        }[statistic]
        if value is None:
            raise _error("BACKTEST_LIKELIHOOD_REFERENCE_INVALID", "replication")
        return value, draw.evidence

    return _adaptive_monte_carlo_screen(
        statistic_id=statistic_id,
        observed_statistic=observed_value,
        replicate=replicate,
        comparison="UPPER",
        replication_ladder=FINITE_LR_REPLICATION_LADDER,
    )


@dataclass(frozen=True, slots=True)
class CoverageDiagnostics:
    observation_count: int
    expected_exception_count: float
    strict_exception_count: int
    inclusive_exception_count: int
    coverage_exception_count: int
    observed_coverage_rate: float
    coverage_interval: ClopperPearsonInterval
    strict_interval: ClopperPearsonInterval
    inclusive_interval: ClopperPearsonInterval
    likelihood_ratios: LikelihoodRatioValues
    asymptotic_p_values: AsymptoticPValues
    lr_uc_screen: MonteCarloScreen
    lr_ind_screen: MonteCarloScreen
    lr_cc_screen: MonteCarloScreen
    strict_sensitivity_screens: tuple[MonteCarloScreen, ...]
    inclusive_sensitivity_screens: tuple[MonteCarloScreen, ...]
    boundary_material_limitation: bool
    finding_codes: tuple[FindingCode, ...]


def _three_lr_screens(
    series: OneSessionSeries,
    indicators: tuple[bool, ...],
    *,
    suffix: str,
    slice_id: str,
    root_seed: int,
) -> tuple[MonteCarloScreen, ...]:
    return tuple(
        finite_lr_screen(
            series,
            indicators,
            statistic=statistic,
            statistic_id=f"{statistic}_{suffix}",
            slice_id=slice_id,
            root_seed=root_seed,
        )
        for statistic in cast(tuple[LRStatisticId, ...], ("LR_UC", "LR_IND", "LR_CC"))
    )


def coverage_diagnostics(
    series: OneSessionSeries,
    *,
    root_seed: int,
    slice_id: str = "FULL_MODEL_SET",
) -> CoverageDiagnostics:
    """Calculate counts, exact intervals, LR values, and finite primary screens."""

    strict = tuple(row.model_exception for row in series.rows)
    inclusive = tuple(row.inclusive_exception for row in series.rows)
    randomized = tuple(row.coverage_exception for row in series.rows)
    p = 1.0 - series.confidence_level
    n = series.observation_count
    k = sum(randomized)
    coverage_interval = clopper_pearson_interval(k, n, confidence_level=0.95)
    strict_interval = clopper_pearson_interval(sum(strict), n, confidence_level=0.95)
    inclusive_interval = clopper_pearson_interval(sum(inclusive), n, confidence_level=0.95)
    indices = tuple(row.expected_schedule_index for row in series.rows)
    ratios = likelihood_ratio_values(randomized, indices, tail_probability=p)
    screens = _three_lr_screens(
        series,
        randomized,
        suffix="RANDOMIZED_BOUNDARY",
        slice_id=slice_id,
        root_seed=root_seed,
    )
    ties_exist = strict != inclusive
    strict_screens: tuple[MonteCarloScreen, ...] = ()
    inclusive_screens: tuple[MonteCarloScreen, ...] = ()
    boundary_material = False
    if ties_exist:
        strict_screens = _three_lr_screens(
            series,
            strict,
            suffix="STRICT_BOUNDARY_SENSITIVITY",
            slice_id=slice_id,
            root_seed=root_seed,
        )
        inclusive_screens = _three_lr_screens(
            series,
            inclusive,
            suffix="INCLUSIVE_BOUNDARY_SENSITIVITY",
            slice_id=slice_id,
            root_seed=root_seed,
        )
        strict_contains = strict_interval.lower <= p <= strict_interval.upper
        inclusive_contains = inclusive_interval.lower <= p <= inclusive_interval.upper
        boundary_material = strict_contains != inclusive_contains or any(
            left.classification is not right.classification
            for left, right in zip(strict_screens, inclusive_screens, strict=True)
        )
    findings = ratios.finding_codes
    if boundary_material:
        findings = _findings(findings, (_BOUNDARY_LIMITATION,))
    return CoverageDiagnostics(
        observation_count=n,
        expected_exception_count=n * p,
        strict_exception_count=sum(strict),
        inclusive_exception_count=sum(inclusive),
        coverage_exception_count=k,
        observed_coverage_rate=k / n,
        coverage_interval=coverage_interval,
        strict_interval=strict_interval,
        inclusive_interval=inclusive_interval,
        likelihood_ratios=ratios,
        asymptotic_p_values=asymptotic_lr_p_values(ratios, tail_probability=p),
        lr_uc_screen=screens[0],
        lr_ind_screen=screens[1],
        lr_cc_screen=screens[2],
        strict_sensitivity_screens=strict_screens,
        inclusive_sensitivity_screens=inclusive_screens,
        boundary_material_limitation=boundary_material,
        finding_codes=findings,
    )


@dataclass(frozen=True, slots=True)
class SeveritySummary:
    exception_count: int
    exception_run_count: int
    longest_exception_run: int
    inter_exception_durations: tuple[int, ...]
    duration_minimum: float | None
    duration_median: float | None
    duration_mean: float | None
    duration_maximum: float | None
    excess_loss_total: float | None
    excess_loss_minimum: float | None
    excess_loss_median: float | None
    excess_loss_mean: float | None
    excess_loss_maximum: float | None
    breach_ratio_median: float | None
    breach_ratio_mean: float | None
    breach_ratio_maximum: float | None
    undefined_breach_ratio_count: int
    reason_codes: tuple[FindingCode, ...]


def severity_summary(series: OneSessionSeries) -> SeveritySummary:
    exception_rows = tuple(row for row in series.rows if row.model_exception)
    run_count = 0
    longest_run = 0
    current_run = 0
    previous_index: int | None = None
    previous_exception_index: int | None = None
    durations: list[int] = []
    for row in series.rows:
        index = row.expected_schedule_index
        if row.model_exception:
            if previous_index is None or index != previous_index + 1 or current_run == 0:
                run_count += 1
                current_run = 1
            else:
                current_run += 1
            longest_run = max(longest_run, current_run)
            if previous_exception_index is not None and previous_index is not None:
                # A duration is lawful only when no schedule gap occurred between exceptions.
                intervening = tuple(
                    item.expected_schedule_index
                    for item in series.rows
                    if previous_exception_index <= item.expected_schedule_index <= index
                )
                if intervening == tuple(range(previous_exception_index, index + 1)):
                    durations.append(index - previous_exception_index)
            previous_exception_index = index
        else:
            current_run = 0
        previous_index = index
    reasons: list[FindingCode] = []
    if not exception_rows:
        reasons.append(_NO_EXCEPTIONS)
    if not durations:
        reasons.append(_NO_DURATIONS)
    excess = tuple(row.excess_loss for row in exception_rows)
    ratios = tuple(
        row.loss_to_var_ratio for row in exception_rows if row.loss_to_var_ratio is not None
    )

    def stats(values: tuple[float, ...]) -> tuple[float | None, ...]:
        if not values:
            return (None, None, None, None)
        return (min(values), float(median(values)), math.fsum(values) / len(values), max(values))

    duration_values = tuple(float(value) for value in durations)
    duration_stats = stats(duration_values)
    excess_stats = stats(excess)
    ratio_stats = stats(ratios)
    return SeveritySummary(
        exception_count=len(exception_rows),
        exception_run_count=run_count,
        longest_exception_run=longest_run,
        inter_exception_durations=tuple(durations),
        duration_minimum=duration_stats[0],
        duration_median=duration_stats[1],
        duration_mean=duration_stats[2],
        duration_maximum=duration_stats[3],
        excess_loss_total=None if not excess else math.fsum(excess),
        excess_loss_minimum=excess_stats[0],
        excess_loss_median=excess_stats[1],
        excess_loss_mean=excess_stats[2],
        excess_loss_maximum=excess_stats[3],
        breach_ratio_median=ratio_stats[1],
        breach_ratio_mean=ratio_stats[2],
        breach_ratio_maximum=ratio_stats[3],
        undefined_breach_ratio_count=len(exception_rows) - len(ratios),
        reason_codes=_findings(tuple(reasons)),
    )


@dataclass(frozen=True, slots=True)
class ScoreSummary:
    quantile_score_mean: float
    fz0_score_mean: float | None
    z1: float | None
    z2: float | None
    es_reason_code: FindingCode | None


def score_summary(series: OneSessionSeries) -> ScoreSummary:
    quantile = math.fsum(row.quantile_score for row in series.rows) / series.observation_count
    if series.confidence_level == 0.95:
        return ScoreSummary(quantile, None, None, None, _ES_LEVEL_NOT_APPLICABLE)
    es_rows = tuple(
        row
        for row in series.rows
        if row.fz0_score is not None
        and row.boundary_tail_weight is not None
        and row.z2_term is not None
    )
    if len(es_rows) != series.observation_count:
        return ScoreSummary(quantile, None, None, None, _NONPOSITIVE_ES)
    fz0 = math.fsum(cast(float, row.fz0_score) for row in es_rows) / len(es_rows)
    z2 = math.fsum(cast(float, row.z2_term) for row in es_rows) / len(es_rows)
    denominator = math.fsum(cast(float, row.boundary_tail_weight) for row in es_rows)
    if denominator == 0.0:
        z1 = None
        reason = _NO_TAIL_WEIGHT
    else:
        numerator = math.fsum(
            cast(float, row.boundary_tail_weight)
            * row.realized_loss
            / cast(float, row.source.raw_es)
            for row in es_rows
        )
        z1 = _positive_zero(1.0 - numerator / denominator)
        reason = None
    return ScoreSummary(
        quantile_score_mean=_positive_zero(quantile),
        fz0_score_mean=_positive_zero(fz0),
        z1=z1,
        z2=_positive_zero(z2),
        es_reason_code=reason,
    )


def integer_ceil_cuberoot(value: int) -> int:
    """Return the exact integer ceiling cube root without float-boundary error."""

    if type(value) is not int or value <= 0:
        raise _error("BACKTEST_BLOCK_LENGTH_INPUT_INVALID", "observation_count")
    lower = 0
    upper = 1
    while upper**3 < value:
        upper *= 2
    while lower + 1 < upper:
        middle = (lower + upper) // 2
        if middle**3 >= value:
            upper = middle
        else:
            lower = middle
    return upper


def stationary_block_lengths(observation_count: int) -> tuple[int, int, int]:
    if type(observation_count) is not int or observation_count < 2:
        raise _error("BACKTEST_BLOCK_LENGTH_INPUT_INVALID", "observation_count")
    default = min(observation_count, max(2, integer_ceil_cuberoot(observation_count)))
    half = min(observation_count, max(2, (default + 1) // 2))
    double = min(observation_count, 2 * default)
    return half, default, double


def _empirical_inverse_cdf(values: tuple[float, ...], probability: float) -> float:
    if (
        not values
        or any(type(value) is not float or not math.isfinite(value) for value in values)
        or type(probability) is not float
        or not 0.0 < probability <= 1.0
    ):
        raise _error("BACKTEST_EMPIRICAL_QUANTILE_INPUT_INVALID", "values_or_probability")
    ordered = sorted(values)
    index = max(0, math.ceil(probability * len(ordered)) - 1)
    return ordered[index]


@dataclass(frozen=True, slots=True)
class BootstrapEstimate:
    statistic_id: str
    block_role: BootstrapBlockRole
    block_length: int | None
    availability: ResultAvailability
    reason_code: FindingCode | None
    estimate: float | None
    standard_error: float | None
    interval: PercentileInterval | None
    replication_count: int
    distribution_checksum: str | None
    stream_manifest: BacktestStreamManifest | None


def _unavailable_bootstrap(
    statistic_id: str,
    role: BootstrapBlockRole,
    estimate: float | None,
    reason: FindingCode,
) -> BootstrapEstimate:
    return BootstrapEstimate(
        statistic_id=statistic_id,
        block_role=role,
        block_length=None,
        availability=ResultAvailability.NOT_APPLICABLE,
        reason_code=reason,
        estimate=estimate,
        standard_error=None,
        interval=None,
        replication_count=0,
        distribution_checksum=None,
        stream_manifest=None,
    )


def _stationary_bootstrap_estimate(
    series: OneSessionSeries,
    values: tuple[float, ...],
    *,
    statistic_id: str,
    slice_id: str,
    block_role: BootstrapBlockRole,
    block_length: int,
    root_seed: int,
) -> BootstrapEstimate:
    replication_count = SCORE_REPLICATION_LADDER[0]
    estimates: list[float] = []
    manifest_builder = BacktestStreamManifestBuilder()
    keyed_statistic_id = f"{statistic_id}_{block_role.value}"
    for replication_index in range(replication_count):
        key = _replication_key(
            series,
            statistic_id=keyed_statistic_id,
            slice_id=slice_id,
            purpose=BacktestStreamPurpose.STATIONARY_BOOTSTRAP,
            replication_index=replication_index,
            block_length=block_length,
        )
        draw = draw_stationary_indices(
            key=key,
            root_seed=root_seed,
            observation_count=len(values),
            block_length=block_length,
        )
        estimate = math.fsum(values[index] for index in draw.value) / len(values)
        estimates.append(_positive_zero(estimate))
        manifest_builder.add(draw.evidence)
    estimate = math.fsum(values) / len(values)
    replication_mean = math.fsum(estimates) / replication_count
    standard_error = math.sqrt(
        math.fsum((item - replication_mean) ** 2 for item in estimates) / (replication_count - 1)
    )
    interval = PercentileInterval(
        confidence_level=0.95,
        lower=_empirical_inverse_cdf(tuple(estimates), 0.025),
        upper=_empirical_inverse_cdf(tuple(estimates), 0.975),
    )
    return BootstrapEstimate(
        statistic_id=statistic_id,
        block_role=block_role,
        block_length=block_length,
        availability=ResultAvailability.AVAILABLE,
        reason_code=None,
        estimate=_positive_zero(estimate),
        standard_error=_positive_zero(standard_error),
        interval=interval,
        replication_count=replication_count,
        distribution_checksum=checksum_float64_values(
            tuple(estimates),
            algorithm_id=f"{statistic_id}_BOOTSTRAP_DISTRIBUTION_V1",
        ),
        stream_manifest=manifest_builder.finalize(requested_replication_count=replication_count),
    )


def stationary_bootstrap_uncertainty(
    series: OneSessionSeries,
    values: tuple[float, ...],
    *,
    statistic_id: str,
    slice_id: str,
    root_seed: int,
) -> tuple[BootstrapEstimate, ...]:
    """Return half/default/double stationary-bootstrap mean uncertainty."""

    if (
        type(values) is not tuple
        or len(values) != series.observation_count
        or any(type(value) is not float or not math.isfinite(value) for value in values)
    ):
        raise _error("BACKTEST_BOOTSTRAP_INPUT_INVALID", "values")
    point = math.fsum(values) / len(values)
    roles = (BootstrapBlockRole.HALF, BootstrapBlockRole.DEFAULT, BootstrapBlockRole.DOUBLE)
    if series.observation_count < MINIMUM_INFERENCE_OBSERVATIONS:
        return tuple(
            _unavailable_bootstrap(statistic_id, role, point, _INSUFFICIENT_SAMPLE)
            for role in roles
        )
    if not series.is_complete_consecutive:
        return tuple(
            _unavailable_bootstrap(statistic_id, role, point, _NONCONSECUTIVE_SAMPLE)
            for role in roles
        )
    lengths = stationary_block_lengths(series.observation_count)
    return tuple(
        _stationary_bootstrap_estimate(
            series,
            values,
            statistic_id=statistic_id,
            slice_id=slice_id,
            block_role=role,
            block_length=length,
            root_seed=root_seed,
        )
        for role, length in zip(roles, lengths, strict=True)
    )


def _joint_stationary_bootstrap_uncertainty(
    series: OneSessionSeries,
    statistic_values: tuple[tuple[str, tuple[float, ...]], ...],
    *,
    stream_statistic_id: str,
    slice_id: str,
    root_seed: int,
) -> tuple[tuple[str, tuple[BootstrapEstimate, ...]], ...]:
    """Resample a complete same-date statistic vector with shared index draws."""

    if (
        type(statistic_values) is not tuple
        or not statistic_values
        or any(
            type(item) is not tuple
            or len(item) != 2
            or type(item[0]) is not str
            or type(item[1]) is not tuple
            or len(item[1]) != series.observation_count
            or any(type(value) is not float or not math.isfinite(value) for value in item[1])
            for item in statistic_values
        )
        or len({item[0] for item in statistic_values}) != len(statistic_values)
    ):
        raise _error("BACKTEST_BOOTSTRAP_INPUT_INVALID", "statistic_values")
    roles = (BootstrapBlockRole.HALF, BootstrapBlockRole.DEFAULT, BootstrapBlockRole.DOUBLE)
    points = {
        statistic_id: math.fsum(values) / len(values) for statistic_id, values in statistic_values
    }
    reason: FindingCode | None = None
    if series.observation_count < MINIMUM_INFERENCE_OBSERVATIONS:
        reason = _INSUFFICIENT_SAMPLE
    elif not series.is_complete_consecutive:
        reason = _NONCONSECUTIVE_SAMPLE
    if reason is not None:
        return tuple(
            (
                statistic_id,
                tuple(
                    _unavailable_bootstrap(statistic_id, role, points[statistic_id], reason)
                    for role in roles
                ),
            )
            for statistic_id, _ in statistic_values
        )

    estimates_by_statistic: dict[str, list[BootstrapEstimate]] = {
        statistic_id: [] for statistic_id, _ in statistic_values
    }
    replication_count = SCORE_REPLICATION_LADDER[0]
    for role, block_length in zip(
        roles,
        stationary_block_lengths(series.observation_count),
        strict=True,
    ):
        samples: dict[str, list[float]] = {statistic_id: [] for statistic_id, _ in statistic_values}
        manifest_builder = BacktestStreamManifestBuilder()
        for replication_index in range(replication_count):
            key = _replication_key(
                series,
                statistic_id=f"{stream_statistic_id}_{role.value}",
                slice_id=slice_id,
                purpose=BacktestStreamPurpose.STATIONARY_BOOTSTRAP,
                replication_index=replication_index,
                block_length=block_length,
            )
            draw = draw_stationary_indices(
                key=key,
                root_seed=root_seed,
                observation_count=series.observation_count,
                block_length=block_length,
            )
            manifest_builder.add(draw.evidence)
            for statistic_id, values in statistic_values:
                sample = math.fsum(values[index] for index in draw.value) / len(values)
                samples[statistic_id].append(_positive_zero(sample))
        manifest = manifest_builder.finalize(requested_replication_count=replication_count)
        for statistic_id, _ in statistic_values:
            estimates = tuple(samples[statistic_id])
            replication_mean = math.fsum(estimates) / replication_count
            standard_error = math.sqrt(
                math.fsum((item - replication_mean) ** 2 for item in estimates)
                / (replication_count - 1)
            )
            estimates_by_statistic[statistic_id].append(
                BootstrapEstimate(
                    statistic_id=statistic_id,
                    block_role=role,
                    block_length=block_length,
                    availability=ResultAvailability.AVAILABLE,
                    reason_code=None,
                    estimate=_positive_zero(points[statistic_id]),
                    standard_error=_positive_zero(standard_error),
                    interval=PercentileInterval(
                        confidence_level=0.95,
                        lower=_empirical_inverse_cdf(estimates, 0.025),
                        upper=_empirical_inverse_cdf(estimates, 0.975),
                    ),
                    replication_count=replication_count,
                    distribution_checksum=checksum_float64_values(
                        estimates,
                        algorithm_id=f"{statistic_id}_BOOTSTRAP_DISTRIBUTION_V1",
                    ),
                    stream_manifest=manifest,
                )
            )
    return tuple(
        (statistic_id, tuple(estimates_by_statistic[statistic_id]))
        for statistic_id, _ in statistic_values
    )


def z2_primary_screen(
    series: OneSessionSeries,
    *,
    root_seed: int,
    slice_id: str = "FULL_MODEL_SET",
) -> MonteCarloScreen:
    """Run the accepted lower-tail centered stationary-bootstrap Z2 screen."""

    statistic_id = "Z2_UNDERESTIMATION_SCREEN"
    if series.confidence_level == 0.95:
        return _unavailable_screen(statistic_id, _ES_LEVEL_NOT_APPLICABLE)
    values = tuple(row.z2_term for row in series.rows)
    if any(value is None for value in values):
        return _unavailable_screen(statistic_id, _NONPOSITIVE_ES)
    typed_values = cast(tuple[float, ...], values)
    if series.observation_count < MINIMUM_INFERENCE_OBSERVATIONS:
        return _unavailable_screen(statistic_id, _INSUFFICIENT_SAMPLE)
    if not series.is_complete_consecutive:
        return _unavailable_screen(statistic_id, _NONCONSECUTIVE_SAMPLE)
    observed = math.fsum(typed_values) / len(typed_values)
    block_length = stationary_block_lengths(len(typed_values))[1]

    def replicate(replication_index: int) -> tuple[float, BacktestDrawEvidence]:
        key = _replication_key(
            series,
            statistic_id=statistic_id,
            slice_id=slice_id,
            purpose=BacktestStreamPurpose.STATIONARY_BOOTSTRAP,
            replication_index=replication_index,
            block_length=block_length,
        )
        draw = draw_stationary_indices(
            key=key,
            root_seed=root_seed,
            observation_count=len(typed_values),
            block_length=block_length,
        )
        replicated = math.fsum(typed_values[index] for index in draw.value) / len(typed_values)
        return _positive_zero(replicated - observed), draw.evidence

    return _adaptive_monte_carlo_screen(
        statistic_id=statistic_id,
        observed_statistic=observed,
        replicate=replicate,
        comparison="LOWER",
        replication_ladder=SCORE_REPLICATION_LADDER,
    )


@dataclass(frozen=True, slots=True)
class OneSessionSummary:
    coverage: CoverageDiagnostics
    severity: SeveritySummary
    scores: ScoreSummary
    quantile_uncertainty: tuple[BootstrapEstimate, ...]
    fz0_uncertainty: tuple[BootstrapEstimate, ...]
    z2_uncertainty: tuple[BootstrapEstimate, ...]
    z2_screen: MonteCarloScreen


def summarize_one_session(
    series: OneSessionSeries,
    *,
    root_seed: int,
    slice_id: str = "FULL_MODEL_SET",
) -> OneSessionSummary:
    """Build the complete one-session statistical summary for one model/level slice."""

    scores = score_summary(series)
    quantile_values = tuple(row.quantile_score for row in series.rows)
    joint_values: tuple[tuple[str, tuple[float, ...]], ...] = (
        ("QUANTILE_SCORE_MEAN", quantile_values),
    )
    if scores.fz0_score_mean is not None:
        joint_values = (
            *joint_values,
            (
                "FZ0_SCORE_MEAN",
                cast(tuple[float, ...], tuple(row.fz0_score for row in series.rows)),
            ),
            (
                "Z2_MEAN",
                cast(tuple[float, ...], tuple(row.z2_term for row in series.rows)),
            ),
        )
    joint_uncertainty = dict(
        _joint_stationary_bootstrap_uncertainty(
            series,
            joint_values,
            stream_statistic_id="ONE_SESSION_SCORE_DIAGNOSTIC_VECTOR",
            slice_id=slice_id,
            root_seed=root_seed,
        )
    )
    quantile_uncertainty = joint_uncertainty["QUANTILE_SCORE_MEAN"]
    if scores.fz0_score_mean is None:
        fz0_uncertainty = tuple(
            _unavailable_bootstrap(
                "FZ0_SCORE_MEAN",
                role,
                None,
                scores.es_reason_code or _ES_LEVEL_NOT_APPLICABLE,
            )
            for role in BootstrapBlockRole
        )
        z2_uncertainty = tuple(
            _unavailable_bootstrap(
                "Z2_MEAN",
                role,
                None,
                scores.es_reason_code or _ES_LEVEL_NOT_APPLICABLE,
            )
            for role in BootstrapBlockRole
        )
    else:
        fz0_uncertainty = joint_uncertainty["FZ0_SCORE_MEAN"]
        z2_uncertainty = joint_uncertainty["Z2_MEAN"]
    return OneSessionSummary(
        coverage=coverage_diagnostics(series, root_seed=root_seed, slice_id=slice_id),
        severity=severity_summary(series),
        scores=scores,
        quantile_uncertainty=quantile_uncertainty,
        fz0_uncertainty=fz0_uncertainty,
        z2_uncertainty=z2_uncertainty,
        z2_screen=z2_primary_screen(series, root_seed=root_seed, slice_id=slice_id),
    )


@dataclass(frozen=True, slots=True)
class PairedScorePlan:
    protocol: BacktestProtocolGraph
    comparison_id: str
    expected_schedule_indices: tuple[int, ...]
    candidate_rows: tuple[OneSessionRowMetrics, ...]
    challenger_rows: tuple[OneSessionRowMetrics, ...]


@dataclass(frozen=True, slots=True)
class PairedScoreComparison:
    comparison_id: str
    comparison_identity_id: str
    protocol_calculation_id: str
    horizon_sessions: int
    confidence_level: float
    score_id: ScoreId
    direction: PairedComparisonDirection
    candidate_model_id: str
    candidate_evaluation_method: EvaluationMethod
    challenger_model_id: str
    challenger_evaluation_method: EvaluationMethod
    common_schedule_indices: tuple[int, ...]
    candidate_omitted_indices: tuple[int, ...]
    challenger_omitted_indices: tuple[int, ...]
    mean_difference: float | None
    uncertainty: tuple[BootstrapEstimate, ...]
    adjusted_p_value: float | None
    screen: MonteCarloScreen

    @property
    def pair_identity_id(self) -> str:
        """Backward-readable name for the canonical locked comparison identity."""

        return self.comparison_identity_id

    @property
    def raw_p_value(self) -> float | None:
        """Return only the p-value carried by the bound Monte Carlo evidence."""

        return self.screen.p_value


def _row_score(row: OneSessionRowMetrics, score_id: ScoreId) -> float | None:
    return row.quantile_score if score_id is ScoreId.QUANTILE else row.fz0_score


def compare_paired_scores(plan: PairedScorePlan, *, root_seed: int) -> PairedScoreComparison:
    """Compare one predeclared same-date score pair; negative favors the candidate."""

    if (
        type(plan) is not PairedScorePlan
        or type(plan.protocol) is not BacktestProtocolGraph
        or type(plan.expected_schedule_indices) is not tuple
        or type(plan.candidate_rows) is not tuple
        or type(plan.challenger_rows) is not tuple
        or any(type(row) is not OneSessionRowMetrics for row in plan.candidate_rows)
        or any(type(row) is not OneSessionRowMetrics for row in plan.challenger_rows)
    ):
        raise _error("BACKTEST_PAIRED_SCORE_INPUT_INVALID", "plan")
    if not plan.candidate_rows or not plan.challenger_rows:
        raise _error("BACKTEST_PAIRED_SCORE_INPUT_INVALID", "rows")
    if type(root_seed) is not int or root_seed != plan.protocol.semantic_root_seed:
        raise _error("BACKTEST_PAIRED_ROOT_SEED_MISMATCH", "root_seed")
    comparison = plan.protocol.lock_spec.comparison_by_id(plan.comparison_id)
    if comparison.horizon_sessions != 1:
        raise _error("BACKTEST_PAIRED_COMPARISON_MISMATCH", "horizon_sessions")
    expected = plan.expected_schedule_indices
    locked_expected = tuple(
        row.identity.expected_schedule_index for row in plan.protocol.rows_for_horizon(1)
    )
    locked_targets = {
        row.identity.expected_schedule_index: row.target_session
        for row in plan.protocol.rows_for_horizon(1)
    }
    if expected != locked_expected:
        raise _error("BACKTEST_PAIRED_SCORE_INPUT_INVALID", "expected_schedule_indices")
    candidate_first = plan.candidate_rows[0].source.identity
    challenger_first = plan.challenger_rows[0].source.identity
    candidate_scope = (
        candidate_first.forecast.schedule.protocol_calculation_id,
        candidate_first.confidence_level,
    )
    challenger_scope = (
        challenger_first.forecast.schedule.protocol_calculation_id,
        challenger_first.confidence_level,
    )
    if (
        candidate_scope != challenger_scope
        or candidate_scope
        != (plan.protocol.calculation.calculation_id, comparison.confidence_level)
        or candidate_first.forecast.model_id != comparison.candidate_identity.model_id
        or candidate_first.forecast.evaluation_method
        is not comparison.candidate_identity.evaluation_method
        or challenger_first.forecast.model_id != comparison.challenger_identity.model_id
        or challenger_first.forecast.evaluation_method
        is not comparison.challenger_identity.evaluation_method
    ):
        raise _error("BACKTEST_PAIRED_SCOPE_MISMATCH", "scope")
    for rows, first in (
        (plan.candidate_rows, candidate_first),
        (plan.challenger_rows, challenger_first),
    ):
        row_indices = tuple(row.expected_schedule_index for row in rows)
        if any(
            row.source.identity.forecast.schedule.protocol_calculation_id
            != first.forecast.schedule.protocol_calculation_id
            or row.source.identity.forecast.model_id != first.forecast.model_id
            or row.source.identity.forecast.evaluation_method
            is not first.forecast.evaluation_method
            or row.source.identity.confidence_level != first.confidence_level
            or row.source.target_session != locked_targets.get(row.expected_schedule_index)
            for row in rows
        ) or (
            row_indices != tuple(sorted(row_indices))
            or len(set(row_indices)) != len(row_indices)
            or not set(row_indices) <= set(expected)
        ):
            raise _error("BACKTEST_PAIRED_SCOPE_MISMATCH", "rows")
    candidate = {
        row.expected_schedule_index: value
        for row in plan.candidate_rows
        if (value := _row_score(row, comparison.score_id)) is not None
    }
    challenger = {
        row.expected_schedule_index: value
        for row in plan.challenger_rows
        if (value := _row_score(row, comparison.score_id)) is not None
    }
    common = tuple(index for index in expected if index in candidate and index in challenger)
    candidate_rows_by_index = {row.expected_schedule_index: row for row in plan.candidate_rows}
    challenger_rows_by_index = {row.expected_schedule_index: row for row in plan.challenger_rows}
    if common and any(
        candidate_rows_by_index[index].source.target_session
        != challenger_rows_by_index[index].source.target_session
        for index in common
    ):
        raise _error("BACKTEST_PAIRED_SCOPE_MISMATCH", "target_session")
    comparison_identity_id = comparison.comparison_identity_id
    slice_id = f"PAIR_{comparison_identity_id}"
    statistic_id = f"PAIRED_{comparison.score_id.value}_TWO_SIDED_SCREEN"
    candidate_omitted = tuple(index for index in expected if index not in candidate)
    challenger_omitted = tuple(index for index in expected if index not in challenger)
    if not common:
        unavailable_uncertainty = tuple(
            _unavailable_bootstrap(
                f"PAIRED_{comparison.score_id.value}_MEAN_DIFFERENCE",
                role,
                None,
                _NO_COMMON_SCORE,
            )
            for role in BootstrapBlockRole
        )
        return PairedScoreComparison(
            comparison_id=comparison.comparison_id,
            comparison_identity_id=comparison_identity_id,
            protocol_calculation_id=candidate_scope[0],
            horizon_sessions=1,
            confidence_level=candidate_scope[1],
            score_id=comparison.score_id,
            direction=comparison.direction,
            candidate_model_id=candidate_first.forecast.model_id,
            candidate_evaluation_method=candidate_first.forecast.evaluation_method,
            challenger_model_id=challenger_first.forecast.model_id,
            challenger_evaluation_method=challenger_first.forecast.evaluation_method,
            common_schedule_indices=(),
            candidate_omitted_indices=candidate_omitted,
            challenger_omitted_indices=challenger_omitted,
            mean_difference=None,
            uncertainty=unavailable_uncertainty,
            adjusted_p_value=None,
            screen=_unavailable_screen(statistic_id, _NO_COMMON_SCORE),
        )
    differences = tuple(candidate[index] - challenger[index] for index in common)
    mean_difference = _positive_zero(math.fsum(differences) / len(differences))
    anchor_rows = tuple(candidate_rows_by_index[index] for index in common)
    anchor_series = OneSessionSeries(expected, anchor_rows)
    uncertainty = stationary_bootstrap_uncertainty(
        anchor_series,
        differences,
        statistic_id=f"PAIRED_{comparison.score_id.value}_MEAN_DIFFERENCE",
        slice_id=slice_id,
        root_seed=root_seed,
    )
    if len(common) < MINIMUM_INFERENCE_OBSERVATIONS:
        screen = _unavailable_screen(statistic_id, _INSUFFICIENT_SAMPLE)
    elif common != expected:
        screen = _unavailable_screen(statistic_id, _NONCONSECUTIVE_SAMPLE)
    else:
        block_length = stationary_block_lengths(len(common))[1]

        def replicate(replication_index: int) -> tuple[float, BacktestDrawEvidence]:
            key = _replication_key(
                anchor_series,
                statistic_id=statistic_id,
                slice_id=slice_id,
                purpose=BacktestStreamPurpose.STATIONARY_BOOTSTRAP,
                replication_index=replication_index,
                block_length=block_length,
            )
            draw = draw_stationary_indices(
                key=key,
                root_seed=root_seed,
                observation_count=len(differences),
                block_length=block_length,
            )
            replicated = math.fsum(differences[index] for index in draw.value) / len(differences)
            return _positive_zero(replicated - mean_difference), draw.evidence

        screen = _adaptive_monte_carlo_screen(
            statistic_id=statistic_id,
            observed_statistic=mean_difference,
            replicate=replicate,
            comparison="TWO_SIDED",
            replication_ladder=SCORE_REPLICATION_LADDER,
        )
    return PairedScoreComparison(
        comparison_id=comparison.comparison_id,
        comparison_identity_id=comparison_identity_id,
        protocol_calculation_id=candidate_scope[0],
        horizon_sessions=1,
        confidence_level=candidate_scope[1],
        score_id=comparison.score_id,
        direction=comparison.direction,
        candidate_model_id=candidate_first.forecast.model_id,
        candidate_evaluation_method=candidate_first.forecast.evaluation_method,
        challenger_model_id=challenger_first.forecast.model_id,
        challenger_evaluation_method=challenger_first.forecast.evaluation_method,
        common_schedule_indices=common,
        candidate_omitted_indices=candidate_omitted,
        challenger_omitted_indices=challenger_omitted,
        mean_difference=mean_difference,
        uncertainty=uncertainty,
        adjusted_p_value=None,
        screen=screen,
    )


@dataclass(frozen=True, slots=True)
class HolmFamilyResult:
    multiplicity_policy_id: str
    availability: ResultAvailability
    reason_code: FindingCode | None
    comparisons: tuple[PairedScoreComparison, ...]


def _comparison_matches_lock(
    row: PairedScoreComparison,
    locked: LockedPairedComparison,
) -> bool:
    return (
        row.comparison_id == locked.comparison_id
        and row.comparison_identity_id == locked.comparison_identity_id
        and row.horizon_sessions == locked.horizon_sessions
        and row.confidence_level == locked.confidence_level
        and row.score_id is locked.score_id
        and row.direction is locked.direction
        and row.candidate_model_id == locked.candidate_identity.model_id
        and row.candidate_evaluation_method is locked.candidate_identity.evaluation_method
        and row.challenger_model_id == locked.challenger_identity.model_id
        and row.challenger_evaluation_method is locked.challenger_identity.evaluation_method
    )


def apply_holm_family(
    protocol: BacktestProtocolGraph,
    comparisons: tuple[PairedScoreComparison, ...],
) -> HolmFamilyResult:
    """Attach diagnostic Holm step-down adjusted p-values, with no binary decision."""

    if (
        type(protocol) is not BacktestProtocolGraph
        or type(comparisons) is not tuple
        or not comparisons
        or any(type(row) is not PairedScoreComparison for row in comparisons)
    ):
        raise _error("BACKTEST_HOLM_FAMILY_INVALID", "comparisons")
    first = comparisons[0]
    if any(
        row.protocol_calculation_id != first.protocol_calculation_id
        or row.horizon_sessions != first.horizon_sessions
        or row.confidence_level != first.confidence_level
        or row.score_id is not first.score_id
        for row in comparisons
    ):
        raise _error("BACKTEST_HOLM_FAMILY_INVALID", "family_scope")
    if first.protocol_calculation_id != protocol.calculation.calculation_id:
        raise _error("BACKTEST_HOLM_FAMILY_INVALID", "protocol_calculation_id")
    expected = protocol.lock_spec.comparison_family(
        horizon_sessions=first.horizon_sessions,
        confidence_level=first.confidence_level,
        score_id=first.score_id,
    )
    supplied = {row.comparison_id: row for row in comparisons}
    if (
        len(supplied) != len(comparisons)
        or tuple(sorted(supplied)) != tuple(sorted(row.comparison_id for row in expected))
        or any(not _comparison_matches_lock(supplied[row.comparison_id], row) for row in expected)
    ):
        raise _error("BACKTEST_HOLM_FAMILY_INCOMPLETE", "comparisons")
    if any(row.raw_p_value is None for row in comparisons):
        raise _error("BACKTEST_HOLM_FAMILY_INCOMPLETE", "raw_p_value")
    ordered = sorted(
        comparisons,
        key=lambda row: (cast(float, row.raw_p_value), row.comparison_identity_id),
    )
    adjusted_by_id: dict[str, float] = {}
    running = 0.0
    family_count = len(ordered)
    for index, row in enumerate(ordered):
        adjusted = min(1.0, (family_count - index) * cast(float, row.raw_p_value))
        running = max(running, adjusted)
        adjusted_by_id[row.comparison_identity_id] = running
    return HolmFamilyResult(
        multiplicity_policy_id=HOLM_POLICY_ID,
        availability=ResultAvailability.AVAILABLE,
        reason_code=None,
        comparisons=tuple(
            replace(
                supplied[row.comparison_id],
                adjusted_p_value=adjusted_by_id[row.comparison_identity_id],
            )
            for row in expected
        ),
    )


@dataclass(frozen=True, slots=True)
class ExpectedTargetSession:
    expected_schedule_index: int
    target_session: date

    def __post_init__(self) -> None:
        if type(self.expected_schedule_index) is not int or self.expected_schedule_index < 0:
            raise _error("BACKTEST_ROLLING_SCHEDULE_INVALID", "expected_schedule_index")
        if isinstance(self.target_session, datetime) or not isinstance(self.target_session, date):
            raise _error("BACKTEST_ROLLING_SCHEDULE_INVALID", "target_session")


@dataclass(frozen=True, slots=True)
class RollingWindowMetrics:
    observation_count: int
    expected_exception_count: float
    strict_exception_count: int
    inclusive_exception_count: int
    coverage_exception_count: int
    observed_coverage_rate: float
    severity: SeveritySummary
    scores: ScoreSummary
    coverage_diagnostics: CoverageDiagnostics | None


@dataclass(frozen=True, slots=True)
class RollingWindowResult:
    window_size: int
    window_start_index: int
    window_end_index: int
    window_start_session: date
    window_end_session: date
    effective_observation_count: int
    availability: ResultAvailability
    reason_code: FindingCode | None
    metrics: RollingWindowMetrics | None


@dataclass(frozen=True, slots=True)
class RollingView:
    window_size: int
    windows: tuple[RollingWindowResult, ...]


def build_rolling_views(
    series: OneSessionSeries,
    expected_targets: tuple[ExpectedTargetSession, ...],
    *,
    root_seed: int,
) -> tuple[RollingView, ...]:
    """Build exact 60/250-schedule-index views without compressing missing rows."""

    if (
        type(series) is not OneSessionSeries
        or type(expected_targets) is not tuple
        or not expected_targets
        or any(type(item) is not ExpectedTargetSession for item in expected_targets)
    ):
        raise _error("BACKTEST_ROLLING_INPUT_INVALID", "series_or_schedule")
    indices = tuple(item.expected_schedule_index for item in expected_targets)
    sessions = tuple(item.target_session for item in expected_targets)
    if indices != series.expected_schedule_indices or any(
        right <= left for left, right in zip(sessions, sessions[1:], strict=False)
    ):
        raise _error("BACKTEST_ROLLING_SCHEDULE_INVALID", "expected_targets")
    session_by_index = dict(zip(indices, sessions, strict=True))
    if any(
        row.source.target_session != session_by_index[row.expected_schedule_index]
        for row in series.rows
    ):
        raise _error("BACKTEST_ROLLING_SCHEDULE_INVALID", "row_target_session")
    rows_by_index = {row.expected_schedule_index: row for row in series.rows}
    views: list[RollingView] = []
    for window_size in ROLLING_WINDOWS:
        results: list[RollingWindowResult] = []
        for end_position in range(window_size - 1, len(expected_targets)):
            window_targets = expected_targets[end_position - window_size + 1 : end_position + 1]
            window_indices = tuple(item.expected_schedule_index for item in window_targets)
            window_rows = tuple(
                rows_by_index[index] for index in window_indices if index in rows_by_index
            )
            first_target = window_targets[0]
            last_target = window_targets[-1]
            if len(window_rows) != window_size:
                results.append(
                    RollingWindowResult(
                        window_size=window_size,
                        window_start_index=first_target.expected_schedule_index,
                        window_end_index=last_target.expected_schedule_index,
                        window_start_session=first_target.target_session,
                        window_end_session=last_target.target_session,
                        effective_observation_count=len(window_rows),
                        availability=ResultAvailability.NOT_APPLICABLE,
                        reason_code=_INCOMPLETE_WINDOW,
                        metrics=None,
                    )
                )
                continue
            window_series = OneSessionSeries(window_indices, window_rows)
            strict_count = sum(row.model_exception for row in window_rows)
            inclusive_count = sum(row.inclusive_exception for row in window_rows)
            coverage_count = sum(row.coverage_exception for row in window_rows)
            p = 1.0 - series.confidence_level
            detailed_coverage = (
                coverage_diagnostics(
                    window_series,
                    root_seed=root_seed,
                    slice_id=(f"ROLLING_{window_size}_END_{last_target.expected_schedule_index}"),
                )
                if window_size == 250
                else None
            )
            results.append(
                RollingWindowResult(
                    window_size=window_size,
                    window_start_index=first_target.expected_schedule_index,
                    window_end_index=last_target.expected_schedule_index,
                    window_start_session=first_target.target_session,
                    window_end_session=last_target.target_session,
                    effective_observation_count=window_size,
                    availability=ResultAvailability.AVAILABLE,
                    reason_code=None,
                    metrics=RollingWindowMetrics(
                        observation_count=window_size,
                        expected_exception_count=window_size * p,
                        strict_exception_count=strict_count,
                        inclusive_exception_count=inclusive_count,
                        coverage_exception_count=coverage_count,
                        observed_coverage_rate=coverage_count / window_size,
                        severity=severity_summary(window_series),
                        scores=score_summary(window_series),
                        coverage_diagnostics=detailed_coverage,
                    ),
                )
            )
        views.append(RollingView(window_size=window_size, windows=tuple(results)))
    return tuple(views)


@dataclass(frozen=True, slots=True)
class SpyLogReturnObservation:
    """One point-in-time SPY adjusted-close log return used only for regimes."""

    source_schedule_index: int
    session: date
    log_return: float
    available_at: datetime
    source_observation_id: str
    benchmark_policy_id: str = SPY_BENCHMARK_POLICY_ID
    reference_security_id: str = SPY_SECURITY_ID
    reference_symbol: str = SPY_TIINGO_SYMBOL

    def __post_init__(self) -> None:
        if type(self.source_schedule_index) is not int or self.source_schedule_index < 0:
            raise _error("BACKTEST_REGIME_REFERENCE_INVALID", "source_schedule_index")
        if isinstance(self.session, datetime) or not isinstance(self.session, date):
            raise _error("BACKTEST_REGIME_REFERENCE_INVALID", "session")
        _finite(self.log_return, field="log_return")
        try:
            available_at = to_utc_instant(self.available_at)
        except ValueError:
            raise _error("BACKTEST_REGIME_REFERENCE_INVALID", "available_at") from None
        if available_at.date() < self.session:
            raise _error("BACKTEST_REGIME_REFERENCE_INVALID", "available_at")
        if (
            type(self.source_observation_id) is not str
            or _SHA256_ID.fullmatch(self.source_observation_id) is None
            or type(self.benchmark_policy_id) is not str
            or not self.benchmark_policy_id
            or type(self.reference_security_id) is not str
            or not self.reference_security_id
            or type(self.reference_symbol) is not str
            or not self.reference_symbol
        ):
            raise _error("BACKTEST_REGIME_REFERENCE_INVALID", "source_scope")
        object.__setattr__(self, "available_at", available_at)


@dataclass(frozen=True, slots=True)
class SpyRegimeDefinition:
    regime_definition_id: str
    regime_policy_id: str
    benchmark_policy_id: str
    reference_security_id: str
    reference_symbol: str
    calibration_observation_count: int
    calibration_first_session: date
    calibration_last_session: date
    lower_threshold: float
    upper_threshold: float
    calibration_volatility_checksum: str
    reference_source_checksum: str
    frozen_at: datetime
    holdout_opened_at: datetime


def _validated_spy_observations(
    observations: tuple[SpyLogReturnObservation, ...],
    *,
    allow_empty: bool,
) -> tuple[SpyLogReturnObservation, ...]:
    if (
        type(observations) is not tuple
        or (not observations and not allow_empty)
        or any(type(item) is not SpyLogReturnObservation for item in observations)
    ):
        raise _error("BACKTEST_REGIME_REFERENCE_INVALID", "observations")
    indices = tuple(item.source_schedule_index for item in observations)
    sessions = tuple(item.session for item in observations)
    if (
        indices != tuple(sorted(indices))
        or len(set(indices)) != len(indices)
        or any(right != left + 1 for left, right in zip(indices, indices[1:], strict=False))
        or any(right <= left for left, right in zip(sessions, sessions[1:], strict=False))
        or len({item.source_observation_id for item in observations}) != len(observations)
        or any(
            item.benchmark_policy_id != SPY_BENCHMARK_POLICY_ID
            or item.reference_security_id != SPY_SECURITY_ID
            or item.reference_symbol != SPY_TIINGO_SYMBOL
            for item in observations
        )
    ):
        raise _error("BACKTEST_REGIME_REFERENCE_INVALID", "observation_order")
    if observations:
        calendar = USEquitiesCalendar()
        try:
            first_index = (
                len(
                    calendar.sessions_in_range(
                        US_EQUITIES_CALENDAR_SUPPORT_START,
                        observations[0].session,
                    )
                )
                - 1
            )
            expected_session = observations[0].session
            for position, observation in enumerate(observations):
                if (
                    observation.source_schedule_index != first_index + position
                    or observation.session != expected_session
                ):
                    raise _error(
                        "BACKTEST_REGIME_SOURCE_SCHEDULE_MISMATCH",
                        "source_schedule_index",
                    )
                if position + 1 < len(observations):
                    expected_session = calendar.next_session(expected_session).session_date
        except ValueError:
            raise _error("BACKTEST_REGIME_REFERENCE_INVALID", "session") from None
    return observations


def _sample_annualized_volatility(values: tuple[float, ...]) -> float:
    if len(values) != REGIME_VOLATILITY_WINDOW:
        raise _error("BACKTEST_REGIME_WINDOW_INVALID", "log_returns")
    mean = math.fsum(values) / len(values)
    variance = math.fsum((value - mean) ** 2 for value in values) / (len(values) - 1)
    volatility = math.sqrt(max(0.0, variance)) * math.sqrt(252.0)
    if not math.isfinite(volatility):
        raise _error("BACKTEST_REGIME_NUMERICAL_INVALID", "annualized_volatility")
    return _positive_zero(volatility)


def _valid_trailing_volatilities(
    observations: tuple[SpyLogReturnObservation, ...],
) -> tuple[tuple[SpyLogReturnObservation, float], ...]:
    values: list[tuple[SpyLogReturnObservation, float]] = []
    for end_position in range(REGIME_VOLATILITY_WINDOW - 1, len(observations)):
        window = observations[end_position - REGIME_VOLATILITY_WINDOW + 1 : end_position + 1]
        first_index = window[0].source_schedule_index
        if tuple(item.source_schedule_index for item in window) != tuple(
            range(first_index, first_index + REGIME_VOLATILITY_WINDOW)
        ):
            continue
        values.append(
            (
                window[-1],
                _sample_annualized_volatility(tuple(item.log_return for item in window)),
            )
        )
    return tuple(values)


def calibrate_spy_regime_definition(
    observations: tuple[SpyLogReturnObservation, ...],
    *,
    first_evaluation_session: date,
    frozen_at: datetime,
    holdout_opened_at: datetime,
) -> SpyRegimeDefinition:
    """Freeze one no-interpolation SPY regime definition before holdout opening."""

    checked = _validated_spy_observations(observations, allow_empty=False)
    if isinstance(first_evaluation_session, datetime) or not isinstance(
        first_evaluation_session, date
    ):
        raise _error("BACKTEST_REGIME_CALIBRATION_INVALID", "first_evaluation_session")
    try:
        frozen = to_utc_instant(frozen_at)
        opened = to_utc_instant(holdout_opened_at)
    except ValueError:
        raise _error("BACKTEST_REGIME_CALIBRATION_INVALID", "freeze_or_open_instant") from None
    if frozen >= opened or frozen.date() >= first_evaluation_session:
        raise _error("BACKTEST_REGIME_CALIBRATION_LOOKAHEAD", "frozen_at")
    eligible = tuple(
        item
        for item in checked
        if item.session < first_evaluation_session and item.available_at <= frozen
    )
    trailing = _valid_trailing_volatilities(eligible)
    if len(trailing) < REGIME_CALIBRATION_OBSERVATIONS:
        raise _error("BACKTEST_REGIME_CALIBRATION_INSUFFICIENT", "observations")
    volatilities = tuple(value for _, value in trailing)
    lower = _empirical_inverse_cdf(volatilities, 1.0 / 3.0)
    upper = _empirical_inverse_cdf(volatilities, 2.0 / 3.0)
    volatility_checksum = checksum_float64_values(
        volatilities,
        algorithm_id="SPY_TRAILING_VOLATILITY_CALIBRATION_V1",
    )
    reference_checksum = canonical_sha256_id(
        {
            "observations": [
                {
                    "available_at": canonical_instant(item.available_at),
                    "source_schedule_index": item.source_schedule_index,
                    "log_return": item.log_return,
                    "session": item.session.isoformat(),
                    "source_observation_id": item.source_observation_id,
                }
                for item in eligible
            ],
            "reference_security_id": SPY_SECURITY_ID,
            "reference_symbol": SPY_TIINGO_SYMBOL,
        }
    )
    payload = {
        "benchmark_policy_id": SPY_BENCHMARK_POLICY_ID,
        "calibration_first_session": trailing[0][0].session.isoformat(),
        "calibration_last_session": trailing[-1][0].session.isoformat(),
        "calibration_observation_count": len(trailing),
        "calibration_volatility_checksum": volatility_checksum,
        "frozen_at": canonical_instant(frozen),
        "lower_threshold": lower,
        "reference_security_id": SPY_SECURITY_ID,
        "reference_source_checksum": reference_checksum,
        "reference_symbol": SPY_TIINGO_SYMBOL,
        "regime_policy_id": SPY_REGIME_POLICY_ID,
        "upper_threshold": upper,
    }
    return SpyRegimeDefinition(
        regime_definition_id=canonical_sha256_id(payload),
        regime_policy_id=SPY_REGIME_POLICY_ID,
        benchmark_policy_id=SPY_BENCHMARK_POLICY_ID,
        reference_security_id=SPY_SECURITY_ID,
        reference_symbol=SPY_TIINGO_SYMBOL,
        calibration_observation_count=len(trailing),
        calibration_first_session=trailing[0][0].session,
        calibration_last_session=trailing[-1][0].session,
        lower_threshold=lower,
        upper_threshold=upper,
        calibration_volatility_checksum=volatility_checksum,
        reference_source_checksum=reference_checksum,
        frozen_at=frozen,
        holdout_opened_at=opened,
    )


def _validate_regime_definition(definition: SpyRegimeDefinition) -> None:
    if (
        type(definition) is not SpyRegimeDefinition
        or _SHA256_ID.fullmatch(definition.regime_definition_id) is None
        or definition.regime_policy_id != SPY_REGIME_POLICY_ID
        or definition.benchmark_policy_id != SPY_BENCHMARK_POLICY_ID
        or definition.reference_security_id != SPY_SECURITY_ID
        or definition.reference_symbol != SPY_TIINGO_SYMBOL
        or definition.calibration_observation_count < REGIME_CALIBRATION_OBSERVATIONS
        or isinstance(definition.calibration_first_session, datetime)
        or not isinstance(definition.calibration_first_session, date)
        or isinstance(definition.calibration_last_session, datetime)
        or not isinstance(definition.calibration_last_session, date)
        or definition.calibration_first_session > definition.calibration_last_session
        or not math.isfinite(definition.lower_threshold)
        or not math.isfinite(definition.upper_threshold)
        or definition.lower_threshold > definition.upper_threshold
        or _SHA256_ID.fullmatch(definition.calibration_volatility_checksum) is None
        or _SHA256_ID.fullmatch(definition.reference_source_checksum) is None
    ):
        raise _error("BACKTEST_REGIME_DEFINITION_INVALID", "definition")
    try:
        frozen = to_utc_instant(definition.frozen_at)
        opened = to_utc_instant(definition.holdout_opened_at)
    except ValueError:
        raise _error("BACKTEST_REGIME_DEFINITION_INVALID", "definition_instant") from None
    if frozen >= opened:
        raise _error("BACKTEST_REGIME_DEFINITION_INVALID", "definition_instant")
    expected_id = canonical_sha256_id(
        {
            "benchmark_policy_id": definition.benchmark_policy_id,
            "calibration_first_session": definition.calibration_first_session.isoformat(),
            "calibration_last_session": definition.calibration_last_session.isoformat(),
            "calibration_observation_count": definition.calibration_observation_count,
            "calibration_volatility_checksum": definition.calibration_volatility_checksum,
            "frozen_at": canonical_instant(frozen),
            "lower_threshold": definition.lower_threshold,
            "reference_security_id": definition.reference_security_id,
            "reference_source_checksum": definition.reference_source_checksum,
            "reference_symbol": definition.reference_symbol,
            "regime_policy_id": definition.regime_policy_id,
            "upper_threshold": definition.upper_threshold,
        }
    )
    if definition.regime_definition_id != expected_id:
        raise _error("BACKTEST_REGIME_DEFINITION_INVALID", "regime_definition_id")


@dataclass(frozen=True, slots=True)
class SpyRegimeAssignment:
    expected_schedule_index: int
    target_session: date
    regime_definition_id: str
    availability: ResultAvailability
    reason_code: FindingCode | None
    regime: VolatilityRegime | None
    annualized_volatility: float | None
    reference_observation_count: int
    reference_window_start_session: date | None
    reference_window_end_session: date | None
    reference_window_checksum: str | None


def assign_spy_regime(
    definition: SpyRegimeDefinition,
    observations: tuple[SpyLogReturnObservation, ...],
    *,
    forecast_expected_schedule_index: int,
    forecast_origin_session: date,
    target_session: date,
    forecast_information_cutoff_at: datetime,
) -> SpyRegimeAssignment:
    """Assign a forecast-time regime from the exact prior-60 absolute XNYS returns."""

    _validate_regime_definition(definition)
    if type(forecast_expected_schedule_index) is not int or forecast_expected_schedule_index < 0:
        raise _error("BACKTEST_REGIME_ASSIGNMENT_INVALID", "expected_schedule_index")
    if (
        isinstance(forecast_origin_session, datetime)
        or not isinstance(forecast_origin_session, date)
        or isinstance(target_session, datetime)
        or not isinstance(target_session, date)
    ):
        raise _error("BACKTEST_REGIME_ASSIGNMENT_INVALID", "target_session")
    try:
        cutoff = to_utc_instant(forecast_information_cutoff_at)
    except ValueError:
        raise _error(
            "BACKTEST_REGIME_ASSIGNMENT_INVALID",
            "forecast_information_cutoff_at",
        ) from None
    if definition.frozen_at > cutoff:
        raise _error("BACKTEST_REGIME_ASSIGNMENT_LOOKAHEAD", "regime_definition")

    def unavailable(reference_count: int) -> SpyRegimeAssignment:
        return SpyRegimeAssignment(
            expected_schedule_index=forecast_expected_schedule_index,
            target_session=target_session,
            regime_definition_id=definition.regime_definition_id,
            availability=ResultAvailability.NOT_APPLICABLE,
            reason_code=_REGIME_DATA_UNAVAILABLE,
            regime=None,
            annualized_volatility=None,
            reference_observation_count=reference_count,
            reference_window_start_session=None,
            reference_window_end_session=None,
            reference_window_checksum=None,
        )

    calendar = USEquitiesCalendar()
    try:
        origin_session = calendar.session(forecast_origin_session)
        calendar.session(target_session)
        if (
            cutoff != origin_session.close_at
            or target_session != calendar.next_session(forecast_origin_session).session_date
        ):
            raise ValueError("forecast timing does not match the XNYS origin")
        checked = _validated_spy_observations(observations, allow_empty=True)
    except (BacktestStatisticError, ValueError):
        return unavailable(0)
    if any(
        item.session >= forecast_origin_session or item.available_at > cutoff for item in checked
    ):
        return unavailable(0)
    required_sessions_reversed: list[date] = []
    cursor = forecast_origin_session
    try:
        for _ in range(REGIME_VOLATILITY_WINDOW):
            cursor = calendar.previous_session(cursor).session_date
            required_sessions_reversed.append(cursor)
    except ValueError:
        return unavailable(0)
    required_sessions = tuple(reversed(required_sessions_reversed))
    selected = checked[-REGIME_VOLATILITY_WINDOW:]
    if (
        len(selected) != REGIME_VOLATILITY_WINDOW
        or tuple(item.session for item in selected) != required_sessions
    ):
        return unavailable(len(selected))
    volatility = _sample_annualized_volatility(tuple(item.log_return for item in selected))
    if volatility <= definition.lower_threshold:
        regime = VolatilityRegime.LOW_VOLATILITY
    elif volatility <= definition.upper_threshold:
        regime = VolatilityRegime.NORMAL_VOLATILITY
    else:
        regime = VolatilityRegime.HIGH_VOLATILITY
    window_checksum = canonical_sha256_id(
        {
            "forecast_information_cutoff_at": canonical_instant(cutoff),
            "regime_definition_id": definition.regime_definition_id,
            "source_observations": [
                {
                    "session": item.session.isoformat(),
                    "source_observation_id": item.source_observation_id,
                    "source_schedule_index": item.source_schedule_index,
                }
                for item in selected
            ],
        }
    )
    return SpyRegimeAssignment(
        expected_schedule_index=forecast_expected_schedule_index,
        target_session=target_session,
        regime_definition_id=definition.regime_definition_id,
        availability=ResultAvailability.AVAILABLE,
        reason_code=None,
        regime=regime,
        annualized_volatility=volatility,
        reference_observation_count=REGIME_VOLATILITY_WINDOW,
        reference_window_start_session=selected[0].session,
        reference_window_end_session=selected[-1].session,
        reference_window_checksum=window_checksum,
    )


@dataclass(frozen=True, slots=True)
class RegimeCellSummary:
    regime: VolatilityRegime
    availability: ResultAvailability
    reason_code: FindingCode | None
    observation_count: int
    expected_exception_count: float
    strict_exception_count: int
    inclusive_exception_count: int
    coverage_exception_count: int
    observed_coverage_rate: float | None
    coverage_interval: ClopperPearsonInterval | None
    scores: ScoreSummary | None
    severity: SeveritySummary | None
    median_raw_var: float | None
    median_raw_es: float | None
    evidence_class: OneSessionEvidenceClass | None
    sample_size_supports_inference: bool
    finding_codes: tuple[FindingCode, ...]


@dataclass(frozen=True, slots=True)
class RegimeView:
    regime_definition_id: str
    assigned_observation_count: int
    unavailable_assignment_count: int
    cells: tuple[RegimeCellSummary, ...]


def summarize_regimes(
    series: OneSessionSeries,
    assignments: tuple[SpyRegimeAssignment, ...],
) -> RegimeView:
    """Aggregate only forecast-time labels; unavailable labels remain unassigned."""

    if type(assignments) is not tuple or any(
        type(item) is not SpyRegimeAssignment for item in assignments
    ):
        raise _error("BACKTEST_REGIME_SUMMARY_INVALID", "assignments")
    assignment_indices = tuple(item.expected_schedule_index for item in assignments)
    if (
        not assignments
        or len(set(assignment_indices)) != len(assignment_indices)
        or set(assignment_indices) != {row.expected_schedule_index for row in series.rows}
        or len({item.regime_definition_id for item in assignments}) != 1
    ):
        raise _error("BACKTEST_REGIME_SUMMARY_INVALID", "assignment_scope")
    assignments_by_index = {item.expected_schedule_index: item for item in assignments}
    if any(
        item.target_session
        != next(
            row.source.target_session
            for row in series.rows
            if row.expected_schedule_index == item.expected_schedule_index
        )
        or (
            item.availability is ResultAvailability.AVAILABLE
            and (item.regime is None or item.annualized_volatility is None)
        )
        or (item.availability is not ResultAvailability.AVAILABLE and item.regime is not None)
        for item in assignments
    ):
        raise _error("BACKTEST_REGIME_SUMMARY_INVALID", "assignment")
    cells: list[RegimeCellSummary] = []
    p = 1.0 - series.confidence_level
    for regime in VolatilityRegime:
        rows = tuple(
            row
            for row in series.rows
            if assignments_by_index[row.expected_schedule_index].regime is regime
        )
        if not rows:
            cells.append(
                RegimeCellSummary(
                    regime=regime,
                    availability=ResultAvailability.NOT_APPLICABLE,
                    reason_code=_REGIME_DATA_UNAVAILABLE,
                    observation_count=0,
                    expected_exception_count=0.0,
                    strict_exception_count=0,
                    inclusive_exception_count=0,
                    coverage_exception_count=0,
                    observed_coverage_rate=None,
                    coverage_interval=None,
                    scores=None,
                    severity=None,
                    median_raw_var=None,
                    median_raw_es=None,
                    evidence_class=None,
                    sample_size_supports_inference=False,
                    finding_codes=(_REGIME_DATA_UNAVAILABLE,),
                )
            )
            continue
        cell_series = OneSessionSeries(series.expected_schedule_indices, rows)
        count = len(rows)
        coverage_count = sum(row.coverage_exception for row in rows)
        raw_es_values = tuple(row.source.raw_es for row in rows if row.source.raw_es is not None)
        descriptive = count < MINIMUM_INFERENCE_OBSERVATIONS
        findings = (_REGIME_DESCRIPTIVE,) if descriptive else ()
        cells.append(
            RegimeCellSummary(
                regime=regime,
                availability=ResultAvailability.AVAILABLE,
                reason_code=None,
                observation_count=count,
                expected_exception_count=count * p,
                strict_exception_count=sum(row.model_exception for row in rows),
                inclusive_exception_count=sum(row.inclusive_exception for row in rows),
                coverage_exception_count=coverage_count,
                observed_coverage_rate=coverage_count / count,
                coverage_interval=clopper_pearson_interval(
                    coverage_count,
                    count,
                    confidence_level=0.95,
                ),
                scores=score_summary(cell_series),
                severity=severity_summary(cell_series),
                median_raw_var=float(median(row.source.raw_var for row in rows)),
                median_raw_es=(None if not raw_es_values else float(median(raw_es_values))),
                evidence_class=classify_one_session_evidence(count),
                sample_size_supports_inference=not descriptive,
                finding_codes=findings,
            )
        )
    return RegimeView(
        regime_definition_id=assignments[0].regime_definition_id,
        assigned_observation_count=sum(
            item.availability is ResultAvailability.AVAILABLE for item in assignments
        ),
        unavailable_assignment_count=sum(
            item.availability is not ResultAvailability.AVAILABLE for item in assignments
        ),
        cells=tuple(cells),
    )


def classify_one_session_evidence(common_observation_count: int) -> OneSessionEvidenceClass:
    """Apply the closed one-session evidence-count vocabulary; zero fails closed."""

    if type(common_observation_count) is not int or common_observation_count <= 0:
        raise _error(
            "BACKTEST_EVIDENCE_NO_COMMON_OBSERVATIONS",
            "common_observation_count",
        )
    if common_observation_count < MINIMUM_INFERENCE_OBSERVATIONS:
        return OneSessionEvidenceClass.DESCRIPTIVE_ONLY
    if common_observation_count < PROMOTION_SAMPLE_OBSERVATIONS:
        return OneSessionEvidenceClass.RESEARCH_INFERENCE_LIMITED_POWER
    return OneSessionEvidenceClass.PROMOTION_SAMPLE_ELIGIBLE


def interpret_calibration_evidence(
    common_observation_count: int,
    primary_screens: tuple[MonteCarloScreen, ...],
    *,
    material_limitation_codes: tuple[FindingCode, ...] = (),
) -> CalibrationEvidenceInterpretation:
    """Return cautious screen language without turning non-rejection into proof."""

    if (
        type(common_observation_count) is not int
        or common_observation_count < 0
        or type(primary_screens) is not tuple
        or any(type(item) is not MonteCarloScreen for item in primary_screens)
        or type(material_limitation_codes) is not tuple
        or any(type(item) is not FindingCode for item in material_limitation_codes)
    ):
        raise _error("BACKTEST_EVIDENCE_INTERPRETATION_INVALID", "evidence")
    if common_observation_count < MINIMUM_INFERENCE_OBSERVATIONS:
        return CalibrationEvidenceInterpretation.NOT_ENOUGH_EVIDENCE
    classifications = tuple(item.classification for item in primary_screens)
    if ScreenClassification.RED_STATISTICAL_SCREEN in classifications:
        return CalibrationEvidenceInterpretation.CONCERN
    if (
        material_limitation_codes
        or not classifications
        or any(
            classification is not ScreenClassification.NO_REJECTION_AT_5_PERCENT
            for classification in classifications
        )
    ):
        return CalibrationEvidenceInterpretation.WATCH
    return CalibrationEvidenceInterpretation.NO_EVIDENCE_OF_MISCALIBRATION


__all__ = [
    "CONDITIONAL_PERMUTATION_POLICY_ID",
    "FINITE_BERNOULLI_POLICY_ID",
    "HOLM_POLICY_ID",
    "MINIMUM_INFERENCE_OBSERVATIONS",
    "ONE_SESSION_STATISTICS_POLICY_ID",
    "PREDICTIVE_MASS_TOLERANCE",
    "PROMOTION_SAMPLE_OBSERVATIONS",
    "REGIME_CALIBRATION_OBSERVATIONS",
    "REGIME_VOLATILITY_WINDOW",
    "ROLLING_WINDOWS",
    "SPY_BENCHMARK_POLICY_ID",
    "SPY_REGIME_POLICY_ID",
    "SPY_SECURITY_ID",
    "SPY_TIINGO_SYMBOL",
    "STATIONARY_BOOTSTRAP_POLICY_ID",
    "AsymptoticPValues",
    "BacktestStatisticError",
    "BootstrapBlockRole",
    "BootstrapEstimate",
    "CalibrationEvidenceInterpretation",
    "ClopperPearsonInterval",
    "CoverageDiagnostics",
    "ExpectedTargetSession",
    "HolmFamilyResult",
    "LikelihoodRatioValues",
    "MonteCarloScreen",
    "OneSessionEvidenceClass",
    "OneSessionRowInput",
    "OneSessionRowMetrics",
    "OneSessionSeries",
    "OneSessionSummary",
    "PairedScoreComparison",
    "PairedScorePlan",
    "PercentileInterval",
    "RegimeCellSummary",
    "RegimeView",
    "RollingView",
    "RollingWindowMetrics",
    "RollingWindowResult",
    "ScoreId",
    "ScoreSummary",
    "ScreenClassification",
    "SeveritySummary",
    "SpyLogReturnObservation",
    "SpyRegimeAssignment",
    "SpyRegimeDefinition",
    "TransitionCounts",
    "VolatilityRegime",
    "apply_holm_family",
    "assign_spy_regime",
    "asymptotic_lr_p_values",
    "build_rolling_views",
    "calibrate_spy_regime_definition",
    "classify_one_session_evidence",
    "clopper_pearson_interval",
    "compare_paired_scores",
    "coverage_diagnostics",
    "evaluate_one_session_row",
    "finite_lr_screen",
    "integer_ceil_cuberoot",
    "interpret_calibration_evidence",
    "likelihood_ratio_values",
    "score_summary",
    "severity_summary",
    "stationary_block_lengths",
    "stationary_bootstrap_uncertainty",
    "summarize_one_session",
    "summarize_regimes",
    "transition_counts",
    "z2_primary_screen",
]
