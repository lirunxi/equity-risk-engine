"""Focused M4-004 frozen-allocation FHS valuation tests."""

from __future__ import annotations

import math
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace
from typing import cast

import pytest

import equity_risk_engine.valuation.retail as retail_module
from equity_risk_engine.data.snapshots import RetailPortfolioSnapshot
from equity_risk_engine.models.contracts import (
    EvaluationMethod,
    Horizon,
    ModelEvaluationRequest,
    OutputDiscriminant,
    StorageProfile,
)
from equity_risk_engine.models.filtered_historical import construct_filtered_historical_model
from equity_risk_engine.simulation.filtered_historical import (
    FhsOneSessionScenarioSet,
    enumerate_fhs_one_session_scenarios,
)
from equity_risk_engine.valuation.filtered_historical import (
    FilteredHistoricalValuationError,
    value_fhs_one_session_scenarios,
)
from equity_risk_engine.valuation.retail import (
    RetailValuationOrigin,
    RetailValuationOriginHolding,
)
from tests.unit.models.test_m4_003_residual_state import (
    SHA_1,
    SHA_2,
    SHA_3,
    _descriptor,
    _deterministic_fit,
    _request,
)


def _origin(factors: tuple[str, ...]) -> RetailValuationOrigin:
    amount = Decimal("100") / len(factors)
    holdings = tuple(
        RetailValuationOriginHolding(
            security_id=factor,
            user_ticker=f"T{index}",
            provider_resolution_id=f"resolution-{index}",
            allocation_amount=amount,
            weight=Decimal(1) / len(factors),
            approved_current_mark=Decimal("1"),
            origin_adjusted_close=Decimal("1"),
            raw_source_revision_id=f"revision-{index}",
            data_vintage_id="vintage-1",
        )
        for index, factor in enumerate(factors)
    )
    origin = object.__new__(RetailValuationOrigin)
    object.__setattr__(origin, "holdings", holdings)
    object.__setattr__(origin, "current_value", Decimal("100"))
    object.__setattr__(origin, "valuation_origin_id", SHA_1)
    object.__setattr__(origin, "market_snapshot_id", SHA_2)
    object.__setattr__(
        origin,
        "portfolio_snapshot",
        cast(RetailPortfolioSnapshot, SimpleNamespace(portfolio_snapshot_id=SHA_3)),
    )
    return origin


def _market() -> FhsOneSessionScenarioSet:
    fitted = construct_filtered_historical_model(
        _descriptor(),
        _request(750),
        fit_factor=_deterministic_fit,
    ).fitted_model
    request = ModelEvaluationRequest(
        child_calculation_id=SHA_1,
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
        horizon=Horizon.ONE_US_SESSION,
        requested_var_confidences=(0.95, 0.975, 0.99),
        requested_es_confidences=(0.975, 0.99),
        ordered_risk_factor_ids=fitted.fit_request.ordered_risk_factor_ids,
        requested_output=OutputDiscriminant.SCENARIO,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
    )
    return enumerate_fhs_one_session_scenarios(fitted_model=fitted, request=request)


def test_every_fhs_row_uses_shared_frozen_valuation_and_preserves_both_vector_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    market = _market()
    factors = market.ordered_risk_factor_ids
    calls = 0
    shared = retail_module.value_retail_scenario

    def spy(origin: object, vector: object) -> object:
        nonlocal calls
        calls += 1
        return shared(origin, vector)

    monkeypatch.setattr(retail_module, "value_retail_scenario", spy)
    valued = value_fhs_one_session_scenarios(
        market_scenarios=market,
        origin=_origin(factors),
        ordered_group_ids=("CORE", "HEDGE"),
    )
    assert calls == 750
    assert tuple(row.scenario_id for row in valued.scenarios) == tuple(
        row.scenario_id for row in market.scenarios
    )
    assert tuple(row.scenario_vector_id for row in valued.scenarios) == tuple(
        row.scenario_vector_id for row in market.scenarios
    )
    assert all(row.scenario_vector_id != row.valuation_vector_id for row in valued.scenarios)
    assert all(row.portfolio_loss == -row.signed_portfolio_pnl for row in valued.scenarios)
    assert all(
        abs(row.holding_pnl_sum - row.signed_portfolio_pnl) <= row.pnl_reconciliation_tolerance
        for row in valued.scenarios
    )
    assert valued.ordered_group_ids == ("CORE", "HEDGE")
    expected_first_pnl = math.fsum(
        float(holding.allocation_amount) * (math.exp(log_return) - 1.0)
        for holding, log_return in zip(
            _origin(factors).holdings,
            market.scenarios[0].ordered_log_returns,
            strict=True,
        )
    )
    assert abs(valued.scenarios[0].signed_portfolio_pnl - expected_first_pnl) <= (
        valued.scenarios[0].pnl_reconciliation_tolerance
    )
    with pytest.raises(FilteredHistoricalValuationError, match="RECONCILIATION_FAILED"):
        replace(
            valued.scenarios[0],
            signed_portfolio_pnl=valued.scenarios[0].signed_portfolio_pnl + 1e-8,
        )


def test_factor_order_mismatch_fails_before_valuation() -> None:
    market = _market()
    with pytest.raises(FilteredHistoricalValuationError, match="FACTOR_ORDER_MISMATCH"):
        value_fhs_one_session_scenarios(
            market_scenarios=market,
            origin=_origin(tuple(reversed(market.ordered_risk_factor_ids))),
        )
