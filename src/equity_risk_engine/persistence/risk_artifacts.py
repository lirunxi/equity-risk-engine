"""Closed v1.0 M3 risk artifacts, explicit Parquet encodings, and seal validation.

Persistence consumes already-calculated immutable rows.  It validates and encodes
them, but never calls a model, valuation function, or risk calculation.
"""

from __future__ import annotations

import json
import math
import re
import sys
from collections.abc import Iterable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import Final, cast
from uuid import RFC_4122, UUID

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]

from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
)
from equity_risk_engine.domain.canonical import (
    canonical_json,
    canonical_json_bytes,
    canonical_sha256_id,
)
from equity_risk_engine.domain.vocabulary import (
    FailureCode,
    ModelResultStatus,
    ResultAvailability,
)
from equity_risk_engine.models.contracts import (
    NORMAL_MONTE_CARLO_VALIDATION_ID,
    ONE_SESSION_ES_CONFIDENCES,
    ONE_SESSION_VAR_CONFIDENCES,
    EvaluationMethod,
    Horizon,
    ModelFamily,
    OutputDiscriminant,
    ScenarioProfile,
    StorageProfile,
    StreamPurpose,
)
from equity_risk_engine.persistence.contracts import (
    PersistenceContractError,
    SealedPackage,
    build_sealed_package,
    validate_sealed_package,
)
from equity_risk_engine.risk.analytical import (
    ANALYTICAL_DELTA_NORMAL_ES_FORMULA_ID,
    ANALYTICAL_DELTA_NORMAL_VAR_FORMULA_ID,
    ANALYTICAL_EULER_DELTA_NORMAL_CONTRIBUTION_ID,
)
from equity_risk_engine.risk.contributions import SCENARIO_ES_CONTRIBUTION_ALGORITHM_ID
from equity_risk_engine.risk.covariance import CholeskyStatus
from equity_risk_engine.risk.normal_mc import NormalMCRiskResult, NormalMCWeightEvidence
from equity_risk_engine.risk.precision import (
    REPLICATED_NORMAL_MC_PRECISION_ID,
    PrecisionStatisticKind,
    PrecisionStatus,
    PrecisionToleranceEvidence,
    ReplicatedPrecisionResult,
    calculate_replicated_precision,
)
from equity_risk_engine.risk.tails import (
    EXPLICIT_WEIGHT_NORMALIZATION_ID,
    WEIGHTED_EMPIRICAL_INVERSE_CDF_ID,
    WEIGHTED_EXACT_TAIL_MASS_ES_ID,
)
from equity_risk_engine.simulation.normal_mc import (
    NormalMCMarketScenario,
    NormalMCMarketScenarioSet,
    NormalMCReplicationGenerationEvidence,
    NormalMCStreamPlan,
)
from equity_risk_engine.simulation.streams import (
    MAX_ROOT_SEED,
    NORMAL_DRAW_TRANSFORM_ORDER_ID,
    NORMAL_MC_REPLICATION_COUNT,
    SEMANTIC_SEEDSEQUENCE_STREAMS_ID,
    SemanticStreamEvidence,
    SemanticStreamKey,
    derive_stream_evidence,
)

RISK_ARTIFACT_SCHEMA_VERSION: Final = "1.0"
MODEL_RESULT_SCHEMA_NAME: Final = "model-result"
DIAGNOSTICS_SCHEMA_NAME: Final = "diagnostics"
RISK_SUMMARY_SCHEMA_NAME: Final = "risk-summary"
CONTRIBUTION_SCHEMA_NAME: Final = "contribution"
SCENARIO_PNL_SCHEMA_NAME: Final = "scenario-pnl"
TAIL_SCENARIO_SCHEMA_NAME: Final = "tail-scenario"
TAIL_SCENARIO_POSITION_SCHEMA_NAME: Final = "tail-scenario-position"

_COMPATIBLE_SCHEMA_VERSIONS: ContextVar[Mapping[str, str] | None] = ContextVar(
    "equity_risk_engine_risk_artifact_compatible_schema_versions",
    default=None,
)
_COMPATIBLE_WRITER_SCHEMAS: ContextVar[Mapping[str, bytes] | None] = ContextVar(
    "equity_risk_engine_risk_artifact_compatible_writer_schemas",
    default=None,
)


def _artifact_schema_version(schema_name: str) -> str:
    versions = _COMPATIBLE_SCHEMA_VERSIONS.get()
    return (
        RISK_ARTIFACT_SCHEMA_VERSION
        if versions is None
        else versions.get(
            schema_name,
            RISK_ARTIFACT_SCHEMA_VERSION,
        )
    )


PARQUET_FORMAT_VERSION: Final = "2.6"
PARQUET_DATA_PAGE_VERSION: Final = "2.0"
PARQUET_COMPRESSION: Final = "zstd"
PARQUET_COMPRESSION_LEVEL: Final = 3
PARQUET_MAX_ROW_GROUP_ROWS: Final = 65_536
PARQUET_MAX_PART_ROWS: Final = 1_000_000

_PARQUET_PHYSICAL_POLICY_METADATA: Final[dict[bytes, bytes]] = {
    b"engine.parquet.format_version": PARQUET_FORMAT_VERSION.encode("ascii"),
    b"engine.parquet.data_page_version": PARQUET_DATA_PAGE_VERSION.encode("ascii"),
    b"engine.parquet.compression": PARQUET_COMPRESSION.encode("ascii"),
    b"engine.parquet.compression_level": str(PARQUET_COMPRESSION_LEVEL).encode("ascii"),
    b"engine.parquet.max_row_group_rows": str(PARQUET_MAX_ROW_GROUP_ROWS).encode("ascii"),
    b"engine.parquet.max_part_rows": str(PARQUET_MAX_PART_ROWS).encode("ascii"),
}

_MODEL_ID = re.compile(r"^model-sha256-[0-9a-f]{64}$", re.ASCII)
_FITTED_MODEL_ID = re.compile(r"^fitted-model-sha256-[0-9a-f]{64}$", re.ASCII)
_CONFIG_ID = re.compile(r"^config-sha256-[0-9a-f]{64}$", re.ASCII)
_SHA256_ID = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_PART_NAME = re.compile(r"^part-([0-9]{5})\.parquet$", re.ASCII)

_TABLE_SCHEMA_NAMES: Final = (
    RISK_SUMMARY_SCHEMA_NAME,
    CONTRIBUTION_SCHEMA_NAME,
    SCENARIO_PNL_SCHEMA_NAME,
    TAIL_SCENARIO_SCHEMA_NAME,
    TAIL_SCENARIO_POSITION_SCHEMA_NAME,
)

_NORMAL_MC_STREAM_PLAN_KEYS: Final = frozenset(
    {
        "code_source_id",
        "evaluation_algorithm_id",
        "fitted_model_id",
        "model_configuration_id",
        "model_id",
        "normal_transform_algorithm_id",
        "numerical_execution_profile_id",
        "precision_algorithm_id",
        "replication_count",
        "replications",
        "request_identity",
        "root_seed",
        "stream_derivation_algorithm_id",
        "stream_plan_id",
    }
)
_NORMAL_MC_REQUEST_IDENTITY_KEYS: Final = frozenset(
    {
        "child_calculation_id",
        "evaluation_method",
        "fitted_model_id",
        "horizon",
        "ordered_risk_factor_ids",
        "requested_es_confidences",
        "requested_output",
        "requested_scenario_count",
        "requested_var_confidences",
        "scenario_profile",
        "storage_profile",
    }
)
_NORMAL_MC_REPLICATION_PLAN_KEYS: Final = frozenset(
    {
        "pooled_scenario_weight",
        "replication_id",
        "replication_index",
        "replication_scenario_weight",
        "scenario_count",
        "scenario_id_range",
        "semantic_key",
    }
)


class RiskArtifactError(ValueError):
    """Stable fail-closed M3 artifact content or physical-schema failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> RiskArtifactError:
    return RiskArtifactError(FailureCode(code), field=field)


def _identifier(value: object, *, field: str) -> str:
    if (
        type(value) is not str
        or not value
        or value != value.strip()
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
    ):
        raise _error("RISK_ARTIFACT_IDENTIFIER_INVALID", field)
    return value


def _pattern(value: object, pattern: re.Pattern[str], *, field: str) -> str:
    if type(value) is not str or pattern.fullmatch(value) is None:
        raise _error("RISK_ARTIFACT_IDENTITY_INVALID", field)
    return value


def _attempt_id(value: object) -> str:
    if type(value) is not str:
        raise _error("RISK_ARTIFACT_IDENTITY_INVALID", "attempt_id")
    try:
        parsed = UUID(value)
    except (ValueError, AttributeError):
        raise _error("RISK_ARTIFACT_IDENTITY_INVALID", "attempt_id") from None
    if parsed.version != 4 or parsed.variant != RFC_4122 or str(parsed) != value:
        raise _error("RISK_ARTIFACT_IDENTITY_INVALID", "attempt_id")
    return value


def _finite(value: object, *, field: str) -> float:
    if type(value) is not float or not math.isfinite(value):
        raise _error("RISK_ARTIFACT_VALUE_INVALID", field)
    return 0.0 if value == 0.0 else value


def _finite_optional(value: object, *, field: str) -> float | None:
    return None if value is None else _finite(value, field=field)


def _schema_root() -> Path:
    packaged = Path(__file__).resolve().parents[1] / "schemas"
    if packaged.is_dir():
        return packaged
    source = Path(__file__).resolve().parents[3] / "schemas"
    if source.is_dir():
        return source
    raise _error("RISK_ARTIFACT_SCHEMA_SOURCE_MISSING", "schemas")


def _schema_source(schema_name: str) -> dict[str, object]:
    path = _schema_root() / f"{schema_name}.v1.schema.json"
    try:
        content = path.read_bytes()
        decoded = json.loads(content)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise _error("RISK_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name) from None
    if type(decoded) is not dict:
        raise _error("RISK_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
    return cast(dict[str, object], decoded)


def _compatible_schema_source(schema_name: str) -> dict[str, object]:
    writer_schemas = _COMPATIBLE_WRITER_SCHEMAS.get()
    content = None if writer_schemas is None else writer_schemas.get(schema_name)
    if content is None:
        return _schema_source(schema_name)
    try:
        decoded = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise _error("RISK_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name) from None
    if type(decoded) is not dict:
        raise _error("RISK_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
    return cast(dict[str, object], decoded)


def _validate_compatible_json_payload(
    payload: object,
    *,
    schema_name: str,
    source: Mapping[str, object],
) -> None:
    writer_schemas = _COMPATIBLE_WRITER_SCHEMAS.get()
    if writer_schemas is None or schema_name not in writer_schemas:
        return
    from equity_risk_engine.persistence.advanced_risk_artifacts import (
        AdvancedRiskArtifactError,
        _validate_json_schema,
    )

    try:
        _validate_json_schema(payload, source, field=schema_name)
    except AdvancedRiskArtifactError:
        raise _error("RISK_ARTIFACT_JSON_SCHEMA_MISMATCH", schema_name) from None


def _model_base(slug: str, model_id: str) -> str:
    return f"models/{slug}/{model_id}"


def _evaluation_base(slug: str, model_id: str, evaluation_method: EvaluationMethod) -> str:
    return f"{_model_base(slug, model_id)}/evaluations/{evaluation_method.value}"


def _table_directory(
    slug: str,
    model_id: str,
    evaluation_method: EvaluationMethod,
    schema_name: str,
) -> str:
    return f"{_evaluation_base(slug, model_id, evaluation_method)}/tables/{schema_name}.v1"


def _model_result_path(
    slug: str,
    model_id: str,
    evaluation_method: EvaluationMethod,
) -> str:
    return f"{_evaluation_base(slug, model_id, evaluation_method)}/model-result.v1.json"


def _diagnostics_path(
    slug: str,
    model_id: str,
    evaluation_method: EvaluationMethod,
) -> str:
    return f"{_evaluation_base(slug, model_id, evaluation_method)}/diagnostics.v1.json"


@dataclass(frozen=True, slots=True, init=False)
class CapabilityArtifactAvailability:
    """Exact public availability envelope with explicit physical references."""

    state: ResultAvailability
    artifact_paths: tuple[str, ...]
    reason_code: str | None
    request_reference: str | None
    error_code: str | None
    diagnostic_reference: str | None

    def __init__(
        self,
        *,
        state: object,
        artifact_paths: object = (),
        reason_code: object = None,
        request_reference: object = None,
        error_code: object = None,
        diagnostic_reference: object = None,
    ) -> None:
        if type(state) is not ResultAvailability or type(artifact_paths) is not tuple:
            raise _error("RISK_ARTIFACT_CAPABILITY_INVALID", "availability")
        paths = tuple(_identifier(path, field="artifact_paths") for path in artifact_paths)
        if len(set(paths)) != len(paths):
            raise _error("RISK_ARTIFACT_CAPABILITY_INVALID", "artifact_paths")
        checked_reason = (
            None if reason_code is None else _identifier(reason_code, field="reason_code")
        )
        checked_request = (
            None
            if request_reference is None
            else _identifier(request_reference, field="request_reference")
        )
        checked_error = None if error_code is None else _identifier(error_code, field="error_code")
        checked_diagnostic = (
            None
            if diagnostic_reference is None
            else _identifier(diagnostic_reference, field="diagnostic_reference")
        )
        if state is ResultAvailability.AVAILABLE:
            valid = bool(paths) and all(
                value is None
                for value in (checked_reason, checked_request, checked_error, checked_diagnostic)
            )
        elif state is ResultAvailability.NOT_APPLICABLE:
            valid = (
                not paths
                and checked_reason is not None
                and all(
                    value is None for value in (checked_request, checked_error, checked_diagnostic)
                )
            )
        elif state is ResultAvailability.NOT_REQUESTED:
            valid = (
                not paths
                and checked_request is not None
                and all(
                    value is None for value in (checked_reason, checked_error, checked_diagnostic)
                )
            )
        else:
            valid = (
                not paths
                and checked_error is not None
                and checked_diagnostic is not None
                and all(value is None for value in (checked_reason, checked_request))
            )
        if not valid:
            raise _error("RISK_ARTIFACT_CAPABILITY_INVALID", "availability")
        object.__setattr__(self, "state", state)
        object.__setattr__(self, "artifact_paths", paths)
        object.__setattr__(self, "reason_code", checked_reason)
        object.__setattr__(self, "request_reference", checked_request)
        object.__setattr__(self, "error_code", checked_error)
        object.__setattr__(self, "diagnostic_reference", checked_diagnostic)

    def canonical_payload(self) -> dict[str, object]:
        return {
            "artifact_paths": list(self.artifact_paths),
            "diagnostic_reference": self.diagnostic_reference,
            "error_code": self.error_code,
            "reason_code": self.reason_code,
            "request_reference": self.request_reference,
            "state": self.state.value,
        }


@dataclass(frozen=True, slots=True)
class ModelResultArtifact:
    """One closed model-result.v1 record with every capability explicit."""

    calculation_id: str
    attempt_id: str
    model_family: ModelFamily
    registered_model_slug: str
    model_id: str
    fitted_model_id: str
    evaluation_method: EvaluationMethod
    horizon: Horizon
    model_result_status: ModelResultStatus
    validation_only: bool
    requested_scenario_count: int | None
    observed_scenario_count: int | None
    risk_summary: CapabilityArtifactAvailability
    scenario_pnl: CapabilityArtifactAvailability
    empirical_tail: CapabilityArtifactAvailability
    var_contributions: CapabilityArtifactAvailability
    es_contributions: CapabilityArtifactAvailability
    random_stream: CapabilityArtifactAvailability
    monte_carlo_precision: CapabilityArtifactAvailability

    def canonical_payload(self) -> dict[str, object]:
        return {
            "attempt_id": self.attempt_id,
            "calculation_id": self.calculation_id,
            "capabilities": {
                "empirical_tail": self.empirical_tail.canonical_payload(),
                "es_contributions": self.es_contributions.canonical_payload(),
                "monte_carlo_precision": self.monte_carlo_precision.canonical_payload(),
                "random_stream": self.random_stream.canonical_payload(),
                "risk_summary": self.risk_summary.canonical_payload(),
                "scenario_pnl": self.scenario_pnl.canonical_payload(),
                "var_contributions": self.var_contributions.canonical_payload(),
            },
            "evaluation_method": self.evaluation_method.value,
            "fitted_model_id": self.fitted_model_id,
            "horizon": self.horizon.value,
            "model_family": self.model_family.value,
            "model_id": self.model_id,
            "model_result_status": self.model_result_status.value,
            "observed_scenario_count": self.observed_scenario_count,
            "registered_model_slug": self.registered_model_slug,
            "requested_scenario_count": self.requested_scenario_count,
            "schema_name": MODEL_RESULT_SCHEMA_NAME,
            "schema_version": RISK_ARTIFACT_SCHEMA_VERSION,
            "validation_only": self.validation_only,
        }


@dataclass(frozen=True, slots=True)
class NormalMCDiagnosticsArtifact:
    """Complete normal-MC stream and replicated-precision reproduction evidence."""

    calculation_id: str
    attempt_id: str
    model_id: str
    fitted_model_id: str
    evaluation_method: EvaluationMethod
    scenario_profile: ScenarioProfile
    total_scenario_count: int
    gross_market_exposure: float
    stream_plan_id: str
    stream_plan_canonical_json: str
    scenario_set_id: str
    valued_scenario_set_id: str
    stream_evidence: tuple[NormalMCReplicationGenerationEvidence, ...]
    weight_evidence: NormalMCWeightEvidence
    precision_evidence: tuple[ReplicatedPrecisionResult, ...]

    def canonical_payload(self) -> dict[str, object]:
        return {
            "attempt_id": self.attempt_id,
            "calculation_id": self.calculation_id,
            "evaluation_method": self.evaluation_method.value,
            "fitted_model_id": self.fitted_model_id,
            "gross_market_exposure": self.gross_market_exposure,
            "model_id": self.model_id,
            "precision_evidence": [row.canonical_payload() for row in self.precision_evidence],
            "scenario_profile": self.scenario_profile.value,
            "scenario_set_id": self.scenario_set_id,
            "schema_name": DIAGNOSTICS_SCHEMA_NAME,
            "schema_version": RISK_ARTIFACT_SCHEMA_VERSION,
            "stream_evidence": [row.canonical_payload() for row in self.stream_evidence],
            "stream_plan_canonical_json": self.stream_plan_canonical_json,
            "stream_plan_id": self.stream_plan_id,
            "total_scenario_count": self.total_scenario_count,
            "valued_scenario_set_id": self.valued_scenario_set_id,
            "weight_evidence": self.weight_evidence.canonical_payload(),
        }


@dataclass(frozen=True, slots=True)
class RiskSummaryRow:
    calculation_id: str
    attempt_id: str
    model_id: str
    evaluation_method: str
    confidence_level: float
    horizon: str
    current_portfolio_value: float
    gross_market_exposure: float
    net_market_exposure: float
    currency: str
    amount_unit: str
    analytical: bool
    validation_only: bool
    requested_scenario_count: int | None
    observed_scenario_count: int | None
    total_scenario_count: int | None
    var_available: bool
    var_algorithm_id: str | None
    raw_var: float | None
    public_var: float | None
    var_boundary_loss: float | None
    var_boundary_group_weight: float | None
    var_cumulative_mass_before: float | None
    var_cumulative_mass_after: float | None
    es_available: bool
    es_algorithm_id: str | None
    raw_es: float | None
    public_es: float | None
    es_consumed_tail_mass: float | None
    es_effective_tail_count: float | None
    es_boundary_loss: float | None
    es_boundary_consumed_fraction: float | None
    weight_normalization_id: str | None
    original_weight_total: float | None
    weight_normalization_factor: float | None
    var_replication_mean: float | None
    var_estimated_standard_error: float | None
    var_interval_half_width: float | None
    var_precision_tolerance: float | None
    var_precision_status: str | None
    es_replication_mean: float | None
    es_estimated_standard_error: float | None
    es_interval_half_width: float | None
    es_precision_tolerance: float | None
    es_precision_status: str | None
    var_contribution_availability: str
    es_contribution_availability: str
    tail_availability: str
    model_result_status: str
    fitted_model_id: str
    return_snapshot_id: str | None
    portfolio_snapshot_id: str
    market_snapshot_id: str | None
    valuation_origin_id: str | None
    scenario_set_id: str | None
    valued_scenario_set_id: str | None
    var_precision_algorithm_id: str | None = None
    var_replication_count: int | None = None
    var_replication_scenario_counts: tuple[int, ...] | None = None
    var_expected_tail_counts: tuple[float, ...] | None = None
    var_maximum_requested_confidence: float | None = None
    var_minimum_required_expected_tail_count: float | None = None
    var_pooled_estimate: float | None = None
    var_replication_estimates: tuple[float, ...] | None = None
    var_sample_standard_deviation: float | None = None
    var_student_t_critical: float | None = None
    var_student_t_critical_policy_id: str | None = None
    var_interval_lower: float | None = None
    var_interval_upper: float | None = None
    var_pooled_minus_replication_mean: float | None = None
    var_absolute_pooled_mean_difference: float | None = None
    var_relative_standard_error: float | None = None
    var_relative_standard_error_denominator: float | None = None
    var_tolerance_pooled_relative_component: float | None = None
    var_tolerance_gross_exposure_component: float | None = None
    var_tolerance_one_usd_floor_component: float | None = None
    var_nonfinite_fields: tuple[str, ...] | None = None
    es_precision_algorithm_id: str | None = None
    es_replication_count: int | None = None
    es_replication_scenario_counts: tuple[int, ...] | None = None
    es_expected_tail_counts: tuple[float, ...] | None = None
    es_maximum_requested_confidence: float | None = None
    es_minimum_required_expected_tail_count: float | None = None
    es_pooled_estimate: float | None = None
    es_replication_estimates: tuple[float, ...] | None = None
    es_sample_standard_deviation: float | None = None
    es_student_t_critical: float | None = None
    es_student_t_critical_policy_id: str | None = None
    es_interval_lower: float | None = None
    es_interval_upper: float | None = None
    es_pooled_minus_replication_mean: float | None = None
    es_absolute_pooled_mean_difference: float | None = None
    es_relative_standard_error: float | None = None
    es_relative_standard_error_denominator: float | None = None
    es_tolerance_pooled_relative_component: float | None = None
    es_tolerance_gross_exposure_component: float | None = None
    es_tolerance_one_usd_floor_component: float | None = None
    es_nonfinite_fields: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class ContributionRow:
    calculation_id: str
    attempt_id: str
    model_id: str
    evaluation_method: str
    confidence_level: float
    risk_measure: str
    aggregation_dimension: str
    member_id: str
    group_id: str
    contribution_method: str
    contribution_algorithm_id: str
    signed_loss_contribution: float
    raw_portfolio_risk: float
    reconciliation_tolerance: float
    currency: str
    amount_unit: str
    fitted_model_id: str
    portfolio_snapshot_id: str
    valuation_origin_id: str | None


@dataclass(frozen=True, slots=True)
class ScenarioPnlRow:
    calculation_id: str
    attempt_id: str
    model_id: str
    evaluation_method: str
    scenario_id: str
    source_date: date | None
    scenario_weight: float
    current_portfolio_value: float
    scenario_portfolio_value: float
    signed_portfolio_pnl: float
    loss: float
    currency: str
    amount_unit: str
    fitted_model_id: str
    portfolio_snapshot_id: str
    market_snapshot_id: str | None
    valuation_origin_id: str
    scenario_set_id: str
    valued_scenario_set_id: str
    scenario_vector_id: str
    scenario_valuation_id: str


@dataclass(frozen=True, slots=True)
class TailScenarioRow:
    calculation_id: str
    attempt_id: str
    model_id: str
    evaluation_method: str
    confidence_level: float
    tail_set_id: str
    tail_rank: int
    scenario_id: str
    source_date: date | None
    loss: float
    signed_portfolio_pnl: float
    original_scenario_weight: float
    es_consumed_weight: float
    es_consumed_fraction: float
    selection_reason: str
    scenario_set_id: str
    valued_scenario_set_id: str
    scenario_vector_id: str
    scenario_valuation_id: str


@dataclass(frozen=True, slots=True)
class TailScenarioPositionRow:
    calculation_id: str
    attempt_id: str
    model_id: str
    evaluation_method: str
    confidence_level: float
    tail_set_id: str
    scenario_id: str
    component_type: str
    component_id: str
    group_id: str
    source_date: date | None
    signed_pnl: float
    loss: float
    original_scenario_weight: float
    es_consumed_weight: float
    es_consumed_fraction: float
    scenario_set_id: str
    valued_scenario_set_id: str
    scenario_valuation_id: str


@dataclass(frozen=True, slots=True)
class RiskArtifactBundle:
    """One model/method's closed result JSON plus capability-applicable tables."""

    model_result: ModelResultArtifact
    risk_summary_rows: tuple[RiskSummaryRow, ...]
    normal_mc_diagnostics: NormalMCDiagnosticsArtifact | None = None
    contribution_rows: tuple[ContributionRow, ...] = ()
    scenario_pnl_rows: tuple[ScenarioPnlRow, ...] = ()
    tail_scenario_rows: tuple[TailScenarioRow, ...] = ()
    tail_scenario_position_rows: tuple[TailScenarioPositionRow, ...] = ()

    def __post_init__(self) -> None:
        _validate_bundle(self)


@dataclass(frozen=True, slots=True)
class ValidatedRiskArtifactPackage:
    package: SealedPackage
    bundles: tuple[RiskArtifactBundle, ...]


def _table_contract(schema_name: str) -> tuple[tuple[tuple[str, str, bool], ...], tuple[str, ...]]:
    source = _schema_source(schema_name)
    if (
        source.get("schema_name") != schema_name
        or source.get("schema_version") != RISK_ARTIFACT_SCHEMA_VERSION
        or source.get("format") != "PARQUET"
        or type(source.get("fields")) is not list
        or type(source.get("primary_key")) is not list
    ):
        raise _error("RISK_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
    checked_fields: list[tuple[str, str, bool]] = []
    for raw in cast(list[object], source["fields"]):
        if (
            type(raw) is not list
            or len(raw) != 3
            or type(raw[0]) is not str
            or raw[1]
            not in {
                "UTF8",
                "FLOAT64",
                "INT64",
                "BOOLEAN",
                "DATE32",
                "UTF8_LIST",
                "FLOAT64_LIST",
                "INT64_LIST",
            }
            or type(raw[2]) is not bool
        ):
            raise _error("RISK_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
        checked_fields.append((raw[0], cast(str, raw[1]), raw[2]))
    raw_key = cast(list[object], source["primary_key"])
    if any(type(value) is not str for value in raw_key):
        raise _error("RISK_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
    primary_key = cast(tuple[str, ...], tuple(raw_key))
    names = tuple(row[0] for row in checked_fields)
    if (
        not checked_fields
        or len(set(names)) != len(names)
        or not primary_key
        or len(set(primary_key)) != len(primary_key)
        or any(value not in names for value in primary_key)
    ):
        raise _error("RISK_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
    return tuple(checked_fields), primary_key


def _closed_schema_values(schema_name: str, field_name: str) -> tuple[str, ...]:
    source = _schema_source(schema_name)
    raw_constraints = source.get("closed_values")
    if type(raw_constraints) is not dict:
        raise _error("RISK_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
    raw_values = cast(dict[str, object], raw_constraints).get(field_name)
    if (
        type(raw_values) is not list
        or not raw_values
        or any(type(value) is not str for value in raw_values)
        or len(set(cast(list[str], raw_values))) != len(raw_values)
    ):
        raise _error("RISK_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
    return tuple(cast(list[str], raw_values))


def _arrow_type(name: str) -> pa.DataType:
    return {
        "UTF8": pa.string(),
        "FLOAT64": pa.float64(),
        "INT64": pa.int64(),
        "BOOLEAN": pa.bool_(),
        "DATE32": pa.date32(),
        "UTF8_LIST": pa.list_(pa.field("element", pa.string())),
        "FLOAT64_LIST": pa.list_(pa.field("element", pa.float64())),
        "INT64_LIST": pa.list_(pa.field("element", pa.int64())),
    }[name]


def _arrow_schema(schema_name: str, *, calculation_id: str, attempt_id: str) -> pa.Schema:
    contract_fields, primary_key = _table_contract(schema_name)
    metadata = {
        b"engine.schema_name": schema_name.encode("utf-8"),
        b"engine.schema_version": _artifact_schema_version(schema_name).encode("ascii"),
        b"calculation_id": calculation_id.encode("utf-8"),
        b"attempt_id": attempt_id.encode("utf-8"),
        b"engine.primary_key_fields": canonical_json_bytes(list(primary_key)).rstrip(b"\n"),
        **_PARQUET_PHYSICAL_POLICY_METADATA,
    }
    return pa.schema(
        [
            pa.field(name, _arrow_type(type_name), nullable=nullable)
            for name, type_name, nullable in contract_fields
        ],
        metadata=metadata,
    )


def _row_mapping(row: object, *, schema_name: str) -> dict[str, object]:
    contract_fields, _ = _table_contract(schema_name)
    if not hasattr(row, "__dataclass_fields__"):
        raise _error("RISK_ARTIFACT_ROW_INVALID", schema_name)
    actual_names = tuple(cast(Mapping[str, object], row.__dataclass_fields__))
    expected_names = tuple(field[0] for field in contract_fields)
    if actual_names != expected_names:
        raise _error("RISK_ARTIFACT_SCHEMA_MISMATCH", schema_name)
    result: dict[str, object] = {}
    for field_name, type_name, nullable in contract_fields:
        value = getattr(row, field_name)
        if value is None:
            if not nullable:
                raise _error("RISK_ARTIFACT_ROW_INVALID", field_name)
        elif type_name == "UTF8":
            _identifier(value, field=field_name)
        elif type_name == "FLOAT64":
            _finite(value, field=field_name)
        elif type_name == "INT64":
            if type(value) is not int or not -(2**63) <= value < 2**63:
                raise _error("RISK_ARTIFACT_ROW_INVALID", field_name)
        elif type_name == "BOOLEAN":
            if type(value) is not bool:
                raise _error("RISK_ARTIFACT_ROW_INVALID", field_name)
        elif type_name == "DATE32" and (type(value) is not date or isinstance(value, datetime)):
            raise _error("RISK_ARTIFACT_ROW_INVALID", field_name)
        elif type_name.endswith("_LIST"):
            if type(value) is not tuple:
                raise _error("RISK_ARTIFACT_ROW_INVALID", field_name)
            element_type = type_name.removesuffix("_LIST")
            if element_type == "UTF8":
                for item in value:
                    _identifier(item, field=field_name)
            elif element_type == "FLOAT64":
                for item in value:
                    _finite(item, field=field_name)
            elif any(type(item) is not int or not -(2**63) <= item < 2**63 for item in value):
                raise _error("RISK_ARTIFACT_ROW_INVALID", field_name)
        result[field_name] = value
    return result


def _primary_key(row: object, *, schema_name: str) -> tuple[object, ...]:
    _, names = _table_contract(schema_name)
    return tuple(getattr(row, name) for name in names)


def _validate_rows(
    rows: tuple[object, ...],
    *,
    row_type: type[object],
    schema_name: str,
) -> None:
    if any(type(row) is not row_type for row in rows):
        raise _error("RISK_ARTIFACT_ROW_INVALID", schema_name)
    keys: list[tuple[object, ...]] = []
    for row in rows:
        _row_mapping(row, schema_name=schema_name)
        keys.append(_primary_key(row, schema_name=schema_name))
    if len(set(keys)) != len(keys):
        raise _error("RISK_ARTIFACT_PRIMARY_KEY_DUPLICATE", schema_name)


def _available(*paths: str) -> CapabilityArtifactAvailability:
    return CapabilityArtifactAvailability(
        state=ResultAvailability.AVAILABLE,
        artifact_paths=tuple(paths),
    )


def _not_applicable(reason: str) -> CapabilityArtifactAvailability:
    return CapabilityArtifactAvailability(
        state=ResultAvailability.NOT_APPLICABLE,
        reason_code=reason,
    )


def build_model_result_artifact(
    *,
    calculation_id: object,
    attempt_id: object,
    model_family: object,
    model_id: object,
    fitted_model_id: object,
    evaluation_method: object,
    model_result_status: object,
    requested_scenario_count: object = None,
    observed_scenario_count: object = None,
) -> ModelResultArtifact:
    """Create one of the three exact successful M3 baseline capability shapes."""

    checked_calculation = _pattern(calculation_id, _SHA256_ID, field="calculation_id")
    checked_attempt = _attempt_id(attempt_id)
    checked_model = _pattern(model_id, _MODEL_ID, field="model_id")
    checked_fitted = _pattern(fitted_model_id, _FITTED_MODEL_ID, field="fitted_model_id")
    if type(model_family) is not ModelFamily or type(evaluation_method) is not EvaluationMethod:
        raise _error("RISK_ARTIFACT_METHOD_INVALID", "model_family_evaluation_method")
    if type(model_result_status) is not ModelResultStatus or model_result_status not in {
        ModelResultStatus.COMPLETED,
        ModelResultStatus.COMPLETED_WITH_WARNINGS,
    }:
        raise _error("RISK_ARTIFACT_STATUS_INVALID", "model_result_status")
    if model_family is ModelFamily.DELTA_NORMAL:
        slug = "delta-normal"
    elif model_family is ModelFamily.HISTORICAL_SIMULATION:
        slug = "historical-simulation"
    else:
        raise _error("RISK_ARTIFACT_METHOD_INVALID", "model_family")
    diagnostics_path = _diagnostics_path(slug, checked_model, evaluation_method)
    risk_path = _table_directory(
        slug,
        checked_model,
        evaluation_method,
        RISK_SUMMARY_SCHEMA_NAME,
    )
    contribution_path = _table_directory(
        slug,
        checked_model,
        evaluation_method,
        CONTRIBUTION_SCHEMA_NAME,
    )
    scenario_path = _table_directory(
        slug,
        checked_model,
        evaluation_method,
        SCENARIO_PNL_SCHEMA_NAME,
    )
    tail_path = _table_directory(
        slug,
        checked_model,
        evaluation_method,
        TAIL_SCENARIO_SCHEMA_NAME,
    )
    tail_position_path = _table_directory(
        slug,
        checked_model,
        evaluation_method,
        TAIL_SCENARIO_POSITION_SCHEMA_NAME,
    )
    if (
        evaluation_method is EvaluationMethod.ANALYTICAL
        and model_family is ModelFamily.DELTA_NORMAL
    ):
        validation_only = False
        checked_requested = None
        checked_observed = None
        scenario = _not_applicable("ANALYTICAL_METHOD_HAS_NO_SCENARIOS")
        tail = _not_applicable("ANALYTICAL_METHOD_HAS_NO_EMPIRICAL_TAIL")
        var_contribution = _available(contribution_path)
        es_contribution = _available(contribution_path)
        random_stream = _not_applicable("ANALYTICAL_METHOD_HAS_NO_RANDOM_STREAM")
        precision = _not_applicable("ANALYTICAL_METHOD_HAS_NO_MONTE_CARLO_PRECISION")
    elif (
        evaluation_method is EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION
        and model_family is ModelFamily.DELTA_NORMAL
    ):
        if type(requested_scenario_count) is not int or requested_scenario_count <= 0:
            raise _error("RISK_ARTIFACT_SCENARIO_COUNT_INVALID", "requested_scenario_count")
        if observed_scenario_count is not None:
            raise _error("RISK_ARTIFACT_SCENARIO_COUNT_INVALID", "observed_scenario_count")
        validation_only = True
        checked_requested = requested_scenario_count
        checked_observed = None
        scenario = _available(scenario_path)
        tail = _available(tail_path, tail_position_path)
        no_contributions = _not_applicable("NORMAL_MC_VALIDATION_HAS_NO_PROMOTED_CONTRIBUTIONS")
        var_contribution = no_contributions
        es_contribution = no_contributions
        random_stream = _available(diagnostics_path)
        precision = _available(risk_path, diagnostics_path)
    elif (
        evaluation_method is EvaluationMethod.EMPIRICAL_HISTORICAL
        and model_family is ModelFamily.HISTORICAL_SIMULATION
    ):
        if requested_scenario_count is not None or (
            type(observed_scenario_count) is not int or not 750 <= observed_scenario_count <= 1250
        ):
            raise _error("RISK_ARTIFACT_SCENARIO_COUNT_INVALID", "scenario_count")
        validation_only = False
        checked_requested = None
        checked_observed = observed_scenario_count
        scenario = _available(scenario_path)
        tail = _available(tail_path, tail_position_path)
        var_contribution = _not_applicable("SCENARIO_VAR_CONTRIBUTIONS_NOT_APPLICABLE")
        es_contribution = _available(contribution_path)
        random_stream = _not_applicable("HISTORICAL_METHOD_HAS_NO_RANDOM_STREAM")
        precision = _not_applicable("HISTORICAL_METHOD_HAS_NO_MONTE_CARLO_PRECISION")
    else:
        raise _error("RISK_ARTIFACT_METHOD_INVALID", "model_family_evaluation_method")
    result = ModelResultArtifact(
        calculation_id=checked_calculation,
        attempt_id=checked_attempt,
        model_family=model_family,
        registered_model_slug=slug,
        model_id=checked_model,
        fitted_model_id=checked_fitted,
        evaluation_method=evaluation_method,
        horizon=Horizon.ONE_US_SESSION,
        model_result_status=model_result_status,
        validation_only=validation_only,
        requested_scenario_count=checked_requested,
        observed_scenario_count=checked_observed,
        risk_summary=_available(risk_path),
        scenario_pnl=scenario,
        empirical_tail=tail,
        var_contributions=var_contribution,
        es_contributions=es_contribution,
        random_stream=random_stream,
        monte_carlo_precision=precision,
    )
    return result


def _normal_mc_allocation(total_scenario_count: int) -> tuple[int, ...]:
    base, remainder = divmod(total_scenario_count, NORMAL_MC_REPLICATION_COUNT)
    return tuple(
        base + (1 if index < remainder else 0) for index in range(NORMAL_MC_REPLICATION_COUNT)
    )


def _is_identifier_value(value: object) -> bool:
    return (
        type(value) is str
        and bool(value)
        and value == value.strip()
        and all(ord(character) >= 32 and ord(character) != 127 for character in value)
    )


def _validate_normal_mc_weight_evidence(value: NormalMCWeightEvidence) -> None:
    if type(value) is not NormalMCWeightEvidence:
        raise _error("RISK_ARTIFACT_PRECISION_INVALID", "weight_evidence")
    counts = value.replication_scenario_counts
    expected_counts = (
        _normal_mc_allocation(value.total_scenario_count)
        if type(value.total_scenario_count) is int
        and value.total_scenario_count >= NORMAL_MC_REPLICATION_COUNT
        else ()
    )
    if (
        type(value.total_scenario_count) is not int
        or value.total_scenario_count < NORMAL_MC_REPLICATION_COUNT
        or type(value.replication_count) is not int
        or value.replication_count != NORMAL_MC_REPLICATION_COUNT
        or type(counts) is not tuple
        or counts != expected_counts
        or any(type(count) is not int or count <= 0 for count in counts)
        or sum(counts) != value.total_scenario_count
        or type(value.pooled_weight) is not float
        or not math.isfinite(value.pooled_weight)
        or type(value.replication_weights) is not tuple
        or len(value.replication_weights) != NORMAL_MC_REPLICATION_COUNT
        or any(
            type(weight) is not float or not math.isfinite(weight)
            for weight in value.replication_weights
        )
        or type(value.pooled_weight_total) is not float
        or not math.isfinite(value.pooled_weight_total)
        or type(value.replication_weight_totals) is not tuple
        or len(value.replication_weight_totals) != NORMAL_MC_REPLICATION_COUNT
        or any(
            type(total) is not float or not math.isfinite(total)
            for total in value.replication_weight_totals
        )
        or type(value.scenario_id_ranges) is not tuple
        or len(value.scenario_id_ranges) != NORMAL_MC_REPLICATION_COUNT
        or value.pooled_weight != 1.0 / value.total_scenario_count
        or value.replication_weights != tuple(1.0 / count for count in counts)
        or abs(value.pooled_weight_total - 1.0) > 1e-12
        or any(abs(total - 1.0) > 1e-12 for total in value.replication_weight_totals)
    ):
        raise _error("RISK_ARTIFACT_PRECISION_INVALID", "weight_evidence")
    expected_ranges = tuple(
        (
            f"rep-{index:04d}/scenario-{0:08d}",
            f"rep-{index:04d}/scenario-{count - 1:08d}",
        )
        for index, count in enumerate(counts)
    )
    if value.scenario_id_ranges != expected_ranges:
        raise _error("RISK_ARTIFACT_PRECISION_INVALID", "scenario_id_ranges")


def _validate_normal_mc_stream_plan_payload(
    value: NormalMCDiagnosticsArtifact,
    stream_plan_payload: dict[str, object],
) -> tuple[dict[str, object], list[object], tuple[int, ...], int]:
    if set(stream_plan_payload) != _NORMAL_MC_STREAM_PLAN_KEYS:
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "stream_plan")
    request_identity = stream_plan_payload["request_identity"]
    plan_replications = stream_plan_payload["replications"]
    root_seed = stream_plan_payload["root_seed"]
    if (
        type(request_identity) is not dict
        or set(request_identity) != _NORMAL_MC_REQUEST_IDENTITY_KEYS
        or type(plan_replications) is not list
        or len(plan_replications) != NORMAL_MC_REPLICATION_COUNT
        or type(root_seed) is not int
        or not 0 <= root_seed <= MAX_ROOT_SEED
    ):
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "stream_plan")
    checked_request = cast(dict[str, object], request_identity)
    factor_ids = checked_request["ordered_risk_factor_ids"]
    if (
        type(factor_ids) is not list
        or not factor_ids
        or any(not _is_identifier_value(item) for item in factor_ids)
        or len(set(cast(list[str], factor_ids))) != len(factor_ids)
        or type(stream_plan_payload["model_configuration_id"]) is not str
        or _CONFIG_ID.fullmatch(stream_plan_payload["model_configuration_id"]) is None
        or not _is_identifier_value(stream_plan_payload["code_source_id"])
        or not _is_identifier_value(stream_plan_payload["numerical_execution_profile_id"])
        or type(checked_request["child_calculation_id"]) is not str
        or _SHA256_ID.fullmatch(checked_request["child_calculation_id"]) is None
        or checked_request["evaluation_method"]
        != EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION.value
        or checked_request["fitted_model_id"] != value.fitted_model_id
        or checked_request["horizon"] != Horizon.ONE_US_SESSION.value
        or checked_request["requested_es_confidences"] != list(ONE_SESSION_ES_CONFIDENCES)
        or checked_request["requested_output"] != OutputDiscriminant.SCENARIO.value
        or checked_request["requested_scenario_count"] != value.total_scenario_count
        or checked_request["requested_var_confidences"] != list(ONE_SESSION_VAR_CONFIDENCES)
        or checked_request["scenario_profile"] != value.scenario_profile.value
        or checked_request["storage_profile"]
        not in {
            StorageProfile.FULL_DAILY_RISK.value,
            StorageProfile.BACKTEST_EVIDENCE.value,
        }
    ):
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "request_identity")
    stream_plan_identity = {
        key: item for key, item in stream_plan_payload.items() if key != "stream_plan_id"
    }
    if (
        canonical_json(stream_plan_payload) != value.stream_plan_canonical_json
        or canonical_sha256_id(stream_plan_identity) != value.stream_plan_id
        or stream_plan_payload["stream_plan_id"] != value.stream_plan_id
        or stream_plan_payload["model_id"] != value.model_id
        or stream_plan_payload["fitted_model_id"] != value.fitted_model_id
        or stream_plan_payload["evaluation_algorithm_id"] != NORMAL_MONTE_CARLO_VALIDATION_ID
        or stream_plan_payload["normal_transform_algorithm_id"] != NORMAL_DRAW_TRANSFORM_ORDER_ID
        or stream_plan_payload["precision_algorithm_id"] != REPLICATED_NORMAL_MC_PRECISION_ID
        or stream_plan_payload["replication_count"] != NORMAL_MC_REPLICATION_COUNT
        or stream_plan_payload["stream_derivation_algorithm_id"] != SEMANTIC_SEEDSEQUENCE_STREAMS_ID
    ):
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "stream_plan")
    return (
        checked_request,
        cast(list[object], plan_replications),
        _normal_mc_allocation(value.total_scenario_count),
        root_seed,
    )


def _validate_normal_mc_diagnostics(value: NormalMCDiagnosticsArtifact) -> None:
    if type(value) is not NormalMCDiagnosticsArtifact:
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "diagnostics")
    _pattern(value.calculation_id, _SHA256_ID, field="calculation_id")
    _attempt_id(value.attempt_id)
    _pattern(value.model_id, _MODEL_ID, field="model_id")
    _pattern(value.fitted_model_id, _FITTED_MODEL_ID, field="fitted_model_id")
    _pattern(value.stream_plan_id, _SHA256_ID, field="stream_plan_id")
    _pattern(value.scenario_set_id, _SHA256_ID, field="scenario_set_id")
    _pattern(value.valued_scenario_set_id, _SHA256_ID, field="valued_scenario_set_id")
    if (
        value.evaluation_method is not EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION
        or type(value.scenario_profile) is not ScenarioProfile
        or type(value.total_scenario_count) is not int
        or value.total_scenario_count <= 0
        or type(value.gross_market_exposure) is not float
        or not math.isfinite(value.gross_market_exposure)
        or value.gross_market_exposure < 0.0
        or type(value.stream_plan_canonical_json) is not str
    ):
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "diagnostics")
    expected_profile_count = (
        value.total_scenario_count == 10_000
        if value.scenario_profile is ScenarioProfile.DEVELOPMENT
        else value.total_scenario_count == 100_000
        if value.scenario_profile is ScenarioProfile.DAILY_FINAL
        else value.total_scenario_count >= 1_000_000
    )
    if not expected_profile_count:
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "scenario_profile")
    if (
        type(value.stream_evidence) is not tuple
        or len(value.stream_evidence) != NORMAL_MC_REPLICATION_COUNT
        or any(
            type(row) is not NormalMCReplicationGenerationEvidence
            or type(row.stream) is not SemanticStreamEvidence
            or type(row.stream.semantic_key) is not SemanticStreamKey
            for row in value.stream_evidence
        )
    ):
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "stream_evidence")
    try:
        stream_plan_payload = json.loads(value.stream_plan_canonical_json)
    except json.JSONDecodeError:
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "stream_plan") from None
    if type(stream_plan_payload) is not dict:
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "stream_plan")
    request_identity, plan_replications, expected_counts, root_seed = (
        _validate_normal_mc_stream_plan_payload(
            value,
            cast(dict[str, object], stream_plan_payload),
        )
    )
    shared_forecast_session = value.stream_evidence[0].stream.semantic_key.forecast_session
    shared_target_session = value.stream_evidence[0].stream.semantic_key.target_session
    child_calculation_id = cast(str, request_identity["child_calculation_id"])
    for index, row in enumerate(value.stream_evidence):
        plan_replication = plan_replications[index]
        expected_count = expected_counts[index]
        expected_replication_id = f"rep-{index:04d}"
        expected_range = (
            f"{expected_replication_id}/scenario-{0:08d}",
            f"{expected_replication_id}/scenario-{expected_count - 1:08d}",
        )
        if (
            type(row) is not NormalMCReplicationGenerationEvidence
            or type(plan_replication) is not dict
            or set(plan_replication) != _NORMAL_MC_REPLICATION_PLAN_KEYS
            or type(row.stream) is not SemanticStreamEvidence
            or type(row.stream.semantic_key) is not SemanticStreamKey
            or type(row.replication_index) is not int
            or row.replication_index != index
            or row.stream.replication_index != index
            or row.stream.replication_id != expected_replication_id
            or row.stream.root_seed != root_seed
            or row.stream.replication_scenario_count != expected_count
            or row.stream.scenario_index_range != (0, expected_count - 1)
            or row.scenario_id_range != expected_range
            or row.stream.scenario_id_range != expected_range
            or row.stream.semantic_key.replication_index != index
            or row.stream.semantic_key.child_calculation_id != child_calculation_id
            or row.stream.semantic_key.purpose is not StreamPurpose.SCENARIO
            or row.stream.semantic_key.forecast_session != shared_forecast_session
            or row.stream.semantic_key.target_session != shared_target_session
            or plan_replication["replication_index"] != index
            or plan_replication["replication_id"] != expected_replication_id
            or plan_replication["scenario_count"] != expected_count
            or plan_replication["scenario_id_range"] != list(expected_range)
            or type(plan_replication["pooled_scenario_weight"]) is not float
            or plan_replication["pooled_scenario_weight"] != 1.0 / value.total_scenario_count
            or type(plan_replication["replication_scenario_weight"]) is not float
            or plan_replication["replication_scenario_weight"] != 1.0 / expected_count
            or canonical_json(plan_replication["semantic_key"])
            != row.stream.semantic_key_canonical_json
        ):
            raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "stream_evidence")
        try:
            expected_stream = derive_stream_evidence(
                key=row.stream.semantic_key,
                root_seed=row.stream.root_seed,
                replication_scenario_count=row.stream.replication_scenario_count,
            )
        except (TypeError, ValueError, RuntimeError):
            raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "stream_evidence") from None
        if expected_stream != row.stream:
            raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "stream_evidence")
    _validate_normal_mc_weight_evidence(value.weight_evidence)
    counts = value.weight_evidence.replication_scenario_counts
    if (
        value.weight_evidence.total_scenario_count != value.total_scenario_count
        or counts != expected_counts
        or tuple(row.stream.replication_scenario_count for row in value.stream_evidence) != counts
        or tuple(row.scenario_id_range for row in value.stream_evidence)
        != value.weight_evidence.scenario_id_ranges
    ):
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "allocation")
    expected_precision_keys = (
        (PrecisionStatisticKind.VAR, 0.95),
        (PrecisionStatisticKind.VAR, 0.975),
        (PrecisionStatisticKind.VAR, 0.99),
        (PrecisionStatisticKind.ES, 0.975),
        (PrecisionStatisticKind.ES, 0.99),
    )
    if (
        type(value.precision_evidence) is not tuple
        or tuple((row.statistic_kind, row.confidence_level) for row in value.precision_evidence)
        != expected_precision_keys
    ):
        raise _error("RISK_ARTIFACT_PRECISION_INVALID", "precision_evidence")
    for precision_row in value.precision_evidence:
        if (
            type(precision_row) is not ReplicatedPrecisionResult
            or precision_row.pooled_estimate is None
            or precision_row.replication_estimates is None
            or precision_row.replication_scenario_counts != counts
            or precision_row.maximum_requested_confidence != max(ONE_SESSION_VAR_CONFIDENCES)
            or precision_row.precision_status is PrecisionStatus.NONFINITE
        ):
            raise _error("RISK_ARTIFACT_PRECISION_INVALID", "precision_evidence")
        try:
            expected = calculate_replicated_precision(
                statistic_kind=precision_row.statistic_kind,
                confidence_level=precision_row.confidence_level,
                pooled_estimate=precision_row.pooled_estimate,
                replication_estimates=precision_row.replication_estimates,
                replication_scenario_counts=precision_row.replication_scenario_counts,
                gross_market_exposure=value.gross_market_exposure,
                maximum_requested_confidence=precision_row.maximum_requested_confidence,
            )
        except (TypeError, ValueError, RuntimeError):
            raise _error("RISK_ARTIFACT_PRECISION_INVALID", "precision_evidence") from None
        if expected != precision_row:
            raise _error("RISK_ARTIFACT_PRECISION_INVALID", "precision_evidence")


def build_normal_mc_diagnostics_artifact(
    *,
    calculation_id: object,
    attempt_id: object,
    model_id: object,
    fitted_model_id: object,
    market_scenarios: object,
    risk_result: object,
) -> NormalMCDiagnosticsArtifact:
    """Bind already-calculated stream and precision evidence without recomputation."""

    if (
        type(market_scenarios) is not NormalMCMarketScenarioSet
        or type(risk_result) is not NormalMCRiskResult
    ):
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "inputs")
    checked_calculation = _pattern(calculation_id, _SHA256_ID, field="calculation_id")
    checked_attempt = _attempt_id(attempt_id)
    checked_model = _pattern(model_id, _MODEL_ID, field="model_id")
    checked_fitted = _pattern(fitted_model_id, _FITTED_MODEL_ID, field="fitted_model_id")
    plan = market_scenarios.stream_plan
    if (
        type(plan) is not NormalMCStreamPlan
        or type(market_scenarios.scenarios) is not tuple
        or any(type(row) is not NormalMCMarketScenario for row in market_scenarios.scenarios)
    ):
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "market_scenarios")
    expected_scenario_ids = tuple(
        f"rep-{replication_index:04d}/scenario-{scenario_index:08d}"
        for replication_index, replication in enumerate(plan.replications)
        for scenario_index in range(replication.scenario_count)
    )
    actual_scenario_ids = tuple(row.scenario_id for row in market_scenarios.scenarios)
    expected_scenario_set_id = canonical_sha256_id(
        {
            "cholesky_factor": [list(row) for row in market_scenarios.cholesky_factor],
            "fitted_model_id": plan.fitted_model_id,
            "ordered_risk_factor_ids": list(plan.ordered_risk_factor_ids),
            "scenario_ids": list(actual_scenario_ids),
            "stream_plan_id": plan.stream_plan_id,
            "transform_algorithm_id": NORMAL_DRAW_TRANSFORM_ORDER_ID,
        }
    )
    if (
        plan.model_id != checked_model
        or plan.fitted_model_id != checked_fitted
        or market_scenarios.ordered_risk_factor_ids != plan.ordered_risk_factor_ids
        or market_scenarios.cholesky_status is not CholeskyStatus.SUCCEEDED
        or market_scenarios.transform_expression != "R=Z@cholesky(C).T"
        or market_scenarios.transform_algorithm_id != NORMAL_DRAW_TRANSFORM_ORDER_ID
        or len(market_scenarios.scenarios) != plan.total_scenario_count
        or actual_scenario_ids != expected_scenario_ids
        or market_scenarios.scenario_set_id != expected_scenario_set_id
        or risk_result.stream_plan_id != plan.stream_plan_id
        or risk_result.weight_evidence.total_scenario_count != plan.total_scenario_count
        or len(market_scenarios.replication_evidence) != NORMAL_MC_REPLICATION_COUNT
    ):
        raise _error("RISK_ARTIFACT_LINEAGE_MISMATCH", "normal_mc_diagnostics")
    artifact = NormalMCDiagnosticsArtifact(
        calculation_id=checked_calculation,
        attempt_id=checked_attempt,
        model_id=checked_model,
        fitted_model_id=checked_fitted,
        evaluation_method=EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
        scenario_profile=risk_result.scenario_profile,
        total_scenario_count=plan.total_scenario_count,
        gross_market_exposure=risk_result.gross_market_exposure,
        stream_plan_id=plan.stream_plan_id,
        stream_plan_canonical_json=canonical_json(plan.canonical_payload()),
        scenario_set_id=market_scenarios.scenario_set_id,
        valued_scenario_set_id=risk_result.valued_scenario_set_id,
        stream_evidence=market_scenarios.replication_evidence,
        weight_evidence=risk_result.weight_evidence,
        precision_evidence=tuple(row.precision for row in risk_result.statistics),
    )
    _validate_normal_mc_diagnostics(artifact)
    return artifact


def _validate_model_result(result: ModelResultArtifact) -> None:
    _pattern(result.calculation_id, _SHA256_ID, field="calculation_id")
    _attempt_id(result.attempt_id)
    _pattern(result.model_id, _MODEL_ID, field="model_id")
    _pattern(result.fitted_model_id, _FITTED_MODEL_ID, field="fitted_model_id")
    if (
        type(result.horizon) is not Horizon
        or result.horizon is not Horizon.ONE_US_SESSION
        or type(result.model_result_status) is not ModelResultStatus
        or result.model_result_status
        not in {ModelResultStatus.COMPLETED, ModelResultStatus.COMPLETED_WITH_WARNINGS}
        or type(result.validation_only) is not bool
    ):
        raise _error("RISK_ARTIFACT_MODEL_RESULT_INVALID", "model_result")
    expected = build_model_result_artifact(
        calculation_id=result.calculation_id,
        attempt_id=result.attempt_id,
        model_family=result.model_family,
        model_id=result.model_id,
        fitted_model_id=result.fitted_model_id,
        evaluation_method=result.evaluation_method,
        model_result_status=result.model_result_status,
        requested_scenario_count=result.requested_scenario_count,
        observed_scenario_count=result.observed_scenario_count,
    )
    if expected != result:
        raise _error("RISK_ARTIFACT_CAPABILITY_MISMATCH", "model_result")


def _all_none(values: Iterable[object]) -> bool:
    return all(value is None for value in values)


def _all_present(values: Iterable[object]) -> bool:
    return all(value is not None for value in values)


def _tau_mass(*values: float) -> float:
    return 128.0 * sys.float_info.epsilon * max(1.0, *(abs(value) for value in values))


def _tau_risk(*values: float) -> float:
    return 256.0 * sys.float_info.epsilon * max(1.0, *(abs(value) for value in values))


def _precision_field_names(prefix: str) -> tuple[str, ...]:
    return (
        f"{prefix}_replication_mean",
        f"{prefix}_estimated_standard_error",
        f"{prefix}_interval_half_width",
        f"{prefix}_precision_tolerance",
        f"{prefix}_precision_status",
        f"{prefix}_precision_algorithm_id",
        f"{prefix}_replication_count",
        f"{prefix}_replication_scenario_counts",
        f"{prefix}_expected_tail_counts",
        f"{prefix}_maximum_requested_confidence",
        f"{prefix}_minimum_required_expected_tail_count",
        f"{prefix}_pooled_estimate",
        f"{prefix}_replication_estimates",
        f"{prefix}_sample_standard_deviation",
        f"{prefix}_student_t_critical",
        f"{prefix}_student_t_critical_policy_id",
        f"{prefix}_interval_lower",
        f"{prefix}_interval_upper",
        f"{prefix}_pooled_minus_replication_mean",
        f"{prefix}_absolute_pooled_mean_difference",
        f"{prefix}_relative_standard_error",
        f"{prefix}_relative_standard_error_denominator",
        f"{prefix}_tolerance_pooled_relative_component",
        f"{prefix}_tolerance_gross_exposure_component",
        f"{prefix}_tolerance_one_usd_floor_component",
        f"{prefix}_nonfinite_fields",
    )


def _precision_field_values(
    prefix: str,
    evidence: ReplicatedPrecisionResult,
) -> dict[str, object]:
    if evidence.confidence_interval is None or evidence.tolerance is None:
        raise _error("RISK_ARTIFACT_PRECISION_INVALID", f"{prefix}_precision")
    lower, upper = evidence.confidence_interval
    tolerance = evidence.tolerance
    return {
        f"{prefix}_replication_mean": evidence.replication_mean,
        f"{prefix}_estimated_standard_error": evidence.full_sample_standard_error,
        f"{prefix}_interval_half_width": evidence.interval_half_width,
        f"{prefix}_precision_tolerance": tolerance.final_tolerance,
        f"{prefix}_precision_status": evidence.precision_status.value,
        f"{prefix}_precision_algorithm_id": evidence.algorithm_id,
        f"{prefix}_replication_count": evidence.replication_count,
        f"{prefix}_replication_scenario_counts": evidence.replication_scenario_counts,
        f"{prefix}_expected_tail_counts": evidence.expected_tail_counts,
        f"{prefix}_maximum_requested_confidence": evidence.maximum_requested_confidence,
        f"{prefix}_minimum_required_expected_tail_count": (
            evidence.minimum_required_expected_tail_count
        ),
        f"{prefix}_pooled_estimate": evidence.pooled_estimate,
        f"{prefix}_replication_estimates": evidence.replication_estimates,
        f"{prefix}_sample_standard_deviation": evidence.sample_standard_deviation,
        f"{prefix}_student_t_critical": evidence.student_t_critical,
        f"{prefix}_student_t_critical_policy_id": evidence.student_t_critical_policy_id,
        f"{prefix}_interval_lower": lower,
        f"{prefix}_interval_upper": upper,
        f"{prefix}_pooled_minus_replication_mean": evidence.pooled_minus_replication_mean,
        f"{prefix}_absolute_pooled_mean_difference": (evidence.absolute_pooled_mean_difference),
        f"{prefix}_relative_standard_error": evidence.relative_standard_error,
        f"{prefix}_relative_standard_error_denominator": (
            evidence.relative_standard_error_denominator
        ),
        f"{prefix}_tolerance_pooled_relative_component": (tolerance.pooled_relative_component),
        f"{prefix}_tolerance_gross_exposure_component": (tolerance.gross_exposure_component),
        f"{prefix}_tolerance_one_usd_floor_component": tolerance.one_usd_floor_component,
        f"{prefix}_nonfinite_fields": evidence.nonfinite_fields,
    }


def _validate_summary_rows(bundle: RiskArtifactBundle) -> None:
    result = bundle.model_result
    rows = bundle.risk_summary_rows
    if len(rows) != 3 or tuple(sorted(row.confidence_level for row in rows)) != (
        0.95,
        0.975,
        0.99,
    ):
        raise _error("RISK_ARTIFACT_RISK_GRID_INVALID", RISK_SUMMARY_SCHEMA_NAME)
    expected_analytical = result.evaluation_method is EvaluationMethod.ANALYTICAL
    scenario_method = not expected_analytical
    precision_method = result.evaluation_method is EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION
    diagnostics = cast(NormalMCDiagnosticsArtifact, bundle.normal_mc_diagnostics)
    precision_by_key = (
        {(row.statistic_kind, row.confidence_level): row for row in diagnostics.precision_evidence}
        if precision_method and bundle.normal_mc_diagnostics is not None
        else {}
    )
    expected_var_algorithm = (
        ANALYTICAL_DELTA_NORMAL_VAR_FORMULA_ID
        if expected_analytical
        else WEIGHTED_EMPIRICAL_INVERSE_CDF_ID
    )
    expected_es_algorithm = (
        ANALYTICAL_DELTA_NORMAL_ES_FORMULA_ID
        if expected_analytical
        else WEIGHTED_EXACT_TAIL_MASS_ES_ID
    )
    for row in rows:
        if (
            row.calculation_id != result.calculation_id
            or row.attempt_id != result.attempt_id
            or row.model_id != result.model_id
            or row.evaluation_method != result.evaluation_method.value
            or row.horizon != Horizon.ONE_US_SESSION.value
            or row.currency != "USD"
            or row.amount_unit != "USD_ABSOLUTE"
            or row.analytical is not expected_analytical
            or row.validation_only is not result.validation_only
            or row.model_result_status != result.model_result_status.value
            or row.fitted_model_id != result.fitted_model_id
            or row.requested_scenario_count != result.requested_scenario_count
            or row.observed_scenario_count != result.observed_scenario_count
            or row.portfolio_snapshot_id == ""
            or row.current_portfolio_value <= 0.0
            or row.gross_market_exposure < 0.0
        ):
            raise _error("RISK_ARTIFACT_LINEAGE_MISMATCH", RISK_SUMMARY_SCHEMA_NAME)
        _pattern(row.portfolio_snapshot_id, _SHA256_ID, field="portfolio_snapshot_id")
        for field_name in (
            "return_snapshot_id",
            "market_snapshot_id",
            "valuation_origin_id",
            "scenario_set_id",
            "valued_scenario_set_id",
        ):
            value = getattr(row, field_name)
            if value is not None:
                _pattern(value, _SHA256_ID, field=field_name)
        if (
            not row.var_available
            or not _all_present((row.var_algorithm_id, row.raw_var, row.public_var))
            or row.var_algorithm_id != expected_var_algorithm
        ):
            raise _error("RISK_ARTIFACT_VALUE_INVALID", "var")
        raw_var = cast(float, row.raw_var)
        public_var = cast(float, row.public_var)
        if public_var != max(0.0, raw_var):
            raise _error("RISK_ARTIFACT_VALUE_RECONCILIATION_FAILED", "public_var")
        var_boundary = (
            row.var_boundary_loss,
            row.var_boundary_group_weight,
            row.var_cumulative_mass_before,
            row.var_cumulative_mass_after,
        )
        weight_evidence = (
            row.weight_normalization_id,
            row.original_weight_total,
            row.weight_normalization_factor,
        )
        if scenario_method:
            if not _all_present(var_boundary) or not _all_present(weight_evidence):
                raise _error("RISK_ARTIFACT_VALUE_INVALID", "empirical_var_evidence")
            boundary_loss = cast(float, row.var_boundary_loss)
            boundary_group_weight = cast(float, row.var_boundary_group_weight)
            mass_before = cast(float, row.var_cumulative_mass_before)
            mass_after = cast(float, row.var_cumulative_mass_after)
            original_weight_total = cast(float, row.original_weight_total)
            normalization_factor = cast(float, row.weight_normalization_factor)
            mass_tolerance = _tau_mass(
                boundary_group_weight,
                mass_before,
                mass_after,
            )
            if (
                row.total_scenario_count
                != (
                    result.requested_scenario_count
                    if precision_method
                    else result.observed_scenario_count
                )
                or row.return_snapshot_id is None
                or row.market_snapshot_id is None
                or row.valuation_origin_id is None
                or row.scenario_set_id is None
                or row.valued_scenario_set_id is None
            ):
                raise _error("RISK_ARTIFACT_LINEAGE_MISMATCH", "scenario_lineage")
            if (
                boundary_loss != raw_var
                or boundary_group_weight <= 0.0
                or boundary_group_weight > 1.0 + mass_tolerance
                or mass_before < 0.0
                or mass_before >= row.confidence_level
                or mass_after < row.confidence_level
                or mass_after > 1.0 + mass_tolerance
                or mass_after <= mass_before
                or abs((mass_after - mass_before) - boundary_group_weight) > mass_tolerance
                or row.weight_normalization_id != EXPLICIT_WEIGHT_NORMALIZATION_ID
                or original_weight_total <= 0.0
                or abs(original_weight_total - 1.0) > 1e-12
                or normalization_factor <= 0.0
                or abs(original_weight_total * normalization_factor - 1.0)
                > _tau_mass(original_weight_total, normalization_factor)
            ):
                raise _error(
                    "RISK_ARTIFACT_VALUE_RECONCILIATION_FAILED",
                    "empirical_var_evidence",
                )
        elif (
            not _all_none(var_boundary + weight_evidence)
            or row.total_scenario_count is not None
            or row.scenario_set_id is not None
            or row.valued_scenario_set_id is not None
        ):
            raise _error("RISK_ARTIFACT_CAPABILITY_MISMATCH", "analytical_evidence")

        expected_es = row.confidence_level in {0.975, 0.99}
        if row.es_available is not expected_es:
            raise _error("RISK_ARTIFACT_RISK_GRID_INVALID", "es_available")
        es_values = (row.es_algorithm_id, row.raw_es, row.public_es)
        es_evidence = (
            row.es_consumed_tail_mass,
            row.es_effective_tail_count,
            row.es_boundary_loss,
            row.es_boundary_consumed_fraction,
        )
        if expected_es:
            if not _all_present(es_values) or row.es_algorithm_id != expected_es_algorithm:
                raise _error("RISK_ARTIFACT_VALUE_INVALID", "es")
            raw_es = cast(float, row.raw_es)
            public_es = cast(float, row.public_es)
            if public_es != max(0.0, raw_es):
                raise _error("RISK_ARTIFACT_VALUE_RECONCILIATION_FAILED", "public_es")
            tolerance = _tau_risk(raw_es, raw_var)
            if raw_es < raw_var - tolerance:
                raise _error("RISK_ARTIFACT_VALUE_RECONCILIATION_FAILED", "es_var")
            if scenario_method:
                if not _all_present(es_evidence):
                    raise _error("RISK_ARTIFACT_VALUE_INVALID", "empirical_es_evidence")
                alpha = 1.0 - row.confidence_level
                consumed_tail_mass = cast(float, row.es_consumed_tail_mass)
                effective_tail_count = cast(float, row.es_effective_tail_count)
                boundary_fraction = cast(float, row.es_boundary_consumed_fraction)
                total_count = cast(int, row.total_scenario_count)
                if (
                    consumed_tail_mass <= 0.0
                    or consumed_tail_mass > 1.0
                    or abs(consumed_tail_mass - alpha) > _tau_mass(consumed_tail_mass, alpha)
                    or effective_tail_count <= 0.0
                    or effective_tail_count > total_count + _tau_mass(effective_tail_count)
                    or boundary_fraction <= 0.0
                    or boundary_fraction > 1.0
                ):
                    raise _error(
                        "RISK_ARTIFACT_VALUE_RECONCILIATION_FAILED",
                        "empirical_es_evidence",
                    )
            if expected_analytical and not _all_none(es_evidence):
                raise _error("RISK_ARTIFACT_CAPABILITY_MISMATCH", "analytical_es_evidence")
        elif not _all_none(es_values + es_evidence):
            raise _error("RISK_ARTIFACT_RISK_GRID_INVALID", "es_fields")

        if precision_method:
            var_evidence = precision_by_key.get((PrecisionStatisticKind.VAR, row.confidence_level))
            es_evidence_row = precision_by_key.get(
                (PrecisionStatisticKind.ES, row.confidence_level)
            )
            if var_evidence is None or expected_es != (es_evidence_row is not None):
                raise _error("RISK_ARTIFACT_PRECISION_INVALID", "precision")
            expected_fields = _precision_field_values("var", var_evidence)
            expected_fields.update(
                _precision_field_values("es", es_evidence_row)
                if es_evidence_row is not None
                else {field_name: None for field_name in _precision_field_names("es")}
            )
            if any(getattr(row, name) != value for name, value in expected_fields.items()):
                raise _error("RISK_ARTIFACT_PRECISION_INVALID", "precision")
            if row.var_pooled_estimate != row.public_var or (
                expected_es and row.es_pooled_estimate != row.public_es
            ):
                raise _error("RISK_ARTIFACT_PRECISION_INVALID", "pooled_estimate")
        elif any(
            getattr(row, field_name) is not None
            for prefix in ("var", "es")
            for field_name in _precision_field_names(prefix)
        ):
            raise _error("RISK_ARTIFACT_CAPABILITY_MISMATCH", "precision")

        expected_var_contribution = result.var_contributions.state.value
        expected_es_contribution = (
            result.es_contributions.state.value
            if expected_es
            else ResultAvailability.NOT_APPLICABLE.value
        )
        if (
            row.var_contribution_availability != expected_var_contribution
            or row.es_contribution_availability != expected_es_contribution
            or row.tail_availability != result.empirical_tail.state.value
        ):
            raise _error("RISK_ARTIFACT_CAPABILITY_MISMATCH", "summary_availability")

    first = rows[0]
    invariant_names = (
        "current_portfolio_value",
        "gross_market_exposure",
        "net_market_exposure",
        "total_scenario_count",
        "return_snapshot_id",
        "portfolio_snapshot_id",
        "market_snapshot_id",
        "valuation_origin_id",
        "scenario_set_id",
        "valued_scenario_set_id",
    )
    if any(
        getattr(row, field_name) != getattr(first, field_name)
        for row in rows[1:]
        for field_name in invariant_names
    ):
        raise _error("RISK_ARTIFACT_LINEAGE_MISMATCH", "risk_summary_invariants")


def _summary_risk_map(bundle: RiskArtifactBundle) -> dict[tuple[float, str], float]:
    output: dict[tuple[float, str], float] = {}
    for row in bundle.risk_summary_rows:
        output[(row.confidence_level, "VAR")] = cast(float, row.raw_var)
        if row.es_available:
            output[(row.confidence_level, "ES")] = cast(float, row.raw_es)
    return output


def _validate_contribution_rows(bundle: RiskArtifactBundle) -> None:
    result = bundle.model_result
    rows = bundle.contribution_rows
    expected_present = result.evaluation_method in {
        EvaluationMethod.ANALYTICAL,
        EvaluationMethod.EMPIRICAL_HISTORICAL,
    }
    if bool(rows) is not expected_present:
        raise _error("RISK_ARTIFACT_CAPABILITY_MISMATCH", CONTRIBUTION_SCHEMA_NAME)
    if not rows:
        return
    summary = bundle.risk_summary_rows[0]
    risk_map = _summary_risk_map(bundle)
    expected_keys = (
        set(risk_map)
        if result.evaluation_method is EvaluationMethod.ANALYTICAL
        else {(0.975, "ES"), (0.99, "ES")}
    )
    allowed_dimensions = set(
        _closed_schema_values(CONTRIBUTION_SCHEMA_NAME, "aggregation_dimension")
    )
    allowed_measures = set(_closed_schema_values(CONTRIBUTION_SCHEMA_NAME, "risk_measure"))
    expected_method = (
        "ANALYTICAL_EULER"
        if result.evaluation_method is EvaluationMethod.ANALYTICAL
        else "SCENARIO_EXACT_TAIL_MASS"
    )
    expected_algorithm = (
        ANALYTICAL_EULER_DELTA_NORMAL_CONTRIBUTION_ID
        if result.evaluation_method is EvaluationMethod.ANALYTICAL
        else SCENARIO_ES_CONTRIBUTION_ALGORITHM_ID
    )
    grouped: dict[tuple[float, str], list[ContributionRow]] = {}
    for row in rows:
        if (
            row.calculation_id != result.calculation_id
            or row.attempt_id != result.attempt_id
            or row.model_id != result.model_id
            or row.evaluation_method != result.evaluation_method.value
            or row.fitted_model_id != result.fitted_model_id
            or row.portfolio_snapshot_id != summary.portfolio_snapshot_id
            or row.valuation_origin_id != summary.valuation_origin_id
        ):
            raise _error("RISK_ARTIFACT_LINEAGE_MISMATCH", CONTRIBUTION_SCHEMA_NAME)
        if (
            row.currency != "USD"
            or row.amount_unit != "USD_ABSOLUTE"
            or row.risk_measure not in allowed_measures
            or row.aggregation_dimension not in allowed_dimensions
            or row.raw_portfolio_risk != risk_map.get((row.confidence_level, row.risk_measure))
            or row.reconciliation_tolerance < 0.0
            or row.contribution_method != expected_method
            or row.contribution_algorithm_id != expected_algorithm
        ):
            raise _error("RISK_ARTIFACT_CONTRIBUTION_INVALID", "contribution")
        _pattern(row.portfolio_snapshot_id, _SHA256_ID, field="portfolio_snapshot_id")
        if row.valuation_origin_id is not None:
            _pattern(row.valuation_origin_id, _SHA256_ID, field="valuation_origin_id")
        if row.aggregation_dimension == "CASH" and (
            row.member_id != "USD_CASH"
            or row.group_id != "CASH"
            or row.signed_loss_contribution != 0.0
        ):
            raise _error("RISK_ARTIFACT_CONTRIBUTION_INVALID", "cash")
        if row.aggregation_dimension == "SECTOR" and row.member_id != row.group_id:
            raise _error("RISK_ARTIFACT_CONTRIBUTION_INVALID", "sector")
        grouped.setdefault((row.confidence_level, row.risk_measure), []).append(row)
    if set(grouped) != expected_keys:
        raise _error("RISK_ARTIFACT_RISK_GRID_INVALID", CONTRIBUTION_SCHEMA_NAME)
    for key, group in grouped.items():
        positions = [row for row in group if row.aggregation_dimension == "POSITION"]
        cash = [row for row in group if row.aggregation_dimension == "CASH"]
        sectors = [row for row in group if row.aggregation_dimension == "SECTOR"]
        represented_groups = {row.group_id for row in positions}
        if (
            not positions
            or len({row.member_id for row in positions}) != len(positions)
            or len(cash) != 1
            or len(sectors) != len(represented_groups)
            or {row.member_id for row in sectors} != represented_groups
        ):
            raise _error("RISK_ARTIFACT_CONTRIBUTION_INVALID", "aggregation_dimensions")
        raw = risk_map[key]
        position_total = math.fsum(row.signed_loss_contribution for row in positions + cash)
        sector_total = math.fsum(row.signed_loss_contribution for row in sectors)
        absolute_scale = math.fsum(abs(row.signed_loss_contribution) for row in positions)
        if abs(position_total - raw) > _tau_risk(position_total, raw, absolute_scale) or abs(
            sector_total - raw
        ) > _tau_risk(sector_total, raw, absolute_scale):
            raise _error("RISK_ARTIFACT_VALUE_RECONCILIATION_FAILED", "contribution_total")
        sector_by_group = {row.member_id: row for row in sectors}
        for group_id in sorted(represented_groups):
            position_rows = [row for row in positions if row.group_id == group_id]
            expected_sector = math.fsum(row.signed_loss_contribution for row in position_rows)
            group_scale = math.fsum(abs(row.signed_loss_contribution) for row in position_rows)
            sector = sector_by_group[group_id]
            if sector.group_id != group_id or abs(
                sector.signed_loss_contribution - expected_sector
            ) > _tau_risk(sector.signed_loss_contribution, expected_sector, group_scale):
                raise _error(
                    "RISK_ARTIFACT_VALUE_RECONCILIATION_FAILED",
                    "sector_contribution",
                )


def _validate_scenario_rows(bundle: RiskArtifactBundle) -> dict[str, ScenarioPnlRow]:
    result = bundle.model_result
    rows = bundle.scenario_pnl_rows
    scenario_method = result.evaluation_method is not EvaluationMethod.ANALYTICAL
    if bool(rows) is not scenario_method:
        raise _error("RISK_ARTIFACT_CAPABILITY_MISMATCH", SCENARIO_PNL_SCHEMA_NAME)
    if not rows:
        return {}
    expected_count = (
        result.requested_scenario_count
        if result.evaluation_method is EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION
        else result.observed_scenario_count
    )
    if len(rows) != expected_count:
        raise _error("RISK_ARTIFACT_SCENARIO_COUNT_INVALID", SCENARIO_PNL_SCHEMA_NAME)
    summary = bundle.risk_summary_rows[0]
    by_id: dict[str, ScenarioPnlRow] = {}
    for row in rows:
        if (
            row.calculation_id != result.calculation_id
            or row.attempt_id != result.attempt_id
            or row.model_id != result.model_id
            or row.evaluation_method != result.evaluation_method.value
            or row.fitted_model_id != result.fitted_model_id
            or row.current_portfolio_value != summary.current_portfolio_value
            or row.portfolio_snapshot_id != summary.portfolio_snapshot_id
            or row.market_snapshot_id != summary.market_snapshot_id
            or row.valuation_origin_id != summary.valuation_origin_id
            or row.scenario_set_id != summary.scenario_set_id
            or row.valued_scenario_set_id != summary.valued_scenario_set_id
        ):
            raise _error("RISK_ARTIFACT_LINEAGE_MISMATCH", SCENARIO_PNL_SCHEMA_NAME)
        if (
            row.currency != "USD"
            or row.amount_unit != "USD_ABSOLUTE"
            or row.scenario_weight <= 0.0
            or row.current_portfolio_value <= 0.0
            or row.scenario_portfolio_value < 0.0
            or row.loss != -row.signed_portfolio_pnl
        ):
            raise _error("RISK_ARTIFACT_SCENARIO_INVALID", "scenario")
        for field_name in (
            "portfolio_snapshot_id",
            "market_snapshot_id",
            "valuation_origin_id",
            "scenario_set_id",
            "valued_scenario_set_id",
            "scenario_vector_id",
            "scenario_valuation_id",
        ):
            _pattern(getattr(row, field_name), _SHA256_ID, field=field_name)
        tolerance = (
            256.0
            * sys.float_info.epsilon
            * max(
                1.0,
                abs(row.scenario_portfolio_value),
                abs(row.current_portfolio_value),
                abs(row.signed_portfolio_pnl),
            )
        )
        if (
            abs(
                (row.scenario_portfolio_value - row.current_portfolio_value)
                - row.signed_portfolio_pnl
            )
            > tolerance
        ):
            raise _error("RISK_ARTIFACT_VALUE_RECONCILIATION_FAILED", "scenario_pnl")
        if result.evaluation_method is EvaluationMethod.EMPIRICAL_HISTORICAL:
            if row.source_date is None or row.scenario_id != (
                f"historical/date-{row.source_date.isoformat()}"
            ):
                raise _error("RISK_ARTIFACT_SCENARIO_INVALID", "historical_source_date")
        elif row.source_date is not None:
            raise _error("RISK_ARTIFACT_SCENARIO_INVALID", "normal_mc_source_date")
        by_id[row.scenario_id] = row
    expected_weight = 1.0 / len(rows)
    if (
        any(row.scenario_weight != expected_weight for row in rows)
        or abs(math.fsum(row.scenario_weight for row in rows) - 1.0) > 1e-12
    ):
        raise _error("RISK_ARTIFACT_WEIGHT_INVALID", "scenario_weight")
    invariant_names = (
        "current_portfolio_value",
        "portfolio_snapshot_id",
        "market_snapshot_id",
        "valuation_origin_id",
        "scenario_set_id",
        "valued_scenario_set_id",
    )
    first = rows[0]
    if any(
        getattr(row, name) != getattr(first, name) for row in rows[1:] for name in invariant_names
    ):
        raise _error("RISK_ARTIFACT_LINEAGE_MISMATCH", "scenario_invariants")
    return by_id


def _validate_tail_rows(
    bundle: RiskArtifactBundle,
    scenarios: Mapping[str, ScenarioPnlRow],
) -> None:
    result = bundle.model_result
    tails = bundle.tail_scenario_rows
    positions = bundle.tail_scenario_position_rows
    scenario_method = result.evaluation_method is not EvaluationMethod.ANALYTICAL
    if bool(tails) is not scenario_method or bool(positions) is not scenario_method:
        raise _error("RISK_ARTIFACT_CAPABILITY_MISMATCH", "tail_tables")
    if not tails:
        return
    grouped: dict[tuple[float, str], list[TailScenarioRow]] = {}
    for row in tails:
        scenario = scenarios.get(row.scenario_id)
        if (
            scenario is None
            or row.calculation_id != result.calculation_id
            or row.attempt_id != result.attempt_id
            or row.model_id != result.model_id
            or row.evaluation_method != result.evaluation_method.value
            or row.source_date != scenario.source_date
            or row.loss != scenario.loss
            or row.signed_portfolio_pnl != scenario.signed_portfolio_pnl
            or row.original_scenario_weight != scenario.scenario_weight
            or row.es_consumed_weight <= 0.0
            or row.es_consumed_weight > row.original_scenario_weight
            or row.es_consumed_fraction <= 0.0
            or row.es_consumed_fraction > 1.0
            or row.selection_reason
            != (
                "FULL_TAIL_MASS"
                if row.es_consumed_fraction == 1.0
                else "PROPORTIONAL_BOUNDARY_MASS"
            )
            or row.scenario_set_id != scenario.scenario_set_id
            or row.valued_scenario_set_id != scenario.valued_scenario_set_id
            or row.scenario_vector_id != scenario.scenario_vector_id
            or row.scenario_valuation_id != scenario.scenario_valuation_id
        ):
            raise _error("RISK_ARTIFACT_TAIL_INVALID", "tail_scenario")
        tolerance = (
            256.0
            * sys.float_info.epsilon
            * max(
                1.0,
                abs(row.es_consumed_weight),
                abs(row.original_scenario_weight),
            )
        )
        if (
            abs(row.es_consumed_weight / row.original_scenario_weight - row.es_consumed_fraction)
            > tolerance
        ):
            raise _error("RISK_ARTIFACT_VALUE_RECONCILIATION_FAILED", "tail_fraction")
        grouped.setdefault((row.confidence_level, row.tail_set_id), []).append(row)
    if {confidence for confidence, _ in grouped} != {0.975, 0.99} or any(
        len({tail_set for level, tail_set in grouped if level == confidence}) != 1
        for confidence in (0.975, 0.99)
    ):
        raise _error("RISK_ARTIFACT_RISK_GRID_INVALID", TAIL_SCENARIO_SCHEMA_NAME)
    for (confidence, _tail_set), rows in grouped.items():
        expected_order = sorted(rows, key=lambda row: (-row.loss, row.scenario_id))
        if [row.tail_rank for row in expected_order] != list(range(1, len(rows) + 1)):
            raise _error("RISK_ARTIFACT_ORDER_INVALID", "tail_rank")
        alpha = 1.0 - confidence
        tolerance = 128.0 * sys.float_info.epsilon * max(1.0, alpha)
        if abs(math.fsum(row.es_consumed_weight for row in rows) - alpha) > tolerance:
            raise _error("RISK_ARTIFACT_VALUE_RECONCILIATION_FAILED", "tail_mass")
        raw_es = _summary_risk_map(bundle).get((confidence, "ES"))
        if raw_es is None:
            raise _error("RISK_ARTIFACT_RISK_GRID_INVALID", "tail_summary")
        tail_es = math.fsum(row.loss * row.es_consumed_weight for row in rows) / alpha
        risk_tolerance = 256.0 * sys.float_info.epsilon * max(1.0, abs(raw_es), abs(tail_es))
        if abs(tail_es - raw_es) > risk_tolerance:
            raise _error("RISK_ARTIFACT_VALUE_RECONCILIATION_FAILED", "tail_raw_es")

    positions_by_parent: dict[tuple[float, str, str], list[TailScenarioPositionRow]] = {}
    for position_row in positions:
        parent_key = (
            position_row.confidence_level,
            position_row.tail_set_id,
            position_row.scenario_id,
        )
        parent = next(
            (
                tail
                for tail in tails
                if (tail.confidence_level, tail.tail_set_id, tail.scenario_id) == parent_key
            ),
            None,
        )
        if (
            parent is None
            or position_row.calculation_id != result.calculation_id
            or position_row.attempt_id != result.attempt_id
            or position_row.model_id != result.model_id
            or position_row.evaluation_method != result.evaluation_method.value
            or position_row.component_type not in {"POSITION", "CASH"}
            or (
                position_row.component_type == "CASH"
                and (
                    position_row.component_id != "USD_CASH"
                    or position_row.loss != 0.0
                    or position_row.signed_pnl != 0.0
                )
            )
            or position_row.loss != -position_row.signed_pnl
            or position_row.source_date != parent.source_date
            or position_row.original_scenario_weight != parent.original_scenario_weight
            or position_row.es_consumed_weight != parent.es_consumed_weight
            or position_row.es_consumed_fraction != parent.es_consumed_fraction
            or position_row.scenario_set_id != parent.scenario_set_id
            or position_row.valued_scenario_set_id != parent.valued_scenario_set_id
            or position_row.scenario_valuation_id != parent.scenario_valuation_id
        ):
            raise _error("RISK_ARTIFACT_TAIL_INVALID", "tail_scenario_position")
        positions_by_parent.setdefault(parent_key, []).append(position_row)
    if set(positions_by_parent) != {
        (row.confidence_level, row.tail_set_id, row.scenario_id) for row in tails
    }:
        raise _error("RISK_ARTIFACT_TAIL_INVALID", "tail_position_parent")
    for parent_key, child_rows in positions_by_parent.items():
        parent = next(
            row
            for row in tails
            if (row.confidence_level, row.tail_set_id, row.scenario_id) == parent_key
        )
        if len([row for row in child_rows if row.component_type == "CASH"]) != 1 or not any(
            row.component_type == "POSITION" for row in child_rows
        ):
            raise _error("RISK_ARTIFACT_TAIL_INVALID", "tail_position_components")
        pnl_total = math.fsum(row.signed_pnl for row in child_rows)
        loss_total = math.fsum(row.loss for row in child_rows)
        absolute_scale = math.fsum(abs(row.loss) for row in child_rows)
        tolerance = (
            256.0
            * sys.float_info.epsilon
            * max(
                1.0,
                abs(parent.loss),
                abs(loss_total),
                absolute_scale,
            )
        )
        if (
            abs(pnl_total - parent.signed_portfolio_pnl) > tolerance
            or abs(loss_total - parent.loss) > tolerance
        ):
            raise _error("RISK_ARTIFACT_VALUE_RECONCILIATION_FAILED", "tail_position_total")


def _validate_bundle(bundle: RiskArtifactBundle) -> None:
    if type(bundle.model_result) is not ModelResultArtifact:
        raise _error("RISK_ARTIFACT_MODEL_RESULT_INVALID", "model_result")
    normal_mc_method = (
        bundle.model_result.evaluation_method is EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION
    )
    if normal_mc_method:
        if type(bundle.normal_mc_diagnostics) is not NormalMCDiagnosticsArtifact:
            raise _error("RISK_ARTIFACT_DIAGNOSTICS_MISSING", "normal_mc_diagnostics")
        diagnostics = bundle.normal_mc_diagnostics
        _validate_normal_mc_diagnostics(diagnostics)
        if (
            diagnostics.calculation_id != bundle.model_result.calculation_id
            or diagnostics.attempt_id != bundle.model_result.attempt_id
            or diagnostics.model_id != bundle.model_result.model_id
            or diagnostics.fitted_model_id != bundle.model_result.fitted_model_id
            or diagnostics.total_scenario_count != bundle.model_result.requested_scenario_count
            or not bundle.risk_summary_rows
            or diagnostics.gross_market_exposure
            != bundle.risk_summary_rows[0].gross_market_exposure
            or diagnostics.scenario_set_id != bundle.risk_summary_rows[0].scenario_set_id
            or diagnostics.valued_scenario_set_id
            != bundle.risk_summary_rows[0].valued_scenario_set_id
        ):
            raise _error("RISK_ARTIFACT_LINEAGE_MISMATCH", "normal_mc_diagnostics")
    elif bundle.normal_mc_diagnostics is not None:
        raise _error("RISK_ARTIFACT_CAPABILITY_MISMATCH", "normal_mc_diagnostics")
    for name in (
        "risk_summary_rows",
        "contribution_rows",
        "scenario_pnl_rows",
        "tail_scenario_rows",
        "tail_scenario_position_rows",
    ):
        if type(getattr(bundle, name)) is not tuple:
            raise _error("RISK_ARTIFACT_ROW_INVALID", name)
    _validate_model_result(bundle.model_result)
    _validate_rows(
        cast(tuple[object, ...], bundle.risk_summary_rows),
        row_type=RiskSummaryRow,
        schema_name=RISK_SUMMARY_SCHEMA_NAME,
    )
    _validate_rows(
        cast(tuple[object, ...], bundle.contribution_rows),
        row_type=ContributionRow,
        schema_name=CONTRIBUTION_SCHEMA_NAME,
    )
    _validate_rows(
        cast(tuple[object, ...], bundle.scenario_pnl_rows),
        row_type=ScenarioPnlRow,
        schema_name=SCENARIO_PNL_SCHEMA_NAME,
    )
    _validate_rows(
        cast(tuple[object, ...], bundle.tail_scenario_rows),
        row_type=TailScenarioRow,
        schema_name=TAIL_SCENARIO_SCHEMA_NAME,
    )
    _validate_rows(
        cast(tuple[object, ...], bundle.tail_scenario_position_rows),
        row_type=TailScenarioPositionRow,
        schema_name=TAIL_SCENARIO_POSITION_SCHEMA_NAME,
    )
    _validate_summary_rows(bundle)
    _validate_contribution_rows(bundle)
    scenarios = _validate_scenario_rows(bundle)
    if normal_mc_method:
        diagnostics = cast(NormalMCDiagnosticsArtifact, bundle.normal_mc_diagnostics)
        expected_scenario_ids = {
            f"rep-{replication_index:04d}/scenario-{scenario_index:08d}"
            for replication_index, count in enumerate(
                diagnostics.weight_evidence.replication_scenario_counts
            )
            for scenario_index in range(count)
        }
        if set(scenarios) != expected_scenario_ids:
            raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "scenario_allocation")
    _validate_tail_rows(bundle, scenarios)


def _serialize_table(
    *,
    schema_name: str,
    rows: tuple[object, ...],
    slug: str,
    model_id: str,
    evaluation_method: EvaluationMethod,
    calculation_id: str,
    attempt_id: str,
) -> dict[str, bytes]:
    if not rows:
        return {}
    ordered = tuple(sorted(rows, key=lambda row: _primary_key(row, schema_name=schema_name)))
    schema = _arrow_schema(
        schema_name,
        calculation_id=calculation_id,
        attempt_id=attempt_id,
    )
    output: dict[str, bytes] = {}
    directory = _table_directory(slug, model_id, evaluation_method, schema_name)
    for part_index, offset in enumerate(range(0, len(ordered), PARQUET_MAX_PART_ROWS)):
        part = ordered[offset : offset + PARQUET_MAX_PART_ROWS]
        mappings = [_row_mapping(row, schema_name=schema_name) for row in part]
        try:
            table = pa.Table.from_pylist(mappings, schema=schema)
            sink = pa.BufferOutputStream()
            pq.write_table(
                table,
                sink,
                version=PARQUET_FORMAT_VERSION,
                data_page_version=PARQUET_DATA_PAGE_VERSION,
                compression=PARQUET_COMPRESSION,
                compression_level=PARQUET_COMPRESSION_LEVEL,
                row_group_size=PARQUET_MAX_ROW_GROUP_ROWS,
                use_dictionary=False,
                write_statistics=True,
            )
            content = sink.getvalue().to_pybytes()
        except (pa.ArrowException, TypeError, ValueError, OverflowError):
            raise _error("RISK_ARTIFACT_PARQUET_WRITE_FAILED", schema_name) from None
        output[f"{directory}/part-{part_index:05d}.parquet"] = content
    return output


def _bundle_artifacts(bundle: RiskArtifactBundle) -> tuple[dict[str, bytes], set[str]]:
    result = bundle.model_result
    artifacts = {
        _model_result_path(
            result.registered_model_slug,
            result.model_id,
            result.evaluation_method,
        ): canonical_json_bytes(result.canonical_payload())
    }
    catalog = {MODEL_RESULT_SCHEMA_NAME, RISK_SUMMARY_SCHEMA_NAME}
    if bundle.normal_mc_diagnostics is not None:
        diagnostics = bundle.normal_mc_diagnostics
        artifacts[
            _diagnostics_path(
                result.registered_model_slug,
                result.model_id,
                result.evaluation_method,
            )
        ] = canonical_json_bytes(diagnostics.canonical_payload())
        catalog.add(DIAGNOSTICS_SCHEMA_NAME)
    table_rows: tuple[tuple[str, tuple[object, ...]], ...] = (
        (RISK_SUMMARY_SCHEMA_NAME, cast(tuple[object, ...], bundle.risk_summary_rows)),
        (CONTRIBUTION_SCHEMA_NAME, cast(tuple[object, ...], bundle.contribution_rows)),
        (SCENARIO_PNL_SCHEMA_NAME, cast(tuple[object, ...], bundle.scenario_pnl_rows)),
        (TAIL_SCENARIO_SCHEMA_NAME, cast(tuple[object, ...], bundle.tail_scenario_rows)),
        (
            TAIL_SCENARIO_POSITION_SCHEMA_NAME,
            cast(tuple[object, ...], bundle.tail_scenario_position_rows),
        ),
    )
    for schema_name, rows in table_rows:
        encoded = _serialize_table(
            schema_name=schema_name,
            rows=rows,
            slug=result.registered_model_slug,
            model_id=result.model_id,
            evaluation_method=result.evaluation_method,
            calculation_id=result.calculation_id,
            attempt_id=result.attempt_id,
        )
        if encoded:
            catalog.add(schema_name)
            artifacts.update(encoded)
    return artifacts, catalog


def build_risk_sealed_package(
    *,
    calculation: object,
    attempt: object,
    result_envelope: object,
    bundles: object,
) -> SealedPackage:
    """Validate, explicitly encode, and assemble M3 results into the M1 seal."""

    if (
        type(calculation) is not CalculationIdentity
        or type(attempt) is not AttemptRecord
        or type(result_envelope) is not FinancialResultEnvelope
        or type(bundles) is not tuple
        or not bundles
        or any(type(bundle) is not RiskArtifactBundle for bundle in bundles)
    ):
        raise _error("RISK_ARTIFACT_PACKAGE_INPUT_INVALID", "inputs")
    if not result_envelope.has_public_financial_result:
        raise _error("RISK_ARTIFACT_RESULT_UNAVAILABLE", "attempt_status")
    checked = cast(tuple[RiskArtifactBundle, ...], bundles)
    keys = {
        (bundle.model_result.model_id, bundle.model_result.evaluation_method) for bundle in checked
    }
    if len(keys) != len(checked):
        raise _error("RISK_ARTIFACT_MODEL_RESULT_DUPLICATE", "bundles")
    if any(
        bundle.model_result.calculation_id != calculation.calculation_id
        or bundle.model_result.attempt_id != attempt.attempt_id
        for bundle in checked
    ):
        raise _error("RISK_ARTIFACT_LINEAGE_MISMATCH", "package")
    artifacts: dict[str, bytes] = {}
    catalog: set[str] = set()
    for bundle in checked:
        _validate_bundle(bundle)
        bundle_artifacts, bundle_catalog = _bundle_artifacts(bundle)
        if set(artifacts).intersection(bundle_artifacts):
            raise _error("RISK_ARTIFACT_PATH_DUPLICATE", "artifacts")
        artifacts.update(bundle_artifacts)
        catalog.update(bundle_catalog)
    try:
        package = build_sealed_package(
            calculation,
            attempt,
            result_envelope,
            artifacts,
            {name: RISK_ARTIFACT_SCHEMA_VERSION for name in catalog},
        )
    except PersistenceContractError as exc:
        raise RiskArtifactError(exc.code, field=exc.field) from None
    validate_risk_artifact_package(package)
    return package


def _availability_from_payload(value: object) -> CapabilityArtifactAvailability:
    if type(value) is not dict:
        raise _error("RISK_ARTIFACT_MODEL_RESULT_INVALID", "capability")
    payload = cast(dict[str, object], value)
    expected = {
        "artifact_paths",
        "diagnostic_reference",
        "error_code",
        "reason_code",
        "request_reference",
        "state",
    }
    if set(payload) != expected or type(payload["artifact_paths"]) is not list:
        raise _error("RISK_ARTIFACT_MODEL_RESULT_INVALID", "capability")
    try:
        state = ResultAvailability(cast(str, payload["state"]))
    except (TypeError, ValueError):
        raise _error("RISK_ARTIFACT_MODEL_RESULT_INVALID", "capability.state") from None
    return CapabilityArtifactAvailability(
        state=state,
        artifact_paths=tuple(cast(list[object], payload["artifact_paths"])),
        reason_code=payload["reason_code"],
        request_reference=payload["request_reference"],
        error_code=payload["error_code"],
        diagnostic_reference=payload["diagnostic_reference"],
    )


def _model_result_from_bytes(content: bytes) -> ModelResultArtifact:
    try:
        payload = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise _error("RISK_ARTIFACT_MODEL_RESULT_INVALID", "model_result_json") from None
    if type(payload) is not dict or canonical_json_bytes(payload) != content:
        raise _error("RISK_ARTIFACT_MODEL_RESULT_INVALID", "model_result_json")
    source = _compatible_schema_source(MODEL_RESULT_SCHEMA_NAME)
    _validate_compatible_json_payload(
        payload,
        schema_name=MODEL_RESULT_SCHEMA_NAME,
        source=source,
    )
    required = source.get("required")
    properties = source.get("properties")
    if (
        type(required) is not list
        or type(properties) is not dict
        or not set(cast(list[str], required)).issubset(payload)
        or not set(payload).issubset(properties)
    ):
        raise _error("RISK_ARTIFACT_MODEL_RESULT_INVALID", "model_result_fields")
    typed = cast(dict[str, object], payload)
    if (
        typed.get("schema_name") != MODEL_RESULT_SCHEMA_NAME
        or typed.get("schema_version") != _artifact_schema_version(MODEL_RESULT_SCHEMA_NAME)
        or type(typed.get("capabilities")) is not dict
    ):
        raise _error("RISK_ARTIFACT_MODEL_RESULT_INVALID", "model_result_schema")
    capabilities = cast(dict[str, object], typed["capabilities"])
    capability_names = {
        "empirical_tail",
        "es_contributions",
        "monte_carlo_precision",
        "random_stream",
        "risk_summary",
        "scenario_pnl",
        "var_contributions",
    }
    if set(capabilities) != capability_names:
        raise _error("RISK_ARTIFACT_MODEL_RESULT_INVALID", "capabilities")
    try:
        result = ModelResultArtifact(
            calculation_id=cast(str, typed["calculation_id"]),
            attempt_id=cast(str, typed["attempt_id"]),
            model_family=ModelFamily(cast(str, typed["model_family"])),
            registered_model_slug=cast(str, typed["registered_model_slug"]),
            model_id=cast(str, typed["model_id"]),
            fitted_model_id=cast(str, typed["fitted_model_id"]),
            evaluation_method=EvaluationMethod(cast(str, typed["evaluation_method"])),
            horizon=Horizon(cast(str, typed["horizon"])),
            model_result_status=ModelResultStatus(cast(str, typed["model_result_status"])),
            validation_only=cast(bool, typed["validation_only"]),
            requested_scenario_count=cast(int | None, typed["requested_scenario_count"]),
            observed_scenario_count=cast(int | None, typed["observed_scenario_count"]),
            risk_summary=_availability_from_payload(capabilities["risk_summary"]),
            scenario_pnl=_availability_from_payload(capabilities["scenario_pnl"]),
            empirical_tail=_availability_from_payload(capabilities["empirical_tail"]),
            var_contributions=_availability_from_payload(capabilities["var_contributions"]),
            es_contributions=_availability_from_payload(capabilities["es_contributions"]),
            random_stream=_availability_from_payload(capabilities["random_stream"]),
            monte_carlo_precision=_availability_from_payload(capabilities["monte_carlo_precision"]),
        )
    except (TypeError, ValueError):
        raise _error("RISK_ARTIFACT_MODEL_RESULT_INVALID", "model_result_values") from None
    _validate_model_result(result)
    return result


def _closed_mapping(value: object, keys: set[str], *, field: str) -> dict[str, object]:
    if type(value) is not dict or set(value) != keys:
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", field)
    return cast(dict[str, object], value)


def _semantic_key_from_payload(value: object) -> SemanticStreamKey:
    payload = _closed_mapping(
        value,
        {
            "calculation_schema_version",
            "child_calculation_id",
            "evaluation_method",
            "forecast_session",
            "model_family",
            "purpose",
            "replication_index",
            "stream_schema_version",
            "target_session",
        },
        field="semantic_key",
    )
    try:
        return SemanticStreamKey(
            calculation_schema_version=payload["calculation_schema_version"],
            child_calculation_id=payload["child_calculation_id"],
            evaluation_method=EvaluationMethod(cast(str, payload["evaluation_method"])),
            forecast_session=date.fromisoformat(cast(str, payload["forecast_session"])),
            model_family=ModelFamily(cast(str, payload["model_family"])),
            purpose=StreamPurpose(cast(str, payload["purpose"])),
            replication_index=payload["replication_index"],
            stream_schema_version=payload["stream_schema_version"],
            target_session=date.fromisoformat(cast(str, payload["target_session"])),
        )
    except (TypeError, ValueError):
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "semantic_key") from None


def _tuple_from_json(value: object, *, field: str) -> tuple[object, ...]:
    if type(value) is not list:
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", field)
    return tuple(cast(list[object], value))


def _stream_from_payload(value: object) -> SemanticStreamEvidence:
    payload = _closed_mapping(
        value,
        {
            "bit_generator_algorithm_id",
            "bit_generator_identity",
            "digest_words",
            "draw_order_algorithm_id",
            "generator_algorithm_id",
            "generator_identity",
            "normal_transform_algorithm_id",
            "numpy_version",
            "replication_id",
            "replication_index",
            "replication_scenario_count",
            "root_seed",
            "scenario_id_range",
            "scenario_index_range",
            "seed_sequence_identity",
            "seed_sequence_version",
            "semantic_key",
            "semantic_key_canonical_json",
            "semantic_key_sha256",
            "spawn_key",
            "stream_derivation_algorithm_id",
        },
        field="stream_evidence",
    )
    try:
        return SemanticStreamEvidence(
            root_seed=cast(int, payload["root_seed"]),
            semantic_key=_semantic_key_from_payload(payload["semantic_key"]),
            semantic_key_canonical_json=cast(str, payload["semantic_key_canonical_json"]),
            semantic_key_sha256=cast(str, payload["semantic_key_sha256"]),
            digest_words=cast(
                tuple[int, int, int, int, int, int, int, int],
                _tuple_from_json(payload["digest_words"], field="digest_words"),
            ),
            spawn_key=cast(
                tuple[int, int, int, int, int, int, int, int, int],
                _tuple_from_json(payload["spawn_key"], field="spawn_key"),
            ),
            numpy_version=cast(str, payload["numpy_version"]),
            seed_sequence_identity=cast(str, payload["seed_sequence_identity"]),
            seed_sequence_version=cast(str, payload["seed_sequence_version"]),
            generator_identity=cast(str, payload["generator_identity"]),
            bit_generator_identity=cast(str, payload["bit_generator_identity"]),
            generator_algorithm_id=cast(str, payload["generator_algorithm_id"]),
            bit_generator_algorithm_id=cast(
                str,
                payload["bit_generator_algorithm_id"],
            ),
            stream_derivation_algorithm_id=cast(
                str,
                payload["stream_derivation_algorithm_id"],
            ),
            normal_transform_algorithm_id=cast(
                str,
                payload["normal_transform_algorithm_id"],
            ),
            draw_order_algorithm_id=cast(str, payload["draw_order_algorithm_id"]),
            replication_index=cast(int, payload["replication_index"]),
            replication_id=cast(str, payload["replication_id"]),
            replication_scenario_count=cast(int, payload["replication_scenario_count"]),
            scenario_index_range=cast(
                tuple[int, int],
                _tuple_from_json(payload["scenario_index_range"], field="scenario_index_range"),
            ),
            scenario_id_range=cast(
                tuple[str, str],
                _tuple_from_json(payload["scenario_id_range"], field="scenario_id_range"),
            ),
        )
    except (TypeError, ValueError):
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "stream_evidence") from None


def _replication_evidence_from_payload(
    value: object,
) -> NormalMCReplicationGenerationEvidence:
    payload = _closed_mapping(
        value,
        {"replication_index", "scenario_id_range", "stream"},
        field="stream_evidence",
    )
    return NormalMCReplicationGenerationEvidence(
        replication_index=cast(int, payload["replication_index"]),
        scenario_id_range=cast(
            tuple[str, str],
            _tuple_from_json(payload["scenario_id_range"], field="scenario_id_range"),
        ),
        stream=_stream_from_payload(payload["stream"]),
    )


def _weight_evidence_from_payload(value: object) -> NormalMCWeightEvidence:
    payload = _closed_mapping(
        value,
        {
            "pooled_weight",
            "pooled_weight_total",
            "replication_count",
            "replication_scenario_counts",
            "replication_weight_totals",
            "replication_weights",
            "scenario_id_ranges",
            "total_scenario_count",
        },
        field="weight_evidence",
    )
    raw_ranges = _tuple_from_json(payload["scenario_id_ranges"], field="scenario_id_ranges")
    ranges = tuple(
        cast(
            tuple[str, str],
            _tuple_from_json(row, field="scenario_id_ranges"),
        )
        for row in raw_ranges
    )
    return NormalMCWeightEvidence(
        total_scenario_count=cast(int, payload["total_scenario_count"]),
        replication_count=cast(int, payload["replication_count"]),
        replication_scenario_counts=cast(
            tuple[int, ...],
            _tuple_from_json(
                payload["replication_scenario_counts"],
                field="replication_scenario_counts",
            ),
        ),
        pooled_weight=cast(float, payload["pooled_weight"]),
        replication_weights=cast(
            tuple[float, ...],
            _tuple_from_json(payload["replication_weights"], field="replication_weights"),
        ),
        pooled_weight_total=cast(float, payload["pooled_weight_total"]),
        replication_weight_totals=cast(
            tuple[float, ...],
            _tuple_from_json(
                payload["replication_weight_totals"],
                field="replication_weight_totals",
            ),
        ),
        scenario_id_ranges=ranges,
    )


def _tolerance_from_payload(value: object) -> PrecisionToleranceEvidence | None:
    if value is None:
        return None
    payload = _closed_mapping(
        value,
        {
            "final_tolerance",
            "gross_exposure_component",
            "one_usd_floor_component",
            "pooled_relative_component",
        },
        field="precision_tolerance",
    )
    return PrecisionToleranceEvidence(
        pooled_relative_component=cast(float, payload["pooled_relative_component"]),
        gross_exposure_component=cast(float, payload["gross_exposure_component"]),
        one_usd_floor_component=cast(float, payload["one_usd_floor_component"]),
        final_tolerance=cast(float, payload["final_tolerance"]),
    )


def _optional_tuple(value: object, *, field: str) -> tuple[object, ...] | None:
    return None if value is None else _tuple_from_json(value, field=field)


def _precision_from_payload(value: object) -> ReplicatedPrecisionResult:
    payload = _closed_mapping(
        value,
        {
            "absolute_pooled_mean_difference",
            "algorithm_id",
            "confidence_interval",
            "confidence_level",
            "expected_tail_counts",
            "full_sample_standard_error",
            "interval_half_width",
            "maximum_requested_confidence",
            "minimum_required_expected_tail_count",
            "nonfinite_fields",
            "pooled_estimate",
            "pooled_minus_replication_mean",
            "precision_status",
            "relative_standard_error",
            "relative_standard_error_denominator",
            "replication_count",
            "replication_estimates",
            "replication_mean",
            "replication_scenario_counts",
            "sample_standard_deviation",
            "statistic_kind",
            "student_t_critical",
            "student_t_critical_policy_id",
            "tolerance",
        },
        field="precision_evidence",
    )
    try:
        return ReplicatedPrecisionResult(
            algorithm_id=cast(str, payload["algorithm_id"]),
            statistic_kind=PrecisionStatisticKind(cast(str, payload["statistic_kind"])),
            confidence_level=cast(float, payload["confidence_level"]),
            replication_count=cast(int, payload["replication_count"]),
            replication_scenario_counts=cast(
                tuple[int, ...],
                _tuple_from_json(
                    payload["replication_scenario_counts"],
                    field="replication_scenario_counts",
                ),
            ),
            expected_tail_counts=cast(
                tuple[float, ...],
                _tuple_from_json(payload["expected_tail_counts"], field="expected_tail_counts"),
            ),
            maximum_requested_confidence=cast(float, payload["maximum_requested_confidence"]),
            minimum_required_expected_tail_count=cast(
                float,
                payload["minimum_required_expected_tail_count"],
            ),
            pooled_estimate=cast(float | None, payload["pooled_estimate"]),
            replication_estimates=cast(
                tuple[float, ...] | None,
                _optional_tuple(payload["replication_estimates"], field="replication_estimates"),
            ),
            replication_mean=cast(float | None, payload["replication_mean"]),
            sample_standard_deviation=cast(
                float | None,
                payload["sample_standard_deviation"],
            ),
            full_sample_standard_error=cast(
                float | None,
                payload["full_sample_standard_error"],
            ),
            student_t_critical=cast(float, payload["student_t_critical"]),
            student_t_critical_policy_id=cast(
                str,
                payload["student_t_critical_policy_id"],
            ),
            interval_half_width=cast(float | None, payload["interval_half_width"]),
            confidence_interval=cast(
                tuple[float, float] | None,
                _optional_tuple(payload["confidence_interval"], field="confidence_interval"),
            ),
            pooled_minus_replication_mean=cast(
                float | None,
                payload["pooled_minus_replication_mean"],
            ),
            absolute_pooled_mean_difference=cast(
                float | None,
                payload["absolute_pooled_mean_difference"],
            ),
            relative_standard_error=cast(float | None, payload["relative_standard_error"]),
            relative_standard_error_denominator=cast(
                float | None,
                payload["relative_standard_error_denominator"],
            ),
            tolerance=_tolerance_from_payload(payload["tolerance"]),
            precision_status=PrecisionStatus(cast(str, payload["precision_status"])),
            nonfinite_fields=cast(
                tuple[str, ...],
                _tuple_from_json(payload["nonfinite_fields"], field="nonfinite_fields"),
            ),
        )
    except (TypeError, ValueError):
        raise _error("RISK_ARTIFACT_PRECISION_INVALID", "precision_evidence") from None


def _diagnostics_from_bytes(content: bytes) -> NormalMCDiagnosticsArtifact:
    try:
        payload = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "diagnostics_json") from None
    source = _compatible_schema_source(DIAGNOSTICS_SCHEMA_NAME)
    _validate_compatible_json_payload(
        payload,
        schema_name=DIAGNOSTICS_SCHEMA_NAME,
        source=source,
    )
    required = source.get("required")
    properties = source.get("properties")
    if (
        type(payload) is not dict
        or canonical_json_bytes(payload) != content
        or type(required) is not list
        or type(properties) is not dict
        or not set(cast(list[str], required)).issubset(payload)
        or not set(payload).issubset(properties)
    ):
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "diagnostics_fields")
    typed = cast(dict[str, object], payload)
    if (
        typed.get("schema_name") != DIAGNOSTICS_SCHEMA_NAME
        or typed.get("schema_version") != _artifact_schema_version(DIAGNOSTICS_SCHEMA_NAME)
        or type(typed.get("stream_evidence")) is not list
        or type(typed.get("precision_evidence")) is not list
    ):
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "diagnostics_schema")
    try:
        artifact = NormalMCDiagnosticsArtifact(
            calculation_id=cast(str, typed["calculation_id"]),
            attempt_id=cast(str, typed["attempt_id"]),
            model_id=cast(str, typed["model_id"]),
            fitted_model_id=cast(str, typed["fitted_model_id"]),
            evaluation_method=EvaluationMethod(cast(str, typed["evaluation_method"])),
            scenario_profile=ScenarioProfile(cast(str, typed["scenario_profile"])),
            total_scenario_count=cast(int, typed["total_scenario_count"]),
            gross_market_exposure=cast(float, typed["gross_market_exposure"]),
            stream_plan_id=cast(str, typed["stream_plan_id"]),
            stream_plan_canonical_json=cast(str, typed["stream_plan_canonical_json"]),
            scenario_set_id=cast(str, typed["scenario_set_id"]),
            valued_scenario_set_id=cast(str, typed["valued_scenario_set_id"]),
            stream_evidence=tuple(
                _replication_evidence_from_payload(row)
                for row in cast(list[object], typed["stream_evidence"])
            ),
            weight_evidence=_weight_evidence_from_payload(typed["weight_evidence"]),
            precision_evidence=tuple(
                _precision_from_payload(row)
                for row in cast(list[object], typed["precision_evidence"])
            ),
        )
    except (TypeError, ValueError):
        raise _error("RISK_ARTIFACT_DIAGNOSTICS_INVALID", "diagnostics_values") from None
    _validate_normal_mc_diagnostics(artifact)
    return artifact


def _validate_normal_mc_diagnostics_projection(
    payload: Mapping[str, object],
    *,
    calculation_id: str,
    attempt_id: str,
    model_id: str,
    fitted_model_id: str,
) -> NormalMCDiagnosticsArtifact:
    """Validate the exact v1 nested normal-MC evidence carried by a v2 envelope."""

    projected = {
        "attempt_id": attempt_id,
        "calculation_id": calculation_id,
        "evaluation_method": EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION.value,
        "fitted_model_id": fitted_model_id,
        "gross_market_exposure": payload.get("gross_market_exposure"),
        "model_id": model_id,
        "precision_evidence": payload.get("precision_evidence"),
        "scenario_profile": payload.get("scenario_profile"),
        "scenario_set_id": payload.get("scenario_set_id"),
        "schema_name": DIAGNOSTICS_SCHEMA_NAME,
        "schema_version": RISK_ARTIFACT_SCHEMA_VERSION,
        "stream_evidence": payload.get("stream_evidence"),
        "stream_plan_canonical_json": payload.get("stream_plan_canonical_json"),
        "stream_plan_id": payload.get("stream_plan_id"),
        "total_scenario_count": payload.get("total_scenario_count"),
        "valued_scenario_set_id": payload.get("valued_scenario_set_id"),
        "weight_evidence": payload.get("weight_evidence"),
    }
    return _diagnostics_from_bytes(canonical_json_bytes(projected))


def _read_table(
    *,
    files: Mapping[str, bytes],
    schema_name: str,
    directory: str,
    calculation_id: str,
    attempt_id: str,
    row_type: type[object],
) -> tuple[object, ...]:
    prefix = f"{directory}/"
    paths = sorted(path for path in files if path.startswith(prefix))
    if not paths:
        return ()
    expected_schema = _arrow_schema(
        schema_name,
        calculation_id=calculation_id,
        attempt_id=attempt_id,
    )
    rows: list[object] = []
    for index, path in enumerate(paths):
        name = PurePosixPath(path).name
        match = _PART_NAME.fullmatch(name)
        if (
            match is None
            or int(match.group(1)) != index
            or PurePosixPath(path).parent.as_posix() != directory
        ):
            raise _error("RISK_ARTIFACT_PART_ORDER_INVALID", schema_name)
        try:
            source = pa.BufferReader(files[path])
            parquet = pq.ParquetFile(source)
            if not parquet.schema_arrow.equals(expected_schema, check_metadata=True):
                raise _error("RISK_ARTIFACT_SCHEMA_MISMATCH", schema_name)
            if parquet.metadata.format_version != PARQUET_FORMAT_VERSION or any(
                parquet.metadata.row_group(group_index).column(column_index).compression
                != PARQUET_COMPRESSION.upper()
                for group_index in range(parquet.metadata.num_row_groups)
                for column_index in range(parquet.metadata.num_columns)
            ):
                raise _error("RISK_ARTIFACT_PARQUET_POLICY_MISMATCH", schema_name)
            if parquet.metadata.num_rows <= 0 or parquet.metadata.num_rows > PARQUET_MAX_PART_ROWS:
                raise _error("RISK_ARTIFACT_ROW_COUNT_INVALID", schema_name)
            if any(
                parquet.metadata.row_group(group_index).num_rows > PARQUET_MAX_ROW_GROUP_ROWS
                for group_index in range(parquet.metadata.num_row_groups)
            ):
                raise _error("RISK_ARTIFACT_ROW_GROUP_INVALID", schema_name)
            table = parquet.read()
            if not table.schema.equals(expected_schema, check_metadata=True):
                raise _error("RISK_ARTIFACT_SCHEMA_MISMATCH", schema_name)
            mappings = table.to_pylist()
        except RiskArtifactError:
            raise
        except (pa.ArrowException, OSError, TypeError, ValueError):
            raise _error("RISK_ARTIFACT_PARQUET_READ_FAILED", schema_name) from None
        contract_fields, _ = _table_contract(schema_name)
        list_fields = {
            field_name
            for field_name, type_name, _nullable in contract_fields
            if type_name.endswith("_LIST")
        }
        for mapping in mappings:
            normalized = {
                key: tuple(value) if key in list_fields and value is not None else value
                for key, value in mapping.items()
            }
            try:
                rows.append(row_type(**normalized))
            except (TypeError, ValueError):
                raise _error("RISK_ARTIFACT_ROW_INVALID", schema_name) from None
    checked = tuple(rows)
    _validate_rows(checked, row_type=row_type, schema_name=schema_name)
    keys = [_primary_key(row, schema_name=schema_name) for row in checked]
    if keys != sorted(keys):
        raise _error("RISK_ARTIFACT_ORDER_INVALID", schema_name)
    return checked


def validate_risk_artifact_package(package: object) -> ValidatedRiskArtifactPackage:
    """Validate base seal/checksums and every M3 schema, key, value, and capability."""

    try:
        checked_package = validate_sealed_package(package)
    except PersistenceContractError as exc:
        raise RiskArtifactError(exc.code, field=exc.field) from None
    if not checked_package.result_envelope.has_public_financial_result:
        raise _error("RISK_ARTIFACT_RESULT_UNAVAILABLE", "attempt_status")
    files = {artifact.relative_path: artifact.content for artifact in checked_package.files}
    result_paths = sorted(
        path
        for path in files
        if path.startswith("models/") and path.endswith("/model-result.v1.json")
    )
    if not result_paths:
        raise _error("RISK_ARTIFACT_MODEL_RESULT_MISSING", "model_result")
    bundles: list[RiskArtifactBundle] = []
    consumed_paths: set[str] = set(result_paths)
    used_schemas = {MODEL_RESULT_SCHEMA_NAME}
    for result_path in result_paths:
        result = _model_result_from_bytes(files[result_path])
        if (
            result.calculation_id != checked_package.calculation_id
            or result.attempt_id != checked_package.attempt_id
        ):
            raise _error("RISK_ARTIFACT_LINEAGE_MISMATCH", "package")
        expected_path = _model_result_path(
            result.registered_model_slug,
            result.model_id,
            result.evaluation_method,
        )
        if result_path != expected_path:
            raise _error("RISK_ARTIFACT_PATH_MISMATCH", "model_result")
        diagnostics_path = _diagnostics_path(
            result.registered_model_slug,
            result.model_id,
            result.evaluation_method,
        )
        diagnostics: NormalMCDiagnosticsArtifact | None = None
        if result.evaluation_method is EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION:
            diagnostics_content = files.get(diagnostics_path)
            if diagnostics_content is None:
                raise _error("RISK_ARTIFACT_DIAGNOSTICS_MISSING", "normal_mc_diagnostics")
            diagnostics = _diagnostics_from_bytes(diagnostics_content)
            consumed_paths.add(diagnostics_path)
            used_schemas.add(DIAGNOSTICS_SCHEMA_NAME)
        elif diagnostics_path in files:
            raise _error("RISK_ARTIFACT_CAPABILITY_MISMATCH", "normal_mc_diagnostics")
        table_specs: tuple[tuple[str, type[object]], ...] = (
            (RISK_SUMMARY_SCHEMA_NAME, RiskSummaryRow),
            (CONTRIBUTION_SCHEMA_NAME, ContributionRow),
            (SCENARIO_PNL_SCHEMA_NAME, ScenarioPnlRow),
            (TAIL_SCENARIO_SCHEMA_NAME, TailScenarioRow),
            (TAIL_SCENARIO_POSITION_SCHEMA_NAME, TailScenarioPositionRow),
        )
        decoded: dict[str, tuple[object, ...]] = {}
        for schema_name, row_type in table_specs:
            directory = _table_directory(
                result.registered_model_slug,
                result.model_id,
                result.evaluation_method,
                schema_name,
            )
            table_rows = _read_table(
                files=files,
                schema_name=schema_name,
                directory=directory,
                calculation_id=result.calculation_id,
                attempt_id=result.attempt_id,
                row_type=row_type,
            )
            decoded[schema_name] = table_rows
            part_paths = {path for path in files if path.startswith(f"{directory}/")}
            consumed_paths.update(part_paths)
            if table_rows:
                used_schemas.add(schema_name)
        bundles.append(
            RiskArtifactBundle(
                model_result=result,
                normal_mc_diagnostics=diagnostics,
                risk_summary_rows=cast(
                    tuple[RiskSummaryRow, ...],
                    decoded[RISK_SUMMARY_SCHEMA_NAME],
                ),
                contribution_rows=cast(
                    tuple[ContributionRow, ...],
                    decoded[CONTRIBUTION_SCHEMA_NAME],
                ),
                scenario_pnl_rows=cast(
                    tuple[ScenarioPnlRow, ...],
                    decoded[SCENARIO_PNL_SCHEMA_NAME],
                ),
                tail_scenario_rows=cast(
                    tuple[TailScenarioRow, ...],
                    decoded[TAIL_SCENARIO_SCHEMA_NAME],
                ),
                tail_scenario_position_rows=cast(
                    tuple[TailScenarioPositionRow, ...],
                    decoded[TAIL_SCENARIO_POSITION_SCHEMA_NAME],
                ),
            )
        )
    unexpected_model_paths = {
        path for path in files if path.startswith("models/") and path not in consumed_paths
    }
    if unexpected_model_paths:
        raise _error("RISK_ARTIFACT_PATH_INVALID", "unexpected_model_artifact")
    if dict(checked_package.schema_catalog) != {
        name: _artifact_schema_version(name) for name in used_schemas
    }:
        raise _error("RISK_ARTIFACT_SCHEMA_CATALOG_MISMATCH", "schema_catalog")
    keys = {(row.model_result.model_id, row.model_result.evaluation_method) for row in bundles}
    if len(keys) != len(bundles):
        raise _error("RISK_ARTIFACT_MODEL_RESULT_DUPLICATE", "model_result")
    return ValidatedRiskArtifactPackage(
        package=checked_package,
        bundles=tuple(bundles),
    )


def validate_risk_artifact_package_compatible(
    package: object,
    compatibility_evidence: object,
) -> ValidatedRiskArtifactPackage:
    """Validate one original v1-generation package under dispatcher-bound versions."""

    from equity_risk_engine.release.compatibility import (
        CompatibilityDispatchEvidence,
        CompatibilityRoute,
        ReleaseCompatibilityError,
    )

    if type(compatibility_evidence) is not CompatibilityDispatchEvidence:
        raise _error("COMPATIBILITY_EVIDENCE_INVALID", "compatibility_evidence")
    try:
        versions = compatibility_evidence.require_package(
            package,
            route=CompatibilityRoute.RISK_V1,
        )
    except ReleaseCompatibilityError as exc:
        raise _error(exc.code, exc.field) from None
    token = _COMPATIBLE_SCHEMA_VERSIONS.set(versions)
    schema_token = _COMPATIBLE_WRITER_SCHEMAS.set(compatibility_evidence.writer_schema_bytes)
    try:
        return validate_risk_artifact_package(package)
    finally:
        _COMPATIBLE_WRITER_SCHEMAS.reset(schema_token)
        _COMPATIBLE_SCHEMA_VERSIONS.reset(token)


__all__ = [
    "CONTRIBUTION_SCHEMA_NAME",
    "DIAGNOSTICS_SCHEMA_NAME",
    "MODEL_RESULT_SCHEMA_NAME",
    "PARQUET_COMPRESSION",
    "PARQUET_COMPRESSION_LEVEL",
    "PARQUET_DATA_PAGE_VERSION",
    "PARQUET_FORMAT_VERSION",
    "PARQUET_MAX_PART_ROWS",
    "PARQUET_MAX_ROW_GROUP_ROWS",
    "RISK_ARTIFACT_SCHEMA_VERSION",
    "RISK_SUMMARY_SCHEMA_NAME",
    "SCENARIO_PNL_SCHEMA_NAME",
    "TAIL_SCENARIO_POSITION_SCHEMA_NAME",
    "TAIL_SCENARIO_SCHEMA_NAME",
    "CapabilityArtifactAvailability",
    "ContributionRow",
    "ModelResultArtifact",
    "NormalMCDiagnosticsArtifact",
    "RiskArtifactBundle",
    "RiskArtifactError",
    "RiskSummaryRow",
    "ScenarioPnlRow",
    "TailScenarioPositionRow",
    "TailScenarioRow",
    "ValidatedRiskArtifactPackage",
    "build_model_result_artifact",
    "build_normal_mc_diagnostics_artifact",
    "build_risk_sealed_package",
    "validate_risk_artifact_package",
    "validate_risk_artifact_package_compatible",
]
