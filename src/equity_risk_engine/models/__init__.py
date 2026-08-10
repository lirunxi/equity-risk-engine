"""Internal closed market-model contracts and bounded baseline implementations."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from equity_risk_engine.models.historical import HistoricalSimulationModel


def __getattr__(name: str) -> object:
    if name == "HistoricalSimulationModel":
        from equity_risk_engine.models.historical import HistoricalSimulationModel

        return HistoricalSimulationModel
    raise AttributeError(name)


__all__ = ["HistoricalSimulationModel"]
