"""Strict executable JSON schemas for LOCAL_LOOPBACK_API_V1."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal, Self, TypeAlias, cast

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)

from equity_risk_engine.domain.canonical import canonical_json

LOCAL_API_VERSION = "LOCAL_LOOPBACK_API_V1"
# D115's explicit 100-holding portfolio/resource scale is also the fail-closed cap for
# public finding, child-attempt, result-attempt, and schema-catalog collections.
MAX_PUBLIC_COLLECTION_ITEMS = 100
MAX_PUBLIC_IDENTIFIER_LENGTH = 200
MAX_PUBLIC_CODE_LENGTH = 100
MAX_DASHBOARD_RESPONSE_CHARACTERS = 512 * 1024
MAX_DASHBOARD_RESPONSE_UTF8_BYTES = 512 * 1024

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
ReportTerminalOutcomeToken = Annotated[
    Literal[
        "COMPLETED",
        "COMPLETED_WITH_WARNINGS",
        "FAILED",
        "CANCELLED",
    ],
    Field(min_length=1, max_length=40),
]
DashboardSectionToken = Annotated[
    Literal[
        "PORTFOLIO_BUILDER",
        "ANALYSIS_OVERVIEW",
        "RISK_AND_MODEL_COMPARISON",
        "RISK_DRIVERS",
        "BACKTESTING",
        "DATA_METHODOLOGY_AND_LINEAGE",
    ],
    Field(min_length=1, max_length=40),
]
DisplayAvailabilityToken = Annotated[
    Literal["AVAILABLE", "NOT_AVAILABLE", "NOT_APPLICABLE", "FAILED"],
    Field(min_length=1, max_length=20),
]
FormatPolicyToken = Annotated[
    Literal[
        "USD_AMOUNT_2DP_V1",
        "PORTFOLIO_PERCENT_2DP_V1",
        "DECIMAL_4DP_V1",
        "INTEGER_V1",
        "SESSION_DATE_V1",
        "IDENTIFIER_V1",
    ],
    Field(min_length=1, max_length=40),
]
DisclosureLayerToken = Annotated[
    Literal["PLAIN_LANGUAGE", "REVIEWER_DETAIL"],
    Field(min_length=1, max_length=30),
]
DisplayString = Annotated[str, Field(min_length=1, max_length=500)]
ExplanationString = Annotated[str, Field(min_length=1, max_length=4_000)]
SourceRelativePathString = Annotated[
    str,
    Field(min_length=1, max_length=500, pattern=r"^[A-Za-z0-9._/-]+$"),
]
RawString = Annotated[StrictStr, Field(min_length=1, max_length=500)]
RawScalar: TypeAlias = RawString | StrictFloat | StrictInt | StrictBool


class StrictApiModel(BaseModel):
    """Closed JSON model: no coercion, aliases, or undeclared fields."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        validate_default=True,
        populate_by_name=False,
        str_strip_whitespace=False,
        allow_inf_nan=False,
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
        Field(max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]

    @model_validator(mode="after")
    def validate_terminal_shape(self) -> Self:
        empty_catalog_allowed = self.status in {"FAILED", "CANCELLED"}
        failure_required = self.status in {"PARTIAL", "FAILED", "CANCELLED"}
        if (
            (not self.schema_catalog and not empty_catalog_allowed)
            or (self.has_public_financial_result != (self.status not in {"FAILED", "CANCELLED"}))
            or (failure_required != (self.failure_code is not None))
        ):
            raise ValueError("attempt response terminal shape is invalid")
        return self


class SourceCellLocatorResponse(StrictApiModel):
    source_relative_path: SourceRelativePathString
    source_schema_name: IdentifierString
    source_schema_version: SchemaVersionString
    source_primary_key: Annotated[
        dict[IdentifierString, RawScalar],
        Field(min_length=1, max_length=20),
    ]
    source_field: IdentifierString

    @model_validator(mode="after")
    def validate_relative_path(self) -> Self:
        parts = self.source_relative_path.split("/")
        if self.source_relative_path.startswith("/") or any(
            part in {"", ".", ".."} for part in parts
        ):
            raise ValueError("source relative path is invalid")
        return self


class DashboardValueResponse(StrictApiModel):
    availability: DisplayAvailabilityToken
    raw_value: RawScalar | None
    display_value: DisplayString | None
    format_policy_id: FormatPolicyToken | None
    source: SourceCellLocatorResponse | None
    reason_code: CodeString | None

    @model_validator(mode="after")
    def validate_availability_shape(self) -> Self:
        available = self.availability == "AVAILABLE"
        value_fields = (
            self.raw_value,
            self.display_value,
            self.format_policy_id,
            self.source,
        )
        if (
            (available and (not all(value is not None for value in value_fields)))
            or (not available and any(value is not None for value in value_fields))
            or available == (self.reason_code is not None)
        ):
            raise ValueError("dashboard value availability shape is invalid")
        if available:
            numeric = self.format_policy_id in {
                "USD_AMOUNT_2DP_V1",
                "PORTFOLIO_PERCENT_2DP_V1",
                "DECIMAL_4DP_V1",
            }
            integer = self.format_policy_id == "INTEGER_V1"
            textual = self.format_policy_id in {"SESSION_DATE_V1", "IDENTIFIER_V1"}
            if (
                (numeric and type(self.raw_value) not in {int, float})
                or (integer and type(self.raw_value) is not int)
                or (textual and type(self.raw_value) is not str)
            ):
                raise ValueError("dashboard value does not match its format policy")
            if self.format_policy_id == "SESSION_DATE_V1":
                try:
                    parsed = date.fromisoformat(cast(str, self.raw_value))
                except ValueError:
                    raise ValueError("dashboard session date is invalid") from None
                if parsed.isoformat() != self.raw_value:
                    raise ValueError("dashboard session date is invalid")
        return self


class DashboardMetricResponse(StrictApiModel):
    metric_id: IdentifierString
    label: DisplayString
    unit: IdentifierString
    value: DashboardValueResponse
    explanation: ExplanationString
    limitation: ExplanationString
    warning_codes: Annotated[
        list[CodeString],
        Field(max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]


class DashboardTableCellResponse(StrictApiModel):
    column_id: IdentifierString
    value: DashboardValueResponse


class DashboardTableRowResponse(StrictApiModel):
    row_id: IdentifierString
    label: DisplayString
    cells: Annotated[
        list[DashboardTableCellResponse],
        Field(max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]


class DashboardTableResponse(StrictApiModel):
    table_id: IdentifierString
    caption: DisplayString
    column_ids: Annotated[
        list[IdentifierString],
        Field(max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]
    rows: Annotated[
        list[DashboardTableRowResponse],
        Field(max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]

    @model_validator(mode="after")
    def validate_table_shape(self) -> Self:
        if (
            not self.column_ids
            or not self.rows
            or len(self.column_ids) != len(set(self.column_ids))
            or len(self.rows) != len({row.row_id for row in self.rows})
        ):
            raise ValueError("dashboard table identities are not unique")
        for row in self.rows:
            observed_columns = [cell.column_id for cell in row.cells]
            if observed_columns != self.column_ids:
                raise ValueError("dashboard table row does not match its columns")
        return self


class DashboardChartPointResponse(StrictApiModel):
    point_id: IdentifierString
    label: DisplayString
    x: DashboardValueResponse
    y: DashboardValueResponse


class DashboardChartSeriesResponse(StrictApiModel):
    series_id: IdentifierString
    label: DisplayString
    points: Annotated[
        list[DashboardChartPointResponse],
        Field(max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]

    @model_validator(mode="after")
    def validate_point_identities(self) -> Self:
        if not self.points or len(self.points) != len({point.point_id for point in self.points}):
            raise ValueError("dashboard chart point identities are not unique")
        return self


class DashboardChartResponse(StrictApiModel):
    chart_id: IdentifierString
    title: DisplayString
    accessible_label: DisplayString
    text_alternative: ExplanationString
    table_id: IdentifierString
    series: Annotated[
        list[DashboardChartSeriesResponse],
        Field(max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]

    @model_validator(mode="after")
    def validate_series_identities(self) -> Self:
        if not self.series or len(self.series) != len({series.series_id for series in self.series}):
            raise ValueError("dashboard chart series identities are not unique")
        return self


class DashboardCorrelationSourceResponse(StrictApiModel):
    """One compact locator template whose exact primary key comes from grid axes."""

    source_relative_path: Annotated[
        Literal["results/retail-correlation.v1.json"],
        Field(min_length=1, max_length=500),
    ]
    source_schema_name: Annotated[
        Literal["retail-correlation"],
        Field(min_length=1, max_length=80),
    ]
    source_schema_version: Annotated[Literal["1.0"], Field(min_length=3, max_length=3)]
    source_field: Annotated[Literal["correlation"], Field(min_length=1, max_length=40)]
    row_primary_key_field: Annotated[
        Literal["row_security_id"],
        Field(min_length=1, max_length=40),
    ]
    column_primary_key_field: Annotated[
        Literal["column_security_id"],
        Field(min_length=1, max_length=40),
    ]


CorrelationValue = Annotated[StrictFloat, Field(ge=-1.0, le=1.0)]


class DashboardCorrelationMatrixResponse(StrictApiModel):
    """D129's exact source-indexed square without 10,000 repeated locators."""

    matrix_id: Annotated[
        Literal["HOLDING_CORRELATION_252D"],
        Field(min_length=1, max_length=80),
    ]
    title: DisplayString
    accessible_label: DisplayString
    text_alternative: ExplanationString
    table_id: Annotated[
        Literal["HOLDING_CORRELATION_ACCESSIBLE_TABLE"],
        Field(min_length=1, max_length=80),
    ]
    ordered_security_ids: Annotated[
        list[IdentifierString],
        Field(min_length=1, max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]
    values: Annotated[
        list[
            Annotated[
                list[CorrelationValue],
                Field(min_length=1, max_length=MAX_PUBLIC_COLLECTION_ITEMS),
            ]
        ],
        Field(min_length=1, max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]
    source: DashboardCorrelationSourceResponse

    @model_validator(mode="after")
    def validate_matrix_shape(self) -> Self:
        size = len(self.ordered_security_ids)
        if (
            size != len(set(self.ordered_security_ids))
            or len(self.values) != size
            or any(len(row) != size for row in self.values)
        ):
            raise ValueError("dashboard correlation matrix shape is invalid")
        for row_index, row in enumerate(self.values):
            if row[row_index] != 1.0:
                raise ValueError("dashboard correlation diagonal is invalid")
            for column_index, value in enumerate(row):
                if value != self.values[column_index][row_index]:
                    raise ValueError("dashboard correlation symmetry is invalid")
        return self


class DashboardSectionResponse(StrictApiModel):
    section_id: DashboardSectionToken
    title: DisplayString
    availability: DisplayAvailabilityToken
    reason_code: CodeString | None
    disclosure_layers: Annotated[
        list[DisclosureLayerToken],
        Field(min_length=2, max_length=2),
    ]
    metrics: Annotated[
        list[DashboardMetricResponse],
        Field(max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]
    tables: Annotated[
        list[DashboardTableResponse],
        Field(max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]
    charts: Annotated[
        list[DashboardChartResponse],
        Field(max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]
    correlation_matrices: Annotated[
        list[DashboardCorrelationMatrixResponse],
        Field(max_length=1),
    ] = Field(default_factory=list)
    explanations: Annotated[
        list[ExplanationString],
        Field(min_length=1, max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]
    limitations: Annotated[
        list[ExplanationString],
        Field(min_length=1, max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]

    @model_validator(mode="after")
    def validate_section_shape(self) -> Self:
        if self.disclosure_layers != ["PLAIN_LANGUAGE", "REVIEWER_DETAIL"]:
            raise ValueError("dashboard disclosure order is invalid")
        available = self.availability == "AVAILABLE"
        if available == (self.reason_code is not None):
            raise ValueError("dashboard section availability shape is invalid")
        if self.section_id == "BACKTESTING" and (
            self.availability != "NOT_AVAILABLE"
            or self.reason_code != "BACKTEST_EVIDENCE_NOT_YET_AVAILABLE"
            or self.metrics
            or self.tables
            or self.charts
            or self.correlation_matrices
        ):
            raise ValueError("M5 backtesting evidence is not available")
        metric_ids = [metric.metric_id for metric in self.metrics]
        table_ids = [table.table_id for table in self.tables]
        chart_ids = [chart.chart_id for chart in self.charts]
        if any(
            len(values) != len(set(values)) for values in (metric_ids, table_ids, chart_ids)
        ) or any(chart.table_id not in table_ids for chart in self.charts):
            raise ValueError("dashboard section identities are invalid")
        if self.section_id != "BACKTESTING" and not (
            self.metrics or self.tables or self.charts or self.correlation_matrices
        ):
            raise ValueError("available dashboard section must contain a typed block")
        if self.correlation_matrices and self.section_id != "RISK_DRIVERS":
            raise ValueError("dashboard correlation matrix placement is invalid")
        return self


class DashboardHeaderResponse(StrictApiModel):
    portfolio_amount: DashboardValueResponse
    market_session: DashboardValueResponse
    market_cutoff: DashboardValueResponse
    forecast_issue_time: DashboardValueResponse
    target_horizon: DashboardValueResponse
    target_session: DashboardValueResponse
    method_model_version: DashboardValueResponse
    provider_vintage: DashboardValueResponse
    scenario_block_count: DashboardValueResponse
    portfolio_mode: DashboardValueResponse
    history_mode: DashboardValueResponse
    source_attempt: DashboardValueResponse


class DashboardResponse(StrictApiModel):
    schema_version: Annotated[
        Literal["DASHBOARD_RESPONSE_V1"],
        Field(min_length=1, max_length=80),
    ]
    source_calculation_id: DigestString
    source_attempt_id: IdentifierString
    status: Annotated[
        Literal["COMPLETED", "COMPLETED_WITH_WARNINGS", "PARTIAL"],
        Field(min_length=1, max_length=40),
    ]
    success_headline_allowed: bool
    persistent_warning_codes: Annotated[
        list[CodeString],
        Field(max_length=MAX_PUBLIC_COLLECTION_ITEMS),
    ]
    header: DashboardHeaderResponse
    sections: Annotated[
        list[DashboardSectionResponse],
        Field(min_length=6, max_length=6),
    ]

    @model_validator(mode="after")
    def validate_dashboard_shape(self) -> Self:
        expected = [
            "PORTFOLIO_BUILDER",
            "ANALYSIS_OVERVIEW",
            "RISK_AND_MODEL_COMPARISON",
            "RISK_DRIVERS",
            "BACKTESTING",
            "DATA_METHODOLOGY_AND_LINEAGE",
        ]
        if [section.section_id for section in self.sections] != expected:
            raise ValueError("dashboard section order is invalid")
        if self.success_headline_allowed != (self.status != "PARTIAL"):
            raise ValueError("dashboard success headline policy is invalid")
        if self.status == "PARTIAL" and not self.persistent_warning_codes:
            raise ValueError("partial dashboard requires a persistent warning")
        if len(self.persistent_warning_codes) != len(set(self.persistent_warning_codes)):
            raise ValueError("dashboard warning identities are not unique")
        expected_metrics = {
            "PORTFOLIO_BUILDER": [],
            "ANALYSIS_OVERVIEW": [
                "annualized_portfolio_volatility",
                "maximum_drawdown",
                "spy_beta",
                "spy_correlation",
                "hhi",
                "effective_holdings",
                "diversification_benefit_absolute",
                "diversification_benefit_relative",
            ],
            "RISK_AND_MODEL_COMPARISON": [
                "model_range.one_session.es_975.dispersion.portfolio_fraction",
                "model_range.one_session.es_975.maximum.portfolio_fraction",
                "model_range.one_session.es_975.minimum.portfolio_fraction",
                "model_range.one_session.es_99.dispersion.portfolio_fraction",
                "model_range.one_session.es_99.maximum.portfolio_fraction",
                "model_range.one_session.es_99.minimum.portfolio_fraction",
                "model_range.one_session.var_95.dispersion.portfolio_fraction",
                "model_range.one_session.var_95.maximum.portfolio_fraction",
                "model_range.one_session.var_95.minimum.portfolio_fraction",
                "model_range.one_session.var_975.dispersion.portfolio_fraction",
                "model_range.one_session.var_975.maximum.portfolio_fraction",
                "model_range.one_session.var_975.minimum.portfolio_fraction",
                "model_range.one_session.var_99.dispersion.portfolio_fraction",
                "model_range.one_session.var_99.maximum.portfolio_fraction",
                "model_range.one_session.var_99.minimum.portfolio_fraction",
                "model_range.ten_sessions.es_975.dispersion.portfolio_fraction",
                "model_range.ten_sessions.es_975.maximum.portfolio_fraction",
                "model_range.ten_sessions.es_975.minimum.portfolio_fraction",
                "model_range.ten_sessions.var_975.dispersion.portfolio_fraction",
                "model_range.ten_sessions.var_975.maximum.portfolio_fraction",
                "model_range.ten_sessions.var_975.minimum.portfolio_fraction",
                "model_range.ten_sessions.var_99.dispersion.portfolio_fraction",
                "model_range.ten_sessions.var_99.maximum.portfolio_fraction",
                "model_range.ten_sessions.var_99.minimum.portfolio_fraction",
            ],
            "RISK_DRIVERS": ["sector_concentration", "scenario_var_contribution"],
            "BACKTESTING": [],
            "DATA_METHODOLOGY_AND_LINEAGE": [],
        }
        expected_tables = {
            "PORTFOLIO_BUILDER": ["PORTFOLIO_HOLDINGS"],
            "ANALYSIS_OVERVIEW": [],
            "RISK_AND_MODEL_COMPARISON": ["MODEL_RISK_COMPARISON"],
            "RISK_DRIVERS": ["HEADLINE_ES_DRIVERS"],
            "BACKTESTING": [],
            "DATA_METHODOLOGY_AND_LINEAGE": ["RESULT_LINEAGE"],
        }
        expected_charts = {
            "PORTFOLIO_BUILDER": [],
            "ANALYSIS_OVERVIEW": [],
            "RISK_AND_MODEL_COMPARISON": ["MODEL_VAR_99_COMPARISON"],
            "RISK_DRIVERS": [],
            "BACKTESTING": [],
            "DATA_METHODOLOGY_AND_LINEAGE": [],
        }
        expected_titles = {
            "PORTFOLIO_BUILDER": "Portfolio",
            "ANALYSIS_OVERVIEW": "Analysis overview",
            "RISK_AND_MODEL_COMPARISON": "Risk and model comparison",
            "RISK_DRIVERS": "Risk drivers",
            "BACKTESTING": "Backtesting",
            "DATA_METHODOLOGY_AND_LINEAGE": "Data, methodology, and lineage",
        }
        for section in self.sections:
            section_id = section.section_id
            table_ids = [table.table_id for table in section.tables]
            allowed_tables = expected_tables[section_id]
            if section_id == "RISK_DRIVERS" and table_ids == [
                "HEADLINE_ES_DRIVERS",
                "CONSEQUENTIAL_TAIL_EPISODES",
            ]:
                pass
            elif table_ids != allowed_tables:
                raise ValueError("dashboard table registry is invalid")
            if (
                section.title != expected_titles[section_id]
                or [metric.metric_id for metric in section.metrics] != expected_metrics[section_id]
                or [chart.chart_id for chart in section.charts] != expected_charts[section_id]
            ):
                raise ValueError("dashboard block registry is invalid")
            if section_id == "BACKTESTING":
                continue
            if section.availability != "AVAILABLE" or section.reason_code is not None:
                raise ValueError("dashboard visible section is unavailable")
        table_columns = {
            "PORTFOLIO_HOLDINGS": ["ticker", "weight", "allocation", "current_mark"],
            "MODEL_RISK_COMPARISON": [
                "method",
                "horizon",
                "var_95",
                "var_975",
                "var_99",
                "es_975",
                "es_99",
            ],
            "HEADLINE_ES_DRIVERS": [
                "ticker",
                "weight",
                "contribution_usd",
                "contribution_fraction",
                "rank",
            ],
            "CONSEQUENTIAL_TAIL_EPISODES": ["scenario", "method", "horizon", "loss"],
            "RESULT_LINEAGE": ["value"],
        }
        for section in self.sections:
            for table in section.tables:
                expected_columns = table_columns.get(table.table_id)
                if expected_columns is None or table.column_ids != expected_columns:
                    raise ValueError("dashboard table column registry is invalid")
        drivers = self.sections[3]
        if [matrix.matrix_id for matrix in drivers.correlation_matrices] != [
            "HOLDING_CORRELATION_252D"
        ]:
            raise ValueError("dashboard correlation registry is invalid")
        canonical_response = canonical_json(self.model_dump(mode="json"))
        if len(canonical_response) > MAX_DASHBOARD_RESPONSE_CHARACTERS:
            raise ValueError("dashboard response exceeds its browser limit")
        if len(canonical_response.encode("utf-8")) > MAX_DASHBOARD_RESPONSE_UTF8_BYTES:
            raise ValueError("dashboard response exceeds its UTF-8 transport limit")
        return self


class ReportRenderRequest(StrictApiModel):
    schema_version: Annotated[
        Literal["REPORT_RENDER_REQUEST_V1"],
        Field(min_length=1, max_length=80),
    ]
    attempt_id: IdentifierString


class ReportRenderResponse(StrictApiModel):
    schema_version: Annotated[
        Literal["REPORT_RENDER_RESPONSE_V1"],
        Field(min_length=1, max_length=80),
    ]
    source_attempt_id: IdentifierString
    report_calculation_id: DigestString
    report_attempt_id: IdentifierString
    status: ReportTerminalOutcomeToken
    failure_code: CodeString | None
    download_path: Annotated[
        str | None,
        Field(
            min_length=1,
            max_length=300,
            pattern=(
                r"^/api/v1/report-renders/"
                r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
                r"/content$"
            ),
        ),
    ]

    @model_validator(mode="after")
    def validate_report_terminal_shape(self) -> Self:
        downloadable = self.status in {"COMPLETED", "COMPLETED_WITH_WARNINGS"}
        if downloadable != (self.download_path is not None) or downloadable == (
            self.failure_code is not None
        ):
            raise ValueError("report render terminal shape is invalid")
        expected_path = f"/api/v1/report-renders/{self.report_attempt_id}/content"
        if self.download_path is not None and self.download_path != expected_path:
            raise ValueError("report download path does not name the report attempt")
        return self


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
    "DashboardChartPointResponse",
    "DashboardChartResponse",
    "DashboardChartSeriesResponse",
    "DashboardCorrelationMatrixResponse",
    "DashboardCorrelationSourceResponse",
    "DashboardHeaderResponse",
    "DashboardMetricResponse",
    "DashboardResponse",
    "DashboardSectionResponse",
    "DashboardTableCellResponse",
    "DashboardTableResponse",
    "DashboardTableRowResponse",
    "MAX_DASHBOARD_RESPONSE_CHARACTERS",
    "MAX_DASHBOARD_RESPONSE_UTF8_BYTES",
    "DashboardValueResponse",
    "PendingStaleCacheResponse",
    "PortfolioHoldingRequest",
    "PortfolioIntentRequest",
    "PortfolioIntentValidationResponse",
    "ReportRenderRequest",
    "ReportRenderResponse",
    "ResolvedHoldingResponse",
    "ResolvedPortfolioIntentResponse",
    "StaleCacheConsentRequest",
    "SourceCellLocatorResponse",
    "StrictApiModel",
    "TerminalOutcomeToken",
    "WorkflowCancelRequest",
    "WorkflowChildResponse",
    "WorkflowEventResponse",
    "WorkflowResponse",
    "WorkflowStateToken",
    "WorkflowStartRequest",
]
