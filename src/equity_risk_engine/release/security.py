"""M7-003 provider, security, privacy, and accessibility evidence composition.

This module records and validates already-executed evidence.  It does not contact a
provider, read a credential, execute a financial calculation, or reinterpret any
provider/API/dashboard behavior.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256
from pathlib import PurePosixPath
from typing import Final, TypeVar, cast

from equity_risk_engine.acquisition.contracts import TIINGO_EOD_FINALIZED_SESSION_POLICY_ID
from equity_risk_engine.acquisition.credentials import CREDENTIAL_POLICY_VERSION
from equity_risk_engine.acquisition.freshness import (
    ACQUISITION_SCOPE_POLICY_ID,
    STALE_CACHE_MAX_AGE_POLICY_ID,
)
from equity_risk_engine.acquisition.providers.metadata import (
    CONNECTION_POLICY_VERSION,
    ENDPOINTS,
    OPENFIGI_ATTRIBUTION,
    RESOLUTION_POLICY_VERSION,
    RETRY_POLICY_VERSION,
    TIINGO_ATTRIBUTION,
)
from equity_risk_engine.api.runtime import (
    CONTENT_SECURITY_POLICY,
    CSRF_HEADER_NAME,
    LOOPBACK_BIND_HOST,
    MAX_API_BODY_BYTES,
)
from equity_risk_engine.domain.canonical import canonical_json_bytes, canonical_sha256_id
from equity_risk_engine.release.contracts import EvidenceClassification, EvidenceStatus

SECURITY_QUALIFICATION_CONTRACT_V1: Final = "SECURITY_QUALIFICATION_CONTRACT_V1"
PROVIDER_SECURITY_CONTRACT_V1: Final = "PROVIDER_SECURITY_QUALIFICATION_V1"
LOOPBACK_THREAT_MODEL_CONTRACT_V1: Final = "LOCAL_LOOPBACK_THREAT_MODEL_V1"
BROWSER_ACCESSIBILITY_PRIVACY_CONTRACT_V1: Final = "THREE_ENGINE_ACCESSIBILITY_PRIVACY_V1"
NETWORK_ISOLATION_CONTRACT_V1: Final = "POST_ACQUISITION_NETWORK_ISOLATION_V1"
INVENTORY_SCRUB_CONTRACT_V1: Final = "RELEASE_CANDIDATE_INVENTORY_SCRUB_V1"

_SHA256_ID = re.compile(r"^sha256-[0-9a-f]{64}$", re.ASCII)
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,299}$", re.ASCII)


class SecurityQualificationError(ValueError):
    """Stable fail-closed M7-003 validation failure."""

    __slots__ = ("code", "field")

    def __init__(self, code: str, *, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{code}: invalid {field}")


def _error(code: str, field: str) -> SecurityQualificationError:
    return SecurityQualificationError(code, field=field)


def _identifier(value: object, *, field: str) -> str:
    if type(value) is not str or _IDENTIFIER.fullmatch(value) is None:
        raise _error("SECURITY_IDENTIFIER_INVALID", field)
    return value


def _digest(value: object, *, field: str) -> str:
    if type(value) is not str or _SHA256_ID.fullmatch(value) is None:
        raise _error("SECURITY_DIGEST_INVALID", field)
    return value


def _safe_path(value: object, *, field: str) -> str:
    if (
        type(value) is not str
        or not value
        or "\\" in value
        or "\x00" in value
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
    ):
        raise _error("SECURITY_PATH_INVALID", field)
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or path.as_posix() != value
        or any(part in {"", ".", ".."} for part in path.parts)
        or path.parts[0].endswith(":")
    ):
        raise _error("SECURITY_PATH_INVALID", field)
    return value


def _sha256_id(value: bytes) -> str:
    return f"sha256-{sha256(value).hexdigest()}"


class EvidenceExecution(StrEnum):
    """Whether a reference is an executed result or only configured intent."""

    EXECUTED = "EXECUTED"
    CONFIGURED_ONLY = "CONFIGURED_ONLY"


class ProviderEvidenceSource(StrEnum):
    """Permitted origins for provider qualification evidence."""

    SYNTHETIC_CONTRACT = "SYNTHETIC_CONTRACT"
    AUTHORIZED_EXTERNAL_REFERENCE = "AUTHORIZED_EXTERNAL_REFERENCE"


class ProviderControl(StrEnum):
    """Complete D111/D114 provider-control evidence vocabulary."""

    ENDPOINT_ALLOWLIST = "ENDPOINT_ALLOWLIST"
    TLS_CERTIFICATE_VALIDATION = "TLS_CERTIFICATE_VALIDATION"
    CROSS_HOST_REDIRECT_REJECTION = "CROSS_HOST_REDIRECT_REJECTION"
    QUOTA_PREFLIGHT = "QUOTA_PREFLIGHT"
    TYPED_ERROR_MAPPING = "TYPED_ERROR_MAPPING"
    ATTRIBUTION = "ATTRIBUTION"
    LICENSING_OBLIGATIONS = "LICENSING_OBLIGATIONS"
    FRESHNESS_CUTOFF = "FRESHNESS_CUTOFF"
    CORRECTION_LINEAGE = "CORRECTION_LINEAGE"
    STALE_CACHE_ATTACKS = "STALE_CACHE_ATTACKS"


class RedactionSurface(StrEnum):
    """Every surface from which a Tiingo credential must be absent."""

    BROWSER_INPUT_AFTER_RESPONSE = "BROWSER_INPUT_AFTER_RESPONSE"
    BROWSER_PERSISTENCE = "BROWSER_PERSISTENCE"
    API_RESPONSE = "API_RESPONSE"
    URL = "URL"
    AUTHORIZATION_DERIVED_ERROR = "AUTHORIZATION_DERIVED_ERROR"
    LOG = "LOG"
    EXCEPTION = "EXCEPTION"
    HASH_OR_IDENTITY = "HASH_OR_IDENTITY"
    SNAPSHOT = "SNAPSHOT"
    MANIFEST = "MANIFEST"
    REPORT = "REPORT"
    FIXTURE = "FIXTURE"
    COMMITTED_FILE = "COMMITTED_FILE"
    BACKEND_READ_WRITE_DELETE_FAILURE = "BACKEND_READ_WRITE_DELETE_FAILURE"


class InventoryKind(StrEnum):
    """The two candidate inventories that must independently pass scrubbing."""

    SOURCE_REPOSITORY = "SOURCE_REPOSITORY"
    RELEASE_BUNDLE = "RELEASE_BUNDLE"


class LoopbackControl(StrEnum):
    """Complete local API/browser threat-model evidence vocabulary."""

    LOOPBACK_BIND = "LOOPBACK_BIND"
    HOST_VALIDATION = "HOST_VALIDATION"
    ORIGIN_VALIDATION = "ORIGIN_VALIDATION"
    CSRF = "CSRF"
    CONTENT_SECURITY_POLICY = "CONTENT_SECURITY_POLICY"
    REQUEST_SIZE = "REQUEST_SIZE"
    PATH_ROUTING = "PATH_ROUTING"
    BROWSER_STORAGE = "BROWSER_STORAGE"
    SEALED_RESULT_READ = "SEALED_RESULT_READ"


class BrowserEngine(StrEnum):
    """Exact browser engine set qualified for Release 1."""

    CHROMIUM = "CHROMIUM"
    FIREFOX = "FIREFOX"
    WEBKIT = "WEBKIT"


class BrowserControl(StrEnum):
    """Required accessibility and privacy checks in each browser engine."""

    AXE = "AXE"
    KEYBOARD = "KEYBOARD"
    CONTRAST = "CONTRAST"
    REFLOW_320_CSS_PX = "REFLOW_320_CSS_PX"
    FOCUS_MANAGEMENT = "FOCUS_MANAGEMENT"
    REDUCED_MOTION = "REDUCED_MOTION"
    CHART_TABLE_ALTERNATIVES = "CHART_TABLE_ALTERNATIVES"
    PRIVACY_NO_STORAGE_OR_REMOTE_REQUEST = "PRIVACY_NO_STORAGE_OR_REMOTE_REQUEST"


class NetworkPhase(StrEnum):
    """Exact acquisition and post-seal execution phases."""

    PROVIDER_ACQUISITION = "PROVIDER_ACQUISITION"
    RISK_CALCULATION = "RISK_CALCULATION"
    BACKTEST = "BACKTEST"
    SEALED_DASHBOARD_RESULT_READ = "SEALED_DASHBOARD_RESULT_READ"
    REPORT = "REPORT"


class NetworkDisposition(StrEnum):
    """The only two network dispositions in the Release 1 boundary."""

    ALLOWLISTED_TLS = "ALLOWLISTED_TLS"
    DENIED = "DENIED"


REQUIRED_PROVIDER_CONTROLS: Final = tuple(ProviderControl)
REQUIRED_REDACTION_SURFACES: Final = tuple(RedactionSurface)
REQUIRED_LOOPBACK_CONTROLS: Final = tuple(LoopbackControl)
REQUIRED_BROWSER_ENGINES: Final = tuple(BrowserEngine)
REQUIRED_BROWSER_CONTROLS: Final = tuple(BrowserControl)
REQUIRED_NETWORK_PHASES: Final = tuple(NetworkPhase)
ALLOWED_ACQUISITION_ENDPOINT_IDS: Final = tuple(sorted(endpoint.value for endpoint in ENDPOINTS))

_PROVIDER_IDS: Final = ("OPENFIGI_V3", "TIINGO_EOD_V1")
_TIINGO_PROVIDER_ID: Final = ("TIINGO_EOD_V1",)
_PROVIDER_SCOPE_BY_CONTROL: Final[Mapping[ProviderControl, tuple[str, ...]]] = {
    ProviderControl.ENDPOINT_ALLOWLIST: _PROVIDER_IDS,
    ProviderControl.TLS_CERTIFICATE_VALIDATION: _PROVIDER_IDS,
    ProviderControl.CROSS_HOST_REDIRECT_REJECTION: _PROVIDER_IDS,
    ProviderControl.QUOTA_PREFLIGHT: _PROVIDER_IDS,
    ProviderControl.TYPED_ERROR_MAPPING: _PROVIDER_IDS,
    ProviderControl.ATTRIBUTION: _PROVIDER_IDS,
    ProviderControl.LICENSING_OBLIGATIONS: _PROVIDER_IDS,
    ProviderControl.FRESHNESS_CUTOFF: _TIINGO_PROVIDER_ID,
    ProviderControl.CORRECTION_LINEAGE: _TIINGO_PROVIDER_ID,
    ProviderControl.STALE_CACHE_ATTACKS: _TIINGO_PROVIDER_ID,
}


def _provider_contract_payload() -> dict[str, object]:
    endpoints = [
        {
            "endpoint_id": endpoint.value,
            "maximum_body_bytes": ENDPOINTS[endpoint].maximum_body_bytes,
            "method": ENDPOINTS[endpoint].method,
            "url_template": ENDPOINTS[endpoint].url_template,
        }
        for endpoint in sorted(ENDPOINTS, key=lambda item: item.value)
    ]
    attributions = [
        {
            "attribution_version": item.attribution_version,
            "display_text": item.display_text,
            "homepage_url": item.homepage_url,
            "licensing_policy_version": item.licensing_policy_version,
            "provider": item.provider,
        }
        for item in sorted(
            (OPENFIGI_ATTRIBUTION, TIINGO_ATTRIBUTION),
            key=lambda item: item.provider,
        )
    ]
    return {
        "acquisition_scope_policy_id": ACQUISITION_SCOPE_POLICY_ID,
        "attributions": attributions,
        "connection_policy_version": CONNECTION_POLICY_VERSION,
        "contract_id": PROVIDER_SECURITY_CONTRACT_V1,
        "endpoints": endpoints,
        "finalized_session_policy_id": TIINGO_EOD_FINALIZED_SESSION_POLICY_ID,
        "resolution_policy_version": RESOLUTION_POLICY_VERSION,
        "retry_policy_version": RETRY_POLICY_VERSION,
        "stale_cache_policy_id": STALE_CACHE_MAX_AGE_POLICY_ID,
    }


PROVIDER_SECURITY_CONTRACT_ID: Final = canonical_sha256_id(_provider_contract_payload())
LOOPBACK_THREAT_MODEL_CONTRACT_ID: Final = canonical_sha256_id(
    {
        "bind_host": LOOPBACK_BIND_HOST,
        "contract_id": LOOPBACK_THREAT_MODEL_CONTRACT_V1,
        "content_security_policy": CONTENT_SECURITY_POLICY,
        "csrf_header_name": CSRF_HEADER_NAME,
        "maximum_api_body_bytes": MAX_API_BODY_BYTES,
        "required_controls": [item.value for item in REQUIRED_LOOPBACK_CONTROLS],
    }
)
BROWSER_ACCESSIBILITY_PRIVACY_CONTRACT_ID: Final = canonical_sha256_id(
    {
        "contract_id": BROWSER_ACCESSIBILITY_PRIVACY_CONTRACT_V1,
        "controls": [item.value for item in REQUIRED_BROWSER_CONTROLS],
        "engines": [item.value for item in REQUIRED_BROWSER_ENGINES],
    }
)
NETWORK_ISOLATION_CONTRACT_ID: Final = canonical_sha256_id(
    {
        "acquisition_endpoint_ids": list(ALLOWED_ACQUISITION_ENDPOINT_IDS),
        "contract_id": NETWORK_ISOLATION_CONTRACT_V1,
        "phases": [item.value for item in REQUIRED_NETWORK_PHASES],
    }
)


@dataclass(frozen=True, slots=True, init=False)
class RetainedEvidenceReference:
    """Digest-bound evidence for one exact scope and actual command execution."""

    subject_id: str
    evidence_reference: str
    result_digest: str
    code_source_id: str
    dependency_lock_id: str
    configuration_id: str
    fixture_id: str
    execution_environment_id: str
    command_id: str
    status: EvidenceStatus
    execution: EvidenceExecution
    duration_seconds: float
    retained: bool
    evidence_id: str

    def __init__(
        self,
        *,
        subject_id: object,
        evidence_reference: object,
        result_digest: object,
        code_source_id: object,
        dependency_lock_id: object,
        configuration_id: object,
        fixture_id: object,
        execution_environment_id: object,
        command_id: object,
        status: object,
        execution: object,
        duration_seconds: object,
        retained: object,
    ) -> None:
        if type(status) is not EvidenceStatus:
            raise _error("SECURITY_EVIDENCE_INVALID", "status")
        if type(execution) is not EvidenceExecution:
            raise _error("SECURITY_EVIDENCE_INVALID", "execution")
        if type(duration_seconds) not in {int, float}:
            raise _error("SECURITY_EVIDENCE_INVALID", "duration_seconds")
        checked_duration = float(cast(int | float, duration_seconds))
        if not math.isfinite(checked_duration) or not 0 <= checked_duration < 1e9:
            raise _error("SECURITY_EVIDENCE_INVALID", "duration_seconds")
        if type(retained) is not bool:
            raise _error("SECURITY_EVIDENCE_INVALID", "retained")
        object.__setattr__(self, "subject_id", _identifier(subject_id, field="subject_id"))
        object.__setattr__(
            self,
            "evidence_reference",
            _safe_path(evidence_reference, field="evidence_reference"),
        )
        object.__setattr__(self, "result_digest", _digest(result_digest, field="result_digest"))
        for field, value in (
            ("code_source_id", code_source_id),
            ("dependency_lock_id", dependency_lock_id),
            ("configuration_id", configuration_id),
            ("fixture_id", fixture_id),
            ("execution_environment_id", execution_environment_id),
            ("command_id", command_id),
        ):
            object.__setattr__(self, field, _identifier(value, field=field))
        object.__setattr__(self, "status", status)
        object.__setattr__(self, "execution", execution)
        object.__setattr__(self, "duration_seconds", checked_duration)
        object.__setattr__(self, "retained", retained)
        object.__setattr__(self, "evidence_id", canonical_sha256_id(self.identity_payload()))

    def identity_payload(self) -> dict[str, object]:
        return {
            "code_source_id": self.code_source_id,
            "command_id": self.command_id,
            "configuration_id": self.configuration_id,
            "dependency_lock_id": self.dependency_lock_id,
            "duration_seconds": self.duration_seconds,
            "evidence_reference": self.evidence_reference,
            "execution": self.execution.value,
            "execution_environment_id": self.execution_environment_id,
            "fixture_id": self.fixture_id,
            "result_digest": self.result_digest,
            "retained": self.retained,
            "status": self.status.value,
            "subject_id": self.subject_id,
        }

    def canonical_payload(self) -> dict[str, object]:
        return {"evidence_id": self.evidence_id, **self.identity_payload()}

    @property
    def passed(self) -> bool:
        return (
            self.status is EvidenceStatus.PASSED
            and self.execution is EvidenceExecution.EXECUTED
            and self.retained
        )

    def require_passed(self, *, subject_id: str) -> RetainedEvidenceReference:
        if self.subject_id != subject_id:
            raise _error("SECURITY_EVIDENCE_SCOPE_MISMATCH", "subject_id")
        if canonical_sha256_id(self.identity_payload()) != self.evidence_id:
            raise _error("SECURITY_EVIDENCE_TAMPERED", "evidence_id")
        if not self.passed:
            raise _error("SECURITY_EVIDENCE_NOT_PASSED", "evidence")
        return self


def _subject(prefix: str, value: StrEnum | InventoryKind) -> str:
    return f"{prefix}:{value.value}"


@dataclass(frozen=True, slots=True, init=False)
class ProviderControlEvidence:
    """One D111/D114 provider control, without provider response bytes."""

    control: ProviderControl
    provider_ids: tuple[str, ...]
    contract_id: str
    source: ProviderEvidenceSource
    authorization_reference_digest: str | None
    raw_provider_payload_retained: bool
    reference: RetainedEvidenceReference
    provider_evidence_id: str

    def __init__(
        self,
        *,
        control: object,
        provider_ids: object,
        source: object,
        reference: object,
        authorization_reference_digest: object = None,
        raw_provider_payload_retained: object = False,
        contract_id: object = PROVIDER_SECURITY_CONTRACT_ID,
    ) -> None:
        if type(control) is not ProviderControl:
            raise _error("PROVIDER_EVIDENCE_INVALID", "control")
        if type(source) is not ProviderEvidenceSource:
            raise _error("PROVIDER_EVIDENCE_INVALID", "source")
        if type(provider_ids) not in {tuple, list}:
            raise _error("PROVIDER_EVIDENCE_INVALID", "provider_ids")
        providers = tuple(
            _identifier(item, field="provider_id") for item in cast(Sequence[object], provider_ids)
        )
        if providers != _PROVIDER_SCOPE_BY_CONTROL[control]:
            raise _error("PROVIDER_EVIDENCE_SCOPE_MISMATCH", "provider_ids")
        if contract_id != PROVIDER_SECURITY_CONTRACT_ID:
            raise _error("PROVIDER_EVIDENCE_CONTRACT_MISMATCH", "contract_id")
        if type(raw_provider_payload_retained) is not bool or raw_provider_payload_retained:
            raise _error("PROVIDER_RAW_PAYLOAD_PROHIBITED", "raw_provider_payload_retained")
        if source is ProviderEvidenceSource.AUTHORIZED_EXTERNAL_REFERENCE:
            authorization = _digest(
                authorization_reference_digest,
                field="authorization_reference_digest",
            )
        elif authorization_reference_digest is not None:
            raise _error("PROVIDER_EVIDENCE_INVALID", "authorization_reference_digest")
        else:
            authorization = None
        if type(reference) is not RetainedEvidenceReference:
            raise _error("PROVIDER_EVIDENCE_INVALID", "reference")
        reference.require_passed(subject_id=_subject("PROVIDER", control))
        object.__setattr__(self, "control", control)
        object.__setattr__(self, "provider_ids", providers)
        object.__setattr__(self, "contract_id", contract_id)
        object.__setattr__(self, "source", source)
        object.__setattr__(self, "authorization_reference_digest", authorization)
        object.__setattr__(self, "raw_provider_payload_retained", False)
        object.__setattr__(self, "reference", reference)
        object.__setattr__(
            self, "provider_evidence_id", canonical_sha256_id(self.identity_payload())
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "authorization_reference_digest": self.authorization_reference_digest,
            "contract_id": self.contract_id,
            "control": self.control.value,
            "provider_ids": list(self.provider_ids),
            "raw_provider_payload_retained": self.raw_provider_payload_retained,
            "reference": self.reference.canonical_payload(),
            "source": self.source.value,
        }

    def canonical_payload(self) -> dict[str, object]:
        return {"provider_evidence_id": self.provider_evidence_id, **self.identity_payload()}

    def validate(self) -> None:
        self.reference.require_passed(subject_id=_subject("PROVIDER", self.control))
        if (
            self.contract_id != PROVIDER_SECURITY_CONTRACT_ID
            or self.provider_ids != _PROVIDER_SCOPE_BY_CONTROL[self.control]
            or self.raw_provider_payload_retained
            or canonical_sha256_id(self.identity_payload()) != self.provider_evidence_id
        ):
            raise _error("PROVIDER_EVIDENCE_TAMPERED", "provider_evidence_id")


@dataclass(frozen=True, slots=True, init=False)
class CredentialCustodyEvidence:
    """Synthetic-only D113 custody and complete redaction-matrix evidence."""

    policy_id: str
    synthetic_backend: bool
    real_credential_accessed: bool
    environment_accessed: bool
    provider_verified: bool
    credential_value_retained: bool
    redacted_surfaces: tuple[RedactionSurface, ...]
    reference: RetainedEvidenceReference
    credential_evidence_id: str

    def __init__(
        self,
        *,
        reference: object,
        redacted_surfaces: object = REQUIRED_REDACTION_SURFACES,
        policy_id: object = CREDENTIAL_POLICY_VERSION,
        synthetic_backend: object = True,
        real_credential_accessed: object = False,
        environment_accessed: object = False,
        provider_verified: object = False,
        credential_value_retained: object = False,
    ) -> None:
        if policy_id != CREDENTIAL_POLICY_VERSION:
            raise _error("CREDENTIAL_EVIDENCE_POLICY_MISMATCH", "policy_id")
        if (
            type(synthetic_backend) is not bool
            or not synthetic_backend
            or type(real_credential_accessed) is not bool
            or real_credential_accessed
            or type(environment_accessed) is not bool
            or environment_accessed
        ):
            raise _error("CREDENTIAL_EVIDENCE_NON_SYNTHETIC", "credential_source")
        if (
            type(provider_verified) is not bool
            or provider_verified
            or type(credential_value_retained) is not bool
            or credential_value_retained
        ):
            raise _error("CREDENTIAL_EVIDENCE_SECRET_OR_CLAIM_PROHIBITED", "credential_evidence")
        if type(redacted_surfaces) not in {tuple, list}:
            raise _error("CREDENTIAL_REDACTION_INCOMPLETE", "redacted_surfaces")
        surfaces = tuple(cast(Sequence[object], redacted_surfaces))
        if (
            any(type(item) is not RedactionSurface for item in surfaces)
            or surfaces != REQUIRED_REDACTION_SURFACES
        ):
            raise _error("CREDENTIAL_REDACTION_INCOMPLETE", "redacted_surfaces")
        if type(reference) is not RetainedEvidenceReference:
            raise _error("CREDENTIAL_EVIDENCE_INVALID", "reference")
        reference.require_passed(subject_id="CREDENTIAL_CUSTODY")
        object.__setattr__(self, "policy_id", CREDENTIAL_POLICY_VERSION)
        object.__setattr__(self, "synthetic_backend", True)
        object.__setattr__(self, "real_credential_accessed", False)
        object.__setattr__(self, "environment_accessed", False)
        object.__setattr__(self, "provider_verified", False)
        object.__setattr__(self, "credential_value_retained", False)
        object.__setattr__(self, "redacted_surfaces", cast(tuple[RedactionSurface, ...], surfaces))
        object.__setattr__(self, "reference", reference)
        object.__setattr__(
            self,
            "credential_evidence_id",
            canonical_sha256_id(self.identity_payload()),
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "credential_value_retained": self.credential_value_retained,
            "environment_accessed": self.environment_accessed,
            "policy_id": self.policy_id,
            "provider_verified": self.provider_verified,
            "real_credential_accessed": self.real_credential_accessed,
            "redacted_surfaces": [item.value for item in self.redacted_surfaces],
            "reference": self.reference.canonical_payload(),
            "synthetic_backend": self.synthetic_backend,
        }

    def canonical_payload(self) -> dict[str, object]:
        return {"credential_evidence_id": self.credential_evidence_id, **self.identity_payload()}

    def validate(self) -> None:
        self.reference.require_passed(subject_id="CREDENTIAL_CUSTODY")
        if (
            self.policy_id != CREDENTIAL_POLICY_VERSION
            or not self.synthetic_backend
            or self.real_credential_accessed
            or self.environment_accessed
            or self.provider_verified
            or self.credential_value_retained
            or self.redacted_surfaces != REQUIRED_REDACTION_SURFACES
            or canonical_sha256_id(self.identity_payload()) != self.credential_evidence_id
        ):
            raise _error("CREDENTIAL_EVIDENCE_TAMPERED", "credential_evidence_id")


@dataclass(frozen=True, slots=True, repr=False)
class CandidateInventoryFile:
    """One candidate file; content is ephemeral and never appears in evidence/repr."""

    relative_path: str
    content: bytes
    classification: EvidenceClassification = EvidenceClassification.SHAREABLE

    def __post_init__(self) -> None:
        _safe_path(self.relative_path, field="relative_path")
        if type(self.content) is not bytes:
            raise _error("INVENTORY_FILE_INVALID", "content")
        if type(self.classification) is not EvidenceClassification:
            raise _error("INVENTORY_FILE_INVALID", "classification")

    def __repr__(self) -> str:
        return (
            "CandidateInventoryFile("
            f"relative_path={self.relative_path!r}, content=<masked bytes>, "
            f"classification={self.classification.value!r})"
        )


@dataclass(frozen=True, slots=True, init=False)
class InventoryFileEvidence:
    """Safe file identity retained after all content checks pass."""

    relative_path: str
    size_bytes: int
    content_digest: str

    def __init__(
        self,
        *,
        relative_path: object,
        size_bytes: object,
        content_digest: object,
    ) -> None:
        if type(size_bytes) is not int or not 0 <= size_bytes < 2**63:
            raise _error("INVENTORY_FILE_INVALID", "size_bytes")
        object.__setattr__(
            self,
            "relative_path",
            _safe_path(relative_path, field="relative_path"),
        )
        object.__setattr__(self, "size_bytes", size_bytes)
        object.__setattr__(
            self,
            "content_digest",
            _digest(content_digest, field="content_digest"),
        )

    def canonical_payload(self) -> dict[str, object]:
        return {
            "content_digest": self.content_digest,
            "relative_path": self.relative_path,
            "size_bytes": self.size_bytes,
        }


_PROHIBITED_NAMES: Final = frozenset(
    {
        ".env",
        "credentials.json",
        "environment.json",
        "environment.txt",
        "env.json",
        "env.txt",
        "id_dsa",
        "id_ed25519",
        "id_rsa",
        "secrets.json",
    }
)
_PROHIBITED_SUFFIXES: Final = frozenset({".key", ".pem"})
_LICENSED_PATH_PARTS: Final = frozenset({"licensed", "provider-raw", "provider_raw"})
_TOKEN_LIKE = re.compile(
    rb"(?:authorization\s*['\"]?\s*[:=]\s*['\"]?\s*(?:bearer|token)\s+|"
    rb"(?:tiingo|api|access|auth)[_-]?(?:token|key)\s*['\"]?\s*[:=]\s*['\"]?\s*)"
    rb"['\"]?(?P<value>[A-Za-z0-9_./+~:-]{12,})",
    re.IGNORECASE,
)

_INERT_SYNTHETIC_TOKEN_VALUES: Final = frozenset({b"secret-value"})
_CATALOG_SCANNER_SOURCE_PATH: Final = "src/equity_risk_engine/testing/catalog.py"
_CATALOG_NEGATIVE_TEST_PATH: Final = "tests/unit/testing/test_catalog.py"
_REPORT_NEGATIVE_TEST_PATH: Final = "tests/unit/reporting/test_m5_006_retail_report.py"


def _is_catalog_negative_test_source(file: CandidateInventoryFile) -> bool:
    return (
        file.relative_path == _CATALOG_NEGATIVE_TEST_PATH
        and b"test_shareable_scan_rejects_secret_private_path_and_licensed_payload" in file.content
        and b"require_shareable_evidence" in file.content
        and b"SYNTHETIC_EVIDENCE_UNSAFE" in file.content
    )


def _allows_inert_raw_marker(kind: InventoryKind, file: CandidateInventoryFile) -> bool:
    if kind is not InventoryKind.SOURCE_REPOSITORY:
        return False
    scanner_definition = (
        file.relative_path == _CATALOG_SCANNER_SOURCE_PATH
        and b"_UNSAFE_EVIDENCE_PATTERNS" in file.content
        and b"re.compile(pattern" in file.content
    )
    return scanner_definition or _is_catalog_negative_test_source(file)


def _allows_inert_external_fixture(kind: InventoryKind, file: CandidateInventoryFile) -> bool:
    return (
        kind is InventoryKind.SOURCE_REPOSITORY
        and file.relative_path == _REPORT_NEGATIVE_TEST_PATH
        and b"test_hostile_source_labels_are_text_escaped_without_remote_or_script_surfaces"
        in file.content
        and b"validate_retail_report_package" in file.content
        and b"assert hostile not in html" in file.content
        and b'assert "<script" not in html.lower()' in file.content
        and b'assert "<iframe" not in html.lower()' in file.content
    )


def _contains_token_like_secret(
    content: bytes,
    *,
    allow_inert_synthetic_placeholder: bool,
) -> bool:
    for match in _TOKEN_LIKE.finditer(content):
        if (
            allow_inert_synthetic_placeholder
            and match.group("value").lower() in _INERT_SYNTHETIC_TOKEN_VALUES
        ):
            continue
        return True
    return False


_PRIVATE_KEY = re.compile(rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----")
_ABSOLUTE_HOME_PATH = re.compile(
    rb"(?:/Users/[A-Za-z0-9._-]+(?:/|\b)|/home/[A-Za-z0-9._-]+(?:/|\b)|"
    rb"[A-Za-z]:\\Users\\[A-Za-z0-9._-]+(?:\\|\b))",
    re.IGNORECASE,
)
_INERT_SYNTHETIC_HOME_PREFIXES: Final = frozenset(
    {b"/users/" + b"example/", b"/home/" + b"example/"}
)


def _contains_absolute_home_path(
    content: bytes,
    *,
    allow_inert_synthetic_placeholder: bool,
) -> bool:
    for match in _ABSOLUTE_HOME_PATH.finditer(content):
        if (
            allow_inert_synthetic_placeholder
            and match.group(0).lower() in _INERT_SYNTHETIC_HOME_PREFIXES
        ):
            continue
        return True
    return False


_ENVIRONMENT_DUMP = re.compile(
    rb"(?m)^(?:HOME|USER|USERNAME|PATH|SHELL|PWD|VIRTUAL_ENV|AWS_[A-Z0-9_]+|"
    rb"EQUITY_RISK_ENGINE_DEV_TIINGO_TOKEN)=|"
    rb"['\"](?:HOME|USER|USERNAME|PATH|SHELL|PWD|VIRTUAL_ENV)['\"]\s*:\s*['\"]",
)
_RAW_PROVIDER_PAYLOAD = re.compile(
    rb"raw[_ -]?licensed[_ -]?provider[_ -]?payload|"
    rb"(?:openfigi|tiingo)[_-]?raw[_-]?(?:response|payload)",
    re.IGNORECASE,
)
_BROWSER_PERSISTENCE = re.compile(
    rb"(?:localStorage|sessionStorage)\s*\.\s*setItem\s*\(|"
    rb"(?:localStorage|sessionStorage)\s*(?:\.\s*[A-Za-z_$][A-Za-z0-9_$]*|\[[^]]+\])\s*=|"
    rb"indexedDB\s*\.\s*open\s*\(|"
    rb"serviceWorker\s*\.\s*register\s*\(|"
    rb"caches\s*\.\s*(?:open|put)\s*\(",
    re.IGNORECASE,
)
_EXECUTABLE_EXTERNAL_RESOURCE = re.compile(
    rb"(?:<(?:script|iframe|img|source|video|audio)\b[^>]*\bsrc\s*=\s*['\"]?"
    rb"(?:https?:)?//|"
    rb"<link\b[^>]*\bhref\s*=\s*['\"]?(?:https?:)?//|"
    rb"(?:fetch|import|WebSocket|EventSource)\s*\(\s*['\"`]"
    rb"(?:https?|wss?)://|"
    rb"@import\s+(?:url\s*\()?\s*['\"]?https?://|"
    rb"url\s*\(\s*['\"]?https?://)",
    re.IGNORECASE,
)


def _inspect_candidate_file(
    kind: InventoryKind,
    file: CandidateInventoryFile,
) -> InventoryFileEvidence:
    path = PurePosixPath(file.relative_path)
    folded_parts = tuple(part.casefold() for part in path.parts)
    folded_name = folded_parts[-1]
    if file.classification is EvidenceClassification.SECRET_BEARING:
        raise _error("INVENTORY_SECRET_PROHIBITED", "candidate_inventory")
    if file.classification is EvidenceClassification.PRIVATE:
        raise _error("INVENTORY_PRIVATE_DATA_PROHIBITED", "candidate_inventory")
    if file.classification is EvidenceClassification.LICENSED_RAW:
        raise _error("INVENTORY_LICENSED_RAW_PROHIBITED", "candidate_inventory")
    if folded_name in _PROHIBITED_NAMES or any(
        folded_name.endswith(suffix) for suffix in _PROHIBITED_SUFFIXES
    ):
        raise _error("INVENTORY_SECRET_PROHIBITED", "candidate_inventory")
    raw_data_path = any(
        folded_parts[index : index + 2] == ("data", "raw") for index in range(len(folded_parts) - 1)
    )
    if (
        any(part in _LICENSED_PATH_PARTS for part in folded_parts)
        or raw_data_path
        and folded_name != ".gitkeep"
        or _RAW_PROVIDER_PAYLOAD.search(file.content) is not None
        and not _allows_inert_raw_marker(kind, file)
    ):
        raise _error("INVENTORY_LICENSED_RAW_PROHIBITED", "candidate_inventory")
    if (
        _contains_token_like_secret(
            file.content,
            allow_inert_synthetic_placeholder=(
                kind is InventoryKind.SOURCE_REPOSITORY and _is_catalog_negative_test_source(file)
            ),
        )
        or _PRIVATE_KEY.search(file.content) is not None
    ):
        raise _error("INVENTORY_SECRET_PROHIBITED", "candidate_inventory")
    if _contains_absolute_home_path(
        file.content,
        allow_inert_synthetic_placeholder=(
            kind is InventoryKind.SOURCE_REPOSITORY and _is_catalog_negative_test_source(file)
        ),
    ):
        raise _error("INVENTORY_HOME_PATH_PROHIBITED", "candidate_inventory")
    if _ENVIRONMENT_DUMP.search(file.content) is not None:
        raise _error("INVENTORY_ENVIRONMENT_DUMP_PROHIBITED", "candidate_inventory")
    if _BROWSER_PERSISTENCE.search(file.content) is not None:
        raise _error("INVENTORY_BROWSER_PERSISTENCE_PROHIBITED", "candidate_inventory")
    if _EXECUTABLE_EXTERNAL_RESOURCE.search(
        file.content
    ) is not None and not _allows_inert_external_fixture(kind, file):
        raise _error("INVENTORY_EXTERNAL_RESOURCE_PROHIBITED", "candidate_inventory")
    return InventoryFileEvidence(
        relative_path=file.relative_path,
        size_bytes=len(file.content),
        content_digest=_sha256_id(file.content),
    )


@dataclass(frozen=True, slots=True, init=False)
class InventoryScrubEvidence:
    """Exact safe inventory after secret/private/licensed/resource scrubbing."""

    kind: InventoryKind
    files: tuple[InventoryFileEvidence, ...]
    inventory_digest: str
    reference: RetainedEvidenceReference
    inventory_evidence_id: str

    def __init__(
        self,
        *,
        kind: object,
        files: object,
        inventory_digest: object,
        reference: object,
    ) -> None:
        if type(kind) is not InventoryKind or type(files) not in {tuple, list}:
            raise _error("INVENTORY_EVIDENCE_INVALID", "inventory")
        checked = tuple(cast(Sequence[object], files))
        if not checked or any(type(item) is not InventoryFileEvidence for item in checked):
            raise _error("INVENTORY_EVIDENCE_INVALID", "files")
        typed = cast(tuple[InventoryFileEvidence, ...], checked)
        ordered = tuple(sorted(typed, key=lambda item: item.relative_path))
        if len({item.relative_path for item in ordered}) != len(ordered):
            raise _error("INVENTORY_EVIDENCE_DUPLICATE", "files")
        expected_digest = canonical_sha256_id(
            {
                "contract_id": INVENTORY_SCRUB_CONTRACT_V1,
                "files": [item.canonical_payload() for item in ordered],
                "kind": kind.value,
            }
        )
        if inventory_digest != expected_digest:
            raise _error("INVENTORY_EVIDENCE_DIGEST_MISMATCH", "inventory_digest")
        if type(reference) is not RetainedEvidenceReference:
            raise _error("INVENTORY_EVIDENCE_INVALID", "reference")
        reference.require_passed(subject_id=_subject("INVENTORY", kind))
        if reference.result_digest != expected_digest:
            raise _error("INVENTORY_EVIDENCE_DIGEST_MISMATCH", "result_digest")
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "files", ordered)
        object.__setattr__(self, "inventory_digest", expected_digest)
        object.__setattr__(self, "reference", reference)
        object.__setattr__(
            self,
            "inventory_evidence_id",
            canonical_sha256_id(self.identity_payload()),
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "contract_id": INVENTORY_SCRUB_CONTRACT_V1,
            "files": [item.canonical_payload() for item in self.files],
            "inventory_digest": self.inventory_digest,
            "kind": self.kind.value,
            "reference": self.reference.canonical_payload(),
        }

    def canonical_payload(self) -> dict[str, object]:
        return {"inventory_evidence_id": self.inventory_evidence_id, **self.identity_payload()}

    def validate(self) -> None:
        self.reference.require_passed(subject_id=_subject("INVENTORY", self.kind))
        expected = canonical_sha256_id(
            {
                "contract_id": INVENTORY_SCRUB_CONTRACT_V1,
                "files": [item.canonical_payload() for item in self.files],
                "kind": self.kind.value,
            }
        )
        if (
            self.inventory_digest != expected
            or self.reference.result_digest != expected
            or canonical_sha256_id(self.identity_payload()) != self.inventory_evidence_id
        ):
            raise _error("INVENTORY_EVIDENCE_TAMPERED", "inventory_evidence_id")


def scrub_candidate_inventory(
    *,
    kind: InventoryKind,
    files: Sequence[CandidateInventoryFile],
    evidence_reference: str,
    code_source_id: str,
    dependency_lock_id: str,
    configuration_id: str,
    fixture_id: str,
    execution_environment_id: str,
    command_id: str,
    duration_seconds: float,
) -> InventoryScrubEvidence:
    """Scan supplied bytes without network access and retain only safe file identities."""

    if type(kind) is not InventoryKind or not isinstance(files, Sequence) or not files:
        raise _error("INVENTORY_EVIDENCE_INVALID", "files")
    if any(type(item) is not CandidateInventoryFile for item in files):
        raise _error("INVENTORY_EVIDENCE_INVALID", "files")
    paths = [item.relative_path for item in files]
    if len(set(paths)) != len(paths):
        raise _error("INVENTORY_EVIDENCE_DUPLICATE", "files")
    inspected = tuple(
        sorted(
            (_inspect_candidate_file(kind, item) for item in files),
            key=lambda x: x.relative_path,
        )
    )
    inventory_digest = canonical_sha256_id(
        {
            "contract_id": INVENTORY_SCRUB_CONTRACT_V1,
            "files": [item.canonical_payload() for item in inspected],
            "kind": kind.value,
        }
    )
    reference = RetainedEvidenceReference(
        subject_id=_subject("INVENTORY", kind),
        evidence_reference=evidence_reference,
        result_digest=inventory_digest,
        code_source_id=code_source_id,
        dependency_lock_id=dependency_lock_id,
        configuration_id=configuration_id,
        fixture_id=fixture_id,
        execution_environment_id=execution_environment_id,
        command_id=command_id,
        status=EvidenceStatus.PASSED,
        execution=EvidenceExecution.EXECUTED,
        duration_seconds=duration_seconds,
        retained=True,
    )
    return InventoryScrubEvidence(
        kind=kind,
        files=inspected,
        inventory_digest=inventory_digest,
        reference=reference,
    )


@dataclass(frozen=True, slots=True, init=False)
class LoopbackControlEvidence:
    """One retained D115 loopback threat-model check."""

    control: LoopbackControl
    contract_id: str
    reference: RetainedEvidenceReference
    loopback_evidence_id: str

    def __init__(self, *, control: object, reference: object) -> None:
        if type(control) is not LoopbackControl or type(reference) is not RetainedEvidenceReference:
            raise _error("LOOPBACK_EVIDENCE_INVALID", "control")
        reference.require_passed(subject_id=_subject("LOOPBACK", control))
        object.__setattr__(self, "control", control)
        object.__setattr__(self, "contract_id", LOOPBACK_THREAT_MODEL_CONTRACT_ID)
        object.__setattr__(self, "reference", reference)
        object.__setattr__(
            self,
            "loopback_evidence_id",
            canonical_sha256_id(self.identity_payload()),
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "contract_id": self.contract_id,
            "control": self.control.value,
            "reference": self.reference.canonical_payload(),
        }

    def canonical_payload(self) -> dict[str, object]:
        return {"loopback_evidence_id": self.loopback_evidence_id, **self.identity_payload()}

    def validate(self) -> None:
        self.reference.require_passed(subject_id=_subject("LOOPBACK", self.control))
        if (
            self.contract_id != LOOPBACK_THREAT_MODEL_CONTRACT_ID
            or canonical_sha256_id(self.identity_payload()) != self.loopback_evidence_id
        ):
            raise _error("LOOPBACK_EVIDENCE_TAMPERED", "loopback_evidence_id")


@dataclass(frozen=True, slots=True, init=False)
class BrowserEngineEvidence:
    """One complete executed accessibility/privacy result for one browser engine."""

    engine: BrowserEngine
    engine_revision: str
    controls: tuple[BrowserControl, ...]
    contract_id: str
    reference: RetainedEvidenceReference
    browser_evidence_id: str

    def __init__(
        self,
        *,
        engine: object,
        engine_revision: object,
        controls: object,
        reference: object,
    ) -> None:
        if type(engine) is not BrowserEngine:
            raise _error("BROWSER_EVIDENCE_INVALID", "engine")
        revision = _identifier(engine_revision, field="engine_revision")
        if type(controls) not in {tuple, list}:
            raise _error("BROWSER_EVIDENCE_INCOMPLETE", "controls")
        checked = tuple(cast(Sequence[object], controls))
        if (
            any(type(item) is not BrowserControl for item in checked)
            or checked != REQUIRED_BROWSER_CONTROLS
        ):
            raise _error("BROWSER_EVIDENCE_INCOMPLETE", "controls")
        if type(reference) is not RetainedEvidenceReference:
            raise _error("BROWSER_EVIDENCE_INVALID", "reference")
        reference.require_passed(subject_id=_subject("BROWSER", engine))
        object.__setattr__(self, "engine", engine)
        object.__setattr__(self, "engine_revision", revision)
        object.__setattr__(self, "controls", cast(tuple[BrowserControl, ...], checked))
        object.__setattr__(self, "contract_id", BROWSER_ACCESSIBILITY_PRIVACY_CONTRACT_ID)
        object.__setattr__(self, "reference", reference)
        object.__setattr__(
            self,
            "browser_evidence_id",
            canonical_sha256_id(self.identity_payload()),
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "contract_id": self.contract_id,
            "controls": [item.value for item in self.controls],
            "engine": self.engine.value,
            "engine_revision": self.engine_revision,
            "reference": self.reference.canonical_payload(),
        }

    def canonical_payload(self) -> dict[str, object]:
        return {"browser_evidence_id": self.browser_evidence_id, **self.identity_payload()}

    def validate(self) -> None:
        self.reference.require_passed(subject_id=_subject("BROWSER", self.engine))
        if (
            self.contract_id != BROWSER_ACCESSIBILITY_PRIVACY_CONTRACT_ID
            or self.controls != REQUIRED_BROWSER_CONTROLS
            or canonical_sha256_id(self.identity_payload()) != self.browser_evidence_id
        ):
            raise _error("BROWSER_EVIDENCE_TAMPERED", "browser_evidence_id")


@dataclass(frozen=True, slots=True, init=False)
class NetworkPhaseEvidence:
    """Executed proof of the exact network policy for one application phase."""

    phase: NetworkPhase
    disposition: NetworkDisposition
    allowed_endpoint_ids: tuple[str, ...]
    contract_id: str
    reference: RetainedEvidenceReference
    network_evidence_id: str

    def __init__(
        self,
        *,
        phase: object,
        disposition: object,
        allowed_endpoint_ids: object,
        reference: object,
    ) -> None:
        if type(phase) is not NetworkPhase or type(disposition) is not NetworkDisposition:
            raise _error("NETWORK_EVIDENCE_INVALID", "phase")
        if type(allowed_endpoint_ids) not in {tuple, list}:
            raise _error("NETWORK_EVIDENCE_INVALID", "allowed_endpoint_ids")
        endpoints = tuple(
            _identifier(item, field="allowed_endpoint_id")
            for item in cast(Sequence[object], allowed_endpoint_ids)
        )
        expected_disposition = (
            NetworkDisposition.ALLOWLISTED_TLS
            if phase is NetworkPhase.PROVIDER_ACQUISITION
            else NetworkDisposition.DENIED
        )
        expected_endpoints = (
            ALLOWED_ACQUISITION_ENDPOINT_IDS if phase is NetworkPhase.PROVIDER_ACQUISITION else ()
        )
        if disposition is not expected_disposition or endpoints != expected_endpoints:
            raise _error("NETWORK_POLICY_MISMATCH", "network_policy")
        if type(reference) is not RetainedEvidenceReference:
            raise _error("NETWORK_EVIDENCE_INVALID", "reference")
        reference.require_passed(subject_id=_subject("NETWORK", phase))
        object.__setattr__(self, "phase", phase)
        object.__setattr__(self, "disposition", disposition)
        object.__setattr__(self, "allowed_endpoint_ids", endpoints)
        object.__setattr__(self, "contract_id", NETWORK_ISOLATION_CONTRACT_ID)
        object.__setattr__(self, "reference", reference)
        object.__setattr__(
            self,
            "network_evidence_id",
            canonical_sha256_id(self.identity_payload()),
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "allowed_endpoint_ids": list(self.allowed_endpoint_ids),
            "contract_id": self.contract_id,
            "disposition": self.disposition.value,
            "phase": self.phase.value,
            "reference": self.reference.canonical_payload(),
        }

    def canonical_payload(self) -> dict[str, object]:
        return {"network_evidence_id": self.network_evidence_id, **self.identity_payload()}

    def validate(self) -> None:
        self.reference.require_passed(subject_id=_subject("NETWORK", self.phase))
        expected_disposition = (
            NetworkDisposition.ALLOWLISTED_TLS
            if self.phase is NetworkPhase.PROVIDER_ACQUISITION
            else NetworkDisposition.DENIED
        )
        expected_endpoints = (
            ALLOWED_ACQUISITION_ENDPOINT_IDS
            if self.phase is NetworkPhase.PROVIDER_ACQUISITION
            else ()
        )
        if (
            self.contract_id != NETWORK_ISOLATION_CONTRACT_ID
            or self.disposition is not expected_disposition
            or self.allowed_endpoint_ids != expected_endpoints
            or canonical_sha256_id(self.identity_payload()) != self.network_evidence_id
        ):
            raise _error("NETWORK_EVIDENCE_TAMPERED", "network_evidence_id")


@dataclass(frozen=True, slots=True, init=False)
class SealedCellReconciliationEvidence:
    """Digest-only proof that dashboard/report cells reconcile to one sealed package."""

    source_attempt_id: str
    sealed_package_digest: str
    dashboard_projection_digest: str
    report_digest: str
    reconciled_cell_count: int
    reference: RetainedEvidenceReference
    reconciliation_evidence_id: str

    def __init__(
        self,
        *,
        source_attempt_id: object,
        sealed_package_digest: object,
        dashboard_projection_digest: object,
        report_digest: object,
        reconciled_cell_count: object,
        reference: object,
    ) -> None:
        if type(reconciled_cell_count) is not int or not 1 <= reconciled_cell_count <= 10_000_000:
            raise _error("SEALED_CELL_EVIDENCE_INVALID", "reconciled_cell_count")
        if type(reference) is not RetainedEvidenceReference:
            raise _error("SEALED_CELL_EVIDENCE_INVALID", "reference")
        reference.require_passed(subject_id="SEALED_CELL_RECONCILIATION")
        object.__setattr__(
            self,
            "source_attempt_id",
            _identifier(source_attempt_id, field="source_attempt_id"),
        )
        object.__setattr__(
            self,
            "sealed_package_digest",
            _digest(sealed_package_digest, field="sealed_package_digest"),
        )
        object.__setattr__(
            self,
            "dashboard_projection_digest",
            _digest(dashboard_projection_digest, field="dashboard_projection_digest"),
        )
        object.__setattr__(self, "report_digest", _digest(report_digest, field="report_digest"))
        object.__setattr__(self, "reconciled_cell_count", reconciled_cell_count)
        object.__setattr__(self, "reference", reference)
        object.__setattr__(
            self,
            "reconciliation_evidence_id",
            canonical_sha256_id(self.identity_payload()),
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "dashboard_projection_digest": self.dashboard_projection_digest,
            "reconciled_cell_count": self.reconciled_cell_count,
            "reference": self.reference.canonical_payload(),
            "report_digest": self.report_digest,
            "sealed_package_digest": self.sealed_package_digest,
            "source_attempt_id": self.source_attempt_id,
        }

    def canonical_payload(self) -> dict[str, object]:
        return {
            "reconciliation_evidence_id": self.reconciliation_evidence_id,
            **self.identity_payload(),
        }

    def validate(self) -> None:
        self.reference.require_passed(subject_id="SEALED_CELL_RECONCILIATION")
        if canonical_sha256_id(self.identity_payload()) != self.reconciliation_evidence_id:
            raise _error("SEALED_CELL_EVIDENCE_TAMPERED", "reconciliation_evidence_id")


@dataclass(frozen=True, slots=True, init=False)
class SecurityQualificationEvidence:
    """Complete canonical M7-003 evidence; construction is the fail-closed gate."""

    provider_controls: tuple[ProviderControlEvidence, ...]
    credential_custody: CredentialCustodyEvidence
    inventory_scrubs: tuple[InventoryScrubEvidence, ...]
    loopback_controls: tuple[LoopbackControlEvidence, ...]
    browser_engines: tuple[BrowserEngineEvidence, ...]
    network_phases: tuple[NetworkPhaseEvidence, ...]
    sealed_cell_reconciliation: SealedCellReconciliationEvidence
    security_qualification_id: str

    def __init__(
        self,
        *,
        provider_controls: object,
        credential_custody: object,
        inventory_scrubs: object,
        loopback_controls: object,
        browser_engines: object,
        network_phases: object,
        sealed_cell_reconciliation: object,
    ) -> None:
        providers = _typed_evidence_tuple(
            provider_controls,
            ProviderControlEvidence,
            "provider_controls",
        )
        inventories = _typed_evidence_tuple(
            inventory_scrubs,
            InventoryScrubEvidence,
            "inventory_scrubs",
        )
        loopback = _typed_evidence_tuple(
            loopback_controls,
            LoopbackControlEvidence,
            "loopback_controls",
        )
        browsers = _typed_evidence_tuple(
            browser_engines,
            BrowserEngineEvidence,
            "browser_engines",
        )
        networks = _typed_evidence_tuple(
            network_phases,
            NetworkPhaseEvidence,
            "network_phases",
        )
        if type(credential_custody) is not CredentialCustodyEvidence:
            raise _error("SECURITY_EVIDENCE_INCOMPLETE", "credential_custody")
        if type(sealed_cell_reconciliation) is not SealedCellReconciliationEvidence:
            raise _error("SECURITY_EVIDENCE_INCOMPLETE", "sealed_cell_reconciliation")

        ordered_providers = tuple(sorted(providers, key=lambda item: item.control.value))
        ordered_inventories = tuple(sorted(inventories, key=lambda item: item.kind.value))
        ordered_loopback = tuple(sorted(loopback, key=lambda item: item.control.value))
        ordered_browsers = tuple(sorted(browsers, key=lambda item: item.engine.value))
        ordered_networks = tuple(sorted(networks, key=lambda item: item.phase.value))
        _require_exact_keys(
            tuple(item.control for item in ordered_providers),
            REQUIRED_PROVIDER_CONTROLS,
            "provider_controls",
        )
        _require_exact_keys(
            tuple(item.kind for item in ordered_inventories),
            tuple(InventoryKind),
            "inventory_scrubs",
        )
        _require_exact_keys(
            tuple(item.control for item in ordered_loopback),
            REQUIRED_LOOPBACK_CONTROLS,
            "loopback_controls",
        )
        _require_exact_keys(
            tuple(item.engine for item in ordered_browsers),
            REQUIRED_BROWSER_ENGINES,
            "browser_engines",
        )
        _require_exact_keys(
            tuple(item.phase for item in ordered_networks),
            REQUIRED_NETWORK_PHASES,
            "network_phases",
        )
        for provider_evidence in ordered_providers:
            provider_evidence.validate()
        credential_custody.validate()
        for inventory_evidence in ordered_inventories:
            inventory_evidence.validate()
        for loopback_evidence in ordered_loopback:
            loopback_evidence.validate()
        for browser_evidence in ordered_browsers:
            browser_evidence.validate()
        for network_evidence in ordered_networks:
            network_evidence.validate()
        sealed_cell_reconciliation.validate()

        object.__setattr__(self, "provider_controls", ordered_providers)
        object.__setattr__(self, "credential_custody", credential_custody)
        object.__setattr__(self, "inventory_scrubs", ordered_inventories)
        object.__setattr__(self, "loopback_controls", ordered_loopback)
        object.__setattr__(self, "browser_engines", ordered_browsers)
        object.__setattr__(self, "network_phases", ordered_networks)
        object.__setattr__(self, "sealed_cell_reconciliation", sealed_cell_reconciliation)
        object.__setattr__(
            self,
            "security_qualification_id",
            canonical_sha256_id(self.identity_payload()),
        )

    def identity_payload(self) -> dict[str, object]:
        return {
            "browser_engines": [item.canonical_payload() for item in self.browser_engines],
            "contract_id": SECURITY_QUALIFICATION_CONTRACT_V1,
            "credential_custody": self.credential_custody.canonical_payload(),
            "inventory_scrubs": [item.canonical_payload() for item in self.inventory_scrubs],
            "loopback_controls": [item.canonical_payload() for item in self.loopback_controls],
            "network_phases": [item.canonical_payload() for item in self.network_phases],
            "provider_contract_id": PROVIDER_SECURITY_CONTRACT_ID,
            "provider_controls": [item.canonical_payload() for item in self.provider_controls],
            "sealed_cell_reconciliation": self.sealed_cell_reconciliation.canonical_payload(),
        }

    def canonical_payload(self) -> dict[str, object]:
        self.validate()
        return {
            "security_qualification_id": self.security_qualification_id,
            **self.identity_payload(),
        }

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.canonical_payload())

    def validate(self) -> None:
        """Recheck nested identities and completeness before evidence is consumed."""

        _require_exact_keys(
            tuple(item.control for item in self.provider_controls),
            REQUIRED_PROVIDER_CONTROLS,
            "provider_controls",
        )
        _require_exact_keys(
            tuple(item.kind for item in self.inventory_scrubs),
            tuple(InventoryKind),
            "inventory_scrubs",
        )
        _require_exact_keys(
            tuple(item.control for item in self.loopback_controls),
            REQUIRED_LOOPBACK_CONTROLS,
            "loopback_controls",
        )
        _require_exact_keys(
            tuple(item.engine for item in self.browser_engines),
            REQUIRED_BROWSER_ENGINES,
            "browser_engines",
        )
        _require_exact_keys(
            tuple(item.phase for item in self.network_phases),
            REQUIRED_NETWORK_PHASES,
            "network_phases",
        )
        for provider_evidence in self.provider_controls:
            provider_evidence.validate()
        self.credential_custody.validate()
        for inventory_evidence in self.inventory_scrubs:
            inventory_evidence.validate()
        for loopback_evidence in self.loopback_controls:
            loopback_evidence.validate()
        for browser_evidence in self.browser_engines:
            browser_evidence.validate()
        for network_evidence in self.network_phases:
            network_evidence.validate()
        self.sealed_cell_reconciliation.validate()
        if canonical_sha256_id(self.identity_payload()) != self.security_qualification_id:
            raise _error("SECURITY_QUALIFICATION_TAMPERED", "security_qualification_id")

    def require_qualified(self) -> SecurityQualificationEvidence:
        self.validate()
        return self


_EvidenceT = TypeVar("_EvidenceT")


def _typed_evidence_tuple(
    value: object,
    expected_type: type[_EvidenceT],
    field: str,
) -> tuple[_EvidenceT, ...]:
    if type(value) not in {tuple, list}:
        raise _error("SECURITY_EVIDENCE_INCOMPLETE", field)
    checked = tuple(cast(Sequence[object], value))
    if any(type(item) is not expected_type for item in checked):
        raise _error("SECURITY_EVIDENCE_INVALID", field)
    return cast(tuple[_EvidenceT, ...], checked)


def _require_exact_keys(
    observed: tuple[StrEnum, ...],
    required: tuple[StrEnum, ...],
    field: str,
) -> None:
    if len(set(observed)) != len(observed):
        raise _error("SECURITY_EVIDENCE_DUPLICATE", field)
    if set(observed) != set(required):
        raise _error("SECURITY_EVIDENCE_INCOMPLETE", field)


_EnumT = TypeVar("_EnumT", bound=StrEnum)

_REFERENCE_FIELDS: Final = frozenset(
    {
        "code_source_id",
        "command_id",
        "configuration_id",
        "dependency_lock_id",
        "duration_seconds",
        "evidence_id",
        "evidence_reference",
        "execution",
        "execution_environment_id",
        "fixture_id",
        "result_digest",
        "retained",
        "status",
        "subject_id",
    }
)
_PROVIDER_EVIDENCE_FIELDS: Final = frozenset(
    {
        "authorization_reference_digest",
        "contract_id",
        "control",
        "provider_evidence_id",
        "provider_ids",
        "raw_provider_payload_retained",
        "reference",
        "source",
    }
)
_CREDENTIAL_EVIDENCE_FIELDS: Final = frozenset(
    {
        "credential_evidence_id",
        "credential_value_retained",
        "environment_accessed",
        "policy_id",
        "provider_verified",
        "real_credential_accessed",
        "redacted_surfaces",
        "reference",
        "synthetic_backend",
    }
)
_INVENTORY_FILE_FIELDS: Final = frozenset({"content_digest", "relative_path", "size_bytes"})
_INVENTORY_EVIDENCE_FIELDS: Final = frozenset(
    {
        "contract_id",
        "files",
        "inventory_digest",
        "inventory_evidence_id",
        "kind",
        "reference",
    }
)
_LOOPBACK_EVIDENCE_FIELDS: Final = frozenset(
    {"contract_id", "control", "loopback_evidence_id", "reference"}
)
_BROWSER_EVIDENCE_FIELDS: Final = frozenset(
    {"browser_evidence_id", "contract_id", "controls", "engine", "engine_revision", "reference"}
)
_NETWORK_EVIDENCE_FIELDS: Final = frozenset(
    {
        "allowed_endpoint_ids",
        "contract_id",
        "disposition",
        "network_evidence_id",
        "phase",
        "reference",
    }
)
_RECONCILIATION_EVIDENCE_FIELDS: Final = frozenset(
    {
        "dashboard_projection_digest",
        "reconciled_cell_count",
        "reconciliation_evidence_id",
        "reference",
        "report_digest",
        "sealed_package_digest",
        "source_attempt_id",
    }
)
_SECURITY_QUALIFICATION_FIELDS: Final = frozenset(
    {
        "browser_engines",
        "contract_id",
        "credential_custody",
        "inventory_scrubs",
        "loopback_controls",
        "network_phases",
        "provider_contract_id",
        "provider_controls",
        "sealed_cell_reconciliation",
        "security_qualification_id",
    }
)


def _strict_security_json(content: bytes) -> object:
    if type(content) is not bytes:
        raise _error("SECURITY_EVIDENCE_JSON_INVALID", "content")

    def reject_duplicate_pairs(rows: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in rows:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = value
        return result

    def reject_constant(value: str) -> None:
        raise ValueError(value)

    def finite_float(value: str) -> float:
        result = float(value)
        if not math.isfinite(result):
            raise ValueError(value)
        return result

    def bounded_int(value: str) -> int:
        result = int(value)
        if not -(2**63) <= result < 2**63:
            raise ValueError(value)
        return result

    try:
        decoded = content.decode("utf-8", errors="strict")
        result: object = json.loads(
            decoded,
            object_pairs_hook=reject_duplicate_pairs,
            parse_constant=reject_constant,
            parse_float=finite_float,
            parse_int=bounded_int,
        )
    except (UnicodeError, json.JSONDecodeError, ValueError, RecursionError):
        raise _error("SECURITY_EVIDENCE_JSON_INVALID", "content") from None
    return result


def _closed_security_mapping(
    value: object,
    fields: frozenset[str],
    *,
    field: str,
) -> dict[str, object]:
    if type(value) is not dict or set(cast(dict[object, object], value)) != fields:
        raise _error("SECURITY_EVIDENCE_SCHEMA_INVALID", field)
    if any(type(key) is not str for key in cast(dict[object, object], value)):
        raise _error("SECURITY_EVIDENCE_SCHEMA_INVALID", field)
    return cast(dict[str, object], value)


def _security_sequence(value: object, *, field: str) -> tuple[object, ...]:
    if type(value) is not list:
        raise _error("SECURITY_EVIDENCE_SCHEMA_INVALID", field)
    return tuple(cast(list[object], value))


def _security_enum(enum_type: type[_EnumT], value: object, *, field: str) -> _EnumT:
    if type(value) is not str:
        raise _error("SECURITY_EVIDENCE_SCHEMA_INVALID", field)
    try:
        return enum_type(value)
    except ValueError:
        raise _error("SECURITY_EVIDENCE_SCHEMA_INVALID", field) from None


def _require_parsed_identity(actual: object, expected: str, *, field: str) -> None:
    if type(actual) is not str or actual != expected:
        raise _error("SECURITY_EVIDENCE_IDENTITY_MISMATCH", field)


def _require_parsed_contract(actual: object, expected: str, *, field: str) -> None:
    if type(actual) is not str or actual != expected:
        raise _error("SECURITY_EVIDENCE_CONTRACT_MISMATCH", field)


def _parse_retained_reference(value: object, *, field: str) -> RetainedEvidenceReference:
    row = _closed_security_mapping(value, _REFERENCE_FIELDS, field=field)
    result = RetainedEvidenceReference(
        subject_id=row["subject_id"],
        evidence_reference=row["evidence_reference"],
        result_digest=row["result_digest"],
        code_source_id=row["code_source_id"],
        dependency_lock_id=row["dependency_lock_id"],
        configuration_id=row["configuration_id"],
        fixture_id=row["fixture_id"],
        execution_environment_id=row["execution_environment_id"],
        command_id=row["command_id"],
        status=_security_enum(EvidenceStatus, row["status"], field=f"{field}.status"),
        execution=_security_enum(
            EvidenceExecution,
            row["execution"],
            field=f"{field}.execution",
        ),
        duration_seconds=row["duration_seconds"],
        retained=row["retained"],
    )
    _require_parsed_identity(
        row["evidence_id"],
        result.evidence_id,
        field=f"{field}.evidence_id",
    )
    return result


def _parse_provider_evidence(value: object) -> ProviderControlEvidence:
    row = _closed_security_mapping(
        value,
        _PROVIDER_EVIDENCE_FIELDS,
        field="provider_controls",
    )
    _require_parsed_contract(
        row["contract_id"],
        PROVIDER_SECURITY_CONTRACT_ID,
        field="provider_controls.contract_id",
    )
    result = ProviderControlEvidence(
        control=_security_enum(
            ProviderControl,
            row["control"],
            field="provider_controls.control",
        ),
        provider_ids=_security_sequence(
            row["provider_ids"],
            field="provider_controls.provider_ids",
        ),
        source=_security_enum(
            ProviderEvidenceSource,
            row["source"],
            field="provider_controls.source",
        ),
        reference=_parse_retained_reference(
            row["reference"],
            field="provider_controls.reference",
        ),
        authorization_reference_digest=row["authorization_reference_digest"],
        raw_provider_payload_retained=row["raw_provider_payload_retained"],
        contract_id=row["contract_id"],
    )
    _require_parsed_identity(
        row["provider_evidence_id"],
        result.provider_evidence_id,
        field="provider_controls.provider_evidence_id",
    )
    return result


def _parse_credential_evidence(value: object) -> CredentialCustodyEvidence:
    row = _closed_security_mapping(
        value,
        _CREDENTIAL_EVIDENCE_FIELDS,
        field="credential_custody",
    )
    _require_parsed_contract(
        row["policy_id"],
        CREDENTIAL_POLICY_VERSION,
        field="credential_custody.policy_id",
    )
    result = CredentialCustodyEvidence(
        reference=_parse_retained_reference(
            row["reference"],
            field="credential_custody.reference",
        ),
        redacted_surfaces=tuple(
            _security_enum(
                RedactionSurface,
                item,
                field="credential_custody.redacted_surfaces",
            )
            for item in _security_sequence(
                row["redacted_surfaces"],
                field="credential_custody.redacted_surfaces",
            )
        ),
        policy_id=row["policy_id"],
        synthetic_backend=row["synthetic_backend"],
        real_credential_accessed=row["real_credential_accessed"],
        environment_accessed=row["environment_accessed"],
        provider_verified=row["provider_verified"],
        credential_value_retained=row["credential_value_retained"],
    )
    _require_parsed_identity(
        row["credential_evidence_id"],
        result.credential_evidence_id,
        field="credential_custody.credential_evidence_id",
    )
    return result


def _parse_inventory_file(value: object) -> InventoryFileEvidence:
    row = _closed_security_mapping(value, _INVENTORY_FILE_FIELDS, field="inventory_scrubs.files")
    return InventoryFileEvidence(
        relative_path=row["relative_path"],
        size_bytes=row["size_bytes"],
        content_digest=row["content_digest"],
    )


def _parse_inventory_evidence(value: object) -> InventoryScrubEvidence:
    row = _closed_security_mapping(
        value,
        _INVENTORY_EVIDENCE_FIELDS,
        field="inventory_scrubs",
    )
    _require_parsed_contract(
        row["contract_id"],
        INVENTORY_SCRUB_CONTRACT_V1,
        field="inventory_scrubs.contract_id",
    )
    result = InventoryScrubEvidence(
        kind=_security_enum(
            InventoryKind,
            row["kind"],
            field="inventory_scrubs.kind",
        ),
        files=tuple(
            _parse_inventory_file(item)
            for item in _security_sequence(row["files"], field="inventory_scrubs.files")
        ),
        inventory_digest=row["inventory_digest"],
        reference=_parse_retained_reference(
            row["reference"],
            field="inventory_scrubs.reference",
        ),
    )
    _require_parsed_identity(
        row["inventory_evidence_id"],
        result.inventory_evidence_id,
        field="inventory_scrubs.inventory_evidence_id",
    )
    return result


def _parse_loopback_evidence(value: object) -> LoopbackControlEvidence:
    row = _closed_security_mapping(
        value,
        _LOOPBACK_EVIDENCE_FIELDS,
        field="loopback_controls",
    )
    _require_parsed_contract(
        row["contract_id"],
        LOOPBACK_THREAT_MODEL_CONTRACT_ID,
        field="loopback_controls.contract_id",
    )
    result = LoopbackControlEvidence(
        control=_security_enum(
            LoopbackControl,
            row["control"],
            field="loopback_controls.control",
        ),
        reference=_parse_retained_reference(
            row["reference"],
            field="loopback_controls.reference",
        ),
    )
    _require_parsed_identity(
        row["loopback_evidence_id"],
        result.loopback_evidence_id,
        field="loopback_controls.loopback_evidence_id",
    )
    return result


def _parse_browser_evidence(value: object) -> BrowserEngineEvidence:
    row = _closed_security_mapping(
        value,
        _BROWSER_EVIDENCE_FIELDS,
        field="browser_engines",
    )
    _require_parsed_contract(
        row["contract_id"],
        BROWSER_ACCESSIBILITY_PRIVACY_CONTRACT_ID,
        field="browser_engines.contract_id",
    )
    result = BrowserEngineEvidence(
        engine=_security_enum(
            BrowserEngine,
            row["engine"],
            field="browser_engines.engine",
        ),
        engine_revision=row["engine_revision"],
        controls=tuple(
            _security_enum(
                BrowserControl,
                item,
                field="browser_engines.controls",
            )
            for item in _security_sequence(
                row["controls"],
                field="browser_engines.controls",
            )
        ),
        reference=_parse_retained_reference(
            row["reference"],
            field="browser_engines.reference",
        ),
    )
    _require_parsed_identity(
        row["browser_evidence_id"],
        result.browser_evidence_id,
        field="browser_engines.browser_evidence_id",
    )
    return result


def _parse_network_evidence(value: object) -> NetworkPhaseEvidence:
    row = _closed_security_mapping(
        value,
        _NETWORK_EVIDENCE_FIELDS,
        field="network_phases",
    )
    _require_parsed_contract(
        row["contract_id"],
        NETWORK_ISOLATION_CONTRACT_ID,
        field="network_phases.contract_id",
    )
    result = NetworkPhaseEvidence(
        phase=_security_enum(
            NetworkPhase,
            row["phase"],
            field="network_phases.phase",
        ),
        disposition=_security_enum(
            NetworkDisposition,
            row["disposition"],
            field="network_phases.disposition",
        ),
        allowed_endpoint_ids=_security_sequence(
            row["allowed_endpoint_ids"],
            field="network_phases.allowed_endpoint_ids",
        ),
        reference=_parse_retained_reference(
            row["reference"],
            field="network_phases.reference",
        ),
    )
    _require_parsed_identity(
        row["network_evidence_id"],
        result.network_evidence_id,
        field="network_phases.network_evidence_id",
    )
    return result


def _parse_reconciliation_evidence(value: object) -> SealedCellReconciliationEvidence:
    row = _closed_security_mapping(
        value,
        _RECONCILIATION_EVIDENCE_FIELDS,
        field="sealed_cell_reconciliation",
    )
    result = SealedCellReconciliationEvidence(
        source_attempt_id=row["source_attempt_id"],
        sealed_package_digest=row["sealed_package_digest"],
        dashboard_projection_digest=row["dashboard_projection_digest"],
        report_digest=row["report_digest"],
        reconciled_cell_count=row["reconciled_cell_count"],
        reference=_parse_retained_reference(
            row["reference"],
            field="sealed_cell_reconciliation.reference",
        ),
    )
    _require_parsed_identity(
        row["reconciliation_evidence_id"],
        result.reconciliation_evidence_id,
        field="sealed_cell_reconciliation.reconciliation_evidence_id",
    )
    return result


def parse_security_qualification_evidence(content: bytes) -> SecurityQualificationEvidence:
    """Strictly reconstruct one canonical, already-executed M7-003 evidence file."""

    decoded = _strict_security_json(content)
    row = _closed_security_mapping(
        decoded,
        _SECURITY_QUALIFICATION_FIELDS,
        field="security_qualification",
    )
    _require_parsed_contract(
        row["contract_id"],
        SECURITY_QUALIFICATION_CONTRACT_V1,
        field="security_qualification.contract_id",
    )
    _require_parsed_contract(
        row["provider_contract_id"],
        PROVIDER_SECURITY_CONTRACT_ID,
        field="security_qualification.provider_contract_id",
    )
    result = SecurityQualificationEvidence(
        provider_controls=tuple(
            _parse_provider_evidence(item)
            for item in _security_sequence(
                row["provider_controls"],
                field="provider_controls",
            )
        ),
        credential_custody=_parse_credential_evidence(row["credential_custody"]),
        inventory_scrubs=tuple(
            _parse_inventory_evidence(item)
            for item in _security_sequence(
                row["inventory_scrubs"],
                field="inventory_scrubs",
            )
        ),
        loopback_controls=tuple(
            _parse_loopback_evidence(item)
            for item in _security_sequence(
                row["loopback_controls"],
                field="loopback_controls",
            )
        ),
        browser_engines=tuple(
            _parse_browser_evidence(item)
            for item in _security_sequence(
                row["browser_engines"],
                field="browser_engines",
            )
        ),
        network_phases=tuple(
            _parse_network_evidence(item)
            for item in _security_sequence(
                row["network_phases"],
                field="network_phases",
            )
        ),
        sealed_cell_reconciliation=_parse_reconciliation_evidence(
            row["sealed_cell_reconciliation"]
        ),
    )
    _require_parsed_identity(
        row["security_qualification_id"],
        result.security_qualification_id,
        field="security_qualification.security_qualification_id",
    )
    result.require_qualified()
    try:
        canonical = result.canonical_bytes()
    except (TypeError, ValueError):
        raise _error("SECURITY_EVIDENCE_NOT_CANONICAL", "content") from None
    if canonical != content:
        raise _error("SECURITY_EVIDENCE_NOT_CANONICAL", "content")
    return result


__all__ = [
    "ALLOWED_ACQUISITION_ENDPOINT_IDS",
    "BROWSER_ACCESSIBILITY_PRIVACY_CONTRACT_ID",
    "BROWSER_ACCESSIBILITY_PRIVACY_CONTRACT_V1",
    "INVENTORY_SCRUB_CONTRACT_V1",
    "LOOPBACK_THREAT_MODEL_CONTRACT_ID",
    "LOOPBACK_THREAT_MODEL_CONTRACT_V1",
    "NETWORK_ISOLATION_CONTRACT_ID",
    "NETWORK_ISOLATION_CONTRACT_V1",
    "PROVIDER_SECURITY_CONTRACT_ID",
    "PROVIDER_SECURITY_CONTRACT_V1",
    "REQUIRED_BROWSER_CONTROLS",
    "REQUIRED_BROWSER_ENGINES",
    "REQUIRED_LOOPBACK_CONTROLS",
    "REQUIRED_NETWORK_PHASES",
    "REQUIRED_PROVIDER_CONTROLS",
    "REQUIRED_REDACTION_SURFACES",
    "SECURITY_QUALIFICATION_CONTRACT_V1",
    "BrowserControl",
    "BrowserEngine",
    "BrowserEngineEvidence",
    "CandidateInventoryFile",
    "CredentialCustodyEvidence",
    "EvidenceExecution",
    "InventoryFileEvidence",
    "InventoryKind",
    "InventoryScrubEvidence",
    "LoopbackControl",
    "LoopbackControlEvidence",
    "NetworkDisposition",
    "NetworkPhase",
    "NetworkPhaseEvidence",
    "ProviderControl",
    "ProviderControlEvidence",
    "ProviderEvidenceSource",
    "RedactionSurface",
    "RetainedEvidenceReference",
    "SealedCellReconciliationEvidence",
    "SecurityQualificationError",
    "SecurityQualificationEvidence",
    "parse_security_qualification_evidence",
    "scrub_candidate_inventory",
]
