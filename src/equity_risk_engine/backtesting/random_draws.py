"""Qualified deterministic random transforms for M6 backtest statistics.

This is the only M6 statistics module that owns mutable NumPy generators.  Every
public draw reconstructs a separately keyed PCG64DXSM stream, verifies the frozen
initial-state checksum, performs one exact transform, and returns immutable evidence.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from hashlib import sha256
from typing import Final, Generic, TypeVar, cast

import numpy as np
import numpy.typing as npt

from equity_risk_engine.backtesting.streams import (
    BacktestSemanticStreamEvidence,
    BacktestSemanticStreamKey,
    BacktestStreamPurpose,
    derive_backtest_stream_evidence,
)
from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.domain.vocabulary import FailureCode

BACKTEST_DRAW_TRANSFORMS_ID: Final = "BACKTEST_NUMPY_DRAW_TRANSFORMS_V1"
BOUNDARY_UNIFORM_TRANSFORM_ID: Final = "FLOAT64_UNIFORM_LT_BOUNDARY_V1"
BERNOULLI_TRANSFORM_ID: Final = "FLOAT64_UNIFORM_LT_BERNOULLI_V1"
CONDITIONAL_PERMUTATION_TRANSFORM_ID: Final = "NUMPY_PERMUTATION_FIXED_ONES_V1"
STATIONARY_INDEX_TRANSFORM_ID: Final = "CIRCULAR_GEOMETRIC_STATIONARY_INDICES_V1"
LITTLE_ENDIAN_ARRAY_CHECKSUM_ID: Final = "LITTLE_ENDIAN_ARRAY_SHA256_V1"
STREAM_MANIFEST_ID: Final = "BACKTEST_REPLICATION_STREAM_MANIFEST_V1"

_DrawValue = TypeVar("_DrawValue")


class BacktestRandomDrawError(ValueError):
    """Stable fail-closed error at the qualified draw boundary."""

    __slots__ = ("code", "field")

    def __init__(self, code: str, *, field: str) -> None:
        self.code = FailureCode(code)
        self.field = field
        super().__init__(f"{self.code}: invalid {field}")


def _error(code: str, field: str) -> BacktestRandomDrawError:
    return BacktestRandomDrawError(code, field=field)


def _positive_count(value: object, *, field: str) -> int:
    if type(value) is not int or value <= 0:
        raise _error("BACKTEST_DRAW_COUNT_INVALID", field)
    return value


def _probability(value: object, *, field: str) -> float:
    if type(value) is not float or not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise _error("BACKTEST_DRAW_PROBABILITY_INVALID", field)
    return value


def _checksum_array(
    values: npt.NDArray[np.generic],
    *,
    dtype: str,
    algorithm_id: str,
) -> str:
    canonical = np.asarray(values, dtype=np.dtype(dtype), order="C")
    header = canonical_json_bytes(
        {
            "algorithm_id": algorithm_id,
            "checksum_id": LITTLE_ENDIAN_ARRAY_CHECKSUM_ID,
            "dtype": dtype,
            "shape": list(canonical.shape),
        }
    )
    digest = sha256()
    digest.update(len(header).to_bytes(8, "big"))
    digest.update(header)
    digest.update(canonical.tobytes(order="C"))
    return f"sha256-{digest.hexdigest()}"


def checksum_float64_values(values: tuple[float, ...], *, algorithm_id: str) -> str:
    """Checksum finite float64 values in declared order using little-endian bytes."""

    if type(values) is not tuple or any(
        type(value) is not float or not math.isfinite(value) for value in values
    ):
        raise _error("BACKTEST_DRAW_VALUE_INVALID", "values")
    array = np.asarray(values, dtype=np.float64)
    return _checksum_array(array, dtype="<f8", algorithm_id=algorithm_id)


@dataclass(frozen=True, slots=True)
class BacktestDrawEvidence:
    """One reconstructed stream and exact returned-value checksum."""

    stream: BacktestSemanticStreamEvidence
    transform_algorithm_id: str
    returned_value_count: int
    returned_value_checksum: str
    stream_identity_id: str
    evidence_id: str

    def canonical_payload(self) -> dict[str, object]:
        return {
            "draw_contract_id": BACKTEST_DRAW_TRANSFORMS_ID,
            "returned_value_checksum": self.returned_value_checksum,
            "returned_value_count": self.returned_value_count,
            "stream": self.stream.canonical_payload(),
            "stream_identity_id": self.stream_identity_id,
            "transform_algorithm_id": self.transform_algorithm_id,
        }


@dataclass(frozen=True, slots=True)
class RandomDraw(Generic[_DrawValue]):
    value: _DrawValue
    evidence: BacktestDrawEvidence


def _generator(
    *, key: BacktestSemanticStreamKey, root_seed: int
) -> tuple[BacktestSemanticStreamEvidence, np.random.Generator]:
    try:
        evidence = derive_backtest_stream_evidence(key=key, root_seed=root_seed)
    except (TypeError, ValueError, RuntimeError) as exc:
        raise _error("BACKTEST_STREAM_RECONSTRUCTION_FAILED", "semantic_stream") from exc
    seed_sequence = np.random.SeedSequence(evidence.root_seed, spawn_key=evidence.spawn_key)
    bit_generator = np.random.PCG64DXSM(seed_sequence)
    state_checksum = f"sha256-{sha256(canonical_json_bytes(bit_generator.state)).hexdigest()}"
    if state_checksum != evidence.initial_bit_generator_state_sha256:
        raise _error("BACKTEST_STREAM_RECONSTRUCTION_FAILED", "initial_state_checksum")
    return evidence, np.random.Generator(bit_generator)


def _evidence(
    *,
    stream: BacktestSemanticStreamEvidence,
    transform_algorithm_id: str,
    returned_value_count: int,
    returned_value_checksum: str,
) -> BacktestDrawEvidence:
    stream_identity_id = canonical_sha256_id(stream.canonical_payload())
    payload = {
        "draw_contract_id": BACKTEST_DRAW_TRANSFORMS_ID,
        "returned_value_checksum": returned_value_checksum,
        "returned_value_count": returned_value_count,
        "stream": stream.canonical_payload(),
        "stream_identity_id": stream_identity_id,
        "transform_algorithm_id": transform_algorithm_id,
    }
    return BacktestDrawEvidence(
        stream=stream,
        transform_algorithm_id=transform_algorithm_id,
        returned_value_count=returned_value_count,
        returned_value_checksum=returned_value_checksum,
        stream_identity_id=stream_identity_id,
        evidence_id=canonical_sha256_id(payload),
    )


def draw_boundary_uniform(*, key: BacktestSemanticStreamKey, root_seed: int) -> RandomDraw[float]:
    """Draw the single independently keyed float64 boundary uniform."""

    if key.purpose is not BacktestStreamPurpose.BOUNDARY_RANDOMIZATION:
        raise _error("BACKTEST_DRAW_PURPOSE_INVALID", "purpose")
    stream, generator = _generator(key=key, root_seed=root_seed)
    value = float(generator.random(dtype=np.float64))
    checksum = checksum_float64_values((value,), algorithm_id=BOUNDARY_UNIFORM_TRANSFORM_ID)
    return RandomDraw(
        value=value,
        evidence=_evidence(
            stream=stream,
            transform_algorithm_id=BOUNDARY_UNIFORM_TRANSFORM_ID,
            returned_value_count=1,
            returned_value_checksum=checksum,
        ),
    )


def draw_bernoulli_null(
    *,
    key: BacktestSemanticStreamKey,
    root_seed: int,
    observation_count: int,
    probability: float,
) -> RandomDraw[tuple[bool, ...]]:
    """Draw exactly ``n`` uniforms and compare them with the Bernoulli null probability."""

    if key.purpose is not BacktestStreamPurpose.BERNOULLI_BOOTSTRAP:
        raise _error("BACKTEST_DRAW_PURPOSE_INVALID", "purpose")
    count = _positive_count(observation_count, field="observation_count")
    checked_probability = _probability(probability, field="probability")
    stream, generator = _generator(key=key, root_seed=root_seed)
    uniforms = generator.random(count, dtype=np.float64)
    array = np.less(uniforms, checked_probability)
    values = tuple(bool(value) for value in array)
    checksum = _checksum_array(
        cast(npt.NDArray[np.generic], array),
        dtype="|u1",
        algorithm_id=BERNOULLI_TRANSFORM_ID,
    )
    return RandomDraw(
        value=values,
        evidence=_evidence(
            stream=stream,
            transform_algorithm_id=BERNOULLI_TRANSFORM_ID,
            returned_value_count=count,
            returned_value_checksum=checksum,
        ),
    )


def draw_conditional_permutation(
    *,
    key: BacktestSemanticStreamKey,
    root_seed: int,
    observation_count: int,
    exception_count: int,
) -> RandomDraw[tuple[bool, ...]]:
    """Uniformly place a fixed count of exceptions over the valid observation slots."""

    if key.purpose is not BacktestStreamPurpose.CONDITIONAL_INDEPENDENCE_PERMUTATION:
        raise _error("BACKTEST_DRAW_PURPOSE_INVALID", "purpose")
    count = _positive_count(observation_count, field="observation_count")
    if type(exception_count) is not int or not 0 <= exception_count <= count:
        raise _error("BACKTEST_DRAW_COUNT_INVALID", "exception_count")
    stream, generator = _generator(key=key, root_seed=root_seed)
    permutation = generator.permutation(count).astype(np.int64, copy=False)
    selected = np.zeros(count, dtype=np.bool_)
    selected[permutation[:exception_count]] = True
    values = tuple(bool(value) for value in selected)
    # Commit the complete permutation, not merely the selected binary multiset.
    checksum = _checksum_array(
        cast(npt.NDArray[np.generic], permutation),
        dtype="<i8",
        algorithm_id=CONDITIONAL_PERMUTATION_TRANSFORM_ID,
    )
    return RandomDraw(
        value=values,
        evidence=_evidence(
            stream=stream,
            transform_algorithm_id=CONDITIONAL_PERMUTATION_TRANSFORM_ID,
            returned_value_count=count,
            returned_value_checksum=checksum,
        ),
    )


def draw_stationary_indices(
    *,
    key: BacktestSemanticStreamKey,
    root_seed: int,
    observation_count: int,
    block_length: int,
) -> RandomDraw[tuple[int, ...]]:
    """Draw one circular stationary-bootstrap index vector.

    The same transform is deliberately reusable by M6-005's segmented caller; this
    function does not partition, join, or otherwise reason about segments.
    """

    if key.purpose not in {
        BacktestStreamPurpose.STATIONARY_BOOTSTRAP,
        BacktestStreamPurpose.SEGMENTED_STATIONARY_BOOTSTRAP,
    }:
        raise _error("BACKTEST_DRAW_PURPOSE_INVALID", "purpose")
    count = _positive_count(observation_count, field="observation_count")
    if (
        type(block_length) is not int
        or not 1 <= block_length <= count
        or key.block_length != block_length
    ):
        raise _error("BACKTEST_DRAW_BLOCK_LENGTH_INVALID", "block_length")
    stream, generator = _generator(key=key, root_seed=root_seed)
    starts = generator.integers(0, count, size=count, dtype=np.int64)
    restart_uniforms = generator.random(max(0, count - 1), dtype=np.float64)
    output = np.empty(count, dtype=np.int64)
    output[0] = starts[0]
    restart_probability = 1.0 / block_length
    for index in range(1, count):
        output[index] = (
            starts[index]
            if restart_uniforms[index - 1] < restart_probability
            else (output[index - 1] + 1) % count
        )
    values = tuple(int(value) for value in output)
    checksum = _checksum_array(
        cast(npt.NDArray[np.generic], output),
        dtype="<i8",
        algorithm_id=STATIONARY_INDEX_TRANSFORM_ID,
    )
    return RandomDraw(
        value=values,
        evidence=_evidence(
            stream=stream,
            transform_algorithm_id=STATIONARY_INDEX_TRANSFORM_ID,
            returned_value_count=count,
            returned_value_checksum=checksum,
        ),
    )


@dataclass(frozen=True, slots=True)
class BacktestStreamManifest:
    """Compact canonical commitment to every used per-replication draw stream."""

    requested_replication_count: int
    used_replication_count: int
    first_replication_index: int
    last_replication_index: int
    ordered_entry_checksum: str
    first_stream_identity_id: str
    last_stream_identity_id: str
    manifest_id: str

    def canonical_payload(self) -> dict[str, object]:
        return {
            "first_replication_index": self.first_replication_index,
            "first_stream_identity_id": self.first_stream_identity_id,
            "last_replication_index": self.last_replication_index,
            "last_stream_identity_id": self.last_stream_identity_id,
            "manifest_contract_id": STREAM_MANIFEST_ID,
            "ordered_entry_checksum": self.ordered_entry_checksum,
            "requested_replication_count": self.requested_replication_count,
            "used_replication_count": self.used_replication_count,
        }


class BacktestStreamManifestBuilder:
    """Streaming builder whose immutable result commits every replication in order."""

    __slots__ = ("_count", "_digest", "_first", "_last")

    def __init__(self) -> None:
        self._count = 0
        self._digest = sha256()
        self._first: BacktestDrawEvidence | None = None
        self._last: BacktestDrawEvidence | None = None

    def add(self, evidence: BacktestDrawEvidence) -> None:
        key = evidence.stream.semantic_key
        if key.replication_index != self._count:
            raise _error("BACKTEST_STREAM_MANIFEST_ORDER_INVALID", "replication_index")
        if self._first is not None:
            first_key = self._first.stream.semantic_key
            if (
                evidence.stream.root_seed != self._first.stream.root_seed
                or key.purpose is not first_key.purpose
                or key.protocol_calculation_id != first_key.protocol_calculation_id
                or key.horizon_sessions != first_key.horizon_sessions
                or key.expected_schedule_index_or_slice
                != first_key.expected_schedule_index_or_slice
                or key.model_id != first_key.model_id
                or key.evaluation_method is not first_key.evaluation_method
                or key.confidence_level != first_key.confidence_level
                or key.statistic_id != first_key.statistic_id
                or key.block_length != first_key.block_length
                or key.segment_index != first_key.segment_index
                or key.paired_scope_id != first_key.paired_scope_id
                or evidence.transform_algorithm_id != self._first.transform_algorithm_id
            ):
                raise _error("BACKTEST_STREAM_MANIFEST_SCOPE_INVALID", "evidence")
        entry = canonical_json_bytes(
            {
                "draw_evidence_id": evidence.evidence_id,
                "initial_state_checksum": evidence.stream.initial_bit_generator_state_sha256,
                "replication_index": key.replication_index,
                "returned_value_checksum": evidence.returned_value_checksum,
                "semantic_key_sha256": evidence.stream.semantic_key_sha256,
                "stream_identity_id": evidence.stream_identity_id,
            }
        )
        self._digest.update(len(entry).to_bytes(8, "big"))
        self._digest.update(entry)
        if self._first is None:
            self._first = evidence
        self._last = evidence
        self._count += 1

    def finalize(self, *, requested_replication_count: int) -> BacktestStreamManifest:
        if (
            type(requested_replication_count) is not int
            or requested_replication_count <= 0
            or self._count <= 0
            or self._count > requested_replication_count
            or self._first is None
            or self._last is None
        ):
            raise _error("BACKTEST_STREAM_MANIFEST_COUNT_INVALID", "requested_replication_count")
        ordered_checksum = f"sha256-{self._digest.hexdigest()}"
        payload = {
            "first_replication_index": 0,
            "first_stream_identity_id": self._first.stream_identity_id,
            "last_replication_index": self._count - 1,
            "last_stream_identity_id": self._last.stream_identity_id,
            "manifest_contract_id": STREAM_MANIFEST_ID,
            "ordered_entry_checksum": ordered_checksum,
            "requested_replication_count": requested_replication_count,
            "used_replication_count": self._count,
        }
        return BacktestStreamManifest(
            requested_replication_count=requested_replication_count,
            used_replication_count=self._count,
            first_replication_index=0,
            last_replication_index=self._count - 1,
            ordered_entry_checksum=ordered_checksum,
            first_stream_identity_id=self._first.stream_identity_id,
            last_stream_identity_id=self._last.stream_identity_id,
            manifest_id=canonical_sha256_id(payload),
        )


__all__ = [
    "BACKTEST_DRAW_TRANSFORMS_ID",
    "BERNOULLI_TRANSFORM_ID",
    "BOUNDARY_UNIFORM_TRANSFORM_ID",
    "BacktestDrawEvidence",
    "BacktestRandomDrawError",
    "BacktestStreamManifest",
    "BacktestStreamManifestBuilder",
    "CONDITIONAL_PERMUTATION_TRANSFORM_ID",
    "LITTLE_ENDIAN_ARRAY_CHECKSUM_ID",
    "RandomDraw",
    "STATIONARY_INDEX_TRANSFORM_ID",
    "STREAM_MANIFEST_ID",
    "checksum_float64_values",
    "draw_bernoulli_null",
    "draw_boundary_uniform",
    "draw_conditional_permutation",
    "draw_stationary_indices",
]
