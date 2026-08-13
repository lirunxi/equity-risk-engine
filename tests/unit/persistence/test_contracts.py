import json
from dataclasses import FrozenInstanceError, replace
from hashlib import sha256
from typing import Any, cast

import pytest

from equity_risk_engine.domain.calculation import (
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    ResultContractError,
    RunType,
)
from equity_risk_engine.domain.canonical import canonical_json_bytes
from equity_risk_engine.domain.market_time import parse_aware_instant
from equity_risk_engine.domain.vocabulary import AttemptStatus, FailureCode, ResultAvailability
from equity_risk_engine.persistence.contracts import (
    ATTEMPT_MANIFEST_PATH,
    CALCULATION_MANIFEST_PATH,
    CHECKSUM_MANIFEST_PATH,
    SEAL_PATH,
    ArtifactFile,
    PersistenceContractError,
    SourceCellLocator,
    build_sealed_package,
    read_source_cell,
    require_schema_compatible,
    validate_sealed_package,
)


def _calculation(fixture: dict[str, Any], parameters: object | None = None) -> CalculationIdentity:
    values = fixture["calculation"]
    return CalculationIdentity(
        run_type=RunType(values["run_type"]),
        as_of_timestamp=parse_aware_instant(values["as_of_timestamp"]),
        calculation_parameters=(
            values["calculation_parameters"] if parameters is None else parameters
        ),
        code_source_id=values["code_source_id"],
        configuration_id=values["configuration_id"],
        market_snapshot_id=values["market_snapshot_id"],
        portfolio_snapshot_id=values["portfolio_snapshot_id"],
    )


def _terminal_attempt(
    fixture: dict[str, Any],
    status: AttemptStatus = AttemptStatus.COMPLETED,
    attempt_id: str | None = None,
) -> AttemptRecord:
    events = fixture["events"]
    record = AttemptRecord.create(
        _calculation(fixture).calculation_id,
        fixture["attempt_id"] if attempt_id is None else attempt_id,
        parse_aware_instant(events["created"]),
    )
    record = record.transition(AttemptStatus.RUNNING, parse_aware_instant(events["running"]))
    return record.transition(status, parse_aware_instant(events["terminal"]))


def _assert_result_code(expected: str, call: Any) -> ResultContractError:
    with pytest.raises(ResultContractError) as captured:
        call()
    assert captured.value.code == FailureCode(expected)
    return captured.value


def _assert_persistence_code(expected: str, call: Any) -> PersistenceContractError:
    with pytest.raises(PersistenceContractError) as captured:
        call()
    assert captured.value.code == FailureCode(expected)
    return captured.value


def test_calculation_identity_is_canonical_defensive_and_sensitive(
    m1_007_fixture: dict[str, Any],
) -> None:
    parameters = m1_007_fixture["calculation"]["calculation_parameters"]
    reordered = {"models": parameters["models"], "horizon_sessions": 1}
    first = _calculation(m1_007_fixture, parameters)
    second = _calculation(m1_007_fixture, reordered)

    assert first.calculation_id == second.calculation_id
    assert first.calculation_id == m1_007_fixture["calculation"]["expected_calculation_id"]
    parameters["horizon_sessions"] = 99
    stored_parameters = cast(dict[str, object], first.canonical_payload()["calculation_parameters"])
    assert stored_parameters["horizon_sessions"] == 1
    changed = _calculation(m1_007_fixture, reordered | {"horizon_sessions": 10})
    assert changed.calculation_id != first.calculation_id


def test_calculation_identity_rejects_inapplicable_snapshots(
    m1_007_fixture: dict[str, Any],
) -> None:
    values = m1_007_fixture["calculation"]
    _assert_result_code(
        "CALCULATION_SNAPSHOT_ID_INAPPLICABLE",
        lambda: CalculationIdentity(
            run_type=RunType.BACKTEST_PROTOCOL,
            as_of_timestamp=parse_aware_instant(values["as_of_timestamp"]),
            calculation_parameters={"protocol": "SYNTHETIC"},
            code_source_id=values["code_source_id"],
            configuration_id=values["configuration_id"],
            market_snapshot_id=values["market_snapshot_id"],
            portfolio_snapshot_id=values["portfolio_snapshot_id"],
        ),
    )


def test_attempt_lifecycle_retry_and_cancel_are_immutable(m1_007_fixture: dict[str, Any]) -> None:
    calculation = _calculation(m1_007_fixture)
    events = m1_007_fixture["events"]
    created = AttemptRecord.create(
        calculation.calculation_id,
        m1_007_fixture["attempt_id"],
        parse_aware_instant(events["created"]),
    )
    running = created.transition(
        AttemptStatus.RUNNING,
        parse_aware_instant(events["running"]),
    )
    cancelled = running.transition(
        AttemptStatus.CANCELLED,
        parse_aware_instant(events["terminal"]),
    )
    retry = cancelled.retry(
        m1_007_fixture["retry_attempt_id"],
        parse_aware_instant("2026-11-27T18:11:00Z"),
    )

    assert created.status is AttemptStatus.CREATED
    assert running.status is AttemptStatus.RUNNING
    assert cancelled.status is AttemptStatus.CANCELLED
    assert retry.calculation_id == cancelled.calculation_id
    assert retry.attempt_id != cancelled.attempt_id
    with pytest.raises(FrozenInstanceError):
        cancelled.attempt_id = retry.attempt_id  # type: ignore[misc]
    _assert_result_code(
        "ATTEMPT_TRANSITION_INVALID",
        lambda: cancelled.transition(
            AttemptStatus.COMPLETED,
            parse_aware_instant("2026-11-27T18:12:00Z"),
        ),
    )


def test_result_envelope_exposes_only_eligible_terminal_content(
    m1_007_fixture: dict[str, Any],
) -> None:
    completed = FinancialResultEnvelope(
        _terminal_attempt(m1_007_fixture),
        {"portfolio_var": 125.5},
    )
    partial = FinancialResultEnvelope(
        _terminal_attempt(m1_007_fixture, AttemptStatus.PARTIAL),
        {"successful_model": {"portfolio_var": 126.0}},
        failure_code=FailureCode("ONE_MODEL_FAILED"),
    )
    failed = FinancialResultEnvelope(
        _terminal_attempt(m1_007_fixture, AttemptStatus.FAILED),
        {},
        failure_code=FailureCode("CORE_DATA_FAILED"),
    )

    assert completed.comparison_availability is ResultAvailability.AVAILABLE
    assert completed.public_payload()["portfolio_var"] == 125.5
    assert partial.comparison_availability is ResultAvailability.NOT_APPLICABLE
    assert partial.comparison_reason == FailureCode("NOT_APPLICABLE_PARTIAL_ATTEMPT")
    assert partial.public_payload()["successful_model"] == {"portfolio_var": 126.0}
    assert failed.comparison_availability is ResultAvailability.FAILED
    _assert_result_code("FINANCIAL_RESULT_UNAVAILABLE", failed.public_payload)
    _assert_result_code(
        "RESULT_ENVELOPE_INVALID",
        lambda: FinancialResultEnvelope(
            _terminal_attempt(m1_007_fixture, AttemptStatus.CANCELLED),
            {"must_not_leak": 1},
            failure_code=FailureCode("USER_CANCELLED"),
        ),
    )
    _assert_result_code(
        "RESULT_ENVELOPE_INVALID",
        lambda: FinancialResultEnvelope(_terminal_attempt(m1_007_fixture), {}),
    )


def _sealed_package(fixture: dict[str, Any]) -> Any:
    calculation = _calculation(fixture)
    attempt = _terminal_attempt(fixture)
    envelope = FinancialResultEnvelope(attempt, {"portfolio_var": 125.5})
    artifact = fixture["result_artifact"]
    content = json.dumps(
        artifact["rows"],
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    return build_sealed_package(
        calculation,
        attempt,
        envelope,
        {artifact["path"]: content},
        {artifact["schema_name"]: artifact["writer_version"]},
    )


def _sha256_id(content: bytes) -> str:
    return f"sha256-{sha256(content).hexdigest()}"


def _resign_package(package: Any, overrides: dict[str, bytes]) -> Any:
    files = {artifact.relative_path: artifact.content for artifact in package.files}
    files.update(overrides)
    hashed_files = {
        path: content
        for path, content in files.items()
        if path not in {CHECKSUM_MANIFEST_PATH, SEAL_PATH}
    }
    lines = tuple(
        f"{sha256(content).hexdigest()}  {path}" for path, content in sorted(hashed_files.items())
    )
    checksum_content = ("\n".join(lines) + "\n").encode()
    calculation_hash = _sha256_id(files[CALCULATION_MANIFEST_PATH])
    attempt_hash = _sha256_id(files[ATTEMPT_MANIFEST_PATH])
    checksum_hash = _sha256_id(checksum_content)
    seal_content = canonical_json_bytes(
        {
            "attempt_id": package.attempt_id,
            "attempt_manifest_hash": attempt_hash,
            "attempt_status": package.attempt_status.value,
            "calculation_id": package.calculation_id,
            "calculation_manifest_hash": calculation_hash,
            "checksum_manifest_hash": checksum_hash,
            "schema_catalog": [
                {"schema_name": name, "schema_version": version}
                for name, version in package.schema_catalog
            ],
            "seal_version": package.seal_version,
        }
    )
    files[CHECKSUM_MANIFEST_PATH] = checksum_content
    files[SEAL_PATH] = seal_content
    return replace(
        package,
        files=tuple(ArtifactFile(path, content) for path, content in sorted(files.items())),
        checksum_lines=lines,
        checksum_manifest_hash=checksum_hash,
        calculation_manifest_hash=calculation_hash,
        attempt_manifest_hash=attempt_hash,
    )


def test_seal_checksum_is_deterministic_sorted_and_tamper_evident(
    m1_007_fixture: dict[str, Any],
) -> None:
    first = _sealed_package(m1_007_fixture)
    second = _sealed_package(m1_007_fixture)

    assert first.files == second.files
    checksum_paths = [line.split("  ", 1)[1] for line in first.checksum_lines]
    assert checksum_paths == sorted(checksum_paths)
    assert first.checksum_manifest_hash == m1_007_fixture["expected_checksum_manifest_hash"]
    assert all("  " in line for line in first.checksum_lines)
    assert validate_sealed_package(first) is first

    files = list(first.files)
    result_indexes = (
        index for index, item in enumerate(files) if item.relative_path.startswith("results/")
    )
    target = next(result_indexes)
    files[target] = ArtifactFile(files[target].relative_path, b"tampered")
    tampered = replace(first, files=tuple(files))
    _assert_persistence_code(
        "SEALED_PACKAGE_CHECKSUM_MISMATCH",
        lambda: validate_sealed_package(tampered),
    )


def test_semantically_false_resigned_manifests_are_rejected(
    m1_007_fixture: dict[str, Any],
) -> None:
    package = _sealed_package(m1_007_fixture)
    files = {artifact.relative_path: artifact.content for artifact in package.files}

    calculation_manifest = json.loads(files[CALCULATION_MANIFEST_PATH])
    calculation_manifest["calculation_identity_payload"]["configuration_id"] = "TAMPERED"
    false_identity = _resign_package(
        package,
        {CALCULATION_MANIFEST_PATH: canonical_json_bytes(calculation_manifest)},
    )
    _assert_persistence_code(
        "SEALED_PACKAGE_IDENTITY_MISMATCH",
        lambda: validate_sealed_package(false_identity),
    )

    attempt_manifest = json.loads(files[ATTEMPT_MANIFEST_PATH])
    attempt_manifest["comparison_availability"] = ResultAvailability.FAILED.value
    false_attempt = _resign_package(
        package,
        {ATTEMPT_MANIFEST_PATH: canonical_json_bytes(attempt_manifest)},
    )
    _assert_persistence_code(
        "SEALED_PACKAGE_MANIFEST_MISMATCH",
        lambda: validate_sealed_package(false_attempt),
    )


def test_seal_version_and_result_envelope_are_revalidated(
    m1_007_fixture: dict[str, Any],
) -> None:
    package = _sealed_package(m1_007_fixture)
    _assert_persistence_code(
        "SEALED_PACKAGE_SEAL_MISMATCH",
        lambda: validate_sealed_package(replace(package, seal_version="2.0")),
    )

    object.__setattr__(
        package.result_envelope,
        "comparison_availability",
        ResultAvailability.FAILED,
    )
    _assert_persistence_code(
        "SEALED_PACKAGE_RESULT_INVALID",
        lambda: validate_sealed_package(package),
    )


def test_schema_compatibility_is_major_strict_and_minor_explicit() -> None:
    assert require_schema_compatible("1.1", "1.0", consumed_fields_understood=True) == "1.1"
    _assert_persistence_code(
        "SCHEMA_INCOMPATIBLE",
        lambda: require_schema_compatible("2.0", "1.9", consumed_fields_understood=True),
    )
    _assert_persistence_code(
        "SCHEMA_INCOMPATIBLE",
        lambda: require_schema_compatible("1.1", "1.0", consumed_fields_understood=False),
    )


def test_exact_source_cell_read_requires_valid_seal_and_attempt(
    m1_007_fixture: dict[str, Any],
) -> None:
    package = _sealed_package(m1_007_fixture)
    artifact = m1_007_fixture["result_artifact"]
    locator = SourceCellLocator(
        source_relative_path=artifact["path"],
        source_schema_name=artifact["schema_name"],
        source_schema_version=artifact["supported_version"],
        source_primary_key={"cell_id": "portfolio-var-99-1d"},
        source_field="value",
    )

    assert (
        read_source_cell(
            package,
            locator,
            expected_attempt_id=m1_007_fixture["attempt_id"],
            consumed_fields_understood=True,
        )
        == 125.5
    )
    _assert_persistence_code(
        "SEALED_PACKAGE_ATTEMPT_MISMATCH",
        lambda: read_source_cell(
            package,
            locator,
            expected_attempt_id=m1_007_fixture["retry_attempt_id"],
            consumed_fields_understood=True,
        ),
    )
    missing_locator = SourceCellLocator(
        source_relative_path=artifact["path"],
        source_schema_name=artifact["schema_name"],
        source_schema_version=artifact["supported_version"],
        source_primary_key={"cell_id": "portfolio-var-99-1d"},
        source_field="missing",
    )
    _assert_persistence_code(
        "SOURCE_CELL_NOT_FOUND",
        lambda: read_source_cell(
            package,
            missing_locator,
            expected_attempt_id=m1_007_fixture["attempt_id"],
            consumed_fields_understood=True,
        ),
    )


def test_source_cell_missing_primary_key_is_not_equivalent_to_null(
    m1_007_fixture: dict[str, Any],
) -> None:
    calculation = _calculation(m1_007_fixture)
    attempt = _terminal_attempt(m1_007_fixture)
    package = build_sealed_package(
        calculation,
        attempt,
        FinancialResultEnvelope(attempt, {"portfolio_var": 125.5}),
        {"results/null-key.json": b'[{"value":125.5}]'},
        {"risk-result": "1.0"},
    )
    locator = SourceCellLocator(
        source_relative_path="results/null-key.json",
        source_schema_name="risk-result",
        source_schema_version="1.0",
        source_primary_key={"cell_id": None},
        source_field="value",
    )
    _assert_persistence_code(
        "SOURCE_CELL_NOT_FOUND",
        lambda: read_source_cell(
            package,
            locator,
            expected_attempt_id=attempt.attempt_id,
            consumed_fields_understood=True,
        ),
    )


def test_paths_and_attempt_ids_fail_closed(m1_007_fixture: dict[str, Any]) -> None:
    _assert_persistence_code(
        "ARTIFACT_PATH_INVALID",
        lambda: SourceCellLocator(
            source_relative_path="../secret",
            source_schema_name="risk-result",
            source_schema_version="1.0",
            source_primary_key={"id": "x"},
            source_field="value",
        ),
    )
    _assert_result_code(
        "ATTEMPT_ID_INVALID",
        lambda: AttemptRecord.create(
            _calculation(m1_007_fixture).calculation_id,
            "not-a-uuid",
            parse_aware_instant(m1_007_fixture["events"]["created"]),
        ),
    )


def test_cancelled_attempt_cannot_publish_financial_results(
    m1_007_fixture: dict[str, Any],
) -> None:
    cancelled = _terminal_attempt(m1_007_fixture, AttemptStatus.CANCELLED)
    envelope = FinancialResultEnvelope(
        cancelled,
        {},
        failure_code=FailureCode("USER_CANCELLED"),
    )
    assert not envelope.has_public_financial_result
    _assert_persistence_code(
        "SEALED_PACKAGE_RESULT_INVALID",
        lambda: build_sealed_package(
            _calculation(m1_007_fixture),
            cancelled,
            envelope,
            {"results/forbidden.json": b"{}"},
            {"risk-result": "1.0"},
        ),
    )


def test_empty_catalog_is_sealed_only_for_zero_artifact_failed_or_cancelled_attempts(
    m1_007_fixture: dict[str, Any],
) -> None:
    calculation = _calculation(m1_007_fixture)
    for status, code in (
        (AttemptStatus.FAILED, "CORE_DATA_FAILED"),
        (AttemptStatus.CANCELLED, "USER_CANCELLED"),
    ):
        attempt = _terminal_attempt(m1_007_fixture, status)
        envelope = FinancialResultEnvelope(attempt, {}, failure_code=FailureCode(code))
        package = build_sealed_package(calculation, attempt, envelope, {}, {})
        assert package.schema_catalog == ()
        assert (
            json.loads(
                next(row.content for row in package.files if row.relative_path == SEAL_PATH)
            )["schema_catalog"]
            == []
        )
        assert validate_sealed_package(package) is package


def test_empty_catalog_rejects_success_partial_artifacts_and_resigned_artifact_tamper(
    m1_007_fixture: dict[str, Any],
) -> None:
    calculation = _calculation(m1_007_fixture)
    completed = _terminal_attempt(m1_007_fixture)
    _assert_persistence_code(
        "SCHEMA_CATALOG_INVALID",
        lambda: build_sealed_package(
            calculation,
            completed,
            FinancialResultEnvelope(completed, {"portfolio_var": 125.5}),
            {},
            {},
        ),
    )
    partial = _terminal_attempt(m1_007_fixture, AttemptStatus.PARTIAL)
    _assert_persistence_code(
        "SCHEMA_CATALOG_INVALID",
        lambda: build_sealed_package(
            calculation,
            partial,
            FinancialResultEnvelope(
                partial,
                {"successful_model": {"portfolio_var": 125.5}},
                failure_code=FailureCode("ONE_MODEL_FAILED"),
            ),
            {},
            {},
        ),
    )
    failed = _terminal_attempt(m1_007_fixture, AttemptStatus.FAILED)
    failed_envelope = FinancialResultEnvelope(
        failed,
        {},
        failure_code=FailureCode("CORE_DATA_FAILED"),
    )
    _assert_persistence_code(
        "SCHEMA_CATALOG_INVALID",
        lambda: build_sealed_package(
            calculation,
            failed,
            failed_envelope,
            {"models/forged.v2.json": b"{}"},
            {},
        ),
    )
    empty = build_sealed_package(calculation, failed, failed_envelope, {}, {})
    resigned_with_artifact = _resign_package(empty, {"models/forged.v2.json": b"{}"})
    _assert_persistence_code(
        "SCHEMA_CATALOG_INVALID",
        lambda: validate_sealed_package(resigned_with_artifact),
    )
    _assert_persistence_code(
        "SEALED_PACKAGE_SEAL_MISMATCH",
        lambda: validate_sealed_package(replace(empty, schema_catalog=(("fitted-model", "2.0"),))),
    )


def test_nonempty_v1_catalog_build_and_read_behavior_is_unchanged(
    m1_007_fixture: dict[str, Any],
) -> None:
    package = _sealed_package(m1_007_fixture)
    assert package.schema_catalog
    assert validate_sealed_package(package) is package
