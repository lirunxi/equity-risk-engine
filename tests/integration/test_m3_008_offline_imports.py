"""M3-008 public-boundary imports remain fully offline."""

from __future__ import annotations

import socket
from importlib import import_module

import pytest


def test_historical_and_risk_artifact_boundaries_import_without_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        del args, kwargs
        raise AssertionError("M3-008 import attempted a network connection")

    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)

    models = import_module("equity_risk_engine.models")
    simulation = import_module("equity_risk_engine.simulation")
    valuation = import_module("equity_risk_engine.valuation")
    risk = import_module("equity_risk_engine.risk")
    persistence = import_module("equity_risk_engine.persistence")

    assert callable(models.HistoricalSimulationModel)
    assert callable(simulation.enumerate_historical_return_scenarios)
    assert callable(valuation.value_historical_scenarios)
    assert callable(risk.calculate_historical_risk)
    assert callable(persistence.build_risk_sealed_package)
