export type CredentialState =
  | "NOT_CONFIGURED"
  | "CONFIGURED_OS_STORE"
  | "CONFIGURED_SESSION_ONLY"
  | "CONFIGURED_DEVELOPMENT_ENVIRONMENT";

export type WorkflowState =
  | "VALIDATING"
  | "RESOLVING"
  | "ACQUIRING"
  | "AWAITING_STALE_CACHE_CONSENT"
  | "SEALING_INPUTS"
  | "CALCULATING_1D"
  | "CALCULATING_10D"
  | "BACKTESTING"
  | "SEALING_RESULTS"
  | "RENDERING";

export type TerminalOutcome =
  | "COMPLETED"
  | "COMPLETED_WITH_WARNINGS"
  | "PARTIAL"
  | "FAILED"
  | "CANCELLED";

export interface ApiErrorBody {
  schema_version: "LOCAL_API_ERROR_V1";
  error_code: string;
  remediation_code: string;
  field: string;
  retryable: boolean;
}

export interface CredentialStatus {
  schema_version: "TIINGO_CONNECTION_STATUS_RESPONSE_V1";
  provider_id: "TIINGO_EOD_V1";
  policy_version: string;
  state: CredentialState;
  credential_available: boolean;
  persists_after_process_exit: boolean;
  secure_store_available: boolean;
  provider_verified: false;
  finding_codes: string[];
}

export interface PortfolioHoldingRequest {
  ticker: string;
  weight: string;
}

export interface PortfolioIntentRequest {
  schema_version: "RETAIL_WEIGHT_PORTFOLIO_V1";
  portfolio_amount: string;
  holdings: PortfolioHoldingRequest[];
}

export interface ResolvedHolding {
  entered_ticker: string;
  lookup_ticker: string;
  weight: string;
  allocation_amount: string;
  security_id: string;
  provider_resolution_id: string;
  provider_symbol: string;
  security_name: string;
  exchange: string;
  currency: "USD";
  instrument_type: "EQUITY";
  active: true;
  effective_from: string;
  effective_to: string;
  finding_codes: string[];
}

export interface ResolvedPortfolioIntent {
  schema_version: "RESOLVED_PORTFOLIO_INTENT_RESPONSE_V1";
  resolved_intent_id: string;
  source_intent_id: string;
  provider_id: string;
  provider_policy_id: string;
  resolution_policy_version: string;
  portfolio_amount: string;
  holdings: ResolvedHolding[];
}

export interface WorkflowChild {
  calculation_id: string;
  attempt_id: string;
  status: TerminalOutcome | "CREATED" | "RUNNING";
  sealed: boolean;
}

export interface PendingStaleCache {
  snapshot_id: string;
  snapshot_session_date: string;
  latest_finalized_session_date: string;
  completed_session_age: number;
  calendar_day_age: number;
  consent_expires_at: string;
  provider_policy_id: string;
  fresh_failure_attempt_id: string;
  fresh_failure_code: string;
  fresh_failure_remediation_code: string;
}

export interface WorkflowResponse {
  schema_version: "ANALYSIS_WORKFLOW_RESPONSE_V1";
  workflow_id: string;
  resolved_intent_id: string;
  retry_of_workflow_id: string | null;
  state: WorkflowState;
  progress_percent: number | null;
  outcome: TerminalOutcome | null;
  outcome_code: string | null;
  terminal_at: string | null;
  result_attempt_ids: string[];
  child_attempts: WorkflowChild[];
  pending_stale_cache: PendingStaleCache | null;
  stale_cache_consent_snapshot_id: string | null;
}

export interface HoldingDraft {
  rowId: string;
  ticker: string;
  weightPercent: string;
}

export interface FieldIssue {
  field: string;
  message: string;
  code?: string;
}

export type DisplayAvailability = "AVAILABLE" | "NOT_AVAILABLE" | "NOT_APPLICABLE";

export interface SourceCellLocator {
  source_relative_path: string;
  source_schema_name: string;
  source_schema_version: string;
  source_primary_key: Record<string, unknown>;
  source_field: string;
}

export interface DashboardValue {
  availability: DisplayAvailability;
  raw_value: string | number | boolean | null;
  display_value: string | null;
  format_policy_id:
    | "USD_AMOUNT_2DP_V1"
    | "PORTFOLIO_PERCENT_2DP_V1"
    | "DECIMAL_4DP_V1"
    | "INTEGER_V1"
    | "SESSION_DATE_V1"
    | "IDENTIFIER_V1"
    | null;
  source: SourceCellLocator | null;
  reason_code: string | null;
}

export interface DashboardMetric {
  metric_id: string;
  label: string;
  unit: string;
  value: DashboardValue;
  explanation: string;
  limitation: string;
  warning_codes: string[];
}

export interface DashboardTableCell {
  column_id: string;
  value: DashboardValue;
}

export interface DashboardTableRow {
  row_id: string;
  label: string;
  cells: DashboardTableCell[];
}

export interface DashboardTable {
  table_id: string;
  caption: string;
  column_ids: string[];
  rows: DashboardTableRow[];
}

export interface DashboardChartPoint {
  point_id: string;
  label: string;
  x: DashboardValue;
  y: DashboardValue;
}

export interface DashboardChartSeries {
  series_id: string;
  label: string;
  points: DashboardChartPoint[];
}

export interface DashboardChart {
  chart_id: string;
  title: string;
  accessible_label: string;
  text_alternative: string;
  table_id: string;
  series: DashboardChartSeries[];
}

export interface DashboardCorrelationMatrix {
  matrix_id: "HOLDING_CORRELATION_252D";
  title: string;
  accessible_label: string;
  text_alternative: string;
  table_id: "HOLDING_CORRELATION_ACCESSIBLE_TABLE";
  ordered_security_ids: string[];
  values: number[][];
  source: {
    source_relative_path: "results/retail-correlation.v1.json";
    source_schema_name: "retail-correlation";
    source_schema_version: "1.0";
    source_field: "correlation";
    row_primary_key_field: "row_security_id";
    column_primary_key_field: "column_security_id";
  };
}

export type DashboardSectionId =
  | "PORTFOLIO_BUILDER"
  | "ANALYSIS_OVERVIEW"
  | "RISK_AND_MODEL_COMPARISON"
  | "RISK_DRIVERS"
  | "BACKTESTING"
  | "DATA_METHODOLOGY_AND_LINEAGE";

export interface DashboardSection {
  section_id: DashboardSectionId;
  title: string;
  availability: DisplayAvailability;
  reason_code: string | null;
  disclosure_layers: ["PLAIN_LANGUAGE", "REVIEWER_DETAIL"];
  metrics: DashboardMetric[];
  tables: DashboardTable[];
  charts: DashboardChart[];
  correlation_matrices: DashboardCorrelationMatrix[];
  explanations: string[];
  limitations: string[];
}

export interface DashboardHeader {
  portfolio_amount: DashboardValue;
  market_session: DashboardValue;
  market_cutoff: DashboardValue;
  forecast_issue_time: DashboardValue;
  target_horizon: DashboardValue;
  target_session: DashboardValue;
  method_model_version: DashboardValue;
  provider_vintage: DashboardValue;
  scenario_block_count: DashboardValue;
  portfolio_mode: DashboardValue;
  history_mode: DashboardValue;
  source_attempt: DashboardValue;
}

export interface DashboardResponse {
  schema_version: "DASHBOARD_RESPONSE_V1";
  source_calculation_id: string;
  source_attempt_id: string;
  status: "COMPLETED" | "COMPLETED_WITH_WARNINGS" | "PARTIAL";
  success_headline_allowed: boolean;
  persistent_warning_codes: string[];
  header: DashboardHeader;
  sections: DashboardSection[];
}

export interface ReportRenderResponse {
  schema_version: "REPORT_RENDER_RESPONSE_V1";
  source_attempt_id: string;
  report_calculation_id: string;
  report_attempt_id: string;
  status: "COMPLETED" | "COMPLETED_WITH_WARNINGS" | "FAILED" | "CANCELLED";
  failure_code: string | null;
  download_path: string | null;
}
