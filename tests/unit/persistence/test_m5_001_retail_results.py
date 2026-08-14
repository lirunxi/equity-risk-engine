"""Focused M5-001 persistence and exact source-cell contract evidence."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any, cast

import pytest

from equity_risk_engine.domain.calculation import CalculationIdentity, FinancialResultEnvelope
from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_VERSION,
)
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode
from equity_risk_engine.persistence import retail_results as retail_results_module
from equity_risk_engine.persistence.advanced_risk_artifacts import (
    build_advanced_risk_sealed_package,
)
from equity_risk_engine.persistence.contracts import (
    ATTEMPT_MANIFEST_PATH,
    CALCULATION_MANIFEST_PATH,
    CHECKSUM_MANIFEST_PATH,
    SEAL_PATH,
    ArtifactFile,
    SourceCellLocator,
    build_sealed_package,
    read_source_cell,
)
from equity_risk_engine.persistence.retail_results import (
    RETAIL_ARTIFACT_PATHS,
    RETAIL_METRIC_IDS,
    RETAIL_SCHEMA_NAMES,
    RetailResultArtifactError,
    _locator_hash,
    _validate_holdings,
    _validate_m4_model_subset,
    build_retail_result_sealed_package,
    extract_retail_m4_source_evidence,
    read_format_aware_source_cell,
    validate_retail_result_package,
    validate_retail_result_package_compatible,
)
from tests.unit.persistence.test_m4_008_advanced_risk_artifacts import (
    _analytical_artifacts,
    _attempt,
    _calculation,
)

SCHEMA_ROOT = __import__("pathlib").Path(__file__).resolve().parents[3] / "schemas"
MODEL_ID = "model-sha256-cf8e6d58153eaeb6ca62b035e1311105e8f25b0db21067865a0c1e6ae5d0e4c6"
MODEL_CONFIGURATION_ID = (
    "config-sha256-f53704ae236ec66263b8f5ac832da1ab79f69505983c5e7d11182d32e8cc663d"
)


def _m4_package() -> Any:
    calculation = _retail_calculation()
    attempt = _attempt(calculation, AttemptStatus.PARTIAL)
    fit, evaluation = _analytical_artifacts(calculation, attempt)
    return build_advanced_risk_sealed_package(
        calculation=calculation,
        attempt=attempt,
        result_envelope=FinancialResultEnvelope(
            attempt,
            {"result": "partial"},
            failure_code=FailureCode("TEN_SESSION_REQUIRED_PAIR_INCOMPLETE"),
        ),
        fits=(fit,),
        evaluations=(evaluation,),
    )


def _retail_parameters() -> dict[str, object]:
    return {
        "as_of_session": "2026-07-30",
        "benchmark_market_snapshot_id": "sha256-" + "6" * 64,
        "benchmark_policy_id": "BROAD_US_EQUITY_BENCHMARK_V1",
        "benchmark_provider_vintage_id": "tiingo-vintage-2026-07-30",
        "benchmark_resolution_id": "openfigi-tiingo-spy-v1",
        "benchmark_return_snapshot_id": "sha256-" + "7" * 64,
        "benchmark_security_id": "OPENFIGI:BBG000BDTBL9",
        "calendar_id": US_EQUITIES_CALENDAR_ID,
        "calendar_version": US_EQUITIES_CALENDAR_VERSION,
        "evaluation_inventory": [
            {
                "evaluation_algorithm_id": "ANALYTICAL_DELTA_NORMAL_V1",
                "evaluation_method": "ANALYTICAL",
                "horizon": "ONE_US_SESSION",
                "model_id": MODEL_ID,
            }
        ],
        "forecast_issue_time": "2026-07-30T20:01:00.000000Z",
        "freshness_state": "FRESH_PROVIDER",
        "headline_horizon_sessions": 10,
        "headline_method_model_version": None,
        "headline_scenario_block_count": "0 scenarios / 0 blocks",
        "headline_target_session": "2026-08-13",
        "historical_mode": "STRICT_POINT_IN_TIME",
        "history_origin": "ENGINE_ARCHIVED_VINTAGE",
        "market_data_cutoff": "2026-07-30T20:00:00.000000Z",
        "model_inventory": [
            {
                "fit_algorithm_id": "DELTA_NORMAL_COVARIANCE_FIT_V1",
                "model_configuration_id": MODEL_CONFIGURATION_ID,
                "model_id": MODEL_ID,
                "model_semantic_version": "1.0.0",
                "registered_model_slug": "delta-normal",
            }
        ],
        "ordered_risk_factor_ids": ["risk-a", "risk-b"],
        "portfolio_amount": 100000.0,
        "portfolio_mode": "STATIC_TARGET_WEIGHT_RESEARCH",
        "provider_id": "TIINGO_EOD_V1",
        "provider_policy_id": "TIINGO_EOD_V1",
        "provider_vintage_id": "tiingo-vintage-2026-07-30",
        "retail_analytics_policy_id": "RETAIL_ANALYTICS_V1",
        "retail_display_policy_id": "RETAIL_DISPLAY_POLICY_V1",
        "return_snapshot_id": "sha256-" + "2" * 64,
        "storage_profile": "FULL_DAILY_RISK",
        "target_sessions": [
            {"horizon_sessions": 1, "target_session": "2026-07-31"},
            {"horizon_sessions": 10, "target_session": "2026-08-13"},
        ],
        "target_session_policy_id": "XNYS_NEXT_SESSION_HORIZONS_V1",
    }


def _retail_calculation() -> CalculationIdentity:
    base = _calculation()
    return CalculationIdentity(
        run_type=base.run_type,
        as_of_timestamp=base.as_of_timestamp,
        calculation_parameters=_retail_parameters(),
        code_source_id=base.code_source_id,
        configuration_id=base.configuration_id,
        market_snapshot_id=base.market_snapshot_id,
        portfolio_snapshot_id=base.portfolio_snapshot_id,
    )


def _retail_payloads(package: Any) -> dict[str, object]:
    calculation_id = package.calculation_id
    attempt_id = package.attempt_id
    security_ids = ("SECURITY-AAA", "SECURITY-BBB")
    advanced = _validate_m4_model_subset(package, require_all_models=False)
    fit_payload = advanced.fits[0].payload()
    result_payload = advanced.evaluations[0].model_result_payload()
    fitted_model_id = cast(str, fit_payload["fitted_model_id"])
    context = {
        "algorithm_versions": [
            {"algorithm_id": "ANALYTICAL_DELTA_NORMAL_V1", "version": "1.0.0"},
            {"algorithm_id": "DELTA_NORMAL_COVARIANCE_FIT_V1", "version": "1.0.0"},
            {"algorithm_id": "RETAIL_ANALYTICS_V1", "version": "1.0.0"},
        ],
        "as_of_session": "2026-07-30",
        "attempt_id": attempt_id,
        "benchmark": {
            "composite_figi": "BBG000BDTBL9",
            "market_snapshot_id": "sha256-" + "6" * 64,
            "policy_id": "BROAD_US_EQUITY_BENCHMARK_V1",
            "provider_symbol": "SPY",
            "provider_vintage_id": "tiingo-vintage-2026-07-30",
            "resolution_id": "openfigi-tiingo-spy-v1",
            "return_snapshot_id": "sha256-" + "7" * 64,
            "security_id": "OPENFIGI:BBG000BDTBL9",
        },
        "block_count": 0,
        "calculation_id": calculation_id,
        "calculation_parameters_id": canonical_sha256_id(_retail_parameters()),
        "calendar_id": US_EQUITIES_CALENDAR_ID,
        "calendar_version": US_EQUITIES_CALENDAR_VERSION,
        "capability_states": [
            {
                "availability": "AVAILABLE",
                "capability_id": "RETAIL_ANALYTICS",
                "reason_code": None,
            }
        ],
        "exclusion_codes": ["NO_FEES", "NO_INTRADAY_MOVES"],
        "fallback_codes": [],
        "forecast_issue_time": "2026-07-30T20:01:00.000000Z",
        "freshness_state": "FRESH_PROVIDER",
        "headline_horizon_sessions": 10,
        "headline_method_model_version": None,
        "headline_scenario_block_count": "0 scenarios / 0 blocks",
        "headline_target_session": "2026-08-13",
        "historical_mode": "STRICT_POINT_IN_TIME",
        "history_origin": "ENGINE_ARCHIVED_VINTAGE",
        "horizon_sessions": [1, 10],
        "limitation_codes": ["STATIC_TARGET_WEIGHT_RESEARCH"],
        "market_data_cutoff": "2026-07-30T20:00:00.000000Z",
        "market_snapshot_id": "sha256-" + "3" * 64,
        "model_inventory": [
            {
                "evaluation_algorithm_id": result_payload["evaluation_algorithm_id"],
                "evaluation_method": result_payload["evaluation_method"],
                "fit_algorithm_id": result_payload["fit_algorithm_id"],
                "fitted_model_id": fitted_model_id,
                "horizon": result_payload["horizon"],
                "model_configuration_id": fit_payload["model_configuration_id"],
                "model_id": result_payload["model_id"],
                "model_semantic_version": result_payload["model_semantic_version"],
                "registered_model_slug": result_payload["registered_model_slug"],
            }
        ],
        "ordered_security_ids": list(security_ids),
        "ordered_risk_factor_ids": ["risk-a", "risk-b"],
        "portfolio_amount": 100000.0,
        "portfolio_mode": "STATIC_TARGET_WEIGHT_RESEARCH",
        "portfolio_snapshot_id": "sha256-" + "5" * 64,
        "provider_id": "TIINGO_EOD_V1",
        "provider_policy_id": "TIINGO_EOD_V1",
        "provider_vintage_id": "tiingo-vintage-2026-07-30",
        "return_snapshot_id": "sha256-" + "2" * 64,
        "retail_analytics_policy_id": "RETAIL_ANALYTICS_V1",
        "retail_display_policy_id": "RETAIL_DISPLAY_POLICY_V1",
        "scenario_count": 0,
        "schema_name": "retail-result-context",
        "schema_version": "1.0",
        "status": "PARTIAL",
        "target_sessions": [
            {"horizon_sessions": 1, "target_session": "2026-07-31"},
            {"horizon_sessions": 10, "target_session": "2026-08-13"},
        ],
        "target_session_policy_id": "XNYS_NEXT_SESSION_HORIZONS_V1",
        "warning_codes": [],
    }

    def metric(metric_id: str) -> dict[str, object]:
        if metric_id.startswith("risk_fraction."):
            section, unit, algorithm, reason = (
                "RISK_AND_MODEL_COMPARISON",
                "PORTFOLIO_FRACTION",
                "PORTFOLIO_RISK_FRACTION_V1",
                "SOURCE_CAPABILITY_UNAVAILABLE",
            )
        elif metric_id.startswith("model_range."):
            unit = "USD" if metric_id.endswith(".usd") else "PORTFOLIO_FRACTION"
            section = "RISK_AND_MODEL_COMPARISON"
            algorithm = "MODEL_RANGE_V1" if unit == "USD" else "MODEL_RANGE_PORTFOLIO_FRACTION_V1"
            reason = "MODEL_RANGE_INSUFFICIENT"
        else:
            section, unit, algorithm = {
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
                "effective_holdings": (
                    "ANALYSIS_OVERVIEW",
                    "COUNT",
                    "RETAIL_EFFECTIVE_HOLDINGS_V1",
                ),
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
            }[metric_id]
            reason = {
                "scenario_var_contribution": "SCENARIO_VAR_CONTRIBUTION_UNAVAILABLE",
                "sector_concentration": "GOVERNED_TAXONOMY_UNAVAILABLE",
            }.get(metric_id, "SOURCE_CAPABILITY_UNAVAILABLE")
        return {
            "algorithm_id": algorithm,
            "attempt_id": attempt_id,
            "availability": "NOT_APPLICABLE"
            if metric_id == "scenario_var_contribution"
            else "NOT_AVAILABLE",
            "calculation_id": calculation_id,
            "metric_id": metric_id,
            "observation_count": None,
            "raw_value": None,
            "reason_code": reason,
            "section_id": section,
            "source_inputs": [],
            "unit": unit,
            "window_end_session": None,
            "window_start_session": None,
        }

    analytics = [metric(metric_id) for metric_id in RETAIL_METRIC_IDS]
    risk_table = next(
        table for table in advanced.evaluations[0].tables if table.schema_name == "risk-summary"
    )
    risk_path = next(
        artifact.relative_path
        for artifact in package.files
        if artifact.relative_path.endswith("/tables/risk-summary.v2/part-00000.parquet")
    )
    amount_locator = SourceCellLocator(
        source_relative_path=RETAIL_ARTIFACT_PATHS["retail-result-context"],
        source_schema_name="retail-result-context",
        source_schema_version="1.0",
        source_primary_key={"attempt_id": attempt_id, "calculation_id": calculation_id},
        source_field="portfolio_amount",
    )
    by_metric = {cast(str, row["metric_id"]): row for row in analytics}
    for risk_row_object in risk_table.rows:
        risk_row = risk_row_object.as_mapping()
        confidence_token = {0.95: "95", 0.975: "975", 0.99: "99"}[
            cast(float, risk_row["confidence_level"])
        ]
        for measure, field, available_field in (
            ("var", "public_var", "var_available"),
            ("es", "public_es", "es_available"),
        ):
            if not risk_row[available_field]:
                continue
            metric_id = f"risk_fraction.analytical.one_session.{measure}_{confidence_token}"
            target = by_metric[metric_id]
            risk_locator = SourceCellLocator(
                source_relative_path=risk_path,
                source_schema_name="risk-summary",
                source_schema_version="2.0",
                source_primary_key={
                    "confidence_level": risk_row["confidence_level"],
                    "evaluation_method": risk_row["evaluation_method"],
                    "horizon": risk_row["horizon"],
                    "model_id": risk_row["model_id"],
                },
                source_field=field,
            )
            target.update(
                {
                    "availability": "AVAILABLE",
                    "raw_value": cast(float, risk_row[field]) / 100000.0,
                    "reason_code": None,
                    "source_inputs": sorted(
                        (
                            {
                                "source_id": canonical_sha256_id(risk_locator.canonical_payload()),
                                "source_role": "M4_RISK_CELL",
                            },
                            {
                                "source_id": canonical_sha256_id(
                                    amount_locator.canonical_payload()
                                ),
                                "source_role": "PORTFOLIO_AMOUNT",
                            },
                        ),
                        key=lambda item: (item["source_role"], item["source_id"]),
                    ),
                }
            )
    holdings = []
    for index, security_id in enumerate(security_ids):
        ticker = "AAA" if index == 0 else "BBB"
        holdings.append(
            {
                "allocation_amount": 50000.0,
                "approved_current_mark": 100.0 + index,
                "attempt_id": attempt_id,
                "calculation_id": calculation_id,
                "currency": "USD",
                "exchange": "XNYS",
                "headline_driver_algorithm_id": "DETERMINISTIC_FHS_10D_ES_DRIVER_V1",
                "headline_driver_availability": "NOT_AVAILABLE",
                "headline_driver_rank": None,
                "headline_driver_reason_code": "HEADLINE_DRIVER_SOURCE_UNAVAILABLE",
                "headline_es_contribution_fraction": None,
                "headline_es_contribution_usd": None,
                "provider_resolution_id": f"resolution-{ticker.lower()}",
                "risk_factor_id": ("risk-a", "risk-b")[index],
                "security_id": security_id,
                "security_name": f"Synthetic {ticker}",
                "source_inputs": [],
                "ticker": ticker,
                "weight": 0.5,
            }
        )
    correlations = []
    values = ((1.0, 0.25), (0.25, 1.0))
    for row_index, row_id in enumerate(security_ids):
        for column_index, column_id in enumerate(security_ids):
            correlations.append(
                {
                    "algorithm_id": "RETAIL_HOLDING_CORRELATION_V1",
                    "attempt_id": attempt_id,
                    "calculation_id": calculation_id,
                    "column_security_id": column_id,
                    "correlation": values[row_index][column_index],
                    "observation_count": 252,
                    "row_security_id": row_id,
                    "return_snapshot_id": "sha256-" + "2" * 64,
                    "window_end_session": "2026-07-30",
                    "window_start_session": "2025-08-01",
                }
            )
    return {
        "retail-analytics": analytics,
        "retail-correlation": correlations,
        "retail-holding": holdings,
        "retail-result-context": context,
    }


def _extended_package() -> Any:
    m4 = _m4_package()
    files = {
        artifact.relative_path: artifact.content
        for artifact in m4.files
        if artifact.relative_path
        not in {
            CALCULATION_MANIFEST_PATH,
            ATTEMPT_MANIFEST_PATH,
            CHECKSUM_MANIFEST_PATH,
            SEAL_PATH,
        }
    }
    for name, payload in _retail_payloads(m4).items():
        files[RETAIL_ARTIFACT_PATHS[name]] = canonical_json_bytes(payload)
    calculation = _retail_calculation()
    attempt = _attempt(calculation, AttemptStatus.PARTIAL)
    return build_sealed_package(
        calculation,
        attempt,
        FinancialResultEnvelope(
            attempt,
            {"result": "partial"},
            failure_code=FailureCode("TEN_SESSION_REQUIRED_PAIR_INCOMPLETE"),
        ),
        files,
        dict(m4.schema_catalog) | {name: "1.0" for name in RETAIL_SCHEMA_NAMES},
    )


def test_m5_002_builder_is_byte_deterministic_and_preserves_every_m4_result_byte() -> None:
    source = _m4_package()
    payloads = _retail_payloads(source)
    first = build_retail_result_sealed_package(
        source_m4_package=source,
        context_payload=payloads["retail-result-context"],
        analytics_payload=payloads["retail-analytics"],
        holdings_payload=payloads["retail-holding"],
        correlations_payload=payloads["retail-correlation"],
    )
    second = build_retail_result_sealed_package(
        source_m4_package=source,
        context_payload=payloads["retail-result-context"],
        analytics_payload=payloads["retail-analytics"],
        holdings_payload=payloads["retail-holding"],
        correlations_payload=payloads["retail-correlation"],
    )
    assert first.package == second.package
    source_files = {
        row.relative_path: row.content
        for row in source.files
        if row.relative_path.startswith("models/")
    }
    extended_files = {
        row.relative_path: row.content
        for row in first.package.files
        if row.relative_path.startswith("models/")
    }
    assert extended_files == source_files
    assert validate_retail_result_package(first.package) == first


def test_m5_002_neutral_m4_extractor_reads_validated_cells_without_risk_dependency() -> None:
    source = _m4_package()
    evidence = extract_retail_m4_source_evidence(source)

    assert evidence.package == source
    assert evidence.calculation.calculation_id == source.calculation_id
    assert evidence.attempt.attempt_id == source.attempt_id
    assert evidence.ordered_risk_factor_ids == ("risk-a", "risk-b")
    assert evidence.algorithm_versions == (
        ("ANALYTICAL_DELTA_NORMAL_V1", "1.0.0"),
        ("DELTA_NORMAL_COVARIANCE_FIT_V1", "1.0.0"),
    )
    assert tuple((row.method, row.measure, row.confidence) for row in evidence.risk_cells) == (
        ("ANALYTICAL", "ES", 0.975),
        ("ANALYTICAL", "ES", 0.99),
        ("ANALYTICAL", "VAR", 0.95),
        ("ANALYTICAL", "VAR", 0.975),
        ("ANALYTICAL", "VAR", 0.99),
    )
    assert evidence.headline_contributions == ()


def _resign(package: Any, overrides: dict[str, bytes]) -> Any:
    files = {artifact.relative_path: artifact.content for artifact in package.files}
    files.update(overrides)
    result_artifacts = {
        path: content
        for path, content in files.items()
        if path
        not in {
            CALCULATION_MANIFEST_PATH,
            ATTEMPT_MANIFEST_PATH,
            CHECKSUM_MANIFEST_PATH,
            SEAL_PATH,
        }
    }
    calculation = _retail_calculation()
    attempt = _attempt(calculation, AttemptStatus.PARTIAL)
    return build_sealed_package(
        calculation,
        attempt,
        FinancialResultEnvelope(
            attempt,
            {"result": "partial"},
            failure_code=FailureCode("TEN_SESSION_REQUIRED_PAIR_INCOMPLETE"),
        ),
        result_artifacts,
        dict(package.schema_catalog),
    )


def test_retail_schema_inventory_is_closed_and_correlation_bound_is_d128() -> None:
    expected = {
        "retail-analytics": ("results/retail-analytics.v1.json", 89),
        "retail-correlation": ("results/retail-correlation.v1.json", 10_000),
        "retail-holding": ("results/retail-holdings.v1.json", 100),
        "retail-result-context": ("results/retail-result-context.v1.json", None),
    }
    for name, (path, maximum) in expected.items():
        schema = json.loads((SCHEMA_ROOT / f"{name}.v1.schema.json").read_bytes())
        assert schema["schema_name"] == name
        assert schema["schema_version"] == "1.0"
        assert schema["path"] == path
        assert schema.get("maxItems") == maximum
    context = json.loads((SCHEMA_ROOT / "retail-result-context.v1.schema.json").read_bytes())
    assert "target_sessions" in context["required"]
    assert context["properties"]["horizon_sessions"] == {
        "type": "array",
        "minItems": 1,
        "maxItems": 2,
        "items": {"enum": [1, 10]},
        "uniqueItems": True,
    }
    assert context["properties"]["target_sessions"]["minItems"] == 2


def test_complete_extension_roundtrips_and_legacy_m4_is_explicitly_unavailable() -> None:
    extended = _extended_package()
    validated = validate_retail_result_package(extended)
    assert validated.package is extended
    assert len(validated.holdings) == 2
    assert len(validated.correlations) == 4
    legacy = validate_retail_result_package_compatible(_m4_package())
    assert not legacy.dashboard_projection_available
    assert str(legacy.reason_code) == "DASHBOARD_PROJECTION_NOT_AVAILABLE"


def test_json_object_array_and_validated_v2_parquet_exact_cells() -> None:
    package = _extended_package()
    context = SourceCellLocator(
        source_relative_path=RETAIL_ARTIFACT_PATHS["retail-result-context"],
        source_schema_name="retail-result-context",
        source_schema_version="1.0",
        source_primary_key={
            "attempt_id": package.attempt_id,
            "calculation_id": package.calculation_id,
        },
        source_field="portfolio_amount",
    )
    holding = SourceCellLocator(
        source_relative_path=RETAIL_ARTIFACT_PATHS["retail-holding"],
        source_schema_name="retail-holding",
        source_schema_version="1.0",
        source_primary_key={"security_id": "SECURITY-AAA"},
        source_field="weight",
    )
    assert (
        read_format_aware_source_cell(
            package,
            context,
            expected_attempt_id=package.attempt_id,
            consumed_fields_understood=True,
        )
        == 100000.0
    )
    assert (
        read_source_cell(
            package,
            context,
            expected_attempt_id=package.attempt_id,
            consumed_fields_understood=True,
        )
        == 100000.0
    )
    assert (
        read_format_aware_source_cell(
            package,
            holding,
            expected_attempt_id=package.attempt_id,
            consumed_fields_understood=True,
        )
        == 0.5
    )

    validated = validate_retail_result_package(package)
    risk_table = next(
        table
        for table in validated.advanced_risk.evaluations[0].tables
        if table.schema_name == "risk-summary"
    )
    risk_row = next(iter(risk_table.rows)).as_mapping()
    path = next(
        artifact.relative_path
        for artifact in package.files
        if artifact.relative_path.endswith("/tables/risk-summary.v2/part-00000.parquet")
    )
    locator = SourceCellLocator(
        source_relative_path=path,
        source_schema_name="risk-summary",
        source_schema_version="2.0",
        source_primary_key={
            "confidence_level": risk_row["confidence_level"],
            "evaluation_method": risk_row["evaluation_method"],
            "horizon": risk_row["horizon"],
            "model_id": risk_row["model_id"],
        },
        source_field="public_var",
    )
    assert (
        read_format_aware_source_cell(
            package,
            locator,
            expected_attempt_id=package.attempt_id,
            consumed_fields_understood=True,
        )
        == risk_row["public_var"]
    )


def test_partial_key_lineage_matrix_and_checksum_fail_closed() -> None:
    package = _extended_package()
    partial = SourceCellLocator(
        source_relative_path=next(
            artifact.relative_path
            for artifact in package.files
            if artifact.relative_path.endswith("/tables/risk-summary.v2/part-00000.parquet")
        ),
        source_schema_name="risk-summary",
        source_schema_version="2.0",
        source_primary_key={"model_id": "model-sha256-" + "0" * 64},
        source_field="public_var",
    )
    with pytest.raises(RetailResultArtifactError) as missing_key:
        read_format_aware_source_cell(
            package,
            partial,
            expected_attempt_id=package.attempt_id,
            consumed_fields_understood=True,
        )
    assert str(missing_key.value.code) == "SOURCE_CELL_PRIMARY_KEY_INVALID"

    payloads = _retail_payloads(package)
    correlations = cast(list[dict[str, object]], payloads["retail-correlation"])
    correlations[1]["correlation"] = 0.5
    forged = _resign(
        package,
        {RETAIL_ARTIFACT_PATHS["retail-correlation"]: canonical_json_bytes(correlations)},
    )
    with pytest.raises(RetailResultArtifactError) as asymmetric:
        validate_retail_result_package(forged)
    assert str(asymmetric.value.code) == "RETAIL_ARTIFACT_CORRELATION_MATRIX_INVALID"

    target = next(
        artifact
        for artifact in package.files
        if artifact.relative_path.endswith("retail-analytics.v1.json")
    )
    tampered_files = tuple(
        ArtifactFile(row.relative_path, row.content + b" ") if row is target else row
        for row in package.files
    )
    with pytest.raises(RetailResultArtifactError) as checksum:
        validate_retail_result_package(replace(package, files=tampered_files))
    assert str(checksum.value.code) == "SEALED_PACKAGE_CHECKSUM_MISMATCH"


def test_context_and_analytics_source_lineage_cannot_be_self_asserted() -> None:
    package = _extended_package()
    payloads = _retail_payloads(package)
    context = cast(dict[str, object], payloads["retail-result-context"])
    context["return_snapshot_id"] = "sha256-" + "8" * 64
    forged_context = _resign(
        package,
        {
            RETAIL_ARTIFACT_PATHS["retail-result-context"]: canonical_json_bytes(context),
        },
    )
    with pytest.raises(RetailResultArtifactError) as lineage:
        validate_retail_result_package(forged_context)
    assert str(lineage.value.code) == "RETAIL_ARTIFACT_LINEAGE_MISMATCH"

    payloads = _retail_payloads(package)
    analytics = cast(list[dict[str, object]], payloads["retail-analytics"])
    target = next(
        row
        for row in analytics
        if row["metric_id"] == "risk_fraction.analytical.one_session.var_95"
    )
    assert target["availability"] == "AVAILABLE"
    valid_sources = _resign(
        package,
        {RETAIL_ARTIFACT_PATHS["retail-analytics"]: canonical_json_bytes(analytics)},
    )
    validate_retail_result_package(valid_sources)

    target_sources = cast(list[dict[str, object]], target["source_inputs"])
    target_sources[0]["source_id"] = "sha256-" + "9" * 64
    forged_sources = _resign(
        package,
        {RETAIL_ARTIFACT_PATHS["retail-analytics"]: canonical_json_bytes(analytics)},
    )
    with pytest.raises(RetailResultArtifactError) as source_lineage:
        validate_retail_result_package(forged_sources)
    assert str(source_lineage.value.code) == "RETAIL_ARTIFACT_SOURCE_INPUT_INVALID"


def test_m4_capability_cannot_be_forged_unavailable_or_revalued() -> None:
    package = _extended_package()
    payloads = _retail_payloads(package)
    analytics = cast(list[dict[str, object]], payloads["retail-analytics"])
    target = next(
        row
        for row in analytics
        if row["metric_id"] == "risk_fraction.analytical.one_session.var_95"
    )
    target.update(
        {
            "availability": "NOT_AVAILABLE",
            "raw_value": None,
            "reason_code": "SOURCE_CAPABILITY_UNAVAILABLE",
            "source_inputs": [],
        }
    )
    forged_unavailable = _resign(
        package,
        {RETAIL_ARTIFACT_PATHS["retail-analytics"]: canonical_json_bytes(analytics)},
    )
    with pytest.raises(RetailResultArtifactError) as unavailable:
        validate_retail_result_package(forged_unavailable)
    assert str(unavailable.value.code) == "RETAIL_ARTIFACT_AVAILABILITY_INVALID"

    payloads = _retail_payloads(package)
    analytics = cast(list[dict[str, object]], payloads["retail-analytics"])
    target = next(
        row
        for row in analytics
        if row["metric_id"] == "risk_fraction.analytical.one_session.var_95"
    )
    target["raw_value"] = cast(float, target["raw_value"]) + 0.000001
    forged_value = _resign(
        package,
        {RETAIL_ARTIFACT_PATHS["retail-analytics"]: canonical_json_bytes(analytics)},
    )
    with pytest.raises(RetailResultArtifactError) as value:
        validate_retail_result_package(forged_value)
    assert str(value.value.code) == "RETAIL_ARTIFACT_AVAILABILITY_INVALID"


def test_available_model_range_is_exact_and_excludes_validation_mc(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package = _extended_package()
    validated = validate_retail_result_package(package)
    payloads = _retail_payloads(package)
    context = cast(dict[str, Any], payloads["retail-result-context"])
    analytics = cast(list[dict[str, Any]], payloads["retail-analytics"])
    sources = retail_results_module._m4_risk_sources(validated.advanced_risk)
    sources[("EMPIRICAL_HISTORICAL", "ONE_US_SESSION", "VAR", 0.95)] = (
        retail_results_module._M4RiskCell(
            source_input={
                "source_id": "sha256-" + "a" * 64,
                "source_role": "M4_RISK_CELL",
            },
            public_value=15.0,
        )
    )
    sources[("NORMAL_MONTE_CARLO_VALIDATION", "ONE_US_SESSION", "VAR", 0.95)] = (
        retail_results_module._M4RiskCell(
            source_input={
                "source_id": "sha256-" + "b" * 64,
                "source_role": "M4_RISK_CELL",
            },
            public_value=999.0,
        )
    )
    monkeypatch.setattr(retail_results_module, "_m4_risk_sources", lambda _advanced: sources)
    by_id = {cast(str, row["metric_id"]): row for row in analytics}
    changed_ids = (
        "risk_fraction.empirical_historical.one_session.var_95",
        "risk_fraction.normal_monte_carlo_validation.one_session.var_95",
        "model_range.one_session.var_95.dispersion.portfolio_fraction",
        "model_range.one_session.var_95.dispersion.usd",
        "model_range.one_session.var_95.maximum.portfolio_fraction",
        "model_range.one_session.var_95.maximum.usd",
        "model_range.one_session.var_95.minimum.portfolio_fraction",
        "model_range.one_session.var_95.minimum.usd",
    )
    for metric_id in changed_ids:
        state = retail_results_module._expected_m4_metric_state(
            metric_id,
            context=context,
            advanced_sources=sources,
        )
        assert state is not None
        availability, reason, inputs, raw_value = state
        by_id[metric_id].update(
            {
                "availability": availability,
                "raw_value": raw_value,
                "reason_code": reason,
                "source_inputs": list(inputs),
            }
        )

    retail_results_module._validate_analytics(
        analytics,
        calculation_id=package.calculation_id,
        attempt_id=package.attempt_id,
        context=context,
        advanced=validated.advanced_risk,
    )
    assert by_id["model_range.one_session.var_95.maximum.usd"]["raw_value"] == 15.0
    assert by_id["model_range.one_session.var_95.maximum.portfolio_fraction"]["raw_value"] == (
        15.0 / 100000.0
    )
    assert by_id["model_range.one_session.var_95.maximum.usd"]["raw_value"] != 999.0

    by_id["model_range.one_session.var_95.dispersion.usd"]["raw_value"] = 998.0
    with pytest.raises(RetailResultArtifactError) as forged_range:
        retail_results_module._validate_analytics(
            analytics,
            calculation_id=package.calculation_id,
            attempt_id=package.attempt_id,
            context=context,
            advanced=validated.advanced_risk,
        )
    assert str(forged_range.value.code) == "RETAIL_ARTIFACT_AVAILABILITY_INVALID"


@pytest.mark.parametrize(
    ("field", "replacement"),
    (
        ("as_of_session", "2026-07-29"),
        ("market_data_cutoff", "2026-07-30T19:59:59.000000Z"),
        ("forecast_issue_time", "2026-07-30T19:59:59.000000Z"),
        (
            "target_sessions",
            [
                {"horizon_sessions": 1, "target_session": "2026-08-03"},
                {"horizon_sessions": 10, "target_session": "2026-08-14"},
            ],
        ),
    ),
)
def test_calendar_cutoff_issue_and_targets_are_exact_lineage(
    field: str, replacement: object
) -> None:
    package = _extended_package()
    payloads = _retail_payloads(package)
    context = cast(dict[str, object], payloads["retail-result-context"])
    context[field] = replacement
    forged = _resign(
        package,
        {RETAIL_ARTIFACT_PATHS["retail-result-context"]: canonical_json_bytes(context)},
    )
    with pytest.raises(RetailResultArtifactError) as lineage:
        validate_retail_result_package(forged)
    assert str(lineage.value.code) == "RETAIL_ARTIFACT_LINEAGE_MISMATCH"


@pytest.mark.parametrize("inventory_field", ("algorithm_versions", "model_inventory"))
def test_algorithm_versions_and_model_inventory_are_exact_lineage(
    inventory_field: str,
) -> None:
    package = _extended_package()
    payloads = _retail_payloads(package)
    context = cast(dict[str, object], payloads["retail-result-context"])
    inventory = cast(list[dict[str, object]], context[inventory_field])
    if inventory_field == "algorithm_versions":
        inventory[0]["version"] = "9.9.9"
    else:
        inventory[0]["evaluation_method"] = "EMPIRICAL_HISTORICAL"
    forged = _resign(
        package,
        {RETAIL_ARTIFACT_PATHS["retail-result-context"]: canonical_json_bytes(context)},
    )
    with pytest.raises(RetailResultArtifactError) as lineage:
        validate_retail_result_package(forged)
    assert str(lineage.value.code) == "RETAIL_ARTIFACT_LINEAGE_MISMATCH"


def test_holding_risk_factor_mapping_is_explicit_even_without_headline_capability() -> None:
    package = _extended_package()
    payloads = _retail_payloads(package)
    holdings = cast(list[dict[str, object]], payloads["retail-holding"])
    holdings[0]["risk_factor_id"], holdings[1]["risk_factor_id"] = (
        holdings[1]["risk_factor_id"],
        holdings[0]["risk_factor_id"],
    )
    forged = _resign(
        package,
        {RETAIL_ARTIFACT_PATHS["retail-holding"]: canonical_json_bytes(holdings)},
    )
    with pytest.raises(RetailResultArtifactError) as lineage:
        validate_retail_result_package(forged)
    assert str(lineage.value.code) == "RETAIL_ARTIFACT_LINEAGE_MISMATCH"


def test_available_headline_fraction_is_reconciled_to_the_same_public_es() -> None:
    package = _extended_package()
    validated = validate_retail_result_package(package)
    analytical = validated.advanced_risk.evaluations[0]
    result = analytical.model_result_payload()
    base = (
        f"models/{result['registered_model_slug']}/{result['model_id']}/evaluations/"
        f"DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D/tables"
    )
    risk_row = next(
        row.as_mapping()
        for table in analytical.tables
        if table.schema_name == "risk-summary"
        for row in table.rows
        if row["confidence_level"] == 0.975
    )
    risk_row.update(
        {
            "evaluation_method": "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
            "horizon": "TEN_US_SESSIONS",
            "public_es": 20.0,
        }
    )
    contribution_rows = []
    for factor_id, contribution in (("risk-a", 12.0), ("risk-b", 8.0)):
        contribution_rows.append(
            {
                "aggregation_dimension": "POSITION",
                "confidence_level": 0.975,
                "evaluation_method": "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
                "horizon": "TEN_US_SESSIONS",
                "member_id": factor_id,
                "model_id": result["model_id"],
                "risk_measure": "ES",
                "signed_loss_contribution": contribution,
            }
        )

    class _Row:
        def __init__(self, row: dict[str, object]) -> None:
            self._row = row

        def as_mapping(self) -> dict[str, object]:
            return self._row

        def __getitem__(self, key: str) -> object:
            return self._row[key]

    class _Table:
        def __init__(self, name: str, rows: list[dict[str, object]]) -> None:
            self.schema_name = name
            self.rows = tuple(_Row(row) for row in rows)

    class _Evaluation:
        tables = (
            _Table("contribution", contribution_rows),
            _Table("risk-summary", [risk_row]),
        )

        @staticmethod
        def model_result_payload() -> dict[str, object]:
            return {
                **result,
                "evaluation_method": "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
                "horizon": "TEN_US_SESSIONS",
            }

    class _Advanced:
        evaluations = (_Evaluation(),)

    payloads = _retail_payloads(package)
    holdings = cast(list[dict[str, object]], payloads["retail-holding"])
    for rank, (row, contribution) in enumerate(zip(holdings, (12.0, 8.0), strict=True), start=1):
        contribution_locator = SourceCellLocator(
            source_relative_path=f"{base}/contribution.v2/part-00000.parquet",
            source_schema_name="contribution",
            source_schema_version="2.0",
            source_primary_key={
                "aggregation_dimension": "POSITION",
                "confidence_level": 0.975,
                "evaluation_method": "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
                "horizon": "TEN_US_SESSIONS",
                "member_id": row["risk_factor_id"],
                "model_id": result["model_id"],
                "risk_measure": "ES",
            },
            source_field="signed_loss_contribution",
        )
        risk_locator = SourceCellLocator(
            source_relative_path=f"{base}/risk-summary.v2/part-00000.parquet",
            source_schema_name="risk-summary",
            source_schema_version="2.0",
            source_primary_key={
                "confidence_level": 0.975,
                "evaluation_method": "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
                "horizon": "TEN_US_SESSIONS",
                "model_id": result["model_id"],
            },
            source_field="public_es",
        )
        row.update(
            {
                "headline_driver_availability": "AVAILABLE",
                "headline_driver_rank": rank,
                "headline_driver_reason_code": None,
                "headline_es_contribution_fraction": contribution / 20.0,
                "headline_es_contribution_usd": contribution,
                "source_inputs": sorted(
                    (
                        {
                            "source_id": _locator_hash(contribution_locator),
                            "source_role": "M4_CONTRIBUTION_CELL",
                        },
                        {
                            "source_id": _locator_hash(risk_locator),
                            "source_role": "M4_RISK_CELL",
                        },
                    ),
                    key=lambda item: (item["source_role"], item["source_id"]),
                ),
            }
        )
    _validate_holdings(
        holdings,
        calculation_id=package.calculation_id,
        attempt_id=package.attempt_id,
        ordered_security_ids=("SECURITY-AAA", "SECURITY-BBB"),
        ordered_risk_factor_ids=("risk-a", "risk-b"),
        advanced=cast(Any, _Advanced()),
    )
    holdings[0]["headline_es_contribution_fraction"] = 0.59
    with pytest.raises(RetailResultArtifactError) as forged_fraction:
        _validate_holdings(
            holdings,
            calculation_id=package.calculation_id,
            attempt_id=package.attempt_id,
            ordered_security_ids=("SECURITY-AAA", "SECURITY-BBB"),
            ordered_risk_factor_ids=("risk-a", "risk-b"),
            advanced=cast(Any, _Advanced()),
        )
    assert str(forged_fraction.value.code) == "RETAIL_ARTIFACT_SOURCE_INPUT_INVALID"


def test_zero_public_es_requires_explicit_unavailable_headline_state() -> None:
    package = _extended_package()
    validated = validate_retail_result_package(package)
    analytical = validated.advanced_risk.evaluations[0]
    result = analytical.model_result_payload()
    risk_row = next(
        row.as_mapping()
        for table in analytical.tables
        if table.schema_name == "risk-summary"
        for row in table.rows
        if row["confidence_level"] == 0.975
    )
    risk_row.update(
        {
            "evaluation_method": "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
            "horizon": "TEN_US_SESSIONS",
            "public_es": 0.0,
        }
    )
    contribution_rows = [
        {
            "aggregation_dimension": "POSITION",
            "confidence_level": 0.975,
            "evaluation_method": "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
            "horizon": "TEN_US_SESSIONS",
            "member_id": factor_id,
            "model_id": result["model_id"],
            "risk_measure": "ES",
            "signed_loss_contribution": 0.0,
        }
        for factor_id in ("risk-a", "risk-b")
    ]

    class _Row:
        def __init__(self, row: dict[str, object]) -> None:
            self._row = row

        def as_mapping(self) -> dict[str, object]:
            return self._row

        def __getitem__(self, key: str) -> object:
            return self._row[key]

    class _Table:
        def __init__(self, name: str, rows: list[dict[str, object]]) -> None:
            self.schema_name = name
            self.rows = tuple(_Row(row) for row in rows)

    class _Evaluation:
        tables = (
            _Table("contribution", contribution_rows),
            _Table("risk-summary", [risk_row]),
        )

        @staticmethod
        def model_result_payload() -> dict[str, object]:
            return {
                **result,
                "evaluation_method": "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
                "horizon": "TEN_US_SESSIONS",
            }

    class _Advanced:
        evaluations = (_Evaluation(),)

    payloads = _retail_payloads(package)
    holdings = cast(list[dict[str, object]], payloads["retail-holding"])
    for row in holdings:
        row["headline_driver_reason_code"] = "HEADLINE_DRIVER_ZERO_PORTFOLIO_ES"
    _validate_holdings(
        holdings,
        calculation_id=package.calculation_id,
        attempt_id=package.attempt_id,
        ordered_security_ids=("SECURITY-AAA", "SECURITY-BBB"),
        ordered_risk_factor_ids=("risk-a", "risk-b"),
        advanced=cast(Any, _Advanced()),
    )
    holdings[0]["headline_driver_reason_code"] = "HEADLINE_DRIVER_SOURCE_UNAVAILABLE"
    with pytest.raises(RetailResultArtifactError) as forged_reason:
        _validate_holdings(
            holdings,
            calculation_id=package.calculation_id,
            attempt_id=package.attempt_id,
            ordered_security_ids=("SECURITY-AAA", "SECURITY-BBB"),
            ordered_risk_factor_ids=("risk-a", "risk-b"),
            advanced=cast(Any, _Advanced()),
        )
    assert str(forged_reason.value.code) == "RETAIL_ARTIFACT_SOURCE_INPUT_INVALID"


def test_no_financial_engine_dependency_enters_persistence_module() -> None:
    source = (
        __import__("pathlib").Path(__file__).resolve().parents[3]
        / "src/equity_risk_engine/persistence/retail_results.py"
    ).read_text(encoding="utf-8")
    for forbidden in (
        "equity_risk_engine.risk",
        "equity_risk_engine.models",
        "equity_risk_engine.simulation",
        "equity_risk_engine.valuation",
        "equity_risk_engine.presentation",
        "equity_risk_engine.api",
        "equity_risk_engine.web",
    ):
        assert forbidden not in source
