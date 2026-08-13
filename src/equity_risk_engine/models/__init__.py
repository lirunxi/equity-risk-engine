"""Internal closed market-model contracts and bounded baseline implementations."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from equity_risk_engine.models.filtered_historical import (
        FilteredHistoricalFitArtifacts,
        construct_filtered_historical_model,
    )
    from equity_risk_engine.models.fit_lineage import assemble_model_fit_request
    from equity_risk_engine.models.historical import (
        HistoricalSimulationModel,
        construct_historical_multi_horizon_model,
    )
    from equity_risk_engine.models.student_t import (
        StudentTCalibrationResult,
        StudentTFitArtifacts,
        StudentTFitError,
        StudentTLikelihoodInput,
        StudentTModel,
        calculate_student_t_profile_likelihood,
        calibrate_student_t_state,
        construct_student_t_fitted_model,
        optimize_student_t_degrees_of_freedom,
        prepare_student_t_likelihood,
        select_student_t_candidate,
        student_t_average_negative_log_likelihood,
        student_t_finding_codes,
    )
    from equity_risk_engine.models.volatility import (
        ConditionalVolatilityFitResult,
        VolatilityFactorInput,
        VolatilityFitError,
        VolatilityParameters,
        VolatilityReturnPoint,
        calculate_volatility_diagnostics,
        filter_conditional_volatility,
        fit_conditional_volatility_factor,
        forecast_one_step_volatility,
    )


def __getattr__(name: str) -> object:
    if name in {
        "HistoricalSimulationModel",
        "construct_historical_multi_horizon_model",
    }:
        from equity_risk_engine.models import historical

        return getattr(historical, name)
    if name in {
        "FilteredHistoricalFitArtifacts",
        "construct_filtered_historical_model",
    }:
        from equity_risk_engine.models import filtered_historical

        return getattr(filtered_historical, name)
    if name == "assemble_model_fit_request":
        from equity_risk_engine.models.fit_lineage import assemble_model_fit_request

        return assemble_model_fit_request
    if name in {
        "StudentTCalibrationResult",
        "StudentTFitArtifacts",
        "StudentTFitError",
        "StudentTLikelihoodInput",
        "StudentTModel",
        "calculate_student_t_profile_likelihood",
        "calibrate_student_t_state",
        "construct_student_t_fitted_model",
        "optimize_student_t_degrees_of_freedom",
        "prepare_student_t_likelihood",
        "select_student_t_candidate",
        "student_t_average_negative_log_likelihood",
        "student_t_finding_codes",
    }:
        from equity_risk_engine.models import student_t

        return getattr(student_t, name)
    if name in {
        "ConditionalVolatilityFitResult",
        "VolatilityFactorInput",
        "VolatilityFitError",
        "VolatilityParameters",
        "VolatilityReturnPoint",
        "calculate_volatility_diagnostics",
        "filter_conditional_volatility",
        "fit_conditional_volatility_factor",
        "forecast_one_step_volatility",
    }:
        from equity_risk_engine.models import volatility

        return getattr(volatility, name)
    raise AttributeError(name)


__all__ = [
    "ConditionalVolatilityFitResult",
    "FilteredHistoricalFitArtifacts",
    "HistoricalSimulationModel",
    "StudentTCalibrationResult",
    "StudentTFitArtifacts",
    "StudentTFitError",
    "StudentTLikelihoodInput",
    "StudentTModel",
    "VolatilityFactorInput",
    "VolatilityFitError",
    "VolatilityParameters",
    "VolatilityReturnPoint",
    "assemble_model_fit_request",
    "calculate_volatility_diagnostics",
    "construct_filtered_historical_model",
    "construct_historical_multi_horizon_model",
    "construct_student_t_fitted_model",
    "filter_conditional_volatility",
    "fit_conditional_volatility_factor",
    "forecast_one_step_volatility",
    "calculate_student_t_profile_likelihood",
    "calibrate_student_t_state",
    "optimize_student_t_degrees_of_freedom",
    "prepare_student_t_likelihood",
    "select_student_t_candidate",
    "student_t_average_negative_log_likelihood",
    "student_t_finding_codes",
]
