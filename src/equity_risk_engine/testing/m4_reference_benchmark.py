"""Process-isolated M4 all-model benchmark and retained raw evidence harness."""

from __future__ import annotations

import argparse
import gc
import json
import math
import os
import platform
import re
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterable, Sequence
from importlib.metadata import version as distribution_version
from pathlib import Path
from typing import Final, cast

import psutil  # type: ignore[import-untyped]

M4_REFERENCE_BENCHMARK_POLICY_ID: Final = "RETAIL_PERFORMANCE_BUDGET_V1"
M4_REFERENCE_BENCHMARK_HARNESS_ID: Final = "REFERENCE_BENCHMARK_HARNESS_V1"
M4_REFERENCE_WALL_LIMIT_SECONDS: Final = 300.0
M4_REFERENCE_RSS_LIMIT_BYTES: Final = 4 * 1024**3
M4_REFERENCE_RSS_SAMPLE_SECONDS: Final = 0.025
M4_REFERENCE_PRESSURE_SAMPLE_SECONDS: Final = 1.0
M4_REFERENCE_TIMEOUT_SECONDS: Final = 330.0
_NETWORK_DENIED_ENV: Final = "EQUITY_RISK_ENGINE_M4_BENCHMARK_NETWORK_DENIED"
_DARWIN_PRESSURE_CRITICAL_BIT: Final = 0x4
_EXPECTED_ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION: Final = "2.0"
_EXPECTED_M4_REFERENCE_ATTEMPT_ID: Final = "4d4a0008-0000-4000-8000-000000000001"
_EXPECTED_V2_SCHEMA_NAMES: Final = (
    "conditional-volatility-fit",
    "conditional-volatility-state",
    "contribution",
    "diagnostics",
    "fitted-model",
    "model-result",
    "risk-summary",
    "scenario-factor-state",
    "scenario-pnl",
    "student-t-profile",
    "tail-cluster",
    "tail-scenario",
    "tail-scenario-position",
)
_THREAD_ENVIRONMENT_NAMES: Final = (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)
_CHILD_SUMMARY_FIELDS: Final = frozenset(
    {
        "artifact_byte_count",
        "attempt_id",
        "attempt_status",
        "calculation_id",
        "checksum_manifest_hash",
        "elapsed_seconds",
        "evaluation_count",
        "file_count",
        "fit_count",
        "network_denied",
        "policy_id",
        "schema_catalog",
        "stage_timings",
        "worker_count",
    }
)
_REFERENCE_STAGE_SEQUENCE: Final = (
    "REFERENCE_FIXTURE_COMPLETE",
    "DELTA_NORMAL_FIT_COMPLETE",
    "HISTORICAL_FIT_COMPLETE",
    "VOLATILITY_FACTOR_FITS_COMPLETE",
    "FILTERED_HISTORICAL_FIT_COMPLETE",
    "STUDENT_T_FIT_COMPLETE",
    "FHS_10D_EVALUATION_COMPLETE",
    "FHS_10D_PROJECTION_COMPLETE",
    "FIT_ARTIFACT_PROJECTION_COMPLETE",
    "HISTORICAL_10D_EVALUATION_COMPLETE",
    "HISTORICAL_10D_PROJECTION_COMPLETE",
    "NORMAL_MC_EVALUATION_COMPLETE",
    "NORMAL_MC_PROJECTION_COMPLETE",
    "FHS_1D_EVALUATION_COMPLETE",
    "FHS_1D_PROJECTION_COMPLETE",
    "HISTORICAL_1D_EVALUATION_COMPLETE",
    "HISTORICAL_1D_PROJECTION_COMPLETE",
    "DELTA_NORMAL_EVALUATION_COMPLETE",
    "DELTA_NORMAL_PROJECTION_COMPLETE",
    "STUDENT_T_EVALUATION_COMPLETE",
    "STUDENT_T_PROJECTION_COMPLETE",
    "SEALED_PACKAGE_COMPLETE",
    "INDEPENDENT_VALIDATION_COMPLETE",
)


class M4ReferenceBenchmarkError(ValueError):
    """Stable benchmark harness or acceptance failure."""


def _install_network_denial() -> None:
    """Deny Internet sockets without breaking multiprocessing's local pipes."""

    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def denied_connect(instance: socket.socket, address: object) -> None:
        if instance.family in {socket.AF_INET, socket.AF_INET6}:
            raise OSError("M4_REFERENCE_NETWORK_DENIED")
        original_connect(instance, cast(tuple[str, int], address))

    def denied_connect_ex(instance: socket.socket, address: object) -> int:
        if instance.family in {socket.AF_INET, socket.AF_INET6}:
            raise OSError("M4_REFERENCE_NETWORK_DENIED")
        return original_connect_ex(instance, cast(tuple[str, int], address))

    socket.socket.connect = denied_connect  # type: ignore[assignment]
    socket.socket.connect_ex = denied_connect_ex  # type: ignore[assignment]


if os.environ.get(_NETWORK_DENIED_ENV) == "1":
    _install_network_denial()


def _write_json(path: Path, value: dict[str, object]) -> None:
    rendered = json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    rendered.encode("utf-8")
    path.write_text(rendered + "\n", encoding="utf-8")


def _explicit_tmp_directory(value: Path) -> Path:
    if not value.is_absolute():
        raise M4ReferenceBenchmarkError("M4_REFERENCE_EVIDENCE_PATH_NOT_ABSOLUTE")
    resolved = value.resolve(strict=False)
    accepted = (Path("/tmp").resolve(), Path("/private/tmp").resolve())
    if not any(resolved == root or resolved.is_relative_to(root) for root in accepted):
        raise M4ReferenceBenchmarkError("M4_REFERENCE_EVIDENCE_PATH_NOT_TEMPORARY")
    if resolved.exists():
        raise M4ReferenceBenchmarkError("M4_REFERENCE_EVIDENCE_PATH_EXISTS")
    resolved.mkdir(parents=True, mode=0o700)
    return resolved


def _explicit_tmp_file(value: Path) -> Path:
    if not value.is_absolute():
        raise M4ReferenceBenchmarkError("M4_REFERENCE_EVIDENCE_PATH_NOT_ABSOLUTE")
    resolved = value.resolve(strict=False)
    accepted = (Path("/tmp").resolve(), Path("/private/tmp").resolve())
    if not any(resolved.is_relative_to(root) for root in accepted):
        raise M4ReferenceBenchmarkError("M4_REFERENCE_EVIDENCE_PATH_NOT_TEMPORARY")
    if resolved.exists() or not resolved.parent.is_dir():
        raise M4ReferenceBenchmarkError("M4_REFERENCE_CHILD_OUTPUT_INVALID")
    return resolved


def _child_summary(*, worker_count: int) -> dict[str, object]:
    from equity_risk_engine.persistence.advanced_risk_artifacts import (
        ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION,
        ALL_V2_SCHEMA_NAMES,
    )
    from equity_risk_engine.testing.m4_reference_artifacts import (
        M4_REFERENCE_ATTEMPT_ID,
        build_m4_reference_sealed_package,
        validate_m4_reference_sealed_package,
    )

    if (
        ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION != _EXPECTED_ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION
        or tuple(sorted(ALL_V2_SCHEMA_NAMES)) != _EXPECTED_V2_SCHEMA_NAMES
        or M4_REFERENCE_ATTEMPT_ID != _EXPECTED_M4_REFERENCE_ATTEMPT_ID
    ):
        raise M4ReferenceBenchmarkError("M4_REFERENCE_PARENT_CONTRACT_DRIFT")
    started_ns = time.monotonic_ns()
    stage_timings: list[dict[str, object]] = []

    def observe(stage: str) -> None:
        if (
            len(stage_timings) >= len(_REFERENCE_STAGE_SEQUENCE)
            or stage != _REFERENCE_STAGE_SEQUENCE[len(stage_timings)]
        ):
            raise M4ReferenceBenchmarkError("M4_REFERENCE_STAGE_SEQUENCE_INVALID")
        elapsed_ns = time.monotonic_ns() - started_ns
        stage_timings.append({"elapsed_monotonic_ns": elapsed_ns, "stage": stage})
        print(f"M4_REFERENCE_STAGE {stage} {elapsed_ns}", file=sys.stderr, flush=True)

    package = build_m4_reference_sealed_package(
        worker_count=worker_count,
        stage_observer=observe,
    )
    gc.collect()
    validated = validate_m4_reference_sealed_package(package)
    observe("INDEPENDENT_VALIDATION_COMPLETE")
    elapsed = (time.monotonic_ns() - started_ns) / 1e9
    return {
        "artifact_byte_count": sum(len(row.content) for row in package.files),
        "attempt_id": package.attempt_id,
        "attempt_status": package.attempt_status.value,
        "calculation_id": package.calculation_id,
        "checksum_manifest_hash": package.checksum_manifest_hash,
        "elapsed_seconds": elapsed,
        "evaluation_count": len(validated.evaluations),
        "file_count": len(package.files),
        "fit_count": len(validated.fits),
        "network_denied": os.environ.get(_NETWORK_DENIED_ENV) == "1",
        "policy_id": M4_REFERENCE_BENCHMARK_POLICY_ID,
        "schema_catalog": [list(row) for row in package.schema_catalog],
        "stage_timings": stage_timings,
        "worker_count": worker_count,
    }


def _valid_stage_timings(value: object) -> bool:
    if type(value) is not list or len(value) != len(_REFERENCE_STAGE_SEQUENCE):
        return False
    timings = cast(list[object], value)
    previous = -1
    for expected, raw in zip(_REFERENCE_STAGE_SEQUENCE, timings, strict=True):
        if type(raw) is not dict:
            return False
        row = cast(dict[str, object], raw)
        elapsed = row.get("elapsed_monotonic_ns")
        if (
            set(row) != {"elapsed_monotonic_ns", "stage"}
            or row.get("stage") != expected
            or type(elapsed) is not int
            or elapsed <= previous
        ):
            return False
        previous = elapsed
    return True


def _validated_child_summary(value: object, *, worker_count: int) -> dict[str, object]:
    if type(value) is not dict:
        raise M4ReferenceBenchmarkError("M4_REFERENCE_CHILD_SUMMARY_INVALID")
    summary = cast(dict[str, object], value)
    expected_catalog = [
        [name, _EXPECTED_ADVANCED_RISK_ARTIFACT_SCHEMA_VERSION]
        for name in _EXPECTED_V2_SCHEMA_NAMES
    ]
    positive_int_fields = ("artifact_byte_count", "file_count")
    elapsed = summary.get("elapsed_seconds")
    calculation_id = summary.get("calculation_id")
    checksum = summary.get("checksum_manifest_hash")
    if (
        set(summary) != _CHILD_SUMMARY_FIELDS
        or any(
            type(summary.get(name)) is not int or cast(int, summary[name]) <= 0
            for name in positive_int_fields
        )
        or summary.get("attempt_id") != _EXPECTED_M4_REFERENCE_ATTEMPT_ID
        or summary.get("attempt_status") not in {"COMPLETED", "COMPLETED_WITH_WARNINGS"}
        or type(calculation_id) is not str
        or re.fullmatch(r"sha256-[0-9a-f]{64}", calculation_id) is None
        or type(checksum) is not str
        or re.fullmatch(r"sha256-[0-9a-f]{64}", checksum) is None
        or type(elapsed) is not float
        or not math.isfinite(elapsed)
        or elapsed <= 0.0
        or summary.get("evaluation_count") != 7
        or summary.get("fit_count") != 4
        or summary.get("network_denied") is not True
        or summary.get("policy_id") != M4_REFERENCE_BENCHMARK_POLICY_ID
        or summary.get("schema_catalog") != expected_catalog
        or not _valid_stage_timings(summary.get("stage_timings"))
        or summary.get("worker_count") != worker_count
    ):
        raise M4ReferenceBenchmarkError("M4_REFERENCE_CHILD_SUMMARY_INVALID")
    return summary


def run_reference_child(*, worker_count: int, output_path: Path) -> None:
    """Run one isolated exact calculation plus independent sealed read."""

    if worker_count not in {1, 2, 4}:
        raise M4ReferenceBenchmarkError("M4_REFERENCE_WORKER_COUNT_INVALID")
    checked_output = _explicit_tmp_file(output_path)
    summary = _validated_child_summary(
        _child_summary(worker_count=worker_count),
        worker_count=worker_count,
    )
    _write_json(checked_output, summary)


def _process_tree(root: psutil.Process) -> tuple[psutil.Process, ...]:
    try:
        rows = (root, *root.children(recursive=True))
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        rows = (root,)
    by_pid = {row.pid: row for row in rows}
    return tuple(by_pid[pid] for pid in sorted(by_pid))


def _command_snapshot(command: tuple[str, ...]) -> dict[str, object]:
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=2.0,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"error": type(exc).__name__}
    return {
        "returncode": completed.returncode,
        "stdout": completed.stdout.strip(),
        "stderr": completed.stderr.strip(),
    }


def _successful_stdout(observation: dict[str, object]) -> str | None:
    if observation.get("returncode") != 0 or type(observation.get("stdout")) is not str:
        return None
    return cast(str, observation["stdout"])


def _darwin_swap_used_bytes(observation: dict[str, object]) -> int | None:
    stdout = _successful_stdout(observation)
    if stdout is None:
        return None
    match = re.search(
        r"\bused\s*=\s*([0-9]+(?:\.[0-9]+)?)\s*([KMGT])\b",
        stdout,
        flags=re.ASCII,
    )
    if match is None:
        return None
    multiplier = {"K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}[match.group(2)]
    return int(round(float(match.group(1)) * multiplier))


def _darwin_pressure_level(observation: dict[str, object]) -> int | None:
    stdout = _successful_stdout(observation)
    if stdout is None:
        return None
    match = re.fullmatch(
        r"kern\.memorystatus_vm_pressure_level:\s*([0-9]+)",
        stdout,
        flags=re.ASCII,
    )
    return None if match is None else int(match.group(1))


def _darwin_free_percent(observation: dict[str, object]) -> int | None:
    stdout = _successful_stdout(observation)
    if stdout is None:
        return None
    match = re.search(
        r"System-wide memory free percentage:\s*([0-9]+)%",
        stdout,
        flags=re.ASCII,
    )
    return None if match is None else int(match.group(1))


def _pressure_snapshot() -> dict[str, object]:
    virtual = psutil.virtual_memory()
    snapshot: dict[str, object] = {
        "available_bytes": virtual.available,
        "memory_percent": virtual.percent,
        "total_physical_memory_bytes": virtual.total,
    }
    if sys.platform == "darwin":
        swap_observation = _command_snapshot(("sysctl", "vm.swapusage"))
        level_observation = _command_snapshot(("sysctl", "kern.memorystatus_vm_pressure_level"))
        quiet_observation = _command_snapshot(("memory_pressure", "-Q"))
        swap_used = _darwin_swap_used_bytes(swap_observation)
        pressure_level = _darwin_pressure_level(level_observation)
        free_percent = _darwin_free_percent(quiet_observation)
        critical = (
            pressure_level is not None and pressure_level & _DARWIN_PRESSURE_CRITICAL_BIT != 0
        )
        token = (
            "UNOBSERVABLE"
            if pressure_level is None
            else (
                "CRITICAL"
                if critical
                else "WARNING"
                if pressure_level & 0x2 != 0
                else "NORMAL"
                if pressure_level & 0x1 != 0
                else "UNKNOWN"
            )
        )
        snapshot.update(
            {
                "critical_memory_pressure": critical,
                "darwin_memory_free_percent": free_percent,
                "darwin_pressure_level": pressure_level,
                "darwin_pressure_token": token,
                "memory_pressure_quiet": quiet_observation,
                "pressure_observable": (
                    swap_used is not None
                    and pressure_level is not None
                    and free_percent is not None
                    and token != "UNKNOWN"
                ),
                "swap_used_bytes": swap_used,
                "sysctl_memory_pressure": level_observation,
                "sysctl_vm_swapusage": swap_observation,
            }
        )
        return snapshot
    try:
        swap_used = psutil.swap_memory().used
    except OSError:
        swap_used = None
    snapshot.update(
        {
            "critical_memory_pressure": virtual.percent >= 99.9,
            "pressure_observable": swap_used is not None,
            "swap_used_bytes": swap_used,
        }
    )
    return snapshot


def _sysctl_value(name: str) -> str | None:
    observation = _command_snapshot(("sysctl", name))
    stdout = _successful_stdout(observation)
    if stdout is None:
        return None
    prefix = f"{name}: "
    return stdout[len(prefix) :] if stdout.startswith(prefix) else None


def _environment_snapshot(environment: dict[str, str]) -> dict[str, object]:
    virtual = psutil.virtual_memory()
    logical_cpu_count = psutil.cpu_count(logical=True)
    darwin_model = _sysctl_value("hw.model") if sys.platform == "darwin" else None
    darwin_cpu_brand = (
        _sysctl_value("machdep.cpu.brand_string") if sys.platform == "darwin" else None
    )
    return {
        "accepted_reference_class_match": (
            sys.platform == "darwin"
            and platform.machine() == "arm64"
            and logical_cpu_count == 8
            and virtual.total == 8 * 1024**3
            and darwin_model is not None
            and darwin_cpu_brand == "Apple M2"
        ),
        "darwin_cpu_brand": darwin_cpu_brand,
        "darwin_hw_model": darwin_model,
        "logical_cpu_count": logical_cpu_count,
        "machine": platform.machine(),
        "macos_version": platform.mac_ver()[0],
        "numpy_version": distribution_version("numpy"),
        "operating_system": platform.system(),
        "operating_system_release": platform.release(),
        "platform_class": platform.platform(),
        "psutil_version": distribution_version("psutil"),
        "pyarrow_version": distribution_version("pyarrow"),
        "python_version": platform.python_version(),
        "scipy_version": distribution_version("scipy"),
        "thread_environment": {name: environment.get(name) for name in _THREAD_ENVIRONMENT_NAMES},
        "total_physical_memory_bytes": virtual.total,
    }


def _tree_internet_connections(processes: Sequence[psutil.Process]) -> list[dict[str, object]]:
    output: list[dict[str, object]] = []
    for process in processes:
        try:
            connections = process.net_connections(kind="inet")
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        for connection in connections:
            output.append(
                {
                    "family": int(connection.family),
                    "local": str(connection.laddr),
                    "pid": process.pid,
                    "remote": str(connection.raddr),
                    "status": connection.status,
                }
            )
    return output


def _terminate_process_group(process: subprocess.Popen[str]) -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=5.0)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            return
        process.wait(timeout=5.0)


def _stage_progress(stderr: str) -> tuple[list[dict[str, object]], bool]:
    events: list[dict[str, object]] = []
    for line in stderr.splitlines():
        if not line.startswith("M4_REFERENCE_STAGE "):
            continue
        match = re.fullmatch(r"M4_REFERENCE_STAGE ([A-Z0-9_]+) ([0-9]+)", line)
        if match is None:
            return events, False
        events.append(
            {
                "elapsed_monotonic_ns": int(match.group(2)),
                "stage": match.group(1),
            }
        )
    expected = _REFERENCE_STAGE_SEQUENCE[: len(events)]
    return events, (
        tuple(row["stage"] for row in events) == expected
        and all(
            cast(int, left["elapsed_monotonic_ns"]) < cast(int, right["elapsed_monotonic_ns"])
            for left, right in zip(events, events[1:], strict=False)
        )
    )


def run_monitored_reference(
    *,
    worker_count: int,
    run_directory: Path,
    timeout_seconds: float = M4_REFERENCE_TIMEOUT_SECONDS,
) -> dict[str, object]:
    """Run one child and retain exact 25ms RSS and 1s pressure evidence."""

    if worker_count not in {1, 2, 4} or timeout_seconds <= 0.0:
        raise M4ReferenceBenchmarkError("M4_REFERENCE_MONITOR_INPUT_INVALID")
    try:
        checked_run_directory = _explicit_tmp_directory(run_directory)
    except M4ReferenceBenchmarkError:
        raise M4ReferenceBenchmarkError("M4_REFERENCE_RUN_DIRECTORY_INVALID") from None
    child_output = checked_run_directory / "child-summary.json"
    command = (
        sys.executable,
        "-m",
        "equity_risk_engine.testing.m4_reference_benchmark",
        "child",
        "--worker-count",
        str(worker_count),
        "--output",
        str(child_output),
    )
    environment = dict(os.environ)
    environment[_NETWORK_DENIED_ENV] = "1"
    environment.update({name: "1" for name in _THREAD_ENVIRONMENT_NAMES})
    environment_evidence = _environment_snapshot(environment)
    baseline_pressure = _pressure_snapshot()
    started_ns = time.monotonic_ns()
    process = subprocess.Popen(
        command,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    root = psutil.Process(process.pid)
    rss_samples: list[dict[str, object]] = []
    pressure_samples: list[dict[str, object]] = []
    connections: list[dict[str, object]] = []
    seen_processes: dict[int, float] = {}
    cpu_seconds: dict[int, float] = {}
    peak_rss = 0
    pressure_samples.append(
        {
            "elapsed_monotonic_ns": 0,
            "phase": "BEFORE_LAUNCH",
            **baseline_pressure,
        }
    )
    next_pressure_ns = started_ns + int(M4_REFERENCE_PRESSURE_SAMPLE_SECONDS * 1e9)
    timed_out = False
    while True:
        now_ns = time.monotonic_ns()
        if now_ns - started_ns > int(timeout_seconds * 1e9):
            timed_out = True
            _terminate_process_group(process)
            break
        tree = _process_tree(root)
        rss = 0
        sample_pids: list[int] = []
        for child in tree:
            sample_pids.append(child.pid)
            try:
                seen_processes.setdefault(child.pid, child.create_time())
                rss += child.memory_info().rss
                cpu = child.cpu_times()
                cpu_seconds[child.pid] = cpu.user + cpu.system
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        peak_rss = max(peak_rss, rss)
        rss_samples.append(
            {
                "elapsed_monotonic_ns": now_ns - started_ns,
                "pids": sample_pids,
                "rss_bytes": rss,
            }
        )
        if now_ns >= next_pressure_ns:
            pressure_samples.append(
                {
                    "elapsed_monotonic_ns": now_ns - started_ns,
                    "phase": "DURING_RUN",
                    **_pressure_snapshot(),
                }
            )
            connections.extend(_tree_internet_connections(tree))
            next_pressure_ns = now_ns + int(M4_REFERENCE_PRESSURE_SAMPLE_SECONDS * 1e9)
        try:
            if root.status() == psutil.STATUS_ZOMBIE:
                break
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            break
        time.sleep(M4_REFERENCE_RSS_SAMPLE_SECONDS)
    stdout, stderr = process.communicate()
    completed_stages, stage_progress_valid = _stage_progress(stderr)
    escaped_pids: list[int] = []
    for pid, observed_create_time in seen_processes.items():
        if pid == process.pid:
            continue
        try:
            candidate = psutil.Process(pid)
            if candidate.create_time() == observed_create_time and candidate.is_running():
                escaped_pids.append(pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    escaped_pids.sort()
    child_summary_error: str | None = None
    if child_output.exists():
        try:
            child_summary = _validated_child_summary(
                json.loads(child_output.read_text(encoding="utf-8")),
                worker_count=worker_count,
            )
        except (OSError, UnicodeError, json.JSONDecodeError, M4ReferenceBenchmarkError) as exc:
            child_summary = None
            child_summary_error = type(exc).__name__
    else:
        child_summary = None
        child_summary_error = "M4_REFERENCE_CHILD_SUMMARY_MISSING"
    finished_validation_ns = time.monotonic_ns()
    pressure_samples.append(
        {
            "elapsed_monotonic_ns": finished_validation_ns - started_ns,
            "phase": "AFTER_VALIDATION",
            **_pressure_snapshot(),
        }
    )
    finished_ns = time.monotonic_ns()
    elapsed_ns = finished_ns - started_ns
    elapsed = elapsed_ns / 1e9
    swap_values = [
        cast(int, row["swap_used_bytes"])
        for row in pressure_samples
        if type(row.get("swap_used_bytes")) is int
    ]
    pressure_observable = len(swap_values) == len(pressure_samples) and all(
        row.get("pressure_observable") is True for row in pressure_samples
    )
    peak_swap_growth = None if not pressure_observable else max(swap_values) - swap_values[0]
    critical_pressure_observed = any(
        row.get("critical_memory_pressure") is True for row in pressure_samples
    )
    out_of_memory_termination = not timed_out and process.returncode == -signal.SIGKILL
    accepted = (
        not timed_out
        and process.returncode == 0
        and isinstance(child_summary, dict)
        and elapsed_ns <= int(M4_REFERENCE_WALL_LIMIT_SECONDS * 1e9)
        and peak_rss <= M4_REFERENCE_RSS_LIMIT_BYTES
        and pressure_observable
        and peak_swap_growth is not None
        and peak_swap_growth <= 0
        and not critical_pressure_observed
        and not connections
        and not escaped_pids
        and not out_of_memory_termination
        and environment_evidence["accepted_reference_class_match"] is True
        and stage_progress_valid
        and isinstance(child_summary, dict)
        and child_summary["stage_timings"] == completed_stages
    )
    evidence = {
        "accepted": accepted,
        "benchmark_harness_id": M4_REFERENCE_BENCHMARK_HARNESS_ID,
        "child_summary": child_summary,
        "child_summary_error": child_summary_error,
        "command": [Path(command[0]).name, *command[1:]],
        "cpu_seconds": math_fsum(cpu_seconds.values()),
        "critical_pressure_observed": critical_pressure_observed,
        "completed_stages": completed_stages,
        "elapsed_monotonic_ns": elapsed_ns,
        "elapsed_seconds": elapsed,
        "environment": environment_evidence,
        "escaped_pids": escaped_pids,
        "exit_code": process.returncode,
        "internet_connections": connections,
        "out_of_memory_termination": out_of_memory_termination,
        "peak_aggregate_process_tree_rss_bytes": peak_rss,
        "peak_swap_growth_bytes": peak_swap_growth,
        "policy_id": M4_REFERENCE_BENCHMARK_POLICY_ID,
        "pressure_samples": pressure_samples,
        "pressure_sample_interval_seconds": M4_REFERENCE_PRESSURE_SAMPLE_SECONDS,
        "pressure_observable": pressure_observable,
        "rss_sample_interval_seconds": M4_REFERENCE_RSS_SAMPLE_SECONDS,
        "rss_samples": rss_samples,
        "stderr": stderr.replace(str(Path.home()), "<HOME>"),
        "stage_progress_valid": stage_progress_valid,
        "stdout": stdout.replace(str(Path.home()), "<HOME>"),
        "timed_out": timed_out,
        "wall_limit_seconds": M4_REFERENCE_WALL_LIMIT_SECONDS,
        "worker_count": worker_count,
    }
    _write_json(checked_run_directory / "monitor-evidence.json", evidence)
    return evidence


def math_fsum(values: Iterable[float]) -> float:
    """Stable small helper without importing model/risk calculation code."""

    return math.fsum(values)


def run_benchmark_campaign(
    *,
    output_directory: Path,
    worker_count: int = 4,
    repetitions: int = 3,
) -> dict[str, object]:
    """Run one functional warm-up and the accepted independent cold repetitions."""

    if repetitions != 3 or worker_count != 4:
        raise M4ReferenceBenchmarkError("M4_REFERENCE_REPETITION_COUNT_INVALID")
    root = _explicit_tmp_directory(output_directory)
    warmup = run_monitored_reference(
        worker_count=worker_count,
        run_directory=root / "warmup",
    )
    if not warmup["accepted"]:
        raise M4ReferenceBenchmarkError("M4_REFERENCE_WARMUP_FAILED")
    measured = tuple(
        run_monitored_reference(
            worker_count=worker_count,
            run_directory=root / f"cold-{index:02d}",
        )
        for index in range(1, repetitions + 1)
    )
    hashes = tuple(
        (
            cast(dict[str, object], row["child_summary"])["checksum_manifest_hash"]
            if type(row.get("child_summary")) is dict
            else None
        )
        for row in measured
    )
    accepted = (
        all(row["accepted"] is True for row in measured)
        and all(type(value) is str for value in hashes)
        and len(set(hashes)) == 1
    )
    report = {
        "accepted": accepted,
        "cold_content_cache_policy": "FRESH_PROCESS_NO_REUSABLE_REFERENCE_CACHE_V1",
        "measured_runs": list(measured),
        "policy_id": M4_REFERENCE_BENCHMARK_POLICY_ID,
        "warmup": warmup,
    }
    _write_json(root / "campaign-summary.json", report)
    if not accepted:
        raise M4ReferenceBenchmarkError("M4_REFERENCE_CAMPAIGN_FAILED")
    return report


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="m4-reference-benchmark")
    subparsers = parser.add_subparsers(dest="command", required=True)
    child = subparsers.add_parser("child")
    child.add_argument("--worker-count", required=True, type=int)
    child.add_argument("--output", required=True, type=Path)
    campaign = subparsers.add_parser("campaign")
    campaign.add_argument("--worker-count", default=4, type=int)
    campaign.add_argument("--output-directory", required=True, type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "child":
        run_reference_child(worker_count=args.worker_count, output_path=args.output)
    elif args.command == "campaign":
        run_benchmark_campaign(
            output_directory=args.output_directory,
            worker_count=args.worker_count,
        )
    else:  # pragma: no cover - argparse closes the command vocabulary
        raise M4ReferenceBenchmarkError("M4_REFERENCE_COMMAND_INVALID")
    return 0


if __name__ == "__main__":  # pragma: no cover - process-isolated CLI entry
    raise SystemExit(main())


__all__ = [
    "M4_REFERENCE_BENCHMARK_HARNESS_ID",
    "M4_REFERENCE_BENCHMARK_POLICY_ID",
    "M4_REFERENCE_RSS_LIMIT_BYTES",
    "M4_REFERENCE_WALL_LIMIT_SECONDS",
    "M4ReferenceBenchmarkError",
    "run_benchmark_campaign",
    "run_monitored_reference",
    "run_reference_child",
]
