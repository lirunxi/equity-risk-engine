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
    from equity_risk_engine.risk.filtered_historical import (
        FhsOneSessionRiskResult,
        FhsTenSessionRiskResult,
        FilteredHistoricalRiskError,
        calculate_fhs_one_session_risk,
        calculate_fhs_ten_session_risk,
    )
    from equity_risk_engine.risk.historical import (
        DIRECT_HISTORICAL_TEN_SESSION_ES_CONFIDENCES,
        DIRECT_HISTORICAL_TEN_SESSION_VAR_CONFIDENCES,
        HISTORICAL_REQUIRED_ES_CONFIDENCES,
        HISTORICAL_REQUIRED_VAR_CONFIDENCES,
        HISTORICAL_V2_ONE_SESSION_ES_CONFIDENCES,
        HISTORICAL_V2_ONE_SESSION_VAR_CONFIDENCES,
        HistoricalRiskResult,
        HistoricalV2RiskResult,
        calculate_historical_risk,
        calculate_historical_v2_risk,
    )
    from equity_risk_engine.risk.student_t import (
        ANALYTICAL_DELTA_T_EVALUATION_ID,
        ANALYTICAL_EULER_STUDENT_T_CONTRIBUTION_ID,
        COVARIANCE_MATCHED_STUDENT_T_ES_FORMULA_ID,
        COVARIANCE_MATCHED_STUDENT_T_VAR_FORMULA_ID,
        AnalyticalDeltaTMeasure,
        AnalyticalDeltaTResult,
        AnalyticalDeltaTRiskError,
        calculate_analytical_delta_t,
    )


def __getattr__(name: str) -> object:
    fhs_names = {
        "FhsOneSessionRiskResult",
        "FhsTenSessionRiskResult",
        "FilteredHistoricalRiskError",
        "calculate_fhs_one_session_risk",
        "calculate_fhs_ten_session_risk",
    }
    contribution_names = {
        "SCENARIO_ES_CONTRIBUTION_ALGORITHM_ID",
        "SCENARIO_VAR_CONTRIBUTION_REASON",
        "ScenarioESContributionResult",
        "calculate_scenario_es_contributions",
    }
    historical_names = {
        "DIRECT_HISTORICAL_TEN_SESSION_ES_CONFIDENCES",
        "DIRECT_HISTORICAL_TEN_SESSION_VAR_CONFIDENCES",
        "HISTORICAL_REQUIRED_ES_CONFIDENCES",
        "HISTORICAL_REQUIRED_VAR_CONFIDENCES",
        "HISTORICAL_V2_ONE_SESSION_ES_CONFIDENCES",
        "HISTORICAL_V2_ONE_SESSION_VAR_CONFIDENCES",
        "HistoricalRiskResult",
        "HistoricalV2RiskResult",
        "calculate_historical_risk",
        "calculate_historical_v2_risk",
    }
    student_t_names = {
        "ANALYTICAL_DELTA_T_EVALUATION_ID",
        "ANALYTICAL_EULER_STUDENT_T_CONTRIBUTION_ID",
        "COVARIANCE_MATCHED_STUDENT_T_ES_FORMULA_ID",
        "COVARIANCE_MATCHED_STUDENT_T_VAR_FORMULA_ID",
        "AnalyticalDeltaTMeasure",
        "AnalyticalDeltaTResult",
        "AnalyticalDeltaTRiskError",
        "calculate_analytical_delta_t",
    }
    if name in fhs_names:
        from equity_risk_engine.risk import filtered_historical

        return getattr(filtered_historical, name)
    if name in contribution_names:
        from equity_risk_engine.risk import contributions

        return getattr(contributions, name)
    if name in historical_names:
        from equity_risk_engine.risk import historical

        return getattr(historical, name)
    if name in student_t_names:
        from equity_risk_engine.risk import student_t

        return getattr(student_t, name)
    raise AttributeError(name)


__all__ = [
    "CONDITION_NUMBER_FAILURE_THRESHOLD",
    "CONDITION_NUMBER_WARNING_THRESHOLD",
    "COVARIANCE_CONDITION_WARNING",
    "COVARIANCE_HEALTH_POLICY_ID",
    "COVARIANCE_MATCHED_STUDENT_T_ES_FORMULA_ID",
    "COVARIANCE_MATCHED_STUDENT_T_VAR_FORMULA_ID",
    "DIRECT_HISTORICAL_TEN_SESSION_ES_CONFIDENCES",
    "DIRECT_HISTORICAL_TEN_SESSION_VAR_CONFIDENCES",
    "ESBoundaryEvidence",
    "EXPLICIT_WEIGHT_NORMALIZATION_ID",
    "HISTORICAL_REQUIRED_ES_CONFIDENCES",
    "HISTORICAL_REQUIRED_VAR_CONFIDENCES",
    "HISTORICAL_V2_ONE_SESSION_ES_CONFIDENCES",
    "HISTORICAL_V2_ONE_SESSION_VAR_CONFIDENCES",
    "LEDOIT_WOLF_SCALED_IDENTITY_ID",
    "MAX_RELATIVE_SYMMETRY_RESIDUAL",
    "CholeskyStatus",
    "ANALYTICAL_DELTA_T_EVALUATION_ID",
    "ANALYTICAL_EULER_STUDENT_T_CONTRIBUTION_ID",
    "AnalyticalDeltaTMeasure",
    "AnalyticalDeltaTResult",
    "AnalyticalDeltaTRiskError",
    "CovarianceError",
    "CovarianceEstimationDiagnostics",
    "CovarianceHealthEvidence",
    "CovarianceHealthResult",
    "LedoitWolfCovarianceEstimate",
    "HistoricalRiskResult",
    "HistoricalV2RiskResult",
    "FhsOneSessionRiskResult",
    "FhsTenSessionRiskResult",
    "FilteredHistoricalRiskError",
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
    "calculate_analytical_delta_t",
    "calculate_historical_risk",
    "calculate_historical_v2_risk",
    "calculate_fhs_one_session_risk",
    "calculate_fhs_ten_session_risk",
    "calculate_scenario_es_contributions",
    "estimate_ledoit_wolf_covariance",
    "weighted_expected_shortfall",
    "weighted_var",
]
