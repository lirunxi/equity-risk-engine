"""M3-006 valuation-owned normal-MC adapter evidence."""

from __future__ import annotations

import math
from decimal import Decimal
from types import SimpleNamespace
from typing import cast

import pytest

import equity_risk_engine.valuation.retail as retail_module
from equity_risk_engine.data.snapshots import RetailPortfolioSnapshot
from equity_risk_engine.risk.covariance import CholeskyStatus
from equity_risk_engine.simulation.normal_mc import (
    NormalMCMarketScenario,
    NormalMCMarketScenarioSet,
    NormalMCStreamPlan,
)
from equity_risk_engine.valuation.normal_mc import (
    NormalMCValuationError,
    value_normal_mc_scenarios,
)
from equity_risk_engine.valuation.retail import (
    RetailScenarioHoldingValue,
    RetailValuationOrigin,
    RetailValuationOriginHolding,
)

SHA_1 = "sha256-" + "1" * 64
SHA_2 = "sha256-" + "2" * 64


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
            ("a", Decimal("0.1"), Decimal("0.1666666666666666666666666667")),
            ("b", Decimal("0.2"), Decimal("0.3333333333333333333333333333")),
            ("c", Decimal("0.3"), Decimal("0.5")),
        )
    )
    origin = object.__new__(RetailValuationOrigin)
    object.__setattr__(origin, "holdings", holdings)
    object.__setattr__(origin, "current_value", Decimal("0.6"))
    object.__setattr__(origin, "valuation_origin_id", SHA_1)
    object.__setattr__(
        origin,
        "portfolio_snapshot",
        cast(RetailPortfolioSnapshot, SimpleNamespace(portfolio_snapshot_id=SHA_2)),
    )
    return origin


def _market_scenarios(
    *,
    factors: tuple[str, ...] = ("risk-a", "risk-b", "risk-c"),
    rows: tuple[tuple[float, ...], ...] = (
        (math.log(2.0), math.log(0.5), math.log(1.1)),
        (0.0, 0.0, 0.0),
    ),
) -> NormalMCMarketScenarioSet:
    scenarios = tuple(
        NormalMCMarketScenario(
            scenario_id=f"rep-0000/scenario-{index:08d}",
            replication_index=0,
            within_replication_index=index,
            pooled_weight=0.5,
            replication_weight=0.5,
            ordered_log_returns=row,
        )
        for index, row in enumerate(rows)
    )
    plan = cast(
        NormalMCStreamPlan,
        SimpleNamespace(
            total_scenario_count=len(scenarios),
            stream_plan_id=SHA_1,
        ),
    )
    return NormalMCMarketScenarioSet(
        stream_plan=plan,
        ordered_risk_factor_ids=factors,
        cholesky_factor=((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
        cholesky_status=CholeskyStatus.SUCCEEDED,
        transform_expression="R=Z@cholesky(C).T",
        transform_algorithm_id="NUMPY_STANDARD_NORMAL_FLOAT64_SCENARIO_MAJOR_V1",
        replication_evidence=(),
        scenarios=scenarios,
        scenario_set_id=SHA_2,
    )


def test_every_row_uses_shared_retail_valuation_and_retains_signed_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    shared = retail_module.value_retail_scenario

    def spy(origin: object, vector: object) -> object:
        result = shared(origin, vector)
        calls.append(result.scenario_id)
        return result

    monkeypatch.setattr(retail_module, "value_retail_scenario", spy)
    result = value_normal_mc_scenarios(
        market_scenarios=_market_scenarios(),
        origin=_origin(),
    )

    assert calls == [
        "rep-0000/scenario-00000000",
        "rep-0000/scenario-00000001",
    ]
    first = result.scenarios[0]
    assert first.portfolio_loss == -first.signed_portfolio_pnl
    assert tuple(row.security_id for row in first.holdings) == (
        "risk-a",
        "risk-b",
        "risk-c",
    )
    assert first.holding_pnl_sum == math.fsum(row.signed_pnl for row in first.holdings)
    assert (
        abs(first.holding_pnl_sum - first.signed_portfolio_pnl)
        <= first.pnl_reconciliation_tolerance
    )
    assert first.pnl_reconciliation_tolerance > 0.0
    assert result.gross_market_exposure == 0.6
    assert result.valuation_origin_id == SHA_1
    assert result.portfolio_snapshot_id == SHA_2


def test_valid_cancellation_roundoff_is_reconciled_without_altering_values() -> None:
    result = value_normal_mc_scenarios(
        market_scenarios=_market_scenarios(),
        origin=_origin(),
    )
    row = result.scenarios[0]
    assert [holding.signed_pnl for holding in row.holdings] == pytest.approx(
        [0.1, -0.1, 0.03],
        rel=0.0,
        abs=2e-16,
    )
    assert row.holding_pnl_sum == math.fsum(holding.signed_pnl for holding in row.holdings)
    assert row.signed_portfolio_pnl != 0.0
    assert abs(row.holding_pnl_sum - row.signed_portfolio_pnl) <= (row.pnl_reconciliation_tolerance)


def test_factor_order_and_overflow_fail_with_typed_codes() -> None:
    with pytest.raises(NormalMCValuationError, match="SCENARIO_FACTOR_ORDER_MISMATCH"):
        value_normal_mc_scenarios(
            market_scenarios=_market_scenarios(factors=("risk-b", "risk-a", "risk-c")),
            origin=_origin(),
        )

    with pytest.raises(NormalMCValuationError) as captured:
        value_normal_mc_scenarios(
            market_scenarios=_market_scenarios(rows=((1000.0, 0.0, 0.0),)),
            origin=_origin(),
        )
    assert str(captured.value.code) == "SCENARIO_PRICE_RELATIVE_INVALID"


def test_material_holding_pnl_mismatch_fails_reconciliation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def inconsistent(origin: object, vector: object) -> object:
        del origin
        scenario_id = cast(SimpleNamespace, vector).scenario_id
        return SimpleNamespace(
            scenario_id=scenario_id,
            scenario_vector_id=SHA_1,
            scenario_valuation_id=SHA_2,
            scenario_pnl=10.0,
            scenario_loss=-10.0,
            holdings=(
                RetailScenarioHoldingValue(
                    security_id="risk-a",
                    allocation_amount=Decimal("0.1"),
                    cumulative_log_return=0.0,
                    price_relative=1.0,
                    scenario_value=0.1,
                    scenario_pnl=0.0,
                ),
                RetailScenarioHoldingValue(
                    security_id="risk-b",
                    allocation_amount=Decimal("0.2"),
                    cumulative_log_return=0.0,
                    price_relative=1.0,
                    scenario_value=0.2,
                    scenario_pnl=0.0,
                ),
                RetailScenarioHoldingValue(
                    security_id="risk-c",
                    allocation_amount=Decimal("0.3"),
                    cumulative_log_return=0.0,
                    price_relative=1.0,
                    scenario_value=0.3,
                    scenario_pnl=0.0,
                ),
            ),
        )

    monkeypatch.setattr(retail_module, "value_retail_scenario", inconsistent)
    with pytest.raises(
        NormalMCValuationError,
        match="NORMAL_MC_VALUATION_RECONCILIATION_FAILED",
    ):
        value_normal_mc_scenarios(
            market_scenarios=_market_scenarios(),
            origin=_origin(),
        )
