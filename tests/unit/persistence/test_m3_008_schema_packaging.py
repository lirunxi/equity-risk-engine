"""M3-008 wheel force-include and installed-schema lookup canary."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import cast

EXPECTED_V1_SCHEMAS = {
    "contribution.v1.schema.json",
    "diagnostics.v1.schema.json",
    "model-result.v1.schema.json",
    "report-context.v1.schema.json",
    "report-reconciliation.v1.schema.json",
    "retail-analytics.v1.schema.json",
    "retail-correlation.v1.schema.json",
    "retail-holding.v1.schema.json",
    "retail-result-context.v1.schema.json",
    "risk-summary.v1.schema.json",
    "scenario-pnl.v1.schema.json",
    "tail-scenario-position.v1.schema.json",
    "tail-scenario.v1.schema.json",
}

EXPECTED_V2_SCHEMAS = {
    "conditional-volatility-fit.v2.schema.json",
    "conditional-volatility-state.v2.schema.json",
    "contribution.v2.schema.json",
    "diagnostics.v2.schema.json",
    "fitted-model.v2.schema.json",
    "model-result.v2.schema.json",
    "risk-summary.v2.schema.json",
    "scenario-factor-state.v2.schema.json",
    "scenario-pnl.v2.schema.json",
    "student-t-profile.v2.schema.json",
    "tail-cluster.v2.schema.json",
    "tail-scenario-position.v2.schema.json",
    "tail-scenario.v2.schema.json",
}

EXPECTED_M6_SCHEMAS = {
    "backtest-evaluation.v2.schema.json",
    "backtest-evidence.v2.schema.json",
    "backtest-forecast.v2.schema.json",
    "backtest-protocol.v2.schema.json",
    "backtest-realization.v2.schema.json",
    "dashboard-source-join.v2.schema.json",
    "model-governance-record.v2.schema.json",
    "promotion-assessment.v2.schema.json",
    "report-context.v2.schema.json",
    "report-reconciliation.v2.schema.json",
}

EXPECTED_M7_SCHEMAS = {"release-manifest.v1.schema.json"}

EXPECTED_SCHEMAS = (
    EXPECTED_V1_SCHEMAS | EXPECTED_V2_SCHEMAS | EXPECTED_M6_SCHEMAS | EXPECTED_M7_SCHEMAS
)


def test_force_included_schemas_are_discoverable_from_a_staged_package(tmp_path: Path) -> None:
    repository = Path(__file__).resolve().parents[3]
    configuration = tomllib.loads((repository / "pyproject.toml").read_text(encoding="utf-8"))
    wheel = cast(
        dict[str, object],
        configuration["tool"]["hatch"]["build"]["targets"]["wheel"],
    )
    assert wheel["force-include"] == {"schemas": "equity_risk_engine/schemas"}
    assert {path.name for path in (repository / "schemas").glob("*.json")} == EXPECTED_SCHEMAS

    staged = tmp_path / "staged"
    shutil.copytree(repository / "src" / "equity_risk_engine", staged / "equity_risk_engine")
    shutil.copytree(repository / "schemas", staged / "equity_risk_engine" / "schemas")
    script = """
import json
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from equity_risk_engine.persistence import risk_artifacts

root = risk_artifacts._schema_root()
names = sorted(path.name for path in root.glob("*.json"))
for path in root.glob("*.json"):
    json.loads(path.read_text(encoding="utf-8"))
print(root)
print("\\n".join(names))
"""
    environment = os.environ.copy()
    environment["PYTHONNOUSERSITE"] = "1"
    completed = subprocess.run(
        [sys.executable, "-c", script, str(staged)],
        cwd=tmp_path,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )
    lines = completed.stdout.splitlines()
    assert Path(lines[0]) == staged / "equity_risk_engine" / "schemas"
    assert set(lines[1:]) == EXPECTED_SCHEMAS
