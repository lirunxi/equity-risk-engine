from __future__ import annotations

from datetime import date, timedelta

import pytest

import equity_risk_engine.backtesting.one_session as one_session_module
from equity_risk_engine.backtesting.contracts import (
    ForecastIdentity,
    ObservationIdentity,
    ScheduleIdentity,
)
from equity_risk_engine.backtesting.one_session import (
    OneSessionRowInput,
    OneSessionRowMetrics,
    OneSessionSeries,
    PairedScorePlan,
    ScreenClassification,
    compare_paired_scores,
    coverage_diagnostics,
    evaluate_one_session_row,
    finite_lr_screen,
    likelihood_ratio_values,
    stationary_bootstrap_uncertainty,
    summarize_one_session,
    z2_primary_screen,
)
from equity_risk_engine.domain.vocabulary import ResultAvailability
from equity_risk_engine.models.contracts import EvaluationMethod
from tests.unit.backtesting.m6_comparison_fixtures import comparison_protocol

_PROTOCOL_ID = "sha256-" + "8" * 64
_MODEL_A = "model-sha256-" + "9" * 64


def _row(
    index: int,
    *,
    pnl: float,
    confidence_level: float,
    model_id: str = _MODEL_A,
    boundary: bool = False,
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
        identity=ObservationIdentity(
            forecast=forecast,
            confidence_level=confidence_level,
        ),
        target_session=date(2024, 1, 1) + timedelta(days=index),
        scoring_pnl=pnl,
        raw_var=10.0,
        public_var=10.0,
        predictive_mass_above=(0.0 if boundary else 1.0 - confidence_level),
        predictive_mass_at=(0.1 if boundary else 0.0),
        predictive_boundary_weight=(0.5 if boundary else None),
        raw_es=(None if confidence_level == 0.95 else 12.0),
        public_es=(None if confidence_level == 0.95 else 12.0),
    )
    return evaluate_one_session_row(source, root_seed=1234)


def _series(
    count: int,
    *,
    pnl: float,
    confidence_level: float,
    model_id: str = _MODEL_A,
) -> OneSessionSeries:
    return OneSessionSeries(
        expected_schedule_indices=tuple(range(count)),
        rows=tuple(
            _row(
                index,
                pnl=pnl,
                confidence_level=confidence_level,
                model_id=model_id,
            )
            for index in range(count)
        ),
    )


def test_finite_lr_screen_extends_one_deterministic_stream_prefix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(one_session_module, "FINITE_LR_REPLICATION_LADDER", (2, 4))
    series = _series(250, pnl=-1.0, confidence_level=0.99)
    indicators = (True,) * 250

    first = finite_lr_screen(
        series,
        indicators,
        statistic="LR_UC",
        statistic_id="LR_UC_DIRECT_PREFIX_TEST",
        slice_id="FULL_MODEL_SET",
        root_seed=500,
    )
    second = finite_lr_screen(
        series,
        indicators,
        statistic="LR_UC",
        statistic_id="LR_UC_DIRECT_PREFIX_TEST",
        slice_id="FULL_MODEL_SET",
        root_seed=500,
    )

    assert first == second
    assert first.availability is ResultAvailability.AVAILABLE
    assert first.requested_replication_count == 4
    assert first.used_replication_count == 4
    assert first.exceedance_count == 0
    assert first.classification is ScreenClassification.MONTE_CARLO_SCREEN_UNCERTAIN
    assert first.stream_manifest is not None
    assert first.stream_manifest.used_replication_count == 4
    assert first.stream_manifest.last_replication_index == 3


def test_stationary_uncertainty_and_z2_extend_with_exact_stream_manifests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(one_session_module, "SCORE_REPLICATION_LADDER", (2, 4))
    quantile_series = _series(250, pnl=-1.0, confidence_level=0.95)
    quantile_values = tuple(row.quantile_score for row in quantile_series.rows)
    uncertainty = stationary_bootstrap_uncertainty(
        quantile_series,
        quantile_values,
        statistic_id="QUANTILE_SCORE_DIRECT_TEST",
        slice_id="FULL_MODEL_SET",
        root_seed=701,
    )

    assert len(uncertainty) == 3
    assert all(item.availability is ResultAvailability.AVAILABLE for item in uncertainty)
    assert all(item.replication_count == 2 for item in uncertainty)
    assert all(item.standard_error == 0.0 for item in uncertainty)
    assert all(item.stream_manifest is not None for item in uncertainty)
    manifest_ids = {
        item.stream_manifest.manifest_id for item in uncertainty if item.stream_manifest is not None
    }
    assert len(manifest_ids) == 3

    z2_series = _series(250, pnl=-13.0, confidence_level=0.99)
    first = z2_primary_screen(z2_series, root_seed=702)
    second = z2_primary_screen(z2_series, root_seed=702)
    assert first == second
    assert first.used_replication_count == 4
    assert first.exceedance_count == 0
    assert first.stream_manifest is not None
    assert first.stream_manifest.used_replication_count == 4

    monkeypatch.setattr(one_session_module, "FINITE_LR_REPLICATION_LADDER", (2, 4))
    summary = summarize_one_session(z2_series, root_seed=702)
    for role_index in range(3):
        shared_manifest_ids: set[str] = set()
        for estimates in (
            summary.quantile_uncertainty,
            summary.fz0_uncertainty,
            summary.z2_uncertainty,
        ):
            manifest = estimates[role_index].stream_manifest
            assert manifest is not None
            shared_manifest_ids.add(manifest.manifest_id)
        assert len(shared_manifest_ids) == 1


def test_paired_score_centered_bootstrap_extends_and_keeps_nonsegmented_keys_null(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(one_session_module, "SCORE_REPLICATION_LADDER", (2, 4))
    protocol = comparison_protocol(
        origin_count=250,
        confidence_level=0.95,
        semantic_root_seed=703,
    )
    locked = protocol.lock_spec.comparison_by_id("ONE_SESSION_FHS_VS_HS")

    def paired_row(index: int, *, candidate: bool, pnl: float) -> OneSessionRowMetrics:
        identity = locked.candidate_identity if candidate else locked.challenger_identity
        schedule = protocol.rows_for_horizon(1)[index]
        return evaluate_one_session_row(
            OneSessionRowInput(
                identity=ObservationIdentity(
                    forecast=ForecastIdentity(
                        schedule=schedule.identity,
                        model_id=identity.model_id,
                        evaluation_method=identity.evaluation_method,
                    ),
                    confidence_level=0.95,
                ),
                target_session=schedule.target_session,
                scoring_pnl=pnl,
                raw_var=10.0,
                public_var=10.0,
                predictive_mass_above=0.05,
                predictive_mass_at=0.0,
                predictive_boundary_weight=None,
            ),
            root_seed=703,
        )

    candidate_rows = tuple(paired_row(index, candidate=True, pnl=-1.0) for index in range(250))
    challenger_rows = tuple(paired_row(index, candidate=False, pnl=-11.0) for index in range(250))
    comparison = compare_paired_scores(
        PairedScorePlan(
            protocol=protocol,
            comparison_id="ONE_SESSION_FHS_VS_HS",
            expected_schedule_indices=tuple(range(250)),
            candidate_rows=candidate_rows,
            challenger_rows=challenger_rows,
        ),
        root_seed=703,
    )

    assert comparison.mean_difference == pytest.approx(-0.5)
    assert comparison.screen.used_replication_count == 4
    assert comparison.screen.exceedance_count == 0
    assert comparison.screen.stream_manifest is not None
    assert comparison.screen.stream_manifest.used_replication_count == 4
    assert all(item.availability is ResultAvailability.AVAILABLE for item in comparison.uncertainty)


def test_boundary_materiality_compares_primary_bands_and_nominal_interval_containment() -> None:
    rows = tuple(
        _row(
            index,
            pnl=-10.0,
            confidence_level=0.95,
            boundary=True,
        )
        for index in range(20)
    )
    diagnostics = coverage_diagnostics(
        OneSessionSeries(tuple(range(20)), rows),
        root_seed=44,
    )

    assert diagnostics.strict_exception_count == 0
    assert diagnostics.inclusive_exception_count == 20
    assert diagnostics.boundary_material_limitation is True
    assert "BOUNDARY_RANDOMIZATION_MATERIAL_LIMITATION" in {
        item.value for item in diagnostics.finding_codes
    }


def test_synthetic_calibrated_miscalibrated_and_clustered_processes_separate() -> None:
    indices = tuple(range(1_000))
    calibrated = tuple(index % 100 == 0 for index in indices)
    miscalibrated = tuple(index < 50 for index in indices)
    clustered = tuple(index < 10 for index in indices)
    dispersed = tuple(index % 100 == 0 for index in indices)

    calibrated_values = likelihood_ratio_values(
        calibrated,
        indices,
        tail_probability=0.01,
    )
    miscalibrated_values = likelihood_ratio_values(
        miscalibrated,
        indices,
        tail_probability=0.01,
    )
    clustered_values = likelihood_ratio_values(
        clustered,
        indices,
        tail_probability=0.01,
    )
    dispersed_values = likelihood_ratio_values(
        dispersed,
        indices,
        tail_probability=0.01,
    )

    assert calibrated_values.lr_uc == pytest.approx(0.0, abs=1e-12)
    assert miscalibrated_values.lr_uc > calibrated_values.lr_uc
    assert clustered_values.lr_ind is not None
    assert dispersed_values.lr_ind is not None
    assert clustered_values.lr_ind > dispersed_values.lr_ind
