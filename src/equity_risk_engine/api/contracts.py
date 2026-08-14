"""Non-executable API resource, error, and exact-attempt read contracts."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, cast

from equity_risk_engine.domain.identifiers import normalize_identifier
from equity_risk_engine.domain.vocabulary import FailureCode
from equity_risk_engine.persistence.contracts import (
    PersistenceContractError,
    SealedPackage,
    validate_sealed_package,
)


class ApiMethod(StrEnum):
    """Methods used by the accepted local API inventory."""

    GET = "GET"
    POST = "POST"
    PUT = "PUT"
    DELETE = "DELETE"


class ApiFinancialRole(StrEnum):
    """Explicitly bound the authority of each local API resource."""

    NONE = "NONE"
    CREDENTIAL_CUSTODY_ONLY = "CREDENTIAL_CUSTODY_ONLY"
    ACQUISITION_METADATA_ONLY = "ACQUISITION_METADATA_ONLY"
    ORCHESTRATION_ONLY = "ORCHESTRATION_ONLY"
    SEALED_READ_NO_RECALCULATION = "SEALED_READ_NO_RECALCULATION"
    RENDER_ONLY = "RENDER_ONLY"
    FINANCIAL_COMPUTATION = "FINANCIAL_COMPUTATION"


@dataclass(frozen=True, slots=True, init=False)
class ApiResourceDescriptor:
    """One accepted resource description without an executable schema or route."""

    method: ApiMethod
    path: str
    financial_role: ApiFinancialRole
    purpose: str
    executable_schema: bool

    def __init__(
        self,
        *,
        method: object,
        path: object,
        financial_role: object,
        purpose: object,
    ) -> None:
        try:
            checked_purpose = normalize_identifier(purpose)
        except ValueError:
            raise ValueError("API_RESOURCE_INVALID") from None
        if (
            type(method) is not ApiMethod
            or type(path) is not str
            or not path.startswith("/api/v1/")
            or "//" in path
            or any(character.isspace() for character in path)
            or type(financial_role) is not ApiFinancialRole
            or financial_role is ApiFinancialRole.FINANCIAL_COMPUTATION
        ):
            raise ValueError("API_RESOURCE_INVALID")
        object.__setattr__(self, "method", method)
        object.__setattr__(self, "path", path)
        object.__setattr__(self, "financial_role", financial_role)
        object.__setattr__(self, "purpose", checked_purpose)
        object.__setattr__(self, "executable_schema", False)


def _resource(
    method: ApiMethod,
    path: str,
    role: ApiFinancialRole,
    purpose: str,
) -> ApiResourceDescriptor:
    return ApiResourceDescriptor(
        method=method,
        path=path,
        financial_role=role,
        purpose=purpose,
    )


API_RESOURCES: Final = (
    _resource(
        ApiMethod.POST,
        "/api/v1/portfolio-intents:validate",
        ApiFinancialRole.NONE,
        "Validate portfolio intent syntax and constraints",
    ),
    _resource(
        ApiMethod.GET,
        "/api/v1/provider-connections/tiingo",
        ApiFinancialRole.NONE,
        "Read safe provider connection status",
    ),
    _resource(
        ApiMethod.PUT,
        "/api/v1/provider-connections/tiingo/credential",
        ApiFinancialRole.CREDENTIAL_CUSTODY_ONLY,
        "Store a credential through approved operating-system custody",
    ),
    _resource(
        ApiMethod.DELETE,
        "/api/v1/provider-connections/tiingo/credential",
        ApiFinancialRole.CREDENTIAL_CUSTODY_ONLY,
        "Delete the provider credential from approved custody",
    ),
    _resource(
        ApiMethod.POST,
        "/api/v1/portfolio-intents:resolve",
        ApiFinancialRole.ACQUISITION_METADATA_ONLY,
        "Resolve descriptive symbols to exact provider securities",
    ),
    _resource(
        ApiMethod.POST,
        "/api/v1/analysis-workflows",
        ApiFinancialRole.ORCHESTRATION_ONLY,
        "Create one analysis workflow",
    ),
    _resource(
        ApiMethod.GET,
        "/api/v1/analysis-workflows/{workflow_id}",
        ApiFinancialRole.NONE,
        "Read one exact workflow",
    ),
    _resource(
        ApiMethod.GET,
        "/api/v1/analysis-workflows/{workflow_id}/events",
        ApiFinancialRole.NONE,
        "Read append-only workflow events",
    ),
    _resource(
        ApiMethod.POST,
        "/api/v1/analysis-workflows/{workflow_id}:use-stale-cache",
        ApiFinancialRole.ORCHESTRATION_ONLY,
        "Record exact stale-cache consent",
    ),
    _resource(
        ApiMethod.POST,
        "/api/v1/analysis-workflows/{workflow_id}:cancel",
        ApiFinancialRole.ORCHESTRATION_ONLY,
        "Cancel an active workflow",
    ),
    _resource(
        ApiMethod.GET,
        "/api/v1/attempts/{attempt_id}/dashboard",
        ApiFinancialRole.SEALED_READ_NO_RECALCULATION,
        "Read the dashboard projection for one sealed attempt",
    ),
    _resource(
        ApiMethod.POST,
        "/api/v1/report-renders",
        ApiFinancialRole.RENDER_ONLY,
        "Request rendering from one sealed attempt",
    ),
    _resource(
        ApiMethod.GET,
        "/api/v1/report-renders/{report_attempt_id}/content",
        ApiFinancialRole.SEALED_READ_NO_RECALCULATION,
        "Download one exact completed sealed report attempt",
    ),
    _resource(
        ApiMethod.GET,
        "/api/v1/attempts/{attempt_id}",
        ApiFinancialRole.NONE,
        "Read one exact attempt record",
    ),
)


@dataclass(frozen=True, slots=True, init=False)
class ApiErrorDescriptor:
    """Safe typed error/remediation metadata for a future public envelope."""

    error_code: FailureCode
    remediation_code: FailureCode
    field: str
    retryable: bool

    def __init__(
        self,
        *,
        error_code: object,
        remediation_code: object,
        field: object,
        retryable: object,
    ) -> None:
        if (
            type(error_code) is not FailureCode
            or type(remediation_code) is not FailureCode
            or type(retryable) is not bool
        ):
            raise ValueError("API_ERROR_DESCRIPTOR_INVALID")
        try:
            checked_field = normalize_identifier(field)
        except ValueError:
            raise ValueError("API_ERROR_DESCRIPTOR_INVALID") from None
        if any(token in checked_field.lower() for token in ("token", "secret", "password")):
            raise ValueError("API_ERROR_DESCRIPTOR_INVALID")
        object.__setattr__(self, "error_code", error_code)
        object.__setattr__(self, "remediation_code", remediation_code)
        object.__setattr__(self, "field", checked_field)
        object.__setattr__(self, "retryable", retryable)


class ExactAttemptReader:
    """Read sealed packages only by exact attempt ID and revalidate every read."""

    __slots__ = ("_packages",)

    def __init__(self, packages: object) -> None:
        if not isinstance(packages, Mapping):
            raise PersistenceContractError(FailureCode("SEALED_PACKAGE_INVALID"), field="packages")
        checked: dict[str, SealedPackage] = {}
        for raw_attempt_id, raw_package in cast(Mapping[object, object], packages).items():
            if type(raw_attempt_id) is not str or type(raw_package) is not SealedPackage:
                raise PersistenceContractError(
                    FailureCode("SEALED_PACKAGE_INVALID"), field="packages"
                )
            package = validate_sealed_package(raw_package)
            if raw_attempt_id != package.attempt_id or raw_attempt_id in checked:
                raise PersistenceContractError(
                    FailureCode("SEALED_PACKAGE_ATTEMPT_MISMATCH"), field="attempt_id"
                )
            checked[raw_attempt_id] = package
        self._packages = tuple(sorted(checked.items()))

    def read(self, attempt_id: object) -> SealedPackage:
        if type(attempt_id) is not str:
            raise PersistenceContractError(
                FailureCode("SEALED_PACKAGE_ATTEMPT_MISMATCH"), field="attempt_id"
            )
        package = dict(self._packages).get(attempt_id)
        if package is None:
            raise PersistenceContractError(
                FailureCode("SEALED_PACKAGE_ATTEMPT_MISMATCH"), field="attempt_id"
            )
        return validate_sealed_package(package)
