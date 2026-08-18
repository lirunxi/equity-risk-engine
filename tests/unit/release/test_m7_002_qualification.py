"""Focused M7-002 distribution, lock, runtime, asset, and matrix evidence tests."""

from __future__ import annotations

import base64
import csv
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from hashlib import sha256
from pathlib import Path
from typing import cast

import pytest

from equity_risk_engine.release import (
    NODE_BROWSER_MATRIX_CELL,
    SUPPORTED_MATRIX_CONTRACT_ID,
    SUPPORTED_PYTHON_MATRIX,
    DistributionKind,
    EvidenceStatus,
    MatrixCellEvidence,
    QualificationError,
    SupportedMatrixEvidence,
    capture_runtime_environment,
    inspect_dashboard_assets,
    inspect_distribution_archive,
    qualify_distribution_pair,
    qualify_project_locks,
)
from equity_risk_engine.release.qualification import (
    parse_dashboard_asset_evidence,
    parse_distribution_archive_evidence,
    parse_project_lock_evidence,
    parse_runtime_environment_evidence,
    parse_supported_matrix_evidence,
)

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _decoded_evidence(content: bytes) -> dict[str, object]:
    return cast(dict[str, object], json.loads(content))


def _canonical_test_bytes(value: object) -> bytes:
    return json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def _metadata() -> bytes:
    project = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]
    lines = [
        "Metadata-Version: 2.4",
        f"Name: {project['name']}",
        f"Version: {project['version']}",
        f"Requires-Python: {project['requires-python']}",
    ]
    lines.extend(f"Requires-Dist: {item}" for item in project["dependencies"])
    return ("\n".join(lines) + "\n\n").encode()


def _wheel_entries() -> dict[str, bytes]:
    entries = {
        "equity_risk_engine/"
        f"{path.relative_to(PROJECT_ROOT / 'src/equity_risk_engine').as_posix()}": path.read_bytes()
        for path in sorted((PROJECT_ROOT / "src/equity_risk_engine").glob("**/*.py"))
    }
    entries.update(
        {
            f"equity_risk_engine/schemas/{path.name}": path.read_bytes()
            for path in sorted((PROJECT_ROOT / "schemas").glob("*.schema.json"))
        }
    )
    dist_info = "equity_risk_engine-0.0.0.dist-info"
    entries[f"{dist_info}/METADATA"] = _metadata()
    entries[f"{dist_info}/WHEEL"] = (
        b"Wheel-Version: 1.0\nGenerator: synthetic-test\n"
        b"Root-Is-Purelib: true\nTag: py3-none-any\n\n"
    )
    record_path = f"{dist_info}/RECORD"
    rows = []
    for path, content in sorted(entries.items()):
        digest = base64.urlsafe_b64encode(sha256(content).digest()).rstrip(b"=").decode()
        rows.append((path, f"sha256={digest}", str(len(content))))
    rows.append((record_path, "", ""))
    output = io.StringIO(newline="")
    csv.writer(output, lineterminator="\n").writerows(rows)
    entries[record_path] = output.getvalue().encode()
    return entries


def _write_wheel(path: Path, entries: dict[str, bytes] | None = None) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in sorted((entries or _wheel_entries()).items()):
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, content)


def _sdist_entries() -> dict[str, bytes]:
    root = "equity_risk_engine-0.0.0"
    required = (
        "pyproject.toml",
        "uv.lock",
        "package.json",
        "package-lock.json",
        ".node-version",
        ".python-versions",
        "vite.config.ts",
        "web/index.html",
    )
    entries = {f"{root}/{name}": (PROJECT_ROOT / name).read_bytes() for name in required}
    entries.update(
        {
            f"{root}/src/equity_risk_engine/"
            f"{path.relative_to(PROJECT_ROOT / 'src/equity_risk_engine').as_posix()}": (
                path.read_bytes()
            )
            for path in sorted((PROJECT_ROOT / "src/equity_risk_engine").glob("**/*.py"))
        }
    )
    entries.update(
        {
            f"{root}/web/src/{path.relative_to(PROJECT_ROOT / 'web/src').as_posix()}": (
                path.read_bytes()
            )
            for path in sorted((PROJECT_ROOT / "web/src").glob("**/*"))
            if path.is_file()
        }
    )
    entries.update(
        {
            f"{root}/schemas/{path.name}": path.read_bytes()
            for path in sorted((PROJECT_ROOT / "schemas").glob("*.schema.json"))
        }
    )
    entries[f"{root}/PKG-INFO"] = _metadata()
    return entries


def _write_sdist(path: Path, entries: dict[str, bytes] | None = None) -> None:
    with tarfile.open(path, "w:gz", format=tarfile.PAX_FORMAT) as archive:
        for name, content in sorted((entries or _sdist_entries()).items()):
            info = tarfile.TarInfo(name)
            info.mode = 0o644
            info.mtime = 1_700_000_000
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))


def _archives(tmp_path: Path) -> tuple[Path, Path]:
    wheel = tmp_path / "equity_risk_engine-0.0.0-py3-none-any.whl"
    sdist = tmp_path / "equity_risk_engine-0.0.0.tar.gz"
    _write_wheel(wheel)
    _write_sdist(sdist)
    return wheel, sdist


def test_lock_and_runtime_evidence_is_canonical_exact_and_non_sensitive() -> None:
    locks = qualify_project_locks(PROJECT_ROOT)
    runtime = capture_runtime_environment()

    assert locks.project_version == "0.0.0"
    assert locks.python_manager_version == "0.12.1"
    assert locks.node_version == "24.18.1"
    assert locks.npm_version == "11.16.0"
    assert tuple(item.relative_path for item in locks.files) == tuple(
        sorted(item.relative_path for item in locks.files)
    )
    assert runtime.standard_gil
    assert runtime.python_implementation == "CPython"
    assert runtime.python_version.startswith(("3.11.", "3.12.", "3.13.", "3.14."))
    assert dict(runtime.numerical_versions) == {
        "numpy": "2.4.6",
        "pyarrow": "25.0.0",
        "scipy": "1.17.1",
    }
    rendered = str(runtime.canonical_payload())
    assert str(Path.home()) not in rendered
    assert os.environ.get("USER", "value-not-present") not in rendered
    assert "hostname" not in rendered.casefold()
    assert parse_project_lock_evidence(locks.canonical_bytes()) == locks
    assert parse_runtime_environment_evidence(runtime.canonical_bytes()) == runtime


def test_qualification_cli_writes_exact_parser_consumable_canonical_bytes(
    tmp_path: Path,
) -> None:
    output = tmp_path / "runtime.json"
    completed = subprocess.run(
        (
            sys.executable,
            "-m",
            "equity_risk_engine.release.qualification",
            "runtime",
            "--output",
            str(output),
        ),
        cwd=PROJECT_ROOT,
        check=False,
        capture_output=True,
        timeout=60,
    )

    assert completed.returncode == 0, completed.stderr.decode("utf-8", errors="replace")
    content = output.read_bytes()
    assert content == parse_runtime_environment_evidence(content).canonical_bytes()


def test_lock_metadata_mismatch_fails_closed_without_mutating_source(tmp_path: Path) -> None:
    for name in (
        ".node-version",
        ".npmrc",
        ".python-version",
        ".python-versions",
        "package-lock.json",
        "package.json",
        "pyproject.toml",
        "uv.lock",
    ):
        shutil.copy2(PROJECT_ROOT / name, tmp_path / name)
    before = (tmp_path / "uv.lock").read_bytes()
    package = (tmp_path / "package.json").read_text(encoding="utf-8")
    (tmp_path / "package.json").write_text(package.replace('"0.0.0"', '"0.0.1"', 1))

    with pytest.raises(QualificationError, match="NODE_LOCK_MISMATCH"):
        qualify_project_locks(tmp_path)
    assert (tmp_path / "uv.lock").read_bytes() == before


def test_synthetic_distribution_pair_has_exact_deterministic_inventory(tmp_path: Path) -> None:
    wheel, sdist = _archives(tmp_path)
    locks, wheel_evidence, sdist_evidence = qualify_distribution_pair(
        project_root=PROJECT_ROOT,
        wheel_path=wheel,
        sdist_path=sdist,
    )
    second_wheel = inspect_distribution_archive(
        wheel,
        project_root=PROJECT_ROOT,
        kind=DistributionKind.WHEEL,
    )

    assert locks.project_version == wheel_evidence.metadata.version == "0.0.0"
    assert wheel_evidence.inventory_id == second_wheel.inventory_id
    assert wheel_evidence.archive_digest == second_wheel.archive_digest
    assert wheel_evidence.schema_digests == sdist_evidence.schema_digests
    assert len(wheel_evidence.schema_digests) == 37
    assert "release-manifest.v1.schema.json" in dict(wheel_evidence.schema_digests)
    assert any(
        item.relative_path.endswith("release/qualification.py") for item in wheel_evidence.files
    )
    assert parse_distribution_archive_evidence(wheel_evidence.canonical_bytes()) == wheel_evidence
    assert parse_distribution_archive_evidence(sdist_evidence.canonical_bytes()) == sdist_evidence

    extra_field = _decoded_evidence(wheel_evidence.canonical_bytes())
    extra_field["configured_pass"] = True

    unknown_kind = _decoded_evidence(wheel_evidence.canonical_bytes())
    unknown_kind["kind"] = "CONFIGURED_WHEEL"

    unordered_files = _decoded_evidence(wheel_evidence.canonical_bytes())
    cast(list[object], unordered_files["files"]).reverse()

    inventory_tamper = _decoded_evidence(wheel_evidence.canonical_bytes())
    inventory_tamper["inventory_id"] = "sha256-" + "f" * 64

    schema_tamper = _decoded_evidence(wheel_evidence.canonical_bytes())
    schema_rows = cast(list[list[object]], schema_tamper["schema_digests"])
    schema_rows[0][1] = "sha256-" + "f" * 64

    duplicate_schema_name = _decoded_evidence(wheel_evidence.canonical_bytes())
    duplicate_schema_rows = cast(list[list[object]], duplicate_schema_name["schema_digests"])
    duplicate_schema_rows.insert(1, [duplicate_schema_rows[0][0], "sha256-" + "f" * 64])

    for payload in (
        extra_field,
        unknown_kind,
        unordered_files,
        inventory_tamper,
        schema_tamper,
        duplicate_schema_name,
    ):
        with pytest.raises(QualificationError):
            parse_distribution_archive_evidence(_canonical_test_bytes(payload))


def test_synthetic_wheel_installs_to_an_explicit_temporary_target(tmp_path: Path) -> None:
    wheel, _ = _archives(tmp_path)
    target = tmp_path / "installed-wheel"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-deps",
            "--target",
            str(target),
            str(wheel),
        ],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    assert "Successfully installed equity-risk-engine-0.0.0" in completed.stdout
    script = """
import importlib.metadata
from pathlib import Path
from equity_risk_engine.release import ARTIFACT_FORMAT_REGISTRY, SUPPORTED_MATRIX_CONTRACT_ID
import equity_risk_engine.release.qualification as qualification
root = Path(qualification.__file__).resolve().parents[1] / "schemas"
assert len(list(root.glob("*.schema.json"))) == 37
assert len(ARTIFACT_FORMAT_REGISTRY) == 50
assert SUPPORTED_MATRIX_CONTRACT_ID.startswith("sha256-")
assert importlib.metadata.version("equity-risk-engine") == "0.0.0"
print(root)
"""
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(target)
    environment["PYTHONNOUSERSITE"] = "1"
    imported = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )
    assert str(target) in imported.stdout


def test_wheel_record_metadata_and_archive_member_attacks_fail_closed(tmp_path: Path) -> None:
    wheel, _ = _archives(tmp_path)
    entries = _wheel_entries()
    metadata_path = "equity_risk_engine-0.0.0.dist-info/METADATA"
    entries[metadata_path] = entries[metadata_path].replace(b"Version: 0.0.0", b"Version: 0.0.1")
    bad_metadata = tmp_path / "bad" / wheel.name
    bad_metadata.parent.mkdir()
    _write_wheel(bad_metadata, entries)
    with pytest.raises(QualificationError, match="WHEEL_RECORD_INVALID"):
        inspect_distribution_archive(
            bad_metadata,
            project_root=PROJECT_ROOT,
            kind=DistributionKind.WHEEL,
        )

    linked = tmp_path / "linked" / wheel.name
    linked.parent.mkdir()
    with zipfile.ZipFile(wheel) as source, zipfile.ZipFile(linked, "w") as target:
        for item in source.infolist():
            target.writestr(item, source.read(item))
        link = zipfile.ZipInfo("equity_risk_engine/linked.py")
        link.create_system = 3
        link.external_attr = 0o120777 << 16
        target.writestr(link, b"qualification.py")
    with pytest.raises(QualificationError, match="DISTRIBUTION_MEMBER_UNSAFE"):
        inspect_distribution_archive(
            linked,
            project_root=PROJECT_ROOT,
            kind=DistributionKind.WHEEL,
        )

    traversal = tmp_path / "traversal" / "equity_risk_engine-0.0.0.tar.gz"
    traversal.parent.mkdir()
    with tarfile.open(traversal, "w:gz") as archive:
        info = tarfile.TarInfo("../outside")
        info.size = 1
        archive.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(QualificationError, match="DISTRIBUTION_PATH_INVALID"):
        inspect_distribution_archive(
            traversal,
            project_root=PROJECT_ROOT,
            kind=DistributionKind.SDIST,
        )


def test_dashboard_assets_are_exact_offline_and_source_map_free(tmp_path: Path) -> None:
    evidence = inspect_dashboard_assets((PROJECT_ROOT / "web/dist").resolve())
    assert {item.relative_path for item in evidence.files} == {
        "assets/index-C08VMYs3.js",
        "assets/index-hUfYHGQr.css",
        "index.html",
    }
    assert parse_dashboard_asset_evidence(evidence.canonical_bytes()) == evidence

    copied = tmp_path / "dist"
    shutil.copytree(PROJECT_ROOT / "web/dist", copied)
    javascript = next((copied / "assets").glob("*.js"))
    javascript.write_bytes(javascript.read_bytes() + b"\n//# sourceMappingURL=app.js.map")
    with pytest.raises(QualificationError, match="DASHBOARD_EXTERNAL_RESOURCE_PROHIBITED"):
        inspect_dashboard_assets(copied)


def _cell_record(
    cell_id: str,
    status: EvidenceStatus = EvidenceStatus.PASSED,
) -> MatrixCellEvidence:
    return MatrixCellEvidence(
        cell_id=cell_id,
        status=status,
        result_digest="sha256-" + "a" * 64,
        execution_environment_id="qualified-hosted-runner-v1",
        command_id="release-quality-gates-v1",
        duration_seconds=1,
        retained=True,
    )


def _passed_matrix() -> SupportedMatrixEvidence:
    return SupportedMatrixEvidence(
        tuple(_cell_record(cell.cell_id) for cell in SUPPORTED_PYTHON_MATRIX)
        + (_cell_record(NODE_BROWSER_MATRIX_CELL.cell_id),)
    )


def test_matrix_contract_is_exact_and_configuration_is_never_execution_evidence() -> None:
    assert len(SUPPORTED_PYTHON_MATRIX) == 8
    assert {(cell.operating_system, cell.architecture) for cell in SUPPORTED_PYTHON_MATRIX} == {
        ("Darwin", "arm64"),
        ("Linux", "x86_64"),
    }
    assert {cell.python_version for cell in SUPPORTED_PYTHON_MATRIX} == {
        "3.11",
        "3.12",
        "3.13",
        "3.14",
    }
    assert SUPPORTED_MATRIX_CONTRACT_ID.startswith("sha256-")
    assert NODE_BROWSER_MATRIX_CELL.playwright_version == "1.62.1"

    configured_only = SupportedMatrixEvidence(())
    assert not configured_only.eligible
    assert len(configured_only.missing_cell_ids) == 9
    with pytest.raises(QualificationError, match="SUPPORTED_MATRIX_INCOMPLETE"):
        configured_only.require_eligible()

    records = tuple(_cell_record(cell.cell_id) for cell in SUPPORTED_PYTHON_MATRIX) + (
        _cell_record(NODE_BROWSER_MATRIX_CELL.cell_id),
    )
    passed = SupportedMatrixEvidence(records)
    assert passed.eligible
    assert passed.require_eligible() is passed
    assert (
        passed.canonical_bytes()
        == SupportedMatrixEvidence(tuple(reversed(records))).canonical_bytes()
    )
    assert parse_supported_matrix_evidence(passed.canonical_bytes()) == passed

    failed = SupportedMatrixEvidence(
        tuple(
            _cell_record(record.cell_id, EvidenceStatus.FAILED)
            if record.cell_id == SUPPORTED_PYTHON_MATRIX[0].cell_id
            else record
            for record in records
        )
    )
    assert not failed.eligible


def test_matrix_rejects_duplicate_and_unknown_cells() -> None:
    record = _cell_record(SUPPORTED_PYTHON_MATRIX[0].cell_id)
    with pytest.raises(QualificationError, match="MATRIX_EVIDENCE_DUPLICATE"):
        SupportedMatrixEvidence((record, record))
    with pytest.raises(QualificationError, match="MATRIX_CELL_UNKNOWN"):
        MatrixCellEvidence(
            cell_id="configured-but-unsupported",
            status=EvidenceStatus.PASSED,
            result_digest="sha256-" + "a" * 64,
            execution_environment_id="hosted",
            command_id="gates",
            duration_seconds=0,
            retained=True,
        )


def test_strict_parsers_reject_non_bytes_duplicate_nonfinite_and_noncanonical_json() -> None:
    locks = qualify_project_locks(PROJECT_ROOT).canonical_bytes()
    matrix = _passed_matrix().canonical_bytes()
    duplicate = locks.replace(
        b"{",
        b'{"project_name":"equity-risk-engine",',
        1,
    )
    nonfinite = matrix.replace(b'"duration_seconds":1.0', b'"duration_seconds":NaN', 1)
    overflowing = matrix.replace(b'"duration_seconds":1.0', b'"duration_seconds":1e400', 1)
    assert duplicate != locks
    assert nonfinite != matrix
    assert overflowing != matrix

    with pytest.raises(QualificationError, match="QUALIFICATION_JSON_INVALID"):
        parse_project_lock_evidence(cast(bytes, bytearray(locks)))
    for content in (b"\xff", locks.decode("utf-8").encode("utf-16"), duplicate):
        with pytest.raises(QualificationError, match="QUALIFICATION_JSON_INVALID"):
            parse_project_lock_evidence(content)
    for content in (nonfinite, overflowing):
        with pytest.raises(QualificationError, match="QUALIFICATION_JSON_INVALID"):
            parse_supported_matrix_evidence(content)
    for parser, content in (
        (parse_project_lock_evidence, locks),
        (parse_supported_matrix_evidence, matrix),
    ):
        with pytest.raises(QualificationError, match="NOT_CANONICAL"):
            parser(content + b"\n")


def test_lock_runtime_and_dashboard_parsers_reject_closed_shape_and_identity_attacks() -> None:
    locks = qualify_project_locks(PROJECT_ROOT)
    runtime = capture_runtime_environment()
    dashboard = inspect_dashboard_assets((PROJECT_ROOT / "web/dist").resolve())

    lock_extra = _decoded_evidence(locks.canonical_bytes())
    lock_extra["self_declared_pass"] = True

    lock_duplicate_file = _decoded_evidence(locks.canonical_bytes())
    lock_files = cast(list[object], lock_duplicate_file["files"])
    lock_files.append(lock_files[0])

    lock_id = _decoded_evidence(locks.canonical_bytes())
    lock_id["lock_evidence_id"] = "sha256-" + "f" * 64

    for payload in (lock_extra, lock_duplicate_file, lock_id):
        with pytest.raises(QualificationError):
            parse_project_lock_evidence(_canonical_test_bytes(payload))

    runtime_private_field = _decoded_evidence(runtime.canonical_bytes())
    runtime_blas = cast(dict[str, object], runtime_private_field["blas"])
    runtime_blas["hostname"] = "configured-runner"

    runtime_gil = _decoded_evidence(runtime.canonical_bytes())
    runtime_gil["standard_gil"] = False

    runtime_id = _decoded_evidence(runtime.canonical_bytes())
    runtime_id["environment_id"] = "sha256-" + "f" * 64

    runtime_cache_tag = _decoded_evidence(runtime.canonical_bytes())
    runtime_cache_tag["python_cache_tag"] = "cpython-999"

    for payload in (runtime_private_field, runtime_gil, runtime_id, runtime_cache_tag):
        with pytest.raises(QualificationError):
            parse_runtime_environment_evidence(_canonical_test_bytes(payload))

    dashboard_policy = _decoded_evidence(dashboard.canonical_bytes())
    dashboard_policy["network_policy"] = "REMOTE_RESOURCES_ALLOWED"

    dashboard_duplicate = _decoded_evidence(dashboard.canonical_bytes())
    dashboard_files = cast(list[object], dashboard_duplicate["files"])
    dashboard_files.append(dashboard_files[0])

    dashboard_id = _decoded_evidence(dashboard.canonical_bytes())
    dashboard_id["asset_evidence_id"] = "sha256-" + "f" * 64

    dashboard_nested_asset = _decoded_evidence(dashboard.canonical_bytes())
    nested_files = cast(list[dict[str, object]], dashboard_nested_asset["files"])
    asset = next(item for item in nested_files if item["relative_path"] != "index.html")
    asset["relative_path"] = "assets/nested/app.js"

    for payload in (
        dashboard_policy,
        dashboard_duplicate,
        dashboard_id,
        dashboard_nested_asset,
    ):
        with pytest.raises(QualificationError):
            parse_dashboard_asset_evidence(_canonical_test_bytes(payload))


def test_matrix_parser_requires_exact_complete_retained_passed_inventory() -> None:
    passed = _passed_matrix()

    missing = _decoded_evidence(passed.canonical_bytes())
    cast(list[object], missing["records"]).pop()

    failed = _decoded_evidence(passed.canonical_bytes())
    failed_rows = cast(list[dict[str, object]], failed["records"])
    failed_rows[0] = _cell_record(
        cast(str, failed_rows[0]["cell_id"]),
        EvidenceStatus.FAILED,
    ).canonical_payload()

    unretained = _decoded_evidence(passed.canonical_bytes())
    unretained_rows = cast(list[dict[str, object]], unretained["records"])
    original = unretained_rows[0]
    unretained_rows[0] = MatrixCellEvidence(
        cell_id=original["cell_id"],
        status=EvidenceStatus.PASSED,
        result_digest=original["result_digest"],
        execution_environment_id=original["execution_environment_id"],
        command_id=original["command_id"],
        duration_seconds=original["duration_seconds"],
        retained=False,
    ).canonical_payload()

    unknown_status = _decoded_evidence(passed.canonical_bytes())
    unknown_rows = cast(list[dict[str, object]], unknown_status["records"])
    unknown_rows[0]["status"] = "CONFIGURED_ONLY"

    nested_id = _decoded_evidence(passed.canonical_bytes())
    nested_rows = cast(list[dict[str, object]], nested_id["records"])
    nested_rows[0]["cell_evidence_id"] = "sha256-" + "f" * 64

    wrong_contract = _decoded_evidence(passed.canonical_bytes())
    wrong_contract["contract_identity"] = "sha256-" + "f" * 64

    reordered = _decoded_evidence(passed.canonical_bytes())
    cast(list[object], reordered["records"]).reverse()

    for payload in (
        missing,
        failed,
        unretained,
        unknown_status,
        nested_id,
        wrong_contract,
        reordered,
    ):
        with pytest.raises(QualificationError):
            parse_supported_matrix_evidence(_canonical_test_bytes(payload))


def test_public_exports_remain_typed() -> None:
    assert SUPPORTED_MATRIX_CONTRACT_ID.startswith("sha256-")
