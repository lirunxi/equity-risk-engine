"""Strict D139 joined current-risk/backtest dashboard projection.

The module is intentionally persistence-neutral.  Its input is an independently
validated M6 graph plus an exact evidence-package source-cell port.  Projection may
select bounded rows, format values, and test exact equality; it never computes a
financial or statistical result.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
from typing import Any, Final, Literal, Protocol, cast

from pydantic import ValidationError

from equity_risk_engine.api.schemas import (
    DashboardBacktestBlockResponseV2,
    DashboardChartPointResponseV2,
    DashboardHeaderResponseV2,
    DashboardMetricResponseV2,
    DashboardResponse,
    DashboardSectionResponseV2,
    DashboardTableCellResponseV2,
    DashboardTableResponseV2,
    DashboardTableRowResponseV2,
    DashboardTimelineTraceResponseV2,
    DashboardValueResponseV2,
    JoinedDashboardResponse,
    SourceCellLocatorResponseV2,
)
from equity_risk_engine.backtesting.evaluation import (
    EVIDENCE_PRESENTATION_BLOCK_ORDER,
    EvidenceBlockAvailability,
    EvidencePresentationBlock,
    EvidencePresentationBlockId,
)
from equity_risk_engine.backtesting.one_session import CalibrationEvidenceInterpretation
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.persistence.contracts import (
    SEAL_PATH,
    PersistenceContractError,
    SealedPackage,
    SourceCellLocator,
    read_sealed_artifact,
    validate_sealed_package,
)
from equity_risk_engine.presentation.contracts import require_permitted_claim
from equity_risk_engine.presentation.retail_dashboard import (
    format_retail_display_value,
    project_retail_dashboard,
)

_BLOCK_ORDER: Final = (
    "BACKTEST_EVIDENCE_SUMMARY",
    "BACKTEST_COMPLETENESS",
    "BACKTEST_PRIMARY_SCREENS",
    "BACKTEST_SCORE_COMPARISONS",
    "BACKTEST_ROLLING_TIMELINES_60_250",
    "BACKTEST_REGIMES",
    "BACKTEST_TEN_SESSION_COHORTS",
    "BACKTEST_FAILURE_COUNTS",
    "BACKTEST_LINEAGE",
)
_PUBLIC_STATUSES: Final = frozenset(
    {
        AttemptStatus.COMPLETED,
        AttemptStatus.COMPLETED_WITH_WARNINGS,
        AttemptStatus.PARTIAL,
    }
)
_INTERPRETATIONS: Final = frozenset(
    {
        "NOT_ENOUGH_EVIDENCE",
        "NO_EVIDENCE_OF_MISCALIBRATION",
        "WATCH",
        "CONCERN",
    }
)


class JoinedDashboardProjectionError(ValueError):
    """Stable fail-closed projection error without source content disclosure."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> JoinedDashboardProjectionError:
    return JoinedDashboardProjectionError(FailureCode(code), field=field)


def _sha256_bytes(value: bytes) -> str:
    return f"sha256-{sha256(value).hexdigest()}"


def _seal_digest(package: SealedPackage) -> str:
    try:
        return _sha256_bytes(read_sealed_artifact(package, SEAL_PATH))
    except PersistenceContractError:
        raise _error("PRESENTATION_JOIN_INVALID", "seal") from None


def _claim(value: str) -> str:
    try:
        return require_permitted_claim(value)
    except ValueError:
        raise _error("PRESENTATION_CLAIM_PROHIBITED", "copy") from None


class ExactAttemptReader(Protocol):
    def read(self, attempt_id: object) -> SealedPackage: ...


class JoinedBacktestReader(Protocol):
    """Persistence adapter that must independently validate the complete M6 graph."""

    def read_projection(self, package: SealedPackage) -> BacktestDashboardSource: ...


@dataclass(frozen=True, slots=True)
class JoinedProjectionCell:
    """One stored field selected for display; the source value remains authoritative."""

    column_id: str
    locator: SourceCellLocator | None
    availability: Literal["AVAILABLE", "NOT_AVAILABLE", "NOT_APPLICABLE", "FAILED"] = "AVAILABLE"
    reason_code: str | None = None


@dataclass(frozen=True, slots=True)
class JoinedProjectionRow:
    row_id: str
    label: str
    cells: tuple[JoinedProjectionCell, ...]


@dataclass(frozen=True, slots=True)
class JoinedProjectionTable:
    table_id: str
    caption: str
    column_ids: tuple[str, ...]
    rows: tuple[JoinedProjectionRow, ...]


@dataclass(frozen=True, slots=True)
class JoinedTimelinePoint:
    point_id: str
    label: str
    canonical_sort_key: str
    x_locator: SourceCellLocator
    y_locator: SourceCellLocator


@dataclass(frozen=True, slots=True)
class JoinedTimelineTrace:
    trace_id: str
    title: str
    accessible_label: str
    text_alternative: str
    points: tuple[JoinedTimelinePoint, ...]


@dataclass(frozen=True, slots=True)
class JoinedBacktestBlock:
    block_id: str
    availability: Literal["AVAILABLE", "NOT_AVAILABLE", "NOT_APPLICABLE", "FAILED"]
    reason_codes: tuple[str, ...]
    interpretation: str | None
    metrics: tuple[tuple[str, str, str, SourceCellLocator, str, str], ...] = ()
    tables: tuple[JoinedProjectionTable, ...] = ()
    rolling_traces: tuple[JoinedTimelineTrace, ...] = ()
    explanations: tuple[str, ...] = (
        "Stored evidence from the exact sealed backtest attempt is shown without recalculation.",
    )
    limitations: tuple[str, ...] = (
        "Historical calibration evidence can change and is not investment advice.",
    )


@dataclass(frozen=True, slots=True)
class BacktestDashboardSource:
    """Immutable output of the M6 persistence graph adapter.

    ``evaluation_package`` is the prior package named by the embedded join.  The
    enclosing ``evidence_package`` is independently sealed and is always the source of
    BACKTEST cells, matching D140's non-circular join rule.
    """

    evidence_package: SealedPackage
    evaluation_package: SealedPackage
    join_payload: Mapping[str, object]
    current_scope_payload: Mapping[str, object]
    backtest_scope_payload: Mapping[str, object]
    blocks: tuple[JoinedBacktestBlock, ...]
    warning_codes: tuple[str, ...]
    interpretation: str
    read_evidence_cell: Callable[[SourceCellLocator], object]

    def __post_init__(self) -> None:
        if (
            type(self.evidence_package) is not SealedPackage
            or type(self.evaluation_package) is not SealedPackage
            or not callable(self.read_evidence_cell)
            or self.interpretation not in _INTERPRETATIONS
            or [block.block_id for block in self.blocks] != list(_BLOCK_ORDER)
            or self.warning_codes
            != tuple(sorted({reason for block in self.blocks for reason in block.reason_codes}))
            or any(
                block.reason_codes != tuple(sorted(set(block.reason_codes)))
                for block in self.blocks
            )
        ):
            raise _error("PRESENTATION_JOIN_INVALID", "backtest_source")


def _require_join(
    source: BacktestDashboardSource,
    current: SealedPackage,
) -> tuple[SealedPackage, SealedPackage, Mapping[str, object]]:
    try:
        current_checked = validate_sealed_package(current)
        evidence = validate_sealed_package(source.evidence_package)
        evaluation = validate_sealed_package(source.evaluation_package)
    except PersistenceContractError:
        raise _error("PRESENTATION_JOIN_INVALID", "sealed_package") from None
    join = source.join_payload
    required = {
        "scope_id",
        "current_risk_calculation_id",
        "current_risk_attempt_id",
        "current_risk_calculation_manifest_digest",
        "current_risk_attempt_manifest_digest",
        "current_risk_checksum_manifest_digest",
        "current_risk_seal_digest",
        "backtest_calculation_id",
        "backtest_attempt_id",
        "backtest_calculation_manifest_digest",
        "backtest_attempt_manifest_digest",
        "backtest_checksum_manifest_digest",
        "backtest_seal_digest",
    }
    if not required.issubset(join):
        raise _error("PRESENTATION_JOIN_INVALID", "join_payload")
    if dict(source.current_scope_payload) != dict(source.backtest_scope_payload):
        raise _error("PRESENTATION_JOIN_SCOPE_MISMATCH", "scope_payload")
    scope_id = canonical_sha256_id(source.current_scope_payload)
    if (
        join["scope_id"] != scope_id
        or join["current_risk_calculation_id"] != current_checked.calculation_id
        or join["current_risk_attempt_id"] != current_checked.attempt_id
        or join["current_risk_calculation_manifest_digest"]
        != current_checked.calculation_manifest_hash
        or join["current_risk_attempt_manifest_digest"] != current_checked.attempt_manifest_hash
        or join["current_risk_checksum_manifest_digest"] != current_checked.checksum_manifest_hash
        or join["current_risk_seal_digest"] != _seal_digest(current_checked)
        # D140: the embedded backtest identities/digests name the prior evaluation,
        # not the enclosing evidence package that would create a self-seal cycle.
        or join["backtest_calculation_id"] != evaluation.calculation_id
        or join["backtest_attempt_id"] != evaluation.attempt_id
        or join["backtest_calculation_manifest_digest"] != evaluation.calculation_manifest_hash
        or join["backtest_attempt_manifest_digest"] != evaluation.attempt_manifest_hash
        or join["backtest_checksum_manifest_digest"] != evaluation.checksum_manifest_hash
        or join["backtest_seal_digest"] != _seal_digest(evaluation)
        or current_checked.attempt_status not in _PUBLIC_STATUSES
        or evidence.attempt_status not in _PUBLIC_STATUSES
        or evaluation.attempt_status not in _PUBLIC_STATUSES
    ):
        raise _error("PRESENTATION_JOIN_INVALID", "identity_or_digest")
    return current_checked, evidence, join


def _locator_response(locator: SourceCellLocator, alias: str) -> SourceCellLocatorResponseV2:
    try:
        primary_key = cast(dict[str, Any], json.loads(locator.source_primary_key_json))
        return SourceCellLocatorResponseV2(
            source_alias=cast(Any, alias),
            source_relative_path=locator.source_relative_path,
            source_schema_name=locator.source_schema_name,
            source_schema_version=locator.source_schema_version,
            source_primary_key=primary_key,
            source_field=locator.source_field,
        )
    except (json.JSONDecodeError, ValidationError):
        raise _error("PRESENTATION_SOURCE_INVALID", "source_locator") from None


def _format_policy(value: object) -> str:
    if type(value) is int:
        return "INTEGER_V1"
    if type(value) is float:
        return "DECIMAL_4DP_V1"
    if type(value) is str:
        return "IDENTIFIER_V1"
    raise _error("PRESENTATION_VALUE_INVALID", "source_value")


def _stored_backtest_value(
    source: BacktestDashboardSource,
    locator: SourceCellLocator,
) -> DashboardValueResponseV2:
    try:
        observed = source.read_evidence_cell(locator)
        public_value: object = observed
        if type(observed) is date:
            public_value = observed.isoformat()
            policy = "SESSION_DATE_V1"
        elif type(observed) is datetime:
            public_value = observed.isoformat().replace("+00:00", "Z")
            policy = "IDENTIFIER_V1"
        else:
            policy = _format_policy(observed)
        display = format_retail_display_value(cast(int | float | str, public_value), policy)
        response = DashboardValueResponseV2(
            availability="AVAILABLE",
            raw_value=cast(Any, public_value),
            display_value=display,
            format_policy_id=cast(Any, policy),
            source=_locator_response(locator, "BACKTEST"),
            reason_code=None,
        )
    except (JoinedDashboardProjectionError, ValidationError, ValueError):
        raise _error("PRESENTATION_RECONCILIATION_FAILED", "backtest_source") from None
    return response


def _unavailable_value(
    availability: Literal["NOT_AVAILABLE", "NOT_APPLICABLE", "FAILED"],
    reason_code: str,
) -> DashboardValueResponseV2:
    try:
        return DashboardValueResponseV2(
            availability=availability,
            raw_value=None,
            display_value=None,
            format_policy_id=None,
            source=None,
            reason_code=reason_code,
        )
    except ValidationError:
        raise _error("PRESENTATION_VALUE_INVALID", "unavailable_value") from None


def _alias_value(value: Mapping[str, object]) -> dict[str, object]:
    output = dict(value)
    raw_source = output.get("source")
    if raw_source is not None:
        if type(raw_source) is not dict:
            raise _error("PRESENTATION_SOURCE_INVALID", "current_risk_source")
        output["source"] = {**cast(dict[str, object], raw_source), "source_alias": "CURRENT_RISK"}
    return output


def _alias_current_risk_dashboard(
    current_dashboard: DashboardResponse,
) -> tuple[DashboardHeaderResponseV2, list[DashboardSectionResponseV2]]:
    payload = cast(dict[str, object], current_dashboard.model_dump(mode="json"))
    raw_header = cast(dict[str, Mapping[str, object]], payload["header"])
    header = DashboardHeaderResponseV2.model_validate(
        {field: _alias_value(value) for field, value in raw_header.items()}
    )
    sections: list[DashboardSectionResponseV2] = []
    for raw_section in cast(list[dict[str, object]], payload["sections"]):
        if raw_section["section_id"] == "BACKTESTING":
            continue
        section = dict(raw_section)
        section["metrics"] = [
            {**metric, "value": _alias_value(cast(Mapping[str, object], metric["value"]))}
            for metric in cast(list[dict[str, object]], section["metrics"])
        ]
        section["tables"] = [
            {
                **table,
                "rows": [
                    {
                        **row,
                        "cells": [
                            {
                                **cell,
                                "value": _alias_value(cast(Mapping[str, object], cell["value"])),
                            }
                            for cell in cast(list[dict[str, object]], row["cells"])
                        ],
                    }
                    for row in cast(list[dict[str, object]], table["rows"])
                ],
            }
            for table in cast(list[dict[str, object]], section["tables"])
        ]
        section["charts"] = [
            {
                **chart,
                "series": [
                    {
                        **series,
                        "points": [
                            {
                                **point,
                                "x": _alias_value(cast(Mapping[str, object], point["x"])),
                                "y": _alias_value(cast(Mapping[str, object], point["y"])),
                            }
                            for point in cast(list[dict[str, object]], series["points"])
                        ],
                    }
                    for series in cast(list[dict[str, object]], chart["series"])
                ],
            }
            for chart in cast(list[dict[str, object]], section["charts"])
        ]
        section["correlation_matrices"] = [
            {
                **matrix,
                "source": {
                    **cast(dict[str, object], matrix["source"]),
                    "source_alias": "CURRENT_RISK",
                },
            }
            for matrix in cast(list[dict[str, object]], section["correlation_matrices"])
        ]
        section["backtest_blocks"] = []
        sections.append(DashboardSectionResponseV2.model_validate(section))
    return header, sections


def _project_table(
    source: BacktestDashboardSource,
    table: JoinedProjectionTable,
) -> DashboardTableResponseV2:
    if not table.rows or len(table.column_ids) != len(set(table.column_ids)):
        raise _error("PRESENTATION_RESPONSE_INVALID", "backtest_table")
    return DashboardTableResponseV2(
        table_id=table.table_id,
        caption=_claim(table.caption),
        column_ids=list(table.column_ids),
        rows=[
            DashboardTableRowResponseV2(
                row_id=row.row_id,
                label=_claim(row.label),
                cells=[
                    DashboardTableCellResponseV2(
                        column_id=cell.column_id,
                        value=(
                            _stored_backtest_value(source, cell.locator)
                            if cell.availability == "AVAILABLE" and cell.locator is not None
                            else _unavailable_value(
                                cast(
                                    Literal["NOT_AVAILABLE", "NOT_APPLICABLE", "FAILED"],
                                    cell.availability,
                                ),
                                cast(str, cell.reason_code),
                            )
                        ),
                    )
                    for cell in row.cells
                ],
            )
            for row in table.rows
        ],
    )


def _project_trace(
    source: BacktestDashboardSource,
    trace: JoinedTimelineTrace,
) -> DashboardTimelineTraceResponseV2:
    # Selection is by the persistence-supplied canonical source key.  No point is
    # interpolated, aggregated, or otherwise transformed.
    ordered = sorted(trace.points, key=lambda point: point.canonical_sort_key)
    selected = ordered[-100:]
    return DashboardTimelineTraceResponseV2(
        trace_id=trace.trace_id,
        title=_claim(trace.title),
        accessible_label=_claim(trace.accessible_label),
        text_alternative=_claim(trace.text_alternative),
        total_point_count=len(ordered),
        returned_point_count=len(selected),
        truncated=len(ordered) > len(selected),
        points=[
            DashboardChartPointResponseV2(
                point_id=point.point_id,
                label=_claim(point.label),
                x=_stored_backtest_value(source, point.x_locator),
                y=_stored_backtest_value(source, point.y_locator),
            )
            for point in selected
        ],
    )


def _project_block(
    source: BacktestDashboardSource,
    block: JoinedBacktestBlock,
) -> DashboardBacktestBlockResponseV2:
    if block.interpretation is not None and block.interpretation not in _INTERPRETATIONS:
        raise _error("PRESENTATION_RESPONSE_INVALID", "interpretation")
    if block.availability == "AVAILABLE":
        metrics = [
            DashboardMetricResponseV2(
                metric_id=metric_id,
                label=_claim(label),
                unit=unit,
                value=_stored_backtest_value(source, locator),
                explanation=_claim(explanation),
                limitation=_claim(limitation),
                warning_codes=[],
            )
            for metric_id, label, unit, locator, explanation, limitation in block.metrics
        ]
        traces = [_project_trace(source, trace) for trace in block.rolling_traces]
    else:
        metrics, traces = [], []
    tables = [_project_table(source, table) for table in block.tables]
    try:
        return DashboardBacktestBlockResponseV2(
            block_id=cast(Any, block.block_id),
            availability=block.availability,
            reason_codes=list(block.reason_codes),
            interpretation=cast(Any, block.interpretation),
            metrics=metrics,
            tables=tables,
            rolling_traces=traces,
            explanations=[_claim(value) for value in block.explanations],
            limitations=[_claim(value) for value in block.limitations],
        )
    except ValidationError:
        raise _error("PRESENTATION_RESPONSE_INVALID", "backtest_block") from None


def _backtest_section(source: BacktestDashboardSource) -> DashboardSectionResponseV2:
    blocks = [_project_block(source, block) for block in source.blocks]
    return DashboardSectionResponseV2(
        section_id="BACKTESTING",
        title="Backtesting",
        availability="AVAILABLE",
        reason_code=None,
        disclosure_layers=["PLAIN_LANGUAGE", "REVIEWER_DETAIL"],
        metrics=[],
        tables=[],
        charts=[],
        correlation_matrices=[],
        backtest_blocks=blocks,
        explanations=[
            _claim("Calibration evidence compares stored forecasts with later stored realizations.")
        ],
        limitations=[
            _claim("Historical evidence is diagnostic and does not prove future calibration.")
        ],
    )


def project_joined_dashboard(
    source: BacktestDashboardSource,
    current_risk_package: SealedPackage,
) -> JoinedDashboardResponse:
    """Project one exact D140 evidence/current-risk join without recalculation."""

    current, evidence, join = _require_join(source, current_risk_package)
    try:
        current_dashboard = project_retail_dashboard(current)
        header, current_sections = _alias_current_risk_dashboard(current_dashboard)
    except ValueError:
        raise _error("PRESENTATION_JOIN_INVALID", "current_risk_projection") from None
    statuses = {
        current.attempt_status,
        evidence.attempt_status,
        source.evaluation_package.attempt_status,
    }
    warnings = sorted(set([*current_dashboard.persistent_warning_codes, *source.warning_codes]))
    if AttemptStatus.PARTIAL in statuses:
        status = "PARTIAL"
        if not warnings:
            warnings = ["BACKTEST_EVIDENCE_PARTIAL"]
    elif AttemptStatus.COMPLETED_WITH_WARNINGS in statuses or warnings:
        status = "COMPLETED_WITH_WARNINGS"
    else:
        status = "COMPLETED"
    backtest = _backtest_section(source)
    sections = [*current_sections[:4], backtest, *current_sections[4:]]
    try:
        return JoinedDashboardResponse(
            schema_version="DASHBOARD_RESPONSE_V2",
            scope_id=cast(str, join["scope_id"]),
            current_risk_calculation_id=current.calculation_id,
            current_risk_attempt_id=current.attempt_id,
            backtest_calculation_id=evidence.calculation_id,
            backtest_attempt_id=evidence.attempt_id,
            status=cast(Any, status),
            success_headline_allowed=status != "PARTIAL",
            interpretation=cast(Any, source.interpretation),
            persistent_warning_codes=warnings,
            header=header,
            sections=sections,
        )
    except ValidationError:
        raise _error("PRESENTATION_RESPONSE_INVALID", "dashboard") from None


class SealedJoinedDashboardProjector:
    """Application adapter that resolves only the attempt named by the sealed join."""

    __slots__ = ("_attempt_reader", "_backtest_reader")

    def __init__(
        self,
        *,
        attempt_reader: ExactAttemptReader,
        backtest_reader: JoinedBacktestReader,
    ) -> None:
        if not callable(getattr(attempt_reader, "read", None)) or not callable(
            getattr(backtest_reader, "read_projection", None)
        ):
            raise TypeError("joined dashboard reader ports are invalid")
        self._attempt_reader = attempt_reader
        self._backtest_reader = backtest_reader

    def project(self, package: SealedPackage) -> JoinedDashboardResponse:
        source = self._backtest_reader.read_projection(package)
        current_attempt_id = source.join_payload.get("current_risk_attempt_id")
        if type(current_attempt_id) is not str:
            raise _error("PRESENTATION_JOIN_INVALID", "current_risk_attempt_id")
        current = self._attempt_reader.read(current_attempt_id)
        return project_joined_dashboard(source, current)


def _exact_backtest_table_locator(
    validated: Any,
    table: Any,
    row: Any,
    field: str,
) -> SourceCellLocator:
    """Resolve the one physical evidence part that contains an already-stored row."""

    from equity_risk_engine.backtesting.schemas import BACKTEST_TABLE_CONTRACTS
    from equity_risk_engine.persistence.backtest_artifacts import read_backtest_source_cell

    schema_name = cast(str, table.schema_name)
    contract = BACKTEST_TABLE_CONTRACTS[schema_name]
    mapping = cast(dict[str, object], row.as_mapping())
    primary_key = {name: mapping[name] for name in contract.primary_key}
    prefix = contract.relative_path_template.split("{", 1)[0]
    candidates = sorted(
        file.relative_path
        for file in validated.package.files
        if file.relative_path.startswith(prefix)
    )
    for path in candidates:
        locator = SourceCellLocator(
            source_relative_path=path,
            source_schema_name=schema_name,
            source_schema_version="2.0",
            source_primary_key=primary_key,
            source_field=field,
        )
        try:
            observed = read_backtest_source_cell(
                validated.package,
                locator,
                expected_attempt_id=validated.package.attempt_id,
                consumed_fields_understood=True,
            )
        except ValueError:
            continue
        if type(observed) is type(mapping[field]) and observed == mapping[field]:
            return locator
    raise _error("PRESENTATION_SOURCE_INVALID", f"{schema_name}.{field}")


def _evidence_json_locator(
    evidence: Any,
    document: Mapping[str, object],
    field: str,
) -> SourceCellLocator:
    return SourceCellLocator(
        source_relative_path="backtest/backtest-evidence.v2.json",
        source_schema_name="backtest-evidence",
        source_schema_version="2.0",
        source_primary_key={
            "evidence_calculation_id": document["evidence_calculation_id"],
            "evidence_attempt_id": document["evidence_attempt_id"],
        },
        source_field=field,
    )


def _join_json_locator(
    join: Mapping[str, object],
    field: str,
) -> SourceCellLocator:
    return SourceCellLocator(
        source_relative_path="presentation/dashboard-source-join.v2.json",
        source_schema_name="dashboard-source-join",
        source_schema_version="2.0",
        source_primary_key={
            "backtest_calculation_id": join["backtest_calculation_id"],
            "backtest_attempt_id": join["backtest_attempt_id"],
        },
        source_field=field,
    )


def _first_observation_locator(
    validated: Any,
    field: str,
) -> SourceCellLocator | None:
    """Select the first canonical stored observation without deriving a new value."""

    try:
        table = validated.table("observation")
    except ValueError:
        return None
    if not table.rows:
        return None
    return _exact_backtest_table_locator(validated, table, table.rows[0], field)


def _table_projection(
    validated: Any,
    table_name: str,
    *,
    table_id: str,
    caption: str,
    fields: tuple[str, ...],
) -> JoinedProjectionTable | None:
    try:
        table = validated.table(table_name)
    except ValueError:
        return None
    rows: list[JoinedProjectionRow] = []
    for index, row in enumerate(table.rows):
        mapping = cast(dict[str, object], row.as_mapping())
        label_parts = [
            str(mapping[field])
            for field in ("metric_id", "evaluation_method", "regime", "failure_reason_code")
            if field in mapping and mapping[field] is not None
        ]
        cohort = mapping.get("cohort_index")
        row_id = (
            f"{table_name.upper()}.{index:06d}.COHORT_{cohort}"
            if type(cohort) is int
            else f"{table_name.upper()}.{index:06d}"
        )
        cells: list[JoinedProjectionCell] = []
        for field in fields:
            raw = mapping[field]
            if raw is None or type(raw) is bool:
                cells.append(
                    JoinedProjectionCell(
                        field,
                        None,
                        availability="NOT_AVAILABLE",
                        reason_code=cast(str | None, mapping.get("reason_code"))
                        or "BACKTEST_CELL_NOT_AVAILABLE",
                    )
                )
            else:
                cells.append(
                    JoinedProjectionCell(
                        field,
                        _exact_backtest_table_locator(validated, table, row, field),
                    )
                )
        rows.append(
            JoinedProjectionRow(
                row_id=row_id,
                label=" · ".join(label_parts) or f"Stored {table_name} row {index + 1}",
                cells=tuple(cells),
            )
        )
    if not rows:
        return None
    return JoinedProjectionTable(
        table_id=table_id,
        caption=caption,
        column_ids=fields,
        rows=tuple(rows),
    )


def _cohort_projection(
    validated: Any,
    reason_codes: tuple[str, ...],
    *,
    available: bool,
) -> JoinedProjectionTable:
    fields = (
        "cohort_index",
        "confidence_level",
        "scheduled_origin_count",
        "complete_origin_count",
        "gap_count",
        "evidence_tier",
        "tier_cap_reason_code",
    )
    if not available:
        if not reason_codes:
            raise _error("PRESENTATION_JOIN_INVALID", "cohort_reason_codes")
        reason = reason_codes[0]
        return JoinedProjectionTable(
            table_id="BACKTEST_TEN_SESSION_COHORTS_TABLE",
            caption="All ten immutable ten-session cohorts and their stored evidence states.",
            column_ids=fields,
            rows=tuple(
                JoinedProjectionRow(
                    row_id=f"COHORT_{index}",
                    label=f"Cohort {index}",
                    cells=tuple(
                        JoinedProjectionCell(
                            field,
                            None,
                            availability="NOT_AVAILABLE",
                            reason_code=reason,
                        )
                        for field in fields
                    ),
                )
                for index in range(10)
            ),
        )
    projected = _table_projection(
        validated,
        "cohort",
        table_id="BACKTEST_TEN_SESSION_COHORTS_TABLE",
        caption="All ten immutable ten-session cohorts and their stored evidence states.",
        fields=fields,
    )
    observed = (
        set()
        if projected is None
        else {
            int(row.row_id.rsplit("COHORT_", 1)[1])
            for row in projected.rows
            if "COHORT_" in row.row_id
        }
    )
    if observed == set(range(10)) and projected is not None:
        return projected
    raise _error("PRESENTATION_SOURCE_INVALID", "cohort")


def _rolling_traces(validated: Any) -> tuple[JoinedTimelineTrace, ...]:
    try:
        table = validated.table("rolling")
    except ValueError:
        return ()
    groups: dict[tuple[object, ...], list[Any]] = {}
    group_fields = (
        "protocol_calculation_id",
        "horizon_sessions",
        "model_id",
        "evaluation_method",
        "confidence_level",
        "metric_id",
        "slice_type",
        "slice_id",
        "window_size",
    )
    for row in table.rows:
        mapping = cast(dict[str, object], row.as_mapping())
        if mapping["estimate"] is None:
            continue
        groups.setdefault(tuple(mapping[field] for field in group_fields), []).append(row)
    traces: list[JoinedTimelineTrace] = []
    ordered_groups = sorted(groups.items(), key=lambda item: str(item[0]))
    for trace_index, (key, rows) in enumerate(ordered_groups):
        points = []
        for point_index, row in enumerate(rows):
            mapping = cast(dict[str, object], row.as_mapping())
            session = cast(date, mapping["window_end_session"])
            points.append(
                JoinedTimelinePoint(
                    point_id=f"ROLLING_{trace_index:03d}_POINT_{point_index:06d}",
                    label=f"Stored window ending {session.isoformat()}",
                    canonical_sort_key=session.isoformat(),
                    x_locator=_exact_backtest_table_locator(
                        validated, table, row, "window_end_session"
                    ),
                    y_locator=_exact_backtest_table_locator(validated, table, row, "estimate"),
                )
            )
        if points:
            traces.append(
                JoinedTimelineTrace(
                    trace_id=f"ROLLING_TRACE_{trace_index:03d}",
                    title=(f"Stored {key[8]}-session {key[5]} evidence for {key[3]}"),
                    accessible_label=(f"Stored rolling evidence timeline {trace_index + 1}"),
                    text_alternative=(
                        "The accompanying table lists the same stored points in canonical order."
                    ),
                    points=tuple(points),
                )
            )
    return tuple(traces)


def _build_presentation_blocks(
    evidence: Any,
    document: Mapping[str, object],
    join: Mapping[str, object] | None = None,
) -> tuple[JoinedBacktestBlock, ...]:
    raw_blocks = document.get("presentation_blocks")
    if type(raw_blocks) is not list or len(raw_blocks) != 9:
        raise _error("PRESENTATION_JOIN_INVALID", "presentation_blocks")
    try:
        typed_blocks = tuple(
            EvidencePresentationBlock(
                block_id=EvidencePresentationBlockId(cast(str, row["block_id"])),
                availability=EvidenceBlockAvailability(cast(str, row["availability"])),
                reason_codes=tuple(cast(list[str], row["reason_codes"])),
                interpretation=(
                    None
                    if row["interpretation"] is None
                    else CalibrationEvidenceInterpretation(cast(str, row["interpretation"]))
                ),
            )
            for row in cast(list[dict[str, object]], raw_blocks)
        )
    except (KeyError, TypeError, ValueError):
        raise _error("PRESENTATION_JOIN_INVALID", "presentation_blocks") from None
    if tuple(block.block_id for block in typed_blocks) != EVIDENCE_PRESENTATION_BLOCK_ORDER:
        raise _error("PRESENTATION_JOIN_INVALID", "presentation_blocks")
    output: list[JoinedBacktestBlock] = []
    for state in typed_blocks:
        block_id = state.block_id.value
        availability = state.availability.value
        reason_codes = state.reason_codes
        interpretation = None if state.interpretation is None else state.interpretation.value
        metrics: tuple[tuple[str, str, str, SourceCellLocator, str, str], ...] = ()
        tables: tuple[JoinedProjectionTable, ...] = ()
        traces: tuple[JoinedTimelineTrace, ...] = ()
        if block_id == "BACKTEST_EVIDENCE_SUMMARY":
            metrics = tuple(
                (
                    field,
                    label,
                    unit,
                    _evidence_json_locator(evidence, document, field),
                    explanation,
                    limitation,
                )
                for field, label, unit, explanation, limitation in (
                    (
                        "aggregate_interpretation",
                        "Aggregate interpretation",
                        "INTERPRETATION",
                        "Stored aggregate calibration interpretation.",
                        "Historical evidence is diagnostic and can change.",
                    ),
                    (
                        "one_session_evidence_class",
                        "One-session evidence class",
                        "EVIDENCE_CLASS",
                        "Stored one-session evidence-depth class.",
                        "Evidence depth does not establish future calibration.",
                    ),
                    (
                        "ten_session_evidence_tier",
                        "Ten-session evidence tier",
                        "EVIDENCE_TIER",
                        "Stored overlapping-horizon evidence tier.",
                        "Ten-session evidence remains diagnostic and overlap-aware.",
                    ),
                )
            )
        elif block_id == "BACKTEST_COMPLETENESS":
            metrics = tuple(
                (
                    field,
                    label,
                    "COUNT",
                    _evidence_json_locator(evidence, document, field),
                    "Stored terminal completeness evidence.",
                    "Missing or excluded rows are never filled.",
                )
                for field, label in (
                    ("complete_origin_count", "Complete origins"),
                    ("inferential_origin_count", "Inferential origins"),
                    ("short_segment_exclusion_count", "Short-segment exclusions"),
                )
            )
            first_observation_target = _first_observation_locator(evidence, "target_session")
            if first_observation_target is not None:
                metrics += (
                    (
                        "first_canonical_observation_target",
                        "First canonical observation target",
                        "SESSION_DATE",
                        first_observation_target,
                        "First target in the canonical stored observation ledger.",
                        "This is a stored schedule anchor, not a completeness estimate.",
                    ),
                )
        elif block_id == "BACKTEST_PRIMARY_SCREENS":
            table = _table_projection(
                evidence,
                "summary",
                table_id="BACKTEST_PRIMARY_SCREENS_TABLE",
                caption="Stored primary-screen statistics and cautious classifications.",
                fields=(
                    "metric_id",
                    "availability",
                    "observation_count",
                    "estimate",
                    "interval_lower",
                    "interval_upper",
                    "p_value",
                    "classification",
                ),
            )
            tables = () if table is None else (table,)
        elif block_id == "BACKTEST_SCORE_COMPARISONS":
            table = _table_projection(
                evidence,
                "score-comparison",
                table_id="BACKTEST_SCORE_COMPARISONS_TABLE",
                caption="Stored paired score comparisons with multiplicity evidence.",
                fields=(
                    "score_id",
                    "candidate_evaluation_method",
                    "challenger_evaluation_method",
                    "availability",
                    "observation_count",
                    "estimate",
                    "interval_lower",
                    "interval_upper",
                    "p_value",
                    "adjusted_p_value",
                    "classification",
                ),
            )
            tables = () if table is None else (table,)
        elif block_id == "BACKTEST_ROLLING_TIMELINES_60_250":
            traces = _rolling_traces(evidence)
        elif block_id == "BACKTEST_REGIMES":
            table = _table_projection(
                evidence,
                "regime",
                table_id="BACKTEST_REGIMES_TABLE",
                caption="Stored ex-ante SPY regime evidence.",
                fields=(
                    "regime",
                    "metric_id",
                    "availability",
                    "observation_count",
                    "estimate",
                    "interval_lower",
                    "interval_upper",
                    "classification",
                ),
            )
            tables = () if table is None else (table,)
        elif block_id == "BACKTEST_TEN_SESSION_COHORTS":
            tables = (
                _cohort_projection(
                    evidence,
                    reason_codes,
                    available=availability == "AVAILABLE",
                ),
            )
        elif block_id == "BACKTEST_FAILURE_COUNTS":
            table = _table_projection(
                evidence,
                "failure-count",
                table_id="BACKTEST_FAILURE_COUNTS_TABLE",
                caption="Stored excluded and failed-row reason counts.",
                fields=("failure_reason_code", "failure_count"),
            )
            tables = () if table is None else (table,)
        elif block_id == "BACKTEST_LINEAGE":
            if join is None:
                raise _error("PRESENTATION_JOIN_INVALID", "dashboard_source_join")
            metrics = tuple(
                (
                    field,
                    label,
                    "IDENTIFIER",
                    _evidence_json_locator(evidence, document, field),
                    "Exact sealed backtest lineage.",
                    "Identity supports reproducibility and does not change evidence meaning.",
                )
                for field, label in (
                    ("protocol_calculation_id", "Protocol calculation"),
                    ("evidence_calculation_id", "Evidence calculation"),
                    ("evidence_attempt_id", "Evidence attempt"),
                    ("stream_contract_id", "Stream contract"),
                    ("multiplicity_policy_id", "Multiplicity policy"),
                )
            )
            metrics += (
                (
                    "evaluation_calculation_id",
                    "Evaluation calculation",
                    "IDENTIFIER",
                    _join_json_locator(join, "backtest_calculation_id"),
                    "Exact sealed backtest lineage.",
                    "Identity supports reproducibility and does not change evidence meaning.",
                ),
                (
                    "evaluation_attempt_id",
                    "Evaluation attempt",
                    "IDENTIFIER",
                    _join_json_locator(join, "backtest_attempt_id"),
                    "Exact sealed backtest lineage.",
                    "Identity supports reproducibility and does not change evidence meaning.",
                ),
            )
        output.append(
            JoinedBacktestBlock(
                block_id=block_id,
                availability=cast(
                    Literal["AVAILABLE", "NOT_AVAILABLE", "NOT_APPLICABLE", "FAILED"],
                    availability,
                ),
                reason_codes=reason_codes,
                interpretation=interpretation,
                metrics=metrics if availability == "AVAILABLE" else (),
                tables=(
                    tables
                    if availability == "AVAILABLE" or block_id == "BACKTEST_TEN_SESSION_COHORTS"
                    else ()
                ),
                rolling_traces=traces if availability == "AVAILABLE" else (),
            )
        )
    return tuple(output)


def _exact_reference(
    document: Mapping[str, object],
    field: str,
    *,
    expected_run_type: str,
) -> dict[str, object]:
    reference = document.get(field)
    if (
        type(reference) is not dict
        or reference.get("run_type") != expected_run_type
        or type(reference.get("attempt_id")) is not str
    ):
        raise _error("PRESENTATION_JOIN_INVALID", field)
    return cast(dict[str, object], reference)


def _source_references(
    document: Mapping[str, object],
    field: str,
    *,
    expected_run_types: frozenset[str],
) -> tuple[dict[str, object], ...]:
    rows = document.get(field)
    if type(rows) is not list:
        raise _error("PRESENTATION_JOIN_INVALID", field)
    references: list[dict[str, object]] = []
    for row in cast(list[object], rows):
        if type(row) is not dict or "package_reference" not in row:
            raise _error("PRESENTATION_JOIN_INVALID", field)
        reference = row["package_reference"]
        if reference is None:
            continue
        if (
            type(reference) is not dict
            or reference.get("run_type") not in expected_run_types
            or type(reference.get("attempt_id")) is not str
        ):
            raise _error("PRESENTATION_JOIN_INVALID", field)
        references.append(cast(dict[str, object], reference))
    attempt_ids = [cast(str, reference["attempt_id"]) for reference in references]
    if len(attempt_ids) != len(set(attempt_ids)):
        raise _error("PRESENTATION_JOIN_INVALID", field)
    return tuple(references)


class PersistenceJoinedBacktestReader:
    """Adapt M6-007's exact graph/source-cell API to the presentation port."""

    __slots__ = ("_attempt_reader",)

    def __init__(self, attempt_reader: ExactAttemptReader) -> None:
        if not callable(getattr(attempt_reader, "read", None)):
            raise TypeError("joined backtest exact-attempt reader is invalid")
        self._attempt_reader = attempt_reader

    def read_projection(self, package: SealedPackage) -> BacktestDashboardSource:
        from equity_risk_engine.persistence.backtest_artifacts import (
            BacktestPackageDependencies,
            read_backtest_source_cell,
            validate_backtest_evaluation_package,
            validate_backtest_evidence_package,
            validate_backtest_graph,
        )
        from equity_risk_engine.persistence.retail_results import (
            validate_retail_result_package,
        )

        try:
            evidence = validate_backtest_evidence_package(package)
            evidence_document = cast(dict[str, object], evidence.document("backtest-evidence"))
            evaluation_reference = _exact_reference(
                evidence_document,
                "evaluation_reference",
                expected_run_type="BACKTEST_EVALUATION_SNAPSHOT",
            )
            evaluation_package = self._attempt_reader.read(evaluation_reference["attempt_id"])
            evaluation = validate_backtest_evaluation_package(evaluation_package)
            evaluation_document = cast(
                dict[str, object], evaluation.document("backtest-evaluation")
            )
            evaluation_protocol_reference = _exact_reference(
                evaluation_document,
                "protocol_reference",
                expected_run_type="BACKTEST_PROTOCOL",
            )
            if evidence_document.get(
                "protocol_calculation_id"
            ) != evaluation_protocol_reference.get("calculation_id"):
                raise _error("PRESENTATION_JOIN_INVALID", "protocol_reference")
            protocol_package = self._attempt_reader.read(
                evaluation_protocol_reference["attempt_id"]
            )
            forecast_references = _source_references(
                evaluation_document,
                "forecast_sources",
                expected_run_types=frozenset({"BACKTEST_FORECAST"}),
            )
            forecasts = tuple(
                self._attempt_reader.read(reference["attempt_id"])
                for reference in forecast_references
            )
            realization_references = _source_references(
                evaluation_document,
                "realization_sources",
                expected_run_types=frozenset({"HPL_REALIZATION", "TOTAL_RETURN_REALIZATION"}),
            )
            realizations = tuple(
                self._attempt_reader.read(reference["attempt_id"])
                for reference in realization_references
            )
            current_reference = _exact_reference(
                evaluation_document,
                "source_daily_risk_reference",
                expected_run_type="DAILY_RISK",
            )
            current = self._attempt_reader.read(current_reference["attempt_id"])
            predecessor_reference = evaluation_document.get("predecessor_reference")
            if predecessor_reference is None:
                predecessors: tuple[SealedPackage, ...] = ()
            else:
                if type(predecessor_reference) is not dict:
                    raise _error("PRESENTATION_JOIN_INVALID", "predecessor_reference")
                checked_predecessor = _exact_reference(
                    {"reference": predecessor_reference},
                    "reference",
                    expected_run_type="BACKTEST_EVALUATION_SNAPSHOT",
                )
                predecessors = (self._attempt_reader.read(checked_predecessor["attempt_id"]),)
            graph = validate_backtest_graph(
                BacktestPackageDependencies(
                    protocol=protocol_package,
                    forecasts=forecasts,
                    realizations=realizations,
                    evaluation=evaluation_package,
                    predecessor_evaluations=predecessors,
                    evidence=package,
                    current_risk=current,
                )
            )
            join = cast(dict[str, object], evidence.document("dashboard-source-join"))
            protocol = cast(dict[str, object], graph.protocol.document("backtest-protocol"))
            current_extension = validate_retail_result_package(current)
        except (KeyError, PersistenceContractError, TypeError, ValueError):
            raise _error("PRESENTATION_JOIN_INVALID", "backtest_graph") from None
        context = current_extension.context
        benchmark = context.get("benchmark")
        if type(benchmark) is not dict:
            raise _error("PRESENTATION_JOIN_INVALID", "current_risk_benchmark")
        current_provider_vintage_id = context.get("provider_vintage_id")
        current_benchmark_provider_vintage_id = benchmark.get("provider_vintage_id")
        if (
            join.get("source_aliases") != ["CURRENT_RISK", "BACKTEST"]
            or join.get("portfolio_currency") != "USD"
            or join.get("provider_policy_id") != context["provider_policy_id"]
            or join.get("provider_policy_id") != protocol["provider_policy_id"]
            or join.get("current_risk_provider_vintage_id") != current_provider_vintage_id
            or join.get("current_risk_benchmark_provider_vintage_id")
            != current_benchmark_provider_vintage_id
            or join.get("backtest_provider_vintage_domain_id")
            != protocol["provider_vintage_domain_id"]
            or join.get("calendar_id") != context["calendar_id"]
            or join.get("calendar_id") != protocol["calendar_id"]
            or join.get("calendar_version") != context["calendar_version"]
            or join.get("calendar_version") != protocol["calendar_version"]
            or join.get("current_risk_portfolio_mode") != context["portfolio_mode"]
            or join.get("current_risk_historical_mode") != context["historical_mode"]
            or join.get("backtest_portfolio_mode") != protocol["portfolio_mode"]
            or join.get("backtest_historical_mode") != protocol["historical_mode"]
            or join.get("realization_policy_ids") != protocol["realization_policy_ids"]
        ):
            raise _error("PRESENTATION_JOIN_SCOPE_MISMATCH", "scope_dimensions")
        scope_payload: dict[str, object] = {
            "calendar_id": join["calendar_id"],
            "calendar_version": join["calendar_version"],
            "backtest_historical_mode": join["backtest_historical_mode"],
            "backtest_portfolio_mode": join["backtest_portfolio_mode"],
            "backtest_provider_vintage_domain_id": join["backtest_provider_vintage_domain_id"],
            "current_risk_benchmark_provider_vintage_id": (current_benchmark_provider_vintage_id),
            "current_risk_historical_mode": join["current_risk_historical_mode"],
            "current_risk_portfolio_mode": join["current_risk_portfolio_mode"],
            "current_risk_provider_vintage_id": current_provider_vintage_id,
            "entered_notional": context["portfolio_amount"],
            "entered_target_weights": [
                {"security_id": row["security_id"], "weight": row["weight"]}
                for row in current_extension.holdings
            ],
            "ordered_risk_factor_ids": context["ordered_risk_factor_ids"],
            "ordered_security_ids": context["ordered_security_ids"],
            "portfolio_currency": join["portfolio_currency"],
            "provider_policy_id": join["provider_policy_id"],
            "realization_policy_ids": join["realization_policy_ids"],
        }
        scope_id = canonical_sha256_id(scope_payload)
        if (
            join.get("scope_id") != scope_id
            or protocol.get("retail_portfolio_scope_id") != scope_id
        ):
            raise _error("PRESENTATION_JOIN_SCOPE_MISMATCH", "scope_id")
        blocks = _build_presentation_blocks(evidence, evidence_document, join)
        try:
            aggregate_interpretation = CalibrationEvidenceInterpretation(
                cast(str, evidence_document["aggregate_interpretation"])
            )
        except (KeyError, TypeError, ValueError):
            raise _error("PRESENTATION_JOIN_INVALID", "aggregate_interpretation") from None
        warning_codes = tuple(sorted({reason for block in blocks for reason in block.reason_codes}))

        def read_evidence_cell(locator: SourceCellLocator) -> object:
            return read_backtest_source_cell(
                evidence.package,
                locator,
                expected_attempt_id=evidence.package.attempt_id,
                consumed_fields_understood=True,
            )

        return BacktestDashboardSource(
            evidence_package=evidence.package,
            evaluation_package=evaluation.package,
            join_payload=join,
            current_scope_payload=scope_payload,
            backtest_scope_payload=scope_payload,
            blocks=blocks,
            warning_codes=warning_codes,
            interpretation=aggregate_interpretation.value,
            read_evidence_cell=read_evidence_cell,
        )


__all__ = [
    "BacktestDashboardSource",
    "JoinedBacktestBlock",
    "JoinedBacktestReader",
    "JoinedDashboardProjectionError",
    "JoinedProjectionCell",
    "JoinedProjectionRow",
    "JoinedProjectionTable",
    "JoinedTimelinePoint",
    "JoinedTimelineTrace",
    "PersistenceJoinedBacktestReader",
    "SealedJoinedDashboardProjector",
    "project_joined_dashboard",
]
