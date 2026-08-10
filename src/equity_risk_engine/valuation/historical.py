"""Shared-retail-valuation adapter for observed Historical Simulation rows."""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from datetime import date

import equity_risk_engine.valuation.retail as retail_valuation
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.simulation.historical import HistoricalReturnScenarioSet
from equity_risk_engine.valuation.analytical import UNKNOWN_GROUP_ID
from equity_risk_engine.valuation.retail import (
    RetailScenarioVector,
    RetailValuationError,
    RetailValuationOrigin,
)


class HistoricalValuationError(ValueError):
    """Stable fail-closed error at the return-scenario/valuation boundary."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> HistoricalValuationError:
    return HistoricalValuationError(FailureCode(code), field=field)


def _groups(value: object, *, count: int) -> tuple[str, ...]:
    if value is None:
        return (UNKNOWN_GROUP_ID,) * count
    if type(value) is not tuple or len(value) != count:
        raise _error("HISTORICAL_VALUATION_GROUP_INVALID", "ordered_group_ids")
    try:
        return tuple(normalize_identifier(row) for row in value)
    except ValueError:
        raise _error("HISTORICAL_VALUATION_GROUP_INVALID", "ordered_group_ids") from None


@dataclass(frozen=True, slots=True)
class HistoricalValuedHolding:
    """One position's signed gain-positive P&L and aligned classification."""

    security_id: str
    group_id: str
    signed_pnl: float

    def canonical_payload(self) -> dict[str, object]:
        return {
            "group_id": self.group_id,
            "security_id": self.security_id,
            "signed_pnl": self.signed_pnl,
        }


@dataclass(frozen=True, slots=True)
class HistoricalValuedScenario:
    """One observed market row valued by the existing retail scenario function."""

    scenario_id: str
    source_date: date
    scenario_weight: float
    scenario_vector_id: str
    scenario_valuation_id: str
    initial_value: float
    scenario_value: float
    signed_portfolio_pnl: float
    portfolio_loss: float
    holdings: tuple[HistoricalValuedHolding, ...]
    holding_pnl_sum: float
    holding_pnl_absolute_scale: float
    pnl_reconciliation_tolerance: float

    def canonical_payload(self) -> dict[str, object]:
        return {
            "holding_pnl_absolute_scale": self.holding_pnl_absolute_scale,
            "holding_pnl_sum": self.holding_pnl_sum,
            "holdings": [row.canonical_payload() for row in self.holdings],
            "initial_value": self.initial_value,
            "pnl_reconciliation_tolerance": self.pnl_reconciliation_tolerance,
            "portfolio_loss": self.portfolio_loss,
            "scenario_id": self.scenario_id,
            "scenario_value": self.scenario_value,
            "scenario_valuation_id": self.scenario_valuation_id,
            "scenario_vector_id": self.scenario_vector_id,
            "scenario_weight": self.scenario_weight,
            "signed_portfolio_pnl": self.signed_portfolio_pnl,
            "source_date": self.source_date,
        }


@dataclass(frozen=True, slots=True)
class HistoricalValuedScenarioSet:
    """Valuation-owned P&L rows with exact model, origin, and snapshot lineage."""

    market_scenario_set_id: str
    model_id: str
    fitted_model_id: str
    return_snapshot_id: str
    valuation_origin_id: str
    portfolio_snapshot_id: str
    market_snapshot_id: str
    ordered_risk_factor_ids: tuple[str, ...]
    ordered_group_ids: tuple[str, ...]
    current_portfolio_value: float
    gross_market_exposure: float
    scenarios: tuple[HistoricalValuedScenario, ...]
    valued_scenario_set_id: str

    def canonical_payload(self) -> dict[str, object]:
        return {
            "current_portfolio_value": self.current_portfolio_value,
            "fitted_model_id": self.fitted_model_id,
            "gross_market_exposure": self.gross_market_exposure,
            "market_scenario_set_id": self.market_scenario_set_id,
            "market_snapshot_id": self.market_snapshot_id,
            "model_id": self.model_id,
            "ordered_group_ids": list(self.ordered_group_ids),
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "portfolio_snapshot_id": self.portfolio_snapshot_id,
            "return_snapshot_id": self.return_snapshot_id,
            "scenario_count": len(self.scenarios),
            "scenarios": [row.canonical_payload() for row in self.scenarios],
            "valuation_origin_id": self.valuation_origin_id,
            "valued_scenario_set_id": self.valued_scenario_set_id,
        }


def value_historical_scenarios(
    *,
    market_scenarios: object,
    origin: object,
    ordered_group_ids: object = None,
) -> HistoricalValuedScenarioSet:
    """Value every unchanged row exclusively through ``value_retail_scenario``."""

    if type(market_scenarios) is not HistoricalReturnScenarioSet:
        raise _error("HISTORICAL_VALUATION_INPUT_INVALID", "market_scenarios")
    if type(origin) is not RetailValuationOrigin:
        raise _error("HISTORICAL_VALUATION_INPUT_INVALID", "origin")
    ordered_security_ids = tuple(row.security_id for row in origin.holdings)
    if market_scenarios.ordered_risk_factor_ids != ordered_security_ids:
        raise _error("SCENARIO_FACTOR_ORDER_MISMATCH", "ordered_risk_factor_ids")
    groups = _groups(ordered_group_ids, count=len(ordered_security_ids))
    try:
        current_value = float(origin.current_value)
        gross_market_exposure = math.fsum(
            abs(float(row.allocation_amount)) for row in origin.holdings
        )
    except (TypeError, ValueError, OverflowError):
        raise _error("VALUATION_NUMERICAL_INVALID", "origin") from None
    if (
        not math.isfinite(current_value)
        or current_value <= 0.0
        or not math.isfinite(gross_market_exposure)
        or gross_market_exposure < 0.0
    ):
        raise _error("VALUATION_NUMERICAL_INVALID", "origin")

    valued_rows: list[HistoricalValuedScenario] = []
    for market_row in market_scenarios.scenarios:
        try:
            vector = RetailScenarioVector(
                scenario_id=market_row.scenario_id,
                horizon_sessions=1,
                ordered_security_ids=ordered_security_ids,
                cumulative_log_returns=market_row.ordered_log_returns,
            )
            valuation = retail_valuation.value_retail_scenario(origin, vector)
        except RetailValuationError as exc:
            raise HistoricalValuationError(exc.code, field=exc.field) from None
        holding_rows = tuple(
            HistoricalValuedHolding(
                security_id=row.security_id,
                group_id=group_id,
                signed_pnl=row.scenario_pnl,
            )
            for row, group_id in zip(valuation.holdings, groups, strict=True)
        )
        try:
            holding_pnl_sum = math.fsum(row.signed_pnl for row in holding_rows)
            holding_absolute_scale = math.fsum(abs(row.signed_pnl) for row in holding_rows)
        except (OverflowError, ValueError):
            raise _error(
                "HISTORICAL_VALUATION_RECONCILIATION_FAILED",
                "holding_pnl",
            ) from None
        tolerance = (
            256.0
            * sys.float_info.epsilon
            * max(
                1.0,
                abs(holding_pnl_sum),
                abs(valuation.scenario_pnl),
                holding_absolute_scale,
            )
        )
        if (
            tuple(row.security_id for row in holding_rows) != ordered_security_ids
            or tuple(row.group_id for row in holding_rows) != groups
            or not all(
                math.isfinite(value)
                for value in (
                    valuation.initial_value,
                    valuation.scenario_value,
                    valuation.scenario_pnl,
                    valuation.scenario_loss,
                    holding_pnl_sum,
                    holding_absolute_scale,
                    tolerance,
                )
            )
            or any(not math.isfinite(row.signed_pnl) for row in holding_rows)
            or valuation.scenario_loss != -valuation.scenario_pnl
            or abs(holding_pnl_sum - valuation.scenario_pnl) > tolerance
        ):
            raise _error("HISTORICAL_VALUATION_RECONCILIATION_FAILED", "valuation")
        valued_rows.append(
            HistoricalValuedScenario(
                scenario_id=market_row.scenario_id,
                source_date=market_row.source_date,
                scenario_weight=market_row.scenario_weight,
                scenario_vector_id=valuation.scenario_vector_id,
                scenario_valuation_id=valuation.scenario_valuation_id,
                initial_value=valuation.initial_value,
                scenario_value=valuation.scenario_value,
                signed_portfolio_pnl=valuation.scenario_pnl,
                portfolio_loss=valuation.scenario_loss,
                holdings=holding_rows,
                holding_pnl_sum=holding_pnl_sum,
                holding_pnl_absolute_scale=holding_absolute_scale,
                pnl_reconciliation_tolerance=tolerance,
            )
        )

    if (
        len(valued_rows) != market_scenarios.observed_scenario_count
        or tuple(row.scenario_id for row in valued_rows)
        != tuple(row.scenario_id for row in market_scenarios.scenarios)
        or tuple(row.source_date for row in valued_rows)
        != tuple(row.source_date for row in market_scenarios.scenarios)
        or any(
            valued.scenario_weight != market.scenario_weight
            for valued, market in zip(valued_rows, market_scenarios.scenarios, strict=True)
        )
    ):
        raise _error("HISTORICAL_VALUATION_RECONCILIATION_FAILED", "scenario_order")
    identity_payload = {
        "market_scenario_set_id": market_scenarios.scenario_set_id,
        "portfolio_snapshot_id": origin.portfolio_snapshot.portfolio_snapshot_id,
        "scenario_valuation_ids": [row.scenario_valuation_id for row in valued_rows],
        "valuation_origin_id": origin.valuation_origin_id,
    }
    return HistoricalValuedScenarioSet(
        market_scenario_set_id=market_scenarios.scenario_set_id,
        model_id=market_scenarios.model_id,
        fitted_model_id=market_scenarios.fitted_model_id,
        return_snapshot_id=market_scenarios.return_snapshot_id,
        valuation_origin_id=origin.valuation_origin_id,
        portfolio_snapshot_id=origin.portfolio_snapshot.portfolio_snapshot_id,
        market_snapshot_id=origin.market_snapshot_id,
        ordered_risk_factor_ids=ordered_security_ids,
        ordered_group_ids=groups,
        current_portfolio_value=current_value,
        gross_market_exposure=gross_market_exposure,
        scenarios=tuple(valued_rows),
        valued_scenario_set_id=canonical_sha256_id(identity_payload),
    )


__all__ = [
    "HistoricalValuationError",
    "HistoricalValuedHolding",
    "HistoricalValuedScenario",
    "HistoricalValuedScenarioSet",
    "value_historical_scenarios",
]
