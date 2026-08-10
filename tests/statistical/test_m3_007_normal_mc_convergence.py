"""Slow fixed-ladder M3-007 release evidence; included in ordinary full pytest."""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest

from equity_risk_engine.testing.normal_mc_convergence import (
    run_normal_mc_convergence_fixture,
)


@pytest.mark.statistical
@pytest.mark.slow
def test_fixed_normal_mc_ladder_exactly_replays_canonical_fixture() -> None:
    expected = cast(
        dict[str, object],
        json.loads(
            Path("tests/fixtures/m3_007_normal_mc_convergence.v1.json").read_text(encoding="utf-8")
        ),
    )
    observed = run_normal_mc_convergence_fixture().canonical_payload()

    assert observed == expected
    assert observed["algorithm_id"] == "NORMAL_MC_ANALYTICAL_CONVERGENCE_V1"
    assert observed["evidence_hash"] == expected["evidence_hash"]
