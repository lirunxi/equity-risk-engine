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
    from equity_risk_engine.simulation.historical import (
        HISTORICAL_SCENARIO_ID_POLICY_ID,
        HistoricalReturnScenario,
        HistoricalReturnScenarioSet,
        HistoricalSimulationError,
        enumerate_historical_return_scenarios,
        historical_scenario_id,
    )


def __getattr__(name: str) -> object:
    historical_names = {
        "HISTORICAL_SCENARIO_ID_POLICY_ID",
        "HistoricalReturnScenario",
        "HistoricalReturnScenarioSet",
        "HistoricalSimulationError",
        "enumerate_historical_return_scenarios",
        "historical_scenario_id",
    }
    if name in historical_names:
        from equity_risk_engine.simulation import historical

        return getattr(historical, name)
    raise AttributeError(name)


__all__ = [
    "HISTORICAL_SCENARIO_ID_POLICY_ID",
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
    "allocate_normal_mc_scenarios",
    "derive_stream_evidence",
    "draw_standard_normals",
    "enumerate_historical_return_scenarios",
    "generate_normal_mc_market_scenarios",
    "historical_scenario_id",
    "replication_id",
    "scenario_id",
    "validate_normal_mc_stream_plan",
]
