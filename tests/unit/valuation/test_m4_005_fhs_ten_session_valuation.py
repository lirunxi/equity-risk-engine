"""Focused M4-005 frozen terminal ten-session FHS valuation tests."""

from __future__ import annotations

import math
from dataclasses import replace
from functools import lru_cache
from typing import cast

import pytest

import equity_risk_engine.valuation.retail as retail_module
from equity_risk_engine.models.contracts import EvaluationMethod
from equity_risk_engine.valuation.filtered_historical import (
    FhsValuedScenarioSet,
    FilteredHistoricalValuationError,
    value_fhs_ten_session_scenarios,
)
from equity_risk_engine.valuation.retail import RetailScenarioVector
from tests.unit.simulation.test_m4_005_fhs_ten_session import _market
from tests.unit.valuation.test_m4_004_fhs_valuation import _origin


@lru_cache(maxsize=1)
def _valued() -> FhsValuedScenarioSet:
    market = _market()
    return value_fhs_ten_session_scenarios(
        market_scenarios=market,
        origin=_origin(market.ordered_risk_factor_ids),
        ordered_group_ids=("CORE",),
    )


def test_terminal_ten_session_return_is_valued_once_with_both_vector_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    market = _market()
    calls: list[RetailScenarioVector] = []
    shared = retail_module.value_retail_scenario

    def spy(origin: object, vector: object) -> object:
        assert type(vector) is RetailScenarioVector
        calls.append(vector)
        return shared(origin, vector)

    monkeypatch.setattr(retail_module, "value_retail_scenario", spy)
    valued = value_fhs_ten_session_scenarios(
        market_scenarios=market,
        origin=_origin(market.ordered_risk_factor_ids),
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
    origin = _origin(market.ordered_risk_factor_ids)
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
    assert first.source_end_schedule_index == first.source_schedule_index + 9
    assert first.portfolio_loss == -first.signed_portfolio_pnl


def test_ten_session_valuation_rejects_wrong_origin_and_lineage_tampering() -> None:
    market = _market()
    with pytest.raises(FilteredHistoricalValuationError, match="FACTOR_ORDER_MISMATCH"):
        value_fhs_ten_session_scenarios(
            market_scenarios=market,
            origin=_origin(tuple(reversed((*market.ordered_risk_factor_ids, "extra")))),
        )
    valued = _valued()
    with pytest.raises(FilteredHistoricalValuationError, match="RECONCILIATION_FAILED"):
        replace(
            valued.scenarios[0],
            ordered_source_row_ids=valued.scenarios[0].ordered_source_row_ids[:-1],
        )
    with pytest.raises(FilteredHistoricalValuationError, match="RECONCILIATION_FAILED"):
        replace(
            valued,
            evaluation_method=cast(
                EvaluationMethod,
                "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
            ),
        )
