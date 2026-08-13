"""Focused M4-004 deterministic one-session FHS enumeration tests."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from equity_risk_engine.models.contracts import (
    EvaluationMethod,
    Horizon,
    ModelContractError,
    ModelEvaluationRequest,
    OutputDiscriminant,
    ScenarioVectorIdentity,
    StorageProfile,
)
from equity_risk_engine.models.filtered_historical import construct_filtered_historical_model
from equity_risk_engine.simulation.filtered_historical import (
    FilteredHistoricalSimulationError,
    enumerate_fhs_one_session_scenarios,
)
from tests.unit.models.test_m4_003_residual_state import (
    SHA_1,
    _descriptor,
    _deterministic_fit,
    _request,
)


def _market() -> tuple[object, ModelEvaluationRequest]:
    fitted = construct_filtered_historical_model(
        _descriptor(),
        _request(750),
        fit_factor=_deterministic_fit,
    ).fitted_model
    request = ModelEvaluationRequest(
        child_calculation_id=SHA_1,
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
        horizon=Horizon.ONE_US_SESSION,
        requested_var_confidences=(0.95, 0.975, 0.99),
        requested_es_confidences=(0.975, 0.99),
        ordered_risk_factor_ids=fitted.fit_request.ordered_risk_factor_ids,
        requested_output=OutputDiscriminant.SCENARIO,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
    )
    return fitted, request


def test_every_row_once_in_source_order_with_exact_forecast_scaling_and_identity() -> None:
    fitted, request = _market()
    result = enumerate_fhs_one_session_scenarios(fitted_model=fitted, request=request)
    assert len(result.scenarios) == 750
    assert tuple(row.vector_identity.enumeration_index for row in result.scenarios) == tuple(
        range(750)
    )
    assert result.scenarios[0].scenario_id.startswith("fhs-1d-")
    assert all(row.weight == 1.0 / 750 for row in result.scenarios)
    assert abs(math.fsum(row.weight for row in result.scenarios) - 1.0) <= 1e-12
    first = result.scenarios[0].vector_identity
    assert first.ordered_fhs_variance_path is not None
    assert tuple(row.risk_factor_id for row in first.ordered_fhs_variance_path) == (
        first.ordered_risk_factor_ids
    )
    assert all(
        row.step_index == 1
        and row.conditional_variance_after is None
        and row.recursion_policy_id is None
        and row.generated_step_log_return
        == row.normalized_residual * math.sqrt(row.conditional_variance_before)
        for row in first.ordered_fhs_variance_path
    )
    assert tuple(row.generated_step_log_return for row in first.ordered_fhs_variance_path) == (
        first.ordered_joint_log_returns
    )
    assert result.scenario_set_identity.scenario_set_id == result.scenario_set_id
    assert (
        result.canonical_payload()
        == enumerate_fhs_one_session_scenarios(
            fitted_model=fitted,
            request=request,
        ).canonical_payload()
    )


def test_no_count_rng_replication_or_stream_input_is_accepted() -> None:
    fitted, request = _market()
    bad = replace(request, requested_scenario_count=750)
    with pytest.raises(FilteredHistoricalSimulationError, match="FIELD_INAPPLICABLE"):
        enumerate_fhs_one_session_scenarios(fitted_model=fitted, request=bad)


def test_step_terminal_source_and_total_weight_tampering_fails_closed() -> None:
    fitted, request = _market()
    result = enumerate_fhs_one_session_scenarios(fitted_model=fitted, request=request)
    vector = result.scenarios[0].vector_identity
    assert vector.ordered_fhs_variance_path is not None
    step = vector.ordered_fhs_variance_path[0]
    with pytest.raises(ModelContractError, match="generated_step_log_return"):
        replace(step, generated_step_log_return=step.generated_step_log_return + 1e-12)
    with pytest.raises(ModelContractError, match="ordered_joint_log_returns"):
        replace(
            vector,
            ordered_joint_log_returns=(
                vector.ordered_joint_log_returns[0] + 1e-12,
                *vector.ordered_joint_log_returns[1:],
            ),
        )
    with pytest.raises(ModelContractError, match="fhs_source_schedule_index"):
        replace(
            vector,
            ordered_fhs_variance_path=(
                step,
                replace(
                    vector.ordered_fhs_variance_path[1],
                    source_schedule_index=step.source_schedule_index + 1,
                ),
            ),
        )
    entries = result.scenario_set_identity.ordered_scenarios
    with pytest.raises(ModelContractError, match="ordered_scenarios"):
        replace(
            result.scenario_set_identity,
            ordered_scenarios=tuple(replace(row, weight=row.weight * 0.5) for row in entries),
        )
    with pytest.raises(FilteredHistoricalSimulationError, match="IDENTITY_MISMATCH"):
        replace(
            result,
            scenarios=(
                replace(
                    result.scenarios[0],
                    vector_identity=result.scenarios[1].vector_identity,
                ),
                *result.scenarios[1:],
            ),
        )


def test_vector_identity_rejects_one_session_post_shock_recursion() -> None:
    fitted, request = _market()
    vector = (
        enumerate_fhs_one_session_scenarios(
            fitted_model=fitted,
            request=request,
        )
        .scenarios[0]
        .vector_identity
    )
    assert isinstance(vector, ScenarioVectorIdentity)
    assert vector.ordered_fhs_variance_path is not None
    step = vector.ordered_fhs_variance_path[0]
    with pytest.raises(ModelContractError, match="one_session_recursion"):
        replace(
            vector,
            ordered_fhs_variance_path=(
                replace(step, conditional_variance_after=step.conditional_variance_before),
                *vector.ordered_fhs_variance_path[1:],
            ),
        )
