"""Deterministic D139 joined current-risk/backtest reviewer report.

The report is re-derived from the exact V2 dashboard projection.  It retains both
source identities and an alias on every reconciliation row, while attempt identity and
wall-clock time remain absent from rendered artifacts so retries are byte-identical.
"""

# The fixed self-contained CSS and Jinja template intentionally retain readable lines.
# ruff: noqa: E501

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from html.parser import HTMLParser
from typing import Final, cast
from uuid import uuid4

from jinja2 import Environment, StrictUndefined, select_autoescape

from equity_risk_engine.api.schemas import (
    DashboardSectionResponseV2,
    DashboardValueResponseV2,
    JoinedDashboardResponse,
    SourceCellLocatorResponseV2,
)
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
from equity_risk_engine.presentation.joined_dashboard import (
    BacktestDashboardSource,
    ExactAttemptReader,
    JoinedBacktestReader,
    project_joined_dashboard,
)
from equity_risk_engine.presentation.retail_dashboard import format_retail_display_value

JOINED_REPORT_HTML_PATH: Final = "report/report.v2.html"
JOINED_REPORT_CONTEXT_PATH: Final = "report/report-context.v2.json"
JOINED_REPORT_RECONCILIATION_PATH: Final = "report/report-reconciliation.v2.json"
JOINED_REPORT_SCHEMA_VERSION: Final = "2.0"
JOINED_REPORT_PROFILE_ID: Final = "JOINED_RISK_BACKTEST_REPORT_V2"
JOINED_REPORT_TEMPLATE_ID: Final = "JOINED_RISK_BACKTEST_REPORT_V2"
JOINED_REPORT_DISPLAY_POLICY_ID: Final = "RETAIL_DISPLAY_POLICY_V1"
JOINED_REPORT_SCHEMA_CATALOG: Final = {
    "report-context": JOINED_REPORT_SCHEMA_VERSION,
    "report-html": JOINED_REPORT_SCHEMA_VERSION,
    "report-reconciliation": JOINED_REPORT_SCHEMA_VERSION,
}
MAX_JOINED_RECONCILIATION_ROWS: Final = 12_000
_REPORT_PATHS: Final = frozenset(
    {
        JOINED_REPORT_HTML_PATH,
        JOINED_REPORT_CONTEXT_PATH,
        JOINED_REPORT_RECONCILIATION_PATH,
    }
)
_GENERIC_PATHS: Final = frozenset(
    {ATTEMPT_MANIFEST_PATH, CALCULATION_MANIFEST_PATH, CHECKSUM_MANIFEST_PATH, SEAL_PATH}
)

_INLINE_CSS: Final = """
:root{color-scheme:light;--ink:#16263d;--muted:#53647b;--line:#d6e0ea;--paper:#fff;
--soft:#f3f6f9;--accent:#176b87;--warning:#8a4b08;--danger:#9f2d2d}
*{box-sizing:border-box}html{font-family:Inter,ui-sans-serif,system-ui,sans-serif;background:var(--soft);
color:var(--ink);line-height:1.45}body{margin:0}.layout{display:grid;grid-template-columns:18rem
minmax(0,1fr);min-height:100vh}nav{background:#10263d;color:#fff;padding:1.5rem;position:sticky;
top:0;height:100vh;overflow:auto}nav a{color:#fff}nav li{margin:.55rem 0}main{width:min(82rem,100%);
padding:2rem 3rem 4rem}.hero,.section,.identity{background:var(--paper);border:1px solid var(--line);
border-radius:1rem;padding:1.5rem;margin-bottom:1.25rem}.eyebrow{color:var(--accent);font-weight:700;
letter-spacing:.08em;text-transform:uppercase;font-size:.76rem}.warning{border-left:.3rem solid var(--warning);
background:#fff8ed;padding:.7rem 1rem}.partial{color:var(--danger)}table{width:100%;border-collapse:collapse;
margin:.75rem 0 1.2rem;font-variant-numeric:tabular-nums}caption{text-align:left;color:var(--muted)}
th,td{border:1px solid var(--line);padding:.5rem .6rem;text-align:left;vertical-align:top}
th{background:var(--soft)}.table-wrap{overflow-x:auto}.block{border-top:1px solid var(--line);padding-top:1rem;
margin-top:1rem}.unavailable{color:var(--warning);font-weight:650}.muted{color:var(--muted)}code{overflow-wrap:anywhere}
.skip{position:absolute;left:-9999px}.skip:focus{left:1rem;top:1rem;background:#fff;color:#000;padding:.5rem}
@media(max-width:760px){.layout{display:block}nav{position:static;height:auto}main{padding:1rem}}
@media print{html{background:#fff}.layout{display:block}nav{display:none}main{padding:0;width:100%}.hero,.section,
.identity{break-inside:avoid;border-color:#888}}
""".strip()

_TEMPLATE_SOURCE: Final = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src 'none'; connect-src 'none'; script-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'">
  <title>Equity Risk Engine — joined risk and backtest report</title>
  <style>{{ css }}</style>
</head>
<body data-report-calculation-id="{{ report.report_calculation_id }}" data-current-risk-calculation-id="{{ report.current_risk_calculation_id }}" data-current-risk-attempt-id="{{ report.current_risk_attempt_id }}" data-backtest-calculation-id="{{ report.backtest_calculation_id }}" data-backtest-attempt-id="{{ report.backtest_attempt_id }}" data-scope-id="{{ report.scope_id }}">
<a class="skip" href="#report-main">Skip to report</a>
<div class="layout">
  <nav aria-label="Report sections"><h1>Equity Risk Engine</h1><p>Exact joined reviewer report</p><ol>
  {% for section in report.sections %}<li><a href="#section-{{ section.section_id }}">{{ section.title }}</a></li>{% endfor %}
  <li><a href="#report-identity">Source identity</a></li></ol></nav>
  <main id="report-main">
    <header class="hero"><div class="eyebrow">Deterministic local report</div>
    {% if report.success_headline_allowed %}<h1>Analysis completed</h1>{% else %}<h1 class="partial">Partial analysis — review persistent warnings</h1>{% endif %}
    <p><strong>{{ report.status }}</strong> · <strong>{{ report.interpretation }}</strong></p>
    <p>Calibration evidence is diagnostic historical research. VaR and ES remain estimates, not guarantees or maximum-loss bounds.</p>
    {% for warning in report.warning_codes %}<p class="warning" data-warning-code="{{ warning }}">{{ warning }}</p>{% endfor %}
    <div class="table-wrap"><table><caption>Analysis scope and timing</caption><tbody>
    {% for row in report.header_rows %}<tr><th scope="row">{{ row.label }}</th><td>{{ row.html }}</td></tr>{% endfor %}
    </tbody></table></div></header>
    {% for section in report.sections %}<section class="section" id="section-{{ section.section_id }}" data-section-id="{{ section.section_id }}" data-availability="{{ section.availability }}" data-reason-code="{{ section.reason_code or '' }}">
      <h2>{{ section.title }}</h2><p class="muted">{{ section.availability }}{% if section.reason_code %} · {{ section.reason_code }}{% endif %}</p>
      {% for block in section.blocks %}<article class="block"><h3>{{ block.title }}</h3><p>{% if block.interpretation %}<strong>{{ block.interpretation }}</strong> · {% endif %}{{ block.availability }}{% for reason in block.reason_codes %} · {{ reason }}{% endfor %}</p>
      {% if block.rows %}<div class="table-wrap"><table><caption>{{ block.caption }}</caption><thead><tr><th scope="col">Item</th><th scope="col">Value</th></tr></thead><tbody>
      {% for row in block.rows %}<tr><th scope="row">{{ row.label }}</th><td>{{ row.html }}</td></tr>{% endfor %}
      </tbody></table></div>{% else %}<p class="unavailable">No stored values are available for this block.</p>{% endif %}
      {% for note in block.notes %}<p class="muted">{{ note }}</p>{% endfor %}</article>{% endfor %}
      {% if section.rows %}<div class="table-wrap"><table><caption>{{ section.title }} stored values</caption><thead><tr><th scope="col">Item</th><th scope="col">Value</th></tr></thead><tbody>
      {% for row in section.rows %}<tr><th scope="row">{{ row.label }}</th><td>{{ row.html }}</td></tr>{% endfor %}
      </tbody></table></div>{% endif %}
    </section>{% endfor %}
    <footer class="identity" id="report-identity"><h2>Exact source identity</h2><dl>
      <dt>Current-risk calculation</dt><dd><code>{{ report.current_risk_calculation_id }}</code></dd>
      <dt>Current-risk attempt</dt><dd><code>{{ report.current_risk_attempt_id }}</code></dd>
      <dt>Backtest calculation</dt><dd><code>{{ report.backtest_calculation_id }}</code></dd>
      <dt>Backtest attempt</dt><dd><code>{{ report.backtest_attempt_id }}</code></dd>
      <dt>Joined scope</dt><dd><code>{{ report.scope_id }}</code></dd>
      <dt>Report calculation</dt><dd><code>{{ report.report_calculation_id }}</code></dd>
    </dl><p class="muted">Generated locally without scripts, remote assets, network requests, or browser storage.</p></footer>
  </main>
</div>
</body>
</html>
"""


class JoinedReviewerReportError(ValueError):
    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> JoinedReviewerReportError:
    return JoinedReviewerReportError(FailureCode(code), field=field)


def _digest_bytes(value: bytes) -> str:
    return f"sha256-{sha256(value).hexdigest()}"


_STYLE_DIGEST: Final = _digest_bytes(_INLINE_CSS.encode("utf-8"))
_TEMPLATE_DIGEST: Final = _digest_bytes(_TEMPLATE_SOURCE.encode("utf-8"))
_CONFIGURATION_ID: Final = canonical_sha256_id(
    {
        "display_policy_id": JOINED_REPORT_DISPLAY_POLICY_ID,
        "profile_id": JOINED_REPORT_PROFILE_ID,
        "schema_version": JOINED_REPORT_SCHEMA_VERSION,
        "style_digest": _STYLE_DIGEST,
        "template_digest": _TEMPLATE_DIGEST,
    }
)


@dataclass(frozen=True, slots=True)
class _Materials:
    html: bytes
    context: dict[str, object]
    reconciliation: tuple[dict[str, object], ...]


@dataclass(frozen=True, slots=True)
class ValidatedJoinedReviewerReport:
    package: SealedPackage
    evidence_package: SealedPackage
    current_risk_package: SealedPackage
    html: bytes
    context: dict[str, object]
    reconciliation: tuple[dict[str, object], ...]


def _source_locator(source: Mapping[str, object]) -> SourceCellLocator:
    expected = {
        "source_alias",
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


def _display_span(element_id: str, display_value: str) -> str:
    # The string is inserted into the template as escaped text and replaced only after
    # Jinja has escaped the display value.  The fixed marker contains no source text.
    del display_value
    return f"@@{element_id}@@"


def _append_value(
    value: DashboardValueResponseV2,
    *,
    label: str,
    reconciliation: list[dict[str, object]],
) -> dict[str, str]:
    if value.availability != "AVAILABLE":
        return {
            "label": label,
            "html": f"Unavailable · {value.reason_code}",
        }
    if value.source is None or value.display_value is None or value.format_policy_id is None:
        raise _error("REPORT_RECONCILIATION_INVALID", "value")
    if len(reconciliation) >= MAX_JOINED_RECONCILIATION_ROWS:
        raise _error("REPORT_RECONCILIATION_LIMIT_EXCEEDED", "reconciliation")
    element_id = f"report-value-{len(reconciliation) + 1:06d}"
    source = value.source.model_dump(mode="json")
    row = {
        "display_value": value.display_value,
        "format_policy_id": value.format_policy_id,
        "raw_value": value.raw_value,
        "report_element_id": element_id,
        "source_alias": source["source_alias"],
        "source_field": source["source_field"],
        "source_primary_key": source["source_primary_key"],
        "source_relative_path": source["source_relative_path"],
        "source_schema_name": source["source_schema_name"],
        "source_schema_version": source["source_schema_version"],
    }
    reconciliation.append(row)
    return {
        "label": label,
        "html": _display_span(element_id, value.display_value),
    }


def _regular_section_rows(
    section: DashboardSectionResponseV2,
    reconciliation: list[dict[str, object]],
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for metric in section.metrics:
        rows.append(_append_value(metric.value, label=metric.label, reconciliation=reconciliation))
    for table in section.tables:
        for row in table.rows:
            for cell in row.cells:
                rows.append(
                    _append_value(
                        cell.value,
                        label=f"{row.label} · {cell.column_id}",
                        reconciliation=reconciliation,
                    )
                )
    for chart in section.charts:
        for series in chart.series:
            for point in series.points:
                rows.append(
                    _append_value(
                        point.x,
                        label=f"{point.label} · x",
                        reconciliation=reconciliation,
                    )
                )
                rows.append(
                    _append_value(
                        point.y,
                        label=f"{point.label} · y",
                        reconciliation=reconciliation,
                    )
                )
    # Correlation cells use the compact exact locator descriptor rather than repeated
    # API locators.  Expand it only into reconciliation rows; no value is calculated.
    for matrix in section.correlation_matrices:
        source = matrix.source.model_dump(mode="json")
        for row_index, row_id in enumerate(matrix.ordered_security_ids):
            for column_index, column_id in enumerate(matrix.ordered_security_ids):
                raw = matrix.values[row_index][column_index]
                display = format_retail_display_value(raw, "DECIMAL_4DP_V1")
                value = DashboardValueResponseV2(
                    availability="AVAILABLE",
                    raw_value=raw,
                    display_value=display,
                    format_policy_id="DECIMAL_4DP_V1",
                    source=SourceCellLocatorResponseV2.model_validate(
                        {
                            "source_alias": source["source_alias"],
                            "source_relative_path": source["source_relative_path"],
                            "source_schema_name": source["source_schema_name"],
                            "source_schema_version": source["source_schema_version"],
                            "source_primary_key": {
                                source["row_primary_key_field"]: row_id,
                                source["column_primary_key_field"]: column_id,
                            },
                            "source_field": source["source_field"],
                        }
                    ),
                    reason_code=None,
                )
                rows.append(
                    _append_value(
                        value,
                        label=f"{matrix.title} · {row_id} / {column_id}",
                        reconciliation=reconciliation,
                    )
                )
    return rows


def _backtest_blocks(
    section: DashboardSectionResponseV2,
    reconciliation: list[dict[str, object]],
) -> list[dict[str, object]]:
    output: list[dict[str, object]] = []
    for block in section.backtest_blocks:
        rows: list[dict[str, str]] = []
        for metric in block.metrics:
            rows.append(
                _append_value(metric.value, label=metric.label, reconciliation=reconciliation)
            )
        for table in block.tables:
            for row in table.rows:
                for cell in row.cells:
                    rows.append(
                        _append_value(
                            cell.value,
                            label=f"{row.label} · {cell.column_id}",
                            reconciliation=reconciliation,
                        )
                    )
        for trace in block.rolling_traces:
            for point in trace.points:
                rows.append(
                    _append_value(
                        point.x,
                        label=f"{trace.title} · {point.label} · session",
                        reconciliation=reconciliation,
                    )
                )
                rows.append(
                    _append_value(
                        point.y,
                        label=f"{trace.title} · {point.label} · value",
                        reconciliation=reconciliation,
                    )
                )
        output.append(
            {
                "availability": block.availability,
                "caption": f"{block.block_id} stored values",
                "interpretation": block.interpretation,
                "notes": [
                    *block.explanations,
                    *block.limitations,
                    *(
                        [
                            f"Returned {trace.returned_point_count} of "
                            f"{trace.total_point_count} stored points; "
                            f"truncated={str(trace.truncated).lower()}."
                            for trace in block.rolling_traces
                        ]
                    ),
                ],
                "reason_codes": block.reason_codes,
                "rows": rows,
                "title": block.block_id.replace("_", " ").title(),
            }
        )
    return output


def _report_view(
    dashboard: JoinedDashboardResponse,
    *,
    report_calculation_id: str,
) -> tuple[dict[str, object], tuple[dict[str, object], ...]]:
    reconciliation: list[dict[str, object]] = []
    header_rows = [
        _append_value(value, label=field.replace("_", " ").title(), reconciliation=reconciliation)
        for field, value in dashboard.header
    ]
    sections: list[dict[str, object]] = []
    for section in dashboard.sections:
        sections.append(
            {
                "availability": section.availability,
                "blocks": _backtest_blocks(section, reconciliation),
                "reason_code": section.reason_code,
                "rows": _regular_section_rows(section, reconciliation),
                "section_id": section.section_id,
                "title": section.title,
            }
        )
    if not reconciliation:
        raise _error("REPORT_RECONCILIATION_INVALID", "empty")
    return (
        {
            "backtest_attempt_id": dashboard.backtest_attempt_id,
            "backtest_calculation_id": dashboard.backtest_calculation_id,
            "current_risk_attempt_id": dashboard.current_risk_attempt_id,
            "current_risk_calculation_id": dashboard.current_risk_calculation_id,
            "header_rows": header_rows,
            "interpretation": dashboard.interpretation,
            "report_calculation_id": report_calculation_id,
            "scope_id": dashboard.scope_id,
            "sections": sections,
            "status": dashboard.status,
            "success_headline_allowed": dashboard.success_headline_allowed,
            "warning_codes": dashboard.persistent_warning_codes,
        },
        tuple(reconciliation),
    )


def _render_html(
    report: dict[str, object],
    reconciliation: tuple[dict[str, object], ...],
) -> bytes:
    environment = Environment(
        autoescape=select_autoescape(default=True, default_for_string=True),
        keep_trailing_newline=True,
        newline_sequence="\n",
        undefined=StrictUndefined,
    )
    try:
        rendered = environment.from_string(_TEMPLATE_SOURCE).render(
            css=_INLINE_CSS,
            report=report,
        )
        for row in reconciliation:
            marker = f"@@{row['report_element_id']}@@"
            escaped = environment.from_string("{{ value }}").render(value=row["display_value"])
            rendered = rendered.replace(
                marker,
                f'<span id="{row["report_element_id"]}" data-report-value="true">{escaped}</span>',
            )
        if "@@report-value-" in rendered:
            raise ValueError
    except Exception as exc:
        if isinstance(exc, (KeyboardInterrupt, MemoryError, SystemExit)):
            raise
        raise _error("REPORT_TEMPLATE_RENDER_FAILED", "template") from None
    return rendered.encode("utf-8")


def _seal_digest(package: SealedPackage) -> str:
    try:
        return _digest_bytes(read_sealed_artifact(package, SEAL_PATH))
    except PersistenceContractError:
        raise _error("REPORT_SOURCE_INVALID", "seal") from None


def _calculation_parameters(
    *,
    current: SealedPackage,
    evidence: SealedPackage,
    dashboard: JoinedDashboardResponse,
    join_id: str,
    reporting_code_source_id: str,
    dependency_lock_id: str,
    numerical_execution_profile_id: str,
) -> dict[str, object]:
    return {
        "backtest_attempt_id": evidence.attempt_id,
        "backtest_attempt_manifest_digest": evidence.attempt_manifest_hash,
        "backtest_calculation_id": evidence.calculation_id,
        "backtest_calculation_manifest_digest": evidence.calculation_manifest_hash,
        "backtest_checksum_manifest_digest": evidence.checksum_manifest_hash,
        "backtest_seal_digest": _seal_digest(evidence),
        "current_risk_attempt_id": current.attempt_id,
        "current_risk_attempt_manifest_digest": current.attempt_manifest_hash,
        "current_risk_calculation_id": current.calculation_id,
        "current_risk_calculation_manifest_digest": current.calculation_manifest_hash,
        "current_risk_checksum_manifest_digest": current.checksum_manifest_hash,
        "current_risk_seal_digest": _seal_digest(current),
        "dashboard_projection_digest": canonical_sha256_id(dashboard.model_dump(mode="json")),
        "dependency_lock_id": dependency_lock_id,
        "display_policy_id": JOINED_REPORT_DISPLAY_POLICY_ID,
        "join_id": join_id,
        "numerical_execution_profile_id": numerical_execution_profile_id,
        "report_profile_id": JOINED_REPORT_PROFILE_ID,
        "reporting_code_source_id": reporting_code_source_id,
        "scope_id": dashboard.scope_id,
        "style_digest": _STYLE_DIGEST,
        "template_digest": _TEMPLATE_DIGEST,
        "template_id": JOINED_REPORT_TEMPLATE_ID,
    }


def _report_status(dashboard: JoinedDashboardResponse) -> AttemptStatus:
    if dashboard.status == "COMPLETED" and not dashboard.persistent_warning_codes:
        return AttemptStatus.COMPLETED
    return AttemptStatus.COMPLETED_WITH_WARNINGS


def _context(
    *,
    current: SealedPackage,
    evidence: SealedPackage,
    dashboard: JoinedDashboardResponse,
    calculation: CalculationIdentity,
    join_id: str,
    reconciliation_count: int,
) -> dict[str, object]:
    parameters = cast(dict[str, object], json.loads(calculation.calculation_parameters_json))
    return {
        "backtest_attempt_id": evidence.attempt_id,
        "backtest_attempt_manifest_digest": evidence.attempt_manifest_hash,
        "backtest_calculation_id": evidence.calculation_id,
        "backtest_calculation_manifest_digest": evidence.calculation_manifest_hash,
        "backtest_checksum_manifest_digest": evidence.checksum_manifest_hash,
        "backtest_seal_digest": parameters["backtest_seal_digest"],
        "current_risk_attempt_id": current.attempt_id,
        "current_risk_attempt_manifest_digest": current.attempt_manifest_hash,
        "current_risk_calculation_id": current.calculation_id,
        "current_risk_calculation_manifest_digest": current.calculation_manifest_hash,
        "current_risk_checksum_manifest_digest": current.checksum_manifest_hash,
        "current_risk_seal_digest": parameters["current_risk_seal_digest"],
        "dashboard_projection_digest": parameters["dashboard_projection_digest"],
        "dashboard_schema_version": dashboard.schema_version,
        "dependency_lock_id": parameters["dependency_lock_id"],
        "display_policy_id": JOINED_REPORT_DISPLAY_POLICY_ID,
        "interpretation": dashboard.interpretation,
        "join_id": join_id,
        "numerical_execution_profile_id": parameters["numerical_execution_profile_id"],
        "persistent_warning_codes": dashboard.persistent_warning_codes,
        "reconciliation_count": reconciliation_count,
        "report_calculation_id": calculation.calculation_id,
        "report_profile_id": JOINED_REPORT_PROFILE_ID,
        "report_status": _report_status(dashboard).value,
        "reporting_code_source_id": parameters["reporting_code_source_id"],
        "schema_name": "report-context",
        "schema_version": JOINED_REPORT_SCHEMA_VERSION,
        "scope_id": dashboard.scope_id,
        "section_states": [
            {
                "availability": section.availability,
                "reason_code": section.reason_code,
                "section_id": section.section_id,
            }
            for section in dashboard.sections
        ],
        "source_statuses": {
            "BACKTEST": evidence.attempt_status.value,
            "CURRENT_RISK": current.attempt_status.value,
        },
        "style_digest": _STYLE_DIGEST,
        "success_headline_allowed": dashboard.success_headline_allowed,
        "template_digest": _TEMPLATE_DIGEST,
        "template_id": JOINED_REPORT_TEMPLATE_ID,
    }


def _reconcile(
    *,
    rows: Iterable[Mapping[str, object]],
    current: SealedPackage,
    source: BacktestDashboardSource,
) -> None:
    extension = validate_retail_result_package(current)
    with retail_source_cell_read_session(extension):
        for row in rows:
            alias = row["source_alias"]
            locator = _source_locator(
                {
                    field: row[field]
                    for field in (
                        "source_alias",
                        "source_field",
                        "source_primary_key",
                        "source_relative_path",
                        "source_schema_name",
                        "source_schema_version",
                    )
                }
            )
            try:
                observed = (
                    read_source_cell(
                        current,
                        locator,
                        expected_attempt_id=current.attempt_id,
                        consumed_fields_understood=True,
                    )
                    if alias == "CURRENT_RISK"
                    else source.read_evidence_cell(locator)
                )
            except ValueError:
                raise _error("REPORT_RECONCILIATION_INVALID", "source") from None
            public_observed: object = observed
            if type(observed) is date:
                public_observed = observed.isoformat()
            elif type(observed) is datetime:
                public_observed = observed.isoformat().replace("+00:00", "Z")
            if (
                type(public_observed) is not type(row["raw_value"])
                or public_observed != row["raw_value"]
            ):
                raise _error("REPORT_RECONCILIATION_INVALID", "raw_value")


class _SafeHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: set[str] = set()
        self.value_text: dict[str, list[str]] = {}
        self._active: str | None = None
        self.csp: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag in {"script", "iframe", "object", "embed", "form", "input"} or any(
            name.startswith("on") or name in {"src", "srcset", "action", "formaction"}
            for name in attributes
        ):
            raise ValueError
        if "href" in attributes and not cast(str, attributes["href"]).startswith("#"):
            raise ValueError
        element_id = attributes.get("id")
        if element_id is not None:
            if element_id in self.ids:
                raise ValueError
            self.ids.add(element_id)
        if tag == "meta" and attributes.get("http-equiv") == "Content-Security-Policy":
            self.csp = attributes.get("content")
        if attributes.get("data-report-value") == "true":
            if element_id is None or self._active is not None:
                raise ValueError
            self._active = element_id
            self.value_text[element_id] = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "span":
            self._active = None

    def handle_data(self, data: str) -> None:
        if self._active is not None:
            self.value_text[self._active].append(data)


def _validate_html(
    html: bytes,
    *,
    context: Mapping[str, object],
    reconciliation: tuple[dict[str, object], ...],
    report_attempt_id: str,
) -> None:
    try:
        decoded = html.decode("utf-8")
        parser = _SafeHTMLParser()
        parser.feed(decoded)
        parser.close()
    except (UnicodeDecodeError, ValueError):
        raise _error("REPORT_HTML_INVALID", "html") from None
    expected = {
        cast(str, row["report_element_id"]): cast(str, row["display_value"])
        for row in reconciliation
    }
    observed = {key: "".join(value) for key, value in parser.value_text.items()}
    if (
        observed != expected
        or report_attempt_id in decoded
        or parser.csp is None
        or "script-src 'none'" not in parser.csp
        or any(
            token in decoded.lower() for token in ("localstorage", "sessionstorage", "indexeddb")
        )
        or "@import" in decoded.lower()
        or "url(" in decoded.lower()
        or cast(str, context["current_risk_calculation_id"]) not in decoded
        or cast(str, context["backtest_calculation_id"]) not in decoded
        or cast(str, context["scope_id"]) not in decoded
    ):
        raise _error("REPORT_HTML_INVALID", "html_contract")


def _build_materials(
    *,
    current: SealedPackage,
    evidence: SealedPackage,
    source: BacktestDashboardSource,
    dashboard: JoinedDashboardResponse,
    calculation: CalculationIdentity,
) -> _Materials:
    join_id = canonical_sha256_id(source.join_payload)
    view, reconciliation = _report_view(
        dashboard,
        report_calculation_id=calculation.calculation_id,
    )
    _reconcile(rows=reconciliation, current=current, source=source)
    context = _context(
        current=current,
        evidence=evidence,
        dashboard=dashboard,
        calculation=calculation,
        join_id=join_id,
        reconciliation_count=len(reconciliation),
    )
    html = _render_html(view, reconciliation)
    return _Materials(html=html, context=context, reconciliation=reconciliation)


def _canonical_object(content: bytes) -> dict[str, object]:
    try:
        parsed = json.loads(content)
        if type(parsed) is not dict or canonical_json_bytes(parsed) != content:
            raise ValueError
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
        raise _error("REPORT_ARTIFACT_INVALID", "context") from None
    return cast(dict[str, object], parsed)


def _canonical_rows(content: bytes) -> tuple[dict[str, object], ...]:
    try:
        parsed = json.loads(content)
        if type(parsed) is not list or canonical_json_bytes(parsed) != content:
            raise ValueError
        rows = tuple(cast(list[dict[str, object]], parsed))
        if not 1 <= len(rows) <= MAX_JOINED_RECONCILIATION_ROWS:
            raise ValueError
        for index, row in enumerate(rows, 1):
            if (
                type(row) is not dict
                or row.get("report_element_id") != f"report-value-{index:06d}"
                or row.get("source_alias") not in {"CURRENT_RISK", "BACKTEST"}
            ):
                raise ValueError
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
        raise _error("REPORT_RECONCILIATION_INVALID", "artifact") from None
    return rows


def validate_joined_reviewer_report(
    package: object,
    evidence_package: object,
    *,
    attempt_reader: ExactAttemptReader,
    backtest_reader: JoinedBacktestReader,
) -> ValidatedJoinedReviewerReport:
    """Re-derive and verify every V2 report artifact against both exact sources."""

    try:
        report = validate_sealed_package(package)
        evidence = validate_sealed_package(evidence_package)
        source = backtest_reader.read_projection(evidence)
        current_attempt_id = source.join_payload["current_risk_attempt_id"]
        current = validate_sealed_package(attempt_reader.read(current_attempt_id))
        dashboard = project_joined_dashboard(source, current)
        report_calculation = read_sealed_calculation(report)
        evidence_calculation = read_sealed_calculation(evidence)
    except (KeyError, PersistenceContractError, ValueError):
        raise _error("REPORT_PACKAGE_INVALID", "source") from None
    if (
        report.attempt_status
        not in {AttemptStatus.COMPLETED, AttemptStatus.COMPLETED_WITH_WARNINGS}
        or report.attempt_status is not _report_status(dashboard)
        or report.schema_catalog != tuple(sorted(JOINED_REPORT_SCHEMA_CATALOG.items()))
        or report_calculation.run_type is not RunType.REPORT_RENDER
        or report_calculation.as_of_timestamp != evidence_calculation.as_of_timestamp
        or report_calculation.configuration_id != _CONFIGURATION_ID
        or report_calculation.market_snapshot_id is not None
        or report_calculation.portfolio_snapshot_id is not None
    ):
        raise _error("REPORT_PACKAGE_INVALID", "identity")
    paths = {
        file.relative_path for file in report.files if file.relative_path not in _GENERIC_PATHS
    }
    if paths != _REPORT_PATHS:
        raise _error("REPORT_PACKAGE_INVALID", "artifacts")
    try:
        parameters = cast(
            dict[str, object], json.loads(report_calculation.calculation_parameters_json)
        )
        expected_parameters = _calculation_parameters(
            current=current,
            evidence=evidence,
            dashboard=dashboard,
            join_id=canonical_sha256_id(source.join_payload),
            reporting_code_source_id=cast(str, parameters["reporting_code_source_id"]),
            dependency_lock_id=cast(str, parameters["dependency_lock_id"]),
            numerical_execution_profile_id=cast(str, parameters["numerical_execution_profile_id"]),
        )
        expected_calculation = CalculationIdentity(
            run_type=RunType.REPORT_RENDER,
            as_of_timestamp=evidence_calculation.as_of_timestamp,
            calculation_parameters=expected_parameters,
            code_source_id=parameters["reporting_code_source_id"],
            configuration_id=_CONFIGURATION_ID,
        )
    except (KeyError, TypeError, ValueError):
        raise _error("REPORT_PACKAGE_INVALID", "calculation_parameters") from None
    if report_calculation != expected_calculation:
        raise _error("REPORT_PACKAGE_INVALID", "calculation_identity")
    expected = _build_materials(
        current=current,
        evidence=evidence,
        source=source,
        dashboard=dashboard,
        calculation=report_calculation,
    )
    try:
        html = read_sealed_artifact(report, JOINED_REPORT_HTML_PATH)
        context_bytes = read_sealed_artifact(report, JOINED_REPORT_CONTEXT_PATH)
        reconciliation_bytes = read_sealed_artifact(report, JOINED_REPORT_RECONCILIATION_PATH)
    except PersistenceContractError:
        raise _error("REPORT_PACKAGE_INVALID", "artifacts") from None
    context = _canonical_object(context_bytes)
    reconciliation = _canonical_rows(reconciliation_bytes)
    if (
        html != expected.html
        or context != expected.context
        or reconciliation != expected.reconciliation
        or report.attempt_id.encode() in html + context_bytes + reconciliation_bytes
        or report.result_envelope.public_payload()
        != {"report_artifacts": sorted(_REPORT_PATHS), "source_attempt_id": evidence.attempt_id}
    ):
        raise _error("REPORT_PACKAGE_INVALID", "artifact_content")
    _validate_html(
        html,
        context=context,
        reconciliation=reconciliation,
        report_attempt_id=report.attempt_id,
    )
    return ValidatedJoinedReviewerReport(
        package=report,
        evidence_package=evidence,
        current_risk_package=current,
        html=html,
        context=context,
        reconciliation=reconciliation,
    )


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _uuid4_text() -> str:
    return str(uuid4())


class DeterministicJoinedReviewerReportRenderer:
    """Synchronous exact-source V2 report renderer."""

    __slots__ = (
        "_attempt_id_factory",
        "_attempt_reader",
        "_backtest_reader",
        "_clock",
        "_dependency_lock_id",
        "_numerical_execution_profile_id",
        "_reporting_code_source_id",
    )

    def __init__(
        self,
        *,
        attempt_reader: ExactAttemptReader,
        backtest_reader: JoinedBacktestReader,
        reporting_code_source_id: str,
        dependency_lock_id: str,
        numerical_execution_profile_id: str,
        attempt_id_factory: Callable[[], str] = _uuid4_text,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        if (
            not callable(getattr(attempt_reader, "read", None))
            or not callable(getattr(backtest_reader, "read_projection", None))
            or any(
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
        self._attempt_reader = attempt_reader
        self._backtest_reader = backtest_reader
        self._reporting_code_source_id = reporting_code_source_id
        self._dependency_lock_id = dependency_lock_id
        self._numerical_execution_profile_id = numerical_execution_profile_id
        self._attempt_id_factory = attempt_id_factory
        self._clock = clock

    def render(self, source_package: SealedPackage) -> SealedPackage:
        try:
            evidence = validate_sealed_package(source_package)
            source = self._backtest_reader.read_projection(evidence)
            current_attempt_id = source.join_payload["current_risk_attempt_id"]
            current = validate_sealed_package(self._attempt_reader.read(current_attempt_id))
            dashboard = project_joined_dashboard(source, current)
            evidence_calculation = read_sealed_calculation(evidence)
            calculation = CalculationIdentity(
                run_type=RunType.REPORT_RENDER,
                as_of_timestamp=evidence_calculation.as_of_timestamp,
                calculation_parameters=_calculation_parameters(
                    current=current,
                    evidence=evidence,
                    dashboard=dashboard,
                    join_id=canonical_sha256_id(source.join_payload),
                    reporting_code_source_id=self._reporting_code_source_id,
                    dependency_lock_id=self._dependency_lock_id,
                    numerical_execution_profile_id=self._numerical_execution_profile_id,
                ),
                code_source_id=self._reporting_code_source_id,
                configuration_id=_CONFIGURATION_ID,
            )
            created_at = to_utc_instant(self._clock())
            attempt = AttemptRecord.create(
                calculation.calculation_id,
                self._attempt_id_factory(),
                created_at,
            ).transition(AttemptStatus.RUNNING, created_at + timedelta(microseconds=1))
            materials = _build_materials(
                current=current,
                evidence=evidence,
                source=source,
                dashboard=dashboard,
                calculation=calculation,
            )
            status = _report_status(dashboard)
            completed = attempt.transition(status, created_at + timedelta(microseconds=2))
            result = FinancialResultEnvelope(
                completed,
                {
                    "report_artifacts": sorted(_REPORT_PATHS),
                    "source_attempt_id": evidence.attempt_id,
                },
            )
            package = build_sealed_package(
                calculation,
                completed,
                result,
                {
                    JOINED_REPORT_CONTEXT_PATH: canonical_json_bytes(materials.context),
                    JOINED_REPORT_HTML_PATH: materials.html,
                    JOINED_REPORT_RECONCILIATION_PATH: canonical_json_bytes(
                        materials.reconciliation
                    ),
                },
                JOINED_REPORT_SCHEMA_CATALOG,
            )
            return validate_joined_reviewer_report(
                package,
                evidence,
                attempt_reader=self._attempt_reader,
                backtest_reader=self._backtest_reader,
            ).package
        except JoinedReviewerReportError:
            raise
        except (KeyError, PersistenceContractError, ValueError):
            raise _error("REPORT_RENDER_FAILED", "source") from None

    def validate_output(
        self,
        source_package: SealedPackage,
        report_package: SealedPackage,
    ) -> tuple[str, bytes]:
        """Validate a dispatcher result and return its exact downloadable artifact."""

        validated = validate_joined_reviewer_report(
            report_package,
            source_package,
            attempt_reader=self._attempt_reader,
            backtest_reader=self._backtest_reader,
        )
        return JOINED_REPORT_HTML_PATH, validated.html


__all__ = [
    "DeterministicJoinedReviewerReportRenderer",
    "JOINED_REPORT_CONTEXT_PATH",
    "JOINED_REPORT_HTML_PATH",
    "JOINED_REPORT_RECONCILIATION_PATH",
    "JOINED_REPORT_SCHEMA_CATALOG",
    "JoinedReviewerReportError",
    "ValidatedJoinedReviewerReport",
    "validate_joined_reviewer_report",
]
