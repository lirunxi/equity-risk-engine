"""Deterministic, self-contained M5 retail report rendering and validation.

The report is a presentation of one exact sealed dashboard projection. This module
formats and lays out already-reconciled values; it performs no financial calculation.
"""

# The fixed self-contained CSS and Jinja template deliberately retain readable HTML lines.
# ruff: noqa: E501

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from html.parser import HTMLParser
from typing import Final, cast
from uuid import uuid4

from jinja2 import Environment, StrictUndefined, select_autoescape

from equity_risk_engine.api.schemas import DashboardResponse
from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.domain.market_time import to_utc_instant
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.persistence.contracts import (
    ATTEMPT_MANIFEST_PATH,
    CALCULATION_MANIFEST_PATH,
    CHECKSUM_MANIFEST_PATH,
    SEAL_PATH,
    PersistenceContractError,
    SealedPackage,
    SourceCellLocator,
    build_sealed_package,
    read_sealed_artifact,
    read_sealed_calculation,
    read_source_cell,
    validate_sealed_package,
)
from equity_risk_engine.persistence.retail_results import (
    retail_source_cell_read_session,
    validate_retail_result_package,
)
from equity_risk_engine.presentation.retail_dashboard import (
    format_retail_display_value,
    project_retail_dashboard,
)

REPORT_HTML_PATH: Final = "report/report.v1.html"
REPORT_RECONCILIATION_PATH: Final = "report/reconciliation.v1.json"
REPORT_CONTEXT_PATH: Final = "report/report-context.v1.json"
REPORT_SCHEMA_VERSION: Final = "1.0"
REPORT_TEMPLATE_ID: Final = "RETAIL_RISK_REPORT_V1"
REPORT_DISPLAY_POLICY_ID: Final = "RETAIL_DISPLAY_POLICY_V1"
REPORT_SCHEMA_CATALOG: Final = {
    "report-context": REPORT_SCHEMA_VERSION,
    "report-html": REPORT_SCHEMA_VERSION,
    "report-reconciliation": REPORT_SCHEMA_VERSION,
}
MAX_RECONCILIATION_ROWS: Final = 12_000
_REPORT_PATHS: Final = {
    REPORT_CONTEXT_PATH,
    REPORT_HTML_PATH,
    REPORT_RECONCILIATION_PATH,
}
_GENERIC_PATHS: Final = {
    ATTEMPT_MANIFEST_PATH,
    CALCULATION_MANIFEST_PATH,
    CHECKSUM_MANIFEST_PATH,
    SEAL_PATH,
}
_PUBLIC_SOURCE_STATUSES: Final = {
    AttemptStatus.COMPLETED,
    AttemptStatus.COMPLETED_WITH_WARNINGS,
    AttemptStatus.PARTIAL,
}
_REPORT_OUTPUT_STATUSES: Final = {
    AttemptStatus.COMPLETED,
    AttemptStatus.COMPLETED_WITH_WARNINGS,
}
_VALUE_ID_PATTERN: Final = re.compile(r"report-value-[0-9]{6}\Z", re.ASCII)
_SHA256_PATTERN: Final = re.compile(r"sha256-[0-9a-f]{64}\Z", re.ASCII)

_HEADER_FIELDS: Final = (
    ("portfolio_amount", "Portfolio amount"),
    ("market_session", "Market session"),
    ("market_cutoff", "Market-data cutoff"),
    ("forecast_issue_time", "Forecast issue time"),
    ("target_horizon", "Target horizon (US sessions)"),
    ("target_session", "Target session"),
    ("method_model_version", "Headline method / model version"),
    ("provider_vintage", "Provider vintage"),
    ("scenario_block_count", "Scenario / block count"),
    ("portfolio_mode", "Portfolio mode"),
    ("history_mode", "History mode"),
    ("source_attempt", "Source attempt"),
)

_INLINE_CSS: Final = """
:root{color-scheme:light;--ink:#13233a;--muted:#52627a;--line:#d8e0ea;--paper:#fff;
--soft:#f3f6fa;--accent:#176b87;--warning:#8a4b08;--danger:#9f2d2d}
*{box-sizing:border-box}html{font-family:Inter,ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,
"Segoe UI",sans-serif;background:var(--soft);color:var(--ink);line-height:1.45}
body{margin:0}.layout{display:grid;grid-template-columns:17rem minmax(0,1fr);min-height:100vh}
nav{background:#10263d;color:#fff;padding:1.5rem;position:sticky;top:0;height:100vh;overflow:auto}
nav h1{font-size:1.1rem;margin:0 0 .4rem}nav p{color:#c8d8e7;font-size:.84rem}
nav ol{list-style:none;margin:1.5rem 0 0;padding:0}nav li{margin:.55rem 0}
nav a{color:#fff;text-decoration:none}nav a:hover,nav a:focus{text-decoration:underline}
main{width:min(78rem,100%);padding:2.25rem 3rem 4rem}.eyebrow{color:var(--accent);font-weight:700;
letter-spacing:.08em;text-transform:uppercase;font-size:.76rem}.hero,.section,.identity{background:var(--paper);
border:1px solid var(--line);border-radius:1rem;padding:1.5rem;margin-bottom:1.25rem;box-shadow:0 4px 18px
rgba(20,40,60,.05)}h1,h2,h3{line-height:1.15}.status{display:inline-block;border-radius:999px;
background:#e6f3f7;color:#0b526a;padding:.3rem .7rem;font-weight:700}.warning{border-left:.3rem solid
var(--warning);background:#fff8ed;padding:.8rem 1rem;margin:.6rem 0}.partial{color:var(--danger)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(14rem,1fr));gap:.75rem}.metric{border:1px
solid var(--line);border-radius:.7rem;padding:1rem}.metric strong{display:block;font-size:1.35rem;margin:.2rem 0}
.muted,.explanation,.limitation{color:var(--muted)}.limitation{font-size:.88rem}.unavailable{color:var(--warning);
font-weight:650}table{width:100%;border-collapse:collapse;margin:.75rem 0 1.2rem;font-variant-numeric:
tabular-nums}caption{text-align:left;color:var(--muted);padding:.35rem 0}th,td{border:1px solid
var(--line);padding:.55rem .65rem;text-align:left;vertical-align:top}th{background:var(--soft)}
.table-wrap{overflow-x:auto}.chart-shell{border:1px solid var(--line);border-radius:.75rem;padding:1rem}
.chart-shell svg{width:100%;height:8rem}.chart-shell line,.chart-shell rect{stroke:#8aa4b8;fill:#edf5f8}
.chart-shell circle{fill:var(--accent)}.section-state{font-size:.8rem;color:var(--muted)}code{overflow-wrap:anywhere}
.identity dl{display:grid;grid-template-columns:max-content 1fr;gap:.35rem 1rem}.identity dt{font-weight:700}
.identity dd{margin:0;overflow-wrap:anywhere}.skip{position:absolute;left:-9999px}.skip:focus{left:1rem;top:1rem;
background:#fff;color:#000;padding:.5rem;z-index:10}
@media(max-width:760px){.layout{display:block}nav{position:static;height:auto}main{padding:1rem}.identity dl{
display:block}.identity dd{margin-bottom:.6rem}}
@media print{html{background:#fff}.layout{display:block}nav{display:none}main{width:100%;padding:0}.hero,.section,
.identity{box-shadow:none;break-inside:avoid;border-color:#888}.section{break-before:auto}a{color:inherit}}
""".strip()

_TEMPLATE_SOURCE: Final = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src 'none'; connect-src 'none'; script-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'">
  <title>Equity Risk Engine — sealed retail risk report</title>
  <style>{{ inline_css }}</style>
</head>
<body data-source-status="{{ report.source_status }}" data-source-calculation-id="{{ report.source_calculation_id }}" data-source-attempt-id="{{ report.source_attempt_id }}" data-report-calculation-id="{{ report.report_calculation_id }}">
{% macro value_cell(value) -%}
  {%- if value.availability == 'AVAILABLE' -%}
    <span id="{{ value.report_element_id }}" data-report-value="true">{{ value.display_value }}</span>
  {%- else -%}
    <span class="unavailable">Unavailable · {{ value.reason_code }}</span>
  {%- endif -%}
{%- endmacro %}
<a class="skip" href="#report-main">Skip to report</a>
<div class="layout">
  <nav aria-label="Report sections">
    <h1>Equity Risk Engine</h1>
    <p>Sealed, exact-attempt retail risk report</p>
    <ol>
    {% for section in report.sections %}
      <li><a href="#section-{{ section.section_id }}">{{ section.title }}</a></li>
    {% endfor %}
      <li><a href="#report-identity">Calculation identity</a></li>
    </ol>
  </nav>
  <main id="report-main">
    <header class="hero">
      <div class="eyebrow">Deterministic local report</div>
      {% if report.success_headline_allowed %}<h1>Analysis completed</h1>
      {% else %}<h1 class="partial">Partial analysis — review persistent warnings</h1>{% endif %}
      <p><span class="status">{{ report.source_status }}</span></p>
      <p>This report describes the current target-weight portfolio using one exact sealed analysis attempt. VaR and ES are estimates, not guarantees or maximum-loss bounds.</p>
      {% for warning in report.persistent_warning_codes %}
      <p class="warning" data-warning-code="{{ warning }}">{{ warning }}</p>
      {% endfor %}
      <div class="table-wrap"><table>
        <caption>Analysis scope and timing</caption><tbody>
        {% for row in report.header_rows %}<tr><th scope="row">{{ row.label }}</th><td>{{ value_cell(row.value) }}</td></tr>{% endfor %}
        </tbody>
      </table></div>
    </header>
    {% for section in report.sections %}
    <section class="section" id="section-{{ section.section_id }}" data-section-id="{{ section.section_id }}" data-availability="{{ section.availability }}" data-reason-code="{{ section.reason_code or '' }}">
      <h2>{{ section.title }}</h2>
      <p class="section-state">{{ section.availability }}{% if section.reason_code %} · {{ section.reason_code }}{% endif %}</p>
      {% if section.section_id == 'BACKTESTING' %}<p class="unavailable">Backtesting is not available in Milestone 5.</p>{% endif %}
      {% if section.metrics %}<div class="grid">
      {% for metric in section.metrics %}<article class="metric"><h3>{{ metric.label }}</h3><strong>{{ value_cell(metric.value) }}</strong><p class="explanation">{{ metric.explanation }}</p><p class="limitation">{{ metric.limitation }}</p></article>{% endfor %}
      </div>{% endif %}
      {% for table in section.tables %}<div class="table-wrap"><table id="table-{{ table.table_id }}">
        <caption>{{ table.caption }}</caption><thead><tr><th scope="col">Item</th>{% for column in table.column_ids %}<th scope="col">{{ column }}</th>{% endfor %}</tr></thead><tbody>
        {% for row in table.rows %}<tr><th scope="row">{{ row.label }}</th>{% for cell in row.cells %}<td>{{ value_cell(cell.value) }}</td>{% endfor %}</tr>{% endfor %}
        </tbody></table></div>{% endfor %}
      {% for chart in section.charts %}<figure class="chart-shell"><h3>{{ chart.title }}</h3>
        <svg role="img" aria-label="{{ chart.accessible_label }}" viewBox="0 0 600 120"><title>{{ chart.accessible_label }}</title><desc>{{ chart.text_alternative }}</desc><line x1="30" y1="96" x2="570" y2="96"></line><rect x="80" y="44" width="100" height="52"></rect><rect x="250" y="28" width="100" height="68"></rect><rect x="420" y="54" width="100" height="42"></rect><circle cx="130" cy="44" r="5"></circle><circle cx="300" cy="28" r="5"></circle><circle cx="470" cy="54" r="5"></circle></svg>
        <p class="muted">Structural comparison illustration; exact source values are in the table below.</p>
        <div class="table-wrap"><table><caption>{{ chart.text_alternative }}</caption><thead><tr><th>Series</th><th>Point</th><th>X</th><th>Y</th></tr></thead><tbody>
        {% for series in chart.series %}{% for point in series.points %}<tr><th scope="row">{{ series.label }} — {{ point.label }}</th><td>{{ point.point_id }}</td><td>{{ value_cell(point.x) }}</td><td>{{ value_cell(point.y) }}</td></tr>{% endfor %}{% endfor %}
        </tbody></table></div></figure>{% endfor %}
      {% for matrix in section.correlation_matrices %}<div class="table-wrap"><table id="table-{{ matrix.table_id }}"><caption>{{ matrix.title }} — {{ matrix.text_alternative }}</caption><thead><tr><th scope="col">Holding</th>{% for security_id in matrix.ordered_security_ids %}<th scope="col">{{ security_id }}</th>{% endfor %}</tr></thead><tbody>
      {% for matrix_row in matrix.display_rows %}<tr><th scope="row">{{ matrix_row.security_id }}</th>{% for cell in matrix_row.cells %}<td>{{ value_cell(cell) }}</td>{% endfor %}</tr>{% endfor %}
      </tbody></table></div>{% endfor %}
      {% for explanation in section.explanations %}<p class="explanation">{{ explanation }}</p>{% endfor %}
      {% for limitation in section.limitations %}<p class="limitation">{{ limitation }}</p>{% endfor %}
    </section>
    {% endfor %}
    <footer class="identity" id="report-identity"><h2>Calculation identity</h2><dl>
      <dt>Source calculation</dt><dd><code>{{ report.source_calculation_id }}</code></dd>
      <dt>Source attempt</dt><dd><code>{{ report.source_attempt_id }}</code></dd>
      <dt>Report calculation</dt><dd><code>{{ report.report_calculation_id }}</code></dd>
      <dt>Template</dt><dd><code>{{ report.template_id }}</code></dd>
      <dt>Display policy</dt><dd><code>{{ report.display_policy_id }}</code></dd>
    </dl><p class="limitation">Generated locally without scripts, remote assets, or network access. Report attempt identity is retained only in the sealed operational manifest.</p></footer>
  </main>
</div>
</body>
</html>
"""


class RetailReportError(ValueError):
    """Stable deterministic report failure with no source-content disclosure."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> RetailReportError:
    return RetailReportError(FailureCode(code), field=field)


def _digest_bytes(value: bytes) -> str:
    return f"sha256-{sha256(value).hexdigest()}"


_STYLE_DIGEST: Final = _digest_bytes(_INLINE_CSS.encode("utf-8"))
_TEMPLATE_DIGEST: Final = _digest_bytes(_TEMPLATE_SOURCE.encode("utf-8"))
_REPORT_CONFIGURATION_ID: Final = canonical_sha256_id(
    {
        "display_policy_id": REPORT_DISPLAY_POLICY_ID,
        "report_context_schema_version": REPORT_SCHEMA_VERSION,
        "report_reconciliation_schema_version": REPORT_SCHEMA_VERSION,
        "style_digest": _STYLE_DIGEST,
        "template_digest": _TEMPLATE_DIGEST,
        "template_id": REPORT_TEMPLATE_ID,
    }
)


@dataclass(frozen=True, slots=True)
class _ReportMaterials:
    html: bytes
    reconciliation: tuple[dict[str, object], ...]
    context: dict[str, object]


@dataclass(frozen=True, slots=True)
class ValidatedRetailReportPackage:
    """A report package re-derived from and reconciled to one exact source attempt."""

    package: SealedPackage
    source_package: SealedPackage
    html: bytes
    reconciliation: tuple[dict[str, object], ...]
    context: dict[str, object]


def _source_locator(value: object) -> SourceCellLocator:
    if type(value) is not dict:
        raise _error("REPORT_RECONCILIATION_INVALID", "source")
    source = cast(dict[str, object], value)
    expected = {
        "source_field",
        "source_primary_key",
        "source_relative_path",
        "source_schema_name",
        "source_schema_version",
    }
    if set(source) != expected:
        raise _error("REPORT_RECONCILIATION_INVALID", "source")
    try:
        return SourceCellLocator(
            source_relative_path=source["source_relative_path"],
            source_schema_name=source["source_schema_name"],
            source_schema_version=source["source_schema_version"],
            source_primary_key=source["source_primary_key"],
            source_field=source["source_field"],
        )
    except ValueError:
        raise _error("REPORT_RECONCILIATION_INVALID", "source") from None


def _append_report_value(
    value: object,
    *,
    reconciliation: list[dict[str, object]],
) -> dict[str, object]:
    if type(value) is not dict:
        raise _error("REPORT_RECONCILIATION_INVALID", "dashboard_value")
    output = dict(cast(dict[str, object], value))
    if output.get("availability") != "AVAILABLE":
        if (
            any(
                output.get(field) is not None
                for field in ("display_value", "format_policy_id", "raw_value", "source")
            )
            or type(output.get("reason_code")) is not str
        ):
            raise _error("REPORT_RECONCILIATION_INVALID", "unavailable_value")
        output["report_element_id"] = None
        return output

    raw_value = output.get("raw_value")
    display_value = output.get("display_value")
    format_policy_id = output.get("format_policy_id")
    if (
        type(raw_value) not in {int, float, str}
        or type(display_value) is not str
        or not display_value
        or type(format_policy_id) is not str
    ):
        raise _error("REPORT_RECONCILIATION_INVALID", "available_value")
    locator = _source_locator(output.get("source"))
    try:
        expected_display = format_retail_display_value(
            cast(int | float | str, raw_value), format_policy_id
        )
    except ValueError:
        raise _error("REPORT_RECONCILIATION_FAILED", "display_policy") from None
    if expected_display != display_value:
        raise _error("REPORT_RECONCILIATION_FAILED", "display_value")
    if len(reconciliation) >= MAX_RECONCILIATION_ROWS:
        raise _error("REPORT_RECONCILIATION_LIMIT_EXCEEDED", "reconciliation")
    element_id = f"report-value-{len(reconciliation) + 1:06d}"
    primary_key = json.loads(locator.source_primary_key_json)
    row: dict[str, object] = {
        "display_value": display_value,
        "format_policy_id": format_policy_id,
        "raw_value": raw_value,
        "report_element_id": element_id,
        "source_field": locator.source_field,
        "source_primary_key": primary_key,
        "source_relative_path": locator.source_relative_path,
        "source_schema_name": locator.source_schema_name,
        "source_schema_version": locator.source_schema_version,
    }
    reconciliation.append(row)
    output["report_element_id"] = element_id
    return output


def _correlation_report_value(
    *,
    raw_value: object,
    row_security_id: object,
    column_security_id: object,
    source: object,
    reconciliation: list[dict[str, object]],
) -> dict[str, object]:
    if (
        type(raw_value) is not float
        or type(row_security_id) is not str
        or type(column_security_id) is not str
        or type(source) is not dict
    ):
        raise _error("REPORT_RECONCILIATION_INVALID", "correlation")
    metadata = cast(dict[str, object], source)
    locator = SourceCellLocator(
        source_relative_path=metadata.get("source_relative_path"),
        source_schema_name=metadata.get("source_schema_name"),
        source_schema_version=metadata.get("source_schema_version"),
        source_primary_key={
            cast(str, metadata.get("column_primary_key_field")): column_security_id,
            cast(str, metadata.get("row_primary_key_field")): row_security_id,
        },
        source_field=metadata.get("source_field"),
    )
    display = format_retail_display_value(raw_value, "DECIMAL_4DP_V1")
    return _append_report_value(
        {
            "availability": "AVAILABLE",
            "display_value": display,
            "format_policy_id": "DECIMAL_4DP_V1",
            "raw_value": raw_value,
            "reason_code": None,
            "source": {
                **locator.canonical_payload(),
            },
        },
        reconciliation=reconciliation,
    )


def _report_view(
    dashboard: DashboardResponse,
    *,
    report_calculation_id: str,
) -> tuple[dict[str, object], tuple[dict[str, object], ...]]:
    payload = dashboard.model_dump(mode="json")
    reconciliation: list[dict[str, object]] = []
    header = cast(dict[str, object], payload["header"])
    header_rows = [
        {
            "label": label,
            "value": _append_report_value(
                header[field],
                reconciliation=reconciliation,
            ),
        }
        for field, label in _HEADER_FIELDS
    ]
    sections = cast(list[dict[str, object]], payload["sections"])
    for section in sections:
        for metric in cast(list[dict[str, object]], section["metrics"]):
            metric["value"] = _append_report_value(
                metric["value"],
                reconciliation=reconciliation,
            )
        for table in cast(list[dict[str, object]], section["tables"]):
            for row in cast(list[dict[str, object]], table["rows"]):
                for cell in cast(list[dict[str, object]], row["cells"]):
                    cell["value"] = _append_report_value(
                        cell["value"],
                        reconciliation=reconciliation,
                    )
        for chart in cast(list[dict[str, object]], section["charts"]):
            for series in cast(list[dict[str, object]], chart["series"]):
                for point in cast(list[dict[str, object]], series["points"]):
                    for axis in ("x", "y"):
                        point[axis] = _append_report_value(
                            point[axis],
                            reconciliation=reconciliation,
                        )
        for matrix in cast(list[dict[str, object]], section["correlation_matrices"]):
            security_ids = cast(list[str], matrix["ordered_security_ids"])
            values = cast(list[list[object]], matrix["values"])
            matrix["display_rows"] = [
                {
                    "security_id": row_security_id,
                    "cells": [
                        _correlation_report_value(
                            raw_value=values[row_index][column_index],
                            row_security_id=row_security_id,
                            column_security_id=column_security_id,
                            source=matrix["source"],
                            reconciliation=reconciliation,
                        )
                        for column_index, column_security_id in enumerate(security_ids)
                    ],
                }
                for row_index, row_security_id in enumerate(security_ids)
            ]
    if not reconciliation:
        raise _error("REPORT_RECONCILIATION_INVALID", "empty_reconciliation")
    report: dict[str, object] = {
        "display_policy_id": REPORT_DISPLAY_POLICY_ID,
        "header_rows": header_rows,
        "persistent_warning_codes": payload["persistent_warning_codes"],
        "report_calculation_id": report_calculation_id,
        "sections": sections,
        "source_attempt_id": payload["source_attempt_id"],
        "source_calculation_id": payload["source_calculation_id"],
        "source_status": payload["status"],
        "success_headline_allowed": payload["success_headline_allowed"],
        "template_id": REPORT_TEMPLATE_ID,
    }
    return report, tuple(reconciliation)


def _dashboard_digest(dashboard: DashboardResponse) -> str:
    return canonical_sha256_id(dashboard.model_dump(mode="json"))


def _source_seal_hash(source_package: SealedPackage) -> str:
    try:
        return _digest_bytes(read_sealed_artifact(source_package, SEAL_PATH))
    except PersistenceContractError:
        raise _error("REPORT_SOURCE_INVALID", "source_seal") from None


def _calculation_parameters(
    source_package: SealedPackage,
    dashboard: DashboardResponse,
    *,
    reporting_code_source_id: str,
    dependency_lock_id: str,
    numerical_execution_profile_id: str,
) -> dict[str, object]:
    return {
        "dashboard_projection_digest": _dashboard_digest(dashboard),
        "dashboard_schema_version": dashboard.schema_version,
        "dependency_lock_id": dependency_lock_id,
        "display_policy_id": REPORT_DISPLAY_POLICY_ID,
        "numerical_execution_profile_id": numerical_execution_profile_id,
        "report_context_schema_version": REPORT_SCHEMA_VERSION,
        "report_html_schema_version": REPORT_SCHEMA_VERSION,
        "report_reconciliation_schema_version": REPORT_SCHEMA_VERSION,
        "reporting_code_source_id": reporting_code_source_id,
        "source_attempt_id": source_package.attempt_id,
        "source_calculation_id": source_package.calculation_id,
        "source_checksum_manifest_hash": source_package.checksum_manifest_hash,
        "source_schema_catalog": dict(source_package.schema_catalog),
        "source_seal_hash": _source_seal_hash(source_package),
        "style_digest": _STYLE_DIGEST,
        "template_digest": _TEMPLATE_DIGEST,
        "template_id": REPORT_TEMPLATE_ID,
    }


def _report_status(dashboard: DashboardResponse) -> AttemptStatus:
    if dashboard.status == "COMPLETED" and not dashboard.persistent_warning_codes:
        return AttemptStatus.COMPLETED
    return AttemptStatus.COMPLETED_WITH_WARNINGS


def _report_context(
    *,
    source_package: SealedPackage,
    dashboard: DashboardResponse,
    calculation: CalculationIdentity,
    status: AttemptStatus,
    reconciliation_count: int,
) -> dict[str, object]:
    parameters = cast(dict[str, object], json.loads(calculation.calculation_parameters_json))
    return {
        "dashboard_projection_digest": parameters["dashboard_projection_digest"],
        "dashboard_schema_version": dashboard.schema_version,
        "dependency_lock_id": parameters["dependency_lock_id"],
        "display_policy_id": REPORT_DISPLAY_POLICY_ID,
        "numerical_execution_profile_id": parameters["numerical_execution_profile_id"],
        "persistent_warning_codes": list(dashboard.persistent_warning_codes),
        "reconciliation_count": reconciliation_count,
        "report_calculation_id": calculation.calculation_id,
        "report_configuration_id": calculation.configuration_id,
        "report_context_schema_version": REPORT_SCHEMA_VERSION,
        "report_html_schema_version": REPORT_SCHEMA_VERSION,
        "report_reconciliation_schema_version": REPORT_SCHEMA_VERSION,
        "report_status": status.value,
        "reporting_code_source_id": calculation.code_source_id,
        "schema_name": "report-context",
        "schema_version": REPORT_SCHEMA_VERSION,
        "section_states": [
            {
                "availability": section.availability,
                "reason_code": section.reason_code,
                "section_id": section.section_id,
            }
            for section in dashboard.sections
        ],
        "source_attempt_id": source_package.attempt_id,
        "source_calculation_id": source_package.calculation_id,
        "source_checksum_manifest_hash": source_package.checksum_manifest_hash,
        "source_schema_catalog": dict(source_package.schema_catalog),
        "source_seal_hash": parameters["source_seal_hash"],
        "source_status": dashboard.status,
        "style_digest": _STYLE_DIGEST,
        "success_headline_allowed": dashboard.success_headline_allowed,
        "template_digest": _TEMPLATE_DIGEST,
        "template_id": REPORT_TEMPLATE_ID,
    }


def _render_html(report: dict[str, object]) -> bytes:
    environment = Environment(
        autoescape=select_autoescape(default=True, default_for_string=True),
        keep_trailing_newline=True,
        newline_sequence="\n",
        undefined=StrictUndefined,
    )
    try:
        rendered = environment.from_string(_TEMPLATE_SOURCE).render(
            inline_css=_INLINE_CSS,
            report=report,
        )
    except Exception as exc:
        if isinstance(exc, (KeyboardInterrupt, MemoryError, SystemExit)):
            raise
        raise _error("REPORT_TEMPLATE_RENDER_FAILED", "template") from None
    return rendered.encode("utf-8")


def _build_materials(
    source_package: SealedPackage,
    calculation: CalculationIdentity,
    *,
    dashboard: DashboardResponse | None = None,
) -> _ReportMaterials:
    if dashboard is None:
        try:
            dashboard = project_retail_dashboard(source_package)
        except ValueError:
            raise _error("REPORT_SOURCE_INVALID", "dashboard_projection") from None
    status = _report_status(dashboard)
    report, reconciliation = _report_view(
        dashboard,
        report_calculation_id=calculation.calculation_id,
    )
    try:
        extension = validate_retail_result_package(source_package)
        with retail_source_cell_read_session(extension):
            for row in reconciliation:
                observed = read_source_cell(
                    source_package,
                    _source_locator(
                        {
                            field: row[field]
                            for field in (
                                "source_field",
                                "source_primary_key",
                                "source_relative_path",
                                "source_schema_name",
                                "source_schema_version",
                            )
                        }
                    ),
                    expected_attempt_id=source_package.attempt_id,
                    consumed_fields_understood=True,
                )
                raw_value = row["raw_value"]
                if type(observed) is not type(raw_value) or observed != raw_value:
                    raise _error("REPORT_RECONCILIATION_INVALID", "raw_value")
    except (PersistenceContractError, ValueError):
        raise _error("REPORT_RECONCILIATION_INVALID", "source") from None
    context = _report_context(
        source_package=source_package,
        dashboard=dashboard,
        calculation=calculation,
        status=status,
        reconciliation_count=len(reconciliation),
    )
    return _ReportMaterials(
        html=_render_html(report),
        reconciliation=reconciliation,
        context=context,
    )


class _HTMLViolation(ValueError):
    pass


class _ReportHTMLParser(HTMLParser):
    _ALLOWED_TAGS: Final = {
        "a",
        "article",
        "body",
        "caption",
        "circle",
        "code",
        "dd",
        "desc",
        "div",
        "dl",
        "dt",
        "figure",
        "footer",
        "h1",
        "h2",
        "h3",
        "head",
        "header",
        "html",
        "li",
        "line",
        "main",
        "meta",
        "nav",
        "ol",
        "p",
        "rect",
        "section",
        "span",
        "strong",
        "style",
        "svg",
        "table",
        "tbody",
        "td",
        "th",
        "thead",
        "title",
        "tr",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.anchor_targets: list[str] = []
        self.body_attributes: dict[str, str] = {}
        self.csp: str | None = None
        self.doctype: str | None = None
        self.html_language: str | None = None
        self.ids: set[str] = set()
        self.section_states: list[dict[str, str | None]] = []
        self.style_fragments: list[str] = []
        self.table_count = 0
        self.svg_count = 0
        self.text_fragments: list[str] = []
        self.value_fragments: dict[str, list[str]] = {}
        self.warning_codes: list[str] = []
        self._active_value: str | None = None
        self._in_style = False

    def handle_decl(self, decl: str) -> None:
        self.doctype = decl

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in self._ALLOWED_TAGS:
            raise _HTMLViolation("forbidden element")
        attributes: dict[str, str] = {}
        for raw_name, raw_value in attrs:
            name = raw_name.lower()
            value = "" if raw_value is None else raw_value
            if name in attributes or name.startswith("on"):
                raise _HTMLViolation("forbidden or duplicate attribute")
            if name in {"action", "formaction", "poster", "src", "srcset"}:
                raise _HTMLViolation("resource-bearing attribute")
            if name == "href":
                if not value.startswith("#") or len(value) == 1:
                    raise _HTMLViolation("non-local link")
                self.anchor_targets.append(value[1:])
            attributes[name] = value
        element_id = attributes.get("id")
        if element_id is not None:
            if element_id in self.ids:
                raise _HTMLViolation("duplicate id")
            self.ids.add(element_id)
        if tag == "html":
            self.html_language = attributes.get("lang")
        elif tag == "body":
            self.body_attributes = attributes
        elif tag == "meta" and attributes.get("http-equiv") == "Content-Security-Policy":
            self.csp = attributes.get("content")
        elif tag == "section" and "data-section-id" in attributes:
            self.section_states.append(
                {
                    "availability": attributes.get("data-availability", ""),
                    "reason_code": attributes.get("data-reason-code") or None,
                    "section_id": attributes["data-section-id"],
                }
            )
        elif tag == "style":
            self._in_style = True
        elif tag == "table":
            self.table_count += 1
        elif tag == "svg":
            self.svg_count += 1
        warning = attributes.get("data-warning-code")
        if warning is not None:
            self.warning_codes.append(warning)
        if attributes.get("data-report-value") == "true":
            if element_id is None or _VALUE_ID_PATTERN.fullmatch(element_id) is None:
                raise _HTMLViolation("report value id")
            if self._active_value is not None or element_id in self.value_fragments:
                raise _HTMLViolation("nested or duplicate report value")
            self.value_fragments[element_id] = []
            self._active_value = element_id

    def handle_endtag(self, tag: str) -> None:
        if tag == "style":
            self._in_style = False
        if tag == "span" and self._active_value is not None:
            self._active_value = None

    def handle_data(self, data: str) -> None:
        self.text_fragments.append(data)
        if self._in_style:
            self.style_fragments.append(data)
        if self._active_value is not None:
            self.value_fragments[self._active_value].append(data)


_EXPECTED_CSP: Final = (
    "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src 'none'; "
    "connect-src 'none'; script-src 'none'; object-src 'none'; base-uri 'none'; "
    "form-action 'none'"
)


def _canonical_json_object(content: bytes, *, field: str) -> dict[str, object]:
    try:
        decoded = json.loads(content)
        if type(decoded) is not dict or canonical_json_bytes(decoded) != content:
            raise ValueError
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
        raise _error("REPORT_ARTIFACT_INVALID", field) from None
    return cast(dict[str, object], decoded)


def _canonical_reconciliation(content: bytes) -> tuple[dict[str, object], ...]:
    try:
        decoded = json.loads(content)
        if type(decoded) is not list or canonical_json_bytes(decoded) != content:
            raise ValueError
        rows = cast(list[object], decoded)
        if not 1 <= len(rows) <= MAX_RECONCILIATION_ROWS:
            raise ValueError
        checked: list[dict[str, object]] = []
        expected_fields = {
            "display_value",
            "format_policy_id",
            "raw_value",
            "report_element_id",
            "source_field",
            "source_primary_key",
            "source_relative_path",
            "source_schema_name",
            "source_schema_version",
        }
        policies = {
            "DECIMAL_4DP_V1",
            "IDENTIFIER_V1",
            "INTEGER_V1",
            "PORTFOLIO_PERCENT_2DP_V1",
            "SESSION_DATE_V1",
            "USD_AMOUNT_2DP_V1",
        }
        for index, raw_row in enumerate(rows, start=1):
            if type(raw_row) is not dict or set(raw_row) != expected_fields:
                raise ValueError
            row = cast(dict[str, object], raw_row)
            if (
                row["report_element_id"] != f"report-value-{index:06d}"
                or type(row["display_value"]) is not str
                or not row["display_value"]
                or row["format_policy_id"] not in policies
                or type(row["raw_value"]) not in {bool, int, float, str}
                or type(row["source_primary_key"]) is not dict
                or not row["source_primary_key"]
                or any(
                    type(row[field]) is not str or not row[field]
                    for field in (
                        "source_field",
                        "source_relative_path",
                        "source_schema_name",
                        "source_schema_version",
                    )
                )
            ):
                raise ValueError
            checked.append(row)
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
        raise _error("REPORT_RECONCILIATION_INVALID", "reconciliation") from None
    return tuple(checked)


def _validate_html(
    html: bytes,
    *,
    context: dict[str, object],
    reconciliation: tuple[dict[str, object], ...],
    report_attempt_id: str,
    dashboard: DashboardResponse,
) -> None:
    try:
        decoded = html.decode("utf-8")
        if decoded.encode("utf-8") != html or decoded.startswith("\ufeff"):
            raise ValueError
        parser = _ReportHTMLParser()
        parser.feed(decoded)
        parser.close()
    except (UnicodeDecodeError, _HTMLViolation, ValueError):
        raise _error("REPORT_HTML_INVALID", "html") from None
    expected_values = {
        cast(str, row["report_element_id"]): cast(str, row["display_value"])
        for row in reconciliation
    }
    observed_values = {
        element_id: "".join(fragments) for element_id, fragments in parser.value_fragments.items()
    }
    expected_sections = cast(list[dict[str, object]], context["section_states"])
    required_ids = {
        "report-identity",
        "report-main",
        *(f"section-{section['section_id']}" for section in expected_sections),
    }
    text_content = "".join(parser.text_fragments)
    styles = "".join(parser.style_fragments).lower()
    expected_body = {
        "data-report-calculation-id": context["report_calculation_id"],
        "data-source-attempt-id": context["source_attempt_id"],
        "data-source-calculation-id": context["source_calculation_id"],
        "data-source-status": context["source_status"],
    }
    if (
        parser.doctype != "doctype html"
        or parser.html_language != "en"
        or parser.csp != _EXPECTED_CSP
        or not required_ids.issubset(parser.ids)
        or any(target not in parser.ids for target in parser.anchor_targets)
        or observed_values != expected_values
        or parser.section_states != expected_sections
        or parser.warning_codes != context["persistent_warning_codes"]
        or any(parser.body_attributes.get(key) != value for key, value in expected_body.items())
        or report_attempt_id in decoded
        or "@import" in styles
        or "url(" in styles
        or "@media print" not in styles
        or parser.table_count < 1
        or "Backtesting is not available in Milestone 5." not in text_content
        or cast(str, context["source_calculation_id"]) not in decoded
        or cast(str, context["source_attempt_id"]) not in decoded
        or cast(str, context["report_calculation_id"]) not in decoded
    ):
        raise _error("REPORT_HTML_INVALID", "html_contract")
    if dashboard.success_headline_allowed:
        if "Analysis completed" not in text_content:
            raise _error("REPORT_HTML_INVALID", "headline")
    elif "Analysis completed" in text_content or "Partial analysis" not in text_content:
        raise _error("REPORT_HTML_INVALID", "headline")
    expected_svg_count = sum(len(section.charts) for section in dashboard.sections)
    if parser.svg_count != expected_svg_count:
        raise _error("REPORT_HTML_INVALID", "chart")


def validate_retail_report_package(
    package: object,
    source_package: object,
) -> ValidatedRetailReportPackage:
    """Re-derive and verify every report byte against one exact sealed source attempt."""

    try:
        checked_source = validate_sealed_package(source_package)
        checked_report = validate_sealed_package(package)
        source_calculation = read_sealed_calculation(checked_source)
        report_calculation = read_sealed_calculation(checked_report)
        dashboard = project_retail_dashboard(checked_source)
    except (PersistenceContractError, ValueError):
        raise _error("REPORT_PACKAGE_INVALID", "sealed_package") from None
    if (
        checked_source.attempt_status not in _PUBLIC_SOURCE_STATUSES
        or checked_report.attempt_status not in _REPORT_OUTPUT_STATUSES
        or checked_source.attempt_id == checked_report.attempt_id
        or checked_source.calculation_id == checked_report.calculation_id
        or report_calculation.run_type is not RunType.REPORT_RENDER
        or report_calculation.as_of_timestamp != source_calculation.as_of_timestamp
        or report_calculation.configuration_id != _REPORT_CONFIGURATION_ID
        or report_calculation.market_snapshot_id is not None
        or report_calculation.portfolio_snapshot_id is not None
        or checked_report.attempt_status is not _report_status(dashboard)
        or checked_report.schema_catalog != tuple(sorted(REPORT_SCHEMA_CATALOG.items()))
    ):
        raise _error("REPORT_PACKAGE_INVALID", "identity")
    paths = {
        artifact.relative_path
        for artifact in checked_report.files
        if artifact.relative_path not in _GENERIC_PATHS
    }
    if paths != _REPORT_PATHS:
        raise _error("REPORT_PACKAGE_INVALID", "artifacts")
    try:
        parameters = json.loads(report_calculation.calculation_parameters_json)
    except json.JSONDecodeError:
        raise _error("REPORT_PACKAGE_INVALID", "calculation_parameters") from None
    if type(parameters) is not dict:
        raise _error("REPORT_PACKAGE_INVALID", "calculation_parameters")
    code_source_id = parameters.get("reporting_code_source_id")
    dependency_lock_id = parameters.get("dependency_lock_id")
    numerical_profile_id = parameters.get("numerical_execution_profile_id")
    if any(
        type(value) is not str or not value
        for value in (code_source_id, dependency_lock_id, numerical_profile_id)
    ):
        raise _error("REPORT_PACKAGE_INVALID", "calculation_parameters")
    expected_parameters = _calculation_parameters(
        checked_source,
        dashboard,
        reporting_code_source_id=cast(str, code_source_id),
        dependency_lock_id=cast(str, dependency_lock_id),
        numerical_execution_profile_id=cast(str, numerical_profile_id),
    )
    expected_calculation = CalculationIdentity(
        run_type=RunType.REPORT_RENDER,
        as_of_timestamp=source_calculation.as_of_timestamp,
        calculation_parameters=expected_parameters,
        code_source_id=code_source_id,
        configuration_id=_REPORT_CONFIGURATION_ID,
    )
    if report_calculation != expected_calculation:
        raise _error("REPORT_PACKAGE_INVALID", "calculation_identity")
    materials = _build_materials(
        checked_source,
        report_calculation,
        dashboard=dashboard,
    )
    try:
        observed_html = read_sealed_artifact(checked_report, REPORT_HTML_PATH)
        observed_reconciliation_bytes = read_sealed_artifact(
            checked_report, REPORT_RECONCILIATION_PATH
        )
        observed_context_bytes = read_sealed_artifact(checked_report, REPORT_CONTEXT_PATH)
    except PersistenceContractError:
        raise _error("REPORT_PACKAGE_INVALID", "artifacts") from None
    observed_context = _canonical_json_object(observed_context_bytes, field="context")
    observed_reconciliation = _canonical_reconciliation(observed_reconciliation_bytes)
    if (
        observed_html != materials.html
        or observed_context != materials.context
        or observed_reconciliation != materials.reconciliation
        or observed_context_bytes != canonical_json_bytes(materials.context)
        or observed_reconciliation_bytes != canonical_json_bytes(materials.reconciliation)
        or observed_context.get("reconciliation_count") != len(observed_reconciliation)
        or any(
            checked_report.attempt_id.encode("utf-8") in content
            for content in (
                observed_html,
                observed_context_bytes,
                observed_reconciliation_bytes,
            )
        )
    ):
        raise _error("REPORT_PACKAGE_INVALID", "artifact_content")
    expected_payload = {
        "report_artifacts": sorted(_REPORT_PATHS),
        "source_attempt_id": checked_source.attempt_id,
    }
    if checked_report.result_envelope.public_payload() != expected_payload:
        raise _error("REPORT_PACKAGE_INVALID", "result_envelope")
    _validate_html(
        observed_html,
        context=observed_context,
        reconciliation=observed_reconciliation,
        report_attempt_id=checked_report.attempt_id,
        dashboard=dashboard,
    )
    return ValidatedRetailReportPackage(
        package=checked_report,
        source_package=checked_source,
        html=observed_html,
        reconciliation=observed_reconciliation,
        context=observed_context,
    )


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _uuid4_text() -> str:
    return str(uuid4())


class DeterministicRetailReportRenderer:
    """Synchronous reporting-port adapter with explicit reproducibility lineage."""

    __slots__ = (
        "_attempt_id_factory",
        "_clock",
        "_dependency_lock_id",
        "_numerical_execution_profile_id",
        "_reporting_code_source_id",
    )

    def __init__(
        self,
        *,
        reporting_code_source_id: str,
        dependency_lock_id: str,
        numerical_execution_profile_id: str,
        attempt_id_factory: Callable[[], str] = _uuid4_text,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        if (
            any(
                type(value) is not str or not value
                for value in (
                    reporting_code_source_id,
                    dependency_lock_id,
                    numerical_execution_profile_id,
                )
            )
            or not callable(attempt_id_factory)
            or not callable(clock)
        ):
            raise _error("REPORT_RENDERER_CONFIGURATION_INVALID", "configuration")
        self._reporting_code_source_id = reporting_code_source_id
        self._dependency_lock_id = dependency_lock_id
        self._numerical_execution_profile_id = numerical_execution_profile_id
        self._attempt_id_factory = attempt_id_factory
        self._clock = clock

    def render(self, source_package: SealedPackage) -> SealedPackage:
        try:
            source = validate_sealed_package(source_package)
            source_calculation = read_sealed_calculation(source)
            dashboard = project_retail_dashboard(source)
        except (PersistenceContractError, ValueError):
            raise _error("REPORT_SOURCE_INVALID", "source_package") from None
        if source.attempt_status not in _PUBLIC_SOURCE_STATUSES:
            raise _error("REPORT_SOURCE_INVALID", "source_status")
        parameters = _calculation_parameters(
            source,
            dashboard,
            reporting_code_source_id=self._reporting_code_source_id,
            dependency_lock_id=self._dependency_lock_id,
            numerical_execution_profile_id=self._numerical_execution_profile_id,
        )
        try:
            calculation = CalculationIdentity(
                run_type=RunType.REPORT_RENDER,
                as_of_timestamp=source_calculation.as_of_timestamp,
                calculation_parameters=parameters,
                code_source_id=self._reporting_code_source_id,
                configuration_id=_REPORT_CONFIGURATION_ID,
            )
            created_at = to_utc_instant(self._clock())
            attempt = AttemptRecord.create(
                calculation.calculation_id,
                self._attempt_id_factory(),
                created_at,
            ).transition(AttemptStatus.RUNNING, created_at + timedelta(microseconds=1))
        except (RetailReportError, ValueError):
            raise _error("REPORT_RENDER_FAILED", "attempt_identity") from None
        running_attempt = attempt
        try:
            materials = _build_materials(source, calculation, dashboard=dashboard)
            status = _report_status(dashboard)
            context_bytes = canonical_json_bytes(materials.context)
            reconciliation_bytes = canonical_json_bytes(materials.reconciliation)
            checked_context = _canonical_json_object(context_bytes, field="context")
            checked_reconciliation = _canonical_reconciliation(reconciliation_bytes)
            if (
                checked_context != materials.context
                or checked_reconciliation != materials.reconciliation
            ):
                raise _error("REPORT_RENDER_FAILED", "material_validation")
            _validate_html(
                materials.html,
                context=checked_context,
                reconciliation=checked_reconciliation,
                report_attempt_id=running_attempt.attempt_id,
                dashboard=dashboard,
            )
            completed_attempt = running_attempt.transition(
                status,
                created_at + timedelta(microseconds=2),
            )
            result = FinancialResultEnvelope(
                completed_attempt,
                {
                    "report_artifacts": sorted(_REPORT_PATHS),
                    "source_attempt_id": source.attempt_id,
                },
            )
            package = build_sealed_package(
                calculation,
                completed_attempt,
                result,
                {
                    REPORT_CONTEXT_PATH: context_bytes,
                    REPORT_HTML_PATH: materials.html,
                    REPORT_RECONCILIATION_PATH: reconciliation_bytes,
                },
                REPORT_SCHEMA_CATALOG,
            )
        except (RetailReportError, ValueError) as exc:
            failure_code = (
                exc.code
                if isinstance(exc, RetailReportError)
                else FailureCode("REPORT_RENDER_FAILED")
            )
            failed_attempt = running_attempt.transition(
                AttemptStatus.FAILED,
                created_at + timedelta(microseconds=2),
            )
            package = build_sealed_package(
                calculation,
                failed_attempt,
                FinancialResultEnvelope(
                    failed_attempt,
                    {},
                    failure_code=failure_code,
                ),
                {},
                {},
            )
        return validate_sealed_package(package)


__all__ = [
    "DeterministicRetailReportRenderer",
    "REPORT_CONTEXT_PATH",
    "REPORT_HTML_PATH",
    "REPORT_RECONCILIATION_PATH",
    "REPORT_SCHEMA_CATALOG",
    "RetailReportError",
    "ValidatedRetailReportPackage",
    "validate_retail_report_package",
]
