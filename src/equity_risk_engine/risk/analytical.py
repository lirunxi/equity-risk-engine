"""Analytical delta-normal risk and signed Euler contribution service."""

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, SupportsFloat, cast

import numpy as np
from scipy import __version__ as SCIPY_VERSION  # type: ignore[import-untyped]
from scipy.stats import norm  # type: ignore[import-untyped]

from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.vocabulary import (
    FailureCode,
    FindingCode,
    ResultAvailability,
)
from equity_risk_engine.risk.covariance import (
    COVARIANCE_HEALTH_POLICY_ID,
    LEDOIT_WOLF_SCALED_IDENTITY_ID,
    assess_covariance_health,
)
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput

ANALYTICAL_DELTA_NORMAL_EVALUATION_ID: Final = "ANALYTICAL_DELTA_NORMAL_V1"
ANALYTICAL_DELTA_NORMAL_VAR_FORMULA_ID: Final = "ANALYTICAL_DELTA_NORMAL_VAR_V1"
ANALYTICAL_DELTA_NORMAL_ES_FORMULA_ID: Final = "ANALYTICAL_DELTA_NORMAL_ES_V1"
ANALYTICAL_EULER_DELTA_NORMAL_CONTRIBUTION_ID: Final = (
    "ANALYTICAL_EULER_DELTA_NORMAL_CONTRIBUTION_V1"
)
BILINEAR_VARIANCE_ROUNDOFF_ID: Final = "BILINEAR_VARIANCE_ROUNDOFF_V1"
BINARY64_RISK_RECONCILIATION_ID: Final = "BINARY64_RISK_RECONCILIATION_V1"
ANALYTICAL_ZERO_RISK_DIAGNOSTIC_ID: Final = "ANALYTICAL_ZERO_RISK_V1"
PERCENTAGE_RISK_NONPOSITIVE_CURRENT_VALUE: Final = FindingCode("NONPOSITIVE_CURRENT_VALUE")

_EPSILON = float(np.finfo(np.float64).eps)
_VAR_CONFIDENCES = (0.95, 0.975, 0.99)
_ES_CONFIDENCES = (0.975, 0.99)


class AnalyticalRiskError(ValueError):
    """Stable typed analytical-risk failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> AnalyticalRiskError:
    return AnalyticalRiskError(FailureCode(code), field=field)


def _identifier(value: object, *, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error("ANALYTICAL_RISK_LINEAGE_INVALID", field) from None


def _finite(value: object, *, field: str) -> float:
    try:
        checked = float(cast(SupportsFloat, value))
    except (TypeError, ValueError, OverflowError):
        raise _error("ANALYTICAL_RISK_NUMERICAL_INVALID", field) from None
    if not math.isfinite(checked):
        raise _error("ANALYTICAL_RISK_NUMERICAL_INVALID", field)
    return 0.0 if checked == 0.0 else checked


def _fsum(values: tuple[float, ...], *, field: str) -> float:
    try:
        result = math.fsum(values)
    except (OverflowError, ValueError):
        raise _error("ANALYTICAL_RISK_NUMERICAL_INVALID", field) from None
    return _finite(result, field=field)


@dataclass(frozen=True, slots=True, init=False)
class AnalyticalCovarianceInput:
    """Risk-owned immutable view of one already accepted D118 covariance state."""

    covariance: tuple[tuple[float, ...], ...]
    estimator_id: str
    matrix_health_policy_id: str
    minimum_eigenvalue: float
    maximum_eigenvalue: float
    condition_number: float
    covariance_state_hash: str

    def __init__(
        self,
        *,
        covariance: object,
        estimator_id: object,
        matrix_health_policy_id: object,
    ) -> None:
        if estimator_id != LEDOIT_WOLF_SCALED_IDENTITY_ID:
            raise _error("ANALYTICAL_COVARIANCE_LINEAGE_INVALID", "estimator_id")
        if matrix_health_policy_id != COVARIANCE_HEALTH_POLICY_ID:
            raise _error(
                "ANALYTICAL_COVARIANCE_LINEAGE_INVALID",
                "matrix_health_policy_id",
            )
        try:
            health = assess_covariance_health(covariance)
        except ValueError as exc:
            code = getattr(exc, "code", FailureCode("RISK_COVARIANCE_INVALID"))
            raise AnalyticalRiskError(code, field="covariance") from None
        state_payload = {
            "covariance": [list(row) for row in health.covariance],
            "estimator_id": LEDOIT_WOLF_SCALED_IDENTITY_ID,
            "matrix_health": health.evidence.canonical_payload(),
        }
        object.__setattr__(self, "covariance", health.covariance)
        object.__setattr__(self, "estimator_id", LEDOIT_WOLF_SCALED_IDENTITY_ID)
        object.__setattr__(self, "matrix_health_policy_id", COVARIANCE_HEALTH_POLICY_ID)
        object.__setattr__(self, "minimum_eigenvalue", health.evidence.minimum_eigenvalue)
        object.__setattr__(self, "maximum_eigenvalue", health.evidence.maximum_eigenvalue)
        object.__setattr__(self, "condition_number", health.evidence.condition_number)
        object.__setattr__(self, "covariance_state_hash", canonical_sha256_id(state_payload))

    def canonical_payload(self) -> dict[str, object]:
        return {
            "condition_number": self.condition_number,
            "covariance": [list(row) for row in self.covariance],
            "covariance_state_hash": self.covariance_state_hash,
            "estimator_id": self.estimator_id,
            "matrix_health_policy_id": self.matrix_health_policy_id,
            "maximum_eigenvalue": self.maximum_eigenvalue,
            "minimum_eigenvalue": self.minimum_eigenvalue,
        }


@dataclass(frozen=True, slots=True)
class PortfolioVarianceClassification:
    """D118 bilinear-variance tolerance evidence."""

    raw_variance: float
    effective_variance: float
    tolerance: float
    diagnostic_code: str | None

    def canonical_payload(self) -> dict[str, object]:
        return {
            "diagnostic_code": self.diagnostic_code,
            "effective_variance": self.effective_variance,
            "raw_variance": self.raw_variance,
            "tolerance": self.tolerance,
        }


def classify_portfolio_variance(
    raw_variance: object,
    *,
    maximum_eigenvalue: object,
    exposure_norm_squared: object,
) -> PortfolioVarianceClassification:
    """Classify a bilinear variance without silently flooring a valid nonnegative value."""

    raw = _finite(raw_variance, field="portfolio_variance")
    maximum = _finite(maximum_eigenvalue, field="maximum_eigenvalue")
    norm_squared = _finite(exposure_norm_squared, field="exposure_norm_squared")
    if maximum <= 0.0 or norm_squared < 0.0:
        raise _error("ANALYTICAL_VARIANCE_INPUT_INVALID", "variance_scale")
    tolerance = _finite(
        64.0 * _EPSILON * maximum * norm_squared,
        field="variance_tolerance",
    )
    if raw < -tolerance:
        raise _error("ANALYTICAL_VARIANCE_MATERIALLY_NEGATIVE", "portfolio_variance")
    if raw < 0.0:
        return PortfolioVarianceClassification(
            raw_variance=raw,
            effective_variance=0.0,
            tolerance=tolerance,
            diagnostic_code=BILINEAR_VARIANCE_ROUNDOFF_ID,
        )
    return PortfolioVarianceClassification(
        raw_variance=raw,
        effective_variance=raw,
        tolerance=tolerance,
        diagnostic_code=None,
    )


class AnalyticalMeasureType(StrEnum):
    VAR = "VAR"
    ES = "ES"


@dataclass(frozen=True, slots=True, init=False)
class PercentageRisk:
    state: ResultAvailability
    raw_percent: float | None
    public_percent: float | None
    reason_code: FindingCode | None

    def __init__(
        self,
        *,
        state: object,
        raw_percent: object = None,
        public_percent: object = None,
        reason_code: object = None,
    ) -> None:
        if type(state) is not ResultAvailability:
            raise _error("ANALYTICAL_PERCENTAGE_AVAILABILITY_INVALID", "state")
        if state is ResultAvailability.AVAILABLE:
            if reason_code is not None:
                raise _error("ANALYTICAL_PERCENTAGE_AVAILABILITY_INVALID", "reason_code")
            checked_raw = _finite(raw_percent, field="raw_percentage_risk")
            checked_public = _finite(public_percent, field="public_percentage_risk")
        elif state is ResultAvailability.NOT_APPLICABLE:
            if (
                raw_percent is not None
                or public_percent is not None
                or type(reason_code) is not FindingCode
            ):
                raise _error("ANALYTICAL_PERCENTAGE_AVAILABILITY_INVALID", "payload")
            checked_raw = None
            checked_public = None
        else:
            raise _error("ANALYTICAL_PERCENTAGE_AVAILABILITY_INVALID", "state")
        object.__setattr__(self, "state", state)
        object.__setattr__(self, "raw_percent", checked_raw)
        object.__setattr__(self, "public_percent", checked_public)
        object.__setattr__(self, "reason_code", reason_code)

    def canonical_payload(self) -> dict[str, object]:
        return {
            "public_percent": self.public_percent,
            "raw_percent": self.raw_percent,
            "reason_code": None if self.reason_code is None else str(self.reason_code),
            "state": self.state.value,
        }


@dataclass(frozen=True, slots=True)
class AnalyticalPositionContribution:
    risk_factor_id: str
    group_id: str
    signed_dollar_exposure: float
    contribution: float

    def canonical_payload(self) -> dict[str, object]:
        return {
            "contribution": self.contribution,
            "group_id": self.group_id,
            "risk_factor_id": self.risk_factor_id,
            "signed_dollar_exposure": self.signed_dollar_exposure,
        }


@dataclass(frozen=True, slots=True)
class AnalyticalGroupContribution:
    group_id: str
    contribution: float
    ordered_risk_factor_ids: tuple[str, ...]

    def canonical_payload(self) -> dict[str, object]:
        return {
            "contribution": self.contribution,
            "group_id": self.group_id,
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
        }


@dataclass(frozen=True, slots=True)
class AnalyticalRiskMeasure:
    measure_type: AnalyticalMeasureType
    confidence: float
    formula_id: str
    normal_quantile: float
    normal_density: float
    multiplier: float
    raw_value: float
    public_value: float
    percentage: PercentageRisk
    position_contributions: tuple[AnalyticalPositionContribution, ...]
    cash_contribution: float
    group_contributions: tuple[AnalyticalGroupContribution, ...]
    position_contribution_total: float
    group_contribution_total: float
    contribution_absolute_scale: float
    reconciliation_tolerance: float

    def canonical_payload(self) -> dict[str, object]:
        return {
            "cash_contribution": self.cash_contribution,
            "confidence": self.confidence,
            "contribution_absolute_scale": self.contribution_absolute_scale,
            "formula_id": self.formula_id,
            "group_contribution_total": self.group_contribution_total,
            "group_contributions": [row.canonical_payload() for row in self.group_contributions],
            "measure_type": self.measure_type.value,
            "normal_density": self.normal_density,
            "normal_quantile": self.normal_quantile,
            "percentage": self.percentage.canonical_payload(),
            "position_contribution_total": self.position_contribution_total,
            "position_contributions": [
                row.canonical_payload() for row in self.position_contributions
            ],
            "public_value": self.public_value,
            "raw_value": self.raw_value,
            "reconciliation_tolerance": self.reconciliation_tolerance,
            "risk_multiplier": self.multiplier,
            "units": "USD",
        }


@dataclass(frozen=True, slots=True)
class AnalyticalDeltaNormalResult:
    evaluation_algorithm_id: str
    fitted_model_id: str
    model_id: str
    exposure_vector_hash: str
    covariance_state_hash: str
    ordered_risk_factor_ids: tuple[str, ...]
    portfolio_variance: PortfolioVarianceClassification
    portfolio_sigma: float
    gross_market_exposure: float
    current_value: float
    measures: tuple[AnalyticalRiskMeasure, ...]
    diagnostic_codes: tuple[str, ...]

    def canonical_payload(self) -> dict[str, object]:
        return {
            "contribution_algorithm_id": ANALYTICAL_EULER_DELTA_NORMAL_CONTRIBUTION_ID,
            "covariance_state_hash": self.covariance_state_hash,
            "current_value": self.current_value,
            "diagnostic_codes": list(self.diagnostic_codes),
            "evaluation_algorithm_id": self.evaluation_algorithm_id,
            "exposure_vector_hash": self.exposure_vector_hash,
            "fitted_model_id": self.fitted_model_id,
            "formula_library": {
                "numpy_version": np.__version__,
                "scipy_normal_distribution": "scipy.stats.norm",
                "scipy_version": SCIPY_VERSION,
            },
            "forecast_mean": 0.0,
            "gross_market_exposure": self.gross_market_exposure,
            "horizon": "ONE_US_SESSION",
            "measures": [row.canonical_payload() for row in self.measures],
            "model_id": self.model_id,
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "portfolio_sigma": self.portfolio_sigma,
            "portfolio_variance": self.portfolio_variance.canonical_payload(),
            "reconciliation_policy_id": BINARY64_RISK_RECONCILIATION_ID,
            "units": "USD",
        }


def _percentage(raw: float, public: float, current_value: float) -> PercentageRisk:
    if current_value <= 0.0:
        return PercentageRisk(
            state=ResultAvailability.NOT_APPLICABLE,
            raw_percent=None,
            public_percent=None,
            reason_code=PERCENTAGE_RISK_NONPOSITIVE_CURRENT_VALUE,
        )
    raw_percent = _finite(100.0 * raw / current_value, field="raw_percentage_risk")
    public_percent = _finite(100.0 * public / current_value, field="public_percentage_risk")
    return PercentageRisk(
        state=ResultAvailability.AVAILABLE,
        raw_percent=raw_percent,
        public_percent=public_percent,
        reason_code=None,
    )


def _tau_risk(total: float, raw: float, absolute_scale: float) -> float:
    return _finite(
        256.0 * _EPSILON * max(1.0, abs(total), abs(raw), absolute_scale),
        field="contribution_reconciliation_tolerance",
    )


def _measure(
    *,
    measure_type: AnalyticalMeasureType,
    confidence: float,
    formula_id: str,
    quantile: float,
    density: float,
    multiplier: float,
    sigma: float,
    exposures: tuple[float, ...],
    covariance_times_exposure: tuple[float, ...],
    exposure: AnalyticalExposureInput,
) -> AnalyticalRiskMeasure:
    raw = _finite(multiplier * sigma, field="raw_risk")
    public = max(0.0, raw)
    if sigma == 0.0:
        values = (0.0,) * len(exposures)
    else:
        values = tuple(
            _finite(multiplier * x_i * cx_i / sigma, field="position_contribution")
            for x_i, cx_i in zip(exposures, covariance_times_exposure, strict=True)
        )
    positions = tuple(
        AnalyticalPositionContribution(
            risk_factor_id=factor,
            group_id=group,
            signed_dollar_exposure=x_i,
            contribution=contribution,
        )
        for factor, group, x_i, contribution in zip(
            exposure.ordered_risk_factor_ids,
            exposure.ordered_group_ids,
            exposures,
            values,
            strict=True,
        )
    )
    total = _fsum(tuple(row.contribution for row in positions), field="position_total")
    absolute_scale = _fsum(
        tuple(abs(row.contribution) for row in positions),
        field="contribution_absolute_scale",
    )
    tolerance = _tau_risk(total, raw, absolute_scale)
    if abs(total - raw) > tolerance:
        raise _error("ANALYTICAL_CONTRIBUTION_RECONCILIATION_FAILED", "position_total")

    grouped: dict[str, list[AnalyticalPositionContribution]] = {}
    for row in positions:
        grouped.setdefault(row.group_id, []).append(row)
    groups = tuple(
        AnalyticalGroupContribution(
            group_id=group_id,
            contribution=_fsum(
                tuple(row.contribution for row in grouped[group_id]),
                field="group_contribution",
            ),
            ordered_risk_factor_ids=tuple(row.risk_factor_id for row in grouped[group_id]),
        )
        for group_id in sorted(grouped)
    )
    group_total = _fsum(tuple(row.contribution for row in groups), field="group_total")
    if abs(group_total - raw) > _tau_risk(group_total, raw, absolute_scale):
        raise _error("ANALYTICAL_CONTRIBUTION_RECONCILIATION_FAILED", "group_total")
    return AnalyticalRiskMeasure(
        measure_type=measure_type,
        confidence=confidence,
        formula_id=formula_id,
        normal_quantile=quantile,
        normal_density=density,
        multiplier=multiplier,
        raw_value=raw,
        public_value=public,
        percentage=_percentage(raw, public, exposure.current_value),
        position_contributions=positions,
        cash_contribution=0.0,
        group_contributions=groups,
        position_contribution_total=total,
        group_contribution_total=group_total,
        contribution_absolute_scale=absolute_scale,
        reconciliation_tolerance=tolerance,
    )


def calculate_analytical_delta_normal(
    exposure: object,
    covariance: object,
    *,
    model_id: object,
    fitted_model_id: object,
) -> AnalyticalDeltaNormalResult:
    """Calculate one-session zero-mean analytical delta-normal risk in USD."""

    if type(exposure) is not AnalyticalExposureInput:
        raise _error("ANALYTICAL_EXPOSURE_INPUT_INVALID", "exposure")
    if type(covariance) is not AnalyticalCovarianceInput:
        raise _error("ANALYTICAL_COVARIANCE_INPUT_INVALID", "covariance")
    if len(covariance.covariance) != len(exposure.ordered_risk_factor_ids):
        raise _error("ANALYTICAL_FACTOR_ORDER_MISMATCH", "covariance_dimensions")
    checked_model_id = _identifier(model_id, field="model_id")
    checked_fitted_model_id = _identifier(fitted_model_id, field="fitted_model_id")

    exposures = exposure.signed_dollar_exposures
    cx_values: list[float] = []
    for row in covariance.covariance:
        terms = tuple(
            _finite(coefficient * x_i, field="covariance_exposure_term")
            for coefficient, x_i in zip(row, exposures, strict=True)
        )
        cx_values.append(_fsum(terms, field="covariance_times_exposure"))
    cx = tuple(cx_values)
    raw_variance = _fsum(
        tuple(
            _finite(x_i * cx_i, field="portfolio_variance_term")
            for x_i, cx_i in zip(exposures, cx, strict=True)
        ),
        field="portfolio_variance",
    )
    norm_squared = _fsum(
        tuple(_finite(x_i * x_i, field="exposure_norm_term") for x_i in exposures),
        field="exposure_norm_squared",
    )
    variance = classify_portfolio_variance(
        raw_variance,
        maximum_eigenvalue=covariance.maximum_eigenvalue,
        exposure_norm_squared=norm_squared,
    )
    sigma = _finite(math.sqrt(variance.effective_variance), field="portfolio_sigma")
    measures: list[AnalyticalRiskMeasure] = []
    for confidence in _VAR_CONFIDENCES:
        quantile = _finite(norm.ppf(confidence), field="normal_quantile")
        density = _finite(norm.pdf(quantile), field="normal_density")
        measures.append(
            _measure(
                measure_type=AnalyticalMeasureType.VAR,
                confidence=confidence,
                formula_id=ANALYTICAL_DELTA_NORMAL_VAR_FORMULA_ID,
                quantile=quantile,
                density=density,
                multiplier=quantile,
                sigma=sigma,
                exposures=exposures,
                covariance_times_exposure=cx,
                exposure=exposure,
            )
        )
    for confidence in _ES_CONFIDENCES:
        quantile = _finite(norm.ppf(confidence), field="normal_quantile")
        density = _finite(norm.pdf(quantile), field="normal_density")
        multiplier = _finite(density / (1.0 - confidence), field="es_multiplier")
        measures.append(
            _measure(
                measure_type=AnalyticalMeasureType.ES,
                confidence=confidence,
                formula_id=ANALYTICAL_DELTA_NORMAL_ES_FORMULA_ID,
                quantile=quantile,
                density=density,
                multiplier=multiplier,
                sigma=sigma,
                exposures=exposures,
                covariance_times_exposure=cx,
                exposure=exposure,
            )
        )
    diagnostics = tuple(
        code
        for code in (
            variance.diagnostic_code,
            ANALYTICAL_ZERO_RISK_DIAGNOSTIC_ID if sigma == 0.0 else None,
        )
        if code is not None
    )
    return AnalyticalDeltaNormalResult(
        evaluation_algorithm_id=ANALYTICAL_DELTA_NORMAL_EVALUATION_ID,
        fitted_model_id=checked_fitted_model_id,
        model_id=checked_model_id,
        exposure_vector_hash=exposure.exposure_vector_hash,
        covariance_state_hash=covariance.covariance_state_hash,
        ordered_risk_factor_ids=exposure.ordered_risk_factor_ids,
        portfolio_variance=variance,
        portfolio_sigma=sigma,
        gross_market_exposure=exposure.gross_market_exposure,
        current_value=exposure.current_value,
        measures=tuple(measures),
        diagnostic_codes=diagnostics,
    )


__all__ = [
    "ANALYTICAL_DELTA_NORMAL_ES_FORMULA_ID",
    "ANALYTICAL_DELTA_NORMAL_EVALUATION_ID",
    "ANALYTICAL_DELTA_NORMAL_VAR_FORMULA_ID",
    "ANALYTICAL_EULER_DELTA_NORMAL_CONTRIBUTION_ID",
    "ANALYTICAL_ZERO_RISK_DIAGNOSTIC_ID",
    "BILINEAR_VARIANCE_ROUNDOFF_ID",
    "BINARY64_RISK_RECONCILIATION_ID",
    "PERCENTAGE_RISK_NONPOSITIVE_CURRENT_VALUE",
    "AnalyticalCovarianceInput",
    "AnalyticalDeltaNormalResult",
    "AnalyticalGroupContribution",
    "AnalyticalMeasureType",
    "AnalyticalPositionContribution",
    "AnalyticalRiskError",
    "AnalyticalRiskMeasure",
    "PercentageRisk",
    "PortfolioVarianceClassification",
    "calculate_analytical_delta_normal",
    "classify_portfolio_variance",
]
