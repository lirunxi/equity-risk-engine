import { ApiFailure } from "./api";
import type { FieldIssue } from "./types";

const ERROR_MESSAGES: Readonly<Record<string, string>> = {
  API_REQUEST_INVALID: "Review the highlighted input and try again.",
  CREDENTIAL_INVALID: "The credential format was rejected. Re-enter it and try again.",
  CREDENTIAL_NOT_CONFIGURED: "Set up the Tiingo connection before starting analysis.",
  CREDENTIAL_STORE_UNAVAILABLE:
    "Secure storage is unavailable. The connection can remain session-only.",
  PROVIDER_CONNECTION_FAILED:
    "The market-data provider could not be reached. No analysis was produced.",
  PROVIDER_RATE_LIMITED: "The provider rate limit was reached. Wait, then retry.",
  PROVIDER_TIMEOUT: "The provider did not respond in time. No analysis was produced.",
  RESOLUTION_AMBIGUOUS: "The ticker did not resolve to one unambiguous supported listing.",
  RESOLUTION_INSTRUMENT_UNSUPPORTED:
    "This listing is not a supported US common stock for Release 1.",
  RESOLUTION_NOT_FOUND: "No supported listing was found for this ticker.",
  RESOLUTION_SOURCE_INCONSISTENT:
    "The identity and price sources disagreed. Review the ticker before retrying.",
  STALE_CACHE_CONSENT_EXPIRED:
    "This cached snapshot expired. Start a new workflow to request current data.",
  STALE_CACHE_CONSENT_INVALID:
    "The cached snapshot no longer matches this workflow. Refresh the workflow state.",
  WORKFLOW_RETRY_INVALID: "Only a failed or cancelled workflow can be retried.",
};

export function failureIssue(error: unknown): FieldIssue {
  if (error instanceof ApiFailure) {
    return {
      field: error.body.field,
      message:
        ERROR_MESSAGES[error.body.error_code] ??
        "The local risk service could not complete this request.",
      code: `${error.body.error_code} · ${error.body.remediation_code}`,
    };
  }
  return {
    field: "application",
    message: "The local dashboard could not complete this request. Reload and try again.",
  };
}

export function canonicalFieldPath(field: string): string {
  const match = /^holdings(?:\[([0-9]+)]|\.([0-9]+))\.(ticker|weight)$/.exec(field);
  if (match === null) {
    return field;
  }
  return `holdings[${match[1] ?? match[2]}].${match[3]}`;
}

export function fieldElementId(field: string): string | null {
  const canonicalField = canonicalFieldPath(field);
  if (canonicalField === "portfolio_amount") {
    return "portfolio-amount";
  }
  if (canonicalField === "holdings") {
    return "holding-0-ticker";
  }
  if (canonicalField === "credential") {
    return "tiingo-credential";
  }
  const match = /^holdings\[([0-9]+)]\.(ticker|weight)$/.exec(canonicalField);
  if (match === null) {
    return null;
  }
  return `holding-${match[1]}-${match[2]}`;
}
