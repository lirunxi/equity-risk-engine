"""Focused M4-006 semantic-v2 Historical Simulation valuation tests."""

from __future__ import annotations

import math
from dataclasses import replace
from functools import lru_cache

import pytest

import equity_risk_engine.valuation.retail as retail_module
from equity_risk_engine.simulation.historical import (
    enumerate_historical_v2_one_session_scenarios,
)
from equity_risk_engine.valuation.historical import (
    HistoricalV2ValuedScenarioSet,
    HistoricalValuationError,
    value_historical_v2_scenarios,
)
from equity_risk_engine.valuation.retail import RetailScenarioVector
from tests.unit.simulation.test_m4_006_direct_historical import (
    _direct_market,
    _evaluation_request,
    _fitted,
)
from tests.unit.valuation.test_m4_004_fhs_valuation import _origin


@lru_cache(maxsize=1)
def _direct_valued() -> HistoricalV2ValuedScenarioSet:
    market = _direct_market()
    return value_historical_v2_scenarios(
        market_scenarios=market,
        origin=_origin(market.ordered_risk_factor_ids),
        ordered_group_ids=("CORE",),
    )


@lru_cache(maxsize=1)
def _one_session_valued() -> HistoricalV2ValuedScenarioSet:
    fitted = _fitted()
    market = enumerate_historical_v2_one_session_scenarios(
        fitted_model=fitted,
        request=_evaluation_request(fitted, direct=False),
    )
    return value_historical_v2_scenarios(
        market_scenarios=market,
        origin=_origin(market.ordered_risk_factor_ids),
        ordered_group_ids=("CORE",),
    )


def test_direct_terminal_vector_is_valued_once_and_keeps_both_vector_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    market = _direct_market()
    calls: list[RetailScenarioVector] = []
    shared = retail_module.value_retail_scenario

    def spy(origin: object, vector: object) -> object:
        assert type(vector) is RetailScenarioVector
        calls.append(vector)
        return shared(origin, vector)

    monkeypatch.setattr(retail_module, "value_retail_scenario", spy)
    origin = _origin(market.ordered_risk_factor_ids)
    valued = value_historical_v2_scenarios(
        market_scenarios=market,
        origin=origin,
        ordered_group_ids=("CORE",),
    )
    assert len(calls) == 1241
    assert all(vector.horizon_sessions == 10 for vector in calls)
    assert tuple(row.scenario_vector_id for row in valued.scenarios) == tuple(
        row.scenario_vector_id for row in market.scenarios
    )
    assert all(row.scenario_vector_id != row.valuation_vector_id for row in valued.scenarios)
    first_market = market.scenarios[0]
    first = valued.scenarios[0]
    expected = math.fsum(
        float(holding.allocation_amount) * (math.exp(log_return) - 1.0)
        for holding, log_return in zip(
            origin.holdings,
            first_market.ordered_log_returns,
            strict=True,
        )
    )
    assert abs(first.signed_portfolio_pnl - expected) <= first.pnl_reconciliation_tolerance
    assert first.ordered_source_sessions == (
        first_market.vector_identity.ordered_source_session_ids
    )
    assert first.ordered_source_row_ids == first_market.vector_identity.ordered_source_row_ids
    assert first.source_end_schedule_index == first.source_start_schedule_index + 9
    assert first.portfolio_loss == -first.signed_portfolio_pnl
    assert all(row.portfolio_loss <= row.initial_value for row in valued.scenarios)


def test_v2_one_session_uses_distinct_model_and_retail_vector_identity() -> None:
    valued = _one_session_valued()
    assert len(valued.scenarios) == 1250
    assert all(len(row.ordered_source_sessions) == 1 for row in valued.scenarios)
    assert all(row.scenario_vector_id != row.valuation_vector_id for row in valued.scenarios)


def test_v2_valued_set_rejects_duplicate_valuation_identity_and_overlap_tamper() -> None:
    valued = _direct_valued()
    first, second = valued.scenarios[:2]
    with pytest.raises(HistoricalValuationError, match="RECONCILIATION_FAILED"):
        replace(
            valued,
            scenarios=(
                first,
                replace(second, valuation_vector_id=first.valuation_vector_id),
                *valued.scenarios[2:],
            ),
        )
    changed_sessions = (
        second.ordered_source_sessions[0],
        first.ordered_source_sessions[0],
        *second.ordered_source_sessions[2:],
    )
    with pytest.raises(HistoricalValuationError, match="RECONCILIATION_FAILED"):
        replace(
            valued,
            scenarios=(
                first,
                replace(second, ordered_source_sessions=changed_sessions),
                *valued.scenarios[2:],
            ),
        )


def test_v2_valuation_rejects_factor_order_mismatch() -> None:
    market = _direct_market()
    with pytest.raises(HistoricalValuationError, match="FACTOR_ORDER_MISMATCH"):
        value_historical_v2_scenarios(
            market_scenarios=market,
            origin=_origin((*market.ordered_risk_factor_ids, "extra")),
        )
