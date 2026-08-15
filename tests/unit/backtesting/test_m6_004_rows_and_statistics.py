from __future__ import annotations

import math
from datetime import date, timedelta

import pytest

from equity_risk_engine.backtesting.contracts import (
    ForecastIdentity,
    ObservationIdentity,
    ScheduleIdentity,
)
from equity_risk_engine.backtesting.one_session import (
    BacktestStatisticError,
    OneSessionRowInput,
    OneSessionSeries,
    ScreenClassification,
    clopper_pearson_interval,
    coverage_diagnostics,
    evaluate_one_session_row,
    likelihood_ratio_values,
    score_summary,
    severity_summary,
    stationary_block_lengths,
    transition_counts,
)
from equity_risk_engine.domain.vocabulary import ResultAvailability
from equity_risk_engine.models.contracts import EvaluationMethod

_PROTOCOL_ID = "sha256-" + "3" * 64
_MODEL_ID = "model-sha256-" + "4" * 64


def _identity(index: int, confidence: float = 0.99) -> ObservationIdentity:
    schedule = ScheduleIdentity(
        protocol_calculation_id=_PROTOCOL_ID,
        horizon_sessions=1,
        expected_schedule_index=index,
    )
    forecast = ForecastIdentity(
        schedule=schedule,
        model_id=_MODEL_ID,
        evaluation_method=EvaluationMethod.ANALYTICAL,
    )
    return ObservationIdentity(forecast=forecast, confidence_level=confidence)


def _row(
    index: int,
    *,
    pnl: float,
    raw_var: float = 10.0,
    confidence: float = 0.99,
    raw_es: float | None = 12.0,
) -> OneSessionRowInput:
    return OneSessionRowInput(
        identity=_identity(index, confidence),
        target_session=date(2026, 1, 2) + timedelta(days=index),
        scoring_pnl=pnl,
        raw_var=raw_var,
        public_var=max(0.0, raw_var),
        predictive_mass_above=1.0 - confidence,
        predictive_mass_at=0.0,
        predictive_boundary_weight=None,
        raw_es=None if confidence == 0.95 else raw_es,
        public_es=(None if confidence == 0.95 or raw_es is None else max(0.0, raw_es)),
    )


def _series(
    rows: tuple[OneSessionRowInput, ...],
    expected: tuple[int, ...] | None = None,
) -> OneSessionSeries:
    metrics = tuple(evaluate_one_session_row(row, root_seed=101) for row in rows)
    default_start = rows[0].identity.forecast.schedule.expected_schedule_index
    default_stop = rows[-1].identity.forecast.schedule.expected_schedule_index + 1
    return OneSessionSeries(
        expected_schedule_indices=(
            expected if expected is not None else tuple(range(default_start, default_stop))
        ),
        rows=metrics,
    )


def test_row_preserves_raw_public_divergence_and_positive_loss_convention() -> None:
    result = evaluate_one_session_row(
        _row(0, pnl=0.0, raw_var=-1.0, confidence=0.95, raw_es=None),
        root_seed=9,
    )

    assert result.realized_loss == 0.0
    assert math.copysign(1.0, result.realized_loss) == 1.0
    assert result.model_exception is True
    assert result.public_limit_breach is False
    assert result.excess_loss == 1.0
    assert result.loss_to_var_ratio is None
    assert result.quantile_score == pytest.approx(0.95)
    assert result.fz0_score is None


def test_boundary_tie_draw_is_exact_reproducible_and_retained() -> None:
    source = OneSessionRowInput(
        identity=_identity(1, 0.975),
        target_session=date(2026, 1, 5),
        scoring_pnl=-10.0,
        raw_var=10.0,
        public_var=10.0,
        predictive_mass_above=0.015,
        predictive_mass_at=0.02,
        predictive_boundary_weight=0.5,
        raw_es=12.0,
        public_es=12.0,
    )
    first = evaluate_one_session_row(source, root_seed=123)
    second = evaluate_one_session_row(source, root_seed=123)

    assert first == second
    assert first.model_exception is False
    assert first.inclusive_exception is True
    assert first.coverage_exception is (first.boundary_uniform < 0.5)  # type: ignore[operator]
    assert first.boundary_stream_manifest_id is not None
    assert first.boundary_draw_evidence is not None
    assert first.boundary_draw_evidence.stream.semantic_key.paired_scope_id is None
    assert first.boundary_tail_weight == 0.5
    assert first.fz0_score == pytest.approx(10.0 / 12.0 + math.log(12.0) - 1.0)
    assert first.z2_term == pytest.approx(1.0 - 0.5 * 10.0 / (0.025 * 12.0))
    assert [code.value for code in first.finding_codes] == ["BACKTEST_QUANTILE_BOUNDARY_TIE"]


def test_predictive_mass_and_es_contracts_fail_closed() -> None:
    invalid_mass = OneSessionRowInput(
        identity=_identity(0),
        target_session=date(2026, 1, 2),
        scoring_pnl=-1.0,
        raw_var=10.0,
        public_var=10.0,
        predictive_mass_above=0.02,
        predictive_mass_at=0.0,
        predictive_boundary_weight=None,
        raw_es=12.0,
        public_es=12.0,
    )
    with pytest.raises(BacktestStatisticError, match="BACKTEST_PREDICTIVE_MASS_INVALID"):
        evaluate_one_session_row(invalid_mass, root_seed=1)

    with pytest.raises(BacktestStatisticError, match="BACKTEST_FORECAST_RISK_INVALID"):
        evaluate_one_session_row(_row(0, pnl=-1.0, raw_var=10.0, raw_es=9.0), root_seed=1)

    nonpositive = evaluate_one_session_row(
        _row(0, pnl=1.0, raw_var=-2.0, raw_es=-1.0),
        root_seed=1,
    )
    assert nonpositive.fz0_score is None
    assert nonpositive.z2_term is None
    assert nonpositive.es_reason_code is not None
    assert nonpositive.es_reason_code.value == "NOT_APPLICABLE_NONPOSITIVE_ES"


def test_exact_interval_and_gap_aware_transition_math() -> None:
    zero = clopper_pearson_interval(0, 20, confidence_level=0.95)
    all_success = clopper_pearson_interval(20, 20, confidence_level=0.95)
    assert zero.lower == 0.0
    assert zero.upper == pytest.approx(1.0 - 0.025 ** (1.0 / 20.0))
    assert all_success.lower == pytest.approx(0.025 ** (1.0 / 20.0))
    assert all_success.upper == 1.0

    counts = transition_counts((False, True, True, False), (0, 1, 2, 4))
    assert (counts.n00, counts.n01, counts.n10, counts.n11) == (0, 1, 0, 1)
    assert counts.adjacent_count == 2


def test_likelihood_ratio_zero_all_and_sparse_sequences_are_explicit() -> None:
    zero = likelihood_ratio_values(
        (False,) * 10,
        tuple(range(10)),
        tail_probability=0.01,
    )
    assert zero.lr_uc > 0.0
    assert zero.lr_ind is None
    assert zero.lr_cc is None
    assert zero.independence_reason_code is not None
    assert zero.independence_reason_code.value == "NOT_APPLICABLE_NO_EXCEPTION_STATE_VARIATION"

    reference = likelihood_ratio_values(
        (False,) * 10,
        tuple(range(10)),
        tail_probability=0.01,
        reference_replication=True,
    )
    assert reference.lr_ind == 0.0
    assert reference.lr_cc == reference.lr_uc

    sparse = likelihood_ratio_values(
        (False, True, True, False),
        (0, 1, 2, 4),
        tail_probability=0.1,
    )
    assert sparse.transition_counts.adjacent_count == 2
    assert sparse.lr_ind is not None


def test_small_or_gapped_series_keeps_primary_inference_unavailable() -> None:
    complete = _series(tuple(_row(i, pnl=-1.0) for i in range(5)))
    coverage = coverage_diagnostics(complete, root_seed=5)
    assert coverage.lr_uc_screen.availability is ResultAvailability.NOT_APPLICABLE
    assert coverage.lr_uc_screen.classification is ScreenClassification.INSUFFICIENT_OR_SENSITIVE

    gapped = _series(
        (_row(0, pnl=-11.0), _row(2, pnl=-1.0)),
        expected=(0, 1, 2),
    )
    assert gapped.is_complete_consecutive is False
    assert coverage_diagnostics(gapped, root_seed=5).lr_cc_screen.availability is (
        ResultAvailability.NOT_APPLICABLE
    )


def test_scores_severity_and_integer_block_policy_match_hand_values() -> None:
    series = _series(
        (
            _row(0, pnl=-12.0),
            _row(1, pnl=-13.0),
            _row(2, pnl=-1.0),
            _row(3, pnl=-14.0),
        )
    )
    severity = severity_summary(series)
    scores = score_summary(series)

    assert severity.exception_count == 3
    assert severity.exception_run_count == 2
    assert severity.longest_exception_run == 2
    assert severity.inter_exception_durations == (1, 2)
    assert severity.excess_loss_total == 9.0
    assert severity.breach_ratio_mean == pytest.approx((1.2 + 1.3 + 1.4) / 3.0)
    assert scores.quantile_score_mean == pytest.approx(
        sum(row.quantile_score for row in series.rows) / 4.0
    )
    assert stationary_block_lengths(250) == (4, 7, 14)
