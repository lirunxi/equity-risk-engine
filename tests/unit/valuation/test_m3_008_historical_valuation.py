"""M3-008 Historical Simulation valuation-boundary evidence."""

from __future__ import annotations

import math
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import cast

import pytest

import equity_risk_engine.valuation.retail as retail_module
from equity_risk_engine.data.snapshots import RetailPortfolioSnapshot
from equity_risk_engine.models.contracts import (
    EMPIRICAL_HISTORICAL_ENUMERATION_ID,
    EQUAL_WEIGHT_POLICY_ID,
    UNCHANGED_ROW_POLICY_ID,
    EvaluationMethod,
    Horizon,
)
from equity_risk_engine.simulation.historical import (
    HISTORICAL_SCENARIO_ID_POLICY_ID,
    HistoricalReturnScenario,
    HistoricalReturnScenarioSet,
    historical_scenario_id,
)
from equity_risk_engine.valuation.analytical import UNKNOWN_GROUP_ID
from equity_risk_engine.valuation.historical import (
    HistoricalValuationError,
    value_historical_scenarios,
)
from equity_risk_engine.valuation.retail import (
    RetailValuationOrigin,
    RetailValuationOriginHolding,
)

SHA_1 = "sha256-" + "1" * 64
SHA_2 = "sha256-" + "2" * 64
SHA_3 = "sha256-" + "3" * 64
SHA_4 = "sha256-" + "4" * 64


def _origin() -> RetailValuationOrigin:
    holdings = tuple(
        RetailValuationOriginHolding(
            security_id=f"risk-{letter}",
            user_ticker=letter.upper(),
            provider_resolution_id=f"resolution-{letter}",
            allocation_amount=allocation,
            weight=weight,
            approved_current_mark=Decimal("1"),
            origin_adjusted_close=Decimal("1"),
            raw_source_revision_id=f"revision-{letter}",
            data_vintage_id="vintage-1",
        )
        for letter, allocation, weight in (
            ("a", Decimal("0.1"), Decimal("0.3333333333333333333333333333")),
            ("b", Decimal("0.2"), Decimal("0.6666666666666666666666666667")),
        )
    )
    origin = object.__new__(RetailValuationOrigin)
    object.__setattr__(origin, "holdings", holdings)
    object.__setattr__(origin, "current_value", Decimal("0.3"))
    object.__setattr__(origin, "valuation_origin_id", SHA_1)
    object.__setattr__(origin, "market_snapshot_id", SHA_2)
    object.__setattr__(
        origin,
        "portfolio_snapshot",
        cast(RetailPortfolioSnapshot, SimpleNamespace(portfolio_snapshot_id=SHA_3)),
    )
    return origin


def _market_scenarios(
    *,
    factors: tuple[str, ...] = ("risk-a", "risk-b"),
) -> HistoricalReturnScenarioSet:
    dates = (date(2024, 1, 2), date(2024, 1, 3))
    rows = (
        (math.log(2.0), math.log(0.5)),
        (math.log(1.1), math.log(0.9)),
    )
    scenarios = tuple(
        HistoricalReturnScenario(
            scenario_id=historical_scenario_id(source_date),
            source_date=source_date,
            scenario_weight=0.5,
            ordered_log_returns=returns,
        )
        for source_date, returns in zip(dates, rows, strict=True)
    )
    return HistoricalReturnScenarioSet(
        model_id="historical-simulation-v1",
        fitted_model_id=SHA_1,
        child_calculation_id=SHA_2,
        return_snapshot_id=SHA_3,
        ordered_risk_factor_ids=factors,
        scenarios=scenarios,
        evaluation_method=EvaluationMethod.EMPIRICAL_HISTORICAL,
        horizon=Horizon.ONE_US_SESSION,
        evaluation_algorithm_id=EMPIRICAL_HISTORICAL_ENUMERATION_ID,
        unchanged_row_policy_id=UNCHANGED_ROW_POLICY_ID,
        equal_weight_policy_id=EQUAL_WEIGHT_POLICY_ID,
        scenario_id_policy_id=HISTORICAL_SCENARIO_ID_POLICY_ID,
        observed_scenario_count=2,
        scenario_set_id=SHA_4,
    )


def test_every_observed_row_uses_shared_retail_valuation_and_preserves_lineage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    shared = retail_module.value_retail_scenario

    def spy(origin: object, vector: object) -> object:
        result = shared(origin, vector)
        calls.append(result.scenario_id)
        return result

    monkeypatch.setattr(retail_module, "value_retail_scenario", spy)
    market = _market_scenarios()
    result = value_historical_scenarios(market_scenarios=market, origin=_origin())

    assert calls == [row.scenario_id for row in market.scenarios]
    assert tuple(row.source_date for row in result.scenarios) == tuple(
        row.source_date for row in market.scenarios
    )
    assert tuple(row.scenario_weight for row in result.scenarios) == (0.5, 0.5)
    assert result.market_scenario_set_id == SHA_4
    assert result.return_snapshot_id == SHA_3
    assert result.valuation_origin_id == SHA_1
    assert result.portfolio_snapshot_id == SHA_3
    assert result.market_snapshot_id == SHA_2
    assert result.ordered_group_ids == (UNKNOWN_GROUP_ID, UNKNOWN_GROUP_ID)
    first = result.scenarios[0]
    assert [row.signed_pnl for row in first.holdings] == pytest.approx(
        [0.1, -0.1], rel=0.0, abs=2e-16
    )
    assert first.portfolio_loss == -first.signed_portfolio_pnl
    assert first.holding_pnl_sum == math.fsum(row.signed_pnl for row in first.holdings)
    assert (
        abs(first.holding_pnl_sum - first.signed_portfolio_pnl)
        <= first.pnl_reconciliation_tolerance
    )


def test_explicit_group_alignment_is_retained_and_factor_mismatch_fails_closed() -> None:
    result = value_historical_scenarios(
        market_scenarios=_market_scenarios(),
        origin=_origin(),
        ordered_group_ids=("CORE", "HEDGE"),
    )
    assert result.ordered_group_ids == ("CORE", "HEDGE")
    assert tuple(row.group_id for row in result.scenarios[0].holdings) == (
        "CORE",
        "HEDGE",
    )

    with pytest.raises(HistoricalValuationError, match="SCENARIO_FACTOR_ORDER_MISMATCH"):
        value_historical_scenarios(
            market_scenarios=_market_scenarios(factors=("risk-b", "risk-a")),
            origin=_origin(),
        )
