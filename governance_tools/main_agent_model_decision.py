"""Construct immutable D141 Main-Agent model-governance records.

This module is intentionally offline and lives outside the installed
``equity_risk_engine`` package.  It consumes already materialized sealed packages,
uses the product persistence validators read-only, performs no network I/O, and
exposes no overwrite/update operation.  A correction or later review creates a new
content-addressed record with ``supersedes_record_id``.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from types import MappingProxyType
from typing import Final, TypeAlias, cast

from equity_risk_engine.backtesting.schemas import (
    BACKTEST_JSON_ARTIFACT_PATHS,
)
from equity_risk_engine.persistence.backtest_artifacts import (
    BacktestArtifactError,
    exact_sealed_package_reference,
    validate_backtest_evidence_package,
    validate_backtest_promotion_assessment_package,
)
from equity_risk_engine.persistence.contracts import (
    read_sealed_artifact,
)

JSONScalar: TypeAlias = None | bool | int | float | str
JSONValue: TypeAlias = JSONScalar | list["JSONValue"] | dict[str, "JSONValue"]
JSONObject: TypeAlias = dict[str, JSONValue]

D065_GATE_CODES: Final[tuple[str, ...]] = (
    "CLEAN_ACCEPTED_SOURCE",
    "PROTOCOL_LOCKED_BEFORE_OPEN",
    "STRICT_POINT_IN_TIME_SNAPSHOT_SCHEDULE",
    "REQUIRE_ALL_MODELS",
    "MINIMUM_COMPLETE_COMMON_OBSERVATIONS",
    "NO_UNRESOLVED_CORE_FAILURE",
    "NO_INELIGIBLE_FALLBACK_OR_STALE_FIT",
    "REQUIRED_OUTPUTS_AND_CONTRIBUTIONS",
    "NUMERICAL_UNCERTAINTY_AND_CONVERGENCE",
    "NO_PREVENTABLE_REQUIRED_TEST_GAP",
    "INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL",
)

_AUTHORITY: Final = "D123_MAIN_AGENT_DELEGATED_OWNER_AUTHORITY"
_SCHEMA_NAME: Final = "model-governance-record"
_SCHEMA_VERSION: Final = "2.0"
_CODE = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*$", re.ASCII)
_SHA256 = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_MODEL_ID = re.compile(r"^model-sha256-[0-9a-f]{64}$", re.ASCII)
_CONFIG_ID = re.compile(r"^config-sha256-[0-9a-f]{64}$", re.ASCII)
_UUID4 = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.ASCII,
)
_GOVERNANCE_ID = re.compile(r"^governance-record-sha256-[0-9a-f]{64}$", re.ASCII)
_SEMVER = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$", re.ASCII)
_SCHEMA_VERSION_VALUE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$", re.ASCII)
_INSTANT = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$", re.ASCII)
_ARTIFACT_PATH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,299}$", re.ASCII)

_RUNTIME_CANDIDATE_STATES: Final[frozenset[str]] = frozenset(
    {
        "NOT_EVALUATED",
        "INELIGIBLE_CONTROL_FAILURE",
        "INELIGIBLE_EVIDENCE_MODE",
        "INSUFFICIENT_EVIDENCE",
        "EVIDENCE_ELIGIBLE_WITH_MATERIAL_CONCERNS",
        "ELIGIBLE_FOR_OWNER_REVIEW",
    }
)
_REVIEWABLE_STATES: Final[frozenset[str]] = frozenset(
    {"EVIDENCE_ELIGIBLE_WITH_MATERIAL_CONCERNS", "ELIGIBLE_FOR_OWNER_REVIEW"}
)
_ONE_SESSION_METHODS: Final[frozenset[str]] = frozenset(
    {
        "ANALYTICAL",
        "EMPIRICAL_HISTORICAL",
        "DETERMINISTIC_FILTERED_HISTORICAL_1D",
        "ANALYTICAL_DELTA_T",
    }
)
_TEN_SESSION_METHODS: Final[frozenset[str]] = frozenset(
    {
        "DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D",
        "DIRECT_HISTORICAL_10D_CONTROL",
    }
)
_ALL_METHODS: Final = _ONE_SESSION_METHODS | _TEN_SESSION_METHODS


class GovernanceRecordError(ValueError):
    """A stable fail-closed validation error for offline governance records."""

    def __init__(self, code: str, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}:{field}")


def _error(code: str, field: str) -> GovernanceRecordError:
    return GovernanceRecordError(code, field)


def _validate_json_value(value: object) -> JSONValue:
    if value is None or type(value) in {bool, int, str}:
        return cast(JSONScalar, value)
    if type(value) is float:
        if not math.isfinite(value):
            raise _error("GOVERNANCE_CANONICAL_JSON_INVALID", "non_finite")
        return value
    if type(value) is list:
        return [_validate_json_value(item) for item in cast(list[object], value)]
    if type(value) is tuple:
        return [_validate_json_value(item) for item in cast(tuple[object, ...], value)]
    if isinstance(value, Mapping):
        result: JSONObject = {}
        for key, item in cast(Mapping[object, object], value).items():
            if type(key) is not str:
                raise _error("GOVERNANCE_CANONICAL_JSON_INVALID", "object_key")
            result[key] = _validate_json_value(item)
        return result
    raise _error("GOVERNANCE_CANONICAL_JSON_INVALID", "value_type")


def _canonical_bytes(value: object) -> bytes:
    validated = _validate_json_value(value)
    try:
        return json.dumps(
            validated,
            allow_nan=False,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    except (TypeError, UnicodeError, ValueError) as exc:
        raise _error("GOVERNANCE_CANONICAL_JSON_INVALID", "encoding") from exc


def _content_digest(content: bytes) -> str:
    return f"sha256-{sha256(content).hexdigest()}"


def _object(value: object, *, field: str, keys: frozenset[str]) -> JSONObject:
    if not isinstance(value, Mapping):
        raise _error("GOVERNANCE_RECORD_INVALID", field)
    result = cast(JSONObject, _validate_json_value(value))
    if frozenset(result) != keys:
        raise _error("GOVERNANCE_RECORD_INVALID", field)
    return result


def _string(value: object, *, field: str, maximum: int = 300) -> str:
    if type(value) is not str:
        raise _error("GOVERNANCE_RECORD_INVALID", field)
    if not value.strip() or len(value) > maximum:
        raise _error("GOVERNANCE_RECORD_INVALID", field)
    if value != value.strip() or "\x00" in value:
        raise _error("GOVERNANCE_RECORD_INVALID", field)
    return value


def _pattern(value: object, *, field: str, pattern: re.Pattern[str]) -> str:
    checked = _string(value, field=field)
    if pattern.fullmatch(checked) is None:
        raise _error("GOVERNANCE_RECORD_INVALID", field)
    return checked


def _instant(value: object, *, field: str) -> str:
    checked = _pattern(value, field=field, pattern=_INSTANT)
    try:
        parsed = datetime.strptime(checked, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError as exc:
        raise _error("GOVERNANCE_RECORD_INVALID", field) from exc
    if parsed.strftime("%Y-%m-%dT%H:%M:%SZ") != checked:
        raise _error("GOVERNANCE_RECORD_INVALID", field)
    return checked


def _attestation_instant(value: object, *, field: str) -> str:
    checked = _string(value, field=field)
    if not checked.endswith("Z"):
        raise _error("GOVERNANCE_RECORD_INVALID", field)
    try:
        parsed = datetime.fromisoformat(checked[:-1] + "+00:00")
    except ValueError as exc:
        raise _error("GOVERNANCE_RECORD_INVALID", field) from exc
    if parsed.tzinfo is None or parsed.utcoffset() != UTC.utcoffset(parsed):
        raise _error("GOVERNANCE_RECORD_INVALID", field)
    return parsed.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _code_array(value: object, *, field: str, minimum: int = 0) -> list[JSONValue]:
    if type(value) not in {list, tuple}:
        raise _error("GOVERNANCE_RECORD_INVALID", field)
    raw = cast(Sequence[object], value)
    if len(raw) < minimum or len(raw) > 100:
        raise _error("GOVERNANCE_RECORD_INVALID", field)
    checked = [_pattern(item, field=field, pattern=_CODE) for item in raw]
    if checked != sorted(set(checked)):
        raise _error("GOVERNANCE_RECORD_INVALID", field)
    return cast(list[JSONValue], checked)


_SEALED_REF_KEYS = frozenset(
    {
        "run_type",
        "calculation_id",
        "attempt_id",
        "attempt_status",
        "calculation_manifest_hash",
        "attempt_manifest_hash",
        "checksum_manifest_hash",
        "seal_hash",
        "package_logical_digest",
        "schema_catalog",
        "artifact_path",
        "artifact_schema_name",
        "artifact_schema_version",
        "artifact_digest",
    }
)
_ASSESSMENT_REF_KEYS = _SEALED_REF_KEYS | frozenset(
    {
        "source_evidence_calculation_id",
        "source_evidence_attempt_id",
        "source_evidence_calculation_manifest_hash",
        "source_evidence_attempt_manifest_hash",
        "source_evidence_checksum_manifest_hash",
        "source_evidence_seal_hash",
        "source_evidence_package_logical_digest",
    }
)


def _schema_catalog(value: object, *, field: str) -> list[JSONValue]:
    if type(value) not in {list, tuple}:
        raise _error("GOVERNANCE_REFERENCE_INVALID", field)
    raw = cast(Sequence[object], value)
    if not 1 <= len(raw) <= 20:
        raise _error("GOVERNANCE_REFERENCE_INVALID", field)
    rows: list[JSONObject] = []
    keys: list[tuple[str, str]] = []
    for index, item in enumerate(raw):
        row_field = f"{field}[{index}]"
        row = _object(
            item,
            field=row_field,
            keys=frozenset({"schema_name", "schema_version"}),
        )
        name = _string(row["schema_name"], field=f"{row_field}.schema_name")
        version = _pattern(
            row["schema_version"],
            field=f"{row_field}.schema_version",
            pattern=_SCHEMA_VERSION_VALUE,
        )
        keys.append((name, version))
        rows.append(row)
    if keys != sorted(set(keys)):
        raise _error("GOVERNANCE_REFERENCE_INVALID", field)
    return cast(list[JSONValue], rows)


def _sealed_reference(
    value: object,
    *,
    field: str,
    schema_name: str,
    run_type: str,
    artifact_path: str,
    assessment: bool = False,
) -> JSONObject:
    result = _object(
        value,
        field=field,
        keys=_ASSESSMENT_REF_KEYS if assessment else _SEALED_REF_KEYS,
    )
    if _pattern(result["run_type"], field=f"{field}.run_type", pattern=_CODE) != run_type:
        raise _error("GOVERNANCE_REFERENCE_INVALID", f"{field}.run_type")
    for name in (
        "calculation_id",
        "calculation_manifest_hash",
        "attempt_manifest_hash",
        "checksum_manifest_hash",
        "seal_hash",
        "package_logical_digest",
        "artifact_digest",
    ):
        _pattern(result[name], field=f"{field}.{name}", pattern=_SHA256)
    _pattern(result["attempt_id"], field=f"{field}.attempt_id", pattern=_UUID4)
    status = _string(result["attempt_status"], field=f"{field}.attempt_status")
    allowed_statuses = (
        {"COMPLETED"} if assessment else {"COMPLETED", "COMPLETED_WITH_WARNINGS", "PARTIAL"}
    )
    if status not in allowed_statuses:
        raise _error("GOVERNANCE_REFERENCE_INVALID", f"{field}.attempt_status")
    catalog = _schema_catalog(result["schema_catalog"], field=f"{field}.schema_catalog")
    expected_schema = {"schema_name": schema_name, "schema_version": "2.0"}
    if (assessment and catalog != [expected_schema]) or (
        not assessment and expected_schema not in catalog
    ):
        raise _error("GOVERNANCE_REFERENCE_INVALID", f"{field}.schema_catalog")
    path = _pattern(result["artifact_path"], field=f"{field}.artifact_path", pattern=_ARTIFACT_PATH)
    if path.startswith("/") or path.endswith("/") or "//" in path or ".." in path.split("/"):
        raise _error("GOVERNANCE_REFERENCE_INVALID", f"{field}.artifact_path")
    if path != artifact_path:
        raise _error("GOVERNANCE_REFERENCE_INVALID", f"{field}.artifact_path")
    if (
        _string(result["artifact_schema_name"], field=f"{field}.artifact_schema_name")
        != schema_name
    ):
        raise _error("GOVERNANCE_REFERENCE_INVALID", f"{field}.artifact_schema_name")
    if (
        _pattern(
            result["artifact_schema_version"],
            field=f"{field}.artifact_schema_version",
            pattern=_SCHEMA_VERSION_VALUE,
        )
        != "2.0"
    ):
        raise _error("GOVERNANCE_REFERENCE_INVALID", f"{field}.artifact_schema_version")
    if assessment:
        _pattern(
            result["source_evidence_calculation_id"],
            field=f"{field}.source_evidence_calculation_id",
            pattern=_SHA256,
        )
        _pattern(
            result["source_evidence_attempt_id"],
            field=f"{field}.source_evidence_attempt_id",
            pattern=_UUID4,
        )
        for name in (
            "source_evidence_calculation_manifest_hash",
            "source_evidence_attempt_manifest_hash",
            "source_evidence_checksum_manifest_hash",
            "source_evidence_seal_hash",
            "source_evidence_package_logical_digest",
        ):
            _pattern(result[name], field=f"{field}.{name}", pattern=_SHA256)
    return result


def _validated_package_references(
    evidence_package: object,
    assessment_package: object,
) -> tuple[JSONObject, JSONObject, JSONObject]:
    """Validate actual packages and derive every persisted reference from their bytes."""

    try:
        evidence = validate_backtest_evidence_package(evidence_package)
        assessment = validate_backtest_promotion_assessment_package(assessment_package)
        evidence_reference = exact_sealed_package_reference(evidence.package).canonical_payload()
        assessment_reference = exact_sealed_package_reference(
            assessment.package
        ).canonical_payload()
        evidence_document = evidence.document("backtest-evidence")
        assessment_document = assessment.document("promotion-assessment")
    except (BacktestArtifactError, ValueError, TypeError) as exc:
        raise _error("GOVERNANCE_SEALED_PACKAGE_INVALID", "sealed_packages") from exc
    if not isinstance(assessment_document, Mapping):
        raise _error("GOVERNANCE_SEALED_PACKAGE_INVALID", "assessment_document")
    checked_document = cast(JSONObject, _validate_json_value(assessment_document))
    if not isinstance(evidence_document, Mapping) or checked_document.get(
        "protocol_calculation_id"
    ) != evidence_document.get("protocol_calculation_id"):
        raise _error("GOVERNANCE_REFERENCE_INVALID", "assessment.protocol_calculation_id")
    if _canonical_bytes(checked_document.get("evidence_reference")) != _canonical_bytes(
        evidence_reference
    ):
        raise _error("GOVERNANCE_REFERENCE_INVALID", "assessment.evidence_reference")

    evidence_path = BACKTEST_JSON_ARTIFACT_PATHS["backtest-evidence"]
    assessment_path = BACKTEST_JSON_ARTIFACT_PATHS["promotion-assessment"]
    evidence_artifact = read_sealed_artifact(evidence.package, evidence_path)
    assessment_artifact = read_sealed_artifact(assessment.package, assessment_path)
    evidence_result = cast(JSONObject, _validate_json_value(evidence_reference))
    evidence_result.update(
        {
            "artifact_path": evidence_path,
            "artifact_schema_name": "backtest-evidence",
            "artifact_schema_version": "2.0",
            "artifact_digest": _content_digest(evidence_artifact),
        }
    )
    assessment_result = cast(JSONObject, _validate_json_value(assessment_reference))
    assessment_result.update(
        {
            "artifact_path": assessment_path,
            "artifact_schema_name": "promotion-assessment",
            "artifact_schema_version": "2.0",
            "artifact_digest": _content_digest(assessment_artifact),
            "source_evidence_calculation_id": evidence_result["calculation_id"],
            "source_evidence_attempt_id": evidence_result["attempt_id"],
            "source_evidence_calculation_manifest_hash": evidence_result[
                "calculation_manifest_hash"
            ],
            "source_evidence_attempt_manifest_hash": evidence_result["attempt_manifest_hash"],
            "source_evidence_checksum_manifest_hash": evidence_result["checksum_manifest_hash"],
            "source_evidence_seal_hash": evidence_result["seal_hash"],
            "source_evidence_package_logical_digest": evidence_result["package_logical_digest"],
        }
    )
    return evidence_result, assessment_result, checked_document


def _require_assessment_attestation_links(
    table: list[JSONValue],
    *,
    evidence_reference: JSONObject,
    assessment_document: JSONObject,
    independent_audit_reference: Mapping[str, object],
) -> None:
    audit = _exact_reference(
        independent_audit_reference,
        field="independent_audit_reference",
        reference_type="INDEPENDENT_AUDIT",
    )
    if audit["reference_id"] != assessment_document.get("independent_audit_id"):
        raise _error("GOVERNANCE_REFERENCE_INVALID", "independent_audit_reference")
    assessed_at = _attestation_instant(
        assessment_document.get("assessed_at"),
        field="assessment.assessed_at",
    )
    source_id = assessment_document.get("source_baseline_attestation_id")
    evidence_id = evidence_reference["package_logical_digest"]
    for row_index, raw_row in enumerate(table):
        row = cast(JSONObject, raw_row)
        attestations = cast(list[JSONObject], row["control_attestations"])
        expected_ids = (
            source_id,
            evidence_id,
            evidence_id,
            evidence_id,
            evidence_id,
            evidence_id,
            audit["content_digest"],
            evidence_id,
        )
        for index, (attestation, expected_id) in enumerate(
            zip(attestations, expected_ids, strict=True)
        ):
            if (
                attestation["evidence_or_attestation_id"] != expected_id
                or cast(str, attestation["evaluation_instant"]) > assessed_at
            ):
                raise _error(
                    "GOVERNANCE_REFERENCE_INVALID",
                    f"complete_gate_table[{row_index}].control_attestations[{index}]",
                )


_EXACT_REF_KEYS = frozenset({"reference_type", "reference_id", "content_digest", "locator"})


def _exact_reference(value: object, *, field: str, reference_type: str) -> JSONObject:
    result = _object(value, field=field, keys=_EXACT_REF_KEYS)
    if (
        _pattern(result["reference_type"], field=f"{field}.reference_type", pattern=_CODE)
        != reference_type
    ):
        raise _error("GOVERNANCE_REFERENCE_INVALID", f"{field}.reference_type")
    _string(result["reference_id"], field=f"{field}.reference_id")
    _pattern(result["content_digest"], field=f"{field}.content_digest", pattern=_SHA256)
    _string(result["locator"], field=f"{field}.locator")
    return result


_HOLDOUT_KEYS = frozenset(
    {
        "protocol_calculation_id",
        "protocol_attempt_id",
        "protocol_lock_digest",
        "holdout_event_log_digest",
        "holdout_state",
        "opened_at",
        "spent_at",
    }
)


def _holdout_reference(value: object) -> JSONObject:
    result = _object(value, field="holdout_reference", keys=_HOLDOUT_KEYS)
    for name in ("protocol_calculation_id", "protocol_lock_digest", "holdout_event_log_digest"):
        _pattern(result[name], field=f"holdout_reference.{name}", pattern=_SHA256)
    _pattern(
        result["protocol_attempt_id"], field="holdout_reference.protocol_attempt_id", pattern=_UUID4
    )
    if result["holdout_state"] != "SPENT":
        raise _error("GOVERNANCE_HOLDOUT_INVALID", "holdout_reference.holdout_state")
    opened = _instant(result["opened_at"], field="holdout_reference.opened_at")
    spent = _instant(result["spent_at"], field="holdout_reference.spent_at")
    if opened != spent:
        raise _error("GOVERNANCE_HOLDOUT_INVALID", "holdout_reference.spent_at")
    return result


_MODEL_KEYS = frozenset(
    {
        "horizon_sessions",
        "model_id",
        "model_configuration_id",
        "fitted_configuration_identity",
        "model_semantic_version",
        "evaluation_method",
        "governance_disposition",
    }
)


def _governed_model(value: object, *, field: str, disposition: str) -> JSONObject:
    result = _object(value, field=field, keys=_MODEL_KEYS)
    if type(result["horizon_sessions"]) is not int or result["horizon_sessions"] != 1:
        raise _error("GOVERNANCE_SELECTION_INVALID", f"{field}.horizon_sessions")
    _pattern(result["model_id"], field=f"{field}.model_id", pattern=_MODEL_ID)
    _pattern(
        result["model_configuration_id"],
        field=f"{field}.model_configuration_id",
        pattern=_CONFIG_ID,
    )
    _pattern(
        result["fitted_configuration_identity"],
        field=f"{field}.fitted_configuration_identity",
        pattern=_SHA256,
    )
    _pattern(
        result["model_semantic_version"],
        field=f"{field}.model_semantic_version",
        pattern=_SEMVER,
    )
    method = _string(result["evaluation_method"], field=f"{field}.evaluation_method")
    if method not in _ONE_SESSION_METHODS:
        raise _error("GOVERNANCE_SELECTION_INVALID", f"{field}.evaluation_method")
    if result["governance_disposition"] != disposition:
        raise _error("GOVERNANCE_SELECTION_INVALID", f"{field}.governance_disposition")
    return result


_GATE_OUTCOME_KEYS = frozenset({"gate_id", "status", "evidence_reference_ids", "reason_codes"})
_CONTROL_ATTESTATION_KEYS = frozenset(
    {
        "canonical_digest",
        "control_kind",
        "evaluation_instant",
        "evaluation_method",
        "evidence_or_attestation_id",
        "fitted_configuration_identity",
        "horizon_sessions",
        "issuer",
        "model_configuration_id",
        "model_id",
        "model_semantic_version",
        "outcome",
        "reason_codes",
    }
)
_EXTERNAL_CONTROL_CODES: Final[tuple[str, ...]] = (
    "CLEAN_ACCEPTED_SOURCE",
    "NO_UNRESOLVED_CORE_FAILURE",
    "NO_INELIGIBLE_FALLBACK_OR_STALE_FIT",
    "REQUIRED_OUTPUTS_AND_CONTRIBUTIONS",
    "NUMERICAL_UNCERTAINTY_AND_CONVERGENCE",
    "NO_PREVENTABLE_REQUIRED_TEST_GAP",
    "INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL",
    "MATERIAL_STATISTICAL_CONCERN",
)
_CONTROL_ISSUERS: Final[dict[str, str]] = {
    "CLEAN_ACCEPTED_SOURCE": "SOURCE_BASELINE",
    "NO_UNRESOLVED_CORE_FAILURE": "SEALED_EVIDENCE_EVALUATOR",
    "NO_INELIGIBLE_FALLBACK_OR_STALE_FIT": "SEALED_EVIDENCE_EVALUATOR",
    "REQUIRED_OUTPUTS_AND_CONTRIBUTIONS": "SEALED_EVIDENCE_EVALUATOR",
    "NUMERICAL_UNCERTAINTY_AND_CONVERGENCE": "NUMERICAL_VALIDATOR",
    "NO_PREVENTABLE_REQUIRED_TEST_GAP": "TEST_QUALIFICATION_AUDITOR",
    "INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL": "INDEPENDENT_AUDITOR",
    "MATERIAL_STATISTICAL_CONCERN": "SEALED_EVIDENCE_EVALUATOR",
}
_GATE_ROW_KEYS = frozenset(
    {
        "horizon_sessions",
        "model_id",
        "model_configuration_id",
        "fitted_configuration_identity",
        "model_semantic_version",
        "evaluation_method",
        "candidate_state",
        "control_attestations",
        "gate_results",
        "blocking_reason_codes",
        "material_concern_codes",
        "complete_common_observation_count",
        "longest_consecutive_common_observation_count",
        "full_common_schedule",
        "runtime_promotion_permitted",
    }
)


def _control_attestations(row: JSONObject, *, field: str) -> list[JSONValue]:
    value = row["control_attestations"]
    if type(value) not in {list, tuple} or len(cast(Sequence[object], value)) != 8:
        raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{field}.control_attestations")
    result: list[JSONObject] = []
    for index, raw in enumerate(cast(Sequence[object], value)):
        item_field = f"{field}.control_attestations[{index}]"
        item = _object(raw, field=item_field, keys=_CONTROL_ATTESTATION_KEYS)
        kind = _string(item["control_kind"], field=f"{item_field}.control_kind")
        if kind != _EXTERNAL_CONTROL_CODES[index]:
            raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{item_field}.control_kind")
        if item["issuer"] != _CONTROL_ISSUERS[kind]:
            raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{item_field}.issuer")
        for key in (
            "horizon_sessions",
            "model_id",
            "model_configuration_id",
            "fitted_configuration_identity",
            "model_semantic_version",
            "evaluation_method",
        ):
            if item[key] != row[key]:
                raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{item_field}.{key}")
        _attestation_instant(item["evaluation_instant"], field=f"{item_field}.evaluation_instant")
        _pattern(
            item["evidence_or_attestation_id"],
            field=f"{item_field}.evidence_or_attestation_id",
            pattern=_SHA256,
        )
        reasons = _code_array(item["reason_codes"], field=f"{item_field}.reason_codes")
        if (item["outcome"] == "UNSATISFIED") != bool(reasons) or item["outcome"] not in {
            "SATISFIED",
            "UNSATISFIED",
        }:
            raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{item_field}.outcome")
        digest = _pattern(
            item["canonical_digest"],
            field=f"{item_field}.canonical_digest",
            pattern=_SHA256,
        )
        preimage = {key: value for key, value in item.items() if key != "canonical_digest"}
        if digest != f"sha256-{sha256(_canonical_bytes(preimage)).hexdigest()}":
            raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{item_field}.canonical_digest")
        result.append(item)
    return cast(list[JSONValue], result)


def _gate_table(value: object) -> list[JSONValue]:
    if type(value) not in {list, tuple} or len(cast(Sequence[object], value)) != 6:
        raise _error("GOVERNANCE_GATE_TABLE_INVALID", "complete_gate_table")
    result: list[JSONObject] = []
    keys: list[tuple[int, str, str]] = []
    horizon_counts = {1: 0, 10: 0}
    for row_index, raw_row in enumerate(cast(Sequence[object], value)):
        field = f"complete_gate_table[{row_index}]"
        row = _object(raw_row, field=field, keys=_GATE_ROW_KEYS)
        horizon = row["horizon_sessions"]
        if type(horizon) is not int or horizon not in {1, 10}:
            raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{field}.horizon_sessions")
        typed_horizon = horizon
        horizon_counts[typed_horizon] += 1
        model_id = _pattern(row["model_id"], field=f"{field}.model_id", pattern=_MODEL_ID)
        _pattern(
            row["model_configuration_id"],
            field=f"{field}.model_configuration_id",
            pattern=_CONFIG_ID,
        )
        _pattern(
            row["fitted_configuration_identity"],
            field=f"{field}.fitted_configuration_identity",
            pattern=_SHA256,
        )
        _pattern(
            row["model_semantic_version"],
            field=f"{field}.model_semantic_version",
            pattern=_SEMVER,
        )
        method = _string(row["evaluation_method"], field=f"{field}.evaluation_method")
        if method not in _ALL_METHODS or (typed_horizon == 1) != (method in _ONE_SESSION_METHODS):
            raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{field}.evaluation_method")
        state = _string(row["candidate_state"], field=f"{field}.candidate_state")
        if state not in _RUNTIME_CANDIDATE_STATES:
            raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{field}.candidate_state")
        control_attestations = cast(list[JSONObject], _control_attestations(row, field=field))
        outcomes = row["gate_results"]
        if type(outcomes) not in {list, tuple} or len(cast(Sequence[object], outcomes)) != 11:
            raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{field}.gate_results")
        checked_outcomes: list[JSONObject] = []
        blocked_reasons: set[str] = set()
        for gate_index, raw_outcome in enumerate(cast(Sequence[object], outcomes)):
            outcome_field = f"{field}.gate_results[{gate_index}]"
            outcome = _object(raw_outcome, field=outcome_field, keys=_GATE_OUTCOME_KEYS)
            if outcome["gate_id"] != D065_GATE_CODES[gate_index]:
                raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{outcome_field}.gate_id")
            state_value = outcome["status"]
            if state_value not in {
                "SATISFIED",
                "UNSATISFIED",
                "NOT_APPLICABLE",
                "NOT_EVALUATED",
            }:
                raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{outcome_field}.status")
            references = outcome["evidence_reference_ids"]
            if type(references) not in {list, tuple}:
                raise _error(
                    "GOVERNANCE_GATE_TABLE_INVALID",
                    f"{outcome_field}.evidence_reference_ids",
                )
            checked_references = [
                _pattern(
                    reference,
                    field=f"{outcome_field}.evidence_reference_ids",
                    pattern=_SHA256,
                )
                for reference in cast(Sequence[object], references)
            ]
            if checked_references != sorted(set(checked_references)):
                raise _error(
                    "GOVERNANCE_GATE_TABLE_INVALID",
                    f"{outcome_field}.evidence_reference_ids",
                )
            reasons = cast(
                list[str],
                _code_array(outcome["reason_codes"], field=f"{outcome_field}.reason_codes"),
            )
            if (
                state_value == "UNSATISFIED"
                and not reasons
                or state_value in {"SATISFIED", "NOT_EVALUATED"}
                and reasons
            ):
                raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{outcome_field}.reason_codes")
            blocked_reasons.update(reasons)
            checked_outcomes.append(outcome)
        for control_index, gate_index in enumerate((0, 5, 6, 7, 8, 9, 10)):
            attestation = control_attestations[control_index]
            gate_result = checked_outcomes[gate_index]
            if (
                gate_result["status"] != attestation["outcome"]
                or gate_result["reason_codes"] != attestation["reason_codes"]
                or gate_result["evidence_reference_ids"] != [attestation["canonical_digest"]]
            ):
                raise _error(
                    "GOVERNANCE_GATE_TABLE_INVALID",
                    f"{field}.gate_results[{gate_index}]",
                )
        blocking = cast(
            list[str],
            _code_array(row["blocking_reason_codes"], field=f"{field}.blocking_reason_codes"),
        )
        if blocking != sorted(blocked_reasons):
            raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{field}.blocking_reason_codes")
        concerns = cast(
            list[str],
            _code_array(row["material_concern_codes"], field=f"{field}.material_concern_codes"),
        )
        concern_attestation = control_attestations[7]
        if cast(list[str], concern_attestation["reason_codes"]) != concerns or (
            concern_attestation["outcome"] == "UNSATISFIED"
        ) != bool(concerns):
            raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{field}.material_concern_codes")
        for count_field in (
            "complete_common_observation_count",
            "longest_consecutive_common_observation_count",
        ):
            if type(row[count_field]) is not int or cast(int, row[count_field]) < 0:
                raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{field}.{count_field}")
        if (
            cast(int, row["longest_consecutive_common_observation_count"])
            > cast(int, row["complete_common_observation_count"])
            or type(row["full_common_schedule"]) is not bool
            or row["runtime_promotion_permitted"] is not False
        ):
            raise _error("GOVERNANCE_GATE_TABLE_INVALID", field)
        minimum_gate_status = checked_outcomes[4]["status"]
        if typed_horizon == 1:
            minimum_met = (
                row["full_common_schedule"] is True
                and cast(int, row["complete_common_observation_count"]) >= 1_000
                and cast(int, row["longest_consecutive_common_observation_count"]) >= 1_000
            )
            if (minimum_gate_status == "SATISFIED") != minimum_met:
                raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{field}.gate_results[4]")
        elif minimum_gate_status != "NOT_APPLICABLE":
            raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{field}.gate_results[4]")
        if typed_horizon == 10 and checked_outcomes[2]["status"] != "UNSATISFIED":
            raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{field}.gate_results[2]")
        if checked_outcomes[2]["status"] == "UNSATISFIED":
            expected_state = "INELIGIBLE_EVIDENCE_MODE"
        elif any(
            checked_outcomes[index]["status"] == "UNSATISFIED"
            for index in (0, 1, 3, 5, 6, 7, 8, 9, 10)
        ):
            expected_state = "INELIGIBLE_CONTROL_FAILURE"
        elif minimum_gate_status == "UNSATISFIED":
            expected_state = "INSUFFICIENT_EVIDENCE"
        elif concerns:
            expected_state = "EVIDENCE_ELIGIBLE_WITH_MATERIAL_CONCERNS"
        else:
            expected_state = "ELIGIBLE_FOR_OWNER_REVIEW"
        if state != expected_state:
            raise _error("GOVERNANCE_GATE_TABLE_INVALID", f"{field}.candidate_state")
        key = (typed_horizon, model_id, method)
        keys.append(key)
        result.append(row)
    if horizon_counts != {1: 4, 10: 2} or keys != sorted(set(keys)):
        raise _error("GOVERNANCE_GATE_TABLE_INVALID", "complete_gate_table")
    return cast(list[JSONValue], result)


_LIMITATION_KEYS = frozenset(
    {"limitation_code", "statement", "covers_concern_codes", "source_reference"}
)


def _limitations(value: object) -> tuple[list[JSONValue], frozenset[str]]:
    if type(value) not in {list, tuple} or len(cast(Sequence[object], value)) > 100:
        raise _error("GOVERNANCE_LIMITATIONS_INVALID", "accepted_limitations")
    result: list[JSONObject] = []
    codes: list[str] = []
    covered: set[str] = set()
    for index, raw in enumerate(cast(Sequence[object], value)):
        field = f"accepted_limitations[{index}]"
        item = _object(raw, field=field, keys=_LIMITATION_KEYS)
        code = _pattern(item["limitation_code"], field=f"{field}.limitation_code", pattern=_CODE)
        _string(item["statement"], field=f"{field}.statement", maximum=2000)
        concern_codes = cast(
            list[str],
            _code_array(item["covers_concern_codes"], field=f"{field}.covers_concern_codes"),
        )
        overlap = covered.intersection(concern_codes)
        if overlap:
            raise _error("GOVERNANCE_LIMITATIONS_INVALID", f"{field}.covers_concern_codes")
        covered.update(concern_codes)
        _exact_reference(
            item["source_reference"],
            field=f"{field}.source_reference",
            reference_type="LIMITATION_SOURCE",
        )
        codes.append(code)
        result.append(item)
    if codes != sorted(set(codes)):
        raise _error("GOVERNANCE_LIMITATIONS_INVALID", "accepted_limitations")
    return cast(list[JSONValue], result), frozenset(covered)


_TRIGGER_KEYS = frozenset({"review_trigger_codes", "expiry_trigger_codes", "review_not_after"})


def _review_expiry_trigger(value: object, *, recorded_at: str) -> JSONObject:
    result = _object(value, field="review_expiry_trigger", keys=_TRIGGER_KEYS)
    _code_array(
        result["review_trigger_codes"],
        field="review_expiry_trigger.review_trigger_codes",
        minimum=1,
    )
    _code_array(
        result["expiry_trigger_codes"],
        field="review_expiry_trigger.expiry_trigger_codes",
        minimum=1,
    )
    review_at = _instant(result["review_not_after"], field="review_expiry_trigger.review_not_after")
    if review_at <= recorded_at:
        raise _error("GOVERNANCE_REVIEW_TRIGGER_INVALID", "review_expiry_trigger.review_not_after")
    return result


_RECORD_KEYS = frozenset(
    {
        "schema_name",
        "schema_version",
        "governance_record_id",
        "recorded_at",
        "decision_authority",
        "decision_outcome",
        "selected_primary",
        "rollback_challenger",
        "evidence_reference",
        "assessment_reference",
        "independent_audit_reference",
        "challenger_comparison_reference",
        "holdout_reference",
        "complete_gate_table",
        "accepted_limitations",
        "rationale",
        "review_expiry_trigger",
        "supersedes_record_id",
    }
)


def _record_identity_payload(payload: JSONObject) -> JSONObject:
    return {key: value for key, value in payload.items() if key != "governance_record_id"}


def _governance_record_id(payload: JSONObject) -> str:
    return (
        "governance-record-sha256-"
        + sha256(_canonical_bytes(_record_identity_payload(payload))).hexdigest()
    )


@dataclass(frozen=True, slots=True)
class ModelGovernanceRecord:
    """One immutable canonical governance record with copy-on-read payload access."""

    governance_record_id: str
    canonical_bytes: bytes

    def __post_init__(self) -> None:
        _pattern(self.governance_record_id, field="governance_record_id", pattern=_GOVERNANCE_ID)
        if type(self.canonical_bytes) is not bytes:
            raise _error("GOVERNANCE_RECORD_INVALID", "canonical_bytes")

    @property
    def payload(self) -> Mapping[str, JSONValue]:
        """Return a detached, read-only top-level view of the canonical record."""

        decoded = json.loads(self.canonical_bytes)
        return MappingProxyType(cast(JSONObject, decoded))


def create_model_governance_record(
    *,
    recorded_at: str,
    evidence_package: object,
    assessment_package: object,
    independent_audit_reference: Mapping[str, object],
    challenger_comparison_reference: Mapping[str, object],
    holdout_reference: Mapping[str, object],
    complete_gate_table: Sequence[Mapping[str, object]],
    accepted_limitations: Sequence[Mapping[str, object]],
    rationale: str,
    review_expiry_trigger: Mapping[str, object],
    selected_primary: Mapping[str, object] | None,
    rollback_challenger: Mapping[str, object] | None,
    supersedes_record_id: str | None = None,
) -> ModelGovernanceRecord:
    """Build a new canonical record; corrections use ``supersedes_record_id``.

    No product-runtime action is performed.  In particular, this function neither
    selects a candidate from statistics nor mutates an existing record.
    """

    evidence_reference, assessment_reference, assessment_document = _validated_package_references(
        evidence_package, assessment_package
    )
    checked_gate_table = _gate_table(complete_gate_table)
    if _canonical_bytes(checked_gate_table) != _canonical_bytes(
        assessment_document.get("assessments")
    ):
        raise _error("GOVERNANCE_GATE_TABLE_MISMATCH", "complete_gate_table")
    _require_assessment_attestation_links(
        checked_gate_table,
        evidence_reference=evidence_reference,
        assessment_document=assessment_document,
        independent_audit_reference=independent_audit_reference,
    )
    outcome = "PRIMARY_SELECTED" if selected_primary is not None else "RESEARCH_PREVIEW_ONLY"
    payload: JSONObject = {
        "schema_name": _SCHEMA_NAME,
        "schema_version": _SCHEMA_VERSION,
        "governance_record_id": "",
        "recorded_at": recorded_at,
        "decision_authority": _AUTHORITY,
        "decision_outcome": outcome,
        "selected_primary": cast(JSONValue, selected_primary),
        "rollback_challenger": cast(JSONValue, rollback_challenger),
        "evidence_reference": evidence_reference,
        "assessment_reference": assessment_reference,
        "independent_audit_reference": cast(JSONValue, independent_audit_reference),
        "challenger_comparison_reference": cast(JSONValue, challenger_comparison_reference),
        "holdout_reference": cast(JSONValue, holdout_reference),
        "complete_gate_table": checked_gate_table,
        "accepted_limitations": cast(JSONValue, accepted_limitations),
        "rationale": rationale,
        "review_expiry_trigger": cast(JSONValue, review_expiry_trigger),
        "supersedes_record_id": supersedes_record_id,
    }
    payload["governance_record_id"] = _governance_record_id(payload)
    return validate_model_governance_record(payload)


def validate_model_governance_record(value: object) -> ModelGovernanceRecord:
    """Strictly validate one decoded governance record and its content identity."""

    payload = _object(value, field="record", keys=_RECORD_KEYS)
    if payload["schema_name"] != _SCHEMA_NAME or payload["schema_version"] != _SCHEMA_VERSION:
        raise _error("GOVERNANCE_SCHEMA_INVALID", "schema")
    record_id = _pattern(
        payload["governance_record_id"], field="governance_record_id", pattern=_GOVERNANCE_ID
    )
    recorded_at = _instant(payload["recorded_at"], field="recorded_at")
    if payload["decision_authority"] != _AUTHORITY:
        raise _error("GOVERNANCE_AUTHORITY_INVALID", "decision_authority")
    outcome = payload["decision_outcome"]
    if outcome not in {"PRIMARY_SELECTED", "RESEARCH_PREVIEW_ONLY"}:
        raise _error("GOVERNANCE_SELECTION_INVALID", "decision_outcome")

    evidence = _sealed_reference(
        payload["evidence_reference"],
        field="evidence_reference",
        schema_name="backtest-evidence",
        run_type="BACKTEST_EVIDENCE",
        artifact_path="backtest/backtest-evidence.v2.json",
    )
    assessment = _sealed_reference(
        payload["assessment_reference"],
        field="assessment_reference",
        schema_name="promotion-assessment",
        run_type="BACKTEST_PROMOTION_ASSESSMENT",
        artifact_path="backtest/promotion-assessment.v2.json",
        assessment=True,
    )
    if (
        evidence["calculation_id"] == assessment["calculation_id"]
        or evidence["attempt_id"] == assessment["attempt_id"]
    ):
        raise _error("GOVERNANCE_REFERENCE_INVALID", "assessment_reference")
    evidence_reconciliation = (
        ("source_evidence_calculation_id", "calculation_id"),
        ("source_evidence_attempt_id", "attempt_id"),
        ("source_evidence_calculation_manifest_hash", "calculation_manifest_hash"),
        ("source_evidence_attempt_manifest_hash", "attempt_manifest_hash"),
        ("source_evidence_checksum_manifest_hash", "checksum_manifest_hash"),
        ("source_evidence_seal_hash", "seal_hash"),
        ("source_evidence_package_logical_digest", "package_logical_digest"),
    )
    if any(assessment[source] != evidence[target] for source, target in evidence_reconciliation):
        raise _error("GOVERNANCE_REFERENCE_INVALID", "assessment_reference")
    audit_reference = _exact_reference(
        payload["independent_audit_reference"],
        field="independent_audit_reference",
        reference_type="INDEPENDENT_AUDIT",
    )
    _exact_reference(
        payload["challenger_comparison_reference"],
        field="challenger_comparison_reference",
        reference_type="CHALLENGER_COMPARISON",
    )
    _holdout_reference(payload["holdout_reference"])
    table = cast(list[JSONObject], _gate_table(payload["complete_gate_table"]))
    audit_attestation_ids = {
        cast(
            str,
            cast(list[JSONObject], row["control_attestations"])[6]["evidence_or_attestation_id"],
        )
        for row in table
    }
    if audit_attestation_ids != {audit_reference["content_digest"]}:
        raise _error("GOVERNANCE_REFERENCE_INVALID", "independent_audit_reference")
    limitations, covered_concerns = _limitations(payload["accepted_limitations"])
    payload["accepted_limitations"] = limitations
    _string(payload["rationale"], field="rationale", maximum=10000)
    _review_expiry_trigger(payload["review_expiry_trigger"], recorded_at=recorded_at)
    supersedes = payload["supersedes_record_id"]
    if supersedes is not None:
        previous = _pattern(supersedes, field="supersedes_record_id", pattern=_GOVERNANCE_ID)
        if previous == record_id:
            raise _error("GOVERNANCE_SUPERSESSION_INVALID", "supersedes_record_id")

    rows_by_key = {
        (
            cast(int, row["horizon_sessions"]),
            cast(str, row["model_id"]),
            cast(str, row["evaluation_method"]),
            cast(str, row["model_semantic_version"]),
            cast(str, row["model_configuration_id"]),
            cast(str, row["fitted_configuration_identity"]),
        ): row
        for row in table
    }
    if outcome == "RESEARCH_PREVIEW_ONLY":
        if payload["selected_primary"] is not None or payload["rollback_challenger"] is not None:
            raise _error("GOVERNANCE_SELECTION_INVALID", "selected_primary")
    else:
        if payload["selected_primary"] is None or payload["rollback_challenger"] is None:
            raise _error("GOVERNANCE_SELECTION_INVALID", "rollback_challenger")
        primary = _governed_model(
            payload["selected_primary"], field="selected_primary", disposition="PROMOTED_BY_OWNER"
        )
        rollback = _governed_model(
            payload["rollback_challenger"],
            field="rollback_challenger",
            disposition="RETAINED_CHALLENGER",
        )
        if primary["model_id"] == rollback["model_id"]:
            raise _error("GOVERNANCE_ROLLBACK_INVALID", "rollback_challenger.model_id")
        governed_rows: list[JSONObject] = []
        for field, model in (("selected_primary", primary), ("rollback_challenger", rollback)):
            key = (
                cast(int, model["horizon_sessions"]),
                cast(str, model["model_id"]),
                cast(str, model["evaluation_method"]),
                cast(str, model["model_semantic_version"]),
                cast(str, model["model_configuration_id"]),
                cast(str, model["fitted_configuration_identity"]),
            )
            row = rows_by_key.get(key)
            if row is None or row["candidate_state"] not in _REVIEWABLE_STATES:
                raise _error("GOVERNANCE_SELECTION_INELIGIBLE", field)
            governed_rows.append(row)
        required_concerns = {
            cast(str, code)
            for row in governed_rows
            for code in cast(list[JSONValue], row["material_concern_codes"])
        }
        if not required_concerns.issubset(covered_concerns):
            raise _error("GOVERNANCE_CONCERN_UNACKNOWLEDGED", "accepted_limitations")

    expected_id = _governance_record_id(payload)
    if record_id != expected_id:
        raise _error("GOVERNANCE_RECORD_ID_MISMATCH", "governance_record_id")
    canonical = _canonical_bytes(payload)
    return ModelGovernanceRecord(governance_record_id=record_id, canonical_bytes=canonical)


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise _error("GOVERNANCE_CANONICAL_JSON_INVALID", "duplicate_key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise _error("GOVERNANCE_CANONICAL_JSON_INVALID", value)


def validate_model_governance_record_bytes(content: bytes) -> ModelGovernanceRecord:
    """Validate canonical UTF-8 bytes, rejecting duplicates and alternate encodings."""

    if type(content) is not bytes:
        raise _error("GOVERNANCE_CANONICAL_JSON_INVALID", "content")
    try:
        decoded = json.loads(
            content.decode("utf-8", errors="strict"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_constant,
        )
    except GovernanceRecordError:
        raise
    except (json.JSONDecodeError, UnicodeError, ValueError) as exc:
        raise _error("GOVERNANCE_CANONICAL_JSON_INVALID", "content") from exc
    if _canonical_bytes(decoded) != content:
        raise _error("GOVERNANCE_CANONICAL_JSON_INVALID", "canonical_bytes")
    return validate_model_governance_record(decoded)


__all__ = [
    "D065_GATE_CODES",
    "GovernanceRecordError",
    "ModelGovernanceRecord",
    "create_model_governance_record",
    "validate_model_governance_record",
    "validate_model_governance_record_bytes",
]
