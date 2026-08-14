"""Deterministic risk-owned current-mix retail descriptive analytics.

The module consumes already validated portfolio and no-fill return histories. It owns
all M5 financial transformations and emits persistence-neutral immutable values; it
does not know about artifact schemas, source locators, presentation, HTTP, or reports.
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Final, cast

from equity_risk_engine.data.returns import AlignedReturnHistory
from equity_risk_engine.data.snapshots import RetailPortfolioSnapshot
from equity_risk_engine.domain.provenance import HistoryOrigin
from equity_risk_engine.domain.vocabulary import FailureCode, HistoricalMode

RETAIL_ANALYTICS_POLICY_ID: Final = "RETAIL_ANALYTICS_V1"
ANNUALIZATION_SESSIONS: Final = 252
MAXIMUM_DRAWDOWN_SESSIONS: Final = 1250
MINIMUM_DRAWDOWN_SESSIONS: Final = 750

_ONE_SESSION_METHODS: Final = (
    "ANALYTICAL",
    "ANALYTICAL_DELTA_T",
    "DETERMINISTIC_FILTERED_HISTORICAL_1D",
    "EMPIRICAL_HISTORICAL",
    "NORMAL_MONTE_CARLO_VALIDATION",
)
_ONE_SESSION_RANGE_METHODS: Final = _ONE_SESSION_METHODS[:-1]
_TEN_SESSION_METHODS: Final = (
    "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
    "DIRECT_HISTORICAL_10D_CONTROL",
)
_ONE_SESSION_CELLS: Final = (
    ("ES", 0.975, "es_975"),
    ("ES", 0.99, "es_99"),
    ("VAR", 0.95, "var_95"),
    ("VAR", 0.975, "var_975"),
    ("VAR", 0.99, "var_99"),
)
_TEN_SESSION_CELLS: Final = (
    ("ES", 0.975, "es_975"),
    ("VAR", 0.975, "var_975"),
    ("VAR", 0.99, "var_99"),
)
_BASE_METRIC_IDS: Final = (
    "annualized_portfolio_volatility",
    "diversification_benefit_absolute",
    "diversification_benefit_relative",
    "effective_holdings",
    "hhi",
    "maximum_drawdown",
    "scenario_var_contribution",
    "sector_concentration",
    "spy_beta",
    "spy_correlation",
)
_RISK_FRACTION_IDS: Final = tuple(
    f"risk_fraction.{method.lower()}.{horizon}.{cell_id}"
    for methods, horizon, cells in (
        (_ONE_SESSION_METHODS, "one_session", _ONE_SESSION_CELLS),
        (_TEN_SESSION_METHODS, "ten_sessions", _TEN_SESSION_CELLS),
    )
    for method in methods
    for _measure, _confidence, cell_id in cells
)
_MODEL_RANGE_IDS: Final = tuple(
    f"model_range.{horizon}.{cell_id}.{statistic}.{unit}"
    for horizon, cells in (
        ("one_session", _ONE_SESSION_CELLS),
        ("ten_sessions", _TEN_SESSION_CELLS),
    )
    for _measure, _confidence, cell_id in cells
    for statistic in ("dispersion", "maximum", "minimum")
    for unit in ("portfolio_fraction", "usd")
)
RETAIL_ANALYTICS_METRIC_IDS: Final = tuple(
    sorted((*_BASE_METRIC_IDS, *_RISK_FRACTION_IDS, *_MODEL_RANGE_IDS))
)
if len(RETAIL_ANALYTICS_METRIC_IDS) != 89:  # pragma: no cover - import invariant
    raise RuntimeError("invalid retail analytics registry")


class RetailAvailability(StrEnum):
    """Closed stored-value availability states used by M5 risk output."""

    AVAILABLE = "AVAILABLE"
    NOT_AVAILABLE = "NOT_AVAILABLE"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    FAILED = "FAILED"


class RetailAnalyticsError(ValueError):
    """Stable fail-closed retail analytics input or calculation failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> RetailAnalyticsError:
    return RetailAnalyticsError(FailureCode(code), field=field)


def _finite(value: object, *, field: str) -> float:
    if type(value) is not float or not math.isfinite(value):
        raise _error("RETAIL_ANALYTICS_VALUE_INVALID", field)
    return value


def _finite_nonnegative(value: object, *, field: str) -> float:
    checked = _finite(value, field=field)
    if checked < 0.0:
        raise _error("RETAIL_ANALYTICS_VALUE_INVALID", field)
    return checked


@dataclass(frozen=True, slots=True, init=False)
class RetailReturnPanel:
    """Exact complete holding/SPY rows used by every descriptive calculation."""

    holding_return_snapshot_id: str
    benchmark_return_snapshot_id: str
    holding_source_market_snapshot_id: str
    benchmark_source_market_snapshot_id: str
    market_data_cutoff: datetime
    forecast_issued_at: datetime
    historical_mode: HistoricalMode
    history_origin: HistoryOrigin
    ordered_security_ids: tuple[str, ...]
    sessions: tuple[date, ...]
    holding_log_returns: tuple[tuple[float, ...], ...]
    benchmark_log_returns: tuple[float | None, ...]

    def __init__(
        self,
        holding_history: object,
        benchmark_history: object,
    ) -> None:
        if (
            type(holding_history) is not AlignedReturnHistory
            or type(benchmark_history) is not AlignedReturnHistory
        ):
            raise _error("RETAIL_ANALYTICS_HISTORY_INVALID", "return_histories")
        holdings = holding_history
        benchmark = benchmark_history
        holding_sessions = tuple(row.end_date for row in holdings.aligned_rows)
        benchmark_by_interval = {
            (row.start_date, row.end_date): row.log_returns[0] for row in benchmark.aligned_rows
        }
        if (
            len(benchmark.ordered_security_ids) != 1
            or benchmark.ordered_security_ids[0] != "OPENFIGI:BBG000BDTBL9"
            or len(holding_sessions) < MINIMUM_DRAWDOWN_SESSIONS
            or len(holding_sessions) > MAXIMUM_DRAWDOWN_SESSIONS
            or holdings.market_data_cutoff != benchmark.market_data_cutoff
            or holdings.forecast_issued_at != benchmark.forecast_issued_at
            or holdings.historical_mode is not benchmark.historical_mode
            or holdings.history_origin is not benchmark.history_origin
            or holding_sessions[-1] > holdings.market_data_cutoff.date()
        ):
            raise _error("RETAIL_ANALYTICS_HISTORY_MISMATCH", "return_histories")
        matrix = tuple(tuple(row.log_returns) for row in holdings.aligned_rows)
        benchmark_values = tuple(
            benchmark_by_interval.get((row.start_date, row.end_date))
            for row in holdings.aligned_rows
        )
        if any(
            len(row) != len(holdings.ordered_security_ids)
            or any(not math.isfinite(value) for value in row)
            for row in matrix
        ) or any(value is not None and not math.isfinite(value) for value in benchmark_values):
            raise _error("RETAIL_ANALYTICS_HISTORY_INVALID", "return_values")
        object.__setattr__(self, "holding_return_snapshot_id", holdings.return_snapshot_id)
        object.__setattr__(self, "benchmark_return_snapshot_id", benchmark.return_snapshot_id)
        object.__setattr__(
            self,
            "holding_source_market_snapshot_id",
            holdings.source_market_snapshot_id,
        )
        object.__setattr__(
            self,
            "benchmark_source_market_snapshot_id",
            benchmark.source_market_snapshot_id,
        )
        object.__setattr__(self, "market_data_cutoff", holdings.market_data_cutoff)
        object.__setattr__(self, "forecast_issued_at", holdings.forecast_issued_at)
        object.__setattr__(self, "historical_mode", holdings.historical_mode)
        object.__setattr__(self, "history_origin", holdings.history_origin)
        object.__setattr__(self, "ordered_security_ids", holdings.ordered_security_ids)
        object.__setattr__(self, "sessions", holding_sessions)
        object.__setattr__(self, "holding_log_returns", matrix)
        object.__setattr__(self, "benchmark_log_returns", benchmark_values)


@dataclass(frozen=True, slots=True, init=False)
class RetailRiskCellInput:
    """One available, already validated M4 public VaR/ES cell."""

    method: str
    horizon: str
    measure: str
    confidence: float
    public_value: float
    source_id: str

    def __init__(
        self,
        *,
        method: object,
        horizon: object,
        measure: object,
        confidence: object,
        public_value: object,
        source_id: object,
    ) -> None:
        valid_keys = {
            (candidate_method, candidate_horizon, candidate_measure, candidate_confidence)
            for methods, candidate_horizon, cells in (
                (_ONE_SESSION_METHODS, "ONE_US_SESSION", _ONE_SESSION_CELLS),
                (_TEN_SESSION_METHODS, "TEN_US_SESSIONS", _TEN_SESSION_CELLS),
            )
            for candidate_method in methods
            for candidate_measure, candidate_confidence, _cell_id in cells
        }
        key = (method, horizon, measure, confidence)
        if key not in valid_keys:
            raise _error("RETAIL_ANALYTICS_RISK_CELL_INVALID", "risk_cell_identity")
        object.__setattr__(self, "method", cast(str, method))
        object.__setattr__(self, "horizon", cast(str, horizon))
        object.__setattr__(self, "measure", cast(str, measure))
        object.__setattr__(self, "confidence", cast(float, confidence))
        object.__setattr__(
            self,
            "public_value",
            _finite_nonnegative(public_value, field="public_value"),
        )
        if (
            type(source_id) is not str
            or not source_id.startswith("sha256-")
            or len(source_id) != 71
            or any(character not in "0123456789abcdef" for character in source_id[7:])
        ):
            raise _error("RETAIL_ANALYTICS_RISK_CELL_INVALID", "source_id")
        object.__setattr__(self, "source_id", source_id)

    @property
    def key(self) -> tuple[str, str, str, float]:
        return (self.method, self.horizon, self.measure, self.confidence)


@dataclass(frozen=True, slots=True, init=False)
class RetailContributionInput:
    """One already validated M4 position ES contribution cell."""

    risk_factor_id: str
    signed_loss_contribution: float
    source_id: str

    def __init__(
        self,
        risk_factor_id: object,
        signed_loss_contribution: object,
        source_id: object,
    ) -> None:
        if type(risk_factor_id) is not str or not risk_factor_id:
            raise _error("RETAIL_ANALYTICS_CONTRIBUTION_INVALID", "risk_factor_id")
        object.__setattr__(self, "risk_factor_id", risk_factor_id)
        object.__setattr__(
            self,
            "signed_loss_contribution",
            _finite(signed_loss_contribution, field="signed_loss_contribution"),
        )
        if (
            type(source_id) is not str
            or not source_id.startswith("sha256-")
            or len(source_id) != 71
            or any(character not in "0123456789abcdef" for character in source_id[7:])
        ):
            raise _error("RETAIL_ANALYTICS_CONTRIBUTION_INVALID", "source_id")
        object.__setattr__(self, "source_id", source_id)


@dataclass(frozen=True, slots=True)
class RetailMetricResult:
    metric_id: str
    availability: RetailAvailability
    raw_value: float | None
    reason_code: FailureCode | None
    observation_count: int | None = None
    window_start_session: date | None = None
    window_end_session: date | None = None
    source_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RetailHoldingDriverResult:
    risk_factor_id: str
    availability: RetailAvailability
    signed_loss_contribution: float | None
    contribution_fraction: float | None
    rank: int | None
    reason_code: FailureCode | None
    source_ids: tuple[str, ...] = ()
    source_roles: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RetailAnalyticsResult:
    """Complete 89-row financial inventory plus driver and correlation values."""

    metrics: tuple[RetailMetricResult, ...]
    holding_drivers: tuple[RetailHoldingDriverResult, ...]
    correlation_matrix: tuple[tuple[float, ...], ...]
    correlation_observation_count: int
    correlation_window_start_session: date
    correlation_window_end_session: date


def _available(
    metric_id: str,
    value: float,
    *,
    observation_count: int | None = None,
    window_start_session: date | None = None,
    window_end_session: date | None = None,
    source_ids: tuple[str, ...] = (),
) -> RetailMetricResult:
    return RetailMetricResult(
        metric_id=metric_id,
        availability=RetailAvailability.AVAILABLE,
        raw_value=_finite(value, field=metric_id),
        reason_code=None,
        observation_count=observation_count,
        window_start_session=window_start_session,
        window_end_session=window_end_session,
        source_ids=source_ids,
    )


def _unavailable(
    metric_id: str,
    reason: str,
    *,
    availability: RetailAvailability = RetailAvailability.NOT_AVAILABLE,
    observation_count: int | None = None,
    window_start_session: date | None = None,
    window_end_session: date | None = None,
    source_ids: tuple[str, ...] = (),
) -> RetailMetricResult:
    return RetailMetricResult(
        metric_id=metric_id,
        availability=availability,
        raw_value=None,
        reason_code=FailureCode(reason),
        observation_count=observation_count,
        window_start_session=window_start_session,
        window_end_session=window_end_session,
        source_ids=source_ids,
    )


def _sample_mean(values: tuple[float, ...]) -> float:
    return math.fsum(values) / len(values)


def _sample_variance(values: tuple[float, ...]) -> float:
    if len(values) < 2:
        raise _error("RETAIL_ANALYTICS_OBSERVATION_COUNT_INVALID", "sample")
    mean = _sample_mean(values)
    value = math.fsum((item - mean) * (item - mean) for item in values) / (len(values) - 1)
    if value < 0.0 or not math.isfinite(value):
        raise _error("RETAIL_ANALYTICS_VARIANCE_INVALID", "sample")
    return value


def _sample_covariance(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    if len(left) != len(right) or len(left) < 2:
        raise _error("RETAIL_ANALYTICS_OBSERVATION_COUNT_INVALID", "covariance")
    left_mean = _sample_mean(left)
    right_mean = _sample_mean(right)
    value = math.fsum(
        (left_value - left_mean) * (right_value - right_mean)
        for left_value, right_value in zip(left, right, strict=True)
    ) / (len(left) - 1)
    return _finite(value, field="covariance")


def _correlation(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    left_variance = _sample_variance(left)
    right_variance = _sample_variance(right)
    if left_variance == 0.0 or right_variance == 0.0:
        raise _error("HOLDING_CORRELATION_ZERO_VARIANCE", "correlation")
    value = _sample_covariance(left, right) / math.sqrt(left_variance * right_variance)
    tolerance = 64.0 * math.ulp(1.0)
    if value < -1.0 - tolerance or value > 1.0 + tolerance:
        raise _error("RETAIL_ANALYTICS_CORRELATION_INVALID", "correlation")
    return min(1.0, max(-1.0, value))


def _maximum_drawdown(
    values: tuple[float, ...], sessions: tuple[date, ...]
) -> tuple[float, date, date]:
    wealth = 1.0
    peak = 1.0
    peak_session = sessions[0]
    maximum = 0.0
    maximum_peak = sessions[0]
    maximum_trough = sessions[0]
    for value, session in zip(values, sessions, strict=True):
        wealth *= 1.0 + value
        if not math.isfinite(wealth) or wealth < 0.0:
            raise _error("RETAIL_ANALYTICS_WEALTH_PATH_INVALID", "maximum_drawdown")
        if wealth > peak:
            peak = wealth
            peak_session = session
        drawdown = 0.0 if peak == 0.0 else (peak - wealth) / peak
        if drawdown > maximum:
            maximum = drawdown
            maximum_peak = peak_session
            maximum_trough = session
    return _finite_nonnegative(maximum, field="maximum_drawdown"), maximum_peak, maximum_trough


def _risk_cell_metric_id(cell: RetailRiskCellInput) -> str:
    confidence = {0.95: "95", 0.975: "975", 0.99: "99"}[cell.confidence]
    horizon = "one_session" if cell.horizon == "ONE_US_SESSION" else "ten_sessions"
    return f"risk_fraction.{cell.method.lower()}.{horizon}.{cell.measure.lower()}_{confidence}"


def _cell_identity(metric_id: str) -> tuple[str, float]:
    token = metric_id.split(".")[2 if metric_id.startswith("model_range.") else 3]
    measure, confidence = token.split("_")
    return measure.upper(), {"95": 0.95, "975": 0.975, "99": 0.99}[confidence]


def _risk_metrics(
    cells: tuple[RetailRiskCellInput, ...], portfolio_amount: float
) -> tuple[RetailMetricResult, ...]:
    by_key: dict[tuple[str, str, str, float], RetailRiskCellInput] = {}
    for cell in cells:
        if cell.key in by_key:
            raise _error("RETAIL_ANALYTICS_RISK_CELL_DUPLICATE", "risk_cells")
        by_key[cell.key] = cell
    output: list[RetailMetricResult] = []
    for metric_id in _RISK_FRACTION_IDS:
        _, method, horizon, _cell = metric_id.split(".")
        measure, confidence = _cell_identity(metric_id)
        key = (
            method.upper(),
            "ONE_US_SESSION" if horizon == "one_session" else "TEN_US_SESSIONS",
            measure,
            confidence,
        )
        source = by_key.get(key)
        output.append(
            _unavailable(metric_id, "SOURCE_CAPABILITY_UNAVAILABLE")
            if source is None
            else _available(
                metric_id,
                source.public_value / portfolio_amount,
                source_ids=(source.source_id,),
            )
        )
    for metric_id in _MODEL_RANGE_IDS:
        _, horizon, _cell, statistic, unit = metric_id.split(".")
        measure, confidence = _cell_identity(metric_id)
        methods = _ONE_SESSION_RANGE_METHODS if horizon == "one_session" else _TEN_SESSION_METHODS
        horizon_token = "ONE_US_SESSION" if horizon == "one_session" else "TEN_US_SESSIONS"
        values = [
            by_key[(method, horizon_token, measure, confidence)].public_value
            for method in methods
            if (method, horizon_token, measure, confidence) in by_key
        ]
        if len(values) < 2:
            output.append(_unavailable(metric_id, "MODEL_RANGE_INSUFFICIENT"))
            continue
        value = {
            "dispersion": max(values) - min(values),
            "maximum": max(values),
            "minimum": min(values),
        }[statistic]
        output.append(
            _available(
                metric_id,
                value / portfolio_amount if unit == "portfolio_fraction" else value,
                source_ids=tuple(
                    sorted(
                        by_key[(method, horizon_token, measure, confidence)].source_id
                        for method in methods
                        if (method, horizon_token, measure, confidence) in by_key
                    )
                ),
            )
        )
    return tuple(output)


def _holding_drivers(
    holding_factor_pairs: tuple[tuple[str, str], ...],
    risk_cells: tuple[RetailRiskCellInput, ...],
    contributions: tuple[RetailContributionInput, ...],
) -> tuple[RetailHoldingDriverResult, ...]:
    factor_ids = tuple(factor_id for _security_id, factor_id in holding_factor_pairs)
    headline = next(
        (
            cell
            for cell in risk_cells
            if cell.key
            == (
                "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
                "TEN_US_SESSIONS",
                "ES",
                0.975,
            )
        ),
        None,
    )
    by_factor: dict[str, float] = {}
    for row in contributions:
        if row.risk_factor_id in by_factor:
            raise _error("RETAIL_ANALYTICS_CONTRIBUTION_DUPLICATE", "contributions")
        by_factor[row.risk_factor_id] = row.signed_loss_contribution
    if by_factor and set(by_factor) != set(factor_ids):
        raise _error("RETAIL_ANALYTICS_CONTRIBUTION_MISMATCH", "contributions")
    if headline is None or not by_factor:
        return tuple(
            RetailHoldingDriverResult(
                risk_factor_id=factor_id,
                availability=RetailAvailability.NOT_AVAILABLE,
                signed_loss_contribution=None,
                contribution_fraction=None,
                rank=None,
                reason_code=FailureCode("HEADLINE_DRIVER_SOURCE_UNAVAILABLE"),
                source_ids=(),
                source_roles=(),
            )
            for factor_id in factor_ids
        )
    contribution_total = math.fsum(by_factor.values())
    contribution_scale = math.fsum(abs(value) for value in by_factor.values())
    reconciliation_tolerance = (
        256.0
        * sys.float_info.epsilon
        * max(
            1.0,
            abs(contribution_total),
            abs(headline.public_value),
            contribution_scale,
        )
    )
    if abs(contribution_total - headline.public_value) > reconciliation_tolerance:
        raise _error("RETAIL_ANALYTICS_CONTRIBUTION_RECONCILIATION", "contributions")
    if headline.public_value == 0.0:
        return tuple(
            RetailHoldingDriverResult(
                risk_factor_id=factor_id,
                availability=RetailAvailability.NOT_AVAILABLE,
                signed_loss_contribution=None,
                contribution_fraction=None,
                rank=None,
                reason_code=FailureCode("HEADLINE_DRIVER_ZERO_PORTFOLIO_ES"),
                source_ids=(),
                source_roles=(),
            )
            for factor_id in factor_ids
        )
    headline_source_id = headline.source_id
    contribution_source_by_factor = {row.risk_factor_id: row.source_id for row in contributions}
    ranked_pairs = sorted(
        holding_factor_pairs,
        key=lambda pair: (-by_factor[pair[1]], pair[0]),
    )
    ranks = {
        factor_id: index for index, (_security_id, factor_id) in enumerate(ranked_pairs, start=1)
    }
    output: list[RetailHoldingDriverResult] = []
    for factor_id in factor_ids:
        sources = tuple(
            sorted(
                (
                    (headline_source_id, "M4_RISK_CELL"),
                    (
                        contribution_source_by_factor[factor_id],
                        "M4_CONTRIBUTION_CELL",
                    ),
                )
            )
        )
        output.append(
            RetailHoldingDriverResult(
                risk_factor_id=factor_id,
                availability=RetailAvailability.AVAILABLE,
                signed_loss_contribution=by_factor[factor_id],
                contribution_fraction=by_factor[factor_id] / headline.public_value,
                rank=ranks[factor_id],
                reason_code=None,
                source_ids=tuple(source_id for source_id, _role in sources),
                source_roles=tuple(role for _source_id, role in sources),
            )
        )
    return tuple(output)


def _validate_risk_source_ids(
    cells: tuple[RetailRiskCellInput, ...],
    contributions: tuple[RetailContributionInput, ...],
) -> None:
    cell_source_ids = [cell.source_id for cell in cells]
    contribution_source_ids = [row.source_id for row in contributions]
    if len(set(cell_source_ids)) != len(cell_source_ids) or len(
        set(contribution_source_ids)
    ) != len(contribution_source_ids):
        raise _error("RETAIL_ANALYTICS_SOURCE_ID_DUPLICATE", "source_ids")


def calculate_retail_analytics(
    *,
    portfolio: object,
    returns: object,
    ordered_risk_factor_ids: object,
    risk_cells: object = (),
    headline_contributions: object = (),
) -> RetailAnalyticsResult:
    """Calculate the complete D102/D127 current-mix retail financial inventory."""

    if type(portfolio) is not RetailPortfolioSnapshot or type(returns) is not RetailReturnPanel:
        raise _error("RETAIL_ANALYTICS_INPUT_INVALID", "portfolio_returns")
    checked_portfolio = portfolio
    panel = returns
    if type(ordered_risk_factor_ids) is not tuple or any(
        type(item) is not str or not item for item in ordered_risk_factor_ids
    ):
        raise _error("RETAIL_ANALYTICS_INPUT_INVALID", "ordered_risk_factor_ids")
    factor_ids = cast(tuple[str, ...], ordered_risk_factor_ids)
    if len(set(factor_ids)) != len(factor_ids):
        raise _error("RETAIL_ANALYTICS_INPUT_INVALID", "ordered_risk_factor_ids")
    if type(risk_cells) is not tuple or any(
        type(row) is not RetailRiskCellInput for row in risk_cells
    ):
        raise _error("RETAIL_ANALYTICS_INPUT_INVALID", "risk_cells")
    if type(headline_contributions) is not tuple or any(
        type(row) is not RetailContributionInput for row in headline_contributions
    ):
        raise _error("RETAIL_ANALYTICS_INPUT_INVALID", "headline_contributions")
    holding_ids = tuple(row.security_id for row in checked_portfolio.holdings)
    if (
        checked_portfolio.portfolio_snapshot_id == ""
        or holding_ids != panel.ordered_security_ids
        or len(factor_ids) != len(holding_ids)
    ):
        raise _error("RETAIL_ANALYTICS_PORTFOLIO_MISMATCH", "ordered_security_ids")
    try:
        weights = tuple(float(row.weight) for row in checked_portfolio.holdings)
        portfolio_amount = float(
            sum(
                (row.allocation_amount for row in checked_portfolio.holdings),
                Decimal(0),
            )
        )
    except (OverflowError, ValueError):
        raise _error("RETAIL_ANALYTICS_PORTFOLIO_INVALID", "portfolio") from None
    if (
        not math.isfinite(portfolio_amount)
        or portfolio_amount <= 0.0
        or any(not math.isfinite(value) or value <= 0.0 for value in weights)
    ):
        raise _error("RETAIL_ANALYTICS_PORTFOLIO_INVALID", "portfolio")

    simple_matrix = tuple(
        tuple(math.expm1(value) for value in row) for row in panel.holding_log_returns
    )
    benchmark_simple = tuple(
        None if value is None else math.expm1(value) for value in panel.benchmark_log_returns
    )
    if any(
        any(not math.isfinite(value) or value <= -1.0 for value in row) for row in simple_matrix
    ) or any(
        value is not None and (not math.isfinite(value) or value <= -1.0)
        for value in benchmark_simple
    ):
        raise _error("RETAIL_ANALYTICS_RETURN_INVALID", "simple_returns")
    portfolio_simple = tuple(
        math.fsum(weight * value for weight, value in zip(weights, row, strict=True))
        for row in simple_matrix
    )
    if any(not math.isfinite(value) or value <= -1.0 for value in portfolio_simple):
        raise _error("RETAIL_ANALYTICS_RETURN_INVALID", "portfolio_returns")

    window_sessions = panel.sessions[-ANNUALIZATION_SESSIONS:]
    portfolio_window = portfolio_simple[-ANNUALIZATION_SESSIONS:]
    holding_windows = tuple(
        tuple(row[index] for row in simple_matrix[-ANNUALIZATION_SESSIONS:])
        for index in range(len(holding_ids))
    )
    start, end = window_sessions[0], window_sessions[-1]
    annualization = math.sqrt(float(ANNUALIZATION_SESSIONS))
    portfolio_volatility = math.sqrt(_sample_variance(portfolio_window)) * annualization
    standalone_volatilities = tuple(
        math.sqrt(_sample_variance(values)) * annualization for values in holding_windows
    )
    weighted_standalone = math.fsum(
        weight * volatility
        for weight, volatility in zip(weights, standalone_volatilities, strict=True)
    )
    diversification_absolute = weighted_standalone - portfolio_volatility
    hhi = math.fsum(weight * weight for weight in weights)
    if hhi <= 0.0 or not math.isfinite(hhi):
        raise _error("RETAIL_ANALYTICS_PORTFOLIO_INVALID", "hhi")

    base: list[RetailMetricResult] = [
        _available(
            "annualized_portfolio_volatility",
            portfolio_volatility,
            observation_count=ANNUALIZATION_SESSIONS,
            window_start_session=start,
            window_end_session=end,
        ),
        _available(
            "diversification_benefit_absolute",
            diversification_absolute,
            observation_count=ANNUALIZATION_SESSIONS,
            window_start_session=start,
            window_end_session=end,
        ),
        (
            _available(
                "diversification_benefit_relative",
                diversification_absolute / weighted_standalone,
                observation_count=ANNUALIZATION_SESSIONS,
                window_start_session=start,
                window_end_session=end,
            )
            if weighted_standalone != 0.0
            else _unavailable(
                "diversification_benefit_relative",
                "WEIGHTED_STANDALONE_VOLATILITY_ZERO",
                observation_count=ANNUALIZATION_SESSIONS,
                window_start_session=start,
                window_end_session=end,
            )
        ),
        _available("effective_holdings", 1.0 / hhi),
        _available("hhi", hhi),
    ]
    drawdown_values = portfolio_simple[-MAXIMUM_DRAWDOWN_SESSIONS:]
    drawdown_sessions = panel.sessions[-MAXIMUM_DRAWDOWN_SESSIONS:]
    maximum_drawdown, _peak, _trough = _maximum_drawdown(drawdown_values, drawdown_sessions)
    base.extend(
        (
            _available(
                "maximum_drawdown",
                maximum_drawdown,
                observation_count=len(drawdown_values),
                window_start_session=drawdown_sessions[0],
                window_end_session=drawdown_sessions[-1],
            ),
            _unavailable(
                "scenario_var_contribution",
                "SCENARIO_VAR_CONTRIBUTION_UNAVAILABLE",
                availability=RetailAvailability.NOT_APPLICABLE,
            ),
            _unavailable("sector_concentration", "GOVERNED_TAXONOMY_UNAVAILABLE"),
        )
    )
    benchmark_pairs = tuple(
        (portfolio_value, benchmark_value)
        for portfolio_value, benchmark_value in zip(
            portfolio_simple,
            benchmark_simple,
            strict=True,
        )
        if benchmark_value is not None
    )[-ANNUALIZATION_SESSIONS:]
    if len(benchmark_pairs) < ANNUALIZATION_SESSIONS:
        base.extend(
            (
                _unavailable(
                    "spy_beta",
                    "BENCHMARK_OBSERVATIONS_INSUFFICIENT",
                    observation_count=len(benchmark_pairs) or None,
                ),
                _unavailable(
                    "spy_correlation",
                    "BENCHMARK_OBSERVATIONS_INSUFFICIENT",
                    observation_count=len(benchmark_pairs) or None,
                ),
            )
        )
    else:
        paired_portfolio = tuple(row[0] for row in benchmark_pairs)
        paired_benchmark = tuple(row[1] for row in benchmark_pairs)
        benchmark_sessions = tuple(
            session
            for session, value in zip(panel.sessions, benchmark_simple, strict=True)
            if value is not None
        )[-ANNUALIZATION_SESSIONS:]
        benchmark_start = benchmark_sessions[0]
        benchmark_end = benchmark_sessions[-1]
        benchmark_variance = _sample_variance(paired_benchmark)
        paired_portfolio_variance = _sample_variance(paired_portfolio)
        if benchmark_variance == 0.0:
            base.extend(
                (
                    _unavailable(
                        "spy_beta",
                        "BENCHMARK_ZERO_VARIANCE",
                        observation_count=ANNUALIZATION_SESSIONS,
                        window_start_session=benchmark_start,
                        window_end_session=benchmark_end,
                    ),
                    _unavailable(
                        "spy_correlation",
                        "BENCHMARK_ZERO_VARIANCE",
                        observation_count=ANNUALIZATION_SESSIONS,
                        window_start_session=benchmark_start,
                        window_end_session=benchmark_end,
                    ),
                )
            )
        else:
            covariance = _sample_covariance(paired_portfolio, paired_benchmark)
            base.append(
                _available(
                    "spy_beta",
                    covariance / benchmark_variance,
                    observation_count=ANNUALIZATION_SESSIONS,
                    window_start_session=benchmark_start,
                    window_end_session=benchmark_end,
                )
            )
            base.append(
                _unavailable(
                    "spy_correlation",
                    "PORTFOLIO_ZERO_VARIANCE",
                    observation_count=ANNUALIZATION_SESSIONS,
                    window_start_session=benchmark_start,
                    window_end_session=benchmark_end,
                )
                if paired_portfolio_variance == 0.0
                else _available(
                    "spy_correlation",
                    covariance / math.sqrt(paired_portfolio_variance * benchmark_variance),
                    observation_count=ANNUALIZATION_SESSIONS,
                    window_start_session=benchmark_start,
                    window_end_session=benchmark_end,
                )
            )

    size = len(holding_ids)
    correlations: list[tuple[float, ...]] = []
    for row_index in range(size):
        row_values: list[float] = []
        for column_index in range(size):
            if row_index == column_index:
                row_values.append(1.0)
            else:
                row_values.append(
                    _correlation(holding_windows[row_index], holding_windows[column_index])
                )
        correlations.append(tuple(row_values))

    cells = cast(tuple[RetailRiskCellInput, ...], risk_cells)
    contributions = cast(tuple[RetailContributionInput, ...], headline_contributions)
    _validate_risk_source_ids(cells, contributions)
    metrics = tuple(
        sorted(
            (*base, *_risk_metrics(cells, portfolio_amount)),
            key=lambda row: row.metric_id,
        )
    )
    if tuple(row.metric_id for row in metrics) != RETAIL_ANALYTICS_METRIC_IDS:
        raise _error("RETAIL_ANALYTICS_REGISTRY_INVALID", "metrics")
    return RetailAnalyticsResult(
        metrics=metrics,
        holding_drivers=_holding_drivers(
            tuple(zip(holding_ids, factor_ids, strict=True)),
            cells,
            contributions,
        ),
        correlation_matrix=tuple(correlations),
        correlation_observation_count=ANNUALIZATION_SESSIONS,
        correlation_window_start_session=start,
        correlation_window_end_session=end,
    )


__all__ = [
    "ANNUALIZATION_SESSIONS",
    "MAXIMUM_DRAWDOWN_SESSIONS",
    "MINIMUM_DRAWDOWN_SESSIONS",
    "RETAIL_ANALYTICS_METRIC_IDS",
    "RETAIL_ANALYTICS_POLICY_ID",
    "RetailAnalyticsError",
    "RetailAnalyticsResult",
    "RetailAvailability",
    "RetailContributionInput",
    "RetailHoldingDriverResult",
    "RetailMetricResult",
    "RetailReturnPanel",
    "RetailRiskCellInput",
    "calculate_retail_analytics",
]
