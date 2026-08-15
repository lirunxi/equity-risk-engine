"""Focused D141 tests for the offline Main-Agent governance boundary."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tomllib
import zipfile
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import cache
from hashlib import sha256
from pathlib import Path
from typing import Any, cast

import pytest

from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.vocabulary import AttemptStatus
from equity_risk_engine.persistence.backtest_artifacts import (
    build_backtest_promotion_assessment_sealed_package,
    exact_sealed_package_reference,
    validate_backtest_evidence_package,
)
from equity_risk_engine.persistence.contracts import ArtifactFile, SealedPackage
from governance_tools.main_agent_model_decision import (
    D065_GATE_CODES,
    GovernanceRecordError,
    ModelGovernanceRecord,
    create_model_governance_record,
    validate_model_governance_record,
    validate_model_governance_record_bytes,
)
from tests.unit.presentation.m6_008_sealed_graph_fixture import build_real_joined_graph

REPOSITORY = Path(__file__).resolve().parents[3]


def _sha(digit: str) -> str:
    return "sha256-" + digit * 64


def _model(digit: str) -> str:
    return "model-sha256-" + digit * 64


def _uuid(digit: str) -> str:
    return f"{digit * 8}-{digit * 4}-4{digit * 3}-8{digit * 3}-{digit * 12}"


def _exact_reference(reference_type: str, digit: str) -> dict[str, object]:
    return {
        "reference_type": reference_type,
        "reference_id": f"{reference_type.lower()}-{digit}",
        "content_digest": _sha(digit),
        "locator": f"evidence/{reference_type.lower()}-{digit}.json",
    }


def _gate_outcomes() -> list[dict[str, object]]:
    return [
        {
            "gate_id": code,
            "status": "SATISFIED",
            "evidence_reference_ids": [_sha("e")],
            "reason_codes": [],
        }
        for code in D065_GATE_CODES
    ]


_CONTROL_CODES = (
    "CLEAN_ACCEPTED_SOURCE",
    "NO_UNRESOLVED_CORE_FAILURE",
    "NO_INELIGIBLE_FALLBACK_OR_STALE_FIT",
    "REQUIRED_OUTPUTS_AND_CONTRIBUTIONS",
    "NUMERICAL_UNCERTAINTY_AND_CONVERGENCE",
    "NO_PREVENTABLE_REQUIRED_TEST_GAP",
    "INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL",
    "MATERIAL_STATISTICAL_CONCERN",
)
_CONTROL_ISSUERS = (
    "SOURCE_BASELINE",
    "SEALED_EVIDENCE_EVALUATOR",
    "SEALED_EVIDENCE_EVALUATOR",
    "SEALED_EVIDENCE_EVALUATOR",
    "NUMERICAL_VALIDATOR",
    "TEST_QUALIFICATION_AUDITOR",
    "INDEPENDENT_AUDITOR",
    "SEALED_EVIDENCE_EVALUATOR",
)


def _attestations(
    *,
    horizon: int,
    model_id: str,
    configuration_id: str,
    fitted_identity: str,
    semantic_version: str,
    method: str,
    evidence_digest: str,
) -> list[dict[str, object]]:
    result: list[dict[str, object]] = []
    for kind, issuer in zip(_CONTROL_CODES, _CONTROL_ISSUERS, strict=True):
        preimage: dict[str, object] = {
            "control_kind": kind,
            "evaluation_instant": "2026-08-14T22:00:01.000000Z",
            "evaluation_method": method,
            "evidence_or_attestation_id": (
                _sha("8")
                if kind == "CLEAN_ACCEPTED_SOURCE"
                else _sha("a")
                if kind == "INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL"
                else evidence_digest
            ),
            "fitted_configuration_identity": fitted_identity,
            "horizon_sessions": horizon,
            "issuer": issuer,
            "model_configuration_id": configuration_id,
            "model_id": model_id,
            "model_semantic_version": semantic_version,
            "outcome": "SATISFIED",
            "reason_codes": [],
        }
        result.append(
            {
                "canonical_digest": "sha256-"
                + sha256(
                    json.dumps(preimage, separators=(",", ":"), sort_keys=True).encode()
                ).hexdigest(),
                **preimage,
            }
        )
    return result


def _gate_table() -> list[dict[str, object]]:
    rows = [
        (1, _model("1"), "1.0.0", "ANALYTICAL", "ELIGIBLE_FOR_OWNER_REVIEW"),
        (
            1,
            _model("2"),
            "2.0.0",
            "DETERMINISTIC_FILTERED_HISTORICAL_1D",
            "ELIGIBLE_FOR_OWNER_REVIEW",
        ),
        (1, _model("3"), "2.0.0", "EMPIRICAL_HISTORICAL", "ELIGIBLE_FOR_OWNER_REVIEW"),
        (1, _model("4"), "2.0.0", "ANALYTICAL_DELTA_T", "ELIGIBLE_FOR_OWNER_REVIEW"),
        (
            10,
            _model("2"),
            "2.0.0",
            "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
            "INELIGIBLE_EVIDENCE_MODE",
        ),
        (
            10,
            _model("3"),
            "2.0.0",
            "DIRECT_HISTORICAL_10D_CONTROL",
            "INELIGIBLE_EVIDENCE_MODE",
        ),
    ]
    result: list[dict[str, object]] = []
    evidence_digest = exact_sealed_package_reference(_evidence_package()).package_logical_digest
    for horizon, model_id, version, method, state in rows:
        digit = model_id[-1]
        configuration_id = f"config-sha256-{digit * 64}"
        fitted_identity = _sha(digit)
        attestations = _attestations(
            horizon=horizon,
            model_id=model_id,
            configuration_id=configuration_id,
            fitted_identity=fitted_identity,
            semantic_version=version,
            method=method,
            evidence_digest=evidence_digest,
        )
        gates = _gate_outcomes()
        for control_index, gate_index in enumerate((0, 5, 6, 7, 8, 9, 10)):
            gates[gate_index]["evidence_reference_ids"] = [
                attestations[control_index]["canonical_digest"]
            ]
        blocking_reason_codes: list[str] = []
        if horizon == 10:
            gates[2].update(
                status="UNSATISFIED",
                reason_codes=["PROMOTION_EVIDENCE_MODE_INELIGIBLE"],
            )
            gates[4].update(
                status="NOT_APPLICABLE",
                reason_codes=["PROMOTION_TEN_SESSION_HORIZON_INELIGIBLE"],
            )
            blocking_reason_codes = [
                "PROMOTION_EVIDENCE_MODE_INELIGIBLE",
                "PROMOTION_TEN_SESSION_HORIZON_INELIGIBLE",
            ]
        result.append(
            {
                "horizon_sessions": horizon,
                "model_id": model_id,
                "model_configuration_id": configuration_id,
                "fitted_configuration_identity": fitted_identity,
                "model_semantic_version": version,
                "evaluation_method": method,
                "candidate_state": state,
                "control_attestations": attestations,
                "gate_results": gates,
                "blocking_reason_codes": blocking_reason_codes,
                "material_concern_codes": [],
                "complete_common_observation_count": 1000,
                "longest_consecutive_common_observation_count": 1000,
                "full_common_schedule": True,
                "runtime_promotion_permitted": False,
            }
        )
    return result


def _governed_model(*, digit: str, method: str, disposition: str) -> dict[str, object]:
    return {
        "horizon_sessions": 1,
        "model_id": _model(digit),
        "model_configuration_id": f"config-sha256-{digit * 64}",
        "fitted_configuration_identity": _sha(digit),
        "model_semantic_version": "1.0.0" if digit == "1" else "2.0.0",
        "evaluation_method": method,
        "governance_disposition": disposition,
    }


@cache
def _evidence_package() -> SealedPackage:
    return build_real_joined_graph()[0]


def _assessment_package(table: list[dict[str, object]]) -> SealedPackage:
    evidence_reference = exact_sealed_package_reference(_evidence_package()).canonical_payload()
    evidence_document = validate_backtest_evidence_package(_evidence_package()).document(
        "backtest-evidence"
    )
    parameters = {
        "assessment_policy_id": "D144_POST_EVIDENCE_PROMOTION_ASSESSMENT_V1",
        "evidence_reference": evidence_reference,
        "holdout_lifecycle_id": _sha("7"),
        "holdout_state": "SPENT",
        "independent_audit_id": "independent_audit-a",
        "protocol_calculation_id": evidence_document["protocol_calculation_id"],
        "source_baseline_attestation_id": _sha("8"),
        "assessments": table,
    }
    calculation = CalculationIdentity(
        run_type=RunType.BACKTEST_PROMOTION_ASSESSMENT,
        as_of_timestamp=datetime(2026, 8, 14, 22, 0, 2, tzinfo=UTC),
        calculation_parameters=parameters,
        code_source_id="governance-test",
        configuration_id="governance-test",
    )
    attempt = AttemptRecord.create(
        calculation.calculation_id,
        "718f9684-fbb5-4da1-9c48-2efb231209ff",
        calculation.as_of_timestamp,
    )
    attempt = attempt.transition(
        AttemptStatus.RUNNING, calculation.as_of_timestamp + timedelta(microseconds=1)
    ).transition(
        AttemptStatus.COMPLETED,
        calculation.as_of_timestamp + timedelta(microseconds=2),
    )
    document = {
        **parameters,
        "assessed_at": "2026-08-14T22:00:02.000000Z",
        "assessment_attempt_id": attempt.attempt_id,
        "assessment_calculation_id": calculation.calculation_id,
        "schema_name": "promotion-assessment",
        "schema_version": "2.0",
    }
    return build_backtest_promotion_assessment_sealed_package(
        calculation,
        attempt,
        FinancialResultEnvelope(attempt, {"assessment_available": True}),
        document,
    )


def _arguments(
    *, select_primary: bool = True, table: list[dict[str, object]] | None = None
) -> dict[str, Any]:
    gate_table = _gate_table() if table is None else table
    return {
        "recorded_at": "2026-08-14T18:00:00Z",
        "evidence_package": _evidence_package(),
        "assessment_package": _assessment_package(gate_table),
        "independent_audit_reference": _exact_reference("INDEPENDENT_AUDIT", "a"),
        "challenger_comparison_reference": _exact_reference("CHALLENGER_COMPARISON", "b"),
        "holdout_reference": {
            "protocol_calculation_id": _sha("c"),
            "protocol_attempt_id": _uuid("d"),
            "protocol_lock_digest": _sha("e"),
            "holdout_event_log_digest": _sha("f"),
            "holdout_state": "SPENT",
            "opened_at": "2026-08-14T17:30:00Z",
            "spent_at": "2026-08-14T17:30:00Z",
        },
        "complete_gate_table": gate_table,
        "accepted_limitations": [],
        "rationale": (
            "The complete locked forward evidence and audit support this recorded decision."
        ),
        "review_expiry_trigger": {
            "review_trigger_codes": ["MATERIAL_MODEL_CHANGE", "NEW_FORWARD_EVIDENCE"],
            "expiry_trigger_codes": ["PROTOCOL_OR_MODEL_VERSION_CHANGE"],
            "review_not_after": "2027-08-14T18:00:00Z",
        },
        "selected_primary": (
            _governed_model(digit="1", method="ANALYTICAL", disposition="PROMOTED_BY_OWNER")
            if select_primary
            else None
        ),
        "rollback_challenger": (
            _governed_model(
                digit="2",
                method="DETERMINISTIC_FILTERED_HISTORICAL_1D",
                disposition="RETAINED_CHALLENGER",
            )
            if select_primary
            else None
        ),
        "supersedes_record_id": None,
    }


def _decoded(record: ModelGovernanceRecord) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(record.canonical_bytes))


def test_constructor_is_deterministic_canonical_and_copy_on_read() -> None:
    arguments = _arguments()
    first = create_model_governance_record(**arguments)
    second = create_model_governance_record(**deepcopy(arguments))

    assert first == second
    assert first.governance_record_id.startswith("governance-record-sha256-")
    assert (
        first.canonical_bytes
        == json.dumps(
            json.loads(first.canonical_bytes),
            allow_nan=False,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode()
    )
    assert validate_model_governance_record_bytes(first.canonical_bytes) == first
    assert first.payload["governance_record_id"] == first.governance_record_id

    detached = cast(dict[str, Any], first.payload["selected_primary"])
    detached["model_id"] = _model("9")
    assert _decoded(first)["selected_primary"]["model_id"] == _model("1")


def test_tamper_duplicate_noncanonical_and_unknown_fields_fail_closed() -> None:
    record = create_model_governance_record(**_arguments())
    tampered = _decoded(record)
    tampered["rationale"] = "tampered"
    with pytest.raises(GovernanceRecordError, match="GOVERNANCE_RECORD_ID_MISMATCH"):
        validate_model_governance_record(tampered)
    with pytest.raises(GovernanceRecordError, match="GOVERNANCE_CANONICAL_JSON_INVALID"):
        validate_model_governance_record_bytes(record.canonical_bytes + b"\n")
    with pytest.raises(GovernanceRecordError, match="GOVERNANCE_CANONICAL_JSON_INVALID"):
        validate_model_governance_record_bytes(b'{"schema_name":"a","schema_name":"b"}')
    unknown = _decoded(record)
    unknown["replacement"] = True
    with pytest.raises(GovernanceRecordError, match="GOVERNANCE_RECORD_INVALID"):
        validate_model_governance_record(unknown)


def test_constructor_rejects_altered_package_bytes_digest_and_package_substitution() -> None:
    arguments = _arguments()
    evidence = cast(SealedPackage, arguments["evidence_package"])
    first = evidence.files[0]
    arguments["evidence_package"] = replace(
        evidence,
        files=(ArtifactFile(first.relative_path, first.content + b" "), *evidence.files[1:]),
    )
    with pytest.raises(GovernanceRecordError):
        create_model_governance_record(**arguments)

    digest_tampered = _arguments()
    source = cast(SealedPackage, digest_tampered["assessment_package"])
    digest_tampered["assessment_package"] = replace(
        source,
        checksum_manifest_hash=_sha("9"),
    )
    with pytest.raises(GovernanceRecordError):
        create_model_governance_record(**digest_tampered)

    substituted = _arguments()
    substituted["evidence_package"] = substituted["assessment_package"]
    with pytest.raises(GovernanceRecordError):
        create_model_governance_record(**substituted)


def test_blocked_sealed_assessment_rejects_fabricated_all_pass_gate_table() -> None:
    blocked = _gate_table()
    blocked[0]["candidate_state"] = "INELIGIBLE_CONTROL_FAILURE"
    blocked_gates = cast(list[dict[str, object]], blocked[0]["gate_results"])
    blocked_gates[5]["status"] = "UNSATISFIED"
    blocked_gates[5]["reason_codes"] = ["PROMOTION_CORE_ERROR_UNRESOLVED"]
    blocked[0]["blocking_reason_codes"] = ["PROMOTION_CORE_ERROR_UNRESOLVED"]
    arguments = _arguments(table=blocked)
    arguments["complete_gate_table"] = _gate_table()
    with pytest.raises(GovernanceRecordError, match="GOVERNANCE_GATE_TABLE_MISMATCH"):
        create_model_governance_record(**arguments)


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("model_configuration_id", "config-sha256-" + "9" * 64),
        ("fitted_configuration_identity", _sha("9")),
        ("model_semantic_version", "9.9.9"),
    ],
)
def test_primary_and_rollback_bind_exact_candidate_configuration(
    field: str,
    replacement: str,
) -> None:
    arguments = _arguments()
    arguments["selected_primary"][field] = replacement
    with pytest.raises(GovernanceRecordError, match="GOVERNANCE_SELECTION_INELIGIBLE"):
        create_model_governance_record(**arguments)


def test_selected_concerns_require_exact_accepted_limitation_coverage() -> None:
    table = _gate_table()
    primary_row = table[0]
    primary_row["candidate_state"] = "EVIDENCE_ELIGIBLE_WITH_MATERIAL_CONCERNS"
    primary_row["material_concern_codes"] = ["BOUNDARY_SENSITIVE"]
    attestations = cast(list[dict[str, object]], primary_row["control_attestations"])
    concern = attestations[7]
    concern["outcome"] = "UNSATISFIED"
    concern["reason_codes"] = ["BOUNDARY_SENSITIVE"]
    preimage = {key: value for key, value in concern.items() if key != "canonical_digest"}
    concern["canonical_digest"] = (
        "sha256-"
        + sha256(json.dumps(preimage, separators=(",", ":"), sort_keys=True).encode()).hexdigest()
    )
    arguments = _arguments(table=table)
    with pytest.raises(GovernanceRecordError, match="GOVERNANCE_CONCERN_UNACKNOWLEDGED"):
        create_model_governance_record(**arguments)

    arguments["accepted_limitations"] = [
        {
            "limitation_code": "BOUNDARY_SENSITIVITY_ACCEPTED",
            "statement": "The exact boundary-sensitive result is retained and requires review.",
            "covers_concern_codes": ["BOUNDARY_SENSITIVE"],
            "source_reference": _exact_reference("LIMITATION_SOURCE", "c"),
        }
    ]
    record = create_model_governance_record(**arguments)
    assert _decoded(record)["accepted_limitations"][0]["covers_concern_codes"] == [
        "BOUNDARY_SENSITIVE"
    ]

    duplicated = deepcopy(arguments)
    duplicate = deepcopy(duplicated["accepted_limitations"][0])
    duplicate["limitation_code"] = "SECOND_LIMITATION"
    duplicated["accepted_limitations"].append(duplicate)
    with pytest.raises(GovernanceRecordError, match="GOVERNANCE_LIMITATIONS_INVALID"):
        create_model_governance_record(**duplicated)


@pytest.mark.parametrize(
    ("mutation", "error_code"),
    [
        ("same_model", "GOVERNANCE_ROLLBACK_INVALID"),
        ("ten_session", "GOVERNANCE_SELECTION_INVALID"),
        ("ineligible", "GOVERNANCE_SELECTION_INELIGIBLE"),
        ("not_spent", "GOVERNANCE_HOLDOUT_INVALID"),
        ("non_atomic_open", "GOVERNANCE_HOLDOUT_INVALID"),
    ],
)
def test_rollback_eligibility_and_spent_holdout_are_mandatory(
    mutation: str, error_code: str
) -> None:
    table = _gate_table()
    if mutation == "ineligible":
        table[1]["candidate_state"] = "INSUFFICIENT_EVIDENCE"
        table[1]["complete_common_observation_count"] = 999
        table[1]["longest_consecutive_common_observation_count"] = 999
        gate_results = cast(list[dict[str, object]], table[1]["gate_results"])
        gate_results[4].update(
            status="UNSATISFIED",
            reason_codes=["PROMOTION_CONSECUTIVE_SAMPLE_INSUFFICIENT"],
        )
        table[1]["blocking_reason_codes"] = ["PROMOTION_CONSECUTIVE_SAMPLE_INSUFFICIENT"]
    arguments = _arguments(table=table)
    if mutation == "same_model":
        arguments["rollback_challenger"]["model_id"] = _model("1")
    elif mutation == "ten_session":
        arguments["rollback_challenger"]["horizon_sessions"] = 10
    elif mutation == "ineligible":
        pass
    elif mutation == "not_spent":
        arguments["holdout_reference"]["holdout_state"] = "OPENED"
    else:
        arguments["holdout_reference"]["spent_at"] = "2026-08-14T17:30:01Z"
    with pytest.raises(GovernanceRecordError, match=error_code):
        create_model_governance_record(**arguments)


def test_no_primary_is_explicit_research_preview_without_promoted_disposition() -> None:
    record = create_model_governance_record(**_arguments(select_primary=False))
    payload = _decoded(record)
    assert payload["decision_outcome"] == "RESEARCH_PREVIEW_ONLY"
    assert payload["selected_primary"] is None
    assert payload["rollback_challenger"] is None
    assert b"PROMOTED_BY_OWNER" not in record.canonical_bytes
    assert b"RETAINED_CHALLENGER" not in record.canonical_bytes

    invalid = _arguments(select_primary=False)
    invalid["rollback_challenger"] = _governed_model(
        digit="2",
        method="DETERMINISTIC_FILTERED_HISTORICAL_1D",
        disposition="RETAINED_CHALLENGER",
    )
    with pytest.raises(GovernanceRecordError, match="GOVERNANCE_SELECTION_INVALID"):
        create_model_governance_record(**invalid)


def test_supersession_is_a_distinct_content_addressed_append_only_record() -> None:
    previous = create_model_governance_record(**_arguments(select_primary=False))
    later_arguments = _arguments()
    later_arguments["recorded_at"] = "2026-08-15T18:00:00Z"
    later_arguments["supersedes_record_id"] = previous.governance_record_id
    later = create_model_governance_record(**later_arguments)

    assert later.governance_record_id != previous.governance_record_id
    assert _decoded(later)["supersedes_record_id"] == previous.governance_record_id
    assert not any(
        name.startswith(("update", "overwrite", "replace", "delete"))
        for name in vars(sys.modules[create_model_governance_record.__module__])
    )


def test_schema_declares_closed_exact_governance_contract() -> None:
    source = json.loads(
        (REPOSITORY / "schemas" / "model-governance-record.v2.schema.json").read_text(
            encoding="utf-8"
        )
    )
    assert source["additionalProperties"] is False
    assert source["schema_name"] == "model-governance-record"
    assert source["schema_version"] == "2.0"
    assert source["primary_key"] == ["governance_record_id"]
    assert set(source["required"]) == set(source["properties"])
    assert source["properties"]["complete_gate_table"]["minItems"] == 6
    assert source["properties"]["complete_gate_table"]["maxItems"] == 6
    assert source["$defs"]["gateTableRow"]["additionalProperties"] is False
    assessment = source["$defs"]["assessmentArtifactReference"]
    assert assessment["additionalProperties"] is False
    assert assessment["properties"]["run_type"] == {"const": "BACKTEST_PROMOTION_ASSESSMENT"}
    assert {
        "source_evidence_calculation_id",
        "source_evidence_attempt_id",
        "source_evidence_calculation_manifest_hash",
        "source_evidence_attempt_manifest_hash",
        "source_evidence_checksum_manifest_hash",
        "source_evidence_seal_hash",
        "source_evidence_package_logical_digest",
    }.issubset(assessment["required"])
    assert source["$defs"]["gateTableRow"]["properties"]["gate_results"] == {
        "type": "array",
        "minItems": 11,
        "maxItems": 11,
        "items": {"$ref": "#/$defs/gateOutcome"},
    }
    assert "PROMOTED_BY_OWNER" not in source["$defs"]["candidateState"]["enum"]


def test_product_runtime_has_no_governance_tool_import_or_callable() -> None:
    imported_modules: set[str] = set()
    for path in (REPOSITORY / "src" / "equity_risk_engine").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_modules.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                imported_modules.add(node.module)
    assert not any(
        name == "governance_tools" or name.startswith("governance_tools.")
        for name in imported_modules
    )

    script = (
        "import equity_risk_engine,sys; "
        "print(any(k == 'governance_tools' or "
        "k.startswith('governance_tools.') for k in sys.modules))"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=REPOSITORY,
        check=True,
        capture_output=True,
        text=True,
    )
    assert completed.stdout.strip() == "False"


def test_built_wheel_excludes_offline_tool_but_retains_governance_schema(tmp_path: Path) -> None:
    configuration = tomllib.loads((REPOSITORY / "pyproject.toml").read_text(encoding="utf-8"))
    wheel_configuration = cast(
        dict[str, object], configuration["tool"]["hatch"]["build"]["targets"]["wheel"]
    )
    assert wheel_configuration["packages"] == ["src/equity_risk_engine"]
    assert wheel_configuration["force-include"] == {"schemas": "equity_risk_engine/schemas"}

    wheel = tmp_path / "declared-wheel-inventory.whl"
    with zipfile.ZipFile(wheel, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted((REPOSITORY / "src" / "equity_risk_engine").rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(REPOSITORY / "src").as_posix())
        for path in sorted((REPOSITORY / "schemas").rglob("*")):
            if path.is_file():
                archive.write(
                    path,
                    (
                        Path("equity_risk_engine/schemas")
                        / path.relative_to(REPOSITORY / "schemas")
                    ).as_posix(),
                )
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
    assert not any(
        name == "governance_tools" or name.startswith("governance_tools/") for name in names
    )
    assert "equity_risk_engine/schemas/model-governance-record.v2.schema.json" in names
