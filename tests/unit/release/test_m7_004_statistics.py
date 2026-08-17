"""Focused M7-004 statistical-reference and worker evidence tests."""

from __future__ import annotations

import ast
import json
import math
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

import pytest

import equity_risk_engine.release.statistics as release_statistics
from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.models.contracts import (
    EvaluationMethod,
    FilteredHistoricalState,
    Horizon,
)
from equity_risk_engine.release import (
    REQUIRED_STATISTICAL_REFERENCE_CASES,
    REQUIRED_WORKER_COUNTS,
    STATISTICAL_EVIDENCE_CONTRACT_V1,
    ComparisonRule,
    DeterministicEnumerationEvidence,
    EnumerationInputKind,
    EvidenceStatus,
    NormalMCExecutionEvidence,
    ReferenceResultCompleteness,
    StatisticalEvidenceError,
    StatisticalEvidencePackage,
    StatisticalExecution,
    StatisticalReferenceCase,
    StatisticalReferenceEvidence,
    WorkerExecutionEvidence,
    required_algorithm_ids,
    required_comparison_rule,
)
from equity_risk_engine.risk.analytical import (
    AnalyticalCovarianceInput,
    AnalyticalMeasureType,
    calculate_analytical_delta_normal,
)
from equity_risk_engine.risk.covariance import (
    COVARIANCE_HEALTH_POLICY_ID,
    LEDOIT_WOLF_SCALED_IDENTITY_ID,
)
from equity_risk_engine.risk.precision import (
    PrecisionStatisticKind,
    PrecisionStatus,
    calculate_replicated_precision,
)
from equity_risk_engine.risk.student_t import calculate_analytical_delta_t
from equity_risk_engine.risk.tails import (
    WeightedLossScenario,
    weighted_expected_shortfall,
    weighted_var,
)
from equity_risk_engine.simulation.filtered_historical import (
    enumerate_fhs_one_session_scenarios,
)
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput
from tests.unit.simulation.test_m4_005_fhs_ten_session import (
    _evaluation_request as _fhs_ten_request,
)
from tests.unit.simulation.test_m4_005_fhs_ten_session import _fitted as _fhs_fitted
from tests.unit.simulation.test_m4_005_fhs_ten_session import _market as _fhs_ten_market
from tests.unit.simulation.test_m4_006_direct_historical import _direct_market

FIXTURE_PATH = (
    Path(__file__).resolve().parents[2] / "fixtures" / ("m3_007_normal_mc_convergence.v1.json")
)
MODEL_ID = "model-sha256-" + "2" * 64
FITTED_ID = "fitted-model-sha256-" + "3" * 64


def _sha(label: str) -> str:
    return canonical_sha256_id({"label": label})


def _exposure() -> AnalyticalExposureInput:
    return AnalyticalExposureInput(
        portfolio_snapshot_id=_sha("portfolio"),
        valuation_policy_id="SYNTHETIC_ANALYTICAL_VALUATION_V1",
        currency="USD",
        current_value=100.0,
        ordered_risk_factor_ids=("risk-0", "risk-1"),
        signed_dollar_exposures=(100.0, -50.0),
        ordered_group_ids=("CORE", "HEDGE"),
    )


def _covariance() -> AnalyticalCovarianceInput:
    return AnalyticalCovarianceInput(
        covariance=((0.04, 0.018), (0.018, 0.01)),
        estimator_id=LEDOIT_WOLF_SCALED_IDENTITY_ID,
        matrix_health_policy_id=COVARIANCE_HEALTH_POLICY_ID,
    )


@lru_cache(maxsize=1)
def _reference_outputs() -> dict[StatisticalReferenceCase, str]:
    fitted = _fhs_fitted()
    one_request = replace(
        _fhs_ten_request(fitted),
        evaluation_method=EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
        horizon=Horizon.ONE_US_SESSION,
        requested_var_confidences=(0.95, 0.975, 0.99),
        requested_es_confidences=(0.975, 0.99),
    )
    fhs_one = enumerate_fhs_one_session_scenarios(
        fitted_model=fitted,
        request=one_request,
    )
    fhs_ten = _fhs_ten_market()
    direct = _direct_market()
    normal = calculate_analytical_delta_normal(
        _exposure(),
        _covariance(),
        model_id=MODEL_ID,
        fitted_model_id=FITTED_ID,
    )
    student = calculate_analytical_delta_t(
        _exposure(),
        _covariance(),
        degrees_of_freedom=8.0,
        covariance_to_scale_factor=0.75,
        model_id=MODEL_ID,
        fitted_model_id=FITTED_ID,
    )
    weighted_rows = tuple(
        WeightedLossScenario(
            scenario_id=f"tail-{index:04d}",
            loss=float(index),
            weight=1.0 / 1241.0,
        )
        for index in range(1241)
    )
    weighted_payload = {
        "es": weighted_expected_shortfall(
            weighted_rows,
            confidence_level=0.975,
        ).canonical_payload(),
        "var": weighted_var(weighted_rows, confidence_level=0.99).canonical_payload(),
    }
    golden = cast(dict[str, object], json.loads(FIXTURE_PATH.read_text(encoding="utf-8")))
    precision = calculate_replicated_precision(
        statistic_kind=PrecisionStatisticKind.VAR,
        confidence_level=0.99,
        pooled_estimate=100.0,
        replication_estimates=(100.0,) * 20,
        replication_scenario_counts=(5_000,) * 20,
        gross_market_exposure=1_000.0,
    )
    return {
        StatisticalReferenceCase.FHS_1D_EXACT_ENUMERATION: canonical_sha256_id(
            fhs_one.canonical_payload()
        ),
        StatisticalReferenceCase.FHS_10D_EXACT_ENUMERATION: canonical_sha256_id(
            fhs_ten.canonical_payload()
        ),
        StatisticalReferenceCase.DIRECT_HS_10D_SAME_WINDOW: canonical_sha256_id(
            direct.canonical_payload()
        ),
        StatisticalReferenceCase.DELTA_NORMAL_ANALYTICAL_KNOWN_RESULT: canonical_sha256_id(
            normal.canonical_payload()
        ),
        StatisticalReferenceCase.DELTA_T_COVARIANCE_TAILS_EULER: canonical_sha256_id(
            student.canonical_payload()
        ),
        StatisticalReferenceCase.WEIGHTED_TAIL_BOUNDARY: canonical_sha256_id(weighted_payload),
        StatisticalReferenceCase.NORMAL_MC_ANALYTICAL_CONVERGENCE: canonical_sha256_id(golden),
        StatisticalReferenceCase.NORMAL_MC_REPLICATED_PRECISION: canonical_sha256_id(
            precision.canonical_payload()
        ),
    }


def _enumeration(case: StatisticalReferenceCase) -> DeterministicEnumerationEvidence | None:
    if case not in {
        StatisticalReferenceCase.FHS_1D_EXACT_ENUMERATION,
        StatisticalReferenceCase.FHS_10D_EXACT_ENUMERATION,
        StatisticalReferenceCase.DIRECT_HS_10D_SAME_WINDOW,
    }:
        return None
    fhs = _fhs_ten_market()
    direct = _direct_market()
    state = _fhs_fitted().fitted_state
    assert isinstance(state, FilteredHistoricalState)
    construction = state._construction_evidence
    assert construction is not None
    fhs_sessions = tuple(row.source_session for row in construction.normalized_residual_rows)
    direct_sessions = tuple(row.source_session for row in direct._observed_rows)
    assert fhs.return_snapshot_id == direct.return_snapshot_id
    assert fhs_sessions == direct_sessions
    one_session = case is StatisticalReferenceCase.FHS_1D_EXACT_ENUMERATION
    return DeterministicEnumerationEvidence(
        input_kind=(
            EnumerationInputKind.OBSERVED_RETURN_ROWS
            if case is StatisticalReferenceCase.DIRECT_HS_10D_SAME_WINDOW
            else EnumerationInputKind.NORMALIZED_RESIDUAL_ROWS
        ),
        source_window_id=fhs.return_snapshot_id,
        ordered_session_digest=canonical_sha256_id(fhs_sessions),
        source_observation_count=1250,
        block_length=1 if one_session else 10,
        enumerated_count=1250 if one_session else 1241,
        chronological=True,
        overlapping=not one_session,
        non_circular=True,
        complete_rows=True,
        equal_weight=True,
    )


def _normal_mc(case: StatisticalReferenceCase) -> NormalMCExecutionEvidence | None:
    if case not in {
        StatisticalReferenceCase.NORMAL_MC_ANALYTICAL_CONVERGENCE,
        StatisticalReferenceCase.NORMAL_MC_REPLICATED_PRECISION,
    }:
        return None
    golden = cast(dict[str, Any], json.loads(FIXTURE_PATH.read_text(encoding="utf-8")))
    return NormalMCExecutionEvidence(
        root_seed=golden["root_seed"],
        semantic_stream_schema_id="SEMANTIC_SEEDSEQUENCE_STREAMS_V1",
        semantic_stream_digest=_sha("semantic-stream-map"),
        scenario_counts=(100_000, 250_000, 1_000_000)
        if case is StatisticalReferenceCase.NORMAL_MC_ANALYTICAL_CONVERGENCE
        else (100_000,),
        replication_count=20,
        precision_evidence_digest=_sha("normal-mc-precision"),
        analytical_reference_digest=canonical_sha256_id(golden["analytical"]),
    )


def _reference(
    case: StatisticalReferenceCase,
    **changes: object,
) -> StatisticalReferenceEvidence:
    result = _reference_outputs()[case]
    rule = required_comparison_rule(case)
    independent = (
        result
        if rule is ComparisonRule.EXACT_CANONICAL_OUTPUT
        else _sha(f"independent-{case.value}")
    )
    values: dict[str, object] = {
        "case": case,
        "algorithm_ids": required_algorithm_ids(case),
        "attempt_id": f"attempt-{case.value.casefold().replace('_', '-')}",
        "evidence_reference": f"statistical-evidence/{case.value.casefold()}.json",
        "fixture_id": "m7-statistical-reference-fixture-v1",
        "fixture_digest": _sha("fixture"),
        "code_source_id": "release-source-v1",
        "code_source_digest": _sha("code"),
        "dependency_lock_id": "uv-lock-v1",
        "dependency_lock_digest": _sha("lock"),
        "numerical_profile_id": "numpy-scipy-binary64-qualified-v1",
        "numerical_profile_digest": _sha("profile"),
        "command_id": "m7-004-reference-command-v1",
        "command_digest": _sha("command"),
        "comparison_rule": rule,
        "tolerance_id": f"tolerance-{rule.value.casefold().replace('_', '-')}",
        "tolerance_digest": _sha(f"tolerance-{rule.value}"),
        "independent_reference_digest": independent,
        "observed_result_digest": result,
        "comparison_result_digest": canonical_sha256_id(
            {"independent": independent, "observed": result, "rule": rule.value}
        ),
        "logical_output_digest": result,
        "status": EvidenceStatus.PASSED,
        "execution": StatisticalExecution.EXECUTED,
        "duration_seconds": 1.25,
        "retained": True,
        "sealed": True,
        "result_completeness": ReferenceResultCompleteness.FULL,
        "limitation_ids": (),
        "enumeration": _enumeration(case),
        "normal_mc": _normal_mc(case),
    }
    values.update(changes)
    return StatisticalReferenceEvidence(**values)


def _worker(worker_count: int, **changes: object) -> WorkerExecutionEvidence:
    logical = canonical_sha256_id(
        [
            _reference_outputs()[case]
            for case in sorted(REQUIRED_STATISTICAL_REFERENCE_CASES, key=lambda item: item.value)
        ]
    )
    values: dict[str, object] = {
        "worker_count": worker_count,
        "physical_execution_id": f"m7-worker-execution-{worker_count}",
        "physical_execution_digest": _sha(f"physical-worker-{worker_count}"),
        "attempt_id": f"worker-attempt-{worker_count}",
        "evidence_reference": f"statistical-evidence/workers/{worker_count}.json",
        "fixture_id": "m4-all-model-reference-v1",
        "fixture_digest": _sha("worker-fixture"),
        "code_source_id": "release-source-v1",
        "code_source_digest": _sha("worker-code"),
        "dependency_lock_id": "uv-lock-v1",
        "dependency_lock_digest": _sha("worker-lock"),
        "numerical_profile_id": "numpy-scipy-binary64-qualified-v1",
        "numerical_profile_digest": _sha("worker-profile"),
        "command_id": "m4-all-model-worker-reference-v1",
        "command_digest": _sha("worker-command-semantics"),
        "tolerance_id": "bitwise-logical-output-identity-v1",
        "tolerance_digest": _sha("worker-exact-tolerance"),
        "sealed_result_digest": _sha(f"sealed-worker-{worker_count}"),
        "logical_output_digest": logical,
        "status": EvidenceStatus.PASSED,
        "execution": StatisticalExecution.EXECUTED,
        "duration_seconds": float(worker_count),
        "retained": True,
        "sealed": True,
        "result_completeness": ReferenceResultCompleteness.FULL,
        "limitation_ids": (),
    }
    values.update(changes)
    return WorkerExecutionEvidence(**values)


def _package(
    *,
    references: tuple[StatisticalReferenceEvidence, ...] | None = None,
    workers: tuple[WorkerExecutionEvidence, ...] | None = None,
) -> StatisticalEvidencePackage:
    return StatisticalEvidencePackage(
        references=references
        or tuple(_reference(case) for case in REQUIRED_STATISTICAL_REFERENCE_CASES),
        worker_executions=workers or tuple(_worker(count) for count in REQUIRED_WORKER_COUNTS),
    )


def _rebind_package_payload(payload: dict[str, Any]) -> bytes:
    payload["statistical_evidence_id"] = canonical_sha256_id(
        {key: value for key, value in payload.items() if key != "statistical_evidence_id"}
    )
    return canonical_json_bytes(payload)


def test_existing_financial_references_supply_exact_values_without_release_recalculation() -> None:
    outputs = _reference_outputs()
    fhs_one = _enumeration(StatisticalReferenceCase.FHS_1D_EXACT_ENUMERATION)
    fhs_ten = _enumeration(StatisticalReferenceCase.FHS_10D_EXACT_ENUMERATION)
    direct = _enumeration(StatisticalReferenceCase.DIRECT_HS_10D_SAME_WINDOW)
    assert set(outputs) == set(REQUIRED_STATISTICAL_REFERENCE_CASES)
    assert fhs_one is not None and fhs_one.enumerated_count == 1250
    assert fhs_ten is not None and fhs_ten.enumerated_count == 1241
    assert direct is not None and direct.enumerated_count == 1241
    assert fhs_ten.source_window_id == direct.source_window_id
    assert fhs_ten.ordered_session_digest == direct.ordered_session_digest

    rows = tuple(
        WeightedLossScenario(
            scenario_id=f"tail-{index:04d}",
            loss=float(index),
            weight=1.0 / 1241.0,
        )
        for index in range(1241)
    )
    var = weighted_var(rows, confidence_level=0.99)
    es = weighted_expected_shortfall(rows, confidence_level=0.975)
    assert var.boundary.loss == 1228.0  # 13th-worst of 1,241.
    assert len(es.tail_allocations) == 32
    assert all(item.consumed_fraction == 1.0 for item in es.tail_allocations[:31])
    assert es.tail_allocations[-1].consumed_fraction == pytest.approx(0.025, abs=2e-12)

    normal = calculate_analytical_delta_normal(
        _exposure(), _covariance(), model_id=MODEL_ID, fitted_model_id=FITTED_ID
    )
    student = calculate_analytical_delta_t(
        _exposure(),
        _covariance(),
        degrees_of_freedom=8.0,
        covariance_to_scale_factor=0.75,
        model_id=MODEL_ID,
        fitted_model_id=FITTED_ID,
    )
    assert normal.portfolio_variance.raw_variance == pytest.approx(245.0)
    assert student.covariance_to_scale_factor == 0.75
    for measure in student.measures:
        assert math.fsum(row.contribution for row in measure.position_contributions) == (
            pytest.approx(measure.raw_value, abs=measure.reconciliation_tolerance)
        )
    assert any(
        row.measure_type is AnalyticalMeasureType.ES and row.confidence == 0.99
        for row in student.measures
    )


def test_normal_mc_golden_retains_seed_stream_replications_precision_and_analytical_reference() -> (
    None
):
    golden = cast(dict[str, Any], json.loads(FIXTURE_PATH.read_text(encoding="utf-8")))
    assert golden["algorithm_id"] == "NORMAL_MC_ANALYTICAL_CONVERGENCE_V1"
    assert golden["root_seed"] == 210306068529402873163293318623156956419
    assert [cell["scenario_count"] for cell in golden["cells"]] == [
        100_000,
        250_000,
        1_000_000,
    ]
    assert all(
        len(cell["replication_scenario_counts"]) == 20
        and all(
            statistic["precision_status"] == PrecisionStatus.PRECISION_PASS.value
            for statistic in cell["statistics"]
        )
        for cell in golden["cells"]
    )
    assert golden["analytical"]["evaluation_algorithm_id"] == "ANALYTICAL_DELTA_NORMAL_V1"
    precision = calculate_replicated_precision(
        statistic_kind=PrecisionStatisticKind.VAR,
        confidence_level=0.99,
        pooled_estimate=100.0,
        replication_estimates=(100.0,) * 20,
        replication_scenario_counts=(5_000,) * 20,
        gross_market_exposure=1_000.0,
    )
    assert precision.replication_count == 20
    assert precision.precision_status is PrecisionStatus.PRECISION_PASS


def test_complete_package_is_canonical_closed_and_fhs_has_no_stochastic_concepts() -> None:
    package = _package()
    replay = _package(
        references=tuple(reversed(package.references)),
        workers=tuple(reversed(package.worker_executions)),
    )
    assert package.require_complete() is package
    assert replay.canonical_bytes() == package.canonical_bytes()
    payload = json.loads(package.canonical_bytes())
    assert payload == package.canonical_payload()
    assert payload["contract_id"] == STATISTICAL_EVIDENCE_CONTRACT_V1
    assert [row["case"] for row in payload["references"]] == sorted(
        case.value for case in REQUIRED_STATISTICAL_REFERENCE_CASES
    )
    assert [row["worker_count"] for row in payload["worker_executions"]] == [1, 2, 4]
    assert len({row["physical_execution_digest"] for row in payload["worker_executions"]}) == 3
    assert len({row["logical_output_digest"] for row in payload["worker_executions"]}) == 1
    for row in payload["references"]:
        assert row["status"] == "PASSED"
        assert row["execution"] == "EXECUTED"
        assert row["retained"] is row["sealed"] is True
        assert row["result_completeness"] == "FULL"
        if row["case"].startswith("FHS_"):
            rendered = json.dumps(row, sort_keys=True).casefold()
            assert all(token not in rendered for token in ("seed", "rng", "random", "resampl"))


def test_strict_parser_round_trips_the_exact_complete_canonical_package() -> None:
    package = _package()
    content = package.canonical_bytes()
    parsed = release_statistics.parse_statistical_evidence_package(content)

    assert parsed == package
    assert parsed.require_complete() is parsed
    assert parsed.canonical_payload() == package.canonical_payload()
    assert parsed.canonical_bytes() == content


@pytest.mark.parametrize(
    "content",
    (
        b'{"contract_id":"one","contract_id":"two"}',
        b'{"value":NaN}',
        b'{"value":Infinity}',
        b'{"value":-Infinity}',
        b'{"value":1e999}',
        b"\xff",
        cast(bytes, bytearray(b"{}")),
    ),
)
def test_strict_parser_rejects_duplicate_nonfinite_invalid_utf8_and_nonbytes(
    content: bytes,
) -> None:
    with pytest.raises(StatisticalEvidenceError, match="STATISTICAL_PACKAGE_JSON_INVALID"):
        release_statistics.parse_statistical_evidence_package(content)


def test_strict_parser_rejects_noncanonical_bytes_and_inventory_order() -> None:
    package = _package()
    content = package.canonical_bytes()
    with pytest.raises(StatisticalEvidenceError, match="STATISTICAL_PACKAGE_NOT_CANONICAL"):
        release_statistics.parse_statistical_evidence_package(content + b"\n")

    payload = cast(dict[str, Any], json.loads(content))
    payload["references"] = list(reversed(payload["references"]))
    with pytest.raises(
        StatisticalEvidenceError,
        match="STATISTICAL_PACKAGE_IDENTITY_MISMATCH",
    ):
        release_statistics.parse_statistical_evidence_package(_rebind_package_payload(payload))


def test_strict_parser_rejects_unknown_missing_contract_enum_and_state_fields() -> None:
    content = _package().canonical_bytes()

    unknown = cast(dict[str, Any], json.loads(content))
    unknown["unknown"] = True
    missing = cast(dict[str, Any], json.loads(content))
    missing.pop("worker_executions")
    nested_unknown = cast(dict[str, Any], json.loads(content))
    nested_unknown["worker_executions"][0]["unknown"] = True
    nested_missing = cast(dict[str, Any], json.loads(content))
    nested_missing["references"][0].pop("attempt_id")
    for payload in (unknown, missing, nested_unknown, nested_missing):
        with pytest.raises(
            StatisticalEvidenceError,
            match="STATISTICAL_PACKAGE_SCHEMA_INVALID",
        ):
            release_statistics.parse_statistical_evidence_package(_rebind_package_payload(payload))

    contract = cast(dict[str, Any], json.loads(content))
    contract["contract_id"] = "STATISTICAL_EVIDENCE_CONTRACT_V2"
    with pytest.raises(
        StatisticalEvidenceError,
        match="STATISTICAL_PACKAGE_CONTRACT_INVALID",
    ):
        release_statistics.parse_statistical_evidence_package(_rebind_package_payload(contract))

    unknown_enum = cast(dict[str, Any], json.loads(content))
    unknown_enum["references"][0]["status"] = "UNKNOWN"
    with pytest.raises(
        StatisticalEvidenceError,
        match="STATISTICAL_PACKAGE_SCHEMA_INVALID",
    ):
        release_statistics.parse_statistical_evidence_package(_rebind_package_payload(unknown_enum))

    failed_state = cast(dict[str, Any], json.loads(content))
    failed_state["references"][0]["status"] = EvidenceStatus.FAILED.value
    with pytest.raises(
        StatisticalEvidenceError,
        match="STATISTICAL_EVIDENCE_NOT_PASSED",
    ):
        release_statistics.parse_statistical_evidence_package(_rebind_package_payload(failed_state))


def test_strict_parser_rejects_duplicate_and_incomplete_inventories() -> None:
    content = _package().canonical_bytes()
    duplicate_reference = cast(dict[str, Any], json.loads(content))
    duplicate_reference["references"][-1] = duplicate_reference["references"][0]
    incomplete_reference = cast(dict[str, Any], json.loads(content))
    incomplete_reference["references"].pop()
    duplicate_worker = cast(dict[str, Any], json.loads(content))
    duplicate_worker["worker_executions"][-1] = duplicate_worker["worker_executions"][0]
    incomplete_worker = cast(dict[str, Any], json.loads(content))
    incomplete_worker["worker_executions"].pop()

    for payload, code in (
        (duplicate_reference, "STATISTICAL_REFERENCE_DUPLICATE"),
        (incomplete_reference, "STATISTICAL_REFERENCE_INCOMPLETE"),
        (duplicate_worker, "WORKER_EVIDENCE_DUPLICATE"),
        (incomplete_worker, "WORKER_EVIDENCE_INCOMPLETE"),
    ):
        with pytest.raises(StatisticalEvidenceError, match=code):
            release_statistics.parse_statistical_evidence_package(_rebind_package_payload(payload))


def test_strict_parser_rejects_nested_identity_digest_and_content_tampering() -> None:
    content = _package().canonical_bytes()
    enumeration_id = cast(dict[str, Any], json.loads(content))
    enumeration_id_row = next(row for row in enumeration_id["references"] if "enumeration" in row)
    enumeration_id_row["enumeration"]["enumeration_id"] = "sha256-" + "0" * 64
    enumeration_digest = cast(dict[str, Any], json.loads(content))
    enumeration_digest_row = next(
        row for row in enumeration_digest["references"] if "enumeration" in row
    )
    enumeration_digest_row["enumeration"]["ordered_session_digest"] = "sha256-" + "1" * 64
    reference_digest = cast(dict[str, Any], json.loads(content))
    reference_digest["references"][0]["fixture_digest"] = "sha256-" + "2" * 64
    worker_id = cast(dict[str, Any], json.loads(content))
    worker_id["worker_executions"][0]["worker_evidence_id"] = "sha256-" + "3" * 64
    altered_content = cast(dict[str, Any], json.loads(content))
    altered_content["worker_executions"][0]["duration_seconds"] = 7.0

    for payload in (
        enumeration_id,
        enumeration_digest,
        reference_digest,
        worker_id,
        altered_content,
    ):
        with pytest.raises(
            StatisticalEvidenceError,
            match="STATISTICAL_PACKAGE_IDENTITY_MISMATCH",
        ):
            release_statistics.parse_statistical_evidence_package(_rebind_package_payload(payload))


def test_release_composer_has_no_financial_or_heavy_reference_dependency() -> None:
    source_path = Path(release_statistics.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    imported_modules = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    }
    assert not any(
        module.startswith(
            (
                "equity_risk_engine.models",
                "equity_risk_engine.risk",
                "equity_risk_engine.simulation",
                "equity_risk_engine.testing",
                "equity_risk_engine.valuation",
            )
        )
        for module in imported_modules
    )


@pytest.mark.parametrize(
    ("changes", "code"),
    (
        ({"status": EvidenceStatus.FAILED}, "STATISTICAL_EVIDENCE_NOT_PASSED"),
        (
            {"execution": StatisticalExecution.CONFIGURATION_ONLY},
            "STATISTICAL_EVIDENCE_NOT_EXECUTED",
        ),
        ({"retained": False}, "STATISTICAL_EVIDENCE_NOT_RETAINED"),
        ({"sealed": False}, "STATISTICAL_RESULT_NOT_SEALED"),
        (
            {"result_completeness": ReferenceResultCompleteness.PARTIAL},
            "STATISTICAL_RESULT_NOT_FULL",
        ),
        ({"duration_seconds": float("nan")}, "STATISTICAL_DURATION_INVALID"),
        ({"duration_seconds": float("inf")}, "STATISTICAL_DURATION_INVALID"),
        ({"duration_seconds": 10**400}, "STATISTICAL_DURATION_INVALID"),
    ),
)
def test_reference_rejects_nonexecution_incomplete_and_nonfinite_duration(
    changes: dict[str, object], code: str
) -> None:
    with pytest.raises(StatisticalEvidenceError, match=code):
        _reference(StatisticalReferenceCase.DELTA_NORMAL_ANALYTICAL_KNOWN_RESULT, **changes)


def test_closed_case_scope_and_exact_reference_drift_fail_before_composition() -> None:
    with pytest.raises(StatisticalEvidenceError, match="STATISTICAL_CASE_UNKNOWN"):
        required_algorithm_ids(cast(Any, "UNKNOWN_CASE"))
    with pytest.raises(StatisticalEvidenceError, match="STATISTICAL_SCOPE_MISMATCH"):
        _reference(
            StatisticalReferenceCase.FHS_10D_EXACT_ENUMERATION,
            algorithm_ids=required_algorithm_ids(
                StatisticalReferenceCase.DIRECT_HS_10D_SAME_WINDOW
            ),
        )
    with pytest.raises(StatisticalEvidenceError, match="STATISTICAL_REFERENCE_DRIFT"):
        _reference(
            StatisticalReferenceCase.WEIGHTED_TAIL_BOUNDARY,
            observed_result_digest=_sha("drifted-result"),
        )
    with pytest.raises(StatisticalEvidenceError, match="NORMAL_MC_EVIDENCE_MISSING"):
        _reference(StatisticalReferenceCase.NORMAL_MC_REPLICATED_PRECISION, normal_mc=None)


def test_inventory_rejects_missing_duplicate_window_swap_and_worker_count_errors() -> None:
    package = _package()
    with pytest.raises(StatisticalEvidenceError, match="STATISTICAL_REFERENCE_INCOMPLETE"):
        StatisticalEvidencePackage(
            references=package.references[:-1],
            worker_executions=package.worker_executions,
        )
    with pytest.raises(StatisticalEvidenceError, match="STATISTICAL_REFERENCE_DUPLICATE"):
        StatisticalEvidencePackage(
            references=(*package.references[:-1], package.references[0]),
            worker_executions=package.worker_executions,
        )
    direct_case = StatisticalReferenceCase.DIRECT_HS_10D_SAME_WINDOW
    changed_enumeration = _enumeration(direct_case)
    assert changed_enumeration is not None
    changed_enumeration = DeterministicEnumerationEvidence(
        input_kind=changed_enumeration.input_kind,
        source_window_id="different-window-v1",
        ordered_session_digest=changed_enumeration.ordered_session_digest,
        source_observation_count=1250,
        block_length=10,
        enumerated_count=1241,
        chronological=True,
        overlapping=True,
        non_circular=True,
        complete_rows=True,
        equal_weight=True,
    )
    swapped = tuple(
        _reference(direct_case, enumeration=changed_enumeration)
        if item.case is direct_case
        else item
        for item in package.references
    )
    with pytest.raises(StatisticalEvidenceError, match="TEN_SESSION_WINDOW_MISMATCH"):
        StatisticalEvidencePackage(references=swapped, worker_executions=package.worker_executions)
    with pytest.raises(StatisticalEvidenceError, match="WORKER_EVIDENCE_INCOMPLETE"):
        StatisticalEvidencePackage(
            references=package.references,
            worker_executions=package.worker_executions[:-1],
        )
    with pytest.raises(StatisticalEvidenceError, match="WORKER_EVIDENCE_DUPLICATE"):
        StatisticalEvidencePackage(
            references=package.references,
            worker_executions=(*package.worker_executions[:-1], package.worker_executions[0]),
        )
    with pytest.raises(StatisticalEvidenceError, match="WORKER_COUNT_INVALID"):
        _worker(8)


def test_workers_require_same_semantics_output_and_distinct_physical_execution() -> None:
    references = tuple(_reference(case) for case in REQUIRED_STATISTICAL_REFERENCE_CASES)
    with pytest.raises(StatisticalEvidenceError, match="WORKER_SEMANTICS_MISMATCH"):
        StatisticalEvidencePackage(
            references=references,
            worker_executions=(_worker(1), _worker(2, command_digest=_sha("drift")), _worker(4)),
        )
    with pytest.raises(StatisticalEvidenceError, match="WORKER_LOGICAL_OUTPUT_MISMATCH"):
        StatisticalEvidencePackage(
            references=references,
            worker_executions=(
                _worker(1),
                _worker(2, logical_output_digest=_sha("different-output")),
                _worker(4),
            ),
        )
    with pytest.raises(
        StatisticalEvidenceError,
        match="WORKER_PHYSICAL_EVIDENCE_NOT_DISTINCT",
    ):
        StatisticalEvidencePackage(
            references=references,
            worker_executions=(
                _worker(1),
                _worker(2, physical_execution_digest=_sha("physical-worker-1")),
                _worker(4),
            ),
        )
    with pytest.raises(StatisticalEvidenceError, match="STATISTICAL_DURATION_INVALID"):
        _worker(1, duration_seconds=float("nan"))


def test_nested_reference_worker_and_package_tampering_is_detected() -> None:
    package = _package()
    delta = next(
        item
        for item in package.references
        if item.case is StatisticalReferenceCase.DELTA_NORMAL_ANALYTICAL_KNOWN_RESULT
    )
    object.__setattr__(delta, "independent_reference_digest", _sha("reference-drift"))
    with pytest.raises(StatisticalEvidenceError, match="STATISTICAL_EVIDENCE_TAMPERED"):
        package.validate()

    package = _package()
    object.__setattr__(package.worker_executions[0], "logical_output_digest", _sha("tamper"))
    with pytest.raises(StatisticalEvidenceError, match="WORKER_EVIDENCE_TAMPERED"):
        package.validate()

    package = _package()
    object.__setattr__(package, "statistical_evidence_id", _sha("package-tamper"))
    with pytest.raises(StatisticalEvidenceError, match="STATISTICAL_PACKAGE_TAMPERED"):
        package.validate()
