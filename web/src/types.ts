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
