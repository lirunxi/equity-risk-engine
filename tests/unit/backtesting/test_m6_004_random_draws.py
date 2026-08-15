from __future__ import annotations

import numpy as np
import pytest

from equity_risk_engine.backtesting.random_draws import (
    BacktestRandomDrawError,
    BacktestStreamManifestBuilder,
    draw_bernoulli_null,
    draw_boundary_uniform,
    draw_conditional_permutation,
    draw_stationary_indices,
)
from equity_risk_engine.backtesting.streams import (
    BacktestSemanticStreamKey,
    BacktestStreamPurpose,
)
from equity_risk_engine.models.contracts import EvaluationMethod

_PROTOCOL_ID = "sha256-" + "1" * 64
_MODEL_ID = "model-sha256-" + "2" * 64


def _key(
    purpose: BacktestStreamPurpose,
    *,
    replication_index: int | None,
    block_length: int | None = None,
    statistic_id: str = "M6_004_TEST",
) -> BacktestSemanticStreamKey:
    return BacktestSemanticStreamKey(
        protocol_calculation_id=_PROTOCOL_ID,
        horizon_sessions=1,
        expected_schedule_index_or_slice=(0 if replication_index is None else "TEST_SLICE"),
        model_id=_MODEL_ID,
        evaluation_method=EvaluationMethod.ANALYTICAL,
        confidence_level=0.99,
        statistic_id=statistic_id,
        block_length=block_length,
        segment_index=None,
        replication_index=replication_index,
        purpose=purpose,
        paired_scope_id=None,
    )


def test_boundary_draw_reconstructs_exactly_without_touching_global_rng() -> None:
    key = _key(BacktestStreamPurpose.BOUNDARY_RANDOMIZATION, replication_index=None)
    np.random.seed(12345)
    expected_global_values = np.random.random(4)
    np.random.seed(12345)
    first = draw_boundary_uniform(key=key, root_seed=71)
    second = draw_boundary_uniform(key=key, root_seed=71)
    actual_global_values = np.random.random(4)

    assert first == second
    assert first.value == 0.4329387174856639
    assert first.evidence.returned_value_count == 1
    assert first.evidence.returned_value_checksum == (
        "sha256-8ceab48d6bcbbd59b8bceaed11d48978e2991757d5acc547acbef462cda9730d"
    )
    assert first.evidence.stream.semantic_key.paired_scope_id is None
    assert np.array_equal(actual_global_values, expected_global_values)


def test_null_draws_preserve_exact_counts_and_key_separation() -> None:
    bernoulli = draw_bernoulli_null(
        key=_key(BacktestStreamPurpose.BERNOULLI_BOOTSTRAP, replication_index=0),
        root_seed=7,
        observation_count=31,
        probability=0.1,
    )
    permutation = draw_conditional_permutation(
        key=_key(
            BacktestStreamPurpose.CONDITIONAL_INDEPENDENCE_PERMUTATION,
            replication_index=0,
        ),
        root_seed=7,
        observation_count=31,
        exception_count=4,
    )

    assert len(bernoulli.value) == 31
    assert sum(permutation.value) == 4
    assert permutation.evidence.returned_value_count == 31
    assert bernoulli.evidence.stream_identity_id != permutation.evidence.stream_identity_id
    assert (
        bernoulli.evidence.returned_value_checksum != permutation.evidence.returned_value_checksum
    )


def test_stationary_draw_is_circular_deterministic_and_reusable_by_segmented_caller() -> None:
    key = _key(
        BacktestStreamPurpose.STATIONARY_BOOTSTRAP,
        replication_index=3,
        block_length=4,
    )
    first = draw_stationary_indices(
        key=key,
        root_seed=99,
        observation_count=17,
        block_length=4,
    )
    second = draw_stationary_indices(
        key=key,
        root_seed=99,
        observation_count=17,
        block_length=4,
    )

    assert first == second
    assert first.value == (3, 4, 5, 6, 7, 8, 9, 10, 11, 4, 7, 8, 9, 10, 11, 6, 7)
    assert all(0 <= index < 17 for index in first.value)
    assert first.evidence.returned_value_count == 17
    with pytest.raises(BacktestRandomDrawError, match="BACKTEST_DRAW_BLOCK_LENGTH_INVALID"):
        draw_stationary_indices(
            key=key,
            root_seed=99,
            observation_count=17,
            block_length=3,
        )


def test_manifest_commits_every_prefix_entry_and_rejects_reordering() -> None:
    draws = tuple(
        draw_bernoulli_null(
            key=_key(
                BacktestStreamPurpose.BERNOULLI_BOOTSTRAP,
                replication_index=index,
            ),
            root_seed=88,
            observation_count=9,
            probability=0.2,
        )
        for index in range(3)
    )
    builder = BacktestStreamManifestBuilder()
    for draw in draws:
        builder.add(draw.evidence)
    manifest = builder.finalize(requested_replication_count=5)

    assert manifest.used_replication_count == 3
    assert manifest.requested_replication_count == 5
    assert manifest.first_stream_identity_id == draws[0].evidence.stream_identity_id
    assert manifest.last_stream_identity_id == draws[-1].evidence.stream_identity_id
    assert manifest.manifest_id.startswith("sha256-")

    reordered = BacktestStreamManifestBuilder()
    with pytest.raises(BacktestRandomDrawError, match="BACKTEST_STREAM_MANIFEST_ORDER_INVALID"):
        reordered.add(draws[1].evidence)
