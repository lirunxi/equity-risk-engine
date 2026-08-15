from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any, cast

import pytest

import equity_risk_engine.backtesting.one_session as one_session_module
from equity_risk_engine.backtesting.contracts import (
    ForecastIdentity,
    ObservationIdentity,
    ScheduleIdentity,
)
from equity_risk_engine.backtesting.one_session import (
    CalibrationEvidenceInterpretation,
    ExpectedTargetSession,
    OneSessionEvidenceClass,
    OneSessionRowInput,
    OneSessionRowMetrics,
    OneSessionSeries,
    PairedScoreComparison,
    PairedScorePlan,
    ScreenClassification,
    SpyLogReturnObservation,
    SpyRegimeAssignment,
    VolatilityRegime,
    apply_holm_family,
    assign_spy_regime,
    build_rolling_views,
    calibrate_spy_regime_definition,
    classify_one_session_evidence,
    compare_paired_scores,
    evaluate_one_session_row,
    interpret_calibration_evidence,
    summarize_regimes,
)
from equity_risk_engine.backtesting.protocol import BacktestProtocolGraph
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_SUPPORT_START,
    MarketSession,
    USEquitiesCalendar,
)
from equity_risk_engine.domain.vocabulary import FindingCode, ResultAvailability
from equity_risk_engine.models.contracts import EvaluationMethod
from tests.unit.backtesting.m6_comparison_fixtures import comparison_protocol

_PROTOCOL_ID = "sha256-" + "5" * 64
_CANDIDATE_MODEL = "model-sha256-" + "6" * 64


def _metrics(
    index: int,
    *,
    model_id: str = _CANDIDATE_MODEL,
    pnl: float = -1.0,
) -> OneSessionRowMetrics:
    schedule = ScheduleIdentity(
        protocol_calculation_id=_PROTOCOL_ID,
        horizon_sessions=1,
        expected_schedule_index=index,
    )
    forecast = ForecastIdentity(
        schedule=schedule,
        model_id=model_id,
        evaluation_method=EvaluationMethod.ANALYTICAL,
    )
    source = OneSessionRowInput(
        identity=ObservationIdentity(forecast=forecast, confidence_level=0.95),
        target_session=date(2025, 1, 1) + timedelta(days=index),
        scoring_pnl=pnl,
        raw_var=10.0,
        public_var=10.0,
        predictive_mass_above=0.05,
        predictive_mass_at=0.0,
        predictive_boundary_weight=None,
    )
    return evaluate_one_session_row(source, root_seed=41)


def _return_observation(
    session: date,
    *,
    source_index: int | None = None,
    available_at: datetime | None = None,
) -> SpyLogReturnObservation:
    calendar = USEquitiesCalendar() if source_index is None or available_at is None else None
    resolved_index = source_index
    if resolved_index is None:
        assert calendar is not None
        resolved_index = (
            len(calendar.sessions_in_range(US_EQUITIES_CALENDAR_SUPPORT_START, session)) - 1
        )
    resolved_available_at = available_at
    if resolved_available_at is None:
        assert calendar is not None
        resolved_available_at = calendar.session(session).close_at
    alternating = -1.0 if resolved_index % 2 else 1.0
    magnitude = 0.001 + (resolved_index % 37) * 0.0001
    return SpyLogReturnObservation(
        source_schedule_index=resolved_index,
        session=session,
        log_return=alternating * magnitude,
        available_at=resolved_available_at,
        source_observation_id=f"sha256-{resolved_index + 1:064x}",
    )


def _return_observations(
    sessions: tuple[MarketSession, ...],
) -> tuple[SpyLogReturnObservation, ...]:
    if not sessions:
        return ()
    calendar = USEquitiesCalendar()
    first_index = (
        len(
            calendar.sessions_in_range(
                US_EQUITIES_CALENDAR_SUPPORT_START,
                sessions[0].session_date,
            )
        )
        - 1
    )
    return tuple(
        _return_observation(
            item.session_date,
            source_index=first_index + position,
            available_at=item.close_at,
        )
        for position, item in enumerate(sessions)
    )


def _paired_metrics(
    protocol: BacktestProtocolGraph,
    index: int,
    *,
    comparison_id: str,
    candidate: bool,
    pnl: float,
) -> OneSessionRowMetrics:
    locked = protocol.lock_spec.comparison_by_id(comparison_id)
    identity = locked.candidate_identity if candidate else locked.challenger_identity
    schedule = protocol.rows_for_horizon(1)[index]
    source = OneSessionRowInput(
        identity=ObservationIdentity(
            forecast=ForecastIdentity(
                schedule=schedule.identity,
                model_id=identity.model_id,
                evaluation_method=identity.evaluation_method,
            ),
            confidence_level=locked.confidence_level,
        ),
        target_session=schedule.target_session,
        scoring_pnl=pnl,
        raw_var=10.0,
        public_var=10.0,
        predictive_mass_above=1.0 - locked.confidence_level,
        predictive_mass_at=0.0,
        predictive_boundary_weight=None,
        raw_es=12.0,
        public_es=12.0,
    )
    return evaluate_one_session_row(source, root_seed=protocol.semantic_root_seed)


def test_rolling_views_use_expected_index_and_do_not_compress_a_gap() -> None:
    expected = tuple(range(61))
    targets = tuple(
        ExpectedTargetSession(index, date(2025, 1, 1) + timedelta(days=index)) for index in expected
    )
    rows = tuple(_metrics(index) for index in expected if index != 30)
    series = OneSessionSeries(expected, rows)

    views = build_rolling_views(series, targets, root_seed=10)
    sixty, two_fifty = views
    assert sixty.window_size == 60
    assert len(sixty.windows) == 2
    assert all(item.availability is ResultAvailability.NOT_APPLICABLE for item in sixty.windows)
    assert all(item.reason_code == FindingCode("INCOMPLETE_WINDOW") for item in sixty.windows)
    assert [item.effective_observation_count for item in sixty.windows] == [59, 59]
    assert two_fifty.windows == ()

    complete_rows = tuple(_metrics(index) for index in range(60))
    complete = OneSessionSeries(tuple(range(60)), complete_rows)
    complete_view = build_rolling_views(complete, targets[:60], root_seed=10)[0]
    assert complete_view.windows[0].availability is ResultAvailability.AVAILABLE
    assert complete_view.windows[0].metrics is not None
    assert complete_view.windows[0].metrics.coverage_diagnostics is None


def test_spy_regime_definition_is_frozen_hashed_and_excludes_future_data() -> None:
    calendar = USEquitiesCalendar()
    sessions = calendar.sessions_in_range(date(2017, 1, 3), date(2021, 12, 31))
    observations = _return_observations(sessions[:809])
    first_evaluation = sessions[809].session_date
    frozen_at = observations[-1].available_at
    opened_at = sessions[809].open_at
    definition = calibrate_spy_regime_definition(
        observations,
        first_evaluation_session=first_evaluation,
        frozen_at=frozen_at,
        holdout_opened_at=opened_at,
    )
    future = _return_observation(first_evaluation)
    repeated = calibrate_spy_regime_definition(
        (*observations, future),
        first_evaluation_session=first_evaluation,
        frozen_at=frozen_at,
        holdout_opened_at=opened_at,
    )

    assert definition == repeated
    assert definition.calibration_observation_count == 750
    assert definition.lower_threshold <= definition.upper_threshold
    assert definition.regime_definition_id.startswith("sha256-")
    with pytest.raises(ValueError, match="BACKTEST_REGIME_CALIBRATION_LOOKAHEAD"):
        calibrate_spy_regime_definition(
            observations,
            first_evaluation_session=first_evaluation,
            frozen_at=opened_at,
            holdout_opened_at=opened_at,
        )


def test_forecast_time_regime_uses_exact_preceding_window_and_never_repairs_missing() -> None:
    calendar = USEquitiesCalendar()
    sessions = calendar.sessions_in_range(date(2017, 1, 3), date(2025, 12, 31))
    calibration = _return_observations(sessions[:809])
    first_evaluation = sessions[809]
    definition = calibrate_spy_regime_definition(
        calibration,
        first_evaluation_session=first_evaluation.session_date,
        frozen_at=calibration[-1].available_at,
        holdout_opened_at=first_evaluation.open_at,
    )
    origin_position = 1_600
    origin = sessions[origin_position]
    target = sessions[origin_position + 1]
    reference = _return_observations(sessions[origin_position - 60 : origin_position])
    cutoff = origin.close_at
    assignment = assign_spy_regime(
        definition,
        reference,
        forecast_expected_schedule_index=0,
        forecast_origin_session=origin.session_date,
        target_session=target.session_date,
        forecast_information_cutoff_at=cutoff,
    )
    late_future = SpyLogReturnObservation(
        source_schedule_index=reference[-1].source_schedule_index + 1,
        session=origin.session_date,
        log_return=99.0,
        available_at=cutoff,
        source_observation_id="sha256-" + "f" * 64,
    )
    future_rejected = assign_spy_regime(
        definition,
        (*reference, late_future),
        forecast_expected_schedule_index=0,
        forecast_origin_session=origin.session_date,
        target_session=target.session_date,
        forecast_information_cutoff_at=cutoff,
    )

    assert assignment.availability is ResultAvailability.AVAILABLE
    assert assignment.expected_schedule_index == 0
    assert assignment.regime in set(VolatilityRegime)
    assert assignment.reference_observation_count == 60
    assert assignment.reference_window_checksum is not None
    assert future_rejected.availability is ResultAvailability.NOT_APPLICABLE

    missing = assign_spy_regime(
        definition,
        reference[:-1],
        forecast_expected_schedule_index=0,
        forecast_origin_session=origin.session_date,
        target_session=target.session_date,
        forecast_information_cutoff_at=cutoff,
    )
    assert missing.availability is ResultAvailability.NOT_APPLICABLE
    assert missing.regime is None
    assert missing.reference_observation_count == 59

    bad_index = replace(
        reference[10], source_schedule_index=reference[10].source_schedule_index + 1
    )
    nonconsecutive = assign_spy_regime(
        definition,
        (*reference[:10], bad_index, *reference[11:]),
        forecast_expected_schedule_index=0,
        forecast_origin_session=origin.session_date,
        target_session=target.session_date,
        forecast_information_cutoff_at=cutoff,
    )
    assert nonconsecutive.availability is ResultAvailability.NOT_APPLICABLE

    lookahead_cutoff = assign_spy_regime(
        definition,
        reference,
        forecast_expected_schedule_index=0,
        forecast_origin_session=origin.session_date,
        target_session=target.session_date,
        forecast_information_cutoff_at=cutoff + timedelta(minutes=1),
    )
    assert lookahead_cutoff.availability is ResultAvailability.NOT_APPLICABLE

    wrong_scope = replace(reference[10], reference_symbol="QQQ")
    scope_mismatch = assign_spy_regime(
        definition,
        (*reference[:10], wrong_scope, *reference[11:]),
        forecast_expected_schedule_index=0,
        forecast_origin_session=origin.session_date,
        target_session=target.session_date,
        forecast_information_cutoff_at=cutoff,
    )
    assert scope_mismatch.availability is ResultAvailability.NOT_APPLICABLE


def test_paired_scores_require_locked_row_and_holm_exact_complete_family(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(one_session_module, "SCORE_REPLICATION_LADDER", (2, 4))
    protocol = comparison_protocol(
        origin_count=3,
        confidence_level=0.975,
        include_second_one_session=True,
        semantic_root_seed=17,
    )
    candidate = tuple(
        _paired_metrics(
            protocol,
            index,
            comparison_id="ONE_SESSION_FHS_VS_HS",
            candidate=True,
            pnl=-1.0,
        )
        for index in (0, 2)
    )
    challenger = tuple(
        _paired_metrics(
            protocol,
            index,
            comparison_id="ONE_SESSION_FHS_VS_HS",
            candidate=False,
            pnl=-2.0,
        )
        for index in range(3)
    )
    comparison = compare_paired_scores(
        PairedScorePlan(
            protocol=protocol,
            comparison_id="ONE_SESSION_FHS_VS_HS",
            expected_schedule_indices=(0, 1, 2),
            candidate_rows=candidate,
            challenger_rows=challenger,
        ),
        root_seed=17,
    )

    assert comparison.common_schedule_indices == (0, 2)
    assert comparison.candidate_omitted_indices == (1,)
    assert comparison.screen.availability is ResultAvailability.NOT_APPLICABLE
    assert comparison.raw_p_value is None
    assert comparison.raw_p_value is comparison.screen.p_value
    with pytest.raises(TypeError, match="raw_p_value"):
        replace(cast(Any, comparison), raw_p_value=0.01)
    assert all(item.stream_manifest is None for item in comparison.uncertainty)
    with pytest.raises(ValueError, match="BACKTEST_PAIRED_SCOPE_MISMATCH"):
        compare_paired_scores(
            PairedScorePlan(
                protocol=protocol,
                comparison_id="ONE_SESSION_STUDENT_T_VS_DELTA_NORMAL",
                expected_schedule_indices=(0, 1, 2),
                candidate_rows=candidate,
                challenger_rows=challenger,
            ),
            root_seed=17,
        )

    family_protocol = comparison_protocol(
        origin_count=250,
        confidence_level=0.975,
        include_second_one_session=True,
        semantic_root_seed=17,
    )

    def available_comparison(comparison_id: str) -> PairedScoreComparison:
        expected = tuple(range(250))
        return compare_paired_scores(
            PairedScorePlan(
                protocol=family_protocol,
                comparison_id=comparison_id,
                expected_schedule_indices=expected,
                candidate_rows=tuple(
                    _paired_metrics(
                        family_protocol,
                        index,
                        comparison_id=comparison_id,
                        candidate=True,
                        pnl=-1.0,
                    )
                    for index in expected
                ),
                challenger_rows=tuple(
                    _paired_metrics(
                        family_protocol,
                        index,
                        comparison_id=comparison_id,
                        candidate=False,
                        pnl=-2.0,
                    )
                    for index in expected
                ),
            ),
            root_seed=17,
        )

    family_inputs = (
        available_comparison("ONE_SESSION_FHS_VS_HS"),
        available_comparison("ONE_SESSION_STUDENT_T_VS_DELTA_NORMAL"),
    )
    assert all(row.raw_p_value == row.screen.p_value for row in family_inputs)
    assert tuple(row.raw_p_value for row in family_inputs) == pytest.approx((0.2, 0.2))
    family = apply_holm_family(family_protocol, family_inputs)
    assert family.availability is ResultAvailability.AVAILABLE
    assert tuple(item.adjusted_p_value for item in family.comparisons) == pytest.approx((0.4, 0.4))
    assert not hasattr(family, "decision")
    with pytest.raises(ValueError, match="BACKTEST_HOLM_FAMILY_INCOMPLETE"):
        apply_holm_family(family_protocol, family_inputs[:1])
    with pytest.raises(ValueError, match="BACKTEST_HOLM_FAMILY_INCOMPLETE"):
        apply_holm_family(family_protocol, (*family_inputs, family_inputs[0]))
    with pytest.raises(ValueError, match="BACKTEST_HOLM_FAMILY_INCOMPLETE"):
        apply_holm_family(
            family_protocol,
            (
                replace(
                    family_inputs[0],
                    comparison_identity_id="sha256-" + "0" * 64,
                ),
                family_inputs[1],
            ),
        )


def test_evidence_boundaries_and_cautious_interpretation_are_closed() -> None:
    assert classify_one_session_evidence(249) is OneSessionEvidenceClass.DESCRIPTIVE_ONLY
    assert classify_one_session_evidence(250) is (
        OneSessionEvidenceClass.RESEARCH_INFERENCE_LIMITED_POWER
    )
    assert classify_one_session_evidence(999) is (
        OneSessionEvidenceClass.RESEARCH_INFERENCE_LIMITED_POWER
    )
    assert classify_one_session_evidence(1_000) is (
        OneSessionEvidenceClass.PROMOTION_SAMPLE_ELIGIBLE
    )
    with pytest.raises(ValueError, match="BACKTEST_EVIDENCE_NO_COMMON_OBSERVATIONS"):
        classify_one_session_evidence(0)

    rows = tuple(_metrics(index) for index in range(3))
    series = OneSessionSeries(tuple(range(3)), rows)
    protocol = comparison_protocol(
        origin_count=3,
        confidence_level=0.975,
        semantic_root_seed=3,
    )
    base = compare_paired_scores(
        PairedScorePlan(
            protocol=protocol,
            comparison_id="ONE_SESSION_FHS_VS_HS",
            expected_schedule_indices=tuple(range(3)),
            candidate_rows=tuple(
                _paired_metrics(
                    protocol,
                    index,
                    comparison_id="ONE_SESSION_FHS_VS_HS",
                    candidate=True,
                    pnl=-1.0,
                )
                for index in range(3)
            ),
            challenger_rows=tuple(
                _paired_metrics(
                    protocol,
                    index,
                    comparison_id="ONE_SESSION_FHS_VS_HS",
                    candidate=False,
                    pnl=-1.0,
                )
                for index in range(3)
            ),
        ),
        root_seed=3,
    ).screen
    green = replace(
        base,
        availability=ResultAvailability.AVAILABLE,
        classification=ScreenClassification.NO_REJECTION_AT_5_PERCENT,
    )
    red = replace(green, classification=ScreenClassification.RED_STATISTICAL_SCREEN)

    assert interpret_calibration_evidence(249, (green,)) is (
        CalibrationEvidenceInterpretation.NOT_ENOUGH_EVIDENCE
    )
    assert interpret_calibration_evidence(250, (green,)) is (
        CalibrationEvidenceInterpretation.NO_EVIDENCE_OF_MISCALIBRATION
    )
    assert interpret_calibration_evidence(250, (red,)) is (
        CalibrationEvidenceInterpretation.CONCERN
    )
    assert (
        interpret_calibration_evidence(
            250,
            (green,),
            material_limitation_codes=(FindingCode("KNOWN_LIMITATION"),),
        )
        is CalibrationEvidenceInterpretation.WATCH
    )

    assignments = tuple(
        SpyRegimeAssignment(
            expected_schedule_index=index,
            target_session=row.source.target_session,
            regime_definition_id="sha256-" + "a" * 64,
            availability=ResultAvailability.AVAILABLE,
            reason_code=None,
            regime=VolatilityRegime.LOW_VOLATILITY,
            annualized_volatility=0.1,
            reference_observation_count=60,
            reference_window_start_session=date(2024, 1, 1),
            reference_window_end_session=date(2024, 3, 1),
            reference_window_checksum="sha256-" + "b" * 64,
        )
        for index, row in enumerate(rows)
    )
    regime_view = summarize_regimes(series, assignments)
    assert regime_view.assigned_observation_count == 3
    assert regime_view.cells[0].evidence_class is OneSessionEvidenceClass.DESCRIPTIVE_ONLY
    assert regime_view.cells[0].sample_size_supports_inference is False
    assert regime_view.cells[1].availability is ResultAvailability.NOT_APPLICABLE
