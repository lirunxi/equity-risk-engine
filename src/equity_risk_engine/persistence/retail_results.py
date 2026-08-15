"""Closed M5 retail-result extension and format-aware source-cell reads.

This persistence boundary validates already-computed retail result rows. It never
produces, ranks, aggregates, or repairs a financial value. Equality-only
reconciliation may repeat a closed formula solely to reject a forged derived cell.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass
from datetime import date
from functools import cache
from pathlib import Path
from typing import Any, Final, cast

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]

from equity_risk_engine.domain.calculation import AttemptRecord, CalculationIdentity
from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_VERSION,
    USEquitiesCalendar,
    canonical_instant,
    parse_aware_instant,
)
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.persistence.advanced_risk_artifacts import (
    _COMPATIBLE_SCHEMA_VERSIONS as _ADVANCED_COMPATIBLE_SCHEMA_VERSIONS,
)
from equity_risk_engine.persistence.advanced_risk_artifacts import (
    _COMPATIBLE_WRITER_SCHEMAS as _ADVANCED_COMPATIBLE_WRITER_SCHEMAS,
)
from equity_risk_engine.persistence.advanced_risk_artifacts import (
    ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION,
    ALL_V2_SCHEMA_NAMES,
    AdvancedRiskArtifactError,
    ValidatedAdvancedRiskArtifactPackage,
    _arrow_schema,
    _checked_table_row_values,
    _table_contract,
    validate_advanced_risk_artifact_package,
)
from equity_risk_engine.persistence.contracts import (
    ATTEMPT_MANIFEST_PATH,
    CALCULATION_MANIFEST_PATH,
    CHECKSUM_MANIFEST_PATH,
    SEAL_PATH,
    PersistenceContractError,
    SealedPackage,
    SourceCellLocator,
    _validated_attempt_manifest,
    _validated_calculation_manifest,
    build_sealed_package,
    require_schema_compatible,
    validate_sealed_package,
)

RETAIL_RESULT_SCHEMA_VERSION: Final = "1.0"
RETAIL_RESULT_CONTEXT_SCHEMA_NAME: Final = "retail-result-context"
RETAIL_ANALYTICS_SCHEMA_NAME: Final = "retail-analytics"
RETAIL_HOLDING_SCHEMA_NAME: Final = "retail-holding"
RETAIL_CORRELATION_SCHEMA_NAME: Final = "retail-correlation"
RETAIL_SCHEMA_NAMES: Final = frozenset(
    {
        RETAIL_RESULT_CONTEXT_SCHEMA_NAME,
        RETAIL_ANALYTICS_SCHEMA_NAME,
        RETAIL_HOLDING_SCHEMA_NAME,
        RETAIL_CORRELATION_SCHEMA_NAME,
    }
)
_COMPATIBLE_SCHEMA_VERSIONS: ContextVar[dict[str, str] | None] = ContextVar(
    "equity_risk_engine_retail_artifact_compatible_schema_versions",
    default=None,
)
_COMPATIBLE_WRITER_SCHEMAS: ContextVar[dict[str, bytes] | None] = ContextVar(
    "equity_risk_engine_retail_artifact_compatible_writer_schemas",
    default=None,
)


def _artifact_schema_version(schema_name: str) -> str:
    versions = _COMPATIBLE_SCHEMA_VERSIONS.get()
    default = (
        RETAIL_RESULT_SCHEMA_VERSION
        if schema_name in RETAIL_SCHEMA_NAMES
        else ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION
    )
    return default if versions is None else versions.get(schema_name, default)


RETAIL_ARTIFACT_PATHS: Final = {
    RETAIL_RESULT_CONTEXT_SCHEMA_NAME: "results/retail-result-context.v1.json",
    RETAIL_ANALYTICS_SCHEMA_NAME: "results/retail-analytics.v1.json",
    RETAIL_HOLDING_SCHEMA_NAME: "results/retail-holdings.v1.json",
    RETAIL_CORRELATION_SCHEMA_NAME: "results/retail-correlation.v1.json",
}

_ONE_SESSION_METHODS: Final = (
    "ANALYTICAL",
    "ANALYTICAL_DELTA_T",
    "DETERMINISTIC_FILTERED_HISTORICAL_1D",
    "EMPIRICAL_HISTORICAL",
    "NORMAL_MONTE_CARLO_VALIDATION",
)
_TEN_SESSION_METHODS: Final = (
    "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
    "DIRECT_HISTORICAL_10D_CONTROL",
)
_ONE_SESSION_CELLS: Final = (
    ("ES", 0.975, "es_975"),
    ("ES", 0.99, "es_99"),
    ("VAR", 0.95, "var_95"),
    ("VAR", 0.975, "var_975"),
    ("VAR", 0.99, "var_99"),
)
_TEN_SESSION_CELLS: Final = (
    ("ES", 0.975, "es_975"),
    ("VAR", 0.975, "var_975"),
    ("VAR", 0.99, "var_99"),
)
_BASE_METRIC_IDS: Final = (
    "annualized_portfolio_volatility",
    "diversification_benefit_absolute",
    "diversification_benefit_relative",
    "effective_holdings",
    "hhi",
    "maximum_drawdown",
    "scenario_var_contribution",
    "sector_concentration",
    "spy_beta",
    "spy_correlation",
)
_RISK_FRACTION_IDS: Final = tuple(
    f"risk_fraction.{method.lower()}.{horizon}.{cell_id}"
    for methods, horizon, cells in (
        (_ONE_SESSION_METHODS, "one_session", _ONE_SESSION_CELLS),
        (_TEN_SESSION_METHODS, "ten_sessions", _TEN_SESSION_CELLS),
    )
    for method in methods
    for _measure, _confidence, cell_id in cells
)
_MODEL_RANGE_IDS: Final = tuple(
    f"model_range.{horizon}.{cell_id}.{statistic}.{unit}"
    for horizon, cells in (
        ("one_session", _ONE_SESSION_CELLS),
        ("ten_sessions", _TEN_SESSION_CELLS),
    )
    for _measure, _confidence, cell_id in cells
    for statistic in ("dispersion", "maximum", "minimum")
    for unit in ("portfolio_fraction", "usd")
)
RETAIL_METRIC_IDS: Final = tuple(
    sorted((*_BASE_METRIC_IDS, *_RISK_FRACTION_IDS, *_MODEL_RANGE_IDS))
)
if len(RETAIL_METRIC_IDS) != 89 or len(set(RETAIL_METRIC_IDS)) != 89:  # pragma: no cover
    raise RuntimeError("invalid closed retail metric registry")

_BASE_METRIC_SHAPES: Final[dict[str, tuple[str, str, str, str]]] = {
    "annualized_portfolio_volatility": (
        "ANALYSIS_OVERVIEW",
        "ANNUALIZED_FRACTION",
        "RETAIL_ANNUALIZED_VOLATILITY_V1",
        "252",
    ),
    "diversification_benefit_absolute": (
        "ANALYSIS_OVERVIEW",
        "ANNUALIZED_FRACTION",
        "RETAIL_DIVERSIFICATION_BENEFIT_V1",
        "252",
    ),
    "diversification_benefit_relative": (
        "ANALYSIS_OVERVIEW",
        "RATIO",
        "RETAIL_DIVERSIFICATION_BENEFIT_V1",
        "252",
    ),
    "effective_holdings": ("ANALYSIS_OVERVIEW", "COUNT", "RETAIL_EFFECTIVE_HOLDINGS_V1", "NONE"),
    "hhi": ("ANALYSIS_OVERVIEW", "INDEX", "RETAIL_HHI_V1", "NONE"),
    "maximum_drawdown": (
        "ANALYSIS_OVERVIEW",
        "PORTFOLIO_FRACTION",
        "RETAIL_MAXIMUM_DRAWDOWN_V1",
        "DRAWDOWN",
    ),
    "scenario_var_contribution": (
        "RISK_DRIVERS",
        "NOT_APPLICABLE",
        "RETAIL_SCENARIO_VAR_CONTRIBUTION_V1",
        "NONE",
    ),
    "sector_concentration": (
        "RISK_DRIVERS",
        "NOT_APPLICABLE",
        "RETAIL_SECTOR_CONCENTRATION_V1",
        "NONE",
    ),
    "spy_beta": ("ANALYSIS_OVERVIEW", "BETA", "RETAIL_SPY_BETA_V1", "252"),
    "spy_correlation": ("ANALYSIS_OVERVIEW", "CORRELATION", "RETAIL_SPY_CORRELATION_V1", "252"),
}

_CONTROL_PATHS: Final = frozenset(
    {
        CALCULATION_MANIFEST_PATH,
        ATTEMPT_MANIFEST_PATH,
        CHECKSUM_MANIFEST_PATH,
        SEAL_PATH,
    }
)
_MODEL_PART_PATTERN: Final = re.compile(
    r"^models/[^/]+/model-sha256-[0-9a-f]{64}/(?:fits/fitted-model-sha256-[0-9a-f]{64}|evaluations/[^/]+)/tables/([^/]+)\.v2/part-[0-9]{5}\.parquet$",
    re.ASCII,
)


class RetailResultArtifactError(ValueError):
    """Stable retail-extension, schema, lineage, or source-cell failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> RetailResultArtifactError:
    return RetailResultArtifactError(FailureCode(code), field=field)


@dataclass(frozen=True, slots=True)
class ValidatedRetailResultExtension:
    """One valid M4 package plus its immutable append-only retail evidence."""

    package: SealedPackage
    advanced_risk: ValidatedAdvancedRiskArtifactPackage
    context: dict[str, Any]
    analytics: tuple[dict[str, Any], ...]
    holdings: tuple[dict[str, Any], ...]
    correlations: tuple[dict[str, Any], ...]


class _RetailSourceCellReadSession:
    """Scoped O(1) reads from one already fully validated retail extension."""

    __slots__ = ("extension", "_json_indices")

    def __init__(self, extension: ValidatedRetailResultExtension) -> None:
        self.extension = extension
        payloads: dict[str, tuple[dict[str, Any], ...]] = {
            RETAIL_RESULT_CONTEXT_SCHEMA_NAME: (extension.context,),
            RETAIL_ANALYTICS_SCHEMA_NAME: extension.analytics,
            RETAIL_HOLDING_SCHEMA_NAME: extension.holdings,
            RETAIL_CORRELATION_SCHEMA_NAME: extension.correlations,
        }
        indices: dict[
            str,
            tuple[tuple[str, ...], dict[tuple[object, ...], dict[str, Any]]],
        ] = {}
        for schema_name, rows in payloads.items():
            key_fields = tuple(cast(list[str], _schema_source(schema_name)["primary_key"]))
            indices[schema_name] = (
                key_fields,
                {tuple(row[field] for field in key_fields): row for row in rows},
            )
        self._json_indices = indices

    def read(
        self,
        locator: SourceCellLocator,
        *,
        expected_attempt_id: object,
        consumed_fields_understood: object,
    ) -> object:
        package = self.extension.package
        if type(expected_attempt_id) is not str or expected_attempt_id != package.attempt_id:
            raise _error("SEALED_PACKAGE_ATTEMPT_MISMATCH", "attempt_id")
        writer_version = dict(package.schema_catalog).get(locator.source_schema_name)
        if writer_version is None:
            raise _error("SOURCE_CELL_SCHEMA_MISMATCH", "source_schema_name")
        try:
            require_schema_compatible(
                writer_version,
                locator.source_schema_version,
                consumed_fields_understood=consumed_fields_understood,
            )
        except PersistenceContractError as exc:
            raise _error(str(exc.code), exc.field) from None
        if locator.source_relative_path.endswith(".json"):
            schema_name = locator.source_schema_name
            indexed = self._json_indices.get(schema_name)
            if indexed is None:
                raise _error("SOURCE_CELL_SCHEMA_MISMATCH", "source_schema_name")
            if locator.source_relative_path != RETAIL_ARTIFACT_PATHS[schema_name]:
                raise _error("SOURCE_CELL_PATH_MISMATCH", "source_relative_path")
            key_fields, rows = indexed
            primary_key = _locator_primary_key(locator)
            _require_full_key(primary_key, expected_fields=key_fields, field=schema_name)
            row = rows.get(tuple(primary_key[field] for field in key_fields))
            if (
                row is None
                or row.get("attempt_id") != expected_attempt_id
                or locator.source_field not in row
            ):
                raise _error("SOURCE_CELL_NOT_FOUND", "source_primary_key")
            return row[locator.source_field]
        if locator.source_relative_path.endswith(".parquet"):
            return _read_v2_parquet_cell(
                package,
                locator,
                expected_attempt_id=expected_attempt_id,
            )
        raise _error("SOURCE_CELL_FORMAT_UNSUPPORTED", "source_relative_path")


_ACTIVE_SOURCE_CELL_SESSION: ContextVar[_RetailSourceCellReadSession | None] = ContextVar(
    "equity_risk_engine_retail_source_cell_session",
    default=None,
)


@contextmanager
def retail_source_cell_read_session(
    extension: ValidatedRetailResultExtension,
) -> Iterator[None]:
    """Reuse one validated sealed package for a bounded projection/reconciliation pass."""

    if type(extension) is not ValidatedRetailResultExtension:
        raise _error("RETAIL_ARTIFACT_BUILD_INPUT_INVALID", "extension")
    token = _ACTIVE_SOURCE_CELL_SESSION.set(_RetailSourceCellReadSession(extension))
    try:
        yield
    finally:
        _ACTIVE_SOURCE_CELL_SESSION.reset(token)


@dataclass(frozen=True, slots=True)
class RetailResultCompatibility:
    """Explicit dashboard-extension compatibility outcome for one M4 package."""

    package: SealedPackage
    advanced_risk: ValidatedAdvancedRiskArtifactPackage
    retail_extension: ValidatedRetailResultExtension | None
    reason_code: FailureCode | None

    @property
    def dashboard_projection_available(self) -> bool:
        return self.retail_extension is not None


@dataclass(frozen=True, slots=True)
class RetailM4RiskCellEvidence:
    """One available validated M4 public risk cell and its exact locator digest."""

    method: str
    horizon: str
    measure: str
    confidence: float
    public_value: float
    source_id: str


@dataclass(frozen=True, slots=True)
class RetailM4ContributionEvidence:
    """One validated headline position-ES contribution and locator digest."""

    risk_factor_id: str
    signed_loss_contribution: float
    source_id: str


@dataclass(frozen=True, slots=True)
class RetailM4ModelEvidence:
    """Immutable model-inventory row extracted from validated M4 artifacts."""

    evaluation_algorithm_id: str
    evaluation_method: str
    fit_algorithm_id: str
    fitted_model_id: str
    horizon: str
    model_configuration_id: str
    model_id: str
    model_semantic_version: str
    registered_model_slug: str

    def canonical_payload(self) -> dict[str, str]:
        return {
            "evaluation_algorithm_id": self.evaluation_algorithm_id,
            "evaluation_method": self.evaluation_method,
            "fit_algorithm_id": self.fit_algorithm_id,
            "fitted_model_id": self.fitted_model_id,
            "horizon": self.horizon,
            "model_configuration_id": self.model_configuration_id,
            "model_id": self.model_id,
            "model_semantic_version": self.model_semantic_version,
            "registered_model_slug": self.registered_model_slug,
        }


@dataclass(frozen=True, slots=True)
class RetailM4SourceEvidence:
    """Validated neutral M4 evidence consumed by risk/application adapters."""

    package: SealedPackage
    calculation: CalculationIdentity
    attempt: AttemptRecord
    algorithm_versions: tuple[tuple[str, str], ...]
    model_inventory: tuple[RetailM4ModelEvidence, ...]
    ordered_risk_factor_ids: tuple[str, ...]
    risk_cells: tuple[RetailM4RiskCellEvidence, ...]
    headline_contributions: tuple[RetailM4ContributionEvidence, ...]
    block_count: int
    scenario_count: int


@dataclass(frozen=True, slots=True)
class RetailM4DisplayCellEvidence:
    """One directly displayed validated M4 value and its exact source locator."""

    confidence: float
    field: str
    horizon: str
    method: str
    source_locator: SourceCellLocator
    value: float | int | str


@dataclass(frozen=True, slots=True)
class RetailM4TailEpisodeEvidence:
    """One validated downside episode copied from a sealed empirical-tail row."""

    confidence: float
    horizon: str
    loss: float
    method: str
    scenario_id: str
    source_end_session: date | None
    source_locator: SourceCellLocator
    source_start_session: date | None
    tail_rank: int


@dataclass(frozen=True, slots=True)
class _M4RiskCell:
    """One validated M4 public risk cell and its complete locator identity."""

    source_input: dict[str, str]
    public_value: float


def _schema_root() -> Path:
    packaged = Path(__file__).resolve().parents[1] / "schemas"
    if packaged.is_dir():
        return packaged
    source = Path(__file__).resolve().parents[3] / "schemas"
    if source.is_dir():
        return source
    raise _error("RETAIL_ARTIFACT_SCHEMA_SOURCE_MISSING", "schemas")


def _reject_duplicate_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    output: dict[str, object] = {}
    for key, value in pairs:
        if key in output:
            raise ValueError("duplicate JSON object key")
        output[key] = value
    return output


def _reject_nonfinite(value: str) -> None:
    raise ValueError(value)


@cache
def _schema_source(schema_name: str) -> dict[str, Any]:
    if schema_name not in RETAIL_SCHEMA_NAMES:
        raise _error("RETAIL_ARTIFACT_SCHEMA_UNKNOWN", schema_name)
    path = _schema_root() / f"{schema_name}.v1.schema.json"
    try:
        decoded = json.loads(
            path.read_bytes(),
            object_pairs_hook=_reject_duplicate_pairs,
            parse_constant=_reject_nonfinite,
        )
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        raise _error("RETAIL_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name) from None
    if type(decoded) is not dict:
        raise _error("RETAIL_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
    source = cast(dict[str, Any], decoded)
    expected_format = (
        "CANONICAL_JSON_OBJECT"
        if schema_name == RETAIL_RESULT_CONTEXT_SCHEMA_NAME
        else "CANONICAL_JSON_ROW_ARRAY"
    )
    expected_key = (
        ["calculation_id", "attempt_id"]
        if schema_name == RETAIL_RESULT_CONTEXT_SCHEMA_NAME
        else {
            RETAIL_ANALYTICS_SCHEMA_NAME: ["metric_id"],
            RETAIL_HOLDING_SCHEMA_NAME: ["security_id"],
            RETAIL_CORRELATION_SCHEMA_NAME: ["row_security_id", "column_security_id"],
        }[schema_name]
    )
    if (
        source.get("schema_name") != schema_name
        or source.get("schema_version") != RETAIL_RESULT_SCHEMA_VERSION
        or source.get("format") != expected_format
        or source.get("path") != RETAIL_ARTIFACT_PATHS[schema_name]
        or source.get("primary_key") != expected_key
    ):
        raise _error("RETAIL_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
    return source


def _decode_canonical_json(content: bytes, *, schema_name: str) -> dict[str, Any] | list[Any]:
    try:
        decoded = json.loads(
            content,
            object_pairs_hook=_reject_duplicate_pairs,
            parse_constant=_reject_nonfinite,
        )
        if canonical_json_bytes(decoded) != content:
            raise ValueError
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
        raise _error("RETAIL_ARTIFACT_JSON_INVALID", schema_name) from None
    if type(decoded) not in {dict, list}:
        raise _error("RETAIL_ARTIFACT_JSON_INVALID", schema_name)
    return cast(dict[str, Any] | list[Any], decoded)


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


def _resolve_ref(reference: object, root: dict[str, Any]) -> dict[str, Any]:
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
    return cast(dict[str, Any], current)


def _try_schema(value: object, schema: dict[str, Any], root: dict[str, Any]) -> bool:
    try:
        _validate_schema_node(value, schema, root)
    except _SchemaMismatch:
        return False
    return True


def _validate_schema_node(value: object, schema: dict[str, Any], root: dict[str, Any]) -> None:
    if "$ref" in schema:
        _validate_schema_node(value, _resolve_ref(schema["$ref"], root), root)
    expected_type = schema.get("type")
    if expected_type is not None:
        allowed = expected_type if type(expected_type) is list else [expected_type]
        if any(type(item) is not str for item in allowed) or not any(
            _schema_type_matches(value, item) for item in allowed
        ):
            raise _SchemaMismatch
    if "const" in schema and not (
        type(value) is type(schema["const"]) and value == schema["const"]
    ):
        raise _SchemaMismatch
    if "enum" in schema and not any(
        type(value) is type(item) and value == item for item in cast(list[object], schema["enum"])
    ):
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
            from datetime import date

            try:
                if date.fromisoformat(value).isoformat() != value:
                    raise ValueError
            except ValueError:
                raise _SchemaMismatch from None
        elif fmt == "date-time":
            from equity_risk_engine.domain.market_time import canonical_instant, parse_aware_instant

            try:
                if canonical_instant(parse_aware_instant(value)) != value:
                    raise ValueError
            except ValueError:
                raise _SchemaMismatch from None
    if type(value) in {int, float} and type(value) is not bool:
        number = float(cast(int | float, value))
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
        mapping = cast(dict[str, object], value)
        required = schema.get("required", [])
        properties = schema.get("properties", {})
        if (
            type(required) is not list
            or any(type(item) is not str for item in required)
            or type(properties) is not dict
            or not set(cast(list[str], required)).issubset(mapping)
            or (
                schema.get("additionalProperties") is False
                and not set(mapping).issubset(properties)
            )
        ):
            raise _SchemaMismatch
        for name, child in cast(dict[str, object], properties).items():
            if name in mapping:
                if type(child) is not dict:
                    raise _SchemaMismatch
                _validate_schema_node(mapping[name], cast(dict[str, Any], child), root)
    if type(value) is list:
        values = cast(list[object], value)
        minimum_items = schema.get("minItems")
        maximum_items = schema.get("maxItems")
        if type(minimum_items) is int and len(values) < minimum_items:
            raise _SchemaMismatch
        if type(maximum_items) is int and len(values) > maximum_items:
            raise _SchemaMismatch
        if schema.get("uniqueItems") is True:
            try:
                rendered = [canonical_json_bytes(item) for item in values]
            except ValueError:
                raise _SchemaMismatch from None
            if len(set(rendered)) != len(rendered):
                raise _SchemaMismatch
        items = schema.get("items")
        if type(items) is dict:
            for item in values:
                _validate_schema_node(item, cast(dict[str, Any], items), root)
    one_of = schema.get("oneOf")
    if one_of is not None and (
        type(one_of) is not list
        or sum(
            type(item) is dict and _try_schema(value, cast(dict[str, Any], item), root)
            for item in one_of
        )
        != 1
    ):
        raise _SchemaMismatch
    condition = schema.get("if")
    if type(condition) is dict:
        branch = schema.get("then") if _try_schema(value, condition, root) else schema.get("else")
        if branch is not None:
            if type(branch) is not dict:
                raise _SchemaMismatch
            _validate_schema_node(value, cast(dict[str, Any], branch), root)
    all_of = schema.get("allOf", [])
    if type(all_of) is not list:
        raise _SchemaMismatch
    for child in all_of:
        if type(child) is not dict:
            raise _SchemaMismatch
        _validate_schema_node(value, cast(dict[str, Any], child), root)


def _validate_schema(value: object, *, schema_name: str) -> None:
    writer_schemas = _COMPATIBLE_WRITER_SCHEMAS.get()
    content = None if writer_schemas is None else writer_schemas.get(schema_name)
    if content is None:
        source = _schema_source(schema_name)
    else:
        try:
            decoded = json.loads(
                content,
                object_pairs_hook=_reject_duplicate_pairs,
                parse_constant=_reject_nonfinite,
            )
        except (UnicodeError, json.JSONDecodeError, ValueError):
            raise _error("RETAIL_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name) from None
        if type(decoded) is not dict:
            raise _error("RETAIL_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
        source = cast(dict[str, Any], decoded)
    writer_version = _artifact_schema_version(schema_name)
    if content is None and writer_version != RETAIL_RESULT_SCHEMA_VERSION:
        source = deepcopy(source)
        source["schema_version"] = writer_version
        properties = source.get("properties")
        if type(properties) is not dict or type(properties.get("schema_version")) is not dict:
            raise _error("RETAIL_ARTIFACT_SCHEMA_SOURCE_INVALID", schema_name)
        cast(dict[str, object], properties["schema_version"])["const"] = writer_version
    try:
        _validate_schema_node(value, source, source)
    except (_SchemaMismatch, re.error, TypeError, ValueError, OverflowError):
        raise _error("RETAIL_ARTIFACT_SCHEMA_MISMATCH", schema_name) from None


def _typed_rows(value: object, *, schema_name: str) -> tuple[dict[str, Any], ...]:
    if type(value) is not list or any(type(row) is not dict for row in value):
        raise _error("RETAIL_ARTIFACT_SCHEMA_MISMATCH", schema_name)
    return tuple(cast(list[dict[str, Any]], value))


def _assert_sorted_unique(
    rows: tuple[dict[str, Any], ...], *, key_fields: tuple[str, ...], schema_name: str
) -> None:
    keys = tuple(tuple(row[field] for field in key_fields) for row in rows)
    try:
        expected = tuple(sorted(keys))
    except TypeError:
        raise _error("RETAIL_ARTIFACT_PRIMARY_KEY_INVALID", schema_name) from None
    if keys != expected:
        raise _error("RETAIL_ARTIFACT_ROW_ORDER_INVALID", schema_name)
    if len(set(keys)) != len(keys):
        raise _error("RETAIL_ARTIFACT_PRIMARY_KEY_DUPLICATE", schema_name)


def _assert_canonical_identifiers(values: list[object], *, field: str) -> None:
    if any(type(value) is not str for value in values):
        raise _error("RETAIL_ARTIFACT_ROW_ORDER_INVALID", field)
    checked = cast(list[str], values)
    if checked != sorted(checked) or len(set(checked)) != len(checked):
        raise _error("RETAIL_ARTIFACT_ROW_ORDER_INVALID", field)


def _assert_source_inputs(value: object, *, field: str) -> tuple[dict[str, str], ...]:
    if type(value) is not list or any(type(item) is not dict for item in value):
        raise _error("RETAIL_ARTIFACT_SOURCE_INPUT_INVALID", field)
    inputs = cast(list[dict[str, str]], value)
    keys = [(item.get("source_role"), item.get("source_id")) for item in inputs]
    if (
        any(type(role) is not str or type(source_id) is not str for role, source_id in keys)
        or keys != sorted(keys)
        or len(set(keys)) != len(keys)
    ):
        raise _error("RETAIL_ARTIFACT_SOURCE_INPUT_INVALID", field)
    return tuple(inputs)


def _risk_fraction_shape(metric_id: str) -> tuple[str, str, str, str] | None:
    if not metric_id.startswith("risk_fraction."):
        return None
    return (
        "RISK_AND_MODEL_COMPARISON",
        "PORTFOLIO_FRACTION",
        "PORTFOLIO_RISK_FRACTION_V1",
        "NONE",
    )


def _model_range_shape(metric_id: str) -> tuple[str, str, str, str] | None:
    if not metric_id.startswith("model_range."):
        return None
    unit = "USD" if metric_id.endswith(".usd") else "PORTFOLIO_FRACTION"
    algorithm = "MODEL_RANGE_V1" if unit == "USD" else "MODEL_RANGE_PORTFOLIO_FRACTION_V1"
    return ("RISK_AND_MODEL_COMPARISON", unit, algorithm, "NONE")


def _metric_shape(metric_id: str) -> tuple[str, str, str, str]:
    shape = _BASE_METRIC_SHAPES.get(metric_id)
    if shape is None:
        shape = _risk_fraction_shape(metric_id) or _model_range_shape(metric_id)
    if shape is None:  # Registry membership is checked before this helper.
        raise _error("RETAIL_ARTIFACT_METRIC_REGISTRY_INVALID", metric_id)
    return shape


def _validate_metric_window(row: dict[str, Any], window_kind: str) -> None:
    start = row["window_start_session"]
    end = row["window_end_session"]
    count = row["observation_count"]
    if window_kind == "NONE":
        valid = start is None and end is None and count is None
    elif row["availability"] != "AVAILABLE":
        valid = (start is None) == (end is None) and (start is None or start <= end)
    elif window_kind == "252":
        valid = count == 252 and start is not None and end is not None and start <= end
    else:
        valid = (
            type(count) is int
            and 750 <= count <= 1250
            and start is not None
            and end is not None
            and start <= end
        )
    if not valid:
        raise _error("RETAIL_ARTIFACT_METRIC_SHAPE_INVALID", cast(str, row["metric_id"]))


def _calculation_parameters(calculation: CalculationIdentity) -> dict[str, Any]:
    try:
        value = json.loads(calculation.calculation_parameters_json)
    except json.JSONDecodeError:  # CalculationIdentity already guarantees this.
        raise _error(
            "RETAIL_ARTIFACT_CALCULATION_PARAMETERS_INVALID", "calculation_parameters"
        ) from None
    return cast(dict[str, Any], value)


def _advanced_lineage(advanced: ValidatedAdvancedRiskArtifactPackage) -> dict[str, object]:
    diagnostics = [evaluation.diagnostics_payload() for evaluation in advanced.evaluations]
    fit_payloads = [fit.payload() for fit in advanced.fits]
    fits_by_id = {cast(str, payload["fitted_model_id"]): payload for payload in fit_payloads}
    fit_requests = [
        cast(dict[str, Any], payload["fit_request_identity"]) for payload in fit_payloads
    ]
    returns = {row["return_snapshot_id"] for row in diagnostics}
    portfolios = {row["portfolio_snapshot_id"] for row in diagnostics}
    markets = {
        row["market_snapshot_id"] for row in diagnostics if row["market_snapshot_id"] is not None
    } | {request["source_market_snapshot_id"] for request in fit_requests}
    model_inventory: list[dict[str, str]] = []
    algorithm_versions: set[tuple[str, str]] = set()
    for evaluation in advanced.evaluations:
        result = evaluation.model_result_payload()
        fitted_model_id = cast(str, result["fitted_model_id"])
        fit_payload = fits_by_id.get(fitted_model_id)
        if fit_payload is None:
            raise _error("RETAIL_ARTIFACT_LINEAGE_MISMATCH", "fitted_model_id")
        semantic_version = cast(str, result["model_semantic_version"])
        algorithm_versions.add((cast(str, result["fit_algorithm_id"]), semantic_version))
        algorithm_versions.add((cast(str, result["evaluation_algorithm_id"]), semantic_version))
        model_inventory.append(
            {
                "evaluation_algorithm_id": cast(str, result["evaluation_algorithm_id"]),
                "evaluation_method": cast(str, result["evaluation_method"]),
                "fit_algorithm_id": cast(str, result["fit_algorithm_id"]),
                "fitted_model_id": fitted_model_id,
                "horizon": cast(str, result["horizon"]),
                "model_configuration_id": cast(str, fit_payload["model_configuration_id"]),
                "model_id": cast(str, result["model_id"]),
                "model_semantic_version": semantic_version,
                "registered_model_slug": cast(str, result["registered_model_slug"]),
            }
        )
    factor_orders = {
        tuple(
            cast(
                list[str],
                request["ordered_risk_factor_ids"],
            )
        )
        for request in fit_requests
    }
    if len(factor_orders) != 1:
        raise _error("RETAIL_ARTIFACT_LINEAGE_MISMATCH", "ordered_risk_factor_ids")
    headline = next(
        (
            evaluation
            for evaluation in advanced.evaluations
            if evaluation.model_result_payload()["evaluation_method"]
            == "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D"
        ),
        None,
    )
    if headline is None:
        scenario_count = block_count = 0
    else:
        result = headline.model_result_payload()
        payload = cast(dict[str, Any], headline.diagnostics_payload()["payload"])
        scenario_count = result["observed_scenario_count"]
        block_count = payload["source_row_count"]
    return {
        "algorithm_versions": tuple(sorted(algorithm_versions)),
        "as_of_sessions": {request["forecast_session"] for request in fit_requests},
        "block_count": block_count,
        "historical_modes": {request["historical_mode"] for request in fit_requests},
        "market_data_cutoffs": {request["forecast_as_of"] for request in fit_requests},
        "market_snapshot_ids": markets,
        "model_inventory": tuple(
            sorted(
                model_inventory,
                key=lambda row: (
                    row["registered_model_slug"],
                    row["model_id"],
                    row["evaluation_method"],
                    row["horizon"],
                ),
            )
        ),
        "ordered_risk_factor_ids": next(iter(factor_orders)),
        "portfolio_snapshot_ids": portfolios,
        "return_snapshot_ids": returns,
        "scenario_count": scenario_count,
    }


def _exact_target_sessions(as_of_session: str) -> list[dict[str, object]]:
    try:
        calendar = USEquitiesCalendar()
        current = calendar.session(date.fromisoformat(as_of_session))
    except (TypeError, ValueError):
        raise _error("RETAIL_ARTIFACT_LINEAGE_MISMATCH", "as_of_session") from None
    targets: list[dict[str, object]] = []
    for step in range(1, 11):
        current = calendar.next_session(current.session_date)
        if step in {1, 10}:
            targets.append(
                {
                    "horizon_sessions": step,
                    "target_session": current.session_date.isoformat(),
                }
            )
    return targets


def _parameter_model_inventory(
    model_inventory: tuple[dict[str, str], ...],
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    models = {
        (
            row["fit_algorithm_id"],
            row["model_configuration_id"],
            row["model_id"],
            row["model_semantic_version"],
            row["registered_model_slug"],
        )
        for row in model_inventory
    }
    evaluations = {
        (
            row["evaluation_algorithm_id"],
            row["evaluation_method"],
            row["horizon"],
            row["model_id"],
        )
        for row in model_inventory
    }
    return (
        [
            {
                "fit_algorithm_id": item[0],
                "model_configuration_id": item[1],
                "model_id": item[2],
                "model_semantic_version": item[3],
                "registered_model_slug": item[4],
            }
            for item in sorted(models)
        ],
        [
            {
                "evaluation_algorithm_id": item[0],
                "evaluation_method": item[1],
                "horizon": item[2],
                "model_id": item[3],
            }
            for item in sorted(evaluations)
        ],
    )


def _locator_hash(locator: SourceCellLocator) -> str:
    return canonical_sha256_id(locator.canonical_payload())


def _portfolio_amount_source(calculation_id: str, attempt_id: str) -> dict[str, str]:
    locator = SourceCellLocator(
        source_relative_path=RETAIL_ARTIFACT_PATHS[RETAIL_RESULT_CONTEXT_SCHEMA_NAME],
        source_schema_name=RETAIL_RESULT_CONTEXT_SCHEMA_NAME,
        source_schema_version=RETAIL_RESULT_SCHEMA_VERSION,
        source_primary_key={"attempt_id": attempt_id, "calculation_id": calculation_id},
        source_field="portfolio_amount",
    )
    return {"source_id": _locator_hash(locator), "source_role": "PORTFOLIO_AMOUNT"}


def _m4_risk_sources(
    advanced: ValidatedAdvancedRiskArtifactPackage,
) -> dict[tuple[str, str, str, float], _M4RiskCell]:
    sources: dict[tuple[str, str, str, float], _M4RiskCell] = {}
    for evaluation in advanced.evaluations:
        result = evaluation.model_result_payload()
        table = next(
            (item for item in evaluation.tables if item.schema_name == "risk-summary"), None
        )
        if table is None:
            continue
        path = (
            f"models/{result['registered_model_slug']}/{result['model_id']}/evaluations/"
            f"{result['evaluation_method']}/tables/risk-summary.v2/part-00000.parquet"
        )
        for item in table.rows:
            row = item.as_mapping()
            for measure, field in (("VAR", "public_var"), ("ES", "public_es")):
                available = row["var_available"] if measure == "VAR" else row["es_available"]
                if not available:
                    continue
                locator = SourceCellLocator(
                    source_relative_path=path,
                    source_schema_name="risk-summary",
                    source_schema_version=ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION,
                    source_primary_key={
                        "confidence_level": row["confidence_level"],
                        "evaluation_method": row["evaluation_method"],
                        "horizon": row["horizon"],
                        "model_id": row["model_id"],
                    },
                    source_field=field,
                )
                key = (
                    cast(str, row["evaluation_method"]),
                    cast(str, row["horizon"]),
                    measure,
                    cast(float, row["confidence_level"]),
                )
                if key in sources:
                    raise _error("RETAIL_ARTIFACT_M4_RISK_CELL_DUPLICATE", "risk-summary")
                sources[key] = _M4RiskCell(
                    source_input={
                        "source_id": _locator_hash(locator),
                        "source_role": "M4_RISK_CELL",
                    },
                    public_value=cast(float, row[field]),
                )
    return sources


def extract_retail_m4_source_evidence(source_m4_package: object) -> RetailM4SourceEvidence:
    """Extract persistence-neutral cells only after complete M4 semantic validation."""

    try:
        source = validate_sealed_package(source_m4_package)
    except PersistenceContractError as exc:
        raise _error(str(exc.code), exc.field) from None
    source_files = _files(source)
    if (
        RETAIL_SCHEMA_NAMES.intersection(dict(source.schema_catalog))
        or set(RETAIL_ARTIFACT_PATHS.values()).intersection(source_files)
        or any(path.startswith("results/") for path in source_files)
    ):
        raise _error("RETAIL_ARTIFACT_EXTENSION_ALREADY_PRESENT", "source_m4_package")
    try:
        calculation = _validated_calculation_manifest(
            source_files[CALCULATION_MANIFEST_PATH],
            package_calculation_id=source.calculation_id,
        )
        attempt = _validated_attempt_manifest(
            source_files[ATTEMPT_MANIFEST_PATH],
            calculation=calculation,
            package=source,
        )
    except PersistenceContractError as exc:
        raise _error(str(exc.code), exc.field) from None
    advanced = _validate_m4_model_subset(
        source,
        require_all_models=source.attempt_status
        in {AttemptStatus.COMPLETED, AttemptStatus.COMPLETED_WITH_WARNINGS},
    )
    lineage = _advanced_lineage(advanced)
    risk_sources = _m4_risk_sources(advanced)
    risk_cells = tuple(
        RetailM4RiskCellEvidence(
            method=method,
            horizon=horizon,
            measure=measure,
            confidence=confidence,
            public_value=cell.public_value,
            source_id=cell.source_input["source_id"],
        )
        for (method, horizon, measure, confidence), cell in sorted(risk_sources.items())
    )
    contributions: list[RetailM4ContributionEvidence] = []
    headline = next(
        (
            evaluation
            for evaluation in advanced.evaluations
            if evaluation.model_result_payload()["evaluation_method"]
            == "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D"
        ),
        None,
    )
    if headline is not None:
        result = headline.model_result_payload()
        base = (
            f"models/{result['registered_model_slug']}/{result['model_id']}/evaluations/"
            f"{result['evaluation_method']}/tables"
        )
        for contribution in (
            row.as_mapping()
            for table in headline.tables
            if table.schema_name == "contribution"
            for row in table.rows
            if row["confidence_level"] == 0.975
            and row["risk_measure"] == "ES"
            and row["aggregation_dimension"] == "POSITION"
        ):
            locator = SourceCellLocator(
                source_relative_path=f"{base}/contribution.v2/part-00000.parquet",
                source_schema_name="contribution",
                source_schema_version=ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION,
                source_primary_key={
                    "aggregation_dimension": contribution["aggregation_dimension"],
                    "confidence_level": contribution["confidence_level"],
                    "evaluation_method": contribution["evaluation_method"],
                    "horizon": contribution["horizon"],
                    "member_id": contribution["member_id"],
                    "model_id": contribution["model_id"],
                    "risk_measure": contribution["risk_measure"],
                },
                source_field="signed_loss_contribution",
            )
            contributions.append(
                RetailM4ContributionEvidence(
                    risk_factor_id=cast(str, contribution["member_id"]),
                    signed_loss_contribution=cast(float, contribution["signed_loss_contribution"]),
                    source_id=_locator_hash(locator),
                )
            )
    contributions.sort(key=lambda row: row.risk_factor_id)
    if len({row.risk_factor_id for row in contributions}) != len(contributions):
        raise _error("RETAIL_ARTIFACT_M4_CONTRIBUTION_DUPLICATE", "contribution")
    model_inventory = tuple(
        RetailM4ModelEvidence(**row)
        for row in cast(tuple[dict[str, str], ...], lineage["model_inventory"])
    )
    return RetailM4SourceEvidence(
        package=source,
        calculation=calculation,
        attempt=attempt,
        algorithm_versions=cast(tuple[tuple[str, str], ...], lineage["algorithm_versions"]),
        model_inventory=model_inventory,
        ordered_risk_factor_ids=cast(tuple[str, ...], lineage["ordered_risk_factor_ids"]),
        risk_cells=risk_cells,
        headline_contributions=tuple(contributions),
        block_count=cast(int, lineage["block_count"]),
        scenario_count=cast(int, lineage["scenario_count"]),
    )


def extract_retail_m4_display_evidence(
    extension: object,
) -> tuple[tuple[RetailM4DisplayCellEvidence, ...], tuple[RetailM4TailEpisodeEvidence, ...]]:
    """Expose only fixed display cells after complete retail/M4 semantic validation."""

    if type(extension) is not ValidatedRetailResultExtension:
        raise _error("RETAIL_ARTIFACT_BUILD_INPUT_INVALID", "extension")
    checked = validate_retail_result_package(extension.package)
    cells: list[RetailM4DisplayCellEvidence] = []
    episodes: list[RetailM4TailEpisodeEvidence] = []
    for evaluation in checked.advanced_risk.evaluations:
        result = evaluation.model_result_payload()
        base = (
            f"models/{result['registered_model_slug']}/{result['model_id']}/evaluations/"
            f"{result['evaluation_method']}/tables"
        )
        risk_table = next(
            (table for table in evaluation.tables if table.schema_name == "risk-summary"),
            None,
        )
        if risk_table is not None:
            for row_object in risk_table.rows:
                row = row_object.as_mapping()
                key = {
                    "confidence_level": row["confidence_level"],
                    "evaluation_method": row["evaluation_method"],
                    "horizon": row["horizon"],
                    "model_id": row["model_id"],
                }
                field_names: list[str] = []
                if row["var_available"]:
                    field_names.append("public_var")
                if row["es_available"]:
                    field_names.append("public_es")
                field_names.extend(
                    name
                    for name in (
                        "observed_scenario_count",
                        "es_effective_tail_count",
                        "es_distinct_source_cluster_count",
                        "es_source_concentration",
                    )
                    if row[name] is not None
                )
                for field in field_names:
                    value = row[field]
                    if type(value) not in {float, int, str}:
                        raise _error("RETAIL_ARTIFACT_M4_PACKAGE_INVALID", field)
                    cells.append(
                        RetailM4DisplayCellEvidence(
                            confidence=cast(float, row["confidence_level"]),
                            field=field,
                            horizon=cast(str, row["horizon"]),
                            method=cast(str, row["evaluation_method"]),
                            source_locator=SourceCellLocator(
                                source_relative_path=(f"{base}/risk-summary.v2/part-00000.parquet"),
                                source_schema_name="risk-summary",
                                source_schema_version=ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION,
                                source_primary_key=key,
                                source_field=field,
                            ),
                            value=cast(float | int | str, value),
                        )
                    )
        if result["evaluation_method"] not in {
            "DETERMINISTIC_FILTERED_HISTORICAL_1D",
            "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
        }:
            continue
        tail_table = next(
            (table for table in evaluation.tables if table.schema_name == "tail-scenario"),
            None,
        )
        if tail_table is None:
            continue
        selected = sorted(
            (row.as_mapping() for row in tail_table.rows if row["confidence_level"] == 0.975),
            key=lambda row: cast(int, row["tail_rank"]),
        )[:5]
        for row in selected:
            episodes.append(
                RetailM4TailEpisodeEvidence(
                    confidence=cast(float, row["confidence_level"]),
                    horizon=cast(str, row["horizon"]),
                    loss=cast(float, row["loss"]),
                    method=cast(str, row["evaluation_method"]),
                    scenario_id=cast(str, row["scenario_id"]),
                    source_end_session=cast(date | None, row["source_end_session"]),
                    source_locator=SourceCellLocator(
                        source_relative_path=(f"{base}/tail-scenario.v2/part-00000.parquet"),
                        source_schema_name="tail-scenario",
                        source_schema_version=ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION,
                        source_primary_key={
                            "confidence_level": row["confidence_level"],
                            "evaluation_method": row["evaluation_method"],
                            "horizon": row["horizon"],
                            "model_id": row["model_id"],
                            "scenario_id": row["scenario_id"],
                            "tail_rank": row["tail_rank"],
                            "tail_set_id": row["tail_set_id"],
                        },
                        source_field="loss",
                    ),
                    source_start_session=cast(date | None, row["source_start_session"]),
                    tail_rank=cast(int, row["tail_rank"]),
                )
            )
    return (
        tuple(
            sorted(
                cells,
                key=lambda row: (
                    row.horizon,
                    row.method,
                    row.confidence,
                    row.field,
                ),
            )
        ),
        tuple(
            sorted(
                episodes,
                key=lambda row: (row.horizon, row.method, row.tail_rank, row.scenario_id),
            )
        ),
    )


def _metric_cell(metric_id: str) -> tuple[str, float]:
    cell = metric_id.split(".")[-1]
    measure, confidence = cell.split("_")
    return measure.upper(), {"95": 0.95, "975": 0.975, "99": 0.99}[confidence]


def _expected_metric_sources(
    metric_id: str,
    *,
    availability: str,
    context: dict[str, Any],
    advanced_sources: dict[tuple[str, str, str, float], _M4RiskCell],
) -> tuple[dict[str, str], ...]:
    if availability != "AVAILABLE":
        return ()
    if metric_id in {"sector_concentration", "scenario_var_contribution"}:
        return ()
    if metric_id.startswith("risk_fraction."):
        _, method_token, horizon_token, _ = metric_id.split(".")
        measure, confidence = _metric_cell(metric_id)
        key = (
            method_token.upper(),
            "ONE_US_SESSION" if horizon_token == "one_session" else "TEN_US_SESSIONS",
            measure,
            confidence,
        )
        cell = advanced_sources.get(key)
        if cell is None:
            raise _error("RETAIL_ARTIFACT_SOURCE_INPUT_INVALID", metric_id)
        values = [
            cell.source_input,
            _portfolio_amount_source(context["calculation_id"], context["attempt_id"]),
        ]
    elif metric_id.startswith("model_range."):
        _, horizon_token, _, _, unit_token = metric_id.split(".")
        measure, confidence = _metric_cell("x." + metric_id.split(".")[2])
        methods = (
            _ONE_SESSION_METHODS[:-1] if horizon_token == "one_session" else _TEN_SESSION_METHODS
        )
        horizon = "ONE_US_SESSION" if horizon_token == "one_session" else "TEN_US_SESSIONS"
        values = [
            advanced_sources[(method, horizon, measure, confidence)].source_input
            for method in methods
            if (method, horizon, measure, confidence) in advanced_sources
        ]
        if len(values) < 2:
            raise _error("RETAIL_ARTIFACT_SOURCE_INPUT_INVALID", metric_id)
        if unit_token == "portfolio_fraction":
            values.append(
                _portfolio_amount_source(context["calculation_id"], context["attempt_id"])
            )
    else:
        roles = {
            "annualized_portfolio_volatility": ("PORTFOLIO_SNAPSHOT", "RETURN_SNAPSHOT"),
            "diversification_benefit_absolute": ("PORTFOLIO_SNAPSHOT", "RETURN_SNAPSHOT"),
            "diversification_benefit_relative": ("PORTFOLIO_SNAPSHOT", "RETURN_SNAPSHOT"),
            "effective_holdings": ("PORTFOLIO_SNAPSHOT",),
            "hhi": ("PORTFOLIO_SNAPSHOT",),
            "maximum_drawdown": ("PORTFOLIO_SNAPSHOT", "RETURN_SNAPSHOT"),
            "spy_beta": (
                "BENCHMARK_RETURN_SNAPSHOT",
                "PORTFOLIO_SNAPSHOT",
                "RETURN_SNAPSHOT",
            ),
            "spy_correlation": (
                "BENCHMARK_RETURN_SNAPSHOT",
                "PORTFOLIO_SNAPSHOT",
                "RETURN_SNAPSHOT",
            ),
        }[metric_id]
        identities = {
            "BENCHMARK_RETURN_SNAPSHOT": context["benchmark"]["return_snapshot_id"],
            "PORTFOLIO_SNAPSHOT": context["portfolio_snapshot_id"],
            "RETURN_SNAPSHOT": context["return_snapshot_id"],
        }
        values = [{"source_id": identities[role], "source_role": role} for role in roles]
    return tuple(sorted(values, key=lambda item: (item["source_role"], item["source_id"])))


def _expected_m4_metric_state(
    metric_id: str,
    *,
    context: dict[str, Any],
    advanced_sources: dict[tuple[str, str, str, float], _M4RiskCell],
) -> tuple[str, str | None, tuple[dict[str, str], ...], float | None] | None:
    """Derive M4-backed availability independently of the claimed retail row."""

    if metric_id.startswith("risk_fraction."):
        _, method_token, horizon_token, _ = metric_id.split(".")
        measure, confidence = _metric_cell(metric_id)
        key = (
            method_token.upper(),
            "ONE_US_SESSION" if horizon_token == "one_session" else "TEN_US_SESSIONS",
            measure,
            confidence,
        )
        cell = advanced_sources.get(key)
        if cell is None:
            return "NOT_AVAILABLE", "SOURCE_CAPABILITY_UNAVAILABLE", (), None
        inputs = (
            cell.source_input,
            _portfolio_amount_source(context["calculation_id"], context["attempt_id"]),
        )
        return (
            "AVAILABLE",
            None,
            tuple(sorted(inputs, key=lambda item: (item["source_role"], item["source_id"]))),
            cell.public_value / cast(float, context["portfolio_amount"]),
        )
    if metric_id.startswith("model_range."):
        _, horizon_token, _, _, unit_token = metric_id.split(".")
        measure, confidence = _metric_cell("x." + metric_id.split(".")[2])
        methods = (
            _ONE_SESSION_METHODS[:-1] if horizon_token == "one_session" else _TEN_SESSION_METHODS
        )
        horizon = "ONE_US_SESSION" if horizon_token == "one_session" else "TEN_US_SESSIONS"
        cells = [
            advanced_sources[(method, horizon, measure, confidence)]
            for method in methods
            if (method, horizon, measure, confidence) in advanced_sources
        ]
        if len(cells) < 2:
            return "NOT_AVAILABLE", "MODEL_RANGE_INSUFFICIENT", (), None
        range_inputs = [cell.source_input for cell in cells]
        if unit_token == "portfolio_fraction":
            range_inputs.append(
                _portfolio_amount_source(context["calculation_id"], context["attempt_id"])
            )
        values = [cell.public_value for cell in cells]
        statistic = metric_id.split(".")[3]
        raw_value = {
            "dispersion": max(values) - min(values),
            "maximum": max(values),
            "minimum": min(values),
        }[statistic]
        if unit_token == "portfolio_fraction":
            raw_value /= cast(float, context["portfolio_amount"])
        return (
            "AVAILABLE",
            None,
            tuple(sorted(range_inputs, key=lambda item: (item["source_role"], item["source_id"]))),
            raw_value,
        )
    return None


def _validate_context(
    value: object,
    *,
    calculation: CalculationIdentity,
    attempt_id: str,
    attempt_status: str,
    advanced: ValidatedAdvancedRiskArtifactPackage,
) -> dict[str, Any]:
    _validate_schema(value, schema_name=RETAIL_RESULT_CONTEXT_SCHEMA_NAME)
    if type(value) is not dict:
        raise _error("RETAIL_ARTIFACT_SCHEMA_MISMATCH", RETAIL_RESULT_CONTEXT_SCHEMA_NAME)
    context = cast(dict[str, Any], value)
    lineage = _advanced_lineage(advanced)
    model_inventory = cast(tuple[dict[str, str], ...], lineage["model_inventory"])
    headline_inventory = next(
        (
            row
            for row in model_inventory
            if row["evaluation_method"] == "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D"
            and row["horizon"] == "TEN_US_SESSIONS"
        ),
        None,
    )
    expected_headline_method = (
        None
        if headline_inventory is None
        else (
            f"{headline_inventory['evaluation_method']}:"
            f"{headline_inventory['model_semantic_version']}"
        )
    )
    if (
        context["calculation_id"] != calculation.calculation_id
        or context["attempt_id"] != attempt_id
        or context["status"] != attempt_status
        or context["calendar_id"] != US_EQUITIES_CALENDAR_ID
        or context["calendar_version"] != US_EQUITIES_CALENDAR_VERSION
        or context["horizon_sessions"] != [1, 10]
        or context["target_sessions"] != _exact_target_sessions(context["as_of_session"])
        or context["headline_horizon_sessions"] != 10
        or context["headline_target_session"] != context["target_sessions"][1]["target_session"]
        or context["headline_method_model_version"] != expected_headline_method
        or context["headline_scenario_block_count"]
        != f"{context['scenario_count']} scenarios / {context['block_count']} blocks"
    ):
        raise _error("RETAIL_ARTIFACT_LINEAGE_MISMATCH", RETAIL_RESULT_CONTEXT_SCHEMA_NAME)
    parameters = _calculation_parameters(calculation)
    benchmark = cast(dict[str, Any], context["benchmark"])
    parameter_models, parameter_evaluations = _parameter_model_inventory(model_inventory)
    expected_algorithm_versions = [
        {"algorithm_id": algorithm_id, "version": version}
        for algorithm_id, version in sorted(
            cast(tuple[tuple[str, str], ...], lineage["algorithm_versions"])
            + (("RETAIL_ANALYTICS_V1", RETAIL_RESULT_SCHEMA_VERSION + ".0"),)
        )
    ]
    expected_parameter_values = {
        "as_of_session": context["as_of_session"],
        "benchmark_market_snapshot_id": benchmark["market_snapshot_id"],
        "benchmark_policy_id": benchmark["policy_id"],
        "benchmark_provider_vintage_id": benchmark["provider_vintage_id"],
        "benchmark_resolution_id": benchmark["resolution_id"],
        "benchmark_return_snapshot_id": benchmark["return_snapshot_id"],
        "benchmark_security_id": benchmark["security_id"],
        "calendar_id": context["calendar_id"],
        "calendar_version": context["calendar_version"],
        "evaluation_inventory": parameter_evaluations,
        "forecast_issue_time": context["forecast_issue_time"],
        "freshness_state": context["freshness_state"],
        "historical_mode": context["historical_mode"],
        "history_origin": context["history_origin"],
        "market_data_cutoff": context["market_data_cutoff"],
        "model_inventory": parameter_models,
        "ordered_risk_factor_ids": context["ordered_risk_factor_ids"],
        "portfolio_amount": context["portfolio_amount"],
        "provider_id": context["provider_id"],
        "provider_policy_id": context["provider_policy_id"],
        "provider_vintage_id": context["provider_vintage_id"],
        "portfolio_mode": context["portfolio_mode"],
        "retail_analytics_policy_id": context["retail_analytics_policy_id"],
        "retail_display_policy_id": context["retail_display_policy_id"],
        "return_snapshot_id": context["return_snapshot_id"],
        "target_sessions": context["target_sessions"],
        "target_session_policy_id": context["target_session_policy_id"],
    }
    try:
        cutoff = canonical_instant(parse_aware_instant(context["market_data_cutoff"]))
        issued = parse_aware_instant(context["forecast_issue_time"])
    except ValueError:
        raise _error(
            "RETAIL_ARTIFACT_LINEAGE_MISMATCH", RETAIL_RESULT_CONTEXT_SCHEMA_NAME
        ) from None
    if (
        context["calculation_parameters_id"] != canonical_sha256_id(parameters)
        or any(
            parameters.get(key) != expected for key, expected in expected_parameter_values.items()
        )
        or canonical_instant(calculation.as_of_timestamp) != cutoff
        or issued < parse_aware_instant(cutoff)
        or context["portfolio_snapshot_id"] != calculation.portfolio_snapshot_id
        or context["market_snapshot_id"] != calculation.market_snapshot_id
        or lineage["portfolio_snapshot_ids"] != {context["portfolio_snapshot_id"]}
        or lineage["return_snapshot_ids"] != {context["return_snapshot_id"]}
        or (
            lineage["market_snapshot_ids"]
            and lineage["market_snapshot_ids"] != {context["market_snapshot_id"]}
        )
        or tuple(context["ordered_risk_factor_ids"]) != lineage["ordered_risk_factor_ids"]
        or lineage["as_of_sessions"] != {context["as_of_session"]}
        or lineage["market_data_cutoffs"] != {context["market_data_cutoff"]}
        or lineage["historical_modes"] != {context["historical_mode"]}
        or context["algorithm_versions"] != expected_algorithm_versions
        or context["model_inventory"] != list(model_inventory)
        or context["scenario_count"] != lineage["scenario_count"]
        or context["block_count"] != lineage["block_count"]
    ):
        raise _error("RETAIL_ARTIFACT_LINEAGE_MISMATCH", RETAIL_RESULT_CONTEXT_SCHEMA_NAME)
    _assert_canonical_identifiers(context["ordered_security_ids"], field="ordered_security_ids")
    for field, key in (
        ("algorithm_versions", "algorithm_id"),
        ("capability_states", "capability_id"),
    ):
        values = [row[key] for row in context[field]]
        _assert_canonical_identifiers(values, field=field)
    inventory_keys = [
        (
            row["registered_model_slug"],
            row["model_id"],
            row["evaluation_method"],
            row["horizon"],
        )
        for row in context["model_inventory"]
    ]
    if inventory_keys != sorted(inventory_keys) or len(set(inventory_keys)) != len(inventory_keys):
        raise _error("RETAIL_ARTIFACT_ROW_ORDER_INVALID", "model_inventory")
    for field in ("warning_codes", "fallback_codes", "exclusion_codes", "limitation_codes"):
        _assert_canonical_identifiers(context[field], field=field)
    for row in context["capability_states"]:
        available = row["availability"] == "AVAILABLE"
        if available != (row["reason_code"] is None):
            raise _error("RETAIL_ARTIFACT_AVAILABILITY_INVALID", "capability_states")
    return context


def _validate_analytics(
    value: object,
    *,
    calculation_id: str,
    attempt_id: str,
    context: dict[str, Any],
    advanced: ValidatedAdvancedRiskArtifactPackage,
) -> tuple[dict[str, Any], ...]:
    _validate_schema(value, schema_name=RETAIL_ANALYTICS_SCHEMA_NAME)
    rows = _typed_rows(value, schema_name=RETAIL_ANALYTICS_SCHEMA_NAME)
    _assert_sorted_unique(rows, key_fields=("metric_id",), schema_name=RETAIL_ANALYTICS_SCHEMA_NAME)
    if tuple(cast(str, row["metric_id"]) for row in rows) != RETAIL_METRIC_IDS:
        raise _error("RETAIL_ARTIFACT_METRIC_REGISTRY_INVALID", "metric_id")
    if any(
        row["calculation_id"] != calculation_id or row["attempt_id"] != attempt_id for row in rows
    ):
        raise _error("RETAIL_ARTIFACT_LINEAGE_MISMATCH", RETAIL_ANALYTICS_SCHEMA_NAME)
    by_id = {cast(str, row["metric_id"]): row for row in rows}
    advanced_sources = _m4_risk_sources(advanced)
    for metric_id, row in by_id.items():
        section, unit, algorithm, window_kind = _metric_shape(metric_id)
        if (row["section_id"], row["unit"], row["algorithm_id"]) != (
            section,
            unit,
            algorithm,
        ):
            raise _error("RETAIL_ARTIFACT_METRIC_SHAPE_INVALID", metric_id)
        inputs = _assert_source_inputs(row["source_inputs"], field=metric_id)
        _validate_metric_window(row, window_kind)
        expected_state = _expected_m4_metric_state(
            metric_id, context=context, advanced_sources=advanced_sources
        )
        if expected_state is None:
            expected_inputs = _expected_metric_sources(
                metric_id,
                availability=cast(str, row["availability"]),
                context=context,
                advanced_sources=advanced_sources,
            )
        else:
            expected_availability, expected_reason, expected_inputs, expected_value = expected_state
            if (
                row["availability"] != expected_availability
                or row["reason_code"] != expected_reason
                or row["raw_value"] != expected_value
            ):
                raise _error("RETAIL_ARTIFACT_AVAILABILITY_INVALID", metric_id)
        if inputs != expected_inputs:
            raise _error("RETAIL_ARTIFACT_SOURCE_INPUT_INVALID", metric_id)
    governed = by_id.get("sector_concentration")
    scenario_var = by_id.get("scenario_var_contribution")
    if governed is None or (
        governed["availability"],
        governed["raw_value"],
        governed["reason_code"],
    ) != ("NOT_AVAILABLE", None, "GOVERNED_TAXONOMY_UNAVAILABLE"):
        raise _error("RETAIL_ARTIFACT_GOVERNED_UNAVAILABLE_INVALID", "sector_concentration")
    if scenario_var is None or (
        scenario_var["availability"],
        scenario_var["raw_value"],
        scenario_var["reason_code"],
    ) != (
        "NOT_APPLICABLE",
        None,
        "SCENARIO_VAR_CONTRIBUTION_UNAVAILABLE",
    ):
        raise _error(
            "RETAIL_ARTIFACT_GOVERNED_UNAVAILABLE_INVALID",
            "scenario_var_contribution",
        )
    return rows


def _validate_holdings(
    value: object,
    *,
    calculation_id: str,
    attempt_id: str,
    ordered_security_ids: tuple[str, ...],
    ordered_risk_factor_ids: tuple[str, ...],
    advanced: ValidatedAdvancedRiskArtifactPackage,
) -> tuple[dict[str, Any], ...]:
    _validate_schema(value, schema_name=RETAIL_HOLDING_SCHEMA_NAME)
    rows = _typed_rows(value, schema_name=RETAIL_HOLDING_SCHEMA_NAME)
    _assert_sorted_unique(rows, key_fields=("security_id",), schema_name=RETAIL_HOLDING_SCHEMA_NAME)
    if tuple(cast(str, row["security_id"]) for row in rows) != ordered_security_ids:
        raise _error("RETAIL_ARTIFACT_LINEAGE_MISMATCH", "ordered_security_ids")
    if tuple(cast(str, row["risk_factor_id"]) for row in rows) != ordered_risk_factor_ids or len(
        set(row["risk_factor_id"] for row in rows)
    ) != len(rows):
        raise _error("RETAIL_ARTIFACT_LINEAGE_MISMATCH", "ordered_risk_factor_ids")
    headline = next(
        (
            evaluation
            for evaluation in advanced.evaluations
            if evaluation.model_result_payload()["evaluation_method"]
            == "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D"
        ),
        None,
    )
    expected_sources: dict[str, tuple[dict[str, str], ...]] = {}
    expected_usd: dict[str, float] = {}
    headline_public_es: float | None = None
    if headline is not None:
        result = headline.model_result_payload()
        base = (
            f"models/{result['registered_model_slug']}/{result['model_id']}/evaluations/"
            f"{result['evaluation_method']}/tables"
        )
        risk_row = next(
            row.as_mapping()
            for table in headline.tables
            if table.schema_name == "risk-summary"
            for row in table.rows
            if row["confidence_level"] == 0.975
        )
        risk_locator = SourceCellLocator(
            source_relative_path=f"{base}/risk-summary.v2/part-00000.parquet",
            source_schema_name="risk-summary",
            source_schema_version=ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION,
            source_primary_key={
                "confidence_level": risk_row["confidence_level"],
                "evaluation_method": risk_row["evaluation_method"],
                "horizon": risk_row["horizon"],
                "model_id": risk_row["model_id"],
            },
            source_field="public_es",
        )
        if risk_row["es_available"]:
            headline_public_es = cast(float, risk_row["public_es"])
        for contribution in (
            row.as_mapping()
            for table in headline.tables
            if table.schema_name == "contribution"
            for row in table.rows
            if row["confidence_level"] == 0.975
            and row["risk_measure"] == "ES"
            and row["aggregation_dimension"] == "POSITION"
        ):
            locator = SourceCellLocator(
                source_relative_path=f"{base}/contribution.v2/part-00000.parquet",
                source_schema_name="contribution",
                source_schema_version=ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION,
                source_primary_key={
                    "aggregation_dimension": contribution["aggregation_dimension"],
                    "confidence_level": contribution["confidence_level"],
                    "evaluation_method": contribution["evaluation_method"],
                    "horizon": contribution["horizon"],
                    "member_id": contribution["member_id"],
                    "model_id": contribution["model_id"],
                    "risk_measure": contribution["risk_measure"],
                },
                source_field="signed_loss_contribution",
            )
            factor_id = cast(str, contribution["member_id"])
            expected_sources[factor_id] = tuple(
                sorted(
                    (
                        {
                            "source_id": _locator_hash(locator),
                            "source_role": "M4_CONTRIBUTION_CELL",
                        },
                        {
                            "source_id": _locator_hash(risk_locator),
                            "source_role": "M4_RISK_CELL",
                        },
                    ),
                    key=lambda item: (item["source_role"], item["source_id"]),
                )
            )
            expected_usd[factor_id] = cast(float, contribution["signed_loss_contribution"])
    for row in rows:
        if row["calculation_id"] != calculation_id or row["attempt_id"] != attempt_id:
            raise _error("RETAIL_ARTIFACT_LINEAGE_MISMATCH", RETAIL_HOLDING_SCHEMA_NAME)
        inputs = _assert_source_inputs(row["source_inputs"], field="holding_source_inputs")
        factor_id = cast(str, row["risk_factor_id"])
        expected = expected_sources.get(factor_id, ())
        capability_available = bool(expected) and headline_public_es not in {None, 0.0}
        if capability_available:
            expected_contribution = expected_usd.get(factor_id)
            valid = (
                row["headline_driver_availability"] == "AVAILABLE"
                and row["headline_driver_reason_code"] is None
                and inputs == expected
                and row["headline_es_contribution_usd"] == expected_contribution
                and row["headline_es_contribution_fraction"]
                == cast(float, expected_contribution) / cast(float, headline_public_es)
            )
        else:
            reason = (
                "HEADLINE_DRIVER_ZERO_PORTFOLIO_ES"
                if bool(expected) and headline_public_es == 0.0
                else "HEADLINE_DRIVER_SOURCE_UNAVAILABLE"
            )
            valid = (
                row["headline_driver_availability"] == "NOT_AVAILABLE"
                and row["headline_driver_reason_code"] == reason
                and row["headline_driver_rank"] is None
                and row["headline_es_contribution_usd"] is None
                and row["headline_es_contribution_fraction"] is None
                and not inputs
            )
        if not valid:
            raise _error("RETAIL_ARTIFACT_SOURCE_INPUT_INVALID", "holding_source_inputs")
    available_rows = [row for row in rows if row["headline_driver_availability"] == "AVAILABLE"]
    ranked = sorted(
        available_rows,
        key=lambda row: (-cast(float, row["headline_es_contribution_usd"]), row["security_id"]),
    )
    if any(row["headline_driver_rank"] != index for index, row in enumerate(ranked, start=1)):
        raise _error("RETAIL_ARTIFACT_HOLDING_RANK_INVALID", "headline_driver_rank")
    return rows


def _validate_correlations(
    value: object,
    *,
    calculation_id: str,
    attempt_id: str,
    ordered_security_ids: tuple[str, ...],
    return_snapshot_id: str,
) -> tuple[dict[str, Any], ...]:
    _validate_schema(value, schema_name=RETAIL_CORRELATION_SCHEMA_NAME)
    rows = _typed_rows(value, schema_name=RETAIL_CORRELATION_SCHEMA_NAME)
    _assert_sorted_unique(
        rows,
        key_fields=("row_security_id", "column_security_id"),
        schema_name=RETAIL_CORRELATION_SCHEMA_NAME,
    )
    expected_keys = tuple(
        (row_id, column_id) for row_id in ordered_security_ids for column_id in ordered_security_ids
    )
    observed_keys = tuple(
        (cast(str, row["row_security_id"]), cast(str, row["column_security_id"])) for row in rows
    )
    if observed_keys != expected_keys:
        raise _error("RETAIL_ARTIFACT_CORRELATION_MATRIX_INVALID", "matrix_keys")
    by_key = {key: row for key, row in zip(observed_keys, rows, strict=True)}
    window = (
        rows[0]["window_start_session"],
        rows[0]["window_end_session"],
        rows[0]["observation_count"],
    )
    for (row_id, column_id), row in by_key.items():
        if (
            row["calculation_id"] != calculation_id
            or row["attempt_id"] != attempt_id
            or row["algorithm_id"] != "RETAIL_HOLDING_CORRELATION_V1"
            or row["return_snapshot_id"] != return_snapshot_id
            or (
                row["window_start_session"],
                row["window_end_session"],
                row["observation_count"],
            )
            != window
            or row["window_start_session"] > row["window_end_session"]
            or (row_id == column_id and row["correlation"] != 1.0)
            or row["correlation"] != by_key[(column_id, row_id)]["correlation"]
        ):
            raise _error("RETAIL_ARTIFACT_CORRELATION_MATRIX_INVALID", "matrix_values")
    return rows


def _files(package: SealedPackage) -> dict[str, bytes]:
    return {artifact.relative_path: artifact.content for artifact in package.files}


def _model_subset(package: SealedPackage) -> SealedPackage:
    files = _files(package)
    calculation = _validated_calculation_manifest(
        files[CALCULATION_MANIFEST_PATH],
        package_calculation_id=package.calculation_id,
    )
    attempt = _validated_attempt_manifest(
        files[ATTEMPT_MANIFEST_PATH],
        calculation=calculation,
        package=package,
    )
    return build_sealed_package(
        calculation,
        attempt,
        package.result_envelope,
        {path: content for path, content in files.items() if path.startswith("models/")},
        {
            name: version
            for name, version in package.schema_catalog
            if name not in RETAIL_SCHEMA_NAMES
        },
    )


def _validate_m4_model_subset(
    package: SealedPackage, *, require_all_models: bool
) -> ValidatedAdvancedRiskArtifactPackage:
    """Validate unchanged M4 bytes without claiming a second physical seal."""

    model_catalog = {
        name: version for name, version in package.schema_catalog if name not in RETAIL_SCHEMA_NAMES
    }
    if (
        not model_catalog
        or set(model_catalog) - ALL_V2_SCHEMA_NAMES
        or any(version != _artifact_schema_version(name) for name, version in model_catalog.items())
    ):
        raise _error("RETAIL_ARTIFACT_M4_PACKAGE_INVALID", "schema_catalog")
    try:
        return validate_advanced_risk_artifact_package(
            _model_subset(package), require_all_models=require_all_models
        )
    except (AdvancedRiskArtifactError, PersistenceContractError) as exc:
        raise _error(str(exc.code), exc.field) from None


def validate_retail_result_package(package: object) -> ValidatedRetailResultExtension:
    """Validate the complete sealed M4 package and exactly four retail artifacts."""

    try:
        checked = validate_sealed_package(package)
    except PersistenceContractError as exc:
        raise _error(str(exc.code), exc.field) from None
    catalog = dict(checked.schema_catalog)
    retail_catalog = {name: catalog[name] for name in RETAIL_SCHEMA_NAMES if name in catalog}
    if retail_catalog != {name: _artifact_schema_version(name) for name in RETAIL_SCHEMA_NAMES}:
        raise _error("RETAIL_ARTIFACT_SCHEMA_CATALOG_MISMATCH", "schema_catalog")
    files = _files(checked)
    result_paths = {path for path in files if path.startswith("results/")}
    if result_paths != set(RETAIL_ARTIFACT_PATHS.values()):
        raise _error("RETAIL_ARTIFACT_PATH_INVALID", "results")
    payloads = {
        name: _decode_canonical_json(files[path], schema_name=name)
        for name, path in RETAIL_ARTIFACT_PATHS.items()
    }
    advanced = _validate_m4_model_subset(
        checked,
        require_all_models=checked.attempt_status
        in {AttemptStatus.COMPLETED, AttemptStatus.COMPLETED_WITH_WARNINGS},
    )
    files = _files(checked)
    try:
        calculation = _validated_calculation_manifest(
            files[CALCULATION_MANIFEST_PATH], package_calculation_id=checked.calculation_id
        )
    except PersistenceContractError as exc:
        raise _error(str(exc.code), exc.field) from None
    context = _validate_context(
        payloads[RETAIL_RESULT_CONTEXT_SCHEMA_NAME],
        calculation=calculation,
        attempt_id=checked.attempt_id,
        attempt_status=checked.attempt_status.value,
        advanced=advanced,
    )
    security_ids = tuple(cast(list[str], context["ordered_security_ids"]))
    analytics = _validate_analytics(
        payloads[RETAIL_ANALYTICS_SCHEMA_NAME],
        calculation_id=checked.calculation_id,
        attempt_id=checked.attempt_id,
        context=context,
        advanced=advanced,
    )
    holdings = _validate_holdings(
        payloads[RETAIL_HOLDING_SCHEMA_NAME],
        calculation_id=checked.calculation_id,
        attempt_id=checked.attempt_id,
        ordered_security_ids=security_ids,
        ordered_risk_factor_ids=tuple(cast(list[str], context["ordered_risk_factor_ids"])),
        advanced=advanced,
    )
    correlations = _validate_correlations(
        payloads[RETAIL_CORRELATION_SCHEMA_NAME],
        calculation_id=checked.calculation_id,
        attempt_id=checked.attempt_id,
        ordered_security_ids=security_ids,
        return_snapshot_id=cast(str, context["return_snapshot_id"]),
    )
    return ValidatedRetailResultExtension(
        package=checked,
        advanced_risk=advanced,
        context=context,
        analytics=analytics,
        holdings=holdings,
        correlations=correlations,
    )


def build_retail_result_sealed_package(
    *,
    source_m4_package: object,
    context_payload: object,
    analytics_payload: object,
    holdings_payload: object,
    correlations_payload: object,
) -> ValidatedRetailResultExtension:
    """Canonically append four already-computed retail payloads to immutable M4 bytes."""

    source_evidence = extract_retail_m4_source_evidence(source_m4_package)
    source = source_evidence.package
    source_files = _files(source)
    payloads = {
        RETAIL_RESULT_CONTEXT_SCHEMA_NAME: context_payload,
        RETAIL_ANALYTICS_SCHEMA_NAME: analytics_payload,
        RETAIL_HOLDING_SCHEMA_NAME: holdings_payload,
        RETAIL_CORRELATION_SCHEMA_NAME: correlations_payload,
    }
    try:
        encoded = {
            RETAIL_ARTIFACT_PATHS[name]: canonical_json_bytes(payload)
            for name, payload in payloads.items()
        }
    except (TypeError, ValueError, OverflowError):
        raise _error("RETAIL_ARTIFACT_BUILD_INPUT_INVALID", "payloads") from None
    artifacts = {
        path: content for path, content in source_files.items() if path not in _CONTROL_PATHS
    }
    artifacts.update(encoded)
    try:
        extended = build_sealed_package(
            source_evidence.calculation,
            source_evidence.attempt,
            source.result_envelope,
            artifacts,
            dict(source.schema_catalog)
            | {name: RETAIL_RESULT_SCHEMA_VERSION for name in RETAIL_SCHEMA_NAMES},
        )
    except PersistenceContractError as exc:
        raise _error(str(exc.code), exc.field) from None
    validated = validate_retail_result_package(extended)
    original_model_files = {
        path: content for path, content in source_files.items() if path.startswith("models/")
    }
    extended_model_files = {
        path: content
        for path, content in _files(validated.package).items()
        if path.startswith("models/")
    }
    if original_model_files != extended_model_files:
        raise _error("RETAIL_ARTIFACT_M4_BYTES_CHANGED", "models")
    return validated


def validate_retail_result_package_compatible(
    package: object,
    *,
    compatibility_evidence: object | None = None,
) -> RetailResultCompatibility:
    """Return explicit no-extension evidence for an unchanged legacy M4 package."""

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
                    route=CompatibilityRoute.RETAIL_RESULT_V1,
                )
            )
        except ReleaseCompatibilityError as exc:
            raise _error(exc.code, exc.field) from None
        retail_token = _COMPATIBLE_SCHEMA_VERSIONS.set(versions)
        advanced_token = _ADVANCED_COMPATIBLE_SCHEMA_VERSIONS.set(versions)
        writer_schemas = dict(compatibility_evidence.writer_schema_bytes)
        retail_schema_token = _COMPATIBLE_WRITER_SCHEMAS.set(writer_schemas)
        advanced_schema_token = _ADVANCED_COMPATIBLE_WRITER_SCHEMAS.set(writer_schemas)
        try:
            return validate_retail_result_package_compatible(package)
        finally:
            _ADVANCED_COMPATIBLE_WRITER_SCHEMAS.reset(advanced_schema_token)
            _COMPATIBLE_WRITER_SCHEMAS.reset(retail_schema_token)
            _ADVANCED_COMPATIBLE_SCHEMA_VERSIONS.reset(advanced_token)
            _COMPATIBLE_SCHEMA_VERSIONS.reset(retail_token)

    try:
        checked = validate_sealed_package(package)
    except PersistenceContractError as exc:
        raise _error(str(exc.code), exc.field) from None
    present = RETAIL_SCHEMA_NAMES.intersection(dict(checked.schema_catalog))
    files = _files(checked)
    present_paths = set(RETAIL_ARTIFACT_PATHS.values()).intersection(files)
    if not present and not present_paths:
        try:
            advanced = validate_advanced_risk_artifact_package(checked)
        except AdvancedRiskArtifactError as exc:
            raise _error(str(exc.code), exc.field) from None
        return RetailResultCompatibility(
            package=checked,
            advanced_risk=advanced,
            retail_extension=None,
            reason_code=FailureCode("DASHBOARD_PROJECTION_NOT_AVAILABLE"),
        )
    extension = validate_retail_result_package(checked)
    return RetailResultCompatibility(
        package=checked,
        advanced_risk=extension.advanced_risk,
        retail_extension=extension,
        reason_code=None,
    )


def _locator_primary_key(locator: SourceCellLocator) -> dict[str, object]:
    try:
        key = json.loads(locator.source_primary_key_json)
    except json.JSONDecodeError:
        raise _error("SOURCE_CELL_PRIMARY_KEY_INVALID", "source_primary_key") from None
    if type(key) is not dict:
        raise _error("SOURCE_CELL_PRIMARY_KEY_INVALID", "source_primary_key")
    return cast(dict[str, object], key)


def _require_full_key(
    key: dict[str, object], *, expected_fields: tuple[str, ...], field: str
) -> None:
    if tuple(key) != tuple(sorted(expected_fields)) or set(key) != set(expected_fields):
        raise _error("SOURCE_CELL_PRIMARY_KEY_INVALID", field)


def _read_retail_json_cell(
    package: SealedPackage, locator: SourceCellLocator, *, expected_attempt_id: str
) -> object:
    schema_name = locator.source_schema_name
    if schema_name not in RETAIL_SCHEMA_NAMES:
        raise _error("SOURCE_CELL_SCHEMA_MISMATCH", "source_schema_name")
    if locator.source_relative_path != RETAIL_ARTIFACT_PATHS[schema_name]:
        raise _error("SOURCE_CELL_PATH_MISMATCH", "source_relative_path")
    extension = validate_retail_result_package(package)
    source = _schema_source(schema_name)
    key_fields = tuple(cast(list[str], source["primary_key"]))
    primary_key = _locator_primary_key(locator)
    _require_full_key(primary_key, expected_fields=key_fields, field=schema_name)
    value: dict[str, Any] | None = None
    if schema_name == RETAIL_RESULT_CONTEXT_SCHEMA_NAME:
        context = extension.context
        if all(context[field] == primary_key[field] for field in key_fields):
            value = context
    else:
        rows = {
            RETAIL_ANALYTICS_SCHEMA_NAME: extension.analytics,
            RETAIL_HOLDING_SCHEMA_NAME: extension.holdings,
            RETAIL_CORRELATION_SCHEMA_NAME: extension.correlations,
        }[schema_name]
        matches = [
            row for row in rows if all(row[field] == primary_key[field] for field in key_fields)
        ]
        if len(matches) == 1:
            value = matches[0]
    if (
        value is None
        or value.get("attempt_id") != expected_attempt_id
        or locator.source_field not in value
    ):
        raise _error("SOURCE_CELL_NOT_FOUND", "source_primary_key")
    return value[locator.source_field]


def _parquet_schema_name(path: str) -> str | None:
    match = _MODEL_PART_PATTERN.fullmatch(path)
    return None if match is None else match.group(1)


def _read_v2_parquet_cell(
    package: SealedPackage, locator: SourceCellLocator, *, expected_attempt_id: str
) -> object:
    schema_name = _parquet_schema_name(locator.source_relative_path)
    if (
        schema_name is None
        or schema_name != locator.source_schema_name
        or schema_name not in ALL_V2_SCHEMA_NAMES
    ):
        raise _error("SOURCE_CELL_PATH_MISMATCH", "source_relative_path")
    if schema_name not in {
        "conditional-volatility-fit",
        "conditional-volatility-state",
        "student-t-profile",
        "risk-summary",
        "contribution",
        "scenario-pnl",
        "tail-scenario",
        "tail-scenario-position",
        "scenario-factor-state",
        "tail-cluster",
    }:
        raise _error("SOURCE_CELL_FORMAT_UNSUPPORTED", "source_schema_name")
    files = _files(package)
    content = files.get(locator.source_relative_path)
    if content is None:
        raise _error("SOURCE_CELL_NOT_FOUND", "source_relative_path")
    fields, key_fields, _ = _table_contract(schema_name)
    primary_key = _locator_primary_key(locator)
    _require_full_key(primary_key, expected_fields=key_fields, field=schema_name)
    names = tuple(field[0] for field in fields)
    if locator.source_field not in names:
        raise _error("SOURCE_CELL_NOT_FOUND", "source_field")
    try:
        parquet = pq.ParquetFile(pa.BufferReader(content))
        expected_schema = _arrow_schema(
            schema_name,
            calculation_id=package.calculation_id,
            attempt_id=expected_attempt_id,
        )
        if parquet.schema_arrow != expected_schema:
            raise ValueError
        matches: list[tuple[object, ...]] = []
        for batch in parquet.iter_batches(use_threads=False):
            if batch.schema != expected_schema:
                raise ValueError
            columns = [column.to_pylist() for column in batch.columns]
            for index in range(batch.num_rows):
                values = _checked_table_row_values(
                    schema_name,
                    tuple(column[index] for column in columns),
                )
                row = dict(zip(names, values, strict=True))
                if all(row[field] == primary_key[field] for field in key_fields):
                    matches.append(values)
    except (
        AdvancedRiskArtifactError,
        pa.ArrowException,
        OSError,
        TypeError,
        ValueError,
        OverflowError,
    ):
        raise _error("SOURCE_CELL_PARQUET_INVALID", schema_name) from None
    if len(matches) != 1:
        raise _error("SOURCE_CELL_NOT_FOUND", "source_primary_key")
    return matches[0][names.index(locator.source_field)]


def read_format_aware_source_cell(
    package: object,
    locator: object,
    *,
    expected_attempt_id: object,
    consumed_fields_understood: object,
) -> object:
    """Read one exact canonical JSON or validated v2 Parquet source cell."""

    if type(locator) is not SourceCellLocator:
        raise _error("SOURCE_CELL_LOCATOR_INVALID", "locator")
    session = _ACTIVE_SOURCE_CELL_SESSION.get()
    if session is not None and package is session.extension.package:
        return session.read(
            locator,
            expected_attempt_id=expected_attempt_id,
            consumed_fields_understood=consumed_fields_understood,
        )
    try:
        checked = validate_sealed_package(package)
    except PersistenceContractError as exc:
        raise _error(str(exc.code), exc.field) from None
    if type(expected_attempt_id) is not str or expected_attempt_id != checked.attempt_id:
        raise _error("SEALED_PACKAGE_ATTEMPT_MISMATCH", "attempt_id")
    catalog = dict(checked.schema_catalog)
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
        raise _error(str(exc.code), exc.field) from None
    if locator.source_relative_path.endswith(".json"):
        return _read_retail_json_cell(
            checked,
            locator,
            expected_attempt_id=expected_attempt_id,
        )
    if locator.source_relative_path.endswith(".parquet"):
        # Full M4 semantic validation precedes physical cell access.
        compatibility = validate_retail_result_package_compatible(checked)
        if compatibility.advanced_risk.package.attempt_id != expected_attempt_id:
            raise _error("SEALED_PACKAGE_ATTEMPT_MISMATCH", "attempt_id")
        return _read_v2_parquet_cell(
            checked,
            locator,
            expected_attempt_id=expected_attempt_id,
        )
    raise _error("SOURCE_CELL_FORMAT_UNSUPPORTED", "source_relative_path")


__all__ = [
    "RETAIL_ANALYTICS_SCHEMA_NAME",
    "RETAIL_ARTIFACT_PATHS",
    "RETAIL_CORRELATION_SCHEMA_NAME",
    "RETAIL_HOLDING_SCHEMA_NAME",
    "RETAIL_RESULT_CONTEXT_SCHEMA_NAME",
    "RETAIL_RESULT_SCHEMA_VERSION",
    "RETAIL_METRIC_IDS",
    "RETAIL_SCHEMA_NAMES",
    "RetailResultArtifactError",
    "RetailResultCompatibility",
    "RetailM4ContributionEvidence",
    "RetailM4DisplayCellEvidence",
    "RetailM4ModelEvidence",
    "RetailM4RiskCellEvidence",
    "RetailM4SourceEvidence",
    "RetailM4TailEpisodeEvidence",
    "ValidatedRetailResultExtension",
    "build_retail_result_sealed_package",
    "extract_retail_m4_source_evidence",
    "extract_retail_m4_display_evidence",
    "read_format_aware_source_cell",
    "retail_source_cell_read_session",
    "validate_retail_result_package",
    "validate_retail_result_package_compatible",
]
