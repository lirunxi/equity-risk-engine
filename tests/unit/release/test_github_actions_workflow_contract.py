"""GitHub Actions context-availability and runner-path contracts."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, cast

import pytest
from ruamel.yaml import YAML

WORKFLOW_DIRECTORY = Path(__file__).resolve().parents[3] / ".github/workflows"
WORKFLOW_PATHS = (
    WORKFLOW_DIRECTORY / "quality.yml",
    WORKFLOW_DIRECTORY / "release-evidence.yml",
)
RUNNER_EXPRESSION = re.compile(r"\$\{\{\s*runner\.", re.ASCII)
RUNNER_PATH_EXPORT = re.compile(
    r'^echo "([A-Z_]+)=\$\{RUNNER_TEMP\}(/[^\"]+)" >> "\$\{GITHUB_ENV\}"$',
    re.ASCII,
)
EXPECTED_RUNNER_PATHS = {
    "quality.yml": {
        "python": {
            "MPLCONFIGDIR": "/matplotlib",
            "UV_CACHE_DIR": "/uv-cache",
        },
        "node-and-browsers": {
            "PLAYWRIGHT_BROWSERS_PATH": "/playwright-browsers",
        },
    },
    "release-evidence.yml": {
        "distributions": {"UV_CACHE_DIR": "/uv-cache"},
        "python-matrix": {
            "MPLCONFIGDIR": "/matplotlib",
            "UV_CACHE_DIR": "/uv-cache",
        },
        "node-browser": {
            "PLAYWRIGHT_BROWSERS_PATH": "/playwright-browsers",
            "UV_CACHE_DIR": "/uv-cache",
        },
        "supply-chain": {"UV_CACHE_DIR": "/uv-cache"},
        "retain-evidence": {"UV_CACHE_DIR": "/uv-cache"},
    },
}


def _workflow(path: Path) -> dict[str, Any]:
    loaded = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return cast(dict[str, Any], loaded)


def _runner_path_exports(job: dict[str, Any]) -> dict[str, str]:
    steps = cast(list[dict[str, Any]], job["steps"])
    assert steps[0]["name"] == "Configure runner-local paths"
    assert steps[0]["shell"] == "bash"
    exports: dict[str, str] = {}
    for line in cast(str, steps[0]["run"]).splitlines():
        match = RUNNER_PATH_EXPORT.fullmatch(line.strip())
        assert match is not None, line
        name, suffix = match.groups()
        exports[name] = suffix
    return exports


@pytest.mark.parametrize("path", WORKFLOW_PATHS, ids=lambda path: path.name)
def test_runner_context_is_not_used_before_step_execution(path: Path) -> None:
    """The runner context is unavailable in job-level environment mappings."""
    workflow = _workflow(path)
    for job_name, raw_job in cast(dict[str, dict[str, Any]], workflow["jobs"]).items():
        pre_step_contract = {key: value for key, value in raw_job.items() if key != "steps"}
        assert RUNNER_EXPRESSION.search(repr(pre_step_contract)) is None, job_name


@pytest.mark.parametrize("path", WORKFLOW_PATHS, ids=lambda path: path.name)
def test_runner_local_paths_are_exported_before_any_action(path: Path) -> None:
    workflow = _workflow(path)
    jobs = cast(dict[str, dict[str, Any]], workflow["jobs"])
    expected = EXPECTED_RUNNER_PATHS[path.name]
    assert set(jobs) == set(expected)
    for job_name, expected_exports in expected.items():
        assert _runner_path_exports(jobs[job_name]) == expected_exports
