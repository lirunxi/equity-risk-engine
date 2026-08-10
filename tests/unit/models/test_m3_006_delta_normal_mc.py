"""M3-006 delta-normal normal-MC validation capability composition."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import cast

from equity_risk_engine.data.snapshots import RetailPortfolioSnapshot
from equity_risk_engine.domain.vocabulary import HistoricalMode, ResultAvailability
from equity_risk_engine.models.contracts import (
    NORMAL_MONTE_CARLO_VALIDATION_ID,
    EvaluationMethod,
    EvaluationOutcomeStatus,
    FittedModel,
    Horizon,
    ModelEvaluationRequest,
    ModelFamily,
    ModelFitRequest,
    OutputDiscriminant,
    ScenarioModelOutput,
    ScenarioProfile,
    StorageProfile,
)
from equity_risk_engine.models.delta_normal import (
    ESTIMATION_WINDOW_POLICY_ID,
    DeltaNormalModel,
)
from equity_risk_engine.risk.normal_mc import (
    NormalMCRiskOutcomeStatus,
    calculate_normal_mc_risk,
)
from equity_risk_engine.simulation.normal_mc import (
    NormalMCStreamPlan,
    generate_normal_mc_market_scenarios,
)
from equity_risk_engine.valuation.normal_mc import value_normal_mc_scenarios
from equity_risk_engine.valuation.retail import (
    RetailValuationOrigin,
    RetailValuationOriginHolding,
)

SHA_1 = "sha256-" + "1" * 64
SHA_2 = "sha256-" + "2" * 64
SHA_3 = "sha256-" + "3" * 64
SHA_4 = "sha256-" + "4" * 64


def _fitted() -> tuple[DeltaNormalModel, FittedModel]:
    model = DeltaNormalModel(code_source_id="code-source-v1")
    descriptor = model.descriptor()
    count = 750
    start = date(2020, 1, 1)
    request = ModelFitRequest(
        child_calculation_id=SHA_1,
        code_source_id=descriptor.code_source_id,
        numerical_execution_profile_id="numerical-v1",
        forecast_as_of=datetime(2026, 8, 7, 20, tzinfo=UTC),
        forecast_session=date(2026, 8, 7),
        return_snapshot_id=SHA_2,
        source_market_snapshot_id=SHA_3,
        selected_return_dates=tuple(start + timedelta(days=index) for index in range(count)),
        ordered_risk_factor_ids=("risk-a", "risk-b"),
        return_matrix=tuple(
            (
                float(0.012 * math.sin(0.17 * index) + index * 1e-8),
                float(0.009 * math.cos(0.11 * index) - index * 2e-8),
            )
            for index in range(count)
        ),
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        source_hashes=(SHA_4,),
        estimation_window_policy_id=ESTIMATION_WINDOW_POLICY_ID,
        data_quality_policy_id="EQUITY_RETURN_QUALITY_V1",
        model_configuration_id=descriptor.model_configuration_id,
    )
    outcome = model.fit(request)
    assert outcome.fitted_model is not None
    return model, outcome.fitted_model


def _plan(fitted: FittedModel, *, root_seed: int = 42) -> NormalMCStreamPlan:
    return NormalMCStreamPlan(
        fitted_model=fitted,
        child_calculation_id=SHA_1,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
        total_scenario_count=10_000,
        root_seed=root_seed,
    )


def _request(
    fitted: FittedModel,
    plan_identity: object,
) -> ModelEvaluationRequest:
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
        semantic_stream_identity=plan_identity,
    )


def _all_mapping_keys(value: object) -> set[str]:
    if isinstance(value, dict):
        mapping_keys = set(value)
        for nested in value.values():
            mapping_keys.update(_all_mapping_keys(nested))
        return mapping_keys
    if isinstance(value, list):
        list_keys: set[str] = set()
        for nested in value:
            list_keys.update(_all_mapping_keys(nested))
        return list_keys
    return set()


def _origin() -> RetailValuationOrigin:
    holdings = tuple(
        RetailValuationOriginHolding(
            security_id=f"risk-{letter}",
            user_ticker=letter.upper(),
            provider_resolution_id=f"resolution-{letter}",
            allocation_amount=allocation,
            weight=weight,
            approved_current_mark=Decimal("100"),
            origin_adjusted_close=Decimal("100"),
            raw_source_revision_id=f"revision-{letter}",
            data_vintage_id="vintage-1",
        )
        for letter, allocation, weight in (
            ("a", Decimal("600"), Decimal("0.6")),
            ("b", Decimal("400"), Decimal("0.4")),
        )
    )
    origin = object.__new__(RetailValuationOrigin)
    object.__setattr__(origin, "holdings", holdings)
    object.__setattr__(origin, "current_value", Decimal("1000"))
    object.__setattr__(origin, "valuation_origin_id", SHA_3)
    object.__setattr__(
        origin,
        "portfolio_snapshot",
        cast(RetailPortfolioSnapshot, SimpleNamespace(portfolio_snapshot_id=SHA_4)),
    )
    return origin


def test_model_activates_validation_only_scenario_capability_without_financial_leakage() -> None:
    model, fitted = _fitted()
    descriptor_before = model.descriptor()
    plan = _plan(fitted)
    outcome = model.evaluate(fitted, _request(fitted, plan.canonical_payload()), plan)

    assert outcome.status is EvaluationOutcomeStatus.EVALUATION_COMPLETED
    assert type(outcome.output) is ScenarioModelOutput
    output = outcome.output
    assert output.evaluation_method is EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION
    assert output.stream_lineage.state is ResultAvailability.AVAILABLE
    assert output.stream_lineage.value is not None
    assert output.stream_lineage.value.canonical_payload()["stream_plan_id"] == plan.stream_plan_id
    scenario_payload = output.scenario_payload.canonical_payload()
    assert scenario_payload["scenario_count"] == 10_000
    assert scenario_payload["validation_only"] is True
    stream_plan_payload = cast(dict[str, object], scenario_payload["stream_plan"])
    assert stream_plan_payload["evaluation_algorithm_id"] == (NORMAL_MONTE_CARLO_VALIDATION_ID)
    assert not {
        "allocation_amount",
        "holding_pnl",
        "loss",
        "mark",
        "portfolio_pnl",
        "position",
        "scenario_loss",
        "scenario_pnl",
        "scenario_value",
    } & _all_mapping_keys(scenario_payload)
    diagnostics = outcome.diagnostics.payload.canonical_payload()
    assert diagnostics["validation_only"] is True
    assert diagnostics["valuation_boundary"] == "DOWNSTREAM_VALUATION_REQUIRED"
    assert diagnostics["contribution_availability"] == {
        "reason_code": "NORMAL_MC_VALIDATION_HAS_NO_PROMOTED_CONTRIBUTIONS",
        "state": "NOT_APPLICABLE",
    }
    assert model.descriptor() == descriptor_before
    assert model.descriptor().model_family is ModelFamily.DELTA_NORMAL
    assert [row.evaluation_method for row in model.capabilities()] == [
        EvaluationMethod.ANALYTICAL,
        EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
    ]


def test_generation_composes_with_downstream_shared_valuation_and_common_risk() -> None:
    _model, fitted = _fitted()
    plan = _plan(fitted, root_seed=99)
    generated = generate_normal_mc_market_scenarios(
        plan=plan,
        covariance_state=fitted.fitted_state,
    )
    valued = value_normal_mc_scenarios(
        market_scenarios=generated,
        origin=_origin(),
    )
    risk = calculate_normal_mc_risk(
        valued_scenarios=valued,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
    )

    assert len(generated.scenarios) == len(valued.scenarios) == 10_000
    assert all(
        generated_row.scenario_id == valued_row.scenario_id
        for generated_row, valued_row in zip(
            generated.scenarios,
            valued.scenarios,
            strict=True,
        )
    )
    assert risk.outcome_status is NormalMCRiskOutcomeStatus.COMPLETED_WITH_WARNINGS
    assert len(risk.statistics) == 5
    assert not hasattr(generated.scenarios[0], "portfolio_loss")
    assert hasattr(valued.scenarios[0], "portfolio_loss")


def test_random_stream_type_and_semantic_identity_mismatch_are_typed_failures() -> None:
    model, fitted = _fitted()
    plan = _plan(fitted)
    invalid_type = model.evaluate(
        fitted,
        _request(fitted, plan.canonical_payload()),
        object(),
    )
    assert invalid_type.status is EvaluationOutcomeStatus.EVALUATION_FAILED
    assert str(invalid_type.findings[0].finding_code) == "NORMAL_MC_STREAM_PLAN_INVALID"

    changed = plan.canonical_payload()
    changed["root_seed"] = 43
    mismatch = model.evaluate(fitted, _request(fitted, changed), plan)
    assert mismatch.status is EvaluationOutcomeStatus.EVALUATION_FAILED
    assert str(mismatch.findings[0].finding_code) == "NORMAL_MC_STREAM_IDENTITY_MISMATCH"


def test_fixed_seed_model_replay_is_exact() -> None:
    model, fitted = _fitted()
    plan = _plan(fitted, root_seed=123456)
    request = _request(fitted, plan.canonical_payload())
    first = model.evaluate(fitted, request, plan)
    replay = model.evaluate(fitted, request, plan)
    assert first == replay
