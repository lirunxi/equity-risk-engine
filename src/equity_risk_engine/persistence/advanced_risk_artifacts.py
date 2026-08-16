"""Closed generation-2 risk-artifact encoding, reading, and reconciliation.

This module is deliberately a persistence boundary.  It accepts canonical JSON
documents and already-computed rectangular rows, validates their identities and
relationships, and encodes them.  It does not import a model, simulation, valuation,
or risk implementation and it never calculates a replacement financial value.
"""

from __future__ import annotations

import json
import math
import re
import sys
from array import array
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import suppress
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime
from functools import cache, lru_cache
from hashlib import sha256
from itertools import groupby
from pathlib import Path, PurePosixPath
from typing import Any, Final, TypeAlias, cast, overload

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.compute as pc  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]

from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.canonical import canonical_json_bytes
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_SUPPORT_START,
    USEquitiesCalendar,
)
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.persistence.contracts import (
    PersistenceContractError,
    SealedPackage,
    build_sealed_package,
    validate_sealed_package,
)

ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION: Final = "2.0"
PARQUET_FORMAT_VERSION: Final = "2.6"
PARQUET_DATA_PAGE_VERSION: Final = "2.0"
PARQUET_COMPRESSION: Final = "zstd"
PARQUET_COMPRESSION_LEVEL: Final = 3
PARQUET_MAX_ROW_GROUP_ROWS: Final = 65_536
PARQUET_MAX_PART_ROWS: Final = 1_000_000

FITTED_MODEL_SCHEMA_NAME: Final = "fitted-model"
MODEL_RESULT_SCHEMA_NAME: Final = "model-result"
DIAGNOSTICS_SCHEMA_NAME: Final = "diagnostics"

FIT_TABLE_SCHEMA_NAMES: Final = (
    "conditional-volatility-fit",
    "conditional-volatility-state",
    "student-t-profile",
)
EVALUATION_TABLE_SCHEMA_NAMES: Final = (
    "risk-summary",
    "contribution",
    "scenario-pnl",
    "tail-scenario",
    "tail-scenario-position",
    "scenario-factor-state",
    "tail-cluster",
)
TABLE_SCHEMA_NAMES: Final = FIT_TABLE_SCHEMA_NAMES + EVALUATION_TABLE_SCHEMA_NAMES
JSON_SCHEMA_NAMES: Final = (
    FITTED_MODEL_SCHEMA_NAME,
    MODEL_RESULT_SCHEMA_NAME,
    DIAGNOSTICS_SCHEMA_NAME,
)
ALL_V2_SCHEMA_NAMES: Final = frozenset((*JSON_SCHEMA_NAMES, *TABLE_SCHEMA_NAMES))

_COMPATIBLE_SCHEMA_VERSIONS: ContextVar[Mapping[str, str] | None] = ContextVar(
    "equity_risk_engine_advanced_artifact_compatible_schema_versions",
    default=None,
)
_COMPATIBLE_WRITER_SCHEMAS: ContextVar[Mapping[str, bytes] | None] = ContextVar(
    "equity_risk_engine_advanced_artifact_compatible_writer_schemas",
    default=None,
)


def _artifact_schema_version(schema_name: str) -> str:
    versions = _COMPATIBLE_SCHEMA_VERSIONS.get()
    return (
        ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION
        if versions is None
        else versions.get(
            schema_name,
            ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION,
        )
    )


def _compatible_json_schema_source(schema_name: str) -> dict[str, Any]:
    writer_schemas = _COMPATIBLE_WRITER_SCHEMAS.get()
    content = None if writer_schemas is None else writer_schemas.get(schema_name)
    if content is not None:
        try:
            decoded = json.loads(
                content,
                object_pairs_hook=_reject_duplicate_pairs,
                parse_constant=_reject_nonfinite_constant,
            )
        except (UnicodeError, json.JSONDecodeError, ValueError):
            raise _error("ADVANCED_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name) from None
        if type(decoded) is not dict:
            raise _error("ADVANCED_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
        return cast(dict[str, Any], decoded)
    source = _schema_source(schema_name)
    writer_version = _artifact_schema_version(schema_name)
    if writer_version == ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION:
        return source
    compatible = deepcopy(source)
    compatible["schema_version"] = writer_version
    properties = compatible.get("properties")
    if type(properties) is not dict or type(properties.get("schema_version")) is not dict:
        raise _error("ADVANCED_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
    cast(dict[str, object], properties["schema_version"])["const"] = writer_version
    return compatible


_PARQUET_POLICY_METADATA: Final[dict[bytes, bytes]] = {
    b"engine.parquet.format_version": PARQUET_FORMAT_VERSION.encode("ascii"),
    b"engine.parquet.data_page_version": PARQUET_DATA_PAGE_VERSION.encode("ascii"),
    b"engine.parquet.compression": PARQUET_COMPRESSION.encode("ascii"),
    b"engine.parquet.compression_level": str(PARQUET_COMPRESSION_LEVEL).encode("ascii"),
    b"engine.parquet.max_row_group_rows": str(PARQUET_MAX_ROW_GROUP_ROWS).encode("ascii"),
    b"engine.parquet.max_part_rows": str(PARQUET_MAX_PART_ROWS).encode("ascii"),
}

_MODEL_ID = re.compile(r"^model-sha256-[0-9a-f]{64}$", re.ASCII)
_FITTED_MODEL_ID = re.compile(r"^fitted-model-sha256-[0-9a-f]{64}$", re.ASCII)
_SHA256_ID = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_PART_NAME = re.compile(r"^part-([0-9]{5})\.parquet$", re.ASCII)
_NORMAL_MC_SCENARIO_ID = re.compile(r"^rep-([0-9]{4})/scenario-([0-9]{8})$", re.ASCII)

_INTERNED_TABLE_FIELDS: Final = frozenset(
    {
        "aggregation_dimension",
        "amount_unit",
        "attempt_id",
        "calculation_id",
        "cluster_algorithm_id",
        "component_id",
        "contribution_algorithm_id",
        "contribution_method",
        "currency",
        "evaluation_algorithm_id",
        "evaluation_method",
        "fit_algorithm_id",
        "fitted_model_id",
        "group_id",
        "horizon",
        "model_id",
        "model_semantic_version",
        "market_snapshot_id",
        "member_id",
        "portfolio_snapshot_id",
        "recursion_policy_id",
        "risk_measure",
        "risk_factor_id",
        "return_snapshot_id",
        "scenario_origin_kind",
        "scenario_set_id",
        "source_return_id",
        "source_row_id",
        "source_value_kind",
        "tail_set_id",
        "valuation_origin_id",
        "valued_scenario_set_id",
    }
)

_FAMILY_SPEC: Final[dict[str, tuple[str, str, str, str]]] = {
    # family: slug, fitted-state kind, fit algorithm, semantic version
    "DELTA_NORMAL": (
        "delta-normal",
        "DELTA_NORMAL",
        "DELTA_NORMAL_COVARIANCE_FIT_V1",
        "1.0.0",
    ),
    "HISTORICAL_SIMULATION": (
        "historical-simulation",
        "HISTORICAL_MULTI_HORIZON",
        "HISTORICAL_MULTI_HORIZON_WINDOW_FIT_V2",
        "2.0.0",
    ),
    "FILTERED_HISTORICAL_SIMULATION": (
        "filtered-historical-simulation",
        "FILTERED_HISTORICAL",
        "FILTERED_HISTORICAL_GJR_GARCH_FIT_V2",
        "2.0.0",
    ),
    "STUDENT_T": (
        "student-t",
        "STUDENT_T",
        "COVARIANCE_MATCHED_STUDENT_T_FIT_V1",
        "2.0.0",
    ),
}

_METHOD_SPEC: Final[dict[str, tuple[str, str, int, str, str]]] = {
    # method: family, horizon, sessions, diagnostics kind, evaluation algorithm
    "ANALYTICAL": (
        "DELTA_NORMAL",
        "ONE_US_SESSION",
        1,
        "ANALYTICAL_DELTA_NORMAL_V1",
        "ANALYTICAL_DELTA_NORMAL_V1",
    ),
    "NORMAL_MONTE_CARLO_VALIDATION": (
        "DELTA_NORMAL",
        "ONE_US_SESSION",
        1,
        "NORMAL_MONTE_CARLO_VALIDATION_V1",
        "NORMAL_MONTE_CARLO_VALIDATION_V1",
    ),
    "EMPIRICAL_HISTORICAL": (
        "HISTORICAL_SIMULATION",
        "ONE_US_SESSION",
        1,
        "EMPIRICAL_HISTORICAL_V1",
        "EMPIRICAL_HISTORICAL_ENUMERATION_V1",
    ),
    "DIRECT_HISTORICAL_10D_CONTROL": (
        "HISTORICAL_SIMULATION",
        "TEN_US_SESSIONS",
        10,
        "DIRECT_HISTORICAL_10D_CONTROL_V1",
        "DIRECT_HISTORICAL_10D_ENUMERATION_V1",
    ),
    "DETERMINISTIC_FILTERED_HISTORICAL_1D": (
        "FILTERED_HISTORICAL_SIMULATION",
        "ONE_US_SESSION",
        1,
        "DETERMINISTIC_FILTERED_HISTORICAL_V1",
        "DETERMINISTIC_FILTERED_HISTORICAL_ENUMERATION_1D_V1",
    ),
    "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D": (
        "FILTERED_HISTORICAL_SIMULATION",
        "TEN_US_SESSIONS",
        10,
        "DETERMINISTIC_FILTERED_HISTORICAL_V1",
        "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_ENUMERATION_10D_V1",
    ),
    "ANALYTICAL_DELTA_T": (
        "STUDENT_T",
        "ONE_US_SESSION",
        1,
        "ANALYTICAL_DELTA_T_V1",
        "ANALYTICAL_DELTA_T_V1",
    ),
}

_FULL_EVALUATION_MATRIX: Final = frozenset(
    (method, spec[1]) for method, spec in _METHOD_SPEC.items()
)

_CONFIGURATION_BASE: Final[dict[str, dict[str, object]]] = {
    "DELTA_NORMAL": {
        "configuration_schema_version": "1.0",
        "covariance_policy_id": "LEDOIT_WOLF_SCALED_IDENTITY_V1",
        "matrix_health_policy_id": "COVARIANCE_HEALTH_V1",
    },
    "HISTORICAL_SIMULATION": {
        "configuration_schema_version": "2.0",
        "historical_return_policy_id": "UNCHANGED_ALIGNED_LOG_RETURN_ROWS_V1",
        "one_session_weight_policy_id": "EQUAL_OBSERVED_DATE_WEIGHT_V1",
        "tail_source_policy_id": "CONTIGUOUS_SOURCE_INTERVAL_TAIL_CONCENTRATION_V1",
        "ten_session_block_policy_id": "LATEST_1250_CONSECUTIVE_10_SESSION_BLOCKS_V1",
        "ten_session_weight_policy_id": "EQUAL_ENUMERATED_SCENARIO_WEIGHT_V1",
    },
    "FILTERED_HISTORICAL_SIMULATION": {
        "conditional_volatility_policy_id": "ZERO_MEAN_GJR_GARCH_GAUSSIAN_QMLE_V1",
        "configuration_schema_version": "2.0",
        "diagnostics_policy_id": "VOLATILITY_RESIDUAL_DIAGNOSTICS_V1",
        "fallback_policy_id": "SYMMETRIC_GARCH_ONLY_AFTER_GJR_FAILURE_V1",
        "initialization_policy_id": "GARCH_INITIAL_OMEGA_FLOOR_V1",
        "likelihood_algorithm_id": "GAUSSIAN_QMLE_ZERO_MEAN_AVERAGE_NLL_V1",
        "optimizer_policy_id": "SCIPY_SLSQP_CONSTRAINED_MULTISTART_V1",
        "parameter_constraint_policy_id": ("GJR_GARCH_NONNEGATIVE_STATIONARITY_CONSTRAINTS_V1"),
        "presample_variance_policy_id": "UNBIASED_SAMPLE_VARIANCE_PRESAMPLE_V1",
        "residual_normalization_policy_id": "CENTERED_UNIT_SAMPLE_VARIANCE_RESIDUALS_V1",
        "tail_source_policy_id": "CONTIGUOUS_SOURCE_INTERVAL_TAIL_CONCENTRATION_V1",
        "ten_session_block_policy_id": "LATEST_1250_CONSECUTIVE_10_SESSION_BLOCKS_V1",
        "ten_session_recursion_policy_id": "GJR_GARCH_RECURSIVE_VARIANCE_10D_V1",
        "weight_policy_id": "EQUAL_ENUMERATED_SCENARIO_WEIGHT_V1",
    },
    "STUDENT_T": {
        "configuration_schema_version": "2.0",
        "covariance_policy_id": "LEDOIT_WOLF_SCALED_IDENTITY_V1",
        "degrees_of_freedom_lower_bound": 2.05,
        "degrees_of_freedom_upper_bound": 200.0,
        "likelihood_policy_id": "COVARIANCE_MATCHED_STUDENT_T_AVERAGE_NLL_V1",
        "matrix_health_policy_id": "COVARIANCE_HEALTH_V1",
        "optimizer_policy_id": "SCIPY_BOUNDED_SCALAR_NU_OPTIMIZER_V1",
        "uncertainty_policy_id": "STUDENT_T_PROFILE_LIKELIHOOD_LR95_V1",
    },
}


def _descriptor_capabilities(family: str) -> list[dict[str, object]]:
    rows: dict[str, list[tuple[str, str, str | None]]] = {
        "DELTA_NORMAL": [
            ("ANALYTICAL", "ANALYTICAL_RISK", None),
            ("NORMAL_MONTE_CARLO_VALIDATION", "SCENARIO", None),
        ],
        "HISTORICAL_SIMULATION": [
            ("EMPIRICAL_HISTORICAL", "SCENARIO", "ONE_US_SESSION"),
            ("DIRECT_HISTORICAL_10D_CONTROL", "SCENARIO", "TEN_US_SESSIONS"),
        ],
        "FILTERED_HISTORICAL_SIMULATION": [
            ("DETERMINISTIC_FILTERED_HISTORICAL_1D", "SCENARIO", "ONE_US_SESSION"),
            (
                "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
                "SCENARIO",
                "TEN_US_SESSIONS",
            ),
        ],
        "STUDENT_T": [("ANALYTICAL_DELTA_T", "ANALYTICAL_RISK", "ONE_US_SESSION")],
    }
    output: list[dict[str, object]] = []
    for method, output_kind, horizon in rows[family]:
        payload: dict[str, object] = {
            "evaluation_algorithm_id": _METHOD_SPEC[method][4],
            "evaluation_method": method,
            "output_discriminant": output_kind,
        }
        if horizon is not None:
            payload["horizon"] = horizon
        output.append(payload)
    return output


_JSONScalar: TypeAlias = None | bool | int | float | str
_FrozenValue: TypeAlias = _JSONScalar | date | tuple["_FrozenValue", ...]


class AdvancedRiskArtifactError(ValueError):
    """Stable generation-2 persistence validation failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> AdvancedRiskArtifactError:
    return AdvancedRiskArtifactError(FailureCode(code), field=field)


def _schema_root() -> Path:
    packaged = Path(__file__).resolve().parents[1] / "schemas"
    if packaged.is_dir():
        return packaged
    source = Path(__file__).resolve().parents[3] / "schemas"
    if source.is_dir():
        return source
    raise _error("ADVANCED_ARTIFACT_SCHEMA_SOURCE_MISSING", "schemas")


@cache
def _schema_source(schema_name: str) -> dict[str, Any]:
    if schema_name not in ALL_V2_SCHEMA_NAMES:
        raise _error("ADVANCED_ARTIFACT_SCHEMA_UNKNOWN", schema_name)
    path = _schema_root() / f"{schema_name}.v2.schema.json"
    try:
        value = json.loads(
            path.read_bytes(),
            object_pairs_hook=_reject_duplicate_pairs,
            parse_constant=_reject_nonfinite_constant,
        )
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        raise _error("ADVANCED_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name) from None
    if type(value) is not dict:
        raise _error("ADVANCED_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
    return cast(dict[str, Any], value)


def _reject_duplicate_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _reject_nonfinite_constant(value: str) -> None:
    raise ValueError(value)


def _json_document(value: object, *, schema_name: str) -> bytes:
    if type(value) is bytes:
        content = value
    elif isinstance(value, Mapping):
        try:
            content = canonical_json_bytes(value)
        except ValueError:
            raise _error("ADVANCED_ARTIFACT_JSON_INVALID", schema_name) from None
    else:
        raise _error("ADVANCED_ARTIFACT_JSON_INVALID", schema_name)
    payload = _decode_json_document(content, schema_name=schema_name)
    _validate_json_schema(payload, _compatible_json_schema_source(schema_name), field=schema_name)
    return content


def _decode_json_document(content: bytes, *, schema_name: str) -> dict[str, Any]:
    try:
        payload = json.loads(
            content,
            object_pairs_hook=_reject_duplicate_pairs,
            parse_constant=_reject_nonfinite_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        raise _error("ADVANCED_ARTIFACT_JSON_INVALID", schema_name) from None
    if type(payload) is not dict:
        raise _error("ADVANCED_ARTIFACT_JSON_INVALID", schema_name)
    try:
        canonical = canonical_json_bytes(payload)
    except ValueError:
        raise _error("ADVANCED_ARTIFACT_JSON_INVALID", schema_name) from None
    if canonical != content:
        raise _error("ADVANCED_ARTIFACT_JSON_NONCANONICAL", schema_name)
    return cast(dict[str, Any], payload)


class _SchemaMismatch(Exception):
    pass


def _schema_type_matches(value: object, expected: str) -> bool:
    if expected == "null":
        return value is None
    if expected == "boolean":
        return type(value) is bool
    if expected == "integer":
        return type(value) is int
    if expected == "number":
        return type(value) in {int, float} and math.isfinite(float(cast(int | float, value)))
    if expected == "string":
        return type(value) is str
    if expected == "array":
        return type(value) is list
    if expected == "object":
        return type(value) is dict
    return False


def _schema_equal(left: object, right: object) -> bool:
    if type(left) in {int, float} and type(right) in {int, float}:
        return float(cast(int | float, left)) == float(cast(int | float, right))
    return type(left) is type(right) and left == right


def _try_schema(value: object, schema: Mapping[str, Any], root: Mapping[str, Any]) -> bool:
    try:
        _validate_schema_node(value, schema, root)
    except _SchemaMismatch:
        return False
    return True


def _resolve_ref(reference: object, root: Mapping[str, Any]) -> Mapping[str, Any]:
    if type(reference) is not str or not reference.startswith("#/"):
        raise _SchemaMismatch
    current: object = root
    for raw_part in reference[2:].split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if type(current) is not dict or part not in current:
            raise _SchemaMismatch
        current = cast(dict[str, Any], current)[part]
    if type(current) is not dict:
        raise _SchemaMismatch
    return cast(Mapping[str, Any], current)


def _validate_schema_node(
    value: object,
    schema: Mapping[str, Any],
    root: Mapping[str, Any],
) -> None:
    if "$ref" in schema:
        _validate_schema_node(value, _resolve_ref(schema["$ref"], root), root)

    expected_type = schema.get("type")
    if expected_type is not None:
        allowed = expected_type if type(expected_type) is list else [expected_type]
        if any(type(item) is not str for item in allowed) or not any(
            _schema_type_matches(value, item) for item in allowed
        ):
            raise _SchemaMismatch

    if "const" in schema and not _schema_equal(value, schema["const"]):
        raise _SchemaMismatch
    if "enum" in schema:
        enum = schema["enum"]
        if type(enum) is not list or not any(_schema_equal(value, item) for item in enum):
            raise _SchemaMismatch

    if type(value) is str:
        minimum_length = schema.get("minLength")
        if type(minimum_length) is int and len(value) < minimum_length:
            raise _SchemaMismatch
        pattern = schema.get("pattern")
        if type(pattern) is str and re.search(pattern, value, flags=re.ASCII) is None:
            raise _SchemaMismatch
        fmt = schema.get("format")
        if fmt == "date":
            try:
                parsed = date.fromisoformat(value)
            except ValueError:
                raise _SchemaMismatch from None
            if parsed.isoformat() != value:
                raise _SchemaMismatch
        elif fmt == "date-time":
            if (
                re.fullmatch(
                    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z", value
                )
                is None
            ):
                raise _SchemaMismatch
            try:
                parsed_instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                raise _SchemaMismatch from None
            offset = parsed_instant.utcoffset()
            if (
                parsed_instant.tzinfo is None
                or offset is None
                or offset.total_seconds() != 0.0
                or parsed_instant.isoformat(timespec="microseconds").replace("+00:00", "Z") != value
            ):
                raise _SchemaMismatch

    if type(value) in {int, float} and type(value) is not bool:
        number = float(cast(int | float, value))
        if not math.isfinite(number):
            raise _SchemaMismatch
        minimum = schema.get("minimum")
        maximum = schema.get("maximum")
        exclusive = schema.get("exclusiveMinimum")
        if type(minimum) in {int, float} and number < float(cast(int | float, minimum)):
            raise _SchemaMismatch
        if type(maximum) in {int, float} and number > float(cast(int | float, maximum)):
            raise _SchemaMismatch
        if type(exclusive) in {int, float} and number <= float(cast(int | float, exclusive)):
            raise _SchemaMismatch

    if type(value) is dict:
        typed_value = cast(dict[str, object], value)
        required = schema.get("required", [])
        if type(required) is not list or any(type(item) is not str for item in required):
            raise _SchemaMismatch
        if not set(cast(list[str], required)).issubset(typed_value):
            raise _SchemaMismatch
        properties = schema.get("properties", {})
        if type(properties) is not dict:
            raise _SchemaMismatch
        typed_properties = cast(dict[str, Any], properties)
        if schema.get("additionalProperties") is False and not set(typed_value).issubset(
            typed_properties
        ):
            raise _SchemaMismatch
        for name, child_schema in typed_properties.items():
            if name in typed_value:
                if type(child_schema) is not dict:
                    raise _SchemaMismatch
                _validate_schema_node(typed_value[name], child_schema, root)

    if type(value) is list:
        typed_list = cast(list[object], value)
        minimum_items = schema.get("minItems")
        maximum_items = schema.get("maxItems")
        if type(minimum_items) is int and len(typed_list) < minimum_items:
            raise _SchemaMismatch
        if type(maximum_items) is int and len(typed_list) > maximum_items:
            raise _SchemaMismatch
        if schema.get("uniqueItems") is True:
            try:
                rendered = [canonical_json_bytes(item) for item in typed_list]
            except ValueError:
                raise _SchemaMismatch from None
            if len(set(rendered)) != len(rendered):
                raise _SchemaMismatch
        prefix_items = schema.get("prefixItems", [])
        if type(prefix_items) is not list:
            raise _SchemaMismatch
        for item, child_schema in zip(typed_list, prefix_items, strict=False):
            if type(child_schema) is not dict:
                raise _SchemaMismatch
            _validate_schema_node(item, child_schema, root)
        items = schema.get("items")
        if items is False and len(typed_list) > len(prefix_items):
            raise _SchemaMismatch
        if type(items) is dict:
            start = len(prefix_items) if prefix_items else 0
            for item in typed_list[start:]:
                _validate_schema_node(item, items, root)
        contains = schema.get("contains")
        if type(contains) is dict:
            count = sum(_try_schema(item, contains, root) for item in typed_list)
            minimum_contains = schema.get("minContains", 1)
            maximum_contains = schema.get("maxContains")
            if type(minimum_contains) is not int or count < minimum_contains:
                raise _SchemaMismatch
            if type(maximum_contains) is int and count > maximum_contains:
                raise _SchemaMismatch

    one_of = schema.get("oneOf")
    if one_of is not None and (
        type(one_of) is not list
        or sum(type(item) is dict and _try_schema(value, item, root) for item in one_of) != 1
    ):
        raise _SchemaMismatch
    any_of = schema.get("anyOf")
    if any_of is not None and (
        type(any_of) is not list
        or not any(type(item) is dict and _try_schema(value, item, root) for item in any_of)
    ):
        raise _SchemaMismatch
    negated = schema.get("not")
    if type(negated) is dict and _try_schema(value, negated, root):
        raise _SchemaMismatch
    all_of = schema.get("allOf", [])
    if type(all_of) is not list:
        raise _SchemaMismatch
    for child_schema in all_of:
        if type(child_schema) is not dict:
            raise _SchemaMismatch
        _validate_schema_node(value, child_schema, root)
    condition = schema.get("if")
    if type(condition) is dict:
        branch = schema.get("then") if _try_schema(value, condition, root) else schema.get("else")
        if branch is not None:
            if type(branch) is not dict:
                raise _SchemaMismatch
            _validate_schema_node(value, branch, root)


def _validate_json_schema(value: object, source: Mapping[str, Any], *, field: str) -> None:
    try:
        _validate_schema_node(value, source, source)
    except (_SchemaMismatch, re.error, ValueError, TypeError, OverflowError):
        raise _error("ADVANCED_ARTIFACT_JSON_SCHEMA_MISMATCH", field) from None


def _safe_path(value: object, *, field: str = "path") -> str:
    if type(value) is not str or not value or "\\" in value or "\x00" in value:
        raise _error("ADVANCED_ARTIFACT_PATH_INVALID", field)
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise _error("ADVANCED_ARTIFACT_PATH_INVALID", field)
    if path.as_posix() != value:
        raise _error("ADVANCED_ARTIFACT_PATH_INVALID", field)
    return value


@cache
def _table_contract(
    schema_name: str,
) -> tuple[tuple[tuple[str, str, bool], ...], tuple[str, ...], dict[str, tuple[str, ...]]]:
    if schema_name not in TABLE_SCHEMA_NAMES:
        raise _error("ADVANCED_ARTIFACT_TABLE_SCHEMA_INVALID", schema_name)
    source = _schema_source(schema_name)
    if (
        source.get("schema_name") != schema_name
        or source.get("schema_version") != ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION
        or source.get("format") != "PARQUET"
        or type(source.get("fields")) is not list
        or type(source.get("primary_key")) is not list
    ):
        raise _error("ADVANCED_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
    fields: list[tuple[str, str, bool]] = []
    accepted_types = {
        "UTF8",
        "FLOAT64",
        "INT64",
        "BOOLEAN",
        "DATE32",
        "UTF8_LIST",
        "FLOAT64_LIST",
        "INT64_LIST",
    }
    for raw in cast(list[object], source["fields"]):
        if (
            type(raw) is not list
            or len(raw) != 3
            or type(raw[0]) is not str
            or raw[1] not in accepted_types
            or type(raw[2]) is not bool
        ):
            raise _error("ADVANCED_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
        fields.append((raw[0], cast(str, raw[1]), raw[2]))
    raw_key = cast(list[object], source["primary_key"])
    if any(type(item) is not str for item in raw_key):
        raise _error("ADVANCED_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
    key = tuple(cast(list[str], raw_key))
    names = tuple(item[0] for item in fields)
    if (
        not fields
        or len(set(names)) != len(names)
        or not key
        or len(set(key)) != len(key)
        or any(item not in names for item in key)
    ):
        raise _error("ADVANCED_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
    closed: dict[str, tuple[str, ...]] = {}
    raw_closed = source.get("closed_values")
    if raw_closed is not None:
        if type(raw_closed) is not dict:
            raise _error("ADVANCED_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
        for name, values in cast(dict[str, object], raw_closed).items():
            if (
                name not in names
                or type(values) is not list
                or not values
                or any(type(value) is not str for value in values)
            ):
                raise _error("ADVANCED_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
            closed[name] = tuple(cast(list[str], values))
    return tuple(fields), key, closed


def _freeze_table_value(
    value: object, *, type_name: str, nullable: bool, field: str
) -> _FrozenValue:
    if value is None:
        if not nullable:
            raise _error("ADVANCED_ARTIFACT_ROW_INVALID", field)
        return None
    if type_name == "UTF8":
        if type(value) is not str or not value or "\x00" in value:
            raise _error("ADVANCED_ARTIFACT_ROW_INVALID", field)
        return sys.intern(value) if field in _INTERNED_TABLE_FIELDS else value
    if type_name == "FLOAT64":
        if type(value) is not float or not math.isfinite(value):
            raise _error("ADVANCED_ARTIFACT_ROW_INVALID", field)
        return 0.0 if value == 0.0 else value
    if type_name == "INT64":
        if type(value) is not int or not -(2**63) <= value < 2**63:
            raise _error("ADVANCED_ARTIFACT_ROW_INVALID", field)
        return value
    if type_name == "BOOLEAN":
        if type(value) is not bool:
            raise _error("ADVANCED_ARTIFACT_ROW_INVALID", field)
        return value
    if type_name == "DATE32":
        if type(value) is not date:
            raise _error("ADVANCED_ARTIFACT_ROW_INVALID", field)
        return value
    if not type_name.endswith("_LIST") or type(value) not in {tuple, list}:
        raise _error("ADVANCED_ARTIFACT_ROW_INVALID", field)
    child_type = type_name.removesuffix("_LIST")
    return tuple(
        _freeze_table_value(item, type_name=child_type, nullable=False, field=field)
        for item in cast(Sequence[object], value)
    )


def _checked_table_row_values(
    schema_name: str,
    raw_values: Sequence[object],
) -> tuple[_FrozenValue, ...]:
    fields, _, closed = _table_contract(schema_name)
    if len(raw_values) != len(fields):
        raise _error("ADVANCED_ARTIFACT_ROW_SCHEMA_MISMATCH", schema_name)
    frozen: list[_FrozenValue] = []
    for (name, type_name, nullable), raw_value in zip(fields, raw_values, strict=True):
        checked = _freeze_table_value(
            raw_value,
            type_name=type_name,
            nullable=nullable,
            field=name,
        )
        accepted = closed.get(name)
        if accepted is not None:
            if type_name.endswith("_LIST"):
                if (
                    type(checked) is not tuple
                    or not checked
                    or len(set(checked)) != len(checked)
                    or any(item not in accepted for item in checked)
                ):
                    raise _error("ADVANCED_ARTIFACT_ROW_ENUM_INVALID", name)
                if name == "point_kinds":
                    order = {token: index for index, token in enumerate(accepted)}
                    checked_tokens = cast(tuple[str, ...], checked)
                    if checked_tokens != tuple(sorted(checked_tokens, key=order.__getitem__)):
                        raise _error("ADVANCED_ARTIFACT_ROW_ORDER_INVALID", name)
            elif checked not in accepted:
                raise _error("ADVANCED_ARTIFACT_ROW_ENUM_INVALID", name)
        frozen.append(checked)
    return tuple(frozen)


@dataclass(frozen=True, slots=True, init=False)
class AdvancedTableRow:
    """One immutable row stored in exact schema field order."""

    schema_name: str
    values: tuple[_FrozenValue, ...]

    def __init__(self, schema_name: object, value: object) -> None:
        if type(schema_name) is not str or not isinstance(value, Mapping):
            raise _error("ADVANCED_ARTIFACT_ROW_INVALID", "row")
        fields, _, _ = _table_contract(schema_name)
        raw = cast(Mapping[object, object], value)
        names = tuple(name for name, _, _ in fields)
        if set(raw) != set(names) or any(type(name) is not str for name in raw):
            raise _error("ADVANCED_ARTIFACT_ROW_SCHEMA_MISMATCH", schema_name)
        object.__setattr__(self, "schema_name", schema_name)
        object.__setattr__(
            self,
            "values",
            _checked_table_row_values(schema_name, tuple(raw[name] for name in names)),
        )

    @classmethod
    def _from_positional(
        cls,
        schema_name: str,
        values: Sequence[object],
    ) -> AdvancedTableRow:
        row = object.__new__(cls)
        object.__setattr__(row, "schema_name", schema_name)
        object.__setattr__(row, "values", _checked_table_row_values(schema_name, values))
        return row

    @classmethod
    def _from_canonical_positional(
        cls,
        schema_name: str,
        values: Sequence[object],
    ) -> AdvancedTableRow:
        """Rehydrate one already-validated canonical Parquet row."""

        fields, _, _ = _table_contract(schema_name)
        row = object.__new__(cls)
        object.__setattr__(row, "schema_name", schema_name)
        object.__setattr__(
            row,
            "values",
            tuple(
                _canonical_decoded_value(value, type_name=type_name, field=name)
                for (name, type_name, _nullable), value in zip(fields, values, strict=True)
            ),
        )
        return row

    @classmethod
    def _from_checked_positional(
        cls,
        schema_name: str,
        values: tuple[_FrozenValue, ...],
    ) -> AdvancedTableRow:
        """Rehydrate one row whose decoded values already passed the row contract."""

        row = object.__new__(cls)
        object.__setattr__(row, "schema_name", schema_name)
        object.__setattr__(row, "values", values)
        return row

    def as_mapping(self) -> dict[str, object]:
        fields, _, _ = _table_contract(self.schema_name)
        return {name: value for (name, _, _), value in zip(fields, self.values, strict=True)}

    def __getitem__(self, name: str) -> object:
        try:
            return self.values[_field_indices(self.schema_name)[name]]
        except KeyError:
            raise KeyError(name) from None


@dataclass(frozen=True, slots=True, init=False)
class AdvancedTable:
    """An immutable precomputed v2 logical table."""

    schema_name: str
    rows: Sequence[AdvancedTableRow]

    def __init__(self, schema_name: object, rows: object) -> None:
        if type(schema_name) is not str or schema_name not in TABLE_SCHEMA_NAMES:
            raise _error("ADVANCED_ARTIFACT_TABLE_SCHEMA_INVALID", "schema_name")
        if isinstance(rows, (str, bytes, bytearray, Mapping)):
            raise _error("ADVANCED_ARTIFACT_TABLE_ROWS_INVALID", schema_name)
        try:
            iterator = iter(cast(Any, rows))
        except TypeError:
            raise _error("ADVANCED_ARTIFACT_TABLE_ROWS_INVALID", schema_name) from None
        object.__setattr__(self, "schema_name", schema_name)
        object.__setattr__(self, "rows", _canonical_parquet_rows(schema_name, iterator))

    @classmethod
    def _from_canonical_rows(
        cls,
        schema_name: str,
        rows: _CanonicalParquetRowSequence,
    ) -> AdvancedTable:
        table = object.__new__(cls)
        object.__setattr__(table, "schema_name", schema_name)
        object.__setattr__(table, "rows", rows)
        return table


def build_advanced_table(schema_name: object, rows: object) -> AdvancedTable:
    """Copy and validate precomputed rows into one immutable logical table."""

    return AdvancedTable(schema_name, rows)


def _checked_tables(
    value: object, *, accepted: tuple[str, ...], field: str
) -> tuple[AdvancedTable, ...]:
    if type(value) is not tuple or any(type(table) is not AdvancedTable for table in value):
        raise _error("ADVANCED_ARTIFACT_TABLES_INVALID", field)
    tables = cast(tuple[AdvancedTable, ...], value)
    names = tuple(table.schema_name for table in tables)
    if len(set(names)) != len(names) or any(name not in accepted for name in names):
        raise _error("ADVANCED_ARTIFACT_TABLES_INVALID", field)
    return tuple(sorted(tables, key=lambda table: table.schema_name))


@dataclass(frozen=True, slots=True, init=False)
class AdvancedFitArtifact:
    """One canonical fitted-model.v2 document plus its applicable fit tables."""

    fitted_model_json: bytes
    tables: tuple[AdvancedTable, ...]

    def __init__(self, fitted_model: object, tables: object = ()) -> None:
        object.__setattr__(
            self,
            "fitted_model_json",
            _json_document(fitted_model, schema_name=FITTED_MODEL_SCHEMA_NAME),
        )
        object.__setattr__(
            self,
            "tables",
            _checked_tables(tables, accepted=FIT_TABLE_SCHEMA_NAMES, field="fit_tables"),
        )

    def payload(self) -> dict[str, Any]:
        return _decode_json_document(self.fitted_model_json, schema_name=FITTED_MODEL_SCHEMA_NAME)


@dataclass(frozen=True, slots=True, init=False)
class AdvancedEvaluationArtifact:
    """One canonical result/diagnostics pair plus applicable evaluation tables."""

    model_result_json: bytes
    diagnostics_json: bytes
    tables: tuple[AdvancedTable, ...]

    def __init__(
        self,
        model_result: object,
        diagnostics: object,
        tables: object = (),
    ) -> None:
        object.__setattr__(
            self,
            "model_result_json",
            _json_document(model_result, schema_name=MODEL_RESULT_SCHEMA_NAME),
        )
        object.__setattr__(
            self,
            "diagnostics_json",
            _json_document(diagnostics, schema_name=DIAGNOSTICS_SCHEMA_NAME),
        )
        object.__setattr__(
            self,
            "tables",
            _checked_tables(
                tables,
                accepted=EVALUATION_TABLE_SCHEMA_NAMES,
                field="evaluation_tables",
            ),
        )

    def model_result_payload(self) -> dict[str, Any]:
        return _decode_json_document(self.model_result_json, schema_name=MODEL_RESULT_SCHEMA_NAME)

    def diagnostics_payload(self) -> dict[str, Any]:
        return _decode_json_document(self.diagnostics_json, schema_name=DIAGNOSTICS_SCHEMA_NAME)


@dataclass(frozen=True, slots=True)
class ValidatedAdvancedRiskArtifactPackage:
    """One unchanged seal plus decoded immutable generation-2 artifacts."""

    package: SealedPackage
    fits: tuple[AdvancedFitArtifact, ...]
    evaluations: tuple[AdvancedEvaluationArtifact, ...]


def _model_base(slug: str, model_id: str) -> str:
    return f"models/{slug}/{model_id}"


def _fit_base(slug: str, model_id: str, fitted_model_id: str) -> str:
    return f"{_model_base(slug, model_id)}/fits/{fitted_model_id}"


def _evaluation_base(slug: str, model_id: str, method: str) -> str:
    return f"{_model_base(slug, model_id)}/evaluations/{method}"


def _table_directory(base: str, schema_name: str) -> str:
    return f"{base}/tables/{schema_name}.v2"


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
    fields, primary_key, _ = _table_contract(schema_name)
    metadata = {
        b"engine.schema_name": schema_name.encode("utf-8"),
        b"engine.schema_version": _artifact_schema_version(schema_name).encode("ascii"),
        b"calculation_id": calculation_id.encode("utf-8"),
        b"attempt_id": attempt_id.encode("utf-8"),
        b"engine.primary_key_fields": canonical_json_bytes(list(primary_key)),
        **_PARQUET_POLICY_METADATA,
    }
    return pa.schema(
        [
            pa.field(name, _arrow_type(type_name), nullable=nullable)
            for name, type_name, nullable in fields
        ],
        metadata=metadata,
    )


@cache
def _primary_key_indices(schema_name: str) -> tuple[int, ...]:
    fields, primary_key, _ = _table_contract(schema_name)
    positions = {name: index for index, (name, _, _) in enumerate(fields)}
    return tuple(positions[name] for name in primary_key)


@cache
def _field_indices(schema_name: str) -> dict[str, int]:
    fields, _, _ = _table_contract(schema_name)
    return {name: index for index, (name, _, _) in enumerate(fields)}


def _row_primary_key(row: AdvancedTableRow, schema_name: str) -> tuple[object, ...]:
    return tuple(row.values[index] for index in _primary_key_indices(schema_name))


def _canonical_decoded_value(value: object, *, type_name: str, field: str) -> _FrozenValue:
    """Restore the immutable public row value from validated Parquet storage."""

    if value is None:
        return None
    if type_name == "UTF8":
        checked = cast(str, value)
        return sys.intern(checked) if field in _INTERNED_TABLE_FIELDS else checked
    if type_name == "FLOAT64":
        checked_float = cast(float, value)
        return 0.0 if checked_float == 0.0 else checked_float
    if type_name == "INT64":
        return cast(int, value)
    if type_name == "BOOLEAN":
        return cast(bool, value)
    if type_name == "DATE32":
        return cast(date, value)
    child_type = type_name.removesuffix("_LIST")
    return tuple(
        _canonical_decoded_value(item, type_name=child_type, field=field)
        for item in cast(Sequence[object], value)
    )


@dataclass(frozen=True, slots=True, eq=False)
class _CanonicalParquetRowSequence(Sequence[AdvancedTableRow]):
    """Immutable lazy logical rows backed only by canonical Parquet part bytes."""

    schema_name: str
    schema_version: str
    calculation_id: str
    attempt_id: str
    parts: tuple[bytes, ...]
    part_row_counts: tuple[int, ...]
    row_group_counts: tuple[tuple[int, ...], ...]
    _part_ends: tuple[int, ...]
    _row_group_ends: tuple[tuple[int, ...], ...]
    _deferred_row_validation: bool

    @classmethod
    def create(
        cls,
        *,
        schema_name: str,
        calculation_id: str,
        attempt_id: str,
        parts: tuple[bytes, ...],
        part_row_counts: tuple[int, ...],
        row_group_counts: tuple[tuple[int, ...], ...],
        deferred_row_validation: bool = False,
    ) -> _CanonicalParquetRowSequence:
        part_total = 0
        part_ends: list[int] = []
        group_ends: list[tuple[int, ...]] = []
        for part_count, groups in zip(part_row_counts, row_group_counts, strict=True):
            part_total += part_count
            part_ends.append(part_total)
            group_total = 0
            current_group_ends: list[int] = []
            for group_count in groups:
                group_total += group_count
                current_group_ends.append(group_total)
            if group_total != part_count:
                raise _error("ADVANCED_ARTIFACT_PARQUET_INVALID", schema_name)
            group_ends.append(tuple(current_group_ends))
        if (
            not parts
            or len(parts) != len(part_row_counts)
            or len(parts) != len(row_group_counts)
            or any(count <= 0 for count in part_row_counts)
            or part_total <= 0
        ):
            raise _error("ADVANCED_ARTIFACT_PARQUET_INVALID", schema_name)
        return cls(
            schema_name=schema_name,
            schema_version=_artifact_schema_version(schema_name),
            calculation_id=calculation_id,
            attempt_id=attempt_id,
            parts=parts,
            part_row_counts=part_row_counts,
            row_group_counts=row_group_counts,
            _part_ends=tuple(part_ends),
            _row_group_ends=tuple(group_ends),
            _deferred_row_validation=deferred_row_validation,
        )

    def __len__(self) -> int:
        return self._part_ends[-1]

    def _iter_batches(self) -> Iterator[pa.RecordBatch]:
        """Stream every physical row once without materializing Python row objects."""

        token = _COMPATIBLE_SCHEMA_VERSIONS.set({self.schema_name: self.schema_version})
        try:
            expected_schema = _arrow_schema(
                self.schema_name,
                calculation_id=self.calculation_id,
                attempt_id=self.attempt_id,
            )
            for content, expected_count in zip(
                self.parts,
                self.part_row_counts,
                strict=True,
            ):
                parquet = pq.ParquetFile(pa.BufferReader(content))
                decoded_count = 0
                for batch in parquet.iter_batches(
                    batch_size=PARQUET_MAX_ROW_GROUP_ROWS,
                    use_threads=False,
                ):
                    if batch.schema != expected_schema:
                        raise ValueError
                    decoded_count += batch.num_rows
                    yield batch
                if decoded_count != expected_count:
                    raise ValueError
        except AdvancedRiskArtifactError:
            raise
        except (pa.ArrowException, OSError, TypeError, ValueError, OverflowError):
            raise _error("ADVANCED_ARTIFACT_PARQUET_INVALID", self.schema_name) from None
        finally:
            _COMPATIBLE_SCHEMA_VERSIONS.reset(token)

    def __iter__(self) -> Iterator[AdvancedTableRow]:
        previous_key: tuple[object, ...] | None = None
        key_indices = _primary_key_indices(self.schema_name)
        try:
            for batch in self._iter_batches():
                columns = [column.to_pylist() for column in batch.columns]
                for row_index in range(batch.num_rows):
                    raw_values = tuple(column[row_index] for column in columns)
                    if self._deferred_row_validation:
                        values = _checked_table_row_values(self.schema_name, raw_values)
                        key = tuple(values[index] for index in key_indices)
                        if previous_key is not None and key <= previous_key:
                            code = (
                                "ADVANCED_ARTIFACT_PRIMARY_KEY_DUPLICATE"
                                if key == previous_key
                                else "ADVANCED_ARTIFACT_ROW_ORDER_INVALID"
                            )
                            raise _error(code, self.schema_name)
                        previous_key = key
                        row = AdvancedTableRow._from_checked_positional(
                            self.schema_name,
                            values,
                        )
                    else:
                        row = AdvancedTableRow._from_canonical_positional(
                            self.schema_name,
                            raw_values,
                        )
                    yield row
        except AdvancedRiskArtifactError:
            raise
        except (pa.ArrowException, OSError, TypeError, ValueError, OverflowError):
            raise _error("ADVANCED_ARTIFACT_PARQUET_INVALID", self.schema_name) from None

    @overload
    def __getitem__(self, index: int) -> AdvancedTableRow: ...

    @overload
    def __getitem__(self, index: slice) -> tuple[AdvancedTableRow, ...]: ...

    def __getitem__(
        self,
        index: int | slice,
    ) -> AdvancedTableRow | tuple[AdvancedTableRow, ...]:
        if isinstance(index, slice):
            return tuple(self[row_index] for row_index in range(*index.indices(len(self))))
        normalized = index + len(self) if index < 0 else index
        if normalized < 0 or normalized >= len(self):
            raise IndexError("AdvancedTable row index out of range")
        part_index = bisect_right(self._part_ends, normalized)
        part_start = 0 if part_index == 0 else self._part_ends[part_index - 1]
        part_row_index = normalized - part_start
        group_ends = self._row_group_ends[part_index]
        group_index = bisect_right(group_ends, part_row_index)
        group_start = 0 if group_index == 0 else group_ends[group_index - 1]
        row_group_index = part_row_index - group_start
        parquet = pq.ParquetFile(pa.BufferReader(self.parts[part_index]))
        table = parquet.read_row_group(group_index, use_threads=False)
        return AdvancedTableRow._from_canonical_positional(
            self.schema_name,
            tuple(column[row_group_index].as_py() for column in table.columns),
        )

    def __eq__(self, other: object) -> bool:
        if type(other) is _CanonicalParquetRowSequence:
            if self.schema_name != other.schema_name:
                return False
            if self.parts == other.parts:
                return True
        if not isinstance(other, Sequence) or isinstance(other, (str, bytes, bytearray)):
            return False
        return len(self) == len(other) and all(
            left == right for left, right in zip(self, other, strict=True)
        )

    def __hash__(self) -> int:
        return hash(tuple(self))


def _write_canonical_batch(
    writer: Any,
    schema: pa.Schema,
    columns: Sequence[Sequence[object]],
) -> int:
    row_count = len(columns[0])
    arrays = [
        pa.array(column, type=field.type) for column, field in zip(columns, schema, strict=True)
    ]
    writer.write_batch(
        pa.RecordBatch.from_arrays(arrays, schema=schema),
        row_group_size=PARQUET_MAX_ROW_GROUP_ROWS,
    )
    return row_count


def _canonical_parquet_rows(
    schema_name: str,
    iterator: Iterator[object],
) -> _CanonicalParquetRowSequence:
    fields, _, _ = _table_contract(schema_name)
    field_count = len(fields)
    indices = _field_indices(schema_name)
    key_indices = _primary_key_indices(schema_name)
    parts: list[bytes] = []
    part_row_counts: list[int] = []
    part_group_counts: list[tuple[int, ...]] = []
    previous_key: tuple[object, ...] | None = None
    calculation_id: str | None = None
    attempt_id: str | None = None
    schema: pa.Schema | None = None
    sink: pa.BufferOutputStream | None = None
    writer: Any = None
    batch_columns: list[list[object]] = []
    group_counts: list[int] = []
    part_rows = 0
    total_rows = 0

    def open_part() -> None:
        nonlocal sink, writer, batch_columns, group_counts, part_rows
        assert schema is not None
        sink = pa.BufferOutputStream()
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
        batch_columns = [[] for _ in range(field_count)]
        group_counts = []
        part_rows = 0

    def flush_batch() -> None:
        nonlocal batch_columns
        if not batch_columns or not batch_columns[0]:
            return
        assert schema is not None and writer is not None
        group_counts.append(_write_canonical_batch(writer, schema, batch_columns))
        batch_columns = [[] for _ in range(field_count)]

    def finish_part() -> None:
        nonlocal sink, writer, batch_columns, group_counts, part_rows
        assert sink is not None and writer is not None and part_rows > 0
        flush_batch()
        writer.close()
        parts.append(sink.getvalue().to_pybytes())
        part_row_counts.append(part_rows)
        part_group_counts.append(tuple(group_counts))
        sink = None
        writer = None
        batch_columns = []
        group_counts = []
        part_rows = 0

    try:
        for raw_row in iterator:
            row = (
                raw_row
                if type(raw_row) is AdvancedTableRow
                else AdvancedTableRow(schema_name, raw_row)
            )
            if row.schema_name != schema_name:
                raise _error("ADVANCED_ARTIFACT_ROW_SCHEMA_MISMATCH", schema_name)
            key = tuple(row.values[index] for index in key_indices)
            if previous_key is not None and key <= previous_key:
                code = (
                    "ADVANCED_ARTIFACT_PRIMARY_KEY_DUPLICATE"
                    if key == previous_key
                    else "ADVANCED_ARTIFACT_ROW_ORDER_INVALID"
                )
                raise _error(code, schema_name)
            previous_key = key
            if schema is None:
                calculation_id = cast(str, row.values[indices["calculation_id"]])
                attempt_id = cast(str, row.values[indices["attempt_id"]])
                schema = _arrow_schema(
                    schema_name,
                    calculation_id=calculation_id,
                    attempt_id=attempt_id,
                )
            if writer is None:
                open_part()
            for column, value in zip(batch_columns, row.values, strict=True):
                column.append(value)
            part_rows += 1
            total_rows += 1
            if len(batch_columns[0]) == PARQUET_MAX_ROW_GROUP_ROWS:
                flush_batch()
            if part_rows == PARQUET_MAX_PART_ROWS:
                finish_part()
        if total_rows <= 0:
            raise _error("ADVANCED_ARTIFACT_TABLE_EMPTY", schema_name)
        if writer is not None:
            finish_part()
    except AdvancedRiskArtifactError:
        if writer is not None:
            with suppress(pa.ArrowException, OSError):
                writer.close()
        raise
    except (pa.ArrowException, OSError, TypeError, ValueError, OverflowError):
        if writer is not None:
            with suppress(pa.ArrowException, OSError):
                writer.close()
        raise _error("ADVANCED_ARTIFACT_PARQUET_WRITE_FAILED", schema_name) from None
    assert calculation_id is not None and attempt_id is not None
    return _CanonicalParquetRowSequence.create(
        schema_name=schema_name,
        calculation_id=calculation_id,
        attempt_id=attempt_id,
        parts=tuple(parts),
        part_row_counts=tuple(part_row_counts),
        row_group_counts=tuple(part_group_counts),
    )


def _serialize_table(
    table: AdvancedTable,
    *,
    directory: str,
    calculation_id: str,
    attempt_id: str,
) -> dict[str, bytes]:
    if type(table.rows) is not _CanonicalParquetRowSequence:
        raise _error("ADVANCED_ARTIFACT_PARQUET_WRITE_FAILED", table.schema_name)
    rows = table.rows
    if rows.calculation_id != calculation_id or rows.attempt_id != attempt_id:
        raise _error("ADVANCED_ARTIFACT_PARQUET_WRITE_FAILED", table.schema_name)
    return {
        f"{directory}/part-{part_index:05d}.parquet": content
        for part_index, content in enumerate(rows.parts)
    }


def expected_advanced_table_paths(
    *,
    schema_name: object,
    row_count: object,
    registered_model_slug: object,
    model_id: object,
    fitted_model_id: object,
    evaluation_method: object = None,
) -> tuple[str, ...]:
    """Return deterministic physical part paths for a precomputed logical table."""

    if (
        type(schema_name) is not str
        or schema_name not in TABLE_SCHEMA_NAMES
        or type(row_count) is not int
        or row_count <= 0
        or type(registered_model_slug) is not str
        or type(model_id) is not str
        or _MODEL_ID.fullmatch(model_id) is None
        or type(fitted_model_id) is not str
        or _FITTED_MODEL_ID.fullmatch(fitted_model_id) is None
    ):
        raise _error("ADVANCED_ARTIFACT_PATH_INPUT_INVALID", "table_path")
    if schema_name in FIT_TABLE_SCHEMA_NAMES:
        if evaluation_method is not None:
            raise _error("ADVANCED_ARTIFACT_PATH_INPUT_INVALID", "evaluation_method")
        base = _fit_base(registered_model_slug, model_id, fitted_model_id)
    else:
        if type(evaluation_method) is not str or evaluation_method not in _METHOD_SPEC:
            raise _error("ADVANCED_ARTIFACT_PATH_INPUT_INVALID", "evaluation_method")
        base = _evaluation_base(registered_model_slug, model_id, evaluation_method)
    directory = _table_directory(base, schema_name)
    part_count = (row_count + PARQUET_MAX_PART_ROWS - 1) // PARQUET_MAX_PART_ROWS
    return tuple(f"{directory}/part-{index:05d}.parquet" for index in range(part_count))


def _read_table(
    *,
    files: Mapping[str, bytes],
    schema_name: str,
    directory: str,
    calculation_id: str,
    attempt_id: str,
    defer_row_validation: bool = False,
) -> AdvancedTable | None:
    prefix = f"{directory}/"
    paths = sorted(path for path in files if path.startswith(prefix))
    if not paths:
        return None
    expected_names = tuple(f"part-{index:05d}.parquet" for index in range(len(paths)))
    actual_names = tuple(PurePosixPath(path).name for path in paths)
    if actual_names != expected_names or any(
        _PART_NAME.fullmatch(name) is None for name in actual_names
    ):
        raise _error("ADVANCED_ARTIFACT_PARTITION_INVALID", schema_name)
    expected_schema = _arrow_schema(
        schema_name, calculation_id=calculation_id, attempt_id=attempt_id
    )
    parts: list[bytes] = []
    part_row_counts: list[int] = []
    row_group_counts: list[tuple[int, ...]] = []
    previous_key: tuple[object, ...] | None = None
    key_indices = _primary_key_indices(schema_name)
    for path in paths:
        content = files[path]
        try:
            parquet = pq.ParquetFile(pa.BufferReader(content))
            metadata = parquet.metadata
            arrow_schema = parquet.schema_arrow
            if (
                arrow_schema != expected_schema
                or arrow_schema.metadata != expected_schema.metadata
                or metadata.format_version != PARQUET_FORMAT_VERSION
                or metadata.num_rows <= 0
                or metadata.num_rows > PARQUET_MAX_PART_ROWS
            ):
                raise ValueError
            current_group_counts: list[int] = []
            for row_group_index in range(metadata.num_row_groups):
                row_group = metadata.row_group(row_group_index)
                if row_group.num_rows <= 0 or row_group.num_rows > PARQUET_MAX_ROW_GROUP_ROWS:
                    raise ValueError
                current_group_counts.append(row_group.num_rows)
                for column_index in range(row_group.num_columns):
                    column = row_group.column(column_index)
                    if (
                        column.compression != "ZSTD"
                        or column.statistics is None
                        or any("DICTIONARY" in str(item) for item in column.encodings)
                    ):
                        raise ValueError
            if not defer_row_validation:
                decoded_count = 0
                for batch in parquet.iter_batches(
                    batch_size=PARQUET_MAX_ROW_GROUP_ROWS,
                    use_threads=False,
                ):
                    if batch.schema != expected_schema:
                        raise ValueError
                    columns = [column.to_pylist() for column in batch.columns]
                    for row_index in range(batch.num_rows):
                        values = _checked_table_row_values(
                            schema_name,
                            tuple(column[row_index] for column in columns),
                        )
                        key = tuple(values[index] for index in key_indices)
                        if previous_key is not None and key <= previous_key:
                            code = (
                                "ADVANCED_ARTIFACT_PRIMARY_KEY_DUPLICATE"
                                if key == previous_key
                                else "ADVANCED_ARTIFACT_ROW_ORDER_INVALID"
                            )
                            raise _error(code, schema_name)
                        previous_key = key
                        decoded_count += 1
                if decoded_count != metadata.num_rows:
                    raise ValueError
            parts.append(content)
            part_row_counts.append(metadata.num_rows)
            row_group_counts.append(tuple(current_group_counts))
        except AdvancedRiskArtifactError:
            raise
        except (pa.ArrowException, OSError, TypeError, ValueError, OverflowError):
            raise _error("ADVANCED_ARTIFACT_PARQUET_INVALID", schema_name) from None
    rows = _CanonicalParquetRowSequence.create(
        schema_name=schema_name,
        calculation_id=calculation_id,
        attempt_id=attempt_id,
        parts=tuple(parts),
        part_row_counts=tuple(part_row_counts),
        row_group_counts=tuple(row_group_counts),
        deferred_row_validation=defer_row_validation,
    )
    return AdvancedTable._from_canonical_rows(schema_name, rows)


def _content_id(prefix: str, payload: object) -> str:
    return f"{prefix}{sha256(canonical_json_bytes(payload)).hexdigest()}"


def _within_mass_tolerance(left: float, right: float, *, scale: float) -> bool:
    return abs(left - right) <= 128.0 * math.ulp(max(1.0, abs(scale)))


def _within_risk_tolerance(left: float, right: float, *values: float) -> bool:
    scale = max(1.0, abs(left), abs(right), *(abs(value) for value in values))
    return abs(left - right) <= 256.0 * sys.float_info.epsilon * scale


def _all_none(values: Sequence[object]) -> bool:
    return all(value is None for value in values)


def _all_present(values: Sequence[object]) -> bool:
    return all(value is not None for value in values)


def _weighted_var_boundary(
    scenarios: Sequence[AdvancedTableRow | Mapping[str, object]],
    *,
    confidence: float,
) -> tuple[float, float, float, float]:
    """Reproduce the accepted ordered compensated inverse-CDF boundary."""

    ordered = sorted(
        scenarios,
        key=lambda scenario: (cast(float, scenario["loss"]), scenario["scenario_id"]),
    )
    total = 0.0
    compensation = 0.0
    for loss, group in groupby(ordered, key=lambda scenario: cast(float, scenario["loss"])):
        group_rows = tuple(group)
        group_weight = math.fsum(cast(float, row["scenario_weight"]) for row in group_rows)
        mass_before = total + compensation
        combined = total + group_weight
        if abs(total) >= abs(group_weight):
            compensation += (total - combined) + group_weight
        else:
            compensation += (group_weight - combined) + total
        total = combined
        mass_after = total + compensation
        if not math.isfinite(mass_after):
            raise _error("ADVANCED_ARTIFACT_RISK_RECONCILIATION_FAILED", "var_mass")
        if mass_after >= confidence:
            return loss, group_weight, mass_before, mass_after
    raise _error("ADVANCED_ARTIFACT_RISK_RECONCILIATION_FAILED", "var_boundary")


@lru_cache(maxsize=16)
def _absolute_schedule_indices(source_dates: tuple[str, ...]) -> tuple[int, ...]:
    if not source_dates:
        raise _error("ADVANCED_ARTIFACT_SOURCE_LINEAGE_MISMATCH", "source_dates")
    try:
        parsed = tuple(date.fromisoformat(value) for value in source_dates)
        sessions = USEquitiesCalendar().sessions_in_range(
            US_EQUITIES_CALENDAR_SUPPORT_START,
            parsed[-1],
        )
    except ValueError:
        raise _error(
            "ADVANCED_ARTIFACT_SOURCE_LINEAGE_MISMATCH",
            "source_dates",
        ) from None
    ordinals = {row.session_date: index for index, row in enumerate(sessions)}
    output = tuple(ordinals.get(value) for value in parsed)
    if any(value is None for value in output):
        raise _error("ADVANCED_ARTIFACT_SOURCE_LINEAGE_MISMATCH", "source_dates")
    return tuple(cast(int, value) for value in output)


def _table_map(tables: tuple[AdvancedTable, ...]) -> dict[str, AdvancedTable]:
    return {table.schema_name: table for table in tables}


@dataclass(frozen=True, slots=True)
class _ValidatedFhsFitIndex:
    """Compact same-call reuse of one fully reconciled FHS fit-state table."""

    fitted_model_id: str
    ordered_risk_factor_ids: tuple[str, ...]
    source_sessions: tuple[date, ...]
    source_schedule_indices: tuple[int, ...]
    normalized_residual_row_ids: tuple[str, ...]
    normalized_residual_matrix: tuple[tuple[float, ...], ...]


def _lineage_checked_rows(
    table: AdvancedTable,
    expected: Mapping[str, object],
    *,
    code: str,
    fixed_field: str | None = None,
) -> Iterator[AdvancedTableRow]:
    """Validate applicable lineage fields while a table's semantic consumer streams it."""

    indices = _field_indices(table.schema_name)
    expected_lineage = tuple(
        (indices[name], name, value) for name, value in expected.items() if name in indices
    )
    for row in table.rows:
        for index, name, value in expected_lineage:
            if row.values[index] != value:
                raise _error(code, fixed_field or name)
        yield row


def _table_physical_paths(
    tables: tuple[AdvancedTable, ...],
    *,
    base: str,
) -> dict[str, tuple[str, ...]]:
    return {
        table.schema_name: tuple(
            f"{_table_directory(base, table.schema_name)}/part-{index:05d}.parquet"
            for index in range(
                (len(table.rows) + PARQUET_MAX_PART_ROWS - 1) // PARQUET_MAX_PART_ROWS
            )
        )
        for table in tables
    }


def _fitted_model_identity_payload(payload: Mapping[str, Any]) -> dict[str, object]:
    request = cast(dict[str, Any], payload["fit_request_identity"])
    dates = cast(list[str], request["selected_return_dates"])
    return {
        "code_source_id": payload["code_source_id"],
        "fit_algorithm_id": payload["fit_algorithm_id"],
        "fit_as_of": request["forecast_as_of"],
        "fitted_model_identity_schema_version": payload["fitted_model_identity_schema_version"],
        "fitted_state": payload["fitted_state"],
        "forecast_session": request["forecast_session"],
        "model_configuration_id": payload["model_configuration_id"],
        "model_id": payload["model_id"],
        "numerical_execution_profile_id": payload["numerical_execution_profile_id"],
        "ordered_risk_factor_ids": request["ordered_risk_factor_ids"],
        "return_snapshot_id": request["return_snapshot_id"],
        "selected_observation_count": len(dates),
        "selected_return_end_session": dates[-1],
        "selected_return_start_session": dates[0],
        "source_market_snapshot_id": request["source_market_snapshot_id"],
    }


def _validate_descriptor_identity(payload: Mapping[str, Any]) -> None:
    family = cast(str, payload["model_family"])
    slug, _, fit_algorithm, semantic_version = _FAMILY_SPEC[family]
    identity_version = "1.0" if family == "DELTA_NORMAL" else "2.0"
    configuration_version = "1.0" if family == "DELTA_NORMAL" else "2.0"
    diagnostics_version = "1.0" if family == "DELTA_NORMAL" else "2.0"
    configuration = dict(_CONFIGURATION_BASE[family])
    if family == "FILTERED_HISTORICAL_SIMULATION":
        state = cast(dict[str, Any], payload["fitted_state"])
        configuration["symmetric_fallback_enabled"] = state["symmetric_fallback_enabled"]
    configuration_id = _content_id("config-sha256-", configuration)
    identity_payload = {
        "code_source_id": payload["code_source_id"],
        "evaluation_capabilities": _descriptor_capabilities(family),
        "fit_algorithm_id": fit_algorithm,
        "model_configuration_id": configuration_id,
        "model_family": family,
        "model_identity_schema_version": identity_version,
        "model_semantic_version": semantic_version,
        "registered_model_slug": slug,
    }
    if (
        payload["model_configuration_id"] != configuration_id
        or payload["model_id"] != _content_id("model-sha256-", identity_payload)
        or payload["model_definition_id"] != f"ere:{slug}:{semantic_version}"
        or payload["model_identity_schema_version"] != identity_version
        or payload["configuration_schema_version"] != configuration_version
        or payload["diagnostics_schema_version"] != diagnostics_version
        or payload["fitted_model_identity_schema_version"] != "1.0"
    ):
        raise _error("ADVANCED_ARTIFACT_MODEL_IDENTITY_MISMATCH", family)


def _validate_fit_document(
    fit: AdvancedFitArtifact,
    *,
    calculation_id: str,
    attempt_id: str,
    fhs_fit_indices: dict[str, _ValidatedFhsFitIndex],
) -> dict[str, Any]:
    payload = fit.payload()
    family = cast(str, payload["model_family"])
    spec = _FAMILY_SPEC.get(family)
    if spec is None:
        raise _error("ADVANCED_ARTIFACT_MODEL_FAMILY_INVALID", "model_family")
    slug, state_kind, fit_algorithm, semantic_version = spec
    model_id = cast(str, payload["model_id"])
    fitted_id = cast(str, payload["fitted_model_id"])
    request = cast(dict[str, Any], payload["fit_request_identity"])
    state = cast(dict[str, Any], payload["fitted_state"])
    state_carries_return_snapshot = state_kind in {
        "HISTORICAL_MULTI_HORIZON",
        "FILTERED_HISTORICAL",
    }
    if (
        payload["calculation_id"] != calculation_id
        or payload["attempt_id"] != attempt_id
        or _MODEL_ID.fullmatch(model_id) is None
        or _FITTED_MODEL_ID.fullmatch(fitted_id) is None
        or payload["registered_model_slug"] != slug
        or payload["fitted_state_kind"] != state_kind
        or payload["fit_algorithm_id"] != fit_algorithm
        or payload["model_semantic_version"] != semantic_version
        or request["child_calculation_id"] != calculation_id
        or request["code_source_id"] != payload["code_source_id"]
        or request["numerical_execution_profile_id"] != payload["numerical_execution_profile_id"]
        or request["model_configuration_id"] != payload["model_configuration_id"]
        or (
            state_carries_return_snapshot
            and state.get("return_snapshot_id") != request["return_snapshot_id"]
        )
    ):
        raise _error("ADVANCED_ARTIFACT_FIT_LINEAGE_MISMATCH", fitted_id)
    _validate_descriptor_identity(payload)
    dates = cast(list[str], request["selected_return_dates"])
    factors = cast(list[str], request["ordered_risk_factor_ids"])
    source_hashes = cast(list[str], request["source_hashes"])
    finding_codes = cast(list[str], payload["finding_codes"])
    table_paths = cast(list[str], payload["table_paths"])
    if (
        not dates
        or dates != sorted(dates)
        or len(set(dates)) != len(dates)
        or not factors
        or len(set(factors)) != len(factors)
        or source_hashes != sorted(source_hashes)
        or len(set(source_hashes)) != len(source_hashes)
        or finding_codes != sorted(finding_codes)
        or len(set(finding_codes)) != len(finding_codes)
        or table_paths != sorted(table_paths)
        or len(set(table_paths)) != len(table_paths)
    ):
        raise _error("ADVANCED_ARTIFACT_ORDER_INVALID", fitted_id)
    expected_fit_status = "COMPLETED_WITH_WARNINGS" if finding_codes else "COMPLETED"
    if payload["fit_status"] != expected_fit_status:
        raise _error("ADVANCED_ARTIFACT_FIT_STATUS_MISMATCH", fitted_id)
    expected_fitted_id = _content_id(
        "fitted-model-sha256-", _fitted_model_identity_payload(payload)
    )
    if expected_fitted_id != fitted_id:
        raise _error("ADVANCED_ARTIFACT_FITTED_ID_MISMATCH", fitted_id)

    fit_tables = _table_map(fit.tables)
    expected_table_names: set[str]
    if family == "FILTERED_HISTORICAL_SIMULATION":
        expected_table_names = {
            "conditional-volatility-fit",
            "conditional-volatility-state",
        }
    elif family == "STUDENT_T":
        expected_table_names = {"student-t-profile"}
    else:
        expected_table_names = set()
    if set(fit_tables) != expected_table_names:
        raise _error("ADVANCED_ARTIFACT_FIT_TABLE_MISMATCH", fitted_id)
    fit_lineage = {
        "calculation_id": calculation_id,
        "attempt_id": attempt_id,
        "model_id": model_id,
        "fitted_model_id": fitted_id,
        "model_semantic_version": semantic_version,
    }
    base = _fit_base(slug, model_id, fitted_id)
    physical = _table_physical_paths(fit.tables, base=base)
    expected_paths = sorted(path for paths in physical.values() for path in paths)
    if table_paths != expected_paths:
        raise _error("ADVANCED_ARTIFACT_TABLE_PATH_MISMATCH", fitted_id)

    if state_kind in {"HISTORICAL_MULTI_HORIZON", "FILTERED_HISTORICAL"}:
        _absolute_schedule_indices(tuple(dates))
    if state_kind == "DELTA_NORMAL":
        if state.get("observation_count") != len(dates) or state.get("factor_count") != len(
            factors
        ):
            raise _error("ADVANCED_ARTIFACT_FIT_LINEAGE_MISMATCH", "delta_dimensions")
    elif state_kind == "HISTORICAL_MULTI_HORIZON":
        if state.get("ordered_selected_end_session_dates") != dates:
            raise _error("ADVANCED_ARTIFACT_FIT_LINEAGE_MISMATCH", "historical_dates")
    elif state_kind == "FILTERED_HISTORICAL":
        aligned = cast(dict[str, Any], state["aligned_residual_state"])
        factor_states = cast(list[dict[str, Any]], state["ordered_factor_fit_states"])
        if (
            aligned["ordered_source_sessions"] != dates
            or aligned["ordered_risk_factor_ids"] != factors
            or [row["risk_factor_id"] for row in factor_states] != factors
            or state["return_snapshot_id"] != aligned["return_snapshot_id"]
            or tuple(cast(list[int], aligned["ordered_source_schedule_indices"]))
            != _absolute_schedule_indices(tuple(dates))
        ):
            raise _error("ADVANCED_ARTIFACT_FIT_LINEAGE_MISMATCH", "fhs_alignment")
        fhs_fit_indices[fitted_id] = _validate_fhs_fit_tables(
            payload,
            factor_rows=_lineage_checked_rows(
                fit_tables["conditional-volatility-fit"],
                fit_lineage,
                code="ADVANCED_ARTIFACT_FIT_LINEAGE_MISMATCH",
                fixed_field="fit_table",
            ),
            state_row_count=len(fit_tables["conditional-volatility-state"].rows),
            state_rows=_lineage_checked_rows(
                fit_tables["conditional-volatility-state"],
                fit_lineage,
                code="ADVANCED_ARTIFACT_FIT_LINEAGE_MISMATCH",
                fixed_field="fit_table",
            ),
        )
    else:
        estimation = cast(
            dict[str, Any],
            cast(dict[str, Any], state["covariance_estimate"])["estimation"],
        )
        if state.get("ordered_risk_factor_ids") != factors or estimation.get(
            "observation_count"
        ) != len(dates):
            raise _error("ADVANCED_ARTIFACT_FIT_LINEAGE_MISMATCH", "student_t_alignment")
        _validate_student_profile_table(
            payload,
            _lineage_checked_rows(
                fit_tables["student-t-profile"],
                fit_lineage,
                code="ADVANCED_ARTIFACT_FIT_LINEAGE_MISMATCH",
                fixed_field="fit_table",
            ),
        )
    return payload


def _validate_fhs_fit_tables(
    fit_payload: Mapping[str, Any],
    *,
    factor_rows: Iterable[AdvancedTableRow],
    state_row_count: int,
    state_rows: Iterable[AdvancedTableRow],
) -> _ValidatedFhsFitIndex:
    model_id = cast(str, fit_payload["model_id"])
    fitted_id = cast(str, fit_payload["fitted_model_id"])
    state = cast(dict[str, Any], fit_payload["fitted_state"])
    request = cast(dict[str, Any], fit_payload["fit_request_identity"])
    factor_states = cast(list[dict[str, Any]], state["ordered_factor_fit_states"])
    factor_mappings = [row.as_mapping() for row in factor_rows]
    if len(factor_mappings) != len(factor_states):
        raise _error("ADVANCED_ARTIFACT_FIT_TABLE_MISMATCH", "conditional-volatility-fit")
    state_by_factor = {row["risk_factor_id"]: row for row in factor_states}
    direct_fields = {
        "risk_factor_id",
        "selected_specification",
        "conditional_volatility_policy_id",
        "fit_algorithm_id",
        "likelihood_algorithm_id",
        "optimizer_policy_id",
        "diagnostics_policy_id",
        "initialization_policy_id",
        "parameter_constraint_policy_id",
        "fallback_policy_id",
        "symmetric_fallback_enabled",
        "fallback_used",
        "primary_failure_codes",
        "presample_variance",
        "initialization_floor",
        "omega",
        "alpha",
        "gamma",
        "beta",
        "persistence",
        "selected_start_number",
        "objective_per_observation",
        "one_step_forecast_variance",
        "conditional_variance_series_id",
        "raw_residual_series_id",
        "normalized_residual_series_id",
        "finding_codes",
    }
    for factor_row in factor_mappings:
        expected = state_by_factor.get(factor_row["risk_factor_id"])
        if expected is None or any(
            factor_row[name]
            != (
                tuple(cast(list[object], expected[name]))
                if name in {"primary_failure_codes", "finding_codes"}
                else expected[name]
            )
            for name in direct_fields
        ):
            raise _error("ADVANCED_ARTIFACT_FIT_TABLE_MISMATCH", "factor_fit_state")
        selected_attempt = cast(list[dict[str, Any]], expected["ordered_optimizer_attempts"])[
            cast(int, expected["selected_attempt_index"])
        ]
        if (
            factor_row["iteration_count"] != selected_attempt["iteration_count"]
            or factor_row["termination_code"] != selected_attempt["termination_code"]
        ):
            raise _error("ADVANCED_ARTIFACT_FIT_TABLE_MISMATCH", "optimizer_evidence")
    aligned = cast(dict[str, Any], state["aligned_residual_state"])
    sessions = cast(list[str], aligned["ordered_source_sessions"])
    indices = cast(list[int], aligned["ordered_source_schedule_indices"])
    columns = {
        row["risk_factor_id"]: row
        for row in cast(list[dict[str, Any]], aligned["ordered_column_states"])
    }
    expected_count = len(sessions) * len(factor_states)
    if state_row_count != expected_count:
        raise _error("ADVANCED_ARTIFACT_FIT_TABLE_MISMATCH", "volatility_state_count")
    grouped: dict[str, list[AdvancedTableRow]] = defaultdict(list)
    consumed_state_rows = 0
    for state_row in state_rows:
        consumed_state_rows += 1
        factor = cast(str, state_row["risk_factor_id"])
        column = columns.get(factor)
        fit_state = state_by_factor.get(factor)
        if (
            column is None
            or fit_state is None
            or state_row["model_id"] != model_id
            or state_row["fitted_model_id"] != fitted_id
            or state_row["conditional_variance_series_id"]
            != fit_state["conditional_variance_series_id"]
            or state_row["raw_residual_series_id"] != fit_state["raw_residual_series_id"]
            or state_row["normalized_residual_series_id"]
            != fit_state["normalized_residual_series_id"]
            or state_row["normalization_mean"] != column["normalization_mean"]
            or state_row["normalization_sample_sd"] != column["normalization_sample_sd"]
            or state_row["raw_standardized_residual"]
            != cast(float, state_row["return_value"])
            / math.sqrt(cast(float, state_row["conditional_variance"]))
            or state_row["normalized_residual"]
            != (
                state_row["raw_standardized_residual"]
                - cast(float, state_row["normalization_mean"])
            )
            / cast(float, state_row["normalization_sample_sd"])
        ):
            raise _error("ADVANCED_ARTIFACT_FIT_TABLE_MISMATCH", "volatility_state")
        grouped[factor].append(state_row)
    if consumed_state_rows != expected_count:
        raise _error("ADVANCED_ARTIFACT_FIT_TABLE_MISMATCH", "volatility_state_count")
    if set(grouped) != set(state_by_factor) or any(
        len(rows) != len(sessions) for rows in grouped.values()
    ):
        raise _error("ADVANCED_ARTIFACT_FIT_TABLE_MISMATCH", "volatility_state_shape")
    for factor, rows in grouped.items():
        if [cast(date, row["source_session"]).isoformat() for row in rows] != sessions or [
            row["source_schedule_index"] for row in rows
        ] != indices:
            raise _error("ADVANCED_ARTIFACT_FIT_TABLE_MISMATCH", "volatility_source")
        _validate_fhs_component_ids(
            model_id=model_id,
            return_snapshot_id=cast(str, request["return_snapshot_id"]),
            residual_normalization_policy_id=cast(str, state["residual_normalization_policy_id"]),
            factor_state=state_by_factor[factor],
            rows=rows,
        )
    ordered_factors = cast(list[str], aligned["ordered_risk_factor_ids"])
    ordered_factor_states = [state_by_factor[factor] for factor in ordered_factors]
    raw_matrix_rows: list[dict[str, object]] = []
    normalized_matrix_rows: list[dict[str, object]] = []
    normalized_residual_rows: list[tuple[float, ...]] = []
    normalized_residual_row_ids: list[str] = []
    for row_index, (session, schedule_index) in enumerate(zip(sessions, indices, strict=True)):
        factor_points = [grouped[factor][row_index] for factor in ordered_factors]
        normalized_values = [row["normalized_residual"] for row in factor_points]
        raw_values = [row["raw_standardized_residual"] for row in factor_points]
        normalized_row_payload = {
            "model_id": model_id,
            "normalized_residual_row_identity_schema_version": "1.0",
            "ordered_normalized_residuals": normalized_values,
            "ordered_risk_factor_ids": ordered_factors,
            "residual_normalization_policy_id": state["residual_normalization_policy_id"],
            "return_snapshot_id": request["return_snapshot_id"],
            "source_schedule_index": schedule_index,
            "source_session": session,
        }
        row_id = _content_id("sha256-", normalized_row_payload)
        if any(point["normalized_residual_row_id"] != row_id for point in factor_points):
            raise _error("ADVANCED_ARTIFACT_FIT_ID_MISMATCH", "normalized_residual_row_id")
        normalized_residual_rows.append(tuple(cast(list[float], normalized_values)))
        normalized_residual_row_ids.append(row_id)
        raw_matrix_rows.append(
            {
                "ordered_raw_standardized_residuals": raw_values,
                "source_schedule_index": schedule_index,
                "source_session": session,
            }
        )
        normalized_matrix_rows.append(
            {
                "ordered_normalized_residuals": normalized_values,
                "source_row_id": row_id,
                "source_schedule_index": schedule_index,
                "source_session": session,
            }
        )
    raw_matrix_payload = {
        "model_id": model_id,
        "ordered_raw_residual_series_ids": [
            factor["raw_residual_series_id"] for factor in ordered_factor_states
        ],
        "ordered_risk_factor_ids": ordered_factors,
        "ordered_rows": raw_matrix_rows,
        "raw_residual_matrix_identity_schema_version": "1.0",
        "return_snapshot_id": request["return_snapshot_id"],
    }
    raw_matrix_id = _content_id("sha256-", raw_matrix_payload)
    normalized_matrix_payload = {
        "model_id": model_id,
        "normalized_residual_matrix_identity_schema_version": "1.0",
        "ordered_normalized_residual_series_ids": [
            factor["normalized_residual_series_id"] for factor in ordered_factor_states
        ],
        "ordered_risk_factor_ids": ordered_factors,
        "ordered_rows": normalized_matrix_rows,
        "raw_residual_matrix_id": raw_matrix_id,
        "residual_normalization_policy_id": state["residual_normalization_policy_id"],
        "return_snapshot_id": request["return_snapshot_id"],
    }
    normalized_matrix_id = _content_id("sha256-", normalized_matrix_payload)
    if (
        raw_matrix_id != aligned["raw_residual_matrix_id"]
        or normalized_matrix_id != aligned["normalized_residual_matrix_id"]
    ):
        raise _error("ADVANCED_ARTIFACT_FIT_ID_MISMATCH", "aligned_residual_matrix_id")
    return _ValidatedFhsFitIndex(
        fitted_model_id=fitted_id,
        ordered_risk_factor_ids=tuple(ordered_factors),
        source_sessions=tuple(date.fromisoformat(value) for value in sessions),
        source_schedule_indices=tuple(indices),
        normalized_residual_row_ids=tuple(normalized_residual_row_ids),
        normalized_residual_matrix=tuple(normalized_residual_rows),
    )


def _validate_fhs_component_ids(
    *,
    model_id: str,
    return_snapshot_id: str,
    residual_normalization_policy_id: str,
    factor_state: Mapping[str, Any],
    rows: Sequence[AdvancedTableRow],
) -> None:
    conditional_points = [
        {
            "conditional_variance": row["conditional_variance"],
            "return_value": row["return_value"],
            "source_return_id": row["source_return_id"],
            "source_schedule_index": row["source_schedule_index"],
            "source_session": row["source_session"],
        }
        for row in rows
    ]
    conditional_payload = {
        "alpha": factor_state["alpha"],
        "beta": factor_state["beta"],
        "conditional_variance_series_identity_schema_version": "1.0",
        "conditional_volatility_policy_id": factor_state["conditional_volatility_policy_id"],
        "gamma": factor_state["gamma"],
        "model_id": model_id,
        "omega": factor_state["omega"],
        "one_step_forecast_variance": factor_state["one_step_forecast_variance"],
        "ordered_points": conditional_points,
        "presample_variance": factor_state["presample_variance"],
        "presample_variance_policy_id": factor_state["presample_variance_policy_id"],
        "return_snapshot_id": return_snapshot_id,
        "risk_factor_id": factor_state["risk_factor_id"],
        "selected_specification": factor_state["selected_specification"],
    }
    conditional_id = _content_id("sha256-", conditional_payload)
    raw_payload = {
        "conditional_variance_series_id": conditional_id,
        "model_id": model_id,
        "ordered_points": [
            {
                "raw_standardized_residual": row["raw_standardized_residual"],
                "source_return_id": row["source_return_id"],
                "source_schedule_index": row["source_schedule_index"],
                "source_session": row["source_session"],
            }
            for row in rows
        ],
        "raw_residual_series_identity_schema_version": "1.0",
        "return_snapshot_id": return_snapshot_id,
        "risk_factor_id": factor_state["risk_factor_id"],
    }
    raw_id = _content_id("sha256-", raw_payload)
    normalized_payload = {
        "model_id": model_id,
        "normalization_mean": rows[0]["normalization_mean"],
        "normalization_sample_sd": rows[0]["normalization_sample_sd"],
        "normalized_residual_series_identity_schema_version": "1.0",
        "ordered_points": [
            {
                "normalized_residual": row["normalized_residual"],
                "source_schedule_index": row["source_schedule_index"],
                "source_session": row["source_session"],
            }
            for row in rows
        ],
        "raw_residual_series_id": raw_id,
        "residual_normalization_policy_id": residual_normalization_policy_id,
        "return_snapshot_id": return_snapshot_id,
        "risk_factor_id": factor_state["risk_factor_id"],
    }
    normalized_id = _content_id("sha256-", normalized_payload)
    if (
        conditional_id != factor_state["conditional_variance_series_id"]
        or raw_id != factor_state["raw_residual_series_id"]
        or normalized_id != factor_state["normalized_residual_series_id"]
    ):
        raise _error("ADVANCED_ARTIFACT_FIT_ID_MISMATCH", "fhs_component_id")


def _validate_student_profile_table(
    fit_payload: Mapping[str, Any],
    table_rows: Iterable[AdvancedTableRow],
) -> None:
    state = cast(dict[str, Any], fit_payload["fitted_state"])
    rows = [row.as_mapping() for row in table_rows]
    if (
        [row["profile_point_index"] for row in rows] != list(range(len(rows)))
        or [row["nu"] for row in rows] != sorted(cast(float, row["nu"]) for row in rows)
        or len({row["nu"] for row in rows}) != len(rows)
    ):
        raise _error("ADVANCED_ARTIFACT_PROFILE_MISMATCH", "profile_order")
    optimizer = cast(dict[str, Any], state["optimizer_evidence"])
    profile_evidence = cast(dict[str, Any], state["profile_likelihood_evidence"])
    by_kind: dict[str, dict[str, object]] = {}
    for row in rows:
        for kind in cast(tuple[str, ...], row["point_kinds"]):
            if kind != "FIXED_PROFILE_NODE":
                if kind in by_kind:
                    raise _error("ADVANCED_ARTIFACT_PROFILE_MISMATCH", kind)
                by_kind[kind] = row
        if row["inside_likelihood_ratio_interval"] != (
            cast(float, row["objective_per_observation"])
            <= cast(float, row["likelihood_ratio_cutoff"])
        ):
            raise _error("ADVANCED_ARTIFACT_PROFILE_MISMATCH", "profile_interval")
    required = {"OPTIMIZER_RESULT", "SELECTED_OPTIMUM", "LR_LOWER", "LR_UPPER"}
    if set(by_kind) != required:
        raise _error("ADVANCED_ARTIFACT_PROFILE_MISMATCH", "profile_special_points")
    if (
        by_kind["OPTIMIZER_RESULT"]["nu"] != optimizer["interior_candidate_nu"]
        or by_kind["SELECTED_OPTIMUM"]["nu"] != state["degrees_of_freedom"]
        or by_kind["SELECTED_OPTIMUM"]["objective_per_observation"]
        != state["objective_per_observation"]
        or by_kind["LR_LOWER"]["nu"] != profile_evidence["lower_95"]
        or by_kind["LR_UPPER"]["nu"] != profile_evidence["upper_95"]
        or any(
            row["likelihood_ratio_cutoff"] != profile_evidence["likelihood_ratio_objective_cutoff"]
            for row in rows
        )
    ):
        raise _error("ADVANCED_ARTIFACT_PROFILE_MISMATCH", "profile_evidence")
    covariance = cast(dict[str, Any], state["covariance_estimate"])
    observation_count = cast(dict[str, Any], covariance["estimation"])["observation_count"]
    expected_cutoff = cast(float, state["objective_per_observation"]) + (
        3.841458820694124 / (2.0 * cast(int, observation_count))
    )
    fixed_nodes = (
        2.05,
        *(
            2.0 + math.exp(math.log(0.05) + (index / 64.0) * (math.log(198.0) - math.log(0.05)))
            for index in range(1, 64)
        ),
        200.0,
    )
    by_nu = {cast(float, row["nu"]): row for row in rows}
    expected_nus = set(fixed_nodes)
    expected_nus.update(
        {
            cast(float, by_kind["OPTIMIZER_RESULT"]["nu"]),
            cast(float, by_kind["SELECTED_OPTIMUM"]["nu"]),
            cast(float, by_kind["LR_LOWER"]["nu"]),
            cast(float, by_kind["LR_UPPER"]["nu"]),
        }
    )
    if (
        set(by_nu) != expected_nus
        or any(
            node not in by_nu
            or "FIXED_PROFILE_NODE" not in cast(tuple[str, ...], by_nu[node]["point_kinds"])
            for node in fixed_nodes
        )
        or by_kind["LR_LOWER"]["nu"] > state["degrees_of_freedom"]
        or by_kind["LR_UPPER"]["nu"] < state["degrees_of_freedom"]
        or not 2.05 < cast(float, by_kind["OPTIMIZER_RESULT"]["nu"]) < 200.0
        or profile_evidence["likelihood_ratio_constant"] != 3.841458820694124
        or profile_evidence["likelihood_ratio_objective_cutoff"] != expected_cutoff
        or any(row["likelihood_ratio_cutoff"] != expected_cutoff for row in rows)
    ):
        raise _error("ADVANCED_ARTIFACT_PROFILE_MISMATCH", "fixed_profile_grid")
    profile_payload = {
        "covariance_estimate": state["covariance_estimate"],
        "degrees_of_freedom_lower_bound": state["degrees_of_freedom_bounds"]["lower"],
        "degrees_of_freedom_upper_bound": state["degrees_of_freedom_bounds"]["upper"],
        "likelihood_policy_id": state["likelihood_policy_id"],
        "model_id": fit_payload["model_id"],
        "optimizer_policy_id": state["optimizer_policy_id"],
        "ordered_profile_points": [
            {
                "inside_likelihood_ratio_interval": row["inside_likelihood_ratio_interval"],
                "likelihood_ratio_cutoff": row["likelihood_ratio_cutoff"],
                "nu": row["nu"],
                "objective_per_observation": row["objective_per_observation"],
                "point_kinds": list(cast(tuple[str, ...], row["point_kinds"])),
                "profile_point_index": row["profile_point_index"],
            }
            for row in rows
        ],
        "ordered_risk_factor_ids": state["ordered_risk_factor_ids"],
        "return_snapshot_id": state["return_snapshot_id"],
        "selected_degrees_of_freedom": state["degrees_of_freedom"],
        "student_t_objective_profile_identity_schema_version": "1.0",
        "uncertainty_policy_id": state["uncertainty_policy_id"],
    }
    if _content_id("sha256-", profile_payload) != state["objective_profile_id"]:
        raise _error("ADVANCED_ARTIFACT_PROFILE_MISMATCH", "objective_profile_id")


def _not_applicable_reason(method: str, capability: str) -> str | None:
    analytical = method in {"ANALYTICAL", "ANALYTICAL_DELTA_T"}
    deterministic = method in {
        "EMPIRICAL_HISTORICAL",
        "DIRECT_HISTORICAL_10D_CONTROL",
        "DETERMINISTIC_FILTERED_HISTORICAL_1D",
        "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
    }
    if capability == "analytical_formula" and not analytical:
        return "SCENARIO_METHOD_HAS_NO_ANALYTICAL_FORMULA"
    if capability == "conditional_volatility" and method not in {
        "DETERMINISTIC_FILTERED_HISTORICAL_1D",
        "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
    }:
        return (
            "DIRECT_HISTORICAL_HAS_NO_CONDITIONAL_VARIANCE_PATH"
            if method == "DIRECT_HISTORICAL_10D_CONTROL"
            else "METHOD_HAS_NO_CONDITIONAL_VARIANCE_PATH"
        )
    if capability in {"enumeration_evidence", "scenario_factor_state"} and not deterministic:
        return "METHOD_HAS_NO_EXACT_ENUMERATION"
    if capability == "scenario_pnl" and analytical:
        return "ANALYTICAL_METHOD_HAS_NO_SCENARIOS"
    if capability == "empirical_tail" and analytical:
        return "ANALYTICAL_METHOD_HAS_NO_EMPIRICAL_TAIL"
    if capability == "tail_cluster_evidence" and not deterministic:
        return "METHOD_HAS_NO_HISTORICAL_SOURCE_INTERVAL"
    if capability in {"var_contributions", "es_contributions"} and method == (
        "NORMAL_MONTE_CARLO_VALIDATION"
    ):
        return "NORMAL_MC_VALIDATION_HAS_NO_PROMOTED_CONTRIBUTIONS"
    if capability == "var_contributions" and deterministic:
        return "SCENARIO_VAR_CONTRIBUTIONS_NOT_APPLICABLE"
    if capability == "random_stream":
        if analytical:
            return "ANALYTICAL_METHOD_HAS_NO_RANDOM_STREAM"
        if deterministic:
            return "DETERMINISTIC_ENUMERATION_HAS_NO_RANDOM_STREAM"
    if capability == "monte_carlo_precision":
        if analytical:
            return "ANALYTICAL_METHOD_HAS_NO_MONTE_CARLO_PRECISION"
        if deterministic:
            return "DETERMINISTIC_ENUMERATION_HAS_NO_MONTE_CARLO_PRECISION"
    if capability == "requested_scenario_count" and method != "NORMAL_MONTE_CARLO_VALIDATION":
        return (
            "ANALYTICAL_METHOD_HAS_NO_SCENARIOS"
            if analytical
            else "DETERMINISTIC_ENUMERATION_HAS_NO_REQUESTED_SCENARIO_COUNT"
        )
    return None


def _expected_capability_paths(
    method: str,
    *,
    evaluation_base: str,
    diagnostics_path: str,
    table_paths: Mapping[str, tuple[str, ...]],
    fit_table_paths: Mapping[str, tuple[str, ...]],
) -> dict[str, tuple[str, ...]]:
    contribution = table_paths.get("contribution", ())
    factor = table_paths.get("scenario-factor-state", ())
    analytical = method in {"ANALYTICAL", "ANALYTICAL_DELTA_T"}
    deterministic = method in {
        "EMPIRICAL_HISTORICAL",
        "DIRECT_HISTORICAL_10D_CONTROL",
        "DETERMINISTIC_FILTERED_HISTORICAL_1D",
        "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
    }
    del evaluation_base  # path membership is already closed by table_paths.
    return {
        "analytical_formula": (diagnostics_path,) if analytical else (),
        "conditional_volatility": (
            tuple(path for paths in fit_table_paths.values() for path in paths)
            if method
            in {
                "DETERMINISTIC_FILTERED_HISTORICAL_1D",
                "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
            }
            else ()
        ),
        "empirical_tail": (
            (*table_paths.get("tail-scenario", ()), *table_paths.get("tail-scenario-position", ()))
            if not analytical
            else ()
        ),
        "enumeration_evidence": ((diagnostics_path, *factor) if deterministic else ()),
        "es_contributions": (contribution if method != "NORMAL_MONTE_CARLO_VALIDATION" else ()),
        "monte_carlo_precision": (
            (*table_paths.get("risk-summary", ()), diagnostics_path)
            if method == "NORMAL_MONTE_CARLO_VALIDATION"
            else ()
        ),
        "random_stream": ((diagnostics_path,) if method == "NORMAL_MONTE_CARLO_VALIDATION" else ()),
        "requested_scenario_count": (
            (diagnostics_path,) if method == "NORMAL_MONTE_CARLO_VALIDATION" else ()
        ),
        "risk_summary": table_paths.get("risk-summary", ()),
        "scenario_factor_state": factor if deterministic else (),
        "scenario_pnl": table_paths.get("scenario-pnl", ()) if not analytical else (),
        "tail_cluster_evidence": table_paths.get("tail-cluster", ()) if deterministic else (),
        "var_contributions": contribution if analytical else (),
    }


def _validate_capabilities(
    result: Mapping[str, Any],
    *,
    diagnostics_path: str,
    evaluation_base: str,
    table_paths: Mapping[str, tuple[str, ...]],
    fit_table_paths: Mapping[str, tuple[str, ...]],
) -> None:
    method = cast(str, result["evaluation_method"])
    capabilities = cast(dict[str, dict[str, Any]], result["capabilities"])
    expected_paths = _expected_capability_paths(
        method,
        evaluation_base=evaluation_base,
        diagnostics_path=diagnostics_path,
        table_paths=table_paths,
        fit_table_paths=fit_table_paths,
    )
    for name, envelope in capabilities.items():
        actual_paths = cast(list[str], envelope["artifact_paths"])
        reason = _not_applicable_reason(method, name)
        paths = tuple(expected_paths[name])
        if paths:
            valid = (
                envelope["state"] == "AVAILABLE"
                and actual_paths == sorted(paths)
                and len(set(actual_paths)) == len(actual_paths)
                and all(
                    envelope[key] is None
                    for key in (
                        "diagnostic_reference",
                        "error_code",
                        "reason_code",
                        "request_reference",
                    )
                )
            )
        else:
            valid = (
                reason is not None
                and envelope["state"] == "NOT_APPLICABLE"
                and not actual_paths
                and envelope["reason_code"] == reason
                and all(
                    envelope[key] is None
                    for key in (
                        "diagnostic_reference",
                        "error_code",
                        "request_reference",
                    )
                )
            )
        if not valid:
            raise _error("ADVANCED_ARTIFACT_CAPABILITY_MISMATCH", name)
    requested = result["requested_scenario_count"]
    if (method == "NORMAL_MONTE_CARLO_VALIDATION") != (type(requested) is int):
        raise _error("ADVANCED_ARTIFACT_CAPABILITY_MISMATCH", "requested_scenario_count")


def _required_evaluation_tables(method: str) -> set[str]:
    if method in {"ANALYTICAL", "ANALYTICAL_DELTA_T"}:
        return {"risk-summary", "contribution"}
    if method == "NORMAL_MONTE_CARLO_VALIDATION":
        return {
            "risk-summary",
            "scenario-pnl",
            "tail-scenario",
            "tail-scenario-position",
        }
    return set(EVALUATION_TABLE_SCHEMA_NAMES)


def _validate_evaluation_document(
    evaluation: AdvancedEvaluationArtifact,
    *,
    calculation_id: str,
    attempt_id: str,
    fits_by_id: Mapping[str, tuple[AdvancedFitArtifact, Mapping[str, Any]]],
    fhs_fit_indices: Mapping[str, _ValidatedFhsFitIndex],
) -> tuple[dict[str, Any], dict[str, Any]]:
    result = evaluation.model_result_payload()
    diagnostics = evaluation.diagnostics_payload()
    method = cast(str, result["evaluation_method"])
    method_spec = _METHOD_SPEC.get(method)
    if method_spec is None:
        raise _error("ADVANCED_ARTIFACT_METHOD_INVALID", method)
    family, horizon, sessions, diagnostics_kind, evaluation_algorithm = method_spec
    family_spec = _FAMILY_SPEC[family]
    slug, _, fit_algorithm, semantic_version = family_spec
    fitted_id = cast(str, result["fitted_model_id"])
    fit_pair = fits_by_id.get(fitted_id)
    if fit_pair is None:
        raise _error("ADVANCED_ARTIFACT_FIT_MISSING", fitted_id)
    fit, fit_payload = fit_pair
    common_result = (
        result["calculation_id"] == calculation_id
        and result["attempt_id"] == attempt_id
        and result["model_family"] == family
        and result["registered_model_slug"] == slug
        and result["model_id"] == fit_payload["model_id"]
        and fit_payload["model_family"] == family
        and fit_payload["registered_model_slug"] == slug
        and fit_payload["model_semantic_version"] == semantic_version
        and fit_payload["fit_algorithm_id"] == fit_algorithm
        and result["horizon"] == horizon
        and result["horizon_sessions"] == sessions
        and result["fit_algorithm_id"] == fit_algorithm
        and result["evaluation_algorithm_id"] == evaluation_algorithm
        and result["model_semantic_version"] == semantic_version
        and result["validation_only"] == (method == "NORMAL_MONTE_CARLO_VALIDATION")
    )
    common_diagnostics = (
        diagnostics["calculation_id"] == calculation_id
        and diagnostics["attempt_id"] == attempt_id
        and diagnostics["diagnostics_kind"] == diagnostics_kind
        and diagnostics["evaluation_method"] == method
        and diagnostics["model_family"] == family
        and diagnostics["registered_model_slug"] == slug
        and diagnostics["model_id"] == result["model_id"]
        and diagnostics["fitted_model_id"] == fitted_id
        and diagnostics["horizon"] == horizon
        and diagnostics["horizon_sessions"] == sessions
        and diagnostics["fit_algorithm_id"] == fit_algorithm
        and diagnostics["evaluation_algorithm_id"] == evaluation_algorithm
        and diagnostics["model_semantic_version"] == semantic_version
        and diagnostics["code_source_id"] == fit_payload["code_source_id"]
        and diagnostics["numerical_execution_profile_id"]
        == fit_payload["numerical_execution_profile_id"]
        and diagnostics["return_snapshot_id"]
        == fit_payload["fit_request_identity"]["return_snapshot_id"]
    )
    if not common_result or not common_diagnostics:
        raise _error("ADVANCED_ARTIFACT_EVALUATION_LINEAGE_MISMATCH", method)
    finding_codes = cast(list[str], cast(dict[str, Any], diagnostics["payload"])["finding_codes"])
    expected_status = "COMPLETED_WITH_WARNINGS" if finding_codes else "COMPLETED"
    if result["model_result_status"] != expected_status:
        raise _error("ADVANCED_ARTIFACT_EVALUATION_STATUS_MISMATCH", method)
    if method == "NORMAL_MONTE_CARLO_VALIDATION":
        diagnostic_payload = cast(dict[str, Any], diagnostics["payload"])
        payload_count = diagnostic_payload["total_scenario_count"]
        if payload_count != result["requested_scenario_count"]:
            raise _error("ADVANCED_ARTIFACT_SCENARIO_COUNT_MISMATCH", method)
        try:
            stream_plan = cast(
                dict[str, Any], json.loads(diagnostic_payload["stream_plan_canonical_json"])
            )
        except (TypeError, json.JSONDecodeError):
            raise _error("ADVANCED_ARTIFACT_NORMAL_MC_DIAGNOSTICS_INVALID", "stream_plan") from None
        if (
            stream_plan.get("code_source_id") != fit_payload["code_source_id"]
            or stream_plan.get("model_configuration_id") != fit_payload["model_configuration_id"]
            or stream_plan.get("numerical_execution_profile_id")
            != fit_payload["numerical_execution_profile_id"]
        ):
            raise _error("ADVANCED_ARTIFACT_NORMAL_MC_DIAGNOSTICS_INVALID", "fit_lineage")
    else:
        diagnostic_observed = diagnostics["payload"].get("observed_scenario_count")
        if (
            diagnostic_observed is not None
            and diagnostic_observed != result["observed_scenario_count"]
        ):
            raise _error("ADVANCED_ARTIFACT_SCENARIO_COUNT_MISMATCH", method)

    tables = _table_map(evaluation.tables)
    if set(tables) != _required_evaluation_tables(method):
        raise _error("ADVANCED_ARTIFACT_EVALUATION_TABLE_MISMATCH", method)
    base = _evaluation_base(slug, cast(str, result["model_id"]), method)
    physical = _table_physical_paths(evaluation.tables, base=base)
    diagnostics_path = f"{base}/diagnostics.v2.json"
    fit_base = _fit_base(slug, cast(str, result["model_id"]), fitted_id)
    fit_physical = _table_physical_paths(fit.tables, base=fit_base)
    expected_diagnostic_paths = sorted(path for paths in physical.values() for path in paths)
    diagnostic_table_paths = diagnostics["payload"]["table_paths"]
    if diagnostic_table_paths != expected_diagnostic_paths:
        raise _error("ADVANCED_ARTIFACT_TABLE_PATH_MISMATCH", method)
    _validate_capabilities(
        result,
        diagnostics_path=diagnostics_path,
        evaluation_base=base,
        table_paths=physical,
        fit_table_paths=fit_physical,
    )
    _validate_evaluation_rows(
        result=result,
        diagnostics=diagnostics,
        fit_payload=fit_payload,
        fit_tables=_table_map(fit.tables),
        tables=tables,
        fhs_fit_index=fhs_fit_indices.get(fitted_id),
    )
    return result, diagnostics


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


def _precision_projection(prefix: str, evidence: Mapping[str, Any]) -> dict[str, object]:
    tolerance = cast(dict[str, object], evidence["tolerance"])
    interval = cast(list[float], evidence["confidence_interval"])
    return {
        f"{prefix}_replication_mean": evidence["replication_mean"],
        f"{prefix}_estimated_standard_error": evidence["full_sample_standard_error"],
        f"{prefix}_interval_half_width": evidence["interval_half_width"],
        f"{prefix}_precision_tolerance": tolerance["final_tolerance"],
        f"{prefix}_precision_status": evidence["precision_status"],
        f"{prefix}_precision_algorithm_id": evidence["algorithm_id"],
        f"{prefix}_replication_count": evidence["replication_count"],
        f"{prefix}_replication_scenario_counts": tuple(
            cast(list[int], evidence["replication_scenario_counts"])
        ),
        f"{prefix}_expected_tail_counts": tuple(
            cast(list[float], evidence["expected_tail_counts"])
        ),
        f"{prefix}_maximum_requested_confidence": evidence["maximum_requested_confidence"],
        f"{prefix}_minimum_required_expected_tail_count": evidence[
            "minimum_required_expected_tail_count"
        ],
        f"{prefix}_pooled_estimate": evidence["pooled_estimate"],
        f"{prefix}_replication_estimates": tuple(
            cast(list[float], evidence["replication_estimates"])
        ),
        f"{prefix}_sample_standard_deviation": evidence["sample_standard_deviation"],
        f"{prefix}_student_t_critical": evidence["student_t_critical"],
        f"{prefix}_student_t_critical_policy_id": evidence["student_t_critical_policy_id"],
        f"{prefix}_interval_lower": interval[0],
        f"{prefix}_interval_upper": interval[1],
        f"{prefix}_pooled_minus_replication_mean": evidence["pooled_minus_replication_mean"],
        f"{prefix}_absolute_pooled_mean_difference": evidence["absolute_pooled_mean_difference"],
        f"{prefix}_relative_standard_error": evidence["relative_standard_error"],
        f"{prefix}_relative_standard_error_denominator": evidence[
            "relative_standard_error_denominator"
        ],
        f"{prefix}_tolerance_pooled_relative_component": tolerance["pooled_relative_component"],
        f"{prefix}_tolerance_gross_exposure_component": tolerance["gross_exposure_component"],
        f"{prefix}_tolerance_one_usd_floor_component": tolerance["one_usd_floor_component"],
        f"{prefix}_nonfinite_fields": tuple(cast(list[str], evidence["nonfinite_fields"])),
    }


def _risk_map(rows: Sequence[Mapping[str, object]]) -> dict[tuple[float, str], float]:
    output: dict[tuple[float, str], float] = {}
    for row in rows:
        confidence = cast(float, row["confidence_level"])
        output[(confidence, "VAR")] = cast(float, row["raw_var"])
        if row["es_available"] is True:
            output[(confidence, "ES")] = cast(float, row["raw_es"])
    return output


def _validate_precision_projection(
    *,
    method: str,
    diagnostics: Mapping[str, Any],
    risk_rows: Sequence[Mapping[str, object]],
) -> tuple[int, ...] | None:
    precision_names = tuple(
        name for prefix in ("var", "es") for name in _precision_field_names(prefix)
    )
    if method != "NORMAL_MONTE_CARLO_VALIDATION":
        if any(row[name] is not None for row in risk_rows for name in precision_names):
            raise _error("ADVANCED_ARTIFACT_CAPABILITY_MISMATCH", "precision")
        return None
    payload = cast(dict[str, Any], diagnostics["payload"])
    try:
        from equity_risk_engine.persistence.risk_artifacts import (
            RiskArtifactError,
            _validate_normal_mc_diagnostics_projection,
        )

        validated_v1 = _validate_normal_mc_diagnostics_projection(
            payload,
            calculation_id=cast(str, diagnostics["calculation_id"]),
            attempt_id=cast(str, diagnostics["attempt_id"]),
            model_id=cast(str, diagnostics["model_id"]),
            fitted_model_id=cast(str, diagnostics["fitted_model_id"]),
        )
    except (RiskArtifactError, KeyError, TypeError, ValueError):
        raise _error(
            "ADVANCED_ARTIFACT_NORMAL_MC_DIAGNOSTICS_INVALID",
            "diagnostics",
        ) from None
    evidence = cast(list[dict[str, Any]], payload["precision_evidence"])
    expected_keys = (
        ("VAR", 0.95),
        ("VAR", 0.975),
        ("VAR", 0.99),
        ("ES", 0.975),
        ("ES", 0.99),
    )
    if (
        tuple(
            (cast(str, row["statistic_kind"]), cast(float, row["confidence_level"]))
            for row in evidence
        )
        != expected_keys
    ):
        raise _error("ADVANCED_ARTIFACT_PRECISION_INVALID", "precision_evidence")
    if any(
        row["precision_status"] != "PRECISION_PASS" or row["nonfinite_fields"] != []
        for row in evidence
    ):
        raise _error("ADVANCED_ARTIFACT_PRECISION_INVALID", "precision_gate")
    by_key = {
        (cast(str, row["statistic_kind"]), cast(float, row["confidence_level"])): row
        for row in evidence
    }
    weight = cast(dict[str, Any], payload["weight_evidence"])
    expected_counts = tuple(cast(list[int], weight["replication_scenario_counts"]))
    if (
        len(expected_counts) != 20
        or sum(expected_counts) != payload["total_scenario_count"]
        or any(
            tuple(cast(list[int], row["replication_scenario_counts"])) != expected_counts
            or row["replication_count"] != 20
            for row in evidence
        )
    ):
        raise _error("ADVANCED_ARTIFACT_PRECISION_INVALID", "scenario_counts")
    for summary in risk_rows:
        confidence = cast(float, summary["confidence_level"])
        var = by_key[("VAR", confidence)]
        es = by_key.get(("ES", confidence))
        projected = _precision_projection("var", var)
        projected.update(
            _precision_projection("es", es)
            if es is not None
            else {name: None for name in _precision_field_names("es")}
        )
        if any(summary[name] != value for name, value in projected.items()):
            raise _error("ADVANCED_ARTIFACT_PRECISION_INVALID", "risk_summary")
        if summary["var_pooled_estimate"] != summary["public_var"] or (
            es is not None and summary["es_pooled_estimate"] != summary["public_es"]
        ):
            raise _error("ADVANCED_ARTIFACT_PRECISION_INVALID", "pooled_estimate")
    validated_counts = validated_v1.weight_evidence.replication_scenario_counts
    if validated_counts != expected_counts:
        raise _error("ADVANCED_ARTIFACT_PRECISION_INVALID", "scenario_counts")
    return validated_counts


def _analytical_measure_map(
    diagnostics: Mapping[str, Any],
) -> dict[tuple[float, str], dict[str, Any]]:
    evaluation = cast(
        dict[str, Any], cast(dict[str, Any], diagnostics["payload"])["evaluation_diagnostics"]
    )
    measures = cast(list[dict[str, Any]], evaluation["measures"])
    output = {
        (cast(float, row["confidence"]), cast(str, row["measure_type"])): row for row in measures
    }
    expected = {
        (0.95, "VAR"),
        (0.975, "VAR"),
        (0.99, "VAR"),
        (0.975, "ES"),
        (0.99, "ES"),
    }
    if set(output) != expected:
        raise _error("ADVANCED_ARTIFACT_RISK_GRID_MISMATCH", "analytical_diagnostics")
    return output


def _validate_analytical_summary(
    *,
    result: Mapping[str, Any],
    diagnostics: Mapping[str, Any],
    rows: Sequence[Mapping[str, object]],
) -> None:
    measures = _analytical_measure_map(diagnostics)
    diagnostic_payload = cast(dict[str, Any], diagnostics["payload"])
    evaluation = cast(dict[str, Any], diagnostic_payload["evaluation_diagnostics"])
    exposure = cast(dict[str, Any], diagnostic_payload["exposure_lineage"])
    expected_net_exposure = math.fsum(cast(list[float], exposure["signed_dollar_exposures"]))
    expected_var_contribution = cast(dict[str, Any], result["capabilities"])["var_contributions"][
        "state"
    ]
    expected_es_contribution = cast(dict[str, Any], result["capabilities"])["es_contributions"][
        "state"
    ]
    scenario_fields = (
        "total_scenario_count",
        "market_snapshot_id",
        "valuation_origin_id",
        "scenario_set_id",
        "valued_scenario_set_id",
        "var_boundary_loss",
        "var_boundary_group_weight",
        "var_cumulative_mass_before",
        "var_cumulative_mass_after",
        "es_consumed_tail_mass",
        "es_effective_tail_count",
        "es_boundary_loss",
        "es_boundary_consumed_fraction",
        "weight_normalization_id",
        "original_weight_total",
        "weight_normalization_factor",
        "enumeration_policy_id",
        "source_start_session",
        "source_end_session",
        "source_scenario_count",
        "var_effective_tail_count",
        "var_distinct_source_cluster_count",
        "var_source_concentration",
        "es_distinct_source_cluster_count",
        "es_source_concentration",
    )
    for row in rows:
        confidence = cast(float, row["confidence_level"])
        var = measures[(confidence, "VAR")]
        es = measures.get((confidence, "ES"))
        if (
            row["current_portfolio_value"] != evaluation["current_value"]
            or row["gross_market_exposure"] != evaluation["gross_market_exposure"]
            or row["net_market_exposure"] != expected_net_exposure
            or row["analytical"] is not True
            or row["validation_only"] is not False
            or row["requested_scenario_count"] is not None
            or row["observed_scenario_count"] is not None
            or row["var_available"] is not True
            or row["var_algorithm_id"] != var["formula_id"]
            or row["raw_var"] != var["raw_value"]
            or row["public_var"] != var["public_value"]
            or row["es_available"] != (es is not None)
            or row["es_algorithm_id"] != (None if es is None else es["formula_id"])
            or row["raw_es"] != (None if es is None else es["raw_value"])
            or row["public_es"] != (None if es is None else es["public_value"])
            or row["var_contribution_availability"] != expected_var_contribution
            or row["es_contribution_availability"]
            != (expected_es_contribution if es is not None else "NOT_APPLICABLE")
            or row["tail_availability"] != "NOT_APPLICABLE"
            or not _all_none(tuple(row[name] for name in scenario_fields))
        ):
            raise _error("ADVANCED_ARTIFACT_RISK_SUMMARY_MISMATCH", "analytical")
        raw_var = cast(float, row["raw_var"])
        if row["public_var"] != max(0.0, raw_var):
            raise _error("ADVANCED_ARTIFACT_RISK_RECONCILIATION_FAILED", "public_var")
        if es is not None:
            raw_es = cast(float, row["raw_es"])
            if row["public_es"] != max(0.0, raw_es) or raw_es < raw_var - (
                256.0 * sys.float_info.epsilon * max(1.0, abs(raw_var), abs(raw_es))
            ):
                raise _error("ADVANCED_ARTIFACT_RISK_RECONCILIATION_FAILED", "public_es")


def _validate_scenario_rows_compact(
    *,
    result: Mapping[str, Any],
    diagnostics: Mapping[str, Any],
    row_count: int,
    rows: Iterable[AdvancedTableRow],
    normal_mc_replication_counts: tuple[int, ...] | None,
) -> dict[str, AdvancedTableRow]:
    method = cast(str, result["evaluation_method"])
    expected_count = (
        cast(dict[str, Any], diagnostics["payload"])["total_scenario_count"]
        if method == "NORMAL_MONTE_CARLO_VALIDATION"
        else result["observed_scenario_count"]
    )
    if type(expected_count) is not int or expected_count <= 0 or row_count != expected_count:
        raise _error("ADVANCED_ARTIFACT_SCENARIO_COUNT_MISMATCH", method)
    expected_weight = 1.0 / expected_count
    scenarios: dict[str, AdvancedTableRow] = {}
    enumerated: list[AdvancedTableRow | None] = [None] * expected_count
    for row in rows:
        scenario_id = cast(str, row["scenario_id"])
        enumeration_index = row["enumeration_index"]
        if (
            scenario_id in scenarios
            or type(enumeration_index) is not int
            or not 0 <= enumeration_index < expected_count
            or enumerated[enumeration_index] is not None
            or row["scenario_weight"] != expected_weight
            or row["portfolio_snapshot_id"] != diagnostics["portfolio_snapshot_id"]
            or row["market_snapshot_id"] != diagnostics["market_snapshot_id"]
            or row["valuation_origin_id"] != diagnostics["valuation_origin_id"]
            or cast(float, row["current_portfolio_value"]) <= 0.0
            or cast(float, row["scenario_portfolio_value"]) < 0.0
            or row["signed_portfolio_pnl"] != -cast(float, row["loss"])
            or not _within_risk_tolerance(
                cast(float, row["scenario_portfolio_value"])
                - cast(float, row["current_portfolio_value"]),
                row["signed_portfolio_pnl"],
            )
            or any(
                _SHA256_ID.fullmatch(cast(str, row[name])) is None
                for name in (
                    "portfolio_snapshot_id",
                    "market_snapshot_id",
                    "valuation_origin_id",
                    "scenario_set_id",
                    "valued_scenario_set_id",
                    "scenario_vector_id",
                    "scenario_valuation_id",
                )
            )
        ):
            raise _error("ADVANCED_ARTIFACT_SCENARIO_PNL_MISMATCH", method)
        scenarios[scenario_id] = row
        enumerated[enumeration_index] = row
    if (
        len(scenarios) != expected_count
        or any(row is None for row in enumerated)
        or not _within_mass_tolerance(
            math.fsum(cast(float, row["scenario_weight"]) for row in scenarios.values()),
            1.0,
            scale=1.0,
        )
    ):
        raise _error("ADVANCED_ARTIFACT_ENUMERATION_MISMATCH", method)
    payload = cast(dict[str, Any], diagnostics["payload"])
    ordered = cast(list[AdvancedTableRow], enumerated)
    if method == "NORMAL_MONTE_CARLO_VALIDATION":
        if normal_mc_replication_counts is None or len(normal_mc_replication_counts) != 20:
            raise _error("ADVANCED_ARTIFACT_ENUMERATION_MISMATCH", "normal_mc_ranges")
        offset = 0
        for replication_index, count in enumerate(normal_mc_replication_counts):
            for within_index in range(count):
                expected_id = f"rep-{replication_index:04d}/scenario-{within_index:08d}"
                if ordered[offset + within_index]["scenario_id"] != expected_id:
                    raise _error(
                        "ADVANCED_ARTIFACT_ENUMERATION_MISMATCH",
                        "normal_mc_scenario_id",
                    )
            offset += count
        if offset != expected_count:
            raise _error("ADVANCED_ARTIFACT_ENUMERATION_MISMATCH", "normal_mc_ranges")
    elif normal_mc_replication_counts is not None:
        raise _error("ADVANCED_ARTIFACT_ENUMERATION_MISMATCH", "normal_mc_ranges")
    scenario_set_id = ordered[0]["scenario_set_id"]
    if payload["scenario_set_id"] != scenario_set_id or any(
        row["scenario_set_id"] != scenario_set_id for row in ordered
    ):
        raise _error("ADVANCED_ARTIFACT_SCENARIO_LINEAGE_MISMATCH", "scenario_set_id")
    invariant_names = (
        "current_portfolio_value",
        "portfolio_snapshot_id",
        "market_snapshot_id",
        "valuation_origin_id",
        "scenario_set_id",
        "valued_scenario_set_id",
    )
    if (
        any(row[name] != ordered[0][name] for row in ordered[1:] for name in invariant_names)
        or len({row["scenario_vector_id"] for row in ordered}) != expected_count
        or len({row["scenario_valuation_id"] for row in ordered}) != expected_count
    ):
        raise _error("ADVANCED_ARTIFACT_SCENARIO_LINEAGE_MISMATCH", "scenario_invariants")
    valued_payload: dict[str, object] = {
        "market_scenario_set_id": scenario_set_id,
        "portfolio_snapshot_id": diagnostics["portfolio_snapshot_id"],
        "scenario_valuation_ids": [row["scenario_valuation_id"] for row in ordered],
        "valuation_origin_id": diagnostics["valuation_origin_id"],
    }
    if method == "NORMAL_MONTE_CARLO_VALIDATION":
        valued_payload["stream_plan_id"] = payload["stream_plan_id"]
    valued_id = _content_id("sha256-", valued_payload)
    if payload["valued_scenario_set_id"] != valued_id or any(
        row["valued_scenario_set_id"] != valued_id for row in ordered
    ):
        raise _error(
            "ADVANCED_ARTIFACT_SCENARIO_LINEAGE_MISMATCH",
            "valued_scenario_set_id",
        )
    return scenarios


def _scenario_tail_allocations(
    *,
    confidence: float,
    boundary_loss: float,
    scenarios: Mapping[str, AdvancedTableRow | Mapping[str, object]],
) -> tuple[dict[str, float], float, float, float]:
    alpha = 1.0 - confidence
    worse = tuple(row for row in scenarios.values() if cast(float, row["loss"]) > boundary_loss)
    boundary = tuple(row for row in scenarios.values() if cast(float, row["loss"]) == boundary_loss)
    if not boundary:
        raise _error("ADVANCED_ARTIFACT_RISK_RECONCILIATION_FAILED", "tail_boundary")
    worse_mass = math.fsum(cast(float, row["scenario_weight"]) for row in worse)
    boundary_mass = math.fsum(cast(float, row["scenario_weight"]) for row in boundary)
    remaining = alpha - worse_mass
    consumed_boundary_mass = min(boundary_mass, remaining)
    fraction = consumed_boundary_mass / boundary_mass
    if not 0.0 < fraction <= 1.0 or not _within_mass_tolerance(
        worse_mass + consumed_boundary_mass,
        alpha,
        scale=alpha,
    ):
        raise _error("ADVANCED_ARTIFACT_RISK_RECONCILIATION_FAILED", "tail_mass")
    allocations = {
        cast(str, row["scenario_id"]): cast(float, row["scenario_weight"]) for row in worse
    }
    allocations.update(
        {
            cast(str, row["scenario_id"]): cast(float, row["scenario_weight"]) * fraction
            for row in boundary
        }
    )
    return allocations, alpha, boundary_mass, fraction


def _validate_scenario_summary(
    *,
    result: Mapping[str, Any],
    diagnostics: Mapping[str, Any],
    rows: Sequence[Mapping[str, object]],
    scenarios: Mapping[str, AdvancedTableRow] | _CompactNormalMCScenarios,
) -> dict[tuple[float, str], dict[str, float]]:
    if isinstance(scenarios, _CompactNormalMCScenarios):
        return _validate_normal_mc_scenario_summary_fast(
            result=result,
            diagnostics=diagnostics,
            rows=rows,
            scenarios=scenarios,
        )
    method = cast(str, result["evaluation_method"])
    payload = cast(dict[str, Any], diagnostics["payload"])
    scenario_values = tuple(scenarios.values())
    expected_count = len(scenario_values)
    equal_weight = cast(float, scenario_values[0]["scenario_weight"])
    deterministic = method != "NORMAL_MONTE_CARLO_VALIDATION"
    tail_allocations: dict[tuple[float, str], dict[str, float]] = {}
    var_availability = cast(dict[str, Any], result["capabilities"])["var_contributions"]["state"]
    es_availability = cast(dict[str, Any], result["capabilities"])["es_contributions"]["state"]
    tail_availability = cast(dict[str, Any], result["capabilities"])["empirical_tail"]["state"]
    invariant = scenario_values[0]
    for row in rows:
        confidence = cast(float, row["confidence_level"])
        boundary_loss, boundary_mass, lower_mass, cumulative_mass_after = _weighted_var_boundary(
            scenario_values,
            confidence=confidence,
        )
        es_expected = confidence == 0.975 or (
            confidence == 0.99 and result["horizon_sessions"] == 1
        )
        empirical_fields = (
            row["var_boundary_loss"],
            row["var_boundary_group_weight"],
            row["var_cumulative_mass_before"],
            row["var_cumulative_mass_after"],
            row["weight_normalization_id"],
            row["original_weight_total"],
            row["weight_normalization_factor"],
        )
        if (
            row["analytical"] is not False
            or row["validation_only"] != (method == "NORMAL_MONTE_CARLO_VALIDATION")
            or row["total_scenario_count"] != expected_count
            or row["current_portfolio_value"] != invariant["current_portfolio_value"]
            or row["var_available"] is not True
            or row["var_algorithm_id"] != "WEIGHTED_EMPIRICAL_INVERSE_CDF_V1"
            or row["raw_var"] != boundary_loss
            or row["public_var"] != max(0.0, boundary_loss)
            or not _all_present(empirical_fields)
            or row["var_boundary_loss"] != boundary_loss
            or not _within_mass_tolerance(
                cast(float, row["var_boundary_group_weight"]),
                boundary_mass,
                scale=1.0,
            )
            or not _within_mass_tolerance(
                cast(float, row["var_cumulative_mass_before"]),
                lower_mass,
                scale=1.0,
            )
            or not _within_mass_tolerance(
                cast(float, row["var_cumulative_mass_after"]),
                cumulative_mass_after,
                scale=1.0,
            )
            or row["weight_normalization_id"] != "EXPLICIT_WEIGHT_NORMALIZATION_V1"
            or row["original_weight_total"] != 1.0
            or row["weight_normalization_factor"] != 1.0
            or row["es_available"] != es_expected
            or row["var_contribution_availability"] != var_availability
            or row["es_contribution_availability"]
            != (es_availability if es_expected else "NOT_APPLICABLE")
            or row["tail_availability"] != tail_availability
            or row["scenario_set_id"] != invariant["scenario_set_id"]
            or row["valued_scenario_set_id"] != invariant["valued_scenario_set_id"]
        ):
            raise _error("ADVANCED_ARTIFACT_RISK_SUMMARY_MISMATCH", method)
        if deterministic:
            source_count = payload.get("observed_scenario_count")
            if (
                row["enumeration_policy_id"] != payload["enumeration_policy_id"]
                or row["source_start_session"]
                != date.fromisoformat(cast(str, payload["source_start_session"]))
                or row["source_end_session"]
                != date.fromisoformat(cast(str, payload["source_end_session"]))
                or row["source_scenario_count"] != source_count
            ):
                raise _error("ADVANCED_ARTIFACT_RISK_SUMMARY_MISMATCH", "source")
        elif not _all_none(
            (
                row["enumeration_policy_id"],
                row["source_start_session"],
                row["source_end_session"],
                row["source_scenario_count"],
                row["var_effective_tail_count"],
                row["var_distinct_source_cluster_count"],
                row["var_source_concentration"],
                row["es_distinct_source_cluster_count"],
                row["es_source_concentration"],
            )
        ):
            raise _error("ADVANCED_ARTIFACT_RISK_SUMMARY_MISMATCH", "normal_mc_source")
        if es_expected:
            es_boundary = row["es_boundary_loss"]
            if type(es_boundary) is not float:
                raise _error("ADVANCED_ARTIFACT_RISK_SUMMARY_MISMATCH", "es_boundary")
            allocations, alpha, _, fraction = _scenario_tail_allocations(
                confidence=confidence,
                boundary_loss=es_boundary,
                scenarios=scenarios,
            )
            tail_es = (
                math.fsum(
                    cast(float, scenarios[scenario_id]["loss"]) * weight
                    for scenario_id, weight in allocations.items()
                )
                / alpha
            )
            if (
                row["es_algorithm_id"] != "WEIGHTED_EXACT_TAIL_MASS_ES_V1"
                or not _within_risk_tolerance(cast(float, row["raw_es"]), tail_es)
                or row["public_es"] != max(0.0, cast(float, row["raw_es"]))
                or not _within_mass_tolerance(
                    cast(float, row["es_consumed_tail_mass"]), alpha, scale=alpha
                )
                or not _within_mass_tolerance(
                    cast(float, row["es_effective_tail_count"]),
                    alpha / equal_weight,
                    scale=alpha / equal_weight,
                )
                or not _within_mass_tolerance(
                    cast(float, row["es_boundary_consumed_fraction"]),
                    fraction,
                    scale=1.0,
                )
            ):
                raise _error("ADVANCED_ARTIFACT_RISK_RECONCILIATION_FAILED", "es")
            tail_set = f"tail-set-es-{int(round(confidence * 10_000)):05d}"
            tail_allocations[(confidence, tail_set)] = allocations
        elif not _all_none(
            (
                row["es_algorithm_id"],
                row["raw_es"],
                row["public_es"],
                row["es_consumed_tail_mass"],
                row["es_effective_tail_count"],
                row["es_boundary_loss"],
                row["es_boundary_consumed_fraction"],
                row["es_distinct_source_cluster_count"],
                row["es_source_concentration"],
            )
        ):
            raise _error("ADVANCED_ARTIFACT_RISK_SUMMARY_MISMATCH", "es_unavailable")
    return tail_allocations


def _validate_tail_rows_compact(
    *,
    method: str,
    scenarios: Mapping[str, AdvancedTableRow] | _CompactNormalMCScenarios,
    tail_rows: Iterable[AdvancedTableRow],
    position_rows: Iterable[AdvancedTableRow],
    allocations: Mapping[tuple[float, str], Mapping[str, float]],
) -> list[dict[str, object]]:
    grouped: dict[tuple[float, str], list[AdvancedTableRow]] = defaultdict(list)
    for row in tail_rows:
        grouped[(cast(float, row["confidence_level"]), cast(str, row["tail_set_id"]))].append(row)
    if set(grouped) != set(allocations):
        raise _error("ADVANCED_ARTIFACT_RISK_GRID_MISMATCH", "tail_scenario")
    parents: dict[tuple[float, str, str], AdvancedTableRow] = {}
    small_tail_mappings: list[dict[str, object]] = []
    scenario_lineage_fields = (
        "source_date",
        "scenario_set_id",
        "valued_scenario_set_id",
        "scenario_vector_id",
        "scenario_valuation_id",
        "enumeration_index",
        "scenario_origin_kind",
        "source_start_session",
        "source_end_session",
        "source_start_schedule_index",
        "source_end_schedule_index",
    )
    for group_key, rows in grouped.items():
        expected_allocations = allocations[group_key]
        ordered_ids = sorted(
            expected_allocations,
            key=lambda scenario_id: (
                -cast(
                    float,
                    cast(
                        Mapping[str, object],
                        _scenario_for_tail(scenarios, scenario_id),
                    )["loss"],
                ),
                scenario_id,
            ),
        )
        if (
            len(rows) != len(ordered_ids)
            or [row["tail_rank"] for row in rows] != list(range(1, len(rows) + 1))
            or [row["scenario_id"] for row in rows] != ordered_ids
        ):
            raise _error("ADVANCED_ARTIFACT_ORDER_INVALID", "tail_rank")
        confidence, tail_set_id = group_key
        alpha = 1.0 - confidence
        for row in rows:
            scenario_id = cast(str, row["scenario_id"])
            scenario = _scenario_for_tail(scenarios, scenario_id)
            if scenario is None:
                raise _error("ADVANCED_ARTIFACT_TAIL_LINEAGE_MISMATCH", method)
            consumed = expected_allocations[scenario_id]
            fraction = consumed / cast(float, scenario["scenario_weight"])
            if (
                row["loss"] != scenario["loss"]
                or row["signed_portfolio_pnl"] != scenario["signed_portfolio_pnl"]
                or row["original_scenario_weight"] != scenario["scenario_weight"]
                or not _within_mass_tolerance(
                    cast(float, row["es_consumed_weight"]), consumed, scale=alpha
                )
                or not _within_mass_tolerance(
                    cast(float, row["es_consumed_fraction"]), fraction, scale=1.0
                )
                or row["selection_reason"]
                != ("FULL_TAIL_MASS" if fraction == 1.0 else "PROPORTIONAL_BOUNDARY_MASS")
                or any(row[name] != scenario[name] for name in scenario_lineage_fields)
                or (
                    method == "NORMAL_MONTE_CARLO_VALIDATION"
                    and row["source_tail_cluster_id"] is not None
                )
            ):
                raise _error("ADVANCED_ARTIFACT_TAIL_VALUE_MISMATCH", method)
            parent_key = (confidence, tail_set_id, scenario_id)
            parents[parent_key] = row
            small_tail_mappings.append(row.as_mapping())
        if not _within_mass_tolerance(
            math.fsum(cast(float, row["es_consumed_weight"]) for row in rows),
            alpha,
            scale=alpha,
        ):
            raise _error("ADVANCED_ARTIFACT_RISK_RECONCILIATION_FAILED", "tail_mass")

    seen_parents: set[tuple[float, str, str]] = set()
    position_lineage_fields = (
        "calculation_id",
        "attempt_id",
        "model_id",
        "evaluation_method",
        "confidence_level",
        "tail_set_id",
        "scenario_id",
        "original_scenario_weight",
        "es_consumed_weight",
        "es_consumed_fraction",
        "scenario_set_id",
        "valued_scenario_set_id",
        "scenario_valuation_id",
        "fitted_model_id",
        "model_semantic_version",
        "horizon",
        "horizon_sessions",
        "fit_algorithm_id",
        "evaluation_algorithm_id",
        "source_date",
        "scenario_origin_kind",
        "enumeration_index",
        "source_start_session",
        "source_end_session",
        "source_start_schedule_index",
        "source_end_schedule_index",
        "source_tail_cluster_id",
    )
    for parent_key, raw_group in groupby(
        position_rows,
        key=lambda row: (
            cast(float, row["confidence_level"]),
            cast(str, row["tail_set_id"]),
            cast(str, row["scenario_id"]),
        ),
    ):
        child_rows = tuple(raw_group)
        parent = parents.get(parent_key)
        seen_parents.add(parent_key)
        if parent is None or any(
            any(child[name] != parent[name] for name in position_lineage_fields)
            for child in child_rows
        ):
            raise _error("ADVANCED_ARTIFACT_TAIL_LINEAGE_MISMATCH", "tail_position")
        cash = tuple(row for row in child_rows if row["component_type"] == "CASH")
        positions = tuple(row for row in child_rows if row["component_type"] == "POSITION")
        if (
            len(cash) != 1
            or not positions
            or len(child_rows) != len(cash) + len(positions)
            or cash[0]["component_id"] != "USD_CASH"
            or cash[0]["group_id"] != "CASH"
            or cash[0]["signed_pnl"] != 0.0
            or cash[0]["loss"] != 0.0
            or any(row["loss"] != -cast(float, row["signed_pnl"]) for row in child_rows)
        ):
            raise _error("ADVANCED_ARTIFACT_TAIL_VALUE_MISMATCH", "tail_position")
        pnl_total = math.fsum(cast(float, row["signed_pnl"]) for row in child_rows)
        loss_total = math.fsum(cast(float, row["loss"]) for row in child_rows)
        absolute_scale = math.fsum(abs(cast(float, row["loss"])) for row in child_rows)
        if not _within_risk_tolerance(
            pnl_total,
            cast(float, parent["signed_portfolio_pnl"]),
            absolute_scale,
        ) or not _within_risk_tolerance(
            loss_total,
            cast(float, parent["loss"]),
            absolute_scale,
        ):
            raise _error("ADVANCED_ARTIFACT_RISK_RECONCILIATION_FAILED", "tail_position")
    if seen_parents != set(parents):
        raise _error("ADVANCED_ARTIFACT_TAIL_LINEAGE_MISMATCH", "tail_position_parent")
    return small_tail_mappings


def _validate_contribution_rows_exact(
    *,
    method: str,
    diagnostics: Mapping[str, Any],
    risk_rows: Sequence[Mapping[str, object]],
    rows: Sequence[Mapping[str, object]],
) -> None:
    analytical = method in {"ANALYTICAL", "ANALYTICAL_DELTA_T"}
    if method == "NORMAL_MONTE_CARLO_VALIDATION":
        if rows:
            raise _error("ADVANCED_ARTIFACT_CAPABILITY_MISMATCH", "contribution")
        return
    risk_map = _risk_map(risk_rows)
    expected_keys = set(risk_map) if analytical else {key for key in risk_map if key[1] == "ES"}
    measures = _analytical_measure_map(diagnostics) if analytical else {}
    grouped: dict[tuple[float, str], list[Mapping[str, object]]] = defaultdict(list)
    for row in rows:
        key = (cast(float, row["confidence_level"]), cast(str, row["risk_measure"]))
        expected_measure = measures.get(key)
        expected_method = "ANALYTICAL_EULER" if analytical else "SCENARIO_EXACT_TAIL_MASS"
        expected_algorithm = (
            cast(
                str,
                cast(dict[str, Any], diagnostics["payload"])["evaluation_diagnostics"][
                    "contribution_algorithm_id"
                ],
            )
            if analytical
            else "SCENARIO_EXACT_TAIL_MASS_ES_CONTRIBUTION_V1"
        )
        if (
            key not in expected_keys
            or row["portfolio_snapshot_id"] != diagnostics["portfolio_snapshot_id"]
            or row["valuation_origin_id"] != diagnostics["valuation_origin_id"]
            or row["currency"] != "USD"
            or row["amount_unit"] != "USD_ABSOLUTE"
            or row["raw_portfolio_risk"] != risk_map[key]
            or cast(float, row["reconciliation_tolerance"]) < 0.0
            or row["contribution_method"] != expected_method
            or row["contribution_algorithm_id"] != expected_algorithm
            or (
                row["aggregation_dimension"] == "CASH"
                and (
                    row["member_id"] != "USD_CASH"
                    or row["group_id"] != "CASH"
                    or row["signed_loss_contribution"] != 0.0
                )
            )
            or (row["aggregation_dimension"] == "SECTOR" and row["member_id"] != row["group_id"])
            or (
                expected_measure is not None
                and row["reconciliation_tolerance"] != expected_measure["reconciliation_tolerance"]
            )
        ):
            raise _error("ADVANCED_ARTIFACT_CONTRIBUTION_MISMATCH", method)
        grouped[key].append(row)
    if set(grouped) != expected_keys:
        raise _error("ADVANCED_ARTIFACT_RISK_GRID_MISMATCH", "contribution")
    for key, group in grouped.items():
        positions = [row for row in group if row["aggregation_dimension"] == "POSITION"]
        cash = [row for row in group if row["aggregation_dimension"] == "CASH"]
        sectors = [row for row in group if row["aggregation_dimension"] == "SECTOR"]
        represented = {row["group_id"] for row in positions}
        if (
            not positions
            or len({row["member_id"] for row in positions}) != len(positions)
            or len(cash) != 1
            or len(sectors) != len(represented)
            or {row["member_id"] for row in sectors} != represented
        ):
            raise _error("ADVANCED_ARTIFACT_CONTRIBUTION_MISMATCH", "dimensions")
        raw = risk_map[key]
        position_total = math.fsum(
            cast(float, row["signed_loss_contribution"]) for row in (*positions, *cash)
        )
        sector_total = math.fsum(cast(float, row["signed_loss_contribution"]) for row in sectors)
        absolute_scale = math.fsum(
            abs(cast(float, row["signed_loss_contribution"])) for row in positions
        )
        if not _within_risk_tolerance(position_total, raw, absolute_scale) or not (
            _within_risk_tolerance(sector_total, raw, absolute_scale)
        ):
            raise _error("ADVANCED_ARTIFACT_RISK_RECONCILIATION_FAILED", "contribution_total")
        sectors_by_group = {row["member_id"]: row for row in sectors}
        for group_id in represented:
            group_positions = [row for row in positions if row["group_id"] == group_id]
            expected = math.fsum(
                cast(float, row["signed_loss_contribution"]) for row in group_positions
            )
            scale = math.fsum(
                abs(cast(float, row["signed_loss_contribution"])) for row in group_positions
            )
            if not _within_risk_tolerance(
                cast(float, sectors_by_group[group_id]["signed_loss_contribution"]),
                expected,
                scale,
            ):
                raise _error(
                    "ADVANCED_ARTIFACT_RISK_RECONCILIATION_FAILED",
                    "sector_contribution",
                )
        if analytical:
            measure = measures[key]
            expected_positions = {
                cast(str, row["risk_factor_id"]): row
                for row in cast(list[dict[str, Any]], measure["position_contributions"])
            }
            expected_sectors = {
                cast(str, row["group_id"]): row
                for row in cast(list[dict[str, Any]], measure["group_contributions"])
            }
            if (
                {cast(str, row["member_id"]) for row in positions} != set(expected_positions)
                or {cast(str, row["member_id"]) for row in sectors} != set(expected_sectors)
                or any(
                    row["group_id"] != expected_positions[cast(str, row["member_id"])]["group_id"]
                    or row["signed_loss_contribution"]
                    != expected_positions[cast(str, row["member_id"])]["contribution"]
                    for row in positions
                )
                or any(
                    row["signed_loss_contribution"]
                    != expected_sectors[cast(str, row["member_id"])]["contribution"]
                    for row in sectors
                )
            ):
                raise _error("ADVANCED_ARTIFACT_CONTRIBUTION_MISMATCH", "diagnostics")


def _validate_evaluation_rows(
    *,
    result: Mapping[str, Any],
    diagnostics: Mapping[str, Any],
    fit_payload: Mapping[str, Any],
    fit_tables: Mapping[str, AdvancedTable],
    tables: Mapping[str, AdvancedTable],
    fhs_fit_index: _ValidatedFhsFitIndex | None,
) -> None:
    method = cast(str, result["evaluation_method"])
    horizon = cast(str, result["horizon"])
    sessions = cast(int, result["horizon_sessions"])
    common = {
        "calculation_id": result["calculation_id"],
        "attempt_id": result["attempt_id"],
        "model_id": result["model_id"],
        "fitted_model_id": result["fitted_model_id"],
        "model_semantic_version": result["model_semantic_version"],
    }
    expected_eval = {
        "evaluation_method": method,
        "horizon": horizon,
        "horizon_sessions": sessions,
        "fit_algorithm_id": result["fit_algorithm_id"],
        "evaluation_algorithm_id": result["evaluation_algorithm_id"],
    }
    row_lineage = {**common, **expected_eval}

    def rows_for(schema_name: str) -> Iterator[AdvancedTableRow]:
        return _lineage_checked_rows(
            tables[schema_name],
            row_lineage,
            code="ADVANCED_ARTIFACT_ROW_LINEAGE_MISMATCH",
        )

    risk_rows = [row.as_mapping() for row in rows_for("risk-summary")]
    expected_confidences = [0.95, 0.975, 0.99] if sessions == 1 else [0.975, 0.99]
    if [row["confidence_level"] for row in risk_rows] != expected_confidences:
        raise _error("ADVANCED_ARTIFACT_RISK_GRID_MISMATCH", method)
    for risk_row in risk_rows:
        if (
            risk_row["model_result_status"] != result["model_result_status"]
            or risk_row["requested_scenario_count"] != result["requested_scenario_count"]
            or risk_row["observed_scenario_count"] != result["observed_scenario_count"]
            or risk_row["return_snapshot_id"] != diagnostics["return_snapshot_id"]
            or risk_row["portfolio_snapshot_id"] != diagnostics["portfolio_snapshot_id"]
            or risk_row["market_snapshot_id"] != diagnostics["market_snapshot_id"]
            or risk_row["valuation_origin_id"] != diagnostics["valuation_origin_id"]
            or risk_row["currency"] != "USD"
            or risk_row["amount_unit"] != "USD_ABSOLUTE"
            or cast(float, risk_row["current_portfolio_value"]) <= 0.0
            or cast(float, risk_row["gross_market_exposure"]) < 0.0
        ):
            raise _error("ADVANCED_ARTIFACT_RISK_SUMMARY_MISMATCH", method)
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
        "enumeration_policy_id",
        "source_start_session",
        "source_end_session",
        "source_scenario_count",
    )
    if any(row[name] != risk_rows[0][name] for row in risk_rows[1:] for name in invariant_names):
        raise _error("ADVANCED_ARTIFACT_RISK_SUMMARY_MISMATCH", "invariants")
    normal_mc_replication_counts = _validate_precision_projection(
        method=method,
        diagnostics=diagnostics,
        risk_rows=risk_rows,
    )

    analytical = method in {"ANALYTICAL", "ANALYTICAL_DELTA_T"}
    scenarios: dict[str, AdvancedTableRow] = {}
    tail_mappings: list[dict[str, object]] = []
    if analytical:
        if any(
            name in tables for name in ("scenario-pnl", "tail-scenario", "tail-scenario-position")
        ):
            raise _error("ADVANCED_ARTIFACT_CAPABILITY_MISMATCH", "scenario_tables")
        _validate_analytical_summary(result=result, diagnostics=diagnostics, rows=risk_rows)
    else:
        if method == "NORMAL_MONTE_CARLO_VALIDATION":
            scenario_state = _validate_normal_mc_scenario_table(
                result=result,
                diagnostics=diagnostics,
                table=tables["scenario-pnl"],
                row_lineage=row_lineage,
                normal_mc_replication_counts=normal_mc_replication_counts,
            )
            if isinstance(scenario_state, _CompactNormalMCScenarios):
                try:
                    allocations = _validate_scenario_summary(
                        result=result,
                        diagnostics=diagnostics,
                        rows=risk_rows,
                        scenarios=scenario_state,
                    )
                    tail_mappings = _validate_tail_rows_compact(
                        method=method,
                        scenarios=scenario_state,
                        tail_rows=rows_for("tail-scenario"),
                        position_rows=rows_for("tail-scenario-position"),
                        allocations=allocations,
                    )
                except (
                    _FastScenarioValidationMismatch,
                    AdvancedRiskArtifactError,
                    pa.ArrowException,
                    TypeError,
                    ValueError,
                    OverflowError,
                ):
                    scenarios = _validate_scenario_rows_compact(
                        result=result,
                        diagnostics=diagnostics,
                        row_count=len(tables["scenario-pnl"].rows),
                        rows=rows_for("scenario-pnl"),
                        normal_mc_replication_counts=normal_mc_replication_counts,
                    )
                    allocations = _validate_scenario_summary(
                        result=result,
                        diagnostics=diagnostics,
                        rows=risk_rows,
                        scenarios=scenarios,
                    )
                    tail_mappings = _validate_tail_rows_compact(
                        method=method,
                        scenarios=scenarios,
                        tail_rows=rows_for("tail-scenario"),
                        position_rows=rows_for("tail-scenario-position"),
                        allocations=allocations,
                    )
            else:
                scenarios = scenario_state
                allocations = _validate_scenario_summary(
                    result=result,
                    diagnostics=diagnostics,
                    rows=risk_rows,
                    scenarios=scenarios,
                )
                tail_mappings = _validate_tail_rows_compact(
                    method=method,
                    scenarios=scenarios,
                    tail_rows=rows_for("tail-scenario"),
                    position_rows=rows_for("tail-scenario-position"),
                    allocations=allocations,
                )
        else:
            scenarios = _validate_scenario_rows_compact(
                result=result,
                diagnostics=diagnostics,
                row_count=len(tables["scenario-pnl"].rows),
                rows=rows_for("scenario-pnl"),
                normal_mc_replication_counts=normal_mc_replication_counts,
            )
            allocations = _validate_scenario_summary(
                result=result,
                diagnostics=diagnostics,
                rows=risk_rows,
                scenarios=scenarios,
            )
            tail_mappings = _validate_tail_rows_compact(
                method=method,
                scenarios=scenarios,
                tail_rows=rows_for("tail-scenario"),
                position_rows=rows_for("tail-scenario-position"),
                allocations=allocations,
            )

    contribution_rows = (
        [row.as_mapping() for row in rows_for("contribution")] if "contribution" in tables else []
    )
    _validate_contribution_rows_exact(
        method=method,
        diagnostics=diagnostics,
        risk_rows=risk_rows,
        rows=contribution_rows,
    )

    if "scenario-factor-state" in tables:
        _validate_factor_table(
            result=result,
            diagnostics=diagnostics,
            fit_payload=fit_payload,
            fit_tables=fit_tables,
            scenarios=scenarios,
            table=tables["scenario-factor-state"],
            row_lineage=row_lineage,
            fhs_fit_index=fhs_fit_index,
        )
    cluster_rows = (
        [row.as_mapping() for row in rows_for("tail-cluster")] if "tail-cluster" in tables else []
    )
    if cluster_rows:
        _validate_cluster_rows(
            cluster_rows,
            tail_rows=tail_mappings,
            scenarios=scenarios,
            risk_rows=risk_rows,
        )


class _FastFactorValidationMismatch(Exception):
    """Internal signal that delegates exact failure reporting to the row oracle."""


def _fast_factor_require(condition: bool) -> None:
    if not condition:
        raise _FastFactorValidationMismatch


def _arrow_all_true(value: pa.Array | pa.ChunkedArray) -> bool:
    result = pc.all(pc.fill_null(value, False))
    return result.as_py() is True


def _arrow_all_valid_or_null(value: pa.Array | pa.ChunkedArray) -> bool:
    result = pc.all(pc.fill_null(value, True))
    return result.as_py() is True


def _arrow_equals_scalar(value: pa.Array, expected: object) -> bool:
    if expected is None:
        return cast(int, value.null_count) == len(value)
    return _arrow_all_true(pc.equal(value, pa.scalar(expected, type=value.type)))


class _FastScenarioValidationMismatch(Exception):
    """Internal signal that delegates exact failure reporting to the row oracle."""


def _fast_scenario_require(condition: bool) -> None:
    if not condition:
        raise _FastScenarioValidationMismatch


@dataclass(frozen=True, slots=True)
class _CompactNormalMCScenarios:
    """Bounded validated fields needed after the Normal-MC scenario scan."""

    expected_count: int
    expected_weight: float
    replication_counts: tuple[int, ...]
    losses: array[float]
    scenario_vector_ids: pa.ChunkedArray
    scenario_valuation_ids: pa.ChunkedArray
    current_portfolio_value: float
    portfolio_snapshot_id: str
    market_snapshot_id: str
    valuation_origin_id: str
    scenario_set_id: str
    valued_scenario_set_id: str

    def scenario_index(self, scenario_id: str) -> int | None:
        match = _NORMAL_MC_SCENARIO_ID.fullmatch(scenario_id)
        if match is None:
            return None
        replication_index = int(match.group(1))
        within_index = int(match.group(2))
        if (
            replication_index >= len(self.replication_counts)
            or within_index >= self.replication_counts[replication_index]
        ):
            return None
        return sum(self.replication_counts[:replication_index]) + within_index

    def scenario(self, scenario_id: str) -> dict[str, object] | None:
        index = self.scenario_index(scenario_id)
        if index is None or index >= self.expected_count:
            return None
        return {
            "scenario_id": scenario_id,
            "source_date": None,
            "scenario_weight": self.expected_weight,
            "signed_portfolio_pnl": -self.losses[index],
            "loss": self.losses[index],
            "portfolio_snapshot_id": self.portfolio_snapshot_id,
            "market_snapshot_id": self.market_snapshot_id,
            "valuation_origin_id": self.valuation_origin_id,
            "scenario_set_id": self.scenario_set_id,
            "valued_scenario_set_id": self.valued_scenario_set_id,
            "scenario_vector_id": cast(str, self.scenario_vector_ids[index].as_py()),
            "scenario_valuation_id": cast(str, self.scenario_valuation_ids[index].as_py()),
            "scenario_origin_kind": "STOCHASTIC_DRAW",
            "enumeration_index": index,
            "source_start_session": None,
            "source_end_session": None,
            "source_start_schedule_index": None,
            "source_end_schedule_index": None,
        }


def _normal_mc_scenario_id(
    enumeration_index: int,
    replication_counts: tuple[int, ...],
) -> str:
    offset = 0
    for replication_index, count in enumerate(replication_counts):
        if enumeration_index < offset + count:
            return f"rep-{replication_index:04d}/scenario-{enumeration_index - offset:08d}"
        offset += count
    raise _FastScenarioValidationMismatch


def _validate_scenario_batch_structure(
    batch: pa.RecordBatch,
    *,
    row_lineage: Mapping[str, object],
) -> None:
    fields, _, closed = _table_contract("scenario-pnl")
    if len(fields) != batch.num_columns:
        raise _FastScenarioValidationMismatch
    for column_index, (name, type_name, nullable) in enumerate(fields):
        column = batch.column(column_index)
        if not nullable and column.null_count:
            raise _FastScenarioValidationMismatch
        if type_name == "FLOAT64" and not _arrow_all_valid_or_null(pc.is_finite(column)):
            raise _FastScenarioValidationMismatch
        if type_name == "UTF8":
            nonempty = pc.greater(pc.utf8_length(column), pa.scalar(0, type=pa.int32()))
            without_nul = pc.invert(pc.match_substring(column, pattern="\x00"))
            if not _arrow_all_valid_or_null(nonempty) or not _arrow_all_valid_or_null(without_nul):
                raise _FastScenarioValidationMismatch
        accepted = closed.get(name)
        if accepted is not None and not _arrow_all_true(
            pc.is_in(column, value_set=pa.array(accepted, type=column.type))
        ):
            raise _FastScenarioValidationMismatch
    indices = _field_indices("scenario-pnl")
    for name, expected in row_lineage.items():
        if name in indices and not _arrow_equals_scalar(batch.column(indices[name]), expected):
            raise _FastScenarioValidationMismatch


def _validate_normal_mc_scenario_table_fast(
    *,
    result: Mapping[str, Any],
    diagnostics: Mapping[str, Any],
    table: AdvancedTable,
    row_lineage: Mapping[str, object],
    normal_mc_replication_counts: tuple[int, ...] | None,
) -> _CompactNormalMCScenarios:
    if (
        result["evaluation_method"] != "NORMAL_MONTE_CARLO_VALIDATION"
        or type(table.rows) is not _CanonicalParquetRowSequence
        or normal_mc_replication_counts is None
        or len(normal_mc_replication_counts) != 20
    ):
        raise _FastScenarioValidationMismatch
    payload = cast(dict[str, Any], diagnostics["payload"])
    expected_count = payload["total_scenario_count"]
    if (
        type(expected_count) is not int
        or expected_count <= 0
        or len(table.rows) != expected_count
        or sum(normal_mc_replication_counts) != expected_count
    ):
        raise _FastScenarioValidationMismatch
    expected_weight = 1.0 / expected_count
    indices = _field_indices("scenario-pnl")
    losses = array("d")
    vector_chunks: list[pa.Array] = []
    valuation_chunks: list[pa.Array] = []
    current_portfolio_value: float | None = None
    scenario_set_id = cast(str, payload["scenario_set_id"])
    valued_scenario_set_id = cast(str, payload["valued_scenario_set_id"])
    processed = 0
    id_fields = (
        "portfolio_snapshot_id",
        "market_snapshot_id",
        "valuation_origin_id",
        "scenario_set_id",
        "valued_scenario_set_id",
        "scenario_vector_id",
        "scenario_valuation_id",
    )
    for batch in table.rows._iter_batches():
        _validate_scenario_batch_structure(batch, row_lineage=row_lineage)
        batch_count = batch.num_rows
        expected_ids = tuple(
            _normal_mc_scenario_id(index, normal_mc_replication_counts)
            for index in range(processed, processed + batch_count)
        )
        expected_enumeration = pa.array(
            range(processed, processed + batch_count),
            type=pa.int64(),
        )
        current = batch.column(indices["current_portfolio_value"])
        scenario_value = batch.column(indices["scenario_portfolio_value"])
        signed_pnl = batch.column(indices["signed_portfolio_pnl"])
        loss = batch.column(indices["loss"])
        delta = pc.subtract(scenario_value, current)
        difference = pc.abs(pc.subtract(delta, signed_pnl))
        scale = pc.max_element_wise(
            pc.abs(delta),
            pc.abs(signed_pnl),
            pa.scalar(1.0, type=pa.float64()),
        )
        tolerance = pc.multiply(
            scale,
            pa.scalar(256.0 * sys.float_info.epsilon, type=pa.float64()),
        )
        _fast_scenario_require(
            batch.column(indices["scenario_id"]).equals(pa.array(expected_ids, type=pa.string()))
            and batch.column(indices["enumeration_index"]).equals(expected_enumeration)
            and _arrow_equals_scalar(batch.column(indices["scenario_weight"]), expected_weight)
            and _arrow_equals_scalar(
                batch.column(indices["portfolio_snapshot_id"]),
                diagnostics["portfolio_snapshot_id"],
            )
            and _arrow_equals_scalar(
                batch.column(indices["market_snapshot_id"]),
                diagnostics["market_snapshot_id"],
            )
            and _arrow_equals_scalar(
                batch.column(indices["valuation_origin_id"]),
                diagnostics["valuation_origin_id"],
            )
            and _arrow_equals_scalar(batch.column(indices["scenario_set_id"]), scenario_set_id)
            and _arrow_equals_scalar(
                batch.column(indices["valued_scenario_set_id"]),
                valued_scenario_set_id,
            )
            and _arrow_equals_scalar(
                batch.column(indices["scenario_origin_kind"]),
                "STOCHASTIC_DRAW",
            )
            and all(
                _arrow_equals_scalar(batch.column(indices[name]), None)
                for name in (
                    "source_date",
                    "source_start_session",
                    "source_end_session",
                    "source_start_schedule_index",
                    "source_end_schedule_index",
                )
            )
            and _arrow_all_true(pc.greater(current, pa.scalar(0.0, type=pa.float64())))
            and _arrow_all_true(pc.greater_equal(scenario_value, pa.scalar(0.0, type=pa.float64())))
            and _arrow_all_true(pc.equal(signed_pnl, pc.negate(loss)))
            and _arrow_all_true(pc.less_equal(difference, tolerance))
            and all(
                _arrow_all_true(
                    pc.match_substring_regex(
                        batch.column(indices[name]),
                        pattern=r"^sha256-[0-9a-f]{64}$",
                    )
                )
                for name in id_fields
            )
        )
        observed_current = current[0].as_py()
        if type(observed_current) is not float:
            raise _FastScenarioValidationMismatch
        if current_portfolio_value is None:
            current_portfolio_value = observed_current
        _fast_scenario_require(_arrow_equals_scalar(current, current_portfolio_value))
        losses.extend(cast(list[float], loss.to_pylist()))
        vector_chunks.append(batch.column(indices["scenario_vector_id"]))
        valuation_chunks.append(batch.column(indices["scenario_valuation_id"]))
        processed += batch_count
    _fast_scenario_require(
        processed == expected_count
        and len(losses) == expected_count
        and current_portfolio_value is not None
        and _within_mass_tolerance(
            math.fsum(expected_weight for _ in range(expected_count)),
            1.0,
            scale=1.0,
        )
    )
    vectors = pa.chunked_array(vector_chunks, type=pa.string())
    valuations = pa.chunked_array(valuation_chunks, type=pa.string())
    _fast_scenario_require(
        pc.count_distinct(vectors).as_py() == expected_count
        and pc.count_distinct(valuations).as_py() == expected_count
    )
    valued_payload: dict[str, object] = {
        "market_scenario_set_id": scenario_set_id,
        "portfolio_snapshot_id": diagnostics["portfolio_snapshot_id"],
        "scenario_valuation_ids": valuations.to_pylist(),
        "stream_plan_id": payload["stream_plan_id"],
        "valuation_origin_id": diagnostics["valuation_origin_id"],
    }
    _fast_scenario_require(_content_id("sha256-", valued_payload) == valued_scenario_set_id)
    return _CompactNormalMCScenarios(
        expected_count=expected_count,
        expected_weight=expected_weight,
        replication_counts=normal_mc_replication_counts,
        losses=losses,
        scenario_vector_ids=vectors,
        scenario_valuation_ids=valuations,
        current_portfolio_value=cast(float, current_portfolio_value),
        portfolio_snapshot_id=cast(str, diagnostics["portfolio_snapshot_id"]),
        market_snapshot_id=cast(str, diagnostics["market_snapshot_id"]),
        valuation_origin_id=cast(str, diagnostics["valuation_origin_id"]),
        scenario_set_id=scenario_set_id,
        valued_scenario_set_id=valued_scenario_set_id,
    )


def _validate_normal_mc_scenario_table(
    *,
    result: Mapping[str, Any],
    diagnostics: Mapping[str, Any],
    table: AdvancedTable,
    row_lineage: Mapping[str, object],
    normal_mc_replication_counts: tuple[int, ...] | None,
) -> dict[str, AdvancedTableRow] | _CompactNormalMCScenarios:
    try:
        return _validate_normal_mc_scenario_table_fast(
            result=result,
            diagnostics=diagnostics,
            table=table,
            row_lineage=row_lineage,
            normal_mc_replication_counts=normal_mc_replication_counts,
        )
    except (
        _FastScenarioValidationMismatch,
        AdvancedRiskArtifactError,
        pa.ArrowException,
        TypeError,
        ValueError,
        OverflowError,
    ):
        return _validate_scenario_rows_compact(
            result=result,
            diagnostics=diagnostics,
            row_count=len(table.rows),
            rows=_lineage_checked_rows(
                table,
                row_lineage,
                code="ADVANCED_ARTIFACT_ROW_LINEAGE_MISMATCH",
            ),
            normal_mc_replication_counts=normal_mc_replication_counts,
        )


def _compact_weighted_var_boundaries(
    scenarios: _CompactNormalMCScenarios,
    *,
    confidences: Sequence[float],
) -> dict[float, tuple[float, float, float, float]]:
    ordered_confidences = tuple(sorted(confidences))
    _fast_scenario_require(
        bool(ordered_confidences)
        and len(set(ordered_confidences)) == len(ordered_confidences)
        and all(0.0 < confidence < 1.0 for confidence in ordered_confidences)
    )
    ordered_indices = sorted(
        range(scenarios.expected_count),
        key=lambda index: (scenarios.losses[index], index),
    )
    output: dict[float, tuple[float, float, float, float]] = {}
    total = 0.0
    compensation = 0.0
    confidence_index = 0
    start = 0
    while start < len(ordered_indices) and confidence_index < len(ordered_confidences):
        loss = scenarios.losses[ordered_indices[start]]
        end = start + 1
        while end < len(ordered_indices) and scenarios.losses[ordered_indices[end]] == loss:
            end += 1
        group_weight = math.fsum(scenarios.expected_weight for _ in range(start, end))
        mass_before = total + compensation
        combined = total + group_weight
        if abs(total) >= abs(group_weight):
            compensation += (total - combined) + group_weight
        else:
            compensation += (group_weight - combined) + total
        total = combined
        mass_after = total + compensation
        _fast_scenario_require(math.isfinite(mass_after))
        while (
            confidence_index < len(ordered_confidences)
            and mass_after >= ordered_confidences[confidence_index]
        ):
            confidence = ordered_confidences[confidence_index]
            output[confidence] = (loss, group_weight, mass_before, mass_after)
            confidence_index += 1
        start = end
    _fast_scenario_require(len(output) == len(ordered_confidences))
    return output


def _compact_scenario_tail_allocations(
    *,
    confidence: float,
    boundary_loss: float,
    scenarios: _CompactNormalMCScenarios,
) -> tuple[dict[str, float], float, float, float]:
    alpha = 1.0 - confidence
    worse = [index for index, loss in enumerate(scenarios.losses) if loss > boundary_loss]
    boundary = [index for index, loss in enumerate(scenarios.losses) if loss == boundary_loss]
    _fast_scenario_require(bool(boundary))
    worse_mass = math.fsum(scenarios.expected_weight for _ in worse)
    boundary_mass = math.fsum(scenarios.expected_weight for _ in boundary)
    remaining = alpha - worse_mass
    consumed_boundary_mass = min(boundary_mass, remaining)
    fraction = consumed_boundary_mass / boundary_mass
    _fast_scenario_require(
        0.0 < fraction <= 1.0
        and _within_mass_tolerance(
            worse_mass + consumed_boundary_mass,
            alpha,
            scale=alpha,
        )
    )
    allocations = {
        _normal_mc_scenario_id(index, scenarios.replication_counts): scenarios.expected_weight
        for index in worse
    }
    allocations.update(
        {
            _normal_mc_scenario_id(index, scenarios.replication_counts): (
                scenarios.expected_weight * fraction
            )
            for index in boundary
        }
    )
    return allocations, alpha, boundary_mass, fraction


def _validate_normal_mc_scenario_summary_fast(
    *,
    result: Mapping[str, Any],
    diagnostics: Mapping[str, Any],
    rows: Sequence[Mapping[str, object]],
    scenarios: _CompactNormalMCScenarios,
) -> dict[tuple[float, str], dict[str, float]]:
    _fast_scenario_require(result["evaluation_method"] == "NORMAL_MONTE_CARLO_VALIDATION")
    boundaries = _compact_weighted_var_boundaries(
        scenarios,
        confidences=tuple(cast(float, row["confidence_level"]) for row in rows),
    )
    tail_allocations: dict[tuple[float, str], dict[str, float]] = {}
    var_availability = cast(dict[str, Any], result["capabilities"])["var_contributions"]["state"]
    es_availability = cast(dict[str, Any], result["capabilities"])["es_contributions"]["state"]
    tail_availability = cast(dict[str, Any], result["capabilities"])["empirical_tail"]["state"]
    for row in rows:
        confidence = cast(float, row["confidence_level"])
        boundary_loss, boundary_mass, lower_mass, cumulative_mass_after = boundaries[confidence]
        es_expected = confidence == 0.975 or (
            confidence == 0.99 and result["horizon_sessions"] == 1
        )
        empirical_fields = (
            row["var_boundary_loss"],
            row["var_boundary_group_weight"],
            row["var_cumulative_mass_before"],
            row["var_cumulative_mass_after"],
            row["weight_normalization_id"],
            row["original_weight_total"],
            row["weight_normalization_factor"],
        )
        _fast_scenario_require(
            row["analytical"] is False
            and row["validation_only"] is True
            and row["total_scenario_count"] == scenarios.expected_count
            and row["current_portfolio_value"] == scenarios.current_portfolio_value
            and row["var_available"] is True
            and row["var_algorithm_id"] == "WEIGHTED_EMPIRICAL_INVERSE_CDF_V1"
            and row["raw_var"] == boundary_loss
            and row["public_var"] == max(0.0, boundary_loss)
            and _all_present(empirical_fields)
            and row["var_boundary_loss"] == boundary_loss
            and _within_mass_tolerance(
                cast(float, row["var_boundary_group_weight"]),
                boundary_mass,
                scale=1.0,
            )
            and _within_mass_tolerance(
                cast(float, row["var_cumulative_mass_before"]),
                lower_mass,
                scale=1.0,
            )
            and _within_mass_tolerance(
                cast(float, row["var_cumulative_mass_after"]),
                cumulative_mass_after,
                scale=1.0,
            )
            and row["weight_normalization_id"] == "EXPLICIT_WEIGHT_NORMALIZATION_V1"
            and row["original_weight_total"] == 1.0
            and row["weight_normalization_factor"] == 1.0
            and row["es_available"] == es_expected
            and row["var_contribution_availability"] == var_availability
            and row["es_contribution_availability"]
            == (es_availability if es_expected else "NOT_APPLICABLE")
            and row["tail_availability"] == tail_availability
            and row["scenario_set_id"] == scenarios.scenario_set_id
            and row["valued_scenario_set_id"] == scenarios.valued_scenario_set_id
            and _all_none(
                (
                    row["enumeration_policy_id"],
                    row["source_start_session"],
                    row["source_end_session"],
                    row["source_scenario_count"],
                    row["var_effective_tail_count"],
                    row["var_distinct_source_cluster_count"],
                    row["var_source_concentration"],
                    row["es_distinct_source_cluster_count"],
                    row["es_source_concentration"],
                )
            )
        )
        if es_expected:
            es_boundary = row["es_boundary_loss"]
            _fast_scenario_require(type(es_boundary) is float)
            allocations, alpha, _, fraction = _compact_scenario_tail_allocations(
                confidence=confidence,
                boundary_loss=cast(float, es_boundary),
                scenarios=scenarios,
            )
            tail_es = (
                math.fsum(
                    scenarios.losses[cast(int, scenarios.scenario_index(scenario_id))] * weight
                    for scenario_id, weight in allocations.items()
                )
                / alpha
            )
            _fast_scenario_require(
                row["es_algorithm_id"] == "WEIGHTED_EXACT_TAIL_MASS_ES_V1"
                and type(row["raw_es"]) is float
                and _within_risk_tolerance(row["raw_es"], tail_es)
                and row["public_es"] == max(0.0, row["raw_es"])
                and _within_mass_tolerance(
                    cast(float, row["es_consumed_tail_mass"]),
                    alpha,
                    scale=alpha,
                )
                and _within_mass_tolerance(
                    cast(float, row["es_effective_tail_count"]),
                    alpha / scenarios.expected_weight,
                    scale=alpha / scenarios.expected_weight,
                )
                and _within_mass_tolerance(
                    cast(float, row["es_boundary_consumed_fraction"]),
                    fraction,
                    scale=1.0,
                )
            )
            tail_set = f"tail-set-es-{int(round(confidence * 10_000)):05d}"
            tail_allocations[(confidence, tail_set)] = allocations
        else:
            _fast_scenario_require(
                _all_none(
                    (
                        row["es_algorithm_id"],
                        row["raw_es"],
                        row["public_es"],
                        row["es_consumed_tail_mass"],
                        row["es_effective_tail_count"],
                        row["es_boundary_loss"],
                        row["es_boundary_consumed_fraction"],
                        row["es_distinct_source_cluster_count"],
                        row["es_source_concentration"],
                    )
                )
            )
    return tail_allocations


def _scenario_for_tail(
    scenarios: Mapping[str, AdvancedTableRow] | _CompactNormalMCScenarios,
    scenario_id: str,
) -> AdvancedTableRow | Mapping[str, object] | None:
    if isinstance(scenarios, _CompactNormalMCScenarios):
        return scenarios.scenario(scenario_id)
    return scenarios.get(scenario_id)


_FactorScenarioGroup: TypeAlias = pa.RecordBatch | pa.Table


def _factor_group_columns(group: _FactorScenarioGroup) -> tuple[pa.Array, ...]:
    """Expose one scenario's columns without copying the common single-batch slice."""

    if isinstance(group, pa.RecordBatch):
        return tuple(group.columns)
    columns: list[pa.Array] = []
    for column in group.columns:
        _fast_factor_require(column.num_chunks == 1)
        columns.append(column.chunk(0))
    return tuple(columns)


def _combine_factor_group_parts(parts: Sequence[pa.RecordBatch]) -> pa.Table:
    """Materialize only a scenario that genuinely crosses a physical batch boundary."""

    _fast_factor_require(len(parts) > 1)
    return pa.Table.from_batches(parts).combine_chunks()


def _factor_group_from_parts(parts: Sequence[pa.RecordBatch]) -> _FactorScenarioGroup:
    _fast_factor_require(bool(parts))
    if len(parts) == 1:
        return parts[0]
    return _combine_factor_group_parts(parts)


def _validate_factor_batch_structure(
    batch: pa.RecordBatch,
    *,
    row_lineage: Mapping[str, object],
) -> None:
    fields, _, closed = _table_contract("scenario-factor-state")
    if len(fields) != batch.num_columns:
        raise _FastFactorValidationMismatch
    for column_index, (name, type_name, nullable) in enumerate(fields):
        column = batch.column(column_index)
        if not nullable and column.null_count:
            raise _FastFactorValidationMismatch
        if type_name == "FLOAT64" and not _arrow_all_valid_or_null(pc.is_finite(column)):
            raise _FastFactorValidationMismatch
        accepted = closed.get(name)
        if type_name == "UTF8" and name not in row_lineage and accepted is None:
            # Exact lineage equality and closed-token membership already reject empty
            # and NUL-bearing values, so avoid scanning those large columns twice.
            nonempty = pc.greater(pc.utf8_length(column), pa.scalar(0, type=pa.int32()))
            without_nul = pc.invert(pc.match_substring(column, pattern="\x00"))
            if not _arrow_all_valid_or_null(nonempty) or not _arrow_all_valid_or_null(without_nul):
                raise _FastFactorValidationMismatch
        if accepted is not None and not _arrow_all_true(
            pc.is_in(column, value_set=pa.array(accepted, type=column.type))
        ):
            raise _FastFactorValidationMismatch
    indices = _field_indices("scenario-factor-state")
    for name, expected in row_lineage.items():
        if name in indices and not _arrow_equals_scalar(batch.column(indices[name]), expected):
            raise _FastFactorValidationMismatch


def _iter_factor_scenario_groups(
    rows: _CanonicalParquetRowSequence,
    *,
    row_lineage: Mapping[str, object],
) -> Iterator[tuple[str, _FactorScenarioGroup]]:
    """Yield bounded complete scenario groups across row-group and part boundaries."""

    scenario_index = _field_indices("scenario-factor-state")["scenario_id"]
    pending_id: str | None = None
    pending: list[pa.RecordBatch] = []
    for batch in rows._iter_batches():
        _validate_factor_batch_structure(batch, row_lineage=row_lineage)
        encoded = pc.run_end_encode(batch.column(scenario_index))
        run_ends = encoded.run_ends.to_pylist()
        run_values = encoded.values.to_pylist()
        start = 0
        last_run_index = len(run_values) - 1
        for run_index, (end, raw_scenario_id) in enumerate(zip(run_ends, run_values, strict=True)):
            if type(raw_scenario_id) is not str:
                raise _FastFactorValidationMismatch
            scenario_id = raw_scenario_id
            if pending_id is not None and scenario_id != pending_id:
                _fast_factor_require(bool(pending))
                yield pending_id, _factor_group_from_parts(pending)
                pending_id = None
                pending = []
            if pending_id is None:
                pending_id = scenario_id
            pending.append(batch.slice(start, end - start))
            start = end
            if run_index != last_run_index:
                yield pending_id, _factor_group_from_parts(pending)
                pending_id = None
                pending = []
    if pending_id is not None:
        _fast_factor_require(bool(pending))
        yield pending_id, _factor_group_from_parts(pending)


def _validate_factor_table_fast(
    *,
    result: Mapping[str, Any],
    diagnostics: Mapping[str, Any],
    fit_payload: Mapping[str, Any],
    scenarios: Mapping[str, AdvancedTableRow],
    table: AdvancedTable,
    row_lineage: Mapping[str, object],
    fhs_fit_index: _ValidatedFhsFitIndex | None,
) -> None:
    if type(table.rows) is not _CanonicalParquetRowSequence:
        raise _FastFactorValidationMismatch
    rows = table.rows
    method = cast(str, result["evaluation_method"])
    horizon = cast(str, result["horizon"])
    sessions = cast(int, result["horizon_sessions"])
    request = cast(dict[str, Any], fit_payload["fit_request_identity"])
    factors = tuple(cast(list[str], request["ordered_risk_factor_ids"]))
    _fast_factor_require(bool(factors))
    selected_source_sessions = tuple(
        date.fromisoformat(value) for value in cast(list[str], request["selected_return_dates"])
    )
    selected_source_indices = _absolute_schedule_indices(
        tuple(cast(list[str], request["selected_return_dates"]))
    )
    is_fhs = method in {
        "DETERMINISTIC_FILTERED_HISTORICAL_1D",
        "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
    }
    expected_origin = {
        "EMPIRICAL_HISTORICAL": "OBSERVED_RETURN_ROW",
        "DIRECT_HISTORICAL_10D_CONTROL": "OBSERVED_RETURN_BLOCK",
        "DETERMINISTIC_FILTERED_HISTORICAL_1D": "NORMALIZED_RESIDUAL_ROW",
        "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D": "NORMALIZED_RESIDUAL_BLOCK",
    }.get(method)
    _fast_factor_require(expected_origin is not None)
    factor_fit_states: dict[str, dict[str, Any]] = {}
    if is_fhs:
        state = cast(dict[str, Any], fit_payload["fitted_state"])
        aligned = cast(dict[str, Any], state["aligned_residual_state"])
        factor_fit_states = {
            cast(str, row["risk_factor_id"]): row
            for row in cast(list[dict[str, Any]], state["ordered_factor_fit_states"])
        }
        _fast_factor_require(
            fhs_fit_index is not None
            and fhs_fit_index.fitted_model_id == result["fitted_model_id"]
            and fhs_fit_index.ordered_risk_factor_ids == factors
            and tuple(cast(list[str], aligned["ordered_risk_factor_ids"])) == factors
        )
        assert fhs_fit_index is not None
        selected_source_sessions = fhs_fit_index.source_sessions
        selected_source_indices = fhs_fit_index.source_schedule_indices
    else:
        _fast_factor_require(fhs_fit_index is None)
    expected_scenario_count = (
        len(selected_source_sessions)
        if sessions == 1
        else len(selected_source_sessions) - sessions + 1
    )
    factor_count = len(factors)
    _fast_factor_require(
        expected_scenario_count > 0
        and len(scenarios) == expected_scenario_count
        and sorted(cast(int, row["enumeration_index"]) for row in scenarios.values())
        == list(range(expected_scenario_count))
        and (sessions != 10 or len(selected_source_sessions) == 1250)
        and len(rows) == expected_scenario_count * sessions * factor_count
    )

    group_row_count = sessions * factor_count
    repeated_step_take_indices = pa.array(
        array(
            "q",
            (step_index for step_index in range(sessions) for _ in range(factor_count)),
        ),
        type=pa.int64(),
    )
    factor_take_indices = pa.array(
        array(
            "q",
            (factor_index for _ in range(sessions) for factor_index in range(factor_count)),
        ),
        type=pa.int64(),
    )
    step_start_take_indices = pa.array(
        array("q", (step_index * factor_count for step_index in range(sessions))),
        type=pa.int64(),
    )
    factor_pattern = pc.take(pa.array(factors, type=pa.string()), factor_take_indices)
    step_pattern = pc.add(
        repeated_step_take_indices,
        pa.scalar(1, type=pa.int64()),
    )
    selected_source_session_values = pa.array(selected_source_sessions, type=pa.date32())
    selected_source_index_values = pa.array(selected_source_indices, type=pa.int64())
    fhs_source_row_id_values = (
        pa.array(fhs_fit_index.normalized_residual_row_ids, type=pa.string())
        if fhs_fit_index is not None
        else None
    )
    factor_field_indices = _field_indices("scenario-factor-state")
    entries: list[dict[str, object]] = []
    expected_group_ids = tuple(sorted(scenarios))
    observed_group_ids: list[str] = []
    for scenario_id, group in _iter_factor_scenario_groups(rows, row_lineage=row_lineage):
        observed_group_ids.append(scenario_id)
        scenario = scenarios.get(scenario_id)
        _fast_factor_require(scenario is not None and group.num_rows == group_row_count)
        assert scenario is not None
        group_columns = _factor_group_columns(group)
        scenario_id_values = group_columns[factor_field_indices["scenario_id"]]
        scenario_set_id_values = group_columns[factor_field_indices["scenario_set_id"]]
        scenario_vector_id_values = group_columns[factor_field_indices["scenario_vector_id"]]
        enumeration_index_values = group_columns[factor_field_indices["enumeration_index"]]
        scenario_weight_values = group_columns[factor_field_indices["scenario_weight"]]
        step_index_values = group_columns[factor_field_indices["step_index"]]
        risk_factor_id_values = group_columns[factor_field_indices["risk_factor_id"]]
        source_session_values = group_columns[factor_field_indices["source_session"]]
        source_schedule_index_values = group_columns[factor_field_indices["source_schedule_index"]]
        source_row_id_values = group_columns[factor_field_indices["source_row_id"]]
        source_value_kind_values = group_columns[factor_field_indices["source_value_kind"]]
        source_value_values = group_columns[factor_field_indices["source_value"]]
        generated_step_values = group_columns[factor_field_indices["generated_step_log_return"]]
        variance_before_values = group_columns[factor_field_indices["conditional_variance_before"]]
        variance_after_values = group_columns[factor_field_indices["conditional_variance_after"]]
        terminal_factor_values = group_columns[factor_field_indices["terminal_factor_log_return"]]
        recursion_policy_values = group_columns[factor_field_indices["recursion_policy_id"]]
        enumeration_index = cast(int, scenario["enumeration_index"])
        expected_sessions = selected_source_sessions[
            enumeration_index : enumeration_index + sessions
        ]
        expected_indices = selected_source_indices[enumeration_index : enumeration_index + sessions]
        expected_session_values = pc.take(
            selected_source_session_values.slice(enumeration_index, sessions),
            repeated_step_take_indices,
        )
        expected_index_values = pc.take(
            selected_source_index_values.slice(enumeration_index, sessions),
            repeated_step_take_indices,
        )
        expected_scenario_id = (
            f"historical/date-{expected_sessions[0].isoformat()}"
            if method == "EMPIRICAL_HISTORICAL"
            else (
                f"fhs-1d-{expected_sessions[0].isoformat()}"
                if method == "DETERMINISTIC_FILTERED_HISTORICAL_1D"
                else (
                    "fhs-10d"
                    if method == "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D"
                    else "direct-hs-10d"
                )
                + f"-{expected_sessions[0].isoformat()}--{expected_sessions[-1].isoformat()}"
            )
        )
        _fast_factor_require(
            scenario_id == expected_scenario_id
            and scenario["scenario_origin_kind"] == expected_origin
            and scenario["source_start_session"] == expected_sessions[0]
            and scenario["source_end_session"] == expected_sessions[-1]
            and scenario["source_start_schedule_index"] == expected_indices[0]
            and scenario["source_end_schedule_index"] == expected_indices[-1]
            and _arrow_equals_scalar(scenario_id_values, scenario_id)
            and step_index_values.equals(step_pattern)
            and risk_factor_id_values.equals(factor_pattern)
            and _arrow_equals_scalar(scenario_set_id_values, scenario["scenario_set_id"])
            and _arrow_equals_scalar(
                scenario_vector_id_values,
                scenario["scenario_vector_id"],
            )
            and _arrow_equals_scalar(enumeration_index_values, enumeration_index)
            and _arrow_equals_scalar(scenario_weight_values, scenario["scenario_weight"])
            and source_session_values.equals(expected_session_values)
            and source_schedule_index_values.equals(expected_index_values)
            and _arrow_equals_scalar(
                source_value_kind_values,
                "NORMALIZED_RESIDUAL" if is_fhs else "OBSERVED_LOG_RETURN",
            )
        )

        if is_fhs:
            assert fhs_fit_index is not None
            assert fhs_source_row_id_values is not None
            source_row_ids = fhs_fit_index.normalized_residual_row_ids[
                enumeration_index : enumeration_index + sessions
            ]
            expected_source_row_id_values = fhs_source_row_id_values.slice(
                enumeration_index,
                sessions,
            )
            residual_rows = fhs_fit_index.normalized_residual_matrix[
                enumeration_index : enumeration_index + sessions
            ]
            _fast_factor_require(
                len(source_row_ids) == sessions
                and len(residual_rows) == sessions
                and all(len(row) == factor_count for row in residual_rows)
            )
        else:
            expected_source_row_id_values = pc.take(
                source_row_id_values,
                step_start_take_indices,
            )
            source_row_ids = tuple(cast(list[str], expected_source_row_id_values.to_pylist()))
            _fast_factor_require(
                all(_SHA256_ID.fullmatch(value) is not None for value in source_row_ids)
            )
            residual_rows = ()
        _fast_factor_require(
            source_row_id_values.equals(
                pc.take(expected_source_row_id_values, repeated_step_take_indices)
            )
        )

        source_values = cast(list[float], source_value_values.to_pylist())
        generated = cast(
            list[float],
            generated_step_values.to_pylist(),
        )
        before_values = cast(
            list[float | None],
            variance_before_values.to_pylist(),
        )
        after_values = cast(
            list[float | None],
            variance_after_values.to_pylist(),
        )
        recursion_values = cast(
            list[str | None],
            recursion_policy_values.to_pylist(),
        )
        if is_fhs:
            current_variances = [
                cast(float, factor_fit_states[factor]["one_step_forecast_variance"])
                for factor in factors
            ]
            expected_source_values: list[float] = []
            expected_before: list[float] = []
            expected_generated: list[float] = []
            expected_after: list[float | None] = []
            expected_recursion: list[str | None] = []
            for residual_row in residual_rows:
                for factor_index, residual in enumerate(residual_row):
                    factor = factors[factor_index]
                    before = current_variances[factor_index]
                    generated_value = residual * math.sqrt(before)
                    after: float | None = None
                    recursion: str | None = None
                    if sessions == 10:
                        square = generated_value * generated_value
                        factor_fit = factor_fit_states[factor]
                        after = (
                            cast(float, factor_fit["omega"])
                            + cast(float, factor_fit["alpha"]) * square
                            + (
                                cast(float, factor_fit["gamma"]) * square
                                if generated_value < 0.0
                                else 0.0
                            )
                            + cast(float, factor_fit["beta"]) * before
                        )
                        recursion = "GJR_GARCH_RECURSIVE_VARIANCE_10D_V1"
                        current_variances[factor_index] = after
                    expected_source_values.append(residual)
                    expected_before.append(before)
                    expected_generated.append(generated_value)
                    expected_after.append(after)
                    expected_recursion.append(recursion)
            _fast_factor_require(
                source_values == expected_source_values
                and before_values == expected_before
                and generated == expected_generated
                and after_values == expected_after
                and recursion_values == expected_recursion
            )
        else:
            _fast_factor_require(
                source_values == generated
                and all(value is None for value in before_values)
                and all(value is None for value in after_values)
                and all(value is None for value in recursion_values)
            )

        terminal = [
            math.fsum(generated[(step * factor_count) + factor_index] for step in range(sessions))
            for factor_index in range(factor_count)
        ]
        expected_terminal = pc.take(
            pa.array(terminal, type=pa.float64()),
            factor_take_indices,
        )
        _fast_factor_require(terminal_factor_values.equals(expected_terminal))
        variance_path: list[dict[str, object]] | None = [] if is_fhs else None
        if variance_path is not None:
            for flat_index in range(group.num_rows):
                step_index = flat_index // factor_count
                factor_index = flat_index % factor_count
                variance_path.append(
                    {
                        "conditional_variance_after": after_values[flat_index],
                        "conditional_variance_before": before_values[flat_index],
                        "generated_step_log_return": generated[flat_index],
                        "normalized_residual": source_values[flat_index],
                        "recursion_policy_id": recursion_values[flat_index],
                        "risk_factor_id": factors[factor_index],
                        "source_row_id": source_row_ids[step_index],
                        "source_schedule_index": expected_indices[step_index],
                        "source_session": expected_sessions[step_index],
                        "step_index": step_index + 1,
                    }
                )
        vector_payload = {
            "child_calculation_id": result["calculation_id"],
            "enumeration_index": scenario["enumeration_index"],
            "evaluation_algorithm_id": result["evaluation_algorithm_id"],
            "evaluation_method": method,
            "fitted_model_id": result["fitted_model_id"],
            "horizon": horizon,
            "model_id": result["model_id"],
            "ordered_fhs_variance_path": variance_path,
            "ordered_joint_log_returns": terminal,
            "ordered_risk_factor_ids": list(factors),
            "ordered_source_row_ids": list(source_row_ids),
            "ordered_source_session_ids": list(expected_sessions),
            "return_snapshot_id": diagnostics["return_snapshot_id"],
            "scenario_id": scenario_id,
            "scenario_vector_identity_schema_version": "2.0",
        }
        _fast_factor_require(
            _content_id("sha256-", vector_payload) == scenario["scenario_vector_id"]
        )
        entries.append(
            {
                "enumeration_index": scenario["enumeration_index"],
                "ordered_source_row_ids": list(source_row_ids),
                "ordered_source_session_ids": list(expected_sessions),
                "scenario_id": scenario_id,
                "scenario_vector_id": scenario["scenario_vector_id"],
                "weight": scenario["scenario_weight"],
            }
        )
    _fast_factor_require(tuple(observed_group_ids) == expected_group_ids)
    entries.sort(key=lambda row: cast(int, row["enumeration_index"]))
    payload = cast(dict[str, Any], diagnostics["payload"])
    scenario_set_payload = {
        "child_calculation_id": result["calculation_id"],
        "enumeration_policy_id": payload["enumeration_policy_id"],
        "evaluation_algorithm_id": result["evaluation_algorithm_id"],
        "evaluation_method": method,
        "fitted_model_id": result["fitted_model_id"],
        "horizon": horizon,
        "model_id": result["model_id"],
        "ordered_risk_factor_ids": list(factors),
        "ordered_scenarios": entries,
        "return_snapshot_id": diagnostics["return_snapshot_id"],
        "scenario_set_identity_schema_version": "2.0",
        "weight_policy_id": payload["weight_policy_id"],
    }
    expected_set = _content_id("sha256-", scenario_set_payload)
    _fast_factor_require(
        expected_set == payload["scenario_set_id"]
        and all(row["scenario_set_id"] == expected_set for row in scenarios.values())
    )


def _validate_factor_table(
    *,
    result: Mapping[str, Any],
    diagnostics: Mapping[str, Any],
    fit_payload: Mapping[str, Any],
    fit_tables: Mapping[str, AdvancedTable],
    scenarios: Mapping[str, AdvancedTableRow],
    table: AdvancedTable,
    row_lineage: Mapping[str, object],
    fhs_fit_index: _ValidatedFhsFitIndex | None,
) -> None:
    try:
        _validate_factor_table_fast(
            result=result,
            diagnostics=diagnostics,
            fit_payload=fit_payload,
            scenarios=scenarios,
            table=table,
            row_lineage=row_lineage,
            fhs_fit_index=fhs_fit_index,
        )
        return
    except _FastFactorValidationMismatch:
        pass
    _validate_factor_rows_rowwise(
        result=result,
        diagnostics=diagnostics,
        fit_payload=fit_payload,
        fit_tables=fit_tables,
        scenarios=scenarios,
        rows=_lineage_checked_rows(
            table,
            row_lineage,
            code="ADVANCED_ARTIFACT_ROW_LINEAGE_MISMATCH",
        ),
    )


def _validate_factor_rows_rowwise(
    *,
    result: Mapping[str, Any],
    diagnostics: Mapping[str, Any],
    fit_payload: Mapping[str, Any],
    fit_tables: Mapping[str, AdvancedTable],
    scenarios: Mapping[str, AdvancedTableRow],
    rows: Iterable[AdvancedTableRow],
) -> None:
    method = cast(str, result["evaluation_method"])
    horizon = cast(str, result["horizon"])
    sessions = cast(int, result["horizon_sessions"])
    request = cast(dict[str, Any], fit_payload["fit_request_identity"])
    factors = cast(list[str], request["ordered_risk_factor_ids"])
    selected_source_sessions = tuple(
        date.fromisoformat(value) for value in cast(list[str], request["selected_return_dates"])
    )
    selected_source_indices = _absolute_schedule_indices(
        tuple(cast(list[str], request["selected_return_dates"]))
    )
    is_fhs = method in {
        "DETERMINISTIC_FILTERED_HISTORICAL_1D",
        "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
    }
    expected_origin = {
        "EMPIRICAL_HISTORICAL": "OBSERVED_RETURN_ROW",
        "DIRECT_HISTORICAL_10D_CONTROL": "OBSERVED_RETURN_BLOCK",
        "DETERMINISTIC_FILTERED_HISTORICAL_1D": "NORMALIZED_RESIDUAL_ROW",
        "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D": "NORMALIZED_RESIDUAL_BLOCK",
    }[method]
    factor_fit_states: dict[str, dict[str, Any]] = {}
    fit_source_points: dict[tuple[date, int, str], AdvancedTableRow] = {}
    if is_fhs:
        state = cast(dict[str, Any], fit_payload["fitted_state"])
        aligned = cast(dict[str, Any], state["aligned_residual_state"])
        selected_source_sessions = tuple(
            date.fromisoformat(value)
            for value in cast(list[str], aligned["ordered_source_sessions"])
        )
        selected_source_indices = tuple(cast(list[int], aligned["ordered_source_schedule_indices"]))
        factor_fit_states = {
            cast(str, row["risk_factor_id"]): row
            for row in cast(list[dict[str, Any]], state["ordered_factor_fit_states"])
        }
        fit_state_table = fit_tables.get("conditional-volatility-state")
        if fit_state_table is None:
            raise _error("ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH", "fit_state_table")
        fit_source_points = {
            (
                cast(date, row["source_session"]),
                cast(int, row["source_schedule_index"]),
                cast(str, row["risk_factor_id"]),
            ): row
            for row in fit_state_table.rows
        }
    expected_scenario_count = (
        len(selected_source_sessions)
        if sessions == 1
        else len(selected_source_sessions) - sessions + 1
    )
    if (
        expected_scenario_count <= 0
        or len(scenarios) != expected_scenario_count
        or sorted(cast(int, row["enumeration_index"]) for row in scenarios.values())
        != list(range(expected_scenario_count))
        or (sessions == 10 and len(selected_source_sessions) != 1250)
    ):
        raise _error("ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH", "source_window")
    entries: list[dict[str, object]] = []
    seen_scenario_ids: set[str] = set()
    for scenario_id, raw_group in groupby(
        rows,
        key=lambda row: cast(str, row["scenario_id"]),
    ):
        scenario_rows = tuple(raw_group)
        seen_scenario_ids.add(scenario_id)
        scenario = scenarios.get(scenario_id)
        if scenario is None:
            raise _error("ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH", "scenario_ids")
        enumeration_index = cast(int, scenario["enumeration_index"])
        expected_sessions = selected_source_sessions[
            enumeration_index : enumeration_index + sessions
        ]
        expected_indices = selected_source_indices[enumeration_index : enumeration_index + sessions]
        expected_scenario_id = (
            f"historical/date-{expected_sessions[0].isoformat()}"
            if method == "EMPIRICAL_HISTORICAL"
            else (
                f"fhs-1d-{expected_sessions[0].isoformat()}"
                if method == "DETERMINISTIC_FILTERED_HISTORICAL_1D"
                else (
                    "fhs-10d"
                    if method == "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D"
                    else "direct-hs-10d"
                )
                + f"-{expected_sessions[0].isoformat()}--{expected_sessions[-1].isoformat()}"
            )
        )
        if (
            scenario_id != expected_scenario_id
            or scenario["scenario_origin_kind"] != expected_origin
            or scenario["source_start_session"] != expected_sessions[0]
            or scenario["source_end_session"] != expected_sessions[-1]
            or scenario["source_start_schedule_index"] != expected_indices[0]
            or scenario["source_end_schedule_index"] != expected_indices[-1]
        ):
            raise _error("ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH", "scenario_source")
        factor_count = len(factors)
        if len(scenario_rows) != sessions * factor_count or any(
            row["step_index"] != (flat_index // factor_count) + 1
            or row["risk_factor_id"] != factors[flat_index % factor_count]
            for flat_index, row in enumerate(scenario_rows)
        ):
            raise _error("ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH", "row_order")
        if any(
            row["scenario_set_id"] != scenario["scenario_set_id"]
            or row["scenario_vector_id"] != scenario["scenario_vector_id"]
            or row["enumeration_index"] != scenario["enumeration_index"]
            or row["scenario_weight"] != scenario["scenario_weight"]
            for row in scenario_rows
        ):
            raise _error("ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH", "scenario_lineage")
        source_sessions: list[date] = []
        source_row_ids: list[str] = []
        generated_by_factor: list[list[float]] = [[] for _ in factors]
        previous_variances = (
            [
                cast(float, factor_fit_states[factor]["one_step_forecast_variance"])
                for factor in factors
            ]
            if is_fhs
            else []
        )
        variance_path: list[dict[str, object]] | None = [] if is_fhs else None
        for flat_index, row in enumerate(scenario_rows):
            step_index = flat_index // factor_count
            factor_index = flat_index % factor_count
            factor = factors[factor_index]
            if factor_index == 0:
                if _SHA256_ID.fullmatch(cast(str, row["source_row_id"])) is None:
                    raise _error("ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH", "source_step")
                source_sessions.append(cast(date, row["source_session"]))
                source_row_ids.append(cast(str, row["source_row_id"]))
            elif (
                row["source_session"] != source_sessions[-1]
                or row["source_row_id"] != source_row_ids[-1]
                or row["source_schedule_index"] != expected_indices[step_index]
            ):
                raise _error("ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH", "source_step")
            if (
                row["source_session"] != expected_sessions[step_index]
                or row["source_schedule_index"] != expected_indices[step_index]
            ):
                raise _error("ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH", "source_step")
            if is_fhs:
                before = row["conditional_variance_before"]
                fit_point = fit_source_points.get(
                    (
                        cast(date, row["source_session"]),
                        row["source_schedule_index"],
                        cast(str, row["risk_factor_id"]),
                    )
                )
                if (
                    row["source_value_kind"] != "NORMALIZED_RESIDUAL"
                    or type(before) is not float
                    or before != previous_variances[factor_index]
                    or row["generated_step_log_return"]
                    != cast(float, row["source_value"]) * math.sqrt(before)
                    or fit_point is None
                    or row["source_row_id"] != fit_point["normalized_residual_row_id"]
                    or row["source_value"] != fit_point["normalized_residual"]
                ):
                    raise _error("ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH", "fhs_step")
                if sessions == 1:
                    if (
                        row["conditional_variance_after"] is not None
                        or row["recursion_policy_id"] is not None
                    ):
                        raise _error("ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH", "fhs_1d")
                elif (
                    type(row["conditional_variance_after"]) is not float
                    or row["recursion_policy_id"] != "GJR_GARCH_RECURSIVE_VARIANCE_10D_V1"
                ):
                    raise _error("ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH", "fhs_10d")
                if sessions == 10:
                    generated = row["generated_step_log_return"]
                    square = generated * generated
                    factor_fit = factor_fit_states[factor]
                    expected_after = (
                        cast(float, factor_fit["omega"])
                        + cast(float, factor_fit["alpha"]) * square
                        + (cast(float, factor_fit["gamma"]) * square if generated < 0.0 else 0.0)
                        + cast(float, factor_fit["beta"]) * before
                    )
                    if row["conditional_variance_after"] != expected_after:
                        raise _error(
                            "ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH",
                            "variance_recursion",
                        )
                    previous_variances[factor_index] = expected_after
                assert variance_path is not None
                variance_path.append(
                    {
                        "conditional_variance_after": row["conditional_variance_after"],
                        "conditional_variance_before": row["conditional_variance_before"],
                        "generated_step_log_return": row["generated_step_log_return"],
                        "normalized_residual": row["source_value"],
                        "recursion_policy_id": row["recursion_policy_id"],
                        "risk_factor_id": row["risk_factor_id"],
                        "source_row_id": row["source_row_id"],
                        "source_schedule_index": row["source_schedule_index"],
                        "source_session": row["source_session"],
                        "step_index": row["step_index"],
                    }
                )
            elif (
                row["source_value_kind"] != "OBSERVED_LOG_RETURN"
                or row["conditional_variance_before"] is not None
                or row["conditional_variance_after"] is not None
                or row["recursion_policy_id"] is not None
                or row["generated_step_log_return"] != row["source_value"]
            ):
                raise _error("ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH", "historical_step")
            generated_by_factor[factor_index].append(cast(float, row["generated_step_log_return"]))
        terminal = [math.fsum(values) for values in generated_by_factor]
        if any(
            row["terminal_factor_log_return"] != terminal[flat_index % factor_count]
            for flat_index, row in enumerate(scenario_rows)
        ):
            raise _error("ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH", "terminal_return")
        vector_payload = {
            "child_calculation_id": result["calculation_id"],
            "enumeration_index": scenario["enumeration_index"],
            "evaluation_algorithm_id": result["evaluation_algorithm_id"],
            "evaluation_method": method,
            "fitted_model_id": result["fitted_model_id"],
            "horizon": horizon,
            "model_id": result["model_id"],
            "ordered_fhs_variance_path": variance_path,
            "ordered_joint_log_returns": terminal,
            "ordered_risk_factor_ids": factors,
            "ordered_source_row_ids": source_row_ids,
            "ordered_source_session_ids": source_sessions,
            "return_snapshot_id": diagnostics["return_snapshot_id"],
            "scenario_id": scenario_id,
            "scenario_vector_identity_schema_version": "2.0",
        }
        if _content_id("sha256-", vector_payload) != scenario["scenario_vector_id"]:
            raise _error("ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH", "scenario_vector_id")
        entries.append(
            {
                "enumeration_index": scenario["enumeration_index"],
                "ordered_source_row_ids": source_row_ids,
                "ordered_source_session_ids": source_sessions,
                "scenario_id": scenario_id,
                "scenario_vector_id": scenario["scenario_vector_id"],
                "weight": scenario["scenario_weight"],
            }
        )
    if seen_scenario_ids != set(scenarios):
        raise _error("ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH", "scenario_ids")
    entries.sort(key=lambda row: cast(int, row["enumeration_index"]))
    payload = cast(dict[str, Any], diagnostics["payload"])
    scenario_set_payload = {
        "child_calculation_id": result["calculation_id"],
        "enumeration_policy_id": payload["enumeration_policy_id"],
        "evaluation_algorithm_id": result["evaluation_algorithm_id"],
        "evaluation_method": method,
        "fitted_model_id": result["fitted_model_id"],
        "horizon": horizon,
        "model_id": result["model_id"],
        "ordered_risk_factor_ids": factors,
        "ordered_scenarios": entries,
        "return_snapshot_id": diagnostics["return_snapshot_id"],
        "scenario_set_identity_schema_version": "2.0",
        "weight_policy_id": payload["weight_policy_id"],
    }
    expected_set = _content_id("sha256-", scenario_set_payload)
    if expected_set != payload["scenario_set_id"] or any(
        row["scenario_set_id"] != expected_set for row in scenarios.values()
    ):
        raise _error("ADVANCED_ARTIFACT_FACTOR_STATE_MISMATCH", "scenario_set_id")


def _validate_cluster_rows(
    rows: Sequence[dict[str, object]],
    *,
    tail_rows: Sequence[dict[str, object]],
    scenarios: Mapping[str, AdvancedTableRow],
    risk_rows: Sequence[dict[str, object]],
) -> None:
    grouped: dict[tuple[object, object, object], list[dict[str, object]]] = defaultdict(list)
    for row in rows:
        grouped[(row["confidence_level"], row["risk_measure"], row["tail_set_id"])].append(row)
    expected_groups = {(0.99, "VAR", "tail-set-var-09900")}
    expected_groups.update(
        (
            cast(float, risk_row["confidence_level"]),
            "ES",
            f"tail-set-es-{int(round(cast(float, risk_row['confidence_level']) * 10_000)):05d}",
        )
        for risk_row in risk_rows
        if risk_row["es_available"] is True
    )
    if set(grouped) != expected_groups:
        raise _error("ADVANCED_ARTIFACT_TAIL_CLUSTER_MISMATCH", "tail_sets")
    risk_by_confidence = {row["confidence_level"]: row for row in risk_rows}
    for (confidence, measure, tail_set_id), clusters in grouped.items():
        total_mass = 1.0 - cast(float, confidence)
        summary = risk_by_confidence.get(confidence)
        if summary is None or not scenarios:
            raise _error("ADVANCED_ARTIFACT_TAIL_CLUSTER_MISMATCH", "risk_summary")
        scenario_values = tuple(scenarios.values())
        equal_weight = cast(float, scenario_values[0]["scenario_weight"])
        if any(row["scenario_weight"] != equal_weight for row in scenario_values):
            raise _error("ADVANCED_ARTIFACT_TAIL_CLUSTER_MISMATCH", "equal_weight")
        boundary_loss = (
            summary["var_boundary_loss"] if measure == "VAR" else summary["es_boundary_loss"]
        )
        if type(boundary_loss) is not float:
            raise _error("ADVANCED_ARTIFACT_TAIL_CLUSTER_MISMATCH", "boundary_loss")
        worse = tuple(row for row in scenario_values if cast(float, row["loss"]) > boundary_loss)
        boundary = tuple(
            row for row in scenario_values if cast(float, row["loss"]) == boundary_loss
        )
        if not boundary:
            raise _error("ADVANCED_ARTIFACT_TAIL_CLUSTER_MISMATCH", "boundary_group")
        worse_mass = math.fsum(cast(float, row["scenario_weight"]) for row in worse)
        boundary_mass = math.fsum(cast(float, row["scenario_weight"]) for row in boundary)
        remaining_mass = total_mass - worse_mass
        consumed_boundary_mass = min(boundary_mass, remaining_mass)
        selected_fraction = consumed_boundary_mass / boundary_mass
        if not 0.0 < selected_fraction <= 1.0 or not _within_mass_tolerance(
            worse_mass + consumed_boundary_mass,
            total_mass,
            scale=total_mass,
        ):
            raise _error("ADVANCED_ARTIFACT_TAIL_CLUSTER_MISMATCH", "boundary_mass")
        allocations = {
            cast(str, row["scenario_id"]): cast(float, row["scenario_weight"]) for row in worse
        }
        allocations.update(
            {
                cast(str, row["scenario_id"]): cast(float, row["scenario_weight"])
                * selected_fraction
                for row in boundary
            }
        )
        relevant_tail_rows = [
            row
            for row in tail_rows
            if row["confidence_level"] == confidence and row["tail_set_id"] == tail_set_id
        ]
        if measure == "ES" or relevant_tail_rows:
            ordered_tail = sorted(
                allocations,
                key=lambda scenario_id: (-cast(float, scenarios[scenario_id]["loss"]), scenario_id),
            )
            if (
                len(relevant_tail_rows) != len(allocations)
                or [row["tail_rank"] for row in relevant_tail_rows]
                != list(range(1, len(relevant_tail_rows) + 1))
                or [row["scenario_id"] for row in relevant_tail_rows] != ordered_tail
            ):
                raise _error("ADVANCED_ARTIFACT_TAIL_CLUSTER_MISMATCH", "tail_members")
            for tail_row in relevant_tail_rows:
                scenario_id = cast(str, tail_row["scenario_id"])
                scenario = scenarios[scenario_id]
                expected_consumed = allocations[scenario_id]
                expected_fraction = expected_consumed / cast(float, scenario["scenario_weight"])
                if (
                    tail_row["loss"] != scenario["loss"]
                    or tail_row["original_scenario_weight"] != scenario["scenario_weight"]
                    or not _within_mass_tolerance(
                        cast(float, tail_row["es_consumed_weight"]),
                        expected_consumed,
                        scale=total_mass,
                    )
                    or not _within_mass_tolerance(
                        cast(float, tail_row["es_consumed_fraction"]),
                        expected_fraction,
                        scale=1.0,
                    )
                    or tail_row["selection_reason"]
                    != (
                        "FULL_TAIL_MASS"
                        if expected_fraction == 1.0
                        else "PROPORTIONAL_BOUNDARY_MASS"
                    )
                ):
                    raise _error(
                        "ADVANCED_ARTIFACT_TAIL_CLUSTER_MISMATCH",
                        "tail_allocation",
                    )

        ordered_selected = sorted(
            allocations,
            key=lambda scenario_id: (
                scenarios[scenario_id]["source_start_schedule_index"],
                scenarios[scenario_id]["source_end_schedule_index"],
                scenario_id,
            ),
        )
        expected_components: list[list[str]] = []
        component_end = -1
        for scenario_id in ordered_selected:
            scenario = scenarios[scenario_id]
            start_index = scenario["source_start_schedule_index"]
            end_index = scenario["source_end_schedule_index"]
            if type(start_index) is not int or type(end_index) is not int:
                raise _error("ADVANCED_ARTIFACT_TAIL_CLUSTER_MISMATCH", "source_interval")
            if not expected_components or start_index > component_end + 1:
                expected_components.append([scenario_id])
                component_end = end_index
            else:
                expected_components[-1].append(scenario_id)
                component_end = max(component_end, end_index)
        if (
            not expected_components
            or [row["cluster_index"] for row in clusters] != list(range(len(clusters)))
            or len(clusters) != len(expected_components)
        ):
            raise _error("ADVANCED_ARTIFACT_TAIL_CLUSTER_MISMATCH", "cluster_index")
        expected_cluster_masses = tuple(
            math.fsum(allocations[scenario_id] for scenario_id in component)
            for component in expected_components
        )
        expected_fractions = tuple(value / total_mass for value in expected_cluster_masses)
        concentration = max(expected_fractions)
        if not _within_mass_tolerance(
            math.fsum(expected_cluster_masses), total_mass, scale=total_mass
        ):
            raise _error("ADVANCED_ARTIFACT_TAIL_CLUSTER_MISMATCH", "cluster_mass")
        for index, (cluster, component, selected_mass, fraction) in enumerate(
            zip(
                clusters,
                expected_components,
                expected_cluster_masses,
                expected_fractions,
                strict=True,
            )
        ):
            member_ids = tuple(component)
            last_member = max(
                member_ids,
                key=lambda scenario_id: cast(
                    int, scenarios[scenario_id]["source_end_schedule_index"]
                ),
            )
            expected_boundary_count = sum(
                scenarios[scenario_id]["loss"] == boundary_loss for scenario_id in member_ids
            )
            if (
                cluster["cluster_id"] != f"tail-cluster-{index:05d}"
                or cluster["cluster_algorithm_id"]
                != "CONTIGUOUS_SOURCE_INTERVAL_TAIL_CONCENTRATION_V1"
                or cluster["member_scenario_ids"] != member_ids
                or cluster["member_count"] != len(member_ids)
                or cluster["boundary_member_count"] != expected_boundary_count
                or cluster["source_start_schedule_index"]
                != scenarios[member_ids[0]]["source_start_schedule_index"]
                or cluster["source_end_schedule_index"]
                != scenarios[last_member]["source_end_schedule_index"]
                or cluster["source_start_session"]
                != scenarios[member_ids[0]]["source_start_session"]
                or cluster["source_end_session"] != scenarios[last_member]["source_end_session"]
                or not _within_mass_tolerance(
                    cast(float, cluster["selected_probability_mass"]),
                    selected_mass,
                    scale=total_mass,
                )
                or cluster["equal_scenario_weight"] != equal_weight
                or not _within_mass_tolerance(
                    cast(float, cluster["full_equivalent_member_count"]),
                    selected_mass / equal_weight,
                    scale=selected_mass / equal_weight,
                )
                or cluster["total_tail_probability_mass"] != total_mass
                or not _within_mass_tolerance(
                    cast(float, cluster["cluster_mass_fraction"]),
                    fraction,
                    scale=1.0,
                )
                or not _within_mass_tolerance(
                    cast(float, cluster["source_concentration"]),
                    concentration,
                    scale=1.0,
                )
            ):
                raise _error("ADVANCED_ARTIFACT_TAIL_CLUSTER_MISMATCH", "cluster_semantics")
            tail_by_id = {cast(str, row["scenario_id"]): row for row in relevant_tail_rows}
            if relevant_tail_rows and any(
                tail_by_id[scenario_id]["source_tail_cluster_id"] != cluster["cluster_id"]
                for scenario_id in member_ids
            ):
                raise _error("ADVANCED_ARTIFACT_TAIL_CLUSTER_MISMATCH", "cluster_member")
        effective = total_mass / equal_weight
        if measure == "VAR":
            lower_mass = math.fsum(
                cast(float, row["scenario_weight"])
                for row in scenario_values
                if cast(float, row["loss"]) < boundary_loss
            )
            if (
                summary["var_boundary_group_weight"] != boundary_mass
                or not _within_mass_tolerance(
                    cast(float, summary["var_cumulative_mass_before"]),
                    lower_mass,
                    scale=1.0,
                )
                or not _within_mass_tolerance(
                    cast(float, summary["var_cumulative_mass_after"]),
                    lower_mass + boundary_mass,
                    scale=1.0,
                )
                or not _within_mass_tolerance(
                    cast(float, summary["var_effective_tail_count"]),
                    effective,
                    scale=effective,
                )
                or summary["var_distinct_source_cluster_count"] != len(clusters)
                or not _within_mass_tolerance(
                    cast(float, summary["var_source_concentration"]),
                    concentration,
                    scale=1.0,
                )
            ):
                raise _error("ADVANCED_ARTIFACT_TAIL_CLUSTER_MISMATCH", "var_summary")
        elif (
            not _within_mass_tolerance(
                cast(float, summary["es_consumed_tail_mass"]),
                total_mass,
                scale=total_mass,
            )
            or not _within_mass_tolerance(
                cast(float, summary["es_effective_tail_count"]),
                effective,
                scale=effective,
            )
            or not _within_mass_tolerance(
                cast(float, summary["es_boundary_consumed_fraction"]),
                selected_fraction,
                scale=1.0,
            )
            or summary["es_distinct_source_cluster_count"] != len(clusters)
            or not _within_mass_tolerance(
                cast(float, summary["es_source_concentration"]),
                concentration,
                scale=1.0,
            )
        ):
            raise _error("ADVANCED_ARTIFACT_TAIL_CLUSTER_MISMATCH", "es_summary")


def _validate_package_semantics(
    package: SealedPackage,
    *,
    calculation_payload: Mapping[str, Any],
    fits: tuple[AdvancedFitArtifact, ...],
    evaluations: tuple[AdvancedEvaluationArtifact, ...],
    require_all_models: bool,
) -> ValidatedAdvancedRiskArtifactPackage:
    status = package.attempt_status
    try:
        normalized_calculation = cast(
            dict[str, Any], json.loads(canonical_json_bytes(calculation_payload))
        )
    except (TypeError, ValueError, json.JSONDecodeError):
        raise _error("ADVANCED_ARTIFACT_CALCULATION_LINEAGE_MISMATCH", "manifest") from None
    parameters = normalized_calculation.get("calculation_parameters")
    if (
        normalized_calculation.get("run_type") != RunType.DAILY_RISK.value
        or type(parameters) is not dict
        or parameters.get("storage_profile") != "FULL_DAILY_RISK"
    ):
        raise _error("ADVANCED_ARTIFACT_RUN_TYPE_INVALID", "run_type")
    if type(require_all_models) is not bool:
        raise _error("ADVANCED_ARTIFACT_POLICY_INVALID", "require_all_models")
    if status in {AttemptStatus.FAILED, AttemptStatus.CANCELLED}:
        if fits or evaluations or package.schema_catalog:
            raise _error("ADVANCED_ARTIFACT_RESULT_UNAVAILABLE", "failed_artifacts")
        return ValidatedAdvancedRiskArtifactPackage(package=package, fits=(), evaluations=())
    if (
        status
        not in {
            AttemptStatus.COMPLETED,
            AttemptStatus.COMPLETED_WITH_WARNINGS,
            AttemptStatus.PARTIAL,
        }
        or not fits
        or not evaluations
    ):
        raise _error("ADVANCED_ARTIFACT_ATTEMPT_STATUS_INVALID", "attempt_status")
    if require_all_models and status is AttemptStatus.PARTIAL:
        raise _error("ADVANCED_ARTIFACT_REQUIRED_MATRIX_INCOMPLETE", "attempt_status")

    fits_by_id: dict[str, tuple[AdvancedFitArtifact, Mapping[str, Any]]] = {}
    fhs_fit_indices: dict[str, _ValidatedFhsFitIndex] = {}
    fit_families: set[str] = set()
    model_ids: set[str] = set()
    for fit in fits:
        payload = _validate_fit_document(
            fit,
            calculation_id=package.calculation_id,
            attempt_id=package.attempt_id,
            fhs_fit_indices=fhs_fit_indices,
        )
        request = cast(dict[str, Any], payload["fit_request_identity"])
        if (
            payload["code_source_id"] != normalized_calculation.get("code_source_id")
            or request["code_source_id"] != normalized_calculation.get("code_source_id")
            or request["forecast_as_of"] != normalized_calculation.get("as_of_timestamp")
        ):
            raise _error("ADVANCED_ARTIFACT_CALCULATION_LINEAGE_MISMATCH", "fit")
        fitted_id = cast(str, payload["fitted_model_id"])
        model_id = cast(str, payload["model_id"])
        if fitted_id in fits_by_id or model_id in model_ids:
            raise _error("ADVANCED_ARTIFACT_FIT_DUPLICATE", fitted_id)
        family = cast(str, payload["model_family"])
        if family in fit_families:
            raise _error("ADVANCED_ARTIFACT_FIT_DUPLICATE", family)
        fits_by_id[fitted_id] = (fit, payload)
        fit_families.add(family)
        model_ids.add(model_id)

    evaluation_keys: set[tuple[str, str]] = set()
    evaluation_warning_bearing = False
    for evaluation in evaluations:
        result, diagnostics = _validate_evaluation_document(
            evaluation,
            calculation_id=package.calculation_id,
            attempt_id=package.attempt_id,
            fits_by_id=fits_by_id,
            fhs_fit_indices=fhs_fit_indices,
        )
        key = (cast(str, result["evaluation_method"]), cast(str, result["horizon"]))
        if key in evaluation_keys:
            raise _error("ADVANCED_ARTIFACT_EVALUATION_DUPLICATE", key[0])
        evaluation_keys.add(key)
        evaluation_warning_bearing = evaluation_warning_bearing or (
            result["model_result_status"] == "COMPLETED_WITH_WARNINGS"
        )
        analytical = result["evaluation_method"] in {"ANALYTICAL", "ANALYTICAL_DELTA_T"}
        if (
            diagnostics["portfolio_snapshot_id"] != calculation_payload.get("portfolio_snapshot_id")
            or (
                analytical
                and (
                    diagnostics["market_snapshot_id"] is not None
                    or diagnostics["valuation_origin_id"] is not None
                )
            )
            or (
                not analytical
                and (
                    diagnostics["market_snapshot_id"]
                    != calculation_payload.get("market_snapshot_id")
                    or diagnostics["valuation_origin_id"] is None
                )
            )
        ):
            raise _error("ADVANCED_ARTIFACT_CALCULATION_LINEAGE_MISMATCH", key[0])

    fhs_one = ("DETERMINISTIC_FILTERED_HISTORICAL_1D", "ONE_US_SESSION") in evaluation_keys
    fhs_ten = (
        "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
        "TEN_US_SESSIONS",
    ) in evaluation_keys
    direct_ten = ("DIRECT_HISTORICAL_10D_CONTROL", "TEN_US_SESSIONS") in evaluation_keys
    warning_bearing = evaluation_warning_bearing or any(
        payload["fit_status"] == "COMPLETED_WITH_WARNINGS" for _, payload in fits_by_id.values()
    )
    if status is not AttemptStatus.PARTIAL:
        expected_attempt_status = (
            AttemptStatus.COMPLETED_WITH_WARNINGS if warning_bearing else AttemptStatus.COMPLETED
        )
        if status is not expected_attempt_status:
            raise _error("ADVANCED_ARTIFACT_ATTEMPT_STATUS_INVALID", "warning_status")
    if fhs_ten and not fhs_one:
        raise _error("TEN_SESSION_PARENT_FIT_UNAVAILABLE", "evaluation_matrix")
    if status is AttemptStatus.PARTIAL:
        if (
            (fhs_ten and direct_ten)
            or package.result_envelope.failure_code is None
            or str(package.result_envelope.failure_code) != "TEN_SESSION_REQUIRED_PAIR_INCOMPLETE"
        ):
            raise _error("TEN_SESSION_REQUIRED_PAIR_INCOMPLETE", "attempt_status")
    elif fhs_ten != direct_ten:
        raise _error("TEN_SESSION_REQUIRED_PAIR_INCOMPLETE", "attempt_status")
    if require_all_models and (
        fit_families != set(_FAMILY_SPEC)
        or len(fits) != 4
        or evaluation_keys != _FULL_EVALUATION_MATRIX
        or len(evaluations) != 7
    ):
        raise _error("ADVANCED_ARTIFACT_REQUIRED_MATRIX_INCOMPLETE", "model_matrix")
    if status in {AttemptStatus.COMPLETED, AttemptStatus.COMPLETED_WITH_WARNINGS} and (
        fhs_ten != direct_ten
    ):
        raise _error("TEN_SESSION_REQUIRED_PAIR_INCOMPLETE", "attempt_status")
    return ValidatedAdvancedRiskArtifactPackage(
        package=package,
        fits=tuple(sorted(fits, key=lambda fit: fit.payload()["fitted_model_id"])),
        evaluations=tuple(
            sorted(
                evaluations,
                key=lambda item: (
                    item.model_result_payload()["model_id"],
                    item.model_result_payload()["evaluation_method"],
                    item.model_result_payload()["horizon"],
                ),
            )
        ),
    )


def _encode_fit(
    fit: AdvancedFitArtifact,
    *,
    calculation_id: str,
    attempt_id: str,
) -> tuple[dict[str, bytes], set[str]]:
    payload = fit.payload()
    base = _fit_base(
        cast(str, payload["registered_model_slug"]),
        cast(str, payload["model_id"]),
        cast(str, payload["fitted_model_id"]),
    )
    artifacts = {f"{base}/fitted-model.v2.json": fit.fitted_model_json}
    schemas = {FITTED_MODEL_SCHEMA_NAME}
    for table in fit.tables:
        artifacts.update(
            _serialize_table(
                table,
                directory=_table_directory(base, table.schema_name),
                calculation_id=calculation_id,
                attempt_id=attempt_id,
            )
        )
        schemas.add(table.schema_name)
    return artifacts, schemas


def _encode_evaluation(
    evaluation: AdvancedEvaluationArtifact,
    *,
    calculation_id: str,
    attempt_id: str,
) -> tuple[dict[str, bytes], set[str]]:
    result = evaluation.model_result_payload()
    base = _evaluation_base(
        cast(str, result["registered_model_slug"]),
        cast(str, result["model_id"]),
        cast(str, result["evaluation_method"]),
    )
    artifacts = {
        f"{base}/model-result.v2.json": evaluation.model_result_json,
        f"{base}/diagnostics.v2.json": evaluation.diagnostics_json,
    }
    schemas = {MODEL_RESULT_SCHEMA_NAME, DIAGNOSTICS_SCHEMA_NAME}
    for table in evaluation.tables:
        artifacts.update(
            _serialize_table(
                table,
                directory=_table_directory(base, table.schema_name),
                calculation_id=calculation_id,
                attempt_id=attempt_id,
            )
        )
        schemas.add(table.schema_name)
    return artifacts, schemas


def build_advanced_risk_sealed_package(
    *,
    calculation: object,
    attempt: object,
    result_envelope: object,
    fits: object = (),
    evaluations: object = (),
    require_all_models: object = False,
) -> SealedPackage:
    """Encode one deterministic generation-2 package from precomputed artifacts."""

    if (
        type(calculation) is not CalculationIdentity
        or type(attempt) is not AttemptRecord
        or type(result_envelope) is not FinancialResultEnvelope
        or type(fits) is not tuple
        or any(type(fit) is not AdvancedFitArtifact for fit in cast(tuple[object, ...], fits))
        or type(evaluations) is not tuple
        or any(
            type(evaluation) is not AdvancedEvaluationArtifact
            for evaluation in cast(tuple[object, ...], evaluations)
        )
        or type(require_all_models) is not bool
    ):
        raise _error("ADVANCED_ARTIFACT_PACKAGE_INPUT_INVALID", "inputs")
    if calculation.run_type is not RunType.DAILY_RISK:
        raise _error("ADVANCED_ARTIFACT_RUN_TYPE_INVALID", "run_type")
    checked_fits = cast(tuple[AdvancedFitArtifact, ...], fits)
    checked_evaluations = cast(tuple[AdvancedEvaluationArtifact, ...], evaluations)
    artifacts: dict[str, bytes] = {}
    schemas: set[str] = set()
    for fit_item in checked_fits:
        encoded, names = _encode_fit(
            fit_item,
            calculation_id=calculation.calculation_id,
            attempt_id=attempt.attempt_id,
        )
        if set(artifacts).intersection(encoded):
            raise _error("ADVANCED_ARTIFACT_PATH_DUPLICATE", "fits")
        artifacts.update(encoded)
        schemas.update(names)
    for evaluation_item in checked_evaluations:
        encoded, names = _encode_evaluation(
            evaluation_item,
            calculation_id=calculation.calculation_id,
            attempt_id=attempt.attempt_id,
        )
        if set(artifacts).intersection(encoded):
            raise _error("ADVANCED_ARTIFACT_PATH_DUPLICATE", "evaluations")
        artifacts.update(encoded)
        schemas.update(names)
    try:
        package = build_sealed_package(
            calculation,
            attempt,
            result_envelope,
            artifacts,
            {name: ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION for name in schemas},
        )
    except PersistenceContractError as exc:
        raise AdvancedRiskArtifactError(exc.code, field=exc.field) from None
    _validate_package_semantics(
        package,
        calculation_payload=calculation.canonical_payload(),
        fits=checked_fits,
        evaluations=checked_evaluations,
        require_all_models=require_all_models,
    )
    return package


def validate_advanced_risk_artifact_package(
    package: object,
    *,
    require_all_models: object = False,
) -> ValidatedAdvancedRiskArtifactPackage:
    """Validate a seal, canonical v2 bytes, tables, and all cross-artifact lineage."""

    try:
        checked = validate_sealed_package(package)
    except PersistenceContractError as exc:
        raise AdvancedRiskArtifactError(exc.code, field=exc.field) from None
    if type(require_all_models) is not bool:
        raise _error("ADVANCED_ARTIFACT_POLICY_INVALID", "require_all_models")
    catalog = dict(checked.schema_catalog)
    if any(version != _artifact_schema_version(name) for name, version in catalog.items()):
        raise _error("ADVANCED_ARTIFACT_GENERATION_MIXED", "schema_catalog")
    if not set(catalog).issubset(ALL_V2_SCHEMA_NAMES):
        raise _error("ADVANCED_ARTIFACT_SCHEMA_CATALOG_MISMATCH", "schema_catalog")
    files = {artifact.relative_path: artifact.content for artifact in checked.files}
    control_paths = {
        "calculation-manifest.v1.json",
        "attempt-manifest.v1.json",
        "checksums.sha256",
        "seal.v1.json",
    }
    result_paths = set(files).difference(control_paths)
    if any(not path.startswith("models/") for path in result_paths):
        raise _error("ADVANCED_ARTIFACT_PATH_INVALID", "unexpected_result_artifact")
    try:
        calculation_manifest = cast(
            dict[str, Any], json.loads(files["calculation-manifest.v1.json"])
        )
        calculation_payload = cast(
            dict[str, Any], calculation_manifest["calculation_identity_payload"]
        )
    except (KeyError, TypeError, json.JSONDecodeError):
        raise _error("ADVANCED_ARTIFACT_CALCULATION_LINEAGE_MISMATCH", "manifest") from None
    model_files = {path: content for path, content in files.items() if path.startswith("models/")}
    if not model_files:
        if catalog:
            raise _error("ADVANCED_ARTIFACT_SCHEMA_CATALOG_MISMATCH", "empty_artifacts")
        return _validate_package_semantics(
            checked,
            calculation_payload=calculation_payload,
            fits=(),
            evaluations=(),
            require_all_models=require_all_models,
        )

    fit_json_paths = sorted(path for path in model_files if path.endswith("/fitted-model.v2.json"))
    result_json_paths = sorted(
        path for path in model_files if path.endswith("/model-result.v2.json")
    )
    consumed: set[str] = set()
    used_schemas: set[str] = set()
    fits: list[AdvancedFitArtifact] = []
    for path in fit_json_paths:
        content = _json_document(model_files[path], schema_name=FITTED_MODEL_SCHEMA_NAME)
        payload = _decode_json_document(content, schema_name=FITTED_MODEL_SCHEMA_NAME)
        base = _fit_base(
            cast(str, payload["registered_model_slug"]),
            cast(str, payload["model_id"]),
            cast(str, payload["fitted_model_id"]),
        )
        if path != f"{base}/fitted-model.v2.json":
            raise _error("ADVANCED_ARTIFACT_PATH_MISMATCH", "fitted_model")
        tables: list[AdvancedTable] = []
        for schema_name in FIT_TABLE_SCHEMA_NAMES:
            table = _read_table(
                files=model_files,
                schema_name=schema_name,
                directory=_table_directory(base, schema_name),
                calculation_id=checked.calculation_id,
                attempt_id=checked.attempt_id,
                defer_row_validation=True,
            )
            if table is not None:
                tables.append(table)
                used_schemas.add(schema_name)
                consumed.update(
                    path
                    for path in model_files
                    if path.startswith(f"{_table_directory(base, schema_name)}/")
                )
        fits.append(AdvancedFitArtifact(content, tuple(tables)))
        consumed.add(path)
        used_schemas.add(FITTED_MODEL_SCHEMA_NAME)

    evaluations: list[AdvancedEvaluationArtifact] = []
    for path in result_json_paths:
        result_content = _json_document(model_files[path], schema_name=MODEL_RESULT_SCHEMA_NAME)
        result = _decode_json_document(result_content, schema_name=MODEL_RESULT_SCHEMA_NAME)
        base = _evaluation_base(
            cast(str, result["registered_model_slug"]),
            cast(str, result["model_id"]),
            cast(str, result["evaluation_method"]),
        )
        if path != f"{base}/model-result.v2.json":
            raise _error("ADVANCED_ARTIFACT_PATH_MISMATCH", "model_result")
        diagnostics_path = f"{base}/diagnostics.v2.json"
        diagnostics_raw = model_files.get(diagnostics_path)
        if diagnostics_raw is None:
            raise _error("ADVANCED_ARTIFACT_DIAGNOSTICS_MISSING", diagnostics_path)
        diagnostics_content = _json_document(diagnostics_raw, schema_name=DIAGNOSTICS_SCHEMA_NAME)
        tables = []
        for schema_name in EVALUATION_TABLE_SCHEMA_NAMES:
            table = _read_table(
                files=model_files,
                schema_name=schema_name,
                directory=_table_directory(base, schema_name),
                calculation_id=checked.calculation_id,
                attempt_id=checked.attempt_id,
                defer_row_validation=True,
            )
            if table is not None:
                tables.append(table)
                used_schemas.add(schema_name)
                consumed.update(
                    candidate
                    for candidate in model_files
                    if candidate.startswith(f"{_table_directory(base, schema_name)}/")
                )
        evaluations.append(
            AdvancedEvaluationArtifact(
                result_content,
                diagnostics_content,
                tuple(tables),
            )
        )
        consumed.update({path, diagnostics_path})
        used_schemas.update({MODEL_RESULT_SCHEMA_NAME, DIAGNOSTICS_SCHEMA_NAME})

    if set(model_files) != consumed:
        raise _error("ADVANCED_ARTIFACT_PATH_INVALID", "unexpected_model_artifact")
    if catalog != {name: _artifact_schema_version(name) for name in used_schemas}:
        raise _error("ADVANCED_ARTIFACT_SCHEMA_CATALOG_MISMATCH", "schema_catalog")
    return _validate_package_semantics(
        checked,
        calculation_payload=calculation_payload,
        fits=tuple(fits),
        evaluations=tuple(evaluations),
        require_all_models=require_all_models,
    )


def validate_advanced_risk_artifact_package_compatible(
    package: object,
    compatibility_evidence: object,
    *,
    require_all_models: object = False,
) -> ValidatedAdvancedRiskArtifactPackage:
    """Validate original generation-2 bytes under dispatcher-proven writer minors."""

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
            route=CompatibilityRoute.ADVANCED_RISK_V2,
        )
    except ReleaseCompatibilityError as exc:
        raise _error(exc.code, exc.field) from None
    token = _COMPATIBLE_SCHEMA_VERSIONS.set(versions)
    schema_token = _COMPATIBLE_WRITER_SCHEMAS.set(compatibility_evidence.writer_schema_bytes)
    try:
        return validate_advanced_risk_artifact_package(
            package,
            require_all_models=require_all_models,
        )
    finally:
        _COMPATIBLE_WRITER_SCHEMAS.reset(schema_token)
        _COMPATIBLE_SCHEMA_VERSIONS.reset(token)


def validate_risk_artifact_package_compatible(
    package: object,
    *,
    require_all_models: object = False,
) -> object:
    """Dispatch a pure v1 or pure v2 seal without migration or manufactured fields.

    An empty catalog is the explicit generation-2 zero-artifact representation and is
    valid only for a failed or cancelled attempt.  A non-empty pure v1 catalog is
    returned as the existing immutable ``ValidatedRiskArtifactPackage`` type.
    """

    try:
        checked = validate_sealed_package(package)
    except PersistenceContractError as exc:
        raise AdvancedRiskArtifactError(exc.code, field=exc.field) from None
    versions = {version for _, version in checked.schema_catalog}
    if not versions:
        return validate_advanced_risk_artifact_package(
            checked, require_all_models=require_all_models
        )
    if versions == {"1.0"}:
        if require_all_models is not False:
            raise _error("ADVANCED_ARTIFACT_POLICY_INVALID", "require_all_models")
        from equity_risk_engine.persistence.risk_artifacts import (
            validate_risk_artifact_package,
        )

        return validate_risk_artifact_package(checked)
    if versions == {ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION}:
        return validate_advanced_risk_artifact_package(
            checked, require_all_models=require_all_models
        )
    raise _error("ADVANCED_ARTIFACT_GENERATION_MIXED", "schema_catalog")


__all__ = [
    "ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION",
    "ALL_V2_SCHEMA_NAMES",
    "DIAGNOSTICS_SCHEMA_NAME",
    "EVALUATION_TABLE_SCHEMA_NAMES",
    "FITTED_MODEL_SCHEMA_NAME",
    "FIT_TABLE_SCHEMA_NAMES",
    "MODEL_RESULT_SCHEMA_NAME",
    "PARQUET_COMPRESSION",
    "PARQUET_COMPRESSION_LEVEL",
    "PARQUET_DATA_PAGE_VERSION",
    "PARQUET_FORMAT_VERSION",
    "PARQUET_MAX_PART_ROWS",
    "PARQUET_MAX_ROW_GROUP_ROWS",
    "TABLE_SCHEMA_NAMES",
    "AdvancedEvaluationArtifact",
    "AdvancedFitArtifact",
    "AdvancedRiskArtifactError",
    "AdvancedTable",
    "AdvancedTableRow",
    "ValidatedAdvancedRiskArtifactPackage",
    "build_advanced_risk_sealed_package",
    "build_advanced_table",
    "expected_advanced_table_paths",
    "validate_advanced_risk_artifact_package",
    "validate_advanced_risk_artifact_package_compatible",
    "validate_risk_artifact_package_compatible",
]
