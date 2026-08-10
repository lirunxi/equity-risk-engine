"""Strict executable JSON schemas for LOCAL_LOOPBACK_API_V1."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr

LOCAL_API_VERSION = "LOCAL_LOOPBACK_API_V1"
# D115's explicit 100-holding portfolio/resource scale is also the fail-closed cap for
# public finding, child-attempt, result-attempt, and schema-catalog collections.
MAX_PUBLIC_COLLECTION_ITEMS = 100
MAX_PUBLIC_IDENTIFIER_LENGTH = 200
MAX_PUBLIC_CODE_LENGTH = 100

DecimalString = Annotated[str, Field(min_length=1, max_length=40)]
IdentifierString = Annotated[
    str,
    Field(min_length=1, max_length=MAX_PUBLIC_IDENTIFIER_LENGTH),
]
DigestString = Annotated[
    str,
    Field(min_length=71, max_length=71, pattern=r"^sha256-[0-9a-f]{64}$"),
]
CodeString = Annotated[
    str,
    Field(
        min_length=1,
        max_length=MAX_PUBLIC_CODE_LENGTH,
        pattern=r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*$",
    ),
]
CanonicalDecimalString = Annotated[
    str,
    Field(
        min_length=1,
        max_length=80,
        pattern=r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$",
    ),
]
SchemaVersionString = Annotated[
    str,
    Field(
        min_length=3,
        max_length=20,
        pattern=r"^(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)$",
    ),
]
TickerString = Annotated[
    str,
    Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9.-]+$"),
]
CredentialStateToken = Annotated[
    Literal[
        "NOT_CONFIGURED",
        "CONFIGURED_OS_STORE",
        "CONFIGURED_SESSION_ONLY",
        "CONFIGURED_DEVELOPMENT_ENVIRONMENT",
    ],
    Field(min_length=1, max_length=40),
]
WorkflowStateToken = Annotated[
    Literal[
        "VALIDATING",
        "RESOLVING",
        "ACQUIRING",
        "AWAITING_STALE_CACHE_CONSENT",
        "SEALING_INPUTS",
        "CALCULATING_1D",
        "CALCULATING_10D",
        "BACKTESTING",
        "SEALING_RESULTS",
        "RENDERING",
    ],
    Field(min_length=1, max_length=40),
]
AttemptStatusToken = Annotated[
    Literal[
        "CREATED",
        "RUNNING",
        "COMPLETED",
        "COMPLETED_WITH_WARNINGS",
        "PARTIAL",
        "FAILED",
        "CANCELLED",
    ],
    Field(min_length=1, max_length=40),
]
TerminalOutcomeToken = Annotated[
    Literal[
        "COMPLETED",
        "COMPLETED_WITH_WARNINGS",
        "PARTIAL",
        "FAILED",
        "CANCELLED",
    ],
    Field(min_length=1, max_length=40),
]


class StrictApiModel(BaseModel):
    """Closed JSON model: no coercion, aliases, or undeclared fields."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        validate_default=True,
        populate_by_name=False,
        str_strip_whitespace=False,
    )


class PortfolioHoldingRequest(StrictApiModel):
    ticker: TickerString
    weight: DecimalString


class PortfolioIntentRequest(StrictApiModel):
    schema_version: Annotated[
        Literal["RETAIL_WEIGHT_PORTFOLIO_V1"],
        Field(min_length=1, max_length=80),
    ]
    portfolio_amount: DecimalString
    holdings: Annotated[list[PortfolioHoldingRequest], Field(min_length=1, max_length=100)]


class CanonicalPortfolioHoldingResponse(StrictApiModel):
    entered_ticker: TickerString
    lookup_ticker: TickerString
    weight: CanonicalDecimalString
    allocation_amount: CanonicalDecimalString


class PortfolioIntentValidationResponse(StrictApiModel):
    schema_version: Annotated[
        Literal["PORTFOLIO_INTENT_VALIDATION_RESPONSE_V1"],
        Field(min_length=1, max_length=80),
    ]
    source_intent_id: DigestString
    portfolio_amount: CanonicalDecimalString
    holdings: Annotated[
        list[CanonicalPortfolioHoldingResponse],
        Field(min_length=1, max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]


class CredentialSetupRequest(StrictApiModel):
    schema_version: Annotated[
        Literal["TIINGO_CREDENTIAL_SETUP_REQUEST_V1"],
        Field(min_length=1, max_length=80),
    ]
    credential: Annotated[SecretStr, Field(min_length=1, max_length=4_090)]
    persist_to_os_store: bool


class CredentialConnectionResponse(StrictApiModel):
    schema_version: Annotated[
        Literal["TIINGO_CONNECTION_STATUS_RESPONSE_V1"],
        Field(min_length=1, max_length=80),
    ]
    provider_id: Annotated[
        Literal["TIINGO_EOD_V1"],
        Field(min_length=1, max_length=40),
    ]
    policy_version: IdentifierString
    state: CredentialStateToken
    credential_available: bool
    persists_after_process_exit: bool
    secure_store_available: bool
    provider_verified: Literal[False]
    finding_codes: Annotated[
        list[CodeString],
        Field(max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]


class ResolvedHoldingResponse(StrictApiModel):
    entered_ticker: TickerString
    lookup_ticker: TickerString
    weight: CanonicalDecimalString
    allocation_amount: CanonicalDecimalString
    security_id: IdentifierString
    provider_resolution_id: IdentifierString
    provider_symbol: IdentifierString
    security_name: IdentifierString
    exchange: IdentifierString
    currency: Annotated[Literal["USD"], Field(min_length=3, max_length=3)]
    instrument_type: Annotated[Literal["EQUITY"], Field(min_length=6, max_length=6)]
    active: Literal[True]
    effective_from: date
    effective_to: date
    finding_codes: Annotated[
        list[CodeString],
        Field(max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]


class ResolvedPortfolioIntentResponse(StrictApiModel):
    schema_version: Annotated[
        Literal["RESOLVED_PORTFOLIO_INTENT_RESPONSE_V1"],
        Field(min_length=1, max_length=80),
    ]
    resolved_intent_id: DigestString
    source_intent_id: DigestString
    provider_id: IdentifierString
    provider_policy_id: IdentifierString
    resolution_policy_version: IdentifierString
    portfolio_amount: CanonicalDecimalString
    holdings: Annotated[
        list[ResolvedHoldingResponse],
        Field(min_length=1, max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]


class WorkflowStartRequest(StrictApiModel):
    schema_version: Annotated[
        Literal["ANALYSIS_WORKFLOW_START_REQUEST_V1"],
        Field(min_length=1, max_length=80),
    ]
    resolved_intent_id: DigestString
    retry_of_workflow_id: IdentifierString | None = None


class StaleCacheConsentRequest(StrictApiModel):
    schema_version: Annotated[
        Literal["STALE_CACHE_CONSENT_REQUEST_V1"],
        Field(min_length=1, max_length=80),
    ]
    snapshot_id: DigestString


class WorkflowCancelRequest(StrictApiModel):
    schema_version: Annotated[
        Literal["WORKFLOW_CANCEL_REQUEST_V1"],
        Field(min_length=1, max_length=80),
    ]


class WorkflowChildResponse(StrictApiModel):
    calculation_id: DigestString
    attempt_id: IdentifierString
    status: AttemptStatusToken
    sealed: bool


class PendingStaleCacheResponse(StrictApiModel):
    snapshot_id: DigestString
    snapshot_session_date: date
    latest_finalized_session_date: date
    completed_session_age: Annotated[int, Field(ge=0)]
    calendar_day_age: Annotated[int, Field(ge=0)]
    consent_expires_at: datetime
    provider_policy_id: IdentifierString
    fresh_failure_attempt_id: IdentifierString
    fresh_failure_code: CodeString
    fresh_failure_remediation_code: CodeString


class WorkflowResponse(StrictApiModel):
    schema_version: Annotated[
        Literal["ANALYSIS_WORKFLOW_RESPONSE_V1"],
        Field(min_length=1, max_length=80),
    ]
    workflow_id: IdentifierString
    resolved_intent_id: DigestString
    retry_of_workflow_id: IdentifierString | None
    state: WorkflowStateToken
    progress_percent: Annotated[int, Field(ge=0, le=100)] | None
    outcome: TerminalOutcomeToken | None
    outcome_code: CodeString | None
    terminal_at: datetime | None
    result_attempt_ids: Annotated[
        list[IdentifierString],
        Field(max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]
    child_attempts: Annotated[
        list[WorkflowChildResponse],
        Field(max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]
    pending_stale_cache: PendingStaleCacheResponse | None
    stale_cache_consent_snapshot_id: DigestString | None


class WorkflowEventResponse(StrictApiModel):
    schema_version: Annotated[
        Literal["WORKFLOW_EVENT_V1"],
        Field(min_length=1, max_length=80),
    ]
    workflow_id: IdentifierString
    sequence_number: Annotated[int, Field(ge=0)]
    state: WorkflowStateToken
    event_at: datetime
    progress_percent: Annotated[int, Field(ge=0, le=100)] | None


class AttemptResponse(StrictApiModel):
    schema_version: Annotated[
        Literal["SEALED_ATTEMPT_RESPONSE_V1"],
        Field(min_length=1, max_length=80),
    ]
    attempt_id: IdentifierString
    calculation_id: DigestString
    status: TerminalOutcomeToken
    has_public_financial_result: bool
    failure_code: CodeString | None
    schema_catalog: Annotated[
        dict[IdentifierString, SchemaVersionString],
        Field(min_length=1, max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]


class ReportRenderRequest(StrictApiModel):
    schema_version: Annotated[
        Literal["REPORT_RENDER_REQUEST_V1"],
        Field(min_length=1, max_length=80),
    ]
    attempt_id: IdentifierString


class ApiErrorResponse(StrictApiModel):
    schema_version: Annotated[
        Literal["LOCAL_API_ERROR_V1"],
        Field(min_length=1, max_length=80),
    ] = "LOCAL_API_ERROR_V1"
    error_code: CodeString
    remediation_code: CodeString
    field: Annotated[
        str,
        Field(
            min_length=1,
            max_length=MAX_PUBLIC_CODE_LENGTH,
            pattern=r"^[A-Za-z][A-Za-z0-9_.\[\]-]{0,99}$",
        ),
    ]
    retryable: bool


__all__ = [
    "LOCAL_API_VERSION",
    "MAX_PUBLIC_CODE_LENGTH",
    "MAX_PUBLIC_COLLECTION_ITEMS",
    "MAX_PUBLIC_IDENTIFIER_LENGTH",
    "ApiErrorResponse",
    "AttemptResponse",
    "AttemptStatusToken",
    "CanonicalPortfolioHoldingResponse",
    "CredentialConnectionResponse",
    "CredentialSetupRequest",
    "CredentialStateToken",
    "PendingStaleCacheResponse",
    "PortfolioHoldingRequest",
    "PortfolioIntentRequest",
    "PortfolioIntentValidationResponse",
    "ReportRenderRequest",
    "ResolvedHoldingResponse",
    "ResolvedPortfolioIntentResponse",
    "StaleCacheConsentRequest",
    "StrictApiModel",
    "TerminalOutcomeToken",
    "WorkflowCancelRequest",
    "WorkflowChildResponse",
    "WorkflowEventResponse",
    "WorkflowResponse",
    "WorkflowStateToken",
    "WorkflowStartRequest",
]
