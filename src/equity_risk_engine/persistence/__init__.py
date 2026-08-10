"""Immutable artifact-contract helpers and explicit sealed risk artifacts."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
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
]
