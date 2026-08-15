"""Exact D135 generation-2 backtest JSON/Arrow schema catalog.

The catalog is declarative.  It defines public names, field order, nullability,
partition templates, and ordered primary keys without reading or writing artifacts.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

import pyarrow as pa  # type: ignore[import-untyped]

from equity_risk_engine.backtesting.contracts import BACKTEST_SCHEMA_VERSION

BACKTEST_PROTOCOL_SCHEMA_NAME: Final = "backtest-protocol"
BACKTEST_FORECAST_CONTEXT_SCHEMA_NAME: Final = "backtest-forecast"
BACKTEST_REALIZATION_CONTEXT_SCHEMA_NAME: Final = "backtest-realization"
BACKTEST_EVALUATION_CONTEXT_SCHEMA_NAME: Final = "backtest-evaluation"
BACKTEST_EVIDENCE_CONTEXT_SCHEMA_NAME: Final = "backtest-evidence"
BACKTEST_PROMOTION_ASSESSMENT_SCHEMA_NAME: Final = "promotion-assessment"
BACKTEST_DASHBOARD_JOIN_SCHEMA_NAME: Final = "dashboard-source-join"

BACKTEST_JSON_ARTIFACT_PATHS: Final[Mapping[str, str]] = MappingProxyType(
    {
        BACKTEST_PROTOCOL_SCHEMA_NAME: "backtest/backtest-protocol.v2.json",
        BACKTEST_FORECAST_CONTEXT_SCHEMA_NAME: "backtest/backtest-forecast.v2.json",
        BACKTEST_REALIZATION_CONTEXT_SCHEMA_NAME: "backtest/backtest-realization.v2.json",
        BACKTEST_EVALUATION_CONTEXT_SCHEMA_NAME: "backtest/backtest-evaluation.v2.json",
        BACKTEST_EVIDENCE_CONTEXT_SCHEMA_NAME: "backtest/backtest-evidence.v2.json",
        BACKTEST_PROMOTION_ASSESSMENT_SCHEMA_NAME: "backtest/promotion-assessment.v2.json",
        BACKTEST_DASHBOARD_JOIN_SCHEMA_NAME: "presentation/dashboard-source-join.v2.json",
    }
)

_PARTITION_VALUE = re.compile(r"^[1-9][0-9]{0,3}$", re.ASCII)


class BacktestSchemaError(ValueError):
    """Stable fail-closed catalog or partition validation error."""

    __slots__ = ("code", "field")

    def __init__(self, code: str, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> BacktestSchemaError:
    return BacktestSchemaError(code, field=field)


def _field(name: str, data_type: pa.DataType, *, nullable: bool = False) -> pa.Field:
    return pa.field(name, data_type, nullable=nullable)


def _schema(*fields: pa.Field) -> pa.Schema:
    return pa.schema(fields)


_SCHEDULE_SCHEMA = _schema(
    _field("protocol_calculation_id", pa.string()),
    _field("horizon_sessions", pa.int8()),
    _field("expected_schedule_index", pa.int64()),
    _field("forecast_origin_session", pa.date32()),
    _field("target_session", pa.date32()),
    _field("forecast_information_cutoff_at", pa.timestamp("us", tz="UTC")),
    _field("cohort_index", pa.int8()),
)

_FORECAST_SCHEMA = _schema(
    _field("protocol_calculation_id", pa.string()),
    _field("horizon_sessions", pa.int8()),
    _field("expected_schedule_index", pa.int64()),
    _field("forecast_origin_session", pa.date32()),
    _field("target_session", pa.date32()),
    _field("model_id", pa.string()),
    _field("evaluation_method", pa.string()),
    _field("confidence_level", pa.float64()),
    _field("risk_measure", pa.string()),
    _field("forecast_calculation_id", pa.string()),
    _field("forecast_attempt_id", pa.string()),
    _field("forecast_status", pa.string()),
    _field("reason_code", pa.string(), nullable=True),
    _field("forecast_mode", pa.string()),
    _field("forecast_information_cutoff_at", pa.timestamp("us", tz="UTC")),
    _field("forecast_issued_at", pa.timestamp("us", tz="UTC"), nullable=True),
    _field("portfolio_snapshot_id", pa.string()),
    _field("market_snapshot_id", pa.string()),
    _field("return_snapshot_id", pa.string()),
    _field("provider_vintage_id", pa.string()),
    _field("model_semantic_version", pa.string()),
    _field("fitted_model_id", pa.string(), nullable=True),
    _field("raw_forecast", pa.float64(), nullable=True),
    _field("public_forecast", pa.float64(), nullable=True),
    _field("predictive_mass_above", pa.float64(), nullable=True),
    _field("predictive_mass_at", pa.float64(), nullable=True),
    _field("predictive_boundary_weight", pa.float64(), nullable=True),
)

_REALIZATION_SCHEMA = _schema(
    _field("protocol_calculation_id", pa.string()),
    _field("horizon_sessions", pa.int8()),
    _field("expected_schedule_index", pa.int64()),
    _field("realization_policy_id", pa.string()),
    _field("forecast_origin_session", pa.date32()),
    _field("target_session", pa.date32()),
    _field("realization_calculation_id", pa.string(), nullable=True),
    _field("realization_attempt_id", pa.string(), nullable=True),
    _field("realization_run_type", pa.string()),
    _field("realization_status", pa.string()),
    _field("reason_code", pa.string(), nullable=True),
    _field("valuation_origin_id", pa.string()),
    _field("portfolio_snapshot_id", pa.string()),
    _field("origin_market_snapshot_id", pa.string()),
    _field("terminal_market_snapshot_id", pa.string(), nullable=True),
    _field("realization_id", pa.string(), nullable=True),
    _field("source_realization_payload_digest", pa.string(), nullable=True),
    _field("scoring_pnl", pa.float64(), nullable=True),
    _field("realized_loss", pa.float64(), nullable=True),
)

_OBSERVATION_SCHEMA = _schema(
    _field("protocol_calculation_id", pa.string()),
    _field("horizon_sessions", pa.int8()),
    _field("expected_schedule_index", pa.int64()),
    _field("target_session", pa.date32()),
    _field("model_id", pa.string()),
    _field("evaluation_method", pa.string()),
    _field("confidence_level", pa.float64()),
    _field("forecast_status", pa.string()),
    _field("realization_status", pa.string()),
    _field("evaluation_disposition", pa.string()),
    _field("reason_codes", pa.list_(pa.string())),
    _field("forecast_calculation_id", pa.string()),
    _field("forecast_attempt_id", pa.string()),
    _field("realization_calculation_id", pa.string(), nullable=True),
    _field("realization_attempt_id", pa.string(), nullable=True),
    _field("raw_var", pa.float64(), nullable=True),
    _field("public_var", pa.float64(), nullable=True),
    _field("raw_es", pa.float64(), nullable=True),
    _field("public_es", pa.float64(), nullable=True),
    _field("scoring_pnl", pa.float64(), nullable=True),
    _field("realized_loss", pa.float64(), nullable=True),
    _field("predictive_mass_above", pa.float64(), nullable=True),
    _field("predictive_mass_at", pa.float64(), nullable=True),
    _field("predictive_boundary_weight", pa.float64(), nullable=True),
    _field("boundary_uniform", pa.float64(), nullable=True),
    _field("boundary_stream_manifest_id", pa.string(), nullable=True),
    _field("model_exception", pa.bool_(), nullable=True),
    _field("inclusive_exception", pa.bool_(), nullable=True),
    _field("public_limit_breach", pa.bool_(), nullable=True),
    _field("coverage_exception", pa.bool_(), nullable=True),
    _field("excess_loss", pa.float64(), nullable=True),
    _field("loss_to_var_ratio", pa.float64(), nullable=True),
    _field("quantile_score", pa.float64(), nullable=True),
    _field("fz0_score", pa.float64(), nullable=True),
    _field("boundary_tail_weight", pa.float64(), nullable=True),
    _field("z2_term", pa.float64(), nullable=True),
)

_AGGREGATE_PREFIX = (
    _field("protocol_calculation_id", pa.string()),
    _field("horizon_sessions", pa.int8()),
    _field("model_id", pa.string()),
    _field("evaluation_method", pa.string()),
    _field("confidence_level", pa.float64()),
    _field("metric_id", pa.string()),
    _field("slice_type", pa.string()),
    _field("slice_id", pa.string()),
)

_AGGREGATE_VALUE_FIELDS = (
    _field("availability", pa.string()),
    _field("reason_code", pa.string(), nullable=True),
    _field("estimate", pa.float64(), nullable=True),
    _field("observation_count", pa.int64()),
    _field("interval_lower", pa.float64(), nullable=True),
    _field("interval_upper", pa.float64(), nullable=True),
    _field("standard_error", pa.float64(), nullable=True),
    _field("p_value", pa.float64(), nullable=True),
    _field("adjusted_p_value", pa.float64(), nullable=True),
    _field("classification", pa.string(), nullable=True),
)

_SUMMARY_SCHEMA = _schema(*_AGGREGATE_PREFIX, *_AGGREGATE_VALUE_FIELDS)
_ROLLING_SCHEMA = _schema(
    *_AGGREGATE_PREFIX,
    _field("window_size", pa.int16()),
    _field("window_start_session", pa.date32()),
    _field("window_end_session", pa.date32()),
    *_AGGREGATE_VALUE_FIELDS,
)
_REGIME_SCHEMA = _schema(
    *_AGGREGATE_PREFIX,
    _field("regime", pa.string()),
    _field("regime_definition_id", pa.string()),
    *_AGGREGATE_VALUE_FIELDS,
)
_SCORE_COMPARISON_SCHEMA = _schema(
    *_AGGREGATE_PREFIX,
    _field("candidate_model_id", pa.string()),
    _field("candidate_evaluation_method", pa.string()),
    _field("challenger_model_id", pa.string()),
    _field("challenger_evaluation_method", pa.string()),
    _field("score_id", pa.string()),
    _field("multiplicity_policy_id", pa.string()),
    *_AGGREGATE_VALUE_FIELDS,
)
_BOOTSTRAP_SCHEMA = _schema(
    *_AGGREGATE_PREFIX,
    _field("stream_manifest_id", pa.string(), nullable=True),
    _field("stream_purpose", pa.string()),
    _field("requested_replication_count", pa.int64()),
    _field("used_replication_count", pa.int64()),
    _field("exceedance_count", pa.int64(), nullable=True),
    _field("block_length", pa.int64(), nullable=True),
    _field("segment_count", pa.int64()),
    _field("segment_manifest_id", pa.string(), nullable=True),
    _field("complete_origin_count", pa.int64()),
    _field("inferential_origin_count", pa.int64()),
    _field("short_segment_count", pa.int64()),
    _field("short_segment_lengths", pa.list_(pa.int64())),
    _field("effective_block_lengths", pa.list_(pa.int64())),
    _field("cap_reason_codes", pa.list_(pa.string())),
    _field("distribution_checksum", pa.string(), nullable=True),
    _field("stopping_reason", pa.string()),
    *_AGGREGATE_VALUE_FIELDS,
)
_COHORT_SCHEMA = _schema(
    *_AGGREGATE_PREFIX,
    _field("cohort_index", pa.int8()),
    _field("scheduled_origin_count", pa.int64()),
    _field("complete_origin_count", pa.int64()),
    _field("gap_count", pa.int64()),
    _field("gap_run_count", pa.int64()),
    _field("gap_run_lengths", pa.list_(pa.int64())),
    _field("longest_contiguous_segment", pa.int64()),
    _field("evidence_tier", pa.string(), nullable=True),
    _field("tier_cap_reason_code", pa.string(), nullable=True),
    *_AGGREGATE_VALUE_FIELDS,
)
_FAILURE_COUNT_SCHEMA = _schema(
    *_AGGREGATE_PREFIX,
    _field("failure_reason_code", pa.string()),
    _field("failure_count", pa.int64()),
)


@dataclass(frozen=True, slots=True)
class BacktestTableContract:
    """One exact logical table and partition/path contract."""

    schema_name: str
    relative_path_template: str
    primary_key: tuple[str, ...]
    arrow_schema: pa.Schema

    @property
    def schema_version(self) -> str:
        return BACKTEST_SCHEMA_VERSION

    def render_path(
        self,
        *,
        part_number: object,
        horizon_sessions: object = None,
        target_year: object = None,
        window_size: object = None,
    ) -> str:
        if type(part_number) is not int or not 0 <= part_number <= 99_999:
            raise _error("BACKTEST_PARTITION_INVALID", "part_number")
        values: dict[str, int] = {"part_number": part_number}
        required = {
            field_name
            for field_name in ("horizon_sessions", "target_year", "window_size")
            if "{" + field_name + "}" in self.relative_path_template
        }
        supplied = {
            "horizon_sessions": horizon_sessions,
            "target_year": target_year,
            "window_size": window_size,
        }
        for field_name, raw in supplied.items():
            if field_name in required:
                if type(raw) is not int or _PARTITION_VALUE.fullmatch(str(raw)) is None:
                    raise _error("BACKTEST_PARTITION_INVALID", field_name)
                values[field_name] = raw
            elif raw is not None:
                raise _error("BACKTEST_PARTITION_INAPPLICABLE", field_name)
        if values.get("horizon_sessions") not in {None, 1, 10}:
            raise _error("BACKTEST_PARTITION_INVALID", "horizon_sessions")
        if "target_year" in values and not 1970 <= values["target_year"] <= 2100:
            raise _error("BACKTEST_PARTITION_INVALID", "target_year")
        if "window_size" in values and values["window_size"] not in {60, 250}:
            raise _error("BACKTEST_PARTITION_INVALID", "window_size")
        return self.relative_path_template.format(**values)


_BASE_AGGREGATE_KEY = (
    "protocol_calculation_id",
    "horizon_sessions",
    "model_id",
    "evaluation_method",
    "confidence_level",
    "metric_id",
    "slice_type",
    "slice_id",
)

BACKTEST_TABLE_CONTRACTS: Final[Mapping[str, BacktestTableContract]] = MappingProxyType(
    {
        "schedule": BacktestTableContract(
            "schedule",
            "backtest/tables/schedule.v2/horizon_sessions={horizon_sessions}/part-{part_number:05d}.parquet",
            ("protocol_calculation_id", "horizon_sessions", "expected_schedule_index"),
            _SCHEDULE_SCHEMA,
        ),
        "forecast": BacktestTableContract(
            "forecast",
            "backtest/tables/forecast.v2/horizon_sessions={horizon_sessions}/target_year={target_year}/part-{part_number:05d}.parquet",
            (
                "protocol_calculation_id",
                "horizon_sessions",
                "expected_schedule_index",
                "model_id",
                "evaluation_method",
                "confidence_level",
                "risk_measure",
            ),
            _FORECAST_SCHEMA,
        ),
        "realization": BacktestTableContract(
            "realization",
            "backtest/tables/realization.v2/horizon_sessions={horizon_sessions}/target_year={target_year}/part-{part_number:05d}.parquet",
            (
                "protocol_calculation_id",
                "horizon_sessions",
                "expected_schedule_index",
                "realization_policy_id",
            ),
            _REALIZATION_SCHEMA,
        ),
        "observation": BacktestTableContract(
            "observation",
            "backtest/tables/observation.v2/horizon_sessions={horizon_sessions}/target_year={target_year}/part-{part_number:05d}.parquet",
            (
                "protocol_calculation_id",
                "horizon_sessions",
                "expected_schedule_index",
                "model_id",
                "evaluation_method",
                "confidence_level",
            ),
            _OBSERVATION_SCHEMA,
        ),
        "summary": BacktestTableContract(
            "summary",
            "backtest/tables/summary.v2/part-{part_number:05d}.parquet",
            _BASE_AGGREGATE_KEY,
            _SUMMARY_SCHEMA,
        ),
        "rolling": BacktestTableContract(
            "rolling",
            "backtest/tables/rolling.v2/window_size={window_size}/part-{part_number:05d}.parquet",
            (*_BASE_AGGREGATE_KEY, "window_size", "window_end_session"),
            _ROLLING_SCHEMA,
        ),
        "regime": BacktestTableContract(
            "regime",
            "backtest/tables/regime.v2/part-{part_number:05d}.parquet",
            (*_BASE_AGGREGATE_KEY, "regime"),
            _REGIME_SCHEMA,
        ),
        "score-comparison": BacktestTableContract(
            "score-comparison",
            "backtest/tables/score-comparison.v2/part-{part_number:05d}.parquet",
            (
                *_BASE_AGGREGATE_KEY,
                "candidate_model_id",
                "candidate_evaluation_method",
                "challenger_model_id",
                "challenger_evaluation_method",
                "score_id",
            ),
            _SCORE_COMPARISON_SCHEMA,
        ),
        "bootstrap-evidence": BacktestTableContract(
            "bootstrap-evidence",
            "backtest/tables/bootstrap-evidence.v2/part-{part_number:05d}.parquet",
            (*_BASE_AGGREGATE_KEY, "stream_manifest_id"),
            _BOOTSTRAP_SCHEMA,
        ),
        "cohort": BacktestTableContract(
            "cohort",
            "backtest/tables/cohort.v2/part-{part_number:05d}.parquet",
            (*_BASE_AGGREGATE_KEY, "cohort_index"),
            _COHORT_SCHEMA,
        ),
        "failure-count": BacktestTableContract(
            "failure-count",
            "backtest/tables/failure-count.v2/part-{part_number:05d}.parquet",
            (*_BASE_AGGREGATE_KEY, "failure_reason_code"),
            _FAILURE_COUNT_SCHEMA,
        ),
    }
)

BACKTEST_SCHEMA_CATALOG: Final[Mapping[str, str]] = MappingProxyType(
    {
        **{name: BACKTEST_SCHEMA_VERSION for name in BACKTEST_JSON_ARTIFACT_PATHS},
        **{name: contract.schema_version for name, contract in BACKTEST_TABLE_CONTRACTS.items()},
    }
)


def require_backtest_schema_catalog(value: object) -> Mapping[str, str]:
    """Accept only the complete exact generation-2 catalog."""

    if not isinstance(value, Mapping) or dict(value) != dict(BACKTEST_SCHEMA_CATALOG):
        raise _error("BACKTEST_SCHEMA_CATALOG_INVALID", "schema_catalog")
    return BACKTEST_SCHEMA_CATALOG


__all__ = [
    "BACKTEST_DASHBOARD_JOIN_SCHEMA_NAME",
    "BACKTEST_EVALUATION_CONTEXT_SCHEMA_NAME",
    "BACKTEST_EVIDENCE_CONTEXT_SCHEMA_NAME",
    "BACKTEST_FORECAST_CONTEXT_SCHEMA_NAME",
    "BACKTEST_JSON_ARTIFACT_PATHS",
    "BACKTEST_PROMOTION_ASSESSMENT_SCHEMA_NAME",
    "BACKTEST_PROTOCOL_SCHEMA_NAME",
    "BACKTEST_REALIZATION_CONTEXT_SCHEMA_NAME",
    "BACKTEST_SCHEMA_CATALOG",
    "BACKTEST_TABLE_CONTRACTS",
    "BacktestSchemaError",
    "BacktestTableContract",
    "require_backtest_schema_catalog",
]
