"""Deterministic simulation boundaries."""

from typing import TYPE_CHECKING

from equity_risk_engine.simulation.normal_mc import (
    NORMAL_MC_PRECISION_ALGORITHM_ID,
    NormalMCError,
    NormalMCMarketScenario,
    NormalMCMarketScenarioSet,
    NormalMCReplicationGenerationEvidence,
    NormalMCReplicationPlan,
    NormalMCStreamPlan,
    allocate_normal_mc_scenarios,
    generate_normal_mc_market_scenarios,
    validate_normal_mc_stream_plan,
)
from equity_risk_engine.simulation.streams import (
    MAX_REPLICATION_SCENARIO_COUNT,
    MAX_ROOT_SEED,
    NORMAL_DRAW_TRANSFORM_ORDER_ID,
    NORMAL_MC_REPLICATION_COUNT,
    NUMPY_GENERATOR_PCG64DXSM_ID,
    QUALIFIED_NUMPY_VERSION,
    SEMANTIC_SEEDSEQUENCE_STREAMS_ID,
    SEMANTIC_STREAM_DOMAIN_SEPARATOR,
    SEMANTIC_STREAM_SCHEMA_VERSION,
    SemanticStreamError,
    SemanticStreamEvidence,
    SemanticStreamKey,
    StandardNormalDraws,
    derive_stream_evidence,
    draw_standard_normals,
    replication_id,
    scenario_id,
)

if TYPE_CHECKING:
    from equity_risk_engine.simulation.filtered_historical import (
        FhsOneSessionScenario,
        FhsOneSessionScenarioSet,
        FhsTenSessionScenario,
        FhsTenSessionScenarioSet,
        FilteredHistoricalSimulationError,
        enumerate_fhs_one_session_scenarios,
        enumerate_fhs_ten_session_scenarios,
    )
    from equity_risk_engine.simulation.historical import (
        DIRECT_HISTORICAL_TEN_SESSION_SCENARIO_ID_POLICY_ID,
        HISTORICAL_SCENARIO_ID_POLICY_ID,
        HISTORICAL_V2_ONE_SESSION_SCENARIO_ID_POLICY_ID,
        HistoricalReturnScenario,
        HistoricalReturnScenarioSet,
        HistoricalSimulationError,
        HistoricalV2Scenario,
        HistoricalV2ScenarioSet,
        enumerate_direct_historical_ten_session_scenarios,
        enumerate_historical_return_scenarios,
        enumerate_historical_v2_one_session_scenarios,
        historical_scenario_id,
    )


def __getattr__(name: str) -> object:
    fhs_names = {
        "FhsOneSessionScenario",
        "FhsOneSessionScenarioSet",
        "FhsTenSessionScenario",
        "FhsTenSessionScenarioSet",
        "FilteredHistoricalSimulationError",
        "enumerate_fhs_one_session_scenarios",
        "enumerate_fhs_ten_session_scenarios",
    }
    historical_names = {
        "DIRECT_HISTORICAL_TEN_SESSION_SCENARIO_ID_POLICY_ID",
        "HISTORICAL_SCENARIO_ID_POLICY_ID",
        "HISTORICAL_V2_ONE_SESSION_SCENARIO_ID_POLICY_ID",
        "HistoricalReturnScenario",
        "HistoricalReturnScenarioSet",
        "HistoricalSimulationError",
        "HistoricalV2Scenario",
        "HistoricalV2ScenarioSet",
        "enumerate_direct_historical_ten_session_scenarios",
        "enumerate_historical_return_scenarios",
        "enumerate_historical_v2_one_session_scenarios",
        "historical_scenario_id",
    }
    if name in fhs_names:
        from equity_risk_engine.simulation import filtered_historical

        return getattr(filtered_historical, name)
    if name in historical_names:
        from equity_risk_engine.simulation import historical

        return getattr(historical, name)
    raise AttributeError(name)


__all__ = [
    "DIRECT_HISTORICAL_TEN_SESSION_SCENARIO_ID_POLICY_ID",
    "HISTORICAL_SCENARIO_ID_POLICY_ID",
    "HISTORICAL_V2_ONE_SESSION_SCENARIO_ID_POLICY_ID",
    "MAX_REPLICATION_SCENARIO_COUNT",
    "MAX_ROOT_SEED",
    "NORMAL_DRAW_TRANSFORM_ORDER_ID",
    "NORMAL_MC_REPLICATION_COUNT",
    "NORMAL_MC_PRECISION_ALGORITHM_ID",
    "NUMPY_GENERATOR_PCG64DXSM_ID",
    "NormalMCError",
    "NormalMCMarketScenario",
    "NormalMCMarketScenarioSet",
    "NormalMCReplicationGenerationEvidence",
    "NormalMCReplicationPlan",
    "NormalMCStreamPlan",
    "QUALIFIED_NUMPY_VERSION",
    "SEMANTIC_SEEDSEQUENCE_STREAMS_ID",
    "SEMANTIC_STREAM_DOMAIN_SEPARATOR",
    "SEMANTIC_STREAM_SCHEMA_VERSION",
    "SemanticStreamError",
    "SemanticStreamEvidence",
    "SemanticStreamKey",
    "StandardNormalDraws",
    "HistoricalReturnScenario",
    "HistoricalReturnScenarioSet",
    "HistoricalSimulationError",
    "HistoricalV2Scenario",
    "HistoricalV2ScenarioSet",
    "FhsOneSessionScenario",
    "FhsOneSessionScenarioSet",
    "FhsTenSessionScenario",
    "FhsTenSessionScenarioSet",
    "FilteredHistoricalSimulationError",
    "allocate_normal_mc_scenarios",
    "derive_stream_evidence",
    "draw_standard_normals",
    "enumerate_historical_return_scenarios",
    "enumerate_historical_v2_one_session_scenarios",
    "enumerate_direct_historical_ten_session_scenarios",
    "enumerate_fhs_one_session_scenarios",
    "enumerate_fhs_ten_session_scenarios",
    "generate_normal_mc_market_scenarios",
    "historical_scenario_id",
    "replication_id",
    "scenario_id",
    "validate_normal_mc_stream_plan",
]
