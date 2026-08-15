"""D120/M4-001 generation-2 schema-source contract tests."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, cast

import pytest

JsonObject = dict[str, Any]

SCHEMA_ROOT = Path(__file__).resolve().parents[3] / "schemas"

V1_SHA256 = {
    "contribution.v1.schema.json": (
        "ad35d1bd21852056df17ff4b81d835074e70cdad88e22c1ff965503f9e17aaa1"
    ),
    "diagnostics.v1.schema.json": (
        "5ac72b86abc62640ca5eda8b7034c38d19994aa9ae67a4284977c5620fd60fad"
    ),
    "model-result.v1.schema.json": (
        "c514f2c7c237ee0aaf8c1ea6f7e65d77361c73a248d550f0c8282a6cb9a15feb"
    ),
    "risk-summary.v1.schema.json": (
        "4873c52f0a2d9a16baffebfe0c53d1dfde2041cd4e63229c11ed3a70fd3d03c3"
    ),
    "scenario-pnl.v1.schema.json": (
        "0128d977c34ca81a79d15c2ce9afda73037891fd747a33047e963e154fadd371"
    ),
    "tail-scenario-position.v1.schema.json": (
        "db04e1a65f6482452ebeb1a46aac6071e695e15ec2f20cb0d62528c0faab5898"
    ),
    "tail-scenario.v1.schema.json": (
        "0bd6d1a42d25efbfb780ec04e94e430fbd2b8ac6e70eb9976d8498d8f07805e3"
    ),
}

V2_SCHEMA_NAMES = {
    "conditional-volatility-fit.v2.schema.json",
    "conditional-volatility-state.v2.schema.json",
    "contribution.v2.schema.json",
    "diagnostics.v2.schema.json",
    "fitted-model.v2.schema.json",
    "model-result.v2.schema.json",
    "risk-summary.v2.schema.json",
    "scenario-factor-state.v2.schema.json",
    "scenario-pnl.v2.schema.json",
    "student-t-profile.v2.schema.json",
    "tail-cluster.v2.schema.json",
    "tail-scenario-position.v2.schema.json",
    "tail-scenario.v2.schema.json",
}

CARRIED_TABLE_APPENDS = {
    "risk-summary": [
        ["model_semantic_version", "UTF8", False],
        ["horizon_sessions", "INT64", False],
        ["fit_algorithm_id", "UTF8", False],
        ["evaluation_algorithm_id", "UTF8", False],
        ["enumeration_policy_id", "UTF8", True],
        ["source_start_session", "DATE32", True],
        ["source_end_session", "DATE32", True],
        ["source_scenario_count", "INT64", True],
        ["var_effective_tail_count", "FLOAT64", True],
        ["var_distinct_source_cluster_count", "INT64", True],
        ["var_source_concentration", "FLOAT64", True],
        ["es_distinct_source_cluster_count", "INT64", True],
        ["es_source_concentration", "FLOAT64", True],
    ],
    "contribution": [
        ["model_semantic_version", "UTF8", False],
        ["horizon", "UTF8", False],
        ["horizon_sessions", "INT64", False],
        ["fit_algorithm_id", "UTF8", False],
        ["evaluation_algorithm_id", "UTF8", False],
    ],
    "scenario-pnl": [
        ["model_semantic_version", "UTF8", False],
        ["horizon", "UTF8", False],
        ["horizon_sessions", "INT64", False],
        ["fit_algorithm_id", "UTF8", False],
        ["evaluation_algorithm_id", "UTF8", False],
        ["scenario_origin_kind", "UTF8", False],
        ["enumeration_index", "INT64", False],
        ["source_start_session", "DATE32", True],
        ["source_end_session", "DATE32", True],
        ["source_start_schedule_index", "INT64", True],
        ["source_end_schedule_index", "INT64", True],
    ],
    "tail-scenario": [
        ["fitted_model_id", "UTF8", False],
        ["model_semantic_version", "UTF8", False],
        ["horizon", "UTF8", False],
        ["horizon_sessions", "INT64", False],
        ["fit_algorithm_id", "UTF8", False],
        ["evaluation_algorithm_id", "UTF8", False],
        ["scenario_origin_kind", "UTF8", False],
        ["enumeration_index", "INT64", False],
        ["source_start_session", "DATE32", True],
        ["source_end_session", "DATE32", True],
        ["source_start_schedule_index", "INT64", True],
        ["source_end_schedule_index", "INT64", True],
        ["source_tail_cluster_id", "UTF8", True],
    ],
    "tail-scenario-position": [
        ["fitted_model_id", "UTF8", False],
        ["model_semantic_version", "UTF8", False],
        ["horizon", "UTF8", False],
        ["horizon_sessions", "INT64", False],
        ["fit_algorithm_id", "UTF8", False],
        ["evaluation_algorithm_id", "UTF8", False],
        ["scenario_origin_kind", "UTF8", False],
        ["enumeration_index", "INT64", False],
        ["source_start_session", "DATE32", True],
        ["source_end_session", "DATE32", True],
        ["source_start_schedule_index", "INT64", True],
        ["source_end_schedule_index", "INT64", True],
        ["source_tail_cluster_id", "UTF8", True],
    ],
}

PRIMARY_KEYS = {
    "risk-summary": ["model_id", "evaluation_method", "horizon", "confidence_level"],
    "contribution": [
        "model_id",
        "evaluation_method",
        "horizon",
        "confidence_level",
        "risk_measure",
        "aggregation_dimension",
        "member_id",
    ],
    "scenario-pnl": ["model_id", "evaluation_method", "horizon", "scenario_id"],
    "tail-scenario": [
        "model_id",
        "evaluation_method",
        "horizon",
        "confidence_level",
        "tail_set_id",
        "tail_rank",
        "scenario_id",
    ],
    "tail-scenario-position": [
        "model_id",
        "evaluation_method",
        "horizon",
        "confidence_level",
        "tail_set_id",
        "scenario_id",
        "component_type",
        "component_id",
    ],
    "conditional-volatility-fit": ["model_id", "fitted_model_id", "risk_factor_id"],
    "conditional-volatility-state": [
        "model_id",
        "fitted_model_id",
        "risk_factor_id",
        "source_session",
    ],
    "student-t-profile": ["model_id", "fitted_model_id", "profile_point_index"],
    "scenario-factor-state": [
        "model_id",
        "evaluation_method",
        "horizon",
        "scenario_id",
        "step_index",
        "risk_factor_id",
    ],
    "tail-cluster": [
        "model_id",
        "evaluation_method",
        "horizon",
        "confidence_level",
        "risk_measure",
        "tail_set_id",
        "cluster_id",
    ],
}

EVALUATION_TABLE_PREFIX = (
    "models/<registered-model-slug>/<model-id>/evaluations/<evaluation-method>/tables"
)
FIT_TABLE_PREFIX = "models/<registered-model-slug>/<model-id>/fits/<fitted-model-id>/tables"
TABLE_PATHS = {
    "risk-summary": f"{EVALUATION_TABLE_PREFIX}/risk-summary.v2/part-NNNNN.parquet",
    "contribution": f"{EVALUATION_TABLE_PREFIX}/contribution.v2/part-NNNNN.parquet",
    "scenario-pnl": f"{EVALUATION_TABLE_PREFIX}/scenario-pnl.v2/part-NNNNN.parquet",
    "tail-scenario": f"{EVALUATION_TABLE_PREFIX}/tail-scenario.v2/part-NNNNN.parquet",
    "tail-scenario-position": (
        f"{EVALUATION_TABLE_PREFIX}/tail-scenario-position.v2/part-NNNNN.parquet"
    ),
    "conditional-volatility-fit": (
        f"{FIT_TABLE_PREFIX}/conditional-volatility-fit.v2/part-NNNNN.parquet"
    ),
    "conditional-volatility-state": (
        f"{FIT_TABLE_PREFIX}/conditional-volatility-state.v2/part-NNNNN.parquet"
    ),
    "student-t-profile": f"{FIT_TABLE_PREFIX}/student-t-profile.v2/part-NNNNN.parquet",
    "scenario-factor-state": (
        f"{EVALUATION_TABLE_PREFIX}/scenario-factor-state.v2/part-NNNNN.parquet"
    ),
    "tail-cluster": f"{EVALUATION_TABLE_PREFIX}/tail-cluster.v2/part-NNNNN.parquet",
}

NEW_TABLE_FIELDS = {
    "conditional-volatility-fit": """
        calculation_id UTF8 false; attempt_id UTF8 false; model_id UTF8 false;
        fitted_model_id UTF8 false; model_semantic_version UTF8 false;
        risk_factor_id UTF8 false; selected_specification UTF8 false;
        conditional_volatility_policy_id UTF8 false; fit_algorithm_id UTF8 false;
        likelihood_algorithm_id UTF8 false; optimizer_policy_id UTF8 false;
        diagnostics_policy_id UTF8 false; initialization_policy_id UTF8 false;
        parameter_constraint_policy_id UTF8 false; fallback_policy_id UTF8 false;
        symmetric_fallback_enabled BOOLEAN false; fallback_used BOOLEAN false;
        primary_failure_codes UTF8_LIST false; presample_variance FLOAT64 false;
        initialization_floor FLOAT64 false; omega FLOAT64 false; alpha FLOAT64 false;
        gamma FLOAT64 false; beta FLOAT64 false; persistence FLOAT64 false;
        selected_start_number INT64 false; objective_per_observation FLOAT64 false;
        iteration_count INT64 false; termination_code UTF8 false;
        one_step_forecast_variance FLOAT64 false;
        conditional_variance_series_id UTF8 false; raw_residual_series_id UTF8 false;
        normalized_residual_series_id UTF8 false; finding_codes UTF8_LIST false
    """,
    "conditional-volatility-state": """
        calculation_id UTF8 false; attempt_id UTF8 false; model_id UTF8 false;
        fitted_model_id UTF8 false; model_semantic_version UTF8 false;
        risk_factor_id UTF8 false; source_session DATE32 false;
        source_schedule_index INT64 false; source_return_id UTF8 false;
        return_value FLOAT64 false; conditional_variance FLOAT64 false;
        raw_standardized_residual FLOAT64 false; normalization_mean FLOAT64 false;
        normalization_sample_sd FLOAT64 false; normalized_residual FLOAT64 false;
        normalized_residual_row_id UTF8 false; conditional_variance_series_id UTF8 false;
        raw_residual_series_id UTF8 false; normalized_residual_series_id UTF8 false
    """,
    "student-t-profile": """
        calculation_id UTF8 false; attempt_id UTF8 false; model_id UTF8 false;
        fitted_model_id UTF8 false; model_semantic_version UTF8 false;
        profile_point_index INT64 false; nu FLOAT64 false;
        objective_per_observation FLOAT64 false; point_kinds UTF8_LIST false;
        likelihood_ratio_cutoff FLOAT64 false;
        inside_likelihood_ratio_interval BOOLEAN false
    """,
    "scenario-factor-state": """
        calculation_id UTF8 false; attempt_id UTF8 false; model_id UTF8 false;
        fitted_model_id UTF8 false; model_semantic_version UTF8 false;
        evaluation_method UTF8 false; evaluation_algorithm_id UTF8 false;
        horizon UTF8 false; horizon_sessions INT64 false; scenario_id UTF8 false;
        scenario_set_id UTF8 false; scenario_vector_id UTF8 false;
        enumeration_index INT64 false; scenario_weight FLOAT64 false;
        step_index INT64 false; risk_factor_id UTF8 false; source_session DATE32 false;
        source_schedule_index INT64 false; source_row_id UTF8 false;
        source_value_kind UTF8 false; source_value FLOAT64 false;
        conditional_variance_before FLOAT64 true; generated_step_log_return FLOAT64 false;
        conditional_variance_after FLOAT64 true; terminal_factor_log_return FLOAT64 false;
        recursion_policy_id UTF8 true
    """,
    "tail-cluster": """
        calculation_id UTF8 false; attempt_id UTF8 false; model_id UTF8 false;
        fitted_model_id UTF8 false; model_semantic_version UTF8 false;
        evaluation_method UTF8 false; evaluation_algorithm_id UTF8 false;
        horizon UTF8 false; horizon_sessions INT64 false; confidence_level FLOAT64 false;
        risk_measure UTF8 false; tail_set_id UTF8 false; cluster_id UTF8 false;
        cluster_index INT64 false; cluster_algorithm_id UTF8 false;
        source_start_session DATE32 false; source_end_session DATE32 false;
        source_start_schedule_index INT64 false; source_end_schedule_index INT64 false;
        member_scenario_ids UTF8_LIST false; member_count INT64 false;
        boundary_member_count INT64 false; selected_probability_mass FLOAT64 false;
        equal_scenario_weight FLOAT64 false; full_equivalent_member_count FLOAT64 false;
        total_tail_probability_mass FLOAT64 false; cluster_mass_fraction FLOAT64 false;
        source_concentration FLOAT64 false
    """,
}


def _load(name: str) -> JsonObject:
    return cast(JsonObject, json.loads((SCHEMA_ROOT / name).read_text(encoding="utf-8")))


def _parse_fields(specification: str) -> list[list[object]]:
    rows: list[list[object]] = []
    for raw_row in specification.split(";"):
        tokens = raw_row.split()
        if tokens:
            name, physical_type, nullable = tokens
            rows.append([name, physical_type, nullable == "true"])
    return rows


def _object_schemas(value: Any) -> list[JsonObject]:
    if isinstance(value, dict):
        nested: list[JsonObject] = [value] if value.get("type") == "object" else []
        for child in value.values():
            nested.extend(_object_schemas(child))
        return nested
    if isinstance(value, list):
        nested = []
        for child in value:
            nested.extend(_object_schemas(child))
        return nested
    return []


def _reject_non_json_number(value: str) -> None:
    raise ValueError(value)


def test_generation_two_inventory_is_exact_and_v1_sources_are_byte_immutable() -> None:
    # This is the exact M4 generation-two inventory. Later append-only milestone
    # generations share the repository schema namespace and are verified separately.
    actual_v2 = {path.name for path in SCHEMA_ROOT.glob("*.v2.schema.json")}
    assert actual_v2 >= V2_SCHEMA_NAMES
    for name, expected_digest in V1_SHA256.items():
        assert hashlib.sha256((SCHEMA_ROOT / name).read_bytes()).hexdigest() == expected_digest


def test_every_generation_two_source_is_valid_json_and_has_no_v1_schema_reference() -> None:
    for name in V2_SCHEMA_NAMES:
        raw = (SCHEMA_ROOT / name).read_text(encoding="utf-8")
        json.loads(raw, parse_constant=_reject_non_json_number)
        assert ".v1.schema.json" not in raw


def test_carried_tables_preserve_v1_prefix_and_append_only_d120_fields() -> None:
    for schema_name, expected_append in CARRIED_TABLE_APPENDS.items():
        v1 = _load(f"{schema_name}.v1.schema.json")
        v2 = _load(f"{schema_name}.v2.schema.json")
        v1_fields = v1["fields"]
        assert v2["fields"] == [*v1_fields, *expected_append]
        assert v2["primary_key"] == PRIMARY_KEYS[schema_name]
        assert v2["schema_version"] == "2.0"
        assert ".v2/part-NNNNN.parquet" in str(v2["path"])


def test_new_table_field_order_physical_types_nullability_and_keys_are_exact() -> None:
    for schema_name, field_specification in NEW_TABLE_FIELDS.items():
        source = _load(f"{schema_name}.v2.schema.json")
        assert source["fields"] == _parse_fields(field_specification)
        assert source["primary_key"] == PRIMARY_KEYS[schema_name]
        assert source["schema_name"] == schema_name
        assert source["schema_version"] == "2.0"


def test_every_v2_table_has_complete_fit_lineage_without_duplicate_fields() -> None:
    table_names = set(PRIMARY_KEYS)
    for schema_name in table_names:
        source = _load(f"{schema_name}.v2.schema.json")
        field_names = [row[0] for row in source["fields"]]
        assert len(field_names) == len(set(field_names))
        assert "fitted_model_id" in field_names
        assert all(key in field_names for key in source["primary_key"])
        assert source["path"] == TABLE_PATHS[schema_name]


def test_table_closed_enums_and_scenario_factor_nullability_are_exact() -> None:
    origins = [
        "STOCHASTIC_DRAW",
        "OBSERVED_RETURN_ROW",
        "NORMALIZED_RESIDUAL_ROW",
        "OBSERVED_RETURN_BLOCK",
        "NORMALIZED_RESIDUAL_BLOCK",
    ]
    for name in ["scenario-pnl", "tail-scenario", "tail-scenario-position"]:
        assert _load(f"{name}.v2.schema.json")["closed_values"] == {
            "horizon": ["ONE_US_SESSION", "TEN_US_SESSIONS"],
            "scenario_origin_kind": origins,
        }
    factor = _load("scenario-factor-state.v2.schema.json")
    nullability = {row[0]: row[2] for row in factor["fields"]}
    assert {name for name, nullable in nullability.items() if nullable} == {
        "conditional_variance_before",
        "conditional_variance_after",
        "recursion_policy_id",
    }
    assert factor["closed_values"]["source_value_kind"] == [
        "OBSERVED_LOG_RETURN",
        "NORMALIZED_RESIDUAL",
    ]
    assert _load("conditional-volatility-fit.v2.schema.json")["closed_values"] == {
        "selected_specification": ["GJR_GARCH_1_1", "SYMMETRIC_GARCH_1_1"],
        "termination_code": ["ACCEPTED"],
    }
    assert _load("student-t-profile.v2.schema.json")["closed_values"]["point_kinds"] == [
        "FIXED_PROFILE_NODE",
        "OPTIMIZER_RESULT",
        "SELECTED_OPTIMUM",
        "LR_LOWER",
        "LR_UPPER",
    ]


def test_model_result_top_level_and_capability_envelope_are_exact() -> None:
    source = _load("model-result.v2.schema.json")
    expected_top_level = [
        "attempt_id",
        "calculation_id",
        "capabilities",
        "evaluation_method",
        "fitted_model_id",
        "horizon",
        "model_family",
        "model_id",
        "model_result_status",
        "observed_scenario_count",
        "registered_model_slug",
        "requested_scenario_count",
        "schema_name",
        "schema_version",
        "validation_only",
        "model_semantic_version",
        "horizon_sessions",
        "fit_algorithm_id",
        "evaluation_algorithm_id",
    ]
    assert source["required"] == expected_top_level
    assert list(source["properties"]) == expected_top_level
    capabilities = source["properties"]["capabilities"]
    expected_capabilities = [
        "analytical_formula",
        "conditional_volatility",
        "empirical_tail",
        "enumeration_evidence",
        "es_contributions",
        "monte_carlo_precision",
        "random_stream",
        "requested_scenario_count",
        "risk_summary",
        "scenario_factor_state",
        "scenario_pnl",
        "tail_cluster_evidence",
        "var_contributions",
    ]
    assert capabilities["required"] == expected_capabilities
    assert list(capabilities["properties"]) == expected_capabilities
    assert capabilities["additionalProperties"] is False


def test_fitted_model_top_level_and_closed_fitted_state_variants_are_exact() -> None:
    source = _load("fitted-model.v2.schema.json")
    expected_top_level = [
        "attempt_id",
        "calculation_id",
        "code_source_id",
        "configuration_schema_version",
        "diagnostics_schema_version",
        "finding_codes",
        "fit_algorithm_id",
        "fit_request_identity",
        "fit_status",
        "fitted_model_id",
        "fitted_model_identity_schema_version",
        "fitted_state",
        "fitted_state_kind",
        "model_configuration_id",
        "model_definition_id",
        "model_family",
        "model_id",
        "model_identity_schema_version",
        "model_semantic_version",
        "numerical_execution_profile_id",
        "registered_model_slug",
        "schema_name",
        "schema_version",
        "table_paths",
    ]
    assert source["required"] == expected_top_level
    assert list(source["properties"]) == expected_top_level
    assert source["additionalProperties"] is False
    assert source["properties"]["fitted_state_kind"]["enum"] == [
        "DELTA_NORMAL",
        "HISTORICAL_MULTI_HORIZON",
        "FILTERED_HISTORICAL",
        "STUDENT_T",
    ]
    for definition in _object_schemas(source):
        assert definition["additionalProperties"] is False
        assert definition["required"] == list(definition["properties"])


def test_d122_volatility_attempt_schema_is_closed_and_stage_explicit() -> None:
    definitions = _load("fitted-model.v2.schema.json")["$defs"]
    attempt = definitions["volatilityOptimizerAttempt"]
    properties = attempt["properties"]
    required = attempt["required"]

    assert attempt["additionalProperties"] is False
    assert required == list(properties)
    assert properties["initial_objective"] == {"type": ["number", "null"]}
    returned_fields = [
        "returned_kappa",
        "returned_omega",
        "returned_alpha",
        "returned_gamma",
        "returned_beta",
        "returned_objective",
    ]
    assert all(properties[name] == {"type": ["number", "null"]} for name in returned_fields)
    returned_objective_index = required.index("returned_objective")
    assert required[returned_objective_index + 1] == "returned_nonfinite_fields"

    evidence = properties["returned_nonfinite_fields"]
    assert evidence == {
        "type": "array",
        "items": {"$ref": "#/$defs/returnedNonfiniteField"},
        "uniqueItems": True,
    }
    field_enum = definitions["returnedNonfiniteField"]["enum"]
    assert field_enum == [
        "returned_alpha",
        "returned_beta",
        "returned_gamma",
        "returned_kappa",
        "returned_objective",
        "returned_omega",
    ]
    assert field_enum == sorted(set(field_enum))

    rules = attempt["allOf"]
    assert len(rules) == 14
    assert rules[0]["then"]["properties"] == {
        "ordered_objective_records": {"maxItems": 0},
        "invalid_trial_evaluation_index": {"const": 0},
        "solver_success": {"const": False},
        "solver_status_code": {"type": "null"},
        "returned_kappa": {"type": "null"},
        "returned_omega": {"type": "null"},
        "returned_alpha": {"type": "null"},
        "returned_gamma": {"type": "null"},
        "returned_beta": {"type": "null"},
        "returned_objective": {"type": "null"},
        "returned_nonfinite_fields": {"maxItems": 0},
        "termination_code": {"const": "INVALID_NUMERICAL_TRIAL"},
    }
    assert rules[1]["if"] == {"$ref": "#/$defs/returnedEvaluationPresent"}
    assert definitions["returnedEvaluationPresent"] == {
        "properties": {"solver_status_code": {"type": "integer"}}
    }
    assert rules[1]["else"]["properties"]["solver_success"] == {"const": False}
    assert rules[3]["else"] == {"properties": {"invalid_trial_evaluation_index": {"type": "null"}}}
    assert rules[4]["then"] == {"properties": {"returned_nonfinite_fields": {"minItems": 1}}}
    assert rules[5]["then"] == {
        "properties": {"termination_code": {"const": "OPTIMIZER_EXCEPTION"}}
    }
    assert rules[6]["then"] == {
        "properties": {"termination_code": {"const": "SOLVER_DID_NOT_CONVERGE"}}
    }
    assert rules[7]["then"] == {
        "properties": {"termination_code": {"const": "RETURNED_POINT_NONFINITE"}}
    }
    postcheck_fields = {
        "constraint_margin",
        "minimum_conditional_variance",
        "one_step_forecast_variance",
        "relative_objective_change",
        "objective_reconciliation_residual",
    }
    for rule in rules[8:13]:
        assert set(rule["then"]["properties"]) == postcheck_fields
    assert rules[8]["if"]["properties"]["termination_code"] == {
        "enum": [
            "INVALID_NUMERICAL_TRIAL",
            "OPTIMIZER_EXCEPTION",
            "SOLVER_DID_NOT_CONVERGE",
            "RETURNED_POINT_NONFINITE",
        ]
    }
    assert all(schema == {"type": "null"} for schema in rules[8]["then"]["properties"].values())
    assert rules[9]["if"]["properties"]["termination_code"] == {
        "const": "PARAMETER_CONSTRAINT_FAILED"
    }
    assert rules[10]["if"]["properties"]["termination_code"] == {
        "const": "CONDITIONAL_VARIANCE_POSTCHECK_FAILED"
    }
    assert rules[11]["if"]["properties"]["termination_code"] == {
        "const": "RELATIVE_OBJECTIVE_CHANGE_FAILED"
    }
    assert rules[12]["if"]["properties"]["termination_code"] == {
        "enum": ["OBJECTIVE_RECONCILIATION_FAILED", "ACCEPTED"]
    }
    assert rules[13] == {
        "if": {"properties": {"selected": {"const": True}}},
        "then": {"properties": {"termination_code": {"const": "ACCEPTED"}}},
    }
    factor_attempts = definitions["volatilityFactorFitState"]["properties"][
        "ordered_optimizer_attempts"
    ]
    assert factor_attempts["contains"] == {
        "properties": {"selected": {"const": True}},
        "required": ["selected"],
    }
    assert (factor_attempts["minContains"], factor_attempts["maxContains"]) == (1, 1)

    with pytest.raises(ValueError):
        json.loads('{"value": NaN}', parse_constant=_reject_non_json_number)
    with pytest.raises(ValueError):
        json.loads('{"value": Infinity}', parse_constant=_reject_non_json_number)
    assert "unknown_field" not in properties


def test_diagnostics_is_a_closed_self_contained_tagged_union() -> None:
    source = _load("diagnostics.v2.schema.json")
    expected_top_level = [
        "attempt_id",
        "calculation_id",
        "code_source_id",
        "diagnostics_kind",
        "evaluation_algorithm_id",
        "evaluation_method",
        "fit_algorithm_id",
        "fitted_model_id",
        "horizon",
        "horizon_sessions",
        "market_snapshot_id",
        "model_family",
        "model_id",
        "model_semantic_version",
        "numerical_execution_profile_id",
        "payload",
        "portfolio_snapshot_id",
        "registered_model_slug",
        "return_snapshot_id",
        "schema_name",
        "schema_version",
        "valuation_origin_id",
    ]
    assert source["required"] == expected_top_level
    assert list(source["properties"]) == expected_top_level
    assert source["additionalProperties"] is False
    assert source["properties"]["diagnostics_kind"]["enum"] == [
        "ANALYTICAL_DELTA_NORMAL_V1",
        "NORMAL_MONTE_CARLO_VALIDATION_V1",
        "EMPIRICAL_HISTORICAL_V1",
        "DETERMINISTIC_FILTERED_HISTORICAL_V1",
        "DIRECT_HISTORICAL_10D_CONTROL_V1",
        "ANALYTICAL_DELTA_T_V1",
    ]
    definitions = source["$defs"]
    for definition in _object_schemas(source):
        assert definition["additionalProperties"] is False
        assert definition["required"] == list(definition["properties"])
    one_session = definitions["filteredHistoricalOneSessionPayload"]["properties"]
    ten_session = definitions["filteredHistoricalTenSessionPayload"]["properties"]
    assert set(ten_session) - set(one_session) == {
        "ten_session_block_policy_id",
        "ten_session_recursion_policy_id",
    }
    assert definitions["directHistoricalTenSessionPayload"]["properties"][
        "observed_scenario_count"
    ] == {"const": 1241}
