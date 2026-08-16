"""Shared-retail-valuation adapter for observed Historical Simulation rows."""

from __future__ import annotations

import math
import re
import sys
from dataclasses import dataclass
from datetime import date

import equity_risk_engine.valuation.retail as retail_valuation
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.models.contracts import EvaluationMethod, Horizon
from equity_risk_engine.simulation.historical import (
    HistoricalReturnScenarioSet,
    HistoricalV2ScenarioSet,
)
from equity_risk_engine.valuation.analytical import UNKNOWN_GROUP_ID
from equity_risk_engine.valuation.retail import (
    RetailScenarioVector,
    RetailValuationError,
    RetailValuationOrigin,
)

_SHA256_ID = re.compile(r"^sha256-[0-9a-f]{64}$")
_MODEL_ID = re.compile(r"^model-sha256-[0-9a-f]{64}$")
_FITTED_MODEL_ID = re.compile(r"^fitted-model-sha256-[0-9a-f]{64}$")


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


@dataclass(frozen=True, slots=True)
class HistoricalV2ValuedScenario:
    """One semantic-v2 model vector valued once through the retail boundary."""

    scenario_id: str
    enumeration_index: int
    ordered_source_sessions: tuple[date, ...]
    ordered_source_schedule_indices: tuple[int, ...]
    ordered_source_row_ids: tuple[str, ...]
    scenario_weight: float
    scenario_vector_id: str
    valuation_vector_id: str
    scenario_valuation_id: str
    initial_value: float
    scenario_value: float
    signed_portfolio_pnl: float
    portfolio_loss: float
    holdings: tuple[HistoricalValuedHolding, ...]
    holding_pnl_sum: float
    holding_pnl_absolute_scale: float
    pnl_reconciliation_tolerance: float

    def __post_init__(self) -> None:
        count = len(self.ordered_source_sessions)
        expected_id = (
            (
                f"historical/date-{self.ordered_source_sessions[0].isoformat()}"
                if count == 1
                else (
                    f"direct-hs-10d-{self.ordered_source_sessions[0].isoformat()}--"
                    f"{self.ordered_source_sessions[-1].isoformat()}"
                )
            )
            if count in {1, 10}
            else None
        )
        values = (
            self.scenario_weight,
            self.initial_value,
            self.scenario_value,
            self.signed_portfolio_pnl,
            self.portfolio_loss,
            self.holding_pnl_sum,
            self.holding_pnl_absolute_scale,
            self.pnl_reconciliation_tolerance,
        )
        if (
            type(self.enumeration_index) is not int
            or self.enumeration_index < 0
            or type(self.ordered_source_sessions) is not tuple
            or count not in {1, 10}
            or any(type(item) is not date for item in self.ordered_source_sessions)
            or type(self.ordered_source_schedule_indices) is not tuple
            or len(self.ordered_source_schedule_indices) != count
            or any(
                type(item) is not int or item < 0 for item in self.ordered_source_schedule_indices
            )
            or type(self.ordered_source_row_ids) is not tuple
            or len(self.ordered_source_row_ids) != count
            or any(_SHA256_ID.fullmatch(item) is None for item in self.ordered_source_row_ids)
            or (
                count == 10
                and self.ordered_source_schedule_indices
                != tuple(
                    range(
                        self.ordered_source_schedule_indices[0],
                        self.ordered_source_schedule_indices[0] + 10,
                    )
                )
            )
            or any(type(value) is not float or not math.isfinite(value) for value in values)
            or self.scenario_weight <= 0.0
            or self.initial_value <= 0.0
            or self.scenario_value < 0.0
            or self.scenario_value - self.initial_value != self.signed_portfolio_pnl
            or self.portfolio_loss != -self.signed_portfolio_pnl
            or type(self.holdings) is not tuple
            or not self.holdings
            or any(type(row) is not HistoricalValuedHolding for row in self.holdings)
            or self.holding_pnl_sum != math.fsum(row.signed_pnl for row in self.holdings)
            or self.holding_pnl_absolute_scale
            != math.fsum(abs(row.signed_pnl) for row in self.holdings)
            or abs(self.holding_pnl_sum - self.signed_portfolio_pnl)
            > self.pnl_reconciliation_tolerance
            or _SHA256_ID.fullmatch(self.scenario_vector_id) is None
            or _SHA256_ID.fullmatch(self.valuation_vector_id) is None
            or _SHA256_ID.fullmatch(self.scenario_valuation_id) is None
            or self.scenario_id != expected_id
        ):
            raise _error("HISTORICAL_VALUATION_RECONCILIATION_FAILED", "valued_scenario")

    @property
    def source_start_session(self) -> date:
        return self.ordered_source_sessions[0]

    @property
    def source_end_session(self) -> date:
        return self.ordered_source_sessions[-1]

    @property
    def source_start_schedule_index(self) -> int:
        return self.ordered_source_schedule_indices[0]

    @property
    def source_end_schedule_index(self) -> int:
        return self.ordered_source_schedule_indices[-1]

    def canonical_payload(self) -> dict[str, object]:
        return {
            "enumeration_index": self.enumeration_index,
            "holding_pnl_absolute_scale": self.holding_pnl_absolute_scale,
            "holding_pnl_sum": self.holding_pnl_sum,
            "holdings": [row.canonical_payload() for row in self.holdings],
            "initial_value": self.initial_value,
            "ordered_source_row_ids": list(self.ordered_source_row_ids),
            "ordered_source_schedule_indices": list(self.ordered_source_schedule_indices),
            "ordered_source_sessions": list(self.ordered_source_sessions),
            "pnl_reconciliation_tolerance": self.pnl_reconciliation_tolerance,
            "portfolio_loss": self.portfolio_loss,
            "scenario_id": self.scenario_id,
            "scenario_value": self.scenario_value,
            "scenario_valuation_id": self.scenario_valuation_id,
            "scenario_vector_id": self.scenario_vector_id,
            "scenario_weight": self.scenario_weight,
            "signed_portfolio_pnl": self.signed_portfolio_pnl,
            "valuation_vector_id": self.valuation_vector_id,
        }


@dataclass(frozen=True, slots=True)
class HistoricalV2ValuedScenarioSet:
    """Distinct v2 valuation state retaining model and retail vector identities."""

    market_scenario_set_id: str
    model_id: str
    fitted_model_id: str
    return_snapshot_id: str
    valuation_origin_id: str
    portfolio_snapshot_id: str
    market_snapshot_id: str
    evaluation_method: EvaluationMethod
    horizon: Horizon
    ordered_risk_factor_ids: tuple[str, ...]
    ordered_group_ids: tuple[str, ...]
    current_portfolio_value: float
    gross_market_exposure: float
    scenarios: tuple[HistoricalV2ValuedScenario, ...]
    valued_scenario_set_id: str

    def __post_init__(self) -> None:
        expected_horizon = (
            Horizon.TEN_US_SESSIONS
            if self.evaluation_method is EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL
            else Horizon.ONE_US_SESSION
        )
        scenario_count = len(self.scenarios) if type(self.scenarios) is tuple else 0
        source_count = 10 if expected_horizon is Horizon.TEN_US_SESSIONS else 1
        if (
            type(self.evaluation_method) is not EvaluationMethod
            or self.evaluation_method
            not in {
                EvaluationMethod.EMPIRICAL_HISTORICAL,
                EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
            }
            or self.horizon is not expected_horizon
            or type(self.current_portfolio_value) is not float
            or not math.isfinite(self.current_portfolio_value)
            or self.current_portfolio_value <= 0.0
            or type(self.gross_market_exposure) is not float
            or not math.isfinite(self.gross_market_exposure)
            or self.gross_market_exposure < 0.0
            or type(self.scenarios) is not tuple
            or not self.scenarios
            or any(type(row) is not HistoricalV2ValuedScenario for row in self.scenarios)
            or (expected_horizon is Horizon.TEN_US_SESSIONS and scenario_count != 1241)
            or (expected_horizon is Horizon.ONE_US_SESSION and not 750 <= scenario_count <= 1250)
            or tuple(row.enumeration_index for row in self.scenarios)
            != tuple(range(len(self.scenarios)))
            or len({row.scenario_id for row in self.scenarios}) != len(self.scenarios)
            or len({row.scenario_vector_id for row in self.scenarios}) != len(self.scenarios)
            or len({row.valuation_vector_id for row in self.scenarios}) != len(self.scenarios)
            or len({row.scenario_valuation_id for row in self.scenarios}) != len(self.scenarios)
            or any(
                len(row.ordered_source_sessions) != source_count
                or row.scenario_weight != 1.0 / len(self.scenarios)
                or row.initial_value != self.current_portfolio_value
                or tuple(item.security_id for item in row.holdings) != self.ordered_risk_factor_ids
                or tuple(item.group_id for item in row.holdings) != self.ordered_group_ids
                for row in self.scenarios
            )
            or any(
                right.source_start_schedule_index <= left.source_start_schedule_index
                or (
                    source_count == 10
                    and (
                        right.source_start_schedule_index != left.source_start_schedule_index + 1
                        or right.ordered_source_sessions[:-1] != left.ordered_source_sessions[1:]
                        or right.ordered_source_row_ids[:-1] != left.ordered_source_row_ids[1:]
                    )
                )
                for left, right in zip(self.scenarios, self.scenarios[1:], strict=False)
            )
            or abs(math.fsum(row.scenario_weight for row in self.scenarios) - 1.0) > 1e-12
            or _SHA256_ID.fullmatch(self.market_scenario_set_id) is None
            or _MODEL_ID.fullmatch(self.model_id) is None
            or _FITTED_MODEL_ID.fullmatch(self.fitted_model_id) is None
            or any(
                _SHA256_ID.fullmatch(value) is None
                for value in (
                    self.return_snapshot_id,
                    self.valuation_origin_id,
                    self.portfolio_snapshot_id,
                    self.market_snapshot_id,
                    self.valued_scenario_set_id,
                )
            )
        ):
            raise _error("HISTORICAL_VALUATION_RECONCILIATION_FAILED", "valued_scenario_set")
        expected_id = canonical_sha256_id(
            {
                "market_scenario_set_id": self.market_scenario_set_id,
                "portfolio_snapshot_id": self.portfolio_snapshot_id,
                "scenario_valuation_ids": [row.scenario_valuation_id for row in self.scenarios],
                "valuation_origin_id": self.valuation_origin_id,
            }
        )
        if self.valued_scenario_set_id != expected_id:
            raise _error("HISTORICAL_VALUATION_RECONCILIATION_FAILED", "valued_scenario_set_id")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "current_portfolio_value": self.current_portfolio_value,
            "evaluation_method": self.evaluation_method.value,
            "fitted_model_id": self.fitted_model_id,
            "gross_market_exposure": self.gross_market_exposure,
            "horizon": self.horizon.value,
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


def value_historical_v2_scenarios(
    *,
    market_scenarios: object,
    origin: object,
    ordered_group_ids: object = None,
) -> HistoricalV2ValuedScenarioSet:
    """Value semantic-v2 1D or direct-10D terminal vectors exactly once."""

    if type(market_scenarios) is not HistoricalV2ScenarioSet:
        raise _error("HISTORICAL_VALUATION_INPUT_INVALID", "market_scenarios")
    if type(origin) is not RetailValuationOrigin:
        raise _error("HISTORICAL_VALUATION_INPUT_INVALID", "origin")
    market = market_scenarios
    ordered_security_ids = tuple(row.security_id for row in origin.holdings)
    if market.ordered_risk_factor_ids != ordered_security_ids:
        raise _error("SCENARIO_FACTOR_ORDER_MISMATCH", "ordered_risk_factor_ids")
    groups = _groups(ordered_group_ids, count=len(ordered_security_ids))
    try:
        current_value = float(origin.current_value)
        gross_exposure = math.fsum(abs(float(row.allocation_amount)) for row in origin.holdings)
    except (TypeError, ValueError, OverflowError):
        raise _error("VALUATION_NUMERICAL_INVALID", "origin") from None
    if (
        not math.isfinite(current_value)
        or current_value <= 0.0
        or not math.isfinite(gross_exposure)
        or gross_exposure < 0.0
    ):
        raise _error("VALUATION_NUMERICAL_INVALID", "origin")
    horizon_sessions = 10 if market.horizon is Horizon.TEN_US_SESSIONS else 1
    output: list[HistoricalV2ValuedScenario] = []
    for enumeration_index, market_row in enumerate(market.scenarios):
        identity = market_row.vector_identity
        source_rows = market._observed_rows[
            enumeration_index : enumeration_index + horizon_sessions
        ]
        try:
            vector = RetailScenarioVector(
                scenario_id=identity.scenario_id,
                horizon_sessions=horizon_sessions,
                ordered_security_ids=ordered_security_ids,
                cumulative_log_returns=identity.ordered_joint_log_returns,
            )
            valuation = retail_valuation.value_retail_scenario(origin, vector)
        except RetailValuationError as exc:
            raise HistoricalValuationError(exc.code, field=exc.field) from None
        holdings = tuple(
            HistoricalValuedHolding(
                security_id=row.security_id,
                group_id=group,
                signed_pnl=row.scenario_pnl,
            )
            for row, group in zip(valuation.holdings, groups, strict=True)
        )
        holding_sum = math.fsum(row.signed_pnl for row in holdings)
        absolute_scale = math.fsum(abs(row.signed_pnl) for row in holdings)
        tolerance = (
            256.0
            * sys.float_info.epsilon
            * max(
                1.0,
                abs(valuation.initial_value),
                abs(valuation.scenario_value),
                abs(holding_sum),
                abs(valuation.scenario_pnl),
                absolute_scale,
            )
        )
        if (
            valuation.scenario_id != identity.scenario_id
            or valuation.scenario_loss != -valuation.scenario_pnl
            or tuple(row.security_id for row in valuation.holdings) != ordered_security_ids
            or abs(holding_sum - valuation.scenario_pnl) > tolerance
        ):
            raise _error("HISTORICAL_VALUATION_RECONCILIATION_FAILED", "valuation")
        output.append(
            HistoricalV2ValuedScenario(
                scenario_id=identity.scenario_id,
                enumeration_index=identity.enumeration_index,
                ordered_source_sessions=identity.ordered_source_session_ids,
                ordered_source_schedule_indices=tuple(
                    row.source_schedule_index for row in source_rows
                ),
                ordered_source_row_ids=identity.ordered_source_row_ids,
                scenario_weight=market_row.weight,
                scenario_vector_id=identity.scenario_vector_id,
                valuation_vector_id=valuation.scenario_vector_id,
                scenario_valuation_id=valuation.scenario_valuation_id,
                initial_value=valuation.initial_value,
                scenario_value=valuation.scenario_value,
                signed_portfolio_pnl=valuation.scenario_pnl,
                portfolio_loss=valuation.scenario_loss,
                holdings=holdings,
                holding_pnl_sum=holding_sum,
                holding_pnl_absolute_scale=absolute_scale,
                pnl_reconciliation_tolerance=tolerance,
            )
        )
    identity_payload = {
        "market_scenario_set_id": market.scenario_set_id,
        "portfolio_snapshot_id": origin.portfolio_snapshot.portfolio_snapshot_id,
        "scenario_valuation_ids": [row.scenario_valuation_id for row in output],
        "valuation_origin_id": origin.valuation_origin_id,
    }
    return HistoricalV2ValuedScenarioSet(
        market_scenario_set_id=market.scenario_set_id,
        model_id=market.model_id,
        fitted_model_id=market.fitted_model_id,
        return_snapshot_id=market.return_snapshot_id,
        valuation_origin_id=origin.valuation_origin_id,
        portfolio_snapshot_id=origin.portfolio_snapshot.portfolio_snapshot_id,
        market_snapshot_id=origin.market_snapshot_id,
        evaluation_method=market.evaluation_method,
        horizon=market.horizon,
        ordered_risk_factor_ids=ordered_security_ids,
        ordered_group_ids=groups,
        current_portfolio_value=current_value,
        gross_market_exposure=gross_exposure,
        scenarios=tuple(output),
        valued_scenario_set_id=canonical_sha256_id(identity_payload),
    )


__all__ = [
    "HistoricalValuationError",
    "HistoricalValuedHolding",
    "HistoricalValuedScenario",
    "HistoricalValuedScenarioSet",
    "HistoricalV2ValuedScenario",
    "HistoricalV2ValuedScenarioSet",
    "value_historical_scenarios",
    "value_historical_v2_scenarios",
]
