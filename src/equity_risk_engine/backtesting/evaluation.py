"""Immutable D141/D149 evaluation results, snapshots, and terminal evidence.

Statistical calculations remain in :mod:`one_session` and :mod:`overlap`.  This module
owns their closed typed projection, validates exact row/aggregate relationships, and
commits the resulting logical digests; persistence only serializes and compares it.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Final, cast

from equity_risk_engine.backtesting.contracts import (
    ONE_SESSION_CONFIDENCE_LEVELS,
    TEN_SESSION_CONFIDENCE_LEVELS,
    BacktestRiskMeasure,
    BacktestRowState,
    EvaluationDisposition,
    EvaluationStatus,
    ExactSealedPackageReference,
    ForecastIdentity,
    ForecastRiskCellIdentity,
    ForecastStatus,
    ObservationIdentity,
    RealizationIdentity,
    RealizationStatus,
)
from equity_risk_engine.backtesting.one_session import (
    CONDITIONAL_PERMUTATION_POLICY_ID,
    FINITE_BERNOULLI_POLICY_ID,
    ROLLING_WINDOWS,
    STATIONARY_BOOTSTRAP_POLICY_ID,
    BootstrapEstimate,
    CalibrationEvidenceInterpretation,
    ExpectedTargetSession,
    MonteCarloScreen,
    OneSessionEvidenceClass,
    OneSessionRowMetrics,
    OneSessionSeries,
    OneSessionSummary,
    PairedScoreComparison,
    PairedScorePlan,
    RegimeView,
    RollingView,
    SpyRegimeAssignment,
    VolatilityRegime,
    apply_holm_family,
    build_rolling_views,
    classify_one_session_evidence,
    compare_paired_scores,
    interpret_calibration_evidence,
    stationary_block_lengths,
    summarize_one_session,
    summarize_regimes,
)
from equity_risk_engine.backtesting.overlap import (
    MIN_INFERENTIAL_SEGMENT_LENGTH,
    MIN_TEN_SESSION_INFERENCE_ORIGINS,
    OVERLAP_POLICY_ID,
    BootstrapSide,
    TenSessionEvidenceTier,
    TenSessionModelScores,
    TenSessionOriginVector,
    TenSessionPairedScoreComparison,
    TenSessionPairedScorePlan,
    TenSessionSegmentation,
    apply_ten_session_holm_family,
    build_ten_session_cohorts,
    classify_ten_session_evidence,
    compare_ten_session_paired_scores,
    partition_ten_session_segments,
)
from equity_risk_engine.backtesting.protocol import (
    BacktestProtocolGraph,
)
from equity_risk_engine.backtesting.streams import (
    FINITE_LR_REPLICATION_LADDER,
    SCORE_REPLICATION_LADDER,
    BacktestStreamPurpose,
)
from equity_risk_engine.domain.calculation import CalculationIdentity, RunType
from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.domain.market_time import to_utc_instant
from equity_risk_engine.domain.vocabulary import (
    AttemptStatus,
    FailureCode,
    FindingCode,
    ResultAvailability,
)

EVALUATION_RECONCILIATION_POLICY_ID: Final = "D141_EXACT_EVALUATION_RECONCILIATION_V1"
TERMINAL_EVIDENCE_POLICY_ID: Final = "D141_TERMINAL_EVIDENCE_V1"
BACKTEST_EVIDENCE_NO_COMMON_OBSERVATIONS: Final = FailureCode(
    "BACKTEST_EVIDENCE_NO_COMMON_OBSERVATIONS"
)

_SHA256_ID: Final = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_SUCCESS_ATTEMPTS: Final = {
    AttemptStatus.COMPLETED,
    AttemptStatus.COMPLETED_WITH_WARNINGS,
}
_DAILY_RISK_SOURCE_ATTEMPTS: Final = _SUCCESS_ATTEMPTS | {AttemptStatus.PARTIAL}


class BacktestEvaluationError(ValueError):
    """Stable fail-closed evaluation/evidence boundary error."""

    __slots__ = ("code", "field")

    def __init__(self, code: str | FailureCode, *, field: str) -> None:
        self.code = code if type(code) is FailureCode else FailureCode(cast(str, code))
        self.field = field
        super().__init__(f"{self.code}: invalid {field}")


def _error(code: str | FailureCode, field: str) -> BacktestEvaluationError:
    return BacktestEvaluationError(code, field=field)


def _instant(value: object, *, field: str) -> datetime:
    try:
        return to_utc_instant(value)
    except ValueError:
        raise _error("BACKTEST_EVALUATION_INSTANT_INVALID", field) from None


def _sha256_id(value: object, *, field: str) -> str:
    if type(value) is not str or _SHA256_ID.fullmatch(value) is None:
        raise _error("BACKTEST_EVALUATION_CONTENT_ID_INVALID", field)
    return value


def _digests(value: object) -> tuple[tuple[str, str], ...]:
    if not isinstance(value, Mapping) or not value:
        raise _error("BACKTEST_EVALUATION_TABLE_DIGEST_INVALID", "table_digests")
    rows: list[tuple[str, str]] = []
    for name, digest in cast(Mapping[object, object], value).items():
        if type(name) is not str or not name:
            raise _error("BACKTEST_EVALUATION_TABLE_DIGEST_INVALID", "table_name")
        rows.append((name, _sha256_id(digest, field="table_digest")))
    if len({name for name, _ in rows}) != len(rows):
        raise _error("BACKTEST_EVALUATION_TABLE_DIGEST_INVALID", "table_digests")
    return tuple(sorted(rows))


def _require_schema(
    reference: ExactSealedPackageReference,
    schema_name: str,
) -> None:
    if (schema_name, "2.0") not in reference.schema_catalog:
        raise _error("BACKTEST_PACKAGE_REFERENCE_INVALID", "schema_catalog")


class EvaluationResultTableName(StrEnum):
    OBSERVATION = "observation"
    SUMMARY = "summary"
    ROLLING = "rolling"
    REGIME = "regime"
    SCORE_COMPARISON = "score-comparison"
    BOOTSTRAP_EVIDENCE = "bootstrap-evidence"
    COHORT = "cohort"
    FAILURE_COUNT = "failure-count"


class AggregateEvidenceSourceKind(StrEnum):
    """Closed production-output sources accepted by the read-side projector."""

    ONE_SESSION_SUMMARY_COVERAGE_DIAGNOSTICS = "ONE_SESSION_SUMMARY_COVERAGE_DIAGNOSTICS"
    ONE_SESSION_PRIMARY_MONTE_CARLO_SCREEN = "ONE_SESSION_PRIMARY_MONTE_CARLO_SCREEN"
    ONE_SESSION_SCORE_SUMMARY = "ONE_SESSION_SCORE_SUMMARY"
    ONE_SESSION_SEVERITY_SUMMARY = "ONE_SESSION_SEVERITY_SUMMARY"
    ROLLING_VIEW_NO_COMPLETE_WINDOW = "ROLLING_VIEW_NO_COMPLETE_WINDOW"
    ROLLING_WINDOW_RESULT = "ROLLING_WINDOW_RESULT"
    REGIME_CELL_SUMMARY = "REGIME_CELL_SUMMARY"
    LOCKED_COMPARISON_INAPPLICABILITY = "LOCKED_COMPARISON_INAPPLICABILITY"
    ONE_SESSION_PAIRED_SCORE_COMPARISON = "ONE_SESSION_PAIRED_SCORE_COMPARISON"
    TEN_SESSION_PAIRED_SCORE_COMPARISON = "TEN_SESSION_PAIRED_SCORE_COMPARISON"
    MONTE_CARLO_SCREEN = "MONTE_CARLO_SCREEN"
    STATIONARY_BOOTSTRAP_ESTIMATE = "STATIONARY_BOOTSTRAP_ESTIMATE"
    TEN_SESSION_ADAPTIVE_BOOTSTRAP_EVIDENCE = "TEN_SESSION_ADAPTIVE_BOOTSTRAP_EVIDENCE"
    TEN_SESSION_COHORT_MODEL_SENSITIVITY = "TEN_SESSION_COHORT_MODEL_SENSITIVITY"
    OBSERVATION_FAILURE_REASON_REDUCTION = "OBSERVATION_FAILURE_REASON_REDUCTION"


@dataclass(frozen=True, slots=True)
class _FrozenCanonicalMapping(Mapping[str, object]):
    """Deeply immutable mapping node for one detached canonical JSON graph."""

    _entries: tuple[tuple[str, object], ...]

    def __getitem__(self, key: str) -> object:
        for candidate, value in self._entries:
            if candidate == key:
                return value
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return (key for key, _ in self._entries)

    def __len__(self) -> int:
        return len(self._entries)


def _freeze_canonical_json(value: object) -> object:
    if isinstance(value, Mapping):
        return _FrozenCanonicalMapping(
            tuple(
                (key, _freeze_canonical_json(item))
                for key, item in sorted(cast(Mapping[str, object], value).items())
            )
        )
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_canonical_json(item) for item in value)
    return value


def _thaw_canonical_json(value: object) -> object:
    if isinstance(value, _FrozenCanonicalMapping):
        return {key: _thaw_canonical_json(item) for key, item in value._entries}
    if isinstance(value, tuple):
        return [_thaw_canonical_json(item) for item in value]
    return value


@dataclass(frozen=True, slots=True)
class TenSessionObservationMetrics:
    """One typed 10D model-row output, independent of paired-inference eligibility."""

    protocol_calculation_id: str
    expected_schedule_index: int
    target_session: date
    confidence_level: float
    realized_loss: float
    scores: TenSessionModelScores

    def __post_init__(self) -> None:
        if (
            type(self.protocol_calculation_id) is not str
            or _SHA256_ID.fullmatch(self.protocol_calculation_id) is None
            or type(self.expected_schedule_index) is not int
            or self.expected_schedule_index < 0
            or type(self.target_session) is not date
            or type(self.confidence_level) is not float
            or self.confidence_level not in TEN_SESSION_CONFIDENCE_LEVELS
            or type(self.realized_loss) is not float
            or not math.isfinite(self.realized_loss)
            or type(self.scores) is not TenSessionModelScores
        ):
            raise _error("BACKTEST_TEN_SESSION_OBSERVATION_INVALID", "typed_output")


_RESULT_AGGREGATE_PREFIX: Final = (
    "protocol_calculation_id",
    "horizon_sessions",
    "model_id",
    "evaluation_method",
    "confidence_level",
    "metric_id",
    "slice_type",
    "slice_id",
)
_RESULT_AGGREGATE_VALUES: Final = (
    "availability",
    "reason_code",
    "estimate",
    "observation_count",
    "interval_lower",
    "interval_upper",
    "standard_error",
    "p_value",
    "adjusted_p_value",
    "classification",
)
_RESULT_TABLE_FIELDS: Final[Mapping[EvaluationResultTableName, tuple[str, ...]]] = {
    EvaluationResultTableName.OBSERVATION: (
        "protocol_calculation_id",
        "horizon_sessions",
        "expected_schedule_index",
        "target_session",
        "model_id",
        "evaluation_method",
        "confidence_level",
        "forecast_status",
        "realization_status",
        "evaluation_disposition",
        "reason_codes",
        "forecast_calculation_id",
        "forecast_attempt_id",
        "realization_calculation_id",
        "realization_attempt_id",
        "raw_var",
        "public_var",
        "raw_es",
        "public_es",
        "scoring_pnl",
        "realized_loss",
        "predictive_mass_above",
        "predictive_mass_at",
        "predictive_boundary_weight",
        "boundary_uniform",
        "boundary_stream_manifest_id",
        "model_exception",
        "inclusive_exception",
        "public_limit_breach",
        "coverage_exception",
        "excess_loss",
        "loss_to_var_ratio",
        "quantile_score",
        "fz0_score",
        "boundary_tail_weight",
        "z2_term",
    ),
    EvaluationResultTableName.SUMMARY: (
        *_RESULT_AGGREGATE_PREFIX,
        *_RESULT_AGGREGATE_VALUES,
    ),
    EvaluationResultTableName.ROLLING: (
        *_RESULT_AGGREGATE_PREFIX,
        "window_size",
        "window_start_session",
        "window_end_session",
        *_RESULT_AGGREGATE_VALUES,
    ),
    EvaluationResultTableName.REGIME: (
        *_RESULT_AGGREGATE_PREFIX,
        "regime",
        "regime_definition_id",
        *_RESULT_AGGREGATE_VALUES,
    ),
    EvaluationResultTableName.SCORE_COMPARISON: (
        *_RESULT_AGGREGATE_PREFIX,
        "candidate_model_id",
        "candidate_evaluation_method",
        "challenger_model_id",
        "challenger_evaluation_method",
        "score_id",
        "multiplicity_policy_id",
        *_RESULT_AGGREGATE_VALUES,
    ),
    EvaluationResultTableName.BOOTSTRAP_EVIDENCE: (
        *_RESULT_AGGREGATE_PREFIX,
        "stream_manifest_id",
        "stream_purpose",
        "requested_replication_count",
        "used_replication_count",
        "exceedance_count",
        "block_length",
        "segment_count",
        "segment_manifest_id",
        "complete_origin_count",
        "inferential_origin_count",
        "short_segment_count",
        "short_segment_lengths",
        "effective_block_lengths",
        "cap_reason_codes",
        "distribution_checksum",
        "stopping_reason",
        *_RESULT_AGGREGATE_VALUES,
    ),
    EvaluationResultTableName.COHORT: (
        *_RESULT_AGGREGATE_PREFIX,
        "cohort_index",
        "scheduled_origin_count",
        "complete_origin_count",
        "gap_count",
        "gap_run_count",
        "gap_run_lengths",
        "longest_contiguous_segment",
        "evidence_tier",
        "tier_cap_reason_code",
        *_RESULT_AGGREGATE_VALUES,
    ),
    EvaluationResultTableName.FAILURE_COUNT: (
        *_RESULT_AGGREGATE_PREFIX,
        "failure_reason_code",
        "failure_count",
    ),
}
_RESULT_TABLE_PRIMARY_KEYS: Final[Mapping[EvaluationResultTableName, tuple[str, ...]]] = {
    EvaluationResultTableName.OBSERVATION: (
        "protocol_calculation_id",
        "horizon_sessions",
        "expected_schedule_index",
        "model_id",
        "evaluation_method",
        "confidence_level",
    ),
    EvaluationResultTableName.SUMMARY: _RESULT_AGGREGATE_PREFIX,
    EvaluationResultTableName.ROLLING: (
        *_RESULT_AGGREGATE_PREFIX,
        "window_size",
        "window_end_session",
    ),
    EvaluationResultTableName.REGIME: (*_RESULT_AGGREGATE_PREFIX, "regime"),
    EvaluationResultTableName.SCORE_COMPARISON: (
        *_RESULT_AGGREGATE_PREFIX,
        "candidate_model_id",
        "candidate_evaluation_method",
        "challenger_model_id",
        "challenger_evaluation_method",
        "score_id",
    ),
    EvaluationResultTableName.BOOTSTRAP_EVIDENCE: (
        *_RESULT_AGGREGATE_PREFIX,
        "stream_manifest_id",
    ),
    EvaluationResultTableName.COHORT: (*_RESULT_AGGREGATE_PREFIX, "cohort_index"),
    EvaluationResultTableName.FAILURE_COUNT: (
        *_RESULT_AGGREGATE_PREFIX,
        "failure_reason_code",
    ),
}

_RESULT_FACTORY_TOKEN: Final = object()
AGGREGATE_CALCULATION_EVIDENCE_POLICY_ID: Final = "D149_TYPED_AGGREGATE_CALCULATION_EVIDENCE_V1"


def _result_value(value: object, *, field: str) -> object:
    if value is None or type(value) in {bool, int}:
        return value
    if type(value) is float:
        if not math.isfinite(value):
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", field)
        return 0.0 if value == 0.0 else value
    if type(value) is str:
        if not value or "\x00" in value:
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", field)
        return value
    if type(value) is datetime:
        return _instant(value, field=field)
    if type(value) is date:
        return value
    if type(value) is tuple:
        return tuple(_result_value(item, field=field) for item in cast(tuple[object, ...], value))
    raise _error("BACKTEST_EVALUATION_RESULT_INVALID", field)


@dataclass(frozen=True, slots=True, init=False)
class EvaluationResultRow:
    """One closed, immutable pure-domain output row."""

    table_name: EvaluationResultTableName
    values: tuple[tuple[str, object], ...]

    def __init__(self, table_name: object, values: object, *, _token: object = None) -> None:
        if _token is not _RESULT_FACTORY_TOKEN:
            raise _error("BACKTEST_EVALUATION_RESULT_FACTORY_REQUIRED", "result_row")
        if type(table_name) is not EvaluationResultTableName or not isinstance(values, Mapping):
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "result_row")
        typed_name = table_name
        fields = _RESULT_TABLE_FIELDS[typed_name]
        raw = cast(Mapping[object, object], values)
        if set(raw) != set(fields) or any(type(key) is not str for key in raw):
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", typed_name.value)
        checked = tuple((field, _result_value(raw[field], field=field)) for field in fields)
        for field, value in checked:
            if field.endswith("codes") and (
                type(value) is not tuple
                or any(type(code) is not str for code in value)
                or value != tuple(sorted(set(cast(tuple[str, ...], value))))
            ):
                raise _error("BACKTEST_EVALUATION_RESULT_INVALID", field)
        object.__setattr__(self, "table_name", typed_name)
        object.__setattr__(self, "values", checked)

    def as_mapping(self) -> dict[str, object]:
        return dict(self.values)

    def __getitem__(self, field: str) -> object:
        try:
            return dict(self.values)[field]
        except KeyError:
            raise KeyError(field) from None


@dataclass(frozen=True, slots=True, init=False)
class EvaluationResultTable:
    """One canonical pure-domain result table."""

    table_name: EvaluationResultTableName
    rows: tuple[EvaluationResultRow, ...]
    logical_digest: str

    def __init__(self, table_name: object, rows: object, *, _token: object = None) -> None:
        if _token is not _RESULT_FACTORY_TOKEN:
            raise _error("BACKTEST_EVALUATION_RESULT_FACTORY_REQUIRED", "result_table")
        if (
            type(table_name) is not EvaluationResultTableName
            or type(rows) is not tuple
            or not rows
            or any(type(row) is not EvaluationResultRow for row in rows)
        ):
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "result_table")
        typed_name = table_name
        typed_rows = cast(tuple[EvaluationResultRow, ...], rows)
        if any(row.table_name is not typed_name for row in typed_rows):
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", typed_name.value)
        primary_key = _RESULT_TABLE_PRIMARY_KEYS[typed_name]
        keys = tuple(tuple(row[field] for field in primary_key) for row in typed_rows)
        if len(keys) != len(set(keys)) or any(
            current <= previous for previous, current in zip(keys, keys[1:], strict=False)
        ):
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", f"{typed_name.value}_order")
        digest = canonical_sha256_id(
            {
                "primary_key": list(primary_key),
                "rows": [row.as_mapping() for row in typed_rows],
                "schema_name": typed_name.value,
                "schema_version": "2.0",
            }
        )
        object.__setattr__(self, "table_name", typed_name)
        object.__setattr__(self, "rows", typed_rows)
        object.__setattr__(self, "logical_digest", digest)


def _build_evaluation_result_table(
    table_name: EvaluationResultTableName,
    rows: Sequence[Mapping[str, object]],
) -> EvaluationResultTable:
    """Build one internal table after a named typed projection has produced its rows."""

    if type(table_name) is not EvaluationResultTableName or isinstance(
        rows, (str, bytes, bytearray, Mapping)
    ):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "result_table")
    typed_rows = tuple(
        EvaluationResultRow(table_name, row, _token=_RESULT_FACTORY_TOKEN) for row in rows
    )
    primary_key = _RESULT_TABLE_PRIMARY_KEYS[table_name]
    ordered = tuple(sorted(typed_rows, key=lambda row: tuple(row[field] for field in primary_key)))
    return EvaluationResultTable(table_name, ordered, _token=_RESULT_FACTORY_TOKEN)


def build_evaluation_observation_table(
    rows: Sequence[Mapping[str, object]],
) -> EvaluationResultTable:
    """Build only the observation table; aggregate mappings are never accepted here."""

    return _build_evaluation_result_table(EvaluationResultTableName.OBSERVATION, rows)


@dataclass(frozen=True, slots=True, init=False)
class BacktestEvaluationResult:
    """The sole typed owner of every evaluation observation/aggregate output."""

    tables: tuple[EvaluationResultTable, ...]
    table_digests: tuple[tuple[str, str], ...]
    output_logical_digest: str
    aggregate_calculation_evidence: tuple[tuple[str, object], ...]
    aggregate_calculation_evidence_digest: str

    def __init__(
        self,
        protocol: object,
        tables: object,
        aggregate_calculation_evidence: object,
        *,
        _token: object = None,
    ) -> None:
        if _token is not _RESULT_FACTORY_TOKEN:
            raise _error("BACKTEST_EVALUATION_RESULT_FACTORY_REQUIRED", "result")
        if (
            type(protocol) is not BacktestProtocolGraph
            or type(tables) is not tuple
            or any(type(table) is not EvaluationResultTable for table in tables)
            or not isinstance(aggregate_calculation_evidence, Mapping)
        ):
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "result")
        try:
            evidence_snapshot = cast(
                dict[str, object],
                json.loads(canonical_json_bytes(aggregate_calculation_evidence)),
            )
        except (TypeError, ValueError, json.JSONDecodeError):
            raise _error(
                "BACKTEST_AGGREGATE_EVIDENCE_INVALID",
                "aggregate_calculation_evidence",
            ) from None
        typed = cast(tuple[EvaluationResultTable, ...], tables)
        by_name = {table.table_name: table for table in typed}
        if len(by_name) != len(typed) or set(by_name) != set(EvaluationResultTableName):
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "result_tables")
        ordered = tuple(by_name[name] for name in EvaluationResultTableName)
        protocol_id = protocol.calculation.calculation_id
        if any(
            row["protocol_calculation_id"] != protocol_id for table in ordered for row in table.rows
        ):
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "protocol_calculation_id")
        _require_aggregate_evidence_inventory(
            protocol_calculation_id=protocol_id,
            candidate_registry=tuple(
                row.canonical_payload() for row in protocol.lock_spec.candidate_registry
            ),
            comparison_registry=tuple(
                row.canonical_payload() for row in protocol.lock_spec.comparison_registry
            ),
            multiplicity_policy_id=protocol.lock_spec.multiplicity_policy_id,
            regime_policy_id=protocol.lock_spec.regime_policy_id,
            schedule_rows=tuple(row.canonical_payload() for row in protocol.schedule_rows),
            observation_rows=tuple(
                row.as_mapping() for row in by_name[EvaluationResultTableName.OBSERVATION].rows
            ),
            evidence=evidence_snapshot,
        )
        _require_result_aggregate_tables(protocol, by_name)
        digests = tuple((table.table_name.value, table.logical_digest) for table in ordered)
        output_digest = canonical_sha256_id(
            {
                "aggregate_calculation_evidence_digest": canonical_sha256_id(evidence_snapshot),
                "result_policy_id": EVALUATION_RECONCILIATION_POLICY_ID,
                "table_digests": dict(digests),
            }
        )
        object.__setattr__(self, "tables", ordered)
        object.__setattr__(self, "table_digests", digests)
        object.__setattr__(self, "output_logical_digest", output_digest)
        frozen_evidence = _freeze_canonical_json(evidence_snapshot)
        if not isinstance(frozen_evidence, _FrozenCanonicalMapping):
            raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "aggregate_calculation_evidence")
        checked_evidence = frozen_evidence._entries
        object.__setattr__(self, "aggregate_calculation_evidence", checked_evidence)
        object.__setattr__(
            self,
            "aggregate_calculation_evidence_digest",
            canonical_sha256_id(dict(checked_evidence)),
        )

    def table(self, name: EvaluationResultTableName) -> EvaluationResultTable:
        for table in self.tables:
            if table.table_name is name:
                return table
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", name.value)

    def calculation_evidence_payload(self) -> dict[str, object]:
        thawed = _thaw_canonical_json(_FrozenCanonicalMapping(self.aggregate_calculation_evidence))
        if type(thawed) is not dict:
            raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "aggregate_calculation_evidence")
        return cast(dict[str, object], thawed)


_AGGREGATE_EVIDENCE_FAMILIES: Final = tuple(
    name.value
    for name in EvaluationResultTableName
    if name is not EvaluationResultTableName.OBSERVATION
)

_AGGREGATE_SOURCE_FAMILY: Final[Mapping[AggregateEvidenceSourceKind, EvaluationResultTableName]] = {
    AggregateEvidenceSourceKind.ONE_SESSION_SUMMARY_COVERAGE_DIAGNOSTICS: (
        EvaluationResultTableName.SUMMARY
    ),
    AggregateEvidenceSourceKind.ONE_SESSION_PRIMARY_MONTE_CARLO_SCREEN: (
        EvaluationResultTableName.SUMMARY
    ),
    AggregateEvidenceSourceKind.ONE_SESSION_SCORE_SUMMARY: EvaluationResultTableName.SUMMARY,
    AggregateEvidenceSourceKind.ONE_SESSION_SEVERITY_SUMMARY: (EvaluationResultTableName.SUMMARY),
    AggregateEvidenceSourceKind.ROLLING_VIEW_NO_COMPLETE_WINDOW: (
        EvaluationResultTableName.ROLLING
    ),
    AggregateEvidenceSourceKind.ROLLING_WINDOW_RESULT: EvaluationResultTableName.ROLLING,
    AggregateEvidenceSourceKind.REGIME_CELL_SUMMARY: EvaluationResultTableName.REGIME,
    AggregateEvidenceSourceKind.LOCKED_COMPARISON_INAPPLICABILITY: (
        EvaluationResultTableName.SCORE_COMPARISON
    ),
    AggregateEvidenceSourceKind.ONE_SESSION_PAIRED_SCORE_COMPARISON: (
        EvaluationResultTableName.SCORE_COMPARISON
    ),
    AggregateEvidenceSourceKind.TEN_SESSION_PAIRED_SCORE_COMPARISON: (
        EvaluationResultTableName.SCORE_COMPARISON
    ),
    AggregateEvidenceSourceKind.MONTE_CARLO_SCREEN: (EvaluationResultTableName.BOOTSTRAP_EVIDENCE),
    AggregateEvidenceSourceKind.STATIONARY_BOOTSTRAP_ESTIMATE: (
        EvaluationResultTableName.BOOTSTRAP_EVIDENCE
    ),
    AggregateEvidenceSourceKind.TEN_SESSION_ADAPTIVE_BOOTSTRAP_EVIDENCE: (
        EvaluationResultTableName.BOOTSTRAP_EVIDENCE
    ),
    AggregateEvidenceSourceKind.TEN_SESSION_COHORT_MODEL_SENSITIVITY: (
        EvaluationResultTableName.COHORT
    ),
    AggregateEvidenceSourceKind.OBSERVATION_FAILURE_REASON_REDUCTION: (
        EvaluationResultTableName.FAILURE_COUNT
    ),
}

_COMPARISON_IDENTITY_FIELDS: Final = frozenset(
    {
        "candidate_model_id",
        "candidate_evaluation_method",
        "challenger_model_id",
        "challenger_evaluation_method",
        "score_id",
        "multiplicity_policy_id",
    }
)
_COMPARISON_RESULT_FIELDS: Final = frozenset(
    {
        "availability",
        "reason_code",
        "mean_difference",
        "common_observation_count",
        "interval_lower",
        "interval_upper",
        "standard_error",
        "raw_p_value",
        "adjusted_p_value",
        "classification",
    }
)
_AGGREGATE_SOURCE_OUTPUT_FIELDS: Final[Mapping[AggregateEvidenceSourceKind, frozenset[str]]] = {
    AggregateEvidenceSourceKind.ONE_SESSION_SUMMARY_COVERAGE_DIAGNOSTICS: frozenset(
        {
            "observed_coverage_rate",
            "observation_count",
            "coverage_interval_lower",
            "coverage_interval_upper",
            "lr_uc_monte_carlo_standard_error",
            "lr_uc_p_value",
            "lr_uc_classification",
        }
    ),
    AggregateEvidenceSourceKind.ONE_SESSION_PRIMARY_MONTE_CARLO_SCREEN: frozenset(
        {
            "statistic_id",
            "availability",
            "reason_code",
            "observed_statistic",
            "observation_count",
            "monte_carlo_interval_lower",
            "monte_carlo_interval_upper",
            "monte_carlo_standard_error",
            "p_value",
            "classification",
        }
    ),
    AggregateEvidenceSourceKind.ONE_SESSION_SCORE_SUMMARY: frozenset(
        {
            "quantile_score_mean",
            "fz0_score_mean",
            "z1",
            "z2",
            "es_reason_code",
            "observation_count",
        }
    ),
    AggregateEvidenceSourceKind.ONE_SESSION_SEVERITY_SUMMARY: frozenset(
        {
            "exception_count",
            "longest_exception_run",
            "excess_loss_mean",
            "breach_ratio_mean",
            "reason_codes",
            "observation_count",
        }
    ),
    AggregateEvidenceSourceKind.ROLLING_VIEW_NO_COMPLETE_WINDOW: frozenset(
        {
            "window_size",
            "first_expected_session",
            "last_expected_session",
            "reason_code",
            "observation_count",
        }
    ),
    AggregateEvidenceSourceKind.ROLLING_WINDOW_RESULT: frozenset(
        {
            "window_size",
            "window_start_session",
            "window_end_session",
            "availability",
            "reason_code",
            "observed_coverage_rate",
            "effective_observation_count",
            "coverage_interval_lower",
            "coverage_interval_upper",
        }
    ),
    AggregateEvidenceSourceKind.REGIME_CELL_SUMMARY: frozenset(
        {
            "regime",
            "regime_definition_id",
            "availability",
            "reason_code",
            "observed_coverage_rate",
            "observation_count",
            "coverage_interval_lower",
            "coverage_interval_upper",
            "evidence_classification",
        }
    ),
    AggregateEvidenceSourceKind.LOCKED_COMPARISON_INAPPLICABILITY: (
        _COMPARISON_IDENTITY_FIELDS
        | {
            "reason_code",
            "classification",
        }
    ),
    AggregateEvidenceSourceKind.ONE_SESSION_PAIRED_SCORE_COMPARISON: (
        _COMPARISON_IDENTITY_FIELDS | _COMPARISON_RESULT_FIELDS
    ),
    AggregateEvidenceSourceKind.TEN_SESSION_PAIRED_SCORE_COMPARISON: (
        _COMPARISON_IDENTITY_FIELDS | _COMPARISON_RESULT_FIELDS
    ),
    AggregateEvidenceSourceKind.MONTE_CARLO_SCREEN: frozenset(
        {
            "statistic_id",
            "stream_manifest_id",
            "stream_purpose",
            "requested_replication_count",
            "used_replication_count",
            "exceedance_count",
            "block_length",
            "distribution_checksum",
            "stopping_reason",
            "availability",
            "reason_code",
            "observed_statistic",
            "observation_count",
            "monte_carlo_interval_lower",
            "monte_carlo_interval_upper",
            "monte_carlo_standard_error",
            "p_value",
            "classification",
        }
    ),
    AggregateEvidenceSourceKind.STATIONARY_BOOTSTRAP_ESTIMATE: frozenset(
        {
            "statistic_id",
            "block_role",
            "stream_manifest_id",
            "replication_count",
            "block_length",
            "distribution_checksum",
            "stopping_reason",
            "availability",
            "reason_code",
            "estimate",
            "observation_count",
            "interval_lower",
            "interval_upper",
            "standard_error",
        }
    ),
    AggregateEvidenceSourceKind.TEN_SESSION_ADAPTIVE_BOOTSTRAP_EVIDENCE: frozenset(
        {
            "statistic_id",
            "stream_manifest_id",
            "requested_replication_count",
            "used_replication_count",
            "exceedance_count",
            "requested_block_length",
            "segment_count",
            "segment_manifest_id",
            "complete_origin_count",
            "inferential_origin_count",
            "short_segment_count",
            "short_segment_lengths",
            "effective_block_lengths",
            "cap_reason_codes",
            "distribution_checksum",
            "stopping_reason",
            "observed_estimate",
            "interval_lower",
            "interval_upper",
            "bootstrap_standard_error",
            "p_value",
            "adjusted_p_value",
            "classification",
        }
    ),
    AggregateEvidenceSourceKind.TEN_SESSION_COHORT_MODEL_SENSITIVITY: frozenset(
        {
            "cohort_index",
            "scheduled_origin_count",
            "complete_origin_count",
            "gap_count",
            "gap_run_count",
            "gap_run_lengths",
            "longest_contiguous_segment",
            "evidence_tier",
            "tier_cap_reason_code",
            "availability",
            "reason_code",
            "exception_rate",
            "observation_count",
            "cp95_lower",
            "cp95_upper",
        }
    ),
    AggregateEvidenceSourceKind.OBSERVATION_FAILURE_REASON_REDUCTION: frozenset(
        {"failure_reason_code", "failure_count"}
    ),
}

_AGGREGATE_SOURCE_IDENTITY_OUTPUT_FIELDS: Final[
    Mapping[AggregateEvidenceSourceKind, tuple[str, ...]]
] = {
    AggregateEvidenceSourceKind.ONE_SESSION_SUMMARY_COVERAGE_DIAGNOSTICS: (),
    AggregateEvidenceSourceKind.ONE_SESSION_PRIMARY_MONTE_CARLO_SCREEN: ("statistic_id",),
    AggregateEvidenceSourceKind.ONE_SESSION_SCORE_SUMMARY: (),
    AggregateEvidenceSourceKind.ONE_SESSION_SEVERITY_SUMMARY: (),
    AggregateEvidenceSourceKind.ROLLING_VIEW_NO_COMPLETE_WINDOW: (
        "window_size",
        "first_expected_session",
        "last_expected_session",
    ),
    AggregateEvidenceSourceKind.ROLLING_WINDOW_RESULT: (
        "window_size",
        "window_start_session",
        "window_end_session",
    ),
    AggregateEvidenceSourceKind.REGIME_CELL_SUMMARY: (
        "regime",
        "regime_definition_id",
    ),
    AggregateEvidenceSourceKind.LOCKED_COMPARISON_INAPPLICABILITY: tuple(
        sorted(_COMPARISON_IDENTITY_FIELDS)
    ),
    AggregateEvidenceSourceKind.ONE_SESSION_PAIRED_SCORE_COMPARISON: tuple(
        sorted(_COMPARISON_IDENTITY_FIELDS)
    ),
    AggregateEvidenceSourceKind.TEN_SESSION_PAIRED_SCORE_COMPARISON: tuple(
        sorted(_COMPARISON_IDENTITY_FIELDS)
    ),
    AggregateEvidenceSourceKind.MONTE_CARLO_SCREEN: (
        "statistic_id",
        "stream_purpose",
    ),
    AggregateEvidenceSourceKind.STATIONARY_BOOTSTRAP_ESTIMATE: (
        "statistic_id",
        "block_role",
    ),
    AggregateEvidenceSourceKind.TEN_SESSION_ADAPTIVE_BOOTSTRAP_EVIDENCE: ("statistic_id",),
    AggregateEvidenceSourceKind.TEN_SESSION_COHORT_MODEL_SENSITIVITY: ("cohort_index",),
    AggregateEvidenceSourceKind.OBSERVATION_FAILURE_REASON_REDUCTION: ("failure_reason_code",),
}


def _code_value(value: FailureCode | FindingCode | None) -> str | None:
    return None if value is None else value.value


def _aggregate_scope(
    *,
    protocol_calculation_id: str,
    horizon_sessions: int,
    model_id: str,
    evaluation_method: str,
    confidence_level: float,
    metric_id: str,
    slice_type: str,
    slice_id: str,
) -> dict[str, object]:
    return {
        "protocol_calculation_id": protocol_calculation_id,
        "horizon_sessions": horizon_sessions,
        "model_id": model_id,
        "evaluation_method": evaluation_method,
        "confidence_level": confidence_level,
        "metric_id": metric_id,
        "slice_type": slice_type,
        "slice_id": slice_id,
    }


def _screen_output(screen: MonteCarloScreen, observation_count: int) -> dict[str, object]:
    interval = screen.monte_carlo_interval
    return {
        "statistic_id": screen.statistic_id,
        "availability": screen.availability.value,
        "reason_code": _code_value(screen.reason_code),
        "observed_statistic": screen.observed_statistic,
        "observation_count": observation_count,
        "monte_carlo_interval_lower": None if interval is None else interval.lower,
        "monte_carlo_interval_upper": None if interval is None else interval.upper,
        "monte_carlo_standard_error": screen.monte_carlo_standard_error,
        "p_value": screen.p_value,
        "classification": screen.classification.value,
    }


def _evidence_record(
    source_kind: AggregateEvidenceSourceKind,
    scope: Mapping[str, object],
    typed_output: Mapping[str, object],
) -> dict[str, object]:
    if type(source_kind) is not AggregateEvidenceSourceKind:
        raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "source_kind")
    return {
        "source_kind": source_kind.value,
        "scope": dict(scope),
        "typed_output": dict(typed_output),
    }


def _coerce_date(value: object) -> object:
    if type(value) is str:
        try:
            return date.fromisoformat(value)
        except ValueError:
            return value
    return value


def _require_evidence_record(
    raw_record: object,
    table_name: EvaluationResultTableName,
) -> tuple[AggregateEvidenceSourceKind, dict[str, object], dict[str, object]]:
    if not isinstance(raw_record, Mapping) or set(raw_record) != {
        "source_kind",
        "scope",
        "typed_output",
    }:
        raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", table_name.value)
    record = cast(Mapping[str, object], raw_record)
    try:
        source_kind = AggregateEvidenceSourceKind(cast(str, record["source_kind"]))
    except (TypeError, ValueError):
        raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "source_kind") from None
    scope = record["scope"]
    output = record["typed_output"]
    if (
        _AGGREGATE_SOURCE_FAMILY[source_kind] is not table_name
        or not isinstance(scope, Mapping)
        or set(scope) != set(_RESULT_AGGREGATE_PREFIX)
        or not isinstance(output, Mapping)
        or set(output) != set(_AGGREGATE_SOURCE_OUTPUT_FIELDS[source_kind])
    ):
        raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", table_name.value)
    return (
        source_kind,
        dict(cast(Mapping[str, object], scope)),
        dict(cast(Mapping[str, object], output)),
    )


def _aggregate_source_inventory_identity(
    source_kind: AggregateEvidenceSourceKind,
    scope: Mapping[str, object],
    output: Mapping[str, object],
) -> bytes:
    """Identify one deterministic source without trusting calculated values or streams."""

    return canonical_json_bytes(
        {
            "source_kind": source_kind.value,
            "scope": dict(scope),
            "typed_output_identity": {
                field: output[field]
                for field in _AGGREGATE_SOURCE_IDENTITY_OUTPUT_FIELDS[source_kind]
            },
        }
    )


def _has_ten_session_inferential_run(indices: set[int]) -> bool:
    inferential_origin_count = 0
    run_length = 0
    previous: int | None = None
    for index in sorted(indices):
        if previous is not None and index == previous + 1:
            run_length += 1
        else:
            if run_length >= MIN_INFERENTIAL_SEGMENT_LENGTH:
                inferential_origin_count += run_length
            run_length = 1
        previous = index
    if run_length >= MIN_INFERENTIAL_SEGMENT_LENGTH:
        inferential_origin_count += run_length
    return inferential_origin_count >= MIN_TEN_SESSION_INFERENCE_ORIGINS


def _expected_aggregate_source_inventory(
    *,
    protocol_calculation_id: str,
    candidate_registry: Sequence[Mapping[str, object]],
    comparison_registry: Sequence[Mapping[str, object]],
    multiplicity_policy_id: str,
    regime_policy_id: str,
    schedule_rows: Sequence[Mapping[str, object]],
    observation_rows: Sequence[Mapping[str, object]],
) -> dict[EvaluationResultTableName, set[bytes]]:
    """Derive the complete source inventory solely from locked and observed scope."""

    expected_lists: dict[EvaluationResultTableName, list[bytes]] = {
        table_name: []
        for table_name in EvaluationResultTableName
        if table_name is not EvaluationResultTableName.OBSERVATION
    }

    def add(
        source_kind: AggregateEvidenceSourceKind,
        scope: Mapping[str, object],
        output_identity: Mapping[str, object] | None = None,
    ) -> None:
        expected_lists[_AGGREGATE_SOURCE_FAMILY[source_kind]].append(
            _aggregate_source_inventory_identity(source_kind, scope, output_identity or {})
        )

    candidates: dict[tuple[int, str, str], Mapping[str, object]] = {}
    for candidate in candidate_registry:
        key = (
            cast(int, candidate["horizon_sessions"]),
            cast(str, candidate["model_id"]),
            cast(str, candidate["evaluation_method"]),
        )
        if key in candidates:
            raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "candidate_registry")
        candidates[key] = candidate

    one_schedule = tuple(
        sorted(
            (
                cast(int, row["expected_schedule_index"]),
                row["target_session"],
            )
            for row in schedule_rows
            if row["horizon_sessions"] == 1
        )
    )
    if not one_schedule or len({index for index, _ in one_schedule}) != len(one_schedule):
        raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "schedule")

    one_scopes: set[tuple[str, str, float]] = set()
    ten_indices_by_scope: dict[tuple[str, str, float], set[int]] = {}
    failure_codes: set[str] = set()
    for row in observation_rows:
        raw_codes = row["reason_codes"]
        if not isinstance(raw_codes, Sequence) or isinstance(raw_codes, (str, bytes, bytearray)):
            raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "observation_reason_codes")
        for code in cast(Sequence[object], raw_codes):
            if type(code) is not str:
                raise _error(
                    "BACKTEST_AGGREGATE_EVIDENCE_INVALID",
                    "observation_reason_codes",
                )
            failure_codes.add(code)
        if row["evaluation_disposition"] != EvaluationDisposition.INCLUDED.value:
            continue
        horizon = cast(int, row["horizon_sessions"])
        model_id = cast(str, row["model_id"])
        method = cast(str, row["evaluation_method"])
        confidence = cast(float, row["confidence_level"])
        if (horizon, model_id, method) not in candidates:
            raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "observation_scope")
        scope_key = (model_id, method, confidence)
        if horizon == 1:
            if confidence not in ONE_SESSION_CONFIDENCE_LEVELS:
                raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "observation_scope")
            one_scopes.add(scope_key)
        elif horizon == 10:
            if confidence not in TEN_SESSION_CONFIDENCE_LEVELS:
                raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "observation_scope")
            ten_indices_by_scope.setdefault(scope_key, set()).add(
                cast(int, row["expected_schedule_index"])
            )
        else:
            raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "observation_scope")

    def one_scope(
        scope_key: tuple[str, str, float],
        *,
        metric_id: str,
        slice_type: str = "OVERALL",
        slice_id: str = "ALL",
    ) -> dict[str, object]:
        model_id, method, confidence = scope_key
        return _aggregate_scope(
            protocol_calculation_id=protocol_calculation_id,
            horizon_sessions=1,
            model_id=model_id,
            evaluation_method=method,
            confidence_level=confidence,
            metric_id=metric_id,
            slice_type=slice_type,
            slice_id=slice_id,
        )

    primary_screens = (
        "LR_UC_RANDOMIZED_BOUNDARY",
        "LR_IND_RANDOMIZED_BOUNDARY",
        "LR_CC_RANDOMIZED_BOUNDARY",
        "Z2_UNDERESTIMATION_SCREEN",
    )
    bootstrap_screen_purposes = {
        "LR_UC_RANDOMIZED_BOUNDARY": BacktestStreamPurpose.BERNOULLI_BOOTSTRAP.value,
        "LR_IND_RANDOMIZED_BOUNDARY": (
            BacktestStreamPurpose.CONDITIONAL_INDEPENDENCE_PERMUTATION.value
        ),
        "LR_CC_RANDOMIZED_BOUNDARY": BacktestStreamPurpose.BERNOULLI_BOOTSTRAP.value,
        "Z2_UNDERESTIMATION_SCREEN": BacktestStreamPurpose.STATIONARY_BOOTSTRAP.value,
    }
    for scope_key in sorted(one_scopes):
        add(
            AggregateEvidenceSourceKind.ONE_SESSION_SUMMARY_COVERAGE_DIAGNOSTICS,
            one_scope(scope_key, metric_id="COVERAGE_EXCEPTION_RATE"),
        )
        for statistic_id in primary_screens:
            add(
                AggregateEvidenceSourceKind.ONE_SESSION_PRIMARY_MONTE_CARLO_SCREEN,
                one_scope(scope_key, metric_id=statistic_id),
                {"statistic_id": statistic_id},
            )
        add(
            AggregateEvidenceSourceKind.ONE_SESSION_SCORE_SUMMARY,
            one_scope(scope_key, metric_id="SCORE_SUMMARY"),
        )
        add(
            AggregateEvidenceSourceKind.ONE_SESSION_SEVERITY_SUMMARY,
            one_scope(scope_key, metric_id="SEVERITY_SUMMARY"),
        )

        for window_size in ROLLING_WINDOWS:
            rolling_scope = one_scope(
                scope_key,
                metric_id=f"ROLLING_COVERAGE_RATE_{window_size}",
                slice_type="ROLLING_WINDOW",
                slice_id=f"WINDOW_{window_size}",
            )
            if len(one_schedule) < window_size:
                add(
                    AggregateEvidenceSourceKind.ROLLING_VIEW_NO_COMPLETE_WINDOW,
                    rolling_scope,
                    {
                        "window_size": window_size,
                        "first_expected_session": one_schedule[0][1],
                        "last_expected_session": one_schedule[-1][1],
                    },
                )
            else:
                for end_position in range(window_size - 1, len(one_schedule)):
                    add(
                        AggregateEvidenceSourceKind.ROLLING_WINDOW_RESULT,
                        rolling_scope,
                        {
                            "window_size": window_size,
                            "window_start_session": one_schedule[end_position - window_size + 1][1],
                            "window_end_session": one_schedule[end_position][1],
                        },
                    )

        for regime in VolatilityRegime:
            add(
                AggregateEvidenceSourceKind.REGIME_CELL_SUMMARY,
                one_scope(
                    scope_key,
                    metric_id="REGIME_COVERAGE_RATE",
                    slice_type="REGIME",
                    slice_id=regime.value,
                ),
                {
                    "regime": regime.value,
                    "regime_definition_id": regime_policy_id,
                },
            )

        for statistic_id, purpose in bootstrap_screen_purposes.items():
            add(
                AggregateEvidenceSourceKind.MONTE_CARLO_SCREEN,
                one_scope(scope_key, metric_id=f"SCREEN_{statistic_id}"),
                {"statistic_id": statistic_id, "stream_purpose": purpose},
            )
        for statistic_id in ("QUANTILE_SCORE_MEAN", "FZ0_SCORE_MEAN", "Z2_MEAN"):
            for block_role in ("HALF", "DEFAULT", "DOUBLE"):
                add(
                    AggregateEvidenceSourceKind.STATIONARY_BOOTSTRAP_ESTIMATE,
                    one_scope(scope_key, metric_id=f"{statistic_id}_{block_role}"),
                    {"statistic_id": statistic_id, "block_role": block_role},
                )

    for comparison in comparison_registry:
        candidate = cast(Mapping[str, object], comparison["candidate_identity"])
        challenger = cast(Mapping[str, object], comparison["challenger_identity"])
        horizon = cast(int, comparison["horizon_sessions"])
        confidence = cast(float, comparison["confidence_level"])
        comparison_id = cast(str, comparison["comparison_id"])
        score_id = cast(str, comparison["score_id"])
        candidate_scope = (
            cast(str, candidate["model_id"]),
            cast(str, candidate["evaluation_method"]),
            confidence,
        )
        challenger_scope = (
            cast(str, challenger["model_id"]),
            cast(str, challenger["evaluation_method"]),
            confidence,
        )
        if horizon == 1:
            resolved = candidate_scope in one_scopes and challenger_scope in one_scopes
        elif horizon == 10:
            common_indices = ten_indices_by_scope.get(candidate_scope, set()) & (
                ten_indices_by_scope.get(challenger_scope, set())
            )
            resolved = _has_ten_session_inferential_run(common_indices)
        else:
            raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "comparison_registry")
        comparison_scope = _aggregate_scope(
            protocol_calculation_id=protocol_calculation_id,
            horizon_sessions=horizon,
            model_id=candidate_scope[0],
            evaluation_method=candidate_scope[1],
            confidence_level=confidence,
            metric_id=comparison_id,
            slice_type="PAIRED_COMPARISON",
            slice_id=comparison_id,
        )
        comparison_identity = {
            "candidate_model_id": candidate_scope[0],
            "candidate_evaluation_method": candidate_scope[1],
            "challenger_model_id": challenger_scope[0],
            "challenger_evaluation_method": challenger_scope[1],
            "score_id": score_id,
            "multiplicity_policy_id": multiplicity_policy_id,
        }
        add(
            (
                AggregateEvidenceSourceKind.ONE_SESSION_PAIRED_SCORE_COMPARISON
                if resolved and horizon == 1
                else AggregateEvidenceSourceKind.TEN_SESSION_PAIRED_SCORE_COMPARISON
                if resolved
                else AggregateEvidenceSourceKind.LOCKED_COMPARISON_INAPPLICABILITY
            ),
            comparison_scope,
            comparison_identity,
        )
        if resolved and horizon == 1:
            screen_statistic = f"PAIRED_{score_id}_TWO_SIDED_SCREEN"
            add(
                AggregateEvidenceSourceKind.MONTE_CARLO_SCREEN,
                {
                    **comparison_scope,
                    "metric_id": f"{comparison_id}_{screen_statistic}",
                },
                {
                    "statistic_id": screen_statistic,
                    "stream_purpose": BacktestStreamPurpose.STATIONARY_BOOTSTRAP.value,
                },
            )
            estimate_statistic = f"PAIRED_{score_id}_MEAN_DIFFERENCE"
            for block_role in ("HALF", "DEFAULT", "DOUBLE"):
                add(
                    AggregateEvidenceSourceKind.STATIONARY_BOOTSTRAP_ESTIMATE,
                    {
                        **comparison_scope,
                        "metric_id": (f"{comparison_id}_{estimate_statistic}_{block_role}"),
                    },
                    {
                        "statistic_id": estimate_statistic,
                        "block_role": block_role,
                    },
                )
        elif resolved:
            statistic_id = f"D150_TEN_SESSION_PAIRED_{score_id}_{comparison_id}"
            add(
                AggregateEvidenceSourceKind.TEN_SESSION_ADAPTIVE_BOOTSTRAP_EVIDENCE,
                {**comparison_scope, "metric_id": f"{comparison_id}_{statistic_id}"},
                {"statistic_id": statistic_id},
            )

    ten_candidates = tuple(
        candidate for candidate in candidate_registry if candidate["horizon_sessions"] == 10
    )
    for candidate in ten_candidates:
        for confidence in TEN_SESSION_CONFIDENCE_LEVELS:
            for cohort_index in range(10):
                add(
                    AggregateEvidenceSourceKind.TEN_SESSION_COHORT_MODEL_SENSITIVITY,
                    _aggregate_scope(
                        protocol_calculation_id=protocol_calculation_id,
                        horizon_sessions=10,
                        model_id=cast(str, candidate["model_id"]),
                        evaluation_method=cast(str, candidate["evaluation_method"]),
                        confidence_level=confidence,
                        metric_id="TEN_SESSION_COHORT_COVERAGE_RATE",
                        slice_type="COHORT",
                        slice_id=f"COHORT_{cohort_index}",
                    ),
                    {"cohort_index": cohort_index},
                )

    if not failure_codes:
        failure_codes.add("NO_FAILURE")
    first_candidate = candidate_registry[0]
    failure_scope = _aggregate_scope(
        protocol_calculation_id=protocol_calculation_id,
        horizon_sessions=cast(int, first_candidate["horizon_sessions"]),
        model_id=cast(str, first_candidate["model_id"]),
        evaluation_method=cast(str, first_candidate["evaluation_method"]),
        confidence_level=ONE_SESSION_CONFIDENCE_LEVELS[-1],
        metric_id="FAILURE_COUNT",
        slice_type="OVERALL",
        slice_id="ALL",
    )
    for failure_code in sorted(failure_codes):
        add(
            AggregateEvidenceSourceKind.OBSERVATION_FAILURE_REASON_REDUCTION,
            failure_scope,
            {"failure_reason_code": failure_code},
        )

    expected: dict[EvaluationResultTableName, set[bytes]] = {}
    for table_name, identities in expected_lists.items():
        unique = set(identities)
        if not identities or len(unique) != len(identities):
            raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "expected_inventory")
        expected[table_name] = unique
    return expected


def _require_aggregate_evidence_inventory(
    *,
    protocol_calculation_id: str,
    candidate_registry: Sequence[Mapping[str, object]],
    comparison_registry: Sequence[Mapping[str, object]],
    multiplicity_policy_id: str,
    regime_policy_id: str,
    schedule_rows: Sequence[Mapping[str, object]],
    observation_rows: Sequence[Mapping[str, object]],
    evidence: Mapping[str, object],
) -> None:
    """Require every deterministic source exactly once, independent of projection rows."""

    if (
        set(evidence) != {"evidence_policy_id", "families"}
        or evidence.get("evidence_policy_id") != AGGREGATE_CALCULATION_EVIDENCE_POLICY_ID
        or not isinstance(evidence.get("families"), Mapping)
    ):
        raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "aggregate_calculation_evidence")
    families = cast(Mapping[object, object], evidence["families"])
    if set(families) != set(_AGGREGATE_EVIDENCE_FAMILIES):
        raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "families")
    expected = _expected_aggregate_source_inventory(
        protocol_calculation_id=protocol_calculation_id,
        candidate_registry=candidate_registry,
        comparison_registry=comparison_registry,
        multiplicity_policy_id=multiplicity_policy_id,
        regime_policy_id=regime_policy_id,
        schedule_rows=schedule_rows,
        observation_rows=observation_rows,
    )
    for family_name in _AGGREGATE_EVIDENCE_FAMILIES:
        raw_records = families[family_name]
        if not isinstance(raw_records, Sequence) or isinstance(
            raw_records, (str, bytes, bytearray)
        ):
            raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", family_name)
        table_name = EvaluationResultTableName(family_name)
        identities: list[bytes] = []
        for raw_record in cast(Sequence[object], raw_records):
            source_kind, scope, output = _require_evidence_record(raw_record, table_name)
            identities.append(_aggregate_source_inventory_identity(source_kind, scope, output))
        if len(identities) != len(set(identities)) or set(identities) != expected[table_name]:
            raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", f"{family_name}_inventory")


def _projected_aggregate_values(
    *,
    availability: object,
    reason_code: object,
    estimate: object,
    observation_count: object,
    interval_lower: object = None,
    interval_upper: object = None,
    standard_error: object = None,
    p_value: object = None,
    adjusted_p_value: object = None,
    classification: object = None,
) -> dict[str, object]:
    return {
        "availability": availability,
        "reason_code": reason_code,
        "estimate": estimate,
        "observation_count": observation_count,
        "interval_lower": interval_lower,
        "interval_upper": interval_upper,
        "standard_error": standard_error,
        "p_value": p_value,
        "adjusted_p_value": adjusted_p_value,
        "classification": classification,
    }


def _scoped_row(
    scope: Mapping[str, object],
    values: Mapping[str, object],
    *,
    metric_id: str | None = None,
) -> dict[str, object]:
    row = dict(scope)
    if metric_id is not None:
        row["metric_id"] = metric_id
    row.update(values)
    return row


def _summary_values_from_screen(output: Mapping[str, object]) -> dict[str, object]:
    return _projected_aggregate_values(
        availability=output["availability"],
        reason_code=output["reason_code"],
        estimate=output["observed_statistic"],
        observation_count=output["observation_count"],
        interval_lower=output["monte_carlo_interval_lower"],
        interval_upper=output["monte_carlo_interval_upper"],
        standard_error=output["monte_carlo_standard_error"],
        p_value=output["p_value"],
        classification=output["classification"],
    )


def _project_summary_evidence_record(
    source_kind: AggregateEvidenceSourceKind,
    scope: Mapping[str, object],
    output: Mapping[str, object],
) -> tuple[dict[str, object], ...]:
    if source_kind is AggregateEvidenceSourceKind.ONE_SESSION_SUMMARY_COVERAGE_DIAGNOSTICS:
        if scope["metric_id"] != "COVERAGE_EXCEPTION_RATE":
            raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "summary_scope")
        return (
            _scoped_row(
                scope,
                _projected_aggregate_values(
                    availability=ResultAvailability.AVAILABLE.value,
                    reason_code=None,
                    estimate=output["observed_coverage_rate"],
                    observation_count=output["observation_count"],
                    interval_lower=output["coverage_interval_lower"],
                    interval_upper=output["coverage_interval_upper"],
                    standard_error=output["lr_uc_monte_carlo_standard_error"],
                    p_value=output["lr_uc_p_value"],
                    classification=output["lr_uc_classification"],
                ),
            ),
        )
    if source_kind is AggregateEvidenceSourceKind.ONE_SESSION_PRIMARY_MONTE_CARLO_SCREEN:
        if scope["metric_id"] != output["statistic_id"]:
            raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "summary_scope")
        return (_scoped_row(scope, _summary_values_from_screen(output)),)
    if source_kind is AggregateEvidenceSourceKind.ONE_SESSION_SCORE_SUMMARY:
        if scope["metric_id"] != "SCORE_SUMMARY":
            raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "summary_scope")
        reason = output["es_reason_code"]
        return tuple(
            _scoped_row(
                scope,
                _projected_aggregate_values(
                    availability=(
                        ResultAvailability.AVAILABLE.value
                        if value is not None
                        else ResultAvailability.NOT_APPLICABLE.value
                    ),
                    reason_code=None if value is not None else reason,
                    estimate=value,
                    observation_count=output["observation_count"],
                ),
                metric_id=metric_id,
            )
            for metric_id, value in (
                ("QUANTILE_SCORE_MEAN", output["quantile_score_mean"]),
                ("FZ0_SCORE_MEAN", output["fz0_score_mean"]),
                ("Z1", output["z1"]),
                ("Z2", output["z2"]),
            )
        )
    if source_kind is AggregateEvidenceSourceKind.ONE_SESSION_SEVERITY_SUMMARY:
        if scope["metric_id"] != "SEVERITY_SUMMARY":
            raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "summary_scope")
        raw_codes = output["reason_codes"]
        if type(raw_codes) not in {list, tuple} or any(
            type(code) is not str for code in cast(Sequence[object], raw_codes)
        ):
            raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "reason_codes")
        codes = tuple(cast(Sequence[str], raw_codes))
        reason = codes[0] if codes else None
        return tuple(
            _scoped_row(
                scope,
                _projected_aggregate_values(
                    availability=(
                        ResultAvailability.AVAILABLE.value
                        if value is not None
                        else ResultAvailability.NOT_APPLICABLE.value
                    ),
                    reason_code=None if value is not None else reason,
                    estimate=None if value is None else float(cast(int | float, value)),
                    observation_count=output["observation_count"],
                ),
                metric_id=metric_id,
            )
            for metric_id, value in (
                ("SEVERITY_EXCEPTION_COUNT", output["exception_count"]),
                ("SEVERITY_LONGEST_EXCEPTION_RUN", output["longest_exception_run"]),
                ("SEVERITY_EXCESS_LOSS_MEAN", output["excess_loss_mean"]),
                ("SEVERITY_BREACH_RATIO_MEAN", output["breach_ratio_mean"]),
            )
        )
    raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "summary_source_kind")


def _project_rolling_evidence_record(
    source_kind: AggregateEvidenceSourceKind,
    scope: Mapping[str, object],
    output: Mapping[str, object],
) -> tuple[dict[str, object], ...]:
    if source_kind is AggregateEvidenceSourceKind.ROLLING_VIEW_NO_COMPLETE_WINDOW:
        values = {
            "window_size": output["window_size"],
            "window_start_session": _coerce_date(output["first_expected_session"]),
            "window_end_session": _coerce_date(output["last_expected_session"]),
            **_projected_aggregate_values(
                availability=ResultAvailability.NOT_APPLICABLE.value,
                reason_code=output["reason_code"],
                estimate=None,
                observation_count=output["observation_count"],
            ),
        }
    elif source_kind is AggregateEvidenceSourceKind.ROLLING_WINDOW_RESULT:
        values = {
            "window_size": output["window_size"],
            "window_start_session": _coerce_date(output["window_start_session"]),
            "window_end_session": _coerce_date(output["window_end_session"]),
            **_projected_aggregate_values(
                availability=output["availability"],
                reason_code=output["reason_code"],
                estimate=output["observed_coverage_rate"],
                observation_count=output["effective_observation_count"],
                interval_lower=output["coverage_interval_lower"],
                interval_upper=output["coverage_interval_upper"],
            ),
        }
    else:
        raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "rolling_source_kind")
    return (_scoped_row(scope, values),)


def _project_regime_evidence_record(
    source_kind: AggregateEvidenceSourceKind,
    scope: Mapping[str, object],
    output: Mapping[str, object],
) -> tuple[dict[str, object], ...]:
    if source_kind is not AggregateEvidenceSourceKind.REGIME_CELL_SUMMARY:
        raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "regime_source_kind")
    return (
        _scoped_row(
            scope,
            {
                "regime": output["regime"],
                "regime_definition_id": output["regime_definition_id"],
                **_projected_aggregate_values(
                    availability=output["availability"],
                    reason_code=output["reason_code"],
                    estimate=output["observed_coverage_rate"],
                    observation_count=output["observation_count"],
                    interval_lower=output["coverage_interval_lower"],
                    interval_upper=output["coverage_interval_upper"],
                    classification=output["evidence_classification"],
                ),
            },
        ),
    )


def _comparison_identity_values(output: Mapping[str, object]) -> dict[str, object]:
    return {field: output[field] for field in sorted(_COMPARISON_IDENTITY_FIELDS)}


def _project_score_comparison_evidence_record(
    source_kind: AggregateEvidenceSourceKind,
    scope: Mapping[str, object],
    output: Mapping[str, object],
) -> tuple[dict[str, object], ...]:
    identity = _comparison_identity_values(output)
    if source_kind is AggregateEvidenceSourceKind.LOCKED_COMPARISON_INAPPLICABILITY:
        values = _projected_aggregate_values(
            availability=ResultAvailability.NOT_APPLICABLE.value,
            reason_code=output["reason_code"],
            estimate=None,
            observation_count=0,
            classification=output["classification"],
        )
    elif source_kind in {
        AggregateEvidenceSourceKind.ONE_SESSION_PAIRED_SCORE_COMPARISON,
        AggregateEvidenceSourceKind.TEN_SESSION_PAIRED_SCORE_COMPARISON,
    }:
        values = _projected_aggregate_values(
            availability=output["availability"],
            reason_code=output["reason_code"],
            estimate=output["mean_difference"],
            observation_count=output["common_observation_count"],
            interval_lower=output["interval_lower"],
            interval_upper=output["interval_upper"],
            standard_error=output["standard_error"],
            p_value=output["raw_p_value"],
            adjusted_p_value=output["adjusted_p_value"],
            classification=output["classification"],
        )
    else:
        raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "comparison_source_kind")
    return (_scoped_row(scope, {**identity, **values}),)


def _project_bootstrap_evidence_record(
    source_kind: AggregateEvidenceSourceKind,
    scope: Mapping[str, object],
    output: Mapping[str, object],
) -> tuple[dict[str, object], ...]:
    sequence_fields = (
        "short_segment_lengths",
        "effective_block_lengths",
        "cap_reason_codes",
    )
    if source_kind is AggregateEvidenceSourceKind.MONTE_CARLO_SCREEN:
        values = {
            "stream_manifest_id": output["stream_manifest_id"],
            "stream_purpose": output["stream_purpose"],
            "requested_replication_count": output["requested_replication_count"],
            "used_replication_count": output["used_replication_count"],
            "exceedance_count": output["exceedance_count"],
            "block_length": output["block_length"],
            "segment_count": 0,
            "segment_manifest_id": None,
            "complete_origin_count": 0,
            "inferential_origin_count": 0,
            "short_segment_count": 0,
            "short_segment_lengths": (),
            "effective_block_lengths": (),
            "cap_reason_codes": (),
            "distribution_checksum": output["distribution_checksum"],
            "stopping_reason": output["stopping_reason"],
            **_summary_values_from_screen(output),
        }
    elif source_kind is AggregateEvidenceSourceKind.STATIONARY_BOOTSTRAP_ESTIMATE:
        values = {
            "stream_manifest_id": output["stream_manifest_id"],
            "stream_purpose": BacktestStreamPurpose.STATIONARY_BOOTSTRAP.value,
            "requested_replication_count": output["replication_count"],
            "used_replication_count": output["replication_count"],
            "exceedance_count": None,
            "block_length": output["block_length"],
            "segment_count": 0,
            "segment_manifest_id": None,
            "complete_origin_count": 0,
            "inferential_origin_count": 0,
            "short_segment_count": 0,
            "short_segment_lengths": (),
            "effective_block_lengths": (),
            "cap_reason_codes": (),
            "distribution_checksum": output["distribution_checksum"],
            "stopping_reason": output["stopping_reason"],
            **_projected_aggregate_values(
                availability=output["availability"],
                reason_code=output["reason_code"],
                estimate=output["estimate"],
                observation_count=output["observation_count"],
                interval_lower=output["interval_lower"],
                interval_upper=output["interval_upper"],
                standard_error=output["standard_error"],
            ),
        }
    elif source_kind is AggregateEvidenceSourceKind.TEN_SESSION_ADAPTIVE_BOOTSTRAP_EVIDENCE:
        values = {
            "stream_manifest_id": output["stream_manifest_id"],
            "stream_purpose": BacktestStreamPurpose.SEGMENTED_STATIONARY_BOOTSTRAP.value,
            "requested_replication_count": output["requested_replication_count"],
            "used_replication_count": output["used_replication_count"],
            "exceedance_count": output["exceedance_count"],
            "block_length": output["requested_block_length"],
            "segment_count": output["segment_count"],
            "segment_manifest_id": output["segment_manifest_id"],
            "complete_origin_count": output["complete_origin_count"],
            "inferential_origin_count": output["inferential_origin_count"],
            "short_segment_count": output["short_segment_count"],
            "short_segment_lengths": output["short_segment_lengths"],
            "effective_block_lengths": output["effective_block_lengths"],
            "cap_reason_codes": output["cap_reason_codes"],
            "distribution_checksum": output["distribution_checksum"],
            "stopping_reason": output["stopping_reason"],
            **_projected_aggregate_values(
                availability=ResultAvailability.AVAILABLE.value,
                reason_code=None,
                estimate=output["observed_estimate"],
                observation_count=output["inferential_origin_count"],
                interval_lower=output["interval_lower"],
                interval_upper=output["interval_upper"],
                standard_error=output["bootstrap_standard_error"],
                p_value=output["p_value"],
                adjusted_p_value=output["adjusted_p_value"],
                classification=output["classification"],
            ),
        }
    else:
        raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "bootstrap_source_kind")
    for field in sequence_fields:
        if field in values and type(values[field]) is list:
            values[field] = tuple(cast(list[object], values[field]))
    return (_scoped_row(scope, values),)


def _project_cohort_evidence_record(
    source_kind: AggregateEvidenceSourceKind,
    scope: Mapping[str, object],
    output: Mapping[str, object],
) -> tuple[dict[str, object], ...]:
    if source_kind is not AggregateEvidenceSourceKind.TEN_SESSION_COHORT_MODEL_SENSITIVITY:
        raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "cohort_source_kind")
    gap_lengths = output["gap_run_lengths"]
    if type(gap_lengths) is list:
        gap_lengths = tuple(cast(list[object], gap_lengths))
    return (
        _scoped_row(
            scope,
            {
                "cohort_index": output["cohort_index"],
                "scheduled_origin_count": output["scheduled_origin_count"],
                "complete_origin_count": output["complete_origin_count"],
                "gap_count": output["gap_count"],
                "gap_run_count": output["gap_run_count"],
                "gap_run_lengths": gap_lengths,
                "longest_contiguous_segment": output["longest_contiguous_segment"],
                "evidence_tier": output["evidence_tier"],
                "tier_cap_reason_code": output["tier_cap_reason_code"],
                **_projected_aggregate_values(
                    availability=output["availability"],
                    reason_code=output["reason_code"],
                    estimate=output["exception_rate"],
                    observation_count=output["observation_count"],
                    interval_lower=output["cp95_lower"],
                    interval_upper=output["cp95_upper"],
                    classification=output["evidence_tier"],
                ),
            },
        ),
    )


def _project_failure_count_evidence_record(
    source_kind: AggregateEvidenceSourceKind,
    scope: Mapping[str, object],
    output: Mapping[str, object],
) -> tuple[dict[str, object], ...]:
    if source_kind is not AggregateEvidenceSourceKind.OBSERVATION_FAILURE_REASON_REDUCTION:
        raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "failure_source_kind")
    return (
        _scoped_row(
            scope,
            {
                "failure_reason_code": output["failure_reason_code"],
                "failure_count": output["failure_count"],
            },
        ),
    )


_AGGREGATE_PROJECTORS = {
    EvaluationResultTableName.SUMMARY: _project_summary_evidence_record,
    EvaluationResultTableName.ROLLING: _project_rolling_evidence_record,
    EvaluationResultTableName.REGIME: _project_regime_evidence_record,
    EvaluationResultTableName.SCORE_COMPARISON: _project_score_comparison_evidence_record,
    EvaluationResultTableName.BOOTSTRAP_EVIDENCE: _project_bootstrap_evidence_record,
    EvaluationResultTableName.COHORT: _project_cohort_evidence_record,
    EvaluationResultTableName.FAILURE_COUNT: _project_failure_count_evidence_record,
}


def project_evaluation_aggregate_rows(
    evidence: Mapping[str, object],
) -> dict[EvaluationResultTableName, tuple[dict[str, object], ...]]:
    """Recompute all seven row families from sealed typed production outputs."""

    if (
        set(evidence) != {"evidence_policy_id", "families"}
        or evidence.get("evidence_policy_id") != AGGREGATE_CALCULATION_EVIDENCE_POLICY_ID
        or not isinstance(evidence.get("families"), Mapping)
    ):
        raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "aggregate_calculation_evidence")
    families = cast(Mapping[object, object], evidence["families"])
    if set(families) != set(_AGGREGATE_EVIDENCE_FAMILIES):
        raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "families")
    projected: dict[EvaluationResultTableName, tuple[dict[str, object], ...]] = {}
    for family_name in _AGGREGATE_EVIDENCE_FAMILIES:
        raw_records = families[family_name]
        if type(raw_records) not in {list, tuple} or not raw_records:
            raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", family_name)
        table_name = EvaluationResultTableName(family_name)
        rows: list[dict[str, object]] = []
        for raw_record in cast(Sequence[object], raw_records):
            source_kind, scope, output = _require_evidence_record(raw_record, table_name)
            rows.extend(_AGGREGATE_PROJECTORS[table_name](source_kind, scope, output))
        primary_key = _RESULT_TABLE_PRIMARY_KEYS[table_name]
        projected[table_name] = tuple(
            sorted(rows, key=lambda row: tuple(row[field] for field in primary_key))
        )
    return projected


def _scope_from_series(
    series: OneSessionSeries,
    *,
    metric_id: str,
    slice_type: str = "OVERALL",
    slice_id: str = "ALL",
) -> dict[str, object]:
    return _aggregate_scope(
        protocol_calculation_id=series.protocol_calculation_id,
        horizon_sessions=1,
        model_id=series.model_id,
        evaluation_method=series.evaluation_method.value,
        confidence_level=series.confidence_level,
        metric_id=metric_id,
        slice_type=slice_type,
        slice_id=slice_id,
    )


def _screen_bootstrap_record(
    series: OneSessionSeries,
    screen: MonteCarloScreen,
) -> dict[str, object]:
    purpose = (
        BacktestStreamPurpose.CONDITIONAL_INDEPENDENCE_PERMUTATION
        if "LR_IND" in screen.statistic_id
        else BacktestStreamPurpose.BERNOULLI_BOOTSTRAP
        if screen.statistic_id.startswith("LR_")
        else BacktestStreamPurpose.STATIONARY_BOOTSTRAP
    )
    interval = screen.monte_carlo_interval
    output = {
        "statistic_id": screen.statistic_id,
        "stream_manifest_id": (
            None if screen.stream_manifest is None else screen.stream_manifest.manifest_id
        ),
        "stream_purpose": purpose.value,
        "requested_replication_count": screen.requested_replication_count,
        "used_replication_count": screen.used_replication_count,
        "exceedance_count": screen.exceedance_count,
        "block_length": (
            stationary_block_lengths(series.observation_count)[1]
            if purpose is BacktestStreamPurpose.STATIONARY_BOOTSTRAP
            and screen.used_replication_count
            else None
        ),
        "distribution_checksum": screen.distribution_checksum,
        "stopping_reason": screen.stopping_reason,
        "availability": screen.availability.value,
        "reason_code": _code_value(screen.reason_code),
        "observed_statistic": screen.observed_statistic,
        "observation_count": series.observation_count,
        "monte_carlo_interval_lower": None if interval is None else interval.lower,
        "monte_carlo_interval_upper": None if interval is None else interval.upper,
        "monte_carlo_standard_error": screen.monte_carlo_standard_error,
        "p_value": screen.p_value,
        "classification": screen.classification.value,
    }
    return _evidence_record(
        AggregateEvidenceSourceKind.MONTE_CARLO_SCREEN,
        _scope_from_series(series, metric_id=f"SCREEN_{screen.statistic_id}"),
        output,
    )


def _estimate_bootstrap_record(
    series: OneSessionSeries,
    estimate: BootstrapEstimate,
) -> dict[str, object]:
    output = {
        "statistic_id": estimate.statistic_id,
        "block_role": estimate.block_role.value,
        "stream_manifest_id": (
            None if estimate.stream_manifest is None else estimate.stream_manifest.manifest_id
        ),
        "replication_count": estimate.replication_count,
        "block_length": estimate.block_length,
        "distribution_checksum": estimate.distribution_checksum,
        "stopping_reason": (
            estimate.reason_code.value
            if estimate.reason_code is not None
            else "FIXED_REPLICATION_COUNT"
        ),
        "availability": estimate.availability.value,
        "reason_code": _code_value(estimate.reason_code),
        "estimate": estimate.estimate,
        "observation_count": series.observation_count,
        "interval_lower": None if estimate.interval is None else estimate.interval.lower,
        "interval_upper": None if estimate.interval is None else estimate.interval.upper,
        "standard_error": estimate.standard_error,
    }
    return _evidence_record(
        AggregateEvidenceSourceKind.STATIONARY_BOOTSTRAP_ESTIMATE,
        _scope_from_series(
            series,
            metric_id=f"{estimate.statistic_id}_{estimate.block_role.value}",
        ),
        output,
    )


def _require_typed_output_observation_equality(
    observation_table: EvaluationResultTable,
    one_session_series: tuple[OneSessionSeries, ...],
    ten_session_rows: tuple[TenSessionObservationMetrics, ...],
    ten_session_vectors: tuple[TenSessionOriginVector, ...],
) -> None:
    rows = {row["protocol_calculation_id"]: row for row in observation_table.rows}
    if len(rows) != 1:
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "observation_protocol")
    table_by_key = {
        (
            row["horizon_sessions"],
            row["expected_schedule_index"],
            row["model_id"],
            row["evaluation_method"],
            row["confidence_level"],
        ): row
        for row in observation_table.rows
    }
    typed_one_keys: set[tuple[object, ...]] = set()
    for series in one_session_series:
        for metric in series.rows:
            identity = metric.source.identity
            key = (
                1,
                metric.expected_schedule_index,
                identity.forecast.model_id,
                identity.forecast.evaluation_method.value,
                identity.confidence_level,
            )
            row = table_by_key.get(key)
            if row is None or row["evaluation_disposition"] != EvaluationDisposition.INCLUDED.value:
                raise _error("BACKTEST_TYPED_OUTPUT_MISMATCH", "one_session_scope")
            expected = {
                "target_session": metric.source.target_session,
                "raw_var": metric.source.raw_var,
                "public_var": metric.source.public_var,
                "raw_es": metric.source.raw_es,
                "public_es": metric.source.public_es,
                "scoring_pnl": metric.source.scoring_pnl,
                "realized_loss": metric.realized_loss,
                "predictive_mass_above": metric.source.predictive_mass_above,
                "predictive_mass_at": metric.source.predictive_mass_at,
                "predictive_boundary_weight": metric.source.predictive_boundary_weight,
                "boundary_uniform": metric.boundary_uniform,
                "boundary_stream_manifest_id": metric.boundary_stream_manifest_id,
                "model_exception": metric.model_exception,
                "inclusive_exception": metric.inclusive_exception,
                "public_limit_breach": metric.public_limit_breach,
                "coverage_exception": metric.coverage_exception,
                "excess_loss": metric.excess_loss,
                "loss_to_var_ratio": metric.loss_to_var_ratio,
                "quantile_score": metric.quantile_score,
                "fz0_score": metric.fz0_score,
                "boundary_tail_weight": metric.boundary_tail_weight,
                "z2_term": metric.z2_term,
            }
            if any(row[field] != value for field, value in expected.items()):
                raise _error("BACKTEST_TYPED_OUTPUT_MISMATCH", "one_session_values")
            typed_one_keys.add(key)
    included_one_keys = {
        key
        for key, row in table_by_key.items()
        if key[0] == 1 and row["evaluation_disposition"] == EvaluationDisposition.INCLUDED.value
    }
    if typed_one_keys != included_one_keys:
        raise _error("BACKTEST_TYPED_OUTPUT_MISMATCH", "one_session_coverage")

    typed_ten_keys: set[tuple[object, ...]] = set()
    typed_ten_by_pair: dict[tuple[int, float], dict[str, TenSessionObservationMetrics]] = {}
    for ten_metric in ten_session_rows:
        scores = ten_metric.scores
        key = (
            10,
            ten_metric.expected_schedule_index,
            scores.model_id,
            scores.evaluation_method.value,
            ten_metric.confidence_level,
        )
        row = table_by_key.get(key)
        if row is None or row["evaluation_disposition"] != EvaluationDisposition.INCLUDED.value:
            raise _error("BACKTEST_TYPED_OUTPUT_MISMATCH", "ten_session_scope")
        expected_components = {
            "quantile_score": scores.score("QUANTILE_SCORE"),
            "coverage_exception": scores.coverage_exception,
            "realized_loss": ten_metric.realized_loss,
            "target_session": ten_metric.target_session,
        }
        if ten_metric.confidence_level == 0.975:
            expected_components.update(
                fz0_score=scores.score("FZ0_SCORE"),
                z2_term=scores.score("Z2_TERM"),
            )
        if any(row[field] != value for field, value in expected_components.items()):
            raise _error("BACKTEST_TYPED_OUTPUT_MISMATCH", "ten_session_values")
        typed_ten_keys.add(key)
        typed_ten_by_pair.setdefault(
            (ten_metric.expected_schedule_index, ten_metric.confidence_level), {}
        )[scores.evaluation_method.value] = ten_metric
    included_ten_keys = {
        key
        for key, row in table_by_key.items()
        if key[0] == 10 and row["evaluation_disposition"] == EvaluationDisposition.INCLUDED.value
    }
    if typed_ten_keys != included_ten_keys:
        raise _error("BACKTEST_TYPED_OUTPUT_MISMATCH", "ten_session_coverage")
    expected_vector_pairs = {
        pair
        for pair, methods in typed_ten_by_pair.items()
        if set(methods)
        == {
            "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
            "DIRECT_HISTORICAL_10D_CONTROL",
        }
    }
    actual_vector_pairs: set[tuple[int, float]] = set()
    for vector in ten_session_vectors:
        pair = (vector.expected_schedule_index, vector.confidence_level)
        if pair in actual_vector_pairs:
            raise _error("BACKTEST_TYPED_OUTPUT_MISMATCH", "ten_session_vector_coverage")
        actual_vector_pairs.add(pair)
        methods = typed_ten_by_pair.get(pair, {})
        for scores in (vector.fhs, vector.direct_hs):
            matched_ten_metric = methods.get(scores.evaluation_method.value)
            if (
                matched_ten_metric is None
                or matched_ten_metric.protocol_calculation_id != vector.protocol_calculation_id
                or matched_ten_metric.target_session != vector.target_session
                or matched_ten_metric.realized_loss != vector.realized_loss
                or matched_ten_metric.scores != scores
            ):
                raise _error("BACKTEST_TYPED_OUTPUT_MISMATCH", "ten_session_vector_values")
    if actual_vector_pairs != expected_vector_pairs:
        raise _error("BACKTEST_TYPED_OUTPUT_MISMATCH", "ten_session_vector_coverage")


def calculate_backtest_evaluation_result(
    protocol: BacktestProtocolGraph,
    observation_table: EvaluationResultTable,
    *,
    one_session_series: tuple[OneSessionSeries, ...],
    regime_assignments: tuple[tuple[SpyRegimeAssignment, ...], ...],
    ten_session_rows: tuple[TenSessionObservationMetrics, ...],
    ten_session_vectors: tuple[TenSessionOriginVector, ...],
) -> BacktestEvaluationResult:
    """Calculate the sole authoritative D149 result from production typed outputs."""

    if (
        type(protocol) is not BacktestProtocolGraph
        or type(observation_table) is not EvaluationResultTable
        or observation_table.table_name is not EvaluationResultTableName.OBSERVATION
        or type(one_session_series) is not tuple
        or any(type(row) is not OneSessionSeries for row in one_session_series)
        or type(regime_assignments) is not tuple
        or len(regime_assignments) != len(one_session_series)
        or any(type(group) is not tuple for group in regime_assignments)
        or type(ten_session_rows) is not tuple
        or any(type(row) is not TenSessionObservationMetrics for row in ten_session_rows)
        or type(ten_session_vectors) is not tuple
        or any(type(row) is not TenSessionOriginVector for row in ten_session_vectors)
    ):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "typed_calculation_inputs")
    protocol_id = protocol.calculation.calculation_id
    if (
        any(series.protocol_calculation_id != protocol_id for series in one_session_series)
        or any(row.protocol_calculation_id != protocol_id for row in ten_session_rows)
        or any(row.protocol_calculation_id != protocol_id for row in ten_session_vectors)
    ):
        raise _error("BACKTEST_TYPED_OUTPUT_MISMATCH", "protocol_calculation_id")
    _require_typed_output_observation_equality(
        observation_table,
        one_session_series,
        ten_session_rows,
        ten_session_vectors,
    )

    summaries: list[dict[str, object]] = []
    rolling_records: list[dict[str, object]] = []
    regime_records: list[dict[str, object]] = []
    score_records: list[dict[str, object]] = []
    bootstrap_records: list[dict[str, object]] = []
    cohort_records: list[dict[str, object]] = []
    failure_records: list[dict[str, object]] = []
    expected_targets = tuple(
        ExpectedTargetSession(row.identity.expected_schedule_index, row.target_session)
        for row in protocol.rows_for_horizon(1)
    )
    summary_by_scope: dict[tuple[str, str, float], OneSessionSummary] = {}
    rows_by_scope: dict[tuple[str, str, float], tuple[OneSessionRowMetrics, ...]] = {}
    for series, assignments in zip(one_session_series, regime_assignments, strict=True):
        scope_key = (series.model_id, series.evaluation_method.value, series.confidence_level)
        if scope_key in summary_by_scope:
            raise _error("BACKTEST_TYPED_OUTPUT_MISMATCH", "one_session_scope")
        summary = summarize_one_session(
            series,
            root_seed=protocol.semantic_root_seed,
            slice_id="FULL_MODEL_SET",
        )
        rolling_views = build_rolling_views(
            series,
            expected_targets,
            root_seed=protocol.semantic_root_seed,
        )
        regime_view = summarize_regimes(series, assignments)
        summary_by_scope[scope_key] = summary
        rows_by_scope[scope_key] = series.rows
        coverage = summary.coverage
        primary = coverage.lr_uc_screen
        summaries.append(
            _evidence_record(
                AggregateEvidenceSourceKind.ONE_SESSION_SUMMARY_COVERAGE_DIAGNOSTICS,
                _scope_from_series(series, metric_id="COVERAGE_EXCEPTION_RATE"),
                {
                    "observed_coverage_rate": coverage.observed_coverage_rate,
                    "observation_count": coverage.observation_count,
                    "coverage_interval_lower": coverage.coverage_interval.lower,
                    "coverage_interval_upper": coverage.coverage_interval.upper,
                    "lr_uc_monte_carlo_standard_error": (primary.monte_carlo_standard_error),
                    "lr_uc_p_value": primary.p_value,
                    "lr_uc_classification": primary.classification.value,
                },
            )
        )
        for screen in (
            coverage.lr_uc_screen,
            coverage.lr_ind_screen,
            coverage.lr_cc_screen,
            summary.z2_screen,
        ):
            summaries.append(
                _evidence_record(
                    AggregateEvidenceSourceKind.ONE_SESSION_PRIMARY_MONTE_CARLO_SCREEN,
                    _scope_from_series(series, metric_id=screen.statistic_id),
                    _screen_output(screen, series.observation_count),
                )
            )
        summaries.append(
            _evidence_record(
                AggregateEvidenceSourceKind.ONE_SESSION_SCORE_SUMMARY,
                _scope_from_series(series, metric_id="SCORE_SUMMARY"),
                {
                    "quantile_score_mean": summary.scores.quantile_score_mean,
                    "fz0_score_mean": summary.scores.fz0_score_mean,
                    "z1": summary.scores.z1,
                    "z2": summary.scores.z2,
                    "es_reason_code": _code_value(summary.scores.es_reason_code),
                    "observation_count": series.observation_count,
                },
            )
        )
        severity = summary.severity
        summaries.append(
            _evidence_record(
                AggregateEvidenceSourceKind.ONE_SESSION_SEVERITY_SUMMARY,
                _scope_from_series(series, metric_id="SEVERITY_SUMMARY"),
                {
                    "exception_count": severity.exception_count,
                    "longest_exception_run": severity.longest_exception_run,
                    "excess_loss_mean": severity.excess_loss_mean,
                    "breach_ratio_mean": severity.breach_ratio_mean,
                    "reason_codes": tuple(code.value for code in severity.reason_codes),
                    "observation_count": series.observation_count,
                },
            )
        )
        for view in rolling_views:
            windows = view.windows
            if not windows:
                rolling_records.append(
                    _evidence_record(
                        AggregateEvidenceSourceKind.ROLLING_VIEW_NO_COMPLETE_WINDOW,
                        _scope_from_series(
                            series,
                            metric_id=f"ROLLING_COVERAGE_RATE_{view.window_size}",
                            slice_type="ROLLING_WINDOW",
                            slice_id=f"WINDOW_{view.window_size}",
                        ),
                        {
                            "window_size": view.window_size,
                            "first_expected_session": expected_targets[0].target_session,
                            "last_expected_session": expected_targets[-1].target_session,
                            "reason_code": "BACKTEST_ROLLING_WINDOW_INCOMPLETE",
                            "observation_count": series.observation_count,
                        },
                    )
                )
            for window in windows:
                metrics = window.metrics
                diagnostics = None if metrics is None else metrics.coverage_diagnostics
                rolling_records.append(
                    _evidence_record(
                        AggregateEvidenceSourceKind.ROLLING_WINDOW_RESULT,
                        _scope_from_series(
                            series,
                            metric_id=f"ROLLING_COVERAGE_RATE_{view.window_size}",
                            slice_type="ROLLING_WINDOW",
                            slice_id=f"WINDOW_{view.window_size}",
                        ),
                        {
                            "window_size": window.window_size,
                            "window_start_session": window.window_start_session,
                            "window_end_session": window.window_end_session,
                            "availability": window.availability.value,
                            "reason_code": _code_value(window.reason_code),
                            "observed_coverage_rate": (
                                None if metrics is None else metrics.observed_coverage_rate
                            ),
                            "effective_observation_count": (window.effective_observation_count),
                            "coverage_interval_lower": (
                                None if diagnostics is None else diagnostics.coverage_interval.lower
                            ),
                            "coverage_interval_upper": (
                                None if diagnostics is None else diagnostics.coverage_interval.upper
                            ),
                        },
                    )
                )
        for cell in regime_view.cells:
            interval = cell.coverage_interval
            regime_records.append(
                _evidence_record(
                    AggregateEvidenceSourceKind.REGIME_CELL_SUMMARY,
                    _scope_from_series(
                        series,
                        metric_id="REGIME_COVERAGE_RATE",
                        slice_type="REGIME",
                        slice_id=cell.regime.value,
                    ),
                    {
                        "regime": cell.regime.value,
                        "regime_definition_id": regime_view.regime_definition_id,
                        "availability": cell.availability.value,
                        "reason_code": _code_value(cell.reason_code),
                        "observed_coverage_rate": cell.observed_coverage_rate,
                        "observation_count": cell.observation_count,
                        "coverage_interval_lower": (None if interval is None else interval.lower),
                        "coverage_interval_upper": (None if interval is None else interval.upper),
                        "evidence_classification": (
                            None if cell.evidence_class is None else cell.evidence_class.value
                        ),
                    },
                )
            )
        screens = (
            coverage.lr_uc_screen,
            coverage.lr_ind_screen,
            coverage.lr_cc_screen,
            summary.z2_screen,
        )
        bootstrap_records.extend(_screen_bootstrap_record(series, screen) for screen in screens)
        for estimates in (
            summary.quantile_uncertainty,
            summary.fz0_uncertainty,
            summary.z2_uncertainty,
        ):
            bootstrap_records.extend(
                _estimate_bootstrap_record(series, estimate) for estimate in estimates
            )

    scheduled_indices = tuple(range(len(protocol.origins)))
    vectors_by_confidence = {
        confidence: tuple(
            sorted(
                (row for row in ten_session_vectors if row.confidence_level == confidence),
                key=lambda row: row.expected_schedule_index,
            )
        )
        for confidence in TEN_SESSION_CONFIDENCE_LEVELS
    }
    ten_segmentations = {
        confidence: partition_ten_session_segments(scheduled_indices, vectors)
        for confidence, vectors in vectors_by_confidence.items()
    }
    resolved_comparisons: dict[str, PairedScoreComparison | TenSessionPairedScoreComparison] = {}
    one_families: dict[tuple[int, float, object], list[PairedScoreComparison]] = {}
    ten_families: dict[tuple[int, float, object], list[TenSessionPairedScoreComparison]] = {}
    for comparison in protocol.lock_spec.comparison_registry:
        if comparison.horizon_sessions == 1:
            candidate_rows = rows_by_scope.get(
                (
                    comparison.candidate_identity.model_id,
                    comparison.candidate_identity.evaluation_method.value,
                    comparison.confidence_level,
                ),
                (),
            )
            challenger_rows = rows_by_scope.get(
                (
                    comparison.challenger_identity.model_id,
                    comparison.challenger_identity.evaluation_method.value,
                    comparison.confidence_level,
                ),
                (),
            )
            if candidate_rows and challenger_rows:
                resolved = compare_paired_scores(
                    PairedScorePlan(
                        protocol=protocol,
                        comparison_id=comparison.comparison_id,
                        expected_schedule_indices=scheduled_indices,
                        candidate_rows=candidate_rows,
                        challenger_rows=challenger_rows,
                    ),
                    root_seed=protocol.semantic_root_seed,
                )
                resolved_comparisons[comparison.comparison_id] = resolved
                one_families.setdefault(
                    (
                        comparison.horizon_sessions,
                        comparison.confidence_level,
                        comparison.score_id,
                    ),
                    [],
                ).append(resolved)
        else:
            segmentation = ten_segmentations[comparison.confidence_level]
            if segmentation.inferential_origin_count >= MIN_TEN_SESSION_INFERENCE_ORIGINS:
                resolved_ten = compare_ten_session_paired_scores(
                    TenSessionPairedScorePlan(
                        protocol=protocol,
                        comparison_id=comparison.comparison_id,
                        segmentation=segmentation,
                    )
                )
                resolved_comparisons[comparison.comparison_id] = resolved_ten
                ten_families.setdefault(
                    (
                        comparison.horizon_sessions,
                        comparison.confidence_level,
                        comparison.score_id,
                    ),
                    [],
                ).append(resolved_ten)
    for (horizon, confidence, score_id), one_family in one_families.items():
        expected_family = protocol.lock_spec.comparison_family(
            horizon_sessions=horizon,
            confidence_level=confidence,
            score_id=score_id,
        )
        if len(one_family) == len(expected_family) and all(
            row.raw_p_value is not None for row in one_family
        ):
            adjusted = apply_holm_family(protocol, tuple(one_family))
            resolved_comparisons.update((row.comparison_id, row) for row in adjusted.comparisons)
    for (horizon, confidence, score_id), ten_family in ten_families.items():
        expected_family = protocol.lock_spec.comparison_family(
            horizon_sessions=horizon,
            confidence_level=confidence,
            score_id=score_id,
        )
        if len(ten_family) == len(expected_family):
            adjusted_ten = apply_ten_session_holm_family(protocol, tuple(ten_family))
            resolved_comparisons.update(
                (row.comparison_id, row) for row in adjusted_ten.comparisons
            )

    unavailable_reason = FindingCode("BACKTEST_PAIRED_SCORE_MINIMUM_NOT_MET")
    for comparison in protocol.lock_spec.comparison_registry:
        scope = _aggregate_scope(
            protocol_calculation_id=protocol_id,
            horizon_sessions=comparison.horizon_sessions,
            model_id=comparison.candidate_identity.model_id,
            evaluation_method=comparison.candidate_identity.evaluation_method.value,
            confidence_level=comparison.confidence_level,
            metric_id=comparison.comparison_id,
            slice_type="PAIRED_COMPARISON",
            slice_id=comparison.comparison_id,
        )
        comparison_identity = {
            "candidate_model_id": comparison.candidate_identity.model_id,
            "candidate_evaluation_method": (comparison.candidate_identity.evaluation_method.value),
            "challenger_model_id": comparison.challenger_identity.model_id,
            "challenger_evaluation_method": (
                comparison.challenger_identity.evaluation_method.value
            ),
            "score_id": comparison.score_id.value,
            "multiplicity_policy_id": protocol.lock_spec.multiplicity_policy_id,
        }
        output_values: dict[str, object]
        resolved_comparison = resolved_comparisons.get(comparison.comparison_id)
        if resolved_comparison is None:
            output_values = {
                **comparison_identity,
                "reason_code": unavailable_reason.value,
                "classification": "INSUFFICIENT_OR_SENSITIVE",
            }
            source_kind = AggregateEvidenceSourceKind.LOCKED_COMPARISON_INAPPLICABILITY
        elif type(resolved_comparison) is PairedScoreComparison:
            screen = resolved_comparison.screen
            output_values = {
                **comparison_identity,
                "availability": screen.availability.value,
                "reason_code": _code_value(screen.reason_code),
                "mean_difference": resolved_comparison.mean_difference,
                "common_observation_count": len(resolved_comparison.common_schedule_indices),
                "interval_lower": (
                    None
                    if screen.monte_carlo_interval is None
                    else screen.monte_carlo_interval.lower
                ),
                "interval_upper": (
                    None
                    if screen.monte_carlo_interval is None
                    else screen.monte_carlo_interval.upper
                ),
                "standard_error": screen.monte_carlo_standard_error,
                "raw_p_value": resolved_comparison.raw_p_value,
                "adjusted_p_value": resolved_comparison.adjusted_p_value,
                "classification": screen.classification.value,
            }
            source_kind = AggregateEvidenceSourceKind.ONE_SESSION_PAIRED_SCORE_COMPARISON
            candidate_series = next(
                series
                for series in one_session_series
                if series.model_id == comparison.candidate_identity.model_id
                and series.evaluation_method is comparison.candidate_identity.evaluation_method
                and series.confidence_level == comparison.confidence_level
            )
            comparison_screen_record = _screen_bootstrap_record(
                candidate_series,
                resolved_comparison.screen,
            )
            comparison_screen_record["scope"] = _scope_from_series(
                candidate_series,
                metric_id=(f"{comparison.comparison_id}_{resolved_comparison.screen.statistic_id}"),
                slice_type="PAIRED_COMPARISON",
                slice_id=comparison.comparison_id,
            )
            bootstrap_records.append(comparison_screen_record)
            for estimate in resolved_comparison.uncertainty:
                record = _estimate_bootstrap_record(candidate_series, estimate)
                record["scope"] = _scope_from_series(
                    candidate_series,
                    metric_id=(
                        f"{comparison.comparison_id}_{estimate.statistic_id}_"
                        f"{estimate.block_role.value}"
                    ),
                    slice_type="PAIRED_COMPARISON",
                    slice_id=comparison.comparison_id,
                )
                bootstrap_records.append(record)
        else:
            resolved_ten_comparison = cast(
                TenSessionPairedScoreComparison,
                resolved_comparison,
            )
            bootstrap = resolved_ten_comparison.bootstrap
            output_values = {
                **comparison_identity,
                "availability": ResultAvailability.AVAILABLE.value,
                "reason_code": None,
                "mean_difference": resolved_ten_comparison.mean_difference,
                "common_observation_count": len(resolved_ten_comparison.common_schedule_indices),
                "interval_lower": bootstrap.monte_carlo_interval.lower,
                "interval_upper": bootstrap.monte_carlo_interval.upper,
                "standard_error": bootstrap.bootstrap_standard_error,
                "raw_p_value": resolved_ten_comparison.raw_p_value,
                "adjusted_p_value": resolved_ten_comparison.adjusted_p_value,
                "classification": bootstrap.classification.value,
            }
            source_kind = AggregateEvidenceSourceKind.TEN_SESSION_PAIRED_SCORE_COMPARISON
            bootstrap_records.append(
                _evidence_record(
                    AggregateEvidenceSourceKind.TEN_SESSION_ADAPTIVE_BOOTSTRAP_EVIDENCE,
                    {
                        **scope,
                        "metric_id": f"{comparison.comparison_id}_{bootstrap.statistic_id}",
                    },
                    {
                        "statistic_id": bootstrap.statistic_id,
                        "stream_manifest_id": bootstrap.stream_manifest_id,
                        "requested_replication_count": bootstrap.requested_replication_count,
                        "used_replication_count": bootstrap.used_replication_count,
                        "exceedance_count": bootstrap.exceedance_count,
                        "requested_block_length": bootstrap.block_plan.requested_block_length,
                        "segment_count": bootstrap.segment_count,
                        "segment_manifest_id": bootstrap.segment_manifest_id,
                        "complete_origin_count": bootstrap.complete_origin_count,
                        "inferential_origin_count": bootstrap.inferential_origin_count,
                        "short_segment_count": bootstrap.short_segment_count,
                        "short_segment_lengths": bootstrap.short_segment_lengths,
                        "effective_block_lengths": bootstrap.effective_block_lengths,
                        "cap_reason_codes": tuple(
                            code.value for code in bootstrap.cap_reason_codes
                        ),
                        "distribution_checksum": bootstrap.distribution_checksum,
                        "stopping_reason": bootstrap.stopping_reason,
                        "observed_estimate": bootstrap.observed_estimate,
                        "interval_lower": bootstrap.interval_lower,
                        "interval_upper": bootstrap.interval_upper,
                        "bootstrap_standard_error": bootstrap.bootstrap_standard_error,
                        "p_value": bootstrap.p_value,
                        "adjusted_p_value": resolved_ten_comparison.adjusted_p_value,
                        "classification": bootstrap.classification.value,
                    },
                )
            )
        score_records.append(
            _evidence_record(
                source_kind,
                scope,
                output_values,
            )
        )

    ten_candidates = {
        row.evaluation_method.value: row
        for row in protocol.lock_spec.candidate_registry
        if row.horizon_sessions == 10
    }
    for confidence in vectors_by_confidence:
        segmentation = ten_segmentations[confidence]
        cohorts = build_ten_session_cohorts(segmentation)
        assessment = classify_ten_session_evidence(segmentation.inferential_origin_count, cohorts)
        for cohort in cohorts:
            for side, method in (
                (BootstrapSide.FHS, "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D"),
                (BootstrapSide.DIRECT_HS, "DIRECT_HISTORICAL_10D_CONTROL"),
            ):
                candidate = ten_candidates[method]
                sensitivity = cohort.fhs if side is BootstrapSide.FHS else cohort.direct_hs
                complete_runs = _runs_with_step(cohort.complete_indices, 10)
                cohort_records.append(
                    _evidence_record(
                        AggregateEvidenceSourceKind.TEN_SESSION_COHORT_MODEL_SENSITIVITY,
                        _aggregate_scope(
                            protocol_calculation_id=protocol_id,
                            horizon_sessions=10,
                            model_id=candidate.model_id,
                            evaluation_method=candidate.evaluation_method.value,
                            confidence_level=confidence,
                            metric_id="TEN_SESSION_COHORT_COVERAGE_RATE",
                            slice_type="COHORT",
                            slice_id=f"COHORT_{cohort.cohort_index}",
                        ),
                        {
                            "cohort_index": cohort.cohort_index,
                            "scheduled_origin_count": len(cohort.scheduled_indices),
                            "complete_origin_count": len(cohort.complete_indices),
                            "gap_count": len(cohort.gap_indices),
                            "gap_run_count": len(cohort.gap_run_lengths),
                            "gap_run_lengths": cohort.gap_run_lengths,
                            "longest_contiguous_segment": max(
                                (len(run) for run in complete_runs), default=0
                            ),
                            "evidence_tier": assessment.published_tier.value,
                            "tier_cap_reason_code": _code_value(assessment.tier_cap_reason_code),
                            "availability": (
                                ResultAvailability.NOT_APPLICABLE.value
                                if sensitivity is None
                                else ResultAvailability.AVAILABLE.value
                            ),
                            "reason_code": (
                                "TEN_SESSION_EMPTY_COHORT" if sensitivity is None else None
                            ),
                            "exception_rate": (
                                None if sensitivity is None else sensitivity.exception_rate
                            ),
                            "observation_count": (
                                0 if sensitivity is None else sensitivity.observation_count
                            ),
                            "cp95_lower": (None if sensitivity is None else sensitivity.cp95_lower),
                            "cp95_upper": (None if sensitivity is None else sensitivity.cp95_upper),
                        },
                    )
                )

    failure_counts: dict[str, int] = {}
    for row in observation_table.rows:
        for code in cast(tuple[str, ...], row["reason_codes"]):
            failure_counts[code] = failure_counts.get(code, 0) + 1
    if not failure_counts:
        failure_counts["NO_FAILURE"] = 0
    first_candidate = protocol.lock_spec.candidate_registry[0]
    for code, count in sorted(failure_counts.items()):
        failure_records.append(
            _evidence_record(
                AggregateEvidenceSourceKind.OBSERVATION_FAILURE_REASON_REDUCTION,
                _aggregate_scope(
                    protocol_calculation_id=protocol_id,
                    horizon_sessions=first_candidate.horizon_sessions,
                    model_id=first_candidate.model_id,
                    evaluation_method=first_candidate.evaluation_method.value,
                    confidence_level=ONE_SESSION_CONFIDENCE_LEVELS[-1],
                    metric_id="FAILURE_COUNT",
                    slice_type="OVERALL",
                    slice_id="ALL",
                ),
                {"failure_reason_code": code, "failure_count": count},
            )
        )

    families = {
        EvaluationResultTableName.SUMMARY.value: summaries,
        EvaluationResultTableName.ROLLING.value: rolling_records,
        EvaluationResultTableName.REGIME.value: regime_records,
        EvaluationResultTableName.SCORE_COMPARISON.value: score_records,
        EvaluationResultTableName.BOOTSTRAP_EVIDENCE.value: bootstrap_records,
        EvaluationResultTableName.COHORT.value: cohort_records,
        EvaluationResultTableName.FAILURE_COUNT.value: failure_records,
    }
    if any(not rows for rows in families.values()):
        raise _error("BACKTEST_AGGREGATE_EVIDENCE_INVALID", "empty_family")
    evidence = {
        "evidence_policy_id": AGGREGATE_CALCULATION_EVIDENCE_POLICY_ID,
        "families": families,
    }
    aggregate_rows = project_evaluation_aggregate_rows(evidence)
    tables = (
        observation_table,
        *tuple(
            _build_evaluation_result_table(name, aggregate_rows[name])
            for name in EvaluationResultTableName
            if name is not EvaluationResultTableName.OBSERVATION
        ),
    )
    return BacktestEvaluationResult(
        protocol,
        tables,
        evidence,
        _token=_RESULT_FACTORY_TOKEN,
    )


def _require_bootstrap_result_row(row: EvaluationResultRow) -> None:
    purpose_value = row["stream_purpose"]
    try:
        purpose = BacktestStreamPurpose(cast(str, purpose_value))
    except (TypeError, ValueError):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "stream_purpose") from None
    if purpose is BacktestStreamPurpose.BOUNDARY_RANDOMIZATION:
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "stream_purpose")
    requested = row["requested_replication_count"]
    used = row["used_replication_count"]
    if type(requested) is not int or type(used) is not int or not 0 <= used <= requested:
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "replication_count")
    ladder = (
        FINITE_LR_REPLICATION_LADDER
        if purpose
        in {
            BacktestStreamPurpose.BERNOULLI_BOOTSTRAP,
            BacktestStreamPurpose.CONDITIONAL_INDEPENDENCE_PERMUTATION,
        }
        else SCORE_REPLICATION_LADDER
    )
    if requested not in {0, *ladder} or used not in {0, *ladder}:
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "replication_ladder")
    block_length = row["block_length"]
    if (
        purpose
        in {
            BacktestStreamPurpose.BERNOULLI_BOOTSTRAP,
            BacktestStreamPurpose.CONDITIONAL_INDEPENDENCE_PERMUTATION,
        }
        and block_length is not None
    ):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "block_length")
    if purpose is BacktestStreamPurpose.STATIONARY_BOOTSTRAP and (
        (used > 0 and (type(block_length) is not int or block_length < 1))
        or (used == 0 and block_length is not None)
    ):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "block_length")
    if purpose is BacktestStreamPurpose.SEGMENTED_STATIONARY_BOOTSTRAP and (
        type(block_length) is not int or block_length < 5
    ):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "block_length")
    complete = row["complete_origin_count"]
    inferential = row["inferential_origin_count"]
    short = row["short_segment_count"]
    short_lengths = row["short_segment_lengths"]
    if (
        type(complete) is not int
        or type(inferential) is not int
        or type(short) is not int
        or type(short_lengths) is not tuple
        or not 0 <= inferential <= complete
        or short != complete - inferential
        or short != sum(cast(tuple[int, ...], short_lengths))
    ):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "segment_counts")
    manifest = row["stream_manifest_id"]
    checksum = row["distribution_checksum"]
    if (used == 0 and (manifest is not None or checksum is not None)) or (
        used > 0
        and (
            type(manifest) is not str
            or _SHA256_ID.fullmatch(manifest) is None
            or type(checksum) is not str
            or _SHA256_ID.fullmatch(checksum) is None
        )
    ):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "bootstrap_digest")
    exceedance = row["exceedance_count"]
    inferential_p_value = row["p_value"]
    if (
        (used == 0 and exceedance is not None)
        or (
            used > 0
            and inferential_p_value is not None
            and (type(exceedance) is not int or not 0 <= exceedance <= used)
        )
        or (used > 0 and inferential_p_value is None and exceedance is not None)
    ):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "exceedance_count")
    segmented = purpose is BacktestStreamPurpose.SEGMENTED_STATIONARY_BOOTSTRAP
    if (
        segmented
        and (
            type(row["segment_count"]) is not int
            or row["segment_count"] < 0
            or (
                row["segment_count"] > 0
                and (
                    type(row["segment_manifest_id"]) is not str
                    or _SHA256_ID.fullmatch(row["segment_manifest_id"]) is None
                )
            )
        )
    ) or (
        not segmented
        and any(
            (
                row["segment_count"] != 0,
                row["segment_manifest_id"] is not None,
                complete != 0,
                inferential != 0,
                short != 0,
                row["short_segment_lengths"] != (),
                row["effective_block_lengths"] != (),
                row["cap_reason_codes"] != (),
            )
        )
    ):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "segment_evidence")


def _require_aggregate_values(row: EvaluationResultRow) -> None:
    try:
        availability = ResultAvailability(cast(str, row["availability"]))
    except (TypeError, ValueError):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "availability") from None
    count = row["observation_count"]
    lower = row["interval_lower"]
    upper = row["interval_upper"]
    standard_error = row["standard_error"]
    p_value = row["p_value"]
    adjusted = row["adjusted_p_value"]
    if (
        type(count) is not int
        or count < 0
        or (lower is not None and type(lower) is not float)
        or (upper is not None and type(upper) is not float)
        or (type(lower) is float and type(upper) is float and lower > upper)
        or (
            standard_error is not None
            and (type(standard_error) is not float or standard_error < 0.0)
        )
        or any(
            value is not None and (type(value) is not float or not 0.0 <= value <= 1.0)
            for value in (p_value, adjusted)
        )
        or (
            availability is ResultAvailability.AVAILABLE
            and row["estimate"] is None
            and row["reason_code"] is None
        )
        or (availability is not ResultAvailability.AVAILABLE and row["reason_code"] is None)
    ):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "aggregate_values")


def _runs_with_step(indices: tuple[int, ...], step: int) -> tuple[tuple[int, ...], ...]:
    if not indices:
        return ()
    output: list[list[int]] = [[indices[0]]]
    for index in indices[1:]:
        if index == output[-1][-1] + step:
            output[-1].append(index)
        else:
            output.append([index])
    return tuple(tuple(row) for row in output)


def _require_result_aggregate_tables(
    protocol: BacktestProtocolGraph,
    tables: Mapping[EvaluationResultTableName, EvaluationResultTable],
) -> None:
    candidates = {
        (row.horizon_sessions, row.model_id, row.evaluation_method.value): row
        for row in protocol.lock_spec.candidate_registry
    }
    for table_name in EvaluationResultTableName:
        if table_name is EvaluationResultTableName.OBSERVATION:
            continue
        for row in tables[table_name].rows:
            candidate_key = (
                row["horizon_sessions"],
                row["model_id"],
                row["evaluation_method"],
            )
            confidence = row["confidence_level"]
            expected_confidences = (
                ONE_SESSION_CONFIDENCE_LEVELS
                if row["horizon_sessions"] == 1
                else TEN_SESSION_CONFIDENCE_LEVELS
            )
            if candidate_key not in candidates or confidence not in expected_confidences:
                raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "aggregate_scope")
            if table_name is not EvaluationResultTableName.FAILURE_COUNT:
                _require_aggregate_values(row)

    rolling_rows = tables[EvaluationResultTableName.ROLLING].rows
    if any(
        row["horizon_sessions"] != 1
        or row["window_size"] not in ROLLING_WINDOWS
        or type(row["window_start_session"]) is not date
        or type(row["window_end_session"]) is not date
        or row["window_start_session"] > row["window_end_session"]
        for row in rolling_rows
    ):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "rolling")

    regime_rows = tables[EvaluationResultTableName.REGIME].rows
    if any(
        row["horizon_sessions"] != 1
        or row["regime_definition_id"] != protocol.lock_spec.regime_policy_id
        or row["regime"] not in {value.value for value in VolatilityRegime}
        for row in regime_rows
    ):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "regime_policy_id")

    score_rows = tables[EvaluationResultTableName.SCORE_COMPARISON].rows
    actual_comparisons: dict[tuple[int, float, str, str, str, str, str], EvaluationResultRow] = {
        (
            cast(int, row["horizon_sessions"]),
            cast(float, row["confidence_level"]),
            cast(str, row["candidate_model_id"]),
            cast(str, row["candidate_evaluation_method"]),
            cast(str, row["challenger_model_id"]),
            cast(str, row["challenger_evaluation_method"]),
            cast(str, row["score_id"]),
        ): row
        for row in score_rows
    }
    expected_comparisons = {
        (
            comparison.horizon_sessions,
            comparison.confidence_level,
            comparison.candidate_identity.model_id,
            comparison.candidate_identity.evaluation_method.value,
            comparison.challenger_identity.model_id,
            comparison.challenger_identity.evaluation_method.value,
            comparison.score_id.value,
        ): comparison
        for comparison in protocol.lock_spec.comparison_registry
    }
    if set(actual_comparisons) != set(expected_comparisons):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "comparison_registry")
    for key, row in actual_comparisons.items():
        comparison = expected_comparisons[key]
        if (
            row["model_id"] != comparison.candidate_identity.model_id
            or row["evaluation_method"] != comparison.candidate_identity.evaluation_method.value
            or row["metric_id"] != comparison.comparison_id
            or row["slice_type"] != "PAIRED_COMPARISON"
            or row["slice_id"] != comparison.comparison_id
            or row["multiplicity_policy_id"] != protocol.lock_spec.multiplicity_policy_id
        ):
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "comparison_registry")

    required_bootstrap_policies = set(protocol.lock_spec.bootstrap_policy_ids)
    purpose_policy = {
        BacktestStreamPurpose.BERNOULLI_BOOTSTRAP: FINITE_BERNOULLI_POLICY_ID,
        BacktestStreamPurpose.CONDITIONAL_INDEPENDENCE_PERMUTATION: (
            CONDITIONAL_PERMUTATION_POLICY_ID
        ),
        BacktestStreamPurpose.STATIONARY_BOOTSTRAP: STATIONARY_BOOTSTRAP_POLICY_ID,
        BacktestStreamPurpose.SEGMENTED_STATIONARY_BOOTSTRAP: OVERLAP_POLICY_ID,
    }
    for row in tables[EvaluationResultTableName.BOOTSTRAP_EVIDENCE].rows:
        _require_bootstrap_result_row(row)
        purpose = BacktestStreamPurpose(cast(str, row["stream_purpose"]))
        if purpose_policy[purpose] not in required_bootstrap_policies or (
            purpose is BacktestStreamPurpose.SEGMENTED_STATIONARY_BOOTSTRAP
        ) != (row["horizon_sessions"] == 10):
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "bootstrap_policy")

    observation_rows = tables[EvaluationResultTableName.OBSERVATION].rows
    complete_ten_indices = tuple(
        index
        for index in range(len(protocol.origins))
        if sum(
            row["evaluation_disposition"] == EvaluationDisposition.INCLUDED.value
            for row in observation_rows
            if row["horizon_sessions"] == 10 and row["expected_schedule_index"] == index
        )
        == 4
    )
    cohort_groups: dict[tuple[object, ...], list[EvaluationResultRow]] = {}
    for row in tables[EvaluationResultTableName.COHORT].rows:
        cohort_key = (
            row["model_id"],
            row["evaluation_method"],
            row["confidence_level"],
            row["metric_id"],
        )
        cohort_groups.setdefault(cohort_key, []).append(row)
    for rows in cohort_groups.values():
        by_index = {cast(int, row["cohort_index"]): row for row in rows}
        if set(by_index) != set(range(10)):
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "cohort_coverage")
        for cohort_index, row in by_index.items():
            scheduled = tuple(
                origin.expected_schedule_index
                for origin in protocol.origins
                if origin.cohort_index == cohort_index
            )
            complete = tuple(index for index in scheduled if index in complete_ten_indices)
            gaps = tuple(index for index in scheduled if index not in complete_ten_indices)
            gap_runs = _runs_with_step(gaps, 10)
            complete_runs = _runs_with_step(complete, 10)
            if (
                row["horizon_sessions"] != 10
                or row["slice_type"] != "COHORT"
                or row["slice_id"] != f"COHORT_{cohort_index}"
                or row["scheduled_origin_count"] != len(scheduled)
                or row["complete_origin_count"] != len(complete)
                or row["gap_count"] != len(gaps)
                or row["gap_run_count"] != len(gap_runs)
                or row["gap_run_lengths"] != tuple(len(run) for run in gap_runs)
                or row["longest_contiguous_segment"]
                != max((len(run) for run in complete_runs), default=0)
            ):
                raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "cohort_counts")

    expected_failures: dict[str, int] = {}
    for row in observation_rows:
        for code in cast(tuple[str, ...], row["reason_codes"]):
            expected_failures[code] = expected_failures.get(code, 0) + 1
    if not expected_failures:
        expected_failures = {"NO_FAILURE": 0}
    failure_rows = tables[EvaluationResultTableName.FAILURE_COUNT].rows
    actual_failures = {
        cast(str, row["failure_reason_code"]): cast(int, row["failure_count"])
        for row in failure_rows
    }
    if (
        len(actual_failures) != len(failure_rows)
        or actual_failures != expected_failures
        or any(value < 0 for value in actual_failures.values())
    ):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "failure_counts")


@dataclass(frozen=True, slots=True, init=False)
class ForecastEvaluationSource:
    """One exact expected forecast child, including a terminal no-package failure."""

    identity: ForecastIdentity
    status: ForecastStatus
    package_reference: ExactSealedPackageReference | None
    failure_code: FailureCode | None
    risk_cell_identities: tuple[ForecastRiskCellIdentity, ...]

    def __init__(
        self,
        *,
        identity: object,
        status: object,
        package_reference: object = None,
        failure_code: object = None,
    ) -> None:
        if type(identity) is not ForecastIdentity or type(status) is not ForecastStatus:
            raise _error("BACKTEST_EVALUATION_CHILD_REFERENCE_MISMATCH", "forecast_identity")
        checked_failure = failure_code
        if checked_failure is not None and type(checked_failure) is not FailureCode:
            raise _error("BACKTEST_EVALUATION_CHILD_REFERENCE_MISMATCH", "failure_code")
        if (
            package_reference is not None
            and type(package_reference) is not ExactSealedPackageReference
        ):
            raise _error("BACKTEST_EVALUATION_CHILD_REFERENCE_MISMATCH", "package_reference")
        reference = package_reference
        if status is ForecastStatus.AVAILABLE:
            if reference is None or checked_failure is not None:
                raise _error("BACKTEST_EVALUATION_CHILD_REFERENCE_MISMATCH", "forecast_status")
            if reference.attempt_status not in _SUCCESS_ATTEMPTS:
                raise _error("BACKTEST_EVALUATION_CHILD_REFERENCE_MISMATCH", "attempt_status")
        else:
            if checked_failure is None:
                raise _error("BACKTEST_EVALUATION_CHILD_REFERENCE_MISMATCH", "failure_code")
            expected_attempt = (
                AttemptStatus.CANCELLED
                if status is ForecastStatus.CANCELLED
                else AttemptStatus.FAILED
            )
            if reference is not None and reference.attempt_status is not expected_attempt:
                raise _error("BACKTEST_EVALUATION_CHILD_REFERENCE_MISMATCH", "attempt_status")
        if reference is not None:
            _require_schema(reference, "backtest-forecast")
            if (
                reference.run_type is not RunType.BACKTEST_FORECAST
                or reference.domain_identity_id != identity.identity_id
                or reference.protocol_calculation_id != identity.schedule.protocol_calculation_id
            ):
                raise _error("BACKTEST_EVALUATION_CHILD_REFERENCE_MISMATCH", "forecast_package")
        confidence_levels = (
            ONE_SESSION_CONFIDENCE_LEVELS
            if identity.schedule.horizon_sessions == 1
            else TEN_SESSION_CONFIDENCE_LEVELS
        )
        cells = tuple(
            ForecastRiskCellIdentity(
                forecast=identity,
                confidence_level=confidence,
                risk_measure=measure,
            )
            for confidence in confidence_levels
            for measure in (BacktestRiskMeasure.VAR, BacktestRiskMeasure.ES)
            if not (
                measure is BacktestRiskMeasure.ES
                and (
                    confidence == 0.95
                    or (identity.schedule.horizon_sessions == 10 and confidence == 0.99)
                )
            )
        )
        object.__setattr__(self, "identity", identity)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "package_reference", reference)
        object.__setattr__(self, "failure_code", checked_failure)
        object.__setattr__(self, "risk_cell_identities", cells)

    @property
    def domain_key(self) -> tuple[int, int, str, str]:
        schedule = self.identity.schedule
        return (
            schedule.horizon_sessions,
            schedule.expected_schedule_index,
            self.identity.model_id,
            self.identity.evaluation_method.value,
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "domain_key": self.identity.canonical_payload(),
            "failure_code": None if self.failure_code is None else self.failure_code.value,
            "package_reference": (
                None
                if self.package_reference is None
                else self.package_reference.canonical_payload()
            ),
            "risk_cell_identity_ids": [row.identity_id for row in self.risk_cell_identities],
            "status": self.status.value,
        }


@dataclass(frozen=True, slots=True, init=False)
class RealizationEvaluationSource:
    """One exact realization slot, retaining pending/pre-calculation failure truth."""

    identity: RealizationIdentity
    status: RealizationStatus
    package_reference: ExactSealedPackageReference | None
    failure_code: FailureCode | None

    def __init__(
        self,
        *,
        identity: object,
        status: object,
        package_reference: object = None,
        failure_code: object = None,
    ) -> None:
        if type(identity) is not RealizationIdentity or type(status) is not RealizationStatus:
            raise _error("BACKTEST_EVALUATION_CHILD_REFERENCE_MISMATCH", "realization_identity")
        checked_failure = failure_code
        if checked_failure is not None and type(checked_failure) is not FailureCode:
            raise _error("BACKTEST_EVALUATION_CHILD_REFERENCE_MISMATCH", "failure_code")
        if (
            package_reference is not None
            and type(package_reference) is not ExactSealedPackageReference
        ):
            raise _error("BACKTEST_EVALUATION_CHILD_REFERENCE_MISMATCH", "package_reference")
        reference = package_reference
        if status is RealizationStatus.AVAILABLE:
            if (
                reference is None
                or reference.attempt_status not in _SUCCESS_ATTEMPTS
                or checked_failure is not None
            ):
                raise _error("BACKTEST_EVALUATION_CHILD_REFERENCE_MISMATCH", "realization_status")
        elif status is RealizationStatus.PENDING:
            if reference is not None or checked_failure != FailureCode("REALIZATION_PENDING"):
                raise _error("BACKTEST_EVALUATION_CHILD_REFERENCE_MISMATCH", "realization_status")
        elif checked_failure is None or (
            reference is not None
            and reference.attempt_status not in {AttemptStatus.FAILED, AttemptStatus.CANCELLED}
        ):
            raise _error("BACKTEST_EVALUATION_CHILD_REFERENCE_MISMATCH", "realization_status")
        if reference is not None:
            _require_schema(reference, "backtest-realization")
            if (
                reference.run_type is not identity.run_type
                or reference.domain_identity_id != identity.identity_id
                or reference.protocol_calculation_id != identity.schedule.protocol_calculation_id
            ):
                raise _error("BACKTEST_EVALUATION_CHILD_REFERENCE_MISMATCH", "realization_package")
        object.__setattr__(self, "identity", identity)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "package_reference", reference)
        object.__setattr__(self, "failure_code", checked_failure)

    @property
    def domain_key(self) -> tuple[int, int]:
        return (
            self.identity.schedule.horizon_sessions,
            self.identity.schedule.expected_schedule_index,
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "domain_key": self.identity.canonical_payload(),
            "failure_code": None if self.failure_code is None else self.failure_code.value,
            "package_reference": (
                None
                if self.package_reference is None
                else self.package_reference.canonical_payload()
            ),
            "status": self.status.value,
        }


@dataclass(frozen=True, slots=True)
class EvaluationObservation:
    identity: ObservationIdentity
    state: BacktestRowState

    @property
    def domain_key(self) -> tuple[int, int, str, str, float]:
        forecast = self.identity.forecast
        return (
            forecast.schedule.horizon_sessions,
            forecast.schedule.expected_schedule_index,
            forecast.model_id,
            forecast.evaluation_method.value,
            self.identity.confidence_level,
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "domain_key": self.identity.canonical_payload(),
            "evaluation_disposition": self.state.evaluation_disposition.value,
            "forecast_status": self.state.forecast_status.value,
            "realization_status": self.state.realization_status.value,
            "reason_codes": [row.value for row in self.state.reason_codes],
        }


@dataclass(frozen=True, slots=True)
class EvaluationScopeCounts:
    horizon_sessions: int
    model_id: str
    evaluation_method: str
    confidence_level: float
    scheduled_count: int
    included_count: int
    pending_count: int
    terminal_failed_count: int

    def canonical_payload(self) -> dict[str, object]:
        return {
            "confidence_level": self.confidence_level,
            "evaluation_method": self.evaluation_method,
            "horizon_sessions": self.horizon_sessions,
            "included_count": self.included_count,
            "model_id": self.model_id,
            "pending_count": self.pending_count,
            "scheduled_count": self.scheduled_count,
            "terminal_failed_count": self.terminal_failed_count,
        }


@dataclass(frozen=True, slots=True)
class CommonScheduleCounts:
    horizon_sessions: int
    scheduled_indices: tuple[int, ...]
    complete_indices: tuple[int, ...]
    gap_run_lengths: tuple[int, ...]
    longest_contiguous_segment: int

    @property
    def scheduled_count(self) -> int:
        return len(self.scheduled_indices)

    @property
    def complete_count(self) -> int:
        return len(self.complete_indices)

    @property
    def gap_count(self) -> int:
        return self.scheduled_count - self.complete_count

    def canonical_payload(self) -> dict[str, object]:
        return {
            "complete_indices": list(self.complete_indices),
            "gap_count": self.gap_count,
            "gap_run_lengths": list(self.gap_run_lengths),
            "horizon_sessions": self.horizon_sessions,
            "longest_contiguous_segment": self.longest_contiguous_segment,
            "scheduled_indices": list(self.scheduled_indices),
        }


def _runs(indices: tuple[int, ...]) -> tuple[tuple[int, ...], ...]:
    if not indices:
        return ()
    output: list[list[int]] = [[indices[0]]]
    for index in indices[1:]:
        if index == output[-1][-1] + 1:
            output[-1].append(index)
        else:
            output.append([index])
    return tuple(tuple(row) for row in output)


def _common_counts(
    horizon: int,
    origin_count: int,
    observations: tuple[EvaluationObservation, ...],
    scope_count: int,
) -> CommonScheduleCounts:
    scheduled = tuple(range(origin_count))
    included_by_index: dict[int, int] = {index: 0 for index in scheduled}
    for row in observations:
        if (
            row.identity.forecast.schedule.horizon_sessions == horizon
            and row.state.evaluation_disposition is EvaluationDisposition.INCLUDED
        ):
            included_by_index[row.identity.forecast.schedule.expected_schedule_index] += 1
    complete = tuple(index for index in scheduled if included_by_index[index] == scope_count)
    gaps = tuple(index for index in scheduled if index not in complete)
    complete_runs = _runs(complete)
    return CommonScheduleCounts(
        horizon_sessions=horizon,
        scheduled_indices=scheduled,
        complete_indices=complete,
        gap_run_lengths=tuple(len(row) for row in _runs(gaps)),
        longest_contiguous_segment=max((len(row) for row in complete_runs), default=0),
    )


def _positive_zero(value: float) -> float:
    return 0.0 if value == 0.0 else value


def _require_result_observations(
    protocol: BacktestProtocolGraph,
    result: BacktestEvaluationResult,
    observations: Mapping[tuple[int, int, str, str, float], EvaluationObservation],
    forecasts: Mapping[tuple[int, int, str, str], ForecastEvaluationSource],
    realizations: Mapping[tuple[int, int], RealizationEvaluationSource],
) -> None:
    result_rows = result.table(EvaluationResultTableName.OBSERVATION).rows
    by_key = {
        (
            cast(int, row["horizon_sessions"]),
            cast(int, row["expected_schedule_index"]),
            cast(str, row["model_id"]),
            cast(str, row["evaluation_method"]),
            cast(float, row["confidence_level"]),
        ): row
        for row in result_rows
    }
    if len(by_key) != len(result_rows) or set(by_key) != set(observations):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "observation_coverage")
    targets = {
        (row.identity.horizon_sessions, row.identity.expected_schedule_index): row.target_session
        for row in protocol.schedule_rows
    }
    financial_fields = (
        "raw_var",
        "public_var",
        "raw_es",
        "public_es",
        "scoring_pnl",
        "realized_loss",
        "predictive_mass_above",
        "predictive_mass_at",
        "predictive_boundary_weight",
        "boundary_uniform",
        "boundary_stream_manifest_id",
        "model_exception",
        "inclusive_exception",
        "public_limit_breach",
        "coverage_exception",
        "excess_loss",
        "loss_to_var_ratio",
        "quantile_score",
        "fz0_score",
        "boundary_tail_weight",
        "z2_term",
    )
    for key, row in by_key.items():
        observation = observations[key]
        forecast = forecasts[key[:4]]
        realization = realizations[key[:2]]
        forecast_reference = forecast.package_reference
        realization_reference = realization.package_reference
        if (
            row["target_session"] != targets[key[:2]]
            or row["forecast_status"] != observation.state.forecast_status.value
            or row["realization_status"] != observation.state.realization_status.value
            or row["evaluation_disposition"] != observation.state.evaluation_disposition.value
            or row["reason_codes"] != tuple(code.value for code in observation.state.reason_codes)
            or (
                forecast_reference is not None
                and (
                    row["forecast_calculation_id"] != forecast_reference.calculation_id
                    or row["forecast_attempt_id"] != forecast_reference.attempt_id
                )
            )
            or (
                realization_reference is None
                and (
                    row["realization_calculation_id"] is not None
                    or row["realization_attempt_id"] is not None
                )
            )
            or (
                realization_reference is not None
                and (
                    row["realization_calculation_id"] != realization_reference.calculation_id
                    or row["realization_attempt_id"] != realization_reference.attempt_id
                )
            )
        ):
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "observation_lineage")
        if observation.state.evaluation_disposition is not EvaluationDisposition.INCLUDED:
            if any(row[field] is not None for field in financial_fields):
                raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "excluded_observation_values")
            continue
        _require_scored_result_row(row, forecast)


def _require_scored_result_row(
    row: EvaluationResultRow,
    forecast: ForecastEvaluationSource,
) -> None:
    required_float_fields = (
        "raw_var",
        "public_var",
        "scoring_pnl",
        "realized_loss",
        "predictive_mass_above",
        "predictive_mass_at",
        "excess_loss",
        "quantile_score",
    )
    if any(type(row[field]) is not float for field in required_float_fields) or any(
        type(row[field]) is not bool
        for field in (
            "model_exception",
            "inclusive_exception",
            "public_limit_breach",
            "coverage_exception",
        )
    ):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "scored_observation")
    raw_var = cast(float, row["raw_var"])
    public_var = cast(float, row["public_var"])
    pnl = cast(float, row["scoring_pnl"])
    loss = cast(float, row["realized_loss"])
    confidence = cast(float, row["confidence_level"])
    p = 1.0 - confidence
    mass_above = cast(float, row["predictive_mass_above"])
    mass_at = cast(float, row["predictive_mass_at"])
    weight = row["predictive_boundary_weight"]
    if (
        loss != _positive_zero(-pnl)
        or public_var != max(0.0, raw_var)
        or not 0.0 <= mass_above <= 1.0
        or not 0.0 <= mass_at <= 1.0
        or mass_above + mass_at > 1.0 + 1e-12
        or mass_above > p + 1e-12
        or p > mass_above + mass_at + 1e-12
    ):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "source_values")
    if mass_at == 0.0:
        if weight is not None:
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "predictive_boundary_weight")
        resolved_weight = 0.0
    else:
        if type(weight) is not float:
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "predictive_boundary_weight")
        resolved_weight = weight
        if (
            not 0.0 <= resolved_weight <= 1.0
            or abs(resolved_weight - (p - mass_above) / mass_at) > 1e-12
        ):
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "predictive_boundary_weight")
    model_exception = loss > raw_var
    inclusive_exception = loss >= raw_var
    public_limit_breach = loss > public_var
    tie = loss == raw_var
    boundary_uniform = row["boundary_uniform"]
    boundary_manifest = row["boundary_stream_manifest_id"]
    if mass_at == 0.0:
        if boundary_uniform is not None or boundary_manifest is not None:
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "boundary_evidence")
        coverage_exception = model_exception
    else:
        if (
            type(boundary_uniform) is not float
            or not 0.0 <= boundary_uniform < 1.0
            or type(boundary_manifest) is not str
            or _SHA256_ID.fullmatch(boundary_manifest) is None
        ):
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "boundary_evidence")
        coverage_exception = model_exception or (tie and boundary_uniform < resolved_weight)
    expected_quantile = _positive_zero((float(model_exception) - p) * (loss - raw_var))
    expected_excess = _positive_zero(max(0.0, loss - raw_var))
    expected_ratio = _positive_zero(loss / raw_var) if raw_var > 0.0 else None
    if (
        row["model_exception"] is not model_exception
        or row["inclusive_exception"] is not inclusive_exception
        or row["public_limit_breach"] is not public_limit_breach
        or row["coverage_exception"] is not coverage_exception
        or row["excess_loss"] != expected_excess
        or row["loss_to_var_ratio"] != expected_ratio
        or row["quantile_score"] != expected_quantile
    ):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "score_values")
    has_es = any(
        cell.confidence_level == confidence and cell.risk_measure is BacktestRiskMeasure.ES
        for cell in forecast.risk_cell_identities
    )
    if not has_es:
        if any(
            row[field] is not None
            for field in ("raw_es", "public_es", "fz0_score", "boundary_tail_weight", "z2_term")
        ):
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "es_values")
        return
    raw_es = row["raw_es"]
    public_es = row["public_es"]
    if (
        type(raw_es) is not float
        or type(public_es) is not float
        or public_es != max(0.0, raw_es)
        or raw_es < raw_var
    ):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "es_values")
    if raw_es <= 0.0:
        if any(row[field] is not None for field in ("fz0_score", "z2_term")):
            raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "es_values")
        return
    expected_tail_weight = float(model_exception) + resolved_weight * float(tie)
    expected_fz0 = _positive_zero(
        float(model_exception) * (loss - raw_var) / (p * raw_es)
        + raw_var / raw_es
        + math.log(raw_es)
        - 1.0
    )
    expected_z2 = _positive_zero(1.0 - expected_tail_weight * loss / (p * raw_es))
    if (
        row["boundary_tail_weight"] != expected_tail_weight
        or row["fz0_score"] != expected_fz0
        or row["z2_term"] != expected_z2
    ):
        raise _error("BACKTEST_EVALUATION_RESULT_INVALID", "es_score_values")


@dataclass(frozen=True, slots=True)
class EvaluationSnapshotPredecessor:
    snapshot: BacktestEvaluationSnapshot
    package_reference: ExactSealedPackageReference

    def __post_init__(self) -> None:
        if (
            type(self.snapshot) is not BacktestEvaluationSnapshot
            or type(self.package_reference) is not ExactSealedPackageReference
            or self.package_reference.run_type is not RunType.BACKTEST_EVALUATION_SNAPSHOT
            or self.package_reference.calculation_id != self.snapshot.calculation.calculation_id
        ):
            raise _error("BACKTEST_EVALUATION_PREDECESSOR_INVALID", "predecessor")


@dataclass(frozen=True, slots=True, init=False)
class BacktestEvaluationSnapshot:
    """One immutable cutoff snapshot over the complete D141 expected graph."""

    protocol_calculation_id: str
    protocol_reference: ExactSealedPackageReference
    source_daily_risk_reference: ExactSealedPackageReference
    evaluated_at: datetime
    forecast_sources: tuple[ForecastEvaluationSource, ...]
    realization_sources: tuple[RealizationEvaluationSource, ...]
    observations: tuple[EvaluationObservation, ...]
    result: BacktestEvaluationResult
    scope_counts: tuple[EvaluationScopeCounts, ...]
    common_schedules: tuple[CommonScheduleCounts, ...]
    table_digests: tuple[tuple[str, str], ...]
    input_logical_digest: str
    output_logical_digest: str
    predecessor_reference: ExactSealedPackageReference | None
    status: EvaluationStatus
    forecast_child_count: int
    realization_slot_count: int
    observation_row_count: int
    forecast_risk_cell_count: int
    included_row_count: int
    pending_row_count: int
    terminal_failed_row_count: int
    calculation: CalculationIdentity

    def __init__(
        self,
        protocol: object,
        *,
        protocol_reference: object,
        source_daily_risk_reference: object,
        forecast_sources: object,
        realization_sources: object,
        observations: object,
        result: object,
        evaluated_at: object,
        code_source_id: object,
        configuration_id: object,
        predecessor: object = None,
    ) -> None:
        if type(protocol) is not BacktestProtocolGraph:
            raise _error("BACKTEST_EVALUATION_PROTOCOL_INVALID", "protocol")
        if (
            type(protocol_reference) is not ExactSealedPackageReference
            or protocol_reference.run_type is not RunType.BACKTEST_PROTOCOL
            or protocol_reference.calculation_id != protocol.calculation.calculation_id
            or protocol_reference.attempt_status not in _SUCCESS_ATTEMPTS
        ):
            raise _error("BACKTEST_EVALUATION_CHILD_REFERENCE_MISMATCH", "protocol_reference")
        _require_schema(protocol_reference, "backtest-protocol")
        if (
            type(source_daily_risk_reference) is not ExactSealedPackageReference
            or source_daily_risk_reference.run_type is not RunType.DAILY_RISK
            or source_daily_risk_reference.attempt_status not in _DAILY_RISK_SOURCE_ATTEMPTS
        ):
            raise _error(
                "BACKTEST_EVALUATION_CHILD_REFERENCE_MISMATCH",
                "source_daily_risk_reference",
            )
        if (
            type(forecast_sources) is not tuple
            or any(type(row) is not ForecastEvaluationSource for row in forecast_sources)
            or type(realization_sources) is not tuple
            or any(type(row) is not RealizationEvaluationSource for row in realization_sources)
            or type(observations) is not tuple
            or any(type(row) is not EvaluationObservation for row in observations)
            or type(result) is not BacktestEvaluationResult
        ):
            raise _error("BACKTEST_EVALUATION_GRAPH_INVALID", "graph")
        typed_forecasts = cast(tuple[ForecastEvaluationSource, ...], forecast_sources)
        typed_realizations = cast(tuple[RealizationEvaluationSource, ...], realization_sources)
        typed_observations = cast(tuple[EvaluationObservation, ...], observations)
        typed_result = result
        origin_count = len(protocol.origins)
        expected_forecast_keys = {
            (
                candidate.horizon_sessions,
                index,
                candidate.model_id,
                candidate.evaluation_method.value,
            )
            for index in range(origin_count)
            for candidate in protocol.lock_spec.candidate_registry
        }
        forecast_map = {row.domain_key: row for row in typed_forecasts}
        if (
            len(forecast_map) != len(typed_forecasts)
            or set(forecast_map) != expected_forecast_keys
            or len(typed_forecasts) != 6 * origin_count
        ):
            raise _error("BACKTEST_EVALUATION_SCHEDULE_COVERAGE_INVALID", "forecast_sources")
        expected_realization_keys = {
            (horizon, index) for index in range(origin_count) for horizon in (1, 10)
        }
        realization_map = {row.domain_key: row for row in typed_realizations}
        if (
            len(realization_map) != len(typed_realizations)
            or set(realization_map) != expected_realization_keys
            or len(typed_realizations) != 2 * origin_count
        ):
            raise _error("BACKTEST_EVALUATION_SCHEDULE_COVERAGE_INVALID", "realization_sources")
        expected_observation_keys = {
            (*forecast_key, confidence)
            for forecast_key in expected_forecast_keys
            for confidence in (
                ONE_SESSION_CONFIDENCE_LEVELS
                if forecast_key[0] == 1
                else TEN_SESSION_CONFIDENCE_LEVELS
            )
        }
        observation_map = {row.domain_key: row for row in typed_observations}
        if (
            len(observation_map) != len(typed_observations)
            or set(observation_map) != expected_observation_keys
            or len(typed_observations) != 16 * origin_count
        ):
            raise _error("BACKTEST_EVALUATION_SCHEDULE_COVERAGE_INVALID", "observations")
        for key, row in observation_map.items():
            forecast = forecast_map[key[:4]]
            realization = realization_map[(key[0], key[1])]
            expected_reasons = tuple(
                sorted(
                    {
                        code
                        for code in (forecast.failure_code, realization.failure_code)
                        if code is not None
                    },
                    key=lambda code: code.value,
                )
            )
            if (
                row.state.forecast_status is not forecast.status
                or row.state.realization_status is not realization.status
                or row.state.reason_codes != expected_reasons
            ):
                raise _error("BACKTEST_EVALUATION_DISPOSITION_INVALID", "child_status")
        _require_result_observations(
            protocol,
            typed_result,
            observation_map,
            forecast_map,
            realization_map,
        )
        risk_cell_count = sum(len(row.risk_cell_identities) for row in typed_forecasts)
        if risk_cell_count != 26 * origin_count:
            raise _error("BACKTEST_EVALUATION_COUNT_MISMATCH", "forecast_risk_cell_count")
        scopes: list[EvaluationScopeCounts] = []
        for scope in sorted({(key[0], key[2], key[3], key[4]) for key in observation_map}):
            rows = tuple(
                row
                for key, row in observation_map.items()
                if (key[0], key[2], key[3], key[4]) == scope
            )
            included = sum(
                row.state.evaluation_disposition is EvaluationDisposition.INCLUDED for row in rows
            )
            pending = sum(row.state.realization_status is RealizationStatus.PENDING for row in rows)
            terminal_failed = len(rows) - included - pending
            if len(rows) != origin_count or len(rows) != included + pending + terminal_failed:
                raise _error("BACKTEST_EVALUATION_COUNT_MISMATCH", "scope_counts")
            scopes.append(
                EvaluationScopeCounts(
                    horizon_sessions=scope[0],
                    model_id=scope[1],
                    evaluation_method=scope[2],
                    confidence_level=scope[3],
                    scheduled_count=len(rows),
                    included_count=included,
                    pending_count=pending,
                    terminal_failed_count=terminal_failed,
                )
            )
        included_count = sum(
            row.state.evaluation_disposition is EvaluationDisposition.INCLUDED
            for row in typed_observations
        )
        pending_count = sum(
            row.state.realization_status is RealizationStatus.PENDING for row in typed_observations
        )
        terminal_failed_count = len(typed_observations) - included_count - pending_count
        status = (
            EvaluationStatus.PENDING
            if pending_count
            else EvaluationStatus.PARTIAL
            if terminal_failed_count
            else EvaluationStatus.COMPLETE
        )
        common = (
            _common_counts(1, origin_count, typed_observations, 12),
            _common_counts(10, origin_count, typed_observations, 4),
        )
        evaluated = _instant(evaluated_at, field="evaluated_at")
        predecessor_reference: ExactSealedPackageReference | None = None
        if predecessor is not None:
            if type(predecessor) is not EvaluationSnapshotPredecessor:
                raise _error("BACKTEST_EVALUATION_PREDECESSOR_INVALID", "predecessor")
            previous = predecessor.snapshot
            if (
                previous.protocol_calculation_id != protocol.calculation.calculation_id
                or evaluated <= previous.evaluated_at
            ):
                raise _error("BACKTEST_EVALUATION_PREDECESSOR_INVALID", "predecessor")
            previous_forecasts = {row.domain_key: row for row in previous.forecast_sources}
            previous_realizations = {row.domain_key: row for row in previous.realization_sources}
            for forecast_key, previous_forecast in previous_forecasts.items():
                if forecast_map[forecast_key] != previous_forecast:
                    raise _error("BACKTEST_EVALUATION_PREDECESSOR_INVALID", "forecast_regression")
            for realization_key, previous_realization in previous_realizations.items():
                if (
                    previous_realization.status is not RealizationStatus.PENDING
                    and realization_map[realization_key] != previous_realization
                ):
                    raise _error(
                        "BACKTEST_EVALUATION_PREDECESSOR_INVALID",
                        "realization_regression",
                    )
            predecessor_reference = predecessor.package_reference
        checked_digests = typed_result.table_digests
        input_logical_digest = canonical_sha256_id(
            {
                "forecast_sources": [
                    row.canonical_payload()
                    for row in sorted(typed_forecasts, key=lambda row: row.domain_key)
                ],
                "predecessor_reference": (
                    None
                    if predecessor_reference is None
                    else predecessor_reference.canonical_payload()
                ),
                "protocol_reference": protocol_reference.canonical_payload(),
                "realization_sources": [
                    row.canonical_payload()
                    for row in sorted(typed_realizations, key=lambda row: row.domain_key)
                ],
                "source_daily_risk_reference": source_daily_risk_reference.canonical_payload(),
            }
        )
        parameters = {
            "aggregate_calculation_evidence": typed_result.calculation_evidence_payload(),
            "aggregate_calculation_evidence_digest": (
                typed_result.aggregate_calculation_evidence_digest
            ),
            "common_schedules": [row.canonical_payload() for row in common],
            "evaluation_policy_id": EVALUATION_RECONCILIATION_POLICY_ID,
            "forecast_sources": [
                row.canonical_payload()
                for row in sorted(typed_forecasts, key=lambda row: row.domain_key)
            ],
            "input_logical_digest": input_logical_digest,
            "output_logical_digest": typed_result.output_logical_digest,
            "predecessor_reference": (
                None if predecessor_reference is None else predecessor_reference.canonical_payload()
            ),
            "protocol_reference": protocol_reference.canonical_payload(),
            "realization_sources": [
                row.canonical_payload()
                for row in sorted(typed_realizations, key=lambda row: row.domain_key)
            ],
            "scope_counts": [row.canonical_payload() for row in scopes],
            "source_daily_risk_reference": source_daily_risk_reference.canonical_payload(),
            "status": status.value,
            "result_table_digests": dict(checked_digests),
        }
        calculation = CalculationIdentity(
            run_type=RunType.BACKTEST_EVALUATION_SNAPSHOT,
            as_of_timestamp=evaluated,
            calculation_parameters=parameters,
            code_source_id=code_source_id,
            configuration_id=configuration_id,
        )
        object.__setattr__(self, "protocol_calculation_id", protocol.calculation.calculation_id)
        object.__setattr__(self, "protocol_reference", protocol_reference)
        object.__setattr__(self, "source_daily_risk_reference", source_daily_risk_reference)
        object.__setattr__(self, "evaluated_at", evaluated)
        object.__setattr__(
            self, "forecast_sources", tuple(sorted(typed_forecasts, key=lambda row: row.domain_key))
        )
        object.__setattr__(
            self,
            "realization_sources",
            tuple(sorted(typed_realizations, key=lambda row: row.domain_key)),
        )
        object.__setattr__(
            self, "observations", tuple(sorted(typed_observations, key=lambda row: row.domain_key))
        )
        object.__setattr__(self, "result", typed_result)
        object.__setattr__(self, "scope_counts", tuple(scopes))
        object.__setattr__(self, "common_schedules", common)
        object.__setattr__(self, "table_digests", checked_digests)
        object.__setattr__(self, "input_logical_digest", input_logical_digest)
        object.__setattr__(self, "output_logical_digest", typed_result.output_logical_digest)
        object.__setattr__(self, "predecessor_reference", predecessor_reference)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "forecast_child_count", len(typed_forecasts))
        object.__setattr__(self, "realization_slot_count", len(typed_realizations))
        object.__setattr__(self, "observation_row_count", len(typed_observations))
        object.__setattr__(self, "forecast_risk_cell_count", risk_cell_count)
        object.__setattr__(self, "included_row_count", included_count)
        object.__setattr__(self, "pending_row_count", pending_count)
        object.__setattr__(self, "terminal_failed_row_count", terminal_failed_count)
        object.__setattr__(self, "calculation", calculation)

    def common_schedule(self, horizon_sessions: int) -> CommonScheduleCounts:
        for row in self.common_schedules:
            if row.horizon_sessions == horizon_sessions:
                return row
        raise _error("BACKTEST_EVALUATION_COUNT_MISMATCH", "horizon_sessions")


@dataclass(frozen=True, slots=True, init=False)
class TenSessionEvidenceSlice:
    confidence_level: float
    protocol_calculation_id: str | None
    paired_scope_id: str | None
    fhs_model_id: str | None
    direct_hs_model_id: str | None
    complete_origin_count: int
    inferential_origin_count: int
    short_segment_exclusion_count: int
    segment_manifest_id: str
    evidence_tier: TenSessionEvidenceTier
    complete_indices: tuple[int, ...]

    def __init__(self, confidence_level: object, segmentation: object) -> None:
        if (
            type(confidence_level) is not float
            or confidence_level not in TEN_SESSION_CONFIDENCE_LEVELS
        ):
            raise _error("BACKTEST_EVIDENCE_COUNT_MISMATCH", "confidence_level")
        if type(segmentation) is not TenSessionSegmentation:
            raise _error("BACKTEST_EVIDENCE_COUNT_MISMATCH", "segmentation")
        vectors = tuple(vector for segment in segmentation.segments for vector in segment.vectors)
        if vectors and any(vector.confidence_level != confidence_level for vector in vectors):
            raise _error("BACKTEST_EVIDENCE_COUNT_MISMATCH", "confidence_level")
        assessment = classify_ten_session_evidence(
            segmentation.inferential_origin_count,
            build_ten_session_cohorts(segmentation),
        )
        object.__setattr__(self, "confidence_level", confidence_level)
        object.__setattr__(
            self,
            "protocol_calculation_id",
            None if not vectors else vectors[0].protocol_calculation_id,
        )
        object.__setattr__(
            self,
            "paired_scope_id",
            None if not vectors else vectors[0].paired_scope_id,
        )
        object.__setattr__(
            self,
            "fhs_model_id",
            None if not vectors else vectors[0].fhs.model_id,
        )
        object.__setattr__(
            self,
            "direct_hs_model_id",
            None if not vectors else vectors[0].direct_hs.model_id,
        )
        object.__setattr__(self, "complete_origin_count", segmentation.complete_origin_count)
        object.__setattr__(self, "inferential_origin_count", segmentation.inferential_origin_count)
        object.__setattr__(
            self,
            "short_segment_exclusion_count",
            segmentation.short_segment_exclusion_count,
        )
        object.__setattr__(self, "segment_manifest_id", segmentation.segment_manifest_id)
        object.__setattr__(self, "evidence_tier", assessment.published_tier)
        object.__setattr__(
            self,
            "complete_indices",
            tuple(vector.expected_schedule_index for vector in vectors),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "complete_indices": list(self.complete_indices),
            "complete_origin_count": self.complete_origin_count,
            "confidence_level": self.confidence_level,
            "direct_hs_model_id": self.direct_hs_model_id,
            "evidence_tier": self.evidence_tier.value,
            "fhs_model_id": self.fhs_model_id,
            "inferential_origin_count": self.inferential_origin_count,
            "paired_scope_id": self.paired_scope_id,
            "protocol_calculation_id": self.protocol_calculation_id,
            "segment_manifest_id": self.segment_manifest_id,
            "short_segment_exclusion_count": self.short_segment_exclusion_count,
        }


class BacktestEvidenceStatus(StrEnum):
    COMPLETED = "COMPLETED"
    COMPLETED_WITH_WARNINGS = "COMPLETED_WITH_WARNINGS"
    PARTIAL = "PARTIAL"


class EvidenceBlockAvailability(StrEnum):
    """D142 compatibility vocabulary shared with DisplayAvailabilityToken."""

    AVAILABLE = "AVAILABLE"
    NOT_AVAILABLE = "NOT_AVAILABLE"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    FAILED = "FAILED"


class EvidencePresentationBlockId(StrEnum):
    BACKTEST_EVIDENCE_SUMMARY = "BACKTEST_EVIDENCE_SUMMARY"
    BACKTEST_COMPLETENESS = "BACKTEST_COMPLETENESS"
    BACKTEST_PRIMARY_SCREENS = "BACKTEST_PRIMARY_SCREENS"
    BACKTEST_SCORE_COMPARISONS = "BACKTEST_SCORE_COMPARISONS"
    BACKTEST_ROLLING_TIMELINES_60_250 = "BACKTEST_ROLLING_TIMELINES_60_250"
    BACKTEST_REGIMES = "BACKTEST_REGIMES"
    BACKTEST_TEN_SESSION_COHORTS = "BACKTEST_TEN_SESSION_COHORTS"
    BACKTEST_FAILURE_COUNTS = "BACKTEST_FAILURE_COUNTS"
    BACKTEST_LINEAGE = "BACKTEST_LINEAGE"


EVIDENCE_PRESENTATION_BLOCK_ORDER: Final = tuple(EvidencePresentationBlockId)


@dataclass(frozen=True, slots=True)
class EvidencePresentationInputs:
    """Typed M6-004/005 outputs used only to store, never defer, interpretation."""

    primary_screens: tuple[MonteCarloScreen, ...]
    score_comparisons: tuple[PairedScoreComparison, ...]
    rolling_views: tuple[RollingView, ...]
    regime_views: tuple[RegimeView, ...]

    def __post_init__(self) -> None:
        for values, expected_type in (
            (self.primary_screens, MonteCarloScreen),
            (self.score_comparisons, PairedScoreComparison),
            (self.rolling_views, RollingView),
            (self.regime_views, RegimeView),
        ):
            if type(values) is not tuple or any(type(row) is not expected_type for row in values):
                raise _error("BACKTEST_EVIDENCE_PRESENTATION_INPUT_INVALID", "typed_results")


@dataclass(frozen=True, slots=True)
class EvidencePresentationBlock:
    block_id: EvidencePresentationBlockId
    availability: EvidenceBlockAvailability
    reason_codes: tuple[str, ...]
    interpretation: CalibrationEvidenceInterpretation | None

    def __post_init__(self) -> None:
        if (
            type(self.block_id) is not EvidencePresentationBlockId
            or type(self.availability) is not EvidenceBlockAvailability
            or type(self.reason_codes) is not tuple
            or self.reason_codes != tuple(sorted(set(self.reason_codes)))
            or any(type(row) is not str or not row for row in self.reason_codes)
            or (
                self.interpretation is not None
                and type(self.interpretation) is not CalibrationEvidenceInterpretation
            )
            or (
                self.block_id
                in {
                    EvidencePresentationBlockId.BACKTEST_EVIDENCE_SUMMARY,
                    EvidencePresentationBlockId.BACKTEST_PRIMARY_SCREENS,
                }
                and self.interpretation is None
            )
            or (
                self.availability
                in {
                    EvidenceBlockAvailability.NOT_AVAILABLE,
                    EvidenceBlockAvailability.NOT_APPLICABLE,
                    EvidenceBlockAvailability.FAILED,
                }
                and not self.reason_codes
            )
        ):
            raise _error("BACKTEST_EVIDENCE_PRESENTATION_BLOCK_INVALID", "block")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "availability": self.availability.value,
            "block_id": self.block_id.value,
            "interpretation": (None if self.interpretation is None else self.interpretation.value),
            "reason_codes": list(self.reason_codes),
        }


def _typed_availability(
    availabilities: tuple[ResultAvailability, ...],
) -> EvidenceBlockAvailability:
    if not availabilities:
        return EvidenceBlockAvailability.NOT_AVAILABLE
    if ResultAvailability.FAILED in availabilities:
        return EvidenceBlockAvailability.FAILED
    if all(row is ResultAvailability.NOT_APPLICABLE for row in availabilities):
        return EvidenceBlockAvailability.NOT_APPLICABLE
    if ResultAvailability.AVAILABLE in availabilities:
        return EvidenceBlockAvailability.AVAILABLE
    return EvidenceBlockAvailability.NOT_AVAILABLE


def _presentation_reasons(
    availability: EvidenceBlockAvailability,
    reasons: tuple[str, ...],
) -> tuple[str, ...]:
    if reasons or availability is EvidenceBlockAvailability.AVAILABLE:
        return reasons
    return ("BACKTEST_PRESENTATION_BLOCK_SOURCE_UNAVAILABLE",)


def _presentation_blocks(
    *,
    evaluation_status: EvaluationStatus,
    aggregate_interpretation: CalibrationEvidenceInterpretation,
    inputs: EvidencePresentationInputs,
    ten_session_complete_count: int,
    material_concern_codes: tuple[FailureCode, ...],
    material_limitation_codes: tuple[FindingCode, ...],
) -> tuple[EvidencePresentationBlock, ...]:
    partial_codes = (
        ("BACKTEST_EVIDENCE_PARTIAL",) if evaluation_status is EvaluationStatus.PARTIAL else ()
    )
    summary_codes = tuple(
        sorted(
            {
                *partial_codes,
                *(row.value for row in material_concern_codes),
                *(row.value for row in material_limitation_codes),
            }
        )
    )
    primary_reasons = tuple(
        sorted(
            {row.reason_code.value for row in inputs.primary_screens if row.reason_code is not None}
        )
    )
    score_availability = tuple(row.screen.availability for row in inputs.score_comparisons)
    score_reasons = tuple(
        sorted(
            {
                row.screen.reason_code.value
                for row in inputs.score_comparisons
                if row.screen.reason_code is not None
            }
        )
    )
    rolling_availability = tuple(
        window.availability for view in inputs.rolling_views for window in view.windows
    )
    rolling_reasons = tuple(
        sorted(
            {
                window.reason_code.value
                for view in inputs.rolling_views
                for window in view.windows
                if window.reason_code is not None
            }
        )
    )
    regime_availability = tuple(
        cell.availability for view in inputs.regime_views for cell in view.cells
    )
    regime_reasons = tuple(
        sorted(
            {
                code.value
                for view in inputs.regime_views
                for cell in view.cells
                for code in (
                    *((cell.reason_code,) if cell.reason_code is not None else ()),
                    *cell.finding_codes,
                )
            }
        )
    )
    primary_availability = _typed_availability(
        tuple(row.availability for row in inputs.primary_screens)
    )
    score_block_availability = _typed_availability(score_availability)
    rolling_block_availability = _typed_availability(rolling_availability)
    regime_block_availability = _typed_availability(regime_availability)
    blocks = (
        EvidencePresentationBlock(
            EvidencePresentationBlockId.BACKTEST_EVIDENCE_SUMMARY,
            EvidenceBlockAvailability.AVAILABLE,
            summary_codes,
            aggregate_interpretation,
        ),
        EvidencePresentationBlock(
            EvidencePresentationBlockId.BACKTEST_COMPLETENESS,
            EvidenceBlockAvailability.AVAILABLE,
            partial_codes,
            None,
        ),
        EvidencePresentationBlock(
            EvidencePresentationBlockId.BACKTEST_PRIMARY_SCREENS,
            primary_availability,
            _presentation_reasons(primary_availability, primary_reasons),
            aggregate_interpretation,
        ),
        EvidencePresentationBlock(
            EvidencePresentationBlockId.BACKTEST_SCORE_COMPARISONS,
            score_block_availability,
            _presentation_reasons(score_block_availability, score_reasons),
            None,
        ),
        EvidencePresentationBlock(
            EvidencePresentationBlockId.BACKTEST_ROLLING_TIMELINES_60_250,
            rolling_block_availability,
            _presentation_reasons(rolling_block_availability, rolling_reasons),
            None,
        ),
        EvidencePresentationBlock(
            EvidencePresentationBlockId.BACKTEST_REGIMES,
            regime_block_availability,
            _presentation_reasons(regime_block_availability, regime_reasons),
            None,
        ),
        EvidencePresentationBlock(
            EvidencePresentationBlockId.BACKTEST_TEN_SESSION_COHORTS,
            (
                EvidenceBlockAvailability.AVAILABLE
                if ten_session_complete_count
                else EvidenceBlockAvailability.NOT_AVAILABLE
            ),
            (
                ("TEN_SESSION_NO_COMPLETE_COMMON_ORIGINS",)
                if ten_session_complete_count == 0
                else partial_codes
            ),
            None,
        ),
        EvidencePresentationBlock(
            EvidencePresentationBlockId.BACKTEST_FAILURE_COUNTS,
            EvidenceBlockAvailability.AVAILABLE,
            (),
            None,
        ),
        EvidencePresentationBlock(
            EvidencePresentationBlockId.BACKTEST_LINEAGE,
            EvidenceBlockAvailability.AVAILABLE,
            (),
            None,
        ),
    )
    if tuple(row.block_id for row in blocks) != EVIDENCE_PRESENTATION_BLOCK_ORDER:
        raise _error("BACKTEST_EVIDENCE_PRESENTATION_BLOCK_INVALID", "order")
    return blocks


@dataclass(frozen=True, slots=True, init=False)
class BacktestTerminalEvidence:
    """Terminal, immutable evidence; partial sources are diagnostic-only."""

    evaluation_reference: ExactSealedPackageReference
    protocol_calculation_id: str
    evaluation_status: EvaluationStatus
    one_session_common_schedule: CommonScheduleCounts
    ten_session_common_schedule: CommonScheduleCounts
    status: BacktestEvidenceStatus
    one_session_evidence_class: OneSessionEvidenceClass
    ten_session_slices: tuple[TenSessionEvidenceSlice, ...]
    ten_session_evidence_tier: TenSessionEvidenceTier
    complete_origin_count: int
    inferential_origin_count: int
    short_segment_exclusion_count: int
    material_concern_codes: tuple[FailureCode, ...]
    material_limitation_codes: tuple[FindingCode, ...]
    aggregate_interpretation: CalibrationEvidenceInterpretation
    presentation_blocks: tuple[EvidencePresentationBlock, ...]
    table_digests: tuple[tuple[str, str], ...]
    evaluation_input_logical_digest: str
    evaluation_output_logical_digest: str
    promotion_sample_eligible: bool
    calculation: CalculationIdentity

    def __init__(
        self,
        evaluation: object,
        *,
        evaluation_reference: object,
        ten_session_slices: object,
        presentation_inputs: object,
        material_concern_codes: object,
        material_limitation_codes: object,
        created_at: object,
        code_source_id: object,
        configuration_id: object,
    ) -> None:
        if type(evaluation) is not BacktestEvaluationSnapshot:
            raise _error("BACKTEST_EVIDENCE_REFERENCE_MISMATCH", "evaluation")
        if (
            type(evaluation_reference) is not ExactSealedPackageReference
            or evaluation_reference.run_type is not RunType.BACKTEST_EVALUATION_SNAPSHOT
            or evaluation_reference.calculation_id != evaluation.calculation.calculation_id
            or evaluation_reference.attempt_status
            not in {
                AttemptStatus.COMPLETED,
                AttemptStatus.COMPLETED_WITH_WARNINGS,
                AttemptStatus.PARTIAL,
            }
        ):
            raise _error("BACKTEST_EVIDENCE_REFERENCE_MISMATCH", "evaluation_reference")
        _require_schema(evaluation_reference, "backtest-evaluation")
        if evaluation.status is EvaluationStatus.PENDING or evaluation.pending_row_count:
            raise _error("BACKTEST_EVIDENCE_PENDING_REALIZATION", "evaluation")
        if (
            evaluation.included_row_count + evaluation.terminal_failed_row_count
            != evaluation.observation_row_count
        ):
            raise _error("BACKTEST_EVIDENCE_TERMINAL_DISPOSITION_INCOMPLETE", "evaluation")
        common_one = evaluation.common_schedule(1)
        if common_one.complete_count == 0:
            raise _error(BACKTEST_EVIDENCE_NO_COMMON_OBSERVATIONS, "common_observation_count")
        if (
            type(ten_session_slices) is not tuple
            or len(ten_session_slices) != 2
            or any(type(row) is not TenSessionEvidenceSlice for row in ten_session_slices)
            or {row.confidence_level for row in ten_session_slices}
            != set(TEN_SESSION_CONFIDENCE_LEVELS)
        ):
            raise _error("BACKTEST_EVIDENCE_COUNT_MISMATCH", "ten_session_slices")
        common_ten = evaluation.common_schedule(10)
        ten_candidates = {
            row.identity.evaluation_method.value: row.identity.model_id
            for row in evaluation.forecast_sources
            if row.identity.schedule.horizon_sessions == 10
        }
        for row in cast(tuple[TenSessionEvidenceSlice, ...], ten_session_slices):
            if (
                row.complete_indices != common_ten.complete_indices
                or row.complete_origin_count != common_ten.complete_count
                or (
                    common_ten.complete_count == 0
                    and any(
                        value is not None
                        for value in (
                            row.protocol_calculation_id,
                            row.paired_scope_id,
                            row.fhs_model_id,
                            row.direct_hs_model_id,
                        )
                    )
                )
                or (
                    common_ten.complete_count > 0
                    and (
                        row.protocol_calculation_id != evaluation.protocol_calculation_id
                        or row.paired_scope_id is None
                        or row.fhs_model_id
                        != ten_candidates["DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D"]
                        or row.direct_hs_model_id != ten_candidates["DIRECT_HISTORICAL_10D_CONTROL"]
                    )
                )
            ):
                raise _error("BACKTEST_EVIDENCE_COUNT_MISMATCH", "ten_session_slices")
        if type(material_concern_codes) is not tuple or any(
            type(row) is not FailureCode for row in material_concern_codes
        ):
            raise _error("BACKTEST_EVIDENCE_FINDING_INVALID", "material_concern_codes")
        concerns = tuple(sorted(set(cast(tuple[FailureCode, ...], material_concern_codes))))
        if (
            type(material_limitation_codes) is not tuple
            or any(type(row) is not FindingCode for row in material_limitation_codes)
            or type(presentation_inputs) is not EvidencePresentationInputs
        ):
            raise _error("BACKTEST_EVIDENCE_FINDING_INVALID", "presentation_inputs")
        limitations = tuple(sorted(set(cast(tuple[FindingCode, ...], material_limitation_codes))))
        aggregate_interpretation = interpret_calibration_evidence(
            common_one.complete_count,
            presentation_inputs.primary_screens,
            material_limitation_codes=limitations,
        )
        eligible = (
            evaluation.status is EvaluationStatus.COMPLETE
            and common_one.complete_count == common_one.scheduled_count
            and common_one.longest_contiguous_segment >= 1_000
        )
        checked_digests = evaluation.table_digests
        slices = tuple(
            sorted(
                cast(tuple[TenSessionEvidenceSlice, ...], ten_session_slices),
                key=lambda row: row.confidence_level,
            )
        )
        first_slice = slices[0]
        if any(
            (
                row.complete_origin_count,
                row.inferential_origin_count,
                row.short_segment_exclusion_count,
                row.evidence_tier,
            )
            != (
                first_slice.complete_origin_count,
                first_slice.inferential_origin_count,
                first_slice.short_segment_exclusion_count,
                first_slice.evidence_tier,
            )
            for row in slices[1:]
        ):
            raise _error("BACKTEST_EVIDENCE_COUNT_MISMATCH", "ten_session_slices")
        status = (
            BacktestEvidenceStatus.PARTIAL
            if evaluation.status is EvaluationStatus.PARTIAL
            else BacktestEvidenceStatus.COMPLETED_WITH_WARNINGS
            if concerns
            or limitations
            or aggregate_interpretation
            is not CalibrationEvidenceInterpretation.NO_EVIDENCE_OF_MISCALIBRATION
            else BacktestEvidenceStatus.COMPLETED
        )
        blocks = _presentation_blocks(
            evaluation_status=evaluation.status,
            aggregate_interpretation=aggregate_interpretation,
            inputs=presentation_inputs,
            ten_session_complete_count=common_ten.complete_count,
            material_concern_codes=concerns,
            material_limitation_codes=limitations,
        )
        calculation = CalculationIdentity(
            run_type=RunType.BACKTEST_EVIDENCE,
            as_of_timestamp=_instant(created_at, field="created_at"),
            calculation_parameters={
                "evaluation_reference": evaluation_reference.canonical_payload(),
                "evaluation_input_logical_digest": evaluation.input_logical_digest,
                "evaluation_output_logical_digest": evaluation.output_logical_digest,
                "aggregate_interpretation": aggregate_interpretation.value,
                "material_concern_codes": [row.value for row in concerns],
                "material_limitation_codes": [row.value for row in limitations],
                "one_session_common_schedule": common_one.canonical_payload(),
                "one_session_evidence_class": classify_one_session_evidence(
                    common_one.complete_count
                ).value,
                "promotion_sample_eligible": eligible,
                "complete_origin_count": first_slice.complete_origin_count,
                "inferential_origin_count": first_slice.inferential_origin_count,
                "short_segment_exclusion_count": first_slice.short_segment_exclusion_count,
                "ten_session_evidence_tier": first_slice.evidence_tier.value,
                "presentation_blocks": [row.canonical_payload() for row in blocks],
                "status": status.value,
                "table_digests": dict(checked_digests),
                "ten_session_evidence": [row.canonical_payload() for row in slices],
                "terminal_evidence_policy_id": TERMINAL_EVIDENCE_POLICY_ID,
            },
            code_source_id=code_source_id,
            configuration_id=configuration_id,
        )
        object.__setattr__(self, "evaluation_reference", evaluation_reference)
        object.__setattr__(self, "protocol_calculation_id", evaluation.protocol_calculation_id)
        object.__setattr__(self, "evaluation_status", evaluation.status)
        object.__setattr__(self, "one_session_common_schedule", common_one)
        object.__setattr__(self, "ten_session_common_schedule", common_ten)
        object.__setattr__(self, "status", status)
        object.__setattr__(
            self,
            "one_session_evidence_class",
            classify_one_session_evidence(common_one.complete_count),
        )
        object.__setattr__(self, "ten_session_slices", slices)
        object.__setattr__(self, "ten_session_evidence_tier", first_slice.evidence_tier)
        object.__setattr__(self, "complete_origin_count", first_slice.complete_origin_count)
        object.__setattr__(self, "inferential_origin_count", first_slice.inferential_origin_count)
        object.__setattr__(
            self,
            "short_segment_exclusion_count",
            first_slice.short_segment_exclusion_count,
        )
        object.__setattr__(self, "material_concern_codes", concerns)
        object.__setattr__(self, "material_limitation_codes", limitations)
        object.__setattr__(self, "aggregate_interpretation", aggregate_interpretation)
        object.__setattr__(self, "presentation_blocks", blocks)
        object.__setattr__(self, "table_digests", checked_digests)
        object.__setattr__(
            self,
            "evaluation_input_logical_digest",
            evaluation.input_logical_digest,
        )
        object.__setattr__(
            self,
            "evaluation_output_logical_digest",
            evaluation.output_logical_digest,
        )
        object.__setattr__(self, "promotion_sample_eligible", eligible)
        object.__setattr__(self, "calculation", calculation)


__all__ = [
    "AGGREGATE_CALCULATION_EVIDENCE_POLICY_ID",
    "BACKTEST_EVIDENCE_NO_COMMON_OBSERVATIONS",
    "EVALUATION_RECONCILIATION_POLICY_ID",
    "EVIDENCE_PRESENTATION_BLOCK_ORDER",
    "TERMINAL_EVIDENCE_POLICY_ID",
    "AggregateEvidenceSourceKind",
    "BacktestEvaluationError",
    "BacktestEvaluationResult",
    "BacktestEvaluationSnapshot",
    "BacktestEvidenceStatus",
    "BacktestTerminalEvidence",
    "CommonScheduleCounts",
    "EvaluationObservation",
    "EvaluationResultRow",
    "EvaluationResultTable",
    "EvaluationResultTableName",
    "EvidenceBlockAvailability",
    "EvidencePresentationBlock",
    "EvidencePresentationBlockId",
    "EvidencePresentationInputs",
    "EvaluationScopeCounts",
    "EvaluationSnapshotPredecessor",
    "ExactSealedPackageReference",
    "ForecastEvaluationSource",
    "RealizationEvaluationSource",
    "TenSessionEvidenceSlice",
    "TenSessionObservationMetrics",
    "build_evaluation_observation_table",
    "calculate_backtest_evaluation_result",
    "project_evaluation_aggregate_rows",
]
