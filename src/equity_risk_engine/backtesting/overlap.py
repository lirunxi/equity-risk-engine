"""Pure D138 overlap-aware ten-session evidence primitives.

The module owns no forecast or realization calculation.  It validates already-scored
same-origin FHS/control vectors, preserves the complete schedule while forming maximal
segments and cohorts, and delegates every stochastic draw to the qualified M6 draw
boundary.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import StrEnum
from hashlib import sha256
from typing import Final, cast

from scipy.stats import beta  # type: ignore[import-untyped]

from equity_risk_engine.backtesting.contracts import (
    BacktestScoreId,
    PairedComparisonDirection,
)
from equity_risk_engine.backtesting.protocol import (
    BacktestProtocolGraph,
    LockedPairedComparison,
)
from equity_risk_engine.backtesting.random_draws import (
    BacktestDrawEvidence,
    draw_stationary_indices,
)
from equity_risk_engine.backtesting.streams import (
    SCORE_REPLICATION_LADDER,
    BacktestSemanticStreamKey,
    BacktestStreamPurpose,
)
from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.models.contracts import EvaluationMethod

OVERLAP_POLICY_ID: Final = "OVERLAP_AWARE_SEGMENTED_STATIONARY_BOOTSTRAP_10D_V1"
MIN_INFERENTIAL_SEGMENT_LENGTH: Final = 10
MIN_TEN_SESSION_INFERENCE_ORIGINS: Final = 250
TEN_SESSION_EMPTY_COHORT_TIER_CAP: Final = FailureCode("TEN_SESSION_EMPTY_COHORT_TIER_CAP")
BLOCK_LENGTH_CAPPED_TO_SEGMENT: Final = FailureCode("BLOCK_LENGTH_CAPPED_TO_SEGMENT")
SHORT_SEGMENT_EXCLUDED: Final = FailureCode("SHORT_SEGMENT_EXCLUDED")

_FHS_METHOD: Final = EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D
_CONTROL_METHOD: Final = EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL
_REQUIRED_COMPONENTS: Final = {
    0.975: ("FZ0_SCORE", "QUANTILE_SCORE", "Z2_TERM"),
    0.99: ("QUANTILE_SCORE",),
}


class OverlapError(ValueError):
    """Stable fail-closed ten-session overlap error."""

    __slots__ = ("code", "field")

    def __init__(self, code: str, *, field: str) -> None:
        self.code = FailureCode(code)
        self.field = field
        super().__init__(f"{self.code}: invalid {field}")


def _error(code: str, field: str) -> OverlapError:
    return OverlapError(code, field=field)


def _sha256_id(value: object, *, field: str, prefix: str = "sha256-") -> str:
    if (
        type(value) is not str
        or not value.startswith(prefix)
        or len(value) != len(prefix) + 64
        or any(character not in "0123456789abcdef" for character in value[len(prefix) :])
    ):
        raise _error("TEN_SESSION_ID_INVALID", field)
    return value


def _finite(value: object, *, field: str) -> float:
    if type(value) is not float or not math.isfinite(value):
        raise _error("TEN_SESSION_SCORE_INVALID", field)
    return 0.0 if value == 0.0 else value


class BootstrapSide(StrEnum):
    FHS = "FHS"
    DIRECT_HS = "DIRECT_HS"
    PAIRED_DIFFERENCE = "PAIRED_DIFFERENCE"


class BlockLengthProfile(StrEnum):
    HALF = "HALF"
    BASE = "BASE"
    DOUBLE = "DOUBLE"


class TenSessionEvidenceTier(StrEnum):
    NOT_ENOUGH_EVIDENCE = "NOT_ENOUGH_EVIDENCE"
    LIMITED_EVIDENCE = "LIMITED_EVIDENCE"
    DIAGNOSTIC_EVIDENCE = "DIAGNOSTIC_EVIDENCE"
    DEEP_DIAGNOSTIC_EVIDENCE = "DEEP_DIAGNOSTIC_EVIDENCE"
    TARGET_DIAGNOSTIC_DEPTH = "TARGET_DIAGNOSTIC_DEPTH"


class StructuralApplicability(StrEnum):
    NOT_APPLICABLE = "NOT_APPLICABLE"


@dataclass(frozen=True, slots=True, init=False)
class TenSessionModelScores:
    """All required per-origin score components for one ten-session method."""

    model_id: str
    evaluation_method: EvaluationMethod
    coverage_exception: bool
    score_components: tuple[tuple[str, float], ...]

    def __init__(
        self,
        *,
        model_id: object,
        evaluation_method: object,
        coverage_exception: object,
        score_components: object,
    ) -> None:
        checked_model = _sha256_id(model_id, field="model_id", prefix="model-sha256-")
        if type(evaluation_method) is not EvaluationMethod or evaluation_method not in {
            _FHS_METHOD,
            _CONTROL_METHOD,
        }:
            raise _error("TEN_SESSION_METHOD_INVALID", "evaluation_method")
        if type(coverage_exception) is not bool or type(score_components) is not tuple:
            raise _error("TEN_SESSION_SCORE_INVALID", "score_components")
        checked: list[tuple[str, float]] = []
        for row in cast(tuple[object, ...], score_components):
            if type(row) is not tuple or len(row) != 2 or type(row[0]) is not str:
                raise _error("TEN_SESSION_SCORE_INVALID", "score_components")
            try:
                name = normalize_identifier(row[0])
            except ValueError:
                raise _error("TEN_SESSION_SCORE_INVALID", "score_components") from None
            checked.append((name, _finite(row[1], field=name)))
        ordered = tuple(sorted(checked))
        if not ordered or len({name for name, _ in ordered}) != len(ordered):
            raise _error("TEN_SESSION_SCORE_INVALID", "score_components")
        object.__setattr__(self, "model_id", checked_model)
        object.__setattr__(self, "evaluation_method", evaluation_method)
        object.__setattr__(self, "coverage_exception", coverage_exception)
        object.__setattr__(self, "score_components", ordered)

    def score(self, component_id: str) -> float:
        for name, value in self.score_components:
            if name == component_id:
                return value
        raise _error("TEN_SESSION_SCORE_COMPONENT_MISSING", "component_id")

    def canonical_payload(self) -> dict[str, object]:
        return {
            "coverage_exception": self.coverage_exception,
            "evaluation_method": self.evaluation_method.value,
            "model_id": self.model_id,
            "score_components": [
                {"component_id": name, "value": value} for name, value in self.score_components
            ],
        }


@dataclass(frozen=True, slots=True, init=False)
class TenSessionOriginVector:
    """One atomic same-scope FHS/control/shared-realization vector."""

    protocol_calculation_id: str
    expected_schedule_index: int
    target_session: date
    common_scope_id: str
    realization_id: str
    confidence_level: float
    realized_loss: float
    fhs: TenSessionModelScores
    direct_hs: TenSessionModelScores
    paired_scope_id: str

    def __init__(
        self,
        *,
        protocol_calculation_id: object,
        expected_schedule_index: object,
        target_session: object,
        common_scope_id: object,
        realization_id: object,
        confidence_level: object,
        realized_loss: object,
        fhs: object,
        direct_hs: object,
    ) -> None:
        protocol = _sha256_id(protocol_calculation_id, field="protocol_calculation_id")
        scope = _sha256_id(common_scope_id, field="common_scope_id")
        realization = _sha256_id(realization_id, field="realization_id")
        if type(expected_schedule_index) is not int or expected_schedule_index < 0:
            raise _error("TEN_SESSION_SCHEDULE_INVALID", "expected_schedule_index")
        if isinstance(target_session, date) and not isinstance(target_session, datetime):
            target = target_session
        else:
            raise _error("TEN_SESSION_SCHEDULE_INVALID", "target_session")
        if type(confidence_level) is not float or confidence_level not in _REQUIRED_COMPONENTS:
            raise _error("TEN_SESSION_CONFIDENCE_INVALID", "confidence_level")
        if (
            type(fhs) is not TenSessionModelScores
            or type(direct_hs) is not TenSessionModelScores
            or fhs.evaluation_method is not _FHS_METHOD
            or direct_hs.evaluation_method is not _CONTROL_METHOD
            or fhs.model_id == direct_hs.model_id
        ):
            raise _error("TEN_SESSION_PAIR_INVALID", "model_pair")
        required = _REQUIRED_COMPONENTS[confidence_level]
        if (
            tuple(name for name, _ in fhs.score_components) != required
            or tuple(name for name, _ in direct_hs.score_components) != required
        ):
            raise _error("TEN_SESSION_SCORE_COMPONENT_MISSING", "score_components")
        loss = _finite(realized_loss, field="realized_loss")
        paired_payload = {
            "common_scope_id": scope,
            "confidence_level": confidence_level,
            "horizon_sessions": 10,
            "ordered_model_evaluations": [
                {
                    "evaluation_method": fhs.evaluation_method.value,
                    "model_id": fhs.model_id,
                    "role": "FHS_CANDIDATE",
                },
                {
                    "evaluation_method": direct_hs.evaluation_method.value,
                    "model_id": direct_hs.model_id,
                    "role": "DIRECT_HS_CHALLENGER",
                },
            ],
            "protocol_calculation_id": protocol,
        }
        object.__setattr__(self, "protocol_calculation_id", protocol)
        object.__setattr__(self, "expected_schedule_index", expected_schedule_index)
        object.__setattr__(self, "target_session", target)
        object.__setattr__(self, "common_scope_id", scope)
        object.__setattr__(self, "realization_id", realization)
        object.__setattr__(self, "confidence_level", confidence_level)
        object.__setattr__(self, "realized_loss", loss)
        object.__setattr__(self, "fhs", fhs)
        object.__setattr__(self, "direct_hs", direct_hs)
        object.__setattr__(self, "paired_scope_id", canonical_sha256_id(paired_payload))

    def statistic(self, component_id: str, side: BootstrapSide) -> float:
        fhs_value = self.fhs.score(component_id)
        direct_value = self.direct_hs.score(component_id)
        if side is BootstrapSide.FHS:
            return fhs_value
        if side is BootstrapSide.DIRECT_HS:
            return direct_value
        return fhs_value - direct_value

    def canonical_payload(self) -> dict[str, object]:
        return {
            "common_scope_id": self.common_scope_id,
            "confidence_level": self.confidence_level,
            "direct_hs": self.direct_hs.canonical_payload(),
            "expected_schedule_index": self.expected_schedule_index,
            "fhs": self.fhs.canonical_payload(),
            "paired_scope_id": self.paired_scope_id,
            "protocol_calculation_id": self.protocol_calculation_id,
            "realization_id": self.realization_id,
            "realized_loss": self.realized_loss,
            "target_session": self.target_session,
        }


@dataclass(frozen=True, slots=True)
class TenSessionSegment:
    segment_index: int
    vectors: tuple[TenSessionOriginVector, ...]
    inferential: bool

    @property
    def schedule_indices(self) -> tuple[int, ...]:
        return tuple(row.expected_schedule_index for row in self.vectors)

    @property
    def length(self) -> int:
        return len(self.vectors)


@dataclass(frozen=True, slots=True)
class TenSessionSegmentation:
    scheduled_indices: tuple[int, ...]
    segments: tuple[TenSessionSegment, ...]
    gap_indices: tuple[int, ...]
    gap_run_lengths: tuple[int, ...]
    complete_origin_count: int
    inferential_origin_count: int
    short_segment_exclusion_count: int
    segment_manifest_id: str

    @property
    def inferential_segments(self) -> tuple[TenSessionSegment, ...]:
        return tuple(row for row in self.segments if row.inferential)

    @property
    def short_segment_lengths(self) -> tuple[int, ...]:
        return tuple(row.length for row in self.segments if not row.inferential)


def _runs(indices: tuple[int, ...], *, step: int = 1) -> tuple[tuple[int, ...], ...]:
    if not indices:
        return ()
    output: list[list[int]] = [[indices[0]]]
    for value in indices[1:]:
        if value == output[-1][-1] + step:
            output[-1].append(value)
        else:
            output.append([value])
    return tuple(tuple(row) for row in output)


def partition_ten_session_segments(
    scheduled_indices: object,
    complete_vectors: object,
) -> TenSessionSegmentation:
    """Partition maximal complete runs without deleting or renumbering gaps."""

    if type(scheduled_indices) is not tuple or type(complete_vectors) is not tuple:
        raise _error("TEN_SESSION_SEGMENT_INPUT_INVALID", "inputs")
    scheduled = cast(tuple[object, ...], scheduled_indices)
    if (
        not scheduled
        or any(type(value) is not int or value < 0 for value in scheduled)
        or cast(tuple[int, ...], scheduled) != tuple(range(len(scheduled)))
    ):
        raise _error("TEN_SESSION_SCHEDULE_INVALID", "scheduled_indices")
    vectors = cast(tuple[object, ...], complete_vectors)
    if any(type(row) is not TenSessionOriginVector for row in vectors):
        raise _error("TEN_SESSION_PAIR_INVALID", "complete_vectors")
    typed = cast(tuple[TenSessionOriginVector, ...], vectors)
    by_index = {row.expected_schedule_index: row for row in typed}
    if len(by_index) != len(typed) or not set(by_index) <= set(cast(tuple[int, ...], scheduled)):
        raise _error("TEN_SESSION_PAIR_INVALID", "complete_vectors")
    if typed:
        first = typed[0]
        if any(
            row.protocol_calculation_id != first.protocol_calculation_id
            or row.common_scope_id != first.common_scope_id
            or row.confidence_level != first.confidence_level
            or row.paired_scope_id != first.paired_scope_id
            for row in typed
        ):
            raise _error("TEN_SESSION_PAIR_SCOPE_MISMATCH", "complete_vectors")
    complete_indices = tuple(
        index for index in cast(tuple[int, ...], scheduled) if index in by_index
    )
    segments = tuple(
        TenSessionSegment(
            segment_index=index,
            vectors=tuple(by_index[value] for value in run),
            inferential=len(run) >= MIN_INFERENTIAL_SEGMENT_LENGTH,
        )
        for index, run in enumerate(_runs(complete_indices))
    )
    gaps = tuple(index for index in cast(tuple[int, ...], scheduled) if index not in by_index)
    gap_lengths = tuple(len(row) for row in _runs(gaps))
    complete_count = len(typed)
    inferential_count = sum(row.length for row in segments if row.inferential)
    short_count = complete_count - inferential_count
    manifest_payload = {
        "complete_origin_count": complete_count,
        "gap_indices": list(gaps),
        "inferential_origin_count": inferential_count,
        "policy_id": OVERLAP_POLICY_ID,
        "scheduled_indices": list(scheduled),
        "segments": [
            {
                "finding_code": None if row.inferential else SHORT_SEGMENT_EXCLUDED.value,
                "inferential": row.inferential,
                "schedule_indices": list(row.schedule_indices),
                "segment_index": row.segment_index,
            }
            for row in segments
        ],
        "short_segment_exclusion_count": short_count,
    }
    return TenSessionSegmentation(
        scheduled_indices=cast(tuple[int, ...], scheduled),
        segments=segments,
        gap_indices=gaps,
        gap_run_lengths=gap_lengths,
        complete_origin_count=complete_count,
        inferential_origin_count=inferential_count,
        short_segment_exclusion_count=short_count,
        segment_manifest_id=canonical_sha256_id(manifest_payload),
    )


def _ceil_cuberoot(value: int) -> int:
    root = int(round(value ** (1.0 / 3.0)))
    while root**3 < value:
        root += 1
    while root > 0 and (root - 1) ** 3 >= value:
        root -= 1
    return root


@dataclass(frozen=True, slots=True)
class SegmentBlockLength:
    segment_index: int
    segment_length: int
    requested_block_length: int
    effective_block_length: int
    cap_reason_code: FailureCode | None


@dataclass(frozen=True, slots=True)
class BlockLengthPlan:
    profile: BlockLengthProfile
    requested_block_length: int
    segments: tuple[SegmentBlockLength, ...]


def plan_ten_session_block_lengths(
    segmentation: object,
) -> tuple[BlockLengthPlan, BlockLengthPlan, BlockLengthPlan]:
    if type(segmentation) is not TenSessionSegmentation:
        raise _error("TEN_SESSION_SEGMENT_INPUT_INVALID", "segmentation")
    n = segmentation.inferential_origin_count
    if n < MIN_INFERENTIAL_SEGMENT_LENGTH:
        raise _error("TEN_SESSION_INFERENCE_UNAVAILABLE", "inferential_origin_count")
    base = max(10, _ceil_cuberoot(n))
    requested = {
        BlockLengthProfile.HALF: max(10, math.ceil(base / 2)),
        BlockLengthProfile.BASE: base,
        BlockLengthProfile.DOUBLE: min(n, 2 * base),
    }
    return cast(
        tuple[BlockLengthPlan, BlockLengthPlan, BlockLengthPlan],
        tuple(
            BlockLengthPlan(
                profile=profile,
                requested_block_length=requested[profile],
                segments=tuple(
                    SegmentBlockLength(
                        segment_index=segment.segment_index,
                        segment_length=segment.length,
                        requested_block_length=requested[profile],
                        effective_block_length=min(requested[profile], segment.length),
                        cap_reason_code=(
                            BLOCK_LENGTH_CAPPED_TO_SEGMENT
                            if requested[profile] > segment.length
                            else None
                        ),
                    )
                    for segment in segmentation.inferential_segments
                ),
            )
            for profile in BlockLengthProfile
        ),
    )


@dataclass(frozen=True, slots=True)
class BootstrapStatistic:
    component_id: str
    side: BootstrapSide

    def __post_init__(self) -> None:
        try:
            normalized = normalize_identifier(self.component_id)
        except ValueError:
            raise _error("TEN_SESSION_STATISTIC_INVALID", "component_id") from None
        if normalized != self.component_id or type(self.side) is not BootstrapSide:
            raise _error("TEN_SESSION_STATISTIC_INVALID", "statistic")


@dataclass(frozen=True, slots=True)
class SegmentReplicationManifest:
    profile: BlockLengthProfile
    replication_index: int
    segment_index: int
    source_schedule_indices: tuple[int, ...]
    sampled_offsets: tuple[int, ...]
    sampled_schedule_indices: tuple[int, ...]
    requested_block_length: int
    effective_block_length: int
    draw_evidence: BacktestDrawEvidence
    manifest_id: str


@dataclass(frozen=True, slots=True)
class SegmentedBootstrapReplication:
    replication_index: int
    statistic_value: float
    segment_manifests: tuple[SegmentReplicationManifest, ...]


@dataclass(frozen=True, slots=True)
class SegmentedBootstrapResult:
    policy_id: str
    statistic: BootstrapStatistic
    profile: BlockLengthProfile
    requested_replication_count: int
    used_replication_count: int
    observed_estimate: float
    bootstrap_standard_error: float
    interval_lower: float
    interval_upper: float
    distribution_checksum: str
    segment_manifest_id: str
    stream_manifest_id: str
    replications: tuple[SegmentedBootstrapReplication, ...]


def _inverse_cdf(values: tuple[float, ...], probability: float) -> float:
    ordered = sorted(values)
    index = max(0, math.ceil(probability * len(ordered)) - 1)
    return ordered[index]


def _distribution_checksum(
    values: tuple[float, ...], *, statistic: BootstrapStatistic, profile: BlockLengthProfile
) -> str:
    header = canonical_json_bytes(
        {
            "algorithm_id": "EMPIRICAL_INVERSE_CDF_LITTLE_ENDIAN_FLOAT64_V1",
            "component_id": statistic.component_id,
            "profile": profile.value,
            "side": statistic.side.value,
        }
    )
    digest = sha256(header + b"".join(struct.pack("<d", value) for value in values)).hexdigest()
    return f"sha256-{digest}"


def _draw_indices(
    *, key: BacktestSemanticStreamKey, root_seed: int, count: int, block: int
) -> tuple[tuple[int, ...], BacktestDrawEvidence]:
    result = draw_stationary_indices(
        key=key,
        root_seed=root_seed,
        observation_count=count,
        block_length=block,
    )
    if type(result.value) is not tuple:
        raise _error("TEN_SESSION_DRAW_RESULT_INVALID", "indices")
    return result.value, result.evidence


def run_segmented_stationary_bootstrap(
    segmentation: object,
    statistic: object,
    *,
    profile: object,
    root_seed: object,
) -> SegmentedBootstrapResult:
    """Resample whole paired vectors with one independent stream per segment/replication."""

    if (
        type(segmentation) is not TenSessionSegmentation
        or type(statistic) is not BootstrapStatistic
        or type(profile) is not BlockLengthProfile
        or type(root_seed) is not int
        or root_seed < 0
    ):
        raise _error("TEN_SESSION_BOOTSTRAP_INPUT_INVALID", "inputs")
    replication_count = SCORE_REPLICATION_LADDER[0]
    ordered_replications = range(replication_count)
    plans = {row.profile: row for row in plan_ten_session_block_lengths(segmentation)}
    plan = plans[profile]
    segments = segmentation.inferential_segments
    if not segments:
        raise _error("TEN_SESSION_INFERENCE_UNAVAILABLE", "segments")
    first = segments[0].vectors[0]
    required = _REQUIRED_COMPONENTS[first.confidence_level]
    if statistic.component_id not in required:
        raise _error("TEN_SESSION_SCORE_COMPONENT_MISSING", "component_id")
    observed_values = tuple(
        vector.statistic(statistic.component_id, statistic.side)
        for segment in segments
        for vector in segment.vectors
    )
    observed = math.fsum(observed_values) / len(observed_values)
    outputs: list[SegmentedBootstrapReplication] = []
    for replication_index in ordered_replications:
        sampled_values: list[float] = []
        manifests: list[SegmentReplicationManifest] = []
        for segment, block_plan in zip(segments, plan.segments, strict=True):
            key = BacktestSemanticStreamKey(
                protocol_calculation_id=first.protocol_calculation_id,
                horizon_sessions=10,
                expected_schedule_index_or_slice="FULL_COMMON_SET",
                model_id=first.fhs.model_id,
                evaluation_method=first.fhs.evaluation_method,
                confidence_level=first.confidence_level,
                statistic_id=f"{OVERLAP_POLICY_ID}:{statistic.side.value}:{statistic.component_id}",
                block_length=block_plan.effective_block_length,
                segment_index=segment.segment_index,
                replication_index=replication_index,
                purpose=BacktestStreamPurpose.SEGMENTED_STATIONARY_BOOTSTRAP,
                paired_scope_id=first.paired_scope_id,
            )
            offsets, draw_evidence = _draw_indices(
                key=key,
                root_seed=root_seed,
                count=segment.length,
                block=block_plan.effective_block_length,
            )
            if len(offsets) != segment.length or any(
                type(value) is not int or not 0 <= value < segment.length for value in offsets
            ):
                raise _error("TEN_SESSION_DRAW_RESULT_INVALID", "indices")
            schedule_indices = tuple(
                segment.vectors[value].expected_schedule_index for value in offsets
            )
            sampled_values.extend(
                segment.vectors[value].statistic(statistic.component_id, statistic.side)
                for value in offsets
            )
            payload = {
                "effective_block_length": block_plan.effective_block_length,
                "profile": profile.value,
                "replication_index": replication_index,
                "requested_block_length": block_plan.requested_block_length,
                "sampled_offsets": list(offsets),
                "segment_index": segment.segment_index,
                "source_schedule_indices": list(segment.schedule_indices),
                "draw_evidence": draw_evidence.canonical_payload(),
            }
            manifests.append(
                SegmentReplicationManifest(
                    profile=profile,
                    replication_index=replication_index,
                    segment_index=segment.segment_index,
                    source_schedule_indices=segment.schedule_indices,
                    sampled_offsets=offsets,
                    sampled_schedule_indices=schedule_indices,
                    requested_block_length=block_plan.requested_block_length,
                    effective_block_length=block_plan.effective_block_length,
                    draw_evidence=draw_evidence,
                    manifest_id=canonical_sha256_id(payload),
                )
            )
        value = math.fsum(sampled_values) / len(sampled_values)
        outputs.append(
            SegmentedBootstrapReplication(
                replication_index=replication_index,
                statistic_value=0.0 if value == 0.0 else value,
                segment_manifests=tuple(manifests),
            )
        )
    distribution = tuple(row.statistic_value for row in outputs)
    if len(distribution) == 1:
        standard_error = 0.0
    else:
        center = math.fsum(distribution) / len(distribution)
        standard_error = math.sqrt(
            math.fsum((value - center) ** 2 for value in distribution) / (len(distribution) - 1)
        )
    stream_manifest_id = canonical_sha256_id(
        {
            "manifest_contract_id": "SEGMENTED_STATIONARY_STREAM_MANIFEST_V1",
            "ordered_replications": [
                {
                    "replication_index": replication.replication_index,
                    "segments": [
                        {
                            "draw_evidence_id": segment.draw_evidence.evidence_id,
                            "manifest_id": segment.manifest_id,
                            "segment_index": segment.segment_index,
                        }
                        for segment in replication.segment_manifests
                    ],
                }
                for replication in outputs
            ],
            "requested_replication_count": replication_count,
            "used_replication_count": len(outputs),
        }
    )
    return SegmentedBootstrapResult(
        policy_id=OVERLAP_POLICY_ID,
        statistic=statistic,
        profile=profile,
        requested_replication_count=replication_count,
        used_replication_count=len(distribution),
        observed_estimate=observed,
        bootstrap_standard_error=standard_error,
        interval_lower=_inverse_cdf(distribution, 0.025),
        interval_upper=_inverse_cdf(distribution, 0.975),
        distribution_checksum=_distribution_checksum(
            distribution,
            statistic=statistic,
            profile=profile,
        ),
        segment_manifest_id=segmentation.segment_manifest_id,
        stream_manifest_id=stream_manifest_id,
        replications=tuple(outputs),
    )


class TenSessionScreenClassification(StrEnum):
    RED_STATISTICAL_SCREEN = "RED_STATISTICAL_SCREEN"
    AMBER_STATISTICAL_SCREEN = "AMBER_STATISTICAL_SCREEN"
    NO_REJECTION_AT_5_PERCENT = "NO_REJECTION_AT_5_PERCENT"
    MONTE_CARLO_SCREEN_UNCERTAIN = "MONTE_CARLO_SCREEN_UNCERTAIN"


@dataclass(frozen=True, slots=True)
class ExactProbabilityInterval:
    confidence_level: float
    lower: float
    upper: float


@dataclass(frozen=True, slots=True)
class TenSessionReplicationManifest:
    replication_index: int
    centered_statistic: float
    segment_manifest_ids: tuple[str, ...]
    draw_evidence_ids: tuple[str, ...]
    manifest_id: str


@dataclass(frozen=True, slots=True)
class TenSessionAdaptiveBootstrapEvidence:
    policy_id: str
    statistic_id: str
    score_id: BacktestScoreId
    profile: BlockLengthProfile
    block_plan: BlockLengthPlan
    requested_replication_count: int
    used_replication_count: int
    observed_estimate: float
    bootstrap_standard_error: float
    interval_lower: float
    interval_upper: float
    exceedance_count: int
    p_value: float
    monte_carlo_standard_error: float
    monte_carlo_interval: ExactProbabilityInterval
    classification: TenSessionScreenClassification
    distribution_checksum: str
    interval_distribution_checksum: str
    segment_manifest_id: str
    segment_count: int
    complete_origin_count: int
    inferential_origin_count: int
    short_segment_count: int
    short_segment_lengths: tuple[int, ...]
    effective_block_lengths: tuple[int, ...]
    cap_reason_codes: tuple[FailureCode, ...]
    stream_manifest_id: str
    stopping_reason: str
    replication_manifests: tuple[TenSessionReplicationManifest, ...]


@dataclass(frozen=True, slots=True)
class TenSessionPairedScorePlan:
    protocol: BacktestProtocolGraph
    comparison_id: str
    segmentation: TenSessionSegmentation


@dataclass(frozen=True, slots=True)
class TenSessionPairedScoreComparison:
    comparison_id: str
    comparison_identity_id: str
    protocol_calculation_id: str
    horizon_sessions: int
    confidence_level: float
    score_id: BacktestScoreId
    direction: PairedComparisonDirection
    candidate_model_id: str
    candidate_evaluation_method: EvaluationMethod
    challenger_model_id: str
    challenger_evaluation_method: EvaluationMethod
    common_schedule_indices: tuple[int, ...]
    gap_indices: tuple[int, ...]
    short_segment_indices: tuple[int, ...]
    mean_difference: float
    adjusted_p_value: float | None
    bootstrap: TenSessionAdaptiveBootstrapEvidence

    @property
    def pair_identity_id(self) -> str:
        return self.comparison_identity_id

    @property
    def raw_p_value(self) -> float:
        """Return only the p-value carried by the bound bootstrap evidence."""

        return self.bootstrap.p_value


@dataclass(frozen=True, slots=True)
class TenSessionHolmFamilyResult:
    multiplicity_policy_id: str
    comparisons: tuple[TenSessionPairedScoreComparison, ...]


def _exact_probability_interval(
    success_count: int,
    trial_count: int,
    *,
    confidence_level: float,
) -> ExactProbabilityInterval:
    alpha = 1.0 - confidence_level
    lower = (
        0.0
        if success_count == 0
        else float(beta.ppf(alpha / 2.0, success_count, trial_count - success_count + 1))
    )
    upper = (
        1.0
        if success_count == trial_count
        else float(
            beta.ppf(
                1.0 - alpha / 2.0,
                success_count + 1,
                trial_count - success_count,
            )
        )
    )
    if not math.isfinite(lower) or not math.isfinite(upper) or not 0.0 <= lower <= upper <= 1.0:
        raise _error("TEN_SESSION_MONTE_CARLO_NUMERICAL_INVALID", "interval")
    return ExactProbabilityInterval(confidence_level, lower, upper)


def _screen_band(
    interval: ExactProbabilityInterval,
) -> TenSessionScreenClassification | None:
    if interval.upper < 0.01:
        return TenSessionScreenClassification.RED_STATISTICAL_SCREEN
    if interval.lower >= 0.01 and interval.upper < 0.05:
        return TenSessionScreenClassification.AMBER_STATISTICAL_SCREEN
    if interval.lower >= 0.05:
        return TenSessionScreenClassification.NO_REJECTION_AT_5_PERCENT
    return None


def _locked_ten_session_comparison(
    plan: TenSessionPairedScorePlan,
) -> LockedPairedComparison:
    if (
        type(plan) is not TenSessionPairedScorePlan
        or type(plan.protocol) is not BacktestProtocolGraph
        or type(plan.segmentation) is not TenSessionSegmentation
    ):
        raise _error("TEN_SESSION_PAIRED_PLAN_INVALID", "plan")
    comparison = plan.protocol.lock_spec.comparison_by_id(plan.comparison_id)
    if (
        comparison.horizon_sessions != 10
        or comparison.candidate_identity.evaluation_method is not _FHS_METHOD
        or comparison.challenger_identity.evaluation_method is not _CONTROL_METHOD
        or comparison.direction
        is not PairedComparisonDirection.CANDIDATE_MINUS_CHALLENGER_LOWER_IS_BETTER
    ):
        raise _error("TEN_SESSION_PAIRED_PLAN_MISMATCH", "comparison")
    expected = tuple(
        row.identity.expected_schedule_index for row in plan.protocol.rows_for_horizon(10)
    )
    target_by_index = {
        row.identity.expected_schedule_index: row.target_session
        for row in plan.protocol.rows_for_horizon(10)
    }
    if plan.segmentation.scheduled_indices != expected:
        raise _error("TEN_SESSION_PAIRED_PLAN_MISMATCH", "scheduled_indices")
    if any(
        vector.target_session != target_by_index.get(vector.expected_schedule_index)
        for segment in plan.segmentation.segments
        for vector in segment.vectors
    ):
        raise _error("TEN_SESSION_PAIRED_PLAN_MISMATCH", "target_session")
    segments = plan.segmentation.inferential_segments
    if (
        not segments
        or plan.segmentation.inferential_origin_count < MIN_TEN_SESSION_INFERENCE_ORIGINS
    ):
        raise _error("TEN_SESSION_INFERENCE_UNAVAILABLE", "inferential_origin_count")
    first = segments[0].vectors[0]
    if (
        first.protocol_calculation_id != plan.protocol.calculation.calculation_id
        or first.confidence_level != comparison.confidence_level
        or first.fhs.model_id != comparison.candidate_identity.model_id
        or first.direct_hs.model_id != comparison.challenger_identity.model_id
        or comparison.score_id.value not in _REQUIRED_COMPONENTS[first.confidence_level]
    ):
        raise _error("TEN_SESSION_PAIRED_PLAN_MISMATCH", "vector_scope")
    return comparison


def _paired_distribution_checksum(
    values: tuple[float, ...],
    *,
    comparison: LockedPairedComparison,
    centered: bool,
) -> str:
    header = canonical_json_bytes(
        {
            "algorithm_id": (
                "D150_TEN_SESSION_PAIRED_CENTERED_FLOAT64_V1"
                if centered
                else "D150_TEN_SESSION_PAIRED_INVERSE_CDF_FLOAT64_V1"
            ),
            "comparison_identity_id": comparison.comparison_identity_id,
            "score_id": comparison.score_id.value,
        }
    )
    digest = sha256(header + b"".join(struct.pack("<d", value) for value in values)).hexdigest()
    return f"sha256-{digest}"


def _one_paired_replication(
    *,
    segmentation: TenSessionSegmentation,
    comparison: LockedPairedComparison,
    block_plan: BlockLengthPlan,
    root_seed: int,
    replication_index: int,
    observed: float,
) -> tuple[float, TenSessionReplicationManifest]:
    segments = segmentation.inferential_segments
    first = segments[0].vectors[0]
    sampled_values: list[float] = []
    segment_manifest_ids: list[str] = []
    draw_evidence_ids: list[str] = []
    statistic_id = f"D150_TEN_SESSION_PAIRED_{comparison.score_id.value}_{comparison.comparison_id}"
    for segment, segment_plan in zip(segments, block_plan.segments, strict=True):
        key = BacktestSemanticStreamKey(
            protocol_calculation_id=first.protocol_calculation_id,
            horizon_sessions=10,
            expected_schedule_index_or_slice=f"COMPARISON_{comparison.comparison_id}",
            model_id=first.fhs.model_id,
            evaluation_method=first.fhs.evaluation_method,
            confidence_level=first.confidence_level,
            statistic_id=statistic_id,
            block_length=segment_plan.effective_block_length,
            segment_index=segment.segment_index,
            replication_index=replication_index,
            purpose=BacktestStreamPurpose.SEGMENTED_STATIONARY_BOOTSTRAP,
            paired_scope_id=first.paired_scope_id,
        )
        offsets, evidence = _draw_indices(
            key=key,
            root_seed=root_seed,
            count=segment.length,
            block=segment_plan.effective_block_length,
        )
        sampled_values.extend(
            segment.vectors[offset].statistic(
                comparison.score_id.value,
                BootstrapSide.PAIRED_DIFFERENCE,
            )
            for offset in offsets
        )
        segment_payload = {
            "comparison_identity_id": comparison.comparison_identity_id,
            "draw_evidence": evidence.canonical_payload(),
            "effective_block_length": segment_plan.effective_block_length,
            "profile": block_plan.profile.value,
            "replication_index": replication_index,
            "requested_block_length": segment_plan.requested_block_length,
            "sampled_offsets": list(offsets),
            "segment_index": segment.segment_index,
            "source_schedule_indices": list(segment.schedule_indices),
        }
        segment_manifest_ids.append(canonical_sha256_id(segment_payload))
        draw_evidence_ids.append(evidence.evidence_id)
    replicated = math.fsum(sampled_values) / len(sampled_values)
    centered = 0.0 if replicated == observed else replicated - observed
    manifest_payload = {
        "centered_statistic": centered,
        "comparison_identity_id": comparison.comparison_identity_id,
        "draw_evidence_ids": draw_evidence_ids,
        "replication_index": replication_index,
        "segment_manifest_ids": segment_manifest_ids,
    }
    return replicated, TenSessionReplicationManifest(
        replication_index=replication_index,
        centered_statistic=centered,
        segment_manifest_ids=tuple(segment_manifest_ids),
        draw_evidence_ids=tuple(draw_evidence_ids),
        manifest_id=canonical_sha256_id(manifest_payload),
    )


def compare_ten_session_paired_scores(
    plan: TenSessionPairedScorePlan,
) -> TenSessionPairedScoreComparison:
    """Run one exact locked ten-session comparison with adaptive segmented draws."""

    comparison = _locked_ten_session_comparison(plan)
    segmentation = plan.segmentation
    segments = segmentation.inferential_segments
    values = tuple(
        vector.statistic(comparison.score_id.value, BootstrapSide.PAIRED_DIFFERENCE)
        for segment in segments
        for vector in segment.vectors
    )
    observed = math.fsum(values) / len(values)
    block_plan = next(
        row
        for row in plan_ten_session_block_lengths(segmentation)
        if row.profile is BlockLengthProfile.BASE
    )
    replications: list[float] = []
    manifests: list[TenSessionReplicationManifest] = []
    exceedances = 0
    used = 0
    interval: ExactProbabilityInterval | None = None
    classification: TenSessionScreenClassification | None = None
    for target in SCORE_REPLICATION_LADDER:
        for replication_index in range(used, target):
            replicated, manifest = _one_paired_replication(
                segmentation=segmentation,
                comparison=comparison,
                block_plan=block_plan,
                root_seed=plan.protocol.semantic_root_seed,
                replication_index=replication_index,
                observed=observed,
            )
            replications.append(replicated)
            manifests.append(manifest)
            exceedances += abs(manifest.centered_statistic) >= abs(observed)
        used = target
        interval = _exact_probability_interval(exceedances, used, confidence_level=0.99)
        classification = _screen_band(interval)
        if classification is not None:
            break
    if interval is None:
        raise _error("TEN_SESSION_MONTE_CARLO_NUMERICAL_INVALID", "interval")
    distribution = tuple(replications)
    if len(distribution) == 1:
        bootstrap_standard_error = 0.0
    else:
        center = math.fsum(distribution) / len(distribution)
        bootstrap_standard_error = math.sqrt(
            math.fsum((value - center) ** 2 for value in distribution) / (len(distribution) - 1)
        )
    unresolved = classification is None
    resolved_classification = (
        TenSessionScreenClassification.MONTE_CARLO_SCREEN_UNCERTAIN
        if unresolved
        else cast(TenSessionScreenClassification, classification)
    )
    raw_rate = exceedances / used
    stream_manifest_id = canonical_sha256_id(
        {
            "comparison_identity_id": comparison.comparison_identity_id,
            "manifest_contract_id": "D150_SEGMENTED_ADAPTIVE_STREAM_MANIFEST_V1",
            "ordered_replication_manifest_ids": [row.manifest_id for row in manifests],
            "requested_replication_count": SCORE_REPLICATION_LADDER[-1],
            "segment_manifest_id": segmentation.segment_manifest_id,
            "used_replication_count": used,
        }
    )
    evidence = TenSessionAdaptiveBootstrapEvidence(
        policy_id=OVERLAP_POLICY_ID,
        statistic_id=(
            f"D150_TEN_SESSION_PAIRED_{comparison.score_id.value}_{comparison.comparison_id}"
        ),
        score_id=comparison.score_id,
        profile=BlockLengthProfile.BASE,
        block_plan=block_plan,
        requested_replication_count=SCORE_REPLICATION_LADDER[-1],
        used_replication_count=used,
        observed_estimate=0.0 if observed == 0.0 else observed,
        bootstrap_standard_error=(
            0.0 if bootstrap_standard_error == 0.0 else bootstrap_standard_error
        ),
        interval_lower=_inverse_cdf(distribution, 0.025),
        interval_upper=_inverse_cdf(distribution, 0.975),
        exceedance_count=exceedances,
        p_value=(1.0 + exceedances) / (used + 1.0),
        monte_carlo_standard_error=math.sqrt(raw_rate * (1.0 - raw_rate) / used),
        monte_carlo_interval=interval,
        classification=resolved_classification,
        distribution_checksum=_paired_distribution_checksum(
            tuple(row.centered_statistic for row in manifests),
            comparison=comparison,
            centered=True,
        ),
        interval_distribution_checksum=_paired_distribution_checksum(
            distribution,
            comparison=comparison,
            centered=False,
        ),
        segment_manifest_id=segmentation.segment_manifest_id,
        segment_count=len(segmentation.inferential_segments),
        complete_origin_count=segmentation.complete_origin_count,
        inferential_origin_count=segmentation.inferential_origin_count,
        short_segment_count=segmentation.short_segment_exclusion_count,
        short_segment_lengths=segmentation.short_segment_lengths,
        effective_block_lengths=tuple(row.effective_block_length for row in block_plan.segments),
        cap_reason_codes=tuple(
            row.cap_reason_code for row in block_plan.segments if row.cap_reason_code is not None
        ),
        stream_manifest_id=stream_manifest_id,
        stopping_reason=(
            "MONTE_CARLO_SCREEN_UNCERTAIN"
            if unresolved
            else "MONTE_CARLO_INTERVAL_WITHIN_SCREEN_BAND"
        ),
        replication_manifests=tuple(manifests),
    )
    first = segments[0].vectors[0]
    return TenSessionPairedScoreComparison(
        comparison_id=comparison.comparison_id,
        comparison_identity_id=comparison.comparison_identity_id,
        protocol_calculation_id=plan.protocol.calculation.calculation_id,
        horizon_sessions=10,
        confidence_level=comparison.confidence_level,
        score_id=comparison.score_id,
        direction=comparison.direction,
        candidate_model_id=first.fhs.model_id,
        candidate_evaluation_method=first.fhs.evaluation_method,
        challenger_model_id=first.direct_hs.model_id,
        challenger_evaluation_method=first.direct_hs.evaluation_method,
        common_schedule_indices=tuple(
            vector.expected_schedule_index for segment in segments for vector in segment.vectors
        ),
        gap_indices=segmentation.gap_indices,
        short_segment_indices=tuple(
            vector.expected_schedule_index
            for segment in segmentation.segments
            if not segment.inferential
            for vector in segment.vectors
        ),
        mean_difference=evidence.observed_estimate,
        adjusted_p_value=None,
        bootstrap=evidence,
    )


def _ten_session_comparison_matches_lock(
    row: TenSessionPairedScoreComparison,
    locked: LockedPairedComparison,
) -> bool:
    return (
        row.comparison_id == locked.comparison_id
        and row.comparison_identity_id == locked.comparison_identity_id
        and row.horizon_sessions == locked.horizon_sessions
        and row.confidence_level == locked.confidence_level
        and row.score_id is locked.score_id
        and row.direction is locked.direction
        and row.candidate_model_id == locked.candidate_identity.model_id
        and row.candidate_evaluation_method is locked.candidate_identity.evaluation_method
        and row.challenger_model_id == locked.challenger_identity.model_id
        and row.challenger_evaluation_method is locked.challenger_identity.evaluation_method
    )


def apply_ten_session_holm_family(
    protocol: BacktestProtocolGraph,
    comparisons: tuple[TenSessionPairedScoreComparison, ...],
) -> TenSessionHolmFamilyResult:
    """Apply Holm only to the exact complete locked ten-session family."""

    if (
        type(protocol) is not BacktestProtocolGraph
        or type(comparisons) is not tuple
        or not comparisons
        or any(type(row) is not TenSessionPairedScoreComparison for row in comparisons)
    ):
        raise _error("TEN_SESSION_HOLM_FAMILY_INVALID", "comparisons")
    first = comparisons[0]
    if first.protocol_calculation_id != protocol.calculation.calculation_id or any(
        row.protocol_calculation_id != first.protocol_calculation_id
        or row.horizon_sessions != first.horizon_sessions
        or row.confidence_level != first.confidence_level
        or row.score_id is not first.score_id
        for row in comparisons
    ):
        raise _error("TEN_SESSION_HOLM_FAMILY_INVALID", "family_scope")
    expected = protocol.lock_spec.comparison_family(
        horizon_sessions=10,
        confidence_level=first.confidence_level,
        score_id=first.score_id,
    )
    supplied = {row.comparison_id: row for row in comparisons}
    if (
        len(supplied) != len(comparisons)
        or tuple(sorted(supplied)) != tuple(sorted(row.comparison_id for row in expected))
        or any(
            not _ten_session_comparison_matches_lock(supplied[row.comparison_id], row)
            for row in expected
        )
    ):
        raise _error("TEN_SESSION_HOLM_FAMILY_INCOMPLETE", "comparisons")
    ordered = sorted(
        comparisons,
        key=lambda row: (row.raw_p_value, row.comparison_identity_id),
    )
    adjusted_by_id: dict[str, float] = {}
    running = 0.0
    count = len(ordered)
    for index, row in enumerate(ordered):
        running = max(running, min(1.0, (count - index) * row.raw_p_value))
        adjusted_by_id[row.comparison_identity_id] = running
    return TenSessionHolmFamilyResult(
        multiplicity_policy_id="HOLM_FWER_5_PERCENT_BACKTEST_SCORE_FAMILY_V1",
        comparisons=tuple(
            replace(
                supplied[row.comparison_id],
                adjusted_p_value=adjusted_by_id[row.comparison_identity_id],
            )
            for row in expected
        ),
    )


@dataclass(frozen=True, slots=True)
class CohortModelSensitivity:
    model_id: str
    evaluation_method: EvaluationMethod
    observation_count: int
    exception_count: int
    exception_rate: float | None
    cp95_lower: float | None
    cp95_upper: float | None
    transition_counts: tuple[int, int, int, int]
    lr_uc: float | None
    lr_ind: float | None
    lr_cc: float | None
    evidence_use: str = "SENSITIVITY_ONLY"


@dataclass(frozen=True, slots=True)
class TenSessionCohort:
    cohort_index: int
    scheduled_indices: tuple[int, ...]
    complete_indices: tuple[int, ...]
    gap_indices: tuple[int, ...]
    gap_run_lengths: tuple[int, ...]
    fhs: CohortModelSensitivity | None
    direct_hs: CohortModelSensitivity | None


def _xlog(value_count: int, probability: float) -> float:
    if value_count == 0:
        return 0.0
    return value_count * math.log(probability)


def _lr_values(
    exceptions: tuple[bool, ...],
    complete_indices: tuple[int, ...],
    *,
    confidence_level: float,
) -> tuple[tuple[int, int, int, int], float, float | None, float | None]:
    n = len(exceptions)
    k = sum(exceptions)
    p = 1.0 - confidence_level
    phat = k / n
    fitted = _xlog(k, phat) + _xlog(n - k, 1.0 - phat)
    null = _xlog(k, p) + _xlog(n - k, 1.0 - p)
    lr_uc = 2.0 * (fitted - null)
    counts = [[0, 0], [0, 0]]
    for left, right, left_index, right_index in zip(
        exceptions,
        exceptions[1:],
        complete_indices,
        complete_indices[1:],
        strict=False,
    ):
        if right_index == left_index + 10:
            counts[int(left)][int(right)] += 1
    n00, n01 = counts[0]
    n10, n11 = counts[1]
    transition_count = n00 + n01 + n10 + n11
    if transition_count == 0:
        return (n00, n01, n10, n11), lr_uc, None, None
    row0 = n00 + n01
    row1 = n10 + n11
    pi01 = None if row0 == 0 else n01 / row0
    pi11 = None if row1 == 0 else n11 / row1
    pi = (n01 + n11) / transition_count
    markov = 0.0
    if pi01 is not None:
        markov += _xlog(n01, pi01) + _xlog(n00, 1.0 - pi01)
    if pi11 is not None:
        markov += _xlog(n11, pi11) + _xlog(n10, 1.0 - pi11)
    independent = _xlog(n01 + n11, pi) + _xlog(n00 + n10, 1.0 - pi)
    lr_ind = 2.0 * (markov - independent)
    return (n00, n01, n10, n11), lr_uc, lr_ind, lr_uc + lr_ind


def _cohort_model(
    vectors: tuple[TenSessionOriginVector, ...],
    *,
    side: BootstrapSide,
) -> CohortModelSensitivity | None:
    if not vectors:
        return None
    scores = tuple(row.fhs if side is BootstrapSide.FHS else row.direct_hs for row in vectors)
    exceptions = tuple(row.coverage_exception for row in scores)
    n = len(exceptions)
    k = sum(exceptions)
    lower = 0.0 if k == 0 else float(beta.ppf(0.025, k, n - k + 1))
    upper = 1.0 if k == n else float(beta.ppf(0.975, k + 1, n - k))
    indices = tuple(row.expected_schedule_index for row in vectors)
    transitions, lr_uc, lr_ind, lr_cc = _lr_values(
        exceptions,
        indices,
        confidence_level=vectors[0].confidence_level,
    )
    first = scores[0]
    return CohortModelSensitivity(
        model_id=first.model_id,
        evaluation_method=first.evaluation_method,
        observation_count=n,
        exception_count=k,
        exception_rate=k / n,
        cp95_lower=lower,
        cp95_upper=upper,
        transition_counts=transitions,
        lr_uc=lr_uc,
        lr_ind=lr_ind,
        lr_cc=lr_cc,
    )


def build_ten_session_cohorts(segmentation: object) -> tuple[TenSessionCohort, ...]:
    if type(segmentation) is not TenSessionSegmentation:
        raise _error("TEN_SESSION_SEGMENT_INPUT_INVALID", "segmentation")
    vector_map = {
        vector.expected_schedule_index: vector
        for segment in segmentation.segments
        for vector in segment.vectors
    }
    output: list[TenSessionCohort] = []
    for cohort_index in range(10):
        scheduled = tuple(
            value for value in segmentation.scheduled_indices if value % 10 == cohort_index
        )
        complete = tuple(value for value in scheduled if value in vector_map)
        gaps = tuple(value for value in scheduled if value not in vector_map)
        vectors = tuple(vector_map[value] for value in complete)
        output.append(
            TenSessionCohort(
                cohort_index=cohort_index,
                scheduled_indices=scheduled,
                complete_indices=complete,
                gap_indices=gaps,
                gap_run_lengths=tuple(len(row) for row in _runs(gaps, step=10)),
                fhs=_cohort_model(vectors, side=BootstrapSide.FHS),
                direct_hs=_cohort_model(vectors, side=BootstrapSide.DIRECT_HS),
            )
        )
    return tuple(output)


@dataclass(frozen=True, slots=True)
class TenSessionEvidenceAssessment:
    count_derived_tier: TenSessionEvidenceTier
    published_tier: TenSessionEvidenceTier
    tier_cap_reason_code: FailureCode | None
    approved_limit_wording: str
    overlap_warning: bool
    tail_scarcity_warning: bool


def classify_ten_session_evidence(
    inferential_origin_count: object,
    cohorts: object,
) -> TenSessionEvidenceAssessment:
    if (
        type(inferential_origin_count) is not int
        or inferential_origin_count < 0
        or type(cohorts) is not tuple
        or len(cohorts) != 10
        or any(type(row) is not TenSessionCohort for row in cast(tuple[object, ...], cohorts))
    ):
        raise _error("TEN_SESSION_TIER_INPUT_INVALID", "inputs")
    if inferential_origin_count < 250:
        raw = TenSessionEvidenceTier.NOT_ENOUGH_EVIDENCE
        wording = "descriptive charts only"
    elif inferential_origin_count < 1_000:
        raw = TenSessionEvidenceTier.LIMITED_EVIDENCE
        wording = "diagnostics are unstable"
    elif inferential_origin_count < 2_500:
        raw = TenSessionEvidenceTier.DIAGNOSTIC_EVIDENCE
        wording = "dependence-aware inference allowed, no promotion"
    elif inferential_origin_count < 5_000:
        raw = TenSessionEvidenceTier.DEEP_DIAGNOSTIC_EVIDENCE
        wording = "all ten cohorts required; no promotion"
    else:
        raw = TenSessionEvidenceTier.TARGET_DIAGNOSTIC_DEPTH
        wording = "overlap and tail-scarcity warnings remain"
    empty = any(not cast(TenSessionCohort, row).complete_indices for row in cohorts)
    capped = empty and raw in {
        TenSessionEvidenceTier.DEEP_DIAGNOSTIC_EVIDENCE,
        TenSessionEvidenceTier.TARGET_DIAGNOSTIC_DEPTH,
    }
    return TenSessionEvidenceAssessment(
        count_derived_tier=raw,
        published_tier=(TenSessionEvidenceTier.DIAGNOSTIC_EVIDENCE if capped else raw),
        tier_cap_reason_code=TEN_SESSION_EMPTY_COHORT_TIER_CAP if capped else None,
        approved_limit_wording=wording,
        overlap_warning=True,
        tail_scarcity_warning=True,
    )


@dataclass(frozen=True, slots=True)
class TenSessionStructuralInapplicability:
    pooled_iid_interval: StructuralApplicability = StructuralApplicability.NOT_APPLICABLE
    pooled_kupiec_christoffersen: StructuralApplicability = StructuralApplicability.NOT_APPLICABLE
    regulatory_traffic_light: StructuralApplicability = StructuralApplicability.NOT_APPLICABLE
    binary_es_pass_fail: StructuralApplicability = StructuralApplicability.NOT_APPLICABLE
    promotion: StructuralApplicability = StructuralApplicability.NOT_APPLICABLE


TEN_SESSION_STRUCTURAL_INAPPLICABILITY: Final = TenSessionStructuralInapplicability()


__all__ = [
    "BLOCK_LENGTH_CAPPED_TO_SEGMENT",
    "MIN_INFERENTIAL_SEGMENT_LENGTH",
    "MIN_TEN_SESSION_INFERENCE_ORIGINS",
    "OVERLAP_POLICY_ID",
    "SHORT_SEGMENT_EXCLUDED",
    "TEN_SESSION_EMPTY_COHORT_TIER_CAP",
    "TEN_SESSION_STRUCTURAL_INAPPLICABILITY",
    "BlockLengthPlan",
    "BlockLengthProfile",
    "BootstrapSide",
    "BootstrapStatistic",
    "CohortModelSensitivity",
    "ExactProbabilityInterval",
    "OverlapError",
    "SegmentBlockLength",
    "SegmentReplicationManifest",
    "SegmentedBootstrapReplication",
    "SegmentedBootstrapResult",
    "StructuralApplicability",
    "TenSessionCohort",
    "TenSessionAdaptiveBootstrapEvidence",
    "TenSessionEvidenceAssessment",
    "TenSessionEvidenceTier",
    "TenSessionModelScores",
    "TenSessionHolmFamilyResult",
    "TenSessionOriginVector",
    "TenSessionPairedScoreComparison",
    "TenSessionPairedScorePlan",
    "TenSessionReplicationManifest",
    "TenSessionSegment",
    "TenSessionSegmentation",
    "TenSessionStructuralInapplicability",
    "TenSessionScreenClassification",
    "apply_ten_session_holm_family",
    "build_ten_session_cohorts",
    "classify_ten_session_evidence",
    "compare_ten_session_paired_scores",
    "partition_ten_session_segments",
    "plan_ten_session_block_lengths",
    "run_segmented_stationary_bootstrap",
]
