"""Sealed M6 backtest artifact packages and exact logical-table reads.

This module is a persistence boundary.  It validates and stores already-computed
backtest documents and rows; it never derives forecasts, realizations, scores, or
promotion outcomes.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from functools import cache
from hashlib import sha256
from pathlib import Path
from typing import Any, Final, cast

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]

from equity_risk_engine.backtesting.contracts import (
    BACKTEST_CONTRACT_ID,
    BACKTEST_SCHEMA_VERSION,
    ExactSealedPackageReference,
)
from equity_risk_engine.backtesting.evaluation import (
    EVIDENCE_PRESENTATION_BLOCK_ORDER,
    TERMINAL_EVIDENCE_POLICY_ID,
    AggregateEvidenceSourceKind,
    BacktestEvaluationResult,
    BacktestEvaluationSnapshot,
    BacktestTerminalEvidence,
    _require_aggregate_evidence_inventory,
    project_evaluation_aggregate_rows,
)
from equity_risk_engine.backtesting.one_session import (
    CONDITIONAL_PERMUTATION_POLICY_ID,
    FINITE_BERNOULLI_POLICY_ID,
    HOLM_POLICY_ID,
    MINIMUM_INFERENCE_OBSERVATIONS,
    PREDICTIVE_MASS_TOLERANCE,
    PROMOTION_SAMPLE_OBSERVATIONS,
    STATIONARY_BOOTSTRAP_POLICY_ID,
    CalibrationEvidenceInterpretation,
    ScreenClassification,
)
from equity_risk_engine.backtesting.overlap import OVERLAP_POLICY_ID
from equity_risk_engine.backtesting.schemas import (
    BACKTEST_DASHBOARD_JOIN_SCHEMA_NAME,
    BACKTEST_EVALUATION_CONTEXT_SCHEMA_NAME,
    BACKTEST_EVIDENCE_CONTEXT_SCHEMA_NAME,
    BACKTEST_FORECAST_CONTEXT_SCHEMA_NAME,
    BACKTEST_JSON_ARTIFACT_PATHS,
    BACKTEST_PROMOTION_ASSESSMENT_SCHEMA_NAME,
    BACKTEST_PROTOCOL_SCHEMA_NAME,
    BACKTEST_REALIZATION_CONTEXT_SCHEMA_NAME,
    BACKTEST_TABLE_CONTRACTS,
    BacktestTableContract,
)
from equity_risk_engine.backtesting.streams import (
    BACKTEST_SEMANTIC_STREAMS_ID,
    FINITE_LR_REPLICATION_LADDER,
    SCORE_REPLICATION_LADDER,
    BacktestStreamPurpose,
)
from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.domain.market_time import to_utc_instant
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode, ResultAvailability
from equity_risk_engine.persistence.advanced_risk_artifacts import (
    PARQUET_COMPRESSION,
    PARQUET_COMPRESSION_LEVEL,
    PARQUET_DATA_PAGE_VERSION,
    PARQUET_FORMAT_VERSION,
    PARQUET_MAX_PART_ROWS,
    PARQUET_MAX_ROW_GROUP_ROWS,
    AdvancedRiskArtifactError,
    _validate_json_schema,
)
from equity_risk_engine.persistence.contracts import (
    ATTEMPT_MANIFEST_PATH,
    CALCULATION_MANIFEST_PATH,
    CHECKSUM_MANIFEST_PATH,
    SEAL_PATH,
    PersistenceContractError,
    SealedPackage,
    SourceCellLocator,
    build_sealed_package,
    read_sealed_artifact,
    read_sealed_calculation,
    require_schema_compatible,
    validate_sealed_package,
)
from equity_risk_engine.valuation.retail import HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID


class BacktestArtifactError(ValueError):
    """Stable fail-closed M6 package, table, graph, or source-cell error."""

    __slots__ = ("code", "field")

    def __init__(self, code: str | FailureCode, *, field: str) -> None:
        self.code = FailureCode(str(code))
        self.field = field
        super().__init__(f"{self.code}: invalid {field}")


def _error(code: str, field: str) -> BacktestArtifactError:
    return BacktestArtifactError(code, field=field)


class BacktestNodeKind(StrEnum):
    PROTOCOL = "PROTOCOL"
    FORECAST = "FORECAST"
    REALIZATION = "REALIZATION"
    EVALUATION = "EVALUATION"
    EVIDENCE = "EVIDENCE"
    PROMOTION_ASSESSMENT = "PROMOTION_ASSESSMENT"


_COMPATIBLE_SCHEMA_VERSIONS: ContextVar[dict[str, str] | None] = ContextVar(
    "equity_risk_engine_backtest_artifact_compatible_schema_versions",
    default=None,
)
_COMPATIBLE_WRITER_SCHEMAS: ContextVar[dict[str, bytes] | None] = ContextVar(
    "equity_risk_engine_backtest_artifact_compatible_writer_schemas",
    default=None,
)


def _artifact_schema_version(schema_name: str) -> str:
    versions = _COMPATIBLE_SCHEMA_VERSIONS.get()
    return (
        BACKTEST_SCHEMA_VERSION
        if versions is None
        else versions.get(
            schema_name,
            BACKTEST_SCHEMA_VERSION,
        )
    )


_NODE_RUN_TYPES: Final = {
    BacktestNodeKind.PROTOCOL: frozenset({RunType.BACKTEST_PROTOCOL}),
    BacktestNodeKind.FORECAST: frozenset({RunType.BACKTEST_FORECAST}),
    BacktestNodeKind.REALIZATION: frozenset(
        {RunType.HPL_REALIZATION, RunType.TOTAL_RETURN_REALIZATION}
    ),
    BacktestNodeKind.EVALUATION: frozenset({RunType.BACKTEST_EVALUATION_SNAPSHOT}),
    BacktestNodeKind.EVIDENCE: frozenset({RunType.BACKTEST_EVIDENCE}),
    BacktestNodeKind.PROMOTION_ASSESSMENT: frozenset({RunType.BACKTEST_PROMOTION_ASSESSMENT}),
}

_NODE_JSON_SCHEMAS: Final = {
    BacktestNodeKind.PROTOCOL: (BACKTEST_PROTOCOL_SCHEMA_NAME,),
    BacktestNodeKind.FORECAST: (BACKTEST_FORECAST_CONTEXT_SCHEMA_NAME,),
    BacktestNodeKind.REALIZATION: (BACKTEST_REALIZATION_CONTEXT_SCHEMA_NAME,),
    BacktestNodeKind.EVALUATION: (BACKTEST_EVALUATION_CONTEXT_SCHEMA_NAME,),
    BacktestNodeKind.EVIDENCE: (
        BACKTEST_EVIDENCE_CONTEXT_SCHEMA_NAME,
        BACKTEST_DASHBOARD_JOIN_SCHEMA_NAME,
    ),
    BacktestNodeKind.PROMOTION_ASSESSMENT: (BACKTEST_PROMOTION_ASSESSMENT_SCHEMA_NAME,),
}
_AGGREGATE_TABLE_NAMES: Final = frozenset(
    {
        "summary",
        "rolling",
        "regime",
        "score-comparison",
        "bootstrap-evidence",
        "cohort",
        "failure-count",
    }
)
_EVIDENCE_COPY_TABLE_NAMES: Final = frozenset({"observation"}) | _AGGREGATE_TABLE_NAMES
_NODE_REQUIRED_TABLES: Final = {
    BacktestNodeKind.PROTOCOL: frozenset({"schedule"}),
    BacktestNodeKind.FORECAST: frozenset({"forecast"}),
    BacktestNodeKind.REALIZATION: frozenset(),
    BacktestNodeKind.EVALUATION: frozenset({"realization", "observation"}) | _AGGREGATE_TABLE_NAMES,
    BacktestNodeKind.EVIDENCE: _EVIDENCE_COPY_TABLE_NAMES,
    BacktestNodeKind.PROMOTION_ASSESSMENT: frozenset(),
}
_NODE_ALLOWED_TABLES: Final = {
    BacktestNodeKind.PROTOCOL: frozenset({"schedule"}),
    BacktestNodeKind.FORECAST: frozenset({"forecast"}),
    BacktestNodeKind.REALIZATION: frozenset(),
    BacktestNodeKind.EVALUATION: frozenset({"realization", "observation"}) | _AGGREGATE_TABLE_NAMES,
    BacktestNodeKind.EVIDENCE: _EVIDENCE_COPY_TABLE_NAMES,
    BacktestNodeKind.PROMOTION_ASSESSMENT: frozenset(),
}
_M6_RUN_TYPES: Final = frozenset(
    run_type for values in _NODE_RUN_TYPES.values() for run_type in values
)
_RESERVED_PATHS: Final = frozenset(
    {CALCULATION_MANIFEST_PATH, ATTEMPT_MANIFEST_PATH, CHECKSUM_MANIFEST_PATH, SEAL_PATH}
)
_PARQUET_POLICY_METADATA: Final[dict[bytes, bytes]] = {
    b"engine.parquet.format_version": PARQUET_FORMAT_VERSION.encode("ascii"),
    b"engine.parquet.data_page_version": PARQUET_DATA_PAGE_VERSION.encode("ascii"),
    b"engine.parquet.compression": PARQUET_COMPRESSION.encode("ascii"),
    b"engine.parquet.compression_level": str(PARQUET_COMPRESSION_LEVEL).encode("ascii"),
    b"engine.parquet.max_row_group_rows": str(PARQUET_MAX_ROW_GROUP_ROWS).encode("ascii"),
    b"engine.parquet.max_part_rows": str(PARQUET_MAX_PART_ROWS).encode("ascii"),
}
_EXPECTED_CANDIDATE_SHAPES: Final = (
    (1, "DELTA_NORMAL", "ANALYTICAL", "CANDIDATE"),
    (
        1,
        "FILTERED_HISTORICAL_SIMULATION",
        "DETERMINISTIC_FILTERED_HISTORICAL_1D",
        "CANDIDATE",
    ),
    (1, "HISTORICAL_SIMULATION", "EMPIRICAL_HISTORICAL", "CANDIDATE"),
    (1, "STUDENT_T", "ANALYTICAL_DELTA_T", "CANDIDATE"),
    (
        10,
        "FILTERED_HISTORICAL_SIMULATION",
        "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
        "DIAGNOSTIC_CANDIDATE",
    ),
    (
        10,
        "HISTORICAL_SIMULATION",
        "DIRECT_HISTORICAL_10D_CONTROL",
        "MANDATORY_DIAGNOSTIC_CHALLENGER",
    ),
)


def _frozen(value: object) -> object:
    if isinstance(value, list):
        return tuple(_frozen(item) for item in value)
    return value


def _canonical_scalar(value: object, field: pa.Field) -> object:
    if value is None:
        if not field.nullable:
            raise _error("BACKTEST_TABLE_NULL_INVALID", field.name)
        return None
    data_type = field.type
    if pa.types.is_string(data_type):
        if type(value) is not str or not value or "\x00" in value:
            raise _error("BACKTEST_TABLE_VALUE_INVALID", field.name)
        return value
    if pa.types.is_boolean(data_type):
        if type(value) is not bool:
            raise _error("BACKTEST_TABLE_VALUE_INVALID", field.name)
        return value
    if pa.types.is_integer(data_type):
        if type(value) is not int:
            raise _error("BACKTEST_TABLE_VALUE_INVALID", field.name)
        bit_width = cast(Any, data_type).bit_width
        lower = -(2 ** (bit_width - 1))
        upper = 2 ** (bit_width - 1) - 1
        if not lower <= value <= upper:
            raise _error("BACKTEST_TABLE_VALUE_INVALID", field.name)
        return value
    if pa.types.is_floating(data_type):
        if type(value) is not float or not math.isfinite(value):
            raise _error("BACKTEST_TABLE_VALUE_INVALID", field.name)
        return 0.0 if value == 0.0 else value
    if pa.types.is_date32(data_type):
        if type(value) is not date or not 1970 <= value.year <= 2100:
            raise _error("BACKTEST_TABLE_VALUE_INVALID", field.name)
        return value
    if pa.types.is_timestamp(data_type):
        if type(value) is not datetime:
            raise _error("BACKTEST_TABLE_VALUE_INVALID", field.name)
        try:
            checked_instant = to_utc_instant(value)
        except ValueError:
            raise _error("BACKTEST_TABLE_VALUE_INVALID", field.name) from None
        if not 1970 <= checked_instant.year <= 2100:
            raise _error("BACKTEST_TABLE_VALUE_INVALID", field.name)
        return checked_instant
    if pa.types.is_list(data_type):
        if type(value) not in {list, tuple}:
            raise _error("BACKTEST_TABLE_VALUE_INVALID", field.name)
        item_field = cast(Any, data_type).value_field
        checked_items = tuple(
            _canonical_scalar(item, item_field) for item in cast(Sequence[object], value)
        )
        if field.name.endswith("codes"):
            canonical_codes = cast(tuple[str, ...], checked_items)
            if canonical_codes != tuple(sorted(set(canonical_codes))):
                raise _error("BACKTEST_TABLE_VALUE_INVALID", field.name)
        return checked_items
    raise _error("BACKTEST_TABLE_TYPE_UNSUPPORTED", field.name)


def _canonical_primary_key_scalar(value: object, field: pa.Field) -> object:
    if pa.types.is_date32(field.type) and type(value) is str:
        try:
            value = date.fromisoformat(value)
        except ValueError:
            raise _error("SOURCE_CELL_PRIMARY_KEY_INVALID", field.name) from None
    elif pa.types.is_timestamp(field.type) and type(value) is str:
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise _error("SOURCE_CELL_PRIMARY_KEY_INVALID", field.name) from None
    return _canonical_scalar(value, field)


@dataclass(frozen=True, slots=True, init=False)
class BacktestTableRow:
    """One immutable, exactly typed M6 table row."""

    schema_name: str
    values: tuple[object, ...]

    def __init__(self, schema_name: object, values: object) -> None:
        if type(schema_name) is not str or schema_name not in BACKTEST_TABLE_CONTRACTS:
            raise _error("BACKTEST_TABLE_SCHEMA_INVALID", "schema_name")
        if not isinstance(values, Mapping):
            raise _error("BACKTEST_TABLE_ROW_INVALID", schema_name)
        contract = BACKTEST_TABLE_CONTRACTS[schema_name]
        raw = cast(Mapping[object, object], values)
        names = tuple(field.name for field in contract.arrow_schema)
        if set(raw) != set(names) or any(type(key) is not str for key in raw):
            raise _error("BACKTEST_TABLE_ROW_INVALID", schema_name)
        checked = tuple(
            _canonical_scalar(raw[name], field)
            for name, field in zip(names, contract.arrow_schema, strict=True)
        )
        object.__setattr__(self, "schema_name", schema_name)
        object.__setattr__(self, "values", checked)

    @classmethod
    def _from_decoded(cls, schema_name: str, values: Mapping[str, object]) -> BacktestTableRow:
        return cls(schema_name, values)

    def as_mapping(self) -> dict[str, object]:
        fields = BACKTEST_TABLE_CONTRACTS[self.schema_name].arrow_schema
        return {
            field.name: _frozen(value) for field, value in zip(fields, self.values, strict=True)
        }

    def __getitem__(self, field: str) -> object:
        fields = BACKTEST_TABLE_CONTRACTS[self.schema_name].arrow_schema
        index = fields.get_field_index(field)
        if index < 0:
            raise KeyError(field)
        return self.values[index]


def _row_key(row: BacktestTableRow) -> tuple[object, ...]:
    contract = BACKTEST_TABLE_CONTRACTS[row.schema_name]
    return tuple(row[field] for field in contract.primary_key)


@dataclass(frozen=True, slots=True, init=False)
class BacktestTable:
    """One nonempty immutable logical table in canonical primary-key order."""

    schema_name: str
    rows: tuple[BacktestTableRow, ...]

    def __init__(self, schema_name: object, rows: object) -> None:
        if type(schema_name) is not str or schema_name not in BACKTEST_TABLE_CONTRACTS:
            raise _error("BACKTEST_TABLE_SCHEMA_INVALID", "schema_name")
        if isinstance(rows, (str, bytes, bytearray, Mapping)):
            raise _error("BACKTEST_TABLE_ROWS_INVALID", schema_name)
        try:
            raw_rows = tuple(cast(Iterator[object], iter(cast(Any, rows))))
        except TypeError:
            raise _error("BACKTEST_TABLE_ROWS_INVALID", schema_name) from None
        checked = tuple(
            row if type(row) is BacktestTableRow else BacktestTableRow(schema_name, row)
            for row in raw_rows
        )
        if not checked or any(row.schema_name != schema_name for row in checked):
            raise _error("BACKTEST_TABLE_ROWS_INVALID", schema_name)
        keys = tuple(_row_key(row) for row in checked)
        if any(current <= previous for previous, current in zip(keys, keys[1:], strict=False)):
            code = (
                "BACKTEST_TABLE_PRIMARY_KEY_DUPLICATE"
                if len(set(keys)) != len(keys)
                else "BACKTEST_TABLE_ROW_ORDER_INVALID"
            )
            raise _error(code, schema_name)
        object.__setattr__(self, "schema_name", schema_name)
        object.__setattr__(self, "rows", checked)


def build_backtest_table(schema_name: object, rows: object) -> BacktestTable:
    """Copy and validate precomputed rows without deriving table values."""

    return BacktestTable(schema_name, rows)


def backtest_table_logical_digest(table: object) -> str:
    """Hash schema identity, ordered key fields, and canonical key-ordered rows."""

    if type(table) is not BacktestTable:
        raise _error("BACKTEST_TABLE_INVALID", "table")
    contract = BACKTEST_TABLE_CONTRACTS[table.schema_name]
    return canonical_sha256_id(
        {
            "primary_key": list(contract.primary_key),
            "rows": [row.as_mapping() for row in table.rows],
            "schema_name": table.schema_name,
            "schema_version": _artifact_schema_version(table.schema_name),
        }
    )


def _schema_root() -> Path:
    packaged = Path(__file__).resolve().parents[1] / "schemas"
    if packaged.is_dir():
        return packaged
    source = Path(__file__).resolve().parents[3] / "schemas"
    if source.is_dir():
        return source
    raise _error("BACKTEST_JSON_SCHEMA_SOURCE_MISSING", "schemas")


@cache
def _schema_source(schema_name: str) -> dict[str, Any]:
    if schema_name not in BACKTEST_JSON_ARTIFACT_PATHS:
        raise _error("BACKTEST_JSON_SCHEMA_INVALID", schema_name)
    path = _schema_root() / f"{schema_name}.v2.schema.json"
    try:
        source = json.loads(
            path.read_bytes(),
            object_pairs_hook=_reject_duplicate_pairs,
            parse_constant=_reject_nonfinite,
        )
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        raise _error("BACKTEST_JSON_SCHEMA_SOURCE_INVALID", schema_name) from None
    if type(source) is not dict:
        raise _error("BACKTEST_JSON_SCHEMA_SOURCE_INVALID", schema_name)
    return cast(dict[str, Any], source)


def _reject_duplicate_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_nonfinite(value: str) -> None:
    raise ValueError(value)


def _require_canonical_code_arrays(value: object) -> None:
    if type(value) is dict:
        for key, item in cast(dict[str, object], value).items():
            if (
                key.endswith("codes")
                and type(item) is list
                and (any(type(code) is not str for code in item) or item != sorted(set(item)))
            ):
                raise ValueError("noncanonical code array")
            _require_canonical_code_arrays(item)
    elif type(value) is list:
        for item in cast(list[object], value):
            _require_canonical_code_arrays(item)


def _resolve_local_schema_ref(reference: object, root: Mapping[str, Any]) -> Mapping[str, Any]:
    if type(reference) is not str or not reference.startswith("#/"):
        raise ValueError("unsupported schema reference")
    current: object = root
    for raw_part in reference[2:].split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if type(current) is not dict or part not in current:
            raise ValueError("invalid schema reference")
        current = cast(dict[str, Any], current)[part]
    if type(current) is not dict:
        raise ValueError("invalid schema reference")
    return cast(Mapping[str, Any], current)


def _schema_branch_applies(
    value: object, schema: Mapping[str, Any], root: Mapping[str, Any]
) -> bool:
    if "$ref" in schema:
        return _schema_branch_applies(value, _resolve_local_schema_ref(schema["$ref"], root), root)
    expected = schema.get("type")
    if type(expected) is str:
        matches = {
            "array": type(value) is list,
            "boolean": type(value) is bool,
            "integer": type(value) is int,
            "null": value is None,
            "number": type(value) in {int, float},
            "object": type(value) is dict,
            "string": type(value) is str,
        }.get(expected, False)
        if not matches:
            return False
    if "const" in schema and value != schema["const"]:
        return False
    enum = schema.get("enum")
    return not (type(enum) is list and value not in enum)


def _validate_schema_limits(
    value: object, schema: Mapping[str, Any], root: Mapping[str, Any]
) -> None:
    if "$ref" in schema:
        _validate_schema_limits(value, _resolve_local_schema_ref(schema["$ref"], root), root)
    if type(value) is str:
        maximum_length = schema.get("maxLength")
        if type(maximum_length) is int and len(value) > maximum_length:
            raise ValueError("schema maxLength")
    elif type(value) is dict:
        typed = cast(dict[str, object], value)
        minimum_properties = schema.get("minProperties")
        maximum_properties = schema.get("maxProperties")
        if type(minimum_properties) is int and len(typed) < minimum_properties:
            raise ValueError("schema minProperties")
        if type(maximum_properties) is int and len(typed) > maximum_properties:
            raise ValueError("schema maxProperties")
        properties = schema.get("properties", {})
        if type(properties) is dict:
            typed_properties = cast(dict[str, Any], properties)
            for name, child in typed_properties.items():
                if name in typed and type(child) is dict:
                    _validate_schema_limits(typed[name], child, root)
            additional = schema.get("additionalProperties")
            if type(additional) is dict:
                for name in set(typed).difference(typed_properties):
                    _validate_schema_limits(typed[name], additional, root)
    elif type(value) is list:
        prefix = schema.get("prefixItems", [])
        if type(prefix) is list:
            for item, child in zip(value, prefix, strict=False):
                if type(child) is dict:
                    _validate_schema_limits(item, child, root)
        items = schema.get("items")
        if type(items) is dict:
            start = len(prefix) if type(prefix) is list else 0
            for item in value[start:]:
                _validate_schema_limits(item, items, root)
    for keyword in ("allOf", "oneOf", "anyOf"):
        branches = schema.get(keyword, [])
        if type(branches) is list:
            for branch in branches:
                if type(branch) is dict and _schema_branch_applies(value, branch, root):
                    _validate_schema_limits(value, branch, root)


def _decode_document(content: bytes, schema_name: str) -> Any:
    try:
        payload = json.loads(
            content,
            object_pairs_hook=_reject_duplicate_pairs,
            parse_constant=_reject_nonfinite,
        )
        if type(payload) not in {dict, list} or canonical_json_bytes(payload) != content:
            raise ValueError
        writer_schemas = _COMPATIBLE_WRITER_SCHEMAS.get()
        writer_schema = None if writer_schemas is None else writer_schemas.get(schema_name)
        if writer_schema is None:
            schema_source = _schema_source(schema_name)
        else:
            schema_source = json.loads(
                writer_schema,
                object_pairs_hook=_reject_duplicate_pairs,
                parse_constant=_reject_nonfinite,
            )
            if type(schema_source) is not dict:
                raise ValueError
        writer_version = _artifact_schema_version(schema_name)
        if writer_schema is None and writer_version != BACKTEST_SCHEMA_VERSION:
            schema_source = deepcopy(schema_source)
            schema_source["schema_version"] = writer_version
            properties = schema_source.get("properties")
            if type(properties) is not dict or type(properties.get("schema_version")) is not dict:
                raise ValueError
            cast(dict[str, object], properties["schema_version"])["const"] = writer_version
        _validate_json_schema(payload, schema_source, field=schema_name)
        _validate_schema_limits(payload, schema_source, schema_source)
        _require_canonical_code_arrays(payload)
    except AdvancedRiskArtifactError:
        raise _error("BACKTEST_JSON_SCHEMA_MISMATCH", schema_name) from None
    except (UnicodeError, json.JSONDecodeError, TypeError, ValueError):
        raise _error("BACKTEST_JSON_INVALID", schema_name) from None
    return payload


def _encode_document(value: object, schema_name: str) -> bytes:
    if type(value) is bytes:
        content = value
    elif isinstance(value, (Mapping, list, tuple)):
        try:
            content = canonical_json_bytes(value)
        except ValueError:
            raise _error("BACKTEST_JSON_INVALID", schema_name) from None
    else:
        raise _error("BACKTEST_JSON_INVALID", schema_name)
    _decode_document(content, schema_name)
    return content


def _arrow_schema(
    contract: BacktestTableContract, *, calculation_id: str, attempt_id: str
) -> pa.Schema:
    metadata = {
        b"engine.schema_name": contract.schema_name.encode(),
        b"engine.schema_version": _artifact_schema_version(contract.schema_name).encode("ascii"),
        b"calculation_id": calculation_id.encode(),
        b"attempt_id": attempt_id.encode(),
        b"engine.primary_key_fields": canonical_json_bytes(list(contract.primary_key)),
        **_PARQUET_POLICY_METADATA,
    }
    return contract.arrow_schema.with_metadata(metadata)


def _partition_values(table: BacktestTable, row: BacktestTableRow) -> tuple[int | None, ...]:
    name = table.schema_name
    horizon = (
        cast(int, row["horizon_sessions"])
        if name in {"schedule", "forecast", "realization", "observation"}
        else None
    )
    target_year = (
        cast(date, row["target_session"]).year
        if name in {"forecast", "realization", "observation"}
        else None
    )
    window_size = cast(int, row["window_size"]) if name == "rolling" else None
    return horizon, target_year, window_size


def _write_part(rows: Sequence[BacktestTableRow], schema: pa.Schema) -> bytes:
    sink = pa.BufferOutputStream()
    writer: Any = None
    try:
        writer = pq.ParquetWriter(
            sink,
            schema,
            version=PARQUET_FORMAT_VERSION,
            compression=PARQUET_COMPRESSION,
            compression_level=PARQUET_COMPRESSION_LEVEL,
            use_dictionary=False,
            write_statistics=True,
            data_page_version=PARQUET_DATA_PAGE_VERSION,
        )
        for offset in range(0, len(rows), PARQUET_MAX_ROW_GROUP_ROWS):
            chunk = rows[offset : offset + PARQUET_MAX_ROW_GROUP_ROWS]
            columns = [
                pa.array([row.values[index] for row in chunk], type=field.type)
                for index, field in enumerate(schema)
            ]
            writer.write_batch(pa.RecordBatch.from_arrays(columns, schema=schema))
        writer.close()
        return cast(bytes, sink.getvalue().to_pybytes())
    except (pa.ArrowException, OSError, TypeError, ValueError, OverflowError):
        if writer is not None:
            with suppress(pa.ArrowException, OSError):
                writer.close()
        raise _error("BACKTEST_PARQUET_WRITE_FAILED", "table") from None


def _serialize_table(
    table: BacktestTable, *, calculation_id: str, attempt_id: str
) -> dict[str, bytes]:
    contract = BACKTEST_TABLE_CONTRACTS[table.schema_name]
    grouped: dict[tuple[int | None, ...], list[BacktestTableRow]] = defaultdict(list)
    for row in table.rows:
        grouped[_partition_values(table, row)].append(row)
    artifacts: dict[str, bytes] = {}
    schema = _arrow_schema(contract, calculation_id=calculation_id, attempt_id=attempt_id)
    for partition in sorted(
        grouped, key=lambda item: tuple(-1 if value is None else value for value in item)
    ):
        rows = grouped[partition]
        horizon, target_year, window_size = partition
        for part_number, offset in enumerate(range(0, len(rows), PARQUET_MAX_PART_ROWS)):
            path = contract.render_path(
                part_number=part_number,
                horizon_sessions=horizon,
                target_year=target_year,
                window_size=window_size,
            )
            artifacts[path] = _write_part(rows[offset : offset + PARQUET_MAX_PART_ROWS], schema)
    return artifacts


def _artifact_files(package: SealedPackage) -> dict[str, bytes]:
    return {
        artifact.relative_path: artifact.content
        for artifact in package.files
        if artifact.relative_path not in _RESERVED_PATHS
    }


def _read_table(package: SealedPackage, schema_name: str, paths: Sequence[str]) -> BacktestTable:
    contract = BACKTEST_TABLE_CONTRACTS[schema_name]
    expected_schema = _arrow_schema(
        contract, calculation_id=package.calculation_id, attempt_id=package.attempt_id
    )
    rows_by_partition: dict[tuple[int | None, ...], list[BacktestTableRow]] = defaultdict(list)
    previous_partition_keys: dict[tuple[int | None, ...], tuple[object, ...]] = {}
    files = _artifact_files(package)
    for path in sorted(paths):
        try:
            parquet = pq.ParquetFile(pa.BufferReader(files[path]))
            metadata = parquet.metadata
            if (
                parquet.schema_arrow != expected_schema
                or parquet.schema_arrow.metadata != expected_schema.metadata
                or metadata.format_version != PARQUET_FORMAT_VERSION
                or metadata.num_rows <= 0
                or metadata.num_rows > PARQUET_MAX_PART_ROWS
            ):
                raise ValueError
            for group_index in range(metadata.num_row_groups):
                group = metadata.row_group(group_index)
                if not 0 < group.num_rows <= PARQUET_MAX_ROW_GROUP_ROWS:
                    raise ValueError
                for column_index in range(group.num_columns):
                    column = group.column(column_index)
                    if column.compression != PARQUET_COMPRESSION.upper() or not column.is_stats_set:
                        raise ValueError
                    if "DICTIONARY" in column.encodings:
                        raise ValueError
            decoded = parquet.read().to_pylist()
        except (pa.ArrowException, OSError, KeyError, TypeError, ValueError, OverflowError):
            raise _error("BACKTEST_PARQUET_INVALID", schema_name) from None
        part_rows = tuple(BacktestTableRow._from_decoded(schema_name, row) for row in decoded)
        if any(
            _row_key(current) <= _row_key(previous)
            for previous, current in zip(part_rows, part_rows[1:], strict=False)
        ):
            raise _error("BACKTEST_TABLE_ROW_ORDER_INVALID", schema_name)
        partition = _partition_values(BacktestTable(schema_name, (part_rows[0],)), part_rows[0])
        if any(
            _partition_values(BacktestTable(schema_name, (row,)), row) != partition
            for row in part_rows
        ):
            raise _error("BACKTEST_PARTITION_INVALID", schema_name)
        horizon, target_year, window_size = partition
        try:
            part_number = int(path.rsplit("part-", 1)[1].removesuffix(".parquet"))
            expected_path = contract.render_path(
                part_number=part_number,
                horizon_sessions=horizon,
                target_year=target_year,
                window_size=window_size,
            )
        except (IndexError, ValueError):
            raise _error("BACKTEST_PARTITION_INVALID", schema_name) from None
        if path != expected_path:
            raise _error("BACKTEST_PARTITION_INVALID", schema_name)
        prior_key = previous_partition_keys.get(partition)
        if prior_key is not None and _row_key(part_rows[0]) <= prior_key:
            raise _error("BACKTEST_TABLE_ROW_ORDER_INVALID", schema_name)
        previous_partition_keys[partition] = _row_key(part_rows[-1])
        for row in part_rows:
            rows_by_partition[_partition_values(BacktestTable(schema_name, (row,)), row)].append(
                row
            )
    canonical_rows = tuple(
        sorted((row for part in rows_by_partition.values() for row in part), key=_row_key)
    )
    table = BacktestTable(schema_name, canonical_rows)
    expected_paths = set(
        _serialize_table(
            table, calculation_id=package.calculation_id, attempt_id=package.attempt_id
        )
    )
    if expected_paths != set(paths):
        raise _error("BACKTEST_PARTITION_INVALID", schema_name)
    return table


@dataclass(frozen=True, slots=True)
class ValidatedBacktestPackage:
    """One validated M6 node with decoded documents and logical tables."""

    package: SealedPackage
    node_kind: BacktestNodeKind
    documents: tuple[tuple[str, bytes], ...]
    tables: tuple[BacktestTable, ...]
    writer_schemas: tuple[tuple[str, bytes], ...] = ()

    def document(self, schema_name: str) -> Any:
        try:
            content = dict(self.documents)[schema_name]
        except KeyError:
            raise _error("BACKTEST_ARTIFACT_NOT_FOUND", schema_name) from None
        token = _COMPATIBLE_SCHEMA_VERSIONS.set(dict(self.package.schema_catalog))
        schema_token = _COMPATIBLE_WRITER_SCHEMAS.set(dict(self.writer_schemas))
        try:
            return _decode_document(content, schema_name)
        finally:
            _COMPATIBLE_WRITER_SCHEMAS.reset(schema_token)
            _COMPATIBLE_SCHEMA_VERSIONS.reset(token)

    def table(self, schema_name: str) -> BacktestTable:
        for table in self.tables:
            if table.schema_name == schema_name:
                return table
        raise _error("BACKTEST_ARTIFACT_NOT_FOUND", schema_name)

    @property
    def table_digests(self) -> dict[str, str]:
        token = _COMPATIBLE_SCHEMA_VERSIONS.set(dict(self.package.schema_catalog))
        try:
            return {
                table.schema_name: backtest_table_logical_digest(table) for table in self.tables
            }
        finally:
            _COMPATIBLE_SCHEMA_VERSIONS.reset(token)


@dataclass(frozen=True, slots=True)
class BacktestPackageDependencies:
    """Exact external packages required to close one M6 dependency graph."""

    protocol: SealedPackage
    forecasts: tuple[SealedPackage, ...] = ()
    realizations: tuple[SealedPackage, ...] = ()
    evaluation: SealedPackage | None = None
    predecessor_evaluations: tuple[SealedPackage, ...] = ()
    evidence: SealedPackage | None = None
    promotion_assessment: SealedPackage | None = None
    current_risk: SealedPackage | None = None


def _object_document(validated: ValidatedBacktestPackage, schema_name: str) -> dict[str, Any]:
    value = validated.document(schema_name)
    if type(value) is not dict:
        raise _error("BACKTEST_JSON_SCHEMA_MISMATCH", schema_name)
    return cast(dict[str, Any], value)


@dataclass(frozen=True, slots=True)
class ValidatedBacktestGraph:
    """A sealed, referentially closed protocol-to-evidence graph."""

    protocol: ValidatedBacktestPackage
    forecasts: tuple[ValidatedBacktestPackage, ...]
    realizations: tuple[ValidatedBacktestPackage, ...]
    evaluation: ValidatedBacktestPackage | None
    predecessor_evaluations: tuple[ValidatedBacktestPackage, ...]
    evidence: ValidatedBacktestPackage | None
    promotion_assessment: ValidatedBacktestPackage | None
    current_risk: SealedPackage | None


def _node_for_run_type(run_type: RunType) -> BacktestNodeKind:
    for kind, run_types in _NODE_RUN_TYPES.items():
        if run_type in run_types:
            return kind
    raise _error("BACKTEST_RUN_TYPE_INVALID", "run_type")


def _table_schema_for_path(path: str) -> str | None:
    for schema_name, contract in BACKTEST_TABLE_CONTRACTS.items():
        prefix = contract.relative_path_template.split("{", 1)[0]
        if path.startswith(prefix):
            return schema_name
    return None


def _local_catalog(kind: BacktestNodeKind, tables: Sequence[BacktestTable]) -> dict[str, str]:
    return {
        **{name: BACKTEST_SCHEMA_VERSION for name in _NODE_JSON_SCHEMAS[kind]},
        **{table.schema_name: BACKTEST_SCHEMA_VERSION for table in tables},
    }


def _checked_tables(kind: BacktestNodeKind, tables: object) -> tuple[BacktestTable, ...]:
    if type(tables) is not tuple or any(type(table) is not BacktestTable for table in tables):
        raise _error("BACKTEST_TABLES_INVALID", kind.value)
    typed = cast(tuple[BacktestTable, ...], tables)
    names = tuple(table.schema_name for table in typed)
    if (
        len(names) != len(set(names))
        or not _NODE_REQUIRED_TABLES[kind].issubset(names)
        or any(name not in _NODE_ALLOWED_TABLES[kind] for name in names)
        or (kind is BacktestNodeKind.EVIDENCE and not names)
    ):
        raise _error("BACKTEST_TABLES_INVALID", kind.value)
    return tuple(sorted(typed, key=lambda table: table.schema_name))


def _checked_documents(kind: BacktestNodeKind, documents: object) -> tuple[tuple[str, bytes], ...]:
    if not isinstance(documents, Mapping) or set(documents) != set(_NODE_JSON_SCHEMAS[kind]):
        raise _error("BACKTEST_DOCUMENTS_INVALID", kind.value)
    output = tuple(
        sorted(
            (
                schema_name,
                _encode_document(
                    cast(Mapping[object, object], documents)[schema_name], schema_name
                ),
            )
            for schema_name in _NODE_JSON_SCHEMAS[kind]
        )
    )
    return output


def _expected_identity_fields(kind: BacktestNodeKind) -> tuple[str, str]:
    prefix = {
        BacktestNodeKind.PROTOCOL: "protocol",
        BacktestNodeKind.FORECAST: "forecast",
        BacktestNodeKind.REALIZATION: "realization",
        BacktestNodeKind.EVALUATION: "evaluation",
        BacktestNodeKind.EVIDENCE: "evidence",
        BacktestNodeKind.PROMOTION_ASSESSMENT: "assessment",
    }[kind]
    return f"{prefix}_calculation_id", f"{prefix}_attempt_id"


def _require_attempt_semantics(
    kind: BacktestNodeKind, payload: Mapping[str, Any], package: SealedPackage
) -> None:
    status = payload.get("status")
    accepted: dict[BacktestNodeKind, dict[object, frozenset[AttemptStatus]]] = {
        BacktestNodeKind.PROTOCOL: {
            None: frozenset({AttemptStatus.COMPLETED, AttemptStatus.COMPLETED_WITH_WARNINGS})
        },
        BacktestNodeKind.FORECAST: {
            "AVAILABLE": frozenset(
                {AttemptStatus.COMPLETED, AttemptStatus.COMPLETED_WITH_WARNINGS}
            ),
            "FAILED": frozenset({AttemptStatus.FAILED}),
            "CANCELLED": frozenset({AttemptStatus.CANCELLED}),
        },
        BacktestNodeKind.REALIZATION: {
            "AVAILABLE": frozenset(
                {AttemptStatus.COMPLETED, AttemptStatus.COMPLETED_WITH_WARNINGS}
            ),
            "FAILED": frozenset({AttemptStatus.FAILED, AttemptStatus.CANCELLED}),
        },
        BacktestNodeKind.EVALUATION: {
            "COMPLETE": frozenset({AttemptStatus.COMPLETED, AttemptStatus.COMPLETED_WITH_WARNINGS}),
            "PARTIAL": frozenset({AttemptStatus.PARTIAL, AttemptStatus.FAILED}),
            "PENDING": frozenset({AttemptStatus.PARTIAL, AttemptStatus.FAILED}),
        },
        BacktestNodeKind.EVIDENCE: {
            "COMPLETED": frozenset({AttemptStatus.COMPLETED}),
            "COMPLETED_WITH_WARNINGS": frozenset({AttemptStatus.COMPLETED_WITH_WARNINGS}),
            "PARTIAL": frozenset({AttemptStatus.PARTIAL}),
        },
        BacktestNodeKind.PROMOTION_ASSESSMENT: {
            None: frozenset({AttemptStatus.COMPLETED}),
        },
    }
    allowed = accepted[kind].get(status)
    if allowed is None or package.attempt_status not in allowed:
        raise _error("BACKTEST_ATTEMPT_STATUS_MISMATCH", "status")


def _realization_row_from_document(payload: Mapping[str, Any]) -> BacktestTableRow:
    return BacktestTableRow(
        "realization",
        {
            "protocol_calculation_id": payload["protocol_calculation_id"],
            "horizon_sessions": payload["horizon_sessions"],
            "expected_schedule_index": payload["expected_schedule_index"],
            "realization_policy_id": payload["realization_policy_id"],
            "forecast_origin_session": date.fromisoformat(payload["forecast_origin_session"]),
            "target_session": date.fromisoformat(payload["target_session"]),
            "realization_calculation_id": payload["realization_calculation_id"],
            "realization_attempt_id": payload["realization_attempt_id"],
            "realization_run_type": payload["run_type"],
            "realization_status": payload["status"],
            "reason_code": payload["failure_code"],
            "valuation_origin_id": payload["valuation_origin_id"],
            "portfolio_snapshot_id": payload["portfolio_snapshot_id"],
            "origin_market_snapshot_id": payload["origin_market_snapshot_id"],
            "terminal_market_snapshot_id": payload["terminal_market_snapshot_id"],
            "realization_id": payload["realization_id"],
            "source_realization_payload_digest": payload["source_realization_payload_digest"],
            "scoring_pnl": payload["scoring_pnl"],
            "realized_loss": payload["realized_loss"],
        },
    )


def _run_lengths(indices: Sequence[int]) -> tuple[int, ...]:
    if not indices:
        return ()
    lengths: list[int] = []
    length = 1
    for previous, current in zip(indices, indices[1:], strict=False):
        if current == previous + 1:
            length += 1
        else:
            lengths.append(length)
            length = 1
    lengths.append(length)
    return tuple(lengths)


def _require_protocol_contract(
    payload: Mapping[str, Any], schedule: BacktestTable, *, field: str
) -> None:
    parameters = cast(Mapping[str, Any], payload["calculation_parameters"])
    lock = cast(Mapping[str, Any], parameters["lock_spec"])
    direct_fields = (
        "backtest_contract_id",
        "calendar_id",
        "calendar_version",
        "start_target_date",
        "end_target_date",
        "historical_mode",
        "history_origin",
        "portfolio_mode",
        "provider_vintage_domain_id",
        "supported_horizons",
        "holdout_state",
    )
    lock_fields = (
        "retail_portfolio_scope_id",
        "currency",
        "provider_id",
        "provider_policy_id",
        "forecast_mode",
        "candidate_registry",
        "numerical_execution_profile_id",
        "dependency_lock_id",
        "scoring_policy_id",
        "bootstrap_policy_ids",
        "multiplicity_policy_id",
        "regime_policy_id",
        "realization_policy_ids",
        "comparison_registry",
        "promotion_gate_policy_id",
        "promotion_minimum_observations",
        "promotion_target_observations",
        "accepted_limitation_codes",
        "allowed_outcomes",
    )
    if (
        any(payload[name] != parameters[name] for name in direct_fields)
        or any(payload[name] != lock[name] for name in lock_fields)
        or payload["model_failure_policy"] != parameters["failure_policy_id"]
        or payload["calibration_frequency"] != parameters["calibration_policy_id"]
        or payload["fit_cache_policy"] != parameters["fit_cache_policy_id"]
        or payload["root_seed"] != str(parameters["semantic_root_seed"])
    ):
        raise _error("BACKTEST_PROTOCOL_LOCK_MISMATCH", "calculation_parameters")
    candidates = cast(list[dict[str, Any]], payload["candidate_registry"])
    candidate_shapes = tuple(
        (
            row["horizon_sessions"],
            row["model_family"],
            row["evaluation_method"],
            row["role"],
        )
        for row in candidates
    )
    if (
        candidate_shapes != _EXPECTED_CANDIDATE_SHAPES
        or len({row["model_id"] for row in candidates}) != 4
        or len({row["model_configuration_id"] for row in candidates}) != 4
        or payload["realization_policy_ids"]
        != sorted((HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID))
    ):
        raise _error("BACKTEST_PROTOCOL_LOCK_MISMATCH", "candidate_registry")
    schedule_keys = tuple(
        (cast(int, row["expected_schedule_index"]), cast(int, row["horizon_sessions"]))
        for row in schedule.rows
    )
    origin_indices = tuple(sorted({index for index, _ in schedule_keys}))
    expected_keys = {(index, horizon) for index in origin_indices for horizon in (1, 10)}
    one_session_targets = tuple(
        cast(date, row["target_session"]) for row in schedule.rows if row["horizon_sessions"] == 1
    )
    origins = cast(list[Mapping[str, Any]], parameters["origins"])
    origin_by_index = {row["expected_schedule_index"]: row for row in origins}
    if len(origin_by_index) != len(origins):
        raise _error("BACKTEST_PROTOCOL_LOCK_MISMATCH", "origins")
    for row in schedule.rows:
        origin = origin_by_index.get(row["expected_schedule_index"])
        if origin is None or (
            row["forecast_origin_session"]
            != date.fromisoformat(cast(str, origin["forecast_origin_session"]))
            or row["forecast_information_cutoff_at"]
            != datetime.fromisoformat(
                cast(str, origin["forecast_information_cutoff_at"]).replace("Z", "+00:00")
            )
            or row["cohort_index"] != origin["cohort_index"]
            or row["target_session"]
            != date.fromisoformat(
                cast(
                    str,
                    origin[
                        "one_session_target"
                        if row["horizon_sessions"] == 1
                        else "ten_session_target"
                    ],
                )
            )
        ):
            raise _error("BACKTEST_PROTOCOL_LOCK_MISMATCH", "origins")
    if (
        not origin_indices
        or origin_indices != tuple(range(len(origin_indices)))
        or set(schedule_keys) != expected_keys
        or payload["schedule_row_count"] != 2 * len(origin_indices)
        or date.fromisoformat(payload["start_target_date"]) != min(one_session_targets)
        or date.fromisoformat(payload["end_target_date"]) != max(one_session_targets)
    ):
        raise _error("BACKTEST_PROTOCOL_SCHEDULE_MISMATCH", field)


def _evaluation_source_key(source: Mapping[str, Any]) -> tuple[object, ...]:
    domain = cast(Mapping[str, Any], source["domain_key"])
    return (
        domain["horizon_sessions"],
        domain["expected_schedule_index"],
        domain.get("model_id"),
        domain.get("evaluation_method"),
        domain.get("realization_policy_id"),
    )


def _require_evaluation_contract(
    payload: Mapping[str, Any], validated: ValidatedBacktestPackage
) -> None:
    forecasts = cast(list[dict[str, Any]], payload["forecast_sources"])
    realizations = cast(list[dict[str, Any]], payload["realization_sources"])
    scopes = cast(list[dict[str, Any]], payload["scope_counts"])
    common_schedules = cast(list[dict[str, Any]], payload["common_schedules"])
    observation = validated.table("observation")
    realization = validated.table("realization")
    result_digests = {
        name: digest for name, digest in validated.table_digests.items() if name != "realization"
    }
    expected_input_digest = canonical_sha256_id(
        {
            "forecast_sources": payload["forecast_sources"],
            "predecessor_reference": payload["predecessor_reference"],
            "protocol_reference": payload["protocol_reference"],
            "realization_sources": payload["realization_sources"],
            "source_daily_risk_reference": payload["source_daily_risk_reference"],
        }
    )
    expected_output_digest = canonical_sha256_id(
        {
            "aggregate_calculation_evidence_digest": payload[
                "aggregate_calculation_evidence_digest"
            ],
            "result_policy_id": payload["evaluation_policy_id"],
            "table_digests": result_digests,
        }
    )
    if (
        payload["result_table_digests"] != result_digests
        or payload["input_logical_digest"] != expected_input_digest
        or payload["output_logical_digest"] != expected_output_digest
        or payload["aggregate_calculation_evidence_digest"]
        != canonical_sha256_id(payload["aggregate_calculation_evidence"])
    ):
        raise _error("BACKTEST_LOGICAL_DIGEST_MISMATCH", "evaluation_result")
    origin_count = len(forecasts) // 6
    forecast_keys = tuple(_evaluation_source_key(row) for row in forecasts)
    realization_keys = tuple(_evaluation_source_key(row) for row in realizations)
    expected_indices = tuple(range(origin_count))
    if (
        origin_count < 1
        or len(forecasts) != 6 * origin_count
        or len(realizations) != 2 * origin_count
        or len(observation.rows) != 16 * origin_count
        or len(realization.rows) != 2 * origin_count
        or len(set(forecast_keys)) != len(forecast_keys)
        or len(set(realization_keys)) != len(realization_keys)
        or payload["forecast_child_count"] != len(forecasts)
        or payload["realization_slot_count"] != len(realizations)
        or payload["observation_row_count"] != len(observation.rows)
        or payload["forecast_risk_cell_count"]
        != sum(len(row["risk_cell_identity_ids"]) for row in forecasts)
        or payload["forecast_risk_cell_count"] != 26 * origin_count
    ):
        raise _error("BACKTEST_EVALUATION_COUNT_MISMATCH", "graph_counts")
    protocol_ids = {
        cast(Mapping[str, Any], row["domain_key"])["protocol_calculation_id"]
        for row in (*forecasts, *realizations)
    }
    table_protocol_ids = {
        cast(str, row["protocol_calculation_id"]) for row in (*observation.rows, *realization.rows)
    }
    if len(protocol_ids) != 1 or table_protocol_ids != protocol_ids:
        raise _error("BACKTEST_IDENTITY_MISMATCH", "protocol_calculation_id")

    forecast_by_key = {
        key[:4]: source for key, source in zip(forecast_keys, forecasts, strict=True)
    }
    realization_by_key = {
        key[:2]: source for key, source in zip(realization_keys, realizations, strict=True)
    }
    expected_forecast_keys = {
        (
            candidate["horizon_sessions"],
            index,
            candidate["model_id"],
            candidate["evaluation_method"],
        )
        for candidate in cast(list[dict[str, Any]], payload.get("candidate_registry", []))
        for index in expected_indices
    }
    if expected_forecast_keys and set(forecast_by_key) != expected_forecast_keys:
        raise _error("BACKTEST_EVALUATION_SCHEDULE_MISMATCH", "forecast_sources")
    if {key[:2] for key in realization_keys} != {
        (horizon, index) for index in expected_indices for horizon in (1, 10)
    }:
        raise _error("BACKTEST_EVALUATION_SCHEDULE_MISMATCH", "realization_sources")

    for source in forecasts:
        status = source["status"]
        reference = source["package_reference"]
        domain = cast(dict[str, Any], source["domain_key"])
        cells = (
            ((0.95, "VAR"), (0.975, "VAR"), (0.975, "ES"), (0.99, "VAR"), (0.99, "ES"))
            if domain["horizon_sessions"] == 1
            else ((0.975, "VAR"), (0.975, "ES"), (0.99, "VAR"))
        )
        expected_cell_ids = [
            canonical_sha256_id({**domain, "confidence_level": confidence, "risk_measure": measure})
            for confidence, measure in cells
        ]
        if (
            reference is None
            or (status == "AVAILABLE") != (source["failure_code"] is None)
            or cast(Mapping[str, Any], reference)["run_type"] != "BACKTEST_FORECAST"
            or source["risk_cell_identity_ids"] != expected_cell_ids
        ):
            raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "forecast_sources")
    for source in realizations:
        status = source["status"]
        reference = source["package_reference"]
        if (
            (status == "AVAILABLE" and (reference is None or source["failure_code"] is not None))
            or (
                status == "PENDING"
                and (reference is not None or source["failure_code"] != "REALIZATION_PENDING")
            )
            or (status == "FAILED" and source["failure_code"] is None)
        ):
            raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "realization_sources")

    expected_observation_keys = {
        (
            *key,
            confidence,
        )
        for key in forecast_by_key
        for confidence in ((0.95, 0.975, 0.99) if key[0] == 1 else (0.975, 0.99))
    }
    observation_by_key = {
        (
            row["horizon_sessions"],
            row["expected_schedule_index"],
            row["model_id"],
            row["evaluation_method"],
            row["confidence_level"],
        ): row
        for row in observation.rows
    }
    if (
        len(observation_by_key) != len(observation.rows)
        or set(observation_by_key) != expected_observation_keys
    ):
        raise _error("BACKTEST_EVALUATION_SCHEDULE_MISMATCH", "observation")
    for observation_key, row in observation_by_key.items():
        forecast_source = forecast_by_key[observation_key[:4]]
        realization_source = realization_by_key[observation_key[:2]]
        forecast_reference = cast(Mapping[str, Any], forecast_source["package_reference"])
        realization_reference = realization_source["package_reference"]
        if (
            row["forecast_status"] != forecast_source["status"]
            or row["realization_status"] != realization_source["status"]
            or row["forecast_calculation_id"] != forecast_reference["calculation_id"]
            or row["forecast_attempt_id"] != forecast_reference["attempt_id"]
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
                    row["realization_calculation_id"]
                    != cast(Mapping[str, Any], realization_reference)["calculation_id"]
                    or row["realization_attempt_id"]
                    != cast(Mapping[str, Any], realization_reference)["attempt_id"]
                )
            )
        ):
            raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "observation")

    realization_ledger_by_key = {
        (row["horizon_sessions"], row["expected_schedule_index"]): row for row in realization.rows
    }
    if len(realization_ledger_by_key) != len(realization.rows) or set(
        realization_ledger_by_key
    ) != set(realization_by_key):
        raise _error("BACKTEST_EVALUATION_SCHEDULE_MISMATCH", "realization")
    for realization_key, row in realization_ledger_by_key.items():
        source = realization_by_key[realization_key]
        if (
            row["realization_status"] != source["status"]
            or row["realization_policy_id"] != source["domain_key"]["realization_policy_id"]
        ):
            raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "realization")

    included_count = sum(row["evaluation_disposition"] == "INCLUDED" for row in observation.rows)
    pending_count = sum(row["realization_status"] == "PENDING" for row in observation.rows)
    terminal_failed_count = len(observation.rows) - included_count - pending_count
    expected_status = (
        "PENDING" if pending_count else "PARTIAL" if terminal_failed_count else "COMPLETE"
    )
    if (
        payload["included_row_count"] != included_count
        or payload["pending_row_count"] != pending_count
        or payload["terminal_failed_row_count"] != terminal_failed_count
        or payload["status"] != expected_status
    ):
        raise _error("BACKTEST_EVALUATION_COUNT_MISMATCH", "disposition_counts")

    scope_rows: dict[tuple[object, ...], list[BacktestTableRow]] = defaultdict(list)
    for row in observation.rows:
        scope_rows[
            (
                row["horizon_sessions"],
                row["model_id"],
                row["evaluation_method"],
                row["confidence_level"],
            )
        ].append(row)
    if len(scope_rows) != 16 or len(scopes) != 16:
        raise _error("BACKTEST_EVALUATION_COUNT_MISMATCH", "scope_counts")
    seen_scope_keys: set[tuple[object, ...]] = set()
    for scope in scopes:
        scope_key = (
            scope["horizon_sessions"],
            scope["model_id"],
            scope["evaluation_method"],
            scope["confidence_level"],
        )
        rows = scope_rows.get(scope_key, [])
        included = sum(row["evaluation_disposition"] == "INCLUDED" for row in rows)
        pending = sum(row["realization_status"] == "PENDING" for row in rows)
        terminal = len(rows) - included - pending
        if (
            scope_key in seen_scope_keys
            or len(rows) != origin_count
            or scope["scheduled_count"] != len(rows)
            or scope["included_count"] != included
            or scope["pending_count"] != pending
            or scope["terminal_failed_count"] != terminal
        ):
            raise _error("BACKTEST_EVALUATION_COUNT_MISMATCH", "scope_counts")
        seen_scope_keys.add(scope_key)

    for common, horizon, required_per_origin in zip(
        common_schedules, (1, 10), (12, 4), strict=True
    ):
        scheduled = tuple(cast(list[int], common["scheduled_indices"]))
        complete = tuple(cast(list[int], common["complete_indices"]))
        actual_complete = tuple(
            index
            for index in expected_indices
            if sum(
                row["evaluation_disposition"] == "INCLUDED"
                for row in observation.rows
                if row["horizon_sessions"] == horizon and row["expected_schedule_index"] == index
            )
            == required_per_origin
        )
        gaps = tuple(index for index in scheduled if index not in complete)
        if (
            common["horizon_sessions"] != horizon
            or scheduled != expected_indices
            or complete != actual_complete
            or common["gap_count"] != len(gaps)
            or tuple(common["gap_run_lengths"]) != _run_lengths(gaps)
            or common["longest_contiguous_segment"] != max(_run_lengths(complete), default=0)
        ):
            raise _error("BACKTEST_EVALUATION_COUNT_MISMATCH", "common_schedules")


def _require_evidence_contract(payload: Mapping[str, Any]) -> None:
    one_session = cast(Mapping[str, Any], payload["one_session_common_schedule"])
    scheduled = tuple(cast(list[int], one_session["scheduled_indices"]))
    complete = tuple(cast(list[int], one_session["complete_indices"]))
    gaps = tuple(index for index in scheduled if index not in complete)
    slices = cast(list[dict[str, Any]], payload["ten_session_evidence"])
    first = slices[0]
    slice_lineage_fields = (
        "protocol_calculation_id",
        "fhs_model_id",
        "direct_hs_model_id",
    )
    nullable_slice_lineage_fields = (*slice_lineage_fields, "paired_scope_id")
    if (
        payload["evaluation_status"] == "PARTIAL"
        and payload["status"] != "PARTIAL"
        or payload["evaluation_status"] == "COMPLETE"
        and payload["status"] == "PARTIAL"
        or payload["pending_row_count"] != 0
        or not payload["terminal_disposition_complete"]
        or not complete
        or one_session["gap_count"] != len(gaps)
        or tuple(one_session["gap_run_lengths"]) != _run_lengths(gaps)
        or one_session["longest_contiguous_segment"] != max(_run_lengths(complete), default=0)
        or any(
            (
                row["complete_origin_count"],
                row["inferential_origin_count"],
                row["short_segment_exclusion_count"],
                row["evidence_tier"],
            )
            != (
                first["complete_origin_count"],
                first["inferential_origin_count"],
                first["short_segment_exclusion_count"],
                first["evidence_tier"],
            )
            for row in slices[1:]
        )
        or any(row[field] != first[field] for row in slices[1:] for field in slice_lineage_fields)
        or (
            first["complete_origin_count"] == 0
            and any(
                row[field] is not None for row in slices for field in nullable_slice_lineage_fields
            )
        )
        or (
            first["complete_origin_count"] > 0
            and any(row[field] is None for row in slices for field in nullable_slice_lineage_fields)
        )
        or payload["complete_origin_count"] != first["complete_origin_count"]
        or payload["inferential_origin_count"] != first["inferential_origin_count"]
        or payload["short_segment_exclusion_count"] != first["short_segment_exclusion_count"]
        or payload["ten_session_evidence_tier"] != first["evidence_tier"]
        or (
            payload["promotion_sample_eligible"]
            and (
                payload["evaluation_status"] != "COMPLETE"
                or complete != scheduled
                or one_session["longest_contiguous_segment"] < 1000
            )
        )
    ):
        raise _error("BACKTEST_EVIDENCE_COUNT_MISMATCH", "evidence_context")


def _require_promotion_assessment_graph_payload(
    assessment: Mapping[str, Any],
    *,
    protocol_calculation_id: str,
    evidence_reference: Mapping[str, Any],
    candidate_registry: Sequence[Mapping[str, Any]],
    common_schedules: Sequence[Mapping[str, Any]],
) -> None:
    if assessment["protocol_calculation_id"] != protocol_calculation_id or canonical_json_bytes(
        assessment["evidence_reference"]
    ) != canonical_json_bytes(evidence_reference):
        raise _error("BACKTEST_GRAPH_REFERENCE_MISMATCH", "promotion_assessment")
    candidate_by_key = {
        (row["horizon_sessions"], row["model_id"], row["evaluation_method"]): row
        for row in candidate_registry
    }
    assessment_rows = cast(list[dict[str, Any]], assessment["assessments"])
    assessment_keys = [
        (row["horizon_sessions"], row["model_id"], row["evaluation_method"])
        for row in assessment_rows
    ]
    common_by_horizon = {row["horizon_sessions"]: row for row in common_schedules}
    if assessment_keys != sorted(candidate_by_key) or set(assessment_keys) != set(candidate_by_key):
        raise _error("BACKTEST_PROMOTION_ASSESSMENT_MISMATCH", "assessments")
    for row, key in zip(assessment_rows, assessment_keys, strict=True):
        candidate = candidate_by_key[key]
        common = common_by_horizon[row["horizon_sessions"]]
        if (
            any(
                row[field] != candidate[field]
                for field in ("model_configuration_id", "model_semantic_version")
            )
            or row["complete_common_observation_count"] != len(common["complete_indices"])
            or row["longest_consecutive_common_observation_count"]
            != common["longest_contiguous_segment"]
            or row["full_common_schedule"]
            != (common["complete_indices"] == common["scheduled_indices"])
            or row["runtime_promotion_permitted"] is not False
        ):
            raise _error("BACKTEST_PROMOTION_ASSESSMENT_MISMATCH", "assessments")


def _evaluation_calculation_parameters(payload: Mapping[str, Any]) -> dict[str, object]:
    return {
        "aggregate_calculation_evidence": payload["aggregate_calculation_evidence"],
        "aggregate_calculation_evidence_digest": payload["aggregate_calculation_evidence_digest"],
        "common_schedules": payload["common_schedules"],
        "evaluation_policy_id": payload["evaluation_policy_id"],
        "forecast_sources": payload["forecast_sources"],
        "input_logical_digest": payload["input_logical_digest"],
        "output_logical_digest": payload["output_logical_digest"],
        "predecessor_reference": payload["predecessor_reference"],
        "protocol_reference": payload["protocol_reference"],
        "realization_sources": payload["realization_sources"],
        "result_table_digests": payload["result_table_digests"],
        "scope_counts": payload["scope_counts"],
        "source_daily_risk_reference": payload["source_daily_risk_reference"],
        "status": payload["status"],
    }


def _evidence_calculation_parameters(payload: Mapping[str, Any]) -> dict[str, object]:
    return {
        "aggregate_interpretation": payload["aggregate_interpretation"],
        "complete_origin_count": payload["complete_origin_count"],
        "evaluation_input_logical_digest": payload["evaluation_input_logical_digest"],
        "evaluation_output_logical_digest": payload["evaluation_output_logical_digest"],
        "evaluation_reference": payload["evaluation_reference"],
        "inferential_origin_count": payload["inferential_origin_count"],
        "material_concern_codes": payload["material_concern_codes"],
        "material_limitation_codes": payload["material_limitation_codes"],
        "one_session_common_schedule": payload["one_session_common_schedule"],
        "one_session_evidence_class": payload["one_session_evidence_class"],
        "presentation_blocks": payload["presentation_blocks"],
        "promotion_sample_eligible": payload["promotion_sample_eligible"],
        "short_segment_exclusion_count": payload["short_segment_exclusion_count"],
        "status": payload["status"],
        "table_digests": payload["table_digests"],
        "ten_session_evidence": payload["ten_session_evidence"],
        "ten_session_evidence_tier": payload["ten_session_evidence_tier"],
        "terminal_evidence_policy_id": payload["terminal_evidence_policy_id"],
    }


def _forecast_calculation_parameters(payload: Mapping[str, Any]) -> dict[str, object]:
    identity = {
        "backtest_contract_id": BACKTEST_CONTRACT_ID,
        "evaluation_method": payload["evaluation_method"],
        "expected_schedule_index": payload["expected_schedule_index"],
        "horizon_sessions": payload["horizon_sessions"],
        "model_id": payload["model_id"],
        "protocol_calculation_id": payload["protocol_calculation_id"],
        "schema_version": BACKTEST_SCHEMA_VERSION,
    }
    return {
        "backtest_contract_id": BACKTEST_CONTRACT_ID,
        "dependency_lock_id": payload["dependency_lock_id"],
        "evaluation_method": payload["evaluation_method"],
        "forecast_identity_id": canonical_sha256_id(identity),
        "forecast_origin_session": payload["forecast_origin_session"],
        "forecast_timing": {
            "forecast_information_cutoff_at": payload["forecast_information_cutoff_at"],
            "forecast_issued_at": payload["forecast_issued_at"],
            "mode": payload["forecast_mode"],
            "reason_code": payload["timing_reason_code"],
        },
        "horizon_sessions": payload["horizon_sessions"],
        "model_id": payload["model_id"],
        "model_semantic_version": payload["model_semantic_version"],
        "numerical_execution_profile_id": payload["numerical_execution_profile_id"],
        "ordered_risk_factor_ids": payload["ordered_risk_factor_ids"],
        "protocol_calculation_id": payload["protocol_calculation_id"],
        "provider_vintage_available_at": payload["provider_vintage_available_at"],
        "provider_vintage_domain_id": payload["provider_vintage_domain_id"],
        "return_snapshot_id": payload["return_snapshot_id"],
        "schedule_identity_id": payload["schedule_identity_id"],
        "target_session": payload["target_session"],
    }


def _realization_calculation_parameters(payload: Mapping[str, Any]) -> dict[str, object]:
    identity = {
        "backtest_contract_id": BACKTEST_CONTRACT_ID,
        "expected_schedule_index": payload["expected_schedule_index"],
        "horizon_sessions": payload["horizon_sessions"],
        "protocol_calculation_id": payload["protocol_calculation_id"],
        "realization_policy_id": payload["realization_policy_id"],
        "run_type": payload["run_type"],
        "schema_version": BACKTEST_SCHEMA_VERSION,
    }
    schedule_identity = {
        "backtest_contract_id": BACKTEST_CONTRACT_ID,
        "expected_schedule_index": payload["expected_schedule_index"],
        "horizon_sessions": payload["horizon_sessions"],
        "protocol_calculation_id": payload["protocol_calculation_id"],
        "schema_version": BACKTEST_SCHEMA_VERSION,
    }
    return {
        "protocol_calculation_id": payload["protocol_calculation_id"],
        "realization_identity_id": canonical_sha256_id(identity),
        "realization_policy_id": payload["realization_policy_id"],
        "realization_source_id": payload["realization_id"],
        "realization_source_payload_digest": payload["source_realization_payload_digest"],
        "schedule_identity_id": canonical_sha256_id(schedule_identity),
        "target_session": payload["target_session"],
        "valuation_origin_id": payload["valuation_origin_id"],
    }


def _promotion_calculation_parameters(payload: Mapping[str, Any]) -> dict[str, object]:
    return {
        "assessment_policy_id": payload["assessment_policy_id"],
        "assessments": payload["assessments"],
        "evidence_reference": payload["evidence_reference"],
        "holdout_lifecycle_id": payload["holdout_lifecycle_id"],
        "holdout_state": payload["holdout_state"],
        "independent_audit_id": payload["independent_audit_id"],
        "protocol_calculation_id": payload["protocol_calculation_id"],
        "source_baseline_attestation_id": payload["source_baseline_attestation_id"],
    }


def _require_exact_calculation_preimage(
    node_kind: BacktestNodeKind,
    actual: object,
    expected: object,
) -> None:
    """Require complete key-and-value equality for every sealed M6 node preimage."""

    if (
        type(node_kind) is not BacktestNodeKind
        or type(actual) is not dict
        or type(expected) is not dict
        or canonical_json_bytes(actual) != canonical_json_bytes(expected)
    ):
        raise _error("BACKTEST_IDENTITY_MISMATCH", "calculation_parameters")


def _require_document_relationships(validated: ValidatedBacktestPackage) -> None:
    kind = validated.node_kind
    primary_schema = _NODE_JSON_SCHEMAS[kind][0]
    payload = _object_document(validated, primary_schema)
    calculation_field, attempt_field = _expected_identity_fields(kind)
    if (
        payload.get(calculation_field) != validated.package.calculation_id
        or payload.get(attempt_field) != validated.package.attempt_id
    ):
        raise _error("BACKTEST_IDENTITY_MISMATCH", primary_schema)
    calculation = read_sealed_calculation(validated.package)
    try:
        calculation_parameters = json.loads(calculation.calculation_parameters_json)
    except (json.JSONDecodeError, TypeError):
        raise _error("BACKTEST_IDENTITY_MISMATCH", "calculation_parameters") from None
    if type(calculation_parameters) is not dict:
        raise _error("BACKTEST_IDENTITY_MISMATCH", "calculation_parameters")
    if kind is BacktestNodeKind.PROTOCOL:
        expected_parameters = payload.get("calculation_parameters")
    elif kind is BacktestNodeKind.FORECAST:
        expected_parameters = _forecast_calculation_parameters(payload)
    elif kind is BacktestNodeKind.REALIZATION:
        expected_parameters = _realization_calculation_parameters(payload)
    elif kind is BacktestNodeKind.EVALUATION:
        expected_parameters = _evaluation_calculation_parameters(payload)
    elif kind is BacktestNodeKind.EVIDENCE:
        expected_parameters = _evidence_calculation_parameters(payload)
    else:
        expected_parameters = _promotion_calculation_parameters(payload)
    _require_exact_calculation_preimage(
        kind,
        calculation_parameters,
        expected_parameters,
    )
    instant_field = {
        BacktestNodeKind.PROTOCOL: "locked_at",
        BacktestNodeKind.EVALUATION: "evaluated_at",
        BacktestNodeKind.EVIDENCE: "created_at",
    }.get(kind)
    if (
        instant_field is not None
        and datetime.fromisoformat(cast(str, payload[instant_field]).replace("Z", "+00:00"))
        != calculation.as_of_timestamp
    ):
        raise _error("BACKTEST_IDENTITY_MISMATCH", instant_field)
    _require_attempt_semantics(kind, payload, validated.package)
    digests = validated.table_digests
    if kind is BacktestNodeKind.PROTOCOL:
        if (
            payload["code_source_id"] != calculation.code_source_id
            or payload["configuration_id"] != calculation.configuration_id
        ):
            raise _error("BACKTEST_IDENTITY_MISMATCH", "protocol_lock")
        schedule = validated.table("schedule")
        if (
            payload["schedule_row_count"] != len(schedule.rows)
            or payload["schedule_digest"] != digests["schedule"]
        ):
            raise _error("BACKTEST_LOGICAL_DIGEST_MISMATCH", "schedule")
        if any(
            row["protocol_calculation_id"] != validated.package.calculation_id
            for row in schedule.rows
        ):
            raise _error("BACKTEST_IDENTITY_MISMATCH", "schedule")
        _require_protocol_contract(payload, schedule, field="schedule")
    elif kind is BacktestNodeKind.FORECAST:
        if (
            calculation.market_snapshot_id != payload["market_snapshot_id"]
            or calculation.portfolio_snapshot_id != payload["portfolio_snapshot_id"]
            or calculation.code_source_id != payload["model_code_source_id"]
            or calculation.configuration_id != payload["model_configuration_id"]
            or calculation.as_of_timestamp
            != datetime.fromisoformat(
                payload["forecast_information_cutoff_at"].replace("Z", "+00:00")
            )
        ):
            raise _error("BACKTEST_IDENTITY_MISMATCH", "forecast_calculation_preimage")
        forecast_table = validated.table("forecast")
        if payload["forecast_table_digest"] != digests["forecast"]:
            raise _error("BACKTEST_LOGICAL_DIGEST_MISMATCH", "forecast")
        expected_fields = {
            "expected_schedule_index": payload["expected_schedule_index"],
            "fitted_model_id": payload["fitted_model_id"],
            "forecast_attempt_id": payload["forecast_attempt_id"],
            "forecast_calculation_id": payload["forecast_calculation_id"],
            "forecast_information_cutoff_at": datetime.fromisoformat(
                payload["forecast_information_cutoff_at"].replace("Z", "+00:00")
            ),
            "forecast_issued_at": (
                None
                if payload["forecast_issued_at"] is None
                else datetime.fromisoformat(payload["forecast_issued_at"].replace("Z", "+00:00"))
            ),
            "forecast_mode": payload["forecast_mode"],
            "forecast_origin_session": date.fromisoformat(payload["forecast_origin_session"]),
            "forecast_status": payload["status"],
            "horizon_sessions": payload["horizon_sessions"],
            "market_snapshot_id": payload["market_snapshot_id"],
            "model_id": payload["model_id"],
            "model_semantic_version": payload["model_semantic_version"],
            "portfolio_snapshot_id": payload["portfolio_snapshot_id"],
            "protocol_calculation_id": payload["protocol_calculation_id"],
            "provider_vintage_id": payload["provider_vintage_id"],
            "reason_code": payload["failure_code"],
            "return_snapshot_id": payload["return_snapshot_id"],
            "target_session": date.fromisoformat(payload["target_session"]),
        }
        if any(
            any(row[field] != value for field, value in expected_fields.items())
            for row in forecast_table.rows
        ):
            raise _error("BACKTEST_IDENTITY_MISMATCH", "forecast")
        financial_fields = (
            "raw_forecast",
            "public_forecast",
            "predictive_mass_above",
            "predictive_mass_at",
            "predictive_boundary_weight",
        )
        if payload["status"] == "AVAILABLE":
            if any(
                row["raw_forecast"] is None or row["public_forecast"] is None
                for row in forecast_table.rows
            ):
                raise _error("BACKTEST_FORECAST_VALUE_MISMATCH", "forecast")
        elif any(
            any(row[field] is not None for field in financial_fields) for row in forecast_table.rows
        ):
            raise _error("BACKTEST_FORECAST_VALUE_MISMATCH", "forecast")
    elif kind is BacktestNodeKind.REALIZATION:
        calculation = read_sealed_calculation(validated.package)
        if (
            payload["run_type"] != calculation.run_type.value
            or calculation.market_snapshot_id != payload["terminal_market_snapshot_id"]
            or calculation.portfolio_snapshot_id != payload["portfolio_snapshot_id"]
            or calculation.code_source_id != payload["calculation_code_source_id"]
            or calculation.configuration_id != payload["calculation_configuration_id"]
            or calculation.as_of_timestamp
            != datetime.fromisoformat(payload["realization_as_of"].replace("Z", "+00:00"))
        ):
            raise _error("BACKTEST_IDENTITY_MISMATCH", "run_type")
        source = payload["source_realization_payload"]
        if (
            source is not None
            and canonical_sha256_id(source) != payload["source_realization_payload_digest"]
        ):
            raise _error("BACKTEST_LOGICAL_DIGEST_MISMATCH", "source_realization_payload")
        if source is not None:
            required_source_fields = {
                "holdings",
                "horizon_sessions",
                "ledger_id",
                "origin_date",
                "realization_market_snapshot_id",
                "realization_policy_id",
                "scoring_pnl",
                "terminal_date",
                "total_pnl",
                "valuation_origin_id",
            }
            source_mapping = cast(dict[str, Any], source)
            if (
                not required_source_fields.issubset(source_mapping)
                or type(source_mapping.get("scoring_pnl")) is not float
                or source_mapping["horizon_sessions"] != payload["horizon_sessions"]
                or source_mapping["origin_date"] != payload["forecast_origin_session"]
                or source_mapping["terminal_date"] != payload["target_session"]
                or source_mapping["realization_policy_id"] != payload["realization_policy_id"]
                or source_mapping["valuation_origin_id"] != payload["valuation_origin_id"]
                or source_mapping["realization_market_snapshot_id"]
                != payload["terminal_market_snapshot_id"]
                or source_mapping["scoring_pnl"] != payload["scoring_pnl"]
                or payload["source_realization_payload_digest"] != payload["realization_id"]
            ):
                raise _error("BACKTEST_REALIZATION_SOURCE_MISMATCH", "source_realization_payload")
        scoring_pnl = payload["scoring_pnl"]
        if scoring_pnl is not None and payload["realized_loss"] != -scoring_pnl:
            raise _error("BACKTEST_REALIZATION_SIGN_MISMATCH", "realized_loss")
        expected = backtest_table_logical_digest(
            BacktestTable("realization", (_realization_row_from_document(payload),))
        )
        if payload["realization_row_logical_digest"] != expected:
            raise _error("BACKTEST_LOGICAL_DIGEST_MISMATCH", "realization")
    elif kind in {BacktestNodeKind.EVALUATION, BacktestNodeKind.EVIDENCE}:
        if payload["table_digests"] != digests:
            raise _error("BACKTEST_LOGICAL_DIGEST_MISMATCH", "table_digests")
        protocol_calculation_id = (
            payload["protocol_reference"]["calculation_id"]
            if kind is BacktestNodeKind.EVALUATION
            else payload["protocol_calculation_id"]
        )
        if any(
            "protocol_calculation_id" in table.rows[0].as_mapping()
            and any(row["protocol_calculation_id"] != protocol_calculation_id for row in table.rows)
            for table in validated.tables
        ):
            raise _error("BACKTEST_IDENTITY_MISMATCH", "tables")
        if kind is BacktestNodeKind.EVALUATION:
            _require_evaluation_contract(payload, validated)
        else:
            _require_evidence_contract(payload)
    if kind is BacktestNodeKind.EVIDENCE:
        join = _object_document(validated, BACKTEST_DASHBOARD_JOIN_SCHEMA_NAME)
        if (
            join["backtest_calculation_id"] == validated.package.calculation_id
            or join["backtest_attempt_id"] == validated.package.attempt_id
        ):
            raise _error("BACKTEST_IDENTITY_MISMATCH", "evidence_documents")
    elif kind is BacktestNodeKind.PROMOTION_ASSESSMENT:
        calculation = read_sealed_calculation(validated.package)
        if datetime.fromisoformat(payload["assessed_at"].replace("Z", "+00:00")) != (
            calculation.as_of_timestamp
        ):
            raise _error("BACKTEST_IDENTITY_MISMATCH", "assessed_at")


def _domain_result_tables(result: BacktestEvaluationResult) -> tuple[BacktestTable, ...]:
    tables = tuple(
        BacktestTable(
            table.table_name.value,
            tuple(BacktestTableRow(table.table_name.value, row.as_mapping()) for row in table.rows),
        )
        for table in result.tables
    )
    if any(
        backtest_table_logical_digest(table) != dict(result.table_digests)[table.schema_name]
        for table in tables
    ):
        raise _error("BACKTEST_LOGICAL_DIGEST_MISMATCH", "typed_evaluation_result")
    return tables


def _evaluation_document(
    evaluation: BacktestEvaluationSnapshot,
    attempt: AttemptRecord,
    tables: Sequence[BacktestTable],
) -> dict[str, object]:
    table_digests = {table.schema_name: backtest_table_logical_digest(table) for table in tables}
    return {
        "aggregate_calculation_evidence": (evaluation.result.calculation_evidence_payload()),
        "aggregate_calculation_evidence_digest": (
            evaluation.result.aggregate_calculation_evidence_digest
        ),
        "schema_name": BACKTEST_EVALUATION_CONTEXT_SCHEMA_NAME,
        "schema_version": BACKTEST_SCHEMA_VERSION,
        "evaluation_policy_id": "D141_EXACT_EVALUATION_RECONCILIATION_V1",
        "protocol_calculation_id": evaluation.protocol_calculation_id,
        "evaluation_calculation_id": evaluation.calculation.calculation_id,
        "evaluation_attempt_id": attempt.attempt_id,
        "evaluated_at": evaluation.evaluated_at,
        "status": evaluation.status.value,
        "protocol_reference": evaluation.protocol_reference.canonical_payload(),
        "source_daily_risk_reference": (evaluation.source_daily_risk_reference.canonical_payload()),
        "predecessor_reference": (
            None
            if evaluation.predecessor_reference is None
            else evaluation.predecessor_reference.canonical_payload()
        ),
        "forecast_sources": [row.canonical_payload() for row in evaluation.forecast_sources],
        "realization_sources": [row.canonical_payload() for row in evaluation.realization_sources],
        "scope_counts": [row.canonical_payload() for row in evaluation.scope_counts],
        "common_schedules": [row.canonical_payload() for row in evaluation.common_schedules],
        "forecast_child_count": evaluation.forecast_child_count,
        "realization_slot_count": evaluation.realization_slot_count,
        "observation_row_count": evaluation.observation_row_count,
        "forecast_risk_cell_count": evaluation.forecast_risk_cell_count,
        "included_row_count": evaluation.included_row_count,
        "pending_row_count": evaluation.pending_row_count,
        "terminal_failed_row_count": evaluation.terminal_failed_row_count,
        "input_logical_digest": evaluation.input_logical_digest,
        "output_logical_digest": evaluation.output_logical_digest,
        "result_table_digests": dict(evaluation.table_digests),
        "table_digests": table_digests,
    }


def _evidence_document(
    evidence: BacktestTerminalEvidence,
    attempt: AttemptRecord,
) -> dict[str, object]:
    return {
        "schema_name": BACKTEST_EVIDENCE_CONTEXT_SCHEMA_NAME,
        "schema_version": BACKTEST_SCHEMA_VERSION,
        "protocol_calculation_id": evidence.protocol_calculation_id,
        "evaluation_reference": evidence.evaluation_reference.canonical_payload(),
        "evidence_calculation_id": evidence.calculation.calculation_id,
        "evidence_attempt_id": attempt.attempt_id,
        "created_at": evidence.calculation.as_of_timestamp,
        "evaluation_status": evidence.evaluation_status.value,
        "status": evidence.status.value,
        "terminal_disposition_complete": True,
        "pending_row_count": 0,
        "one_session_common_schedule": evidence.one_session_common_schedule.canonical_payload(),
        "one_session_evidence_class": evidence.one_session_evidence_class.value,
        "ten_session_evidence": [row.canonical_payload() for row in evidence.ten_session_slices],
        "ten_session_evidence_tier": evidence.ten_session_evidence_tier.value,
        "complete_origin_count": evidence.complete_origin_count,
        "inferential_origin_count": evidence.inferential_origin_count,
        "short_segment_exclusion_count": evidence.short_segment_exclusion_count,
        "material_concern_codes": [row.value for row in evidence.material_concern_codes],
        "material_limitation_codes": [row.value for row in evidence.material_limitation_codes],
        "aggregate_interpretation": evidence.aggregate_interpretation.value,
        "presentation_blocks": [row.canonical_payload() for row in evidence.presentation_blocks],
        "promotion_sample_eligible": evidence.promotion_sample_eligible,
        "evaluation_input_logical_digest": evidence.evaluation_input_logical_digest,
        "evaluation_output_logical_digest": evidence.evaluation_output_logical_digest,
        "stream_contract_id": BACKTEST_SEMANTIC_STREAMS_ID,
        "multiplicity_policy_id": HOLM_POLICY_ID,
        "terminal_evidence_policy_id": TERMINAL_EVIDENCE_POLICY_ID,
        "dashboard_source_join_path": BACKTEST_JSON_ARTIFACT_PATHS[
            BACKTEST_DASHBOARD_JOIN_SCHEMA_NAME
        ],
        "table_digests": dict(evidence.table_digests),
    }


def _build_backtest_sealed_package(
    node_kind: object,
    calculation: object,
    attempt: object,
    result_envelope: object,
    *,
    documents: object,
    tables: object = (),
) -> SealedPackage:
    """Build one deterministic package with an exact package-local M6 catalog."""

    if type(node_kind) is not BacktestNodeKind:
        raise _error("BACKTEST_NODE_KIND_INVALID", "node_kind")
    if (
        type(calculation) is not CalculationIdentity
        or calculation.run_type not in _NODE_RUN_TYPES[node_kind]
    ):
        raise _error("BACKTEST_RUN_TYPE_INVALID", "calculation")
    if type(attempt) is not AttemptRecord or type(result_envelope) is not FinancialResultEnvelope:
        raise _error("BACKTEST_BUILD_INPUT_INVALID", "attempt")
    checked_documents = _checked_documents(node_kind, documents)
    checked_tables = _checked_tables(node_kind, tables)
    artifacts = {BACKTEST_JSON_ARTIFACT_PATHS[name]: content for name, content in checked_documents}
    for table in checked_tables:
        for path, content in _serialize_table(
            table,
            calculation_id=calculation.calculation_id,
            attempt_id=attempt.attempt_id,
        ).items():
            if path in artifacts:
                raise _error("BACKTEST_ARTIFACT_PATH_DUPLICATE", path)
            artifacts[path] = content
    try:
        package = build_sealed_package(
            calculation,
            attempt,
            result_envelope,
            artifacts,
            _local_catalog(node_kind, checked_tables),
        )
    except PersistenceContractError as exc:
        raise BacktestArtifactError(exc.code, field=exc.field) from None
    validate_backtest_package(package, expected_node_kind=node_kind)
    return package


def build_backtest_sealed_package(
    node_kind: object,
    calculation: object,
    attempt: object,
    result_envelope: object,
    *,
    documents: object,
    tables: object = (),
) -> SealedPackage:
    """Build non-derived M6 nodes; evaluation/evidence require typed builders."""

    if node_kind in {BacktestNodeKind.EVALUATION, BacktestNodeKind.EVIDENCE}:
        raise _error("BACKTEST_TYPED_RESULT_REQUIRED", "node_kind")
    return _build_backtest_sealed_package(
        node_kind,
        calculation,
        attempt,
        result_envelope,
        documents=documents,
        tables=tables,
    )


def build_backtest_protocol_sealed_package(
    calculation: object,
    attempt: object,
    result_envelope: object,
    protocol: object,
    schedule: object,
) -> SealedPackage:
    return build_backtest_sealed_package(
        BacktestNodeKind.PROTOCOL,
        calculation,
        attempt,
        result_envelope,
        documents={BACKTEST_PROTOCOL_SCHEMA_NAME: protocol},
        tables=(schedule,),
    )


def build_backtest_forecast_sealed_package(
    calculation: object,
    attempt: object,
    result_envelope: object,
    forecast: object,
    forecast_table: object,
) -> SealedPackage:
    return build_backtest_sealed_package(
        BacktestNodeKind.FORECAST,
        calculation,
        attempt,
        result_envelope,
        documents={BACKTEST_FORECAST_CONTEXT_SCHEMA_NAME: forecast},
        tables=(forecast_table,),
    )


def build_backtest_realization_sealed_package(
    calculation: object,
    attempt: object,
    result_envelope: object,
    realization: object,
) -> SealedPackage:
    return build_backtest_sealed_package(
        BacktestNodeKind.REALIZATION,
        calculation,
        attempt,
        result_envelope,
        documents={BACKTEST_REALIZATION_CONTEXT_SCHEMA_NAME: realization},
    )


def build_backtest_evaluation_sealed_package(
    evaluation: object,
    attempt: object,
    result_envelope: object,
    realization_ledger: object,
    *,
    protocol: object,
    forecasts: object,
    realizations: object,
    current_risk: object,
    predecessor_evaluations: object = (),
) -> SealedPackage:
    """Serialize one typed evaluation result and close its exact source graph."""

    if (
        type(evaluation) is not BacktestEvaluationSnapshot
        or type(attempt) is not AttemptRecord
        or type(result_envelope) is not FinancialResultEnvelope
        or type(realization_ledger) is not BacktestTable
        or realization_ledger.schema_name != "realization"
        or type(protocol) is not SealedPackage
        or type(forecasts) is not tuple
        or any(type(package) is not SealedPackage for package in forecasts)
        or type(realizations) is not tuple
        or any(type(package) is not SealedPackage for package in realizations)
        or type(current_risk) is not SealedPackage
        or type(predecessor_evaluations) is not tuple
        or any(type(package) is not SealedPackage for package in predecessor_evaluations)
    ):
        raise _error("BACKTEST_BUILD_INPUT_INVALID", "typed_evaluation")
    typed_evaluation = evaluation
    result_tables = _domain_result_tables(typed_evaluation.result)
    tables = (realization_ledger, *result_tables)
    document = _evaluation_document(typed_evaluation, attempt, tables)
    package = _build_backtest_sealed_package(
        BacktestNodeKind.EVALUATION,
        typed_evaluation.calculation,
        attempt,
        result_envelope,
        documents={BACKTEST_EVALUATION_CONTEXT_SCHEMA_NAME: document},
        tables=tables,
    )
    validate_backtest_graph(
        BacktestPackageDependencies(
            protocol=protocol,
            forecasts=cast(tuple[SealedPackage, ...], forecasts),
            realizations=cast(tuple[SealedPackage, ...], realizations),
            evaluation=package,
            predecessor_evaluations=cast(tuple[SealedPackage, ...], predecessor_evaluations),
            current_risk=current_risk,
        )
    )
    return package


def build_backtest_evidence_sealed_package(
    evidence: object,
    attempt: object,
    result_envelope: object,
    dashboard_source_join: object,
    *,
    evaluation: object,
) -> SealedPackage:
    """Copy only the exact validated typed tables from one evaluation package."""

    if (
        type(evidence) is not BacktestTerminalEvidence
        or type(attempt) is not AttemptRecord
        or type(result_envelope) is not FinancialResultEnvelope
        or type(evaluation) is not SealedPackage
    ):
        raise _error("BACKTEST_BUILD_INPUT_INVALID", "typed_evidence")
    typed_evidence = evidence
    validated_evaluation = validate_backtest_evaluation_package(evaluation)
    expected_reference = validated_backtest_package_reference(
        validated_evaluation.package
    ).canonical_payload()
    copied_tables = tuple(
        table for table in validated_evaluation.tables if table.schema_name != "realization"
    )
    copied_digests = {
        table.schema_name: backtest_table_logical_digest(table) for table in copied_tables
    }
    if canonical_json_bytes(
        typed_evidence.evaluation_reference.canonical_payload()
    ) != canonical_json_bytes(expected_reference) or copied_digests != dict(
        typed_evidence.table_digests
    ):
        raise _error("BACKTEST_COPIED_TABLE_MISMATCH", "typed_evidence")
    document = _evidence_document(typed_evidence, attempt)
    return _build_backtest_sealed_package(
        BacktestNodeKind.EVIDENCE,
        typed_evidence.calculation,
        attempt,
        result_envelope,
        documents={
            BACKTEST_EVIDENCE_CONTEXT_SCHEMA_NAME: document,
            BACKTEST_DASHBOARD_JOIN_SCHEMA_NAME: dashboard_source_join,
        },
        tables=copied_tables,
    )


def build_backtest_promotion_assessment_sealed_package(
    calculation: object,
    attempt: object,
    result_envelope: object,
    promotion_assessment: object,
) -> SealedPackage:
    """Build the cycle-free D144 JSON-only post-evidence assessment package."""

    return build_backtest_sealed_package(
        BacktestNodeKind.PROMOTION_ASSESSMENT,
        calculation,
        attempt,
        result_envelope,
        documents={BACKTEST_PROMOTION_ASSESSMENT_SCHEMA_NAME: promotion_assessment},
    )


def validate_backtest_package(
    package: object, *, expected_node_kind: BacktestNodeKind | None = None
) -> ValidatedBacktestPackage:
    """Validate a single M6 node, its exact local catalog, files, and digests."""

    try:
        checked = validate_sealed_package(package)
        calculation = read_sealed_calculation(checked)
    except PersistenceContractError as exc:
        raise BacktestArtifactError(exc.code, field=exc.field) from None
    kind = _node_for_run_type(calculation.run_type)
    if expected_node_kind is not None and kind is not expected_node_kind:
        raise _error("BACKTEST_NODE_KIND_MISMATCH", "node_kind")
    files = _artifact_files(checked)
    json_paths = {BACKTEST_JSON_ARTIFACT_PATHS[name]: name for name in _NODE_JSON_SCHEMAS[kind]}
    if not set(json_paths).issubset(files):
        raise _error("BACKTEST_ARTIFACT_MISSING", kind.value)
    documents = tuple(
        sorted(
            (
                schema_name,
                files[path],
            )
            for path, schema_name in json_paths.items()
        )
    )
    for schema_name, content in documents:
        _decode_document(content, schema_name)
    table_paths: dict[str, list[str]] = defaultdict(list)
    for path in set(files).difference(json_paths):
        table_schema_name = _table_schema_for_path(path)
        if table_schema_name is None or table_schema_name not in _NODE_ALLOWED_TABLES[kind]:
            raise _error("BACKTEST_ARTIFACT_PATH_INVALID", path)
        table_paths[table_schema_name].append(path)
    if not _NODE_REQUIRED_TABLES[kind].issubset(table_paths) or (
        kind is BacktestNodeKind.EVIDENCE and not table_paths
    ):
        raise _error("BACKTEST_ARTIFACT_MISSING", kind.value)
    tables = tuple(
        _read_table(checked, schema_name, paths)
        for schema_name, paths in sorted(table_paths.items())
    )
    expected_catalog = tuple(
        sorted((name, _artifact_schema_version(name)) for name in _local_catalog(kind, tables))
    )
    if checked.schema_catalog != expected_catalog:
        raise _error("BACKTEST_SCHEMA_CATALOG_INVALID", "schema_catalog")
    writer_schemas = _COMPATIBLE_WRITER_SCHEMAS.get()
    validated = ValidatedBacktestPackage(
        checked,
        kind,
        documents,
        tables,
        () if writer_schemas is None else tuple(sorted(writer_schemas.items())),
    )
    _require_document_relationships(validated)
    return validated


def validate_backtest_protocol_package(package: object) -> ValidatedBacktestPackage:
    return validate_backtest_package(package, expected_node_kind=BacktestNodeKind.PROTOCOL)


def validate_backtest_forecast_package(package: object) -> ValidatedBacktestPackage:
    return validate_backtest_package(package, expected_node_kind=BacktestNodeKind.FORECAST)


def validate_backtest_realization_package(package: object) -> ValidatedBacktestPackage:
    return validate_backtest_package(package, expected_node_kind=BacktestNodeKind.REALIZATION)


def validate_backtest_evaluation_package(package: object) -> ValidatedBacktestPackage:
    return validate_backtest_package(package, expected_node_kind=BacktestNodeKind.EVALUATION)


def validate_backtest_evidence_package(package: object) -> ValidatedBacktestPackage:
    return validate_backtest_package(package, expected_node_kind=BacktestNodeKind.EVIDENCE)


def validate_backtest_promotion_assessment_package(
    package: object,
) -> ValidatedBacktestPackage:
    return validate_backtest_package(
        package, expected_node_kind=BacktestNodeKind.PROMOTION_ASSESSMENT
    )


def validate_backtest_package_compatible(
    package: object,
    *,
    compatibility_evidence: object | None = None,
) -> object:
    """Dispatch M6 exactly while preserving the established M4/M5 readers."""

    if compatibility_evidence is not None:
        from equity_risk_engine.release.compatibility import (
            CompatibilityDispatchEvidence,
            CompatibilityRoute,
            ReleaseCompatibilityError,
        )

        if type(compatibility_evidence) is not CompatibilityDispatchEvidence:
            raise _error("COMPATIBILITY_EVIDENCE_INVALID", "compatibility_evidence")
        try:
            versions = dict(
                compatibility_evidence.require_package(
                    package,
                    route=CompatibilityRoute.BACKTEST_V2,
                )
            )
        except ReleaseCompatibilityError as exc:
            raise _error(exc.code, exc.field) from None
        token = _COMPATIBLE_SCHEMA_VERSIONS.set(versions)
        schema_token = _COMPATIBLE_WRITER_SCHEMAS.set(
            dict(compatibility_evidence.writer_schema_bytes)
        )
        try:
            return validate_backtest_package(package)
        finally:
            _COMPATIBLE_WRITER_SCHEMAS.reset(schema_token)
            _COMPATIBLE_SCHEMA_VERSIONS.reset(token)

    try:
        checked = validate_sealed_package(package)
        run_type = read_sealed_calculation(checked).run_type
    except PersistenceContractError as exc:
        raise BacktestArtifactError(exc.code, field=exc.field) from None
    if run_type in _M6_RUN_TYPES:
        return validate_backtest_package(checked)
    if run_type is RunType.DAILY_RISK:
        from equity_risk_engine.persistence.retail_results import (
            RetailResultArtifactError,
            validate_retail_result_package_compatible,
        )

        try:
            return validate_retail_result_package_compatible(checked)
        except RetailResultArtifactError as exc:
            raise BacktestArtifactError(exc.code, field=exc.field) from None
    from equity_risk_engine.persistence.advanced_risk_artifacts import (
        validate_risk_artifact_package_compatible,
    )

    try:
        return validate_risk_artifact_package_compatible(checked)
    except AdvancedRiskArtifactError as exc:
        raise BacktestArtifactError(exc.code, field=exc.field) from None


def _sha256_bytes(content: bytes) -> str:
    return f"sha256-{sha256(content).hexdigest()}"


def _sealed_package_logical_digest(package: SealedPackage) -> str:
    return canonical_sha256_id(
        {
            "attempt_id": package.attempt_id,
            "calculation_id": package.calculation_id,
            "checksum_manifest_hash": package.checksum_manifest_hash,
            "schema_catalog": [list(row) for row in package.schema_catalog],
        }
    )


def backtest_package_logical_digest(package: object) -> str:
    """Return the exact D141 cache/resume package digest after M6 validation."""

    validated = validate_backtest_package(package)
    return _sealed_package_logical_digest(validated.package)


def exact_sealed_package_reference(
    package: object,
    *,
    protocol_calculation_id: object = None,
    domain_identity_id: object = None,
) -> ExactSealedPackageReference:
    """Create one pure D141 scalar reference only after complete package validation."""

    try:
        checked = validate_sealed_package(package)
        calculation = read_sealed_calculation(checked)
    except PersistenceContractError as exc:
        raise BacktestArtifactError(exc.code, field=exc.field) from None
    if calculation.run_type in _M6_RUN_TYPES:
        checked = validate_backtest_package(checked).package
    elif calculation.run_type is RunType.DAILY_RISK:
        from equity_risk_engine.persistence.retail_results import (
            RetailResultArtifactError,
            validate_retail_result_package_compatible,
        )

        try:
            validate_retail_result_package_compatible(checked)
        except RetailResultArtifactError as exc:
            raise BacktestArtifactError(exc.code, field=exc.field) from None
    else:
        raise _error("BACKTEST_PACKAGE_REFERENCE_INVALID", "run_type")
    try:
        parameters = json.loads(calculation.calculation_parameters_json)
    except (json.JSONDecodeError, TypeError):
        raise _error("BACKTEST_PACKAGE_REFERENCE_INVALID", "calculation_parameters") from None
    if type(parameters) is not dict:
        raise _error("BACKTEST_PACKAGE_REFERENCE_INVALID", "calculation_parameters")
    child_identity_field = {
        RunType.BACKTEST_FORECAST: "forecast_identity_id",
        RunType.HPL_REALIZATION: "realization_identity_id",
        RunType.TOTAL_RETURN_REALIZATION: "realization_identity_id",
    }.get(calculation.run_type)
    stored_protocol_id = parameters.get("protocol_calculation_id")
    stored_domain_id = (
        None if child_identity_field is None else parameters.get(child_identity_field)
    )
    is_child = child_identity_field is not None
    if is_child:
        if type(stored_protocol_id) is not str or type(stored_domain_id) is not str:
            raise _error("BACKTEST_PACKAGE_REFERENCE_INVALID", "domain_binding")
        if protocol_calculation_id is not None and protocol_calculation_id != stored_protocol_id:
            raise _error("BACKTEST_PACKAGE_REFERENCE_INVALID", "protocol_calculation_id")
        if domain_identity_id is not None and domain_identity_id != stored_domain_id:
            raise _error("BACKTEST_PACKAGE_REFERENCE_INVALID", "domain_identity_id")
    elif protocol_calculation_id is not None or domain_identity_id is not None:
        raise _error("BACKTEST_PACKAGE_REFERENCE_INVALID", "domain_binding")
    return ExactSealedPackageReference(
        run_type=calculation.run_type,
        calculation_id=checked.calculation_id,
        attempt_id=checked.attempt_id,
        attempt_status=checked.attempt_status,
        calculation_manifest_hash=checked.calculation_manifest_hash,
        attempt_manifest_hash=checked.attempt_manifest_hash,
        checksum_manifest_hash=checked.checksum_manifest_hash,
        seal_hash=_sha256_bytes(read_sealed_artifact(checked, SEAL_PATH)),
        package_logical_digest=_sealed_package_logical_digest(checked),
        schema_catalog=checked.schema_catalog,
        protocol_calculation_id=stored_protocol_id if is_child else None,
        domain_identity_id=stored_domain_id if is_child else None,
    )


def validated_backtest_package_reference(
    package: object,
    *,
    expected_protocol_calculation_id: object = None,
    expected_domain_identity_id: object = None,
) -> ExactSealedPackageReference:
    """Expose the final D141 factory name with expectation-only domain arguments."""

    return exact_sealed_package_reference(
        package,
        protocol_calculation_id=expected_protocol_calculation_id,
        domain_identity_id=expected_domain_identity_id,
    )


def _require_parent_reference(
    child: ValidatedBacktestPackage, protocol: ValidatedBacktestPackage
) -> None:
    payload = _object_document(child, _NODE_JSON_SCHEMAS[child.node_kind][0])
    reference = payload.get("protocol_reference")
    expected = exact_sealed_package_reference(protocol.package).canonical_payload()
    if (
        type(reference) is not dict
        or canonical_json_bytes(reference) != canonical_json_bytes(expected)
        or payload.get("protocol_calculation_id", protocol.package.calculation_id)
        != protocol.package.calculation_id
    ):
        raise _error("BACKTEST_GRAPH_REFERENCE_MISMATCH", child.node_kind.value)


def _require_evaluation_child_sources(
    payload: Mapping[str, Any],
    *,
    protocol: ValidatedBacktestPackage,
    forecasts: Sequence[ValidatedBacktestPackage],
    realizations: Sequence[ValidatedBacktestPackage],
) -> None:
    protocol_payload = _object_document(protocol, BACKTEST_PROTOCOL_SCHEMA_NAME)
    origin_indices = tuple(
        sorted(
            {cast(int, row["expected_schedule_index"]) for row in protocol.table("schedule").rows}
        )
    )
    forecast_sources = cast(list[dict[str, Any]], payload["forecast_sources"])
    realization_sources = cast(list[dict[str, Any]], payload["realization_sources"])
    expected_forecast_domains = {
        canonical_json_bytes(
            {
                "backtest_contract_id": "M6_BACKTEST_CONTRACT_V2",
                "evaluation_method": candidate["evaluation_method"],
                "expected_schedule_index": index,
                "horizon_sessions": candidate["horizon_sessions"],
                "model_id": candidate["model_id"],
                "protocol_calculation_id": protocol.package.calculation_id,
                "schema_version": "2.0",
            }
        )
        for candidate in cast(list[dict[str, Any]], protocol_payload["candidate_registry"])
        for index in origin_indices
    }
    actual_forecast_domains = {
        canonical_json_bytes(source["domain_key"]) for source in forecast_sources
    }
    actual_realization_domains = {
        canonical_json_bytes(source["domain_key"]) for source in realization_sources
    }
    if (
        actual_forecast_domains != expected_forecast_domains
        or len(actual_realization_domains) != 2 * len(origin_indices)
        or {
            (
                source["domain_key"]["horizon_sessions"],
                source["domain_key"]["expected_schedule_index"],
            )
            for source in realization_sources
        }
        != {(horizon, index) for index in origin_indices for horizon in (1, 10)}
        or {source["domain_key"]["realization_policy_id"] for source in realization_sources}
        != set(protocol_payload["realization_policy_ids"])
        or any(
            (
                source["domain_key"]["run_type"],
                source["domain_key"]["realization_policy_id"],
            )
            != (
                ("HPL_REALIZATION", HPL_1D_POLICY_ID)
                if source["domain_key"]["horizon_sessions"] == 1
                else ("TOTAL_RETURN_REALIZATION", TOTAL_RETURN_10D_POLICY_ID)
            )
            for source in realization_sources
        )
    ):
        raise _error("BACKTEST_EVALUATION_SCHEDULE_MISMATCH", "child_domains")
    source_groups = (
        (
            "forecast_sources",
            forecast_sources,
            forecasts,
            BACKTEST_FORECAST_CONTEXT_SCHEMA_NAME,
        ),
        (
            "realization_sources",
            realization_sources,
            realizations,
            BACKTEST_REALIZATION_CONTEXT_SCHEMA_NAME,
        ),
    )
    for field, sources, children, context_schema in source_groups:
        child_by_reference: dict[bytes, ValidatedBacktestPackage] = {}
        for child in children:
            context = _object_document(child, context_schema)
            matching_sources = [
                source
                for source in sources
                if source["package_reference"] is not None
                and cast(Mapping[str, Any], source["package_reference"])["calculation_id"]
                == child.package.calculation_id
                and cast(Mapping[str, Any], source["package_reference"])["attempt_id"]
                == child.package.attempt_id
            ]
            if len(matching_sources) != 1:
                raise _error("BACKTEST_GRAPH_REFERENCE_MISMATCH", field)
            source = matching_sources[0]
            domain = cast(Mapping[str, Any], source["domain_key"])
            if domain["protocol_calculation_id"] != protocol.package.calculation_id:
                raise _error("BACKTEST_GRAPH_REFERENCE_MISMATCH", field)
            reference = validated_backtest_package_reference(
                child.package,
                expected_protocol_calculation_id=protocol.package.calculation_id,
                expected_domain_identity_id=canonical_sha256_id(domain),
            ).canonical_payload()
            encoded = canonical_json_bytes(reference)
            if (
                encoded in child_by_reference
                or canonical_json_bytes(source["package_reference"]) != encoded
                or context["status"] != source["status"]
            ):
                raise _error("BACKTEST_GRAPH_REFERENCE_MISMATCH", field)
            child_by_reference[encoded] = child
        source_references = [
            canonical_json_bytes(source["package_reference"])
            for source in sources
            if source["package_reference"] is not None
        ]
        if len(source_references) != len(set(source_references)) or set(source_references) != set(
            child_by_reference
        ):
            raise _error("BACKTEST_GRAPH_REFERENCE_MISMATCH", field)


def _positive_zero(value: float) -> float:
    return 0.0 if value == 0.0 else value


def _sha256_identifier(value: object) -> bool:
    return (
        type(value) is str
        and value.startswith("sha256-")
        and len(value) == 71
        and all(character in "0123456789abcdef" for character in value[7:])
    )


def _require_observation_derived_values(
    observation: BacktestTableRow,
    *,
    has_es: bool,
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
    required_bool_fields = (
        "model_exception",
        "inclusive_exception",
        "public_limit_breach",
        "coverage_exception",
    )
    if any(type(observation[field]) is not float for field in required_float_fields) or any(
        type(observation[field]) is not bool for field in required_bool_fields
    ):
        raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "observation_scores")
    raw_var = cast(float, observation["raw_var"])
    public_var = cast(float, observation["public_var"])
    pnl = cast(float, observation["scoring_pnl"])
    loss = cast(float, observation["realized_loss"])
    confidence = cast(float, observation["confidence_level"])
    tail_probability = 1.0 - confidence
    mass_above = cast(float, observation["predictive_mass_above"])
    mass_at = cast(float, observation["predictive_mass_at"])
    boundary_weight = observation["predictive_boundary_weight"]
    if (
        loss != _positive_zero(-pnl)
        or public_var != max(0.0, raw_var)
        or not 0.0 <= mass_above <= 1.0
        or not 0.0 <= mass_at <= 1.0
        or mass_above + mass_at > 1.0 + PREDICTIVE_MASS_TOLERANCE
        or mass_above > tail_probability + PREDICTIVE_MASS_TOLERANCE
        or tail_probability > mass_above + mass_at + PREDICTIVE_MASS_TOLERANCE
    ):
        raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "observation_source_values")
    if mass_at == 0.0:
        if boundary_weight is not None:
            raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "observation_boundary")
        resolved_weight = 0.0
    else:
        if type(boundary_weight) is not float:
            raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "observation_boundary")
        resolved_weight = boundary_weight
        if (
            not 0.0 <= resolved_weight <= 1.0
            or abs(resolved_weight - (tail_probability - mass_above) / mass_at)
            > PREDICTIVE_MASS_TOLERANCE
        ):
            raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "observation_boundary")

    model_exception = loss > raw_var
    inclusive_exception = loss >= raw_var
    public_breach = loss > public_var
    tie = loss == raw_var
    boundary_uniform = observation["boundary_uniform"]
    boundary_manifest = observation["boundary_stream_manifest_id"]
    if mass_at == 0.0:
        if boundary_uniform is not None or boundary_manifest is not None:
            raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "observation_boundary")
        coverage_exception = model_exception
    else:
        if (
            type(boundary_uniform) is not float
            or not 0.0 <= boundary_uniform < 1.0
            or not _sha256_identifier(boundary_manifest)
        ):
            raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "observation_boundary")
        coverage_exception = model_exception or (tie and boundary_uniform < resolved_weight)
    expected_quantile = _positive_zero(
        (float(model_exception) - tail_probability) * (loss - raw_var)
    )
    expected_excess = _positive_zero(max(0.0, loss - raw_var))
    expected_ratio = _positive_zero(loss / raw_var) if raw_var > 0.0 else None
    if (
        observation["model_exception"] is not model_exception
        or observation["inclusive_exception"] is not inclusive_exception
        or observation["public_limit_breach"] is not public_breach
        or observation["coverage_exception"] is not coverage_exception
        or observation["excess_loss"] != expected_excess
        or observation["loss_to_var_ratio"] != expected_ratio
        or observation["quantile_score"] != expected_quantile
    ):
        raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "observation_scores")

    es_fields = ("raw_es", "public_es", "fz0_score", "boundary_tail_weight", "z2_term")
    if not has_es:
        if any(observation[field] is not None for field in es_fields):
            raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "observation_es_scores")
        return
    raw_es = observation["raw_es"]
    public_es = observation["public_es"]
    if (
        type(raw_es) is not float
        or type(public_es) is not float
        or public_es != max(0.0, raw_es)
        or raw_es < raw_var
    ):
        raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "observation_es_scores")
    expected_tail_weight = float(model_exception) + resolved_weight * float(tie)
    if observation["boundary_tail_weight"] != expected_tail_weight:
        raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "observation_es_scores")
    if raw_es <= 0.0:
        if observation["fz0_score"] is not None or observation["z2_term"] is not None:
            raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "observation_es_scores")
        return
    expected_fz0 = _positive_zero(
        float(model_exception) * (loss - raw_var) / (tail_probability * raw_es)
        + raw_var / raw_es
        + math.log(raw_es)
        - 1.0
    )
    expected_z2 = _positive_zero(1.0 - expected_tail_weight * loss / (tail_probability * raw_es))
    if observation["fz0_score"] != expected_fz0 or observation["z2_term"] != expected_z2:
        raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "observation_es_scores")


def _require_observation_source_values(
    evaluation: ValidatedBacktestPackage,
    *,
    forecasts: Sequence[ValidatedBacktestPackage],
    realizations: Sequence[ValidatedBacktestPackage],
) -> None:
    forecast_tables = {
        (child.package.calculation_id, child.package.attempt_id): child.table("forecast")
        for child in forecasts
    }
    realization_payloads = {
        (child.package.calculation_id, child.package.attempt_id): _object_document(
            child, BACKTEST_REALIZATION_CONTEXT_SCHEMA_NAME
        )
        for child in realizations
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
    for observation in evaluation.table("observation").rows:
        if observation["evaluation_disposition"] != "INCLUDED":
            if any(observation[field] is not None for field in financial_fields):
                raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "observation_values")
            continue
        forecast_key = (
            cast(str, observation["forecast_calculation_id"]),
            cast(str, observation["forecast_attempt_id"]),
        )
        realization_key = (
            observation["realization_calculation_id"],
            observation["realization_attempt_id"],
        )
        forecast_table = forecast_tables.get(forecast_key)
        realization = realization_payloads.get(cast(tuple[str, str], realization_key))
        if forecast_table is None or realization is None:
            raise _error("BACKTEST_GRAPH_REFERENCE_MISSING", "observation_sources")
        cells = {
            row["risk_measure"]: row
            for row in forecast_table.rows
            if row["horizon_sessions"] == observation["horizon_sessions"]
            and row["expected_schedule_index"] == observation["expected_schedule_index"]
            and row["model_id"] == observation["model_id"]
            and row["evaluation_method"] == observation["evaluation_method"]
            and row["confidence_level"] == observation["confidence_level"]
        }
        var = cells.get("VAR")
        es = cells.get("ES")
        if var is None or set(cells) not in ({"VAR"}, {"VAR", "ES"}):
            raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "forecast_risk_cells")
        expected_values = {
            "raw_var": var["raw_forecast"],
            "public_var": var["public_forecast"],
            "raw_es": None if es is None else es["raw_forecast"],
            "public_es": None if es is None else es["public_forecast"],
            "predictive_mass_above": var["predictive_mass_above"],
            "predictive_mass_at": var["predictive_mass_at"],
            "predictive_boundary_weight": var["predictive_boundary_weight"],
            "scoring_pnl": realization["scoring_pnl"],
            "realized_loss": realization["realized_loss"],
        }
        if any(observation[field] != value for field, value in expected_values.items()):
            raise _error("BACKTEST_EVALUATION_SOURCE_MISMATCH", "observation_values")
        _require_observation_derived_values(observation, has_es=es is not None)


def _require_persisted_aggregate_values(row: BacktestTableRow) -> None:
    try:
        availability = ResultAvailability(cast(str, row["availability"]))
    except (TypeError, ValueError):
        raise _error("BACKTEST_EVALUATION_AGGREGATE_MISMATCH", "availability") from None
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
        raise _error("BACKTEST_EVALUATION_AGGREGATE_MISMATCH", "aggregate_values")


def _require_persisted_bootstrap_row(
    row: BacktestTableRow,
    *,
    bootstrap_policy_ids: set[str],
) -> None:
    try:
        purpose = BacktestStreamPurpose(cast(str, row["stream_purpose"]))
    except (TypeError, ValueError):
        raise _error("BACKTEST_EVALUATION_AGGREGATE_MISMATCH", "stream_purpose") from None
    if purpose is BacktestStreamPurpose.BOUNDARY_RANDOMIZATION:
        raise _error("BACKTEST_EVALUATION_AGGREGATE_MISMATCH", "stream_purpose")
    expected_policy = {
        BacktestStreamPurpose.BERNOULLI_BOOTSTRAP: FINITE_BERNOULLI_POLICY_ID,
        BacktestStreamPurpose.CONDITIONAL_INDEPENDENCE_PERMUTATION: (
            CONDITIONAL_PERMUTATION_POLICY_ID
        ),
        BacktestStreamPurpose.STATIONARY_BOOTSTRAP: STATIONARY_BOOTSTRAP_POLICY_ID,
        BacktestStreamPurpose.SEGMENTED_STATIONARY_BOOTSTRAP: OVERLAP_POLICY_ID,
    }[purpose]
    requested = row["requested_replication_count"]
    used = row["used_replication_count"]
    ladder = (
        FINITE_LR_REPLICATION_LADDER
        if purpose
        in {
            BacktestStreamPurpose.BERNOULLI_BOOTSTRAP,
            BacktestStreamPurpose.CONDITIONAL_INDEPENDENCE_PERMUTATION,
        }
        else SCORE_REPLICATION_LADDER
    )
    block_length = row["block_length"]
    exceedance = row["exceedance_count"]
    complete = row["complete_origin_count"]
    inferential = row["inferential_origin_count"]
    short = row["short_segment_count"]
    short_lengths = row["short_segment_lengths"]
    segmented = purpose is BacktestStreamPurpose.SEGMENTED_STATIONARY_BOOTSTRAP
    if (
        expected_policy not in bootstrap_policy_ids
        or type(requested) is not int
        or type(used) is not int
        or not 0 <= used <= requested
        or requested not in {0, *ladder}
        or used not in {0, *ladder}
        or (used == 0 and exceedance is not None)
        or (
            used > 0
            and row["p_value"] is not None
            and (type(exceedance) is not int or not 0 <= exceedance <= used)
        )
        or (used > 0 and row["p_value"] is None and exceedance is not None)
        or (
            purpose
            in {
                BacktestStreamPurpose.BERNOULLI_BOOTSTRAP,
                BacktestStreamPurpose.CONDITIONAL_INDEPENDENCE_PERMUTATION,
            }
            and block_length is not None
        )
        or (
            purpose is BacktestStreamPurpose.STATIONARY_BOOTSTRAP
            and (
                (used > 0 and (type(block_length) is not int or block_length < 1))
                or (used == 0 and block_length is not None)
            )
        )
        or (segmented and (type(block_length) is not int or block_length < 5))
        or segmented != (row["horizon_sessions"] == 10)
        or type(complete) is not int
        or type(inferential) is not int
        or type(short) is not int
        or type(short_lengths) is not tuple
        or not 0 <= inferential <= complete
        or short != complete - inferential
        or short != sum(cast(tuple[int, ...], short_lengths))
        or (
            used == 0
            and (row["stream_manifest_id"] is not None or row["distribution_checksum"] is not None)
        )
        or (
            used > 0
            and (
                not _sha256_identifier(row["stream_manifest_id"])
                or not _sha256_identifier(row["distribution_checksum"])
            )
        )
        or (
            segmented
            and (
                type(row["segment_count"]) is not int
                or row["segment_count"] < 0
                or (row["segment_count"] > 0 and not _sha256_identifier(row["segment_manifest_id"]))
            )
        )
        or (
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
        )
    ):
        raise _error("BACKTEST_EVALUATION_AGGREGATE_MISMATCH", "bootstrap_evidence")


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


def _require_persisted_evaluation_aggregates(
    evaluation: ValidatedBacktestPackage,
    *,
    protocol: ValidatedBacktestPackage,
) -> None:
    evaluation_payload = _object_document(
        evaluation,
        BACKTEST_EVALUATION_CONTEXT_SCHEMA_NAME,
    )
    protocol_payload = _object_document(protocol, BACKTEST_PROTOCOL_SCHEMA_NAME)
    calculation_evidence = cast(
        Mapping[str, object],
        evaluation_payload["aggregate_calculation_evidence"],
    )
    try:
        _require_aggregate_evidence_inventory(
            protocol_calculation_id=cast(str, protocol_payload["protocol_calculation_id"]),
            candidate_registry=cast(
                Sequence[Mapping[str, object]],
                protocol_payload["candidate_registry"],
            ),
            comparison_registry=cast(
                Sequence[Mapping[str, object]],
                protocol_payload["comparison_registry"],
            ),
            multiplicity_policy_id=cast(str, protocol_payload["multiplicity_policy_id"]),
            regime_policy_id=cast(str, protocol_payload["regime_policy_id"]),
            schedule_rows=tuple(row.as_mapping() for row in protocol.table("schedule").rows),
            observation_rows=tuple(
                row.as_mapping() for row in evaluation.table("observation").rows
            ),
            evidence=calculation_evidence,
        )
        projected = project_evaluation_aggregate_rows(calculation_evidence)
    except (KeyError, TypeError, ValueError) as exc:
        raise _error("BACKTEST_EVALUATION_AGGREGATE_MISMATCH", "calculation_evidence") from exc
    for table_name, expected_rows in projected.items():
        actual_rows = tuple(row.as_mapping() for row in evaluation.table(table_name.value).rows)
        if canonical_json_bytes(actual_rows) != canonical_json_bytes(expected_rows):
            raise _error(
                "BACKTEST_EVALUATION_AGGREGATE_MISMATCH",
                f"{table_name.value}_typed_output",
            )
    candidates = {
        (row["horizon_sessions"], row["model_id"], row["evaluation_method"])
        for row in cast(list[dict[str, Any]], protocol_payload["candidate_registry"])
    }
    aggregate_names = (
        "summary",
        "rolling",
        "regime",
        "score-comparison",
        "bootstrap-evidence",
        "cohort",
        "failure-count",
    )
    for schema_name in aggregate_names:
        for row in evaluation.table(schema_name).rows:
            confidence_levels = (
                (0.95, 0.975, 0.99) if row["horizon_sessions"] == 1 else (0.975, 0.99)
            )
            if (
                row["horizon_sessions"],
                row["model_id"],
                row["evaluation_method"],
            ) not in candidates or row["confidence_level"] not in confidence_levels:
                raise _error("BACKTEST_EVALUATION_AGGREGATE_MISMATCH", "aggregate_scope")
            if schema_name != "failure-count":
                _require_persisted_aggregate_values(row)

    if any(
        row["horizon_sessions"] != 1
        or row["window_size"] not in (60, 250)
        or cast(date, row["window_start_session"]) > cast(date, row["window_end_session"])
        for row in evaluation.table("rolling").rows
    ):
        raise _error("BACKTEST_EVALUATION_AGGREGATE_MISMATCH", "rolling")
    if any(
        row["horizon_sessions"] != 1
        or row["regime_definition_id"] != protocol_payload["regime_policy_id"]
        or row["regime"] not in {"LOW_VOLATILITY", "NORMAL_VOLATILITY", "HIGH_VOLATILITY"}
        for row in evaluation.table("regime").rows
    ):
        raise _error("BACKTEST_EVALUATION_AGGREGATE_MISMATCH", "regime")

    actual_comparisons = {
        (
            row["horizon_sessions"],
            row["confidence_level"],
            row["candidate_model_id"],
            row["candidate_evaluation_method"],
            row["challenger_model_id"],
            row["challenger_evaluation_method"],
            row["score_id"],
        ): row
        for row in evaluation.table("score-comparison").rows
    }
    expected_comparisons: dict[tuple[object, ...], Mapping[str, Any]] = {}
    for comparison in cast(list[Mapping[str, Any]], protocol_payload["comparison_registry"]):
        candidate = cast(Mapping[str, Any], comparison["candidate_identity"])
        challenger = cast(Mapping[str, Any], comparison["challenger_identity"])
        key = (
            comparison["horizon_sessions"],
            comparison["confidence_level"],
            candidate["model_id"],
            candidate["evaluation_method"],
            challenger["model_id"],
            challenger["evaluation_method"],
            comparison["score_id"],
        )
        expected_comparisons[key] = comparison
    if set(actual_comparisons) != set(expected_comparisons):
        raise _error("BACKTEST_EVALUATION_AGGREGATE_MISMATCH", "comparison_registry")
    for key, row in actual_comparisons.items():
        comparison = expected_comparisons[key]
        candidate = cast(Mapping[str, Any], comparison["candidate_identity"])
        if (
            row["model_id"] != candidate["model_id"]
            or row["evaluation_method"] != candidate["evaluation_method"]
            or row["metric_id"] != comparison["comparison_id"]
            or row["slice_type"] != "PAIRED_COMPARISON"
            or row["slice_id"] != comparison["comparison_id"]
            or row["multiplicity_policy_id"] != protocol_payload["multiplicity_policy_id"]
        ):
            raise _error("BACKTEST_EVALUATION_AGGREGATE_MISMATCH", "comparison_registry")

    bootstrap_policies = set(cast(list[str], protocol_payload["bootstrap_policy_ids"]))
    for row in evaluation.table("bootstrap-evidence").rows:
        _require_persisted_bootstrap_row(row, bootstrap_policy_ids=bootstrap_policies)

    observations = evaluation.table("observation").rows
    schedule = protocol.table("schedule").rows
    origin_indices = tuple(sorted({cast(int, row["expected_schedule_index"]) for row in schedule}))
    complete_ten = tuple(
        index
        for index in origin_indices
        if sum(
            row["evaluation_disposition"] == "INCLUDED"
            for row in observations
            if row["horizon_sessions"] == 10 and row["expected_schedule_index"] == index
        )
        == 4
    )
    cohort_groups: dict[tuple[object, ...], list[BacktestTableRow]] = defaultdict(list)
    for row in evaluation.table("cohort").rows:
        cohort_groups[
            (row["model_id"], row["evaluation_method"], row["confidence_level"], row["metric_id"])
        ].append(row)
    cohort_by_origin = {
        cast(int, row["expected_schedule_index"]): cast(int, row["cohort_index"])
        for row in schedule
        if row["horizon_sessions"] == 10
    }
    for rows in cohort_groups.values():
        by_index = {cast(int, row["cohort_index"]): row for row in rows}
        if set(by_index) != set(range(10)):
            raise _error("BACKTEST_EVALUATION_AGGREGATE_MISMATCH", "cohort_coverage")
        for cohort_index, row in by_index.items():
            scheduled = tuple(
                index for index in origin_indices if cohort_by_origin[index] == cohort_index
            )
            complete = tuple(index for index in scheduled if index in complete_ten)
            gaps = tuple(index for index in scheduled if index not in complete_ten)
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
                raise _error("BACKTEST_EVALUATION_AGGREGATE_MISMATCH", "cohort_counts")

    expected_failures: dict[str, int] = {}
    for row in observations:
        for code in cast(tuple[str, ...], row["reason_codes"]):
            expected_failures[code] = expected_failures.get(code, 0) + 1
    if not expected_failures:
        expected_failures = {"NO_FAILURE": 0}
    failure_rows = evaluation.table("failure-count").rows
    actual_failures = {
        cast(str, row["failure_reason_code"]): cast(int, row["failure_count"])
        for row in failure_rows
    }
    if len(actual_failures) != len(failure_rows) or actual_failures != expected_failures:
        raise _error("BACKTEST_EVALUATION_AGGREGATE_MISMATCH", "failure_counts")


def _expected_evidence_interpretation(
    evaluation: ValidatedBacktestPackage,
    *,
    common_observation_count: int,
    material_limitation_codes: Sequence[object],
) -> CalibrationEvidenceInterpretation:
    if common_observation_count < MINIMUM_INFERENCE_OBSERVATIONS:
        return CalibrationEvidenceInterpretation.NOT_ENOUGH_EVIDENCE
    classifications: list[ScreenClassification] = []
    for row in evaluation.table("summary").rows:
        try:
            classifications.append(ScreenClassification(cast(str, row["classification"])))
        except (TypeError, ValueError):
            continue
    if ScreenClassification.RED_STATISTICAL_SCREEN in classifications:
        return CalibrationEvidenceInterpretation.CONCERN
    if (
        material_limitation_codes
        or not classifications
        or any(
            classification is not ScreenClassification.NO_REJECTION_AT_5_PERCENT
            for classification in classifications
        )
    ):
        return CalibrationEvidenceInterpretation.WATCH
    return CalibrationEvidenceInterpretation.NO_EVIDENCE_OF_MISCALIBRATION


def _persisted_block_state(
    evaluation: ValidatedBacktestPackage,
    schema_name: str,
) -> tuple[str, tuple[str, ...]]:
    sources_by_schema = {
        "summary": frozenset({AggregateEvidenceSourceKind.ONE_SESSION_PRIMARY_MONTE_CARLO_SCREEN}),
        "score-comparison": frozenset(
            {
                AggregateEvidenceSourceKind.ONE_SESSION_PAIRED_SCORE_COMPARISON,
                AggregateEvidenceSourceKind.TEN_SESSION_PAIRED_SCORE_COMPARISON,
            }
        ),
        "rolling": frozenset({AggregateEvidenceSourceKind.ROLLING_WINDOW_RESULT}),
        "regime": frozenset({AggregateEvidenceSourceKind.REGIME_CELL_SUMMARY}),
    }
    allowed_sources = sources_by_schema[schema_name]
    payload = cast(
        Mapping[str, object],
        evaluation.document(BACKTEST_EVALUATION_CONTEXT_SCHEMA_NAME)[
            "aggregate_calculation_evidence"
        ],
    )
    families = cast(Mapping[str, object], payload["families"])
    records = cast(list[Mapping[str, object]], families[schema_name])
    outputs = tuple(
        cast(Mapping[str, object], record["typed_output"])
        for record in records
        if AggregateEvidenceSourceKind(cast(str, record["source_kind"])) in allowed_sources
    )
    availabilities = tuple(
        ResultAvailability(cast(str, output["availability"])) for output in outputs
    )
    if not availabilities:
        availability = "NOT_AVAILABLE"
    elif ResultAvailability.FAILED in availabilities:
        availability = "FAILED"
    elif all(row is ResultAvailability.NOT_APPLICABLE for row in availabilities):
        availability = "NOT_APPLICABLE"
    elif ResultAvailability.AVAILABLE in availabilities:
        availability = "AVAILABLE"
    else:
        availability = "NOT_AVAILABLE"
    reasons = {
        cast(str, output["reason_code"]) for output in outputs if output["reason_code"] is not None
    }
    if schema_name == "regime":
        reasons.update(
            "REGIME_CELL_DESCRIPTIVE_ONLY"
            for output in outputs
            if output["evidence_classification"] == "DESCRIPTIVE_ONLY"
        )
    ordered_reasons = tuple(sorted(reasons))
    if availability != "AVAILABLE" and not ordered_reasons:
        ordered_reasons = ("BACKTEST_PRESENTATION_BLOCK_SOURCE_UNAVAILABLE",)
    return availability, ordered_reasons


def _require_evidence_result_relationships(
    context: Mapping[str, Any],
    *,
    evaluation: ValidatedBacktestPackage,
    evaluation_context: Mapping[str, Any],
) -> None:
    common = cast(Mapping[str, Any], context["one_session_common_schedule"])
    complete_count = len(cast(list[int], common["complete_indices"]))
    scheduled = cast(list[int], common["scheduled_indices"])
    expected_class = (
        "DESCRIPTIVE_ONLY"
        if complete_count < MINIMUM_INFERENCE_OBSERVATIONS
        else "RESEARCH_INFERENCE_LIMITED_POWER"
        if complete_count < PROMOTION_SAMPLE_OBSERVATIONS
        else "PROMOTION_SAMPLE_ELIGIBLE"
    )
    expected_interpretation = _expected_evidence_interpretation(
        evaluation,
        common_observation_count=complete_count,
        material_limitation_codes=cast(list[object], context["material_limitation_codes"]),
    )
    expected_eligible = (
        evaluation_context["status"] == "COMPLETE"
        and cast(list[int], common["complete_indices"]) == scheduled
        and common["longest_contiguous_segment"] >= PROMOTION_SAMPLE_OBSERVATIONS
    )
    expected_status = (
        "PARTIAL"
        if evaluation_context["status"] == "PARTIAL"
        else "COMPLETED_WITH_WARNINGS"
        if context["material_concern_codes"]
        or context["material_limitation_codes"]
        or expected_interpretation
        is not CalibrationEvidenceInterpretation.NO_EVIDENCE_OF_MISCALIBRATION
        else "COMPLETED"
    )
    blocks = cast(list[Mapping[str, Any]], context["presentation_blocks"])
    summary_reasons = tuple(
        sorted(
            {
                *(("BACKTEST_EVIDENCE_PARTIAL",) if expected_status == "PARTIAL" else ()),
                *cast(list[str], context["material_concern_codes"]),
                *cast(list[str], context["material_limitation_codes"]),
            }
        )
    )
    partial_reasons = ("BACKTEST_EVIDENCE_PARTIAL",) if expected_status == "PARTIAL" else ()
    primary_state = _persisted_block_state(evaluation, "summary")
    score_state = _persisted_block_state(evaluation, "score-comparison")
    rolling_state = _persisted_block_state(evaluation, "rolling")
    regime_state = _persisted_block_state(evaluation, "regime")
    cohort_state = (
        ("AVAILABLE", partial_reasons)
        if context["complete_origin_count"] > 0
        else ("NOT_AVAILABLE", ("TEN_SESSION_NO_COMPLETE_COMMON_ORIGINS",))
    )
    expected_blocks = (
        ("AVAILABLE", summary_reasons, expected_interpretation.value),
        ("AVAILABLE", partial_reasons, None),
        (*primary_state, expected_interpretation.value),
        (*score_state, None),
        (*rolling_state, None),
        (*regime_state, None),
        (*cohort_state, None),
        ("AVAILABLE", (), None),
        ("AVAILABLE", (), None),
    )
    actual_blocks = tuple(
        (
            row["availability"],
            tuple(cast(list[str], row["reason_codes"])),
            row["interpretation"],
        )
        for row in blocks
    )
    if (
        context["evaluation_input_logical_digest"] != evaluation_context["input_logical_digest"]
        or context["evaluation_output_logical_digest"]
        != evaluation_context["output_logical_digest"]
        or context["one_session_evidence_class"] != expected_class
        or context["aggregate_interpretation"] != expected_interpretation.value
        or context["promotion_sample_eligible"] is not expected_eligible
        or context["status"] != expected_status
        or tuple(row["block_id"] for row in blocks)
        != tuple(row.value for row in EVIDENCE_PRESENTATION_BLOCK_ORDER)
        or actual_blocks != expected_blocks
    ):
        raise _error("BACKTEST_EVIDENCE_RESULT_MISMATCH", "interpretation")


def _require_join_source(join: Mapping[str, Any], *, prefix: str, package: SealedPackage) -> None:
    if (
        join[f"{prefix}_calculation_id"] != package.calculation_id
        or join[f"{prefix}_attempt_id"] != package.attempt_id
        or join[f"{prefix}_calculation_manifest_digest"] != package.calculation_manifest_hash
        or join[f"{prefix}_attempt_manifest_digest"] != package.attempt_manifest_hash
        or join[f"{prefix}_checksum_manifest_digest"] != package.checksum_manifest_hash
        or join[f"{prefix}_seal_digest"] != _sha256_bytes(read_sealed_artifact(package, SEAL_PATH))
    ):
        raise _error("BACKTEST_JOIN_DIGEST_MISMATCH", prefix)


def validate_backtest_graph(dependencies: object) -> ValidatedBacktestGraph:
    """Validate exact node references and copied-table logical equality."""

    if type(dependencies) is not BacktestPackageDependencies:
        raise _error("BACKTEST_GRAPH_INVALID", "dependencies")
    protocol = validate_backtest_protocol_package(dependencies.protocol)
    forecasts = tuple(validate_backtest_forecast_package(item) for item in dependencies.forecasts)
    realizations = tuple(
        validate_backtest_realization_package(item) for item in dependencies.realizations
    )
    for child in (*forecasts, *realizations):
        _require_parent_reference(child, protocol)
    evaluation = (
        None
        if dependencies.evaluation is None
        else validate_backtest_evaluation_package(dependencies.evaluation)
    )
    predecessor_evaluations = tuple(
        validate_backtest_evaluation_package(item) for item in dependencies.predecessor_evaluations
    )
    for predecessor in predecessor_evaluations:
        _require_parent_reference(predecessor, protocol)
    current_risk = dependencies.current_risk
    if evaluation is not None:
        _require_parent_reference(evaluation, protocol)
        payload = _object_document(evaluation, BACKTEST_EVALUATION_CONTEXT_SCHEMA_NAME)
        _require_evaluation_child_sources(
            payload,
            protocol=protocol,
            forecasts=forecasts,
            realizations=realizations,
        )
        _require_observation_source_values(
            evaluation,
            forecasts=forecasts,
            realizations=realizations,
        )
        _require_persisted_evaluation_aggregates(
            evaluation,
            protocol=protocol,
        )
        predecessor_reference = payload["predecessor_reference"]
        if predecessor_reference is None:
            if predecessor_evaluations:
                raise _error("BACKTEST_GRAPH_REFERENCE_MISMATCH", "predecessor_reference")
        elif len(predecessor_evaluations) != 1 or canonical_json_bytes(
            predecessor_reference
        ) != canonical_json_bytes(
            validated_backtest_package_reference(
                predecessor_evaluations[0].package
            ).canonical_payload()
        ):
            raise _error("BACKTEST_GRAPH_REFERENCE_MISMATCH", "predecessor_reference")
        if current_risk is None:
            raise _error("BACKTEST_GRAPH_REFERENCE_MISSING", "current_risk")
        try:
            checked_risk = validate_sealed_package(current_risk)
            risk_calculation = read_sealed_calculation(checked_risk)
        except PersistenceContractError as exc:
            raise BacktestArtifactError(exc.code, field=exc.field) from None
        if risk_calculation.run_type is not RunType.DAILY_RISK:
            raise _error("BACKTEST_GRAPH_REFERENCE_MISMATCH", "current_risk")
        if checked_risk.attempt_status not in {
            AttemptStatus.COMPLETED,
            AttemptStatus.COMPLETED_WITH_WARNINGS,
            AttemptStatus.PARTIAL,
        }:
            raise _error("BACKTEST_GRAPH_REFERENCE_MISMATCH", "current_risk")
        if canonical_json_bytes(payload["source_daily_risk_reference"]) != canonical_json_bytes(
            validated_backtest_package_reference(checked_risk).canonical_payload()
        ):
            raise _error("BACKTEST_GRAPH_REFERENCE_MISMATCH", "current_risk")
        from equity_risk_engine.persistence.retail_results import (
            RetailResultArtifactError,
            validate_retail_result_package_compatible,
        )

        try:
            validate_retail_result_package_compatible(checked_risk)
        except RetailResultArtifactError as exc:
            raise BacktestArtifactError(exc.code, field=exc.field) from None
        current_risk = checked_risk
        child_realizations = {
            child.package.attempt_id: _realization_row_from_document(
                _object_document(child, BACKTEST_REALIZATION_CONTEXT_SCHEMA_NAME)
            )
            for child in realizations
        }
        ledger = evaluation.table("realization")
        ledger_by_attempt = {
            cast(str, row["realization_attempt_id"]): row
            for row in ledger.rows
            if row["realization_attempt_id"] is not None
        }
        if set(ledger_by_attempt) != set(child_realizations) or any(
            ledger_by_attempt[attempt_id].as_mapping() != row.as_mapping()
            for attempt_id, row in child_realizations.items()
        ):
            raise _error("BACKTEST_GRAPH_REFERENCE_MISMATCH", "realization_ledger")
    evidence = (
        None
        if dependencies.evidence is None
        else validate_backtest_evidence_package(dependencies.evidence)
    )
    if evidence is not None:
        if evaluation is None or current_risk is None:
            raise _error("BACKTEST_GRAPH_REFERENCE_MISSING", "evidence_sources")
        context = _object_document(evidence, BACKTEST_EVIDENCE_CONTEXT_SCHEMA_NAME)
        if context[
            "protocol_calculation_id"
        ] != protocol.package.calculation_id or canonical_json_bytes(
            context["evaluation_reference"]
        ) != canonical_json_bytes(
            validated_backtest_package_reference(evaluation.package).canonical_payload()
        ):
            raise _error("BACKTEST_GRAPH_REFERENCE_MISMATCH", "evaluation")
        evaluation_context = _object_document(evaluation, BACKTEST_EVALUATION_CONTEXT_SCHEMA_NAME)
        common_schedules = cast(list[dict[str, Any]], evaluation_context["common_schedules"])
        ten_session_common = common_schedules[1]
        protocol_context = _object_document(protocol, BACKTEST_PROTOCOL_SCHEMA_NAME)
        ten_candidates = {
            row["evaluation_method"]: row["model_id"]
            for row in cast(list[dict[str, Any]], protocol_context["candidate_registry"])
            if row["horizon_sessions"] == 10
        }
        if (
            context["evaluation_status"] != evaluation_context["status"]
            or context["pending_row_count"] != evaluation_context["pending_row_count"]
            or context["one_session_common_schedule"] != common_schedules[0]
            or any(
                row["complete_indices"] != ten_session_common["complete_indices"]
                or row["complete_origin_count"] != len(ten_session_common["complete_indices"])
                or (
                    row["complete_origin_count"] > 0
                    and (
                        row["protocol_calculation_id"] != protocol.package.calculation_id
                        or row["fhs_model_id"]
                        != ten_candidates["DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D"]
                        or row["direct_hs_model_id"]
                        != ten_candidates["DIRECT_HISTORICAL_10D_CONTROL"]
                    )
                )
                for row in context["ten_session_evidence"]
            )
        ):
            raise _error("BACKTEST_GRAPH_REFERENCE_MISMATCH", "evidence_counts")
        _require_evidence_result_relationships(
            context,
            evaluation=evaluation,
            evaluation_context=evaluation_context,
        )
        evaluation_digests = evaluation.table_digests
        expected_copied_names = set(evaluation_digests).difference({"realization"})
        if set(evidence.table_digests) != expected_copied_names:
            raise _error("BACKTEST_COPIED_TABLE_MISMATCH", "table_digests")
        for schema_name, digest in evidence.table_digests.items():
            if (
                schema_name not in _EVIDENCE_COPY_TABLE_NAMES
                or evaluation_digests.get(schema_name) != digest
            ):
                raise _error("BACKTEST_COPIED_TABLE_MISMATCH", schema_name)
        join = _object_document(evidence, BACKTEST_DASHBOARD_JOIN_SCHEMA_NAME)
        _require_join_source(join, prefix="current_risk", package=current_risk)
        # D140: the backtest source is the prior evaluation, never the enclosing evidence.
        _require_join_source(join, prefix="backtest", package=evaluation.package)
        if any(
            join[join_field] != protocol_context[protocol_field]
            for join_field, protocol_field in (
                ("portfolio_currency", "currency"),
                ("provider_policy_id", "provider_policy_id"),
                ("backtest_provider_vintage_domain_id", "provider_vintage_domain_id"),
                ("calendar_id", "calendar_id"),
                ("calendar_version", "calendar_version"),
                ("backtest_portfolio_mode", "portfolio_mode"),
                ("backtest_historical_mode", "historical_mode"),
                ("realization_policy_ids", "realization_policy_ids"),
            )
        ):
            raise _error("BACKTEST_JOIN_SCOPE_MISMATCH", "backtest")
    promotion_assessment = (
        None
        if dependencies.promotion_assessment is None
        else validate_backtest_promotion_assessment_package(dependencies.promotion_assessment)
    )
    if promotion_assessment is not None:
        if evidence is None or evaluation is None:
            raise _error("BACKTEST_GRAPH_REFERENCE_MISSING", "promotion_assessment")
        assessment = _object_document(
            promotion_assessment, BACKTEST_PROMOTION_ASSESSMENT_SCHEMA_NAME
        )
        protocol_context = _object_document(protocol, BACKTEST_PROTOCOL_SCHEMA_NAME)
        evaluation_context = _object_document(evaluation, BACKTEST_EVALUATION_CONTEXT_SCHEMA_NAME)
        _require_promotion_assessment_graph_payload(
            assessment,
            protocol_calculation_id=protocol.package.calculation_id,
            evidence_reference=validated_backtest_package_reference(
                evidence.package
            ).canonical_payload(),
            candidate_registry=protocol_context["candidate_registry"],
            common_schedules=evaluation_context["common_schedules"],
        )
    return ValidatedBacktestGraph(
        protocol,
        forecasts,
        realizations,
        evaluation,
        predecessor_evaluations,
        evidence,
        promotion_assessment,
        current_risk,
    )


def _locator_primary_key(locator: SourceCellLocator) -> dict[str, object]:
    try:
        key = json.loads(locator.source_primary_key_json)
    except json.JSONDecodeError:
        raise _error("SOURCE_CELL_PRIMARY_KEY_INVALID", "source_primary_key") from None
    if type(key) is not dict:
        raise _error("SOURCE_CELL_PRIMARY_KEY_INVALID", "source_primary_key")
    return cast(dict[str, object], key)


def _read_backtest_cell(
    validated: ValidatedBacktestPackage,
    locator: SourceCellLocator,
    *,
    expected_attempt_id: object,
    consumed_fields_understood: object,
) -> object:
    package = validated.package
    if type(expected_attempt_id) is not str or expected_attempt_id != package.attempt_id:
        raise _error("SEALED_PACKAGE_ATTEMPT_MISMATCH", "attempt_id")
    catalog = dict(package.schema_catalog)
    writer_version = catalog.get(locator.source_schema_name)
    if writer_version is None:
        raise _error("SOURCE_CELL_SCHEMA_MISMATCH", "source_schema_name")
    try:
        require_schema_compatible(
            writer_version,
            locator.source_schema_version,
            consumed_fields_understood=consumed_fields_understood,
        )
    except PersistenceContractError as exc:
        raise BacktestArtifactError(exc.code, field=exc.field) from None
    primary_key = _locator_primary_key(locator)
    if locator.source_schema_name in BACKTEST_JSON_ARTIFACT_PATHS:
        expected_path = BACKTEST_JSON_ARTIFACT_PATHS[locator.source_schema_name]
        if locator.source_relative_path != expected_path:
            raise _error("SOURCE_CELL_PATH_MISMATCH", "source_relative_path")
        payload = validated.document(locator.source_schema_name)
        key_fields = tuple(
            cast(list[str], _schema_source(locator.source_schema_name)["primary_key"])
        )
        if set(primary_key) != set(key_fields):
            raise _error("SOURCE_CELL_NOT_FOUND", "source_primary_key")
        rows = payload if type(payload) is list else [payload]
        json_matches = [
            row
            for row in rows
            if type(row) is dict
            and all(row.get(field) == primary_key[field] for field in key_fields)
        ]
        if len(json_matches) != 1:
            raise _error("SOURCE_CELL_NOT_FOUND", "source_primary_key")
        matched = cast(dict[str, Any], json_matches[0])
        if locator.source_field not in matched:
            raise _error("SOURCE_CELL_NOT_FOUND", "source_field")
        return matched[locator.source_field]
    if locator.source_schema_name not in BACKTEST_TABLE_CONTRACTS:
        raise _error("SOURCE_CELL_SCHEMA_MISMATCH", "source_schema_name")
    table = validated.table(locator.source_schema_name)
    contract = BACKTEST_TABLE_CONTRACTS[table.schema_name]
    if set(primary_key) != set(contract.primary_key):
        raise _error("SOURCE_CELL_PRIMARY_KEY_INVALID", "source_primary_key")
    field_by_name = {field.name: field for field in contract.arrow_schema}
    try:
        normalized_primary_key = {
            field: _canonical_primary_key_scalar(value, field_by_name[field])
            for field, value in primary_key.items()
        }
    except KeyError:
        raise _error("SOURCE_CELL_PRIMARY_KEY_INVALID", "source_primary_key") from None
    if locator.source_field not in table.rows[0].as_mapping():
        raise _error("SOURCE_CELL_NOT_FOUND", "source_field")
    matching_paths = [
        path
        for path in _artifact_files(package)
        if _table_schema_for_path(path) == table.schema_name
    ]
    if locator.source_relative_path not in matching_paths:
        raise _error("SOURCE_CELL_PATH_MISMATCH", "source_relative_path")
    table_matches = [
        row
        for row in table.rows
        if all(row[field] == value for field, value in normalized_primary_key.items())
    ]
    if len(table_matches) != 1:
        raise _error("SOURCE_CELL_NOT_FOUND", "source_primary_key")
    # The exact physical source part must contain the selected row.
    try:
        physical_rows = tuple(
            BacktestTableRow._from_decoded(table.schema_name, row)
            for row in pq.ParquetFile(
                pa.BufferReader(_artifact_files(package)[locator.source_relative_path])
            )
            .read()
            .to_pylist()
        )
    except (pa.ArrowException, OSError, KeyError, TypeError, ValueError, OverflowError):
        raise _error("SOURCE_CELL_PARQUET_INVALID", table.schema_name) from None
    if not any(_row_key(row) == _row_key(table_matches[0]) for row in physical_rows):
        raise _error("SOURCE_CELL_NOT_FOUND", "source_relative_path")
    return table_matches[0][locator.source_field]


@dataclass(frozen=True, slots=True)
class _BacktestSourceCellReadSession:
    validated: ValidatedBacktestPackage


_ACTIVE_SOURCE_CELL_SESSION: ContextVar[_BacktestSourceCellReadSession | None] = ContextVar(
    "equity_risk_engine_backtest_source_cell_session", default=None
)


@contextmanager
def backtest_source_cell_read_session(
    validated: ValidatedBacktestPackage,
) -> Iterator[None]:
    """Reuse one fully validated M6 package for an exact bounded read pass."""

    if type(validated) is not ValidatedBacktestPackage:
        raise _error("BACKTEST_SOURCE_SESSION_INVALID", "validated")
    checked = validate_backtest_package(validated.package)
    if checked != validated:
        raise _error("BACKTEST_SOURCE_SESSION_INVALID", "validated")
    token = _ACTIVE_SOURCE_CELL_SESSION.set(_BacktestSourceCellReadSession(checked))
    try:
        yield
    finally:
        _ACTIVE_SOURCE_CELL_SESSION.reset(token)


def read_backtest_source_cell(
    package: object,
    locator: object,
    *,
    expected_attempt_id: object,
    consumed_fields_understood: object,
) -> object:
    """Read one exact canonical JSON or qualified Parquet M6 source cell."""

    if type(locator) is not SourceCellLocator:
        raise _error("SOURCE_CELL_LOCATOR_INVALID", "locator")
    session = _ACTIVE_SOURCE_CELL_SESSION.get()
    if session is not None and package is session.validated.package:
        validated = session.validated
    else:
        validated = validate_backtest_package(package)
    return _read_backtest_cell(
        validated,
        locator,
        expected_attempt_id=expected_attempt_id,
        consumed_fields_understood=consumed_fields_understood,
    )


__all__ = [
    "BacktestArtifactError",
    "BacktestNodeKind",
    "BacktestPackageDependencies",
    "BacktestTable",
    "BacktestTableRow",
    "ValidatedBacktestGraph",
    "ValidatedBacktestPackage",
    "backtest_package_logical_digest",
    "backtest_source_cell_read_session",
    "backtest_table_logical_digest",
    "build_backtest_evaluation_sealed_package",
    "build_backtest_evidence_sealed_package",
    "build_backtest_forecast_sealed_package",
    "build_backtest_promotion_assessment_sealed_package",
    "build_backtest_protocol_sealed_package",
    "build_backtest_realization_sealed_package",
    "build_backtest_sealed_package",
    "build_backtest_table",
    "exact_sealed_package_reference",
    "read_backtest_source_cell",
    "validate_backtest_evaluation_package",
    "validate_backtest_evidence_package",
    "validate_backtest_forecast_package",
    "validate_backtest_graph",
    "validate_backtest_package",
    "validate_backtest_package_compatible",
    "validate_backtest_protocol_package",
    "validate_backtest_promotion_assessment_package",
    "validate_backtest_realization_package",
    "validated_backtest_package_reference",
]
