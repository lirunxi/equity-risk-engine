from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from equity_risk_engine.backtesting.contracts import (
    BACKTEST_CONTRACT_ID,
    HISTORICAL_REPLAY_REASON_CODE,
    BacktestRiskMeasure,
    BacktestRowState,
    CandidateRole,
    EvaluationDisposition,
    EvidenceApplicability,
    ForecastIdentity,
    ForecastRiskCellIdentity,
    ForecastStatus,
    ForecastTimingMode,
    ForecastTimingTruth,
    RealizationIdentity,
    RealizationStatus,
    ScheduleIdentity,
    release_one_candidate_registry,
    require_risk_measure_applicability,
)
from equity_risk_engine.domain.calculation import CalculationIdentity, RunType
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.models.contracts import EvaluationMethod, ModelFamily
from equity_risk_engine.valuation.retail import HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID

_DIGEST = "sha256-" + "1" * 64
_MODEL = "model-sha256-" + "2" * 64


def _schedule(horizon: int = 1, index: int = 0) -> ScheduleIdentity:
    return ScheduleIdentity(
        protocol_calculation_id=_DIGEST,
        horizon_sessions=horizon,
        expected_schedule_index=index,
    )


def test_total_return_realization_is_append_only_and_snapshot_bound() -> None:
    assert RunType.TOTAL_RETURN_REALIZATION.value == "TOTAL_RETURN_REALIZATION"
    with pytest.raises(ValueError, match="CALCULATION_SNAPSHOT_ID_INVALID"):
        CalculationIdentity(
            run_type=RunType.TOTAL_RETURN_REALIZATION,
            as_of_timestamp=datetime(2026, 1, 2, tzinfo=UTC),
            calculation_parameters={"horizon_sessions": 10},
            code_source_id="code-source",
            configuration_id="configuration",
        )
    calculation = CalculationIdentity(
        run_type=RunType.TOTAL_RETURN_REALIZATION,
        as_of_timestamp=datetime(2026, 1, 2, tzinfo=UTC),
        calculation_parameters={"horizon_sessions": 10},
        code_source_id="code-source",
        configuration_id="configuration",
        market_snapshot_id=_DIGEST,
        portfolio_snapshot_id="sha256-" + "3" * 64,
    )
    assert calculation.run_type is RunType.TOTAL_RETURN_REALIZATION


def test_release_one_candidate_registry_is_exact_and_excludes_normal_mc() -> None:
    registry = release_one_candidate_registry()
    assert len(registry) == 6
    assert [
        (row.horizon_sessions, row.model_family, row.evaluation_method, row.role)
        for row in registry
    ] == [
        (1, ModelFamily.DELTA_NORMAL, EvaluationMethod.ANALYTICAL, CandidateRole.CANDIDATE),
        (
            1,
            ModelFamily.FILTERED_HISTORICAL_SIMULATION,
            EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
            CandidateRole.CANDIDATE,
        ),
        (
            1,
            ModelFamily.HISTORICAL_SIMULATION,
            EvaluationMethod.EMPIRICAL_HISTORICAL,
            CandidateRole.CANDIDATE,
        ),
        (1, ModelFamily.STUDENT_T, EvaluationMethod.ANALYTICAL_DELTA_T, CandidateRole.CANDIDATE),
        (
            10,
            ModelFamily.FILTERED_HISTORICAL_SIMULATION,
            EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
            CandidateRole.DIAGNOSTIC_CANDIDATE,
        ),
        (
            10,
            ModelFamily.HISTORICAL_SIMULATION,
            EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
            CandidateRole.MANDATORY_DIAGNOSTIC_CHALLENGER,
        ),
    ]
    assert all(
        row.evaluation_method is not EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION
        for row in registry
    )
    assert all(
        row.promotion_applicability
        is (
            EvidenceApplicability.APPLICABLE
            if row.horizon_sessions == 1
            else EvidenceApplicability.NOT_APPLICABLE
        )
        for row in registry
    )


def test_forecast_timing_never_fabricates_replay_issue_time() -> None:
    cutoff = datetime(2026, 1, 2, 21, tzinfo=UTC)
    issued = datetime(2026, 1, 2, 22, tzinfo=UTC)
    forward = ForecastTimingTruth(
        mode=ForecastTimingMode.FORWARD_ISSUED,
        forecast_information_cutoff_at=cutoff,
        forecast_issued_at=issued,
    )
    assert forward.reason_code is None
    replay = ForecastTimingTruth(
        mode=ForecastTimingMode.HISTORICAL_REPLAY,
        forecast_information_cutoff_at=cutoff,
        reason_code=HISTORICAL_REPLAY_REASON_CODE,
    )
    assert replay.forecast_issued_at is None
    with pytest.raises(ValueError, match="BACKTEST_FORECAST_TIMING_INVALID"):
        ForecastTimingTruth(
            mode=ForecastTimingMode.HISTORICAL_REPLAY,
            forecast_information_cutoff_at=cutoff,
            forecast_issued_at=issued,
            reason_code=HISTORICAL_REPLAY_REASON_CODE,
        )


def test_row_state_and_realization_policy_are_fail_closed() -> None:
    included = BacktestRowState(
        forecast_status=ForecastStatus.AVAILABLE,
        realization_status=RealizationStatus.AVAILABLE,
        evaluation_disposition=EvaluationDisposition.INCLUDED,
    )
    assert included.reason_codes == ()
    pending = BacktestRowState(
        forecast_status=ForecastStatus.AVAILABLE,
        realization_status=RealizationStatus.PENDING,
        evaluation_disposition=EvaluationDisposition.NOT_EVALUABLE,
        reason_codes=(FailureCode("REALIZATION_PENDING"),),
    )
    assert pending.reason_codes == (FailureCode("REALIZATION_PENDING"),)
    with pytest.raises(ValueError, match="BACKTEST_ROW_STATE_INVALID"):
        BacktestRowState(
            forecast_status=ForecastStatus.AVAILABLE,
            realization_status=RealizationStatus.PENDING,
            evaluation_disposition=EvaluationDisposition.INCLUDED,
        )

    one_day = RealizationIdentity(schedule=_schedule(1), realization_policy_id=HPL_1D_POLICY_ID)
    ten_day = RealizationIdentity(
        schedule=_schedule(10), realization_policy_id=TOTAL_RETURN_10D_POLICY_ID
    )
    assert one_day.run_type is RunType.HPL_REALIZATION
    assert ten_day.run_type is RunType.TOTAL_RETURN_REALIZATION
    assert one_day.identity_id != ten_day.identity_id
    with pytest.raises(ValueError, match="BACKTEST_REALIZATION_POLICY_INVALID"):
        RealizationIdentity(schedule=_schedule(10), realization_policy_id=HPL_1D_POLICY_ID)


def test_forecast_identity_and_risk_grid_are_horizon_isolated() -> None:
    one = ForecastIdentity(
        schedule=_schedule(1),
        model_id=_MODEL,
        evaluation_method=EvaluationMethod.ANALYTICAL,
    )
    cell = ForecastRiskCellIdentity(
        forecast=one,
        confidence_level=0.99,
        risk_measure=BacktestRiskMeasure.ES,
    )
    assert cell.canonical_payload()["risk_measure"] == "ES"
    assert cell.canonical_payload()["backtest_contract_id"] == BACKTEST_CONTRACT_ID

    ten = ForecastIdentity(
        schedule=_schedule(10),
        model_id=_MODEL,
        evaluation_method=EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
    )
    ForecastRiskCellIdentity(
        forecast=ten,
        confidence_level=0.99,
        risk_measure=BacktestRiskMeasure.VAR,
    )
    ForecastRiskCellIdentity(
        forecast=ten,
        confidence_level=0.975,
        risk_measure=BacktestRiskMeasure.ES,
    )
    with pytest.raises(ValueError, match="BACKTEST_RISK_MEASURE_INAPPLICABLE"):
        require_risk_measure_applicability(
            horizon_sessions=10,
            confidence_level=0.99,
            risk_measure=BacktestRiskMeasure.ES,
        )
    with pytest.raises(ValueError, match="BACKTEST_FORECAST_IDENTITY_INVALID"):
        ForecastIdentity(
            schedule=_schedule(10),
            model_id=_MODEL,
            evaluation_method=EvaluationMethod.ANALYTICAL,
        )


def test_generation_two_json_sources_are_exact_and_contain_no_v1_alias() -> None:
    schema_root = Path(__file__).resolve().parents[3] / "schemas"
    names = {
        "backtest-protocol.v2.schema.json",
        "backtest-forecast.v2.schema.json",
        "backtest-realization.v2.schema.json",
        "backtest-evaluation.v2.schema.json",
        "backtest-evidence.v2.schema.json",
        "promotion-assessment.v2.schema.json",
        "dashboard-source-join.v2.schema.json",
    }
    for name in names:
        raw = (schema_root / name).read_text(encoding="utf-8")
        document = json.loads(raw)
        assert document["schema_version"] == "2.0"
        assert document["additionalProperties"] is False
        assert ".v1" not in raw
    protocol = json.loads((schema_root / "backtest-protocol.v2.schema.json").read_text())
    assert "comparison_registry" in protocol["required"]
    assert "calculation_parameters" in protocol["required"]
    assert "planned_comparison_ids" not in protocol["properties"]
