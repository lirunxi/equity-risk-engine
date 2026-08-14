"""Exact sealed-attempt projection into the immutable retail dashboard response.

This module formats, labels, and arranges already-stored cells. It performs no
portfolio, return, contribution, scenario, tail, or risk calculation.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Final, Literal, cast

from pydantic import ValidationError

from equity_risk_engine.api.schemas import (
    DashboardChartPointResponse,
    DashboardChartResponse,
    DashboardChartSeriesResponse,
    DashboardCorrelationMatrixResponse,
    DashboardCorrelationSourceResponse,
    DashboardHeaderResponse,
    DashboardMetricResponse,
    DashboardResponse,
    DashboardSectionResponse,
    DashboardTableCellResponse,
    DashboardTableResponse,
    DashboardTableRowResponse,
    DashboardValueResponse,
    SourceCellLocatorResponse,
)
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.persistence.contracts import SourceCellLocator, read_source_cell
from equity_risk_engine.persistence.retail_results import (
    RETAIL_ANALYTICS_SCHEMA_NAME,
    RETAIL_ARTIFACT_PATHS,
    RETAIL_CORRELATION_SCHEMA_NAME,
    RETAIL_HOLDING_SCHEMA_NAME,
    RETAIL_RESULT_CONTEXT_SCHEMA_NAME,
    RETAIL_RESULT_SCHEMA_VERSION,
    RetailM4DisplayCellEvidence,
    RetailM4TailEpisodeEvidence,
    ValidatedRetailResultExtension,
    extract_retail_m4_display_evidence,
    retail_source_cell_read_session,
    validate_retail_result_package,
)
from equity_risk_engine.presentation.contracts import require_permitted_claim

_PUBLIC_STATUSES: Final = {
    AttemptStatus.COMPLETED,
    AttemptStatus.COMPLETED_WITH_WARNINGS,
    AttemptStatus.PARTIAL,
}
_DISCLOSURE_LAYERS: Final = ["PLAIN_LANGUAGE", "REVIEWER_DETAIL"]

_SECTION_TITLES: Final = {
    "PORTFOLIO_BUILDER": "Portfolio",
    "ANALYSIS_OVERVIEW": "Analysis overview",
    "RISK_AND_MODEL_COMPARISON": "Risk and model comparison",
    "RISK_DRIVERS": "Risk drivers",
    "BACKTESTING": "Backtesting",
    "DATA_METHODOLOGY_AND_LINEAGE": "Data, methodology, and lineage",
}

_METHOD_LABELS: Final = {
    "ANALYTICAL": "Delta-normal analytical",
    "ANALYTICAL_DELTA_T": "Analytical delta-t",
    "DETERMINISTIC_FILTERED_HISTORICAL_1D": "Deterministic filtered historical",
    "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D": (
        "Deterministic recursive filtered historical"
    ),
    "DIRECT_HISTORICAL_10D_CONTROL": "Direct historical control",
    "EMPIRICAL_HISTORICAL": "Historical simulation",
    "NORMAL_MONTE_CARLO_VALIDATION": "Normal Monte Carlo validation",
}

_OVERVIEW_METADATA: Final = {
    "annualized_portfolio_volatility": (
        "Annualized volatility",
        "Estimated variability of the current target-weight mix over the latest 252 sessions.",
        "A backward-looking variability estimate, not a loss limit or forecast guarantee.",
    ),
    "maximum_drawdown": (
        "Historical maximum drawdown",
        "Largest peak-to-trough decline in the reconstructed current target-weight mix.",
        "Not actual historical holdings or performance and not a maximum loss.",
    ),
    "spy_beta": (
        "SPY beta",
        "Same-session sensitivity of the reconstructed portfolio return to pinned SPY.",
        "SPY is a broad-market benchmark and does not explain every source of risk.",
    ),
    "spy_correlation": (
        "SPY correlation",
        "Same-session co-movement of the reconstructed portfolio return with pinned SPY.",
        "Correlation can change and does not establish causation.",
    ),
    "hhi": (
        "Holding concentration (HHI)",
        "Weight concentration across the current portfolio mix.",
        "This is holding concentration; no sector taxonomy is inferred.",
    ),
    "effective_holdings": (
        "Effective holdings",
        "The concentration-adjusted number of holdings implied by current weights.",
        "This count describes weight concentration, not independent risk sources.",
    ),
    "diversification_benefit_absolute": (
        "Diversification benefit",
        "Weighted standalone annualized volatility minus portfolio annualized volatility.",
        "A current-mix historical estimate that can change with correlations.",
    ),
    "diversification_benefit_relative": (
        "Relative diversification benefit",
        "Diversification benefit relative to weighted standalone volatility.",
        "Unavailable when the weighted standalone volatility denominator is zero.",
    ),
}

_DRIVER_METADATA: Final = {
    "sector_concentration": (
        "Sector concentration",
        "A governed sector taxonomy is not available from the accepted data source.",
        "No sector is inferred from ticker, name, or exchange.",
    ),
    "scenario_var_contribution": (
        "Scenario VaR contribution",
        "Scenario VaR contribution is not an available Release 1 measure.",
        "Scenario ES contribution is not relabeled as VaR contribution.",
    ),
}


class RetailDashboardProjectionError(ValueError):
    """Stable projection failure with no raw artifact or provider context."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


class SealedRetailDashboardProjector:
    """Stateless application-port adapter for the presentation projection."""

    __slots__ = ()

    def project(self, package: object) -> DashboardResponse:
        return project_retail_dashboard(package)


def _error(code: str, field: str) -> RetailDashboardProjectionError:
    return RetailDashboardProjectionError(FailureCode(code), field=field)


def _claim(value: str) -> str:
    try:
        return require_permitted_claim(value)
    except ValueError:
        raise _error("PRESENTATION_CLAIM_PROHIBITED", "copy") from None


def _locator_response(locator: SourceCellLocator) -> SourceCellLocatorResponse:
    try:
        primary_key = json.loads(locator.source_primary_key_json)
    except json.JSONDecodeError:
        raise _error("PRESENTATION_SOURCE_INVALID", "source_primary_key") from None
    try:
        return SourceCellLocatorResponse(
            source_relative_path=locator.source_relative_path,
            source_schema_name=locator.source_schema_name,
            source_schema_version=locator.source_schema_version,
            source_primary_key=cast(dict[str, Any], primary_key),
            source_field=locator.source_field,
        )
    except ValidationError:
        raise _error("PRESENTATION_SOURCE_INVALID", "source_locator") from None


def _context_locator(extension: ValidatedRetailResultExtension, field: str) -> SourceCellLocator:
    return SourceCellLocator(
        source_relative_path=RETAIL_ARTIFACT_PATHS[RETAIL_RESULT_CONTEXT_SCHEMA_NAME],
        source_schema_name=RETAIL_RESULT_CONTEXT_SCHEMA_NAME,
        source_schema_version=RETAIL_RESULT_SCHEMA_VERSION,
        source_primary_key={
            "attempt_id": extension.package.attempt_id,
            "calculation_id": extension.package.calculation_id,
        },
        source_field=field,
    )


def _analytics_locator(metric_id: str, field: str = "raw_value") -> SourceCellLocator:
    return SourceCellLocator(
        source_relative_path=RETAIL_ARTIFACT_PATHS[RETAIL_ANALYTICS_SCHEMA_NAME],
        source_schema_name=RETAIL_ANALYTICS_SCHEMA_NAME,
        source_schema_version=RETAIL_RESULT_SCHEMA_VERSION,
        source_primary_key={"metric_id": metric_id},
        source_field=field,
    )


def _holding_locator(security_id: str, field: str) -> SourceCellLocator:
    return SourceCellLocator(
        source_relative_path=RETAIL_ARTIFACT_PATHS[RETAIL_HOLDING_SCHEMA_NAME],
        source_schema_name=RETAIL_HOLDING_SCHEMA_NAME,
        source_schema_version=RETAIL_RESULT_SCHEMA_VERSION,
        source_primary_key={"security_id": security_id},
        source_field=field,
    )


def _sibling_locator(locator: SourceCellLocator, field: str) -> SourceCellLocator:
    return SourceCellLocator(
        source_relative_path=locator.source_relative_path,
        source_schema_name=locator.source_schema_name,
        source_schema_version=locator.source_schema_version,
        source_primary_key=json.loads(locator.source_primary_key_json),
        source_field=field,
    )


def _quantized(value: int | float, places: int) -> str:
    quantizer = Decimal(1).scaleb(-places)
    return format(Decimal(str(value)).quantize(quantizer, rounding=ROUND_HALF_UP), f",.{places}f")


def format_retail_display_value(value: int | float | str, policy: str) -> str:
    """Apply the one accepted retail display policy without changing source values."""

    if policy == "USD_AMOUNT_2DP_V1" and type(value) in {int, float}:
        return f"${_quantized(cast(int | float, value), 2)}"
    if policy == "PORTFOLIO_PERCENT_2DP_V1" and type(value) in {int, float}:
        return f"{_quantized(cast(int | float, value) * 100.0, 2)}%"
    if policy == "DECIMAL_4DP_V1" and type(value) in {int, float}:
        return _quantized(cast(int | float, value), 4)
    if policy == "INTEGER_V1" and type(value) is int:
        return f"{value:,d}"
    if policy == "SESSION_DATE_V1" and type(value) is str:
        try:
            if date.fromisoformat(value).isoformat() == value:
                return value
        except ValueError:
            pass
    if policy == "IDENTIFIER_V1" and type(value) is str:
        return value
    raise _error("PRESENTATION_FORMAT_POLICY_MISMATCH", "format_policy_id")


def _available_value(
    extension: ValidatedRetailResultExtension,
    *,
    raw_value: int | float | str,
    policy: Literal[
        "USD_AMOUNT_2DP_V1",
        "PORTFOLIO_PERCENT_2DP_V1",
        "DECIMAL_4DP_V1",
        "INTEGER_V1",
        "SESSION_DATE_V1",
        "IDENTIFIER_V1",
    ],
    source_locator: SourceCellLocator,
    source_raw_value: object | None = None,
) -> DashboardValueResponse:
    try:
        observed = read_source_cell(
            extension.package,
            source_locator,
            expected_attempt_id=extension.package.attempt_id,
            consumed_fields_understood=True,
        )
    except ValueError:
        raise _error("PRESENTATION_RECONCILIATION_FAILED", "source") from None
    expected_source = raw_value if source_raw_value is None else source_raw_value
    if type(observed) is not type(expected_source) or observed != expected_source:
        raise _error("PRESENTATION_RECONCILIATION_FAILED", "raw_value")
    try:
        return DashboardValueResponse(
            availability="AVAILABLE",
            raw_value=raw_value,
            display_value=format_retail_display_value(raw_value, policy),
            format_policy_id=policy,
            source=_locator_response(source_locator),
            reason_code=None,
        )
    except ValidationError:
        raise _error("PRESENTATION_VALUE_INVALID", "value") from None


def _source_value(
    extension: ValidatedRetailResultExtension,
    *,
    policy: Literal[
        "USD_AMOUNT_2DP_V1",
        "PORTFOLIO_PERCENT_2DP_V1",
        "DECIMAL_4DP_V1",
        "INTEGER_V1",
        "SESSION_DATE_V1",
        "IDENTIFIER_V1",
    ],
    source_locator: SourceCellLocator,
) -> DashboardValueResponse:
    """Read one already-stored scalar and immediately reconcile the public value."""

    try:
        observed = read_source_cell(
            extension.package,
            source_locator,
            expected_attempt_id=extension.package.attempt_id,
            consumed_fields_understood=True,
        )
    except ValueError:
        raise _error("PRESENTATION_RECONCILIATION_FAILED", "source") from None
    if type(observed) not in {int, float, str}:
        raise _error("PRESENTATION_VALUE_INVALID", "source_value")
    return _available_value(
        extension,
        raw_value=cast(int | float | str, observed),
        policy=policy,
        source_locator=source_locator,
    )


def _unavailable_value(availability: str, reason_code: str) -> DashboardValueResponse:
    try:
        return DashboardValueResponse(
            availability=cast(Any, availability),
            raw_value=None,
            display_value=None,
            format_policy_id=None,
            source=None,
            reason_code=reason_code,
        )
    except ValidationError:
        raise _error("PRESENTATION_VALUE_INVALID", "availability") from None


def _metric(
    *,
    metric_id: str,
    label: str,
    unit: str,
    value: DashboardValueResponse,
    explanation: str,
    limitation: str,
) -> DashboardMetricResponse:
    warning_codes = [] if value.reason_code is None else [value.reason_code]
    return DashboardMetricResponse(
        metric_id=metric_id,
        label=_claim(label),
        unit=unit,
        value=value,
        explanation=_claim(explanation),
        limitation=_claim(limitation),
        warning_codes=warning_codes,
    )


def _metric_policy(
    unit: str,
) -> Literal["PORTFOLIO_PERCENT_2DP_V1", "DECIMAL_4DP_V1", "INTEGER_V1"]:
    if unit in {"PORTFOLIO_FRACTION", "ANNUALIZED_FRACTION"}:
        return "PORTFOLIO_PERCENT_2DP_V1"
    if unit == "COUNT":
        return "DECIMAL_4DP_V1"
    return "DECIMAL_4DP_V1"


def _metric_from_row(
    extension: ValidatedRetailResultExtension,
    row: dict[str, Any],
    *,
    label: str,
    explanation: str,
    limitation: str,
) -> DashboardMetricResponse:
    metric_id = cast(str, row["metric_id"])
    availability = cast(str, row["availability"])
    if availability == "AVAILABLE":
        raw_value = row["raw_value"]
        if type(raw_value) not in {int, float}:
            raise _error("PRESENTATION_VALUE_INVALID", metric_id)
        value = _available_value(
            extension,
            raw_value=cast(int | float, raw_value),
            policy=_metric_policy(cast(str, row["unit"])),
            source_locator=_analytics_locator(metric_id),
        )
    else:
        value = _unavailable_value(availability, cast(str, row["reason_code"]))
    return _metric(
        metric_id=metric_id,
        label=label,
        unit=cast(str, row["unit"]),
        value=value,
        explanation=explanation,
        limitation=limitation,
    )


def _section(
    section_id: str,
    *,
    metrics: Iterable[DashboardMetricResponse] = (),
    tables: Iterable[DashboardTableResponse] = (),
    charts: Iterable[DashboardChartResponse] = (),
    correlations: Iterable[DashboardCorrelationMatrixResponse] = (),
    explanations: Iterable[str],
    limitations: Iterable[str],
    availability: str = "AVAILABLE",
    reason_code: str | None = None,
) -> DashboardSectionResponse:
    return DashboardSectionResponse(
        section_id=cast(Any, section_id),
        title=_SECTION_TITLES[section_id],
        availability=cast(Any, availability),
        reason_code=reason_code,
        disclosure_layers=cast(Any, _DISCLOSURE_LAYERS),
        metrics=list(metrics),
        tables=list(tables),
        charts=list(charts),
        correlation_matrices=list(correlations),
        explanations=[_claim(value) for value in explanations],
        limitations=[_claim(value) for value in limitations],
    )


def _header(extension: ValidatedRetailResultExtension) -> DashboardHeaderResponse:
    context = extension.context
    target_sessions = cast(list[dict[str, Any]], context["target_sessions"])
    target_value = next(
        cast(str, row["target_session"]) for row in target_sessions if row["horizon_sessions"] == 10
    )
    method_versions = cast(str | None, context["headline_method_model_version"])
    scenario_block = cast(str, context["headline_scenario_block_count"])
    return DashboardHeaderResponse(
        portfolio_amount=_available_value(
            extension,
            raw_value=cast(float, context["portfolio_amount"]),
            policy="USD_AMOUNT_2DP_V1",
            source_locator=_context_locator(extension, "portfolio_amount"),
        ),
        market_session=_available_value(
            extension,
            raw_value=cast(str, context["as_of_session"]),
            policy="SESSION_DATE_V1",
            source_locator=_context_locator(extension, "as_of_session"),
        ),
        market_cutoff=_available_value(
            extension,
            raw_value=cast(str, context["market_data_cutoff"]),
            policy="IDENTIFIER_V1",
            source_locator=_context_locator(extension, "market_data_cutoff"),
        ),
        forecast_issue_time=_available_value(
            extension,
            raw_value=cast(str, context["forecast_issue_time"]),
            policy="IDENTIFIER_V1",
            source_locator=_context_locator(extension, "forecast_issue_time"),
        ),
        target_horizon=_available_value(
            extension,
            raw_value=cast(int, context["headline_horizon_sessions"]),
            policy="INTEGER_V1",
            source_locator=_context_locator(extension, "headline_horizon_sessions"),
        ),
        target_session=_available_value(
            extension,
            raw_value=target_value,
            policy="SESSION_DATE_V1",
            source_locator=_context_locator(extension, "headline_target_session"),
        ),
        method_model_version=(
            _unavailable_value("NOT_AVAILABLE", "HEADLINE_METHOD_NOT_AVAILABLE")
            if method_versions is None
            else _available_value(
                extension,
                raw_value=method_versions,
                policy="IDENTIFIER_V1",
                source_locator=_context_locator(extension, "headline_method_model_version"),
            )
        ),
        provider_vintage=_available_value(
            extension,
            raw_value=cast(str, context["provider_vintage_id"]),
            policy="IDENTIFIER_V1",
            source_locator=_context_locator(extension, "provider_vintage_id"),
        ),
        scenario_block_count=_available_value(
            extension,
            raw_value=scenario_block,
            policy="IDENTIFIER_V1",
            source_locator=_context_locator(extension, "headline_scenario_block_count"),
        ),
        portfolio_mode=_available_value(
            extension,
            raw_value=cast(str, context["portfolio_mode"]),
            policy="IDENTIFIER_V1",
            source_locator=_context_locator(extension, "portfolio_mode"),
        ),
        history_mode=_available_value(
            extension,
            raw_value=cast(str, context["historical_mode"]),
            policy="IDENTIFIER_V1",
            source_locator=_context_locator(extension, "historical_mode"),
        ),
        source_attempt=_available_value(
            extension,
            raw_value=extension.package.attempt_id,
            policy="IDENTIFIER_V1",
            source_locator=_context_locator(extension, "attempt_id"),
        ),
    )


def _holding_table(extension: ValidatedRetailResultExtension) -> DashboardTableResponse:
    columns = ["ticker", "weight", "allocation", "current_mark"]
    rows: list[DashboardTableRowResponse] = []
    for holding in extension.holdings:
        security_id = cast(str, holding["security_id"])
        values = (
            ("ticker", cast(str, holding["ticker"]), "IDENTIFIER_V1", "ticker"),
            (
                "weight",
                cast(float, holding["weight"]),
                "PORTFOLIO_PERCENT_2DP_V1",
                "weight",
            ),
            (
                "allocation",
                cast(float, holding["allocation_amount"]),
                "USD_AMOUNT_2DP_V1",
                "allocation_amount",
            ),
            (
                "current_mark",
                cast(float, holding["approved_current_mark"]),
                "USD_AMOUNT_2DP_V1",
                "approved_current_mark",
            ),
        )
        rows.append(
            DashboardTableRowResponse(
                row_id=security_id,
                label=cast(str, holding["security_name"]),
                cells=[
                    DashboardTableCellResponse(
                        column_id=column_id,
                        value=_available_value(
                            extension,
                            raw_value=value,
                            policy=cast(Any, policy),
                            source_locator=_holding_locator(security_id, field),
                        ),
                    )
                    for column_id, value, policy, field in values
                ],
            )
        )
    return DashboardTableResponse(
        table_id="PORTFOLIO_HOLDINGS",
        caption="Resolved US-listed USD common-stock holdings and current target weights.",
        column_ids=columns,
        rows=rows,
    )


def _overview_metrics(extension: ValidatedRetailResultExtension) -> list[DashboardMetricResponse]:
    by_id = {cast(str, row["metric_id"]): row for row in extension.analytics}
    return [
        _metric_from_row(
            extension,
            by_id[metric_id],
            label=metadata[0],
            explanation=metadata[1],
            limitation=metadata[2],
        )
        for metric_id, metadata in _OVERVIEW_METADATA.items()
    ]


def _comparison_table(
    extension: ValidatedRetailResultExtension,
    display_cells: tuple[RetailM4DisplayCellEvidence, ...],
) -> DashboardTableResponse:
    columns = ["method", "horizon", "var_95", "var_975", "var_99", "es_975", "es_99"]
    by_id = {cast(str, row["metric_id"]): row for row in extension.analytics}
    inventory = cast(list[dict[str, str]], extension.context["model_inventory"])
    source_by_method_horizon = {
        (cell.method, cell.horizon): cell.source_locator for cell in display_cells
    }
    rows: list[DashboardTableRowResponse] = []
    for item in inventory:
        method = item["evaluation_method"]
        source_locator = source_by_method_horizon.get((method, item["horizon"]))
        if source_locator is None:
            raise _error("PRESENTATION_SOURCE_REQUIRED", "model_inventory")
        horizon_token = "one_session" if item["horizon"] == "ONE_US_SESSION" else "ten_sessions"
        method_token = method.lower()
        risk_values: list[DashboardValueResponse] = []
        for cell in ("var_95", "var_975", "var_99", "es_975", "es_99"):
            metric_id = f"risk_fraction.{method_token}.{horizon_token}.{cell}"
            row = by_id.get(metric_id)
            if row is None:
                risk_values.append(
                    _unavailable_value("NOT_APPLICABLE", "METHOD_HORIZON_CELL_NOT_APPLICABLE")
                )
            else:
                risk_values.append(
                    _metric_from_row(
                        extension,
                        row,
                        label=metric_id,
                        explanation="Stored model risk cell.",
                        limitation="Loss threshold, not a maximum loss.",
                    ).value
                )
        rows.append(
            DashboardTableRowResponse(
                row_id=f"{method}.{item['horizon']}",
                label=_METHOD_LABELS[method],
                cells=[
                    DashboardTableCellResponse(
                        column_id="method",
                        value=_source_value(
                            extension,
                            policy="IDENTIFIER_V1",
                            source_locator=_sibling_locator(source_locator, "evaluation_method"),
                        ),
                    ),
                    DashboardTableCellResponse(
                        column_id="horizon",
                        value=_source_value(
                            extension,
                            policy="IDENTIFIER_V1",
                            source_locator=_sibling_locator(source_locator, "horizon"),
                        ),
                    ),
                    *[
                        DashboardTableCellResponse(column_id=column, value=value)
                        for column, value in zip(columns[2:], risk_values, strict=True)
                    ],
                ],
            )
        )
    return DashboardTableResponse(
        table_id="MODEL_RISK_COMPARISON",
        caption="Model and horizon risk estimates as a percentage of portfolio amount.",
        column_ids=columns,
        rows=rows,
    )


def _range_metrics(extension: ValidatedRetailResultExtension) -> list[DashboardMetricResponse]:
    output: list[DashboardMetricResponse] = []
    for row in extension.analytics:
        metric_id = cast(str, row["metric_id"])
        if not metric_id.startswith("model_range.") or not metric_id.endswith(
            ".portfolio_fraction"
        ):
            continue
        parts = metric_id.split(".")
        output.append(
            _metric_from_row(
                extension,
                row,
                label=f"{parts[1].replace('_', ' ')} {parts[2].replace('_', ' ')} {parts[3]}",
                explanation=(
                    "Stored minimum, maximum, or dispersion across capable comparison models."
                ),
                limitation=(
                    "Models are compared side by side and are not averaged into a consensus."
                ),
            )
        )
    return output


def _driver_table(extension: ValidatedRetailResultExtension) -> DashboardTableResponse:
    columns = ["ticker", "weight", "contribution_usd", "contribution_fraction", "rank"]
    rows: list[DashboardTableRowResponse] = []
    for holding in extension.holdings:
        security_id = cast(str, holding["security_id"])
        available = holding["headline_driver_availability"] == "AVAILABLE"
        reason = cast(str | None, holding["headline_driver_reason_code"])
        fixed = [
            DashboardTableCellResponse(
                column_id="ticker",
                value=_available_value(
                    extension,
                    raw_value=cast(str, holding["ticker"]),
                    policy="IDENTIFIER_V1",
                    source_locator=_holding_locator(security_id, "ticker"),
                ),
            ),
            DashboardTableCellResponse(
                column_id="weight",
                value=_available_value(
                    extension,
                    raw_value=cast(float, holding["weight"]),
                    policy="PORTFOLIO_PERCENT_2DP_V1",
                    source_locator=_holding_locator(security_id, "weight"),
                ),
            ),
        ]
        if available:
            contribution = cast(float, holding["headline_es_contribution_usd"])
            fraction = cast(float, holding["headline_es_contribution_fraction"])
            rank = cast(int, holding["headline_driver_rank"])
            detail = [
                DashboardTableCellResponse(
                    column_id="contribution_usd",
                    value=_available_value(
                        extension,
                        raw_value=contribution,
                        policy="USD_AMOUNT_2DP_V1",
                        source_locator=_holding_locator(
                            security_id, "headline_es_contribution_usd"
                        ),
                    ),
                ),
                DashboardTableCellResponse(
                    column_id="contribution_fraction",
                    value=_available_value(
                        extension,
                        raw_value=fraction,
                        policy="PORTFOLIO_PERCENT_2DP_V1",
                        source_locator=_holding_locator(
                            security_id, "headline_es_contribution_fraction"
                        ),
                    ),
                ),
                DashboardTableCellResponse(
                    column_id="rank",
                    value=_available_value(
                        extension,
                        raw_value=rank,
                        policy="INTEGER_V1",
                        source_locator=_holding_locator(security_id, "headline_driver_rank"),
                    ),
                ),
            ]
        else:
            detail = [
                DashboardTableCellResponse(
                    column_id=column,
                    value=_unavailable_value("NOT_AVAILABLE", cast(str, reason)),
                )
                for column in columns[2:]
            ]
        rows.append(
            DashboardTableRowResponse(
                row_id=security_id,
                label=cast(str, holding["security_name"]),
                cells=[*fixed, *detail],
            )
        )
    return DashboardTableResponse(
        table_id="HEADLINE_ES_DRIVERS",
        caption="Ten-session 97.5% deterministic filtered-historical ES downside drivers.",
        column_ids=columns,
        rows=rows,
    )


def _correlation_matrix(
    extension: ValidatedRetailResultExtension,
) -> DashboardCorrelationMatrixResponse:
    security_ids = cast(list[str], extension.context["ordered_security_ids"])
    by_key = {
        (cast(str, row["row_security_id"]), cast(str, row["column_security_id"])): cast(
            float, row["correlation"]
        )
        for row in extension.correlations
    }
    values = [
        [by_key[(row_id, column_id)] for column_id in security_ids] for row_id in security_ids
    ]
    for row_id in security_ids:
        for column_id in security_ids:
            locator = SourceCellLocator(
                source_relative_path=RETAIL_ARTIFACT_PATHS[RETAIL_CORRELATION_SCHEMA_NAME],
                source_schema_name=RETAIL_CORRELATION_SCHEMA_NAME,
                source_schema_version=RETAIL_RESULT_SCHEMA_VERSION,
                source_primary_key={
                    "column_security_id": column_id,
                    "row_security_id": row_id,
                },
                source_field="correlation",
            )
            observed = read_source_cell(
                extension.package,
                locator,
                expected_attempt_id=extension.package.attempt_id,
                consumed_fields_understood=True,
            )
            if type(observed) is not float or observed != by_key[(row_id, column_id)]:
                raise _error("PRESENTATION_RECONCILIATION_FAILED", "correlation")
    return DashboardCorrelationMatrixResponse(
        matrix_id="HOLDING_CORRELATION_252D",
        title="Holding correlation",
        accessible_label="Pairwise holding-return correlation over the latest 252 sessions",
        text_alternative=(
            "The same sealed matrix is available through its keyboard-readable table view."
        ),
        table_id="HOLDING_CORRELATION_ACCESSIBLE_TABLE",
        ordered_security_ids=security_ids,
        values=values,
        source=DashboardCorrelationSourceResponse(
            source_relative_path="results/retail-correlation.v1.json",
            source_schema_name="retail-correlation",
            source_schema_version="1.0",
            source_field="correlation",
            row_primary_key_field="row_security_id",
            column_primary_key_field="column_security_id",
        ),
    )


def _episode_table(
    extension: ValidatedRetailResultExtension,
    episodes: tuple[RetailM4TailEpisodeEvidence, ...],
) -> DashboardTableResponse | None:
    if not episodes:
        return None
    columns = ["scenario", "method", "horizon", "loss"]
    rows: list[DashboardTableRowResponse] = []
    for episode in episodes:
        primary_key = json.loads(episode.source_locator.source_primary_key_json)
        rows.append(
            DashboardTableRowResponse(
                row_id=f"{episode.method}.{episode.horizon}.{episode.tail_rank:03d}",
                label=f"Downside episode {episode.tail_rank}",
                cells=[
                    DashboardTableCellResponse(
                        column_id="scenario",
                        value=_available_value(
                            extension,
                            raw_value=episode.scenario_id,
                            policy="IDENTIFIER_V1",
                            source_locator=SourceCellLocator(
                                source_relative_path=(episode.source_locator.source_relative_path),
                                source_schema_name=episode.source_locator.source_schema_name,
                                source_schema_version=(
                                    episode.source_locator.source_schema_version
                                ),
                                source_primary_key=primary_key,
                                source_field="scenario_id",
                            ),
                        ),
                    ),
                    DashboardTableCellResponse(
                        column_id="method",
                        value=_available_value(
                            extension,
                            raw_value=episode.method,
                            policy="IDENTIFIER_V1",
                            source_locator=SourceCellLocator(
                                source_relative_path=episode.source_locator.source_relative_path,
                                source_schema_name=episode.source_locator.source_schema_name,
                                source_schema_version=episode.source_locator.source_schema_version,
                                source_primary_key=primary_key,
                                source_field="evaluation_method",
                            ),
                        ),
                    ),
                    DashboardTableCellResponse(
                        column_id="horizon",
                        value=_available_value(
                            extension,
                            raw_value=episode.horizon,
                            policy="IDENTIFIER_V1",
                            source_locator=SourceCellLocator(
                                source_relative_path=episode.source_locator.source_relative_path,
                                source_schema_name=episode.source_locator.source_schema_name,
                                source_schema_version=episode.source_locator.source_schema_version,
                                source_primary_key=primary_key,
                                source_field="horizon",
                            ),
                        ),
                    ),
                    DashboardTableCellResponse(
                        column_id="loss",
                        value=_available_value(
                            extension,
                            raw_value=episode.loss,
                            policy="USD_AMOUNT_2DP_V1",
                            source_locator=episode.source_locator,
                        ),
                    ),
                ],
            )
        )
    return DashboardTableResponse(
        table_id="CONSEQUENTIAL_TAIL_EPISODES",
        caption="Most consequential 97.5% ES source episodes from deterministic FHS evidence.",
        column_ids=columns,
        rows=rows,
    )


def _comparison_chart(
    table: DashboardTableResponse,
) -> DashboardChartResponse | None:
    points: list[DashboardChartPointResponse] = []
    for row in table.rows:
        cell = next(cell for cell in row.cells if cell.column_id == "var_99")
        if cell.value.availability != "AVAILABLE":
            continue
        points.append(
            DashboardChartPointResponse(
                point_id=row.row_id,
                label=row.label,
                x=next(cell for cell in row.cells if cell.column_id == "horizon").value,
                y=cell.value,
            )
        )
    if not points:
        return None
    return DashboardChartResponse(
        chart_id="MODEL_VAR_99_COMPARISON",
        title="99% VaR model comparison",
        accessible_label="Model comparison of sealed 99% VaR values",
        text_alternative="The MODEL_RISK_COMPARISON table contains the same sealed values.",
        table_id=table.table_id,
        series=[
            DashboardChartSeriesResponse(
                series_id="VAR_99_PORTFOLIO_FRACTION",
                label="99% VaR as portfolio percentage",
                points=points,
            )
        ],
    )


def _lineage_table(extension: ValidatedRetailResultExtension) -> DashboardTableResponse:
    context = extension.context
    columns = ["value"]
    fields = (
        ("provider", "Data provider", "provider_id"),
        ("provider_vintage", "Provider vintage", "provider_vintage_id"),
        ("freshness", "Freshness state", "freshness_state"),
        ("calendar", "Calendar", "calendar_id"),
        ("market_snapshot", "Market snapshot", "market_snapshot_id"),
        ("return_snapshot", "Return snapshot", "return_snapshot_id"),
        ("portfolio_snapshot", "Portfolio snapshot", "portfolio_snapshot_id"),
        ("calculation", "Calculation", "calculation_id"),
        ("attempt", "Attempt", "attempt_id"),
    )
    rows = [
        DashboardTableRowResponse(
            row_id=row_id,
            label=label,
            cells=[
                DashboardTableCellResponse(
                    column_id="value",
                    value=_available_value(
                        extension,
                        raw_value=cast(str, context[field]),
                        policy="IDENTIFIER_V1",
                        source_locator=_context_locator(extension, field),
                    ),
                )
            ],
        )
        for row_id, label, field in fields
    ]
    return DashboardTableResponse(
        table_id="RESULT_LINEAGE",
        caption="Exact provider, snapshot, calculation, and attempt lineage.",
        column_ids=columns,
        rows=rows,
    )


def _persistent_warnings(extension: ValidatedRetailResultExtension) -> list[str]:
    codes = list(cast(list[str], extension.context["warning_codes"]))
    codes.extend(cast(list[str], extension.context["fallback_codes"]))
    if extension.package.result_envelope.failure_code is not None:
        codes.append(str(extension.package.result_envelope.failure_code))
    for fit in extension.advanced_risk.fits:
        codes.extend(cast(list[str], fit.payload()["finding_codes"]))
    for evaluation in extension.advanced_risk.evaluations:
        diagnostics = evaluation.diagnostics_payload()
        codes.extend(cast(list[str], cast(dict[str, Any], diagnostics["payload"])["finding_codes"]))
    if extension.package.attempt_status is AttemptStatus.COMPLETED_WITH_WARNINGS and not codes:
        raise _error("PRESENTATION_WARNING_REQUIRED", "persistent_warnings")
    return sorted(set(codes))


def _project_validated_retail_dashboard(
    extension: ValidatedRetailResultExtension,
) -> DashboardResponse:
    if extension.package.attempt_status not in _PUBLIC_STATUSES:
        raise _error("PRESENTATION_ATTEMPT_UNAVAILABLE", "status")
    display_cells, episodes = extract_retail_m4_display_evidence(extension)
    holding_table = _holding_table(extension)
    comparison_table = _comparison_table(extension, display_cells)
    comparison_chart = _comparison_chart(comparison_table)
    episode_table = _episode_table(extension, episodes)
    overview = _overview_metrics(extension)
    analytics_by_id = {cast(str, row["metric_id"]): row for row in extension.analytics}
    driver_metrics = [
        _metric_from_row(
            extension,
            analytics_by_id[metric_id],
            label=metadata[0],
            explanation=metadata[1],
            limitation=metadata[2],
        )
        for metric_id, metadata in _DRIVER_METADATA.items()
    ]
    sections = [
        _section(
            "PORTFOLIO_BUILDER",
            tables=[holding_table],
            explanations=[
                "These resolved holdings and target weights are the inputs to this sealed analysis."
            ],
            limitations=[
                "The amount and weights describe a hypothetical current mix, not brokerage "
                "positions."
            ],
        ),
        _section(
            "ANALYSIS_OVERVIEW",
            metrics=overview,
            explanations=[
                "Overview measures describe the current target-weight mix using sealed "
                "historical data."
            ],
            limitations=[
                "Historical estimates can change. Not investment advice; not a maximum loss."
            ],
        ),
        _section(
            "RISK_AND_MODEL_COMPARISON",
            metrics=_range_metrics(extension),
            tables=[comparison_table],
            charts=[] if comparison_chart is None else [comparison_chart],
            explanations=[
                "Models and horizons are shown side by side from the same sealed as-of evidence."
            ],
            limitations=[
                "No model receives a preferred label and no values are averaged together."
            ],
        ),
        _section(
            "RISK_DRIVERS",
            metrics=driver_metrics,
            tables=[_driver_table(extension)] + ([] if episode_table is None else [episode_table]),
            correlations=[_correlation_matrix(extension)],
            explanations=[
                "Signed ES contributions and source episodes show where the headline tail risk "
                "originates."
            ],
            limitations=[
                "Contributions can be negative and scenario ES contribution is not scenario VaR "
                "contribution."
            ],
        ),
        _section(
            "BACKTESTING",
            availability="NOT_AVAILABLE",
            reason_code="BACKTEST_EVIDENCE_NOT_YET_AVAILABLE",
            explanations=[
                "Backtesting becomes available only from a future compatible sealed Milestone 6 "
                "attempt."
            ],
            limitations=[
                "No forecast, realization, score, evidence tier, or calibration interpretation "
                "is shown yet."
            ],
        ),
        _section(
            "DATA_METHODOLOGY_AND_LINEAGE",
            tables=[_lineage_table(extension)],
            explanations=[
                "The analysis uses Tiingo end-of-day prices and actions with mandatory OpenFIGI "
                "identity resolution."
            ],
            limitations=[
                "Results exclude liquidity, market impact, taxes, fees, financing, intraday "
                "moves, and position changes."
            ],
        ),
    ]
    try:
        return DashboardResponse(
            schema_version="DASHBOARD_RESPONSE_V1",
            source_calculation_id=extension.package.calculation_id,
            source_attempt_id=extension.package.attempt_id,
            status=cast(Any, extension.package.attempt_status.value),
            success_headline_allowed=(
                extension.package.attempt_status
                in {AttemptStatus.COMPLETED, AttemptStatus.COMPLETED_WITH_WARNINGS}
            ),
            persistent_warning_codes=_persistent_warnings(extension),
            header=_header(extension),
            sections=sections,
        )
    except ValidationError:
        raise _error("PRESENTATION_RESPONSE_INVALID", "dashboard") from None


def project_retail_dashboard(package: object) -> DashboardResponse:
    """Project one exact compatible sealed attempt without financial recomputation."""

    try:
        extension = validate_retail_result_package(package)
    except ValueError:
        raise _error("PRESENTATION_ATTEMPT_UNAVAILABLE", "package") from None
    with retail_source_cell_read_session(extension):
        return _project_validated_retail_dashboard(extension)


__all__ = [
    "RetailDashboardProjectionError",
    "SealedRetailDashboardProjector",
    "format_retail_display_value",
    "project_retail_dashboard",
]
