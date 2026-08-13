"""M3-005 canonical semantic PCG64DXSM stream evidence."""

from __future__ import annotations

import inspect
from dataclasses import FrozenInstanceError
from datetime import date
from typing import cast

import numpy as np
import numpy.typing as npt
import pytest

import equity_risk_engine.simulation.streams as streams_module
from equity_risk_engine.domain.calculation import CALCULATION_SCHEMA_VERSION
from equity_risk_engine.models.contracts import EvaluationMethod, ModelFamily, StreamPurpose
from equity_risk_engine.simulation.streams import (
    MAX_ROOT_SEED,
    NORMAL_DRAW_TRANSFORM_ORDER_ID,
    NUMPY_GENERATOR_PCG64DXSM_ID,
    SEMANTIC_SEEDSEQUENCE_STREAMS_ID,
    SEMANTIC_STREAM_DOMAIN_SEPARATOR,
    SEMANTIC_STREAM_SCHEMA_VERSION,
    SemanticStreamError,
    SemanticStreamKey,
    derive_stream_evidence,
    draw_standard_normals,
    replication_id,
    scenario_id,
)

SHA_1 = "sha256-" + "1" * 64

GOLDEN_KEY_TEXT = (
    '{"calculation_schema_version":"CALCULATION_IDENTITY_V1",'
    '"child_calculation_id":"sha256-1111111111111111111111111111111111111111111111111111111111111111",'
    '"evaluation_method":"NORMAL_MONTE_CARLO_VALIDATION",'
    '"forecast_session":"2026-08-07","model_family":"DELTA_NORMAL",'
    '"purpose":"SCENARIO","replication_index":0,"stream_schema_version":"1.0",'
    '"target_session":"2026-08-10"}'
)
GOLDEN_HASH = "54cf7a63ed4a95d52f52a9fe7576a518edb7fdfa5ab452f1cde7d3dc40586d35"
GOLDEN_WORDS = (
    1422883427,
    3981088213,
    793946622,
    1970709784,
    3988258298,
    1521767153,
    3454522332,
    1079536949,
)
GOLDEN_DRAWS = (
    (0.6611489642406829, -0.6975209947097624),
    (-0.8362913991187455, -0.35491810369209925),
    (0.24514733665193691, 0.887362115874977),
)


def _key(
    *,
    purpose: StreamPurpose = StreamPurpose.SCENARIO,
    replication_index: int = 0,
    forecast_session: date = date(2026, 8, 7),
    target_session: date = date(2026, 8, 10),
) -> SemanticStreamKey:
    return SemanticStreamKey(
        calculation_schema_version=CALCULATION_SCHEMA_VERSION,
        child_calculation_id=SHA_1,
        evaluation_method=EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
        forecast_session=forecast_session,
        model_family=ModelFamily.DELTA_NORMAL,
        purpose=purpose,
        replication_index=replication_index,
        stream_schema_version=SEMANTIC_STREAM_SCHEMA_VERSION,
        target_session=target_session,
    )


def test_golden_key_digest_words_spawn_key_draws_and_ids() -> None:
    key = _key()
    evidence = derive_stream_evidence(key=key, root_seed=0, replication_scenario_count=3)
    draws = draw_standard_normals(
        key=key,
        root_seed=0,
        replication_scenario_count=3,
        factor_count=2,
    )

    assert key.canonical_json() == GOLDEN_KEY_TEXT
    assert evidence.semantic_key_sha256 == GOLDEN_HASH
    assert evidence.digest_words == GOLDEN_WORDS
    assert evidence.spawn_key == (SEMANTIC_STREAM_DOMAIN_SEPARATOR, *GOLDEN_WORDS)
    assert evidence.generator_algorithm_id == NUMPY_GENERATOR_PCG64DXSM_ID
    assert evidence.bit_generator_algorithm_id == NUMPY_GENERATOR_PCG64DXSM_ID
    assert evidence.stream_derivation_algorithm_id == SEMANTIC_SEEDSEQUENCE_STREAMS_ID
    assert evidence.normal_transform_algorithm_id == NORMAL_DRAW_TRANSFORM_ORDER_ID
    assert evidence.draw_order_algorithm_id == NORMAL_DRAW_TRANSFORM_ORDER_ID
    assert draws.rows == GOLDEN_DRAWS
    assert draws.scenario_ids == (
        "rep-0000/scenario-00000000",
        "rep-0000/scenario-00000001",
        "rep-0000/scenario-00000002",
    )
    assert evidence.replication_id == "rep-0000"
    assert evidence.scenario_index_range == (0, 2)
    assert evidence.scenario_id_range == (
        "rep-0000/scenario-00000000",
        "rep-0000/scenario-00000002",
    )


@pytest.mark.parametrize("root_seed", [0, MAX_ROOT_SEED])
def test_unsigned_128_bit_root_seed_bounds_are_accepted(root_seed: int) -> None:
    evidence = derive_stream_evidence(key=_key(), root_seed=root_seed, replication_scenario_count=1)
    assert evidence.root_seed == root_seed


@pytest.mark.parametrize("root_seed", [-1, MAX_ROOT_SEED + 1, True, False, 1.0, "1"])
def test_invalid_root_seeds_fail_closed(root_seed: object) -> None:
    with pytest.raises(SemanticStreamError, match="SEMANTIC_STREAM_ROOT_SEED_INVALID"):
        derive_stream_evidence(key=_key(), root_seed=root_seed, replication_scenario_count=1)


def test_purpose_date_and_replication_change_key_derivation() -> None:
    variants = (
        _key(),
        _key(purpose=StreamPurpose.FIT),
        _key(forecast_session=date(2026, 8, 6), target_session=date(2026, 8, 7)),
        _key(replication_index=1),
    )
    hashes = {
        derive_stream_evidence(
            key=key, root_seed=7, replication_scenario_count=2
        ).semantic_key_sha256
        for key in variants
    }
    spawn_keys = {
        derive_stream_evidence(key=key, root_seed=7, replication_scenario_count=2).spawn_key
        for key in variants
    }
    assert len(hashes) == len(variants)
    assert len(spawn_keys) == len(variants)


def test_reconstruction_replays_exactly_and_changed_key_changes_values() -> None:
    first = draw_standard_normals(
        key=_key(), root_seed=123456789, replication_scenario_count=11, factor_count=3
    )
    replay = draw_standard_normals(
        key=_key(), root_seed=123456789, replication_scenario_count=11, factor_count=3
    )
    changed = draw_standard_normals(
        key=_key(replication_index=1),
        root_seed=123456789,
        replication_scenario_count=11,
        factor_count=3,
    )
    assert replay == first
    assert changed.rows != first.rows


@pytest.mark.parametrize(
    "partition",
    [(12,), (1, 11), (4, 4, 4), (2, 3, 1, 6), tuple([1] * 12)],
)
def test_legal_batch_partitions_are_bitwise_identical(partition: tuple[int, ...]) -> None:
    unbatched = draw_standard_normals(
        key=_key(), root_seed=991, replication_scenario_count=12, factor_count=5
    )
    batched = draw_standard_normals(
        key=_key(),
        root_seed=991,
        replication_scenario_count=12,
        factor_count=5,
        batch_partition=partition,
    )
    assert batched.rows == unbatched.rows
    assert batched.evidence == unbatched.evidence


@pytest.mark.parametrize(
    "partition",
    [None, (12,), (1, 11), (4, 4, 4), (2, 3, 1, 6), tuple([1] * 12)],
)
def test_internal_matrix_is_exact_public_draw_oracle(
    partition: tuple[int, ...] | None,
) -> None:
    evidence, matrix = streams_module._draw_standard_normal_matrix(
        key=_key(),
        root_seed=991,
        replication_scenario_count=12,
        factor_count=5,
        batch_partition=partition,
    )
    public = draw_standard_normals(
        key=_key(),
        root_seed=991,
        replication_scenario_count=12,
        factor_count=5,
        batch_partition=partition,
    )
    oracle = np.asarray(public.rows, dtype=np.float64)

    assert evidence == public.evidence
    assert matrix.shape == (12, 5)
    assert matrix.dtype == np.dtype(np.float64)
    assert matrix.flags.c_contiguous
    assert matrix.tobytes(order="C") == oracle.tobytes(order="C")


def test_factor_fastest_scenario_major_order_and_stable_formatters() -> None:
    draws = draw_standard_normals(
        key=_key(), root_seed=0, replication_scenario_count=3, factor_count=2
    )
    assert tuple(value for row in draws.rows for value in row) == tuple(
        value for row in GOLDEN_DRAWS for value in row
    )
    assert replication_id(19) == "rep-0019"
    assert scenario_id(19, 99_999_999) == "rep-0019/scenario-99999999"


def test_worker_count_model_order_and_scheduling_cannot_change_streams() -> None:
    def reconstruct(order: tuple[int, ...], worker_count: int) -> dict[int, object]:
        del worker_count
        return {
            index: draw_standard_normals(
                key=_key(replication_index=index),
                root_seed=88,
                replication_scenario_count=5,
                factor_count=2,
            )
            for index in order
        }

    reference = reconstruct((0, 1, 2, 3), 1)
    assert reconstruct((3, 1, 0, 2), 2) == reference
    assert reconstruct((2, 0, 3, 1), 4) == reference


def test_only_explicit_seedsequence_generator_path_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: object, **kwargs: object) -> object:
        del args, kwargs
        raise AssertionError("ambient/global RNG path used")

    monkeypatch.setattr(np.random, "default_rng", forbidden)
    monkeypatch.setattr(np.random, "standard_normal", forbidden)
    draws = draw_standard_normals(
        key=_key(), root_seed=4, replication_scenario_count=2, factor_count=2
    )
    source = inspect.getsource(streams_module)
    assert len(draws.rows) == 2
    assert "default_rng" not in source
    assert "np.random.standard_normal" not in source
    assert "time." not in source
    assert "os.urandom" not in source
    assert "secrets." not in source


@pytest.mark.parametrize(
    ("overrides", "error_code"),
    [
        ({"calculation_schema_version": "1.0"}, "SEMANTIC_STREAM_SCHEMA_INVALID"),
        ({"child_calculation_id": "bad"}, "SEMANTIC_STREAM_CALCULATION_ID_INVALID"),
        ({"evaluation_method": "NORMAL_MONTE_CARLO_VALIDATION"}, "SEMANTIC_STREAM_METHOD_INVALID"),
        ({"model_family": "DELTA_NORMAL"}, "SEMANTIC_STREAM_MODEL_FAMILY_INVALID"),
        ({"purpose": "SCENARIO"}, "SEMANTIC_STREAM_PURPOSE_INVALID"),
        ({"replication_index": -1}, "SEMANTIC_STREAM_REPLICATION_INVALID"),
        ({"replication_index": 20}, "SEMANTIC_STREAM_REPLICATION_INVALID"),
        ({"replication_index": True}, "SEMANTIC_STREAM_REPLICATION_INVALID"),
        ({"stream_schema_version": "2.0"}, "SEMANTIC_STREAM_SCHEMA_INVALID"),
        ({"forecast_session": date(2026, 8, 8)}, "SEMANTIC_STREAM_FORECAST_SESSION_INVALID"),
        ({"target_session": date(2026, 8, 11)}, "SEMANTIC_STREAM_TARGET_SESSION_INVALID"),
        ({"forecast_session": "2026-08-07"}, "SEMANTIC_STREAM_DATE_INVALID"),
    ],
)
def test_key_validation_is_strict(overrides: dict[str, object], error_code: str) -> None:
    values: dict[str, object] = {
        "calculation_schema_version": CALCULATION_SCHEMA_VERSION,
        "child_calculation_id": SHA_1,
        "evaluation_method": EvaluationMethod.NORMAL_MONTE_CARLO_VALIDATION,
        "forecast_session": date(2026, 8, 7),
        "model_family": ModelFamily.DELTA_NORMAL,
        "purpose": StreamPurpose.SCENARIO,
        "replication_index": 0,
        "stream_schema_version": SEMANTIC_STREAM_SCHEMA_VERSION,
        "target_session": date(2026, 8, 10),
    }
    values.update(overrides)
    with pytest.raises(SemanticStreamError, match=error_code):
        SemanticStreamKey(**values)


@pytest.mark.parametrize(
    ("kwargs", "error_code"),
    [
        ({"replication_scenario_count": 0}, "SEMANTIC_STREAM_SCENARIO_COUNT_INVALID"),
        ({"replication_scenario_count": True}, "SEMANTIC_STREAM_SCENARIO_COUNT_INVALID"),
        ({"replication_scenario_count": 100_000_001}, "SEMANTIC_STREAM_SCENARIO_COUNT_INVALID"),
        ({"factor_count": 0}, "SEMANTIC_STREAM_FACTOR_COUNT_INVALID"),
        ({"factor_count": True}, "SEMANTIC_STREAM_FACTOR_COUNT_INVALID"),
        ({"batch_partition": [2]}, "SEMANTIC_STREAM_BATCH_PARTITION_INVALID"),
        ({"batch_partition": ()}, "SEMANTIC_STREAM_BATCH_PARTITION_INVALID"),
        ({"batch_partition": (0, 2)}, "SEMANTIC_STREAM_BATCH_PARTITION_INVALID"),
        ({"batch_partition": (True, 1)}, "SEMANTIC_STREAM_BATCH_PARTITION_INVALID"),
        ({"batch_partition": (1,)}, "SEMANTIC_STREAM_BATCH_PARTITION_INVALID"),
    ],
)
def test_draw_input_validation_is_strict(kwargs: dict[str, object], error_code: str) -> None:
    values: dict[str, object] = {
        "key": _key(),
        "root_seed": 0,
        "replication_scenario_count": 2,
        "factor_count": 2,
    }
    values.update(kwargs)
    with pytest.raises(SemanticStreamError, match=error_code):
        draw_standard_normals(**values)


def test_non_scenario_purpose_and_nonfinite_generator_output_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(SemanticStreamError, match="SEMANTIC_STREAM_PURPOSE_INAPPLICABLE"):
        draw_standard_normals(
            key=_key(purpose=StreamPurpose.FIT),
            root_seed=0,
            replication_scenario_count=2,
            factor_count=2,
        )

    original = streams_module._standard_normal_call

    def nonfinite(
        generator: np.random.Generator, scenario_count: int, factor_count: int
    ) -> npt.NDArray[np.float64]:
        values = original(generator, scenario_count, factor_count)
        values[0, 0] = np.nan
        return values

    monkeypatch.setattr(streams_module, "_standard_normal_call", nonfinite)
    with pytest.raises(SemanticStreamError, match="SEMANTIC_STREAM_DRAW_NONFINITE"):
        draw_standard_normals(key=_key(), root_seed=0, replication_scenario_count=2, factor_count=2)


def test_records_are_frozen_canonical_and_python_owned() -> None:
    draws = draw_standard_normals(
        key=_key(), root_seed=11, replication_scenario_count=2, factor_count=2
    )
    with pytest.raises(FrozenInstanceError):
        draws.evidence.root_seed = 12  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        draws.rows = ()  # type: ignore[misc]

    assert type(draws.rows) is tuple
    assert all(type(row) is tuple for row in draws.rows)
    assert all(type(value) is float for row in draws.rows for value in row)
    assert all(type(value) is int for value in draws.evidence.digest_words)
    payload = draws.canonical_payload()
    assert payload["evidence"] == draws.evidence.canonical_payload()
    assert "batch_partition" not in cast(dict[str, object], payload["evidence"])
