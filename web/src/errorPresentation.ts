import { ApiFailure } from "./api";
import type { ApiErrorBody, FieldIssue } from "./types";

const ERROR_MESSAGES: Readonly<Record<string, string>> = {
  API_REQUEST_INVALID: "Review the highlighted input and try again.",
  CREDENTIAL_INVALID: "The credential format was rejected. Re-enter it and try again.",
  CREDENTIAL_NOT_CONFIGURED: "Set up the Tiingo connection before starting analysis.",
  CREDENTIAL_STORE_UNAVAILABLE:
    "Secure storage is unavailable. The connection can remain session-only.",
  PROVIDER_AUTHENTICATION_FAILED:
    "Tiingo rejected the configured credential. Re-enter the token from your Tiingo account.",
  PROVIDER_CONNECTION_FAILED:
    "The market-data provider could not be reached. No analysis was produced.",
  PROVIDER_NETWORK_UNAVAILABLE:
    "The provider could not be reached over the network. Check the connection, then retry.",
  PROVIDER_RATE_LIMITED: "The provider rate limit was reached. Wait, then retry.",
  PROVIDER_RESPONSE_INVALID:
    "The provider returned an unsupported or changed response. Check for an application update.",
  PROVIDER_TIMEOUT: "The provider did not respond in time. No analysis was produced.",
  PROVIDER_TLS_FAILED:
    "A secure provider connection could not be verified. Check the system clock and trust store.",
  PROVIDER_UNAVAILABLE: "The provider is temporarily unavailable. Retry later.",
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

const PROVIDER_STEPS: Readonly<Record<string, string>> = {
  "provider.openfigi_mapping": "OpenFIGI listing mapping",
  "provider.tiingo_catalog": "Tiingo ticker catalog",
  "provider.tiingo_metadata": "Tiingo authentication and listing metadata",
  "provider.tiingo_prices": "Tiingo prices and corporate actions",
};

export function failureFieldLabel(field: string): string {
  return PROVIDER_STEPS[field] ?? field.replaceAll("_", " ").replaceAll(".", " · ");
}

export function failureBodyIssue(body: ApiErrorBody): FieldIssue {
  const message =
    ERROR_MESSAGES[body.error_code] ??
    "The local risk service could not complete this request.";
  const providerStep = PROVIDER_STEPS[body.field];
  return {
    field: body.field,
    message: providerStep === undefined ? message : `${providerStep}: ${message}`,
    code: `${body.error_code} · ${body.remediation_code}`,
  };
}

export function failureIssue(error: unknown): FieldIssue {
  if (error instanceof ApiFailure) {
    return failureBodyIssue(error.body);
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
