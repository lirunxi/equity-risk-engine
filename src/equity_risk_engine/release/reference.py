"""Deterministic synthetic walk-forward graph and joined V2 release evidence.

The module owns only shareable fixture inputs and release-evidence composition.
Financial values, backtest statistics, package semantics, source-cell reads, and HTML
rendering remain owned by their existing domain, persistence, presentation, and
reporting implementations.
"""

from __future__ import annotations

import base64
import binascii
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import cache
from hashlib import sha256
from pathlib import PurePosixPath
from types import SimpleNamespace
from typing import Any, Final, cast

from equity_risk_engine.acquisition.contracts import (
    TIINGO_EOD_FINALIZED_SESSION_POLICY_ID,
    ProviderResolutionRecord,
    ResolutionEndpointEvidence,
    ResolutionSourceEvidence,
)
from equity_risk_engine.acquisition.freshness import (
    SealedSnapshotCacheEntry,
    acquisition_security_scope_id,
)
from equity_risk_engine.acquisition.providers import OpenFigiTiingoResolver
from equity_risk_engine.api.contracts import ExactAttemptReader
from equity_risk_engine.application.local_mvp_analysis import (
    LOCAL_MVP_COMPLETE_ORIGIN_COUNT,
    LOCAL_MVP_ESTIMATION_RETURN_COUNT,
    LOCAL_MVP_INTEGRATION_ID,
    LOCAL_MVP_PRICE_SESSION_COUNT,
    LOCAL_MVP_ROOT_SEED,
    LocalMvpAcquisition,
    LocalMvpFullRiskBuild,
    _snapshot_subset,
    build_local_mvp_current_risk,
    plan_local_mvp_market_data,
    provider_policy,
)
from equity_risk_engine.application.retail_results import (
    RetailResultContextInput,
    calculate_and_seal_retail_results,
)
from equity_risk_engine.application.vertical_slice import ResolvedPortfolioIntent
from equity_risk_engine.backtesting.contracts import (
    HISTORICAL_REPLAY_REASON_CODE,
    ONE_SESSION_CONFIDENCE_LEVELS,
    TEN_SESSION_CONFIDENCE_LEVELS,
    BacktestRowState,
    BacktestScoreId,
    EvaluationDisposition,
    ForecastIdentity,
    ForecastStatus,
    ForecastTimingMode,
    ForecastTimingTruth,
    ObservationIdentity,
    RealizationIdentity,
    RealizationStatus,
)
from equity_risk_engine.backtesting.evaluation import (
    BacktestEvaluationResult,
    BacktestEvaluationSnapshot,
    BacktestTerminalEvidence,
    EvaluationObservation,
    EvaluationResultTable,
    EvaluationResultTableName,
    EvidencePresentationInputs,
    ForecastEvaluationSource,
    RealizationEvaluationSource,
    TenSessionEvidenceSlice,
    TenSessionObservationMetrics,
    build_evaluation_observation_table,
    calculate_backtest_evaluation_result,
)
from equity_risk_engine.backtesting.governance import (
    EXTERNAL_CONTROL_ORDER,
    AuditVerdict,
    CandidateControlAttestation,
    CandidateControlEvidence,
    ControlAttestationIssuer,
    ControlAttestationOutcome,
    ExternalControlKind,
    IndependentAuditAttestation,
    SourceBaselineAttestation,
    assess_all_candidates,
    create_holdout_draft,
    lock_holdout,
    open_and_spend_holdout,
)
from equity_risk_engine.backtesting.local_mvp import build_local_mvp_backtest
from equity_risk_engine.backtesting.one_session import (
    ExpectedTargetSession,
    OneSessionRowInput,
    OneSessionRowMetrics,
    OneSessionSeries,
    PairedScorePlan,
    SpyRegimeAssignment,
    build_rolling_views,
    compare_paired_scores,
    evaluate_one_session_row,
    summarize_one_session,
    summarize_regimes,
)
from equity_risk_engine.backtesting.overlap import (
    TenSessionModelScores,
    TenSessionOriginVector,
    partition_ten_session_segments,
)
from equity_risk_engine.backtesting.protocol import (
    BacktestProtocolGraph,
    BacktestProtocolLockSpec,
    ForecastOriginLineage,
    PairedComparisonSpec,
    build_backtest_protocol,
    build_forecast_child_plans,
    draft_backtest_protocol,
)
from equity_risk_engine.backtesting.realizations import calculate_retail_realization_child
from equity_risk_engine.data.returns import (
    AlignedReturnHistory,
    AlignedReturnRow,
    DerivedReturnObservation,
)
from equity_risk_engine.data.snapshots import (
    MarketPriceObservation,
    MarketSnapshot,
    RetailPortfolioSnapshot,
    SourceVintage,
)
from equity_risk_engine.domain.calculation import (
    AttemptEvent,
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_VERSION,
    USEquitiesCalendar,
    parse_aware_instant,
)
from equity_risk_engine.domain.portfolio_intent import RetailPortfolioIntent, RetailWeightRow
from equity_risk_engine.domain.provenance import HistoryOrigin, HistoryProvenance
from equity_risk_engine.domain.quantity_portfolio import QuantityInstrumentType
from equity_risk_engine.domain.vocabulary import (
    AttemptStatus,
    FailureCode,
    FindingCode,
    HistoricalMode,
    PortfolioMode,
    ResultAvailability,
)
from equity_risk_engine.models.contracts import (
    ONE_SESSION_ES_CONFIDENCES,
    ONE_SESSION_VAR_CONFIDENCES,
    EvaluationMethod,
    Horizon,
    ModelDescriptor,
    ModelEvaluationRequest,
    ModelFamily,
    OutputDiscriminant,
    StorageProfile,
)
from equity_risk_engine.models.delta_normal import DeltaNormalModel
from equity_risk_engine.models.fit_lineage import assemble_model_fit_request
from equity_risk_engine.persistence.advanced_risk_artifacts import (
    build_advanced_risk_sealed_package,
)
from equity_risk_engine.persistence.backtest_artifacts import (
    BacktestPackageDependencies,
    BacktestTable,
    backtest_table_logical_digest,
    build_backtest_evaluation_sealed_package,
    build_backtest_evidence_sealed_package,
    build_backtest_forecast_sealed_package,
    build_backtest_promotion_assessment_sealed_package,
    build_backtest_protocol_sealed_package,
    build_backtest_realization_sealed_package,
    build_backtest_table,
    exact_sealed_package_reference,
    validate_backtest_graph,
    validate_backtest_package,
    validated_backtest_package_reference,
)
from equity_risk_engine.persistence.contracts import (
    ATTEMPT_MANIFEST_PATH,
    CALCULATION_MANIFEST_PATH,
    CHECKSUM_MANIFEST_PATH,
    SEAL_PATH,
    ArtifactFile,
    SealedPackage,
    build_sealed_package,
    read_sealed_artifact,
    read_sealed_calculation,
    validate_sealed_package,
)
from equity_risk_engine.persistence.retail_results import validate_retail_result_package
from equity_risk_engine.presentation.joined_dashboard import PersistenceJoinedBacktestReader
from equity_risk_engine.reporting.joined_reviewer_report import (
    JOINED_REPORT_CONTEXT_PATH,
    JOINED_REPORT_HTML_PATH,
    JOINED_REPORT_RECONCILIATION_PATH,
    DeterministicJoinedReviewerReportRenderer,
    validate_joined_reviewer_report,
)
from equity_risk_engine.risk.retail_analytics import RetailReturnPanel
from equity_risk_engine.testing.m4_reference_artifacts import (
    _analytical_evaluation_artifact,
    _fit_artifact,
)
from equity_risk_engine.valuation.analytical import AnalyticalExposureInput
from equity_risk_engine.valuation.retail import (
    HPL_1D_POLICY_ID,
    TOTAL_RETURN_10D_POLICY_ID,
    build_retail_valuation_origin,
)

RELEASE_REFERENCE_EVIDENCE_V1: Final = "RELEASE_REFERENCE_EVIDENCE_V1"
RELEASE_REFERENCE_FIXTURE_V1: Final = "RELEASE_REFERENCE_FIXTURE_V1"
RELEASE_REFERENCE_ARCHIVE_V1: Final = "RELEASE_REFERENCE_ARCHIVE_V1"

_PROTOCOL_AT: Final = datetime(2026, 8, 14, 20, 0, tzinfo=UTC)
_FORECAST_AT: Final = datetime(2026, 7, 30, 20, 0, tzinfo=UTC)
_EVALUATION_AT: Final = datetime(2026, 8, 14, 21, 0, tzinfo=UTC)
_EVIDENCE_AT: Final = datetime(2026, 8, 14, 22, 0, tzinfo=UTC)
_CODE_SOURCE_ID: Final = "release-reference-sealed-graph-v1"
_CONFIGURATION_ID: Final = "release-reference-sealed-graph-v1"
_VINTAGE_DOMAIN_ID: Final = "sha256-" + "b" * 64
_PORTFOLIO_SNAPSHOT_ID: Final = "sha256-" + "c" * 64
_MARKET_SNAPSHOT_ID: Final = "sha256-" + "d" * 64
_RETURN_SNAPSHOT_ID: Final = "sha256-" + "e" * 64

_SHA256_PREFIX: Final = "sha256-"
_PACKAGE_ROLES: Final = (
    "CURRENT_RISK",
    "PROTOCOL",
    "FORECAST",
    "REALIZATION",
    "EVALUATION",
    "TERMINAL_EVIDENCE",
    "PROMOTION_ASSESSMENT_INPUT",
    "JOINED_V2_REPORT",
)
_REFERENCE_ROLE_COUNTS: Final = {
    "CURRENT_RISK": 1,
    "PROTOCOL": 1,
    "FORECAST": 246,
    "REALIZATION": 82,
    "EVALUATION": 1,
    "TERMINAL_EVIDENCE": 1,
    "PROMOTION_ASSESSMENT_INPUT": 1,
    "JOINED_V2_REPORT": 1,
}
_REFERENCE_CARDINALITIES: Final = {
    "origin_count": 41,
    "schedule_row_count": 82,
    "forecast_package_count": 246,
    "realization_package_count": 82,
    "included_observation_count": 656,
    "complete_ten_session_origin_count": 41,
    "short_segment_exclusion_count": 0,
    "current_risk_source_cell_count": 174,
    "backtest_source_cell_count": 256,
    "package_record_count": 334,
    "promotion_state_count": 6,
    "source_cell_count": 430,
}
_REFERENCE_ARCHIVE_MAX_BYTES: Final = 256 * 1024 * 1024
_REFERENCE_ARCHIVE_MAX_DECODED_BYTES: Final = 192 * 1024 * 1024
_REFERENCE_ARCHIVE_MAX_ARTIFACT_BYTES: Final = 64 * 1024 * 1024
_REFERENCE_ARCHIVE_MAX_FILES_PER_PACKAGE: Final = 8192
_REFERENCE_ARCHIVE_RESERVED_PATHS: Final = frozenset(
    {
        CALCULATION_MANIFEST_PATH,
        ATTEMPT_MANIFEST_PATH,
        CHECKSUM_MANIFEST_PATH,
        SEAL_PATH,
    }
)


class ReleaseReferenceError(ValueError):
    """Stable fail-closed reference-evidence error."""

    __slots__ = ("code", "field")

    def __init__(self, code: str, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> ReleaseReferenceError:
    return ReleaseReferenceError(code, field=field)


def _digest_bytes(content: bytes) -> str:
    return f"{_SHA256_PREFIX}{sha256(content).hexdigest()}"


def _digest(value: object, *, field: str) -> str:
    if (
        type(value) is not str
        or not value.startswith(_SHA256_PREFIX)
        or len(value) != 71
        or any(character not in "0123456789abcdef" for character in value[7:])
    ):
        raise _error("RELEASE_REFERENCE_DIGEST_INVALID", field)
    return value


def _text(value: object, *, field: str) -> str:
    if (
        type(value) is not str
        or not value
        or len(value) > 500
        or "\x00" in value
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
    ):
        raise _error("RELEASE_REFERENCE_TEXT_INVALID", field)
    return value


def _safe_path(value: object, *, field: str) -> str:
    checked = _text(value, field=field)
    path = PurePosixPath(checked)
    if (
        path.is_absolute()
        or path.as_posix() != checked
        or "\\" in checked
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise _error("RELEASE_REFERENCE_PATH_INVALID", field)
    return checked


def _sorted_unique_text(value: object, *, field: str) -> tuple[str, ...]:
    if type(value) not in {tuple, list}:
        raise _error("RELEASE_REFERENCE_INVENTORY_INVALID", field)
    checked = tuple(
        _text(item, field=field) for item in cast(tuple[object, ...] | list[object], value)
    )
    if checked != tuple(sorted(set(checked))):
        raise _error("RELEASE_REFERENCE_INVENTORY_INVALID", field)
    return checked


@dataclass(frozen=True, slots=True, init=False)
class ReferenceLineage:
    """Exact code, lock, configuration, fixture, command, and environment lineage."""

    code_source_id: str
    code_source_digest: str
    dependency_lock_id: str
    dependency_lock_digest: str
    configuration_id: str
    configuration_digest: str
    fixture_id: str
    fixture_digest: str
    command_id: str
    command_digest: str
    environment_class: str
    numerical_profile_id: str
    lineage_id: str

    def __init__(
        self,
        *,
        code_source_id: object,
        code_source_digest: object,
        dependency_lock_id: object,
        dependency_lock_digest: object,
        configuration_id: object,
        configuration_digest: object,
        fixture_id: object,
        fixture_digest: object,
        command_id: object,
        command_digest: object,
        environment_class: object,
        numerical_profile_id: object,
    ) -> None:
        values = {
            "code_source_id": _text(code_source_id, field="code_source_id"),
            "code_source_digest": _digest(code_source_digest, field="code_source_digest"),
            "dependency_lock_id": _text(dependency_lock_id, field="dependency_lock_id"),
            "dependency_lock_digest": _digest(
                dependency_lock_digest,
                field="dependency_lock_digest",
            ),
            "configuration_id": _text(configuration_id, field="configuration_id"),
            "configuration_digest": _digest(
                configuration_digest,
                field="configuration_digest",
            ),
            "fixture_id": _text(fixture_id, field="fixture_id"),
            "fixture_digest": _digest(fixture_digest, field="fixture_digest"),
            "command_id": _text(command_id, field="command_id"),
            "command_digest": _digest(command_digest, field="command_digest"),
            "environment_class": _text(environment_class, field="environment_class"),
            "numerical_profile_id": _text(
                numerical_profile_id,
                field="numerical_profile_id",
            ),
        }
        for field, item in values.items():
            object.__setattr__(self, field, item)
        object.__setattr__(self, "lineage_id", canonical_sha256_id(values))

    def canonical_payload(self) -> dict[str, object]:
        payload = {
            "code_source_digest": self.code_source_digest,
            "code_source_id": self.code_source_id,
            "command_digest": self.command_digest,
            "command_id": self.command_id,
            "configuration_digest": self.configuration_digest,
            "configuration_id": self.configuration_id,
            "dependency_lock_digest": self.dependency_lock_digest,
            "dependency_lock_id": self.dependency_lock_id,
            "environment_class": self.environment_class,
            "fixture_digest": self.fixture_digest,
            "fixture_id": self.fixture_id,
            "numerical_profile_id": self.numerical_profile_id,
        }
        if canonical_sha256_id(payload) != self.lineage_id:
            raise _error("RELEASE_REFERENCE_LINEAGE_TAMPERED", "lineage_id")
        return {"lineage_id": self.lineage_id, **payload}


@dataclass(frozen=True, slots=True, init=False)
class ReferencePackageRecord:
    """Exact closed identity, file, checksum, seal, and schema inventory for one node."""

    role: str
    run_type: str
    calculation_id: str
    attempt_id: str
    attempt_status: str
    calculation_manifest_digest: str
    attempt_manifest_digest: str
    checksum_manifest_digest: str
    seal_digest: str
    package_logical_digest: str
    file_inventory: tuple[tuple[str, str, int], ...]
    file_inventory_id: str
    schema_inventory: tuple[tuple[str, str], ...]
    package_record_id: str

    def __init__(self, role: object, package: object) -> None:
        checked_role = _text(role, field="package.role")
        if checked_role not in _PACKAGE_ROLES or type(package) is not SealedPackage:
            raise _error("RELEASE_REFERENCE_PACKAGE_INVALID", "package")
        checked = validate_sealed_package(package)
        calculation = read_sealed_calculation(checked)
        files = tuple(
            sorted(
                (
                    _safe_path(row.relative_path, field="package.file_path"),
                    _digest_bytes(row.content),
                    len(row.content),
                )
                for row in checked.files
            )
        )
        if len({row[0] for row in files}) != len(files):
            raise _error("RELEASE_REFERENCE_FILE_DUPLICATE", "file_inventory")
        schemas = tuple(checked.schema_catalog)
        file_inventory_id = canonical_sha256_id(
            [{"digest": digest, "path": path, "size_bytes": size} for path, digest, size in files]
        )
        seal_digest = _digest_bytes(read_sealed_artifact(checked, SEAL_PATH))
        payload = {
            "attempt_id": checked.attempt_id,
            "attempt_manifest_digest": checked.attempt_manifest_hash,
            "attempt_status": checked.attempt_status.value,
            "calculation_id": checked.calculation_id,
            "calculation_manifest_digest": checked.calculation_manifest_hash,
            "checksum_manifest_digest": checked.checksum_manifest_hash,
            "file_inventory_id": file_inventory_id,
            "package_logical_digest": canonical_sha256_id(
                {
                    "files": [
                        {"digest": digest, "path": path, "size_bytes": size}
                        for path, digest, size in files
                    ],
                    "schemas": [
                        {"schema_name": name, "schema_version": version}
                        for name, version in schemas
                    ],
                }
            ),
            "role": checked_role,
            "run_type": calculation.run_type.value,
            "schema_inventory": [
                {"schema_name": name, "schema_version": version} for name, version in schemas
            ],
            "seal_digest": seal_digest,
        }
        for field, item in (
            ("role", checked_role),
            ("run_type", calculation.run_type.value),
            ("calculation_id", checked.calculation_id),
            ("attempt_id", checked.attempt_id),
            ("attempt_status", checked.attempt_status.value),
            ("calculation_manifest_digest", checked.calculation_manifest_hash),
            ("attempt_manifest_digest", checked.attempt_manifest_hash),
            ("checksum_manifest_digest", checked.checksum_manifest_hash),
            ("seal_digest", seal_digest),
            ("package_logical_digest", payload["package_logical_digest"]),
            ("file_inventory", files),
            ("file_inventory_id", file_inventory_id),
            ("schema_inventory", schemas),
            ("package_record_id", canonical_sha256_id(payload)),
        ):
            object.__setattr__(self, field, item)

    def identity_payload(self) -> dict[str, object]:
        return {
            "attempt_id": self.attempt_id,
            "attempt_manifest_digest": self.attempt_manifest_digest,
            "attempt_status": self.attempt_status,
            "calculation_id": self.calculation_id,
            "calculation_manifest_digest": self.calculation_manifest_digest,
            "checksum_manifest_digest": self.checksum_manifest_digest,
            "file_inventory_id": self.file_inventory_id,
            "package_logical_digest": self.package_logical_digest,
            "role": self.role,
            "run_type": self.run_type,
            "schema_inventory": [
                {"schema_name": name, "schema_version": version}
                for name, version in self.schema_inventory
            ],
            "seal_digest": self.seal_digest,
        }

    def canonical_payload(self) -> dict[str, object]:
        files = [
            {"digest": digest, "path": path, "size_bytes": size}
            for path, digest, size in self.file_inventory
        ]
        if (
            canonical_sha256_id(files) != self.file_inventory_id
            or canonical_sha256_id(self.identity_payload()) != self.package_record_id
        ):
            raise _error("RELEASE_REFERENCE_PACKAGE_TAMPERED", "package_record_id")
        return {
            "package_record_id": self.package_record_id,
            **self.identity_payload(),
            "file_inventory": files,
        }

    def validate_package(self, package: object) -> None:
        observed = ReferencePackageRecord(self.role, package)
        if observed != self:
            raise _error("RELEASE_REFERENCE_PACKAGE_MISMATCH", self.role)


@dataclass(frozen=True, slots=True, init=False)
class ReferenceSourceCell:
    """One report element bound to one exact source locator and retained value."""

    report_element_id: str
    source_alias: str
    source_relative_path: str
    source_schema_name: str
    source_schema_version: str
    source_primary_key_digest: str
    source_field: str
    raw_value_digest: str
    display_value_digest: str
    format_policy_id: str
    source_cell_id: str

    def __init__(self, row: object) -> None:
        if not isinstance(row, Mapping):
            raise _error("RELEASE_REFERENCE_SOURCE_CELL_INVALID", "row")
        raw = cast(Mapping[str, object], row)
        expected = {
            "display_value",
            "format_policy_id",
            "raw_value",
            "report_element_id",
            "source_alias",
            "source_field",
            "source_primary_key",
            "source_relative_path",
            "source_schema_name",
            "source_schema_version",
        }
        if set(raw) != expected or raw.get("source_alias") not in {"CURRENT_RISK", "BACKTEST"}:
            raise _error("RELEASE_REFERENCE_SOURCE_CELL_INVALID", "row")
        primary_key = raw["source_primary_key"]
        if type(primary_key) is not dict or not primary_key:
            raise _error("RELEASE_REFERENCE_SOURCE_CELL_INVALID", "source_primary_key")
        values = {
            "display_value_digest": canonical_sha256_id(raw["display_value"]),
            "format_policy_id": _text(raw["format_policy_id"], field="format_policy_id"),
            "raw_value_digest": canonical_sha256_id(raw["raw_value"]),
            "report_element_id": _text(raw["report_element_id"], field="report_element_id"),
            "source_alias": cast(str, raw["source_alias"]),
            "source_field": _text(raw["source_field"], field="source_field"),
            "source_primary_key_digest": canonical_sha256_id(primary_key),
            "source_relative_path": _safe_path(
                raw["source_relative_path"],
                field="source_relative_path",
            ),
            "source_schema_name": _text(
                raw["source_schema_name"],
                field="source_schema_name",
            ),
            "source_schema_version": _text(
                raw["source_schema_version"],
                field="source_schema_version",
            ),
        }
        for field, item in values.items():
            object.__setattr__(self, field, item)
        object.__setattr__(self, "source_cell_id", canonical_sha256_id(values))

    def canonical_payload(self) -> dict[str, object]:
        payload = {
            "display_value_digest": self.display_value_digest,
            "format_policy_id": self.format_policy_id,
            "raw_value_digest": self.raw_value_digest,
            "report_element_id": self.report_element_id,
            "source_alias": self.source_alias,
            "source_field": self.source_field,
            "source_primary_key_digest": self.source_primary_key_digest,
            "source_relative_path": self.source_relative_path,
            "source_schema_name": self.source_schema_name,
            "source_schema_version": self.source_schema_version,
        }
        if canonical_sha256_id(payload) != self.source_cell_id:
            raise _error("RELEASE_REFERENCE_SOURCE_CELL_TAMPERED", "source_cell_id")
        return {"source_cell_id": self.source_cell_id, **payload}


def _package_logical_digest(package: SealedPackage) -> str:
    files = tuple(
        sorted(
            (
                {
                    "digest": _digest_bytes(row.content),
                    "path": row.relative_path,
                    "size_bytes": len(row.content),
                }
                for row in package.files
            ),
            key=lambda row: cast(str, row["path"]),
        )
    )
    return canonical_sha256_id(
        {
            "files": files,
            "schemas": [
                {"schema_name": name, "schema_version": version}
                for name, version in package.schema_catalog
            ],
        }
    )


_CURRENT_SESSION: Final = date(2026, 7, 30)
_CURRENT_AVAILABLE_AT: Final = datetime(2026, 7, 30, 20, 15, tzinfo=UTC)
_CURRENT_ISSUED_AT: Final = datetime(2026, 7, 30, 20, 20, tzinfo=UTC)
_CURRENT_ATTEMPT_ID: Final = "70000000-0000-4000-8000-000000000001"
_PORTFOLIO_AMOUNT: Final = Decimal("1000")
_SECURITY_IDS: Final = ("SECURITY-AAA", "SECURITY-BBB")
_RISK_FACTOR_IDS: Final = _SECURITY_IDS
_HOLDING_RETURN_PATTERNS: Final = (
    (-0.008, -0.003, 0.002, 0.007, 0.004, -0.005, 0.001),
    (0.005, -0.007, 0.003, -0.001, 0.008, -0.004, 0.002),
)
_BENCHMARK_RETURN_PATTERN: Final = (-0.004, -0.002, 0.001, 0.004, 0.003, -0.003, 0.002)

_PRODUCTION_FIXTURE_AVAILABLE_AT: Final = datetime(2026, 8, 15, 0, 16, tzinfo=UTC)
_PRODUCTION_FIXTURE_ISSUED_AT: Final = datetime(2026, 8, 15, 0, 17, tzinfo=UTC)
_PRODUCTION_FIXTURE_EFFECTIVE_FROM: Final = date(2000, 1, 3)
_PRODUCTION_FIXTURE_EFFECTIVE_TO: Final = date(2100, 12, 31)
_PRODUCTION_FIXTURE_SELECTION_POLICY_ID: Final = "SYNTHETIC_RELEASE_REFERENCE_SELECTION_V2"
_PRODUCTION_FIXTURE_ENDPOINT_SCHEMA_VERSION: Final = "TIINGO_OPENFIGI_WIRE_V1"
_PRODUCTION_FIXTURE_SECURITIES: Final = (
    (
        "AAPL",
        "Synthetic Apple Common Stock",
        "NASDAQ",
        QuantityInstrumentType.EQUITY,
        "FIG000000001",
        "CMP000000001",
        "SHR000000001",
    ),
    (
        "MSFT",
        "Synthetic Microsoft Common Stock",
        "NASDAQ",
        QuantityInstrumentType.EQUITY,
        "FIG000000002",
        "CMP000000002",
        "SHR000000002",
    ),
)
_PRODUCTION_FIXTURE_BENCHMARK: Final = (
    "SPY",
    "Synthetic Broad Market Benchmark",
    "NYSE ARCA",
    QuantityInstrumentType.ETF,
    "BBG000BDTBL9",
    "BBG000BDTBL9",
    "BBG001S5N8V8",
)


class _ReferenceNoNetworkClient:
    """Fail if the directly constructed synthetic fixture reaches a provider."""

    def call(self, *_args: object, **_kwargs: object) -> Any:
        raise AssertionError("release reference fixture must not perform provider calls")


def _unavailable_reference_provider_token() -> str:
    raise AssertionError("release reference fixture must not request provider credentials")


def _production_resolution_record(
    *,
    source_intent_id: str,
    ticker: str,
    security_name: str,
    exchange: str,
    instrument_type: QuantityInstrumentType,
    figi: str,
    composite_figi: str,
    share_class_figi: str,
) -> ProviderResolutionRecord:
    endpoint_specs = (
        (
            "OPENFIGI_V3_MAPPING",
            (
                ("composite_figi", composite_figi),
                ("figi", figi),
                ("share_class_figi", share_class_figi),
            ),
        ),
        (
            "TIINGO_EOD_V1_CATALOG",
            (
                ("currency", "USD"),
                ("effective_from", _PRODUCTION_FIXTURE_EFFECTIVE_FROM.isoformat()),
                ("effective_to", _PRODUCTION_FIXTURE_EFFECTIVE_TO.isoformat()),
                ("exchange", exchange),
                ("ticker", ticker),
            ),
        ),
        (
            "TIINGO_EOD_V1_METADATA",
            (
                ("effective_from", _PRODUCTION_FIXTURE_EFFECTIVE_FROM.isoformat()),
                ("effective_to", _PRODUCTION_FIXTURE_EFFECTIVE_TO.isoformat()),
                ("exchange", exchange),
                ("name", security_name),
                ("ticker", ticker),
            ),
        ),
    )
    endpoints = tuple(
        ResolutionEndpointEvidence(
            endpoint_id=endpoint_id,
            endpoint_schema_version=_PRODUCTION_FIXTURE_ENDPOINT_SCHEMA_VERSION,
            retrieval_instant=_PRODUCTION_FIXTURE_AVAILABLE_AT,
            response_digest=canonical_sha256_id(
                {
                    "endpoint_id": endpoint_id,
                    "fixture_id": RELEASE_REFERENCE_FIXTURE_V1,
                    "ticker": ticker,
                }
            ),
            accepted_values=accepted_values,
        )
        for endpoint_id, accepted_values in endpoint_specs
    )
    sources = (
        ResolutionSourceEvidence(
            source_id="OPENFIGI_V3_MAPPING",
            source_version="OPENFIGI_V3",
            endpoint_schema_version=_PRODUCTION_FIXTURE_ENDPOINT_SCHEMA_VERSION,
            retrieval_instant=_PRODUCTION_FIXTURE_AVAILABLE_AT,
            response_digest=endpoints[0].response_digest,
            endpoint_evidence=(endpoints[0],),
        ),
        ResolutionSourceEvidence(
            source_id="TIINGO_EOD_V1_METADATA_CATALOG",
            source_version="TIINGO_EOD_V1",
            endpoint_schema_version=_PRODUCTION_FIXTURE_ENDPOINT_SCHEMA_VERSION,
            retrieval_instant=_PRODUCTION_FIXTURE_AVAILABLE_AT,
            response_digest=canonical_sha256_id([row.canonical_payload() for row in endpoints[1:]]),
            endpoint_evidence=endpoints[1:],
        ),
    )
    return ProviderResolutionRecord(
        provider="TIINGO_EOD_V1",
        provider_policy_id="TIINGO_EOD_V1",
        resolution_policy_version=provider_policy().resolution_policy_version,
        user_ticker=ticker,
        lookup_ticker=ticker,
        provider_symbol=ticker,
        stable_provider_identifier=composite_figi,
        exchange=exchange,
        currency="USD",
        instrument_type=instrument_type,
        active=True,
        security_name=security_name,
        effective_from=_PRODUCTION_FIXTURE_EFFECTIVE_FROM,
        effective_to=_PRODUCTION_FIXTURE_EFFECTIVE_TO,
        retrieval_instant=_PRODUCTION_FIXTURE_AVAILABLE_AT,
        response_digest=canonical_sha256_id([row.canonical_payload() for row in sources]),
        security_id=f"OPENFIGI:{composite_figi}",
        provider_resolution_id=f"release-reference-{ticker.lower()}-v2",
        source_intent_id=source_intent_id,
        finding_codes=(),
        source_evidence=sources,
        figi=figi,
        composite_figi=composite_figi,
        share_class_figi=share_class_figi,
    )


def _production_fixture_normal(key: str) -> float:
    digest = sha256(key.encode("ascii")).digest()
    denominator = float(2**64 + 1)
    first = (int.from_bytes(digest[:8], "big") + 1) / denominator
    second = (int.from_bytes(digest[8:16], "big") + 1) / denominator
    return math.sqrt(-2.0 * math.log(first)) * math.cos(2.0 * math.pi * second)


def _production_fixture_daily_log_return(ticker: str, session: date) -> float:
    ordinal = session.toordinal()
    common = _production_fixture_normal(f"COMMON|{session.isoformat()}")
    specific = _production_fixture_normal(f"{ticker}|{session.isoformat()}")
    volatility = 0.006 + 0.004 * (1.0 + math.sin(ordinal * 0.031))
    beta = 0.72 if ticker == "SPY" else 0.58
    return 0.0002 + volatility * (beta * common + math.sqrt(1.0 - beta**2) * specific)


def _production_market_snapshot(
    records: tuple[ProviderResolutionRecord, ...],
    *,
    sessions: tuple[date, ...],
    vintage_id: str,
) -> MarketSnapshot:
    prices: list[MarketPriceObservation] = []
    for record in records:
        prior = 80.0 + float(sum(ord(character) for character in record.provider_symbol) % 40)
        for index, session in enumerate(sessions):
            if index > 0:
                prior *= math.exp(
                    _production_fixture_daily_log_return(record.provider_symbol, session)
                )
            close = Decimal(f"{prior:.8f}")
            prices.append(
                MarketPriceObservation(
                    security_id=record.security_id,
                    trading_date=session,
                    close=close,
                    adjusted_close=close,
                    currency="USD",
                    source="TIINGO_EOD_V1",
                    ingestion_timestamp=_PRODUCTION_FIXTURE_AVAILABLE_AT,
                    available_at=_PRODUCTION_FIXTURE_AVAILABLE_AT,
                    data_vintage_id=vintage_id,
                    source_revision_id=canonical_sha256_id(
                        {
                            "fixture_id": RELEASE_REFERENCE_FIXTURE_V1,
                            "security_id": record.security_id,
                            "session": session,
                            "vintage_id": vintage_id,
                        }
                    ),
                )
            )
    provenance = HistoryProvenance(
        historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        vintage_available_at=_PRODUCTION_FIXTURE_AVAILABLE_AT,
        forecast_issued_at=_PRODUCTION_FIXTURE_ISSUED_AT,
    )
    return MarketSnapshot(
        market_data_cutoff=USEquitiesCalendar().session(sessions[-1]).close_at,
        provenance=provenance,
        calendar_id=US_EQUITIES_CALENDAR_ID,
        calendar_version=US_EQUITIES_CALENDAR_VERSION,
        selection_policy_version=_PRODUCTION_FIXTURE_SELECTION_POLICY_ID,
        price_observations=tuple(prices),
        corporate_actions=(),
        source_vintages=(
            SourceVintage(
                data_vintage_id=vintage_id,
                source="TIINGO_EOD_V1",
                history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
                available_at=_PRODUCTION_FIXTURE_AVAILABLE_AT,
                canonical_table_digest=canonical_sha256_id(
                    [row.canonical_payload() for row in prices]
                ),
            ),
        ),
    )


def _production_cache_entry(
    *,
    acquisition_request_id: str,
    security_scope_id: str,
    snapshot_id: str,
    snapshot_session_date: date,
    market_data_cutoff: datetime,
    cache_manifest_digest: str,
) -> SealedSnapshotCacheEntry:
    return SealedSnapshotCacheEntry(
        snapshot_id=snapshot_id,
        acquisition_request_id=acquisition_request_id,
        acquisition_attempt_id="release-reference-acquisition-v2",
        provider_policy_id="TIINGO_EOD_V1",
        provider="TIINGO_EOD_V1",
        freshness_policy_version=TIINGO_EOD_FINALIZED_SESSION_POLICY_ID,
        cutoff_policy_id=TIINGO_EOD_FINALIZED_SESSION_POLICY_ID,
        calendar_id=US_EQUITIES_CALENDAR_ID,
        calendar_version=US_EQUITIES_CALENDAR_VERSION,
        security_scope_id=security_scope_id,
        snapshot_session_date=snapshot_session_date,
        market_data_cutoff=market_data_cutoff,
        retrieval_instant=_PRODUCTION_FIXTURE_AVAILABLE_AT,
        price_provider="TIINGO_EOD_V1",
        corporate_action_provider="TIINGO_EOD_V1",
        complete=True,
        valid=True,
        sealed=True,
        cache_manifest_digest=cache_manifest_digest,
    )


@cache
def _build_production_acquisition_fixture() -> tuple[
    ResolvedPortfolioIntent,
    LocalMvpAcquisition,
]:
    """Build D165's provider-free 1,301-session production-composer input."""

    intent = RetailPortfolioIntent(
        _PORTFOLIO_AMOUNT,
        (RetailWeightRow("AAPL", "0.6"), RetailWeightRow("MSFT", "0.4")),
    )
    user_records = tuple(
        _production_resolution_record(
            source_intent_id=intent.source_intent_id,
            ticker=ticker,
            security_name=security_name,
            exchange=exchange,
            instrument_type=instrument_type,
            figi=figi,
            composite_figi=composite_figi,
            share_class_figi=share_class_figi,
        )
        for (
            ticker,
            security_name,
            exchange,
            instrument_type,
            figi,
            composite_figi,
            share_class_figi,
        ) in _PRODUCTION_FIXTURE_SECURITIES
    )
    resolved = ResolvedPortfolioIntent(intent, user_records)
    benchmark = _production_resolution_record(
        source_intent_id=intent.source_intent_id,
        ticker=_PRODUCTION_FIXTURE_BENCHMARK[0],
        security_name=_PRODUCTION_FIXTURE_BENCHMARK[1],
        exchange=_PRODUCTION_FIXTURE_BENCHMARK[2],
        instrument_type=_PRODUCTION_FIXTURE_BENCHMARK[3],
        figi=_PRODUCTION_FIXTURE_BENCHMARK[4],
        composite_figi=_PRODUCTION_FIXTURE_BENCHMARK[5],
        share_class_figi=_PRODUCTION_FIXTURE_BENCHMARK[6],
    )
    resolver = OpenFigiTiingoResolver(
        provider_policy(),
        cast(Any, _ReferenceNoNetworkClient()),
        _unavailable_reference_provider_token,
    )
    plan = plan_local_mvp_market_data(
        resolved=resolved,
        resolver=resolver,
        observed_at=_PRODUCTION_FIXTURE_AVAILABLE_AT,
        benchmark_resolution=benchmark,
    )
    calendar = USEquitiesCalendar()
    sessions = tuple(
        row.session_date
        for row in calendar.sessions_in_range(plan.request.start_date, plan.finalized_session)
    )
    if (
        len(sessions) != LOCAL_MVP_PRICE_SESSION_COUNT
        or len(plan.backtest_origin_sessions) != LOCAL_MVP_COMPLETE_ORIGIN_COUNT
        or sessions[LOCAL_MVP_ESTIMATION_RETURN_COUNT] != plan.backtest_origin_sessions[0]
    ):
        raise _error("RELEASE_REFERENCE_FIXTURE_INVALID", "schedule")
    user_snapshot = _production_market_snapshot(
        user_records,
        sessions=sessions,
        vintage_id="release-reference-user-prices-v2",
    )
    benchmark_snapshot = _production_market_snapshot(
        (benchmark,),
        sessions=sessions,
        vintage_id="release-reference-benchmark-prices-v2",
    )
    provider_vintage_id = canonical_sha256_id(
        {
            "benchmark_market_snapshot_id": benchmark_snapshot.market_snapshot_id,
            "fixture_id": RELEASE_REFERENCE_FIXTURE_V1,
            "user_market_snapshot_id": user_snapshot.market_snapshot_id,
        }
    )
    snapshot_payload = canonical_json_bytes(
        {
            "acquisition_request_id": plan.request.acquisition_request_id,
            "benchmark_market_snapshot_id": benchmark_snapshot.market_snapshot_id,
            "provider_vintage_id": provider_vintage_id,
            "user_market_snapshot_id": user_snapshot.market_snapshot_id,
        }
    )
    snapshot_id = _digest_bytes(snapshot_payload)
    security_scope_id = acquisition_security_scope_id(plan.request)
    draft_cache = _production_cache_entry(
        acquisition_request_id=plan.request.acquisition_request_id,
        security_scope_id=security_scope_id,
        snapshot_id=snapshot_id,
        snapshot_session_date=plan.finalized_session,
        market_data_cutoff=user_snapshot.market_data_cutoff,
        cache_manifest_digest=canonical_sha256_id(
            {"fixture_id": RELEASE_REFERENCE_FIXTURE_V1, "state": "DRAFT"}
        ),
    )
    cache_entry = _production_cache_entry(
        acquisition_request_id=plan.request.acquisition_request_id,
        security_scope_id=security_scope_id,
        snapshot_id=snapshot_id,
        snapshot_session_date=plan.finalized_session,
        market_data_cutoff=user_snapshot.market_data_cutoff,
        cache_manifest_digest=canonical_sha256_id(draft_cache._manifest_payload()),
    )
    user_ids = tuple(row.security_id for row in user_records)
    benchmark_ids = (benchmark.security_id,)
    acquisition = LocalMvpAcquisition(
        finalized_session=plan.finalized_session,
        origin_session=plan.origin_session,
        one_session_target=plan.one_session_target,
        backtest_origin_sessions=plan.backtest_origin_sessions,
        backtest_one_session_targets=plan.backtest_one_session_targets,
        backtest_ten_session_targets=plan.backtest_ten_session_targets,
        user_resolution_records=user_records,
        benchmark_resolution=benchmark,
        user_current_snapshot=user_snapshot,
        benchmark_current_snapshot=benchmark_snapshot,
        user_origin_snapshot=_snapshot_subset(
            user_snapshot,
            security_ids=user_ids,
            cutoff_session=plan.origin_session,
        ),
        benchmark_origin_snapshot=_snapshot_subset(
            benchmark_snapshot,
            security_ids=benchmark_ids,
            cutoff_session=plan.origin_session,
        ),
        user_one_session_snapshot=_snapshot_subset(
            user_snapshot,
            security_ids=user_ids,
            cutoff_session=plan.one_session_target,
        ),
        user_ten_session_snapshot=_snapshot_subset(
            user_snapshot,
            security_ids=user_ids,
            cutoff_session=plan.backtest_ten_session_targets[-1],
        ),
        provider_vintage_id=provider_vintage_id,
        request=plan.request,
        cache_entry=cache_entry,
        snapshot_payload=snapshot_payload,
        freshness_state="FRESH_PROVIDER",
    )
    cache_entry.require_valid(snapshot_payload)
    return resolved, acquisition


@dataclass(frozen=True, slots=True)
class _CurrentRiskInputs:
    package: SealedPackage
    intent: RetailPortfolioIntent
    resolutions: tuple[ProviderResolutionRecord, ...]


def _sessions_ending(final_session: date, count: int) -> tuple[date, ...]:
    calendar = USEquitiesCalendar()
    sessions = [calendar.session(final_session).session_date]
    for _ in range(count - 1):
        sessions.append(calendar.previous_session(sessions[-1]).session_date)
    return tuple(reversed(sessions))


def _target_sessions(as_of_session: date) -> list[dict[str, object]]:
    calendar = USEquitiesCalendar()
    current = calendar.session(as_of_session)
    output: list[dict[str, object]] = []
    for step in range(1, 11):
        current = calendar.next_session(current.session_date)
        if step in {1, 10}:
            output.append(
                {
                    "horizon_sessions": step,
                    "target_session": current.session_date.isoformat(),
                }
            )
    return output


def _retail_portfolio_inputs() -> tuple[
    RetailPortfolioIntent,
    tuple[ProviderResolutionRecord, ...],
    RetailPortfolioSnapshot,
]:
    intent = RetailPortfolioIntent(
        _PORTFOLIO_AMOUNT,
        (RetailWeightRow("AAA", "0.6"), RetailWeightRow("BBB", "0.4")),
    )
    resolutions = tuple(
        ProviderResolutionRecord(
            provider="TIINGO_EOD_V1",
            provider_policy_id="TIINGO_EOD_V1",
            resolution_policy_version="SYNTHETIC_RELEASE_REFERENCE_RESOLUTION_V1",
            user_ticker=ticker,
            lookup_ticker=ticker,
            provider_symbol=ticker,
            stable_provider_identifier=f"BBG00REFERENCE{index:02d}",
            exchange="NASDAQ",
            currency="USD",
            instrument_type=QuantityInstrumentType.EQUITY,
            active=True,
            security_name=f"Synthetic {ticker} Common Stock",
            effective_from=date(2000, 1, 3),
            effective_to=date(2100, 12, 31),
            retrieval_instant=_CURRENT_AVAILABLE_AT,
            response_digest=canonical_sha256_id(
                {"fixture": RELEASE_REFERENCE_FIXTURE_V1, "resolution": ticker}
            ),
            security_id=security_id,
            provider_resolution_id=f"release-reference-resolution-{ticker.lower()}",
            source_intent_id=intent.source_intent_id,
            finding_codes=(),
        )
        for index, (ticker, security_id) in enumerate(
            zip(("AAA", "BBB"), _SECURITY_IDS, strict=True)
        )
    )
    portfolio = RetailPortfolioSnapshot(
        intent,
        resolutions,
        {security_id: Decimal("100") for security_id in _SECURITY_IDS},
    )
    return intent, resolutions, portfolio


def _history_market_snapshot(
    security_ids: tuple[str, ...],
    *,
    vintage_id: str,
) -> MarketSnapshot:
    provenance = HistoryProvenance(
        historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        vintage_available_at=_CURRENT_AVAILABLE_AT,
        forecast_issued_at=_CURRENT_ISSUED_AT,
    )
    revisions = tuple(
        canonical_sha256_id(
            {
                "fixture": RELEASE_REFERENCE_FIXTURE_V1,
                "security_id": security_id,
                "session": _CURRENT_SESSION,
                "vintage_id": vintage_id,
            }
        )
        for security_id in security_ids
    )
    return MarketSnapshot(
        market_data_cutoff=USEquitiesCalendar().session(_CURRENT_SESSION).close_at,
        provenance=provenance,
        calendar_id=US_EQUITIES_CALENDAR_ID,
        calendar_version=US_EQUITIES_CALENDAR_VERSION,
        selection_policy_version="SYNTHETIC_RELEASE_REFERENCE_SELECTION_V1",
        price_observations=tuple(
            MarketPriceObservation(
                security_id=security_id,
                trading_date=_CURRENT_SESSION,
                close=Decimal("100"),
                adjusted_close=Decimal("100"),
                currency="USD",
                source="TIINGO_EOD_V1",
                ingestion_timestamp=_CURRENT_AVAILABLE_AT,
                available_at=_CURRENT_AVAILABLE_AT,
                data_vintage_id=vintage_id,
                source_revision_id=revision,
            )
            for security_id, revision in zip(security_ids, revisions, strict=True)
        ),
        corporate_actions=(),
        source_vintages=(
            SourceVintage(
                data_vintage_id=vintage_id,
                source="TIINGO_EOD_V1",
                history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
                available_at=_CURRENT_AVAILABLE_AT,
                canonical_table_digest=canonical_sha256_id(revisions),
            ),
        ),
    )


def _aligned_history(
    security_ids: tuple[str, ...],
    *,
    vintage_id: str,
    patterns: tuple[tuple[float, ...], ...],
) -> AlignedReturnHistory:
    sessions = _sessions_ending(_CURRENT_SESSION, 750)
    calendar = USEquitiesCalendar()
    snapshot = _history_market_snapshot(security_ids, vintage_id=vintage_id)
    rows: list[AlignedReturnRow] = []
    for row_index, session in enumerate(sessions):
        start = calendar.previous_session(session).session_date
        observations = tuple(
            DerivedReturnObservation(
                security_id=security_id,
                start_date=start,
                end_date=session,
                log_return=patterns[column][row_index % len(patterns[column])],
                data_snapshot_id=snapshot.market_snapshot_id,
                start_data_vintage_id=vintage_id,
                end_data_vintage_id=vintage_id,
                start_source_revision_id=f"reference-start-{row_index:04d}-{column:02d}",
                end_source_revision_id=f"reference-end-{row_index:04d}-{column:02d}",
                start_available_at=_CURRENT_AVAILABLE_AT,
                end_available_at=_CURRENT_AVAILABLE_AT,
                quality_flags=(),
            )
            for column, security_id in enumerate(security_ids)
        )
        rows.append(AlignedReturnRow(observations, security_ids))
    return AlignedReturnHistory(
        snapshot=snapshot,
        source_vintage_ids=(vintage_id,),
        ordered_security_ids=security_ids,
        aligned_rows=tuple(rows),
        exclusions=(),
        candidate_session_count=len(rows),
        eligible_aligned_count=len(rows),
        gap_count=0,
        longest_contiguous_segment=len(rows),
    )


def _build_partial_current_risk_blueprint() -> _CurrentRiskInputs:
    intent, resolutions, portfolio = _retail_portfolio_inputs()
    holding_history = _aligned_history(
        _SECURITY_IDS,
        vintage_id="release-reference-holdings-v1",
        patterns=_HOLDING_RETURN_PATTERNS,
    )
    benchmark_history = _aligned_history(
        ("OPENFIGI:BBG000BDTBL9",),
        vintage_id="release-reference-benchmark-v1",
        patterns=(_BENCHMARK_RETURN_PATTERN,),
    )
    returns = RetailReturnPanel(holding_history, benchmark_history)
    model = DeltaNormalModel(code_source_id="release-reference-current-risk-v1")
    descriptor = model.descriptor()
    model_inventory = [
        {
            "fit_algorithm_id": descriptor.fit_algorithm_id,
            "model_configuration_id": descriptor.model_configuration_id,
            "model_id": descriptor.model_id,
            "model_semantic_version": descriptor.model_semantic_version,
            "registered_model_slug": descriptor.registered_model_slug,
        }
    ]
    evaluation_inventory = [
        {
            "evaluation_algorithm_id": "ANALYTICAL_DELTA_NORMAL_V1",
            "evaluation_method": "ANALYTICAL",
            "horizon": "ONE_US_SESSION",
            "model_id": descriptor.model_id,
        }
    ]
    targets = _target_sessions(_CURRENT_SESSION)
    calculation = CalculationIdentity(
        run_type=RunType.DAILY_RISK,
        as_of_timestamp=holding_history.market_data_cutoff,
        calculation_parameters={
            "as_of_session": _CURRENT_SESSION,
            "benchmark_market_snapshot_id": benchmark_history.source_market_snapshot_id,
            "benchmark_policy_id": "BROAD_US_EQUITY_BENCHMARK_V1",
            "benchmark_provider_vintage_id": "release-reference-benchmark-v1",
            "benchmark_resolution_id": "release-reference-spy-resolution-v1",
            "benchmark_return_snapshot_id": benchmark_history.return_snapshot_id,
            "benchmark_security_id": "OPENFIGI:BBG000BDTBL9",
            "calendar_id": US_EQUITIES_CALENDAR_ID,
            "calendar_version": US_EQUITIES_CALENDAR_VERSION,
            "evaluation_inventory": evaluation_inventory,
            "forecast_issue_time": holding_history.forecast_issued_at,
            "freshness_state": "FRESH_PROVIDER",
            "historical_mode": holding_history.historical_mode.value,
            "history_origin": holding_history.history_origin.value,
            "market_data_cutoff": holding_history.market_data_cutoff,
            "model_inventory": model_inventory,
            "ordered_risk_factor_ids": list(_RISK_FACTOR_IDS),
            "portfolio_amount": float(_PORTFOLIO_AMOUNT),
            "portfolio_mode": "STATIC_TARGET_WEIGHT_RESEARCH",
            "provider_id": "TIINGO_EOD_V1",
            "provider_policy_id": "TIINGO_EOD_V1",
            "provider_vintage_id": "release-reference-holdings-v1",
            "retail_analytics_policy_id": "RETAIL_ANALYTICS_V1",
            "retail_display_policy_id": "RETAIL_DISPLAY_POLICY_V1",
            "return_snapshot_id": holding_history.return_snapshot_id,
            "storage_profile": "FULL_DAILY_RISK",
            "target_sessions": targets,
            "target_session_policy_id": "XNYS_NEXT_SESSION_HORIZONS_V1",
        },
        code_source_id=descriptor.code_source_id,
        configuration_id=canonical_sha256_id(
            {"fixture": RELEASE_REFERENCE_FIXTURE_V1, "surface": "current-risk"}
        ),
        market_snapshot_id=holding_history.source_market_snapshot_id,
        portfolio_snapshot_id=portfolio.portfolio_snapshot_id,
    )
    request = assemble_model_fit_request(
        holding_history,
        descriptor,
        child_calculation_id=calculation.calculation_id,
        numerical_execution_profile_id="NUMERICAL_V1",
        source_hashes=(canonical_sha256_id({"fixture": RELEASE_REFERENCE_FIXTURE_V1}),),
        forecast_as_of=holding_history.market_data_cutoff,
        forecast_session=_CURRENT_SESSION,
        estimation_window_policy_id="LATEST_1250_MINIMUM_750_V1",
        data_quality_policy_id="EQUITY_RETURN_QUALITY_V1",
    )
    fit = model.fit(request)
    if fit.fitted_model is None:
        raise _error("RELEASE_REFERENCE_CURRENT_RISK_FAILED", "fit")
    fitted = fit.fitted_model
    exposure = AnalyticalExposureInput(
        portfolio_snapshot_id=portfolio.portfolio_snapshot_id,
        valuation_policy_id="RETAIL_VALUATION_ORIGIN_V1",
        currency="USD",
        current_value=float(_PORTFOLIO_AMOUNT),
        ordered_risk_factor_ids=_RISK_FACTOR_IDS,
        signed_dollar_exposures=tuple(
            float(holding.allocation_amount) for holding in portfolio.holdings
        ),
    )
    evaluation = model.evaluate(
        fitted,
        ModelEvaluationRequest(
            child_calculation_id=calculation.calculation_id,
            fitted_model_id=fitted.fitted_model_id,
            evaluation_method=EvaluationMethod.ANALYTICAL,
            horizon=Horizon.ONE_US_SESSION,
            requested_var_confidences=ONE_SESSION_VAR_CONFIDENCES,
            requested_es_confidences=ONE_SESSION_ES_CONFIDENCES,
            ordered_risk_factor_ids=_RISK_FACTOR_IDS,
            requested_output=OutputDiscriminant.ANALYTICAL_RISK,
            storage_profile=StorageProfile.FULL_DAILY_RISK,
            analytical_exposure=exposure,
        ),
        None,
    )
    if evaluation.output is None:
        raise _error("RELEASE_REFERENCE_CURRENT_RISK_FAILED", "evaluation")
    # A deliberately compact current-risk source retains the fully computed
    # delta-normal slice but truthfully records that the wider M4 model matrix is
    # absent.  The joined reference is release evidence, never a promoted runtime
    # result.
    attempt = _terminal_attempt(calculation, 60, AttemptStatus.PARTIAL)
    fit_artifact = _fit_artifact(
        fitted=fitted,
        calculation_id=calculation.calculation_id,
        attempt_id=attempt.attempt_id,
    )
    fixture_view = SimpleNamespace(
        calculation_id=calculation.calculation_id,
        analytical_exposure=exposure,
    )
    evaluation_artifact = _analytical_evaluation_artifact(
        fixture=cast(Any, fixture_view),
        fitted=fitted,
        outcome=evaluation,
        attempt_id=attempt.attempt_id,
        fit_tables=fit_artifact.tables,
    )
    m4_package = build_advanced_risk_sealed_package(
        calculation=calculation,
        attempt=attempt,
        result_envelope=FinancialResultEnvelope(
            attempt,
            {"result": "partial"},
            failure_code=FailureCode("TEN_SESSION_REQUIRED_PAIR_INCOMPLETE"),
        ),
        fits=(fit_artifact,),
        evaluations=(evaluation_artifact,),
    )
    extension = calculate_and_seal_retail_results(
        source_m4_package=m4_package,
        portfolio=portfolio,
        returns=returns,
        context_input=RetailResultContextInput(
            benchmark_provider_vintage_id="release-reference-benchmark-v1",
            benchmark_resolution_id="release-reference-spy-resolution-v1",
            capability_states=(("RETAIL_ANALYTICS", "AVAILABLE", None),),
            exclusion_codes=("NO_FEES", "NO_INTRADAY_MOVES"),
            freshness_state="FRESH_PROVIDER",
            limitation_codes=("STATIC_TARGET_WEIGHT_RESEARCH",),
            provider_vintage_id="release-reference-holdings-v1",
        ),
    )
    if extension.package.attempt_status is not AttemptStatus.PARTIAL:
        raise _error("RELEASE_REFERENCE_SOURCE_NOT_FULL", "current_risk")
    return _CurrentRiskInputs(extension.package, intent, resolutions)


def _uuid(index: int) -> str:
    return f"71000000-0000-4000-8000-{index:012x}"


def _terminal_attempt(
    calculation: CalculationIdentity,
    index: int,
    status: AttemptStatus = AttemptStatus.COMPLETED,
) -> AttemptRecord:
    created = calculation.as_of_timestamp
    attempt = AttemptRecord.create(calculation.calculation_id, _uuid(index), created)
    attempt = attempt.transition(AttemptStatus.RUNNING, created + timedelta(microseconds=1))
    return attempt.transition(status, created + timedelta(microseconds=2))


def _table(schema_name: str, rows: Sequence[Mapping[str, object]]) -> BacktestTable:
    from equity_risk_engine.backtesting.schemas import BACKTEST_TABLE_CONTRACTS

    key = BACKTEST_TABLE_CONTRACTS[schema_name].primary_key
    ordered = tuple(sorted(rows, key=lambda row: tuple(row[field] for field in key)))
    return build_backtest_table(schema_name, ordered)


def _seal_digest(package: SealedPackage) -> str:
    from hashlib import sha256

    return f"sha256-{sha256(read_sealed_artifact(package, SEAL_PATH)).hexdigest()}"


def _scope_payload(current: SealedPackage, protocol: Mapping[str, object]) -> dict[str, object]:
    extension = validate_retail_result_package(current)
    context = extension.context
    benchmark = cast(dict[str, object], context["benchmark"])
    return {
        "backtest_historical_mode": protocol["historical_mode"],
        "backtest_portfolio_mode": protocol["portfolio_mode"],
        "backtest_provider_vintage_domain_id": protocol["provider_vintage_domain_id"],
        "calendar_id": context["calendar_id"],
        "calendar_version": context["calendar_version"],
        "current_risk_benchmark_provider_vintage_id": benchmark["provider_vintage_id"],
        "current_risk_historical_mode": context["historical_mode"],
        "current_risk_portfolio_mode": context["portfolio_mode"],
        "current_risk_provider_vintage_id": context["provider_vintage_id"],
        "entered_notional": context["portfolio_amount"],
        "entered_target_weights": [
            {"security_id": row["security_id"], "weight": row["weight"]}
            for row in extension.holdings
        ],
        "ordered_risk_factor_ids": context["ordered_risk_factor_ids"],
        "ordered_security_ids": context["ordered_security_ids"],
        "portfolio_currency": "USD",
        "provider_policy_id": context["provider_policy_id"],
        "realization_policy_ids": protocol["realization_policy_ids"],
    }


def _comparison_specs() -> tuple[PairedComparisonSpec, ...]:
    return (
        PairedComparisonSpec(
            comparison_id="ONE_SESSION_FHS_VS_HS",
            horizon_sessions=1,
            confidence_level=0.975,
            score_id=BacktestScoreId.QUANTILE,
            candidate_model_family=ModelFamily.FILTERED_HISTORICAL_SIMULATION,
            candidate_evaluation_method=EvaluationMethod.DETERMINISTIC_FILTERED_HISTORICAL_1D,
            challenger_model_family=ModelFamily.HISTORICAL_SIMULATION,
            challenger_evaluation_method=EvaluationMethod.EMPIRICAL_HISTORICAL,
        ),
        PairedComparisonSpec(
            comparison_id="TEN_SESSION_FHS_VS_DIRECT_HS",
            horizon_sessions=10,
            confidence_level=0.975,
            score_id=BacktestScoreId.QUANTILE,
            candidate_model_family=ModelFamily.FILTERED_HISTORICAL_SIMULATION,
            candidate_evaluation_method=(
                EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D
            ),
            challenger_model_family=ModelFamily.HISTORICAL_SIMULATION,
            challenger_evaluation_method=EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
        ),
    )


def _build_protocol(
    current: SealedPackage,
) -> tuple[SealedPackage, dict[str, object], BacktestProtocolGraph]:
    context = validate_retail_result_package(current).context
    scope_context = {
        "historical_mode": HistoricalMode.RECONSTRUCTED_RESEARCH.value,
        "portfolio_mode": PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH.value,
        "provider_vintage_domain_id": _VINTAGE_DOMAIN_ID,
        "realization_policy_ids": [HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID],
    }
    scope_id = canonical_sha256_id(_scope_payload(current, scope_context))
    descriptors = tuple(
        ModelDescriptor(
            model_family=family,
            code_source_id=_CODE_SOURCE_ID,
            model_semantic_version=version,
        )
        for family, version in (
            (ModelFamily.DELTA_NORMAL, "1.0.0"),
            (ModelFamily.HISTORICAL_SIMULATION, "2.0.0"),
            (ModelFamily.FILTERED_HISTORICAL_SIMULATION, "2.0.0"),
            (ModelFamily.STUDENT_T, "2.0.0"),
        )
    )
    lock_spec = BacktestProtocolLockSpec(
        candidate_descriptors=descriptors,
        retail_portfolio_scope_id=scope_id,
        currency="USD",
        provider_id=context["provider_id"],
        provider_policy_id=context["provider_policy_id"],
        forecast_mode=ForecastTimingMode.HISTORICAL_REPLAY,
        numerical_execution_profile_id="NUMERICAL_V1",
        dependency_lock_id="dependency-lock",
        scoring_policy_id="D137_D138_SCORING_V1",
        bootstrap_policy_ids=(
            "BERNOULLI_PARAMETRIC_BOOTSTRAP_V1",
            "CONDITIONAL_INDEPENDENCE_PERMUTATION_V1",
            "OVERLAP_AWARE_SEGMENTED_STATIONARY_BOOTSTRAP_10D_V1",
            "STATIONARY_BOOTSTRAP_V1",
        ),
        multiplicity_policy_id="HOLM_FWER_5_PERCENT_BACKTEST_SCORE_FAMILY_V1",
        regime_policy_id="BROAD_US_EQUITY_BENCHMARK_VOLATILITY_REGIMES_V1",
        realization_policy_ids=(HPL_1D_POLICY_ID, TOTAL_RETURN_10D_POLICY_ID),
        comparison_registry=_comparison_specs(),
        accepted_limitation_codes=(),
    )
    graph = build_backtest_protocol(
        start_date=date(2026, 7, 31),
        end_date=date(2026, 7, 31),
        portfolio_mode=PortfolioMode.STATIC_TARGET_WEIGHT_RESEARCH,
        historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
        history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
        provider_vintage_domain_id=_VINTAGE_DOMAIN_ID,
        semantic_root_seed=41,
        lock_spec=lock_spec,
        locked_at=_PROTOCOL_AT,
        code_source_id=_CODE_SOURCE_ID,
        configuration_id=_CONFIGURATION_ID,
    )
    calculation = graph.calculation
    attempt = _terminal_attempt(calculation, 1)
    schedule = _table(
        "schedule",
        tuple(
            {
                "protocol_calculation_id": calculation.calculation_id,
                "horizon_sessions": row.identity.horizon_sessions,
                "expected_schedule_index": row.identity.expected_schedule_index,
                "forecast_origin_session": row.origin.forecast_origin_session,
                "target_session": row.target_session,
                "forecast_information_cutoff_at": row.origin.forecast_information_cutoff_at,
                "cohort_index": row.origin.cohort_index,
            }
            for row in graph.schedule_rows
        ),
    )
    parameters = json.loads(calculation.calculation_parameters_json)
    locked = cast(dict[str, object], parameters["lock_spec"])
    payload = {
        "backtest_contract_id": parameters["backtest_contract_id"],
        "schema_name": "backtest-protocol",
        "schema_version": "2.0",
        "protocol_calculation_id": calculation.calculation_id,
        "protocol_attempt_id": attempt.attempt_id,
        "calendar_id": parameters["calendar_id"],
        "calendar_version": parameters["calendar_version"],
        "start_target_date": parameters["start_target_date"],
        "end_target_date": parameters["end_target_date"],
        "retail_portfolio_scope_id": locked["retail_portfolio_scope_id"],
        "currency": locked["currency"],
        "portfolio_mode": parameters["portfolio_mode"],
        "historical_mode": parameters["historical_mode"],
        "history_origin": parameters["history_origin"],
        "provider_id": locked["provider_id"],
        "provider_policy_id": locked["provider_policy_id"],
        "provider_vintage_domain_id": parameters["provider_vintage_domain_id"],
        "forecast_mode": locked["forecast_mode"],
        "supported_horizons": parameters["supported_horizons"],
        "candidate_registry": locked["candidate_registry"],
        "model_failure_policy": "REQUIRE_ALL_MODELS",
        "calibration_frequency": "EVERY_FORECAST_SESSION",
        "fit_cache_policy": "EXACT_CONTENT_ADDRESSED_FIT_ONLY_V1",
        "numerical_execution_profile_id": locked["numerical_execution_profile_id"],
        "code_source_id": calculation.code_source_id,
        "configuration_id": calculation.configuration_id,
        "dependency_lock_id": locked["dependency_lock_id"],
        "root_seed": str(parameters["semantic_root_seed"]),
        "scoring_policy_id": locked["scoring_policy_id"],
        "bootstrap_policy_ids": locked["bootstrap_policy_ids"],
        "multiplicity_policy_id": locked["multiplicity_policy_id"],
        "regime_policy_id": locked["regime_policy_id"],
        "realization_policy_ids": locked["realization_policy_ids"],
        "comparison_registry": locked["comparison_registry"],
        "promotion_gate_policy_id": locked["promotion_gate_policy_id"],
        "promotion_minimum_observations": locked["promotion_minimum_observations"],
        "promotion_target_observations": locked["promotion_target_observations"],
        "accepted_limitation_codes": locked["accepted_limitation_codes"],
        "allowed_outcomes": locked["allowed_outcomes"],
        "holdout_state": parameters["holdout_state"],
        "locked_at": calculation.as_of_timestamp,
        "schedule_row_count": len(schedule.rows),
        "schedule_digest": backtest_table_logical_digest(schedule),
        "calculation_parameters": parameters,
    }
    package = build_backtest_protocol_sealed_package(
        calculation,
        attempt,
        FinancialResultEnvelope(attempt, {"protocol_available": True}),
        payload,
        schedule,
    )
    return package, payload, graph


def _risk_cells(horizon_sessions: int) -> tuple[tuple[float, str], ...]:
    if horizon_sessions == 1:
        return (
            (0.95, "VAR"),
            (0.975, "VAR"),
            (0.975, "ES"),
            (0.99, "VAR"),
            (0.99, "ES"),
        )
    return ((0.975, "VAR"), (0.975, "ES"), (0.99, "VAR"))


def _forecast_domain(protocol_id: str, candidate: Mapping[str, object]) -> dict[str, object]:
    return {
        "backtest_contract_id": "M6_BACKTEST_CONTRACT_V2",
        "evaluation_method": candidate["evaluation_method"],
        "expected_schedule_index": 0,
        "horizon_sessions": candidate["horizon_sessions"],
        "model_id": candidate["model_id"],
        "protocol_calculation_id": protocol_id,
        "schema_version": "2.0",
    }


def _build_forecasts(
    protocol: SealedPackage,
    protocol_payload: Mapping[str, object],
    protocol_graph: BacktestProtocolGraph,
) -> tuple[tuple[SealedPackage, ...], list[dict[str, object]]]:
    protocol_reference = exact_sealed_package_reference(protocol).canonical_payload()
    output: list[SealedPackage] = []
    sources: list[dict[str, object]] = []
    candidates = cast(list[dict[str, object]], protocol_payload["candidate_registry"])
    lineage = ForecastOriginLineage(
        protocol=protocol_graph,
        expected_schedule_index=0,
        timing=ForecastTimingTruth(
            mode=ForecastTimingMode.HISTORICAL_REPLAY,
            forecast_information_cutoff_at=_FORECAST_AT,
            reason_code=HISTORICAL_REPLAY_REASON_CODE,
        ),
        market_snapshot_id=_MARKET_SNAPSHOT_ID,
        portfolio_snapshot_id=_PORTFOLIO_SNAPSHOT_ID,
        return_snapshot_id=_RETURN_SNAPSHOT_ID,
        provider_vintage_domain_id=_VINTAGE_DOMAIN_ID,
        provider_vintage_available_at=_FORECAST_AT,
        latest_observation_session=date(2026, 7, 30),
        ordered_risk_factor_ids=("SECURITY-AAA",),
    )
    plans = build_forecast_child_plans(
        protocol_graph,
        protocol_graph.lock_spec.candidate_descriptors,
        (lineage,),
        numerical_execution_profile_id=(protocol_graph.lock_spec.numerical_execution_profile_id),
    )
    candidate_by_key = {
        (row["horizon_sessions"], row["model_id"], row["evaluation_method"]): row
        for row in candidates
    }
    for offset, plan in enumerate(plans, start=10):
        candidate = candidate_by_key[
            (
                plan.schedule.identity.horizon_sessions,
                plan.descriptor.model_id,
                plan.evaluation_method.value,
            )
        ]
        horizon = cast(int, candidate["horizon_sessions"])
        schedule_row = plan.schedule
        target = schedule_row.target_session
        domain = _forecast_domain(protocol.calculation_id, candidate)
        domain_id = canonical_sha256_id(domain)
        assert plan.identity.identity_id == domain_id
        calculation = plan.calculation
        attempt = _terminal_attempt(calculation, offset)
        fitted_id = "fitted-model-sha256-" + f"{offset:064x}"
        rows = []
        for confidence, measure in _risk_cells(horizon):
            value = float(10 + offset) + confidence
            tail_probability = 1.0 - confidence
            rows.append(
                {
                    "protocol_calculation_id": protocol.calculation_id,
                    "horizon_sessions": horizon,
                    "expected_schedule_index": 0,
                    "forecast_origin_session": date(2026, 7, 30),
                    "target_session": target,
                    "model_id": candidate["model_id"],
                    "evaluation_method": candidate["evaluation_method"],
                    "confidence_level": confidence,
                    "risk_measure": measure,
                    "forecast_calculation_id": calculation.calculation_id,
                    "forecast_attempt_id": attempt.attempt_id,
                    "forecast_status": "AVAILABLE",
                    "reason_code": None,
                    "forecast_mode": "HISTORICAL_REPLAY",
                    "forecast_information_cutoff_at": _FORECAST_AT,
                    "forecast_issued_at": None,
                    "portfolio_snapshot_id": _PORTFOLIO_SNAPSHOT_ID,
                    "market_snapshot_id": _MARKET_SNAPSHOT_ID,
                    "return_snapshot_id": _RETURN_SNAPSHOT_ID,
                    "provider_vintage_id": "tiingo-vintage-2026-07-30",
                    "model_semantic_version": candidate["model_semantic_version"],
                    "fitted_model_id": fitted_id,
                    "raw_forecast": value,
                    "public_forecast": value,
                    "predictive_mass_above": (tail_probability if measure == "VAR" else None),
                    "predictive_mass_at": 0.0 if measure == "VAR" else None,
                    "predictive_boundary_weight": None,
                }
            )
        table = _table("forecast", rows)
        payload = {
            "schema_name": "backtest-forecast",
            "schema_version": "2.0",
            "protocol_calculation_id": protocol.calculation_id,
            "protocol_reference": protocol_reference,
            "forecast_calculation_id": calculation.calculation_id,
            "forecast_attempt_id": attempt.attempt_id,
            "horizon_sessions": horizon,
            "expected_schedule_index": 0,
            "forecast_origin_session": "2026-07-30",
            "target_session": target.isoformat(),
            "schedule_identity_id": plan.schedule.identity.identity_id,
            "forecast_mode": "HISTORICAL_REPLAY",
            "forecast_information_cutoff_at": "2026-07-30T20:00:00.000000Z",
            "forecast_issued_at": None,
            "timing_reason_code": "HISTORICAL_REPLAY_NO_ORIGINAL_ISSUE_INSTANT",
            "model_id": candidate["model_id"],
            "model_configuration_id": plan.descriptor.model_configuration_id,
            "model_code_source_id": plan.descriptor.code_source_id,
            "fitted_model_id": fitted_id,
            "evaluation_method": candidate["evaluation_method"],
            "model_semantic_version": candidate["model_semantic_version"],
            "dependency_lock_id": plan.dependency_lock_id,
            "numerical_execution_profile_id": (
                protocol_graph.lock_spec.numerical_execution_profile_id
            ),
            "portfolio_snapshot_id": _PORTFOLIO_SNAPSHOT_ID,
            "market_snapshot_id": _MARKET_SNAPSHOT_ID,
            "return_snapshot_id": _RETURN_SNAPSHOT_ID,
            "ordered_risk_factor_ids": list(lineage.ordered_risk_factor_ids),
            "provider_vintage_id": "tiingo-vintage-2026-07-30",
            "provider_vintage_domain_id": lineage.provider_vintage_domain_id,
            "provider_vintage_available_at": lineage.provider_vintage_available_at,
            "status": "AVAILABLE",
            "failure_code": None,
            "forecast_table_digest": backtest_table_logical_digest(table),
        }
        package = build_backtest_forecast_sealed_package(
            calculation,
            attempt,
            FinancialResultEnvelope(attempt, {"forecast_available": True}),
            payload,
            table,
        )
        reference = validated_backtest_package_reference(
            package,
            expected_protocol_calculation_id=protocol.calculation_id,
            expected_domain_identity_id=domain_id,
        ).canonical_payload()
        sources.append(
            {
                "domain_key": domain,
                "status": "AVAILABLE",
                "failure_code": None,
                "package_reference": reference,
                "risk_cell_identity_ids": [
                    canonical_sha256_id(
                        {**domain, "confidence_level": confidence, "risk_measure": measure}
                    )
                    for confidence, measure in _risk_cells(horizon)
                ],
            }
        )
        output.append(package)
    sources.sort(
        key=lambda row: (
            cast(dict[str, object], row["domain_key"])["horizon_sessions"],
            cast(dict[str, object], row["domain_key"])["model_id"],
            cast(dict[str, object], row["domain_key"])["evaluation_method"],
        )
    )
    return tuple(output), sources


def _realization_domain(protocol_id: str, horizon: int, policy: str) -> dict[str, object]:
    return {
        "backtest_contract_id": "M6_BACKTEST_CONTRACT_V2",
        "expected_schedule_index": 0,
        "horizon_sessions": horizon,
        "protocol_calculation_id": protocol_id,
        "realization_policy_id": policy,
        "run_type": (
            RunType.HPL_REALIZATION.value
            if horizon == 1
            else RunType.TOTAL_RETURN_REALIZATION.value
        ),
        "schema_version": "2.0",
    }


def _realization_market_snapshot(
    *,
    terminal_session: date,
) -> MarketSnapshot:
    calendar = USEquitiesCalendar()
    sessions = tuple(
        row.session_date for row in calendar.sessions_in_range(_CURRENT_SESSION, terminal_session)
    )
    cutoff = calendar.session(terminal_session).close_at
    vintage_id = f"release-reference-realization-{terminal_session.isoformat()}"
    observations: list[MarketPriceObservation] = []
    for session_index, session in enumerate(sessions):
        available_at = calendar.session(session).close_at
        for security_index, security_id in enumerate(_SECURITY_IDS):
            change = (
                Decimal(session_index)
                if security_index == 0
                else -Decimal("0.2") * Decimal(session_index)
            )
            price = Decimal("100") + change
            observations.append(
                MarketPriceObservation(
                    security_id=security_id,
                    trading_date=session,
                    close=price,
                    adjusted_close=price,
                    currency="USD",
                    source="TIINGO_EOD_V1",
                    ingestion_timestamp=available_at,
                    available_at=available_at,
                    data_vintage_id=vintage_id,
                    source_revision_id=(
                        f"release-reference-{security_id.lower()}-{session.isoformat()}"
                    ),
                )
            )
    return MarketSnapshot(
        market_data_cutoff=cutoff,
        provenance=HistoryProvenance(
            historical_mode=HistoricalMode.RECONSTRUCTED_RESEARCH,
            history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
            vintage_available_at=cutoff,
            forecast_issued_at=cutoff + timedelta(minutes=1),
        ),
        calendar_id=US_EQUITIES_CALENDAR_ID,
        calendar_version=US_EQUITIES_CALENDAR_VERSION,
        selection_policy_version="SYNTHETIC_RELEASE_REFERENCE_SELECTION_V1",
        price_observations=tuple(observations),
        corporate_actions=(),
        source_vintages=(
            SourceVintage(
                data_vintage_id=vintage_id,
                source="TIINGO_EOD_V1",
                history_origin=HistoryOrigin.PROVIDER_CURRENT_RECONSTRUCTION,
                available_at=cutoff,
                canonical_table_digest=canonical_sha256_id(
                    {
                        "fixture": RELEASE_REFERENCE_FIXTURE_V1,
                        "terminal_session": terminal_session,
                    }
                ),
            ),
        ),
    )


def _build_realizations(
    protocol: SealedPackage,
    protocol_graph: BacktestProtocolGraph,
) -> tuple[tuple[SealedPackage, ...], list[dict[str, object]], list[dict[str, object]]]:
    protocol_reference = exact_sealed_package_reference(protocol).canonical_payload()
    packages: list[SealedPackage] = []
    sources: list[dict[str, object]] = []
    ledger_rows: list[dict[str, object]] = []
    intent, resolutions, _ = _retail_portfolio_inputs()
    origin_snapshot = _realization_market_snapshot(terminal_session=_CURRENT_SESSION)
    origin = build_retail_valuation_origin(intent, resolutions, origin_snapshot)
    children = tuple(
        calculate_retail_realization_child(
            protocol_graph,
            protocol_graph.rows_for_horizon(horizon)[0],
            origin,
            _realization_market_snapshot(
                terminal_session=protocol_graph.rows_for_horizon(horizon)[0].target_session
            ),
            code_source_id=_CODE_SOURCE_ID,
            configuration_id=_CONFIGURATION_ID,
        )
        for horizon in (1, 10)
    )
    for offset, child in enumerate(children, start=30):
        horizon = child.schedule.identity.horizon_sessions
        policy = child.identity.realization_policy_id
        scoring_pnl = child.scoring_pnl
        run_type = child.calculation.run_type
        target = child.schedule.target_session
        domain = _realization_domain(protocol.calculation_id, horizon, policy)
        domain_id = canonical_sha256_id(domain)
        if child.identity.identity_id != domain_id:
            raise _error("RELEASE_REFERENCE_REALIZATION_IDENTITY_MISMATCH", "domain")
        calculation = child.calculation
        attempt = _terminal_attempt(calculation, offset)
        source_payload = child.source_payload()
        row = {
            "protocol_calculation_id": protocol.calculation_id,
            "horizon_sessions": horizon,
            "expected_schedule_index": 0,
            "realization_policy_id": policy,
            "forecast_origin_session": child.schedule.origin.forecast_origin_session,
            "target_session": target,
            "realization_calculation_id": calculation.calculation_id,
            "realization_attempt_id": attempt.attempt_id,
            "realization_run_type": run_type.value,
            "realization_status": "AVAILABLE",
            "reason_code": None,
            "valuation_origin_id": child.valuation_origin_id,
            "portfolio_snapshot_id": child.portfolio_snapshot_id,
            "origin_market_snapshot_id": child.origin_market_snapshot_id,
            "terminal_market_snapshot_id": child.terminal_market_snapshot_id,
            "realization_id": child.realization_id,
            "source_realization_payload_digest": child.source_realization_payload_digest,
            "scoring_pnl": scoring_pnl,
            "realized_loss": child.realized_loss,
        }
        payload = {
            "schema_name": "backtest-realization",
            "schema_version": "2.0",
            "protocol_calculation_id": protocol.calculation_id,
            "protocol_reference": protocol_reference,
            "realization_calculation_id": calculation.calculation_id,
            "realization_attempt_id": attempt.attempt_id,
            "realization_as_of": calculation.as_of_timestamp,
            "calculation_code_source_id": calculation.code_source_id,
            "calculation_configuration_id": calculation.configuration_id,
            "horizon_sessions": horizon,
            "expected_schedule_index": 0,
            "forecast_origin_session": child.schedule.origin.forecast_origin_session.isoformat(),
            "target_session": target.isoformat(),
            "run_type": run_type.value,
            "realization_policy_id": policy,
            "valuation_origin_id": child.valuation_origin_id,
            "portfolio_snapshot_id": child.portfolio_snapshot_id,
            "origin_market_snapshot_id": child.origin_market_snapshot_id,
            "terminal_market_snapshot_id": child.terminal_market_snapshot_id,
            "status": "AVAILABLE",
            "failure_code": None,
            "realization_id": child.realization_id,
            "source_realization_payload": source_payload,
            "source_realization_payload_digest": child.source_realization_payload_digest,
            "scoring_pnl": scoring_pnl,
            "realized_loss": child.realized_loss,
            "realization_row_logical_digest": backtest_table_logical_digest(
                _table("realization", (row,))
            ),
        }
        package = build_backtest_realization_sealed_package(
            calculation,
            attempt,
            FinancialResultEnvelope(attempt, {"realization_available": True}),
            payload,
        )
        reference = validated_backtest_package_reference(
            package,
            expected_protocol_calculation_id=protocol.calculation_id,
            expected_domain_identity_id=domain_id,
        ).canonical_payload()
        sources.append(
            {
                "domain_key": domain,
                "status": "AVAILABLE",
                "failure_code": None,
                "package_reference": reference,
            }
        )
        ledger_rows.append(row)
        packages.append(package)
    return tuple(packages), sources, ledger_rows


def _aggregate_value_fields(
    *,
    availability: str = "AVAILABLE",
    reason_code: str | None = None,
    estimate: float | None = 0.0,
) -> dict[str, object]:
    return {
        "availability": availability,
        "reason_code": reason_code,
        "estimate": estimate,
        "observation_count": 1,
        "interval_lower": None,
        "interval_upper": None,
        "standard_error": None,
        "p_value": None,
        "adjusted_p_value": None,
        "classification": (
            "NOT_ENOUGH_EVIDENCE" if availability == "AVAILABLE" else "INSUFFICIENT_OR_SENSITIVE"
        ),
    }


def _aggregate_prefix(
    protocol: BacktestProtocolGraph,
    metric_id: str,
    *,
    candidate_index: int = 0,
) -> dict[str, object]:
    candidate = protocol.lock_spec.candidate_registry[candidate_index]
    return {
        "protocol_calculation_id": protocol.calculation.calculation_id,
        "horizon_sessions": candidate.horizon_sessions,
        "model_id": candidate.model_id,
        "evaluation_method": candidate.evaluation_method.value,
        "confidence_level": 0.99,
        "metric_id": metric_id,
        "slice_type": "OVERALL",
        "slice_id": "ALL",
    }


def _aggregate_tables(protocol: BacktestProtocolGraph) -> tuple[BacktestTable, ...]:
    summary = _table(
        "summary",
        (
            {
                **_aggregate_prefix(protocol, "LR_UC_RANDOMIZED_BOUNDARY"),
                **_aggregate_value_fields(),
                "estimate": 0.1,
                "standard_error": 0.001,
                "p_value": 0.5,
                "classification": "NO_REJECTION_AT_5_PERCENT",
            },
        ),
    )
    rolling = _table(
        "rolling",
        (
            {
                **_aggregate_prefix(protocol, "ROLLING_EXCEPTION_RATE"),
                "window_size": 60,
                "window_start_session": protocol.origins[0].one_session_target,
                "window_end_session": protocol.origins[-1].one_session_target,
                **_aggregate_value_fields(),
            },
        ),
    )
    regime = _table(
        "regime",
        (
            {
                **_aggregate_prefix(protocol, "REGIME_EXCEPTION_RATE"),
                "regime": "NORMAL_VOLATILITY",
                "regime_definition_id": protocol.lock_spec.regime_policy_id,
                **_aggregate_value_fields(
                    availability="NOT_REQUESTED",
                    reason_code="BACKTEST_PRESENTATION_BLOCK_SOURCE_UNAVAILABLE",
                    estimate=None,
                ),
            },
        ),
    )
    score_rows = tuple(
        {
            "protocol_calculation_id": protocol.calculation.calculation_id,
            "horizon_sessions": comparison.horizon_sessions,
            "model_id": comparison.candidate_identity.model_id,
            "evaluation_method": comparison.candidate_identity.evaluation_method.value,
            "confidence_level": comparison.confidence_level,
            "metric_id": comparison.comparison_id,
            "slice_type": "PAIRED_COMPARISON",
            "slice_id": comparison.comparison_id,
            "candidate_model_id": comparison.candidate_identity.model_id,
            "candidate_evaluation_method": (comparison.candidate_identity.evaluation_method.value),
            "challenger_model_id": comparison.challenger_identity.model_id,
            "challenger_evaluation_method": (
                comparison.challenger_identity.evaluation_method.value
            ),
            "score_id": comparison.score_id.value,
            "multiplicity_policy_id": protocol.lock_spec.multiplicity_policy_id,
            **_aggregate_value_fields(
                availability="NOT_REQUESTED",
                reason_code="BACKTEST_PRESENTATION_BLOCK_SOURCE_UNAVAILABLE",
                estimate=None,
            ),
        }
        for comparison in protocol.lock_spec.comparison_registry
    )
    score = _table(
        "score-comparison",
        score_rows,
    )
    bootstrap = _table(
        "bootstrap-evidence",
        (
            {
                **_aggregate_prefix(protocol, "STATIONARY_BOOTSTRAP"),
                "stream_manifest_id": "sha256-" + "1" * 64,
                "stream_purpose": "BERNOULLI_BOOTSTRAP",
                "requested_replication_count": 0,
                "used_replication_count": 0,
                "exceedance_count": None,
                "block_length": None,
                "segment_count": 0,
                "segment_manifest_id": None,
                "complete_origin_count": 0,
                "inferential_origin_count": 0,
                "short_segment_count": 0,
                "short_segment_lengths": (),
                "effective_block_lengths": (),
                "cap_reason_codes": (),
                "distribution_checksum": "sha256-" + "3" * 64,
                "stopping_reason": "BACKTEST_PAIRED_SCORE_MINIMUM_NOT_MET",
                **_aggregate_value_fields(
                    availability="NOT_APPLICABLE",
                    reason_code="BACKTEST_PAIRED_SCORE_MINIMUM_NOT_MET",
                    estimate=None,
                ),
            },
        ),
    )
    cohort_rows = []
    for index in range(10):
        cohort_rows.append(
            {
                **_aggregate_prefix(protocol, "TEN_SESSION_COHORT", candidate_index=4),
                "horizon_sessions": 10,
                "slice_type": "COHORT",
                "slice_id": f"COHORT_{index}",
                "cohort_index": index,
                "scheduled_origin_count": 1 if index == 0 else 0,
                "complete_origin_count": 1 if index == 0 else 0,
                "gap_count": 0,
                "gap_run_count": 0,
                "gap_run_lengths": (),
                "longest_contiguous_segment": 1 if index == 0 else 0,
                "evidence_tier": "NOT_ENOUGH_EVIDENCE",
                "tier_cap_reason_code": "TEN_SESSION_EMPTY_COHORT",
                **_aggregate_value_fields(),
            }
        )
    cohort = _table("cohort", cohort_rows)
    failures = _table(
        "failure-count",
        (
            {
                **_aggregate_prefix(protocol, "FAILURE_COUNT"),
                "failure_reason_code": "NO_FAILURE",
                "failure_count": 0,
            },
        ),
    )
    return summary, rolling, regime, score, bootstrap, cohort, failures


def _ten_model_scores(
    by_method: dict[str, dict[str, object]],
    method: EvaluationMethod,
    confidence: float,
) -> TenSessionModelScores:
    row = by_method[method.value]
    components: list[tuple[str, float]] = [("QUANTILE_SCORE", cast(float, row["quantile_score"]))]
    if confidence == 0.975:
        components.extend(
            (
                ("FZ0_SCORE", cast(float, row["fz0_score"])),
                ("Z2_TERM", cast(float, row["z2_term"])),
            )
        )
    return TenSessionModelScores(
        model_id=cast(str, row["model_id"]),
        evaluation_method=method,
        coverage_exception=cast(bool, row["coverage_exception"]),
        score_components=tuple(components),
    )


def _typed_evaluation_result(
    locked: BacktestProtocolGraph,
    observation_rows: list[dict[str, object]],
) -> BacktestEvaluationResult:
    observation_table, series, assignments, ten_rows, vectors = _typed_evaluation_inputs(
        locked,
        observation_rows,
    )
    return calculate_backtest_evaluation_result(
        locked,
        observation_table,
        one_session_series=series,
        regime_assignments=assignments,
        ten_session_rows=ten_rows,
        ten_session_vectors=vectors,
    )


def _typed_evaluation_inputs(
    locked: BacktestProtocolGraph,
    observation_rows: list[dict[str, object]],
) -> tuple[
    EvaluationResultTable,
    tuple[OneSessionSeries, ...],
    tuple[tuple[SpyRegimeAssignment, ...], ...],
    tuple[TenSessionObservationMetrics, ...],
    tuple[TenSessionOriginVector, ...],
]:
    observation_table = build_evaluation_observation_table(observation_rows)
    expected_indices = tuple(range(len(locked.origins)))
    included = [row for row in observation_rows if row["evaluation_disposition"] == "INCLUDED"]
    one_groups: dict[tuple[str, str, float], list[OneSessionRowMetrics]] = {}
    for row in included:
        if row["horizon_sessions"] != 1:
            continue
        candidate = next(
            candidate
            for candidate in locked.lock_spec.candidate_registry
            if candidate.model_id == row["model_id"]
            and candidate.evaluation_method.value == row["evaluation_method"]
        )
        index = cast(int, row["expected_schedule_index"])
        identity = ObservationIdentity(
            forecast=ForecastIdentity(
                schedule=locked.rows_for_horizon(1)[index].identity,
                model_id=candidate.model_id,
                evaluation_method=candidate.evaluation_method,
            ),
            confidence_level=cast(float, row["confidence_level"]),
        )
        metric = evaluate_one_session_row(
            OneSessionRowInput(
                identity=identity,
                target_session=locked.rows_for_horizon(1)[index].target_session,
                scoring_pnl=cast(float, row["scoring_pnl"]),
                raw_var=cast(float, row["raw_var"]),
                public_var=cast(float, row["public_var"]),
                predictive_mass_above=cast(float, row["predictive_mass_above"]),
                predictive_mass_at=cast(float, row["predictive_mass_at"]),
                predictive_boundary_weight=None,
                raw_es=None if row["raw_es"] is None else cast(float, row["raw_es"]),
                public_es=(None if row["public_es"] is None else cast(float, row["public_es"])),
            ),
            root_seed=locked.semantic_root_seed,
        )
        one_groups.setdefault(
            (candidate.model_id, candidate.evaluation_method.value, identity.confidence_level),
            [],
        ).append(metric)
    series = tuple(
        OneSessionSeries(expected_indices, tuple(rows)) for _, rows in sorted(one_groups.items())
    )
    assignments = tuple(
        tuple(
            SpyRegimeAssignment(
                expected_schedule_index=row.expected_schedule_index,
                target_session=row.source.target_session,
                regime_definition_id=locked.lock_spec.regime_policy_id,
                availability=ResultAvailability.NOT_APPLICABLE,
                reason_code=FindingCode("BACKTEST_REGIME_DATA_UNAVAILABLE"),
                regime=None,
                annualized_volatility=None,
                reference_observation_count=0,
                reference_window_start_session=None,
                reference_window_end_session=None,
                reference_window_checksum=None,
            )
            for row in one.rows
        )
        for one in series
    )

    ten_rows = tuple(
        TenSessionObservationMetrics(
            protocol_calculation_id=locked.calculation.calculation_id,
            expected_schedule_index=cast(int, row["expected_schedule_index"]),
            target_session=cast(date, row["target_session"]),
            confidence_level=cast(float, row["confidence_level"]),
            realized_loss=cast(float, row["realized_loss"]),
            scores=_ten_model_scores(
                {cast(str, row["evaluation_method"]): row},
                EvaluationMethod(cast(str, row["evaluation_method"])),
                cast(float, row["confidence_level"]),
            ),
        )
        for row in included
        if row["horizon_sessions"] == 10
    )

    vectors: list[TenSessionOriginVector] = []
    for confidence in TEN_SESSION_CONFIDENCE_LEVELS:
        for index in expected_indices:
            paired = [
                row
                for row in included
                if row["horizon_sessions"] == 10
                and row["expected_schedule_index"] == index
                and row["confidence_level"] == confidence
            ]
            if len(paired) != 2:
                continue
            by_method = {cast(str, row["evaluation_method"]): row for row in paired}

            vectors.append(
                TenSessionOriginVector(
                    protocol_calculation_id=locked.calculation.calculation_id,
                    expected_schedule_index=index,
                    target_session=locked.rows_for_horizon(10)[index].target_session,
                    common_scope_id=canonical_sha256_id(
                        {
                            "confidence_level": confidence,
                            "protocol_calculation_id": locked.calculation.calculation_id,
                        }
                    ),
                    realization_id=canonical_sha256_id(
                        {
                            "expected_schedule_index": index,
                            "horizon_sessions": 10,
                            "protocol_calculation_id": locked.calculation.calculation_id,
                        }
                    ),
                    confidence_level=confidence,
                    realized_loss=cast(float, paired[0]["realized_loss"]),
                    fhs=_ten_model_scores(
                        by_method,
                        EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
                        confidence,
                    ),
                    direct_hs=_ten_model_scores(
                        by_method,
                        EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
                        confidence,
                    ),
                )
            )
    return observation_table, series, assignments, ten_rows, tuple(vectors)


def _production_presentation_inputs(
    protocol_graph: BacktestProtocolGraph,
    observation_rows: list[dict[str, object]],
) -> EvidencePresentationInputs:
    _, series, assignments, _, _ = _typed_evaluation_inputs(
        protocol_graph,
        observation_rows,
    )
    expected_targets = tuple(
        ExpectedTargetSession(row.identity.expected_schedule_index, row.target_session)
        for row in protocol_graph.rows_for_horizon(1)
    )
    summaries = tuple(
        summarize_one_session(
            one,
            root_seed=protocol_graph.semantic_root_seed,
            slice_id="FULL_MODEL_SET",
        )
        for one in series
    )
    primary_screens = tuple(
        screen
        for summary in summaries
        for screen in (
            summary.coverage.lr_uc_screen,
            summary.coverage.lr_ind_screen,
            summary.coverage.lr_cc_screen,
            summary.z2_screen,
        )
    )
    rolling_views = tuple(
        view
        for one in series
        for view in build_rolling_views(
            one,
            expected_targets,
            root_seed=protocol_graph.semantic_root_seed,
        )
    )
    regime_views = tuple(
        summarize_regimes(one, regimes) for one, regimes in zip(series, assignments, strict=True)
    )
    series_by_scope = {
        (one.model_id, one.evaluation_method.value, one.confidence_level): one for one in series
    }
    comparisons = []
    for comparison in protocol_graph.lock_spec.comparison_registry:
        if comparison.horizon_sessions != 1:
            continue
        candidate = series_by_scope.get(
            (
                comparison.candidate_identity.model_id,
                comparison.candidate_identity.evaluation_method.value,
                comparison.confidence_level,
            )
        )
        challenger = series_by_scope.get(
            (
                comparison.challenger_identity.model_id,
                comparison.challenger_identity.evaluation_method.value,
                comparison.confidence_level,
            )
        )
        if candidate is not None and challenger is not None:
            comparisons.append(
                compare_paired_scores(
                    PairedScorePlan(
                        protocol=protocol_graph,
                        comparison_id=comparison.comparison_id,
                        expected_schedule_indices=tuple(range(len(protocol_graph.origins))),
                        candidate_rows=candidate.rows,
                        challenger_rows=challenger.rows,
                    ),
                    root_seed=protocol_graph.semantic_root_seed,
                )
            )
    return EvidencePresentationInputs(
        primary_screens,
        tuple(comparisons),
        rolling_views,
        regime_views,
    )


def _build_evaluation(
    protocol: SealedPackage,
    protocol_graph: BacktestProtocolGraph,
    current: SealedPackage,
    forecast_packages: tuple[SealedPackage, ...],
    forecast_sources: list[dict[str, object]],
    realization_packages: tuple[SealedPackage, ...],
    realization_sources: list[dict[str, object]],
    realization_rows: list[dict[str, object]],
) -> tuple[SealedPackage, BacktestEvaluationSnapshot, EvidencePresentationInputs]:
    forecast_package_by_id = {package.calculation_id: package for package in forecast_packages}
    realization_package_by_id = {
        package.calculation_id: package for package in realization_packages
    }
    typed_forecasts: list[ForecastEvaluationSource] = []
    for source in forecast_sources:
        domain = cast(dict[str, object], source["domain_key"])
        horizon = cast(int, domain["horizon_sessions"])
        index = cast(int, domain["expected_schedule_index"])
        forecast_identity = ForecastIdentity(
            schedule=protocol_graph.rows_for_horizon(horizon)[index].identity,
            model_id=domain["model_id"],
            evaluation_method=EvaluationMethod(cast(str, domain["evaluation_method"])),
        )
        reference = cast(dict[str, object], source["package_reference"])
        package = forecast_package_by_id[cast(str, reference["calculation_id"])]
        typed_forecasts.append(
            ForecastEvaluationSource(
                identity=forecast_identity,
                status=ForecastStatus.AVAILABLE,
                package_reference=validated_backtest_package_reference(
                    package,
                    expected_protocol_calculation_id=protocol.calculation_id,
                    expected_domain_identity_id=forecast_identity.identity_id,
                ),
            )
        )
    typed_realizations: list[RealizationEvaluationSource] = []
    for source in realization_sources:
        domain = cast(dict[str, object], source["domain_key"])
        horizon = cast(int, domain["horizon_sessions"])
        index = cast(int, domain["expected_schedule_index"])
        realization_identity = RealizationIdentity(
            schedule=protocol_graph.rows_for_horizon(horizon)[index].identity,
            realization_policy_id=domain["realization_policy_id"],
        )
        reference = cast(dict[str, object], source["package_reference"])
        package = realization_package_by_id[cast(str, reference["calculation_id"])]
        typed_realizations.append(
            RealizationEvaluationSource(
                identity=realization_identity,
                status=RealizationStatus.AVAILABLE,
                package_reference=validated_backtest_package_reference(
                    package,
                    expected_protocol_calculation_id=protocol.calculation_id,
                    expected_domain_identity_id=realization_identity.identity_id,
                ),
            )
        )
    realization_by_horizon = {
        row.identity.schedule.horizon_sessions: row for row in typed_realizations
    }
    realization_row_by_horizon = {
        cast(int, row["horizon_sessions"]): row for row in realization_rows
    }
    typed_observations: list[EvaluationObservation] = []
    observation_rows: list[dict[str, object]] = []
    for forecast in typed_forecasts:
        horizon = forecast.identity.schedule.horizon_sessions
        confidence_levels = (
            ONE_SESSION_CONFIDENCE_LEVELS if horizon == 1 else TEN_SESSION_CONFIDENCE_LEVELS
        )
        forecast_reference = forecast.package_reference
        assert forecast_reference is not None
        forecast_package = forecast_package_by_id[forecast_reference.calculation_id]
        forecast_table = validate_backtest_package(forecast_package).table("forecast")
        realization = realization_by_horizon[horizon]
        realization_reference = realization.package_reference
        assert realization_reference is not None
        realization_row = realization_row_by_horizon[horizon]
        for confidence in confidence_levels:
            observation_identity = ObservationIdentity(
                forecast=forecast.identity,
                confidence_level=confidence,
            )
            typed_observations.append(
                EvaluationObservation(
                    identity=observation_identity,
                    state=BacktestRowState(
                        forecast_status=ForecastStatus.AVAILABLE,
                        realization_status=RealizationStatus.AVAILABLE,
                        evaluation_disposition=EvaluationDisposition.INCLUDED,
                        reason_codes=(),
                    ),
                )
            )
            cells = {
                cast(str, row["risk_measure"]): row
                for row in forecast_table.rows
                if row["confidence_level"] == confidence
            }
            var = cells["VAR"]
            es = cells.get("ES")
            raw_var = cast(float, var["raw_forecast"])
            public_var = cast(float, var["public_forecast"])
            scoring_pnl = cast(float, realization_row["scoring_pnl"])
            realized_loss = cast(float, realization_row["realized_loss"])
            tail_probability = 1.0 - confidence
            model_exception = realized_loss > raw_var
            inclusive_exception = realized_loss >= raw_var
            public_breach = realized_loss > public_var
            quantile_score = (float(model_exception) - tail_probability) * (realized_loss - raw_var)
            raw_es = None if es is None else cast(float, es["raw_forecast"])
            public_es = None if es is None else cast(float, es["public_forecast"])
            fz0_score = (
                None
                if raw_es is None
                else float(model_exception)
                * (realized_loss - raw_var)
                / (tail_probability * raw_es)
                + raw_var / raw_es
                + math.log(raw_es)
                - 1.0
            )
            observation_rows.append(
                {
                    "protocol_calculation_id": protocol.calculation_id,
                    "horizon_sessions": horizon,
                    "expected_schedule_index": 0,
                    "target_session": protocol_graph.rows_for_horizon(horizon)[0].target_session,
                    "model_id": forecast.identity.model_id,
                    "evaluation_method": forecast.identity.evaluation_method.value,
                    "confidence_level": confidence,
                    "forecast_status": "AVAILABLE",
                    "realization_status": "AVAILABLE",
                    "evaluation_disposition": "INCLUDED",
                    "reason_codes": (),
                    "forecast_calculation_id": forecast_reference.calculation_id,
                    "forecast_attempt_id": forecast_reference.attempt_id,
                    "realization_calculation_id": realization_reference.calculation_id,
                    "realization_attempt_id": realization_reference.attempt_id,
                    "raw_var": raw_var,
                    "public_var": public_var,
                    "raw_es": raw_es,
                    "public_es": public_es,
                    "scoring_pnl": scoring_pnl,
                    "realized_loss": realized_loss,
                    "predictive_mass_above": tail_probability,
                    "predictive_mass_at": 0.0,
                    "predictive_boundary_weight": None,
                    "boundary_uniform": None,
                    "boundary_stream_manifest_id": None,
                    "model_exception": model_exception,
                    "inclusive_exception": inclusive_exception,
                    "public_limit_breach": public_breach,
                    "coverage_exception": model_exception,
                    "excess_loss": max(0.0, realized_loss - raw_var),
                    "loss_to_var_ratio": (realized_loss / raw_var if raw_var > 0.0 else None),
                    "quantile_score": quantile_score,
                    "fz0_score": fz0_score,
                    "boundary_tail_weight": (float(model_exception) if es is not None else None),
                    "z2_term": (
                        None
                        if raw_es is None
                        else 1.0
                        - float(model_exception) * realized_loss / (tail_probability * raw_es)
                    ),
                }
            )
    realization_table = _table("realization", realization_rows)
    result = _typed_evaluation_result(protocol_graph, observation_rows)
    snapshot = BacktestEvaluationSnapshot(
        protocol_graph,
        protocol_reference=validated_backtest_package_reference(protocol),
        source_daily_risk_reference=validated_backtest_package_reference(current),
        forecast_sources=tuple(typed_forecasts),
        realization_sources=tuple(typed_realizations),
        observations=tuple(typed_observations),
        result=result,
        evaluated_at=_EVALUATION_AT,
        code_source_id=_CODE_SOURCE_ID,
        configuration_id=_CONFIGURATION_ID,
    )
    attempt = _terminal_attempt(snapshot.calculation, 40)
    package = build_backtest_evaluation_sealed_package(
        snapshot,
        attempt,
        FinancialResultEnvelope(attempt, {"evaluation_complete": True}),
        realization_table,
        protocol=protocol,
        forecasts=forecast_packages,
        realizations=realization_packages,
        current_risk=current,
    )
    validate_backtest_package(package)
    return (
        package,
        snapshot,
        _production_presentation_inputs(
            protocol_graph,
            observation_rows,
        ),
    )


def _ten_session_slices(
    snapshot: BacktestEvaluationSnapshot,
) -> tuple[TenSessionEvidenceSlice, ...]:
    observations = tuple(
        row.as_mapping()
        for row in snapshot.result.table(EvaluationResultTableName.OBSERVATION).rows
        if row["horizon_sessions"] == 10
    )
    realization = next(
        row for row in snapshot.realization_sources if row.identity.schedule.horizon_sessions == 10
    )
    realized_loss = next(
        cast(float, row["realized_loss"])
        for row in observations
        if row["confidence_level"] == TEN_SESSION_CONFIDENCE_LEVELS[0]
    )
    schedule = realization.identity.schedule
    common_scope_id = canonical_sha256_id(
        {
            "horizon_sessions": 10,
            "protocol_calculation_id": snapshot.protocol_calculation_id,
        }
    )
    realization_id = canonical_sha256_id(realization.canonical_payload())
    slices: list[TenSessionEvidenceSlice] = []
    for confidence in TEN_SESSION_CONFIDENCE_LEVELS:
        methods: dict[EvaluationMethod, TenSessionModelScores] = {}
        for method in (
            EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D,
            EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL,
        ):
            row = next(
                item
                for item in observations
                if item["confidence_level"] == confidence
                and item["evaluation_method"] == method.value
            )
            component_names = (
                ("FZ0_SCORE", "QUANTILE_SCORE", "Z2_TERM")
                if confidence == 0.975
                else ("QUANTILE_SCORE",)
            )
            field_by_component = {
                "FZ0_SCORE": "fz0_score",
                "QUANTILE_SCORE": "quantile_score",
                "Z2_TERM": "z2_term",
            }
            methods[method] = TenSessionModelScores(
                model_id=cast(str, row["model_id"]),
                evaluation_method=method,
                coverage_exception=cast(bool, row["coverage_exception"]),
                score_components=tuple(
                    (name, cast(float, row[field_by_component[name]])) for name in component_names
                ),
            )
        vector = TenSessionOriginVector(
            protocol_calculation_id=snapshot.protocol_calculation_id,
            expected_schedule_index=schedule.expected_schedule_index,
            target_session=cast(date, observations[0]["target_session"]),
            common_scope_id=common_scope_id,
            realization_id=realization_id,
            confidence_level=confidence,
            realized_loss=realized_loss,
            fhs=methods[EvaluationMethod.DETERMINISTIC_RECURSIVE_FILTERED_HISTORICAL_10D],
            direct_hs=methods[EvaluationMethod.DIRECT_HISTORICAL_10D_CONTROL],
        )
        slices.append(
            TenSessionEvidenceSlice(
                confidence,
                partition_ten_session_segments((0,), (vector,)),
            )
        )
    return tuple(slices)


@dataclass(frozen=True, slots=True)
class _ReferenceGraphState:
    protocol_graph: BacktestProtocolGraph
    terminal_evidence: BacktestTerminalEvidence
    current: SealedPackage
    protocol: SealedPackage
    forecasts: tuple[SealedPackage, ...]
    realizations: tuple[SealedPackage, ...]
    evaluation: SealedPackage
    evidence: SealedPackage
    packages: dict[str, SealedPackage]


def _build_legacy_reference_graph_state(
    *, join_overrides: Mapping[str, object] | None = None
) -> _ReferenceGraphState:

    current_inputs = _build_partial_current_risk_blueprint()
    current = current_inputs.package
    protocol, protocol_payload, protocol_graph = _build_protocol(current)
    forecasts, forecast_sources = _build_forecasts(
        protocol,
        protocol_payload,
        protocol_graph,
    )
    realizations, realization_sources, realization_rows = _build_realizations(
        protocol,
        protocol_graph,
    )
    evaluation, evaluation_snapshot, presentation_inputs = _build_evaluation(
        protocol,
        protocol_graph,
        current,
        forecasts,
        forecast_sources,
        realizations,
        realization_sources,
        realization_rows,
    )
    terminal_evidence = BacktestTerminalEvidence(
        evaluation_snapshot,
        evaluation_reference=validated_backtest_package_reference(evaluation),
        ten_session_slices=_ten_session_slices(evaluation_snapshot),
        presentation_inputs=presentation_inputs,
        material_concern_codes=(),
        material_limitation_codes=(FindingCode("RECONSTRUCTED_RESEARCH_NOT_PROMOTION_ELIGIBLE"),),
        created_at=_EVIDENCE_AT,
        code_source_id=_CODE_SOURCE_ID,
        configuration_id=_CONFIGURATION_ID,
    )
    attempt = _terminal_attempt(
        terminal_evidence.calculation,
        50,
        AttemptStatus(terminal_evidence.status.value),
    )
    extension = validate_retail_result_package(current)
    context = extension.context
    benchmark = cast(dict[str, object], context["benchmark"])
    scope = _scope_payload(current, protocol_payload)
    join = {
        "schema_name": "dashboard-source-join",
        "schema_version": "2.0",
        "scope_id": canonical_sha256_id(scope),
        "current_risk_calculation_id": current.calculation_id,
        "current_risk_attempt_id": current.attempt_id,
        "current_risk_calculation_manifest_digest": current.calculation_manifest_hash,
        "current_risk_attempt_manifest_digest": current.attempt_manifest_hash,
        "current_risk_checksum_manifest_digest": current.checksum_manifest_hash,
        "current_risk_seal_digest": _seal_digest(current),
        "backtest_calculation_id": evaluation.calculation_id,
        "backtest_attempt_id": evaluation.attempt_id,
        "backtest_calculation_manifest_digest": evaluation.calculation_manifest_hash,
        "backtest_attempt_manifest_digest": evaluation.attempt_manifest_hash,
        "backtest_checksum_manifest_digest": evaluation.checksum_manifest_hash,
        "backtest_seal_digest": _seal_digest(evaluation),
        "source_aliases": ["CURRENT_RISK", "BACKTEST"],
        "portfolio_currency": "USD",
        "provider_policy_id": context["provider_policy_id"],
        "current_risk_provider_vintage_id": context["provider_vintage_id"],
        "current_risk_benchmark_provider_vintage_id": benchmark["provider_vintage_id"],
        "backtest_provider_vintage_domain_id": protocol_payload["provider_vintage_domain_id"],
        "calendar_id": context["calendar_id"],
        "calendar_version": context["calendar_version"],
        "current_risk_portfolio_mode": context["portfolio_mode"],
        "current_risk_historical_mode": context["historical_mode"],
        "backtest_portfolio_mode": protocol_payload["portfolio_mode"],
        "backtest_historical_mode": protocol_payload["historical_mode"],
        "realization_policy_ids": protocol_payload["realization_policy_ids"],
    }
    if join_overrides is not None:
        join.update(join_overrides)
    evidence = build_backtest_evidence_sealed_package(
        terminal_evidence,
        attempt,
        FinancialResultEnvelope(attempt, {"evidence_available": True}),
        join,
        evaluation=evaluation,
    )
    packages = {
        package.attempt_id: package
        for package in (
            current,
            protocol,
            *forecasts,
            *realizations,
            evaluation,
            evidence,
        )
    }
    return _ReferenceGraphState(
        protocol_graph=protocol_graph,
        terminal_evidence=terminal_evidence,
        current=current,
        protocol=protocol,
        forecasts=forecasts,
        realizations=realizations,
        evaluation=evaluation,
        evidence=evidence,
        packages=packages,
    )


_PRODUCTION_REFERENCE_BUILD_AT: Final = datetime(2026, 8, 15, 1, 0, tzinfo=UTC)


@cache
def _build_production_reference_graph_state() -> _ReferenceGraphState:
    """Run the unchanged D161/M6 production composition over the D165 fixture."""

    resolved, acquisition = _build_production_acquisition_fixture()
    attempt_ordinal = 0

    def next_attempt_id() -> str:
        nonlocal attempt_ordinal
        attempt_ordinal += 1
        return f"73000000-0000-4000-8000-{attempt_ordinal:012x}"

    risk = build_local_mvp_current_risk(
        resolved=resolved,
        acquisition=acquisition,
        clock=lambda: _PRODUCTION_REFERENCE_BUILD_AT,
        attempt_id_factory=next_attempt_id,
    )
    if type(risk) is not LocalMvpFullRiskBuild:
        raise _error("RELEASE_REFERENCE_SOURCE_NOT_FULL", "current_risk")
    full_risk = risk
    backtest = build_local_mvp_backtest(
        full_risk,
        clock=lambda: _PRODUCTION_REFERENCE_BUILD_AT,
        attempt_id_factory=next_attempt_id,
    )
    packages = {package.attempt_id: package for package in backtest.packages}
    if (
        full_risk.current.attempt_status is AttemptStatus.PARTIAL
        or len(backtest.forecasts) != 246
        or len(backtest.realizations) != 82
        or len(backtest.packages) != 332
        or len(packages) != len(backtest.packages)
        or packages.get(full_risk.current.attempt_id) != full_risk.current
        or packages.get(backtest.evidence.attempt_id) != backtest.evidence
    ):
        raise _error("RELEASE_REFERENCE_PRODUCTION_GRAPH_INVALID", "package_counts")
    return _ReferenceGraphState(
        protocol_graph=backtest.protocol_graph,
        terminal_evidence=backtest.terminal_evidence,
        current=full_risk.current,
        protocol=backtest.protocol,
        forecasts=backtest.forecasts,
        realizations=backtest.realizations,
        evaluation=backtest.evaluation,
        evidence=backtest.evidence,
        packages=packages,
    )


def build_real_joined_graph(
    *, join_overrides: Mapping[str, object] | None = None
) -> tuple[SealedPackage, SealedPackage, dict[str, SealedPackage]]:
    """Return evidence, partial current risk, and every exact dependency by attempt ID."""

    state = _build_legacy_reference_graph_state(join_overrides=join_overrides)
    return state.evidence, state.current, state.packages


_CONTROL_ISSUERS: Final = {
    ExternalControlKind.CLEAN_ACCEPTED_SOURCE: ControlAttestationIssuer.SOURCE_BASELINE,
    ExternalControlKind.NO_UNRESOLVED_CORE_FAILURE: (
        ControlAttestationIssuer.SEALED_EVIDENCE_EVALUATOR
    ),
    ExternalControlKind.NO_INELIGIBLE_FALLBACK_OR_STALE_FIT: (
        ControlAttestationIssuer.SEALED_EVIDENCE_EVALUATOR
    ),
    ExternalControlKind.REQUIRED_OUTPUTS_AND_CONTRIBUTIONS: (
        ControlAttestationIssuer.SEALED_EVIDENCE_EVALUATOR
    ),
    ExternalControlKind.NUMERICAL_UNCERTAINTY_AND_CONVERGENCE: (
        ControlAttestationIssuer.NUMERICAL_VALIDATOR
    ),
    ExternalControlKind.NO_PREVENTABLE_REQUIRED_TEST_GAP: (
        ControlAttestationIssuer.TEST_QUALIFICATION_AUDITOR
    ),
    ExternalControlKind.INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL: (
        ControlAttestationIssuer.INDEPENDENT_AUDITOR
    ),
    ExternalControlKind.MATERIAL_STATISTICAL_CONCERN: (
        ControlAttestationIssuer.SEALED_EVIDENCE_EVALUATOR
    ),
}


def _build_promotion_assessment_input(state: _ReferenceGraphState) -> SealedPackage:
    graph = state.protocol_graph
    protocol_at = graph.calculation.as_of_timestamp
    draft = draft_backtest_protocol(
        start_date=graph.start_date,
        end_date=graph.end_date,
        portfolio_mode=graph.portfolio_mode,
        historical_mode=graph.historical_mode,
        history_origin=graph.history_origin,
        provider_vintage_domain_id=graph.provider_vintage_domain_id,
        semantic_root_seed=graph.semantic_root_seed,
    )
    holdout = create_holdout_draft(
        draft,
        created_at=protocol_at - timedelta(microseconds=1),
    )
    holdout = lock_holdout(holdout, draft, graph)
    holdout = open_and_spend_holdout(
        holdout,
        graph,
        opened_at=protocol_at + timedelta(microseconds=1),
    )
    evidence_reference = validated_backtest_package_reference(state.evidence)
    baseline = SourceBaselineAttestation(
        commit_id="SYNTHETIC_REFERENCE_NOT_AN_ACCEPTED_SOURCE",
        code_source_id=graph.calculation.code_source_id,
        configuration_id=graph.calculation.configuration_id,
        clean=False,
        accepted=False,
    )
    audited_at = state.terminal_evidence.calculation.as_of_timestamp + timedelta(seconds=1)
    audit = IndependentAuditAttestation(
        audit_id="SYNTHETIC_REFERENCE_NOT_AN_INDEPENDENT_AUDIT",
        evidence_calculation_id=evidence_reference.calculation_id,
        evidence_attempt_id=evidence_reference.attempt_id,
        evidence_package_logical_digest=evidence_reference.package_logical_digest,
        audited_at=audited_at,
        verdict=AuditVerdict.FAIL,
        unresolved_critical_count=0,
        unresolved_high_count=1,
    )
    controls: list[CandidateControlEvidence] = []
    reason = FailureCode("SYNTHETIC_REFERENCE_NOT_PROMOTION_ELIGIBLE")
    for index, candidate in enumerate(graph.lock_spec.candidate_registry):
        fitted_identity = canonical_sha256_id(
            {
                "candidate": candidate.canonical_payload(),
                "fixture": RELEASE_REFERENCE_FIXTURE_V1,
                "index": index,
            }
        )
        attestations = tuple(
            CandidateControlAttestation(
                horizon_sessions=candidate.horizon_sessions,
                model_id=candidate.model_id,
                model_configuration_id=candidate.model_configuration_id,
                fitted_configuration_identity=fitted_identity,
                model_semantic_version=candidate.model_semantic_version,
                evaluation_method=candidate.evaluation_method.value,
                evidence_or_attestation_id=(
                    baseline.attestation_id
                    if kind is ExternalControlKind.CLEAN_ACCEPTED_SOURCE
                    else audit.attestation_id
                    if kind is ExternalControlKind.INDEPENDENT_AUDIT_NO_HIGH_OR_CRITICAL
                    else evidence_reference.package_logical_digest
                ),
                issuer=_CONTROL_ISSUERS[kind],
                control_kind=kind,
                evaluation_instant=audited_at,
                outcome=ControlAttestationOutcome.UNSATISFIED,
                reason_codes=(reason,),
            )
            for kind in EXTERNAL_CONTROL_ORDER
        )
        controls.append(
            CandidateControlEvidence(
                horizon_sessions=candidate.horizon_sessions,
                model_id=candidate.model_id,
                model_configuration_id=candidate.model_configuration_id,
                fitted_configuration_identity=fitted_identity,
                model_semantic_version=candidate.model_semantic_version,
                evaluation_method=candidate.evaluation_method.value,
                attestations=attestations,
            )
        )
    assessment = assess_all_candidates(
        graph,
        holdout,
        evidence=state.terminal_evidence,
        evidence_reference=evidence_reference,
        control_evidence=tuple(controls),
        source_baseline=baseline,
        independent_audit=audit,
        assessed_at=audited_at + timedelta(seconds=1),
        code_source_id=_CODE_SOURCE_ID,
        configuration_id=_CONFIGURATION_ID,
    )
    attempt = _terminal_attempt(assessment.calculation, 70)
    assessment_document = {
        **assessment.canonical_payload(),
        "assessment_attempt_id": attempt.attempt_id,
        "schema_name": "promotion-assessment",
        "schema_version": "2.0",
    }
    package = build_backtest_promotion_assessment_sealed_package(
        assessment.calculation,
        attempt,
        FinancialResultEnvelope(attempt, {"assessment_available": True}),
        assessment_document,
    )
    validate_backtest_graph(
        BacktestPackageDependencies(
            protocol=state.protocol,
            forecasts=state.forecasts,
            realizations=state.realizations,
            evaluation=state.evaluation,
            evidence=state.evidence,
            promotion_assessment=package,
            current_risk=state.current,
        )
    )
    return package


@dataclass(frozen=True, slots=True, init=False)
class ReleaseReferenceEvidence:
    """Canonical inventory of one shareable, explicitly ineligible reference run."""

    lineage: ReferenceLineage
    package_records: tuple[ReferencePackageRecord, ...]
    source_cells: tuple[ReferenceSourceCell, ...]
    origin_count: int
    schedule_row_count: int
    forecast_package_count: int
    realization_package_count: int
    included_observation_count: int
    complete_ten_session_origin_count: int
    short_segment_exclusion_count: int
    current_risk_source_cell_count: int
    backtest_source_cell_count: int
    terminal_evidence_digest: str
    report_html_digest: str
    report_context_digest: str
    report_reconciliation_digest: str
    promotion_states: tuple[tuple[int, str, str, str], ...]
    release_eligible: bool
    limitation_codes: tuple[str, ...]
    evidence_id: str

    def __init__(
        self,
        *,
        lineage: object,
        package_records: object,
        source_cells: object,
        origin_count: object,
        schedule_row_count: object,
        forecast_package_count: object,
        realization_package_count: object,
        included_observation_count: object,
        complete_ten_session_origin_count: object,
        short_segment_exclusion_count: object,
        current_risk_source_cell_count: object,
        backtest_source_cell_count: object,
        terminal_evidence_digest: object,
        report_html_digest: object,
        report_context_digest: object,
        report_reconciliation_digest: object,
        promotion_states: object,
    ) -> None:
        if type(lineage) is not ReferenceLineage:
            raise _error("RELEASE_REFERENCE_EVIDENCE_INVALID", "lineage")
        if (
            type(package_records) is not tuple
            or not package_records
            or any(type(row) is not ReferencePackageRecord for row in package_records)
        ):
            raise _error("RELEASE_REFERENCE_EVIDENCE_INVALID", "package_records")
        packages = cast(tuple[ReferencePackageRecord, ...], package_records)
        package_order = tuple(
            sorted(packages, key=lambda row: (row.role, row.calculation_id, row.attempt_id))
        )
        role_counts = {role: sum(row.role == role for row in packages) for role in _PACKAGE_ROLES}
        if (
            packages != package_order
            or role_counts != _REFERENCE_ROLE_COUNTS
            or len(packages) != _REFERENCE_CARDINALITIES["package_record_count"]
        ):
            raise _error("RELEASE_REFERENCE_EVIDENCE_INVALID", "package_records")
        if (
            type(source_cells) is not tuple
            or not source_cells
            or any(type(row) is not ReferenceSourceCell for row in source_cells)
        ):
            raise _error("RELEASE_REFERENCE_EVIDENCE_INVALID", "source_cells")
        cells = cast(tuple[ReferenceSourceCell, ...], source_cells)
        cell_order = tuple(
            sorted(cells, key=lambda row: (row.report_element_id, row.source_cell_id))
        )
        if cells != cell_order or len({row.source_cell_id for row in cells}) != len(cells):
            raise _error("RELEASE_REFERENCE_EVIDENCE_INVALID", "source_cells")
        alias_counts = {
            alias: sum(row.source_alias == alias for row in cells)
            for alias in ("CURRENT_RISK", "BACKTEST")
        }
        if len(cells) != _REFERENCE_CARDINALITIES["source_cell_count"] or alias_counts != {
            "CURRENT_RISK": _REFERENCE_CARDINALITIES["current_risk_source_cell_count"],
            "BACKTEST": _REFERENCE_CARDINALITIES["backtest_source_cell_count"],
        }:
            raise _error("RELEASE_REFERENCE_EVIDENCE_INVALID", "source_cells")
        if type(promotion_states) is not tuple or not promotion_states:
            raise _error("RELEASE_REFERENCE_EVIDENCE_INVALID", "promotion_states")
        states = cast(tuple[tuple[int, str, str, str], ...], promotion_states)
        if (
            states != tuple(sorted(states))
            or len(states) != 6
            or any(
                len(row) != 4
                or row[0] not in {1, 10}
                or any(type(value) is not str or not value for value in row[1:])
                or row[3] == "ELIGIBLE_FOR_OWNER_REVIEW"
                for row in states
            )
        ):
            raise _error("RELEASE_REFERENCE_EVIDENCE_INVALID", "promotion_states")
        limitations = (
            "RECONSTRUCTED_RESEARCH_NOT_PROMOTION_ELIGIBLE",
            "SYNTHETIC_REFERENCE_ONLY",
        )
        cardinalities = {
            "origin_count": origin_count,
            "schedule_row_count": schedule_row_count,
            "forecast_package_count": forecast_package_count,
            "realization_package_count": realization_package_count,
            "included_observation_count": included_observation_count,
            "complete_ten_session_origin_count": complete_ten_session_origin_count,
            "short_segment_exclusion_count": short_segment_exclusion_count,
            "current_risk_source_cell_count": current_risk_source_cell_count,
            "backtest_source_cell_count": backtest_source_cell_count,
        }
        if any(
            type(value) is not int or value != _REFERENCE_CARDINALITIES[field]
            for field, value in cardinalities.items()
        ):
            raise _error("RELEASE_REFERENCE_EVIDENCE_INVALID", "cardinalities")
        values = {
            **cardinalities,
            "lineage": lineage.canonical_payload(),
            "limitation_codes": list(limitations),
            "package_record_ids": [row.package_record_id for row in packages],
            "promotion_states": [
                {
                    "candidate_state": state,
                    "evaluation_method": method,
                    "horizon_sessions": horizon,
                    "model_id": model_id,
                }
                for horizon, model_id, method, state in states
            ],
            "release_eligible": False,
            "report_context_digest": _digest(
                report_context_digest,
                field="report_context_digest",
            ),
            "report_html_digest": _digest(report_html_digest, field="report_html_digest"),
            "report_reconciliation_digest": _digest(
                report_reconciliation_digest,
                field="report_reconciliation_digest",
            ),
            "source_cell_ids": [row.source_cell_id for row in cells],
            "terminal_evidence_digest": _digest(
                terminal_evidence_digest,
                field="terminal_evidence_digest",
            ),
        }
        object.__setattr__(self, "lineage", lineage)
        object.__setattr__(self, "package_records", packages)
        object.__setattr__(self, "source_cells", cells)
        for field, item in cardinalities.items():
            object.__setattr__(self, field, item)
        object.__setattr__(self, "promotion_states", states)
        object.__setattr__(self, "release_eligible", False)
        object.__setattr__(self, "limitation_codes", limitations)
        for field in (
            "terminal_evidence_digest",
            "report_html_digest",
            "report_context_digest",
            "report_reconciliation_digest",
        ):
            object.__setattr__(self, field, values[field])
        object.__setattr__(self, "evidence_id", canonical_sha256_id(values))

    def canonical_payload(self) -> dict[str, object]:
        payload = {
            "backtest_source_cell_count": self.backtest_source_cell_count,
            "complete_ten_session_origin_count": self.complete_ten_session_origin_count,
            "current_risk_source_cell_count": self.current_risk_source_cell_count,
            "forecast_package_count": self.forecast_package_count,
            "included_observation_count": self.included_observation_count,
            "lineage": self.lineage.canonical_payload(),
            "limitation_codes": list(self.limitation_codes),
            "package_record_ids": [row.package_record_id for row in self.package_records],
            "promotion_states": [
                {
                    "candidate_state": state,
                    "evaluation_method": method,
                    "horizon_sessions": horizon,
                    "model_id": model_id,
                }
                for horizon, model_id, method, state in self.promotion_states
            ],
            "origin_count": self.origin_count,
            "realization_package_count": self.realization_package_count,
            "release_eligible": self.release_eligible,
            "report_context_digest": self.report_context_digest,
            "report_html_digest": self.report_html_digest,
            "report_reconciliation_digest": self.report_reconciliation_digest,
            "source_cell_ids": [row.source_cell_id for row in self.source_cells],
            "schedule_row_count": self.schedule_row_count,
            "short_segment_exclusion_count": self.short_segment_exclusion_count,
            "terminal_evidence_digest": self.terminal_evidence_digest,
        }
        if canonical_sha256_id(payload) != self.evidence_id:
            raise _error("RELEASE_REFERENCE_EVIDENCE_TAMPERED", "evidence_id")
        for package_record in self.package_records:
            package_record.canonical_payload()
        for source_cell in self.source_cells:
            source_cell.canonical_payload()
        return {
            "contract_id": RELEASE_REFERENCE_EVIDENCE_V1,
            "evidence_id": self.evidence_id,
            **payload,
        }


@dataclass(frozen=True, slots=True)
class ReleaseReferenceBuild:
    """Exact packages and canonical evidence for one deterministic build."""

    evidence: ReleaseReferenceEvidence
    terminal_evidence_package: SealedPackage
    promotion_assessment_package: SealedPackage
    report_package: SealedPackage
    packages: tuple[tuple[str, SealedPackage], ...]

    def package_map(self) -> dict[str, SealedPackage]:
        return dict(self.packages)

    def canonical_bytes(self) -> bytes:
        """Return the strict retained archive without rebuilding the reference."""

        return serialize_release_reference_archive(self)


def _package_role(package: SealedPackage) -> str:
    run_type = read_sealed_calculation(package).run_type
    try:
        return {
            RunType.DAILY_RISK: "CURRENT_RISK",
            RunType.BACKTEST_PROTOCOL: "PROTOCOL",
            RunType.BACKTEST_FORECAST: "FORECAST",
            RunType.HPL_REALIZATION: "REALIZATION",
            RunType.TOTAL_RETURN_REALIZATION: "REALIZATION",
            RunType.BACKTEST_EVALUATION_SNAPSHOT: "EVALUATION",
            RunType.BACKTEST_EVIDENCE: "TERMINAL_EVIDENCE",
            RunType.BACKTEST_PROMOTION_ASSESSMENT: "PROMOTION_ASSESSMENT_INPUT",
            RunType.REPORT_RENDER: "JOINED_V2_REPORT",
        }[run_type]
    except KeyError:
        raise _error("RELEASE_REFERENCE_PACKAGE_INVALID", "run_type") from None


def _packages_by_role_exact(
    packages: Mapping[str, SealedPackage],
) -> dict[str, tuple[SealedPackage, ...]]:
    if len(packages) != _REFERENCE_CARDINALITIES["package_record_count"]:
        raise _error("RELEASE_REFERENCE_PACKAGE_MISMATCH", "package_count")
    grouped: dict[str, list[SealedPackage]] = {role: [] for role in _PACKAGE_ROLES}
    for attempt_id, package in packages.items():
        if type(attempt_id) is not str or package.attempt_id != attempt_id:
            raise _error("RELEASE_REFERENCE_PACKAGE_MISMATCH", "attempt_id")
        grouped[_package_role(package)].append(package)
    observed = {role: len(rows) for role, rows in grouped.items()}
    if observed != _REFERENCE_ROLE_COUNTS:
        raise _error("RELEASE_REFERENCE_PACKAGE_MISMATCH", "role_counts")
    return {
        role: tuple(sorted(rows, key=lambda package: package.attempt_id))
        for role, rows in grouped.items()
    }


def _current_risk_result_payload(package: SealedPackage) -> dict[str, object]:
    calculation = read_sealed_calculation(package)
    parameters = cast(dict[str, object], json.loads(calculation.calculation_parameters_json))
    return_snapshot_id = parameters.get("return_snapshot_id")
    if (
        calculation.run_type is not RunType.DAILY_RISK
        or calculation.market_snapshot_id is None
        or calculation.portfolio_snapshot_id is None
        or type(return_snapshot_id) is not str
    ):
        raise _error("RELEASE_REFERENCE_RESULT_ENVELOPE_MISMATCH", "CURRENT_RISK")
    fixture_id = canonical_sha256_id(
        {
            "integration_id": LOCAL_MVP_INTEGRATION_ID,
            "market_snapshot_id": calculation.market_snapshot_id,
            "portfolio_snapshot_id": calculation.portfolio_snapshot_id,
            "return_snapshot_id": return_snapshot_id,
            "root_seed": LOCAL_MVP_ROOT_SEED,
        }
    )
    extension = validate_retail_result_package(package)
    fit_order = {
        "delta-normal": 0,
        "historical-simulation": 1,
        "filtered-historical-simulation": 2,
        "student-t": 3,
    }
    fit_payloads = tuple(fit.payload() for fit in extension.advanced_risk.fits)
    if len(fit_payloads) != len(fit_order) or {
        row.get("registered_model_slug") for row in fit_payloads
    } != set(fit_order):
        raise _error("RELEASE_REFERENCE_RESULT_ENVELOPE_MISMATCH", "CURRENT_RISK")
    ordered = sorted(
        fit_payloads,
        key=lambda row: fit_order[cast(str, row["registered_model_slug"])],
    )
    fitted_model_ids = [row.get("fitted_model_id") for row in ordered]
    if any(type(value) is not str for value in fitted_model_ids):
        raise _error("RELEASE_REFERENCE_RESULT_ENVELOPE_MISMATCH", "CURRENT_RISK")
    return {
        "local_mvp_result_id": canonical_sha256_id(
            {
                "fixture_id": fixture_id,
                "fitted_model_ids": fitted_model_ids,
                "integration_id": LOCAL_MVP_INTEGRATION_ID,
            }
        )
    }


def _validate_reference_result_envelopes(
    by_role: Mapping[str, tuple[SealedPackage, ...]],
) -> None:
    fixed: dict[str, dict[str, object]] = {
        "PROTOCOL": {"protocol_available": True},
        "FORECAST": {"forecast_available": True},
        "REALIZATION": {"realization_available": True},
        "EVALUATION": {"evaluation_complete": True},
        "TERMINAL_EVIDENCE": {"evidence_available": True},
        "PROMOTION_ASSESSMENT_INPUT": {"assessment_available": True},
    }
    expected: dict[str, dict[str, object]] = {
        "CURRENT_RISK": _current_risk_result_payload(by_role["CURRENT_RISK"][0]),
        **fixed,
        "JOINED_V2_REPORT": {
            "report_artifacts": sorted(
                (
                    JOINED_REPORT_CONTEXT_PATH,
                    JOINED_REPORT_HTML_PATH,
                    JOINED_REPORT_RECONCILIATION_PATH,
                )
            ),
            "source_attempt_id": by_role["TERMINAL_EVIDENCE"][0].attempt_id,
        },
    }
    for role, packages in by_role.items():
        expected_payload = expected[role]
        for package in packages:
            try:
                observed = json.loads(package.result_envelope.financial_payload_json)
            except json.JSONDecodeError:
                raise _error("RELEASE_REFERENCE_RESULT_ENVELOPE_MISMATCH", role) from None
            if observed != expected_payload:
                raise _error("RELEASE_REFERENCE_RESULT_ENVELOPE_MISMATCH", role)


def _promotion_states_from_package(
    package: SealedPackage,
) -> tuple[tuple[int, str, str, str], ...]:
    document = validate_backtest_package(package).document("promotion-assessment")
    if type(document) is not dict or type(document.get("assessments")) is not list:
        raise _error("RELEASE_REFERENCE_EVIDENCE_MISMATCH", "promotion_assessment")
    try:
        states = tuple(
            sorted(
                (
                    cast(int, row["horizon_sessions"]),
                    cast(str, row["model_id"]),
                    cast(str, row["evaluation_method"]),
                    cast(str, row["candidate_state"]),
                )
                for row in cast(list[dict[str, object]], document["assessments"])
            )
        )
    except (KeyError, TypeError):
        raise _error("RELEASE_REFERENCE_EVIDENCE_MISMATCH", "promotion_assessment") from None
    return states


def _derive_reference_cardinalities(
    by_role: Mapping[str, tuple[SealedPackage, ...]],
) -> dict[str, int]:
    protocol = validate_backtest_package(by_role["PROTOCOL"][0])
    schedule = protocol.table("schedule").rows
    schedule_keys = tuple(
        (cast(int, row["horizon_sessions"]), cast(int, row["expected_schedule_index"]))
        for row in schedule
    )
    expected_schedule = tuple((horizon, index) for horizon in (1, 10) for index in range(41))
    calendar = USEquitiesCalendar()
    if schedule_keys != expected_schedule or any(
        row["forecast_information_cutoff_at"]
        != calendar.session(cast(date, row["forecast_origin_session"])).close_at
        or cast(date, row["target_session"]) <= cast(date, row["forecast_origin_session"])
        for row in schedule
    ):
        raise _error("RELEASE_REFERENCE_EVIDENCE_MISMATCH", "schedule")

    evaluation = validate_backtest_package(by_role["EVALUATION"][0]).document("backtest-evaluation")
    evidence = validate_backtest_package(by_role["TERMINAL_EVIDENCE"][0]).document(
        "backtest-evidence"
    )
    if type(evaluation) is not dict or type(evidence) is not dict:
        raise _error("RELEASE_REFERENCE_EVIDENCE_MISMATCH", "backtest_documents")
    ten_session = evidence.get("ten_session_evidence")
    if (
        type(ten_session) is not list
        or len(ten_session) != 2
        or any(type(row) is not dict for row in ten_session)
    ):
        raise _error("RELEASE_REFERENCE_EVIDENCE_MISMATCH", "ten_session_evidence")
    ten_rows = cast(list[dict[str, object]], ten_session)
    complete_counts = {row.get("complete_origin_count") for row in ten_rows}
    exclusion_counts = {row.get("short_segment_exclusion_count") for row in ten_rows}
    observed = {
        "origin_count": len({index for _horizon, index in schedule_keys}),
        "schedule_row_count": len(schedule),
        "forecast_package_count": len(by_role["FORECAST"]),
        "realization_package_count": len(by_role["REALIZATION"]),
        "included_observation_count": evaluation.get("included_row_count"),
        "complete_ten_session_origin_count": (
            next(iter(complete_counts)) if len(complete_counts) == 1 else None
        ),
        "short_segment_exclusion_count": (
            next(iter(exclusion_counts)) if len(exclusion_counts) == 1 else None
        ),
    }
    if any(
        type(value) is not int or value != _REFERENCE_CARDINALITIES[field]
        for field, value in observed.items()
    ):
        raise _error("RELEASE_REFERENCE_EVIDENCE_MISMATCH", "cardinalities")
    return cast(dict[str, int], observed)


def _reference_lineage(
    records: tuple[ReferencePackageRecord, ...],
) -> ReferenceLineage:
    return ReferenceLineage(
        code_source_id=_CODE_SOURCE_ID,
        code_source_digest=canonical_sha256_id({"code_source_id": _CODE_SOURCE_ID}),
        dependency_lock_id="uv-lock-2026-08-08-v1",
        dependency_lock_digest=canonical_sha256_id({"dependency_lock_id": "uv-lock-2026-08-08-v1"}),
        configuration_id=_CONFIGURATION_ID,
        configuration_digest=canonical_sha256_id({"configuration_id": _CONFIGURATION_ID}),
        fixture_id=RELEASE_REFERENCE_FIXTURE_V1,
        fixture_digest=canonical_sha256_id(
            {"package_record_ids": [row.package_record_id for row in records]}
        ),
        command_id="BUILD_RELEASE_REFERENCE_EVIDENCE_V1",
        command_digest=canonical_sha256_id({"command": "BUILD_RELEASE_REFERENCE_EVIDENCE_V1"}),
        environment_class="SYNTHETIC_SHAREABLE_REFERENCE",
        numerical_profile_id="NUMERICAL_V1",
    )


def validate_reference_shareability(files: object) -> None:
    """Reject private, credential, or licensed-raw markers from retained evidence."""

    if not isinstance(files, Mapping) or not files:
        raise _error("RELEASE_REFERENCE_SHAREABILITY_FAILED", "files")
    forbidden = (
        b"/users/",
        b"authorization: bearer",
        b"begin private key",
        b"licensed_raw_provider_payload",
        b"private_portfolio",
        b"tiingo_token",
    )
    for raw_path, raw_content in cast(Mapping[object, object], files).items():
        path = _safe_path(raw_path, field="shareable_path")
        if type(raw_content) is not bytes or any(
            marker in raw_content.lower() for marker in forbidden
        ):
            raise _error("RELEASE_REFERENCE_SHAREABILITY_FAILED", path)


def _assert_shareable_packages(packages: Mapping[str, SealedPackage]) -> None:
    for attempt_id, package in packages.items():
        checked = validate_sealed_package(package)
        if attempt_id != checked.attempt_id:
            raise _error("RELEASE_REFERENCE_PACKAGE_MISMATCH", "attempt_id")
        validate_reference_shareability(
            {artifact.relative_path: artifact.content for artifact in checked.files}
        )


def _render_reference_report(
    state: _ReferenceGraphState,
    packages: Mapping[str, SealedPackage],
) -> tuple[SealedPackage, dict[str, object], tuple[dict[str, object], ...], bytes]:
    attempt_reader = ExactAttemptReader(packages)
    backtest_reader = PersistenceJoinedBacktestReader(attempt_reader)
    report_at = max(
        _EVIDENCE_AT + timedelta(minutes=1),
        state.terminal_evidence.calculation.as_of_timestamp + timedelta(minutes=1),
    )
    attempt_ids = iter(
        (
            "72000000-0000-4000-8000-000000000001",
            "72000000-0000-4000-8000-000000000002",
        )
    )
    renderer = DeterministicJoinedReviewerReportRenderer(
        attempt_reader=attempt_reader,
        backtest_reader=backtest_reader,
        reporting_code_source_id="release-reference-report-v1",
        dependency_lock_id="uv-lock-2026-08-08-v1",
        numerical_execution_profile_id="SYNTHETIC_SHAREABLE_REFERENCE_V1",
        attempt_id_factory=lambda: next(attempt_ids),
        clock=lambda: report_at,
    )
    report = renderer.render(state.evidence)
    retry = renderer.render(state.evidence)
    retained_paths = (
        JOINED_REPORT_CONTEXT_PATH,
        JOINED_REPORT_HTML_PATH,
        JOINED_REPORT_RECONCILIATION_PATH,
    )
    if (
        retry.attempt_id == report.attempt_id
        or retry.calculation_id != report.calculation_id
        or any(
            read_sealed_artifact(retry, path) != read_sealed_artifact(report, path)
            for path in retained_paths
        )
    ):
        raise _error("RELEASE_REFERENCE_REPORT_NONDETERMINISTIC", "retry_artifacts")
    try:
        context = cast(
            dict[str, object],
            json.loads(read_sealed_artifact(report, JOINED_REPORT_CONTEXT_PATH)),
        )
        reconciliation = tuple(
            cast(
                list[dict[str, object]],
                json.loads(read_sealed_artifact(report, JOINED_REPORT_RECONCILIATION_PATH)),
            )
        )
        html = read_sealed_artifact(report, JOINED_REPORT_HTML_PATH)
    except (json.JSONDecodeError, TypeError, ValueError):
        raise _error("RELEASE_REFERENCE_REPORT_INVALID", "artifacts") from None
    if (
        not reconciliation
        or {row.get("source_alias") for row in reconciliation} != {"CURRENT_RISK", "BACKTEST"}
        or html.lower().find(b"<script") >= 0
        or b"http://" in html.lower()
        or b"https://" in html.lower()
    ):
        raise _error("RELEASE_REFERENCE_REPORT_INVALID", "closed_content")
    return report, context, reconciliation, html


@cache
def build_release_reference_evidence() -> ReleaseReferenceBuild:
    """Build and validate the stable synthetic M7 walk-forward/report evidence."""

    state = _build_production_reference_graph_state()
    promotion = _build_promotion_assessment_input(state)
    packages = {**state.packages, promotion.attempt_id: promotion}
    report, context, reconciliation, html = _render_reference_report(state, packages)
    packages[report.attempt_id] = report
    _assert_shareable_packages(packages)
    records = tuple(
        sorted(
            (
                ReferencePackageRecord(_package_role(package), package)
                for package in packages.values()
            ),
            key=lambda row: (row.role, row.calculation_id, row.attempt_id),
        )
    )
    cells = tuple(
        sorted(
            (ReferenceSourceCell(row) for row in reconciliation),
            key=lambda row: (row.report_element_id, row.source_cell_id),
        )
    )
    by_role = _packages_by_role_exact(packages)
    cardinalities = _derive_reference_cardinalities(by_role)
    states = _promotion_states_from_package(promotion)
    lineage = _reference_lineage(records)
    terminal_parameters = cast(
        dict[str, object],
        json.loads(read_sealed_calculation(state.evidence).calculation_parameters_json),
    )
    evidence = ReleaseReferenceEvidence(
        lineage=lineage,
        package_records=records,
        source_cells=cells,
        **cardinalities,
        current_risk_source_cell_count=sum(row.source_alias == "CURRENT_RISK" for row in cells),
        backtest_source_cell_count=sum(row.source_alias == "BACKTEST" for row in cells),
        terminal_evidence_digest=canonical_sha256_id(terminal_parameters),
        report_html_digest=_digest_bytes(html),
        report_context_digest=canonical_sha256_id(context),
        report_reconciliation_digest=canonical_sha256_id(list(reconciliation)),
        promotion_states=states,
    )
    result = ReleaseReferenceBuild(
        evidence=evidence,
        terminal_evidence_package=state.evidence,
        promotion_assessment_package=promotion,
        report_package=report,
        packages=tuple(sorted(packages.items())),
    )
    return result


def validate_release_reference_evidence(
    value: object,
) -> ReleaseReferenceBuild:
    """Revalidate graph, report, inventories, source cells, and ineligibility."""

    if type(value) is not ReleaseReferenceBuild:
        raise _error("RELEASE_REFERENCE_EVIDENCE_INVALID", "build")
    build = value
    packages = build.package_map()
    if (
        len(packages) != len(build.packages)
        or build.packages != tuple(sorted(build.packages))
        or any(attempt_id != package.attempt_id for attempt_id, package in build.packages)
    ):
        raise _error("RELEASE_REFERENCE_PACKAGE_MISMATCH", "package_order")
    _assert_shareable_packages(packages)
    if (
        packages.get(build.terminal_evidence_package.attempt_id) != build.terminal_evidence_package
        or packages.get(build.promotion_assessment_package.attempt_id)
        != build.promotion_assessment_package
        or packages.get(build.report_package.attempt_id) != build.report_package
    ):
        raise _error("RELEASE_REFERENCE_PACKAGE_MISMATCH", "package_inventory")
    by_role = _packages_by_role_exact(packages)
    _validate_reference_result_envelopes(by_role)
    validate_backtest_graph(
        BacktestPackageDependencies(
            protocol=by_role["PROTOCOL"][0],
            forecasts=by_role["FORECAST"],
            realizations=by_role["REALIZATION"],
            evaluation=by_role["EVALUATION"][0],
            evidence=by_role["TERMINAL_EVIDENCE"][0],
            promotion_assessment=by_role["PROMOTION_ASSESSMENT_INPUT"][0],
            current_risk=by_role["CURRENT_RISK"][0],
        )
    )
    attempt_reader = ExactAttemptReader(packages)
    validated = validate_joined_reviewer_report(
        build.report_package,
        build.terminal_evidence_package,
        attempt_reader=attempt_reader,
        backtest_reader=PersistenceJoinedBacktestReader(attempt_reader),
    )
    observed_cells = tuple(
        sorted(
            (ReferenceSourceCell(row) for row in validated.reconciliation),
            key=lambda row: (row.report_element_id, row.source_cell_id),
        )
    )
    observed_records = tuple(
        sorted(
            (
                ReferencePackageRecord(_package_role(package), package)
                for package in packages.values()
            ),
            key=lambda row: (row.role, row.calculation_id, row.attempt_id),
        )
    )
    cardinalities = _derive_reference_cardinalities(by_role)
    terminal_parameters = cast(
        dict[str, object],
        json.loads(
            read_sealed_calculation(build.terminal_evidence_package).calculation_parameters_json
        ),
    )
    if (
        observed_cells != build.evidence.source_cells
        or observed_records != build.evidence.package_records
        or build.evidence.lineage != _reference_lineage(observed_records)
        or _promotion_states_from_package(build.promotion_assessment_package)
        != build.evidence.promotion_states
        or any(
            getattr(build.evidence, field) != observed for field, observed in cardinalities.items()
        )
        or build.evidence.current_risk_source_cell_count
        != sum(row.source_alias == "CURRENT_RISK" for row in observed_cells)
        or build.evidence.backtest_source_cell_count
        != sum(row.source_alias == "BACKTEST" for row in observed_cells)
        or canonical_sha256_id(terminal_parameters) != build.evidence.terminal_evidence_digest
        or _digest_bytes(validated.html) != build.evidence.report_html_digest
        or canonical_sha256_id(validated.context) != build.evidence.report_context_digest
        or canonical_sha256_id(list(validated.reconciliation))
        != build.evidence.report_reconciliation_digest
        or build.evidence.release_eligible
    ):
        raise _error("RELEASE_REFERENCE_EVIDENCE_MISMATCH", "retained_evidence")
    build.evidence.canonical_payload()
    return build


def _archive_duplicate_checked_object(
    pairs: list[tuple[str, object]],
) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate object key")
        result[key] = value
    return result


def _archive_bounded_int(token: str) -> int:
    digits = token[1:] if token.startswith("-") else token
    if len(digits) > 155:
        raise ValueError("integer exceeds archive bound")
    value = int(token)
    if abs(value) >= 2**512:
        raise ValueError("integer exceeds archive bound")
    return value


def _archive_finite_float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("non-finite archive float")
    return value


def _archive_reject_constant(_token: str) -> object:
    raise ValueError("non-finite archive constant")


def _parse_canonical_archive_json(
    content: object,
    *,
    field: str,
    maximum_bytes: int,
) -> object:
    if type(content) is not bytes or not content or len(content) > maximum_bytes:
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", field)
    try:
        parsed = json.loads(
            content,
            object_pairs_hook=_archive_duplicate_checked_object,
            parse_constant=_archive_reject_constant,
            parse_float=_archive_finite_float,
            parse_int=_archive_bounded_int,
        )
        if canonical_json_bytes(parsed) != content:
            raise ValueError("archive JSON is not canonical")
    except (
        UnicodeError,
        json.JSONDecodeError,
        TypeError,
        ValueError,
        OverflowError,
        RecursionError,
    ):
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", field) from None
    return parsed


def _archive_object(value: object, *, field: str) -> dict[str, object]:
    if type(value) is not dict:
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", field)
    return cast(dict[str, object], value)


def _archive_list(value: object, *, field: str) -> list[object]:
    if type(value) is not list:
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", field)
    return cast(list[object], value)


def _archive_exact_keys(
    row: Mapping[str, object],
    expected: set[str],
    *,
    field: str,
) -> None:
    if set(row) != expected:
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", field)


def _archive_lineage(value: object) -> ReferenceLineage:
    row = _archive_object(value, field="evidence.lineage")
    _archive_exact_keys(
        row,
        {
            "code_source_digest",
            "code_source_id",
            "command_digest",
            "command_id",
            "configuration_digest",
            "configuration_id",
            "dependency_lock_digest",
            "dependency_lock_id",
            "environment_class",
            "fixture_digest",
            "fixture_id",
            "lineage_id",
            "numerical_profile_id",
        },
        field="evidence.lineage",
    )
    lineage = ReferenceLineage(
        code_source_id=row["code_source_id"],
        code_source_digest=row["code_source_digest"],
        dependency_lock_id=row["dependency_lock_id"],
        dependency_lock_digest=row["dependency_lock_digest"],
        configuration_id=row["configuration_id"],
        configuration_digest=row["configuration_digest"],
        fixture_id=row["fixture_id"],
        fixture_digest=row["fixture_digest"],
        command_id=row["command_id"],
        command_digest=row["command_digest"],
        environment_class=row["environment_class"],
        numerical_profile_id=row["numerical_profile_id"],
    )
    if lineage.canonical_payload() != row:
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "evidence.lineage")
    return lineage


_ARCHIVE_EVIDENCE_KEYS: Final = {
    "backtest_source_cell_count",
    "complete_ten_session_origin_count",
    "contract_id",
    "current_risk_source_cell_count",
    "evidence_id",
    "forecast_package_count",
    "included_observation_count",
    "limitation_codes",
    "lineage",
    "origin_count",
    "package_record_ids",
    "promotion_states",
    "realization_package_count",
    "release_eligible",
    "report_context_digest",
    "report_html_digest",
    "report_reconciliation_digest",
    "schedule_row_count",
    "short_segment_exclusion_count",
    "source_cell_ids",
    "terminal_evidence_digest",
}


def _archive_digest_list(
    value: object,
    *,
    expected_length: int,
    field: str,
) -> tuple[str, ...]:
    rows = _archive_list(value, field=field)
    if len(rows) != expected_length:
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", field)
    digests = tuple(_digest(item, field=field) for item in rows)
    if len(set(digests)) != len(digests):
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", field)
    return digests


def _parse_archive_evidence(
    value: object,
) -> tuple[dict[str, object], ReferenceLineage, tuple[str, ...]]:
    row = _archive_object(value, field="evidence")
    _archive_exact_keys(row, _ARCHIVE_EVIDENCE_KEYS, field="evidence")
    if (
        row["contract_id"] != RELEASE_REFERENCE_EVIDENCE_V1
        or row["release_eligible"] is not False
        or row["limitation_codes"]
        != [
            "RECONSTRUCTED_RESEARCH_NOT_PROMOTION_ELIGIBLE",
            "SYNTHETIC_REFERENCE_ONLY",
        ]
    ):
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "evidence.contract")
    for field in (
        "origin_count",
        "schedule_row_count",
        "forecast_package_count",
        "realization_package_count",
        "included_observation_count",
        "complete_ten_session_origin_count",
        "short_segment_exclusion_count",
        "current_risk_source_cell_count",
        "backtest_source_cell_count",
    ):
        if type(row[field]) is not int or row[field] != _REFERENCE_CARDINALITIES[field]:
            raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", f"evidence.{field}")
    for field in (
        "evidence_id",
        "report_context_digest",
        "report_html_digest",
        "report_reconciliation_digest",
        "terminal_evidence_digest",
    ):
        _digest(row[field], field=f"evidence.{field}")
    package_record_ids = _archive_digest_list(
        row["package_record_ids"],
        expected_length=_REFERENCE_CARDINALITIES["package_record_count"],
        field="evidence.package_record_ids",
    )
    _archive_digest_list(
        row["source_cell_ids"],
        expected_length=_REFERENCE_CARDINALITIES["source_cell_count"],
        field="evidence.source_cell_ids",
    )
    raw_states = _archive_list(row["promotion_states"], field="evidence.promotion_states")
    if len(raw_states) != _REFERENCE_CARDINALITIES["promotion_state_count"]:
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "evidence.promotion_states")
    states: list[tuple[int, str, str, str]] = []
    for index, value_row in enumerate(raw_states):
        state = _archive_object(value_row, field=f"evidence.promotion_states[{index}]")
        _archive_exact_keys(
            state,
            {"candidate_state", "evaluation_method", "horizon_sessions", "model_id"},
            field=f"evidence.promotion_states[{index}]",
        )
        if (
            type(state["horizon_sessions"]) is not int
            or state["horizon_sessions"] not in {1, 10}
            or state["candidate_state"] != "INELIGIBLE_EVIDENCE_MODE"
        ):
            raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "evidence.promotion_states")
        states.append(
            (
                state["horizon_sessions"],
                _text(state["model_id"], field="evidence.promotion_states.model_id"),
                _text(
                    state["evaluation_method"],
                    field="evidence.promotion_states.evaluation_method",
                ),
                _text(
                    state["candidate_state"],
                    field="evidence.promotion_states.candidate_state",
                ),
            )
        )
    if tuple(states) != tuple(sorted(states)):
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "evidence.promotion_states")
    lineage = _archive_lineage(row["lineage"])
    identity_payload = {
        key: item for key, item in row.items() if key not in {"contract_id", "evidence_id"}
    }
    if canonical_sha256_id(identity_payload) != row["evidence_id"]:
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "evidence.evidence_id")
    return row, lineage, package_record_ids


def _archive_file_payload(file: ArtifactFile) -> dict[str, object]:
    if len(file.content) > _REFERENCE_ARCHIVE_MAX_ARTIFACT_BYTES:
        raise _error("RELEASE_REFERENCE_ARCHIVE_SIZE_EXCEEDED", file.relative_path)
    return {
        "content_base64": base64.b64encode(file.content).decode("ascii"),
        "digest": _digest_bytes(file.content),
        "path": file.relative_path,
        "size_bytes": len(file.content),
    }


def _archive_package_payload(
    record: ReferencePackageRecord,
    package: SealedPackage,
) -> dict[str, object]:
    record.validate_package(package)
    if len(package.files) > _REFERENCE_ARCHIVE_MAX_FILES_PER_PACKAGE:
        raise _error("RELEASE_REFERENCE_ARCHIVE_SIZE_EXCEEDED", package.attempt_id)
    failure = package.result_envelope.failure_code
    return {
        "attempt_id": package.attempt_id,
        "calculation_id": package.calculation_id,
        "failure_code": None if failure is None else str(failure),
        "files": [_archive_file_payload(file) for file in package.files],
        "financial_payload": json.loads(package.result_envelope.financial_payload_json),
        "package_record_id": record.package_record_id,
        "role": record.role,
    }


def serialize_release_reference_archive(value: object) -> bytes:
    """Serialize one validated reference into its canonical retained archive bytes."""

    build = validate_release_reference_evidence(value)
    package_map = build.package_map()
    decoded_size = sum(
        len(file.content) for package in package_map.values() for file in package.files
    )
    if decoded_size > _REFERENCE_ARCHIVE_MAX_DECODED_BYTES:
        raise _error("RELEASE_REFERENCE_ARCHIVE_SIZE_EXCEEDED", "decoded_content")
    body = {
        "contract_id": RELEASE_REFERENCE_ARCHIVE_V1,
        "evidence": build.evidence.canonical_payload(),
        "packages": [
            _archive_package_payload(record, package_map[record.attempt_id])
            for record in build.evidence.package_records
        ],
    }
    payload = {"archive_id": canonical_sha256_id(body), **body}
    content = canonical_json_bytes(payload)
    if len(content) > _REFERENCE_ARCHIVE_MAX_BYTES:
        raise _error("RELEASE_REFERENCE_ARCHIVE_SIZE_EXCEEDED", "archive")
    validate_reference_shareability({"release-reference-archive.v1.json": content})
    return content


def _parse_calculation_manifest(content: bytes) -> CalculationIdentity:
    manifest = _archive_object(
        _parse_canonical_archive_json(
            content,
            field="package.calculation_manifest",
            maximum_bytes=_REFERENCE_ARCHIVE_MAX_ARTIFACT_BYTES,
        ),
        field="package.calculation_manifest",
    )
    _archive_exact_keys(
        manifest,
        {"calculation_id", "calculation_identity_payload"},
        field="package.calculation_manifest",
    )
    payload = _archive_object(
        manifest["calculation_identity_payload"],
        field="package.calculation_identity_payload",
    )
    raw_run_type = payload.get("run_type")
    if type(raw_run_type) is not str:
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.run_type")
    try:
        calculation = CalculationIdentity(
            run_type=RunType(raw_run_type),
            as_of_timestamp=parse_aware_instant(payload.get("as_of_timestamp")),
            calculation_parameters=payload.get("calculation_parameters"),
            code_source_id=payload.get("code_source_id"),
            configuration_id=payload.get("configuration_id"),
            market_snapshot_id=payload.get("market_snapshot_id"),
            portfolio_snapshot_id=payload.get("portfolio_snapshot_id"),
        )
    except ValueError:
        raise _error(
            "RELEASE_REFERENCE_ARCHIVE_INVALID", "package.calculation_identity_payload"
        ) from None
    if content != canonical_json_bytes(
        {
            "calculation_id": calculation.calculation_id,
            "calculation_identity_payload": calculation.canonical_payload(),
        }
    ):
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.calculation_manifest")
    return calculation


def _parse_attempt_manifest(content: bytes, calculation: CalculationIdentity) -> AttemptRecord:
    manifest = _archive_object(
        _parse_canonical_archive_json(
            content,
            field="package.attempt_manifest",
            maximum_bytes=_REFERENCE_ARCHIVE_MAX_ARTIFACT_BYTES,
        ),
        field="package.attempt_manifest",
    )
    _archive_exact_keys(
        manifest,
        {
            "attempt_id",
            "calculation_id",
            "comparison_availability",
            "comparison_reason",
            "events",
            "failure_code",
            "status",
        },
        field="package.attempt_manifest",
    )
    events: list[AttemptEvent] = []
    for index, raw_event in enumerate(
        _archive_list(manifest["events"], field="package.attempt_manifest.events")
    ):
        event = _archive_object(raw_event, field=f"package.attempt_manifest.events[{index}]")
        _archive_exact_keys(
            event,
            {"event_at", "sequence_number", "status"},
            field=f"package.attempt_manifest.events[{index}]",
        )
        raw_status = event["status"]
        if type(raw_status) is not str:
            raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.attempt_status")
        try:
            events.append(
                AttemptEvent(
                    event["sequence_number"],
                    AttemptStatus(raw_status),
                    parse_aware_instant(event["event_at"]),
                )
            )
        except ValueError:
            raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.attempt_event") from None
    try:
        attempt = AttemptRecord(manifest["calculation_id"], manifest["attempt_id"], events)
    except ValueError:
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.attempt_manifest") from None
    if (
        not attempt.is_terminal
        or attempt.calculation_id != calculation.calculation_id
        or manifest["status"] != attempt.status.value
    ):
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.attempt_manifest")
    return attempt


def _parse_archive_schema_catalog(content: bytes) -> dict[str, str]:
    seal = _archive_object(
        _parse_canonical_archive_json(
            content,
            field="package.seal",
            maximum_bytes=_REFERENCE_ARCHIVE_MAX_ARTIFACT_BYTES,
        ),
        field="package.seal",
    )
    _archive_exact_keys(
        seal,
        {
            "attempt_id",
            "attempt_manifest_hash",
            "attempt_status",
            "calculation_id",
            "calculation_manifest_hash",
            "checksum_manifest_hash",
            "schema_catalog",
            "seal_version",
        },
        field="package.seal",
    )
    rows = _archive_list(seal["schema_catalog"], field="package.schema_catalog")
    catalog: dict[str, str] = {}
    ordered: list[tuple[str, str]] = []
    for index, raw_row in enumerate(rows):
        row = _archive_object(raw_row, field=f"package.schema_catalog[{index}]")
        _archive_exact_keys(
            row,
            {"schema_name", "schema_version"},
            field=f"package.schema_catalog[{index}]",
        )
        name = _text(row["schema_name"], field="package.schema_name")
        version = _text(row["schema_version"], field="package.schema_version")
        if name in catalog:
            raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.schema_catalog")
        catalog[name] = version
        ordered.append((name, version))
    if tuple(ordered) != tuple(sorted(ordered)):
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.schema_catalog")
    return catalog


def _decode_archive_files(value: object) -> tuple[tuple[ArtifactFile, ...], int]:
    rows = _archive_list(value, field="package.files")
    if not rows or len(rows) > _REFERENCE_ARCHIVE_MAX_FILES_PER_PACKAGE:
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.files")
    files: list[ArtifactFile] = []
    total = 0
    for index, raw_row in enumerate(rows):
        row = _archive_object(raw_row, field=f"package.files[{index}]")
        _archive_exact_keys(
            row,
            {"content_base64", "digest", "path", "size_bytes"},
            field=f"package.files[{index}]",
        )
        path = _safe_path(row["path"], field="package.file_path")
        size = row["size_bytes"]
        encoded = row["content_base64"]
        if (
            type(size) is not int
            or size < 0
            or size > _REFERENCE_ARCHIVE_MAX_ARTIFACT_BYTES
            or type(encoded) is not str
            or len(encoded) > 4 * ((_REFERENCE_ARCHIVE_MAX_ARTIFACT_BYTES + 2) // 3)
        ):
            raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.file_content")
        try:
            content = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.file_base64") from None
        if (
            len(content) != size
            or base64.b64encode(content).decode("ascii") != encoded
            or _digest_bytes(content) != _digest(row["digest"], field="package.file_digest")
        ):
            raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.file_content")
        files.append(ArtifactFile(path, content))
        total += len(content)
    if tuple(file.relative_path for file in files) != tuple(
        sorted(file.relative_path for file in files)
    ) or len({file.relative_path for file in files}) != len(files):
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.file_order")
    if not _REFERENCE_ARCHIVE_RESERVED_PATHS.issubset({file.relative_path for file in files}):
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.reserved_files")
    return tuple(files), total


def _parse_archive_package(
    value: object,
) -> tuple[SealedPackage, ReferencePackageRecord, int]:
    row = _archive_object(value, field="package")
    _archive_exact_keys(
        row,
        {
            "attempt_id",
            "calculation_id",
            "failure_code",
            "files",
            "financial_payload",
            "package_record_id",
            "role",
        },
        field="package",
    )
    role = _text(row["role"], field="package.role")
    if role not in _PACKAGE_ROLES:
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.role")
    files, decoded_size = _decode_archive_files(row["files"])
    file_map = {file.relative_path: file.content for file in files}
    calculation = _parse_calculation_manifest(file_map[CALCULATION_MANIFEST_PATH])
    attempt = _parse_attempt_manifest(file_map[ATTEMPT_MANIFEST_PATH], calculation)
    financial_payload = _archive_object(row["financial_payload"], field="package.financial_payload")
    raw_failure = row["failure_code"]
    if raw_failure is not None and type(raw_failure) is not str:
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.failure_code")
    try:
        envelope = FinancialResultEnvelope(
            attempt,
            financial_payload,
            failure_code=(None if raw_failure is None else FailureCode(raw_failure)),
        )
        package = build_sealed_package(
            calculation,
            attempt,
            envelope,
            {
                path: content
                for path, content in file_map.items()
                if path not in _REFERENCE_ARCHIVE_RESERVED_PATHS
            },
            _parse_archive_schema_catalog(file_map[SEAL_PATH]),
        )
    except ValueError:
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.reconstruction") from None
    if (
        package.files != files
        or package.calculation_id != row["calculation_id"]
        or package.attempt_id != row["attempt_id"]
        or _package_role(package) != role
    ):
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.identity")
    record = ReferencePackageRecord(role, package)
    if record.package_record_id != _digest(
        row["package_record_id"], field="package.package_record_id"
    ):
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.package_record_id")
    return package, record, decoded_size


def _reference_evidence_from_archive_packages(
    *,
    lineage: ReferenceLineage,
    packages: Mapping[str, SealedPackage],
) -> ReleaseReferenceBuild:
    by_role = _packages_by_role_exact(packages)
    records = tuple(
        sorted(
            (
                ReferencePackageRecord(_package_role(package), package)
                for package in packages.values()
            ),
            key=lambda row: (row.role, row.calculation_id, row.attempt_id),
        )
    )
    if lineage != _reference_lineage(records):
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "evidence.lineage")
    report = by_role["JOINED_V2_REPORT"][0]
    terminal = by_role["TERMINAL_EVIDENCE"][0]
    promotion = by_role["PROMOTION_ASSESSMENT_INPUT"][0]
    context = _archive_object(
        _parse_canonical_archive_json(
            read_sealed_artifact(report, JOINED_REPORT_CONTEXT_PATH),
            field="report.context",
            maximum_bytes=_REFERENCE_ARCHIVE_MAX_ARTIFACT_BYTES,
        ),
        field="report.context",
    )
    raw_reconciliation = _archive_list(
        _parse_canonical_archive_json(
            read_sealed_artifact(report, JOINED_REPORT_RECONCILIATION_PATH),
            field="report.reconciliation",
            maximum_bytes=_REFERENCE_ARCHIVE_MAX_ARTIFACT_BYTES,
        ),
        field="report.reconciliation",
    )
    reconciliation = tuple(
        _archive_object(row, field="report.reconciliation.row") for row in raw_reconciliation
    )
    cells = tuple(
        sorted(
            (ReferenceSourceCell(row) for row in reconciliation),
            key=lambda row: (row.report_element_id, row.source_cell_id),
        )
    )
    terminal_parameters = cast(
        dict[str, object],
        json.loads(read_sealed_calculation(terminal).calculation_parameters_json),
    )
    cardinalities = _derive_reference_cardinalities(by_role)
    evidence = ReleaseReferenceEvidence(
        lineage=lineage,
        package_records=records,
        source_cells=cells,
        **cardinalities,
        current_risk_source_cell_count=sum(row.source_alias == "CURRENT_RISK" for row in cells),
        backtest_source_cell_count=sum(row.source_alias == "BACKTEST" for row in cells),
        terminal_evidence_digest=canonical_sha256_id(terminal_parameters),
        report_html_digest=_digest_bytes(read_sealed_artifact(report, JOINED_REPORT_HTML_PATH)),
        report_context_digest=canonical_sha256_id(context),
        report_reconciliation_digest=canonical_sha256_id(list(reconciliation)),
        promotion_states=_promotion_states_from_package(promotion),
    )
    build = ReleaseReferenceBuild(
        evidence=evidence,
        terminal_evidence_package=terminal,
        promotion_assessment_package=promotion,
        report_package=report,
        packages=tuple(sorted(packages.items())),
    )
    return validate_release_reference_evidence(build)


def parse_release_reference_archive(content: bytes) -> ReleaseReferenceBuild:
    """Strictly reconstruct and revalidate a retained reference without generation."""

    try:
        payload = _archive_object(
            _parse_canonical_archive_json(
                content,
                field="archive",
                maximum_bytes=_REFERENCE_ARCHIVE_MAX_BYTES,
            ),
            field="archive",
        )
        _archive_exact_keys(
            payload,
            {"archive_id", "contract_id", "evidence", "packages"},
            field="archive",
        )
        if payload["contract_id"] != RELEASE_REFERENCE_ARCHIVE_V1:
            raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "archive.contract_id")
        body = {key: value for key, value in payload.items() if key != "archive_id"}
        if canonical_sha256_id(body) != _digest(payload["archive_id"], field="archive.archive_id"):
            raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "archive.archive_id")
        evidence_payload, lineage, expected_record_ids = _parse_archive_evidence(
            payload["evidence"]
        )
        raw_packages = _archive_list(payload["packages"], field="packages")
        if len(raw_packages) != _REFERENCE_CARDINALITIES["package_record_count"]:
            raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "packages")
        entry_ids = tuple(
            _digest(
                _archive_object(row, field="package").get("package_record_id"),
                field="package.package_record_id",
            )
            for row in raw_packages
        )
        if entry_ids != expected_record_ids:
            raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.order")
        packages: dict[str, SealedPackage] = {}
        records: list[ReferencePackageRecord] = []
        decoded_size = 0
        for raw_package in raw_packages:
            package, record, package_size = _parse_archive_package(raw_package)
            if package.attempt_id in packages:
                raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.duplicate")
            packages[package.attempt_id] = package
            records.append(record)
            decoded_size += package_size
            if decoded_size > _REFERENCE_ARCHIVE_MAX_DECODED_BYTES:
                raise _error("RELEASE_REFERENCE_ARCHIVE_SIZE_EXCEEDED", "decoded_content")
        if tuple(record.package_record_id for record in records) != expected_record_ids or tuple(
            (record.role, record.calculation_id, record.attempt_id) for record in records
        ) != tuple(
            sorted((record.role, record.calculation_id, record.attempt_id) for record in records)
        ):
            raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "package.records")
        build = _reference_evidence_from_archive_packages(
            lineage=lineage,
            packages=packages,
        )
        if build.evidence.canonical_payload() != evidence_payload:
            raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "evidence.reconciliation")
        validate_reference_shareability({"release-reference-archive.v1.json": content})
        return build
    except ReleaseReferenceError as error:
        if error.code.startswith("RELEASE_REFERENCE_ARCHIVE") or error.code == (
            "RELEASE_REFERENCE_RESULT_ENVELOPE_MISMATCH"
        ):
            raise
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", error.field) from None
    except (KeyError, TypeError, ValueError, OverflowError, UnicodeError, RecursionError):
        raise _error("RELEASE_REFERENCE_ARCHIVE_INVALID", "archive") from None


__all__ = [
    "RELEASE_REFERENCE_ARCHIVE_V1",
    "RELEASE_REFERENCE_EVIDENCE_V1",
    "RELEASE_REFERENCE_FIXTURE_V1",
    "ReferenceLineage",
    "ReferencePackageRecord",
    "ReferenceSourceCell",
    "ReleaseReferenceBuild",
    "ReleaseReferenceError",
    "ReleaseReferenceEvidence",
    "build_real_joined_graph",
    "build_release_reference_evidence",
    "parse_release_reference_archive",
    "serialize_release_reference_archive",
    "validate_release_reference_evidence",
    "validate_reference_shareability",
]
