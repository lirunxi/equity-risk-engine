"""Deterministic covariance-matched analytical delta-t risk and Euler attribution."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final, SupportsFloat, cast

import numpy as np
from scipy import __version__ as SCIPY_VERSION  # type: ignore[import-untyped]
from scipy.stats import t as student_t_distribution  # type: ignore[import-untyped]

from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.vocabulary import FailureCode, ResultAvailability
from equity_risk_engine.risk.analytical import (
    ANALYTICAL_ZERO_RISK_DIAGNOSTIC_ID,
    BINARY64_RISK_RECONCILIATION_ID,
    PERCENTAGE_RISK_NONPOSITIVE_CURRENT_VALUE,
    AnalyticalCovarianceInput,
    AnalyticalGroupContribution,
    AnalyticalMeasureType,
    AnalyticalPositionContribution,
    AnalyticalRiskError,
    PercentageRisk,
    PortfolioVarianceClassification,
    classify_portfolio_variance,
)
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput

ANALYTICAL_DELTA_T_EVALUATION_ID: Final = "ANALYTICAL_DELTA_T_V1"
COVARIANCE_MATCHED_STUDENT_T_VAR_FORMULA_ID: Final = "COVARIANCE_MATCHED_STUDENT_T_VAR_V1"
COVARIANCE_MATCHED_STUDENT_T_ES_FORMULA_ID: Final = "COVARIANCE_MATCHED_STUDENT_T_ES_V1"
ANALYTICAL_EULER_STUDENT_T_CONTRIBUTION_ID: Final = "ANALYTICAL_EULER_STUDENT_T_CONTRIBUTION_V1"

STUDENT_T_VAR_CONFIDENCES: Final = (0.95, 0.975, 0.99)
STUDENT_T_ES_CONFIDENCES: Final = (0.975, 0.99)
STUDENT_T_MEASURE_GRID: Final = (
    (AnalyticalMeasureType.VAR, 0.95),
    (AnalyticalMeasureType.VAR, 0.975),
    (AnalyticalMeasureType.ES, 0.975),
    (AnalyticalMeasureType.VAR, 0.99),
    (AnalyticalMeasureType.ES, 0.99),
)

_EPSILON: Final = float(np.finfo(np.float64).eps)


class AnalyticalDeltaTRiskError(ValueError):
    """Stable typed analytical delta-t failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


StudentTRiskError = AnalyticalDeltaTRiskError


def _error(code: str, field: str) -> AnalyticalDeltaTRiskError:
    return AnalyticalDeltaTRiskError(FailureCode(code), field=field)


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


def _percentage(raw: float, public: float, current_value: float) -> PercentageRisk:
    if current_value <= 0.0:
        return PercentageRisk(
            state=ResultAvailability.NOT_APPLICABLE,
            raw_percent=None,
            public_percent=None,
            reason_code=PERCENTAGE_RISK_NONPOSITIVE_CURRENT_VALUE,
        )
    return PercentageRisk(
        state=ResultAvailability.AVAILABLE,
        raw_percent=_finite(100.0 * raw / current_value, field="raw_percentage_risk"),
        public_percent=_finite(
            100.0 * public / current_value,
            field="public_percentage_risk",
        ),
        reason_code=None,
    )


def _reconciliation_tolerance(total: float, raw: float, absolute_scale: float) -> float:
    return _finite(
        256.0 * _EPSILON * max(1.0, abs(total), abs(raw), absolute_scale),
        field="contribution_reconciliation_tolerance",
    )


@dataclass(frozen=True, slots=True)
class AnalyticalDeltaTMeasure:
    measure_type: AnalyticalMeasureType
    confidence: float
    formula_id: str
    student_t_quantile: float
    student_t_density: float
    risk_multiplier: float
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
            "percentage": self.percentage.canonical_payload(),
            "position_contribution_total": self.position_contribution_total,
            "position_contributions": [
                row.canonical_payload() for row in self.position_contributions
            ],
            "public_value": self.public_value,
            "raw_value": self.raw_value,
            "reconciliation_tolerance": self.reconciliation_tolerance,
            "risk_multiplier": self.risk_multiplier,
            "student_t_density": self.student_t_density,
            "student_t_quantile": self.student_t_quantile,
            "units": "USD",
        }


@dataclass(frozen=True, slots=True)
class AnalyticalDeltaTResult:
    contribution_algorithm_id: str
    covariance_state_hash: str
    covariance_to_scale_factor: float
    current_value: float
    degrees_of_freedom: float
    diagnostic_codes: tuple[str, ...]
    evaluation_algorithm_id: str
    exposure_vector_hash: str
    fitted_model_id: str
    gross_market_exposure: float
    measures: tuple[AnalyticalDeltaTMeasure, ...]
    model_id: str
    ordered_risk_factor_ids: tuple[str, ...]
    portfolio_sigma: float
    portfolio_student_t_scale: float
    portfolio_variance: PortfolioVarianceClassification

    def canonical_payload(self) -> dict[str, object]:
        return {
            "contribution_algorithm_id": self.contribution_algorithm_id,
            "covariance_state_hash": self.covariance_state_hash,
            "covariance_to_scale_factor": self.covariance_to_scale_factor,
            "current_value": self.current_value,
            "degrees_of_freedom": self.degrees_of_freedom,
            "diagnostic_codes": list(self.diagnostic_codes),
            "evaluation_algorithm_id": self.evaluation_algorithm_id,
            "exposure_vector_hash": self.exposure_vector_hash,
            "fitted_model_id": self.fitted_model_id,
            "formula_library": {
                "numpy_version": np.__version__,
                "scipy_student_t_distribution": "scipy.stats.t",
                "scipy_version": SCIPY_VERSION,
            },
            "forecast_mean": 0.0,
            "gross_market_exposure": self.gross_market_exposure,
            "horizon": "ONE_US_SESSION",
            "measures": [row.canonical_payload() for row in self.measures],
            "model_id": self.model_id,
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "portfolio_sigma": self.portfolio_sigma,
            "portfolio_student_t_scale": self.portfolio_student_t_scale,
            "portfolio_variance": self.portfolio_variance.canonical_payload(),
            "reconciliation_policy_id": BINARY64_RISK_RECONCILIATION_ID,
            "units": "USD",
        }


def _measure(
    *,
    measure_type: AnalyticalMeasureType,
    confidence: float,
    quantile: float,
    density: float,
    multiplier: float,
    portfolio_scale: float,
    portfolio_variance: float,
    covariance_times_exposure: tuple[float, ...],
    exposure: AnalyticalExposureInput,
) -> AnalyticalDeltaTMeasure:
    raw = _finite(portfolio_scale * multiplier, field="raw_risk")
    public = max(0.0, raw)
    if portfolio_variance == 0.0:
        values = (0.0,) * len(exposure.signed_dollar_exposures)
    else:
        values = tuple(
            _finite(
                (x_i * cx_i / portfolio_variance) * raw,
                field="position_contribution",
            )
            for x_i, cx_i in zip(
                exposure.signed_dollar_exposures,
                covariance_times_exposure,
                strict=True,
            )
        )
    positions = tuple(
        AnalyticalPositionContribution(
            risk_factor_id=factor_id,
            group_id=group_id,
            signed_dollar_exposure=signed_exposure,
            contribution=contribution,
        )
        for factor_id, group_id, signed_exposure, contribution in zip(
            exposure.ordered_risk_factor_ids,
            exposure.ordered_group_ids,
            exposure.signed_dollar_exposures,
            values,
            strict=True,
        )
    )
    position_total = _fsum(
        tuple(row.contribution for row in positions),
        field="position_contribution_total",
    )
    absolute_scale = _fsum(
        tuple(abs(row.contribution) for row in positions),
        field="contribution_absolute_scale",
    )
    tolerance = _reconciliation_tolerance(position_total, raw, absolute_scale)
    if abs(position_total - raw) > tolerance:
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
    group_total = _fsum(
        tuple(row.contribution for row in groups),
        field="group_contribution_total",
    )
    if abs(group_total - raw) > _reconciliation_tolerance(
        group_total,
        raw,
        absolute_scale,
    ):
        raise _error("ANALYTICAL_CONTRIBUTION_RECONCILIATION_FAILED", "group_total")
    return AnalyticalDeltaTMeasure(
        measure_type=measure_type,
        confidence=confidence,
        formula_id=(
            COVARIANCE_MATCHED_STUDENT_T_VAR_FORMULA_ID
            if measure_type is AnalyticalMeasureType.VAR
            else COVARIANCE_MATCHED_STUDENT_T_ES_FORMULA_ID
        ),
        student_t_quantile=quantile,
        student_t_density=density,
        risk_multiplier=multiplier,
        raw_value=raw,
        public_value=public,
        percentage=_percentage(raw, public, exposure.current_value),
        position_contributions=positions,
        cash_contribution=0.0,
        group_contributions=groups,
        position_contribution_total=position_total,
        group_contribution_total=group_total,
        contribution_absolute_scale=absolute_scale,
        reconciliation_tolerance=tolerance,
    )


def calculate_analytical_delta_t(
    exposure: object,
    covariance: object,
    *,
    degrees_of_freedom: object,
    covariance_to_scale_factor: object,
    model_id: object,
    fitted_model_id: object,
) -> AnalyticalDeltaTResult:
    """Calculate the exact one-session analytical delta-t grid and signed Euler rows."""

    if type(exposure) is not AnalyticalExposureInput:
        raise _error("ANALYTICAL_EXPOSURE_INPUT_INVALID", "exposure")
    if type(covariance) is not AnalyticalCovarianceInput:
        raise _error("ANALYTICAL_COVARIANCE_INPUT_INVALID", "covariance")
    if len(covariance.covariance) != len(exposure.ordered_risk_factor_ids):
        raise _error("ANALYTICAL_FACTOR_ORDER_MISMATCH", "covariance_dimensions")
    nu = _finite(degrees_of_freedom, field="degrees_of_freedom")
    if not 2.05 <= nu <= 200.0:
        raise _error("ANALYTICAL_STUDENT_T_DEGREES_OF_FREEDOM_INVALID", "degrees_of_freedom")
    scale_factor = _finite(
        covariance_to_scale_factor,
        field="covariance_to_scale_factor",
    )
    expected_scale_factor = (nu - 2.0) / nu
    if scale_factor != expected_scale_factor:
        raise _error("ANALYTICAL_STUDENT_T_SCALE_FACTOR_MISMATCH", "covariance_to_scale_factor")
    checked_model_id = _identifier(model_id, field="model_id")
    checked_fitted_model_id = _identifier(fitted_model_id, field="fitted_model_id")

    cx_values: list[float] = []
    for row in covariance.covariance:
        cx_values.append(
            _fsum(
                tuple(
                    _finite(coefficient * x_i, field="covariance_exposure_term")
                    for coefficient, x_i in zip(
                        row,
                        exposure.signed_dollar_exposures,
                        strict=True,
                    )
                ),
                field="covariance_times_exposure",
            )
        )
    cx = tuple(cx_values)
    raw_variance = _fsum(
        tuple(
            _finite(x_i * cx_i, field="portfolio_variance_term")
            for x_i, cx_i in zip(
                exposure.signed_dollar_exposures,
                cx,
                strict=True,
            )
        ),
        field="portfolio_variance",
    )
    norm_squared = _fsum(
        tuple(
            _finite(x_i * x_i, field="exposure_norm_term")
            for x_i in exposure.signed_dollar_exposures
        ),
        field="exposure_norm_squared",
    )
    try:
        variance = classify_portfolio_variance(
            raw_variance,
            maximum_eigenvalue=covariance.maximum_eigenvalue,
            exposure_norm_squared=norm_squared,
        )
    except AnalyticalRiskError as exc:
        raise AnalyticalDeltaTRiskError(exc.code, field=exc.field) from None
    sigma = _finite(math.sqrt(variance.effective_variance), field="portfolio_sigma")
    portfolio_scale = _finite(
        sigma * math.sqrt(scale_factor),
        field="portfolio_student_t_scale",
    )
    measures: list[AnalyticalDeltaTMeasure] = []
    for measure_type, confidence in STUDENT_T_MEASURE_GRID:
        quantile = _finite(
            student_t_distribution.ppf(confidence, nu),
            field="student_t_quantile",
        )
        density = _finite(
            student_t_distribution.pdf(quantile, nu),
            field="student_t_density",
        )
        if density <= 0.0:
            raise _error("ANALYTICAL_RISK_NUMERICAL_INVALID", "student_t_density")
        if measure_type is AnalyticalMeasureType.VAR:
            multiplier = quantile
        else:
            multiplier = _finite(
                ((nu + quantile * quantile) / (nu - 1.0)) * density / (1.0 - confidence),
                field="student_t_es_multiplier",
            )
        measures.append(
            _measure(
                measure_type=measure_type,
                confidence=confidence,
                quantile=quantile,
                density=density,
                multiplier=multiplier,
                portfolio_scale=portfolio_scale,
                portfolio_variance=variance.effective_variance,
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
    return AnalyticalDeltaTResult(
        contribution_algorithm_id=ANALYTICAL_EULER_STUDENT_T_CONTRIBUTION_ID,
        covariance_state_hash=covariance.covariance_state_hash,
        covariance_to_scale_factor=scale_factor,
        current_value=exposure.current_value,
        degrees_of_freedom=nu,
        diagnostic_codes=diagnostics,
        evaluation_algorithm_id=ANALYTICAL_DELTA_T_EVALUATION_ID,
        exposure_vector_hash=exposure.exposure_vector_hash,
        fitted_model_id=checked_fitted_model_id,
        gross_market_exposure=exposure.gross_market_exposure,
        measures=tuple(measures),
        model_id=checked_model_id,
        ordered_risk_factor_ids=exposure.ordered_risk_factor_ids,
        portfolio_sigma=sigma,
        portfolio_student_t_scale=portfolio_scale,
        portfolio_variance=variance,
    )


__all__ = [
    "ANALYTICAL_DELTA_T_EVALUATION_ID",
    "ANALYTICAL_EULER_STUDENT_T_CONTRIBUTION_ID",
    "COVARIANCE_MATCHED_STUDENT_T_ES_FORMULA_ID",
    "COVARIANCE_MATCHED_STUDENT_T_VAR_FORMULA_ID",
    "STUDENT_T_ES_CONFIDENCES",
    "STUDENT_T_MEASURE_GRID",
    "STUDENT_T_VAR_CONFIDENCES",
    "AnalyticalDeltaTMeasure",
    "AnalyticalDeltaTResult",
    "AnalyticalDeltaTRiskError",
    "StudentTRiskError",
    "calculate_analytical_delta_t",
]
