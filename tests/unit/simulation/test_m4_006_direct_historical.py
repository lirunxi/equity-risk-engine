"""Focused M4-006 semantic-v2 and direct ten-session Historical Simulation tests."""

from __future__ import annotations

import math
from dataclasses import replace
from functools import lru_cache

import pytest

from equity_risk_engine.models.contracts import (
    EvaluationMethod,
    FittedModel,
    HistoricalMultiHorizonState,
    Horizon,
    ModelDescriptor,
    ModelEvaluationRequest,
    ModelFamily,
    ModelFitRequest,
    OutputDiscriminant,
    StorageProfile,
    TenSessionAvailability,
)
from equity_risk_engine.models.historical import construct_historical_multi_horizon_model
from equity_risk_engine.simulation.historical import (
    HistoricalSimulationError,
    HistoricalV2ScenarioSet,
    enumerate_direct_historical_ten_session_scenarios,
    enumerate_historical_v2_one_session_scenarios,
)
from tests.unit.models.test_m4_003_residual_state import SHA_1, _request
from tests.unit.simulation.test_m4_005_fhs_ten_session import _market as _fhs_market


def _descriptor() -> ModelDescriptor:
    return ModelDescriptor(
        model_family=ModelFamily.HISTORICAL_SIMULATION,
        code_source_id="code-source-v1",
        model_semantic_version="2.0.0",
    )


def _fit_request(count: int, *, factor_count: int = 1, gap: bool = False) -> ModelFitRequest:
    descriptor = _descriptor()
    return replace(
        _request(count, factor_count=factor_count, gap=gap),
        model_configuration_id=descriptor.model_configuration_id,
    )


@lru_cache(maxsize=1)
def _fitted() -> FittedModel:
    return construct_historical_multi_horizon_model(_descriptor(), _fit_request(1250))


def _evaluation_request(
    fitted: FittedModel,
    *,
    direct: bool,
) -> ModelEvaluationRequest:
    return ModelEvaluationRequest(
        child_calculation_id=SHA_1,
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=(
            EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL
            if direct
            else EvaluationMethod.EMPIRICAL_HISTORICAL
        ),
        horizon=Horizon.TEN_US_SESSIONS if direct else Horizon.ONE_US_SESSION,
        requested_var_confidences=(0.975, 0.99) if direct else (0.95, 0.975, 0.99),
        requested_es_confidences=(0.975,) if direct else (0.975, 0.99),
        ordered_risk_factor_ids=fitted.fit_request.ordered_risk_factor_ids,
        requested_output=OutputDiscriminant.SCENARIO,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
    )


@lru_cache(maxsize=1)
def _direct_market() -> HistoricalV2ScenarioSet:
    fitted = _fitted()
    return enumerate_direct_historical_ten_session_scenarios(
        fitted_model=fitted,
        request=_evaluation_request(fitted, direct=True),
    )


def test_v2_fit_750_1250_and_gap_states_are_exact() -> None:
    short = construct_historical_multi_horizon_model(_descriptor(), _fit_request(750))
    short_state = short.fitted_state
    assert isinstance(short_state, HistoricalMultiHorizonState)
    assert short_state.observed_one_session_scenario_count == 750
    assert short_state.ten_session_availability is TenSessionAvailability.FAILED
    assert short_state.ten_session_reason_code == "TEN_SESSION_HISTORY_REQUIRES_1250_ROWS"
    assert short_state.ten_session_source_session_ids == ()
    assert short_state.ten_session_observed_block_count == 0

    available = _fitted().fitted_state
    assert isinstance(available, HistoricalMultiHorizonState)
    assert available.ten_session_availability is TenSessionAvailability.AVAILABLE
    assert available.ten_session_reason_code is None
    assert len(available.ten_session_source_session_ids) == 1250
    assert available.ten_session_observed_block_count == 1241

    gap = construct_historical_multi_horizon_model(
        _descriptor(),
        _fit_request(1250, gap=True),
    ).fitted_state
    assert isinstance(gap, HistoricalMultiHorizonState)
    assert gap.ten_session_availability is TenSessionAvailability.FAILED
    assert gap.ten_session_reason_code == "TEN_SESSION_HISTORY_NOT_CONSECUTIVE"


def test_v2_one_session_preserves_atomic_observed_rows_and_model_vector_ids() -> None:
    fitted = _fitted()
    market = enumerate_historical_v2_one_session_scenarios(
        fitted_model=fitted,
        request=_evaluation_request(fitted, direct=False),
    )
    assert len(market.scenarios) == 1250
    assert tuple(row.ordered_log_returns for row in market._observed_rows) == (
        fitted.fit_request.return_matrix
    )
    assert (
        tuple(row.vector_identity.ordered_joint_log_returns for row in market.scenarios)
        == fitted.fit_request.return_matrix
    )
    assert all(
        row.vector_identity.ordered_source_row_ids
        == (market._observed_rows[index].observed_return_row_id,)
        and row.vector_identity.ordered_fhs_variance_path is None
        and row.weight == 1.0 / 1250
        for index, row in enumerate(market.scenarios)
    )
    changed = replace(
        market._observed_rows[0],
        ordered_log_returns=(market._observed_rows[0].ordered_log_returns[0] + 1e-12,),
    )
    assert changed.observed_return_row_id != market._observed_rows[0].observed_return_row_id
    with pytest.raises(HistoricalSimulationError, match="LINEAGE_MISMATCH"):
        replace(market, _observed_rows=(changed, *market._observed_rows[1:]))


def test_direct_10d_exact_blocks_endpoints_weights_fsum_and_no_model_path() -> None:
    market = _direct_market()
    observed = market._observed_rows
    assert len(observed) == 1250
    assert len(market.scenarios) == 1241
    assert tuple(row.vector_identity.enumeration_index for row in market.scenarios) == tuple(
        range(1241)
    )
    assert all(row.weight == 1.0 / 1241 for row in market.scenarios)
    assert abs(math.fsum(row.weight for row in market.scenarios) - 1.0) <= 1e-12
    first = market.scenarios[0].vector_identity
    last = market.scenarios[-1].vector_identity
    assert first.ordered_source_session_ids == tuple(row.source_session for row in observed[:10])
    assert last.ordered_source_session_ids == tuple(row.source_session for row in observed[-10:])
    assert first.ordered_source_row_ids == tuple(
        row.observed_return_row_id for row in observed[:10]
    )
    assert last.ordered_source_row_ids == tuple(
        row.observed_return_row_id for row in observed[-10:]
    )
    assert first.ordered_joint_log_returns == (
        math.fsum(row.ordered_log_returns[0] for row in observed[:10]),
    )
    assert all(row.vector_identity.ordered_fhs_variance_path is None for row in market.scenarios)
    assert (
        market.canonical_payload()
        == enumerate_direct_historical_ten_session_scenarios(
            fitted_model=_fitted(),
            request=_evaluation_request(_fitted(), direct=True),
        ).canonical_payload()
    )


def test_gap_count_stream_and_grid_fail_without_reduction_or_substitution() -> None:
    gap = construct_historical_multi_horizon_model(
        _descriptor(),
        _fit_request(1250, gap=True),
    )
    with pytest.raises(HistoricalSimulationError, match="TEN_SESSION_HISTORY_NOT_CONSECUTIVE"):
        enumerate_direct_historical_ten_session_scenarios(
            fitted_model=gap,
            request=_evaluation_request(gap, direct=True),
        )
    request = _evaluation_request(_fitted(), direct=True)
    with pytest.raises(HistoricalSimulationError, match="FIELD_INAPPLICABLE"):
        enumerate_direct_historical_ten_session_scenarios(
            fitted_model=_fitted(),
            request=replace(request, requested_scenario_count=1241),
        )
    with pytest.raises(HistoricalSimulationError, match="CONFIDENCE_UNSUPPORTED"):
        enumerate_direct_historical_ten_session_scenarios(
            fitted_model=_fitted(),
            request=replace(request, requested_var_confidences=(0.99,)),
        )


def test_fhs_and_direct_control_share_window_but_keep_distinct_identities() -> None:
    direct = _direct_market()
    filtered = _fhs_market()
    assert direct.return_snapshot_id == filtered.return_snapshot_id
    filtered_sources = filtered.scenarios[0].vector_identity.ordered_source_session_ids + tuple(
        row.vector_identity.ordered_source_session_ids[-1] for row in filtered.scenarios[1:]
    )
    assert tuple(row.source_session for row in direct._observed_rows) == tuple(filtered_sources)
    first_path = filtered.scenarios[0].vector_identity.ordered_fhs_variance_path
    assert first_path is not None
    assert tuple(row.source_schedule_index for row in direct._observed_rows) == tuple(
        first_path[0].source_schedule_index + index for index in range(1250)
    )
    assert tuple(
        row.vector_identity.ordered_source_session_ids for row in direct.scenarios
    ) == tuple(row.vector_identity.ordered_source_session_ids for row in filtered.scenarios)
    assert all(
        direct_row.scenario_id != filtered_row.scenario_id
        and direct_row.scenario_vector_id != filtered_row.scenario_vector_id
        and direct_row.vector_identity.ordered_source_row_ids
        != filtered_row.vector_identity.ordered_source_row_ids
        for direct_row, filtered_row in zip(direct.scenarios, filtered.scenarios, strict=True)
    )
