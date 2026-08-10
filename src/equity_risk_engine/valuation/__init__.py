"""Shared valuation adapters for analytical and scenario market-model outputs."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from equity_risk_engine.valuation.historical import (
        HistoricalValuationError,
        HistoricalValuedScenarioSet,
        value_historical_scenarios,
    )


def __getattr__(name: str) -> object:
    historical_names = {
        "HistoricalValuationError",
        "HistoricalValuedScenarioSet",
        "value_historical_scenarios",
    }
    if name in historical_names:
        from equity_risk_engine.valuation import historical

        return getattr(historical, name)
    raise AttributeError(name)


__all__ = [
    "HistoricalValuationError",
    "HistoricalValuedScenarioSet",
    "value_historical_scenarios",
]
