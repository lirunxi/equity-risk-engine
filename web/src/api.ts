import type {
  ApiErrorBody,
  CredentialStatus,
  AnyDashboardResponse,
  PortfolioIntentRequest,
  ReportRenderResponse,
  ResolvedPortfolioIntent,
  WorkflowResponse,
} from "./types";

const MAX_RESPONSE_CHARACTERS = 512 * 1024;
const MAX_RESPONSE_UTF8_BYTES = 512 * 1024;
const CSRF_META_NAME = "equity-risk-csrf";
const UNSAFE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);
let csrfTokenInMemory: string | null = null;

export class ApiFailure extends Error {
  readonly body: ApiErrorBody;
  readonly status: number;

  constructor(status: number, body: ApiErrorBody) {
    super("The local risk service rejected this request.");
    this.name = "ApiFailure";
    this.status = status;
    this.body = body;
  }
}

function csrfToken(): string {
  if (csrfTokenInMemory !== null) {
    return csrfTokenInMemory;
  }
  const value = document.querySelector<HTMLMetaElement>(
    `meta[name="${CSRF_META_NAME}"]`,
  )?.content;
  if (
    value === undefined ||
    value.length < 32 ||
    value.length > 200 ||
    [...value].some((character) => {
      const code = character.charCodeAt(0);
      return code < 33 || code > 126;
    })
  ) {
    throw new Error("The local dashboard security bootstrap is unavailable.");
  }
  csrfTokenInMemory = value;
  return csrfTokenInMemory;
}

function isApiError(value: unknown): value is ApiErrorBody {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const candidate = value as Partial<ApiErrorBody>;
  return (
    candidate.schema_version === "LOCAL_API_ERROR_V1" &&
    typeof candidate.error_code === "string" &&
    typeof candidate.remediation_code === "string" &&
    typeof candidate.field === "string" &&
    typeof candidate.retryable === "boolean"
  );
}

async function apiRequest<T>(
  path: string,
  method: "GET" | "POST" | "PUT" | "DELETE",
  body?: object,
): Promise<T> {
  if (!path.startsWith("/api/v1/") || path.includes("?")) {
    throw new Error("The local API path is invalid.");
  }
  const headers = new Headers({ Accept: "application/json" });
  if (body !== undefined) {
    headers.set("Content-Type", "application/json");
  }
  if (UNSAFE_METHODS.has(method)) {
    headers.set("X-Equity-Risk-CSRF", csrfToken());
  }
  const response = await fetch(path, {
    method,
    headers,
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    cache: "no-store",
    credentials: "same-origin",
    redirect: "error",
    referrerPolicy: "no-referrer",
  });
  const text = await response.text();
  if ([...text].length > MAX_RESPONSE_CHARACTERS) {
    throw new Error("The local API response exceeded its browser limit.");
  }
  if (new TextEncoder().encode(text).byteLength > MAX_RESPONSE_UTF8_BYTES) {
    throw new Error("The local API response exceeded its UTF-8 transport limit.");
  }
  let payload: unknown;
  try {
    payload = JSON.parse(text);
  } catch {
    throw new Error("The local API returned an unreadable response.");
  }
  if (!response.ok) {
    if (isApiError(payload)) {
      throw new ApiFailure(response.status, payload);
    }
    throw new Error("The local API returned an unsafe error response.");
  }
  return payload as T;
}

function resourceId(value: string): string {
  if (value.length < 1 || value.length > 200) {
    throw new Error("The local resource identity is invalid.");
  }
  return encodeURIComponent(value);
}

export function readCredentialStatus(): Promise<CredentialStatus> {
  return apiRequest("/api/v1/provider-connections/tiingo", "GET");
}

export function putCredential(
  credential: string,
  persistToOsStore: boolean,
): Promise<CredentialStatus> {
  return apiRequest("/api/v1/provider-connections/tiingo/credential", "PUT", {
    schema_version: "TIINGO_CREDENTIAL_SETUP_REQUEST_V1",
    credential,
    persist_to_os_store: persistToOsStore,
  });
}

export function deleteCredential(): Promise<CredentialStatus> {
  return apiRequest("/api/v1/provider-connections/tiingo/credential", "DELETE");
}

export function resolvePortfolio(
  request: PortfolioIntentRequest,
): Promise<ResolvedPortfolioIntent> {
  return apiRequest("/api/v1/portfolio-intents:resolve", "POST", request);
}

export function startWorkflow(
  resolvedIntentId: string,
  retryOfWorkflowId: string | null = null,
): Promise<WorkflowResponse> {
  return apiRequest("/api/v1/analysis-workflows", "POST", {
    schema_version: "ANALYSIS_WORKFLOW_START_REQUEST_V1",
    resolved_intent_id: resolvedIntentId,
    retry_of_workflow_id: retryOfWorkflowId,
  });
}

export function readWorkflow(workflowId: string): Promise<WorkflowResponse> {
  return apiRequest(`/api/v1/analysis-workflows/${resourceId(workflowId)}`, "GET");
}

export function acceptStaleCache(
  workflowId: string,
  snapshotId: string,
): Promise<WorkflowResponse> {
  return apiRequest(
    `/api/v1/analysis-workflows/${resourceId(workflowId)}:use-stale-cache`,
    "POST",
    {
      schema_version: "STALE_CACHE_CONSENT_REQUEST_V1",
      snapshot_id: snapshotId,
    },
  );
}

export function cancelWorkflow(workflowId: string): Promise<WorkflowResponse> {
  return apiRequest(
    `/api/v1/analysis-workflows/${resourceId(workflowId)}:cancel`,
    "POST",
    { schema_version: "WORKFLOW_CANCEL_REQUEST_V1" },
  );
}

export function readDashboard(attemptId: string): Promise<AnyDashboardResponse> {
  return apiRequest(
    `/api/v1/attempts/${resourceId(attemptId)}/dashboard`,
    "GET",
  );
}

export function renderReport(attemptId: string): Promise<ReportRenderResponse> {
  return apiRequest("/api/v1/report-renders", "POST", {
    schema_version: "REPORT_RENDER_REQUEST_V1",
    attempt_id: attemptId,
  });
}
