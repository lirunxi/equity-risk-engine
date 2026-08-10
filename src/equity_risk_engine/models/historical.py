"""Plain one-session Historical Simulation behind the five-operation protocol."""

from __future__ import annotations

from typing import Final

from equity_risk_engine.domain.findings import CanonicalObject, ControlFinding
from equity_risk_engine.domain.vocabulary import (
    FailureCode,
    FindingCode,
    FindingDisposition,
    FindingScope,
    FindingSeverity,
    FindingStage,
    ResultAvailability,
)
from equity_risk_engine.models.contracts import (
    EMPIRICAL_HISTORICAL_ENUMERATION_ID,
    AvailabilityEnvelope,
    EvaluationCapability,
    EvaluationMethod,
    EvaluationOutcomeStatus,
    FitOutcomeStatus,
    FittedModel,
    HistoricalWindowState,
    Horizon,
    ModelContractError,
    ModelDescriptor,
    ModelDiagnostics,
    ModelEvaluationOutcome,
    ModelEvaluationRequest,
    ModelFamily,
    ModelFitOutcome,
    ModelFitRequest,
    ScenarioModelOutput,
    validate_evaluation_request,
    validate_fit_request,
)
from equity_risk_engine.simulation.historical import (
    HistoricalSimulationError,
    enumerate_historical_return_scenarios,
)

ESTIMATION_WINDOW_POLICY_ID: Final = "LATEST_1250_MINIMUM_750_V1"
MINIMUM_OBSERVATIONS: Final = 750
TARGET_OBSERVATIONS: Final = 1250
SHORT_HISTORY_WARNING: Final = FindingCode("SHORT_ALIGNED_HISTORY_WARNING")
MODEL_POLICY_VERSION: Final = "HISTORICAL_SIMULATION_MODEL_POLICY_V1"
NO_RANDOM_STREAM_REASON: Final = FindingCode("HISTORICAL_METHOD_HAS_NO_RANDOM_STREAM")


def _finding(
    *,
    code: FindingCode,
    severity: FindingSeverity,
    stage: FindingStage,
    model_id: str,
    message: str,
    context: object,
) -> ControlFinding:
    return ControlFinding(
        finding_code=code,
        severity=severity,
        stage=stage,
        scope=FindingScope.MODEL,
        entity_ids=(model_id,),
        message=message,
        context=context,
        policy_version=MODEL_POLICY_VERSION,
        disposition=FindingDisposition.UNRESOLVED,
    )


class HistoricalSimulationModel:
    """Fit an immutable observed window and enumerate it without transformation."""

    __slots__ = ("_descriptor",)

    def __init__(self, *, code_source_id: object) -> None:
        self._descriptor = ModelDescriptor(
            model_family=ModelFamily.HISTORICAL_SIMULATION,
            code_source_id=code_source_id,
        )

    def descriptor(self) -> ModelDescriptor:
        return self._descriptor

    def capabilities(self) -> tuple[EvaluationCapability, ...]:
        return self._descriptor.supported_evaluation_capabilities

    def _fit_failure(self, code: FindingCode, *, field: str) -> ModelFitOutcome:
        diagnostics = ModelDiagnostics(
            payload={
                "failure_code": str(code),
                "failure_field": field,
                "fit_algorithm_id": self._descriptor.fit_algorithm_id,
                "model_id": self._descriptor.model_id,
            }
        )
        return ModelFitOutcome(
            status=FitOutcomeStatus.FIT_FAILED,
            fitted_model=None,
            findings=(
                _finding(
                    code=code,
                    severity=FindingSeverity.ERROR,
                    stage=FindingStage.FIT,
                    model_id=self._descriptor.model_id,
                    message="Historical Simulation fit failed a typed lineage or window control.",
                    context={"field": field},
                ),
            ),
            diagnostics=diagnostics,
        )

    def fit(self, request: ModelFitRequest) -> ModelFitOutcome:
        try:
            validate_fit_request(self._descriptor, request)
        except ModelContractError as exc:
            return self._fit_failure(FindingCode(str(exc.code)), field=exc.field)
        observation_count = len(request.selected_return_dates)
        if request.estimation_window_policy_id != ESTIMATION_WINDOW_POLICY_ID:
            return self._fit_failure(
                FindingCode("HISTORICAL_ESTIMATION_WINDOW_POLICY_INVALID"),
                field="estimation_window_policy_id",
            )
        if observation_count < MINIMUM_OBSERVATIONS:
            return self._fit_failure(
                FindingCode("HISTORICAL_HISTORY_INSUFFICIENT"),
                field="selected_return_dates",
            )
        if observation_count > TARGET_OBSERVATIONS:
            return self._fit_failure(
                FindingCode("HISTORICAL_HISTORY_EXCEEDS_WINDOW"),
                field="selected_return_dates",
            )
        if any(
            selected_date > request.forecast_session
            for selected_date in request.selected_return_dates
        ):
            return self._fit_failure(
                FindingCode("HISTORICAL_RETURN_LOOKAHEAD_DETECTED"),
                field="selected_return_dates",
            )
        try:
            fitted = FittedModel(
                descriptor=self._descriptor,
                fit_request=request,
                fitted_state=HistoricalWindowState(
                    selected_end_sessions=request.selected_return_dates,
                    return_snapshot_id=request.return_snapshot_id,
                ),
            )
        except ModelContractError as exc:
            return self._fit_failure(FindingCode(str(exc.code)), field=exc.field)

        findings: tuple[ControlFinding, ...] = ()
        if observation_count < TARGET_OBSERVATIONS:
            findings = (
                _finding(
                    code=SHORT_HISTORY_WARNING,
                    severity=FindingSeverity.WARNING,
                    stage=FindingStage.FIT,
                    model_id=self._descriptor.model_id,
                    message="Fit completed with fewer than 1,250 eligible aligned observations.",
                    context={
                        "minimum_observation_count": MINIMUM_OBSERVATIONS,
                        "observation_count": observation_count,
                        "target_observation_count": TARGET_OBSERVATIONS,
                    },
                ),
            )
        diagnostics = ModelDiagnostics(
            payload={
                "effective_observation_count": observation_count,
                "estimation_window_policy_id": ESTIMATION_WINDOW_POLICY_ID,
                "fit_algorithm_id": self._descriptor.fit_algorithm_id,
                "ordered_risk_factor_ids": list(request.ordered_risk_factor_ids),
                "return_snapshot_id": request.return_snapshot_id,
                "unchanged_return_rows": True,
            }
        )
        return ModelFitOutcome(
            status=(
                FitOutcomeStatus.FIT_COMPLETED_WITH_WARNINGS
                if findings
                else FitOutcomeStatus.FIT_COMPLETED
            ),
            fitted_model=fitted,
            findings=findings,
            diagnostics=diagnostics,
        )

    def _evaluation_failure(self, code: FindingCode, *, field: str) -> ModelEvaluationOutcome:
        diagnostics = ModelDiagnostics(
            payload={
                "evaluation_algorithm_id": EMPIRICAL_HISTORICAL_ENUMERATION_ID,
                "failure_code": str(code),
                "failure_field": field,
                "model_id": self._descriptor.model_id,
            }
        )
        return ModelEvaluationOutcome(
            status=EvaluationOutcomeStatus.EVALUATION_FAILED,
            output=None,
            findings=(
                _finding(
                    code=code,
                    severity=FindingSeverity.ERROR,
                    stage=FindingStage.SIMULATION,
                    model_id=self._descriptor.model_id,
                    message="Historical Simulation evaluation failed a typed contract control.",
                    context={"field": field},
                ),
            ),
            diagnostics=diagnostics,
        )

    def evaluate(
        self,
        fitted_model: FittedModel,
        request: ModelEvaluationRequest,
        random_stream: object | None,
    ) -> ModelEvaluationOutcome:
        try:
            validate_evaluation_request(self._descriptor, fitted_model, request)
        except ModelContractError as exc:
            return self._evaluation_failure(FindingCode(str(exc.code)), field=exc.field)
        if request.evaluation_method is not EvaluationMethod.EMPIRICAL_HISTORICAL:
            return self._evaluation_failure(
                FindingCode("MODEL_CAPABILITY_NOT_EXECUTABLE_IN_M3"),
                field="evaluation_method",
            )
        if random_stream is not None:
            return self._evaluation_failure(
                FindingCode("MODEL_EVALUATION_FIELD_INAPPLICABLE"),
                field="random_stream",
            )
        try:
            scenarios = enumerate_historical_return_scenarios(
                fitted_model=fitted_model,
                request=request,
            )
        except HistoricalSimulationError as exc:
            return self._evaluation_failure(FindingCode(str(exc.code)), field=exc.field)

        diagnostics = ModelDiagnostics(
            payload={
                "equal_weight_policy_id": scenarios.equal_weight_policy_id,
                "evaluation_algorithm_id": scenarios.evaluation_algorithm_id,
                "fitted_model_id": fitted_model.fitted_model_id,
                "model_id": self._descriptor.model_id,
                "observed_scenario_count": scenarios.observed_scenario_count,
                "random_stream_availability": {
                    "reason_code": str(NO_RANDOM_STREAM_REASON),
                    "state": ResultAvailability.NOT_APPLICABLE.value,
                },
                "scenario_set_id": scenarios.scenario_set_id,
                "unchanged_row_policy_id": scenarios.unchanged_row_policy_id,
                "valuation_boundary": "DOWNSTREAM_VALUATION_REQUIRED",
            }
        )
        output = ScenarioModelOutput(
            fitted_model_id=fitted_model.fitted_model_id,
            evaluation_method=EvaluationMethod.EMPIRICAL_HISTORICAL,
            horizon=Horizon.ONE_US_SESSION,
            ordered_risk_factor_ids=fitted_model.fit_request.ordered_risk_factor_ids,
            scenario_payload=CanonicalObject(scenarios.canonical_payload()),
            stream_lineage=AvailabilityEnvelope[CanonicalObject](
                state=ResultAvailability.NOT_APPLICABLE,
                reason_code=NO_RANDOM_STREAM_REASON,
            ),
            diagnostics=diagnostics,
        )
        return ModelEvaluationOutcome(
            status=EvaluationOutcomeStatus.EVALUATION_COMPLETED,
            output=output,
            findings=(),
            diagnostics=diagnostics,
        )

    def diagnostics(self, fitted_model: FittedModel) -> ModelDiagnostics:
        if (
            type(fitted_model) is not FittedModel
            or fitted_model.descriptor != self._descriptor
            or type(fitted_model.fitted_state) is not HistoricalWindowState
        ):
            raise ModelContractError(
                code=FailureCode("MODEL_FITTED_STATE_INVALID"),
                field="fitted_model",
            )
        return ModelDiagnostics(
            payload={
                "fit_request": fitted_model.identity_payload(),
                "fitted_model_id": fitted_model.fitted_model_id,
                "fitted_state": fitted_model.fitted_state.canonical_payload(),
            }
        )


__all__ = [
    "ESTIMATION_WINDOW_POLICY_ID",
    "MINIMUM_OBSERVATIONS",
    "MODEL_POLICY_VERSION",
    "NO_RANDOM_STREAM_REASON",
    "SHORT_HISTORY_WARNING",
    "TARGET_OBSERVATIONS",
    "HistoricalSimulationModel",
]
