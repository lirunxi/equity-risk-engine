"""Deterministic synthetic walk-forward graph and joined V2 release evidence.

The module owns only shareable fixture inputs and release-evidence composition.
Financial values, backtest statistics, package semantics, source-cell reads, and HTML
rendering remain owned by their existing domain, persistence, presentation, and
reporting implementations.
"""

from __future__ import annotations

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

from equity_risk_engine.acquisition.contracts import ProviderResolutionRecord
from equity_risk_engine.api.contracts import ExactAttemptReader
from equity_risk_engine.application.retail_results import (
    RetailResultContextInput,
    calculate_and_seal_retail_results,
)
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
    AttemptRecord,
    CalculationIdentity,
    FinancialResultEnvelope,
    RunType,
)
from equity_risk_engine.domain.canonical import canonical_sha256_id
from equity_risk_engine.domain.market_time import (
    US_EQUITIES_CALENDAR_ID,
    US_EQUITIES_CALENDAR_VERSION,
    USEquitiesCalendar,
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
    SEAL_PATH,
    SealedPackage,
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


def _build_reference_graph_state(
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


def build_real_joined_graph(
    *, join_overrides: Mapping[str, object] | None = None
) -> tuple[SealedPackage, SealedPackage, dict[str, SealedPackage]]:
    """Return evidence, partial current risk, and every exact dependency by attempt ID."""

    state = _build_reference_graph_state(join_overrides=join_overrides)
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
        created_at=_PROTOCOL_AT - timedelta(minutes=2),
    )
    holdout = lock_holdout(holdout, draft, graph)
    holdout = open_and_spend_holdout(
        holdout,
        graph,
        opened_at=_PROTOCOL_AT + timedelta(minutes=1),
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
        if packages != package_order or {row.role for row in packages} != set(_PACKAGE_ROLES):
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
            "CURRENT_RISK_PARTIAL",
            "RECONSTRUCTED_RESEARCH_NOT_PROMOTION_ELIGIBLE",
            "SYNTHETIC_REFERENCE_ONLY",
        )
        values = {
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
            "release_eligible": self.release_eligible,
            "report_context_digest": self.report_context_digest,
            "report_html_digest": self.report_html_digest,
            "report_reconciliation_digest": self.report_reconciliation_digest,
            "source_cell_ids": [row.source_cell_id for row in self.source_cells],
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
        clock=lambda: _EVIDENCE_AT + timedelta(minutes=1),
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

    state = _build_reference_graph_state()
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
    assessment_document = validate_backtest_package(promotion).document("promotion-assessment")
    assessment_rows = cast(list[dict[str, object]], assessment_document["assessments"])
    states = tuple(
        sorted(
            (
                cast(int, row["horizon_sessions"]),
                cast(str, row["model_id"]),
                cast(str, row["evaluation_method"]),
                cast(str, row["candidate_state"]),
            )
            for row in assessment_rows
        )
    )
    lineage = ReferenceLineage(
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
    terminal_parameters = cast(
        dict[str, object],
        json.loads(read_sealed_calculation(state.evidence).calculation_parameters_json),
    )
    evidence = ReleaseReferenceEvidence(
        lineage=lineage,
        package_records=records,
        source_cells=cells,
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
    _assert_shareable_packages(packages)
    if (
        packages.get(build.terminal_evidence_package.attempt_id) != build.terminal_evidence_package
        or packages.get(build.promotion_assessment_package.attempt_id)
        != build.promotion_assessment_package
        or packages.get(build.report_package.attempt_id) != build.report_package
    ):
        raise _error("RELEASE_REFERENCE_PACKAGE_MISMATCH", "package_inventory")
    by_role: dict[str, list[SealedPackage]] = {}
    for package in packages.values():
        by_role.setdefault(_package_role(package), []).append(package)
    validate_backtest_graph(
        BacktestPackageDependencies(
            protocol=by_role["PROTOCOL"][0],
            forecasts=tuple(by_role["FORECAST"]),
            realizations=tuple(by_role["REALIZATION"]),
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
    if (
        observed_cells != build.evidence.source_cells
        or observed_records != build.evidence.package_records
        or _digest_bytes(validated.html) != build.evidence.report_html_digest
        or canonical_sha256_id(validated.context) != build.evidence.report_context_digest
        or canonical_sha256_id(list(validated.reconciliation))
        != build.evidence.report_reconciliation_digest
        or build.evidence.release_eligible
    ):
        raise _error("RELEASE_REFERENCE_EVIDENCE_MISMATCH", "retained_evidence")
    build.evidence.canonical_payload()
    return build


__all__ = [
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
    "validate_release_reference_evidence",
    "validate_reference_shareability",
]
