from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from typing import Any, cast

import pytest

import equity_risk_engine.backtesting.overlap as overlap_module
from equity_risk_engine.backtesting.overlap import (
    TEN_SESSION_EMPTY_COHORT_TIER_CAP,
    TEN_SESSION_STRUCTURAL_INAPPLICABILITY,
    BlockLengthProfile,
    BootstrapSide,
    BootstrapStatistic,
    OverlapError,
    StructuralApplicability,
    TenSessionEvidenceTier,
    TenSessionModelScores,
    TenSessionOriginVector,
    TenSessionPairedScorePlan,
    TenSessionSegmentation,
    apply_ten_session_holm_family,
    build_ten_session_cohorts,
    classify_ten_session_evidence,
    compare_ten_session_paired_scores,
    partition_ten_session_segments,
    plan_ten_session_block_lengths,
    run_segmented_stationary_bootstrap,
)
from equity_risk_engine.models.contracts import EvaluationMethod
from tests.unit.backtesting.m6_comparison_fixtures import comparison_protocol

_PROTOCOL = "sha256-" + "1" * 64
_SCOPE = "sha256-" + "2" * 64
_REALIZATION = "sha256-" + "3" * 64
_FHS_MODEL = "model-sha256-" + "4" * 64
_CONTROL_MODEL = "model-sha256-" + "5" * 64


def _scores(
    method: EvaluationMethod,
    model_id: str,
    index: int,
    *,
    confidence: float = 0.975,
) -> TenSessionModelScores:
    shift = 0.25 if method is EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL else 0.0
    values = (
        (
            ("FZ0_SCORE", float(index) + shift),
            ("QUANTILE_SCORE", float(index * index) + shift),
            ("Z2_TERM", -float(index) + shift),
        )
        if confidence == 0.975
        else (("QUANTILE_SCORE", float(index * index) + shift),)
    )
    return TenSessionModelScores(
        model_id=model_id,
        evaluation_method=method,
        coverage_exception=index % 4 == 0,
        score_components=values,
    )


def _vector(index: int, *, confidence: float = 0.975) -> TenSessionOriginVector:
    return TenSessionOriginVector(
        protocol_calculation_id=_PROTOCOL,
        expected_schedule_index=index,
        target_session=date(2020, 1, 1) + timedelta(days=index),
        common_scope_id=_SCOPE,
        realization_id=_REALIZATION,
        confidence_level=confidence,
        realized_loss=float(index - 5),
        fhs=_scores(
            EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
            _FHS_MODEL,
            index,
            confidence=confidence,
        ),
        direct_hs=_scores(
            EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
            _CONTROL_MODEL,
            index,
            confidence=confidence,
        ),
    )


def _segmentation() -> TenSessionSegmentation:
    complete = tuple(_vector(index) for index in (*range(0, 3), *range(4, 14), *range(15, 27)))
    return partition_ten_session_segments(tuple(range(30)), complete)


def test_complete_pair_scope_is_canonical_and_incomplete_pair_fails_closed() -> None:
    first = _vector(7)
    second = _vector(8)
    assert first.paired_scope_id == second.paired_scope_id
    assert first.statistic("QUANTILE_SCORE", BootstrapSide.PAIRED_DIFFERENCE) == -0.25

    incomplete = TenSessionModelScores(
        model_id=_FHS_MODEL,
        evaluation_method=EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
        coverage_exception=False,
        score_components=(("QUANTILE_SCORE", 1.0),),
    )
    with pytest.raises(OverlapError, match="TEN_SESSION_SCORE_COMPONENT_MISSING"):
        TenSessionOriginVector(
            protocol_calculation_id=_PROTOCOL,
            expected_schedule_index=0,
            target_session=date(2020, 1, 1),
            common_scope_id=_SCOPE,
            realization_id=_REALIZATION,
            confidence_level=0.975,
            realized_loss=0.0,
            fhs=incomplete,
            direct_hs=_scores(
                EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
                _CONTROL_MODEL,
                0,
            ),
        )


def test_maximal_segments_counts_gaps_and_short_exclusion_reconcile() -> None:
    result = _segmentation()
    assert [row.schedule_indices for row in result.segments] == [
        (0, 1, 2),
        tuple(range(4, 14)),
        tuple(range(15, 27)),
    ]
    assert [row.segment_index for row in result.segments] == [0, 1, 2]
    assert [row.inferential for row in result.segments] == [False, True, True]
    assert result.complete_origin_count == 25
    assert result.inferential_origin_count == 22
    assert result.short_segment_exclusion_count == 3
    assert result.complete_origin_count == (
        result.inferential_origin_count + result.short_segment_exclusion_count
    )
    assert result.gap_indices == (3, 14, 27, 28, 29)
    assert result.gap_run_lengths == (1, 1, 3)
    assert result.short_segment_lengths == (3,)
    assert result.segment_manifest_id.startswith("sha256-")


def test_block_profiles_use_inferential_count_and_retain_per_segment_caps() -> None:
    plans = {row.profile: row for row in plan_ten_session_block_lengths(_segmentation())}
    assert plans[BlockLengthProfile.HALF].requested_block_length == 10
    assert plans[BlockLengthProfile.BASE].requested_block_length == 10
    assert plans[BlockLengthProfile.DOUBLE].requested_block_length == 20
    assert [row.effective_block_length for row in plans[BlockLengthProfile.BASE].segments] == [
        10,
        10,
    ]
    assert [row.effective_block_length for row in plans[BlockLengthProfile.DOUBLE].segments] == [
        10,
        12,
    ]
    assert all(row.cap_reason_code is not None for row in plans[BlockLengthProfile.DOUBLE].segments)


def test_segmented_bootstrap_is_atomic_local_and_uses_locked_replication_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("equity_risk_engine.backtesting.random_draws")
    monkeypatch.setattr(overlap_module, "SCORE_REPLICATION_LADDER", (5,))
    segmentation = _segmentation()
    statistic = BootstrapStatistic(
        component_id="QUANTILE_SCORE",
        side=BootstrapSide.PAIRED_DIFFERENCE,
    )
    full = run_segmented_stationary_bootstrap(
        segmentation,
        statistic,
        profile=BlockLengthProfile.DOUBLE,
        root_seed=19,
    )
    repeated = run_segmented_stationary_bootstrap(
        segmentation,
        statistic,
        profile=BlockLengthProfile.DOUBLE,
        root_seed=19,
    )
    assert full == repeated
    assert full.used_replication_count == 5
    assert full.interval_lower <= full.interval_upper
    assert full.distribution_checksum.startswith("sha256-")
    assert full.stream_manifest_id.startswith("sha256-")
    segment_map = {row.segment_index: row for row in segmentation.inferential_segments}
    for replication in full.replications:
        assert len(replication.segment_manifests) == 2
        reconstructed: list[float] = []
        for manifest in replication.segment_manifests:
            source = segment_map[manifest.segment_index]
            assert len(manifest.sampled_offsets) == source.length
            assert set(manifest.sampled_schedule_indices) <= set(source.schedule_indices)
            assert manifest.manifest_id.startswith("sha256-")
            assert manifest.draw_evidence.returned_value_checksum.startswith("sha256-")
            assert manifest.draw_evidence.stream.semantic_key.paired_scope_id == (
                source.vectors[0].paired_scope_id
            )
            reconstructed.extend(
                source.vectors[offset].statistic(
                    "QUANTILE_SCORE",
                    BootstrapSide.PAIRED_DIFFERENCE,
                )
                for offset in manifest.sampled_offsets
            )
        assert replication.statistic_value == pytest.approx(
            sum(reconstructed) / len(reconstructed),
            rel=0,
            abs=1e-15,
        )


def test_locked_ten_session_pair_is_centered_adaptive_manifested_and_gap_local(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(overlap_module, "SCORE_REPLICATION_LADDER", (2, 4))
    protocol = comparison_protocol(origin_count=260, semantic_root_seed=19)
    locked = protocol.lock_spec.comparison_by_id("TEN_SESSION_FHS_VS_DIRECT_HS")
    schedule = protocol.rows_for_horizon(10)

    def vector(index: int) -> TenSessionOriginVector:
        return TenSessionOriginVector(
            protocol_calculation_id=protocol.calculation.calculation_id,
            expected_schedule_index=index,
            target_session=schedule[index].target_session,
            common_scope_id=_SCOPE,
            realization_id=f"sha256-{index + 1:064x}",
            confidence_level=0.975,
            realized_loss=float(index - 5),
            fhs=_scores(
                EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
                locked.candidate_identity.model_id,
                index,
            ),
            direct_hs=_scores(
                EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
                locked.challenger_identity.model_id,
                index,
            ),
        )

    vectors = tuple(vector(index) for index in range(260) if index != 12)
    segmentation = partition_ten_session_segments(tuple(range(260)), vectors)
    result = compare_ten_session_paired_scores(
        TenSessionPairedScorePlan(
            protocol=protocol,
            comparison_id="TEN_SESSION_FHS_VS_DIRECT_HS",
            segmentation=segmentation,
        )
    )

    assert result.mean_difference == pytest.approx(-0.25)
    assert result.gap_indices == (12,)
    assert result.bootstrap.used_replication_count == 4
    assert result.bootstrap.requested_replication_count == 4
    assert result.bootstrap.exceedance_count == 0
    assert result.bootstrap.interval_lower == pytest.approx(-0.25)
    assert result.bootstrap.interval_upper == pytest.approx(-0.25)
    assert len(result.bootstrap.replication_manifests) == 4
    assert all(
        len(manifest.segment_manifest_ids) == 2
        and manifest.centered_statistic == 0.0
        and manifest.manifest_id.startswith("sha256-")
        for manifest in result.bootstrap.replication_manifests
    )
    assert result.bootstrap.segment_manifest_id == segmentation.segment_manifest_id
    assert result.bootstrap.inferential_origin_count == 259
    assert result.bootstrap.stream_manifest_id.startswith("sha256-")
    assert result.raw_p_value == result.bootstrap.p_value
    with pytest.raises(TypeError, match="raw_p_value"):
        replace(cast(Any, result), raw_p_value=0.01)

    family = apply_ten_session_holm_family(protocol, (result,))
    assert family.comparisons[0].adjusted_p_value == result.raw_p_value
    with pytest.raises(OverlapError, match="TEN_SESSION_HOLM_FAMILY_INCOMPLETE"):
        apply_ten_session_holm_family(
            protocol,
            (replace(result, comparison_identity_id="sha256-" + "0" * 64),),
        )


def test_cohorts_keep_original_modulo_gaps_cp_and_lr_as_sensitivity_only() -> None:
    cohorts = build_ten_session_cohorts(_segmentation())
    assert [row.cohort_index for row in cohorts] == list(range(10))
    assert cohorts[1].scheduled_indices == (1, 11, 21)
    assert cohorts[1].complete_indices == (1, 11, 21)
    assert cohorts[3].scheduled_indices == (3, 13, 23)
    assert cohorts[3].gap_indices == (3,)
    assert cohorts[3].complete_indices == (13, 23)
    assert cohorts[3].fhs is not None
    assert cohorts[3].fhs.evidence_use == "SENSITIVITY_ONLY"
    assert cohorts[3].fhs.cp95_lower is not None
    assert cohorts[3].fhs.cp95_upper is not None
    assert cohorts[3].fhs.transition_counts == (1, 0, 0, 0)
    assert cohorts[3].fhs.lr_ind == 0.0


@pytest.mark.parametrize(
    ("count", "expected"),
    [
        (249, TenSessionEvidenceTier.NOT_ENOUGH_EVIDENCE),
        (250, TenSessionEvidenceTier.LIMITED_EVIDENCE),
        (999, TenSessionEvidenceTier.LIMITED_EVIDENCE),
        (1_000, TenSessionEvidenceTier.DIAGNOSTIC_EVIDENCE),
        (2_499, TenSessionEvidenceTier.DIAGNOSTIC_EVIDENCE),
        (2_500, TenSessionEvidenceTier.DEEP_DIAGNOSTIC_EVIDENCE),
        (4_999, TenSessionEvidenceTier.DEEP_DIAGNOSTIC_EVIDENCE),
        (5_000, TenSessionEvidenceTier.TARGET_DIAGNOSTIC_DEPTH),
    ],
)
def test_tier_boundaries_are_exact(count: int, expected: TenSessionEvidenceTier) -> None:
    result = classify_ten_session_evidence(count, build_ten_session_cohorts(_segmentation()))
    assert result.count_derived_tier is expected
    assert result.published_tier is expected
    assert result.tier_cap_reason_code is None
    assert result.overlap_warning
    assert result.tail_scarcity_warning


def test_empty_cohort_caps_deep_and_target_without_fabrication() -> None:
    cohorts = list(build_ten_session_cohorts(_segmentation()))
    cohorts[9] = replace(
        cohorts[9],
        complete_indices=(),
        fhs=None,
        direct_hs=None,
    )
    result = classify_ten_session_evidence(5_000, tuple(cohorts))
    assert result.count_derived_tier is TenSessionEvidenceTier.TARGET_DIAGNOSTIC_DEPTH
    assert result.published_tier is TenSessionEvidenceTier.DIAGNOSTIC_EVIDENCE
    assert result.tier_cap_reason_code == TEN_SESSION_EMPTY_COHORT_TIER_CAP


def test_pooled_iid_es_pass_traffic_light_and_promotion_are_structurally_unavailable() -> None:
    assert {
        TEN_SESSION_STRUCTURAL_INAPPLICABILITY.pooled_iid_interval,
        TEN_SESSION_STRUCTURAL_INAPPLICABILITY.pooled_kupiec_christoffersen,
        TEN_SESSION_STRUCTURAL_INAPPLICABILITY.regulatory_traffic_light,
        TEN_SESSION_STRUCTURAL_INAPPLICABILITY.binary_es_pass_fail,
        TEN_SESSION_STRUCTURAL_INAPPLICABILITY.promotion,
    } == {StructuralApplicability.NOT_APPLICABLE}
    approved = " ".join(
        classify_ten_session_evidence(
            count,
            build_ten_session_cohorts(_segmentation()),
        ).approved_limit_wording
        for count in (249, 250, 1_000, 2_500, 5_000)
    ).lower()
    assert not {"passed", "safe", "accurate", "proven"} & set(approved.split())
