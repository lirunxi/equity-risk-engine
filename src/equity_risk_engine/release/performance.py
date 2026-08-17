"""M7-005 process observation and exact retail-performance budget policy.

The module observes caller-supplied callbacks or commands and composes retained
measurements.  It deliberately contains no acquisition, financial, dashboard, browser,
or report implementation.
"""

from __future__ import annotations

import json
import math
import os
import re
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Final, Generic, Protocol, TypeVar, cast

import psutil  # type: ignore[import-untyped]

from equity_risk_engine.acquisition.providers.metadata import required_provider_calls
from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.release.contracts import EvidenceStatus
from equity_risk_engine.release.security import BrowserEngine

RETAIL_PERFORMANCE_BUDGET_V1: Final = "RETAIL_PERFORMANCE_BUDGET_V1"
RETAIL_PERFORMANCE_CAMPAIGN_V1: Final = "RETAIL_PERFORMANCE_CAMPAIGN_V1"
PROCESS_OBSERVER_V1: Final = "PROCESS_TREE_OBSERVER_V1"

RSS_SAMPLE_INTERVAL_SECONDS: Final = 0.025
PRESSURE_SAMPLE_INTERVAL_SECONDS: Final = 1.0
MEASURED_COLD_REPETITIONS: Final = 3
FUNCTIONAL_WARMUP_COUNT: Final = 1
REFERENCE_POSITION_COUNT: Final = 100
QUOTA_COMPLETION_LIMIT_SECONDS: Final = 15.0 * 60.0
PAIRED_WORKFLOW_LIMIT_SECONDS: Final = 360.0

_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,299}$", re.ASCII)
_SHA256_ID = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_ENVIRONMENT_NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,127}$", re.ASCII)
_SENSITIVE_ENVIRONMENT_FRAGMENT: Final = (
    "CREDENTIAL",
    "PASSWORD",
    "SECRET",
    "TOKEN",
)
_PROCESS_GROUP_TERMINATE_SECONDS: Final = 0.5
_PROCESS_GROUP_KILL_SECONDS: Final = 1.0
_PROCESS_GROUP_POLL_SECONDS: Final = 0.01


class PerformanceEvidenceError(ValueError):
    """Stable fail-closed performance evidence or observation failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: str, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> PerformanceEvidenceError:
    return PerformanceEvidenceError(code, field=field)


def _identifier(value: object, *, field: str) -> str:
    if type(value) is not str or _IDENTIFIER.fullmatch(value) is None:
        raise _error("PERFORMANCE_IDENTIFIER_INVALID", field)
    return value


def _digest(value: object, *, field: str) -> str:
    if type(value) is not str or _SHA256_ID.fullmatch(value) is None:
        raise _error("PERFORMANCE_DIGEST_INVALID", field)
    return value


def _finite_nonnegative(value: object, *, field: str) -> float:
    if type(value) not in {int, float}:
        raise _error("PERFORMANCE_NUMBER_INVALID", field)
    checked = float(cast(int | float, value))
    if not math.isfinite(checked) or checked < 0.0:
        raise _error("PERFORMANCE_NUMBER_INVALID", field)
    return checked


def _safe_reference(value: object, *, field: str) -> str:
    if type(value) is not str or not value or "\\" in value or "\x00" in value:
        raise _error("PERFORMANCE_REFERENCE_INVALID", field)
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or path.as_posix() != value
        or any(part in {"", ".", ".."} for part in path.parts)
        or path.parts[0] != "benchmark"
    ):
        raise _error("PERFORMANCE_REFERENCE_INVALID", field)
    return value


def _text(value: object, *, field: str, maximum_length: int = 1000) -> str:
    if (
        type(value) is not str
        or not value
        or len(value) > maximum_length
        or "\x00" in value
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
    ):
        raise _error("PERFORMANCE_TEXT_INVALID", field)
    return value


class PerformancePhase(StrEnum):
    """Closed M7-005 measured operation inventory."""

    ACQUISITION_RESPONSE_REPLAY = "ACQUISITION_RESPONSE_REPLAY"
    DAILY_RISK = "DAILY_RISK"
    DASHBOARD_PROJECTION_READ = "DASHBOARD_PROJECTION_READ"
    RECEIVED_OVERVIEW_RENDER = "RECEIVED_OVERVIEW_RENDER"
    ORDINARY_RISK_DRIVERS_ANCHOR = "ORDINARY_RISK_DRIVERS_ANCHOR"
    JOINED_REPORT_RENDER = "JOINED_REPORT_RENDER"


class MeasurementRole(StrEnum):
    """Why one operation was executed in the campaign."""

    COLD_PROCESS_REPETITION = "COLD_PROCESS_REPETITION"
    REFERENCE_BROWSER_ENGINE = "REFERENCE_BROWSER_ENGINE"


class PerformanceExecution(StrEnum):
    """Distinguish retained execution from configuration-only intent."""

    EXECUTED = "EXECUTED"
    CONFIGURATION_ONLY = "CONFIGURATION_ONLY"


class PerformanceCompleteness(StrEnum):
    """Only FULL outputs may satisfy the hard performance gate."""

    FULL = "FULL"
    PARTIAL = "PARTIAL"


class CoverageObserverState(StrEnum):
    """D148 state for the exact timed and RSS-sampled operation."""

    DISABLED = "DISABLED"
    PAUSED_AND_RESUMED = "PAUSED_AND_RESUMED"
    PAUSE_FAILED = "PAUSE_FAILED"
    RESUME_FAILED = "RESUME_FAILED"


class NetworkObservation(StrEnum):
    """Network state observed for one benchmark operation."""

    SYNTHETIC_REPLAY_ONLY = "SYNTHETIC_REPLAY_ONLY"
    DENIED = "DENIED"
    OBSERVED = "OBSERVED"


class ProcessExitState(StrEnum):
    """Closed process or callback termination vocabulary."""

    SUCCESS = "SUCCESS"
    FAILURE = "FAILURE"
    OUT_OF_MEMORY = "OUT_OF_MEMORY"


class ProcessContainmentQualification(StrEnum):
    """Whether worker escape is prevented by a qualified containment boundary.

    Descendant sampling and a POSIX process group are useful observation and cleanup
    controls, but neither prevents a child from calling ``setsid`` and double-forking.
    They therefore remain explicitly unqualified for release-eligible evidence.
    """

    KERNEL_BOUNDARY_QUALIFIED = "KERNEL_BOUNDARY_QUALIFIED"
    CALLBACK_DESCENDANTS_UNQUALIFIED = "CALLBACK_DESCENDANTS_UNQUALIFIED"
    POSIX_PROCESS_GROUP_UNQUALIFIED = "POSIX_PROCESS_GROUP_UNQUALIFIED"


class ProcessContainmentBackend(StrEnum):
    """Closed external kernel-containment backend inventory."""

    LINUX_CGROUP_V2_DELEGATED = "LINUX_CGROUP_V2_DELEGATED"


class PressureState(StrEnum):
    """Retained system memory-pressure state."""

    NORMAL = "NORMAL"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"
    UNOBSERVABLE = "UNOBSERVABLE"


class PressureSampleRole(StrEnum):
    """Position of a pressure/swap sample around an observed operation."""

    BEFORE_OPERATION = "BEFORE_OPERATION"
    DURING_OPERATION = "DURING_OPERATION"
    AFTER_VALIDATION = "AFTER_VALIDATION"


class QuotaPreflightDisposition(StrEnum):
    """Closed disposition for the required impossible-quota proof."""

    REJECTED_BEFORE_ACQUISITION = "REJECTED_BEFORE_ACQUISITION"
    ALLOWED = "ALLOWED"


@dataclass(frozen=True, slots=True)
class PhaseBudget:
    """One exact, multiplier-free RETAIL_PERFORMANCE_BUDGET_V1 limit."""

    wall_seconds: float
    rss_bytes: int | None


PHASE_BUDGETS: Final[Mapping[PerformancePhase, PhaseBudget]] = {
    PerformancePhase.ACQUISITION_RESPONSE_REPLAY: PhaseBudget(30.0, 2 * 1024**3),
    PerformancePhase.DAILY_RISK: PhaseBudget(300.0, 4 * 1024**3),
    PerformancePhase.DASHBOARD_PROJECTION_READ: PhaseBudget(2.0, 512 * 1024**2),
    PerformancePhase.RECEIVED_OVERVIEW_RENDER: PhaseBudget(2.0, None),
    PerformancePhase.ORDINARY_RISK_DRIVERS_ANCHOR: PhaseBudget(0.1, None),
    PerformancePhase.JOINED_REPORT_RENDER: PhaseBudget(60.0, 1024**3),
}

REPEATED_PROCESS_PHASES: Final = (
    PerformancePhase.ACQUISITION_RESPONSE_REPLAY,
    PerformancePhase.DAILY_RISK,
    PerformancePhase.DASHBOARD_PROJECTION_READ,
    PerformancePhase.JOINED_REPORT_RENDER,
)
BROWSER_PHASES: Final = (
    PerformancePhase.RECEIVED_OVERVIEW_RENDER,
    PerformancePhase.ORDINARY_RISK_DRIVERS_ANCHOR,
)


@dataclass(frozen=True, slots=True, init=False)
class EnvironmentSetting:
    """One exact non-sensitive environment setting retained with a command."""

    name: str
    value: str

    def __init__(self, name: object, value: object) -> None:
        if type(name) is not str or _ENVIRONMENT_NAME.fullmatch(name) is None:
            raise _error("PERFORMANCE_ENVIRONMENT_INVALID", "name")
        if any(fragment in name for fragment in _SENSITIVE_ENVIRONMENT_FRAGMENT):
            raise _error("PERFORMANCE_ENVIRONMENT_SENSITIVE", "name")
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "value", _text(value, field="environment.value"))

    def canonical_payload(self) -> dict[str, str]:
        return {"name": self.name, "value": self.value}


@dataclass(frozen=True, slots=True, init=False)
class PerformanceLineage:
    """Exact code/lock/config/fixture/profile/command/environment lineage."""

    code_source_id: str
    code_source_digest: str
    dependency_lock_id: str
    dependency_lock_digest: str
    configuration_id: str
    configuration_digest: str
    fixture_id: str
    fixture_digest: str
    numerical_profile_id: str
    numerical_profile_digest: str
    command_id: str
    command_digest: str
    environment_id: str
    environment_digest: str
    command_arguments: tuple[str, ...]
    environment: tuple[EnvironmentSetting, ...]
    lineage_id: str

    def __init__(
        self,
        *,
        code_source_id: object,
        code_source_digest: object,
        dependency_lock_id: object,
        dependency_lock_digest: object,
        configuration_id: object,
        configuration_digest: object,
        fixture_id: object,
        fixture_digest: object,
        numerical_profile_id: object,
        numerical_profile_digest: object,
        command_id: object,
        command_digest: object,
        environment_id: object,
        environment_digest: object,
        command_arguments: object,
        environment: object,
    ) -> None:
        for field, value in (
            ("code_source_id", code_source_id),
            ("dependency_lock_id", dependency_lock_id),
            ("configuration_id", configuration_id),
            ("fixture_id", fixture_id),
            ("numerical_profile_id", numerical_profile_id),
            ("command_id", command_id),
            ("environment_id", environment_id),
        ):
            object.__setattr__(self, field, _identifier(value, field=field))
        for field, value in (
            ("code_source_digest", code_source_digest),
            ("dependency_lock_digest", dependency_lock_digest),
            ("configuration_digest", configuration_digest),
            ("fixture_digest", fixture_digest),
            ("numerical_profile_digest", numerical_profile_digest),
            ("command_digest", command_digest),
            ("environment_digest", environment_digest),
        ):
            object.__setattr__(self, field, _digest(value, field=field))
        if type(command_arguments) not in {tuple, list}:
            raise _error("PERFORMANCE_COMMAND_INVALID", "command_arguments")
        checked_arguments = tuple(
            _text(value, field="command_arguments")
            for value in cast(Sequence[object], command_arguments)
        )
        if not checked_arguments:
            raise _error("PERFORMANCE_COMMAND_INVALID", "command_arguments")
        if type(environment) not in {tuple, list}:
            raise _error("PERFORMANCE_ENVIRONMENT_INVALID", "environment")
        checked_environment = tuple(cast(Sequence[object], environment))
        if any(type(value) is not EnvironmentSetting for value in checked_environment):
            raise _error("PERFORMANCE_ENVIRONMENT_INVALID", "environment")
        typed_environment = cast(tuple[EnvironmentSetting, ...], checked_environment)
        if tuple(row.name for row in typed_environment) != tuple(
            sorted({row.name for row in typed_environment})
        ):
            raise _error("PERFORMANCE_ENVIRONMENT_INVALID", "environment")
        object.__setattr__(self, "command_arguments", checked_arguments)
        object.__setattr__(self, "environment", typed_environment)
        if self.command_digest != canonical_sha256_id(list(checked_arguments)):
            raise _error("PERFORMANCE_COMMAND_DIGEST_MISMATCH", "command_digest")
        if self.environment_digest != canonical_sha256_id(
            [row.canonical_payload() for row in typed_environment]
        ):
            raise _error("PERFORMANCE_ENVIRONMENT_DIGEST_MISMATCH", "environment_digest")
        object.__setattr__(self, "lineage_id", canonical_sha256_id(self.identity_payload()))

    def identity_payload(self) -> dict[str, object]:
        return {
            "code_source_digest": self.code_source_digest,
            "code_source_id": self.code_source_id,
            "command_arguments": list(self.command_arguments),
            "command_digest": self.command_digest,
            "command_id": self.command_id,
            "configuration_digest": self.configuration_digest,
            "configuration_id": self.configuration_id,
            "dependency_lock_digest": self.dependency_lock_digest,
            "dependency_lock_id": self.dependency_lock_id,
            "environment": [row.canonical_payload() for row in self.environment],
            "environment_digest": self.environment_digest,
            "environment_id": self.environment_id,
            "fixture_digest": self.fixture_digest,
            "fixture_id": self.fixture_id,
            "numerical_profile_digest": self.numerical_profile_digest,
            "numerical_profile_id": self.numerical_profile_id,
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"lineage_id": self.lineage_id, **self.identity_payload()}

    def validate(self) -> None:
        if canonical_sha256_id(self.identity_payload()) != self.lineage_id:
            raise _error("PERFORMANCE_LINEAGE_TAMPERED", "lineage_id")


@dataclass(frozen=True, slots=True, init=False)
class ProcessContainmentAttestation:
    """Retained external proof for one exact kernel-containment scope.

    Local callback and POSIX process-group observers never create this object.  The
    authority, closed backend, scope, and complete observed/terminal identity-set
    digests make an imported qualification explicit and tamper evident.
    """

    authority_id: str
    authority_digest: str
    backend: ProcessContainmentBackend
    scope_id: str
    scope_digest: str
    observed_processes_digest: str
    terminal_processes_digest: str
    evidence_reference: str
    status: EvidenceStatus
    execution: PerformanceExecution
    retained: bool
    attestation_id: str

    def __init__(
        self,
        *,
        authority_id: object,
        authority_digest: object,
        backend: object,
        scope_id: object,
        scope_digest: object,
        observed_processes_digest: object,
        terminal_processes_digest: object,
        evidence_reference: object,
        status: object,
        execution: object,
        retained: object,
    ) -> None:
        object.__setattr__(
            self,
            "authority_id",
            _identifier(authority_id, field="containment.authority_id"),
        )
        object.__setattr__(
            self,
            "authority_digest",
            _digest(authority_digest, field="containment.authority_digest"),
        )
        if type(backend) is not ProcessContainmentBackend:
            raise _error("PROCESS_CONTAINMENT_ATTESTATION_INVALID", "containment.backend")
        object.__setattr__(self, "backend", backend)
        object.__setattr__(
            self,
            "scope_id",
            _identifier(scope_id, field="containment.scope_id"),
        )
        for field, value in (
            ("scope_digest", scope_digest),
            ("observed_processes_digest", observed_processes_digest),
            ("terminal_processes_digest", terminal_processes_digest),
        ):
            object.__setattr__(self, field, _digest(value, field=f"containment.{field}"))
        object.__setattr__(
            self,
            "evidence_reference",
            _safe_reference(evidence_reference, field="containment.evidence_reference"),
        )
        if type(status) is not EvidenceStatus or type(execution) is not PerformanceExecution:
            raise _error("PROCESS_CONTAINMENT_ATTESTATION_INVALID", "containment.state")
        if type(retained) is not bool:
            raise _error("PROCESS_CONTAINMENT_ATTESTATION_INVALID", "containment.retained")
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "execution", execution)
        object.__setattr__(self, "retained", retained)
        object.__setattr__(
            self,
            "attestation_id",
            canonical_sha256_id(self.identity_payload()),
        )

    @property
    def qualifies(self) -> bool:
        """Remain fail-closed until a concrete authenticated verifier exists."""

        return False

    def identity_payload(self) -> dict[str, object]:
        return {
            "authority_digest": self.authority_digest,
            "authority_id": self.authority_id,
            "backend": self.backend.value,
            "evidence_reference": self.evidence_reference,
            "execution": self.execution.value,
            "observed_processes_digest": self.observed_processes_digest,
            "retained": self.retained,
            "scope_digest": self.scope_digest,
            "scope_id": self.scope_id,
            "status": self.status.value,
            "terminal_processes_digest": self.terminal_processes_digest,
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"attestation_id": self.attestation_id, **self.identity_payload()}

    def validate(self) -> None:
        if canonical_sha256_id(self.identity_payload()) != self.attestation_id:
            raise _error("PROCESS_CONTAINMENT_ATTESTATION_TAMPERED", "containment")


@dataclass(frozen=True, slots=True, init=False)
class ProcessResource:
    """Raw resource values for one unique live process."""

    pid: int
    create_time_ns: int
    rss_bytes: int
    user_cpu_seconds: float
    system_cpu_seconds: float

    def __init__(
        self,
        *,
        pid: object,
        create_time_ns: object,
        rss_bytes: object,
        user_cpu_seconds: object,
        system_cpu_seconds: object,
    ) -> None:
        for field, value, minimum in (
            ("pid", pid, 1),
            ("create_time_ns", create_time_ns, 0),
            ("rss_bytes", rss_bytes, 0),
        ):
            if type(value) is not int or value < minimum:
                raise _error("PROCESS_RESOURCE_INVALID", field)
            object.__setattr__(self, field, value)
        object.__setattr__(
            self,
            "user_cpu_seconds",
            _finite_nonnegative(user_cpu_seconds, field="user_cpu_seconds"),
        )
        object.__setattr__(
            self,
            "system_cpu_seconds",
            _finite_nonnegative(system_cpu_seconds, field="system_cpu_seconds"),
        )

    @property
    def process_identity(self) -> tuple[int, int]:
        return self.pid, self.create_time_ns

    def canonical_payload(self) -> dict[str, object]:
        return {
            "create_time_ns": self.create_time_ns,
            "pid": self.pid,
            "rss_bytes": self.rss_bytes,
            "system_cpu_seconds": self.system_cpu_seconds,
            "user_cpu_seconds": self.user_cpu_seconds,
        }


@dataclass(frozen=True, slots=True, init=False)
class ProcessTreeRssSample:
    """One exact aggregate over unique raw process-tree rows."""

    elapsed_monotonic_ns: int
    processes: tuple[ProcessResource, ...]
    aggregate_rss_bytes: int

    def __init__(self, *, elapsed_monotonic_ns: object, processes: object) -> None:
        if type(elapsed_monotonic_ns) is not int or elapsed_monotonic_ns < 0:
            raise _error("RSS_SAMPLE_INVALID", "elapsed_monotonic_ns")
        if type(processes) not in {tuple, list}:
            raise _error("RSS_SAMPLE_INVALID", "processes")
        checked = tuple(cast(Sequence[object], processes))
        if not checked or any(type(value) is not ProcessResource for value in checked):
            raise _error("RSS_SAMPLE_INVALID", "processes")
        typed = tuple(sorted(cast(tuple[ProcessResource, ...], checked), key=lambda row: row.pid))
        identities = tuple(row.process_identity for row in typed)
        if len(identities) != len(set(identities)) or len({row.pid for row in typed}) != len(typed):
            raise _error("RSS_PROCESS_DUPLICATE", "processes")
        object.__setattr__(self, "elapsed_monotonic_ns", elapsed_monotonic_ns)
        object.__setattr__(self, "processes", typed)
        object.__setattr__(self, "aggregate_rss_bytes", sum(row.rss_bytes for row in typed))

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {
            "aggregate_rss_bytes": self.aggregate_rss_bytes,
            "elapsed_monotonic_ns": self.elapsed_monotonic_ns,
            "processes": [row.canonical_payload() for row in self.processes],
        }

    def validate(self) -> None:
        identities = tuple(row.process_identity for row in self.processes)
        if (
            len(identities) != len(set(identities))
            or len({row.pid for row in self.processes}) != len(self.processes)
            or self.aggregate_rss_bytes != sum(row.rss_bytes for row in self.processes)
        ):
            raise _error("RSS_AGGREGATION_TAMPERED", "aggregate_rss_bytes")


@dataclass(frozen=True, slots=True, init=False)
class PressureSwapSample:
    """One retained pressure and swap sample."""

    elapsed_monotonic_ns: int
    role: PressureSampleRole
    pressure_state: PressureState
    swap_used_bytes: int | None
    pressure_observable: bool

    def __init__(
        self,
        *,
        elapsed_monotonic_ns: object,
        role: object,
        pressure_state: object,
        swap_used_bytes: object,
        pressure_observable: object,
    ) -> None:
        if type(elapsed_monotonic_ns) is not int or elapsed_monotonic_ns < 0:
            raise _error("PRESSURE_SAMPLE_INVALID", "elapsed_monotonic_ns")
        if type(role) is not PressureSampleRole:
            raise _error("PRESSURE_SAMPLE_INVALID", "role")
        if type(pressure_state) is not PressureState:
            raise _error("PRESSURE_SAMPLE_INVALID", "pressure_state")
        if swap_used_bytes is not None and (
            type(swap_used_bytes) is not int or swap_used_bytes < 0
        ):
            raise _error("PRESSURE_SAMPLE_INVALID", "swap_used_bytes")
        if type(pressure_observable) is not bool:
            raise _error("PRESSURE_SAMPLE_INVALID", "pressure_observable")
        if pressure_observable and (
            swap_used_bytes is None or pressure_state is PressureState.UNOBSERVABLE
        ):
            raise _error("PRESSURE_SAMPLE_INVALID", "pressure_observable")
        if not pressure_observable and pressure_state is not PressureState.UNOBSERVABLE:
            raise _error("PRESSURE_SAMPLE_INVALID", "pressure_state")
        object.__setattr__(self, "elapsed_monotonic_ns", elapsed_monotonic_ns)
        object.__setattr__(self, "role", role)
        object.__setattr__(self, "pressure_state", pressure_state)
        object.__setattr__(self, "swap_used_bytes", swap_used_bytes)
        object.__setattr__(self, "pressure_observable", pressure_observable)

    def canonical_payload(self) -> dict[str, object]:
        return {
            "elapsed_monotonic_ns": self.elapsed_monotonic_ns,
            "pressure_observable": self.pressure_observable,
            "pressure_state": self.pressure_state.value,
            "role": self.role.value,
            "swap_used_bytes": self.swap_used_bytes,
        }


@dataclass(frozen=True, slots=True, init=False)
class ResourceObservation:
    """Raw resource evidence plus an explicit containment qualification.

    ``escaped_worker_pids`` records only workers still visible to the descendant
    sampler.  An empty tuple is not a proof of containment; eligibility additionally
    requires an externally qualified kernel boundary.
    """

    duration_seconds: float
    cpu_seconds: float
    rss_sample_interval_seconds: float
    pressure_sample_interval_seconds: float
    rss_samples: tuple[ProcessTreeRssSample, ...]
    pressure_samples: tuple[PressureSwapSample, ...]
    exit_state: ProcessExitState
    exit_code: int | None
    out_of_memory: bool
    escaped_worker_pids: tuple[int, ...]
    process_containment: ProcessContainmentQualification
    process_containment_attestation: ProcessContainmentAttestation | None
    network_observation: NetworkObservation
    network_attempt_count: int
    coverage_observer_state: CoverageObserverState
    observation_id: str

    def __init__(
        self,
        *,
        duration_seconds: object,
        cpu_seconds: object,
        rss_sample_interval_seconds: object,
        pressure_sample_interval_seconds: object,
        rss_samples: object,
        pressure_samples: object,
        exit_state: object,
        exit_code: object,
        out_of_memory: object,
        escaped_worker_pids: object,
        process_containment: object,
        process_containment_attestation: object,
        network_observation: object,
        network_attempt_count: object,
        coverage_observer_state: object,
    ) -> None:
        object.__setattr__(
            self,
            "duration_seconds",
            _finite_nonnegative(duration_seconds, field="duration_seconds"),
        )
        object.__setattr__(
            self,
            "cpu_seconds",
            _finite_nonnegative(cpu_seconds, field="cpu_seconds"),
        )
        object.__setattr__(
            self,
            "rss_sample_interval_seconds",
            _finite_nonnegative(
                rss_sample_interval_seconds,
                field="rss_sample_interval_seconds",
            ),
        )
        object.__setattr__(
            self,
            "pressure_sample_interval_seconds",
            _finite_nonnegative(
                pressure_sample_interval_seconds,
                field="pressure_sample_interval_seconds",
            ),
        )
        if type(rss_samples) not in {tuple, list} or type(pressure_samples) not in {tuple, list}:
            raise _error("RESOURCE_OBSERVATION_INVALID", "samples")
        raw_rss = tuple(cast(Sequence[object], rss_samples))
        raw_pressure = tuple(cast(Sequence[object], pressure_samples))
        if len(raw_rss) < 2 or any(type(row) is not ProcessTreeRssSample for row in raw_rss):
            raise _error("RESOURCE_OBSERVATION_INVALID", "rss_samples")
        if len(raw_pressure) < 2 or any(
            type(row) is not PressureSwapSample for row in raw_pressure
        ):
            raise _error("RESOURCE_OBSERVATION_INVALID", "pressure_samples")
        if type(exit_state) is not ProcessExitState:
            raise _error("RESOURCE_OBSERVATION_INVALID", "exit_state")
        if exit_code is not None and type(exit_code) is not int:
            raise _error("RESOURCE_OBSERVATION_INVALID", "exit_code")
        if type(out_of_memory) is not bool:
            raise _error("RESOURCE_OBSERVATION_INVALID", "out_of_memory")
        if type(escaped_worker_pids) not in {tuple, list}:
            raise _error("RESOURCE_OBSERVATION_INVALID", "escaped_worker_pids")
        checked_escaped = tuple(cast(Sequence[object], escaped_worker_pids))
        if any(type(pid) is not int or pid <= 0 for pid in checked_escaped):
            raise _error("RESOURCE_OBSERVATION_INVALID", "escaped_worker_pids")
        typed_escaped = cast(tuple[int, ...], checked_escaped)
        if typed_escaped != tuple(sorted(set(typed_escaped))):
            raise _error("RESOURCE_OBSERVATION_INVALID", "escaped_worker_pids")
        if type(process_containment) is not ProcessContainmentQualification:
            raise _error("RESOURCE_OBSERVATION_INVALID", "process_containment")
        if process_containment is ProcessContainmentQualification.KERNEL_BOUNDARY_QUALIFIED:
            if type(process_containment_attestation) is not ProcessContainmentAttestation:
                raise _error(
                    "PROCESS_CONTAINMENT_ATTESTATION_REQUIRED",
                    "process_containment_attestation",
                )
            typed_attestation = process_containment_attestation
            typed_attestation.validate()
        elif process_containment_attestation is not None:
            raise _error(
                "PROCESS_CONTAINMENT_ATTESTATION_FORBIDDEN",
                "process_containment_attestation",
            )
        else:
            typed_attestation = None
        if type(network_observation) is not NetworkObservation:
            raise _error("RESOURCE_OBSERVATION_INVALID", "network_observation")
        if type(network_attempt_count) is not int or network_attempt_count < 0:
            raise _error("RESOURCE_OBSERVATION_INVALID", "network_attempt_count")
        if type(coverage_observer_state) is not CoverageObserverState:
            raise _error("RESOURCE_OBSERVATION_INVALID", "coverage_observer_state")
        object.__setattr__(self, "rss_samples", cast(tuple[ProcessTreeRssSample, ...], raw_rss))
        object.__setattr__(
            self,
            "pressure_samples",
            cast(tuple[PressureSwapSample, ...], raw_pressure),
        )
        object.__setattr__(self, "exit_state", exit_state)
        object.__setattr__(self, "exit_code", exit_code)
        object.__setattr__(self, "out_of_memory", out_of_memory)
        object.__setattr__(self, "escaped_worker_pids", typed_escaped)
        object.__setattr__(self, "process_containment", process_containment)
        object.__setattr__(
            self,
            "process_containment_attestation",
            typed_attestation,
        )
        object.__setattr__(self, "network_observation", network_observation)
        object.__setattr__(self, "network_attempt_count", network_attempt_count)
        object.__setattr__(self, "coverage_observer_state", coverage_observer_state)
        self._validate_structure()
        object.__setattr__(self, "observation_id", canonical_sha256_id(self.identity_payload()))

    @property
    def peak_process_tree_rss_bytes(self) -> int:
        return max(row.aggregate_rss_bytes for row in self.rss_samples)

    @property
    def peak_swap_growth_bytes(self) -> int | None:
        if any(not row.pressure_observable for row in self.pressure_samples):
            return None
        values = tuple(cast(int, row.swap_used_bytes) for row in self.pressure_samples)
        return max(values) - values[0]

    def _validate_structure(self) -> None:
        if self.rss_sample_interval_seconds != RSS_SAMPLE_INTERVAL_SECONDS:
            raise _error("RSS_INTERVAL_INVALID", "rss_sample_interval_seconds")
        if self.pressure_sample_interval_seconds != PRESSURE_SAMPLE_INTERVAL_SECONDS:
            raise _error("PRESSURE_INTERVAL_INVALID", "pressure_sample_interval_seconds")
        for row in self.rss_samples:
            row.validate()
        rss_times = tuple(row.elapsed_monotonic_ns for row in self.rss_samples)
        pressure_times = tuple(row.elapsed_monotonic_ns for row in self.pressure_samples)
        if any(left >= right for left, right in zip(rss_times, rss_times[1:], strict=False)):
            raise _error("RSS_SAMPLE_ORDER_INVALID", "rss_samples")
        if any(
            left > right for left, right in zip(pressure_times, pressure_times[1:], strict=False)
        ):
            raise _error("PRESSURE_SAMPLE_ORDER_INVALID", "pressure_samples")
        if self.pressure_samples[0].role is not PressureSampleRole.BEFORE_OPERATION:
            raise _error("PRESSURE_SAMPLE_SEQUENCE_INVALID", "pressure_samples")
        if self.pressure_samples[-1].role is not PressureSampleRole.AFTER_VALIDATION:
            raise _error("PRESSURE_SAMPLE_SEQUENCE_INVALID", "pressure_samples")
        if any(
            row.role is not PressureSampleRole.DURING_OPERATION
            for row in self.pressure_samples[1:-1]
        ):
            raise _error("PRESSURE_SAMPLE_SEQUENCE_INVALID", "pressure_samples")
        duration_ns = int(round(self.duration_seconds * 1e9))
        if self.rss_samples[-1].elapsed_monotonic_ns > duration_ns + 1_000_000:
            raise _error("RSS_SAMPLE_DURATION_INVALID", "rss_samples")
        if self.out_of_memory != (self.exit_state is ProcessExitState.OUT_OF_MEMORY):
            raise _error("PROCESS_EXIT_STATE_INVALID", "out_of_memory")

    def acceptance_failures(self) -> tuple[str, ...]:
        failures: list[str] = []
        if self.exit_state is not ProcessExitState.SUCCESS or self.exit_code not in {None, 0}:
            failures.append("PROCESS_EXIT_NOT_SUCCESSFUL")
        if self.out_of_memory:
            failures.append("OUT_OF_MEMORY_TERMINATION")
        if self.escaped_worker_pids:
            failures.append("ESCAPED_WORKER")
        if (
            self.process_containment
            is not ProcessContainmentQualification.KERNEL_BOUNDARY_QUALIFIED
            or self.process_containment_attestation is None
            or not self.process_containment_attestation.qualifies
        ):
            failures.append("PROCESS_CONTAINMENT_UNQUALIFIED")
        if (
            self.network_attempt_count != 0
            or self.network_observation is NetworkObservation.OBSERVED
        ):
            failures.append("NETWORK_OBSERVED")
        if self.coverage_observer_state not in {
            CoverageObserverState.DISABLED,
            CoverageObserverState.PAUSED_AND_RESUMED,
        }:
            failures.append("COVERAGE_OBSERVER_INVALID")
        if any(not row.pressure_observable for row in self.pressure_samples):
            failures.append("PRESSURE_OR_SWAP_UNOBSERVABLE")
        if any(row.pressure_state is PressureState.CRITICAL for row in self.pressure_samples):
            failures.append("CRITICAL_MEMORY_PRESSURE")
        growth = self.peak_swap_growth_bytes
        if growth is None or growth > 0:
            failures.append("SWAP_GROWTH")
        return tuple(failures)

    def identity_payload(self) -> dict[str, object]:
        return {
            "coverage_observer_state": self.coverage_observer_state.value,
            "cpu_seconds": self.cpu_seconds,
            "duration_seconds": self.duration_seconds,
            "escaped_worker_pids": list(self.escaped_worker_pids),
            "exit_code": self.exit_code,
            "exit_state": self.exit_state.value,
            "network_attempt_count": self.network_attempt_count,
            "network_observation": self.network_observation.value,
            "out_of_memory": self.out_of_memory,
            "process_containment": self.process_containment.value,
            "process_containment_attestation": (
                None
                if self.process_containment_attestation is None
                else self.process_containment_attestation.canonical_payload()
            ),
            "peak_process_tree_rss_bytes": self.peak_process_tree_rss_bytes,
            "peak_swap_growth_bytes": self.peak_swap_growth_bytes,
            "pressure_sample_interval_seconds": self.pressure_sample_interval_seconds,
            "pressure_samples": [row.canonical_payload() for row in self.pressure_samples],
            "rss_sample_interval_seconds": self.rss_sample_interval_seconds,
            "rss_samples": [row.canonical_payload() for row in self.rss_samples],
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"observation_id": self.observation_id, **self.identity_payload()}

    def validate(self) -> None:
        self._validate_structure()
        if self.process_containment_attestation is not None:
            self.process_containment_attestation.validate()
        if canonical_sha256_id(self.identity_payload()) != self.observation_id:
            raise _error("RESOURCE_OBSERVATION_TAMPERED", "observation_id")


@dataclass(frozen=True, slots=True, init=False)
class ValidatedOutput:
    """Identity and retained correctness gates returned by an independent validator."""

    output_id: str
    output_digest: str
    source_output_digest: str | None
    completeness: PerformanceCompleteness
    sealed: bool
    numerical_precision_passed: bool

    def __init__(
        self,
        *,
        output_id: object,
        output_digest: object,
        source_output_digest: object,
        completeness: object,
        sealed: object,
        numerical_precision_passed: object,
    ) -> None:
        object.__setattr__(self, "output_id", _identifier(output_id, field="output_id"))
        object.__setattr__(self, "output_digest", _digest(output_digest, field="output_digest"))
        object.__setattr__(
            self,
            "source_output_digest",
            None
            if source_output_digest is None
            else _digest(source_output_digest, field="source_output_digest"),
        )
        if type(completeness) is not PerformanceCompleteness:
            raise _error("PERFORMANCE_OUTPUT_INVALID", "completeness")
        if type(sealed) is not bool or type(numerical_precision_passed) is not bool:
            raise _error("PERFORMANCE_OUTPUT_INVALID", "gates")
        object.__setattr__(self, "completeness", completeness)
        object.__setattr__(self, "sealed", sealed)
        object.__setattr__(self, "numerical_precision_passed", numerical_precision_passed)

    def canonical_payload(self) -> dict[str, object]:
        return {
            "completeness": self.completeness.value,
            "numerical_precision_passed": self.numerical_precision_passed,
            "output_digest": self.output_digest,
            "output_id": self.output_id,
            "sealed": self.sealed,
            "source_output_digest": self.source_output_digest,
        }


@dataclass(frozen=True, slots=True, init=False)
class PerformanceMeasurement:
    """One retained typed phase/role/status measurement."""

    phase: PerformancePhase
    role: MeasurementRole
    repetition: int
    browser_engine: BrowserEngine | None
    execution_id: str
    evidence_reference: str
    lineage: PerformanceLineage
    output: ValidatedOutput
    observation: ResourceObservation
    status: EvidenceStatus
    execution: PerformanceExecution
    retained: bool
    measurement_id: str

    def __init__(
        self,
        *,
        phase: object,
        role: object,
        repetition: object,
        browser_engine: object,
        execution_id: object,
        evidence_reference: object,
        lineage: object,
        output: object,
        observation: object,
        status: object,
        execution: object,
        retained: object,
    ) -> None:
        if type(phase) is not PerformancePhase or type(role) is not MeasurementRole:
            raise _error("PERFORMANCE_MEASUREMENT_INVALID", "phase_or_role")
        if type(repetition) is not int or repetition < 1:
            raise _error("PERFORMANCE_MEASUREMENT_INVALID", "repetition")
        if browser_engine is not None and type(browser_engine) is not BrowserEngine:
            raise _error("PERFORMANCE_MEASUREMENT_INVALID", "browser_engine")
        if type(lineage) is not PerformanceLineage:
            raise _error("PERFORMANCE_MEASUREMENT_INVALID", "lineage")
        if type(output) is not ValidatedOutput or type(observation) is not ResourceObservation:
            raise _error("PERFORMANCE_MEASUREMENT_INVALID", "evidence")
        if type(status) is not EvidenceStatus or type(execution) is not PerformanceExecution:
            raise _error("PERFORMANCE_MEASUREMENT_INVALID", "status_or_execution")
        if type(retained) is not bool:
            raise _error("PERFORMANCE_MEASUREMENT_INVALID", "retained")
        if phase in REPEATED_PROCESS_PHASES:
            if (
                role is not MeasurementRole.COLD_PROCESS_REPETITION
                or browser_engine is not None
                or repetition > MEASURED_COLD_REPETITIONS
            ):
                raise _error("PERFORMANCE_MEASUREMENT_ROLE_INVALID", "role")
        elif (
            phase not in BROWSER_PHASES
            or role is not MeasurementRole.REFERENCE_BROWSER_ENGINE
            or type(browser_engine) is not BrowserEngine
            or repetition != 1
        ):
            raise _error("PERFORMANCE_MEASUREMENT_ROLE_INVALID", "role")
        object.__setattr__(self, "phase", phase)
        object.__setattr__(self, "role", role)
        object.__setattr__(self, "repetition", repetition)
        object.__setattr__(self, "browser_engine", browser_engine)
        object.__setattr__(self, "execution_id", _identifier(execution_id, field="execution_id"))
        object.__setattr__(
            self,
            "evidence_reference",
            _safe_reference(evidence_reference, field="evidence_reference"),
        )
        object.__setattr__(self, "lineage", lineage)
        object.__setattr__(self, "output", output)
        object.__setattr__(self, "observation", observation)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "execution", execution)
        object.__setattr__(self, "retained", retained)
        object.__setattr__(self, "measurement_id", canonical_sha256_id(self.identity_payload()))

    @property
    def inventory_key(self) -> tuple[str, str]:
        qualifier = (
            str(self.repetition) if self.browser_engine is None else self.browser_engine.value
        )
        return self.phase.value, qualifier

    def acceptance_failures(self) -> tuple[str, ...]:
        failures = list(self.observation.acceptance_failures())
        budget = PHASE_BUDGETS[self.phase]
        if self.status is not EvidenceStatus.PASSED:
            failures.append("MEASUREMENT_STATUS_NOT_PASSED")
        if self.execution is not PerformanceExecution.EXECUTED:
            failures.append("MEASUREMENT_NOT_EXECUTED")
        if not self.retained:
            failures.append("MEASUREMENT_NOT_RETAINED")
        if self.output.completeness is not PerformanceCompleteness.FULL:
            failures.append("OUTPUT_NOT_FULL")
        if not self.output.sealed:
            failures.append("OUTPUT_NOT_SEALED")
        if not self.output.numerical_precision_passed:
            failures.append("NUMERICAL_PRECISION_FAILED")
        if self.observation.duration_seconds > budget.wall_seconds:
            failures.append("WALL_BUDGET_EXCEEDED")
        if (
            budget.rss_bytes is not None
            and self.observation.peak_process_tree_rss_bytes > budget.rss_bytes
        ):
            failures.append("RSS_BUDGET_EXCEEDED")
        expected_network = (
            NetworkObservation.SYNTHETIC_REPLAY_ONLY
            if self.phase is PerformancePhase.ACQUISITION_RESPONSE_REPLAY
            else NetworkObservation.DENIED
        )
        if self.observation.network_observation is not expected_network:
            failures.append("NETWORK_BOUNDARY_INVALID")
        return tuple(failures)

    def identity_payload(self) -> dict[str, object]:
        return {
            "browser_engine": None if self.browser_engine is None else self.browser_engine.value,
            "evidence_reference": self.evidence_reference,
            "execution": self.execution.value,
            "execution_id": self.execution_id,
            "lineage": self.lineage.canonical_payload(),
            "observation": self.observation.canonical_payload(),
            "output": self.output.canonical_payload(),
            "phase": self.phase.value,
            "repetition": self.repetition,
            "retained": self.retained,
            "role": self.role.value,
            "status": self.status.value,
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"measurement_id": self.measurement_id, **self.identity_payload()}

    def validate(self) -> None:
        self.lineage.validate()
        self.observation.validate()
        if canonical_sha256_id(self.identity_payload()) != self.measurement_id:
            raise _error("PERFORMANCE_MEASUREMENT_TAMPERED", "measurement_id")


@dataclass(frozen=True, slots=True, init=False)
class FunctionalWarmupEvidence:
    """Exactly one executed, unmeasured warm-up over all repeated process phases."""

    execution_id: str
    phase_output_digests: tuple[tuple[PerformancePhase, str], ...]
    status: EvidenceStatus
    execution: PerformanceExecution
    retained: bool
    measured: bool
    warmup_id: str

    def __init__(
        self,
        *,
        execution_id: object,
        phase_output_digests: object,
        status: object,
        execution: object,
        retained: object,
        measured: object = False,
    ) -> None:
        if type(phase_output_digests) not in {tuple, list}:
            raise _error("PERFORMANCE_WARMUP_INVALID", "phase_output_digests")
        raw = tuple(cast(Sequence[object], phase_output_digests))
        checked: list[tuple[PerformancePhase, str]] = []
        for row in raw:
            if type(row) not in {tuple, list} or len(cast(Sequence[object], row)) != 2:
                raise _error("PERFORMANCE_WARMUP_INVALID", "phase_output_digests")
            phase, digest = cast(Sequence[object], row)
            if type(phase) is not PerformancePhase or phase not in REPEATED_PROCESS_PHASES:
                raise _error("PERFORMANCE_WARMUP_INVALID", "phase_output_digests")
            checked.append((phase, _digest(digest, field="warmup.output_digest")))
        ordered = tuple(sorted(checked, key=lambda row: row[0].value))
        if tuple(row[0] for row in ordered) != tuple(
            sorted(REPEATED_PROCESS_PHASES, key=lambda phase: phase.value)
        ):
            raise _error("PERFORMANCE_WARMUP_INCOMPLETE", "phase_output_digests")
        if type(status) is not EvidenceStatus or type(execution) is not PerformanceExecution:
            raise _error("PERFORMANCE_WARMUP_INVALID", "status_or_execution")
        if type(retained) is not bool or type(measured) is not bool or measured:
            raise _error("PERFORMANCE_WARMUP_INVALID", "measured")
        object.__setattr__(self, "execution_id", _identifier(execution_id, field="execution_id"))
        object.__setattr__(self, "phase_output_digests", ordered)
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "execution", execution)
        object.__setattr__(self, "retained", retained)
        object.__setattr__(self, "measured", measured)
        object.__setattr__(self, "warmup_id", canonical_sha256_id(self.identity_payload()))

    def identity_payload(self) -> dict[str, object]:
        return {
            "execution": self.execution.value,
            "execution_id": self.execution_id,
            "measured": self.measured,
            "phase_output_digests": [
                {"output_digest": digest, "phase": phase.value}
                for phase, digest in self.phase_output_digests
            ],
            "retained": self.retained,
            "status": self.status.value,
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"warmup_id": self.warmup_id, **self.identity_payload()}

    def validate(self) -> None:
        if canonical_sha256_id(self.identity_payload()) != self.warmup_id:
            raise _error("PERFORMANCE_WARMUP_TAMPERED", "warmup_id")
        if (
            self.status is not EvidenceStatus.PASSED
            or self.execution is not PerformanceExecution.EXECUTED
            or not self.retained
            or self.measured
        ):
            raise _error("PERFORMANCE_WARMUP_NOT_ACCEPTABLE", "warmup")


def quota_completion_is_possible(predicted_completion_seconds: object) -> bool:
    """Return the exact strict-under-15-minute quota prediction boundary."""

    checked = _finite_nonnegative(
        predicted_completion_seconds,
        field="predicted_completion_seconds",
    )
    return checked < QUOTA_COMPLETION_LIMIT_SECONDS


def workflow_pair_within_budget(combined_duration_seconds: object) -> bool:
    """Return the exact inclusive 360-second calculation-plus-report boundary."""

    checked = _finite_nonnegative(
        combined_duration_seconds,
        field="combined_duration_seconds",
    )
    return checked <= PAIRED_WORKFLOW_LIMIT_SECONDS


@dataclass(frozen=True, slots=True, init=False)
class QuotaPreflightEvidence:
    """One impossible 100-position allowance rejected before any acquisition work."""

    position_count: int
    required_openfigi_calls: int
    required_tiingo_calls: int
    available_openfigi_calls: int
    available_tiingo_calls: int
    predicted_completion_seconds: float
    disposition: QuotaPreflightDisposition
    failure_code: str | None
    partial_acquisition_count: int
    network_attempt_count: int
    duration_seconds: float
    execution: PerformanceExecution
    retained: bool
    evidence_reference: str
    preflight_id: str

    def __init__(
        self,
        *,
        position_count: object,
        required_openfigi_calls: object,
        required_tiingo_calls: object,
        available_openfigi_calls: object,
        available_tiingo_calls: object,
        predicted_completion_seconds: object,
        disposition: object,
        failure_code: object,
        partial_acquisition_count: object,
        network_attempt_count: object,
        duration_seconds: object,
        execution: object,
        retained: object,
        evidence_reference: object,
    ) -> None:
        for field, value in (
            ("position_count", position_count),
            ("required_openfigi_calls", required_openfigi_calls),
            ("required_tiingo_calls", required_tiingo_calls),
            ("available_openfigi_calls", available_openfigi_calls),
            ("available_tiingo_calls", available_tiingo_calls),
            ("partial_acquisition_count", partial_acquisition_count),
            ("network_attempt_count", network_attempt_count),
        ):
            if type(value) is not int or value < 0:
                raise _error("QUOTA_PREFLIGHT_INVALID", field)
            object.__setattr__(self, field, value)
        if type(disposition) is not QuotaPreflightDisposition:
            raise _error("QUOTA_PREFLIGHT_INVALID", "disposition")
        if failure_code is not None:
            _identifier(failure_code, field="failure_code")
        if type(execution) is not PerformanceExecution or type(retained) is not bool:
            raise _error("QUOTA_PREFLIGHT_INVALID", "execution")
        object.__setattr__(
            self,
            "predicted_completion_seconds",
            _finite_nonnegative(
                predicted_completion_seconds,
                field="predicted_completion_seconds",
            ),
        )
        object.__setattr__(self, "disposition", disposition)
        object.__setattr__(self, "failure_code", failure_code)
        object.__setattr__(
            self,
            "duration_seconds",
            _finite_nonnegative(duration_seconds, field="duration_seconds"),
        )
        object.__setattr__(self, "execution", execution)
        object.__setattr__(self, "retained", retained)
        object.__setattr__(
            self,
            "evidence_reference",
            _safe_reference(evidence_reference, field="evidence_reference"),
        )
        object.__setattr__(self, "preflight_id", canonical_sha256_id(self.identity_payload()))

    @property
    def allowance_sufficient(self) -> bool:
        return (
            self.available_openfigi_calls >= self.required_openfigi_calls
            and self.available_tiingo_calls >= self.required_tiingo_calls
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "available_openfigi_calls": self.available_openfigi_calls,
            "available_tiingo_calls": self.available_tiingo_calls,
            "disposition": self.disposition.value,
            "duration_seconds": self.duration_seconds,
            "evidence_reference": self.evidence_reference,
            "execution": self.execution.value,
            "failure_code": self.failure_code,
            "network_attempt_count": self.network_attempt_count,
            "partial_acquisition_count": self.partial_acquisition_count,
            "position_count": self.position_count,
            "predicted_completion_seconds": self.predicted_completion_seconds,
            "required_openfigi_calls": self.required_openfigi_calls,
            "required_tiingo_calls": self.required_tiingo_calls,
            "retained": self.retained,
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"preflight_id": self.preflight_id, **self.identity_payload()}

    def validate(self) -> None:
        required = required_provider_calls(REFERENCE_POSITION_COUNT)
        impossible = not self.allowance_sufficient or not quota_completion_is_possible(
            self.predicted_completion_seconds
        )
        if (
            self.position_count != REFERENCE_POSITION_COUNT
            or self.required_openfigi_calls != required.openfigi_calls
            or self.required_tiingo_calls != required.tiingo_calls
        ):
            raise _error("QUOTA_PREFLIGHT_WORKLOAD_INVALID", "required_calls")
        if (
            not impossible
            or self.disposition is not QuotaPreflightDisposition.REJECTED_BEFORE_ACQUISITION
            or self.failure_code != "PROVIDER_QUOTA_INSUFFICIENT"
            or self.partial_acquisition_count != 0
            or self.network_attempt_count != 0
            or self.execution is not PerformanceExecution.EXECUTED
            or not self.retained
        ):
            raise _error("QUOTA_PREFLIGHT_NOT_FAIL_CLOSED", "preflight")
        if canonical_sha256_id(self.identity_payload()) != self.preflight_id:
            raise _error("QUOTA_PREFLIGHT_TAMPERED", "preflight_id")


@dataclass(frozen=True, slots=True, init=False)
class WorkflowPair:
    """One explicit DAILY_RISK plus joined-report 360-second pairing."""

    repetition: int
    calculation_measurement_id: str
    report_measurement_id: str
    combined_duration_seconds: float
    pair_id: str

    def __init__(
        self,
        *,
        repetition: object,
        calculation_measurement_id: object,
        report_measurement_id: object,
        combined_duration_seconds: object,
    ) -> None:
        if type(repetition) is not int or not 1 <= repetition <= MEASURED_COLD_REPETITIONS:
            raise _error("WORKFLOW_PAIR_INVALID", "repetition")
        object.__setattr__(self, "repetition", repetition)
        object.__setattr__(
            self,
            "calculation_measurement_id",
            _digest(calculation_measurement_id, field="calculation_measurement_id"),
        )
        object.__setattr__(
            self,
            "report_measurement_id",
            _digest(report_measurement_id, field="report_measurement_id"),
        )
        object.__setattr__(
            self,
            "combined_duration_seconds",
            _finite_nonnegative(combined_duration_seconds, field="combined_duration_seconds"),
        )
        object.__setattr__(self, "pair_id", canonical_sha256_id(self.identity_payload()))

    def identity_payload(self) -> dict[str, object]:
        return {
            "calculation_measurement_id": self.calculation_measurement_id,
            "combined_duration_seconds": self.combined_duration_seconds,
            "repetition": self.repetition,
            "report_measurement_id": self.report_measurement_id,
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"pair_id": self.pair_id, **self.identity_payload()}

    def validate(self) -> None:
        if canonical_sha256_id(self.identity_payload()) != self.pair_id:
            raise _error("WORKFLOW_PAIR_TAMPERED", "pair_id")


@dataclass(frozen=True, slots=True, init=False)
class PerformanceCampaign:
    """Complete exact M7-005 release-eligible performance campaign."""

    warmup: FunctionalWarmupEvidence
    quota_preflight: QuotaPreflightEvidence
    measurements: tuple[PerformanceMeasurement, ...]
    workflow_pairs: tuple[WorkflowPair, ...]
    campaign_id: str

    def __init__(
        self,
        *,
        warmup: object,
        quota_preflight: object,
        measurements: object,
        workflow_pairs: object,
    ) -> None:
        if type(warmup) is not FunctionalWarmupEvidence:
            raise _error("PERFORMANCE_CAMPAIGN_INVALID", "warmup")
        if type(quota_preflight) is not QuotaPreflightEvidence:
            raise _error("PERFORMANCE_CAMPAIGN_INVALID", "quota_preflight")
        if type(measurements) not in {tuple, list} or type(workflow_pairs) not in {tuple, list}:
            raise _error("PERFORMANCE_CAMPAIGN_INVALID", "inventory")
        raw_measurements = tuple(cast(Sequence[object], measurements))
        raw_pairs = tuple(cast(Sequence[object], workflow_pairs))
        if any(type(row) is not PerformanceMeasurement for row in raw_measurements):
            raise _error("PERFORMANCE_CAMPAIGN_INVALID", "measurements")
        if any(type(row) is not WorkflowPair for row in raw_pairs):
            raise _error("PERFORMANCE_CAMPAIGN_INVALID", "workflow_pairs")
        ordered_measurements = tuple(
            sorted(
                cast(tuple[PerformanceMeasurement, ...], raw_measurements),
                key=lambda row: row.inventory_key,
            )
        )
        ordered_pairs = tuple(
            sorted(
                cast(tuple[WorkflowPair, ...], raw_pairs),
                key=lambda row: row.repetition,
            )
        )
        object.__setattr__(self, "warmup", warmup)
        object.__setattr__(self, "quota_preflight", quota_preflight)
        object.__setattr__(self, "measurements", ordered_measurements)
        object.__setattr__(self, "workflow_pairs", ordered_pairs)
        self._validate_acceptance()
        object.__setattr__(self, "campaign_id", canonical_sha256_id(self.identity_payload()))

    def _phase_rows(self, phase: PerformancePhase) -> tuple[PerformanceMeasurement, ...]:
        return tuple(row for row in self.measurements if row.phase is phase)

    def _validate_acceptance(self) -> None:
        self.warmup.validate()
        self.quota_preflight.validate()
        keys = tuple(row.inventory_key for row in self.measurements)
        if len(keys) != len(set(keys)):
            raise _error("PERFORMANCE_MEASUREMENT_DUPLICATE", "measurements")
        if len({row.measurement_id for row in self.measurements}) != len(self.measurements):
            raise _error("PERFORMANCE_MEASUREMENT_DUPLICATE", "measurement_id")
        for row in self.measurements:
            row.validate()
            failures = row.acceptance_failures()
            if failures:
                raise _error(failures[0], "measurements")
        for phase in REPEATED_PROCESS_PHASES:
            rows = self._phase_rows(phase)
            if tuple(row.repetition for row in rows) != tuple(
                range(1, MEASURED_COLD_REPETITIONS + 1)
            ):
                raise _error("PERFORMANCE_REPETITION_INCOMPLETE", phase.value)
            if len({row.lineage.lineage_id for row in rows}) != 1:
                raise _error("PERFORMANCE_REPETITION_LINEAGE_DRIFT", phase.value)
            if len({(row.output.output_id, row.output.output_digest) for row in rows}) != 1:
                raise _error("PERFORMANCE_OUTPUT_DRIFT", phase.value)
            if len({row.execution_id for row in rows}) != len(rows):
                raise _error("PERFORMANCE_EXECUTION_NOT_DISTINCT", phase.value)
        for phase in BROWSER_PHASES:
            rows = self._phase_rows(phase)
            if {row.browser_engine for row in rows} != set(BrowserEngine):
                raise _error("PERFORMANCE_BROWSER_INCOMPLETE", phase.value)
        warmup_outputs = dict(self.warmup.phase_output_digests)
        for phase in REPEATED_PROCESS_PHASES:
            if warmup_outputs[phase] != self._phase_rows(phase)[0].output.output_digest:
                raise _error("PERFORMANCE_WARMUP_OUTPUT_DRIFT", phase.value)

        acquisition_digest = self._phase_rows(PerformancePhase.ACQUISITION_RESPONSE_REPLAY)[
            0
        ].output.output_digest
        daily_rows = self._phase_rows(PerformancePhase.DAILY_RISK)
        daily_digest = daily_rows[0].output.output_digest
        dashboard_rows = self._phase_rows(PerformancePhase.DASHBOARD_PROJECTION_READ)
        dashboard_digest = dashboard_rows[0].output.output_digest
        report_rows = self._phase_rows(PerformancePhase.JOINED_REPORT_RENDER)
        if any(row.output.source_output_digest != acquisition_digest for row in daily_rows):
            raise _error("PERFORMANCE_SOURCE_BINDING_INVALID", "acquisition")
        if any(
            row.output.source_output_digest != daily_digest for row in dashboard_rows + report_rows
        ):
            raise _error("PERFORMANCE_SOURCE_BINDING_INVALID", "daily_risk")
        for phase in BROWSER_PHASES:
            if any(
                row.output.source_output_digest != dashboard_digest
                for row in self._phase_rows(phase)
            ):
                raise _error("PERFORMANCE_SOURCE_BINDING_INVALID", phase.value)

        if tuple(row.repetition for row in self.workflow_pairs) != tuple(
            range(1, MEASURED_COLD_REPETITIONS + 1)
        ):
            raise _error("WORKFLOW_PAIR_INCOMPLETE", "workflow_pairs")
        by_id = {row.measurement_id: row for row in self.measurements}
        for pair in self.workflow_pairs:
            pair.validate()
            calculation = by_id.get(pair.calculation_measurement_id)
            report = by_id.get(pair.report_measurement_id)
            if (
                calculation is None
                or report is None
                or calculation.phase is not PerformancePhase.DAILY_RISK
                or report.phase is not PerformancePhase.JOINED_REPORT_RENDER
                or calculation.repetition != pair.repetition
                or report.repetition != pair.repetition
            ):
                raise _error("WORKFLOW_PAIR_REFERENCE_INVALID", "workflow_pairs")
            expected_duration = (
                calculation.observation.duration_seconds + report.observation.duration_seconds
            )
            if pair.combined_duration_seconds != expected_duration:
                raise _error("WORKFLOW_PAIR_DURATION_INVALID", "workflow_pairs")
            if not workflow_pair_within_budget(pair.combined_duration_seconds):
                raise _error("WORKFLOW_PAIR_BUDGET_EXCEEDED", "workflow_pairs")

    def identity_payload(self) -> dict[str, object]:
        return {
            "contract_id": RETAIL_PERFORMANCE_CAMPAIGN_V1,
            "measurement_policy_id": RETAIL_PERFORMANCE_BUDGET_V1,
            "measurements": [row.canonical_payload() for row in self.measurements],
            "observer_id": PROCESS_OBSERVER_V1,
            "quota_preflight": self.quota_preflight.canonical_payload(),
            "warmup": self.warmup.canonical_payload(),
            "workflow_pairs": [row.canonical_payload() for row in self.workflow_pairs],
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {"campaign_id": self.campaign_id, **self.identity_payload()}

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())

    def validate(self) -> None:
        self._validate_acceptance()
        if canonical_sha256_id(self.identity_payload()) != self.campaign_id:
            raise _error("PERFORMANCE_CAMPAIGN_TAMPERED", "campaign_id")

    def require_accepted(self) -> PerformanceCampaign:
        self.validate()
        return self


_EnumT = TypeVar("_EnumT", bound=StrEnum)

_CAMPAIGN_FIELDS: Final = {
    "campaign_id",
    "contract_id",
    "measurement_policy_id",
    "measurements",
    "observer_id",
    "quota_preflight",
    "warmup",
    "workflow_pairs",
}
_WARMUP_FIELDS: Final = {
    "execution",
    "execution_id",
    "measured",
    "phase_output_digests",
    "retained",
    "status",
    "warmup_id",
}
_PREFLIGHT_FIELDS: Final = {
    "available_openfigi_calls",
    "available_tiingo_calls",
    "disposition",
    "duration_seconds",
    "evidence_reference",
    "execution",
    "failure_code",
    "network_attempt_count",
    "partial_acquisition_count",
    "position_count",
    "predicted_completion_seconds",
    "preflight_id",
    "required_openfigi_calls",
    "required_tiingo_calls",
    "retained",
}
_MEASUREMENT_FIELDS: Final = {
    "browser_engine",
    "evidence_reference",
    "execution",
    "execution_id",
    "lineage",
    "measurement_id",
    "observation",
    "output",
    "phase",
    "repetition",
    "retained",
    "role",
    "status",
}
_LINEAGE_FIELDS: Final = {
    "code_source_digest",
    "code_source_id",
    "command_arguments",
    "command_digest",
    "command_id",
    "configuration_digest",
    "configuration_id",
    "dependency_lock_digest",
    "dependency_lock_id",
    "environment",
    "environment_digest",
    "environment_id",
    "fixture_digest",
    "fixture_id",
    "lineage_id",
    "numerical_profile_digest",
    "numerical_profile_id",
}
_OBSERVATION_FIELDS: Final = {
    "coverage_observer_state",
    "cpu_seconds",
    "duration_seconds",
    "escaped_worker_pids",
    "exit_code",
    "exit_state",
    "network_attempt_count",
    "network_observation",
    "observation_id",
    "out_of_memory",
    "peak_process_tree_rss_bytes",
    "peak_swap_growth_bytes",
    "pressure_sample_interval_seconds",
    "pressure_samples",
    "process_containment",
    "process_containment_attestation",
    "rss_sample_interval_seconds",
    "rss_samples",
}
_ATTESTATION_FIELDS: Final = {
    "attestation_id",
    "authority_digest",
    "authority_id",
    "backend",
    "evidence_reference",
    "execution",
    "observed_processes_digest",
    "retained",
    "scope_digest",
    "scope_id",
    "status",
    "terminal_processes_digest",
}
_OUTPUT_FIELDS: Final = {
    "completeness",
    "numerical_precision_passed",
    "output_digest",
    "output_id",
    "sealed",
    "source_output_digest",
}
_PAIR_FIELDS: Final = {
    "calculation_measurement_id",
    "combined_duration_seconds",
    "pair_id",
    "repetition",
    "report_measurement_id",
}


def _campaign_json(content: bytes) -> object:
    if type(content) is not bytes:
        raise _error("PERFORMANCE_CAMPAIGN_JSON_INVALID", "content")

    def pairs(rows: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in rows:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = value
        return result

    def constant(value: str) -> object:
        raise ValueError(value)

    try:
        decoded: object = json.loads(
            content,
            object_pairs_hook=pairs,
            parse_constant=constant,
        )
    except (UnicodeError, json.JSONDecodeError, ValueError):
        raise _error("PERFORMANCE_CAMPAIGN_JSON_INVALID", "content") from None
    return decoded


def _campaign_mapping(value: object, fields: set[str], *, field: str) -> dict[str, object]:
    if type(value) is not dict or set(cast(dict[object, object], value)) != fields:
        raise _error("PERFORMANCE_CAMPAIGN_SCHEMA_INVALID", field)
    if any(type(key) is not str for key in cast(dict[object, object], value)):
        raise _error("PERFORMANCE_CAMPAIGN_SCHEMA_INVALID", field)
    return cast(dict[str, object], value)


def _campaign_sequence(value: object, *, field: str) -> tuple[object, ...]:
    if type(value) is not list:
        raise _error("PERFORMANCE_CAMPAIGN_SCHEMA_INVALID", field)
    return tuple(cast(list[object], value))


def _campaign_enum(enum_type: type[_EnumT], value: object, *, field: str) -> _EnumT:
    if type(value) is not str:
        raise _error("PERFORMANCE_CAMPAIGN_SCHEMA_INVALID", field)
    try:
        return enum_type(value)
    except ValueError:
        raise _error("PERFORMANCE_CAMPAIGN_SCHEMA_INVALID", field) from None


def _require_campaign_payload(
    actual: Mapping[str, object], expected: Mapping[str, object], *, field: str
) -> None:
    if actual != expected:
        raise _error("PERFORMANCE_CAMPAIGN_IDENTITY_MISMATCH", field)


def _parse_environment_setting(value: object) -> EnvironmentSetting:
    row = _campaign_mapping(value, {"name", "value"}, field="environment")
    result = EnvironmentSetting(row["name"], row["value"])
    _require_campaign_payload(row, result.canonical_payload(), field="environment")
    return result


def _parse_performance_lineage(value: object) -> PerformanceLineage:
    row = _campaign_mapping(value, _LINEAGE_FIELDS, field="lineage")
    result = PerformanceLineage(
        code_source_id=row["code_source_id"],
        code_source_digest=row["code_source_digest"],
        dependency_lock_id=row["dependency_lock_id"],
        dependency_lock_digest=row["dependency_lock_digest"],
        configuration_id=row["configuration_id"],
        configuration_digest=row["configuration_digest"],
        fixture_id=row["fixture_id"],
        fixture_digest=row["fixture_digest"],
        numerical_profile_id=row["numerical_profile_id"],
        numerical_profile_digest=row["numerical_profile_digest"],
        command_id=row["command_id"],
        command_digest=row["command_digest"],
        environment_id=row["environment_id"],
        environment_digest=row["environment_digest"],
        command_arguments=_campaign_sequence(
            row["command_arguments"], field="lineage.command_arguments"
        ),
        environment=tuple(
            _parse_environment_setting(item)
            for item in _campaign_sequence(row["environment"], field="lineage.environment")
        ),
    )
    _require_campaign_payload(row, result.canonical_payload(), field="lineage")
    return result


def _parse_process_resource(value: object) -> ProcessResource:
    row = _campaign_mapping(
        value,
        {
            "create_time_ns",
            "pid",
            "rss_bytes",
            "system_cpu_seconds",
            "user_cpu_seconds",
        },
        field="process_resource",
    )
    result = ProcessResource(
        pid=row["pid"],
        create_time_ns=row["create_time_ns"],
        rss_bytes=row["rss_bytes"],
        user_cpu_seconds=row["user_cpu_seconds"],
        system_cpu_seconds=row["system_cpu_seconds"],
    )
    _require_campaign_payload(row, result.canonical_payload(), field="process_resource")
    return result


def _parse_rss_sample(value: object) -> ProcessTreeRssSample:
    row = _campaign_mapping(
        value,
        {"aggregate_rss_bytes", "elapsed_monotonic_ns", "processes"},
        field="rss_sample",
    )
    result = ProcessTreeRssSample(
        elapsed_monotonic_ns=row["elapsed_monotonic_ns"],
        processes=tuple(
            _parse_process_resource(item)
            for item in _campaign_sequence(row["processes"], field="rss_sample.processes")
        ),
    )
    _require_campaign_payload(row, result.canonical_payload(), field="rss_sample")
    return result


def _parse_pressure_sample(value: object) -> PressureSwapSample:
    row = _campaign_mapping(
        value,
        {
            "elapsed_monotonic_ns",
            "pressure_observable",
            "pressure_state",
            "role",
            "swap_used_bytes",
        },
        field="pressure_sample",
    )
    result = PressureSwapSample(
        elapsed_monotonic_ns=row["elapsed_monotonic_ns"],
        role=_campaign_enum(PressureSampleRole, row["role"], field="pressure_sample.role"),
        pressure_state=_campaign_enum(
            PressureState,
            row["pressure_state"],
            field="pressure_sample.pressure_state",
        ),
        swap_used_bytes=row["swap_used_bytes"],
        pressure_observable=row["pressure_observable"],
    )
    _require_campaign_payload(row, result.canonical_payload(), field="pressure_sample")
    return result


def _parse_containment_attestation(value: object) -> ProcessContainmentAttestation | None:
    if value is None:
        return None
    row = _campaign_mapping(value, _ATTESTATION_FIELDS, field="containment_attestation")
    result = ProcessContainmentAttestation(
        authority_id=row["authority_id"],
        authority_digest=row["authority_digest"],
        backend=_campaign_enum(
            ProcessContainmentBackend,
            row["backend"],
            field="containment_attestation.backend",
        ),
        scope_id=row["scope_id"],
        scope_digest=row["scope_digest"],
        observed_processes_digest=row["observed_processes_digest"],
        terminal_processes_digest=row["terminal_processes_digest"],
        evidence_reference=row["evidence_reference"],
        status=_campaign_enum(
            EvidenceStatus,
            row["status"],
            field="containment_attestation.status",
        ),
        execution=_campaign_enum(
            PerformanceExecution,
            row["execution"],
            field="containment_attestation.execution",
        ),
        retained=row["retained"],
    )
    _require_campaign_payload(row, result.canonical_payload(), field="containment_attestation")
    return result


def _parse_resource_observation(value: object) -> ResourceObservation:
    row = _campaign_mapping(value, _OBSERVATION_FIELDS, field="observation")
    result = ResourceObservation(
        duration_seconds=row["duration_seconds"],
        cpu_seconds=row["cpu_seconds"],
        rss_sample_interval_seconds=row["rss_sample_interval_seconds"],
        pressure_sample_interval_seconds=row["pressure_sample_interval_seconds"],
        rss_samples=tuple(
            _parse_rss_sample(item)
            for item in _campaign_sequence(row["rss_samples"], field="observation.rss_samples")
        ),
        pressure_samples=tuple(
            _parse_pressure_sample(item)
            for item in _campaign_sequence(
                row["pressure_samples"], field="observation.pressure_samples"
            )
        ),
        exit_state=_campaign_enum(
            ProcessExitState,
            row["exit_state"],
            field="observation.exit_state",
        ),
        exit_code=row["exit_code"],
        out_of_memory=row["out_of_memory"],
        escaped_worker_pids=_campaign_sequence(
            row["escaped_worker_pids"], field="observation.escaped_worker_pids"
        ),
        process_containment=_campaign_enum(
            ProcessContainmentQualification,
            row["process_containment"],
            field="observation.process_containment",
        ),
        process_containment_attestation=_parse_containment_attestation(
            row["process_containment_attestation"]
        ),
        network_observation=_campaign_enum(
            NetworkObservation,
            row["network_observation"],
            field="observation.network_observation",
        ),
        network_attempt_count=row["network_attempt_count"],
        coverage_observer_state=_campaign_enum(
            CoverageObserverState,
            row["coverage_observer_state"],
            field="observation.coverage_observer_state",
        ),
    )
    _require_campaign_payload(row, result.canonical_payload(), field="observation")
    return result


def _parse_validated_output(value: object) -> ValidatedOutput:
    row = _campaign_mapping(value, _OUTPUT_FIELDS, field="output")
    result = ValidatedOutput(
        output_id=row["output_id"],
        output_digest=row["output_digest"],
        source_output_digest=row["source_output_digest"],
        completeness=_campaign_enum(
            PerformanceCompleteness,
            row["completeness"],
            field="output.completeness",
        ),
        sealed=row["sealed"],
        numerical_precision_passed=row["numerical_precision_passed"],
    )
    _require_campaign_payload(row, result.canonical_payload(), field="output")
    return result


def _parse_performance_measurement(value: object) -> PerformanceMeasurement:
    row = _campaign_mapping(value, _MEASUREMENT_FIELDS, field="measurement")
    browser_value = row["browser_engine"]
    browser_engine = (
        None
        if browser_value is None
        else _campaign_enum(BrowserEngine, browser_value, field="measurement.browser_engine")
    )
    result = PerformanceMeasurement(
        phase=_campaign_enum(PerformancePhase, row["phase"], field="measurement.phase"),
        role=_campaign_enum(MeasurementRole, row["role"], field="measurement.role"),
        repetition=row["repetition"],
        browser_engine=browser_engine,
        execution_id=row["execution_id"],
        evidence_reference=row["evidence_reference"],
        lineage=_parse_performance_lineage(row["lineage"]),
        output=_parse_validated_output(row["output"]),
        observation=_parse_resource_observation(row["observation"]),
        status=_campaign_enum(EvidenceStatus, row["status"], field="measurement.status"),
        execution=_campaign_enum(
            PerformanceExecution,
            row["execution"],
            field="measurement.execution",
        ),
        retained=row["retained"],
    )
    _require_campaign_payload(row, result.canonical_payload(), field="measurement")
    return result


def _parse_warmup(value: object) -> FunctionalWarmupEvidence:
    row = _campaign_mapping(value, _WARMUP_FIELDS, field="warmup")
    phase_output_digests: list[tuple[PerformancePhase, object]] = []
    for value_row in _campaign_sequence(
        row["phase_output_digests"], field="warmup.phase_output_digests"
    ):
        digest_row = _campaign_mapping(
            value_row,
            {"output_digest", "phase"},
            field="warmup.phase_output_digest",
        )
        phase_output_digests.append(
            (
                _campaign_enum(
                    PerformancePhase,
                    digest_row["phase"],
                    field="warmup.phase_output_digest.phase",
                ),
                digest_row["output_digest"],
            )
        )
    result = FunctionalWarmupEvidence(
        execution_id=row["execution_id"],
        phase_output_digests=phase_output_digests,
        status=_campaign_enum(EvidenceStatus, row["status"], field="warmup.status"),
        execution=_campaign_enum(
            PerformanceExecution,
            row["execution"],
            field="warmup.execution",
        ),
        retained=row["retained"],
        measured=row["measured"],
    )
    _require_campaign_payload(row, result.canonical_payload(), field="warmup")
    return result


def _parse_quota_preflight(value: object) -> QuotaPreflightEvidence:
    row = _campaign_mapping(value, _PREFLIGHT_FIELDS, field="quota_preflight")
    result = QuotaPreflightEvidence(
        position_count=row["position_count"],
        required_openfigi_calls=row["required_openfigi_calls"],
        required_tiingo_calls=row["required_tiingo_calls"],
        available_openfigi_calls=row["available_openfigi_calls"],
        available_tiingo_calls=row["available_tiingo_calls"],
        predicted_completion_seconds=row["predicted_completion_seconds"],
        disposition=_campaign_enum(
            QuotaPreflightDisposition,
            row["disposition"],
            field="quota_preflight.disposition",
        ),
        failure_code=row["failure_code"],
        partial_acquisition_count=row["partial_acquisition_count"],
        network_attempt_count=row["network_attempt_count"],
        duration_seconds=row["duration_seconds"],
        execution=_campaign_enum(
            PerformanceExecution,
            row["execution"],
            field="quota_preflight.execution",
        ),
        retained=row["retained"],
        evidence_reference=row["evidence_reference"],
    )
    _require_campaign_payload(row, result.canonical_payload(), field="quota_preflight")
    return result


def _parse_workflow_pair(value: object) -> WorkflowPair:
    row = _campaign_mapping(value, _PAIR_FIELDS, field="workflow_pair")
    result = WorkflowPair(
        repetition=row["repetition"],
        calculation_measurement_id=row["calculation_measurement_id"],
        report_measurement_id=row["report_measurement_id"],
        combined_duration_seconds=row["combined_duration_seconds"],
    )
    _require_campaign_payload(row, result.canonical_payload(), field="workflow_pair")
    return result


def parse_performance_campaign(content: bytes) -> PerformanceCampaign:
    """Strictly reconstruct and reaccept one canonical retained campaign.

    Parsing never upgrades a self-declared containment attestation.  In production the
    final acceptance check therefore remains closed until an authenticated containment
    verifier is implemented.
    """

    row = _campaign_mapping(_campaign_json(content), _CAMPAIGN_FIELDS, field="campaign")
    try:
        canonical_content = canonical_json_bytes(row)
    except ValueError:
        raise _error("PERFORMANCE_CAMPAIGN_JSON_INVALID", "content") from None
    if canonical_content != content:
        raise _error("PERFORMANCE_CAMPAIGN_NOT_CANONICAL", "content")
    if (
        row["contract_id"] != RETAIL_PERFORMANCE_CAMPAIGN_V1
        or row["measurement_policy_id"] != RETAIL_PERFORMANCE_BUDGET_V1
        or row["observer_id"] != PROCESS_OBSERVER_V1
    ):
        raise _error("PERFORMANCE_CAMPAIGN_CONTRACT_INVALID", "campaign")

    identity_payload = {key: value for key, value in row.items() if key != "campaign_id"}
    if row["campaign_id"] != canonical_sha256_id(identity_payload):
        raise _error("PERFORMANCE_CAMPAIGN_IDENTITY_MISMATCH", "campaign_id")

    campaign = PerformanceCampaign(
        warmup=_parse_warmup(row["warmup"]),
        quota_preflight=_parse_quota_preflight(row["quota_preflight"]),
        measurements=tuple(
            _parse_performance_measurement(item)
            for item in _campaign_sequence(row["measurements"], field="measurements")
        ),
        workflow_pairs=tuple(
            _parse_workflow_pair(item)
            for item in _campaign_sequence(row["workflow_pairs"], field="workflow_pairs")
        ),
    )
    _require_campaign_payload(row, campaign.canonical_payload(), field="campaign")
    if campaign.canonical_bytes() != content:
        raise _error("PERFORMANCE_CAMPAIGN_IDENTITY_MISMATCH", "campaign")
    return campaign.require_accepted()


class CoverageController(Protocol):
    """Narrow D148 coverage observer interface."""

    def stop(self) -> None: ...

    def start(self) -> None: ...


class ProcessSampler(Protocol):
    """Raw process-tree sampler injected into the reusable observer."""

    def __call__(self) -> Sequence[ProcessResource]: ...


class PressureSampler(Protocol):
    """Pressure/swap sampler injected into the reusable observer."""

    def __call__(
        self,
        role: PressureSampleRole,
        elapsed_monotonic_ns: int,
    ) -> PressureSwapSample: ...


_ResultT = TypeVar("_ResultT")


@dataclass(frozen=True, slots=True)
class ObservedExecution(Generic[_ResultT]):
    """Caller result, independently validated identity, and raw observation."""

    result: _ResultT
    output: ValidatedOutput
    observation: ResourceObservation


def current_coverage_observer() -> CoverageController | None:
    """Return an already-active qualified coverage observer without requiring coverage."""

    try:
        from coverage import Coverage
    except ImportError:
        return None
    return cast(CoverageController | None, Coverage.current())


def sample_current_process_tree() -> tuple[ProcessResource, ...]:
    """Capture the current harness plus its complete observable descendant tree."""

    root = psutil.Process(os.getpid())
    try:
        processes = (root, *root.children(recursive=True))
    except (OSError, psutil.AccessDenied, psutil.NoSuchProcess) as exc:
        raise _error("PROCESS_TREE_UNOBSERVABLE", "process_tree") from exc
    rows: dict[tuple[int, int], ProcessResource] = {}
    for process in processes:
        try:
            create_time_ns = int(round(process.create_time() * 1e9))
            memory = process.memory_info()
            cpu = process.cpu_times()
        except (OSError, psutil.AccessDenied, psutil.NoSuchProcess) as exc:
            raise _error("PROCESS_TREE_UNOBSERVABLE", "process_tree") from exc
        row = ProcessResource(
            pid=process.pid,
            create_time_ns=create_time_ns,
            rss_bytes=memory.rss,
            user_cpu_seconds=cpu.user,
            system_cpu_seconds=cpu.system,
        )
        rows[row.process_identity] = row
    return tuple(sorted(rows.values(), key=lambda row: row.pid))


def sample_system_pressure(
    role: PressureSampleRole,
    elapsed_monotonic_ns: int,
) -> PressureSwapSample:
    """Capture portable swap plus conservative psutil critical-pressure evidence."""

    try:
        virtual = psutil.virtual_memory()
        swap = psutil.swap_memory()
    except OSError:
        return PressureSwapSample(
            elapsed_monotonic_ns=elapsed_monotonic_ns,
            role=role,
            pressure_state=PressureState.UNOBSERVABLE,
            swap_used_bytes=None,
            pressure_observable=False,
        )
    state = PressureState.CRITICAL if virtual.percent >= 99.9 else PressureState.NORMAL
    return PressureSwapSample(
        elapsed_monotonic_ns=elapsed_monotonic_ns,
        role=role,
        pressure_state=state,
        swap_used_bytes=swap.used,
        pressure_observable=True,
    )


def _resume_coverage(observer: CoverageController) -> None:
    try:
        observer.start()
    except Exception as exc:
        raise _error("COVERAGE_OBSERVER_RESUME_FAILED", "coverage_observer") from exc


def _observe_operation(
    operation: Callable[[], _ResultT],
    *,
    validator: Callable[[_ResultT], ValidatedOutput],
    network_observation: NetworkObservation,
    network_attempt_count: int,
    coverage_observer: CoverageController | None = None,
    process_sampler: ProcessSampler = sample_current_process_tree,
    pressure_sampler: PressureSampler = sample_system_pressure,
    process_containment: ProcessContainmentQualification,
) -> ObservedExecution[_ResultT]:
    """Observe only the supplied operation and resume D148 coverage before validation."""

    if type(network_observation) is not NetworkObservation:
        raise _error("PERFORMANCE_OBSERVER_INPUT_INVALID", "network_observation")
    if type(network_attempt_count) is not int or network_attempt_count < 0:
        raise _error("PERFORMANCE_OBSERVER_INPUT_INVALID", "network_attempt_count")
    if type(process_containment) is not ProcessContainmentQualification:
        raise _error("PERFORMANCE_OBSERVER_INPUT_INVALID", "process_containment")
    observer = current_coverage_observer() if coverage_observer is None else coverage_observer
    coverage_state = CoverageObserverState.DISABLED
    if observer is not None:
        try:
            observer.stop()
        except Exception as exc:
            with suppress(PerformanceEvidenceError):
                _resume_coverage(observer)
            raise _error("COVERAGE_OBSERVER_PAUSE_FAILED", "coverage_observer") from exc
        coverage_state = CoverageObserverState.PAUSED_AND_RESUMED

    stopped = threading.Event()
    rss_samples: list[ProcessTreeRssSample] = []
    pressure_samples: list[PressureSwapSample] = []
    monitor_errors: list[BaseException] = []
    started_ns = time.monotonic_ns()
    cpu_started_ns = time.process_time_ns()

    def append_rss(now_ns: int) -> None:
        elapsed = max(0, now_ns - started_ns)
        if rss_samples and elapsed <= rss_samples[-1].elapsed_monotonic_ns:
            elapsed = rss_samples[-1].elapsed_monotonic_ns + 1
        rss_samples.append(
            ProcessTreeRssSample(
                elapsed_monotonic_ns=elapsed,
                processes=process_sampler(),
            )
        )

    def monitor() -> None:
        next_pressure_ns = started_ns + int(PRESSURE_SAMPLE_INTERVAL_SECONDS * 1e9)
        try:
            while not stopped.wait(RSS_SAMPLE_INTERVAL_SECONDS):
                now_ns = time.monotonic_ns()
                append_rss(now_ns)
                if now_ns >= next_pressure_ns:
                    pressure_samples.append(
                        pressure_sampler(
                            PressureSampleRole.DURING_OPERATION,
                            now_ns - started_ns,
                        )
                    )
                    next_pressure_ns += int(PRESSURE_SAMPLE_INTERVAL_SECONDS * 1e9)
        except BaseException as exc:  # retained and re-raised after coverage resumes
            monitor_errors.append(exc)
            stopped.set()

    result: _ResultT
    operation_error: BaseException | None = None
    try:
        pressure_samples.append(pressure_sampler(PressureSampleRole.BEFORE_OPERATION, 0))
        append_rss(started_ns)
        monitor_thread = threading.Thread(
            target=monitor,
            name="m7-performance-observer",
            daemon=True,
        )
        monitor_thread.start()
        try:
            result = operation()
        except BaseException as exc:
            operation_error = exc
        finally:
            stopped.set()
            monitor_thread.join()
            finished_ns = time.monotonic_ns()
            append_rss(finished_ns)
            cpu_finished_ns = time.process_time_ns()
    finally:
        if observer is not None:
            _resume_coverage(observer)

    if operation_error is not None:
        raise operation_error
    if monitor_errors:
        raise _error("PERFORMANCE_MONITOR_FAILED", "monitor") from monitor_errors[0]
    output = validator(result)
    if type(output) is not ValidatedOutput:
        raise _error("PERFORMANCE_VALIDATOR_INVALID", "validator")
    after_validation_ns = max(
        time.monotonic_ns() - started_ns,
        rss_samples[-1].elapsed_monotonic_ns,
    )
    pressure_samples.append(
        pressure_sampler(PressureSampleRole.AFTER_VALIDATION, after_validation_ns)
    )
    duration_seconds = (finished_ns - started_ns) / 1e9
    initial_processes = {row.process_identity for row in rss_samples[0].processes}
    escaped_worker_pids = tuple(
        sorted(
            row.pid
            for row in rss_samples[-1].processes
            if row.process_identity not in initial_processes
        )
    )
    observation = ResourceObservation(
        duration_seconds=duration_seconds,
        cpu_seconds=(cpu_finished_ns - cpu_started_ns) / 1e9,
        rss_sample_interval_seconds=RSS_SAMPLE_INTERVAL_SECONDS,
        pressure_sample_interval_seconds=PRESSURE_SAMPLE_INTERVAL_SECONDS,
        rss_samples=tuple(rss_samples),
        pressure_samples=tuple(pressure_samples),
        exit_state=ProcessExitState.SUCCESS,
        exit_code=0,
        out_of_memory=False,
        escaped_worker_pids=escaped_worker_pids,
        process_containment=process_containment,
        process_containment_attestation=None,
        network_observation=network_observation,
        network_attempt_count=network_attempt_count,
        coverage_observer_state=coverage_state,
    )
    return ObservedExecution(result=result, output=output, observation=observation)


def observe_callback(
    operation: Callable[[], _ResultT],
    *,
    validator: Callable[[_ResultT], ValidatedOutput],
    network_observation: NetworkObservation,
    network_attempt_count: int,
    coverage_observer: CoverageController | None = None,
    process_sampler: ProcessSampler = sample_current_process_tree,
    pressure_sampler: PressureSampler = sample_system_pressure,
) -> ObservedExecution[_ResultT]:
    """Observe one local callback without claiming a kernel containment boundary."""

    return _observe_operation(
        operation,
        validator=validator,
        network_observation=network_observation,
        network_attempt_count=network_attempt_count,
        coverage_observer=coverage_observer,
        process_sampler=process_sampler,
        pressure_sampler=pressure_sampler,
        process_containment=(ProcessContainmentQualification.CALLBACK_DESCENDANTS_UNQUALIFIED),
    )


def observe_command(
    command: Sequence[str],
    *,
    validator: Callable[[subprocess.CompletedProcess[bytes]], ValidatedOutput],
    environment: Mapping[str, str],
    network_observation: NetworkObservation,
    coverage_observer: CoverageController | None = None,
    process_sampler: ProcessSampler = sample_current_process_tree,
    pressure_sampler: PressureSampler = sample_system_pressure,
    timeout_seconds: float,
) -> ObservedExecution[subprocess.CompletedProcess[bytes]]:
    """Run one command while retaining owned process-group cleanup.

    POSIX process groups do not contain ``setsid``/double-fork descendants.  Command
    observations are therefore always marked unqualified and cannot satisfy a release
    campaign cell, even when no lingering process is observed.
    """

    checked_timeout = _finite_nonnegative(timeout_seconds, field="timeout_seconds")
    if checked_timeout == 0.0:
        raise _error("PERFORMANCE_OBSERVER_INPUT_INVALID", "timeout_seconds")
    checked_command = tuple(_text(value, field="command") for value in command)
    if not checked_command:
        raise _error("PERFORMANCE_COMMAND_INVALID", "command")
    checked_environment = {
        _text(name, field="environment.name"): _text(value, field="environment.value")
        for name, value in environment.items()
    }

    def group_exists(process_group_id: int) -> bool:
        try:
            os.killpg(process_group_id, 0)
        except ProcessLookupError:
            return False
        except PermissionError as exc:
            raise _error("PERFORMANCE_COMMAND_GROUP_UNOBSERVABLE", "command") from exc
        return True

    def wait_for_group_exit(process_group_id: int, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while group_exists(process_group_id):
            if time.monotonic() >= deadline:
                return False
            time.sleep(_PROCESS_GROUP_POLL_SECONDS)
        return True

    def clean_owned_group(process: subprocess.Popen[bytes], process_group_id: int) -> None:
        if group_exists(process_group_id):
            with suppress(ProcessLookupError):
                os.killpg(process_group_id, signal.SIGTERM)
        with suppress(subprocess.TimeoutExpired):
            process.wait(timeout=_PROCESS_GROUP_TERMINATE_SECONDS)
        if not wait_for_group_exit(process_group_id, _PROCESS_GROUP_TERMINATE_SECONDS):
            with suppress(ProcessLookupError):
                os.killpg(process_group_id, signal.SIGKILL)
        try:
            process.wait(timeout=_PROCESS_GROUP_KILL_SECONDS)
        except subprocess.TimeoutExpired as exc:
            raise _error("PERFORMANCE_COMMAND_GROUP_CLEANUP_FAILED", "command") from exc
        if not wait_for_group_exit(process_group_id, _PROCESS_GROUP_KILL_SECONDS):
            raise _error("PERFORMANCE_COMMAND_GROUP_CLEANUP_FAILED", "command")

    def operation() -> subprocess.CompletedProcess[bytes]:
        try:
            process = subprocess.Popen(
                checked_command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=checked_environment,
                start_new_session=True,
            )
        except OSError as exc:
            raise _error("PERFORMANCE_COMMAND_FAILED", "command") from exc
        process_group_id = process.pid
        try:
            stdout, stderr = process.communicate(timeout=checked_timeout)
        except subprocess.TimeoutExpired as exc:
            clean_owned_group(process, process_group_id)
            raise _error("PERFORMANCE_COMMAND_TIMEOUT", "command") from exc
        except (OSError, subprocess.SubprocessError) as exc:
            clean_owned_group(process, process_group_id)
            raise _error("PERFORMANCE_COMMAND_FAILED", "command") from exc
        if process.returncode != 0:
            clean_owned_group(process, process_group_id)
            raise _error("PERFORMANCE_COMMAND_EXIT_FAILED", "command")
        try:
            lingering_group = group_exists(process_group_id)
        except PerformanceEvidenceError as exc:
            if exc.code == "PERFORMANCE_COMMAND_GROUP_UNOBSERVABLE":
                raise _error(
                    "PERFORMANCE_COMMAND_CONTAINMENT_UNQUALIFIED",
                    "command",
                ) from exc
            raise
        if lingering_group:
            clean_owned_group(process, process_group_id)
            raise _error("PERFORMANCE_COMMAND_ESCAPED_WORKER", "command")
        return subprocess.CompletedProcess(
            args=checked_command,
            returncode=process.returncode,
            stdout=stdout,
            stderr=stderr,
        )

    return _observe_operation(
        operation,
        validator=validator,
        network_observation=network_observation,
        network_attempt_count=0,
        coverage_observer=coverage_observer,
        process_sampler=process_sampler,
        pressure_sampler=pressure_sampler,
        process_containment=(ProcessContainmentQualification.POSIX_PROCESS_GROUP_UNQUALIFIED),
    )


__all__ = [
    "BROWSER_PHASES",
    "FUNCTIONAL_WARMUP_COUNT",
    "MEASURED_COLD_REPETITIONS",
    "PAIRED_WORKFLOW_LIMIT_SECONDS",
    "PHASE_BUDGETS",
    "PRESSURE_SAMPLE_INTERVAL_SECONDS",
    "PROCESS_OBSERVER_V1",
    "QUOTA_COMPLETION_LIMIT_SECONDS",
    "REFERENCE_POSITION_COUNT",
    "REPEATED_PROCESS_PHASES",
    "RETAIL_PERFORMANCE_BUDGET_V1",
    "RETAIL_PERFORMANCE_CAMPAIGN_V1",
    "RSS_SAMPLE_INTERVAL_SECONDS",
    "CoverageController",
    "CoverageObserverState",
    "EnvironmentSetting",
    "FunctionalWarmupEvidence",
    "MeasurementRole",
    "NetworkObservation",
    "ObservedExecution",
    "PerformanceCampaign",
    "PerformanceCompleteness",
    "PerformanceEvidenceError",
    "PerformanceExecution",
    "PerformanceLineage",
    "PerformanceMeasurement",
    "PerformancePhase",
    "PhaseBudget",
    "PressureSampleRole",
    "PressureState",
    "PressureSwapSample",
    "ProcessContainmentAttestation",
    "ProcessContainmentBackend",
    "ProcessContainmentQualification",
    "ProcessExitState",
    "ProcessResource",
    "ProcessSampler",
    "ProcessTreeRssSample",
    "QuotaPreflightDisposition",
    "QuotaPreflightEvidence",
    "ResourceObservation",
    "ValidatedOutput",
    "WorkflowPair",
    "current_coverage_observer",
    "observe_callback",
    "observe_command",
    "parse_performance_campaign",
    "quota_completion_is_possible",
    "sample_current_process_tree",
    "sample_system_pressure",
    "workflow_pair_within_budget",
]
