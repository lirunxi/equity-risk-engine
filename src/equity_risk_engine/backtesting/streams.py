"""D135 semantic stream identity and immutable derivation evidence.

No function in this module draws a random value.  Construction reaches the qualified
``SeedSequence``/``PCG64DXSM`` boundary only to freeze the initial state checksum that
later draw modules must reproduce.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from typing import Final, cast

import numpy as np

from equity_risk_engine.backtesting.contracts import (
    ONE_SESSION_CONFIDENCE_LEVELS,
    TEN_SESSION_CONFIDENCE_LEVELS,
    release_one_candidate_registry,
)
from equity_risk_engine.domain.canonical import canonical_json, canonical_json_bytes
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.models.contracts import EvaluationMethod

BACKTEST_SEMANTIC_STREAMS_ID: Final = "BACKTEST_SEMANTIC_STREAMS_V1"
BACKTEST_STREAM_SCHEMA_VERSION: Final = "1.0"
BACKTEST_STREAM_DERIVATION_ALGORITHM_ID: Final = "BACKTEST_SEEDSEQUENCE_PCG64DXSM_DERIVATION_V1"
BACKTEST_STREAM_DOMAIN_SEPARATOR: Final = 0x45524506
QUALIFIED_NUMPY_VERSION: Final = "2.4.6"
MAX_ROOT_SEED: Final = (1 << 128) - 1
MAX_REPLICATION_COUNT: Final = 1_600_000
FINITE_LR_REPLICATION_LADDER: Final = (100_000, 200_000, 400_000, 800_000, 1_600_000)
SCORE_REPLICATION_LADDER: Final = (10_000, 20_000, 40_000, 80_000, 160_000)

_SHA256_ID: Final = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_MODEL_ID: Final = re.compile(r"^model-sha256-[0-9a-f]{64}$", re.ASCII)


class BacktestStreamPurpose(StrEnum):
    BOUNDARY_RANDOMIZATION = "BOUNDARY_RANDOMIZATION"
    BERNOULLI_BOOTSTRAP = "BERNOULLI_BOOTSTRAP"
    CONDITIONAL_INDEPENDENCE_PERMUTATION = "CONDITIONAL_INDEPENDENCE_PERMUTATION"
    STATIONARY_BOOTSTRAP = "STATIONARY_BOOTSTRAP"
    SEGMENTED_STATIONARY_BOOTSTRAP = "SEGMENTED_STATIONARY_BOOTSTRAP"


class BacktestStreamError(ValueError):
    """Stable fail-closed semantic-stream validation error."""

    __slots__ = ("code", "field")

    def __init__(self, code: str, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> BacktestStreamError:
    return BacktestStreamError(code, field=field)


def _identifier(value: object, *, field: str) -> str:
    try:
        return normalize_identifier(value)
    except ValueError:
        raise _error("BACKTEST_STREAM_IDENTIFIER_INVALID", field) from None


def _root_seed(value: object) -> int:
    if type(value) is not int or not 0 <= value <= MAX_ROOT_SEED:
        raise _error("BACKTEST_STREAM_ROOT_SEED_INVALID", "root_seed")
    return value


def _replication_index(value: object) -> int:
    if type(value) is not int or not 0 <= value < MAX_REPLICATION_COUNT:
        raise _error("BACKTEST_STREAM_REPLICATION_INVALID", "replication_index")
    return value


def _require_qualified_numpy() -> str:
    if np.__version__ != QUALIFIED_NUMPY_VERSION:
        raise RuntimeError("installed NumPy does not match the qualified backtest stream version")
    return np.__version__


@dataclass(frozen=True, slots=True, init=False)
class BacktestSemanticStreamKey:
    """Exact domain-separated key for one D135 stochastic operation."""

    protocol_calculation_id: str
    horizon_sessions: int
    expected_schedule_index_or_slice: int | str
    model_id: str
    evaluation_method: EvaluationMethod
    confidence_level: float
    statistic_id: str
    block_length: int | None
    segment_index: int | None
    replication_index: int | None
    purpose: BacktestStreamPurpose
    paired_scope_id: str | None
    stream_schema_version: str

    def __init__(
        self,
        *,
        protocol_calculation_id: object,
        horizon_sessions: object,
        expected_schedule_index_or_slice: object,
        model_id: object,
        evaluation_method: object,
        confidence_level: object,
        statistic_id: object,
        block_length: object,
        segment_index: object,
        replication_index: object,
        purpose: object,
        paired_scope_id: object = None,
        stream_schema_version: object = BACKTEST_STREAM_SCHEMA_VERSION,
    ) -> None:
        if (
            type(protocol_calculation_id) is not str
            or _SHA256_ID.fullmatch(protocol_calculation_id) is None
        ):
            raise _error("BACKTEST_STREAM_PROTOCOL_ID_INVALID", "protocol_calculation_id")
        if type(horizon_sessions) is not int or horizon_sessions not in {1, 10}:
            raise _error("BACKTEST_STREAM_HORIZON_INVALID", "horizon_sessions")
        if type(model_id) is not str or _MODEL_ID.fullmatch(model_id) is None:
            raise _error("BACKTEST_STREAM_MODEL_ID_INVALID", "model_id")
        if type(evaluation_method) is not EvaluationMethod or not any(
            candidate.horizon_sessions == horizon_sessions
            and candidate.evaluation_method is evaluation_method
            for candidate in release_one_candidate_registry()
        ):
            raise _error("BACKTEST_STREAM_METHOD_INVALID", "evaluation_method")
        accepted_confidences = (
            ONE_SESSION_CONFIDENCE_LEVELS
            if horizon_sessions == 1
            else TEN_SESSION_CONFIDENCE_LEVELS
        )
        if (
            type(confidence_level) is not float
            or not math.isfinite(confidence_level)
            or confidence_level not in accepted_confidences
        ):
            raise _error("BACKTEST_STREAM_CONFIDENCE_INVALID", "confidence_level")
        if type(purpose) is not BacktestStreamPurpose:
            raise _error("BACKTEST_STREAM_PURPOSE_INVALID", "purpose")
        if stream_schema_version != BACKTEST_STREAM_SCHEMA_VERSION:
            raise _error("BACKTEST_STREAM_SCHEMA_INVALID", "stream_schema_version")

        if purpose is BacktestStreamPurpose.SEGMENTED_STATIONARY_BOOTSTRAP:
            if type(paired_scope_id) is not str or _SHA256_ID.fullmatch(paired_scope_id) is None:
                raise _error("BACKTEST_STREAM_PAIRED_SCOPE_INVALID", "paired_scope_id")
            checked_paired_scope: str | None = paired_scope_id
        else:
            if paired_scope_id is not None:
                raise _error("BACKTEST_STREAM_KEY_INAPPLICABLE", "paired_scope_id")
            checked_paired_scope = None

        boundary = purpose is BacktestStreamPurpose.BOUNDARY_RANDOMIZATION
        if boundary:
            if (
                type(expected_schedule_index_or_slice) is not int
                or expected_schedule_index_or_slice < 0
                or block_length is not None
                or segment_index is not None
                or replication_index is not None
            ):
                raise _error("BACKTEST_STREAM_KEY_INAPPLICABLE", "boundary_fields")
            checked_scope: int | str = expected_schedule_index_or_slice
            checked_block = None
            checked_segment = None
            checked_replication = None
        else:
            if type(expected_schedule_index_or_slice) is not str:
                raise _error("BACKTEST_STREAM_KEY_INAPPLICABLE", "slice")
            checked_scope = _identifier(
                expected_schedule_index_or_slice,
                field="expected_schedule_index_or_slice",
            )
            checked_replication = _replication_index(replication_index)
            if purpose in {
                BacktestStreamPurpose.BERNOULLI_BOOTSTRAP,
                BacktestStreamPurpose.CONDITIONAL_INDEPENDENCE_PERMUTATION,
            }:
                if horizon_sessions != 1 or block_length is not None or segment_index is not None:
                    raise _error("BACKTEST_STREAM_KEY_INAPPLICABLE", "finite_lr_fields")
                checked_block = None
                checked_segment = None
            elif purpose is BacktestStreamPurpose.STATIONARY_BOOTSTRAP:
                if (
                    horizon_sessions != 1
                    or type(block_length) is not int
                    or block_length <= 0
                    or segment_index is not None
                ):
                    raise _error("BACKTEST_STREAM_KEY_INAPPLICABLE", "stationary_fields")
                checked_block = block_length
                checked_segment = None
            else:
                if (
                    horizon_sessions != 10
                    or type(block_length) is not int
                    or block_length <= 0
                    or type(segment_index) is not int
                    or segment_index < 0
                ):
                    raise _error("BACKTEST_STREAM_KEY_INAPPLICABLE", "segmented_fields")
                checked_block = block_length
                checked_segment = segment_index

        object.__setattr__(self, "protocol_calculation_id", protocol_calculation_id)
        object.__setattr__(self, "horizon_sessions", horizon_sessions)
        object.__setattr__(self, "expected_schedule_index_or_slice", checked_scope)
        object.__setattr__(self, "model_id", model_id)
        object.__setattr__(self, "evaluation_method", evaluation_method)
        object.__setattr__(self, "confidence_level", confidence_level)
        object.__setattr__(self, "statistic_id", _identifier(statistic_id, field="statistic_id"))
        object.__setattr__(self, "block_length", checked_block)
        object.__setattr__(self, "segment_index", checked_segment)
        object.__setattr__(self, "replication_index", checked_replication)
        object.__setattr__(self, "purpose", purpose)
        object.__setattr__(self, "paired_scope_id", checked_paired_scope)
        object.__setattr__(self, "stream_schema_version", BACKTEST_STREAM_SCHEMA_VERSION)

    def canonical_payload(self) -> dict[str, object]:
        return {
            "block_length": self.block_length,
            "confidence_level": self.confidence_level,
            "evaluation_method": self.evaluation_method.value,
            "expected_schedule_index_or_slice": self.expected_schedule_index_or_slice,
            "horizon_sessions": self.horizon_sessions,
            "model_id": self.model_id,
            "paired_scope_id": self.paired_scope_id,
            "protocol_calculation_id": self.protocol_calculation_id,
            "purpose": self.purpose.value,
            "replication_index": self.replication_index,
            "segment_index": self.segment_index,
            "statistic_id": self.statistic_id,
            "stream_schema_version": self.stream_schema_version,
        }

    def canonical_json(self) -> str:
        return canonical_json(self.canonical_payload())


@dataclass(frozen=True, slots=True)
class BacktestSemanticStreamEvidence:
    """Immutable reconstruction evidence containing no mutable RNG object or draw."""

    root_seed: int
    semantic_key: BacktestSemanticStreamKey
    semantic_key_canonical_json: str
    semantic_key_sha256: str
    digest_words: tuple[int, int, int, int, int, int, int, int]
    spawn_key: tuple[int, int, int, int, int, int, int, int, int]
    domain_separator: int
    numpy_version: str
    seed_sequence_identity: str
    bit_generator_identity: str
    stream_derivation_algorithm_id: str
    initial_bit_generator_state_sha256: str

    def canonical_payload(self) -> dict[str, object]:
        return {
            "bit_generator_identity": self.bit_generator_identity,
            "digest_words": list(self.digest_words),
            "domain_separator": self.domain_separator,
            "initial_bit_generator_state_sha256": self.initial_bit_generator_state_sha256,
            "numpy_version": self.numpy_version,
            "root_seed": self.root_seed,
            "seed_sequence_identity": self.seed_sequence_identity,
            "semantic_key": self.semantic_key.canonical_payload(),
            "semantic_key_canonical_json": self.semantic_key_canonical_json,
            "semantic_key_sha256": self.semantic_key_sha256,
            "spawn_key": list(self.spawn_key),
            "stream_derivation_algorithm_id": self.stream_derivation_algorithm_id,
        }


def derive_backtest_stream_evidence(
    *, key: object, root_seed: object
) -> BacktestSemanticStreamEvidence:
    """Freeze the qualified initial state for ``key`` without drawing from it."""

    if type(key) is not BacktestSemanticStreamKey:
        raise _error("BACKTEST_STREAM_KEY_INVALID", "key")
    checked_seed = _root_seed(root_seed)
    key_bytes = canonical_json_bytes(key.canonical_payload())
    digest = sha256(key_bytes).digest()
    words = cast(
        tuple[int, int, int, int, int, int, int, int],
        tuple(int.from_bytes(digest[offset : offset + 4], "big") for offset in range(0, 32, 4)),
    )
    spawn_key = (BACKTEST_STREAM_DOMAIN_SEPARATOR, *words)
    version = _require_qualified_numpy()
    seed_sequence = np.random.SeedSequence(checked_seed, spawn_key=spawn_key)
    bit_generator = np.random.PCG64DXSM(seed_sequence)
    initial_state_digest = sha256(canonical_json_bytes(bit_generator.state)).hexdigest()
    return BacktestSemanticStreamEvidence(
        root_seed=checked_seed,
        semantic_key=key,
        semantic_key_canonical_json=key_bytes.decode("utf-8"),
        semantic_key_sha256=digest.hex(),
        digest_words=words,
        spawn_key=spawn_key,
        domain_separator=BACKTEST_STREAM_DOMAIN_SEPARATOR,
        numpy_version=version,
        seed_sequence_identity="numpy.random.SeedSequence",
        bit_generator_identity="numpy.random.PCG64DXSM",
        stream_derivation_algorithm_id=BACKTEST_STREAM_DERIVATION_ALGORITHM_ID,
        initial_bit_generator_state_sha256=f"sha256-{initial_state_digest}",
    )


__all__ = [
    "BACKTEST_SEMANTIC_STREAMS_ID",
    "BACKTEST_STREAM_DERIVATION_ALGORITHM_ID",
    "BACKTEST_STREAM_DOMAIN_SEPARATOR",
    "BACKTEST_STREAM_SCHEMA_VERSION",
    "BacktestSemanticStreamEvidence",
    "BacktestSemanticStreamKey",
    "BacktestStreamError",
    "BacktestStreamPurpose",
    "FINITE_LR_REPLICATION_LADDER",
    "MAX_REPLICATION_COUNT",
    "SCORE_REPLICATION_LADDER",
    "derive_backtest_stream_evidence",
]
