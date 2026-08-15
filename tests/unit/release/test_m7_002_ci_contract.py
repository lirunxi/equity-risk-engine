"""Focused M7-002 manual release-evidence workflow contract tests."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, cast

from ruamel.yaml import YAML

from equity_risk_engine.release import (
    NODE_BROWSER_MATRIX_CELL,
    SUPPORTED_PYTHON_MATRIX,
    SupportedMatrixEvidence,
)

WORKFLOW_PATH = Path(__file__).resolve().parents[3] / ".github/workflows/release-evidence.yml"
ACTION_SHA = re.compile(r"^[^@]+@[0-9a-f]{40}$", re.ASCII)


def _workflow() -> dict[str, Any]:
    loaded = YAML(typ="safe").load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return cast(dict[str, Any], loaded)


def _run_text(job: dict[str, Any]) -> str:
    return "\n".join(
        cast(str, step["run"])
        for step in cast(list[dict[str, object]], job["steps"])
        if "run" in step
    )


def test_workflow_is_manual_read_only_and_every_action_is_immutably_pinned() -> None:
    workflow = _workflow()
    dispatch = workflow["on"]["workflow_dispatch"]
    assert set(dispatch) == {"inputs"}
    assert set(dispatch["inputs"]) == {"release_version", "release_tag", "source_commit"}
    assert all(
        definition["required"] is True and definition["type"] == "string"
        for definition in dispatch["inputs"].values()
    )
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["cancel-in-progress"] is False

    actions = [
        cast(str, step["uses"])
        for job in workflow["jobs"].values()
        for step in job["steps"]
        if "uses" in step
    ]
    assert actions
    assert all(ACTION_SHA.fullmatch(action) is not None for action in actions)
    assert {action.split("@", maxsplit=1)[0] for action in actions} == {
        "actions/checkout",
        "actions/download-artifact",
        "actions/setup-node",
        "actions/setup-python",
        "actions/upload-artifact",
    }
    checkout_steps = [
        step
        for job in workflow["jobs"].values()
        for step in job["steps"]
        if cast(str, step.get("uses", "")).startswith("actions/checkout@")
    ]
    assert checkout_steps
    assert all(step["with"]["ref"] == "${{ inputs.source_commit }}" for step in checkout_steps)
    assert all(step["with"]["fetch-depth"] == 0 for step in checkout_steps)
    assert all(step["with"]["fetch-tags"] is True for step in checkout_steps)


def test_python_matrix_is_exactly_the_supported_eight_standard_gil_cells() -> None:
    workflow = _workflow()
    matrix = workflow["jobs"]["python-matrix"]["strategy"]["matrix"]
    assert matrix == {
        "os": ["macos-15", "ubuntu-24.04"],
        "python-version": ["3.11", "3.12", "3.13", "3.14"],
    }
    configured = {
        (
            "Darwin" if os_name == "macos-15" else "Linux",
            "arm64" if os_name == "macos-15" else "x86_64",
            python_version,
        )
        for os_name in matrix["os"]
        for python_version in matrix["python-version"]
    }
    assert configured == {
        (cell.operating_system, cell.architecture, cell.python_version)
        for cell in SUPPORTED_PYTHON_MATRIX
    }

    run = _run_text(workflow["jobs"]["python-matrix"])
    assert "uv export --locked --all-groups --no-emit-project" in run
    assert "--require-hashes" in run
    assert "${DISTRIBUTION_BASENAME}-py3-none-any.whl" in run
    assert 'uv pip check --python "${RUNNER_TEMP}/release-environment/bin/python"' in run
    assert '"${RUNNER_TEMP}/release-environment/bin/python" -m pip check' not in run
    assert '"${RUNNER_TEMP}/release-environment/bin/ruff" check .' in run
    assert '"${RUNNER_TEMP}/release-environment/bin/ruff" format --check .' in run
    assert '"${RUNNER_TEMP}/release-environment/bin/mypy"' in run
    assert "--ignore=tests/statistical --cov=equity_risk_engine" in run
    assert '"${RUNNER_TEMP}/release-environment/bin/pytest" tests/statistical' in run
    assert run.index("tests/statistical") < run.index("matrix-cell")


def test_distribution_job_rebuilds_inspects_and_clean_installs_exact_artifacts() -> None:
    job = _workflow()["jobs"]["distributions"]
    run = _run_text(job)
    assert job["runs-on"] == "ubuntu-24.04"
    assert run.count("uv build --no-sources --out-dir") == 2
    assert "SOURCE_DATE_EPOCH" in run
    assert "uv build --wheel" in run
    assert run.count("cmp ") == 3
    assert "release.qualification distributions" in run
    assert "--require-hashes" in run
    assert "--no-deps" in run
    assert "importlib.metadata.version" in run
    assert 'os.environ[\n    "REQUESTED_RELEASE_VERSION"\n]' in run
    assert 'len(tuple(root.glob("*.schema.json"))) == 37' in run
    assert "len(ARTIFACT_FORMAT_REGISTRY) == 50" in run
    assert "git diff --exit-code -- pyproject.toml uv.lock package.json package-lock.json" in run

    uploads = {
        step["with"]["name"]: step
        for step in job["steps"]
        if cast(str, step.get("uses", "")).startswith("actions/upload-artifact@")
    }
    assert set(uploads) == {"release-distributions", "release-distributions-build-b"}
    assert "${{ runner.temp }}/dist-a/*" in uploads["release-distributions"]["with"]["path"]
    assert uploads["release-distributions-build-b"]["with"]["path"] == (
        "${{ runner.temp }}/dist-b/*"
    )
    assert run.count('"dist-a/${DISTRIBUTION_BASENAME}') == 2
    assert run.count('"dist-b/${DISTRIBUTION_BASENAME}') == 2


def test_node_browser_job_is_one_exact_linux_cell_and_builds_without_a_cdn() -> None:
    job = _workflow()["jobs"]["node-browser"]
    run = _run_text(job)
    assert job["runs-on"] == "ubuntu-24.04"
    assert NODE_BROWSER_MATRIX_CELL.cell_id in run
    assert "v${NODE_VERSION}" in run
    assert "${NPM_VERSION}" in run
    assert "npm ci" in run
    assert "playwright install --with-deps chromium firefox webkit" in run
    assert "{chromium,firefox,webkit}" in run
    assert "npm run check:web" in run
    assert "release.qualification dashboard" in run
    assert run.index("npm run check:web") < run.index("matrix-cell")


def test_release_identity_inputs_bind_commit_version_tag_and_every_distribution_path() -> None:
    workflow = _workflow()
    text = WORKFLOW_PATH.read_text(encoding="utf-8")
    distribution_job = workflow["jobs"]["distributions"]
    run = _run_text(distribution_job)

    assert "0.0.0" not in text
    assert workflow["env"]["REQUESTED_RELEASE_VERSION"] == "${{ inputs.release_version }}"
    assert workflow["env"]["REQUESTED_RELEASE_TAG"] == "${{ inputs.release_tag }}"
    assert workflow["env"]["REQUESTED_SOURCE_COMMIT"] == "${{ inputs.source_commit }}"
    assert "^[0-9a-f]{40}$" in run
    assert r"^1\.0\.0rc[1-9][0-9]*$" in run
    assert 'expected_tag="v1.0.0-rc.${candidate_number}"' in run
    assert 'test "${REQUESTED_RELEASE_TAG}" = "${expected_tag}"' in run
    assert 'test "$(git rev-parse HEAD)" = "${REQUESTED_SOURCE_COMMIT}"' in run
    assert "refs/tags/${REQUESTED_RELEASE_TAG}" in run
    assert 'test "${metadata_version}" = "${REQUESTED_RELEASE_VERSION}"' in run
    assert "sed -E 's/[-_.]+/_/g'" in run
    assert 'distribution_basename="${distribution_name}-${metadata_version}"' in run
    assert 'Path(os.environ["RUNNER_TEMP"]) / "release-identity.json"' in run
    assert "${{ runner.temp }}/release-identity.json" in WORKFLOW_PATH.read_text(encoding="utf-8")
    assert run.count("${DISTRIBUTION_BASENAME}-py3-none-any.whl") >= 6
    assert run.count("${DISTRIBUTION_BASENAME}.tar.gz") >= 4

    assert distribution_job["outputs"]["distribution-basename"] == (
        "${{ steps.release-identity.outputs.distribution_basename }}"
    )
    for job_name in ("python-matrix", "node-browser"):
        job = workflow["jobs"][job_name]
        assert job["env"]["DISTRIBUTION_BASENAME"] == (
            "${{ needs.distributions.outputs.distribution-basename }}"
        )
        assert "${DISTRIBUTION_BASENAME}-py3-none-any.whl" in _run_text(job)


def test_supply_chain_evidence_is_regenerated_from_both_frozen_locks() -> None:
    run = _run_text(_workflow()["jobs"]["supply-chain"])
    assert "uv lock --check" in run
    assert "uv sync --locked --all-groups --no-editable" in run
    assert "pip-audit --format=json" in run
    assert "pip-licenses --format=json" in run
    assert "--format cyclonedx1.5" in run
    assert "npm audit --audit-level=moderate --json" in run
    assert "npm audit signatures --min-release-age=0 --json" in run
    assert "npm sbom --sbom-format cyclonedx" in run
    assert "npm ls --all" in run


def test_workflow_configuration_never_counts_as_passed_execution_evidence() -> None:
    workflow = _workflow()
    final = workflow["jobs"]["retain-evidence"]
    assert set(final["needs"]) == {
        "distributions",
        "node-browser",
        "python-matrix",
        "supply-chain",
    }
    final_run = _run_text(final)
    assert "pattern: python-cell-*" in WORKFLOW_PATH.read_text(encoding="utf-8")
    assert "release.qualification matrix" in final_run
    assert "checksums.sha256" in final_run
    assert "find . -type l -exec false" in final_run
    assert not SupportedMatrixEvidence(()).eligible

    distribution_downloads = {
        step["with"]["name"]: step["with"]["path"]
        for step in final["steps"]
        if cast(str, step.get("uses", "")).startswith("actions/download-artifact@")
        and cast(str, step["with"].get("name", "")).startswith("release-distributions")
    }
    assert distribution_downloads == {
        "release-distributions": "${{ runner.temp }}/release-evidence/distributions/build-a",
        "release-distributions-build-b": (
            "${{ runner.temp }}/release-evidence/distributions/build-b"
        ),
    }

    for job_name in ("python-matrix", "node-browser"):
        steps = workflow["jobs"][job_name]["steps"]
        upload = next(step for step in steps if step.get("uses", "").startswith("actions/upload"))
        assert upload["if"] == "always()"
        assert upload["with"]["if-no-files-found"] == "warn"
    final_upload = next(
        step for step in final["steps"] if step.get("uses", "").startswith("actions/upload")
    )
    assert final_upload["with"]["if-no-files-found"] == "error"
