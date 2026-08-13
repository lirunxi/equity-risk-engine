"""Deliberately enabled M4-008 exact four-worker benchmark campaign."""

from __future__ import annotations

import os
from pathlib import Path
from typing import cast

import pytest

from equity_risk_engine.testing.m4_reference_benchmark import (
    M4_REFERENCE_BENCHMARK_POLICY_ID,
    run_benchmark_campaign,
)

_ENABLE_ENV = "EQUITY_RISK_ENGINE_RUN_M4_REFERENCE_CAMPAIGN"
_OUTPUT_ENV = "EQUITY_RISK_ENGINE_M4_REFERENCE_OUTPUT_DIRECTORY"


@pytest.mark.statistical
@pytest.mark.slow
@pytest.mark.skipif(
    os.environ.get(_ENABLE_ENV) != "1",
    reason=f"set {_ENABLE_ENV}=1 and {_OUTPUT_ENV} to a new /tmp path",
)
def test_exact_m4_reference_campaign_passes_one_warmup_and_three_cold_runs() -> None:
    raw_output = os.environ.get(_OUTPUT_ENV)
    if not raw_output:
        pytest.fail(f"{_OUTPUT_ENV} must name a new absolute /tmp campaign directory")

    report = run_benchmark_campaign(
        output_directory=Path(raw_output),
        worker_count=4,
        repetitions=3,
    )
    warmup = cast(dict[str, object], report["warmup"])
    measured = cast(list[dict[str, object]], report["measured_runs"])
    summaries = tuple(cast(dict[str, object], row["child_summary"]) for row in measured)

    assert report["accepted"] is True
    assert report["policy_id"] == M4_REFERENCE_BENCHMARK_POLICY_ID
    assert warmup["accepted"] is True
    assert warmup["worker_count"] == 4
    assert len(measured) == 3
    assert all(row["accepted"] is True and row["worker_count"] == 4 for row in measured)
    assert len({summary["checksum_manifest_hash"] for summary in summaries}) == 1
