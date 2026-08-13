"""M3-006 normal-MC allocation, stream planning, and return generation."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import UTC, date, datetime

import numpy as np
import pytest

import equity_risk_engine.simulation.streams as streams_module
from equity_risk_engine.domain.vocabulary import FailureCode, HistoricalMode
from equity_risk_engine.models.contracts import (
    DeltaNormalCovarianceState,
    EvaluationMethod,
    FittedModel,
    Horizon,
    ModelDescriptor,
    ModelEvaluationRequest,
    ModelFamily,
    ModelFitRequest,
    OutputDiscriminant,
    ScenarioProfile,
    StorageProfile,
)
from equity_risk_engine.risk.covariance import estimate_ledoit_wolf_covariance
from equity_risk_engine.simulation.normal_mc import (
    NormalMCError,
    NormalMCStreamPlan,
    allocate_normal_mc_scenarios,
    generate_normal_mc_market_scenarios,
    iter_normal_mc_market_scenario_batches,
    prepare_normal_mc_market_scenario_stream,
    validate_normal_mc_stream_plan,
)
from equity_risk_engine.simulation.streams import draw_standard_normals

SHA_1 = "sha256-" + "1" * 64
SHA_2 = "sha256-" + "2" * 64
SHA_3 = "sha256-" + "3" * 64
SHA_4 = "sha256-" + "4" * 64


def _fitted() -> FittedModel:
    descriptor = ModelDescriptor(
        model_family=ModelFamily.DELTA_NORMAL,
        code_source_id="code-source-v1",
    )
    request = ModelFitRequest(
        child_calculation_id=SHA_1,
        code_source_id=descriptor.code_source_id,
        numerical_execution_profile_id="numerical-v1",
        forecast_as_of=datetime(2026, 8, 7, 20, tzinfo=UTC),
        forecast_session=date(2026, 8, 7),
        return_snapshot_id=SHA_2,
        source_market_snapshot_id=SHA_3,
        selected_return_dates=(
            date(2026, 8, 4),
            date(2026, 8, 5),
            date(2026, 8, 6),
            date(2026, 8, 7),
        ),
        ordered_risk_factor_ids=("risk-a", "risk-b"),
        return_matrix=((0.01, -0.02), (0.03, 0.01), (-0.02, 0.02), (0.0, -0.01)),
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        source_hashes=(SHA_4,),
        estimation_window_policy_id="LATEST_1250_MINIMUM_750_V1",
        data_quality_policy_id="EQUITY_RETURN_QUALITY_V1",
        model_configuration_id=descriptor.model_configuration_id,
    )
    estimate = estimate_ledoit_wolf_covariance(request.return_matrix, require_cholesky=True)
    return FittedModel(
        descriptor=descriptor,
        fit_request=request,
        fitted_state=DeltaNormalCovarianceState(estimate),
    )


def _plan(*, root_seed: int = 123) -> NormalMCStreamPlan:
    return NormalMCStreamPlan(
        fitted_model=_fitted(),
        child_calculation_id=SHA_1,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
        total_scenario_count=10_000,
        root_seed=root_seed,
    )


def _request(fitted: FittedModel, plan: NormalMCStreamPlan) -> ModelEvaluationRequest:
    return ModelEvaluationRequest(
        child_calculation_id=SHA_1,
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
        horizon=Horizon.ONE_US_SESSION,
        requested_var_confidences=(0.95, 0.975, 0.99),
        requested_es_confidences=(0.975, 0.99),
        ordered_risk_factor_ids=fitted.fit_request.ordered_risk_factor_ids,
        requested_output=OutputDiscriminant.SCENARIO,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        requested_scenario_count=10_000,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
        semantic_stream_identity=plan.canonical_payload(),
    )


def test_exact_twenty_replication_remainder_allocation_and_identifiers() -> None:
    allocation = allocate_normal_mc_scenarios(10_003)
    assert allocation == (501, 501, 501) + (500,) * 17
    assert len(allocation) == 20
    assert sum(allocation) == 10_003

    plan = _plan()
    assert tuple(row.scenario_count for row in plan.replications) == (500,) * 20
    assert plan.replications[0].scenario_id_range == (
        "rep-0000/scenario-00000000",
        "rep-0000/scenario-00000499",
    )
    assert plan.replications[-1].scenario_id_range == (
        "rep-0019/scenario-00000000",
        "rep-0019/scenario-00000499",
    )
    assert all(row.pooled_scenario_weight == 1.0 / 10_000 for row in plan.replications)
    assert all(row.replication_scenario_weight == 1.0 / 500 for row in plan.replications)


def test_valid_plan_matches_request_using_canonical_date_encoding() -> None:
    fitted = _fitted()
    plan = NormalMCStreamPlan(
        fitted_model=fitted,
        child_calculation_id=SHA_1,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
        total_scenario_count=10_000,
        root_seed=9,
    )
    request = _request(fitted, plan)

    assert (
        validate_normal_mc_stream_plan(
            plan=plan,
            descriptor=fitted.descriptor,
            fitted_model=fitted,
            request=request,
        )
        is plan
    )
    payload = plan.canonical_payload()
    assert payload["root_seed"] == 9
    assert plan.target_session == date(2026, 8, 10)
    assert len(plan.replications) == 20
    assert all(
        row.semantic_key.child_calculation_id == request.child_calculation_id
        for row in plan.replications
    )


def test_generation_matches_exact_cholesky_transform_replays_and_is_stably_ordered() -> None:
    fitted = _fitted()
    plan = NormalMCStreamPlan(
        fitted_model=fitted,
        child_calculation_id=SHA_1,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
        total_scenario_count=10_000,
        root_seed=77,
    )
    state = fitted.fitted_state
    assert type(state) is DeltaNormalCovarianceState
    generated = generate_normal_mc_market_scenarios(plan=plan, covariance_state=state)
    replay = generate_normal_mc_market_scenarios(plan=plan, covariance_state=state)

    draws = draw_standard_normals(
        key=plan.replications[0].semantic_key,
        root_seed=plan.root_seed,
        replication_scenario_count=500,
        factor_count=2,
    )
    expected = (
        np.array(draws.rows, dtype=np.float64)
        @ np.linalg.cholesky(np.array(state.covariance, dtype=np.float64)).T
    )
    assert generated == replay
    assert generated.scenarios[0].ordered_log_returns == tuple(
        float(value) for value in expected[0]
    )
    assert generated.scenarios[499].scenario_id == "rep-0000/scenario-00000499"
    assert generated.scenarios[500].scenario_id == "rep-0001/scenario-00000000"
    assert generated.scenarios[-1].scenario_id == "rep-0019/scenario-00000499"
    assert all(row.pooled_weight == 1.0 / 10_000 for row in generated.scenarios)
    assert all(row.replication_weight == 1.0 / 500 for row in generated.scenarios)
    assert generated.transform_expression == "R=Z@cholesky(C).T"
    assert len(generated.replication_evidence) == 20


def test_legal_batches_preserve_bitwise_logical_rows_and_ids() -> None:
    fitted = _fitted()
    plan = NormalMCStreamPlan(
        fitted_model=fitted,
        child_calculation_id=SHA_1,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
        total_scenario_count=10_000,
        root_seed=991,
    )
    state = fitted.fitted_state
    assert type(state) is DeltaNormalCovarianceState
    unbatched = generate_normal_mc_market_scenarios(plan=plan, covariance_state=state)
    batched = generate_normal_mc_market_scenarios(
        plan=plan,
        covariance_state=state,
        batch_partitions=tuple((1, 99, 400) for _ in range(20)),
    )
    assert batched.scenarios == unbatched.scenarios
    assert batched.scenario_set_id == unbatched.scenario_set_id
    assert batched.replication_evidence == unbatched.replication_evidence


def test_internal_matrix_iterator_exactly_matches_public_draw_oracle() -> None:
    fitted = _fitted()
    plan = NormalMCStreamPlan(
        fitted_model=fitted,
        child_calculation_id=SHA_1,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
        total_scenario_count=10_000,
        root_seed=991,
    )
    state = fitted.fitted_state
    assert type(state) is DeltaNormalCovarianceState
    partitions = tuple((1, 99, 400) for _ in range(20))
    expected = generate_normal_mc_market_scenarios(
        plan=plan,
        covariance_state=state,
        batch_partitions=partitions,
    )
    stream = prepare_normal_mc_market_scenario_stream(plan=plan, covariance_state=state)
    batches = tuple(
        iter_normal_mc_market_scenario_batches(
            stream=stream,
            batch_partitions=partitions,
        )
    )

    assert tuple(row for batch in batches for row in batch.scenarios) == expected.scenarios
    assert tuple(batch.replication_evidence for batch in batches) == (expected.replication_evidence)
    assert all(batch.stream_plan_id == plan.stream_plan_id for batch in batches)
    assert all(batch.scenario_set_id == expected.scenario_set_id for batch in batches)


def test_plan_profile_root_batch_covariance_and_nonfinite_transform_fail_typed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fitted = _fitted()
    with pytest.raises(NormalMCError) as captured:
        NormalMCStreamPlan(
            fitted_model=fitted,
            child_calculation_id=SHA_1,
            storage_profile=StorageProfile.FULL_DAILY_RISK,
            scenario_profile=ScenarioProfile.DEVELOPMENT,
            total_scenario_count=100_000,
            root_seed=1,
        )
    assert captured.value.code == FailureCode("NORMAL_MC_SCENARIO_PROFILE_INVALID")
    with pytest.raises(NormalMCError, match="NORMAL_MC_ROOT_SEED_INVALID"):
        NormalMCStreamPlan(
            fitted_model=fitted,
            child_calculation_id=SHA_1,
            storage_profile=StorageProfile.FULL_DAILY_RISK,
            scenario_profile=ScenarioProfile.DEVELOPMENT,
            total_scenario_count=10_000,
            root_seed=-1,
        )

    plan = NormalMCStreamPlan(
        fitted_model=fitted,
        child_calculation_id=SHA_1,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
        total_scenario_count=10_000,
        root_seed=1,
    )
    state = fitted.fitted_state
    assert type(state) is DeltaNormalCovarianceState
    with pytest.raises(NormalMCError, match="NORMAL_MC_BATCH_PARTITION_INVALID"):
        generate_normal_mc_market_scenarios(
            plan=plan,
            covariance_state=state,
            batch_partitions=((500,),),
        )

    original = draw_standard_normals

    def nonfinite(**kwargs: object) -> object:
        draws = original(**kwargs)
        return replace(
            draws,
            rows=((math.inf, 0.0),) * draws.evidence.replication_scenario_count,
        )

    monkeypatch.setattr(
        "equity_risk_engine.simulation.normal_mc.draw_standard_normals",
        nonfinite,
    )
    with pytest.raises(NormalMCError, match="NORMAL_MC_TRANSFORM_NONFINITE"):
        generate_normal_mc_market_scenarios(plan=plan, covariance_state=state)

    stream = prepare_normal_mc_market_scenario_stream(plan=plan, covariance_state=state)
    original_matrix = streams_module._draw_standard_normal_matrix

    def nonfinite_matrix(**kwargs: object) -> object:
        evidence, matrix = original_matrix(**kwargs)
        matrix[0, 0] = np.inf
        return evidence, matrix

    monkeypatch.setattr(
        "equity_risk_engine.simulation.normal_mc._draw_standard_normal_matrix",
        nonfinite_matrix,
    )
    with pytest.raises(NormalMCError, match="NORMAL_MC_TRANSFORM_NONFINITE"):
        tuple(
            iter_normal_mc_market_scenario_batches(
                stream=stream,
                replication_indices=(0,),
            )
        )


def test_semantic_identity_mutation_fails_closed() -> None:
    fitted = _fitted()
    plan = NormalMCStreamPlan(
        fitted_model=fitted,
        child_calculation_id=SHA_1,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
        total_scenario_count=10_000,
        root_seed=5,
    )
    changed = plan.canonical_payload()
    changed["root_seed"] = 6
    request = ModelEvaluationRequest(
        child_calculation_id=SHA_1,
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
        horizon=Horizon.ONE_US_SESSION,
        requested_var_confidences=(0.95, 0.975, 0.99),
        requested_es_confidences=(0.975, 0.99),
        ordered_risk_factor_ids=fitted.fit_request.ordered_risk_factor_ids,
        requested_output=OutputDiscriminant.SCENARIO,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        requested_scenario_count=10_000,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
        semantic_stream_identity=changed,
    )
    with pytest.raises(NormalMCError) as captured:
        validate_normal_mc_stream_plan(
            plan=plan,
            descriptor=fitted.descriptor,
            fitted_model=fitted,
            request=request,
        )
    assert captured.value.code == FailureCode("NORMAL_MC_STREAM_IDENTITY_MISMATCH")
