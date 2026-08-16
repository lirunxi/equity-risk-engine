"""Frozen-allocation valuation adapter for deterministic FHS scenarios."""

from __future__ import annotations

import math
import re
import sys
from dataclasses import dataclass
from datetime import date

import equity_risk_engine.valuation.retail as retail_valuation
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.vocabulary import FailureCode, FindingCode
from equity_risk_engine.models.contracts import EvaluationMethod, Horizon
from equity_risk_engine.simulation.filtered_historical import (
    FhsOneSessionScenarioSet,
    FhsTenSessionScenarioSet,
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


class FilteredHistoricalValuationError(ValueError):
    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> FilteredHistoricalValuationError:
    return FilteredHistoricalValuationError(FailureCode(code), field=field)


def _groups(value: object, *, count: int) -> tuple[str, ...]:
    if value is None:
        return (UNKNOWN_GROUP_ID,) * count
    if type(value) is not tuple or len(value) != count:
        raise _error("FHS_VALUATION_GROUP_INVALID", "ordered_group_ids")
    try:
        return tuple(normalize_identifier(row) for row in value)
    except ValueError:
        raise _error("FHS_VALUATION_GROUP_INVALID", "ordered_group_ids") from None


@dataclass(frozen=True, slots=True)
class FhsValuedHolding:
    security_id: str
    group_id: str
    signed_pnl: float

    def __post_init__(self) -> None:
        try:
            normalize_identifier(self.security_id)
            normalize_identifier(self.group_id)
        except ValueError:
            raise _error("FHS_VALUATION_LINEAGE_INVALID", "holding") from None
        if type(self.signed_pnl) is not float or not math.isfinite(self.signed_pnl):
            raise _error("FHS_VALUATION_NUMERICAL_INVALID", "signed_pnl")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "group_id": self.group_id,
            "security_id": self.security_id,
            "signed_pnl": self.signed_pnl,
        }


@dataclass(frozen=True, slots=True)
class FhsValuedScenario:
    scenario_id: str
    source_session: date
    source_schedule_index: int
    source_row_id: str
    ordered_source_sessions: tuple[date, ...]
    ordered_source_schedule_indices: tuple[int, ...]
    ordered_source_row_ids: tuple[str, ...]
    enumeration_index: int
    scenario_weight: float
    scenario_vector_id: str
    valuation_vector_id: str
    scenario_valuation_id: str
    initial_value: float
    scenario_value: float
    signed_portfolio_pnl: float
    portfolio_loss: float
    holdings: tuple[FhsValuedHolding, ...]
    holding_pnl_sum: float
    holding_pnl_absolute_scale: float
    pnl_reconciliation_tolerance: float

    def __post_init__(self) -> None:
        numeric = (
            self.scenario_weight,
            self.initial_value,
            self.scenario_value,
            self.signed_portfolio_pnl,
            self.portfolio_loss,
            self.holding_pnl_sum,
            self.holding_pnl_absolute_scale,
            self.pnl_reconciliation_tolerance,
        )
        source_count = len(self.ordered_source_sessions)
        expected_scenario_id = (
            (
                f"fhs-1d-{self.ordered_source_sessions[0].isoformat()}"
                if source_count == 1
                else (
                    f"fhs-10d-{self.ordered_source_sessions[0].isoformat()}--"
                    f"{self.ordered_source_sessions[-1].isoformat()}"
                )
            )
            if source_count in {1, 10}
            else None
        )
        if (
            type(self.source_session) is not date
            or type(self.source_schedule_index) is not int
            or self.source_schedule_index < 0
            or type(self.ordered_source_sessions) is not tuple
            or any(type(item) is not date for item in self.ordered_source_sessions)
            or type(self.ordered_source_schedule_indices) is not tuple
            or any(
                type(item) is not int or item < 0 for item in self.ordered_source_schedule_indices
            )
            or type(self.ordered_source_row_ids) is not tuple
            or source_count not in {1, 10}
            or len(self.ordered_source_schedule_indices) != source_count
            or len(self.ordered_source_row_ids) != source_count
            or self.source_session != self.ordered_source_sessions[0]
            or self.source_schedule_index != self.ordered_source_schedule_indices[0]
            or self.source_row_id != self.ordered_source_row_ids[0]
            or self.ordered_source_schedule_indices
            != tuple(
                range(
                    self.source_schedule_index,
                    self.source_schedule_index + source_count,
                )
            )
            or type(self.enumeration_index) is not int
            or self.enumeration_index < 0
            or any(type(value) is not float or not math.isfinite(value) for value in numeric)
            or self.scenario_weight <= 0.0
            or self.initial_value <= 0.0
            or self.scenario_value < 0.0
            or self.portfolio_loss != -self.signed_portfolio_pnl
            or self.scenario_value - self.initial_value != self.signed_portfolio_pnl
            or self.holding_pnl_absolute_scale < 0.0
            or self.pnl_reconciliation_tolerance < 0.0
            or abs(self.holding_pnl_sum - self.signed_portfolio_pnl)
            > self.pnl_reconciliation_tolerance
            or type(self.holdings) is not tuple
            or not self.holdings
            or any(type(row) is not FhsValuedHolding for row in self.holdings)
            or self.holding_pnl_sum != math.fsum(row.signed_pnl for row in self.holdings)
            or self.holding_pnl_absolute_scale
            != math.fsum(abs(row.signed_pnl) for row in self.holdings)
            or any(_SHA256_ID.fullmatch(item) is None for item in self.ordered_source_row_ids)
            or _SHA256_ID.fullmatch(self.scenario_vector_id) is None
            or _SHA256_ID.fullmatch(self.valuation_vector_id) is None
            or _SHA256_ID.fullmatch(self.scenario_valuation_id) is None
            or self.scenario_id != expected_scenario_id
        ):
            raise _error("FHS_VALUATION_RECONCILIATION_FAILED", "valued_scenario")
        for field in (
            "scenario_id",
            "source_row_id",
            "scenario_vector_id",
            "valuation_vector_id",
            "scenario_valuation_id",
        ):
            try:
                normalize_identifier(getattr(self, field))
            except ValueError:
                raise _error("FHS_VALUATION_LINEAGE_INVALID", field) from None

    def canonical_payload(self) -> dict[str, object]:
        return {
            "enumeration_index": self.enumeration_index,
            "holding_pnl_absolute_scale": self.holding_pnl_absolute_scale,
            "holding_pnl_sum": self.holding_pnl_sum,
            "holdings": [row.canonical_payload() for row in self.holdings],
            "initial_value": self.initial_value,
            "pnl_reconciliation_tolerance": self.pnl_reconciliation_tolerance,
            "portfolio_loss": self.portfolio_loss,
            "ordered_source_row_ids": list(self.ordered_source_row_ids),
            "ordered_source_schedule_indices": list(self.ordered_source_schedule_indices),
            "ordered_source_sessions": list(self.ordered_source_sessions),
            "scenario_id": self.scenario_id,
            "scenario_vector_id": self.scenario_vector_id,
            "scenario_value": self.scenario_value,
            "scenario_valuation_id": self.scenario_valuation_id,
            "scenario_weight": self.scenario_weight,
            "signed_portfolio_pnl": self.signed_portfolio_pnl,
            "source_row_id": self.source_row_id,
            "source_schedule_index": self.source_schedule_index,
            "source_session": self.source_session,
            "valuation_vector_id": self.valuation_vector_id,
        }

    @property
    def source_end_session(self) -> date:
        return self.ordered_source_sessions[-1]

    @property
    def source_end_schedule_index(self) -> int:
        return self.ordered_source_schedule_indices[-1]

    @property
    def source_end_row_id(self) -> str:
        return self.ordered_source_row_ids[-1]


@dataclass(frozen=True, slots=True)
class FhsValuedScenarioSet:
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
    scenarios: tuple[FhsValuedScenario, ...]
    fallback_factor_ids: tuple[str, ...]
    finding_codes: tuple[str, ...]
    valued_scenario_set_id: str
    evaluation_method: EvaluationMethod = EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D
    horizon: Horizon = Horizon.ONE_US_SESSION

    def __post_init__(self) -> None:
        if type(self.finding_codes) is not tuple:
            raise _error("FHS_VALUATION_LINEAGE_INVALID", "finding_codes")
        try:
            checked_findings = tuple(FindingCode(item).value for item in self.finding_codes)
        except (TypeError, ValueError):
            raise _error("FHS_VALUATION_LINEAGE_INVALID", "finding_codes") from None
        expected_horizon = (
            Horizon.ONE_US_SESSION
            if self.evaluation_method is EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D
            else Horizon.TEN_US_SESSIONS
        )
        expected_source_count = 1 if expected_horizon is Horizon.ONE_US_SESSION else 10
        if (
            type(self.evaluation_method) is not EvaluationMethod
            or self.evaluation_method
            not in {
                EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
                EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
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
            or any(type(row) is not FhsValuedScenario for row in self.scenarios)
            or len(self.ordered_risk_factor_ids) != len(self.ordered_group_ids)
            or tuple(row.enumeration_index for row in self.scenarios)
            != tuple(range(len(self.scenarios)))
            or len({row.scenario_id for row in self.scenarios}) != len(self.scenarios)
            or len({row.scenario_vector_id for row in self.scenarios}) != len(self.scenarios)
            or any(
                tuple(holding.security_id for holding in row.holdings)
                != self.ordered_risk_factor_ids
                or tuple(holding.group_id for holding in row.holdings) != self.ordered_group_ids
                or row.initial_value != self.current_portfolio_value
                or row.scenario_weight != 1.0 / len(self.scenarios)
                or len(row.ordered_source_sessions) != expected_source_count
                for row in self.scenarios
            )
            or any(
                (
                    right.source_schedule_index <= left.source_schedule_index
                    if expected_source_count == 1
                    else (
                        right.source_schedule_index != left.source_schedule_index + 1
                        or right.ordered_source_sessions[:-1] != left.ordered_source_sessions[1:]
                        or right.ordered_source_row_ids[:-1] != left.ordered_source_row_ids[1:]
                    )
                )
                for left, right in zip(self.scenarios, self.scenarios[1:], strict=False)
            )
            or abs(math.fsum(row.scenario_weight for row in self.scenarios) - 1.0) > 1e-12
            or checked_findings != tuple(sorted(set(checked_findings)))
            or any(item not in self.ordered_risk_factor_ids for item in self.fallback_factor_ids)
        ):
            raise _error("FHS_VALUATION_RECONCILIATION_FAILED", "valued_scenario_set")
        expected_fallback = tuple(
            item for item in self.ordered_risk_factor_ids if item in self.fallback_factor_ids
        )
        if self.fallback_factor_ids != expected_fallback:
            raise _error("FHS_VALUATION_LINEAGE_INVALID", "fallback_factor_ids")
        if bool(self.fallback_factor_ids) is not (
            "SYMMETRIC_GARCH_CALIBRATION_FALLBACK" in self.finding_codes
        ):
            raise _error("FHS_VALUATION_LINEAGE_INVALID", "fallback_findings")
        for field in (
            "market_scenario_set_id",
            "model_id",
            "fitted_model_id",
            "return_snapshot_id",
            "valuation_origin_id",
            "portfolio_snapshot_id",
            "market_snapshot_id",
            "valued_scenario_set_id",
        ):
            try:
                normalize_identifier(getattr(self, field))
            except ValueError:
                raise _error("FHS_VALUATION_LINEAGE_INVALID", field) from None
        if (
            _SHA256_ID.fullmatch(self.market_scenario_set_id) is None
            or _MODEL_ID.fullmatch(self.model_id) is None
            or _FITTED_MODEL_ID.fullmatch(self.fitted_model_id) is None
            or any(
                _SHA256_ID.fullmatch(getattr(self, field)) is None
                for field in (
                    "return_snapshot_id",
                    "valuation_origin_id",
                    "portfolio_snapshot_id",
                    "market_snapshot_id",
                    "valued_scenario_set_id",
                )
            )
        ):
            raise _error("FHS_VALUATION_LINEAGE_INVALID", "identifier_shape")
        expected_id = canonical_sha256_id(
            {
                "market_scenario_set_id": self.market_scenario_set_id,
                "portfolio_snapshot_id": self.portfolio_snapshot_id,
                "scenario_valuation_ids": [row.scenario_valuation_id for row in self.scenarios],
                "valuation_origin_id": self.valuation_origin_id,
            }
        )
        if self.valued_scenario_set_id != expected_id:
            raise _error("FHS_VALUATION_LINEAGE_INVALID", "valued_scenario_set_id")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "current_portfolio_value": self.current_portfolio_value,
            "evaluation_method": self.evaluation_method.value,
            "fallback_factor_ids": list(self.fallback_factor_ids),
            "finding_codes": list(self.finding_codes),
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


def value_fhs_one_session_scenarios(
    *,
    market_scenarios: object,
    origin: object,
    ordered_group_ids: object = None,
) -> FhsValuedScenarioSet:
    """Value each FHS return vector only through the shared frozen allocator."""

    if type(market_scenarios) is not FhsOneSessionScenarioSet:
        raise _error("FHS_VALUATION_INPUT_INVALID", "market_scenarios")
    return _value_fhs_scenarios(
        market_scenarios=market_scenarios,
        origin=origin,
        ordered_group_ids=ordered_group_ids,
        evaluation_method=EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
        horizon=Horizon.ONE_US_SESSION,
        horizon_sessions=1,
    )


def value_fhs_ten_session_scenarios(
    *,
    market_scenarios: object,
    origin: object,
    ordered_group_ids: object = None,
) -> FhsValuedScenarioSet:
    """Apply each terminal ten-session return once to the frozen allocation."""

    if type(market_scenarios) is not FhsTenSessionScenarioSet:
        raise _error("FHS_VALUATION_INPUT_INVALID", "market_scenarios")
    return _value_fhs_scenarios(
        market_scenarios=market_scenarios,
        origin=origin,
        ordered_group_ids=ordered_group_ids,
        evaluation_method=(EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D),
        horizon=Horizon.TEN_US_SESSIONS,
        horizon_sessions=10,
    )


def _value_fhs_scenarios(
    *,
    market_scenarios: FhsOneSessionScenarioSet | FhsTenSessionScenarioSet,
    origin: object,
    ordered_group_ids: object,
    evaluation_method: EvaluationMethod,
    horizon: Horizon,
    horizon_sessions: int,
) -> FhsValuedScenarioSet:
    """Common frozen-allocation adapter for exact FHS enumerations."""

    if type(origin) is not RetailValuationOrigin:
        raise _error("FHS_VALUATION_INPUT_INVALID", "origin")
    market = market_scenarios
    security_ids = tuple(row.security_id for row in origin.holdings)
    if market.ordered_risk_factor_ids != security_ids:
        raise _error("SCENARIO_FACTOR_ORDER_MISMATCH", "ordered_risk_factor_ids")
    groups = _groups(ordered_group_ids, count=len(security_ids))
    current_value = float(origin.current_value)
    gross_exposure = math.fsum(abs(float(row.allocation_amount)) for row in origin.holdings)
    if not math.isfinite(current_value) or current_value <= 0.0:
        raise _error("VALUATION_NUMERICAL_INVALID", "origin")

    output: list[FhsValuedScenario] = []
    for market_row in market.scenarios:
        identity = market_row.vector_identity
        path = identity.ordered_fhs_variance_path
        if path is None or not path:
            raise _error("FHS_VALUATION_LINEAGE_INVALID", "ordered_fhs_variance_path")
        try:
            vector = RetailScenarioVector(
                scenario_id=identity.scenario_id,
                horizon_sessions=horizon_sessions,
                ordered_security_ids=security_ids,
                cumulative_log_returns=identity.ordered_joint_log_returns,
            )
            valuation = retail_valuation.value_retail_scenario(origin, vector)
        except RetailValuationError as exc:
            raise FilteredHistoricalValuationError(exc.code, field=exc.field) from None
        holdings = tuple(
            FhsValuedHolding(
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
            or tuple(row.security_id for row in valuation.holdings) != security_ids
            or valuation.scenario_loss != -valuation.scenario_pnl
            or abs(holding_sum - valuation.scenario_pnl) > tolerance
        ):
            raise _error("FHS_VALUATION_RECONCILIATION_FAILED", "valuation")
        output.append(
            FhsValuedScenario(
                scenario_id=identity.scenario_id,
                source_session=identity.ordered_source_session_ids[0],
                source_schedule_index=path[0].source_schedule_index,
                source_row_id=identity.ordered_source_row_ids[0],
                ordered_source_sessions=identity.ordered_source_session_ids,
                ordered_source_schedule_indices=tuple(
                    path[step * len(security_ids)].source_schedule_index
                    for step in range(horizon_sessions)
                ),
                ordered_source_row_ids=identity.ordered_source_row_ids,
                enumeration_index=identity.enumeration_index,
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
    if tuple(row.enumeration_index for row in output) != tuple(range(len(output))):
        raise _error("FHS_VALUATION_RECONCILIATION_FAILED", "scenario_order")
    identity_payload = {
        "market_scenario_set_id": market.scenario_set_id,
        "portfolio_snapshot_id": origin.portfolio_snapshot.portfolio_snapshot_id,
        "scenario_valuation_ids": [row.scenario_valuation_id for row in output],
        "valuation_origin_id": origin.valuation_origin_id,
    }
    return FhsValuedScenarioSet(
        market_scenario_set_id=market.scenario_set_id,
        model_id=market.model_id,
        fitted_model_id=market.fitted_model_id,
        return_snapshot_id=market.return_snapshot_id,
        valuation_origin_id=origin.valuation_origin_id,
        portfolio_snapshot_id=origin.portfolio_snapshot.portfolio_snapshot_id,
        market_snapshot_id=origin.market_snapshot_id,
        ordered_risk_factor_ids=security_ids,
        ordered_group_ids=groups,
        current_portfolio_value=current_value,
        gross_market_exposure=gross_exposure,
        scenarios=tuple(output),
        fallback_factor_ids=market.fallback_factor_ids,
        finding_codes=market.finding_codes,
        valued_scenario_set_id=canonical_sha256_id(identity_payload),
        evaluation_method=evaluation_method,
        horizon=horizon,
    )


__all__ = [
    "FhsValuedHolding",
    "FhsValuedScenario",
    "FhsValuedScenarioSet",
    "FilteredHistoricalValuationError",
    "value_fhs_one_session_scenarios",
    "value_fhs_ten_session_scenarios",
]
