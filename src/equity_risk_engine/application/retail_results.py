"""M5 orchestration from validated inputs to one sealed retail-result extension.

This module maps immutable evidence between lower-layer contracts. It performs no
financial transformation: every financial value is produced in ``risk`` or copied
from a validated source artifact, then independently checked by ``persistence``.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Final, cast

from equity_risk_engine.data.snapshots import RetailPortfolioSnapshot
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_VERSION,
    USEquitiesCalendar,
    canonical_instant,
)
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.persistence.contracts import SourceCellLocator
from equity_risk_engine.persistence.retail_results import (
    RETAIL_ARTIFACT_PATHS,
    RETAIL_RESULT_CONTEXT_SCHEMA_NAME,
    RETAIL_RESULT_SCHEMA_VERSION,
    RetailM4SourceEvidence,
    ValidatedRetailResultExtension,
    build_retail_result_sealed_package,
    extract_retail_m4_source_evidence,
)
from equity_risk_engine.risk.retail_analytics import (
    RETAIL_ANALYTICS_POLICY_ID,
    RetailAnalyticsResult,
    RetailContributionInput,
    RetailReturnPanel,
    RetailRiskCellInput,
    calculate_retail_analytics,
)

RETAIL_DISPLAY_POLICY_ID: Final = "RETAIL_DISPLAY_POLICY_V1"
RETAIL_HOLDING_CORRELATION_ALGORITHM_ID: Final = "RETAIL_HOLDING_CORRELATION_V1"
RETAIL_HEADLINE_DRIVER_ALGORITHM_ID: Final = "DETERMINISTIC_FHS_10D_ES_DRIVER_V1"
RETAIL_TARGET_SESSION_POLICY_ID: Final = "XNYS_NEXT_SESSION_HORIZONS_V1"
RETAIL_PORTFOLIO_MODE: Final = "STATIC_TARGET_WEIGHT_RESEARCH"
RETAIL_PROVIDER_ID: Final = "TIINGO_EOD_V1"
RETAIL_BENCHMARK_POLICY_ID: Final = "BROAD_US_EQUITY_BENCHMARK_V1"
RETAIL_BENCHMARK_SECURITY_ID: Final = "OPENFIGI:BBG000BDTBL9"
RETAIL_BENCHMARK_COMPOSITE_FIGI: Final = "BBG000BDTBL9"
RETAIL_BENCHMARK_PROVIDER_SYMBOL: Final = "SPY"

_METRIC_SHAPES: Final[dict[str, tuple[str, str, str]]] = {
    "annualized_portfolio_volatility": (
        "ANALYSIS_OVERVIEW",
        "ANNUALIZED_FRACTION",
        "RETAIL_ANNUALIZED_VOLATILITY_V1",
    ),
    "diversification_benefit_absolute": (
        "ANALYSIS_OVERVIEW",
        "ANNUALIZED_FRACTION",
        "RETAIL_DIVERSIFICATION_BENEFIT_V1",
    ),
    "diversification_benefit_relative": (
        "ANALYSIS_OVERVIEW",
        "RATIO",
        "RETAIL_DIVERSIFICATION_BENEFIT_V1",
    ),
    "effective_holdings": ("ANALYSIS_OVERVIEW", "COUNT", "RETAIL_EFFECTIVE_HOLDINGS_V1"),
    "hhi": ("ANALYSIS_OVERVIEW", "INDEX", "RETAIL_HHI_V1"),
    "maximum_drawdown": (
        "ANALYSIS_OVERVIEW",
        "PORTFOLIO_FRACTION",
        "RETAIL_MAXIMUM_DRAWDOWN_V1",
    ),
    "scenario_var_contribution": (
        "RISK_DRIVERS",
        "NOT_APPLICABLE",
        "RETAIL_SCENARIO_VAR_CONTRIBUTION_V1",
    ),
    "sector_concentration": (
        "RISK_DRIVERS",
        "NOT_APPLICABLE",
        "RETAIL_SECTOR_CONCENTRATION_V1",
    ),
    "spy_beta": ("ANALYSIS_OVERVIEW", "BETA", "RETAIL_SPY_BETA_V1"),
    "spy_correlation": (
        "ANALYSIS_OVERVIEW",
        "CORRELATION",
        "RETAIL_SPY_CORRELATION_V1",
    ),
}


class RetailResultBuildError(ValueError):
    """Stable application mapping failure with no unsafe external detail."""

    __slots__ = ("code", "field")

    def __init__(self, code: FailureCode, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> RetailResultBuildError:
    return RetailResultBuildError(FailureCode(code), field=field)


def _code_tuple(value: object, *, field: str) -> tuple[str, ...]:
    if type(value) is not tuple or any(type(item) is not str or not item for item in value):
        raise _error("RETAIL_RESULT_CONTEXT_INPUT_INVALID", field)
    checked = cast(tuple[str, ...], value)
    if checked != tuple(sorted(checked)) or len(set(checked)) != len(checked):
        raise _error("RETAIL_RESULT_CONTEXT_INPUT_INVALID", field)
    return checked


@dataclass(frozen=True, slots=True, init=False)
class RetailResultContextInput:
    """Non-financial provider/workflow evidence needed for the result context."""

    benchmark_provider_vintage_id: str
    benchmark_resolution_id: str
    capability_states: tuple[tuple[str, str, str | None], ...]
    exclusion_codes: tuple[str, ...]
    fallback_codes: tuple[str, ...]
    freshness_state: str
    limitation_codes: tuple[str, ...]
    provider_vintage_id: str
    warning_codes: tuple[str, ...]

    def __init__(
        self,
        *,
        benchmark_provider_vintage_id: object,
        benchmark_resolution_id: object,
        capability_states: object,
        exclusion_codes: object = (),
        fallback_codes: object = (),
        freshness_state: object,
        limitation_codes: object = (),
        provider_vintage_id: object,
        warning_codes: object = (),
    ) -> None:
        if (
            type(benchmark_provider_vintage_id) is not str
            or not benchmark_provider_vintage_id
            or type(benchmark_resolution_id) is not str
            or not benchmark_resolution_id
            or type(provider_vintage_id) is not str
            or not provider_vintage_id
            or freshness_state not in {"FRESH_PROVIDER", "STALE_CACHE_WITH_CONSENT"}
            or type(capability_states) is not tuple
        ):
            raise _error("RETAIL_RESULT_CONTEXT_INPUT_INVALID", "context")
        capabilities = cast(tuple[object, ...], capability_states)
        if any(
            type(row) is not tuple
            or len(cast(tuple[object, ...], row)) != 3
            or type(cast(tuple[object, ...], row)[0]) is not str
            or cast(tuple[object, ...], row)[1]
            not in {"AVAILABLE", "NOT_AVAILABLE", "NOT_APPLICABLE", "FAILED"}
            or (
                cast(tuple[object, ...], row)[2] is not None
                and type(cast(tuple[object, ...], row)[2]) is not str
            )
            for row in capabilities
        ):
            raise _error("RETAIL_RESULT_CONTEXT_INPUT_INVALID", "capability_states")
        typed_capabilities = cast(tuple[tuple[str, str, str | None], ...], capabilities)
        if (
            not typed_capabilities
            or typed_capabilities != tuple(sorted(typed_capabilities, key=lambda row: row[0]))
            or len({row[0] for row in typed_capabilities}) != len(typed_capabilities)
            or any(
                (state == "AVAILABLE") != (reason is None)
                for _name, state, reason in typed_capabilities
            )
        ):
            raise _error("RETAIL_RESULT_CONTEXT_INPUT_INVALID", "capability_states")
        object.__setattr__(self, "benchmark_provider_vintage_id", benchmark_provider_vintage_id)
        object.__setattr__(self, "benchmark_resolution_id", benchmark_resolution_id)
        object.__setattr__(self, "capability_states", typed_capabilities)
        object.__setattr__(
            self, "exclusion_codes", _code_tuple(exclusion_codes, field="exclusion_codes")
        )
        object.__setattr__(
            self, "fallback_codes", _code_tuple(fallback_codes, field="fallback_codes")
        )
        object.__setattr__(self, "freshness_state", freshness_state)
        object.__setattr__(
            self, "limitation_codes", _code_tuple(limitation_codes, field="limitation_codes")
        )
        object.__setattr__(self, "provider_vintage_id", provider_vintage_id)
        object.__setattr__(self, "warning_codes", _code_tuple(warning_codes, field="warning_codes"))


def _target_sessions(as_of_session: date) -> list[dict[str, object]]:
    calendar = USEquitiesCalendar()
    current = calendar.session(as_of_session)
    targets: list[dict[str, object]] = []
    for step in range(1, 11):
        current = calendar.next_session(current.session_date)
        if step in {1, 10}:
            targets.append(
                {"horizon_sessions": step, "target_session": current.session_date.isoformat()}
            )
    return targets


def _metric_shape(metric_id: str) -> tuple[str, str, str]:
    base = _METRIC_SHAPES.get(metric_id)
    if base is not None:
        return base
    if metric_id.startswith("risk_fraction."):
        return (
            "RISK_AND_MODEL_COMPARISON",
            "PORTFOLIO_FRACTION",
            "PORTFOLIO_RISK_FRACTION_V1",
        )
    if metric_id.startswith("model_range."):
        unit = "USD" if metric_id.endswith(".usd") else "PORTFOLIO_FRACTION"
        algorithm = "MODEL_RANGE_V1" if unit == "USD" else "MODEL_RANGE_PORTFOLIO_FRACTION_V1"
        return "RISK_AND_MODEL_COMPARISON", unit, algorithm
    raise _error("RETAIL_RESULT_METRIC_UNKNOWN", "metric_id")


def _source_inputs(
    source_ids: tuple[str, ...],
    *,
    metric_id: str,
    portfolio_snapshot_id: str,
    return_snapshot_id: str,
    benchmark_return_snapshot_id: str,
    portfolio_amount_source_id: str,
) -> list[dict[str, str]]:
    if metric_id.startswith("risk_fraction."):
        values = [(source_ids[0], "M4_RISK_CELL"), (portfolio_amount_source_id, "PORTFOLIO_AMOUNT")]
    elif metric_id.startswith("model_range."):
        values = [(source_id, "M4_RISK_CELL") for source_id in source_ids]
        if metric_id.endswith(".portfolio_fraction"):
            values.append((portfolio_amount_source_id, "PORTFOLIO_AMOUNT"))
    else:
        roles = {
            "annualized_portfolio_volatility": ("PORTFOLIO_SNAPSHOT", "RETURN_SNAPSHOT"),
            "diversification_benefit_absolute": ("PORTFOLIO_SNAPSHOT", "RETURN_SNAPSHOT"),
            "diversification_benefit_relative": ("PORTFOLIO_SNAPSHOT", "RETURN_SNAPSHOT"),
            "effective_holdings": ("PORTFOLIO_SNAPSHOT",),
            "hhi": ("PORTFOLIO_SNAPSHOT",),
            "maximum_drawdown": ("PORTFOLIO_SNAPSHOT", "RETURN_SNAPSHOT"),
            "scenario_var_contribution": (),
            "sector_concentration": (),
            "spy_beta": (
                "BENCHMARK_RETURN_SNAPSHOT",
                "PORTFOLIO_SNAPSHOT",
                "RETURN_SNAPSHOT",
            ),
            "spy_correlation": (
                "BENCHMARK_RETURN_SNAPSHOT",
                "PORTFOLIO_SNAPSHOT",
                "RETURN_SNAPSHOT",
            ),
        }[metric_id]
        identities = {
            "BENCHMARK_RETURN_SNAPSHOT": benchmark_return_snapshot_id,
            "PORTFOLIO_SNAPSHOT": portfolio_snapshot_id,
            "RETURN_SNAPSHOT": return_snapshot_id,
        }
        values = [(identities[role], role) for role in roles]
    return [
        {"source_id": source_id, "source_role": role}
        for source_id, role in sorted(values, key=lambda item: (item[1], item[0]))
    ]


def _portfolio_amount_source_id(calculation_id: str, attempt_id: str) -> str:
    locator = SourceCellLocator(
        source_relative_path=RETAIL_ARTIFACT_PATHS[RETAIL_RESULT_CONTEXT_SCHEMA_NAME],
        source_schema_name=RETAIL_RESULT_CONTEXT_SCHEMA_NAME,
        source_schema_version=RETAIL_RESULT_SCHEMA_VERSION,
        source_primary_key={"attempt_id": attempt_id, "calculation_id": calculation_id},
        source_field="portfolio_amount",
    )
    return canonical_sha256_id(locator.canonical_payload())


def _context_payload(
    *,
    evidence: RetailM4SourceEvidence,
    portfolio: RetailPortfolioSnapshot,
    returns: RetailReturnPanel,
    context_input: RetailResultContextInput,
) -> dict[str, object]:
    calculation = evidence.calculation
    parameters = cast(dict[str, Any], json.loads(calculation.calculation_parameters_json))
    as_of_session = returns.sessions[-1]
    portfolio_amount = float(
        sum((holding.allocation_amount for holding in portfolio.holdings), Decimal(0))
    )
    if not math.isfinite(portfolio_amount) or portfolio_amount <= 0.0:
        raise _error("RETAIL_RESULT_PORTFOLIO_INVALID", "portfolio_amount")
    target_sessions = _target_sessions(as_of_session)
    headline_inventory = next(
        (
            row
            for row in evidence.model_inventory
            if row.evaluation_method == "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D"
            and row.horizon == "TEN_US_SESSIONS"
        ),
        None,
    )
    return {
        "algorithm_versions": [
            {"algorithm_id": algorithm_id, "version": version}
            for algorithm_id, version in sorted(
                (*evidence.algorithm_versions, (RETAIL_ANALYTICS_POLICY_ID, "1.0.0"))
            )
        ],
        "as_of_session": as_of_session.isoformat(),
        "attempt_id": evidence.attempt.attempt_id,
        "benchmark": {
            "composite_figi": RETAIL_BENCHMARK_COMPOSITE_FIGI,
            "market_snapshot_id": returns.benchmark_source_market_snapshot_id,
            "policy_id": RETAIL_BENCHMARK_POLICY_ID,
            "provider_symbol": RETAIL_BENCHMARK_PROVIDER_SYMBOL,
            "provider_vintage_id": context_input.benchmark_provider_vintage_id,
            "resolution_id": context_input.benchmark_resolution_id,
            "return_snapshot_id": returns.benchmark_return_snapshot_id,
            "security_id": RETAIL_BENCHMARK_SECURITY_ID,
        },
        "block_count": evidence.block_count,
        "calculation_id": calculation.calculation_id,
        "calculation_parameters_id": canonical_sha256_id(parameters),
        "calendar_id": US_EQUITIES_CALENDAR_ID,
        "calendar_version": US_EQUITIES_CALENDAR_VERSION,
        "capability_states": [
            {"availability": state, "capability_id": name, "reason_code": reason}
            for name, state, reason in context_input.capability_states
        ],
        "exclusion_codes": list(context_input.exclusion_codes),
        "fallback_codes": list(context_input.fallback_codes),
        "forecast_issue_time": canonical_instant(returns.forecast_issued_at),
        "freshness_state": context_input.freshness_state,
        "headline_horizon_sessions": 10,
        "headline_method_model_version": (
            None
            if headline_inventory is None
            else (
                f"{headline_inventory.evaluation_method}:"
                f"{headline_inventory.model_semantic_version}"
            )
        ),
        "headline_scenario_block_count": (
            f"{evidence.scenario_count} scenarios / {evidence.block_count} blocks"
        ),
        "headline_target_session": cast(str, target_sessions[1]["target_session"]),
        "historical_mode": returns.historical_mode.value,
        "history_origin": returns.history_origin.value,
        "horizon_sessions": [1, 10],
        "limitation_codes": list(context_input.limitation_codes),
        "market_data_cutoff": canonical_instant(returns.market_data_cutoff),
        "market_snapshot_id": returns.holding_source_market_snapshot_id,
        "model_inventory": [row.canonical_payload() for row in evidence.model_inventory],
        "ordered_risk_factor_ids": list(evidence.ordered_risk_factor_ids),
        "ordered_security_ids": list(returns.ordered_security_ids),
        "portfolio_amount": portfolio_amount,
        "portfolio_mode": RETAIL_PORTFOLIO_MODE,
        "portfolio_snapshot_id": portfolio.portfolio_snapshot_id,
        "provider_id": RETAIL_PROVIDER_ID,
        "provider_policy_id": RETAIL_PROVIDER_ID,
        "provider_vintage_id": context_input.provider_vintage_id,
        "retail_analytics_policy_id": RETAIL_ANALYTICS_POLICY_ID,
        "retail_display_policy_id": RETAIL_DISPLAY_POLICY_ID,
        "return_snapshot_id": returns.holding_return_snapshot_id,
        "scenario_count": evidence.scenario_count,
        "schema_name": RETAIL_RESULT_CONTEXT_SCHEMA_NAME,
        "schema_version": RETAIL_RESULT_SCHEMA_VERSION,
        "status": evidence.attempt.status.value,
        "target_sessions": target_sessions,
        "target_session_policy_id": RETAIL_TARGET_SESSION_POLICY_ID,
        "warning_codes": list(context_input.warning_codes),
    }


def _analytics_payload(
    result: RetailAnalyticsResult,
    *,
    context: dict[str, object],
) -> list[dict[str, object]]:
    calculation_id = cast(str, context["calculation_id"])
    attempt_id = cast(str, context["attempt_id"])
    portfolio_amount_source_id = _portfolio_amount_source_id(calculation_id, attempt_id)
    benchmark = cast(dict[str, object], context["benchmark"])
    output: list[dict[str, object]] = []
    for metric in result.metrics:
        section, unit, algorithm = _metric_shape(metric.metric_id)
        output.append(
            {
                "algorithm_id": algorithm,
                "attempt_id": attempt_id,
                "availability": metric.availability.value,
                "calculation_id": calculation_id,
                "metric_id": metric.metric_id,
                "observation_count": metric.observation_count,
                "raw_value": metric.raw_value,
                "reason_code": None if metric.reason_code is None else str(metric.reason_code),
                "section_id": section,
                "source_inputs": (
                    []
                    if metric.availability.value != "AVAILABLE"
                    else _source_inputs(
                        metric.source_ids,
                        metric_id=metric.metric_id,
                        portfolio_snapshot_id=cast(str, context["portfolio_snapshot_id"]),
                        return_snapshot_id=cast(str, context["return_snapshot_id"]),
                        benchmark_return_snapshot_id=cast(str, benchmark["return_snapshot_id"]),
                        portfolio_amount_source_id=portfolio_amount_source_id,
                    )
                ),
                "unit": unit,
                "window_end_session": (
                    None
                    if metric.window_end_session is None
                    else metric.window_end_session.isoformat()
                ),
                "window_start_session": (
                    None
                    if metric.window_start_session is None
                    else metric.window_start_session.isoformat()
                ),
            }
        )
    return output


def _holding_payload(
    result: RetailAnalyticsResult,
    *,
    context: dict[str, object],
    portfolio: RetailPortfolioSnapshot,
) -> list[dict[str, object]]:
    by_factor = {row.risk_factor_id: row for row in result.holding_drivers}
    factor_ids = cast(list[str], context["ordered_risk_factor_ids"])
    output: list[dict[str, object]] = []
    for holding, factor_id in zip(portfolio.holdings, factor_ids, strict=True):
        driver = by_factor[factor_id]
        resolution = holding.provider_resolution
        output.append(
            {
                "allocation_amount": float(holding.allocation_amount),
                "approved_current_mark": float(holding.approved_current_mark),
                "attempt_id": context["attempt_id"],
                "calculation_id": context["calculation_id"],
                "currency": resolution.currency,
                "exchange": resolution.exchange,
                "headline_driver_algorithm_id": RETAIL_HEADLINE_DRIVER_ALGORITHM_ID,
                "headline_driver_availability": driver.availability.value,
                "headline_driver_rank": driver.rank,
                "headline_driver_reason_code": (
                    None if driver.reason_code is None else str(driver.reason_code)
                ),
                "headline_es_contribution_fraction": driver.contribution_fraction,
                "headline_es_contribution_usd": driver.signed_loss_contribution,
                "provider_resolution_id": holding.provider_resolution_id,
                "risk_factor_id": factor_id,
                "security_id": holding.security_id,
                "security_name": resolution.security_name,
                "source_inputs": [
                    {"source_id": source_id, "source_role": role}
                    for source_id, role in sorted(
                        zip(driver.source_ids, driver.source_roles, strict=True),
                        key=lambda item: (item[1], item[0]),
                    )
                ],
                "ticker": holding.user_ticker,
                "weight": float(holding.weight),
            }
        )
    return output


def _correlation_payload(
    result: RetailAnalyticsResult,
    *,
    context: dict[str, object],
) -> list[dict[str, object]]:
    security_ids = cast(list[str], context["ordered_security_ids"])
    return [
        {
            "algorithm_id": RETAIL_HOLDING_CORRELATION_ALGORITHM_ID,
            "attempt_id": context["attempt_id"],
            "calculation_id": context["calculation_id"],
            "column_security_id": column_id,
            "correlation": result.correlation_matrix[row_index][column_index],
            "observation_count": result.correlation_observation_count,
            "row_security_id": row_id,
            "return_snapshot_id": context["return_snapshot_id"],
            "window_end_session": result.correlation_window_end_session.isoformat(),
            "window_start_session": result.correlation_window_start_session.isoformat(),
        }
        for row_index, row_id in enumerate(security_ids)
        for column_index, column_id in enumerate(security_ids)
    ]


def calculate_and_seal_retail_results(
    *,
    source_m4_package: object,
    portfolio: object,
    returns: object,
    context_input: object,
) -> ValidatedRetailResultExtension:
    """Calculate in ``risk`` and seal the exact validated M5 append-only extension."""

    if (
        type(portfolio) is not RetailPortfolioSnapshot
        or type(returns) is not RetailReturnPanel
        or type(context_input) is not RetailResultContextInput
    ):
        raise _error("RETAIL_RESULT_BUILD_INPUT_INVALID", "inputs")
    checked_portfolio = portfolio
    checked_returns = returns
    evidence = extract_retail_m4_source_evidence(source_m4_package)
    if (
        checked_portfolio.portfolio_snapshot_id != evidence.calculation.portfolio_snapshot_id
        or checked_returns.holding_source_market_snapshot_id
        != evidence.calculation.market_snapshot_id
        or tuple(row.security_id for row in checked_portfolio.holdings)
        != checked_returns.ordered_security_ids
        or len(evidence.ordered_risk_factor_ids) != len(checked_portfolio.holdings)
    ):
        raise _error("RETAIL_RESULT_BUILD_LINEAGE_MISMATCH", "inputs")
    result = calculate_retail_analytics(
        portfolio=checked_portfolio,
        returns=checked_returns,
        ordered_risk_factor_ids=evidence.ordered_risk_factor_ids,
        risk_cells=tuple(
            RetailRiskCellInput(
                method=row.method,
                horizon=row.horizon,
                measure=row.measure,
                confidence=row.confidence,
                public_value=row.public_value,
                source_id=row.source_id,
            )
            for row in evidence.risk_cells
        ),
        headline_contributions=tuple(
            RetailContributionInput(
                row.risk_factor_id,
                row.signed_loss_contribution,
                row.source_id,
            )
            for row in evidence.headline_contributions
        ),
    )
    context = _context_payload(
        evidence=evidence,
        portfolio=checked_portfolio,
        returns=checked_returns,
        context_input=context_input,
    )
    return build_retail_result_sealed_package(
        source_m4_package=evidence.package,
        context_payload=context,
        analytics_payload=_analytics_payload(result, context=context),
        holdings_payload=_holding_payload(
            result,
            context=context,
            portfolio=checked_portfolio,
        ),
        correlations_payload=_correlation_payload(result, context=context),
    )


__all__ = [
    "RETAIL_BENCHMARK_POLICY_ID",
    "RETAIL_DISPLAY_POLICY_ID",
    "RETAIL_TARGET_SESSION_POLICY_ID",
    "RetailResultBuildError",
    "RetailResultContextInput",
    "calculate_and_seal_retail_results",
]
