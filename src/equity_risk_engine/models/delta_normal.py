"""M3 delta-normal model behind the accepted five-operation model protocol."""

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
    NORMAL_MONTE_CARLO_VALIDATION_ID,
    AnalyticalRiskOutput,
    AvailabilityEnvelope,
    DeltaNormalCovarianceState,
    EvaluationCapability,
    EvaluationMethod,
    EvaluationOutcomeStatus,
    FitOutcomeStatus,
    FittedModel,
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
from equity_risk_engine.risk.analytical import (
    ANALYTICAL_ZERO_RISK_DIAGNOSTIC_ID,
    BILINEAR_VARIANCE_ROUNDOFF_ID,
    AnalyticalCovarianceInput,
    AnalyticalRiskError,
    calculate_analytical_delta_normal,
)
from equity_risk_engine.risk.covariance import (
    COVARIANCE_CONDITION_WARNING,
    CovarianceError,
    estimate_ledoit_wolf_covariance,
)
from equity_risk_engine.simulation.normal_mc import (
    NormalMCError,
    generate_normal_mc_market_scenarios,
    validate_normal_mc_stream_plan,
)

ESTIMATION_WINDOW_POLICY_ID: Final = "LATEST_1250_MINIMUM_750_V1"
MINIMUM_OBSERVATIONS: Final = 750
TARGET_OBSERVATIONS: Final = 1250
SHORT_HISTORY_WARNING: Final = FindingCode("SHORT_ALIGNED_HISTORY_WARNING")
MODEL_POLICY_VERSION: Final = "DELTA_NORMAL_MODEL_POLICY_V1"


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


class DeltaNormalModel:
    """Common covariance fit and analytical delta-normal evaluation."""

    __slots__ = ("_descriptor",)

    def __init__(self, *, code_source_id: object) -> None:
        self._descriptor = ModelDescriptor(
            model_family=ModelFamily.DELTA_NORMAL,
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
                    message="Delta-normal fit failed a typed validation or covariance control.",
                    context={"field": field},
                ),
            ),
            diagnostics=diagnostics,
        )

    def fit(self, request: ModelFitRequest) -> ModelFitOutcome:
        # Preserve the released v1 model-local failure vocabulary even though the
        # shared semantic-v2 fit contract now detects the same condition earlier.
        if any(
            selected_date > request.forecast_session
            for selected_date in request.selected_return_dates
        ):
            return self._fit_failure(
                FindingCode("DELTA_NORMAL_RETURN_LOOKAHEAD_DETECTED"),
                field="selected_return_dates",
            )
        try:
            validate_fit_request(self._descriptor, request)
        except ModelContractError as exc:
            return self._fit_failure(FindingCode(str(exc.code)), field=exc.field)
        observation_count = len(request.selected_return_dates)
        if request.estimation_window_policy_id != ESTIMATION_WINDOW_POLICY_ID:
            return self._fit_failure(
                FindingCode("DELTA_NORMAL_ESTIMATION_WINDOW_POLICY_INVALID"),
                field="estimation_window_policy_id",
            )
        if observation_count < MINIMUM_OBSERVATIONS:
            return self._fit_failure(
                FindingCode("DELTA_NORMAL_HISTORY_INSUFFICIENT"),
                field="selected_return_dates",
            )
        if observation_count > TARGET_OBSERVATIONS:
            return self._fit_failure(
                FindingCode("DELTA_NORMAL_HISTORY_EXCEEDS_WINDOW"),
                field="selected_return_dates",
            )
        try:
            estimate = estimate_ledoit_wolf_covariance(
                request.return_matrix,
                require_cholesky=True,
            )
            fitted = FittedModel(
                descriptor=self._descriptor,
                fit_request=request,
                fitted_state=DeltaNormalCovarianceState(estimate),
            )
        except (CovarianceError, ModelContractError) as exc:
            return self._fit_failure(FindingCode(str(exc.code)), field=exc.field)

        findings: list[ControlFinding] = []
        if observation_count < TARGET_OBSERVATIONS:
            findings.append(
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
                )
            )
        if COVARIANCE_CONDITION_WARNING in estimate.health.finding_codes:
            findings.append(
                _finding(
                    code=COVARIANCE_CONDITION_WARNING,
                    severity=FindingSeverity.WARNING,
                    stage=FindingStage.FIT,
                    model_id=self._descriptor.model_id,
                    message="Covariance condition number crossed the accepted warning threshold.",
                    context={"condition_number": estimate.health.condition_number},
                )
            )
        diagnostics = ModelDiagnostics(
            payload={
                "covariance": estimate.canonical_payload(),
                "effective_observation_count": observation_count,
                "estimation_window_policy_id": ESTIMATION_WINDOW_POLICY_ID,
                "fit_algorithm_id": self._descriptor.fit_algorithm_id,
                "ordered_risk_factor_ids": list(request.ordered_risk_factor_ids),
            }
        )
        return ModelFitOutcome(
            status=(
                FitOutcomeStatus.FIT_COMPLETED_WITH_WARNINGS
                if findings
                else FitOutcomeStatus.FIT_COMPLETED
            ),
            fitted_model=fitted,
            findings=tuple(findings),
            diagnostics=diagnostics,
        )

    def _evaluation_failure(
        self,
        code: FindingCode,
        *,
        field: str,
        evaluation_algorithm_id: str = "ANALYTICAL_DELTA_NORMAL_V1",
    ) -> ModelEvaluationOutcome:
        diagnostics = ModelDiagnostics(
            payload={
                "evaluation_algorithm_id": evaluation_algorithm_id,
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
                    stage=FindingStage.RISK,
                    model_id=self._descriptor.model_id,
                    message="Delta-normal evaluation failed a typed contract or numerical control.",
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
        if request.evaluation_method is EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION:
            state = fitted_model.fitted_state
            if type(state) is not DeltaNormalCovarianceState:
                return self._evaluation_failure(
                    FindingCode("MODEL_FITTED_STATE_INVALID"),
                    field="fitted_state",
                    evaluation_algorithm_id=NORMAL_MONTE_CARLO_VALIDATION_ID,
                )
            try:
                plan = validate_normal_mc_stream_plan(
                    plan=random_stream,
                    descriptor=self._descriptor,
                    fitted_model=fitted_model,
                    request=request,
                )
                generated = generate_normal_mc_market_scenarios(
                    plan=plan,
                    covariance_state=state,
                )
            except NormalMCError as exc:
                return self._evaluation_failure(
                    FindingCode(str(exc.code)),
                    field=exc.field,
                    evaluation_algorithm_id=NORMAL_MONTE_CARLO_VALIDATION_ID,
                )
            diagnostics = ModelDiagnostics(
                payload={
                    "contribution_availability": {
                        "reason_code": "NORMAL_MC_VALIDATION_HAS_NO_PROMOTED_CONTRIBUTIONS",
                        "state": "NOT_APPLICABLE",
                    },
                    "evaluation_algorithm_id": NORMAL_MONTE_CARLO_VALIDATION_ID,
                    "fitted_model_id": fitted_model.fitted_model_id,
                    "model_id": self._descriptor.model_id,
                    "scenario_count": len(generated.scenarios),
                    "scenario_set_id": generated.scenario_set_id,
                    "stream_plan_id": plan.stream_plan_id,
                    "validation_only": True,
                    "valuation_boundary": "DOWNSTREAM_VALUATION_REQUIRED",
                }
            )
            scenario_output = ScenarioModelOutput(
                fitted_model_id=fitted_model.fitted_model_id,
                evaluation_method=EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
                horizon=Horizon.ONE_US_SESSION,
                ordered_risk_factor_ids=fitted_model.fit_request.ordered_risk_factor_ids,
                scenario_payload=CanonicalObject(generated.canonical_payload()),
                stream_lineage=AvailabilityEnvelope[CanonicalObject](
                    state=ResultAvailability.AVAILABLE,
                    value=CanonicalObject(plan.canonical_payload()),
                    lineage={
                        "fitted_model_id": fitted_model.fitted_model_id,
                        "scenario_set_id": generated.scenario_set_id,
                        "stream_plan_id": plan.stream_plan_id,
                    },
                ),
                diagnostics=diagnostics,
            )
            return ModelEvaluationOutcome(
                status=EvaluationOutcomeStatus.EVALUATION_COMPLETED,
                output=scenario_output,
                findings=(),
                diagnostics=diagnostics,
            )
        if request.evaluation_method is not EvaluationMethod.ANALYTICAL:
            return self._evaluation_failure(
                FindingCode("MODEL_CAPABILITY_NOT_EXECUTABLE_IN_M3"),
                field="evaluation_method",
            )
        if random_stream is not None:
            return self._evaluation_failure(
                FindingCode("MODEL_EVALUATION_FIELD_INAPPLICABLE"),
                field="random_stream",
            )
        if request.analytical_exposure is None:  # contract validation narrows this branch
            return self._evaluation_failure(
                FindingCode("MODEL_EVALUATION_EXPOSURE_REQUIRED"),
                field="analytical_exposure",
            )
        if request.analytical_exposure.ordered_risk_factor_ids != (
            fitted_model.fit_request.ordered_risk_factor_ids
        ):
            return self._evaluation_failure(
                FindingCode("MODEL_EVALUATION_LINEAGE_MISMATCH"),
                field="analytical_exposure.ordered_risk_factor_ids",
            )
        state = fitted_model.fitted_state
        if type(state) is not DeltaNormalCovarianceState:
            return self._evaluation_failure(
                FindingCode("MODEL_FITTED_STATE_INVALID"),
                field="fitted_state",
            )
        try:
            covariance = AnalyticalCovarianceInput(
                covariance=state.covariance,
                estimator_id=state.estimator_id,
                matrix_health_policy_id=state.matrix_health_policy_id,
            )
            risk = calculate_analytical_delta_normal(
                request.analytical_exposure,
                covariance,
                model_id=self._descriptor.model_id,
                fitted_model_id=fitted_model.fitted_model_id,
            )
        except AnalyticalRiskError as exc:
            return self._evaluation_failure(FindingCode(str(exc.code)), field=exc.field)

        analytical_payload = risk.canonical_payload()
        analytical_payload.update(
            {
                "empirical_tail_availability": {
                    "reason_code": "ANALYTICAL_METHOD_HAS_NO_EMPIRICAL_TAIL",
                    "state": "NOT_APPLICABLE",
                },
                "random_stream_availability": {
                    "reason_code": "ANALYTICAL_METHOD_HAS_NO_RANDOM_STREAM",
                    "state": "NOT_APPLICABLE",
                },
                "scenario_availability": {
                    "reason_code": "ANALYTICAL_METHOD_HAS_NO_SCENARIOS",
                    "state": "NOT_APPLICABLE",
                },
            }
        )
        diagnostics = ModelDiagnostics(
            payload={
                "covariance_lineage": covariance.canonical_payload(),
                "evaluation_diagnostics": analytical_payload,
                "exposure_lineage": request.analytical_exposure.canonical_payload(),
            }
        )
        informational_findings = tuple(
            _finding(
                code=FindingCode(code),
                severity=FindingSeverity.INFO,
                stage=FindingStage.RISK,
                model_id=self._descriptor.model_id,
                message="Analytical delta-normal evaluation recorded a typed diagnostic.",
                context={"diagnostic_code": code},
            )
            for code in risk.diagnostic_codes
            if code in {BILINEAR_VARIANCE_ROUNDOFF_ID, ANALYTICAL_ZERO_RISK_DIAGNOSTIC_ID}
        )
        output = AnalyticalRiskOutput(
            fitted_model_id=fitted_model.fitted_model_id,
            evaluation_method=EvaluationMethod.ANALYTICAL,
            horizon=Horizon.ONE_US_SESSION,
            exposure_input_hash=request.analytical_exposure.exposure_vector_hash,
            analytical_payload=CanonicalObject(analytical_payload),
            scenario_availability=AvailabilityEnvelope[CanonicalObject](
                state=ResultAvailability.NOT_APPLICABLE,
                reason_code=FindingCode("ANALYTICAL_METHOD_HAS_NO_SCENARIOS"),
            ),
            diagnostics=diagnostics,
        )
        return ModelEvaluationOutcome(
            status=EvaluationOutcomeStatus.EVALUATION_COMPLETED,
            output=output,
            findings=informational_findings,
            diagnostics=diagnostics,
        )

    def diagnostics(self, fitted_model: FittedModel) -> ModelDiagnostics:
        if (
            type(fitted_model) is not FittedModel
            or fitted_model.descriptor != self._descriptor
            or type(fitted_model.fitted_state) is not DeltaNormalCovarianceState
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
    "SHORT_HISTORY_WARNING",
    "TARGET_OBSERVATIONS",
    "DeltaNormalModel",
]
