from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime
from typing import Any, cast

import numpy as np
import pytest

from equity_risk_engine.domain.canonical import canonical_json
from equity_risk_engine.domain.findings import CanonicalObject, ControlFinding
from equity_risk_engine.domain.vocabulary import (
    FailureCode,
    FindingCode,
    FindingDisposition,
    FindingScope,
    FindingSeverity,
    FindingStage,
    HistoricalMode,
    ResultAvailability,
)
from equity_risk_engine.models.contracts import (
    ANALYTICAL_DELTA_NORMAL_ID,
    CONFIGURATION_SCHEMA_VERSION,
    DELTA_NORMAL_COVARIANCE_FIT_ID,
    DIAGNOSTICS_SCHEMA_VERSION,
    EMPIRICAL_HISTORICAL_ENUMERATION_ID,
    EQUAL_WEIGHT_POLICY_ID,
    FITTED_MODEL_IDENTITY_SCHEMA_VERSION,
    HISTORICAL_WINDOW_FIT_ID,
    MODEL_IDENTITY_SCHEMA_VERSION,
    NORMAL_MONTE_CARLO_VALIDATION_ID,
    ONE_SESSION_ES_CONFIDENCES,
    ONE_SESSION_VAR_CONFIDENCES,
    UNCHANGED_ROW_POLICY_ID,
    AnalyticalRiskOutput,
    AvailabilityEnvelope,
    DeltaNormalCovarianceState,
    EvaluationCapability,
    EvaluationMethod,
    EvaluationOutcomeStatus,
    FitOutcomeStatus,
    FittedModel,
    HistoricalWindowState,
    Horizon,
    MarketModel,
    ModelContractError,
    ModelDescriptor,
    ModelDiagnostics,
    ModelEvaluationOutcome,
    ModelEvaluationRequest,
    ModelEvaluationResultKey,
    ModelFamily,
    ModelFitOutcome,
    ModelFitRequest,
    OutputDiscriminant,
    ScenarioModelOutput,
    ScenarioProfile,
    StorageProfile,
    StreamPurpose,
    validate_evaluation_request,
    validate_fit_request,
    validate_unique_evaluation_pairs,
)
from equity_risk_engine.risk.covariance import estimate_ledoit_wolf_covariance
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput

SHA_1 = "sha256-" + "1" * 64
SHA_2 = "sha256-" + "2" * 64
SHA_3 = "sha256-" + "3" * 64
SHA_4 = "sha256-" + "4" * 64


def _descriptor(family: ModelFamily = ModelFamily.DELTA_NORMAL) -> ModelDescriptor:
    return ModelDescriptor(model_family=family, code_source_id="code-source-v1")


def _fit_request(
    descriptor: ModelDescriptor,
    *,
    forecast_as_of: datetime = datetime(2026, 8, 7, 20, tzinfo=UTC),
    return_snapshot_id: str = SHA_2,
) -> ModelFitRequest:
    return ModelFitRequest(
        child_calculation_id=SHA_1,
        code_source_id=descriptor.code_source_id,
        numerical_execution_profile_id="numerical-v1",
        forecast_as_of=forecast_as_of,
        forecast_session=date(2026, 8, 7),
        return_snapshot_id=return_snapshot_id,
        source_market_snapshot_id=SHA_3,
        selected_return_dates=(
            date(2026, 8, 4),
            date(2026, 8, 5),
            date(2026, 8, 6),
            date(2026, 8, 7),
        ),
        ordered_risk_factor_ids=("risk-a", "risk-b"),
        return_matrix=((0.01, -0.01), (0.02, 0.0), (-0.01, 0.01), (0.0, 0.02)),
        historical_mode=HistoricalMode.STRICT_POINT_IN_TIME,
        source_hashes=(SHA_4,),
        estimation_window_policy_id="LATEST_1250_MINIMUM_750_V1",
        data_quality_policy_id="EQUITY_RETURN_QUALITY_V1",
        model_configuration_id=descriptor.model_configuration_id,
    )


def _fitted_delta() -> FittedModel:
    descriptor = _descriptor()
    request = _fit_request(descriptor)
    state = DeltaNormalCovarianceState(estimate_ledoit_wolf_covariance(request.return_matrix))
    return FittedModel(descriptor=descriptor, fit_request=request, fitted_state=state)


def _fitted_historical() -> FittedModel:
    descriptor = _descriptor(ModelFamily.HISTORICAL_SIMULATION)
    request = _fit_request(descriptor)
    state = HistoricalWindowState(
        selected_end_sessions=request.selected_return_dates,
        return_snapshot_id=request.return_snapshot_id,
    )
    return FittedModel(descriptor=descriptor, fit_request=request, fitted_state=state)


def test_golden_v1_historical_fitted_id_remains_immutable() -> None:
    assert _fitted_historical().fitted_model_id == (
        "fitted-model-sha256-e7c75bf196b8e9bc47a320a32a8ab56fbf7486a0aeb9aee68fd54fe62c128cc3"
    )


def _analytical_exposure() -> AnalyticalExposureInput:
    return AnalyticalExposureInput(
        portfolio_snapshot_id=SHA_4,
        valuation_policy_id="SYNTHETIC_ANALYTICAL_VALUATION_V1",
        currency="USD",
        current_value=100.0,
        ordered_risk_factor_ids=("risk-a", "risk-b"),
        signed_dollar_exposures=(60.0, 40.0),
    )


def _evaluation_request(
    fitted: FittedModel,
    method: EvaluationMethod,
    *,
    output: OutputDiscriminant,
    scenario_count: int | None = None,
    scenario_profile: ScenarioProfile | None = None,
    stream: object = None,
    exposure: object = None,
    horizon: Horizon = Horizon.ONE_US_SESSION,
) -> ModelEvaluationRequest:
    return ModelEvaluationRequest(
        child_calculation_id=SHA_1,
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=method,
        horizon=horizon,
        requested_var_confidences=ONE_SESSION_VAR_CONFIDENCES,
        requested_es_confidences=ONE_SESSION_ES_CONFIDENCES,
        ordered_risk_factor_ids=fitted.fit_request.ordered_risk_factor_ids,
        requested_output=output,
        storage_profile=StorageProfile.FULL_DAILY_RISK,
        requested_scenario_count=scenario_count,
        scenario_profile=scenario_profile,
        semantic_stream_identity=stream,
        analytical_exposure=exposure,
    )


def _finding(
    severity: FindingSeverity,
    *,
    disposition: FindingDisposition = FindingDisposition.UNRESOLVED,
) -> ControlFinding:
    return ControlFinding(
        finding_code=FindingCode(f"MODEL_{severity.value}"),
        severity=severity,
        stage=FindingStage.FIT,
        scope=FindingScope.MODEL,
        entity_ids=("model-a",),
        message=f"{severity.value} diagnostic",
        context={},
        policy_version="MODEL_POLICY_V1",
        disposition=disposition,
        diagnostic_reference="diagnostic-a",
    )


def test_closed_vocabulary_contains_current_release_one_values_only() -> None:
    assert [item.value for item in ModelFamily] == [
        "DELTA_NORMAL",
        "HISTORICAL_SIMULATION",
        "FILTERED_HISTORICAL_SIMULATION",
        "STUDENT_T",
    ]
    assert [item.value for item in EvaluationMethod] == [
        "ANALYTICAL",
        "NORMAL_MONTE_CARLO_VALIDATION",
        "EMPIRICAL_HISTORICAL",
        "DIRECT_HISTORICAL_10D_CONTROL",
        "DETERMINISTIC_FILTERED_HISTORICAL_1D",
        "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
        "ANALYTICAL_DELTA_T",
    ]
    assert list(OutputDiscriminant) == [
        OutputDiscriminant.ANALYTICAL_RISK,
        OutputDiscriminant.SCENARIO,
    ]
    assert list(StreamPurpose) == [
        StreamPurpose.FIT,
        StreamPurpose.SCENARIO,
        StreamPurpose.UNCERTAINTY,
    ]
    assert list(Horizon) == [Horizon.ONE_US_SESSION, Horizon.TEN_US_SESSIONS]


def test_golden_delta_normal_configuration_model_preimage_and_ids() -> None:
    descriptor = _descriptor()

    assert descriptor.model_configuration_id == (
        "config-sha256-f53704ae236ec66263b8f5ac832da1ab79f69505983c5e7d11182d32e8cc663d"
    )
    assert descriptor.model_id == (
        "model-sha256-cf8e6d58153eaeb6ca62b035e1311105e8f25b0db21067865a0c1e6ae5d0e4c6"
    )
    assert descriptor.identity_payload() == {
        "code_source_id": "code-source-v1",
        "evaluation_capabilities": [
            {
                "evaluation_algorithm_id": ANALYTICAL_DELTA_NORMAL_ID,
                "evaluation_method": "ANALYTICAL",
                "output_discriminant": "ANALYTICAL_RISK",
            },
            {
                "evaluation_algorithm_id": NORMAL_MONTE_CARLO_VALIDATION_ID,
                "evaluation_method": "NORMAL_MONTE_CARLO_VALIDATION",
                "output_discriminant": "SCENARIO",
            },
        ],
        "fit_algorithm_id": DELTA_NORMAL_COVARIANCE_FIT_ID,
        "model_configuration_id": descriptor.model_configuration_id,
        "model_family": "DELTA_NORMAL",
        "model_identity_schema_version": MODEL_IDENTITY_SCHEMA_VERSION,
        "model_semantic_version": "1.0.0",
        "registered_model_slug": "delta-normal",
    }
    assert descriptor.configuration_schema_version == CONFIGURATION_SCHEMA_VERSION
    assert descriptor.diagnostics_schema_version == DIAGNOSTICS_SCHEMA_VERSION


def test_golden_historical_configuration_registry_and_ids() -> None:
    descriptor = _descriptor(ModelFamily.HISTORICAL_SIMULATION)

    assert descriptor.model_configuration_id == (
        "config-sha256-bdb615fcb69b5d1b22547262f68b7e89e33ed033b7043c926b144a747c04d8ba"
    )
    assert descriptor.model_id == (
        "model-sha256-e76abab6c0345968f80c1c0d62c311ddbe5c3f9fc5366f431b4e9c7f7ca39ff8"
    )
    assert descriptor.fit_algorithm_id == HISTORICAL_WINDOW_FIT_ID
    assert descriptor.supported_evaluation_capabilities[0].identity_payload() == {
        "evaluation_algorithm_id": EMPIRICAL_HISTORICAL_ENUMERATION_ID,
        "evaluation_method": "EMPIRICAL_HISTORICAL",
        "output_discriminant": "SCENARIO",
    }
    assert descriptor.configuration_payload() == {
        "configuration_schema_version": "1.0",
        "historical_return_policy_id": UNCHANGED_ROW_POLICY_ID,
        "scenario_weight_policy_id": EQUAL_WEIGHT_POLICY_ID,
    }


def test_identity_mutations_change_digests_and_unsupported_versions_fail() -> None:
    first = _descriptor()
    changed_source = ModelDescriptor(
        model_family=ModelFamily.DELTA_NORMAL,
        code_source_id="code-source-v2",
    )
    historical = _descriptor(ModelFamily.HISTORICAL_SIMULATION)

    assert len({first.model_id, changed_source.model_id, historical.model_id}) == 3
    assert first.model_configuration_id == changed_source.model_configuration_id
    advanced = {
        ModelDescriptor(model_family=family, code_source_id="code-source-v1").model_id
        for family in (ModelFamily.FILTERED_HISTORICAL_SIMULATION, ModelFamily.STUDENT_T)
    }
    assert len(advanced | {first.model_id, historical.model_id}) == 4
    for family in (ModelFamily.FILTERED_HISTORICAL_SIMULATION, ModelFamily.STUDENT_T):
        with pytest.raises(ModelContractError) as captured:
            ModelDescriptor(
                model_family=family,
                code_source_id="code-source-v1",
                model_semantic_version="1.0.0",
            )
        assert captured.value.code == FailureCode("MODEL_VERSION_INVALID")

    with pytest.raises(ModelContractError):
        EvaluationCapability(
            EvaluationMethod.ANALYTICAL_DELTA_T,
            OutputDiscriminant.ANALYTICAL_RISK,
            "ANALYTICAL_DELTA_T_V1",
            False,
        )


def test_fit_request_has_exact_finite_python_boundary_and_lineage_matching() -> None:
    descriptor = _descriptor()
    request = _fit_request(descriptor)

    validate_fit_request(descriptor, request)
    assert request.selected_return_dates[0] == date(2026, 8, 4)
    assert request.return_matrix[0] == (0.01, -0.01)
    assert all(type(value) is float for row in request.return_matrix for value in row)

    changed = ModelDescriptor(
        model_family=ModelFamily.DELTA_NORMAL,
        code_source_id="code-source-v2",
    )
    with pytest.raises(ModelContractError) as captured:
        validate_fit_request(changed, request)
    assert captured.value.code == FailureCode("MODEL_FIT_LINEAGE_MISMATCH")


def test_fit_request_rejects_numpy_values_dimensions_order_and_nonfinite_data() -> None:
    descriptor = _descriptor()
    base = _fit_request(descriptor)
    values = {
        "child_calculation_id": base.child_calculation_id,
        "code_source_id": base.code_source_id,
        "numerical_execution_profile_id": base.numerical_execution_profile_id,
        "forecast_as_of": base.forecast_as_of,
        "forecast_session": base.forecast_session,
        "return_snapshot_id": base.return_snapshot_id,
        "source_market_snapshot_id": base.source_market_snapshot_id,
        "selected_return_dates": base.selected_return_dates,
        "ordered_risk_factor_ids": base.ordered_risk_factor_ids,
        "return_matrix": base.return_matrix,
        "historical_mode": base.historical_mode,
        "source_hashes": base.source_hashes,
        "estimation_window_policy_id": base.estimation_window_policy_id,
        "data_quality_policy_id": base.data_quality_policy_id,
        "model_configuration_id": base.model_configuration_id,
    }
    bad_values = (
        {"return_matrix": ((np.float64(0.1), 0.0),) * 4},
        {"return_matrix": ((0.1,),) * 4},
        {"return_matrix": ((float("inf"), 0.0),) * 4},
        {"selected_return_dates": tuple(reversed(base.selected_return_dates))},
        {"ordered_risk_factor_ids": ("risk-a", "risk-a")},
        {"source_hashes": (SHA_4, SHA_4)},
    )
    for override in bad_values:
        with pytest.raises(ModelContractError):
            ModelFitRequest(**{**values, **override})


def test_golden_delta_fitted_preimage_and_id_exclude_operational_state() -> None:
    fitted = _fitted_delta()
    payload = fitted.identity_payload()

    assert fitted.fitted_model_id == (
        "fitted-model-sha256-17654efec636af219d818f51932ad1f045191a20c8f07a3e17ce3b4334ea024d"
    )
    assert set(payload) == {
        "fitted_model_identity_schema_version",
        "model_id",
        "model_configuration_id",
        "fit_algorithm_id",
        "fit_as_of",
        "forecast_session",
        "return_snapshot_id",
        "source_market_snapshot_id",
        "ordered_risk_factor_ids",
        "selected_return_start_session",
        "selected_return_end_session",
        "selected_observation_count",
        "code_source_id",
        "numerical_execution_profile_id",
        "fitted_state",
    }
    assert payload["fitted_model_identity_schema_version"] == (FITTED_MODEL_IDENTITY_SCHEMA_VERSION)
    assert "fitted_model_id" not in payload
    assert not ({"attempt_id", "host", "worker_count", "duration"} & set(payload))
    assert canonical_json(payload).startswith('{"code_source_id":"code-source-v1"')


def test_fitted_identity_changes_for_as_of_and_return_snapshot_mutations() -> None:
    descriptor = _descriptor()
    requests = (
        _fit_request(descriptor),
        _fit_request(
            descriptor,
            forecast_as_of=datetime(2026, 8, 7, 20, 0, 1, tzinfo=UTC),
        ),
        _fit_request(descriptor, return_snapshot_id=SHA_3),
    )
    fitted_ids = {
        FittedModel(
            descriptor=descriptor,
            fit_request=request,
            fitted_state=DeltaNormalCovarianceState(
                estimate_ledoit_wolf_covariance(request.return_matrix)
            ),
        ).fitted_model_id
        for request in requests
    }

    assert len(fitted_ids) == 3


def test_historical_fitted_state_references_unchanged_window_without_return_copy() -> None:
    fitted = _fitted_historical()
    state = cast(HistoricalWindowState, fitted.fitted_state)

    assert state.observed_scenario_count == 4
    assert state.return_snapshot_id == SHA_2
    assert state.ordered_selected_end_session_dates == fitted.fit_request.selected_return_dates
    assert set(state.canonical_payload()) == {
        "unchanged_row_policy_id",
        "equal_weight_policy_id",
        "ordered_selected_end_session_dates",
        "observed_scenario_count",
        "return_snapshot_id",
    }
    assert "returns" not in state.canonical_payload()


def test_fitted_state_rejects_family_dimension_snapshot_and_date_mismatches() -> None:
    delta_descriptor = _descriptor()
    delta_request = _fit_request(delta_descriptor)
    historical_state = HistoricalWindowState(
        selected_end_sessions=delta_request.selected_return_dates,
        return_snapshot_id=delta_request.return_snapshot_id,
    )
    with pytest.raises(ModelContractError) as captured:
        FittedModel(
            descriptor=delta_descriptor,
            fit_request=delta_request,
            fitted_state=historical_state,
        )
    assert captured.value.code == FailureCode("MODEL_FITTED_STATE_INVALID")

    historical = _descriptor(ModelFamily.HISTORICAL_SIMULATION)
    request = _fit_request(historical)
    wrong_snapshot = HistoricalWindowState(
        selected_end_sessions=request.selected_return_dates,
        return_snapshot_id=SHA_3,
    )
    with pytest.raises(ModelContractError) as captured:
        FittedModel(descriptor=historical, fit_request=request, fitted_state=wrong_snapshot)
    assert captured.value.code == FailureCode("MODEL_FITTED_STATE_MISMATCH")


def test_allowed_analytical_normal_mc_and_historical_request_combinations() -> None:
    delta = _fitted_delta()
    historical = _fitted_historical()
    analytical = _evaluation_request(
        delta,
        EvaluationMethod.ANALYTICAL,
        output=OutputDiscriminant.ANALYTICAL_RISK,
        exposure=_analytical_exposure(),
    )
    normal_mc = _evaluation_request(
        delta,
        EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
        output=OutputDiscriminant.SCENARIO,
        scenario_count=10_000,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
        stream={"purpose": "SCENARIO"},
    )
    empirical = _evaluation_request(
        historical,
        EvaluationMethod.EMPIRICAL_HISTORICAL,
        output=OutputDiscriminant.SCENARIO,
    )

    assert validate_evaluation_request(delta.descriptor, delta, analytical).stochastic is False
    assert validate_evaluation_request(delta.descriptor, delta, normal_mc).stochastic is True
    assert (
        validate_evaluation_request(historical.descriptor, historical, empirical).stochastic
        is False
    )


def test_analytical_request_accepts_only_exact_valuation_owned_exposure_type() -> None:
    fitted = _fitted_delta()
    with pytest.raises(ModelContractError) as captured:
        _evaluation_request(
            fitted,
            EvaluationMethod.ANALYTICAL,
            output=OutputDiscriminant.ANALYTICAL_RISK,
            exposure={"exposure_input_hash": SHA_4},
        )
    assert captured.value.code == FailureCode("MODEL_EVALUATION_EXPOSURE_INVALID")


@pytest.mark.parametrize(
    ("method", "output", "kwargs", "expected"),
    (
        (
            EvaluationMethod.ANALYTICAL,
            OutputDiscriminant.ANALYTICAL_RISK,
            {},
            "MODEL_EVALUATION_EXPOSURE_REQUIRED",
        ),
        (
            EvaluationMethod.ANALYTICAL,
            OutputDiscriminant.ANALYTICAL_RISK,
            {"exposure": _analytical_exposure(), "stream": {}},
            "MODEL_EVALUATION_FIELD_INAPPLICABLE",
        ),
        (
            EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
            OutputDiscriminant.SCENARIO,
            {},
            "MODEL_EVALUATION_SCENARIO_INPUT_REQUIRED",
        ),
        (
            EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
            OutputDiscriminant.SCENARIO,
            {
                "scenario_count": 100_000,
                "scenario_profile": ScenarioProfile.DEVELOPMENT,
                "stream": {},
            },
            "MODEL_EVALUATION_SCENARIO_PROFILE_INVALID",
        ),
        (
            EvaluationMethod.EMPIRICAL_HISTORICAL,
            OutputDiscriminant.SCENARIO,
            {"scenario_count": 4},
            "MODEL_CAPABILITY_NOT_EXECUTABLE_IN_M3",
        ),
        (
            EvaluationMethod.ANALYTICAL_DELTA_T,
            OutputDiscriminant.ANALYTICAL_RISK,
            {"exposure": _analytical_exposure()},
            "MODEL_CAPABILITY_NOT_EXECUTABLE_IN_M3",
        ),
    ),
)
def test_rejected_capability_combinations_and_m4_execution(
    method: EvaluationMethod,
    output: OutputDiscriminant,
    kwargs: dict[str, object],
    expected: str,
) -> None:
    fitted = _fitted_delta()
    request = _evaluation_request(fitted, method, output=output, **cast(Any, kwargs))

    with pytest.raises(ModelContractError) as captured:
        validate_evaluation_request(fitted.descriptor, fitted, request)
    assert captured.value.code == FailureCode(expected)


def test_historical_rejects_requested_count_profile_stream_and_exposure() -> None:
    fitted = _fitted_historical()
    request = _evaluation_request(
        fitted,
        EvaluationMethod.EMPIRICAL_HISTORICAL,
        output=OutputDiscriminant.SCENARIO,
        scenario_count=10_000,
        scenario_profile=ScenarioProfile.DEVELOPMENT,
        stream={},
        exposure=_analytical_exposure(),
    )

    with pytest.raises(ModelContractError) as captured:
        validate_evaluation_request(fitted.descriptor, fitted, request)
    assert captured.value.code == FailureCode("MODEL_EVALUATION_FIELD_INAPPLICABLE")


def test_evaluation_rejects_fitted_factor_and_horizon_lineage_mismatches() -> None:
    fitted = _fitted_delta()
    base = _evaluation_request(
        fitted,
        EvaluationMethod.ANALYTICAL,
        output=OutputDiscriminant.ANALYTICAL_RISK,
        exposure=_analytical_exposure(),
    )
    other = _fitted_delta()
    object.__setattr__(other, "fitted_model_id", "fitted-model-sha256-" + "f" * 64)
    with pytest.raises(ModelContractError) as captured:
        validate_evaluation_request(fitted.descriptor, other, base)
    assert captured.value.code == FailureCode("MODEL_EVALUATION_LINEAGE_MISMATCH")

    ten_day = _evaluation_request(
        fitted,
        EvaluationMethod.ANALYTICAL,
        output=OutputDiscriminant.ANALYTICAL_RISK,
        exposure=_analytical_exposure(),
        horizon=Horizon.TEN_US_SESSIONS,
    )
    with pytest.raises(ModelContractError) as captured:
        validate_evaluation_request(fitted.descriptor, fitted, ten_day)
    assert captured.value.code == FailureCode("MODEL_CAPABILITY_NOT_EXECUTABLE_IN_M3")


def test_availability_envelope_has_exact_four_exclusive_states() -> None:
    available = AvailabilityEnvelope[str](
        state=ResultAvailability.AVAILABLE,
        value="value-a",
        lineage={"source": SHA_1},
    )
    not_applicable = AvailabilityEnvelope[str](
        state=ResultAvailability.NOT_APPLICABLE,
        reason_code=FindingCode("METHOD_HAS_NO_SCENARIOS"),
    )
    not_requested = AvailabilityEnvelope[str](
        state=ResultAvailability.NOT_REQUESTED,
        request_reference="request-a",
    )
    failed = AvailabilityEnvelope[str](
        state=ResultAvailability.FAILED,
        error_code=FailureCode("SCENARIO_GENERATION_FAILED"),
        diagnostic_reference="diagnostic-a",
    )

    assert available.value == "value-a" and available.lineage is not None
    assert not_applicable.reason_code == FindingCode("METHOD_HAS_NO_SCENARIOS")
    assert not_requested.request_reference == "request-a"
    assert failed.error_code == FailureCode("SCENARIO_GENERATION_FAILED")

    invalid_payloads = (
        {"state": ResultAvailability.AVAILABLE, "value": "x"},
        {
            "state": ResultAvailability.NOT_APPLICABLE,
            "reason_code": FindingCode("NO_VALUE"),
            "value": "x",
        },
        {"state": ResultAvailability.NOT_REQUESTED},
        {
            "state": ResultAvailability.FAILED,
            "error_code": FailureCode("FAILED"),
        },
    )
    for payload in invalid_payloads:
        with pytest.raises(ModelContractError) as captured:
            AvailabilityEnvelope[str](**payload)
        assert captured.value.code == FailureCode("RESULT_AVAILABILITY_INVALID")


def test_fit_and_evaluation_outcomes_enforce_exclusivity_and_findings() -> None:
    fitted = _fitted_delta()
    diagnostics = ModelDiagnostics(payload={}, references=("diagnostic-a",))
    completed = ModelFitOutcome(
        status=FitOutcomeStatus.FIT_COMPLETED,
        fitted_model=fitted,
        findings=(),
        diagnostics=diagnostics,
    )
    failed = ModelFitOutcome(
        status=FitOutcomeStatus.FIT_FAILED,
        fitted_model=None,
        findings=(_finding(FindingSeverity.ERROR),),
        diagnostics=diagnostics,
    )
    assert completed.fitted_model is fitted
    assert failed.fitted_model is None
    completed_with_corrected_error = ModelFitOutcome(
        status=FitOutcomeStatus.FIT_COMPLETED,
        fitted_model=fitted,
        findings=(
            _finding(
                FindingSeverity.ERROR,
                disposition=FindingDisposition.CORRECTED_BY_NEW_VINTAGE,
            ),
        ),
        diagnostics=diagnostics,
    )
    assert completed_with_corrected_error.status is FitOutcomeStatus.FIT_COMPLETED

    scenario = ScenarioModelOutput(
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
        horizon=Horizon.ONE_US_SESSION,
        ordered_risk_factor_ids=fitted.fit_request.ordered_risk_factor_ids,
        scenario_payload=CanonicalObject({"scenario_ids": ["s-1"]}),
        stream_lineage=AvailabilityEnvelope[CanonicalObject](
            state=ResultAvailability.AVAILABLE,
            value=CanonicalObject({"stream": "stream-a"}),
            lineage={"source": "semantic-stream-v1"},
        ),
        diagnostics=diagnostics,
    )
    evaluation = ModelEvaluationOutcome(
        status=EvaluationOutcomeStatus.EVALUATION_COMPLETED_WITH_WARNINGS,
        output=scenario,
        findings=(_finding(FindingSeverity.WARNING),),
        diagnostics=diagnostics,
    )
    assert evaluation.output is scenario

    invalid_fit = (
        (FitOutcomeStatus.FIT_COMPLETED, None, ()),
        (FitOutcomeStatus.FIT_FAILED, fitted, (_finding(FindingSeverity.ERROR),)),
        (FitOutcomeStatus.FIT_COMPLETED, fitted, (_finding(FindingSeverity.WARNING),)),
        (FitOutcomeStatus.FIT_FAILED, None, ()),
    )
    for status, state, findings in invalid_fit:
        with pytest.raises(ModelContractError):
            ModelFitOutcome(
                status=status,
                fitted_model=state,
                findings=findings,
                diagnostics=diagnostics,
            )

    with pytest.raises(ModelContractError):
        ModelEvaluationOutcome(
            status=EvaluationOutcomeStatus.EVALUATION_FAILED,
            output=scenario,
            findings=(_finding(FindingSeverity.ERROR),),
            diagnostics=diagnostics,
        )


def test_duplicate_model_method_pairs_are_rejected_without_overwrite() -> None:
    delta = _descriptor()
    historical = _descriptor(ModelFamily.HISTORICAL_SIMULATION)
    rows = (
        ModelEvaluationResultKey(delta.model_id, EvaluationMethod.ANALYTICAL),
        ModelEvaluationResultKey(
            delta.model_id,
            EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
        ),
        ModelEvaluationResultKey(
            historical.model_id,
            EvaluationMethod.EMPIRICAL_HISTORICAL,
        ),
    )
    assert validate_unique_evaluation_pairs(rows) == rows

    with pytest.raises(ModelContractError) as captured:
        validate_unique_evaluation_pairs((*rows, rows[0]))
    assert captured.value.code == FailureCode("MODEL_RESULT_DUPLICATE")


def test_records_are_frozen_and_model_outputs_do_not_own_forbidden_domains() -> None:
    fitted = _fitted_delta()
    diagnostics = ModelDiagnostics(payload={})
    analytical = AnalyticalRiskOutput(
        fitted_model_id=fitted.fitted_model_id,
        evaluation_method=EvaluationMethod.ANALYTICAL,
        horizon=Horizon.ONE_US_SESSION,
        exposure_input_hash=SHA_4,
        analytical_payload=CanonicalObject({"risk": "opaque-until-m3-004"}),
        scenario_availability=AvailabilityEnvelope[CanonicalObject](
            state=ResultAvailability.NOT_APPLICABLE,
            reason_code=FindingCode("ANALYTICAL_METHOD_HAS_NO_SCENARIOS"),
        ),
        diagnostics=diagnostics,
    )

    with pytest.raises(FrozenInstanceError):
        fitted.fitted_model_id = "changed"  # type: ignore[misc]
    for record in (fitted.descriptor, fitted.fit_request, fitted.fitted_state, analytical):
        for forbidden in (
            "marks",
            "positions",
            "quantities",
            "portfolio_pnl",
            "position_pnl",
            "loss",
            "persistence",
            "report",
            "ui",
            "provider",
        ):
            assert not hasattr(record, forbidden)


def test_runtime_protocol_exposes_exactly_five_domain_operations() -> None:
    fitted = _fitted_delta()

    class StubModel:
        def descriptor(self) -> ModelDescriptor:
            return fitted.descriptor

        def capabilities(self) -> tuple[object, ...]:
            return fitted.descriptor.supported_evaluation_capabilities

        def fit(self, request: ModelFitRequest) -> ModelFitOutcome:
            raise NotImplementedError

        def evaluate(
            self,
            fitted_model: FittedModel,
            request: ModelEvaluationRequest,
            random_stream: object | None,
        ) -> ModelEvaluationOutcome:
            raise NotImplementedError

        def diagnostics(self, fitted_model: FittedModel) -> ModelDiagnostics:
            return ModelDiagnostics(payload={})

    model = StubModel()
    assert isinstance(model, MarketModel)
    operations = {name for name in MarketModel.__dict__ if not name.startswith("_")}
    assert operations == {"descriptor", "capabilities", "fit", "evaluate", "diagnostics"}
    for forbidden in ("value", "persist", "report", "marks", "positions", "pnl"):
        assert not hasattr(model, forbidden)
