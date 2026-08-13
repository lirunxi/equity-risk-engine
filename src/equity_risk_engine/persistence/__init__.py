"""Immutable artifact-contract helpers and explicit sealed risk artifacts."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from equity_risk_engine.persistence.advanced_risk_artifacts import (
        AdvancedEvaluationArtifact,
        AdvancedFitArtifact,
        AdvancedRiskArtifactError,
        AdvancedTable,
        AdvancedTableRow,
        ValidatedAdvancedRiskArtifactPackage,
        build_advanced_risk_sealed_package,
        build_advanced_table,
        expected_advanced_table_paths,
        validate_advanced_risk_artifact_package,
        validate_risk_artifact_package_compatible,
    )
    from equity_risk_engine.persistence.risk_artifacts import (
        ContributionRow,
        ModelResultArtifact,
        NormalMCDiagnosticsArtifact,
        RiskArtifactBundle,
        RiskArtifactError,
        RiskSummaryRow,
        ScenarioPnlRow,
        TailScenarioPositionRow,
        TailScenarioRow,
        build_model_result_artifact,
        build_normal_mc_diagnostics_artifact,
        build_risk_sealed_package,
        validate_risk_artifact_package,
    )


def __getattr__(name: str) -> object:
    advanced_artifact_names = {
        "AdvancedEvaluationArtifact",
        "AdvancedFitArtifact",
        "AdvancedRiskArtifactError",
        "AdvancedTable",
        "AdvancedTableRow",
        "ValidatedAdvancedRiskArtifactPackage",
        "build_advanced_risk_sealed_package",
        "build_advanced_table",
        "expected_advanced_table_paths",
        "validate_advanced_risk_artifact_package",
        "validate_risk_artifact_package_compatible",
    }
    if name in advanced_artifact_names:
        from equity_risk_engine.persistence import advanced_risk_artifacts

        return getattr(advanced_risk_artifacts, name)
    risk_artifact_names = {
        "ContributionRow",
        "ModelResultArtifact",
        "NormalMCDiagnosticsArtifact",
        "RiskArtifactBundle",
        "RiskArtifactError",
        "RiskSummaryRow",
        "ScenarioPnlRow",
        "TailScenarioPositionRow",
        "TailScenarioRow",
        "build_model_result_artifact",
        "build_normal_mc_diagnostics_artifact",
        "build_risk_sealed_package",
        "validate_risk_artifact_package",
    }
    if name in risk_artifact_names:
        from equity_risk_engine.persistence import risk_artifacts

        return getattr(risk_artifacts, name)
    raise AttributeError(name)


__all__ = [
    "AdvancedEvaluationArtifact",
    "AdvancedFitArtifact",
    "AdvancedRiskArtifactError",
    "AdvancedTable",
    "AdvancedTableRow",
    "ContributionRow",
    "ModelResultArtifact",
    "NormalMCDiagnosticsArtifact",
    "RiskArtifactBundle",
    "RiskArtifactError",
    "RiskSummaryRow",
    "ScenarioPnlRow",
    "TailScenarioPositionRow",
    "TailScenarioRow",
    "ValidatedAdvancedRiskArtifactPackage",
    "build_advanced_risk_sealed_package",
    "build_advanced_table",
    "build_model_result_artifact",
    "build_normal_mc_diagnostics_artifact",
    "build_risk_sealed_package",
    "expected_advanced_table_paths",
    "validate_advanced_risk_artifact_package",
    "validate_risk_artifact_package",
    "validate_risk_artifact_package_compatible",
]
