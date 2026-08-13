"""Focused M4-005 exact recursive ten-session FHS tests."""

from __future__ import annotations

import math
from dataclasses import replace
from functools import lru_cache
from typing import Any, cast

import pytest
from scipy.optimize import OptimizeResult  # type: ignore[import-untyped]

import equity_risk_engine.models.contracts as model_contracts
from equity_risk_engine.models.contracts import (
    EvaluationMethod,
    FilteredHistoricalState,
    FittedModel,
    Horizon,
    ModelContractError,
    ModelEvaluationRequest,
    NormalizedResidualRow,
    OutputDiscriminant,
    StorageProfile,
)
from equity_risk_engine.models.filtered_historical import construct_filtered_historical_model
from equity_risk_engine.models.volatility import (
    ConditionalVolatilityFitResult,
    fit_conditional_volatility_factor,
)
from equity_risk_engine.simulation.filtered_historical import (
    FhsTenSessionScenarioSet,
    FilteredHistoricalSimulationError,
    enumerate_fhs_ten_session_scenarios,
)
from tests.unit.models.test_m4_002_volatility_fallback import _solver_result
from tests.unit.models.test_m4_003_residual_state import (
    SHA_1,
    _descriptor,
    _deterministic_fit,
    _request,
)


@lru_cache(maxsize=1)
def _fitted() -> FittedModel:
    return construct_filtered_historical_model(
        _descriptor(),
        _request(1250, factor_count=1),
        fit_factor=_deterministic_fit,
    ).fitted_model


def _evaluation_request(fitted: FittedModel | None = None) -> ModelEvaluationRequest:
    checked = _fitted() if fitted is None else fitted
    return ModelEvaluationRequest(
        child_calculation_id=SHA_1,
        fitted_model_id=checked.fitted_model_id,
        evaluation_method=(EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D),
        horizon=Horizon.TEN_US_SESSIONS,
        requested_var_confidences=(0.975, 0.99),
        requested_es_confidences=(0.975,),
        ordered_risk_factor_ids=checked.fit_request.ordered_risk_factor_ids,
        requested_output=OutputDiscriminant.SCENARIO,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
    )


@lru_cache(maxsize=1)
def _market() -> FhsTenSessionScenarioSet:
    fitted = _fitted()
    return enumerate_fhs_ten_session_scenarios(
        fitted_model=fitted,
        request=_evaluation_request(fitted),
    )


@lru_cache(maxsize=1)
def _market_two_factors() -> FhsTenSessionScenarioSet:
    fitted = construct_filtered_historical_model(
        _descriptor(),
        _request(1250, factor_count=2),
        fit_factor=_deterministic_fit,
    ).fitted_model
    return enumerate_fhs_ten_session_scenarios(
        fitted_model=fitted,
        request=_evaluation_request(fitted),
    )


def _deterministic_symmetric_fit(
    factor_input: object,
    *,
    symmetric_fallback_enabled: object,
) -> ConditionalVolatilityFitResult:
    def primary_fails_symmetric_succeeds(
        fun: Any,
        x0: Any,
        *,
        callback: Any,
        **_kwargs: object,
    ) -> OptimizeResult:
        dimension = len(x0)
        return _solver_result(
            fun,
            x0,
            callback=callback,
            success=dimension == 3,
            status=0 if dimension == 3 else 9,
        )

    return fit_conditional_volatility_factor(
        factor_input,
        symmetric_fallback_enabled=symmetric_fallback_enabled,
        _minimize_impl=primary_fails_symmetric_succeeds,
    )


@lru_cache(maxsize=1)
def _symmetric_market() -> FhsTenSessionScenarioSet:
    fitted = construct_filtered_historical_model(
        _descriptor(),
        _request(1250, factor_count=1),
        fit_factor=_deterministic_symmetric_fit,
    ).fitted_model
    return enumerate_fhs_ten_session_scenarios(
        fitted_model=fitted,
        request=_evaluation_request(fitted),
    )


def test_exact_1250_window_enumerates_1241_non_circular_blocks_once() -> None:
    result = _market()
    fitted = _fitted()
    state = fitted.fitted_state
    assert isinstance(state, FilteredHistoricalState)
    evidence = state._construction_evidence
    assert evidence is not None
    rows = evidence.normalized_residual_rows
    assert len(rows) == 1250
    assert len(result.scenarios) == 1241
    assert tuple(row.vector_identity.enumeration_index for row in result.scenarios) == tuple(
        range(1241)
    )
    assert all(row.weight == 1.0 / 1241 for row in result.scenarios)
    assert abs(math.fsum(row.weight for row in result.scenarios) - 1.0) <= 1e-12
    first = result.scenarios[0].vector_identity
    last = result.scenarios[-1].vector_identity
    assert first.ordered_source_session_ids == tuple(row.source_session for row in rows[:10])
    assert first.ordered_source_row_ids == tuple(
        row.normalized_residual_row_id for row in rows[:10]
    )
    assert last.ordered_source_session_ids == tuple(row.source_session for row in rows[-10:])
    assert last.ordered_source_row_ids == tuple(
        row.normalized_residual_row_id for row in rows[-10:]
    )
    assert first.scenario_id == (
        f"fhs-10d-{rows[0].source_session.isoformat()}--{rows[9].source_session.isoformat()}"
    )
    assert last.scenario_id == (
        f"fhs-10d-{rows[-10].source_session.isoformat()}--{rows[-1].source_session.isoformat()}"
    )
    assert (
        result.scenarios[1].vector_identity.ordered_source_row_ids[:-1]
        == (first.ordered_source_row_ids[1:])
    )


def test_recursive_leverage_path_and_terminal_sum_match_hand_calculation() -> None:
    result = _market()
    fitted = _fitted()
    state = fitted.fitted_state
    assert isinstance(state, FilteredHistoricalState)
    factor = state.ordered_factor_fit_states[0]
    scenario = next(
        row
        for row in result.scenarios
        if row.vector_identity.ordered_fhs_variance_path is not None
        and any(
            step.generated_step_log_return < 0.0
            for step in row.vector_identity.ordered_fhs_variance_path
        )
    )
    vector = scenario.vector_identity
    path = vector.ordered_fhs_variance_path
    assert path is not None and len(path) == 10
    before = factor.one_step_forecast_variance
    generated: list[float] = []
    negative_seen = False
    for step in path:
        hand_return = step.normalized_residual * math.sqrt(before)
        square = hand_return * hand_return
        hand_after = (
            factor.omega
            + factor.alpha * square
            + (factor.gamma * square if hand_return < 0.0 else 0.0)
            + factor.beta * before
        )
        assert step.conditional_variance_before == before
        assert step.generated_step_log_return == hand_return
        assert step.conditional_variance_after == hand_after
        negative_seen = negative_seen or hand_return < 0.0
        generated.append(hand_return)
        before = hand_after
    assert negative_seen
    assert vector.ordered_joint_log_returns == (math.fsum(generated),)


def test_two_factor_steps_share_one_source_row_in_step_major_factor_order() -> None:
    market = _market_two_factors()
    vector = market.scenarios[0].vector_identity
    path = vector.ordered_fhs_variance_path
    assert path is not None
    factors = vector.ordered_risk_factor_ids
    assert len(factors) == 2
    assert tuple((row.step_index, row.risk_factor_id) for row in path) == tuple(
        (step, factor) for step in range(1, 11) for factor in factors
    )
    for step_index in range(10):
        block = path[step_index * 2 : (step_index + 1) * 2]
        assert len({row.source_session for row in block}) == 1
        assert len({row.source_schedule_index for row in block}) == 1
        assert len({row.source_row_id for row in block}) == 1
        assert block[0].source_row_id == vector.ordered_source_row_ids[step_index]


def test_enumeration_caches_each_source_row_id_once_without_identity_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected = _market()
    fitted = _fitted()
    original = NormalizedResidualRow.normalized_residual_row_id
    call_count = 0

    def counted(row: NormalizedResidualRow) -> str:
        nonlocal call_count
        call_count += 1
        return cast(str, original.__get__(row, NormalizedResidualRow))

    monkeypatch.setattr(
        NormalizedResidualRow,
        "normalized_residual_row_id",
        property(counted),
    )
    replay = enumerate_fhs_ten_session_scenarios(
        fitted_model=fitted,
        request=_evaluation_request(fitted),
    )

    assert call_count == 1_250
    assert replay.canonical_payload() == expected.canonical_payload()
    assert (
        replay.scenario_set_id
        == expected.scenario_set_id
        == ("sha256-94451d4c86b0a5fb08003bad47b4d1ec4279bf468c5b907ab1f0d2c079762762")
    )
    assert replay.scenarios[0].scenario_vector_id == (
        "sha256-7059fc1a327c0d1af1f16ebf7d572080313c6cf35ede45bf44e0e898a6b58d65"
    )
    assert replay.scenarios[-1].scenario_vector_id == (
        "sha256-67b9abfbfbe2ceebd597be21d245c7fcc0fed789f0285b99980a926c3287072f"
    )


def test_vector_identity_caches_one_post_validation_digest_and_replace_recomputes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _market_two_factors().scenarios[0].vector_identity
    expected_payload = source.identity_payload()
    expected_id = source.scenario_vector_id
    original_content_id = model_contracts._content_id
    call_count = 0

    def counted_content_id(prefix: str, payload: object) -> str:
        nonlocal call_count
        call_count += 1
        return original_content_id(prefix, payload)

    monkeypatch.setattr(model_contracts, "_content_id", counted_content_id)
    replay = replace(source)
    assert call_count == 1
    assert replay.identity_payload() == expected_payload
    assert replay.scenario_vector_id == expected_id
    assert replay.scenario_vector_id == expected_id
    assert call_count == 1

    changed = replace(replay, enumeration_index=replay.enumeration_index + 1)
    assert call_count == 2
    assert changed.identity_payload() != expected_payload
    assert changed.scenario_vector_id != expected_id

    path = replay.ordered_fhs_variance_path
    assert path is not None
    after = path[0].conditional_variance_after
    assert after is not None
    with pytest.raises(ModelContractError, match="ten_session_variance_continuity"):
        replace(
            replay,
            ordered_fhs_variance_path=(
                replace(path[0], conditional_variance_after=after + 1e-12),
                *path[1:],
            ),
        )
    with pytest.raises(ModelContractError, match="ordered_joint_log_returns"):
        replace(
            replay,
            ordered_joint_log_returns=(
                replay.ordered_joint_log_returns[0] + 1e-12,
                *replay.ordered_joint_log_returns[1:],
            ),
        )
    assert call_count == 2


def test_vector_identity_rejects_factor_step_continuity_and_return_reordering() -> None:
    vector = _market_two_factors().scenarios[0].vector_identity
    path = vector.ordered_fhs_variance_path
    assert path is not None

    with pytest.raises(ModelContractError, match="ordered_fhs_variance_path"):
        replace(vector, ordered_fhs_variance_path=(path[1], path[0], *path[2:]))
    with pytest.raises(ModelContractError, match="ordered_fhs_variance_path"):
        replace(
            vector,
            ordered_fhs_variance_path=(*path[2:4], *path[:2], *path[4:]),
        )

    after = path[0].conditional_variance_after
    assert after is not None
    with pytest.raises(ModelContractError, match="ten_session_variance_continuity"):
        replace(
            vector,
            ordered_fhs_variance_path=(
                replace(path[0], conditional_variance_after=after + 1e-12),
                *path[1:],
            ),
        )
    with pytest.raises(ModelContractError, match="ordered_joint_log_returns"):
        replace(
            vector,
            ordered_joint_log_returns=(
                vector.ordered_joint_log_returns[0] + 1e-12,
                *vector.ordered_joint_log_returns[1:],
            ),
        )


def test_symmetric_fallback_gamma_zero_path_has_no_leverage_term() -> None:
    market = _symmetric_market()
    factor = market._factor_recursion_states[0]
    assert factor.fallback_used is True
    assert factor.gamma == 0.0
    assert market.fallback_factor_ids == (factor.risk_factor_id,)
    assert "SYMMETRIC_GARCH_CALIBRATION_FALLBACK" in market.finding_codes
    path = market.scenarios[0].vector_identity.ordered_fhs_variance_path
    assert path is not None
    before = factor.one_step_forecast_variance
    for step in path:
        square = step.generated_step_log_return * step.generated_step_log_return
        expected = factor.omega + factor.alpha * square + factor.beta * before
        assert step.conditional_variance_before == before
        assert step.conditional_variance_after == expected
        before = expected


def test_deterministic_replay_and_contract_tampering_fail_closed() -> None:
    result = _market()
    replay = enumerate_fhs_ten_session_scenarios(
        fitted_model=_fitted(),
        request=_evaluation_request(),
    )
    assert replay.canonical_payload() == result.canonical_payload()
    vector = result.scenarios[0].vector_identity
    path = vector.ordered_fhs_variance_path
    assert path is not None
    assert path[0].conditional_variance_after is not None
    assert path[-1].conditional_variance_after is not None
    with pytest.raises(ModelContractError, match="ten_session_variance_continuity"):
        replace(
            vector,
            ordered_fhs_variance_path=(
                replace(
                    path[0], conditional_variance_after=path[0].conditional_variance_after + 1e-12
                ),
                *path[1:],
            ),
        )
    forged_last = replace(
        path[-1],
        conditional_variance_after=path[-1].conditional_variance_after + 1e-12,
    )
    forged_vector = replace(vector, ordered_fhs_variance_path=(*path[:-1], forged_last))
    forged_scenario = replace(result.scenarios[0], vector_identity=forged_vector)
    forged_entry = replace(
        result.scenario_set_identity.ordered_scenarios[0],
        scenario_vector_id=forged_vector.scenario_vector_id,
    )
    forged_identity = replace(
        result.scenario_set_identity,
        ordered_scenarios=(
            forged_entry,
            *result.scenario_set_identity.ordered_scenarios[1:],
        ),
    )
    with pytest.raises(FilteredHistoricalSimulationError, match="RECURSION_MISMATCH"):
        replace(
            result,
            scenario_set_identity=forged_identity,
            scenarios=(forged_scenario, *result.scenarios[1:]),
        )
    with pytest.raises(FilteredHistoricalSimulationError, match="LINEAGE_MISMATCH"):
        replace(result, finding_codes=("not-a-stable-code",))


def test_gap_reduced_count_and_scenario_or_rng_inputs_fail_without_substitution() -> None:
    short = construct_filtered_historical_model(
        _descriptor(),
        _request(750, factor_count=1),
        fit_factor=_deterministic_fit,
    ).fitted_model
    with pytest.raises(
        FilteredHistoricalSimulationError,
        match="TEN_SESSION_HISTORY_REQUIRES_1250_ROWS",
    ):
        enumerate_fhs_ten_session_scenarios(
            fitted_model=short,
            request=_evaluation_request(short),
        )
    gap = construct_filtered_historical_model(
        _descriptor(),
        _request(1250, factor_count=1, gap=True),
        fit_factor=_deterministic_fit,
    ).fitted_model
    with pytest.raises(
        FilteredHistoricalSimulationError,
        match="TEN_SESSION_HISTORY_NOT_CONSECUTIVE",
    ):
        enumerate_fhs_ten_session_scenarios(
            fitted_model=gap,
            request=_evaluation_request(gap),
        )
    with pytest.raises(FilteredHistoricalSimulationError, match="FIELD_INAPPLICABLE"):
        enumerate_fhs_ten_session_scenarios(
            fitted_model=_fitted(),
            request=replace(_evaluation_request(), requested_scenario_count=1241),
        )
    with pytest.raises(FilteredHistoricalSimulationError, match="CONFIDENCE_UNSUPPORTED"):
        enumerate_fhs_ten_session_scenarios(
            fitted_model=_fitted(),
            request=replace(_evaluation_request(), requested_var_confidences=(0.99,)),
        )
