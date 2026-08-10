"""Common risk primitives independent of market-model implementations."""

from typing import TYPE_CHECKING

from equity_risk_engine.risk.covariance import (
    CONDITION_NUMBER_FAILURE_THRESHOLD,
    CONDITION_NUMBER_WARNING_THRESHOLD,
    COVARIANCE_CONDITION_WARNING,
    COVARIANCE_HEALTH_POLICY_ID,
    LEDOIT_WOLF_SCALED_IDENTITY_ID,
    MAX_RELATIVE_SYMMETRY_RESIDUAL,
    CholeskyStatus,
    CovarianceError,
    CovarianceEstimationDiagnostics,
    CovarianceHealthEvidence,
    CovarianceHealthResult,
    LedoitWolfCovarianceEstimate,
    assess_covariance_health,
    estimate_ledoit_wolf_covariance,
)
from equity_risk_engine.risk.tails import (
    EXPLICIT_WEIGHT_NORMALIZATION_ID,
    WEIGHTED_EMPIRICAL_INVERSE_CDF_ID,
    WEIGHTED_EXACT_TAIL_MASS_ES_ID,
    ESBoundaryEvidence,
    TailMassAllocation,
    VaRBoundaryEvidence,
    WeightedExpectedShortfallResult,
    WeightedLossDistribution,
    WeightedLossScenario,
    WeightedRiskError,
    WeightedVaRResult,
    WeightNormalizationEvidence,
    weighted_expected_shortfall,
    weighted_var,
)

if TYPE_CHECKING:
    from equity_risk_engine.risk.contributions import (
        SCENARIO_ES_CONTRIBUTION_ALGORITHM_ID,
        SCENARIO_VAR_CONTRIBUTION_REASON,
        ScenarioESContributionResult,
        calculate_scenario_es_contributions,
    )
    from equity_risk_engine.risk.historical import (
        HISTORICAL_REQUIRED_ES_CONFIDENCES,
        HISTORICAL_REQUIRED_VAR_CONFIDENCES,
        HistoricalRiskResult,
        calculate_historical_risk,
    )


def __getattr__(name: str) -> object:
    contribution_names = {
        "SCENARIO_ES_CONTRIBUTION_ALGORITHM_ID",
        "SCENARIO_VAR_CONTRIBUTION_REASON",
        "ScenarioESContributionResult",
        "calculate_scenario_es_contributions",
    }
    historical_names = {
        "HISTORICAL_REQUIRED_ES_CONFIDENCES",
        "HISTORICAL_REQUIRED_VAR_CONFIDENCES",
        "HistoricalRiskResult",
        "calculate_historical_risk",
    }
    if name in contribution_names:
        from equity_risk_engine.risk import contributions

        return getattr(contributions, name)
    if name in historical_names:
        from equity_risk_engine.risk import historical

        return getattr(historical, name)
    raise AttributeError(name)


__all__ = [
    "CONDITION_NUMBER_FAILURE_THRESHOLD",
    "CONDITION_NUMBER_WARNING_THRESHOLD",
    "COVARIANCE_CONDITION_WARNING",
    "COVARIANCE_HEALTH_POLICY_ID",
    "ESBoundaryEvidence",
    "EXPLICIT_WEIGHT_NORMALIZATION_ID",
    "HISTORICAL_REQUIRED_ES_CONFIDENCES",
    "HISTORICAL_REQUIRED_VAR_CONFIDENCES",
    "LEDOIT_WOLF_SCALED_IDENTITY_ID",
    "MAX_RELATIVE_SYMMETRY_RESIDUAL",
    "CholeskyStatus",
    "CovarianceError",
    "CovarianceEstimationDiagnostics",
    "CovarianceHealthEvidence",
    "CovarianceHealthResult",
    "LedoitWolfCovarianceEstimate",
    "HistoricalRiskResult",
    "SCENARIO_ES_CONTRIBUTION_ALGORITHM_ID",
    "SCENARIO_VAR_CONTRIBUTION_REASON",
    "ScenarioESContributionResult",
    "TailMassAllocation",
    "VaRBoundaryEvidence",
    "WEIGHTED_EMPIRICAL_INVERSE_CDF_ID",
    "WEIGHTED_EXACT_TAIL_MASS_ES_ID",
    "WeightNormalizationEvidence",
    "WeightedExpectedShortfallResult",
    "WeightedLossDistribution",
    "WeightedLossScenario",
    "WeightedRiskError",
    "WeightedVaRResult",
    "assess_covariance_health",
    "calculate_historical_risk",
    "calculate_scenario_es_contributions",
    "estimate_ledoit_wolf_covariance",
    "weighted_expected_shortfall",
    "weighted_var",
]
