"""Valuation adapter for normal-MC joint return scenarios.

Every row is converted to the accepted ``RetailScenarioVector`` and valued by the
existing retail scenario function.  No scenario valuation formula is duplicated here.
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass

import equity_risk_engine.valuation.retail as retail_valuation
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.simulation.normal_mc import (
    NormalMCMarketScenarioSet,
    NormalMCMarketScenarioStream,
    NormalMCReplicationGenerationEvidence,
    iter_normal_mc_market_scenario_batches,
)
from equity_risk_engine.valuation.retail import (
    RetailScenarioVector,
    RetailValuationError,
    RetailValuationOrigin,
)


class NormalMCValuationError(ValueError):
    """Stable fail-closed error at the generated-state/retail-valuation boundary."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> NormalMCValuationError:
    return NormalMCValuationError(FailureCode(code), field=field)


@dataclass(frozen=True, slots=True)
class NormalMCValuedHolding:
    """Signed gain-positive holding P&L copied from the shared valuation result."""

    security_id: str
    signed_pnl: float

    def canonical_payload(self) -> dict[str, object]:
        return {"security_id": self.security_id, "signed_pnl": self.signed_pnl}


@dataclass(frozen=True, slots=True)
class NormalMCValuedScenario:
    """One immutable valuation row consumed by common risk, never by the model."""

    scenario_id: str
    replication_index: int
    within_replication_index: int
    pooled_weight: float
    replication_weight: float
    scenario_vector_id: str
    scenario_valuation_id: str
    signed_portfolio_pnl: float
    portfolio_loss: float
    holdings: tuple[NormalMCValuedHolding, ...]
    holding_pnl_sum: float
    holding_pnl_absolute_scale: float
    pnl_reconciliation_tolerance: float

    def canonical_payload(self) -> dict[str, object]:
        return {
            "holdings": [row.canonical_payload() for row in self.holdings],
            "holding_pnl_absolute_scale": self.holding_pnl_absolute_scale,
            "holding_pnl_sum": self.holding_pnl_sum,
            "pooled_weight": self.pooled_weight,
            "portfolio_loss": self.portfolio_loss,
            "replication_index": self.replication_index,
            "replication_weight": self.replication_weight,
            "scenario_id": self.scenario_id,
            "scenario_valuation_id": self.scenario_valuation_id,
            "scenario_vector_id": self.scenario_vector_id,
            "signed_portfolio_pnl": self.signed_portfolio_pnl,
            "pnl_reconciliation_tolerance": self.pnl_reconciliation_tolerance,
            "within_replication_index": self.within_replication_index,
        }


@dataclass(frozen=True, slots=True)
class NormalMCValuedScenarioSet:
    """Valuation-owned immutable signed P&L/loss rows and exact origin lineage."""

    market_scenario_set_id: str
    stream_plan_id: str
    valuation_origin_id: str
    portfolio_snapshot_id: str
    ordered_risk_factor_ids: tuple[str, ...]
    gross_market_exposure: float
    scenarios: tuple[NormalMCValuedScenario, ...]
    valued_scenario_set_id: str

    def canonical_payload(self) -> dict[str, object]:
        return {
            "gross_market_exposure": self.gross_market_exposure,
            "market_scenario_set_id": self.market_scenario_set_id,
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "portfolio_snapshot_id": self.portfolio_snapshot_id,
            "scenario_count": len(self.scenarios),
            "scenarios": [row.canonical_payload() for row in self.scenarios],
            "stream_plan_id": self.stream_plan_id,
            "valuation_origin_id": self.valuation_origin_id,
            "valued_scenario_set_id": self.valued_scenario_set_id,
        }


@dataclass(frozen=True, slots=True)
class NormalMCCompactValuedScenario:
    """One exact normal-MC valuation row without retained holding-level objects."""

    scenario_id: str
    replication_index: int
    within_replication_index: int
    pooled_weight: float
    replication_weight: float
    scenario_vector_id: str
    scenario_valuation_id: str
    initial_value: float
    scenario_value: float
    signed_portfolio_pnl: float
    portfolio_loss: float

    def canonical_payload(self) -> dict[str, object]:
        return {
            "pooled_weight": self.pooled_weight,
            "portfolio_loss": self.portfolio_loss,
            "replication_index": self.replication_index,
            "replication_weight": self.replication_weight,
            "scenario_id": self.scenario_id,
            "initial_value": self.initial_value,
            "scenario_value": self.scenario_value,
            "scenario_valuation_id": self.scenario_valuation_id,
            "scenario_vector_id": self.scenario_vector_id,
            "signed_portfolio_pnl": self.signed_portfolio_pnl,
            "within_replication_index": self.within_replication_index,
        }


@dataclass(frozen=True, slots=True)
class NormalMCCompactValuedScenarioSet:
    """Bounded-memory normal-MC P&L rows with full stream and origin lineage."""

    market_scenario_set_id: str
    stream_plan_id: str
    valuation_origin_id: str
    portfolio_snapshot_id: str
    ordered_risk_factor_ids: tuple[str, ...]
    gross_market_exposure: float
    replication_evidence: tuple[NormalMCReplicationGenerationEvidence, ...]
    scenarios: tuple[NormalMCCompactValuedScenario, ...]
    valued_scenario_set_id: str

    def canonical_payload(self) -> dict[str, object]:
        return {
            "gross_market_exposure": self.gross_market_exposure,
            "market_scenario_set_id": self.market_scenario_set_id,
            "ordered_risk_factor_ids": list(self.ordered_risk_factor_ids),
            "portfolio_snapshot_id": self.portfolio_snapshot_id,
            "replication_evidence": [row.canonical_payload() for row in self.replication_evidence],
            "scenario_count": len(self.scenarios),
            "scenarios": [row.canonical_payload() for row in self.scenarios],
            "stream_plan_id": self.stream_plan_id,
            "valuation_origin_id": self.valuation_origin_id,
            "valued_scenario_set_id": self.valued_scenario_set_id,
        }


@dataclass(frozen=True, slots=True)
class NormalMCCompactValuationBatch:
    """One independently executable replication partition before canonical assembly."""

    market_scenario_set_id: str
    stream_plan_id: str
    valuation_origin_id: str
    portfolio_snapshot_id: str
    ordered_risk_factor_ids: tuple[str, ...]
    gross_market_exposure: float
    replication_indices: tuple[int, ...]
    replication_evidence: tuple[NormalMCReplicationGenerationEvidence, ...]
    scenarios: tuple[NormalMCCompactValuedScenario, ...]


def _validated_compact_inputs(
    *,
    market_stream: object,
    origin: object,
) -> tuple[
    NormalMCMarketScenarioStream,
    RetailValuationOrigin,
    tuple[str, ...],
    float,
]:
    """Validate the shared stream/origin boundary once for partitioned execution."""

    if type(market_stream) is not NormalMCMarketScenarioStream:
        raise _error("NORMAL_MC_VALUATION_INPUT_INVALID", "market_stream")
    if type(origin) is not RetailValuationOrigin:
        raise _error("NORMAL_MC_VALUATION_INPUT_INVALID", "origin")
    ordered_security_ids = tuple(row.security_id for row in origin.holdings)
    if market_stream.ordered_risk_factor_ids != ordered_security_ids:
        raise _error("SCENARIO_FACTOR_ORDER_MISMATCH", "ordered_risk_factor_ids")
    try:
        gross_market_exposure = math.fsum(
            abs(float(row.allocation_amount)) for row in origin.holdings
        )
    except (TypeError, ValueError, OverflowError):
        raise _error("VALUATION_NUMERICAL_INVALID", "gross_market_exposure") from None
    if not math.isfinite(gross_market_exposure) or gross_market_exposure < 0.0:
        raise _error("VALUATION_NUMERICAL_INVALID", "gross_market_exposure")
    return market_stream, origin, ordered_security_ids, gross_market_exposure


def value_normal_mc_scenario_stream_partition_compact(
    *,
    market_stream: object,
    origin: object,
    replication_indices: object,
    batch_partitions: object = None,
) -> NormalMCCompactValuationBatch:
    """Value exactly one non-empty replication partition with bounded retained state."""

    stream, checked_origin, ordered_security_ids, gross_market_exposure = _validated_compact_inputs(
        market_stream=market_stream, origin=origin
    )

    valued_rows: list[NormalMCCompactValuedScenario] = []
    evidence_rows: list[NormalMCReplicationGenerationEvidence] = []
    for batch in iter_normal_mc_market_scenario_batches(
        stream=stream,
        batch_partitions=batch_partitions,
        replication_indices=replication_indices,
    ):
        evidence_rows.append(batch.replication_evidence)
        for market_row in batch.scenarios:
            try:
                vector = RetailScenarioVector(
                    scenario_id=market_row.scenario_id,
                    horizon_sessions=1,
                    ordered_security_ids=ordered_security_ids,
                    cumulative_log_returns=market_row.ordered_log_returns,
                )
                valuation = retail_valuation.value_retail_scenario(checked_origin, vector)
            except RetailValuationError as exc:
                raise NormalMCValuationError(exc.code, field=exc.field) from None
            if (
                not math.isfinite(valuation.scenario_pnl)
                or not math.isfinite(valuation.scenario_loss)
                or valuation.scenario_loss != -valuation.scenario_pnl
            ):
                raise _error("NORMAL_MC_VALUATION_RECONCILIATION_FAILED", "valuation")
            valued_rows.append(
                NormalMCCompactValuedScenario(
                    scenario_id=market_row.scenario_id,
                    replication_index=market_row.replication_index,
                    within_replication_index=market_row.within_replication_index,
                    pooled_weight=market_row.pooled_weight,
                    replication_weight=market_row.replication_weight,
                    scenario_vector_id=valuation.scenario_vector_id,
                    scenario_valuation_id=valuation.scenario_valuation_id,
                    initial_value=valuation.initial_value,
                    scenario_value=valuation.scenario_value,
                    signed_portfolio_pnl=valuation.scenario_pnl,
                    portfolio_loss=valuation.scenario_loss,
                )
            )
    selected_indices = tuple(row.replication_index for row in evidence_rows)
    if selected_indices != replication_indices:
        raise _error(
            "NORMAL_MC_VALUATION_RECONCILIATION_FAILED",
            "replication_order",
        )
    selected_replications = tuple(
        stream.stream_plan.replications[index] for index in selected_indices
    )
    expected_count = sum(row.scenario_count for row in selected_replications)
    if len(valued_rows) != expected_count:
        raise _error("NORMAL_MC_VALUATION_RECONCILIATION_FAILED", "scenario_order")
    offset = 0
    for replication in selected_replications:
        for within_index in range(replication.scenario_count):
            row = valued_rows[offset]
            if (
                row.replication_index != replication.replication_index
                or row.within_replication_index != within_index
                or row.scenario_id
                != f"rep-{replication.replication_index:04d}/scenario-{within_index:08d}"
            ):
                raise _error(
                    "NORMAL_MC_VALUATION_RECONCILIATION_FAILED",
                    "scenario_order",
                )
            offset += 1
    return NormalMCCompactValuationBatch(
        market_scenario_set_id=stream.scenario_set_id,
        stream_plan_id=stream.stream_plan.stream_plan_id,
        valuation_origin_id=checked_origin.valuation_origin_id,
        portfolio_snapshot_id=(checked_origin.portfolio_snapshot.portfolio_snapshot_id),
        ordered_risk_factor_ids=ordered_security_ids,
        gross_market_exposure=gross_market_exposure,
        replication_indices=selected_indices,
        replication_evidence=tuple(evidence_rows),
        scenarios=tuple(valued_rows),
    )


def assemble_normal_mc_compact_valued_scenario_set(
    *,
    market_stream: object,
    origin: object,
    batches: object,
) -> NormalMCCompactValuedScenarioSet:
    """Validate and canonically merge exact-once replication partitions."""

    stream, checked_origin, ordered_security_ids, gross_market_exposure = _validated_compact_inputs(
        market_stream=market_stream, origin=origin
    )
    if (
        type(batches) is not tuple
        or not batches
        or any(type(row) is not NormalMCCompactValuationBatch for row in batches)
    ):
        raise _error("NORMAL_MC_VALUATION_INPUT_INVALID", "batches")

    replication_indices: list[int] = []
    evidence_rows: list[NormalMCReplicationGenerationEvidence] = []
    valued_rows: list[NormalMCCompactValuedScenario] = []
    for batch in batches:
        if (
            batch.market_scenario_set_id != stream.scenario_set_id
            or batch.stream_plan_id != stream.stream_plan.stream_plan_id
            or batch.valuation_origin_id != checked_origin.valuation_origin_id
            or batch.portfolio_snapshot_id
            != checked_origin.portfolio_snapshot.portfolio_snapshot_id
            or batch.ordered_risk_factor_ids != ordered_security_ids
            or batch.gross_market_exposure != gross_market_exposure
            or tuple(row.replication_index for row in batch.replication_evidence)
            != batch.replication_indices
            or any(
                row.replication_index not in batch.replication_indices for row in batch.scenarios
            )
        ):
            raise _error(
                "NORMAL_MC_VALUATION_RECONCILIATION_FAILED",
                "batch_lineage",
            )
        replication_indices.extend(batch.replication_indices)
        evidence_rows.extend(batch.replication_evidence)
        valued_rows.extend(batch.scenarios)

    expected_indices = tuple(range(len(stream.stream_plan.replications)))
    if tuple(sorted(replication_indices)) != expected_indices:
        raise _error(
            "NORMAL_MC_VALUATION_RECONCILIATION_FAILED",
            "replication_coverage",
        )
    evidence_rows.sort(key=lambda row: row.replication_index)
    if any(
        (left.replication_index, left.within_replication_index)
        >= (right.replication_index, right.within_replication_index)
        for left, right in zip(valued_rows, valued_rows[1:], strict=False)
    ):
        valued_rows.sort(key=lambda row: (row.replication_index, row.within_replication_index))
    if (
        tuple(row.replication_index for row in evidence_rows) != expected_indices
        or len(valued_rows) != stream.stream_plan.total_scenario_count
    ):
        raise _error(
            "NORMAL_MC_VALUATION_RECONCILIATION_FAILED",
            "scenario_order",
        )
    offset = 0
    for replication in stream.stream_plan.replications:
        for within_index in range(replication.scenario_count):
            row = valued_rows[offset]
            if (
                row.replication_index != replication.replication_index
                or row.within_replication_index != within_index
                or row.scenario_id
                != f"rep-{replication.replication_index:04d}/scenario-{within_index:08d}"
            ):
                raise _error(
                    "NORMAL_MC_VALUATION_RECONCILIATION_FAILED",
                    "scenario_order",
                )
            offset += 1
    identity_payload = {
        "market_scenario_set_id": stream.scenario_set_id,
        "portfolio_snapshot_id": checked_origin.portfolio_snapshot.portfolio_snapshot_id,
        "scenario_valuation_ids": [row.scenario_valuation_id for row in valued_rows],
        "stream_plan_id": stream.stream_plan.stream_plan_id,
        "valuation_origin_id": checked_origin.valuation_origin_id,
    }
    return NormalMCCompactValuedScenarioSet(
        market_scenario_set_id=stream.scenario_set_id,
        stream_plan_id=stream.stream_plan.stream_plan_id,
        valuation_origin_id=checked_origin.valuation_origin_id,
        portfolio_snapshot_id=checked_origin.portfolio_snapshot.portfolio_snapshot_id,
        ordered_risk_factor_ids=ordered_security_ids,
        gross_market_exposure=gross_market_exposure,
        replication_evidence=tuple(evidence_rows),
        scenarios=tuple(valued_rows),
        valued_scenario_set_id=canonical_sha256_id(identity_payload),
    )


def value_normal_mc_scenario_stream_compact(
    *,
    market_stream: object,
    origin: object,
    batch_partitions: object = None,
) -> NormalMCCompactValuedScenarioSet:
    """Value every streamed replication and canonically assemble the compact set."""

    if type(market_stream) is not NormalMCMarketScenarioStream:
        raise _error("NORMAL_MC_VALUATION_INPUT_INVALID", "market_stream")
    batch = value_normal_mc_scenario_stream_partition_compact(
        market_stream=market_stream,
        origin=origin,
        replication_indices=tuple(range(len(market_stream.stream_plan.replications))),
        batch_partitions=batch_partitions,
    )
    return assemble_normal_mc_compact_valued_scenario_set(
        market_stream=market_stream,
        origin=origin,
        batches=(batch,),
    )


def value_normal_mc_scenarios(
    *,
    market_scenarios: object,
    origin: object,
) -> NormalMCValuedScenarioSet:
    """Value every generated row exclusively through ``value_retail_scenario``."""

    if type(market_scenarios) is not NormalMCMarketScenarioSet:
        raise _error("NORMAL_MC_VALUATION_INPUT_INVALID", "market_scenarios")
    if type(origin) is not RetailValuationOrigin:
        raise _error("NORMAL_MC_VALUATION_INPUT_INVALID", "origin")
    ordered_security_ids = tuple(row.security_id for row in origin.holdings)
    if market_scenarios.ordered_risk_factor_ids != ordered_security_ids:
        raise _error("SCENARIO_FACTOR_ORDER_MISMATCH", "ordered_risk_factor_ids")
    try:
        gross_market_exposure = math.fsum(
            abs(float(row.allocation_amount)) for row in origin.holdings
        )
    except (TypeError, ValueError, OverflowError):
        raise _error("VALUATION_NUMERICAL_INVALID", "gross_market_exposure") from None
    if not math.isfinite(gross_market_exposure) or gross_market_exposure < 0.0:
        raise _error("VALUATION_NUMERICAL_INVALID", "gross_market_exposure")

    valued_rows: list[NormalMCValuedScenario] = []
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
            raise NormalMCValuationError(exc.code, field=exc.field) from None
        holding_rows = tuple(
            NormalMCValuedHolding(
                security_id=row.security_id,
                signed_pnl=row.scenario_pnl,
            )
            for row in valuation.holdings
        )
        try:
            holding_pnl_sum = math.fsum(row.signed_pnl for row in holding_rows)
            holding_pnl_absolute_scale = math.fsum(abs(row.signed_pnl) for row in holding_rows)
        except (OverflowError, ValueError):
            raise _error(
                "NORMAL_MC_VALUATION_RECONCILIATION_FAILED",
                "holding_pnl",
            ) from None
        pnl_reconciliation_tolerance = (
            256.0
            * sys.float_info.epsilon
            * max(
                1.0,
                abs(holding_pnl_sum),
                abs(valuation.scenario_pnl),
                holding_pnl_absolute_scale,
            )
        )
        if (
            tuple(row.security_id for row in holding_rows) != ordered_security_ids
            or not math.isfinite(valuation.scenario_pnl)
            or not math.isfinite(valuation.scenario_loss)
            or any(not math.isfinite(row.signed_pnl) for row in holding_rows)
            or not all(
                math.isfinite(value)
                for value in (
                    holding_pnl_sum,
                    holding_pnl_absolute_scale,
                    pnl_reconciliation_tolerance,
                )
            )
            or abs(holding_pnl_sum - valuation.scenario_pnl) > pnl_reconciliation_tolerance
        ):
            raise _error("NORMAL_MC_VALUATION_RECONCILIATION_FAILED", "valuation")
        valued_rows.append(
            NormalMCValuedScenario(
                scenario_id=market_row.scenario_id,
                replication_index=market_row.replication_index,
                within_replication_index=market_row.within_replication_index,
                pooled_weight=market_row.pooled_weight,
                replication_weight=market_row.replication_weight,
                scenario_vector_id=valuation.scenario_vector_id,
                scenario_valuation_id=valuation.scenario_valuation_id,
                signed_portfolio_pnl=valuation.scenario_pnl,
                portfolio_loss=valuation.scenario_loss,
                holdings=holding_rows,
                holding_pnl_sum=holding_pnl_sum,
                holding_pnl_absolute_scale=holding_pnl_absolute_scale,
                pnl_reconciliation_tolerance=pnl_reconciliation_tolerance,
            )
        )

    if len(valued_rows) != market_scenarios.stream_plan.total_scenario_count or tuple(
        row.scenario_id for row in valued_rows
    ) != tuple(row.scenario_id for row in market_scenarios.scenarios):
        raise _error("NORMAL_MC_VALUATION_RECONCILIATION_FAILED", "scenario_order")
    identity_payload = {
        "market_scenario_set_id": market_scenarios.scenario_set_id,
        "portfolio_snapshot_id": origin.portfolio_snapshot.portfolio_snapshot_id,
        "scenario_valuation_ids": [row.scenario_valuation_id for row in valued_rows],
        "stream_plan_id": market_scenarios.stream_plan.stream_plan_id,
        "valuation_origin_id": origin.valuation_origin_id,
    }
    return NormalMCValuedScenarioSet(
        market_scenario_set_id=market_scenarios.scenario_set_id,
        stream_plan_id=market_scenarios.stream_plan.stream_plan_id,
        valuation_origin_id=origin.valuation_origin_id,
        portfolio_snapshot_id=origin.portfolio_snapshot.portfolio_snapshot_id,
        ordered_risk_factor_ids=ordered_security_ids,
        gross_market_exposure=gross_market_exposure,
        scenarios=tuple(valued_rows),
        valued_scenario_set_id=canonical_sha256_id(identity_payload),
    )


__all__ = [
    "NormalMCValuationError",
    "NormalMCCompactValuationBatch",
    "NormalMCCompactValuedScenario",
    "NormalMCCompactValuedScenarioSet",
    "NormalMCValuedHolding",
    "NormalMCValuedScenario",
    "NormalMCValuedScenarioSet",
    "assemble_normal_mc_compact_valued_scenario_set",
    "value_normal_mc_scenarios",
    "value_normal_mc_scenario_stream_compact",
    "value_normal_mc_scenario_stream_partition_compact",
]
