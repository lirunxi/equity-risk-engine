"""Horizon-isolated retail realization children and immutable complete ledgers."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime
from typing import Final, cast

from equity_risk_engine.backtesting.contracts import (
    RealizationIdentity,
    RealizationStatus,
)
from equity_risk_engine.backtesting.protocol import (
    BacktestProtocolGraph,
    BacktestScheduleRow,
)
from equity_risk_engine.data.snapshots import MarketSnapshot
from equity_risk_engine.domain.calculation import AttemptRecord, CalculationIdentity
from equity_risk_engine.domain.canonical import canonical_json, canonical_sha256_id
from equity_risk_engine.domain.market_time import USEquitiesCalendar, to_utc_instant
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.valuation.retail import (
    HPL_1D_POLICY_ID,
    TOTAL_RETURN_10D_POLICY_ID,
    RetailValuationOrigin,
    StaticTargetWeightHpl1D,
    StaticTargetWeightTotalReturn10D,
    realize_static_target_weight_hpl_1d,
    realize_static_target_weight_total_return_10d,
)

REALIZATION_LEDGER_POLICY_ID: Final = "COMPLETE_UNCOMPRESSED_REALIZATION_LEDGER_V2"
REALIZATION_PENDING_CODE: Final = FailureCode("REALIZATION_PENDING")
REALIZATION_SCHEDULE_MISMATCH_CODE: Final = FailureCode("REALIZATION_SCHEDULE_MISMATCH")

_AVAILABLE_ATTEMPT_STATUSES: Final = {
    AttemptStatus.COMPLETED,
    AttemptStatus.COMPLETED_WITH_WARNINGS,
}
_FAILED_ATTEMPT_STATUSES: Final = {AttemptStatus.FAILED, AttemptStatus.CANCELLED}


class BacktestRealizationError(ValueError):
    """Stable fail-closed adapter or ledger error."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str | FailureCode, field: str) -> BacktestRealizationError:
    checked_code = code if type(code) is FailureCode else FailureCode(cast(str, code))
    return BacktestRealizationError(
        checked_code,
        field=field,
    )


def _instant(value: object, *, field: str) -> datetime:
    try:
        return to_utc_instant(value)
    except ValueError:
        raise _error("BACKTEST_REALIZATION_INSTANT_INVALID", field) from None


def _require_schedule(
    protocol: object,
    schedule: object,
) -> tuple[BacktestProtocolGraph, BacktestScheduleRow]:
    if type(protocol) is not BacktestProtocolGraph or type(schedule) is not BacktestScheduleRow:
        raise _error(REALIZATION_SCHEDULE_MISMATCH_CODE, "protocol_schedule")
    matching = tuple(row for row in protocol.schedule_rows if row.identity == schedule.identity)
    if len(matching) != 1 or matching[0] != schedule:
        raise _error(REALIZATION_SCHEDULE_MISMATCH_CODE, "schedule")
    return protocol, schedule


def _expected_policy(schedule: BacktestScheduleRow) -> str:
    return (
        HPL_1D_POLICY_ID if schedule.identity.horizon_sessions == 1 else TOTAL_RETURN_10D_POLICY_ID
    )


def _target_close(schedule: BacktestScheduleRow) -> datetime:
    try:
        return USEquitiesCalendar().session(schedule.target_session).close_at
    except ValueError:
        raise _error(REALIZATION_SCHEDULE_MISMATCH_CODE, "target_session") from None


SourceRealization = StaticTargetWeightHpl1D | StaticTargetWeightTotalReturn10D


@dataclass(frozen=True, slots=True)
class RealizationChild:
    """One calculated source realization before its operational attempt is sealed."""

    protocol_calculation_id: str
    schedule: BacktestScheduleRow
    identity: RealizationIdentity
    calculation: CalculationIdentity
    valuation_origin_id: str
    portfolio_snapshot_id: str
    origin_market_snapshot_id: str
    terminal_market_snapshot_id: str
    source_realization: SourceRealization
    source_realization_payload_json: str
    source_realization_payload_digest: str
    realization_id: str
    scoring_pnl: float
    realized_loss: float

    def source_payload(self) -> dict[str, object]:
        return cast(dict[str, object], json.loads(self.source_realization_payload_json))


def calculate_retail_realization_child(
    protocol: object,
    schedule: object,
    origin: object,
    realization_snapshot: object,
    *,
    code_source_id: object,
    configuration_id: object,
) -> RealizationChild:
    """Adapt, but never rewrite, the exact M2 horizon-specific realization."""

    checked_protocol, checked_schedule = _require_schedule(protocol, schedule)
    if (
        type(origin) is not RetailValuationOrigin
        or type(realization_snapshot) is not MarketSnapshot
    ):
        raise _error("BACKTEST_REALIZATION_INPUT_INVALID", "origin_snapshot")
    if origin.origin_date != checked_schedule.origin.forecast_origin_session:
        raise _error(REALIZATION_SCHEDULE_MISMATCH_CODE, "forecast_origin_session")
    if checked_schedule.identity.horizon_sessions == 1:
        source: SourceRealization = realize_static_target_weight_hpl_1d(
            origin,
            realization_snapshot,
        )
    else:
        source = realize_static_target_weight_total_return_10d(
            origin,
            realization_snapshot,
        )
    if (
        source.origin_date != checked_schedule.origin.forecast_origin_session
        or source.terminal_date != checked_schedule.target_session
        or source.horizon_sessions != checked_schedule.identity.horizon_sessions
        or source.realization_policy_id != _expected_policy(checked_schedule)
        or source.valuation_origin_id != origin.valuation_origin_id
        or source.realization_market_snapshot_id != realization_snapshot.market_snapshot_id
    ):
        raise _error(REALIZATION_SCHEDULE_MISMATCH_CODE, "source_realization")
    source_payload = source.canonical_payload()
    source_digest = canonical_sha256_id(source_payload)
    if source_digest != source.realization_id:
        raise _error("BACKTEST_REALIZATION_SOURCE_DIGEST_MISMATCH", "realization_id")
    scoring_pnl = source.scoring_pnl
    realized_loss = -scoring_pnl
    if not math.isfinite(scoring_pnl) or not math.isfinite(realized_loss):
        raise _error("BACKTEST_REALIZATION_NUMERICAL_INVALID", "scoring_pnl")
    scoring_pnl = 0.0 if scoring_pnl == 0.0 else scoring_pnl
    realized_loss = 0.0 if realized_loss == 0.0 else realized_loss
    identity = RealizationIdentity(
        schedule=checked_schedule.identity,
        realization_policy_id=source.realization_policy_id,
    )
    calculation = CalculationIdentity(
        run_type=identity.run_type,
        as_of_timestamp=realization_snapshot.market_data_cutoff,
        calculation_parameters={
            "protocol_calculation_id": checked_protocol.calculation.calculation_id,
            "realization_identity_id": identity.identity_id,
            "realization_policy_id": identity.realization_policy_id,
            "realization_source_id": source.realization_id,
            "realization_source_payload_digest": source_digest,
            "schedule_identity_id": checked_schedule.identity.identity_id,
            "target_session": checked_schedule.target_session,
            "valuation_origin_id": origin.valuation_origin_id,
        },
        code_source_id=code_source_id,
        configuration_id=configuration_id,
        market_snapshot_id=realization_snapshot.market_snapshot_id,
        portfolio_snapshot_id=origin.portfolio_snapshot.portfolio_snapshot_id,
    )
    return RealizationChild(
        protocol_calculation_id=checked_protocol.calculation.calculation_id,
        schedule=checked_schedule,
        identity=identity,
        calculation=calculation,
        valuation_origin_id=origin.valuation_origin_id,
        portfolio_snapshot_id=origin.portfolio_snapshot.portfolio_snapshot_id,
        origin_market_snapshot_id=origin.market_snapshot_id,
        terminal_market_snapshot_id=realization_snapshot.market_snapshot_id,
        source_realization=source,
        source_realization_payload_json=canonical_json(source_payload),
        source_realization_payload_digest=source_digest,
        realization_id=source.realization_id,
        scoring_pnl=scoring_pnl,
        realized_loss=realized_loss,
    )


@dataclass(frozen=True, slots=True, init=False)
class RealizationLedgerRow:
    """One horizon/policy schedule slot with exact state-dependent nullability."""

    schedule: BacktestScheduleRow
    identity: RealizationIdentity
    status: RealizationStatus
    failure_code: FailureCode | None
    valuation_origin_id: str
    portfolio_snapshot_id: str
    origin_market_snapshot_id: str
    terminal_market_snapshot_id: str | None
    realization_calculation_id: str | None
    realization_attempt_id: str | None
    realization_id: str | None
    source_realization_payload_json: str | None
    source_realization_payload_digest: str | None
    scoring_pnl: float | None
    realized_loss: float | None
    row_id: str

    def __init__(
        self,
        *,
        schedule: object,
        identity: object,
        status: object,
        failure_code: object,
        valuation_origin_id: object,
        portfolio_snapshot_id: object,
        origin_market_snapshot_id: object,
        terminal_market_snapshot_id: object = None,
        calculation: object = None,
        attempt: object = None,
        realization_id: object = None,
        source_realization_payload_json: object = None,
        source_realization_payload_digest: object = None,
        scoring_pnl: object = None,
        realized_loss: object = None,
    ) -> None:
        if (
            type(schedule) is not BacktestScheduleRow
            or type(identity) is not RealizationIdentity
            or identity.schedule != schedule.identity
            or type(status) is not RealizationStatus
            or type(valuation_origin_id) is not str
            or not valuation_origin_id
            or type(portfolio_snapshot_id) is not str
            or not portfolio_snapshot_id
            or type(origin_market_snapshot_id) is not str
            or not origin_market_snapshot_id
        ):
            raise _error("BACKTEST_REALIZATION_ROW_INVALID", "identity")
        checked_failure = failure_code
        if checked_failure is not None and type(checked_failure) is not FailureCode:
            raise _error("BACKTEST_REALIZATION_ROW_INVALID", "failure_code")
        checked_calculation: CalculationIdentity | None = None
        checked_attempt: AttemptRecord | None = None
        if calculation is not None or attempt is not None:
            if type(calculation) is not CalculationIdentity or type(attempt) is not AttemptRecord:
                raise _error("BACKTEST_REALIZATION_ROW_INVALID", "child_identity")
            checked_calculation = calculation
            checked_attempt = attempt
            if (
                calculation.calculation_id != attempt.calculation_id
                or calculation.run_type is not identity.run_type
                or not attempt.is_terminal
            ):
                raise _error("BACKTEST_REALIZATION_ROW_INVALID", "child_identity")
        available_values = (
            terminal_market_snapshot_id,
            realization_id,
            source_realization_payload_json,
            source_realization_payload_digest,
            scoring_pnl,
            realized_loss,
        )
        if status is RealizationStatus.AVAILABLE:
            if (
                checked_failure is not None
                or checked_calculation is None
                or checked_attempt is None
                or checked_attempt.status not in _AVAILABLE_ATTEMPT_STATUSES
                or any(value is None for value in available_values)
            ):
                raise _error("BACKTEST_REALIZATION_ROW_INVALID", "available_state")
            if (
                type(source_realization_payload_json) is not str
                or type(source_realization_payload_digest) is not str
                or type(realization_id) is not str
                or type(scoring_pnl) is not float
                or type(realized_loss) is not float
                or not math.isfinite(scoring_pnl)
                or not math.isfinite(realized_loss)
                or realized_loss != -scoring_pnl
            ):
                raise _error("BACKTEST_REALIZATION_ROW_INVALID", "financial_values")
            try:
                payload = json.loads(source_realization_payload_json)
            except json.JSONDecodeError:
                raise _error("BACKTEST_REALIZATION_ROW_INVALID", "source_payload") from None
            if (
                type(payload) is not dict
                or canonical_json(payload) != source_realization_payload_json
                or canonical_sha256_id(payload) != source_realization_payload_digest
                or source_realization_payload_digest != realization_id
            ):
                raise _error("BACKTEST_REALIZATION_ROW_INVALID", "source_payload")
        elif status is RealizationStatus.PENDING:
            if (
                checked_failure != REALIZATION_PENDING_CODE
                or checked_calculation is not None
                or checked_attempt is not None
                or any(value is not None for value in available_values)
            ):
                raise _error("BACKTEST_REALIZATION_ROW_INVALID", "pending_state")
        elif (
            checked_failure is None
            or any(value is not None for value in available_values)
            or (
                checked_attempt is not None
                and checked_attempt.status not in _FAILED_ATTEMPT_STATUSES
            )
        ):
            raise _error("BACKTEST_REALIZATION_ROW_INVALID", "failed_state")
        object.__setattr__(self, "schedule", schedule)
        object.__setattr__(self, "identity", identity)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "failure_code", checked_failure)
        object.__setattr__(self, "valuation_origin_id", valuation_origin_id)
        object.__setattr__(self, "portfolio_snapshot_id", portfolio_snapshot_id)
        object.__setattr__(self, "origin_market_snapshot_id", origin_market_snapshot_id)
        object.__setattr__(self, "terminal_market_snapshot_id", terminal_market_snapshot_id)
        object.__setattr__(
            self,
            "realization_calculation_id",
            None if checked_calculation is None else checked_calculation.calculation_id,
        )
        object.__setattr__(
            self,
            "realization_attempt_id",
            None if checked_attempt is None else checked_attempt.attempt_id,
        )
        object.__setattr__(self, "realization_id", realization_id)
        object.__setattr__(
            self,
            "source_realization_payload_json",
            source_realization_payload_json,
        )
        object.__setattr__(
            self,
            "source_realization_payload_digest",
            source_realization_payload_digest,
        )
        object.__setattr__(self, "scoring_pnl", scoring_pnl)
        object.__setattr__(self, "realized_loss", realized_loss)
        object.__setattr__(self, "row_id", canonical_sha256_id(self.canonical_payload()))

    def canonical_payload(self) -> dict[str, object]:
        return {
            **self.schedule.canonical_payload(),
            "failure_code": None if self.failure_code is None else self.failure_code.value,
            "origin_market_snapshot_id": self.origin_market_snapshot_id,
            "portfolio_snapshot_id": self.portfolio_snapshot_id,
            "realization_attempt_id": self.realization_attempt_id,
            "realization_calculation_id": self.realization_calculation_id,
            "realization_id": self.realization_id,
            "realization_policy_id": self.identity.realization_policy_id,
            "realization_run_type": self.identity.run_type.value,
            "realization_status": self.status.value,
            "realized_loss": self.realized_loss,
            "scoring_pnl": self.scoring_pnl,
            "source_realization_payload_digest": self.source_realization_payload_digest,
            "terminal_market_snapshot_id": self.terminal_market_snapshot_id,
            "valuation_origin_id": self.valuation_origin_id,
        }


def available_realization_row(
    child: object,
    attempt: object,
) -> RealizationLedgerRow:
    if type(child) is not RealizationChild or type(attempt) is not AttemptRecord:
        raise _error("BACKTEST_REALIZATION_ROW_INVALID", "child_attempt")
    return RealizationLedgerRow(
        schedule=child.schedule,
        identity=child.identity,
        status=RealizationStatus.AVAILABLE,
        failure_code=None,
        valuation_origin_id=child.valuation_origin_id,
        portfolio_snapshot_id=child.portfolio_snapshot_id,
        origin_market_snapshot_id=child.origin_market_snapshot_id,
        terminal_market_snapshot_id=child.terminal_market_snapshot_id,
        calculation=child.calculation,
        attempt=attempt,
        realization_id=child.realization_id,
        source_realization_payload_json=child.source_realization_payload_json,
        source_realization_payload_digest=child.source_realization_payload_digest,
        scoring_pnl=child.scoring_pnl,
        realized_loss=child.realized_loss,
    )


def pending_realization_row(
    protocol: object,
    schedule: object,
    origin: object,
    *,
    evaluated_at: object,
) -> RealizationLedgerRow:
    _, checked_schedule = _require_schedule(protocol, schedule)
    if type(origin) is not RetailValuationOrigin:
        raise _error("BACKTEST_REALIZATION_INPUT_INVALID", "origin")
    if origin.origin_date != checked_schedule.origin.forecast_origin_session:
        raise _error(REALIZATION_SCHEDULE_MISMATCH_CODE, "forecast_origin_session")
    evaluated = _instant(evaluated_at, field="evaluated_at")
    if evaluated >= _target_close(checked_schedule):
        raise _error("BACKTEST_REALIZATION_PENDING_INVALID", "evaluated_at")
    return RealizationLedgerRow(
        schedule=checked_schedule,
        identity=RealizationIdentity(
            schedule=checked_schedule.identity,
            realization_policy_id=_expected_policy(checked_schedule),
        ),
        status=RealizationStatus.PENDING,
        failure_code=REALIZATION_PENDING_CODE,
        valuation_origin_id=origin.valuation_origin_id,
        portfolio_snapshot_id=origin.portfolio_snapshot.portfolio_snapshot_id,
        origin_market_snapshot_id=origin.market_snapshot_id,
    )


def failed_realization_row(
    protocol: object,
    schedule: object,
    origin: object,
    failure_code: object,
    *,
    evaluated_at: object,
    calculation: object = None,
    attempt: object = None,
) -> RealizationLedgerRow:
    _, checked_schedule = _require_schedule(protocol, schedule)
    if type(origin) is not RetailValuationOrigin or type(failure_code) is not FailureCode:
        raise _error("BACKTEST_REALIZATION_INPUT_INVALID", "origin_failure")
    if origin.origin_date != checked_schedule.origin.forecast_origin_session:
        raise _error(REALIZATION_SCHEDULE_MISMATCH_CODE, "forecast_origin_session")
    if _instant(evaluated_at, field="evaluated_at") < _target_close(checked_schedule):
        raise _error("BACKTEST_REALIZATION_FAILURE_INVALID", "evaluated_at")
    return RealizationLedgerRow(
        schedule=checked_schedule,
        identity=RealizationIdentity(
            schedule=checked_schedule.identity,
            realization_policy_id=_expected_policy(checked_schedule),
        ),
        status=RealizationStatus.FAILED,
        failure_code=failure_code,
        valuation_origin_id=origin.valuation_origin_id,
        portfolio_snapshot_id=origin.portfolio_snapshot.portfolio_snapshot_id,
        origin_market_snapshot_id=origin.market_snapshot_id,
        calculation=calculation,
        attempt=attempt,
    )


def _gap_metrics(
    rows: tuple[RealizationLedgerRow, ...],
) -> tuple[int, tuple[int, ...], int]:
    gap_lengths: list[int] = []
    longest_available = 0
    for horizon in (1, 10):
        horizon_rows = tuple(
            row for row in rows if row.schedule.identity.horizon_sessions == horizon
        )
        gap_run = 0
        available_run = 0
        for row in horizon_rows:
            if row.status is RealizationStatus.AVAILABLE:
                if gap_run:
                    gap_lengths.append(gap_run)
                    gap_run = 0
                available_run += 1
                longest_available = max(longest_available, available_run)
            else:
                if available_run:
                    available_run = 0
                gap_run += 1
        if gap_run:
            gap_lengths.append(gap_run)
    return len(gap_lengths), tuple(gap_lengths), longest_available


@dataclass(frozen=True, slots=True, init=False)
class RealizationLedgerSnapshot:
    protocol_calculation_id: str
    evaluated_at: datetime
    rows: tuple[RealizationLedgerRow, ...]
    scheduled_count: int
    available_count: int
    pending_count: int
    failed_count: int
    gap_count: int
    gap_run_count: int
    gap_run_lengths: tuple[int, ...]
    longest_contiguous_segment: int
    ledger_snapshot_id: str

    def __init__(
        self,
        protocol: object,
        rows: object,
        *,
        evaluated_at: object,
    ) -> None:
        if (
            type(protocol) is not BacktestProtocolGraph
            or type(rows) is not tuple
            or any(type(row) is not RealizationLedgerRow for row in cast(tuple[object, ...], rows))
        ):
            raise _error("BACKTEST_REALIZATION_LEDGER_INVALID", "protocol_rows")
        typed_rows = cast(tuple[RealizationLedgerRow, ...], rows)
        expected = {
            (row.identity.horizon_sessions, row.identity.expected_schedule_index): row
            for row in protocol.schedule_rows
        }
        actual = {
            (
                row.schedule.identity.horizon_sessions,
                row.schedule.identity.expected_schedule_index,
            ): row
            for row in typed_rows
        }
        if (
            len(actual) != len(typed_rows)
            or set(actual) != set(expected)
            or any(actual[key].schedule != expected[key] for key in expected)
        ):
            raise _error("BACKTEST_REALIZATION_LEDGER_INVALID", "schedule_coverage")
        ordered = tuple(actual[key] for key in sorted(actual))
        for schedule_index in sorted({key[1] for key in actual}):
            pair = (actual[(1, schedule_index)], actual[(10, schedule_index)])
            if (
                len(
                    {
                        (
                            row.valuation_origin_id,
                            row.portfolio_snapshot_id,
                            row.origin_market_snapshot_id,
                        )
                        for row in pair
                    }
                )
                != 1
            ):
                raise _error("BACKTEST_REALIZATION_LEDGER_INVALID", "origin_scope")
        evaluated = _instant(evaluated_at, field="evaluated_at")
        if any(
            row.status is RealizationStatus.PENDING and evaluated >= _target_close(row.schedule)
            for row in ordered
        ):
            raise _error("BACKTEST_REALIZATION_LEDGER_INVALID", "stale_pending")
        available = sum(row.status is RealizationStatus.AVAILABLE for row in ordered)
        pending = sum(row.status is RealizationStatus.PENDING for row in ordered)
        failed = sum(row.status is RealizationStatus.FAILED for row in ordered)
        scheduled = len(ordered)
        if scheduled != available + pending + failed:
            raise _error("BACKTEST_REALIZATION_LEDGER_INVALID", "counts")
        gap_run_count, gap_run_lengths, longest = _gap_metrics(ordered)
        object.__setattr__(self, "protocol_calculation_id", protocol.calculation.calculation_id)
        object.__setattr__(self, "evaluated_at", evaluated)
        object.__setattr__(self, "rows", ordered)
        object.__setattr__(self, "scheduled_count", scheduled)
        object.__setattr__(self, "available_count", available)
        object.__setattr__(self, "pending_count", pending)
        object.__setattr__(self, "failed_count", failed)
        object.__setattr__(self, "gap_count", pending + failed)
        object.__setattr__(self, "gap_run_count", gap_run_count)
        object.__setattr__(self, "gap_run_lengths", gap_run_lengths)
        object.__setattr__(self, "longest_contiguous_segment", longest)
        object.__setattr__(
            self,
            "ledger_snapshot_id",
            canonical_sha256_id(self.canonical_payload()),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "available_count": self.available_count,
            "evaluated_at": self.evaluated_at,
            "failed_count": self.failed_count,
            "gap_count": self.gap_count,
            "gap_run_count": self.gap_run_count,
            "gap_run_lengths": list(self.gap_run_lengths),
            "ledger_policy_id": REALIZATION_LEDGER_POLICY_ID,
            "longest_contiguous_segment": self.longest_contiguous_segment,
            "pending_count": self.pending_count,
            "protocol_calculation_id": self.protocol_calculation_id,
            "rows": [row.canonical_payload() for row in self.rows],
            "scheduled_count": self.scheduled_count,
        }

    def rows_for_horizon(self, horizon_sessions: int) -> tuple[RealizationLedgerRow, ...]:
        if type(horizon_sessions) is not int or horizon_sessions not in {1, 10}:
            raise _error("BACKTEST_REALIZATION_LEDGER_INVALID", "horizon_sessions")
        return tuple(
            row for row in self.rows if row.schedule.identity.horizon_sessions == horizon_sessions
        )


__all__ = [
    "REALIZATION_LEDGER_POLICY_ID",
    "REALIZATION_PENDING_CODE",
    "REALIZATION_SCHEDULE_MISMATCH_CODE",
    "BacktestRealizationError",
    "RealizationChild",
    "RealizationLedgerRow",
    "RealizationLedgerSnapshot",
    "available_realization_row",
    "calculate_retail_realization_child",
    "failed_realization_row",
    "pending_realization_row",
]
