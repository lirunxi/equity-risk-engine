"""Focused M7-005 exact process-observed performance campaign tests."""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import cast

import pytest

from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.release.contracts import EvidenceStatus
from equity_risk_engine.release.performance import (
    BROWSER_PHASES,
    MEASURED_COLD_REPETITIONS,
    PAIRED_WORKFLOW_LIMIT_SECONDS,
    PHASE_BUDGETS,
    PRESSURE_SAMPLE_INTERVAL_SECONDS,
    QUOTA_COMPLETION_LIMIT_SECONDS,
    REPEATED_PROCESS_PHASES,
    RETAIL_PERFORMANCE_BUDGET_V1,
    RETAIL_PERFORMANCE_CAMPAIGN_V1,
    RSS_SAMPLE_INTERVAL_SECONDS,
    CoverageObserverState,
    EnvironmentSetting,
    FunctionalWarmupEvidence,
    MeasurementRole,
    NetworkObservation,
    PerformanceCampaign,
    PerformanceCompleteness,
    PerformanceEvidenceError,
    PerformanceExecution,
    PerformanceLineage,
    PerformanceMeasurement,
    PerformancePhase,
    PressureSampleRole,
    PressureState,
    PressureSwapSample,
    ProcessContainmentAttestation,
    ProcessContainmentBackend,
    ProcessContainmentQualification,
    ProcessExitState,
    ProcessResource,
    ProcessTreeRssSample,
    QuotaPreflightDisposition,
    QuotaPreflightEvidence,
    ResourceObservation,
    ValidatedOutput,
    WorkflowPair,
    observe_callback,
    observe_command,
    parse_performance_campaign,
    quota_completion_is_possible,
    workflow_pair_within_budget,
)
from equity_risk_engine.release.security import BrowserEngine

SHA_A = "sha256-" + "a" * 64
SHA_B = "sha256-" + "b" * 64
SHA_C = "sha256-" + "c" * 64
SHA_D = "sha256-" + "d" * 64
SHA_E = "sha256-" + "e" * 64
SHA_F = "sha256-" + "f" * 64

_OUTPUT_DIGESTS = {
    PerformancePhase.ACQUISITION_RESPONSE_REPLAY: SHA_A,
    PerformancePhase.DAILY_RISK: SHA_B,
    PerformancePhase.DASHBOARD_PROJECTION_READ: SHA_C,
    PerformancePhase.JOINED_REPORT_RENDER: SHA_D,
    PerformancePhase.RECEIVED_OVERVIEW_RENDER: SHA_E,
    PerformancePhase.ORDINARY_RISK_DRIVERS_ANCHOR: SHA_F,
}


def _lineage(phase: PerformancePhase) -> PerformanceLineage:
    arguments = ("equity-risk-release", "performance", phase.value.casefold())
    environment = (
        EnvironmentSetting("MKL_NUM_THREADS", "1"),
        EnvironmentSetting("OMP_NUM_THREADS", "1"),
    )
    return PerformanceLineage(
        code_source_id="release-candidate-source-v1",
        code_source_digest=SHA_A,
        dependency_lock_id="uv-lock-v1",
        dependency_lock_digest=SHA_B,
        configuration_id=f"{phase.value.casefold()}-configuration-v1",
        configuration_digest=SHA_C,
        fixture_id="synthetic-100-position-fixture-v1",
        fixture_digest=SHA_D,
        numerical_profile_id="cpython-3.13-macos-arm64-v1",
        numerical_profile_digest=SHA_E,
        command_id=f"m7-005-{phase.value.casefold()}-v1",
        command_digest=canonical_sha256_id(list(arguments)),
        environment_id="reference-environment-v1",
        environment_digest=canonical_sha256_id([row.canonical_payload() for row in environment]),
        command_arguments=arguments,
        environment=environment,
    )


def _resource(pid: int, rss_bytes: int) -> ProcessResource:
    return ProcessResource(
        pid=pid,
        create_time_ns=1_000_000_000 + pid,
        rss_bytes=rss_bytes,
        user_cpu_seconds=0.25,
        system_cpu_seconds=0.125,
    )


def _containment_attestation(
    *,
    observed_processes_digest: str = SHA_F,
    terminal_processes_digest: str = SHA_F,
    status: EvidenceStatus = EvidenceStatus.PASSED,
    execution: PerformanceExecution = PerformanceExecution.EXECUTED,
    retained: bool = True,
) -> ProcessContainmentAttestation:
    return ProcessContainmentAttestation(
        authority_id="qualified-release-runner-v1",
        authority_digest=SHA_A,
        backend=ProcessContainmentBackend.LINUX_CGROUP_V2_DELEGATED,
        scope_id="m7-005-performance-cell-v1",
        scope_digest=SHA_B,
        observed_processes_digest=observed_processes_digest,
        terminal_processes_digest=terminal_processes_digest,
        evidence_reference="benchmark/containment/m7-005-cell.json",
        status=status,
        execution=execution,
        retained=retained,
    )


@pytest.fixture
def verified_containment_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate non-containment campaign rules from the fail-closed release gate."""

    def qualifies_for_policy_test(_: ProcessContainmentAttestation) -> bool:
        return True

    monkeypatch.setattr(
        ProcessContainmentAttestation,
        "qualifies",
        property(qualifies_for_policy_test),
    )


def _observation(
    phase: PerformancePhase,
    *,
    duration_seconds: float | None = None,
    rss_bytes: int | None = None,
    network_observation: NetworkObservation | None = None,
    network_attempt_count: int = 0,
    pressure_state: PressureState = PressureState.NORMAL,
    pressure_observable: bool = True,
    swap_after: int | None = 10_000,
    exit_state: ProcessExitState = ProcessExitState.SUCCESS,
    out_of_memory: bool = False,
    escaped_worker_pids: tuple[int, ...] = (),
    coverage: CoverageObserverState = CoverageObserverState.DISABLED,
    process_containment: ProcessContainmentQualification = (
        ProcessContainmentQualification.KERNEL_BOUNDARY_QUALIFIED
    ),
) -> ResourceObservation:
    budget = PHASE_BUDGETS[phase]
    duration = budget.wall_seconds / 2.0 if duration_seconds is None else duration_seconds
    rss = 64 * 1024**2 if rss_bytes is None else rss_bytes
    duration_ns = int(round(duration * 1e9))
    observable_pressure = pressure_observable and pressure_state is not PressureState.UNOBSERVABLE
    containment_attestation = (
        _containment_attestation()
        if process_containment is ProcessContainmentQualification.KERNEL_BOUNDARY_QUALIFIED
        else None
    )
    return ResourceObservation(
        duration_seconds=duration,
        cpu_seconds=duration / 2.0,
        rss_sample_interval_seconds=RSS_SAMPLE_INTERVAL_SECONDS,
        pressure_sample_interval_seconds=PRESSURE_SAMPLE_INTERVAL_SECONDS,
        rss_samples=(
            ProcessTreeRssSample(
                elapsed_monotonic_ns=0,
                processes=(_resource(101, rss // 2), _resource(102, rss - rss // 2)),
            ),
            ProcessTreeRssSample(
                elapsed_monotonic_ns=max(duration_ns, 1),
                processes=(_resource(101, rss),),
            ),
        ),
        pressure_samples=(
            PressureSwapSample(
                elapsed_monotonic_ns=0,
                role=PressureSampleRole.BEFORE_OPERATION,
                pressure_state=(
                    pressure_state if observable_pressure else PressureState.UNOBSERVABLE
                ),
                swap_used_bytes=10_000 if observable_pressure else None,
                pressure_observable=observable_pressure,
            ),
            PressureSwapSample(
                elapsed_monotonic_ns=max(duration_ns, 1),
                role=PressureSampleRole.AFTER_VALIDATION,
                pressure_state=(
                    pressure_state if observable_pressure else PressureState.UNOBSERVABLE
                ),
                swap_used_bytes=swap_after if observable_pressure else None,
                pressure_observable=observable_pressure,
            ),
        ),
        exit_state=exit_state,
        exit_code=0 if exit_state is ProcessExitState.SUCCESS else -9,
        out_of_memory=out_of_memory,
        escaped_worker_pids=escaped_worker_pids,
        process_containment=process_containment,
        process_containment_attestation=containment_attestation,
        network_observation=(
            network_observation
            if network_observation is not None
            else (
                NetworkObservation.SYNTHETIC_REPLAY_ONLY
                if phase is PerformancePhase.ACQUISITION_RESPONSE_REPLAY
                else NetworkObservation.DENIED
            )
        ),
        network_attempt_count=network_attempt_count,
        coverage_observer_state=coverage,
    )


def _source_digest(phase: PerformancePhase) -> str | None:
    if phase is PerformancePhase.ACQUISITION_RESPONSE_REPLAY:
        return None
    if phase is PerformancePhase.DAILY_RISK:
        return SHA_A
    if phase in {
        PerformancePhase.DASHBOARD_PROJECTION_READ,
        PerformancePhase.JOINED_REPORT_RENDER,
    }:
        return SHA_B
    return SHA_C


def _measurement(
    phase: PerformancePhase,
    qualifier: int | BrowserEngine,
    *,
    observation: ResourceObservation | None = None,
    output_digest: str | None = None,
    status: EvidenceStatus = EvidenceStatus.PASSED,
    execution: PerformanceExecution = PerformanceExecution.EXECUTED,
    retained: bool = True,
) -> PerformanceMeasurement:
    browser = qualifier if type(qualifier) is BrowserEngine else None
    repetition = 1 if browser is not None else cast(int, qualifier)
    qualifier_text = browser.value.casefold() if browser is not None else f"cold-{repetition}"
    return PerformanceMeasurement(
        phase=phase,
        role=(
            MeasurementRole.REFERENCE_BROWSER_ENGINE
            if browser is not None
            else MeasurementRole.COLD_PROCESS_REPETITION
        ),
        repetition=repetition,
        browser_engine=browser,
        execution_id=f"{phase.value.casefold()}-{qualifier_text}",
        evidence_reference=f"benchmark/{phase.value.casefold()}/{qualifier_text}.json",
        lineage=_lineage(phase),
        output=ValidatedOutput(
            output_id=f"{phase.value.casefold()}-output-v1",
            output_digest=_OUTPUT_DIGESTS[phase] if output_digest is None else output_digest,
            source_output_digest=_source_digest(phase),
            completeness=PerformanceCompleteness.FULL,
            sealed=True,
            numerical_precision_passed=True,
        ),
        observation=_observation(phase) if observation is None else observation,
        status=status,
        execution=execution,
        retained=retained,
    )


def _measurements() -> tuple[PerformanceMeasurement, ...]:
    return (
        *(
            _measurement(phase, repetition)
            for phase in REPEATED_PROCESS_PHASES
            for repetition in range(1, MEASURED_COLD_REPETITIONS + 1)
        ),
        *(_measurement(phase, engine) for phase in BROWSER_PHASES for engine in BrowserEngine),
    )


def _warmup() -> FunctionalWarmupEvidence:
    return FunctionalWarmupEvidence(
        execution_id="functional-warmup-1",
        phase_output_digests=tuple(
            (phase, _OUTPUT_DIGESTS[phase]) for phase in REPEATED_PROCESS_PHASES
        ),
        status=EvidenceStatus.PASSED,
        execution=PerformanceExecution.EXECUTED,
        retained=True,
    )


def _preflight(**changes: object) -> QuotaPreflightEvidence:
    values: dict[str, object] = {
        "position_count": 100,
        "required_openfigi_calls": 20,
        "required_tiingo_calls": 201,
        "available_openfigi_calls": 19,
        "available_tiingo_calls": 201,
        "predicted_completion_seconds": math.nextafter(900.0, math.inf),
        "disposition": QuotaPreflightDisposition.REJECTED_BEFORE_ACQUISITION,
        "failure_code": "PROVIDER_QUOTA_INSUFFICIENT",
        "partial_acquisition_count": 0,
        "network_attempt_count": 0,
        "duration_seconds": 0.001,
        "execution": PerformanceExecution.EXECUTED,
        "retained": True,
        "evidence_reference": "benchmark/quota/impossible-allowance.json",
    }
    values.update(changes)
    return QuotaPreflightEvidence(**values)


def _campaign(
    *,
    measurements: tuple[PerformanceMeasurement, ...] | None = None,
    warmup: FunctionalWarmupEvidence | None = None,
    preflight: QuotaPreflightEvidence | None = None,
) -> PerformanceCampaign:
    rows = _measurements() if measurements is None else measurements
    daily = {row.repetition: row for row in rows if row.phase is PerformancePhase.DAILY_RISK}
    reports = {
        row.repetition: row for row in rows if row.phase is PerformancePhase.JOINED_REPORT_RENDER
    }
    pairs = tuple(
        WorkflowPair(
            repetition=index,
            calculation_measurement_id=daily[index].measurement_id,
            report_measurement_id=reports[index].measurement_id,
            combined_duration_seconds=(
                daily[index].observation.duration_seconds
                + reports[index].observation.duration_seconds
            ),
        )
        for index in range(1, MEASURED_COLD_REPETITIONS + 1)
    )
    return PerformanceCampaign(
        warmup=_warmup() if warmup is None else warmup,
        quota_preflight=_preflight() if preflight is None else preflight,
        measurements=rows,
        workflow_pairs=pairs,
    )


def _replace_measurement(
    original: PerformanceMeasurement,
    *,
    observation: ResourceObservation | None = None,
    output_digest: str | None = None,
    status: EvidenceStatus | None = None,
    execution: PerformanceExecution | None = None,
    retained: bool | None = None,
) -> PerformanceMeasurement:
    return _measurement(
        original.phase,
        original.browser_engine if original.browser_engine is not None else original.repetition,
        observation=original.observation if observation is None else observation,
        output_digest=original.output.output_digest if output_digest is None else output_digest,
        status=original.status if status is None else status,
        execution=original.execution if execution is None else execution,
        retained=original.retained if retained is None else retained,
    )


def _decoded_campaign(content: bytes) -> dict[str, object]:
    return cast(dict[str, object], json.loads(content))


def _replace_nested(
    payload: object,
    path: tuple[str | int, ...],
    replacement: object,
) -> None:
    current = payload
    for part in path[:-1]:
        if isinstance(part, str):
            current = cast(dict[str, object], current)[part]
        else:
            current = cast(list[object], current)[part]
    final = path[-1]
    if isinstance(final, str):
        cast(dict[str, object], current)[final] = replacement
    else:
        cast(list[object], current)[final] = replacement


def _rebind_campaign(payload: dict[str, object]) -> bytes:
    identity = dict(payload)
    identity.pop("campaign_id")
    payload["campaign_id"] = canonical_sha256_id(identity)
    return canonical_json_bytes(payload)


def test_exact_budget_constants_and_complete_campaign_are_canonical(
    verified_containment_policy: None,
) -> None:
    assert RETAIL_PERFORMANCE_BUDGET_V1 == "RETAIL_PERFORMANCE_BUDGET_V1"
    assert RETAIL_PERFORMANCE_CAMPAIGN_V1 == "RETAIL_PERFORMANCE_CAMPAIGN_V1"
    assert RSS_SAMPLE_INTERVAL_SECONDS == 0.025
    assert PRESSURE_SAMPLE_INTERVAL_SECONDS == 1.0
    assert set(PHASE_BUDGETS) == set(PerformancePhase)
    assert tuple((budget.wall_seconds, budget.rss_bytes) for budget in PHASE_BUDGETS.values()) == (
        (30.0, 2 * 1024**3),
        (300.0, 4 * 1024**3),
        (2.0, 512 * 1024**2),
        (2.0, None),
        (0.1, None),
        (60.0, 1024**3),
    )

    campaign = _campaign()
    reordered = PerformanceCampaign(
        warmup=campaign.warmup,
        quota_preflight=campaign.quota_preflight,
        measurements=tuple(reversed(campaign.measurements)),
        workflow_pairs=tuple(reversed(campaign.workflow_pairs)),
    )
    assert len(campaign.measurements) == 18
    assert campaign.campaign_id == reordered.campaign_id
    assert campaign.canonical_bytes() == reordered.canonical_bytes()
    assert json.loads(campaign.canonical_bytes())["campaign_id"] == campaign.campaign_id


def test_strict_campaign_parser_reconstructs_every_retained_node(
    verified_containment_policy: None,
) -> None:
    campaign = _campaign()
    parsed = parse_performance_campaign(campaign.canonical_bytes())

    assert parsed == campaign
    assert parsed.canonical_bytes() == campaign.canonical_bytes()
    assert type(parsed.warmup) is FunctionalWarmupEvidence
    assert type(parsed.quota_preflight) is QuotaPreflightEvidence
    assert all(type(row) is PerformanceMeasurement for row in parsed.measurements)
    assert all(type(row.lineage) is PerformanceLineage for row in parsed.measurements)
    assert all(type(row.observation) is ResourceObservation for row in parsed.measurements)
    assert all(type(row.output) is ValidatedOutput for row in parsed.measurements)
    assert all(type(row) is WorkflowPair for row in parsed.workflow_pairs)


def test_strict_campaign_parser_rejects_wrong_type_malformed_duplicate_and_nonfinite_json(
    verified_containment_policy: None,
) -> None:
    content = _campaign().canonical_bytes()
    duplicate = content.replace(
        b'{"campaign_id":',
        b'{"campaign_id":"duplicate","campaign_id":',
        1,
    )
    nonfinite = content.replace(b'"duration_seconds":15.0', b'"duration_seconds":NaN', 1)
    assert duplicate != content
    assert nonfinite != content

    for invalid in (
        cast(bytes, content.decode("utf-8")),
        cast(bytes, bytearray(content)),
        b"\xff",
        b'{"campaign_id":',
        duplicate,
        nonfinite,
    ):
        with pytest.raises(PerformanceEvidenceError) as caught:
            parse_performance_campaign(invalid)
        assert caught.value.code == "PERFORMANCE_CAMPAIGN_JSON_INVALID"

    with pytest.raises(PerformanceEvidenceError) as caught:
        parse_performance_campaign(content + b"\n")
    assert caught.value.code == "PERFORMANCE_CAMPAIGN_NOT_CANONICAL"


def test_strict_campaign_parser_rejects_unknown_missing_and_summary_only_fields(
    verified_containment_policy: None,
) -> None:
    content = _campaign().canonical_bytes()

    root_extra = _decoded_campaign(content)
    root_extra["caller_passed"] = True

    output_extra = _decoded_campaign(content)
    _replace_nested(
        output_extra,
        ("measurements", 0, "output", "caller_verified"),
        True,
    )

    missing_process_field = _decoded_campaign(content)
    _replace_nested(
        missing_process_field,
        ("measurements", 0, "observation", "rss_samples", 0, "processes", 0),
        {"pid": 101, "rss_bytes": 1},
    )

    summary_only = _decoded_campaign(content)
    _replace_nested(
        summary_only,
        ("measurements", 0, "observation", "rss_samples", 0),
        {"aggregate_rss_bytes": 64 * 1024**2, "elapsed_monotonic_ns": 0},
    )

    for payload in (root_extra, output_extra, missing_process_field, summary_only):
        with pytest.raises(PerformanceEvidenceError) as caught:
            parse_performance_campaign(_rebind_campaign(payload))
        assert caught.value.code == "PERFORMANCE_CAMPAIGN_SCHEMA_INVALID"


@pytest.mark.parametrize(
    "path",
    (
        ("warmup", "warmup_id"),
        ("quota_preflight", "preflight_id"),
        ("measurements", 0, "measurement_id"),
        ("measurements", 0, "lineage", "lineage_id"),
        ("measurements", 0, "observation", "observation_id"),
        (
            "measurements",
            0,
            "observation",
            "process_containment_attestation",
            "attestation_id",
        ),
        ("workflow_pairs", 0, "pair_id"),
    ),
)
def test_strict_campaign_parser_rejects_every_tampered_nested_identity(
    verified_containment_policy: None,
    path: tuple[str | int, ...],
) -> None:
    payload = _decoded_campaign(_campaign().canonical_bytes())
    _replace_nested(payload, path, "sha256-" + "0" * 64)

    with pytest.raises(PerformanceEvidenceError) as caught:
        parse_performance_campaign(_rebind_campaign(payload))
    assert caught.value.code == "PERFORMANCE_CAMPAIGN_IDENTITY_MISMATCH"


@pytest.mark.parametrize(
    ("path", "replacement"),
    (
        (("measurements", 0, "observation", "peak_process_tree_rss_bytes"), 0),
        (("measurements", 0, "observation", "peak_swap_growth_bytes"), 1),
        (("measurements", 0, "observation", "rss_samples", 0, "aggregate_rss_bytes"), 0),
    ),
)
def test_strict_campaign_parser_rejects_tampered_computed_summaries(
    verified_containment_policy: None,
    path: tuple[str | int, ...],
    replacement: int,
) -> None:
    payload = _decoded_campaign(_campaign().canonical_bytes())
    _replace_nested(payload, path, replacement)

    with pytest.raises(PerformanceEvidenceError) as caught:
        parse_performance_campaign(_rebind_campaign(payload))
    assert caught.value.code == "PERFORMANCE_CAMPAIGN_IDENTITY_MISMATCH"


def test_strict_campaign_parser_rejects_tampered_root_identity(
    verified_containment_policy: None,
) -> None:
    payload = _decoded_campaign(_campaign().canonical_bytes())
    payload["campaign_id"] = "sha256-" + "0" * 64

    with pytest.raises(PerformanceEvidenceError) as caught:
        parse_performance_campaign(canonical_json_bytes(payload))
    assert caught.value.code == "PERFORMANCE_CAMPAIGN_IDENTITY_MISMATCH"


def test_campaign_parser_keeps_self_declared_containment_ineligible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with monkeypatch.context() as scoped:
        scoped.setattr(
            ProcessContainmentAttestation,
            "qualifies",
            property(lambda _: True),
        )
        content = _campaign().canonical_bytes()

    assert not _containment_attestation().qualifies
    with pytest.raises(PerformanceEvidenceError) as caught:
        parse_performance_campaign(content)
    assert caught.value.code == "PROCESS_CONTAINMENT_UNQUALIFIED"


@pytest.mark.parametrize("phase", tuple(PerformancePhase))
def test_every_wall_budget_accepts_boundary_and_rejects_positive_epsilon(
    phase: PerformancePhase,
) -> None:
    budget = PHASE_BUDGETS[phase]
    qualifier: int | BrowserEngine = BrowserEngine.CHROMIUM if phase in BROWSER_PHASES else 1
    at_boundary = _measurement(
        phase,
        qualifier,
        observation=_observation(phase, duration_seconds=budget.wall_seconds),
    )
    above = _measurement(
        phase,
        qualifier,
        observation=_observation(
            phase,
            duration_seconds=math.nextafter(budget.wall_seconds, math.inf),
        ),
    )
    assert "WALL_BUDGET_EXCEEDED" not in at_boundary.acceptance_failures()
    assert "WALL_BUDGET_EXCEEDED" in above.acceptance_failures()


@pytest.mark.parametrize(
    "phase",
    (
        PerformancePhase.ACQUISITION_RESPONSE_REPLAY,
        PerformancePhase.DAILY_RISK,
        PerformancePhase.DASHBOARD_PROJECTION_READ,
        PerformancePhase.JOINED_REPORT_RENDER,
    ),
)
def test_every_rss_budget_accepts_exact_byte_and_rejects_next_byte(
    phase: PerformancePhase,
) -> None:
    limit = PHASE_BUDGETS[phase].rss_bytes
    assert limit is not None
    exact = _measurement(phase, 1, observation=_observation(phase, rss_bytes=limit))
    above = _measurement(phase, 1, observation=_observation(phase, rss_bytes=limit + 1))
    assert "RSS_BUDGET_EXCEEDED" not in exact.acceptance_failures()
    assert "RSS_BUDGET_EXCEEDED" in above.acceptance_failures()


def test_quota_and_paired_workflow_have_exact_different_boundary_semantics() -> None:
    just_under = math.nextafter(QUOTA_COMPLETION_LIMIT_SECONDS, -math.inf)
    assert quota_completion_is_possible(just_under)
    assert not quota_completion_is_possible(QUOTA_COMPLETION_LIMIT_SECONDS)
    assert not quota_completion_is_possible(
        math.nextafter(QUOTA_COMPLETION_LIMIT_SECONDS, math.inf)
    )
    assert workflow_pair_within_budget(math.nextafter(PAIRED_WORKFLOW_LIMIT_SECONDS, -math.inf))
    assert workflow_pair_within_budget(PAIRED_WORKFLOW_LIMIT_SECONDS)
    assert not workflow_pair_within_budget(math.nextafter(PAIRED_WORKFLOW_LIMIT_SECONDS, math.inf))

    _preflight(
        available_openfigi_calls=20,
        predicted_completion_seconds=QUOTA_COMPLETION_LIMIT_SECONDS,
    ).validate()
    with pytest.raises(PerformanceEvidenceError, match="QUOTA_PREFLIGHT_NOT_FAIL_CLOSED"):
        _preflight(
            available_openfigi_calls=20,
            predicted_completion_seconds=just_under,
        ).validate()


def test_preflight_rejects_partial_work_network_or_wrong_required_calls() -> None:
    for changes in (
        {"partial_acquisition_count": 1},
        {"network_attempt_count": 1},
        {"required_openfigi_calls": 19},
        {"execution": PerformanceExecution.CONFIGURATION_ONLY},
        {"retained": False},
    ):
        with pytest.raises(PerformanceEvidenceError):
            _preflight(**changes).validate()


def test_process_tree_aggregation_is_unique_raw_and_tamper_evident() -> None:
    sample = ProcessTreeRssSample(
        elapsed_monotonic_ns=25_000_000,
        processes=(_resource(303, 300), _resource(101, 100), _resource(202, 200)),
    )
    assert tuple(row.pid for row in sample.processes) == (101, 202, 303)
    assert sample.aggregate_rss_bytes == 600
    with pytest.raises(PerformanceEvidenceError, match="RSS_PROCESS_DUPLICATE"):
        ProcessTreeRssSample(
            elapsed_monotonic_ns=0,
            processes=(_resource(101, 100), _resource(101, 100)),
        )
    object.__setattr__(sample, "aggregate_rss_bytes", 599)
    with pytest.raises(PerformanceEvidenceError, match="RSS_AGGREGATION_TAMPERED"):
        sample.validate()


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("duration_seconds", math.nan),
        ("duration_seconds", math.inf),
        ("duration_seconds", -1.0),
        ("cpu_seconds", -0.01),
        ("rss_sample_interval_seconds", 0.026),
        ("pressure_sample_interval_seconds", 1.001),
    ),
)
def test_observation_rejects_nonfinite_negative_and_interval_drift(
    field: str,
    value: float,
) -> None:
    valid = _observation(PerformancePhase.DAILY_RISK)
    arguments = {
        "duration_seconds": valid.duration_seconds,
        "cpu_seconds": valid.cpu_seconds,
        "rss_sample_interval_seconds": valid.rss_sample_interval_seconds,
        "pressure_sample_interval_seconds": valid.pressure_sample_interval_seconds,
        "rss_samples": valid.rss_samples,
        "pressure_samples": valid.pressure_samples,
        "exit_state": valid.exit_state,
        "exit_code": valid.exit_code,
        "out_of_memory": valid.out_of_memory,
        "escaped_worker_pids": valid.escaped_worker_pids,
        "process_containment": valid.process_containment,
        "process_containment_attestation": valid.process_containment_attestation,
        "network_observation": valid.network_observation,
        "network_attempt_count": valid.network_attempt_count,
        "coverage_observer_state": valid.coverage_observer_state,
    }
    arguments[field] = value
    with pytest.raises(PerformanceEvidenceError):
        ResourceObservation(**arguments)


def test_campaign_rejects_missing_duplicate_drift_config_only_and_unretained(
    verified_containment_policy: None,
) -> None:
    rows = list(_measurements())
    repeated_row = next(
        row
        for row in rows
        if row.phase is PerformancePhase.ACQUISITION_RESPONSE_REPLAY and row.repetition == 3
    )
    with pytest.raises(PerformanceEvidenceError, match="PERFORMANCE_REPETITION_INCOMPLETE"):
        _campaign(measurements=tuple(row for row in rows if row is not repeated_row))
    with pytest.raises(PerformanceEvidenceError, match="PERFORMANCE_MEASUREMENT_DUPLICATE"):
        _campaign(measurements=tuple((*rows, rows[0])))

    daily_second = next(
        row for row in rows if row.phase is PerformancePhase.DAILY_RISK and row.repetition == 2
    )
    index = rows.index(daily_second)
    rows[index] = _replace_measurement(daily_second, output_digest=SHA_F)
    with pytest.raises(PerformanceEvidenceError, match="PERFORMANCE_OUTPUT_DRIFT"):
        _campaign(measurements=tuple(rows))

    original = _measurements()[0]
    rejected = (
        (
            _replace_measurement(
                original,
                execution=PerformanceExecution.CONFIGURATION_ONLY,
            ),
            "MEASUREMENT_NOT_EXECUTED",
        ),
        (_replace_measurement(original, retained=False), "MEASUREMENT_NOT_RETAINED"),
        (
            _replace_measurement(original, status=EvidenceStatus.FAILED),
            "MEASUREMENT_STATUS_NOT_PASSED",
        ),
    )
    for replacement, expected in rejected:
        rows = list(_measurements())
        rows[0] = replacement
        with pytest.raises(PerformanceEvidenceError, match=expected):
            _campaign(measurements=tuple(rows))


def test_campaign_rejects_network_oom_escape_swap_pressure_and_unobservable_state(
    verified_containment_policy: None,
) -> None:
    adverse_observations = (
        _observation(
            PerformancePhase.DAILY_RISK,
            network_observation=NetworkObservation.OBSERVED,
            network_attempt_count=1,
        ),
        _observation(
            PerformancePhase.DAILY_RISK,
            exit_state=ProcessExitState.OUT_OF_MEMORY,
            out_of_memory=True,
        ),
        _observation(PerformancePhase.DAILY_RISK, escaped_worker_pids=(999,)),
        _observation(PerformancePhase.DAILY_RISK, swap_after=10_001),
        _observation(
            PerformancePhase.DAILY_RISK,
            pressure_state=PressureState.CRITICAL,
        ),
        _observation(
            PerformancePhase.DAILY_RISK,
            pressure_state=PressureState.UNOBSERVABLE,
            pressure_observable=False,
            swap_after=None,
        ),
    )
    for adverse in adverse_observations:
        rows = list(_measurements())
        target = next(
            row for row in rows if row.phase is PerformancePhase.DAILY_RISK and row.repetition == 1
        )
        rows[rows.index(target)] = _replace_measurement(target, observation=adverse)
        with pytest.raises(PerformanceEvidenceError):
            _campaign(measurements=tuple(rows))


def test_campaign_rejects_unqualified_process_containment(
    verified_containment_policy: None,
) -> None:
    observation = _observation(
        PerformancePhase.DAILY_RISK,
        process_containment=(ProcessContainmentQualification.POSIX_PROCESS_GROUP_UNQUALIFIED),
    )
    rows = list(_measurements())
    target = next(
        row for row in rows if row.phase is PerformancePhase.DAILY_RISK and row.repetition == 1
    )
    rows[rows.index(target)] = _replace_measurement(target, observation=observation)
    with pytest.raises(PerformanceEvidenceError, match="PROCESS_CONTAINMENT_UNQUALIFIED"):
        _campaign(measurements=tuple(rows))

    qualified = _observation(PerformancePhase.DAILY_RISK)
    object.__setattr__(
        qualified,
        "process_containment",
        ProcessContainmentQualification.POSIX_PROCESS_GROUP_UNQUALIFIED,
    )
    with pytest.raises(PerformanceEvidenceError, match="RESOURCE_OBSERVATION_TAMPERED"):
        qualified.validate()


def test_kernel_qualification_requires_complete_external_attestation() -> None:
    valid = _observation(PerformancePhase.DAILY_RISK)
    arguments = {
        "duration_seconds": valid.duration_seconds,
        "cpu_seconds": valid.cpu_seconds,
        "rss_sample_interval_seconds": valid.rss_sample_interval_seconds,
        "pressure_sample_interval_seconds": valid.pressure_sample_interval_seconds,
        "rss_samples": valid.rss_samples,
        "pressure_samples": valid.pressure_samples,
        "exit_state": valid.exit_state,
        "exit_code": valid.exit_code,
        "out_of_memory": valid.out_of_memory,
        "escaped_worker_pids": valid.escaped_worker_pids,
        "process_containment": (ProcessContainmentQualification.KERNEL_BOUNDARY_QUALIFIED),
        "process_containment_attestation": None,
        "network_observation": valid.network_observation,
        "network_attempt_count": valid.network_attempt_count,
        "coverage_observer_state": valid.coverage_observer_state,
    }
    with pytest.raises(
        PerformanceEvidenceError,
        match="PROCESS_CONTAINMENT_ATTESTATION_REQUIRED",
    ):
        ResourceObservation(**arguments)

    arguments["process_containment_attestation"] = _containment_attestation(
        terminal_processes_digest=SHA_E
    )
    incomplete = ResourceObservation(**arguments)
    assert "PROCESS_CONTAINMENT_UNQUALIFIED" in incomplete.acceptance_failures()

    attestation = _containment_attestation()
    object.__setattr__(attestation, "scope_id", "tampered-scope")
    arguments["process_containment_attestation"] = attestation
    with pytest.raises(
        PerformanceEvidenceError,
        match="PROCESS_CONTAINMENT_ATTESTATION_TAMPERED",
    ):
        ResourceObservation(**arguments)


def test_self_declared_external_attestation_cannot_fabricate_qualification() -> None:
    fabricated = _containment_attestation()
    assert fabricated.status is EvidenceStatus.PASSED
    assert fabricated.execution is PerformanceExecution.EXECUTED
    assert fabricated.retained
    assert fabricated.observed_processes_digest == fabricated.terminal_processes_digest
    assert not fabricated.qualifies
    with pytest.raises(AttributeError):
        object.__setattr__(fabricated, "_authority_verified", True)
    assert not hasattr(fabricated, "_authority_verified")

    valid = _observation(PerformancePhase.DAILY_RISK)
    fabricated_observation = ResourceObservation(
        duration_seconds=valid.duration_seconds,
        cpu_seconds=valid.cpu_seconds,
        rss_sample_interval_seconds=valid.rss_sample_interval_seconds,
        pressure_sample_interval_seconds=valid.pressure_sample_interval_seconds,
        rss_samples=valid.rss_samples,
        pressure_samples=valid.pressure_samples,
        exit_state=valid.exit_state,
        exit_code=valid.exit_code,
        out_of_memory=valid.out_of_memory,
        escaped_worker_pids=valid.escaped_worker_pids,
        process_containment=(ProcessContainmentQualification.KERNEL_BOUNDARY_QUALIFIED),
        process_containment_attestation=fabricated,
        network_observation=valid.network_observation,
        network_attempt_count=valid.network_attempt_count,
        coverage_observer_state=valid.coverage_observer_state,
    )
    assert "PROCESS_CONTAINMENT_UNQUALIFIED" in (fabricated_observation.acceptance_failures())

    rows = list(_measurements())
    target = next(
        row for row in rows if row.phase is PerformancePhase.DAILY_RISK and row.repetition == 1
    )
    rows[rows.index(target)] = _replace_measurement(
        target,
        observation=fabricated_observation,
    )
    with pytest.raises(PerformanceEvidenceError, match="PROCESS_CONTAINMENT_UNQUALIFIED"):
        _campaign(measurements=tuple(rows))


def test_campaign_requires_all_three_browser_engines_and_exact_workflow_pairing(
    verified_containment_policy: None,
) -> None:
    campaign = _campaign()
    for phase in BROWSER_PHASES:
        assert {row.browser_engine for row in campaign.measurements if row.phase is phase} == set(
            BrowserEngine
        )
    object.__setattr__(campaign.workflow_pairs[0], "combined_duration_seconds", 359.0)
    with pytest.raises(PerformanceEvidenceError, match="WORKFLOW_PAIR_TAMPERED"):
        campaign.validate()


def test_lineage_binds_exact_command_environment_and_rejects_sensitive_settings() -> None:
    lineage = _lineage(PerformancePhase.DAILY_RISK)
    assert lineage.canonical_payload()["command_arguments"] == [
        "equity-risk-release",
        "performance",
        "daily_risk",
    ]
    with pytest.raises(PerformanceEvidenceError, match="COMMAND_DIGEST_MISMATCH"):
        PerformanceLineage(
            code_source_id=lineage.code_source_id,
            code_source_digest=lineage.code_source_digest,
            dependency_lock_id=lineage.dependency_lock_id,
            dependency_lock_digest=lineage.dependency_lock_digest,
            configuration_id=lineage.configuration_id,
            configuration_digest=lineage.configuration_digest,
            fixture_id=lineage.fixture_id,
            fixture_digest=lineage.fixture_digest,
            numerical_profile_id=lineage.numerical_profile_id,
            numerical_profile_digest=lineage.numerical_profile_digest,
            command_id=lineage.command_id,
            command_digest=SHA_F,
            environment_id=lineage.environment_id,
            environment_digest=lineage.environment_digest,
            command_arguments=lineage.command_arguments,
            environment=lineage.environment,
        )
    with pytest.raises(PerformanceEvidenceError, match="ENVIRONMENT_SENSITIVE"):
        EnvironmentSetting("EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN", "must-not-enter-evidence")


class _Coverage:
    def __init__(self, *, fail_stop: bool = False, fail_start: bool = False) -> None:
        self.active = True
        self.fail_stop = fail_stop
        self.fail_start = fail_start
        self.events: list[str] = []

    def stop(self) -> None:
        self.events.append("stop")
        self.active = False
        if self.fail_stop:
            raise RuntimeError("stop failed")

    def start(self) -> None:
        self.events.append("start")
        self.active = True
        if self.fail_start:
            raise RuntimeError("start failed")


def _synthetic_process_sampler() -> tuple[ProcessResource, ...]:
    return (_resource(101, 1024), _resource(202, 2048))


def _synthetic_pressure_sampler(
    role: PressureSampleRole,
    elapsed_monotonic_ns: int,
) -> PressureSwapSample:
    return PressureSwapSample(
        elapsed_monotonic_ns=elapsed_monotonic_ns,
        role=role,
        pressure_state=PressureState.NORMAL,
        swap_used_bytes=4096,
        pressure_observable=True,
    )


def _validated_output(_: object) -> ValidatedOutput:
    return ValidatedOutput(
        output_id="callback-output-v1",
        output_digest=SHA_A,
        source_output_digest=None,
        completeness=PerformanceCompleteness.FULL,
        sealed=True,
        numerical_precision_passed=True,
    )


def test_callback_observer_pauses_only_timed_operation_and_resumes_before_validation() -> None:
    coverage = _Coverage()
    states: list[bool] = []

    def operation() -> str:
        states.append(coverage.active)
        return "result"

    def validator(result: str) -> ValidatedOutput:
        assert result == "result"
        states.append(coverage.active)
        return _validated_output(result)

    observed = observe_callback(
        operation,
        validator=validator,
        network_observation=NetworkObservation.DENIED,
        network_attempt_count=0,
        coverage_observer=coverage,
        process_sampler=_synthetic_process_sampler,
        pressure_sampler=_synthetic_pressure_sampler,
    )
    assert states == [False, True]
    assert coverage.events == ["stop", "start"]
    assert observed.observation.coverage_observer_state is CoverageObserverState.PAUSED_AND_RESUMED
    assert observed.observation.process_containment is (
        ProcessContainmentQualification.CALLBACK_DESCENDANTS_UNQUALIFIED
    )
    assert observed.observation.process_containment_attestation is None
    assert "PROCESS_CONTAINMENT_UNQUALIFIED" in observed.observation.acceptance_failures()
    assert observed.observation.rss_sample_interval_seconds == 0.025
    assert observed.observation.pressure_sample_interval_seconds == 1.0
    assert all(row.aggregate_rss_bytes == 3072 for row in observed.observation.rss_samples)


def test_local_execution_paths_cannot_select_kernel_qualification() -> None:
    callback_arguments: dict[str, object] = {
        "validator": _validated_output,
        "network_observation": NetworkObservation.DENIED,
        "network_attempt_count": 0,
        "process_sampler": _synthetic_process_sampler,
        "pressure_sampler": _synthetic_pressure_sampler,
        "process_containment": ProcessContainmentQualification.KERNEL_BOUNDARY_QUALIFIED,
    }
    with pytest.raises(TypeError, match="process_containment"):
        observe_callback(lambda: "not-run", **callback_arguments)  # type: ignore[arg-type]

    command = observe_command(
        (sys.executable, "-c", "print('locally-unqualified')"),
        validator=lambda completed: _validated_output(completed),
        environment={"PATH": os.environ["PATH"]},
        network_observation=NetworkObservation.DENIED,
        process_sampler=_synthetic_process_sampler,
        pressure_sampler=_synthetic_pressure_sampler,
        timeout_seconds=2.0,
    )
    assert command.observation.process_containment is (
        ProcessContainmentQualification.POSIX_PROCESS_GROUP_UNQUALIFIED
    )
    assert command.observation.process_containment_attestation is None
    assert "PROCESS_CONTAINMENT_UNQUALIFIED" in command.observation.acceptance_failures()


def test_callback_observer_disabled_path_and_every_failure_resumes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "equity_risk_engine.release.performance.current_coverage_observer",
        lambda: None,
    )
    disabled = observe_callback(
        lambda: "ok",
        validator=_validated_output,
        network_observation=NetworkObservation.DENIED,
        network_attempt_count=0,
        process_sampler=_synthetic_process_sampler,
        pressure_sampler=_synthetic_pressure_sampler,
    )
    assert disabled.observation.coverage_observer_state is CoverageObserverState.DISABLED

    def operation_failure() -> object:
        raise RuntimeError("operation failed")

    def validation_failure(_: object) -> ValidatedOutput:
        raise RuntimeError("validation failed")

    for operation, validator in (
        (operation_failure, _validated_output),
        (lambda: "ok", validation_failure),
    ):
        coverage = _Coverage()
        with pytest.raises(RuntimeError):
            observe_callback(
                operation,
                validator=validator,
                network_observation=NetworkObservation.DENIED,
                network_attempt_count=0,
                coverage_observer=coverage,
                process_sampler=_synthetic_process_sampler,
                pressure_sampler=_synthetic_pressure_sampler,
            )
        assert coverage.active
        assert coverage.events == ["stop", "start"]

    pause_failure = _Coverage(fail_stop=True)
    with pytest.raises(PerformanceEvidenceError, match="COVERAGE_OBSERVER_PAUSE_FAILED"):
        observe_callback(
            lambda: "not-run",
            validator=_validated_output,
            network_observation=NetworkObservation.DENIED,
            network_attempt_count=0,
            coverage_observer=pause_failure,
            process_sampler=_synthetic_process_sampler,
            pressure_sampler=_synthetic_pressure_sampler,
        )
    assert pause_failure.events == ["stop", "start"]
    assert pause_failure.active

    resume_failure = _Coverage(fail_start=True)
    with pytest.raises(PerformanceEvidenceError, match="COVERAGE_OBSERVER_RESUME_FAILED"):
        observe_callback(
            lambda: "done",
            validator=_validated_output,
            network_observation=NetworkObservation.DENIED,
            network_attempt_count=0,
            coverage_observer=resume_failure,
            process_sampler=_synthetic_process_sampler,
            pressure_sampler=_synthetic_pressure_sampler,
        )
    assert resume_failure.events == ["stop", "start"]


def test_lightweight_subprocess_uses_same_process_observer_without_network() -> None:
    def validate(completed: subprocess.CompletedProcess[bytes]) -> ValidatedOutput:
        assert completed.stdout == b"observer-child\n"
        return ValidatedOutput(
            output_id="subprocess-output-v1",
            output_digest=canonical_sha256_id({"stdout": completed.stdout.decode().strip()}),
            source_output_digest=None,
            completeness=PerformanceCompleteness.FULL,
            sealed=True,
            numerical_precision_passed=True,
        )

    observed = observe_command(
        (
            sys.executable,
            "-c",
            "import time; time.sleep(0.06); print('observer-child')",
        ),
        validator=validate,
        environment={"PATH": os.environ["PATH"]},
        network_observation=NetworkObservation.DENIED,
        process_sampler=_synthetic_process_sampler,
        pressure_sampler=_synthetic_pressure_sampler,
        timeout_seconds=2.0,
    )
    assert observed.result.returncode == 0
    assert observed.observation.process_containment is (
        ProcessContainmentQualification.POSIX_PROCESS_GROUP_UNQUALIFIED
    )
    assert "PROCESS_CONTAINMENT_UNQUALIFIED" in observed.observation.acceptance_failures()
    assert len(observed.observation.rss_samples) >= 2
    assert any(len(sample.processes) >= 2 for sample in observed.observation.rss_samples)


def _assert_process_group_gone(process_group_id: int) -> None:
    deadline = time.monotonic() + 2.0
    while True:
        try:
            os.killpg(process_group_id, 0)
        except ProcessLookupError:
            return
        except PermissionError:
            # A managed test sandbox can deny observation once the child is
            # reparented.  Keep polling only this exact owned process group; never
            # broaden the search or signal unrelated user processes.
            pass
        if time.monotonic() >= deadline:
            pytest.fail(f"owned process group {process_group_id} survived cleanup")
        time.sleep(0.01)


def _spawn_lingering_child_script(*, parent_sleeps: bool) -> str:
    final_statement = "time.sleep(30)" if parent_sleeps else "print('parent-complete')"
    child_sleep = 30 if parent_sleeps else 0.25
    return (
        "import os,subprocess,sys,time; from pathlib import Path; "
        f"child=subprocess.Popen([sys.executable,'-c','import time; time.sleep({child_sleep})'],"
        "stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL); "
        "Path(sys.argv[1]).write_text(f'{os.getpgrp()} {child.pid}',encoding='utf-8'); "
        f"{final_statement}"
    )


def _spawn_detached_double_fork_script() -> str:
    script = (
        "import os,sys,time; from pathlib import Path; "
        "first=os.fork(); "
        "\nif first == 0:\n"
        " os.setsid(); second=os.fork(); "
        "\n if second == 0:\n"
        "  devnull=os.open(os.devnull,os.O_RDWR); os.dup2(devnull,1); os.dup2(devnull,2); "
        "os.close(devnull); Path(sys.argv[1]).write_text(str(os.getpid()),encoding='utf-8'); "
        "time.sleep(0.25); Path(sys.argv[2]).write_text('done',encoding='utf-8'); os._exit(0)\n"
        " os._exit(0)\n"
        "os.waitpid(first,0); print('parent-complete')"
    )
    return f"exec({script!r})"


def test_setsid_double_fork_cannot_produce_release_eligible_command_evidence(
    tmp_path: Path,
) -> None:
    if not hasattr(os, "fork") or not hasattr(os, "setsid"):
        observed = observe_command(
            (sys.executable, "-c", "print('no-posix-escape-primitive')"),
            validator=lambda completed: _validated_output(completed),
            environment={"PATH": os.environ["PATH"]},
            network_observation=NetworkObservation.DENIED,
            process_sampler=_synthetic_process_sampler,
            pressure_sampler=_synthetic_pressure_sampler,
            timeout_seconds=2.0,
        )
        assert "PROCESS_CONTAINMENT_UNQUALIFIED" in observed.observation.acceptance_failures()
        pytest.skip("OS lacks fork/setsid; the command cell remains explicitly ineligible")

    marker = tmp_path / "detached-worker.pid"
    completed = tmp_path / "detached-worker.done"
    observed = observe_command(
        (
            sys.executable,
            "-c",
            _spawn_detached_double_fork_script(),
            str(marker),
            str(completed),
        ),
        validator=lambda process: _validated_output(process),
        environment={"PATH": os.environ["PATH"]},
        network_observation=NetworkObservation.DENIED,
        process_sampler=_synthetic_process_sampler,
        pressure_sampler=_synthetic_pressure_sampler,
        timeout_seconds=2.0,
    )
    assert observed.result.returncode == 0
    assert observed.observation.process_containment is (
        ProcessContainmentQualification.POSIX_PROCESS_GROUP_UNQUALIFIED
    )
    assert "PROCESS_CONTAINMENT_UNQUALIFIED" in observed.observation.acceptance_failures()
    deadline = time.monotonic() + 2.0
    while not completed.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert marker.exists()
    assert completed.read_text(encoding="utf-8") == "done"


def test_nonzero_command_failure_remains_fail_closed() -> None:
    with pytest.raises(PerformanceEvidenceError) as caught:
        observe_command(
            (sys.executable, "-c", "raise SystemExit(7)"),
            validator=lambda completed: _validated_output(completed),
            environment={"PATH": os.environ["PATH"]},
            network_observation=NetworkObservation.DENIED,
            process_sampler=_synthetic_process_sampler,
            pressure_sampler=_synthetic_pressure_sampler,
            timeout_seconds=2.0,
        )
    assert caught.value.code == "PERFORMANCE_COMMAND_EXIT_FAILED"


@pytest.mark.parametrize(
    ("parent_sleeps", "timeout_seconds", "expected_code"),
    (
        (True, 0.1, "PERFORMANCE_COMMAND_TIMEOUT"),
        (False, 2.0, "PERFORMANCE_COMMAND_ESCAPED_WORKER"),
    ),
)
def test_command_timeout_and_lingering_grandchild_clean_owned_group_and_fail_closed(
    tmp_path: Path,
    parent_sleeps: bool,
    timeout_seconds: float,
    expected_code: str,
) -> None:
    marker = tmp_path / f"{expected_code.casefold()}.txt"
    with pytest.raises(PerformanceEvidenceError) as caught:
        observe_command(
            (
                sys.executable,
                "-c",
                _spawn_lingering_child_script(parent_sleeps=parent_sleeps),
                str(marker),
            ),
            validator=lambda completed: _validated_output(completed),
            environment={"PATH": os.environ["PATH"]},
            network_observation=NetworkObservation.DENIED,
            process_sampler=_synthetic_process_sampler,
            pressure_sampler=_synthetic_pressure_sampler,
            timeout_seconds=timeout_seconds,
        )
    accepted_codes = {expected_code}
    if not parent_sleeps:
        accepted_codes.update(
            {
                "PERFORMANCE_COMMAND_CONTAINMENT_UNQUALIFIED",
                "PERFORMANCE_COMMAND_GROUP_UNOBSERVABLE",
            }
        )
    assert caught.value.code in accepted_codes
    process_group_id, _grandchild_pid = (
        int(value) for value in marker.read_text(encoding="utf-8").split()
    )
    _assert_process_group_gone(process_group_id)


def test_nested_tamper_and_bad_output_gates_fail_closed(
    verified_containment_policy: None,
) -> None:
    campaign = _campaign()
    object.__setattr__(campaign.measurements[0].lineage, "configuration_id", "tampered")
    with pytest.raises(PerformanceEvidenceError, match="PERFORMANCE_LINEAGE_TAMPERED"):
        campaign.validate()

    for completeness, sealed, precision in (
        (PerformanceCompleteness.PARTIAL, True, True),
        (PerformanceCompleteness.FULL, False, True),
        (PerformanceCompleteness.FULL, True, False),
    ):
        output = ValidatedOutput(
            output_id="rejected-output-v1",
            output_digest=SHA_A,
            source_output_digest=None,
            completeness=completeness,
            sealed=sealed,
            numerical_precision_passed=precision,
        )
        measurement = _measurement(PerformancePhase.ACQUISITION_RESPONSE_REPLAY, 1)
        object.__setattr__(measurement, "output", output)
        assert measurement.acceptance_failures()
