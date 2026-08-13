"""Shared valuation adapters for analytical and scenario market-model outputs."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from equity_risk_engine.valuation.filtered_historical import (
        FhsValuedScenarioSet,
        FilteredHistoricalValuationError,
        value_fhs_one_session_scenarios,
        value_fhs_ten_session_scenarios,
    )
    from equity_risk_engine.valuation.historical import (
        HistoricalV2ValuedScenario,
        HistoricalV2ValuedScenarioSet,
        HistoricalValuationError,
        HistoricalValuedScenarioSet,
        value_historical_scenarios,
        value_historical_v2_scenarios,
    )


def __getattr__(name: str) -> object:
    fhs_names = {
        "FhsValuedScenarioSet",
        "FilteredHistoricalValuationError",
        "value_fhs_one_session_scenarios",
        "value_fhs_ten_session_scenarios",
    }
    historical_names = {
        "HistoricalValuationError",
        "HistoricalV2ValuedScenario",
        "HistoricalV2ValuedScenarioSet",
        "HistoricalValuedScenarioSet",
        "value_historical_scenarios",
        "value_historical_v2_scenarios",
    }
    if name in fhs_names:
        from equity_risk_engine.valuation import filtered_historical

        return getattr(filtered_historical, name)
    if name in historical_names:
        from equity_risk_engine.valuation import historical

        return getattr(historical, name)
    raise AttributeError(name)


__all__ = [
    "HistoricalValuationError",
    "HistoricalV2ValuedScenario",
    "HistoricalV2ValuedScenarioSet",
    "HistoricalValuedScenarioSet",
    "FhsValuedScenarioSet",
    "FilteredHistoricalValuationError",
    "value_fhs_one_session_scenarios",
    "value_fhs_ten_session_scenarios",
    "value_historical_scenarios",
    "value_historical_v2_scenarios",
]
