"""Focused M6-008 deterministic dual-source reviewer report evidence."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from equity_risk_engine.api.contracts import ExactAttemptReader
from equity_risk_engine.persistence.advanced_risk_artifacts import _validate_json_schema
from equity_risk_engine.persistence.contracts import (
    ArtifactFile,
    SealedPackage,
    read_sealed_artifact,
)
from equity_risk_engine.presentation.joined_dashboard import (
    BacktestDashboardSource,
    PersistenceJoinedBacktestReader,
)
from equity_risk_engine.reporting.joined_reviewer_report import (
    JOINED_REPORT_CONTEXT_PATH,
    JOINED_REPORT_HTML_PATH,
    JOINED_REPORT_RECONCILIATION_PATH,
    DeterministicJoinedReviewerReportRenderer,
    JoinedReviewerReportError,
    validate_joined_reviewer_report,
)
from tests.unit.presentation.m6_008_sealed_graph_fixture import build_real_joined_graph
from tests.unit.presentation.test_m6_008_joined_dashboard import joined_fixture

_TIME = datetime(2026, 8, 14, 20, 0, tzinfo=UTC)


class _AttemptReader:
    def __init__(self, package: SealedPackage) -> None:
        self.package = package

    def read(self, attempt_id: object) -> SealedPackage:
        if attempt_id != self.package.attempt_id:
            raise ValueError("unknown exact attempt")
        return self.package


class _BacktestReader:
    def __init__(self, source: BacktestDashboardSource) -> None:
        self.source = source

    def read_projection(self, package: SealedPackage) -> BacktestDashboardSource:
        if package != self.source.evidence_package:
            raise ValueError("unknown exact evidence")
        return self.source


def _renderer() -> tuple[
    DeterministicJoinedReviewerReportRenderer,
    BacktestDashboardSource,
    SealedPackage,
    _AttemptReader,
    _BacktestReader,
]:
    source, current = joined_fixture()
    attempts = iter(
        (
            "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
            "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
        )
    )
    attempt_reader = _AttemptReader(current)
    backtest_reader = _BacktestReader(source)
    return (
        DeterministicJoinedReviewerReportRenderer(
            attempt_reader=attempt_reader,
            backtest_reader=backtest_reader,
            reporting_code_source_id="m6-008-report-v2",
            dependency_lock_id="uv-lock-2026-08-08-v1",
            numerical_execution_profile_id="cpython-3.13-arm64-macos-v1",
            attempt_id_factory=lambda: next(attempts),
            clock=lambda: _TIME,
        ),
        source,
        current,
        attempt_reader,
        backtest_reader,
    )


def _artifacts(package: SealedPackage) -> dict[str, bytes]:
    return {
        path: read_sealed_artifact(package, path)
        for path in (
            JOINED_REPORT_CONTEXT_PATH,
            JOINED_REPORT_HTML_PATH,
            JOINED_REPORT_RECONCILIATION_PATH,
        )
    }


def test_retry_artifacts_are_identical_dual_source_and_attempt_time_free() -> None:
    renderer, source, current, attempt_reader, backtest_reader = _renderer()
    first = renderer.render(source.evidence_package)
    second = renderer.render(source.evidence_package)
    validated = validate_joined_reviewer_report(
        first,
        source.evidence_package,
        attempt_reader=attempt_reader,
        backtest_reader=backtest_reader,
    )

    assert first.attempt_id != second.attempt_id
    assert first.calculation_id == second.calculation_id
    assert _artifacts(first) == _artifacts(second)
    assert validated.current_risk_package == current
    assert validated.evidence_package == source.evidence_package
    aliases = {row["source_alias"] for row in validated.reconciliation}
    assert aliases == {"CURRENT_RISK", "BACKTEST"}
    assert validated.html.count(b'data-report-value="true"') == len(validated.reconciliation)
    for content in _artifacts(first).values():
        assert first.attempt_id.encode() not in content
        assert second.attempt_id.encode() not in content
        assert b"2026-08-14T20:00:00" not in content


def test_v2_context_reconciliation_and_html_are_closed_safe_and_schema_valid() -> None:
    renderer, source, _, attempt_reader, backtest_reader = _renderer()
    report = renderer.render(source.evidence_package)
    validated = validate_joined_reviewer_report(
        report,
        source.evidence_package,
        attempt_reader=attempt_reader,
        backtest_reader=backtest_reader,
    )
    root = Path(__file__).resolve().parents[3]
    context_schema = json.loads((root / "schemas/report-context.v2.schema.json").read_text())
    reconciliation_schema = json.loads(
        (root / "schemas/report-reconciliation.v2.schema.json").read_text()
    )

    _validate_json_schema(validated.context, context_schema, field="report-context")
    _validate_json_schema(
        list(validated.reconciliation),
        reconciliation_schema,
        field="report-reconciliation",
    )
    html = validated.html.decode("utf-8")
    assert "script-src 'none'" in html
    assert "connect-src 'none'" in html
    assert "<script" not in html.lower()
    assert "http://" not in html.lower()
    assert "https://" not in html.lower()
    assert "localstorage" not in html.lower()
    assert "sessionstorage" not in html.lower()
    assert "Backtest Ten Session Cohorts" in html
    assert "COHORT_EVIDENCE_NOT_AVAILABLE" in html
    assert "WATCH" in html


def test_real_sealed_graph_report_retains_d147_partitioned_source_paths() -> None:
    evidence, _, packages = build_real_joined_graph()
    attempt_reader = ExactAttemptReader(packages)
    backtest_reader = PersistenceJoinedBacktestReader(attempt_reader)
    renderer = DeterministicJoinedReviewerReportRenderer(
        attempt_reader=attempt_reader,
        backtest_reader=backtest_reader,
        reporting_code_source_id="m6-008-real-sealed-report-v2",
        dependency_lock_id="uv-lock-2026-08-08-v1",
        numerical_execution_profile_id="cpython-3.13-arm64-macos-v1",
        attempt_id_factory=lambda: "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
        clock=lambda: _TIME,
    )

    report = renderer.render(evidence)
    validated = validate_joined_reviewer_report(
        report,
        evidence,
        attempt_reader=attempt_reader,
        backtest_reader=backtest_reader,
    )
    partitioned_paths: set[str] = set()
    for row in validated.reconciliation:
        source_path = row["source_relative_path"]
        assert type(source_path) is str
        if "=" in source_path:
            partitioned_paths.add(source_path)

    assert partitioned_paths
    assert all(path.startswith("backtest/tables/") for path in partitioned_paths)


def test_one_byte_report_mutation_fails_closed_before_content_is_trusted() -> None:
    renderer, source, _, attempt_reader, backtest_reader = _renderer()
    report = renderer.render(source.evidence_package)
    files = list(report.files)
    index = next(
        index
        for index, artifact in enumerate(files)
        if artifact.relative_path == JOINED_REPORT_HTML_PATH
    )
    original = files[index]
    files[index] = ArtifactFile(original.relative_path, original.content + b" ")
    forged = replace(report, files=tuple(files))

    with pytest.raises(JoinedReviewerReportError) as failure:
        validate_joined_reviewer_report(
            forged,
            source.evidence_package,
            attempt_reader=attempt_reader,
            backtest_reader=backtest_reader,
        )
    assert str(failure.value.code) == "REPORT_PACKAGE_INVALID"
