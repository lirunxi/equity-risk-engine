"""Focused M5-006 deterministic, reconciled, self-contained report evidence."""

from __future__ import annotations

import ast
import json
import resource
import socket
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest

from equity_risk_engine.application.vertical_slice import VerticalSliceError
from equity_risk_engine.domain.calculation import (
    AttemptEvent,
    AttemptRecord,
    FinancialResultEnvelope,
)
from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.domain.market_time import parse_aware_instant
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.persistence.contracts import (
    ATTEMPT_MANIFEST_PATH,
    SealedPackage,
    SourceCellLocator,
    build_sealed_package,
    read_sealed_artifact,
    read_sealed_calculation,
    read_source_cell,
)
from equity_risk_engine.persistence.retail_results import RETAIL_ARTIFACT_PATHS
from equity_risk_engine.reporting import retail_report as retail_report_module
from equity_risk_engine.reporting.retail_report import (
    REPORT_CONTEXT_PATH,
    REPORT_HTML_PATH,
    REPORT_RECONCILIATION_PATH,
    REPORT_SCHEMA_CATALOG,
    DeterministicRetailReportRenderer,
    RetailReportError,
    validate_retail_report_package,
)
from tests.unit.api.test_m5_004_result_runtime import _service
from tests.unit.persistence.test_m5_001_retail_results import (
    _extended_package,
    _resign,
    _retail_payloads,
)

ATTEMPT_IDS = (
    "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
)
FIXED_TIME = datetime(2026, 8, 12, 20, 0, tzinfo=UTC)


def _renderer(*attempt_ids: str) -> DeterministicRetailReportRenderer:
    identifiers = iter(attempt_ids)
    return DeterministicRetailReportRenderer(
        reporting_code_source_id="m5-report-render-v1",
        dependency_lock_id="uv-lock-2026-08-08-v1",
        numerical_execution_profile_id="cpython-3.13-arm64-macos-v1",
        attempt_id_factory=lambda: next(identifiers),
        clock=lambda: FIXED_TIME,
    )


def _report_artifacts(package: SealedPackage) -> dict[str, bytes]:
    return {
        path: read_sealed_artifact(package, path)
        for path in (REPORT_CONTEXT_PATH, REPORT_HTML_PATH, REPORT_RECONCILIATION_PATH)
    }


def _resign_report(package: SealedPackage, overrides: dict[str, bytes]) -> SealedPackage:
    calculation = read_sealed_calculation(package)
    manifest = json.loads(read_sealed_artifact(package, ATTEMPT_MANIFEST_PATH))
    events = tuple(
        AttemptEvent(
            event["sequence_number"],
            AttemptStatus(event["status"]),
            parse_aware_instant(event["event_at"]),
        )
        for event in manifest["events"]
    )
    attempt = AttemptRecord(calculation.calculation_id, package.attempt_id, events)
    artifacts = _report_artifacts(package)
    artifacts.update(overrides)
    return build_sealed_package(
        calculation,
        attempt,
        FinancialResultEnvelope(attempt, package.result_envelope.public_payload()),
        artifacts,
        REPORT_SCHEMA_CATALOG,
    )


def test_retry_payloads_are_byte_identical_with_distinct_operational_attempts() -> None:
    source = _extended_package()
    original = source
    renderer = _renderer(*ATTEMPT_IDS)

    first = renderer.render(source)
    second = renderer.render(source)
    first_validated = validate_retail_report_package(first, source)
    second_validated = validate_retail_report_package(second, source)

    assert first.attempt_id != second.attempt_id
    assert first.calculation_id == second.calculation_id
    assert first.attempt_status is AttemptStatus.COMPLETED_WITH_WARNINGS
    assert _report_artifacts(first) == _report_artifacts(second)
    for content in _report_artifacts(first).values():
        assert first.attempt_id.encode() not in content
        assert second.attempt_id.encode() not in content
    assert first_validated.context == second_validated.context
    assert source is original
    assert source == _extended_package()


def test_every_displayed_value_reconciles_and_partial_availability_is_truthful() -> None:
    source = _extended_package()
    report = _renderer(ATTEMPT_IDS[0]).render(source)
    validated = validate_retail_report_package(report, source)
    html = validated.html.decode("utf-8")

    assert len(validated.reconciliation) == 45
    assert html.count('data-report-value="true"') == len(validated.reconciliation)
    assert validated.context["source_status"] == "PARTIAL"
    assert validated.context["report_status"] == "COMPLETED_WITH_WARNINGS"
    assert validated.context["success_headline_allowed"] is False
    assert validated.context["persistent_warning_codes"] == ["TEN_SESSION_REQUIRED_PAIR_INCOMPLETE"]
    assert "Partial analysis" in html
    assert "Analysis completed" not in html
    assert "Backtesting is not available in Milestone 5." in html
    assert "BACKTEST_EVIDENCE_NOT_YET_AVAILABLE" in html
    assert "Unavailable ·" in html

    for index, row in enumerate(validated.reconciliation, start=1):
        assert row["report_element_id"] == f"report-value-{index:06d}"
        locator = SourceCellLocator(
            source_relative_path=row["source_relative_path"],
            source_schema_name=row["source_schema_name"],
            source_schema_version=row["source_schema_version"],
            source_primary_key=row["source_primary_key"],
            source_field=row["source_field"],
        )
        observed = read_source_cell(
            source,
            locator,
            expected_attempt_id=source.attempt_id,
            consumed_fields_understood=True,
        )
        assert type(observed) is type(row["raw_value"])
        assert observed == row["raw_value"]
    correlations = [
        row for row in validated.reconciliation if row["source_schema_name"] == "retail-correlation"
    ]
    assert len(correlations) == 4
    assert all(row["format_policy_id"] == "DECIMAL_4DP_V1" for row in correlations)
    assert all(
        set(cast(dict[str, object], row["source_primary_key"]))
        == {"column_security_id", "row_security_id"}
        for row in correlations
    )


def test_hostile_source_labels_are_text_escaped_without_remote_or_script_surfaces() -> None:
    source = _extended_package()
    payloads = _retail_payloads(source)
    holdings = cast(list[dict[str, Any]], payloads["retail-holding"])
    hostile = '<script src="https://evil.invalid/x.js">owned & "quoted"</script>'
    holdings[0]["security_name"] = hostile
    amended = _resign(
        source,
        {
            RETAIL_ARTIFACT_PATHS["retail-holding"]: canonical_json_bytes(holdings),
        },
    )

    report = _renderer(ATTEMPT_IDS[0]).render(amended)
    html = validate_retail_report_package(report, amended).html.decode("utf-8")

    assert hostile not in html
    assert "&lt;script" in html
    assert "&amp;" in html
    assert "<script" not in html.lower()
    assert 'src="https://evil.invalid' not in html
    assert "javascript:" not in html.lower()
    assert "<link" not in html.lower()
    assert "<iframe" not in html.lower()


def test_resigned_html_reconciliation_and_context_tampering_fail_closed() -> None:
    source = _extended_package()
    report = _renderer(ATTEMPT_IDS[0]).render(source)
    artifacts = _report_artifacts(report)

    forged_html = _resign_report(
        report,
        {
            REPORT_HTML_PATH: artifacts[REPORT_HTML_PATH].replace(
                b"Backtesting is not available in Milestone 5.",
                b"Backtesting has been proven complete.",
            )
        },
    )
    reconciliation = json.loads(artifacts[REPORT_RECONCILIATION_PATH])
    reconciliation[0]["display_value"] = "$0.00"
    forged_reconciliation = _resign_report(
        report,
        {REPORT_RECONCILIATION_PATH: canonical_json_bytes(reconciliation)},
    )
    context = json.loads(artifacts[REPORT_CONTEXT_PATH])
    context["source_seal_hash"] = "sha256-" + "0" * 64
    forged_context = _resign_report(
        report,
        {REPORT_CONTEXT_PATH: canonical_json_bytes(context)},
    )

    for forged in (forged_html, forged_reconciliation, forged_context):
        with pytest.raises(RetailReportError) as rejected:
            validate_retail_report_package(forged, source)
        assert rejected.value.code == FailureCode("REPORT_PACKAGE_INVALID")


def test_application_accepts_only_the_exact_report_and_delivers_same_bytes() -> None:
    source = _extended_package()
    renderer = _renderer(*ATTEMPT_IDS)
    service = _service({source.attempt_id: source}, renderer=renderer)

    first = service.render_report(source.attempt_id)
    second = service.render_report(source.attempt_id)
    assert first.report_calculation_id == second.report_calculation_id
    assert first.report_attempt_id != second.report_attempt_id
    assert first.content == second.content
    assert service.read_report_content(first.report_attempt_id) == first.content

    clean = _renderer("cccccccc-cccc-4ccc-8ccc-cccccccccccc").render(source)
    forged = _resign_report(
        clean,
        {
            REPORT_HTML_PATH: read_sealed_artifact(clean, REPORT_HTML_PATH).replace(
                b"Partial analysis", b"Certain analysis"
            )
        },
    )

    class ForgedRenderer:
        def render(self, source_package: SealedPackage) -> SealedPackage:
            assert source_package is source
            return forged

    rejected_service = _service(
        {source.attempt_id: source},
        renderer=ForgedRenderer(),
    )
    with pytest.raises(VerticalSliceError) as rejected:
        rejected_service.render_report(source.attempt_id)
    assert getattr(rejected.value, "code", None) == FailureCode("REPORT_RENDER_OUTPUT_INVALID")


def test_render_failure_returns_a_registered_sealed_attempt_without_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _extended_package()
    original = source

    def fail_template(report: dict[str, object]) -> bytes:
        del report
        raise RetailReportError(
            FailureCode("REPORT_TEMPLATE_RENDER_FAILED"),
            field="template",
        )

    monkeypatch.setattr(retail_report_module, "_render_html", fail_template)
    report = _renderer(ATTEMPT_IDS[0]).render(source)
    assert report.attempt_status is AttemptStatus.FAILED
    assert report.result_envelope.failure_code == FailureCode("REPORT_TEMPLATE_RENDER_FAILED")
    assert report.schema_catalog == ()
    assert {
        artifact.relative_path
        for artifact in report.files
        if artifact.relative_path.startswith("report/")
    } == set()

    service = _service(
        {source.attempt_id: source},
        renderer=_renderer("cccccccc-cccc-4ccc-8ccc-cccccccccccc"),
    )
    record = service.render_report(source.attempt_id)
    assert record.status is AttemptStatus.FAILED
    assert record.failure_code == FailureCode("REPORT_TEMPLATE_RENDER_FAILED")
    assert record.content is None
    with pytest.raises(VerticalSliceError) as unavailable:
        service.read_report_content(record.report_attempt_id)
    assert unavailable.value.code == FailureCode("REPORT_CONTENT_NOT_AVAILABLE")
    assert source is original
    assert source == _extended_package()


def test_post_render_validation_failure_retains_the_running_attempt_lineage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _extended_package()

    def fail_final_validation(
        html: bytes,
        *,
        context: dict[str, object],
        reconciliation: list[dict[str, object]],
        report_attempt_id: str,
        dashboard: object,
    ) -> None:
        del html, context, reconciliation, report_attempt_id, dashboard
        raise RetailReportError(FailureCode("REPORT_HTML_INVALID"), field="html")

    monkeypatch.setattr(retail_report_module, "_validate_html", fail_final_validation)
    service = _service(
        {source.attempt_id: source},
        renderer=_renderer(ATTEMPT_IDS[0]),
    )
    record = service.render_report(source.attempt_id)

    assert record.status is AttemptStatus.FAILED
    assert record.failure_code == FailureCode("REPORT_HTML_INVALID")
    assert record.content is None
    assert record.report_attempt_id == ATTEMPT_IDS[0]
    with pytest.raises(VerticalSliceError) as unavailable:
        service.read_report_content(record.report_attempt_id)
    assert unavailable.value.code == FailureCode("REPORT_CONTENT_NOT_AVAILABLE")
    assert source == _extended_package()


def test_report_configuration_preimage_has_exactly_two_json_schema_versions() -> None:
    source = _extended_package()
    report = _renderer(ATTEMPT_IDS[0]).render(source)
    calculation = read_sealed_calculation(report)
    expected = canonical_sha256_id(
        {
            "display_policy_id": retail_report_module.REPORT_DISPLAY_POLICY_ID,
            "report_context_schema_version": retail_report_module.REPORT_SCHEMA_VERSION,
            "report_reconciliation_schema_version": retail_report_module.REPORT_SCHEMA_VERSION,
            "style_digest": retail_report_module._STYLE_DIGEST,
            "template_digest": retail_report_module._TEMPLATE_DIGEST,
            "template_id": retail_report_module.REPORT_TEMPLATE_ID,
        }
    )

    assert calculation.configuration_id == expected


def test_report_schemas_are_closed_and_match_the_successful_artifact_inventory() -> None:
    schema_root = Path(__file__).resolve().parents[3] / "schemas"
    context_schema = json.loads((schema_root / "report-context.v1.schema.json").read_bytes())
    reconciliation_schema = json.loads(
        (schema_root / "report-reconciliation.v1.schema.json").read_bytes()
    )
    assert context_schema["schema_name"] == "report-context"
    assert context_schema["schema_version"] == "1.0"
    assert context_schema["path"] == REPORT_CONTEXT_PATH
    assert reconciliation_schema["schema_name"] == "report-reconciliation"
    assert reconciliation_schema["schema_version"] == "1.0"
    assert reconciliation_schema["path"] == REPORT_RECONCILIATION_PATH
    assert reconciliation_schema["maxItems"] == 12_000
    assert reconciliation_schema["primary_key"] == ["report_element_id"]
    assert set(reconciliation_schema["items"]["$ref"].split("/")) >= {"$defs", "row"}
    report = _renderer(ATTEMPT_IDS[0]).render(_extended_package())
    assert dict(report.schema_catalog) == REPORT_SCHEMA_CATALOG
    assert set(_report_artifacts(report)) == {
        REPORT_CONTEXT_PATH,
        REPORT_HTML_PATH,
        REPORT_RECONCILIATION_PATH,
    }


def test_render_is_network_denied_has_no_financial_imports_and_meets_focused_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def deny_network(*args: object, **kwargs: object) -> None:
        del args, kwargs
        raise AssertionError("report rendering attempted network access")

    monkeypatch.setattr(socket, "create_connection", deny_network)
    monkeypatch.setattr(socket, "getaddrinfo", deny_network)
    source = _extended_package()
    renderer = _renderer(ATTEMPT_IDS[0])
    started = time.perf_counter()
    renderer.render(source)
    elapsed = time.perf_counter() - started
    peak_native = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak_bytes = peak_native if sys.platform == "darwin" else peak_native * 1024

    assert elapsed < 60.0
    assert peak_bytes < 1024 * 1024 * 1024
    report_source = (
        Path(__file__).resolve().parents[3] / "src/equity_risk_engine/reporting/retail_report.py"
    ).read_text(encoding="utf-8")
    imports = {
        alias.name
        for node in ast.walk(ast.parse(report_source))
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module or ""
        for node in ast.walk(ast.parse(report_source))
        if isinstance(node, ast.ImportFrom)
    }
    assert not any(
        name.startswith(
            (
                "equity_risk_engine.models",
                "equity_risk_engine.risk",
                "equity_risk_engine.simulation",
                "equity_risk_engine.valuation",
                "httpx",
                "requests",
                "socket",
                "urllib",
            )
        )
        for name in imports
    )
