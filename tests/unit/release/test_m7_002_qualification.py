"""Focused M7-002 distribution, lock, runtime, asset, and matrix evidence tests."""

from __future__ import annotations

import base64
import csv
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from hashlib import sha256
from pathlib import Path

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

PROJECT_ROOT = Path(__file__).resolve().parents[3]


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
        "assets/index-CtSWAqu3.js",
        "assets/index-hUfYHGQr.css",
        "index.html",
    }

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


def test_public_exports_remain_typed() -> None:
    assert SUPPORTED_MATRIX_CONTRACT_ID.startswith("sha256-")
