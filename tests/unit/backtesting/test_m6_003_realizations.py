from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from equity_risk_engine.backtesting.contracts import ForecastTimingMode
from equity_risk_engine.backtesting.protocol import (
    BacktestProtocolLockSpec,
    build_backtest_protocol,
)
from equity_risk_engine.backtesting.realizations import (
    REALIZATION_PENDING_CODE,
    BacktestRealizationError,
    RealizationLedgerRow,
    RealizationLedgerSnapshot,
    available_realization_row,
    calculate_retail_realization_child,
    failed_realization_row,
    pending_realization_row,
)
from equity_risk_engine.domain.calculation import AttemptRecord, RunType
from equity_risk_engine.domain.canonical import canonical_json
from equity_risk_engine.domain.provenance import HistoryOrigin
from equity_risk_engine.domain.vocabulary import (
    AttemptStatus,
    FailureCode,
    HistoricalMode,
    PortfolioMode,
)
from equity_risk_engine.models.contracts import ModelDescriptor, ModelFamily
from equity_risk_engine.valuation.retail import HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID
from tests.unit.backtesting.m6_comparison_fixtures import comparison_specs
from tests.unit.valuation.test_m2_006_retail_valuation import _origin_context, _snapshot


def _digest(character: str) -> str:
    return "sha256-" + character * 64


def _lock_spec() -> BacktestProtocolLockSpec:
    descriptors = tuple(
        ModelDescriptor(
            model_family=family,
            code_source_id="code-source",
            model_semantic_version=version,
        )
        for family, version in (
            (ModelFamily.DELTA_NORMAL, "1.0.0"),
            (ModelFamily.HISTORICAL_SIMULATION, "2.0.0"),
            (ModelFamily.FILTERED_HISTORICAL_SIMULATION, "2.0.0"),
            (ModelFamily.STUDENT_T, "2.0.0"),
        )
    )
    return BacktestProtocolLockSpec(
        candidate_descriptors=descriptors,
        retail_portfolio_scope_id=_digest("9"),
        currency="USD",
        provider_id="TIINGO",
        provider_policy_id="TIINGO_D111_V1",
        forecast_mode=ForecastTimingMode.HISTORICAL_REPLAY,
        numerical_execution_profile_id="numerical-profile",
        dependency_lock_id="dependency-lock",
        scoring_policy_id="D137_D138_SCORING_V1",
        bootstrap_policy_ids=("BERNOULLI_PARAMETRIC_BOOTSTRAP_V1",),
        multiplicity_policy_id="HOLM_FWER_5_PERCENT_BACKTEST_SCORE_FAMILY_V1",
        regime_policy_id="BROAD_US_EQUITY_BENCHMARK_VOLATILITY_REGIMES_V1",
        realization_policy_ids=(HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID),
        comparison_registry=comparison_specs(),
    )


def _protocol() -> Any:
    return build_backtest_protocol(
        start_date=date(2026, 6, 29),
        end_date=date(2026, 6, 29),
        portfolio_mode=PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH,
        historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        provider_vintage_domain_id=_digest("a"),
        semantic_root_seed=73,
        lock_spec=_lock_spec(),
        locked_at=datetime(2026, 1, 1, tzinfo=UTC),
        code_source_id="code-source",
        configuration_id="configuration",
    )


def _completed_attempt(calculation_id: str, *, suffix: int) -> AttemptRecord:
    attempt_id = f"10000000-0000-4000-8000-{suffix:012d}"
    created = datetime(2026, 7, 20, tzinfo=UTC)
    return (
        AttemptRecord.create(calculation_id, attempt_id, created)
        .transition(AttemptStatus.RUNNING, created + timedelta(minutes=1))
        .transition(AttemptStatus.COMPLETED, created + timedelta(minutes=2))
    )


def _children(fixture: dict[str, Any]) -> tuple[Any, Any, Any, Any]:
    protocol = _protocol()
    origin = _origin_context(fixture)
    one_snapshot = _snapshot(
        fixture,
        cutoff_date=date(2026, 6, 29),
        include_from=date(2026, 6, 26),
        one_session_actions=True,
    )
    ten_snapshot = _snapshot(
        fixture,
        cutoff_date=date(2026, 7, 13),
        include_from=date(2026, 6, 26),
        ten_session_action=True,
    )
    one = calculate_retail_realization_child(
        protocol,
        protocol.rows_for_horizon(1)[0],
        origin,
        one_snapshot,
        code_source_id="code-source",
        configuration_id="configuration",
    )
    ten = calculate_retail_realization_child(
        protocol,
        protocol.rows_for_horizon(10)[0],
        origin,
        ten_snapshot,
        code_source_id="code-source",
        configuration_id="configuration",
    )
    return protocol, origin, one, ten


def test_horizon_children_preserve_exact_source_values_payloads_and_run_types(
    m2_006_fixture: dict[str, Any],
) -> None:
    _, _, one, ten = _children(m2_006_fixture)

    assert one.scoring_pnl == 10.0
    assert one.realized_loss == -10.0
    assert one.realization_id == m2_006_fixture["expected_ids"]["one_session_realization_id"]
    assert one.source_realization_payload_digest == one.realization_id
    assert canonical_json(one.source_payload()) == canonical_json(
        one.source_realization.canonical_payload()
    )
    assert one.calculation.run_type is RunType.HPL_REALIZATION

    assert ten.scoring_pnl == 20.0
    assert ten.realized_loss == -20.0
    assert ten.realization_id == m2_006_fixture["expected_ids"]["ten_session_realization_id"]
    assert ten.source_realization_payload_digest == ten.realization_id
    assert canonical_json(ten.source_payload()) == canonical_json(
        ten.source_realization.canonical_payload()
    )
    assert ten.calculation.run_type is RunType.TOTAL_RETURN_REALIZATION
    assert one.calculation.calculation_id != ten.calculation.calculation_id


def test_one_realization_row_is_model_independent_and_available_rows_are_sealed_children(
    m2_006_fixture: dict[str, Any],
) -> None:
    protocol, _, one, _ = _children(m2_006_fixture)
    row = available_realization_row(
        one, _completed_attempt(one.calculation.calculation_id, suffix=1)
    )

    assert row.schedule == protocol.rows_for_horizon(1)[0]
    assert row.realization_calculation_id == one.calculation.calculation_id
    assert row.realization_id == one.realization_id
    assert "model_id" not in row.canonical_payload()
    assert "evaluation_method" not in row.canonical_payload()


def test_pending_target_becomes_a_new_available_snapshot_without_mutating_predecessor(
    m2_006_fixture: dict[str, Any],
) -> None:
    protocol, origin, one, ten = _children(m2_006_fixture)
    one_schedule = protocol.rows_for_horizon(1)[0]
    ten_schedule = protocol.rows_for_horizon(10)[0]
    first = RealizationLedgerSnapshot(
        protocol,
        (
            pending_realization_row(
                protocol,
                one_schedule,
                origin,
                evaluated_at=datetime(2026, 6, 27, tzinfo=UTC),
            ),
            pending_realization_row(
                protocol,
                ten_schedule,
                origin,
                evaluated_at=datetime(2026, 6, 27, tzinfo=UTC),
            ),
        ),
        evaluated_at=datetime(2026, 6, 27, tzinfo=UTC),
    )
    second = RealizationLedgerSnapshot(
        protocol,
        (
            available_realization_row(
                one,
                _completed_attempt(one.calculation.calculation_id, suffix=2),
            ),
            pending_realization_row(
                protocol,
                ten_schedule,
                origin,
                evaluated_at=datetime(2026, 7, 1, tzinfo=UTC),
            ),
        ),
        evaluated_at=datetime(2026, 7, 1, tzinfo=UTC),
    )
    final = RealizationLedgerSnapshot(
        protocol,
        (
            second.rows_for_horizon(1)[0],
            available_realization_row(
                ten,
                _completed_attempt(ten.calculation.calculation_id, suffix=3),
            ),
        ),
        evaluated_at=datetime(2026, 7, 14, tzinfo=UTC),
    )

    assert (first.available_count, first.pending_count, first.gap_count) == (0, 2, 2)
    assert first.gap_run_count == 2
    assert first.gap_run_lengths == (1, 1)
    assert (second.available_count, second.pending_count, second.failed_count) == (1, 1, 0)
    assert second.longest_contiguous_segment == 1
    assert final.available_count == 2
    assert final.gap_count == 0
    assert first.rows[0].failure_code == REALIZATION_PENDING_CODE
    assert first.rows[0].realization_calculation_id is None
    assert len({first.ledger_snapshot_id, second.ledger_snapshot_id, final.ledger_snapshot_id}) == 3


def test_terminal_failure_retains_exact_upstream_code_and_never_fabricates_values(
    m2_006_fixture: dict[str, Any],
) -> None:
    protocol = _protocol()
    origin = _origin_context(m2_006_fixture)
    schedule = protocol.rows_for_horizon(10)[0]
    row = failed_realization_row(
        protocol,
        schedule,
        origin,
        FailureCode("REALIZATION_PRICE_GRID_INCOMPLETE"),
        evaluated_at=datetime(2026, 7, 14, tzinfo=UTC),
    )

    assert row.failure_code == FailureCode("REALIZATION_PRICE_GRID_INCOMPLETE")
    assert row.realization_calculation_id is None
    assert row.realization_id is None
    assert row.scoring_pnl is None
    assert row.realized_loss is None


def test_realization_schedule_and_time_boundaries_fail_closed(
    m2_006_fixture: dict[str, Any],
) -> None:
    protocol = _protocol()
    other = build_backtest_protocol(
        start_date=date(2026, 6, 30),
        end_date=date(2026, 6, 30),
        portfolio_mode=PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH,
        historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        provider_vintage_domain_id=_digest("a"),
        semantic_root_seed=73,
        lock_spec=_lock_spec(),
        locked_at=datetime(2026, 1, 1, tzinfo=UTC),
        code_source_id="code-source",
        configuration_id="configuration",
    )
    origin = _origin_context(m2_006_fixture)

    with pytest.raises(BacktestRealizationError, match="REALIZATION_SCHEDULE_MISMATCH"):
        pending_realization_row(
            protocol,
            other.rows_for_horizon(1)[0],
            origin,
            evaluated_at=datetime(2026, 6, 27, tzinfo=UTC),
        )
    with pytest.raises(BacktestRealizationError, match="BACKTEST_REALIZATION_PENDING_INVALID"):
        pending_realization_row(
            protocol,
            protocol.rows_for_horizon(1)[0],
            origin,
            evaluated_at=datetime(2026, 6, 30, tzinfo=UTC),
        )
    with pytest.raises(BacktestRealizationError, match="BACKTEST_REALIZATION_FAILURE_INVALID"):
        failed_realization_row(
            protocol,
            protocol.rows_for_horizon(10)[0],
            origin,
            FailureCode("REALIZATION_PRICE_GRID_INCOMPLETE"),
            evaluated_at=datetime(2026, 7, 1, tzinfo=UTC),
        )


def test_ledger_requires_exact_complete_uncompressed_schedule(
    m2_006_fixture: dict[str, Any],
) -> None:
    protocol, origin, _, _ = _children(m2_006_fixture)
    only_one = pending_realization_row(
        protocol,
        protocol.rows_for_horizon(1)[0],
        origin,
        evaluated_at=datetime(2026, 6, 27, tzinfo=UTC),
    )
    with pytest.raises(BacktestRealizationError, match="schedule_coverage"):
        RealizationLedgerSnapshot(
            protocol,
            (only_one,),
            evaluated_at=datetime(2026, 6, 27, tzinfo=UTC),
        )

    ten = pending_realization_row(
        protocol,
        protocol.rows_for_horizon(10)[0],
        origin,
        evaluated_at=datetime(2026, 6, 27, tzinfo=UTC),
    )
    wrong_scope = RealizationLedgerRow(
        schedule=ten.schedule,
        identity=ten.identity,
        status=ten.status,
        failure_code=ten.failure_code,
        valuation_origin_id=ten.valuation_origin_id,
        portfolio_snapshot_id=ten.portfolio_snapshot_id,
        origin_market_snapshot_id=_digest("f"),
    )
    with pytest.raises(BacktestRealizationError, match="origin_scope"):
        RealizationLedgerSnapshot(
            protocol,
            (only_one, wrong_scope),
            evaluated_at=datetime(2026, 6, 27, tzinfo=UTC),
        )
