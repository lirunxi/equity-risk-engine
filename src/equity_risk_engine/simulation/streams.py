"""Canonical deterministic normal streams for M3 normal-MC validation.

The mutable NumPy generator is constructed and consumed only inside the pure draw
boundary.  Callers receive immutable project-owned Python records and can reproduce a
stream only from its explicit root seed and semantic key.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
from typing import Final, cast

import numpy as np
import numpy.typing as npt

from equity_risk_engine.domain.calculation import CALCULATION_SCHEMA_VERSION
from equity_risk_engine.domain.canonical import canonical_json, canonical_json_bytes
from equity_risk_engine.domain.market_time import USEquitiesCalendar
from equity_risk_engine.models.contracts import EvaluationMethod, ModelFamily, StreamPurpose

NUMPY_GENERATOR_PCG64DXSM_ID: Final = "NUMPY_GENERATOR_PCG64DXSM_V1"
SEMANTIC_SEEDSEQUENCE_STREAMS_ID: Final = "SEMANTIC_SEEDSEQUENCE_STREAMS_V1"
NORMAL_DRAW_TRANSFORM_ORDER_ID: Final = "NUMPY_STANDARD_NORMAL_FLOAT64_SCENARIO_MAJOR_V1"
SEMANTIC_STREAM_SCHEMA_VERSION: Final = "1.0"
SEMANTIC_STREAM_DOMAIN_SEPARATOR: Final = 0x45524501

QUALIFIED_NUMPY_VERSION: Final = "2.4.6"
NORMAL_MC_REPLICATION_COUNT: Final = 20
MAX_ROOT_SEED: Final = (1 << 128) - 1
MAX_REPLICATION_SCENARIO_COUNT: Final = 100_000_000

_SHA256_ID: Final = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)


class SemanticStreamError(ValueError):
    """Stable fail-closed validation error for semantic streams."""

    __slots__ = ("code", "field")

    def __init__(self, code: str, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> SemanticStreamError:
    return SemanticStreamError(code, field=field)


def _require_qualified_numpy() -> str:
    if np.__version__ != QUALIFIED_NUMPY_VERSION:
        raise RuntimeError("installed NumPy does not match the qualified semantic-stream version")
    return np.__version__


def _require_date(value: object, *, field: str) -> date:
    if isinstance(value, datetime) or not isinstance(value, date):
        raise _error("SEMANTIC_STREAM_DATE_INVALID", field)
    return value


def _validate_replication_index(value: object) -> int:
    if type(value) is not int or not 0 <= value < NORMAL_MC_REPLICATION_COUNT:
        raise _error("SEMANTIC_STREAM_REPLICATION_INVALID", "replication_index")
    return value


def _validate_scenario_count(value: object) -> int:
    if type(value) is not int or value <= 0 or value > MAX_REPLICATION_SCENARIO_COUNT:
        raise _error("SEMANTIC_STREAM_SCENARIO_COUNT_INVALID", "replication_scenario_count")
    return value


def _validate_root_seed(value: object) -> int:
    if type(value) is not int or not 0 <= value <= MAX_ROOT_SEED:
        raise _error("SEMANTIC_STREAM_ROOT_SEED_INVALID", "root_seed")
    return value


@dataclass(frozen=True, slots=True, init=False)
class SemanticStreamKey:
    """Exact D118 semantic key for one normal-MC replication stream."""

    calculation_schema_version: str
    child_calculation_id: str
    evaluation_method: EvaluationMethod
    forecast_session: date
    model_family: ModelFamily
    purpose: StreamPurpose
    replication_index: int
    stream_schema_version: str
    target_session: date

    def __init__(
        self,
        *,
        calculation_schema_version: object,
        child_calculation_id: object,
        evaluation_method: object,
        forecast_session: object,
        model_family: object,
        purpose: object,
        replication_index: object,
        stream_schema_version: object,
        target_session: object,
    ) -> None:
        if (
            type(calculation_schema_version) is not str
            or calculation_schema_version != CALCULATION_SCHEMA_VERSION
        ):
            raise _error("SEMANTIC_STREAM_SCHEMA_INVALID", "calculation_schema_version")
        if (
            type(child_calculation_id) is not str
            or _SHA256_ID.fullmatch(child_calculation_id) is None
        ):
            raise _error("SEMANTIC_STREAM_CALCULATION_ID_INVALID", "child_calculation_id")
        if type(evaluation_method) is not EvaluationMethod or (
            evaluation_method is not EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION
        ):
            raise _error("SEMANTIC_STREAM_METHOD_INVALID", "evaluation_method")
        if type(model_family) is not ModelFamily or model_family is not ModelFamily.DELTA_NORMAL:
            raise _error("SEMANTIC_STREAM_MODEL_FAMILY_INVALID", "model_family")
        if type(purpose) is not StreamPurpose:
            raise _error("SEMANTIC_STREAM_PURPOSE_INVALID", "purpose")
        if (
            type(stream_schema_version) is not str
            or stream_schema_version != SEMANTIC_STREAM_SCHEMA_VERSION
        ):
            raise _error("SEMANTIC_STREAM_SCHEMA_INVALID", "stream_schema_version")

        checked_forecast = _require_date(forecast_session, field="forecast_session")
        checked_target = _require_date(target_session, field="target_session")
        calendar = USEquitiesCalendar()
        try:
            calendar.session(checked_forecast)
        except ValueError:
            raise _error("SEMANTIC_STREAM_FORECAST_SESSION_INVALID", "forecast_session") from None
        try:
            expected_target = calendar.next_session(checked_forecast).session_date
        except ValueError:
            raise _error("SEMANTIC_STREAM_TARGET_SESSION_INVALID", "target_session") from None
        if checked_target != expected_target:
            raise _error("SEMANTIC_STREAM_TARGET_SESSION_INVALID", "target_session")

        object.__setattr__(self, "calculation_schema_version", CALCULATION_SCHEMA_VERSION)
        object.__setattr__(self, "child_calculation_id", child_calculation_id)
        object.__setattr__(self, "evaluation_method", evaluation_method)
        object.__setattr__(self, "forecast_session", checked_forecast)
        object.__setattr__(self, "model_family", model_family)
        object.__setattr__(self, "purpose", purpose)
        object.__setattr__(
            self, "replication_index", _validate_replication_index(replication_index)
        )
        object.__setattr__(self, "stream_schema_version", SEMANTIC_STREAM_SCHEMA_VERSION)
        object.__setattr__(self, "target_session", checked_target)

    def canonical_payload(self) -> dict[str, object]:
        """Return the exact nine-key semantic identity payload."""

        return {
            "calculation_schema_version": self.calculation_schema_version,
            "child_calculation_id": self.child_calculation_id,
            "evaluation_method": self.evaluation_method.value,
            "forecast_session": self.forecast_session,
            "model_family": self.model_family.value,
            "purpose": self.purpose.value,
            "replication_index": self.replication_index,
            "stream_schema_version": self.stream_schema_version,
            "target_session": self.target_session,
        }

    def canonical_json(self) -> str:
        """Return the exact canonical UTF-8 JSON preimage as text."""

        return canonical_json(self.canonical_payload())


def replication_id(replication_index: object) -> str:
    """Return the accepted zero-based fixed-width replication identifier."""

    checked = _validate_replication_index(replication_index)
    return f"rep-{checked:04d}"


def scenario_id(replication_index: object, scenario_index: object) -> str:
    """Return the accepted zero-based replication/scenario identifier."""

    checked_replication = _validate_replication_index(replication_index)
    if type(scenario_index) is not int or not 0 <= scenario_index < MAX_REPLICATION_SCENARIO_COUNT:
        raise _error("SEMANTIC_STREAM_SCENARIO_INDEX_INVALID", "scenario_index")
    return f"{replication_id(checked_replication)}/scenario-{scenario_index:08d}"


@dataclass(frozen=True, slots=True)
class SemanticStreamEvidence:
    """Immutable reconstruction evidence for one semantic child stream."""

    root_seed: int
    semantic_key: SemanticStreamKey
    semantic_key_canonical_json: str
    semantic_key_sha256: str
    digest_words: tuple[int, int, int, int, int, int, int, int]
    spawn_key: tuple[int, int, int, int, int, int, int, int, int]
    numpy_version: str
    seed_sequence_identity: str
    seed_sequence_version: str
    generator_identity: str
    bit_generator_identity: str
    generator_algorithm_id: str
    bit_generator_algorithm_id: str
    stream_derivation_algorithm_id: str
    normal_transform_algorithm_id: str
    draw_order_algorithm_id: str
    replication_index: int
    replication_id: str
    replication_scenario_count: int
    scenario_index_range: tuple[int, int]
    scenario_id_range: tuple[str, str]

    def canonical_payload(self) -> dict[str, object]:
        """Return complete JSON-canonical reconstruction evidence."""

        return {
            "bit_generator_algorithm_id": self.bit_generator_algorithm_id,
            "bit_generator_identity": self.bit_generator_identity,
            "digest_words": list(self.digest_words),
            "draw_order_algorithm_id": self.draw_order_algorithm_id,
            "generator_algorithm_id": self.generator_algorithm_id,
            "generator_identity": self.generator_identity,
            "normal_transform_algorithm_id": self.normal_transform_algorithm_id,
            "numpy_version": self.numpy_version,
            "replication_id": self.replication_id,
            "replication_index": self.replication_index,
            "replication_scenario_count": self.replication_scenario_count,
            "root_seed": self.root_seed,
            "scenario_id_range": list(self.scenario_id_range),
            "scenario_index_range": list(self.scenario_index_range),
            "seed_sequence_identity": self.seed_sequence_identity,
            "seed_sequence_version": self.seed_sequence_version,
            "semantic_key": self.semantic_key.canonical_payload(),
            "semantic_key_canonical_json": self.semantic_key_canonical_json,
            "semantic_key_sha256": self.semantic_key_sha256,
            "spawn_key": list(self.spawn_key),
            "stream_derivation_algorithm_id": self.stream_derivation_algorithm_id,
        }


def derive_stream_evidence(
    *, key: object, root_seed: object, replication_scenario_count: object
) -> SemanticStreamEvidence:
    """Derive immutable evidence without drawing or exposing mutable RNG state."""

    if type(key) is not SemanticStreamKey:
        raise _error("SEMANTIC_STREAM_KEY_INVALID", "key")
    checked_seed = _validate_root_seed(root_seed)
    checked_count = _validate_scenario_count(replication_scenario_count)
    key_bytes = canonical_json_bytes(key.canonical_payload())
    digest = sha256(key_bytes).digest()
    words = cast(
        tuple[int, int, int, int, int, int, int, int],
        tuple(int.from_bytes(digest[offset : offset + 4], "big") for offset in range(0, 32, 4)),
    )
    spawn_key = (SEMANTIC_STREAM_DOMAIN_SEPARATOR, *words)
    replication = replication_id(key.replication_index)
    first_scenario = scenario_id(key.replication_index, 0)
    last_scenario = scenario_id(key.replication_index, checked_count - 1)
    numpy_version = _require_qualified_numpy()
    return SemanticStreamEvidence(
        root_seed=checked_seed,
        semantic_key=key,
        semantic_key_canonical_json=key_bytes.decode("utf-8"),
        semantic_key_sha256=digest.hex(),
        digest_words=words,
        spawn_key=spawn_key,
        numpy_version=numpy_version,
        seed_sequence_identity="numpy.random.SeedSequence",
        seed_sequence_version=numpy_version,
        generator_identity="numpy.random.Generator",
        bit_generator_identity="numpy.random.PCG64DXSM",
        generator_algorithm_id=NUMPY_GENERATOR_PCG64DXSM_ID,
        bit_generator_algorithm_id=NUMPY_GENERATOR_PCG64DXSM_ID,
        stream_derivation_algorithm_id=SEMANTIC_SEEDSEQUENCE_STREAMS_ID,
        normal_transform_algorithm_id=NORMAL_DRAW_TRANSFORM_ORDER_ID,
        draw_order_algorithm_id=NORMAL_DRAW_TRANSFORM_ORDER_ID,
        replication_index=key.replication_index,
        replication_id=replication,
        replication_scenario_count=checked_count,
        scenario_index_range=(0, checked_count - 1),
        scenario_id_range=(first_scenario, last_scenario),
    )


def _standard_normal_call(
    generator: np.random.Generator, scenario_count: int, factor_count: int
) -> npt.NDArray[np.float64]:
    """Make the single accepted float64 scenario-major NumPy transform call."""

    return generator.standard_normal((scenario_count, factor_count), dtype=np.float64)


def _validate_batch_partition(value: object, *, scenario_count: int) -> tuple[int, ...] | None:
    if value is None:
        return None
    if (
        type(value) is not tuple
        or not value
        or any(type(count) is not int or count <= 0 for count in value)
        or sum(value) != scenario_count
    ):
        raise _error("SEMANTIC_STREAM_BATCH_PARTITION_INVALID", "batch_partition")
    return cast(tuple[int, ...], value)


def _draw_standard_normal_matrix(
    *,
    key: object,
    root_seed: object,
    replication_scenario_count: object,
    factor_count: object,
    batch_partition: object = None,
) -> tuple[SemanticStreamEvidence, npt.NDArray[np.float64]]:
    """Return one validated internal float64 draw matrix and its exact evidence."""

    evidence = derive_stream_evidence(
        key=key,
        root_seed=root_seed,
        replication_scenario_count=replication_scenario_count,
    )
    if evidence.semantic_key.purpose is not StreamPurpose.SCENARIO:
        raise _error("SEMANTIC_STREAM_PURPOSE_INAPPLICABLE", "purpose")
    if type(factor_count) is not int or factor_count <= 0:
        raise _error("SEMANTIC_STREAM_FACTOR_COUNT_INVALID", "factor_count")
    checked_factor_count = factor_count
    partition = _validate_batch_partition(
        batch_partition, scenario_count=evidence.replication_scenario_count
    )

    seed_sequence = np.random.SeedSequence(
        entropy=evidence.root_seed,
        spawn_key=evidence.spawn_key,
    )
    generator = np.random.Generator(np.random.PCG64DXSM(seed_sequence))
    if partition is None:
        matrix = _standard_normal_call(
            generator,
            evidence.replication_scenario_count,
            checked_factor_count,
        )
    else:
        pieces = tuple(
            _standard_normal_call(generator, count, checked_factor_count) for count in partition
        )
        matrix = np.concatenate(pieces, axis=0)

    if (
        matrix.dtype != np.dtype(np.float64)
        or matrix.shape != (evidence.replication_scenario_count, checked_factor_count)
        or not matrix.flags.c_contiguous
        or not bool(np.isfinite(matrix).all())
    ):
        raise _error("SEMANTIC_STREAM_DRAW_NONFINITE", "standard_normal_rows")
    return evidence, matrix


@dataclass(frozen=True, slots=True)
class StandardNormalDraws:
    """Immutable Python-owned scenario-major standard-normal rows."""

    evidence: SemanticStreamEvidence
    factor_count: int
    scenario_ids: tuple[str, ...]
    rows: tuple[tuple[float, ...], ...]

    def canonical_payload(self) -> dict[str, object]:
        return {
            "evidence": self.evidence.canonical_payload(),
            "factor_count": self.factor_count,
            "rows": [list(row) for row in self.rows],
            "scenario_ids": list(self.scenario_ids),
        }


def draw_standard_normals(
    *,
    key: object,
    root_seed: object,
    replication_scenario_count: object,
    factor_count: object,
    batch_partition: object = None,
) -> StandardNormalDraws:
    """Reconstruct and consume one exact normal-MC replication stream."""

    evidence, matrix = _draw_standard_normal_matrix(
        key=key,
        root_seed=root_seed,
        replication_scenario_count=replication_scenario_count,
        factor_count=factor_count,
        batch_partition=batch_partition,
    )
    checked_factor_count = cast(int, factor_count)
    rows = tuple(tuple(float(value) for value in row) for row in matrix)
    if any(not math.isfinite(value) for row in rows for value in row):
        raise _error("SEMANTIC_STREAM_DRAW_NONFINITE", "standard_normal_rows")
    ids = tuple(
        scenario_id(evidence.replication_index, index)
        for index in range(evidence.replication_scenario_count)
    )
    return StandardNormalDraws(
        evidence=evidence,
        factor_count=checked_factor_count,
        scenario_ids=ids,
        rows=rows,
    )


__all__ = [
    "MAX_REPLICATION_SCENARIO_COUNT",
    "MAX_ROOT_SEED",
    "NORMAL_DRAW_TRANSFORM_ORDER_ID",
    "NORMAL_MC_REPLICATION_COUNT",
    "NUMPY_GENERATOR_PCG64DXSM_ID",
    "QUALIFIED_NUMPY_VERSION",
    "SEMANTIC_SEEDSEQUENCE_STREAMS_ID",
    "SEMANTIC_STREAM_DOMAIN_SEPARATOR",
    "SEMANTIC_STREAM_SCHEMA_VERSION",
    "SemanticStreamError",
    "SemanticStreamEvidence",
    "SemanticStreamKey",
    "StandardNormalDraws",
    "derive_stream_evidence",
    "draw_standard_normals",
    "replication_id",
    "scenario_id",
]
